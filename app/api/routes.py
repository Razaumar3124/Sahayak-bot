from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text

from app.api.models import HistoryResponse, MessageRequest, ReplyResponse, SessionResponse
from app.workflows.chat import ChatService

router = APIRouter(prefix='/api')


def chat_service(request: Request) -> ChatService:
    return request.app.state.chat


Chat = Annotated[ChatService, Depends(chat_service)]


@router.post('/session', status_code=201)
async def create_session(chat: Chat) -> SessionResponse:
    """Start a conversation. Keep the ID private: anyone holding it can read the conversation."""
    return SessionResponse(session_id=await chat.create())


@router.post('/session/{session_id}')
async def send_message(session_id: UUID, body: MessageRequest, chat: Chat) -> ReplyResponse:
    return ReplyResponse.model_validate(await chat.send(session_id, body.message))


@router.get('/session/{session_id}')
async def get_history(session_id: UUID, chat: Chat) -> HistoryResponse:
    return HistoryResponse.model_validate(await chat.history(session_id))


@router.delete('/session/{session_id}', status_code=204)
async def delete_session(session_id: UUID, chat: Chat) -> None:
    """Permanently delete the conversation and the facts saved with it."""
    await chat.delete(session_id)


@router.get('/health')
async def health(request: Request) -> dict[str, str]:
    async with request.app.state.engine.connect() as conn:
        await conn.execute(text('SELECT 1'))
    return {'status': 'ok'}
