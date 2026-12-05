"""
OrQuanta Phase 1 — Conversations API Router

Endpoints:
  POST   /api/v1/conversations          Create a conversation
  GET    /api/v1/conversations          List conversations for a project
  GET    /api/v1/conversations/{id}     Get a conversation
  PUT    /api/v1/conversations/{id}     Update conversation title
  DELETE /api/v1/conversations/{id}     Delete a conversation

Auth: Bearer JWT required. User-level ownership enforced.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..middleware.auth import get_current_user
from ...database.workspace_persistence import (
    create_conversation,
    list_conversations,
    get_conversation,
    update_conversation_title,
    delete_conversation,
)

logger = logging.getLogger("orquanta.api.conversations")
router = APIRouter(prefix="/api/v1/conversations", tags=["Conversations"])


class ConversationCreateRequest(BaseModel):
    project_id: str = Field(..., min_length=1, description="Project ID")
    title: str = Field("New Conversation", min_length=1, max_length=200, description="Conversation title")


class ConversationUpdateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200, description="New conversation title")


class ConversationResponse(BaseModel):
    id: str
    project_id: str
    user_id: str
    organization_id: str
    title: str
    created_at: str
    updated_at: str


@router.post("", response_model=ConversationResponse, status_code=201, summary="Create a conversation")
@router.post("/", response_model=ConversationResponse, status_code=201, summary="Create a conversation")
async def create_conversation_endpoint(
    body: ConversationCreateRequest,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    organization_id = user.get("org_id")
    if not organization_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User has no organization.",
        )
    conversation = create_conversation(
        project_id=body.project_id,
        user_id=user_id,
        organization_id=organization_id,
        title=body.title,
    )
    return ConversationResponse(**conversation)


@router.get("")
@router.get("/", response_model=list[ConversationResponse], summary="List conversations for a project")
async def list_conversations_endpoint(
    project_id: str,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    conversations = list_conversations(project_id=project_id, user_id=user_id)
    return [ConversationResponse(**c) for c in conversations]


@router.get("/{conversation_id}", response_model=ConversationResponse, summary="Get a conversation")
async def get_conversation_endpoint(
    conversation_id: str,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    conversation = get_conversation(conversation_id=conversation_id, user_id=user_id)
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found or access denied.",
        )
    return ConversationResponse(**conversation)


@router.put("/{conversation_id}", response_model=ConversationResponse, summary="Update conversation title")
async def update_conversation_title_endpoint(
    conversation_id: str,
    body: ConversationUpdateRequest,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    success = update_conversation_title(
        conversation_id=conversation_id, user_id=user_id, title=body.title
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found or access denied.",
        )
    conversation = get_conversation(conversation_id=conversation_id, user_id=user_id)
    return ConversationResponse(**conversation)


@router.delete("/{conversation_id}", status_code=204, summary="Delete a conversation")
async def delete_conversation_endpoint(
    conversation_id: str,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    success = delete_conversation(conversation_id=conversation_id, user_id=user_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found or access denied.",
        )
