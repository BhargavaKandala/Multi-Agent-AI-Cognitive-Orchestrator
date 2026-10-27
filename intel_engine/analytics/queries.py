"""Read-only analytics for the dashboard.

**NO MODEL.** Every number here is a SQL aggregate over stored rows, so every
chart can be checked against the query that produced it. That is the Sprint 8
testing requirement — "choropleth correctness vs the SQL it claims to show" —
and the way to satisfy it is for there to be no step between the two.

Each result carries the counts behind it, not just the proportions. A pie chart
showing "60% government sources" over five documents is technically true and
practically meaningless, and the only defence is to always ship the denominator.
"""
from __future__ import annotations

from sqlalchemy import text

from storage.db import engine


def _rows(sql: str, **params) -> list[dict]:
    with engine().connect() as conn:
        return [dict(r) for r in conn.execute(text(sql), params).mappings().all()]


def _scalar(sql: str, default=0, **params):
    with engine().connect() as conn:
        v = conn.execute(text(sql), params).scalar()
    return default if v is None else v


# --- overview --------------------------------------------------------------

def domain_overview() -> dict:
    """The headline numbers, each with what it is counted over."""
    return {
        "documents": _scalar("SELECT count(*) FROM documents"),
        "claims": _scalar("SELECT count(*) FROM findings"),
        "entities": _scalar("SELECT count(*) FROM entities"),
        "relationships": _scalar("SELECT count(*) FROM relationships"),
        "sources": _scalar("SELECT count(*) FROM sources"),
        "runs": _scalar("SELECT count(*) FROM runs"),
        "indexed_chunks": _scalar(
            "SELECT count(*) FROM chunks WHERE embedding IS NOT NULL"),
        "evaluations": _scalar("SELECT count(*) FROM evaluations"),
        # The number that governs whether anything else can be trusted.
        "claims_with_multiple_sources": _scalar("""
            SELECT count(*) FROM (
                SELECT f.statement_key
                FROM findings f JOIN documents d USING (document_id)
                GROUP BY f.statement_key
                HAVING count(DISTINCT d.source_id) > 1) x"""),
    }


def authority_mix() -> list[dict]:
    """Documents by how authoritative their source is.

    Tier 1 is primary government, 5 is everything else. A corpus that is all
    tier 4 news is a different instrument from one grounded in tier 1
    circulars, and this is the view that says which you have.
    """
    return _rows("""
        SELECT COALESCE(s.authority_tier, 5) AS tier,
               count(*) AS documents,
               count(DISTINCT s.source_id) AS distinct_sources
        FROM documents d LEFT JOIN sources s USING (source_id)
        GROUP BY 1 ORDER BY 1""")


def composition_by_type() -> list[dict]:
    return _rows("""
        SELECT COALESCE(doc_type, 'unknown') AS doc_type, count(*) AS documents
        FROM documents GROUP BY 1 ORDER BY 2 DESC""")


# --- trends ----------------------------------------------------------------

def documents_over_time(months: int = 12) -> list[dict]:
    """Documents by the month they were PUBLISHED, not retrieved.

    Published date is the one that means something about the domain; retrieved
    date only describes when this project happened to look. Rows with no
    parsable published date are returned separately rather than being dropped
    into an arbitrary bucket.
    """
    series = _rows("""
        SELECT to_char(date_trunc('month', published_date), 'YYYY-MM') AS month,
               count(*) AS documents
        FROM documents
        WHERE published_date IS NOT NULL
          AND published_date >= (CURRENT_DATE - (:months || ' months')::interval)
        GROUP BY 1 ORDER BY 1""", months=months)
    undated = _scalar(
        "SELECT count(*) FROM documents WHERE published_date IS NULL")
    return {"series": series, "undated_documents": undated,
            "note": ("counted by published date; documents with no parsable "
                     "date are excluded from the series and counted separately")}


def ingestion_over_time(days: int = 30) -> list[dict]:
    return _rows("""
        SELECT to_char(date_trunc('day', retrieved_at), 'YYYY-MM-DD') AS day,
               count(*) AS documents
        FROM documents
        WHERE retrieved_at >= (CURRENT_DATE - (:days || ' days')::interval)
        GROUP BY 1 ORDER BY 1""", days=days)


def quality_over_time(limit: int = 100) -> dict:
    """Composite score per evaluation, oldest first.

    Ships `interpretable` so a three-point line is never presented as a trend.
    """
    series = _rows("""
        SELECT e.run_id,
               to_char(e.created_at, 'YYYY-MM-DD"T"HH24:MI:SS') AS at,
               e.composite::float AS composite,
               e.citation_validity::float AS citation_validity,
               e.sourcing::float AS sourcing,
               e.coverage::float AS coverage,
               e.evidence_depth::float AS evidence_depth,
               e.revisions, r.query
        FROM evaluations e JOIN runs r USING (run_id)
        ORDER BY e.created_at ASC LIMIT :lim""", lim=limit)
    return {
        "series": series,
        "points": len(series),
        "interpretable": len(series) >= 10,
        "note": ("Descriptive only. These runs asked different questions over a "
                 "changing corpus, so this is not a controlled comparison."),
    }


# --- geography -------------------------------------------------------------

