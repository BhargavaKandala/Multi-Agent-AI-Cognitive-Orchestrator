# Database Schema

**PostgreSQL 16 + PostGIS 3.4** · 18 tables · Alembic migrations `0001` → `0010`

Run `docker compose up -d` then `python -m alembic upgrade head` from
`intel_engine/`.

> **Counting tables.** `\dt` in psql shows **20** base tables, not 18, and
> `information_schema.tables` reports **22**. The difference is not schema
> drift:
>
> | | |
> |---|---|
> | 18 | project tables, declared in `storage/models.py` |
> | +1 | `alembic_version` — Alembic's own migration bookkeeping |
> | +1 | `spatial_ref_sys` — PostGIS coordinate-system reference data |
> | +2 | `geometry_columns`, `geography_columns` — PostGIS **views**, which `information_schema.tables` includes |
>
> 18 is the number that means something: it is what this project defines. The
> other four arrive with Alembic and the PostGIS extension.

---

## Evidence layer

### `sources`
The connector registry. One row per upstream.

| Column | Notes |
|---|---|
| `source_id` PK | |
| `name` UNIQUE | "UGC", "OpenAlex", "News aggregate" |
| `doc_type` | default type this source yields |
| `authority_tier` | **1** primary government · **2** official report/statistics · **3** peer-reviewed · **4** news · **5** other |
| `licence`, `crawl_policy`, `base_url` | |

### `documents`
One row per unique retrieved item.

| Column | Notes |
|---|---|
| `document_id` PK | BIGSERIAL — what foreign keys use |
| `doc_uid` UNIQUE | v1's `sha1(url\|title)[:16]`, preserved so provenance keys written before the migration still resolve |
| `source_id` FK | |
| `url`, `title`, `publisher`, `doc_type` | |
| `published_at` | verbatim string, as the upstream reported it |
| `published_date` | parsed — v1 stored only the string, which made every time-based question unanswerable |
| `content`, `content_hash` | sha256; **indexed, not unique** — syndicated copies share a hash, which is a fact to record, not an error |
| `licence` | per-document: one source can span publishers |
| `image_url` | lead image the VLM reads |

### `chunks`
Provisioned, **empty**. Sprint 4 fills it. `chunk_uid` is the key ChromaDB will
share, so Chroma can be deleted and rebuilt from Postgres alone.

---

## Intelligence layer *(Sprint 3)*

### `findings` — structured claims

| Column | Notes |
|---|---|
| `finding_id` PK | |
| `document_id` FK **NOT NULL** | **provenance is structural** — a finding with no document is unstorable |
| `run_id` FK, `ON DELETE SET NULL` | a finding outlives its run; its evidence is the document |
| `finding_type` | one of ten, closed |
| `statement` | one self-contained claim, 25–400 chars |
| `statement_key` | lossy grouping key for corroboration — never displayed |
| `event_date`, `confidence` | |
| `extraction_method`, `extraction_model` | an extraction is a measurement; measurements record their instrument |

Finding types: `policy_change`, `statistic`, `institutional_action`,
`programme`, `funding`, `regulation`, `research_finding`, `event`,
`infrastructure`, `demographic_trend`.

### `entities` / `entity_aliases` / `finding_entities`

`entities` is UNIQUE on `(entity_type, name_key)`. `name_key` is the folded
comparison key — see `intelligence/normalise.py`.

`entity_aliases.alias_key` is **globally unique**, so one spelling resolves to
exactly one entity and alias lookup is a single indexed read.

Entity types: `person`, `institution`, `government_body`, `organisation`,
`programme`, `policy`, `location`, `scheme`, `other`.

### `relationships` / `relationship_evidence`

`relationships` is UNIQUE on `(subject, predicate, object)`. A repeated
observation adds a row to `relationship_evidence` rather than duplicating the
edge — **that is what makes relationship corroboration countable**.

`relationship_evidence` is the provenance join. A relationship row on its own
asserts nothing.

Predicates: `funds`, `regulates`, `operates`, `announces`, `affects`,
`partners_with`, `located_in`, `part_of`, `implements`, `reports_on`.

### `finding_locations`

Administrative names (`country`/`state`/`district`/`city`) plus a real
**PostGIS `GEOGRAPHY(POINT, 4326)`** column.

The point column is **stored but not populated**. Creating it now means no row
migration when coordinates arrive. `extraction_method` records how the location
was derived (`gazetteer` | `model` | `metadata`) so a statistic can exclude
model-inferred geography when rigour matters. **Everything today is `model`.**

### `decisions`

The audit trail of the routing layer. Every classification is recorded,
**including the ones that caused a document not to be analysed** — that is what
makes "why was this source skipped?" answerable.

Columns: `decision_type`, `label`, `confidence`, `margin`, `probabilities`
(JSONB), `provider`, `model`, `latency_ms`, `route`, `route_reason`, `degraded`.

### `contradictions`

Two findings that cannot both be true, recorded as a **relation between them**.
Never resolved by picking a winner. Kinds: `numeric_mismatch`, `date_mismatch`.

---

## Measurement layer *(Sprint 3 addendum)*

