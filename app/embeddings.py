# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Embedding generation and semantic search for post-trip memories.

Uses Google GenAI SDK (`google.genai.Client`) with `gemini-embedding-001`
(768-dim output via `output_dimensionality`) for semantic embeddings. Falls
back gracefully when credentials are unavailable or on SQLite.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import CaseRepository
from app.settings import get_settings
from app.state_schema import CaseEmbeddingORM, SafariCase, _new_id, _utcnow

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_DIM = 768
CHUNK_MAX_CHARS = 1000
CHUNK_OVERLAP = 100
EMBED_BATCH_SIZE = 50


def _has_genai_credentials() -> bool:
    """Return True when Vertex AI ADC/runtime or a Gemini API key is configured."""
    settings = get_settings()
    adc_path = (
        os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
        or settings.GOOGLE_APPLICATION_CREDENTIALS
        or ""
    )
    adc_exists = bool(adc_path and os.path.exists(adc_path))
    vertex_ready = bool(
        settings.GOOGLE_GENAI_USE_VERTEXAI
        and settings.GOOGLE_CLOUD_PROJECT
        and (adc_exists or os.getenv("K_SERVICE"))
    )
    api_key_ready = bool(
        settings.GOOGLE_API_KEY or os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    )
    return vertex_ready or api_key_ready


def get_embedding_client():
    """Return a `google.genai.Client` or None if GenAI/Vertex credentials are unavailable.

    "Unavailable" covers both the SDK being absent and no usable GCP
    credentials/project being configured (e.g. local SQLite/test runs),
    so callers degrade to zero-vector fallbacks instead of crashing.
    """
    if not _has_genai_credentials():
        logger.warning("GenAI/Vertex AI credentials unavailable — embeddings disabled")
        return None
    try:
        from google import genai  # noqa: PLC0415

        return genai.Client()
    except Exception:
        logger.warning("Could not initialize google.genai.Client — embeddings disabled")
        return None


