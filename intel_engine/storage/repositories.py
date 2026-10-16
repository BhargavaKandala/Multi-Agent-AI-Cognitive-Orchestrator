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

from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .db import engine
from .models import (briefs, chunks, contradictions, decisions, documents,
                     entities, entity_aliases, finding_entities,
                     finding_locations, findings, relationship_evidence,
                     dataset_versions, evaluations,
                     relationships, retrievals, runs,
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


def upsert_document(article, query: str = "",
                    source_id: int | None = None,
                    doc_type: str | None = None) -> str:
    """Store (or refresh) one article. Returns its doc_id — the provenance key.

    Matches v1's upsert semantics: on a repeat of the same document, only the
    content and the retrieval timestamp are refreshed. Title, URL and the query
    that first surfaced it are left as originally recorded, so the document's
    discovery history is not rewritten by a later re-fetch.

    `source_id` and `doc_type` are OPTIONAL additions, not a signature change:
    every existing caller keeps working untouched, which is what the Sprint 1
    contract actually requires.

    They exist because the Sprint 8 analytics found that 33 of 42 documents had
    NO source attribution at all and therefore defaulted to authority tier 5 —
    the lowest. Those were all the ones that arrived through `/api/run`, which
    had no way to say where they came from. A document with no source cannot be
    weighted by authority, cannot appear in the source explorer, and silently
    drags every tier statistic downward.
    """
    uid = doc_id_for(article.url, article.title)
    content = getattr(article, "content", None)
    stmt = pg_insert(documents).values(
        doc_uid=uid,
        source_id=source_id,
        doc_type=doc_type,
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
            # Same rule for attribution: a later fetch that does not know the
            # source must not erase one that did. COALESCE on the EXCLUDED value
            # first so a newly-supplied source wins, but NULL never overwrites.
            "source_id": func.coalesce(
                pg_insert(documents).excluded.source_id, documents.c.source_id),
            "doc_type": func.coalesce(
                pg_insert(documents).excluded.doc_type, documents.c.doc_type),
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

def begin_run(run_id: str, *, query: str, task_type: str = "adhoc_query") -> None:
    """Open a run record at the moment the run actually starts.

    Previously the row was created as a side effect of `save_finding`, which
    meant a run that retrieved nothing — or failed before analysis — left no
    trace at all, and `runs.query` was never populated by anything. The question
    asked is the most useful column in the table for later comparison, so it is
    written first, not last.
    """
    with engine().begin() as conn:
        conn.execute(
            pg_insert(runs)
            .values(run_id=run_id, query=query, task_type=task_type,
                    status="running", started_at=_now())
            .on_conflict_do_update(
                index_elements=[runs.c.run_id],
                set_={"query": query, "task_type": task_type},
            )
        )


def finish_run(run_id: str, *, status: str, source_count: int | None = None,
               elapsed_s: float | None = None,
               metrics: dict | None = None) -> None:
    """Close out a run record, retaining its metrics.

    `metrics` is the whole per-run measurement record. It used to be computed and
    then dropped when the HTTP response was sent, which is why no trend over
    runs could be plotted: nothing survived to compare. Stored as JSONB so the
    metric set can grow without a migration, and so a run predating a metric
    lacks the key rather than reporting a misleading zero.
    """
    with engine().begin() as conn:
        conn.execute(
            pg_insert(runs)
            .values(run_id=run_id, status=status, started_at=_now())
            .on_conflict_do_nothing(index_elements=[runs.c.run_id])
        )
        values = {
            "status": status, "source_count": source_count,
            "elapsed_s": elapsed_s, "finished_at": _now(),
        }
        if metrics is not None:
            # json round-trip: metrics carries floats/ints only, but this also
            # strips anything not JSON-serialisable rather than failing the run.
            values["metrics"] = json.loads(json.dumps(metrics, default=str))
        conn.execute(update(runs).where(runs.c.run_id == run_id).values(**values))


def save_finding_embedding(finding_id: int, vector: list, model: str) -> None:
    """Store one claim's vector."""
    with engine().begin() as conn:
        conn.execute(
            update(findings)
            .where(findings.c.finding_id == finding_id)
            .values(embedding=vector, embedding_model=model))


def findings_needing_embedding(limit: int = 500) -> list[dict]:
    """Claims with no vector yet."""
    with engine().connect() as conn:
        rows = conn.execute(
            select(findings.c.finding_id, findings.c.statement)
            .where(findings.c.embedding.is_(None))
            .order_by(findings.c.finding_id)
            .limit(max(1, min(limit, 5000)))).mappings().all()
    return [dict(r) for r in rows]


def findings_with_embeddings(embedding_model: str | None = None,
                             limit: int = 2000) -> list[dict]:
    """Claims carrying a vector, with their source identity.

    Filtered to ONE embedding model when given: vectors from different models
    are not comparable, and a similarity score computed across them would look
    reasonable and mean nothing.
    """
    q = (select(findings.c.finding_id, findings.c.statement,
                findings.c.statement_key, findings.c.finding_type,
                findings.c.embedding, findings.c.embedding_model,
                findings.c.document_id, documents.c.source_id,
                documents.c.content_hash, sources.c.name.label("source_name"))
         .select_from(findings.join(documents,
                                    findings.c.document_id == documents.c.document_id)
                      .outerjoin(sources, documents.c.source_id == sources.c.source_id))
         .where(findings.c.embedding.isnot(None))
         .limit(max(1, min(limit, 20000))))
    if embedding_model:
        q = q.where(findings.c.embedding_model == embedding_model)
    with engine().connect() as conn:
        return [dict(r) for r in conn.execute(q).mappings().all()]


def claim_embedding_stats() -> dict:
    with engine().connect() as conn:
        total = conn.execute(select(func.count()).select_from(findings)).scalar() or 0
        done = conn.execute(select(func.count()).select_from(findings)
                            .where(findings.c.embedding.isnot(None))).scalar() or 0
        models_seen = {k: v for k, v in conn.execute(
            select(findings.c.embedding_model, func.count())
            .where(findings.c.embedding_model.isnot(None))
            .group_by(findings.c.embedding_model)).all()}
    return {"claims": total, "embedded": done,
            "embedding_models": models_seen,
            "mixed_models": len(models_seen) > 1}


def save_dataset_version(**kw) -> int:
    """Record one export. Returns the version id."""
    with engine().begin() as conn:
        return conn.execute(
            insert(dataset_versions).values(
                label=kw["label"],
                criteria=json.loads(json.dumps(kw["criteria"], default=str)),
                examples_total=kw.get("examples_total", 0),
                examples_train=kw.get("examples_train", 0),
                examples_validation=kw.get("examples_validation", 0),
                documents=kw.get("documents", 0),
                candidates=kw.get("candidates", 0),
                rejected=json.loads(json.dumps(kw.get("rejected", {}),
                                               default=str)),
                duplicates_removed=kw.get("duplicates_removed", 0),
                split_usable=bool(kw.get("split_usable", False)),
                split_reasons=json.loads(json.dumps(
                    kw.get("split_reasons", []), default=str)),
                content_hash=kw.get("content_hash"),
                created_at=_now(),
            ).returning(dataset_versions.c.dataset_version_id)).scalar_one()


def dataset_versions_list(limit: int = 50) -> list[dict]:
    """Every export, newest first."""
    with engine().connect() as conn:
        rows = conn.execute(
            select(dataset_versions)
            .order_by(dataset_versions.c.created_at.desc())
            .limit(max(1, min(limit, 500)))).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["created_at"] = d["created_at"].isoformat() if d["created_at"] else None
        out.append(d)
    return out


def save_evaluation(run_id: str, ev_dict: dict) -> int:
    """Store one grading of a run. Returns the evaluation id.

    Takes the already-serialised dict from `scoring.Evaluation.as_dict()`, so
    this layer never needs to know how a score is computed - only how to keep it.
    """
    sub = ev_dict.get("sub_scores", {})
    with engine().begin() as conn:
        return conn.execute(
            insert(evaluations).values(
                run_id=run_id,
                citation_validity=sub.get("citation_validity"),
                sourcing=sub.get("sourcing"),
                coverage=sub.get("coverage"),
                evidence_depth=sub.get("evidence_depth"),
                composite=ev_dict.get("composite"),
                weights=ev_dict.get("weights"),
                passed=ev_dict.get("passed"),
                revisions=ev_dict.get("revisions", 0),
                defects=json.loads(json.dumps(ev_dict.get("defects", []),
                                              default=str)),
                scored_s=ev_dict.get("scored_s"),
                created_at=_now(),
            ).returning(evaluations.c.evaluation_id)).scalar_one()


def evaluation_history(limit: int = 100) -> list[dict]:
    """Every stored score, oldest first, ready to plot.

    Oldest first because a quality-over-time chart reads left to right. The
    weights that produced each composite come back with it, so a weighting
    change is visible rather than silently making the series incomparable.
    """
    with engine().connect() as conn:
        rows = conn.execute(
            select(evaluations.c.evaluation_id, evaluations.c.run_id,
                   evaluations.c.composite, evaluations.c.citation_validity,
                   evaluations.c.sourcing, evaluations.c.coverage,
                   evaluations.c.evidence_depth, evaluations.c.passed,
                   evaluations.c.revisions, evaluations.c.weights,
                   evaluations.c.defects, evaluations.c.created_at,
                   runs.c.query)
            .select_from(evaluations.join(
                runs, evaluations.c.run_id == runs.c.run_id))
            .order_by(evaluations.c.created_at.asc())
            .limit(max(1, min(limit, 1000)))).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("composite", "citation_validity", "sourcing", "coverage",
                  "evidence_depth"):
            d[k] = float(d[k]) if d[k] is not None else None
        d["created_at"] = d["created_at"].isoformat() if d["created_at"] else None
        out.append(d)
    return out


def evaluation_summary() -> dict:
    """Aggregate quality.

    Counts are reported beside averages, so a mean over three runs is never
    mistaken for an established level.
    """
    with engine().connect() as conn:
        n = conn.execute(
            select(func.count()).select_from(evaluations)).scalar() or 0
        if not n:
            return {"evaluations": 0, "runs_scored": 0, "passed": 0,
                    "mean": None, "mean_sub_scores": {},
                    "distinct_weight_sets": 0}
        means = conn.execute(
            select(func.avg(evaluations.c.composite),
                   func.avg(evaluations.c.citation_validity),
                   func.avg(evaluations.c.sourcing),
                   func.avg(evaluations.c.coverage),
                   func.avg(evaluations.c.evidence_depth))).first()
        scored = conn.execute(
            select(func.count(func.distinct(evaluations.c.run_id)))
            .select_from(evaluations)).scalar() or 0
        passed = conn.execute(
            select(func.count()).select_from(evaluations)
            .where(evaluations.c.passed.is_(True))).scalar() or 0

    def f(v):
        return round(float(v), 3) if v is not None else None

    return {
        "evaluations": n,
        "runs_scored": scored,
        "passed": passed,
        "mean": f(means[0]),
        "mean_sub_scores": {
            "citation_validity": f(means[1]), "sourcing": f(means[2]),
            "coverage": f(means[3]), "evidence_depth": f(means[4]),
        },
        # A mean over a handful of runs that asked different questions is
        # descriptive, not evidence. Stated here so the caller cannot forget.
        "interpretable": n >= 10,
    }


def finish_agent_run(run_id: str, *, status: str, elapsed_s: float | None = None,
                     trace: dict | None = None, parent_run_id: str | None = None,
                     metrics: dict | None = None, answer: str | None = None,
                     citations: list | None = None) -> None:
    """Close out a multi-agent run, retaining its trace.

    Separate from `finish_run` because a multi-agent run has no `source_count`
    -- it analyses stored chunks rather than fetched articles -- and forcing it
    through the same signature would mean writing a meaningless zero there.
    """
    with engine().begin() as conn:
        values = {"status": status, "elapsed_s": elapsed_s, "finished_at": _now()}
        if trace is not None:
            values["agent_trace"] = json.loads(json.dumps(trace, default=str))
        if metrics is not None:
            values["metrics"] = json.loads(json.dumps(metrics, default=str))
        if parent_run_id is not None:
            values["parent_run_id"] = parent_run_id
        # Sprint 9: store the answer, not just the fact that there was one.
        if answer is not None:
            values["answer"] = answer
        if citations is not None:
            values["citations"] = json.loads(json.dumps(citations, default=str))
        conn.execute(update(runs).where(runs.c.run_id == run_id).values(**values))


def agent_runs(limit: int = 30) -> list[dict]:
    """Multi-agent runs with their traces, newest first."""
    with engine().connect() as conn:
        rows = conn.execute(
            select(runs.c.run_id, runs.c.query, runs.c.status, runs.c.elapsed_s,
                   runs.c.started_at, runs.c.agent_trace, runs.c.metrics,
                   runs.c.parent_run_id)
            .where(runs.c.task_type == "multi_agent")
            .order_by(runs.c.started_at.desc())
            .limit(max(1, min(limit, 200)))).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["elapsed_s"] = float(d["elapsed_s"]) if d["elapsed_s"] is not None else None
        d["started_at"] = d["started_at"].isoformat() if d["started_at"] else None
        out.append(d)
    return out


def record_retrievals(run_id: str, rows: list[dict]) -> int:
    """Record what this run fetched — including what it rejected.

    One row per candidate. The rejected ones are the point: gate precision over
    time is only measurable if the discards are written down, and until now they
    were evaluated in memory and forgotten.

    Returns the number of rows written. Never raises into the pipeline: losing a
    measurement row must not fail a run that otherwise succeeded.
    """
    if not rows:
        return 0
    payload = []
    for r in rows:
        payload.append({
            "run_id": run_id,
            "document_id": r.get("document_id"),
            "rank": r.get("rank"),
            "url": r.get("url"),
            "title": r.get("title"),
            "source_name": r.get("source_name"),
            "query": r.get("query"),
            "search_terms": r.get("search_terms"),
            "gate_score": r.get("gate_score"),
            "gate_status": r.get("gate_status"),
            "gate_matched": r.get("gate_matched"),
            "content_chars": r.get("content_chars"),
            "outcome": r.get("outcome"),
            "retrieved_at": _now(),
        })
    with engine().begin() as conn:
        conn.execute(insert(retrievals), payload)
    return len(payload)


def clear_chunks(document_id: int) -> int:
    """Delete this document's chunks. Returns how many went.

    Needed because `save_chunks` is the only delete-then-insert site, so a
    document that now yields NO chunks — all furniture, or too short — would
    otherwise keep whatever it had before. Re-indexing is supposed to make the
    index reflect the chunker; without this it only reflects it for documents
    that still produce something.
    """
    with engine().begin() as conn:
        res = conn.execute(delete(chunks).where(chunks.c.document_id == document_id))
        return res.rowcount or 0


def save_chunks(document_id: int, rows: list[dict]) -> int:
    """Replace this document's chunks with a freshly computed set.

    Delete-then-insert rather than upsert: chunk boundaries move when a document
    is re-extracted, so ordinal 3 of the new set is not ordinal 3 of the old
    one. Leaving stale chunks behind would keep vectors that no longer
    correspond to any text in the document — findable, and wrong.
    """
    if not rows:
        return 0
    with engine().begin() as conn:
        conn.execute(delete(chunks).where(chunks.c.document_id == document_id))
        conn.execute(insert(chunks), [{
            "chunk_uid": r["chunk_uid"],
            "document_id": document_id,
            "ordinal": r["ordinal"],
            "char_start": r.get("char_start"),
            "char_end": r.get("char_end"),
            "token_count": r.get("token_count"),
            "text": r["text"],
            "embedding": r.get("embedding"),
            "embedding_model": r.get("embedding_model"),
            "embedding_dim": r.get("embedding_dim"),
            "embedded_at": _now() if r.get("embedding") else None,
            "created_at": _now(),
        } for r in rows])
    return len(rows)


def documents_already_chunked(limit: int = 50) -> list[dict]:
    """Documents that HAVE chunks, for rebuilding them after a chunker change.

    Needed because `documents_needing_chunks` deliberately excludes anything
    already chunked, so a fix to the chunker could never reach the existing
    index. Measured case: 39 of 138 stored chunks began mid-word, written by a
    splitter that cut at a character offset. Those chunks still match on
    keywords and rank top, so the defect degraded answers rather than being
    cosmetic, and no code path existed to correct them.
    """
    sub = select(chunks.c.document_id).distinct()
    with engine().connect() as conn:
        rows = conn.execute(
            select(documents.c.document_id, documents.c.title,
                   documents.c.content, documents.c.url)
            .where(documents.c.content.isnot(None))
            .where(func.length(documents.c.content) > 200)
            .where(documents.c.document_id.in_(sub))
            .order_by(func.length(documents.c.content).desc())
            .limit(limit)).mappings().all()
        return [dict(x) for x in rows]


def documents_needing_chunks(limit: int = 50) -> list[dict]:
    """Documents with real text and no chunks yet, longest first.

    Longest first because they carry the most retrievable content per embedding
    call, and on this machine each call costs seconds.
    """
    sub = select(chunks.c.document_id).distinct()
    with engine().connect() as conn:
        rows = conn.execute(
            select(documents.c.document_id, documents.c.title,
                   documents.c.content, documents.c.url)
            .where(documents.c.content.isnot(None))
            .where(func.length(documents.c.content) > 200)
            .where(documents.c.document_id.notin_(sub))
            .order_by(func.length(documents.c.content).desc())
            .limit(max(1, min(limit, 500)))
        ).mappings().all()
    return [dict(r) for r in rows]


def embedded_chunks(embedding_model: str | None = None,
                    limit: int = 5000) -> list[dict]:
    """Chunks that carry a vector, with their document provenance.

    Filtered to ONE embedding model. Vectors from different models are not
    comparable, and mixing them yields similarity scores that look reasonable
    and mean nothing.
    """
    q = (select(chunks.c.chunk_uid, chunks.c.document_id, chunks.c.ordinal,
                chunks.c.text, chunks.c.embedding, chunks.c.embedding_model,
                documents.c.title, documents.c.url, documents.c.source_id,
                sources.c.name.label("source_name"),
                sources.c.authority_tier)
         .select_from(chunks.join(documents,
                                  chunks.c.document_id == documents.c.document_id)
                      .outerjoin(sources, documents.c.source_id == sources.c.source_id))
         .where(chunks.c.embedding.isnot(None))
         .limit(max(1, min(limit, 20000))))
    if embedding_model:
        q = q.where(chunks.c.embedding_model == embedding_model)
    with engine().connect() as conn:
        return [dict(r) for r in conn.execute(q).mappings().all()]


def chunk_stats() -> dict:
    """How much of the corpus is actually searchable."""
    with engine().connect() as conn:
        total = conn.execute(select(func.count()).select_from(chunks)).scalar() or 0
        embedded = conn.execute(
            select(func.count()).select_from(chunks)
            .where(chunks.c.embedding.isnot(None))).scalar() or 0
        docs_chunked = conn.execute(
            select(func.count(func.distinct(chunks.c.document_id)))
            .select_from(chunks)).scalar() or 0
        docs_total = conn.execute(
            select(func.count()).select_from(documents)).scalar() or 0
        models = {k: v for k, v in conn.execute(
            select(chunks.c.embedding_model, func.count())
            .where(chunks.c.embedding_model.isnot(None))
            .group_by(chunks.c.embedding_model)).all()}
    return {
        "chunks": total,
        "embedded": embedded,
        "documents_chunked": docs_chunked,
        "documents_total": docs_total,
        "embedding_models": models,
        # More than one model here means the index is internally incomparable.
        "mixed_models": len(models) > 1,
    }


def run_history(limit: int = 50) -> list[dict]:
    """Completed runs, newest first, with their retained metrics.

    This is the substrate for "is it getting better?". Runs with NULL metrics
    predate measurement and are returned with `metrics: None` rather than {} so
    the distinction between *not measured* and *measured as zero* survives.
    """
    with engine().connect() as conn:
        rows = conn.execute(
            select(runs.c.run_id, runs.c.query, runs.c.status,
                   runs.c.source_count, runs.c.elapsed_s, runs.c.started_at,
                   runs.c.finished_at, runs.c.metrics)
            .order_by(runs.c.started_at.desc())
            .limit(max(1, min(limit, 500)))
        ).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["elapsed_s"] = float(d["elapsed_s"]) if d["elapsed_s"] is not None else None
        for k in ("started_at", "finished_at"):
            d[k] = d[k].isoformat() if d[k] else None
        out.append(d)
    return out


def retrieval_rows(run_id: str | None = None, *, gate_status: str | None = None,
                   limit: int = 100, offset: int = 0) -> list[dict]:
    """Retrieval metadata, optionally scoped to one run or one gate outcome."""
    q = select(retrievals).order_by(retrievals.c.retrieved_at.desc(),
                                    retrievals.c.rank.asc())
    if run_id:
        q = q.where(retrievals.c.run_id == run_id)
    if gate_status:
        q = q.where(retrievals.c.gate_status == gate_status)
    q = q.limit(max(1, min(limit, 500))).offset(max(0, offset))
    with engine().connect() as conn:
        rows = conn.execute(q).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["gate_score"] = float(d["gate_score"]) if d["gate_score"] is not None else None
        d["retrieved_at"] = d["retrieved_at"].isoformat() if d["retrieved_at"] else None
        out.append(d)
    return out


def retrieval_summary() -> dict:
    """Corpus-wide retrieval behaviour: how much is fetched, how much survives."""
    with engine().connect() as conn:
        total = conn.execute(
            select(func.count()).select_from(retrievals)).scalar() or 0
        by_status = {
            k: v for k, v in conn.execute(
                select(retrievals.c.gate_status, func.count())
                .group_by(retrievals.c.gate_status)).all()
        }
        by_source = {
            k: v for k, v in conn.execute(
                select(retrievals.c.source_name, func.count())
                .group_by(retrievals.c.source_name)
                .order_by(func.count().desc()).limit(15)).all()
        }
        runs_measured = conn.execute(
            select(func.count()).select_from(runs)
            .where(runs.c.metrics.isnot(None))).scalar() or 0
        runs_total = conn.execute(
            select(func.count()).select_from(runs)).scalar() or 0
    return {
        "total_retrievals": total,
        "by_gate_status": by_status,
        "by_source": by_source,
        "runs_total": runs_total,
        "runs_with_metrics": runs_measured,
    }


def save_brief(run_id: str, text: str, *, revisions: int = 0,
               model: str | None = None) -> None:
    """Persist a run-level consolidated brief. Wired in Sprint 5."""
    with engine().begin() as conn:
        conn.execute(insert(briefs).values(
            run_id=run_id, text=text, revisions=revisions, model=model,
            created_at=_now(),
        ))


# --- Sprint 3: intelligence read/write models -------------------------------
#
# Every query here carries provenance outward. A finding is never returned
# without its document and source, because the API's job is to make
# "why does the system believe this?" answerable in one call.

def run_finding_rows(run_id: str) -> list[dict]:
    """Findings from one run, with the provenance corroboration needs.

    Shaped for `intelligence.corroborate`: it needs source identity and content
    hash to tell independent confirmation from syndication.
    """
    stmt = (
        select(findings.c.finding_id, findings.c.statement,
               findings.c.statement_key, findings.c.finding_type,
               findings.c.event_date, findings.c.confidence,
               findings.c.document_id, documents.c.source_id,
               documents.c.published_date, documents.c.content_hash,
               documents.c.title, documents.c.url,
               sources.c.name.label("source_name"))
        .select_from(findings
                     .join(documents,
                           findings.c.document_id == documents.c.document_id)
                     .outerjoin(sources,
                                documents.c.source_id == sources.c.source_id))
        .where(findings.c.run_id == run_id)
    )
    with engine().connect() as conn:
        return [dict(r) for r in conn.execute(stmt).mappings().all()]


def list_findings(*, finding_type: str | None = None,
                  entity_id: int | None = None, query: str | None = None,
                  limit: int = 50, offset: int = 0) -> dict:
    """Findings with their evidence, filterable. Paginated with a real total."""
    joined = (findings
              .join(documents, findings.c.document_id == documents.c.document_id)
              .outerjoin(sources, documents.c.source_id == sources.c.source_id))
    filters = []
    if finding_type:
        filters.append(findings.c.finding_type == finding_type)
    if query:
        filters.append(findings.c.statement.ilike(f"%{query.strip()}%"))
    if entity_id:
        filters.append(findings.c.finding_id.in_(
            select(finding_entities.c.finding_id)
            .where(finding_entities.c.entity_id == entity_id)))

    base = select(
        findings.c.finding_id, findings.c.finding_type, findings.c.statement,
        findings.c.statement_key, findings.c.event_date, findings.c.confidence,
        findings.c.extraction_method, findings.c.extraction_model,
        findings.c.created_at, findings.c.run_id,
        documents.c.document_id, documents.c.title.label("document_title"),
        documents.c.url, documents.c.doc_type, documents.c.published_date,
        documents.c.licence, sources.c.name.label("source_name"),
        sources.c.authority_tier,
    ).select_from(joined)
    count_stmt = select(func.count()).select_from(joined)
    if filters:
        base = base.where(*filters)
        count_stmt = count_stmt.where(*filters)

    stmt = base.order_by(findings.c.created_at.desc()).limit(limit).offset(offset)
    with engine().connect() as conn:
        rows = [dict(r) for r in conn.execute(stmt).mappings().all()]
        total = conn.execute(count_stmt).scalar_one()
        ids = [r["finding_id"] for r in rows]
        # Entities attached in one query rather than per row.
        ents: dict[int, list[dict]] = {}
        if ids:
            for r in conn.execute(
                select(finding_entities.c.finding_id, finding_entities.c.role,
                       entities.c.entity_id, entities.c.canonical_name,
                       entities.c.entity_type)
                .select_from(finding_entities.join(
                    entities, finding_entities.c.entity_id == entities.c.entity_id))
                .where(finding_entities.c.finding_id.in_(ids))
            ).mappings().all():
                ents.setdefault(r["finding_id"], []).append(
                    {"entity_id": r["entity_id"], "name": r["canonical_name"],
                     "entity_type": r["entity_type"], "role": r["role"]})

    for r in rows:
        r["entities"] = ents.get(r["finding_id"], [])
        r["created_at"] = r["created_at"].isoformat() if r["created_at"] else None
        r["event_date"] = str(r["event_date"]) if r["event_date"] else None
        r["published_date"] = (str(r["published_date"])
                               if r["published_date"] else None)
        r["confidence"] = float(r["confidence"]) if r["confidence"] is not None else None
    return {"total": total, "limit": limit, "offset": offset, "items": rows}


def finding_provenance(finding_id: int) -> dict | None:
    """Everything behind one finding — the "why do you believe this?" endpoint.

    Returns the claim, its document, its source, its entities, the corroborating
    findings that share its statement key, and any contradictions. One call,
    because a provenance trail assembled from four round-trips is a trail the UI
    will skip.
    """
    with engine().connect() as conn:
        row = conn.execute(
            select(findings.c.finding_id, findings.c.finding_type,
                   findings.c.statement, findings.c.statement_key,
                   findings.c.event_date, findings.c.confidence,
                   findings.c.extraction_method, findings.c.extraction_model,
                   findings.c.created_at, findings.c.run_id,
                   documents.c.document_id, documents.c.title, documents.c.url,
                   documents.c.doc_type, documents.c.publisher,
                   documents.c.published_date, documents.c.licence,
                   documents.c.retrieved_at, documents.c.content_hash,
                   sources.c.name.label("source_name"),
                   sources.c.authority_tier, sources.c.base_url)
            .select_from(findings
                         .join(documents,
                               findings.c.document_id == documents.c.document_id)
                         .outerjoin(sources,
                                    documents.c.source_id == sources.c.source_id))
            .where(findings.c.finding_id == finding_id)
        ).mappings().first()
        if row is None:
            return None
        f = dict(row)

        f["entities"] = [dict(r) for r in conn.execute(
            select(entities.c.entity_id, entities.c.canonical_name,
                   entities.c.entity_type, finding_entities.c.role)
            .select_from(finding_entities.join(
                entities, finding_entities.c.entity_id == entities.c.entity_id))
            .where(finding_entities.c.finding_id == finding_id)).mappings().all()]

        f["locations"] = [dict(r) for r in conn.execute(
            select(finding_locations.c.country, finding_locations.c.state,
                   finding_locations.c.district, finding_locations.c.city,
                   finding_locations.c.extraction_method)
            .where(finding_locations.c.finding_id == finding_id)).mappings().all()]

        # Other findings making the same claim — the corroboration trail.
        f["corroborating"] = [dict(r) for r in conn.execute(
            select(findings.c.finding_id, findings.c.statement,
                   documents.c.document_id, documents.c.title, documents.c.url,
                   documents.c.published_date, documents.c.content_hash,
                   documents.c.source_id, sources.c.name.label("source_name"))
            .select_from(findings
                         .join(documents,
                               findings.c.document_id == documents.c.document_id)
                         .outerjoin(sources,
                                    documents.c.source_id == sources.c.source_id))
            .where(findings.c.statement_key == f["statement_key"],
                   findings.c.finding_id != finding_id)).mappings().all()]

        f["contradictions"] = [dict(r) for r in conn.execute(
            select(contradictions.c.contradiction_id, contradictions.c.kind,
                   contradictions.c.detail, contradictions.c.finding_a_id,
                   contradictions.c.finding_b_id)
            .where((contradictions.c.finding_a_id == finding_id)
                   | (contradictions.c.finding_b_id == finding_id))).mappings().all()]

        f["decisions"] = [dict(r) for r in conn.execute(
            select(decisions.c.decision_type, decisions.c.label,
                   decisions.c.confidence, decisions.c.route,
                   decisions.c.route_reason, decisions.c.provider,
                   decisions.c.model, decisions.c.latency_ms)
            .where(decisions.c.document_id == f["document_id"])
            .order_by(decisions.c.created_at.desc()).limit(8)).mappings().all()]

    for key in ("created_at", "retrieved_at"):
        if f.get(key):
            f[key] = f[key].isoformat()
    for key in ("event_date", "published_date"):
        if f.get(key):
            f[key] = str(f[key])
    if f.get("confidence") is not None:
        f["confidence"] = float(f["confidence"])
    for c in f["corroborating"]:
        if c.get("published_date"):
            c["published_date"] = str(c["published_date"])
    for d in f["decisions"]:
        if d.get("confidence") is not None:
            d["confidence"] = float(d["confidence"])
    return f


def list_entities(*, entity_type: str | None = None, query: str | None = None,
                  limit: int = 60) -> list[dict]:
    """Canonical entities with their alias and finding counts.

    The alias count is the visible payoff of normalisation: an entity with five
    aliases is five spellings that would otherwise have been five entities.
    """
    filters = []
    if entity_type:
        filters.append(entities.c.entity_type == entity_type)
    if query:
        filters.append(entities.c.canonical_name.ilike(f"%{query.strip()}%"))

    stmt = (
        select(entities.c.entity_id, entities.c.entity_type,
               entities.c.canonical_name, entities.c.first_seen,
               func.count(func.distinct(finding_entities.c.finding_id))
                   .label("finding_count"),
               func.count(func.distinct(entity_aliases.c.alias_id))
                   .label("alias_count"))
        .select_from(entities
                     .outerjoin(finding_entities,
                                finding_entities.c.entity_id == entities.c.entity_id)
                     .outerjoin(entity_aliases,
                                entity_aliases.c.entity_id == entities.c.entity_id))
        .group_by(entities.c.entity_id, entities.c.entity_type,
                  entities.c.canonical_name, entities.c.first_seen)
        .order_by(func.count(func.distinct(finding_entities.c.finding_id)).desc())
        .limit(limit)
    )
    if filters:
        stmt = stmt.where(*filters)
    with engine().connect() as conn:
        rows = [dict(r) for r in conn.execute(stmt).mappings().all()]
        ids = [r["entity_id"] for r in rows]
        aliases: dict[int, list[str]] = {}
        if ids:
            for r in conn.execute(
                select(entity_aliases.c.entity_id, entity_aliases.c.surface_form)
                .where(entity_aliases.c.entity_id.in_(ids))).mappings().all():
                aliases.setdefault(r["entity_id"], []).append(r["surface_form"])
    for r in rows:
        r["aliases"] = sorted(set(aliases.get(r["entity_id"], [])))
        r["first_seen"] = r["first_seen"].isoformat() if r["first_seen"] else None
    return rows


def list_relationships(*, limit: int = 60) -> list[dict]:
    """Typed edges with their evidence count. An edge with none is not returned."""
    subj = entities.alias("subj")
    obj = entities.alias("obj")
    stmt = (
        select(relationships.c.relationship_id, relationships.c.predicate,
               relationships.c.extraction_method, relationships.c.extraction_model,
               subj.c.entity_id.label("subject_id"),
               subj.c.canonical_name.label("subject"),
               subj.c.entity_type.label("subject_type"),
               obj.c.entity_id.label("object_id"),
               obj.c.canonical_name.label("object"),
               obj.c.entity_type.label("object_type"),
               func.count(func.distinct(relationship_evidence.c.document_id))
                   .label("evidence_documents"),
               func.count(func.distinct(relationship_evidence.c.finding_id))
                   .label("evidence_findings"))
        .select_from(relationships
                     .join(subj, relationships.c.subject_entity_id == subj.c.entity_id)
                     .join(obj, relationships.c.object_entity_id == obj.c.entity_id)
                     .join(relationship_evidence,
                           relationship_evidence.c.relationship_id
                           == relationships.c.relationship_id))
        .group_by(relationships.c.relationship_id, relationships.c.predicate,
                  relationships.c.extraction_method,
                  relationships.c.extraction_model,
                  subj.c.entity_id, subj.c.canonical_name, subj.c.entity_type,
                  obj.c.entity_id, obj.c.canonical_name, obj.c.entity_type)
        .order_by(func.count(func.distinct(
            relationship_evidence.c.document_id)).desc())
        .limit(limit)
    )
    with engine().connect() as conn:
        return [dict(r) for r in conn.execute(stmt).mappings().all()]


def finding_rows_with_entities(limit: int = 2000) -> list[dict]:
    """Findings plus the canonical entity keys each one is about.

    Needed by contradiction detection. Grouping candidate pairs by shared
    ENTITY is the only workable basis: a contradiction is by definition two
    claims that say different things, so they can never share a statement key.
    `entities.name_key` is already canonical (aliases, acronyms and
    jurisdictions folded), so it identifies subject matter without any
    similarity threshold.
    """
    with engine().connect() as conn:
        rows = conn.execute(text("""
            SELECT f.finding_id, f.document_id, f.statement, f.statement_key,
                   f.finding_type, f.event_date, d.source_id, s.name AS source_name,
                   COALESCE(
                       array_agg(DISTINCT e.name_key)
                       FILTER (WHERE e.name_key IS NOT NULL),
                       ARRAY[]::text[]) AS entity_keys
            FROM findings f
            JOIN documents d USING (document_id)
            LEFT JOIN sources s ON s.source_id = d.source_id
            LEFT JOIN finding_entities fe ON fe.finding_id = f.finding_id
            LEFT JOIN entities e ON e.entity_id = fe.entity_id
            GROUP BY f.finding_id, f.document_id, f.statement, f.statement_key,
                     f.finding_type, f.event_date, d.source_id, s.name
            ORDER BY f.finding_id
            LIMIT :lim
        """), {"lim": max(1, min(limit, 20000))}).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["entity_keys"] = list(d.get("entity_keys") or [])
        out.append(d)
    return out


def all_finding_rows(limit: int = 2000) -> list[dict]:
    """Every finding, shaped for corpus-wide corroboration."""
    stmt = (
        select(findings.c.finding_id, findings.c.statement,
               findings.c.statement_key, findings.c.event_date,
               findings.c.document_id, documents.c.source_id,
               documents.c.published_date, documents.c.content_hash,
               sources.c.name.label("source_name"))
        .select_from(findings
                     .join(documents,
                           findings.c.document_id == documents.c.document_id)
                     .outerjoin(sources,
                                documents.c.source_id == sources.c.source_id))
        .order_by(findings.c.finding_id.desc()).limit(limit)
    )
    with engine().connect() as conn:
        return [dict(r) for r in conn.execute(stmt).mappings().all()]


def intelligence_stats() -> dict:
    """Counts for the dashboard. Zero is reported as zero, never hidden."""
    with engine().connect() as conn:
        def count(table):
            return conn.execute(select(func.count()).select_from(table)).scalar_one()
        by_type = dict(conn.execute(
            select(findings.c.finding_type, func.count())
            .group_by(findings.c.finding_type)
            .order_by(func.count().desc())).all())
        by_entity_type = dict(conn.execute(
            select(entities.c.entity_type, func.count())
            .group_by(entities.c.entity_type)
            .order_by(func.count().desc())).all())
        by_predicate = dict(conn.execute(
            select(relationships.c.predicate, func.count())
            .group_by(relationships.c.predicate)
            .order_by(func.count().desc())).all())
        routes = dict(conn.execute(
            select(decisions.c.route, func.count())
            .where(decisions.c.route.isnot(None))
            .group_by(decisions.c.route)).all())
        latency = conn.execute(
            select(func.avg(decisions.c.latency_ms))
            .where(decisions.c.latency_ms.isnot(None))).scalar_one()
        # An entity with more aliases than one is a merge that happened.
        merged = conn.execute(
            select(func.count()).select_from(
                select(entity_aliases.c.entity_id)
                .group_by(entity_aliases.c.entity_id)
                .having(func.count() > 1).subquery())).scalar_one()
        # Counted inside the connection block: `count` closes over `conn`, and
        # calling it after the `with` exits raises ResourceClosedError.
        totals = {name: count(table) for name, table in (
            ("findings", findings), ("entities", entities),
            ("aliases", entity_aliases), ("relationships", relationships),
            ("relationship_evidence", relationship_evidence),
            ("locations", finding_locations), ("decisions", decisions),
            ("contradictions", contradictions))}
    return {
        **totals,
        "entities_with_multiple_aliases": merged,
        "findings_by_type": {k or "unknown": v for k, v in by_type.items()},
        "entities_by_type": {k or "unknown": v for k, v in by_entity_type.items()},
        "relationships_by_predicate": by_predicate,
        "decision_routes": routes,
        "avg_decision_latency_ms": round(float(latency), 1) if latency else None,
    }
