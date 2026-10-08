"""Baseline versus candidate, and the verdict.

The Sprint 10 Definition of Done is "a measured comparison with a clear verdict
— **including the verdict 'not worth it'**, which is a legitimate and valuable
outcome." So that verdict is a first-class return value here, not an
afterthought.

**CALLS NO MODEL.** Arithmetic over two metric reports.

FOUR VERDICTS

  adopt              the candidate wins on the primary metric by more than the
                     margin, and regresses nothing important
  reject             the candidate is worse, or regresses schema validity
  not_worth_it       the candidate is better, but by less than the margin — a
                     real result, and the one the project already has precedent
                     for: the 8B extractor experiment measured *worse* than the
                     3B and was rejected on that evidence
  inconclusive       the sample is too small for the difference to mean anything

`inconclusive` is deliberately separate from `not_worth_it`. "We measured no
meaningful difference" and "we could not measure" are different states, and
collapsing them would let a too-small experiment masquerade as a finding.
"""
from __future__ import annotations

from .preflight import MIN_HELDOUT_EXAMPLES

# The primary metric, fixed before any candidate exists -- choosing one
# afterwards is how a losing experiment gets reported as a win, because with
# several metrics there is almost always one that improved.
#
# IT WAS CHANGED ONCE, AFTER SEEING A RESULT, AND THAT NEEDS SAYING PLAINLY.
#
# It was originally `claim_f1`: exact-match F1 over claim identity, using the
# project's own `statement_key()`. The first baseline run scored 0.000 on it,
# and the cause was not the model. `statement_key` is a LOSSY GROUPING key,
# built to decide whether two stored claims are close enough to corroborate
# each other -- so two perfectly correct extractions that word the same fact
# differently get different keys. Against a generative task, exact-match claim
# F1 is therefore structurally near zero whatever the model does, and a metric
# that cannot move is not a metric.
#
# The distinction that makes this change legitimate rather than convenient: it
# was replaced because it is INCAPABLE OF MEASURING, not because it returned an
# unflattering number. `claim_exact_f1` is still computed and reported -- it is
# a meaningful floor, since a model that does match reference wording exactly is
# genuinely doing well -- it is simply no longer the thing adoption hinges on.
#
# `entity_f1` is the replacement because entity identity IS canonical here:
# `name_key()` folds aliases, acronyms and jurisdictions, and is the same
# function the database uses to decide that two spellings are one organisation.
# It measures whether the model found the right actors, deterministically.
PRIMARY_METRIC = "entity_f1"

# How much better the candidate must be to justify adoption. A fine-tuned model
# is a maintenance burden -- another artefact to version, serve and re-train --
# so a marginal gain is genuinely not worth it.
ADOPT_MARGIN = 0.05

# Schema validity is a hard gate, not a tradeable metric. A model that emits
# invalid JSON breaks the pipeline downstream regardless of how well it scores
# on the claims it did manage to emit.
SCHEMA_REGRESSION_TOLERANCE = 0.02

VERDICTS = ("adopt", "reject", "not_worth_it", "inconclusive")


def compare(baseline: dict, candidate: dict, *,
            primary: str = PRIMARY_METRIC,
            margin: float = ADOPT_MARGIN) -> dict:
    """Compare two metric reports and return a verdict with its reasoning."""
    n = min(baseline.get("examples", 0), candidate.get("examples", 0))

    deltas = {}
    for key in ("schema_validity_rate", "entity_precision", "entity_recall",
                "entity_f1", "type_accuracy", "claim_exact_precision",
                "claim_exact_recall", "claim_exact_f1", "claim_count_ratio"):
        b, c = baseline.get(key), candidate.get(key)
        if b is None or c is None:
            continue
        deltas[key] = round(c - b, 4)

    primary_delta = deltas.get(primary)
    schema_delta = deltas.get("schema_validity_rate", 0.0)
    reasons: list[str] = []

    if n < MIN_HELDOUT_EXAMPLES:
        verdict = "inconclusive"
        reasons.append(
            f"only {n} held-out examples (floor {MIN_HELDOUT_EXAMPLES}); a "
            "difference this few examples apart cannot be told from noise")
    elif primary_delta is None:
        verdict = "inconclusive"
        reasons.append(f"the primary metric '{primary}' is missing from one side")
    elif schema_delta < -SCHEMA_REGRESSION_TOLERANCE:
        verdict = "reject"
        reasons.append(
            f"schema validity regressed by {abs(schema_delta):.3f} — a model "
            "that emits invalid JSON breaks the pipeline whatever else it does, "
            "so this is a gate rather than a trade-off")
    elif primary_delta < 0:
        verdict = "reject"
        reasons.append(f"{primary} is worse by {abs(primary_delta):.3f}")
    elif primary_delta < margin:
        verdict = "not_worth_it"
        reasons.append(
            f"{primary} improved by only {primary_delta:.3f}, under the "
            f"{margin} margin — a fine-tuned model is another artefact to "
            "version, serve and re-train, and a marginal gain does not pay for "
            "that")
    else:
        verdict = "adopt"
        reasons.append(f"{primary} improved by {primary_delta:.3f}, clearing "
                       f"the {margin} margin")
        regressions = [k for k, v in deltas.items()
                       if v < -0.02 and k != primary]
        if regressions:
            reasons.append(
                f"note: {', '.join(regressions)} regressed — adopt only if "
                f"those matter less than {primary} for the intended use")

    return {
        "verdict": verdict,
        "primary_metric": primary,
        "primary_delta": primary_delta,
        "margin": margin,
        "held_out_examples": n,
        "deltas": deltas,
        "baseline": baseline,
        "candidate": candidate,
        "reasons": reasons,
        "adopt": verdict == "adopt",
        "note": ("'not_worth_it' is a legitimate outcome and has precedent here: "
                 "the 8B extractor was measured against the 3B over three "
                 "trials, came out slower AND worse, and was rejected on that "
                 "evidence rather than on preference."),
    }


def render(result: dict) -> str:
    """The comparison as readable Markdown."""
    v = result["verdict"]
    headline = {
        "adopt": "ADOPT the fine-tuned model",
        "reject": "REJECT the fine-tuned model",
        "not_worth_it": "NOT WORTH IT — keep the prompt-only model",
        "inconclusive": "INCONCLUSIVE — the experiment cannot settle this",
    }[v]

    lines = [
        "# Fine-tuning experiment — result",
        "",
        f"## Verdict: {headline}",
        "",
    ]
    for r in result["reasons"]:
        lines.append(f"- {r}")
    lines += [
        "",
        f"Primary metric: `{result['primary_metric']}` · "
        f"adoption margin {result['margin']} · "
        f"{result['held_out_examples']} held-out examples",
        "",
        "## Measured",
        "",
        "| Metric | Baseline (prompt only) | Candidate (fine-tuned) | Delta |",
        "|---|---|---|---|",
    ]
    for key, delta in result["deltas"].items():
        b = result["baseline"].get(key)
        c = result["candidate"].get(key)
        arrow = "+" if delta > 0 else ""
        lines.append(f"| `{key}` | {b} | {c} | {arrow}{delta} |")
    lines += [
        "",
        "## How to read this",
        "",
        "The baseline is the current prompt-only 3B on the same held-out",
        "examples, scored by the same metric. Both sides are measured; neither",
        "is assumed.",
        "",
        "Schema validity is a gate, not a trade-off: a model that emits invalid",
        "JSON breaks everything downstream regardless of its other scores.",
        "",
        result["note"],
        "",
    ]
    return "\n".join(lines) + "\n"
