# Development & Setup

---

## 1. Prerequisites

| | |
|---|---|
| Python | 3.12, with the venv at `intel_engine/venv` |
| Docker Desktop | for PostgreSQL + PostGIS |
| Ollama | local models, OpenAI-compatible on `:11434` |

### Models

```bash
ollama pull llama3          # then create the CPU-pinned variants
ollama pull llama3.2:3b
ollama pull moondream
ollama create llama3-cpu       -f models/llama3-cpu.Modelfile
ollama create llama3.2-3b-cpu  -f models/llama3.2-3b-cpu.Modelfile
ollama create moondream-cpu    -f models/moondream-cpu.Modelfile

ollama pull nomic-embed-text                                   # Sprint 4
ollama create nomic-embed-cpu -f models/nomic-embed-cpu.Modelfile
```

**The embedder MUST be the CPU-pinned variant.** Stock `nomic-embed-text`
crashes the runner outright on this machine — `llama-server process has
terminated: exit status 0xc0000409` (stack-based buffer overrun) on both
`/api/embeddings` and `/api/embed`. Same root cause as the broken GPU runner.
`nomic-embed-cpu` returns 768-dim vectors in ~2s.

CPU-pinned (`num_gpu 0`) because this machine's GPU runner is broken — the CUDA
kernel image is invalid for the card, and any model attempting to offload
crashes the run.

---

## 2. Running it

```bash
# 1. database
docker compose up -d

# 2. schema
cd intel_engine
venv\Scripts\python.exe -m alembic upgrade head

# 3. server
venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`.

`run_demo.ps1` does steps 3 and opens the browser. **There is no build step** —
the dashboard is zero-dependency vanilla JS served from `static/`. `npm run
build` does not exist and would error.

### Indexing for semantic search

```bash
venv\Scripts\python.exe -m index_corpus --dry-run      # chunk and report only
venv\Scripts\python.exe -m index_corpus --limit 50     # chunk + embed
```

Roughly 1–2s per chunk, CPU-pinned. Interruptible: documents commit one at a
time, so stopping half way leaves a smaller index, never a corrupt one.

### Ingestion

```bash
venv\Scripts\python.exe -m ingest --dry-run       # fetch and report, write nothing
venv\Scripts\python.exe -m ingest --limit 4       # fetch and persist
```

Scheduled sweeps are **off by default** (`INGEST_SCHEDULE_ENABLED=0`): a sweep
firing mid-demo competes with local inference for the same cores.

---

## 3. Tests

Five executable suites. Plain scripts rather than pytest — this project has no
test runner, and adding one is a separate decision. Each exits non-zero on
failure, so they wire into CI unchanged.

```bash
cd intel_engine
venv\Scripts\python.exe -m tests.test_sprint1_storage       # 31 checks
venv\Scripts\python.exe -m tests.test_sprint2_ingestion     # 67 checks
venv\Scripts\python.exe -m tests.test_sprint3_intelligence  # 77 checks
venv\Scripts\python.exe -m tests.test_sprint4_retrieval     # 66 checks (4 and 5)
venv\Scripts\python.exe -m tests.test_sprint6_agents        # 52 checks
```

Sprints 1, 3 and 4 need the database up; Sprint 6 does not. **No test calls a model** — everything a
model would decide is stubbed, so the suites test what the *code* guarantees and
do not change their verdict based on what a model says on the day.

They create rows under dedicated prefixes (`t1_`, `sprint2-test`, `t3_`) and
clean up after themselves. Point `DATABASE_URL` at a scratch database if you
care about the contents.

---

## 4. Dependency policy

**Pure-Python wherever possible.** Windows Smart App Control on the development
machine blocks compiled extensions, and it does so *dynamically*:

> `trafilatura` was adopted on measured evidence (16,996 characters extracted
> from a government page where the built-in extractor got 1,400). Hours later
> SAC blocked its compiled `lxml` — *"DLL load failed while importing
> _elementpath: An Application Control policy has blocked this file"* — after it
> had imported cleanly the same day.

A dependency that can be revoked under you is not one this project can carry. It
was removed; the stdlib replacement measured **better** on the pages in use.

**Verify every new dependency imports before writing code against it.**
`psycopg[binary]` was checked this way on day one of Sprint 1 and passed.

Current additions beyond v1: `SQLAlchemy`, `alembic`, `psycopg[binary]`,
`GeoAlchemy2`, `feedparser`, `pypdf`, `APScheduler`. No new dependency in
Sprint 3 except `GeoAlchemy2`.

---

## 5. Configuration

See `.env.example`. The values that matter most:

```bash
DATABASE_URL=postgresql+psycopg://research:...@127.0.0.1:5432/research_intel
POSTGRES_PASSWORD=...          # must match DATABASE_URL

EXTRACTOR_MODEL=llama3.2-3b-cpu   # do NOT "upgrade" — see the note below
CRITIC_MODEL=llama3-cpu
REASONER_MODEL=llama3-cpu
VISION_MODEL=moondream-cpu

DECISION_ENABLED=1
DECISION_PROVIDER=local-logit
DECISION_HIGH_CONFIDENCE=0.75
```

A hosted fallback seam exists and is still wired: if the local reasoner fails,
`REASONER_FALLBACK_PROVIDER=sarvam` takes over (`SARVAM_BASE_URL`,
`SARVAM_API_KEY`). Because it is served over an OpenAI-compatible API, pointing a
role at a local server or a fine-tuned checkpoint instead is a configuration
change with no code change. The fully-local path is the default.

**Do not move the extractor to the 8B.** Measured over three trials: query
planning is slower (5.8s vs 3.0s median) *and worse* — the 8B fragments a topic
into generic terms where the 3B keeps it whole, which starved the relevance gate
to 1 source of 3 in a full run. Note extraction is identical (same institutions,
every trial) for 2.6× the time.

---

## 6. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `connection refused` at 5432 | database down | `docker compose up -d` |
| `relation ... does not exist` | schema missing | `alembic upgrade head` |
| `Local model server is not reachable` | Ollama down | start Ollama, wait ~10s |
| `The configured model is not installed` | `.env` names a model not pulled | `ollama list`, fix the name |
| Everything crawls | orphaned inference | `ollama ps`, restart Ollama |
| Decision layer `available: false` | Ollama down, or the endpoint returns no logprobs | check `/api/intelligence/decisions` |

A run can no longer hang: any unexpected failure ends it with a terminal status
and an actionable message.

---

## 7. Repository conventions

* **Branches** — `main` is the stable demo. Sprint work happens on its own
  branch (`v2-platform`, `sprint-3-intelligence`).
* **Commits** — one logical milestone each; the message records what was
  measured, not only what was written.
* **Before every commit** — a safety scrub for forbidden terms and a check that
  no `.env`, `.db` or `.pyc` is staged. The repository is private and contains
  no secrets; `.env` is gitignored.
* **Migrations** — always test `downgrade` then `upgrade` again, and confirm
  autogenerate reports zero drift afterwards.
