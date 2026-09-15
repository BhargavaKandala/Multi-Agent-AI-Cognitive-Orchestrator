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

import os
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from pipeline import DataPipeline
from engine import (research_engine, synthesize_across_sources, active_models,
                    warm_up, REASONER_MODEL)
from query_planner import plan_search
from schema import ProcessedArticle
import relevance
import vision
import store

# How many extra candidates to retrieve beyond `count` so the relevance gate has
# room to drop off-topic sources and still deliver `count` on-topic ones.
RELEVANCE_OVERFETCH = int(os.getenv("RELEVANCE_OVERFETCH", "3"))

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="Autonomous Research Engine",
    description=(
        "Autonomous information retrieval and progressive analysis. "
        "Deterministic data pipeline (Steps 1-2) feeding a LangGraph "
        "cognitive engine (Steps 3-4)."
    ),
    version="0.10",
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
# classification, PII(Personal Identifiable Information) screening and refusal policies attach at these two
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
        default=2, ge=1, le=5,
        description="Number of articles to carry through the cognitive graph. "
                    "Default 2 keeps a local-CPU demo responsive.",
    )


# ---------------------------------------------------------------------------
# Background execution
# ---------------------------------------------------------------------------

def _publish(run_id: str, **fields):
    with _LOCK:
        RUNS[run_id].update(fields)


def _execute(run_id: str, query: str, count: int):
    """Run the full workflow in the background, saving results as they land.

    This is the conductor. It calls the other files in order:
      Step 0  query_planner.plan_search(query)      -> understand the question
      Steps 1-2  pipeline.fetch_news(search terms)  -> fetch + clean fresh news
      Steps 3-4  research_engine.invoke(article)    -> the LLM writes each brief
    After each source finishes it is stored in RUNS[run_id], which is exactly
    what the page's poll() loop reads back.
    """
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
    #
    # Retrieval over-fetches a few extra candidates and skips full-text
    # enrichment; the relevance gate (Step 2.5) then screens on the cheap RSS
    # snippet, and only the on-topic survivors get their full body fetched. This
    # both fixes the "off-topic article reaches the engine" failure and avoids
    # paying the full-text cost for sources we are about to drop.
    try:
        pipeline = DataPipeline()
        t0 = time.perf_counter()
        candidates = pipeline.fetch_news(
            plan.search_queries, page_size=count + RELEVANCE_OVERFETCH, enrich=False
        )
        if candidates:
            kept, rel_report = relevance.filter_relevant(candidates, plan, keep=count)
            articles = pipeline.enrich(kept)   # full-text only the on-topic winners
            near = rel_report.get("near", 0)
            _publish(run_id, relevance=rel_report,
                     stage=(f"Screened {rel_report['evaluated']} sources → "
                            f"analysing {rel_report['analysed']} on-topic"
                            + (f" + {near} near match" if near else "")
                            + f", dropped {rel_report['dropped']} off-topic"))
        else:
            articles = []
        fetch_ms = (time.perf_counter() - t0) * 1000
    except Exception as exc:
        _publish(run_id, status="error", stage="Retrieval failed",
                 error=f"{type(exc).__name__}: {exc}")
        return

    if not articles:
        # Offline fallback: no live results (no network / rate-limited) — reuse
        # whatever we already stored locally so the engine can still run.
        cached = store.recent_documents(limit=count)
        if cached:
            articles = [ProcessedArticle(title=c["title"], source=c["source"],
                                         url=c["url"], published_at=c["published_at"],
                                         content=c["content"], doc_id=c["doc_id"])
                        for c in cached]
            _publish(run_id, stage=f"Offline: reusing {len(articles)} stored sources")
        else:
            _publish(run_id, status="error", stage="No sources retrieved",
                     error="No live articles and nothing in the local store yet.")
            return

    # Persist every fetched source to the local dataset and tag it with its
    # provenance id, so a brief can later be traced back to its exact source.
    for art in articles:
        art.doc_id = store.upsert_document(art, query=query)

    _publish(run_id, total=len(articles), fetch_ms=round(fetch_ms, 1),
             stage=f"Retrieved {len(articles)} unique sources")

    # Steps 3 & 4 — non-deterministic cognition, one article at a time.
    for idx, article in enumerate(articles, 1):
        # Vision budget: reading an image is the most expensive single step on a
        # CPU-only box, so only the first VISION_MAX_IMAGES sources get one. This
        # bounds vision's cost to a constant per run instead of letting it scale
        # with source count — the difference between a demo and a coffee break.
        vision_ok = vision.VISION_ENABLED and idx <= vision.VISION_MAX_IMAGES
        stage = f"Analysing source {idx} of {len(articles)}"
        if vision_ok and article.image_url:
            stage += " (reading its image)"
        _publish(run_id, stage=stage)

        record = {
            "index": idx,
            "doc_id": article.doc_id,          # provenance: ties back to the stored source
            "title": article.title,
            "source": article.source,
            "url": article.url,
            "published_at": article.published_at,
            "image_url": article.image_url,    # lead image the VLM was offered
            "visual": None,                    # what the VLM actually read off it
            "notes": None,
            "analysis": None,
            "critique": None,                  # self-critic's verdict on the brief
            "revisions": 0,                    # how many times the critic sent it back
            "seconds": None,
            "error": None,
        }

        t1 = time.perf_counter()
        try:
            # THIS CALL IS WHERE THE LLM ACTUALLY RUNS. research_engine lives in
            # engine.py; .invoke() runs the two LLM stages (research → analysis)
            # for this one article and returns the notes + the finished brief.
            output = research_engine.invoke({
                "user_query": query,        # the original question, kept in scope
                "article": article,         # the one source being analysed now
                "research_notes": None,     # filled by the research stage
                "final_analysis": None,     # filled by the analysis stage
                "critique": None,           # filled by the self-critic
                "revision": 0,              # analysis-pass counter (bounds the loop)
                "visual": None,             # filled by the vision node
                "vision_ok": vision_ok,     # this source's share of the image budget
            })
            # What the vision model read off the lead image, if it looked at all.
            visual = output.get("visual")
            record["visual"] = visual.model_dump() if visual else None
            notes = output["research_notes"]
            record["notes"] = notes.model_dump() if notes else None
            record["analysis"] = screen_output(output["final_analysis"] or "")
            # Self-critique results, for the console to show the agent checking itself.
            critique = output.get("critique")
            record["critique"] = critique.model_dump() if critique else None
            # revision counts analysis passes (>=1); revisions = passes beyond the first.
            record["revisions"] = max(output.get("revision", 1) - 1, 0)
            # Persist the analysed source to the dataset, linked by doc_id.
            store.save_finding(run_id, article.doc_id, record["notes"],
                               record["analysis"], REASONER_MODEL)
        except Exception as exc:
            record["error"] = _explain(exc)
        record["seconds"] = round(time.perf_counter() - t1, 1)

        with _LOCK:
            RUNS[run_id]["articles"].append(record)

    # Step 5 — cross-source synthesis. Once every source has its own brief, fold
    # them into ONE consolidated, cited brief answering the request as a whole.
    # Only worthwhile with 2+ good sources; best-effort so a failure here never
    # loses the per-source results already shown.
    with _LOCK:
        good = [r for r in RUNS[run_id]["articles"] if not r.get("error")]
    if len(good) >= 2:
        _publish(run_id, stage="Synthesising across sources")
        synthesis = synthesize_across_sources(query, good)
        if synthesis:
            _publish(run_id, synthesis=synthesis)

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

