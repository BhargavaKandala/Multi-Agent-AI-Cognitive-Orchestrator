"""The frozen evaluation set — the prerequisite every other measurement needs.

WHY THIS EXISTS

`docs/STATE.md` has named a frozen evaluation set as the blocking prerequisite
for several sprints, and two finished features proved the point this week:
semantic corroboration could not be calibrated into usefulness, and the
fine-tuning harness cannot report an improvement, because in both cases there
was nothing to compare against. Without a fixed set of questions with agreed
answers, "this change made it better" is an opinion.

WHAT MAKES IT FROZEN

Not a promise. A content hash. `freeze.fingerprint()` hashes the questions and
their expected answers, and two results are comparable ONLY if the fingerprint
matches. A set that can be edited between runs measures nothing, and the usual
way that happens is innocent: someone corrects an expected answer after seeing
a failure, and the comparison quietly becomes meaningless.

WHAT RATIFICATION MEANS, AND WHY SCORES ARE WITHHELD WITHOUT IT

The questions here were drafted from the corpus; their expected answers are
PROPOSED, not agreed. Scoring against a proposed answer measures agreement with
whoever drafted it. So every question carries `ratified: false` until a human
reads it and signs it off, and the runner refuses to emit a headline score
while any question in the set is unratified. It will still show per-question
detail — that is what makes ratification possible — but it will not produce the
number that a decision would rest on.

NO MODEL SCORES ANYTHING HERE. Expected entities, figures and refusals are
checked arithmetically, for the same reason the rest of the project keeps
judgement deterministic: a model grading its own output is not a measurement.
"""
from .schema import (EXPECTED_KINDS, Question, EvalSet,  # noqa: F401
                     load, DEFAULT_PATH)
from .freeze import fingerprint, comparable  # noqa: F401
from .score import (QuestionResult, score_answer,  # noqa: F401
                    aggregate, satisfied)
