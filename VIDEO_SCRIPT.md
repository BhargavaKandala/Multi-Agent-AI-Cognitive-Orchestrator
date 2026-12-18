    # Video Demo — clips, script and timings

Three recorded clips of the **real running system**, plus the voiceover to say
over each one. Nothing here is a mock-up: every frame is Chrome pointed at
`http://127.0.0.1:8000` with PostgreSQL and the CPU-pinned Ollama models
behind it, recorded on 2026-12-08.

| Clip | File | Playback | What it shows |
|---|---|---|---|
| 1 | [`docs/demo/demo-1-ask.gif`](docs/demo/demo-1-ask.gif) | ~18 s | a question answered from the archive, with a checked citation |
| 2 | [`docs/demo/demo-2-refusal.gif`](docs/demo/demo-2-refusal.gif) | ~17 s | a question the archive cannot support, declined |
| 3 | [`docs/demo/demo-3-dashboard.gif`](docs/demo/demo-3-dashboard.gif) | ~24 s | corpus, claims, entities and regions |

**Run them in the order 2 → 1 → 3 if you only have two minutes.** Clip 2 is the
strongest thing in the project and it should not be the last thing anyone sees.

### Clip 2 — the refusal

![The system declining a question the archive cannot support](docs/demo/demo-2-refusal.gif)

### Clip 1 — answering, with the citation checked

![The system answering from the archive with a validated citation](docs/demo/demo-1-ask.gif)

### Clip 3 — the archive behind the answers

![The dashboard: corpus overview, claims, entities and regions](docs/demo/demo-3-dashboard.gif)

---

## Two honesty notes, stated before anything else

**The waits are time-lapsed.** The models run on the processor, so a question
takes tens of seconds. The clips sample that wait at roughly one frame every
three seconds rather than playing it out. **The elapsed time the system itself
reports is left on screen in every clip** — the `43.2s` and `14.2s` you see are
real, measured, and not edited. If you are asked whether the demo is sped up,
the answer is yes, the waiting is, and the number on screen is the truth.

