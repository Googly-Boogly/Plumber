"""
Instrumented LLM client.

Wraps the OpenAI (and optionally Anthropic) SDK with:
  - Cache lookup before every call
  - Retry + fallback on failure
  - Latency measurement
  - Token + cost accounting
  - Automatic Postgres logging

Usage:
    client = InstrumentedLLMClient()
    response = await client.chat(
        user_input="What is the vacation policy?",
        system_prompt="You are a helpful HR assistant.",
        session_id="sess-abc123",
    )
    print(response.content)
    print(f"Cost: ${response.cost_usd:.6f}  Latency: {response.latency_ms}ms")
"""

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Optional

import openai

from src.config import settings
from src.db.logger import LLMCallRecord, log_call
from src.llm.cache import get_cached, store_cached
from src.llm.retry import call_with_fallback

logger = logging.getLogger(__name__)

# ── Pricing table (USD per 1M tokens) ────────────────────────────────────────
# Kept in-code as a fast lookup; the DB table is the authoritative record.
_PRICING: dict[str, dict[str, float]] = {
    "gpt-4o":                      {"input": 2.50,  "output": 10.00},
    "gpt-4o-mini":                 {"input": 0.15,  "output": 0.60},
    "gpt-4-turbo":                 {"input": 10.00, "output": 30.00},
    "gpt-3.5-turbo":               {"input": 0.50,  "output": 1.50},
    "gpt-5-nano":                  {"input": 0.10,  "output": 0.40},
    "claude-3-haiku-20240307":     {"input": 0.25,  "output": 1.25},
    "claude-3-5-sonnet-20241022":  {"input": 3.00,  "output": 15.00},
    "claude-opus-4-6":             {"input": 15.00, "output": 75.00},
}
_DEFAULT_PRICE = {"input": 1.00, "output": 3.00}  # conservative unknown-model estimate


def _estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    price = _PRICING.get(model, _DEFAULT_PRICE)
    return (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000


@dataclass
class LLMResponse:
    content: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int
    from_cache: bool
    retry_count: int
    call_id: str


class InstrumentedLLMClient:
    def __init__(self):
        self._openai = openai.AsyncOpenAI(
            api_key=settings.openai_api_key,
            timeout=settings.request_timeout,
        )

    async def chat(
        self,
        user_input: str,
        system_prompt: Optional[str] = None,
        model: Optional[str] = None,
        session_id: Optional[str] = None,
        endpoint: Optional[str] = None,
    ) -> LLMResponse:
        model = model or settings.openai_model_name
        call_id = str(uuid.uuid4())
        t_start = time.perf_counter()

        # ── 1. Cache check ────────────────────────────────────────────────────
        cached = await get_cached(model, system_prompt, user_input)
        if cached:
            latency_ms = int((time.perf_counter() - t_start) * 1000)
            asyncio.ensure_future(log_call(LLMCallRecord(
                call_id=call_id,
                user_input=user_input,
                model=model,
                provider="cache",
                status="cached",
                system_prompt=system_prompt,
                assistant_output=cached["response"],
                input_tokens=cached.get("input_tokens"),
                output_tokens=cached.get("output_tokens"),
                latency_ms=latency_ms,
                session_id=session_id,
                endpoint=endpoint,
            )))
            cost = _estimate_cost(
                model,
                cached.get("input_tokens") or 0,
                cached.get("output_tokens") or 0,
            )
            return LLMResponse(
                content=cached["response"],
                model=model,
                input_tokens=cached.get("input_tokens") or 0,
                output_tokens=cached.get("output_tokens") or 0,
                cost_usd=0.0,  # no cost on cache hit
                latency_ms=latency_ms,
                from_cache=True,
                retry_count=0,
                call_id=call_id,
            )

        # ── 2. LLM call with retry + fallback ─────────────────────────────────
        def _make_call(m: str):
            async def _call():
                messages = []
                if system_prompt:
                    messages.append({"role": "system", "content": system_prompt})
                messages.append({"role": "user", "content": user_input})
                return await self._openai.chat.completions.create(
                    model=m,
                    messages=messages,
                )
            return _call

        record = LLMCallRecord(
            call_id=call_id,
            user_input=user_input,
            model=model,
            provider="openai",
            status="error",
            system_prompt=system_prompt,
            session_id=session_id,
            endpoint=endpoint,
        )

        try:
            completion, retry_count, used_fallback = await call_with_fallback(
                primary_fn=_make_call(model),
                fallback_fn=_make_call(settings.fallback_model),
            )

            latency_ms = int((time.perf_counter() - t_start) * 1000)
            actual_model = settings.fallback_model if used_fallback else model

            content       = completion.choices[0].message.content or ""
            input_tokens  = completion.usage.prompt_tokens     if completion.usage else 0
            output_tokens = completion.usage.completion_tokens if completion.usage else 0
            total_tokens  = completion.usage.total_tokens      if completion.usage else 0
            cost          = _estimate_cost(actual_model, input_tokens, output_tokens)

            record.model             = actual_model
            record.status            = "success"
            record.assistant_output  = content
            record.input_tokens      = input_tokens
            record.output_tokens     = output_tokens
            record.total_tokens      = total_tokens
            record.estimated_cost_usd = cost
            record.latency_ms        = latency_ms
            record.retry_count       = retry_count

            asyncio.ensure_future(log_call(record))

            # ── 3. Store in cache ─────────────────────────────────────────────
            asyncio.ensure_future(store_cached(
                actual_model, system_prompt, user_input, content,
                input_tokens, output_tokens,
            ))

            return LLMResponse(
                content=content,
                model=actual_model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=cost,
                latency_ms=latency_ms,
                from_cache=False,
                retry_count=retry_count,
                call_id=call_id,
            )

        except Exception as exc:
            latency_ms = int((time.perf_counter() - t_start) * 1000)
            record.latency_ms     = latency_ms
            record.error_message  = str(exc)[:500]

            error_type = type(exc).__name__
            if "timeout" in error_type.lower() or "Timeout" in error_type:
                record.status = "timeout"
            else:
                record.status = "error"

            asyncio.ensure_future(log_call(record))
            raise
