---
status: active
category: debugging
last_updated: 2026-09-08
owner: human
---

# Debugging: Memory System

> **Purpose:** Debugging guide for memory system issues.


**Quick Reference:** Unified PostgreSQL 16 + pgvector architecture: STM (`memories` table), LTM (`memory_vectors` table, 1024-dim `mxbai-embed-large-v1` embedding on port 1235), Thought Graph (`thought_nodes`, `thought_edges`), Semantic Cache (`semantic_cache`), and LangGraph checkpointer (`AsyncPostgresSaver`). Key files: `src/memory/long_term.py`, `src/memory/extraction/worker.py`, `src/memory/thought_graph.py`, `src/memory/personal_assistant.py`, `src/agent/nodes/memory.py` (inject/write nodes).

## Common Failure Modes

| Symptom | Likely Cause | Diagnostic | Fix |
|---------|-------------|-----------|-----|
| Memory panel "Loading..." indefinitely | REST fetch hangs or errors | Browser Network tab → check `GET /api/topics` and `GET /api/memory/` | Fix backend endpoints or verify DB connection |
| `GET /api/memory/` returns 500 | PostgreSQL not running or DATABASE_URL unset | `podman ps \| grep owlynn_postgres` | `podman-compose -f docker-compose.mvp.yml up -d` |
| Embedding dimension mismatch (e.g. expected 1024, got 768 or 384) | Wrong embedding model loaded on :1235 | Check model on :1235 | Ensure `mxbai-embed-large-v1` (1024-dim) is running on port 1235 |
| Checkpoint fallback warning in logs | Postgres checkpointer connection failed | Check `AsyncPostgresSaver` logs at startup | Verify Postgres port 5432 and credentials in `.env` |
| Contradictory facts retrieved in prompt | Superseded memory not marked inactive | Check `memory_vectors` table for `is_active` | Supersession runs automatically on dialect-aware search |
| Profile/persona not loading | JSON file missing or parse error | Check `src/memory/user_profile.py` file paths | Create default profile if missing |
| Short-term memory JSON corruption | Concurrent writes or process crash during write | Check JSON validity: `python3 -m json.tool <file>` | Repair JSON or delete and recreate |
| Memory context cache stale | TTL expired or manual invalidation not triggered | Check `memory_write_node` for invalidation flag | Cache invalidates per turn automatically |

## Diagnostic Commands

### Database & Container Health

```bash
# Check all containers
podman ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

# PostgreSQL + pgvector health
podman exec -it owlynn_postgres psql -U owlynn -d owlynn -c "SELECT extname, extversion FROM pg_extension WHERE extname='vector';"

# Count active memory vectors
podman exec -it owlynn_postgres psql -U owlynn -d owlynn -c "SELECT count(*), is_active FROM memory_vectors GROUP BY is_active;"
```

### Container Logs

```bash
# Qdrant logs
docker logs qdrant --tail 20

# Redis logs
docker logs redis --tail 20

# SearXNG logs (optional)
# podman logs owlynn_searxng --tail 20
```

### Mem0 / Embeddings

```bash
# Check if embedding model is loaded in LM Studio
curl -s http://127.0.0.1:1234/v1/models | python3 -c "
import sys,json
data = json.load(sys.stdin).get('data',[])
emb_models = [m for m in data if 'embed' in m.get('id','').lower() or 'nomic' in m.get('id','').lower()]
print(f'Embedding models: {len(emb_models)}')
for m in emb_models:
    print(f'  - {m[\"id\"]}')
"

# Test embedding generation
curl -s http://127.0.0.1:1234/v1/embeddings \
  -H "Content-Type: application/json" \
  -d '{"model":"text-embedding-nomic-embed-text-v1.5-embedding","input":"test"}' | \
  python3 -c "
import sys,json
data = json.load(sys.stdin)
emb = data.get('data',[{}])[0].get('embedding',[])
print(f'Embedding dims: {len(emb)}')
" 2>/dev/null || echo "Embedding API not responding"
```

