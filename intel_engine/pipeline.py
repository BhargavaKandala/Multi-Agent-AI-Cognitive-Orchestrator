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

import os
import re
import urllib.parse
import xml.etree.ElementTree as ET

import requests
from dotenv import load_dotenv

from schema import ProcessedArticle

load_dotenv()

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
# Pulls the readable paragraphs out of a full HTML article page.
_P_RE = re.compile(r"<p[^>]*>(.*?)</p>", re.I | re.S)
# Full-text fetch can be turned off (FETCH_FULLTEXT=0) if a demo needs to be fast.
_FETCH_FULLTEXT = os.getenv("FETCH_FULLTEXT", "1") != "0"
_FULLTEXT_CHARS = int(os.getenv("FULLTEXT_CHARS", "2000"))
# Regional defaults for Google News. These tune *relevance ranking*, not the
# topic — the topic always comes from the query. Override via env if needed.
_GN_HL = os.getenv("GNEWS_HL", "en-IN")
_GN_GL = os.getenv("GNEWS_GL", "IN")
_GN_CEID = os.getenv("GNEWS_CEID", "IN:en")


def _strip_html(text: str) -> str:
    """Reduce an HTML snippet to clean text."""
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", text or "")).strip()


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
        for art in articles:
            body = self._fetch_fulltext(art.url)
            # Only upgrade if the body is genuinely richer than the snippet.
            if body and len(body) > len(art.content):
                art.content = body
        return articles

    def _fetch_fulltext(self, url: str) -> str:
        """Download one article page and reduce it to clean paragraph text."""
        if not url:
            return ""
        try:
            resp = requests.get(url, timeout=12, allow_redirects=True,
                                headers={"User-Agent": "Mozilla/5.0"})
        except requests.RequestException:
            return ""
        if resp.status_code != 200:
            return ""
        # Prefer real <p> paragraphs (drops nav/boilerplate); fall back to a
        # flat strip of the whole page if the site uses no <p> tags.
        paras = [_strip_html(p) for p in _P_RE.findall(resp.text)]
        paras = [p for p in paras if len(p) > 40]
        text = " ".join(paras) if paras else _strip_html(resp.text)
        return text[:_FULLTEXT_CHARS].strip()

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
            ))
            if len(out) >= limit:
                break
        return out
