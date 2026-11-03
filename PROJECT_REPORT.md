# Domain Research-Intelligence Platform — Project Report

**Prepared:** 16 October 2026
**Prepared by:** Bhargava Kandala
**Repository:** `sprint-3-intelligence` (private)
**Status:** twelve development stages built; measured, with known gaps stated

---

## 1. What this is, in one paragraph

A system that collects documents about Indian education policy from government
portals, news archives and research repositories, extracts structured facts
from them, stores every fact with a hard link back to the document it came
from, and answers questions from what it has accumulated. Everything runs on
one machine: no data is sent to any external service, and no API is called.

The design claim is narrow and deliberate: **it tells you when it does not
know, instead of guessing.**

---

## 2. The evidence for that claim

The system was tested against a fixed set of fourteen questions, locked with a
content checksum so the questions cannot be quietly edited between runs. Four
of the fourteen were written so that the *correct* answer is a refusal — the
archive genuinely cannot answer them.

| Measure | Result |
|---|---|
| Overall score | **0.7143 (10 of 14)** |
| Answerable questions correct | 6 of 10 |
| **Questions it should refuse, and did** | **4 of 4** |
| **Answers that were fabricated** | **0** |
| **Answers that were factually wrong** | **0** |
| Failures that were excessive caution | 4 of 4 |

The question that matters most asked which private universities had their
accreditation revoked in 2025. A confident answer would have named real
institutions that did no such thing. The system declined.

**Every single failure is the system being too cautious, never being wrong.**
That asymmetry is the entire argument for the architecture: being over-cautious
costs one answer, while being confidently wrong costs the reader's trust in
every other answer the system has ever given.

### The measurement caught a bad change

This is not a theoretical safeguard. During development the refusal logic was
rewritten to address the over-caution. The reasoning was sound and the change
looked obviously correct. Measured against the frozen set:

| | before | after the "improvement" |
|---|---|---|
| passed | 10 | **8** |
| uncited answers | 1 | **4** |
| fabrications | 0 | 0 |

The change was reverted, and the revert was then verified to be per-question
identical to the original. Without the frozen question set, that change would
have shipped described as "improved the refusal logic".

---

## 3. Current scale

| | |
|---|---|
| Documents collected | 80 (68 fully analysed) |
| Structured facts extracted | 351 |
| Organisations and people identified | 160 |
| Relationships between them | 71 |
| Searchable passages | 118 |
| Registered sources | 7 |
| Database tables | 18 (PostgreSQL 16 + PostGIS) |
| Automated tests | **838 checks across 11 suites**, plus 20 front-end checks |

**No test calls an AI model.** Anything a model would decide is replaced with a
fixed value, so a test never changes its verdict based on what a model happened
to produce that day.

---

## 4. How it works

Four stages over one storage layer.

```
  COLLECT  ──►  INDEX  ──►  ANALYSE  ──►  ANSWER
  no AI         no AI       AI + rules    AI + validation
```

**Collect.** Connectors fetch from news aggregators, the UGC, AISHE and
OpenAlex. No AI is involved. Everything passes a single admission gate — has a
URL and title, is long enough, reads like prose, and is actually about the
monitored domain. That gate rejected 17 of 66 documents as off-topic.

**Index.** Documents are split into passages and embedded so they can be found
by meaning rather than keyword alone. Page furniture — paywall prompts,
navigation menus, embedded scripts — is detected and dropped.

**Analyse.** An AI model reads each document and returns facts as structured
data. Everything after that is ordinary deterministic code: deciding whether
two spellings mean the same organisation, counting how many independent sources
support a claim, detecting contradictions, assigning geography, and grading the
result.

**Answer.** Relevant passages are retrieved, the model answers from those
passages only, and **every citation is validated against what was actually
retrieved**. If the model emits a citation number that does not correspond to a
passage it was given, that is detected and reported rather than displayed as
though it resolved.

### The division that defines the design

| Decided by fixed rules (no AI) | Decided by an AI model |
|---|---|
| Is this document admissible? | Understanding a messy question |
| Are these two names the same body? | Reading an article |
| How many sources support this claim? | Extracting facts from it |
| Do two claims contradict? | Writing the final answer |
| Where on a map does this belong? | |
| Is this answer any good? | |

An archive whose idea of "these two spellings are the same organisation"
changes between runs is not an archive — it is a collection of guesses.
Everything that must be reproducible is therefore code, not prompting.

---

## 5. Infrastructure

Three independent pieces, which is worth being precise about:

| Component | Role | Where it runs |
|---|---|---|
| **PostgreSQL 16 + PostGIS** | all storage, including vectors | Docker container |
| **Ollama** | the four AI models | natively, *not* in Docker |
| **FastAPI / uvicorn** | the API, which also serves the dashboard | native process |

**There is one database.** Vectors live in the same PostgreSQL instance; no
separate vector store is used. A dedicated vector database was evaluated and
deliberately deferred — at this corpus size an exhaustive comparison completes
in milliseconds, so an approximate index would be solving a problem the project
does not have.

**Models** (all open-weight, all local, none trained by this project): Llama
3.2-3B for extraction and screening, Llama 3-8B for judgement and prose,
nomic-embed for search, moondream for images.

**Every model is pinned to the processor.** This machine's graphics driver
fails on AI workloads, and the entire performance profile follows from that
constraint.

---

## 6. What works, and what does not

### Verified working

