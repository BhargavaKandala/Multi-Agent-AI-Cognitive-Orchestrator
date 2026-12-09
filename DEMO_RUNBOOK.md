# Demo Runbook & Measurement Guide

Replaces the v1.0 runbook. What was actually stale in it: the store is
PostgreSQL, not SQLite ("the SQLite dataset survives" was its recovery advice),
and it described none of the persistence, decision or intelligence layers added
since. `run_demo.ps1` is still accurate and still works — it runs the same
uvicorn command as §4, though it does not start Docker or apply migrations.
`main.py` also still runs, but it is a v1 path over `pipeline` + `engine` that
touches no storage at all, so it bypasses everything this document describes.

This document answers three questions:

1. **What metadata does the system record about what it retrieves?**
2. **How do I know it keeps getting better in the long run?**
3. **How much more effective can it be made, and in what order?**

Then: how to run the demo, and the honest answers to the hard questions.

---

## 0. Plain-language guide

No jargon in this section. Everything here is explained again, more precisely,
further down.

### 0.1 What happens when you start the project

You run three commands. Here is what each is actually for.

**Command 1 — `docker compose up -d`: start the filing cabinet.**
This starts the database in the background. Think of it as a very organised
filing cabinet that remembers everything the system has ever read. It must be
running *before* anything else, because everything else writes into it.

**Command 2 — `alembic upgrade head`: check the cabinet has the right drawers.**
Over time the project added new kinds of information to store — claims,
entities, retrieval records, text chunks. This checks a drawer exists for each
and adds any that are missing. If nothing is missing it does nothing, so it is
safe to run every time.

**Command 3 — `uvicorn api:app ...`: start the engine and the website.**
One program doing two jobs: serving the dashboard you look at, and running the
research engine behind it. When it prints `Application startup complete`, open
`http://127.0.0.1:8000`.

A fourth thing must already be running: **Ollama**, which runs the AI models on
your own machine. Nothing is sent to the internet to be thought about — the
models live on this computer.

So at rest, three things are running: the **database** (inside Docker),
**Ollama** (the models), and the **web server** (engine + dashboard).

### 0.2 A tour of what the system does

When you type a question and press run, it goes through these stages. You can
watch them tick past live on the dashboard.

| Stage | In plain words |
|---|---|
| **Understand** | A small model reads your messy question and works out concrete search terms. You never gave it keywords. |
| **Retrieve** | It searches the web and collects candidate articles. |
| **Screen (the gate)** | A simple, **non-AI** scoring rule asks "is this actually about the topic?" Poor matches are dropped here, before any expensive thinking. Every rejection is recorded with its score. |
| **Classify** | A small model gives a second opinion on each survivor and decides which deserve the most effort. |
| **Analyse** | The big model reads each article properly and writes notes. A separate *critic* model then checks those notes against the original and can send them back to be rewritten. |
| **Read the picture** | A vision model looks at the article's main image — a second channel of evidence that text-only systems throw away. |
| **Extract** | A small model pulls out specific factual claims in a fixed format ("this body funded that programme with this amount"). |
| **Tidy the names** | **No AI.** "Government of India", "GoI" and "Indian government" are recognised as one thing by fixed rules, so the answer is identical every time. |
| **Store** | Each claim is saved with a hard link to the document it came from. The database will not accept a claim with no source — enforced by structure, not good intentions. |
| **Check support** | **No AI.** Counts how many *different* sources say the same thing, and flags claims that contradict each other. It never picks a winner. |
| **Answer** | The big model writes one combined answer across all sources, with clickable citations. |

The dashboard then lets you explore what accumulated: documents, claims,
organisations and people, the connections between them, what the gate rejected,
and how well-supported each claim is.

**The single most important idea:** you can click any claim and follow it back
to the document and web page it came from. Nothing here is allowed to assert
something it cannot source.

### 0.3 Why Docker, what the database is, and how to get better results

**Why is Docker running in the background?**
PostgreSQL is a serious piece of software that would normally have to be
installed and maintained directly on Windows. Docker runs it in a sealed box
instead:

