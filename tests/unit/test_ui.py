import json
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from ui import client as ui_client
from ui.client import ApiClient
from ui.components import reply_markdown

PAGE = Path(__file__).parents[2] / 'streamlit_app.py'
SOURCE = {'scheme_id': 203, 'name': 'PMEGP', 'url': 'https://a.gov.in/pmegp'}


class FakeApi:
    """Follows the real API contract and records the requests that change something."""

    def __init__(self):
        self.sessions = {}
        self.actions = []
        self.failure = None

    def __call__(self, request):
        if request.url.path == '/api/health':
            return httpx2.Response(200, json={'status': 'ok'})
        if request.method != 'GET':
            self.actions.append(request.method)
        session_id = request.url.path.removeprefix('/api/session').strip('/')
        if not session_id:
            session_id = str(uuid4())
            self.sessions[session_id] = []
            return httpx2.Response(201, json={'session_id': session_id})
        if session_id not in self.sessions:
            return self.error(404, 'session_not_found', 'This session does not exist. Start a new one.')
        if request.method == 'DELETE':
            del self.sessions[session_id]
            return httpx2.Response(204)
        if request.method == 'GET':
            return httpx2.Response(200, json={'messages': self.sessions[session_id], 'profile': {'age': 30}})
        if isinstance(self.failure, Exception):
            raise self.failure
        if self.failure:
            return self.failure
        reply = {'text': 'Try PMEGP [#203]', 'sources': [SOURCE]}
        self.sessions[session_id] += [
            {'role': 'user', 'text': json.loads(request.content)['message'], 'sources': []}, {'role': 'assistant', **reply},
        ]
        return httpx2.Response(200, json={'reply': reply['text'], 'sources': reply['sources']})

    @staticmethod
    def error(status, code, message):
        return httpx2.Response(status, json={'error': {'code': code, 'message': message}})


@pytest.fixture
def api(monkeypatch):
    fake = FakeApi()
    real = ApiClient
    monkeypatch.setattr(ui_client, 'ApiClient', lambda: real('http://test', httpx2.MockTransport(fake)))
    st.cache_resource.clear()
    st.cache_data.clear()
    yield fake
    st.cache_resource.clear()
    st.cache_data.clear()


def open_page():
    page = AppTest.from_file(str(PAGE), default_timeout=20).run()
    assert not page.exception
    return page


def shown(page):
    return [(m.name, (m.text or m.markdown)[0].value) for m in page.chat_message]


def test_chat_is_sent_once_and_read_from_the_api(api):
    page = open_page()
    assert api.actions == []  # Opening the page does not create an empty session.
    page.chat_input[0].set_value('मला कर्ज हवे').run()
    assert shown(page) == [('user', 'मला कर्ज हवे'), ('assistant', 'Try PMEGP [#203](<https://a.gov.in/pmegp>)')]
    page.run()
    page.run()
    assert api.actions == ['POST', 'POST'] and not page.chat_input[0].disabled
    (session_id,) = api.sessions
    api.sessions[session_id][1]['text'] = 'Changed in the backend'
    assert shown(page.run())[1] == ('assistant', 'Changed in the backend')


def test_switch_and_delete_conversations(api):
    page = open_page()
    page.chat_input[0].set_value('first').run()
    page.sidebar.button[0].click().run()
    assert shown(page) == []
    page.chat_input[0].set_value('second').run()
    page.button(key='open-1').click().run()
    assert shown(page)[0] == ('user', 'first')
    assert page.button(key='open-1').label == 'first'
    page.button(key='delete-1').click().run()
    assert len(api.sessions) == 1 and shown(page) == [] and not page.error
    # A page reload keeps the list.
    assert open_page().button(key='open-0').label == 'second'


@pytest.mark.parametrize('failure,text', [
    (httpx2.ConnectError('x'), 'Cannot reach the backend'), (httpx2.ReadTimeout('x'), 'did not answer in time'),
    (httpx2.RemoteProtocolError('x'), 'connection to the backend was lost'),
    (FakeApi.error(503, 'llm_unavailable', 'The assistant is temporarily unavailable.'), 'temporarily unavailable'),
    (httpx2.Response(502, text='<html>'), 'unexpected response (HTTP 502)'),
    (httpx2.Response(500, json=['x']), 'unexpected response (HTTP 500)'),
])
def test_errors_are_shown_and_can_be_retried(api, failure, text):
    page = open_page()
    api.failure = failure
    page.chat_input[0].set_value('hello').run()
    assert text in page.error[0].value and not page.exception
    api.failure = None
    next(button for button in page.button if button.label == 'Try again').click().run()
    assert not page.error and shown(page)[0] == ('user', 'hello')
    assert api.actions == ['POST'] * 3  # Create, failed send, retry.


def test_session_removed_in_the_backend(api):
    page = open_page()
    page.chat_input[0].set_value('hello').run()
    api.sessions.clear()
    page.run()
    assert 'does not exist' in page.error[0].value
    page.chat_input[0].set_value('again').run()
    assert not page.error and shown(page)[0] == ('user', 'again')


def test_session_id_is_visible_only_in_debug(api):
    page = open_page()
    page.chat_input[0].set_value('hello').run()
    (session_id,) = api.sessions
    assert session_id not in f'{page.main}{page.sidebar}'
    page.toggle[0].set_value(True).run()
    assert page.code[0].value == session_id
    assert [metric.label for metric in page.metric] == ['HTTP status', 'Time'] and page.metric[0].value == '200'
    assert json.loads(page.json[-1].value)['reply'] == 'Try PMEGP [#203]'


def test_sample_question(api):
    page = open_page()
    page.button[1].click().run()
    assert len(api.actions) == 2 and shown(page)[0][0] == 'user'


def test_reply_markdown():
    assert reply_markdown('A [#203] $5 and $6 [#9]', [SOURCE]) == 'A [#203](<https://a.gov.in/pmegp>) \\$5 and \\$6 #9'
