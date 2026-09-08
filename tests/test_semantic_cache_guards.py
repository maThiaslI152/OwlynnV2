from unittest.mock import AsyncMock, MagicMock

import pytest

from src.api.routes.project import api_get_history
from src.api.routes.thought_graph import api_create_node
from src.memory.semantic_cache import (
    check_semantic_cache,
    is_context_dependent_prompt,
    store_semantic_cache,
)


def test_is_context_dependent_prompt():
    # Context-dependent queries must return True
    assert is_context_dependent_prompt("what is its GDP?") is True
    assert is_context_dependent_prompt("what is it?") is True
    assert is_context_dependent_prompt("tell me more about it") is True
    assert is_context_dependent_prompt("continue please") is True
    assert is_context_dependent_prompt("why is that happening?") is True
    assert is_context_dependent_prompt("how about next year?") is True
    assert is_context_dependent_prompt("summarize this") is True
    assert is_context_dependent_prompt("what else?") is True
    assert is_context_dependent_prompt("hi") is True  # short prompt < 12 chars
    assert is_context_dependent_prompt("ok") is True  # short prompt < 12 chars
    assert is_context_dependent_prompt("") is True
    assert is_context_dependent_prompt(None) is True

    # Standalone queries must return False
    assert is_context_dependent_prompt("What is the capital of France?") is False
    assert (
        is_context_dependent_prompt("Explain the difference between TCP and UDP")
        is False
    )
    assert (
        is_context_dependent_prompt("How to configure PostgreSQL pgvector extension?")
        is False
    )


@pytest.mark.asyncio
async def test_semantic_cache_skips_context_dependent_prompts(monkeypatch):
    # Context-dependent prompt should return None without executing pgvector search
    res = await check_semantic_cache("what is its GDP?", project_id="proj-1")
    assert res is None

    # Storing context-dependent prompt should be ignored
    await store_semantic_cache(
        "what is its GDP?", "Thailand GDP is 500B", project_id="proj-1"
    )
    res_after = await check_semantic_cache("what is its GDP?", project_id="proj-1")
    assert res_after is None


@pytest.mark.asyncio
async def test_api_create_node_forks_parent_checkpoint(monkeypatch):
    from src.api.server import app

    mock_agent = MagicMock()
    parent_messages = [
        MagicMock(type="human", content="Hello parent"),
        MagicMock(type="ai", content="Hello child"),
    ]
    mock_parent_state = MagicMock(values={"messages": parent_messages})

    mock_agent.aget_state = AsyncMock(return_value=mock_parent_state)
    mock_agent.aupdate_state = AsyncMock()
    monkeypatch.setattr(app.state, "agent", mock_agent, raising=False)

    # Mock thought_graph_manager
    from src.memory.thought_graph import thought_graph_manager

    monkeypatch.setattr(
        thought_graph_manager,
        "get_or_create_node",
        AsyncMock(return_value={"id": "thread-child-1", "title": "Child Branch"}),
    )
    monkeypatch.setattr(
        thought_graph_manager,
        "create_edge",
        AsyncMock(
            return_value={"source": "thread-parent-1", "target": "thread-child-1"}
        ),
    )

    result = await api_create_node(
        {
            "id": "thread-child-1",
            "title": "Child Branch",
            "parent_id": "thread-parent-1",
            "mode": "normal",
        }
    )

    assert result["status"] == "ok"
    assert result["node"]["id"] == "thread-child-1"
    mock_agent.aget_state.assert_awaited_once_with(
        {"configurable": {"thread_id": "thread-parent-1"}}
    )
    mock_agent.aupdate_state.assert_awaited_once_with(
        {"configurable": {"thread_id": "thread-child-1"}},
        {"messages": parent_messages},
    )


@pytest.mark.asyncio
async def test_api_get_history_empty_thread(monkeypatch):
    from src.api.server import app

    mock_agent = MagicMock()
    mock_agent.aget_state = AsyncMock(return_value=None)
    monkeypatch.setattr(app.state, "agent", mock_agent, raising=False)

    res = await api_get_history("thread-empty-1")
    assert res["status"] == "ok"
    assert res["messages"] == []
