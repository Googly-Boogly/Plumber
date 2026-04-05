"""
Retry + fallback logic for LLM calls.

Strategy:
  1. Attempt the call on the primary model.
  2. On transient failure (rate limit, timeout, 5xx), wait with exponential
     backoff + jitter and retry up to max_retries.
  3. If all retries are exhausted, fall back to the cheaper fallback model
     and try once more.
  4. If the fallback also fails, re-raise so the caller can handle it.

Every retry attempt is recorded in the retry_count field of the call record.
"""

import asyncio
import logging
import random
from typing import Awaitable, Callable, TypeVar

from openai import RateLimitError, APITimeoutError, APIStatusError

from src.config import settings

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Errors that are worth retrying (transient)
_RETRYABLE = (RateLimitError, APITimeoutError)


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, _RETRYABLE):
        return True
    if isinstance(exc, APIStatusError) and exc.status_code in {429, 500, 502, 503, 504}:
        return True
    return False


async def call_with_retry(
    fn: Callable[..., Awaitable[T]],
    *args,
    max_retries: int | None = None,
    base_delay: float | None = None,
    **kwargs,
) -> tuple[T, int]:
    """
    Execute `fn(*args, **kwargs)` with retry logic.

    Returns (result, retry_count).
    Raises the last exception if all attempts fail.
    """
    max_retries = max_retries if max_retries is not None else settings.max_retries
    base_delay  = base_delay  if base_delay  is not None else settings.retry_base_delay

    last_exc: Exception | None = None

    for attempt in range(max_retries + 1):
        try:
            result = await fn(*args, **kwargs)
            if attempt > 0:
                logger.info("Succeeded on attempt %d", attempt + 1)
            return result, attempt
        except Exception as exc:
            last_exc = exc
            if not _is_retryable(exc) or attempt >= max_retries:
                break

            delay = base_delay * (2 ** attempt) + random.uniform(0, 0.5)
            logger.warning(
                "Attempt %d/%d failed (%s: %s). Retrying in %.1fs…",
                attempt + 1, max_retries + 1, type(exc).__name__, exc, delay,
            )
            await asyncio.sleep(delay)

    raise last_exc  # type: ignore[misc]


async def call_with_fallback(
    primary_fn: Callable[..., Awaitable[T]],
    fallback_fn: Callable[..., Awaitable[T]],
    max_retries: int | None = None,
) -> tuple[T, int, bool]:
    """
    Try primary_fn with retries; on total failure try fallback_fn once.

    Returns (result, total_retry_count, used_fallback).
    """
    try:
        result, retries = await call_with_retry(primary_fn, max_retries=max_retries)
        return result, retries, False
    except Exception as primary_exc:
        logger.warning(
            "Primary model exhausted retries (%s). Trying fallback model…",
            primary_exc,
        )
        try:
            result, retries = await call_with_retry(
                fallback_fn, max_retries=1  # one last chance
            )
            return result, retries, True
        except Exception as fallback_exc:
            logger.error("Fallback model also failed: %s", fallback_exc)
            raise fallback_exc
