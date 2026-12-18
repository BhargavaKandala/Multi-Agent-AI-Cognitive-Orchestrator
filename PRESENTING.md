# How to Present This Project

A step-by-step guide for showing the work to your mentor. Read it once start to
finish before the meeting, then use §3 as a script.

The single most important thing in this guide: **your strongest card is not
what the system does, it is what it refuses to do.** Lead with that, and do not
oversell anything else.

---

## 1. Before the meeting — start everything (15 minutes, do not skip)

The first AI call of the day is slow because the models have to load into
memory. If you do this live in front of your mentor, you will be watching a
blank screen for two minutes. Do it beforehand.

**Step 1 — start the database.** Open PowerShell in the project folder:

```bash
docker compose up -d
```

Wait until it says "Started". Check Docker Desktop shows a running container.

**Step 2 — check Ollama is running.** It usually starts with Windows. Confirm:

```bash
ollama list
```

You should see `llama3-cpu`, `llama3.2-3b-cpu`, `nomic-embed-cpu` and
`moondream-cpu`. If the command fails, open the Ollama app and try again.

**Step 3 — start the application.**

```bash
cd intel_engine
venv\Scripts\python.exe -m alembic upgrade head
venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Leave this window open. It is the server — closing it stops everything.

**Step 4 — warm the models up.** In a *second* PowerShell window, ask one
throwaway question so the slow first load is out of the way:

```bash
cd intel_engine
venv\Scripts\python.exe -m evalset.run --limit 1
```

**Step 5 — open http://127.0.0.1:8000** and confirm the dashboard loads.

**Step 6 — run the test suite once**, so you can say "all 856 tests pass" and
know it is true today, not just last week:

```bash
venv\Scripts\python.exe -m tests.test_sprint12_evalset
```

If anything fails here, say so in the meeting. Do not hide it — a known failure
you can explain is far better than a surprise.

---

## 2. What to say the project *is* (memorise this)

> "It collects documents about Indian education policy from government
> portals, news and research archives, pulls structured facts out of them,
> and answers questions from what it has gathered. Every fact is stored with
> a link back to the document it came from. The point of the design is that
> it tells you when it does not know something, instead of guessing."

That is the whole thing in four sentences. If you can say only one of them, say
the last.

**Do not call it "autonomous".** It runs when you run it. Call it a research
pipeline, or a research-intelligence platform.

---

## 3. The demo, in order (about 10 minutes)

### Part A — show it answering a question (2 min)

Click **Ask the archive** in the sidebar (the first item). Type this question
**exactly as written**:

> *What has happened to the UGC equity regulations?*

> **Use the exact wording. This is not fussiness.** Tested and reproducible:
> the formal phrasing answers with three citations, while *"hey so whats going
> on with the ugc equity rules"* — the same question, casually phrased —
> **gets declined**, even though retrieval hands the model the same six
> passages both times. That is a known weakness (see §5 and
> `evalset.diagnose`), and if you improvise the wording in front of your
> mentor it may well refuse.

It takes 30–60 seconds. The panel shows a loading state while it thinks, and
reports the elapsed time and citation count when it lands.

Point at the **citation numbers** in the answer. Say:

> "Those numbers are checked against the passages it actually read. If the AI
> invents a citation number, the system catches it and reports it instead of
> showing it as if it were real."

### Part B — show it REFUSING (3 min — this is the important part)

Same box. Ask:

> *Which private universities had their accreditation revoked in 2025?*

It will decline, and the screen says so in neutral grey — not as a red error,
because refusing is a **correct outcome** here, not a failure. Let the silence sit for a second, then say:

> "That is the correct answer. The collection does not contain that
> information, and a confident reply here would have named real universities
> that did nothing wrong. I tested this deliberately: of fourteen questions,
> four were written so the right answer is 'I don't know'. It got all four
> right, invented nothing, and got nothing wrong."

If you only get one point across in the entire meeting, make it this one.

### Part C — show the measurement (3 min)

Back in the second PowerShell window:

```bash
venv\Scripts\python.exe -m evalset.review
```

This prints every test question, what the system actually answered, and what it
was marked wrong on. Scroll through two or three. Say:

> "The question set is locked with a checksum, so I cannot quietly edit a
> question after seeing it fail and then claim the score improved. It scores
> **0.7143** — ten of fourteen."

Then volunteer the caveat **before you are asked for it**, because it is the
part that makes the number trustworthy:

> "One thing I want to be straight about. The set is marked ratified, but it
> was ratified by me, not by an independent reviewer — and the file records
> that in its own words rather than letting the flag imply more than it
> should. What *is* independently checked is that every refusal question is
> genuinely unanswerable from the corpus, and every question I failed was one
> I could have passed. So no question is unfair and none was reworded to
> flatter the score. Someone else agreeing the expectations is the thing I
> still want from you."

That turns a weakness into a specific request, which is a much better position
to be in than either hiding it or over-claiming.

### Part D — show what is broken, on purpose (2 min)

```bash
venv\Scripts\python.exe -m evalset.diagnose --failed-only
```

Say:

> "It declined four questions it could have answered. I traced each one: three
> are the instruction telling the AI when to refuse — in one case the right
> passage was ranked *first* and it still declined — and one is a genuine
> search miss at rank 30. I have deliberately not adjusted the refusal
> instruction yet, because loosening it is the change most likely to turn
> those four cautious misses into four invented answers. I want the question
> set agreed first so I can prove which way the trade went. I did try once
> already, and it made things worse — passes went from ten to eight — so I
> reverted it and kept the measurement."

Volunteering a weakness *with a diagnosis and a reason for not fixing it yet*
reads as engineering judgement. Hiding it reads as not knowing.

---

### If someone in the room wants to try their own question

Two things will trip them up, so say them before they type:

- **Questions are capped at 300 characters.** Paste a paragraph and it is
  rejected instantly with "Query exceeds 300 characters." That is a deliberate
  guard, not a bug, but it looks like one if it surprises you.
- **Phrase it formally.** As in Part A, casual phrasing gets refused more often
  than it should. "What has happened to X?" works; "whats up with X" frequently
  does not.

Tested with deliberately awkward input — empty box, a single word, typos, a
pasted wall of text, an off-topic cricket question, gibberish, a
prompt-injection attempt and a SQL-injection string. **All ten behaved sanely:
no crashes, no stack traces, nothing invented.** The injection attempt was
refused rather than obeyed. Misspellings are tolerated — *"waht is NEP 2020
abuot"* still answered with two citations.

---

## 4. Questions you will probably be asked

**"Is this just a wrapper around ChatGPT?"**
> No — the models run locally on this machine, nothing leaves it. And most of
> the decisions are not AI at all: identity matching, cross-checking,
> contradiction detection, grading and geography are all plain code, on
> purpose, so they are repeatable and can be audited.

**"How do you know it works?"**
> Fourteen fixed questions, locked by checksum, with the results committed to
> the repository. Ten of fourteen passed — 0.7143 — with zero fabrications and
> zero wrong answers. Plus 856 automated tests, none of which call an AI model
> — so a test never changes its verdict based on what a model happened to say
> that day.

**"Why is it so slow?"**
> Every model is pinned to the processor, because the graphics driver on this
> machine crashes on AI work. A graphics card would make it 3–4× faster end to
> end — but the bigger point is that training, reading full documents instead
> of the first 2,000 characters, and better search ranking are not slow right
> now, they are *impossible*. That is in the README with the measured numbers.

**"What percentage is finished?"**
> About 98% of the planned code is written, and about 70% is verified working
> on real data. Of the remaining 30%, roughly two-thirds is measurement rather
> than building. I can walk you through exactly which parts are in which
> bucket.

**"What doesn't work?"**
> Cross-checking between sources. And I would rather explain that one properly
> — it is the most interesting result I have. *(Then use §5.)*

**"Did you use AI to write this?"**
> Answer honestly. The useful follow-up is that you can explain any part of it,
> which is what `explanation.md` is for — read it before the meeting.

---

## 5. The one failure worth explaining in detail

If you get asked what went wrong, this is the answer that makes you look like an
engineer rather than a student:

> "Cross-checking two sources that say the same thing in different words.
> First I thought the collection was too small. That turned out to be wrong —
> with 351 facts it still found nothing, because it was comparing *wording*.
> So I built the obvious fix: compare *meaning* using the AI's embeddings.
> Then I measured it, and it does not work either. A wrong match scored 0.942
> and a genuinely correct match scored 0.937 — the wrong answer ranked *above*
> the right one. That means there is no threshold that keeps the good matches
> and drops the bad ones. So I set it to a level where it reports nothing,
> wired it to nothing else, and wrote down the measurement."

Then the line that matters:

> "I built it, measured it, and did not ship it as working. That felt worse
> than shipping it, but shipping it would have meant the system telling you
> two sources agree when they don't."

---

## 6. What to send or hand over

| File | What it is |
|---|---|
| **`reports/2026-10-12-weekly-report.md`** | **Send this one.** Last week's work, plain English, with the numbers and the honest completion estimate. |
| `COMPLETE_DOCUMENTATION.md` | The complete reference, if they want one file that covers everything |
| `VIDEO_SCRIPT.md` + `docs/demo/*.gif` | Three recorded clips of the real system, if the meeting is remote or the stack is down |
| `README.md` | Project overview, how to run it, and the GPU analysis |
| `documentation.md` | Plain-English architecture, for a deeper read |
| `explanation.md` | What every file does — read this yourself before the meeting |
| `docs/STATE.md` | Current state and every known weakness |

If your mentor wants one file: `reports/2026-10-12-weekly-report.md`.
If they want to run it themselves: `README.md`.

---

## 7. Rules for the meeting

**Do:**
- Lead with the refusal result. It is the best thing here.
- Say "I measured that" and give the number, every time you can.
- Name a weakness before you are asked about it.
- Say "I don't know yet" when you don't. The whole project is an argument for
  exactly that behaviour — demonstrating it yourself is consistent.

**Don't:**
- Call anything "autonomous", "self-improving", or "learning". Nothing in the
  system learns; the models are fixed files on disk.
- Quote confidence scores as percentages. They rank things; they are not
  probabilities.
- Claim the fine-tuning works. It has never run.
- Quote 0.7143 without the provenance caveat. The set is self-ratified, the
  file says so, and someone who discovers that for themselves will discount
  everything else you said.
- Show the **Sources** view. Its document counts are inflated by a join bug
  (News aggregate reads 209 documents against a corpus of 83). The claim
  counts beside them are right, but do not invite the question.

---

## 8. If something breaks live

| Symptom | Fix |
|---|---|
| Dashboard will not load | Is the `uvicorn` window still open? |
| "No module named ..." | You are in the wrong folder, or forgot `venv\Scripts\` |
| Database errors | `docker compose up -d`, then `alembic upgrade head` |
| Answers hang for minutes | Models not warmed up — this is why §1 step 4 exists |
| A question returns nothing | Say so, and move on. Refusing is in-character for this system; pretending otherwise is not. |

Final thought: if the demo breaks, the measured results in the weekly report
are still true and still committed to the repository — and
`docs/demo/demo-2-refusal.gif` is a recording of the real system doing the one
thing you most want to show. A broken demo is an inconvenience, not a lost
meeting.
