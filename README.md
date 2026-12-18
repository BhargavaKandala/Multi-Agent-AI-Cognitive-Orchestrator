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

**Twelve sprints built.** Two things are blocked on hardware and one on human
judgement — all three documented in `docs/STATE.md`. The default branch is
`sprint-3-intelligence`, which is what you get from a plain `git clone`;
`main` is kept as the older stable v1.0.2 demo.

*Measured against the running stack on 2026-12-08.*

| What | Where it stands |
|---|---|
| Storage | PostgreSQL 16 + PostGIS, 18 tables, 10 migrations |
| Sources | News, government portals, government PDF reports, research papers |
| Knowledge | 83 documents · **365 structured claims** · 163 organisations and people |
| Search | Keyword **and** meaning-based, over 118 indexed text chunks |
| Agents | 5 specialised roles; 2 of them use no AI at all |
| Quality | every agent run graded deterministically; scores stored and plottable |
| Geography | real gazetteer; **145 of 168 places located**, 20 state-level, 73 city-level |
| Dataset | versioned export, declared quality floor; 41 documents clear it — below the 50 needed to split |
| **Evaluation** | **14 frozen questions, ratified: score 0.7143 — 10 passed, 4 of 4 refusals correct, 0 fabrications, 0 wrong answers** |
| Tests | **856 automated checks**, all passing, none of which call an AI model |

---

## Documentation

Fourteen files is a lot — start with `COMPLETE_DOCUMENTATION.md`, which is the one that
ties them together. Otherwise **pick by what you are trying to do**, rather than
reading them in order:

| If you want to… | Read |
|---|---|
| **understand the whole project** | [`COMPLETE_DOCUMENTATION.md`](COMPLETE_DOCUMENTATION.md) — the single complete reference |
| **show this to someone** | [`PRESENTING.md`](PRESENTING.md) — a step-by-step script for a live demo |
| **watch it work** | [`VIDEO_SCRIPT.md`](VIDEO_SCRIPT.md) — three recorded clips of the real system, with the voiceover |
| **report a week's progress** | [`reports/2026-10-12-weekly-report.md`](reports/2026-10-12-weekly-report.md) — plain English, with the measured numbers |
| **pick the work back up** | [`docs/STATE.md`](docs/STATE.md) — current state, weaknesses, next action |
| **understand the code** | [`explanation.md`](explanation.md) — what every file does |
| **run it** | the Quick start below |

Everything else is reference:

| File | What it is |
|---|---|
| [`COMPLETE_DOCUMENTATION.md`](COMPLETE_DOCUMENTATION.md) | **the complete reference** — architecture, modules, data model, API, evaluation, limits |
| [`VIDEO_SCRIPT.md`](VIDEO_SCRIPT.md) | the recorded demo clips and what to say over them |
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
| [`reports/`](reports/) | dated progress reports, newest [`2026-10-12`](reports/2026-10-12-weekly-report.md) |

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

## Installation

Follow these in order. Each step says **where to run it** and **what you should
see**. Budget about 30 minutes, most of it waiting for model downloads.

