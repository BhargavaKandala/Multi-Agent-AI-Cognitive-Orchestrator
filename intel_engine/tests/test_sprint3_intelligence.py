"""Sprint 3 verification — the persistent intelligence layer.

    venv\\Scripts\\python.exe -m tests.test_sprint3_intelligence

No model is called. Everything a model would decide is stubbed, so this suite
tests what the CODE guarantees: normalisation, validation, provenance, routing,
corroboration and contradiction. Those are the properties that must hold on
every run regardless of what any model says on the day.

Database sections create rows under a dedicated prefix and clean up after
themselves.
"""

import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, select  # noqa: E402

import intelligence  # noqa: E402
import storage  # noqa: E402
from decision import routing  # noqa: E402
from decision.base import (DEEP_ANALYSIS, RELEVANCE, Decision,  # noqa: E402
                           decision_from_distribution, degraded_decision,
                           softmax_over)
from decision.local_logit import LocalLogitProvider  # noqa: E402
from intelligence.schemas import (ExtractedFinding,  # noqa: E402
                                  ExtractedRelationship, ExtractionResult)
from storage.db import engine  # noqa: E402
from storage.models import (contradictions, documents, entities,  # noqa: E402
                            entity_aliases, findings, relationships,
                            retrievals, runs)

RESULTS: list[tuple[str, bool, str]] = []
TEST_URL = "http://sprint3-test/"
RUN = "t3_" + uuid.uuid4().hex[:8]


