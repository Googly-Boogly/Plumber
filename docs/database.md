# Database Schema

Schema is defined in `migrations/001_init.sql` and applied automatically on first `docker-compose up` via the Postgres Docker entrypoint.

Connection: `postgresql://plumber:plumber@postgres:5432/plumber` (inside Docker), `postgresql://plumber:plumber@localhost:5432/plumber` (outside).

---

## `llm_calls`

Every LLM invocation is recorded here, including cache hits, retries, errors, and timeouts.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | Auto-generated PK |
| `call_id` | TEXT | UUID assigned by `InstrumentedLLMClient` |
| `timestamp` | TIMESTAMPTZ | Call time |
| `model` | TEXT | Actual model used (may differ from requested if fallback triggered) |
| `provider` | TEXT | `openai`, `anthropic`, or `cache` |
| `system_prompt` | TEXT | Truncated to 10,000 chars |
| `user_input` | TEXT | Truncated to 10,000 chars |
| `assistant_output` | TEXT | Truncated to 10,000 chars |
| `input_tokens` | INTEGER | Prompt tokens |
| `output_tokens` | INTEGER | Completion tokens |
| `total_tokens` | INTEGER | Sum |
| `estimated_cost_usd` | NUMERIC(12,8) | Based on in-code pricing table |
| `latency_ms` | INTEGER | Wall-clock ms from call start to response |
| `status` | TEXT | `success` \| `error` \| `timeout` \| `cached` |
| `error_message` | TEXT | First 500 chars of exception message |
| `retry_count` | INTEGER | 0 for first-attempt success |
| `session_id` | TEXT | Optional grouping key (from request) |
| `endpoint` | TEXT | e.g., `/ask`, `eval-acc-001` |
| `request_metadata` | JSONB | Reserved for future use |

Indexes: `timestamp DESC`, `model`, `status`, `session_id`.

---

## `cached_responses`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `cache_key` | TEXT UNIQUE | SHA256 of `model\|system_prompt\|user_input` |
| `model` | TEXT | Model the response came from |
| `response` | TEXT | Full LLM output |
| `input_tokens` | INTEGER | Stored for cost estimation on hit |
| `output_tokens` | INTEGER | Stored for cost estimation on hit |
| `hit_count` | INTEGER | Incremented atomically on each hit |
| `created_at` | TIMESTAMPTZ | First write |
| `last_accessed` | TIMESTAMPTZ | Updated on every hit |
| `expires_at` | TIMESTAMPTZ | `NOW() + CACHE_TTL_SECONDS`; entries past this are ignored |

Cache lookups use `UPDATE ... WHERE cache_key = $1 AND expires_at > NOW() RETURNING ...` — a single atomic read-and-increment.

---

## `eval_runs`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `run_name` | TEXT | User-supplied or auto-generated |
| `timestamp` | TIMESTAMPTZ | Run start time |
| `model` | TEXT | Model configured at run time |
| `total_cases` | INTEGER | |
| `passed` | INTEGER | |
| `failed` | INTEGER | |
| `pass_rate` | NUMERIC(5,4) | 0.0000–1.0000 |
| `results` | JSONB | Per-case breakdown (case_id, name, category, passed, latency_ms, failures, answer_preview) |

---

## `model_pricing`

Editable at runtime. Used by the dashboard for cost breakdowns.

| Column | Type | Notes |
|---|---|---|
| `model` | TEXT | PK — exact model name string |
| `input_cost_per_1m` | NUMERIC(10,6) | USD per 1M input tokens |
| `output_cost_per_1m` | NUMERIC(10,6) | USD per 1M output tokens |
| `updated_at` | TIMESTAMPTZ | |

To add or update a model's pricing:

```sql
INSERT INTO model_pricing (model, input_cost_per_1m, output_cost_per_1m)
VALUES ('gpt-4o-2024-11-20', 2.50, 10.00)
ON CONFLICT (model) DO UPDATE
  SET input_cost_per_1m = EXCLUDED.input_cost_per_1m,
      output_cost_per_1m = EXCLUDED.output_cost_per_1m,
      updated_at = NOW();
```

Also update the `_PRICING` dict in `src/llm/client.py` to keep real-time API cost estimates in sync.
