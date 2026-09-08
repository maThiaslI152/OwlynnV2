# Owlynn — Local AI Cowork Agent

[![Python](https://img.shields.io/badge/python-3.11+-blue)](https://python.org)
[![Node](https://img.shields.io/badge/node-20+-green)](https://nodejs.org)
[![CI](https://img.shields.io/badge/CI-local_scripts%2Fci.sh-059669)](scripts/ci.sh)
[![Frontend](https://img.shields.io/badge/frontend-React_19_%2B_Vite_8-61DAFB)](frontend-v2/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

A private, local-first AI productivity agent. **Default is fully local** (`cloud_routing_mode=local_only`); DeepSeek cloud is opt-in. Built on LangGraph with a unified Gemma 4 12B local engine, semantic memory, multi-tier web search, and an Electron desktop UI. Optimized for Apple Silicon (M4 Air 24 GB).

---

## What It Does

Owlynn is a **desktop AI coworker** that keeps your data local. It reasons through complex tasks, calls tools (web search, file ops, document generation, notebook execution, screen/terminal context), remembers across sessions via vector memory, and gates sensitive operations behind human approval — cloud escalation is opt-in.

**Target user**: Developers and power users on Apple Silicon who want a privacy-respecting assistant with pentest/research workflows, optional cloud reasoning, and extensible tools/skills.

---

## Highlights

| Capability | Summary |
|------------|---------|
| **Semantic Cache** | Repeated questions answered in **< 100ms** — full LangGraph pipeline bypassed via PostgreSQL pgvector cosine similarity |
| **Unified Local Engine** | Single `gemma-4-12b-agentic` model with lossless MTP speculative decoding (~180 tok/s on M4 Air) powers routing, simple chat, extraction, and pentest |
| **Pipeline & LangGraph Stability** | Per-turn checkpoint pruning (`keep_last=10`, -74% bloat), 30m idle vacuum, atomic turn compaction, debounced extraction (-50% overhead) |
| **Frontier Benchmark** | **96.4%** local accuracy on unified Gemma 4 12B; 100% on compound workspace tool chaining, file watching, and conversational recall |
| **Routing & Fast-Path** | Deterministic + local-first → `simple` \| `complex-default` (12B) \| optional `complex-cloud` (DeepSeek); deterministic fast-path bypass |
| **Latency** | Simple/trivia: one 12B generate, no tool schemas, coherence skipped; web: tool-first search then short synthesis |
| **Memory Orchestration** | PostgreSQL 16 + pgvector durable hub, single-pass debounced extraction worker, dynamic contradiction supersession, thought graph |
| **Native Document Intake** | 100% in-process PyMuPDF (`fitz`) and in-project Docling models (`.models/docling/`) — zero container overhead |
| **Screen Assist** | macOS tmux capture, Accessibility API, browser tab, Kali SSH tmux (Python tools) |
| **HITL** | Security proxy + plan review for sensitive tool calls; `require_approval` default; destructive command blocking |
| **Search** | Browser extension (tier 0.2) → curl_cffi → DDGS → Playwright; SearXNG opt-in |
| **Pentest Mode** | Hidden by default (`features.pentest_enabled=false`); Kali via Lima when enabled — never cloud; CAD Hypershade graph |
| **Study Mode** | 16 study tools, SM-2 flashcard review, quiz sessions, exam countdown |

Full roadmap & status: [`docs/STATUS.md`](docs/STATUS.md)

---

## Architecture

### Full Request Lifecycle (with Semantic Cache & Fast-Path)

```
WebSocket intake
      │
      ▼
Semantic Cache check (PostgreSQL pgvector, 0.92 cosine similarity threshold)
      │
      ├─ CACHE HIT  → stream reply instantly → idle             < 100ms, no LLM cost
      │
      └─ CACHE MISS ─────────────────────────────────────────────────────────────┐
                                                                                  ▼
memory_inject_lite ──► profile, persona, topics (no vector search)
      │
      ▼
router ──► simple | complex-default | complex-cloud (opt-in); memory gate + scenario id
      │
      ▼
memory_retrieve ──► gated vector memory + scenario markdown; sets active_tokens
      │
      ▼
auto_summarize? ──► if active_tokens > 85% context window (atomic turn compaction)
      │
      ├── simple ──► coherence (skipped) ──────────────────────► memory_write ──► END
      │                                                                │
      ├── [deterministic fast-path] ───────────────────────┐          └──► store_semantic_cache()
      │                                                    ▼
      └── scope_clarify ──► complex_llm ◄──────────────────┐
                │              │                             │
                │    tool-first web_search (no bind_tools)   │
                │    or bind_tools planning                  │
                │              │                             │
                │    plan_review / security_proxy (HITL)     │
                │              ▼                             │
                │         tool_action ───────────────────────┘
                │
                ▼
           coherence_check (skipped on short/web success) → memory_write → END
```

### Tech Stack

| Layer | Technology |
|-------|------------|
| Backend | FastAPI + LangGraph + Python 3.11+ (Native macOS) |
| Frontend | React 19 + TypeScript (Vite 8) + Zustand 5, Electron desktop |
| Local LLM | `gemma-4-12b-agentic-fable5-composer2.5-v2-3.5x-tau2@q4_k_m` (Unified engine via in-project llama.cpp with MTP speculative decoding ~180 tok/s or Ollama) |
| Cloud LLM | `deepseek-v4-flash` / `deepseek-v4-pro` (Optional complex reasoning) |
| Semantic Cache & LTM | PostgreSQL 16 + `pgvector` (`mxbai-embed-large-v1` 1024 dims on port 1235) |
| Checkpointing | PostgreSQL `AsyncPostgresSaver` (per-turn pruning `keep_last=10` + 30m idle vacuum) |
| File processing | Native PyMuPDF (`fitz`) + Docling v2 (in-project `.models/docling/`) |
| Memory | PostgreSQL pgvector + JSON STM; single-pass debounced extraction worker; dynamic contradiction supersession |
| Search | Multi-tier: browser extension → curl_cffi / DDGS → Playwright; SearXNG opt-in |
| Testing | pytest + hypothesis (backend, 1,072+ tests), vitest (frontend, 159 tests), 96.4% frontier benchmark |
| CI | Local [`scripts/ci.sh`](scripts/ci.sh) (pre-push hook) |

---

## Project Structure

```text
src/
  agent/
    core/           graph.py, llm.py, state.py, tool_sets.py, complex_prompt.py, complex_executor.py
    routing/        router.py, router_utils.py, tool_first_web.py
    nodes/          simple.py, complex.py, memory.py, summarize.py, coherence.py
                    security_proxy.py, scope_clarify.py, plan_review.py
    hitl/           policy.py, context.py, scope_heuristics.py

  memory/
    long_term.py          # LTM (PostgreSQL + pgvector)
    memory_manager.py     # STM (JSON)
    semantic_cache.py     # PostgreSQL pgvector semantic response cache
    thought_graph.py      # Persistent ThoughtNode/ThoughtEdge graph
    extraction/           # async atom extractor worker
    scenarios.py          # pentest + research scenario loader

  tools/
    core_tools.py, web_tools.py, doc_generator.py, notebook.py, skills.py, registry.py
    study_tools.py        # 16 study tools (flashcards, quiz, SM-2, export)
    pentest_tools.py      # 67 pentest tools (wireless, recon, exploit, screen assist)
    screen_assist/        # tmux, AX, browser, Kali SSH streaming

  api/
    server.py             # FastAPI app
    ws/handler.py         # WebSocket handler (semantic cache integrated)
    routes/               # REST endpoints (study, pentest, graph, browser_extension …)

scenarios/
  pentest/, research/     # playbook + constraints markdown

lima/kali.yaml            # Lima VM for Kali Linux (pentest mode)
frontend-v2/              # React + Electron UI
tests/                    # pytest + benchmarks + contract tests
docs/                     # architecture, guides, API reference, standards
```

---

## Entry Points

```text
src/api/server.py              # FastAPI (REST + WebSocket + OpenAI-compatible API)
src/agent/core/graph.py        # LangGraph builder, init_agent()
frontend-v2/electron/main.ts   # Electron main process
frontend-v2/src/App.tsx        # React shell + WebSocket lifecycle
./start.sh                     # Full stack launcher
```

---

## Configuration

Settings live in `src/config/defaults.yaml` (override chain: YAML → env → `user_profile.json`).

### Environment Variables

| Variable | Description |
|----------|-------------|
| `DATABASE_URL` | PostgreSQL connection URL (checkpoints + vector memory + semantic cache) |
| `SEARXNG_URL` | Optional self-hosted search |
| `DEEPSEEK_API_KEY` | Optional cloud route (`complex-cloud`) |
| `KALI_SSH_HOST` | Remote Kali VM for `capture_kali_terminal` |
| `SCREEN_ASSIST_TMUX_SESSION` | Default local tmux session name |
| `OPTIMIZE_FOR_M4` | M4 Air timeouts and memory limits |

### LLM Setup

| Slot | Default model | Role |
|------|---------------|------|
| Main / Local | `gemma-4-12b-agentic-fable5-composer2.5-v2-3.5x-tau2@q4_k_m` | Unified local model (routing, simple, complex, pentest) |
| Cloud | `deepseek-v4-flash` | DeepSeek V4 (`complex-cloud` opt-in) |
| Embedding | `text-embedding-mxbai-embed-large-v1` (1024 dims) | Memory + RAG + semantic cache vectorizer |

Local models run via in-project `llama.cpp` (with lossless MTP draft speculative decoding via `scripts/run_llama_server.sh`) or Ollama.

---

## Performance & Latency

| Scenario | Latency |
|----------|---------|
| **Semantic cache hit** | **< 100ms** TTFT — graph never runs |
| Simple query (local 12B) | < 2s TTFT |
| Complex query (cloud DeepSeek V4) | < 15s TTFT |
| Tool execution (single call) | < 5s |

Full SLOs: [`docs/standards/PERFORMANCE_SLOS.md`](docs/standards/PERFORMANCE_SLOS.md)

---

## Mode System

Owlynn has three modes that change the UI, tools, and system prompt:

| Mode | Response Style | Canvas Renderer | Role |
|------|---------------|-----------------|------|
| **Normal** | User choice | **Coggle Organic Mindmap** | General tasks, coding, writing, research |
| **Study** | `learning` | **Mastery Knowledge Tree** | Courses, flashcards, quizzes, exam prep |
| **Pentest** | `concise` | **Autodesk Maya Hypershade Node Editor** | Security assessments via Kali Lima VM |

Pentest mode **never** uses cloud APIs — enforced at the router level.

---

## Tools

| Category | Tools | Count |
|----------|-------|-------|
| Web & Search | `web_search`, `fetch_webpage`, `deep_research` | 3 |
| Workspace Files | `read_workspace_file`, `write_workspace_file`, `edit_workspace_file`, `list_workspace_files`, `delete_workspace_file` | 5 |
| Document Gen | `create_docx`, `create_xlsx`, `create_pptx`, `create_pdf` | 4 |
| Compute | `notebook_run`, `notebook_reset` | 2 |
| Memory | `recall_memories`, `recall_all_memories`, `forget_memory`, `search_workspace_docs` | 4 |
| Screen assist | `capture_local_terminal`, `read_screen_element`, `get_active_browser_context`, `capture_kali_terminal` | 4 |
| Study | `course_register`, `flashcard_deck_create`, `flashcard_review`, `quiz_session_start`, `export_study_sheet`, + 11 more | 16 |
| Pentest | Wireless, recon, exploitation, privilege escalation, AD, OSINT, live terminal streaming | 67 |
| HITL | `ask_user` | 1 |

Full references: [`docs/features/TOOLS.md`](docs/features/TOOLS.md), [`docs/features/PENTEST.md`](docs/features/PENTEST.md), [`docs/features/STUDY.md`](docs/features/STUDY.md)

---

## Testing & Local CI

```bash
./scripts/ci.sh              # Full suite (Python + frontend + build)
./scripts/ci.sh --quick      # Skip frontend production build
./scripts/ci.sh --python-only
./scripts/ci.sh --benchmarks # Latency benchmarks
```

**Current suite (local CI):** 1,072+ backend unit/property tests, 22 audit/contract tests, 159 frontend Vitest tests (100% passing), 96.4% local frontier benchmark accuracy.

---

## Documentation Hub

**AI agents:** start at [`AGENTS.md`](AGENTS.md) → [`docs/development/PROJECT_GUIDE.md`](docs/development/PROJECT_GUIDE.md).

| Doc | Topic |
|-----|-------|
| [`AGENTS.md`](AGENTS.md) | Agent onboarding and task routing |
| [`docs/README.md`](docs/README.md) | Documentation index & reading order |
| [`docs/STATUS.md`](docs/STATUS.md) | System health & capability status |
| [`docs/development/PROJECT_GUIDE.md`](docs/development/PROJECT_GUIDE.md) | File map by task |
| [`docs/architecture/overview.md`](docs/architecture/overview.md) | Architectural overview |
| [`docs/architecture/AGENT_FLOW.md`](docs/architecture/AGENT_FLOW.md) | LangGraph execution pipeline |
| [`docs/architecture/POSTGRES_MEMORY_LIFECYCLE.md`](docs/architecture/POSTGRES_MEMORY_LIFECYCLE.md) | PostgreSQL checkpoints, pgvector & extraction |
| [`docs/architecture/HITL.md`](docs/architecture/HITL.md) | Human-in-the-loop security proxy & policies |
| [`docs/features/SEMANTIC_CACHE.md`](docs/features/SEMANTIC_CACHE.md) | Semantic response cache (< 100ms hits) |
| [`docs/features/MEMORY.md`](docs/features/MEMORY.md) | Full memory system (STM, LTM, personal, thought graph) |
| [`docs/features/STUDY.md`](docs/features/STUDY.md) | Study mode tools and course system |
| [`docs/features/PENTEST.md`](docs/features/PENTEST.md) | Pentest mode and Kali Lima VM |
| [`docs/features/WEB_SEARCH.md`](docs/features/WEB_SEARCH.md) | Multi-tier search fallback architecture |
| [`docs/standards/PERFORMANCE_SLOS.md`](docs/standards/PERFORMANCE_SLOS.md) | Latency and memory SLOs |
| [`docs/INDEX.md`](docs/INDEX.md) | Machine-readable manifest |

---

## License

[MIT](LICENSE)
