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

## 5. Service & Presentation Layer (added v0.2)
The UI is deliberately NOT wired directly to the engine. A service boundary sits
between them so the frontend stays disposable and the backend stays authoritative.

- `api.py` (FastAPI) is the only path into the cognitive engine. It exposes
  `POST /api/run` (starts a run, returns a run id), `GET /api/run/{id}` (poll),
  and `GET /api/health` (reports the active provider).
- `static/index.html` is a zero-dependency HTML console served by the same
  process. It is an HTTP client only — it holds no engine logic, so replacing it
  with React later requires no backend change.
- Runs execute on a background thread and publish results article by article, so
  the console renders progressively instead of blocking for the ~40s per-article
  cognition.
- `main.py` remains a fully working CLI entry point and is the demo fallback.

### Deliberate constraints
- No Streamlit. It pulls pyarrow/numpy/pillow — large compiled wheels, which
  Windows Smart App Control on this machine has already been shown to block.
  The console has zero compiled dependencies beyond what already worked.
- One process, one command: `run_demo.ps1`.

## 6. Designated Extension Points
Future work attaches at these three seams and nowhere else.

- Model / provider: `get_llm()` in `engine.py`, driven by `LLM_PROVIDER`,
  `LLM_MODEL`, `LLM_TEMPERATURE` in `.env`. Sarvam AI, a fine-tuned checkpoint,
  or an on-prem open-weights model plug in here. The graph never learns which
  model it is calling.
- Guardrails: `screen_input()` and `screen_output()` in `api.py`. Every request
  enters and every brief leaves through these two functions. Content
  classification, PII screening and refusal policy attach here without touching
  the engine or the UI.
- Retrieval quality (v0.2 backlog, not yet implemented): NewsAPI returns only
  ~200 characters of article body, so the cognitive layer currently reasons over
  a teaser. Full-text scraping and a deterministic relevance gate belong in
  `pipeline.py`, on the deterministic side of the boundary.

## 7. Change Log
Every structural edit is recorded here. Newest first.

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