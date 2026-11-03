"""Back up and restore the knowledge base.

    python -m backup                      # write a timestamped dump
    python -m backup --list               # what backups exist
    python -m backup --verify <file>      # check a dump is readable and complete
    python -m backup --restore <file>     # restore (refuses without --force)

WHY THIS EXISTS

Everything this project knows lives in one PostgreSQL container on one machine:
80 documents, 351 claims, 160 entities, 38 recorded runs. There was no backup
path at all, and `pg_dump` appeared nowhere in the repository.

That is not a theoretical risk. Docker Desktop's WSL engine failed four times
in a single working session, each time needing `wsl --shutdown` to recover. Had
the volume been lost rather than the daemon, every claim would have gone with
it — and the documents would have had to be re-fetched from sources that may
since have changed or disappeared, then re-analysed at roughly 76 seconds per
document.

WHAT IS AND IS NOT BACKED UP

The dump is the DATABASE: documents, claims, entities, relationships,
locations, chunks with their vectors, runs, evaluations. It does NOT include
`.env` (secrets, deliberately never written to a backup) or the Ollama models
(re-downloadable, large, and not project data).

A BACKUP THAT HAS NEVER BEEN RESTORED IS A GUESS. `--verify` exists so the
claim "we have backups" can be checked rather than assumed: it reads the dump
back and reports whether every expected table is present and how many rows each
carries.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import pathlib
import re
import subprocess
import sys

# Matches the service name in docker-compose.yml.
CONTAINER = os.getenv("BACKUP_CONTAINER", "research_intel_db")
# Defaults taken from docker-compose.yml, not guessed. The first attempt
# defaulted the user to "postgres" and pg_dump failed with `role "postgres"
# does not exist` — the compose file declares `research`.
DB_NAME = os.getenv("POSTGRES_DB", "research_intel")
DB_USER = os.getenv("POSTGRES_USER", "research")

BACKUP_DIR = pathlib.Path(
    os.getenv("BACKUP_DIR", str(pathlib.Path(__file__).parent / "backups")))

# Tables whose absence from a dump means the dump is not usable. Checked by
# --verify so a truncated or half-written file is caught before it is trusted.
REQUIRED_TABLES = (
    "documents", "findings", "entities", "relationships", "chunks",
    "sources", "runs", "finding_locations", "alembic_version",
)


def _docker(*args: str) -> subprocess.CompletedProcess:
    """Run docker, decoding output as UTF-8 rather than the locale.

    NOT `text=True`. On Windows that decodes through the console codepage
    (cp1252 here), and this corpus contains Devanagari and Gujarati — the first
    attempt died with `'charmap' codec can't decode byte 0x9d`, which then
    surfaced as a confusing `data must be str, not NoneType`. A database dump
    is bytes; routing it through a locale is lossy even when it does not throw.
    """
    return subprocess.run(["docker", *args], capture_output=True,
                          encoding="utf-8", errors="strict", timeout=1800)


def _docker_bytes(*args: str) -> subprocess.CompletedProcess:
    """Run docker and keep stdout as raw bytes. Used for the dump itself."""
    return subprocess.run(["docker", *args], capture_output=True,
                          timeout=1800)


def _container_running() -> bool:
    r = _docker("inspect", "--format", "{{.State.Running}}", CONTAINER)
    return r.returncode == 0 and r.stdout.strip() == "true"


def create() -> int:
    """Write a timestamped dump. Returns an exit code."""
    if not _container_running():
        print(f"  {CONTAINER} is not running. Start it with "
              f"`docker compose up -d` and try again.")
        return 2

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = BACKUP_DIR / f"{DB_NAME}-{stamp}.sql"

    print(f"  dumping {DB_NAME} from {CONTAINER} ...")
    # Plain SQL rather than custom format: it can be read, grepped and
    # restored by anything, including a future maintainer without this script.
    r = _docker_bytes("exec", CONTAINER, "pg_dump", "-U", DB_USER,
                      "-d", DB_NAME, "--clean", "--if-exists")
    if r.returncode != 0:
        err = (r.stderr or b"").decode("utf-8", "replace").strip()
        print(f"  pg_dump failed: {err[:300]}")
        return 1
    if not r.stdout:
        print("  pg_dump produced no output — refusing to write an empty dump.")
        return 1

    # Bytes straight to disk. The dump is already UTF-8 from the server.
    out.write_bytes(r.stdout)
    mb = out.stat().st_size / 1_048_576
    print(f"  wrote {out}  ({mb:.1f} MB)")

    # Verify immediately. An unverified backup is the thing this module exists
    # to stop anyone relying on.
    ok = verify(out)
    if not ok:
        print("  WARNING: the dump was written but did not verify. Treat it "
              "as unusable until that is understood.")
        return 1
    return 0


def _counts_from_dump(path: pathlib.Path) -> dict[str, int]:
    """Row counts per table, read out of a plain-SQL dump.

    Counts `COPY` payload lines rather than trusting a header, because a
    truncated dump can still have a plausible-looking header.
    """
    counts: dict[str, int] = {}
    table = None
    n = 0
    copy_re = re.compile(r"^COPY public\.(\w+) ", re.I)
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if table is None:
                m = copy_re.match(line)
                if m:
                    table, n = m.group(1), 0
                continue
            if line.startswith("\\."):
                counts[table] = n
                table = None
            else:
                n += 1
    if table is not None:                 # file ended mid-COPY
        counts[table] = -1                # sentinel: truncated
    return counts


def verify(path: pathlib.Path) -> bool:
    """Is this dump readable, complete, and carrying the expected tables?"""
    if not path.exists():
        print(f"  no such file: {path}")
        return False

    text = path.read_text(encoding="utf-8", errors="replace")
    if "PostgreSQL database dump complete" not in text:
        print("  INCOMPLETE: the dump does not end with pg_dump's completion "
              "marker, so it was truncated or interrupted.")
        return False

    counts = _counts_from_dump(path)
    truncated = [t for t, c in counts.items() if c < 0]
    if truncated:
        print(f"  TRUNCATED mid-table: {truncated}")
        return False

    missing = [t for t in REQUIRED_TABLES if t not in counts]
    print(f"  verified {path.name}")
    print(f"    tables in dump : {len(counts)}")
    for t in REQUIRED_TABLES:
        print(f"    {t:20}: {counts.get(t, 'MISSING')}")
    if missing:
        # Empty tables legitimately appear with 0 rows; a table absent from the
        # dump entirely is different and worth flagging.
        print(f"    MISSING TABLES : {missing}")
        return False
    return True


def restore(path: pathlib.Path, *, force: bool) -> int:
    """Restore a dump over the current database. Destructive."""
    if not verify(path):
        print("  refusing to restore a dump that does not verify.")
        return 1
    if not force:
        print("\n  THIS REPLACES THE CURRENT DATABASE.")
        print("  The dump was taken with --clean --if-exists, so restoring it "
              "DROPS the existing tables first.")
        print(f"  Re-run with --force to proceed:\n"
              f"    python -m backup --restore {path} --force")
        return 2
    if not _container_running():
        print(f"  {CONTAINER} is not running.")
        return 2

    print(f"  restoring {path.name} into {DB_NAME} ...")
    # Bytes in, for the same reason the dump is bytes out.
    sql = path.read_bytes()
    r = subprocess.run(
        ["docker", "exec", "-i", CONTAINER, "psql", "-U", DB_USER,
         "-d", DB_NAME, "-v", "ON_ERROR_STOP=1"],
        input=sql, capture_output=True, timeout=3600)
    if r.returncode != 0:
        err = (r.stderr or b"").decode("utf-8", "replace").strip()
        print(f"  restore FAILED: {err[-400:]}")
        return 1
    print("  restored. Run `python -m alembic current` to confirm the schema "
          "version, and the test suites to confirm the data.")
    return 0


def list_backups() -> int:
    if not BACKUP_DIR.exists():
        print(f"  no backups yet ({BACKUP_DIR} does not exist)")
        return 0
    files = sorted(BACKUP_DIR.glob("*.sql"), reverse=True)
    if not files:
        print(f"  no backups in {BACKUP_DIR}")
        return 0
    print(f"  {len(files)} backup(s) in {BACKUP_DIR}:")
    for f in files:
        mb = f.stat().st_size / 1_048_576
        when = dt.datetime.fromtimestamp(f.stat().st_mtime)
        print(f"    {f.name:<44} {mb:>7.1f} MB  {when:%Y-%m-%d %H:%M}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--list", action="store_true", help="list existing backups")
    ap.add_argument("--verify", metavar="FILE", help="check a dump is usable")
    ap.add_argument("--restore", metavar="FILE", help="restore a dump")
    ap.add_argument("--force", action="store_true",
                    help="required to actually restore")
    args = ap.parse_args(argv)

    if args.list:
        return list_backups()
    if args.verify:
        return 0 if verify(pathlib.Path(args.verify)) else 1
    if args.restore:
        return restore(pathlib.Path(args.restore), force=args.force)
    return create()


if __name__ == "__main__":
    sys.exit(main())
