---
status: archive
category: reference
audience: agent
last_updated: 2026-08-26
---

# Archived one-off scripts

Historical debugging, migration, and patch scripts from previous iterations. **Not used in CI or startup.**

| File | Purpose |
|------|---------|
| `audit_logs.py` | AST scan for silent `except Exception` handlers |
| `edit_complex.py` | One-off helper for complex coordinator node edits |
| `fix_silent_errors.py` | One-time regex fixer for silent exception handling |
| `fix_tests.py` | One-time test repair helper |
| `inject_routers.py` | One-time router injection script |
| `migrate_to_postgres.py` | One-time migration script from SQLite/Redis to PostgreSQL |
| `patch_complex.py` | Ad-hoc `complex.py` patch |
| `patch_silent.py` | Silent-exception patch experiment |
| `patch_store.py` | Store patch experiment |
| `prepare_uid10667_fixtures.py` | Fixture generator for specific eval dataset |
| `refactor_server.py` | One-off server decomposition helper |
| `split_complex.py` | Split helper for modularizing complex LLM node |
| `update_complex.py` | One-off helper updating complex executor |

Run from repo root only if specifically needed: `python scripts/archive/<file>.py`
