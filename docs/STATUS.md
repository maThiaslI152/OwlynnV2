---
status: active
category: reference
last_updated: 2026-09-08
owner: ai-agent
audience: agent
---

# Owlynn System Status & Overview

> **Purpose:** Real-time summary of Owlynn system health, architecture status, test metrics, and active capabilities.

## System Health

| Area | Status | Notes |
|------|--------|-------|
| **Core Agent Pipeline** | 🟢 Active | LangGraph graph, deterministic fast-path edge, atomic turn compaction, checkpointer retention & idle vacuum |
| **Model Serving** | 🟢 Active | Unified local Gemma 4 12B Agentic Q4 (`models.main`, `models.pentest`) with MTP speculative decoding + DeepSeek Cloud fallback |
| **Memory System** | 🟢 Active | PostgreSQL 16 + pgvector (1024-dim `mxbai-embed-large-v1`), debounced single-pass extraction, contradiction supersession, thought graph |
| **UI / Desktop** | 🟢 Active | React 19 + Electron (v0.3.1), Coggle Organic Mindmap, Autodesk Maya CAD Hypershade Pentest graph |
| **CI / Quality Gate** | 🟢 Green | 100% passing tests (1,072+ Python unit/property, 22 audit/contract, 156 Vitest frontend, Ruff, Mypy), 96.4% Frontier benchmark |

## Active Capabilities Summary

- **Normal Mode:** Organic Coggle Mindmap canvas, autonomous web search & compound workspace synthesis, offline Chart.js visualization, atomic turn compaction.
- **Study Mode:** Spaced repetition (SM-2), flashcards, quiz sessions, course workspaces, misconception analysis, study guide exports.
- **Pentest Mode:** 67 tools across 18 security categories, coordinator + executor multi-agent DAG, Lima Kali Linux VM integration, real-time live terminal streaming, Burp Suite MCP, Shodan/Censys.
- **Pipeline & Memory Stability:** LangGraph checkpoint retention (`keep_last=10`, -74% bloat), background extraction debouncing (-50% overhead), dynamic contradiction supersession, and native in-process PDF intake.
- **Packaging:** Self-contained macOS `.app` bundle with embedded Python runtime, automated schema migrations via Alembic.

## Related Documentation

- [`docs/README.md`](README.md) — Documentation index and reading map
- [`docs/INDEX.md`](INDEX.md) — Machine-readable manifest
- [`docs/development/PROJECT_GUIDE.md`](development/PROJECT_GUIDE.md) — File map by task
- [`docs/architecture/overview.md`](architecture/overview.md) — Architectural overview
- [`docs/archive/STATUS-2026-08.md`](archive/STATUS-2026-08.md) — Historical status log archive
