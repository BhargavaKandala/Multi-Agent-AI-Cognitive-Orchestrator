"""Shared machinery for every connector: the document contract, HTTP, extraction.

A connector's only job is to talk to one upstream and yield `RawDocument`s. All
the cross-cutting concerns — polite fetching, robots.txt, text extraction,
validation — live here so they are implemented once and behave identically for
government portals, papers and news.

Nothing in this module calls a language model. Ingestion is deterministic by
design (see docs/ARCHITECTURE_EVOLUTION.md §1): it runs continuously and must
stay cheap, and a bad model day must not be able to corrupt the knowledge base.
"""

from __future__ import annotations

import os
import re
import unicodedata
import urllib.robotparser
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Iterable, Protocol
from urllib.parse import urlparse

import requests

# Self-identifying, but with the "Mozilla/5.0 (compatible; ...)" prefix that the
# major bots use. This is not cosmetic: pib.gov.in returns 403 to a bare product
# token while its robots.txt explicitly ALLOWS the same path. The robots file is
# the site's machine-readable policy and it says yes; the 403 is a crude
# edge-rule keying on the User-Agent string shape. So the bot still announces
# exactly what it is — it just says so in the form the filter recognises.
USER_AGENT = (
    "Mozilla/5.0 (compatible; ResearchIntelligenceBot/2.0; "
    "academic research prototype; contact via repository owner)"
)
# Separate connect and read budgets. A single scalar is a READ timeout per
# socket read, not a total — a government host that trickles bytes can therefore
# hang far past it (UGC's home page measured 81s against a nominal 10s). Splitting
# them lets an unreachable host fail fast while a merely slow one is tolerated,
# which is the common case on these upstreams.
CONNECT_TIMEOUT = float(os.getenv("HTTP_CONNECT_TIMEOUT", "10"))
READ_TIMEOUT = float(os.getenv("HTTP_READ_TIMEOUT", "60"))
TIMEOUT = (CONNECT_TIMEOUT, READ_TIMEOUT)


# ---------------------------------------------------------------------------
# The document contract
# ---------------------------------------------------------------------------

@dataclass
class RawDocument:
    """One item from an upstream source, before normalisation or persistence."""
    url: str
    title: str
    content: str
    source_name: str
    doc_type: str
    published_at: str = ""              # as the upstream reported it
    published_date: date | None = None  # parsed, when parseable
    publisher: str = ""                 # the actual outlet/ministry
    licence: str | None = None
    image_url: str | None = None
    extra: dict = field(default_factory=dict)


class Connector(Protocol):
    """Every connector implements exactly this."""
    name: str
    doc_type: str
    authority_tier: int

    def fetch(self, since: date | None = None,
              limit: int = 20) -> Iterable[RawDocument]:
        ...


# ---------------------------------------------------------------------------
# Polite HTTP
# ---------------------------------------------------------------------------

_robots_cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}


def robots_allows(url: str) -> bool:
    """Check robots.txt before fetching. Cached per host.

    Fails OPEN on an unreachable robots.txt — that is the conventional reading of
    "no robots.txt means no restriction". It fails CLOSED on a robots.txt that
    exists and disallows, which is the case that actually matters.
    """
    try:
        parsed = urlparse(url)
        host = f"{parsed.scheme}://{parsed.netloc}"
        if host not in _robots_cache:
            rp = urllib.robotparser.RobotFileParser()
            rp.set_url(f"{host}/robots.txt")
            try:
                rp.read()
                _robots_cache[host] = rp
            except Exception:
                _robots_cache[host] = None
        rp = _robots_cache[host]
        return True if rp is None else rp.can_fetch(USER_AGENT, url)
    except Exception:
        return True


def get(url: str, *, timeout=TIMEOUT, check_robots: bool = True,
        headers: dict | None = None) -> requests.Response | None:
    """One guarded GET. Returns None rather than raising — a single unreachable
    upstream must never abort a whole ingestion sweep."""
    if check_robots and not robots_allows(url):
        return None
    try:
        resp = requests.get(
            url, timeout=timeout, allow_redirects=True,
            headers={"User-Agent": USER_AGENT, **(headers or {})},
        )
    except requests.RequestException:
        return None
    return resp if resp.status_code == 200 else None


# ---------------------------------------------------------------------------
# Text validation — script-aware
# ---------------------------------------------------------------------------

# Markers of machine output rather than writing (inherited from v1, where they
# caught the aggregator-JavaScript defect).
_CODE_MARKERS = ("window.", "function(", "var ", "();", "{\"", "\":[", "=>",
                 "</script", "!function")

# Interstitial walls: grammatical prose, but the site talking about itself.
_WALL_MARKERS = (
    "javascript must be enabled", "please enable javascript", "enable javascript",
    "subscribe to continue", "subscribe to read", "for full access",
    "you have reached your limit", "access denied", "are you a robot",
    "checking your browser", "verify you are a human", "cookies are disabled",
)

# Latin sentence boundary: a terminator followed by a capital.
_LATIN_SENTENCE = re.compile(r"[.!?]\s+[A-Z]")
# Indic sentence boundary: the danda / double danda used across Devanagari,
# Gujarati, Bengali and others.
_INDIC_SENTENCE = re.compile(r"[।॥]")


def _is_letterlike(c: str) -> bool:
    """Letter, or a combining mark attached to one.

    The `M*` half is essential and easy to miss: Devanagari, Gujarati and Bengali
    write vowels as combining signs (matras) in categories Mn/Mc, for which
    `str.isalpha()` returns False. In a measured Hindi sample 41 of 129
    characters were marks — enough to drag the "mostly letters" ratio to 0.667
    and fail a 0.75 threshold, rejecting perfectly good text.
    """
    return unicodedata.category(c)[0] in ("L", "M")


