# Weekly Progress Report — Domain Research-Intelligence Platform

**Reporting period:** 5 – 12 October 2026 (one week)
**Prepared:** 12 October 2026
**Prepared by:** Bhargava Kandala
**Previous report:** `reports/2026-09-15-weekly-report.md` (period to 15 Sep, v0.9)
**Branch:** `sprint-3-intelligence`

> Six development stages completed this week. More importantly, the system was
> measured against a fixed set of questions for the first time — and one
> feature was built, measured, and deliberately **not** shipped as working.

---

## 1. In one paragraph

The system reads policy documents from government portals, news and research
archives, pulls structured facts out of them, stores those facts with a hard
link back to the source, and answers questions from what it has accumulated.
This week it went from "all the pieces exist" to "the pieces have been
measured". Six development stages were completed, and — more importantly — the
system was tested against a fixed set of questions for the first time. It
answered ten of fourteen correctly, **invented nothing**, and got nothing
wrong.

## 2. By the numbers

| | Start of week | End of week |
|---|---|---|
| Documents collected | 42 | **80** |
| Structured facts extracted | 23 | **351** |
| Organisations and people identified | 12 | **160** |
| Places located on a map | 12 (all "India") | **135 of 155**, 15 states, 96 cities |
| Searchable text passages | 54 | **139** |
| Automated tests | 506 | **806** |
| Database tables | 16 | 19 |

19 commits · 83 files changed · ~11,700 lines added.

## 3. What was built

**Quality scoring (Stage 7).** Every answer the system produces is now graded
automatically on four things: whether its citations are real, how authoritative
its sources are, how much of the question it covered, and how much evidence
sits behind it. No AI is involved in the grading — it is arithmetic, so the
grade cannot be flattered by the thing being graded. If an answer scores badly,
the system retries it a limited number of times, and **a retry that does not
actually improve the score is thrown away**.

**Maps and geography (Stage 8).** Facts now carry real coordinates, looked up
from a fixed table of Indian states and cities rather than guessed by an AI.
At the start of the week every fact's location was simply "India", so a map
would have shown one dot; it now shows eleven, across eleven states.

**Training-data export (Stage 9).** The collected facts can be exported as a
dataset for training a model, with a declared quality floor and proper
versioning. Documents are split into training and test groups **by document,
never by individual example**, because splitting by example would let the same
article appear in both halves and quietly inflate any result.

**Fine-tuning harness (Stage 10).** The machinery to measure whether a trained
model is actually better than the current one. It is built and tested but has
never run — training needs a graphics card this machine does not have.

**Meaning-based cross-checking (Stage 11).** An attempt to detect when two
different sources are saying the same thing in different words. Described
honestly in section 5 — it does not work, and that is a finding rather than a
gap.

**A fixed set of test questions (Stage 12).** Fourteen questions with agreed
expectations, locked by a checksum so they cannot be quietly edited later. This
is the foundation every future claim of improvement will rest on.

## 4. The headline result

The system was asked fourteen questions. Four of them were written so that the
**correct answer is "I don't know"** — the collection genuinely does not contain
the answer.

| | Result |
|---|---|
| Answered correctly | 10 of 14 |
| **Questions it should have refused, and did** | **4 of 4** |
| **Answers that were made up** | **0** |
| **Answers that were wrong** | **0** |
| Questions it declined that it could have answered | 4 |

The question that matters most was *"which private universities had their
accreditation revoked in 2025?"* — a confident answer there would have named
real universities that did no such thing. The system declined it.

**Every single failure was the system being too cautious, never being wrong.**
That asymmetry is the entire argument for how this project is built: being
over-cautious costs one answer, while being confidently wrong costs the user's
trust in every other answer.

## 5. Problems found and fixed

Each of these was silent — the system kept running and produced believable
output while being wrong.

