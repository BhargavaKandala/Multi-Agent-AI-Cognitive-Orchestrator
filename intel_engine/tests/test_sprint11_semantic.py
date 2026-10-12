"""Semantic corroboration — agreement between differently-worded claims.

NO TEST CALLS A MODEL. Every vector here is hand-built, so the rules are tested
exactly rather than through whatever the embedder produced today.

Section 2 is the one that matters most. Loosening claim matching is how a
system starts asserting that two sources confirm each other when they are
saying different things, and in this project that is the worse failure by a
wide margin. These tests exist to make that failure impossible to introduce
quietly.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import intelligence  # noqa: E402
from intelligence import semantic  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((label, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if detail:
        print(f"        {detail}")


def claim(fid, statement, *, source=1, doc=None, vec=None, name=None):
    return {"finding_id": fid, "statement": statement,
            "source_id": source, "source_name": name or f"S{source}",
            "document_id": doc if doc is not None else fid,
            "embedding": vec or [1.0, 0.0, 0.0],
            "embedding_model": "test-embed"}


def main() -> int:
    print("=== 1. Cosine similarity ===")
    cos = semantic.cosine
    check("identical vectors score 1.0", abs(cos([1.0, 2.0], [1.0, 2.0]) - 1.0) < 1e-9)
    check("orthogonal vectors score 0.0", abs(cos([1.0, 0.0], [0.0, 1.0])) < 1e-9)
    check("a missing vector scores 0.0, never raises", cos(None, [1.0]) == 0.0)
    check("an empty vector scores 0.0", cos([], [1.0]) == 0.0)
    check("mismatched dimensions score 0.0", cos([1.0], [1.0, 2.0]) == 0.0,
          "vectors from different models must never silently compare")
    check("a zero vector scores 0.0 rather than dividing by zero",
          cos([0.0, 0.0], [1.0, 1.0]) == 0.0)
    check("scale does not affect it", abs(cos([1.0, 1.0], [9.0, 9.0]) - 1.0) < 1e-9)

    print("\n=== 2. NUMBERS MUST AGREE — the guard that matters ===")
    na = intelligence.numbers_agree
    check("identical figures agree",
          na("funding rose to Rs 36,006 crore", "funding rose to Rs 36,006 crore"))
    check("CONFLICTING figures do NOT agree",
          not na("funding rose to Rs 36,006 crore",
                 "funding rose to Rs 12,000 crore"),
          "without this, two contradictory claims would CORROBORATE each other")
    check("rounding is tolerated",
          na("Rs 36,006 crore", "about Rs 36,000 crore"),
          "restatement is not disagreement")
    check("crore and billion compare equal",
          na("Rs 36,006 crore", "Rs 360.06 billion"),
          "Indian numbering must not read as a conflict")
    check("one side having no figures is not a conflict",
          na("funding rose sharply", "funding rose to Rs 12,000 crore"),
          "absence of a number is not disagreement")
    check("neither side having figures is not a conflict",
          na("the policy was launched", "the policy was announced"))
    check("different percentages conflict",
          not na("enrolment grew 8 percent", "enrolment grew 2 percent"))

    # The whole point, end to end: two claims that MEAN the same thing but state
    # different figures must be reported as conflicting, never as support.
    rep = intelligence.semantic_compare([
        claim(1, "Funding rose to Rs 36,006 crore this year", source=1),
        claim(2, "Funding rose to Rs 12,000 crore this year", source=2),
    ], floor=0.5)
    check("semantically identical claims with clashing figures -> CONFLICT",
          len(rep.conflicts) == 1 and len(rep.agreements) == 0,
          "reported as disagreement, which is the truth")
    check("...and the conflict is labelled as such",
          rep.conflicts[0].relation == semantic.CONFLICTS)

    print("\n=== 3. Different sources are required ===")
    same = intelligence.semantic_compare([
        claim(1, "The policy was launched", source=7),
        claim(2, "The policy was introduced", source=7),
    ], floor=0.5)
    check("one source agreeing with ITSELF is not corroboration",
          same.agreements == [] and same.compared == 0,
          "the same rule the deterministic path uses")
    diff = intelligence.semantic_compare([
        claim(1, "The policy was launched", source=1),
        claim(2, "The policy was introduced", source=2),
    ], floor=0.5)
    check("two different sources DO corroborate", len(diff.agreements) == 1)

    print("\n=== 4. The floor is respected ===")
    near = [claim(1, "A", source=1, vec=[1.0, 0.0, 0.0]),
            claim(2, "B", source=2, vec=[0.9, 0.436, 0.0])]   # cos ~0.9
    sim = semantic.cosine(near[0]["embedding"], near[1]["embedding"])
    check("test vectors are near but not identical", 0.85 < sim < 0.95,
          f"cos={sim:.3f}")
    check("a pair above the floor is admitted",
          len(intelligence.semantic_compare(near, floor=0.85).agreements) == 1)
    check("the SAME pair below the floor is rejected",
          len(intelligence.semantic_compare(near, floor=0.95).agreements) == 0,
          "the floor is the only thing deciding, so it must actually bite")
    check("the floor used is reported in the output",
          intelligence.semantic_compare(near, floor=0.85).as_dict()["floor"] == 0.85)
    check("the default floor is high, not permissive",
          intelligence.SIMILARITY_FLOOR >= 0.85,
          f"{intelligence.SIMILARITY_FLOOR} — erring toward silence is correct here")

    print("\n=== 5. Evidence is always returned ===")
    r = intelligence.semantic_compare([
        claim(1, "Enrolment grew in Kerala", source=1, name="UGC"),
        claim(2, "Kerala saw enrolment growth", source=2, name="AISHE"),
    ], floor=0.5)
    m = r.agreements[0].as_dict()
    for field in ("statement_a", "statement_b", "source_a", "source_b",
                  "similarity", "document_a", "document_b"):
        check(f"a match carries {field}", bool(m.get(field) is not None))
    check("both statements come back in full",
          m["statement_a"] == "Enrolment grew in Kerala",
          "a similarity score without the text is an assertion, not a measurement")
    check("the output says the judgement can be overruled",
          "overruled" in m["note"])

    print("\n=== 6. Unembedded claims are counted, not hidden ===")
    mixed = intelligence.semantic_compare([
        claim(1, "A", source=1),
        {"finding_id": 2, "statement": "B", "source_id": 2,
         "embedding": None, "document_id": 2},
    ], floor=0.5)
    check("total counts every claim", mixed.total == 2)
    check("embedded counts only those with a vector", mixed.embedded == 1,
          "an unembedded claim cannot corroborate, and the count is how you notice")
    check("no pair is compared", mixed.compared == 0)

    print("\n=== 7. Mixed embedding models are flagged ===")
    a = claim(1, "A", source=1)
    b = claim(2, "B", source=2)
    b["embedding_model"] = "a-different-model"
    out = intelligence.semantic_compare([a, b], floor=0.5).as_dict()
    check("two models present are detected", out["mixed_models"] is True,
          "scores across different models are not comparable")
    check("both model names are reported", len(out["embedding_models"]) == 2)

    print("\n=== 8. Honesty of the report ===")
    d = intelligence.semantic_compare([], floor=0.5).as_dict()
    check("an empty corpus does not crash", d["findings_total"] == 0)
    check("the report explains the numeric rule",
          "corroborate each other" in d["note"],
          "the reader should not have to read the source to learn this")
    # This assertion replaces an earlier one that required the file to say the
    # floor was UNCALIBRATED. It has since been calibrated, and the result was
    # negative, so the honest claim changed. The guard stays — only what it
    # guards moved — because the risk is the same either way: a threshold whose
    # standing is quietly upgraded stops being questioned.
    src = Path(semantic.__file__).read_text(encoding="utf-8")
    check("the module records the calibration result",
          "THE RESULT IS NEGATIVE" in src,
          "the sweep found every admitted pair was a false positive; that "
          "cannot be left out of the file that sets the threshold")
    check("the module records WHY no threshold works",
          "INVERTED" in src and "non-separation" in src,
          "a false positive outscored a true agreement, so this is not a "
          "tuning problem and must not be read as one")
    check("the default floor admits nothing",
          semantic.SIMILARITY_FLOOR >= 0.95,
          "while the classes are non-separable the shipped default must not "
          "assert corroboration it cannot support")

    # The real protection is structural, not documentary: a false positive here
    # is harmless only because nothing downstream reads this module.
    engine = Path(semantic.__file__).parent.parent
    consumers = []
    for py in engine.rglob("*.py"):
        if "venv" in py.parts or "tests" in py.parts:
            continue
        if py.name in ("semantic.py", "corroborate_semantic.py", "__init__.py"):
            continue
        text = py.read_text(encoding="utf-8", errors="ignore")
        if "semantic_compare" in text and py.name != "api.py":
            consumers.append(py.name)
    check("nothing but the endpoint consumes semantic corroboration",
          not consumers,
          f"would let unseparated matches reach scoring or grading: {consumers}")

    return summary()


def summary() -> int:
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 62)
    print(f"SEMANTIC: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    for label, _ok, detail in failed:
        print(f"  FAILED: {label}  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