def check(label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((label, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if detail:
        print(f"        {detail}")


class Art:
    def __init__(self, url, title, content):
        self.url, self.title, self.content = url, title, content
        self.source, self.published_at, self.image_url = "T3 Wire", "2026-09-20", None


def cleanup():
    with engine().begin() as conn:
        ids = [r[0] for r in conn.execute(
            select(documents.c.document_id)
            .where(documents.c.url.like(f"{TEST_URL}%"))).all()]
        if ids:
            conn.execute(delete(findings).where(findings.c.document_id.in_(ids)))
            conn.execute(delete(documents).where(documents.c.document_id.in_(ids)))
        conn.execute(delete(entity_aliases).where(
            entity_aliases.c.surface_form.like("T3X%")))
        conn.execute(delete(entities).where(entities.c.canonical_name.like("T3X%")))
        # retrievals cascade from runs, but delete explicitly so the test does
        # not depend on the FK behaviour it is partly there to verify.
        conn.execute(delete(retrievals).where(retrievals.c.run_id.like("t3m_%")))
        conn.execute(delete(runs).where(runs.c.run_id.like("t3m_%")))


def main() -> int:
    print("=== 1. Entity normalisation (deterministic) ===")
    nk = intelligence.name_key
    for label, names in [
        ("jurisdiction", ["Government of India", "Indian government",
                          "India government", "Govt. of India", "GoI"]),
        ("ministry", ["Ministry of Education",
                      "Ministry of Education, Government of India", "MoE",
                      "Education Ministry", "Min. of Education"]),
        ("commission", ["UGC", "University Grants Commission",
                        "University Grants Commission (New Delhi)"]),
    ]:
        keys = {nk(n) for n in names}
        check(f"{label}: {len(names)} spellings -> one key",
              len(keys) == 1 and all(keys), str(keys))

    for a, b in [("Ministry of Education", "Ministry of Health"),
                 ("UGC", "AICTE"), ("NCERT", "NEP"),
                 ("Government of India", "Ministry of Education")]:
        check(f"distinct: {a} != {b}", nk(a) != nk(b))

    check("empty input yields empty key, never a shared one", nk("") == "")
    check("a name of only stopwords does not collapse to empty",
          nk("Government of India") != "",
          "an empty key would merge every such entity into one")

    print("\n=== 2. Statement keys and Indian numbering ===")
    sk = intelligence.statement_key
    a = sk("The Ministry allocated Rs 36,006 crore to Madhya Pradesh for schools")
    b = sk("Rs 36,006 crore was allocated by the Ministry to Madhya Pradesh for schools")
    c = sk("The Ministry allocated Rs 12,000 crore to Kerala for teacher training")
    check("paraphrase of one claim shares a key", a == b)
    check("a different claim does not", a != c)
    nums = intelligence.numbers_in
    check("crore scaling", nums("Rs 36,006 crore") == [360060000000.0],
          str(nums("Rs 36,006 crore")))
    check("crore and billion compare equal",
          nums("Rs 36,006 crore") == nums("Rs 360.06 billion"),
          "without this every cross-source figure reads as a conflict")
    check("lakh scaling", nums("5 lakh students") == [500000.0])

    print("\n=== 3. Extraction validation rejects bad structure ===")
    good = {"finding_type": "funding",
            "statement": "The Ministry of Education allocated Rs 36,006 crore to "
                         "Madhya Pradesh for school infrastructure in 2026.",
            "entities": [{"name": "Ministry of Education",
                          "entity_type": "government_body"}],
            "confidence": 0.8}
    check("a well-formed finding validates",
          ExtractedFinding.model_validate(good).finding_type == "funding")

    bad_cases = [
        ("invented finding_type", {**good, "finding_type": "vibes"}),
        ("statement too short", {**good, "statement": "Funding rose."}),
        ("meta-commentary", {**good,
                             "statement": "This article discusses the education "
                                          "budget and its implications for states."}),
        ("confidence out of range", {**good, "confidence": 1.7}),
        ("entity name empty", {**good, "entities": [{"name": "",
                                                     "entity_type": "organisation"}]}),
    ]
    for label, payload in bad_cases:
        try:
            ExtractedFinding.model_validate(payload)
            check(f"rejects {label}", False, "accepted invalid input")
        except Exception:
            check(f"rejects {label}", True)

    try:
        ExtractedRelationship.model_validate(
            {"subject": "UGC", "predicate": "regulates", "object": "ugc"})
        check("rejects self-referential relationship", False)
    except Exception:
        check("rejects self-referential relationship", True)
    try:
        ExtractedRelationship.model_validate(
            {"subject": "A", "predicate": "befriends", "object": "B"})
        check("rejects invented predicate", False)
    except Exception:
        check("rejects invented predicate", True)

    print("\n=== 4. Unanchored relationships are dropped ===")
    from intelligence.extract import _validate
    from intelligence.schemas import ValidationReport
    raw = ExtractionResult(
        findings=[ExtractedFinding.model_validate(good)],
        relationships=[
            ExtractedRelationship(subject="Ministry of Education",
                                  predicate="funds", object="Ghost Authority"),
        ])
    rep = ValidationReport()
    out = _validate(raw, rep)
    check("relationship with an endpoint in no finding is dropped",
          len(out.relationships) == 0 and rep.proposed_relationships == 1,
          "no stored evidence mentions it, so there is no provenance for the edge")
    check("the rejection is recorded, not silent", bool(rep.rejections))

    print("\n=== 5. Decision probabilities ===")
    dist = softmax_over({"YES": -0.0026, "NO": -6.19})
    check("logprobs become a distribution summing to 1",
          abs(sum(dist.values()) - 1.0) < 1e-6, str({k: round(v, 4) for k, v in dist.items()}))
    check("the stronger logprob wins", dist["YES"] > 0.99)
    d = decision_from_distribution(RELEVANCE, {"RELEVANT": 0.8, "PARTIAL": 0.15,
                                               "OFFTOPIC": 0.05},
                                   provider="p", model="m", latency_ms=5)
    check("margin is top minus runner-up", abs(d.margin - 0.65) < 1e-9, str(d.margin))
    deg = degraded_decision(RELEVANCE, provider="p", model="m", note="unavailable")
    check("a failed decision is degraded with zero confidence, not a guess",
          deg.degraded and deg.confidence == 0.0 and deg.label == RELEVANCE.safe_label)

    print("\n=== 6. Label matching survives tokenisation ===")
    match = LocalLogitProvider._match_labels
    got = match(RELEVANCE, {" RELEVANT": -0.1, "OFF": -2.0, "banana": -9.0})
    check("leading space and truncation both map to labels",
          set(got) == {"RELEVANT", "OFFTOPIC"}, str(got))
    check("an unrelated token is ignored", "banana" not in got)
    check("no label present yields nothing (reported, not guessed)",
          match(RELEVANCE, {"banana": -1.0}) == {})

    print("\n=== 7. Confidence-gated routing ===")
    def dec(name, label, conf, margin=0.5, degraded=False):
        return Decision(decision_type=name, label=label, confidence=conf,
                        margin=margin, provider="t", model="t", latency_ms=1,
                        degraded=degraded)

    r = routing.route({"relevance": dec("relevance", "OFFTOPIC", 0.97),
                       "deep_analysis_required": dec("deep_analysis_required", "NO", 0.9)})
    check("confidently off-topic -> skip", r.route == routing.SKIP and not r.analyse)

    r = routing.route({"relevance": dec("relevance", "RELEVANT", 0.95),
                       "deep_analysis_required": dec("deep_analysis_required", "YES", 0.9)})
    check("relevant + specific -> deep", r.route == routing.DEEP and r.analyse)

    r = routing.route({"relevance": dec("relevance", "RELEVANT", 0.40)})
    check("low-confidence relevance -> review, NOT skip",
          r.route == routing.REVIEW,
          "uncertainty must earn scrutiny; never discard on a weak signal")

    r = routing.route({"relevance": dec("relevance", "RELEVANT", 0.95, margin=0.02),
                       "deep_analysis_required": dec("deep_analysis_required", "YES", 0.9)})
    check("high confidence but tiny margin -> review",
          r.route == routing.REVIEW,
          "0.51/0.49 and 0.51/0.02 must not be treated alike")

    r = routing.route({"relevance": dec("relevance", "RELEVANT", 0.95),
                       "deep_analysis_required": dec("deep_analysis_required", "NO", 0.9),
                       "importance": dec("importance", "HIGH", 0.9)})
    check("thin but important -> deep", r.route == routing.DEEP)

    r = routing.route({"relevance": dec("relevance", "RELEVANT", 0.95),
                       "deep_analysis_required": dec("deep_analysis_required", "NO", 0.9),
                       "importance": dec("importance", "LOW", 0.9)})
    check("thin and unimportant -> validate (stored, not analysed)",
          r.route == routing.VALIDATE)

    r = routing.route({"relevance": dec("relevance", "RELEVANT", 0.95),
                       "deep_analysis_required": dec("deep_analysis_required", "YES", 0.9),
                       "prompt_injection_risk": dec("prompt_injection_risk", "YES", 0.95)})
    check("suspected injection -> review, held from the reasoner",
          r.route == routing.REVIEW)

    r = routing.route({"relevance": dec("relevance", "RELEVANT", 0.0, degraded=True)})
    check("a degraded decision routes to review, never skip",
          r.route == routing.REVIEW)

    print("\n=== 8. Corroboration counts SOURCES, not documents ===")
    def row(fid, doc, src, name, statement="x", chash=None, ev=None):
        return {"finding_id": fid, "document_id": doc, "source_id": src,
                "source_name": name, "statement": statement,
                "statement_key": "k1", "content_hash": chash,
                "published_date": "2026-09-01", "event_date": ev}

    one = intelligence.assess([row(1, 10, 100, "A")])
    check("one source -> single_source", one.status == intelligence.SINGLE)

    same_src = intelligence.assess([row(1, 10, 100, "A"), row(2, 11, 100, "A")])
    check("two documents from ONE source -> multi_source, not independent",
          same_src.status == intelligence.MULTI,
          "the same outlet repeating itself is not confirmation")

    indep = intelligence.assess([row(1, 10, 100, "A"), row(2, 11, 200, "B")])
    check("two distinct sources -> independently_corroborated",
          indep.status == intelligence.INDEPENDENT)
    check("distinct source count is reported", indep.supporting_source_count == 2)

    synd = intelligence.assess([row(1, 10, 100, "A", chash="SAME"),
                                row(2, 11, 200, "B", chash="SAME")])
    check("identical body across outlets -> multi_source, NOT independent",
          synd.status == intelligence.MULTI,
          "syndication is one report, however many sites carry it")
    check("syndication is flagged explicitly", synd.syndicated is True)

    # --- regression: syndication is a property of DOCUMENTS, not findings ----
    # Every case above uses distinct document ids, so a document contributing
    # more than one finding was never exercised. It reported `syndicated` by
    # counting its own hash twice.
    twice = intelligence.assess([row(1, 10, 100, "A", chash="SAME"),
                                 row(2, 10, 100, "A", chash="SAME")])
    check("two findings from ONE document are not syndication",
          twice.syndicated is False,
          "a document repeating a hash it alone owns is one document")
    check("one document, two findings -> still single_source",
          twice.status == intelligence.SINGLE,
          "support is counted in sources, and there is one")

    # The consequence that actually mattered: `syndicated` vetoes INDEPENDENT,
    # so this previously demoted genuine two-source corroboration.
    indep2 = intelligence.assess([row(1, 10, 100, "A", chash="AAA"),
                                  row(2, 10, 100, "A", chash="AAA"),
                                  row(3, 11, 200, "B", chash="BBB")])
    check("a source yielding two findings still corroborates independently",
          indep2.status == intelligence.INDEPENDENT,
          "distinct bodies from distinct sources; the repeat is not syndication")
    check("distinct sources still counted correctly alongside the repeat",
          indep2.supporting_source_count == 2)

    print("\n=== 9. Contradiction detection ===")
    conflicts = intelligence.detect([
        row(1, 10, 100, "A", "Allocation is Rs 36,006 crore for the state"),
        row(2, 11, 200, "B", "Allocation is Rs 12,000 crore for the state"),
    ])
    check("incompatible figures are detected", len(conflicts) == 1
          and conflicts[0].kind == "numeric_mismatch",
          conflicts[0].detail if conflicts else "none found")

    agree = intelligence.detect([
        row(1, 10, 100, "A", "Allocation is Rs 36,006 crore"),
        row(2, 11, 200, "B", "About Rs 36,000 crore was allocated"),
    ])
    check("rounded restatement is NOT a contradiction", agree == [],
          "36,006 vs 36,000 is within tolerance")

    # CONTRACT CHANGED, DELIBERATELY. This previously asserted that a document
    # disagreeing with itself produced NOTHING. It is still not a *source*
    # conflict -- but dropping it silently meant the extraction artefact was
    # never surfaced and so never fixed. It is now reported under its own kind,
    # which keeps the two situations distinguishable while making both visible.
    same_doc = intelligence.detect([
        row(1, 10, 100, "A", "Allocation is Rs 36,006 crore"),
        row(2, 10, 100, "A", "Allocation is Rs 12,000 crore"),
    ])
    check("a document disagreeing with ITSELF is surfaced, not dropped",
          len(same_doc) == 1, "silently dropping it meant it never got fixed")
    check("...and is labelled as self-contradiction, not a source conflict",
          same_doc[0].kind == intelligence.SELF_NUMERIC,
          "an extraction artefact and a source disagreement need different fixes")
    check("...and says so in the detail", "extraction artefact" in same_doc[0].detail)

    dates = intelligence.detect([
        row(1, 10, 100, "A", "The scheme was approved", ev=date(2026, 3, 1)),
        row(2, 11, 200, "B", "The scheme was approved", ev=date(2026, 5, 1)),
    ])
    check("diverging dates across two sources are detected", len(dates) == 1)
    # Named DIVERGENCE rather than MISMATCH on purpose: two findings about one
    # body carrying different dates may be two separate events, not a
    # disagreement. Live data produced exactly that (1953 and 2024 for the same
    # body), so the label states what the code can actually establish.
    check("...and labelled divergence, not mismatch",
          dates[0].kind == intelligence.DATE_DIVERGENCE,
          "asserting a contradiction the evidence does not support is overclaiming")
    check("...with the caveat attached",
          "needs review" in dates[0].detail or "separate" in dates[0].detail)

    print("\n=== 10. Persistence and provenance (database) ===")
    health = storage.healthcheck()
    if not health.get("connected"):
        check("database reachable", False, health.get("error", ""))
        return summary()
    cleanup()

    uid = storage.upsert_document(
        Art(TEST_URL + "doc-a", "T3 test document",
            "The Ministry of Education allocated funds to Madhya Pradesh."),
        query="t3")
    with engine().connect() as conn:
        doc_id = conn.execute(select(documents.c.document_id)
                              .where(documents.c.doc_uid == uid)).scalar_one()

    result = ExtractionResult(
        findings=[ExtractedFinding.model_validate({
            "finding_type": "funding",
            "statement": "The Ministry of Education allocated Rs 36,006 crore to "
                         "Madhya Pradesh for school infrastructure in 2026.",
            "entities": [{"name": "T3X Ministry of Education",
                          "entity_type": "government_body", "role": "actor"},
                         {"name": "T3X Madhya Pradesh", "entity_type": "location"}],
            "locations": [{"country": "India", "state": "Madhya Pradesh"}],
            "confidence": 0.9})],
        relationships=[ExtractedRelationship(subject="T3X Ministry of Education",
                                             predicate="funds",
                                             object="T3X Madhya Pradesh")])
    pr = intelligence.persist_extraction(result, document_id=doc_id, run_id=None,
                                         extraction_model="test-model")
    check("finding written", pr.findings_written == 1, str(pr.as_dict()))
    check("entities created", pr.entities_created == 2)
    check("relationship written with evidence",
          pr.relationships_written == 1 and pr.evidence_written == 1,
          "an edge with no evidence row must not exist")
    check("location written", pr.locations_written == 1)

    with engine().connect() as conn:
        fid = conn.execute(select(findings.c.finding_id)
                           .where(findings.c.document_id == doc_id)).scalar_one()
    prov = storage.finding_provenance(fid)
    check("provenance resolves claim -> document -> source",
          prov and prov["document_id"] == doc_id and prov["url"].startswith(TEST_URL),
          prov["url"] if prov else "none")
    check("provenance carries the entities", len(prov["entities"]) == 2)
    check("provenance carries the location", len(prov["locations"]) == 1)
    check("location is labelled model-derived, not asserted as gazetteer",
          prov["locations"][0]["extraction_method"] == "model")

    # Re-persisting the same knowledge must not duplicate the edge.
    pr2 = intelligence.persist_extraction(result, document_id=doc_id, run_id=None,
                                          extraction_model="test-model")
    check("a repeated relationship adds evidence, not a duplicate edge",
          pr2.relationships_written == 0,
          "that is what makes relationship corroboration countable")
    check("aliases are reused on the second pass", pr2.entities_created == 0)

    print("\n=== 11. Alias resolution across spellings ===")
    from intelligence.persist import resolve_entity
    with engine().begin() as conn:
        first = resolve_entity(conn, "T3X Ministry of Education", "government_body")
        second = resolve_entity(conn, "T3X Education Ministry", "government_body")
        third = resolve_entity(conn, "T3X Ministry of Education, Government of India",
                               "government_body")
    check("three spellings resolve to ONE entity",
          first == second == third, f"{first}, {second}, {third}")

    print("\n=== 12. Retrieval metadata and retained run metrics ===")
    rid = "t3m_" + uuid.uuid4().hex[:8]
    storage.begin_run(rid, query="t3m probe query")

    with engine().connect() as conn:
        row = conn.execute(select(runs.c.query, runs.c.status)
                           .where(runs.c.run_id == rid)).first()
    check("begin_run opens the record before any work",
          row is not None and row[0] == "t3m probe query",
          "a run that retrieves nothing must still leave a trace")

    # Two candidates: one enriched into a document, one REJECTED by the gate.
    # The rejected one is the whole point of this table.
    written = storage.record_retrievals(rid, [
        {"rank": 1, "title": "kept", "source_name": "UGC", "url": "http://t3m/a",
         "gate_score": 0.81, "gate_status": "analysed", "gate_matched": ["policy"],
         "content_chars": 4200, "outcome": "enriched", "query": "t3m probe query",
         "search_terms": "education policy"},
        {"rank": 2, "title": "refused", "source_name": "Noise", "url": "http://t3m/b",
         "gate_score": 0.04, "gate_status": "dropped", "gate_matched": [],
         "content_chars": None, "outcome": "not_enriched", "query": "t3m probe query",
         "search_terms": "education policy"},
    ])
    check("both candidates recorded, kept and rejected alike", written == 2)

    got = storage.retrieval_rows(run_id=rid)
    check("retrieval rows read back", len(got) == 2)
    dropped = [r for r in got if r["gate_status"] == "dropped"]
    check("a REJECTED candidate is retained with its score",
          len(dropped) == 1 and dropped[0]["gate_score"] == 0.04,
          "gate precision over time is unmeasurable if discards are forgotten")
    check("a rejected candidate needs no document row",
          dropped[0]["document_id"] is None,
          "it was never enriched, so there is nothing to point at")
    check("it is still fully described without one",
          bool(dropped[0]["url"] and dropped[0]["title"]))
    check("filtering by gate_status works",
          len(storage.retrieval_rows(run_id=rid, gate_status="dropped")) == 1)

    storage.finish_run(rid, status="done", source_count=1, elapsed_s=12.5,
                       metrics={"analysed": 1, "skipped": 1,
                                "reasoning_calls_avoided": 1})
    hist = [r for r in storage.run_history(limit=200) if r["run_id"] == rid]
    check("finish_run closes the record", hist and hist[0]["status"] == "done",
          "every real run in the table said 'running' forever before this")
    check("per-run metrics survive the process",
          hist[0]["metrics"].get("reasoning_calls_avoided") == 1,
          "they were computed and discarded, so no trend was computable")
    check("elapsed and source count are retained",
          hist[0]["elapsed_s"] == 12.5 and hist[0]["source_count"] == 1)

    # The distinction that keeps the trend honest.
    rid2 = "t3m_" + uuid.uuid4().hex[:8]
    storage.begin_run(rid2, query="t3m unmeasured")
    storage.finish_run(rid2, status="done")
    h2 = [r for r in storage.run_history(limit=200) if r["run_id"] == rid2]
    check("a run with no metrics reports null, not zeroes",
          h2 and h2[0]["metrics"] is None,
          "'not measured' and 'measured as none' are different claims")

    summary_stats = storage.retrieval_summary()
    check("summary counts retrievals by gate status",
          summary_stats["by_gate_status"].get("dropped", 0) >= 1)
    check("summary separates measured runs from total runs",
          summary_stats["runs_with_metrics"] <= summary_stats["runs_total"])

    cleanup()
    return summary()


def summary() -> int:
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 62)
    print(f"SPRINT 3: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    for label, _ok, detail in failed:
        print(f"  FAILED: {label}  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
