# Multi-Agent AI Cognitive Orchestrator

> A Python-based intelligence engine designed to coordinate autonomous cognitive tasks — retrieving open-source information, reasoning beyond what is directly written, and synthesising strategic intelligence briefs.

---

## Overview
This repository houses the core execution engine, data pipelines, structural schemas and web console required to run the orchestrator. It is built to seamlessly manage the flow of data, maintain agent states, and execute delegated tasks efficiently.

This is **not** a summarizer. The emphasis is on autonomous retrieval and progressive analysis: identifying trends, recurring institutions, policy shifts and hidden relationships across sources.

---

## Documentation

**Start with [`docs/STATE.md`](docs/STATE.md)** — one page saying where the
project actually stands, what is honestly weak, the invariants that must not be
broken, and the next action. Everything else is reference.

| | |
|---|---|
| [`docs/STATE.md`](docs/STATE.md) | **the resume point** — current state, weaknesses, next step |
| [`DEMO_RUNBOOK.md`](DEMO_RUNBOOK.md) | what metadata is recorded, how improvement is measured, where the leverage is, how to run the demo |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | pipeline, invariants, module map, model roster |
| [`docs/ARCHITECTURE_EVOLUTION.md`](docs/ARCHITECTURE_EVOLUTION.md) | the ten-sprint plan and the current→target delta |
| [`docs/DATABASE.md`](docs/DATABASE.md) | schema, migrations, useful queries |
| [`docs/API.md`](docs/API.md) | endpoint reference |
| [`docs/DECISION_LAYER.md`](docs/DECISION_LAYER.md) | how routing decides what deserves reasoning |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | setup, tests, dependency policy, troubleshooting |
| [`CONTEXT.md`](CONTEXT.md) | change log — history, not present state |

---

## Architecture

The system enforces a strict boundary between deterministic data handling and non-deterministic cognition. This separation is the central design thesis, and everything else follows from it.

```text
                        +------------------+
   Browser / client --->|     api.py       |  service boundary + guardrails
                        |    (FastAPI)     |
                        +--------+---------+
                                 |
              +------------------+------------------+
              v                                     v
    +-------------------+               +------------------------+
    |   pipeline.py     |               |      engine.py         |
    |  DETERMINISTIC    |-- Article --> |  NON-DETERMINISTIC     |
    |  Steps 1-2        |               |  Steps 3-4 (LangGraph) |
    +---------+---------+               +-----------+------------+
              |                                     |
              +------------------+------------------+
                                 v
                          +-------------+
                          |  schema.py  |  shared Pydantic contracts
                          +-------------+
```

* **Engine (`engine.py`):** Handles the core cognitive loop, shared agent state, and task delegation as a LangGraph execution graph.
* **Pipeline (`pipeline.py`):** Manages deterministic retrieval, deduplication and cleaning of incoming data.
* **Schema (`schema.py`):** Ensures strict data validation and structured outputs across the multi-agent system.
* **API (`api.py`):** The service boundary between any frontend and the engine, and the guardrail chokepoint.

### The four steps

| Step | Layer | What happens |
|------|-------|--------------|
| 0 · Query Understanding | Cognitive | Read the natural-language request into a `SearchPlan` — optimized search terms, intent, forecast flag |
| 1 · Retrieval | Deterministic | Fetch fresh, query-driven news — Google News RSS (primary) + NewsAPI (secondary) |
| 2 · Preprocessing | Deterministic | Deduplicate, extract metadata, clean into `ProcessedArticle` |
| 3 · Intelligent Research | Cognitive | Read between the lines into structured `ResearchNotes` |
| 4 · Analysis | Cognitive | Synthesise what happened, why it matters, what follows |

Steps 3 and 4 are LangGraph nodes sharing a typed `EngineState`. As of **v0.8** the graph is **cyclic**: a critic node grades the drafted brief and, when it catches a fabricated claim, loops back to the analysis node to rewrite it — the self-correction step that turns the pipeline into a genuine agent. This is the foundation for the full multi-agent decomposition.

