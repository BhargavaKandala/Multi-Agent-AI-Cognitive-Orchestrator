"""Scheduled ingestion — the "continuous" in continuous intelligence.

OFF by default (`INGEST_SCHEDULE_ENABLED=0`). That is deliberate: this machine
runs local model inference on CPU, and a sweep firing in the middle of a live
demo would compete for the same cores. Turn it on for unattended operation, leave
it off when demonstrating.

Guarantees:
  * One sweep at a time (`max_instances=1`). A slow sweep delays the next rather
    than running two in parallel — the same reasoning as the engine's
    single-run concurrency guard.
  * `coalesce=True`. If the process was asleep through three scheduled times, it
    runs once on waking, not three times in a row.
  * Failures are recorded, never raised into the scheduler thread, so one bad
    sweep cannot kill the schedule.
"""

from __future__ import annotations

import os
import threading
from datetime import date, datetime, timedelta, timezone

from dotenv import load_dotenv

load_dotenv()

ENABLED = os.getenv("INGEST_SCHEDULE_ENABLED", "0") != "0"
INTERVAL_MINUTES = int(os.getenv("INGEST_INTERVAL_MINUTES", "180"))
LOOKBACK_DAYS = int(os.getenv("INGEST_LOOKBACK_DAYS", "14"))
LIMIT_PER_CONNECTOR = int(os.getenv("INGEST_LIMIT_PER_CONNECTOR", "15"))

_scheduler = None
_lock = threading.Lock()
_history: list[dict] = []
MAX_HISTORY = 20


def last_sweeps(limit: int = 5) -> list[dict]:
    """Recent sweep outcomes — surfaced by /api/health so the operator can see
    whether ingestion is actually running, not just whether it is enabled."""
    with _lock:
        return _history[-limit:][::-1]


def run_sweep_once() -> dict:
    """One sweep, with its outcome recorded. Never raises."""
    import ingest

    started = datetime.now(timezone.utc)
    entry: dict = {"started_at": started.isoformat(timespec="seconds")}
    try:
        report = ingest.sweep(
            since=date.today() - timedelta(days=LOOKBACK_DAYS),
            limit_per_connector=LIMIT_PER_CONNECTOR,
        )
        d = report.as_dict()
        entry.update(status="ok", fetched=d["fetched"], new=d["stored_new"],
                     refreshed=d["stored_updated"],
                     rejected=d["rejected_total"], errors=d["errors"][:3])
    except Exception as exc:
        entry.update(status="error", error=f"{type(exc).__name__}: {exc}"[:200])
    entry["seconds"] = round(
        (datetime.now(timezone.utc) - started).total_seconds(), 1)

    with _lock:
        _history.append(entry)
        del _history[:-MAX_HISTORY]
    return entry


def start() -> bool:
    """Start the background schedule. Returns whether it is running."""
    global _scheduler
    if not ENABLED:
        return False
    if _scheduler is not None:
        return True
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
    except ImportError:
        return False

    _scheduler = BackgroundScheduler(daemon=True, timezone="UTC")
    _scheduler.add_job(
        run_sweep_once, "interval", minutes=INTERVAL_MINUTES,
        id="domain_sweep", max_instances=1, coalesce=True,
        # First run after a short delay, not at startup: the server should be
        # answering requests before it starts competing for CPU.
        next_run_time=datetime.now(timezone.utc) + timedelta(seconds=90),
    )
    _scheduler.start()
    return True


def stop() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def status() -> dict:
    return {
        "enabled": ENABLED,
        "running": _scheduler is not None,
        "interval_minutes": INTERVAL_MINUTES,
        "lookback_days": LOOKBACK_DAYS,
        "limit_per_connector": LIMIT_PER_CONNECTOR,
        "recent": last_sweeps(3),
    }
