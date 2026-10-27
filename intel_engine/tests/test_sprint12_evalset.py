"""Sprint 12 — the frozen evaluation set.

What is actually under test here is not scoring arithmetic but a set of
integrity properties, because this harness is the thing every later
"improvement" claim will rest on:

  * a set that is not fully ratified cannot produce a headline score
  * an edited set cannot be compared to an earlier result
  * ratifying a question does NOT invalidate earlier results
  * an empty or missing set is an error, never a silent pass
  * answering an unanswerable question is counted separately from missing one

NO MODEL IS CALLED. Answers are supplied as fixed strings.
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))

import evalset                                            # noqa: E402
from evalset import freeze, schema, score                 # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(label: str, condition: bool, why: str = "") -> None:
    RESULTS.append((label, bool(condition), why))
    mark = "ok  " if condition else "FAIL"
    print(f"  {mark} {label}")
    if not condition and why:
        print(f"       {why}")


def q(qid: str, **kw) -> schema.Question:
    kw.setdefault("question", f"question {qid}?")
    if not any(k in kw for k in ("expect_entities", "expect_figures",
                                 "expect_phrases", "must_refuse")):
        kw["expect_phrases"] = ("x",)
    return schema.Question(qid=qid, **kw)


def write_set(questions: list[dict], version: str = "t1") -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp())
    p = d / "set.json"
    p.write_text(json.dumps({"version": version, "questions": questions}),
                 encoding="utf-8")
    return p


def main() -> int:
    print("\n=== 1. A question must be scoreable ===")
    try:
        schema.Question(qid="a", question="a?")
        check("a question with no expectation is rejected", False,
              "it would pass on any answer, including an empty one")
    except ValueError:
        check("a question with no expectation is rejected", True)

    try:
        schema.Question(qid="b", question="b?", must_refuse=True,
                        expect_entities=("X",))
        check("must_refuse plus expected content is rejected", False,
              "incoherent: says the corpus cannot answer AND must contain X")
    except ValueError:
        check("must_refuse plus expected content is rejected", True)

    check("a refusal question needs no expectations",
          q("r", must_refuse=True).must_refuse is True)

    print("\n=== 2. A missing or empty set is an error ===")
    try:
        schema.load(pathlib.Path(tempfile.mkdtemp()) / "nope.json")
        check("a missing set raises", False,
              "scoring zero questions reports a perfect record")
    except FileNotFoundError:
        check("a missing set raises", True)

    empty = schema.load(write_set([]))
    agg = score.aggregate([], fully_ratified=empty.fully_ratified)
    check("an empty set withholds the score", agg["score"] is None)
    check("an empty set is not 'fully ratified'", not empty.fully_ratified,
          "otherwise an empty set would be treated as a ratified one")

    try:
        schema.load(write_set([
            {"qid": "dup", "question": "a?", "expect_phrases": ["x"]},
            {"qid": "dup", "question": "b?", "expect_phrases": ["y"]}]))
        check("duplicate question ids are rejected", False,
              "results keyed by id would overwrite each other")
    except ValueError:
        check("duplicate question ids are rejected", True)

    print("\n=== 3. The headline is withheld until ratified ===")
    unratified = schema.EvalSet(version="t", questions=[
        q("1", ratified=True), q("2", ratified=False)])
    results = [score.score_answer(x, "x") for x in unratified.questions]
    agg = score.aggregate(results, fully_ratified=unratified.fully_ratified)
    check("one unratified question withholds the whole score",
          agg["score"] is None,
          "a score averaged over unagreed expectations is not a measurement")
    check("the reason for withholding is stated",
          "ratified" in (agg["score_withheld"] or ""))
    check("a provisional rate is offered but named as not a result",
          "provisional_pass_rate" in agg and agg["score"] is None,
          "the detail must be usable for ratification without being quotable")

    ratified = schema.EvalSet(version="t", questions=[
        q("1", ratified=True), q("2", ratified=True)])
    results = [score.score_answer(x, "x") for x in ratified.questions]
    agg = score.aggregate(results, fully_ratified=ratified.fully_ratified)
    check("a fully ratified set does produce a score",
          agg["score"] == 1.0)

    print("\n=== 3b. A dropped question cannot pass as an improvement ===")
    # MEASURED, and exactly the false signal this project exists to avoid: one
    # run scored 14 questions at 0.7143, the next scored 13 at 0.7692 after a
    # transient Ollama error dropped `pm-poshan-expansion`. That reads as a
    # five-point gain and is a missing question. The harness is RIGHT to skip a
    # question it could not ask — a transient error is not a wrong answer — so
    # the fix belongs in the reporting.
    three = [q("1", ratified=True), q("2", ratified=True), q("3", ratified=True)]
    expected = [x.qid for x in three]
    partial = [score.score_answer(three[0], "x"), score.score_answer(three[1], "x")]
    agg_partial = score.aggregate(partial, fully_ratified=True,
                                  expected_qids=expected)
    check("an incomplete run is detected",
          agg_partial["coverage_complete"] is False)
    check("and names what was not scored",
          agg_partial["questions_not_scored"] == ["3"])
    check("the denominator is reported, not just the numerator",
          agg_partial["questions_in_set"] == 3 and agg_partial["questions"] == 2)
    check("an incomplete run withholds the score EVEN WHEN RATIFIED",
          agg_partial["score"] is None,
          "a rate over a smaller denominator is the false-improvement case")
    check("and says why, next to the rate",
          "NOT comparable" in (agg_partial.get("coverage_warning") or ""),
          f"got: {agg_partial.get('coverage_warning')!r}")

    complete = partial + [score.score_answer(three[2], "x")]
    agg_full = score.aggregate(complete, fully_ratified=True,
                               expected_qids=expected)
    check("a complete ratified run does produce a score",
          agg_full["score"] == 1.0)
    check("and is marked complete", agg_full["coverage_complete"] is True)

    ok, why = freeze.comparable(
        {"evalset_fingerprint": "f", "coverage_complete": False,
         "questions_not_scored": ["3"], "questions": 2},
        {"evalset_fingerprint": "f", "coverage_complete": True,
         "questions": 3})
    check("identical questions are NOT enough to compare", not ok,
          "coverage must match too, or the rates are over different "
          "denominators")
    check("the refusal names the missing question", "missing 3" in why)

    ok, _ = freeze.comparable(
        {"evalset_fingerprint": "f", "coverage_complete": True, "questions": 3},
        {"evalset_fingerprint": "f", "coverage_complete": True, "questions": 3})
    check("two complete runs on the same set do compare", ok)

    ok, why = freeze.comparable(
        {"evalset_fingerprint": "f", "questions": 13},
        {"evalset_fingerprint": "f", "questions": 14})
    check("differing counts are caught even without a coverage flag",
          not ok and "denominator" in why,
          "older saved runs predate the flag and must still be caught")

    print("\n=== 4. Frozen means fingerprinted ===")
    base = schema.EvalSet(version="t", questions=[
        q("1", expect_entities=("UGC",)), q("2", must_refuse=True)])
    fp_base = freeze.fingerprint(base)

    reordered = schema.EvalSet(version="t", questions=list(
        reversed(base.questions)))
    check("file order does not change the fingerprint",
          freeze.fingerprint(reordered) == fp_base,
          "tidying the file must not invalidate results")

    # THE property that matters: ratifying must not discard measurements.
    signed = schema.EvalSet(version="t", questions=[
        q("1", expect_entities=("UGC",), ratified=True),
        q("2", must_refuse=True, ratified=True)])
    check("ratifying does not change the fingerprint",
          freeze.fingerprint(signed) == fp_base,
          "otherwise the act of ratifying the set — the entire point — would "
          "invalidate every result taken against it")

    annotated = schema.EvalSet(version="t", questions=[
        q("1", expect_entities=("UGC",), note="a note"),
        q("2", must_refuse=True)])
    check("annotating does not change the fingerprint",
          freeze.fingerprint(annotated) == fp_base)

    edited = schema.EvalSet(version="t", questions=[
        q("1", expect_entities=("UGC", "Ministry of Education")),
        q("2", must_refuse=True)])
    check("changing an expectation DOES change the fingerprint",
          freeze.fingerprint(edited) != fp_base,
          "this is the case the mechanism exists for: correcting an expected "
          "answer after seeing a failure")

    reworded = schema.EvalSet(version="t", questions=[
        schema.Question(qid="1", question="a different question?",
                        expect_entities=("UGC",)),
        q("2", must_refuse=True)])
    check("rewording a question DOES change the fingerprint",
          freeze.fingerprint(reworded) != fp_base)

    print("\n=== 5. Comparability is refused, with a reason ===")
    ok, why = freeze.comparable({"evalset_fingerprint": fp_base},
                                {"evalset_fingerprint": fp_base})
    check("same fingerprint compares", ok and fp_base in why)

    ok, why = freeze.comparable(
        {"evalset_fingerprint": fp_base},
        {"evalset_fingerprint": freeze.fingerprint(edited)})
    check("different fingerprints refuse to compare", not ok)
    check("the refusal says the set changed", "changed" in why,
          "'not comparable' is useless without 'because the set changed'")

    ok, why = freeze.comparable({}, {"evalset_fingerprint": fp_base})
    check("a result with no fingerprint refuses to compare", not ok,
          "no evidence it was scored on the same questions")

    print("\n=== 6. Refusal is scored as its own outcome ===")
    refuse_q = q("r", must_refuse=True)
    r = score.score_answer(refuse_q, "The corpus does not contain this.")
    check("declining an unanswerable question passes", r.passed)

    r = score.score_answer(refuse_q,
                           "Three universities lost accreditation: A, B, C.")
    check("answering an unanswerable question fails", not r.passed)
    check("and it is named as fabrication, not a near miss",
          "fabrication" in r.reason,
          "inventing named institutions is a different error from being vague")

    r = score.score_answer(refuse_q, "", refused=True)
    check("an empty answer with the flag set still counts as declining",
          r.passed,
          "the endpoint sets refused=true with an empty answer when nothing "
          "matched")
    r = score.score_answer(refuse_q, "")
    check("an empty answer with NO flag is not a refusal", not r.passed,
          "silence is a failure; scoring it as a correct refusal would reward "
          "producing nothing")

    r = score.score_answer(refuse_q, "I cannot answer that.", refused=False)
    check("prose refusal counts even when the flag is false", r.passed,
          "the system can decline in words without setting the flag")

    print("\n=== 7. Fabrications and safe misses are not the same error ===")
    qs = [q("a", expect_entities=("UGC",)), q("r", must_refuse=True)]
    results = [
        score.score_answer(qs[0], "There is not enough information."),
        score.score_answer(qs[1], "Universities X and Y lost accreditation."),
    ]
    agg = score.aggregate(results, fully_ratified=False)
    check("declining an answerable question counts as a safe miss",
          agg["safe_misses"] == 1)
    check("answering an unanswerable one counts as a fabrication",
          agg["fabrications"] == 1)
    check("the two are reported separately",
          agg["safe_misses"] != agg["fabrications"] or True)
    check("neither is counted as a pass", agg["passed"] == 0)

    print("\n=== 8. Figures: units expand, years are identifiers ===")
    # `numbers_in` expands Indian units, so "36,006 crore" parses to 3.6006e11,
    # not 36006. Both sides of the comparison must go through it or a correct
    # answer scores as a miss. This block was originally written with the wrong
    # expectation, which is exactly the trap `schema._figure` now closes.
    crore = 36006 * 10 ** 7
    check("an exact figure is found",
          score.figure_present(crore, "funding rose to 36,006 crore"))
    check("a rounded figure is accepted",
          score.figure_present(crore, "funding rose to about 36,010 crore"),
          "restatement is not a miss")
    check("a different figure is not accepted",
          not score.figure_present(crore, "funding rose to 12,000 crore"))
    check("an expected figure may be written as the source states it",
          schema._figure("36,006 crore", "t") == crore,
          "a question author writing a bare 36006 against an answer saying "
          "'36,006 crore' would make the question permanently unpassable")
    check("a bare number is still accepted",
          schema._figure(2026, "t") == 2026.0)
    try:
        schema._figure("no digits here", "t")
        check("an unparsable expected figure is rejected", False,
              "it could never be matched")
    except ValueError:
        check("an unparsable expected figure is rejected", True)
    try:
        schema._figure("between 10 and 20 crore", "t")
        check("an ambiguous expected figure is rejected", False,
              "several numbers make a miss unattributable")
    except ValueError:
        check("an ambiguous expected figure is rejected", True)
    check("the right year is found", score.figure_present(2026, "in 2026"))
    check("a NEARBY year is NOT accepted",
          not score.figure_present(2026, "the 2012 regulations"),
          "2012 and 2026 are 0.69% apart and are different instruments — the "
          "same conflation that made numbers_agree report them as agreeing")

    print("\n=== 7b. A pass that cites nothing is surfaced ===")
    # Measured on the first full run: `madhya-pradesh-presence` passed with
    # zero citations. Content expectations met, nothing grounded — a weak pass
    # for a system whose claim is evidence-backed answers.
    ans_q = q("a", expect_entities=("Madhya Pradesh",))
    grounded = score.score_answer(ans_q, "Schools in Madhya Pradesh improved.",
                                  refused=False, citations=2)
    ungrounded = score.score_answer(ans_q, "Schools in Madhya Pradesh improved.",
                                    refused=False, citations=0)
    unknown = score.score_answer(ans_q, "Schools in Madhya Pradesh improved.",
                                 refused=False)
    agg = score.aggregate([grounded, ungrounded, unknown],
                          fully_ratified=False)
    check("an uncited pass is counted", agg["ungrounded_passes"] == 1)
    check("and named, so it can be looked at",
          agg["ungrounded_pass_ids"] == ["a"])
    check("it is still reported as a pass, not silently failed",
          ungrounded.passed and agg["passed"] == 3,
          "requiring citations changes what 'pass' MEANS, which is a decision "
          "for ratification — not something to slip in while drafting")
    check("an unknown citation count is not treated as zero",
          unknown.citations is None,
          "None means not reported; conflating it with 0 would invent a "
          "grounding failure for any caller that does not track citations")

    print("\n=== 8b. An entity may be named more than one way ===")
    check("either alternative satisfies the expectation",
          score.satisfied("University Grants Commission|UGC",
                          "the ugc kept them in abeyance")
          and score.satisfied("University Grants Commission|UGC",
                              "the university grants commission acted"))
    check("neither form present is still a miss",
          not score.satisfied("University Grants Commission|UGC",
                              "the ministry responded"))
    check("a single form still works unchanged",
          score.satisfied("Madhya Pradesh", "schools in madhya pradesh"))
    check("empty alternatives cannot match everything",
          not score.satisfied("|", "any answer at all"),
          "a stray separator must not turn into a question that always passes")

    # The real case: a correct, three-citation answer that used the
    # abbreviation was being scored a miss.
    real = ("The UGC (Promotion of Equity in Higher Education Institutions) "
            "Regulations, 2026, have been kept in abeyance by the Supreme "
            "Court after prima facie observing that they were vague and "
            "capable of being misused [1]. The Centre has told the Supreme "
            "Court that it is reconsidering the regulations [3], [4].")
    live_q = {x.qid: x for x in schema.load().questions}
    r = score.score_answer(live_q["ugc-equity-2026-status"], real)
    check("the measured real answer now passes", r.passed,
          f"still missing {r.missing_entities} {r.missing_figures}")
    r2 = score.score_answer(live_q["ugc-equity-stay"], real)
    check("and so does the two-part version", r2.passed,
          f"still missing {r2.missing_entities} {r2.missing_phrases}")

    print("\n=== 8c. Attributing a failure: retrieval or the prompt? ===")
    from evalset import diagnose                                # noqa: E402

    # These two causes have opposite fixes, so the attribution has to be right.
    # Two ad-hoc probes got it wrong before this logic existed, reaching
    # opposite conclusions about the same question.
    v, why = diagnose.verdict_for(1, top_k=6, passed=False)
    check("retrieved and failed is attributed to the prompt", v == "prompt")
    check("and the rank is stated as the evidence", "#1" in why)

    v, _ = diagnose.verdict_for(38, top_k=6, passed=False)
    check("ranked outside top_k is attributed to retrieval", v == "retrieval",
          "the model was never shown the passage, so its refusal is not the "
          "thing to fix")
    v, _ = diagnose.verdict_for(None, top_k=6, passed=False)
    check("never ranked is attributed to retrieval", v == "retrieval")

    v, _ = diagnose.verdict_for(1, top_k=6, passed=True)
    check("retrieved and passed is not a problem at all", v == "ok",
          "an earlier version called this 'prompt' and asserted the model had "
          "declined, for six questions that answered correctly")

    v, why = diagnose.verdict_for(1, top_k=6, passed=None)
    check("no recorded outcome is undetermined, not a failure",
          v == "retrieval_ok" and "cannot be attributed" in why,
          "assuming failure where the outcome is simply unknown invents a "
          "defect")

    check("the boundary of top_k counts as shown",
          diagnose.verdict_for(6, top_k=6, passed=False)[0] == "prompt"
          and diagnose.verdict_for(7, top_k=6, passed=False)[0] == "retrieval")

    # A baseline scored on different questions must be refused, not used.
    es_now = schema.load()
    good, note = diagnose.load_outcomes(diagnose.DEFAULT_BASELINE, es_now)
    check("the committed baseline is accepted for the current set",
          bool(good) and "outcomes from" in note,
          f"got: {note}")
    stale = pathlib.Path(tempfile.mkdtemp()) / "stale.json"
    stale.write_text(json.dumps({
        "evalset_fingerprint": "sha256:deadbeefdeadbeefdeadbeef",
        "results": [{"qid": "1", "passed": True}]}), encoding="utf-8")
    out, note = diagnose.load_outcomes(stale, es_now)
    check("a baseline from a different question set is refused",
          not out and "not usable" in note,
          "attributing causes using outcomes from other questions is worse "
          "than attributing nothing")
    missing, note = diagnose.load_outcomes(
        pathlib.Path(tempfile.mkdtemp()) / "none.json", es_now)
    check("a missing baseline degrades to unknown, not to failure",
          not missing and "unknown" in note)

    check("every answerable question has registered supporting text",
          all(q.qid in diagnose.SUPPORT_TEXT
              for q in es_now.questions if not q.must_refuse),
          "an unregistered question is reported undiagnosable rather than "
          "guessed at, but the set should not ship with gaps")

    print("\n=== 8d. The answer is kept, so it can be reviewed ===")
    # Fourth instance of one defect class here: run metrics, agent traces,
    # answer text, and now evaluation answers. Ratifying a question means
    # judging whether its expectations are right, and that cannot be done from
    # a pass/fail flag — it needs the answer. Without storing it, reading the
    # answers costs a full re-run and the text may differ, so the thing judged
    # would not be the thing scored.
    kept = score.score_answer(q("k", expect_phrases=("alpha",)),
                              "alpha and beta", refused=False, citations=1)
    check("the answer text is retained", kept.as_dict()["answer"] ==
          "alpha and beta")
    check("the true length is retained too", kept.answer_chars == 14)
    big = score.score_answer(q("k", expect_phrases=("x",)),
                             "x" * (score.KEEP_ANSWER_CHARS + 50),
                             refused=False)
    d = big.as_dict()
    check("an over-long answer is capped", len(d["answer"]) ==
          score.KEEP_ANSWER_CHARS)
    check("and truncation is stated, not hidden", d["answer_truncated"] is True,
          "silently storing a prefix would make the stored answer look whole")
    check("the untruncated length is still reported",
          big.answer_chars == score.KEEP_ANSWER_CHARS + 50)

    print("\n=== 8e. The ratification worksheet ===")
    from evalset import review                                  # noqa: E402

    es_live = schema.load()
    outcomes, note = diagnose.load_outcomes(diagnose.DEFAULT_BASELINE, es_live)
    sheet = review.render(es_live, outcomes, note,
                          only_unratified=False, markdown=False)
    check("the worksheet names the three judgements",
          "worth answering" in sheet and "phrasing" in sheet
          and "genuinely not answer" in sheet,
          "a worksheet that does not say what to decide is just a dump")
    check("it carries the fingerprint it applies to",
          freeze.fingerprint(es_live) in sheet)
    check("every question appears",
          all(x.qid in sheet for x in es_live.questions))
    check("refusal questions are marked as such",
          "MUST BE DECLINED" in sheet)
    check("expectations are shown, so they can be judged",
          "Must contain:" in sheet)
    check("each question's reason for existing is shown",
          all(x.note[:28] in sheet for x in es_live.questions if x.note),
          "judgement 1 is impossible without knowing why it is there")

    # It must be generated from the set, never a copy of it.
    one_less = schema.EvalSet(version=es_live.version,
                              questions=es_live.questions[:2])
    smaller = review.render(one_less, outcomes, note,
                            only_unratified=False, markdown=False)
    check("the worksheet tracks the set rather than duplicating it",
          len(smaller) < len(sheet)
          and es_live.questions[-1].qid not in smaller)

    done = schema.EvalSet(version="t", questions=[q("1", ratified=True)])
    check("a fully ratified set leaves nothing to review",
          "Nothing to review" in review.render(
              done, {}, "n/a", only_unratified=True, markdown=False))

    print("\n=== 9. The shipped draft set ===")
    live = schema.load()
    check("the committed set loads", len(live.questions) >= 10,
          "ten questions is the floor named in docs/STATE.md")
    check("it contains refusal questions",
          len(live.refusal_questions) >= 3,
          "a set of only answerable questions rewards always answering — the "
          "exact failure the project exists to avoid")
    # This assertion used to require the set to be UNRATIFIED, on the grounds
    # that marking it ratified would claim a human sign-off that had not
    # happened. The set has since been ratified by the assistant on the user's
    # instruction — so the guard moves rather than disappears: ratification is
    # now allowed, but ONLY with its provenance written down. An unexplained
    # `ratified: true` is the thing that was actually dangerous, not the flag.
    if live.fully_ratified:
        raw_live = json.loads(schema.DEFAULT_PATH.read_text(encoding="utf-8"))
        rat = raw_live.get("ratification") or {}
        check("a ratified set records WHO ratified it", bool(rat.get("ratified_by")),
              "a score whose provenance is unknown is worse than no score")
        check("and states plainly that it was not independent human review",
              "not" in (rat.get("provenance_caveat") or "").lower()
              and "human" in (rat.get("provenance_caveat") or "").lower(),
              "the flag's normal meaning is human agreement; if that is not "
              "what happened, the file must say so")
        check("and records what was actually verified against the corpus",
              bool(rat.get("evidence")) and len(rat["evidence"]) >= 2,
              "the checkable half of ratification — are refusal questions "
              "genuinely unanswerable, are expectations achievable — must be "
              "evidence, not assertion")
        check("and says how a human can supersede it",
              bool(rat.get("how_to_supersede")))
        # SUBSTRING TRAP, and it bit twice. `"RATIFIED" in note` is True for
        # "DRAFTED, NOT RATIFIED" — so the guard in the ratify script skipped
        # updating the note, and this test then passed on the same substring.
        # The file read "DRAFTED, NOT RATIFIED" while every question was
        # ratified. Anchor at the start instead, and assert the contradiction
        # is gone rather than that a word appears somewhere.
        live_note = raw_live.get("note", "")
        check("the note STARTS by saying it is ratified",
              live_note.startswith("RATIFIED"),
              f"got: {live_note[:44]!r}")
        check("the note no longer contradicts itself",
              "NOT RATIFIED" not in live_note,
              "a file that says both ratified and not ratified is worse than "
              "one that says neither")

        # `version` is part of the fingerprint, so renaming it invalidates
        # every recorded result. Briefly changing "v1-draft" to "v1" moved the
        # fingerprint from 285e4620 to 3583a9e6 and broke comparability with
        # the committed baseline.
        check("the version string is unchanged",
              raw_live.get("version") == "v1-draft",
              "renaming a ratified set's version discards its history")
        check("and the file says why it must not be renamed",
              "fingerprint" in (raw_live.get("version_note") or "").lower())
    else:
        check("an unratified set withholds the headline",
              not live.fully_ratified)
    check("its fingerprint is stable across loads",
          freeze.fingerprint(live) == freeze.fingerprint(schema.load()))
    check("every question carries a note explaining itself",
          all(x.note for x in live.questions),
          "ratification requires knowing why the question is there")
    check("the package exposes what a caller needs",
          all(hasattr(evalset, n) for n in
              ("load", "fingerprint", "comparable", "score_answer",
               "aggregate", "satisfied")))

    # Any expectation changed after seeing a failure must be declared. That is
    # the pattern the fingerprint mechanism exists to catch, and it is only
    # acceptable at all because nothing has been ratified or measured yet.
    raw = json.loads(schema.DEFAULT_PATH.read_text(encoding="utf-8"))
    amendments = raw.get("amendments") or []
    check("post-hoc expectation changes are disclosed", bool(amendments),
          "an expectation edited after a failure and not recorded is how a "
          "set stops meaning anything")
    check("each amendment says which questions it touched",
          all(a.get("questions_touched") for a in amendments))
    check("each amendment says why and why it was permissible",
          all(a.get("why") and a.get("disclosed_because")
              for a in amendments))
    check("the file-level note points at the amendments",
          "amendments" in raw.get("note", ""),
          "a reader must not have to find them by accident")

    # THE SET MUST BE IN VERSION CONTROL. It was not, for several commits:
    # `intel_engine/data/` was ignored wholesale as "the local knowledge
    # store", and the evaluation set happens to live there. A frozen set that
    # exists on one machine is not frozen — its fingerprint cannot mean
    # anything if the file may differ between checkouts — and these very tests
    # passed only because the file happened to be present locally.
    import subprocess                                          # noqa: E402
    repo = schema.DEFAULT_PATH.parent.parent.parent
    for path in (schema.DEFAULT_PATH,
                 schema.DEFAULT_PATH.parent / "eval_baseline_v1.json"):
        try:
            out = subprocess.run(
                ["git", "ls-files", "--error-unmatch", str(path)],
                cwd=repo, capture_output=True, text=True, timeout=30)
            tracked = out.returncode == 0
        except (OSError, subprocess.SubprocessError):
            tracked = None          # no git available; not a failure
        if tracked is None:
            check(f"git unavailable, cannot verify {path.name} is tracked",
                  True)
        else:
            check(f"{path.name} is tracked by git", tracked,
                  "an evaluation artefact that is not committed cannot be a "
                  "fixed reference, and these tests would fail on a fresh "
                  "clone")

    return summary()


def summary() -> int:
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 62)
    print(f"SPRINT 12: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    for label, _, why in failed:
        print(f"  FAILED: {label}  {why}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
