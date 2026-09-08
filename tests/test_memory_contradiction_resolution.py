"""Tests for memory vector contradiction and supersession resolution."""

import os
import uuid

import pytest

from src.memory.long_term import (
    _async_add,
    _async_delete_all,
    _async_search,
    _detect_contradiction_or_supersession,
)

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


def test_detect_contradiction_transition_markers():
    new_text = "Switched to PostgreSQL on port 5433"
    old_text = "Database is running on port 5432"
    assert (
        _detect_contradiction_or_supersession(new_text, {}, old_text, {}, 0.20) is True
    )


def test_detect_contradiction_polar_pairs():
    new_text = "User prefers dark mode"
    old_text = "User prefers light mode"
    assert (
        _detect_contradiction_or_supersession(new_text, {}, old_text, {}, 0.15) is True
    )


def test_detect_contradiction_version_divergence():
    new_text = "User prefers Python 3.12 for backend services"
    old_text = "User prefers Python 3.11 for backend services"
    assert (
        _detect_contradiction_or_supersession(new_text, {}, old_text, {}, 0.18) is True
    )


def test_detect_contradiction_unrelated_facts():
    new_text = "User prefers TypeScript for frontend"
    old_text = "User prefers Python 3.11 for backend services"
    # Unrelated domains should not be flagged as contradiction
    assert (
        _detect_contradiction_or_supersession(new_text, {}, old_text, {}, 0.45) is False
    )


@pytest.mark.asyncio
async def test_pgvector_contradiction_supersession_flow():
    if not await _postgres_ready():
        pytest.skip("PostgreSQL test container not reachable")

    test_uid = f"test_user_contra_{uuid.uuid4().hex[:8]}"

    try:
        # 1. Add initial fact
        id1 = await _async_add(
            "User prefers Python 3.11 for backend projects", user_id=test_uid
        )
        assert id1 is not None

        # 2. Verify search returns it
        res1 = await _async_search(
            "Python version", filters={"user_id": test_uid}, limit=5
        )
        assert len(res1["results"]) == 1
        assert "3.11" in res1["results"][0]["memory"]

        # 3. Add updated contradictory fact
        id2 = await _async_add(
            "User prefers Python 3.12 for backend projects", user_id=test_uid
        )
        assert id2 is not None
        assert id2 != id1

        # 4. Search should now return ONLY the latest fact (Python 3.12)
        res2 = await _async_search(
            "Python version", filters={"user_id": test_uid}, limit=5
        )
        assert len(res2["results"]) == 1
        assert "3.12" in res2["results"][0]["memory"]

        # 5. Search with include_superseded=True returns both records
        res_all = await _async_search(
            "Python version",
            filters={"user_id": test_uid, "include_superseded": True},
            limit=5,
        )
        assert len(res_all["results"]) >= 2

    finally:
        await _async_delete_all(test_uid)
