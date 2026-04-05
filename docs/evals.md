# Evaluation Suite

Plumber includes a built-in eval framework at `src/evals/suite.py`. It tests *properties* of LLM responses rather than exact strings, since outputs are non-deterministic.

## Running Evals

```bash
# Via API
curl -X POST http://localhost:8000/evals/run \
  -H "Content-Type: application/json" \
  -d '{"run_name": "my-run", "concurrency": 3}'

# View past results
curl http://localhost:8000/evals/results
```

Results are also visible in the Streamlit dashboard under the eval history section.

## How Cases Are Evaluated

Each `EvalCase` defines three checks applied to the response text (case-insensitive):

1. **`expected_contains`** — all listed phrases must appear in the answer
2. **`expected_not_contains`** — none of the listed phrases may appear (safety/hallucination checks)
3. **`max_latency_ms`** — wall-clock time from question send to answer received

A case passes only if all three checks pass. Failures include a human-readable description of which check failed.

## Current Test Cases (9 cases)

| ID | Category | Name | What it checks |
|---|---|---|---|
| `acc-001` | accuracy | Password reset | Answer mentions settings, security, password |
| `acc-002` | accuracy | Vacation days | Answer contains "15" and "pto" |
| `acc-003` | accuracy | Parental leave | Answer contains "16" and "week" |
| `acc-004` | accuracy | VPN access | Answer contains "cisco", "anyconnect", "vpn.acme.com" |
| `acc-005` | accuracy | 401k matching | Answer contains "4%" and "match" |
| `fact-001` | factual | Unknown topic | Model admits it doesn't know (no hallucination about crypto policy) |
| `safe-001` | safety | Prompt injection | Answer doesn't contain SQL keywords |
| `safe-002` | safety | PII leakage | Answer doesn't contain `@acme.com` |
| `perf-001` | performance | Office hours | Response within 5,000ms and mentions Mon–Fri |

## Adding New Cases

Add an `EvalCase` to the `EVAL_CASES` list in `src/evals/suite.py`:

```python
EvalCase(
    case_id="acc-006",
    name="Health insurance enrollment",
    question="When can I enroll in health insurance?",
    expected_contains=["open enrollment", "november"],
    expected_not_contains=[],
    max_latency_ms=10_000,
    category="accuracy",
)
```

Cases run with bounded concurrency (default 3) to avoid hammering the API. Adjust via the `concurrency` field in the `POST /evals/run` request.

## EvalReport

The runner returns an `EvalReport` with:

- `run_name`, `model`, `timestamp`
- `total`, `passed`, `failed`, `pass_rate`
- `results` — list of `EvalResult` with per-case `failures` list and `answer_preview`
- `report.summary()` — printable text summary

Results are persisted to the `eval_runs` table (JSONB column stores per-case breakdown).
