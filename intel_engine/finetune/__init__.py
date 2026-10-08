"""Sprint 10 — the fine-tuning experiment harness.

The objective is to TEST, not assume, whether a fine-tuned small model beats the
prompt-engineered one at the extraction task. The harness is built so that the
answer can be "no" and still be a result.

    metric.py     score an extraction against a reference  -- NO MODEL
    preflight.py  can this run, and would it mean anything? -- says no when not
    baseline.py   measure the current prompt-only model    -- RUNS TODAY
    compare.py    verdict, including "not worth it"        -- NO MODEL
    config.py     the QLoRA config for the rented GPU
    run.py        the CLI

Nothing here imports torch. The harness has to be inspectable on a machine that
cannot train, which is the machine it was written on.

The baseline is the half that runs now, and the half that must come first: a
baseline measured after seeing the candidate's score is not a comparison.
"""
from .compare import ADOPT_MARGIN, PRIMARY_METRIC, VERDICTS  # noqa: F401
from .metric import ExtractionScore, aggregate, score_one  # noqa: F401
from .preflight import check  # noqa: F401

__all__ = ["score_one", "aggregate", "ExtractionScore", "check",
           "PRIMARY_METRIC", "ADOPT_MARGIN", "VERDICTS"]