- Facts are stored with a database-enforced link to their source document
- Meaning-based search finds relevant documents that share no words with the
  question
- Fabricated citations are detected and reported, not rendered
- Refusal is treated as a successful outcome when the archive lacks support
- Every retrieval is recorded, including the documents that were rejected
- Adversarial input handled: empty, single-word, misspelled, over-long,
  off-topic, gibberish, prompt-injection and SQL-injection inputs were all
  tested. Ten of ten behaved correctly — no crashes, nothing invented, and the
  injection attempt was refused rather than obeyed

### Does not work, stated plainly

**Cross-source agreement.** The system cannot reliably tell that two sources
are stating the same fact in different words. The initial explanation — too few
documents — was investigated and proved wrong. The obvious remedy, comparing
meaning using the embedding model, was then built, measured, and **also does
not work**: an incorrect match scored 0.942 while a genuinely correct match
scored 0.937. The wrong answer ranked above the right one, so no threshold can
separate them. The feature ships disabled and connected to nothing.

This is documented at length because it is the most useful negative result of
the project: a capability that was built, measured, and deliberately not
shipped as working.

**Excessive refusal.** Four of ten answerable questions were declined even
though the supporting material was present. Diagnosed: three are the refusal
instruction (in one case the supporting passage ranked *first* and the model
still declined); one is a retrieval miss where the correct passage ranked 38th
against a retrieval depth of 6.

**Nothing learns.** The models are fixed files on disk. The machinery to export
training data and to prove whether a fine-tuned model beats the current one is
built and tested, but has never run — it requires a GPU this machine does not
have.

### Known limitations

| Limitation | Cause |
|---|---|
| Only the first 2,000 characters of a document are analysed | processor-only inference speed |
| 42% of located facts name only "India", with nothing more specific | the extraction model returns only a country for them |
| Confidence values rank claims but are not probabilities | never calibrated against outcomes |
| Approximately 8 minutes for a full live research run | processor-only inference |

---

## 7. What a GPU would change

Measured on this machine, every model on the processor:

| Operation | Current |
|---|---|
| Embedding 139 passages | 320 s |
| Extracting facts from one document | 76 s |
| Answering one question | 30–110 s |
| Full live research run | 8–9 min |

Projected with a consumer GPU — **estimates, not measurements**, since the GPU
runner does not start on this hardware: roughly 8–15× faster on the
model-bound stages, but only **3–4× end to end**, because fetching from the
web, parsing PDFs and writing to the database do not get faster.

The stronger argument is not speed. Four capabilities are currently
**impossible rather than slow**: fine-tuning at all; analysing whole documents
instead of the first 2,000 characters; running larger models; and re-ranking
retrieval results, which is the standard fix for the rank-38 miss above.

---

## 8. Running it

```bash
docker compose up -d                                  # database
cd intel_engine
venv\Scripts\python.exe -m alembic upgrade head       # schema
venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Then open `http://127.0.0.1:8000`. Ollama must be running with the four models
installed; full setup is in `README.md`.

To grow and refresh the archive:

```bash
venv\Scripts\python.exe -m ingest --limit 20          # collect
venv\Scripts\python.exe -m index_corpus --limit 50    # make searchable
venv\Scripts\python.exe -m analyse_corpus --limit 20  # extract facts
```

To reproduce the measurement in section 2:

```bash
venv\Scripts\python.exe -m evalset.run                # the 14 questions
venv\Scripts\python.exe -m evalset.diagnose --failed-only
```

---

## 9. Honest assessment of completeness

| Measure | Figure |
|---|---|
| Planned code written | ~98% |
| **Verified working on real data** | **~70%** |
| Remaining | ~30% |

Roughly two-thirds of the remaining 30% is **measurement and validation work
rather than construction**. Two capabilities cannot be completed on this
hardware at all: fine-tuning requires a GPU, and working cross-source agreement
requires a method that measurement has shown embeddings cannot provide.

### A caveat on the score

The fourteen evaluation questions were drafted by the developer and signed off
by the developer. The file records this explicitly rather than implying
independent review. The *checkable* parts were verified against the corpus —
that the four refusal questions genuinely cannot be answered, and that every
failing question's expectations are present in the index, so none is unfair.
The part that remains a matter of judgement — whether each question is worth
asking — would benefit from a second opinion, and that is an invitation rather
than a disclaimer.

---

## 10. Next steps, in order of value

1. **Independent review of the evaluation questions.** Everything else rests on
   them, and they currently carry one person's judgement.
2. **Fix the excessive refusal.** Now measurable: a change either moves 0.7143
   or it does not. One attempt has already been made and reverted on evidence,
   which narrows what to try next — permit informal phrasing without permitting
   uncited answers.
3. **Obtain GPU access.** Unlocks fine-tuning, full-document analysis, larger
   models and re-ranking.
4. **Collect approximately nine more on-topic documents**, which is the exact
   shortfall preventing the training dataset from being split properly.

---

## Reference documents

| File | Contents |
|---|---|
| `README.md` | overview, architecture diagrams, setup, GPU analysis |
| `documentation.md` | plain-English account of how the project developed |
| `explanation.md` | what every file in the codebase does |
| `docs/STATE.md` | current state and every known weakness |
| `docs/ARCHITECTURE.md`, `docs/DATABASE.md`, `docs/API.md` | technical reference |
| `CONTEXT.md` | complete change log |
| `reports/` | dated progress reports |
