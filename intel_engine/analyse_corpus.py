"""Extract structured claims from documents already in the store.

    venv\\Scripts\\python.exe -m analyse_corpus --dry-run
    venv\\Scripts\\python.exe -m analyse_corpus --limit 20

WHY THIS EXISTS — A GAP THE ARCHITECTURE HAD

`ingest.py` grows what is SEARCHABLE: it fetches documents and stores them, and
`index_corpus.py` makes them findable. Neither produces a single structured
claim. Claims came only from `/api/run`, which **fetches from the web** — so
there was no way at all to analyse a document already sitting in the store.

That gap was invisible until the dataset export stayed at 3 examples while the
corpus grew from 42 documents to 74. Training examples are built from claims;
claims needed runs; runs needed the web. 74 documents were indexed and 5 had
ever been analysed.

WHY THIS IS MUCH CHEAPER THAN A FULL RUN

`/api/run` costs roughly 150 seconds per document because it does four or five
model passes: research notes, a written brief, a critic reviewing that brief,
a vision pass over the lead image, and extraction.

Only the last of those produces claims. This script does that one — a single
`extract_from_document` call, measured at roughly 45 seconds per document. The
analysis prose is genuinely useful for a human reading one source, and it is
irrelevant to building a knowledge base, so it is not computed here.

HONESTY ABOUT WHAT IT REPORTS

Validation rejections are reported per document and in the total. A run where
most proposals fail validation is a **broken prompt**, not a thin corpus, and
those two look identical if you only count the claims that survived.

Interruptible: each document commits on its own, so stopping half way leaves
fewer claims, never a corrupt state.
"""
from __future__ import annotations

import argparse
import sys
import time
import uuid

from sqlalchemy import text

import intelligence
import storage as store
from storage.db import engine

# Matches the run path's floor. A document below it was fetched but not read,
# and extracting from it teaches the model nothing while costing a full call.
MIN_CHARS = 400


def pending(limit: int = 20) -> list[dict]:
    """Documents with usable text and no claims yet, most substantial first.

    Longest first because a longer document yields more claims per model call,
    and on this machine each call costs ~45 seconds.
    """
    with engine().connect() as conn:
        rows = conn.execute(text("""
            SELECT d.document_id, d.title, d.content, d.publisher,
                   s.name AS source_name, length(d.content) AS chars
            FROM documents d
            LEFT JOIN sources s ON s.source_id = d.source_id
            WHERE d.content IS NOT NULL
              AND length(d.content) >= :floor
              AND NOT EXISTS (
                  SELECT 1 FROM findings f WHERE f.document_id = d.document_id)
            ORDER BY length(d.content) DESC
            LIMIT :lim
        """), {"floor": MIN_CHARS, "lim": max(1, min(limit, 500))}).mappings().all()
    return [dict(r) for r in rows]


def survey() -> dict:
    with engine().connect() as conn:
        q = lambda s: conn.execute(text(s)).scalar() or 0          # noqa: E731
        return {
            "documents": q("SELECT count(*) FROM documents"),
            "usable": q(f"SELECT count(*) FROM documents WHERE content IS NOT NULL "
                        f"AND length(content) >= {MIN_CHARS}"),
            "analysed": q("SELECT count(DISTINCT document_id) FROM findings"),
            "claims": q("SELECT count(*) FROM findings"),
            "entities": q("SELECT count(*) FROM entities"),
        }


