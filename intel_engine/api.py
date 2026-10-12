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
                    warm_up, REASONER_MODEL, reason as engine_reason)
from query_planner import plan_search
from schema import ProcessedArticle
import relevance
import vision
# Sprint 1 (v2): persistence moved from the SQLite `store` module to the
# PostgreSQL-backed `storage` package. The package re-exports the same five
# functions with identical signatures, so this alias is the entire change
# required above the storage layer — which is the point of the sprint.
import storage as store
import scheduler
import domain
import connectors
import decision
import retrieval
import agents
import analytics
import geo
import intelligence

# How many extra candidates to retrieve beyond `count` so the relevance gate has
# room to drop off-topic sources and still deliver `count` on-topic ones.
RELEVANCE_OVERFETCH = int(os.getenv("RELEVANCE_OVERFETCH", "3"))

# Below this many characters a document was fetched but not really read, so
# analysing it costs a full reasoning pass and yields almost nothing. Found by
# the Sprint 8 analytics: 8 documents in the corpus sit under it, one at 14
# characters. The ingestion path has always rejected these; the run path did not.
MIN_ANALYSABLE_CHARS = int(os.getenv("MIN_ANALYSABLE_CHARS", "400"))

# Where the local model daemon lives — used only to make error messages
# actionable ("not reachable at <url>"), not to call it. The engine owns the calls.
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")

# Concurrency limit. On a CPU-only machine two runs do not go twice as fast — they
# contend for the same cores and both crawl, and a half-abandoned run is the known
# route into the zombie-inference trap that makes everything serialise. One at a
# time is therefore the honest default; raise it only on a machine with headroom.
MAX_CONCURRENT_RUNS = int(os.getenv("MAX_CONCURRENT_RUNS", "1"))

# How many finished runs to keep in memory. Each holds full article text, so an
# unbounded registry would grow the process across a long demo session.
MAX_RETAINED_RUNS = int(os.getenv("MAX_RETAINED_RUNS", "20"))

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="Autonomous Research Engine",
    description=(
        "Autonomous information retrieval and progressive analysis. "
        "Deterministic data pipeline (Steps 1-2) feeding a LangGraph "
        "cognitive engine (Steps 3-4)."
    ),
    version="1.0.2",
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


class ResearchRequest(BaseModel):
    question: str = Field(
        default="How is higher education funded and regulated in India?",
        description="Research question for the multi-agent pipeline.",
    )
    max_subquestions: int = Field(
        default=3, ge=1, le=5,
        description="Fan-out cap. Each sub-question costs one reasoning call.")
    parallel: bool = Field(
        default=True,
        description="Run the fan-out concurrently. Set false to compare timings.")
    revise: bool = Field(
        default=True,
        description=("Allow one revision pass when the grader finds a fixable "
                     "defect. A revision that does not improve the score is "
                     "discarded."))


class AskRequest(BaseModel):
    question: str = Field(
        default="What is India's education policy funding position?",
        description="Question to answer from the already-indexed corpus.",
    )
    top_k: int = Field(default=6, ge=1, le=20,
                       description="How many chunks to retrieve as context.")
    alpha: float = Field(default=0.7, ge=0.0, le=1.0,
                         description="1.0 pure semantic, 0.0 pure keyword.")


# ---------------------------------------------------------------------------
# Background execution
# ---------------------------------------------------------------------------

def _publish(run_id: str, **fields):
    with _LOCK:
        RUNS[run_id].update(fields)


def _execute(run_id: str, query: str, count: int):
    """Supervisor around the workflow: a run must ALWAYS reach a terminal status.

    `_workflow` below handles the failures it can name. This wrapper exists for
    the ones it cannot: any unexpected exception (a locked SQLite file, a bad
    model payload, a bug) used to kill the worker thread silently and leave the
    run marked "running" — so the console span forever with no error shown. The
    `finally` clause is deliberate belt-and-braces: even a failure inside the
    handler below cannot leave a run polling indefinitely.
    """
    try:
        # Open the run record before any work. It used to be created as a side
        # effect of the first saved analysis, so a run that retrieved nothing —
        # or failed early — left no trace, and `runs.query` was never written by
        # anything at all.
        store.begin_run(run_id, query=query)
    except Exception:
        pass        # the measurement record must never block the run

    try:
        _workflow(run_id, query, count)
    except Exception as exc:
        _publish(run_id, status="error", stage="Run failed unexpectedly",
                 error=_explain(exc))
    finally:
        with _LOCK:
            run = RUNS.get(run_id)
            if run is not None and run.get("status") == "running":
                run["status"] = "error"
                run["stage"] = "Run ended without completing"
                run["error"] = run.get("error") or (
                    "The run stopped before finishing. See the server log for the cause."
                )
            snapshot = dict(run) if run else {}

        # Close the run in the same place that guarantees a terminal status.
        # `finish_run` existed since Sprint 1 and was never called, which is why
        # every real run in the table still said "running" and carried neither a
        # source count nor an elapsed time. A history that cannot say which runs
        # succeeded cannot support any claim about improvement over time.
        try:
            store.finish_run(
                run_id,
                status=snapshot.get("status") or "error",
                source_count=snapshot.get("total"),
                elapsed_s=snapshot.get("elapsed"),
                metrics=snapshot.get("metrics"),
            )
        except Exception:
            pass
        _prune_runs()


