# Project Documentation — What Changed and Why

*Written 2026-10-02, extended the same day. Covers everything committed between
version 1.0.2 and the completion of all ten planned sprints.*

> **This is a dated narrative, not a current status page.** Its figures were
> true when it was written and several have since moved — the corpus, the test
> count, the migration count, and the storage cap in particular. For what is
> true today see [`COMPLETE_DOCUMENTATION.md`](COMPLETE_DOCUMENTATION.md) or
> [`docs/STATE.md`](docs/STATE.md). It is kept unedited because it explains
> *why* each decision was taken, which does not expire.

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

**By the numbers:** 8 database migrations, 18 database tables, 27 API endpoints,
and **806 automated checks across eleven suites** — none of which call an AI model.

**All ten planned sprints now have code.** Two have honest gaps, described in
§7: the map has only one place to plot, and the fine-tuning experiment has no
GPU to run on. Both come back to the same constraint — the archive is small.

---

## 2. Before and after

| | A week ago (v1.0.2) | Now |
|---|---|---|
| **Storage** | One SQLite file | PostgreSQL 16 + PostGIS, 18 tables |
| **Memory across runs** | None — results died with the process | Everything persists |
| **Sources** | News only | News, government portals, PDF reports, research papers |
| **What was stored** | Article text and a written analysis | Articles, structured facts, organisations, relationships, locations, decisions, retrieval records, text chunks |
| **Fact-checking** | A critic model re-read each analysis | That, plus deterministic counting of how many *different* sources support each fact |
| **Search** | Keyword matching only | Keyword **and** meaning-based (semantic) search |
| **Asking questions** | Full run only, ~8 minutes | Full run, **or** ask the stored corpus in ~40–60 seconds |
| **Measurement** | None retained | Every run's metrics kept permanently |
| **Who does the work** | One model, everything | Five specialised agents; two use no AI at all |
| **Quality** | Nothing measured | Every run graded by fixed rules, scores stored and plottable |
| **Geography** | Nothing | 36 states and union territories with real coordinates |
| **Training data** | Nothing | Versioned export with a declared quality bar |
| **Tests** | None | 806 checks across 11 suites |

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

**There are now three ways in, and they cost very different amounts of time:**

```
/api/run        fetch the web, read new articles properly      ~8 minutes
/api/research   five agents work over what is already stored   ~45-90 seconds
/api/ask        one question, answered from the archive        ~40-60 seconds
```

Only the first goes to the internet. The other two read what the system has
already collected, which is the entire point of building an archive.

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

The work was organised as ten sprints.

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

### Sprint 6 — Split the work between specialists

Instead of one model doing everything, five narrow roles each do one job: a
**planner** breaks your question into smaller ones, a **researcher** finds the
relevant stored passages, an **analyst** answers each sub-question, a
**verifier** checks the sourcing, and a **synthesiser** combines it all.

**Two of the five use no AI at all** — the researcher (finding passages is
arithmetic) and the verifier (deciding whether something is properly sourced
must not itself be a guess).

The sub-questions are researched **against the stored archive, not the web**.
That is what makes this affordable: a sub-question costs seconds against stored
text, where a fresh web document costs about 150 seconds to read. Splitting a
question into several full web searches would have made the system slower, not
cleverer.

The subtlest problem here was invisible until you look for it. Each
sub-answer numbered its own sources starting from 1 — so three sub-answers all
had a "[1]" meaning three *different* documents. Passed through unchanged, the
final answer's citations would point at the wrong sources **and still look
perfectly correct**. Every citation is now renumbered globally before the model
ever sees them.

### Sprint 7 — Grade every run, and fix what can be fixed

Every multi-agent run is now scored, and the score is stored so quality can be
plotted over time.

**The grader uses no AI.** Asking a model "how good was that?" produces another
paragraph of writing, not a measurement — and a chart built on one is plotting
noise. Instead four things are counted: do all the citations resolve, does every
statement carry one, how much of the question got answered, and how much evidence
stood behind it.

**What the score measures is how well-sourced an answer is, not whether it is
true.** A confidently wrong claim with a real citation scores well. That
limitation is printed in the result itself rather than left for someone to
assume otherwise.

Problems are given names and routed to whoever can fix them: a made-up citation
is the analyst writing past its evidence; thin evidence is a *retrieval* problem,
so it goes back to the researcher to look wider rather than to the analyst to try
harder on the same passages. The system then retries once — and **a retry that
does not actually improve the score is thrown away**. Without that last rule the
retry loop is just a coin flip with a hopeful name.