### REST Endpoints

```bash
# Check topics
curl -s http://127.0.0.1:8000/api/topics | python3 -c "
import sys,json
data = json.load(sys.stdin)
print(f'Topics: {len(data) if isinstance(data,list) else \"ERROR\"}')"

# Check interests
curl -s http://127.0.0.1:8000/api/interests | head -c 100

# Check memory context
curl -s "http://127.0.0.1:8000/api/memory-context?thread_id=test" | head -c 100

# Check Mem0 search
curl -s "http://127.0.0.1:8000/api/mem0/search?query=test&limit=5" | head -c 100

# Check profile
curl -s http://127.0.0.1:8000/api/profile | head -c 100
```

## Log Interpretation

### Memory Inject Node

```
INFO:src.agent.nodes.memory:Building memory context for thread <id>
INFO:src.agent.nodes.memory:Mem0 search returned 5 results for user query
INFO:src.agent.nodes.memory:Profile loaded: name=User, topics=3, interests=2
INFO:src.agent.nodes.memory:Memory context built (cached, TTL: 300s)
```

### Memory Write Node

```
INFO:src.agent.nodes.memory:Extracting topics from conversation...
INFO:src.agent.nodes.memory:Topics extracted: ['python', 'debugging']
INFO:src.agent.nodes.memory:Saving to Mem0/Qdrant...
INFO:src.agent.nodes.memory:Memory write complete, invalidating cache for thread <id>
```

### Mem0/Qdrant Connection

```
# Successful connection
INFO:mem0.memory.main:Connected to Qdrant at http://localhost:6333

# Connection failure
ERROR:mem0.memory.main:Failed to connect to Qdrant: Connection refused
→ Fix: docker-compose up -d qdrant

# Embedding failure
ERROR:src.memory.long_term:Embedding generation failed: HTTP 404
→ Fix: Load text-embedding-nomic-embed-text-v1.5-embedding in LM Studio
```

### JSON File Corruption

```
# Read error
ERROR:src.memory.memory_manager:Failed to read topics file: JSONDecodeError at line 42
→ Fix: Validate JSON, repair or recreate

# Write error
ERROR:src.memory.memory_manager:Failed to write topics file: Permission denied
→ Fix: Check file permissions
```

### Redis Checkpoint

```
# Successful connection
INFO:langgraph.checkpoint.redis:Connected to Redis at redis://localhost:6379

# Fallback to memory
WARNING:langgraph.checkpoint.redis:Cannot connect to Redis, falling back to MemorySaver
INFO:langgraph.checkpoint.memory:Using in-memory checkpointer (data lost on restart)
```

## Bug-Specific Debugging

### BUG-3: Memory Panel "Loading..." Indefinitely

**Location:** `frontend-v2/src/components/MemoryPanel.tsx`

**Debug steps:**

1. Check browser Network tab for requests to:
   - `GET /api/topics` — should return JSON array
   - `GET /api/interests` — should return JSON
   - `GET /api/mem0/search` — may be called on demand

2. If any request returns non-200:
   - Check the backend stdout for the endpoint handler's traceback.
   - Common causes: Qdrant down, JSON file missing, Mem0 config error.

3. If requests hang (pending indefinitely):
   - The fetch call in MemoryPanel may have no timeout.
   - Qdrant or Mem0 may be slow to respond.
   - Add a timeout to the fetch (e.g., 10s) and show error state on timeout.

4. If requests return 200 but panel still shows "Loading...":
   - Check the component's state update logic. The response may not be triggering the render update.
   - Check if the response format matches what the component expects.

## Step-by-Step Procedures

### Procedure 1: Database Container Not Running

1. Check container status:
   ```bash
   podman ps -a --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
   ```

2. Start PostgreSQL container:
   ```bash
   podman compose -f docker-compose.mvp.yml up -d
   # or docker compose -f docker-compose.mvp.yml up -d
   ```

