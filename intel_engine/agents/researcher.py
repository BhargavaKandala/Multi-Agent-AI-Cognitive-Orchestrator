"""Researcher — gather evidence for one sub-question from the stored corpus.

**Calls no reasoning model.** Retrieval is embedding plus arithmetic: embed the
sub-question, score every stored chunk, take the best. Keeping this agent
model-free matters for two reasons — it is the step that runs most often (once
per sub-question), and what counts as "relevant evidence" should not drift
between runs.

It reads only what the system has already stored. Nothing is fetched from the
network, which is exactly why several researchers can run at once without the
CPU contention that makes concurrent web runs useless on this machine.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import retrieval
import storage as store

TOP_K = int(os.getenv("AGENT_TOP_K", "5"))
ALPHA = float(os.getenv("AGENT_ALPHA", "0.7"))


@dataclass
class Evidence:
    """What was found for one sub-question."""
    question: str
    hits: list
    searched_chunks: int

    @property
    def found(self) -> bool:
        return bool(self.hits)

    def as_dict(self) -> dict:
        return {
            "question": self.question,
            "searched_chunks": self.searched_chunks,
            "hits": [h.as_dict() for h in self.hits],
        }


def gather(question: str, *, rows: list[dict] | None = None,
           top_k: int = TOP_K, alpha: float = ALPHA) -> Evidence:
    """Find the best stored passages for one sub-question.

    `rows` can be passed in so that a fan-out of researchers shares ONE read of
    the index rather than each hitting the database. That is a real saving when
    several run concurrently, and it also means every researcher in a run scores
    against exactly the same corpus snapshot — otherwise two sub-questions in
    the same run could be answered against different states of the world.
    """
    if rows is None:
        rows = store.embedded_chunks(embedding_model=retrieval.expected_model())
    if not rows:
        return Evidence(question=question, hits=[], searched_chunks=0)

    qvec = retrieval.embed_one(question).vector
    hits = retrieval.rank(question, rows, limit=top_k, alpha=alpha,
                          query_vector=qvec)
    return Evidence(question=question, hits=hits, searched_chunks=len(rows))
