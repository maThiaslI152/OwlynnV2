---
last_verified: 2026-08-22
auto_generated: false
purpose: "Cloud LLM connection architecture: key resolution, security, circuit breaker, cost/cache tracking, DeepSeek V4 payload path, and deferred output cache."
---
# Cloud LLM Connection Architecture

### Overview

Owlynn is structured around 4 primary model categories (`main`, `vision`, `embedding`, `pentest`) with cloud escalation to **DeepSeek V4** (`deepseek-v4-flash` default, `deepseek-v4-pro` optional) via the OpenAI-compatible API at `https://api.deepseek.com/v1`.

Routes: **`simple | complex-cloud`** (or `complex-default` in offline/pentest mode).

**DeepSeek API behavior (thinking mode, KV prefix cache, tool loops, payload structure):** see [`docs/architecture/DEEPSEEK_V4_INTEGRATION.md`](DEEPSEEK_V4_INTEGRATION.md).

### Key Resolution Chain

```
DEEPSEEK_API_KEY env var → ~/.owlynn/secrets.env → deepseek_api_key in user_profile.json (deprecated)
```

Load order for dev/CLI: `.env` then `.env.local` (see [`start.sh`](../../start.sh), [`.env.local.example`](../../.env.local.example)).

See [`src/config/secret_store.py`](../../src/config/secret_store.py) for secret store implementation.

### Cloud Payload Path (complex-cloud)

```
complex_llm_node (complex.py coordinator)
  ├─ build_complex_system_prompt() (complex_prompt.py)
  ├─ prepare_cloud_payload() (cloud_payload.py — anonymize, brief gate, vision proxy)
  ├─ execute_complex_loop() (complex_executor.py)
  │    └─ invoke_cloud_chat() (cloud_invoke.py — strict tools, reasoning replay)
  │         └─ SessionCostTracker (prompt_cache_hit_tokens, cost estimate)
  └─ handle_complex_tool_action() (complex_tool_action.py)
```

| Module | Purpose |
|--------|---------|
| [`src/agent/core/complex.py`](../../src/agent/core/complex.py) | Coordinator node routing between executor, prompt builder, and tool action handler |
| [`src/agent/core/complex_prompt.py`](../../src/agent/core/complex_prompt.py) | Dynamic system prompt construction with cache-stable layers |
| [`src/agent/core/complex_executor.py`](../../src/agent/core/complex_executor.py) | Multi-turn reasoning & tool execution loop with error classification |
| [`src/agent/core/complex_tool_action.py`](../../src/agent/core/complex_tool_action.py) | Tool invocation dispatcher, HITL interceptor, and error boundary |
| [`src/agent/cloud/error_classifier.py`](../../src/agent/cloud/error_classifier.py) | Fine-grained cloud error categorization and backoff policy |
| [`../../src/agent/cloud/cloud_payload.py`](../../src/agent/cloud/cloud_payload.py) | Stable/volatile prompt layers, brief cache (300s TTL), thinking config, cache metrics extraction |
| [`../../src/agent/cloud/cloud_invoke.py`](../../src/agent/cloud/cloud_invoke.py) | Raw OpenAI client, `/v1` + `/beta` fallback, `reasoning_content` on tool loops |
| [`src/agent/core/complex_utils/vision_proxy.py`](../../src/agent/core/complex_utils/vision_proxy.py) | Lazy OCR / VLM (`models.vision`: `baidu.unlimited-ocr`) → text/UI transcription; hash cache + idle unload |
| [`../../src/agent/cloud/cloud_cost_tracker.py`](../../src/agent/cloud/cloud_cost_tracker.py) | Per-session tokens, cache hit ratio, USD estimate |

### Cache Layers (current)

| Layer | What | Where | Skips API? |
|-------|------|-------|------------|
| DeepSeek KV prefix cache | Identical input prefix tokens | DeepSeek server | No — discounts input billing only |
| Cloud brief cache | Built brief string | Process-local dict | No |
| Vision transcription cache | OCR / VLM output by image hash | Process-local dict | No |
| Memory context cache | Formatted memory/knowledge | `MemoryContextCache` | No |
| **Output response cache** | Full assistant reply | — | **Not implemented (deferred)** |