def _workflow(run_id: str, query: str, count: int):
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
                 error=_explain(exc))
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
    # Bound before the try: the offline-fallback path skips the gate entirely,
    # and the screening precedence check below reads this unconditionally.
    candidates = []
    rel_report = None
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
                 error=_explain(exc))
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
    # Attribute these documents to the news source, so they carry a real
    # authority tier instead of defaulting to 5. Resolved once per run, and
    # wrapped: a missing registry row must not stop a run from storing its work.
    try:
        news_source_id = store.source_ids().get("News aggregate")
    except Exception:
        news_source_id = None

    for art in articles:
        art.doc_id = store.upsert_document(
            art, query=query, source_id=news_source_id, doc_type="news")

    _publish(run_id, total=len(articles), fetch_ms=round(fetch_ms, 1),
             stage=f"Retrieved {len(articles)} unique sources")

    # ---- retrieval metadata -------------------------------------------------
    #
    # What was fetched, how it scored, and what became of it — for EVERY
    # candidate, including the ones the gate threw away. Those discards are the
    # more informative half: without them, gate precision over time is not
    # measurable, and until now they were scored in memory and forgotten.
    #
    # Written here rather than at the end of the run so that a run which fails
    # during analysis still leaves a complete record of what it retrieved.
    try:
        enriched = {}
        for art in articles:
            if art.title:
                enriched[art.title] = art
        terms = " · ".join(plan.search_queries) if plan.search_queries else None
        rows_meta = []
        # report items arrive sorted best-score-first, so the index is the rank.
        items = (rel_report or {}).get("items") or []
        if not items:
            # Offline fallback, or a path with no gate report: the articles are
            # still real retrievals and are recorded without gate scores rather
            # than being dropped from the record entirely.
            items = [{"title": a.title, "source": a.source} for a in articles]
        for i, item in enumerate(items, 1):
            art = enriched.get(item.get("title"))
            rows_meta.append({
                "document_id": _document_id_for(art.doc_id) if art else None,
                "rank": i,
                "url": getattr(art, "url", None) or item.get("url"),
                "title": item.get("title"),
                "source_name": item.get("source"),
                "query": query,
                "search_terms": terms,
                "gate_score": item.get("score"),
                "gate_status": item.get("status"),
                "gate_matched": item.get("matched"),
                "content_chars": len(art.content or "") if art else None,
                # Whether full text was actually fetched. Enriching only the
                # winners is the main cost saving in retrieval, so it is worth
                # being able to count.
                "outcome": "enriched" if art else "not_enriched",
            })
        store.record_retrievals(run_id, rows_meta)
    except Exception:
        pass    # measurement must never fail a run that otherwise succeeds

    # Sprint 3 metrics. The goal is not "faster" — it is FEWER EXPENSIVE
    # REASONING CALLS WITHOUT LOSING IMPORTANT SOURCES, and that claim is only
    # checkable if both halves are counted.
    metrics = {
        "retrieved": len(candidates) if candidates else 0,
        "gate_kept": len(articles),
        "screened": 0, "analysed": 0, "skipped": 0,
        "classification_s": 0.0, "reasoning_s": 0.0, "extraction_s": 0.0,
        "findings_extracted": 0, "entities_created": 0,
        "relationships_written": 0,
    }

    # ---- Sprint 3: CLASSIFY, then choose what to analyse ---------------------
    #
    # Screening happens for EVERY document first, and only then is analysis
    # allocated. The first version of this made routing a veto, and a real run
    # screened three genuinely relevant education-funding articles into
    # "validate" and analysed NOTHING — fewer reasoning calls, every source lost.
    # That is precisely the failure this layer exists to avoid.
    #
    # So routing now sets PRIORITY, not permission. Only two outcomes actually
    # block the reasoner: a confidently off-topic document, and one flagged as
    # carrying instructions aimed at an AI. Everything else is analysed in
    # priority order up to the requested count, and if screening would leave the
    # run empty the best available document is analysed anyway — the same
    # honest fallback the deterministic relevance gate already uses.
    _publish(run_id, stage=f"Screening {len(articles)} sources")
    screened: list[tuple[int, object, object]] = []
    for idx, article in enumerate(articles, 1):
        t_screen = time.perf_counter()
        routing = decision.screen_document(article.content or "", topic=query)
        metrics["screened"] += 1
        metrics["classification_s"] += time.perf_counter() - t_screen
        metrics[f"route_{routing.route}"] = metrics.get(f"route_{routing.route}", 0) + 1
        try:
            intelligence.record_decisions(
                routing, run_id=run_id,
                document_id=_document_id_for(article.doc_id))
        except Exception:
            pass    # the audit row is valuable, not load-bearing
        screened.append((idx, article, routing))

    # THIN DOCUMENTS: fetched but not actually read.
    #
    # The Sprint 8 analytics found 8 documents short enough to be worthless —
    # 14, 93, 97 and 100 characters among them — each of which had cost a full
    # ~150s reasoning pass and produced near-nothing. The ingestion path already
    # rejects these; this path never did.
    #
    # Deliberately NOT a hard drop. Routing-as-veto once emptied an entire run,
    # so the rule mirrors the relevance gate's own: deprioritise, and only if
    # something better survives. A thin document is still analysed when it is
    # all there is, because a weak answer beats no answer and the length is
    # recorded either way.
    thin = [art for _i, art, _r in screened
            if len((art.content or "").strip()) < MIN_ANALYSABLE_CHARS]
    substantial = len(screened) - len(thin)
    if thin and substantial:
        thin_titles = {a.title for a in thin}
        for _idx, art, routed in screened:
            if art.title in thin_titles and routed.route != decision.routing.SKIP:
                routed.route = decision.routing.SKIP
                routed.reason = (
                    f"only {len((art.content or '').strip())} characters of text "
                    f"were extracted (floor {MIN_ANALYSABLE_CHARS}) — reading it "
                    f"would cost a full reasoning pass for almost no evidence, "
                    f"and {substantial} better source(s) survived")
                metrics["skipped_too_thin"] = metrics.get("skipped_too_thin", 0) + 1

    # PRECEDENCE: the deterministic gate outranks the classifier on relevance.
    #
    # Measured: the 3B labelled "TN firm on two-language policy, will defend
    # stand on Navodaya Vidyalaya: Education minister" as OFFTOPIC at 0.988
    # confidence. That is squarely on topic, and a confident false negative is
    # the most dangerous kind because confidence is exactly what routing trusts.
    #
    # relevance.py already scored these documents against the search plan, with
    # specificity weighting, deterministically, and kept them. Letting a small
    # model overturn that verdict is strictly worse than not asking. So a
    # document that CLEARED the gate cannot be skipped on the classifier's
    # opinion of relevance — the classifier may only deprioritise it. The skip
    # route still applies to documents the gate merely tolerated (its "near" and
    # "fallback" states), where no confident deterministic judgement exists.
    cleared_gate = set()
    if rel_report:
        for item in rel_report.get("items", []):
            if item.get("status") == "analysed" and item.get("title"):
                cleared_gate.add(item["title"])

    for _idx, art, routed in screened:
        if routed.route == decision.routing.SKIP and art.title in cleared_gate:
            routed.route = decision.routing.VALIDATE
            routed.reason = (
                "classifier said off-topic, but the deterministic relevance gate "
                "cleared this source — the gate outranks the classifier, so the "
                "document is deprioritised rather than skipped")
            metrics["gate_overrode_classifier"] = metrics.get(
                "gate_overrode_classifier", 0) + 1

    _PRIORITY = {decision.routing.DEEP: 0, decision.routing.VALIDATE: 1,
                 decision.routing.REVIEW: 2, decision.routing.SKIP: 3}
    BLOCKING = {decision.routing.SKIP}

    eligible = [s for s in screened if s[2].route not in BLOCKING
                and "injection" not in (s[2].reason or "")]
    eligible.sort(key=lambda s: (_PRIORITY.get(s[2].route, 9), s[0]))

    if not eligible and screened:
        # Everything was screened out. Analysing nothing is never the right
        # answer to "research this", so the best-ranked source is analysed and
        # the override is recorded rather than hidden.
        eligible = [screened[0]]
        _publish(run_id, screening_override=(
            "The decision layer rejected every source; the best-ranked one was "
            "analysed anyway so the run is not empty."))

    to_analyse = {s[0] for s in eligible[:count]}
    _publish(run_id, stage=(f"Screened {len(screened)} · analysing "
                            f"{len(to_analyse)}"))

    # Steps 3 & 4 — non-deterministic cognition, one article at a time.
    for idx, article, routing in screened:
        # Vision budget: reading an image is the most expensive single step on a
        # CPU-only box, so only the first VISION_MAX_IMAGES sources get one. This
        # bounds vision's cost to a constant per run instead of letting it scale
        # with source count — the difference between a demo and a coffee break.
        vision_ok = vision.VISION_ENABLED and idx <= vision.VISION_MAX_IMAGES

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
            "routing": None,                   # Sprint 3: why this source was/wasn't analysed
            "extraction": None,                # Sprint 3: findings drawn from it
            "seconds": None,
            "error": None,
        }

        record["routing"] = routing.as_dict()
        document_id = _document_id_for(article.doc_id)

        if idx not in to_analyse:
            # NOT discarded — stored, with the decision that explains it. The
            # document stays in the corpus and the reason stays answerable.
            metrics["skipped"] += 1
            record["seconds"] = 0.0
            with _LOCK:
                RUNS[run_id]["articles"].append(record)
            continue

        metrics["analysed"] += 1
        stage = f"Analysing source {idx} of {len(articles)}"
        if vision_ok and article.image_url:
            stage += " (reading its image)"
        _publish(run_id, stage=stage)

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
        metrics["reasoning_s"] += time.perf_counter() - t1

        # ---- Sprint 3: EXTRACT -> NORMALISE -> STORE -------------------------
        # Structured claims, drawn from the document that was just analysed and
        # written with every reference resolved. Best-effort: extraction failing
        # must not lose the analysis the run already produced.
        if not record["error"] and document_id is not None:
            _publish(run_id, stage=f"Extracting knowledge from source {idx}")
            t_ex = time.perf_counter()
            try:
                result, report, ex_model = intelligence.extract_from_document(
                    title=article.title, source=article.source,
                    text=article.content or "")
                persisted = intelligence.persist_extraction(
                    result, document_id=document_id, run_id=run_id,
                    extraction_model=ex_model)
                record["extraction"] = {
                    "proposed": report.proposed_findings,
                    "accepted": report.accepted_findings,
                    "rejected": report.proposed_findings - report.accepted_findings,
                    "relationships_proposed": report.proposed_relationships,
                    "relationships_accepted": report.accepted_relationships,
                    "persisted": persisted.as_dict(),
                    "rejections": report.rejections[:5],
                    "seconds": round(time.perf_counter() - t_ex, 1),
                }
                metrics["findings_extracted"] += persisted.findings_written
                metrics["entities_created"] += persisted.entities_created
                metrics["relationships_written"] += persisted.relationships_written
            except Exception as exc:
                record["extraction"] = {"error": _explain(exc)}
            metrics["extraction_s"] += time.perf_counter() - t_ex

        with _LOCK:
            RUNS[run_id]["articles"].append(record)

    # Step 5 — cross-source synthesis. Once every source has its own brief, fold
    # them into ONE consolidated, cited brief answering the request as a whole.
    # Only worthwhile with 2+ good sources; best-effort so a failure here never
    # loses the per-source results already shown.
    with _LOCK:
        records = list(RUNS[run_id]["articles"])
    good = [r for r in records if not r.get("error")]
    failed = [r for r in records if r.get("error")]

    # Only sources that were actually analysed have a brief to synthesise from.
    analysed = [r for r in good if r.get("analysis")]
    if len(analysed) >= 2:
        _publish(run_id, stage="Synthesising across sources")
        synthesis = synthesize_across_sources(query, analysed)
        if synthesis:
            _publish(run_id, synthesis=synthesis)

    # ---- Sprint 3: VERIFY ------------------------------------------------
    # Deterministic corroboration and contradiction over this run's findings.
    # No model involved: the support behind a claim is arithmetic over stored
    # provenance, and it must not change between two readings of the same data.
    _publish(run_id, stage="Corroborating findings")
    try:
        rows = store.run_finding_rows(run_id)
        corroborations = intelligence.assess_all(rows)
        conflicts = intelligence.detect(rows)
        intelligence.record_contradictions(conflicts)
        _publish(run_id, corroboration={
            "groups": [c.as_dict() for c in corroborations[:25]],
            "independently_corroborated": sum(
                1 for c in corroborations if c.status == intelligence.INDEPENDENT),
            "multi_source": sum(1 for c in corroborations
                                if c.status == intelligence.MULTI),
            "single_source": sum(1 for c in corroborations
                                 if c.status == intelligence.SINGLE),
            "contradictions": [c.as_dict() for c in conflicts[:25]],
        })
        metrics["findings_in_run"] = len(rows)
        metrics["contradictions"] = len(conflicts)
    except Exception as exc:
        _publish(run_id, corroboration={"error": _explain(exc)})

    elapsed = round(time.perf_counter() - started, 1)
    for key in ("classification_s", "reasoning_s", "extraction_s"):
        metrics[key] = round(metrics[key], 1)
    metrics["total_s"] = elapsed
    # The headline claim of the sprint, computed rather than asserted.
    metrics["reasoning_calls_avoided"] = metrics["skipped"]
    _publish(run_id, metrics=metrics)

    # The run-level verdict has to be honest. A run where every source failed used
    # to finish as "done" — the console showed a green tick above nothing at all,
    # which is the worst thing it could say in front of an audience. Failures share
    # a cause (the model server, a bad model name), so surface the first one.
    if failed and not good:
        _publish(run_id, status="error",
                 stage=f"No source could be analysed ({len(failed)} attempted)",
                 error=failed[0]["error"], elapsed=elapsed)
        return

    stage = "Autonomous run complete"
    if failed:
        stage += f" · {len(failed)} of {len(records)} sources failed"
    _publish(run_id, status="done", stage=stage, elapsed=elapsed)


