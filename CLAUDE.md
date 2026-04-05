# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Project Is

**Plumber** is an LLM observability and RAG (Retrieval-Augmented Generation) platform. It wraps OpenAI calls with caching, retry logic, cost tracking, and a Streamlit dashboard — all backed by PostgreSQL. It is a portfolio project demonstrating production-grade LLM infrastructure patterns.

## Running the Stack

```bash
# Start everything (API on :8000, Dashboard on :8501, Postgres on :5432)
docker-compose up

# Rebuild after dependency changes
docker-compose build
```

**Environment setup:** Copy `.env.example` to `.env` and set `OPENAI_API_KEY` at minimum.

**Database schema** is initialized automatically via `migrations/001_init.sql` on first `docker-compose up`.

## Running Without Docker

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Start the FastAPI server
uvicorn src.main:app --reload

# Start the dashboard separately
streamlit run src/dashboard/app.py
```

## Testing & Linting

No test files exist yet; the evaluation suite in `src/evals/suite.py` serves as functional tests via the API. Run it through the API:

```bash
curl -X POST http://localhost:8000/evals/run
```

Standard commands when adding tests:
```bash
pytest
pytest tests/test_foo.py::test_bar   # single test
```

No linter config is present. Use `black src/` for formatting.

## Architecture Overview

### Request Flow

```
POST /ask → RAG Pipeline → Instrumented LLM Client → Postgres cache check
                                                     → OpenAI API (on cache miss)
                                                     → DB logger (fire-and-forget)
```

### Key Layers

**`src/llm/`** — The core instrumentation layer:
- `client.py` — Every LLM call goes through here. Checks cache first, then calls OpenAI, measures latency/tokens/cost, logs to DB asynchronously. The DB logger is fire-and-forget — it never blocks the response.
- `cache.py` — Postgres-backed response cache. Cache key = SHA256(`model|system_prompt|user_input`). Configurable TTL (default 1 hour).
- `retry.py` — Retries transient errors (rate limits, timeouts, 5xx) with exponential backoff + jitter. Falls back to `FALLBACK_MODEL` after max retries.

**`src/rag/`** — Retrieval-Augmented Generation:
- `pipeline.py` — Orchestrates: retrieve top-k chunks → augment prompt → call LLM. Owns the TF-IDF index lifecycle.
- `retriever.py` — TF-IDF retriever over the knowledge base CSV. Index is built once on startup.
- `ingest.py` — Cleans and normalizes the messy CSV knowledge base at load time.

**`src/db/`** — Database layer:
- `connection.py` — Asyncpg connection pool, initialized at FastAPI startup.
- `logger.py` — Writes every LLM call (status, tokens, cost, latency, truncated prompts) to `llm_calls` table.

**`src/dashboard/`** — Streamlit app that queries Postgres directly for metrics: call volume, cost by model, latency histogram, cache hit rate, eval history.

**`src/evals/suite.py`** — 13 hardcoded test cases (accuracy, safety, factual, performance). Runs with bounded concurrency (default 3), persists results to `eval_runs` table.

### Database Tables

| Table | Purpose |
|---|---|
| `llm_calls` | Every call: status, model, tokens, cost, latency, truncated prompt/response |
| `cached_responses` | Response cache with TTL, hit count |
| `eval_runs` | Evaluation run history and per-case results |
| `model_pricing` | Cost per token by model (editable at runtime) |

### Configuration (`src/config.py`)

All settings are Pydantic `BaseSettings` loaded from environment. Key ones:
- `OPENAI_MODEL_NAME` — Primary model (default: `gpt-4o-mini`)
- `FALLBACK_MODEL` — Used after retry exhaustion
- `CACHE_ENABLED` / `CACHE_TTL_SECONDS`
- `MAX_RETRIES`, `RAG_TOP_K`

### API Endpoints (`src/main.py`)

- `POST /ask` — RAG Q&A
- `GET /health` — Health check with DB ping
- `GET /logs` — Paginated LLM call history
- `GET /stats` — Aggregate metrics
- `POST /evals/run` / `GET /evals/results`
- `GET /cache/stats` / `DELETE /cache`
