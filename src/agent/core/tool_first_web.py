"""Tool-first web path — run web_search without bind_tools planning prefill.

When the router selects toolbox ``["web_search"]``, inject a deterministic
``web_search`` tool call, then synthesize once without tool schemas. Escalate
to normal complex bind_tools only when search fails or results are empty.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.agent.core.complex_utils.formatter import latest_user_text
from src.agent.core.complex_utils.helpers import _web_search_tool_output_has_results

TOOL_FIRST_PHASE_SEARCH = "search"
TOOL_FIRST_PHASE_DONE = "done"

_PRONOUN_FOLLOWUP_RE = re.compile(
    r"\b(it|its|it's|they|their|them|this|that)\b", re.IGNORECASE
)
_TEMPORAL_PHRASES_RE = re.compile(
    r"\b(this|that)\s+(year|month|week|day|morning|afternoon|evening|weekend|quarter|decade|century|time|season|moment)\b",
    re.IGNORECASE,
)
_EVAL_TAG_RE = re.compile(r"\[eval-nonce=[^\]]+\]|\[Attached[^\]]+\]", re.IGNORECASE)
_CONVERSATIONAL_PREFIX_RE = re.compile(
    r"^(can you (please )?|could you (please )?|please )?(search the web (for|about)|search for|look up|find (information about|out about)|tell me (about|the))\s+",
    re.IGNORECASE,
)


def _clean_query_text(text: str) -> str:
    """Strip eval nonces, attachment tags, conversational prefixes, and collapse extra whitespace."""
    cleaned = _EVAL_TAG_RE.sub("", text).strip()
    cleaned = _CONVERSATIONAL_PREFIX_RE.sub("", cleaned).strip()
    return " ".join(cleaned.split())


def _is_true_pronoun_followup(query: str) -> bool:
    """True when the query has an unresolved pronoun needing prior entity context."""
    cleaned = _clean_query_text(query)
    # Remove temporal phrases like "this year" before checking for standalone pronouns
    without_temporal = _TEMPORAL_PHRASES_RE.sub("", cleaned)
    match = _PRONOUN_FOLLOWUP_RE.search(without_temporal)
    if not match:
        return False
    # If the query is already detailed (>10 words) and not starting with a pronoun, treat as self-contained
    words = cleaned.split()
    if len(words) > 10 and not any(
        w.lower() in ("it", "its", "it's", "they", "their", "them") for w in words[:3]
    ):
        return False
    return True


def is_web_search_only_toolbox(state: dict[str, Any]) -> bool:
    toolboxes = state.get("selected_toolboxes") or []
    return list(toolboxes) == ["web_search"]


def build_tool_first_extractive_answer(turn_messages: list) -> str | None:
    """Build a short answer from web_search ToolMessage without an LLM round.

    Used when local synth would burn tens of seconds of prefill for a factual
    follow-up. Prefer this over empty/slow ``ainvoke`` for tool-first web.
    """
    from src.agent.core.complex_utils.formatter import (
        _synthetic_answer_from_web_search_tool,
    )

    for msg in reversed(turn_messages or []):
        name = getattr(msg, "name", None) or ""
        if name != "web_search":
            continue
        content = getattr(msg, "content", "") or ""
        if isinstance(content, list):
            content = " ".join(
                str(b.get("text", b) if isinstance(b, dict) else b) for b in content
            )
        text = str(content).strip()
        if not text or not _web_search_tool_output_has_results(text):
            return None
        body = _synthetic_answer_from_web_search_tool(text)
        return body.replace(
            "The model returned an empty message after **web_search**, so here is the "
            "search payload directly (you can use the links below):\n\n",
            "Here’s what web search found:\n\n",
        )
    return None


def should_inject_tool_first_search(state: dict[str, Any], turn_messages: list) -> bool:
    """True when we should emit a synthetic web_search tool call (no LLM).

    ``phase == "search"`` blocks re-inject within the same turn. Checkpointed
    ``phase == "done"`` does *not* block a later user turn that has no
    ``web_search`` ToolMessage yet (topic-drift T3/T6).
    """
    if not is_web_search_only_toolbox(state):
        return False
    user = latest_user_text(turn_messages) or ""
    user_lower = user.lower()
    from src.agent.routing.deterministic import _NEGATIVE_WEB_HINTS

    if any(neg in user_lower for neg in _NEGATIVE_WEB_HINTS):
        return False
    phase = state.get("_tool_first_web_phase")
    # Mid-search only: keep blocking re-inject until synth/escalate clears it.
    if phase == TOOL_FIRST_PHASE_SEARCH:
        return False
    return not _turn_has_web_search_tool(turn_messages)


def maybe_clear_stale_tool_first_web_phase(
    state: dict[str, Any], turn_messages: list
) -> dict[str, Any]:
    """Clear sticky ``done`` when the current turn has not searched yet."""
    if state.get("_tool_first_web_phase") != TOOL_FIRST_PHASE_DONE:
        return state
    if _turn_has_web_search_tool(turn_messages):
        return state
    return {**state, "_tool_first_web_phase": None}


def should_synthesize_tool_first(state: dict[str, Any], turn_messages: list) -> bool:
    """True when search already ran and we should synthesize without tools."""
    if state.get("_tool_first_web_phase") != TOOL_FIRST_PHASE_SEARCH:
        return False
    if not is_web_search_only_toolbox(state):
        return False
    return _turn_has_successful_web_search(turn_messages)


def should_escalate_tool_first(state: dict[str, Any], turn_messages: list) -> bool:
    """True when tool-first search ran but failed — fall back to bind_tools."""
    if state.get("_tool_first_web_phase") != TOOL_FIRST_PHASE_SEARCH:
        return False
    if not _turn_has_web_search_tool(turn_messages):
        return False
    return not _turn_has_successful_web_search(turn_messages)


def _prior_human_text(messages: list) -> str:
    """Return the previous human turn (not the latest), for pronoun follow-ups."""
    humans: list[str] = []
    for msg in messages:
        if isinstance(msg, HumanMessage) or getattr(msg, "type", None) == "human":
            content = getattr(msg, "content", "") or ""
            if isinstance(content, list):
                content = " ".join(
                    str(b.get("text", b) if isinstance(b, dict) else b) for b in content
                )
            text = str(content).strip()
            if text:
                humans.append(text)
    if len(humans) >= 2:
        return humans[-2]
    return ""


def resolve_tool_first_search_query(messages: list) -> str:
    """Build a search query; expand short pronoun follow-ups with prior human context."""
    raw_query = (latest_user_text(messages) or "").strip()
    query = _clean_query_text(raw_query)
    if len(query) > 400:
        query = query[:400]
    if not query:
        return raw_query[:400]
    if _is_true_pronoun_followup(raw_query):
        prior = _clean_query_text(_prior_human_text(messages))
        if prior and prior.lower() not in query.lower():
            combined = f"{prior} — {query}"
            return combined[:400]
    return query


def build_tool_first_web_search_message(messages: list) -> AIMessage:
    """Build an AIMessage with a deterministic web_search tool call."""
    query = resolve_tool_first_search_query(messages)
    call_id = f"toolfirst_{uuid.uuid4().hex[:12]}"
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "web_search",
                "args": {"query": query},
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def _turn_has_web_search_tool(messages: list) -> bool:
    for msg in messages:
        if (
            isinstance(msg, ToolMessage)
            and (getattr(msg, "name", None) or "") == "web_search"
        ):
            return True
        role = getattr(msg, "type", None) or getattr(msg, "role", None)
        if role == "tool" and (getattr(msg, "name", None) or "") == "web_search":
            return True
    return False


def _turn_has_successful_web_search(messages: list) -> bool:
    for msg in messages:
        name = getattr(msg, "name", None) or ""
        if name != "web_search":
            continue
        content = getattr(msg, "content", "") or ""
        if _web_search_tool_output_has_results(str(content)):
            return True
    return False
