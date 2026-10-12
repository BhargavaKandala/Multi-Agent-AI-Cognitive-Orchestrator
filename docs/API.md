# API Reference

Interactive docs at `/docs` when the server is running.

Base: `http://127.0.0.1:8000`

---

## System

### `GET /api/health`
Provider roster, dataset counts, database status, corpus composition, ingestion
schedule state. Answers even when the database is down — that is exactly when
someone is looking at it.

---

## Engine

### `POST /api/run` → `202`
```json
{ "query": "India education policy funding", "count": 2 }
```
Returns `{"run_id": "..."}` immediately; the work runs on a background thread.

**`429`** if a run is already in progress. One at a time is deliberate: two runs
on a CPU-only box contend for the same cores and both crawl.

### `GET /api/run/{run_id}`
Poll. The payload grows as the run proceeds.

Sprint 3 additions:

| Field | Meaning |
|---|---|
| `articles[].routing` | route, reason, thresholds, and every decision with its probabilities |
| `articles[].extraction` | proposed / accepted / rejected counts, rejection reasons, what was persisted |
| `corroboration` | grouped claims by support status, plus contradictions |
| `metrics` | see below |
| `screening_override` | present only when the decision layer rejected everything and the best source was analysed anyway |

**`metrics`** — `retrieved`, `gate_kept`, `screened`, `analysed`, `skipped`,
`classification_s`, `reasoning_s`, `extraction_s`, `findings_extracted`,
`entities_created`, `relationships_written`, `route_*`,
`gate_overrode_classifier`, `contradictions`, `total_s`,
`reasoning_calls_avoided`.

---

## Corpus *(Sprint 2)*

| Endpoint | Returns |
|---|---|
| `GET /api/corpus/summary` | composition, 30-day activity, ingestion state |
| `GET /api/corpus/documents` | paginated; `doc_type`, `source`, `q`, `limit`, `offset` |
| `GET /api/corpus/sources` | registry with authority tier, licence, crawl policy, live counts |
| `GET /api/corpus/findings` | recent **source analyses** (v1 naming, kept for compatibility) |

---

## Intelligence *(Sprint 3)*

### `GET /api/intelligence/summary`
Counts, composition by type, decision-provider status, and the closed
vocabularies (finding types, entity types, predicates).

### `GET /api/intelligence/findings`
`finding_type`, `entity_id`, `q`, `limit`, `offset`.

Each item carries its document, URL, source, authority tier and entities — a
finding is never returned without its provenance.

### `GET /api/intelligence/findings/{finding_id}`
**The "why does the system believe this?" endpoint.** One call returns:

```
statement, finding_type, confidence, event_date
document_id, title, url, publisher, published_date, licence, retrieved_at
source_name, authority_tier, base_url
extraction_method, extraction_model
entities[]         canonical name, type, role
locations[]        admin levels + extraction_method
corroborating[]    other findings with the same statement_key, named by source
contradictions[]   kind + detail, both findings preserved
decisions[]        what the decision layer concluded about this document
```

`404` on an unknown id.

### `GET /api/intelligence/entities`
`entity_type`, `q`, `limit`. Includes every known alias and a finding count.

### `GET /api/intelligence/relationships`
Typed edges with `evidence_documents` and `evidence_findings`. **An edge with no
evidence is never returned** — it cannot exist.

### `GET /api/intelligence/corroboration`
Computed **deterministically on read**, not cached: the support behind a claim
is a function of what is currently stored, and a stale corroboration count is
worse than none.

```json
{ "total_findings": 16, "distinct_claims": 15,
  "independently_corroborated": 0, "multi_source": 0, "single_source": 15,
  "groups": [ { "status": "...", "supporting_source_count": 2,
                "supporting_source_names": ["UGC", "The Hindu"],
                "syndicated": false, "document_ids": [1, 2] } ] }
```

**The status buckets partition `distinct_claims`, not `total_findings`.** Two
findings that normalise to the same `statement_key` are one claim with two
pieces of support, so the two totals differ and both are reported. Reporting
only `total_findings` beside the buckets implied corroboration that did not
exist.

Statuses: `single_source`, `multi_source` (several documents, **not**
independent — same source or identical text), `independently_corroborated`
(distinct sources, distinct text), `contradicted`.

