"""Service layer for the Autonomous Research Engine.

Sits between any frontend and the cognitive engine. Its purpose is structural:

  * the frontend becomes a swappable HTTP client (HTML console today, React
    later) with zero backend rework;
  * guardrails get a single chokepoint that every request must pass through;
  * the LLM provider can change without the UI ever knowing.

Runs are executed on a background thread and results are published article by
article, so the console can render the engine's progress live rather than
freezing for the ~40s per-article cognition.
"""

import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from pipeline import DataPipeline
from engine import research_engine, LLM_PROVIDER, LLM_MODEL
from query_planner import plan_search

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="Autonomous Research Engine",
    description=(
        "Autonomous information retrieval and progressive analysis. "
        "Deterministic data pipeline (Steps 1-2) feeding a LangGraph "
        "cognitive engine (Steps 3-4)."
    ),
    version="0.4",
)

# Serve the split-out console assets (styles.css, app.js) referenced by
# index.html. index.html itself is served at "/" by the console() route below.
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# In-memory run registry. A prototype-appropriate store: single process, no
# persistence. Swapping in Redis/SQLite later touches only this dict.
RUNS: dict[str, dict] = {}
_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Guardrails chokepoint
#
# Every request enters the cognitive layer through here, and every generated
# brief leaves through here. Today these are minimal sanity checks; content
# classification, PII screening and refusal policies attach at these two
# functions without touching the engine or the UI.
# ---------------------------------------------------------------------------

MAX_QUERY_CHARS = 300


def screen_input(query: str) -> str:
    """Validate an inbound research query before it reaches the engine."""
    cleaned = query.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Query must not be empty.")
    if len(cleaned) > MAX_QUERY_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"Query exceeds {MAX_QUERY_CHARS} characters.",
        )
    return cleaned


def screen_output(analysis: str) -> str:
    """Screen a generated brief before it is published to a client."""
    return analysis


# ---------------------------------------------------------------------------
# Request / response contracts
# ---------------------------------------------------------------------------

class RunRequest(BaseModel):
    query: str = Field(
        default="latest India semiconductor policy developments",
        description=(
            "Natural-language request the engine should investigate. Free-form — "
            "the engine understands intent, e.g. 'CJP protest in India and the "
            "likely next steps of protestors and government'."
        ),
    )
    count: int = Field(
        default=3, ge=1, le=5,
        description="Number of articles to carry through the cognitive graph.",
    )


# ---------------------------------------------------------------------------
# Background execution
# ---------------------------------------------------------------------------

def _publish(run_id: str, **fields):
    with _LOCK:
        RUNS[run_id].update(fields)


def _execute(run_id: str, query: str, count: int):
    """Run the full 4-step workflow, publishing results as they land."""
    started = time.perf_counter()

    # Step 0 — cognitive query understanding. Turn the natural-language request
    # into concrete search terms before any retrieval happens.
    _publish(run_id, stage="Understanding the request")
    try:
        plan = plan_search(query)
    except Exception as exc:
        _publish(run_id, status="error", stage="Query understanding failed",
                 error=f"{type(exc).__name__}: {exc}")
        return
    _publish(run_id, plan={
        "topic": plan.topic,
        "intent": plan.intent,
        "queries": plan.search_queries,
        "is_forecast": plan.is_forecast,
    }, stage="Searching: " + " · ".join(plan.search_queries))

    # Steps 1 & 2 — deterministic retrieval and preprocessing, driven by the
    # plan's concrete queries. A fresh pipeline per run so its dedup memory does
    # not suppress results on a repeated query.
    try:
        pipeline = DataPipeline()
        t0 = time.perf_counter()
        articles = pipeline.fetch_news(plan.search_queries, page_size=count)
        fetch_ms = (time.perf_counter() - t0) * 1000
    except Exception as exc:
        _publish(run_id, status="error", stage="Retrieval failed",
                 error=f"{type(exc).__name__}: {exc}")
        return

    if not articles:
        _publish(run_id, status="error", stage="No sources retrieved",
                 error="No articles returned. Check NEWS_API_KEY and connectivity.")
        return

    _publish(run_id, total=len(articles), fetch_ms=round(fetch_ms, 1),
             stage=f"Retrieved {len(articles)} unique sources")

    # Steps 3 & 4 — non-deterministic cognition, one article at a time.
    for idx, article in enumerate(articles, 1):
        _publish(run_id, stage=f"Analysing source {idx} of {len(articles)}")

        record = {
            "index": idx,
            "title": article.title,
            "source": article.source,
            "url": article.url,
            "published_at": article.published_at,
            "notes": None,
            "analysis": None,
            "seconds": None,
            "error": None,
        }

        t1 = time.perf_counter()
        try:
            output = research_engine.invoke({
                "user_query": query,
                "article": article,
                "research_notes": None,
                "final_analysis": None,
            })
            notes = output["research_notes"]
            record["notes"] = notes.model_dump() if notes else None
            record["analysis"] = screen_output(output["final_analysis"] or "")
        except Exception as exc:
            record["error"] = _explain(exc)
        record["seconds"] = round(time.perf_counter() - t1, 1)

        with _LOCK:
            RUNS[run_id]["articles"].append(record)

    _publish(run_id, status="done", stage="Autonomous run complete",
             elapsed=round(time.perf_counter() - started, 1))


def _explain(exc: Exception) -> str:
    """Turn a provider exception into something a demo audience can act on."""
    reason = str(exc)
    if "RESOURCE_EXHAUSTED" in reason or "429" in reason or "quota" in reason.lower():
        return ("Model quota exhausted for this key. Use a model with available "
                "quota or enable billing for the provider.")
    if any(k in reason for k in ("API_KEY_INVALID", "PERMISSION_DENIED", "401", "403")):
        return "Provider credentials are invalid or lack access — check the project .env"
    return f"{type(exc).__name__}: {reason[:200]}"


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/api/health", tags=["system"])
def health():
    """Report which cognitive provider this instance is wired to."""
    return {"status": "online", "provider": LLM_PROVIDER, "model": LLM_MODEL}


@app.post("/api/run", tags=["engine"], status_code=202)
def start_run(request: RunRequest):
    """Start an autonomous research run. Returns immediately with a run id."""
    query = screen_input(request.query)
    run_id = uuid.uuid4().hex[:12]

    with _LOCK:
        RUNS[run_id] = {
            "id": run_id,
            "query": query,
            "status": "running",
            "stage": "Initialising cognitive engine",
            "plan": None,
            "total": None,
            "fetch_ms": None,
            "elapsed": None,
            "articles": [],
            "error": None,
        }

    threading.Thread(
        target=_execute, args=(run_id, query, request.count), daemon=True
    ).start()
    return {"run_id": run_id}


@app.get("/api/run/{run_id}", tags=["engine"])
def get_run(run_id: str):
    """Poll a run. Completed articles appear here as soon as each one lands."""
    with _LOCK:
        run = RUNS.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Unknown run id.")
        return dict(run)


@app.get("/", include_in_schema=False)
def console():
    return FileResponse(STATIC_DIR / "index.html")
