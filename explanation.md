# Project Explanation — From Your Question to the Final Brief

A plain-language tour of the whole system. Read it top to bottom and you can
explain the entire architecture: what each file does, what it hands to the next
file, and how the LLM produces the final answer.

---

## 1. What this project is, in one line

You type a question in plain English. The system works out what you really mean,
pulls **fresh** news for it from the web, and writes a structured intelligence
brief — including what is likely to happen next.

It is **not** a summariser. It understands intent, retrieves, reasons, and
synthesises.

---

## 2. The one big idea (say this first)

The system is split into two halves, and keeping them separate is the whole
design:

- **Deterministic half** — plain Python. Fetches and cleans data. Same input
  always gives the same output. No "thinking".
- **Cognitive half** — a **local** LLM (llama3, run through Ollama on this
  machine). Understands the request, researches, and writes the brief. This is
  the part that interprets and adapts. Hosted Sarvam stays available as an
  automatic fallback, but the default now spends **zero API tokens** (see §13).

Why it matters: an ordinary data pipeline runs fixed functions and **cannot
decide to dig deeper or change course**. Real analysis does exactly that. So the
thinking half is built on **LangGraph** — a graph that can branch and loop —
while the data half stays simple and predictable.

---

## 3. The whole journey on one line

```
YOUR QUESTION
      │
      ▼
  api.py ───────────► the front door. It runs the four files below in order.
      │
      ├─► query_planner.py   turns your sentence into real search terms
      │
      ├─► pipeline.py        uses those terms to fetch + clean fresh news
      │
      ├─► engine.py          the LLM reads each article and writes the brief
      │
      ▼
  FINAL BRIEF  ───────► shown live on the web page (static/), one source at a time
```

`schema.py` sits underneath all of them — it defines the **shapes** of the data
each file passes to the next (a search plan, an article, research notes).

---

## 4. The hand-off table — who receives what, and passes what on

This is the most important table. Read it as a relay race: each file takes a
baton in, and passes a new baton out.

| # | File | Receives (baton in) | Does | Passes on (baton out) |
|---|------|---------------------|------|-----------------------|
| — | **`static/` (web page)** | your click | Sends your question over HTTP | The raw question → `api.py` |
| 0 | **`api.py`** | the raw question | The conductor. Checks the question is valid, then calls the next files in order and streams results back | Calls each file below |
| 1 | **`query_planner.py`** | the raw question | Asks the LLM: *what should we actually search for?* Turns messy prose into 1–3 clean search terms + intent + a "is this a forecast?" flag | A **SearchPlan** → back to `api.py` |
| 2 | **`pipeline.py`** | the search terms | Fetches fresh news for those terms from Google News + NewsAPI, removes duplicates, cleans the text | A list of clean **Articles** → back to `api.py` |
| 3 | **`engine.py`** (research node) | one article + your question | LLM reads between the lines of the article | Structured **ResearchNotes** (trends, institutions, links) |
| 4 | **`engine.py`** (analysis node) | the article + those notes | LLM writes the final brief: what happened, why it matters, what's next | The **final brief text** → back to `api.py` |
| — | **`api.py` → `static/`** | the finished brief | Sends each brief to the page the moment it's ready | The brief you read on screen |

`main.py` is a bonus: it runs the exact same steps 0→4 in the terminal instead
of the browser. Same engine, different front door.

---

## 5. Follow one real request (start to finish)

Request: **"CJP protest in India and the next steps of protestors and government."**

1. **`static/app.js`** sends that sentence to **`api.py`**.
2. **`api.py`** hands it to **`query_planner.py`**, which asks the LLM and gets
   back: search terms `["CJP protest India", "protestors government India"]`,
   intent = *"the likely next steps for protestors and government"*, and
   `is_forecast = true`. *(The old version skipped this and searched the whole
   messy sentence — which is why it failed.)*
3. **`api.py`** passes those terms to **`pipeline.py`**, which searches Google
   News and returns **today's** articles (BBC, The Hindu, Reuters), cleaned and
   de-duplicated.
4. For each article, **`api.py`** calls **`engine.py`**:
   - the **research node** reads the article and extracts structured notes;
   - the **analysis node** takes those notes and writes the brief — and because
     step 1 flagged `is_forecast`, the brief explicitly covers *likely next
     steps*.
5. **`api.py`** sends each finished brief back to the page as it completes
   (about 10–15 seconds each), so nothing freezes.

