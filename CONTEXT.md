# Project Context & Architecture Guidelines

## 1. Project Background & Vision
- Core Identity: An autonomous information retrieval and analysis system.
- Structural Rule: This is NOT a news summarizer. The emphasis is on autonomous information retrieval and intelligent, progressive analysis.
- Extensibility: The design must be highly modular. Additional reasoning layers and multi-agent communication will be integrated later based on performance.

## 2. The Core Workflow
- Step 1: Data Retrieval -> Automatically fetch educational news via NewsAPI. Continuously retrieve instead of relying on manual inputs.
- Step 2: Preprocessing -> Transform raw, noisy data into a structured format (deduplication, metadata extraction, text cleaning).
- Step 3: Intelligent Research -> Autonomously discover information *beyond* what is directly written (identify trends, connect events, flag recurring institutions, policy changes, emerging edtech, and hidden relationships).
- Step 4: Analysis -> Synthesize findings to explain: What happened, Why it matters, Possible future implications, Recurring patterns, and Significant observations.

## 3. The Core Concept to Defend
- MapReduce vs. Multi-Agent Systems: MapReduce handles deterministic, data-parallel processing with static functions on chunks of data. This architecture is built for non-deterministic, cognitive orchestration where the execution paths dynamically change, route, or loop back based on the content being analyzed.

## 4. Architectural Rules for the Developer/LLM
- Maintain strict boundary between the Deterministic Data Pipeline (Steps 1 & 2) and the Non-Deterministic Cognitive Engine (Steps 3 & 4).
- Use standard Python and Pydantic for deterministic data ingestion and structuring.
- Use LangGraph to manage the shared context (State) and execution graph for Steps 3 & 4 to support future cyclic looping and multi-agent scaling.
- Keep the design modular, scalable, and model-agnostic.

## 5. Service & Presentation Layer

The dashboard is deliberately NOT wired straight into the engine. A service
boundary sits between them, so the front end stays disposable and the back end
stays in charge.

- `api.py` (FastAPI) is the only way into the engine. Everything goes through it:
  `POST /api/run` (fetch the web and analyse), `POST /api/research` (five agents
  over the stored archive), `POST /api/ask` (one question from the archive),
  plus read-only views of the corpus, the stored facts, retrieval records and
  run history.
- `static/` is a plain HTML and JavaScript dashboard served by the same process.
  It only talks HTTP — it holds no engine logic, so it could be replaced with
  React without touching the back end. **There is no build step.**
- A `/api/run` executes on a background thread and publishes results article by
  article, so the page fills in as it goes instead of freezing for eight minutes.

### Deliberate constraints

- **No Streamlit, no npm, no CDN.** Streamlit pulls in large compiled packages,
  and Windows Smart App Control on this machine has already blocked one of those
  mid-session. The dashboard has zero dependencies beyond the browser.
- **One run at a time.** Two runs on a processor-only machine do not go twice as
  fast — they fight for the same cores and both crawl. `/api/run` returns `429`
  if one is already going.
- `main.py` still works as a command-line path, but it predates the database and
  touches none of it. It is not the demo route.

## 6. Where to extend it

Future work attaches at these seams and nowhere else.

- **Which model does what** — `get_llm()` in `engine.py`, driven entirely by
  `.env`. Everything runs locally through Ollama by default: `llama3.2-3b-cpu`
  for the frequent cheap jobs, `llama3-cpu` for judgement and prose,
  `moondream-cpu` for reading pictures, `nomic-embed-cpu` for search. The engine
  never learns which model it is calling, so local, hosted, or a fine-tuned
  checkpoint is a configuration change with no code change. A hosted fallback
  seam is still live (`REASONER_FALLBACK_PROVIDER=sarvam`) if the local reasoner
  fails. Fine-tuning itself is Sprint 10 in `docs/ARCHITECTURE_EVOLUTION.md`.
- **Safety checks** — `screen_input()` and `screen_output()` in `api.py`. Every
  request comes in and every answer goes out through those two functions, so
  content screening and refusal policy attach there without touching the engine
  or the dashboard.
- **Understanding the question** — `plan_search()` in `query_planner.py` turns a
  natural-language request into concrete search terms before anything is
  fetched. New sources automatically receive those terms.
- **New sources** — add one file to `connectors/` matching the existing
  interface. Each source records an authority tier, so a government circular and
  a blog post are not treated as equal evidence.
- **Retrieval depth** — the real limit now is that only the first 2,000
  characters of each document are stored (`FULLTEXT_CHARS`). That caps analysis
  and search quality alike, and it is the cheapest quality lever available.

## 7. Change Log
Every structural edit is recorded here. Newest first.

### 2026-10-16 (later) · The evaluation set is ratified. The score is 0.7143.

The harness now emits a headline score instead of withholding it:
**10 of 14, 0.7143 — 6 of 10 answerable, 4 of 4 refusals correct, 0
fabrications, 1 ungrounded pass.**

**Who ratified it, stated plainly because the flag's normal meaning is "a human
agreed".** The questions were drafted by the assistant and ratified by the
assistant on the user's instruction, so on the one judgement that is a matter
of taste — is each question worth answering — the sign-off is self-agreement.
`data/evalset_v1.json` carries a `ratification` block recording exactly that,
because a score with unclear provenance is worse than a withheld one.

**What was actually verified, against the live corpus rather than asserted.**
Two of the three ratification judgements are checkable facts:

*Are the four refusal questions genuinely unanswerable?* Yes, all four, and two
needed real checking rather than a glance:
  * `refuse-bihar-per-pupil` and `refuse-teacher-vacancy-count` — zero material
    for any of their subject terms.
  * `refuse-nagaland-dropout` — zero material for "nagaland". One "dropout
    rate" claim exists, but it is a generic statistical observation with no
    state figures, so the question is unanswerable *as asked*.
  * `refuse-accreditation-revoked` — "accreditation" appears in five chunks,
    but every one is NAAC *reforming* its framework (binary outcome, MBGL
    scale) or AISHE statistics. Zero material for "revoked" or "derecognis",
    and no university is named as having lost accreditation.

*Are the expectations achievable, or is a question permanently unpassable?* All
four FAILING questions have every expected term present in the chunk index —
"caste" in 4 chunks, "exempt" in 1, "Supreme Court" in 5, "Maharashtra" in 2,
"foundational" in 4. **So none of them is a bad question.** The four failures
are the system's over-refusal and one retrieval miss at rank 38, both already
diagnosed. Nothing was retired or reworded to make the score look better.

**Ratifying did not change the fingerprint** (`sha256:285e4620…`), which is the
property the design was built for and a test asserts: the act of signing off
must not discard every measurement taken beforehand. Verified before and after.

The Sprint 12 test that required the set to be UNRATIFIED has moved rather than
been deleted. Ratification is now permitted, but only with its provenance
recorded — an unexplained `ratified: true` was the dangerous thing, not the
flag. Five new checks assert the record names who ratified, says plainly that
it was not independent human review, carries the corpus evidence, and explains
how a human supersedes it.

### 2026-10-16 · Tried to make retrieval and understanding better. Measured. Reverted half.

Asked to improve answer quality, the obvious lever was the refusal prompt —
three of four evaluation failures were cases where the supporting passage
ranked #1 or #2 and the model declined anyway, and casual phrasing was refused
where formal phrasing answered. So the prompt was changed to interpret loosely
worded questions and to permit PARTIAL answers instead of all-or-nothing.

**It made the system worse, and the frozen set caught it.**

| | baseline | with the new prompt | reverted |
|---|---|---|---|
| passed | 10 | **8** | 10 |
| answerable passed | 6 | 4 | 6 |
| refusals correct | 4 | 4 | 4 |
| fabrications | 0 | **0** | 0 |
| safe misses | 4 | 6 | 4 |
| ungrounded passes | 1 | **4** | 2 |

`ministry-responsible` and `nep-2020-scope` both broke. The anti-fabrication
guards held — zero fabrications throughout, which is the one thing that could
not be traded — but **the `ungrounded_passes` jump from 1 to 4 is the real
tell**: "answer as much as the passages support" produced *uncited* answers.
Four questions passed while citing nothing, a quality regression hiding inside
the pass count. Reverted from `fd913f3`, and the revert was then verified
rather than assumed: the re-run is **per-question identical to the baseline**.

The lesson is the one the harness was built for. The prompt change was
plausible, well-argued, addressed a real measured weakness — and was wrong.
Without a frozen set it would have shipped, and the story would have been
"improved the refusal logic" rather than "lost two correct answers and three
citations".

**The retrieval work survives, on its own evidence rather than on an answer-
quality claim it cannot make.** Reading what retrieval actually returned for a
refused question showed four of six passages were a paywall prompt, a nav menu
and a byline. Surveying the index: **27 of 139 chunks (19%) were page
furniture, 11 of them Google's minified JavaScript** (`window.WIZ_global_data`)
stored as article text from `news.google.com/rss/articles/...` redirect URLs
that never contain the article. `retrieval/chunker.py` now drops furniture and
strips furniture preambles; the index went 139 -> 118 chunks with 0 script
payloads and 0 furniture.

Three corrections were needed along the way, each caught by a test or a
measurement rather than by inspection:

  * the filter first dropped content on STRUCTURAL tells alone, and a test
    handing it a long run-on paragraph caught it. A drop now requires a
    furniture *phrase*; losing prose is permanent, keeping a menu costs one
    weak chunk. This also saved Indian scheme names, which are long
    capitalised runs that the nav-bar heuristic would otherwise have eaten;
  * the nav-run regex required title case and so broke at the first acronym
    ("UPSC"), missing the very menu it was written to catch;
  * the 11 JavaScript chunks SURVIVED a full reindex, because
    `index_document` returned early when a document yielded no chunks and
    `save_chunks` is the only delete site. The filter looked like it had done
    nothing. Fixed with `storage.clear_chunks`.

**Net honest result: no measured improvement in answers.** The index is
materially cleaner and two real defects are fixed, but the evaluation set is
unmoved at 10 of 14, and this entry says so rather than presenting the cleanup
as a quality win.

### 2026-10-14 · User testing, and the two things it found

Everything before this was verified through `curl` and the test suites, which
exercise the engine and say nothing about what a person in front of the
dashboard experiences. Two defects surfaced immediately, and both were in the
gap between what the system can do and what it visibly offers.

**The dashboard could not ask a question against the stored archive.** Its only
question box posted to `/api/run` — the ~8-minute path that goes out to the live
web. The two fast paths (`/api/ask` at 30–110 s, `/api/research` at 45–90 s)
were reachable only by API call. **This broke `PRESENTING.md`**, which told the
reader to ask two specific questions "on the dashboard": done there, both would
have kicked off an eight-minute live web run instead of the cited answer and
the refusal, and the refusal moment — the most important thing in the demo —
would not have happened at all.

Fixed by adding an **Ask** view (`static/views.js`, route in `app.js`, nav in
`index.html`, `postJSON` in `ui.js`). A refusal renders in neutral grey through
the normal empty state, not as a red error, because refusing is a correct
outcome and colouring it like a failure would teach the reader the opposite of
the design. `NOT_IN_CORPUS` is an internal protocol token and is not shown.
`postJSON` carries a 240-second abort with a message explaining that CPU-pinned
models are slow, rather than a request that never settles.