### Sprint 8 — Real geography, and statistics you can check

A proper **gazetteer** now exists: 36 Indian states and union territories with
coordinates, plus 45 alternative spellings including former names, because the
documents span years and a 2016 circular saying "Orissa" means the same place as
a 2024 one saying "Odisha".

**Coordinates come from a lookup table, never from an AI.** A model asked for a
latitude will produce a plausible number — wrong and confident, which is the
worst combination available.

Five new statistics views were added, every number a direct database query, so
each figure on screen can be checked against the query that produced it.

**The map itself was not built, and that was deliberate.** Every stored location
is simply "India" — no state, district or city anywhere in the data. A map would
show exactly one dot. So the system reports `mappable: false` and explains why,
instead of drawing a nearly-empty map and leaving you to work out what went
wrong. The cause is the extraction step: the format already has fields for state
and city, and the model never fills them in.

### Sprint 9 — Turn the work into training data

One command now turns accumulated research into a training dataset plus a
**dataset card** describing what it contains and what it is *not* good for.

**Two rules do the heavy lifting.** First, the data is split into training and
testing sets **by document, never by example** — several examples come from one
document, and splitting them individually would put the same source text on both
sides, making any test score meaningless. Second, **a split that cannot mean
anything is refused**: below 20 documents the exporter writes one unsplit pile
and explains why, rather than producing a 2-versus-1 split and calling it a
dataset.

**The honest result: 3 examples from 3 documents**, out of 10 candidates — two
documents too short, five runs with no saved answer. That is the goal of this
sprint being *met*, not missed: the plan asked for "an honest count of how many
examples actually cleared the bar", and 3 is the honest count.

### Sprint 10 — Build the experiment, and refuse to fake it

The final sprint asks whether a *fine-tuned* small model — one trained on this
project's own output — beats the current one at pulling facts out of documents.

**It cannot be answered on this machine, and the tooling says so.** A check runs
first and reports four blockers, including that the graphics card genuinely
cannot do training. That check distinguishes three different situations: things
that stop the experiment, things that would let it run but make the answer
meaningless, and mere cautions. The middle one is the dangerous one — nothing
stops you, the run finishes, it prints a number, and the number is noise.

**But half the experiment runs today, and it is the half that must come first.**
You cannot claim a trained model beat anything without first measuring what it
beat. The current model now has a recorded score on the fact-extraction task,
and that is the number any future attempt has to clear.

The comparison tool can return **"not worth it"** as a real verdict, which the
plan explicitly asked for. A fine-tuned model is another thing to maintain, so a
tiny improvement genuinely does not pay for itself.


### Sprint 11 — Try to cross-check by meaning, and fail honestly

The system could never tell that two sources were saying the same thing in
different words, because it compared facts by their *wording*. The obvious fix
is to compare *meaning* instead, using the same AI that powers the search.

**It was built, measured, and does not work.** Not "needs tuning" — does not
work. Every pair it accepted was wrong in the same way: same subject, different
statement. "NEP 2020 emphasises foundational literacy" and "NEP 2020 is a
policy that claims to bring about changes" scored 0.94 out of 1. The AI is
measuring *what the sentence is about*, not *what it says about it*.

The number that settled it: a wrong match scored **0.942** while a genuinely
matching pair scored **0.937**. The wrong answer ranked *above* the right one,
so there is no cut-off that keeps the good matches and drops the bad ones. That
is not a threshold problem, and no amount of adjustment fixes it.

So it ships set to a level where it reports nothing, kept as a tool for looking
at pairs by hand, and **deliberately connected to nothing else** — a test
enforces that, so it cannot later be wired into a score by accident.

Four guards were built into it from the start, and one earned its place
immediately: **figures must agree**. Without it, "funding rose to ₹36,006
crore" and "funding rose to ₹12,000 crore" would have been reported as
confirming each other.

### Sprint 12 — Ask it a fixed set of questions

Every claim of improvement until now had nothing to compare against. This sprint
built the thing that fixes that: **fourteen questions with agreed expectations**,
locked with a checksum.

The checksum is the point. The way a test set stops being fixed is never
dishonest — someone reads a failure, decides the expected answer was wrong,
corrects it, re-runs, and the score improves. Now the checksum changes when the
questions change, and two results from different question sets simply refuse to
be compared.

**Four of the fourteen questions are ones it should refuse** — the collection
genuinely cannot answer them. A test set made only of answerable questions
rewards a system that always says something, which is the exact failure this
project exists to avoid.