### Why LangGraph rather than MapReduce

MapReduce applies static functions to data chunks in parallel — deterministic by construction. Intelligence is not: it loops, routes and reconsiders based on what it finds. LangGraph provides shared state and a dynamic execution graph, so the system can later decide *on its own* to investigate an entity further. That branching, stateful control flow is what a multi-agent architecture requires and what MapReduce structurally cannot express.

---

## Project Structure
```text
.
├── .claude/                  # Local workspace settings
├── intel_engine/        # Core Intelligence Engine
│   ├── query_planner.py      # Cognitive query understanding (Step 0)
│   ├── pipeline.py           # Deterministic, query-driven retrieval (Steps 1-2)
│   ├── relevance.py          # Deterministic relevance gate (screens before cognition)
│   ├── engine.py             # LangGraph cognitive engine (Steps 3-4)
│   ├── vision.py             # Local VLM: reads each article's lead image
│   ├── store.py              # SQLite provenance + training dataset
│   ├── schema.py             # Pydantic models and shared graph state
│   ├── api.py                # FastAPI service layer + guardrail chokepoint
│   ├── main.py               # CLI entry point (demo fallback)
│   ├── run_demo.ps1          # One-command launcher
│   └── static/               # Zero-dependency web console
│       ├── index.html        #   structure
│       ├── styles.css        #   presentation
│       └── app.js            #   behaviour (HTTP client)
├── models/                   # Ollama Modelfiles for the CPU-pinned local models
├── DEMO_RUNBOOK.md           # Pre-flight, demo narrative, failure recovery
├── architecture.md           # Bottom-up architecture + block diagram
├── explanation.md            # Plain-language walkthrough (input→output, file by file)
├── local_model.md            # Local sarvam-30b + fine-tuning plan
├── .env                      # Environment variables (ignored in Git)
├── .env.example              # Template — copy to .env
├── .gitignore                # Git exclusion rules
├── requirements.txt          # Pinned dependencies
├── CONTEXT.md                # Architecture notes, constraints, change log
└── README.md                 # Project documentation
```

---

## Setup and Installation

Requires **Python 3.12**.

**1. Clone the repository**
```bash
git clone https://github.com/BhargavaKandala/Multi-Agent-AI-Cognitive-Orchestrator.git
cd Multi-Agent-AI-Cognitive-Orchestrator
```

**2. Set up the virtual environment**
```bash
cd intel_engine
python -m venv venv
```

**3. Activate it**
```bash
.\venv\Scripts\activate      # Windows
source venv/bin/activate     # Linux / macOS
```

**4. Install dependencies**
```bash
pip install -r ../requirements.txt
```

**5. Configure environment variables**

Copy `.env.example` to `.env` in the **root** directory and fill in your keys:

| Key | Source | Required |
|-----|--------|----------|
| `NEWS_API_KEY` | https://newsapi.org | Always (secondary retrieval source) |
| `SARVAM_API_KEY` | https://dashboard.sarvam.ai | Only when a role points at hosted Sarvam (reasoner fallback / fast-demo) |

