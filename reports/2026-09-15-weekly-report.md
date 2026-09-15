# Weekly Progress Report — Autonomous Research Engine

**Reporting period:** 8 – 15 September 2026 (one week)
**Prepared:** 15 September 2026
**Prepared by:** Bhargava Kandala
**Previous report:** `reports/2026-09-06-fortnightly-report.md` (period to 7 Sep, v0.8.1)

> Continues directly from the last report, which closed with the self-critique
> loop shipped (v0.8) and the CPU speed work done (v0.8.1). This week completed
> the final planned capability, added a new one, and — while testing it —
> uncovered and fixed a significant defect in the retrieval layer.

---

## 1. Headline

**Three things happened this week.**

1. **The last planned milestone shipped (v0.9): cross-source synthesis with
   citations.** The engine no longer produces N separate briefs and leaves the
   reader to join them — it now answers the request *as a whole*, in one
   consolidated brief where **every claim is tagged to the source it came from**
   and clicking the tag jumps to that source. This was the final item on the
   completion plan; the core roadmap is now complete.

2. **The engine became multimodal (v0.10): it now reads the pictures, not just
   the words.** A local **vision-language model** examines each article's lead
   photograph, chart or map and reports what is actually visible. That reading
   becomes a second evidence channel feeding the research, the brief, the
   fact-checker and the consolidated synthesis. The model stack is now formally
   **mixed — a small model (SLM), a larger one (LLM) and a vision model (VLM),
   each assigned to the role it is actually best at** — and the console publishes
   that roster so the architecture is verifiable rather than merely asserted.

3. **A significant retrieval defect was found and fixed.** Testing the vision
   layer exposed that, for articles arriving via the primary news source, the
   engine had been reading **the aggregator's JavaScript instead of the
   article**. Details in §3 — this is the most consequential item in the report.

Everything continues to run **fully on this laptop's CPU at zero API cost**. The
GPU remains untouched and deliberately routed around.

---

## 2. What was delivered

### 2.1 Cross-source synthesis + citations (v0.9) — the last planned milestone

After each source has its own brief, a single additional reasoning pass folds all
of them into one consolidated brief with four fixed sections:

- **Bottom line** — the single most important takeaway across every source
- **Key findings** — the corroborated points, each individually cited
- **Tensions or gaps** — where the sources *disagree*, or what is unverified
- **Outlook** — likely next steps, clearly framed as analysis

Two design points worth noting:

- **"Tensions or gaps" is the reason this step exists.** Naming where sources
  contradict each other, or what none of them establish, is something a
  per-source summary structurally cannot do. It is the difference between
  summarising the news and analysing it.
- **Citations are enforced, not decorative.** The synthesis is instructed to tag
  every factual claim with the source it came from, to cite all of them where a
  point is corroborated, and never to invent a source number. In the console each
  tag renders as a clickable chip that scrolls to the source card, so any claim
  in the consolidated brief can be traced back to its article in one click.
- It costs **one extra model call per run** — not per source — and is best-effort:
  if it fails, the per-source briefs still stand.

**Verified:** 59 s for a 2-source synthesis on the local CPU model; 204-word
brief, 4 citations, correct section structure, no invented source numbers.

### 2.2 Multimodal reading — SLM + LLM + VLM (v0.10)

**The gap this closes.** A news article carries two evidence channels and the
engine was reading only one. A protest photograph shows scale, banners and
policing posture the copy rarely states. A chart carries the actual figures where
the text paraphrases one of them. A map carries location detail no sentence
summarises. All of that was being discarded.

**What was built.** A vision layer that takes the article's own lead image — the
one the publisher advertises for link previews, so it is the publisher's choice
of representative frame — and has a **local vision-language model** report what
is visible in it: people and roughly how many, setting, uniforms or insignia, and
any text, numbers, labels or chart values it can read.

That reading is then carried through the **entire** cognitive chain:

| Stage | How the image is used |
|-------|----------------------|
| Research notes | The extractor sees the image reading alongside the article text |
| Strategic brief | The reasoner can draw on what the picture shows |
| **Self-critique** | The fact-checker is told the image reading **counts as source material**, so a claim grounded in the photograph is correctly judged as supported, not as fabrication |
| Cross-source synthesis | A point visible only in a photo or chart can still be cited |