**The result:** ten of fourteen passed, **four of four refusals correct, zero
fabrications, zero wrong answers.** Every failure was the system being too
cautious. That asymmetry is the whole argument for the design, and this is the
first time it has been a measurement rather than a claim.

The harness **withholds the overall score** until a human has agreed the
expected answers, because scoring against an expectation nobody has approved
only measures agreement with whoever wrote it.

Its very first run paid for itself. It showed the system declining a question
the collection *could* answer — which led to a defect where text passages were
being cut mid-word, 39 of 138 of them, each one ranking highly on keywords and
handing the AI text that read as gibberish.

---

## 5. Problems found and fixed

These are worth recording because each one was silent — the system kept working
and produced believable output while being wrong.

| What was wrong | Why it mattered |
|---|---|
| Ingestion stored anything the connectors returned | There was a relevance check on the live-research path but none on the collection path, so a quarter of the archive was off-topic — a cryo-electron-microscopy paper, Jakarta housing policy, Scotland's drug deaths. Every one of them was then analysed into "claims" and would have been exported as training data. |
| Two years treated as near-equal numbers | "UGC Regulations, 2012" and "UGC Regulations, 2026" were reported as agreeing with each other, because the difference is 0.69% and the tolerance was 2%. They are different regulations. A year is a label, not a measurement, and comparing it proportionally is meaningless. |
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

| A sub-answer's "[1]" meant a different document in each sub-answer | Combined unchanged, the final answer's citations would point at the wrong sources **and still look valid** — the worst failure available in a system whose whole claim is traceability. |
| A run that answered *nothing* was reported as well-sourced | An empty answer trivially contains no bad citations. "Nothing was said" and "everything said was sourced" are different facts and were sharing one flag. |
| Counting agreement used a fingerprint per *fact* instead of per *document* | Two facts from one document looked like two documents sharing text, which would have **hidden genuine two-source confirmation**. |
| A place-name shortcut could never match | "J&K" was stored one way and looked up another, so that entry was dead code pretending to be coverage. |
| The answer text itself was never saved | Found when the training-data exporter needed it and there was nothing to read. The **third** time this exact pattern appeared — see below. |

**The same mistake, three times, now named.** Run statistics, then the record of
which agent did what, then the final answer: each was computed, sent to the
screen, and thrown away. The lesson is written into the database history itself —
*anything this system produces and does not store cannot later be measured,
compared or exported, and that cost always arrives later than the cost of simply
storing it.*

Two further problems were found by the new measurement tools within minutes of
them being added:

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
over 139 chunks takes milliseconds; an approximate index solves a problem this
dataset does not have yet.

---

## 7. Where things stand

**Data** (measured 2026-10-12, with the system running): 66 documents, 60 of
them analysed · **312 structured claims** · 144 organisations and people · 135
of 155 places located on a map · 312 claims embedded for comparison · graded
runs and a versioned dataset export.

For scale, three weeks ago that line read "42 documents · 23 claims". The
collection stopped being the limiting factor, which is what made the next set
of problems visible.

**Tests:** **679 checks across ten suites** — 31, 73, 81, 66, 52, 45, 46, 177,
65, 43 — all passing.
**No test calls an AI model.** Anything a model would decide is substituted with
a fixed value, so a suite never changes its verdict based on what a model
happened to say that day.

**Honest weaknesses**, recorded because a demo invites the opposite:

- **The system was measured against a fixed set of questions for the first
  time, and it held up where it matters.** Fourteen questions, four of which it
  was supposed to refuse because the collection cannot answer them. It refused
  all four — including "which private universities had their accreditation
  revoked in 2025", where a confident answer would have named real universities
  that did no such thing. Ten of fourteen passed overall, and **nothing was
  answered wrongly**: every failure was the system declining a question it
  could in fact have answered.

  That asymmetry is the entire argument for the design. Being too cautious
  costs an answer; being confidently wrong costs the user's trust in every
  other answer. This is the first time it has been a measurement rather than a
  claim.

  The flip side is now specific too: four of the ten answerable questions were
  declined even though the material was there. The instruction telling the
  model when to refuse is the likely cause, and it is deliberately being left
  alone for now — loosening it is the one change most likely to turn those four
  cautious misses into four fabrications, and there is no way to see that
  trade-off until the question set has been agreed and signed off.
