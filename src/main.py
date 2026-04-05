"""
Plumber — FastAPI entry point.

Endpoints:
  POST /ask               Q&A bot (RAG + LLM)
  GET  /health            Health check
  GET  /logs              Paginated LLM call log
  GET  /stats             Aggregate metrics
  POST /evals/run         Trigger an eval run
  GET  /evals/results     List past eval runs
  GET  /cache/stats       Cache hit rate / size
  DELETE /cache           Flush the response cache
"""

import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from src.db.connection import close_pool, get_pool
from src.db.logger import get_recent_logs, get_stats
from src.evals.suite import EvalRunner, EVAL_CASES
from src.llm.cache import clear_cache, get_cache_stats
from src.rag.pipeline import RAGPipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)

# ── Startup / shutdown ────────────────────────────────────────────────────────

_pipeline: RAGPipeline | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _pipeline
    await get_pool()            # warm up DB pool
    _pipeline = RAGPipeline()   # builds TF-IDF index from CSV
    logger.info("Plumber is ready")
    yield
    await close_pool()


app = FastAPI(
    title="Plumber",
    description="LLM observability, RAG, evals, and cost tracking in one place.",
    version="1.0.0",
    lifespan=lifespan,
)


# ── Request / response models ─────────────────────────────────────────────────

class AskRequest(BaseModel):
    question: str
    session_id: Optional[str] = None
    top_k: Optional[int] = None


class AskResponse(BaseModel):
    answer: str
    model: str
    from_cache: bool
    retry_count: int
    latency_ms: int
    cost_usd: float
    call_id: str
    sources: list[dict]


class EvalRunRequest(BaseModel):
    run_name: Optional[str] = None
    concurrency: int = 3


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        return {"status": "ok", "db": "connected"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"DB unavailable: {exc}")


@app.post("/ask", response_model=AskResponse)
async def ask(req: AskRequest):
    if not req.question.strip():
        raise HTTPException(status_code=422, detail="Question cannot be empty")

    try:
        resp = await _pipeline.ask(
            question=req.question,
            session_id=req.session_id,
            top_k=req.top_k,
        )
        return AskResponse(
            answer=resp.answer,
            model=resp.llm.model,
            from_cache=resp.llm.from_cache,
            retry_count=resp.llm.retry_count,
            latency_ms=resp.llm.latency_ms,
            cost_usd=resp.llm.cost_usd,
            call_id=resp.llm.call_id,
            sources=[
                {
                    "doc_id": s.doc_id,
                    "question": s.question,
                    "category": s.category,
                    "score": round(s.score, 4),
                }
                for s in resp.sources
            ],
        )
    except Exception as exc:
        logger.exception("Error in /ask")
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/logs")
async def logs(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    return await get_recent_logs(limit=limit, offset=offset)


@app.get("/stats")
async def stats():
    return await get_stats()


@app.post("/evals/run")
async def run_evals(req: EvalRunRequest):
    runner = EvalRunner(_pipeline)
    report = await runner.run(run_name=req.run_name, concurrency=req.concurrency)
    return {
        "run_name": report.run_name,
        "model": report.model,
        "total": report.total,
        "passed": report.passed,
        "failed": report.failed,
        "pass_rate": report.pass_rate,
        "summary": report.summary(),
        "results": [
            {
                "case_id": r.case.case_id,
                "name": r.case.name,
                "category": r.case.category,
                "passed": r.passed,
                "latency_ms": r.latency_ms,
                "from_cache": r.from_cache,
                "failures": r.failures,
                "answer_preview": r.answer[:300] if r.answer else "",
            }
            for r in report.results
        ],
    }


@app.get("/evals/results")
async def eval_results(limit: int = Query(20, ge=1, le=100)):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, run_name, timestamp, model,
                   total_cases, passed, failed, pass_rate
            FROM eval_runs
            ORDER BY timestamp DESC
            LIMIT $1
            """,
            limit,
        )
    return [dict(r) for r in rows]


@app.get("/cache/stats")
async def cache_stats():
    return await get_cache_stats()


@app.delete("/cache")
async def flush_cache():
    deleted = await clear_cache()
    return {"deleted": deleted}
