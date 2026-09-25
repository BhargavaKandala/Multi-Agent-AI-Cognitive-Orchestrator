# Project State

**The resume point.** One page, kept current. If you are returning to this
project — or picking it up with no memory of the conversations that built it —
read this first and nothing else.

`CONTEXT.md` is history. `ARCHITECTURE_EVOLUTION.md` is the plan. **This file is
the present tense.**

*Last verified: 2026-09-25, against a running stack.*

---

## 1. The ultimate goal

A **domain research-intelligence platform**: given a question about a monitored
domain, it retrieves real sources, decides which deserve expensive reasoning,
extracts structured claims, resolves who and what those claims are about,
stores them so knowledge **accumulates across runs**, and reports how well each
claim is supported — with every claim traceable to the document it came from.

The domain today is *Educational Policy in India*, set in one place
(`domain.py`). It is a parameter, not an assumption baked through the code.

The end state (Sprint 10) is a corpus large enough to generate an evaluation
dataset from the platform's own accumulated, provenance-carrying output, and to
test whether a fine-tuned small model matches a larger general one on this
domain. **Everything before that is building the instrument that makes such a
dataset trustworthy.** A benchmark assembled from unsourced model output would
measure nothing.

### The claim that distinguishes it

Not "an AI that researches." It is that **every assertion is traceable and every
judgement of support is deterministic.** A system that cannot show its evidence
has no advantage over asking a model directly.

---

## 2. Where it actually is

**Sprint 5 of 10 complete.** Branch `sprint-3-intelligence`; `main` holds the
stable v1.0.2 demo.

| # | Sprint | State |
|---|---|---|
| 1 | Persistent data architecture | **done** |
| 2 | Multi-source ingestion | **done** |
| 3 | Entity modelling + intelligence layer | **done** |
| 4 | Vector store & embeddings | **done** |
| 5 | RAG integration | **done** |
| 6 | Specialised multi-agent graph | not started |
| 7 | Verifier / evaluation loop | not started |
| 8 | Maps, statistics, source exploration | not started |
| 9 | Dataset generation | not started |
| 10 | Fine-tuning experiment | not started |

The pipeline that runs today:

```
QUERY → RETRIEVE → CLASSIFY → ANALYSE → EXTRACT → NORMALISE → STORE
      → RETRIEVE → VERIFY → ANSWER
```

**Live dataset:** 41 documents · 49 source analyses · 16 claims · 27 runs ·
54 embedded chunks across 31 documents.

**Tests:** Sprint 1 **31/31** · Sprint 2 **67/67** · Sprint 3 **77/77** · Sprints 4+5 **66/66**.
No test calls a model — anything a model would decide is stubbed, so a suite
never changes its verdict based on what a model said that day.

### Sprint 3 addendum — measurement (migration `0004`)

The pipeline computed a full metric record every run and **discarded it**, and
`finish_run` had existed since Sprint 1 without ever being called — so every real
run read `running` forever. "Is this improving?" was unanswerable in principle,
not merely unanswered. Now:

* **`retrievals`** — one row per (run, candidate): rank, gate score, gate status,
  which signal terms matched, extracted character count, outcome. **Includes the
  candidates the gate rejected**, which are the half that makes gate precision
  measurable at all.
* **`runs.metrics` (JSONB)** — the per-run record, retained. Runs predating it
  carry `null`, not zeroes.
* `GET /api/retrievals` · `GET /api/runs` · `GET /api/metrics/trend`

**The instrumentation exists; the evidence does not yet.** A trend over runs that
asked different questions is not a controlled comparison, and the trend endpoint
says so itself (`interpretable: false` below ten points). What converts this into
a claim is a frozen evaluation set — Sprint 9. See `DEMO_RUNBOOK.md §2`.

---

### Sprint 4 — semantic retrieval (migration `0005`)

Documents are chunked deterministically, embedded locally, and searchable at
`GET /api/search` with hybrid semantic+lexical ranking. `python -m index_corpus`
fills the index.

**Two blockers were hit and resolved on evidence:**

* `nomic-embed-text` **crashed the Ollama runner** (`0xc0000409`, stack buffer
  overrun) on both embedding endpoints — the same failure class as this
  machine's broken GPU runner. Fixed with a CPU-pinned variant
  (`models/nomic-embed-cpu.Modelfile`); 768-dim vectors in ~2s.
* **ChromaDB was deferred, not rejected.** It was measured to install and work
  under Smart App Control, but adopting it adds 51 packages (10 compiled) and
  bumps pydantic, pydantic_core, uvicorn and anyio *underneath a running FastAPI
  service*. The vector therefore lives in Postgres, which is exactly what
  `chunk_uid` was designed for — Chroma stays a rebuildable index, adoptable
  when corpus size makes approximate search necessary. At 54 chunks,
  brute-force cosine is milliseconds.

**Found while indexing:** `FULLTEXT_CHARS` caps stored document text at **2,000
characters** (longest document in the corpus: 2,780). It was set for reasoning
speed and now silently caps retrieval quality too — most documents yield a
single chunk. Deliberately left unchanged so the demo timing stays predictable;
it is the cheapest quality lever available. See `DEMO_RUNBOOK.md §0.3`.

