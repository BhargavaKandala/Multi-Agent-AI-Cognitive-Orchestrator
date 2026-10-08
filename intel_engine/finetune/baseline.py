"""Measure the current prompt-only model on held-out examples.

**This is the half of the experiment that can run today**, and it is the half
that must happen first. You cannot claim a fine-tune beat anything without
having measured what it beat, and the baseline needs no GPU and no training
data — only the model already running and whatever held-out examples exist.

Establishing it now also protects against the commonest way a fine-tuning claim
goes wrong: measuring the baseline *after* seeing the candidate's score, when it
is too late to notice that the comparison was never like-for-like.

THE BASELINE MUST BE THE REAL SYSTEM, NOT A RECONSTRUCTION OF IT

The first version of this file got that wrong, and the wrongness was
instructive. It called `llm.invoke(prompt)` directly, and scored **0% schema
validity** across every example — the model returned prose, because nothing had
constrained it to JSON.

The production extraction path does not call the model that way. It uses
`with_structured_output(ExtractionResult, method="json_schema")`, which
constrains generation with a grammar that small local models follow far more
reliably than free-form instructions. Measuring without that constraint
measures a configuration the system never runs.

Left uncorrected, that 0% would have become the number a fine-tune was compared
against, and any trained model would have looked like a breakthrough: "schema
validity 0% → 95%". The comparison would have been meaningless and the write-up
would have been confident. This is the exact failure the sprint's "same scorer,
same tasks" requirement exists to prevent, and it is worth noting that it
appeared on the first run.

So both modes are available and the report says which was used:

  constrained   (default) the production path, grammar-constrained
  raw           free-form prompting, for the separate question of how much the
                grammar is contributing
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .metric import aggregate, score_one


def load_examples(path: str | Path) -> list[dict]:
    """Read a JSONL export and keep the extraction examples."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"no examples at {p}")
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        ex = json.loads(line)
        if ex.get("task") == "extraction":
            rows.append(ex)
    return rows


def _as_claims_json(result) -> str:
    """Render a validated ExtractionResult into the dataset's output shape.

    The metric compares against the stored training target, so a structured
    result has to be serialised the same way the exporter serialises it —
    otherwise the comparison fails on formatting rather than on content.
    """
    claims = []
    for f in (getattr(result, "findings", None) or []):
        claim = {"type": getattr(f, "finding_type", None),
                 "statement": getattr(f, "statement", "") or "",
                 "entities": [getattr(e, "name", None) or str(e)
                              for e in (getattr(f, "entities", None) or [])]}
        claims.append(claim)
    return json.dumps({"claims": claims}, ensure_ascii=False)


def run(examples: list[dict], *, model_role: str = "extractor",
        limit: int | None = None, mode: str = "constrained",
        on_progress=None) -> dict:
    """Run the current model over examples and score every output.

    `mode="constrained"` is the default and the one that matters: it uses the
    same grammar-constrained path the pipeline uses, so the number produced is
    the real system's behaviour. `mode="raw"` answers a different question —
    how much the grammar is contributing — and must never be used as the
    baseline for a fine-tune comparison.

    Serial on purpose. One Ollama daemon on a CPU-pinned machine serialises
    model calls anyway, so concurrency would add contention and make the
    per-example timings unreadable.
    """
    from engine import get_llm
    from intelligence.schemas import ExtractionResult

    rows = examples[:limit] if limit else examples
    llm = get_llm(model_role)
    structured = (llm.with_structured_output(ExtractionResult,
                                             method="json_schema")
                  if mode == "constrained" else None)

    scores, per_example = [], []
    t0 = time.perf_counter()
    for i, ex in enumerate(rows, 1):
        prompt = f"{ex['instruction']}\n\nDOCUMENT\n{ex['input']}\n\nJSON"
        started = time.perf_counter()
        try:
            if structured is not None:
                out = structured.invoke(prompt)
                text = _as_claims_json(out) if out is not None else ""
                err = None if out is not None else "model returned no structure"
            else:
                raw = llm.invoke(prompt)
                text = getattr(raw, "content", None) or str(raw)
                err = None
        except Exception as exc:                               # noqa: BLE001
            # A failed call is a result, not a crash: a model that cannot be
            # reached scores zero rather than aborting the measurement.
            text, err = "", f"{type(exc).__name__}: {exc}"
        elapsed = time.perf_counter() - started

        s = score_one(text, ex["output"])
        if err and not s.schema_error:
            s.schema_error = err
        scores.append(s)
        per_example.append({
            "document_id": ex.get("document_id"),
            "elapsed_s": round(elapsed, 2),
            "score": s.as_dict(),
            "call_error": err,
        })
        if on_progress:
            on_progress(i, len(rows), s)

    report = aggregate(scores)
    report.update({
        "model_role": model_role,
        # Which path produced this number. A comparison across different modes
        # is not a comparison, so the mode travels with the result.
        "mode": mode,
        "mode_note": ("constrained = the production grammar-constrained path; "
                      "raw = free-form prompting, which the system never uses"),
        "total_s": round(time.perf_counter() - t0, 1),
        "mean_s_per_example": round(
            (time.perf_counter() - t0) / max(1, len(rows)), 2),
        "per_example": per_example,
    })
    return report