def analyse_one(doc: dict, run_id: str) -> dict:
    """One document: extract, validate, persist. Never raises."""
    t0 = time.perf_counter()
    try:
        result, report, model = intelligence.extract_from_document(
            title=doc.get("title") or "",
            source=doc.get("source_name") or doc.get("publisher") or "",
            text=doc.get("content") or "")
    except Exception as exc:                                       # noqa: BLE001
        return {"document_id": doc["document_id"], "error": f"{type(exc).__name__}: {exc}",
                "elapsed_s": round(time.perf_counter() - t0, 1),
                "proposed": 0, "accepted": 0, "written": 0}

    try:
        persisted = intelligence.persist_extraction(
            result, document_id=doc["document_id"], run_id=run_id,
            extraction_model=model)
        written = persisted.findings_written
        entities = persisted.entities_created
        rels = persisted.relationships_written
    except Exception as exc:                                       # noqa: BLE001
        return {"document_id": doc["document_id"],
                "error": f"persist failed: {type(exc).__name__}: {exc}",
                "elapsed_s": round(time.perf_counter() - t0, 1),
                "proposed": report.proposed_findings,
                "accepted": report.accepted_findings, "written": 0}

    return {
        "document_id": doc["document_id"],
        "title": (doc.get("title") or "")[:52],
        "chars": doc.get("chars"),
        "proposed": report.proposed_findings,
        "accepted": report.accepted_findings,
        "rejected": report.proposed_findings - report.accepted_findings,
        "written": written,
        "entities_created": entities,
        "relationships": rels,
        "model": model,
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "error": None,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=20,
                    help="how many un-analysed documents to process")
    ap.add_argument("--dry-run", action="store_true",
                    help="list what would be analysed, call no model")
    args = ap.parse_args(argv)

    before = survey()
    print(f"corpus        : {before['documents']} documents, "
          f"{before['usable']} with usable text")
    print(f"already done  : {before['analysed']} analysed, "
          f"{before['claims']} claims, {before['entities']} entities")

    todo = pending(args.limit)
    if not todo:
        print("\nNothing to do — every usable document already has claims.")
        return 0

    print(f"\n{len(todo)} document(s) to analyse "
          f"(~45s each, roughly {len(todo) * 45 // 60} min)\n")

    if args.dry_run:
        for d in todo:
            print(f"  {d['chars']:>6} chars  {(d['title'] or '')[:58]}")
        print("\n(dry run — no model called, nothing written)")
        return 0

    run_id = "batch" + uuid.uuid4().hex[:7]
    try:
        store.begin_run(run_id, query="batch claim extraction over stored corpus",
                        task_type="batch_extraction")
    except Exception:
        pass

    t0 = time.perf_counter()
    totals = {"proposed": 0, "accepted": 0, "written": 0, "entities": 0,
              "relationships": 0, "failed": 0}

    for i, doc in enumerate(todo, 1):
        r = analyse_one(doc, run_id)
        if r.get("error"):
            totals["failed"] += 1
            print(f"  [{i}/{len(todo)}] FAILED  {r['error'][:70]}", flush=True)
            continue
        totals["proposed"] += r["proposed"]
        totals["accepted"] += r["accepted"]
        totals["written"] += r["written"]
        totals["entities"] += r["entities_created"]
        totals["relationships"] += r["relationships"]
        print(f"  [{i}/{len(todo)}] {r['elapsed_s']:>5}s  "
              f"proposed {r['proposed']:>2} accepted {r['accepted']:>2} "
              f"written {r['written']:>2}  {r['title']}", flush=True)

    elapsed = time.perf_counter() - t0
    after = survey()

    try:
        store.finish_run(run_id, status="done", source_count=len(todo),
                         elapsed_s=round(elapsed, 1),
                         metrics={"documents": len(todo), **totals})
    except Exception:
        pass

    print(f"\nanalysed {len(todo)} documents in {elapsed / 60:.1f} min")
    print(f"  claims proposed : {totals['proposed']}")
    print(f"  claims accepted : {totals['accepted']}")
    print(f"  claims written  : {totals['written']}")
    print(f"  entities created: {totals['entities']}")
    print(f"  relationships   : {totals['relationships']}")
    print(f"  documents failed: {totals['failed']}")

    rejected = totals["proposed"] - totals["accepted"]
    if totals["proposed"] and rejected / totals["proposed"] > 0.5:
        print(f"\nWARNING: {rejected} of {totals['proposed']} proposals failed "
              f"validation.")
        print("That is a PROMPT problem, not a corpus problem — a thin corpus and")
        print("a broken prompt both produce few claims, and only this ratio tells")
        print("them apart. Check intelligence/schemas.py rejection reasons.")

    print(f"\ncorpus now: {after['analysed']} of {after['usable']} usable "
          f"documents analysed · {after['claims']} claims · "
          f"{after['entities']} entities")
    return 0


if __name__ == "__main__":
    sys.exit(main())
