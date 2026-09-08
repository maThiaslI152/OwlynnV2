import logging
from typing import Any, cast

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from src.models.db import DATABASE_URL

logger = logging.getLogger(__name__)

# Global connection pool
_pool: AsyncConnectionPool | None = None


def _get_psycopg_url() -> str:
    """Converts the asyncpg SQLAlchemy URL to a standard psycopg URL."""
    # DATABASE_URL typically looks like postgresql+asyncpg://user:pass@host:port/db
    if DATABASE_URL.startswith("postgresql+asyncpg://"):
        return DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://", 1)
    return DATABASE_URL


async def _get_pool() -> AsyncConnectionPool:
    """Returns the global connection pool, initializing it if necessary."""
    global _pool
    if _pool is None:
        url = _get_psycopg_url()
        if not url.startswith(("postgresql://", "postgres://")):
            raise ValueError(
                f"PostgresConnectionPool requires a postgresql:// URL, got: {url}"
            )
        _pool = AsyncConnectionPool(
            conninfo=url,
            kwargs={"autocommit": True, "row_factory": dict_row},
            max_size=20,
            open=False,
        )
        await _pool.open()
    return _pool


async def get_postgres_saver() -> AsyncPostgresSaver:
    """
    Returns an initialized AsyncPostgresSaver.
    Ensures that the connection pool is open and the .setup() tables are created.
    """
    url = _get_psycopg_url()
    if not url.startswith(("postgresql://", "postgres://")):
        raise ValueError(f"PostgresSaver requires a postgresql:// URL, got: {url}")
    pool = await _get_pool()
    checkpointer = AsyncPostgresSaver(pool)

    try:
        # LangGraph requires setup to be called once to create the checkpoints tables
        await checkpointer.setup()
    except Exception as e:
        logger.error("Failed to setup Postgres checkpointer tables: %s", e)
        raise

    return checkpointer


async def prune_thread_checkpoints(thread_id: str, keep_last: int = 10) -> int:
    """Prune older checkpoints for a single thread, keeping only the most recent N checkpoints.

    Deletes older rows from checkpoints and checkpoint_writes to prevent unbounded DB growth.
    Returns the number of checkpoints deleted.
    """
    if not thread_id:
        return 0
    url = _get_psycopg_url()
    if not url.startswith(("postgresql://", "postgres://")):
        return 0
    try:
        pool = await _get_pool()
        async with pool.connection() as conn:
            async with conn.cursor() as cur:
                # 1. Find checkpoint_ids to keep (latest N ordered by checkpoint_id / timestamp)
                await cur.execute(
                    """
                    SELECT checkpoint_id
                    FROM checkpoints
                    WHERE thread_id = %(thread_id)s
                    ORDER BY (checkpoint->>'ts') DESC NULLS LAST, checkpoint_id DESC
                    LIMIT %(keep_last)s
                    """,
                    {"thread_id": thread_id, "keep_last": max(1, keep_last)},
                )
                rows = await cur.fetchall()
                row_list = cast(list[Any], rows)
                keep_ids = [
                    r["checkpoint_id"] if isinstance(r, dict) else r[0]
                    for r in row_list
                ]
                if not keep_ids:
                    return 0

                # 2. Delete older writes and checkpoints not in keep_ids
                await cur.execute(
                    """
                    DELETE FROM checkpoint_writes
                    WHERE thread_id = %(thread_id)s
                      AND NOT (checkpoint_id = ANY(%(keep_ids)s))
                    """,
                    {"thread_id": thread_id, "keep_ids": keep_ids},
                )
                await cur.execute(
                    """
                    DELETE FROM checkpoints
                    WHERE thread_id = %(thread_id)s
                      AND NOT (checkpoint_id = ANY(%(keep_ids)s))
                    """,
                    {"thread_id": thread_id, "keep_ids": keep_ids},
                )
                deleted_count = cur.rowcount if cur.rowcount is not None else 0
                if deleted_count > 0:
                    logger.debug(
                        "[checkpointer] Pruned %d older checkpoints for thread %s",
                        deleted_count,
                        thread_id,
                    )
                return deleted_count
    except Exception as e:
        logger.warning(
            "[checkpointer] Failed to prune checkpoints for thread %s: %s", thread_id, e
        )
        return 0


async def purge_thread_checkpoints(thread_id: str) -> dict[str, int]:
    """Completely delete all checkpoint records for a given thread_id."""
    if not thread_id:
        return {"checkpoints": 0, "checkpoint_writes": 0, "checkpoint_blobs": 0}
    url = _get_psycopg_url()
    if not url.startswith(("postgresql://", "postgres://")):
        return {"checkpoints": 0, "checkpoint_writes": 0, "checkpoint_blobs": 0}
    try:
        counts = {}
        pool = await _get_pool()
        async with pool.connection() as conn, conn.cursor() as cur:
            for tbl in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                await cur.execute(
                    f"DELETE FROM {tbl} WHERE thread_id = %(thread_id)s",
                    {"thread_id": thread_id},
                )
                counts[tbl] = cur.rowcount if cur.rowcount is not None else 0
        return counts
    except Exception as e:
        logger.warning(
            "[checkpointer] Failed to purge checkpoints for thread %s: %s", thread_id, e
        )
        return {"checkpoints": 0, "checkpoint_writes": 0, "checkpoint_blobs": 0}


async def vacuum_checkpointer(
    older_than_days: int = 7,
    max_checkpoints_per_thread: int = 10,
    purge_test_threads: bool = True,
) -> dict[str, int]:
    """Maintenance routine to vacuum orphaned, test, and excessively deep thread checkpoints."""
    stats = {"pruned_checkpoints": 0, "purged_test_rows": 0, "purged_old_threads": 0}
    url = _get_psycopg_url()
    if not url.startswith(("postgresql://", "postgres://")):
        return stats
    try:
        pool = await _get_pool()
        deep_threads = []
        async with pool.connection() as conn, conn.cursor() as cur:
            # 1. Purge ephemeral test and healthcheck threads immediately
            if purge_test_threads:
                for prefix in (
                    "_healthcheck_%",
                    "test-%",
                    "_test_%",
                    "thread-e2e-drift-%",
                ):
                    for tbl in (
                        "checkpoint_writes",
                        "checkpoint_blobs",
                        "checkpoints",
                    ):
                        await cur.execute(
                            f"DELETE FROM {tbl} WHERE thread_id LIKE %(prefix)s",
                            {"prefix": prefix},
                        )
                        stats["purged_test_rows"] += (
                            cur.rowcount if cur.rowcount is not None else 0
                        )

            # 2. Find threads with more than max_checkpoints_per_thread
            await cur.execute(
                """
                    SELECT thread_id, count(*) as cnt
                    FROM checkpoints
                    GROUP BY thread_id
                    HAVING count(*) > %(max_cp)s
                    """,
                {"max_cp": max_checkpoints_per_thread},
            )
            rows = await cur.fetchall()
            row_list = cast(list[Any], rows)
            deep_threads = [
                r["thread_id"] if isinstance(r, dict) else r[0] for r in row_list
            ]

        # Prune each deep thread
        for tid in deep_threads:
            pruned = await prune_thread_checkpoints(
                tid, keep_last=max_checkpoints_per_thread
            )
            stats["pruned_checkpoints"] += pruned

        logger.info(
            "[checkpointer] Vacuum completed: %d test rows purged, %d checkpoints pruned across %d deep threads",
            stats["purged_test_rows"],
            stats["pruned_checkpoints"],
            len(deep_threads),
        )
        return stats
    except Exception as e:
        logger.warning("[checkpointer] Vacuum routine failed: %s", e)
        return stats
