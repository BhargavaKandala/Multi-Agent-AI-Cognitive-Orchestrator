"""Database connection — the single place the application learns where data lives.

Sprint 1 of the v2 evolution replaces the SQLite file store with PostgreSQL +
PostGIS. This module owns the engine and nothing else: no schema, no queries.
Schema lives in `models.py`, queries in `repositories.py`.

Why the split matters: every other module talks to `repositories`, so the
database can be re-pointed, pooled differently, or wrapped in a read replica
without a single call site changing. It is the same discipline as `get_llm(role)`
on the model side — one seam, enforced.
"""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

load_dotenv()

# Default points at the docker-compose service. Override in .env for any other
# deployment. `postgresql+psycopg` selects psycopg v3 (v2 uses `postgresql+psycopg2`).
DEFAULT_URL = (
    "postgresql+psycopg://research:research_dev_only@127.0.0.1:5432/research_intel"
)
DATABASE_URL = os.getenv("DATABASE_URL", DEFAULT_URL)

# Small pool: this is a single-process app whose real bottleneck is local model
# inference, not database concurrency. `pool_pre_ping` costs one cheap round-trip
# per checkout and removes the entire class of "stale connection after the
# container restarted" failures, which on a demo machine happens constantly.
_engine: Engine | None = None


def engine() -> Engine:
    """The process-wide engine, created on first use."""
    global _engine
    if _engine is None:
        _engine = create_engine(
            DATABASE_URL,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            future=True,
        )
    return _engine


def dispose() -> None:
    """Drop all pooled connections. Used by tests between cases."""
    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


def explain_db_error(exc: Exception) -> str:
    """Turn a connection failure into something the operator can act on.

    Deliberately mirrors `api._explain`: mid-demo, the console must say what to DO,
    not print a driver traceback. Ordered most-likely-first for this project.
    """
    blob = f"{type(exc).__name__} {exc}".lower()
    safe_url = DATABASE_URL.split("@")[-1] if "@" in DATABASE_URL else DATABASE_URL

    if "could not translate host name" in blob or "name or service not known" in blob:
        return (f"Database host in DATABASE_URL cannot be resolved ({safe_url}). "
                "Check the host name in .env.")
    if "connection refused" in blob or "could not connect" in blob:
        return (f"PostgreSQL is not accepting connections at {safe_url}. "
                "Start it with `docker compose up -d` from the project root.")
    if "password authentication failed" in blob or "no password supplied" in blob:
        return ("PostgreSQL rejected the credentials. POSTGRES_PASSWORD in .env must "
                "match the password in DATABASE_URL.")
    if "does not exist" in blob and "database" in blob:
        return ("The database does not exist yet. `docker compose up -d` creates it, "
                "then run `alembic upgrade head` from intel_engine/.")
    if "relation" in blob and "does not exist" in blob:
        return ("The schema has not been created. Run `alembic upgrade head` "
                "from intel_engine/.")
    if "libpq" in blob or "no pq wrapper" in blob:
        return ("The PostgreSQL driver cannot load libpq. Install the bundled build: "
                "`pip install \"psycopg[binary]\"`.")
    return f"{type(exc).__name__}: {str(exc)[:200]}"


def healthcheck() -> dict:
    """Is the database reachable, and is the schema present?

    Never raises — `/api/health` must keep answering even when the database is
    down, because that is exactly when someone is looking at it.
    """
    try:
        with engine().connect() as conn:
            conn.execute(text("SELECT 1"))
            has_postgis = conn.execute(text(
                "SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'postgis')"
            )).scalar()
            version = conn.execute(text("SHOW server_version")).scalar()
        return {"connected": True, "postgis": bool(has_postgis),
                "server_version": version}
    except Exception as exc:
        return {"connected": False, "error": explain_db_error(exc)}
