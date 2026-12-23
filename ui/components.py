"""Parts of the page. They draw what they are given and hold no application state."""

import re
from collections.abc import Callable
from typing import Any

import streamlit as st

from ui.client import ApiResult
from ui.config import SAMPLE_QUESTIONS


def _escape(text: str) -> str:
    return re.sub(r'([\\\[\]*_`$])', r'\\\1', text)


def reply_markdown(text: str, sources: list[dict[str, Any]]) -> str:
    """The reply with each `[#ID]` mark linked to the scheme's official page."""
    urls = {str(source['scheme_id']): source['url'] for source in sources if source['url']}
    # Streamlit would show text between two dollar signs as a formula.
    text = re.sub(r'(?<!\\)\$', r'\\$', text)
    return re.sub(r'\[#(\d+)\]', lambda m: f'[#{m[1]}](<{urls[m[1]]}>)' if m[1] in urls else f'#{m[1]}', text)


def message(role: str, text: str, sources: list[dict[str, Any]]) -> None:
    with st.chat_message(role):
        if role == 'user':
            st.text(text)  # Shown exactly as typed.
            return
        st.markdown(reply_markdown(text, sources))
        if sources:
            links = [
                f'- #{source["scheme_id"]} '
                + (f'[{_escape(source["name"])}](<{source["url"]}>)' if source['url']
                   else f'{_escape(source["name"])} (no working link recorded)')
                for source in sources
            ]
            st.caption('Official sources\n' + '\n'.join(links))


def sample_questions(ask: Callable[[str], None], disabled: bool) -> None:
    for group, questions in SAMPLE_QUESTIONS.items():
        st.caption(group)
        for question in questions:
            st.button(question, on_click=ask, args=(question,), disabled=disabled, width='stretch')


def debug_panel(
    health: ApiResult, last: ApiResult | None, session_id: str | None, profile: dict[str, Any] | None
) -> None:
    if health.error:
        st.error(f'Backend: {health.error}')
    else:
        st.success(f'Backend: healthy ({health.seconds * 1000:.0f} ms)')
    st.caption('Session ID')
    st.code(session_id or 'none', language=None, wrap_lines=True)
    if profile is not None:
        st.caption('Saved facts')
        st.json(profile)
    if last:
        st.caption(f'Last request: {last.action}')
        left, right = st.columns(2)
        left.metric('HTTP status', last.status or 'none')
        right.metric('Time', f'{last.seconds:.2f} s')
        st.caption('Tokens: not in the API response; see the backend log.')
        with st.expander('Raw response'):
            st.json(last.body if last.body is not None else {'body': None, 'error': last.error})