* **Nothing is installed into Windows.** Delete the container and the machine is
  exactly as it was.
* **It is identical everywhere.** The same box runs on any other computer, so
  "works on my machine" stops being a risk.
* **It includes extras that are painful to install by hand** — notably PostGIS,
  the geography extension this project uses for locations.

It runs detached (`-d`) because a database is a *service*: it should sit quietly
waiting, not occupy a terminal window.

**What database is it?**
**PostgreSQL 16** with the **PostGIS 3.4** extension — 18 tables covering
documents, claims, entities, relationships, decisions, retrieval records and
text chunks.

The project started on SQLite (a single file). That was replaced in Sprint 1
because SQLite cannot safely handle concurrent writers, has no real support for
structured JSON querying or geography, and does not scale past a toy corpus.

**How do you make it better at what it does?**
Expanded in §2 and §3, but the short version: **the models do not improve by
themselves.** They are fixed files on disk and nothing here trains. What
actually improves results, in order of impact:

1. **Give it more to read.** The big one, and it needs no code. With one source
   per fact, nothing can ever be confirmed. `python -m ingest --limit 20`.
2. **Let it reason over more of each article.** The storage cap is gone —
   `FULLTEXT_CHARS` is 200,000 now, so whole articles are kept and indexed.
   What still limits quality is the **prompt** cap: `ANALYSIS_CHARS` (6,000)
   and `EXTRACT_CHARS` (4,000). Raising those is one environment variable and
   costs run time. Note that 11 documents stored under the old 2,000-character
   rule are permanently truncated and would need re-fetching.
3. **Fix silent extraction failures** — pages that yield almost no text and get
   analysed anyway (§1.1).
4. **Tune the thresholds** against the decisions now being recorded.
5. **Not** a bigger model. That was measured, and it was *worse* (§3.6).

---

## 1. What is recorded about retrieved information

Retrieval used to be a black box. A document row said what a document *was* —
url, title, publisher, dates, licence, content hash — and almost nothing about
how it had been *obtained*. Candidates that were fetched and then rejected were
scored in memory and forgotten entirely.

Two things are now recorded.

### 1.1 `retrievals` — one row per candidate, per run

Retrieval facts are **per-run, not per-document**: the same URL fetched in two
runs has two ranks, two gate scores, two outcomes. There was nowhere to put
them.

| Column | What it tells you |
|---|---|
| `run_id`, `document_id` | which run fetched it; `document_id` is **null for rejected candidates**, which are never enriched |
| `rank` | position by relevance score, 1 = best |
| `url`, `title`, `source_name` | full description even with no document row |
| `query`, `search_terms` | the question asked, and the terms the planner actually issued |
| `gate_score`, `gate_status` | the deterministic score, and `analysed` / `near` / `spare` / `fallback` / `dropped` |
| `gate_matched` | which signal terms matched — *why* it scored that way |
| `content_chars` | length of extracted text, or null if full text was never fetched |
| `outcome` | `enriched` (full text fetched) or `not_enriched` |

**The rejected candidates are the point.** Gate precision over time cannot be
measured if what the gate discarded is never written down. A typical run records
five candidates and enriches two — the three discards, with their scores, are
what let you ask later whether the gate was right.

This already earned its keep. The first real run after it was added recorded:

```
#1 [analysed] score=0.37  The Policy Edge   chars=97    enriched
#2 [near    ] score=0.19  Education Times   chars=1400  enriched
#3 [dropped ] score=0.19  ET Education      chars=—     not_enriched
```

The **top-ranked** source went into full analysis on **97 characters** of text.
Extraction had effectively failed and nothing in the system noticed, because
nothing was measuring it. That is the class of silent degradation this table
exists to expose. Note also that #2 and #3 scored *identically* (0.19) and were
treated differently — the top-up band takes the first N, which is defensible but
is now visible rather than hidden.

`GET /api/retrievals` · filter with `?gate_status=dropped` to see exactly what
was refused and at what score.

### 1.2 `runs.metrics` — the per-run measurement record

