"""
Data cleaning + ingestion pipeline for the messy knowledge base CSV.

Real-world CSVs are dirty.  This module handles:
  - Inconsistent category names (hr / H.R. / Human Resources → HR)
  - HTML entities (&gt; &amp; &#39; &#8217;)
  - Extra whitespace, empty rows, duplicate questions
  - Missing answers
  - Inconsistent date formats (kept as-is; stored as strings)

The output is a list of clean KBDocument dicts ready for indexing.
"""

import html
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pandas as pd

logger = logging.getLogger(__name__)

# ── Category normalisation map ────────────────────────────────────────────────
_CATEGORY_MAP = {
    "hr": "HR",
    "h.r.": "HR",
    "human resources": "HR",
    "human-resources": "HR",
    "it support": "IT Support",
    "it-support": "IT Support",
    "itsupport": "IT Support",
    "it": "IT Support",
    "facilities": "Facilities",
    "finance": "Finance",
    "engineering": "Engineering",
    "legal": "Legal",
    "marketing": "Marketing",
    "general": "General",
    "n/a": None,
    "": None,
}


def _normalize_category(raw: str) -> Optional[str]:
    if not raw or not isinstance(raw, str):
        return None
    key = raw.strip().lower()
    return _CATEGORY_MAP.get(key, raw.strip().title())


def _clean_text(text: str) -> str:
    """Decode HTML entities, strip extra whitespace."""
    if not text or not isinstance(text, str):
        return ""
    text = html.unescape(text)          # &gt; → >   &#39; → '   &amp; → &
    text = re.sub(r"\s+", " ", text)    # collapse internal whitespace
    return text.strip()


@dataclass
class KBDocument:
    doc_id: str
    question: str
    answer: str
    category: Optional[str]
    tags: list[str]
    source: Optional[str]
    # combined text used for TF-IDF indexing
    text: str = ""

    def __post_init__(self):
        self.text = f"{self.question} {self.answer}"


def load_and_clean(csv_path: str | Path) -> list[KBDocument]:
    """
    Load the messy CSV and return a list of clean, deduplicated KBDocuments.

    Cleaning steps:
      1. Drop rows where question or answer is empty/NaN
      2. HTML-decode all text fields
      3. Strip whitespace
      4. Normalise category names
      5. Parse tags (comma or semicolon separated)
      6. Drop duplicate questions (keep first occurrence)
    """
    df = pd.read_csv(csv_path, dtype=str)
    raw_count = len(df)
    logger.info("Loaded %d rows from %s", raw_count, csv_path)

    # Strip all string values
    df = df.apply(lambda col: col.str.strip() if col.dtype == "object" else col)

    # Drop rows with missing question or answer
    df = df.dropna(subset=["question", "answer"])
    df = df[df["question"].str.strip().ne("") & df["answer"].str.strip().ne("")]
    df = df[~df["question"].str.upper().isin(["N/A", "NA", "NONE"])]
    df = df[~df["answer"].str.upper().isin(["N/A", "NA", "NONE"])]

    # HTML-decode text fields
    for col in ("question", "answer"):
        df[col] = df[col].apply(_clean_text)

    # Normalise categories
    df["category"] = df["category"].apply(
        lambda v: _normalize_category(v) if pd.notna(v) else None
    )

    # Deduplicate on normalised question (case-insensitive)
    df["_q_norm"] = df["question"].str.lower().str.strip()
    df = df.drop_duplicates(subset=["_q_norm"], keep="first")

    documents: list[KBDocument] = []
    for _, row in df.iterrows():
        raw_tags = str(row.get("tags", "") or "")
        tags = [
            t.strip()
            for t in re.split(r"[,;]+", raw_tags)
            if t.strip()
        ]
        doc = KBDocument(
            doc_id=str(row.get("id", len(documents) + 1)),
            question=row["question"],
            answer=row["answer"],
            category=row.get("category"),
            tags=tags,
            source=str(row.get("source", "")) or None,
        )
        documents.append(doc)

    dropped = raw_count - len(documents)
    logger.info(
        "Cleaned dataset: %d usable documents (%d rows dropped — empty/duplicate/invalid)",
        len(documents), dropped,
    )
    return documents