def _document_id_for(doc_uid: str | None) -> int | None:
    """Resolve v1's provenance key to the internal document id.

    The engine path speaks in `doc_uid`; the intelligence tables join on
    `document_id`. Returning None rather than raising keeps a storage hiccup
    from aborting a run that has already done the expensive work.
    """
    if not doc_uid:
        return None
    try:
        from sqlalchemy import select
        from storage.db import engine as _engine
        from storage.models import documents as _documents
        with _engine().connect() as conn:
            return conn.execute(
                select(_documents.c.document_id)
                .where(_documents.c.doc_uid == doc_uid)).scalar_one_or_none()
    except Exception:
        return None


def _explain(exc: Exception) -> str:
    """Turn an exception into something a demo audience can act on.

    Ordered most-actionable first. The point is that whatever goes wrong mid-demo,
    the console says what to DO about it rather than showing a stack-trace
    fragment nobody can read from the back of a room.
    """
    reason = str(exc)
    name = type(exc).__name__
    blob = f"{name} {reason}".lower()

    # By far the most likely demo failure: the local model daemon isn't running.
    if any(k in blob for k in ("connection error", "connection refused",
                               "apiconnectionerror", "failed to establish",
                               "max retries exceeded", "newconnectionerror")):
        return (f"Local model server is not reachable at {OLLAMA_BASE_URL}. "
                "Start Ollama (or check OLLAMA_BASE_URL in .env) and run again.")
    # Second most likely: a model name in .env that isn't pulled on this machine.
    if "not found" in blob and ("model" in blob or "404" in blob):
        return ("The configured model is not installed. Run `ollama list` to see "
                "what is available, then fix the model name in .env.")
    if any(k in blob for k in ("timeout", "timed out", "readtimeout")):
        return ("The local model did not respond in time. On CPU this usually means "
                "a stalled inference — restart Ollama, then retry.")
    if "RESOURCE_EXHAUSTED" in reason or "429" in reason or "quota" in reason.lower():
        return ("Model quota exhausted for this key. Use a model with available "
                "quota or enable billing for the provider.")
    if any(k in reason for k in ("API_KEY_INVALID", "PERMISSION_DENIED", "401", "403")):
        return "Provider credentials are invalid or lack access — check the project .env"
    if "database is locked" in blob or "sqlite" in blob:
        return ("The local dataset is locked — another process is using "
                "data/engine.db. Close it and retry.")
    return f"{name}: {reason[:200]}"


