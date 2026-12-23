from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, StringConstraints

from app.config import MAX_MESSAGE_LENGTH


class MessageRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_LENGTH)]


class Source(BaseModel):
    scheme_id: int
    name: str
    url: str | None


class SessionResponse(BaseModel):
    session_id: UUID


class ReplyResponse(BaseModel):
    """`reply` marks each scheme as `[#ID]`; `sources` has one entry per marked scheme."""

    reply: str
    sources: list[Source]


class HistoryMessage(BaseModel):
    role: Literal['user', 'assistant']
    text: str
    sources: list[Source]


class HistoryResponse(BaseModel):
    messages: list[HistoryMessage]
    profile: dict[str, Any]
