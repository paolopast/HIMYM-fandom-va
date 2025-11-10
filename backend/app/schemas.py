from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel


class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[str] = None


class Message(BaseModel):
    role: str
    content: str


class Conversation(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    messages: List[Message]


class ContextInfo(BaseModel):
    id: Optional[str] = None
    page_title: Optional[str] = None
    url: Optional[str] = None


class ChatResponse(BaseModel):
    conversation_id: str
    assistant_message: str
    contexts: List[ContextInfo]
    conversation: Conversation


class ConversationSummary(BaseModel):
    id: str
    title: str
    updated_at: str
    message_count: int
