---
status: active
category: changelog
audience: agent
last_updated: 2026-09-08
owner: ai-agent
---

# Changelog: Pipeline & LangGraph Stability Optimizations

> **Purpose:** Eliminate PostgreSQL checkpointer table bloat, prevent orphan tool message schema crashes during turn compaction, debounce and consolidate background extraction into 1 pass, bypass redundant graph nodes via deterministic fast-path routing, and dynamically supersede contradictory memories in vector store.

## 2026-09-08 — Pipeline, LangGraph & Memory Stability Suite

### What

1. **P1: LangGraph Checkpoint Retention, Vacuum & Cascade Deletion** (`src/agent/core/checkpointer.py`, `src/agent/core/graph.py`, `src/memory/vector_lifecycle.py`, `src/api/idle_manager.py`):
   - Added `prune_thread_checkpoints(thread_id, keep_last=10)`: keeps the most recent N checkpoints and removes older writes and checkpoints from `checkpoint_writes` and `checkpoints`.
   - Added `purge_thread_checkpoints(thread_id)`: completely removes all checkpoints, writes, and blobs for deleted threads.
   - Added `vacuum_checkpointer(max_checkpoints_per_thread=20)`: sweeps deep threads and test artifacts (`test_%`, `test-e2e%`). Integrated into the idle resource manager (sweeps every 30m of system idle).
   - Upgraded `AsyncConnectionPool` initialization with explicit `await _pool.open()`, eliminating deprecation warnings.
   - Wired per-turn checkpoint pruning into `OwlynnAgentGraph.run()` finally block.

2. **P2: Atomic Turn Compaction & Orphan Tool Sanitization** (`src/agent/nodes/summarize.py`):
   - Replaced naive message slicing with atomic turn grouping (`_group_into_turns`): turns are partitioned into `[User -> AI (tools) -> Tool responses -> AI final]`.
   - Compaction summarizes only whole older turns without ever bisecting an active tool invocation chain.
   - Intermediate tool outputs fold into structured markdown (`## Code / Tool Results`) within the compaction summary.
   - Added defensive schema sanitization (`_sanitize_orphaned_tools`): converts any unlinked `ToolMessage` missing an immediate preceding `AIMessage` with matching `tool_calls` into a synthetic `HumanMessage` note, guaranteeing zero LangGraph/provider schema violations (`Chat completion calls must alternate between assistant with tool calls and tool responses`).

3. **P3: Debounced & Consolidated Background Memory Extraction** (`src/memory/extraction/prompts.py`, `src/memory/extraction/schema.py`, `src/memory/extraction/worker.py`):
   - Merged the 2 separate background LLM passes (atomic facts + procedural skills) into a single consolidated prompt (`build_unified_extraction_messages`) and parser (`parse_unified_extraction_response`), reducing background port 1234 inference volume by 50%.
   - Added configurable debouncing (`schedule_debounced_drain`, default 8s idle window), ensuring back-to-back chat turns batch together instead of spawning duplicate extraction jobs.

4. **P4: Graph Deterministic Fast-Path** (`src/agent/core/graph.py`):
   - Added `_should_bypass_scope_clarify(state)` checking `fast_path`, `_fast_path_direct`, and active `_tool_first_web_phase`.
   - Conditional edges from `memory_retrieve` and `auto_summarize` now route directly to `complex_llm` when fast-path criteria are met, cutting 1-2 redundant node hops and lowering TTFT.

5. **P5: Memory Vector Contradiction Resolution** (`src/memory/long_term.py`):
   - Added `_detect_contradiction_or_supersession`: detects linguistic shift indicators (`now`, `prefer ... instead of`, `switched to`), polar opposites (`light mode` vs `dark mode`), and version/parameter divergence before dedup logic.
   - Detected contradictions mark existing older facts as superseded (`active: false`, `superseded_by: new_id`).
   - Standard retrieval defaults to `active != false`, while dialect-aware execution cleanly handles both native PostgreSQL pgvector cosine distance (`embedding::vector <=> :vec`) and in-memory SQLite fallbacks (`_cosine_distance`).

### Why

- PostgreSQL `checkpoints` and `checkpoint_writes` previously grew without any pruning limit, accumulating thousands of rows during extended development sessions.
- In multi-turn tool calling, context compaction could prune an `AIMessage` with tool calls while leaving its `ToolMessage` behind, causing immediate crash on subsequent turns.
- Background memory extraction previously fired immediately after every single turn and performed two full LLM passes (atoms + skills), creating inference contention on the local llama.cpp server.
- Graph hops through `scope_clarify` added unnecessary latency on high-confidence fast-path and tool-first turns.
- Vector semantic deduplication masked version updates (e.g., "Python 3.11" vs "Python 3.12") because cosine distance was lower than `_DEDUP_THRESHOLD`, preventing fact updates from saving.

### Files

- `src/agent/core/checkpointer.py`
- `src/agent/core/graph.py`
- `src/agent/nodes/summarize.py`
- `src/memory/extraction/prompts.py`
- `src/memory/extraction/schema.py`
- `src/memory/extraction/worker.py`
- `src/memory/long_term.py`
- `src/memory/vector_lifecycle.py`
- `src/api/idle_manager.py`
- Tests: `tests/test_checkpointer_lifecycle.py`, `tests/test_summarize_node.py`, `tests/test_summarize_atomic_turns.py`, `tests/test_extraction_worker_optimizations.py`, `tests/test_graph.py`, `tests/test_memory_contradiction_resolution.py`
