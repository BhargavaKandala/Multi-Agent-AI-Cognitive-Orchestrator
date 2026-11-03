"""Deterministic data layer — Steps 1 & 2 (retrieval + preprocessing).

This layer is intentionally dumb: it takes concrete search strings (produced by
the cognitive query planner) and fetches fresh news. It never reasons about the
user's prose — that job belongs to the cognitive layer. Keeping this boundary
strict is the project's core design thesis.

Two sources, merged and deduplicated:
  * Google News RSS  — free, no API key, near-real-time, matches any query.
    This is the primary source and the fix for "NewsAPI is too stale".
  * NewsAPI /everything — secondary; used only when NEWS_API_KEY is set.

RSS is parsed with the standard library (xml.etree), so no new dependency and
nothing new for Smart App Control to block.
"""

import html
import json
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET

import requests
from dotenv import load_dotenv

from connectors.base import looks_like_prose
from schema import ProcessedArticle

load_dotenv()

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
# Pulls the readable paragraphs out of a full HTML article page.
_P_RE = re.compile(r"<p[^>]*>(.*?)</p>", re.I | re.S)
# Lead image. Publishers advertise it as og:image (or twitter:image) for link
# previews, so it is the article's own choice of representative picture — exactly
# the frame the vision layer should read. Matched in both attribute orders.
_OG_IMG_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)(?::src)?["\'][^>]*'
    r'content=["\']([^"\']+)["\']'
    r'|<meta[^>]+content=["\']([^"\']+)["\'][^>]*'
    r'(?:property|name)=["\'](?:og:image|twitter:image)(?::src)?["\']',
    re.I,
)
# Full-text fetch can be turned off (FETCH_FULLTEXT=0) if a demo needs to be fast.
_FETCH_FULLTEXT = os.getenv("FETCH_FULLTEXT", "1") != "0"

# STORAGE ceiling, not a model ceiling. This was 2,000 characters, applied at
# fetch time — so 11 of 80 stored documents sit pinned at exactly 2000 and
# everything past that point is GONE. Not shortened for a prompt: absent from
# the database, unrecoverable without re-fetching a page that may have changed
# or disappeared.
#
# The cap existed because analysis is slow on a CPU-pinned model, which is a
# real constraint — but it is a constraint on what the MODEL reads, not on what
# the archive keeps. Storage is cheap; a lost source is not. So the archive now
# keeps the article and the truncation happens where the prompt is built
# (`engine.ANALYSIS_CHARS`), which is the only place it buys anything.
#
# This ceiling stays high rather than unlimited: a pathological page should not
# put a megabyte of navigation into the corpus. Override with FULLTEXT_CHARS.
_FULLTEXT_CHARS = int(os.getenv("FULLTEXT_CHARS", "200000"))
# Regional defaults for Google News. These tune *relevance ranking*, not the
# topic — the topic always comes from the query. Override via env if needed.
_GN_HL = os.getenv("GNEWS_HL", "en-IN")
_GN_GL = os.getenv("GNEWS_GL", "IN")
_GN_CEID = os.getenv("GNEWS_CEID", "IN:en")


def _strip_html(text: str) -> str:
    """Reduce an HTML snippet to clean text."""
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", text or "")).strip()


# --- Aggregator link resolution -------------------------------------------
# Google News RSS does NOT link to the publisher. Every <link> points at a
# news.google.com interstitial that resolves the real URL in JavaScript, so a
# plain HTTP fetch of that link lands on Google's own page — whose body is a
# ~580 KB blob of minified JS and whose og:image is the Google News logo.
#
# That mattered more than it looks: the full-text step happily took the JS blob
# as "the article", because it was longer than the RSS snippet. Sources arriving
# via Google News were being reasoned over with Google's JavaScript as evidence.
# Resolving the link fixes the body, the lead image, AND the "origin" link the
# console shows the reader.
_GNEWS_HOST = "news.google.com"
_SIG_RE = re.compile(r'data-n-a-sg="([^"]+)"')
_TS_RE = re.compile(r'data-n-a-ts="([^"]+)"')
# The reply is JSON-inside-JSON, so the URL arrives wrapped in *escaped* quotes
# (\"https://...\"). Match the URL itself and stop at the first quote, backslash
# or space rather than trying to match a closing quote that is escaped.
_RESOLVED_RE = re.compile(r'https?://(?!news\.google\.com)[^"\\\s]+')