As of **v0.5** the engine is **local-first**: the default models run locally via
[Ollama](https://ollama.com) at zero API cost, and a model is chosen **per role**
entirely in `.env` — no code change. Local ↔ hosted ↔ fine-tuned is a
configuration switch.

| Role | Default | Notes |
|------|---------|-------|
| `EXTRACTOR_*` | `ollama` / `llama3` | Query planning + research notes (frequent, cheap) |
| `REASONER_*` | `ollama` / `llama3` | The final brief; **auto-falls back to hosted Sarvam** on failure |

For a fast demo, keep extraction local and put the brief on Sarvam:
`REASONER_PROVIDER=sarvam`, `REASONER_MODEL=sarvam-30b`. See `PROJECT_DOCUMENTATION.md` §9.

---

## Usage

### Web console (primary)
```bash
cd intel_engine
.\venv\Scripts\python.exe -m uvicorn api:app --port 8000
```

Open **http://127.0.0.1:8000** — or run `.\run_demo.ps1`, which starts the server and opens the browser for you.

Results render **progressively**: each source appears the moment its analysis completes, rather than blocking the page for the whole run.

### CLI
```bash
python intel_engine/main.py
```

### API

Interactive documentation is generated automatically at **http://127.0.0.1:8000/docs**.

| Endpoint | Purpose |
|----------|---------|
| `POST /api/run` | Start a run — `{"query": "...", "count": 3}` returns `{"run_id": "..."}` |
| `GET /api/run/{id}` | Poll a run; completed sources appear as they land |
| `GET /api/health` | Reports the per-role models and the local dataset size |

---

## Performance

Local `llama3-cpu` (this laptop's GPU runner is broken, so inference is CPU-only):

| Phase | Time |
|-------|------|
| Steps 1-2 — retrieval + full-text fetch | sub-second to a few seconds per source |
| Steps 3-4 — cognition, per source | ~1–3 min (full-text) |
| Verified full run, 1 full-text source | ~204 s |

The bottleneck is entirely model inference; the deterministic layer is sub-second. On a working GPU, or with the brief flipped to hosted Sarvam (a one-line `.env` change), per-source cognition drops to seconds.

---

## Extension Points

Future work attaches at three seams and nowhere else. See `CONTEXT.md` §6.

| Concern | Seam |
|---------|------|
| Model / provider | `get_llm()` in `engine.py`, driven by `.env` |
| Guardrails | `screen_input()` / `screen_output()` in `api.py` |
| Retrieval quality | `pipeline.py` |

Because the cognitive layer is model-agnostic, switching to a different provider, a fine-tuned checkpoint, or an on-prem open-weights model for air-gapped deployment is a configuration change rather than a rewrite.

---

## Known Limitations

Recorded honestly, with the intended fix.

- **Retrieval relevance.** Full article bodies are fetched (v0.5) and a deterministic **relevance gate** (v0.7) now scores every retrieved article against the search plan and drops the clearly off-topic ones *before* full-text fetch and cognition — the fix for the "semiconductor query → Nepal-floods article" failure. It is lexical (title + snippet term coverage), so a semantic/embedding upgrade using the already-present `nomic-embed-text` remains a future refinement for synonym-level matches.
- **No true social feeds yet.** "Immediate" today means fresh news, not X/Reddit chatter. The multi-source retriever is built so a social adapter is a drop-in addition in `pipeline.py`.
- **No verification layer.** Analysis is grounded in the retrieved source, but claims are not independently fact-checked. A Verifier node is the planned addition, and the graph is structured to accept one.
- **In-memory run store.** Runs are held in a process-local dictionary and do not survive a restart.

---

## Roadmap

1. ~~Full-text retrieval~~ (done, v0.5) + ~~deterministic relevance gate~~ (done, v0.7 — Steps 1-2)
2. ~~Local-first / on-prem model layer~~ (done, v0.5); fine-tune on the collected dataset
3. ~~Structured brief + visual dashboard~~ (done, v0.6 — facts-vs-synthesis, uncertainty note, source timeline)
4. ~~Cyclic Researcher ↔ Critic loop~~ (done, v0.8 — self-critique: critic grades the brief, loops back to rewrite on caught fabrication)
5. ~~Cross-source synthesis + citations~~ (done, v0.9 — one consolidated brief over all sources, every claim tagged `[Source N]` and click-traceable)
6. ~~Multimodal reading — SLM + LLM + VLM~~ (done, v0.10 — a local vision model reads each article's lead image as a second evidence channel, feeding notes, brief, critic and synthesis)
7. ~~Hardening + demo rehearsal~~ (done, v1.0 — audited failure paths, actionable errors, `DEMO_RUNBOOK.md`)
8. Full multi-agent decomposition: Retriever · Researcher · Verifier · Analyst · Critic *(post-v1.0)*
9. Fine-tune on the collected dataset, on a rented GPU once the corpus is mature *(post-v1.0)*

---

## Author

**Bhargava Kandala**