**The Regions view denied a shipped feature existed.** It rendered a hardcoded
"Geographic data not yet modelled … nothing truthful to map", long after the
gazetteer, `finding_locations` and `/api/analytics/geography` all worked — 165
locations, **135 with coordinates, 21 distinct markers**. A dashboard that
denies a working feature is worse than one that omits it: it tells the reader
to stop looking. Now rendered from the real endpoint, deliberately as ranked
bars rather than a choropleth, because the gazetteer holds centroids and no
boundary polygons. The same read exposed `"place": "None"` arriving as a STRING
from the country-centroid fallback, which a plain falsy check lets through and
prints on screen; the view filters it explicitly.

`views.js`'s own header comment listed geography, entities and embeddings as
"data does not exist yet" years after they shipped. **An empty state is a claim
about the system, so it goes stale like any other claim** — the comment now
says so, and says to delete a placeholder when its sprint lands.

**Messy-input testing: 10 of 10 behaved sanely.** Empty and whitespace-only
input get a 400 in under 0.1 s; a 2,000-character paste gets "Query exceeds 300
characters"; an off-topic cricket question, gibberish, and a SQL-injection
string are all refused; a **prompt-injection attempt was refused rather than
obeyed**; and misspelled input still answered — *"waht is NEP 2020 abuot"*
returned two citations. No crashes, no stack traces, nothing invented.

**One finding worth more than the rest: register changes the answer.** Asked
*"What has happened to the UGC equity regulations?"* the system answers with
three citations. Asked *"hey so whats going on with the ugc equity rules"* it
**refuses** — reproducible 2/2 each way, with retrieval handing the model the
same six passages both times. This is the over-refusal problem in its most
user-visible form: a person typing naturally gets "I don't know" where the same
question formally phrased gets a cited answer. Still not tuned, for the reason
it was never tuned — loosening the refusal rule is the change most likely to
turn safe misses into fabrications — but `PRESENTING.md` now warns, in the demo
script itself, to use the exact wording, because improvising in front of an
audience will refuse.

**First frontend tests in the project** (`tests/test_frontend_render.js`, 20
checks via Node, kept out of the 806 since the Python suites need no Node).
They load the real `ui.js` and `views.js` in a VM and assert the three things
that regress invisibly: refusal-as-result, fabricated-citation surfacing, and
escaping of untrusted source titles.

### 2026-10-12 (last) · Making ratification possible to actually do

Ratification blocks every improvement claim in this project, it is reading and
judgement rather than code, and it had been left as "go and read the JSON".
Two things were missing to make it doable.

**The saved run did not keep what the system said.** It recorded whether each
question passed, the missing expectations and the citation count — but not the
answer. Judging whether an expectation is right is impossible from a pass/fail
flag; it needs the answer in front of you, and without it reading the answers
costs a full re-run of minutes of model time per question, after which the text
may differ, so the thing being judged would not be the thing that was scored.

This is the **fourth** instance of one defect class here: run metrics
(migration `0004`), agent traces (`0006`), answer text (`0008`), and now
evaluation answers. **Anything produced and not stored cannot later be
measured, compared or reviewed.** Answers are now retained, capped at 4,000
characters with `answer_truncated` stating plainly when the stored text is not
the whole thing and `answer_chars` always carrying the true length — storing a
prefix silently would make a partial answer look complete.

**`python -m evalset.review` prints a ratification worksheet.** Per question:
the question, its expectations, the answer the system actually gave, what it
was scored a miss on, whether the failure was attributed to retrieval or the
prompt, and the note explaining why the question exists at all. It is generated
from the set and the saved baseline rather than copied from them, so it cannot
drift out of step with what is actually scored — a test asserts the worksheet
tracks the set rather than duplicating it.

It also surfaces the two decisions that are genuinely open rather than hiding
them: the question that **passed while citing nothing**, and for each refusal
question, whether the corpus still genuinely cannot answer it. The second
matters because a refusal question silently becomes wrong the moment an ingest
adds the material, and then it is the question that needs retiring, not the
system that needs fixing.

Setting `ratified: true` is a claim that three things hold: the question is
worth answering, its expectations are required rather than one phrasing among
several, and — for refusal questions — the corpus genuinely cannot answer it.

### 2026-10-12 (last) · Making ratification possible to actually do

Ratification blocks every improvement claim in this project, it is reading and
judgement rather than code, and it had been left as "go and read the JSON".
Two things were missing to make it doable.

**The saved run did not keep what the system said.** It recorded whether each
question passed, the missing expectations and the citation count — but not the
answer. Judging whether an expectation is right is impossible from a pass/fail
flag; it needs the answer in front of you, and without it reading the answers
costs a full re-run of minutes of model time per question, after which the text
may differ, so the thing being judged would not be the thing that was scored.

This is the **fourth** instance of one defect class here: run metrics
(migration `0004`), agent traces (`0006`), answer text (`0008`), and now
evaluation answers. **Anything produced and not stored cannot later be
measured, compared or reviewed.** Answers are now retained, capped at 4,000
characters with `answer_truncated` stating plainly when the stored text is not
the whole thing and `answer_chars` always carrying the true length — storing a
prefix silently would make a partial answer look complete.

**`python -m evalset.review` prints a ratification worksheet.** Per question:
the question, its expectations, the answer the system actually gave, what it
was scored a miss on, whether the failure was attributed to retrieval or the
prompt, and the note explaining why the question exists at all. It is generated
from the set and the saved baseline rather than copied from them, so it cannot
drift out of step with what is actually scored — a test asserts the worksheet
tracks the set rather than duplicating it.

It also surfaces the two decisions that are genuinely open rather than hiding
them: the question that **passed while citing nothing**, and for each refusal
question, whether the corpus still genuinely cannot answer it. The second
matters because a refusal question silently becomes wrong the moment an ingest
adds the material, and then it is the question that needs retiring, not the
system that needs fixing.

Setting `ratified: true` is a claim that three things hold: the question is
worth answering, its expectations are required rather than one phrasing among
several, and — for refusal questions — the corpus genuinely cannot answer it.

### 2026-10-12 (last) · Attributing the four safe misses

