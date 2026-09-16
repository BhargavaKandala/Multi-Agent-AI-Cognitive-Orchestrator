# Demo Runbook — Autonomous Research Engine v1.0

**Purpose:** run the demo without surprises, and recover in seconds if something
breaks mid-room. Everything below has been rehearsed against the real system.

**Timing to plan around** (measured on this machine, not estimated):

| Sources | Wall clock | Notes |
|---------|-----------|-------|
| 1 | **~2 min** | no cross-source synthesis (needs 2+) |
| 2 | **~5–6 min** | full narrative, all four beats |
| 3 | **~7 min** | measured 429 s; richer gate panel and synthesis |

Roughly **2 min per source**, plus ~15 s to understand the request, ~25 s
retrieval, and ~70 s for the final consolidated brief. **2 sources is the right
choice for most slots** — it shows everything and halves the waiting.

Talk through beats 1–2 while sources 1–2 are still analysing; the console fills in
live, so there is no dead air if you narrate in order.

---

## 1. Pre-flight (do this ~10 minutes before)

Run in order. Each line should produce the stated result.

| # | Command | Expect |
|---|---------|--------|
| 1 | `ollama list` | `llama3-cpu`, `llama3.2-3b-cpu`, `moondream-cpu` all present |
| 2 | `ollama ps` | on a cold machine, empty. Entries are normal just after a run — each shows `100% CPU` and an `UNTIL` a few minutes out, and they unload on their own. Only worry if something sits there with no run in flight (see §4.1) |
| 3 | `cd intel_engine; .\run_demo.ps1` | server starts, no traceback |
| 4 | open `http://localhost:8000` | header dot is **green**, model name shown |
| 5 | expand **"Local model stack"** in the header | 4 roles: SLM · LLM · LLM · VLM |
| 6 | run one throwaway query, 1 source | completes green; **this warms the models** |

**Do not skip step 6.** The first run of the day pays a cold model-load tax. Burn
it on a query nobody is watching.

Have a **second browser tab already open** on the console. If a run goes wrong,
switching tabs and starting a fresh run is faster than debugging in front of people.

---

## 2. The demo narrative

The story is **"this is not a summariser"**. Four beats, each tied to something
visible on screen.

### Beat 1 — It understands the request, it isn't given keywords
Type a messy, natural question. Suggested:

> `India semiconductor mission progress and what happens next`

Point at the **Understood / Searching** panel. The engine turned prose into
concrete search terms itself, and flagged this as a *forecast* request. Nothing
here is hardcoded to a topic.

### Beat 2 — It refuses to analyse the wrong sources
Point at the **relevance gate** panel. Every retrieved candidate is scored against
the plan, and the engine says out loud which ones it will and will not reason over:

- **analysed** — cleared the bar
- **near match · analysed** — close enough to fill the requested count
- **on-topic · spare** — good, but beyond the count asked for
- **off-topic** — dropped before costing any model time

The honesty is the point: it shows its rejections, with scores.

### Beat 3 — Grounded fact vs model inference, and it reads the pictures
On each source card, three clearly separated regions:

- **From the source** (cyan) — facts extracted from the article
- **Read from the image** (blue) — what the **vision model** saw in the lead
  photo or chart. *This is the multimodal beat.* A second evidence channel that
  text-only retrieval throws away.
- **Engine synthesis** (magenta) — the model's interpretation, labelled as such

Also point at:
- the **uncertainty** note — the engine flagging what its own source leaves thin
- the **✓ self-checked** badge — a critic graded this brief against its source
  before you saw it, and would have sent it back to be rewritten

While the run is going, the **header's left rail fills** as a determinate progress
bar — useful if someone asks how long is left.

### Beat 3b — Who is corroborated (the evidence map)
Scroll to the **Evidence map**: a matrix of actors × sources. A filled cell means
that source named that actor; rows with two or more are **corroborated**, and sort
to the top. Click any filled cell to jump to the source that said it.

Say plainly what it is: **computed, not generated.** Every mark is derived from
entities already extracted from the articles — nothing is drawn by a model. If
asked why the engine doesn't *generate* imagery, see §3.

### Beat 4 — It answers the question as a whole
Scroll to the **Consolidated brief**. One answer across every source, with
**Bottom line / Key findings / Tensions or gaps / Outlook**.

