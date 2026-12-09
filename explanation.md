# What Every File Does

A plain-English tour of the whole project. Read it top to bottom and you will be
able to explain any part of the system: what each file is for, what it hands to
the next one, and where the AI is and is not involved.

No jargon without an explanation. If you want the precise version instead, see
`docs/ARCHITECTURE.md`.

*Current as of 2026-12-08, Sprint 12 of 12.*

---

## The one rule that explains the layout

The project keeps a hard line between **work that must be identical every time**
and **work that needs judgement**.

Fixed rules decide whether two spellings mean the same organisation, how many
different sources back a claim, whether a citation points at a real document,
and which documents are too off-topic to bother with. None of that asks an AI.
If the answer to "are these the same organisation?" changed between runs, the
archive would be worthless.

AI models do the rest: understanding a messy question, reading an article,
pulling facts out of it, and writing the answer.

Almost every file below is on one side of that line, and the file says which.

---

## Starting points

### `api.py` — the front door
Everything enters here. It serves the dashboard, starts runs, and exposes every
read-only view. It also holds the two safety functions (`screen_input` and
`screen_output`) that every request and every answer must pass through — one
place to add checks later.

It deliberately allows only one web-fetching run at a time. Two runs on a
processor-only machine do not go twice as fast; they fight for the same cores and
both crawl.

### `domain.py` — what subject we are monitoring
Education policy in India, today. One file, so changing the subject does not mean
hunting through the code.

### `admission.py` — the one gate every document must pass
**No AI.** Before anything is stored, one function decides whether to keep it:
has it a URL and a title, is it long enough, is it actually prose rather than a
page of JavaScript, and is it about the monitored subject?

It exists because the same defect shipped three times. `/api/run` had a
relevance gate and `ingest.py` had none, so a quarter of the archive turned out
to be off-domain. Then `ingest.py` grew a full battery and `/api/run` still had
none, so eleven documents of Google's minified JavaScript were stored as
article text. Then `pipeline.py`'s private copy of the prose test drifted from
the fixed one and silently rejected every Hindi, Gujarati and Bengali document
— the primary sources this project is built on. **There was no one place a
document had to pass through, so every new write path started life with no
guard.** Now there is one.

### `static/` — the dashboard
`index.html`, `styles.css`, `app.js`, `ui.js`, `views.js`. Plain JavaScript, no
build step, no downloads. It only talks HTTP to `api.py`, so it holds no logic of
its own and could be thrown away and rewritten without touching anything else.

---

## Path 1: fetch the web and read it properly (~8 minutes)

This is `POST /api/run`. The slow, thorough path.

### `query_planner.py` — understand the question
**Uses AI (the small model).** Takes your messy question and works out concrete
search terms. You never supply keywords.

### `pipeline.py` — fetch the news
**No AI.** Calls the news sources and pulls back candidate articles. Also holds
`FULLTEXT_CHARS`, the cap on how much of each article is **stored** — now
200,000 characters, i.e. effectively the whole thing.

It used to be 2,000, applied at fetch time, which meant the rest of every
article was never saved at all. The cap now lives where it actually buys
something: `ANALYSIS_CHARS` (6,000) limits what a reasoning prompt may carry,
and `EXTRACT_CHARS` (4,000) limits the extraction prompt. That prompt limit is
the biggest remaining quality constraint. **11 documents stored under the old
rule are still stuck at exactly 2,000 characters.**

### `relevance.py` — throw out the obviously wrong ones
**No AI.** Scores each candidate against the plan using fixed rules and drops the
off-topic ones. This runs before anything expensive, because properly reading one
article costs about 150 seconds and scoring it costs almost nothing.

It also **outranks the AI** on relevance. A small model once called a plainly
on-topic article "off-topic" with 98.8% confidence, so when these fixed rules
clear a document, a disagreeing model can only deprioritise it, never discard it.

### `decision/` — decide what deserves deep reading
**Uses AI, but only one word at a time.** Asks short questions about each
surviving document: is it relevant, does it need deep analysis, does it contain
instructions aimed at an AI.

The clever part: instead of asking the model how confident it is, the code reads
the model's own internal probabilities for the single word it produced. A model's
stated confidence is just more invented text; its internal probabilities are a
real measurement.

- `base.py` — the shape of a question and an answer
- `local_logit.py` — the working version, reading those probabilities
- `routing.py` — turns confidence into a priority
- `jev.py` — an honest placeholder. Jev is a hosted service this project does not
  call, and the file says so rather than pretending

### `engine.py` — read the article and check the reading
**Uses AI (the big model).** Reads each article and writes notes, then a separate
"critic" pass checks those notes against the original article and can send them
back to be rewritten.

### `vision.py` — read the picture
**Uses AI (the vision model).** Describes the image at the top of an article. A
second channel of evidence that text-only systems throw away.

