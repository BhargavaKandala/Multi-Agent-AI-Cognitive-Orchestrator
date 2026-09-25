"""Sprint 4 — semantic retrieval.

Three deliberately separate concerns:

  chunker.py   deterministic splitting          NO MODEL
  embed.py     local embeddings via Ollama      one model call per chunk
  search.py    ranking over stored vectors      NO MODEL, no numpy

The vector store is PostgreSQL. ChromaDB was measured to work under Smart App
Control and remains adoptable — `chunk_uid` is the shared key that makes it a
rebuildable index rather than a migration — but it would add 51 packages and
bump pydantic/uvicorn under a running service, which is not a trade worth making
for a corpus this size. See `migrations/versions/20260925_0005_chunk_embeddings.py`.
"""
from .chunker import (MIN_CHARS, OVERLAP_CHARS, TARGET_CHARS,  # noqa: F401
                      Chunk, chunk_text)
from .embed import (EMBEDDING_MODEL, Embedding,  # noqa: F401
                    EmbeddingUnavailable, available, embed_many, embed_one)
from .search import Hit, cosine, expected_model, keyword_score, rank  # noqa: F401
from .rag import (CONTEXT_BUDGET_CHARS, REFUSAL_MARKER, Answer,  # noqa: F401
                  Citation, Context, build_context, build_prompt,
                  cited_numbers, validate)

__all__ = [
    "Chunk", "chunk_text", "TARGET_CHARS", "OVERLAP_CHARS", "MIN_CHARS",
    "Embedding", "EmbeddingUnavailable", "embed_one", "embed_many",
    "available", "EMBEDDING_MODEL",
    "Hit", "cosine", "keyword_score", "rank", "expected_model",
    "build_context", "build_prompt", "validate", "cited_numbers",
    "Context", "Citation", "Answer", "CONTEXT_BUDGET_CHARS", "REFUSAL_MARKER",
]
