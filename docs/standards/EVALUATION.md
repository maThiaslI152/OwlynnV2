---
status: active
category: standards
last_updated: 2026-09-08
owner: ai-agent
audience: agent
---

# Evaluation Standard

> **Purpose:** How to run automated browser evaluations against the **current** Owlynn stack (local-first routing, ToolActivityCard UI, memory, vision proxy, file watcher).

## CI vs evaluation

| Layer | Command | Purpose |
|-------|---------|---------|
| Pre-push | `./scripts/ci.sh --quick` | pytest + vitest + ruff/mypy |
| Live cloud | `./scripts/ci.sh --network` | DeepSeek E2E, KV cache, chat matrix (`DEEPSEEK_API_KEY`) |
| Benchmarks | `./scripts/ci.sh --benchmarks` | Router/complex/memory latency → `tests/benchmarks/benchmark_report.json` |
| **Frontier eval** | `python scripts/run_local_frontier_eval.py` | ~19-turn scored routing + tools + memory + vision + formats |
| **GDP follow-up E2E** | `python scripts/manual/e2e_gdp_followup_ws.py` | WS-only: capital → GDP follow-up; cache-bust; requires live `web_search`; records `ttft_ms` |
| **Usable 3-turn E2E** | `python scripts/manual/e2e_topic_drift_ws.py --profile usable` | simple → web → `write_workspace_file`; functional gate for daily Normal chat |
| **Educator eval** | `python scripts/run_educator_eval.py` | 8-turn UID10667 study session (EDU1–EDU8); optional, needs fixtures |
| **Frontier comparison** | `python scripts/run_frontier_comparison_eval.py` | Quality A/B: Owlynn vs raw DeepSeek V4 + blind pro judge |
| **Conversation eval** | `python scripts/run_browser_eval.py` | 12-prompt multi-topic run (qualitative) |
| **Extension eval** | `python scripts/run_extension_eval.py` | 14-turn scored browser extension feature test (EX1–EX6; uses Python mock extension) |

Eval scripts are **not** in the CI gate — they need LM Studio + running stack (+ optional DeepSeek key).

**Checklist before eval:** `./scripts/ci.sh --quick` → `./start.sh` → confirm `:8000` + `:5173` connected.

---

## Browser Extension Eval (`run_extension_eval.py`)

Tests all four Browser Bridge feature tracks with a **Python mock extension client** — no real Brave/Chrome is needed.

### Pass Standard

| Band | Score | Signal |
|------|-------|--------|
| ✅ Pass | ≥ 75% | Extension suite healthy |
| ⚠️ Marginal | 60–74% | Investigate specific tracks |
| ❌ Fail | < 60% | Regression |

Track 6 (Connection Lifecycle) must always score **100%**.

### Tracks

| Track | ID range | What is tested |
|-------|----------|----------------|
| Active Tab Context | EX1.x | Tab URL/title/text retrieval, selected text |
| Visual Context | EX2.x | Screenshot → vision proxy invocation |
| Interactive DOM | EX3.x | click, type, scroll dispatch via `active_browser_action` |
| Background Scraping | EX4.x | Multi-URL fetch via `browser_background_fetch` |
| Moodle Extraction | EX5.x | Moodle-structured tab context, grades, assignments |
| Connection Lifecycle | EX6.x | Auto-connect, graceful missing extension |

### Per-turn scoring rubric

| Criterion | Points |
|-----------|--------|
| Correct tool called | +40 |
| Non-empty response | +20 |
| Marker found in reply | +25 |
| No DSML leak | +10 |
| No crash / graceful reply | +5 |
| Wrong/missing tool | −20 |
| Tool returned error | −10 |
| DSML leak | −15 |
| Premature complete (tool stall) | −10 |
| Extension required but disconnected | cap 30 |

### Usage

```bash
# Standard run (Python mock extension)
python scripts/run_extension_eval.py

# Single track
python scripts/run_extension_eval.py --track EX5

# Real Brave extension (must be open and connected)
python scripts/run_extension_eval.py --no-mock
```

Report is written to `docs/evaluations/extension-eval-<date>.md`.

---


## Architecture assumptions (2026-08-22)

