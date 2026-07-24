# Project Walkthrough — How the Code Works

A plain-language tour of the whole system: what each file does, which file calls
which, and what happens when a request comes in. Read top to bottom and you can
explain the entire architecture end to end.

---

## 1. What this project is, in one line

You type a question in plain English; the system works out what you really mean,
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
- **Cognitive half** — the LLM (Sarvam). Understands the request, researches, and
  writes the brief. This is the part that interprets and adapts.

Why it matters: a normal data pipeline (MapReduce-style) runs fixed functions and
**cannot decide to dig deeper or change course**. Real analysis does exactly
that. So the thinking half is built on **LangGraph** — a graph that can branch and
loop — while the data half stays simple and predictable.

---

## 3. The five steps (the flow)

| Step | Half | What happens |
|------|------|--------------|
| **0 · Understand** | Cognitive | Read the plain-English request → work out intent + the best search terms |
| **1 · Retrieve** | Deterministic | Fetch fresh news for those terms (Google News + NewsAPI) |
| **2 · Preprocess** | Deterministic | Remove duplicates, clean the text |
| **3 · Research** | Cognitive | Read between the lines → structured notes (trends, institutions, links) |
| **4 · Analyse** | Cognitive | Write the brief: what happened, why it matters, what's next |

---

## 4. The diagram

```mermaid
flowchart TD
    U["Plain-English request<br/>'CJP protest in India and<br/>next steps of protestors & govt'"]
    U --> QP

    subgraph S0["Step 0 · UNDERSTAND (cognitive)"]
      QP["query_planner.py"]
    end

    QP -->|"search terms"| PIPE

    subgraph S12["Steps 1-2 · RETRIEVE + CLEAN (deterministic)"]
      PIPE["pipeline.py<br/>Google News + NewsAPI<br/>→ clean articles"]
    end

    PIPE -->|"articles + your question"| ENG

    subgraph S34["Steps 3-4 · RESEARCH + ANALYSE (cognitive)"]
      ENG["engine.py<br/>LangGraph: research → analysis"]
    end

    ENG --> OUT["Brief per source, shown live"]

    API["api.py — the front door<br/>(runs all of the above, guardrails)"]
    UI["static/ — the web page you see"]
    UI <--> API
    API -.runs.- QP
    API -.runs.- PIPE
    API -.runs.- ENG
```

ASCII version:

```
 you ─► api.py ─► query_planner.py ─► pipeline.py ─► engine.py ─► brief
                    (understand)       (fetch news)   (research +
                                                       analyse)
        ▲
        └── static/ web page talks to api.py over HTTP
```

---

## 5. The files — which one does what, and who calls whom

Everything lives in `intel_engine/`. **`api.py` is the conductor** — it calls the
others in order.

| File | Its one job | Who calls it |
|------|-------------|--------------|
| **`api.py`** | The front door (web server). Runs Step 0 → 1-2 → 3-4 in order, and every request passes its guardrail checks. | the web page / any client |
| **`query_planner.py`** | **Step 0.** Turns your plain-English request into real search terms + intent. | `api.py` |
| **`pipeline.py`** | **Steps 1-2.** Fetches fresh news for those terms and cleans it. | `api.py` |
| **`engine.py`** | **Steps 3-4.** The LangGraph "brain": research node → analysis node. Also chooses the model (`get_llm`). | `api.py` (and `query_planner` borrows its model) |
| **`schema.py`** | The shared data shapes everyone agrees on (a search plan, an article, research notes). | everyone |
| **`static/index.html`** | The page structure. | your browser |
| **`static/styles.css`** | How the page looks. | loaded by `index.html` |
| **`static/app.js`** | How the page behaves — sends the request, shows results live. | loaded by `index.html` |
| **`main.py`** | The same engine, but in the terminal instead of the browser (a backup way to run it). | you, from the command line |

**The call chain in words:** the web page (`app.js`) sends your question to
`api.py`. `api.py` asks `query_planner.py` what to search, hands those terms to
`pipeline.py` to fetch news, then runs each article through `engine.py` to produce
notes and a brief, sending each result back to the page the moment it is ready.

---

## 6. Follow one real request (the example that used to fail)

Request: **"CJP protest in India and the next steps of protestors and government."**

1. **Understand** — `query_planner.py` reads it and returns: intent = *"likely
   next steps for the protestors and government"*, marks it as a **forecast**, and
   distils it to search terms like `CJP protest India`, `protestors government
   India`. (The old version skipped this and searched the whole messy sentence —
   which is why it failed.)
2. **Retrieve** — `pipeline.py` searches Google News for those terms and gets
   **today's** articles (BBC, The Hindu, Reuters).
3. **Preprocess** — duplicates removed, text cleaned.
4. **Research** — `engine.py` reads each article and extracts structured notes.
5. **Analyse** — `engine.py` writes a brief that answers *what happened, why it
   matters, and the likely next steps* — because Step 0 flagged it as a forecast.

The page shows each source's brief as it finishes (about 10-15 seconds each), so
nothing freezes.

---

## 7. How to run it

```powershell
cd intel_engine
.\venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```
Open **http://127.0.0.1:8000**. (Or `.\run_demo.ps1` to launch and open the
browser in one step.) The auto-generated API page is at **/docs**.

---

## 8. The model, and the plan for a local 30B (future work)

**Today:** the thinking half runs on **Sarvam's hosted API** (`sarvam-30b`) — an
Indian, sovereign, OpenAI-compatible model. Fast and cheap (about ₹0.04 per run).

**The plan** is to move to a **local / on-prem `sarvam-30b`** (it is open-weights,
Apache-2.0) and eventually **fine-tune** it on our own data — so the whole system
can run air-gapped, with nothing leaving the premises.

**My approach, in order:**
1. **Keep the API for now** — it is the fast path and proves the whole system works.
2. **Collect data** — save the good runs to a file, building a training set from
   real use (this is the "output as a file" idea).
3. **Fine-tune on a cloud GPU** — a 30B model is trained with LoRA (a lightweight
   method) on a rented/cloud GPU. *This is deliberate:* fine-tuning a 30B needs
   ~24 GB+ of GPU memory, so it belongs on a proper GPU, not the laptop. The
   laptop stays the development and orchestration machine.
4. **Serve it locally / on-prem** — point the engine at the local model server.

**The key strength:** none of this needs a code rewrite. The engine already picks
its model from one setting (`SARVAM_BASE_URL` in `.env`), so switching from hosted
→ local → fine-tuned is a **one-line configuration change**. The architecture was
built for exactly this. *(Full detail and hardware notes are in `local_model.md`.)*

---

## 9. What it does not do yet (honest limits)

- **Reads headlines + snippets, not full articles.** Freshness and relevance are
  solved; reading the full article text is the next upgrade.
- **Fresh *news*, not live social media yet.** The design lets a social source
  drop in later without touching anything else.
- **One-shot for now.** The next architectural step is a self-checking loop where
  the analysis can send a follow-up question back to research — the direction
  toward a fuller multi-agent, conversational system.

---

*Deeper technical version of this document: `architecture.md`. Model/hardware
plan: `local_model.md`.*
