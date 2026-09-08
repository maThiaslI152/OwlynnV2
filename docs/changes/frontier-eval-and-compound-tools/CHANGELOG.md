---
status: active
category: changelog
audience: agent
last_updated: 2026-09-08
owner: ai-agent
---

# Changelog: Frontier Benchmark Fixes & Compound Tool Chaining

## 2026-09-08 — Frontier Benchmark Fixes & Compound Tool Chaining

### What
- **Post-Write Tool Unbinding & HITL Safeguards**: In `src/agent/core/complex.py`, automatically unbind tools and force pure prose synthesis whenever `turn_has_successful_workspace_write` is satisfied, preventing models from looping or calling `ask_user` after a file write. Updated `should_strip_ask_user` in `src/agent/core/ask_user_guards.py` and tool binding in `src/agent/core/complex_prompt.py` to hard-gate `ask_user` stripping on successful writes.
- **Compound Tool Intent Disambiguation**: Updated `is_clear_workspace_write_intent` to exclude queries containing search intent keywords ("search the web", "search online", "look up", "weather in", etc.) so `tool_first_write` does not prematurely hijack compound multi-step search-and-save requests.
- **Negative Search Keyword Routing**: Added `_NEGATIVE_WEB_HINTS` across `src/agent/routing/deterministic.py`, `src/agent/routing/router.py`, and `src/agent/core/tool_first_web.py` to prevent negative web search phrases (e.g. "Without searching the web again...") from triggering web search tools.
- **In-Thread Conversation Recall**: Expanded `_CONVERSATION_RECALL_PATTERNS` in `src/agent/routing/deterministic.py` to route in-thread retrospective questions ("what city did we look up earlier") directly to complex LLM synthesis without tools.
- **Workspace File Watcher Path Resolution**: Added direct project workspace fallback via `get_project_workspace()` in `src/tools/core_tools.py` (`read_workspace_file`) before attempting scratch directory fallback scans.
- **Eval Runner Stall Prevention**: In `scripts/run_local_frontier_eval.py`, enhanced `should_exit_idle_tool_stall` to exit cleanly after graph idle confirmation rather than blocking on minimum character length thresholds for 900s.
- **Frontier Evaluation Verification**: Verified 100/100 scores across `F3.1` (Deep Tool Iteration), `F6.1` (Memory Retention), and `W1.1` (File Watcher), bringing total frontier benchmark accuracy to 96.4% (1735/1800 pts).

### Why
- Prevent runaway tool loops and unwanted human-in-the-loop pauses on completed workspace writes.
- Ensure multi-step agentic workflows (web search followed by file write) execute all tools in sequence rather than stopping at the first tool or prematurely writing blank files.
- Enable reliable conversational memory recall without tool poisoning or search re-execution.
- Eliminate idle stalls and timeout hangs in headless Playwright eval runners.

### Files
- `src/agent/core/complex.py`
- `src/agent/core/complex_prompt.py`
- `src/agent/core/ask_user_guards.py`
- `src/agent/core/tool_first_web.py`
- `src/agent/core/tool_first_write.py`
- `src/agent/routing/deterministic.py`
- `src/agent/routing/router.py`
- `src/tools/core_tools.py`
- `scripts/run_local_frontier_eval.py`
- `tests/test_ask_user_guards.py`
- `docs/evaluations/frontier-eval-2026-09-08.md`