def _prune_runs():
    """Keep the in-memory run registry bounded.

    Runs hold full article text, so an afternoon of demoing would otherwise grow
    the process without limit. Finished runs are dropped oldest-first; anything
    still running is never touched.
    """
    with _LOCK:
        if len(RUNS) <= MAX_RETAINED_RUNS:
            return
        finished = [rid for rid, r in RUNS.items() if r.get("status") != "running"]
        for rid in finished[:len(RUNS) - MAX_RETAINED_RUNS]:
            RUNS.pop(rid, None)


def _active_runs() -> int:
    with _LOCK:
        return sum(1 for r in RUNS.values() if r.get("status") == "running")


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
    # Scheduled domain ingestion. Off unless INGEST_SCHEDULE_ENABLED=1, because a
    # sweep firing mid-demo would compete with local inference for the same CPU.
    if scheduler.start():
        print("[ingest] scheduled sweeps every "
              f"{scheduler.INTERVAL_MINUTES} min")


@app.get("/api/health", tags=["system"])
def health():
    """Report the local models per task role and how big the dataset is."""
    # `database` is additive — the console renders `models` and `dataset` only, so
    # this changes nothing on screen. It exists because when the database is down,
    # /api/health is the first thing anyone checks, and it should say so plainly.
    db = store.healthcheck()
    dataset = store.stats() if db.get("connected") else {"documents": 0, "findings": 0}
    payload = {"status": "online", "version": app.version,
               "domain_name": domain.DOMAIN_NAME, "models": active_models(),
               "dataset": dataset, "database": db}
    if db.get("connected"):
        # Sprint 2: corpus composition and whether ingestion is actually running.
        # Both additive — the v1 console reads `models` and `dataset` only.
        payload["corpus"] = store.corpus_stats()
        payload["ingestion"] = scheduler.status()
    return payload


