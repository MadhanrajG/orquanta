"""
OrQuanta — Database URL normalization regression tests.

Locks in the fix that lets the async ORM engine accept a synchronous
``postgresql+psycopg2://`` URL (as supplied by CI) by normalising it to
``postgresql+asyncpg://``. The synchronous persistence layer keeps using
psycopg2; only the async engine URL is rewritten.
"""

from __future__ import annotations

import importlib
import os
import sys

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _reload_models(database_url: str):
    os.environ["DATABASE_URL"] = database_url
    import v4.database.models as models

    importlib.reload(models)
    return models


@pytest.mark.parametrize(
    "given,expected",
    [
        ("postgresql+psycopg2://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        ("postgresql://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        ("postgres://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        ("sqlite:///./x.db", "sqlite+aiosqlite:///./x.db"),
    ],
)
def test_async_url_normalisation(given, expected):
    models = _reload_models(given)
    try:
        assert models.DATABASE_URL == expected
        # The async engine must construct without an InvalidRequestError.
        create_async_engine(models.DATABASE_URL)
    finally:
        os.environ.pop("DATABASE_URL", None)
        _reload_models("sqlite+aiosqlite:///./orquanta_local.db")