# Markers of machine output rather than journalism. If the "article body" we
# extracted is full of these, it is a script or a JSON payload, not prose — and
# feeding it to the cognitive layer is strictly worse than keeping the headline.
# NOTE: there is no local prose check here any more.
#
# `_looks_like_prose` used to live in this file, duplicating
# `connectors.base.looks_like_prose`. The copies DRIFTED, and the stale one was
# the dangerous kind of stale: `connectors/base.py` had been fixed to be
# script-aware, because the original Latin-sentence test
# (`[.!?]\s+[A-Z]`) silently rejected every Hindi, Gujarati and Bengali
# document — exactly the primary government sources this project depends on,
# measured at 16,996 characters of valid Gujarati discarded from one PIB
# release. That fix never reached the copy here.
#
# So on this path a Devanagari article failed the check and the fuller fetched
# body was discarded, leaving only the short RSS snippet. Proven:
# connectors.base.looks_like_prose(hindi) is True, the old local copy returned
# False, and both agreed on English — which is why it went unnoticed.
#
# One predicate, imported. A second implementation of a rule is a second place
# for it to be wrong.


def _resolve_google_news(url: str, session: requests.Session) -> str:
    """Turn a news.google.com RSS link into the publisher's real article URL.

    Best-effort and self-contained: two requests against Google's own endpoint,
    using the handles Google's page hands out. On ANY failure it returns the
    original URL, and the caller carries on exactly as before — so a change on
    Google's side degrades this to the previous behaviour, never breaks a run.
    """
    if _GNEWS_HOST not in url:
        return url
    article_id = url.rstrip("/").split("/")[-1].split("?")[0]
    if not article_id:
        return url
    try:
        page = session.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        signature = _SIG_RE.search(page.text)
        timestamp = _TS_RE.search(page.text)
        if not (signature and timestamp):
            return url

        # The endpoint expects a nested-JSON RPC envelope. The inner constant
        # array is Google's request template; only the id/timestamp/signature vary.
        inner = json.dumps([
            "garturlreq",
            [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1,
              None, None, None, None, None, 0, 1],
             "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
            article_id, int(timestamp.group(1)), html.unescape(signature.group(1)),
        ])
        resp = session.post(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
            headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                     "User-Agent": "Mozilla/5.0"},
            data={"f.req": json.dumps([[["Fbv4je", inner, None, "generic"]]])},
            timeout=20,
        )
        if resp.status_code != 200:
            return url
        found = _RESOLVED_RE.search(resp.text)
        return found.group(0) if found else url
    except (requests.RequestException, ValueError, TypeError):
        return url


def _lead_image(html_text: str, page_url: str) -> str:
    """Extract the article's advertised lead image from its HTML <head>.

    Returns an absolute http(s) URL, or "" if the page advertises none. Purely
    deterministic — this stays on the Step-2 side of the pipeline boundary; the
    cognitive layer decides whether the picture is worth looking at.
    """
    match = _OG_IMG_RE.search(html_text or "")
    if not match:
        return ""
    raw = (match.group(1) or match.group(2) or "").strip()
    if not raw:
        return ""
    # Resolve protocol-relative and site-relative paths against the final URL.
    absolute = urllib.parse.urljoin(page_url, raw)
    return absolute if absolute.startswith(("http://", "https://")) else ""


def _normalize_title(title: str) -> str:
    """Loose key for cross-source deduplication."""
    return _WS_RE.sub(" ", (title or "").lower()).strip()


