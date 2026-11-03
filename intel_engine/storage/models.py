"""Schema definition — SQLAlchemy Core tables.

Core rather than the ORM on purpose: this layer is queried analytically (GROUP BY
over regions, recursive relationship walks) far more than it is navigated
object-by-object, and Core keeps the generated SQL something you can read and
tune. It is also what Alembic autogenerate works best against.

SPRINT 1 SCOPE. Six tables: `sources`, `documents`, `chunks`, `runs`, `findings`,
`briefs`. Geographic and entity tables (`regions`, `entities`, `policies`,
`relations`, and their link tables) arrive in Sprint 3 — see
docs/ARCHITECTURE_EVOLUTION.md. They are deliberately absent here rather than
stubbed, so the migration history reflects when each concept actually became real.

`chunks` and `briefs` ARE created now but stay empty until Sprints 4 and 5. They
are provisioned early because their keys are what `findings` and the vector store
will join against, and settling those keys once is cheaper than migrating the
foreign keys later.
"""

from geoalchemy2 import Geography
from sqlalchemy import (
    BigInteger, Boolean, Column, Date, DateTime, ForeignKey, Index, Integer,
    MetaData, Numeric, PrimaryKeyConstraint, String, Table, Text,
    UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB

# Explicit naming convention so Alembic generates stable, predictable constraint
# names instead of database-assigned ones — without this, autogenerate produces
# spurious diffs on every run.
metadata = MetaData(naming_convention={
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
})


# --- sources ---------------------------------------------------------------
# The connector registry. `authority_tier` is the field that makes evidence
# weighting possible later (Sprint 5): a government gazette and a blog post are
# both "documents", and the retriever must be able to tell them apart.
sources = Table(
    "sources", metadata,
    Column("source_id", Integer, primary_key=True),
    Column("name", Text, nullable=False, unique=True),
    Column("base_url", Text),
    Column("doc_type", Text, nullable=False),
    # 1 = primary government/legal, 2 = government report, 3 = peer-reviewed,
    # 4 = established news, 5 = other web. Lower is more authoritative.
    Column("authority_tier", Integer, nullable=False, server_default="5"),
    Column("licence", Text),
    Column("crawl_policy", Text),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
)


# --- documents -------------------------------------------------------------
# One row per unique retrieved item.
#
# `doc_uid` is v1's doc_id — a sha1(url|title)[:16]. It is preserved verbatim so
# provenance keys already written into v1's findings, and any brief that cites
# them, keep resolving after the migration. The internal BIGSERIAL `document_id`
# is what foreign keys use, because a 16-char hash is a poor join key.
documents = Table(
    "documents", metadata,
    Column("document_id", BigInteger, primary_key=True),
    Column("doc_uid", String(32), nullable=False, unique=True),
    Column("source_id", Integer, ForeignKey("sources.source_id"), nullable=True),
    Column("publisher", Text),          # as reported by the feed ("Reuters")
    Column("url", Text),
    Column("title", Text),
    Column("doc_type", Text),           # news | gov_page | gov_report | paper | dataset
    Column("published_at", Text),       # verbatim, as the upstream reported it
    # Sprint 2: the parsed form. Both are kept — the string for fidelity (upstream
    # formats are wildly inconsistent and some are unparseable), the date so that
    # "documents from the last 12 months" is answerable at all. v1 stored only the
    # string, which made every time-based question impossible.
    Column("published_date", Date),
    Column("licence", Text),            # per-document: one source can mix licences
    Column("retrieved_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Column("content", Text),
    Column("content_hash", String(64)),  # sha256 of content, for change detection
    Column("image_url", Text),           # lead image the vision layer reads
    Column("first_query", Text),         # the query that first surfaced this document
    Index("ix_documents_retrieved_at", "retrieved_at"),
    Index("ix_documents_doc_type", "doc_type"),
    Index("ix_documents_published_date", "published_date"),
    # Content-level dedupe: the same release syndicated to three outlets has
    # three URLs and one hash. Not UNIQUE — two documents legitimately sharing a
    # hash is information the ingester records, not an error it rejects.
    Index("ix_documents_content_hash", "content_hash"),
)


# --- chunks ----------------------------------------------------------------
# Provisioned in Sprint 1, populated in Sprint 4. `chunk_uid` is the key shared
# with ChromaDB: the vector store holds embeddings keyed by this value, and every
# citation a model produces points at one. That shared key is what lets Chroma be
# deleted and rebuilt from Postgres alone.
chunks = Table(
    "chunks", metadata,
    Column("chunk_id", BigInteger, primary_key=True),
    Column("chunk_uid", String(40), nullable=False, unique=True),
    Column("document_id", BigInteger,
           ForeignKey("documents.document_id", ondelete="CASCADE"), nullable=False),
    Column("ordinal", Integer, nullable=False),     # position within the document
    Column("char_start", Integer),
    Column("char_end", Integer),
    Column("token_count", Integer),
    Column("text", Text, nullable=False),
    Column("embedded_at", DateTime(timezone=True)),  # NULL = not yet in the vector store
    # SPRINT 4. The vector lives in Postgres, not only in a side-car index.
    #
    # ChromaDB was the plan and remains viable — it was measured to install and
    # work under Smart App Control. It was deferred because adopting it now
    # would add 51 packages (10 compiled) and BUMP pydantic, pydantic_core,
    # uvicorn and anyio underneath a working FastAPI service. Keeping the
    # authoritative vector here means Chroma stays exactly what the schema
    # always said it was — a rebuildable index keyed by `chunk_uid`, adoptable
    # when corpus size makes approximate search actually necessary.
    #
    # At this corpus size brute-force cosine is milliseconds, so an ANN index
    # would be solving a problem this dataset does not have.
    Column("embedding", JSONB),          # list[float]
    # An embedding is a measurement; measurements record their instrument.
    # Vectors from different models are NOT comparable, so mixing them silently
    # would poison every similarity score computed across them.
    Column("embedding_model", Text),
    Column("embedding_dim", Integer),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    UniqueConstraint("document_id", "ordinal", name="uq_chunks_document_ordinal"),
)


# --- runs ------------------------------------------------------------------
# v1 never persisted runs — `findings.run_id` was a bare string pointing at
# nothing, so a completed run's history vanished when the process exited. Giving
# runs a real table is what makes quality-over-time (Sprint 7) plottable at all.
runs = Table(
    "runs", metadata,
    Column("run_id", String(32), primary_key=True),   # v1's 12-char hex id
    Column("query", Text),
    Column("task_type", Text, nullable=False, server_default="adhoc_query"),
    Column("status", Text, nullable=False, server_default="running"),
    Column("source_count", Integer),
    Column("started_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Column("finished_at", DateTime(timezone=True)),
    Column("elapsed_s", Numeric(10, 2)),
    # SPRINT 3 (addendum): the complete per-run metric record.
    #
    # The pipeline already computed all of this — retrieved, gate_kept, screened,
    # analysed, skipped, per-stage seconds, findings_extracted, entities_created,
    # reasoning_calls_avoided — and then DISCARDED it when the request ended. It
    # existed only in the API response. That made "is this getting better?"
    # unanswerable in principle, not merely unanswered: nothing was retained to
    # compare one run against another.
    #
    # JSONB rather than columns because the metric set is still moving; a run
    # from before a metric existed simply lacks the key, which is the honest
    # representation of "not measured then" and is not the same as zero.
    Column("metrics", JSONB),
    # SPRINT 6. A multi-agent run decomposes into sub-questions; this is where a
    # future sprint records each as its own run. SET NULL rather than CASCADE so
    # deleting a parent never silently erases its children's measurements.
    Column("parent_run_id", String(32),
           ForeignKey("runs.run_id", ondelete="SET NULL"), nullable=True),
    # The agent trace as returned: every agent, its model, duration, and whether
    # it failed. Kept for the same reason `metrics` is -- an in-memory-only trace
    # vanishes, and agent-level timing is what Sprint 7's evaluation loop needs.
    Column("agent_trace", JSONB),
    # SPRINT 9. The answer itself.
    #
    # THE SAME DEFECT, A THIRD TIME: computed, returned in the response, and
    # discarded. 0004 fixed it for run metrics, 0006 for the agent trace, 0008
    # for this. Anything produced and not stored cannot later be measured,
    # compared or exported -- and that cost is always discovered later than the
    # cost of simply storing it. Found here because the dataset exporter needed
    # the answer text to build training examples and there was nothing to read.
    Column("answer", Text),
    Column("citations", JSONB),
    Index("ix_runs_started_at", "started_at"),
    Index("ix_runs_parent", "parent_run_id"),
)


# --- dataset_versions ------------------------------------------------------
# One row per export. Without this, "the dataset" means whatever the exporter
# last happened to produce, and two experiments reporting different numbers
# could not be distinguished from two experiments run on different data.
#
# `criteria` stores the quality floor that was applied, so an export is
# reproducible and a change to the floor shows up in the record rather than as
# an unexplained change in the counts. `content_hash` is sha256 over the
# serialised examples: two exports with the same hash are the same data,
# whatever their labels claim.
dataset_versions = Table(
    "dataset_versions", metadata,
    Column("dataset_version_id", BigInteger, primary_key=True),
    Column("label", Text, nullable=False),
    Column("criteria", JSONB, nullable=False),
    Column("examples_total", Integer, nullable=False, server_default="0"),
    Column("examples_train", Integer, nullable=False, server_default="0"),
    Column("examples_validation", Integer, nullable=False, server_default="0"),
    Column("documents", Integer, nullable=False, server_default="0"),
    Column("candidates", Integer, nullable=False, server_default="0"),
    Column("rejected", JSONB),
    Column("duplicates_removed", Integer, nullable=False, server_default="0"),
    # False when the corpus was too small for a split to carry meaning.
    Column("split_usable", Boolean, nullable=False,
           server_default="false"),
    Column("split_reasons", JSONB),
    Column("content_hash", String(64)),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Index("ix_dataset_versions_created", "created_at"),
)


# --- evaluations -----------------------------------------------------------
# One row per grading of a run. One-to-many, because a run can be re-scored
# after a revision.
#
# Real numeric columns rather than JSONB: this is the table the
# quality-over-time view queries BY COLUMN, and `AVG(sourcing) GROUP BY week`
# wants numbers, not JSON extraction.
#
# `weights` is stored with every row. The composite is a weighted mean; if the
# weights ever change, every composite computed under the old ones becomes
# incomparable to the new ones, and nothing would say so. Recording them makes a
# weight change a visible event in the data rather than a silent kink in a
# chart - the same reason `chunks.embedding_model` sits beside each vector.
evaluations = Table(
    "evaluations", metadata,
    Column("evaluation_id", BigInteger, primary_key=True),
    Column("run_id", String(32), ForeignKey("runs.run_id", ondelete="CASCADE"),
           nullable=False),
    Column("citation_validity", Numeric(5, 4)),
    Column("sourcing", Numeric(5, 4)),
    Column("coverage", Numeric(5, 4)),
    Column("evidence_depth", Numeric(5, 4)),
    Column("composite", Numeric(5, 4)),
    Column("weights", JSONB),
    # "no defect anything could be done about" - NOT a score threshold. A thin
    # corpus yields a low score that is not the fault of the run.
    Column("passed", Boolean),
    Column("revisions", Integer, nullable=False, server_default="0"),
    Column("defects", JSONB),
    Column("scored_s", Numeric(10, 6)),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Index("ix_evaluations_run", "run_id"),
    Index("ix_evaluations_created", "created_at"),
    Index("ix_evaluations_composite", "composite"),
)


# --- retrievals ------------------------------------------------------------
# One row per (run, candidate): what the system FETCHED and what it decided
# about it, including the candidates it rejected.
#
# Two things made this necessary.
#
# 1. `documents` records what a document IS (url, title, publisher, dates,
#    licence, hash) but almost nothing about how it was OBTAINED, and retrieval
#    facts are per-RUN, not per-document: the same URL retrieved in two runs has
#    two different ranks, two gate scores and two outcomes. There was nowhere to
#    put them. `documents.first_query` was the only retrieval trace and it is
#    write-once.
#
# 2. Rejected candidates were never recorded anywhere. They are the more
#    informative half: gate precision over time is only measurable if you keep
#    what the gate threw away.
#
# document_id is NULLABLE on purpose — a candidate that was scored and dropped
# is never enriched or upserted, so it has no document. url/title/source_name
# are stored on the row itself so a rejected candidate is still fully described.
retrievals = Table(
    "retrievals", metadata,
    Column("retrieval_id", BigInteger, primary_key=True),
    Column("run_id", String(32), ForeignKey("runs.run_id", ondelete="CASCADE"),
           nullable=False),
    Column("document_id", BigInteger,
           ForeignKey("documents.document_id", ondelete="SET NULL"), nullable=True),
    Column("rank", Integer),              # 1 = best relevance score in this run
    Column("url", Text),
    Column("title", Text),
    Column("source_name", Text),
    Column("query", Text),                # the question that triggered the run
    Column("search_terms", Text),         # the planned terms actually issued
    Column("gate_score", Numeric(6, 3)),  # deterministic relevance score
    Column("gate_status", Text),          # analysed|near|spare|fallback|dropped
    Column("gate_matched", JSONB),        # which signal terms matched
    Column("content_chars", Integer),     # length of extracted text, 0 if none
    Column("outcome", Text),              # analysed|screened_out|not_enriched
    Column("retrieved_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Index("ix_retrievals_run", "run_id"),
    Index("ix_retrievals_document", "document_id"),
    Index("ix_retrievals_status", "gate_status"),
    Index("ix_retrievals_retrieved_at", "retrieved_at"),
)


# --- source_analyses -------------------------------------------------------
# One row per (run, document): the per-source research notes and brief.
#
# RENAMED IN SPRINT 3, from `findings`. The old name was wrong: this table holds
# the ANALYSIS OF A SOURCE, not a claim. Sprint 3 introduces findings proper —
# individual structured claims extracted from evidence — and they need the name.
# Keeping both under one word would have made every later query ambiguous.
source_analyses = Table(
    "source_analyses", metadata,
    Column("analysis_id", BigInteger, primary_key=True),
    Column("run_id", String(32), ForeignKey("runs.run_id", ondelete="CASCADE"),
           nullable=False),
    Column("document_id", BigInteger,
           ForeignKey("documents.document_id", ondelete="CASCADE"), nullable=False),
    Column("notes", JSONB),
    Column("brief", Text),
    Column("model", Text),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Index("ix_source_analyses_run_id", "run_id"),
    Index("ix_source_analyses_document_id", "document_id"),
)


# --- briefs ----------------------------------------------------------------
# The run-level consolidated synthesis (v1's cross-source brief). Provisioned
# now, written from Sprint 5 when citations become chunk-addressable.
briefs = Table(
    "briefs", metadata,
    Column("brief_id", BigInteger, primary_key=True),
    Column("run_id", String(32), ForeignKey("runs.run_id", ondelete="CASCADE"),
           nullable=False),
    Column("text", Text, nullable=False),
    Column("revisions", Integer, nullable=False, server_default="0"),
    Column("model", Text),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Index("ix_briefs_run_id", "run_id"),
)


# ===========================================================================
# SPRINT 3 — the persistent intelligence layer
#
# Four conceptual layers, in dependency order:
#
#   Evidence      documents (above) — what we retrieved
#   Findings      structured claims extracted FROM evidence
#   Entities      canonical actors, with aliases collapsed
#   Relationships typed edges between entities, each backed by evidence
#
# The rule running through all of it: NOTHING EXISTS WITHOUT PROVENANCE. Every
# finding points at the document it came from. Every relationship points at the
# findings that support it. There is deliberately no way to record a claim, or
# a connection between two entities, without saying which source produced it —
# because a knowledge base that cannot answer "why do you believe this?" is not
# intelligence, it is a pile of assertions.
# ===========================================================================

# --- findings: structured claims -------------------------------------------
findings = Table(
    "findings", metadata,
    Column("finding_id", BigInteger, primary_key=True),
    # Provenance, mandatory. A finding with no document is not storable.
    Column("document_id", BigInteger,
           ForeignKey("documents.document_id", ondelete="CASCADE"),
           nullable=False),
    # The run that produced it. Nullable: a finding outlives its run, because
    # the evidence is the document, not the run.
    Column("run_id", String(32),
           ForeignKey("runs.run_id", ondelete="SET NULL"), nullable=True),
    Column("finding_type", Text, nullable=False),
    Column("statement", Text, nullable=False),
    # Normalised form, used ONLY to group candidate duplicates for
    # corroboration. Never displayed: it is lossy on purpose.
    Column("statement_key", String(64), nullable=False),
    Column("event_date", Date),
    Column("confidence", Numeric(4, 3)),
    # How this finding came to exist. An extraction is a measurement, and
    # measurements record their instrument.
    Column("extraction_method", Text, nullable=False),
    Column("extraction_model", Text),
    # WHICH PROMPT produced it. The model and method were always recorded; the
    # prompt was not, and the prompt changed — the location instructions were
    # rewritten after the model was found to answer `country: India` and stop.
    # Claims from before and after that rewrite differ in quality and were
    # indistinguishable. A content hash rather than a version number, because a
    # number has to be remembered and the once it is forgotten the column
    # asserts a sameness that is not there. NULL means the claim predates
    # tracking, which is a fact about the claim.
    Column("prompt_fingerprint", String(16)),
    # SEMANTIC CORROBORATION. `statement_key` requires near-identical wording,
    # and 120 claims across 25 documents produced ZERO matches -- so two sources
    # stating one fact in their own words never corroborated. A vector compares
    # meaning rather than wording, which is the comparison the key cannot make.
    #
    # Stored rather than computed on demand because corroboration is calculated
    # ON READ by design, and embedding 120+ statements per request is not an
    # option at ~2s each. `embedding_model` travels with it for the same reason
    # it does on `chunks`: vectors from different models are not comparable.
    Column("embedding", JSONB),
    Column("embedding_model", Text),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Index("ix_findings_document_id", "document_id"),
    Index("ix_findings_statement_key", "statement_key"),
    Index("ix_findings_type", "finding_type"),
    Index("ix_findings_event_date", "event_date"),
)


# --- entities: canonical actors --------------------------------------------
# "Ministry of Education", "Ministry of Education, Government of India" and
# "MoE" are one actor. Sprint 2's evidence map proved the need the hard way: a
# real run split "Government of India" across three spellings.
entities = Table(
    "entities", metadata,
    Column("entity_id", BigInteger, primary_key=True),
    Column("entity_type", Text, nullable=False),
    Column("canonical_name", Text, nullable=False),
    # Case- and punctuation-folded key, unique WITH the type: a programme and
    # an institution may legitimately share a name without colliding.
    Column("name_key", String(160), nullable=False),
    Column("first_seen", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    UniqueConstraint("entity_type", "name_key", name="uq_entities_type_namekey"),
    Index("ix_entities_type", "entity_type"),
)

entity_aliases = Table(
    "entity_aliases", metadata,
    Column("alias_id", BigInteger, primary_key=True),
    Column("entity_id", BigInteger,
           ForeignKey("entities.entity_id", ondelete="CASCADE"), nullable=False),
    Column("alias_key", String(160), nullable=False),
    # The surface form as it actually appeared, so the UI can show what the
    # source said rather than only what we resolved it to.
    Column("surface_form", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    UniqueConstraint("alias_key", name="uq_entity_aliases_alias_key"),
    Index("ix_entity_aliases_entity_id", "entity_id"),
)

finding_entities = Table(
    "finding_entities", metadata,
    Column("finding_id", BigInteger,
           ForeignKey("findings.finding_id", ondelete="CASCADE"), nullable=False),
    Column("entity_id", BigInteger,
           ForeignKey("entities.entity_id", ondelete="CASCADE"), nullable=False),
    Column("role", Text),            # actor | target | mentioned
    PrimaryKeyConstraint("finding_id", "entity_id", name="pk_finding_entities"),
    Index("ix_finding_entities_entity_id", "entity_id"),
)


# --- relationships: typed edges, evidence-backed ---------------------------
relationships = Table(
    "relationships", metadata,
    Column("relationship_id", BigInteger, primary_key=True),
    Column("subject_entity_id", BigInteger,
           ForeignKey("entities.entity_id", ondelete="CASCADE"), nullable=False),
    Column("predicate", Text, nullable=False),
    Column("object_entity_id", BigInteger,
           ForeignKey("entities.entity_id", ondelete="CASCADE"), nullable=False),
    Column("confidence", Numeric(4, 3)),
    Column("extraction_method", Text, nullable=False),
    Column("extraction_model", Text),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    # One edge per (subject, predicate, object). A repeated observation adds
    # EVIDENCE to the existing edge rather than duplicating it, which is what
    # makes corroboration countable.
    UniqueConstraint("subject_entity_id", "predicate", "object_entity_id",
                     name="uq_relationships_spo"),
    Index("ix_relationships_subject", "subject_entity_id"),
    Index("ix_relationships_object", "object_entity_id"),
    Index("ix_relationships_predicate", "predicate"),
)

# The provenance join. A relationship row on its own asserts nothing; it is
# believable only through the findings and documents listed here.
relationship_evidence = Table(
    "relationship_evidence", metadata,
    Column("relationship_id", BigInteger,
           ForeignKey("relationships.relationship_id", ondelete="CASCADE"),
           nullable=False),
    Column("finding_id", BigInteger,
           ForeignKey("findings.finding_id", ondelete="CASCADE"), nullable=False),
    Column("document_id", BigInteger,
           ForeignKey("documents.document_id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("relationship_id", "finding_id",
                         name="pk_relationship_evidence"),
    Index("ix_relationship_evidence_document", "document_id"),
)


# --- locations: geography as a property, not a GIS project -----------------
# Administrative names are what make this useful; coordinates are optional and
# usually absent. The column is a real PostGIS geography so spatial work in a
# later sprint needs no migration of what is stored now, but nothing in
# Sprint 3 requires it to be populated.
finding_locations = Table(
    "finding_locations", metadata,
    Column("location_id", BigInteger, primary_key=True),
    Column("finding_id", BigInteger,
           ForeignKey("findings.finding_id", ondelete="CASCADE"), nullable=False),
    Column("country", Text),
    Column("state", Text),
    Column("district", Text),
    Column("city", Text),
    Column("name_key", String(160), nullable=False),
    Column("point", Geography(geometry_type="POINT", srid=4326), nullable=True),
    Column("confidence", Numeric(4, 3)),
    # gazetteer | model | metadata — lets a statistic exclude model-inferred
    # geography when rigour matters.
    Column("extraction_method", Text, nullable=False),
    Index("ix_finding_locations_finding", "finding_id"),
    Index("ix_finding_locations_name_key", "name_key"),
    Index("ix_finding_locations_state", "state"),
)


# --- decisions: the audit trail of the routing layer -----------------------
# Every classification is recorded, INCLUDING the ones that caused a document
# not to be analysed. This is what makes "why was this source skipped?" an
# answerable question rather than a shrug.
decisions = Table(
    "decisions", metadata,
    Column("decision_id", BigInteger, primary_key=True),
    Column("run_id", String(32),
           ForeignKey("runs.run_id", ondelete="CASCADE"), nullable=True),
    Column("document_id", BigInteger,
           ForeignKey("documents.document_id", ondelete="CASCADE"), nullable=True),
    Column("decision_type", Text, nullable=False),
    Column("label", Text, nullable=False),
    Column("confidence", Numeric(5, 4)),
    Column("margin", Numeric(5, 4)),
    Column("probabilities", JSONB),
    Column("provider", Text, nullable=False),
    Column("model", Text),
    Column("latency_ms", Integer),
    Column("route", Text),
    Column("route_reason", Text),
    Column("degraded", Boolean, nullable=False, server_default="false"),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Index("ix_decisions_run_id", "run_id"),
    Index("ix_decisions_document_id", "document_id"),
    Index("ix_decisions_type", "decision_type"),
)


# --- contradictions --------------------------------------------------------
# Two findings that cannot both be true. Recorded as a RELATION between them and
# never resolved by picking a winner: the honest output is "sources disagree",
# with both sources still visible.
contradictions = Table(
    "contradictions", metadata,
    Column("contradiction_id", BigInteger, primary_key=True),
    Column("finding_a_id", BigInteger,
           ForeignKey("findings.finding_id", ondelete="CASCADE"), nullable=False),
    Column("finding_b_id", BigInteger,
           ForeignKey("findings.finding_id", ondelete="CASCADE"), nullable=False),
    # numeric_mismatch | date_mismatch | negation — so the UI can say *how*
    # two sources conflict, not merely that they do.
    Column("kind", Text, nullable=False),
    Column("detail", Text),
    Column("detection_method", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    UniqueConstraint("finding_a_id", "finding_b_id", "kind",
                     name="uq_contradictions_pair_kind"),
    Index("ix_contradictions_a", "finding_a_id"),
    Index("ix_contradictions_b", "finding_b_id"),
)