def geography() -> dict:
    """Where the findings are, with coordinates when they are known.

    Returns the honest shape of the data, including how specific it is. Every
    location being country-level means a map shows one marker, and that fact is
    in the payload rather than left for the viewer to work out from a sparse map.
    """
    points = _rows("""
        SELECT COALESCE(fl.state, fl.city, fl.district, fl.country) AS place,
               fl.country, fl.state, fl.district, fl.city,
               fl.extraction_method,
               round(ST_Y(fl.point::geometry)::numeric, 4)::float AS lat,
               round(ST_X(fl.point::geometry)::numeric, 4)::float AS lon,
               count(*) AS findings
        FROM finding_locations fl
        WHERE fl.point IS NOT NULL
        GROUP BY 1,2,3,4,5,6,7,8
        ORDER BY findings DESC""")
    # A slot counts only if it holds a REAL place name. Two things used to
    # inflate this badly, and both were measured:
    #
    #   * `city = ''` — an empty string is NOT NULL, so it counted as
    #     city-level precision;
    #   * `city = 'India'` and `state = 'India'` — the extraction model writes
    #     the country into the finer slots (19 rows did). A country name in a
    #     city field is an ABSENCE of a city, so counting it as city-level
    #     claimed 106 city-level locations when many were the country with no
    #     finer detail, and the dashboard showed a column of identical "India"
    #     entries where specific places were expected.
    #
    # `NULLIF(TRIM(...), '')` handles the blanks; comparing against `country`
    # handles the country-name case without hardcoding "India", so this stays
    # correct if the monitored domain ever moves.
    specificity = _rows("""
        WITH cleaned AS (
            SELECT country,
                   NULLIF(TRIM(COALESCE(state, '')), '')    AS state,
                   NULLIF(TRIM(COALESCE(district, '')), '') AS district,
                   NULLIF(TRIM(COALESCE(city, '')), '')     AS city
            FROM finding_locations
        )
        SELECT CASE
                 WHEN city IS NOT NULL
                      AND lower(city) <> lower(COALESCE(country, '')) THEN 'city'
                 WHEN district IS NOT NULL
                      AND lower(district) <> lower(COALESCE(country, '')) THEN 'district'
                 WHEN state IS NOT NULL
                      AND lower(state) <> lower(COALESCE(country, '')) THEN 'state'
                 WHEN country IS NOT NULL THEN 'country'
                 ELSE 'none' END AS level,
               count(*) AS locations
        FROM cleaned GROUP BY 1 ORDER BY 2 DESC""")
    by_method = _rows("""
        SELECT extraction_method, count(*) AS locations,
               count(point) AS with_coordinates
        FROM finding_locations GROUP BY 1 ORDER BY 2 DESC""")
    total = _scalar("SELECT count(*) FROM finding_locations")
    placed = _scalar(
        "SELECT count(*) FROM finding_locations WHERE point IS NOT NULL")
    sub_country = sum(r["locations"] for r in specificity
                      if r["level"] in ("state", "district", "city"))
    return {
        "points": points,
        "locations": total,
        "with_coordinates": placed,
        "by_specificity": specificity,
        "by_extraction_method": by_method,
        "distinct_markers": len(points),
        "sub_country_locations": sub_country,
        # The limit, stated rather than implied by an empty-looking map.
        "mappable": sub_country > 0,
        "note": ("Coordinates come from a static gazetteer (approximate state "
                 "centroids), never from a model. No boundary polygons exist, "
                 "so a point map is supportable and a choropleth is not."
                 if placed else "No coordinates resolved yet."),
    }


# --- source exploration ----------------------------------------------------

def source_explorer() -> list[dict]:
    """Every source with what it has actually contributed.

    `avg_chars` is the one to watch: a source averaging a few hundred characters
    is being fetched but not really read, which costs a full reasoning pass and
    yields little. That is how the 97-character extraction was found.
    """
    return _rows("""
        SELECT s.source_id, s.name, s.doc_type, s.authority_tier, s.licence,
               count(d.document_id) AS documents,
               count(DISTINCT f.finding_id) AS claims,
               round(AVG(length(d.content))) AS avg_chars,
               min(length(d.content)) AS min_chars,
               to_char(max(d.retrieved_at), 'YYYY-MM-DD') AS last_seen
        FROM sources s
        LEFT JOIN documents d USING (source_id)
        LEFT JOIN findings f ON f.document_id = d.document_id
        GROUP BY s.source_id, s.name, s.doc_type, s.authority_tier, s.licence
        ORDER BY documents DESC, s.name""")


def thin_documents(max_chars: int = 400) -> list[dict]:
    """Documents short enough that analysing them was probably wasted effort."""
    return _rows("""
        SELECT d.document_id, d.title, s.name AS source,
               length(d.content) AS chars, d.url
        FROM documents d LEFT JOIN sources s USING (source_id)
        WHERE d.content IS NOT NULL AND length(d.content) < :mx
        ORDER BY chars ASC LIMIT 50""", mx=max_chars)


def entity_graph(limit: int = 40) -> dict:
    """Entities and the evidence-backed edges between them.

    Edges come from `relationships` joined to `relationship_evidence`, so an
    edge with no evidence cannot appear — it does not exist to begin with.
    """
    nodes = _rows("""
        SELECT e.entity_id, e.canonical_name, e.entity_type,
               count(DISTINCT fe.finding_id) AS findings
        FROM entities e LEFT JOIN finding_entities fe USING (entity_id)
        GROUP BY 1,2,3 ORDER BY findings DESC, e.canonical_name LIMIT :lim""",
                  lim=limit)
    edges = _rows("""
        SELECT r.relationship_id, r.predicate,
               a.canonical_name AS subject, a.entity_id AS subject_id,
               b.canonical_name AS object,  b.entity_id AS object_id,
               count(DISTINCT re.document_id) AS evidence_documents
        FROM relationships r
        JOIN entities a ON a.entity_id = r.subject_entity_id
        JOIN entities b ON b.entity_id = r.object_entity_id
        JOIN relationship_evidence re USING (relationship_id)
        GROUP BY 1,2,3,4,5,6 ORDER BY evidence_documents DESC LIMIT :lim""",
                  lim=limit)
    return {"nodes": nodes, "edges": edges,
            "note": "every edge is backed by at least one evidence document"}
