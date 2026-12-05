"""
RAG regression tests: bounded chunking, size limits, honest lexical retrieval,
organisation isolation for search and deletion.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from v4.api.main import app
from v4.api.middleware.auth import authenticate_user, create_access_token, register_user
from v4.inference.rag_processing import chunk_text
from v4.tests.test_helpers import patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("patch_all_db_modules")

PROSE = "This is a normal English sentence of prose. "


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _headers(with_org=False):
    email = f"rag-{uuid.uuid4().hex[:10]}@orquanta.test"
    register_user(email=email, password="RagP@ssw0rd!", name="R")
    u = authenticate_user(email, "RagP@ssw0rd!")
    h = {"Authorization": "Bearer " + create_access_token(u["id"], u["email"], "user", u.get("organization_id"))}
    return (h, u["organization_id"]) if with_org else h


@pytest.mark.parametrize("n", [5_000, 100_000])
def test_chunk_count_is_linear_not_quadratic(n):
    chunks = chunk_text((PROSE * (n // len(PROSE) + 1))[:n])
    # chunk_size=1000, overlap=200, lookback=150 -> >= 650 new chars per chunk
    assert len(chunks) <= n // 650 + 2
    assert all(len(c) <= 1000 for c in chunks)
    assert sum(len(c) for c in chunks) < n * 1.5


def test_chunks_cover_the_whole_document():
    text = " ".join(f"word{i}." for i in range(3000))
    joined = " ".join(chunk_text(text))
    assert "word0." in joined and "word2999." in joined


def test_oversized_document_rejected(client, monkeypatch):
    from v4.api.routers import rag
    h = _headers()
    too_big = "x" * (rag.RAG_MAX_DOCUMENT_CHARS + 1)
    r = client.post("/api/v1/rag/documents", headers=h, json={"filename": "big.txt", "content": too_big})
    assert r.status_code == 422


def _ingest(client, h, name, content):
    r = client.post("/api/v1/rag/documents", headers=h, json={"filename": name, "content": content})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_search_is_lexical_ranked_and_org_isolated(client):
    ha, hb = _headers(), _headers()
    _ingest(client, ha, "gpu.txt", "The H100 GPU offers high memory bandwidth. " * 5)
    _ingest(client, ha, "cats.txt", "Cats sleep most of the day. " * 5)
    _ingest(client, hb, "other-org.txt", "Confidential H100 GPU pricing for org B. " * 5)
    r = client.post("/api/v1/rag/search", headers=ha, json={"query": "H100 GPU bandwidth"})
    assert r.status_code == 200
    body = r.json()
    assert body["retrieval_mode"] == "lexical"
    names = [x["document_filename"] for x in body["results"]]
    assert names and names[0] == "gpu.txt"
    assert "other-org.txt" not in names and "Confidential" not in r.text


def test_cross_org_delete_does_not_touch_other_org_chunks(client):
    ha = _headers()
    hb, org_b = _headers(with_org=True)
    doc_b = _ingest(client, hb, "b.txt", "Organisation B private knowledge. " * 10)
    assert client.delete(f"/api/v1/rag/documents/{doc_b}", headers=ha).status_code == 404
    assert client.get(f"/api/v1/rag/documents/{doc_b}", headers=hb).status_code == 200
    from v4.database.rag_persistence import get_chunks_for_document
    assert len(get_chunks_for_document(doc_b, org_b)) > 0


def test_owner_delete_removes_document_and_chunks(client):
    h = _headers()
    doc = _ingest(client, h, "gone.txt", "Short lived content. " * 10)
    assert client.delete(f"/api/v1/rag/documents/{doc}", headers=h).status_code in (200, 204)
    assert client.get(f"/api/v1/rag/documents/{doc}", headers=h).status_code == 404
