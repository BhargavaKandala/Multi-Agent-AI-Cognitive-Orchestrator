# Project Documentation — What Changed and Why

*Written 2026-10-02. Covers the work committed 2026-09-23 → 2026-09-25, which is
everything between version 1.0.2 and today.*

This document is written in plain English. Where a technical term is unavoidable
it is explained the first time it appears. For the precise reference material see
`docs/`; for a one-page status see `docs/STATE.md`.

---

## 1. The headline

The project stopped being **a tool that answers one question** and became **a
system that accumulates knowledge**.

That is the whole change, and everything below is a consequence of it.

Before, every run was an island. You asked a question, the engine fetched some
articles, wrote an analysis, showed it to you — and when the program closed, all
of it was gone. The next run started from nothing and knew nothing.

Now every run adds to a permanent store. Documents, facts, organisations,
relationships between them, and a record of every decision the system made are
all kept. The same question asked next month meets a larger body of evidence
than it does today. And you can ask the stored knowledge directly, without
fetching anything new, in about a minute instead of eight.

**By the numbers:** 68 files changed, roughly 13,900 lines added, 56 new files,
5 database migrations, 19 API endpoints, 16 database tables, 241 automated
checks.

---

## 2. Before and after

| | A week ago (v1.0.2) | Now |
|---|---|---|
| **Storage** | One SQLite file | PostgreSQL 16 + PostGIS, 16 tables |
| **Memory across runs** | None — results died with the process | Everything persists |
| **Sources** | News only | News, government portals, PDF reports, research papers |
| **What was stored** | Article text and a written analysis | Articles, structured facts, organisations, relationships, locations, decisions, retrieval records, text chunks |
| **Fact-checking** | A critic model re-read each analysis | That, plus deterministic counting of how many *different* sources support each fact |
| **Search** | Keyword matching only | Keyword **and** meaning-based (semantic) search |
| **Asking questions** | Full run only, ~8 minutes | Full run, **or** ask the stored corpus in ~40–60 seconds |
| **Measurement** | None retained | Every run's metrics kept permanently |
| **Tests** | None | 241 checks across 4 suites |

---

## 3. The architecture change, explained

### 3.1 The old shape

```
Your question → fetch news → analyse each article → show you the result
                                                      (then forget everything)
```

One path, one direction, no memory.

### 3.2 The new shape

```
Your question
     ↓
UNDERSTAND   a small AI turns your words into search terms
     ↓
RETRIEVE     fetch candidate documents from several kinds of source
     ↓
SCREEN       a non-AI scoring rule drops the off-topic ones  ← cheap
     ↓
CLASSIFY     a small AI gives a second opinion and sets priority
     ↓
ANALYSE      the big AI reads properly; a critic AI checks it  ← expensive
     ↓
EXTRACT      pull out specific factual claims in a fixed format
     ↓
NORMALISE    tidy names so "GoI" and "Government of India" are one thing  ← no AI
     ↓
STORE        save each claim with a hard link to its source document
     ↓
VERIFY       count how many different sources agree; flag contradictions  ← no AI
     ↓
ANSWER       write the final answer with clickable citations
```

Three things about this shape matter more than the stages themselves.

**Cheap work happens before expensive work.** Reading an article properly costs
around 150 seconds of processing. Deciding whether it is worth reading costs
about 2.5 seconds. So the screening steps come first and throw out the obvious
misses before any real thinking happens.

**The steps marked "no AI" are deliberate.** Deciding whether two spellings
refer to the same organisation, counting how many sources agree, and spotting
contradictions are all done by fixed rules. They have to give the same answer
every single time. A system whose idea of "these are the same organisation"
changes from run to run is not a knowledge base — it is a pile of guesses.

**Nothing can be stored without its source.** This is enforced by the database
itself, not by careful coding. The column that links a fact to its document
cannot be empty. There is no code path, anywhere, that can record a claim
without saying where it came from.

### 3.3 Why the database changed

The project used to store everything in a single SQLite file. That was replaced
because:

- **SQLite cannot safely handle several things writing at once.** The new system
  has a web server, a background ingestion job and a scheduler that could all
  write at the same time.
