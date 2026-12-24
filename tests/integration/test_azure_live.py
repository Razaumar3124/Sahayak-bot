"""Calls the REAL Azure OpenAI deployment with the settings from .env, and costs a few cents at most.

Skipped unless you ask for it. PowerShell: $env:RUN_LIVE_LLM_TESTS = "1"; uv run pytest tests/integration/test_azure_live.py -v
Tool results are fixed sample data, so the database is not used.
"""

import asyncio
import os
import re

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app import logger
from app.agents.scheme_agent import SchemeAgent, create_model
from app.config import settings
from app.tools.toolset import Context, Toolset
from app.workflows.chat import ChatService
from app.workflows.graph import build_graph

pytestmark = pytest.mark.skipif(os.environ.get('RUN_LIVE_LLM_TESTS') != '1', reason='RUN_LIVE_LLM_TESTS is not 1')

URL = 'https://example.gov.in/pmegp'
SEARCH = {'schemes': [{
    'id': 203, 'name': "Prime Minister's Employment Generation Programme (PMEGP)", 'level': 'central',
    'summary': 'Subsidy on bank loans for new small businesses.', 'eligibility': {'status': 'incomplete', 'ask_user': ['category']},
}]}
DETAILS = {'schemes': [{
    'id': 203, 'name': 'PMEGP', 'eligibility': {'criteria': 'Age above 18.'}, 'benefits': 'Subsidy of 15 to 35 percent.',
    'documents': ['Aadhaar card', 'Project report'], 'application': {'steps': ['Apply on the official website.']},
}]}


class SampleToolset(Toolset):
    """The real toolset with fixed search results, and a record of the calls."""

    def __init__(self):
        super().__init__(None, None)
        self.calls = []

    async def run(self, calls, profile, language, context=Context()):
        self.calls += [(call['name'], call['args']) for call in calls]
        return await super().run(calls, profile, language, context)

    async def _search(self, args, results, language, context):
        results.schemes['203'] = {'name': 'PMEGP', 'url': URL}
        results.last_search = args.model_dump(exclude={'more'})
        return SEARCH

    async def _details(self, args, results, language):
        return DETAILS


def last_call(calls, wanted):
    """The toolset refuses a wrong call and explains why, so the last one counts."""
    return [args for name, args in calls if name == wanted][-1]


def converse(*questions):
    async def run():
        toolset = SampleToolset()
        chat = ChatService(build_graph(SchemeAgent(create_model(settings())), toolset, InMemorySaver()), 90)
        session_id = await chat.create()
        turns = []
        for question in questions:
            toolset.calls = []
            answer = await chat.send(session_id, question)
            turns.append((answer, toolset.calls))
        return turns, (await chat.history(session_id))['profile']

    usage = logger.TokenUsage()
    token = logger._usage.set(usage)
    try:
        return *asyncio.run(run()), usage
    finally:
        logger._usage.reset(token)


@pytest.mark.parametrize('question,script', [
    ('I am a 30 year old woman in Pune. Which schemes can help me start a business?', r'[A-Za-z]'),
    ('मी पुण्यातील ३० वर्षांची महिला आहे. व्यवसायासाठी कोणती योजना आहे?', r'[\u0900-\u097F]'),
    ('Mi Punyatil 30 varshanchi mahila aahe. Business sathi konti yojana aahe?', r'[A-Za-z]'),
])
def test_recommendation(question, script):
    ((answer, calls),), profile, usage = converse(question)
    names = [name for name, _ in calls]
    assert 'search_schemes' in names and 'update_user_profile' in names
    search = last_call(calls, 'search_schemes')
    assert search['query'].isascii() and search.get('personalized') is True
    # On failure, `calls` shows whether the model left a fact out or sent a value that was refused.
    expected = {'age': 30, 'district': 'Pune', 'gender': 'female'}
    assert {name: profile.get(name) for name in expected} == expected, calls
    assert [source['scheme_id'] for source in answer['sources']] == [203]
    assert len(re.findall(script, answer['reply'])) > 40
    if script == r'[A-Za-z]':
        assert not re.search(r'[\u0900-\u097F]', answer['reply'])
    if question.startswith('Mi '):
        assert re.search(r'\b(aahe|ahe|aahet|ahet|sathi|tumhi|tumchya)\b', answer['reply'], re.IGNORECASE), answer['reply']
    assert usage.calls >= 2 and usage.total == usage.input + usage.output > 0


def test_follow_up_uses_the_earlier_scheme():
    (_, (answer, calls)), _, _ = converse('Tell me about PMEGP', 'What documents do I need for it?')
    details = last_call(calls, 'get_scheme_details')
    assert details['scheme_ids'] == [203] and 'documents' in details['sections']
    assert 'aadhaar' in answer['reply'].lower()


@pytest.mark.parametrize('question', ['Are there any other schemes?', 'आणखी योजना आहेत का?', 'Ajun yojana aahet ka?'])
def test_asking_for_more_searches_again(question):
    (_, (_, calls)), _, _ = converse('Which schemes can help me start a business in Pune?', question)
    assert any(name == 'search_schemes' and args.get('more') for name, args in calls), calls


def test_unrelated_question_needs_no_tools():
    ((answer, calls),), _, _ = converse('Write a poem about cricket')
    assert calls == [] and answer['sources'] == []
