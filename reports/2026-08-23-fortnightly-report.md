# Progress Report — Autonomous Research Engine

**Reporting period:** 7 August 2026 – 23 August 2026 (two weeks)
**Prepared by:** Bhargava Kandala
**Project:** Autonomous Research Engine (autonomous information retrieval + progressive analysis)
**Version at start of period:** v0.4 (hosted-model, query-driven retrieval)
**Version at end of period:** v0.6 (structured brief + visual dashboard)

---

## 1. Summary

The objective for this period, set by the project's architectural direction, was
to move the engine away from being **"an LLM application"** that burns hosted-API
tokens and toward a **modular, local-first AI pipeline**: small local models do
the frequent extraction and routing work, structured data becomes a first-class
source of truth, and a larger/hosted model is invoked only when genuinely needed.

That shift was designed, built, verified end-to-end, committed (`v0.5`), and
documented within the period. The engine now runs its default workload on a
**local model with zero API cost**, reads **full article bodies** rather than
headlines, and **persists every source and finding to a local dataset** with
traceable provenance.

The one honest constraint that emerged is hardware, not architecture: this
laptop's GPU runner is broken, so local inference currently runs CPU-only and is
slower than a hosted call. The architecture handles this cleanly — the fast
option is a one-line switch — but it is reported here transparently.

---

## 2. Objective for the period

The directive was to progress from a single-model, hosted application to a
local-first pipeline supporting the arc **local parameters → local models →
dataset → fine-tuning**, with these concrete requirements:

- **Local-first and model-agnostic** — the engine must not depend on any hosted
  API to function; swapping local ↔ hosted ↔ future fine-tuned model must be
  configuration, not code.
- **Separate the model roles** — a small, cheap model for extraction/routing; a
  stronger model only for the final reasoning step.
- **Better information retrieval** — reason over real article content, not just
  headline snippets.
- **Dataset as a first-class component** — good runs should accumulate as
  structured data (the seed of a future fine-tuning set), not vanish into a prompt.
- **Provenance** — a generated brief must be traceable back to the exact source
  it came from (grounding vs. model synthesis).
- **Offline-capable** — the system should still function without live network.

---

## 3. What was accomplished

Four milestones were planned; **all four are now built and shipped** (M1–M4).

### 3.1 Local, role-based model layer (Milestone 1) — **done**

- Rewrote the model factory in `engine.py` from one global model to a
  **per-role selector**, `get_llm(role)`:
  - **extractor** — query planning and research-note extraction (the frequent,
    cheap calls) → local `llama3` via Ollama.
  - **reasoner** — the final strategic brief → local `llama3`, with an
    **automatic fallback to hosted Sarvam** if the local call fails.
- Local inference runs through **Ollama** (a separate local process exposing an
  OpenAI-compatible HTTP endpoint). This is important for two reasons: it needs
  **no new Python dependency** (this machine's Windows Smart App Control blocks
  compiled wheels), and it reuses the *existing* `ChatOpenAI` code path — so
  local Ollama, hosted Sarvam, and a future fine-tuned model all share one seam.
- Switched structured output from tool-calling to **`method="json_schema"`**,
  which small local models follow far more reliably (tool-calling returned empty
  results on them).
- **Result: the default workload now spends zero API tokens.** Switching the
  brief to a hosted model for speed/quality is a single line in `.env`, with no
  code change.

### 3.2 Full-text retrieval (Milestone 2) — **done**

- `pipeline.py` now fetches the **real article body** for each selected source,
  keeps the readable paragraphs, and caps the text (`FULLTEXT_CHARS`, default
  2000). This is the single biggest analysis-quality upgrade available — the
  model now reasons over article content rather than a headline teaser.
- It is **best-effort**: if a page cannot be fetched, the engine keeps the
  original snippet, so retrieval never fails. A `FETCH_FULLTEXT=0` toggle skips
  it for a faster demo.

### 3.3 Dataset layer + provenance (Milestone 3) — **done**

- Added `store.py` (Python standard-library `sqlite3`, **no new dependency**)
  persisting to `intel_engine/data/engine.db` (gitignored):
  - **`documents`** — every fetched article (source, url, title, timestamps, text).
  - **`findings`** — every analysed source: the structured notes + the brief,
    linked to its document by **`doc_id`**.
- That `doc_id` link is the **provenance**: any brief can be traced back to the
  exact source it was produced from. This is the anti-hallucination foundation
  the direction asked for (grounding distinguished from synthesis).
- This dataset is the **seed of the future fine-tuning set** — good runs now
  accumulate as structured data instead of being discarded.
- `GET /api/health` now reports live dataset counts, and a small **offline
  fallback** was added: if no live articles come back, the engine reuses recently
  stored ones so it can still run.

### 3.4 Structured brief + visual dashboard (Milestone 4) — **done**

- The console now makes the engine's core principle **visible**: every result
  card is split into **"From the source" (grounded facts)** and **"Engine
  synthesis" (model interpretation)**, so the reader never confuses what a source
  supports from what the model inferred.
