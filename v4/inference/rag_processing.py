"""
OrQuanta Phase 6 — RAG Document Processing

Text chunking utilities for document ingestion. No external dependencies
beyond the standard library — keeps ingestion lightweight and dependency-free.
"""

from __future__ import annotations

from typing import List

_BOUNDARY_LOOKBACK = 150


def chunk_text(
    text: str,
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
) -> List[str]:
    """Split text into overlapping chunks.

    Splits on sentence boundaries where possible, falling back to character
    boundaries. Each chunk is at most `chunk_size` characters. Consecutive
    chunks overlap by `chunk_overlap` characters to preserve context across
    chunk boundaries.

    Returns an empty list for empty input.
    """
    if chunk_overlap < 0 or chunk_size <= chunk_overlap + _BOUNDARY_LOOKBACK:
        raise ValueError("chunk_size must exceed chunk_overlap + boundary lookback")
    if not text or not text.strip():
        return []

    text = text.strip()
    chunks: List[str] = []
    start = 0
    text_len = len(text)

    while start < text_len:
        end = min(start + chunk_size, text_len)
        if end < text_len:
            # Prefer to end on a sentence boundary within the LAST
            # _BOUNDARY_LOOKBACK characters of the window, so every step
            # advances by at least chunk_size - overlap - lookback characters.
            floor = end - _BOUNDARY_LOOKBACK
            for candidate in range(end, floor, -1):
                if text[candidate - 1] in ".!?" and text[candidate].isspace():
                    end = candidate
                    break

        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= text_len:
            break
        start = end - chunk_overlap

    return chunks


def hash_content(content: str) -> str:
    """Return a short SHA-256-based hash of content for dedup."""
    import hashlib
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
