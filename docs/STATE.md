# Project State

**The resume point.** One page, kept current. If you are returning to this
project — or picking it up with no memory of the conversations that built it —
read this first and nothing else.

`CONTEXT.md` is history. `ARCHITECTURE_EVOLUTION.md` is the plan. **This file is
the present tense.**

*Last verified: 2026-12-08, against a running stack.*

*For the complete reference — architecture, modules, API, data model,
evaluation — see [`../COMPLETE_DOCUMENTATION.md`](../COMPLETE_DOCUMENTATION.md). This file stays
short on purpose: it is the resume point, not the manual.*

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

**All twelve sprints built** (10's experiment blocked — see below). The default
branch is `sprint-3-intelligence` (changed from `main` on 2026-12-09, so a plain
clone now gets the current work); `main` is kept as the stable v1.0.2 demo.

Sprints 11 (semantic corroboration — measured negative, retained as an
inspection tool) and 12 (the frozen evaluation set) came after the original
ten-sprint plan and are covered in §3 and §6.

| # | Sprint | State |
|---|---|---|
| 1 | Persistent data architecture | **done** |
| 2 | Multi-source ingestion | **done** |
| 3 | Entity modelling + intelligence layer | **done** |
| 4 | Vector store & embeddings | **done** |
| 5 | RAG integration | **done** |
| 6 | Specialised multi-agent graph | **done** |
| 7 | Verifier / evaluation loop | **done** |
| 8 | Maps, statistics, source exploration | **done** (map now mappable) |
| 9 | Dataset generation | **done** |
| 10 | Fine-tuning experiment | **harness done; experiment blocked** |
| 11 | Semantic corroboration | **done — and measured negative; see §3** |
| 12 | Frozen evaluation set | **done; ratified 2026-10-16, score 0.7143** |

The pipeline that runs today:

Two paths now exist, and the difference matters:

```
/api/run      QUERY → RETRIEVE → CLASSIFY → ANALYSE → EXTRACT → NORMALISE
              → STORE → VERIFY → ANSWER                        (~8 min, fetches the web)

/api/research PLAN → (RESEARCH + ANALYSE)xN → VERIFY → SYNTHESISE
                                                 (~45-90s, reads the stored corpus)

/api/ask      RETRIEVE → ANSWER                  (~40-60s, single question)
```

**Live dataset** (verified 2026-12-08):
**83 documents** · **365 claims** (all 365 carrying a source document) ·
**163 entities** · 72 relationships · 118 embedded chunks across 61 documents ·
145 of 168 locations placed on real coordinates · 39 runs · 5 graded
evaluations. Every document carries a real source and authority tier — tier 5
(unattributed) is now empty.

`analyse_corpus.py` is the tool that grew the claims. It filled a real gap:
`ingest.py` grows what is SEARCHABLE and `/api/run` was the only thing that
produced CLAIMS — and it fetches from the web, so there was no way to analyse a
document already in the store. 41 usable documents remain un-analysed, at
roughly 60-115s each.

**Tests (2026-12-08):** 49 · 85 · 81 · 86 · 52 · 45 · 46 · **201** · 65 · 43 ·
103 — **856 checks across eleven suites, all passing**, plus 20 frontend checks
counted separately because they need Node. Sprint 9 scales with the number of
exported examples, so 856 is not a constant.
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

> **Since fixed.** `FULLTEXT_CHARS` is now 200,000 — the archive keeps whole
> articles — and truncation moved to the prompt, where it buys speed:
> `ANALYSIS_CHARS` 6,000, `EXTRACT_CHARS` 4,000. The longest stored document is
> now 14,657 characters. **11 documents stored under the old rule are still
> pinned at exactly 2,000** and cannot be recovered without re-fetching.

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

### Sprint 6 — specialised multi-agent architecture (migration `0006`)

`POST /api/research`: plan → (research + analyse) per sub-question → verify →
synthesise. Five roles in `agents/`, each with its own prompt and contract.
**Two call no model**: the researcher and the verifier.

* **Bounded by construction.** A DAG with a capped fan-out — no back edge, so no
  loop to cap. v1's analysis graph does cycle and needs a revision limit.
* **Failure isolation.** Every agent goes through a wrapper that cannot raise.
  One failure degrades the run; the planner failing falls back to researching
  the question as asked.
* **Citations renumbered globally.** Each sub-answer numbered its own passages
  from 1, so three sub-answers all had a `[1]` meaning different documents.
  Renumbering by chunk identity also collapses a passage cited twice into one
  number instead of presenting one source as two.
* **Parallelism measured, not assumed.** 135.8s of agent time in 82.1s of wall
  clock on a 3-way fan-out — the overlap is real, which contradicted the
  expectation that one Ollama daemon would fully serialise it.
* **Traces persist** to `runs.agent_trace` with per-role timing. Returning a
  trace and keeping nothing is the defect migration 0004 fixed for metrics.

**A defect this sprint found in its own verdict logic:** the first real run
reported `grounded: true` having answered nothing, because an empty answer
trivially has no bad citations. `answered` is now separate from `grounded`, and
`outcome` names what happened without the reader having to infer it.

---

### Sprint 7 — grading and bounded revision (migration `0007`)

Every multi-agent run is now graded, and the score is stored in its own
`evaluations` table so quality over time is plottable.

**The grader calls no model.** A score produced by asking a model "how good was
that?" is another generated paragraph; a chart built on one plots noise. Four
sub-scores (citation validity, sourcing, coverage, evidence depth) combine into a
weighted composite, and **the weights are stored with every row** — if they ever
change, old and new composites are not comparable, and `weight_sets_seen` makes
that visible instead of leaving a silent kink in the chart.

**What the score measures:** how well-sourced an answer is, **not whether it is
true**. A confidently wrong claim with a real citation scores well.

**Defects are typed and routed.** Six kinds, each naming the agent that can fix
it: a fabricated citation is the analyst writing past its evidence; a citation
the synthesis invented is the synthesiser's own error; thin evidence is a
retrieval problem, so it goes back to the researcher to look *wider* rather than
to the analyst to try harder on the same passages.

**Revision is bounded three ways.** Sprint 6's graph was safe because it had no
backward edge; this sprint adds one, so: `MAX_REVISIONS` caps the passes, only
retryable defects trigger anything, and **a revision that does not raise the
composite is discarded**. Without that last rule the loop is a random walk with
a hopeful name. A run with no evidence anywhere in the corpus is deliberately
*not* retryable — looking again cannot conjure documents that do not exist.

**Measured, and it corrected something I had assumed.** Across four live runs of
one question, three answered first time at composite 1.0; one had the analyst
refuse on 5 passages, and the revision widened retrieval to 9, got an answer in
2.65s, and reached 1.0. So the analyst's refusal is **non-deterministic at the
margin** — which means part of the Sprint 6 refusals were a retrieval-width
problem, not purely corpus thinness as I first reported. It also means run-to-run
score variance is real, and is exactly why a frozen evaluation set is still the
prerequisite for any claim of improvement.

`GET /api/evaluations` · `GET /api/evaluations/defects`

---

### Sprint 8 — geography and analytics (partial, deliberately)

**The analytics layer is done.** Five read-only endpoints, every number a SQL
aggregate so each figure can be checked against the query behind it, and counts
always shipped beside proportions — "60% government sources" over five documents
is true and useless without the denominator.

**A real gazetteer now exists** (`geo/`): 37 places, 36 states and union
territories, 45 aliases including former names, because documents span years and
a 2016 circular saying "Orissa" means the same place as a 2024 one saying
"Odisha". No model, no network, no dependency — **coordinates must come from a
lookup**, since a model asked for a latitude returns a plausible number, which is
wrong and confident. All 12 stored locations now carry real PostGIS points,
relabelled from `model` to `gazetteer`.

**The map was NOT built at the time, because every one of those 12 locations was
`"India"`** — no state, district or city anywhere in the data, so a map would
have shown exactly one marker. `/api/analytics/geography` returned
`mappable: false` and said why, rather than rendering a near-empty map.

**That bottleneck is now fixed.** It was the extraction prompt, not the
gazetteer: locations were mentioned in one unemphasised line, so the model
filled `country: India` and stopped. The prompt now states that country alone is
almost never right — every claim here is about India, so it carries no
information — and gives three worked examples. Measured afterwards: **61
locations carrying a state across 11 distinct states**, from zero. `mappable`
went `false → true`, markers `1 → 11`, coordinate coverage 12 country-level rows
→ 74 of 104.

One constraint still stands and is recorded rather than left to be discovered:
there are **no boundary polygons**, so a point or bubble map is supportable and a
choropleth is not.

Still imperfect, and visible rather than hidden: the model also writes
non-places into place fields ("NIRF Top Hundred", "North-Eastern region of
India"), which fall back to the country centroid. Of 19 distinct stored place
names, 5 resolve within India, 8 are genuinely foreign — the corpus now holds
comparative international papers — and the rest are extraction noise. The
gazetteer refusing to place Japan or Finland is the design working.

**What the analytics surfaced immediately:**

* **8 documents are too thin to be worth reading** — 14, 93, 97 and 100
  characters among them. Each cost a full reasoning pass. The 97-character case
  found in Sprint 3 was not an outlier.
* **33 of 42 documents have no source attribution at all**, so they default to
  authority tier 5. Only the 9 ingested through connectors carry a real tier —
  the `/api/run` path stores documents without a `source_id`.
* **37 of 42 documents have no parsable published date**, so a time trend is
  currently impossible. One series point exists.
* `claims_with_multiple_sources` is **0**, confirming again that nothing in the
  archive is corroborated.

`GET /api/analytics/{overview,trends,geography,sources,entities}`

---

### Sprint 9 — versioned dataset export (migration `0008`)

`python -m dataset.build` turns accumulated research into JSONL plus a dataset
card, and records the export in `dataset_versions` with the quality floor that
was applied and a content hash — so two exports with the same hash are provably
the same data.

**Two rules carry the weight.** First, the split is **by document, never by
example**: several examples derive from one document, and splitting at the
example level puts the same source text on both sides of the train/validation
line, producing a score that means nothing. Second, a split that cannot mean
anything is **refused** — below 20 documents or 50 examples the exporter writes
one unsplit pool and explains why, instead of producing a 2/1 split and calling
it a dataset.

**The first real export: 3 examples from 3 documents.** Out of 10 candidates:
2 documents rejected as too short, 5 runs rejected for having no stored answer.
The split was refused. That is the Definition of Done working — it asked for
"an honest count of how many examples actually cleared it", and 3 is the honest
count. The dataset card says in its own words that the data is **not fit for
fine-tuning** and **not a measure of truth**.

**The same defect, found a third time.** The final answer was computed, returned
in the HTTP response, and discarded — exactly as run metrics were before
migration 0004 and the agent trace before 0006. It surfaced because the exporter
needed the answer text and there was nothing to read. `runs.answer` and
`runs.citations` now exist. The pattern is worth naming: anything this system
produces and does not store cannot later be measured, compared or exported, and
that cost is always discovered later than the cost of storing it.

---

### Sprint 10 — the fine-tuning harness (no training possible here)

The experiment cannot run on this machine and the harness says so. `python -m
finetune.run preflight` reports four blockers, including `nvidia-smi exited 4` —
the broken CUDA setup confirmed empirically rather than asserted.

**What was built, and it is the half that matters most:** the baseline is
measurable *today*, and must be measured first. A baseline taken after seeing a
candidate's score is not a comparison.

Current prompt-only 3B on the extraction task: **schema validity 0.67, entity F1
0.091, exact-claim F1 0.214, claim-count ratio 1.0**, ~125s per example.

`preflight` separates three states, because they are different: **blockers** (it
cannot run), **invalidators** (it can run and the result would be meaningless),
and **warnings**. The invalidator is the dangerous one — nothing stops the run,
it finishes, prints a number, and the number is noise.

`compare` can return **`not_worth_it`**, which the Definition of Done explicitly
requires as a legitimate outcome, and `inconclusive` separately, because "no
difference" and "cannot measure" are different claims. Schema validity is a gate
rather than a tradeable metric: a model that emits invalid JSON breaks the
pipeline whatever else improved.

**Two of my own measurement errors, caught by running it:**

1. The first baseline scored **0% schema validity** — because I called the model
   raw while the production path uses `with_structured_output(method="json_schema")`,
   which constrains generation with a grammar. Left uncorrected, that 0% would
   have been the number a fine-tune was compared against, and any trained model
   would have looked like a breakthrough. Fixed; both modes now exist and the
   report states which was used.
2. The primary metric was **structurally incapable of moving**. It was
   exact-match claim F1 via `statement_key()` — but that is a *lossy grouping*
   key for corroboration, so two correct extractions worded differently score
   zero. Changed to `entity_f1`, where `name_key()` gives genuinely canonical
   identity. Changed *after* seeing a result, which breaks my own rule, so the
   justification is recorded in the code: it was replaced for being unable to
   measure, not for being unflattering.

Also observed: schema validity moved **1.0 → 0.67 between identical runs** on 3
examples — direct evidence for the 30-example floor the preflight enforces.

---

## 3. What is honestly weak

Written down because a demo invites the opposite, and because the next person
to touch this needs to know where the thin ice is.

* **Corroboration cannot fire, and it is NOT a corpus-size problem.** This was
  reported as "the corpus is too small" for several sprints. That explanation is
  now disproven: **365 claims across 83 documents still produce zero
  matches.** Corroboration groups claims by `statement_key`, which requires
  near-identical wording, so two sources stating the same fact in their own
  words never group and never corroborate.

  The deterministic path is deliberately unchanged, because its failure
  direction is the safe one: grouping on shared entities would assert that two
  sources confirm each other when they may be saying different things, and
  inventing confirmation is far worse here than under-reporting it.

  **A semantic path now runs alongside it** (`intelligence/semantic.py`,
  `GET /api/intelligence/semantic-corroboration`, migration `0009`). It compares
  claim MEANING via the embedding model, behind four guards: a high floor,
  different sources required, **figures must agree** — two semantically
  identical claims with clashing numbers are a contradiction, not support — and
  both statements always returned so the judgement can be overruled.

  **The floor has now been calibrated, and the result is negative.** Swept
  over 312 embedded claims across different sources: at every usable floor,
  *every* admitted pair was a false positive, and all of them share one shape —
  **same subject, different assertion**. "NEP 2020 gives importance to
  foundational literacy" and "NEP 2020 is a policy that claims to bring about
  changes" scored 0.942.

  The cause was measured rather than guessed: the shared subject phrase
  dominates the vector, and stripping it drops similarity by 0.14–0.29. That
  fix was then tried and **rejected**, because it does not separate the classes
  either — false positive 0.769 against true agreement 0.800, which is noise.
  Whole-statement, the ordering is actually **inverted**: the false positive
  scored 0.942 against the true agreement's 0.937. **When the wrong answer
  outranks the right one, the problem is not calibration, it is
  non-separation, and no threshold fixes it.**

  So the default floor is 0.95, where it admits nothing; the endpoint returns
  `calibration.status = "measured_negative"` with the figures; and
  `/api/intelligence/corroboration` stays authoritative. The module is retained
  as an **inspection tool** — lower the floor deliberately and read pairs.
  Nothing downstream reads it, which is why a false positive here is contained;
  a test asserts that containment so it cannot quietly be wired into scoring.

  One real defect fell out of the sweep. `numbers_agree` applied *relative*
  tolerance to every figure, so the "UGC (Promotion of Equity) Regulations,
  **2012**" and the "...**2026**" were reported as agreeing: |2012−2026| / 2026
  is 0.69%, inside the 2% tolerance. They are different instruments. A year is
  an identifier, not a quantity, and now must match exactly — the same
  year-versus-quantity conflation that produced `10 vs 2020` in contradiction
  detection, found in a second place.
* **Contradiction detection was broken by construction; now fixed.** It grouped
  candidates by `statement_key` and compared only within a group — but a
  contradiction is by definition two claims whose statements *differ*, so they
  always had different keys, never grouped, and were never compared. Proven on
  live data: one document contained both "launched in 2015" and "launched in
  2019" about the same policy, and `detect()` returned nothing.

  Now grouped by shared canonical entity + finding type: **8 candidates where
  there were 0**. Two refinements were needed on the way. Comparing *numbers*
  across the wider net produced nonsense ("10 key areas" vs "NEP 2020" read as
  `10 vs 2020`), so numbers are still compared only within a statement group.
  And same-subject differing dates are labelled `date_divergence`, not
  `date_mismatch`, because two dates for one body may be two separate events —
  the live data contained a 1953/2024 pair that is not a disagreement.
* **Confidence values are uncalibrated.** They rank; they are not probabilities.
  Do not present them as such.
* **The decision layer's saving is unproven in production.** On the last real
  run `reasoning_calls_avoided = 0`: the deterministic gate had already narrowed
  5 candidates to 2, and the precedence rule correctly blocked the only skip.
  Its benefit has been measured only in synthetic tests (~2.5s rejection vs
  ~150s analysis).
* **Geography: the coordinates are trustworthy, the place names are not.**
  (This bullet used to read "no gazetteer, no coordinates, no map", which has
  been wrong since Sprint 8 built all three — see the Sprint 8 section above.)
  The gazetteer is real and 145 of 168 locations now carry PostGIS points, so
  the map renders. But **what to look up is still extracted by a model**, and
  it writes non-places into place fields. Visible in today's data: a literal
  `"None"` string as a place name (39 findings), `"NIRF Top Hundred"`,
  `"North-Eastern region of India"`, and `"IN"` as a country. These fall back
  to the country centroid. Rows are labelled by `extraction_method`, so
  gazetteer-resolved and model-derived are distinguishable.
* **Alias collapsing has never fired on real data.** The Entities view reads
  *163 entities · 163 aliases · 0 with more than one spelling collapsed*. The
  normaliser is exercised by tests, but no two surface forms in this corpus
  have yet resolved to one record — so "it knows UGC and University Grants
  Commission are the same body" is implemented and tested, **not demonstrated**.
* **Off-domain drift still gets through the topical gate.** `OpenAI` (9
  findings), `Jakarta`, `Japan` and `Hiptage madablota Gaertn` — a plant
  species, typed as an organisation — are all in the entity table, and the
  recent-findings feed is dominated by India Semiconductor Mission articles.
  The gate admits education-adjacent industry news more readily than intended.
* **It is slow.** A 2-source run takes roughly 9 minutes, CPU-pinned. This is a
  hardware constraint, not a design one.

### Incident 2026-12-08 — two documents lost to an unclean Docker stop

The Docker daemon dropped while the stack was running, killing the PostgreSQL
container uncleanly. On restart the corpus had gone **85 → 83**: the two rows
with no `doc_type` and no claims attached did not survive crash recovery,
consistent with recently committed writes never reaching the host volume.

**Everything else was intact**, and this is the strongest evidence yet for
invariant 1: 365 claims, **all still pointing at real documents, zero
orphans**, plus 163 entities, 118 embedded chunks, 39 runs, 5 evaluations, 168
locations.

`backup.py` was written for exactly this and its docstring had already recorded
the WSL engine failing four times in one session. The lesson is operational,
not architectural: **take a dump before any session that matters.**

```bash
venv\Scripts\python.exe -m backup
venv\Scripts\python.exe -m backup --verify <file>
```

### Two counting defects found 2026-12-08, not yet fixed

* **`source_explorer()` inflates its document count.**
  `analytics/queries.py:224` does `count(d.document_id)` across a join to
  `findings`, so a document is counted once per claim it produced. The News
  aggregate row reads **209 documents** against a corpus of 83. The claim
  counts in the same view are correct. One-word fix:
  `count(DISTINCT d.document_id)`. Until it is fixed, **do not show the
  Sources view in a demo** — the number on screen is wrong.
* **Two endpoints disagree about how many documents exist.**
  `/api/health` reports `corpus.total = 83`; `/api/analytics/overview` reports
  `documents = 85`. Health excludes the two rows with no `doc_type`. Neither is
  lying, but the dashboard can show both.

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

**DONE — ratified 2026-10-16, score 0.7143 (10/14).** See the `ratification`
block in `data/evalset_v1.json` for who signed it off and what was verified;
the short version is that the assistant ratified its own drafted questions on
instruction, every refusal question was confirmed genuinely unanswerable
against the corpus, and every failing question's expectations were confirmed
achievable — so no question is unfair and none was reworded to flatter the
score. A human should still review judgement (1), whether each question is
worth answering.

**The next action is now what ratification unblocked: fix the over-refusal.**
Three of the four failures are the refusal prompt (supporting passage ranked #1
or #2 and the model declined anyway); one is a retrieval miss at rank 30
against `top_k=6`. Both are measurable now — a change either moves 0.7143 or it
does not. The first attempt at this has already been made and reverted on
evidence (passes 10 -> 8, uncited answers up 1 -> 4), so the next attempt
should be narrower: permit informal phrasing WITHOUT permitting uncited partial
answers, which is what broke it.

---

**Superseded: RATIFY the frozen evaluation set.** It now exists in draft (`evalset/`,
`data/evalset_v1.json`): 14 questions, 4 of them questions the system should
decline, with a content fingerprint that makes "frozen" enforceable rather than
promised. It has been run end to end: **10 of 14 passed, 4 of 4 refusals
declined correctly, 0 fabrications, 0 wrong answers** — every failure a safe
miss. What it does not have is agreement. Every question is
`ratified: false`, and the runner withholds the headline score while that is
true, because scoring against an expectation nobody has agreed to measures
agreement with whoever drafted it.

Ratification is reading, not coding — three judgements per question: is it worth
answering, are the expectations really required rather than one phrasing among
several, and for the refusal questions, is the corpus genuinely unable to answer
(if a later ingest adds Bihar spending data, that question becomes wrong and must
be retired, not kept).

```bash
venv\Scripts\python.exe -m evalset.review           # THE WORKSHEET — start here
venv\Scripts\python.exe -m evalset.diagnose --failed-only
venv\Scripts\python.exe -m evalset.run --check      # validate, call nothing
venv\Scripts\python.exe -m evalset.run --out after.json
```

`evalset.review` renders each question with its expectations, the answer the
system actually gave, what it was scored a miss on and why the question exists
— which is what makes the three judgements possible without re-running
anything. Answers are retained in the saved run for exactly this reason.

**The four safe misses are now attributed** (`python -m evalset.diagnose
--failed-only`): three are the refusal prompt, one is retrieval. In the
starkest case the supporting passage ranked **#1** and the model still
declined. The retrieval case sits at rank 30 against `top_k=6` (38 when the
index held 139 chunks — `diagnose` recomputes it live) and gets worse
as `alpha` moves toward keyword matching, so it is not a re-weighting problem.
Neither is being tuned before ratification — picking `alpha`, `top_k` or a
refusal instruction by how it scores on an unratified set is overfitting to
the measurement.

Its first run already paid for itself: it showed the system declining a question
the corpus could answer, which led to the chunker defect below. That is what the
set is for — the alternative was continuing to attribute refusals to a thin
corpus.

**Chunking is fixed and re-measured: 0 of 139 chunks begin mid-word, from 39
of 138.** Worth knowing that it took two attempts. There were two places that
cut text — a rare hard-slice branch and the overlap tail on the common
sentence path — and the first fix closed only the rare one. Rebuilding the
whole index afterwards left the count at *exactly* 39, which is what exposed
the second site. The test added with the first fix exercised only the rare
path, so it passed throughout; a test written from the same wrong hypothesis
as the fix confirms the hypothesis, not the behaviour.

`index_corpus --reindex` exists because of this: `documents_needing_chunks`
excludes anything already chunked, so a chunker fix could not otherwise reach
the stored index at all.

---

**Superseded: build the frozen evaluation set. Everything else is now waiting
on it.**

"Grow the corpus" was the standing next action for several sprints. It has been
done and it is no longer the binding constraint:

*(A historical snapshot. For current figures see §2, verified 2026-12-08.)*

| | before the growth session | after it (2026-10-12) |
|---|---|---|
| documents | 42 | 66 (60 analysed) |
| claims | 23 | **312** |
| entities | — | 144 |
| locations with coordinates | 12, all country-level | **135 of 155**, 15 state + 96 city |
| claims embedded | 0 | 312 |

What that growth revealed is that the remaining blockers are *measurement*
blockers, not data ones. Two things were built this session, measured, and
found to be limited by the absence of labels rather than by corpus size:
semantic corroboration cannot be calibrated into usefulness without labelled
pairs, and the fine-tuning harness cannot report an improvement without a
frozen set to compare against.

So: **10–20 questions with agreed answers, committed and never edited.** Until
that exists, no claim of the form "this change made it better" can be
supported — which is the one claim the project most needs to be able to make.

Second, and now specific: **the corpus needs roughly nine more on-domain
documents.** Ingestion previously had no positive topical test, so 26% of what
was stored was off-domain (cryo-EM structures, Jakarta urbanism, Scottish drug
policy). `domain.is_on_topic` now gates ingestion, and `off_domain` is a
declared rejection reason in the dataset export as well — the gate stops new
off-domain documents, the export floor stops the ones already stored from
reaching a training set.

The cost is stated rather than hidden: the export went from 60 candidates to 41
qualifying, which is below the 50-example split floor, so `split()` returns
`usable: false, pooled: true` and the dataset cannot be divided into train and
test. **The floor was not lowered to match.** Tuning a guard until its own
output passes is the failure mode this project keeps finding, and a split floor
that moves to accommodate the data is not a floor. Nine more on-domain
documents clears it.

```bash
venv\Scripts\python.exe -m ingest --limit 20        # now topically gated
venv\Scripts\python.exe -m analyse_corpus --limit 20  # claims, not just text
```

Worth doing alongside it: raise `FULLTEXT_CHARS` from 2,000 on a few documents
and measure what it costs in run time versus what it gains in finding quality.
It is one environment variable and currently caps everything downstream.

**Then Sprint 7 — the evaluation loop.** Agent-level timing now persists in
`runs.agent_trace`, which is the substrate Sprint 7 needs. The missing piece is
still a frozen evaluation set: without one, no scoring loop can tell improvement
from variance.

Still unwritten from the Sprint 3 brief: the final engineering report and the
demo script. `DEMO_RUNBOOK.md` now covers most of what the demo script needed.
