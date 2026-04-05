# Plumber Documentation

Plumber is an LLM observability and RAG platform. It wraps OpenAI with caching, retry/fallback, cost tracking, and a real-time Streamlit dashboard — all backed by PostgreSQL.

## Contents

- [**Architecture**](architecture.md) — System design, request lifecycle, component deep-dives
- [**API Reference**](api.md) — All endpoints with request/response shapes
- [**Configuration**](configuration.md) — Environment variables and model pricing
- [**Evaluation Suite**](evals.md) — How evals work, current test cases, adding new ones
- [**Database Schema**](database.md) — Table definitions, indexes, SQL recipes

## Quick Start

```bash
cp .env.example .env          # add OPENAI_API_KEY
docker-compose up             # API :8000 · Dashboard :8501 · Postgres :5432

curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "How many vacation days do employees get?"}'
```
