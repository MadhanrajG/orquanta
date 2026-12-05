"""
OrQuanta — Usage Router Regression Tests
=========================================

Locks in the fix for a missing import in ``v4/api/routers/usage.py``: the
create-usage endpoint raised ``HTTPException`` when the caller had no
organisation, but ``HTTPException`` was never imported — producing a 500
``NameError`` instead of a clean 400. The import is now present.
"""

from __future__ import annotations

import os
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def test_usage_module_imports_http_exception():
    """The usage router module exposes HTTPException (import regression guard)."""
    import v4.api.routers.usage as usage

    assert hasattr(usage, "HTTPException")


@pytest.mark.asyncio
async def test_create_usage_without_org_raises_clean_400():
    """A user with no org_id gets HTTPException(400), never a NameError/500."""
    from v4.api.routers.usage import UsageRecordCreateRequest, create_usage_record_endpoint

    body = UsageRecordCreateRequest(
        organization_id="client-supplied-ignored",
        provider="groq",
        model="llama-3.1-8b-instant",
    )
    user = {"sub": "user-1"}  # no org_id in the authenticated identity

    with pytest.raises(HTTPException) as exc:
        await create_usage_record_endpoint(body, user=user)
    assert exc.value.status_code == 400