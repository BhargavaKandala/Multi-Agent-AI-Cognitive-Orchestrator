# Architecture

**Current state:** v2 Sprint 12 — multi-agent research over a persistent
intelligence layer, measured against a frozen evaluation set
**Branch:** `sprint-3-intelligence` · **Stable demo:** `main` (v1.0.2)
**Verified:** 2026-12-08

*The prose-level companion to this file is
[`../COMPLETE_DOCUMENTATION.md`](../COMPLETE_DOCUMENTATION.md).*

---

## 1. The pipeline

```
QUERY → RETRIEVE → CLASSIFY → ANALYSE → EXTRACT → NORMALISE → STORE
      → RETRIEVE → VERIFY → ANSWER
```

| Stage | Owner | Model? |
|---|---|---|
| QUERY | `query_planner.py` | SLM — turns prose into search terms |
| RETRIEVE | `pipeline.py`, `connectors/` | no |
| *gate* | `relevance.py` | no — deterministic, specificity-weighted |
| CLASSIFY | `decision/` | SLM — one token per question |
| ANALYSE | `engine.py` (LangGraph) | LLM + VLM |
| EXTRACT | `intelligence/extract.py` | SLM — proposes, never persists |
| NORMALISE | `intelligence/normalise.py` | **no** |
| STORE | `intelligence/persist.py`, `storage/` | no |
| VERIFY | `intelligence/corroborate.py` | **no** |
| ANSWER | `engine.synthesize_across_sources` | LLM |
| *ask* | `retrieval/rag.py` + `/api/ask` | LLM — answers from the stored corpus; citations validated deterministically |

**A second path exists as of Sprint 6** (`POST /api/research`), and the reason it
is separate is economic: its fan-out runs over the **indexed corpus**, where a
sub-question costs seconds, not over fresh web analysis, where a document costs
~150s.

```
PLAN → (RESEARCH + ANALYSE) x N → VERIFY → SYNTHESISE
```

| Stage | Owner | Model? |
|---|---|---|
| PLAN | `agents/planner.py` | SLM — decompose into sub-questions |
| RESEARCH | `agents/researcher.py` | **no** — retrieval is arithmetic |
| ANALYSE | `agents/analyst.py` | LLM — answer one sub-question |
| VERIFY | `agents/verifier.py` | **no** — count what is and is not sourced |
| SYNTHESISE | `agents/synthesiser.py` | LLM — combine, citations renumbered globally |

---

## 2. The two invariants

### Provenance is structural

Every finding carries `document_id NOT NULL`. Every relationship is believable
only through `relationship_evidence`, which names the findings and documents
supporting it. **There is no way to record a claim, or a connection between two
entities, without saying which source produced it.** That is enforced by the
schema, not by convention.

`GET /api/intelligence/findings/{id}` returns the whole trail in one call:
claim → document → source → URL, plus entities, locations, corroborating
findings, contradictions, and the decisions taken about the document.

### Determinism where it counts

Identity, corroboration and contradiction **never ask a model**. Whether two
spellings are one actor must have the same answer every time; a knowledge base
whose identity rules drift is not a knowledge base.

A model proposes structure. `intelligence/schemas.py` disposes. Raw model JSON
never reaches the database.

---

## 3. Layers

```
┌─────────────────────────────────────────────────────────┐
│ EVIDENCE      sources → documents                       │
│               url, publisher, published_date, licence,  │
│               retrieved_at, content_hash                │
├─────────────────────────────────────────────────────────┤
│ FINDINGS      structured claims, each tied to ONE        │
│               document. type, statement, statement_key,  │
│               event_date, confidence, extraction_method  │
├─────────────────────────────────────────────────────────┤
│ ENTITIES      canonical actors + aliases                 │
│               finding_entities links them to claims      │
├─────────────────────────────────────────────────────────┤
│ RELATIONSHIPS typed edges, each backed by                │
│               relationship_evidence                      │
├─────────────────────────────────────────────────────────┤
│ VERIFICATION  corroboration (computed on read)           │
│               contradictions (stored, never resolved)    │
└─────────────────────────────────────────────────────────┘
```

---

## 4. Module map