- **It has no real support for structured data or geography.** The new design
  needs to store flexible JSON (a run's metrics, a document's embedding) and
  real geographic points.
- **It does not scale past a toy dataset.**

PostgreSQL solves all three. **PostGIS** is an add-on that teaches PostgreSQL
about maps and coordinates.

### 3.4 Why Docker is involved

PostgreSQL normally has to be installed and maintained directly on the machine.
Docker runs it inside a sealed box instead:

- Nothing is installed into Windows — delete the box and the machine is as it was
- The same box runs identically on any other computer
- It comes with PostGIS already built in, which is awkward to install by hand

You start it with `docker compose up -d`. The `-d` means *detached* — it runs
quietly in the background, because a database is a service that should sit and
wait, not occupy a terminal window.

**Your data is not in Docker.** It lives in a separate storage volume, so
stopping or deleting the container does not lose anything.

---

## 4. What was built, step by step

The work was organised as five sprints.

### Sprint 1 — Give it a memory

Moved from SQLite to PostgreSQL + PostGIS, added proper schema migrations
(versioned, reversible changes to the database structure), and imported the
existing data.

The test of success was that **nothing above the storage layer had to change.**
The rest of the application needed a single import line changed and nothing
else. That is what proves the swap was done correctly rather than rebuilt around.

### Sprint 2 — Give it more kinds of source

Added a connector system: one small module per upstream source, all sharing one
interface. News, government portals (UGC, AISHE), government PDF reports, and
academic papers (OpenAlex).

Each source is recorded with an **authority tier** — 1 for primary government, 2
for official reports and statistics, 3 for peer-reviewed research, 4 for news, 5
for everything else. A government circular and a blog post are not equal
evidence, and the system now knows that.

### Sprint 3 — Give it understanding

The biggest sprint. Three separate pieces:

