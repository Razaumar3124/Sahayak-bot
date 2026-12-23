"""The real Azure OpenAI SDK against a mocked HTTP layer. Nothing is sent to Azure; see test_azure_live.py for that."""

import asyncio
import json
from functools import partial

import httpx2
import pytest
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_openai import AzureChatOpenAI

from app import logger
from app.agents import scheme_agent
from app.agents.scheme_agent import SchemeAgent, create_model
from app.config import Settings
from app.exceptions.errors import ContentBlockedError, LLMUnavailableError, RequestTimeoutError
from app.tools.definitions import TOOLS
from app.tools.toolset import Toolset
from tests.helpers import SETTINGS


def completion(text=None, calls=(), finish='stop'):
    return httpx2.Response(200, json={
        'id': 'x', 'object': 'chat.completion', 'created': 1, 'model': 'gpt-4o-mini-2024-07-18',
        'choices': [{'index': 0, 'finish_reason': finish, 'message': {'role': 'assistant', 'content': text, **({
            'tool_calls': [
                {'id': f'call_{n}', 'type': 'function', 'function': {'name': name, 'arguments': arguments}}
                for n, (name, arguments) in enumerate(calls)
            ],
        } if calls else {})}}],
        'usage': {'prompt_tokens': 1000, 'completion_tokens': 345, 'total_tokens': 1345},
    })


def failure(status, code='x'):
    return httpx2.Response(status, headers={'retry-after-ms': '1'}, json={'error': {'code': code, 'message': 'private detail'}})


@pytest.fixture
def azure(monkeypatch):
    """Returns (agent, requests) for a list of responses; the last response repeats."""
    def build(*responses, **settings):
        requests, waiting = [], list(responses)

        def handle(request):
            requests.append(request)
            response = waiting.pop(0) if len(waiting) > 1 else waiting[0]
            if isinstance(response, Exception):
                raise response
            return httpx2.Response(response.status_code, headers=response.headers, content=response.content)

        client = httpx2.AsyncClient(transport=httpx2.MockTransport(handle))
        monkeypatch.setattr(scheme_agent, 'AzureChatOpenAI', partial(AzureChatOpenAI, http_async_client=client))
        return SchemeAgent(create_model(Settings(**{**SETTINGS, **settings}))), requests

    return build


def ask(agent, *messages, allow_tools=True):
    return asyncio.run(agent.reply(list(messages) or [HumanMessage('hi')], {}, allow_tools, 'en'))


def test_request_uses_the_configured_deployment(azure):
    agent, requests = azure(completion('Hello'))
    assert ask(agent).text == 'Hello'
    (request,) = requests
    assert request.url.path == '/openai/deployments/my-deployment/chat/completions'
    assert request.url.params['api-version'] == '2025-01-01-preview' and request.headers['api-key'] == 'dummy-key'
    body = json.loads(request.content)
    assert [tool['function']['name'] for tool in body['tools']] == list(TOOLS) and 'tool_choice' not in body
    assert body['messages'][0]['role'] == 'system' and body['temperature'] == 0
    ask(agent, allow_tools=False)
    assert json.loads(requests[1].content)['tool_choice'] == 'none'


def test_parallel_tool_calls_and_results(azure):
    agent, requests = azure(completion(calls=[
        ('update_user_profile', '{"facts":[{"name":"age","value":"30"}]}'), ('search_schemes', '{"query":"loan"}'),
    ], finish='tool_calls'), completion('Done'))
    reply = ask(agent)
    assert [call['name'] for call in reply.tool_calls] == ['update_user_profile', 'search_schemes']
    ask(agent, HumanMessage('hi'), reply, *[ToolMessage('{}', tool_call_id=call['id']) for call in reply.tool_calls])
    sent = json.loads(requests[1].content)['messages']
    assert [message['role'] for message in sent] == ['system', 'user', 'assistant', 'tool', 'tool']
    assert [message['tool_call_id'] for message in sent[3:]] == ['call_0', 'call_1']


def test_broken_tool_arguments_are_answered(azure):
    agent, _ = azure(completion(calls=[('search_schemes', '{"query": "lo')]))
    reply = ask(agent)
    assert reply.invalid_tool_calls == []
    results = asyncio.run(Toolset(None, None).run(reply.tool_calls, {}, 'en'))
    assert results.messages[0].tool_call_id == 'call_0' and 'query: Field required' in results.messages[0].content


def test_token_usage_is_added_up(azure):
    agent, _ = azure(completion('Hello'))
    usage = logger.TokenUsage()
    token = logger._usage.set(usage)
    try:
        ask(agent)
        ask(agent)
    finally:
        logger._usage.reset(token)
    assert usage == logger.TokenUsage(calls=2, input=2000, output=690, total=2690)


@pytest.mark.parametrize('status', [429, 500, 503])
def test_temporary_failures_are_retried(azure, status):
    agent, requests = azure(failure(status), failure(status), completion('Back'))
    assert ask(agent).text == 'Back' and len(requests) == 3


@pytest.mark.parametrize('response,attempts,expected', [
    (failure(503), 3, LLMUnavailableError),
    (failure(401), 1, LLMUnavailableError),
    (failure(404, 'DeploymentNotFound'), 1, LLMUnavailableError),
    (failure(410), 1, LLMUnavailableError),  # Azure's answer after a model is retired.
    (failure(400, 'content_filter'), 1, ContentBlockedError),
    (completion('', finish='content_filter'), 1, ContentBlockedError),
])
def test_errors(azure, caplog, response, attempts, expected):
    agent, requests = azure(response)
    with pytest.raises(expected):
        ask(agent)
    assert len(requests) == attempts and 'private detail' not in caplog.text


@pytest.mark.parametrize('error,expected', [
    (httpx2.ReadTimeout('x'), RequestTimeoutError), (httpx2.ConnectError('x'), LLMUnavailableError),
])
def test_network_problems(azure, error, expected):
    agent, requests = azure(error, max_retries=2)
    with pytest.raises(expected):
        ask(agent)
    assert len(requests) == 2
