"""Semantic corroboration: embed claims, then find agreement across sources.

    venv\\Scripts\\python.exe -m corroborate_semantic --embed       # one-off, ~2s/claim
    venv\\Scripts\\python.exe -m corroborate_semantic               # report
    venv\\Scripts\\python.exe -m corroborate_semantic --sweep       # calibrate the floor

WHY --sweep EXISTS AND WHY IT MATTERS

The similarity floor is the single number that decides whether this feature
tells the truth. Too high and it reports nothing, which is merely the status
quo. Too low and it starts asserting that two sources confirm each other when
they are saying different things — and in a project whose whole claim is that
support is counted honestly, that is the worse failure by a wide margin.

The floor cannot be set from first principles. `--sweep` prints the pairs each
threshold would admit, so a human can read them and decide where agreement stops
being real. That reading has NOT been done yet, so until it is, treat every
match as a candidate for review rather than as established corroboration.

The deterministic `statement_key` path remains authoritative. This runs
alongside it, never replacing it.
"""
from __future__ import annotations

import argparse
import sys
import time

import intelligence
import retrieval
import storage as store


def embed_claims(limit: int = 500) -> dict:
    """Give every un-embedded claim a vector. Interruptible."""
    pending = store.findings_needing_embedding(limit=limit)
    if not pending:
        return {"embedded": 0, "note": "every claim already has a vector"}

    print(f"embedding {len(pending)} claim(s) at ~2s each "
          f"(~{len(pending) * 2 // 60} min)\n")
    done = failed = 0
    t0 = time.perf_counter()
    for i, row in enumerate(pending, 1):
        try:
            e = retrieval.embed_one(row["statement"])
            store.save_finding_embedding(row["finding_id"], e.vector, e.model)
            done += 1
        except retrieval.EmbeddingUnavailable as exc:
            # Stop rather than continue: if the embedder has died every
            # remaining claim would be skipped and the index left half-built
            # with nothing saying so.
            print(f"\nStopped at {i}: {exc}", file=sys.stderr)
            break
        except Exception as exc:                               # noqa: BLE001
            failed += 1
            print(f"  [{i}] failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        if i % 20 == 0:
            print(f"  {i}/{len(pending)} ...", flush=True)
    return {"embedded": done, "failed": failed,
            "elapsed_s": round(time.perf_counter() - t0, 1)}


def report(floor: float | None = None) -> dict:
    rows = store.findings_with_embeddings(
        embedding_model=retrieval.expected_model())
    rep = intelligence.semantic_compare(rows, floor=floor)
    return rep.as_dict()


def sweep(thresholds=(0.95, 0.92, 0.90, 0.88, 0.85, 0.80, 0.75)) -> None:
    """Show what each floor admits, so the floor can be chosen by reading."""
    rows = store.findings_with_embeddings(
        embedding_model=retrieval.expected_model())
    if not rows:
        print("No embedded claims. Run with --embed first.")
        return

    print(f"{len(rows)} embedded claims, comparing across DIFFERENT sources only\n")
    print(f"  {'floor':>6}  {'agree':>5}  {'conflict':>8}   what it admits")
    print(f"  {'-' * 6}  {'-' * 5}  {'-' * 8}   {'-' * 40}")
    previous = None
    for t in thresholds:
        rep = intelligence.semantic_compare(rows, floor=t)
        n_a, n_c = len(rep.agreements), len(rep.conflicts)
        print(f"  {t:>6.2f}  {n_a:>5}  {n_c:>8}", end="")
        if previous is not None and n_a > previous:
            print(f"   (+{n_a - previous} newly admitted)", end="")
        print()
        previous = n_a

    print()
    print("The pairs each floor admits, highest similarity first.")
    print("READ THESE. Where they stop being the same claim is where the floor")
    print("belongs — it cannot be decided from the numbers alone.\n")
    rep = intelligence.semantic_compare(rows, floor=min(thresholds))
    for m in (rep.agreements + rep.conflicts)[:14]:
        mark = "AGREE   " if m.relation == "agrees" else "CONFLICT"
        print(f"  {m.similarity:.3f} {mark} [{str(m.source_a)[:10]}] vs "
              f"[{str(m.source_b)[:10]}]")
        print(f"          A: {m.statement_a[:84]}")
        print(f"          B: {m.statement_b[:84]}")
        print()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--embed", action="store_true",
                    help="give un-embedded claims a vector (one-off)")
    ap.add_argument("--limit", type=int, default=500)
    ap.add_argument("--floor", type=float, default=None,
                    help="override the similarity floor for this report")
    ap.add_argument("--sweep", action="store_true",
                    help="show what each floor admits, to calibrate it")
    args = ap.parse_args(argv)

    stats = store.claim_embedding_stats()
    print(f"claims: {stats['claims']} total, {stats['embedded']} embedded")
    if stats["mixed_models"]:
        print(f"WARNING: mixed embedding models {stats['embedding_models']} — "
              f"vectors from different models are not comparable")
    print()

    if args.embed:
        r = embed_claims(limit=args.limit)
        print(f"\nembedded {r['embedded']}, failed {r.get('failed', 0)}, "
              f"in {r.get('elapsed_s', 0)}s")
        stats = store.claim_embedding_stats()
        print(f"claims embedded now: {stats['embedded']} of {stats['claims']}")
        return 0

    if args.sweep:
        sweep()
        return 0

    rep = report(floor=args.floor)
    print(f"floor                     : {rep['floor']}")
    print(f"claims embedded           : {rep['findings_embedded']} of "
          f"{rep['findings_total']}")
    print(f"cross-source pairs compared: {rep['pairs_compared']}")
    print(f"semantically corroborated : {rep['semantically_corroborated']}")
    print(f"semantic CONFLICTS        : {rep['semantic_conflicts']}")

    for m in rep["agreements"][:6]:
        print(f"\n  AGREE {m['similarity']} [{m['source_a']}] vs [{m['source_b']}]")
        print(f"    A: {m['statement_a'][:88]}")
        print(f"    B: {m['statement_b'][:88]}")
    for m in rep["conflicts"][:4]:
        print(f"\n  CONFLICT {m['similarity']} [{m['source_a']}] vs "
              f"[{m['source_b']}]  (similar claim, disagreeing figures)")
        print(f"    A: {m['statement_a'][:88]}")
        print(f"    B: {m['statement_b'][:88]}")

    if not rep["findings_embedded"]:
        print("\nNothing embedded yet. Run with --embed first.")
    elif not rep["semantically_corroborated"]:
        print(f"\nNo agreement found at {rep['floor']}. Either the corpus has no "
              f"overlapping\nclaims across sources, or the floor is too high — "
              f"`--sweep` distinguishes those.")
    else:
        print("\nTreat these as CANDIDATES. The floor has not been calibrated "
              "against\nhuman judgement yet, so the deterministic path remains "
              "authoritative.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
