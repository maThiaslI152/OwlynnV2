---
status: active
category: reference
audience: agent
last_updated: 2026-09-08
owner: ai-agent
---

# docs/ — Project Documentation Map

> **Purpose:** Documentation index and reading order. Agents start at [`AGENTS.md`](../AGENTS.md); humans start at [`README.md`](../README.md).

## For AI agents

```
AGENTS.md → docs/development/PROJECT_GUIDE.md → docs/architecture/overview.md → task doc
```

| Step | Document | Why |
|------|----------|-----|
| 0 | [`guides/dev-startup.md`](guides/dev-startup.md) | Run the app (`setup.sh`, `start.sh`) |
| 1 | [`development/PROJECT_GUIDE.md`](development/PROJECT_GUIDE.md) | File map by task |
| 2 | [`architecture/overview.md`](architecture/overview.md) | System shape, modules, data flow |
| 3 | Task doc | `development/EXTENDING_AGENT.md`, `development/CHAT_PROTOCOL.md`, `features/TOOLS.md`, `features/MEMORY.md`, `architecture/HITL.md`, or `debugging/README.md` |

Filter all docs via [`INDEX.md`](INDEX.md) (`audience: agent`).

## For humans

```
README.md → CONTRIBUTING.md → guides/dev-startup.md
```

Current system status: [`STATUS.md`](STATUS.md). Historical archives in [`archive/`](archive/).

## Structure

```
docs/
├── README.md                 # This navigation map
├── INDEX.md                  # Machine-readable manifest (v39, audience tags)
├── STATUS.md                 # Current system health & capability status
├── development/              # Canonical agent file maps, extending agent, chat protocol, API reference
├── architecture/             # System design, agent flow, HITL, postgres memory lifecycle, cloud architecture
├── features/                 # Tools, memory, modes, pentest, study, semantic cache, web search
├── guides/                   # How-to guides (dev-startup, quickstart, app-release, lm_setup, mcp-pentest)
├── standards/                # coding-style, documentation, evaluation, performance SLOs
├── debugging/                # Symptom → subsystem diagnostic guides
├── archive/                  # Historical audits, superseded specs & legacy notes (audience: archive)
├── evaluations/              # Benchmark & evaluation run reports (audience: archive)
└── changes/                  # Per-feature changelogs (audience: archive)
```

## Key resources outside docs/

| Path | Purpose |
|------|---------|
| [`AGENTS.md`](../AGENTS.md) | Agent entry point |
| [`src/config/defaults.yaml`](../src/config/defaults.yaml) | Configuration source of truth |
| [`.cursor/rules/agent-onboarding.mdc`](../.cursor/rules/agent-onboarding.mdc) | Always-on agent navigation rule |
| [`scripts/ci.sh`](../scripts/ci.sh) | Local CI |

## Related

- [`INDEX.md`](INDEX.md) — full manifest
- [`standards/documentation.md`](standards/documentation.md) — doc authoring rules

## Last updated

2026-09-08 — Complete documentation alignment, manifest v39 synchronization, StirlingPDF obsolescence cleanup, and pipeline stability docs.