The pipeline already computed a full metric record every run — `retrieved`,
`gate_kept`, `screened`, `analysed`, `skipped`, per-stage seconds,
`findings_extracted`, `entities_created`, `reasoning_calls_avoided` — and then
**discarded it** when the HTTP response was sent. It existed only in memory.

It is now retained as JSONB on the run. Two consequences worth stating:

* Runs predating this carry `metrics: null`, **not zeroes**. "Not measured" and
  "measured and found to be none" are different claims and the schema keeps
  them apart.
* `finish_run` had existed since Sprint 1 and was **never called**. Every real
  run in the table said `running` forever, with no source count and no elapsed
  time. A history that cannot say which runs succeeded cannot support any claim
  about improvement.

`GET /api/runs` · `GET /api/metrics/trend?metric=analysed`

---

## 2. How do I know it keeps getting better?

### 2.1 First, a correction worth making out loud

**The model does not get better.** The weights are fixed local files
(`llama3.2-3b-cpu`, `llama3-cpu`, `moondream-cpu`). Nothing trains, nothing
fine-tunes, and no run changes any parameter. Anyone claiming the model improves
with use is describing something this system does not do.

What can genuinely improve is the **system**, along three independent axes:

| Axis | Improves by | Requires a model change? |
|---|---|---|
| **Knowledge** | corpus grows; the same question meets more evidence | no |
| **Judgement** | thresholds, routing and gate rules tuned against recorded outcomes | no |
| **Capability** | new stages — vector retrieval, multi-agent decomposition | no |

Making this distinction is the difference between a defensible claim and a
marketing one. The most valuable growth here needs no better model at all: with
one source per claim, nothing can be corroborated; with five, corroboration and
contradiction detection start to function. **The same code gets meaningfully
better as the corpus grows**, and that is measurable.

### 2.2 Until now, you could not know — and that was the real gap

Honest statement of where this stood before this sprint: the system produced
metrics every run and kept none of them. There was no baseline, no history, and
no record of what had been retrieved or rejected. Any claim of improvement would
have been unfalsifiable.

That is now fixed at the substrate level. **The measurement exists; the evidence
does not yet.** Both halves matter.

### 2.3 What can be measured honestly, and what it takes

Three quantities are now recorded per run. Each needs a different standard of
proof.

**(a) Routing efficiency** — `reasoning_calls_avoided` against `analysed`.
The claim is *fewer expensive reasoning calls without losing important sources*,
and it is only meaningful as a pair. Both halves are counted. **Current honest
status: unproven in production.** The last real runs recorded
`reasoning_calls_avoided = 0`, because the deterministic gate had already
narrowed the candidates before the classifier saw them. Its benefit has been
demonstrated only in synthetic tests (~2.5 s to reject vs ~150 s to analyse).

**(b) Retrieval quality** — `gate_status` distribution and `content_chars`.
Now that discards are retained, a sample can be hand-labelled and the gate's
precision and recall computed. The 97-character case above is the first thing
this surfaced.

**(c) Extraction yield** — `findings_extracted` per analysed document, and the
schema rejection rate. This is the most directly model-sensitive number, and
therefore the right one to watch if a model is ever changed.

### 2.4 What would actually license the claim "it improved"

A trend line over the run history **is not evidence**, and `/api/metrics/trend`
says so in its own response (`interpretable: false` below ten points, plus an
explicit note). Runs differ in query, source count and corpus size, so
consecutive runs are not a controlled comparison.

What is required:

1. **A frozen evaluation set** — a fixed list of questions with hand-checked
   expected outcomes, re-run unchanged after each change. Without holding the
   input constant, you are measuring the questions, not the system.
2. **One variable at a time.** The 8B extractor experiment is the model for
   this: three trials, one change, measurement first. It showed the larger model
   was *slower and worse* at planning and identical at extraction — the opposite
   of the expected result, and it was only knowable because the comparison was
   controlled.
3. **Baselines recorded before the change**, not reconstructed after.

**This evaluation set does not exist yet.** It is the single highest-value thing
to build next, and it is Sprint 9 on the roadmap.

