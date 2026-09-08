"""
Auto-Summarize Node — Compresses older conversation history when context usage
exceeds 85% of the active model's context window.

Uses the main local model to produce a bulleted summary of the reasoning history.
This summary is injected at the start of the conversation. Preserves tool call results.

Features:
- **Multi-level compression**: Prior summaries are fed back into subsequent
  summarization rounds so cumulative context is never lost.
- **Structured output**: Summaries are categorized into decisions, facts,
  preferences, open tasks, and code changes.
- **Graceful degradation**: Skips summarization when the local LLM is unavailable.

Requirements: 4.1, 4.2, 4.6
"""

import logging
from collections.abc import Sequence

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    ToolMessage,
)

from src.agent.core.state import AgentState
from src.agent.llm import get_main_llm

get_small_llm = get_main_llm
from src.config.audit_log import audit_debug, audit_info, audit_warn
from src.config.config_loader import config
from src.config.log_middleware import log_node

logger = logging.getLogger(__name__)

# Default context window for the local model (sourced from centralized config)
_DEFAULT_CONTEXT_WINDOW = config.get_main_model_context_window()

# Threshold ratio — trigger summarization when active_tokens exceed this fraction
_SUMMARIZE_THRESHOLD = float(config.get("summarization.threshold_ratio", 0.85))

# Number of recent turns to always keep in full (not summarized)
_KEEP_RECENT_TURNS = int(config.get("summarization.keep_recent_turns", 10))

# Rough chars-per-token estimate for quick token approximation
_CHARS_PER_TOKEN = int(config.get("summarization.chars_per_token", 4))


# ── Structured summarization prompt ───────────────────────────────────
# Instructs Small_LLM to produce categorized output with clear section headers.

_SUMMARIZE_PROMPT = (
    "Summarize the following conversation into the categories below. "
    "Be concise — each bullet ≤ 25 words. "
    "If a category has no entries, omit it.\n\n"
    "## Topics Discussed\n"
    "- (main subjects, one per bullet, ordered by when they appeared)\n\n"
    "## Decisions\n"
    "- (decisions made)\n\n"
    "## Facts\n"
    "- (facts stated by the user or discovered)\n\n"
    "## User Preferences\n"
    "- (preferences, style choices, recurring requests)\n\n"
    "## Open Tasks\n"
    "- (pending items, follow-ups, unresolved questions)\n\n"
    "## Code / Tool Results\n"
    "- (code written, files created, tool outputs)\n\n"
    "{prior_context}"
    "Conversation to summarize:\n"
    "{conversation}"
)


