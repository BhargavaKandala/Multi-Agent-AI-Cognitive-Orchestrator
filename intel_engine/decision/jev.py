"""JevProvider — an explicit, unimplemented placeholder.

READ THIS BEFORE WIRING ANYTHING UP.

The project brief asks for a "Jev / System One style" decision layer. Two things
must stay separate:

  1. The ARCHITECTURAL IDEA — a cheap, bounded classifier in front of expensive
     reasoning. That is implemented, in decision/local_logit.py, against a local
     model's token logprobs.

  2. The PRODUCT called Jev — a hosted API. This project does not integrate it.

This file exists so the provider seam is visibly provider-shaped rather than
built around one implementation, and so the absence is explicit in the code
rather than only in documentation.

It is NOT implemented, and deliberately so: I do not have verified knowledge of
the real Jev API — its endpoint, auth scheme, request shape or response
fields — and writing a plausible-looking client from guesswork would be worse
than writing none. It would look finished, fail on first contact, and take a
reader's trust in the rest of the layer with it. When the actual API contract is
to hand, `classify` is the only method that needs writing; nothing in the
research pipeline changes.

Nothing in this codebase should describe the local provider as Jev.
"""

from __future__ import annotations

import os
from typing import Sequence

from dotenv import load_dotenv

from .base import Decision, DecisionSpec, degraded_decision

load_dotenv()

JEV_API_KEY = os.getenv("JEV_API_KEY", "").strip()
JEV_BASE_URL = os.getenv("JEV_BASE_URL", "").strip()
JEV_MODEL = os.getenv("JEV_MODEL", "").strip()


class JevProvider:
    """Placeholder for a hosted Jev decision provider. Never available."""

    name = "jev"

    def __init__(self):
        self.model = JEV_MODEL or "unconfigured"

    def available(self) -> bool:
        # Always False. Credentials being present does not make an unwritten
        # client work, and returning True here would route live traffic into
        # NotImplementedError.
        return False

    def configured(self) -> bool:
        """Whether an operator has supplied credentials — reported by /api/health
        so 'configured but not implemented' is distinguishable from 'absent'."""
        return bool(JEV_API_KEY and JEV_BASE_URL)

    def classify(self, spec: DecisionSpec, text: str, *,
                 context: str = "") -> Decision:
        return degraded_decision(
            spec, provider=self.name, model=self.model,
            note=("JevProvider is not implemented. Jev is a hosted API and this "
                  "project has no verified client for it; the working provider "
                  "is local-logit."))

    def classify_many(self, specs: Sequence[DecisionSpec], text: str, *,
                      context: str = "") -> dict[str, Decision]:
        return {s.name: self.classify(s, text, context=context) for s in specs}


def status() -> dict:
    """Honest reporting for /api/health."""
    provider = JevProvider()
    return {
        "provider": "jev",
        "implemented": False,
        "credentials_configured": provider.configured(),
        "note": ("Jev is a hosted API. This project implements the same "
                 "architectural pattern locally via token logprobs "
                 "(provider 'local-logit'); it does not call Jev and must not "
                 "be described as Jev."),
    }
