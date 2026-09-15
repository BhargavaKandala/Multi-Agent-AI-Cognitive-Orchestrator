# Completion Plan — Autonomous Research Engine → v1.0

**Prepared:** 6 September 2026
**Constraint:** ~2–3 weeks remaining · **CPU-only** (GPU untouched) · zero API cost by default
**Current state:** core cognitive loop feature-complete (v0.6). See `CONTEXT.md` change log.

---

## 1. What "complete" means

A **v1.0 that is demonstrable and honest**: it doesn't just retrieve and
summarise — it *reasons across sources, checks its own claims, shows what is
grounded vs. inferred, and runs entirely on this laptop's CPU at a usable speed.*

The core loop is already there. Completion = (a) make it **accurate** (stop
analysing off-topic sources), (b) make it **fast enough to demo on CPU**, and
(c) make it **agentic** (self-correct + reason across all sources together).

---

## 2. Remaining work (prioritised)

| # | Item | Why it matters | Model change? | Est. |
|---|------|----------------|---------------|------|
| 1 | ✅ **Relevance gate** (done, v0.7) | Stops the "semiconductor query → floods article" failure. Deterministic keyword score on the RSS snippet, before full-text + analysis. Shipped in `relevance.py` with a live UI panel. | No (embedding upgrade via `nomic-embed-text` deferred) | ~~1–2 d~~ done |
| 2 | ✅ **CPU performance tuning** (done, v0.7.1) | Makes a live demo responsive. Parameterization only — `REASONER_MAX_TOKENS` decode cap + startup warm-up + `OLLAMA_KEEP_ALIVE` guidance. | No | ~~1–2 d~~ done |
| 3 | ✅ **Self-critique loop** (done, v0.8) | The "script → agent" upgrade; best demo moment. Critic node grades the brief, loops back to rewrite on caught fabrication. Bounded + gated. | Uses local model (adds 1 CPU call/source) | ~~3–4 d~~ done |
| 4 | ✅ **Cross-source synthesis + citations** (done, v0.9) | One consolidated brief over all sources, each claim tagged `[Source N]` and click-traceable to its card. Adds a "tensions or gaps" section a per-source summary cannot produce. | Uses local model (1 extra call/run) | ~~3–4 d~~ done |
| 5 | ✅ **Hardening + demo dry-run** (done, v1.0) | Failure paths audited by deliberately breaking things: runs can no longer hang or report success after total failure, error messages say what to DO, one run at a time, bounded memory. Empty/error states unit-tested. `DEMO_RUNBOOK.md` written and rehearsed. | No | ~~2–3 d~~ done |

**All five items are complete.** v1.0 is tagged in `CONTEXT.md`; see
`DEMO_RUNBOOK.md` for the rehearsed demo and recovery procedures.

**Added after the plan was written (v0.10, 15 Sep):** multimodal reading (a local
VLM reads each article's lead image as a second evidence channel, and the model
roster becomes an explicit SLM/LLM/VLM split), plus a **retrieval defect fix** —
aggregator links were resolving to the aggregator's own JavaScript, which the
full-text step was accepting as the article body. See `CONTEXT.md` for both.

Total: **10–15 working days** → fits the 2–3 week window with a small buffer.

---

## 3. Three-week schedule

