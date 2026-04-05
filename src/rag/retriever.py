"""
TF-IDF retriever for the knowledge base.

Uses scikit-learn's TfidfVectorizer to build an in-memory index from the
cleaned KB documents.  On each query, it returns the top-k most similar docs
ranked by cosine similarity.

Swapping this for an embedding-based retriever (OpenAI / sentence-transformers
+ FAISS) is straightforward — just replace `_vectorizer` + `_matrix` with an
embedding index and change `query()` to call the embedding API.
"""

import logging
from dataclasses import dataclass
from typing import Optional

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from src.rag.ingest import KBDocument, load_and_clean

logger = logging.getLogger(__name__)


@dataclass
class RetrievedChunk:
    doc_id: str
    question: str
    answer: str
    category: Optional[str]
    score: float


class TFIDFRetriever:
    def __init__(self, documents: list[KBDocument]):
        self._docs = documents
        self._vectorizer = TfidfVectorizer(
            ngram_range=(1, 2),
            stop_words="english",
            min_df=1,
            max_features=10_000,
        )
        corpus = [doc.text for doc in documents]
        self._matrix = self._vectorizer.fit_transform(corpus)
        logger.info("TF-IDF index built: %d documents, %d features",
                    len(documents), self._matrix.shape[1])

    def query(self, question: str, top_k: int = 3) -> list[RetrievedChunk]:
        q_vec = self._vectorizer.transform([question])
        scores = cosine_similarity(q_vec, self._matrix).flatten()
        top_indices = np.argsort(scores)[::-1][:top_k]

        results = []
        for idx in top_indices:
            if scores[idx] > 0:
                doc = self._docs[idx]
                results.append(RetrievedChunk(
                    doc_id=doc.doc_id,
                    question=doc.question,
                    answer=doc.answer,
                    category=doc.category,
                    score=float(scores[idx]),
                ))
        return results


_retriever: TFIDFRetriever | None = None


def get_retriever(csv_path: str = "data/messy_knowledge_base.csv") -> TFIDFRetriever:
    """Singleton — built once at startup."""
    global _retriever
    if _retriever is None:
        docs = load_and_clean(csv_path)
        _retriever = TFIDFRetriever(docs)
    return _retriever
