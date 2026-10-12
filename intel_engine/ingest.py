"""Ingestion orchestrator — the deterministic half of the platform.

    connectors → normalise → validate → dedupe → persist

Runs on a schedule, calls no language model, and is the only writer of the
document corpus. Keeping it model-free is what lets it run continuously without
cost, and means a bad model day cannot corrupt the knowledge base.

Every stage rejects rather than repairs. A document that fails validation is
counted and dropped, never patched into looking acceptable — v1's hardest-won
lesson was that silently accepting bad input produces confident nonsense
downstream.

CLI:
    python -m ingest --dry-run        # fetch and report, write nothing
    python -m ingest                  # fetch and persist
    python -m ingest --days 30 --limit 10
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta

import domain
import storage
from connectors import active_connectors, all_connector_specs
from connectors.base import RawDocument, looks_like_prose

# Minimum body length worth storing. Below this a "document" is a headline, and
# storing it as evidence is how a model ends up analysing a title.
MIN_CONTENT_CHARS = 200


@dataclass
class SweepReport:
    """What one ingestion sweep did. Every number is a real count."""
    fetched: int = 0
    stored_new: int = 0
    stored_updated: int = 0
    rejected_short: int = 0
    rejected_not_prose: int = 0
    rejected_excluded: int = 0
    rejected_off_domain: int = 0
    rejected_duplicate_content: int = 0
    rejected_no_url: int = 0
    per_connector: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)

    def as_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items()}
        d["rejected_total"] = (self.rejected_short + self.rejected_not_prose
                               + self.rejected_excluded
                               + self.rejected_off_domain
                               + self.rejected_duplicate_content
                               + self.rejected_no_url)
        return d


def register_sources() -> dict[str, int]:
    """Make the declared source registry real. Idempotent."""
    ids: dict[str, int] = {}
    for spec in domain.ALL_SOURCES:
        ids[spec.name] = storage.upsert_source(
            name=spec.name, doc_type=spec.doc_type,
            authority_tier=spec.authority_tier, base_url=spec.base_url,
            licence=spec.licence, crawl_policy=spec.crawl_policy,
        )
    return ids


# Whether to require a positive topical match. On by default: a corpus diluted
# 26% with off-domain material degrades retrieval, produces off-domain claims
# and poisons the training export. Set INGEST_REQUIRE_ON_TOPIC=0 to collect
# broadly and filter later.
REQUIRE_ON_TOPIC = os.getenv("INGEST_REQUIRE_ON_TOPIC", "1") != "0"


def _validate(raw: RawDocument, report: SweepReport) -> bool:
    """Deterministic admission control. Returns False to drop the document."""
    if not raw.url or not raw.title:
        report.rejected_no_url += 1
        return False
    if domain.is_excluded(f"{raw.title} {raw.content[:400]}"):
        report.rejected_excluded += 1
        return False
    if len(raw.content or "") < MIN_CONTENT_CHARS:
        report.rejected_short += 1
        return False
    # Dataset catalogue entries and paper abstracts are composed, labelled text
    # rather than article prose, so the prose test does not apply to them.
    if raw.doc_type not in ("dataset", "paper") and not looks_like_prose(raw.content):
        report.rejected_not_prose += 1
        return False
    # POSITIVE topical check. `is_excluded` above is a junk filter; this is the
    # actual "is it about the domain?" test, and ingestion had none — so a
    # cryo-EM paper, a mangrove ecology study and a Scottish drugs report were
    # all stored in an education-policy corpus. `/api/run` has a relevance gate;
    # this path stored whatever the connectors returned.
    #
    # Measured before enabling: of 66 usable documents already stored, this
    # would have rejected 17 (26%), every one of them genuinely off-domain, with
    # no legitimate document among them.
    #
    # Checks the title plus the opening of the body, not the whole text, so a
    # single passing mention deep in an unrelated paper does not admit it.
    # LAST deliberately: the checks above are cheaper and more specific, and a
    # short junk document should be counted as short, not as off-domain.
    if REQUIRE_ON_TOPIC and not domain.is_on_topic(
            f"{raw.title} {(raw.content or '')[:600]}"):
        report.rejected_off_domain += 1
        return False
    return True


def sweep(*, since: date | None = None, limit_per_connector: int = 20,
          dry_run: bool = False) -> SweepReport:
    """Run every available connector once and persist what survives validation."""
    report = SweepReport()
    source_id_map = {} if dry_run else register_sources()

    for connector in active_connectors():
        name = getattr(connector, "name", type(connector).__name__)
        counts = {"fetched": 0, "new": 0, "updated": 0, "rejected": 0}
        try:
            for raw in connector.fetch(since=since, limit=limit_per_connector):
                report.fetched += 1
                counts["fetched"] += 1

                if not _validate(raw, report):
                    counts["rejected"] += 1
                    continue

                if dry_run:
                    continue

                # Cross-source duplicate: same body, different URL. Recorded as a
                # rejection so the sweep report shows syndication honestly.
                uid = storage.doc_id_for(raw.url, raw.title)
                if storage.content_hash_exists(
                        _hash(raw.content), exclude_uid=uid):
                    report.rejected_duplicate_content += 1
                    counts["rejected"] += 1
                    continue

                _uid, was_new = storage.ingest_document(
                    raw, source_id=source_id_map.get(raw.source_name))
                if was_new:
                    report.stored_new += 1
                    counts["new"] += 1
                else:
                    report.stored_updated += 1
                    counts["updated"] += 1
        except Exception as exc:
            report.errors.append(f"{name}: {type(exc).__name__}: {exc}"[:200])
        report.per_connector[name] = counts

    return report


def _hash(content: str) -> str:
    import hashlib
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="Run one domain ingestion sweep")
    ap.add_argument("--days", type=int, default=None,
                    help="only documents published within the last N days")
    ap.add_argument("--limit", type=int, default=20,
                    help="max documents per connector")
    ap.add_argument("--dry-run", action="store_true",
                    help="fetch and report without writing")
    args = ap.parse_args()

    since = date.today() - timedelta(days=args.days) if args.days else None

    print(f"  domain     : {domain.DOMAIN_NAME}")
    print(f"  since      : {since or 'no date filter'}")
    print(f"  connectors : ", end="")
    conns = active_connectors()
    print(", ".join(getattr(c, "name", "?") for c in conns) or "NONE AVAILABLE")
    if not conns:
        print("\n  No connector is configured. Declared capability:")
        for spec in all_connector_specs():
            print(f"    {spec['name']:<26} tier {spec['authority_tier']} "
                  f"feeds={spec['feeds']}")
        return 1

    if not args.dry_run:
        health = storage.healthcheck()
        if not health.get("connected"):
            print(f"\n  {health.get('error')}")
            return 1

    print()
    report = sweep(since=since, limit_per_connector=args.limit,
                   dry_run=args.dry_run)

    d = report.as_dict()
    print(f"  fetched                    : {d['fetched']}")
    print(f"  stored (new)               : {d['stored_new']}")
    print(f"  stored (refreshed)         : {d['stored_updated']}")
    print(f"  rejected (total)           : {d['rejected_total']}")
    for key, label in (("rejected_no_url", "missing url/title"),
                       ("rejected_excluded", "excluded term"),
                       ("rejected_short", "too short"),
                       ("rejected_not_prose", "not prose"),
                       ("rejected_duplicate_content", "duplicate body"),
                       # Counted into rejected_total from the start but not
                       # printed, so nine off-domain rejections on the first
                       # gated sweep were invisible — the breakdown did not add
                       # up to the total and there was nothing to explain the
                       # gap. Same defect as metrics that are computed and not
                       # stored: produced is not the same as surfaced.
                       ("rejected_off_domain", "off domain")):
        if d[key]:
            print(f"      {label:<23}: {d[key]}")
    shown = sum(d[k] for k in (
        "rejected_no_url", "rejected_excluded", "rejected_short",
        "rejected_not_prose", "rejected_duplicate_content",
        "rejected_off_domain"))
    if shown != d["rejected_total"]:
        # A breakdown that does not reconcile means a rejection path has no
        # label, and the reader cannot tell which. Say so rather than printing
        # numbers that silently disagree.
        print(f"      {'UNACCOUNTED':<23}: {d['rejected_total'] - shown}"
              "  <- a rejection path is missing a label")
    print("\n  per connector:")
    for name, counts in report.per_connector.items():
        print(f"    {name:<26} fetched {counts['fetched']:>3}  "
              f"new {counts['new']:>3}  refreshed {counts['updated']:>3}  "
              f"rejected {counts['rejected']:>3}")
    for err in report.errors:
        print(f"  ERROR {err}")
    if args.dry_run:
        print("\n  DRY RUN — nothing written.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
