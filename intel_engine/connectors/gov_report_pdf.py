"""Government reports published as PDFs.

PDFs are where the real numbers live in this domain — allocations, enrolment
tables, committee findings — and they are exactly what a text-only news pipeline
throws away.

This connector does not crawl for PDFs. It takes URLs discovered elsewhere (a
government feed linking to a report, or an operator-supplied list) and extracts
their text. Discovery and extraction are separate concerns; conflating them is
how scrapers end up walking entire domains.
"""

from __future__ import annotations

import io
import os
import re
from datetime import date
from typing import Iterable

import domain
from . import base

# A PDF is ingested only if it is plausibly a report rather than a scanned poster
# or a form. Cheap guards, all deterministic.
MIN_CHARS = int(os.getenv("PDF_MIN_CHARS", "600"))
MAX_BYTES = int(os.getenv("PDF_MAX_BYTES", str(40 * 1024 * 1024)))
MAX_PAGES = int(os.getenv("PDF_MAX_PAGES", "60"))

_PDF_URL_RE = re.compile(r"\.pdf($|[?#])", re.I)


def looks_like_pdf_url(url: str) -> bool:
    return bool(_PDF_URL_RE.search(url or ""))


def extract_pdf_text(data: bytes, *, max_pages: int = MAX_PAGES) -> tuple[str, int]:
    """Extract text from PDF bytes. Returns (text, pages_read).

    Page-capped: a 400-page appendix would otherwise dominate a sweep's runtime
    for material no one asked for. Returns "" on an encrypted or image-only PDF
    rather than guessing — a scanned document needs OCR, which is out of scope
    for this sprint and would be a model call, not deterministic extraction.
    """
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")        # some are encrypted with an empty password
            except Exception:
                return "", 0
        pages = reader.pages[:max_pages]
        pages_read = 0
        parts = []
        for page in pages:
            try:
                parts.append(page.extract_text() or "")
                pages_read += 1
            except Exception:
                continue                   # one bad page must not lose the report
        text = "\n".join(parts)
    except Exception:
        return "", 0

    # Collapse the ragged whitespace PDF extraction produces.
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, pages_read


def fetch_pdf_document(url: str, *, source_name: str, doc_type: str,
                       licence: str | None = None,
                       publisher: str = "Government of India"
                       ) -> base.RawDocument | None:
    """Download one PDF and turn it into a document, or return None.

    The shared entry point: `gov_portal` calls this for every URL it discovers,
    and the operator-seeded connector below calls it too.

    Returning None rather than a partial document IS the quality gate. An
    image-only scan extracts zero characters, and storing that as evidence is
    worse than not having it. Measured on three real UGC circulars: two
    extracted cleanly (6,214 and 2,331 characters, one of them mixed
    Hindi/English), the third was a scan and was correctly rejected.
    """
    if not looks_like_pdf_url(url):
        return None
    resp = base.get(url, timeout=45)
    if resp is None:
        return None
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "pdf" not in ctype and not looks_like_pdf_url(url):
        return None
    if len(resp.content) > MAX_BYTES:
        return None

    text, pages = extract_pdf_text(resp.content)
    if len(text) < MIN_CHARS or not base.looks_like_prose(text):
        return None

    title = _pdf_title(resp.content) or _title_from_url(url)
    return base.RawDocument(
        url=url, title=title, content=text,
        source_name=source_name, doc_type=doc_type,
        publisher=publisher, licence=licence,
        extra={"bytes": len(resp.content), "pages": pages, "format": "pdf"},
    )


def _title_from_url(url: str) -> str:
    """Readable title from a filename, for PDFs carrying no /Title metadata."""
    name = url.rsplit("/", 1)[-1].split("?")[0]
    name = re.sub(r"\.pdf$", "", name, flags=re.I)
    name = re.sub(r"^\d+_", "", name)          # UGC prefixes a numeric id
    return re.sub(r"[-_]+", " ", name).strip() or url


class GovReportPdfConnector:
    """Operator-seeded PDFs, for documents no listing page links to.

    Contributes nothing unless GOV_REPORT_PDF_URLS is set, and ships NO built-in
    seed URLs. The first version of this sprint hardcoded five plausible
    National Education Policy paths and every one returned 404. Discovery now
    lives in `gov_portal`, driven by listing pages the institution maintains.
    """

    name = "Government reports (PDF)"
    doc_type = "gov_report"
    authority_tier = 2

    def __init__(self, urls: Iterable[str] | None = None):
        env = os.getenv("GOV_REPORT_PDF_URLS", "")
        if urls is not None:
            self.urls = list(urls)
        else:
            self.urls = [u.strip() for u in re.split(r"[\n,]", env) if u.strip()]
        spec = domain.source_by_name("UGC")
        self.licence = spec.licence if spec else None

    def fetch(self, since: date | None = None,
              limit: int = 20) -> Iterable[base.RawDocument]:
        for url in self.urls[:limit]:
            doc = self.fetch_one(url)
            if doc is not None:
                yield doc

    def fetch_one(self, url: str) -> base.RawDocument | None:
        return fetch_pdf_document(
            url, source_name=self.name, doc_type=self.doc_type,
            licence=self.licence)


def _pdf_title(data: bytes) -> str | None:
    try:
        from pypdf import PdfReader
        meta = PdfReader(io.BytesIO(data)).metadata
        title = (meta or {}).get("/Title")
        title = str(title).strip() if title else ""
        return title or None
    except Exception:
        return None


def connectors() -> list[GovReportPdfConnector]:
    conn = GovReportPdfConnector()
    # Contributes nothing without a seed list; returning it anyway would log a
    # source that ingests zero documents every sweep.
    return [conn] if conn.urls else []
