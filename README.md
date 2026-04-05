# Plumber

LLM observability and RAG platform. Wraps OpenAI with caching, retry/fallback, cost tracking, and a real-time analytics dashboard — all backed by PostgreSQL.

```
POST /ask → TF-IDF retrieval → augmented prompt → OpenAI
                                                  ↳ Postgres cache (skip API on hit)
                                                  ↳ Retry + fallback on failure
                                                  ↳ Fire-and-forget logging (tokens, cost, latency)
```

## Stack

- **API** — FastAPI + asyncpg (async throughout)
- **LLM** — OpenAI (primary), Anthropic (fallback-capable)
- **RAG** — TF-IDF retrieval over a CSV knowledge base (scikit-learn)
- **Storage** — PostgreSQL 16 (call logs, cache, evals, model pricing)
- **Dashboard** — Streamlit + Plotly

## Quick Start

```bash
git clone <repo>
cd Plumber
cp .env.example .env        # set OPENAI_API_KEY
docker-compose up
```

| Service | URL |
|---|---|
| API | http://localhost:8000 |
| API docs (Swagger) | http://localhost:8000/docs |
| Chat UI | http://localhost:8501 (Chat page) |
| Observability dashboard | http://localhost:8501 (Observability page) |

## Usage

**Ask a question:**

```bash
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "How many vacation days do employees get?"}'
```

```json
{
  "answer": "Employees receive 15 days of PTO per year...",
  "model": "gpt-4o-mini",
  "from_cache": false,
  "latency_ms": 842,
  "cost_usd": 0.000023,
  "sources": [{"doc_id": "kb-042", "category": "HR", "score": 0.7431}]
}
```

**Run the eval suite:**

```bash
curl -X POST http://localhost:8000/evals/run
```

**Chat UI:** Open http://localhost:8501 and select **Chat** in the sidebar. Type a question, see the answer with sources, cost, and latency metadata inline.

**Observability dashboard:** Select **Observability** in the sidebar — call volume, cost by model, latency histogram, cache hit rate, eval history.

## Features

**Caching** — Postgres-backed response cache keyed on `sha256(model + system_prompt + input)`. Cache hits skip the API entirely and return `cost_usd: 0`. Default TTL: 1 hour.

**Retry + Fallback** — Exponential backoff on rate limits, timeouts, and 5xx errors. Falls back to `FALLBACK_MODEL` after `MAX_RETRIES` attempts. Non-retryable errors (auth, bad request) fail immediately.

**Observability** — Every call logged to Postgres: model, tokens, cost, latency, status, session ID. Logs and caching are fire-and-forget — they never block the response path.

**Evals** — 9 built-in test cases across accuracy, factual, safety, and performance categories. Tests response *properties* (must contain / must not contain / latency gate), not exact strings.

## Configuration

Key environment variables (see `.env.example` for all):

| Variable | Default      | Description |
|---|--------------|---|
| `OPENAI_API_KEY` | —            | Required |
| `OPENAI_MODEL_NAME` | `gpt-5-nano` | Primary model |
| `FALLBACK_MODEL` | `gpt-5-nano` | Used after retry exhaustion |
| `CACHE_ENABLED` | `true`       | Disable with `false` |
| `CACHE_TTL_SECONDS` | `3600`       | Cache entry lifetime |
| `MAX_RETRIES` | `3`          | Retry attempts before fallback |
| `RAG_TOP_K` | `3`          | KB chunks retrieved per question |

## Running Without Docker

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

uvicorn src.main:app --reload          # API on :8000
streamlit run src/dashboard/app.py     # Dashboard on :8501
```

Requires a running Postgres instance. Set `DATABASE_URL` in `.env`.

## Documentation

- [Architecture](docs/architecture.md)
- [API Reference](docs/api.md)
- [Configuration](docs/configuration.md)
- [Evaluation Suite](docs/evals.md)
- [Database Schema](docs/database.md)

## Project Structure

```
src/
  main.py           # FastAPI entry point
  config.py         # Settings (Pydantic, env-based)
  llm/
    client.py       # Instrumented LLM client
    cache.py        # Postgres response cache
    retry.py        # Retry + fallback logic
  rag/
    pipeline.py     # Retrieve → augment → generate
    retriever.py    # TF-IDF retriever
    ingest.py       # KB CSV cleaning
  evals/
    suite.py        # Test cases + runner
  db/
    connection.py   # asyncpg pool
    logger.py       # Call logging
  dashboard/
    app.py          # Streamlit dashboard
data/
  messy_knowledge_base.csv
migrations/
  001_init.sql      # Schema + pricing seed data
```
