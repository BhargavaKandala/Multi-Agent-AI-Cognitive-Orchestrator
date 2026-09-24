# The Decision Layer

**Status:** implemented and running · Sprint 3
**Working provider:** `local-logit` (local model token logprobs)
**Not implemented:** `jev` — see [On Jev](#on-jev)

---

## 1. What problem it solves

Before Sprint 3, every retrieved document went to the 8B reasoning model.
Measured on this machine, one full analysis costs **60–150 seconds** of CPU.
Most retrieved documents do not deserve that, and a cheap classifier can say so.

The decision layer sits between retrieval and reasoning and answers closed
questions about a document for roughly **2.5–4.5 seconds** each.

---

## 2. What a "decision" is

**A choice from a closed set of labels, with a probability distribution over that
set.** Not a sentence, not a JSON object a model invented, and not a confidence
the model states about itself — a number a model writes about its own certainty
is not a measurement.

```
Decision
  decision_type   relevance | doc_type | source_quality | importance |
                  deep_analysis_required | finding_type | prompt_injection_risk
  label           the selected label, always from the closed set
  probabilities   {label: p} renormalised over the allowed labels
  confidence      p of the selected label
  margin          p(top) − p(runner-up)
  provider        which implementation answered
  model           which model
  latency_ms      wall clock
  degraded        true when the provider could NOT decide
```

`margin` exists because `0.51 / 0.49` and `0.51 / 0.02` have the same top
probability and completely different trustworthiness.

---

## 3. How `local-logit` works

**Measured before the module was written** — the whole approach depends on it:

```
POST /v1/chat/completions   {logprobs: true, top_logprobs: 5, max_tokens: 2}
  "YES"  logprob −0.0026  → P 0.9974
  "NO"   logprob −6.19    → P 0.0021
```

Ollama's OpenAI-compatible endpoint returns token logprobs. So:

1. Build a prompt whose last line is `Answer:` and whose label menu is restated
   immediately before it — the strongest possible constraint on the first token.
2. Generate **one token** with `temperature 0`, `top_logprobs 20`.
3. Map the returned tokens onto the allowed labels. Tokenisers split words
   unpredictably (`" STATISTICS"`, `"STAT"`, `"Statis"`), so a label is credited
   when a stripped, case-folded token is a prefix of it or vice versa, and each
   label keeps only its single best-scoring token.
4. Softmax over just those labels → a proper distribution.

If **no** allowed label appears in the top 20, the provider returns a **degraded**
decision naming what it saw. It does not pick the nearest string and call that a
classification.

### Cost

One token of output per question. The cascade (below) means a confidently
off-topic document costs **one** question, not four.

---

## 4. Routing

Thresholds (all configurable in `.env`):

| Setting | Default | Meaning |
|---|---|---|
| `DECISION_HIGH_CONFIDENCE` | 0.75 | confident enough to act on |
| `DECISION_LOW_CONFIDENCE` | 0.45 | below this, treat as unsure |
| `DECISION_MIN_MARGIN` | 0.15 | required lead over the runner-up |

Four routes:

| Route | Meaning |
|---|---|
| `deep` | run the reasoning model |
| `validate` | store as evidence; analyse if capacity allows |
| `review` | classifier unsure, or content flagged — kept and surfaced |
| `skip` | confidently not worth reasoning; **still stored as evidence** |

### The rule that shapes all of it

> **Never silently discard information.** Low confidence routes to MORE
> scrutiny, not less. `skip` means "do not spend reasoning on this"; it never
> means "forget this existed". The document stays in the corpus and every
> decision behind it is written to the `decisions` table.

### Routing is priority, not permission

The first integration made routing a veto. A real run then screened three
genuinely relevant education-funding articles into `validate` and analysed
**nothing** — fewer reasoning calls, every source lost. That is exactly the
failure this layer exists to prevent.

Routing now sets **priority**. Only two outcomes actually block the reasoner:

* a confidently off-topic document, and
* one flagged as carrying instructions aimed at an AI.

Everything else is analysed in priority order up to the requested count. If
screening would leave a run empty, the best-ranked source is analysed anyway and
the override is recorded.

### The deterministic gate outranks the classifier

`relevance.py` (Sprint 2) already scores every candidate against the search plan
deterministically, with specificity weighting. Sprint 3 measured what happens
when a small model is allowed to overturn that:

> **"TN firm on two-language policy, will defend stand on Navodaya Vidyalaya:
> Education minister"** → classified `OFFTOPIC` at **confidence 0.988**.

That is squarely on topic. A **confident** false negative is the worst kind,
because confidence is precisely what routing trusts.

So: a document that **cleared** the deterministic gate cannot be skipped on the
classifier's opinion of relevance — only deprioritised. `skip` still applies
where the gate reached no confident verdict (its `near` and `fallback` states).
The override is counted per run as `gate_overrode_classifier`.

---

## 5. The cascade

`screen_document` asks **relevance first and alone**. A confidently off-topic
document (≥0.90) is routed immediately and the remaining questions are never
asked — the decision layer applying its own principle to itself.

Measured: **2.5s** per rejection instead of **11s** for the full question set.

---

## 6. Honest accounting of the saving

Measured on four synthetic documents:

| Document | Route | Time | Calls |
|---|---|---|---|
| Policy release | `deep` | 14.3s | 4 |
| Cricket report | `skip` | 2.6s | 1 |
| Navigation boilerplate | `skip` | 2.5s | 1 |
| Passing mention | `skip` | 2.5s | 1 |

7.6s of screening avoided roughly 300s of reasoning.

**But on the final real run, `reasoning_calls_avoided` was 0.** The
deterministic gate had already narrowed 5 candidates to 2, and the precedence
rule correctly prevented the one skip the classifier wanted. The decision layer
saved nothing on that run.

That is the honest position: **the deterministic gate is doing most of the cheap
rejection.** The decision layer's saving materialises when candidates exceed
capacity, when the gate is in fallback mode, or at ingestion time — none of
which the current query-driven demo exercises heavily. Its other value —
auditable, recorded judgement about every source — is real regardless.

---

## 7. On Jev

The brief asked for a "Jev / System One style" decision layer. Two things are
kept strictly separate:

1. **The architectural idea** — cheap bounded classification in front of
   expensive reasoning. *This is implemented*, in `decision/local_logit.py`.
2. **The product called Jev** — a hosted API. *This project does not integrate
   it.*

`decision/jev.py` exists so the provider seam is visibly provider-shaped, and so
the absence is explicit in code rather than only in prose. `JevProvider.available()`
returns `False` unconditionally and `classify()` returns a degraded decision
explaining why.

**It is deliberately unimplemented.** I do not have verified knowledge of the
real Jev API — endpoint, auth scheme, request shape, response fields — and a
plausible-looking client written from guesswork would look finished, fail on
first contact, and take a reader's trust in the rest of the layer with it. When
the actual contract is available, `classify` is the only method that needs
writing; nothing in the research pipeline changes.

**Nothing in this codebase should describe the local provider as Jev.**

---

## 8. Configuration

```bash
DECISION_ENABLED=1                 # 0 disables the layer entirely
DECISION_PROVIDER=local-logit      # or "jev" (not implemented)
DECISION_MODEL=llama3.2-3b-cpu     # defaults to EXTRACTOR_MODEL
DECISION_CHARS=1200                # how much of a document the classifier reads
DECISION_TOP_LOGPROBS=20
DECISION_TIMEOUT=90

DECISION_HIGH_CONFIDENCE=0.75
DECISION_LOW_CONFIDENCE=0.45
DECISION_MIN_MARGIN=0.15
```

**Disabling degrades to Sprint 2 behaviour** — every document is analysed. So
does an unavailable provider. Losing the classifier must never mean analysing
nothing.

---

## 9. Known limitations

* **The 3B is not a reliable relevance judge.** Measured false negative at 0.988
  confidence. This is why the deterministic gate outranks it, and why relevance
  classification should be treated as a *signal*, not a verdict.
* **Screening is not free.** ~2.5–4.5s per question on CPU. With four questions
  and no rejections, screening adds ~16s to a two-source run.
* **`source_quality` and `finding_type` are defined but not used in routing.**
  The source registry's authority tier is better evidence than a model's
  impression of prose, and `finding_type` classifies statements rather than
  documents.
* **No calibration study.** Confidence values are the model's renormalised
  probabilities; they have not been checked against ground truth across a
  labelled set. A 0.9 does not yet demonstrably mean "right 90% of the time".

---

*See also: `docs/ARCHITECTURE.md`, `docs/DATABASE.md`, `CONTEXT.md`.*
