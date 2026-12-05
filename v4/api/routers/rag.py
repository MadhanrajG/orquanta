"""
OrQuanta Phase 6 — RAG / Document Intelligence API Router

Endpoints:
  POST   /api/v1/rag/documents          Ingest a document (text content)
  GET    /api/v1/rag/documents          List documents for org
  GET    /api/v1/rag/documents/{id}     Get document + chunks
  DELETE /api/v1/rag/documents/{id}     Delete document (tenant-scoped)
  POST   /api/v1/rag/search             Semantic search over document chunks
  POST   /api/v1/rag/query              RAG question-answering (search + generate)

Auth: Bearer JWT required. Tenant isolation enforced by organization_id.
"""

from __future__ import annotations

import hashlib
import os
import re
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..middleware.auth import get_current_user
from ...database.rag_persistence import (
    create_document,
    list_documents,
    get_document,
    delete_document,
    add_chunk,
    get_chunks_for_document,
    delete_chunks_for_document,
)
from ...inference.rag_processing import chunk_text, hash_content
from ...inference.gateway import route_inference_request, InferenceError

logger = logging.getLogger("orquanta.api.rag")
router = APIRouter(prefix="/api/v1/rag", tags=["RAG / Document Intelligence"])

# Retrieval is lexical (term-frequency ranking over the organisation's own
# chunks in SQL). There is no embedding model wired in yet; responses say so
# via retrieval_mode so clients never mistake this for semantic search.
RAG_MAX_DOCUMENT_CHARS = int(os.getenv("RAG_MAX_DOCUMENT_CHARS", "1000000"))
RAG_MAX_SEARCH_CHUNKS = int(os.getenv("RAG_MAX_SEARCH_CHUNKS", "5000"))
_TOKEN = re.compile(r"\w+")


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class DocumentIngestRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=255, description="Document filename")
    content: str = Field(..., min_length=1, max_length=RAG_MAX_DOCUMENT_CHARS, description="Document text content")
    content_type: str = Field("text/plain", max_length=100, description="MIME type")


class DocumentResponse(BaseModel):
    id: str
    organization_id: str
    user_id: str
    filename: str
    content_type: str
    size_bytes: int
    chunk_count: int
    status: str
    created_at: str
    updated_at: str


class ChunkResponse(BaseModel):
    id: str
    document_id: str
    chunk_index: int
    content: str
    content_hash: str
    embedding_key: Optional[str]
    created_at: str


class DocumentDetailResponse(BaseModel):
    document: DocumentResponse
    chunks: list[ChunkResponse]


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, description="Search query")
    document_id: Optional[str] = Field(None, description="Limit search to a specific document")
    n_results: int = Field(5, ge=1, le=20, description="Maximum results to return")
    mode: Optional[str] = Field(None, description="Search mode: 'lexical' (default), 'semantic', or 'auto'")


class SearchResult(BaseModel):
    chunk_id: str
    document_id: str
    document_filename: str
    chunk_index: int
    content: str
    relevance_score: float


class SearchResponse(BaseModel):
    results: list[SearchResult]
    retrieval_mode: str = "lexical"


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1, description="Question to answer")
    document_id: Optional[str] = Field(None, description="Limit context to a specific document")
    model: str = Field("llama-3.1-8b-groq", description="OrQuanta model ID for answer generation")
    n_results: int = Field(5, ge=1, le=10, description="Number of context chunks to retrieve")


class QueryResponse(BaseModel):
    answer: str
    model: str
    provider: str
    sources: list[SearchResult]
    usage: dict[str, Any]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _org_id(user: dict[str, Any]) -> str:
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User has no organization.",
        )
    return org_id


def _user_id(user: dict[str, Any]) -> str:
    return user.get("sub", "")


# ---------------------------------------------------------------------------
# Document ingestion
# ---------------------------------------------------------------------------

