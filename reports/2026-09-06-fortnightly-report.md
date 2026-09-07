# Fortnightly Progress Report — Autonomous Research Engine

**Reporting period:** 22 August – 5 September 2026 (two weeks)
**Prepared:** 6 September 2026
**Prepared by:** Bhargava Kandala
**Last review sync:** 21 August 2026 · **Missed check-ins covered:** 28 Aug, 4 Sep

> This report covers the fortnight since the last review meeting, spanning the
> two weekly check-ins that could not take place, so the review has full
> continuity of what was done in the interim.

---

## 1. Headline

**All four planned milestones for the cognitive engine are now complete.** The
period delivered the fourth and final one — the structured brief + visual
dashboard (v0.6) — which was the remaining piece of the mentor-directed
local-first redesign. The engine is now **feature-complete on its core cognitive
loop** and moving into the hardening + agent-upgrade phase that takes it to a
demonstrable v1.0.

Everything runs **fully on CPU with zero API cost** by default; the machine's GPU
was deliberately left untouched (its runner is broken, and the design routes
around it cleanly).

---

## 2. What was accomplished this fortnight

### 2.1 Milestone 4 — structured brief + visual dashboard (shipped, v0.6)

The dashboard now makes the engine's core principle **visible on screen**: for
every source it separates

- **"From the source" — grounded facts** (trends, institutions, hidden
  relationships, policy) extracted directly from the article, with a link to the
  origin; from
- **"Engine synthesis" — model interpretation** (the strategic brief), explicitly
  labelled as inference, not fact.

Added alongside:
- an honest **uncertainty note** per source (what the source leaves thin or
  unverified);
- a zero-dependency **source timeline** placing every analysed source on one axis
  by publish date;
- a **visual polish pass** (consistent accent language, themed browser surfaces,
  reduced-motion support) using two installed design-skill suites.

### 2.2 The design decision behind it

The literal reading of "structured brief" was a second AI call producing tagged
key-points. That was **rejected** in favour of *displaying the fact/synthesis
boundary that already exists in the pipeline* (extraction vs. reasoning). The
chosen path adds **no new model call and no new failure surface** — decisive on a
small CPU-bound local model — and keeps the future training dataset clean. The
reasoning is recorded in a committed design spec.

### 2.3 Verification

Verified **end-to-end on the local CPU model**: a real run completed, the new
uncertainty field was genuinely populated by the model, and the dashboard
rendered correctly at both desktop and phone widths. One honest finding surfaced
during testing — a semiconductor query retrieved a loosely-related article — which
correctly identifies the next priority (a relevance gate, see §4).

### 2.4 Documentation

- Whole-project documentation consolidated into a single reference.
- The previous milestone's progress report finalised.
- v0.6 design spec written and committed.
- Change log and plain-language explanation updated to v0.6.

### 2.5 Measured performance (local, CPU-only)

All figures are from real runs on this laptop's CPU (the GPU runner is broken;
the engine deliberately routes around it). The deterministic layer is
effectively instant; the cost is entirely model inference.

| Phase | Measured time |
|-------|---------------|
| Query understanding (Step 0) | ~15–22 s |
| Retrieval + screening (Steps 1–2) | sub-second to a few seconds (network-bound) |
| Cognition per source (Steps 3–4) | ~1–3 min on full article text |
| **Full end-to-end run, 1 full-text source** | **~205–225 s** |

The bottleneck is local CPU inference alone. The architecture keeps a **one-line
switch** (`REASONER_PROVIDER=sarvam`) that moves only the final brief to a hosted
model — dropping per-source cognition from minutes to **seconds** — while
extraction stays local and free. That is the recommended configuration for a
*live* demo; the fully-local path is the zero-cost, sovereign default.

### 2.6 Latest — since this reporting period (7 Sep)

Included so the picture is fully current; the first two pending items below are
**already complete and verified** as of 7 September, both entirely on CPU.

- **Relevance gate (v0.7).** Retrieved articles are now scored against the search
  plan and off-topic ones are dropped *before* any analysis — the direct fix for
  the loosely-related-article finding in §2.3. It scores on the cheap headline so
  the expensive full-text + reasoning only ever run on sources that pass, and the
  console shows, per source, what was kept vs. dropped and why. Scoring weights
  distinctive terms over common ones (e.g. "semiconductor" over "India") so the
  judgement is honest even when results share a location.
- **CPU performance tuning (v0.7.1).** Parameterization only — a cap on the
  brief's length (the main CPU speed lever, since generation time grows with
  output length) plus a model warm-up at start so the first query isn't slowed by
  a cold load. Verified a normal brief still completes cleanly under the cap.

The next pending item (self-critique loop) is now in progress.

---

## 3. Status snapshot

| Milestone | State |
|-----------|-------|
| M1 · Local per-role models (Ollama, CPU) | ✅ Done |
| M2 · Full-text retrieval | ✅ Done |
| M3 · Dataset + provenance (SQLite) | ✅ Done |
| M4 · Structured brief + visual dashboard | ✅ Done (this period) |
| **Core cognitive loop** | **✅ Feature-complete** |
| Relevance gate (accuracy) | ✅ Done (7 Sep, v0.7 — see §2.6) |
| CPU performance tuning | ✅ Done (7 Sep, v0.7.1 — see §2.6) |
| Self-critique loop | 🔄 In progress |
| Cross-source synthesis; hardening + demo readiness | ⏳ Next phase |

Repository is private; no secrets or datasets are tracked. Each milestone is a
committed, verified checkpoint (v0.6 dashboard → v0.7 relevance gate → v0.7.1
CPU tuning → v0.7.2 scoring fix).

---

## 4. Pending work and completion outlook

The core engine is done; what remains turns it from a working pipeline into a
**self-correcting agent** and makes it demo-solid. Estimated at **2–3 weeks,
entirely on CPU** — see the companion `COMPLETION_PLAN.md` for the day-level
schedule. In priority order:

1. ✅ **Relevance gate** (done, v0.7) — drops off-topic articles before analysis.
   Cheap, high-visibility, no model change.
2. ✅ **CPU performance tuning** (done, v0.7.1) — output-length cap + model
   warm-up so a live demo stays responsive. Parameterization, not fine-tuning.
3. 🔄 **Self-critique loop** *(in progress)* — a critic step that grades the brief
   and sends it back when a claim is unsupported. This is the "script → agent"
   upgrade and the most impressive live-demo moment. *~3–4 days.*
4. **Cross-source synthesis + citations** — one consolidated brief across all
   sources, each claim tagged to its source. *~3–4 days.*
5. **Hardening + final dashboard delight pass + demo dry-run.** *~2–3 days.*

**On fine-tuning:** it is **not required to complete the project** and is
deliberately deferred. It cannot be done on CPU (training an 8B model needs a
GPU), the collected dataset is only just beginning to accumulate, and the
deterministic upgrades above deliver far more visible value for the deadline.
Fine-tuning remains the documented long-term "sovereignty" step, to run later on
a rented GPU once there is a mature dataset. What *does* help now is
**parameterization** (§2 above), which is already scoped.

---

## 5. For discussion at the next review

- Confirm the **v1.0 definition**: is the self-critique loop + cross-source
  synthesis the target, or is the current feature-complete loop already the
  demo baseline?
- Confirm **fine-tuning stays out of scope** for this deadline (recommended).
- Whether to flip the final brief to the hosted model for **demo speed** (a
  one-line switch) or keep the demo fully local and accept CPU latency.
