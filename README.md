# Multi-Agent AI Cognitive Orchestrator

A working prototype of a **domain research-intelligence platform**. You ask it a
question about a subject it monitors. It finds real sources, decides which ones
are worth the expensive reading, pulls out specific facts, works out who and what
those facts are about, stores everything so the knowledge builds up over time,
and tells you how well-supported each fact actually is.

Every fact it stores can be traced back to the exact document it came from. That
is enforced by the database, not by good intentions — there is no way to save a
claim without saying where it came from.

The subject it monitors today is **education policy in India**. That is set in
one file (`domain.py`), not spread through the code.

**This is a prototype, not a product.** It runs on one machine, on the processor
rather than a graphics card, and the archive it has built so far is small. See
[What works and what doesn't](#what-works-and-what-doesnt) — nothing here is
oversold.

---

## Status

**All 10 sprints built.** Sprint 8 is partial and Sprint 10's experiment is
blocked on hardware — both documented honestly in `docs/STATE.md`. Branch `sprint-3-intelligence`; `main` holds the
older stable v1.0.2 demo.

| What | Where it stands |
|---|---|
| Storage | PostgreSQL 16 + PostGIS, 16 tables, 6 migrations |
| Sources | News, government portals, government PDF reports, research papers |
| Knowledge | 42 documents · 23 structured claims · 12 organisations · 8 relationships |
| Search | Keyword **and** meaning-based, over 54 indexed text chunks |
| Agents | 5 specialised roles; 2 of them use no AI at all |
| Quality | every agent run graded deterministically; scores stored and plottable |
| Geography | real gazetteer: 37 places, 36 states/UTs, coordinates from a lookup not a model |
| Dataset | versioned export with a declared quality floor; 3 examples cleared it |
| Baseline | extraction task measured: schema 0.67, entity F1 0.091 — the number a fine-tune must beat |
| Tests | 506 automated checks, all passing, none of which call an AI model |

---

## Documentation

**Start with [`docs/STATE.md`](docs/STATE.md)** — one page saying where the
project actually stands, what is weak, and what to do next.

| File | What it is |
|---|---|
| [`docs/STATE.md`](docs/STATE.md) | **the resume point** — current state, weaknesses, next step |
| [`documentation.md`](documentation.md) | plain-English story of how the project got here |
| [`explanation.md`](explanation.md) | plain-English tour of every file and what it does |
| [`DEMO_RUNBOOK.md`](DEMO_RUNBOOK.md) | how to run and demo it, what to learn next |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | the pipeline, the rules, the module map |
| [`docs/ARCHITECTURE_EVOLUTION.md`](docs/ARCHITECTURE_EVOLUTION.md) | the ten-sprint plan |
| [`docs/DATABASE.md`](docs/DATABASE.md) | tables, migrations, useful queries |
| [`docs/API.md`](docs/API.md) | every endpoint |
| [`docs/DECISION_LAYER.md`](docs/DECISION_LAYER.md) | how it decides what deserves deep reading |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | setup, tests, troubleshooting |
| [`CONTEXT.md`](CONTEXT.md) | change log — history, not current state |
| [`reports/`](reports/) | dated progress reports |

---

## The main idea

The system keeps a hard line between two kinds of work.

**Fixed rules** handle anything that must give the same answer every time:
deciding whether two spellings mean the same organisation, counting how many
different sources back a claim, spotting contradictions, and checking that
citations point at real documents. None of this asks an AI model. An archive
whose idea of "these are the same organisation" changes between runs is not an
archive — it is a pile of guesses.

**AI models** handle the parts that genuinely need judgement: understanding a
messy question, reading an article, pulling out facts, and writing the answer.

Cheap work always happens before expensive work. Properly reading one article
costs about 150 seconds on this machine. Deciding whether it is worth reading
costs about 2.5 seconds. So the cheap filters run first.

---

## Three ways to ask it something

This matters because they cost very different amounts of time.

```
POST /api/run        Fetches the web, reads new articles properly,
                     extracts facts, stores them.          ~8 minutes

POST /api/research   Five agents work over what is already stored:
                     plan → research → analyse → verify → answer.   ~45-90 seconds

POST /api/ask        One question, answered from the archive.   ~40-60 seconds
```

Only `/api/run` goes to the internet. The other two read what the system has
already collected — which is the point of building an archive at all.

---

## Quick start

You need **Python 3.12**, **Docker Desktop**, and **[Ollama](https://ollama.com)**.

**1. Get the code and install the Python packages**

```bash
git clone https://github.com/BhargavaKandala/Multi-Agent-AI-Cognitive-Orchestrator.git
cd Multi-Agent-AI-Cognitive-Orchestrator/intel_engine
python -m venv venv
.\venv\Scripts\activate          # Windows
pip install -r ../requirements.txt
```

**2. Build the AI models**

They all run on your own machine. Nothing is sent to the internet to be thought
about.

```bash
ollama pull llama3
ollama pull llama3.2:3b
ollama pull moondream
ollama pull nomic-embed-text

ollama create llama3-cpu      -f ../models/llama3-cpu.Modelfile
ollama create llama3.2-3b-cpu -f ../models/llama3.2-3b-cpu.Modelfile
ollama create moondream-cpu   -f ../models/moondream-cpu.Modelfile
ollama create nomic-embed-cpu -f ../models/nomic-embed-cpu.Modelfile
```

Every model is pinned to the processor (`num_gpu 0`) because the graphics driver
on this machine is broken for AI work — any model that tries to use the card
crashes.

**3. Copy `.env.example` to `.env`** in the project root. The defaults work; only
`NEWS_API_KEY` is needed for fetching news.

**4. Start it**

```bash
docker compose up -d                                    # the database
cd intel_engine
venv\Scripts\python.exe -m alembic upgrade head         # set up the tables
venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**.

**There is no build step.** The dashboard is plain JavaScript served straight
from `static/`. `npm run build` does not exist and would fail.

**Warm the models up** with one throwaway question first. The first run of the
day is slow because the models have to load.

### Filling the archive

```bash
venv\Scripts\python.exe -m ingest --limit 20          # collect documents
venv\Scripts\python.exe -m index_corpus --limit 50    # make them searchable
```

---

## Project layout

```
intel_engine/
  api.py              the only way into the engine; all requests pass through here
  domain.py           the subject being monitored — change it here and nowhere else
  query_planner.py    turns a messy question into search terms
  pipeline.py         fetches news
  relevance.py        scores how on-topic a document is — fixed rules, no AI
  engine.py           reads and analyses one article, with a critic checking it
  vision.py           reads the picture at the top of an article
  ingest.py           collects documents in bulk (uses no AI)
  index_corpus.py     splits documents up and makes them searchable
  scheduler.py        runs collection on a timer (off by default)

  connectors/         one file per kind of source, all sharing one interface
  decision/           decides which documents deserve expensive reading
  intelligence/       pulls out facts, tidies names, stores them, checks support
  retrieval/          splits text, makes embeddings, searches, answers with citations
  agents/             the five specialised agents and the graph that runs them
  storage/            the only place that writes SQL
  migrations/         versioned database changes (0001 → 0006)
  tests/              five test suites, 293 checks
  static/             the dashboard (no build step, no dependencies)

models/               model definitions, all pinned to the processor
docs/                 reference documentation
reports/              dated progress reports
docker-compose.yml    the database container
```

---

## Testing

Nine suites, run as plain scripts. Each exits non-zero if anything fails.

```bash
cd intel_engine
venv\Scripts\python.exe -m tests.test_sprint1_storage       # 31 checks
venv\Scripts\python.exe -m tests.test_sprint2_ingestion     # 67 checks
venv\Scripts\python.exe -m tests.test_sprint3_intelligence  # 77 checks
venv\Scripts\python.exe -m tests.test_sprint4_retrieval     # 66 checks
venv\Scripts\python.exe -m tests.test_sprint6_agents        # 52 checks
venv\Scripts\python.exe -m tests.test_sprint7_scoring       # 45 checks
venv\Scripts\python.exe -m tests.test_sprint8_geo_analytics # 46 checks
venv\Scripts\python.exe -m tests.test_sprint9_dataset       # 57 checks
venv\Scripts\python.exe -m tests.test_sprint10_finetune     # 65 checks
```

**No test calls an AI model.** Anything a model would decide is replaced with a
fixed value, so a test never changes its verdict based on what a model happened
to say that day.

---

## What works and what doesn't

### Works, and verified

- Facts are stored with a hard link to their source document, enforced by the
  database
- Meaning-based search finds relevant documents that share no words with the
  question
- Citations are checked: if the AI invents a citation number, it is caught and
  reported rather than displayed as though it were real
- Refusing to answer is treated as a correct outcome when the archive does not
  cover the question
- Every retrieval is recorded, including documents that were rejected and why

### Honestly weak

- **The archive is too small to confirm anything.** All 23 claims have exactly
  one source. The machinery that counts agreement between sources works and is
  tested — it has simply never had two sources describing the same fact.
- **Contradiction detection has never triggered on real data**, for the same
  reason.
- **Confidence scores rank things; they are not probabilities.** Do not present
  them as percentages.
- **Only the first 2,000 characters of each document are kept.** A speed setting
  that now limits quality everywhere downstream.
- **Locations are AI-guessed.** Place names are stored and a real coordinate
  column exists, but no coordinates are filled in and there is no map.
- **It is slow.** About 8 minutes for a full two-source run, on the processor.

### Not built yet

The map itself (Sprint 8 — there is only one distinct place in the data, so a
map would show one marker) and the fine-tuning *run* (Sprint 10 — the harness is
built and tested, but training needs a GPU this machine does not have and far
more data than the 3 examples that currently clear the quality floor). Nothing
in the system trains or learns — the models are fixed files on disk.

---

## Where to change things

Three seams, and nothing else should need touching.

- **Which AI model does what** — `get_llm()` in `engine.py`, driven entirely by
  `.env`. Local, hosted, or a fine-tuned model is a configuration change, not a
  code change. The engine never learns which model it is calling.
- **Safety checks** — `screen_input()` and `screen_output()` in `api.py`. Every
  request comes in and every answer goes out through those two functions.
- **New sources** — add one file to `connectors/`, matching the existing
  interface.
