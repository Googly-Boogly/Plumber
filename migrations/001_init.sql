-- Plumber: LLM Observability Schema

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ─── LLM call log ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS llm_calls (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    call_id         TEXT        NOT NULL,
    timestamp       TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- model info
    model           TEXT        NOT NULL,
    provider        TEXT        NOT NULL,   -- openai | anthropic

    -- prompt + response (truncated to 10k chars each for storage)
    system_prompt   TEXT,
    user_input      TEXT        NOT NULL,
    assistant_output TEXT,

    -- token accounting
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    total_tokens    INTEGER,
    estimated_cost_usd NUMERIC(12, 8),

    -- performance
    latency_ms      INTEGER,

    -- outcome
    status          TEXT        NOT NULL CHECK (status IN ('success','error','timeout','cached')),
    error_message   TEXT,
    retry_count     INTEGER     NOT NULL DEFAULT 0,

    -- context
    session_id      TEXT,
    endpoint        TEXT,
    request_metadata JSONB
);

CREATE INDEX idx_llm_calls_timestamp  ON llm_calls (timestamp DESC);
CREATE INDEX idx_llm_calls_model      ON llm_calls (model);
CREATE INDEX idx_llm_calls_status     ON llm_calls (status);
CREATE INDEX idx_llm_calls_session_id ON llm_calls (session_id);

-- ─── Response cache ───────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS cached_responses (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    cache_key       TEXT        UNIQUE NOT NULL,  -- sha256(model + system + user_input)
    model           TEXT        NOT NULL,
    response        TEXT        NOT NULL,
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    hit_count       INTEGER     NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_accessed   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at      TIMESTAMPTZ NOT NULL
);

CREATE INDEX idx_cache_key        ON cached_responses (cache_key);
CREATE INDEX idx_cache_expires_at ON cached_responses (expires_at);

-- ─── Eval runs ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS eval_runs (
    id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    run_name    TEXT        NOT NULL,
    timestamp   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    model       TEXT        NOT NULL,
    total_cases INTEGER     NOT NULL,
    passed      INTEGER     NOT NULL,
    failed      INTEGER     NOT NULL,
    pass_rate   NUMERIC(5, 4) NOT NULL,
    results     JSONB       NOT NULL  -- full per-case breakdown
);

CREATE INDEX idx_eval_runs_timestamp ON eval_runs (timestamp DESC);

-- ─── Cost pricing table (editable at runtime) ─────────────────────────────────
CREATE TABLE IF NOT EXISTS model_pricing (
    model               TEXT    PRIMARY KEY,
    input_cost_per_1m   NUMERIC(10, 6) NOT NULL,  -- USD per 1M input tokens
    output_cost_per_1m  NUMERIC(10, 6) NOT NULL,  -- USD per 1M output tokens
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO model_pricing (model, input_cost_per_1m, output_cost_per_1m) VALUES
    ('gpt-4o',                    2.50,  10.00),
    ('gpt-4o-mini',               0.15,   0.60),
    ('gpt-4-turbo',              10.00,  30.00),
    ('gpt-3.5-turbo',             0.50,   1.50),
    ('gpt-5-nano',                0.10,   0.40),
    ('claude-3-haiku-20240307',   0.25,   1.25),
    ('claude-3-5-sonnet-20241022',3.00,  15.00),
    ('claude-opus-4-6',           15.00, 75.00)
ON CONFLICT (model) DO NOTHING;