### `intelligence/` — turn prose into stored facts
This is where reading becomes knowledge.

- `extract.py` — **uses AI.** Pulls out specific claims in a fixed format.
- `schemas.py` — **no AI.** The rulebook. Ten kinds of fact, nine kinds of
  organisation, ten kinds of relationship, and nothing else allowed. Anything the
  model produces that does not fit is rejected and counted. Raw AI output never
  reaches the database.
- `normalise.py` — **no AI.** Tidies names, so "Government of India", "GoI" and
  "Indian government" become one thing. Also understands Indian number words like
  crore and lakh.
- `persist.py` — **no AI.** Writes everything, with every reference resolved
  first.
- `corroborate.py` — **no AI.** Counts how many *different* sources back each
  claim, spots when the same press release has been republished by many outlets
  (that is one source, not twenty), and records contradictions without ever
  picking a winner.

### `connectors/` — the different kinds of source
One small file per source, all sharing one interface, so adding a source does not
touch anything else.

- `base.py` — shared fetching, politeness rules, and a check that what came back
  is actually prose rather than a page of JavaScript
- `gov_portal.py` — government websites (UGC, AISHE)
- `gov_report_pdf.py` — government PDF reports
- `research_papers.py` — academic papers
- `news.py` — wraps `pipeline.py`
- `datasets.py` — government open data (needs a key)

Each source records an **authority tier**: 1 for primary government, up to 5 for
anything else. A circular and a blog post are not equal evidence.

### `ingest.py` and `scheduler.py` — collect in bulk
**No AI at all.** `ingest.py` gathers documents without analysing them, which
makes it fast. `scheduler.py` can run it on a timer, and is off by default so a
collection run never competes with a live demo for the processor.

---

## Path 2: search and answer from what is already stored (under a minute)

Nothing here touches the internet. This is the point of keeping an archive.

### `index_corpus.py` — make documents searchable
Run it once after collecting. It splits documents up and turns each piece into
numbers that represent its meaning.

### `retrieval/` — meaning-based search and cited answers

- `chunker.py` — **no AI.** Splits documents into pieces at sensible boundaries.
  Deliberately predictable: splitting the same text twice must give byte-identical
  pieces, or every stored meaning-number quietly stops matching its text.
- `embed.py` — **uses AI (the embedding model).** Turns a piece of text into 768
  numbers. Two passages about the same subject get similar numbers even if they
  share no words.
- `search.py` — **no AI.** Compares those numbers, and separately counts exact
  word matches, then blends the two. Meaning-based search finds the right
  document; word matching catches names, acronyms and figures.
- `rag.py` — **mostly no AI.** Builds the numbered passages the model is allowed
  to use, then **checks the citations it produced**. If the model writes `[7]`
  when only six passages were supplied, that number is invented — it gets
  reported rather than displayed as though it pointed somewhere real.

`POST /api/ask` uses this: one question, answered only from stored passages, with
refusing treated as a correct answer when the archive does not cover it.

---

## Path 3: five specialised agents (~45–90 seconds)

This is `POST /api/research`. Instead of one model doing everything, five
narrow roles each do one job.

### `agents/`

- `base.py` — the shared contract. Every agent runs through a wrapper that
  **cannot fail outwards**: if one breaks, it records what happened and the run
  carries on. An unguarded error in a background thread once left a run spinning
  forever with no message, which is why this exists.
- `planner.py` — **uses AI (small model).** Breaks your question into a few
  smaller ones that can each be answered on their own.
- `researcher.py` — **no AI.** Finds the best stored passages for one
  sub-question.
- `analyst.py` — **uses AI (big model).** Answers one sub-question from its
  passages only.
- `verifier.py` — **no AI.** Counts what is and is not properly sourced: invented
  citations, sentences that assert something with no citation at all, questions
  that found nothing. It reports problems rather than hiding the answer, because
  hiding it would conceal the system's own limits.
- `synthesiser.py` — **uses AI (big model).** Combines the sub-answers into one.
  Before the model sees them it **renumbers every citation globally**, because
  each sub-answer numbered its own sources starting from 1 — so three
  sub-answers all had a `[1]` meaning three different documents. Left unfixed,
  the final answer's citations would point at the wrong sources *and still look
  correct*.
- `graph.py` — runs them in order, with the middle stage fanned out across
  sub-questions at the same time. It cannot loop, because there is no path
  backwards.

---

## Grading, geography, and measuring whether any of it works

Everything in this section was built after the three paths above, and all of it
is **deterministic** — none of it asks a model.

### `agents/scoring.py` and `agents/revision.py` — grade every run
**No AI.** Four sub-scores — are the citations valid, is it well sourced, did it
cover the question, how much evidence is behind it — combine into one composite,
stored with the weights that produced it. Asking a model "how good was that?"
would just be another generated paragraph, and a chart built on one plots noise.