3. Verify PostgreSQL and pgvector:
   ```bash
   podman exec -it owlynn_postgres psql -U owlynn -d owlynn -c "SELECT extname, extversion FROM pg_extension WHERE extname='vector';"
   # Expected: vector | 0.8.0 (or newer)
   ```

4. If containers fail to start:
   - Check logs: `podman logs owlynn_postgres`
   - Port conflicts: check `lsof -i :5432`
   - Check host memory: ensure Podman VM has at least 4 GB RAM allocated

### Procedure 2: Embedding Server Failures

1. Verify embedding model is running on port 1235:
   ```bash
   curl -s http://127.0.0.1:1235/v1/models | python3 -c "
   import sys,json
   models = [m['id'] for m in json.load(sys.stdin).get('data',[])]
   print('Embedding models:', models if models else 'NONE FOUND')
   "
   ```

2. If not running, start embedding `llama-server`:
   ```bash
   ./llama.cpp/build/bin/llama-server \
     -m "/Users/winter/Documents/LM Studio/mixedbread-ai/mxbai-embed-large-v1/mxbai-embed-large-v1-f16.gguf" \
     --embedding --host 127.0.0.1 --port 1235 -ngl 0 -c 512 \
     --alias text-embedding-mxbai-embed-large-v1
   ```

3. Test embedding generation:
   ```bash
   curl -s -w "\nHTTP %{http_code}" http://127.0.0.1:1235/v1/embeddings \
     -H "Content-Type: application/json" \
     -d '{"model":"text-embedding-mxbai-embed-large-v1","input":"test"}' | tail -3
   ```
   Expected: HTTP 200 with embedding array of 1024 dimensions.

4. If dimension mismatch (e.g. 768 or 384 vs 1024):
   - Wrong model loaded. `mxbai-embed-large-v1` produces 1024-dim embeddings.
   - Check `memory_vectors` table vector dimension in Postgres schema — must match embedding dimension (1024).

### Procedure 3: Short-Term Memory JSON Corruption

1. Locate memory files (typically in user data directory):
   ```bash
   find . -name "topics.json" -o -name "interests.json" -o -name "conversations.json" 2>/dev/null
   ```

2. Validate JSON:
   ```bash
   python3 -m json.tool <path-to-file> > /dev/null && echo "VALID" || echo "CORRUPT"
   ```

3. If corrupt:
   - Backup the file: `cp <file> <file>.bak`
   - Try to repair: manually fix JSON syntax issues
   - Or reset: `echo '[]' > <file>` (for arrays) or `echo '{}' > <file>` (for objects)

4. Restart backend after repair.

## Known Fixes

- **PostgreSQL pgvector Migration**: Unified LTM, semantic cache, and checkpointer on local PostgreSQL 16 + pgvector; removed external Redis and Qdrant containers.
- **Checkpointer Retention & Idle Vacuum**: Thread checkpoint pruning retains newest 10 checkpoints (`keep_last=10`, -74% bloat reduction) with 30m idle vacuuming.
- **Debounced Single-Pass Extraction**: Extraction jobs consolidated into 1 pass with an 8s idle debounce, reducing background LLM overhead by 50%.
- **Memory Contradiction Supersession**: Contradictory declarative facts are automatically detected and marked inactive (`is_active = FALSE`) during extraction and retrieval.
- **Memory context caching**: 5-minute TTL per thread, invalidated on `memory_write`. See [AGENT_FLOW.md](../architecture/AGENT_FLOW.md).
- See also: [architecture/overview.md](../architecture/overview.md) and [MEMORY.md](MEMORY.md) for memory architecture.

## Related

- [`docs/debugging/README.md`](README.md) — debugging index
- [`docs/architecture/POSTGRES_MEMORY_LIFECYCLE.md`](../architecture/POSTGRES_MEMORY_LIFECYCLE.md) — Postgres lifecycle

## Last updated

2026-09-08 — Updated for PostgreSQL 16 + pgvector and port 1235 llama-server embeddings