class DataPipeline:
    def __init__(self):
        self.api_key = os.getenv("NEWS_API_KEY")
        self.seen_urls: set[str] = set()
        self.seen_titles: set[str] = set()

    # -- Public entry point --------------------------------------------------

    def fetch_news(self, queries, page_size=5, enrich=True):
        """Fetch fresh, deduplicated articles for a list of concrete queries.

        Queries come from the cognitive planner. Google News is queried first
        (fresher), NewsAPI second. Collection stops at `page_size` unique items.

        `enrich` controls the (network-heavy) full-text step. It is left ON for
        callers that use the result directly, but the API turns it OFF so the
        relevance gate can screen on the cheap RSS snippet first — then only the
        on-topic survivors pay the full-text cost (see `enrich()` below).
        """
        if isinstance(queries, str):
            queries = [queries]

        collected: list[ProcessedArticle] = []
        # Try each search term in turn. For each, pull from Google News first
        # (fresher) then NewsAPI, and keep only articles we haven't seen yet.
        for query in queries:
            candidates = self._fetch_google_news(query, page_size)
            candidates += self._fetch_newsapi(query, page_size)
            for art in candidates:
                # Skip anything with no link or a link we've already taken.
                if not art.url or art.url in self.seen_urls:
                    continue
                # Skip near-duplicate headlines from a different source/URL.
                title_key = _normalize_title(art.title)
                if title_key in self.seen_titles:
                    continue
                self.seen_urls.add(art.url)
                self.seen_titles.add(title_key)
                collected.append(art)
                if len(collected) >= page_size:   # got enough — stop early
                    return self.enrich(collected) if enrich else collected
        return self.enrich(collected) if enrich else collected

    def enrich(self, articles: list[ProcessedArticle]) -> list[ProcessedArticle]:
        """Public full-text upgrade — call this on the articles you will keep.

        Split out of `fetch_news` so the API can gate on cheap snippets first and
        fetch full bodies only for the sources that survive the relevance gate.
        """
        return self._enrich(articles)

    # -- Full-text enrichment (Step 2, depth) --------------------------------

    def _enrich(self, articles: list[ProcessedArticle]) -> list[ProcessedArticle]:
        """Replace thin RSS snippets with the real article body where possible.

        Only the final selected articles are fetched (a handful), so this adds a
        few network calls, not hundreds. Best-effort: if a page can't be fetched
        or parsed, the original snippet is kept — retrieval never fails on this.
        """
        if not _FETCH_FULLTEXT:
            return articles
        session = requests.Session()
        for art in articles:
            # Follow the aggregator link to the publisher FIRST. Everything below
            # (body, lead image, and the "origin" link shown to the reader) is only
            # trustworthy once we are pointed at the real article.
            art.url = _resolve_google_news(art.url, session)
            body, image = self._fetch_fulltext(art.url)
            # Upgrade only if the body is genuinely richer than the snippet AND
            # actually reads like an article. Without the second test, a scraped
            # page of JavaScript wins on length alone and becomes the "evidence"
            # the whole cognitive layer then reasons over.
            if body and len(body) > len(art.content) and looks_like_prose(body):
                art.content = body
            # NewsAPI may already have given us an image; don't overwrite it.
            if image and not art.image_url:
                art.image_url = image
        return articles

    def _fetch_fulltext(self, url: str) -> tuple[str, str]:
        """Download one article page; return (clean paragraph text, lead image URL).

        Both come out of the SAME response, so reading the image costs no extra
        network round-trip — the page was already being fetched for its body.
        """
        if not url:
            return "", ""
        try:
            resp = requests.get(url, timeout=12, allow_redirects=True,
                                headers={"User-Agent": "Mozilla/5.0"})
        except requests.RequestException:
            return "", ""
        if resp.status_code != 200:
            return "", ""
        # Prefer real <p> paragraphs (drops nav/boilerplate); fall back to a
        # flat strip of the whole page if the site uses no <p> tags.
        paras = [_strip_html(p) for p in _P_RE.findall(resp.text)]
        paras = [p for p in paras if len(p) > 40]
        text = " ".join(paras) if paras else _strip_html(resp.text)
        # Kept whole, up to the sanity ceiling. Chunking splits long text
        # properly for retrieval, so a longer document makes the archive MORE
        # searchable rather than less — the previous cap was costing recall as
        # well as content.
        return text[:_FULLTEXT_CHARS].strip(), _lead_image(resp.text, resp.url)

    # -- Sources -------------------------------------------------------------

    def _fetch_google_news(self, query: str, limit: int) -> list[ProcessedArticle]:
        """Primary source: Google News RSS search. No API key, near-real-time."""
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
            {"q": query, "hl": _GN_HL, "gl": _GN_GL, "ceid": _GN_CEID}
        )
        try:
            resp = requests.get(
                url, timeout=15, headers={"User-Agent": "Mozilla/5.0"}
            )
        except requests.RequestException:
            return []
        if resp.status_code != 200:
            return []

        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError:
            return []

        out: list[ProcessedArticle] = []
        for item in root.iter("item"):
            title = (item.findtext("title") or "No Title").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            snippet = _strip_html(item.findtext("description"))
            source_el = item.find("source")
            source = (source_el.text if source_el is not None else "Google News") or "Google News"
            # RSS search snippets are thin; fall back to the headline so the
            # cognitive layer always has at least the topic to reason over.
            out.append(ProcessedArticle(
                title=title,
                source=source.strip(),
                url=link,
                published_at=pub,
                content=snippet or title,
            ))
            if len(out) >= limit:
                break
        return out

    def _fetch_newsapi(self, query: str, limit: int) -> list[ProcessedArticle]:
        """Secondary source: NewsAPI /everything. Skipped if no key is set."""
        if not self.api_key:
            return []
        try:
            resp = requests.get(
                "https://newsapi.org/v2/everything",
                params={
                    "q": query,
                    "pageSize": limit,
                    "sortBy": "publishedAt",   # freshest first
                    "language": "en",
                    "apiKey": self.api_key,
                },
                timeout=15,
            )
        except requests.RequestException:
            return []
        if resp.status_code != 200:
            return []

        out: list[ProcessedArticle] = []
        for art in resp.json().get("articles", []):
            # Do NOT drop items with null content — that silently killed
            # breaking-news results. Fall back to description, then title.
            raw = art.get("content") or art.get("description") or art.get("title") or ""
            content = raw.split("[+")[0].strip()  # strip trailing "[+123 chars]"
            out.append(ProcessedArticle(
                title=art.get("title") or "No Title",
                source=(art.get("source") or {}).get("name", "Unknown Source"),
                url=art.get("url") or "",
                published_at=art.get("publishedAt", ""),
                content=content,
                # NewsAPI hands us the lead image directly — no scrape needed.
                image_url=art.get("urlToImage") or None,
            ))
            if len(out) >= limit:
                break
        return out