**A decision layer.** Before spending 150 seconds analysing a document, a small
model is asked one-token questions about it ("is this relevant? does it need
deep analysis? does it carry instructions aimed at an AI?"). The clever part is
that the answer's confidence is read from the model's own internal probabilities
rather than asking the model how sure it is — a model's stated confidence is
just more generated text, while its token probabilities are a real measurement.

**A knowledge layer.** Specific factual claims are extracted into a fixed
vocabulary (ten kinds of finding, nine kinds of entity, ten kinds of
relationship). Anything the model produces that does not fit the format is
rejected and counted, never stored. Raw AI output never reaches the database.

**A verification layer.** Counts how many *distinct sources* support each claim,
detects when the same press release has been republished by many outlets (which
is one source, not twenty), and records contradictions as a relationship between
two claims without ever picking a winner.

### Sprint 3 addendum — Give it a way to know if it is improving

This one started with an uncomfortable discovery. Every run was computing a full
set of metrics — how many documents retrieved, screened, analysed, how many
facts extracted, how long each stage took — and **throwing all of it away** when
the web response was sent.

Worse: a function called `finish_run`, written in Sprint 1 to close out a run
record, had **never once been called.** Every real run in the database still said
"running", with no duration and no result.

So the question "is this getting better?" was not merely unanswered — it was
unanswerable, because nothing was kept to compare.

Fixed by storing every run's metrics permanently, and by adding a `retrievals`
table that records every candidate document considered — **including the ones
that were rejected**, with their scores. Those rejections are the more useful
half: you cannot measure how good your filter is if you throw away everything it
filtered out.

### Sprint 4 — Give it meaning-based search

Documents are split into chunks, and each chunk is converted into a list of 768
numbers that represents its meaning (an **embedding**). Two pieces of text about
the same subject get similar numbers, even if they share no words.

That is the point. The query *"how are universities regulated in India"* now
finds the UGC and AISHE pages, which do not contain that phrase anywhere.

Search combines both approaches: meaning-based for concepts, keyword for exact
names, acronyms and figures. A setting called `alpha` controls the balance.

### Sprint 5 — Let it answer from what it already knows

`POST /api/ask` takes a question, finds the most relevant stored chunks, and has
the big model answer **using only those passages**, with numbered citations.

This takes 40–60 seconds instead of the ~8 minutes a full run needs, because
nothing is fetched from the internet. Everything the system has ever read becomes
immediately answerable.

Three rules are enforced in code, not merely requested in the prompt:

1. **Answer only from the supplied passages.** No persona is assigned — telling
   a model it is an expert analyst invites it to supply expertise the passages
   do not contain.
2. **Citations are checked.** If the model writes `[7]` when only six passages
   were supplied, that citation is invented. It is detected and reported, never
   displayed as though it pointed somewhere real. A fake citation inside a system
   whose entire selling point is traceability is worse than no citation.
3. **Refusing is allowed.** If the stored documents do not support an answer, the
   honest output says so. This was tested: *"What was the rainfall in Chennai in
   March 1997?"* returned a refusal with zero citations rather than inventing
   something.

---

## 5. Problems found and fixed

These are worth recording because each one was silent — the system kept working
and produced believable output while being wrong.

| What was wrong | Why it mattered |
|---|---|
| Aggregator JavaScript accepted as article text | A news link resolved to a page of script, and ~580KB of minified code was longer than the real snippet, so it won. The system reasoned over the wrong input and never errored. |
| The text validator only understood Latin script | Hindi and Gujarati vowel marks are not counted as letters by the simple test, so every Indian-language government source was silently rejected. |
| Routing acted as a veto | Three genuinely relevant articles were deprioritised and the run analysed **nothing**. Routing now sets priority, not permission. |
| A small model called an on-topic article "off-topic" with 98.8% confidence | The deterministic scoring rule now outranks the model on relevance. The rule is less clever and more reliable. |
| `name_key("Government of India")` returned an empty string | Every jurisdiction-only name would have merged into one entity. |
| Corroboration counted content fingerprints per *fact* instead of per *document* | Two facts from one document looked like two documents sharing text, i.e. syndication — which would have **demoted genuine two-source confirmation**. It under-reported real evidence, the worse direction to be wrong in. |
| "16 findings" shown beside "15 single-source" | Two different units presented as comparable, which reads as "one is corroborated" when none was. |
| A `--ink-4` grey failed accessibility contrast at 2.64:1 | And it was used for the *smallest* text in the interface. The whole muted colour range was shifted; all steps now pass. |
| The type scale was decorative | 29 hardcoded font sizes between 7px and 11px, while the defined "small text" token was used zero times. One size was 7px — present in the page and effectively invisible. |
| Model-written prose had no line-length limit | It ran about 145 characters per line, roughly double what the eye tracks comfortably. |

Two were found by the new instrumentation within minutes of it being added:

- **A document analysed on 97 characters of text.** The top-ranked source for a
  run had almost no text extracted, yet went through a full reasoning pass. It
  cost ~150 seconds and produced near-worthless facts. Nothing noticed, because
  nothing was measuring it. *Not yet fixed* — deliberately, since changing the
  filter without measuring first is how the routing-veto bug happened.
- **Every stored document is capped at 2,000 characters.** A speed setting
  (`FULLTEXT_CHARS`) limits how much of each article is kept. The longest
  document in the entire collection is 2,780 characters. It was set to keep the
  demo fast and now quietly limits analysis *and* search quality.

---

## 6. Two decisions made against expectation

**A bigger model was tested and rejected.** The obvious assumption is that an 8B
model would extract facts better than a 3B. Measured over three trials: planning
was *slower* (5.8s vs 3.0s) **and worse** — the larger model broke a topic into
generic terms where the smaller one kept it whole, which starved the relevance
filter down to one source out of three. Fact extraction was identical for 2.6×
the time. The 3B stayed. This is written into `docs/DEVELOPMENT.md` as a standing
instruction, because it is a natural thing to try again.

**ChromaDB was deferred, not rejected.** A dedicated vector database was the
plan. It was tested properly, in a throwaway environment so the working one was
never at risk: it installs and runs fine. But adopting it adds 51 packages — ten
of them compiled — and upgrades 19 already installed, including the exact
libraries the web server runs on. On a machine where Windows Smart App Control
has already blocked a compiled library *mid-session*, that is a poor trade for a
41-document collection.

So the vectors live in PostgreSQL. This is not a departure from the plan: the
chunk identifier was designed from Sprint 1 to be shared with ChromaDB, so
adopting it later is a rebuild rather than a migration. Brute-force comparison
over 54 chunks takes milliseconds; an approximate index solves a problem this
dataset does not have yet.

---

## 7. Where things stand

**Data** (measured 2026-09-25, the last time the stack was running): 42
documents · 16 structured claims · 28 runs · 54 searchable chunks, all 54
embedded with the same model.

**Tests:** 241 checks across four suites — 31, 67, 77, 66 — all passing.
**No test calls an AI model.** Anything a model would decide is substituted with
a fixed value, so a suite never changes its verdict based on what a model
happened to say that day.

**Honest weaknesses**, recorded because a demo invites the opposite:

- **The collection is too small to confirm anything.** All 15 distinct claims
  have exactly one source. The corroboration machinery works and is tested; it
  has simply never had two sources describing the same fact.
- **Contradiction detection has never triggered on real data**, for the same
  reason.
- **Confidence scores rank; they are not probabilities.** They should not be
  presented as percentages.
- **The decision layer's saving is unproven in practice.** On real runs it
  avoided zero expensive calls, because the simple scoring rule had already
  narrowed the field. Its benefit has only been shown in controlled tests.
- **Geography is AI-guessed.** Place names are stored and a real coordinate
  column exists, but no coordinates are filled in and there is no map. Every
  location is labelled as model-derived, and the interface says so.
- **It is slow.** A 2-source run takes about 8 minutes. The graphics card on this
  machine has a broken driver for AI work, so everything runs on the processor.
  This limits throughput, not quality.

---

## 8. Running it

```bash
docker compose up -d                                    # 1. the database
cd intel_engine
venv\Scripts\python.exe -m alembic upgrade head         # 2. check the structure
venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Then open `http://127.0.0.1:8000`. **There is no build step** — the dashboard is
plain JavaScript. `npm run build` does not exist.

Ollama must already be running; it is what executes the AI models locally.
Nothing is sent over the internet to be thought about.

Useful extras:

```bash
venv\Scripts\python.exe -m ingest --limit 20          # collect more documents
venv\Scripts\python.exe -m index_corpus --limit 50    # make them searchable
```

---

## 9. What comes next

**First, and it needs no new code: collect more documents.** Semantic search,
corroboration and contradiction detection are all built, tested, and starved.
With one source per fact, nothing can ever be confirmed, and none of the three
can be properly *evaluated* at this size.

**Second: build a fixed set of test questions.** Ten to twenty questions with
hand-checked expected answers, never changed. Without this, any future claim that
the system improved is an opinion. This is also the seed of the eventual
training dataset.

**Third: raise the 2,000-character cap and measure what it costs.** One setting.
It currently limits everything downstream.

The remaining roadmap is Sprints 6–10: splitting the analysis into specialised
agents, a scoring and evaluation loop, maps and statistics in the dashboard,
generating a training dataset from the accumulated output, and finally testing
whether a small fine-tuned model can match a large general one on this subject.

Everything before that last step is building the instrument that makes such a
dataset trustworthy. A benchmark assembled from unsourced AI output would measure
nothing at all.

---

## 10. The one idea to keep

Every claim can be followed back to the document and web page it came from, and
every judgement about how well-supported it is was made by a fixed rule rather
than by an AI.

That is the project's actual claim. A system that cannot show its evidence has no
advantage over asking a chatbot directly — and the most defensible thing here is
that it says what it does not know: it shows the sources it rejected, reports
"single source" when that is the truth, and refuses to call a three-point line a
trend.

---

*Reference documents: `docs/STATE.md` (current status), `DEMO_RUNBOOK.md`
(how to run and demo it, plus a learning path), `docs/ARCHITECTURE.md`,
`docs/DATABASE.md`, `docs/API.md`, `docs/DEVELOPMENT.md`, `CONTEXT.md`
(full change log).*
