"""Sprint 1 verification — the Definition of Done, executable.

Run from intel_engine/ with the database up:

    venv\\Scripts\\python.exe -m tests.test_sprint1_storage

Deliberately a plain script rather than pytest: this project has no test runner
yet, and adding one is a separate decision from adding persistence. It returns a
non-zero exit code on failure so it can be wired into CI unchanged.

WARNING: this creates and deletes rows in the configured database. It uses a
dedicated run id prefix and cleans up after itself, but point DATABASE_URL at a
scratch database if you care about the contents.
"""

import pathlib
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, inspect, select, text  # noqa: E402

import storage  # noqa: E402
from storage import repositories as repo  # noqa: E402
from storage.db import engine  # noqa: E402
# `source_analyses` is Sprint 1's `findings` table, renamed in Sprint 3 when
# `findings` was needed for structured claims. The rows and their meaning are
# unchanged, so these assertions still test exactly what they did before.
from storage.models import (briefs, chunks, documents, runs,  # noqa: E402
                            source_analyses)

RESULTS: list[tuple[str, bool, str]] = []
TEST_RUN = "t1_" + uuid.uuid4().hex[:8]


def check(label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((label, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if detail:
        print(f"        {detail}")


class FakeArticle:
    """Mirrors the ProcessedArticle attributes `upsert_document` reads."""
    def __init__(self, url, title, content, source="Test Wire",
                 published_at="2026-09-16", image_url=None):
        self.url, self.title, self.content = url, title, content
        self.source, self.published_at, self.image_url = source, published_at, image_url


def cleanup() -> None:
    with engine().begin() as conn:
        conn.execute(delete(source_analyses).where(
            source_analyses.c.run_id.like("t1_%")))
        conn.execute(delete(briefs).where(briefs.c.run_id.like("t1_%")))
        conn.execute(delete(runs).where(runs.c.run_id.like("t1_%")))
        conn.execute(delete(documents).where(documents.c.url.like("http://sprint1-test/%")))


def main() -> int:
    print("=== 0. Connectivity and schema ===")
    health = storage.healthcheck()
    check("database reachable", health.get("connected") is True,
          health.get("error", f"server {health.get('server_version')}"))
    if not health.get("connected"):
        print("\n  Cannot continue without a database. Start it with "
              "`docker compose up -d` from the project root.")
        return 1
    check("PostGIS extension enabled", health.get("postgis") is True)

    insp = inspect(engine())
    tables = set(insp.get_table_names())
    expected = {"sources", "documents", "chunks", "runs",
                "source_analyses", "briefs"}
    check("all six Sprint-1 tables exist", expected <= tables,
          f"missing: {sorted(expected - tables) or 'none'}")
    check("alembic_version table present (migration ran, not create_all)",
          "alembic_version" in tables)

    cleanup()

    print("\n=== 1. doc_id_for is byte-identical to v1 ===")
    # Parity tested against the REAL v1 module rather than a hard-coded digest:
    # a number typed into a test only proves the number was typed correctly.
    # If these ever diverge, every provenance key already written — including
    # those cited inside stored briefs — is silently orphaned.
    import store as v1_store
    parity_cases = [
        ("https://example.com/a", "Some Title"),
        ("", "Title only"),
        (None, "None url"),
        ("  HTTPS://X/A  ", ""),
        ("https://x/a", ""),
        ("", ""),
    ]
    mismatches = [(u, t) for u, t in parity_cases
                  if v1_store.doc_id_for(u, t) != repo.doc_id_for(u, t)]
    check("identical output to v1 store.doc_id_for on every case",
          not mismatches, f"mismatches: {mismatches}")
    check("still a 16-char hex id",
          len(repo.doc_id_for("https://example.com/a", "x")) == 16)
    check("case and whitespace insensitive",
          repo.doc_id_for("  HTTPS://X/A  ", "") == repo.doc_id_for("https://x/a", ""))

    print("\n=== 2. upsert_document ===")
    art = FakeArticle("http://sprint1-test/1", "First title", "Original content.")
    uid1 = repo.upsert_document(art, query="test query")
    check("returns the doc_uid", uid1 == repo.doc_id_for(art.url, art.title), uid1)

    art.content = "Updated content, longer than before."
    uid2 = repo.upsert_document(art, query="a different query")
    check("re-upsert returns the same id (dedupe)", uid1 == uid2)

    with engine().connect() as conn:
        row = conn.execute(select(documents).where(documents.c.doc_uid == uid1)).one()
    check("content refreshed on conflict", row.content == "Updated content, longer than before.")
    check("first_query preserved, not overwritten", row.first_query == "test query",
          f"got {row.first_query!r}")
    check("content_hash recorded", bool(row.content_hash), row.content_hash[:16])

    with engine().connect() as conn:
        n = conn.execute(select(text("count(*)")).select_from(documents)
                         .where(documents.c.doc_uid == uid1)).scalar_one()
    check("exactly one row after two upserts", n == 1, f"rows={n}")

    art_img = FakeArticle("http://sprint1-test/2", "With image", "Body.",
                          image_url="http://img/x.jpg")
    uid_img = repo.upsert_document(art_img)
    art_img.image_url = None
    repo.upsert_document(art_img)
    with engine().connect() as conn:
        kept = conn.execute(select(documents.c.image_url)
                            .where(documents.c.doc_uid == uid_img)).scalar_one()
    check("a known image is not overwritten by a later NULL",
          kept == "http://img/x.jpg", f"got {kept!r}")

    print("\n=== 3. save_finding and provenance ===")
    repo.save_finding(TEST_RUN, uid1, {"identified_trends": ["a", "b"]},
                      "A brief.", "test-model")
    with engine().connect() as conn:
        f = conn.execute(select(source_analyses).where(
            source_analyses.c.run_id == TEST_RUN)).one()
    check("finding stored", f.brief == "A brief.")
    check("notes land in JSONB as a dict, queryable",
          isinstance(f.notes, dict) and f.notes["identified_trends"] == ["a", "b"],
          str(f.notes))
    check("run row auto-created so the FK holds",
          conn_scalar(select(runs.c.run_id).where(runs.c.run_id == TEST_RUN)) == TEST_RUN)

    repo.save_finding(TEST_RUN, uid1, '{"x": 1}', "Pre-serialised.", "test-model")
    with engine().connect() as conn:
        f2 = conn.execute(select(source_analyses).where(
            source_analyses.c.run_id == TEST_RUN,
            source_analyses.c.brief == "Pre-serialised.")).one()
    check("a pre-serialised JSON string is accepted too", f2.notes == {"x": 1})

    before = repo.stats()["findings"]
    repo.save_finding(TEST_RUN, "doesnotexist000", {"a": 1}, "Orphan.", "m")
    check("a finding with an unresolvable document is skipped, not orphaned",
          repo.stats()["findings"] == before)

    print("\n=== 4. recent_documents (offline-fallback contract) ===")
    recent = repo.recent_documents(limit=5)
    check("returns a list of dicts", isinstance(recent, list) and isinstance(recent[0], dict))
    check("v1 key set exactly",
          set(recent[0]) == {"doc_id", "source", "url", "title", "published_at", "content"},
          str(sorted(recent[0])))
    check("respects the limit", len(repo.recent_documents(limit=1)) == 1)
    check("newest first",
          recent[0]["doc_id"] in {uid1, uid_img})

    print("\n=== 5. stats (dashboard contract) ===")
    s = repo.stats()
    check("documents and findings keys present (the console reads these)",
          {"documents", "findings"} <= set(s), str(sorted(s)))
    check("counts are integers", all(isinstance(v, int) for v in s.values()))

    print("\n=== 6. Additive Sprint-1 API ===")
    repo.finish_run(TEST_RUN, status="done", source_count=3, elapsed_s=12.5)
    with engine().connect() as conn:
        r = conn.execute(select(runs).where(runs.c.run_id == TEST_RUN)).one()
    check("finish_run records status and timing",
          r.status == "done" and r.source_count == 3 and float(r.elapsed_s) == 12.5)
    repo.save_brief(TEST_RUN, "Consolidated.", revisions=1, model="test-model")
    with engine().connect() as conn:
        b = conn.execute(select(briefs).where(briefs.c.run_id == TEST_RUN)).one()
    check("save_brief persists a run-level brief", b.text == "Consolidated.")

    print("\n=== 7. Cascade integrity ===")
    with engine().begin() as conn:
        conn.execute(delete(runs).where(runs.c.run_id == TEST_RUN))
    with engine().connect() as conn:
        left = conn.execute(select(text("count(*)")).select_from(source_analyses)
                            .where(source_analyses.c.run_id == TEST_RUN)).scalar_one()
    check("deleting a run cascades to its findings", left == 0, f"left={left}")

    print("\n=== 8. Error messages are actionable ===")
    from storage.db import explain_db_error
    cases = [
        (Exception("connection refused"), "docker compose up -d"),
        (Exception('relation "documents" does not exist'), "alembic upgrade head"),
        (Exception("password authentication failed for user"), "POSTGRES_PASSWORD"),
    ]
    for exc, expected in cases:
        msg = explain_db_error(exc)
        check(f"'{str(exc)[:32]}' -> names the fix", expected in msg, msg)

    print("\n=== Provenance, backup, and where truncation belongs ===")
    import tempfile

    import backup as backup_mod
    import engine as engine_mod   # NOT `engine`: that name is
    import pipeline               # storage.db.engine here
    from intelligence.extract import prompt_fingerprint

    # --- prompt provenance (migration 0010) --------------------------------
    fp = prompt_fingerprint()
    check("the extraction prompt has a fingerprint", bool(fp) and len(fp) == 16)
    check("and it is stable across calls", fp == prompt_fingerprint(),
          "a fingerprint that moves on its own identifies nothing")

    cols = {r[0] for r in conn_rows(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name='findings'"))}
    check("findings records WHICH PROMPT made each claim",
          "prompt_fingerprint" in cols,
          "model and method were always recorded; the prompt was not, and the "
          "prompt changed mid-project, so claims from before and after were "
          "indistinguishable")
    for col in ("extraction_model", "extraction_method", "run_id"):
        check(f"findings still records {col}", col in cols)

    # --- truncation belongs at the prompt, not at storage ------------------
    check("the storage ceiling is far above a prompt's capacity",
          pipeline._FULLTEXT_CHARS >= 100000,
          f"got {pipeline._FULLTEXT_CHARS}: a low value DISCARDS article text "
          "at fetch time, which is unrecoverable without re-fetching a page "
          "that may have changed")
    check("the prompt cap is sized for the context window",
          2000 <= engine_mod.ANALYSIS_CHARS <= 12000,
          f"got {engine_mod.ANALYSIS_CHARS}; num_ctx 4096 is roughly 16k "
          "characters and the prompt also carries instructions")
    check("the prompt cap is well below the storage ceiling",
          engine_mod.ANALYSIS_CHARS < pipeline._FULLTEXT_CHARS,
          "otherwise the cap does nothing and the window overflows")

    short_doc = "a short document."
    check("short text passes through untouched",
          engine_mod.for_prompt(short_doc) == short_doc)
    long_doc = "y" * (engine_mod.ANALYSIS_CHARS * 2)
    trimmed = engine_mod.for_prompt(long_doc)
    check("long text is trimmed", len(trimmed) < len(long_doc))
    check("and the model is TOLD it was trimmed", "TRUNCATED" in trimmed,
          "a model handed a silently-cut article can assert what the missing "
          "tail contradicts")
    check("the real length appears in the marker",
          f"{len(long_doc):,}" in trimmed)
    check("empty input is safe",
          engine_mod.for_prompt(None) == "" and engine_mod.for_prompt("") == "")

    # --- backup ------------------------------------------------------------
    check("backup declares the tables a dump must contain",
          len(backup_mod.REQUIRED_TABLES) >= 8
          and "findings" in backup_mod.REQUIRED_TABLES)
    check("backup takes its credentials from the environment",
          bool(backup_mod.DB_USER) and bool(backup_mod.DB_NAME),
          "defaulting to the wrong role is how the first attempt failed")
    check("a missing dump does not verify",
          not backup_mod.verify(pathlib.Path("definitely-not-a-dump.sql")))

    tmp = pathlib.Path(tempfile.mkdtemp()) / "truncated.sql"
    tmp.write_text("COPY public.findings (a) FROM stdin;\n1\n2\n",
                   encoding="utf-8")
    check("a dump with no completion marker does not verify",
          not backup_mod.verify(tmp),
          "an unverified backup is a guess; a truncated one is worse, because "
          "it looks like insurance")

    cleanup()

    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 62)
    print(f"SPRINT 1: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    for label, _ok, detail in failed:
        print(f"  FAILED: {label}  {detail}")
    return 1 if failed else 0


def conn_rows(stmt):
    with engine().connect() as conn:
        return conn.execute(stmt).all()


def conn_scalar(stmt):
    with engine().connect() as conn:
        return conn.execute(stmt).scalar_one_or_none()


if __name__ == "__main__":
    sys.exit(main())
