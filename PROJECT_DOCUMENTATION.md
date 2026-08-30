# Autonomous Research Engine — Project Documentation

**Author:** Bhargava Kandala
**Current version:** v0.6 (structured brief + visual dashboard)
**Last updated:** 30 August 2026

This is the single, self-contained reference for the whole project: what it is,
how it is built, what each part does, how to run it, and where it is going. It
consolidates the detail spread across `explanation.md` (plain-language
walkthrough), `architecture.md` (bottom-up architecture), `local_model.md`
(model/hardware plan) and the `CONTEXT.md` change log.

---

## 1. What the project is

You type a question in plain English. The system works out what you actually
mean, retrieves **fresh** news for it from the web, reads the real article
content, and writes a structured **intelligence brief** — including what is
likely to happen next.

It is **not** a summariser. It understands intent, retrieves, reasons beyond
what is directly written (trends, institutions, hidden relationships, policy
implications), and synthesises. Every source it reads and every finding it
produces is saved to a local dataset with traceable provenance.

As of v0.5 the reasoning runs on a **local model by default** (no API tokens, no
network required), with a hosted model kept as an automatic fallback.

---

## 2. The central design idea

The system is split into two halves, and keeping them separate is the whole
design:

- **Deterministic half** — plain Python. Fetches and cleans data. The same input
  always gives the same output. No "thinking".
- **Cognitive half** — a **local LLM** (`llama3` via Ollama). Understands the
  request, researches each source, and writes the brief. This is the part that
  interprets and adapts.

Why it matters: an ordinary data pipeline runs fixed functions and cannot decide
to dig deeper or change course. Real analysis does exactly that. So the thinking
half is built on **LangGraph** — a graph that can branch and loop — while the
data half stays simple and predictable.

### Why LangGraph rather than MapReduce

MapReduce applies static functions to data chunks in parallel — deterministic by
construction. Intelligence is not: it loops, routes, and reconsiders based on
what it finds. LangGraph provides shared state and a dynamic execution graph, so
the system can later decide *on its own* to investigate an entity further. That
branching, stateful control flow is what a multi-agent architecture requires and
what MapReduce structurally cannot express. The graph is linear today
(research → analysis) and deliberately built to become cyclic.

---

## 3. Architecture at a glance

```text
                        +------------------+
   Browser / client --->|     api.py       |  service boundary + guardrails
                        |    (FastAPI)     |
                        +--------+---------+
                                 |
          +----------------------+----------------------+
          v                      v                      v
  +---------------+     +-----------------+     +----------------+
  | query_planner |     |   pipeline.py   |     |   engine.py    |
  |  Step 0       |     | DETERMINISTIC   |     | NON-DETERMIN.  |
  | (cognitive)   |     | Steps 1-2       |     | Steps 3-4      |
  +-------+-------+     +--------+--------+     +-------+--------+
          |                     |                      |
          |                     v                      v
          |               +----------+          +-------------+
          |               | store.py |          |  schema.py  |
          |               | dataset  |          |  contracts  |
          +---------------+----------+----------+-------------+
```

### The five stages

| Step | Layer | What happens |
|------|-------|--------------|
| 0 · Query understanding | Cognitive | Read the natural-language request into a `SearchPlan` — optimized search terms, intent, forecast flag |
| 1 · Retrieval | Deterministic | Fetch fresh, query-driven news — Google News RSS (primary) + NewsAPI (secondary) |
| 2 · Preprocessing + full text | Deterministic | Deduplicate, clean, and **fetch the real article body** into a `ProcessedArticle` |
| 3 · Intelligent research | Cognitive | Read between the lines into structured `ResearchNotes` (extractor model) |
| 4 · Analysis | Cognitive | Synthesise what happened, why it matters, what follows — the brief (reasoner model) |

Steps 3–4 are LangGraph nodes sharing a typed `EngineState`.

---

## 4. Components (file by file)

| File | Role |
|------|------|
| `intel_engine/api.py` | **The conductor.** FastAPI service boundary + guardrail chokepoint. Runs a request through Steps 0→4 on a background thread and publishes each source's result as it lands, so the UI renders progressively. Persists sources and findings via `store.py`. |
| `intel_engine/query_planner.py` | **Step 0.** Uses the *extractor* model to turn a plain-English request into a `SearchPlan` — concrete search terms + intent + a forecast flag — before any retrieval. |
| `intel_engine/pipeline.py` | **Steps 1–2 (deterministic).** Fetches fresh news for the planned terms (Google News RSS + NewsAPI), deduplicates and cleans, and **fetches the full article body** for the selected sources. |
| `intel_engine/engine.py` | **Steps 3–4 (cognitive).** The LangGraph engine. `research_node` (extractor) produces structured notes; `analysis_node` (reasoner) writes the brief. Holds the **per-role model factory** `get_llm(role)` and the reasoner's Sarvam fallback. |
| `intel_engine/store.py` | **The dataset layer (v0.5).** Standard-library `sqlite3`. Persists `documents` and `findings`, linked by `doc_id` for provenance. |
| `intel_engine/schema.py` | **Shared contracts.** Pydantic models (`SearchPlan`, `ProcessedArticle`, `ResearchNotes`) and the graph's typed state. The "shapes" every file passes to the next. |
| `intel_engine/main.py` | **CLI entry point.** Runs the same Steps 0→4 in the terminal instead of the browser — the demo fallback. |
| `intel_engine/static/` | **Zero-dependency web console.** `index.html` (structure), `styles.css` (presentation), `app.js` (behaviour — an HTTP client only, holds no engine logic). |

