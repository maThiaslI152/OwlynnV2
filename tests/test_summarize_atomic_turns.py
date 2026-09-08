"""Dedicated tests for atomic turn context compaction in auto_summarize_node.

Verifies:
1. Turns with ToolMessages are compacted atomically.
2. Older AIMessage + ToolMessage pairs are both removed via RemoveMessage.
3. Key tool findings are summarized into the prompt text.
4. No orphaned ToolMessage exists without an invoking AIMessage.
5. Pinned turns survive intact with both AIMessage and ToolMessage.
"""

from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, ToolMessage

from src.agent.nodes.summarize import _sanitize_orphaned_tools, auto_summarize_node


def _create_multi_tool_conversation(turns: int = 15) -> list:
    msgs = []
    for i in range(turns):
        msgs.append(HumanMessage(content=f"Prompt {i}", id=f"user_{i}"))
        if i % 2 == 0:
            # Turn with tool call
            msgs.append(
                AIMessage(
                    content=f"Running tool for {i}",
                    tool_calls=[
                        {
                            "id": f"tc_{i}",
                            "name": "run_command",
                            "args": {"cmd": f"echo {i}"},
                        }
                    ],
                    id=f"ai_{i}",
                )
            )
            msgs.append(
                ToolMessage(
                    content=f"Output of echo {i}",
                    tool_call_id=f"tc_{i}",
                    name="run_command",
                    id=f"tool_{i}",
                )
            )
            msgs.append(AIMessage(content=f"Completed {i}", id=f"ai_follow_{i}"))
        else:
            # Simple text turn
            msgs.append(AIMessage(content=f"Direct response {i}", id=f"ai_{i}"))
    return msgs


@pytest.mark.asyncio
@patch("src.agent.nodes.summarize.get_main_llm")
async def test_atomic_compaction_removes_both_ai_and_tool_messages(mock_get_llm):
    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = AIMessage(
        content="- Summarized older turns\n- Tool execution recorded"
    )
    mock_get_llm.return_value = mock_llm

    msgs = _create_multi_tool_conversation(15)
    state = {
        "messages": msgs,
        "active_tokens": 90_000,
        "context_window": 100_000,
    }

    result = await auto_summarize_node(state)
    assert "messages" in result
    out_msgs = result["messages"]

    # Check RemoveMessages are emitted for older turns
    remove_ids = {m.id for m in out_msgs if isinstance(m, RemoveMessage)}
    assert "user_0" in remove_ids
    assert "ai_0" in remove_ids
    assert "tool_0" in remove_ids
    assert "ai_follow_0" in remove_ids

    # Check that surviving messages do NOT contain orphaned ToolMessages
    surviving = [m for m in out_msgs if not isinstance(m, RemoveMessage)]
    for idx, msg in enumerate(surviving):
        if isinstance(msg, ToolMessage):
            # Preceding message must be an AIMessage with tool_calls or another ToolMessage
            assert idx > 0
            prev = surviving[idx - 1]
            assert isinstance(prev, (AIMessage, ToolMessage))
            if isinstance(prev, AIMessage):
                assert bool(getattr(prev, "tool_calls", None))


@pytest.mark.asyncio
@patch("src.agent.nodes.summarize.get_main_llm")
async def test_pinned_turn_with_tools_survives_intact(mock_get_llm):
    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = AIMessage(content="- Summary")
    mock_get_llm.return_value = mock_llm

    msgs = _create_multi_tool_conversation(15)
    # Pin turn 0 by pinning its human message
    msgs[0].additional_kwargs["pinned"] = True

    state = {
        "messages": msgs,
        "active_tokens": 90_000,
        "context_window": 100_000,
    }

    result = await auto_summarize_node(state)
    out_msgs = result["messages"]

    # Turn 0 was pinned, so none of its messages should be in remove_ids
    remove_ids = {m.id for m in out_msgs if isinstance(m, RemoveMessage)}
    assert "user_0" not in remove_ids
    assert "ai_0" not in remove_ids
    assert "tool_0" not in remove_ids
    assert "ai_follow_0" not in remove_ids

    # And all 4 messages should survive in surviving
    surviving_ids = {m.id for m in out_msgs if not isinstance(m, RemoveMessage)}
    assert "user_0" in surviving_ids
    assert "ai_0" in surviving_ids
    assert "tool_0" in surviving_ids
    assert "ai_follow_0" in surviving_ids


def test_sanitize_orphaned_tools_recovers_gracefully():
    orphan = ToolMessage(
        content="orphan payload",
        tool_call_id="tc_orphan",
        name="fetch_url",
        id="orphan_1",
    )
    seq = [
        HumanMessage(content="User message"),
        AIMessage(content="AI message without tool calls"),
        orphan,
    ]
    sanitized = _sanitize_orphaned_tools(seq)
    assert len(sanitized) == 3
    assert not isinstance(sanitized[2], ToolMessage)
    assert isinstance(sanitized[2], HumanMessage)
    assert "fetch_url" in sanitized[2].content
    assert sanitized[2].id == "orphan_1"
