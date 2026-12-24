import asyncio
from uuid import uuid4

import httpx2
import openai
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.scheme_agent import SchemeAgent
from app.config import HISTORY_MESSAGES, MAX_TOOL_ROUNDS
from app.exceptions.errors import ContentBlockedError, LLMUnavailableError, RequestTimeoutError, SessionBusyError, SessionNotFoundError
from app.prompts.agent import FALLBACK_REPLY, MARATHI_CORRECTION, MARATHI_REMINDER
from app.tools.toolset import Context, ToolResults
from app.workflows.chat import ChatService
from app.workflows.graph import _MORE_RE, build_graph, in_marathi_script, reply_language
from tests.helpers import ScriptedModel

URL = 'https://a.gov.in/pmegp'
REQUEST = httpx2.Request('POST', 'https://unit-test.openai.azure.com/')


class FakeToolset:
    def __init__(self):
        self.languages = []
        self.contexts = []

    async def run(self, calls, profile, language, context=Context()):
        self.languages.append(language)
        self.contexts.append(context)
        messages = [ToolMessage(f'{{"url":"{URL}/form"}}', tool_call_id=call['id']) for call in calls]
        return ToolResults(messages, {**profile, 'age': 30}, {'203': {'name': 'PMEGP', 'url': URL}}, {'query': 'loan'})


def call():
    return AIMessage('', tool_calls=[{'name': 'search_schemes', 'args': {'query': 'loan'}, 'id': str(uuid4())}])


def service(*replies, timeout=5):
    model, toolset = ScriptedModel(*replies), FakeToolset()
    return ChatService(build_graph(SchemeAgent(model), toolset, InMemorySaver()), timeout), model, toolset


async def talk(chat, *messages):
    session_id = await chat.create()
    return session_id, [await chat.send(session_id, message) for message in messages]


def test_reply_with_sources_and_memory():
    async def run():
        chat, model, toolset = service(call(), AIMessage(f'ही योजना पहा [#203]: {URL}/form.'), AIMessage('[#203] again'))
        session_id, answers = await talk(chat, 'कर्ज हवे', 'more?')
        source = {'scheme_id': 203, 'name': 'PMEGP', 'url': URL}
        assert [answer['sources'] for answer in answers] == [[source], [source]]
        assert toolset.languages == ['mr']
        # The next turn gets the saved facts and plain messages, not the earlier tool output.
        system, *rest = model.requests[-1]
        assert '"age": 30' in system.text and [type(m) for m in rest] == [HumanMessage, AIMessage, HumanMessage]
        history = await chat.history(session_id)
        assert [m['role'] for m in history['messages']] == ['user', 'assistant'] * 2 and history['profile'] == {'age': 30}
        await chat.delete(session_id)
        with pytest.raises(SessionNotFoundError):
            await chat.history(session_id)

    asyncio.run(run())


def test_tools_know_what_was_shown_even_after_a_long_conversation():
    async def run():
        fillers = [AIMessage('ok') for _ in range(HISTORY_MESSAGES)]
        chat, _, toolset = service(call(), AIMessage('See [#203]'), *fillers, call(), AIMessage('None left'))
        await talk(chat, 'a loan', *['hi, not [#7]'] * HISTORY_MESSAGES, 'any more like #8?')
        assert toolset.contexts == [
            Context(known=frozenset()),
            # IDs typed by the user do not count as shown.
            Context(frozenset({203}), frozenset({203, 8}), {'query': 'loan'}, wants_more=True),
        ]

    asyncio.run(run())


def test_invented_scheme_is_corrected_then_refused():
    async def run():
        chat, model, _ = service(AIMessage('Try [#9]'), AIMessage('Which district?'), AIMessage('[#9]'), AIMessage('[#9]'))
        _, answers = await talk(chat, 'hi', 'hi')
        assert [answer['reply'] for answer in answers] == ['Which district?', FALLBACK_REPLY['en']]
        assert 'scheme ID 9' in model.requests[1][-1].text

    asyncio.run(run())


def test_invented_link_is_removed():
    async def run():
        reply = f'Try [#203] [here](https://evil.example/x) or {URL}.'
        chat, _, _ = service(call(), AIMessage(reply), AIMessage(reply))
        _, (answer,) = await talk(chat, 'hi')
        assert answer['reply'] == f'Try [#203] here or {URL}.'

    asyncio.run(run())


def test_tool_rounds_are_limited():
    async def run():
        chat, model, _ = service(*[call() for _ in range(MAX_TOOL_ROUNDS)], AIMessage('Done'))
        _, (answer,) = await talk(chat, 'hi')
        assert answer['reply'] == 'Done' and model.tool_choices == [None] * MAX_TOOL_ROUNDS + ['none']

    asyncio.run(run())


