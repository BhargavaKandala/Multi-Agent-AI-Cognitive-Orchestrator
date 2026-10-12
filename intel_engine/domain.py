"""The monitored domain — the single place the platform's subject is defined.

v1 answered arbitrary user queries. v2 continuously builds an intelligence
picture of ONE domain, so the domain stops being a runtime argument and becomes
configuration. Everything downstream (which feeds to poll, which search terms to
use, which papers to pull) derives from this module.

Changing the domain means editing this file and nothing else. That is the test of
whether the domain is really configuration rather than something hardcoded across
the ingestion layer.
"""

from dataclasses import dataclass, field

DOMAIN_NAME = "Educational Policy in India"
DOMAIN_SLUG = "education-policy-india"

# Terms used to query keyword-driven sources (news search, OpenAlex). Kept short
# and high-signal: the relevance gate already down-weights common words, and a
# long query list mostly buys duplicates.
SEARCH_TERMS = [
    "India education policy",
    "National Education Policy India",
    "Samagra Shiksha",
    "India higher education reform",
    "UGC India regulation",
    "India school education scheme",
]

# Terms that must NOT drag in unrelated material. Applied as a cheap negative
# filter during normalisation — far cheaper than discovering it at analysis time.
EXCLUDE_TERMS = [
    "horoscope", "cricket score", "box office", "recipe",
]

# POSITIVE topical vocabulary. `EXCLUDE_TERMS` is a junk filter; this is the
# actual "is this about the domain?" test, and ingestion had none at all.
#
# Measured consequence of having none: a cryo-EM structural biology paper, a
# mangrove ecology study and a Scottish drugs report were all sitting in an
# education-policy corpus, pulled in by the connectors and stored unexamined.
# `/api/run` has a relevance gate; `ingest.py` stored whatever came back.
#
# DELIBERATELY GENEROUS. Rejecting a real document loses evidence permanently,
# while admitting a stray one merely dilutes — so the list covers scheme names
# and institutions that never say the word "education": a PM POSHAN circular is
# a school-meals document, and "Samagra Shiksha" is the flagship school
# programme. A naive keyword test on "education" would throw both away, which
# is exactly the over-rejection this list is shaped to avoid.
DOMAIN_TERMS = [
    # the obvious
    "education", "educational", "school", "schooling", "university",
    "universities", "college", "student", "teacher", "teaching", "curriculum",
    "syllabus", "pedagogy", "literacy", "enrolment", "enrollment", "academic",
    "exam", "examination", "admission", "scholarship", "classroom",
    "learning outcome", "dropout", "institution",
    # policy and governance
    "nep", "national education policy", "right to education", "rte",
    "education ministry", "ministry of education", "higher education",
    "school education", "skill development", "vocational training",
    # Indian bodies and schemes that may never say "education"
    "ugc", "aicte", "ncert", "cbse", "ncte", "naac", "nirf", "aishe",
    "samagra shiksha", "shiksha", "poshan", "midday meal", "mid-day meal",
    "pm shri", "sarva shiksha", "navodaya", "kendriya vidyalaya", "vidyalaya",
    "iit", "iim", "nit", "cuet", "neet", "upsc",
    "anganwadi", "ecce", "early childhood",
]


def is_on_topic(text: str) -> bool:
    """Does this text mention the domain at all? Deterministic, no model.

    Returns True on an empty list, so emptying `DOMAIN_TERMS` disables the
    filter rather than silently rejecting the entire corpus — a filter that can
    reject everything when misconfigured is a dangerous default.
    """
    if not DOMAIN_TERMS:
        return True
    low = (text or "").lower()
    return any(term in low for term in DOMAIN_TERMS)


@dataclass(frozen=True)
class FeedSpec:
    """One RSS/Atom feed belonging to a source."""
    name: str
    url: str


