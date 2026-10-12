"""LEGACY (v1) local knowledge store — SQLite. NOT the current datastore.

**Do not write new code against this module.** The live datastore is
PostgreSQL, reached through the `storage/` package (19 tables, Alembic
migrations `0001`-`0009`). This file is retained for exactly two reasons:

  1. `storage/migrate_sqlite.py` reads it to move a v1 database into v2;
  2. `tests/test_sprint1_storage.py` imports it as `v1_store` to prove that
     migration still works.

It is kept rather than deleted because deleting it would silently break the
upgrade path for anyone still holding a v1 `engine.db` — but it describes a
two-table design the project outgrew, and the text below is about v1, not
about how the system works today.

--- original v1 docstring follows ---

Local knowledge store — the dataset layer (stdlib sqlite3, no new dependency).

Every fetched article and every generated finding is persisted here, so the
project stops being "an LLM prompt and nothing else" and starts accumulating a
real, queryable dataset with provenance. That dataset is what a future
fine-tuning step trains on (see explanation.md §9).

Two tables:
  documents — one row per unique source article (the raw + normalized text).
  findings  — one row per (run, document): the structured notes + the brief,
              linked back to its document by doc_id. That link IS the provenance.

The DB is a single file under intel_engine/data/ (gitignored). SQLite handles
one connection per write from our background thread fine; we open per call and
let the OS/WAL sort out concurrency at this tiny scale.
"""

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "engine.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id       TEXT PRIMARY KEY,
    source       TEXT,
    url          TEXT,
    title        TEXT,
    published_at TEXT,
    ingested_at  TEXT,
    query        TEXT,
    content      TEXT
);
CREATE TABLE IF NOT EXISTS findings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id     TEXT,
    doc_id     TEXT,
    notes_json TEXT,
    brief      TEXT,
    model      TEXT,
    created_at TEXT
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(_SCHEMA)
    return conn


def doc_id_for(url: str, title: str) -> str:
    """Stable short id for an article, so re-fetching the same URL de-dupes."""
    key = (url or title or "").strip().lower()
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def upsert_document(article, query: str = "") -> str:
    """Store (or refresh) one article. Returns its doc_id — the provenance key."""
    did = doc_id_for(article.url, article.title)
    with _conn() as conn:
        conn.execute(
            """INSERT INTO documents
                 (doc_id, source, url, title, published_at, ingested_at, query, content)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(doc_id) DO UPDATE SET
                 content=excluded.content, ingested_at=excluded.ingested_at""",
            (did, article.source, article.url, article.title, article.published_at,
             _now(), query, article.content),
        )
    return did


def save_finding(run_id, doc_id, notes, brief, model) -> None:
    """Store one analysed source, linked to its document by doc_id (provenance)."""
    with _conn() as conn:
        conn.execute(
            """INSERT INTO findings (run_id, doc_id, notes_json, brief, model, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (run_id, doc_id, json.dumps(notes) if notes else None, brief, model, _now()),
        )


def recent_documents(limit: int = 10) -> list[dict]:
    """Most recently ingested documents — used for the offline fallback."""
    with _conn() as conn:
        rows = conn.execute(
            """SELECT doc_id, source, url, title, published_at, content
                 FROM documents ORDER BY ingested_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    cols = ("doc_id", "source", "url", "title", "published_at", "content")
    return [dict(zip(cols, r)) for r in rows]


def stats() -> dict:
    """Counts for /api/health — proves the dataset is actually growing."""
    with _conn() as conn:
        docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        finds = conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0]
    return {"documents": docs, "findings": finds}