**Answer timing varies a lot between runs, and so does the citation count.**
The same question measured 64.9 s on a cold model and 14.2 s once warm, and
returned 2 citations on one run and 1 on another. Do not promise a number
before you press the button. See [Known variance](#known-variance).

---

## Clip 2 — the refusal *(lead with this)*

**File:** `docs/demo/demo-2-refusal.gif` · **~17 s** · real elapsed time on
screen: **43.2 s**

**Question typed:** *Which private universities had their accreditation revoked
in 2025?*

| Time | On screen | Say |
|---|---|---|
| 0–3 s | The Ask view, empty box | "This asks questions of the archive only. Nothing here goes out to the web." |
| 3–7 s | The question types in | "I'm asking something the archive genuinely does not cover." |
| 7–10 s | Loading state | "It still does the full retrieval — six passages, read properly." |
| 10–17 s | **Declined · 43.2 s · 6 passages read** | "It declined. And look at how that is rendered — neutral grey, under the heading *Declined*, as a **result**. Not a red error. Refusing is the correct outcome here, so it should not look like a failure." |

Then stop talking for a second, and add:

> "A confident answer here would have named real universities that did nothing
> wrong. Of the fourteen questions in the frozen evaluation set, four are
> written so that the right answer is 'I don't know'. It got all four right,
> invented nothing, and got nothing wrong."

**If you say only one thing in the whole demo, say that.**

---

## Clip 1 — answering, with the citation checked

**File:** `docs/demo/demo-1-ask.gif` · **~18 s** · real elapsed time on screen:
**14.2 s** (warm; the same question took 64.9 s cold)

**Question typed:** *What has happened to the UGC equity regulations?*

| Time | On screen | Say |
|---|---|---|
| 0–4 s | The question types in | "Same box, but now something the archive does hold." |
| 4–8 s | Loading | — |
| 8–12 s | **Answer · 14.2 s · 1 citation · 6 passages read** | "The Centre has told the Supreme Court it is reconsidering the UGC 2026 equity regulations. That is correct, and it is sourced." |
| 12–18 s | The citation list | "That citation number is **checked against the passages the model was actually given**. If the model writes `[7]` when it was handed six passages, that is a fabricated citation — the system catches it and reports it, rather than rendering it as though it resolved." |

> **Use the question exactly as written.** This is reproducible, not fussiness:
> the formal phrasing answers, while *"hey so whats going on with the ugc equity
> rules"* is frequently declined even though retrieval hands the model the same
> six passages. That is the known over-refusal weakness — see
> `evalset.diagnose`. Improvising the wording live may get you a refusal in the
> middle of the clip meant to show an answer.

---

## Clip 3 — the archive behind the answers

**File:** `docs/demo/demo-3-dashboard.gif` · **~24 s** · four views

| Section | On screen | Say |
|---|---|---|
| Overview | 83 documents · 365 claims · 163 entities · 118 indexed chunks | "This is everything it has gathered. Every figure is a SQL aggregate, and every proportion ships with its denominator — '60% government sources' over five documents is true and useless." |
| Findings | claims, each with its document | "Every claim is tied to the document it came from. That is a `NOT NULL` column — there is no code path anywhere that can store a claim without saying where it came from." |
| Entities | 163 canonical actors | "Deciding that two spellings are the same organisation is **fixed code, not a model**. An archive whose idea of identity changes between runs is not an archive." |
| Regions | points from the gazetteer | "Coordinates come from a static lookup table, never from a model. Ask a model for a latitude and it returns a plausible number, which is wrong and confident." |

### What clip 3 deliberately does not show

**The Sources view is left out, because one of its numbers is wrong.**
`source_explorer()` counts `count(d.document_id)` across a join to `findings`,
so a document is counted once per claim it produced: the News aggregate row
reads **209 documents** against a corpus of 83. The claim counts in that same
view are right; the document counts are inflated. It is a one-word fix
(`count(DISTINCT d.document_id)`) that has not been made yet, and filming a
number you know to be wrong is not a demo, it is a liability. See
`intel_engine/analytics/queries.py:224`.

---

## Questions you will be asked, with the current numbers

**"How do you know it works?"**
> 856 automated checks across eleven suites, all passing, and **not one of them
> calls an AI model** — so a test never changes its verdict based on what a
> model happened to say that day. Plus fourteen frozen questions locked by
> checksum: 10 of 14 passed, 4 of 4 refusals correct, 0 fabrications, 0 wrong
> answers.

**"Is it just a wrapper around ChatGPT?"**
> The models run locally on this machine. And most of the decisions are not AI
> at all — identity matching, cross-checking, contradiction detection, grading
> and geography are all plain code, on purpose, so they are repeatable and can
> be audited. There is a configured hosted fallback for the writing step only,
> which fires if the local model raises; extraction never leaves the machine.

**"Why is it so slow?"**
> Every model is pinned to the processor, because the graphics driver on this
> machine crashes on AI work. A GPU would make it roughly 3–4× faster end to
> end — but the real argument is that fine-tuning, reranking and larger models
> are not slow right now, they are *impossible*.

**"What percentage is it at?"**
> 0.7143 on the frozen set. And be ready to add the caveat yourself before
> anyone asks: that set was ratified by the assistant on instruction, **not by
> independent human review**, and the file says so in its own `ratification`
> block.

**"What doesn't work?"**
> Cross-checking two sources that say the same thing in different words. I
> built the wording-based version, then built the meaning-based version, then
> measured it: a wrong match scored 0.942 against a correct match's 0.937 — the
> wrong answer ranked *above* the right one, so no threshold separates them. I
> set it to admit nothing, wired it to nothing, and wrote down the measurement.

---

## Known variance

Things that legitimately differ between runs. Know them so a difference on the
day does not read as a broken demo.

| | Recorded | Also seen |
|---|---|---|
| Answer time, UGC question | 14.2 s (warm) | 64.9 s (cold), 30–110 s generally |
| Citations, UGC question | 1 | 2, and 3 in earlier sessions |
| Refusal time | 43.2 s | 34–63 s across the evaluation set |

The first question of the day is always the slow one — the models have to load.
**Ask one throwaway question before anybody is watching.**

---

## Re-recording the clips

The recording is a script, not a manual screen capture, so it can be re-run
after the UI or the corpus changes.

```bash
# 1. the stack must be up and the models warm
docker compose up -d
cd intel_engine
venv\Scripts\python.exe -m alembic upgrade head
venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000

# 2. record (uses system Python — needs Pillow, websockets, requests)
cd docs/demo
python record_demo.py all        # or: 1 | 2 | 3
```

`record_demo.py` drives Chrome over the DevTools protocol using a **throwaway
profile in the temp directory**, so your own Chrome profile, history and logins
are never touched and never appear on camera. It asserts the outcome of each
question before encoding — if the system answers a question the scene says it
should decline, the run fails rather than quietly producing a misleading clip.

**MP4 instead of GIF:** not produced, because `ffmpeg` is not installed on this
machine. With ffmpeg available, `ffmpeg -i demo-1-ask.gif -movflags faststart
-pix_fmt yuv420p demo-1-ask.mp4` converts each clip.
