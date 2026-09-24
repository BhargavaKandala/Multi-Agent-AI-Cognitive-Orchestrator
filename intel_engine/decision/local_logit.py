"""LocalLogitProvider — classification from token probabilities.

MEASURED BASIS. Ollama's OpenAI-compatible endpoint returns `logprobs` and
`top_logprobs`. Verified on this machine before the module was written:

    POST /v1/chat/completions  {logprobs: true, top_logprobs: 5, max_tokens: 2}
    → "YES"  logprob -0.0026   → P 0.9974
      "NO"   logprob -6.19     → P 0.0021

That is what makes this a real decision provider rather than a prose call
dressed up as one. The model emits ONE token; we read the distribution over
candidate label tokens and renormalise. No parsing of model prose, no asking a
model to state its own confidence — a number a model writes about itself is not
a measurement.

COST. One token of output per decision. On the 3B CPU model that is a fraction
of a second, against 60–130s for a full analysis. The whole purpose of the layer
is to spend the former to avoid the latter.
"""

from __future__ import annotations

import os
from typing import Sequence

import requests
from dotenv import load_dotenv

from .base import (Decision, DecisionSpec, Timer, decision_from_distribution,
                   degraded_decision, softmax_over)

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
# The decision model. Defaults to the small extractor: classification is the
# highest-frequency call in the system, and Sprint 2 measured the 3B as fully
# adequate for structured extraction while being 2.6x faster.
DECISION_MODEL = os.getenv("DECISION_MODEL", os.getenv("EXTRACTOR_MODEL",
                                                       "llama3.2-3b-cpu"))
DECISION_TIMEOUT = int(os.getenv("DECISION_TIMEOUT", "90"))
# How much of a document the classifier sees. Enough to judge, small enough to
# stay cheap: the decision is "is this worth reading properly", which the
# opening of a document answers almost as well as the whole of it.
DECISION_CHARS = int(os.getenv("DECISION_CHARS", "1200"))
TOP_LOGPROBS = int(os.getenv("DECISION_TOP_LOGPROBS", "20"))


class LocalLogitProvider:
    """Reads label probabilities out of a local model's token logprobs."""

    name = "local-logit"

    def __init__(self, model: str | None = None,
                 base_url: str | None = None):
        self.model = model or DECISION_MODEL
        self.base_url = (base_url or OLLAMA_BASE_URL).rstrip("/")
        self._available: bool | None = None

    # -- availability ------------------------------------------------------

    def available(self) -> bool:
        """Does the endpoint answer, AND does it actually return logprobs?

        Both halves matter. A server that responds but omits `top_logprobs`
        cannot support this provider, and finding that out at startup is much
        better than silently degrading every decision in a live run.
        """
        if self._available is not None:
            return self._available
        try:
            payload = self._request("Answer YES or NO. Is this a test? ", 5)
            top = self._top_logprobs(payload)
            self._available = bool(top)
        except Exception:
            self._available = False
        return self._available

    # -- the classification call ------------------------------------------

    def classify(self, spec: DecisionSpec, text: str, *,
                 context: str = "") -> Decision:
        prompt = self._build_prompt(spec, text, context)
        try:
            with Timer() as t:
                payload = self._request(prompt, TOP_LOGPROBS)
        except requests.RequestException as exc:
            return degraded_decision(spec, provider=self.name, model=self.model,
                                     note=f"transport: {type(exc).__name__}")

        top = self._top_logprobs(payload)
        if not top:
            return degraded_decision(
                spec, provider=self.name, model=self.model, latency_ms=t.ms,
                note="model returned no logprobs (endpoint lacks support?)")

        matched = self._match_labels(spec, top)
        if not matched:
            # The model's top-20 tokens contained none of the allowed labels.
            # Reporting that honestly is far better than picking the nearest
            # string and calling it a classification.
            got = ", ".join(list(top)[:5])
            return degraded_decision(
                spec, provider=self.name, model=self.model, latency_ms=t.ms,
                note=f"no label token in top-{TOP_LOGPROBS} (saw: {got})")

        dist = softmax_over(matched)
        # Labels the model never considered are genuinely zero-probability under
        # this observation; recording them keeps the distribution complete.
        for label in spec.labels:
            dist.setdefault(label, 0.0)
        return decision_from_distribution(spec, dist, provider=self.name,
                                          model=self.model, latency_ms=t.ms)

    def classify_many(self, specs: Sequence[DecisionSpec], text: str, *,
                      context: str = "") -> dict[str, Decision]:
        # One call per question on purpose. Asking several at once would require
        # the model to emit multiple tokens whose logprobs are conditioned on
        # each other, which destroys the per-question calibration that is the
        # entire value of this approach.
        return {s.name: self.classify(s, text, context=context) for s in specs}

    # -- internals ---------------------------------------------------------

    def _build_prompt(self, spec: DecisionSpec, text: str, context: str) -> str:
        body = (text or "").strip()[:DECISION_CHARS]
        # The label menu is restated immediately before the answer slot: it is
        # the last thing in the context and therefore the strongest constraint
        # on the first generated token.
        return (
            f"{spec.question}\n\n"
            + (f"Research topic: {context}\n\n" if context else "")
            + f"Document:\n\"\"\"\n{body}\n\"\"\"\n\n"
            f"Answer with exactly one word from: {', '.join(spec.labels)}.\n"
            f"Answer:"
        )

    def _request(self, prompt: str, top_logprobs: int) -> dict:
        resp = requests.post(
            f"{self.base_url}/chat/completions",
            json={
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                # One token is all we read. Asking for more would cost time and
                # add nothing: the decision is the first token.
                "max_tokens": 1,
                "temperature": 0,
                "logprobs": True,
                "top_logprobs": top_logprobs,
            },
            timeout=DECISION_TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _top_logprobs(payload: dict) -> dict[str, float]:
        """Extract {token: logprob} for the first generated position."""
        try:
            content = payload["choices"][0]["logprobs"]["content"]
            if not content:
                return {}
            return {entry["token"]: entry["logprob"]
                    for entry in content[0].get("top_logprobs", [])}
        except (KeyError, IndexError, TypeError):
            return {}

    @staticmethod
    def _match_labels(spec: DecisionSpec, top: dict[str, float]
                      ) -> dict[str, float]:
        """Map observed tokens onto the allowed labels.

        Tokenisers split words unpredictably: "STATISTICS" may arrive as "STAT",
        " STATISTICS" or "Statis". A label is credited when a stripped,
        case-folded token is a prefix of it (or it of the token), and each label
        keeps its single best-scoring token so one label cannot accumulate mass
        from several fragments of itself.
        """
        best: dict[str, float] = {}
        for token, logprob in top.items():
            probe = token.strip().upper()
            if not probe:
                continue
            for label in spec.labels:
                if label.startswith(probe) or probe.startswith(label):
                    if label not in best or logprob > best[label]:
                        best[label] = logprob
                    break
        return best