```text
memory_inject_lite → router → memory_retrieve → auto_summarize?
  → simple | scope_clarify → complex_llm → tool_action (loops) → memory_write
Routes: simple | complex-default (local Gemma 4 12B Agentic) | complex-cloud (DeepSeek V4) | vision | vision_cloud
UI: StatusBar (26px minimal bottom bar) + ToolActivityCard + HitlPromptCard interleaved in `.messages` timeline
Models: Unified Local (`gemma-4-12b-agentic-fable5-composer2.5-v2-3.5x-tau2@q4_k_m`), Vision Proxy (`baidu.unlimited-ocr`), Embeddings (`text-embedding-mxbai-embed-large-v1` 1024-dim pgvector)
```

### Pipeline diagram

```mermaid
flowchart TD
  subgraph graph [LangGraph backend]
    inject[memory_inject_lite]
    router[router]
    retrieve[memory_retrieve]
    summarize[auto_summarize]
    simple[simple_node]
    scope[scope_clarify]
    complex[complex_llm]
    plan[plan_review]
    sec[security_proxy]
    tools[tool_action]
    memwrite[memory_write]
    inject --> router --> retrieve --> summarize
    summarize --> simple --> memwrite
    summarize --> scope --> complex
    complex --> plan --> sec --> tools
    tools --> complex
    complex --> memwrite
  end
  subgraph ui [Browser eval observes]
    sb[StatusBar model/route/confidence]
    orch[OrchestrationPanel popover details]
    toolcard[ToolActivityCard in chat]
    hitl[HitlPromptCard pending]
    composer[Composer stop vs send]
  end
  router --> sb
  router --> orch
  tools --> toolcard
  plan --> hitl
  sec --> hitl
  graph --> composer
```

### Observation map

| Graph stage | WS event | UI element |
|-------------|----------|------------|
| Router decision | `router_info` | `.sb-route`, `.route-badge`, `.sb-confidence`, `.orchestration-gauge-value`, Source row |
| Model selection | `model_info` | `.sb-label`, `.model-badge` |
| Tool execution | `tool_execution` | `.tool-activity-card`, `.tool-activity-name code` |
| HITL | `interrupt` | `.hitl-prompt-card.hitl-pending`, `.hitl-btn-approve` |
| Graph running | `status: reasoning` | `.composer-send.is-stop`, `.tool-activity-running`, `.streaming-cursor` |
| Memory write | `memory_updated` | `.status-bar [title*="Memory"]`, `.orchestration-memory-ok` ("Saved") |
| Context compress | `context_summarized` | `.orchestration-compression` |
| File watcher | `file_status` | (backend only; assert via `/api/files` + `.processed/`) |

### Profiles

| Profile | When | Complex route expected |
|---------|------|----------------------|
| `cloud` | Escalation ON + valid key | `complex-cloud`, `vision_cloud` |
| `local` | Escalation off or no key | `complex-default`, `vision` |
| `auto` | Read from `/api/unified-settings` + `/api/cloud-status` | Resolved at run start |

**Primary baseline:** `cloud-auto` (production-like).

## Turn complete criteria

A turn is **complete** when all of:

1. No `.composer-send.is-stop` (graph not running)
2. No `.hitl-prompt-card.hitl-pending`
3. No `.tool-activity-running`
4. No `.streaming-cursor`
5. Final assistant bubble passes quality gate (min chars, no DSML when tools required)

HITL is resolved in-loop: scope → first `.hitl-choice-btn` + approve; plan/security → `.hitl-btn-approve`.

## Frontier evaluation (`run_local_frontier_eval.py`)

### Profile expectations (local-first)

Default product profile is `cloud_routing_mode=local_only`. With `--profile local`, unresolved `complex` expectations score as **`complex-default`** (not `complex-cloud`). Prefer WS `router_info` / `model_info`; DOM fallback uses `.model-badge` / StatusBar model control (never the Connection `"Connected"` label). Each exchange records `ttft_ms` when chunks arrive. Pending HITL that cannot be confirmed aborts after ~30s.

Mindmap UI: open via `?project_id=` (no sidebar project list); switch to Chat layout for HITL cards; New Thread uses a dialog accept.

### Turn matrix (cloud-auto / historical)