@app.post("/api/run", tags=["engine"], status_code=202)
def start_run(request: RunRequest):
    """Start an autonomous research run. Returns immediately with a run id.

    THIS IS WHERE THE BROWSER'S QUESTION ARRIVES. When you click "Run Engine",
    app.js does `POST /api/run` and this function receives it. We do NOT make the
    caller wait ~40s for the LLM — instead we start the real work on a background
    thread (`_execute`) and immediately hand back a run id the page can poll.
    """
    query = screen_input(request.query)     # guardrail: validate before anything runs

    # Refuse to start a second run on top of a live one. Accepting it would not
    # make the demo faster — both runs would fight for the same CPU cores — and it
    # is how a machine ends up with orphaned inference pinning every core.
    if _active_runs() >= MAX_CONCURRENT_RUNS:
        raise HTTPException(
            status_code=429,
            detail=("A run is already in progress. This engine runs one at a time "
                    "so a single run gets the whole CPU — wait for it to finish."),
        )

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
        # Copy the articles list too, not just the outer dict. Serialization happens
        # after this lock is released, and the worker thread appends to that list as
        # each source finishes — sharing it risks serialising a list mid-mutation.
        return {**run, "articles": list(run["articles"])}


# ---------------------------------------------------------------------------
# Corpus read models (v2 Sprint 2) — everything the dashboard renders.
#
# Read-only, backed entirely by the database. No endpoint here synthesises a
# figure the corpus cannot account for: if the platform has not ingested it,
# the response says so and the UI shows an empty state.
# ---------------------------------------------------------------------------

def _require_db() -> None:
    health = store.healthcheck()
    if not health.get("connected"):
        raise HTTPException(status_code=503, detail=health.get("error",
                                                              "Database unavailable."))


@app.get("/api/corpus/summary", tags=["corpus"])
def corpus_summary():
    """Composition, growth and ingestion state in one call."""
    _require_db()
    return {
        "domain": domain.DOMAIN_NAME,
        "corpus": store.corpus_stats(),
        "dataset": store.stats(),
        "activity": store.ingestion_activity(days=30),
        "ingestion": scheduler.status(),
    }


@app.get("/api/corpus/documents", tags=["corpus"])
def corpus_documents(doc_type: str | None = None, source: str | None = None,
                     q: str | None = None, limit: int = 50, offset: int = 0):
    """Paginated document listing, filterable by type, source and title."""
    _require_db()
    return store.list_documents(doc_type=doc_type, source=source, query=q,
                                limit=max(1, min(limit, 200)),
                                offset=max(0, offset))


@app.get("/api/corpus/sources", tags=["corpus"])
def corpus_sources():
    """The source registry: authority tier, licence, crawl policy, live counts."""
    _require_db()
    return {"sources": store.list_sources(),
            "declared": connectors.all_connector_specs()}


@app.get("/api/corpus/findings", tags=["corpus"])
def corpus_findings(limit: int = 12):
    """Most recent analysed findings, joined to their source document."""
    _require_db()
    return {"findings": store.recent_findings(limit=max(1, min(limit, 100)))}


# ---------------------------------------------------------------------------
# Intelligence layer (v2 Sprint 3)
#
# Every response carries provenance outward. `/api/intelligence/findings/{id}`
# exists specifically so "why does the system believe this?" is one call, not a
# trail the caller has to assemble from four.
# ---------------------------------------------------------------------------

@app.get("/api/intelligence/summary", tags=["intelligence"])
def intelligence_summary():
    """Counts, composition, and the decision layer's own status."""
    _require_db()
    return {"stats": store.intelligence_stats(),
            "decision": decision.provider_status(),
            "finding_types": intelligence.FINDING_TYPES,
            "entity_types": intelligence.ENTITY_TYPES,
            "predicates": intelligence.PREDICATES}


@app.get("/api/intelligence/findings", tags=["intelligence"])
def intelligence_findings(finding_type: str | None = None,
                          entity_id: int | None = None,
                          q: str | None = None,
                          limit: int = 50, offset: int = 0):
    """Structured claims, each with its document, source and entities."""
    _require_db()
    return store.list_findings(finding_type=finding_type, entity_id=entity_id,
                               query=q, limit=max(1, min(limit, 200)),
                               offset=max(0, offset))