@router.post(
    "/documents",
    response_model=DocumentResponse,
    status_code=201,
    summary="Ingest a document into the RAG knowledge base",
)
async def ingest_document(
    body: DocumentIngestRequest,
    user: dict = Depends(get_current_user),
):
    org_id = _org_id(user)
    user_id = _user_id(user)

    document_id = str(uuid.uuid4())
    size_bytes = len(body.content.encode("utf-8"))

    chunks = chunk_text(body.content)
    chunk_count = len(chunks)

    doc = create_document(
        document_id=document_id,
        organization_id=org_id,
        user_id=user_id,
        filename=body.filename,
        content_type=body.content_type,
        size_bytes=size_bytes,
        chunk_count=chunk_count,
    )

    # Persist chunks + embed into vector memory
    for idx, chunk_text_val in enumerate(chunks):
        chunk_id = str(uuid.uuid4())
        content_hash = hash_content(chunk_text_val)
        embedding_key = f"rag-{document_id}-{idx}"

        add_chunk(
            chunk_id=chunk_id,
            document_id=document_id,
            organization_id=org_id,
            user_id=user_id,
            chunk_index=idx,
            content=chunk_text_val,
            content_hash=content_hash,
            embedding_key=embedding_key,
        )


    return DocumentResponse(**doc)


@router.get(
    "/documents",
    response_model=list[DocumentResponse],
    summary="List documents for the current organization",
)
async def list_organization_documents(
    user: dict = Depends(get_current_user),
):
    org_id = _org_id(user)
    user_id = _user_id(user) or None
    docs = list_documents(organization_id=org_id, user_id=user_id)
    return [DocumentResponse(**d) for d in docs]


