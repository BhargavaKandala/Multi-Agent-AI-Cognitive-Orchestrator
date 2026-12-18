# 6-Minute Technical Demo — Run of Show

For a **research mentor**: architecture rationale, the code that enforces it,
and the measurement. Denser than [`PRESENTING.md`](PRESENTING.md), which is the
10-minute non-specialist version.

**One live model call only** (the refusal, ~43 s). Everything else is code,
SQL, or sub-15-second commands, because a 6-minute slot cannot absorb two
CPU-bound inferences.

**Figures verified against the running stack on 2026-12-08.**

---

## Pre-flight — 15 minutes before, not optional

This machine dropped Docker three times and Ollama once in a single working
session, and Smart App Control intermittently blocks a compiled DLL on startup.
Check all three, in this order.

```bash
docker ps --filter "name=research_intel_db"      # expect: Up ... (healthy)
curl -s http://localhost:11434/api/tags          # expect: JSON listing *-cpu models
cd intel_engine
venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

| Symptom | Fix |
|---|---|
| `ImportError: DLL load failed while importing _uuid_utils: An Application Control policy has blocked this file` | **Just run it again.** The block is intermittent; the second attempt succeeded today. |
| `connection timeout expired` from psycopg | Docker daemon died. Restart Docker Desktop, `docker compose up -d`, wait for healthy. |
| `EmbeddingUnavailable ... not reachable at http://localhost:11434` | Ollama died. Relaunch the Ollama app, wait ~10 s. |
| Everything slow on the first question | Models cold. **Ask one throwaway question before anyone is watching** — 64.9 s cold vs 14.2 s warm, measured today. |

Then take a backup, because an unclean Docker stop already cost two documents
once: `venv\Scripts\python.exe -m backup`

---

## The run of show

| Time | Screen Action | Talking Points — the *why* | Expected Output |
|---|---|---|---|
| **0:00–0:45** | Open `README.md` and scroll to the **first Mermaid diagram** (the stage-coloured architecture flowchart, ~line 180). Point at the colour key. | • The colour is the argument: **grey = no model, amber = a model is called.** Only four stages are amber — understand the question, read an article, extract facts, write prose.<br>• Everything that must be *repeatable* is grey: identity matching, corroboration, contradiction detection, grading, geography.<br>• An archive whose idea of "these two spellings are the same organisation" changes between runs is not an archive, it is a pile of guesses.<br>• Cheap before expensive, measured: ~2.5 s to decide a document is worth reading, ~76 s to actually read it. | A flowchart with six stages. Visibly more grey than amber — that asymmetry is the whole design, and it is the thing to let them look at for a few seconds. |
| **0:45–1:45** | Browser → `http://127.0.0.1:8000` → **Ask the archive**. Type **exactly**: *Which private universities had their accreditation revoked in 2025?* Press Ask. Let the wait run. | • I am deliberately asking something the corpus does **not** contain.<br>• It still does the full retrieval — six passages, ranked, read.<br>• Watch how the refusal is *rendered*: neutral grey, heading **Declined**, styled as a **result**, not a red error. A refusal is a correct outcome, so it must not look like a failure.<br>• A confident answer here would have named real universities that did nothing wrong. That is the failure mode this system exists to prevent. | `Declined · ~43 s · 6 passages read`, then "Not supported by the archive". **~34–63 s of real wall-clock.** Do not fill the silence — let it land. |
| **1:45–2:35** | Editor → `intel_engine/retrieval/rag.py`. Show the module docstring (lines 12–16), then `validate()` at **line 169** and the `invalid_citations` field at **line 153**. | • The refusal you just saw is a *prompt* behaviour. This is the part that is **not** a prompt behaviour.<br>• Every citation the model emits is checked against the passages it was actually handed. `[7]` when six were supplied is fabricated.<br>• It is **reported in `invalid_citations`, never rendered as though it resolved** — fabricated provenance inside a system whose whole claim is traceability is worse than no provenance.<br>• This is enforced in code, not requested in a prompt, so it cannot be talked out of it. | ~25 lines of plain Python. Emphasise that there is no model call anywhere in this function. |
| **2:35–3:20** | Editor → `intel_engine/storage/models.py` **line 373**. Read the comment aloud. Then run in a terminal:<br>`docker exec research_intel_db psql -U research -d research_intel -c "select count(*) as claims, count(document_id) as with_a_source, count(*)-count(document_id) as orphans from findings;"` | • The comment says *"Provenance, mandatory. A finding with no document is not storable."*<br>• `nullable=False` — this is a **schema** constraint, not a convention. There is no code path, anywhere, that can write a claim without its source.<br>• That distinction matters for a research instrument: conventions drift under deadline, schemas do not.<br>• It was tested involuntarily — an unclean database kill lost two documents last week and **every one of the 365 claims still resolved to a real document.** | `claims 365 \| with_a_source 365 \| orphans 0`. One SQL row that substantiates the central claim of the project. |
| **3:20–4:05** | Editor → `intel_engine/admission.py`, show the docstring (lines 1–33). Then `intel_engine/agents/scoring.py` line 3 and `score()` at **line 198**. | • `admission.py` exists because the *same* defect shipped three times: `/api/run` had a gate and `ingest.py` had none (26% of the corpus went off-domain); then the reverse, and 11 documents of minified JavaScript were stored as article text; then a drifted copy of the prose test silently rejected every Hindi, Gujarati and Bengali document — the primary sources this project is built on.<br>• The lesson was not "add another guard", it was **"there was no single place a document had to pass through"**. One gate now, so a new write path that forgets is a visible omission rather than a silent gap.<br>• `scoring.py` grades every run and **calls no model** — a score produced by asking a model "how good was that?" is just another generated paragraph, and a chart built on one plots noise.<br>• The grader measures *how well-sourced* an answer is, **not whether it is true**. A confidently wrong claim with a real citation scores well, and I would rather say that than imply otherwise. | Two docstrings that read as incident reports. This is the slide where the architecture stops looking arbitrary. |
| **4:05–5:05** | Terminal, from `intel_engine/`:<br>`venv\Scripts\python.exe -m evalset.run --check`<br>then<br>`venv\Scripts\python.exe -m evalset.diagnose --failed-only` | • 14 questions frozen behind a **content fingerprint** — a question edited after seeing it fail changes the hash and invalidates every recorded result. I cannot quietly move the goalposts.<br>• Score is **0.7143**, 10 of 14, with **0 fabrications and 0 wrong answers**; 4 of 4 refusal questions correct. Every failure is the system being too cautious, never wrong.<br>• `diagnose` attributes each failure: **3 are the refusal prompt, 1 is retrieval.** In two cases the supporting passage ranked **#1 or #2** and the model declined anyway.<br>• I have **not** tuned the refusal instruction. I tried once and reverted it on evidence — passes went 10 → 8, uncited answers 1 → 4. Loosening it is the change most likely to convert cautious misses into fabrications, and 0 fabrications is the result I would be risking. | `--check`: fingerprint `sha256:285e4620…`, "14 (4 of them must be declined)", ratified 14 of 14. **~3 s.**<br>`diagnose`: four lines reading `prompt #2`, `prompt #1`, `retrieval #30`, `prompt #2`, then `prompt=3 retrieval=1`. **~11 s.** |
| **5:05–5:40** | Browser or curl: `GET /api/intelligence/semantic-corroboration` — show `calibration.status`. | • The honest headline: **cross-checking two sources that say the same thing in different words does not work**, and "the corpus is too small" turned out to be the wrong explanation.<br>• Wording-based matching finds nothing because it needs near-identical phrasing. So I built the obvious fix — compare *meaning* with the embedding model — and measured it.<br>• A wrong match scored **0.942** against a genuinely correct match's **0.937**. The wrong answer ranked *above* the right one. **That is non-separation, not miscalibration — no threshold fixes it.**<br>• So it ships admitting nothing, wired to nothing, with a test asserting that nothing downstream consumes it. I built it, measured it, and did not ship it as working. | `"status": "measured_negative"`, `pairs: 0`. An endpoint that reports its own negative result is the point — this is the slide that should earn the most credit. |
| **5:40–6:00** | Close on `docs/STATE.md` §6 ("The next action"). | • Two things block me and they are different kinds of blocked.<br>• **Judgement:** the evaluation set is marked ratified, but I ratified it myself on instruction — the file says so in its own `ratification` block. What I need from you is an independent read of whether each question is worth answering.<br>• **Hardware:** fine-tuning, full-document extraction and cross-encoder reranking are not slow on this machine, they are *impossible*. The harness is built and tested and has never run.<br>• Next engineering step is narrow and measurable: permit informal phrasing **without** permitting uncited partial answers — a change that either moves 0.7143 or does not. | A one-page resume point. End on the specific ask, not on a summary. |