@app.get("/api/intelligence/findings/{finding_id}", tags=["intelligence"])
def intelligence_finding(finding_id: int):
    """The full provenance trail behind one claim.

    Claim → document → source → URL, plus its entities, the other findings that
    corroborate it, any contradictions, and the decisions taken about its
    document. This endpoint IS the answer to "why do you believe this?".
    """
    _require_db()
    found = store.finding_provenance(finding_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Unknown finding id.")
    return found


@app.get("/api/intelligence/entities", tags=["intelligence"])
def intelligence_entities(entity_type: str | None = None,
                          q: str | None = None, limit: int = 60):
    """Canonical entities with their aliases — the normalisation made visible."""
    _require_db()
    return {"entities": store.list_entities(entity_type=entity_type, query=q,
                                            limit=max(1, min(limit, 200)))}


@app.get("/api/intelligence/relationships", tags=["intelligence"])
def intelligence_relationships(limit: int = 60):
    """Typed edges. Every one carries the count of documents supporting it."""
    _require_db()
    return {"relationships": store.list_relationships(limit=max(1, min(limit, 200)))}


@app.get("/api/intelligence/corroboration", tags=["intelligence"])
def intelligence_corroboration(limit: int = 40):
    """Corpus-wide corroboration, computed deterministically on read.

    Not cached and not precomputed: the support behind a claim is a function of
    what is currently stored, and a stale corroboration count is worse than none.
    """
    _require_db()
    rows = store.all_finding_rows()
    groups = intelligence.assess_all(rows)
    # The status buckets partition GROUPS (distinct claims), not findings: two
    # findings that normalise to the same statement_key are one claim with two
    # pieces of support. Reporting only `total_findings` beside them mixed
    # units — 16 findings next to 15 single_source reads as "one is
    # corroborated" when none is. Both totals are now named for what they count.
    return {
        "total_findings": len(rows),
        "distinct_claims": len(groups),
        "independently_corroborated": sum(
            1 for c in groups if c.status == intelligence.INDEPENDENT),
        "multi_source": sum(1 for c in groups if c.status == intelligence.MULTI),
        "single_source": sum(1 for c in groups if c.status == intelligence.SINGLE),
        "groups": [c.as_dict() for c in groups[:max(1, min(limit, 200))]],
    }


@app.get("/api/intelligence/semantic-corroboration", tags=["intelligence"])
def semantic_corroboration(floor: float | None = None, limit: int = 2000):
    """Claims that AGREE across sources despite being worded differently.

    The deterministic path (`/api/intelligence/corroboration`) groups by
    `statement_key`, which needs near-identical wording — 120 claims across 25
    documents produced zero matches there. This compares claim MEANING using the
    embedding model, which is the comparison a normalised key cannot make.

    **It runs alongside the deterministic path, not instead of it.** Four guards
    keep it from inventing confirmation, which would be far worse here than
    missing some:

    * a high similarity floor, set to err toward silence
    * different sources required — one outlet agreeing with itself is nothing
    * **figures must agree.** Two semantically identical claims with clashing
      numbers are a CONTRADICTION and are returned under `conflicts`, never as
      support
    * both statements, both sources and the score are always returned, so the
      judgement can be overruled

    **CALIBRATED, AND THE RESULT IS NEGATIVE — THIS IS AN INSPECTION TOOL, NOT
    A SIGNAL.** Swept over 312 embedded claims: every pair admitted at every
    usable floor was a false positive, all of the same shape — same subject,
    different assertion. "NEP 2020 gives importance to foundational literacy"
    and "NEP 2020 is a policy that claims to bring about changes" scored 0.942.

    The cause is the shared subject phrase dominating the vector, confirmed by
    measurement: stripping it drops similarity 0.14–0.29. That fix was tried and
    rejected, because it does not separate the classes either (false positive
    0.769, true agreement 0.800). Whole-statement, the ordering is **inverted** —
    a false positive at 0.942 beat a true agreement at 0.937. No threshold can
    work on a non-separating signal.

    So the default floor admits nothing, `calibrated` is returned `false`, and
    `/api/intelligence/corroboration` stays authoritative. Lower `floor`
    deliberately to inspect pairs; treat each as a candidate for human review.
    Nothing downstream reads this endpoint, by design.

    `409` when no claim has been embedded yet, with the command to fix it.
    """
    _require_db()
    stats = store.claim_embedding_stats()
    if not stats["embedded"]:
        raise HTTPException(
            status_code=409,
            detail=("No claim has been embedded yet, so there is nothing to "
                    "compare. Run `python -m corroborate_semantic --embed`."))
    rows = store.findings_with_embeddings(
        embedding_model=retrieval.expected_model(), limit=limit)
    out = intelligence.semantic_compare(rows, floor=floor).as_dict()
    out["claim_embedding_stats"] = stats
    out["calibrated"] = False
    out["authoritative_path"] = "/api/intelligence/corroboration"
    # A bare `calibrated: false` reads as "not done yet". It was done, and it
    # failed — a consumer deciding whether to trust these matches needs that,
    # not an absence.
    out["calibration"] = {
        "status": "measured_negative",
        "claims_swept": 312,
        "true_positives_found": 0,
        "finding": ("Every pair admitted at every usable floor was a false "
                    "positive: same subject, different assertion. A false "
                    "positive (0.942) outscored a true agreement (0.937), so "
                    "the classes are non-separable and no threshold fixes it."),
        "consequence": ("Default floor admits nothing. Use this to inspect "
                        "pairs, never as evidence that two sources agree."),
    }
    return out


@app.get("/api/intelligence/decisions", tags=["intelligence"])
def intelligence_decisions():
    """Routing policy and observed routing behaviour."""
    _require_db()
    stats = store.intelligence_stats()
    return {"provider": decision.provider_status(),
            "observed_routes": stats.get("decision_routes", {}),
            "decisions_recorded": stats.get("decisions", 0),
            "avg_latency_ms": stats.get("avg_decision_latency_ms")}


@app.get("/api/search", tags=["retrieval"])
def semantic_search(q: str, limit: int = 10, alpha: float = 0.7):
    """Hybrid search over embedded chunks — Sprint 4.

    `alpha` weights semantic against lexical: 1.0 is pure vector search, 0.0 is
    pure keyword. Both component scores are returned so a result can be
    explained rather than trusted.

    Vectors are compared only within ONE embedding model. Vectors from different
    models are not comparable, and mixing them yields scores that look plausible
    and mean nothing.
    """
    _require_db()
    if not q or not q.strip():
        raise HTTPException(status_code=400, detail="A query is required.")

    stats = store.chunk_stats()
    if not stats["embedded"]:
        return {"query": q, "hits": [], "index": stats,
                "note": ("Nothing is indexed yet. Run "
                         "`python -m index_corpus --limit 50` to chunk and embed "
                         "the stored documents.")}
    try:
        qvec = retrieval.embed_one(q).vector
    except retrieval.EmbeddingUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    rows = store.embedded_chunks(embedding_model=retrieval.expected_model())
    hits = retrieval.rank(q, rows, limit=limit, alpha=alpha, query_vector=qvec)
    return {
        "query": q,
        "alpha": alpha,
        "searched_chunks": len(rows),
        "index": stats,
        "hits": [h.as_dict() for h in hits],
    }


@app.post("/api/ask", tags=["retrieval"])
def ask_corpus(request: AskRequest):
    """Answer a question from the ACCUMULATED corpus — Sprint 5 (RAG).

    Distinct from `/api/run`, and the difference is the point of the sprint:
    `/api/run` fetches the web and analyses fresh articles, taking minutes.
    This reads only what the system has already stored and indexed, and answers
    in seconds. Everything the engine has ever read stops being inert.

    The answer is constrained to the retrieved passages, and citations are
    **validated against them**. A model can emit `[7]` when six passages were
    supplied; that citation is fabricated, and it is reported in
    `invalid_citations` rather than rendered as though it resolved.

    `refused: true` means the corpus did not support an answer. That is a
    successful outcome, not an error.
    """
    _require_db()
    question = screen_input(request.question)

    stats = store.chunk_stats()
    if not stats["embedded"]:
        raise HTTPException(
            status_code=409,
            detail=("Nothing is indexed yet, so there is nothing to answer from. "
                    "Run `python -m index_corpus --limit 50`."))
    try:
        qvec = retrieval.embed_one(question).vector
    except retrieval.EmbeddingUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    rows = store.embedded_chunks(embedding_model=retrieval.expected_model())
    hits = retrieval.rank(question, rows, limit=request.top_k,
                          alpha=request.alpha, query_vector=qvec)
    ctx = retrieval.build_context(hits)
    if ctx.is_empty:
        return {"question": question, "answer": "", "refused": True,
                "citations": [], "invalid_citations": [],
                "retrieved": 0, "index": stats,
                "note": "Nothing in the corpus matched this question."}

    t0 = time.perf_counter()
    try:
        raw = engine_reason(retrieval.build_prompt(question, ctx))
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=_explain(exc)) from exc
    text = getattr(raw, "content", None) or str(raw)
    answered = retrieval.validate(text, ctx)

    payload = answered.as_dict()
    payload.update({
        "question": question,
        "retrieved": len(hits),
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "index": stats,
    })
    return payload