### 2.5 What to watch, in order

| Signal | Where | Healthy direction |
|---|---|---|
| `independently_corroborated` | `/api/intelligence/corroboration` | rises above 0 as the corpus grows |
| `content_chars` on analysed rows | `/api/retrievals` | consistently in the thousands, not dozens |
| schema rejection rate | run payload, `extraction` | low and stable; a spike means a model or prompt regression |
| `reasoning_calls_avoided` vs `analysed` | `/api/runs` | avoided rises while analysed holds |
| runs reaching `done` | `/api/runs` | near 100% |

---

## 3. How much more effective can it be made?

Ordered by leverage per unit of effort, with evidence where it exists.

### 3.1 Grow the corpus — highest value, no code required

41 documents, and **every one of 15 distinct claims is single-source**.
`independently_corroborated` is 0. Corroboration and contradiction detection are
implemented and tested but have never had two sources describing one fact.

Neither vector retrieval nor corroboration can be *evaluated* at this size, so
this blocks Sprint 4's assessment as well as its own. Ingestion already exists
and is LLM-free:

```bash
venv\Scripts\python.exe -m ingest --limit 20
```

### 3.2 Fix silent extraction failures — newly visible, cheap

A 97-character "article" reaching full analysis is a defect that costs ~150 s of
reasoning and produces near-worthless findings. A minimum-length guard at the
enrichment boundary is a small change; the metadata to find the cases now
exists.

### 3.3 Retrieval and RAG — **built (Sprints 4-5)**

Documents are now chunked, embedded locally with `nomic-embed-cpu`
(768-dimensional), and searchable at `GET /api/search`. Ranking is hybrid:
`alpha` weights semantic similarity against exact keyword matching, and both
component scores are returned so a result can be explained rather than trusted.

It works — "how are universities regulated in India" returns UGC and AISHE while
sharing almost no vocabulary with either — but judge it properly only once §3.1
and §3.2 are done. **It can only index text that was kept** — which was the
binding limit while the storage cap was 2,000 characters. That cap is now
200,000, so new documents chunk properly; the 11 documents stored under the old
rule are still single-chunk and would need re-fetching.

**Sprint 5 closed the loop.** `POST /api/ask` now answers *from the corpus* —
in about **40-60 seconds**, against roughly **8 minutes** for a full run. This is
the strongest thing to show in a demo: everything the system has ever read
becomes answerable immediately, and it did not have to go back to the web.

Two demo-worthy behaviours, both verified:

```
"Which bodies regulate higher education in India?"
  -> UGC [1] and the Department of Higher Education [2]
  -> both citations resolve to real government URLs, zero invalid

"What was the rainfall in Chennai in March 1997?"
  -> refused: true, zero citations
  -> it says the passages do not cover it, rather than inventing an answer
```

The second one is the more important demo. **Citations are validated in code**:
if the model emits `[7]` when six passages were supplied, that number is
fabricated provenance and appears in `invalid_citations` instead of being
rendered as though it resolved.

Index with `python -m index_corpus --limit 50`, then ask.

### 3.4 Tune routing thresholds against recorded outcomes

`decisions` records every classification with probabilities and margins, and
`retrievals` now records every gate score. The thresholds
(`DECISION_HIGH_CONFIDENCE = 0.75`, `DECISION_LOW_CONFIDENCE = 0.45`,
`DECISION_MIN_MARGIN = 0.15`) were set by judgement and have never been fitted
to data. That data now exists.

### 3.5 Calibrate confidence

Confidence values currently **rank**; they are not probabilities. They should
not be presented as such. Calibration needs labelled outcomes — §2.4 again.

### 3.6 What will *not* help much

* **A bigger extraction model.** Measured, three trials: the 8B was slower at
  planning (5.8 s vs 3.0 s) *and worse* — it fragments a topic into generic
  terms where the 3B keeps it whole, which starved the relevance gate to one
  source of three. Extraction output was identical for 2.6× the time. This is
  written into `docs/DEVELOPMENT.md` as a standing instruction, because it is a
  natural thing to try and it has already been tried.
