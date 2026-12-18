# Complete Documentation

**Multi-Agent AI Cognitive Orchestrator** — a domain research-intelligence
platform for *Educational Policy in India*.

This is the single reference. It supersedes nothing — the twelve other
documents still hold more detail on their own subjects, and §2 says which to
open — but everything needed to understand, run, demo, defend or hand over the
project is here.

**Every figure below was measured against the running system on 2026-12-08**,
not copied from an earlier document. Where a number differs from what another
file says, this one is right and the other is stale; §13 lists the corrections
made.

---

## Contents

1. [What it is, and the one claim that matters](#1-what-it-is)
2. [Which document to read](#2-which-document-to-read)
3. [Status, measured](#3-status-measured)
4. [The design rule the whole thing is built on](#4-the-design-rule)
5. [Architecture and the four request paths](#5-architecture)
6. [Module reference](#6-module-reference)
7. [Data model](#7-data-model)
8. [API reference](#8-api-reference)
9. [Running it](#9-running-it)
10. [Testing](#10-testing)
11. [Evaluation — method and results](#11-evaluation)
12. [Performance, and what a GPU would change](#12-performance)
13. [Limitations, known defects, and what is not built](#13-limitations)
14. [Where to change things](#14-where-to-change-things)

---

## 1. What it is

You ask it a question about a subject it monitors. It finds real sources,
decides which are worth the expensive reading, pulls out specific facts, works
out who and what those facts are about, stores everything so knowledge
accumulates across runs, and reports how well-supported each fact is.

The subject is set in exactly one file (`domain.py`). It is a parameter, not an
assumption spread through the code.

**The claim that distinguishes it is not "an AI that researches."** It is that
**every assertion is traceable and every judgement of support is
deterministic**. A system that cannot show its evidence has no advantage over
asking a model directly.

That claim is enforced structurally, not by good intentions:
`findings.document_id` is `NOT NULL`. Verified today — **365 of 365 stored
claims carry a document**. There is no code path that can record a claim
without saying where it came from.

**This is a prototype, not a product.** One machine, processor-only inference,
a small archive, and a list of things that do not work in §13.

---

## 2. Which document to read

| If you want to… | Read |
|---|---|
| understand the whole project | **this file** |
| show it to someone | [`PRESENTING.md`](PRESENTING.md) — live demo script |
| play or re-record the demo clips | [`VIDEO_SCRIPT.md`](VIDEO_SCRIPT.md) — three recorded clips, voiceover, timings |
| pick the work back up | [`docs/STATE.md`](docs/STATE.md) — current state, weaknesses, next action |
| know what every file does | [`explanation.md`](explanation.md) — plain-English file tour |
| run it | §9 below, or [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) for troubleshooting |

Reference, by subject:

| File | What it is |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | pipeline, invariants, module map |
| [`docs/DATABASE.md`](docs/DATABASE.md) | tables, migrations, useful queries |
| [`docs/API.md`](docs/API.md) | every endpoint, with payloads |
| [`docs/DECISION_LAYER.md`](docs/DECISION_LAYER.md) | how it decides what deserves deep reading |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | setup, tests, troubleshooting |
| [`docs/ARCHITECTURE_EVOLUTION.md`](docs/ARCHITECTURE_EVOLUTION.md) | the sprint plan |
| [`documentation.md`](documentation.md) | the story of how the project got here — **a dated narrative; its figures are from 2026-10-02** |
| [`DEMO_RUNBOOK.md`](DEMO_RUNBOOK.md) | running and demoing, and what to learn next |
| [`PROJECT_REPORT.md`](PROJECT_REPORT.md) | self-contained handover report |
| [`CONTEXT.md`](CONTEXT.md) | change log — **history, not current state** |
| [`reports/`](reports/) | dated progress reports |

---

## 3. Status, measured

Twelve sprints built. Measured against the running stack on **2026-12-08**.

### The archive

| | Count |
|---|---|
| Documents | **83** |
| Structured claims (`findings`) | **365** — all 365 carrying a source document |
| Entities | **163** |
| Relationships | 72 (each backed by `relationship_evidence`) |
| Sources configured | 7 (4 have ever returned a document) |
| Indexed chunks | **118**, all embedded, across 61 of 83 documents |
| Research runs recorded | 39 |
| Graded evaluations | 5 |
| Dataset versions exported | 1 |
| Contradictions stored | 0 |
| **Claims backed by more than one source** | **0** — see §13 |

### Composition

| Document type | Documents | | Authority tier | Documents |
|---|---|---|---|---|
| news | 53 | | 1 — primary government | 5 |
| paper | 24 | | 2 — official statistics | 1 |
| gov_notice | 4 | | 3 — research | 24 |
| gov_page | 2 | | 4 — news | 53 |

Every document now carries a real source and authority tier — tier 5
(unattributed) is empty.

41 of 83 documents carry a parsable publication date (span 2026-06-27 →
2027-01-01); 42 do not, so a time trend is still mostly unsupportable.

### Geography

168 stored locations, **145 with real coordinates**. By how specific they are:
city 73 · country 72 · state 20 · district 3. 96 are sub-country, so the map is
`mappable: true` with 21 distinct markers. Coordinates come from a static
gazetteer, never from a model.

### Quality

| | |
|---|---|
| Automated checks | **856** across 11 Python suites, all passing, **none calling a model** |
| Frontend checks | 20 more (Node), deliberately counted separately |
| Frozen evaluation set | 14 questions, fingerprint `sha256:285e4620ee6d94e04964b391` |
| Score | **0.7143** — 10 of 14 |
| Fabrications | **0** |
| Wrong answers | **0** |
| Refusal questions answered correctly | **4 of 4** |

### Infrastructure

PostgreSQL 16.4 + PostGIS, 18 application tables, Alembic migrations
**`0001` → `0010`** (at head). Five local models via one Ollama daemon, every
one pinned to the CPU.

---

## 4. The design rule

The system keeps a hard line between two kinds of work.

**Fixed rules** handle anything that must give the same answer every time:
whether two spellings mean the same organisation, how many distinct sources
back a claim, whether two claims contradict, whether a citation points at a
real passage, how good an answer's sourcing is, and where on a map something
belongs. **None of this asks a model.** An archive whose idea of "these are the
same organisation" changes between runs is not an archive — it is a pile of
guesses.

**Models** handle only what genuinely needs judgement: understanding a messy
question, reading an article, extracting facts, and writing prose. Four things,
and no more.

**Cheap work runs before expensive work**, measured: deciding whether a
document is worth reading costs ~2.5 s; properly reading one costs ~76 s.

### Invariants — do not break these

Each was paid for with a bug. Changing one is a decision, not a tidy-up.

1. **Provenance is structural.** `findings.document_id` is `NOT NULL`; a
   relationship is believable only through `relationship_evidence`.
2. **Identity, corroboration and contradiction never call a model.**
3. **The deterministic relevance gate outranks the classifier.** The 3B once
   called a plainly on-topic article `OFFTOPIC` at 0.988 confidence. A contrary
   classification deprioritises; it never discards.
4. **Raw model JSON never reaches the database.** `schemas.py` validates item
   by item; rejects are counted and reported, never silently dropped.
5. **Routing sets priority, not permission.** Only `SKIP` and injection risk
   block analysis. Routing once emptied an entire run by acting as a veto.
6. **Do not "upgrade" the extractor to the 8B.** Measured over three trials:
   planning slower *and worse*; extraction identical for 2.6× the time.
7. **Counting units are named.** Findings are not claims; `total_findings` and
   `distinct_claims` are both reported, because conflating them invents
   corroboration that does not exist.
8. **Measurement never fails a run.** `begin_run`, `record_retrievals` and
   `finish_run` are each wrapped so a lost metric row cannot break a good run.
9. **Rejected candidates are kept**, with their scores. Deleting them would
   make gate quality unmeasurable forever.
10. **One admission gate.** Every writer calls `admission.py`. A new write path
    that forgets is a visible omission, not a silent gap.

---

## 5. Architecture

```mermaid
flowchart TD
    subgraph EXT["External sources"]
        NEWS["News APIs"]
        GOV["Government portals"]
        PDF["Government PDF reports"]
        PAP["Research papers"]
    end

    subgraph COLLECT["1 · Collection"]
        CONN["connectors/"]
        ADM["admission.py<br/>the one gate"]
        DOM["domain.py<br/>topical test"]
    end

    subgraph INDEX["2 · Indexing"]
        CHUNK["retrieval/chunker.py"]
        EMB["retrieval/embed.py"]
    end

    subgraph UNDERSTAND["3 · Live research path"]
        PLAN["query_planner.py"]
        REL["relevance.py"]
        DEC["decision/"]
        ENG["engine.py"]
        VIS["vision.py"]
        EX["intelligence/extract.py"]
    end

    subgraph DETERM["4 · Judgement — no model"]
        NORM["intelligence/normalise.py"]
        CORR["intelligence/corroborate.py"]
        GEO["geo/gazetteer.py"]
        SCORE["agents/scoring.py"]
    end

    subgraph ANSWER["5 · Answering"]
        SEARCH["retrieval/search.py"]
        RAG["retrieval/rag.py"]
        AG["agents/graph.py"]
    end

    subgraph MEASURE["6 · Measurement"]
        EVAL["evalset/"]
        DS["dataset/"]
        FT["finetune/"]
    end

    DB[("storage/<br/>PostgreSQL + PostGIS<br/>18 tables · 0001-0010")]
    API["api.py"]

    NEWS --> CONN
    GOV --> CONN
    PDF --> CONN
    PAP --> CONN
    CONN --> ADM --> DOM --> DB
    DB --> CHUNK --> EMB --> DB

    API --> PLAN --> REL --> DEC --> ENG
    VIS --> ENG
    ENG --> EX --> NORM --> DB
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
    class CONN,ADM,DOM,REL,NORM,CORR,GEO,SCORE,EVAL,DS,FT nomodel
    class ENG,VIS,EX,PLAN,RAG,AG model
    class DB store
```

Grey is "no model involved". Note how much of the pipeline is grey.

### The four request paths

| Path | Reads the web? | Typical time | Use it for |
|---|---|---|---|
| `POST /api/ask` | no | 14–110 s | one question against the archive |
| `POST /api/research` | no | 45–90 s | a question needing several angles |
| `POST /api/run` | **yes** | ~8 min | pulling in and reading fresh material |
| `ingest` / `index_corpus` / `analyse_corpus` | fetch only | minutes+ | growing the archive in bulk |

```
/api/run       QUERY → RETRIEVE → CLASSIFY → ANALYSE → EXTRACT → NORMALISE
               → STORE → VERIFY → ANSWER

/api/research  PLAN → (RESEARCH + ANALYSE) × N → VERIFY → SYNTHESISE

/api/ask       RETRIEVE → ANSWER
```

`/api/research` is separate from `/api/run` for an economic reason: its fan-out
runs over the **indexed corpus**, where a sub-question costs seconds, not over
fresh web analysis, where a document costs ~76 s.

### How a fact gets from a web page to an answer

```mermaid
sequenceDiagram
    participant S as Source
    participant A as admission.py
    participant D as domain.py
    participant X as extract.py
    participant N as normalise.py
    participant DB as PostgreSQL
    participant R as rag.py

    S->>A: raw page
    A->>A: url? title? long enough? actually prose?
    A->>D: is this about the monitored domain?
    D-->>A: off-domain rejected, with a reason
    A->>DB: store document + source + authority tier
    DB->>X: analyse_corpus
    X->>X: model emits structured JSON
    X->>N: "Univ. Grants Commission" = "UGC"?
    N->>DB: store claim, linked to its document
    DB->>R: question asked
    R->>R: rank passages, build context
    R->>R: validate every citation number
    R-->>S: answer, or a refusal
```

The last two steps are the ones that matter. A citation number the model
invented is **caught and reported**, not rendered as though it resolved; and
when the archive does not support an answer, saying so is a successful outcome.

### Model roster

Published by `/api/health`, so the claim is checkable rather than asserted.

| Class | Role | Model | Why |
|---|---|---|---|
| SLM 3B | query planning, extraction, decisions | `llama3.2-3b-cpu` | highest-frequency calls; measured equal to the 8B at extraction and *better* at planning |
| LLM 8B | fact-check / self-critique | `llama3-cpu` | a 3B over-flags valid analysis |
| LLM 8B | brief + cross-source synthesis | `llama3-cpu` | prose quality; decode capped at 384 tokens |
| VLM 1.8B | lead-image evidence | `moondream-cpu` | describing a photo is easier than reasoning about one |
| Embedder 137M | semantic retrieval | `nomic-embed-cpu` | 768-dim; the stock variant crashes the runner |

Every model is pinned to the processor (`num_gpu 0`) because this machine's
CUDA runner reports an invalid kernel image and Windows Smart App Control
blocks the compiled extensions a GPU stack needs.

**On "everything runs locally":** extraction, planning, embedding and vision
are local, always. The *reasoner* has a configured **hosted fallback**
(`REASONER_FALLBACK_PROVIDER=sarvam`, `sarvam-30b`) which fires **only if the
local reasoner call raises**. Set `REASONER_FALLBACK_PROVIDER=` empty to make
the system strictly local. Say this accurately when demoing: "local by default,
with one hosted fallback for the writing step" is true; "nothing ever leaves
the machine" is not.

---

## 6. Module reference

```
intel_engine/
  api.py              FastAPI — the only way in; screen_input/screen_output chokepoint
  domain.py           the monitored subject AND the topical test
  admission.py        the ONE gate every document passes before storage (no model)
  engine.py           reads and critiques an article; where every model is selected
  query_planner.py    messy question → search terms (SLM)
  pipeline.py         news retrieval; FULLTEXT_CHARS lives here
  relevance.py        deterministic on-topic gate — outranks the classifier
  vision.py           reads the lead image (VLM)
  backup.py           pg_dump / verify / restore of the knowledge base
  scheduler.py        timed collection, off by default

  ingest.py           bulk collection (no model)
  index_corpus.py     chunk + embed stored documents; --reindex after a chunker fix
  analyse_corpus.py   turn already-stored documents into claims
  corroborate_semantic.py  embed claims, sweep the similarity floor
  backfill_sources.py one-off, already run; kept as a record
  store.py            LEGACY v1 SQLite store — kept only for the v1→v2 migration

  connectors/   base · gov_portal · gov_report_pdf · research_papers · news · datasets
  decision/     base · local_logit (token logprobs) · routing · jev (honest placeholder)
  intelligence/ schemas · extract · normalise · persist · corroborate · semantic
  retrieval/    chunker · embed · search · rag
  agents/       base · planner · researcher · analyst · verifier · synthesiser
                · graph · scoring · revision
  geo/          gazetteer · backfill
  analytics/    queries.py — read-only SQL behind the dashboard
  evalset/      schema · freeze · run · score · diagnose · review
  dataset/      build · card · export · quality · split
  finetune/     config · preflight · baseline · run · metric · compare
  storage/      db · models · repositories (the only SQL writer) · migrate_sqlite
  migrations/   Alembic 0001 → 0010
  tests/        11 Python suites + 1 Node suite
  static/       the dashboard — no build step, no dependencies
```

### The five agents

| Agent | Model? | Job |
|---|---|---|
| `planner` | SLM | break the question into sub-questions |
| `researcher` | **no** | retrieve the best stored passages — retrieval is arithmetic |
| `analyst` | LLM | answer one sub-question from its passages only |
| `verifier` | **no** | count what is and is not properly sourced |
| `synthesiser` | LLM | combine sub-answers, **renumbering citations globally** |

Citation renumbering is not cosmetic: each sub-answer numbered its own passages
from 1, so three sub-answers all had a `[1]` meaning three different documents.
Left unfixed, the final answer's citations point at the wrong sources *and
still look correct*.

Every agent runs behind a wrapper that **cannot raise**. One failure degrades
the run; the planner failing falls back to researching the question as asked.

### Grading and bounded revision

`agents/scoring.py` grades every multi-agent run, and **calls no model** — a
score produced by asking a model "how good was that?" is another generated
paragraph, and a chart built on one plots noise. Four sub-scores (citation
validity, sourcing, coverage, evidence depth) combine into a weighted
composite, and **the weights are stored with every row**, so a weight change
cannot leave a silent kink in the chart.

What the score measures is **how well-sourced an answer is, not whether it is
true.** A confidently wrong claim with a real citation scores well.

Revision is bounded three ways: `MAX_REVISIONS` caps the passes, only retryable
defects trigger anything, and **a revision that does not raise the composite is
discarded**. Without that last rule the loop is a random walk with a hopeful
name.

---

## 7. Data model

Five layers, 18 application tables.

```
EVIDENCE       sources → documents
               url, publisher, published_date, licence, retrieved_at,
               content_hash, authority_tier
FINDINGS       structured claims, each tied to ONE document
               type, statement, statement_key, event_date, confidence,
               extraction_method, extraction_model, prompt_fingerprint
ENTITIES       canonical actors + aliases; finding_entities links them to claims
RELATIONSHIPS  typed edges, each backed by relationship_evidence
VERIFICATION   corroboration (computed on read), contradictions (stored,
               never resolved)
```

Plus the measurement tables: `runs` (with `metrics`, `agent_trace`, `answer`,
`citations`), `retrievals` (one row per candidate **including the ones the gate
rejected**), `evaluations`, `chunks` (with vectors), `finding_locations`
(PostGIS points), `decisions`, `source_analyses`, `briefs`, `dataset_versions`.

**`psql` shows 22 tables, not 18.** Three are PostGIS system tables
(`geography_columns`, `geometry_columns`, `spatial_ref_sys`) and one is
`alembic_version`. The schema declares 18.

### Migrations

| | What it added |
|---|---|
| `0001` | initial schema |
| `0002` | ingestion fields |
| `0003` | intelligence layer — **hand-written**, because autogenerate would have destroyed 46 rows of real analysis |
| `0004` | retrieval metadata — `retrievals`, `runs.metrics` |
| `0005` | chunk embeddings |
| `0006` | agent runs — `runs.agent_trace` |
| `0007` | evaluations |
| `0008` | dataset versions — `runs.answer`, `runs.citations` |
| `0009` | finding embeddings |
| `0010` | **prompt provenance** — `findings.prompt_fingerprint` |

`0010` records *which prompt* produced a claim, as a content hash rather than a
version number: a manual `prompt_version = 3` has to be remembered, and the one
time it is forgotten the column becomes actively misleading. It is nullable
because the 351 pre-existing claims genuinely do not have the information —
backfilling them with today's hash would be a lie. Today: **351 claims with no
fingerprint, 14 with `0923052caf783094`.**

### A pattern worth naming

Three times this project computed something, returned it in an HTTP response,
and discarded it — run metrics (fixed in `0004`), the agent trace (`0006`), the
final answer (`0008`). **Anything this system produces and does not store
cannot later be measured, compared or exported, and that cost is always
discovered later than the cost of storing it.**

---

## 8. API reference

29 routes. Full payloads in [`docs/API.md`](docs/API.md); interactive docs at
`/docs` when the server is running.

### Writes

| Route | Notes |
|---|---|
| `POST /api/run` | full web-fetching run, ~8 min. **One at a time** — two runs on a CPU-only machine do not go twice as fast, they fight for the same cores |
| `POST /api/ask` | RAG over the corpus. Body `{"question": ..., "top_k": 6, "alpha": 0.7}` — the field is **`question`**, and it has a default, so a misspelled key silently asks the default question instead |
| `POST /api/research` | the five-agent pipeline over the corpus |

### Reads

| Group | Routes |
|---|---|
| system | `GET /api/health`, `GET /` (dashboard), `/docs` |
| engine | `GET /api/run/{run_id}` |
| corpus | `/api/corpus/{summary,documents,sources,findings}` |
| intelligence | `/api/intelligence/{summary,findings,findings/{id},entities,relationships,corroboration,semantic-corroboration,decisions}` |
| retrieval | `GET /api/search` (**422 without `q`** — that is correct, not a fault) |
| analytics | `/api/analytics/{overview,trends,geography,sources,entities}` |
| quality | `/api/evaluations`, `/api/evaluations/defects` |
| measurement | `/api/retrievals`, `/api/runs`, `/api/metrics/trend` |

`GET /api/intelligence/findings/{id}` returns the **whole provenance trail in
one call**: claim → document → source → URL, plus entities, locations,
corroborating findings, contradictions, and the decisions taken about the
document.

`GET /api/metrics/trend` reports `interpretable: false` below ten points,
rather than drawing a trend line through three.

---

## 9. Running it

Requires **Python 3.12**, **Docker Desktop**, **[Ollama](https://ollama.com)**.

```bash
# 1. install
cd intel_engine
python -m venv venv
.\venv\Scripts\activate
pip install -r ../requirements.txt

# 2. build the models (all CPU-pinned)
ollama pull llama3 && ollama pull llama3.2:3b
ollama pull moondream && ollama pull nomic-embed-text
ollama create llama3-cpu      -f ../models/llama3-cpu.Modelfile
ollama create llama3.2-3b-cpu -f ../models/llama3.2-3b-cpu.Modelfile
ollama create moondream-cpu   -f ../models/moondream-cpu.Modelfile
ollama create nomic-embed-cpu -f ../models/nomic-embed-cpu.Modelfile

# 3. copy .env.example to .env in the project root

# 4. start
docker compose up -d
cd intel_engine
venv\Scripts\python.exe -m alembic upgrade head
venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**.

**There is no build step.** The dashboard is plain JavaScript served from
`static/`. `npm run build` does not exist and would fail.

**Warm the models with one throwaway question.** The first call of the day is
slow because the models load. Measured today: the same question took **64.9 s
cold and 14.2 s warm.**

### Growing and maintaining the archive

```bash
venv\Scripts\python.exe -m ingest --limit 20          # collect (no model)
venv\Scripts\python.exe -m index_corpus --limit 50    # chunk + embed
venv\Scripts\python.exe -m analyse_corpus --limit 20  # claims, not just text
venv\Scripts\python.exe -m backup                     # timestamped dump
venv\Scripts\python.exe -m backup --verify <file>     # a backup never restored is a guess
```

`index_corpus --reindex` exists because `documents_needing_chunks` excludes
anything already chunked, so a chunker fix could not otherwise reach the stored
index at all.

### How much text is kept, and where it is cut

This changed, and older documents describe the old behaviour.

| Setting | Default | What it caps |
|---|---|---|
| `FULLTEXT_CHARS` | **200,000** | what is **stored** at fetch time |
| `ANALYSIS_CHARS` | **6,000** | what a reasoning prompt may carry |
| `EXTRACT_CHARS` | 4,000 | what the extraction prompt may carry |

The storage cap used to be 2,000 characters applied at fetch time, which meant
the rest of each article was **never saved at all**. The archive now keeps the
whole article and truncation happens at the prompt, where it actually buys
something. **11 of 83 stored documents are still pinned at exactly 2,000
characters** — legacy rows from the old cap, unrecoverable without re-fetching
a page that may since have changed. Longest document now: 14,657 characters.

---

## 10. Testing

Eleven Python suites, run as plain scripts, each exiting non-zero on failure.
**856 checks total**, all passing as of 2026-12-08.

```bash
cd intel_engine
venv\Scripts\python.exe -m tests.test_sprint1_storage       #  49
venv\Scripts\python.exe -m tests.test_sprint2_ingestion     #  85
venv\Scripts\python.exe -m tests.test_sprint3_intelligence  #  81
venv\Scripts\python.exe -m tests.test_sprint4_retrieval     #  86
venv\Scripts\python.exe -m tests.test_sprint6_agents        #  52
venv\Scripts\python.exe -m tests.test_sprint7_scoring       #  45
venv\Scripts\python.exe -m tests.test_sprint8_geo_analytics #  46
venv\Scripts\python.exe -m tests.test_sprint9_dataset       # 201
venv\Scripts\python.exe -m tests.test_sprint10_finetune     #  65
venv\Scripts\python.exe -m tests.test_sprint11_semantic     #  43
venv\Scripts\python.exe -m tests.test_sprint12_evalset      # 103
```

**Sprint 9's count moves with the corpus** — it asserts per exported example —
so 856 is not a constant. Worth knowing before reading a change in it as a
regression.

One **frontend** suite, kept out of the 856 on purpose because it needs Node
and the Python suites do not — a test count that silently depends on a
toolchain some clones lack is a number that lies:

```bash
node tests/test_frontend_render.js     # 20 checks, from intel_engine/
```

It covers the three dashboard behaviours that are easy to regress and invisible
when they break: whether a refusal renders as a *result* rather than an error,
whether a fabricated citation is surfaced, and whether an untrusted source
title can inject markup.

**No test calls an AI model.** Anything a model would decide is replaced with a
fixed value, so a test never changes its verdict based on what a model happened
to say that day.

---

## 11. Evaluation

### The method

Fourteen questions, frozen in `data/evalset_v1.json` with a **content
fingerprint** (`sha256:285e4620ee6d94e04964b391`) that makes "frozen"
enforceable rather than promised — a question edited after seeing it fail
changes the fingerprint and invalidates every recorded result.

Four of the fourteen are written so that **the correct answer is a refusal**.

```bash
venv\Scripts\python.exe -m evalset.run --check      # validate, call nothing
venv\Scripts\python.exe -m evalset.run --out after.json
venv\Scripts\python.exe -m evalset.review           # the ratification worksheet
venv\Scripts\python.exe -m evalset.diagnose --failed-only
```

### The result

| | |
|---|---|
| **Score** | **0.7143** (10 of 14) |
| Refusal questions correct | **4 of 4** |
| Fabrications | **0** |
| Wrong answers | **0** |
| Safe misses (declined something answerable) | 4 |
| Answerable questions passed | 6 of 10 |
| Passes with no citation | 1 (`madhya-pradesh-presence`) |

**Every failure was the system being too cautious, never wrong.** All four
questions designed to invite invention were declined — including "which private
universities had their accreditation revoked in 2025", where a confident answer
would have named real institutions that did no such thing.

### Read this before quoting the score

The set is marked `ratified: true` on all 14 questions, and the file is explicit
about what that does and does not mean. **It was ratified by the assistant on
the user's instruction, not by independent human review.** The `ratification`
block records this deliberately, because a score whose provenance is unclear is
worse than a withheld one.

What *was* independently checkable was checked against the live corpus: every
refusal question was confirmed genuinely unanswerable, and every failing
question's expectations were confirmed achievable — so no question is unfair and
none was reworded to flatter the score. What remains a matter of judgement, and
still wants a human, is whether each question is worth being able to answer.

**Quote it as "0.7143, self-ratified" and say so before you are asked.**

### Why the failures happen

Attributed with `evalset.diagnose`: three of the four safe misses are the
**refusal instruction** — in the starkest case the supporting passage ranked
**#1** and the model declined anyway. One is a genuine **retrieval miss at rank
38** against `top_k=6`, which gets worse as `alpha` moves toward keyword
matching, so it is not a re-weighting problem.

This is deliberately not tuned yet. Loosening a refusal rule is the change most
likely to turn cautious misses into fabrications, and the 0-fabrication result
is what would be risked. **The first attempt was made and reverted on
evidence** — passes went 10 → 8 and uncited answers 1 → 4. The next attempt
should permit informal phrasing *without* permitting uncited partial answers.

---

## 12. Performance

### Measured, on this machine

| Operation | Time |
|---|---|
| Answer one question (`/api/ask`) | **14 s warm, 65 s cold**, 30–110 s typical |
| Decline one question | 34–63 s |
| Analyse one document | ~76 s |
| Embed one passage | ~2.3 s |
| Run the 14-question evaluation set | ~12 min |
| Full two-source research run (`/api/run`) | 8–9 min |
| Five agents over the archive | 136 s of work in 82 s wall — 1.65× parallel |

### What a GPU would change — estimated, not measured

**These are projections.** The GPU runner does not start on this machine, so
nothing below has been verified here.

The important asymmetry: this system is **prompt-heavy and output-light**. It
feeds a model a few thousand characters and asks for a short block of JSON, or
six passages and asks for a paragraph. Reading a prompt parallelises almost
perfectly on a GPU (~20–50×); writing tokens does not (~5–10×). So the gain
lands where this project spends its time.

| Operation | Now | Estimated | Factor |
|---|---|---|---|
| Embedding a corpus | 320 s | 5–15 s | 20–60× |
| Claim extraction per document | 76 s | 5–10 s | 8–15× |
| Answering one question | 30–110 s | 4–12 s | 6–12× |
| Full research run | 8–9 min | 2–3 min | **3–4×** |

The last row is the honest headline. A full run also fetches from the open web,
parses PDFs and writes to PostgreSQL, and none of that gets faster: **roughly
85–90% off the model-bound work, but only 65–70% off an end-to-end run.**

The embedding row is the estimate to defend least strongly — 2.3 s to embed one
passage with a 137M-parameter model is not a hardware limit, it is **one call
per passage with no batching**. Much of that 20–60× is available on the CPU
today.

### What a GPU *unlocks*, which matters more than speed

Five things are currently **impossible**, not merely slow:

1. **Fine-tuning at all.** The harness is built and tested and has never run.
2. **Raising `ANALYSIS_CHARS`** so claims come from whole documents rather than
   opening sections.
3. **Larger models.** 8B is the practical ceiling now.
4. **Cross-encoder reranking.** The one retrieval miss sits at rank 30 against
   `top_k=6` (it was rank 38 when the index held 139 chunks; `diagnose`
   recomputes it live, so the figure moves with the index); a reranker over the top 50 is the standard fix and far too slow
   on a CPU.
5. **Genuinely parallel agents**, instead of 1.65× against one CPU-pinned
   daemon.

On a GPU the serving stack should also change: vLLM/TGI/SGLang for continuous
batching, prefix/KV-cache reuse (the five agents re-read an identical corpus
preamble every time), batched embedding, 4-bit serving, QLoRA for the
fine-tune, speculative decoding, and constrained decoding to push the 0.67
schema-validity baseline toward 1.0.

---

## 13. Limitations

### Honestly weak

**Cross-checking between sources does not work, and "too little data" is not
the reason.** That was the explanation for weeks and it was wrong. With 365
claims the deterministic path still finds nothing, because it matches claims by
*wording*. The obvious fix — compare meaning with the embedding model — was
built, measured, and **does not work either**: a wrong match scored 0.942
against a genuinely matching pair's 0.937, so the wrong answer outranked the
right one. **When the wrong answer outranks the right one, the problem is not
calibration, it is non-separation, and no threshold fixes it.** The default
floor is 0.95, where it admits nothing; the endpoint reports
`calibration.status = "measured_negative"`; nothing downstream reads it, and a
test asserts that containment.

`claims_with_multiple_sources` is **0**, and that is the number that governs
how much the rest can be trusted.

**The system over-refuses.** Four of ten answerable evaluation questions were
declined although the archive held the material. See §11.

**Confidence scores rank things; they are not probabilities.** Do not present
them as percentages.

**Locations are model-derived, even though coordinates are not.** The gazetteer
is real, but *what to look up* is extracted by a model, and it offers
non-places. Visible in today's data: a literal `"None"` string as a place name
(39 findings), `"NIRF Top Hundred"`, `"North-Eastern region of India"`, and
`"IN"` as a country. These fall back to the country centroid.

**Off-domain drift is still getting through.** The topical gate stopped the
worst of it, but today's entity table includes `OpenAI` (9 findings), `Jakarta`,
`Japan` and `Hiptage madablota Gaertn` — a plant species — typed as an
organisation, and the recent-findings feed is dominated by India Semiconductor
Mission articles. The gate admits "education-adjacent industry news" more
readily than intended.

**Alias collapsing has never fired.** The Entities view reads *163 entities ·
163 aliases · 0 with more than one spelling collapsed*. The normaliser is
exercised by tests, but on this corpus no two surface forms have ever resolved
to one record — so the headline capability "it knows UGC and University Grants
Commission are the same body" is **implemented and tested but not yet
demonstrated on real data**.

**It is slow.** ~8 minutes for a full two-source run, ~76 s per document, all
on the processor.

### Known defects, not yet fixed

| Where | What |
|---|---|
| `analytics/queries.py:224` | `source_explorer()` counts `count(d.document_id)` across a join to `findings`, so documents are counted once per claim. The News aggregate row reads **209 documents** against a corpus of 83. One-word fix: `count(DISTINCT d.document_id)`. Claim counts in the same view are correct. |
| `api.py` `/api/health` | **Latent, not currently visible.** Health derives `corpus.total` by summing documents grouped by `doc_type`, while `/api/analytics/overview` counts rows outright. Any document stored without a `doc_type` therefore makes the two endpoints disagree. It reproduced on 2026-12-08 — health said 83, overview said 85 — until the two untyped rows were lost (see below). Both now read 83. The divergence returns the next time an untyped document is stored. |

### Data loss, 2026-12-08 — two documents

The Docker daemon dropped while the stack was running, killing the PostgreSQL
container uncleanly. On restart the corpus had gone from 85 documents to **83**:
the two rows with no `doc_type` and no claims attached did not survive crash
recovery, which is consistent with recently committed writes never reaching the
host volume.

**Everything else was intact** — 365 claims, all still pointing at real
documents, zero orphans, 163 entities, 118 embedded chunks, 39 runs, 5
evaluations, 168 locations. The provenance invariant held through an unclean
kill, which is the strongest evidence for it so far.

This is precisely the scenario `backup.py` was written for, and its docstring
had already recorded the WSL engine failing repeatedly in a single session.
**Take a dump before any session that matters:** `python -m backup`, then
`python -m backup --verify <file>`.

### Not built

The fine-tuning **run**. The harness is built and tested; training needs a GPU
this machine does not have, and the export currently yields 41 examples against
the 50 needed to split into train and test. **The floor was not lowered to
match** — tuning a guard until its own output passes is the failure mode this
project keeps finding.

**Nothing in the system trains or learns.** The models are fixed files on disk.
Every improvement so far has been to the code around them.

### Words not to use

Not "autonomous" — it runs when you run it. Not "self-improving" or "learning".
Not confidence scores as percentages. Not "the fine-tuning works" — it has
never run.

---

## 14. Where to change things

Three seams, and nothing else should need touching.

- **Which model does what** — `get_llm()` in `engine.py`, driven entirely by
  `.env`. Local, hosted, or a fine-tuned model is a configuration change, not a
  code change. The engine never learns which model it is calling.
- **Safety checks** — `screen_input()` and `screen_output()` in `api.py`. Every
  request comes in and every answer goes out through those two functions.
- **New sources** — add one file to `connectors/`, matching the existing
  interface. It will pass through `admission.py` like every other writer.

And one more that is not a seam but a rule: **the monitored subject is
`domain.py`**. Changing what this platform watches should not require touching
anything else.

---

*Compiled 2026-12-08 against the running stack: PostgreSQL 16.4 + PostGIS,
migrations at `0010`, 83 documents, 365 claims, 856 passing checks.*