```
intel_engine/
  api.py              FastAPI: the only path into the engine; guardrail chokepoint
  domain.py           the monitored domain — change the subject here and nowhere else
  query_planner.py    prose → search plan
  pipeline.py         news retrieval (shared library, two callers)
  relevance.py        deterministic gate — OUTRANKS the classifier on relevance
  engine.py           LangGraph cognition: research → analysis → critic (cyclic)
  vision.py           VLM: reads each document's lead image
  ingest.py           scheduled multi-source ingestion (LLM-free)
  scheduler.py        APScheduler wrapper, off by default

  connectors/         one module per upstream, one interface
    base.py           HTTP, robots, script-aware prose validation, extraction
    gov_portal.py     discovery-driven government sources (UGC, AISHE)
    gov_report_pdf.py PDF fetch + quality gate
    research_papers.py OpenAlex
    news.py           wraps pipeline.py
    datasets.py       data.gov.in (needs a key)

  decision/           ← Sprint 3
    base.py           DecisionProvider protocol, DecisionSpec, Decision
    local_logit.py    the working provider — token logprobs
    jev.py            explicit unimplemented placeholder
    routing.py        confidence-gated priority

  intelligence/       ← Sprint 3
    schemas.py        validated contracts (closed vocabularies)
    extract.py        one model call per document
    normalise.py      entity keys, statement keys, Indian numbering — no model
    persist.py        writes with every reference resolved
    corroborate.py    source counting, syndication detection, contradictions

  agents/             ← Sprint 6
    base.py           agent contract: failure isolation + trace — cannot raise
    planner.py        decompose the question (SLM)
    researcher.py     retrieve evidence — NO MODEL
    analyst.py        answer one sub-question (LLM)
    verifier.py       deterministic sourcing check — NO MODEL
    synthesiser.py    combine, renumbering citations globally (LLM)
    graph.py          DAG assembly, bounded fan-out, measured parallelism

  retrieval/          ← Sprints 4-5
    chunker.py        deterministic splitting — NO MODEL
    embed.py          local embeddings via Ollama (CPU-pinned)
    search.py         cosine + lexical hybrid ranking — no model, no numpy
    rag.py            context building + CITATION VALIDATION — no model

  index_corpus.py     CLI: chunk and embed stored documents

  storage/
    db.py             engine, pooling, actionable errors
    models.py         18 tables (incl. `retrievals`; `chunks` now carries vectors)
    repositories.py   the only module that writes SQL
    migrate_sqlite.py one-time v1 import

  geo/                gazetteer lookup + coordinate backfill — NO MODEL
  analytics/          read-only SQL behind the dashboard — NO MODEL
  evalset/            the 14 frozen questions, scorer, diagnose, review
  dataset/            versioned training export with a declared quality floor
  finetune/           the fine-tuning harness — built, tested, never run
  admission.py        the ONE gate every document passes before storage
  backup.py           pg_dump / verify / restore

  static/             zero-dependency dashboard (ui.js / views.js / app.js)
  migrations/         Alembic, 0001 → 0010
  tests/              eleven executable Python suites (856 checks) + 1 Node suite
```

---

## 5. Model roster

Five roles, each on the smallest model that does its job. Published by
`/api/health` so the claim is checkable rather than asserted.

| Class | Role | Model | Why |
|---|---|---|---|
| SLM 3B | query planning, extraction, **decisions** | `llama3.2-3b-cpu` | highest-frequency calls; measured equal to the 8B at extraction and *better* at planning |
| LLM 8B | fact-check / self-critique | `llama3-cpu` | a 3B over-flags valid analysis |
| LLM 8B | brief + cross-source synthesis | `llama3-cpu` | prose quality |
| VLM 1.8B | lead-image evidence | `moondream-cpu` | describing a photo is easier than reasoning about one |
| Embedder 137M | semantic retrieval | `nomic-embed-cpu` | 768-dim; stock variant crashes the runner, must be CPU-pinned |

All local, CPU-pinned, one Ollama daemon, one wire format — with one
qualification. The **reasoner** has a configured hosted fallback
(`REASONER_FALLBACK_PROVIDER=sarvam`, `sarvam-30b`) that fires only if the
local reasoner call raises. Extraction, planning, embedding and vision never
leave the machine. Empty that variable for a strictly local deployment.

---

## 6. What is NOT implemented

Stated explicitly so nothing here is mistaken for a capability:

* **RAG inside the run loop** — `POST /api/ask` answers from the accumulated
  corpus, but `/api/run` still reasons only over the articles it fetched. Wiring
  corpus retrieval into the run's own analysis is not done.
* **Jev provider** — see `docs/DECISION_LAYER.md §7`.
* **Multi-agent decomposition inside `/api/run`** — `POST /api/research` is the
  five-role pipeline, but `/api/run` still uses the v1 two-node graph over
  freshly fetched articles. Unifying them is deliberately not done: the agent
  fan-out is affordable only over the indexed corpus.
* **The fine-tuning run** — the Sprint 10 harness is built and tested and has
  never executed. Nothing in this system trains or fine-tunes: model weights
  are fixed local files, so the system improves by corpus growth and tuning,
  never by the model learning.
* **Corroboration that fires** — neither the wording-based nor the
  meaning-based path produces a single corroborated claim.
  `claims_with_multiple_sources` is 0. The semantic path was measured and found
  non-separable, and is wired to nothing. See `../COMPLETE_DOCUMENTATION.md §13`.

**Now implemented, and previously listed here as missing:** geography (Sprint 8
built the gazetteer, the coordinates and the map — 145 of 168 locations placed)
and quality/reward scoring (Sprint 7). A controlled measure of improvement also
exists now: the frozen evaluation set, Sprint 12.

---

*See also: `docs/DECISION_LAYER.md`, `docs/DATABASE.md`, `docs/API.md`,
`docs/DEVELOPMENT.md`, `docs/ARCHITECTURE_EVOLUTION.md` (the ten-sprint plan),
`CONTEXT.md` (change log).*
