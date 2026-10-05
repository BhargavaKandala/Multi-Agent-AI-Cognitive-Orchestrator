"""The agent contract: one role, one result, one trace entry.

Three properties this layer must guarantee, each of which was paid for earlier
in this project:

  1. **Failure isolation.** One agent failing must not hang or kill the run. An
     unguarded exception in a worker thread once left a run marked "running"
     forever with the console spinning and no error shown. Every agent call
     goes through `invoke`, which cannot raise.

  2. **No shared mutable state.** Agents receive their inputs and return new
     values. Nothing reaches into a common dict and mutates it, which is what
     makes running several of them concurrently safe rather than hopeful.

  3. **An inspectable trace.** Every agent records what it was asked, which
     model answered, how long it took, and whether it succeeded — including
     when it failed. A multi-agent system whose internal steps cannot be read
     back is harder to trust than a single call, not easier.
"""
from __future__ import annotations

import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class AgentResult:
    """What one agent did. Always produced, success or failure."""
    name: str
    role: str                       # planner | researcher | analyst | verifier | synthesiser
    ok: bool
    output: object = None
    error: str | None = None
    model: str | None = None
    elapsed_s: float = 0.0
    started_at: str = ""
    note: str | None = None         # human-readable, for the trace view

    def as_dict(self) -> dict:
        return {
            "name": self.name, "role": self.role, "ok": self.ok,
            "error": self.error, "model": self.model,
            "elapsed_s": round(self.elapsed_s, 2),
            "started_at": self.started_at, "note": self.note,
            # `output` is deliberately excluded: it can be a large object and
            # each caller decides what of it is worth publishing.
        }


@dataclass
class Trace:
    """The ordered record of a multi-agent run.

    Appends are guarded by the caller's own lock when concurrent — see
    `graph.py`. The list itself is never read while being written.
    """
    entries: list[AgentResult] = field(default_factory=list)

    def add(self, result: AgentResult) -> AgentResult:
        self.entries.append(result)
        return result

    @property
    def failed(self) -> list[AgentResult]:
        return [e for e in self.entries if not e.ok]

    @property
    def total_s(self) -> float:
        return round(sum(e.elapsed_s for e in self.entries), 2)

    def as_dict(self) -> dict:
        by_role: dict[str, float] = {}
        for e in self.entries:
            by_role[e.role] = round(by_role.get(e.role, 0.0) + e.elapsed_s, 2)
        return {
            "steps": [e.as_dict() for e in self.entries],
            "agents_run": len(self.entries),
            "agents_failed": len(self.failed),
            "seconds_by_role": by_role,
            # Wall clock is NOT the sum of agent times when agents run
            # concurrently. Reporting only the sum would silently overstate
            # how long the run actually took.
            "agent_seconds_total": self.total_s,
        }


def invoke(name: str, role: str, fn, *, model: str | None = None,
           note: str | None = None) -> AgentResult:
    """Run one agent. Never raises.

    `fn` takes no arguments — bind its inputs at the call site. That keeps the
    agent's dependencies explicit and stops this wrapper from needing to know
    anything about what it is wrapping.
    """
    started = datetime.now(timezone.utc).isoformat()
    t0 = time.perf_counter()
    try:
        out = fn()
        return AgentResult(name=name, role=role, ok=True, output=out,
                           model=model, elapsed_s=time.perf_counter() - t0,
                           started_at=started, note=note)
    except Exception as exc:                                   # noqa: BLE001
        # The message, not the traceback, reaches the caller; the traceback goes
        # to the log. A failing agent is data about the run, not a crash.
        detail = f"{type(exc).__name__}: {exc}"
        print(f"[agent:{name}] FAILED {detail}\n{traceback.format_exc()}")
        return AgentResult(name=name, role=role, ok=False, error=detail,
                           model=model, elapsed_s=time.perf_counter() - t0,
                           started_at=started, note=note)


def text_of(response) -> str:
    """Pull plain text out of a LangChain message or a bare string."""
    return (getattr(response, "content", None) or str(response or "")).strip()
