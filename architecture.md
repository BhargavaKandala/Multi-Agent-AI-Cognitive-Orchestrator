# Architecture — Autonomous Research Engine

A prompt-driven intelligence engine. It takes a **natural-language request**,
works out what is actually being asked, retrieves **fresh** news for it from
multiple sources, and produces a structured, forecast-aware intelligence brief.

This document is written **bottom-up**: foundations first, then the layers that
build on them, then the whole pipeline and where it is going next.

---

## 1. The one design idea everything follows from

The system draws a hard line between two kinds of work:

| Deterministic layer | Cognitive layer |
|---------------------|-----------------|
| Plain Python, no "thinking" | LLM reasoning (Sarvam today) |
| Retrieval, cleaning, dedup, structuring | Understanding intent, research, synthesis |
| Same input → same output | Interprets, adapts, forecasts |
| `pipeline.py`, `schema.py` | `query_planner.py`, `engine.py` |

**Why this matters (the concept we defend):** a MapReduce pipeline applies
*static* functions to data in parallel — it cannot decide to investigate
something further or change course based on what it reads. Intelligence work
does exactly that: it interprets, routes, and reconsiders. So the cognitive
layer is built on **LangGraph** — a shared-state execution graph that can branch
and loop — while the deterministic layer stays dumb and predictable. Keeping the
two apart is what makes the system explainable *and* extensible.

---

## 2. Components, bottom-up

Each unit has one job, a clear interface, and known dependencies.

### 2.1 `schema.py` — the shared contracts (foundation)
Pydantic/TypedDict types every other layer speaks in. Nothing here is tied to a
subject — the engine is domain-agnostic.
- `SearchPlan` — output of query understanding: `search_queries`, `intent`,
  `is_forecast`, `topic`.
- `ProcessedArticle` — a cleaned, deduplicated source item.
- `ResearchNotes` — the structured research output (trends, institutions,
  policy implications, hidden relationships).
- `EngineState` — the state carried through the cognitive graph. Includes
  `user_query`, so every node stays anchored to what was actually asked.

### 2.2 `pipeline.py` — deterministic retrieval (Steps 1–2)
Takes **concrete search strings** and returns fresh `ProcessedArticle`s. It never
sees the user's prose — that keeps the boundary clean.
- **Google News RSS** (primary) — free, no API key, near-real-time, matches any
  query. Parsed with the standard-library XML parser, so no new dependency.
- **NewsAPI** (secondary) — used only if `NEWS_API_KEY` is set; sorted newest-first.
- Merges both, deduplicates by URL and normalized title.
- Depends on: `requests`, `schema.ProcessedArticle`.

### 2.3 `query_planner.py` — cognitive query understanding (Step 0)
The front door of the cognitive layer. `plan_search(prompt) → SearchPlan` uses
the LLM to turn a request like *"CJP protest in India and next steps of
protestors and government"* into optimized search terms plus intent. Degrades
gracefully to the raw prompt if the model call fails.
- Depends on: `engine.llm` (the configured provider), `schema.SearchPlan`.

### 2.4 `engine.py` — cognitive core (Steps 3–4)
The LangGraph graph plus the provider factory.
- `get_llm()` — the **single seam** where the model is chosen. Sarvam
  (`sarvam-30b`) by default, over an OpenAI-compatible endpoint; the graph never
  learns which model it is calling. This is where a fine-tuned or on-prem local
  model plugs in with zero downstream change.
- `research_node` (Step 3) — structured `ResearchNotes` via tool-calling,
  anchored to `user_query`. Domain-agnostic prompt (no hardcoded subject).
- `analysis_node` (Step 4) — a strategic brief that directly answers the request,
  including likely next steps; instructed not to fabricate specifics.
- The two nodes share `EngineState`; the graph is linear today and built to
  become cyclic (see Roadmap).
- Depends on: `langgraph`, `langchain-openai`, `schema`.

### 2.5 `api.py` — the service boundary
FastAPI. The **only** path into the engine, and the guardrail chokepoint.
- Orchestrates the full flow: `plan_search` → `pipeline.fetch_news` →
  `research_engine` per article, on a background thread, publishing results as
  each source completes.
- `screen_input()` / `screen_output()` — the two functions where content
  policy, PII screening and refusals attach later, without touching engine or UI.
- Endpoints: `POST /api/run`, `GET /api/run/{id}` (poll), `GET /api/health`.
- Depends on: `pipeline`, `engine`, `query_planner`.

### 2.6 `static/index.html` — the console
A zero-dependency web client (no build step, no framework). Shows the engine's
**understanding** (intent + search terms) before results, then renders each
source's notes and brief as they land. Because it is a pure HTTP client,
swapping it for React later needs no backend change.

### 2.7 `main.py` — CLI fallback
The same pipeline in the terminal; takes the query as a command-line argument.
Kept as a demo parachute.

---

## 3. Block diagram

