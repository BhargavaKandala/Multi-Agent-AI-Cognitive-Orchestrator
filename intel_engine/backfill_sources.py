"""ONE-OFF, ALREADY RUN. Kept as a record, not part of any routine.

This attributed the historical `/api/run` documents that predated source
registration. It has served that purpose; the ingestion path now sets
`source_id` itself, so a normal corpus never needs this.

Safe to re-run: it touches only rows where `source_id IS NULL`, and `--dry-run`
reports before writing. The one caveat worth knowing is that it attributes
every unattributed document to "News aggregate" (tier 4), which was correct for
the batch it was written for — all of them had `first_query` set and news
publishers, verified first — but would be WRONG for, say, an unattributed
government PDF. Check what is actually unattributed before running it again.

One-off: attribute historical `/api/run` documents to the news source.

WHY THIS EXISTS

The Sprint 8 analytics found 33 of 42 documents with no `source_id` at all,
defaulting to authority tier 5 — the lowest. That is not a tagging nicety: a
document with no source cannot be weighted by authority, never appears in the
source explorer, and silently drags every tier statistic downward. Every
"authority mix" figure in the dashboard was wrong because of it.

The cause was that `upsert_document` — the write path `/api/run` uses — had no
way to record a source. That is fixed going forward. This script repairs the
rows written before the fix.

WHY ATTRIBUTING THEM IS A CORRECTION AND NOT A GUESS

Checked before writing anything: every unattributed row has `first_query` set,
which only the `/api/run` path does, and that path fetches exclusively through
`pipeline.py` — the news connector. The publishers confirm it independently
(NDTV, Business Standard, India Today, The New Indian Express, Times of India).

So these documents genuinely came from the news aggregate, and recording that is
restoring a fact the schema failed to capture, not inventing one.

**Rows that do not match the pattern are left alone.** If a document has no
`first_query`, this script does not know where it came from and says so rather
than assuming. An unattributed document honestly labelled is better than a
confidently mislabelled one.

    venv\\Scripts\\python.exe -m backfill_sources --dry-run
    venv\\Scripts\\python.exe -m backfill_sources
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

import storage as store
from storage.db import engine

NEWS_SOURCE = "News aggregate"


def survey() -> dict:
    """What is unattributed, and what can honestly be attributed."""
    with engine().connect() as conn:
        total = conn.execute(text(
            "SELECT count(*) FROM documents WHERE source_id IS NULL")).scalar() or 0
        from_run = conn.execute(text(
            "SELECT count(*) FROM documents WHERE source_id IS NULL "
            "AND first_query IS NOT NULL AND first_query <> ''")).scalar() or 0
        publishers = [r[0] for r in conn.execute(text(
            "SELECT DISTINCT publisher FROM documents WHERE source_id IS NULL "
            "AND publisher IS NOT NULL LIMIT 10"))]
    return {"unattributed": total, "attributable_from_run": from_run,
            "unknown_origin": total - from_run,
            "sample_publishers": publishers}


def apply() -> dict:
    """Attribute the run-path documents. Returns what changed."""
    s = survey()
    source_id = store.source_ids().get(NEWS_SOURCE)
    if source_id is None:
        raise RuntimeError(
            f"the {NEWS_SOURCE!r} source is not registered; run "
            "`python -m ingest --dry-run` once to populate the registry")

    with engine().begin() as conn:
        res = conn.execute(text("""
            UPDATE documents
               SET source_id = :sid,
                   doc_type  = COALESCE(doc_type, 'news')
             WHERE source_id IS NULL
               AND first_query IS NOT NULL AND first_query <> ''
        """), {"sid": source_id})
        s["updated"] = res.rowcount
    s["source_id"] = source_id
    return s


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would change, write nothing")
    args = ap.parse_args(argv)

    s = survey()
    print(f"unattributed documents        : {s['unattributed']}")
    print(f"  arrived via /api/run        : {s['attributable_from_run']}  "
          f"<- attributable to {NEWS_SOURCE!r}")
    print(f"  origin unknown              : {s['unknown_origin']}  "
          f"<- LEFT ALONE, deliberately")
    print(f"  sample publishers           : "
          f"{', '.join(str(p)[:18] for p in s['sample_publishers'][:5])}")

    if args.dry_run:
        print("\n(dry run — nothing written)")
        return 0
    if not s["attributable_from_run"]:
        print("\nNothing to do.")
        return 0

    result = apply()
    print(f"\nattributed {result['updated']} documents to source_id "
          f"{result['source_id']} ({NEWS_SOURCE}, authority tier 4)")

    after = survey()
    print(f"still unattributed            : {after['unattributed']}")
    if after["unattributed"]:
        print("  (these have no first_query, so their origin is genuinely "
              "unknown and guessing would be worse than leaving them)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
