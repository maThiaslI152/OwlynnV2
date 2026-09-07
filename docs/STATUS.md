---
status: active
category: reference
last_updated: 2026-08-26
owner: ai-agent
audience: agent
---

# Owlynn System Status & Overview

> **Purpose:** Real-time summary of Owlynn system health, architecture status, test metrics, and active capabilities.

## System Health

| Area | Status | Notes |
|------|--------|-------|
| **Core Agent Pipeline** | 🟢 Active | LangGraph graph, unified coordinator + executor, tool-first routing |
| **Model Serving** | 🟢 Active | Unified local Gemma 4 12B Agentic Q4 (`models.main`, `models.pentest`) + DeepSeek Cloud fallback |
| **Memory System** | 🟢 Active | PostgreSQL 16 + pgvector (1024-dim `mxbai-embed-large-v1`), dual-channel skill learner, thought graph |
| **UI / Desktop** | 🟢 Active | React 19 + Electron (v0.3.1), Coggle Organic Mindmap, Autodesk Maya CAD Hypershade Pentest graph |
| **CI / Quality Gate** | 🟢 Green | 100% passing tests (1,068 Python unit/property, 22 audit/contract, 156 Vitest frontend, Ruff, Mypy) |

## Active Capabilities Summary

- **Normal Mode:** Organic Coggle Mindmap canvas, autonomous web search & synthesis, offline Chart.js visualization, multi-turn chat with context compression.
- **Study Mode:** Spaced repetition (SM-2), flashcards, quiz sessions, course workspaces, misconception analysis, study guide exports.
- **Pentest Mode:** 67 tools across 18 security categories, coordinator + executor multi-agent DAG, Lima Kali Linux VM integration, real-time live terminal streaming, Burp Suite MCP, Shodan/Censys.
- **Packaging:** Self-contained macOS `.app` bundle with embedded Python runtime, automated schema migrations via Alembic.

## Related Documentation

- [`docs/README.md`](README.md) — Documentation index and reading map
- [`docs/INDEX.md`](INDEX.md) — Machine-readable manifest
- [`docs/development/PROJECT_GUIDE.md`](development/PROJECT_GUIDE.md) — File map by task
- [`docs/architecture/overview.md`](architecture/overview.md) — Architectural overview
- [`docs/archive/STATUS-2026-08.md`](archive/STATUS-2026-08.md) — Historical status log archive
