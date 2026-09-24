"""Confidence-gated routing — what the pipeline does with a decision.

THE RULE THAT SHAPES THIS FILE: never silently discard information. A document
the classifier is unsure about must not be thrown away on the strength of that
uncertainty. Low confidence routes to MORE scrutiny, not less.

Four routes:

  DEEP      run the expensive reasoning model. The decision was confident and
            the document is worth it.
  VALIDATE  confident enough to keep, not confident enough to spend minutes on.
            Stored as evidence, analysed only if capacity allows.
  REVIEW    the classifier was unsure. Kept, flagged, and surfaced for a human
            or a later pass — never dropped because the machine hesitated.
  SKIP      confidently judged not worth analysis. Still STORED as evidence
            with its decision attached; "skip" means "do not spend reasoning on
            this", it never means "forget this existed".

Every route is recorded with the decision that produced it, so a run can always
answer "why was this source not analysed?".
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from .base import Decision

load_dotenv()

# Thresholds, all configurable. Defaults are deliberately cautious: it costs a
# few minutes of CPU to over-analyse a document, and it costs the credibility of
# the whole system to drop a relevant one.
HIGH_CONFIDENCE = float(os.getenv("DECISION_HIGH_CONFIDENCE", "0.75"))
LOW_CONFIDENCE = float(os.getenv("DECISION_LOW_CONFIDENCE", "0.45"))
# A top label can clear HIGH_CONFIDENCE while barely leading the runner-up.
# Requiring a margin stops a 0.76/0.24 and a 0.76/0.02 being treated alike.
MIN_MARGIN = float(os.getenv("DECISION_MIN_MARGIN", "0.15"))

DEEP, VALIDATE, REVIEW, SKIP = "deep", "validate", "review", "skip"


@dataclass
class Routing:
    """The routing outcome for one document, with its reasoning attached."""
    route: str
    reason: str
    confidence: float
    decisions: dict[str, Decision]

    @property
    def analyse(self) -> bool:
        """Should the expensive reasoning model run on this document?"""
        return self.route == DEEP

    def as_dict(self) -> dict:
        return {
            "route": self.route,
            "reason": self.reason,
            "confidence": round(self.confidence, 4),
            "thresholds": {"high": HIGH_CONFIDENCE, "low": LOW_CONFIDENCE,
                           "min_margin": MIN_MARGIN},
            "decisions": {k: d.as_dict() for k, d in self.decisions.items()},
        }


def _confident(d: Decision | None) -> bool:
    return bool(d and not d.degraded
                and d.confidence >= HIGH_CONFIDENCE and d.margin >= MIN_MARGIN)


def _unsure(d: Decision | None) -> bool:
    return bool(d is None or d.degraded or d.confidence < LOW_CONFIDENCE
                or d.margin < MIN_MARGIN)


def route(decisions: dict[str, Decision]) -> Routing:
    """Decide what to do with a document from its decision set.

    Read in order of what would be most wasteful to get wrong.
    """
    relevance = decisions.get("relevance")
    deep = decisions.get("deep_analysis_required")
    importance = decisions.get("importance")
    injection = decisions.get("prompt_injection_risk")

    # 1. Confidently off-topic. The single biggest saving available, and the
    #    only case where skipping analysis is clearly correct.
    if _confident(relevance) and relevance.label == "OFFTOPIC":
        return Routing(SKIP, "confidently off-topic", relevance.confidence, decisions)

    # 2. Text that appears to address an AI system. Not discarded — flagged, and
    #    kept out of the reasoning model until someone has looked at it.
    if injection and not injection.degraded and injection.label == "YES" \
            and injection.confidence >= HIGH_CONFIDENCE:
        return Routing(REVIEW, "possible prompt-injection content — held for review",
                       injection.confidence, decisions)

    # 3. The classifier hesitated on the question that matters most. Uncertainty
    #    earns scrutiny, so this goes to review rather than being resolved by
    #    guessing either way.
    if _unsure(relevance):
        note = relevance.note if (relevance and relevance.note) else "low confidence"
        return Routing(REVIEW, f"relevance uncertain ({note})",
                       relevance.confidence if relevance else 0.0, decisions)

    # 4. Confidently relevant and confidently carrying specific content.
    if _confident(deep) and deep.label == "YES":
        return Routing(DEEP, "relevant and carries specific analysable content",
                       deep.confidence, decisions)

    # 5. Confidently relevant but judged thin. High importance overrides: a
    #    significant document is worth analysing even if it looks light.
    if _confident(deep) and deep.label == "NO":
        if importance and not importance.degraded and importance.label == "HIGH":
            return Routing(DEEP, "thin on specifics but judged highly important",
                           importance.confidence, decisions)
        return Routing(VALIDATE, "relevant but thin on analysable specifics",
                       deep.confidence, decisions)

    # 6. Anything left is a borderline case on the deep-analysis question.
    return Routing(VALIDATE, "borderline — stored, analysis deferred",
                   deep.confidence if deep else 0.0, decisions)


def thresholds() -> dict:
    """Reported by the API so the routing policy is inspectable, not implicit."""
    return {"high_confidence": HIGH_CONFIDENCE,
            "low_confidence": LOW_CONFIDENCE,
            "min_margin": MIN_MARGIN,
            "routes": {
                DEEP: "run the expensive reasoning model",
                VALIDATE: "store as evidence; analyse only if capacity allows",
                REVIEW: "classifier unsure or content flagged — kept and surfaced",
                SKIP: "confidently not worth reasoning; still stored as evidence",
            }}
