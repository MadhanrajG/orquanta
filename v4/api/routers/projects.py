"""
OrQuanta Phase 1 — Projects API Router

Endpoints:
  POST   /api/v1/projects          Create a project
  GET    /api/v1/projects          List projects for the current user
  GET    /api/v1/projects/{id}     Get a project
  PUT    /api/v1/projects/{id}     Rename a project
  DELETE /api/v1/projects/{id}     Soft-delete a project

Auth: Bearer JWT required. Project-level ownership enforced.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..middleware.auth import get_current_user
from ...database.workspace_persistence import (
    create_project,
    list_projects,
    get_project,
    rename_project,
    delete_project,
)

logger = logging.getLogger("orquanta.api.projects")
router = APIRouter(prefix="/api/v1/projects", tags=["Projects"])


class ProjectCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200, description="Project name")
    description: str | None = Field(None, max_length=1000, description="Optional description")


class ProjectUpdateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200, description="New project name")


class ProjectResponse(BaseModel):
    id: str
    organization_id: str
    user_id: str
    name: str
    description: str | None = None
    is_active: bool
    created_at: str
    updated_at: str


@router.post("", response_model=ProjectResponse, status_code=201, summary="Create a project")
@router.post("/", response_model=ProjectResponse, status_code=201, summary="Create a project")
async def create_project_endpoint(
    body: ProjectCreateRequest,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    organization_id = user.get("org_id")
    if not organization_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User has no organization.",
        )
    project = create_project(
        organization_id=organization_id,
        user_id=user_id,
        name=body.name,
        description=body.description,
    )
    return ProjectResponse(**project)


@router.get("")
@router.get("/", response_model=list[ProjectResponse], summary="List projects")
async def list_projects_endpoint(user: dict = Depends(get_current_user)):
    user_id = user["sub"]
    organization_id = user.get("org_id")
    projects = list_projects(user_id=user_id, organization_id=organization_id)
    return [ProjectResponse(**p) for p in projects]


@router.get("/{project_id}", response_model=ProjectResponse, summary="Get a project")
async def get_project_endpoint(
    project_id: str,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    organization_id = user.get("org_id")
    project = get_project(project_id=project_id, user_id=user_id, organization_id=organization_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found or access denied.",
        )
    return ProjectResponse(**project)


@router.put("/{project_id}", response_model=ProjectResponse, summary="Rename a project")
async def rename_project_endpoint(
    project_id: str,
    body: ProjectUpdateRequest,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    organization_id = user.get("org_id")
    success = rename_project(project_id=project_id, user_id=user_id, name=body.name, organization_id=organization_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found or access denied.",
        )
    project = get_project(project_id=project_id, user_id=user_id, organization_id=organization_id)
    return ProjectResponse(**project)


@router.delete("/{project_id}", status_code=204, summary="Delete a project")
async def delete_project_endpoint(
    project_id: str,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    organization_id = user.get("org_id")
    success = delete_project(project_id=project_id, user_id=user_id, organization_id=organization_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found or access denied.",
        )
