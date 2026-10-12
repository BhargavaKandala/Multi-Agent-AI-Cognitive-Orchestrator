"""What makes the set frozen: a content fingerprint.

"Frozen" as a convention is worthless. The way an evaluation set stops being
frozen is never malicious — someone reads a failure, decides the expected
answer was wrong, corrects it, and re-runs. The score improves, the comparison
is now meaningless, and nothing anywhere says so.

So a fingerprint is computed over the questions and their expectations, carried
in every result, and two results are comparable only if their fingerprints
match. `comparable()` returns the reason when they do not, because "these are
not comparable" is useless without "because the set changed".

Note what is NOT in the fingerprint: `ratified` and `note`. Signing off on a
question or annotating it does not change what is being asked, so it must not
invalidate existing results — otherwise the act of ratifying the set, which is
the whole point, would discard every measurement taken against it.
"""
from __future__ import annotations

import hashlib
import json

from .schema import EvalSet, Question


def _material(q: Question) -> dict:
    """Exactly the fields that define what the question asks and demands."""
    return {
        "qid": q.qid,
        "question": q.question,
        # Sorted: reordering a list of expectations does not change them, and a
        # fingerprint that moved when someone tidied the file would be noise.
        "expect_entities": sorted(e.strip().lower()
                                  for e in q.expect_entities),
        "expect_figures": sorted(float(f) for f in q.expect_figures),
        "expect_phrases": sorted(p.strip().lower()
                                 for p in q.expect_phrases),
        "must_refuse": q.must_refuse,
    }


def fingerprint(evalset: EvalSet) -> str:
    """A stable hash of what the set asks. Changes iff the questions change."""
    body = {
        "version": evalset.version,
        # Sorted by id so the file's line order is not part of the identity.
        "questions": sorted((_material(q) for q in evalset.questions),
                            key=lambda d: d["qid"]),
    }
    blob = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]


def comparable(result_a: dict, result_b: dict) -> tuple[bool, str]:
    """May these two results be compared? Returns (verdict, reason).

    The reason is returned even when the verdict is True, so a caller logging
    it records WHY a comparison was considered valid, not just that it was.
    """
    fa = result_a.get("evalset_fingerprint")
    fb = result_b.get("evalset_fingerprint")
    if not fa or not fb:
        return False, ("one or both results carry no evalset fingerprint, so "
                       "there is no evidence they were scored on the same "
                       "questions")
    if fa != fb:
        return False, (f"the evaluation set changed between these runs "
                       f"({fa} vs {fb}): any difference in score may be the "
                       "set rather than the system")
    # Identical questions are necessary but NOT sufficient. A run that failed
    # to ask one of them covers a smaller denominator, and its rate will differ
    # for that reason alone. Measured: 0.7143 over 14 against 0.7692 over 13,
    # which reads as an improvement and is a dropped question.
    ca = result_a.get("coverage_complete")
    cb = result_b.get("coverage_complete")
    if ca is False or cb is False:
        which = []
        for tag, res in (("first", result_a), ("second", result_b)):
            missing = res.get("questions_not_scored") or []
            if missing:
                which.append(f"{tag} is missing {', '.join(missing)}")
        return False, ("the evaluation set matches, but a run did not score "
                       "every question (" + "; ".join(which) + "), so the "
                       "rates are over different denominators")
    na, nb = result_a.get("questions"), result_b.get("questions")
    if na is not None and nb is not None and na != nb:
        return False, (f"same questions but a different number were scored "
                       f"({na} vs {nb}); the rates are not over the same "
                       "denominator")
    return True, f"same evaluation set ({fa}), same coverage"