---

## Questions to expect, with today's numbers

**"How do you know any of this works?"**
> 856 automated checks across eleven suites, all passing, and **not one calls a
> model** — so a test never changes its verdict based on what a model said that
> day. Plus the 14 frozen questions.

**"Is this a wrapper around an API?"**
> Models run locally through one Ollama daemon, all CPU-pinned. One honest
> qualification: the *reasoner* has a configured hosted fallback that fires only
> if the local call raises. Extraction, planning, embedding and vision never
> leave the machine.

**"Why is it so slow?"**
> Every model is pinned to the CPU because this machine's CUDA runner reports an
> invalid kernel image. A GPU is ~3–4× end to end — but the real argument is the
> four things that are currently impossible at any runtime.

**"Is 0.7143 good?"**
> I would not defend it as good. I would defend it as *measured*, and as having
> the right failure shape: every miss is a refusal, not an error.

---

## Two things deliberately not shown

**The Sources view.** Its document counts are inflated by a join fan-out —
`source_explorer()` counts `count(d.document_id)` across a join to `findings`,
so the News aggregate row reads **209 documents** against a corpus of 83. The
claim counts beside them are correct. One-word fix
(`count(DISTINCT d.document_id)`), not yet made. Showing a number you know to be
wrong is worse than skipping the view. See `intel_engine/analytics/queries.py:224`.

**A second live inference.** `/api/ask` on an answerable question takes 14–110 s
depending on model warmth. If asked to show one, play
[`docs/demo/demo-1-ask.gif`](docs/demo/demo-1-ask.gif) instead — a real
recording, 14.2 s, one validated citation, with the elapsed time the UI itself
reported left on screen.

---

## If the stack dies mid-demo

Say so plainly and switch to [`docs/demo/`](docs/demo/) — three recorded clips
of this same system, with [`VIDEO_SCRIPT.md`](VIDEO_SCRIPT.md) as the narration.
The measured results are committed to the repository either way. A broken demo
is an inconvenience, not a lost meeting.
