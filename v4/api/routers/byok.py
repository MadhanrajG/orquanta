# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta BYOK Credential API — Phase 3
========================================
REST endpoints for customer-owned provider credentials (Bring Your Own Key).

Security:
- All endpoints require authenticated JWT or API key.
- Tenant isolation: users can only manage credentials within their organization.
- Admins (role=admin/superadmin) can manage any organization's credentials.
- Never returns plaintext or encrypted credential material.
- Admin-scoped endpoints require the "admin" scope.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from ..middleware.auth import get_current_user, require_scope
from ...inference.byok_manager import (
    get_byok_manager,
    BYOKCredentialManager,
)
from ...inference.byok_encryption import (
    generate_encryption_key,
    get_encryption,
    mask_credential,
)

logger = logging.getLogger("orquanta.api.byok")

router = APIRouter(prefix="/api/v1/byok", tags=["BYOK Credentials"])


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------

class CredentialAddRequest(BaseModel):
    provider_id: str = Field(..., min_length=1, max_length=50, example="groq")
    credential_name: str = Field(..., min_length=1, max_length=200, example="Production Groq Key")
    plaintext_credential: str = Field(..., min_length=1, description="The raw provider API key (shown once at creation)")


class CredentialUpdateRequest(BaseModel):
    credential_name: Optional[str] = Field(None, min_length=1, max_length=200)
    plaintext_credential: Optional[str] = Field(None, min_length=1, description="New raw provider API key")


class CredentialResponse(BaseModel):
    id: str
    organization_id: str
    user_id: str
    provider_id: str
    credential_name: str
    key_version: int
    created_at: str
    updated_at: str
    is_active: bool
    last_validated: Optional[str]
    masked: str


class CredentialValidateResponse(BaseModel):
    valid: bool
    reason: str


class EncryptionKeyResponse(BaseModel):
    encryption_key: str
    note: str


class CredentialListResponse(BaseModel):
    credentials: list[CredentialResponse]
    total: int


# ---------------------------------------------------------------------------
# Authorization helper
# ---------------------------------------------------------------------------

def _user_org(user: dict[str, Any]) -> str:
    org = user.get("org_id")
    if not org:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User has no organization assigned.",
        )
    return org


def _is_admin(user: dict[str, Any]) -> bool:
    return user.get("role") in ("admin", "superadmin")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post(
    "/credentials",
    response_model=CredentialResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a BYOK provider credential",
)
async def add_credential(
    body: CredentialAddRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    manager: BYOKCredentialManager = Depends(get_byok_manager),
):
    """Encrypt and store a new provider credential for the user's organization.

    The plaintext credential is accepted once, encrypted at rest, and never
    returned in any response. Only the masked value is disclosed.
    """
    org_id = _user_org(current_user)
    user_id = current_user.get("sub", "")

    try:
        result = manager.add_credential(
            organization_id=org_id,
            user_id=user_id,
            provider_id=body.provider_id,
            credential_name=body.credential_name,
            plaintext_credential=body.plaintext_credential,
        )
    except RuntimeError as exc:
        # Encryption unavailable — fail closed
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except Exception as exc:
        logger.warning("[BYOK API] add_credential failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to store credential.",
        )

    return CredentialResponse(**result)


@router.get(
    "/credentials",
    response_model=CredentialListResponse,
    summary="List BYOK credentials (masked)",
)
async def list_credentials(
    current_user: dict[str, Any] = Depends(get_current_user),
    manager: BYOKCredentialManager = Depends(get_byok_manager),
    provider_id: Optional[str] = Query(default=None),
    organization_id: Optional[str] = Query(default=None),
    active_only: bool = Query(default=True),
):
    """List credentials visible to the caller.

    Non-admin users see only their own organization's credentials.
    Admins default to their own organization or may pass ?organization_id=.
    """
    user_id = current_user.get("sub", "")
    org_id = current_user.get("org_id")

    if _is_admin(current_user):
        target_org: Optional[str] = organization_id or org_id
    else:
        if not org_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User has no organization assigned.",
            )
        target_org = org_id

    if not target_org:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Organization context required to list credentials.",
        )

    credentials = manager.list_credentials(
        organization_id=target_org,
        user_id=user_id if not _is_admin(current_user) else None,
        provider_id=provider_id,
        active_only=active_only,
    )
    return CredentialListResponse(
        credentials=[CredentialResponse(**c) for c in credentials],
        total=len(credentials),
    )