That is the entire system.

---

## 6. The diagram

```mermaid
flowchart TD
    U["Your question (plain English)"]
    U --> API

    API["api.py — front door + guardrails"]

    API -->|"1. raw question"| QP["query_planner.py<br/>(understand → search terms)"]
    QP -->|"SearchPlan"| API

    API -->|"2. search terms"| PIPE["pipeline.py<br/>(fetch + clean fresh news)"]
    PIPE -->|"clean Articles"| API

    API -->|"3. article + question"| ENG["engine.py<br/>LangGraph: research → analysis"]
    ENG -->|"final brief"| API

    API -->|"live, per source"| UI["static/ — the web page"]

    SCH["schema.py — the data shapes everyone shares"]
    SCH -.-> QP
    SCH -.-> PIPE
    SCH -.-> ENG
```

---

## 7. Why LangGraph (and not a normal pipeline)

A normal pipeline is a straight line of fixed steps. LangGraph lets the thinking
half be a **graph** — today it's `research → analysis`, but it is deliberately
built so a step can later **loop back** (e.g. the analyst asking the researcher a
follow-up question) or **branch** (investigate one entity deeper). That branching,
stateful control is what turns this from a script into an agent, and it's the
foundation for a fuller multi-agent system.

---

## 8. How to run it

```powershell
cd intel_engine
.\venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**. (Or `.\run_demo.ps1` to launch and open the
browser in one step.) The auto-generated API page is at **/docs**.

---

## 9. The model — now local by default (this is done, not just planned)

**Today (updated):** the thinking half runs on a **local model — `llama3` (8B)
served by Ollama** on this machine. No API key, no tokens, works offline. Hosted
**Sarvam** (`sarvam-30b`) is kept as an automatic fallback and as the fast/high-
quality option for the final brief. The switch between local and hosted is a
one-line change in `.env` — the engine never learns the difference. Full detail
of how this was wired is in **§13**.

**The remaining plan** is to **fine-tune** a local open-weights model on our own
collected data (now being saved by the new dataset layer, §13) — so the system
not only runs air-gapped but adapts to our domain.

**Approach, in order:**
1. **Keep the API for now** — the fast path that proves the system works.
2. **Collect data** — save the good runs to a file, building a training set from
   real use.
3. **Fine-tune on a cloud GPU** — a 30B model is trained with LoRA (a lightweight
   method) on a rented GPU, because fine-tuning needs ~24 GB+ of GPU memory. The
   laptop stays the development and orchestration machine.
4. **Serve it locally / on-prem** — point the engine at the local model server.

**The key strength:** none of this needs a code rewrite. The engine picks its
model from one setting (`SARVAM_BASE_URL` in `.env`), so switching from hosted →
local → fine-tuned is a **one-line configuration change**. *(Full detail and
hardware notes are in `local_model.md`.)*

---

## 10. What I'd propose next (where this can go)

Concrete next steps, roughly easiest → most ambitious:

1. **Read full articles, not just headlines.** Right now the LLM reasons over a
   headline + short snippet. Adding a full-text fetch in `pipeline.py` would make
   every brief much deeper — the single biggest quality jump available.
2. **Add a social-media source.** The pipeline is built so a new source (X /
   Reddit) drops into `pipeline.py` without touching anything else — this gives
   the "faster than news" signal the brief currently lacks.
3. **Add a self-checking loop (the agent step).** Let the analysis node send a
   follow-up question back to the research node when something is unclear. This
   is the first real use of LangGraph's looping ability, and the step that turns
   the pipeline into a genuine multi-agent system.
4. **Collect runs to a file for fine-tuning.** Save each good run so we
   accumulate a training set — the "output as a file" idea — feeding step 9's
   fine-tuning plan.
5. **Go local + fine-tuned.** Serve `sarvam-30b` on-prem and fine-tune it on the
   collected data, so the engine adapts to our domain and runs fully air-gapped.

---

## 11. What it does not do yet (honest limits)

- **Local reasoning is slow on this laptop.** The machine's GPU runner is broken
  (a driver/CUDA issue), so the local model runs on **CPU** — correct, but ~1–3
  minutes per source. Fixing the GPU, or flipping the brief to hosted Sarvam, is
  a one-line change (see §13). ✅ *Full-article reading (headlines→full text) is
  now done — see §13.*
- **Retrieval relevance is still keyword-level.** Full text is fetched, but the
  engine can still pick a loosely-related article; a relevance gate is future work.
- **Fresh *news*, not live social media yet.** The design lets a social source
  drop in later without touching anything else (proposal #2).
- **One-shot for now.** The next architectural step is the self-checking loop
  (proposal #3) — the direction toward a fuller multi-agent system.

---

## 12. Proposed next stage — the upgrade roadmap

This is the section to walk through when proposing where the project goes next.
Section 10 lists individual ideas; this one frames them as a **staged roadmap**
and, for each item, says **what it proves** — because that is really what is
being evaluated.

**The one-line pitch:** today the engine is a **straight-line relay** —
understand → fetch → research → analyse, once per article. Every upgrade below
moves it toward what the LangGraph design was *built for* but doesn't yet do: a
**cyclic, self-correcting agent that reasons across all sources together**,
instead of one article at a time. That shift — from *script* to *agent* — is the
whole story.

### Stage A — Become an agent (highest impact, uses LangGraph properly)

1. **Close the loop with a self-critique step.** Add a *critic* node after the
   analysis node that grades the brief ("is every claim backed by a source?")
   and, if it fails, **routes back** to research with feedback. This is the first
   real use of LangGraph's **cycles and branching** — the exact reason LangGraph
   was chosen over a plain script — and it directly attacks the credibility gap.
   *Proves: genuine agentic orchestration, not just chaining LLM calls.*
2. **Synthesise across sources, not one brief per article.** Today each article
   gets its own isolated brief. Add a final *synthesis* node that takes **all**
   the per-article notes and writes **one consolidated brief** — corroborated
   facts, contradictions between sources, and the forecast the user asked for.
   *Proves: the engine reasons over a whole corpus — the real analyst value.*
3. **Ground every claim with a citation.** Make the final brief tag each claim
   with the source it came from, e.g. `[Source 2]`. Cheap to add; it's the line
   between a demo and something someone would actually trust.
   *Proves: traceability and grounding are taken seriously.*

### Stage B — Make it deeper and more robust

4. **Read full articles, not just headlines** (from §10). Fetch the real article
   body before analysis — the single biggest quality jump available.
5. **Retry-on-empty for structured notes.** We already hit the case where the
   model returns no structured notes and the run had to degrade. Upgrade the
   guard to **retry once with a stricter prompt, then degrade** — turning a known
   failure mode into a demonstrated fix.
   *Proves: the known weak spot is handled, not hidden.*
6. **Persist every run to a file / small database.** Save query, sources, brief
   and timings. This gives trend-over-time, and — more importantly — becomes the
   **training set** for the local fine-tuned model (feeds §9 and §10.4).

### Stage C — The vision (sovereignty + measurability)

7. **Go local + fine-tuned `sarvam-30b`** (from §9). Serve the open-weights model
   on-prem and LoRA fine-tune it on the collected runs, so the whole pipeline runs
   **air-gapped** with nothing leaving the premises — a one-line config change.
8. **Add a second class of source** (e.g. an official feed or social signal). One
   more `_fetch_*` method proves the source pattern and the dedup layer scale.

### Suggested sequence to propose

| Phase | Ship | The message |
|-------|------|-------------|
| **Next milestone** | #1 critic loop + #2 synthesis | "It now self-corrects and reasons across all sources." |
| **Then** | #3 citations + #4 full-text + #5 retry | "It's grounded, traceable, and robust to failures." |
| **Vision** | #6 collect runs + #7 local model | "It becomes measurable and fully sovereign." |

**My recommendation:** propose **#1 and #2 as the immediate next milestone.**
They change the *category* of the system (script → agent), they are the most
visible in a live demo, and #1 is what finally justifies the LangGraph choice.

---

## 13. Local-first upgrade — what changed, and how to run it

This section records the mentor-directed shift from "an API-calling app" toward a
**local-first, dataset-centric** engine. Three milestones landed.

### 13.1 Local models, chosen per task (Milestone 1)
The engine no longer calls one hosted model for everything. `engine.py` now picks
a model **per role**, via `get_llm(role)`:

| Role | What it does | Model (default) | Cost |
|------|--------------|-----------------|------|
| **extractor** | query planning + research-note extraction (the frequent, cheap calls) | local `llama3` (Ollama) | free |
| **reasoner** | the final strategic brief | local `llama3`, **auto-fallback to hosted Sarvam** if the local call fails | free |

- **Why Ollama:** it's a separate local process we talk to over an
  OpenAI-compatible HTTP endpoint. So the *same* `ChatOpenAI` code path serves
  local Ollama, hosted Sarvam, or a future fine-tuned model — only the `base_url`
  and model name change. No new Python dependency (important — this machine's
  Smart App Control blocks compiled wheels).
- **Structured output** switched from tool-calling to `method="json_schema"`,
  which small local models follow far more reliably (tool-calling returned empty
  results on them).
- **CPU-pinned model.** This laptop's GPU runner crashes (`CUDA error: device
  kernel image is invalid`), so we run a CPU-pinned variant, `llama3-cpu`, created
  once with `ollama create llama3-cpu -f Modelfile` where the Modelfile is
  `FROM llama3:latest` + `PARAMETER num_gpu 0` + `PARAMETER num_thread 8`.

**How to switch model strategy (one line in `.env`, no code change):**
```
# Fully local (default): free, ~1–3 min/source on CPU
REASONER_PROVIDER=ollama    REASONER_MODEL=llama3-cpu
# Fast demo / top quality: keep extraction local & free, put the brief on Sarvam
REASONER_PROVIDER=sarvam    REASONER_MODEL=sarvam-30b
```

### 13.2 Full-text retrieval (Milestone 2)
`pipeline.py` now fetches the **real article body**, not just the RSS headline +
snippet: for the handful of selected articles it downloads the page, keeps the
readable `<p>` paragraphs, and caps the text (`FULLTEXT_CHARS`, default 2000).
Best-effort — if a page can't be fetched it keeps the snippet, so retrieval never
fails. Set `FETCH_FULLTEXT=0` to skip it for a faster demo.

### 13.3 The dataset layer + provenance (Milestone 3)
New `store.py` (stdlib `sqlite3`, no dependency) persists everything to
`intel_engine/data/engine.db` (gitignored):
- **`documents`** — every fetched article (source, url, title, timestamps, text).
- **`findings`** — every analysed source: the structured notes + the brief,
  linked to its document by **`doc_id`**. That link is the **provenance** — a
  brief can be traced back to the exact source it came from.

This is the seed of the fine-tuning dataset (§9): the good runs now accumulate
instead of vanishing into a prompt. `GET /api/health` reports the running counts
(`"dataset": {"documents": N, "findings": N}`). There's also a small **offline
fallback**: if no live articles come back, the engine reuses recently stored ones.

### 13.4 How to run (unchanged command, now local)
```powershell
# 1. make sure the local model server is up and the models exist
ollama serve            # (usually already running)
ollama pull llama3      # once
# 2. start the engine exactly as before
cd intel_engine
.\venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000. `GET /api/health` now shows the local models and the
dataset size.