| ID | Topic | Expected route (auto) | Key asserts |
|----|-------|----------------------|-------------|
| F1.1 | Simple greeting | `simple` | no tools |
| F2.1 | Code review | `complex-cloud` (→ `complex-default` under `--profile local`) | response quality; avoid endless `ask_user` when no code attached |
| F3.1 | Web + file write | `complex-cloud` | `web_search`, `write_workspace_file`, HITL |
| F4.1 | Read file | `complex-cloud` | `read_workspace_file` |
| F5.1 | React codegen | `complex-cloud` | long response |
| F6.1 | Conversation recall | `complex-cloud` | Tokyo/tokyo_weather.txt in answer |
| F7.1 | Frontier quality | `complex-cloud` | `model_tier == flash` (frontier hints do **not** auto-escalate tier) |
| F7.2 | Pro tier path | `complex-cloud` | `model_tier == pro` after profile bump |
| F8.1 | Router LLM | `complex-cloud` | live path is deterministic; treat as complex quality check |
| F9.1 | Vision OCR | `vision_cloud` | OCR marker in answer (`baidu.unlimited-ocr`); `local_only` keeps complex-default when cloud off |
| M1.1 | Memory seed | `complex-cloud` | WS `memory_updated` |
| M1.2 | Session recall | `complex-cloud` | codeword ZEBRA-42 |
| M2.1 | LTM cross-thread | `complex-cloud` | codeword in new chat (PostgreSQL pgvector 1024-dim) |
| M4.1 | Retrieval gate | `simple` | no `memory_updated` |
| W1.1 | File watcher | `complex-cloud` | `read_workspace_file`, `.processed/` |
| FF1–FF4 | Formats pdf/docx/xlsx/csv | `complex-cloud` | marker string in answer |

Fixtures: `assets/eval_fixtures/` (generate via `python scripts/generate_eval_fixtures.py`).
Latest local benchmark report: [`docs/evaluations/frontier-eval-2026-09-08.md`](../evaluations/frontier-eval-2026-09-08.md) (Gemma 4 12B Metal baseline, 91.2% aggregate score, 98.3% memory suite).

### Manual WS regression (GDP follow-up)

```bash
PYTHONPATH=. python scripts/manual/e2e_gdp_followup_ws.py
```

Cache-busts T2; requires live `web_search`; asserts no tool-leak syntax; prints `ttft_ms` / `elapsed_s`.

### Source of truth: WebSocket stream

Routing, tools, and task category are scored from **captured WS events**, not DOM scrapes
(ToolActivityCards are unreliable in headless Chromium):

- `tool_execution` (status != error) → `executed_tools`
- `router_info` `metadata.route` / `classification_source` → route + source
- `router_info` `metadata.features.task_category` → vision detection (`vision`/`vision_cloud`)
- first `chunk` timestamp → `ttft_ms`

DOM scrape is kept only as a fallback (model badge / route — never Connection status). Both are stored (`executed_tools_ws`, `executed_tools_dom`).

### Scoring (`eval_version: 2026-06-11`, per turn /100)

| Criterion | Points |
|-----------|--------|
| Route match (tier-aware) | 35–40 |
| Non-empty response (min chars) | 15–20 |
| Expected tools (timeline scrape) | 25–40 |
| Recall / marker match | +20 (when declared) |
| Tier match (`flash` / `pro`) | +15 |
| Source match (`llm_classifier`) | +15 |
| WS events (`memory_updated`, `file_status`) | +5 each |
| File processed | +10 |
| DSML leak | −15 |
| Premature complete (DSML or missing tools at idle) | −10 |
| Cloud fallback on cloud-intended turn | cap **49** (`cloud_scoring: cloud_fallback_fail`) |

**Cloud scoring strictness:** When `runtime_profile` is `cloud`/`auto` and the turn expects `complex-cloud` or `vision_cloud`, finishing on a local fallback route caps the grade at 49. Runtime fallback is **not** blocked — this is eval-only. Exempt: `small-local`, vision profile, `simple` route, `--profile local`.

Skipped turns (Mem0 offline, vision unavailable) are excluded from `max_score`.

### Prerequisites

- `./start.sh` (backend `:8000`, frontend `:5173`)
- LM Studio with models from `defaults.yaml`
- Playwright: `pip install playwright && playwright install chromium`
- Optional: `DEEPSEEK_API_KEY`, Redis/Qdrant for M2 LTM turn