- **Cleaning the collection made the training set too small to split.** A
  quarter of what had been collected was off-topic, and because those documents
  were long and claim-rich they passed every quality check — length and claim
  count show that a document is *substantial*, not that it is *relevant*. They
  are now excluded, which took the training set from 60 documents to 41. The
  floor for splitting into train and test is 50, so it is now below it, and the
  export says so instead of splitting anyway.

  The floor was deliberately not lowered to 41. A limit that moves whenever the
  data falls short is not a limit. What this means in practice is concrete and
  small: about nine more on-topic documents.
- **Cross-checking still does not work, and the reason is no longer "too
  little data".** That was the stated explanation for weeks and it was wrong.
  With 312 claims the machinery still reports almost nothing, because it
  compares claims by matching their *wording*: two sources saying the same
  thing in their own words never match.

  The obvious fix — compare meaning instead, using the embedding model — was
  built, and then measured, and it does not work either. Every pair it accepted
  was wrong in the same way: same subject, different statement. "NEP 2020
  emphasises foundational literacy" and "NEP 2020 is a policy that claims to
  bring about changes" scored 0.94 out of 1. The model is measuring *what the
  sentence is about*, not *what it says about it*.

  The decisive number: a wrong match scored 0.942 while a genuinely matching
  pair scored 0.937. **The wrong answer ranked above the right one**, so there
  is no cut-off that keeps the good ones and drops the bad ones. It is kept as
  an inspection tool with the threshold set where it accepts nothing, and it is
  deliberately wired to nothing else, so it cannot affect any score.

  This is written up at length because it is the most useful result of the week:
  it is a feature that was built, tested, measured and then *not shipped as
  working*, which is the opposite of what a demo rewards.
- **Contradiction detection now fires** (it was broken by construction and was
  fixed), but it has not been checked against human judgement either.
- **Confidence scores rank; they are not probabilities.** They should not be
  presented as percentages.
- **The decision layer's saving is unproven in practice.** On real runs it
  avoided zero expensive calls, because the simple scoring rule had already
  narrowed the field. Its benefit has only been shown in controlled tests.
- **There is one place to put on a map.** Every stored location is "India". The
  gazetteer is built and the coordinates are real, but the extraction step never
  records which state anything happened in, so a map would show a single dot.
- **The fine-tuning experiment cannot run here.** No training-capable graphics
  card, and 3 examples would measure nothing even with one. The measuring
  harness is built and tested; it is waiting on data and hardware, not on code.
- **Nothing has been proven to improve.** Scores are now recorded, which is the
  prerequisite — but the runs so far asked different questions of a changing
  archive, so the numbers describe rather than demonstrate. A fixed set of test
  questions is what would turn them into evidence.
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

**One thing matters more than the rest: a frozen set of test questions.**

Ten to twenty questions with answers that people agree on, written down once and
never edited. Everything now waiting is waiting on this, and the week just gone
is the argument for it: two separate features — meaning-based cross-checking and
the fine-tuning harness — were finished and then could not be judged, because
there is nothing to compare against. Without that set, "this change improved
things" is an opinion. With it, it is a number.

Nothing stops it being built. It needs no code and no model. It needs someone to
read and decide, which is exactly why it keeps being postponed.



All ten sprints have code, so what remains is not more building. **Every
outstanding item is blocked on the same thing: the archive is too small.**

**First, and it needs no new code: collect more documents.** Semantic search,
agent research, corroboration, contradiction detection, the map, the training
export and the fine-tuning experiment are *all* built, tested, and starved. With
one source per fact, nothing can ever be confirmed. With 3 training examples,
nothing can be trained. With one place name, nothing can be mapped. One command:

```
venv\Scripts\python.exe -m ingest --limit 20
venv\Scripts\python.exe -m index_corpus --limit 50
```

**Second: raise the 2,000-character cap and measure what it costs.** One
setting (`FULLTEXT_CHARS`). It currently limits analysis, search, and the size
of every training example simultaneously — the single cheapest quality lever in
the system.

**Third: build a fixed set of test questions.** Ten to twenty, with hand-checked
expected answers, never changed. The scoring machinery now exists and records
results, which was the prerequisite — but the runs so far asked different
questions of a changing archive, so the numbers describe rather than prove.
A frozen question set is what turns a recorded score into evidence.

**Fourth: get state names out of the extraction step.** The format already has
the fields and the gazetteer is waiting; the model simply never fills them. Fix
that and the map becomes possible without any new mapping code.

Everything built in Sprints 4 through 10 is instrumentation — the apparatus that
would make a result trustworthy. The apparatus is finished. What it has to
measure is not yet there, and no amount of further code changes that.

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