---

### Sprint 5 — RAG over the corpus

`POST /api/ask` answers from what is already indexed, in ~40-60s rather than the
~8 minutes a full run takes. Three rules are enforced in **code**, not asked for
in a prompt:

1. The model answers only from the supplied passages.
2. **Citations are validated against those passages.** A fabricated `[7]` when
   six were supplied is detected and reported in `invalid_citations`, never
   rendered as though it resolved. Fabricated provenance inside a system whose
   whole claim is traceability is worse than none.
3. **Refusal is a legitimate answer.** Verified: an unanswerable question
   returned `refused: true` with zero citations instead of inventing one.

---

## 3. What is honestly weak

Written down because a demo invites the opposite, and because the next person
to touch this needs to know where the thin ice is.

* **The corpus is too small to corroborate anything.** All 15 distinct claims
  are `single_source`. Corroboration is implemented and tested; it has simply
  never had two sources describing the same fact. The number to watch is
  `independently_corroborated` — it is 0, and that is a property of the corpus,
  not a bug.
* **Contradiction detection has never fired on real data.** Code and tests
  pass; no real contradiction has been observed, for the same reason.
* **Confidence values are uncalibrated.** They rank; they are not probabilities.
  Do not present them as such.
* **The decision layer's saving is unproven in production.** On the last real
  run `reasoning_calls_avoided = 0`: the deterministic gate had already narrowed
  5 candidates to 2, and the precedence rule correctly blocked the only skip.
  Its benefit has been measured only in synthetic tests (~2.5s rejection vs
  ~150s analysis).
* **Geography is model-derived.** `finding_locations` holds administrative names
  and an unpopulated PostGIS point column. No gazetteer, no coordinates, no map.
  Every row is labelled `model`, and the interface says so.
* **It is slow.** A 2-source run takes roughly 9 minutes, CPU-pinned. This is a
  hardware constraint, not a design one.

---

## 4. Invariants — do not break these

These were each paid for with a bug. Changing them is a decision, not a tidy-up.

1. **Provenance is structural.** `findings.document_id` is `NOT NULL`; a
   relationship is believable only through `relationship_evidence`. There is no
   code path that records a claim without saying where it came from.
2. **Identity, corroboration and contradiction never call a model.** Whether
   two spellings are one actor must answer the same way every time.
3. **The deterministic relevance gate outranks the classifier.** The 3B once
   called a plainly on-topic article `OFFTOPIC` at 0.988 confidence. When the
   gate has cleared a source, a contrary classification deprioritises it — it
   never skips it.
4. **Raw model JSON never reaches the database.** `schemas.py` validates
   item-by-item; rejects are counted and reported, not silently dropped.
5. **Routing sets priority, not permission.** Only `SKIP` and injection risk
   block analysis. Routing once emptied an entire run by acting as a veto.
6. **Do not "upgrade" the extractor to the 8B.** Measured over three trials:
   planning slower (5.8s vs 3.0s) *and worse*; extraction identical for 2.6×
   the time. See `DEVELOPMENT.md §5`.
7. **Counting units are named.** Findings are not claims. Corroboration buckets
   partition claims; `total_findings` and `distinct_claims` are both reported
   because conflating them invents corroboration that does not exist.
8. **Measurement never fails a run.** `begin_run`, `record_retrievals` and
   `finish_run` are each wrapped so that losing a measurement row cannot break a
   run that otherwise succeeded. `finish_run` lives in the same `finally` that
   guarantees a terminal status.
9. **Rejected candidates are kept.** The gate's discards are recorded with their
   scores. Deleting them would make gate quality unmeasurable forever.

---

## 5. Resuming work

```bash
docker compose up -d                                   # database
cd intel_engine
venv\Scripts\python.exe -m alembic upgrade head        # schema
venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. **There is no build step** — the dashboard is
vanilla JS served from `static/`.

Full setup, model creation and troubleshooting: `docs/DEVELOPMENT.md`.

---

## 6. The next action

**Grow the corpus. It needs no new code and it now blocks three things.**

Semantic retrieval, corroboration and contradiction detection are all built,
tested and starved: 41 documents, every claim single-sourced, most documents
yielding a single chunk. None of them can be *evaluated* at this size, so
building more on top of them is building on an unmeasured foundation.

```bash
venv\Scripts\python.exe -m ingest --limit 20      # broaden the corpus
venv\Scripts\python.exe -m index_corpus --limit 50  # then re-index
```

Worth doing alongside it: raise `FULLTEXT_CHARS` from 2,000 on a few documents
and measure what it costs in run time versus what it gains in finding quality.
It is one environment variable and currently caps everything downstream.

**Then Sprint 5 — RAG.** The retrieval half is now in place; Sprint 5 feeds
retrieved chunks back into the answer so the model reasons over the accumulated
corpus rather than only over the current run's articles.

Still unwritten from the Sprint 3 brief: the final engineering report and the
demo script. `DEMO_RUNBOOK.md` now covers most of what the demo script needed.