**Honesty rules built in.** The vision model is instructed to describe *only* what
is visible, never to guess identities or infer the story, and to reply with an
explicit "no informative content" signal for a logo or generic stock photo —
which the code treats as *no evidence* rather than passing a non-answer upward.
The console shows the thumbnail beside the model's reading in its own clearly
marked region, in a distinct colour from both grounded text and model inference,
so the reader can always tell **which channel** a point came from.

**The model roster is now a first-class, published concept.** The engine
deliberately runs a mixed stack, each role on the smallest model that does its
job well:

| Class | Role | Why this size |
|-------|------|---------------|
| **SLM** (3B) | Query planning + research-note extraction | Highest-frequency call in the system; speed matters more than depth |
| **LLM** (8B) | Fact-check / self-critique | Judgement role — a 3B was measured and **rejected**: it over-flags legitimate forward-looking analysis as fabrication |
| **LLM** (8B) | Strategic brief + cross-source synthesis | Prose quality; output length capped for speed |
| **VLM** (1.8B) | Lead-image evidence | Describing a news photo is far easier than reasoning about one |

All four are local, CPU-pinned, and served by one daemon over one wire format.
The console publishes this table, so "mixed local model stack" is something a
reviewer can **check on screen** rather than take on trust.

**Cost control.** Reading an image is the most expensive single step on a CPU-only
machine, so it is bounded: a **fixed number of images per run** (not per source),
a capped description length, a hard timeout, and a switch to disable the layer
entirely. Every failure path — no image, unreachable, wrong file type, oversized,
model error, timeout — falls back to text-only and the run continues.

**Measured:** ~10–12 s per image on the CPU-pinned vision model. A real run read a
publisher's lead photograph and correctly reported a man in a suit delivering a
presentation with "India semiconductor mission" visible in red text — matching the
actual image.

### 2.3 Relevance-gate correction

The gate introduced in v0.7 used a single absolute score threshold. Because scores
are weighted by how *distinctive* each term is, they are relative to whatever
results a query happens to return — so one fixed bar admitted a different share of
articles for every query. In practice a request for 3 sources repeatedly came back
with **1 analysed and 4 dropped**, where the dropped ones were plainly on topic.
That also starved the new cross-source synthesis, which needs 2+ sources to run at
all: the headline feature of v0.9 would rarely have fired in a live demo.

The gate now admits everything clearing the bar as before, and **only if that
leaves fewer sources than were requested** tops up the shortfall with the
next-best articles above a floor. Those are reported in their own state —
**"near match · analysed"** — so the console never presents a topped-up source as
though it had cleared the bar. Verified: a request for 1 or 2 sources is
completely unchanged, a request for 3 is filled, and a genuinely unrelated article
is still dropped.

---

## 3. The retrieval defect found this week

**This is the most important finding in the report, and it was found by accident.**

While checking where article images come from, the images retrieved for three
different articles turned out to be **identical** — and turned out to be the news
aggregator's own logo. Following that thread revealed the underlying problem.

**What was wrong.** The primary news source does not link to publishers. Every
link points at the aggregator's own page, which resolves the real article address
in JavaScript. A direct fetch therefore lands on *the aggregator's page*, not the
article — roughly half a megabyte of minified JavaScript.

The full-text step then compared that blob against the short headline snippet,
found it longer, and **accepted it as the article body**. For every source
arriving through the primary channel, the engine had been reasoning over
**JavaScript presented to it as journalism**.

**Why it went unnoticed.** It never threw an error and never produced an empty
result. It degraded quietly into a model being asked to analyse a page of code —
which, being a language model, it did, producing plausible-looking output.

**What was fixed — three layers, deliberately:**

1. **Resolve the link.** Aggregator links are now followed to the publisher's real
   address before anything is read. This corrects the article body, the lead
   image, *and* the "origin" link shown to the reader — which had also been
   pointing at the aggregator rather than the publisher.
2. **Refuse to accept non-prose as an article.** A deterministic check rejects
   extracted text that reads like code or data rather than writing. Length alone
   can no longer win: if what came back is not prose, the engine keeps the
   headline and is honest about having less.