* **Fine-tuning, now.** It needs the dataset the corpus has not yet produced,
  and cannot run on this CPU-pinned machine. Sprint 10, deliberately last.
* **More speed alone.** ~9 minutes for a 2-source run is a hardware constraint
  (the GPU runner on this machine reports an invalid CUDA kernel image, so
  everything is CPU-pinned). It affects throughput, not quality.

---

## 4. Running it

```bash
docker compose up -d                                    # PostgreSQL + PostGIS
cd intel_engine
venv\Scripts\python.exe -m alembic upgrade head         # schema
venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. **There is no build step** — the dashboard is
vanilla JS served from `static/`. `npm run build` does not exist.

**Warm the models first.** The first run of the day pays a cold-load tax; burn
it on a throwaway query. Plan on **~9 minutes for 2 sources**, CPU-pinned.
Only one run executes at a time (`429` otherwise) — deliberate, so a single run
gets the whole CPU.

### The narrative

1. **It understands the request.** A messy natural question becomes concrete
   search terms; nothing is hardcoded to a topic.
2. **It refuses sources, and says so.** The relevance gate shows what it
   rejected *and at what score* — now retained in `retrievals`, not just shown.
3. **Grounded fact is separated from model inference**, and the vision model
   reads the lead image as a second evidence channel.
4. **Every claim traces to a document.** `GET /api/intelligence/findings/{id}`
   returns the whole trail — claim → document → source → URL — in one call.
5. **It reports how well-supported each claim is**, and currently reports
   "single source" for all of them, which is the truthful answer.

---

## 5. Honest answers

**"Does it learn from use?"**
No. Weights are fixed. The corpus grows and the deterministic layers can be
tuned against recorded outcomes; no parameter changes. See §2.1.

**"How do you know it's improving?"**
Today you have the instrumentation and not yet the evidence. Per-run metrics and
per-candidate retrieval records are retained from this sprint onward; a frozen
evaluation set is what converts them into a claim, and that is Sprint 9. §2.4.

**"Is it just a wrapper around ChatGPT?"**
No, and nothing leaves the machine. Four local models, one per role. The
`/api/health` roster lists them so the claim is checkable.

**"How do you know it isn't making things up?"**
`findings.document_id` is `NOT NULL` and a relationship is believable only
through `relationship_evidence` — there is no code path that records a claim
without saying where it came from. Enforced by the schema, not by convention.
Identity, corroboration and contradiction never call a model.

**"Has it been wrong?"**
Yes, repeatedly, and each case is documented. An aggregator's JavaScript was
accepted as article text. The prose validator was Latin-script-only and silently
rejected every Indian-language source. Routing once acted as a veto and emptied
a whole run. Corroboration counted content hashes per *finding* rather than per
*document*, which would have demoted genuine two-source corroboration. The
97-character extraction in §1.1 is the newest and is not yet fixed.

**"Why is the dataset so small?"**
Because nothing was ingested at scale yet — §3.1. It is the main thing standing
between the current system and one whose verification layer actually does
something.

---

---

## 6. What to learn next, to go deeper

Ordered so each builds on the last. These are chosen because **this project
already contains a working example of each** — you can read the code next to the
theory, which is far faster than learning either alone.

### Tier 1 — the ground you are already standing on

| Topic | Why it matters here | Where it lives in this repo |
|---|---|---|
| **Embeddings & vector similarity** | Just added. Why "how are universities regulated" finds UGC without sharing a word with it. Learn cosine similarity and what a 768-dimensional vector *is*. | `retrieval/search.py`, `retrieval/embed.py` |
| **Chunking strategies** | Everything in retrieval depends on it. Chunk badly and no model can compensate. | `retrieval/chunker.py` |
| **RAG (Retrieval-Augmented Generation)** | The pattern the next sprint implements: retrieve first, then let the model answer *from* what was retrieved. | Sprint 5, not built yet |
| **Tokenisation & context windows** | Explains the `ANALYSIS_CHARS` prompt cap (6,000 against `num_ctx 4096`), why chunk size is 1,200, and why a prompt longer than the window is silently truncated by the runtime — dropping the tail with no error. | `models/*.Modelfile` (`num_ctx`), `engine.py` |

### Tier 2 — what makes it trustworthy rather than impressive

| Topic | Why it matters here |
|---|---|
| **Precision / recall / F1** | You cannot say "it got better" without these. The vocabulary for §2.4. |
| **Evaluation sets & baselines** | The single biggest missing piece in this project. Learn how a held-out set is built and why it must be frozen. |
| **Calibration** (reliability diagrams, ECE) | Our confidence numbers *rank* but are not probabilities. This is the theory for fixing that. |
| **Inter-annotator agreement** | How you decide a label is right when humans disagree — needed before any evaluation set is credible. |

### Tier 3 — how the models actually behave

| Topic | Why it matters here |
|---|---|
| **Logits, softmax & temperature** | The decision layer is built directly on this: one token, logprobs, softmax over allowed labels. Read `decision/local_logit.py` alongside it. |
| **Structured output / constrained decoding** | How a model is forced to emit valid JSON instead of prose. `intelligence/extract.py` uses `json_schema`. |
| **Quantisation** (Q4/Q8, GGUF) | Why an 8B model runs at all on this machine, and what is lost. |
| **Prompt injection & tool safety** | We classify injection risk already. Worth understanding the attack properly. |

### Tier 4 — the direction of travel

| Topic | Why it matters here |
|---|---|
| **LangGraph: state, cycles, conditional edges** | The analysis loop is a cyclic graph. Sprint 6 turns it into specialised agents. |
| **Multi-agent decomposition** | Planner / researcher / verifier as separate roles — Sprint 6. |
| **Knowledge graphs & entity resolution** | We already do a simple version deterministically. The formal field is large and directly applicable. |
| **Fine-tuning: LoRA / QLoRA, SFT vs preference tuning** | Sprint 10. Learn *what a dataset must look like* before learning the training loop — the dataset is the hard part. |
| **ANN indexes: HNSW, IVF** | When brute-force cosine stops being adequate. Read this before adopting ChromaDB, so the decision is informed. |

**If you only learn three things:** embeddings + RAG (to finish retrieval),
evaluation sets (to make any improvement claim provable), and logits/softmax (to
understand the decision layer that is already running).

---

## 7. Suggestions

Honest, in priority order.

**1. Grow the corpus before building anything else.**
41 documents, every claim single-sourced. Corroboration, contradiction detection
and now semantic search are all built, tested, and starved. Ingestion needs no
new code. This is the highest-value hour available.

**2. Raise `ANALYSIS_CHARS` and measure what it costs.** *(Superseded in part:
`FULLTEXT_CHARS` has since been raised to 200,000, so storage no longer
truncates. The prompt cap remains.)* Try 12,000 on a handful of documents,
compare finding quality against run time, and decide with numbers. One
environment variable.

**3. Build the frozen evaluation set (10–20 questions).**
Small is fine. Write the questions, hand-check what a good answer contains, and
never change them. Without this, every future claim of improvement is opinion.
It is also the seed of the Sprint 9 dataset.

**4. Do not adopt ChromaDB yet.**
It was measured to work, but it adds 51 packages and bumps pydantic and uvicorn
underneath a running service. At 54 chunks, brute-force cosine is milliseconds.
Adopt it when corpus size makes approximate search necessary — `chunk_uid` means
that will be a rebuild, not a migration.

**5. Resist adding features before the demo.**
The system now does considerably more than it can *show* well. Rehearsing the
existing narrative is worth more than another capability nobody has seen work.

**6. Keep the honesty.**
The most defensible thing about this project is that it says what it does not
know: it shows rejected sources, reports "single source" when that is the truth,
and refuses to call a three-point line a trend. That is rarer than any feature,
and it is the thing to protect under pressure to look impressive.

---

*See also: `docs/STATE.md` (where the project stands), `docs/ARCHITECTURE.md`,
`docs/DEVELOPMENT.md` (setup and troubleshooting), `docs/API.md`.*
