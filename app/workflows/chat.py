"""Sessions and messages. A session ID is LangGraph's thread ID, and all its data is in the saved graph state."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

from langchain_core.messages import HumanMessage, RemoveMessage

from app.exceptions.errors import ContentBlockedError, RequestTimeoutError, SessionBusyError, SessionNotFoundError
from app.workflows.citations import cited_ids
from app.workflows.graph import new_turn


def _sources(text: str, schemes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [{'scheme_id': int(key), **schemes[key]} for key in cited_ids(text) if key in schemes]


class ChatService:
    def __init__(self, graph, timeout: float):
        self._graph = graph
        self._timeout = timeout
        self._busy: set[UUID] = set()  # Works within one server process.

    @staticmethod
    def _config(session_id: UUID) -> dict[str, Any]:
        return {'configurable': {'thread_id': str(session_id)}}

    async def _state(self, session_id: UUID) -> dict[str, Any]:
        snapshot = await self._graph.aget_state(self._config(session_id))
        if snapshot.created_at is None:
            raise SessionNotFoundError
        return snapshot.values

    async def create(self) -> UUID:
        session_id = uuid4()
        # Saved right away, so an unknown ID can be told apart from an empty session.
        await self._graph.aupdate_state(self._config(session_id), {'profile': {}, 'steps': []}, as_node='check')
        return session_id

    async def send(self, session_id: UUID, message: str) -> dict[str, Any]:
        if session_id in self._busy:
            raise SessionBusyError
        self._busy.add(session_id)
        config = self._config(session_id)
        question = HumanMessage(message, id=str(uuid4()))
        try:
            async with asyncio.timeout(self._timeout):
                await self._state(session_id)
                # Saved once at the end: intermediate steps are not needed again.
                state = await self._graph.ainvoke(new_turn(question), config, durability='exit')
        except ContentBlockedError:
            # Left in the history, it would be sent again and block every later message too.
            await self._graph.aupdate_state(
                config, {'messages': [RemoveMessage(question.id)], 'steps': []}, as_node='check'
            )
            raise
        except TimeoutError as exc:
            raise RequestTimeoutError from exc
        finally:
            self._busy.discard(session_id)
        reply = state['messages'][-1].text
        return {'reply': reply, 'sources': _sources(reply, state.get('schemes', {}))}

    async def history(self, session_id: UUID) -> dict[str, Any]:
        state = await self._state(session_id)
        schemes = state.get('schemes', {})
        messages = [
            {'role': 'user', 'text': message.text, 'sources': []} if isinstance(message, HumanMessage)
            else {'role': 'assistant', 'text': message.text, 'sources': _sources(message.text, schemes)}
            for message in state.get('messages', [])
        ]
        return {'messages': messages, 'profile': state.get('profile', {})}

    async def delete(self, session_id: UUID) -> None:
        if session_id in self._busy:
            raise SessionBusyError
        await self._state(session_id)
        await self._graph.checkpointer.adelete_thread(str(session_id))
