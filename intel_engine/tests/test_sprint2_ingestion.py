"""Sprint 2 verification — ingestion, validation, dedupe.

    venv\\Scripts\\python.exe -m tests.test_sprint2_ingestion

No live network: every connector is exercised against a RECORDED payload, which
is the sprint's stated testing requirement. A test that depends on a government
portal being up is not a test, it is a weather report.

Database sections need a live database and clean up after themselves.
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, select  # noqa: E402

import domain  # noqa: E402
import ingest  # noqa: E402
import storage  # noqa: E402
from connectors import base  # noqa: E402
from connectors.gov_report_pdf import looks_like_pdf_url  # noqa: E402
from connectors.research_papers import (  # noqa: E402
    OpenAlexConnector, _inverted_index_to_text,
)
from storage.db import engine  # noqa: E402
from storage.models import documents, sources  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []
TEST_URL_PREFIX = "http://sprint2-test/"


def check(label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((label, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if detail:
        print(f"        {detail}")


# --- recorded payloads ----------------------------------------------------

LISTING_FIXTURE = """<html><body>
<a href="/pdfnews/notice-one.pdf">Public Notice: revised schedule</a>
<a href="pdfnews/7026802_Equal-Opportunity-Cells.pdf">Equal Opportunity Cells</a>
<a href="/page/Genesis.aspx">About the Commission</a>
<a href="https://example.com/external/report.pdf">Off-host report</a>
<a href="/privacy-policy">Privacy Policy</a>
<a href="/sitemap.xml">Sitemap</a>
<a href="mailto:x@y.z">Email</a>
<a href="javascript:void(0)">Menu</a>
<a href="#top">Back to top</a>
</body></html>"""

ARTICLE_HTML = """<html><head>
<meta property="og:image" content="http://sprint2-test/lead.jpg"></head><body>
<nav>Home About Contact</nav>
<p>The Ministry of Education today released a detailed review of the Samagra
Shiksha scheme, covering enrolment and teacher training across states.</p>
<p>Officials said allocations for the next financial year would be announced in
December, and that district-level data would be published alongside.</p>
<script>window.analytics={};function t(){}</script></body></html>"""

JS_ONLY_HTML = """<html><body><script>
!function(a){var e="https://s.go-mpulse.net/boomerang/",t="addEventListener";
window.BOOMR={};function b(){}();var x=1;var y=2;</script></body></html>"""

OPENALEX_WORK = {
    "title": "Implementation of the National Education Policy in Indian states",
    "doi": "https://doi.org/10.1234/example",
    "publication_date": "2026-03-14",
    "cited_by_count": 7,
    "primary_location": {"source": {"display_name": "Journal of Education Policy"}},
    "authorships": [{"author": {"display_name": "A Researcher"}}],
    "abstract_inverted_index": {
        "This": [0], "paper": [1], "examines": [2], "the": [3],
        "implementation": [4], "of": [5], "NEP": [6], "2020": [7],
        "across": [8], "Indian": [9], "states.": [10],
    },
}


def make_raw(url, title, content, doc_type="news", **kw):
    return base.RawDocument(url=url, title=title, content=content,
                            source_name="News aggregate", doc_type=doc_type, **kw)


def cleanup():
    with engine().begin() as conn:
        conn.execute(delete(documents).where(
            documents.c.url.like(f"{TEST_URL_PREFIX}%")))


def main() -> int:
    print("=== 1. Script-aware prose validation ===")
    cases = [
        # All samples are kept above the 120-character floor that
        # looks_like_prose enforces — a genuine two-sentence news lede clears it
        # comfortably, and testing below it would only be testing the floor.
        ("English article", "The Ministry of Education released a detailed report "
         "today. It sets out state-level progress under the Samagra Shiksha "
         "scheme. Officials confirmed that further allocations would follow.", True),
        ("Hindi gov release", "शिक्षा मंत्रालय ने आज नई शिक्षा नीति के कार्यान्वयन पर एक "
         "विस्तृत रिपोर्ट जारी की। इस रिपोर्ट में सभी राज्यों की प्रगति का विवरण दिया गया है। "
         "सरकार ने समग्र शिक्षा योजना के तहत अतिरिक्त धनराशि आवंटित की है।", True),
        ("Gujarati gov release", "ભારત સરકારે નવી શિક્ષણ નીતિ લાગુ કરી છે અને તેનો "
         "અહેવાલ પ્રકાશિત કર્યો છે। આ નીતિમાં તમામ રાજ્યોની પ્રગતિનું વિગતવાર વર્ણન છે। "
         "સરકારે સમગ્ર શિક્ષા યોજના હેઠળ વધારાનું ભંડોળ ફાળવ્યું છે।", True),
        ("minified JS", '!function(a){var e="x";window.BOOMR={};function(){}();' * 4, False),
        ("JS wall", "JavaScript must be enabled in order for you to use the Site "
         "in standard view. However, it seems JavaScript is disabled.", False),
        ("too short", "Short.", False),
    ]
    for label, text, want in cases:
        check(f"{label} -> {want}", base.looks_like_prose(text) is want)

    print("\n=== 2. HTML extraction rejects junk, keeps prose ===")
    good = base.extract_text(ARTICLE_HTML, "http://sprint2-test/a")
    check("article body extracted", len(good) > 100, f"{len(good)} chars")
    check("navigation boilerplate dropped", "Home About Contact" not in good)
    check("inline script dropped", "window.analytics" not in good)
    junk = base.extract_text(JS_ONLY_HTML, "http://sprint2-test/js")
    check("JavaScript-only page yields NOTHING (the v1 defect)", junk == "",
          f"got {len(junk)} chars")

    print("\n=== 3. Date parsing ===")
    for raw, want in [("Mon, 15 Sep 2026 10:30:00 +0530", date(2026, 9, 15)),
                      ("2026-03-14", date(2026, 3, 14)),
                      ("14 Mar 2026", date(2026, 3, 14)),
                      ("", None), ("not a date", None)]:
        check(f"parse {raw!r:<34} -> {want}", base.parse_date(raw) == want)

    print("\n=== 4. Government link discovery (recorded listing page) ===")
    from connectors.gov_portal import discover_links
    links = discover_links(LISTING_FIXTURE, "https://www.ugc.gov.in/")
    check("relative links resolved to absolute",
          "https://www.ugc.gov.in/pdfnews/notice-one.pdf" in links, str(links[:3]))
    check("off-host link excluded (discovery stays inside the institution)",
          not any("example.com" in u for u in links),
          str([u for u in links if "example.com" in u]))
    check("navigation/boilerplate links skipped",
          not any("privacy" in u or "sitemap" in u for u in links))
    check("mailto/javascript/anchor ignored",
          not any(u.startswith(("mailto", "javascript", "#")) for u in links))

    pdfs = [u for u in links if looks_like_pdf_url(u)]
    check("PDF links identified among mixed links", len(pdfs) == 2, str(pdfs))
    check("HTML page links retained separately",
          any(u.endswith(".aspx") for u in links))

    # Exclusion still applies to discovered documents.
    check("domain exclusion filters an off-topic title",
          domain.is_excluded("Cricket score update") is True)

    print("\n=== 5. Discovery -> PDF ingestion path (stubbed transport) ===")
    from connectors import gov_report_pdf as grp

    class FakeResp:
        def __init__(self, content, ctype="application/pdf"):
            self.content = content
            self.headers = {"Content-Type": ctype}

    real_get, real_extract, real_title = grp.base.get, grp.extract_pdf_text, grp._pdf_title
    try:
        # A readable report: extraction returns prose.
        # Comfortably above MIN_CHARS (600) — the gate is tested separately below,
        # so this sample must not accidentally be testing the length floor.
        good_text = ("The Commission hereby notifies all universities of the revised "
                     "schedule. The circular sets out the compliance timeline for "
                     "every institution. Vice-Chancellors are requested to act.") * 6
        grp.base.get = lambda url, **kw: FakeResp(b"%PDF-1.4 fake")
        grp.extract_pdf_text = lambda data, **kw: (good_text, 3)
        grp._pdf_title = lambda data: None
        doc = grp.fetch_pdf_document(
            "https://www.ugc.gov.in/pdfnews/4656721_CUET_Public-Notice.pdf",
            source_name="UGC", doc_type="gov_notice", licence="GoI notice")
        check("readable PDF becomes a document", doc is not None)
        check("doc_type carried from the source", doc.doc_type == "gov_notice")
        check("source provenance preserved", doc.source_name == "UGC")
        check("licence preserved", doc.licence == "GoI notice")
        check("page count recorded", doc.extra.get("pages") == 3)
        check("title derived from filename when metadata is absent",
              doc.title == "CUET Public Notice", repr(doc.title))

        # A scanned report: extraction returns nothing. Must be rejected.
        grp.extract_pdf_text = lambda data, **kw: ("", 1)
        scanned = grp.fetch_pdf_document(
            "https://www.ugc.gov.in/pdfnews/scan.pdf",
            source_name="UGC", doc_type="gov_notice")
        check("image-only scan is REJECTED, not stored empty", scanned is None)

        # Extraction that yields ligature soup rather than prose.
        grp.extract_pdf_text = lambda data, **kw: ("{\"a\":[1,2]}" * 90, 2)
        junk = grp.fetch_pdf_document(
            "https://www.ugc.gov.in/pdfnews/junk.pdf",
            source_name="UGC", doc_type="gov_notice")
        check("non-prose extraction is REJECTED", junk is None)

        # A non-PDF url never reaches the network.
        calls = []
        grp.base.get = lambda url, **kw: (calls.append(url), FakeResp(b""))[1]
        grp.extract_pdf_text = lambda data, **kw: (good_text, 1)
        html = grp.fetch_pdf_document("https://www.ugc.gov.in/page.aspx",
                                      source_name="UGC", doc_type="gov_notice")
        check("non-PDF url rejected without fetching",
              html is None and calls == [], str(calls))
    finally:
        grp.base.get, grp.extract_pdf_text, grp._pdf_title = (
            real_get, real_extract, real_title)

    print("\n=== 6. OpenAlex abstract reconstruction ===")
    text = _inverted_index_to_text(OPENALEX_WORK["abstract_inverted_index"])
    check("inverted index rebuilt in order",
          text == "This paper examines the implementation of NEP 2020 across Indian states.",
          text)
    doc = OpenAlexConnector()._to_document(OPENALEX_WORK)
    check("paper document built", doc is not None)
    check("abstract labelled, not passed off as full text",
          doc.content.startswith("[Abstract]"))
    check("publication date parsed", doc.published_date == date(2026, 3, 14))
    check("DOI used as the stable url", doc.url.startswith("https://doi.org/"))
    check("authors captured for Sprint 3 entities",
          doc.extra["authors"] == ["A Researcher"])
    check("empty inverted index -> no document",
          OpenAlexConnector()._to_document({"title": "X"}) is None)

    print("\n=== 7. PDF url detection ===")
    for url, want in [("http://x/report.pdf", True),
                      ("http://x/report.PDF?y=1", True),
                      ("http://x/report.html", False),
                      ("http://x/pdfpage", False)]:
        check(f"{url:<28} -> {want}", looks_like_pdf_url(url) is want)

    print("\n=== 8. Admission control counts every rejection reason ===")
    report = ingest.SweepReport()
    checks = [
        (make_raw("", "T", "x" * 500), "rejected_no_url"),
        (make_raw(TEST_URL_PREFIX + "1", "Cricket score today", "x" * 500),
         "rejected_excluded"),
        (make_raw(TEST_URL_PREFIX + "2", "Fine", "short"), "rejected_short"),
        (make_raw(TEST_URL_PREFIX + "3", "Fine",
                  '!function(a){var e="x";window.BOOMR={};' * 20), "rejected_not_prose"),
    ]
    for raw, field in checks:
        before = getattr(report, field)
        accepted = ingest._validate(raw, report)
        check(f"{field:<26} increments and rejects",
              not accepted and getattr(report, field) == before + 1)

    ok_doc = make_raw(TEST_URL_PREFIX + "4", "Education review",
                      "The Ministry of Education released a review today covering "
                      "enrolment across every state. The document sets out "
                      "district-level figures. Officials confirmed that further "
                      "allocations would be announced before December.")
    check("valid document is admitted", ingest._validate(ok_doc, report) is True)

    # The topical gate. Ingestion had no positive relevance test at all, so a
    # quarter of the stored corpus was off-domain.
    off = make_raw(TEST_URL_PREFIX + "9",
                   "Cryo-EM reveals the quaternary architecture of a toxin",
                   "We report the structure of a bacterial toxin complex "
                   "resolved by single-particle cryo-electron microscopy. "
                   "Density maps were refined to 2.8 angstrom resolution and "
                   "the resulting model explains substrate binding.")
    before = report.rejected_off_domain
    check("off-domain document is rejected",
          not ingest._validate(off, report)
          and report.rejected_off_domain == before + 1)
    check("off-domain rejections reach the totals",
          report.as_dict()["rejected_total"] >= before + 1)

    # Scheme names that never say the word "education" are the hard case: these
    # are exactly the documents most worth keeping.
    for title in ("Samagra Shiksha allocation cleared for the next year",
                  "PM POSHAN coverage expands to more districts",
                  "Navodaya Vidyalaya results declared"):
        # Body deliberately never says "education": the title term is the only
        # thing that can admit these, which is the case the term list exists
        # for. Long enough to clear MIN_CONTENT_CHARS.
        scheme = make_raw(TEST_URL_PREFIX + "a", title,
                          "The scheme was reviewed by officials this week and "
                          "the allocation was confirmed for all districts in "
                          "the state before the end of the financial year. "
                          "Officials said the revised outlay would be shared "
                          "with the states once the accounts are closed, and "
                          "that disbursement would follow the usual quarterly "
                          "pattern across the remaining districts.")
        check(f"kept: {title[:34]}", ingest._validate(scheme, report) is True)

    # The gate must be disableable, so a bad term list cannot silently empty
    # the corpus.
    # Patch the REAL flag, in `admission`. This test previously patched a
    # re-export on `ingest` and caught the refactor that made it decorative —
    # assigning to the copy changed nothing — which is why the copy is gone.
    import admission
    saved = admission.REQUIRE_ON_TOPIC
    try:
        admission.REQUIRE_ON_TOPIC = False
        check("gate can be switched off", ingest._validate(off, report) is True)
    finally:
        admission.REQUIRE_ON_TOPIC = saved
    check("ingest exposes no decorative copy of the toggle",
          not hasattr(ingest, "REQUIRE_ON_TOPIC"),
          "a flag that looks live but is read from elsewhere is a trap")

    print("\n=== 2b. One admission gate, usable by every write path ===")
    import admission

    # The point of the module: the research path has ProcessedArticle, the
    # collection path has RawDocument, and a gate that only accepts one of them
    # is a gate the other cannot use. That is how /api/run ended up storing
    # eleven documents of Google JavaScript.
    good = dict(url="https://x.test/a",
                title="Samagra Shiksha allocation cleared",
                content="The scheme was reviewed by officials this week and the "
                        "allocation was confirmed for all districts in the state "
                        "before the end of the financial year. Officials said the "
                        "revised outlay would be shared with the states once the "
                        "accounts are closed.")
    v = admission.admit(**good)
    check("a good document is admitted", bool(v) and v.reason is None)
    check("the Verdict is truthy when admitted", bool(v) is True)

    cases = [
        ({**good, "url": ""}, "no_url"),
        ({**good, "title": ""}, "no_url"),
        ({**good, "content": "too short"}, "short"),
        ({**good, "title": "Cricket score today"}, "excluded"),
        ({**good, "content": 'window.WIZ_global_data = {"a":true,"b":[1,2],'
                             '"c":{"d":2},"e":function(){}};' * 6}, "not_prose"),
        ({**good, "title": "Cryo-EM structure of a bacterial toxin",
          "content": "We report the structure of a bacterial toxin complex "
                     "resolved by single-particle cryo-electron microscopy. "
                     "Density maps were refined to 2.8 angstrom resolution and "
                     "the model explains substrate binding across the pore."},
         "off_domain"),
    ]
    for kwargs, want in cases:
        v = admission.admit(**kwargs)
        check(f"rejected as {want}", (not v) and v.reason == want,
              f"got {v.reason!r}")

    check("every reason it can return is declared",
          all(r in admission.REASONS for _, r in cases),
          "an undeclared reason gets no counter and vanishes from the report")

    # Order matters for attribution: a short junk document must be reported as
    # short, not as off-domain.
    v = admission.admit(url="https://x.test/b", title="Cryo-EM toxin",
                        content="short")
    check("cheap checks win over the topical one", v.reason == "short")

    # Paper and dataset text is composed, not article prose.
    composed = {**good, "doc_type": "paper",
                "content": "[Abstract] " + "enrolment literacy curriculum " * 20}
    check("papers bypass the prose test",
          bool(admission.admit(**composed)))

    # On-domain on purpose: this case isolates the doc_type prose bypass, so it
    # must not also be tripping the topical gate.
    paper = make_raw(TEST_URL_PREFIX + "5", "A paper on school enrolment",
                     "[Abstract] " + "enrolment literacy curriculum " * 20,
                     doc_type="paper")
    check("paper abstracts bypass the prose test (composed text)",
          ingest._validate(paper, report) is True)

    print("\n=== 9. Persistence and cross-source dedupe ===")
    health = storage.healthcheck()
    if not health.get("connected"):
        check("database reachable", False, health.get("error", ""))
        return _summary()
    cleanup()

    ids = ingest.register_sources()
    check("all declared sources registered", len(ids) == len(domain.ALL_SOURCES),
          f"{len(ids)} of {len(domain.ALL_SOURCES)}")
    with engine().connect() as conn:
        tiers = dict(conn.execute(
            select(sources.c.name, sources.c.authority_tier)).all())
    check("authority tiers persisted", tiers.get("UGC") == 1,
          f"UGC tier={tiers.get('UGC')} (regulator = tier 1)")
    check("AISHE registered as official statistics", tiers.get("AISHE") == 2,
          f"AISHE tier={tiers.get('AISHE')}")
    check("removed PIB source is no longer declared",
          domain.source_by_name("PIB Education") is None)
    check("re-registering is idempotent",
          ingest.register_sources() == ids)

    body = ("The Ministry of Education published district enrolment figures today. "
            "The report covers every state. Officials confirmed the next release.")
    d1 = make_raw(TEST_URL_PREFIX + "doc-a", "Enrolment figures published", body,
                  doc_type="gov_release", published_date=date(2026, 9, 10))
    uid1, new1 = storage.ingest_document(d1, source_id=ids["UGC"])
    check("first ingest is new", new1 is True)
    uid1b, new1b = storage.ingest_document(d1, source_id=ids["UGC"])
    check("re-ingest is an update, not a new document",
          uid1b == uid1 and new1b is False)

    # Same body, different URL — syndication.
    d2 = make_raw(TEST_URL_PREFIX + "doc-b", "Enrolment figures published", body)
    import hashlib
    h = hashlib.sha256(body.encode()).hexdigest()
    check("cross-source duplicate body detected",
          storage.content_hash_exists(h, exclude_uid=storage.doc_id_for(
              d2.url, d2.title)) is True)
    check("a document is not flagged as its own duplicate",
          storage.content_hash_exists(h, exclude_uid=uid1) is False)

    with engine().connect() as conn:
        row = conn.execute(select(documents).where(
            documents.c.doc_uid == uid1)).one()
    check("parsed published_date stored", row.published_date == date(2026, 9, 10))
    check("doc_type stored", row.doc_type == "gov_release")
    check("source_id linked to the right source", row.source_id == ids["UGC"])

    print("\n=== 10. Corpus statistics ===")
    stats = storage.corpus_stats()
    check("total present", isinstance(stats["total"], int) and stats["total"] > 0)
    check("composition by doc_type", "gov_release" in stats["by_doc_type"],
          str(stats["by_doc_type"]))
    check("composition by source", "UGC" in stats["by_source"],
          str(list(stats["by_source"])[:5]))
    check("date span reported", len(stats["date_span"]) == 2, str(stats["date_span"]))

    print("\n=== 11. Scheduler is off by default ===")
    import scheduler
    st = scheduler.status()
    check("disabled unless explicitly enabled", st["enabled"] is False)
    check("not running", st["running"] is False)
    check("status reports its configuration",
          {"interval_minutes", "lookback_days"} <= set(st))

    cleanup()
    return _summary()


def _summary() -> int:
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 62)
    print(f"SPRINT 2: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    for label, _ok, detail in failed:
        print(f"  FAILED: {label}  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
