"""Decision layer — cheap bounded classification in front of expensive reasoning.

    from decision import screen_document, provider_status

The pipeline imports `screen_document` and nothing else. Which provider answers,
and how, is this package's business.
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

from .base import (DECISION_SPECS_DEFAULT, Decision, DecisionProvider,
                   DecisionSpec, SPECS)
from .routing import Routing, route, thresholds

load_dotenv()

DECISION_ENABLED = os.getenv("DECISION_ENABLED", "1") != "0"
DECISION_PROVIDER = os.getenv("DECISION_PROVIDER", "local-logit")

_provider: DecisionProvider | None = None


def get_provider() -> DecisionProvider:
    """The configured provider, constructed once."""
    global _provider
    if _provider is None:
        if DECISION_PROVIDER == "jev":
            from .jev import JevProvider
            _provider = JevProvider()
        else:
            from .local_logit import LocalLogitProvider
            _provider = LocalLogitProvider()
    return _provider


def reset_provider() -> None:
    """Drop the cached provider. Used by tests that swap implementations."""
    global _provider
    _provider = None


def screen_document(text: str, *, topic: str = "",
                    specs=None) -> Routing:
    """Classify one document and decide what the pipeline should do with it.

    The single entry point. When the layer is disabled or the provider is
    unavailable every document routes to DEEP — i.e. exactly the Sprint 2
    behaviour. Losing the classifier must degrade to "analyse everything", never
    to "analyse nothing".
    """
    from .base import degraded_decision

    chosen = list(specs or DECISION_SPECS_DEFAULT)

    if not DECISION_ENABLED:
        return Routing("deep", "decision layer disabled (DECISION_ENABLED=0)",
                       0.0, {})

    provider = get_provider()
    if not provider.available():
        degraded = {s.name: degraded_decision(
            s, provider=provider.name, model=provider.model,
            note="provider unavailable") for s in chosen}
        return Routing("deep", f"decision provider '{provider.name}' unavailable "
                               "— analysing everything, as before the layer existed",
                       0.0, degraded)

    # CASCADE. Relevance is asked first and alone. A confidently off-topic
    # document is rejected there and the remaining questions are never asked —
    # the decision layer applying its own principle to itself. Measured at ~2.8s
    # per question on the 3B, so short-circuiting saves ~8s on every document
    # that was never going to be analysed, which is the common case.
    from .base import RELEVANCE, degraded_decision

    decisions: dict[str, Decision] = {}
    if RELEVANCE in chosen:
        first = provider.classify(RELEVANCE, text, context=topic)
        decisions[RELEVANCE.name] = first
        if (not first.degraded and first.label == "OFFTOPIC"
                and first.confidence >= 0.9):
            return Routing("skip", "confidently off-topic (screened on relevance "
                                   "alone; remaining questions not asked)",
                           first.confidence, decisions)
        chosen = [s for s in chosen if s is not RELEVANCE]

    decisions.update(provider.classify_many(chosen, text, context=topic))
    return route(decisions)


def provider_status() -> dict:
    """What /api/health reports about the decision layer."""
    from . import jev

    provider = get_provider()
    return {
        "enabled": DECISION_ENABLED,
        "provider": provider.name,
        "model": provider.model,
        "available": provider.available() if DECISION_ENABLED else False,
        "decision_types": sorted(SPECS),
        "routing": thresholds(),
        "jev": jev.status(),
    }


__all__ = ["screen_document", "provider_status", "get_provider",
           "reset_provider", "route", "thresholds", "Routing", "Decision",
           "DecisionSpec", "DecisionProvider", "SPECS"]