Two things to land:
1. **Click a `[Source N]` citation chip** — it jumps to that source's card. Every
   claim is traceable to the article it came from.
2. **"Tensions or gaps"** — where the sources disagree, or what none of them
   establish. A per-source summary structurally cannot produce this section.

---

## 3. Questions to expect, and the honest answer

**"Is this just a wrapper around ChatGPT?"**
No — and nothing leaves the machine. Four local models, one per role: a 3B for
high-frequency extraction, an 8B for judgement, a 1.8B vision model for images.
The header panel lists them. Zero API cost by default.

**"Why is it slow?"**
It is doing 4–5 model passes per source on CPU, on purpose — the GPU on this
machine has a broken runner and the design routes around it. There is a one-line
switch (`REASONER_PROVIDER=sarvam`) that moves only the final brief to a hosted
model and drops cognition to seconds; the fully-local path is the sovereign default.

**"How do you know it isn't making things up?"**
Three separate mechanisms, all visible: facts are shown separately from inference;
a critic grades each brief against its source and loops it back on caught
fabrication; and every claim in the consolidated brief carries a source citation
you can click.

**"Has it ever been wrong?"**
Yes, and it is worth telling. The primary news source links through an aggregator
that resolves article URLs in JavaScript, so the engine was silently fetching the
aggregator's own page — half a megabyte of script — and accepting it as the
article body. It never errored; it just quietly reasoned over the wrong input.
That is exactly the failure the grounded-vs-inferred split exists to expose, and
it is now fixed in three layers (resolve the real link, reject non-prose, reject
"enable JavaScript" walls).

**"Can it generate diagrams or imagery of what it found?"**
It generates *computed* visuals — the timeline and the evidence map are both
derived from the run's own extracted data, so every mark traces to a source.
It deliberately does **not** generate synthetic imagery. The vision model reads
pictures; it cannot make them, and making them would need diffusion weights this
machine cannot run. The deeper reason is that a generated image is fabricated
content with no provenance — it would be the only thing on screen that could not
be cited, inside a system whose entire claim is that every statement is traceable.

**"Why not fine-tune it?"**
Deferred deliberately. It cannot be done on CPU, the dataset is still
accumulating, and parameterisation delivered the speed gains instead. It stays on
the roadmap for a rented GPU once the dataset is mature.

---

## 4. If something breaks

### 4.1 Everything is crawling / a run seems stuck
The known trap is orphaned inference pinning every core.

```
ollama ps          # is something still loaded from an abandoned run?
```
Restart the Ollama app, wait ~10s, reload the console. Models reload on first use.

A run can no longer hang silently: any unexpected failure ends the run with a red
status and a message saying what to do. If the console still spins, the *server*
is gone, not the run — check the terminal.

### 4.2 Red status: "Local model server is not reachable"
Ollama is not running. Start it, wait ~10s, click Run Engine again. No restart of
the web server is needed.

### 4.3 Red status: "The configured model is not installed"
A model name in `.env` does not match what is on the machine. `ollama list`, fix
the name, restart the server.

### 4.4 Red status: "No source could be analysed"
Every source failed for the same reason — the detail line names it. Almost always
4.2 above.

### 4.5 "A run is already in progress" (429)
Deliberate. The engine runs one at a time so a single run gets the whole CPU.
Wait for the current one, or restart the server to clear it.

### 4.6 No results / "No sources were analysed"
Nothing scored high enough. Broaden the wording or name the organisation or place
explicitly. If the network is down the engine falls back to sources already in its
local store, so it still has something to show.

### 4.7 Nothing loads at all
The server died. Restart `run_demo.ps1`. The in-memory run history is lost (by
design — it is a prototype store), but the SQLite dataset survives.

### 4.8 Last resort
`main.py` is a fully working CLI path and is the demo fallback if the browser
console misbehaves.

---

## 5. Post-demo

- `GET /api/health` shows the dataset growing (`documents`, `findings`) — every
  run adds to the corpus that a future fine-tune would train on.
- Leave the server running if there are follow-up questions; source cards and
  citations stay clickable.

---

*Companion documents: `reports/2026-09-15-weekly-report.md` (mentor-facing),
`COMPLETION_PLAN.md` (plan + status), `CONTEXT.md` (change log),
`PROJECT_DOCUMENTATION.md` (full reference).*
