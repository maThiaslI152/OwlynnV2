---
status: active
category: changelog
audience: agent
last_updated: 2026-08-27
owner: ai-agent
---

# Changelog: Architecture Upgrades & Cross-Platform Modernization

## 2026-08-27 — Architecture Upgrades

### What
- **Monitoring**: Replaced macOS-specific `pmset` with cross-platform `psutil.sensors_battery()` in `power_monitor.py`.
- **LLM Backend**: Migrated default configuration from LM Studio to `llama.cpp`. Removed LM Studio specific unload API calls from `idle_manager.py`.
- **Trace Logging**: Implemented trace file rotation (retains the last 20 traces) in `trace_writer.py` to prevent disk bloat. Added built-in error reporting for long response times (TTFT > 15s) and tool failures.
- **Organic Mindmap Persistence**: Enabled aggressive topic cluster merging in `thought_graph.py` to unify chat threads dynamically without relying on trace files for continuity.
- **Tool Retry Loop**: Capped unbounded LLM tool retries in `complex_tool_action.py` via `_consecutive_tool_errors` state tracking.
- **Web Search Schema**: Renamed `focus_query` to `rerank_context` in `web_tools.py` to prevent LLM schema confusion and dropped `query` arguments.

### Why
- To support cross-platform execution (Linux/Windows).
- The user primarily uses `llama.cpp` for execution.
- Prevent indefinite trace file accumulation.
- Provide clear automated observability for anomalies.
- Reduce dependency on physical files for conversational threads.
- Prevent unbounded LLM generation loops when tools fail repeatedly.
- Resolve LLM schema confusion by avoiding overlapping parameter names.

### Files
- `src/api/power_monitor.py`
- `src/api/idle_manager.py`
- `src/config/trace_writer.py`
- `src/api/ws/handler.py`
- `src/config/defaults.yaml`
- `src/memory/thought_graph.py`
- `src/tools/web_tools.py`
- `src/tools/web_retrieval.py`
- `src/agent/core/complex_tool_action.py`
- `src/agent/core/state.py`
- `docs/debugging/logging.md`
- `docs/architecture/overview.md`
- `docs/debugging/agent-graph.md`
- `AGENTS.md`