> **Three sources are not truth.** One press release can appear on twenty sites.
> `supporting_source_count` counts **distinct sources**, `syndicated` flags a
> content hash shared **across distinct documents**, and source names are always
> returned so a reader can judge independence themselves.

### `GET /api/intelligence/semantic-corroboration`
`floor`, `limit`.

Claims that **agree across sources despite different wording** — the comparison
`statement_key` cannot make, and the reason the deterministic path reported zero
matches over 120 claims.

Runs **alongside** `/api/intelligence/corroboration`, never instead of it. Four
guards stop it inventing confirmation:

| Guard | Why |
|---|---|
| high similarity floor | errs toward silence; a false match is worse than a missed one |
| different sources required | one outlet agreeing with itself is not corroboration |
| **figures must agree** | two similar claims with clashing numbers are a CONTRADICTION, returned under `conflicts` — otherwise "rose to 36,006 crore" and "rose to 12,000 crore" would support each other |
| evidence always returned | both statements, both sources, the score — so it can be overruled |

`calibrated: false` is returned deliberately: the floor has not been checked
against human judgement, so treat matches as candidates. `409` when no claim is
embedded yet, with the command to fix it.

### `GET /api/intelligence/decisions`
Provider, mechanism, thresholds, observed route counts, mean latency.

Includes an explicit `jev` block reporting `implemented: false` — Jev is a
hosted API and this project does not call it.

---

## Quality *(Sprint 7)*

### `GET /api/evaluations`
Stored scores, oldest first — the quality-over-time series.

Produced by arithmetic over what the verifier counted. **No model grades
anything**, so two identical runs grade identically.

| Field | Meaning |
|---|---|
| `composite` | weighted mean of the four sub-scores |
| `citation_validity` | of every citation attempted, how many resolve (weight 0.40) |
| `sourcing` | of the assertions made, how many carry a citation (0.30) |
| `coverage` | of the sub-questions asked, how many got answered (0.20) |
| `evidence_depth` | citations per answered sub-question, against a target of 2 (0.10) |
| `passed` | no defect anything could be done about — **not** a score threshold |
| `revisions` | how many revision passes were attempted |
| `weights` | the weights that produced this composite |

`summary.weight_sets_seen` greater than 1 means the series spans a weighting
change and the composites either side are not comparable.

**The score measures sourcing, not truth.** A confidently wrong claim with a real
citation scores well here.

### `GET /api/evaluations/defects`
Which defects occur most and which agent each routes to — the actionable view of
where the system falls short.

Six defect kinds: `fabricated_citation` and `uncited_assertion` (→ analyst),
`unknown_source_in_synthesis` and `empty_answer` (→ synthesiser), `no_evidence`
and `insufficient_evidence` (→ researcher).

`no_evidence` is deliberately **not retryable**: retrying cannot invent
documents the corpus does not contain.

---

## Agents *(Sprint 6)*

### `POST /api/research` — multi-agent research over the corpus
```json
{ "question": "Which bodies regulate higher education in India?",
  "max_subquestions": 3, "parallel": true }
```

`plan → (research + analyse) per sub-question → verify → synthesise`.

**Two of the five agents call no model**: the researcher (retrieval is
arithmetic) and the verifier (what counts as adequately sourced must not itself
be a guess).

| Field | Meaning |
|---|---|
| `answer` | the synthesised answer, citations renumbered **globally** |
| `citations[]` | each with document, url, source, authority tier |
| `sub_questions[]`, `sub_answers[]` | the decomposition and each result |
| `verification` | see below — deterministic |
| `trace` | every agent: role, model, duration, ok/failed |
| `evaluation` | the deterministic score, sub-scores, typed defects, revision count |
| `parallel`, `elapsed_s` | whether the fan-out overlapped, and wall clock |

**`verification.outcome`** is one of `grounded`, `answer_not_fully_sourced`,
`evidence_insufficient`, `no_evidence_in_corpus`, `no_answer`. `answered` and
`grounded` are reported separately, because an empty answer trivially contains
no bad citations — the first real run reported `grounded: true` for a run that
answered nothing, and that is now impossible.

`grounded` means every assertion resolves to a supplied passage **and** an
answer exists. It is a claim about **sourcing, not truth**.

