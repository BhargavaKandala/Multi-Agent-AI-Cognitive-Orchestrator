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
- **Cognitive half** — the LLM (Sarvam). Understands the request, researches,
  and writes the brief. This is the part that interprets and adapts.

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

## 9. The model, and the plan for a local 30B (future work)

**Today:** the thinking half runs on **Sarvam's hosted API** (`sarvam-30b`) — an
Indian, sovereign, OpenAI-compatible model. Fast and cheap (about ₹0.04 per run).

**The plan** is to move to a **local / on-prem `sarvam-30b`** (open-weights,
Apache-2.0) and eventually **fine-tune** it on our own data — so the whole system
can run air-gapped, with nothing leaving the premises.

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

- **Reads headlines + snippets, not full articles.** Freshness and relevance are
  solved; reading the full article text is the next upgrade (proposal #1).
- **Fresh *news*, not live social media yet.** The design lets a social source
  drop in later without touching anything else (proposal #2).
- **One-shot for now.** The next architectural step is the self-checking loop
  (proposal #3) — the direction toward a fuller multi-agent system.

---

*Deeper technical version of this document: `architecture.md`. Model/hardware
plan: `local_model.md`.*