3. **Refuse interstitial walls.** "Please enable JavaScript", "subscribe to
   continue" and bot checks *are* grammatical prose, so they passed the check
   above. They are now rejected explicitly — they are the site talking about
   itself, not the article.

Layers 2 and 3 are **source-agnostic**: they protect against the same class of
failure from any publisher, not just the one where it was found. Layer 1 is
best-effort — if it ever stops working, the engine degrades to the previous
behaviour rather than breaking.

**Verified:** all three test articles now resolve to real publisher addresses; the
JavaScript blob is rejected; a real publisher lead image is retrieved and read.
Unit tests cover the code-detection and wall-detection checks.

**The honest takeaway for the review:** this is a good argument for the two
capabilities built this quarter. The self-critique loop and the fact/inference
split in the console exist precisely because a language model will produce
confident output from bad input. The defect was real, it was silent, and the
project's own design principle — *show what is grounded, separately from what is
inferred* — is what made it findable.

---

## 4. Status snapshot

| Milestone | State |
|-----------|-------|
| Core cognitive loop (M1–M4) | ✅ Feature-complete |
| Relevance gate (accuracy) | ✅ Done (v0.7, corrected this week) |
| CPU performance tuning | ✅ Done (v0.7.1 / v0.8.1) |
| Self-critique loop (script → agent) | ✅ Done (v0.8) |
| **Cross-source synthesis + citations** | **✅ Done (v0.9, this week)** |
| **Multimodal reading — SLM + LLM + VLM** | **✅ Done (v0.10, this week)** |
| Retrieval defect (aggregator links) | ✅ Found and fixed this week |
| Hardening + demo dry-run | ⏳ Remaining — the only item left |

**Every item on the completion plan is now delivered except the final hardening
and demo rehearsal pass.** The repository is private; no secrets or datasets are
tracked; each milestone is a committed, verified checkpoint.

---

## 5. Measured performance (local, CPU-only)

| Phase | Measured |
|-------|----------|
| Query understanding | ~15–22 s |
| Retrieval + screening | a few seconds (network-bound) |
| **Image reading (VLM), per image** | **~10–12 s** |
| Cognition per source (notes + brief + self-check) | ~78–130 s |
| **Cross-source synthesis (per run, not per source)** | **~59 s** |
| Full run, 1 source incl. image reading | ~142 s |

Vision adds roughly 10–12 s per image and is bounded to a fixed number of images
per run, so it does not scale with source count. The one-line switch that moves
the final brief to a hosted model — cutting per-source cognition from minutes to
seconds for a live demo — remains available and untouched.

---

## 6. Proposals carried forward for a decision

Two items were analysed and are recorded here rather than built, because both are
the reviewer's call rather than an engineering one:

- **Social-media sourcing (e.g. verified influencer accounts).** The attraction is
  speed — such accounts often post before conventional outlets. The
  recommendation is **against** the specific platform originally proposed: there
  is no lawful API path for it, automated collection would breach its terms, and
  the trust profile is poor for an engine whose entire value proposition is
  traceable, verifiable claims. The underlying goal — earlier signal — is
  achievable through channels that *do* offer proper access, and should be gated
  behind account verification plus **corroboration by at least two independent
  sources** before anything reaches a brief.
- **Third-party memory library.** Evaluated and **declined**: it duplicates
  storage the project already has, adds dependency and supply-chain risk on a
  machine where compiled dependencies have already caused problems, and is not
  needed for v1.0. A native equivalent, built on the existing local database, is
  recorded as post-v1.0 work.

---

## 7. For discussion at the next review

- **The planned scope is complete.** Confirm that v1.0 is now the hardening and
  demo-rehearsal pass, rather than adding further capability.
- **The retrieval defect (§3)** — worth a few minutes. It is the clearest evidence
  this quarter for why the grounded-vs-inferred separation and the self-critique
  step earn their cost.
- **Multimodal scope.** Currently the article's lead image only. The natural next
  step is charts and document scans *inside* the article body, which is where the
  hard figures usually live — more valuable, and more expensive on CPU.
- **Fine-tuning remains deferred** (unchanged recommendation): it cannot be done on
  CPU, the dataset is still accumulating, and parameterisation has delivered the
  speed gains instead.
