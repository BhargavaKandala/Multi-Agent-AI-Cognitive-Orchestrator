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
from .models import (briefs, chunks, documents, findings, runs,
                     source_analyses, sources)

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
        conn.execute(insert(source_analyses).values(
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
            # v1 key, unchanged meaning: per-source analyses.
            "findings": conn.execute(
                select(func.count()).select_from(source_analyses)).scalar_one(),
            # Sprint 3: structured claims.
            "claims": conn.execute(
                select(func.count()).select_from(findings)).scalar_one(),
            "runs": conn.execute(
                select(func.count()).select_from(runs)).scalar_one(),
            "chunks": conn.execute(
                select(func.count()).select_from(chunks)).scalar_one(),
        }


# --- new in Sprint 2: the ingestion path -----------------------------------
#
# Kept SEPARATE from `upsert_document` on purpose. That function serves the
# query-driven engine path and its signature is frozen by the Sprint 1 contract.
# Ingestion needs source attribution, doc_type, licence and a parsed date, so it
# gets its own entry point rather than growing optional parameters onto the old one.

def upsert_source(*, name: str, doc_type: str, authority_tier: int,
                  base_url: str | None = None, licence: str | None = None,
                  crawl_policy: str | None = None) -> int:
    """Register (or refresh) a source. Returns its source_id."""
    stmt = pg_insert(sources).values(
        name=name, doc_type=doc_type, authority_tier=authority_tier,
        base_url=base_url, licence=licence, crawl_policy=crawl_policy,
    ).on_conflict_do_update(
        index_elements=[sources.c.name],
        set_={"doc_type": doc_type, "authority_tier": authority_tier,
              "base_url": base_url, "licence": licence,
              "crawl_policy": crawl_policy},
    ).returning(sources.c.source_id)
    with engine().begin() as conn:
        return conn.execute(stmt).scalar_one()


def source_ids() -> dict[str, int]:
    with engine().connect() as conn:
        return dict(conn.execute(select(sources.c.name, sources.c.source_id)).all())


def content_hash_exists(content_hash: str, *, exclude_uid: str | None = None) -> bool:
    """Has this exact body already been stored under a DIFFERENT url?

    Cross-source duplicate detection: one government release syndicated to three
    outlets is one piece of evidence, and counting it three times would inflate
    every corroboration statistic the platform later reports.
    """
    if not content_hash:
        return False
    stmt = select(documents.c.doc_uid).where(documents.c.content_hash == content_hash)
    if exclude_uid:
        stmt = stmt.where(documents.c.doc_uid != exclude_uid)
    with engine().connect() as conn:
        return conn.execute(stmt.limit(1)).scalar_one_or_none() is not None


def ingest_document(raw, *, source_id: int | None = None) -> tuple[str, bool]:
    """Persist one RawDocument. Returns (doc_uid, was_new).

    `was_new` is what makes a sweep's report honest: "ingested 40, 6 new" is
    useful, "ingested 40" on the fortieth identical sweep is not.
    """
    uid = doc_id_for(raw.url, raw.title)
    chash = _content_hash(raw.content)
    with engine().begin() as conn:
        existed = conn.execute(
            select(documents.c.document_id).where(documents.c.doc_uid == uid)
        ).scalar_one_or_none() is not None
        conn.execute(
            pg_insert(documents).values(
                doc_uid=uid, source_id=source_id, publisher=raw.publisher or None,
                url=raw.url, title=raw.title, doc_type=raw.doc_type,
                published_at=raw.published_at or None,
                published_date=raw.published_date,
                retrieved_at=_now(), content=raw.content, content_hash=chash,
                image_url=raw.image_url, licence=raw.licence,
            ).on_conflict_do_update(
                index_elements=[documents.c.doc_uid],
                set_={
                    "content": raw.content,
                    "content_hash": chash,
                    "retrieved_at": _now(),
                    "published_date": func.coalesce(
                        pg_insert(documents).excluded.published_date,
                        documents.c.published_date),
                    "source_id": func.coalesce(
                        pg_insert(documents).excluded.source_id,
                        documents.c.source_id),
                    "doc_type": func.coalesce(
                        pg_insert(documents).excluded.doc_type,
                        documents.c.doc_type),
                    "image_url": func.coalesce(
                        pg_insert(documents).excluded.image_url,
                        documents.c.image_url),
                },
            )
        )
    return uid, not existed


def list_documents(*, doc_type: str | None = None, source: str | None = None,
                   query: str | None = None, limit: int = 50,
                   offset: int = 0) -> dict:
    """Paginated document listing for the corpus explorer.

    Returns rows plus the total matching count, because a table that cannot say
    "showing 50 of 312" is guessing at its own scale.
    """
    joined = documents.outerjoin(sources, documents.c.source_id == sources.c.source_id)
    filters = []
    if doc_type:
        filters.append(documents.c.doc_type == doc_type)
    if source:
        filters.append(sources.c.name == source)
    if query:
        like = f"%{query.strip()}%"
        filters.append(documents.c.title.ilike(like))

    base = select(
        documents.c.doc_uid, documents.c.title, documents.c.url,
        documents.c.doc_type, documents.c.publisher, documents.c.published_date,
        documents.c.retrieved_at, documents.c.licence, documents.c.image_url,
        func.length(documents.c.content).label("chars"),
        sources.c.name.label("source_name"),
        sources.c.authority_tier,
    ).select_from(joined)
    if filters:
        base = base.where(*filters)

    count_stmt = select(func.count()).select_from(joined)
    if filters:
        count_stmt = count_stmt.where(*filters)

    stmt = base.order_by(documents.c.retrieved_at.desc()).limit(limit).offset(offset)
    with engine().connect() as conn:
        rows = conn.execute(stmt).mappings().all()
        total = conn.execute(count_stmt).scalar_one()
    return {
        "total": total, "limit": limit, "offset": offset,
        "items": [
            {**dict(r),
             "retrieved_at": r["retrieved_at"].isoformat() if r["retrieved_at"] else None,
             "published_date": str(r["published_date"]) if r["published_date"] else None}
            for r in rows
        ],
    }


def list_sources() -> list[dict]:
    """The source registry with live document counts — the platform's provenance
    ledger, and the honest answer to 'where does this corpus come from?'."""
    stmt = (
        select(sources.c.name, sources.c.doc_type, sources.c.authority_tier,
               sources.c.base_url, sources.c.licence, sources.c.crawl_policy,
               func.count(documents.c.document_id).label("documents"),
               func.max(documents.c.retrieved_at).label("last_ingested"))
        .select_from(sources.outerjoin(
            documents, documents.c.source_id == sources.c.source_id))
        .group_by(sources.c.name, sources.c.doc_type, sources.c.authority_tier,
                  sources.c.base_url, sources.c.licence, sources.c.crawl_policy)
        .order_by(sources.c.authority_tier, sources.c.name)
    )
    with engine().connect() as conn:
        return [
            {**dict(r),
             "last_ingested": r["last_ingested"].isoformat() if r["last_ingested"] else None}
            for r in conn.execute(stmt).mappings().all()
        ]


def recent_findings(limit: int = 12) -> list[dict]:
    """Latest analysed findings, joined to the document they came from."""
    stmt = (
        select(source_analyses.c.analysis_id, source_analyses.c.run_id, source_analyses.c.brief,
               source_analyses.c.notes, source_analyses.c.model, source_analyses.c.created_at,
               documents.c.title, documents.c.url, documents.c.doc_type,
               documents.c.doc_uid)
        .select_from(source_analyses.join(
            documents, source_analyses.c.document_id == documents.c.document_id))
        .order_by(source_analyses.c.created_at.desc()).limit(limit)
    )
    with engine().connect() as conn:
        return [
            {**dict(r),
             "created_at": r["created_at"].isoformat() if r["created_at"] else None}
            for r in conn.execute(stmt).mappings().all()
        ]


def ingestion_activity(days: int = 30) -> list[dict]:
    """Documents retrieved per day — the corpus growth series.

    Only days with activity are returned; the client fills the gaps. Inventing
    zero-rows here would be the server asserting something it did not observe.
    """
    day = func.date_trunc("day", documents.c.retrieved_at).label("day")
    stmt = (select(day, func.count().label("count"))
            .group_by(day).order_by(day.desc()).limit(days))
    with engine().connect() as conn:
        return [{"day": r["day"].date().isoformat(), "count": r["count"]}
                for r in conn.execute(stmt).mappings().all()][::-1]


def corpus_stats() -> dict:
    """Corpus composition — what the dashboard shows growing over time."""
    with engine().connect() as conn:
        by_type = dict(conn.execute(
            select(documents.c.doc_type, func.count())
            .group_by(documents.c.doc_type)
            .order_by(func.count().desc())).all())
        by_source = dict(conn.execute(
            select(sources.c.name, func.count(documents.c.document_id))
            .select_from(sources.outerjoin(
                documents, documents.c.source_id == sources.c.source_id))
            .group_by(sources.c.name)
            .order_by(func.count(documents.c.document_id).desc())).all())
        total = conn.execute(select(func.count()).select_from(documents)).scalar_one()
        dated = conn.execute(
            select(func.count()).select_from(documents)
            .where(documents.c.published_date.isnot(None))).scalar_one()
        span = conn.execute(select(
            func.min(documents.c.published_date),
            func.max(documents.c.published_date))).one()
    return {
        "total": total,
        "by_doc_type": {k or "unknown": v for k, v in by_type.items()},
        "by_source": by_source,
        "with_parsed_date": dated,
        "date_span": [str(span[0]) if span[0] else None,
                      str(span[1]) if span[1] else None],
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