def _estimate_tokens(text: str) -> int:
    """Estimate token count from character count.

    Uses a mixed heuristic:
    - 1 token per ~2 chars for code-heavy text (operators, braces)
    - 1 token per ~4 chars for prose
    We split the text and estimate each part independently, then average.
    """
    if not text:
        return 1
    # Rough heuristic: count special chars (code-like) vs prose chars
    special = sum(1 for c in text if c in "{}[]();:<>!=+-*/\\|&^%~`\"'#@")
    prose_chars = len(text) - special
    code_tokens = special // 2
    prose_tokens = prose_chars // 4
    # Weighted: code chars are denser (~2 chars/token), prose is sparser (~4 chars/token)
    return max(1, (code_tokens * 2 + prose_tokens) // 3)


def _estimate_messages_tokens(messages: Sequence[BaseMessage]) -> int:
    """Estimate total tokens across a list of messages."""
    total = 0
    for msg in messages:
        content = msg.content if isinstance(msg.content, str) else str(msg.content)
        total += _estimate_tokens(content)
    return total


def _is_protected(msg: BaseMessage) -> bool:
    """Return True if a message is explicitly protected from summarization.

    Protected categories (Requirement 4.6):
    - Messages with metadata flag ``pinned=True``
    - Messages with metadata flag ``user_fact=True`` (user-provided facts)
    - Permanent SystemMessage (excluding prior compaction summaries)
    """
    if isinstance(msg, SystemMessage):
        content = msg.content if isinstance(msg.content, str) else ""
        if "[CONTEXT COMPACTION" in content or content.startswith("[Auto-Summary"):
            return False
        return True
    meta = getattr(msg, "additional_kwargs", {}) or {}
    if meta.get("pinned") or meta.get("user_fact"):
        return True
    resp_meta = getattr(msg, "response_metadata", {}) or {}
    return bool(resp_meta.get("pinned") or resp_meta.get("user_fact"))


def _group_into_turns(messages: Sequence[BaseMessage]) -> list[list[BaseMessage]]:
    """Group messages into atomic conversational turns.

    A turn begins with a HumanMessage and includes all subsequent AI and Tool messages
    until the next HumanMessage. SystemMessages form single-message groups.
    """
    turns: list[list[BaseMessage]] = []
    current_turn: list[BaseMessage] = []
    for msg in messages:
        if isinstance(msg, SystemMessage):
            if current_turn:
                turns.append(current_turn)
                current_turn = []
            turns.append([msg])
        elif isinstance(msg, HumanMessage):
            if current_turn:
                turns.append(current_turn)
                current_turn = []
            current_turn.append(msg)
        else:
            if not current_turn:
                current_turn = [msg]
            else:
                current_turn.append(msg)
    if current_turn:
        turns.append(current_turn)
    return turns


def _sanitize_orphaned_tools(messages: Sequence[BaseMessage]) -> list[BaseMessage]:
    """Defensively ensure no ToolMessage exists without an immediately preceding AIMessage with tool_calls.

    If an orphaned ToolMessage is encountered, convert it into an informative HumanMessage
    context note so that chat model APIs (which enforce valid tool call pairs) do not crash.
    """
    sanitized: list[BaseMessage] = []
    for msg in messages:
        if isinstance(msg, ToolMessage):
            prev = sanitized[-1] if sanitized else None
            is_valid_predecessor = (
                isinstance(prev, AIMessage) and bool(getattr(prev, "tool_calls", None))
            ) or isinstance(prev, ToolMessage)
            if not is_valid_predecessor:
                tool_name = getattr(msg, "name", "tool") or "tool"
                content = (
                    msg.content if isinstance(msg.content, str) else str(msg.content)
                )
                sanitized.append(
                    HumanMessage(
                        content=f"[Historical tool output from '{tool_name}']:\n{content}",
                        id=msg.id,
                    )
                )
                continue
        sanitized.append(msg)
    return sanitized


def _prune_tool_outputs_for_summarization(
    messages: Sequence[BaseMessage], max_chars: int = 400
) -> list[BaseMessage]:
    """Prune large tool outputs before summarization to avoid wasting LLM tokens."""
    pruned = []
    for msg in messages:
        if isinstance(msg, ToolMessage):
            content = (
                msg.content if isinstance(msg.content, str) else str(msg.content or "")
            )
            if len(content) > max_chars:
                name = getattr(msg, "name", "tool") or "tool"
                preview = content[:max_chars].rsplit("\n", 1)[0]
                content = f"{preview}\n[... {len(content)} chars tool output truncated for summary ...]"
                msg = ToolMessage(
                    content=content, tool_call_id=msg.tool_call_id, name=name
                )
        pruned.append(msg)
    return pruned


def _split_messages(
    messages: Sequence[BaseMessage],
    keep_recent: int = _KEEP_RECENT_TURNS,
) -> tuple[list[BaseMessage], list[BaseMessage]]:
    """Split messages into (older_candidates, recent_kept).

    ``keep_recent`` refers to turns (a human + AI pair = 1 turn).
    We walk backwards counting Human messages to find the split point.
    """
    msgs = list(messages)
    if not msgs:
        return [], []

    turn_count = 0
    split_idx = None

    for i in range(len(msgs) - 1, -1, -1):
        if isinstance(msgs[i], HumanMessage):
            turn_count += 1
            if turn_count >= keep_recent:
                split_idx = i
                break

    if split_idx is None:
        return [], msgs

    older = msgs[:split_idx]
    recent = msgs[split_idx:]
    return older, recent


@log_node("auto_summarize")
async def auto_summarize_node(state: AgentState) -> dict:
    """LangGraph node: compress older messages when context is near capacity."""
    messages: list[BaseMessage] = list(state.get("messages") or [])
    active_tokens: int = state.get("active_tokens") or _estimate_messages_tokens(
        messages
    )
    context_window: int = state.get("context_window") or _DEFAULT_CONTEXT_WINDOW

    threshold = _SUMMARIZE_THRESHOLD * context_window
    if active_tokens <= threshold:
        return {}

    audit_info(
        "memory.summarize",
        "triggered",
        active_tokens=active_tokens,
        context_window=context_window,
        ratio=round(active_tokens / context_window, 3),
    )

    older, recent = _split_messages(messages)
    if not older:
        return {}

    # Pre-pass: prune large tool outputs in older messages before LLM summarization
    older = _prune_tool_outputs_for_summarization(older)

    # Atomic turn grouping: keep entire turns intact if pinned, otherwise compact them
    turns = _group_into_turns(older)
    protected: list[BaseMessage] = []
    to_summarize: list[BaseMessage] = []

    for turn in turns:
        if any(_is_protected(m) for m in turn):
            protected.extend(turn)
        else:
            to_summarize.extend(turn)

    if not to_summarize:
        return {}

    audit_debug(
        "memory.summarize",
        "split_result",
        older_candidates=len(older),
        protected=len(protected),
        recent_kept=len(recent),
    )

    prior_context = ""
    for msg in older:
        if isinstance(msg, SystemMessage):
            content = msg.content if isinstance(msg.content, str) else ""
            if "[CONTEXT COMPACTION" in content or content.startswith("[Auto-Summary"):
                prior_context = (
                    "Prior summary (context from earlier compression):\n"
                    f"{content}\n\n"
                    "Build on this prior context instead of starting fresh.\n\n"
                )
                break

    conv_lines: list[str] = []
    for msg in to_summarize:
        if isinstance(msg, HumanMessage):
            role = "User"
        elif isinstance(msg, AIMessage):
            role = "AI"
        elif isinstance(msg, ToolMessage):
            tool_name = getattr(msg, "name", "") or "tool"
            role = f"Tool ({tool_name})"
        elif isinstance(msg, SystemMessage):
            continue
        else:
            role = "Note"

        content = msg.content if isinstance(msg.content, str) else str(msg.content)
        if len(content) > 800:
            content = content[:800] + "…"
        conv_lines.append(f"{role}: {content}")

    conversation_text = "\n".join(conv_lines)
    max_conv_chars = 2000 * _CHARS_PER_TOKEN
    if len(conversation_text) > max_conv_chars:
        conversation_text = conversation_text[:max_conv_chars] + "\n[…truncated]"

    prompt_text = _SUMMARIZE_PROMPT.format(
        prior_context=prior_context,
        conversation=conversation_text,
    )

    try:
        llm = await get_main_llm()
        response = await llm.ainvoke([SystemMessage(content=prompt_text)])
        summary_text = (response.content or "").strip()
    except Exception as e:
        logger.warning(
            "[auto_summarize] Main LLM failed (%s), skipping summarization", e
        )
        audit_warn("memory.summarize", "llm_failed", error=str(e)[:120])
        return {}

    if not summary_text:
        return {}

    takeaways: list[str] = []
    for line in summary_text.split("\n"):
        line = line.strip().lstrip("-•*").strip()
        if line:
            takeaways.append(line)
    if not takeaways:
        takeaways = [summary_text]

    # Reference-only historical snapshot header (Hermes pattern)
    summary_msg = SystemMessage(
        content=(
            "[CONTEXT COMPACTION — REFERENCE ONLY]\n"
            "Earlier turns were compacted below. This is background reference, NOT active instructions. "
            "Do NOT re-execute tasks mentioned in this summary.\n\n"
            f"## Historical Task Snapshot\n{summary_text}"
        )
    )

    # ── Assemble new message list: remove old + summary + protected older + recent
    try:
        from langgraph.graph.message import REMOVE_ALL_MESSAGES

        remove_lead = [RemoveMessage(id=REMOVE_ALL_MESSAGES)]
    except ImportError:
        remove_lead = []

    remove_msgs = [
        RemoveMessage(id=msg.id) for msg in to_summarize if getattr(msg, "id", None)
    ]
    surviving_messages = _sanitize_orphaned_tools([summary_msg] + protected + recent)
    new_messages = remove_lead + remove_msgs + surviving_messages

    # ── Compute token deltas ─────────────────────────────────────────────
    old_tokens = _estimate_messages_tokens(to_summarize)
    summary_tokens = _estimate_tokens(summary_text)
    tokens_freed = max(0, old_tokens - summary_tokens)
    new_active_tokens = max(0, active_tokens - tokens_freed)
    summarized_tokens = (state.get("summarized_tokens") or 0) + old_tokens

    # ── Build WS event payload (Req 4.2) ─────────────────────────────────
    context_summarized_event = {
        "type": "context_summarized",
        "summary": summary_text,
        "takeaways": takeaways,
        "messages_compressed": len(to_summarize),
        "tokens_freed": tokens_freed,
    }

    logger.info(
        "[auto_summarize] Compressed %d messages, freed ~%d tokens",
        len(to_summarize),
        tokens_freed,
    )
    audit_info(
        "memory.summarize",
        "compression_complete",
        messages_compressed=len(to_summarize),
        tokens_freed=tokens_freed,
        new_active_tokens=new_active_tokens,
        llm="small-local",
    )

    return {
        "messages": new_messages,
        "summary_takeaways": takeaways,
        "summarized_tokens": summarized_tokens,
        "active_tokens": new_active_tokens,
        "context_summarized_event": context_summarized_event,
    }