Prefix cache proof: [`tests/test_deepseek_cache_network.py`](../../tests/test_deepseek_cache_network.py) (`@pytest.mark.network`, requires `DEEPSEEK_API_KEY`).

### Security & Reliability

| Concern | Implementation |
|---------|----------------|
| API key storage | local environment file `~/.owlynn/secrets.env` (chmod 600) |
| Request timeout | 180s `request_timeout` on cloud calls |
| Retry | Exponential backoff (1s/2s/4s) for 429 + 5xx |
| Circuit breaker | `CloudCircuitBreaker` — disables cloud 60s after 3 consecutive failures |
| PII | Best-effort regex anonymize → cloud → deanonymize; opaque hashed `user` fingerprint (not raw thread_id) |
| Cost tracking | `SessionCostTracker` with cache-aware pricing (`cache_hit_per_1m_usd`) |
| Model IDs | `deepseek-v4-flash` / `deepseek-v4-pro` (legacy `deepseek-chat` deprecated) |

Supporting modules: [`secret_store.py`](../../src/config/secret_store.py), [`cloud_circuit_breaker.py`](../../src/agent/cloud/cloud_circuit_breaker.py).

### API Endpoints

| Endpoint | Purpose |
|----------|---------|
| `GET /api/cloud-status` | `{available, key_valid, model, error}` |
| `POST /api/cloud-verify-key` | Test key without persisting |
| `GET /api/usage` | Session cost + tokens; `session` merges `SessionCostTracker.summary()` with WS-accumulated `_session_usage` |

### Frontend

- Cloud status dot in topbar (from `/api/cloud-status`)
- [`CloudSettingsPanel.tsx`](../../frontend-v2/src/components/shared/CloudSettingsPanel.tsx) — tier (flash/pro), thinking mode, reasoning effort
- [`CloudUsageChip.tsx`](../../frontend-v2/src/components/shared/CloudUsageChip.tsx) — clickable session cost in inspector header; popover shows in/out tokens, daily budget, and **last-request context breakdown** (system / conversation / tools / output / reasoning vs `max_context`)
- [`CloudUsagePanel.tsx`](../../frontend-v2/src/components/shared/CloudUsagePanel.tsx) — inspector panel summary (same session data)
- `model_info.token_usage` may include cache fields and `context_breakdown` on cloud `complex_llm` turns
- **Session cost persists across chat switches** — `cloudUsage` is not cleared by `clearSession()`; refetched from `/api/usage` on thread change

See [`docs/changes/cloud-usage-context-chip/CHANGELOG.md`](../changes/backbone-modernization/CHANGELOG.md).

Multi-turn history, cloud brief vs full thread, and KV cache behavior: [`docs/guides/cloud-multi-turn-context.md`](../guides/cloud-multi-turn-context.md).

### Retry & Fallback

Cloud LLM calls use `_invoke_cloud_path()` → [`invoke_cloud_chat()`](../../src/agent/cloud/cloud_invoke.py) in [`complex.py`](../../src/agent/core/complex.py):

- Circuit breaker checked before invoke; `record_success` / `record_failure` on raw API path
- Retries on 429, 500, 502, 503, 504 with jittered exponential backoff (inside `invoke_cloud_chat`)
- No retry on 401/403 — immediate fallback to local with auth warning
- Circuit breaker opens after 3 consecutive failures for 60s; reset when cloud settings or API key change ([`settings.py`](../../src/api/routes/settings.py))
- Router `_check_cloud_available()` treats open breaker as cloud unavailable → avoids routing to `complex-cloud`
- No local fallback — cloud failure produces graceful error message
- `thread_id` passed as OpenAI `user` param for per-conversation KV cache isolation

### Related

- [`DEEPSEEK_V4_INTEGRATION.md`](DEEPSEEK_V4_INTEGRATION.md) — full API + optimization reference
- [`CHAT_PROTOCOL.md`](../development/CHAT_PROTOCOL.md) — WebSocket `model_info` / `router_info` events
- [`guides/dev-startup.md`](../guides/dev-startup.md) — `.env.local` workflow

### Last updated

2026-06-10 — cloud usage chip popover + context breakdown; chat-switch cost persistence