**Week 1 — accurate + fast (the foundation every demo rests on)**
- Days 1–2: **Relevance gate** (#1). Score each retrieved article against the
  search plan; drop the ones below threshold before they reach the engine.
- Days 3–4: **CPU performance tuning** (#2) — see §4 for the exact changes.
- Day 5: integrate + verify end-to-end; a clean, fast, on-topic run.

**Week 2 — make it an agent (the headline capability)**
- Days 6–8: **Self-critique loop** (#3). New critic node after analysis; on a
  failed grade it loops back to research with feedback (first real use of the
  LangGraph cycle the architecture was built for).
- Days 9–10: **Cross-source synthesis + citations** (#4). Final node consolidates
  all per-source notes into one brief; tag claims to sources.

**Week 3 — finish + de-risk (buffer built in)**
- Days 11–12: **Hardening** — empty states, error states, offline path, retry.
- Day 13: **Final dashboard delight pass** using `genjutsu:cast` +
  `motion-principles` (purposeful motion only; reduced-motion safe).
- Day 14: **Docs + demo dry-run**; freeze v1.0.
- Day 15: **contingency / overflow buffer.**

If time runs short, ship after Week 2 (#1–#4 done) — that is already a complete,
impressive story. Week 3 is polish and safety margin.

---

## 4. CPU-only strategy — parameterization (NOT fine-tuning)

The single biggest lever on this machine is **decode/runtime parameters**, not
model weights. Current `llama3-cpu`: 8B, Q4_0, `num_ctx 4096`, `num_thread 8`,
`num_gpu 0`, and **no output cap** (briefs can run long → slow). Concrete changes:

1. **Cap output length — biggest win.** Add `num_predict` (~350–512) so the brief
   can't ramble; on CPU, generation time is roughly linear in output tokens.
   Pair with the existing "be concise" prompt.
2. **Keep the model resident.** Set a long `keep_alive` (e.g. `OLLAMA_KEEP_ALIVE=30m`
   or per-request `keep_alive:-1`) so the model isn't cold-loaded between calls —
   removes the multi-second reload tax on every source.
3. **Right-size context.** `num_ctx 4096` is correct; do **not** raise it (bigger
   context = slower + more RAM). Full-text is already capped at 2000 chars.
4. **Threads = physical cores.** `num_thread 8` matches the 8 physical cores (16
   logical); leave as-is — oversubscribing logical cores usually slows CPU decode.
5. **Smaller model for the frequent role (optional).** The *extractor* runs on
   every source and every query-plan; a 3B (e.g. `llama3.2:3b`) there would speed
   the frequent calls while the *reasoner* stays on the 8B for quality. One-line
   `.env` change; measure before committing.
6. **Avoid the zombie-inference trap.** A killed run can leave an Ollama process
   pinning the CPU and serialising everything; the known fix is to restart the
   daemon. (Documented in project memory.)

All of the above are **configuration** — `.env`, a Modelfile parameter, or an env
var — so each is a low-risk, minutes-not-days change and reversible.

---

## 5. Does the model need fine-tuning? — No (for this deadline)

**Recommendation: do not fine-tune before v1.0. Parameterize instead.**

Why fine-tuning is the wrong move right now:
- **It can't be done on CPU.** Training/LoRA-tuning an 8B model needs a GPU
  (~16–24 GB VRAM). That directly contradicts the CPU-only constraint and the
  broken GPU on this machine — it would require renting a cloud GPU.
- **The dataset is only just seeding.** Fine-tuning needs a mature, curated set of
  good runs; the `store.py` dataset has only started accumulating. Tuning on a
  handful of examples would overfit, not improve.
- **The gains are marginal vs. the deterministic upgrades.** A relevance gate and
  a self-critique loop visibly fix *real* weaknesses; fine-tuning an already-capable
  instruct model yields subtle, hard-to-demo differences.
- **It is a schedule risk** with no payoff inside 2–3 weeks.

What to do instead, in order of value: **parameterization (§4) → relevance gate →
self-critique loop.** These are the ASAP path to a strong v1.0.

**Fine-tuning stays on the roadmap as the documented long-term "sovereignty"
step** — run *after* v1.0, on a rented GPU, once the dataset is mature (LoRA on an
open-weights checkpoint, then served locally). It is deferred, not dropped.

---

## 6. Risks & mitigations

| Risk | Mitigation |
|------|-----------|
| CPU latency makes the live demo drag | Parameterize first (§4); keep the one-line hosted-brief switch as a demo fallback |
| Self-critique loop doubles per-source time on CPU | Gate it behind a flag; cap critic to one retry; run it on the smaller extractor model |
| Scope creep past the deadline | Week-2 exit point (#1–#4) is already a complete story; Week 3 is buffer |
| A run stalls (zombie inference) mid-demo | Pre-demo daemon restart; documented recovery command |

---

*Companion documents: `reports/2026-09-06-fortnightly-report.md` (mentor-facing),
`PROJECT_DOCUMENTATION.md` (full reference), `CONTEXT.md` (change log).*