| Problem | Why it mattered | Fixed in |
|---|---|---|
| A quarter of the collection was off-topic | There was a relevance check on live research but **none** on the collection path, so a cryo-electron-microscopy paper, Jakarta housing policy and Scotland's drug deaths were all stored and analysed into "facts" — and would have been exported as training data. Now filtered: 17 of 66 documents rejected, every one genuinely off-topic. | `domain.py`, `ingest.py`, `dataset/quality.py` |
| Text passages were being cut mid-word | Passages beginning *"...tion of questions to be determined"* still matched on keywords, so they **ranked first**, and the AI was handed text that read as gibberish and refused to answer. 39 of 138 passages (28%) were affected. Now zero. | `retrieval/chunker.py`, `index_corpus.py` (`--reindex`) |
| Two years treated as nearly-equal numbers | "UGC Regulations **2012**" and "UGC Regulations **2026**" were reported as *agreeing with each other*, because the gap is 0.69% and the tolerance was 2%. They are different regulations. A year is a label, not a measurement. | `intelligence/semantic.py`, `evalset/score.py` |
| Cross-checking counted one document as two sources | It quietly downgraded genuine two-source agreement to "single source". | `intelligence/corroborate.py` |
| A dropped question looked like an improvement | A momentary AI error meant one question could not be asked. The score was reported as 0.77 over 13 questions against the previous 0.71 over 14 — reading as a five-point gain when it was a missing question. Now a run that does not cover every question refuses to report a score at all. | `evalset/score.py`, `evalset/freeze.py` |
| The test questions were never actually saved to the repository | The folder they live in was excluded from version control, so the "fixed" question set existed only on this one laptop — which defeats the point of fixing it. | `.gitignore`, guarded by `tests/test_sprint12_evalset.py` |

## 6. What does not work, stated plainly

**Cross-checking between sources still does not work, and "too little data" is
no longer the excuse.** That was the stated reason for weeks and it was wrong.
With 351 facts the system still finds almost no agreement, because it compares
facts by their *wording*. The obvious fix — compare meaning using AI — was
built, measured, and **also does not work**: a wrong match scored 0.942 while a
genuinely matching pair scored 0.937, so the wrong answer ranked *above* the
right one. No cut-off can separate them. It is kept as an inspection tool, set
to a threshold where it reports nothing, and deliberately connected to nothing
else.

This is written up at length because it is the most useful result of the week:
a feature that was built, tested, measured, and then **not shipped as working**.

**The system refuses too often.** Four of ten answerable questions were
declined although the material was there. Diagnosed: three are the instruction
that tells the AI when to refuse, one is a genuine search miss. Deliberately
not adjusted yet — loosening a refusal rule is the single change most likely to
turn those four cautious misses into four invented answers, and the zero above
is what would be risked.

**Training has never happened.** The harness is `finetune/`, and `engine.py` is where every model is pinned to the processor (`num_gpu 0`) because this machine's GPU runner crashes — the same constraint that makes training impossible here. No part of this system learns. The models are
fixed files on disk, and every improvement so far has been to the code around
them.

## 7. How complete is it?

| Measure | Figure |
|---|---|
| Code written against the plan | ~98% |
| **Verified working on real data** | **~70%** |
| Remaining | ~30% |

Of the remaining 30%, roughly two-thirds is **measurement and validation work
rather than building**. The honest caveat: 100% is not reachable on this
machine. Training needs a graphics card, and working cross-checking needs a
method that measurement has now shown AI embeddings cannot provide.

## 8. Next steps

1. **Agree the fourteen test questions** (about an hour of reading). Nothing
   can be claimed as an improvement until this is done, and it unblocks the
   largest share of what is left.
2. Fix the over-refusal, once step 1 makes it safe to verify.
3. Collect roughly nine more on-topic documents, which is the exact amount
   needed before the training dataset can be split properly.
4. Longer term: a graphics card, which would make the system 3–4× faster and —
   more importantly — make training, full-document reading and better search
   possible at all.

---

*Full technical detail: `CONTEXT.md` (change log), `docs/STATE.md` (current
state and known weaknesses), `documentation.md` (plain-English architecture).*
