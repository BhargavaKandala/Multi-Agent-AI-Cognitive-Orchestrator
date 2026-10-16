"""Chunk and embed stored documents so they can be searched semantically.

Run it directly:

    venv\\Scripts\\python.exe -m index_corpus --dry-run      # chunk, embed nothing
    venv\\Scripts\\python.exe -m index_corpus --limit 10     # chunk + embed 10 docs

Separate from `ingest.py` on purpose. Ingestion is LLM-free and fetches from the
network; indexing calls a model per chunk and touches no network beyond the
local Ollama daemon. Mixing them would mean a fetch failure could not be retried
without paying for embeddings again, and vice versa.

Embedding is the slow part: roughly 1-2 seconds per chunk, CPU-pinned. A run is
interruptible — documents are committed one at a time, so stopping half way
leaves a smaller index, never a corrupt one.
"""
from __future__ import annotations

import argparse
import sys
import time

import retrieval
import storage as store


def index_document(doc: dict, *, embed: bool = True, model: str | None = None) -> dict:
    """Chunk one document and optionally embed its chunks. Returns a report."""
    text = doc.get("content") or ""
    chunks = retrieval.chunk_text(text)
    if not chunks:
        # CLEAR any chunks this document already had, rather than returning
        # early and leaving them. `save_chunks` is the only delete-then-insert
        # site, so skipping it means stale rows survive — and once the chunker
        # learned to reject page furniture, that is exactly what happened:
        # eleven documents of pure Google JavaScript yielded zero new chunks,
        # the write was skipped, and all eleven junk chunks stayed in the index
        # through a full --reindex. The filter looked like it had done nothing.
        #
        # A document that yields nothing worth retrieving must be ABSENT from
        # the index, not represented by whatever it used to contain.
        removed = store.clear_chunks(doc["document_id"])
        return {"document_id": doc["document_id"], "chunks": 0, "embedded": 0,
                "removed": removed,
                "skipped": "no chunkable text (all furniture or too short)"}

    rows, embedded = [], 0
    for c in chunks:
        row = {
            "chunk_uid": c.uid(doc["document_id"]),
            "ordinal": c.ordinal,
            "char_start": c.char_start,
            "char_end": c.char_end,
            "token_count": c.token_estimate,
            "text": c.text,
        }
        if embed:
            # Let EmbeddingUnavailable propagate. A silently unembedded chunk is
            # invisible: the document simply never appears in semantic results,
            # with nothing anywhere to say why.
            e = retrieval.embed_one(c.text, model=model)
            row["embedding"] = e.vector
            row["embedding_model"] = e.model
            row["embedding_dim"] = e.dim
            embedded += 1
        rows.append(row)

    written = store.save_chunks(doc["document_id"], rows)
    return {"document_id": doc["document_id"], "chunks": written,
            "embedded": embedded, "title": (doc.get("title") or "")[:60]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=10,
                    help="how many un-chunked documents to process")
    ap.add_argument("--dry-run", action="store_true",
                    help="chunk and report, embed nothing, write nothing")
    ap.add_argument("--model", default=None, help="override the embedding model")
    ap.add_argument("--reindex", action="store_true",
                    help="REBUILD chunks for documents already indexed, for "
                         "use after the chunker changes (the default only "
                         "touches un-chunked documents)")
    args = ap.parse_args(argv)

    before = store.chunk_stats()
    print(f"corpus: {before['documents_total']} documents, "
          f"{before['documents_chunked']} chunked, {before['embedded']} embedded chunks")

    if not args.dry_run:
        status = retrieval.available()
        if not status["available"]:
            print(f"\nEmbedding unavailable: {status['error']}", file=sys.stderr)
            return 2
        print(f"embedder: {status['model']} ({status['dim']}-dim)")

    if args.reindex:
        # Rebuilding discards existing chunks and their vectors. That is safe in
        # a way worth stating: `documents` is the source of truth and chunks are
        # derived, so anything deleted here regenerates from text that is still
        # stored. `save_chunks` is delete-then-insert inside one transaction per
        # document, so this cannot duplicate or half-write. The cost is
        # embedding time, not data.
        pending = store.documents_already_chunked(limit=args.limit)
        if not pending:
            print("\nNothing to rebuild — no document is chunked yet.")
            return 0
        print(f"\nREINDEX: rebuilding chunks for {len(pending)} document(s) "
              "already indexed.\n")
    else:
        pending = store.documents_needing_chunks(limit=args.limit)
        if not pending:
            print("\nNothing to do — every document with usable text is already "
                  "chunked. Use --reindex to rebuild after a chunker change.")
            return 0
    print(f"\n{len(pending)} document(s) to index\n")

    t0 = time.perf_counter()
    total_chunks = total_embedded = 0
    for i, doc in enumerate(pending, 1):
        title = (doc.get("title") or doc.get("url") or "untitled")[:58]
        print(f"  [{i}/{len(pending)}] {title}", flush=True)
        try:
            if args.dry_run:
                cs = retrieval.chunk_text(doc.get("content") or "")
                print(f"        would write {len(cs)} chunks "
                      f"({sum(len(c.text) for c in cs)} chars)")
                total_chunks += len(cs)
                continue
            rep = index_document(doc, embed=True, model=args.model)
            total_chunks += rep["chunks"]
            total_embedded += rep["embedded"]
            print(f"        {rep['chunks']} chunks, {rep['embedded']} embedded")
        except retrieval.EmbeddingUnavailable as exc:
            # Stop rather than continue: if the embedder has died, every
            # remaining document would be written unembedded and look indexed.
            print(f"\nStopped: {exc}", file=sys.stderr)
            return 2
        except Exception as exc:                      # noqa: BLE001
            print(f"        FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)

    elapsed = time.perf_counter() - t0
    after = store.chunk_stats()
    print(f"\n{'would write' if args.dry_run else 'wrote'} {total_chunks} chunks, "
          f"{total_embedded} embedded, in {elapsed:.1f}s")
    if not args.dry_run:
        print(f"index now: {after['embedded']} embedded chunks across "
              f"{after['documents_chunked']} documents")
        if after["mixed_models"]:
            print(f"WARNING: mixed embedding models {after['embedding_models']} — "
                  "vectors from different models are not comparable")
    return 0


if __name__ == "__main__":
    sys.exit(main())
