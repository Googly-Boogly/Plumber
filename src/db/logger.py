"""
Postgres-backed LLM call logger.

Every LLM call — success, failure, cache hit, retry — produces an LLMCallRecord
that gets INSERT-ed into the llm_calls table.  The logger is the single source of
truth for observability: latency, token cost, error rate, and cache efficiency.
"""

import json
import logging
import uuid
from dataclasses import dataclass, asdict, field
from datetime import datetime, timezone
from typing import Optional

from src.db.connection import get_pool

logger = logging.getLogger(__name__)


@dataclass
class LLMCallRecord:
    user_input: str
    model: str
    provider: str
    status: str                          # success | error | timeout | cached

    call_id: str                         = field(default_factory=lambda: str(uuid.uuid4()))
    system_prompt: Optional[str]         = None
    assistant_output: Optional[str]      = None
    input_tokens: Optional[int]          = None
    output_tokens: Optional[int]         = None
    total_tokens: Optional[int]          = None
    estimated_cost_usd: Optional[float]  = None
    latency_ms: Optional[int]            = None
    error_message: Optional[str]         = None
    retry_count: int                     = 0
    session_id: Optional[str]            = None
    endpoint: Optional[str]              = None
    request_metadata: Optional[dict]     = None


async def log_call(record: LLMCallRecord) -> None:
    """Fire-and-forget INSERT — never raises so it never blocks the main path."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO llm_calls (
                    call_id, model, provider,
                    system_prompt, user_input, assistant_output,
                    input_tokens, output_tokens, total_tokens, estimated_cost_usd,
                    latency_ms, status, error_message, retry_count,
                    session_id, endpoint, request_metadata
                ) VALUES (
                    $1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17
                )
                """,
                record.call_id, record.model, record.provider,
                record.system_prompt,
                record.user_input[:10_000] if record.user_input else None,
                record.assistant_output[:10_000] if record.assistant_output else None,
                record.input_tokens, record.output_tokens, record.total_tokens,
                record.estimated_cost_usd,
                record.latency_ms, record.status, record.error_message,
                record.retry_count, record.session_id, record.endpoint,
                json.dumps(record.request_metadata) if record.request_metadata else None,
            )
    except Exception as exc:
        # Logging must never crash the request path
        logger.error("Failed to log LLM call to DB: %s", exc)


async def get_recent_logs(limit: int = 50, offset: int = 0) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT call_id, timestamp, model, provider, status,
                   input_tokens, output_tokens, estimated_cost_usd,
                   latency_ms, retry_count, error_message,
                   left(user_input, 120) AS user_input_preview,
                   left(assistant_output, 120) AS output_preview
            FROM llm_calls
            ORDER BY timestamp DESC
            LIMIT $1 OFFSET $2
            """,
            limit, offset,
        )
    return [dict(r) for r in rows]


async def get_stats() -> dict:
    """Aggregate metrics for the dashboard / /stats endpoint."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT
                COUNT(*)                                            AS total_calls,
                COUNT(*) FILTER (WHERE status = 'success')         AS successful,
                COUNT(*) FILTER (WHERE status = 'error')           AS errors,
                COUNT(*) FILTER (WHERE status = 'timeout')         AS timeouts,
                COUNT(*) FILTER (WHERE status = 'cached')          AS cache_hits,
                ROUND(AVG(latency_ms) FILTER (WHERE status IN ('success','error')))
                                                                    AS avg_latency_ms,
                PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY latency_ms)
                    FILTER (WHERE status IN ('success','error'))    AS p95_latency_ms,
                ROUND(SUM(estimated_cost_usd)::numeric, 6)         AS total_cost_usd,
                ROUND(AVG(estimated_cost_usd)::numeric, 8)         AS avg_cost_per_call
            FROM llm_calls
            """
        )
        model_breakdown = await conn.fetch(
            """
            SELECT model,
                   COUNT(*) AS calls,
                   ROUND(SUM(estimated_cost_usd)::numeric, 6) AS cost_usd
            FROM llm_calls
            GROUP BY model
            ORDER BY cost_usd DESC NULLS LAST
            """
        )
        hourly = await conn.fetch(
            """
            SELECT date_trunc('hour', timestamp) AS hour,
                   COUNT(*) AS calls,
                   ROUND(SUM(estimated_cost_usd)::numeric, 6) AS cost_usd
            FROM llm_calls
            WHERE timestamp > NOW() - INTERVAL '24 hours'
            GROUP BY 1
            ORDER BY 1
            """
        )

    return {
        "summary": dict(row),
        "model_breakdown": [dict(r) for r in model_breakdown],
        "hourly_last_24h": [dict(r) for r in hourly],
    }