@router.get(
    "/credentials/{credential_id}",
    response_model=CredentialResponse,
    summary="Get a BYOK credential (safe, masked)",
)
async def get_credential(
    credential_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    manager: BYOKCredentialManager = Depends(get_byok_manager),
):
    """Return a safe representation of a single credential (no secret material)."""
    org_id = current_user.get("org_id")
    user_id = current_user.get("sub", "")

    if _is_admin(current_user):
        # Admins must still specify org context for tenant isolation
        if not org_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin must have organization context.",
            )

    result = manager.get_credential_safe(credential_id=credential_id, organization_id=org_id)
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found or not accessible.",
        )
    return CredentialResponse(**result)


@router.put(
    "/credentials/{credential_id}",
    response_model=CredentialResponse,
    summary="Update a BYOK credential",
)
async def update_credential(
    credential_id: str,
    body: CredentialUpdateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    manager: BYOKCredentialManager = Depends(get_byok_manager),
):
    """Update a credential's name and/or plaintext value.

    Re-encrypts when a new value is provided.
    """
    org_id = current_user.get("org_id")
    user_id = current_user.get("sub", "")

    result = manager.update_credential(
        credential_id=credential_id,
        organization_id=org_id,
        user_id=user_id,
        credential_name=body.credential_name,
        plaintext_credential=body.plaintext_credential,
    )
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found or not accessible.",
        )
    return CredentialResponse(**result)


@router.delete(
    "/credentials/{credential_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete (hard) a BYOK credential",
)
async def delete_credential(
    credential_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    manager: BYOKCredentialManager = Depends(get_byok_manager),
):
    """Permanently delete a credential. Irreversible."""
    org_id = current_user.get("org_id")
    user_id = current_user.get("sub", "")

    success = manager.delete_credential(
        credential_id=credential_id,
        organization_id=org_id,
        user_id=user_id,
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found or not accessible.",
        )


@router.post(
    "/credentials/{credential_id}/revoke",
    response_model=CredentialResponse,
    summary="Revoke (soft) a BYOK credential",
)
async def revoke_credential(
    credential_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    manager: BYOKCredentialManager = Depends(get_byok_manager),
):
    """Soft-revoke a credential (is_active=0). Can be re-activated via update."""
    org_id = current_user.get("org_id")
    user_id = current_user.get("sub", "")

    success = manager.revoke_credential(
        credential_id=credential_id,
        organization_id=org_id,
        user_id=user_id,
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found or not accessible.",
        )
    result = manager.get_credential_safe(credential_id=credential_id, organization_id=org_id)
    return CredentialResponse(**result)


@router.post(
    "/credentials/{credential_id}/validate",
    response_model=CredentialValidateResponse,
    summary="Validate a stored BYOK credential",
)
async def validate_credential(
    credential_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    manager: BYOKCredentialManager = Depends(get_byok_manager),
):
    """Validate that a stored credential can be decrypted.

    Does NOT make a live provider call.
    """
    org_id = current_user.get("org_id")
    user_id = current_user.get("sub", "")

    result = manager.validate_credential(
        credential_id=credential_id,
        organization_id=org_id,
        user_id=user_id,
    )
    return CredentialValidateResponse(**result)


@router.get(
    "/encryption-key",
    response_model=EncryptionKeyResponse,
    summary="Generate a new encryption key (development only)",
)
async def generate_key(
    current_user: dict[str, Any] = Depends(require_scope("admin")),
):
    """Generate a new Fernet master key for ORQUANTA_ENCRYPTION_KEY.

    Restricted to admin scope. Print once and store securely.

    SECURITY: The key is returned in the response body. Only call this over
    HTTPS. The key can never be recovered after generation — re-encrypt all
    stored credentials if the key is lost or compromised.
    """
    return EncryptionKeyResponse(
        encryption_key=generate_encryption_key(),
        note="Set ORQUANTA_ENCRYPTION_KEY to this value. Store securely — cannot be recovered. "
             "Only transmit over HTTPS. Re-encrypt all stored credentials after key rotation.",
    )