---

## 5. The local-first model layer (v0.5)

The engine picks a model **per role** rather than using one global model:

| Role | What it does | Default model | Cost |
|------|--------------|---------------|------|
| **extractor** | query planning + research-note extraction (frequent, cheap calls) | local `llama3` (Ollama) | free |
| **reasoner** | the final strategic brief | local `llama3`, **auto-fallback to hosted Sarvam** on failure | free |

**Why Ollama.** It is a separate local process reached over an OpenAI-compatible
HTTP endpoint (`http://localhost:11434/v1`). So the *same* `ChatOpenAI` code path
serves local Ollama, hosted Sarvam, or a future fine-tuned model — only the
`base_url` and model name change. It also adds **no new Python dependency**,
which matters because this machine's Windows Smart App Control blocks compiled
wheels.

**Structured output** uses `method="json_schema"` (grammar-constrained), which
small local models follow far more reliably than tool-calling.

**Hardware note.** This laptop's GPU runner is broken (`CUDA error: device kernel
image is invalid`), so local models run **CPU-pinned** via a variant created once:

```
ollama create llama3-cpu -f Modelfile
# Modelfile: FROM llama3:latest / PARAMETER num_gpu 0 / PARAMETER num_thread 8
```

Correct output, at CPU speed (~1–3 min/source). See §9 for the fast-demo switch.

---

## 6. Request lifecycle (one real example)

Request: *"CJP protest in India and the next steps of protestors and government."*

1. `static/app.js` sends the sentence to `api.py` (`POST /api/run`), which returns
   a run id immediately and does the slow work on a background thread.
2. `query_planner.py` (extractor model) returns search terms
   `["CJP protest India", "protestors government India"]`, intent, and
   `is_forecast = true`.
3. `pipeline.py` fetches today's articles for those terms, deduplicates, cleans,
   and downloads each selected article's full body.
4. Each fetched source is saved to the dataset (`store.upsert_document`) and
   tagged with a `doc_id`.
5. For each source, `engine.py` runs the research node (structured notes) then
   the analysis node (the brief); because Step 0 flagged a forecast, the brief
   explicitly covers likely next steps. The finding is saved
   (`store.save_finding`) linked by `doc_id`.
6. `api.py` publishes each finished brief; the page's poll loop renders it live.

---

## 7. Dataset and provenance

`store.py` persists to `intel_engine/data/engine.db` (gitignored):

- **`documents`** — `doc_id` (PK), source, url, title, published/ingested
  timestamps, originating query, content.
- **`findings`** — run id, `doc_id`, the structured notes (JSON), the brief, the
  model used, timestamp.

The `doc_id` foreign link is the **provenance**: any brief traces back to the
exact source it came from — the grounding-vs-synthesis distinction. This dataset
is also the **seed of a future fine-tuning set**: good runs accumulate as
structured data instead of vanishing into a prompt. `GET /api/health` reports
live counts. If no live articles are returned, an **offline fallback** reuses
recently stored documents so the engine still runs.

---

## 8. How to run

```powershell
# 1. Ensure the local model server is up and the model exists
ollama serve            # usually already running
ollama pull llama3      # once
#    (this machine also uses a CPU-pinned variant, llama3-cpu — see §5)

# 2. Start the engine
cd intel_engine
.\venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** (or `.\run_demo.ps1` to launch and open the
browser in one step). Interactive API docs are at **/docs**.

| Endpoint | Purpose |
|----------|---------|
| `POST /api/run` | Start a run — `{"query": "...", "count": 2}` returns `{"run_id": "..."}` |
| `GET /api/run/{id}` | Poll a run; completed sources appear as they land |
| `GET /api/health` | Reports the per-role models and the dataset size |

---

## 9. Configuration (`.env`)

The model strategy is driven entirely by `.env` — **no code change** to switch
local ↔ hosted ↔ fine-tuned.

