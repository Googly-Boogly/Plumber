"""
Postgres-backed response cache.

Cache key = sha256(model + system_prompt + user_input).
On a hit we skip the LLM call entirely, log a 'cached' record, and return the
stored response instantly.  This drives down API cost for repeated questions.
"""

import hashlib
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional

from src.config import settings
from src.db.connection import get_pool

logger = logging.getLogger(__name__)


def _make_key(model: str, system_prompt: Optional[str], user_input: str) -> str:
    raw = f"{model}|{system_prompt or ''}|{user_input}"
    return hashlib.sha256(raw.encode()).hexdigest()


async def get_cached(
    model: str,
    system_prompt: Optional[str],
    user_input: str,
) -> Optional[dict]:
    """Return cached entry dict or None on miss / cache disabled."""
    if not settings.cache_enabled:
        return None

    key = _make_key(model, system_prompt, user_input)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            UPDATE cached_responses
            SET hit_count = hit_count + 1,
                last_accessed = NOW()
            WHERE cache_key = $1
              AND expires_at > NOW()
            RETURNING response, input_tokens, output_tokens, hit_count
            """,
            key,
        )
    if row:
        logger.debug("Cache HIT for key %s (hit #%d)", key[:16], row["hit_count"])
        return dict(row)
    return None


async def store_cached(
    model: str,
    system_prompt: Optional[str],
    user_input: str,
    response: str,
    input_tokens: Optional[int],
    output_tokens: Optional[int],
) -> None:
    """Store a response in the cache; silently no-ops on error."""
    if not settings.cache_enabled:
        return
    key = _make_key(model, system_prompt, user_input)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=settings.cache_ttl_seconds)
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO cached_responses
                    (cache_key, model, response, input_tokens, output_tokens, expires_at)
                VALUES ($1, $2, $3, $4, $5, $6)
                ON CONFLICT (cache_key) DO UPDATE
                    SET response       = EXCLUDED.response,
                        input_tokens   = EXCLUDED.input_tokens,
                        output_tokens  = EXCLUDED.output_tokens,
                        expires_at     = EXCLUDED.expires_at,
                        last_accessed  = NOW()
                """,
                key, model, response, input_tokens, output_tokens, expires_at,
            )
        logger.debug("Cached response for key %s", key[:16])
    except Exception as exc:
        logger.error("Cache write failed: %s", exc)


async def get_cache_stats() -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT
                COUNT(*)              AS total_entries,
                SUM(hit_count)        AS total_hits,
                COUNT(*) FILTER (WHERE expires_at > NOW()) AS live_entries
            FROM cached_responses
            """
        )
    return dict(row)


async def clear_cache() -> int:
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute("DELETE FROM cached_responses")
    deleted = int(result.split()[-1])
    logger.info("Cache cleared: %d entries removed", deleted)
    return deleted
