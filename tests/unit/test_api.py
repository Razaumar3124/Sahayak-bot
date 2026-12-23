from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.scheme_agent import SchemeAgent
from app.config import MAX_MESSAGE_LENGTH, Settings
from app.main import create_app
from app.workflows.chat import ChatService
from app.workflows.graph import build_graph
from tests.helpers import SETTINGS, ScriptedModel


@pytest.fixture
def client():
    usage = {'input_tokens': 1000, 'output_tokens': 345, 'total_tokens': 1345}
    model = ScriptedModel(*[AIMessage('Which district?', usage_metadata=usage) for _ in range(3)])

    @asynccontextmanager
    async def lifespan(app):
        app.state.chat = ChatService(build_graph(SchemeAgent(model), None, InMemorySaver()), 5)
        yield

    config = Settings(**SETTINGS, cors_origins='https://site.example')
    with TestClient(create_app(config, lifespan)) as test_client:
        yield test_client


def test_conversation(client):
    created = client.post('/api/session')
    path = f'/api/session/{created.json()["session_id"]}'
    assert created.status_code == 201
    assert client.post(path, json={'message': ' hello '}).json() == {'reply': 'Which district?', 'sources': []}
    assert client.get(path).json()['messages'][0] == {'role': 'user', 'text': 'hello', 'sources': []}
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404


@pytest.mark.parametrize('body', [{}, {'message': '  '}, {'message': 'x' * (MAX_MESSAGE_LENGTH + 1)}])
def test_bad_messages(client, body):
    response = client.post(f'/api/session/{uuid4()}', json=body)
    assert response.status_code == 422 and response.json()['error']['code'] == 'invalid_request'


def test_unknown_and_malformed_sessions(client):
    assert client.post(f'/api/session/{uuid4()}', json={'message': 'hi'}).json()['error']['code'] == 'session_not_found'
    assert client.get('/api/session/not-an-id').status_code == 422


def test_cors_covers_errors_and_only_listed_sites(client):
    ok = client.get(f'/api/session/{uuid4()}', headers={'Origin': 'https://site.example'})
    other = client.get(f'/api/session/{uuid4()}', headers={'Origin': 'https://other.example'})
    assert ok.headers['access-control-allow-origin'] == 'https://site.example'
    assert 'access-control-allow-origin' not in other.headers
