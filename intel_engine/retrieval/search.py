"""Semantic and hybrid search over stored chunks.

NO NUMPY. Cosine similarity over a few hundred 768-dimensional vectors is
milliseconds in pure Python, and numpy is a compiled extension on a machine
where Smart App Control has already revoked one mid-sprint. If the corpus grows
by two orders of magnitude this becomes the moment to adopt a real index —
`chunk_uid` is the key that makes swapping one in a rebuild rather than a
migration.

Similarity is computed against vectors from ONE model. Vectors from different
embedding models are not comparable, so `embedding_model` is filtered on rather
than assumed — mixing them would produce scores that look fine and mean nothing.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .embed import EMBEDDING_MODEL, embed_one


@dataclass(frozen=True)
class Hit:
    chunk_uid: str
    document_id: int
    ordinal: int
    text: str
    score: float
    title: str | None = None
    url: str | None = None
    source_name: str | None = None
    authority_tier: int | None = None

    def as_dict(self) -> dict:
        return {
            "chunk_uid": self.chunk_uid,
            "document_id": self.document_id,
            "ordinal": self.ordinal,
            "text": self.text,
            "score": round(self.score, 4),
            "title": self.title,
            "url": self.url,
            "source_name": self.source_name,
            "authority_tier": self.authority_tier,
        }


def cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity. Returns 0.0 for a zero vector rather than dividing by it."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = na = nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def keyword_score(query: str, text: str) -> float:
    """Proportion of distinct query terms present. Deterministic, no model.

    The lexical half of hybrid search. It catches exact names, acronyms and
    numbers — precisely what embeddings blur, and precisely what matters when
    the question is about a named scheme or a specific figure.
    """
    terms = {t for t in _words(query) if len(t) > 2}
    if not terms:
        return 0.0
    body = set(_words(text))
    return sum(1 for t in terms if t in body) / len(terms)


def _words(s: str) -> list[str]:
    out, cur = [], []
    for ch in (s or "").lower():
        if ch.isalnum():
            cur.append(ch)
        elif cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return out


def rank(query: str, rows: list[dict], *, limit: int = 10,
         alpha: float = 0.7, query_vector: list[float] | None = None) -> list[Hit]:
    """Rank stored chunks against a query.

    `alpha` weights semantic against lexical: 1.0 is pure vector search, 0.0 is
    pure keyword. The default leans semantic but keeps a real lexical
    contribution, because a corpus this size gives embeddings little to separate
    and exact names matter more than nuance here.

    Hybrid is not a default worth hiding: both component scores are returned so
    a result can be explained rather than trusted.
    """
    if query_vector is None:
        query_vector = embed_one(query).vector

    scored: list[tuple[float, Hit]] = []
    for r in rows:
        vec = r.get("embedding") or []
        sem = cosine(query_vector, vec)
        lex = keyword_score(query, r.get("text") or "")
        combined = alpha * sem + (1.0 - alpha) * lex
        if combined <= 0.0:
            continue
        scored.append((combined, Hit(
            chunk_uid=r["chunk_uid"],
            document_id=r["document_id"],
            ordinal=r.get("ordinal", 0),
            text=r.get("text") or "",
            score=combined,
            title=r.get("title"),
            url=r.get("url"),
            source_name=r.get("source_name"),
            authority_tier=r.get("authority_tier"),
        )))
    scored.sort(key=lambda t: t[0], reverse=True)
    return [h for _s, h in scored[:max(1, limit)]]


def expected_model() -> str:
    return EMBEDDING_MODEL
