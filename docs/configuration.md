# Configuration

All settings are loaded from environment variables (or `.env`) by `src/config.py` using Pydantic Settings. Copy `.env.example` to `.env` to get started.

## Settings Reference

### LLM

| Variable | Default      | Description |
|---|--------------|---|
| `OPENAI_API_KEY` | *(required)* | OpenAI API key |
| `ANTHROPIC_API_KEY` | `None`       | Optional — not currently used in code paths |
| `OPENAI_MODEL_NAME` | `gpt-5-nano` | Primary model for all LLM calls |
| `FALLBACK_MODEL` | `gpt-5-nano` | Model used after primary exhausts retries |

### Database

| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | `postgresql://plumber:plumber@localhost:5432/plumber` | asyncpg connection string |

In Docker Compose the hostname is `postgres` (the service name), not `localhost`.

### App

| Variable | Default | Description |
|---|---|---|
| `APP_HOST` | `0.0.0.0` | Uvicorn bind host |
| `APP_PORT` | `8000` | Uvicorn bind port |
| `API_URL` | `http://localhost:8000` | URL the Streamlit chat page uses to reach the API. Set to `http://app:8000` inside Docker Compose (injected automatically). |

### Cache

| Variable | Default | Description |
|---|---|---|
| `CACHE_ENABLED` | `true` | Set to `false` to disable the response cache entirely |
| `CACHE_TTL_SECONDS` | `3600` | Cache entry lifetime (1 hour). After expiry, the next matching call re-populates. |

### Retry

| Variable | Default | Description |
|---|---|---|
| `MAX_RETRIES` | `3` | Attempts on the primary model before falling back |
| `RETRY_BASE_DELAY` | `1.0` | Initial backoff in seconds; doubles each attempt |
| `REQUEST_TIMEOUT` | `30.0` | OpenAI client timeout in seconds |

### RAG

| Variable | Default | Description |
|---|---|---|
| `RAG_TOP_K` | `3` | KB chunks retrieved per question. Can be overridden per-request via the `top_k` field in `POST /ask`. |

---

## Model Pricing

The `model_pricing` table in Postgres is the authoritative cost record for the dashboard. It is seeded by `migrations/001_init.sql` and can be updated at runtime with a direct SQL `UPDATE`. The in-code `_PRICING` dict in `src/llm/client.py` is used for the real-time `cost_usd` field in API responses — keep both in sync when adding new models.

Current seeded prices (USD per 1M tokens):

| Model | Input | Output |
|---|---|---|
| `gpt-4o` | $2.50 | $10.00 |
| `gpt-4o-mini` | $0.15 | $0.60 |
| `gpt-4-turbo` | $10.00 | $30.00 |
| `gpt-3.5-turbo` | $0.50 | $1.50 |
| `gpt-5-nano` | $0.10 | $0.40 |
| `claude-3-haiku-20240307` | $0.25 | $1.25 |
| `claude-3-5-sonnet-20241022` | $3.00 | $15.00 |
| `claude-opus-4-6` | $15.00 | $75.00 |