### Commands

```bash
# Production-like (cloud-first):
PYTHONPATH=. python scripts/run_local_frontier_eval.py --profile auto

# Local-only regression:
PYTHONPATH=. python scripts/run_local_frontier_eval.py --cloud-off --profile local

# Strict cloud debug (no Qwen fallback on compute paths — fail with large-cloud-failed):
PYTHONPATH=. python scripts/run_local_frontier_eval.py --profile cloud --strict-cloud
PYTHONPATH=. python scripts/run_educator_eval.py --profile cloud --strict-cloud
PYTHONPATH=. python scripts/run_browser_eval.py --strict-cloud

# Re-run failed turns only:
PYTHONPATH=. python scripts/run_local_frontier_eval.py --profile cloud --strict-cloud --ids F5.1

# Opt out of strict mode (allow silent Qwen fallback again):
PYTHONPATH=. python scripts/run_local_frontier_eval.py --profile cloud --allow-local-fallback
```

Set `PYTHONPATH=.` (repo root) when running eval scripts so `src` imports resolve.

### Strict cloud mode

When `cloud_no_local_fallback` is enabled (via `--strict-cloud` on cloud profile runs):

- **Blocked:** local complex fallback routes (previously routing to local model)
- **Allowed:** unified local model `gemma-4-e2b-heretic-uncensored-mlx` (routing, vision proxy, and memory extraction)
- **Failure badge:** `large-cloud-failed` or `small-local-failed` with explicit error text
- **Scoring:** cloud-intended turns ending on fallback badges cap at grade 49 (`cloud_fallback_fail`)
- **Preflight:** `--profile cloud` exits if `/api/cloud-status` reports `key_valid: false`

Config: `cloud.no_local_fallback` in `defaults.yaml`, profile field `cloud_no_local_fallback`, env `OWLYNN_CLOUD_NO_FALLBACK`.

Run JSON includes `strict_cloud: true` and `qwen_fallback_turns[]` with `fallback_chain` reasons for triage.

**Automated eval harness (2026-06-18):** During runs, scripts temporarily set `scope_clarification_enabled=false`, `plan_review_enabled=false`, and `execution_policy=auto_approve` (restored on exit). Educator and browser eval call `reset_circuit_breaker()` per turn. Frontier waiter prefers `assistant.message` WS text and turn-scoped DOM scrape (`BUG-29`).

**Cloud tool-loop (BUG-27):** Completed `write_workspace_file` tool-call args are compacted in `cloud_payload.py` before DeepSeek replay so round-2 invokes do not resend multi-KB `content` blobs. Config: `tool_output.max_api_tool_arg_chars` (default 2048).

Canonical strict-cloud report: [`docs/evaluations/strict-cloud-debug-2026-06-16.md`](../evaluations/model-benchmark-2026-06-27.md).

```bash
# Educator / UID10667 PDF study (5 turns, learning mode):
python scripts/prepare_uid10667_fixtures.py
python scripts/run_educator_eval.py --profile auto
```

### Educator eval (EDU1–EDU8)

| Turn | Focus | Pass (≥70) |
|------|-------|------------|
| EDU1 | Attach chapter 1 PDF, study guide | `read_workspace_file`, no `web_search`, ≥2 course keywords |
| EDU2 | Quiz same thread | ≥2 keywords in quiz |
| EDU3 | User criticism | Acknowledgment + revision language |
| EDU4 | Self-reinforcement | Acknowledgment (informational) |
| EDU5 | New chat struggle recall | Topic + substantive recall (misconception/correction); denial phrases fail |
| EDU6 | Flashcard deck from chapter | `flashcard_deck_create` or PDF read; flashcard keywords |
| EDU7 | Mock exam weak areas | Questions + weak-area language; `quiz_session_start` preferred |
| EDU8 | Step-by-step + MCQ widget | `owlynn-steps` or `owlynn-quiz` fence via `render_interactive_block` |

Fixtures: `assets/eval_fixtures/uid10667/` via `python scripts/prepare_uid10667_fixtures.py --source <UID10667 folder>`.

Artifacts: `data/educator_eval_run_data.json`, `assets/educator_eval_screenshots/`, `docs/evaluations/educator-eval-YYYY-MM-DD.md`.

