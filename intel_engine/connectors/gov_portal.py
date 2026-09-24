"""Government sources — discovery-driven, not URL-guessing.

The flow is:

    authoritative listing page  →  discover linked documents  →  ingest each

Nothing here hardcodes a document URL. The first attempt at this sprint seeded
the National Education Policy PDF from five plausible-looking paths and all five
returned 404 — guessing a government URL is not engineering, it is hoping.
Listing pages, by contrast, are stable front doors that the institution itself
keeps current.

HTML pages and PDFs both arrive through here: a UGC circular is a PDF, an AISHE
overview is a page, and both are government evidence. The PDF machinery lives in
`gov_report_pdf` and is reused rather than duplicated.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Iterable
from urllib.parse import urljoin, urlparse

import domain
from . import base
from .gov_report_pdf import fetch_pdf_document, looks_like_pdf_url

# How many discovered documents one listing page may contribute per sweep. A
# government index can link hundreds of PDFs; a sweep should take a slice, not
# the archive.
MAX_PER_LISTING = 12

_HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.I)
# Index/navigation pages that are structure, not evidence. Ingesting these fills
# the corpus with site furniture.
_SKIP_PATTERNS = re.compile(
    r"(sitemap|privacy|disclaimer|copyright|accessibility|feedback|login|"
    r"screen-?reader|help|contact|terms)", re.I)


def discover_links(html: str, page_url: str, *, same_host_only: bool = True
                   ) -> list[str]:
    """Absolute, de-duplicated links from one listing page.

    `same_host_only` keeps discovery inside the institution that published the
    index. Without it, one stray link to an external site turns a targeted
    government connector into an open crawler.
    """
    host = urlparse(page_url).netloc.lower()
    out: list[str] = []
    for href in _HREF_RE.findall(html or ""):
        href = href.strip()
        if not href or href.startswith(("#", "mailto:", "javascript:", "tel:")):
            continue
        absolute = urljoin(page_url, href)
        if not absolute.startswith(("http://", "https://")):
            continue
        if same_host_only and urlparse(absolute).netloc.lower() != host:
            continue
        if _SKIP_PATTERNS.search(absolute):
            continue
        if absolute not in out:
            out.append(absolute)
    return out


def discover_pdf_urls(spec: domain.SourceSpec, *, limit: int = MAX_PER_LISTING
                      ) -> list[str]:
    """PDF document URLs linked from a source's listing pages."""
    found: list[str] = []
    for page_url in spec.listing_pages:
        resp = base.get(page_url)
        if resp is None:
            continue
        for link in discover_links(resp.text, page_url):
            if looks_like_pdf_url(link) and link not in found:
                found.append(link)
                if len(found) >= limit:
                    return found
    return found


class GovSourceConnector:
    """One government institution: its listing pages, and the documents they link."""

    def __init__(self, spec: domain.SourceSpec):
        self.spec = spec
        self.name = spec.name
        self.doc_type = spec.doc_type
        self.authority_tier = spec.authority_tier

    def fetch(self, since: date | None = None,
              limit: int = 20) -> Iterable[base.RawDocument]:
        produced = 0

        # 1. The listing pages themselves, when they carry real content rather
        #    than only navigation. AISHE's overview does; UGC's home page is a
        #    link farm and its extraction falls below the prose floor, so it is
        #    dropped here rather than stored as a document.
        for page_url in self.spec.listing_pages:
            if produced >= limit:
                return
            doc = self._page_document(page_url)
            if doc is not None:
                produced += 1
                yield doc

        # 2. The documents those pages link to.
        for pdf_url in discover_pdf_urls(self.spec, limit=limit):
            if produced >= limit:
                return
            doc = fetch_pdf_document(
                pdf_url, source_name=self.spec.name, doc_type=self.spec.doc_type,
                licence=self.spec.licence, publisher=self.spec.name,
            )
            if doc is None:
                continue          # unreadable scan or fetch failure — counted upstream
            if domain.is_excluded(doc.title):
                continue
            produced += 1
            yield doc

    def _page_document(self, page_url: str) -> base.RawDocument | None:
        resp = base.get(page_url)
        if resp is None:
            return None
        text = base.extract_text(resp.text, page_url)
        if not text:
            return None
        title = _html_title(resp.text) or page_url
        return base.RawDocument(
            url=page_url, title=title, content=text,
            source_name=self.spec.name, doc_type="gov_page",
            publisher=self.spec.name, licence=self.spec.licence,
        )


def _html_title(html: str) -> str | None:
    m = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.I | re.S)
    return base._strip_html(m.group(1)) if m else None


def connectors() -> list[GovSourceConnector]:
    return [GovSourceConnector(s) for s in domain.GOV_SOURCES if s.listing_pages]
