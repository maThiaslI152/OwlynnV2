"""Tests for debounced and consolidated background memory extraction."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage

from src.memory.extraction.schema import parse_unified_extraction_response
from src.memory.extraction.worker import (
    process_extraction_job,
    schedule_debounced_drain,
    stop_extraction_worker,
)


def test_parse_unified_extraction_response_both_present():
    raw = """
    {
      "atoms": [
        {
          "tier": "L1",
          "format": "jsdoc",
          "content": "/** @fact User prefers Python 3.12 */",
          "tags": ["python", "preference"],
          "confidence": 0.95,
          "source": "conversation"
        }
      ],
      "skill_learning": {
        "has_learning": true,
        "action": "patch_active",
        "target_skill": "coding",
        "content": "Use uv for python packages",
        "rationale": "User correction"
      }
    }
    """
    atoms, skill = parse_unified_extraction_response(raw)
    assert len(atoms) == 1
    assert "User prefers Python 3.12" in atoms[0]["content"]
    assert skill is not None
    assert skill["has_learning"] is True
    assert skill["target_skill"] == "coding"


def test_parse_unified_extraction_response_no_skill():
    raw = """
    {
      "atoms": [
        {
          "tier": "L1",
          "format": "jsdoc",
          "content": "/** @fact Project uses LangGraph */",
          "tags": ["langgraph"],
          "confidence": 0.9,
          "source": "conversation"
        }
      ],
      "skill_learning": {
        "has_learning": false,
        "action": "none"
      }
    }
    """
    atoms, skill = parse_unified_extraction_response(raw)
    assert len(atoms) == 1
    assert skill is None


@pytest.mark.asyncio
async def test_process_extraction_job_single_pass():
    mock_response = AIMessage(
        content="""{
            "atoms": [{
                "tier": "L1",
                "format": "jsdoc",
                "content": "/** @fact User prefers dark mode */",
                "tags": ["ui"],
                "confidence": 0.9,
                "source": "conversation"
            }],
            "skill_learning": {
                "has_learning": true,
                "action": "patch_active",
                "target_skill": "ui",
                "content": "Always enable dark mode",
                "rationale": "Learned preference"
            }
        }"""
    )
    mock_llm = MagicMock()
    mock_llm.bind.return_value = mock_llm

    mock_ltm = MagicMock()
    mock_ltm.search = AsyncMock(return_value={"results": []})
    mock_ltm.add = AsyncMock()

    mock_skill_learner = MagicMock()
    mock_skill_learner.apply_learning = MagicMock(return_value="patched")

    with (
        patch("src.agent.llm.get_extraction_llm", AsyncMock(return_value=mock_llm)),
        patch(
            "src.agent.local_llm_scheduler.invoke_medium_background",
            AsyncMock(return_value=mock_response),
        ) as mock_invoke,
        patch("src.memory.long_term.LongTermMemory", return_value=mock_ltm),
        patch("src.memory.skills_learner._default_skill_learner", mock_skill_learner),
    ):
        payload = {
            "turn_id": "t1",
            "turn_text": "I love dark mode everywhere",
            "mem0_uid": "user1",
            "project_id": "proj1",
            "scenario_id": "general",
        }
        await process_extraction_job(payload)

        # Verified single LLM invocation for both atoms & skill learning
        assert mock_invoke.await_count == 1
        assert mock_ltm.add.await_count == 1
        assert mock_skill_learner.apply_learning.called


@pytest.mark.asyncio
async def test_schedule_debounced_drain_resets_timer():
    with patch(
        "src.memory.extraction.worker._drain_pending_jobs", AsyncMock()
    ) as mock_drain:
        # Schedule first with 0.1s delay
        schedule_debounced_drain(delay_s=0.1)
        # Immediately re-schedule with 0.1s delay (should cancel prior task)
        await asyncio.sleep(0.02)
        schedule_debounced_drain(delay_s=0.1)

        # At 0.05s, mock_drain should NOT have been called yet
        await asyncio.sleep(0.05)
        assert mock_drain.await_count == 0

        # After full debounce duration, it should have been called once
        await asyncio.sleep(0.1)
        assert mock_drain.await_count == 1

    await stop_extraction_worker()