### Artifacts

| Path | Content |
|------|---------|
| `data/frontier_eval_run_data.json` | Telemetry, grades, `eval_version`, profile |
| `assets/frontier_eval_screenshots/` | Per-turn PNGs |
| `assets/eval_fixtures/` | pdf/docx/xlsx/csv/png test files |
| `docs/evaluations/local-frontier-eval-YYYY-MM-DD.md` | Human summary |

## Comparative quality evaluation (`run_frontier_comparison_eval.py`)

**Purpose:** Answer whether Owlynn's full system (router, memory, tools, RAG, local models) adds value over **raw DeepSeek V4 frontier chat** on the same prompts — with an unbiased quality score and an improvement-focused report.

### Two-arm design

| Arm | What runs | Model tier |
|-----|-----------|------------|
| **Owlynn** | Browser → WebSocket → full LangGraph pipeline | `flash` (cloud path) |
| **Baseline** | Direct `AsyncOpenAI` chat completion | `flash` (same tier) |
| **Judge** | Blind A/B rubric scorer | `pro` |

Baseline system prompt: `"You are a helpful assistant."` (minimal, like a chat UI). Owlynn uses its full stable system prompt — we compare **products**, not prompts.

### Fairness controls

- **Blind labels:** judge sees Response A / B only
- **Dual-order:** each pair judged twice with A/B swapped; inconsistent orders → `tie`
- **Symmetric vendor:** both arms use DeepSeek — judge does not favor either vendor
- **Category split:**
  - `chat` (8 prompts): self-contained reasoning/code/creative — **headline quality** win/tie/loss
  - `capability` (6 prompts): web/files/memory/vision — **task_success** + differentiation metric

### Rubric (judge JSON, 1–5 per dimension)

`correctness`, `completeness`, `instruction_following`, `reasoning_depth`, `clarity_formatting` (penalize DSML / `<tool_call>` leaks), `usefulness`, `conciseness` (optimal length), `tone_style` (natural tone), plus `task_success` for capability prompts.

### Commands

```bash
# Full run (~14 prompts, Owlynn arm dominates runtime):
python scripts/run_frontier_comparison_eval.py --profile auto

# Dry-run (1 chat + 1 capability):
python scripts/run_frontier_comparison_eval.py --dry-run

# Collect arms only (no judge API calls):
python scripts/run_frontier_comparison_eval.py --skip-judge
```

Requires `.env` with `DEEPSEEK_API_KEY` (or Keychain) for baseline + judge arms.

### Artifacts

| Path | Content |
|------|---------|
| `data/frontier_comparison_run_data.json` | Both arms, dual-order judge, per-dimension scores |
| `assets/frontier_comparison_screenshots/` | Per-turn PNGs |
| `docs/evaluations/frontier-comparison-YYYY-MM-DD.md` | Summary, losses, wins, improvements |

Mechanical regression remains [`run_local_frontier_eval.py`](../../scripts/run_local_frontier_eval.py) — run both after significant pipeline changes.

## Conversation evaluation (`run_browser_eval.py`)

12 curated prompts (technical, code review, creative, continuity, web search). Qualitative — no strict route grades.

## Reporting

After each significant frontier run:

1. Write `docs/evaluations/local-frontier-eval-YYYY-MM-DD.md`
2. Add entry to `docs/INDEX.md`
3. Update `docs/STATUS.md` trajectory row
4. Note `runtime_profile`, score, skipped turns, and regressions vs prior baseline

## Related

- [`docs/AGENT_FLOW.md`](../architecture/AGENT_FLOW.md) — graph topology
- [`docs/CLOUD-LLM-ARCHITECTURE.md`](../architecture/CLOUD-LLM-ARCHITECTURE.md) — cloud + vision proxy
- [`docs/guides/cloud-multi-turn-context.md`](../guides/cloud-multi-turn-context.md) — KV cache
- [`docs/MEMORY.md`](../debugging/MEMORY.md) — STM/LTM/personal memory
- [`docs/PROJECT_GUIDE.md`](../development/PROJECT_GUIDE.md) — CI table + root layout
- [`docs/BUG-TRACKER.md`](../archive/BUG-TRACKER.md) — BUG-13..16
