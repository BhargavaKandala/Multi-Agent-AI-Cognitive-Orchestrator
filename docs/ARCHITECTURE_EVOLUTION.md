
# Architecture Review & Evolution Roadmap
## Autonomous Research Engine (v1.0.2) → Domain Research-Intelligence Platform (v2)

**Prepared:** 16 September 2026
**Status:** design document — no implementation
**Domain for v2:** Educational Policy in India (fixed domain, continuously monitored)

**Decisions taken before writing this document:**

| Decision | Choice | Rationale |
|---|---|---|
| Relational database | **PostgreSQL + PostGIS from Sprint 1** | True spatial types and indexes; correct long-term answer for a geography-first platform |
| Vector store | **ChromaDB** | Chosen by the developer; simple local persistence, no server to run |
| Dashboard | **Instrument-grade, vendored libraries, no build step** | Preserves the one-command demo and offline operation; rejects the landing-page aesthetic as wrong for an analyst tool |
| Work location | **`v2-platform` branch** | `main` stays demo-able at v1.0.2 throughout |

---

# 0. Verdict

**The existing architecture does not need replacing. It needs extending.**

v1 already implements — correctly and with measured evidence — five of the hardest
things v2 needs: a deterministic/cognitive boundary, a model-agnostic provider
seam, a cyclic critic loop in LangGraph, cross-source synthesis with enforced
citations, and provenance-tracked persistence. About **70% of the existing 2,330
lines survive into v2**, most of it unchanged.

What actually changes is *shape*, not *substance*:

| v1 is… | v2 must be… |
|---|---|
| **Query-driven** — a user asks, the engine answers, the run ends | **Domain-driven** — the engine continuously accumulates knowledge about one domain |
| **Stateless between runs** — each run re-fetches the world | **Stateful** — each run adds to a knowledge base the next run retrieves from |
| **One generalist graph** run per article | **Specialist agents** with distinct responsibilities |
| **Text + one image per source** | **Heterogeneous sources**: gov portals, PDFs, research papers, datasets |
| **No geography** | **Geography as a first-class dimension** |
| **No memory of quality** | **Every cycle scored and stored** as future training data |

The single most important structural change: **v1 has no retrieval from its own
accumulated knowledge.** `store.py` writes but is only read as an offline
fallback. v2 turns that store into the system's memory. That is what RAG means
here, and it is the spine of Sprints 1–5.

---

# 1. Target Architecture

```
                         ┌──────────────────────────────────────────┐
                         │          SCHEDULER / TASK QUEUE          │
                         │  domain sweeps · parallel research tasks │
                         └───────────────┬──────────────────────────┘
                                         │
        ┌────────────────────────────────▼─────────────────────────────────┐
        │                  DETERMINISTIC LAYER (no LLM)                    │
        │                                                                  │
        │  connectors/          normalise/        geo/          store/     │
        │  ├ gov_portal          ├ dedupe          ├ gazetteer   ├ pg      │
        │  ├ gov_reports (PDF)   ├ clean           ├ resolver    ├ chroma  │
        │  ├ news (v1 pipeline)  ├ chunk           └ geocode     └ files   │
        │  ├ research_papers     └ extract_meta                            │
        │  ├ datasets                                                      │
        │  └ institutions                                                  │
        └────────────────────────────────┬─────────────────────────────────┘
                                         │  documents + chunks + entities
                    ┌────────────────────▼────────────────────┐
                    │           KNOWLEDGE BASE                │
                    │                                         │
                    │  PostgreSQL + PostGIS     ChromaDB      │
                    │  ── facts, structure ──   ── meaning ── │
                    │  documents, entities,     chunk vectors │
                    │  regions, policies,       + metadata    │
                    │  relations, provenance,   filters       │
                    │  runs, evaluations                      │
                    └────────────────────┬────────────────────┘
                                         │  RAG retrieval
        ┌────────────────────────────────▼─────────────────────────────────┐
        │              COGNITIVE LAYER — LangGraph orchestration           │
        │                                                                  │
        │   Planner → Retriever → Researcher → Analyst → Verifier ─┐       │
        │                              ▲                           │       │
        │                              └──── revise (bounded) ─────┘       │
        │                                        │ pass                    │
        │                              Synthesiser → Scorer                │
        └────────────────────────────────┬─────────────────────────────────┘
                                         │  briefs + scores + traces
                    ┌────────────────────▼────────────────────┐
                    │   FastAPI service layer (v1, extended)  │
                    └────────────────────┬────────────────────┘
                                         │
                    ┌────────────────────▼────────────────────┐
                    │  DASHBOARD  maps · trends · entities ·  │
                    │  source explorer · evidence · quality   │
                    └─────────────────────────────────────────┘
```

**The boundary that must not blur** (inherited from v1, and the reason v1 was
debuggable): *everything above the Knowledge Base is deterministic; everything
below it is non-deterministic.* Retrieval, geocoding, deduplication, chunking and
scoring arithmetic are plain Python. Only interpretation is model work.

---

# 2. Data Flow

## 2.1 Ingestion (continuous, scheduled, no LLM)

