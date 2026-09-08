"""
Long-Term Memory Management using PostgreSQL pgvector.

Replaces the previous Mem0 + Qdrant implementation.  Embeddings are still
served by LM Studio (nomic-embed-text-v1.5) via the OpenAI-compatible
endpoint.  All vectors are stored in the ``memory_vectors`` table managed
by the :class:`~src.memory.db_models.MemoryVector` ORM model.

Backward-compatible shims
--------------------------
* :class:`LongTermMemory` — async class used by ``extraction/worker.py``
* ``memory`` module-level singleton — sync-callable object used by
  ``api/routes/memory.py``, ``agent/nodes/memory.py``, and tool files that
  call ``memory.add/search/delete/delete_all/reset`` inside
  ``asyncio.to_thread`` or directly from async FastAPI endpoints.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import uuid
from typing import Any

from openai import AsyncOpenAI
from sqlalchemy import delete as sa_delete
from sqlalchemy import select, text

from src.config.audit_log import audit_info, audit_warn
from src.config.config_loader import config
from src.memory.db_models import MemoryVector
from src.models.db import AsyncSessionLocal

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Embedding config
# ---------------------------------------------------------------------------

_embed_model: str = config.get_embedding_model_name()
_embed_url: str = config.get_embedding_base_url()

_embed_client = AsyncOpenAI(api_key="sk-dummy", base_url=_embed_url)

# Cosine distance threshold for semantic deduplication on add()
_DEDUP_THRESHOLD: float = 0.08  # < 0.08 => >92% similar → skip


# ---------------------------------------------------------------------------
# Embedding helper (also imported by pentest_vectors & semantic_cache)
# ---------------------------------------------------------------------------


async def get_embedding(text_: str) -> list[float]:
    """Return an embedding vector (1024-dim) for *text_* using the configured model.

    This function is also imported by :mod:`src.memory.pentest_vectors` and
    :mod:`src.memory.semantic_cache`.
    """
    response = await _embed_client.embeddings.create(
        input=[text_],
        model=_embed_model,
    )
    return response.data[0].embedding


def _content_id(content: str, user_id: str) -> str:
    """Deterministic UUID-like ID from content + user_id (SHA-256 prefix)."""
    raw = f"{user_id}:{content}"
    digest = hashlib.sha256(raw.encode()).hexdigest()
    return str(uuid.UUID(digest[:32]))


def _cosine_distance(a: list[float], b: list[float]) -> float:
    """Cosine distance 1.0 - cosine_similarity for fallback in SQLite/test environments."""
    if not a or not b or len(a) != len(b):
        return 1.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 1.0
    sim = max(-1.0, min(1.0, dot / (norm_a * norm_b)))
    return 1.0 - sim


def _detect_contradiction_or_supersession(
    new_content: str,
    new_meta: dict[str, Any],
    existing_content: str,
    existing_meta: dict[str, Any],
    distance: float,
) -> bool:
    """Detect whether new_content updates, supersedes, or contradicts existing_content."""
    # 1. Explicit metadata supersession
    if new_meta.get("supersedes") and (
        new_meta.get("supersedes") == existing_meta.get("id")
        or new_meta.get("supersedes") in (existing_meta.get("tags") or [])
    ):
        return True

    new_lower = new_content.lower()
    old_lower = existing_content.lower()

    # 2. Linguistic transition markers (user explicitly stating change)
    transitions = (
        "switched to",
        "changed to",
        "now using",
        "updated to",
        "no longer",
        "instead of",
        "migrated to",
        "moved to",
        "now prefer",
        "prefer now",
        "replaced with",
    )
    if any(t in new_lower for t in transitions) and distance < 0.35:
        return True

    # 3. Mutually exclusive polar pairs
    exclusive_pairs = [
        ("dark mode", "light mode"),
        ("light mode", "dark mode"),
        ("dark theme", "light theme"),
        ("light theme", "dark theme"),
    ]
    for a, b in exclusive_pairs:
        if a in new_lower and b in old_lower:
            return True

    # 4. Lexical overlap with parameter/version divergence (topical collision)
    words_new = set(re.findall(r"\b[a-z0-9_.]+\b", new_lower))
    words_old = set(re.findall(r"\b[a-z0-9_.]+\b", old_lower))
    if words_new and words_old:
        intersection = words_new.intersection(words_old)
        union = words_new.union(words_old)
        jaccard = len(intersection) / len(union)

        # High similarity (>55% word overlap) within close semantic distance (<0.25)
        if jaccard >= 0.55 and distance < 0.25:
            diff_new = words_new - words_old
            diff_old = words_old - words_new
            if diff_new and diff_old:
                return True

    return False


# ---------------------------------------------------------------------------
# Core async functions (used directly or via LongTermMemory)
# ---------------------------------------------------------------------------


async def _async_add(
    content: str,
    user_id: str = "default",
    metadata: dict[str, Any] | None = None,
) -> str | None:
    """Embed *content* and INSERT into ``memory_vectors``.

    Performs a semantic dedup check first: if a vector with cosine distance
    < _DEDUP_THRESHOLD already exists for this user_id, insertion is skipped.
    If a related memory contradicts or is superseded by this new fact, marks
    the older memory as superseded.

    Returns the id of the inserted (or existing) row, or None on error.
    """
    if not content or len(content.strip()) < 3:
        return None

    from src.memory.postgres_health import (
        is_postgres_available,
        record_postgres_failure,
        record_postgres_success,
    )

    if not is_postgres_available():
        return None

    meta = metadata or {}

    try:
        embedding = await get_embedding(content)
    except Exception as exc:
        logger.warning("[ltm] embed for add() failed: %s", exc, exc_info=True)
        return None

    try:
        vec_id = _content_id(content, user_id)
        vec_literal = str(embedding)  # "[0.1, 0.2, ...]" accepted by pgvector

        async with AsyncSessionLocal() as session:
            bind = session.bind or session.get_bind()
            is_sqlite = bind.dialect.name == "sqlite"

            if is_sqlite:
                # SQLite fallback for test sandboxes
                stmt = select(MemoryVector).where(MemoryVector.user_id == user_id)
                res = await session.execute(stmt)
                existing_rows = res.scalars().all()
                is_duplicate = False
                dup_id = None
                for old_row in existing_rows:
                    old_meta = (
                        old_row.meta_data if isinstance(old_row.meta_data, dict) else {}
                    )
                    if old_meta.get("active") is False:
                        continue
                    old_dist = (
                        _cosine_distance(embedding, old_row.embedding)
                        if (old_row.embedding and embedding)
                        else 1.0
                    )
                    if old_dist < 0.35 and _detect_contradiction_or_supersession(
                        content, meta, old_row.content, old_meta, old_dist
                    ):
                        updated_meta = dict(old_meta)
                        updated_meta["active"] = False
                        updated_meta["superseded_by"] = vec_id
                        updated_meta["superseded_reason"] = "contradiction_resolved"
                        old_row.meta_data = updated_meta
                    elif old_dist < _DEDUP_THRESHOLD:
                        is_duplicate = True
                        dup_id = old_row.id

                if is_duplicate:
                    record_postgres_success()
                    return dup_id
            else:
                # --- contradiction & supersession resolution and dedup ---
                conflict_sql = text(
                    """
                    SELECT id, content, meta_data, (embedding::vector <=> (:vec)::vector) AS distance
                    FROM memory_vectors
                    WHERE user_id = :uid
                      AND (meta_data->>'active' IS NULL OR meta_data->>'active' != 'false')
                      AND (embedding::vector <=> (:vec)::vector) < :max_dist
                    ORDER BY distance ASC
                    LIMIT 10
                    """
                )
                conflict_res = await session.execute(
                    conflict_sql,
                    {
                        "uid": user_id,
                        "vec": vec_literal,
                        "max_dist": 0.35,
                    },
                )
                candidates = conflict_res.fetchall()
                is_duplicate = False
                dup_id = None

                for cand in candidates:
                    cand_id, cand_content, cand_meta, cand_dist = cand
                    cand_meta_dict = cand_meta if isinstance(cand_meta, dict) else {}
                    dist_float = float(cand_dist)
                    if _detect_contradiction_or_supersession(
                        content, meta, cand_content, cand_meta_dict, dist_float
                    ):
                        updated_meta = dict(cand_meta_dict)
                        updated_meta["active"] = False
                        updated_meta["superseded_by"] = vec_id
                        updated_meta["superseded_reason"] = "contradiction_resolved"
                        await session.execute(
                            text(
                                "UPDATE memory_vectors SET meta_data = :m WHERE id = :cid"
                            ),
                            {"m": json.dumps(updated_meta), "cid": cand_id},
                        )
                        logger.info(
                            "[ltm] Memory %s superseded by %s (contradiction resolved)",
                            cand_id,
                            vec_id,
                        )
                    elif dist_float < _DEDUP_THRESHOLD:
                        is_duplicate = True
                        dup_id = cand_id

                if is_duplicate:
                    logger.debug(
                        "[ltm] Skipping duplicate memory for user=%s (similar to %s)",
                        user_id,
                        dup_id,
                    )
                    record_postgres_success()
                    return dup_id

            row = MemoryVector(
                id=vec_id,
                content=content,
                embedding=embedding,
                user_id=user_id,
                project_id=meta.get("project_id"),
                tier=meta.get("tier"),
                format=meta.get("format"),
                tags=meta.get("tags", []),
                meta_data=meta,
                confidence=meta.get("confidence"),
                source=meta.get("source"),
                scenario_id=meta.get("scenario_id"),
            )
            session.add(row)
            await session.commit()

        record_postgres_success()
        audit_info(
            "memory.ltm",
            "add",
            id=vec_id,
            user_id=user_id,
            content_len=len(content),
        )
        return vec_id

    except Exception as exc:
        record_postgres_failure()
        logger.warning("[ltm] add() failed: %s", exc, exc_info=True)
        audit_warn("memory.ltm", "add_failed", reason=str(exc)[:120], user_id=user_id)
        return None


async def _async_search(
    query: str,
    filters: dict[str, Any] | None = None,
    limit: int = 10,
) -> dict[str, list[dict]]:
    """Embed *query* and return the *limit* nearest memories.

    Returns:
        ``{"results": [{"id": ..., "memory": ..., "metadata": {...}}, ...]}``
    """
    from src.memory.postgres_health import (
        is_postgres_available,
        record_postgres_failure,
        record_postgres_success,
    )

    if not is_postgres_available():
        return {"results": []}

    if not query or not query.strip():
        query = " "  # fallback: return nearest to zero-like vector (all memories)

    fltr = filters or {}

    try:
        embedding = await get_embedding(query)
    except Exception as exc:
        logger.warning("[ltm] embed for search() failed: %s", exc, exc_info=True)
        return {"results": []}

    try:
        vec_literal = str(embedding)

        where_clauses = ["1=1"]
        params: dict[str, Any] = {"vec": vec_literal, "lim": limit}
        if not fltr.get("include_superseded"):
            where_clauses.append(
                "(meta_data->>'active' IS NULL OR meta_data->>'active' != 'false')"
            )
        if fltr.get("user_id"):
            where_clauses.append("user_id = :user_id")
            params["user_id"] = fltr["user_id"]
        if fltr.get("project_id"):
            where_clauses.append("project_id = :project_id")
            params["project_id"] = fltr["project_id"]
        if fltr.get("scenario_id"):
            where_clauses.append("scenario_id = :scenario_id")
            params["scenario_id"] = fltr["scenario_id"]

        where_sql = " AND ".join(where_clauses)

        sql = text(
            f"""
            SELECT
                id,
                content,
                user_id,
                project_id,
                tier,
                format,
                tags,
                confidence,
                source,
                scenario_id,
                created_at,
                (embedding::vector <=> (:vec)::vector) AS distance
            FROM memory_vectors
            WHERE {where_sql}
            ORDER BY embedding::vector <=> (:vec)::vector
            LIMIT :lim
            """
        )

        async with AsyncSessionLocal() as session:
            bind = session.bind or session.get_bind()
            is_sqlite = bind.dialect.name == "sqlite"

            if is_sqlite:
                stmt = select(MemoryVector)
                if fltr.get("user_id"):
                    stmt = stmt.where(MemoryVector.user_id == fltr["user_id"])
                if fltr.get("project_id"):
                    stmt = stmt.where(MemoryVector.project_id == fltr["project_id"])
                if fltr.get("scenario_id"):
                    stmt = stmt.where(MemoryVector.scenario_id == fltr["scenario_id"])
                res = await session.execute(stmt)
                all_rows = res.scalars().all()
                scored = []
                for r in all_rows:
                    m_data = r.meta_data if isinstance(r.meta_data, dict) else {}
                    if (
                        not fltr.get("include_superseded")
                        and m_data.get("active") is False
                    ):
                        continue
                    dist = (
                        _cosine_distance(embedding, r.embedding)
                        if (r.embedding and embedding)
                        else 1.0
                    )
                    scored.append((r, dist))
                scored.sort(key=lambda x: x[1])
                rows_scored = scored[:limit]
                record_postgres_success()
                return {
                    "results": [
                        {
                            "id": r.id,
                            "memory": r.content,
                            "metadata": {
                                "user_id": r.user_id,
                                "project_id": r.project_id,
                                "tier": r.tier,
                                "format": r.format,
                                "tags": r.tags,
                                "confidence": r.confidence,
                                "source": r.source,
                                "scenario_id": r.scenario_id,
                                "created_at": (
                                    r.created_at.isoformat() if r.created_at else None
                                ),
                                "score": 1.0 - d,
                            },
                        }
                        for r, d in rows_scored
                    ]
                }
            else:
                result = await session.execute(sql, params)
                rows = result.fetchall()
                record_postgres_success()
                return {
                    "results": [
                        {
                            "id": row.id,
                            "memory": row.content,
                            "metadata": {
                                "user_id": row.user_id,
                                "project_id": row.project_id,
                                "tier": row.tier,
                                "format": row.format,
                                "tags": row.tags,
                                "confidence": row.confidence,
                                "source": row.source,
                                "scenario_id": row.scenario_id,
                                "created_at": (
                                    row.created_at.isoformat()
                                    if row.created_at
                                    else None
                                ),
                                "score": (
                                    1.0 - float(row.distance)
                                    if row.distance is not None
                                    else 1.0
                                ),
                            },
                        }
                        for row in rows
                    ]
                }

    except Exception as exc:
        record_postgres_failure()
        logger.warning("[ltm] search() failed: %s", exc, exc_info=True)
        return {"results": []}


async def _async_delete(
    memory_id: str | None = None,
    user_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> bool:
    """Delete memories by id, or by user_id and metadata filters."""
    from src.memory.postgres_health import (
        is_postgres_available,
        record_postgres_failure,
        record_postgres_success,
    )

    if not is_postgres_available():
        return False

    try:
        async with AsyncSessionLocal() as session, session.begin():
            if memory_id:
                stmt = sa_delete(MemoryVector).where(MemoryVector.id == memory_id)
            else:
                stmt = sa_delete(MemoryVector)
                if user_id:
                    stmt = stmt.where(MemoryVector.user_id == user_id)
                if metadata:
                    for k, v in metadata.items():
                        # Querying JSONB metadata field in PostgreSQL
                        stmt = stmt.where(
                            MemoryVector.meta_data[k].as_string()
                            == (f'"{v}"' if isinstance(v, str) else str(v))
                        )
            await session.execute(stmt)
        record_postgres_success()
        audit_info(
            "memory.ltm", "delete", id=memory_id, user_id=user_id, metadata=metadata
        )
        return True
    except Exception as exc:
        record_postgres_failure()
        logger.warning("[ltm] delete() failed: %s", exc, exc_info=True)
        return False


async def _async_delete_all(user_id: str) -> bool:
    """Delete all memories for *user_id*."""
    return await _async_delete(user_id=user_id)


async def _async_reset() -> bool:
    """Delete ALL memories from the memory_vectors table."""
    from src.memory.postgres_health import (
        is_postgres_available,
        record_postgres_failure,
        record_postgres_success,
    )

    if not is_postgres_available():
        return False

    try:
        async with AsyncSessionLocal() as session:
            stmt = sa_delete(MemoryVector)
            await session.execute(stmt)
            await session.commit()
        record_postgres_success()
        audit_info("memory.ltm", "reset")
        return True
    except Exception as exc:
        record_postgres_failure()
        logger.warning("[ltm] reset() failed: %s", exc, exc_info=True)
        return False


# ---------------------------------------------------------------------------
# LongTermMemory — async class interface (used by extraction/worker.py)
# ---------------------------------------------------------------------------


class LongTermMemory:
    """Async-native wrapper around the pgvector memory store.

    Used by :mod:`src.memory.extraction.worker` which ``await``s each method.
    """

    async def add(
        self,
        content: str,
        user_id: str = "default",
        metadata: dict[str, Any] | None = None,
    ) -> str | None:
        return await _async_add(content, user_id=user_id, metadata=metadata)

    async def search(
        self,
        query: str,
        filters: dict[str, Any] | None = None,
        limit: int = 10,
    ) -> dict[str, list[dict]]:
        return await _async_search(query, filters=filters, limit=limit)

    async def delete(
        self,
        memory_id: str | None = None,
        user_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> bool:
        return await _async_delete(
            memory_id=memory_id, user_id=user_id, metadata=metadata
        )

    async def delete_all(self, user_id: str) -> bool:
        return await _async_delete_all(user_id)

    async def reset(self) -> bool:
        return await _async_reset()


# ---------------------------------------------------------------------------
# _SyncMemoryShim — synchronous interface (used by legacy callers via
#   asyncio.to_thread or directly from async FastAPI endpoints without await)
# ---------------------------------------------------------------------------


def _run_async(coro):
    """Run an async coroutine from synchronous code.

    When called from worker threads (e.g. LangGraph tool execution), schedules
    the coroutine on the main FastAPI event loop where AsyncSessionLocal / asyncpg
    engine lives, preventing cross-loop protocol errors.
    """
    from src.models.db import get_main_loop

    main_loop = get_main_loop()

    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    if main_loop is not None and main_loop.is_running():
        if current_loop is not main_loop:
            future = asyncio.run_coroutine_threadsafe(coro, main_loop)
            return future.result()
        else:
            logger.error(
                "[ltm] Cannot run synchronous _run_async blocking on the active main event loop. "
                "Scheduling background task on main loop. Use the async method instead."
            )
            asyncio.create_task(coro)
            return None

    if current_loop is not None and current_loop.is_running():
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(asyncio.run, coro)
            return future.result()

    return asyncio.run(coro)


class _SyncMemoryShim:
    """Synchronous shim exposing the same interface as the old Mem0 ``Memory`` object.

    Call sites that use ``asyncio.to_thread(lambda: memory.search(...))``
    will schedule this in a thread-pool where there is no running event loop,
    so we spin up a temporary loop.  Call sites inside async FastAPI handlers
    that call this without ``await`` will trigger ``run_coroutine_threadsafe``.
    """

    async def asearch(
        self,
        query: str,
        filters: dict[str, Any] | None = None,
        limit: int = 10,
    ) -> dict:
        return await _async_search(query, filters=filters, limit=limit)

    async def aadd(
        self,
        content: str,
        user_id: str = "default",
        metadata: dict[str, Any] | None = None,
    ):
        return await _async_add(content, user_id=user_id, metadata=metadata)

    async def adelete(
        self,
        memory_id: str | None = None,
        user_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs,
    ) -> bool:
        mid = memory_id or kwargs.get("memory_id")
        uid = user_id or kwargs.get("user_id")
        meta = metadata or kwargs.get("metadata")
        return await _async_delete(memory_id=mid, user_id=uid, metadata=meta)

    async def adelete_all(self, user_id: str = "") -> bool:
        return await _async_delete_all(user_id)

    async def areset(self) -> bool:
        return await _async_reset()

    def add(
        self,
        content: str,
        user_id: str = "default",
        metadata: dict[str, Any] | None = None,
    ):
        return _run_async(_async_add(content, user_id=user_id, metadata=metadata))

    def search(
        self,
        query: str,
        filters: dict[str, Any] | None = None,
        limit: int = 10,
    ) -> dict:
        return _run_async(_async_search(query, filters=filters, limit=limit))

    def delete(
        self,
        memory_id: str | None = None,
        user_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs,
    ) -> bool:
        mid = memory_id or kwargs.get("memory_id")
        uid = user_id or kwargs.get("user_id")
        meta = metadata or kwargs.get("metadata")
        return _run_async(_async_delete(memory_id=mid, user_id=uid, metadata=meta))

    def delete_all(self, user_id: str = "") -> bool:
        return _run_async(_async_delete_all(user_id))

    def reset(self) -> bool:
        return _run_async(_async_reset())


# ---------------------------------------------------------------------------
# Module-level singleton and init log
# ---------------------------------------------------------------------------

#: Backward-compatible ``memory`` object — same API as the old Mem0 singleton.
memory: _SyncMemoryShim = _SyncMemoryShim()

audit_info(
    "memory.ltm",
    "pgvector_init",
    embed_model=_embed_model,
    embed_url=_embed_url,
    table="memory_vectors",
)
