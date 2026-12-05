"""
OrQuanta Phase 1 — Messages API Router

Endpoints:
  POST   /api/v1/messages          Create a message in a conversation
  GET    /api/v1/messages          List messages for a conversation

Auth: Bearer JWT required. User-level ownership enforced.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..middleware.auth import get_current_user
from ...database.workspace_persistence import (
    create_message,
    list_messages,
    get_conversation,
)

logger = logging.getLogger("orquanta.api.messages")
router = APIRouter(prefix="/api/v1/messages", tags=["Messages"])


class MessageCreateRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, description="Conversation ID")
    role: str = Field(..., pattern="^(user|assistant|system)$", description="Message role")
    content: str = Field(..., min_length=1, max_length=50000, description="Message content")
    model: str | None = Field(None, max_length=100, description="Model used")
    provider: str | None = Field(None, max_length=50, description="Provider used")
    input_tokens: int | None = Field(None, ge=0, description="Input token count")
    output_tokens: int | None = Field(None, ge=0, description="Output token count")
    total_tokens: int | None = Field(None, ge=0, description="Total token count")
    cost_usd: float = Field(0.0, ge=0, description="Cost in USD")


class MessageResponse(BaseModel):
    id: str
    conversation_id: str
    user_id: str
    role: str
    content: str
    model: str | None = None
    provider: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cost_usd: float = 0.0
    created_at: str


@router.post("", response_model=MessageResponse, status_code=201, summary="Create a message")
@router.post("/", response_model=MessageResponse, status_code=201, summary="Create a message")
async def create_message_endpoint(
    body: MessageCreateRequest,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    organization_id = user.get("org_id")
    # Verify conversation exists and user owns it
    conversation = get_conversation(conversation_id=body.conversation_id, user_id=user_id, organization_id=organization_id)
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found or access denied.",
        )
    message = create_message(
        conversation_id=body.conversation_id,
        user_id=user_id,
        role=body.role,
        content=body.content,
        model=body.model,
        provider=body.provider,
        input_tokens=body.input_tokens,
        output_tokens=body.output_tokens,
        total_tokens=body.total_tokens,
        cost_usd=body.cost_usd,
    )
    return MessageResponse(**message)


@router.get("")
@router.get("/", response_model=list[MessageResponse], summary="List messages for a conversation")
async def list_messages_endpoint(
    conversation_id: str,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    organization_id = user.get("org_id")
    # Verify conversation exists and user owns it
    conversation = get_conversation(conversation_id=conversation_id, user_id=user_id, organization_id=organization_id)
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found or access denied.",
        )
    messages = list_messages(conversation_id=conversation_id, user_id=user_id)
    return [MessageResponse(**m) for m in messages]