@app.post("/api/research", tags=["agents"])
def multi_agent_research(request: ResearchRequest):
    """Multi-agent research over the stored corpus — Sprint 6.

    plan → (research + analyse) per sub-question → verify → synthesise.

    Two of the five agents call **no model at all**: the researcher (retrieval is
    arithmetic) and the verifier (what counts as adequately sourced must not
    itself be a guess). The response carries the full agent trace — every step,
    its model, its duration, and whether it failed.

    The graph is a DAG with a capped fan-out, so it cannot loop. Every agent is
    wrapped: one failing degrades the run rather than hanging it.

    `verification.grounded` states that every assertion resolves to a supplied
    passage. It is a claim about **sourcing, not truth**.
    """
    _require_db()
    question = screen_input(request.question)
    return agents.research(question, parallel=request.parallel,
                           max_subquestions=request.max_subquestions,
                           run_id=uuid.uuid4().hex[:12],
                           revise=request.revise)


@app.get("/api/analytics/overview", tags=["analytics"])
def analytics_overview():
    """Headline numbers, plus the composition behind them.

    `claims_with_multiple_sources` is the one that governs whether anything else
    can be trusted: while it is 0, nothing in the archive is corroborated.
    """
    _require_db()
    return {
        "overview": analytics.domain_overview(),
        "authority_mix": analytics.authority_mix(),
        "composition": analytics.composition_by_type(),
    }


@app.get("/api/analytics/trends", tags=["analytics"])
def analytics_trends(months: int = 12, days: int = 30):
    """Documents over time, ingestion over time, and quality over time.

    Document counts use the PUBLISHED date, not the retrieved date - published
    says something about the domain, retrieved only says when this project
    happened to look. Documents with no parsable date are counted separately
    rather than dropped into an arbitrary bucket.
    """
    _require_db()
    return {
        "published": analytics.documents_over_time(months=months),
        "ingested": analytics.ingestion_over_time(days=days),
        "quality": analytics.quality_over_time(),
    }


@app.get("/api/analytics/geography", tags=["analytics"])
def analytics_geography():
    """Findings by place, with coordinates where they are known.

    Coordinates come from a static gazetteer, never from a model: a model asked
    for a latitude returns a plausible number, which is wrong and confident.
    Rows that do not resolve keep `extraction_method='model'` and no point, so
    the gap stays visible.

    `mappable` is false while every stored location is country-level - a map
    would show exactly one marker, and saying so beats rendering a near-empty
    map and letting the viewer guess why.

    There are no boundary polygons, so a point map is supportable and a
    choropleth is not.
    """
    _require_db()
    return {"geography": analytics.geography(), "gazetteer": geo.stats()}