def chunk_text(
    text: str,
    max_chars: int = CHUNK_MAX_CHARS,
    overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    """Split text into overlapping chunks.

    Chunks on sentence boundaries (., !, ?) when possible, falls back to
    hard split at max_chars. Empty or short text returns a single chunk.
    """
    if not text.strip():
        return []
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        # Try to break at the last sentence boundary in the window
        if end < len(text):
            for sep in (". ", "! ", "? ", "\n\n", "\n", ".", " "):
                idx = text.rfind(sep, start + max_chars // 2, end)
                if idx != -1:
                    end = idx + len(sep.rstrip())
                    break
        chunks.append(text[start:end])
        start = end - overlap if end < len(text) else len(text)
    return chunks


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity between two equal-length vectors."""
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _build_trip_stats_text(case: SafariCase) -> str:
    """Synthesize a short, embeddable trip-stats summary from case state."""
    parts: list[str] = []
    sightings = case.sightings or []
    photo_count = sum(1 for s in sightings if s.photo)
    parts.append(f"Trip stats: {len(sightings)} sightings recorded, {photo_count} photos.")
    captured = [s.captured_at for s in sightings if s.captured_at is not None]
    if captured:
        parts.append(f"Trip span: {min(captured).date()} to {max(captured).date()}.")
    if case.trip_brief and case.trip_brief.summary:
        parts.append(f"Trip brief: {case.trip_brief.summary}")
    if case.client and case.client.name:
        parts.append(f"Client: {case.client.name}.")
    return " ".join(parts)


async def embed_text(text: str) -> list[float]:
    """Return a 768-dim embedding for ``text``.

    Falls back to a zero vector when Vertex AI is unavailable or the call fails.
    """
    return (await embed_batch([text]))[0]


async def embed_batch(texts: list[str]) -> list[list[float]]:
    """Embed ``texts`` in batches of ``EMBED_BATCH_SIZE`` per API call.

    Falls back to zero vectors when Vertex AI is unavailable or a call fails,
    so ingestion never crashes a background task on a transient API error.
    """
    if not texts:
        return []
    client = get_embedding_client()
    if client is None:
        logger.warning("embed_batch: Vertex AI unavailable — returning zero vectors")
        return [[0.0] * EMBEDDING_DIM for _ in texts]
    try:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBED_BATCH_SIZE):
            batch = texts[start : start + EMBED_BATCH_SIZE]
            if hasattr(client, "models"):
                from google.genai import types  # noqa: PLC0415

                response = await asyncio.to_thread(
                    client.models.embed_content,
                    model=EMBEDDING_MODEL,
                    contents=batch,
                    config=types.EmbedContentConfig(output_dimensionality=EMBEDDING_DIM),
                )
                results = response.embeddings or []
            else:
                # Backward-compatible test/mock duck-typing for legacy `.get_embeddings`
                results = await asyncio.to_thread(client.get_embeddings, batch)
            vectors.extend(list(r.values) for r in results)
        return vectors
    except Exception:
        logger.exception("embed_batch: GenAI/Vertex call failed — returning zero vectors")
        return [[0.0] * EMBEDDING_DIM for _ in texts]


async def search_memories(
    case_id: str, query: str, top_k: int, session: AsyncSession
) -> list[dict]:
    """Semantic search over a case's stored memory chunks.

    Embeds ``query`` and ranks all ``CaseEmbeddingORM`` rows for ``case_id`` by
    cosine similarity, returning the top ``top_k`` chunks as dicts with
    ``content``, ``source_kind`` and ``score``.

    On SQLite, vector search is unsupported without pgvector — logs a warning
    and returns an empty list.
    """
    dialect_name = session.bind.dialect.name if session.bind else "sqlite"
    if dialect_name == "sqlite":
        logger.warning("search_memories: SQLite lacks vector search — returning []")
        return []

    repo = CaseRepository(session)
    rows = await repo.get_embeddings(case_id, limit=500)
    if not rows:
        return []

    query_vec = await embed_text(query)
    scored: list[dict] = []
    for row in rows:
        emb = row.get("embedding")
        if not emb:
            continue
        scored.append(
            {
                "content": row["content"],
                "source_kind": row["source_kind"],
                "score": cosine_similarity(query_vec, emb),
            }
        )
    scored.sort(key=lambda d: d["score"], reverse=True)
    return scored[:top_k]


async def ingest_case_embeddings(case: SafariCase, session: AsyncSession) -> int:
    """Chunk, embed and store all post-trip memory content for ``case``.

    Sources: sighting notes, chat/message case events, and a synthesized trip
    stats summary. Content is chunked, embedded in batches, and persisted as
    ``CaseEmbeddingORM`` rows. Returns the number of rows stored. Intended as a
    one-time ingestion at POST_TRIP entry.
    """
    case_id = case.id
    chunks: list[tuple[str, str, str | None]] = []

    for sighting in case.sightings or []:
        if sighting.note and sighting.note.strip():
            for piece in chunk_text(sighting.note):
                chunks.append((piece, "sighting", sighting.id))

    repo = CaseRepository(session)
    events = await repo.list_events(case_id)
    for event in events:
        if "chat" in event.kind or "message" in event.kind:
            text = (
                event.detail
                or event.payload.get("message")
                or event.payload.get("text")
                or ""
            )
            if text.strip():
                for piece in chunk_text(text):
                    chunks.append((piece, "chat", event.id))

    stats_text = _build_trip_stats_text(case)
    if stats_text:
        for piece in chunk_text(stats_text):
            chunks.append((piece, "stat", None))

    if not chunks:
        return 0

    vectors = await embed_batch([c[0] for c in chunks])
    for (content, source_kind, source_id), vector in zip(chunks, vectors):
        session.add(
            CaseEmbeddingORM(
                id=_new_id(),
                case_id=case_id,
                content=content,
                embedding=vector,
                source_kind=source_kind,
                source_id=source_id,
                created_at=_utcnow(),
            )
        )
    await session.commit()
    return len(chunks)
