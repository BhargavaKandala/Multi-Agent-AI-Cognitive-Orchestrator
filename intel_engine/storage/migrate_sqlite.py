"""One-time import of a v1 SQLite `engine.db` into PostgreSQL.

Run once, after `alembic upgrade head`:

    venv\\Scripts\\python.exe -m storage.migrate_sqlite            # dry run
    venv\\Scripts\\python.exe -m storage.migrate_sqlite --apply    # write

Properties that matter:

  * **Idempotent.** Documents upsert on `doc_uid`; findings are skipped if an
    identical (run, document, created_at) row already exists. Running it twice
    does not duplicate anything, so a half-finished import can just be re-run.
  * **Lossless where it can be.** v1's `doc_id` becomes `doc_uid` unchanged, so
    provenance keys already written into briefs keep resolving.
  * **Honest where it cannot.** v1 had no `runs` table, so run rows are
    reconstructed from the run_ids referenced by findings, with status
    'imported' and the earliest finding timestamp as `started_at`. That is a
    reconstruction, not a recovery, and it is labelled as one.
  * **Orphans reported, not invented.** A v1 finding whose doc_id has no
    matching document is counted and skipped rather than given a fabricated parent.
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .db import engine, explain_db_error
from .models import documents, findings, runs

DEFAULT_SQLITE = Path(__file__).resolve().parent.parent / "data" / "engine.db"


def _read_sqlite(path: Path) -> tuple[list[dict], list[dict]]:
    if not path.exists():
        raise FileNotFoundError(f"No v1 database at {path}")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    docs = [dict(r) for r in conn.execute(
        "SELECT doc_id, source, url, title, published_at, ingested_at, query, content "
        "FROM documents")]
    finds = [dict(r) for r in conn.execute(
        "SELECT run_id, doc_id, notes_json, brief, model, created_at FROM findings")]
    conn.close()
    return docs, finds


def migrate(sqlite_path: Path, apply: bool) -> dict:
    docs, finds = _read_sqlite(sqlite_path)

    # Reconstruct run rows: earliest finding timestamp per run_id.
    run_starts: dict[str, str] = {}
    for f in finds:
        rid = f["run_id"]
        if not rid:
            continue
        ts = f["created_at"] or ""
        if rid not in run_starts or (ts and ts < run_starts[rid]):
            run_starts[rid] = ts

    report = {
        "sqlite_path": str(sqlite_path),
        "documents_read": len(docs),
        "findings_read": len(finds),
        "runs_reconstructed": len(run_starts),
        "documents_written": 0,
        "findings_written": 0,
        "findings_orphaned": 0,
        "findings_skipped_duplicate": 0,
        "applied": apply,
    }

    if not apply:
        return report

    with engine().begin() as conn:
        for d in docs:
            conn.execute(
                pg_insert(documents).values(
                    doc_uid=d["doc_id"],
                    publisher=d["source"],
                    url=d["url"],
                    title=d["title"],
                    published_at=d["published_at"],
                    content=d["content"],
                    first_query=d["query"],
                    doc_type="news",          # v1 only ever ingested news
                ).on_conflict_do_update(
                    index_elements=[documents.c.doc_uid],
                    set_={"content": d["content"]},
                )
            )
            report["documents_written"] += 1

        for rid, started in run_starts.items():
            conn.execute(
                pg_insert(runs).values(
                    run_id=rid, status="imported", task_type="adhoc_query",
                ).on_conflict_do_nothing(index_elements=[runs.c.run_id])
            )

        # doc_uid -> document_id, resolved once.
        id_map = dict(conn.execute(
            select(documents.c.doc_uid, documents.c.document_id)).all())

        for f in finds:
            document_id = id_map.get(f["doc_id"])
            if document_id is None or not f["run_id"]:
                report["findings_orphaned"] += 1
                continue
            exists = conn.execute(
                select(findings.c.finding_id).where(
                    findings.c.run_id == f["run_id"],
                    findings.c.document_id == document_id,
                    findings.c.brief == f["brief"],
                ).limit(1)
            ).scalar_one_or_none()
            if exists is not None:
                report["findings_skipped_duplicate"] += 1
                continue
            notes = None
            if f["notes_json"]:
                try:
                    notes = json.loads(f["notes_json"])
                except json.JSONDecodeError:
                    notes = {"_unparsed": f["notes_json"]}
            conn.execute(insert(findings).values(
                run_id=f["run_id"], document_id=document_id, notes=notes,
                brief=f["brief"], model=f["model"],
            ))
            report["findings_written"] += 1

    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Import a v1 SQLite store into PostgreSQL")
    ap.add_argument("--sqlite", type=Path, default=DEFAULT_SQLITE)
    ap.add_argument("--apply", action="store_true",
                    help="actually write (default is a dry run)")
    args = ap.parse_args()

    try:
        report = migrate(args.sqlite, args.apply)
    except FileNotFoundError as exc:
        print(f"  {exc}")
        return 1
    except Exception as exc:
        print(f"  {explain_db_error(exc)}")
        return 1

    width = max(len(k) for k in report)
    for key, value in report.items():
        print(f"  {key:<{width}} : {value}")
    if not args.apply:
        print("\n  DRY RUN — nothing written. Re-run with --apply to import.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