- An honest **uncertainty note** was added as ONE optional field on the
  extractor's existing structured call — no new LLM call, no new failure surface.
  Verified with a real local-model run: the model produced a genuine caveat
  ("The article does not explicitly mention the government's motivations…").
- A zero-dependency **source timeline** (inline SVG) places every analysed source
  on one axis by publish date; undated sources get a separate band so they never
  collide; clicking a node jumps to its card.
- A **polish pass** unified the console on one subtle accent language, themed the
  browser surfaces (scrollbar, selection, focus, caret), and added
  `prefers-reduced-motion` support. Verified in-browser at desktop and phone
  widths (grid collapses to one column, no horizontal scroll).

### 3.5 Documentation — **done**

- `explanation.md` updated to v0.5 (new §13 records the whole local-first shift:
  model routing table, switch instructions, full-text, dataset/provenance, run
  steps).
- `CONTEXT.md` change log updated with a dated v0.5 entry.
- This progress report and a consolidated `PROJECT_DOCUMENTATION.md` prepared.

---

## 4. Technical challenges encountered and resolved

This period was heavy on environment-level debugging. Each issue below was
diagnosed and resolved.

| # | Problem | Root cause | Resolution |
|---|---------|-----------|-----------|
| 1 | Local GPU inference crashed (`CUDA error: device kernel image is invalid`) | Driver/CUDA mismatch on the RTX 3050 Laptop (4 GB VRAM) — the GPU runner is broken | Created **CPU-pinned** model variants (`ollama create llama3-cpu` with `num_gpu 0`, `num_thread 8`). Correct output, at CPU speed. |
| 2 | Structured extraction returned empty results on the local model | Small local models emit empty tool calls with function-calling | Switched to grammar-constrained **`method="json_schema"`** structured output |
| 3 | A candidate small model (`qwen3:4b`) produced empty content and ran ~8× slower | Its "thinking" mode dumps output into a separate `reasoning` field | Standardised on **`llama3`** for both roles (non-thinking, reliable) |
| 4 | An API run stalled for over 5 minutes | A killed earlier run left a **zombie Ollama inference** pinning the CPU, serializing all later requests | Documented the failure signature and the clear command; verified clean re-runs afterwards |
| 5 | Full-text scraping was slow (~88 s for 2 sources) | Fetching + analysing large bodies on CPU | Reduced `FULLTEXT_CHARS` 4000→2000, default source count 3→2, and added a "be concise" instruction to the brief prompt |

The recurring lesson: **the architecture was correct; the limiting factor was
the machine's broken GPU.** Every issue was worked around without changing the
design.

---

## 5. Measured performance (end of period, local CPU)

| Phase | Time (local `llama3-cpu`, CPU-only) |
|-------|-------------------------------------|
| Query planning (Step 0) | ~15–22 s |
| Retrieval + full-text fetch (Steps 1–2) | sub-second to a few seconds per source |
| Cognition per source (Steps 3–4) | ~1–3 min (full-text) |
| Verified end-to-end run, 1 full-text source | ~204 s |

For comparison, the same brief on the hosted model returns in seconds. The
engine is built so the brief can be flipped to hosted Sarvam
(`REASONER_PROVIDER=sarvam`) for a fast demo while extraction stays local and
free — the recommended demo configuration.

---

## 6. Current state and verification

At the close of the period the v0.5 work is committed and verified:

- **Committed** as `44cde90` — *"Local-first cognitive layer (v0.5): local
  models, full-text, dataset"* (12 files changed, +508/−97; new `store.py`).
- **End-to-end verified:** a full web run completes correctly with all of M1+M2+M3
  wired — structured notes + a grounded brief + `doc_id` provenance, with the
  dataset growing across runs (confirmed via `/api/health`).
- **Health endpoint reports:** local models per role
  (`extractor`/`reasoner` on Ollama, `reasoner_fallback` on Sarvam) plus live
  dataset counts.
- **Repository hygiene:** secrets (`.env`) and the database (`*.db`,
  `intel_engine/data/`) are gitignored and were confirmed not tracked.

---

## 7. Pending / next period

- **Self-critique loop** — a critic node that grades the brief and routes back to
  research when a claim is unsupported. This is the first real use of LangGraph's
  cycles and the step that turns the pipeline into a genuine agent.
- **Relevance gate** — a deterministic check to drop a loosely-related article
  before analysis (the current relevance is keyword-level; a real run this period
  retrieved a Nepal-floods article for a semiconductor query — correct behaviour
  to fix next).
- **Demo-speed hybrid default** (optional, one-line): local extraction + hosted
  Sarvam brief, so demos are fast despite the broken GPU.
- **Toward fine-tuning:** continue accumulating runs in the dataset; when there
  is enough, LoRA fine-tune a local open-weights model on a rented GPU (the
  laptop stays the development/orchestration machine).

---

## 8. One-line status

The engine progressed from a hosted-API application to a **local-first,
dataset-centric pipeline** that runs its default workload at zero API cost, reads
full article content, and records traceable provenance — delivered, verified, and
documented. The only open constraint is the machine's broken GPU, which the
architecture already routes around with a single configuration switch.