```
connector → raw payload
  → normalise  (clean text, extract PDF/HTML, strip boilerplate)
  → validate   (is this prose? is it a wall/paywall? — v1's _looks_like_prose)
  → dedupe     (URL hash + title fingerprint + content simhash)
  → metadata   (published_at, publisher, doc_type, authority_tier)
  → geo-tag    (gazetteer match → region_ids + point geometry)
  → PERSIST    → PostgreSQL `documents` (+ `document_regions`)
  → chunk      (600–900 tokens, 15% overlap, respecting headings)
  → embed      (nomic-embed-text via Ollama — already installed)
  → PERSIST    → ChromaDB (vector + {document_id, chunk_id, region_ids, doc_type, date})
```

Ingestion **never** calls a reasoning model. This matters: it keeps the expensive,
continuous part cheap, and it means a bad LLM day cannot corrupt the knowledge base.

## 2.2 Research cycle (triggered, parallel, LLM)

```
research task (topic within the domain)
  → Planner      decomposes into sub-questions + retrieval filters
  → Retriever    hybrid search (vector + SQL filters) → evidence set with provenance
  → Researcher   structured findings per evidence group  (each claim → chunk_id)
  → Analyst      narrative analysis answering the task
  → Verifier     grades: grounding, citation validity, coverage, contradiction
       ↳ fail → back to Researcher/Analyst with specific defects (bounded retries)
  → Synthesiser  final brief, every claim cited to a chunk_id
  → Scorer       deterministic quality score + stored trace
  → PERSIST      runs, findings, briefs, evaluations, (task, evidence, output, score)
```

---

# 3. Agent Responsibilities

Six specialists replace v1's two-node graph. Each has **one job, one output
schema, one failure mode** — that is what makes them individually testable.