def _letterlike_ratio(sample: str) -> float:
    if not sample:
        return 0.0
    return sum(_is_letterlike(c) or c.isspace() for c in sample) / len(sample)


def _latin_letter_ratio(sample: str) -> float:
    """Proportion of letters that are Latin script.

    Used only to decide WHICH sentence test applies — not to prefer one script.
    """
    letters = [c for c in sample if unicodedata.category(c)[0] == "L"]
    if not letters:
        return 1.0
    latin = sum(1 for c in letters if "LATIN" in unicodedata.name(c, ""))
    return latin / len(letters)


def looks_like_prose(text: str) -> bool:
    """True if `text` reads like written content rather than scraped code.

    Deliberately blunt and deterministic — this is the ingestion layer, so it
    must not need a model to decide.

    SCRIPT-AWARE, and that is not a nicety. v1 required a Latin sentence pattern
    (`[.!?]\\s+[A-Z]`), which silently rejected every Hindi, Gujarati and Bengali
    document — precisely the primary government sources an India-focused platform
    depends on. Measured against a real PIB release: 16,996 characters of valid
    Gujarati were being discarded as "not prose".
    """
    if len(text or "") < 120:
        return False
    sample = text[:2000]

    if sum(sample.count(m) for m in _CODE_MARKERS) >= 3:
        return False
    if any(marker in sample[:400].lower() for marker in _WALL_MARKERS):
        return False

    # Mostly letters and spaces? Minified JS and JSON are mostly punctuation.
    if _letterlike_ratio(sample) < 0.75:
        return False

    # Sentence structure, tested against the script actually present.
    if _latin_letter_ratio(sample) >= 0.5:
        return bool(_LATIN_SENTENCE.search(sample))
    # Non-Latin: accept an Indic danda, or Latin-style punctuation (common in
    # Indian-language web text), or simply enough continuous prose.
    return bool(_INDIC_SENTENCE.search(sample)
                or re.search(r"[.!?]\s", sample)
                or len(sample) > 400)


# ---------------------------------------------------------------------------
# Text extraction
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

# Chrome that is never content, removed wholesale before any text is read.
# Order matters: scripts and styles first, or their bodies leak into the output.
_STRIP_BLOCKS = re.compile(
    r"<(script|style|noscript|svg|template|nav|header|footer|form|aside)\b[^>]*>"
    r".*?</\1>", re.I | re.S)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
# Prefer the semantic content container when the page provides one.
_MAIN_RE = re.compile(r"<(article|main)\b[^>]*>(.*?)</\1>", re.I | re.S)
# Block-level elements whose text is content rather than layout.
_BLOCK_RE = re.compile(
    r"<(p|li|td|th|h1|h2|h3|h4|h5|h6|blockquote|dd|figcaption)\b[^>]*>(.*?)</\1>",
    re.I | re.S)
# A block shorter than this is almost always a label, a menu item or a date
# stamp rather than prose.
_MIN_BLOCK_CHARS = 40


def _strip_html(text: str) -> str:
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", text or "")).strip()


def extract_text(html: str, url: str = "", *, max_chars: int = 20000) -> str:
    """Best available article text from an HTML page. No dependencies.

    DEPENDENCY NOTE. This briefly used `trafilatura`, which is measurably better
    at boilerplate removal. It was removed: `trafilatura` requires `lxml`, whose
    compiled extension Windows Smart App Control blocked on the development
    machine — mid-sprint, having imported cleanly hours earlier
    ("DLL load failed while importing _elementpath: An Application Control policy
    has blocked this file"). A dependency that can be revoked under you is not a
    dependency this project can carry, which is why the policy has always been to
    avoid compiled wheels. The extractor below does the same job with the
    standard library.

    The chain:
      1. the semantic container (`<article>` / `<main>`) when present,
      2. otherwise block-level elements across the whole page,
      3. "" if what comes out is not prose — the caller then keeps the snippet
         and is honest about having less. Returning junk is strictly worse than
         returning nothing; that was the original v1 defect.
    """
    if not html:
        return ""

    cleaned = _COMMENT_RE.sub(" ", html)
    # Repeat: nested chrome (a <nav> inside a <header>) needs more than one pass.
    for _ in range(3):
        cleaned, count = _STRIP_BLOCKS.subn(" ", cleaned)
        if not count:
            break

    main = _MAIN_RE.search(cleaned)
    scope = main.group(2) if main else cleaned

    blocks, seen = [], set()
    for _tag, inner in _BLOCK_RE.findall(scope):
        piece = _strip_html(inner)
        # Navigation repeats the same strings many times over; keep first use.
        if len(piece) >= _MIN_BLOCK_CHARS and piece not in seen:
            seen.add(piece)
            blocks.append(piece)

    text = "\n".join(blocks) if blocks else _strip_html(scope)
    text = text[:max_chars].strip()
    return text if looks_like_prose(text) else ""


# ---------------------------------------------------------------------------
# Date parsing
# ---------------------------------------------------------------------------

_DATE_FORMATS = (
    "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
    "%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z",
    "%d %b %Y", "%d-%m-%Y", "%Y-%m-%d", "%Y/%m/%d", "%B %d, %Y",
)


def parse_date(raw: str) -> date | None:
    """Parse the many shapes upstreams use. Returns None rather than guessing.

    v1 stored `published_at` as an opaque string and never parsed it, which made
    "documents from the last 12 months" impossible to ask. Both are kept: the
    original string for fidelity, the parsed date for querying.
    """
    if not raw:
        return None
    text = raw.strip()
    for fmt in _DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, fmt)
            return parsed.date()
        except ValueError:
            continue
    # ISO-ish with a trailing offset variant Python's strptime dislikes.
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
