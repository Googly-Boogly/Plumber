# Architecture

## Overview

Plumber is a three-process system orchestrated by Docker Compose:

| Service | Port | Description |
|---|---|---|
| `app` | 8000 | FastAPI REST API |
| `dashboard` | 8501 | Streamlit analytics dashboard |
| `postgres` | 5432 | Shared PostgreSQL database |

Both the API and dashboard connect to the same Postgres instance. The API owns all writes; the dashboard is read-only.

---

## Request Lifecycle

```
POST /ask
  │
  ├─ RAGPipeline.ask()
  │     │
  │     ├─ TFIDFRetriever.query()     ← TF-IDF cosine similarity over KB
  │     │     └─ returns top-k RetrievedChunks
  │     │
  │     ├─ _build_context()           ← formats chunks into prompt excerpts
  │     │
  │     └─ InstrumentedLLMClient.chat()
  │           │
  │           ├─ get_cached()         ← Postgres cache lookup (SHA256 key)
  │           │    hit → log (async) → return LLMResponse(from_cache=True, cost=0)
  │           │
  │           ├─ call_with_fallback() ← primary model with retry + fallback
  │           │    └─ call_with_retry() ← exponential backoff, max_retries attempts
  │           │         └─ openai.chat.completions.create()
  │           │
  │           ├─ asyncio.ensure_future(log_call())    ← fire-and-forget DB write
  │           └─ asyncio.ensure_future(store_cached()) ← fire-and-forget cache write
  │
  └─ AskResponse (answer, sources, cost, latency, call_id, ...)
```

The two `ensure_future` calls mean **logging and caching never block the response path**. If either fails (e.g., DB hiccup), the API call still succeeds.

---

## Component Details

### `src/llm/client.py` — InstrumentedLLMClient

The single entry point for all LLM calls. Enforces the invariant: every call is cached, retried, measured, and logged. Uses an in-code `_PRICING` dict for fast cost estimation; the `model_pricing` DB table is the authoritative record for the dashboard.

Cache hit flow skips the OpenAI API entirely and returns `cost_usd=0.0`.

### `src/llm/retry.py` — call_with_fallback

Two-layer resilience:

1. **`call_with_retry`** — retries on `RateLimitError`, `APITimeoutError`, and `APIStatusError` with status codes 429/500/502/503/504. Delay = `base_delay × 2^attempt + jitter(0–0.5s)`.
2. **`call_with_fallback`** — after primary exhausts retries, tries `FALLBACK_MODEL` once more. If fallback also fails, re-raises.

Non-retryable errors (e.g., 400 Bad Request, auth errors) fail immediately without retrying.

### `src/llm/cache.py` — Postgres response cache

Cache key = `sha256(model + "|" + system_prompt + "|" + user_input)`. The `UPDATE ... RETURNING` pattern atomically increments `hit_count` and checks TTL expiry in one query. Cache writes use `ON CONFLICT DO UPDATE` (upsert), so re-asking an expired question refreshes the entry in place.

### `src/rag/pipeline.py` — RAGPipeline

Built once at startup (singleton `TFIDFRetriever` from `get_retriever()`). The system prompt instructs the model to answer **only** from provided excerpts and explicitly admit when information is absent — this drives the `fact-001` eval case.

### `src/rag/retriever.py` — TFIDFRetriever

- Unigram + bigram features (`ngram_range=(1,2)`)
- English stop words removed
- Max 10,000 features
- Chunks with cosine similarity = 0 are filtered out (no zero-score results)

The file docstring notes the upgrade path to embeddings: swap `_vectorizer`/`_matrix` for an embedding index and update `query()` to call the embedding API.

### `src/rag/ingest.py` — CSV ingestion

Loads `data/messy_knowledge_base.csv` (49 rows) and normalizes it: strips whitespace, normalizes unicode, assigns `doc_id`s. Called once at startup.

### `src/db/logger.py` — LLMCallRecord

Logs every call outcome (`success`, `error`, `timeout`, `cached`). Prompts and responses are truncated to 10,000 characters before storage. The `session_id` and `endpoint` fields enable per-session and per-endpoint analytics in the dashboard.

---

## Dashboard

Streamlit serves two pages on `:8501`:

### Observability (`src/dashboard/app.py`)

Read-only analytics. Connects to Postgres directly (same `DATABASE_URL`) — does not call the FastAPI API. Metrics shown:

- Summary cards: total calls, total cost, p95 latency, cache hit rate, error rate
- Time series: calls and cost over time
- Cost breakdown by model (bar chart)
- Latency histogram
- Last 100 calls table
- Eval run history with per-case drill-down

### Chat (`src/dashboard/pages/1_Chat.py`)

Interactive chat UI. Calls `POST /ask` on the FastAPI API via `httpx` — does not touch Postgres directly. Features:

- Native `st.chat_message` / `st.chat_input` UI
- Per-message metadata: model, latency, cost (shown as `$0 (cached)` on cache hits), cache status
- Collapsible **Sources** expander showing retrieved KB chunks and relevance scores
- `top_k` slider in the sidebar to control retrieval depth
- Session ID displayed in the sidebar (links chat calls to the observability dashboard)
- Clear conversation button (also resets session ID)

The API URL is configured via `API_URL` env var (default `http://localhost:8000`; set to `http://app:8000` in Docker Compose so the dashboard container reaches the API by service name).

---

## Startup Sequence

1. `docker-compose up` starts Postgres first (health check gates the other services)
2. `migrations/001_init.sql` is mounted and run by the Postgres entrypoint on first start
3. FastAPI `lifespan` handler: warms the asyncpg pool, then builds the TF-IDF index
4. Uvicorn begins serving on `:8000`
5. Streamlit starts on `:8501`
