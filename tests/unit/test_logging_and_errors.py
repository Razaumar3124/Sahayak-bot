import asyncio
import logging
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError

from app.exceptions.errors import LLMUnavailableError
from app.exceptions.handlers import register_handlers
from app.logger import FORMAT, RequestLogMiddleware, logger, record_llm_usage

SESSION = '3f2b8f0e-1111-4222-8333-444455556666'


class Body(BaseModel):
    count: int


@pytest.fixture
def client():
    app = FastAPI()
    register_handlers(app)
    app.add_middleware(RequestLogMiddleware)

    @app.post('/api/session/{session_id}')
    async def chat(session_id: str):
        async def call(tokens):
            record_llm_usage({
                'input_tokens': tokens, 'output_tokens': 10, 'total_tokens': tokens + 10,
                'input_token_details': {'cache_read': 50},
            })

        await asyncio.gather(call(100), call(200))

    @app.get('/plain')
    async def plain():
        return {}

    @app.get('/fail/{kind}')
    async def fail(kind: str):
        raise {
            'llm': LLMUnavailableError(),
            'db': OperationalError('SELECT private', {}, Exception('password=hunter2')),
            'bug': ValueError('private income 90000'),
        }[kind]

    @app.post('/body')
    async def body(body: Body):
        return {}

    return TestClient(app)


def lines(caplog):
    return [logging.Formatter(FORMAT).format(record) for record in caplog.records if record.name == 'sahayak']


def test_request_line_adds_up_tokens_and_hides_session(client, caplog):
    caplog.set_level('INFO', logger='sahayak')
    client.post(f'/api/session/{SESSION}')
    (line,) = lines(caplog)
    assert re.fullmatch(
        r'\[[^]]+\] - INFO - POST /api/session/\{session_id\} - 200 OK - \[calls=2, in=300, cached=100, out=20, tot=320\] - \d+\.\d\ds', line
    )


def test_tokens_are_left_out_without_an_llm_call(client, caplog):
    caplog.set_level('INFO', logger='sahayak')
    client.post(f'/api/session/{SESSION}')
    client.get('/plain')
    assert re.search(r'GET /plain - 200 OK - \d', lines(caplog)[-1])


def test_usage_outside_a_request_is_ignored():
    record_llm_usage({'input_tokens': 1})


@pytest.mark.parametrize('kind,status,code', [
    ('llm', 503, 'llm_unavailable'), ('db', 503, 'database_unavailable'), ('bug', 500, 'internal_error'),
])
def test_errors_are_safe(client, caplog, kind, status, code):
    response = client.get(f'/fail/{kind}')
    assert response.status_code == status and response.json()['error']['code'] == code
    text = '\n'.join(lines(caplog)) + response.text
    assert 'hunter2' not in text and '90000' not in text and 'SELECT' not in text
    assert caplog.records[-1].levelno == logging.ERROR


def test_client_errors_are_warnings(client, caplog):
    response = client.post('/body', json={'count': 'my-secret'})
    assert response.json()['error'] == {
        'code': 'invalid_request',
        'message': 'count: Input should be a valid integer, unable to parse string as an integer',
    }
    client.get(f'/nothing/{SESSION}%0aFAKE')
    assert [record.levelno for record in caplog.records if record.name == 'sahayak'] == [logging.WARNING] * 2
    assert SESSION not in caplog.text and lines(caplog)[-1].count('\n') == 0
    assert logger.name == 'sahayak'
