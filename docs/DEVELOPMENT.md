# Development & Setup

---

## 1. Requirements

Written tersely on purpose — each line is a fact you need before the thing runs,
not a tour.

**The project.** A domain research-intelligence platform — not an autonomous
one; it runs when you run it. All twelve sprints have code, **856 checks pass
across eleven suites** (plus 20 frontend checks needing Node), and everything
is committed. The archive holds 83 documents and 365 claims. The binding
constraint is no longer corpus size: it is **measurement and over-refusal**.
See `docs/STATE.md §6` for the current next action.

**Runtime.** Python 3.12 with the venv at `intel_engine/venv`; Windows with
PowerShell as the shell (the Bash tool takes POSIX syntax, PowerShell does not —
they are not interchangeable); Docker Desktop for the database; Ollama serving
local models OpenAI-compatibly on `:11434`. No Node, no npm, **no build step** —
`npm run build` does not exist and would error.

**Models.** Four, all local, all CPU-pinned: `llama3.2-3b-cpu` for the frequent
cheap work (planning, screening, extraction), `llama3-cpu` for judgement and
prose, `moondream-cpu` for reading lead images, `nomic-embed-cpu` for search.
Every one needs `num_gpu 0` because this machine's CUDA runner reports an
invalid kernel image for the card and any model that tries to offload crashes
the run; that is not a preference, it is the constraint everything else routes
around. Build them from the Modelfiles below — the stock variants will crash.

**Database.** PostgreSQL 16 with PostGIS 3.4, in Docker, 18 tables, migrations
`0001` → `0010`. Run `alembic upgrade head` before the server; it is idempotent
and safe every time. Data lives in a named Docker volume
(`docker volume ls` to find it — the name is derived from the project folder),
so stopping or even removing the container loses nothing.

**Dependencies.** Pure-Python wherever possible, because Windows Smart App
Control on this machine blocks compiled extensions *dynamically* — `lxml` and
`_uuid_utils` have both been revoked mid-session after importing cleanly the
same day. **Verify any new dependency imports before writing code against it.**
Deliberately absent and staying absent: `chromadb` and `numpy` (measured: 51
packages, 10 compiled, and it bumps pydantic/uvicorn under a running service),
`pyarrow` via the `datasets` library, and `torch`/`unsloth` (training is offline
on rented hardware by design).

**Configuration.** Copy `.env.example` to `.env` in the project root; the
defaults work and only `NEWS_API_KEY` is needed for fetching news. Two values
not to change casually: `EXTRACTOR_MODEL` must stay on the 3B (the 8B was
measured slower *and* worse — §5), and `FULLTEXT_CHARS=2000` is the single
cheapest quality lever in the system, currently capping analysis and retrieval
alike.

**Operational limits.** One web-fetching run at a time — two on a
processor-only box contend for the same cores and both crawl, so `/api/run`
returns `429` rather than pretending otherwise. Warm the models with one
throwaway query first; the first run of the day pays a cold-load tax that has
been measured at 150s on the planner alone. Budget roughly 8 minutes for a
two-source `/api/run`, 45–90 seconds for `/api/research`, 40–60 for `/api/ask`.

**Not required.** A GPU (for inference — it is required for Sprint 10 training,
which is why that is blocked), a network connection for `/api/ask` and
`/api/research`, any API key at all for the local-only paths, and any build
tooling whatsoever.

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

Nine executable suites, 506 checks. Plain scripts rather than pytest — this
project has no test runner and adding one is a separate decision. Each exits
non-zero on failure, so they wire into CI unchanged.

```bash
cd intel_engine
venv\Scripts\python.exe -m tests.test_sprint1_storage       #  31 checks
venv\Scripts\python.exe -m tests.test_sprint2_ingestion     #  67 checks
venv\Scripts\python.exe -m tests.test_sprint3_intelligence  #  77 checks
venv\Scripts\python.exe -m tests.test_sprint4_retrieval     #  66 checks (4 and 5)
venv\Scripts\python.exe -m tests.test_sprint6_agents        #  52 checks
venv\Scripts\python.exe -m tests.test_sprint7_scoring       #  45 checks
venv\Scripts\python.exe -m tests.test_sprint8_geo_analytics #  46 checks
venv\Scripts\python.exe -m tests.test_sprint9_dataset       #  57 checks
venv\Scripts\python.exe -m tests.test_sprint10_finetune     #  65 checks
```

Sprints 1, 3, 4, 8 and 9 need the database up; 6, 7 and 10 do not.

**No test calls a model.** Everything a model would decide is stubbed, so the
suites test what the *code* guarantees and never change their verdict based on
what a model happened to say that day. That is also why the Sprint 9 leakage
check runs against 40 synthetic documents rather than the live corpus — the real
corpus refuses to split, so it could never exercise the path that leaks.

They create rows under dedicated prefixes (`t1_`, `sprint2-test`, `t3_`,
`t3m_`, `sprint4-test`, `t9-probe`) and clean up after themselves. Point
`DATABASE_URL` at a scratch database if you care about the contents.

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