```mermaid
flowchart TD
    U["Natural-language request<br/>e.g. 'CJP protest in India and<br/>next steps of protestors & govt'"]

    subgraph COG0["Step 0 · Cognitive"]
      QP["query_planner.py<br/>plan_search()<br/>→ SearchPlan"]
    end

    subgraph DET["Steps 1-2 · Deterministic"]
      GN["Google News RSS<br/>(fresh, no key)"]
      NA["NewsAPI<br/>(secondary)"]
      MERGE["merge + dedup + clean<br/>→ ProcessedArticle[]"]
    end

    subgraph COG["Steps 3-4 · Cognitive (LangGraph)"]
      R["research_node<br/>→ ResearchNotes"]
      A["analysis_node<br/>→ strategic brief"]
    end

    U --> QP
    QP -->|search_queries| GN
    QP -->|search_queries| NA
    GN --> MERGE
    NA --> MERGE
    MERGE -->|per article + user_query| R
    R --> A
    A --> OUT["Progressive briefs<br/>(console / API)"]

    API["api.py · FastAPI<br/>service boundary + guardrails"]
    API -.orchestrates.- QP
    API -.orchestrates.- MERGE
    API -.orchestrates.- R
```

ASCII fallback:

```
 request ─► [Step 0: query_planner] ─► SearchPlan
                                          │ concrete queries
                    ┌─────────────────────┼─────────────────────┐
                    ▼                                             ▼
          [Google News RSS]                                 [NewsAPI]
                    └───────────────► merge + dedup ◄───────────┘
                                          │  ProcessedArticle[] (+ user_query)
                                          ▼
                     [Step 3: research_node] ─► [Step 4: analysis_node] ─► brief
      (everything above is orchestrated behind api.py — the service boundary)
```

---

## 4. Working pipeline, walked through

Using the request that drove this design: **"CJP protest in India and the next
steps of protestors and government."**

1. **Understand (Step 0).** The LLM reads the request and returns a `SearchPlan`:
   `intent = "likely next steps for protestors and the government…"`,
   `is_forecast = true`, `queries = ["CJP protest India", "protestors government India"]`.
2. **Retrieve (Step 1).** Those concrete queries hit Google News RSS (and NewsAPI
   if configured). Result: current articles — e.g. BBC, The Hindu (a "LIVE"
   piece), Reuters — dated within the last day.
3. **Preprocess (Step 2).** Merge, drop duplicates, clean snippets → `ProcessedArticle`s.
4. **Research (Step 3).** For each article, produce structured `ResearchNotes`,
   anchored to the original request.
5. **Analyse (Step 4).** Synthesize a brief that answers *what happened, why it
   matters, and — because `is_forecast` is true — the likely next steps*.

Results stream to the console one source at a time (~10–15s per source on Sarvam).

---

## 5. What was broken, and the fix (v0.4)

The earlier version keyword-matched the **raw sentence** against NewsAPI. This
failed on the request above for four compounding reasons:

| Problem | Fix |
|---|---|
| Raw prose ("and", "next", "steps") used as keywords | **Step 0** turns prose into real search terms |
| "Next steps" is a *forecast*, not a retrievable fact | `is_forecast` flag → the brief answers it in synthesis |
| NewsAPI free tier is ~24h delayed and shallow | **Google News RSS** primary source (near-real-time) |
| Query mis-encoded; null-content items silently dropped | Proper encoding; content falls back to snippet/title |
| Prompts hardcoded to "education" | Prompts are now **domain-agnostic**, anchored to the request |

---

## 6. Extension seams (where future work attaches — and nowhere else)

| Concern | Seam |
|---|---|
| Model / provider (Sarvam → fine-tuned → on-prem local) | `get_llm()` in `engine.py`, driven by `.env` |
| Guardrails (content policy, PII, refusals) | `screen_input()` / `screen_output()` in `api.py` |
| New retrieval sources (social, full-text) | add a fetcher in `pipeline.py`; the planner already emits generic queries |
| Frontend (HTML → React) | anything speaking the HTTP API; the UI holds no engine logic |

---

## 7. Known limitations (stated honestly)

- **Source depth.** Google News RSS and NewsAPI return headlines + short
  snippets, not full article bodies. The engine reasons over a teaser. Full-text
  retrieval is the next retrieval upgrade.
- **No true social feeds yet.** "Immediate" today means fresh news, not X/Reddit.
  The multi-source design makes a social adapter a drop-in addition.
- **Linear graph.** No self-correction loop yet (see Roadmap).
- **In-memory runs.** Run state is process-local and does not survive a restart.

---

## 8. Roadmap — toward "a chatbot tuned like an agent"

The current engine is a single-shot pipeline. The intended evolution:

1. **Cyclic Researcher ↔ Critic loop.** Make `analysis_node` a *router*: if the
   research is thin, send a targeted follow-up query back to retrieval and loop.
   This is the branching, stateful control flow LangGraph exists for.
2. **Conversational agent.** Wrap the graph in a multi-turn chat with tool-calling
   — the model decides which tool to invoke (news search, social search,
   forecast) and iterates. This is the "chatbot but agentic" target.
3. **Real social / full-text sources.** Add adapters in `pipeline.py` for social
   feeds and full-article extraction, with a deterministic relevance gate.
4. **Feedback → fine-tuning.** Capture approved runs to a dataset file; use it for
   few-shot prompting now and LoRA fine-tuning of a local open-weights model later,
   swapped in at `get_llm()`.
5. **Guardrails.** Implement content policy at the existing chokepoint.
