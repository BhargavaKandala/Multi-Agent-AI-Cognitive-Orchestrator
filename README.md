# Multi-Agent AI Cognitive Orchestrator

> A Python-based intelligence engine designed to coordinate autonomous cognitive tasks — retrieving open-source information, reasoning beyond what is directly written, and synthesising strategic intelligence briefs.

---

## Overview
This repository houses the core execution engine, data pipelines, structural schemas and web console required to run the orchestrator. It is built to seamlessly manage the flow of data, maintain agent states, and execute delegated tasks efficiently.

This is **not** a summarizer. The emphasis is on autonomous retrieval and progressive analysis: identifying trends, recurring institutions, policy shifts and hidden relationships across sources.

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

Steps 3 and 4 are LangGraph nodes sharing a typed `EngineState`. The graph is linear today and deliberately built to become cyclic — a Researcher/Critic loop is the designed path to a full multi-agent system.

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
│   ├── engine.py             # LangGraph cognitive engine (Steps 3-4)
│   ├── schema.py             # Pydantic models and shared graph state
│   ├── api.py                # FastAPI service layer + guardrail chokepoint
│   ├── main.py               # CLI entry point (demo fallback)
│   ├── run_demo.ps1          # One-command launcher
│   └── static/               # Zero-dependency web console
│       ├── index.html        #   structure
│       ├── styles.css        #   presentation
│       └── app.js            #   behaviour (HTTP client)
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
| `NEWS_API_KEY` | https://newsapi.org | Always |
| `SARVAM_API_KEY` | https://dashboard.sarvam.ai | When `LLM_PROVIDER=sarvam` (default) |
| `GOOGLE_API_KEY` | https://aistudio.google.com/apikey | Only when `LLM_PROVIDER=gemini` (fallback) |

The cognitive provider is selected entirely in `.env` — no code change:

| `LLM_PROVIDER` | `LLM_MODEL` | Notes |
|----------------|-------------|-------|
| `sarvam` (default) | `sarvam-30b` | Sovereign, OpenAI-compatible. `sarvam-105b` available for deeper reasoning at ~1.6× output cost. |
| `gemini` | `gemini-flash-latest` | Fallback / demo parachute. |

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
| `GET /api/health` | Reports the active cognitive provider |

---

## Performance

Measured on `gemini-flash-latest`:

| Phase | Time |
|-------|------|
| Steps 1-2 — retrieval + preprocessing | ~0.5–1.3 s |
| Steps 3-4 — cognition, per source | ~35–45 s |
| Full run, 3 sources | ~2 min |

The bottleneck is entirely model inference; the deterministic layer is sub-second. Sources are independent, so throughput scales horizontally with model replicas.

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

- **Source depth.** Google News RSS and NewsAPI return headlines and short snippets, not full article bodies, so the cognitive layer reasons over a teaser. Freshness and query-relevance are handled (v0.4); full-text retrieval is the next depth upgrade.
- **No true social feeds yet.** "Immediate" today means fresh news, not X/Reddit chatter. The multi-source retriever is built so a social adapter is a drop-in addition in `pipeline.py`.
- **No verification layer.** Analysis is grounded in the retrieved source, but claims are not independently fact-checked. A Verifier node is the planned addition, and the graph is structured to accept one.
- **In-memory run store.** Runs are held in a process-local dictionary and do not survive a restart.

---

## Roadmap

1. Full-text retrieval + deterministic relevance gate (Steps 1-2)
2. Provider swap for sovereign / on-prem deployment
3. Guardrails at the service boundary
4. Cyclic Researcher ↔ Critic loop
5. Full multi-agent decomposition: Retriever · Researcher · Verifier · Analyst · Critic

---

## Author

**Bhargava Kandala**
