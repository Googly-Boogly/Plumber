"""
Full RAG pipeline: retrieve → augment → generate.

Flow:
  1. Retrieve top-k KB chunks for the user's question
  2. Build a context-augmented prompt
  3. Call the instrumented LLM client (cache + retry + logging included)
  4. Return the answer along with provenance (which chunks were used)
"""

import logging
from dataclasses import dataclass
from typing import Optional

from src.config import settings
from src.llm.client import InstrumentedLLMClient, LLMResponse
from src.rag.retriever import RetrievedChunk, get_retriever

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are a helpful internal assistant for AcmeCorp employees.
Answer questions based ONLY on the provided knowledge base excerpts.
If the answer is not in the excerpts, say so clearly — do not make up information.
Be concise and direct."""


@dataclass
class RAGResponse:
    answer: str
    sources: list[RetrievedChunk]
    llm: LLMResponse


def _build_context(chunks: list[RetrievedChunk]) -> str:
    parts = []
    for i, chunk in enumerate(chunks, 1):
        cat = f"[{chunk.category}] " if chunk.category else ""
        parts.append(
            f"Excerpt {i} {cat}(relevance: {chunk.score:.2f}):\n"
            f"Q: {chunk.question}\n"
            f"A: {chunk.answer}"
        )
    return "\n\n".join(parts)


class RAGPipeline:
    def __init__(self, csv_path: str = "data/messy_knowledge_base.csv"):
        self._retriever = get_retriever(csv_path)
        self._llm = InstrumentedLLMClient()

    async def ask(
        self,
        question: str,
        session_id: Optional[str] = None,
        top_k: Optional[int] = None,
    ) -> RAGResponse:
        top_k = top_k or settings.rag_top_k

        # ── Retrieve ─────────────────────────────────────────────────────────
        chunks = self._retriever.query(question, top_k=top_k)
        logger.debug("Retrieved %d chunks for: %.60s…", len(chunks), question)

        if not chunks:
            # No relevant context — ask the LLM to say so gracefully
            context = "No relevant excerpts found in the knowledge base."
        else:
            context = _build_context(chunks)

        # ── Augment ──────────────────────────────────────────────────────────
        user_message = (
            f"Knowledge base excerpts:\n{context}\n\n"
            f"Employee question: {question}"
        )

        # ── Generate ─────────────────────────────────────────────────────────
        llm_response = await self._llm.chat(
            user_input=user_message,
            system_prompt=_SYSTEM_PROMPT,
            session_id=session_id,
            endpoint="/ask",
        )

        return RAGResponse(
            answer=llm_response.content,
            sources=chunks,
            llm=llm_response,
        )
