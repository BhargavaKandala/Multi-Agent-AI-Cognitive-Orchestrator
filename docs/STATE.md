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

**Sprint 3 of 10 complete.** Branch `sprint-3-intelligence`; `main` holds the
stable v1.0.2 demo.

| # | Sprint | State |
|---|---|---|
| 1 | Persistent data architecture | **done** |
| 2 | Multi-source ingestion | **done** |
| 3 | Entity modelling + intelligence layer | **done** |
| 4 | Vector store & embeddings | not started |
| 5 | RAG integration | not started |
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
0 chunks (Sprint 4 fills chunks).

**Tests:** Sprint 1 **31/31** · Sprint 2 **67/67** · Sprint 3 **77/77**.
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

**Sprint 4 — vector store and embeddings.** The `chunks` table exists and is
empty; `chunk_uid` is the key ChromaDB will share, so Chroma can be deleted and
rebuilt from Postgres alone.

The prerequisite worth doing first: **the corpus needs to be larger before
retrieval quality can be judged at all.** With 41 documents and no claim
supported twice, neither vector retrieval nor corroboration can be evaluated
honestly. Running ingestion to broaden the corpus is the highest-value next
step, and it needs no new code.

Still unwritten from the Sprint 3 brief: the final engineering report and the
demo script.