### 13.5 Structured brief + visual dashboard (Milestone 4) — done (v0.6)
The console now shows the engine's core principle **visually**: every result card
is split into two clearly separated regions, so the reader never confuses what a
source *supports* from what the model *inferred*.

- **"From the source" (grounded facts)** — the extractor's `ResearchNotes`
  (trends, institutions, hidden relationships, policy), styled in the cyan
  data accent, with the origin link. This is what the article actually supports.
- **"Engine synthesis" (model interpretation)** — the reasoner's brief, styled in
  the magenta cognition accent and explicitly labelled as interpretation.
- **Uncertainty note** — one honest sentence, added as a single new field on the
  extractor's existing `json_schema` call (no extra LLM call, no new failure
  surface), shown as an amber caveat between the two regions.
- **Source timeline** — a zero-dependency inline-SVG strip placing every analysed
  source on one horizontal axis by publish date; sources with an unreadable date
  cluster in a right-hand band so they never collide with dated ones. Click a
  node to jump to its card.

Why this design (not a second structured LLM call): the facts/synthesis boundary
already exists in the pipeline (extractor = facts, reasoner = synthesis), so the
dashboard simply *shows* that boundary. It adds no new model failure mode — which
matters on a small local model — and keeps the fine-tuning dataset clean. The
console also got a polish pass: one shared inset-accent language, themed browser
surfaces (scrollbar, selection, focus, caret), and `prefers-reduced-motion`
support. Design spec: `docs/superpowers/specs/2026-08-30-structured-brief-dashboard-design.md`.

---

*Deeper technical version of this document: `architecture.md`. Model/hardware
plan: `local_model.md`.*