### `retrievals`
One row per **(run, candidate)** — what was fetched, how it scored, what became
of it. Retrieval facts are per-run, not per-document: the same URL fetched in two
runs has two ranks, two gate scores, two outcomes, and `documents` had nowhere to
put them.

| Column | Notes |
|---|---|
| `run_id` FK, `ON DELETE CASCADE` | a retrieval event is meaningless without its run |
| `document_id` FK, **nullable**, `ON DELETE SET NULL` | **null for rejected candidates** — they are never enriched, so no document exists. SET NULL so pruning the corpus never erases measurement history |
| `rank` | position by relevance score, 1 = best |
| `url`, `title`, `source_name` | on the row itself, so a rejected candidate is still fully described |
| `query`, `search_terms` | the question asked, and the terms actually issued |
| `gate_score`, `gate_status`, `gate_matched` | the deterministic score, its verdict, and *which* signal terms matched |
| `content_chars` | length of extracted text; null when full text was never fetched |
| `outcome` | `enriched` \| `not_enriched` |

**Rejected candidates are the point.** Gate precision over time is unmeasurable
if the discards are forgotten, and until now they were scored in memory and
dropped.

---

## Run layer

### `runs`
v1 never persisted runs — `findings.run_id` pointed at nothing, so a completed
run's history died with the process.

**`metrics` (JSONB, Sprint 3 addendum)** — the whole per-run measurement record.
It was computed every run and discarded when the response was sent, which made
"is this improving?" unanswerable in principle. JSONB because the metric set is
still moving; a run predating a metric **lacks the key** rather than reporting a
misleading zero.

`finish_run` had existed since Sprint 1 and was never called, so every real run
read `running` forever with no source count or elapsed time. It is now invoked
from the same `finally` that guarantees a terminal status.

### `source_analyses`
**Renamed from `findings` in migration 0003.** The old name was wrong: this
table holds the *analysis of a source* (notes + brief), not a claim. Sprint 3
needed `findings` for structured claims.

`stats()["findings"]` still counts this table, so the public contract is
unchanged; `stats()["claims"]` counts the new one.

### `briefs`
Run-level consolidated synthesis. Provisioned, written from Sprint 5.

---

## Migrations

| Rev | What |
|---|---|
| `0001` | initial schema + `CREATE EXTENSION postgis` |
| `0002` | `published_date`, `licence`, `content_hash` index |
| `0003` | rename `findings`→`source_analyses`; nine intelligence tables |
| `0004` | `runs.metrics` JSONB; `retrievals` table — purely additive |
| `0005` | `chunks.embedding` — 768-dim vectors stored in Postgres |
| `0006` | `runs.agent_trace` — per-role timing for the multi-agent path |
| `0007` | `evaluations` table — composite score plus the weights that made it |
| `0008` | `dataset_versions`; `runs.answer` and `runs.citations` |
| `0009` | finding embeddings, for the semantic corroboration sweep |
| `0010` | `findings.prompt_fingerprint` — **which prompt produced this claim** |

**`0010` stores a content hash, not a version number.** A manual
`prompt_version = 3` has to be remembered, and the one time it is forgotten the
column asserts a sameness that is not there — worse than absent. A hash of the
template text cannot be forgotten: it changes when the prompt changes, by
construction. It is nullable because the 351 claims extracted before it existed
genuinely do not carry the information, and backfilling them with today's hash
would be a lie about when they were made. Current split: **351 NULL, 14 with
`0923052caf783094`.**

**`0003` is hand-written.** `alembic revision --autogenerate` proposed altering
`findings` in place — adding the claim columns and dropping `notes`/`brief`/
`model` — because it saw one table changing shape rather than a rename plus a
creation. Applying it would have destroyed 46 rows of real analysis.

Verified: upgrade preserved all 46 rows; downgrade restored them and dropped
every new table; re-upgrade clean; autogenerate then reports **zero drift**.

`migrations/env.py` filters reflected objects to the application's own tables,
because the `postgis/postgis` image installs the tiger geocoder (~35 tables) and
autogenerate would otherwise propose **dropping PostGIS**.

---

## Useful queries

```sql
-- Why does the system believe a claim?
SELECT f.statement, d.url, s.name, s.authority_tier
FROM findings f
JOIN documents d USING (document_id)
LEFT JOIN sources s USING (source_id)
WHERE f.finding_id = $1;

-- Entities appearing across the most findings
SELECT e.canonical_name, e.entity_type, count(DISTINCT fe.finding_id) AS findings
FROM entities e JOIN finding_entities fe USING (entity_id)
GROUP BY 1, 2 ORDER BY findings DESC;

-- Claims supported by more than one DISTINCT source
SELECT f.statement_key, count(DISTINCT d.source_id) AS sources
FROM findings f JOIN documents d USING (document_id)
GROUP BY 1 HAVING count(DISTINCT d.source_id) > 1;

-- Sources that were retrieved but never analysed, and why
SELECT d.title, dec.label, dec.confidence, dec.route, dec.route_reason
FROM decisions dec JOIN documents d USING (document_id)
WHERE dec.route <> 'deep' AND dec.decision_type = 'relevance';
```