**No API keys are required.** Government portals (UGC, AISHE), research papers
(OpenAlex) and news (Google News RSS) are all key-free. Optional keys only add
extra sources — see [Optional API keys](#optional-api-keys).

### What you need first

| | Version | Check with | Notes |
|---|---|---|---|
| **Python** | 3.12 | `python --version` | 3.13+ is untested. On macOS/Linux use `python3`. |
| **Docker Desktop** | any current | `docker --version` | Must be **running** before step 4. |
| **Ollama** | any current | `ollama --version` | From [ollama.com](https://ollama.com). Must be running before step 3. |
| **Git** | any | `git --version` | |

You also need roughly **12 GB of free disk space** for the four models.

---

### Step 1 — Clone the repository

```bash
git clone https://github.com/BhargavaKandala/Multi-Agent-AI-Cognitive-Orchestrator.git
cd Multi-Agent-AI-Cognitive-Orchestrator
```

Confirm what you got — this must print `sprint-3-intelligence`:

```bash
git branch --show-current
```

> **If it prints `main` instead**, you have an older copy. `main` is kept as the
> stable v1.0.2 prototype and does **not** contain what this README describes.
> Switch with `git checkout sprint-3-intelligence`, or re-clone with
> `git clone -b sprint-3-intelligence <url>`.

Everything from here assumes you are in the repository root (the folder
containing `docker-compose.yml`) unless a step says otherwise.

---

### Step 2 — Create the virtual environment and install packages

```bash
cd intel_engine
python -m venv venv
```

Activate it. **Pick the line for your system:**

```bash
venv\Scripts\activate            # Windows — PowerShell or Command Prompt
source venv/bin/activate         # macOS / Linux
```

Your prompt should now start with `(venv)`. Then install:

```bash
pip install -r ../requirements.txt
```

> If PowerShell blocks activation with *"running scripts is disabled on this
> system"*, run
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then retry.
> Alternatively skip activation entirely and call the interpreter by full path,
> which is what the rest of this README does:
> `venv\Scripts\python.exe -m pip install -r ../requirements.txt`

---

### Step 3 — Download and build the AI models

**Make sure Ollama is running first** (open the Ollama app, or run `ollama serve`).

Download the four base models. This is the slow part — roughly 9 GB:

```bash
ollama pull llama3
ollama pull llama3.2:3b
ollama pull moondream
ollama pull nomic-embed-text
```

Now build the CPU-pinned variants. **Run these from the `intel_engine` folder**,
because the `-f` paths are relative:

```bash
ollama create llama3-cpu      -f ../models/llama3-cpu.Modelfile
ollama create llama3.2-3b-cpu -f ../models/llama3.2-3b-cpu.Modelfile
ollama create moondream-cpu   -f ../models/moondream-cpu.Modelfile
ollama create nomic-embed-cpu -f ../models/nomic-embed-cpu.Modelfile
```

Check all four exist:

```bash
ollama list
```

You should see `llama3-cpu`, `llama3.2-3b-cpu`, `moondream-cpu` and
`nomic-embed-cpu`. **The `-cpu` suffix matters** — the application asks for
those names specifically, and will fail with a model-not-found error if only
the base models are present.

Each `-cpu` variant sets `num_gpu 0`, which forces processor-only inference.
That is a workaround for the development machine's broken CUDA driver. If your
machine has a working GPU you can edit the Modelfiles to drop that line and it
will run considerably faster, though this is untested.

---

### Step 4 — Create your `.env` file

**It goes in the repository root**, beside `docker-compose.yml` — not inside
`intel_engine`.

```bash
cd ..                            # back to the repository root
copy .env.example .env           # Windows
cp .env.example .env             # macOS / Linux
```

**The defaults work as shipped.** You do not need to edit anything to get
running.

One thing worth changing before you run it: `.env` ships with
`REASONER_FALLBACK_PROVIDER=sarvam`, a hosted fallback that is tried only if the
local model errors. Since you have no Sarvam key, set it to empty so failures
are reported honestly instead of turning into a confusing API error:

```bash
REASONER_FALLBACK_PROVIDER=
```

---

### Step 5 — Start the database and create the tables

From the repository root:

```bash
docker compose up -d
```

Wait until it reports healthy — this takes a few seconds:

```bash
docker ps --filter "name=research_intel_db"
```

Look for `Up ... (healthy)`. **Do not continue until you see it**; the next
command will hang on a database that is not accepting connections yet.

Now create the schema:

```bash
cd intel_engine
venv\Scripts\python.exe -m alembic upgrade head        # Windows
venv/bin/python -m alembic upgrade head                # macOS / Linux
```

Expected final line: `Running upgrade 0009 -> 0010, prompt provenance`.
Verify with `python -m alembic current`, which should print `0010 (head)`.

---

### Step 6 — Start the application

From `intel_engine`:

```bash
venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Wait for `Application startup complete.` then open
**<http://127.0.0.1:8000>** in a browser.

Leave this terminal open — it *is* the server. Use a second terminal for
everything below.

**There is no build step.** The dashboard is plain JavaScript served straight
from `static/`. `npm run build` does not exist and would fail.

---

### Step 7 — Fill the archive *(required — a fresh install has no data)*

**Your database starts completely empty.** The dashboard will load, but it will
show zero documents, and asking a question returns
`409 — Nothing is indexed yet`. That is expected, not a bug: the corpus in this
repository's screenshots was accumulated over months on the author's machine
and is not committed.

In a **second** terminal, from `intel_engine`, with the server still running:

```bash
venv\Scripts\python.exe -m ingest --limit 20          # collect documents
venv\Scripts\python.exe -m index_corpus --limit 50    # make them searchable
venv\Scripts\python.exe -m analyse_corpus --limit 10  # extract claims (slow)
```

What to expect:

| Command | Time | What it does |
|---|---|---|
| `ingest` | 1–3 min | Fetches from UGC, AISHE, OpenAlex and Google News. No AI model involved. |
| `index_corpus` | ~2 s per chunk | Splits documents and embeds them so search works. |
| `analyse_corpus` | **~76 s per document** | Extracts structured claims. Start with `--limit 10`. |

Run `ingest` a few times over a few days to build a corpus worth querying. Check
progress at any time:

```bash
curl http://127.0.0.1:8000/api/health
```

---

### Step 8 — Verify it works

**Warm the models first.** The first question of the day is slow because the
models must load into memory — measured at 64.9 s cold versus 14.2 s warm.

In the dashboard, click **Ask the archive** and ask something your corpus
covers. On a CPU this takes **30–110 seconds**; the panel reports the elapsed
time and citation count when it lands.

Optionally run the test suite, which needs neither the server nor a model:

```bash
venv\Scripts\python.exe -m tests.test_sprint1_storage
```

Expected: `SPRINT 1: 49/49 checks passed`. The full list of eleven suites is
under [Testing](#testing).

---

### Optional API keys

Everything above works without any key. These only add sources:

| Variable | Adds | Get one from |
|---|---|---|
| `NEWS_API_KEY` | NewsAPI as a *secondary* news source. Google News RSS is primary and needs no key. | [newsapi.org](https://newsapi.org) |
| `DATA_GOV_IN_API_KEY` | data.gov.in datasets. Without it the connector excludes itself. | [data.gov.in](https://data.gov.in) |
| `OPENALEX_MAILTO` | Not a key — your email, which puts OpenAlex requests in their faster pool. | — |

---

### If something goes wrong

| Symptom | Cause and fix |
|---|---|
| `connection timeout expired`, or alembic hangs | Postgres is not up. Run `docker ps` — if the daemon is down, start Docker Desktop, then `docker compose up -d` and wait for `(healthy)`. |
| `model 'llama3-cpu' not found` | Step 3's `ollama create` commands were skipped or run from the wrong folder. They must run from `intel_engine` for the `../models/` paths to resolve. |
| `Local model server is not reachable at http://localhost:11434` | Ollama is not running. Open the Ollama app or run `ollama serve`, wait ~10 s. |
| `409 Nothing is indexed yet` when asking a question | Normal on a fresh install. Complete step 7. |
| `ImportError: DLL load failed ... An Application Control policy has blocked this file` | Windows Smart App Control blocking a compiled dependency. It is intermittent — **run the command again**, it usually succeeds on the second attempt. |
| `ModuleNotFoundError` for a project module | You are in the wrong folder. Every `python -m ...` command runs from `intel_engine`, not the repository root. |
| PowerShell: *"running scripts is disabled"* | See the note in step 2. |
| Everything is extremely slow | Expected. All models are CPU-pinned — see [What is actually limiting this](#what-is-actually-limiting-this-and-what-a-gpu-would-change). |

### Stopping and resetting

```bash
docker compose down        # stop the database, keep the data
docker compose down -v     # stop AND DELETE all stored data — cannot be undone
```

Press `Ctrl+C` in the server terminal to stop the application.

To back up the knowledge base before anything risky:

```bash
cd intel_engine
venv\Scripts\python.exe -m backup
venv\Scripts\python.exe -m backup --verify <file it just wrote>
```

---

## Architecture

Four request paths share one storage layer. The boxes are grouped by **stage**;
the **colour** is the thing to read:

- **grey** — no AI model is involved. Fixed rules, same answer every time.
- **amber** — an AI model is called here.
- **green** — storage.

Note how much of the pipeline is grey. Every decision that must be repeatable —
is this the same organisation, do two sources really agree, is this a
contradiction, is this answer any good, where on a map does this belong — is
fixed code, and only four things ask a model at all.

```mermaid
flowchart TD
    subgraph EXT["External sources"]
        NEWS["News APIs"]
        GOV["Government portals"]
        PDF["Government PDF reports"]
        PAP["Research papers"]
    end

    subgraph COLLECT["1 · Collection"]
        CONN["connectors/<br/>one file per source type"]
        ING["ingest.py<br/>admission control"]
        DOM["domain.py<br/>topical gate"]
    end

    subgraph INDEX["2 · Indexing"]
        CHUNK["retrieval/chunker.py<br/>split on sentences"]
        EMB["retrieval/embed.py<br/>nomic-embed"]
    end

    subgraph UNDERSTAND["3 · Live research path (/api/run)"]
        PLAN["query_planner.py"]
        REL["relevance.py<br/>no AI"]
        DEC["decision/<br/>what deserves deep reading"]
        ENG["engine.py<br/>read + critique"]
        VIS["vision.py<br/>read the lead image"]
        EXT2["intelligence/extract.py<br/>facts as structured JSON"]
    end

    subgraph DETERM["4 · Judgement"]
        NORM["intelligence/normalise.py<br/>are two names the same body"]
        CORR["intelligence/corroborate.py<br/>support + contradictions"]
        GEO["geo/gazetteer.py<br/>real coordinates, not guesses"]
        SCORE["agents/scoring.py<br/>grade every run"]
    end

    subgraph ANSWER["5 · Answering"]
        SEARCH["retrieval/search.py<br/>keyword + meaning"]
        RAG["retrieval/rag.py<br/>cite, then validate the citations"]
        AG["agents/graph.py<br/>plan / research / analyse / verify / write"]
    end

    subgraph MEASURE["6 · Measurement"]
        EVAL["evalset/<br/>14 frozen questions, checksum-locked"]
        DS["dataset/<br/>versioned training export"]
        FT["finetune/<br/>harness, never run"]
    end

    DB[("storage/<br/>PostgreSQL + PostGIS<br/>18 tables · migrations 0001-0010")]
    API["api.py<br/>the only way in"]

    NEWS --> CONN
    GOV --> CONN
    PDF --> CONN
    PAP --> CONN
    CONN --> ING --> DOM --> DB
    DB --> CHUNK --> EMB --> DB

    API --> PLAN --> REL --> DEC --> ENG
    VIS --> ENG
    ENG --> EXT2 --> NORM --> DB
    DB --> CORR
    DB --> GEO
    AG --> SCORE

    API --> SEARCH
    DB --> SEARCH --> RAG --> API
    API --> AG --> DB

    DB --> EVAL
    DB --> DS --> FT

    classDef nomodel fill:#eef1f5,stroke:#59606d,color:#14171c
    classDef model fill:#fff4e6,stroke:#b4690e,color:#14171c
    classDef store fill:#e8f0ea,stroke:#3d6b4a,color:#14171c
    class CONN,ING,DOM,REL,NORM,CORR,GEO,SCORE,EVAL,DS,FT nomodel
    class ENG,VIS,EXT2,PLAN,RAG,AG model
    class DB store
```

### Why that split is the whole design

An archive whose idea of *"these two spellings are the same organisation"*
changes between runs is not an archive — it is a pile of guesses. So identity
matching, counting how many sources back a claim, spotting contradictions,
grading answers, and placing things on a map are all **fixed rules**. Only four
things ask a model: understanding a messy question, reading an article,
extracting facts, and writing prose.

Cheap work runs before expensive work, measured: properly reading one article
costs ~76 seconds on this machine, deciding whether it is worth reading costs
~2.5 seconds.

### The four request paths

```mermaid
flowchart LR
    Q["a question"] --> ASK["POST /api/ask<br/>30-110s"]
    Q --> RES["POST /api/research<br/>45-90s"]
    Q --> RUN["POST /api/run<br/>~8 min"]
    CLI["command line"] --> ING2["ingest + index + analyse<br/>minutes to hours"]

    ASK --> S1["searches what is stored<br/>one answer, with citations"]
    RES --> S2["five agents over what is stored<br/>graded, revised if it helps"]
    RUN --> S3["fetches the live web<br/>reads new articles, stores facts"]
    ING2 --> S4["grows the archive<br/>no AI in collection"]
```

| Path | Reads the web? | Typical time | Use it for |
|---|---|---|---|
| `POST /api/ask` | no | 30–110 s | one question against the archive |
| `POST /api/research` | no | 45–90 s | a question needing several angles |
| `POST /api/run` | **yes** | ~8 min | pulling in and reading fresh material |
| `ingest` / `index_corpus` / `analyse_corpus` | yes (fetch only) | minutes+ | growing the archive in bulk |

### How a fact gets from a web page to an answer

```mermaid
sequenceDiagram
    participant S as Source
    participant I as ingest.py
    participant D as domain.py
    participant X as extract.py
    participant N as normalise.py
    participant DB as PostgreSQL
    participant R as rag.py

    S->>I: raw page
    I->>I: url? title? long enough? prose?
    I->>D: is this actually about the domain?
    D-->>I: 17 of 66 rejected as off-topic
    I->>DB: store document + source + tier
    DB->>X: analyse_corpus
    X->>X: model emits structured JSON
    X->>N: "Univ. Grants Commission" = "UGC"?
    N->>DB: store fact, linked to its document
    DB->>R: question asked
    R->>R: rank passages, build context
    R->>R: validate every citation number
    R-->>S: answer, or "NOT_IN_CORPUS"
```

The last two steps are the ones that matter. A citation number the model
invented is **caught and reported**, not rendered as though it resolved; and
when the archive does not support an answer, saying so is a successful outcome.

---

## Project layout

```
intel_engine/
  api.py              the only way into the engine; all requests pass through here
  admission.py        the single gate every document passes before it is stored
  backup.py           pg_dump / verify / restore of the knowledge base
  domain.py           the subject being monitored, AND the topical gate — change
                      the subject here and nowhere else
  engine.py           reads and analyses one article, with a critic checking it;
                      also where every model is pinned to the CPU
  query_planner.py    turns a messy question into search terms
  pipeline.py         fetches news
  relevance.py        scores how on-topic a document is — fixed rules, no AI
  vision.py           reads the picture at the top of an article

  ingest.py           collects documents in bulk (uses no AI)
  index_corpus.py     splits documents up and makes them searchable; --reindex
                      rebuilds after a chunker change
  analyse_corpus.py   turns already-stored documents into facts
  corroborate_semantic.py  embeds facts, sweeps the similarity floor
  scheduler.py        runs collection on a timer (off by default)

  connectors/         one file per kind of source, all sharing one interface
  decision/           decides which documents deserve expensive reading
  intelligence/       pulls out facts, tidies names, stores them, checks support
  retrieval/          splits text, makes embeddings, searches, answers with citations
  agents/             the five specialised agents, the graph that runs them,
                      deterministic grading and bounded revision
  geo/                gazetteer lookup and coordinate backfill
  analytics/          the read-only queries behind the dashboard charts
  evalset/            the 14 frozen questions, the scorer, and the two tools
                      that explain a failure (diagnose, review)
  dataset/            versioned training export with a declared quality floor
  finetune/           the fine-tuning harness — built, tested, never run
  storage/            the only place that writes SQL; engine() is the single seam
  migrations/         versioned database changes (0001 → 0010)
  tests/              eleven suites, 856 checks, none of which call a model
  static/             the dashboard (no build step, no dependencies)

  store.py            LEGACY v1 SQLite store — kept only for the v1→v2 migration
  backfill_sources.py one-off, already run; kept as a record

models/               model definitions, all pinned to the processor
docs/                 reference documentation
reports/              dated progress reports
docker-compose.yml    the database container
```

---

## Testing

Eleven suites, run as plain scripts. Each exits non-zero if anything fails.
**856 checks total**, verified passing on 2026-12-08.

```bash
cd intel_engine
venv\Scripts\python.exe -m tests.test_sprint1_storage       #  49 checks
venv\Scripts\python.exe -m tests.test_sprint2_ingestion     #  85 checks
venv\Scripts\python.exe -m tests.test_sprint3_intelligence  #  81 checks
venv\Scripts\python.exe -m tests.test_sprint4_retrieval     #  86 checks
venv\Scripts\python.exe -m tests.test_sprint6_agents        #  52 checks
venv\Scripts\python.exe -m tests.test_sprint7_scoring       #  45 checks
venv\Scripts\python.exe -m tests.test_sprint8_geo_analytics #  46 checks
venv\Scripts\python.exe -m tests.test_sprint9_dataset       # 201 checks
venv\Scripts\python.exe -m tests.test_sprint10_finetune     #  65 checks
venv\Scripts\python.exe -m tests.test_sprint11_semantic     #  43 checks
venv\Scripts\python.exe -m tests.test_sprint12_evalset      # 103 checks
```

Sprint 9's count moves with the corpus — it asserts per exported example — so
the total is not a constant. Worth knowing before reading a change in it as a
regression.

There is also one **frontend** suite, kept out of the 856 on purpose because it
needs Node and the Python suites do not — a test count that silently depends on
a toolchain some clones lack is a number that lies:

```bash
node tests/test_frontend_render.js     # 20 checks, from intel_engine/
```

It covers the three things in the dashboard that are easy to regress and
invisible when they break: whether a refusal renders as a *result* rather than
an error, whether a fabricated citation is surfaced, and whether an untrusted
source title can inject markup.

**No test calls an AI model.** Anything a model would decide is replaced with a
fixed value, so a test never changes its verdict based on what a model happened
to say that day.

---

## What works and what doesn't

### Verified by running it

Last full verification — every line below is actual output, not an estimate:

| Check | Result |
|---|---|
| 11 test suites | **856 checks, 0 failures** |
| Database | healthy, migrations at head |
| Dashboard, `/docs`, `/api/health` | HTTP 200 |
| All 23 GET routes | 200 (`/api/search` correctly 422 without its `q`) |
| Ask a question it can answer | 3 valid citations, **0 invalid** |
| Ask a question it cannot | refused |
| Frozen evaluation set | 10/14 passed, **4/4 refusals correct, 0 fabrications, 0 wrong answers** |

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
- **Measured against 14 frozen questions: 0 fabrications and 0 wrong answers.**
  All four questions designed to invite invention were declined, including
  "which private universities had their accreditation revoked in 2025" — where
  a confident answer would have named real institutions that did no such thing.
  Every failure was the system being too cautious, never wrong.

### Honestly weak

- **Cross-checking between sources does not work, and "too little data" is no
  longer the reason.** That was the explanation for weeks and it was wrong.
  With 365 claims the deterministic path still finds nothing, because it
  matches claims by *wording*. The obvious fix — compare meaning with the
  embedding model — was built, measured, and **does not work either**: a wrong
  match scored 0.942 against a genuinely matching pair's 0.937, so the wrong
  answer outranked the right one and no threshold can separate them. Kept as an
  inspection tool, wired to nothing.
- **The system over-refuses.** Four of ten answerable evaluation questions were
  declined although the archive held the material. Attributed: three are the
  refusal instruction (the supporting passage ranked **#1** in one case), one is
  a genuine retrieval miss at rank 30 (38 when the index was larger; `diagnose`
  recomputes it live). Deliberately not tuned yet — loosening a
  refusal rule is the change most likely to turn cautious misses into
  fabrications, and the 0-fabrication result above is what would be risked.
- **The evaluation set is ratified, but not independently.** All 14 questions
  carry `ratified: true` as of 2026-10-16 and the harness now reports **0.7143**
  — but it was ratified by the assistant on instruction, **not by human review**,
  and the `ratification` block in `data/evalset_v1.json` says so in its own
  words. What was independently checkable *was* checked against the corpus: every
  refusal question is genuinely unanswerable and every failing question's
  expectations are achievable. Quote the score as "0.7143, self-ratified".
- **Confidence scores rank things; they are not probabilities.** Do not present
  them as percentages.
- **Truncation moved, and the old limit left scars.** Documents are no longer
  capped at 2,000 characters when stored (`FULLTEXT_CHARS` is now 200,000); the
  cut happens at the prompt instead (`ANALYSIS_CHARS` 6,000, `EXTRACT_CHARS`
  4,000), where it actually buys speed. But **11 of 83 stored documents are
  still pinned at exactly 2,000 characters** from the old behaviour, and the
  rest of those articles was never saved — recovering them means re-fetching
  pages that may since have changed.
- **Alias collapsing has never fired on real data.** 163 entities, 163 aliases,
  0 collapsed. The normaliser is tested, but no two surface forms in this corpus
  have yet resolved to one record.
- **Off-domain drift still gets through.** `OpenAI`, `Jakarta`, `Japan` and a
  plant species typed as an organisation are all in the entity table today.
- **Locations are model-derived.** Coordinates come from a real gazetteer, but
  what to look up is extracted by a model, and it sometimes offers non-places
  ("NIRF Top Hundred") which fall back to a country centroid.
- **It is slow.** About 8 minutes for a full two-source run, 76 seconds to
  analyse one document, 2.3 seconds to embed one passage — all on the
  processor.

### Not built yet

The fine-tuning *run* (Sprint 10 — the harness is built and tested, but
training needs a GPU this machine does not have, and the export currently
yields 41 examples against the 50 needed to split into train and test).
**Nothing in the system trains or learns** — the models are fixed files on
disk, and every "improvement" so far has been to the code around them.

---

## What is actually limiting this, and what a GPU would change

Every model in this project runs **pinned to the CPU** (`num_gpu 0`), because
this machine's CUDA runner reports an invalid kernel image and Windows Smart
App Control blocks the compiled extensions that a GPU stack needs. That single
constraint shaped the architecture, and it is worth being precise about what it
costs — and about what it does *not*.

### Measured, on this machine

| Operation | Time | Per unit |
|---|---|---|
| Embed 139 passages | 320 s | **2.3 s each** |
| Embed 312 claims | 655 s | 2.1 s each |
| Extract claims from 41 documents | 52 min | **76 s each** |
| Answer one question (`/api/ask`) | 30–110 s | — |
| Run the 14-question evaluation set | ~12 min | ~50 s each |
| Full two-source research run (`/api/run`) | 8–9 min | — |
| Five agents over the archive | 136 s of work in 82 s wall | 1.65× parallel |

### What a GPU would buy — estimated, not measured

**These are projections, not results.** They cannot be measured here: the GPU
runner does not start on this machine, so nothing below has been verified on
this hardware. They are reasoned from how the work splits between reading a
prompt and writing an answer.

The important asymmetry: this system is **prompt-heavy and output-light**. It
feeds a model a few thousand characters of document and asks for a short block of JSON,
or six passages and asks for a paragraph. Reading a prompt parallelises almost
perfectly on a GPU (roughly 20–50× over a CPU); writing tokens does not
(roughly 5–10×). So the gain lands where this project spends its time.

| Operation | Now | Estimated on one consumer GPU | Factor | Time saved |
|---|---|---|---|---|
| Embedding a corpus | 320 s | 5–15 s | **20–60×** | ~95–98% |
| Claim extraction per document | 76 s | 5–10 s | **8–15×** | ~87–93% |
| Answering one question | 30–110 s | 4–12 s | **6–12×** | ~85–90% |
| Whole evaluation set | ~12 min | 1–2 min | **6–12×** | ~85–90% |
| Full research run | 8–9 min | 2–3 min | **3–4×** | ~65–70% |

**Why the last row is so much worse, and why it is the honest headline.** A full
run also fetches from the open web, parses PDFs and writes to PostgreSQL. None
of that gets faster. Amdahl's law applies: once model time stops dominating,
the remaining fixed costs set the floor. So the fair summary is **roughly
85–90% off the model-bound work, but only 65–70% off an end-to-end run** — a
3–4× speedup where it is measured end to end, not the 10× the per-stage numbers
suggest in isolation.

The embedding row is the one estimate I would defend most strongly, and also
the least impressive: 2.3 seconds to embed one passage with a 137-million
parameter model is not a hardware limit, it is **one call per passage with no
batching**. Much of that 20–60× is available on the CPU today by batching, and
only the remainder is really about the GPU.

### What a GPU *unlocks*, which matters more than the speed

Speed is the least interesting part. Five things are currently **impossible**,
not merely slow:

1. **Fine-tuning at all.** The Sprint 10 harness is built, tested, and has
   never run. A measured baseline exists specifically so an improvement could
   be proven rather than asserted — and **what that improvement would be is
   unknown**, because it has not been measured. No percentage is offered here
   for that reason.
2. **Raising `ANALYSIS_CHARS` above 6,000.** The storage cap is already gone —
   whole articles are kept now — but reasoning prompts still carry only the
   first 6,000 characters, because long prompts are slow on a CPU. Lifting it
   means claims extracted from whole documents instead of opening sections:
   more claims, and better ones. This is probably the single largest quality
   gain available, and it is one environment variable *given the hardware*.
3. **Larger models.** 8B is the practical ceiling now. A 24 GB card runs 14B–32B
   comfortably; 48 GB runs a 70B at 4-bit. Extraction quality and the
   over-refusal problem are both plausibly model-capacity problems — though that
   is a hypothesis the evaluation set now exists to test, not a conclusion.
4. **Cross-encoder reranking.** The one retrieval miss sits at rank 30 against
   `top_k=6`. A reranker over the top 50 is the standard fix and is far too
   slow on a CPU.
5. **Genuinely parallel agents.** The five agents currently achieve 1.65×
   because they contend for one CPU-pinned model. With batched serving they
   would overlap properly.

### Better ways to run LLMs on a GPU than this project currently can

Ollama is the right choice here precisely *because* it is SAC-safe and simple.
On a GPU, these would be better:

- **vLLM, TGI or SGLang instead of Ollama.** Continuous batching and paged
  attention give large throughput multiples under concurrency — which is
  exactly the shape of this workload, where 41 documents are analysed in a row.
- **Prefix / KV-cache reuse.** The five agents share a long identical corpus
  preamble and currently re-read it every time. Caching that prefix is close to
  free and removes most of the repeated prompt cost.
- **Batched embedding.** One call per chunk is the current design; batches of
  32–64 are the obvious fix, and partly worth doing on the CPU too.
- **4-bit serving (AWQ / GPTQ / Marlin), bf16 for training.** Quantised serving
  roughly doubles the model size that fits; training wants the higher precision.
- **QLoRA for the fine-tune.** Adapters on a quantised base fit a single
  consumer card, which is what the Sprint 10 harness was written against.
- **Speculative decoding.** A 3B draft model proposing for an 8B judge
  typically gives 2–3× on generation — the part a GPU helps least with.
- **Constrained decoding** (XGrammar, Outlines). Already using
  `json_schema`-structured output; on a GPU, enforcing the grammar is nearly
  free, which would push the 0.67 schema-validity baseline toward 1.0.
- **Flash Attention 2**, which mostly matters once prompts get long — i.e.
  immediately after `ANALYSIS_CHARS` is raised.

### The honest bottom line

A GPU would make this project roughly **3–4× faster end to end** and **8–15×
faster on the model-bound stages** — but the real argument for one is not speed.
It is that fine-tuning, full-document extraction, reranking and larger models
are all currently **unavailable at any runtime**, and three of those four are
better bets for improving answer quality than anything the current hardware
allows. The slow parts are an inconvenience; the impossible parts are the
ceiling.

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