@app.get("/api/analytics/sources", tags=["analytics"])
def analytics_sources(max_chars: int = 400):
    """Every source with what it has contributed, plus documents too thin to use.

    `avg_chars` and `min_chars` are the quality signals. A document analysed on
    a hundred characters cost a full reasoning pass and produced almost nothing;
    this is the view that finds those.
    """
    _require_db()
    return {
        "sources": analytics.source_explorer(),
        "thin_documents": analytics.thin_documents(max_chars=max_chars),
        "thin_threshold_chars": max_chars,
    }


@app.get("/api/analytics/entities", tags=["analytics"])
def analytics_entity_graph(limit: int = 40):
    """Entities and the evidence-backed relationships between them.

    An edge with no evidence cannot appear, because it cannot exist.
    """
    _require_db()
    return analytics.entity_graph(limit=limit)


@app.get("/api/evaluations", tags=["quality"])
def list_evaluations(limit: int = 100):
    """Stored scores, oldest first - the quality-over-time series.

    Every score is produced by arithmetic over what the verifier counted. No
    model grades anything, so two identical runs grade identically.

    **What the numbers mean:** how well-sourced an answer is, NOT whether it is
    true. A confidently wrong claim carrying a real citation scores well here.

    Each row carries the `weights` that produced its composite. If the weights
    ever change, composites from before and after are not comparable, and
    `summary.weight_sets_seen` will show more than one so the discontinuity is
    visible rather than silent.
    """
    _require_db()
    history = store.evaluation_history(limit=limit)
    summary = store.evaluation_summary()
    weight_sets = {str(sorted((r.get("weights") or {}).items()))
                   for r in history if r.get("weights")}
    summary["weight_sets_seen"] = len(weight_sets)
    return {
        "summary": summary,
        "series": history,
        "note": ("Descriptive. These runs asked different questions over a "
                 "changing corpus, so this is not a controlled comparison. A "
                 "frozen evaluation set is what would license a claim of "
                 "improvement - see docs/STATE.md."),
    }


@app.get("/api/evaluations/defects", tags=["quality"])
def defect_breakdown(limit: int = 200):
    """Which defects occur most, and which agent each one routes to.

    This is the actionable view: it says where the system most often falls
    short, and therefore what is worth fixing next.
    """
    _require_db()
    counts: dict[str, int] = {}
    routes: dict[str, int] = {}
    examples: dict[str, str] = {}
    scored = 0
    for row in store.evaluation_history(limit=limit):
        scored += 1
        for d in (row.get("defects") or []):
            kind = d.get("kind", "unknown")
            counts[kind] = counts.get(kind, 0) + 1
            r = d.get("route") or "none"
            routes[r] = routes.get(r, 0) + 1
            examples.setdefault(kind, (d.get("detail") or "")[:140])
    return {
        "evaluations_examined": scored,
        "by_defect": dict(sorted(counts.items(), key=lambda kv: -kv[1])),
        "by_responsible_agent": dict(sorted(routes.items(), key=lambda kv: -kv[1])),
        "examples": examples,
        "vocabulary": list(agents.DEFECT_TYPES),
        "weights": agents.WEIGHTS,
    }


@app.get("/api/retrievals", tags=["measurement"])
def list_retrievals(run_id: str | None = None, gate_status: str | None = None,
                    limit: int = 100, offset: int = 0):
    """Retrieval metadata: what was fetched, how it scored, what became of it.

    Includes the candidates that were REJECTED — filter `gate_status=dropped` to
    see exactly what the gate refused and at what score.
    """
    _require_db()
    return {
        "summary": store.retrieval_summary(),
        "items": store.retrieval_rows(run_id=run_id, gate_status=gate_status,
                                      limit=limit, offset=offset),
    }


@app.get("/api/runs", tags=["measurement"])
def list_runs(limit: int = 50):
    """Run history with retained per-run metrics — the trend substrate.

    Runs with `metrics: null` predate measurement (anything before the metrics
    column existed, plus the 23 rows imported from the v1 store). That is
    reported as null rather than as zeroes, because "not measured" and "measured
    and found to be none" are different claims.
    """
    _require_db()
    return {"runs": store.run_history(limit=limit)}


@app.get("/api/metrics/trend", tags=["measurement"])
def metrics_trend(metric: str = "analysed", limit: int = 50):
    """One metric across completed runs, oldest first, ready to plot.

    Deliberately thin. It reports the series and its endpoints; it does NOT
    declare improvement. With a handful of runs over differing queries, any
    trend line here is descriptive, not evidence — see `docs/MEASUREMENT.md`
    for what would actually license that claim.
    """
    _require_db()
    history = [r for r in store.run_history(limit=limit) if r.get("metrics")]
    history.reverse()                       # oldest first, for plotting
    series = [
        {"run_id": r["run_id"], "started_at": r["started_at"],
         "query": r["query"], "value": r["metrics"].get(metric)}
        for r in history if r["metrics"].get(metric) is not None
    ]
    values = [s["value"] for s in series]
    return {
        "metric": metric,
        "points": len(series),
        "series": series,
        "first": values[0] if values else None,
        "last": values[-1] if values else None,
        "mean": round(sum(values) / len(values), 3) if values else None,
        # An explicit refusal to overclaim. Two points is a line, not a trend.
        "interpretable": len(values) >= 10,
        "note": ("Descriptive only. Runs differ in query, source count and "
                 "corpus size, so this series is not a controlled comparison."),
    }


@app.get("/", include_in_schema=False)
def console():
    # Serve the web page itself (index.html) when someone opens the site root.
    return FileResponse(STATIC_DIR / "index.html")
