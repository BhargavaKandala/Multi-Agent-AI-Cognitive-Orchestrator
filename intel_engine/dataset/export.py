"""Build training examples from what the system has actually produced.

Two kinds, because they teach different things:

  **extraction** — document text in, structured claims out. This is the task the
  3B does most often, so it is the one a fine-tune would most plausibly improve.

  **grounded_answer** — a question plus numbered passages in, a cited answer out.
  Only exported from runs that cleared the Sprint 7 quality floor, so the model
  learns from answers that were measured to be properly sourced rather than from
  whatever it happened to produce.

Every example carries `document_id`, which is what makes a leak-free split
possible, and `provenance`, so any example can be traced back to the exact row
it came from. An example with no provenance is not training data for this
project — it is an unsourced assertion, which is the thing the whole system
exists to avoid producing.

No model is called. Examples are assembled from stored rows only.
"""
from __future__ import annotations

import json

from sqlalchemy import text

from storage.db import engine

from . import quality

EXTRACTION_INSTRUCTION = (
    "Extract the factual claims from this document. For each claim give its "
    "type, a self-contained statement, and the organisations involved. Use only "
    "what the document states."
)

ANSWER_INSTRUCTION = (
    "Answer the question using only the numbered passages. Cite every claim "
    "with the passage number it came from. If the passages do not contain "
    "enough to answer, say so."
)


def _rows(sql: str, **p) -> list[dict]:
    with engine().connect() as conn:
        return [dict(r) for r in conn.execute(text(sql), p).mappings().all()]


def extraction_examples() -> tuple[list[dict], dict]:
    """One example per qualifying document: its text -> its accepted claims."""
    docs = _rows("""
        SELECT d.document_id, d.title, d.url, d.content,
               length(d.content) AS chars,
               s.name AS source_name, s.authority_tier,
               count(f.finding_id) AS findings
        FROM documents d
        JOIN findings f ON f.document_id = d.document_id
        LEFT JOIN sources s ON s.source_id = d.source_id
        GROUP BY d.document_id, d.title, d.url, d.content, s.name,
                 s.authority_tier
        ORDER BY d.document_id""")

    rejected: dict[str, int] = {}
    examples: list[dict] = []

    for d in docs:
        # Title + opening of the body, matching what the ingestion gate reads,
        # so a document is judged the same way on the way in and on the way out.
        reason = quality.document_ok(
            d["chars"], d["findings"],
            topic_text=f"{d['title']} {(d['content'] or '')[:600]}")
        if reason:
            rejected[reason] = rejected.get(reason, 0) + 1
            continue

        claims = _rows("""
            SELECT f.finding_id, f.finding_type, f.statement, f.event_date,
                   COALESCE(json_agg(DISTINCT e.canonical_name)
                            FILTER (WHERE e.canonical_name IS NOT NULL),
                            '[]') AS entities
            FROM findings f
            LEFT JOIN finding_entities fe ON fe.finding_id = f.finding_id
            LEFT JOIN entities e ON e.entity_id = fe.entity_id
            WHERE f.document_id = :doc
            GROUP BY f.finding_id, f.finding_type, f.statement, f.event_date
            ORDER BY f.finding_id""", doc=d["document_id"])
        if not claims:
            rejected["no_accepted_findings"] = rejected.get(
                "no_accepted_findings", 0) + 1
            continue

        target = {"claims": [
            {"type": c["finding_type"], "statement": c["statement"],
             "entities": (c["entities"] if isinstance(c["entities"], list)
                          else json.loads(c["entities"] or "[]")),
             **({"event_date": str(c["event_date"])} if c["event_date"] else {})}
            for c in claims]}

        examples.append({
            "task": "extraction",
            "instruction": EXTRACTION_INSTRUCTION,
            "input": (d["content"] or "").strip(),
            "output": json.dumps(target, ensure_ascii=False, indent=None),
            "document_id": d["document_id"],
            "provenance": {
                "document_id": d["document_id"], "url": d["url"],
                "title": d["title"], "source": d["source_name"],
                "authority_tier": d["authority_tier"],
                "finding_ids": [c["finding_id"] for c in claims],
            },
        })

    return examples, {"candidates": len(docs), "accepted": len(examples),
                      "rejected": rejected}


def answer_examples() -> tuple[list[dict], dict]:
    """One example per run that cleared the quality floor."""
    runs = _rows("""
        SELECT r.run_id, r.query, r.agent_trace,
               e.composite::float AS composite, e.passed
        FROM runs r JOIN evaluations e USING (run_id)
        WHERE r.task_type = 'multi_agent'
        ORDER BY e.created_at""")

    rejected: dict[str, int] = {}
    examples: list[dict] = []

    for r in runs:
        # The answer and its passages live in the run payload rather than in a
        # column, so a run with no recoverable text is skipped rather than
        # guessed at.
        trace = r["agent_trace"] or {}
        answer = (trace.get("final_answer") or "").strip() if isinstance(
            trace, dict) else ""
        if not answer:
            rejected["empty_output"] = rejected.get("empty_output", 0) + 1
            continue
        reason = quality.answer_ok(r["composite"], r["passed"], True)
        if reason:
            rejected[reason] = rejected.get(reason, 0) + 1
            continue
        examples.append({
            "task": "grounded_answer",
            "instruction": ANSWER_INSTRUCTION,
            "input": r["query"] or "",
            "output": answer,
            "document_id": None,
            "provenance": {"run_id": r["run_id"], "composite": r["composite"]},
        })

    return examples, {"candidates": len(runs), "accepted": len(examples),
                      "rejected": rejected}
