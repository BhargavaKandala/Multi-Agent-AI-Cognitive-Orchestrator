"""Local embeddings via Ollama.

No new Python dependency: this speaks the HTTP endpoint the project already
uses for every other model, over the standard library.

THE MODEL MUST BE CPU-PINNED. Stock `nomic-embed-text` crashes the runner on
this machine — `llama-server process has terminated: exit status 0xc0000409`
(stack-based buffer overrun) on both /api/embeddings and /api/embed. That is the
same failure class as the broken GPU runner: the CUDA kernel image is invalid
for this card, so any model attempting to offload dies. `nomic-embed-cpu`
(num_gpu 0) returns 768-dimensional vectors in ~2s. See
`models/nomic-embed-cpu.Modelfile`.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-cpu")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
TIMEOUT_S = int(os.getenv("EMBEDDING_TIMEOUT_S", "180"))


class EmbeddingUnavailable(RuntimeError):
    """Raised with an actionable message rather than a stack trace.

    Embedding failure must be loud. A silently skipped chunk is invisible: the
    document simply never appears in semantic results, with nothing to indicate
    why.
    """


@dataclass(frozen=True)
class Embedding:
    vector: list[float]
    model: str

    @property
    def dim(self) -> int:
        return len(self.vector)


def _post(path: str, payload: dict) -> dict:
    req = urllib.request.Request(
        OLLAMA_HOST + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return json.loads(r.read())


def embed_one(text: str, *, model: str | None = None) -> Embedding:
    """Embed a single string. Raises EmbeddingUnavailable with a usable message."""
    name = model or EMBEDDING_MODEL
    if not text or not text.strip():
        raise EmbeddingUnavailable("Refusing to embed empty text.")
    try:
        # /api/embed is the current endpoint; /api/embeddings is the older one.
        # Both work on this Ollama build, so prefer the current and fall back
        # rather than pinning to whichever happens to be installed.
        try:
            data = _post("/api/embed", {"model": name, "input": text})
            vec = (data.get("embeddings") or [None])[0]
        except urllib.error.HTTPError:
            data = _post("/api/embeddings", {"model": name, "prompt": text})
            vec = data.get("embedding")
    except urllib.error.URLError as exc:
        raise EmbeddingUnavailable(
            f"Local model server is not reachable at {OLLAMA_HOST}. "
            "Start Ollama and wait ~10s."
        ) from exc
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")[:200]
        if "0xc0000409" in body or "terminated" in body:
            raise EmbeddingUnavailable(
                f"The embedding model '{name}' crashed the Ollama runner. On this "
                "machine that means it tried to use the GPU: use the CPU-pinned "
                "variant (`ollama create nomic-embed-cpu -f "
                "models/nomic-embed-cpu.Modelfile`)."
            ) from exc
        raise EmbeddingUnavailable(f"Embedding failed ({exc.code}): {body}") from exc

    if not vec:
        raise EmbeddingUnavailable(
            f"The embedding model '{name}' returned no vector. Check `ollama list`."
        )
    return Embedding(vector=[float(x) for x in vec], model=name)


def embed_many(texts: list[str], *, model: str | None = None,
               on_progress=None) -> list[Embedding]:
    """Embed a list, one call each.

    Deliberately serial. This machine is CPU-pinned and one Ollama daemon serves
    every role; issuing concurrent embedding requests contends for the same
    cores and makes the whole batch slower, exactly as concurrent runs do.
    """
    out: list[Embedding] = []
    for i, t in enumerate(texts, 1):
        out.append(embed_one(t, model=model))
        if on_progress:
            on_progress(i, len(texts))
    return out


def available() -> dict:
    """Is embedding usable right now? Answers without raising, for /api/health."""
    try:
        e = embed_one("probe")
        return {"available": True, "model": e.model, "dim": e.dim}
    except EmbeddingUnavailable as exc:
        return {"available": False, "model": EMBEDDING_MODEL, "error": str(exc)}