@dataclass(frozen=True)
class SourceSpec:
    """Registry entry for one upstream source.

    `authority_tier` drives evidence weighting from Sprint 5 onwards:
      1 primary government / legal instrument (regulator circular, ministry order)
      2 government report, press release, official statistics
      3 peer-reviewed research
      4 established news organisation
      5 other web

    `listing_pages` are authoritative index pages whose PDF links are DISCOVERED
    and ingested. No document URL is ever hardcoded — a guessed URL is a guess,
    and five guessed National Education Policy URLs all returned 404.
    """
    name: str
    doc_type: str
    authority_tier: int
    base_url: str | None = None
    licence: str | None = None
    crawl_policy: str = "no robots.txt published; identify honestly, fetch sparingly"
    feeds: tuple[FeedSpec, ...] = field(default_factory=tuple)
    listing_pages: tuple[str, ...] = field(default_factory=tuple)


# --- Government -----------------------------------------------------------
#
# SUBSTITUTION, 16 Sep 2026: the Press Information Bureau (pib.gov.in) was the
# original government source and has been REMOVED. Measured evidence:
#
#   * pib.gov.in serves no robots.txt (the URL returns an HTML "page not
#     available"), so there is no stated crawl policy to rely on.
#   * Its edge appliance returns 403 Access Denied, site-wide, to any
#     User-Agent containing "bot", "crawler", "spider" or a "+http" contact URL,
#     while serving 200 to an absent UA, a browser UA, or "python-requests/2.32".
#
# The block therefore triggers on HONEST SELF-IDENTIFICATION specifically. The
# only route through is to conceal that the client is automated, which is
# circumvention rather than engineering, so PIB is treated as unreachable.
# The same edge rule blocks education.gov.in, dsel.education.gov.in,
# dohe-education.gov.in and india.gov.in.
#
# Replaced by two sources that serve our honest User-Agent and cover the same
# role — primary regulatory instruments, and official statistics.
GOV_SOURCES = (
    SourceSpec(
        name="UGC",
        doc_type="gov_notice",
        authority_tier=1,
        base_url="https://www.ugc.gov.in",
        licence="Government of India — public regulatory notice",
        listing_pages=(
            "https://www.ugc.gov.in/",
        ),
    ),
    SourceSpec(
        name="AISHE",
        doc_type="gov_statistics",
        authority_tier=2,
        base_url="https://aishe.gov.in",
        licence="Government of India — official statistics",
        listing_pages=(
            "https://aishe.gov.in/aishe/home",
        ),
    ),
)

# --- Research -------------------------------------------------------------
# OpenAlex is a free, open catalogue of scholarly works with a documented API and
# no key required (a contact email puts you in the polite pool).
RESEARCH_SOURCES = (
    SourceSpec(
        name="OpenAlex",
        doc_type="paper",
        authority_tier=3,
        base_url="https://api.openalex.org",
        licence="CC0 metadata",
        crawl_policy="public API; send a contact email in User-Agent",
    ),
)

# --- News -----------------------------------------------------------------
NEWS_SOURCES = (
    SourceSpec(
        name="News aggregate",
        doc_type="news",
        authority_tier=4,
        base_url=None,
        licence="varies by publisher — headline + link only where restricted",
    ),
)

# --- Open data ------------------------------------------------------------
DATASET_SOURCES = (
    SourceSpec(
        name="data.gov.in",
        doc_type="dataset",
        authority_tier=2,
        base_url="https://api.data.gov.in",
        licence="Government Open Data Licence — India",
        crawl_policy="public API; requires DATA_GOV_IN_API_KEY",
    ),
)

ALL_SOURCES: tuple[SourceSpec, ...] = (
    GOV_SOURCES + RESEARCH_SOURCES + NEWS_SOURCES + DATASET_SOURCES
)


def source_by_name(name: str) -> SourceSpec | None:
    return next((s for s in ALL_SOURCES if s.name == name), None)


def is_excluded(text: str) -> bool:
    """Cheap negative filter applied during normalisation."""
    low = (text or "").lower()
    return any(term in low for term in EXCLUDE_TERMS)