`revision.py` lets a poor run try again, bounded three ways: a hard cap on
passes, only certain defect types are retryable, and **a revision that does not
improve the score is thrown away**. Without that last rule the loop is a random
walk with a hopeful name.

It grades *sourcing, not truth*. A confidently wrong claim with a real citation
scores well.

### `geo/` — put claims on a map
**No AI.** A lookup table of Indian states, union territories and cities,
including former names, because a 2016 circular saying "Orissa" means the same
place as a 2024 one saying "Odisha". Coordinates **must** come from a lookup: a
model asked for a latitude returns a plausible number, which is wrong and
confident.

What the model still decides is *which place name to look up*, and it sometimes
offers things that are not places — "NIRF Top Hundred", or the literal word
"None". Those fall back to the centre of the country rather than being invented.

### `analytics/` — the numbers behind the dashboard
**No AI.** Every figure is a SQL aggregate, so each one can be checked against
the query that produced it, and every proportion ships with its denominator —
"60% government sources" over five documents is true and useless.

### `evalset/` — fourteen questions that cannot be quietly edited
**No AI in the scoring.** A fixed set of questions with agreed answers, locked
with a checksum, so a question cannot be reworded after seeing it fail and the
score then called an improvement. Four of the fourteen are questions the system
*should refuse*.

`run` asks them, `score` marks them, `diagnose` says whether a failure was the
search or the prompt, and `review` prints a worksheet for a human to agree or
overrule each expectation.

### `dataset/` — a versioned training export
**No AI.** Turns accumulated research into a training file plus a card
describing it, with a content hash, so two exports with the same hash are
provably the same data. It splits **by document, never by example**: several
examples come from one document, and splitting per example puts the same source
text on both sides of the train/test line, producing a score that means nothing.
Below 20 documents or 50 examples it refuses to split at all and says why.

### `finetune/` — the experiment that cannot run here
Built, tested, **never executed** — training needs a graphics card this machine
does not have, and `preflight` says so rather than failing mysteriously. It
separates *blockers* (it cannot run) from *invalidators* (it can run and the
answer would be meaningless), because the second is the dangerous one: nothing
stops it, it finishes, it prints a number, and the number is noise.

### `backup.py` — because it all lives in one container
Writes, lists, verifies and restores a database dump. `--verify` exists because
**a backup that has never been restored is a guess.** Secrets and the models are
deliberately not included: one must not be copied, the other can be downloaded
again.

---

## Storing everything

### `storage/`
- `db.py` — the database connection, with error messages that tell you what to do
- `models.py` — all 18 tables (`psql` lists 22; three belong to PostGIS and one
  to the migration tool)
- `repositories.py` — **the only file allowed to write SQL**, so queries cannot
  get scattered across the project
- `migrate_sqlite.py` — a one-off import of the old data

### `migrations/`
Versioned database changes, `0001` through `0010`. Each one can be undone. One of
them (`0003`) was written by hand because the automatic tool would have destroyed
46 rows of real analysis — it saw one table changing shape when actually a table
was being renamed and a new one created.

The most recent, `0010`, records **which prompt produced each claim**, as a
hash of the prompt text rather than a version number — a version number has to
be remembered, and the one time it is forgotten the column starts lying.

### The important bit about the tables
The column linking a fact to its source document **cannot be empty**. There is no
way, anywhere in the code, to store a claim without saying where it came from.
That is enforced by the database, not by careful programming.

---

## Checking it works

### `tests/`
Eleven Python suites, **856 checks**, run as plain scripts — plus one frontend
suite (20 checks) that needs Node and is counted separately.

**No test calls an AI model.** Anything a model would decide is replaced with a
fixed value, so a test never changes its verdict based on what a model happened
to produce that day.

---

## Settings and models

- `.env` — your actual settings (never committed)
- `.env.example` — the template, with every setting explained
- `models/*.Modelfile` — how each AI model is configured. All four are pinned to
  the processor, because the graphics driver on this machine is broken for AI work
  and any model that tries to use the card crashes the whole run.
- `docker-compose.yml` — the database container
- `requirements.txt` — the Python packages

---

## What to read next

| If you want | Read |
|---|---|
| The complete reference in one file | `COMPLETE_DOCUMENTATION.md` |
| Where the project stands right now | `docs/STATE.md` |
| The story of how it got here | `documentation.md` |
| How to run and demo it, and what to learn | `DEMO_RUNBOOK.md` |
| The precise technical version of this file | `docs/ARCHITECTURE.md` |
| The tables and queries | `docs/DATABASE.md` |
| Every endpoint | `docs/API.md` |