def test_unusable_replies_end_in_a_fallback():
    async def run():
        chat, model, _ = service(*[call() for _ in range(MAX_TOOL_ROUNDS + 1)], AIMessage(''))
        _, (answer,) = await talk(chat, 'नमस्कार')
        assert answer['reply'] == FALLBACK_REPLY['mr']
        # Azure rejects a request where a tool call has no result.
        assert sum(len(getattr(m, 'tool_calls', [])) for m in model.requests[-1]) == MAX_TOOL_ROUNDS

    asyncio.run(run())


def test_history_is_trimmed():
    async def run():
        count = HISTORY_MESSAGES
        chat, model, _ = service(*[AIMessage('ok') for _ in range(count)])
        await talk(chat, *['hi'] * count)
        system, first, *rest = model.requests[-1]
        assert isinstance(system, SystemMessage) and isinstance(first, HumanMessage) and len(rest) < HISTORY_MESSAGES

    asyncio.run(run())


@pytest.mark.parametrize('failure,expected', [
    (openai.APIConnectionError(request=REQUEST), LLMUnavailableError), (openai.APITimeoutError(REQUEST), RequestTimeoutError),
])
def test_llm_failure_does_not_break_the_session(failure, expected):
    async def run():
        chat, _, _ = service(failure, AIMessage('Back'))
        session_id = await chat.create()
        with pytest.raises(expected):
            await chat.send(session_id, 'hi')
        assert (await chat.send(session_id, 'hi'))['reply'] == 'Back'

    asyncio.run(run())


def test_busy_unknown_and_slow_sessions():
    async def run():
        chat, model, toolset = service(call(), timeout=0.2)

        async def never(*_):
            await asyncio.sleep(10)

        toolset.run = never
        session_id = await chat.create()
        first = asyncio.create_task(chat.send(session_id, 'hi'))
        await asyncio.sleep(0.05)
        with pytest.raises(SessionBusyError):
            await chat.send(session_id, 'again')
        with pytest.raises(RequestTimeoutError):
            await first
        with pytest.raises(SessionNotFoundError):
            await chat.send(uuid4(), 'hi')

    asyncio.run(run())


def test_english_reply_to_marathi_is_corrected_once():
    async def run():
        chat, model, _ = service(AIMessage('Which district do you live in?'), AIMessage('तुमचा जिल्हा कोणता?'))
        _, (answer,) = await talk(chat, 'मला कर्ज हवे')
        assert answer['reply'] == 'तुमचा जिल्हा कोणता?'
        assert [request[-1].text for request in model.requests] == [MARATHI_REMINDER] * 2
        assert model.requests[1][-2].text == MARATHI_CORRECTION
        # Still English after one reminder: a sound answer is better than none.
        chat, model, _ = service(AIMessage('Which district?'), AIMessage('Which district?'))
        _, (answer,) = await talk(chat, 'इंग्रजीत सांगा')
        assert answer['reply'] == 'Which district?' and len(model.requests) == 2

    asyncio.run(run())


def test_script_check():
    assert in_marathi_script('PMEGP (Employment Generation Programme) ही योजना तुमच्यासाठी योग्य आहे. https://a.gov.in/long-link')
    assert not in_marathi_script('This scheme (योजना) gives a subsidy on bank loans for new businesses.')


@pytest.mark.parametrize('message,language', [
    ('Mazya mulila college sathi scholarship pahije', 'mr-Latn'), ('Ajun yojana aahet ka?', 'mr-Latn'),
    ('PMEGP madhe kiti subsidy milte?', 'mr-Latn'), ('Which yojana is for farmers?', 'en'),
    ('Mujhe loan chahiye, kaunsi yojana hai?', 'en'), ('मला कर्ज हवे', 'mr'),
])
def test_reply_language(message, language):
    assert reply_language(message) == language


@pytest.mark.parametrize('message,more', [
    ('Are there any other schemes?', True), ('Show me more, but only central ones.', True), ('Any more?', True),
    ('I am 45 and belong to a Scheduled Caste. Any others?', True), ('आणखी काही योजना आहेत का?', True),
    ('अजून योजना दाखवा', True), ('Ajun yojana aahet ka?', True), ('Other loan schemes please', True),
    ('Tell me more about the first one', False), ('Show me more details', False), ('I own more than 2 acres', False),
    ('Loans for Other Backward Classes', False), ('मला आणखी माहिती हवी', False), ('मी अजून अर्ज केला नाही', False),
])
def test_requests_for_other_schemes_are_recognized(message, more):
    assert bool(_MORE_RE.search(message)) is more


def test_blocked_message_is_forgotten():
    async def run():
        blocked = ValueError('Azure has not provided the response due to a content filter being triggered')
        chat, model, _ = service(AIMessage('Hello'), blocked, AIMessage('Fine'))
        session_id, _ = await talk(chat, 'hi')
        with pytest.raises(ContentBlockedError):
            await chat.send(session_id, 'something blocked')
        await chat.send(session_id, 'a normal question')
        # Otherwise Azure would block every later message in this session as well.
        assert [m.text for m in model.requests[-1][1:]] == ['hi', 'Hello', 'a normal question']
        assert len((await chat.history(session_id))['messages']) == 4

    asyncio.run(run())