@app.on_event("startup")
def _warm_up_on_start():
    """Pre-load the local model at boot (background) so the first query isn't cold.

    Runs in a daemon thread so server start never blocks on model loading, and is
    best-effort — if Ollama isn't up yet the model just loads on first use.
    """
    threading.Thread(target=warm_up, daemon=True).start()


@app.get("/api/health", tags=["system"])
def health():
    """Report the local models per task role and how big the dataset is."""
    return {"status": "online", "models": active_models(), "dataset": store.stats()}


@app.post("/api/run", tags=["engine"], status_code=202)
def start_run(request: RunRequest):
    """Start an autonomous research run. Returns immediately with a run id.

    THIS IS WHERE THE BROWSER'S QUESTION ARRIVES. When you click "Run Engine",
    app.js does `POST /api/run` and this function receives it. We do NOT make the
    caller wait ~40s for the LLM — instead we start the real work on a background
    thread (`_execute`) and immediately hand back a run id the page can poll.
    """
    query = screen_input(request.query)     # guardrail: validate before anything runs
    run_id = uuid.uuid4().hex[:12]           # a short ticket number for this run

    with _LOCK:
        RUNS[run_id] = {
            "id": run_id,
            "query": query,
            "status": "running",
            "stage": "Initialising cognitive engine",
            "plan": None,
            "relevance": None,
            "synthesis": None,
            "total": None,
            "fetch_ms": None,
            "elapsed": None,
            "articles": [],
            "error": None,
        }

    # Kick off the slow work (understand → fetch → LLM) in the background, so
    # this reply can return in milliseconds. `_execute` does the actual pipeline.
    threading.Thread(
        target=_execute, args=(run_id, query, request.count), daemon=True
    ).start()
    return {"run_id": run_id}                # the page uses this id to poll for results


@app.get("/api/run/{run_id}", tags=["engine"])
def get_run(run_id: str):
    """Poll a run. Completed articles appear here as soon as each one lands.

    The page's poll() loop hits this every 1.2s. We just hand back the current
    state of the run — including any sources that have finished so far.
    """
    with _LOCK:
        run = RUNS.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Unknown run id.")
        return dict(run)


@app.get("/", include_in_schema=False)
def console():
    # Serve the web page itself (index.html) when someone opens the site root.
    return FileResponse(STATIC_DIR / "index.html")
