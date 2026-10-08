"""Can this experiment be run at all, and would its result mean anything?

**This module's job is to say no.** A fine-tuning run that proceeds on
insufficient data does not fail — it produces a model, a number, and a false
conclusion, which is far worse than refusing. So every precondition is checked
first and reported with what is actually missing.

Three categories, and they are different:

  **blockers**     the experiment cannot run (no GPU, no training data)
  **invalidators** it could run, but the result would not mean anything
                   (too few held-out examples to distinguish a win from noise)
  **warnings**     it can run and the result stands, with a caveat

An invalidator is the dangerous one, because nothing stops you. The run would
complete, print a number, and that number would be noise wearing a decimal
point.
"""
from __future__ import annotations

import shutil
import subprocess

# Below this many held-out examples, a difference between two models cannot be
# distinguished from sampling noise. The figure is a floor rather than a
# statistical guarantee: with 30 examples a 10-point F1 gap is suggestive, and
# below that almost any gap is luck. Stated here so it can be argued with.
MIN_HELDOUT_EXAMPLES = 30

# QLoRA on a 3B needs a few hundred examples before it changes behaviour rather
# than memorising. Under this, the honest expectation is no measurable effect.
MIN_TRAIN_EXAMPLES = 200

# Distinct source documents in training. Examples from few documents teach those
# documents' phrasing, not the task.
MIN_TRAIN_DOCUMENTS = 50


def gpu() -> dict:
    """Is there a usable training GPU? Checked, not assumed.

    This machine's situation is specific and documented: the CUDA runner reports
    an invalid kernel image for the installed card, which is why every model in
    this project is CPU-pinned. Training on CPU is not a slower option — for
    QLoRA it is not an option.
    """
    nvidia = shutil.which("nvidia-smi")
    if not nvidia:
        return {"available": False,
                "reason": "nvidia-smi not found; no NVIDIA driver on PATH"}
    try:
        out = subprocess.run([nvidia, "--query-gpu=name,memory.total",
                              "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=20)
    except Exception as exc:                                   # noqa: BLE001
        return {"available": False, "reason": f"nvidia-smi failed: {exc}"}
    if out.returncode != 0:
        return {"available": False,
                "reason": f"nvidia-smi exited {out.returncode}: "
                          f"{(out.stderr or '').strip()[:120]}"}
    cards = [ln.strip() for ln in (out.stdout or "").splitlines() if ln.strip()]
    if not cards:
        return {"available": False, "reason": "nvidia-smi reported no devices"}
    return {"available": True, "devices": cards,
            "note": ("A card being present does not mean training works here — "
                     "this machine's CUDA runner reports an invalid kernel "
                     "image, which is why inference is CPU-pinned.")}


def trainer() -> dict:
    """Is a QLoRA trainer installed?

    Deliberately NOT added to requirements.txt. Unsloth and Axolotl pull torch,
    bitsandbytes and a large compiled tree — exactly the dependency class Smart
    App Control has already revoked mid-session on this machine, and training is
    specified to happen offline on a rented GPU anyway. The harness checks for
    them rather than assuming them.
    """
    found = {}
    for name in ("torch", "transformers", "peft", "trl", "unsloth", "axolotl"):
        try:
            __import__(name)
            found[name] = True
        except Exception:                                      # noqa: BLE001
            found[name] = False
    return {
        "available": found.get("torch", False) and (
            found.get("peft", False) or found.get("unsloth", False)),
        "packages": found,
        "note": ("Not in requirements.txt on purpose: a large compiled tree on "
                 "a machine where Smart App Control has already blocked one. "
                 "Training is offline on rented hardware by design."),
    }


def data(train_examples: int, heldout_examples: int,
         train_documents: int) -> dict:
    """Is there enough data for the result to mean anything?"""
    blockers, invalidators, warnings = [], [], []

    if train_examples == 0:
        blockers.append("no training examples at all")
    elif train_examples < MIN_TRAIN_EXAMPLES:
        invalidators.append(
            f"{train_examples} training examples, floor {MIN_TRAIN_EXAMPLES} — "
            "QLoRA on this little memorises rather than learns, so any "
            "'improvement' would be recall of the training set")

    if heldout_examples == 0:
        blockers.append("no held-out examples, so nothing to evaluate against")
    elif heldout_examples < MIN_HELDOUT_EXAMPLES:
        invalidators.append(
            f"{heldout_examples} held-out examples, floor "
            f"{MIN_HELDOUT_EXAMPLES} — a difference this few examples apart "
            "cannot be told from sampling noise")

    if 0 < train_documents < MIN_TRAIN_DOCUMENTS:
        warnings.append(
            f"only {train_documents} distinct source documents in training; "
            "the model may learn those documents' phrasing rather than the task")

    return {"blockers": blockers, "invalidators": invalidators,
            "warnings": warnings,
            "counts": {"train_examples": train_examples,
                       "heldout_examples": heldout_examples,
                       "train_documents": train_documents}}


def check(*, train_examples: int = 0, heldout_examples: int = 0,
          train_documents: int = 0) -> dict:
    """The full preflight. `can_train` and `would_be_meaningful` are separate."""
    g, t = gpu(), trainer()
    d = data(train_examples, heldout_examples, train_documents)

    blockers = list(d["blockers"])
    if not g["available"]:
        blockers.append(f"no usable training GPU: {g['reason']}")
    if not t["available"]:
        blockers.append("no QLoRA trainer installed (torch + peft, or unsloth)")

    return {
        "can_train": not blockers,
        # The distinction that matters: a run can be possible and still
        # worthless, and nothing in the tooling would stop it.
        "would_be_meaningful": not blockers and not d["invalidators"],
        "blockers": blockers,
        "invalidators": d["invalidators"],
        "warnings": d["warnings"],
        "gpu": g,
        "trainer": t,
        "data": d["counts"],
        "thresholds": {
            "min_train_examples": MIN_TRAIN_EXAMPLES,
            "min_heldout_examples": MIN_HELDOUT_EXAMPLES,
            "min_train_documents": MIN_TRAIN_DOCUMENTS,
        },
    }
