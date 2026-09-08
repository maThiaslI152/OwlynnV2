"""Tests for LangGraph checkpointer lifecycle, retention pruning, and cascade deletion."""

import os
import uuid
from unittest.mock import patch

import pytest
from langchain_core.messages import HumanMessage

POSTGRES_URL = os.getenv(
    "OWLYNN_POSTGRES_TEST_URL",
    "postgresql+asyncpg://owlynn:owlynn_password@127.0.0.1:5432/owlynn",
)


async def _postgres_ready() -> bool:
    try:
        import asyncpg

        raw_dsn = POSTGRES_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(raw_dsn, timeout=2.0)
        await conn.close()
        return True
    except Exception:
        return False


@pytest.fixture(autouse=True)
async def pg_env():
    ready = await _postgres_ready()
    if not ready:
        pytest.skip("PostgreSQL test container not reachable")
    with (
        patch("src.agent.core.checkpointer.DATABASE_URL", POSTGRES_URL),
        patch("src.models.db.DATABASE_URL", POSTGRES_URL),
    ):
        # Reset checkpointer pool
        import src.agent.core.checkpointer as cp_module

        cp_module._pool = None
        yield
        if cp_module._pool:
            try:
                await cp_module._pool.close()
            except Exception:
                pass
            cp_module._pool = None


@pytest.mark.asyncio
async def test_prune_thread_checkpoints_retention():
    from src.agent.core.checkpointer import (
        get_postgres_saver,
        prune_thread_checkpoints,
        purge_thread_checkpoints,
    )

    test_thread = f"test_lifecycle_{uuid.uuid4().hex[:8]}"
    try:
        saver = await get_postgres_saver()
        # Insert 5 checkpoints
        for i in range(5):
            config = {"configurable": {"thread_id": test_thread, "checkpoint_ns": ""}}
            checkpoint = {
                "v": 1,
                "id": f"cp_{i:02d}",
                "ts": f"2026-09-08T00:0{i}:00",
                "channel_values": {"messages": [HumanMessage(content=f"msg_{i}")]},
                "channel_versions": {"messages": i + 1},
                "versions_seen": {},
            }
            await saver.aput(
                config, checkpoint, {"source": "test"}, {"messages": i + 1}
            )

        # Prune keeping last 2
        pruned = await prune_thread_checkpoints(test_thread, keep_last=2)
        assert pruned == 3

        # Read back latest checkpoint
        config = {"configurable": {"thread_id": test_thread, "checkpoint_ns": ""}}
        latest = await saver.aget_tuple(config)
        assert latest is not None
        assert latest.checkpoint["id"] == "cp_04"
    finally:
        await purge_thread_checkpoints(test_thread)


@pytest.mark.asyncio
async def test_purge_thread_checkpoints_removes_all():
    from src.agent.core.checkpointer import (
        get_postgres_saver,
        purge_thread_checkpoints,
    )

    test_thread = f"test_purge_{uuid.uuid4().hex[:8]}"
    saver = await get_postgres_saver()
    config = {"configurable": {"thread_id": test_thread, "checkpoint_ns": ""}}
    checkpoint = {
        "v": 1,
        "id": "cp_single",
        "ts": "2026-09-08T00:00:00",
        "channel_values": {"messages": [HumanMessage(content="single")]},
        "channel_versions": {"messages": 1},
        "versions_seen": {},
    }
    await saver.aput(config, checkpoint, {"source": "test"}, {"messages": 1})

    counts = await purge_thread_checkpoints(test_thread)
    assert counts.get("checkpoints", 0) >= 1

    latest = await saver.aget_tuple(config)
    assert latest is None


@pytest.mark.asyncio
async def test_vacuum_checkpointer_routine():
    from src.agent.core.checkpointer import (
        get_postgres_saver,
        vacuum_checkpointer,
    )

    test_thread = f"_test_vacuum_{uuid.uuid4().hex[:8]}"
    saver = await get_postgres_saver()
    config = {"configurable": {"thread_id": test_thread, "checkpoint_ns": ""}}
    checkpoint = {
        "v": 1,
        "id": "cp_vac",
        "ts": "2026-09-08T00:00:00",
        "channel_values": {"messages": [HumanMessage(content="vac")]},
        "channel_versions": {"messages": 1},
        "versions_seen": {},
    }
    await saver.aput(config, checkpoint, {"source": "test"}, {"messages": 1})

    stats = await vacuum_checkpointer(purge_test_threads=True)
    assert stats["purged_test_rows"] >= 1

    latest = await saver.aget_tuple(config)
    assert latest is None
