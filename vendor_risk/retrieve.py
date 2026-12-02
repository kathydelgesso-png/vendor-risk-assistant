"""Rank vendor document sections for a requirement with TF-IDF cosine similarity.

No vector database. Scores are comparable only within one set of documents: a
section counts only when at least two content words from the requirement appear
in it.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from vendor_risk.library import Section

# Below this cosine, the documents are treated as not covering the requirement.
COVERAGE_THRESHOLD = 0.20
# At or above this cosine, a mock draft may be marked met when every content word is present.
STRONG_MATCH_THRESHOLD = 0.35
# A later section is kept only when its score is at least this fraction of the best.
RELATIVE_CUTOFF = 0.70
MIN_OVERLAP = 2
TOP_K = 3

_TOKEN = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    """
    a an the and or of to for in on at by with from into over under
    after before during within without about across per via
    how what when where who why which
    do does did is are was were be been being
    you your we our they their it its this that these those
    as if then than not no yes can need needs
    have has had will would should may might must
    each both more most some same just very also only
    often long exampleco north south
    """.split()
)


@dataclass(frozen=True)
class ScoredSection:
    section: Section
    score: float


def tokenize(text: str) -> list[str]:
    return [
        token
        for token in _TOKEN.findall(text.lower())
        if len(token) >= 3 and token not in _STOPWORDS
    ]


def _section_tokens(section: Section) -> list[str]:
    heading = tokenize(section.heading)
    stem = tokenize(section.filename.removesuffix(".md").replace("-", " "))
    # Heading words are repeated so a requirement that names the section ranks higher.
    return heading * 3 + tokenize(section.body) + stem


def _idf(docs: list[list[str]]) -> dict[str, float]:
    doc_count = len(docs)
    df: Counter[str] = Counter()
    for doc in docs:
        df.update(set(doc))
    return {
        term: math.log((1 + doc_count) / (1 + freq)) + 1.0
        for term, freq in df.items()
    }


def _tfidf(tokens: list[str], idf: dict[str, float], doc_count: int) -> dict[str, float]:
    counts = Counter(tokens)
    if not counts:
        return {}
    unseen = math.log(1 + doc_count) + 1.0
    return {
        term: (1.0 + math.log(count)) * idf.get(term, unseen)
        for term, count in counts.items()
    }


def _cosine(left: dict[str, float], right: dict[str, float]) -> float:
    if not left or not right:
        return 0.0
    dot = sum(weight * right.get(term, 0.0) for term, weight in left.items())
    left_norm = math.sqrt(sum(weight * weight for weight in left.values()))
    right_norm = math.sqrt(sum(weight * weight for weight in right.values()))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


def rank_sections(requirement: str, sections: list[Section]) -> list[ScoredSection]:
    """Score every section. Higher is a closer keyword match. Ties break by filename."""
    query = tokenize(requirement)
    docs = [_section_tokens(section) for section in sections]
    idf = _idf(docs)
    query_vector = _tfidf(query, idf, len(docs))
    query_terms = set(query)
    scored: list[ScoredSection] = []
    for section, tokens in zip(sections, docs):
        overlap = len(query_terms & set(tokens))
        if overlap < MIN_OVERLAP or not query_vector:
            score = 0.0
        else:
            score = _cosine(query_vector, _tfidf(tokens, idf, len(docs)))
        scored.append(ScoredSection(section, score))
    scored.sort(key=lambda item: (-item.score, item.section.filename, item.section.heading))
    return scored


def select_sections(ranked: list[ScoredSection], limit: int = TOP_K) -> list[ScoredSection]:
    """Keep the closest sections that clear the coverage threshold."""
    eligible = [item for item in ranked if item.score >= COVERAGE_THRESHOLD]
    if not eligible:
        return []
    best = eligible[0].score
    chosen: list[ScoredSection] = []
    for item in eligible:
        if len(chosen) >= limit or item.score < best * RELATIVE_CUTOFF:
            break
        chosen.append(item)
    return chosen
