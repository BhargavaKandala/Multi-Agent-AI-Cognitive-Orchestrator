# Database Schema

**PostgreSQL 16 + PostGIS 3.4** · 15 tables · Alembic migrations `0001` → `0003`

Run `docker compose up -d` then `python -m alembic upgrade head` from
`intel_engine/`.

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

## Run layer

### `runs`
v1 never persisted runs — `findings.run_id` pointed at nothing, so a completed
run's history died with the process.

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
