"""Sprint 9 — dataset export, quality floor, dedupe, and the leakage check.

NO TEST CALLS A MODEL.

The section that matters is 3: **no document may appear in both train and
validation.** The brief calls that check non-negotiable, and it is tested here
with synthetic examples where the right answer is known exactly, rather than
only against the live corpus — because the live corpus currently refuses to
split at all, so it could never exercise the leak path.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dataset import build as builder  # noqa: E402
from dataset import card, quality, split as splitter  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((label, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if detail:
        print(f"        {detail}")


def _ex(doc_id, out="x", task="extraction"):
    return {"task": task, "instruction": "i", "input": f"in-{doc_id}-{out}",
            "output": out, "document_id": doc_id,
            "provenance": {"document_id": doc_id}}


def main() -> int:
    print("=== 1. The quality floor is declared, not implied ===")
    c = quality.criteria()
    for key in ("min_document_chars", "min_findings_per_document",
                "min_composite", "require_passed",
                "min_documents_for_split", "min_examples_for_split"):
        check(f"criteria expose {key}", key in c, str(c.get(key)))
    check("the floor excludes the known thin documents",
          c["min_document_chars"] > 100,
          "8 documents sit at 14-100 chars; training on them teaches "
          "confident structure from no evidence")
    check("the answer floor is strict", c["min_composite"] >= 0.8)

    print("\n=== 2. Rejection is explicit and reasoned ===")
    check("a short document is rejected by reason",
          quality.document_ok(50, 3) == "document_too_short")
    check("a document with no claims is rejected",
          quality.document_ok(5000, 0) == "no_accepted_findings")
    check("a good document is accepted",
          quality.document_ok(5000, 3) is None)

    # The size floors say a document is SUBSTANTIAL, not RELEVANT. Measured on
    # the live corpus: 17 of 60 candidate documents (28%) were off-domain and
    # long and claim-rich, so they cleared both floors above and would have been
    # exported as training data for an education-policy model.
    on_topic = "Samagra Shiksha allocation cleared for all districts"
    off_topic = ("Cryo-EM reveals the quaternary architecture of a bacterial "
                 "toxin complex at 2.8 angstrom resolution")
    check("an off-domain document is rejected by reason",
          quality.document_ok(5000, 3, off_topic) == "off_domain",
          "teaching a model off-domain text is worse than teaching it less")
    check("an on-domain document still passes",
          quality.document_ok(5000, 3, on_topic) is None)
    check("off_domain is a declared rejection reason",
          "off_domain" in quality.REJECTION_REASONS,
          "an undeclared reason would not appear in the dataset card")
    check("the topical floor is recorded in the criteria",
          quality.criteria().get("require_on_topic") is True,
          "the floor is stored with every export so a change to it is visible "
          "in the record rather than an unexplained change in the counts")
    check("size floors are applied before topic",
          quality.document_ok(50, 3, off_topic) == "document_too_short",
          "a short junk document should be reported as short, not mis-"
          "attributed to being off-domain")
    check("omitting the text checks the size floors only",
          quality.document_ok(5000, 3) is None,
          "callers testing the floors in isolation must not trip the topic "
          "check, but export.py always passes the text")
    check("a low-scoring answer is rejected",
          quality.answer_ok(0.5, True, True) == "composite_below_floor")
    check("an unpassed answer is rejected",
          quality.answer_ok(0.95, False, True) == "did_not_pass_verification")
    check("an uncited answer is rejected",
          quality.answer_ok(0.95, True, False) == "missing_provenance")
    check("a good answer is accepted",
          quality.answer_ok(0.95, True, True) is None)
    check("every reason is in the declared vocabulary",
          all(r in quality.REJECTION_REASONS for r in
              ("document_too_short", "composite_below_floor", "duplicate")))

    print("\n=== 3. LEAKAGE — no document on both sides ===")
    # 40 documents, 3 examples each: comfortably over the split floor.
    many = [_ex(d, out=f"o{i}") for d in range(40) for i in range(3)]
    sp = splitter.split(many)
    check("a large enough corpus produces a usable split", sp["usable"] is True,
          f"{len(sp['train'])} train / {len(sp['validation'])} validation")
    train_docs = {e["document_id"] for e in sp["train"]}
    val_docs = {e["document_id"] for e in sp["validation"]}
    check("NO document appears in both train and validation",
          not (train_docs & val_docs),
          "the non-negotiable check: splitting by example would leak here")
    check("the split reports its own leakage status",
          sp["leakage"] is False and sp["leaked_documents"] == [])
    check("every example is placed somewhere",
          len(sp["train"]) + len(sp["validation"]) == len(many))
    check("validation is non-empty", len(sp["validation"]) > 0)
    check("train is non-empty", len(sp["train"]) > 0)
    check("all examples from one document stay together",
          all(len([e for e in sp["train"] if e["document_id"] == d]) in (0, 3)
              for d in range(40)),
          "a document is the unit of splitting, not an example")

    print("\n=== 4. The split is reproducible ===")
    again = splitter.split(many)
    check("the same input gives the same split",
          [e["input"] for e in again["validation"]]
          == [e["input"] for e in sp["validation"]],
          "a per-process random hash would silently break comparability")
    other = splitter.split(many, salt="different")
    check("a different salt gives a different split",
          [e["input"] for e in other["validation"]]
          != [e["input"] for e in sp["validation"]])

    print("\n=== 5. A split that cannot mean anything is REFUSED ===")
    tiny = [_ex(1), _ex(2), _ex(3)]
    t = splitter.split(tiny)
    check("three documents do not produce a split", t["usable"] is False)
    check("the refusal explains itself", len(t["reasons"]) >= 1,
          t["reasons"][0][:80] if t["reasons"] else "")
    check("the examples are still returned, as one pool",
          len(t["train"]) == 3 and t["validation"] == [] and t["pooled"])
    check("a refused split cannot leak", t["leakage"] is False,
          "validation is empty, so the check is vacuously satisfied")

    print("\n=== 6. Deduplication ===")
    dupes = [_ex(1, "same"), _ex(1, "same"), _ex(2, "other")]
    kept, dropped = splitter.dedupe(dupes)
    check("exact duplicates are removed", dropped == 1 and len(kept) == 2)
    check("different examples are kept",
          len(splitter.dedupe([_ex(1, "a"), _ex(1, "b")])[0]) == 2)
    check("dedupe is exact, not fuzzy",
          splitter.dedupe([_ex(1, "hello"), _ex(1, "hello ")])[1] == 0,
          "a similarity threshold would silently delete real variety")

    print("\n=== 7. A real export against the live corpus ===")
    rep = builder.build(label="t9-probe")
    check("the export runs", isinstance(rep, dict))
    check("it reports candidates considered", rep["candidates"] >= 0,
          f"{rep['candidates']}")
    check("it reports what was rejected and why",
          isinstance(rep["rejected"], dict), str(rep["rejected"]))
    check("accepted + rejected accounts for the candidates",
          rep["examples"] + rep["rejected_total"] >= rep["candidates"],
          f"{rep['examples']} + {rep['rejected_total']} vs {rep['candidates']}")
    check("the floor travels with the export",
          rep["criteria"] == quality.criteria())
    check("a content hash is computed",
          len(rep["content_hash"]) == 64)
    check("the same corpus gives the same hash",
          builder.build(label="t9-probe2")["content_hash"]
          == rep["content_hash"],
          "two exports with the same hash are the same data")

    print("\n=== 8. Every example is traceable ===")
    for ex in rep["all_examples"]:
        check(f"{ex['task']} example carries provenance",
              bool(ex.get("provenance")),
              "an example that cannot be traced is an unsourced assertion")
        check(f"{ex['task']} example has non-empty input and output",
              bool(ex["input"].strip()) and bool(ex["output"].strip()))
        if ex["task"] == "extraction":
            check("extraction output is valid JSON",
                  isinstance(json.loads(ex["output"]), dict))

    print("\n=== 9. The dataset card states what the data is NOT for ===")
    text = card.render(rep)
    check("the card renders", len(text) > 500)
    check("it declares the quality floor", "quality floor" in text.lower())
    check("it lists what was rejected", "rejected" in text.lower())
    check("it has a NOT-fit-for section", "NOT fit for" in text)
    check("it says the data is not fit for fine-tuning",
          "not fit for fine-tuning" in text.lower(),
          "the honest headline at this size")
    check("it says the score is not a measure of truth",
          "not a measure of truth" in text.lower())
    check("it says how to reproduce the export",
          "dataset.build" in text)
    check("it reports the content hash", rep["content_hash"] in text)
    if not rep["split"]["usable"]:
        check("it explains why there is no split",
              "deliberate" in text.lower())

    return summary()


def summary() -> int:
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 62)
    print(f"SPRINT 9: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    for label, _ok, detail in failed:
        print(f"  FAILED: {label}  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
