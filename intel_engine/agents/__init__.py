"""Sprint 6 — specialised multi-agent architecture.

Five roles, each in its own module with its own prompt and its own output
contract:

    planner       SLM      decompose the question           (3B: measured faster AND better)
    researcher    NO MODEL retrieve evidence from the corpus
    analyst       LLM      answer one sub-question
    verifier      NO MODEL count what is and is not sourced
    synthesiser   LLM      combine, with globally renumbered citations

`graph.py` assembles them. Two of the five call no model at all, which is the
design: retrieval and verification must give the same answer every time.

Bounded by construction — a directed acyclic graph with a capped fan-out, so it
cannot loop. Every agent call is wrapped so one failure degrades the run rather
than hanging it.
"""
from .base import AgentResult, Trace, invoke, text_of  # noqa: F401
from .scoring import (DEFECT_TYPES, WEIGHTS, Defect,  # noqa: F401
                      Evaluation, score)
from . import revision  # noqa: F401
from .graph import research  # noqa: F401

__all__ = ["research", "AgentResult", "Trace", "invoke", "text_of",
           "score", "Evaluation", "Defect", "DEFECT_TYPES", "WEIGHTS",
           "revision"]