@router.get(
    "/documents/{document_id}",
    response_model=DocumentDetailResponse,
    summary="Get a document and its chunks (tenant-scoped)",
)
async def get_document_detail(
    document_id: str,
    user: dict = Depends(get_current_user),
):
    org_id = _org_id(user)
    doc = get_document(document_id, org_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    chunks = get_chunks_for_document(document_id, org_id)
    return DocumentDetailResponse(
        document=DocumentResponse(**doc),
        chunks=[ChunkResponse(**c) for c in chunks],
    )


@router.delete(
    "/documents/{document_id}",
    status_code=204,
    summary="Delete a document and all its chunks (tenant-scoped)",
)
async def delete_organization_document(
    document_id: str,
    user: dict = Depends(get_current_user),
):
    org_id = _org_id(user)
    ok = delete_document(document_id, org_id)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return None


# ---------------------------------------------------------------------------
# Semantic search
# ---------------------------------------------------------------------------

@router.post(
    "/search",
    response_model=SearchResponse,
    summary="Semantic search over ingested document chunks",
)
async def semantic_search(
    body: SearchRequest,
    user: dict = Depends(get_current_user),
):
    org_id = _org_id(user)
    user_id = _user_id(user)

    from ...database.rag_persistence import get_chunks_for_document, list_documents

    if body.document_id:
        doc = get_document(body.document_id, org_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found.")
        docs = [doc]
    else:
        docs = list_documents(organization_id=org_id, user_id=user_id)

    query_terms = {t for t in _TOKEN.findall(body.query.lower()) if len(t) > 1}
    budget = RAG_MAX_SEARCH_CHUNKS
    collected: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for d in docs:
        if budget <= 0:
            break
        for c in get_chunks_for_document(d["id"], org_id)[:budget]:
            budget -= 1
            collected.append((d, c))

    requested_mode = (body.mode or "lexical").strip().lower()
    if requested_mode in ("semantic", "auto") and collected:
        from ...inference.local_hf_adapter import discover_local_onnx_embeddings, generate_local_onnx_embeddings
        if discover_local_onnx_embeddings():
            try:
                texts = [body.query] + [c["content"] for _, c in collected]
                vecs = await generate_local_onnx_embeddings(texts, timeout_s=20.0)
                q_vec = vecs[0]
                q_norm = sum(x * x for x in q_vec) ** 0.5 or 1.0
                sem_scored: list[tuple[float, SearchResult]] = []
                for idx, (d, c) in enumerate(collected):
                    c_vec = vecs[idx + 1]
                    c_norm = sum(x * x for x in c_vec) ** 0.5 or 1.0
                    cos = sum(a * b for a, b in zip(q_vec, c_vec)) / (q_norm * c_norm)
                    score = round(max(0.0, float(cos)), 4)
                    sem_scored.append((score, SearchResult(
                        chunk_id=c["id"],
                        document_id=c["document_id"],
                        document_filename=d.get("filename", ""),
                        chunk_index=c["chunk_index"],
                        content=c["content"],
                        relevance_score=score,
                    )))
                sem_scored.sort(key=lambda x: (-x[0], x[1].document_id, x[1].chunk_index))
                return SearchResponse(
                    results=[r for _, r in sem_scored[: body.n_results]],
                    retrieval_mode="semantic_local_onnx",
                )
            except Exception as exc:
                logger.warning("[RAG] Local ONNX semantic search failed (%s); checking fallback", exc)
                if requested_mode == "semantic":
                    raise HTTPException(status_code=503, detail=f"Local semantic vector search failed: {exc}")
        elif requested_mode == "semantic":
            raise HTTPException(
                status_code=503,
                detail="Semantic search requested, but local ONNX embedding model is not cached on disk.",
            )

    scored: list[tuple[float, SearchResult]] = []
    for d, c in collected:
        tokens = _TOKEN.findall(c["content"].lower())
        if not tokens or not query_terms:
            continue
        hits = sum(1 for t in tokens if t in query_terms)
        coverage = len(query_terms & set(tokens)) / len(query_terms)
        if not hits:
            continue
        score = round(coverage * 0.7 + min(1.0, hits / (len(tokens) ** 0.5)) * 0.3, 4)
        scored.append((score, SearchResult(
            chunk_id=c["id"],
            document_id=c["document_id"],
            document_filename=d.get("filename", ""),
            chunk_index=c["chunk_index"],
            content=c["content"],
            relevance_score=score,
        )))
    scored.sort(key=lambda x: (-x[0], x[1].document_id, x[1].chunk_index))
    results = [r for _, r in scored[: body.n_results]]
    return SearchResponse(results=results, retrieval_mode="lexical")


# ---------------------------------------------------------------------------
# RAG question-answering
# ---------------------------------------------------------------------------

@router.post(
    "/query",
    response_model=QueryResponse,
    summary="RAG question-answering: search chunks, then generate an answer",
)
async def rag_query(
    body: QueryRequest,
    user: dict = Depends(get_current_user),
):
    org_id = _org_id(user)
    user_id = _user_id(user)

    # 1) Retrieve relevant chunks
    search_resp = await semantic_search(
        SearchRequest(
            query=body.query,
            document_id=body.document_id,
            n_results=body.n_results,
        ),
        user,
    )
    sources = search_resp.results

    # 2) Build context from sources
    if sources:
        context_parts = []
        for s in sources:
            context_parts.append(
                f"[Source: {s.document_filename or 'unknown'} (chunk {s.chunk_index})]\n{s.content}"
            )
        context = "\n\n".join(context_parts)
    else:
        context = "No relevant document content found."

    # 3) Generate answer via inference gateway
    messages = [
        {
            "role": "system",
            "content": (
                "You are a helpful assistant answering questions based on provided document context. "
                "Answer using only the information in the context. If the context does not contain "
                "enough information, say so. Cite sources by filename when possible."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Context:\n{context}\n\n"
                f"Question: {body.query}\n\n"
                "Answer:"
            ),
        },
    ]

    tenant = {"org_id": org_id, "user_id": user_id}
    try:
        result = await route_inference_request(
            model_id=body.model,
            messages=messages,
            stream=False,
            max_tokens=1024,
            temperature=0.3,
            tenant=tenant,
        )
    except InferenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )

    x = result.get("x_orquanta", {}) or {}
    usage = result.get("usage", {}) or {}

    return QueryResponse(
        answer=result.get("choices", [{}])[0].get("message", {}).get("content", ""),
        model=x.get("model_id", body.model),
        provider=x.get("provider", "unknown"),
        sources=sources,
        usage={
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
            "cost_usd": x.get("cost_usd", 0.0),
        },
    )