| Agent | Input | Output | Model class | Why separate |
|---|---|---|---|---|
| **Planner** | research task + domain ontology | sub-questions, retrieval filters (region/date/doc_type) | SLM | Cheap, high-frequency, structural. v1 proved a 3B plans *better* than an 8B here |
| **Retriever** | sub-questions + filters | ranked evidence set with `chunk_id` provenance | **none (deterministic)** | Retrieval is search, not reasoning. Keeping it LLM-free makes it measurable (recall@k) |
| **Researcher** | evidence chunks | structured findings, each tied to `chunk_id` | SLM | Extraction, not judgement. Schema-constrained |
| **Analyst** | findings + task | narrative analysis | LLM | Prose quality and reasoning depth |
| **Verifier** | analysis + evidence | pass/fail + specific defects + sub-scores | LLM | Judgement role. v1 measured that a 3B over-flags here — must stay large |
| **Synthesiser** | verified analysis + findings | final cited brief | LLM | Cross-source consolidation (v1's `synthesize_across_sources`, generalised) |
| **Scorer** | brief + evidence + verdict | numeric quality record | **none (deterministic)** | A reward computed by an LLM is not a measurement. See §6 |

**Two of the seven are deliberately not agents.** Retriever and Scorer are plain
code. Resisting the urge to make everything an LLM is the main thing that will keep
v2 debuggable.

---

# 4. Database Design — what goes where

This is the question that decides whether the platform works. The rule:

> **PostgreSQL stores what is TRUE and STRUCTURED.
> ChromaDB stores what is SIMILAR and UNSTRUCTURED.
> Postgres is the source of truth; Chroma is an index that can be rebuilt from it.**

If you ever cannot answer "could I delete Chroma and regenerate it?" with *yes*,
something is in the wrong place.

## 4.1 PostgreSQL (source of truth)

| Table | Holds | Notes |
|---|---|---|
| `sources` | connector registry: name, base URL, authority tier, licence, crawl policy | Authority tier drives evidence weighting |
| `documents` | one row per retrieved item: url, title, publisher, `doc_type`, `published_at`, `retrieved_at`, `content_hash`, raw text location | Extends v1's `documents` |
| `chunks` | chunk_id, document_id, ordinal, char range, token count, `embedding_id` | The join key between Postgres and Chroma |
| `entities` | canonical actors: institutions, ministries, schemes, officials, programmes | Typed; `entity_type` enum |
| `entity_aliases` | surface forms → canonical entity | Solves v1's "Indian Government"/"India government" problem permanently |
| `regions` | **country → state → district → city hierarchy**, with geometry | See §5 |
| `document_regions` | document ↔ region, with `mention_count`, `confidence`, `extraction_method` | Many-to-many. The heart of geographic analytics |
| `document_entities` | document ↔ entity, with role and confidence | |
| `policies` | canonical policy/scheme records: name, issuing body, dates, status | The domain's primary object |
| `policy_regions` | policy ↔ region, with `relationship_type` (targets / implements / affected_by) | |
| `relations` | typed subject–predicate–object edges between entities/policies/regions | The knowledge graph, in SQL |
| `runs` | research task, parameters, timing, status | Extends v1's run concept |
| `findings` | structured research output, `chunk_id` provenance | Extends v1's `findings` |
| `briefs` | final synthesis text, revision count | |
| `citations` | brief ↔ chunk_id, with claim text | Makes citation validity *checkable*, not just displayed |
| `evaluations` | per-run scores: grounding, citation validity, coverage, contradiction, composite | The reward store (§6) |

## 4.2 ChromaDB (semantic index)

**One collection**, `domain_chunks`. Each record:

```
id:        chunk_id                       (same key as Postgres `chunks.chunk_id`)
embedding: nomic-embed-text vector
document:  the chunk text
metadata:  {
  document_id, doc_type, publisher, authority_tier,
  published_at (ISO date string, for range filters),
  region_ids  (flattened string — Chroma metadata is scalar-only),
  state_code, entity_ids, language
}
```

**What must NEVER live only in Chroma:** provenance, relationships, geography,
scores, canonical entities. Chroma metadata is denormalised *copies* for
filtering — the truth stays in Postgres.

> **Worth knowing:** because you are already running PostgreSQL, **pgvector**
> would let you drop ChromaDB entirely and do vector search *inside* the same
> database — one datastore, real joins between vectors and geography, no sync
> problem. ChromaDB is the easier start and is a fine choice; design the
> retriever behind a small interface (`retrieve(query, filters) -> [chunk_id]`)
> so swapping is a one-file change if the sync ever becomes annoying.

---

# 5. Geographic Modelling

Geography must be **normalised entities, not strings on a document.** "Kerala"
written on 40 documents must be *one row* that all 40 point to — otherwise every
one of your five questions becomes a fuzzy text search.

## 5.1 The `regions` table

```sql
CREATE TABLE regions (
    region_id     BIGSERIAL PRIMARY KEY,
    parent_id     BIGINT REFERENCES regions(region_id),   -- hierarchy
    level         TEXT NOT NULL,        -- country | state | division | district | city | institution
    name          TEXT NOT NULL,
    code          TEXT,                 -- LGD / census / ISO-3166-2 code where one exists
    centroid      GEOGRAPHY(POINT, 4326),
    boundary      GEOGRAPHY(MULTIPOLYGON, 4326),          -- optional, from public shapefiles
    population    BIGINT,
    UNIQUE (level, name, parent_id)
);
CREATE INDEX regions_centroid_gix ON regions USING GIST (centroid);
CREATE INDEX regions_boundary_gix ON regions USING GIST (boundary);

CREATE TABLE region_aliases (                             -- "Orissa" → Odisha
    alias      TEXT PRIMARY KEY,
    region_id  BIGINT NOT NULL REFERENCES regions(region_id)
);
```

**Seed it from an authority, not from the LLM.** Use the official LGD
(Local Government Directory) state/district codes plus a public boundary
shapefile. Region resolution is then a deterministic gazetteer lookup —
fast, reproducible, and it cannot hallucinate a district.

## 5.2 The link tables (where the analytics actually live)

```sql
CREATE TABLE document_regions (
    document_id       BIGINT REFERENCES documents(document_id),
    region_id         BIGINT REFERENCES regions(region_id),
    mention_count     INT     NOT NULL DEFAULT 1,
    confidence        REAL    NOT NULL,
    extraction_method TEXT    NOT NULL,   -- gazetteer | metadata | coordinates | model
    PRIMARY KEY (document_id, region_id)
);

CREATE TABLE policy_regions (
    policy_id         BIGINT REFERENCES policies(policy_id),
    region_id         BIGINT REFERENCES regions(region_id),
    relationship_type TEXT NOT NULL,      -- targets | implements | affected_by | excluded
    PRIMARY KEY (policy_id, region_id, relationship_type)
);
```

`extraction_method` is not decoration — it lets the dashboard show *how* a
geographic claim was derived, and lets you exclude model-inferred geography from
a statistic when rigour matters.

## 5.3 Your five questions, answered

**1. Which Indian states receive the most policy attention?**
```sql
SELECT r.name, COUNT(DISTINCT d.document_id) AS docs,
       COUNT(DISTINCT pr.policy_id)          AS policies
FROM regions r
JOIN document_regions dr ON dr.region_id = r.region_id
JOIN documents d         ON d.document_id = dr.document_id
LEFT JOIN policy_regions pr ON pr.region_id = r.region_id
WHERE r.level = 'state' AND d.published_at >= NOW() - INTERVAL '12 months'
GROUP BY r.name ORDER BY docs DESC;
```

**2. Which regions does a particular policy affect?**
```sql
SELECT r.level, r.name, pr.relationship_type
FROM policy_regions pr JOIN regions r USING (region_id)
WHERE pr.policy_id = $1;
```

**3. What trends are visible geographically?** (state × month series → choropleth + sparklines)
```sql
SELECT r.name, date_trunc('month', d.published_at) AS month, COUNT(*) AS mentions
FROM documents d
JOIN document_regions dr ON dr.document_id = d.document_id
JOIN regions r ON r.region_id = dr.region_id AND r.level = 'state'
GROUP BY r.name, month ORDER BY month;
```

**4. Which institutions recur across different policies?** (v1's evidence map, generalised)
```sql
SELECT e.name, COUNT(DISTINCT pe.policy_id) AS policy_count
FROM entities e
JOIN policy_entities pe ON pe.entity_id = e.entity_id
WHERE e.entity_type = 'institution'
GROUP BY e.name HAVING COUNT(DISTINCT pe.policy_id) > 1
ORDER BY policy_count DESC;
```

**5. What relationships exist between policies, institutions, regions and outcomes?**
The `relations` table, traversed recursively:
```sql
WITH RECURSIVE graph(subject_id, predicate, object_id, depth) AS (
    SELECT subject_id, predicate, object_id, 1 FROM relations WHERE subject_id = $1
  UNION ALL
    SELECT r.subject_id, r.predicate, r.object_id, g.depth + 1
    FROM relations r JOIN graph g ON r.subject_id = g.object_id
    WHERE g.depth < 3
)
SELECT * FROM graph;
```

**Why PostGIS earns its place beyond these five:** "policies affecting districts
within 100 km of this institution", "regions with no coverage at all"
(anti-analysis — often the most interesting finding), and correct point-in-polygon
assignment when a document carries only coordinates.

---

# 6. RAG Flow

```
task/sub-question
   │
   ├─► [deterministic] build filter set
   │      doc_type ∈ {...}, published_at range, region_ids, authority_tier ≥ n
   │
   ├─► [Chroma]  vector search, top-k (k≈40) WITH metadata filters
   ├─► [Postgres] keyword/structured search over the same corpus (BM25 or trigram)
   │
   ├─► [deterministic] fuse (reciprocal rank fusion), then:
   │      · hydrate chunk_ids → full rows from Postgres (truth, not the copy)
   │      · diversity cap: max 3 chunks per document
   │      · authority weighting: gov primary > gov report > peer-reviewed > news
   │      · recency weighting where the sub-question is time-sensitive
   │      · drop below relevance floor  ← v1's relevance.py, reused
   │
   └─► evidence set (≈8–12 chunks) → Researcher
```

**Three rules that make RAG trustworthy here:**

1. **Hybrid, not pure vector.** Policy research is full of exact tokens — scheme
   names, section numbers, years. Vector search alone misses them.
2. **Hydrate from Postgres.** The model reasons over authoritative rows, never
   over the denormalised copy in Chroma metadata.
3. **Provenance is carried, not reconstructed.** Every chunk arrives with its
   `chunk_id`; every downstream claim cites one. This makes citation validity a
   **deterministic check** (§6), which is exactly what v1's Verifier lacked.

---

# 7. The Iterative Learning / Evaluation Loop

Your mentor's analogy maps cleanly:

| Mentor's concept | System equivalent |
|---|---|
| Input / data | Retrieved evidence set (RAG) |
| Essay / analysis | Researcher findings → Analyst narrative |
| Evaluation / feedback | Verifier verdict with *specific defects* |
| Improved analysis | Bounded revision loop (LangGraph cycle — **v1 already has this**) |
| Conclusion | Synthesiser's final cited brief |
| Reward / score | Scorer's composite quality record |
| Remembering the lesson | `(task, evidence, output, score)` persisted for training |

## 7.1 The score must be mostly deterministic

This is the part most teams get wrong. **An LLM grading its own output is not a
measurement.** Compute what can be computed:

| Component | How | Weight |
|---|---|---|
| **Citation validity** | Does every cited `chunk_id` exist and was it in the evidence set? *Pure code.* | 0.30 |
| **Grounding** | Fraction of claim sentences carrying a citation. *Pure code.* | 0.25 |
| **Coverage** | Fraction of the Planner's sub-questions addressed. *Pure code.* | 0.15 |
| **Contradiction** | Verifier-flagged conflicts vs evidence | 0.15 |
| **Revision count** | Fewer revisions = higher confidence. *Pure code.* | 0.05 |
| **Analyst quality** | Verifier's judgement of insight (the only subjective part) | 0.10 |

**75% of the score is arithmetic.** That is what makes it a defensible dataset
label later, and what lets you plot quality-over-time honestly on the dashboard.

## 7.2 What "reward" does and does not mean

It is **not** reinforcement learning. It is a **quality label** used for:
- dashboard trust signals ("this brief scored 0.82"),
- regression detection (did a prompt change make things worse?),
- and later, **rejection sampling**: keep only high-scoring examples as
  fine-tuning data (§10).

---

# 8. Agile Roadmap

Ten sprints. **Each ends with something demonstrable** — never a sprint whose
output is only "the schema exists".

---

## Sprint 1 — Persistent Data Architecture

- **Objective.** Replace the 2-table SQLite store with PostgreSQL + PostGIS, migrating v1's data without loss.
- **Architecture changes.** `store.py` → `storage/` package: `db.py` (connection/pool), `models.py` (schema), `repositories.py` (query API). Everything else talks to repositories, never raw SQL.
- **Files affected.** `store.py` (replaced), `api.py` (imports), `main.py` (imports). **Engine untouched.**
- **Technologies.** PostgreSQL 16 + PostGIS 3, SQLAlchemy 2.x Core, Alembic (migrations), **psycopg v3** *(pure-Python mode — avoids the compiled-wheel class that Smart App Control has blocked here; verify on day 1)*.
- **Schema.** `sources`, `documents`, `chunks`, `runs`, `findings`, `briefs`. Geographic and entity tables deferred to Sprint 3.
- **Agent changes.** None.
- **In/Out.** In: existing `engine.db`. Out: populated Postgres + a repeatable migration.
- **Testing.** Migration idempotency; round-trip fidelity vs SQLite; connection-failure path surfaces an actionable error (v1's `_explain` pattern); Alembic up/down.
- **Definition of Done.** v1 runs end-to-end against Postgres with **no behaviour change visible in the dashboard**, and `alembic upgrade head` builds the schema from empty.
- **Do NOT yet.** Entities, regions, vectors, new sources, new agents.

---

## Sprint 2 — Multi-Source Ingestion

- **Objective.** Move from "news on demand" to a scheduled, multi-connector ingestion pipeline for the fixed domain.
- **Architecture changes.** New `connectors/` package behind one interface: `fetch(since) -> [RawDocument]`. New `ingest.py` orchestrator (normalise → validate → dedupe → persist). Scheduler via APScheduler in-process.
- **Files affected.** `pipeline.py` → becomes `connectors/news.py` (its prose-validation and URL-resolution logic is *kept*); new `connectors/{gov_portal,gov_report_pdf,research_papers,datasets}.py`; new `ingest.py`.
- **Technologies.** `httpx`, `pypdf` or `pdfplumber` (PDF text), `feedparser`, OpenAlex / Crossref APIs for papers, `trafilatura` for boilerplate removal. **Check each dependency against SAC before adopting.**
- **Schema.** Populate `sources`; add `documents.doc_type`, `authority_tier`, `content_hash`, `licence`.
- **Agent changes.** None — ingestion is LLM-free by design.
- **In/Out.** In: connector configs. Out: a growing corpus with provenance.
- **Testing.** Per-connector fixture tests (recorded payloads, no live network in CI); dedupe across connectors; PDF extraction quality gate; robots.txt/ToS compliance check per source.
- **Definition of Done.** A scheduled sweep ingests from ≥4 heterogeneous source types, deduplicates across them, and the dashboard shows a corpus growing over time.
- **Do NOT yet.** Chunking, embeddings, geography, agent changes.

---

## Sprint 3 — Geographic Metadata & Entity Modelling

- **Objective.** Make geography and entities first-class, normalised, and queryable.
- **Architecture changes.** New `geo/` (gazetteer loader, resolver, geocoder) and `entities/` (canonicaliser, alias resolution).
- **Files affected.** `ingest.py` (adds geo + entity stages); new `geo/*.py`, `entities/*.py`.
- **Technologies.** LGD state/district codes, public boundary shapefiles, `shapely` + `geoalchemy2`, optional Nominatim for institution addresses **(respect its usage policy — cache aggressively)**.
- **Schema.** `regions`, `region_aliases`, `document_regions`, `entities`, `entity_aliases`, `document_entities`, `policies`, `policy_regions`, `policy_entities`, `relations`. GIST indexes.
- **Agent changes.** None. **Resolution is gazetteer-first, deterministic**; a model may *propose* a region only when the gazetteer fails, and it is stored with `extraction_method='model'` and lower confidence.
- **In/Out.** In: documents. Out: documents linked to regions and canonical entities.
- **Testing.** Gazetteer precision/recall on a hand-labelled set of 100 documents; alias resolution ("Orissa"→Odisha, "MHRD"→Ministry of Education); ambiguity handling (Hyderabad: Telangana vs Sindh); **all five §5.3 queries return correct results on seeded data**.
- **Definition of Done.** The five geographic questions in §5.3 execute and are verified against hand-labelled ground truth.
- **Do NOT yet.** Maps in the UI, vectors, RAG.

---

## Sprint 4 — Vector Store & Embeddings

- **Objective.** Make the corpus semantically searchable.
- **Architecture changes.** New `retrieval/` package: `chunker.py`, `embedder.py`, `vector_store.py` behind `VectorStore` interface (`upsert`, `query`) — **the seam that keeps pgvector a one-file swap**.
- **Files affected.** `ingest.py` (chunk + embed stage); new `retrieval/*`.
- **Technologies.** **ChromaDB** (persistent client), **`nomic-embed-text` via Ollama — already installed on this machine**, so no new model download and no new compiled dependency.
- **Schema.** `chunks` table populated with `embedding_id`; Chroma collection `domain_chunks` with the metadata in §4.2.
- **Agent changes.** None.
- **In/Out.** In: documents. Out: queryable vectors, `chunk_id`-joined to Postgres.
- **Testing.** Chunk-boundary sanity (no mid-sentence splits); **embedding determinism**; Postgres↔Chroma consistency check (every `chunk_id` in one exists in the other); **rebuild-from-Postgres drill** — delete Chroma, regenerate, confirm identical results; retrieval latency budget.
- **Definition of Done.** Semantic search over the corpus returns relevant chunks with correct provenance, **and Chroma can be destroyed and rebuilt from Postgres alone**.
- **Do NOT yet.** Wiring retrieval into the agents.

---

## Sprint 5 — RAG Integration

- **Objective.** Agents reason over retrieved evidence from the knowledge base instead of freshly-scraped articles.
- **Architecture changes.** New deterministic `Retriever` (hybrid search + fusion + weighting, §6). `EngineState` gains `evidence: list[EvidenceChunk]`. Research node reads evidence, not a single article.
- **Files affected.** `engine.py` (research/analysis nodes), `schema.py` (state + `EvidenceChunk`), new `retrieval/retriever.py`. **`relevance.py` is reused as the relevance floor.**
- **Technologies.** Reciprocal rank fusion; Postgres full-text (`tsvector`) or `pg_trgm` for the keyword arm.
- **Schema.** `citations` table (brief ↔ chunk_id ↔ claim text).
- **Agent changes.** Researcher and Analyst prompts now demand a `chunk_id` on every claim.
- **In/Out.** In: sub-question + filters. Out: evidence set → cited findings.
- **Testing.** **Retrieval recall@k against a hand-built gold set** (the single most valuable test in this project); citation validity 100% on a sample; ablation — hybrid vs vector-only, measured, not assumed.
- **Definition of Done.** A research task produces a brief where **every claim resolves to a real chunk**, checked programmatically.
- **Do NOT yet.** Splitting into specialist agents.

---

## Sprint 6 — Specialised Multi-Agent LangGraph Architecture

- **Objective.** Replace the two-node graph with the six-role architecture (§3), running tasks in parallel.
- **Architecture changes.** `agents/` package, one module per agent with its own prompt + output schema. LangGraph graph rebuilt with explicit state contracts. Parallel tasks via LangGraph's concurrency or a task queue.
- **Files affected.** `engine.py` → thin graph assembly; new `agents/{planner,researcher,analyst,verifier,synthesiser}.py`; `schema.py` (per-agent schemas).
- **Technologies.** LangGraph (existing), per-role model config extending v1's `get_llm(role)` seam — **no new provider code needed**.
- **Schema.** `runs` gains `task_type`, `parent_run_id` (sub-tasks), agent-level timing.
- **Agent changes.** This is the sprint. Keep v1's measured allocation: **SLM for Planner/Researcher, LLM for Analyst/Verifier/Synthesiser.**
- **In/Out.** In: research task. Out: multi-agent trace + brief.
- **Testing.** Each agent tested in isolation with fixture inputs; graph-level integration; **concurrency safety** (no shared mutable state); bounded-loop proof (cannot infinite-loop); **per-agent failure isolation** — one agent failing must not hang the run (v1's supervisor pattern applies).
- **Definition of Done.** Three research tasks run in parallel to completion, each with a full inspectable agent trace.
- **Do NOT yet.** Scoring, dataset generation.

---

## Sprint 7 — Verifier / Critic / Evaluation Loop

- **Objective.** Close the loop: grade every cycle, revise on failure, persist the score.
- **Architecture changes.** Verifier emits *structured defects*, not a boolean. New deterministic `scoring.py` (§7.1). Revision routing keyed to defect type (missing citation → back to Researcher; weak reasoning → back to Analyst).
- **Files affected.** `agents/verifier.py`, new `scoring.py`, `engine.py` (routing), `schema.py` (`Defect`, `Evaluation`).
- **Technologies.** None new.
- **Schema.** `evaluations` (per-component sub-scores + composite + revision count + timings).
- **Agent changes.** Verifier returns typed defects. Researcher/Analyst accept defect feedback (v1's `revise_note` pattern, generalised).
- **In/Out.** In: brief + evidence. Out: verdict, defects, composite score.
- **Testing.** **Deliberately fabricated briefs must be caught** (v1 proved this works); deliberately grounded briefs must pass (guarding the over-flagging failure v1 measured); score reproducibility on identical input; loop bound enforced.
- **Definition of Done.** Every run produces a stored evaluation, and quality-over-time is plottable.
- **Do NOT yet.** Fine-tuning, dataset export.

---

## Sprint 8 — Dashboard: Maps, Statistics, Source Exploration

- **Objective.** Turn the single-run console into a continuously-updating domain intelligence dashboard.
- **Architecture changes.** Multi-view dashboard: Domain Overview · Geographic · Trends · Entity Graph · Source Explorer · Quality. New read-only analytics API endpoints backed by SQL views.
- **Files affected.** `static/` (restructured), `api.py` (analytics endpoints), new `analytics/queries.py`.
- **Technologies.** **MapLibre GL JS** (maps, open-source, no API key), **uPlot** or **Chart.js** (trends), optionally **GSAP** for purposeful transitions. **All vendored into `static/vendor/` and served locally — no CDN, no npm, no build step, works offline.** Design system via `ui-ux-pro-max` + `motion-principles`. Reuse v1's token system and its measured motion rules (composite-only, ≤500 ms, reduced-motion safe).
- **Schema.** Materialised views for expensive aggregates (state × month counts), refreshed on ingest.
- **Agent changes.** None.
- **In/Out.** In: analytics API. Out: interactive dashboard.
- **Testing.** Query performance against a realistic corpus (10k+ docs); choropleth correctness vs the SQL it claims to show; **every visual element traceable to a source**; responsive at 1440/1024/768; accessibility (keyboard, contrast, reduced-motion).
- **Do NOT yet.** Real-time streaming, multi-user auth.
- **Explicitly rejected:** the landing-page/scroll-jacking aesthetic. This is an instrument. Every pixel should be information or navigation.

---

## Sprint 9 — Dataset Generation & Evaluation

- **Objective.** Turn accumulated research cycles into a clean, versioned, train-ready dataset.
- **Architecture changes.** New `dataset/` package: exporter, quality filter, deduplicator, splitter, dataset card generator.
- **Files affected.** New `dataset/*.py`; a CLI export command.
- **Technologies.** JSONL, `datasets` library (optional), a hashing dedupe.
- **Schema.** `dataset_versions` (snapshot id, filter criteria, counts, date) for reproducibility.
- **Agent changes.** None.
- **In/Out.** In: runs + evaluations. Out: versioned JSONL + a dataset card.
- **Testing.** **Leakage check — no document appears in both train and validation**; score-distribution sanity; format validation; human review of a 30-example sample (non-negotiable).
- **Definition of Done.** A reproducible, documented dataset with a declared quality floor, and an honest count of how many examples actually cleared it.
- **Do NOT yet.** Training.

---

## Sprint 10 — Fine-Tuning Experiment

- **Objective.** Test — not assume — whether a fine-tuned small model beats the current prompt-engineered one on one specific task.
- **Architecture changes.** None in the platform. Training is **offline, on rented GPU**. The result plugs into the existing `get_llm(role)` seam.
- **Technologies.** Unsloth or Axolotl, QLoRA (4-bit), rented A100/L4. Export to GGUF → serve via Ollama, exactly like every current model.
- **Testing.** **Held-out evaluation against the current prompt-only baseline, same scorer, same tasks.** Adopt only if it wins.
- **Definition of Done.** A measured comparison with a clear verdict — *including the verdict "not worth it"*, which is a legitimate and valuable outcome.
- **Do NOT yet.** Training the Analyst or Verifier. Pick the **narrowest, highest-volume, most repetitive** role — the Researcher's extraction task.

---

# 9. Architecture Delta: Current System → Target System

| Component | v1.0.2 today | v2 target | Verdict |
|---|---|---|---|
| **Service layer** | FastAPI, background threads, in-memory runs, guardrail chokepoint | Same + analytics endpoints + task queue | **KEEP** — extend |
| **Deterministic/cognitive boundary** | Enforced and documented | Same, extended to ingestion | **KEEP** — this is the crown jewel |
| **Provider seam** (`get_llm(role)`) | 4 roles, any OpenAI-compatible backend | 6 roles, same mechanism | **KEEP** — zero change needed |
| **Model roster + class derivation** | `model_class()`, published via `/api/health` | Same, more roles | **KEEP** |
| **Retrieval** | `pipeline.py`: RSS + NewsAPI, aggregator resolution, prose validation | Becomes `connectors/news.py`; logic retained verbatim | **KEEP the logic, MOVE the file** |
| **Prose/wall validation** | `_looks_like_prose`, wall markers | Applies to every connector | **KEEP** — promote to shared |
| **Relevance gate** | `relevance.py`, specificity weighting, 5 states | Becomes the RAG relevance floor | **KEEP** — reuse |
| **Query planning** | `query_planner.py`, 3B, measured best | Becomes the **Planner agent** | **KEEP** — rename/extend |
| **Research + Analysis** | Two graph nodes | Split into **Researcher + Analyst** | **REFACTOR** |
| **Self-critique loop** | Critic node + bounded cycle | Becomes **Verifier** with typed defects + scoring | **KEEP the pattern, EXTEND the output** |
| **Cross-source synthesis** | `synthesize_across_sources`, enforced citations | Becomes **Synthesiser**, citations → `chunk_id` | **KEEP** — generalise |
| **Vision layer** | `vision.py`, lead image, budgeted, graceful | Same + figures/charts inside PDFs | **KEEP** — extend |
| **Schemas** | Pydantic, `EngineState` TypedDict | Per-agent schemas, richer state | **KEEP the approach, GROW** |
| **Persistence** | SQLite, 2 tables, write-mostly | **PostgreSQL + PostGIS**, ~17 tables, read-write | **REPLACE** |
| **Semantic retrieval** | none | **ChromaDB + nomic-embed-text** | **NEW** |
| **Geography** | none | Normalised regions, PostGIS, link tables | **NEW** |
| **Entity canonicalisation** | ad-hoc in the dashboard's evidence map | `entities` + `entity_aliases` in DB | **PROMOTE** — v1 proved the need |
| **Evaluation/reward** | pass/fail only | Composite score, 75% deterministic, persisted | **NEW** |
| **Parallelism** | one run at a time (deliberate, CPU-bound) | parallel tasks + scheduled ingestion | **CHANGE** — revisit the concurrency guard |
| **Dashboard** | single-run console, vanilla, zero-dep | Multi-view domain dashboard, vendored libs, still no build | **EXTEND** |
| **Error handling** | supervisor + actionable messages + terminal-status guarantee | Same, applied per agent | **KEEP** — hard-won |
| **Hardening/tests** | 28 API + 19 UI + 23 rehearsal checks | Same style, more surface | **KEEP the discipline** |

**Retained roughly unchanged:** `schema.py` approach, `vision.py`, `relevance.py`,
`query_planner.py`, the prose/wall guards in `pipeline.py`, the whole FastAPI
guardrail + supervisor pattern, `get_llm`, `model_class`, the CSS token system and
motion rules.

**Genuinely replaced:** `store.py` only.

---

# 10. Fine-Tuning — a practical walkthrough

**The principle, first, because it decides everything else:**

> **RAG gives the model current evidence. Fine-tuning teaches the model a
> repeatable behaviour.**
>
> If the model lacks *facts* → RAG. If the model knows what to do but does it in
> the wrong *shape*, *style* or *reliability* → fine-tune.
> Fine-tuning will never teach a model this week's policy announcement.

For this project that means: **do not fine-tune to improve accuracy.** Accuracy
comes from retrieval. Fine-tune only to make a repetitive task cheaper and more
consistent — the Researcher's extraction step is the right candidate.

### 1. Data collection (Sprints 1–8, passive)
You are already doing it. Every research cycle stores
`(task, evidence, output, evaluation)`. **Do nothing special — just don't lose it.**
Target: 1,000+ scored examples before considering training. Below ~500 you will
overfit and learn nothing.

### 2. Dataset creation (Sprint 9)
Filter hard. Keep only examples with composite score ≥ 0.8 — this is
**rejection sampling**: you train on the model's *own best work*, which is how you
get a smaller model to imitate a bigger one's behaviour. Deduplicate near-identical
tasks. Expect to discard 70–90%. That is normal and healthy.

### 3. Format — instruction / input / output
One JSON object per line:
```json
{"instruction": "Extract structured research findings from the evidence. Every finding must cite a chunk_id.",
 "input": "EVIDENCE:\n[chunk_a91f] Under Samagra Shiksha, ...\n[chunk_c72d] The 2026 allocation ...",
 "output": "{\"findings\":[{\"claim\":\"...\",\"chunk_id\":\"chunk_a91f\"}]}"}
```
Rules: the instruction is **constant** across examples (you are teaching one task);
`input` contains everything needed — the model must never rely on memorised facts;
`output` is exactly what you want at inference, byte for byte.

### 4. Split
**Split by document, not by row.** If chunks from one document land in both train
and validation, the model has seen the answer and your metric is a lie. 80 / 10 / 10
train/validation/test; hold the test set back until the very end.

### 5. LoRA / QLoRA — what they actually are
Full fine-tuning updates all ~8 billion weights: needs ~80 GB VRAM, and produces a
16 GB file per experiment. **LoRA** freezes the original model and trains small
"adapter" matrices alongside it — ~0.1% as many parameters, a ~50 MB output.
**QLoRA** additionally loads the frozen base in 4-bit, cutting memory ~4×.

> Practical upshot: **QLoRA fine-tunes an 8B model on a single 24 GB GPU
> for a few dollars of rental.** This is why fine-tuning is accessible now.

Sane starting hyper-parameters: rank `r=16`, `alpha=32`, dropout `0.05`, LR `2e-4`
with cosine decay, 2–3 epochs, effective batch 8. **Do not tune these first** —
fix the data, the data is always the problem.

### 6. Training
Rent an A100 or L4. Unsloth is the gentlest entry point (~20 lines). A 1,000-example
QLoRA run on an 8B takes **20–60 minutes**. Watch validation loss: if it rises while
training loss falls, you are overfitting — stop and take the earlier checkpoint.

### 7. Evaluation — the step that decides everything
**Run your existing Scorer over the held-out test set, twice:** once with the
current prompt-only model, once with the fine-tuned one. Same tasks, same evidence,
same metric. Compare composite scores, and also latency.

Adopt only if it wins **meaningfully** (say >5% composite, or equal quality at
materially lower cost). *"The fine-tune did not beat the baseline"* is a real,
publishable, respectable result — and you will have the data to prove it, which is
worth more than an unverified claim that it helped.

### 8. Deployment
Merge the adapter, export to GGUF, `ollama create` it exactly like
`moondream-cpu` and `llama3-cpu`. Point one role at it in `.env`.
**No code change** — that is what the provider seam was built for. Keep the old
model configured so you can A/B and roll back instantly.

---

# 11. Principal Risks

| Risk | Mitigation |
|---|---|
| **Source access**: gov portals block scrapers; papers are paywalled | Prefer official APIs and open corpora (OpenAlex, data.gov.in). Record licence per source. v1 already proved silent scrape failure is the dangerous case — the prose/wall guards must apply to every connector |
| **Compiled dependencies vs Smart App Control** | Vet every new library on day 1 of its sprint. Prefer pure-Python (psycopg v3, `pypdf`). This machine has blocked compiled wheels before |
| **Postgres↔Chroma drift** | Postgres is truth; Chroma is rebuildable. Make the rebuild drill a Sprint-4 test, and run it every sprint after |
| **Geographic ambiguity** | Gazetteer-first, confidence-scored, `extraction_method` recorded; never let a model silently assert geography |
| **Scope explosion** | Each sprint ships something demonstrable. If a sprint cannot demo, it is scoped wrong |
| **CPU budget** | Ingestion is LLM-free; embeddings are small; only the research cycle is expensive. Parallelism must be bounded — v1's concurrency guard exists for a measured reason |
| **Dataset too small for Sprint 10** | Accept it. "We have 340 examples, which is not enough yet" is a finding, not a failure |

---

# 12. Recommended Immediate Sequence

1. `git switch -c v2-platform`
2. Install PostgreSQL 16 + PostGIS; **verify psycopg v3 imports under SAC before writing any code**
3. Sprint 1 exactly as scoped — Postgres behind a repository layer, no behaviour change
4. Resist every temptation to start Sprint 6 early. The agents are the fun part and
   the least valuable without the knowledge base underneath them.

---

*Companion documents: `CONTEXT.md` (v1 change log and measured decisions),
`DEMO_RUNBOOK.md` (how to run and demo it), `docs/ARCHITECTURE.md` (current
architecture), `docs/STATE.md` (where things actually stand).*
