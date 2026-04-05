# API Reference

Base URL: `http://localhost:8000`

Interactive docs (Swagger UI): `http://localhost:8000/docs`

---

## POST /ask

Run a question through the RAG pipeline and return an answer.

**Request body:**

```json
{
  "question": "How many vacation days do employees get?",
  "session_id": "sess-abc123",   // optional — groups calls in logs
  "top_k": 3                     // optional — KB chunks to retrieve (default: RAG_TOP_K)
}
```

**Response:**

```json
{
  "answer": "Employees receive 15 days of PTO per year...",
  "model": "gpt-5-nano",
  "from_cache": false,
  "retry_count": 0,
  "latency_ms": 842,
  "cost_usd": 0.000023,
  "call_id": "3fa85f64-...",
  "sources": [
    {
      "doc_id": "kb-042",
      "question": "What is the PTO policy?",
      "category": "HR",
      "score": 0.7431
    }
  ]
}
```

`cost_usd` is `0.0` on cache hits. `sources` lists the KB chunks retrieved (ordered by relevance score, highest first).

---

## GET /health

Returns `{"status": "ok", "db": "connected"}` when healthy, or HTTP 503 if Postgres is unreachable.

---

## GET /logs

Paginated LLM call history from the `llm_calls` table.

**Query params:**

| Param | Default | Max |
|---|---|---|
| `limit` | 50 | 500 |
| `offset` | 0 | — |

---

## GET /stats

Aggregate metrics over all recorded calls:

```json
{
  "total_calls": 1234,
  "total_cost_usd": 0.4521,
  "avg_latency_ms": 731,
  "cache_hit_rate": 0.23,
  "error_rate": 0.01,
  "calls_by_model": {"gpt-5-nano": 1200, "gpt-4o": 34},
  "calls_by_status": {"success": 1210, "cached": 20, "error": 4}
}
```

---

## POST /evals/run

Trigger the evaluation suite.

**Request body:**

```json
{
  "run_name": "my-run-001",   // optional — auto-generated if omitted
  "concurrency": 3            // parallel cases (default: 3)
}
```

Returns the full eval report including per-case results. Results are also persisted to the `eval_runs` table.

---

## GET /evals/results

List past eval runs, newest first.

**Query params:** `limit` (1–100, default 20)

---

## GET /cache/stats

```json
{
  "total_entries": 87,
  "live_entries": 62,
  "total_hits": 341
}
```

---

## DELETE /cache

Flushes all cached responses. Returns `{"deleted": 87}`.
