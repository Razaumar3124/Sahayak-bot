"""Chat page for testing the Sahayak API locally: `uv run streamlit run streamlit_app.py`."""

import streamlit as st

from ui import components
from ui.client import ApiClient, ApiResult
from ui.config import MAX_MESSAGE_LENGTH

NEW_TITLE = 'New conversation'


@st.cache_resource
def api() -> ApiClient:
    return ApiClient()


@st.cache_resource
def conversations() -> dict[str, str]:
    """Session ID -> title. The API cannot list sessions, so IDs are kept here until Streamlit stops."""
    return {}


@st.cache_data(ttl=5, show_spinner=False)
def health() -> ApiResult:
    return api().health()


state = st.session_state
state.setdefault('active', None)  # ID of the open conversation; None means one is created with the first message.
state.setdefault('pending', None)  # Message waiting to be sent. Set once per submit, so a rerun cannot resend it.
state.setdefault('failed', None)  # Message that got no answer.
state.setdefault('error', None)
state.setdefault('last', None)  # Result of the last action, for the debug panel.


def ask(message: str) -> None:
    state.pending, state.failed, state.error = message, None, None


def submit() -> None:
    if state.question.strip():
        ask(state.question.strip())


def open_conversation(session_id: str | None) -> None:
    state.active, state.failed, state.error = session_id, None, None


def forget(session_id: str) -> None:
    conversations().pop(session_id, None)
    if state.active == session_id:
        state.active = None


def delete_conversation(session_id: str) -> None:
    state.last = result = api().delete_session(session_id)
    state.error = None
    if result.error and not result.session_missing:
        state.error = result.error
    else:
        state.failed = None
        forget(session_id)


def send(message: str) -> None:
    if state.active is None:
        state.last = created = api().create_session()
        if created.error:
            state.error, state.failed = created.error, message
            return
        state.active = created.body['session_id']
        conversations()[state.active] = NEW_TITLE
    state.last = result = api().send_message(state.active, message)
    if result.error:
        state.error, state.failed = result.error, message
        if result.session_missing:
            forget(state.active)


def load_history() -> dict:
    if state.active is None:
        return {'messages': [], 'profile': None}
    result = api().history(state.active)
    if result.error:
        state.error, state.last = result.error, result
        if result.session_missing:
            forget(state.active)
        return {'messages': [], 'profile': None}
    first = next((item['text'] for item in result.body['messages'] if item['role'] == 'user'), None)
    if first:
        conversations()[state.active] = first
    return result.body


def sidebar(busy: bool, profile: dict | None, has_messages: bool) -> None:
    with st.sidebar:
        st.button(
            NEW_TITLE, icon=':material/add:', on_click=open_conversation, args=(None,), disabled=busy, width='stretch'
        )
        for number, (session_id, title) in enumerate(reversed(list(conversations().items()))):
            name, remove = st.columns([5, 1], vertical_alignment='center')
            name.button(
                title if len(title) <= 32 else title[:31] + '…', key=f'open-{number}', on_click=open_conversation,
                args=(session_id,), type='primary' if session_id == state.active else 'secondary', disabled=busy,
                width='stretch',
            )
            remove.button(
                '', icon=':material/delete:', key=f'delete-{number}', help='Delete permanently', type='tertiary',
                on_click=delete_conversation, args=(session_id,), disabled=busy,
            )
        with st.expander('Sample questions', expanded=not has_messages):
            components.sample_questions(ask, busy)
        if st.toggle('Debug'):
            components.debug_panel(health(), state.last, state.active, profile)


st.set_page_config(page_title='Sahayak Bot', page_icon=':material/account_balance:')
history = load_history()
busy = state.pending is not None
messages = history['messages']
sidebar(busy, history['profile'], bool(messages))

st.title('Sahayak Bot')
st.caption('Government schemes in Maharashtra. Ask in English, मराठी or Roman Marathi.')
for item in messages:
    components.message(item['role'], item['text'], item['sources'])
if state.error:
    st.error(state.error)
    if state.failed:
        st.button('Try again', on_click=ask, args=(state.failed,), help=state.failed)
st.chat_input(
    'Type your question', key='question', on_submit=submit, max_chars=MAX_MESSAGE_LENGTH, disabled=busy
)

if busy:
    # Cleared before sending: if this run is interrupted, the message is not sent a second time.
    question, state.pending = state.pending, None
    components.message('user', question, [])
    with st.chat_message('assistant'), st.spinner('Searching schemes…'):
        send(question)
    st.rerun()