The graph is a DAG with a capped fan-out, so it cannot loop. Every agent is
wrapped: one failing degrades the run rather than hanging it. Traces persist to
`runs.agent_trace`.

---

## Retrieval *(Sprints 4-5)*

### `POST /api/ask` — RAG over the accumulated corpus
```json
{ "question": "Which bodies regulate higher education in India?",
  "top_k": 6, "alpha": 0.7 }
```

**The difference from `/api/run` is the point of Sprint 5.** `/api/run` fetches
the web and analyses fresh articles, taking minutes. This reads only what is
already stored and indexed, and answers in ~40-60s. Everything the engine has
ever read stops being inert.

The answer is constrained to the retrieved passages, and **citations are
validated against them**:

| Field | Meaning |
|---|---|
| `answer` | the text, with `[n]` citations |
| `citations[]` | only the numbers that actually resolve — each with document_id, title, url, source, authority tier |
| `invalid_citations[]` | **numbers the model invented.** A model can emit `[7]` when six passages were supplied; that is fabricated provenance and it is reported, never rendered as though it resolved |
| `refused` | `true` when the corpus did not support an answer — **a successful outcome, not an error** |
| `context_chunks`, `dropped_for_budget` | how much context was used, and what the budget excluded |

`409` when nothing is indexed yet (with the command to fix it), `503` when the
embedding model or reasoner is unreachable.

Verified: "Which bodies regulate higher education in India?" answered in 56s
citing UGC and AISHE, both resolving to real government URLs, zero invalid
citations. "What was the rainfall in Chennai in March 1997?" returned
`refused: true` with zero citations rather than inventing an answer.

---


### `GET /api/search`
`q` (required), `limit`, `alpha`.

Hybrid search over embedded chunks. `alpha` weights semantic against lexical —
`1.0` is pure vector search, `0.0` is pure keyword, default `0.7`. Both
component scores contribute, and every hit carries its document, url, source and
authority tier, so a result can be explained rather than trusted.

Vectors are compared **within one embedding model only**. Vectors from different
models are not comparable, and mixing them yields similarity scores that look
plausible and mean nothing — so `embedding_model` is filtered on, never assumed.

Returns `index` (chunk counts, which models are present, and a `mixed_models`
flag) alongside `hits`. If nothing is indexed it says so and tells you the
command to run rather than returning a confusing empty list.

`503` when the embedding model is unreachable or crashes — with the actionable
message, including the CPU-pinning fix if the runner died.

**Fill the index:** `python -m index_corpus --limit 50` (`--dry-run` to chunk
and report without embedding or writing).

---

## Measurement *(Sprint 3 addendum)*

The substrate for "is this improving?". Before these, the pipeline computed a
full metric record every run and discarded it when the response was sent — so
the question was unanswerable in principle, not merely unanswered.

### `GET /api/retrievals`
`run_id`, `gate_status`, `limit`, `offset`.

What was fetched, how it scored, and what became of it — for every candidate,
**including the ones the gate rejected**. Filter `?gate_status=dropped` to see
exactly what was refused and at what score. Rejected candidates carry
`document_id: null` (never enriched) but keep their url, title and source.

Returns `summary` (totals by gate status and by source, plus how many runs carry
metrics at all) alongside `items`.

### `GET /api/runs`
Run history with retained per-run metrics.

Runs with `metrics: null` **predate measurement** — that is reported as null
rather than zeroes, because "not measured" and "measured and found to be none"
are different claims.

### `GET /api/metrics/trend`
`metric` (default `analysed`), `limit`. One metric across completed runs, oldest
first.

Deliberately thin, and it **refuses to declare improvement**:

```json
{ "metric": "analysed", "points": 3, "first": 1, "last": 2, "mean": 1.667,
  "interpretable": false,
  "note": "Descriptive only. Runs differ in query, source count and corpus size,
           so this series is not a controlled comparison." }
```

`interpretable` is false below ten points. A trend line over runs that asked
different questions is not evidence; converting this into a claim needs a frozen
evaluation set, which does not exist yet. See `DEMO_RUNBOOK.md §2.4`.

---

## Errors

`503` with an actionable message when the database is unreachable
(*"Start it with `docker compose up -d`"*), `429` on concurrent runs, `404` on
unknown ids, `400`/`422` on invalid input.
