"""Sprints 4 and 5 — chunking, embedding, hybrid search, and RAG answering.

NO TEST CALLS A MODEL. Every vector here is constructed by hand and every query
vector is passed in explicitly, so the suite tests what the CODE guarantees and
never changes its verdict based on what an embedding model produced that day.
That is the same rule the other three suites hold to.

Database sections write under a dedicated document prefix and clean up after
themselves.
"""
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, insert, select  # noqa: E402

import retrieval  # noqa: E402
import storage  # noqa: E402
from storage.db import engine  # noqa: E402
from storage.models import chunks, documents  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []
TEST_URL = "http://sprint4-test/"


def check(label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((label, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if detail:
        print(f"        {detail}")


def cleanup() -> None:
    with engine().begin() as conn:
        ids = [r[0] for r in conn.execute(
            select(documents.c.document_id)
            .where(documents.c.url.like(f"{TEST_URL}%"))).all()]
        if ids:
            conn.execute(delete(chunks).where(chunks.c.document_id.in_(ids)))
            conn.execute(delete(documents).where(documents.c.document_id.in_(ids)))


def _make_document(text: str) -> int:
    uid = uuid.uuid4().hex[:16]
    with engine().begin() as conn:
        return conn.execute(
            insert(documents).values(
                doc_uid=uid, url=f"{TEST_URL}{uid}", title="s4 probe",
                content=text, content_hash=uid)
            .returning(documents.c.document_id)).scalar_one()


def main() -> int:
    print("=== 1. Chunking is deterministic ===")
    text = ("India announced a new education policy. " * 20 + "\n\n"
            + "The regulator issued fresh guidance. " * 20)
    a = retrieval.chunk_text(text)
    b = retrieval.chunk_text(text)
    check("same input produces the same chunk count", len(a) == len(b), f"{len(a)}")
    check("same input produces byte-identical text",
          [c.text for c in a] == [c.text for c in b])
    check("same input produces identical uids",
          [c.uid(1) for c in a] == [c.uid(1) for c in b],
          "re-chunking must not orphan embeddings built earlier")

    check("uid depends on the document",
          a[0].uid(1) != a[0].uid(2),
          "two documents sharing a sentence are still different chunks")

    changed = retrieval.chunk_text(text + " One more sentence added here.")
    check("changed text yields a different uid for the affected chunk",
          changed[-1].uid(1) != a[-1].uid(1),
          "a stale uid would silently keep a vector that no longer matches")

    print("\n=== 1b. Chunks never begin mid-word ===")
    # Documents with no sentence punctuation — scraped pages, run-together
    # prose — fall through to the over-long branch, which used to hard-slice at
    # a character offset. That produced chunks beginning "tion of questions to
    # be determined", which still match on keywords and so RANK TOP, handing
    # the model text that reads as garbled. Measured: /api/ask was given six
    # passages about the UGC equity regulations and answered NOT_IN_CORPUS.
    def midword_starts(source: str, pieces) -> list[str]:
        out = []
        for c in pieces:
            at = source.find(c.text)
            if at > 0 and source[at - 1] not in " \n\t":
                out.append(c.text[:40])
        return out

    # THE CASE THAT ACTUALLY BROKE: ordinary punctuated prose, in a paragraph
    # over the ceiling. This goes through the sentence-boundary path, whose
    # OVERLAP TAIL took a fixed 200 characters and so began mid-word. The first
    # version of this test only covered the run-on case below, which is why it
    # passed while 39 of 138 real chunks stayed broken.
    prose = ("The University Grants Commission issued the equity regulations "
             "and the court stayed them shortly afterwards. Officials said the "
             "matter was under active reconsideration by the Centre. "
             "Awareness and attitude towards inclusion among institutions "
             "remains uneven across districts including Pherzawl and Ukhrul. ") * 8
    punctuated = retrieval.chunk_text(prose)
    check("punctuated over-long prose chunks into several", len(punctuated) > 1)
    bad = midword_starts(prose, punctuated)
    check("no chunk starts mid-word on the SENTENCE path", not bad,
          f"the overlap tail cut at a fixed offset: {bad[:2]}")

    runon = ("the university grants commission promotion of equity "
             "regulations were stayed by the court and the centre is "
             "reconsidering the matter ") * 40
    pieces = retrieval.chunk_text(runon)
    check("a run-on document still chunks", len(pieces) > 1)
    check("no chunk starts mid-word on the run-on path",
          not midword_starts(runon, pieces),
          "fragments rank top and read as garbled")

    # The guard must not be able to stall or empty a chunk on input with no
    # spaces at all — a long URL, a base64 blob.
    nospace = "x" * 5000
    blobs = retrieval.chunk_text(nospace)
    check("input with no spaces still produces chunks", len(blobs) > 0)
    check("and every chunk has content", all(c.text for c in blobs),
          "a boundary search that found nothing must not collapse a chunk")
    check("and it terminates rather than looping",
          sum(len(c.text) for c in blobs) < len(nospace) * 4,
          "overlap should bound total output, not multiply it")

    print("\n=== 2. Chunk boundaries and sizing ===")
    check("no chunk exceeds twice the target",
          all(len(c.text) <= retrieval.TARGET_CHARS * 2 for c in a),
          f"max {max(len(c.text) for c in a)} chars")
    check("ordinals are contiguous from zero",
          [c.ordinal for c in a] == list(range(len(a))))

    short = retrieval.chunk_text("Too short to matter.")
    check("a very short document still produces ONE chunk",
          len(short) == 1,
          "dropping it would make the document unfindable with no error anywhere")

    check("empty text produces no chunks", retrieval.chunk_text("") == [])
    check("whitespace-only text produces no chunks",
          retrieval.chunk_text("   \n\n  ") == [])

    print("\n=== 1c. Page furniture never reaches the index ===")
    # Found by reading what retrieval actually returned for a question it
    # refused: four of six passages were a paywall prompt, a nav menu and a
    # byline. 27 of 139 chunks (19%) were furniture, 11 of them Google's
    # minified JavaScript stored as article text.
    from retrieval.chunker import (looks_like_furniture,
                                   strip_furniture_prefix)

    for junk, why in [
        ('window.WIZ_global_data = {"AfY8Hf":true,"Dftppe":"x"}',
         "script payload, never prose"),
        ("E-Paper Subscribe Subscribe Enjoy unlimited access Subscribe Now!",
         "paywall prompt"),
        ("Menu Menu Home UPSC Exam Vajiram Toppers CSE Toppers IFoS Toppers",
         "nav bar mixing acronyms — broke the title-case-only regex"),
        ("Follow us Download app Privacy policy Terms of use All rights reserved",
         "footer"),
    ]:
        check(f"furniture: {why}", looks_like_furniture(junk), repr(junk[:44]))

    # The asymmetry that matters: dropping prose loses evidence permanently,
    # keeping a menu costs one weak chunk. So a drop needs a furniture PHRASE —
    # structural tells alone are not enough.
    for keep, why in [
        ("word " * 400,
         "unpunctuated and repetitive, but a test caught this being dropped"),
        ("The UGC regulations were stayed. The Centre is reconsidering them.",
         "ordinary prose"),
        ("Samagra Shiksha Abhiyan Poshan Shakti Nirman PM SHRI Navodaya "
         "Vidyalaya Samiti reviewed the scheme and confirmed the allocation.",
         "Indian scheme names are long capitalised runs — the nav-run tell "
         "alone would have eaten this"),
        ("Officials confirmed the allocation. Subscribe to our newsletter for "
         "more updates on this and other stories from across the country.",
         "a stock phrase inside real prose is not furniture"),
    ]:
        check(f"kept: {why[:52]}", not looks_like_furniture(keep))

    # A chunk that is mostly prose but carries a furniture preamble keeps its
    # prose. This exact chunk holds the answer to an evaluation question, so
    # dropping it would have deleted the answer.
    mixed = ("E-Paper Subscribe Subscribe Enjoy unlimited access Subscribe "
             "Now! Get features like The Centre on Thursday told the Supreme "
             "Court that it is reconsidering the University Grants Commission "
             "2026 regulations on promoting equity in higher educational "
             "institutions, which the court had kept in abeyance.")
    check("a prose chunk with a furniture preamble is NOT dropped",
          not looks_like_furniture(mixed),
          "it holds the answer to ugc-equity-stay")
    stripped = strip_furniture_prefix(mixed)
    check("and its preamble is cut off instead", len(stripped) < len(mixed))
    check("the prose survives the cut", "Supreme Court" in stripped
          and "reconsidering" in stripped)
    check("furniture later in a chunk is left alone",
          strip_furniture_prefix(
              "Officials confirmed the allocation for every district before "
              "the end of the year. Subscribe for more updates on this story.")
          .startswith("Officials"),
          "mid-text furniture is usually a caption belonging to the article")
    check("stripping never empties a chunk",
          strip_furniture_prefix("Subscribe Now! Tiny.") == "Subscribe Now! Tiny.")

    one_para = "word " * 2000                       # far over the ceiling
    big = retrieval.chunk_text(one_para)
    check("a single over-long paragraph is split, not truncated",
          len(big) > 1 and sum(len(c.text) for c in big) > retrieval.TARGET_CHARS,
          f"{len(big)} chunks")

    print("\n=== 3. Cosine similarity ===")
    check("identical vectors score 1.0",
          abs(retrieval.cosine([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) - 1.0) < 1e-9)
    check("orthogonal vectors score 0.0",
          abs(retrieval.cosine([1.0, 0.0], [0.0, 1.0])) < 1e-9)
    check("opposite vectors score -1.0",
          abs(retrieval.cosine([1.0, 0.0], [-1.0, 0.0]) + 1.0) < 1e-9)
    check("a zero vector scores 0.0 rather than dividing by zero",
          retrieval.cosine([0.0, 0.0], [1.0, 1.0]) == 0.0)
    check("mismatched dimensions score 0.0 rather than raising",
          retrieval.cosine([1.0, 2.0], [1.0, 2.0, 3.0]) == 0.0,
          "vectors from different models must never silently compare")
    check("scale does not affect cosine",
          abs(retrieval.cosine([1.0, 1.0], [5.0, 5.0]) - 1.0) < 1e-9)

    print("\n=== 4. Lexical scoring ===")
    ks = retrieval.keyword_score
    check("all terms present scores 1.0",
          ks("education policy", "the education policy was announced") == 1.0)
    check("no terms present scores 0.0", ks("semiconductor", "education policy") == 0.0)
    check("half the terms scores 0.5",
          abs(ks("education semiconductor", "education news") - 0.5) < 1e-9)
    check("scoring is case-insensitive", ks("EDUCATION", "education") == 1.0)
    check("short stop-ish terms are ignored",
          ks("of the", "anything at all") == 0.0,
          "terms of 3 characters or fewer carry no signal here")

    print("\n=== 5. Hybrid ranking ===")
    rows = [
        {"chunk_uid": "c1", "document_id": 1, "ordinal": 0,
         "text": "India education policy funding announced",
         "embedding": [1.0, 0.0, 0.0]},
        {"chunk_uid": "c2", "document_id": 2, "ordinal": 0,
         "text": "unrelated content about shipping",
         "embedding": [0.0, 1.0, 0.0]},
    ]
    hits = retrieval.rank("education policy", rows, query_vector=[1.0, 0.0, 0.0])
    check("the semantically closest chunk ranks first", hits[0].chunk_uid == "c1")
    check("scores are ordered", all(
        hits[i].score >= hits[i + 1].score for i in range(len(hits) - 1)))

    pure_lex = retrieval.rank("shipping", rows, alpha=0.0,
                              query_vector=[1.0, 0.0, 0.0])
    check("alpha=0 ignores the vector entirely",
          pure_lex[0].chunk_uid == "c2",
          "lexical-only must find the exact word even with an opposite vector")

    pure_sem = retrieval.rank("shipping", rows, alpha=1.0,
                              query_vector=[1.0, 0.0, 0.0])
    check("alpha=1 ignores keywords entirely", pure_sem[0].chunk_uid == "c1")

    check("limit is respected",
          len(retrieval.rank("education", rows, limit=1,
                             query_vector=[1.0, 0.0, 0.0])) == 1)

    no_vec = [{"chunk_uid": "c3", "document_id": 3, "ordinal": 0,
               "text": "no vector here", "embedding": None}]
    check("a chunk with no vector is skipped, not crashed on",
          retrieval.rank("vector", no_vec, query_vector=[1.0, 0.0, 0.0])[0].chunk_uid == "c3",
          "lexical still scores it; cosine contributes zero")

    check("a result carries its provenance fields",
          hasattr(hits[0], "document_id") and "document_id" in hits[0].as_dict())

    print("\n=== 6. Chunk persistence ===")
    doc_id = _make_document("para one here. " * 30 + "\n\n" + "para two here. " * 30)
    cs = retrieval.chunk_text("para one here. " * 30 + "\n\n" + "para two here. " * 30)
    rows_to_save = [{
        "chunk_uid": c.uid(doc_id), "ordinal": c.ordinal, "text": c.text,
        "char_start": c.char_start, "char_end": c.char_end,
        "token_count": c.token_estimate,
        "embedding": [0.1] * 8, "embedding_model": "t4-probe", "embedding_dim": 8,
    } for c in cs]
    n = storage.save_chunks(doc_id, rows_to_save)
    check("chunks written", n == len(cs), f"{n} rows")

    again = storage.save_chunks(doc_id, rows_to_save[:1])
    with engine().connect() as conn:
        remaining = conn.execute(
            select(chunks.c.chunk_id).where(chunks.c.document_id == doc_id)).all()
    check("re-chunking REPLACES rather than accumulating",
          again == 1 and len(remaining) == 1,
          "stale chunks would keep vectors matching no text in the document")

    fetched = storage.embedded_chunks(embedding_model="t4-probe")
    mine = [r for r in fetched if r["document_id"] == doc_id]
    check("embedded chunks read back with provenance",
          len(mine) == 1 and mine[0]["title"] == "s4 probe")
    check("the vector survives the round trip",
          mine[0]["embedding"] == [0.1] * 8)

    other_model = storage.embedded_chunks(embedding_model="t4-different")
    check("filtering by embedding model excludes other models",
          not [r for r in other_model if r["document_id"] == doc_id],
          "vectors from different models are not comparable")

    stats = storage.chunk_stats()
    check("chunk_stats reports the index size", stats["chunks"] >= 1)
    check("chunk_stats can detect a mixed-model index",
          isinstance(stats["mixed_models"], bool),
          f"models present: {stats['embedding_models']}")

    print("\n=== 7. Embedding contract (no model called) ===")
    try:
        retrieval.embed_one("")
        check("empty text is refused", False, "no exception raised")
    except retrieval.EmbeddingUnavailable:
        check("empty text is refused rather than embedded", True,
              "a zero vector would rank against everything")
    except Exception as exc:                                   # noqa: BLE001
        check("empty text is refused", False, f"wrong exception: {type(exc).__name__}")

    check("the expected model is reported for filtering",
          isinstance(retrieval.expected_model(), str) and retrieval.expected_model())

    print("\n=== 8. RAG: context building (Sprint 5) ===")
    H = retrieval.Hit
    hits = [
        H(chunk_uid="u1", document_id=11, ordinal=0, text="Funding rose to 5 percent.",
          score=0.9, title="Budget report", url="http://a", source_name="UGC",
          authority_tier=1),
        H(chunk_uid="u2", document_id=12, ordinal=0, text="Enrolment fell slightly.",
          score=0.8, title="AISHE survey", url="http://b", source_name="AISHE",
          authority_tier=2),
    ]
    ctx = retrieval.build_context(hits)
    check("every chunk becomes a numbered citation", ctx.included == 2)
    check("citation numbers start at 1 and are contiguous",
          [c.n for c in ctx.citations] == [1, 2])
    check("the context text carries the numbers", "[1]" in ctx.text and "[2]" in ctx.text)
    check("a citation keeps its document and url",
          ctx.citations[0].document_id == 11 and ctx.citations[0].url == "http://a",
          "a citation that cannot be resolved is not provenance")
    check("two chunks from one document cite separately",
          len(retrieval.build_context([hits[0], hits[0]]).citations) == 2,
          "which passage supported the claim, not merely which page")

    empty_ctx = retrieval.build_context([])
    check("no hits produces an empty context", empty_ctx.is_empty)

    blank = retrieval.build_context([H(chunk_uid="u3", document_id=1, ordinal=0,
                                       text="   ", score=0.1)])
    check("a blank chunk is not given a citation number", blank.is_empty)

    tight = retrieval.build_context(hits, budget=40)
    check("the budget stops cleanly at a chunk boundary",
          tight.included >= 1 and tight.included < 2,
          "a half-chunk would be cited for a fact no longer in the prompt")
    check("what the budget dropped is reported",
          tight.dropped_for_budget > 0)

    print("\n=== 9. RAG: citation validation ===")
    cn = retrieval.cited_numbers
    check("a single citation is found", cn("Funding rose [1].") == {1})
    check("grouped citations are found", cn("Both agree [1, 2].") == {1, 2})
    check("adjacent citations are found", cn("See [1][2].") == {1, 2})
    check("prose without citations yields none", cn("No citation here.") == set())
    check("a year in brackets is still parsed as a number, not prose",
          cn("[2024]") == {2024},
          "which is exactly why the range check below is required")

    good = retrieval.validate("Funding rose to 5 percent [1].", ctx)
    check("a valid citation resolves to its source",
          len(good.used) == 1 and good.used[0].document_id == 11)
    check("a valid answer reports no invalid citations", good.invalid_citations == [])
    check("a valid answer is not a refusal", good.refused is False)

    bad = retrieval.validate("Something else entirely [7].", ctx)
    check("a FABRICATED citation is detected", bad.invalid_citations == [7],
          "the model cited passage 7 when only 2 were supplied")
    check("a fabricated citation resolves to nothing", bad.used == [])
    check("fabrication is surfaced in the payload",
          bad.as_dict()["invalid_citations"] == [7],
          "reported, never quietly rendered as though it resolved")

    ref = retrieval.validate(f"{retrieval.REFUSAL_MARKER}\nNo passage covers this.",
                             ctx)
    check("a refusal is recognised", ref.refused is True,
          "the corpus not supporting an answer is a successful outcome")
    check("a refusal carries no citations", ref.used == [])

    check("an empty model reply is treated as a non-answer, not a crash",
          retrieval.validate("", ctx).text == "")

    print("\n=== 10. RAG: the prompt ===")
    prompt = retrieval.build_prompt("How is it funded?", ctx)
    check("the prompt contains the question", "How is it funded?" in prompt)
    check("the prompt contains the passages", "Funding rose to 5 percent." in prompt)
    check("the prompt forbids inventing citation numbers",
          "Never invent a citation number" in prompt)
    check("the prompt offers an explicit refusal path",
          retrieval.REFUSAL_MARKER in prompt)
    check("the prompt assigns no persona", "you are an expert" not in prompt.lower(),
          "inviting a role invites expertise the passages do not contain")

    cleanup()
    return summary()


def summary() -> int:
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 62)
    print(f"SPRINT 4+5: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    for label, _ok, detail in failed:
        print(f"  FAILED: {label}  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
