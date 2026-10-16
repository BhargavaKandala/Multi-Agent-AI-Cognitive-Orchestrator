"""The single gate every document must pass before it is stored.

WHY THIS MODULE EXISTS

Three separate defects this project shipped were all the same defect:

  1. `/api/run` had a relevance gate and `ingest.py` had none, so the
     collection path stored whatever the connectors returned — a cryo-EM
     paper, Jakarta housing policy, Scotland's drug deaths. 17 of 66 stored
     documents (26%) were off-domain.
  2. `ingest.py` then grew a full admission battery and `/api/run` still had
     none, so eleven documents of Google's minified JavaScript
     (`window.WIZ_global_data`) were stored as article text from
     `news.google.com/rss/articles/...` redirect URLs.
  3. `pipeline.py` carried its own copy of the prose predicate. The copies
     drifted: `connectors/base.py` was fixed to be script-aware after the
     original Latin-sentence test was found to silently reject every Hindi,
     Gujarati and Bengali document, and that fix never reached the copy. On
     the live research path, Indian-language government sources — the primary
     sources this project is built on — kept only their RSS snippet.

Each was patched where it was found. The pattern was never fixed: **there was
no one place a document had to pass through, so every new write path started
life with no guard and acquired them one incident at a time.**

So: one function, one set of reasons, called by every writer. A new path that
forgets to call it is a visible omission rather than a silent gap, and a rule
that changes here changes everywhere at once.

NO MODEL. Every check is deterministic, for the same reason the rest of the
judgement layer is: admission must not depend on what a model said today.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import domain
from connectors.base import looks_like_prose

# Below this a document carries too little to analyse or retrieve usefully.
MIN_CONTENT_CHARS = 200

# Whether to require a positive topical match. On by default: a corpus diluted
# with off-domain material degrades retrieval, produces off-domain claims and
# poisons the training export. Set INGEST_REQUIRE_ON_TOPIC=0 to collect broadly
# and filter later.
REQUIRE_ON_TOPIC = os.getenv("INGEST_REQUIRE_ON_TOPIC", "1") != "0"

# Doc types whose text is composed and labelled rather than article prose, so
# the prose test does not apply to them.
_NON_PROSE_TYPES = ("dataset", "paper")

# Every reason a document can be turned away. Declared so a caller can count
# them without inventing strings, and so a new reason cannot be added without
# appearing in whatever reports these.
REASONS = (
    "no_url",          # missing url or title — unciteable, so worthless
    "excluded",        # junk-term filter (sport scores, horoscopes)
    "short",           # below MIN_CONTENT_CHARS
    "not_prose",       # script payload, paywall wall, or markup
    "off_domain",      # substantial and readable, but not about the domain
)


@dataclass(frozen=True)
class Verdict:
    """Admitted, or not, and why. `reason` is None iff `admitted` is True."""
    admitted: bool
    reason: str | None = None

    def __bool__(self) -> bool:
        return self.admitted


def admit(*, url: str | None, title: str | None, content: str | None,
          doc_type: str = "article") -> Verdict:
    """May this document be stored? Returns a Verdict naming the reason if not.

    Takes primitive fields rather than a type, deliberately: the collection
    path has `RawDocument`, the research path has `ProcessedArticle`, and a
    gate that only accepts one of them is a gate one path cannot use — which
    is how this problem started.

    ORDER MATTERS, cheapest and most specific first, so a document is reported
    under the most informative reason. A short junk document should be counted
    as short, not as off-domain; the topical test runs last because it is the
    most expensive and the least specific.
    """
    if not url or not title:
        return Verdict(False, "no_url")

    body = content or ""

    if domain.is_excluded(f"{title} {body[:400]}"):
        return Verdict(False, "excluded")

    if len(body) < MIN_CONTENT_CHARS:
        return Verdict(False, "short")

    if doc_type not in _NON_PROSE_TYPES and not looks_like_prose(body):
        return Verdict(False, "not_prose")

    # The POSITIVE topical test. `is_excluded` above is a junk filter; this is
    # the actual "is it about the domain?" question, and for a long time no
    # path asked it. Reads the title plus the opening of the body, not the
    # whole text, so one passing mention deep in an unrelated paper does not
    # admit it.
    if REQUIRE_ON_TOPIC and not domain.is_on_topic(f"{title} {body[:600]}"):
        return Verdict(False, "off_domain")

    return Verdict(True)