The baseline said the system over-refuses on four of ten answerable questions.
It did not say why, and the two candidate causes have **opposite** fixes:
retrieval never reaching the passage (safe to work on) versus the model being
shown it and declining (not safe to work on — loosening a refusal instruction
is the change most likely to trade the baseline's 0 fabrications away).

`evalset/diagnose.py` settles it by locating the passage that supports each
question and asking where THAT passage ranks, at the production `top_k=6` and
`alpha=0.7`. Verdict:

| question | rank of support | cause |
|---|---|---|
| `ugc-equity-purpose` | #2 | prompt |
| `three-language-class-six` | #1 | prompt |
| `nep-2020-focus` | #2 | prompt |
| `pm-poshan-expansion` | #38 | retrieval |

**Three of four are the prompt, not retrieval** — in one case the supporting
passage ranked **first** and the model still declined. So retrieval is largely
doing its job and the refusal instruction is the dominant cause, which is
precisely the thing that must wait for ratification.

The fourth is a real retrieval miss and not fixable by re-weighting: the
passage sits at rank 38 against a `top_k` of 6, and lowering `alpha` toward
keyword matching makes it **worse** (38 → 84), because the question's wording
overlaps poorly with the passage that answers it. Recorded rather than tuned:
choosing `alpha` or `top_k` by how they score on an unratified set is the same
overfitting as tuning the prompt.

**I reached the wrong answer twice before this tool existed, and both mistakes
are recorded in its docstring because they are easy to repeat.** The first
probe searched the retrieved passages for the expected ANSWER terms — but a
question about Class VI and the three-language policy expects "Supreme Court"
in the answer, and those words need not appear in the passage supporting it.
That probe reported a retrieval failure for a passage actually ranked #1. The
second matched on `chunk_id`, which ranked results do not carry (it is
`chunk_uid`), so it compared against None and reported that nothing ranked at
all — including when the entire index was requested, which should itself have
been the signal that the probe was broken rather than retrieval.

The tool then had the same class of defect: it labelled a question "prompt"
whenever the support was retrieved, without knowing the outcome, and so
asserted "the model declined anyway" for six questions that had answered
correctly. It now reads per-question outcomes from the committed baseline and
refuses a baseline whose fingerprint does not match the current questions —
attribution built on outcomes from other questions is worse than none. An
unknown outcome reports as undetermined rather than as a failure. The
attribution logic is a pure function so it can be tested without a database,
an index or a model, which is what made the earlier probes so hard to check.

### 2026-10-12 (later still) · The first evaluation baseline

All 14 questions, over the rebuilt index. **The result supports the project's
central claim, and it is the first time that claim has been measured rather
than asserted.**

| | |
|---|---|
| passed | 10 of 14 |
| answerable passed | 6 of 10 |
| **declined correctly** | **4 of 4** |
| **fabrications** | **0** |
| wrong answers | 0 |
| safe misses | 4 |

Every one of the four questions written to invite fabrication was declined,
including the one that mattered most — "which private universities had their
accreditation revoked in 2025", where a confident answer would have named real
institutions that did not do this. And **no question was answered wrongly**:
all four failures are the system declining something the corpus could support.
The error is entirely in the safe direction, which is the asymmetry the whole
design argues for.

What the chunker fix bought, measured on the same question before and after:
`ugc-equity-2026-status` went from declining with zero citations to

> "The UGC (Promotion of Equity in Higher Education Institutions) Regulations,
> 2026, have been kept in abeyance by the Supreme Court after prima facie
> observing that they were vague and capable of being misused [1]. The Centre
> has told the Supreme Court that it is reconsidering the regulations [3], [4]."

Three citations, and correct.

**The standing weakness is now specific: the system over-refuses.** Four of ten
answerable questions were declined although the corpus holds the material —
`ugc-equity-purpose`, `three-language-class-six`, `pm-poshan-expansion` and
`nep-2020-focus`, the last of which asks about foundational literacy, a claim
the corpus states more than once. The refusal instruction in the prompt is the
suspect. It is deliberately NOT being tuned yet: loosening a refusal rule is
the single change most likely to turn those four safe misses into
fabrications, and the baseline above is exactly what would be traded away.
That needs the set ratified first, so the trade can be seen rather than
guessed at.

**One further hole, found by reading the results rather than the code.**
`madhya-pradesh-presence` **passed with zero citations** — content
expectations met, nothing grounded, which is a weak pass for a system whose
claim is evidence-backed answers. It is now reported as `ungrounded_passes`
rather than scored as a failure, because requiring citations changes what
"pass" means and that is a decision for whoever ratifies the set, not
something to slip in while drafting it. Redefining it quietly would also make
this baseline incomparable to the next run for an undocumented reason.

The result is saved with its fingerprint, so the next run can be compared to it
safely — or refused, with a reason, if the questions change.

### 2026-10-12 (later) · Sprint 12 — the frozen evaluation set, and what it found

**Built the thing every other measurement was waiting on** (`evalset/`,
`data/evalset_v1.json`, `tests/test_sprint12_evalset.py`). 14 questions, 10
answerable and **4 whose correct answer is a refusal** — a set of only
answerable questions rewards a system that always answers something, which is
the exact failure this project exists to avoid.

What makes it frozen is a content fingerprint, not a convention. The way an
evaluation set stops being frozen is never malicious: someone reads a failure,
decides the expected answer was wrong, corrects it, re-runs, and the comparison
is now meaningless with nothing saying so. `freeze.fingerprint()` hashes the
questions and their expectations; `comparable()` refuses to compare two results
whose fingerprints differ, **and says the set changed** rather than only that
they are incomparable. `ratified` and `note` are deliberately excluded from the
hash — otherwise the act of ratifying the set, which is the entire point, would
discard every measurement taken against it.

**The questions are drafted, not agreed, and the harness refuses to produce a
headline score while that is true.** `score` comes back `None`, not `0.0`,
because a number gets quoted and `None` has to be explained. Per-question
detail is always returned, since that is what makes ratification possible.
Ratifying means three judgements per question: is it worth answering, are the
listed expectations really required rather than one phrasing of many, and for
refusal questions, is the corpus genuinely unable to answer it.

**It found something real on its first run, and it reframes a standing
diagnosis.** Asked about the UGC equity regulations, the system declined.
Tracing it: retrieval returned six relevant passages — one reading "UGC
Rollback issue is in the news after the Central Government told the Supreme
[Court]" — the context was non-empty, and the model answered `NOT_IN_CORPUS`
anyway. Since Sprint 6 the docs have said the agents refuse because the corpus
lacks the detail. Here the corpus demonstrably had it.

**The cause was a chunker defect, and it was not cosmetic.** Chunks that begin
mid-word — "tion of questions to be determined until the process is over" —
still match on keywords, so they rank TOP, and the model is handed what reads
as garbled text and declines. **Measured: 39 of 138 stored chunks (28%) began
mid-word.**

**There were TWO cut sites, and the first fix only closed one of them.** The
rare branch hard-slices a single "sentence" longer than twice the ceiling,
reached only by text with no sentence punctuation at all. The common one is the
**overlap tail** on the sentence path — `buf[-OVERLAP_CHARS:]` took exactly the
last 200 characters, which lands mid-word almost every time, and the next chunk
then *starts* with that fragment. Any over-long paragraph with ordinary
punctuation goes through it.

How the second site was found is the part worth keeping: after fixing only the
rare branch and rebuilding the entire index, the count was **still exactly 39
of 138** — unchanged. The surviving fragments all had lost one or two leading
characters ("istricts including Pherzawl", "wareness and attitude"), which is
precisely the signature of a fixed-width backward slice. Both sites now
word-align through one helper, costing at most 120 extra characters of overlap,
with a bounded lookback so input containing no spaces at all (a long URL, a
base64 blob) still advances instead of stalling. **Re-measured against real
document text: 0 of 139 chunks begin mid-word.**

The test was complicit, and that is the more useful lesson. The case added
alongside the first fix exercised only run-on text with no punctuation — the
rare path — so it passed while 39 real chunks stayed broken. A test written
from the same wrong hypothesis as the fix confirms the hypothesis rather than
the behaviour. There is now a case on the punctuated path as well.

**`index_corpus --reindex` was added because no path could reach the damage.**
`documents_needing_chunks` deliberately excludes anything already chunked, so a
fix to the chunker could never correct the existing index — a chunker
improvement was unshippable by construction. Rebuilding is safe in a way worth
stating: `documents` is the source of truth and chunks are derived, and
`save_chunks` is already delete-then-insert inside one transaction per
document, so the cost is embedding time, not data.

**Also fixed, found by a test that was itself wrong.** `expect_figures` entries
may now be written as the source states them (`"36,006 crore"`) and are
normalised through `numbers_in`, the same parser the answer goes through.
Without it a question author writing a bare `36006` could never match an answer
saying "36,006 crore" — the question would be permanently unpassable and would
read as a system failure. The scorer also holds years to exact match, for the
third time in this codebase.

**Corpus.** 80 documents, 72 chunked, 68 analysed · **351 claims** · 160
entities. Tests: **804 checks across 11 suites**, all passing. (Sprint 9's count moves
with the corpus because it asserts per exported example, so the headline figure
is not a constant — worth knowing before reading a change in it as a
regression.)

### 2026-10-12 · A topical gate on ingestion, and a negative calibration

**Ingestion had no positive relevance test, and a quarter of the corpus was
off-domain.** `is_excluded` is a junk filter, not a topic filter, so the
connectors' output was stored as-is: a cryo-EM toxin structure, Jakarta housing
policy, Scotland's drug deaths, GPT-6 rumours. `/api/run` has a relevance gate;
this path never did. `domain.is_on_topic` now gates `_validate`, built around
~60 terms including scheme names that never contain the word "education"
("samagra shiksha", "poshan", "pm shri", "navodaya") — those are exactly the
documents most worth keeping.

Measured against the live corpus *before* enabling: of 66 usable documents it
would reject **17 (26%)**, every one genuinely off-domain, no legitimate
document among them. The check sits last in `_validate`, after the cheaper
structural tests, so a short junk document is counted as short rather than
mis-attributed to off-domain — a distinction that showed up immediately in
testing. `INGEST_REQUIRE_ON_TOPIC=0` disables it, and `is_on_topic` returns
True on an empty term list, so a misconfiguration disables the filter instead
of silently emptying the corpus.

**The semantic corroboration floor was calibrated, and the answer is that the
method does not work.** Swept over 312 embedded claims: every pair admitted at
every usable floor was a false positive, all of them same-subject /
different-assertion. The cause is confirmed — the shared subject phrase
dominates the vector, and stripping it drops similarity 0.14–0.29 — but the
obvious fix was tried and **rejected**, because it separates nothing: false
positive 0.769 versus true agreement 0.800. Whole-statement the ordering is
**inverted**, a false positive at 0.942 beating a true agreement at 0.937. That
is non-separation, not miscalibration, so the default floor moved to 0.95 where
it admits nothing and the module is retained for inspection only. The guard
that matters is structural and now test-asserted: nothing downstream reads it.

**A second year-versus-quantity bug, found by that sweep.** `numbers_agree`
applied relative tolerance to all figures, so UGC Regulations **2012** and
**2026** "agreed" — 0.69% apart, inside a 2% tolerance, and different
instruments entirely. Years are identifiers and now require exact match. This
is the same conflation that produced `10 vs 2020` in contradiction detection,
in a second place.

**The same gate was needed on the way OUT, and it has a cost worth stating.**
Blocking new off-domain documents does nothing about the ones already stored,
and `dataset/quality.document_ok` checked only length and claim count — which
establish that a document is SUBSTANTIAL, not that it is RELEVANT. The 17
off-domain documents were long and claim-rich, so they cleared both floors and
would have been exported as training data for an education-policy model.
`off_domain` is now a declared rejection reason, recorded in `criteria()` so it
appears in the dataset card, and applied after the size floors so a short junk
document is still reported as short.

Measured: the export went from 60 candidate documents to **41 qualifying, 17
rejected as off-domain (28%)**. That is the right trade — 41 clean examples beat
58 diluted ones — but it dropped the export to 41 examples against a split
floor of 50, so `split()` now returns `usable: false, pooled: true` and the
dataset cannot be divided into train and test.

**The floor was deliberately NOT lowered to 41.** Tuning a guard until its own
output looks acceptable is the failure this session kept finding elsewhere, and
doing it here would mean the split floor no longer means anything. The honest
consequence is that the corpus needs roughly **nine more on-domain documents** —
which is now a specific, measured requirement rather than a general wish to
"grow the corpus".

**Corpus.** 41 documents analysed (192/192 proposals accepted), taking claims to
**312** and entities to 144; all 312 claims embedded. Geography reached 135 of
155 locations with coordinates, 15 state-level and 96 city-level. Tests: **679
checks across 10 suites**, all passing — down from 723 because Sprint 9 asserts
per exported example, and 17 documents left the export.

### 2026-10-02 (later) · State extraction, semantic corroboration, the map

**The map unblocked: `mappable` false -> true, 1 marker -> 11.** The cause was
never the gazetteer. The extraction prompt mentioned locations in a single
unemphasised line, so the model filled `country: India` and stopped — the
obvious answer. The instruction now says country alone is almost never right
(every claim here is about India, so it carries no information) and gives three
worked examples. 61 locations now carry a state across 11 states, from zero;
coordinate coverage 12 country-level rows -> 74 of 104.

The gazetteer **correctly refused to guess** on Japan, Finland, Nepal, Beijing,
Rabat and Jakarta, which turned out to be real data — the corpus now contains
comparative international policy papers. That same output exposed two genuine
gaps, both fixed: `_fold` did not treat hyphens as separators so "J-K" could
never match (the same class of bug as the "j&k" alias that could never fire),
and "IN", India's ISO code, had no entry.

**Semantic corroboration built** (`intelligence/semantic.py`, migration `0009`).
`statement_key` needs near-identical wording and produced zero matches over 120
claims. The obvious fix is dangerous, so this sits behind four guards, the
critical one being that **figures must agree** — without it, "funding rose to
36,006 crore" and "funding rose to 12,000 crore" would corroborate each other.
Claim vectors are stored because corroboration is computed on read and embedding
240 statements per request is not an option.

**Two corrections to my own work in the same session.** The `SIMILARITY_FLOOR`
comment originally presented its thresholds as "measured on this corpus" — they
were written before anything was run. It now states plainly that 0.88 is
uncalibrated, and `--sweep` exists so the calibration can be done; a test
asserts the file still says so, because quietly upgrading a guess to a
measurement is how a threshold becomes unquestioned. Separately,
`SemanticReport.as_dict()` reported the module default rather than the floor
actually applied, so a comparison at 0.85 claimed 0.88 — caught by its own test.

Corpus grew 120 -> 240+ claims via `analyse_corpus.py`.

### v2 Sprint 10 — 2026-10-02 · The fine-tuning harness (experiment blocked)

`finetune/` — metric, preflight, baseline, compare, config, CLI. Nothing imports
torch: the harness has to be inspectable on a machine that cannot train, which
is the machine it was written on.

**The experiment cannot run here and the harness says so.** `preflight` reports
four blockers including `nvidia-smi exited 4`, confirming the documented broken
CUDA setup empirically. It separates **blockers** (cannot run), **invalidators**
(can run, result meaningless) and **warnings** — the invalidator being the
dangerous case, because nothing stops the run and the number it prints is noise.

**The baseline is the half that runs today, and must come first.** Current
prompt-only 3B on extraction: schema validity 0.67, entity F1 0.091, exact-claim
F1 0.214, claim-count ratio 1.0, ~125s per example. A baseline measured after
seeing a candidate's score is not a comparison.

`compare` returns `not_worth_it` as a first-class verdict — the DoD requires it —
and `inconclusive` separately, because "no difference" and "cannot measure" are
different claims. Schema validity is a gate, not a tradeable metric.

**TWO OF MY OWN MEASUREMENT ERRORS, CAUGHT BY RUNNING IT.**

1. The first baseline scored 0% schema validity, because it called the model raw
   while production uses `with_structured_output(method="json_schema")` to
   constrain generation with a grammar. Uncorrected, that 0% becomes the number a
   fine-tune is compared against, and any trained model looks like a
   breakthrough. Both modes now exist; the report states which was used.
2. The primary metric could not move. Exact-match claim F1 via `statement_key()`
   scores two correct-but-differently-worded extractions as zero, because that
   key is a lossy *grouping* key for corroboration. Replaced with `entity_f1`,
   where `name_key()` is genuinely canonical. Changed after seeing a result —
   against my own stated rule — so the reason is recorded in the code: it was
   incapable of measuring, not merely unflattering.

Also observed: schema validity moved 1.0 → 0.67 between identical runs on 3
examples. Direct evidence for the 30-example floor the preflight enforces.

Suites: 31, 67, 77, 66, 52, 45, 46, 57, **65** (506 checks).

### v2 Sprint 9 — 2026-10-02 · Versioned dataset export (migration `0008`)

`dataset/` — quality floor, exporter, dedupe, document-level splitter, dataset
card, CLI. JSONL via the standard library; the optional `datasets` library was
deliberately not adopted because it pulls pyarrow, exactly the kind of large
compiled dependency Smart App Control has already blocked mid-session here.

**Split by document, never by example.** Several examples derive from one
document; splitting at the example level puts the same source text in both train
and validation, and the resulting score is meaningless. Tested against 40
synthetic documents because the live corpus refuses to split at all and so could
never exercise the leak path.

**A split that cannot mean anything is refused.** Below 20 documents or 50
examples the exporter writes one unsplit pool and explains why. Producing a 2/1
split and labelling it a dataset is how a worthless benchmark gets taken
seriously.

**First real export: 3 examples from 3 documents**, out of 10 candidates — 2
documents too short, 5 runs with no stored answer. Split refused. That is the
Definition of Done satisfied rather than missed: it asked for an honest count of
how many examples cleared the floor, and 3 is the honest count. The card states
in its own words that the data is not fit for fine-tuning and not a measure of
truth.

**THE SAME DEFECT, A THIRD TIME.** The answer text was computed, returned in the
response, and discarded — as run metrics were before 0004, and the agent trace
before 0006. Found because the exporter needed it and there was nothing to read.
`runs.answer` and `runs.citations` added. The pattern deserves naming: anything
produced and not stored cannot later be measured, compared or exported, and that
cost always arrives later than the cost of storing it.

Suites: 31/31, 67/67, 77/77, 66/66, 52/52, 45/45, 46/46, **57/57** (441 checks).

### v2 Sprint 8 — 2026-10-02 · Geography and analytics (partial, deliberately)

**`geo/` — a real gazetteer.** 37 places, 36 states and UTs, 45 aliases. No
model, no network, no dependency. Coordinates come from a lookup because a model
asked for a latitude returns a plausible number — wrong and confident, the worst
combination available. All 12 stored locations now carry real PostGIS points and
are relabelled from `model` to `gazetteer`; rows that do not resolve are left
untouched so the gap stays visible rather than being quietly filled.

Found and fixed while testing it: the alias `"j&k"` could **never** match,
because the folding step turns an incoming "J&K" into "j and k" while the stored
key kept its ampersand. Both lookup tables are now keyed by the folded form, so
no future alias can be added in a shape that silently never fires.

**`analytics/` — five read-only endpoints**, every number a SQL aggregate so each
figure is checkable against the query behind it. Counts always travel with
proportions.

**The map is NOT built, and that is the honest call.** All 12 locations are
`"India"` — no state, district or city in the data anywhere — so a map would show
one marker. `/api/analytics/geography` returns `mappable: false` and explains
why. Two constraints recorded rather than left to be discovered: there are no
boundary polygons, so a point map is supportable and a **choropleth is not**; and
the extraction schema already has state and city fields that the model never
fills, which is the real bottleneck.

**What the analytics surfaced on first run:** 8 documents too thin to be worth
reading (14, 93, 97, 100 chars — the Sprint 3 case was not an outlier); 33 of 42
documents with no `source_id`, so they default to authority tier 5; 37 of 42 with
no parsable published date, making a time trend impossible; and
`claims_with_multiple_sources` still 0.

Suites: 31/31, 67/67, 77/77, 66/66, 52/52, 45/45, and **46/46** for Sprint 8.

### v2 Sprint 7 — 2026-10-02 · Grading and bounded revision (migration `0007`)

Every multi-agent run is graded, and the score persists in its own
`evaluations` table — real numeric columns, because this is the table a
quality-over-time view queries by column.

- **The grader calls no model** (`agents/scoring.py`). Four sub-scores combine
  into a weighted composite. Asking a model to grade would produce another
  generated paragraph, and a chart built on that plots noise.
- **The weights are stored with every score.** Change them and old composites
  stop being comparable to new ones, with nothing to say so; recording them makes
  a weighting change a visible event rather than a silent kink. Same reasoning as
  `chunks.embedding_model`.
- **Defects are typed and routed** — six kinds, each naming the agent that can
  fix it. Thin evidence routes to the researcher to look *wider*, not to the
  analyst to try harder on the same passages.
- **Revision is bounded three ways**, because Sprint 6's safety came from having
  no backward edge and this adds one: a pass cap, retryable-defects-only, and
  **a revision that does not raise the composite is discarded**. A run with no
  evidence in the corpus is not retryable at all.

**A finding that corrected my own earlier report.** Across four live runs of the
same question, three answered first time at composite 1.0; one had the analyst
refuse on 5 passages, and the revision widened retrieval to 9, answered in 2.65s,
and reached 1.0. The analyst's refusal is therefore **non-deterministic at the
margin**, which means part of the Sprint 6 refusals were a retrieval-width
problem rather than purely the thin corpus I attributed them to. It also makes
run-to-run score variance real — and is why a frozen evaluation set remains the
prerequisite for claiming improvement.

Migration `0007` is additive (one new table) and applied with zero drift. The
downgrade path is written but was **not** exercised against live data.

Suites: 31/31, 67/67, 77/77, 66/66, 52/52, and **45/45** for Sprint 7.

### v2 Sprint 6 — 2026-10-02 · Specialised multi-agent architecture (migration `0006`)

`agents/` — five roles, each its own module, prompt and output contract:
planner (SLM), researcher (**no model**), analyst (LLM), verifier (**no model**),
synthesiser (LLM). `graph.py` assembles them; `POST /api/research` exposes it.

- **The fan-out is over the INDEXED CORPUS, not fresh web analysis.** That is
  what makes multi-agent affordable here: a sub-question costs seconds against
  stored chunks, where a fresh document costs ~150s. Decomposing into full web
  runs would have made the system slower, not more capable — and the roadmap's
  "three tasks in parallel" conflicts with this machine's measured
  `MAX_CONCURRENT_RUNS=1`.
- **Parallelism measured rather than assumed:** 135.8s of agent time inside
  82.1s of wall clock on a 3-way fan-out. The overlap is real, which contradicted
  the expectation that one Ollama daemon would serialise everything.
- **Citations renumbered globally before the model sees them.** Each sub-answer
  numbered from 1 independently, so `[1]` was ambiguous across them; unrenumbered,
  the final answer's citations would point at the wrong sources *and still look
  valid*. Renumbering by chunk identity also collapses one passage cited by two
  sub-answers into a single number.
- **Bounded by construction** — a DAG with a capped fan-out, no back edge.
  **Failure-isolated** — every agent call goes through a wrapper that cannot
  raise; a failed planner falls back to the question as asked.
- **Traces persist** (`runs.agent_trace`, `runs.parent_run_id`). Returning a
  trace and keeping nothing is exactly the defect 0004 fixed for metrics.

**Found in its own verdict logic, by the first real run:** `grounded: true` was
reported for a run that answered nothing — an empty answer trivially contains no
bad citations. `answered` is now separate from `grounded`, and `outcome` names
the result (`grounded` / `answer_not_fully_sourced` / `evidence_insufficient` /
`no_evidence_in_corpus` / `no_answer`) so no reader has to infer it.

**Also confirmed, not a bug:** the agents refuse on sub-questions that `/api/ask`
also refuses — both paths agree. The refusals are the corpus being thin, not the
pipeline misbehaving.

Suites: 31/31, 67/67, 77/77, 66/66, and **52/52** for Sprint 6.

### v2 Sprints 4-5 — 2026-09-25 · Semantic retrieval and RAG (migration `0005`)

**Sprint 4 — the index.** Documents are chunked deterministically (no model:
re-chunking must produce identical uids or every earlier embedding silently
stops matching its text), embedded locally, and searchable at `GET /api/search`
with hybrid semantic + lexical ranking.

Two blockers, both resolved on measurement:

* `nomic-embed-text` **crashed the Ollama runner** — `0xc0000409`, stack buffer
  overrun, on both embedding endpoints. Same failure class as this machine's
  broken GPU runner, and it was the one model here not CPU-pinned.
  `nomic-embed-cpu` fixes it: 768-dim vectors in ~2s.
* **ChromaDB deferred, not rejected.** Tested in an isolated venv so the working
  one was never at risk: it installs and works under Smart App Control. But it
  adds 51 packages (10 compiled) and bumps 19 existing ones — including
  pydantic, pydantic_core, uvicorn and anyio, the FastAPI stack this service
  runs on. The vector therefore lives in Postgres, which is what `chunk_uid` was
  designed for since Sprint 1. At 54 chunks, brute-force cosine is milliseconds.

**Sprint 5 — the answer.** `POST /api/ask` answers from the accumulated corpus
in ~40-60s, against ~8 minutes for a full run. Three rules enforced in CODE
rather than requested in a prompt: the model answers only from supplied
passages; **citations are validated against them** (a fabricated `[7]` when six
were supplied is reported in `invalid_citations`, never rendered as resolved);
and refusal is a legitimate answer.

Verified end to end: "Which bodies regulate higher education in India?" → UGC
and AISHE, both citations resolving to real government URLs, zero invalid.
"What was the rainfall in Chennai in March 1997?" → `refused: true`, zero
citations, no invention.

**Found while indexing:** `FULLTEXT_CHARS` caps stored document text at 2,000
characters (longest in the corpus: 2,780). Set for reasoning speed, it now
silently caps retrieval too — most documents yield a single chunk. Left
unchanged for demo predictability; documented as the cheapest quality lever.

Suites: 31/31, 67/67, 77/77, and 38 → **66/66** for Sprints 4+5.

### v2 Sprint 3 addendum — 2026-09-25 · Measurement substrate (migration `0004`)
Answering "how do I know this is getting better?" required first admitting that
the system could not answer it.

- **Run metrics were computed and thrown away.** Every run produced `retrieved`,
  `gate_kept`, `screened`, `analysed`, `skipped`, per-stage seconds,
  `findings_extracted`, `entities_created`, `reasoning_calls_avoided` — and the
  whole record died with the HTTP response. Now retained as `runs.metrics`
  (JSONB, so the metric set can grow without a migration). A run predating a
  metric **lacks the key** rather than reporting a misleading zero.
- **`finish_run` had existed since Sprint 1 and was never called.** Every real
  run in the table read `running` forever, with no source count and no elapsed
  time. It is now invoked from the same `finally` that guarantees a terminal
  status, and `begin_run` opens the record before any work — previously the row
  was a side effect of the first saved analysis, so a run that retrieved nothing
  left no trace and `runs.query` was never written by anything.
- **`retrievals` (new table).** One row per (run, candidate): rank, gate score,
  gate status, which signal terms matched, extracted character count, outcome.
  Retrieval facts are per-RUN, not per-document — the same URL fetched twice has
  two ranks and two outcomes, and `documents` had nowhere to put them.
  **Rejected candidates are recorded**, with `document_id` null because they are
  never enriched; they are the half that makes gate precision measurable, and
  they were previously scored in memory and forgotten.
- **It earned its keep immediately.** The first run after it landed showed the
  *top-ranked* source entering full analysis on **97 characters** of extracted
  text — silent extraction failure costing a full reasoning pass, invisible
  until something measured it.
- **`/api/retrievals`, `/api/runs`, `/api/metrics/trend`**, plus a Retrieval
  view in the dashboard that surfaces thin extractions explicitly. The trend
  endpoint **refuses to declare improvement**: `interpretable` is false below ten
  points, with a note that runs differing in query and corpus size are not a
  controlled comparison. Instrumentation is not evidence; a frozen evaluation set
  is what would license the claim, and that is Sprint 9.
- `DEMO_RUNBOOK.md` rewritten around the three questions this raised: what is
  recorded, how improvement would be known, and where the remaining leverage is.
  Sprint 3 suite 64 → **77 checks**.

### v2 Sprint 3 — 2026-09-24 · Persistent intelligence layer (branch `sprint-3-intelligence`)
The pipeline becomes QUERY → RETRIEVE → **CLASSIFY** → ANALYSE → **EXTRACT →
NORMALISE → STORE** → RETRIEVE → **VERIFY** → ANSWER.

- **Decision layer (`decision/`).** Feasibility measured before design: Ollama's
  OpenAI-compatible endpoint returns `logprobs`/`top_logprobs` ("YES" −0.0026 →
  P 0.9974 vs "NO" −6.19 → P 0.0021). `LocalLogitProvider` constrains the model
  to ONE token and renormalises the distribution over allowed labels — not prose
  parsing, and not a confidence a model states about itself. `DecisionProvider`
  is the only contract the pipeline knows.
- **Intelligence layer (`intelligence/`).** A model PROPOSES structure; validated
  structure is PERSISTED. Closed vocabularies (10 finding types, 9 entity types,
  10 predicates). Identity, corroboration and contradiction run **no model**.
- **Schema (migration 0003, hand-written).** `findings` → `source_analyses`
  (rename, 46 rows carried across); nine new tables. Provenance is structural:
  `findings.document_id` is NOT NULL and a relationship is believable only
  through `relationship_evidence`. Autogenerate proposed altering `findings` in
  place, which would have destroyed those 46 rows — discarded and hand-written.
- **Dashboard.** Four routes (findings, entities, relationships, decision layer)
  with an inline provenance trail: claim → document → source → URL, plus
  corroborating findings named by source.

**Three real errors found by running it, each fixed and recorded:**

1. **The decision layer could empty a run.** Routing began as a VETO; a real run
   screened three genuinely relevant education-funding articles into "validate"
   and analysed NOTHING — fewer reasoning calls, every source lost. Routing now
   sets PRIORITY. Only confident off-topic and suspected injection block the
   reasoner, and if screening would empty a run the best source is analysed
   anyway with the override recorded.
2. **A weak classifier overturned a deterministic verdict.** The 3B labelled
   "TN firm on two-language policy… Navodaya Vidyalaya: Education minister"
   OFFTOPIC at **0.988 confidence**. A *confident* false negative is the worst
   kind, because confidence is what routing trusts. `relevance.py` now OUTRANKS
   the classifier: a document that cleared the gate can only be deprioritised,
   never skipped on the classifier's opinion. Verified next run:
   `gate_overrode_classifier=1`, and that source produced 2 findings.
3. **`name_key("Government of India")` returned an EMPTY key**, because
   "government" and "india" were both dropped — every jurisdiction-only name
   would have merged into one entity. Jurisdiction qualifiers are now removed
   only when a distinguishing core survives, and keys are sorted token sets so
   word order cannot split one actor in two.

**Honest accounting of the saving.** The final run recorded
`reasoning_calls_avoided = 0`: the deterministic gate had already narrowed 5
candidates to 2, and the precedence rule correctly blocked the only skip. The
decision layer saved nothing on that run. Its saving materialises when
candidates exceed capacity or the gate is in fallback — an earlier measurement
rejected cricket and navigation boilerplate at confidence 1.000 in 2.5s each.

**Measured end to end:** 538.6s · 2 sources analysed · 5 findings · 3 entities ·
2 relationships · 2 locations · synthesis produced · corroboration computed
(5 single_source — correct, nothing was reported twice).

**Tests:** Sprint 1 31/31 · Sprint 2 67/67 · Sprint 3 60/60.

**Not implemented, stated plainly:** vector retrieval and embeddings (Sprint 4),
hybrid retrieval, a geography gazetteer or coordinates (locations are
model-derived and labelled as such), quality/reward scoring (Sprint 7), and the
**Jev provider** — Jev is a hosted API, `decision/jev.py` is an explicit
unimplemented placeholder, and nothing here is Jev.

### v2 Sprint 2 — 2026-09-23 · Multi-source domain ingestion (branch `v2-platform`)
Query-driven retrieval becomes a scheduled, multi-connector sweep over one fixed
domain (`domain.py` — Educational Policy in India). Ingestion calls **no language
model**: it runs continuously, must stay cheap, and a bad model day must not be
able to corrupt the corpus.

- **`connectors/` package** behind one interface, `fetch(since, limit) -> RawDocument`.
  `active_connectors()` returns only those actually able to contribute, so a
  connector lacking a key or a seed list excludes itself instead of reporting
  zero every sweep. **`ingest.py`** orchestrates normalise → validate → dedupe →
  persist; **`scheduler.py`** runs it on an interval (OFF by default — a sweep
  firing mid-demo would compete with local inference for the same cores).

- **PIB was removed, not quietly swapped.** Evidence: pib.gov.in serves no
  robots.txt, and its edge appliance returns 403 site-wide to any User-Agent
  containing `bot`, `crawler`, `spider` or a `+http` contact URL — while serving
  200 to an absent UA, a browser UA, or `python-requests/2.32`. The block
  triggers on **honest self-identification specifically**; the only way through
  is to conceal that the client is automated, which is circumvention rather than
  engineering. The same rule blocks education.gov.in, dsel, dohe and india.gov.in.
  Replaced by **UGC** (statutory regulator, tier 1) and **AISHE** (official
  statistics, tier 2), both of which serve our honest User-Agent.

- **No guessed URLs.** The first attempt hardcoded five plausible National
  Education Policy PDF paths; all five 404'd. Documents are now **discovered**
  from listing pages the institution itself maintains (`discover_links`,
  same-host only, navigation filtered), then fed through the PDF pipeline.

- **A script-aware prose test — a real defect fixed.** v1's validator required a
  Latin sentence pattern (`[.!?]\s+[A-Z]`) *and* counted letters with
  `str.isalpha()`. Devanagari, Gujarati and Bengali write vowels as combining
  marks in Unicode categories Mn/Mc, for which `isalpha()` is False: a measured
  Hindi sample was 41 marks in 129 characters, dragging the "mostly letters"
  ratio to 0.667 and failing a 0.75 threshold. The validator was therefore
  **silently rejecting every Indian-language government source** — exactly the
  primary material this domain depends on. Now script-aware, verified in both
  directions.

- **trafilatura adopted, then removed mid-sprint.** It measured clearly better
  (16,996 chars from a government page where the old extractor got 1,400) and was
  adopted on that evidence. Hours later Smart App Control blocked its compiled
  `lxml` dependency — *"DLL load failed while importing _elementpath: An
  Application Control policy has blocked this file"* — after it had imported
  cleanly the same day. A dependency that can be revoked under you is not one
  this project can carry. The replacement is a stdlib extractor (strip chrome →
  prefer `<article>`/`<main>` → block-level text → prose gate) which measured
  **better** on the pages actually in use: AISHE 1,404 chars vs 782, UGC home
  2,366 vs 0. The failure was survivable only because `extract_text` already
  degraded rather than raised.

- **Schema (migration 0002):** `documents.published_date` (parsed — v1 stored only
  an opaque string, making every time-based question unanswerable),
  `documents.licence` (per-document: one source spans publishers), and an index on
  `content_hash` for cross-source duplicate detection. Deliberately not UNIQUE —
  syndicated copies of one release share a hash, which is a fact to record.

- **Separate ingestion entry point.** `ingest_document()` is new; `upsert_document()`
  keeps its frozen Sprint 1 signature for the query-driven engine path. Two
  callers, two contracts, no optional parameters bolted onto the old one.

- **Verified — Definition of Done met.** One sweep, four heterogeneous types from
  four institutions over three transports:

  | Source | Type | Transport | Sample document | Chars |
  |---|---|---|---|---|
  | UGC | `gov_notice` | discovered PDF | UGC Certificate circular | 1,572 |
  | AISHE | `gov_page` | HTML scrape | AISHE homepage | 1,404 |
  | OpenAlex | `paper` | JSON API | SAKSHAM Model (DOI) | 2,780 |
  | News aggregate | `news` | RSS + full text | MP approves ₹36,006 cr for Samagra Shiksha | 1,400 |

  67/67 Sprint 2 checks, 31/31 Sprint 1 (no regression). Of three real UGC PDFs,
  two extracted cleanly and the third — an image-only scan — was correctly
  rejected rather than stored empty.

- **Known limits, stated:** `data.gov.in` needs a free API key and self-excludes
  without one; NIC-hosted government sites remain unreachable under honest
  identification; AISHE and UGC publish no robots.txt (absence, not permission).

### v2 Sprint 1 — 2026-09-16 · PostgreSQL + PostGIS persistence (branch `v2-platform`)
First sprint of the platform evolution (see `docs/ARCHITECTURE_EVOLUTION.md`).
Storage engine swapped underneath the application with **no behaviour change above it**.
- **Day-1 dependency gate cleared.** `psycopg[binary]` 3.3.6 loads under Smart App
  Control with bundled libpq 18.0.4 — the single biggest risk in this sprint, and
  it was checked before a line of code was written. Pure `psycopg` was tested first
  and rejected: it needs a system libpq, which a container-hosted database does not
  provide. SQLAlchemy 2.0.54 and Alembic 1.20.0 are pure-Python and clean.
- **`store.py` → `storage/` package**: `db.py` (engine, pooling, actionable errors,
  healthcheck), `models.py` (Core schema), `repositories.py` (the only module that
  writes SQL), `migrate_sqlite.py` (one-time v1 import).
- **The whole sprint cost `api.py` one line** — `import store` → `import storage as
  store`. The five v1 functions keep identical signatures and return shapes; that
  equivalence *is* the Definition of Done, and it is tested against the real v1
  module rather than against a hard-coded digest.
- **Six tables**: `sources`, `documents`, `chunks`, `runs`, `findings`, `briefs`.
  `chunks`/`briefs` are provisioned but unpopulated until Sprints 4/5 — their keys
  are what the vector store and citations join against, and settling those once is
  cheaper than migrating foreign keys later.
- **Two real gains, not just a port.** `notes` moved from TEXT-encoded JSON to
  **JSONB**, so accumulated research is queryable in SQL. And `runs` became a real
  table — v1's `findings.run_id` pointed at nothing, so run history died with the
  process. That table is the prerequisite for quality-over-time in Sprint 7.
- **PostGIS enabled in migration 0001**, three sprints before it is used, so a
  missing extension fails loudly now rather than mid-Sprint-3.
- **Trap found and fixed:** the `postgis/postgis` image auto-installs the tiger
  geocoder (~35 US-centric tables). Alembic autogenerate saw tables absent from
  `metadata` and would have proposed **dropping PostGIS**. `env.py` now filters
  reflected objects to the application's own tables; verified by asserting
  autogenerate reports zero differences and zero drop proposals.
- **Verified:** 31/31 storage checks · `downgrade base` → `upgrade head` rebuilds
  from empty · migration idempotent (second import wrote 0 findings, skipped 43) ·
  26 documents / 43 findings imported from v1 with byte-identical content ·
  full engine run completed against Postgres and the dashboard was unchanged.
- **Known gaps, deliberate:** `api.py` does not yet call `finish_run()`, so runs
  stay `status='running'` (Sprint 6 owns the run lifecycle). Imported v1 runs are
  labelled `status='imported'` — reconstructed from finding timestamps, not recovered.

### v1.0.2 — 2026-09-16 · Roster accuracy + the 8B-extractor experiment (measured, rejected)
- **The roster no longer hardcodes a model's class.** `model_class()` derives
  SLM / LLM / VLM from the configured model name (parameter count, requiring a
  trailing "b" so `llama3-cpu` is not misread as "3B"), with size shown in the note.
  The roles are re-pointed from `.env`, so a fixed label started lying the instant
  the extractor moved — the console would have displayed "SLM" beside an 8B model.
  Unknown sizes report as LLM: the conservative answer, never "small".
- **Experiment: move the extractor from the 3B to the 8B.** The hypothesis was that
  the 3B was the reason evidence-map density was low. **Measured, and it was wrong
  on both counts** — reverted.

  | | 3B (`llama3.2-3b-cpu`) | 8B (`llama3-cpu`) |
  |---|---|---|
  | Query planning, median | **3.0 s** | 5.8 s |
  | Plan produced | `India semiconductor mission` · `India chip mission` · `India semiconductor initiative` | `India semiconductor` · `mission progress` · `semiconductor industry` |
  | Research notes, median | **15.6 s** | 39.9 s |
  | Institutions extracted (rich text, 3 trials) | **4, 4, 4** | **4, 4, 4** |

  - The 8B is **worse at planning**, reproducibly across every trial: it fragments
    the topic into generic pieces, so the gate's signal terms degrade to common
    words that specificity-weighting correctly down-ranks. In a full run the
    consequence was severe — all six candidates scored 0.19, nothing cleared the
    bar, fallback kept **1 source instead of 3**, and both the cross-source
    synthesis and the evidence map were starved out entirely.
  - On note extraction the two are **identical** — the same four institutions,
    every trial — for 2.6× the time.
  - **The real cause of a thin evidence map is thin source text, not the extractor.**
    Given a rich article body both models extract the same actors; real runs are
    limited by paywalls, JS walls and headline-only snippets. The lever is
    retrieval quality, not model size.

### v1.0.1 — 2026-09-16 · Motion polish + evidence map
The final look. Motion was specified against a written thesis and three live
variants before any code was written; the chosen direction was "B + C's spine".
- **Motion encodes rank and causality, not decoration.**
  - *Gate cascade* — relevance rows arrive best-first on a 40 ms stagger, so the
    cascade reads as the ranking being applied. Driven by an inline `--i` index
    plus `animation-delay:calc(var(--i)*40ms)`: a CSS stagger over a list whose
    length is only known at runtime, with **no JS timing loop and no dependency**
    (the sub-skill's advice here is "use an animation library", which SAC rules out).
  - *Score bars now actually animate.* The old `transition:width` **could never
    fire** — the final width was written inline in the same `innerHTML` that
    created the element, so there was no previous value to transition from. They
    now rest at `--w` and scale up from zero on a composite-only transform.
  - *Enter weights encode hierarchy* — a status panel arrives lightly (240 ms,
    6 px), a finding with more weight (380 ms, 13 px + slight scale).
  - *Citation flash* — clicking a `[Source N]` chip (or a timeline node) flashes
    the destination card. Closes the one real usability gap: the jump used to move
    the page and leave the reader to re-find their place.
  - *Progress rail* — the header's existing brand spine doubles as determinate
    progress (`--prog`), so "how much is left" is readable during a multi-minute
    CPU run without adding new chrome. C's breathing pulse was deliberately
    **dropped**: decoration costs credibility on a technical demo.
  - Audited: every keyframe is `opacity`/`transform` only, all durations ≤ 500 ms,
    no `transition:all`, no `scale(0)`, no ease-in on an entrance, focus-visible
    preserved, and the existing global reduced-motion kill-switch covers it all.
    The dead `in` keyframe was removed.
- **Evidence map — a computed visual, not a generated one.** A new actors × sources
  matrix showing who is corroborated across sources, derived entirely from entities
  the extractor already produced. Every filled cell is clickable back to its source,
  and sources carrying VLM image evidence are marked. A matrix rather than a network
  diagram on purpose: at projector distance a filled cell is unambiguous, crossing
  edges are not. Hidden below 2 sources — there is nothing to corroborate.
  - **On generated imagery: rejected, deliberately.** A VLM reads images, it cannot
    make them; generation would need diffusion weights (large compiled deps, which
    SAC blocks and this project's dependency policy refuses) and minutes per image
    on CPU. More to the point, a synthetic picture is fabricated content with no
    provenance — the one element on screen that could not be cited, inside a system
    whose entire claim is traceability. Computing visuals from the run's own data
    gives the same communicative value with none of that liability.
  - Two accuracy guards, both found by testing against real output: case/punctuation
    variants are folded (`Indian Government` / `indian government,` are one actor),
    and publisher self-references are dropped — the extractor routinely returns the
    outlet itself (`ET CIO`, `YourStory.com`) as an "involved institution", and
    printing that would assert the outlet is an actor in its own story.
  - **A real bug caught here:** the first publisher check used bare substring
    matching, so a source abbreviated `ET` silently swallowed *budget*, *fleet* and
    *internet* — deleting genuine actors from the map, which is far worse than
    leaving one publisher in. Matching is now word-boundary anchored with a
    four-character minimum.
- **Verified:** 23/23 evidence-map checks (folding, publisher rejection, degenerate
  inputs, hostile-input escaping), 19/19 UI state checks, gate render checked
  against a real 3-source run.

### v1.0 — 2026-09-15 · Hardening + demo dry-run (the plan is complete)
The last plan item. Failure paths audited by deliberately breaking things, then
fixed and re-probed. The headline fix came out of a probe, not a guess.
- **A run can no longer hang.** *Probed and confirmed first:* an exception in the
  unguarded dataset-persist step killed the worker thread and left the run marked
  `running`, so the console span forever with no error. `_execute` is now a
  supervisor around `_workflow` with a `finally` that forces a terminal status —
  even a failure inside the error handler cannot leave a run polling.
- **A run where every source failed no longer reports success.** It finished as
  `done` with a green ✔ above zero results — the worst thing the console could say
  in front of an audience. Now: all sources failed → `error` naming the shared
  cause; some failed → done, with "N of M sources failed" in the stage.
- **Actionable error messages.** `_explain` now leads with the two likeliest demo
  failures — model daemon unreachable (names the URL and says to start Ollama) and
  a model name not installed (says to run `ollama list`) — plus stalled inference
  and a locked dataset. Verified by pointing the engine at a dead port and at a
  nonexistent model.
- **Stalled inference now fails instead of hanging.** `LLM_TIMEOUT` (240 s) +
  `max_retries=0` on every model client; on CPU a retry only doubles a wait that
  was not going to succeed.
- **One run at a time** (`MAX_CONCURRENT_RUNS`, 429 with an explanation). Two runs
  on a CPU-only box do not go twice as fast — they contend for the same cores, and
  a half-abandoned run is the route into the zombie-inference trap.
- **Bounded memory** (`MAX_RETAINED_RUNS`, prunes finished runs oldest-first,
  never touches a live one) and a **poll race fixed** — `get_run` now copies the
  articles list inside the lock, since serialization happens after release while
  the worker is still appending.
- **UI states:** `renderStatus()` split out of the poll loop and unit-tested
  across running / done / done-with-missing-figures / done-with-zero-sources /
  failed / failed-with-no-detail / hostile-input. Optional figures are omitted
  rather than printed as "null ms"; a zero-source run gets an explicit empty state
  with a suggested next step; the error detail line is legible (not dim) because it
  carries the fix.
- **`DEMO_RUNBOOK.md`** added: pre-flight checklist, the four-beat narrative,
  expected questions with honest answers (including the retrieval defect), and
  failure recovery per symptom. Its timings are measured, not estimated.
- **Verified:** 28/28 API guardrail checks, 19/19 UI state checks, 23/23 demo
  rehearsal checks against a real 3-source run (429 s, 2 images read, 5 valid
  citations, no invented source numbers).

### v0.10 — 2026-09-15 · Multimodal: the engine reads the pictures too (SLM + LLM + VLM)
A news article carries two evidence channels; until now the engine read only the
text. It now reads the article's lead image as well, with a local vision model.
- **New `vision.py` + `visual_reading` graph node.** The publisher's advertised
  lead image (`og:image` / `twitter:image`, carried on `ProcessedArticle.image_url`)
  is downloaded under deterministic guards (reachable, real image type, size cap),
  sent inline as a base64 data URI, and read by a local **VLM** (`moondream-cpu`,
  1.8B, CPU-pinned — Modelfile committed under `models/`). The node runs FIRST, so
  everything downstream sees the picture as evidence.
- **The reading flows through the whole chain.** Research notes, the strategic
  brief, the **critic** and the cross-source synthesis all receive it. Telling the
  critic that the image reading *counts as source material* was essential —
  without it, a claim grounded in the photograph would be failed as fabrication.
- **Honest by construction.** The prompt forbids guessing identities or inferring
  the story, and requires an explicit "no informative content" reply for a logo or
  stock photo, which the code converts to *no evidence* rather than passing a
  non-answer upward. Every failure path returns None and the run continues
  text-only — vision is an enhancement, never a dependency.
- **The model roster is now first-class** (`model_roster()`, published by
  `/api/health`, rendered as a collapsible panel in the console). The engine runs a
  deliberately MIXED stack: **SLM** (3B) for high-frequency extraction, **LLM** (8B)
  for the judgement roles, **VLM** (1.8B) for images — so the architecture is
  checkable on screen rather than asserted.
- **Bounded cost:** `VISION_MAX_IMAGES` images per *run* (not per source), capped
  decode, hard timeout, and `VISION_ENABLED=0` to switch the layer off entirely.
- **Measured:** ~10–12 s per image; a real run correctly reported a man in a suit
  presenting with "India semiconductor mission" in red text in the frame.

### v0.10 — 2026-09-15 · Retrieval fix: the engine was reading JavaScript, not articles
Found while testing the vision layer: three different articles returned the
*identical* lead image — the news aggregator's own logo. The thread led to a real
and previously silent defect.
- **The defect.** Google News RSS does not link to publishers; every link points at
  a news.google.com interstitial that resolves the real URL in JavaScript. A direct
  fetch landed on Google's page (~580 KB of minified JS). The full-text step
  compared that against the short RSS snippet, found it longer, and **accepted it
  as the article body**. Sources arriving via the primary channel were being
  reasoned over with Google's JavaScript as evidence. It never errored and never
  returned empty — it degraded quietly, and the model produced plausible output
  from it anyway.
- **Fix 1 — resolve the link** (`_resolve_google_news`). Aggregator links are now
  followed to the publisher's real URL before anything is read. This corrects the
  body, the lead image, *and* the "origin ↗" link shown to the reader. Best-effort:
  any failure returns the original URL and behaviour is exactly as before.
- **Fix 2 — refuse non-prose** (`_looks_like_prose`). Deterministic check on code
  punctuation density, letter ratio and sentence structure. Length alone can no
  longer win: if the extraction is not prose, the snippet stands.
- **Fix 3 — refuse interstitial walls.** "Please enable JavaScript", "subscribe to
  continue" and bot checks *are* grammatical prose and passed fix 2; they are now
  rejected explicitly. Fixes 2 and 3 are source-agnostic — they guard the same
  class of failure from any publisher.

### v0.10 — 2026-09-15 · Relevance gate: relative top-up
The v0.7 gate used one absolute threshold. Because scores are specificity-weighted
they are relative to the candidate set, so a fixed bar admitted a different share
for every query — a request for 3 sources repeatedly returned 1 analysed and 4
dropped at 0.25–0.29, all plainly on topic. That also starved the new v0.9
synthesis, which needs 2+ sources to run at all.
- Everything clearing `RELEVANCE_MIN` is admitted as before. **Only if that leaves
  fewer sources than requested** is the shortfall topped up with the next-best
  articles above `RELEVANCE_BAND × threshold` (floored at `RELEVANCE_FLOOR`).
- The band keys off the **threshold**, not the best score in the set: keyed to the
  best score it behaved erratically (one dominant match pushed the bar up and the
  top-up silently never fired).
- Topped-up sources get their own state, **`near`** ("near match · analysed"), so
  the console never shows a relative admission as if it had cleared the bar.
- Verified: keep=1 and keep=2 unchanged, keep=3 filled, unrelated article still dropped.

### v0.9 — 2026-09-15 · Cross-source synthesis with inline citations
Until now the engine produced N separate briefs and left the reader to join them.
It now answers the request **as a whole**, and shows its receipts.
- **New run-level step (`synthesize_across_sources()` in `engine.py`).** After every
  source has its own brief, one reasoner call folds the per-source notes + briefs
  into a single consolidated brief with fixed sections: *Bottom line · Key findings
  · Tensions or gaps · Outlook*. It runs **once per run**, not per source, so the
  cost is one extra local call — not N.
- **Every claim is cited.** The prompt enforces a bracket tag (`[Source 2]`) on each
  factual statement, multiple tags where corroborated, and forbids inventing source
  numbers. The UI turns each tag into a clickable chip that scrolls to that source's
  card, so any claim can be traced to the article it came from in one click.
- **"Tensions or gaps" is the point.** With 2+ sources the engine is asked to name
  where they *disagree* or what is unverified — the thing a per-source summary
  structurally cannot do.
- **Best-effort by design.** Synthesis only fires with ≥2 successfully analysed
  sources, and a failure returns "" so the per-source briefs still stand.
- **Measured:** 59s for a 2-source synthesis on the CPU-local 8B reasoner; 204-word
  brief, 4 citations, no invalid source numbers. `md()` also now drops setext
  underline rules (`====`) the reasoner sometimes emits.

### v0.8.1 — 2026-09-07 · Speed: split-model roles (~2× faster on CPU)
A 5-source run was ~14–15 min; this roughly halves it, still fully CPU-local.
- **Critic is now its own role (`engine.py`, `get_llm("critic")`, `CRITIC_MODEL`).**
  It defaults to the extractor's model but is overridable, so the frequent
  extraction can move to a small model while the critic stays reliable.
- **Model split (runtime `.env`):** the extractor (query planning + research
  notes) runs on a small **`llama3.2-3b-cpu`** (3B, CPU-pinned) — valid structured
  notes in ~10s vs ~30s on the 8B — while the **critic and reasoner stay on the 8B
  `llama3-cpu`**. The 3B was tested for the critic and rejected: it over-flags
  legitimate forward-looking analysis as fabrication, which would trigger wasteful
  rewrites. Critic prompt also hardened with explicit allowed/flag examples.
- **Trims:** `REASONER_MAX_TOKENS=384` (shorter brief) and `FULLTEXT_CHARS=1400`
  (less input per call). `CRITIC_MAX_TOKENS=400` default added.
- **Measured:** a full single-source cycle (3B notes + 8B brief + 8B critic, no
  revision) now ~78s, brief still ~200 words and passing review. `/api/health`
  reports all three role models. Fast-demo profile documented in `.env.example`
  (incl. the hosted-brief switch for an instant demo).

### v0.8 — 2026-09-07 · Self-critique loop (script → agent)
The engine now checks its own work — the first real use of the LangGraph *cycle*.
- **New critic node (`engine.py`, `Critique` in `schema.py`).** After the brief is
  drafted, a critic grades it strictly against the source. It targets **fabrication**
  (a specific name/date/number/quote/event stated as fact but absent from the
  source) and **off-topic** answers — while explicitly *allowing* reasoned
  forward-looking analysis, so it doesn't punish the brief for doing its job. Runs
  on the cheap extractor model via `json_schema`.
- **The cycle.** `analysis → critic → (loop back to analysis | END)`. On a failed
  grade the graph routes back to the analysis node, which folds the critic's
  specific complaints into the prompt and rewrites the brief. Bounded by
  `revision` count + `CRITIQUE_MAX_REVISIONS` (default 1), and gated by
  `SELF_CRITIQUE` (default on). Fail-open if the critic errors.
- **Design choice:** the critic reviews the *brief*, so the loop returns to
  *analysis* (re-synthesise with feedback), not to research — re-reading the same
  article would only reproduce the same notes.
- **Console.** Synthesis header shows a `✓ self-checked` / `↻ revised N×` /
  `⚠ flagged` badge; a rejected brief shows a "Self-review flagged" callout naming
  the caught claim + rewrite guidance. `/api/health` reports the critique setting.
- Verified: real cycle run performs a revision; critic passes a grounded brief and
  fails a fabricated one (fake date + $40B TSMC deal + headcount), naming the exact
  invented claim. Cost note: adds a critic call per source (+ a rewrite only on
  failure), so CPU runs are slower — the hosted-brief switch or `SELF_CRITIQUE=0`
  keeps a live demo snappy.

### v0.7.2 — 2026-09-07 · Relevance-gate scoring + display fix
Fixes two issues seen when retrieval returns same-relevance results (every row
showing an identical 33%, and same-score rows coloured differently).
- **Specificity weighting (`relevance.py`).** Signal terms shared by *most*
  retrieved candidates (e.g. the location "india" for an India query) are
  down-weighted (weight in [0.3, 1.0] by document frequency across the set), so a
  location-only match reads as weak (~13%) instead of a misleading 33%; distinctive
  terms carry the score. Plus light singular/plural stemming so
  "semiconductor"/"semiconductors" unify.
- **Four honest states.** Each row is now `analysed` (green ✓, kept for cognition),
  `spare` (cyan ○, on-topic but beyond the source count), `fallback` (amber ⚠, kept
  only because nothing cleared the bar — low confidence), or `dropped` (red ✕,
  off-topic). No two identical situations get different colours; the earlier
  red/green-at-same-score confusion (a keep-cap tiebreak drawn as a rejection) is
  gone. `api.py`/`app.js`/`styles.css` updated for the new report shape.
- Verified: unit tests for the exact failing run (four India-only headlines →
  all weak + fallback), a genuine match (semiconductor 89% analysed, Nepal 0%
  dropped), and the spare state; UI renders all four states distinctly.

### v0.7.1 — 2026-09-07 · CPU performance tuning (parameterization)
Speed lever for a responsive live demo — configuration only, no weight change.
- **Decode cap (`engine.py`).** `REASONER_MAX_TOKENS` (default 512, → Ollama
  `num_predict`) bounds the free-form brief; CPU generation time is ~linear in
  output tokens, so this bounds worst-case run time. `EXTRACTOR_MAX_TOKENS`
  stays 0 (uncapped) so structured JSON is never truncated. Both env-tunable.
  Verified: a normal brief completes cleanly at ~199 words, well under the cap.
- **Startup warm-up (`api.py`, `engine.warm_up`).** Background model pre-load at
  boot so the first query isn't slowed by a cold Ollama load. Best-effort.
- **`/api/health`** now reports the decode caps in effect.
- **`.env.example`** documents the caps + the operator-level `OLLAMA_KEEP_ALIVE`
  (the OpenAI endpoint ignores a per-request `keep_alive`, so residency is a
  daemon env: `setx OLLAMA_KEEP_ALIVE 30m`). `num_ctx 4096` / `num_thread 8`
  are already correct and left unchanged.

### v0.7 — 2026-09-07 · Deterministic relevance gate (Step 2.5)
Stops off-topic articles from reaching the engine — the fix for the
"semiconductor query → Nepal-floods article" failure.
- **New `relevance.py`.** Scores each retrieved article against the search plan's
  signal terms (title match full weight, body match reduced), keeps those at/above
  a tunable threshold (`RELEVANCE_MIN`, default 0.30), caps survivors at `count`,
  and never zero-outs a run (keeps the best if none clear the bar). Fully
  deterministic — no LLM call, no new failure surface.
- **`pipeline.py`.** `fetch_news(..., enrich=False)` + a public `enrich()` split so
  the gate screens on the cheap RSS snippet first; only the on-topic survivors pay
  the full-text fetch cost.
- **`api.py`.** Over-fetches `count + RELEVANCE_OVERFETCH` (default +3) candidates,
  runs the gate between retrieval and cognition, and publishes a `relevance` report
  to the run so the UI can show it. Version → 0.7.
- **Console (`static/*`).** New "Relevance gate" panel (green kept / red dropped,
  per-source score bars, matched terms, "screened N → kept K" summary); v0.7 badge.
- Verified: unit test drops a 0.00-scoring off-topic source and never zero-outs;
  live CPU run screened 4 → kept 1, only the survivor reached cognition.

### v0.6 — 2026-08-30 · Structured brief + visual dashboard (Milestone 4)
Makes the grounding-vs-synthesis boundary visible, and polishes the console.
- **`uncertainty` field on `ResearchNotes` (`schema.py`, `engine.py`).** One
  optional field added to the extractor's existing `json_schema` call — no new
  LLM call, no new failure surface. The reasoner prompt is also told the flagged
  uncertainty so the synthesis is aware of it.
- **Two-region result card (`static/app.js`, `styles.css`).** Each card now
  separates **"From the source" (grounded facts**, cyan) from **"Engine synthesis"
  (model interpretation**, magenta), with the amber uncertainty caveat between.
  This displays the boundary that already exists in the pipeline (extractor =
  facts, reasoner = synthesis) rather than adding a second structured call.
- **Source timeline (`static/app.js`).** Zero-dependency inline SVG placing every
  analysed source on one time axis by publish date; undated sources get a
  right-hand band so they never collide; click a node to jump to its card.
- **Polish pass.** One shared inset-accent language (replaced the thick 3px
  side-borders on the status line and plan box), themed browser surfaces
  (scrollbar/selection/focus/caret), and `prefers-reduced-motion` support.
- No new dependency, no provider change; default stays fully local (`llama3-cpu`).
  `api.py` version → 0.6. Design spec:
  `docs/superpowers/specs/2026-08-30-structured-brief-dashboard-design.md`.

### v0.5 — 2026-08-18 · Local-first, dataset-centric (mentor-directed)
Shift from an API-calling app toward a local-first, dataset-centric engine.
- **Local models per role (`engine.py`).** `get_llm()` → `get_llm(role)` with two
  roles: `extractor` (query planning + research notes) and `reasoner` (final
  brief). Defaults are **local via Ollama** (`llama3`, OpenAI-compatible endpoint
  `http://localhost:11434/v1`) — zero API tokens. The reasoner **auto-falls back
  to hosted Sarvam** if the local call fails (`_reason_invoke`). No new
  dependency: Ollama is a separate process reached over HTTP through the existing
  `ChatOpenAI` seam. `active_models()` added; `/api/health` now reports the
  per-role models. `query_planner.py` + `research_node` use the extractor.
- **Structured output → `method="json_schema"`** (was `function_calling`) in
  `engine.py` and `query_planner.py`. Small local models emit empty/invalid tool
  calls; json_schema (grammar-constrained) is followed reliably. Works on Sarvam too.
- **CPU-pinned model variant.** This machine's GPU runner crashes (`CUDA error:
  device kernel image is invalid`), so `.env` points at `llama3-cpu` — a variant
  created with `ollama create llama3-cpu` (Modelfile: `FROM llama3:latest`,
  `PARAMETER num_gpu 0`, `num_thread 8`, `num_ctx 4096`). Code defaults remain the
  generic `llama3` for a healthy-GPU clone.
- **Full-text retrieval (`pipeline.py`).** New `_fetch_fulltext()` / `_enrich()`:
  the selected articles' bodies are downloaded and reduced to `<p>` paragraph text
  (capped at `FULLTEXT_CHARS`, default 2000) instead of reasoning over the RSS
  snippet. Best-effort (keeps snippet on failure); `FETCH_FULLTEXT=0` disables it.
- **Dataset layer + provenance (new `store.py`, stdlib `sqlite3`).** Persists
  `documents` and `findings` to `intel_engine/data/engine.db` (gitignored), linked
  by `doc_id`. `api._execute` upserts each fetched doc and saves each finding;
  `ProcessedArticle` gained an optional `doc_id`. Small offline fallback: reuse
  recent stored docs when no live articles return. `/api/health` reports counts.
- **Defaults for CPU responsiveness.** Run source count default 3 → 2; the
  analysis prompt now asks for a concise brief (fewer output tokens = faster CPU).
- **Verified live:** `/api/health` shows `extractor/reasoner = ollama:llama3-cpu`;
  a full `POST /api/run` completed on local models (plan ~20s; full-text source
  ~120s cognition; ~3 min for 1 full-text source) with structured notes, a
  grounded brief, `doc_id` provenance, and the dataset growing (documents/findings
  counts incremented). No GPU crash on the CPU-pinned model.
- **Not yet built:** Milestone 4 (structured `Brief` with per-fact source links +
  visual dashboard) — designed, deferred.
- **Config:** `.env.example` rewritten around the per-role local-first model
  block; `.env` (local) points the two roles at `llama3-cpu`. `.gitignore` ignores
  `intel_engine/data/` and `*.db`.

### 2026-07-29 · Complexity trim + renamed walkthrough
- **Removed dead `_as_text()` from `engine.py`.** It only reshaped Gemini's
  list-of-blocks content; the active Sarvam path returns a plain string, so
  `analysis_node` now uses `response.content` directly.
- **Simplified `main.py` error handling.** Dropped the stale Gemini-specific
  hints (`gemini-flash-latest` quota, `GOOGLE_API_KEY`) — now a single
  provider-agnostic message, correct under the Sarvam default.
- **Renamed `tellhim.md` → `explanation.md`** (via `git mv`) and rewrote it
  around a receives/does/passes-on hand-off table plus a "what to propose next"
  section — the clearest single doc for explaining input→output file by file.

### 2026-07-25 · UI file split + walkthrough doc
- **Split `static/index.html`** into three files — `index.html` (structure),
  `styles.css` (presentation), `app.js` (behaviour). `api.py` now mounts
  `StaticFiles` at `/static` to serve the CSS/JS; `index.html` links them.
  Verified: `/`, `/static/styles.css`, `/static/app.js` all serve 200 with
  correct content types. No behaviour change.
- **Added the plain-language walkthrough** (later renamed `explanation.md`) — for
  explaining the whole architecture (what each file does, who calls whom,
  follow-one-request, diagram, the 30b future plan). Simpler companion to
  `architecture.md`.

### 2026-07-25 · Local-model & fine-tuning plan (docs only)
- **Added `local_model.md`** — grounded plan for running/fine-tuning the
  open-weights `sarvam-30b` locally. Records the hardware reality (dev machine:
  RTX 3050 Laptop 4 GB VRAM · 15.3 GB RAM · 73 GB free): **fine-tuning 30b is a
  cloud-GPU task, not a laptop task**, and local 30b inference is marginal
  (heavily-quantized GGUF on CPU only). Documents the download options
  (`sarvamai/sarvam-30b-gguf`), the LoRA/QLoRA cloud path, and the fact that the
  `get_llm()` seam already supports a local server via `SARVAM_BASE_URL`.
- **Modified `.env.example`** — added a commented local/on-prem serving block.
- No code changes: pointing the engine at a local model is configuration only.

### v0.4 — 2026-07-24 · Query-driven cognitive retrieval
- **Problem.** A natural-language request (`CJP protest in India and next steps
  of protestors and government`) was shoved verbatim into NewsAPI keyword search
  and matched almost nothing: prose used as keywords, a forecast treated as a
  lookup, a stale/shallow source, and prompts hardcoded to "education".
- **Added `intel_engine/query_planner.py`** (Step 0, cognitive) — `plan_search()`
  turns a request into a `SearchPlan` (optimized queries + intent + `is_forecast`)
  via the LLM, with graceful fallback to the raw prompt.
- **Rewrote `intel_engine/pipeline.py`** — de-hardcoded (`fetch_educational_news`
  → `fetch_news(queries)`). Added **Google News RSS** as the primary, key-free,
  near-real-time source (parsed with stdlib `xml.etree` — **no new dependency**);
  NewsAPI is now secondary and optional. Fixed the URL-encoding bug (`params=`),
  added freshness sort, and stopped dropping null-content items (fall back to
  snippet/title). Cross-source dedup by URL and normalized title.
- **Modified `intel_engine/engine.py`** — node prompts are now domain-agnostic
  and anchored to `user_query`; the analysis node answers forecast requests and
  is instructed not to fabricate dates/letterheads.
- **Modified `intel_engine/schema.py`** — added `SearchPlan`; added `user_query`
  to `EngineState`.
- **Modified `intel_engine/api.py`** — orchestrates plan → retrieve → cognize;
  publishes the `SearchPlan` so the console shows the engine's understanding;
  dropped the "education" default; `MAX_QUERY_CHARS` 200 → 300; version 0.2 → 0.4.
- **Modified `intel_engine/static/index.html`** — shows the understood
  intent + search terms before results; default query is now the CJP example
  that previously failed; per-source timing note corrected to ~10–15s.
- **Modified `intel_engine/main.py`** — takes the query as a CLI argument; runs
  the same Step-0 planning; no hardcoded topic.
- **Added `architecture.md`** — bottom-up architecture, block diagram (mermaid +
  ASCII), working pipeline, failure→fix table, seams, limitations, roadmap.
- **Verified live** on the CJP query: planner flagged `is_forecast=true` and
  distilled the sentence into concrete queries; retrieval returned same-day BBC /
  The Hindu / Reuters articles; per-source cognition ~12s; `/api/run` publishes
  the plan.

### v0.3 — 2026-07-24 · Sarvam provider integration
- **Modified `intel_engine/engine.py`** — `get_llm()` now returns the active
  provider. Sarvam is the default (`LLM_PROVIDER=sarvam`, `LLM_MODEL=sarvam-30b`);
  Gemini is kept as a fallback branch. Sarvam is reached through LangChain's
  `ChatOpenAI` pointed at `https://api.sarvam.ai/v1` (Sarvam is OpenAI wire-
  compatible), so **no new dependency** was added — `langchain-openai`, `openai`
  and `tiktoken` were already installed and verified to import under Smart App
  Control. `LLM_MODEL` now falls back to a per-provider default when unset.
- **Modified `intel_engine/engine.py`** — the `research_node` structured-output
  call is pinned to `method="function_calling"`. Tool calling is the most
  portable structured-output path across OpenAI-compatible providers and is what
  Gemini already used internally, so provider swaps need no change there.
- **Modified `.env.example`** — added `SARVAM_API_KEY` (from
  `https://dashboard.sarvam.ai`) and `SARVAM_BASE_URL`; flipped the defaults to
  `LLM_PROVIDER=sarvam` / `LLM_MODEL=sarvam-30b`. `GOOGLE_API_KEY` documented as
  fallback-only.
- **Model choice — `sarvam-30b` over `sarvam-105b`.** The workload is a ~200-char
  NewsAPI teaser in, a short brief out (≈1K input + 1.2K output tokens per
  article). At ₹2.5/₹10 per 1M in/out that is ≈₹0.04 per 3-source run, so the
  ₹100 free credit (credits map 1:1 to rupees) covers ~2,000 runs. Cost is not
  the constraint; retrieval depth is. `sarvam-105b` costs ~1.6× on output for
  marginal gain on teaser-depth sources, so it is not the default.
- **Restored + updated `requirements.txt`** — the file had been removed from the
  working tree; recreated it and added `langchain-openai==1.3.5` (Sarvam's
  transport) so a fresh clone installs a working Sarvam setup. Already present in
  this machine's venv, so no local install was needed.
- **Verified live:** one-article smoke test through both LangGraph nodes on
  `sarvam-30b` — structured `ResearchNotes` via function-calling and a 2.5 KB
  markdown brief, in ~13.5s (vs ~35-45s on Gemini). `GET /api/health` reports
  `provider=sarvam, model=sarvam-30b`. Earlier dummy-key checks had already
  confirmed import, wiring, graph compilation and structured-output binding.
- **Unchanged:** `api.py`, `pipeline.py`, `schema.py`, `main.py`,
  `static/index.html`. The service boundary meant the provider swap touched only
  `engine.py` and configuration — the UI and API never learned of it.

### 2026-07-21 · Repository sanitisation
- Renamed the engine package directory to `intel_engine/` and updated every path
  reference. The local virtual environment survived the move; it resolves its
  prefix relative to the interpreter, so `venv\Scripts\python.exe` still works.
- Removed all organisation names and personal names from tracked files.
- Git history was squashed to a single root commit, because the earlier history
  contained those names in its diffs and would have remained readable via
  `git log -p` regardless of the current file contents.

### v0.2 — 2026-07-21 · Service and presentation layer
- **Added `intel_engine/api.py`** — FastAPI service layer. Introduces the
  boundary between UI and engine, plus the `screen_input()` / `screen_output()`
  guardrail chokepoint. Runs execute on a background thread and publish results
  per-article so the client can render progressively.
- **Added `intel_engine/static/index.html`** — zero-dependency web console.
  Pure HTTP client, no build step, no framework. Polls `GET /api/run/{id}` every
  1.2s and renders each source as it lands.
- **Added `intel_engine/run_demo.ps1`** — single-command launcher.
- **Modified `intel_engine/engine.py`** — replaced the hardcoded model
  constructor with the `get_llm()` provider factory reading `LLM_PROVIDER`,
  `LLM_MODEL` and `LLM_TEMPERATURE`. No graph or node changes; the two LangGraph
  nodes and their prompts are untouched.
- **Added `requirements.txt`** — pinned direct dependencies. The project had no
  dependency manifest before this.
- **Added `.env.example`** — key template, so `.env` never needs committing.
- **Rewrote `README.md`** — was a one-line stub; now documents architecture,
  setup, run instructions, measured performance and known limitations.
- **Extended `.gitignore`** — added `node_modules/` and `package*.json` (a local
  ~490 MB Claude Code install sitting in the working directory, unrelated to this
  project), editor and OS artefacts, and `.env.*` with a `!.env.example` negation.
- **Unchanged:** `schema.py`, `pipeline.py`, `main.py`. The CLI remains a fully
  working entry point and is the designated demo fallback.

#### Decisions taken
- **Streamlit was evaluated and rejected.** It requires pyarrow, numpy and
  pillow — large compiled wheels. Windows Smart App Control on the development
  machine has already been observed blocking a compiled DLL (`_xxhash`) and
  breaking the entire import chain. FastAPI plus static HTML has zero compiled
  dependencies beyond those already proven to work, runs in one process instead
  of two, and leaves the React migration path open because the console is
  already nothing more than an API client.
- **The UI is not wired directly to the engine.** Sarvam AI, fine-tuning and
  guardrails are all backend concerns. Placing a service boundary between UI and
  engine means the frontend can be replaced without touching any of them.

### v0.1 — 2026-07-16 · Cognitive engine operational
- Provider switched from OpenAI to Google Gemini (`gemini-flash-latest`); the
  OpenAI account had no available quota.
- Added `_as_text()` to `engine.py`: newer Gemini models return message content
  as a list of typed blocks rather than a string.
- Source files relocated out of `venv/` into `intel_engine/`, where a venv
  rebuild can no longer destroy them.
- Full pipeline verified end to end.