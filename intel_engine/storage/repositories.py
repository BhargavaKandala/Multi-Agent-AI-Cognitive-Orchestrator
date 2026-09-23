"""Query API — the only module allowed to write SQL.

Sprint 1 keeps the five public functions of v1's `store.py` with IDENTICAL
signatures and return shapes:

    doc_id_for(url, title) -> str
    upsert_document(article, query="") -> str
    save_finding(run_id, doc_id, notes, brief, model) -> None
    recent_documents(limit=10) -> list[dict]
    stats() -> dict

That is not laziness — it is the Definition of Done. Sprint 1 swaps the storage
engine underneath the application, and the way to prove the swap is correct is
that nothing above it changes. `api.py` needed a one-line import change and
nothing else. New capability (runs, chunks, briefs) is added as NEW functions
alongside, never by altering the existing five.
"""

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .db import engine
from .models import briefs, chunks, documents, findings, runs

# Columns `recent_documents` returns, in v1's order. The offline-fallback path in
# api.py builds a ProcessedArticle from exactly these keys.
_RECENT_COLS = ("doc_id", "source", "url", "title", "published_at", "content")


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- the v1 contract -------------------------------------------------------

def doc_id_for(url: str, title: str) -> str:
    """Stable short id for an article, so re-fetching the same URL de-dupes.

    Byte-for-byte identical to v1: changing it would orphan every provenance key
    already written, including those cited inside stored briefs.
    """
    key = (url or title or "").strip().lower()
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def _content_hash(content: str) -> str:
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()


def upsert_document(article, query: str = "") -> str:
    """Store (or refresh) one article. Returns its doc_id — the provenance key.

    Matches v1's upsert semantics: on a repeat of the same document, only the
    content and the retrieval timestamp are refreshed. Title, URL and the query
    that first surfaced it are left as originally recorded, so the document's
    discovery history is not rewritten by a later re-fetch.
    """
    uid = doc_id_for(article.url, article.title)
    content = getattr(article, "content", None)
    stmt = pg_insert(documents).values(
        doc_uid=uid,
        publisher=getattr(article, "source", None),
        url=getattr(article, "url", None),
        title=getattr(article, "title", None),
        published_at=getattr(article, "published_at", None),
        retrieved_at=_now(),
        content=content,
        content_hash=_content_hash(content),
        image_url=getattr(article, "image_url", None),
        first_query=query,
    ).on_conflict_do_update(
        index_elements=[documents.c.doc_uid],
        set_={
            "content": content,
            "content_hash": _content_hash(content),
            "retrieved_at": _now(),
            # A lead image can appear on a later fetch when the first one missed
            # it; never overwrite a known image with NULL.
            "image_url": func.coalesce(
                pg_insert(documents).excluded.image_url, documents.c.image_url),
        },
    )
    with engine().begin() as conn:
        conn.execute(stmt)
    return uid


def save_finding(run_id, doc_id, notes, brief, model) -> None:
    """Store one analysed source, linked to its document (provenance).

    v1 wrote a bare `run_id` string into findings with no run record behind it.
    Here the run row is created on demand so the foreign key holds, which means a
    run's history now survives the process — the prerequisite for the
    quality-over-time view in Sprint 7.
    """
    with engine().begin() as conn:
        conn.execute(
            pg_insert(runs)
            .values(run_id=run_id, status="running", started_at=_now())
            .on_conflict_do_nothing(index_elements=[runs.c.run_id])
        )
        document_id = conn.execute(
            select(documents.c.document_id).where(documents.c.doc_uid == doc_id)
        ).scalar_one_or_none()
        if document_id is None:
            # v1 silently wrote an orphan row here. Skipping is the honest
            # behaviour: a finding with no resolvable source is not provenance,
            # and storing it would corrupt the future training set.
            return
        # `notes` arrives as a dict (or None) and lands in JSONB. v1 json.dumps'd
        # it into TEXT; accept a pre-serialised string too so either caller works.
        payload = json.loads(notes) if isinstance(notes, str) else notes
        conn.execute(insert(findings).values(
            run_id=run_id, document_id=document_id, notes=payload,
            brief=brief, model=model, created_at=_now(),
        ))


def recent_documents(limit: int = 10) -> list[dict]:
    """Most recently retrieved documents — used for the offline fallback."""
    stmt = (
        select(documents.c.doc_uid, documents.c.publisher, documents.c.url,
               documents.c.title, documents.c.published_at, documents.c.content)
        .order_by(documents.c.retrieved_at.desc())
        .limit(limit)
    )
    with engine().connect() as conn:
        rows = conn.execute(stmt).all()
    return [dict(zip(_RECENT_COLS, row)) for row in rows]


def stats() -> dict:
    """Counts for /api/health — proves the dataset is actually growing.

    Keys `documents` and `findings` are what the console renders; they must not
    change. The extra counts are additive and ignored by the v1 dashboard.
    """
    with engine().connect() as conn:
        return {
            "documents": conn.execute(
                select(func.count()).select_from(documents)).scalar_one(),
            "findings": conn.execute(
                select(func.count()).select_from(findings)).scalar_one(),
            "runs": conn.execute(
                select(func.count()).select_from(runs)).scalar_one(),
            "chunks": conn.execute(
                select(func.count()).select_from(chunks)).scalar_one(),
        }


# --- new in Sprint 1 (additive; nothing above depends on these) ------------

def finish_run(run_id: str, *, status: str, source_count: int | None = None,
               elapsed_s: float | None = None) -> None:
    """Close out a run record. Not yet wired into api.py — Sprint 6 owns the
    run lifecycle. Provided now so the table is not write-only."""
    with engine().begin() as conn:
        conn.execute(
            pg_insert(runs)
            .values(run_id=run_id, status=status, started_at=_now())
            .on_conflict_do_nothing(index_elements=[runs.c.run_id])
        )
        conn.execute(
            update(runs).where(runs.c.run_id == run_id).values(
                status=status, source_count=source_count,
                elapsed_s=elapsed_s, finished_at=_now(),
            )
        )


def save_brief(run_id: str, text: str, *, revisions: int = 0,
               model: str | None = None) -> None:
    """Persist a run-level consolidated brief. Wired in Sprint 5."""
    with engine().begin() as conn:
        conn.execute(insert(briefs).values(
            run_id=run_id, text=text, revisions=revisions, model=model,
            created_at=_now(),
        ))