```ini
# Fully local (default): free, ~1–3 min/source on CPU
EXTRACTOR_PROVIDER=ollama    EXTRACTOR_MODEL=llama3-cpu
REASONER_PROVIDER=ollama     REASONER_MODEL=llama3-cpu

# Fast demo / top quality: keep extraction local & free, put the brief on Sarvam
REASONER_PROVIDER=sarvam     REASONER_MODEL=sarvam-30b
```

| Key | Purpose |
|-----|---------|
| `OLLAMA_BASE_URL` | Local model endpoint (default `http://localhost:11434/v1`) |
| `EXTRACTOR_PROVIDER` / `EXTRACTOR_MODEL` | Model for query planning + research notes |
| `REASONER_PROVIDER` / `REASONER_MODEL` | Model for the final brief |
| `REASONER_FALLBACK_PROVIDER` / `REASONER_FALLBACK_MODEL` | Auto-fallback if the reasoner call fails |
| `SARVAM_API_KEY`, `SARVAM_BASE_URL` | Hosted-model credentials (only used when a role points at Sarvam) |
| `NEWS_API_KEY` | NewsAPI (secondary retrieval source) |
| `FETCH_FULLTEXT`, `FULLTEXT_CHARS` | Full-text fetch toggle and length cap (default on, 2000) |

Secrets live only in `.env`, which is gitignored; `.env.example` is the template.

---

## 10. Extension points

Future work attaches at these seams and nowhere else:

| Concern | Seam |
|---------|------|
| Model / provider | `get_llm(role)` in `engine.py`, driven by `.env` |
| Guardrails | `screen_input()` / `screen_output()` in `api.py` |
| Query understanding | `plan_search()` in `query_planner.py` |
| Retrieval quality | `pipeline.py` (new sources are drop-in `_fetch_*` methods) |
| Dataset / provenance | `store.py` |

Because the cognitive layer is model-agnostic, moving to a fine-tuned checkpoint
or a fully on-prem air-gapped deployment is a configuration change, not a rewrite.

---

## 11. Current capabilities and honest limits

**Works today:** plain-English query understanding; fresh, query-driven,
multi-source retrieval; full-article reading; local per-role inference at zero API
cost; a structured brief with forecast; a persistent dataset with provenance;
a dashboard that **separates grounded facts from model synthesis** with an
uncertainty note and a source timeline; progressive live UI; offline fallback.

**Limits (with intended fix):**

- **Local reasoning is slow on this laptop** — the GPU runner is broken, so the
  model runs CPU-only (~1–3 min/source). Fixing the GPU, or flipping the brief to
  hosted Sarvam, is a one-line change.
- **Retrieval relevance is still keyword-level** — full text is fetched, but the
  engine can still pick a loosely-related article; a relevance gate is future work.
- **Fresh *news*, not live social media yet** — a social source can drop into
  `pipeline.py` without touching anything else.
- **One-shot per article** — no self-critique loop yet; the graph is built to
  accept one (the path to a fuller multi-agent system).
- **In-memory run registry** — active runs live in a process-local dict and do
  not survive a restart (the *dataset* does persist).

---

## 12. Roadmap

1. ~~**Milestone 4 — structured brief + visual dashboard.**~~ **Done (v0.6):**
   each card separates grounded facts from model synthesis, with an uncertainty
   note and an inline source timeline.
2. **Self-critique loop.** A critic node that grades the brief and routes back to
   research on failure — the first real use of LangGraph's cycles.
3. **Cross-source synthesis.** One consolidated brief over all sources
   (corroboration, contradiction, forecast) instead of one brief per article.
   This is what makes claim-level source citations worthwhile.
4. **Relevance gate.** A deterministic check so a loosely-related article is
   dropped before analysis (addresses the current keyword-level relevance limit).
5. **Local + fine-tuned model.** LoRA fine-tune an open-weights model on the
   accumulated dataset; serve it on-prem for a fully air-gapped pipeline.

---

## 13. Version history

| Version | Date | Highlights |
|---------|------|-----------|
| v0.1 | 2026-07-21 | Multi-agent cognitive orchestrator (initial engine + schema) |
| v0.3 | 2026-07-24 | Sarvam integrated as the primary cognitive provider |
| v0.4 | 2026-07-24 | Query-driven cognitive retrieval + multi-source freshness |
| — | 2026-07-25 | UI split into HTML/CSS/JS; plain-language walkthrough + local-model plan |
| — | 2026-07-29 | Dead code trimmed; plain-English comments across the codebase |
| v0.5 | 2026-08-18 | Local-first: per-role local models, full-text retrieval, SQLite dataset + provenance |
| **v0.6** | **2026-08-30** | **Structured brief + visual dashboard: grounded-facts vs synthesis split, uncertainty note, source timeline, polish pass** |

---

*Companion documents: `explanation.md` (plain-language walkthrough),
`architecture.md` (bottom-up architecture), `local_model.md` (model/hardware
plan), `CONTEXT.md` (change log and architectural rules).*
