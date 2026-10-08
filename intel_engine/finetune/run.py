"""The fine-tuning experiment harness.

    python -m finetune.run preflight                  # can this run? should it?
    python -m finetune.run baseline --dataset v1      # measure the current model
    python -m finetune.run config   --dataset v1      # emit the QLoRA config
    python -m finetune.run compare  --candidate X     # verdict

`preflight` is the one to run first, and on this machine it will say no. That is
the harness working: a fine-tune on insufficient data does not fail loudly, it
produces a model and a number and a false conclusion.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import baseline, compare, config, preflight

ROOT = Path(__file__).resolve().parents[2]
DATASETS = ROOT / "datasets"
RESULTS = ROOT / "datasets" / "_experiments"


def _dataset_paths(label: str) -> dict:
    d = DATASETS / label
    return {
        "dir": d,
        "train": d / "train.jsonl",
        "validation": d / "validation.jsonl",
        "unsplit": d / "examples-unsplit.jsonl",
    }


def _counts(label: str) -> dict:
    p = _dataset_paths(label)
    def n(path):
        if not path.exists():
            return 0, 0
        rows = [json.loads(l) for l in
                path.read_text(encoding="utf-8").splitlines() if l.strip()]
        rows = [r for r in rows if r.get("task") == "extraction"]
        docs = {r.get("document_id") for r in rows if r.get("document_id")}
        return len(rows), len(docs)

    train_n, train_d = n(p["train"])
    val_n, _ = n(p["validation"])
    if not train_n and p["unsplit"].exists():
        # The export refused to split. Report it as unsplit rather than
        # silently treating the whole pool as training data, which would make
        # the held-out count zero without saying why.
        pool_n, pool_d = n(p["unsplit"])
        return {"train_examples": 0, "heldout_examples": 0,
                "train_documents": pool_d, "unsplit_pool": pool_n,
                "split_refused": True}
    return {"train_examples": train_n, "heldout_examples": val_n,
            "train_documents": train_d, "unsplit_pool": 0,
            "split_refused": False}


def cmd_preflight(args) -> int:
    c = _counts(args.dataset)
    report = preflight.check(train_examples=c["train_examples"],
                             heldout_examples=c["heldout_examples"],
                             train_documents=c["train_documents"])
    report["dataset"] = {"label": args.dataset, **c}

    print(f"dataset            : {args.dataset}")
    if c["split_refused"]:
        print(f"                     unsplit pool of {c['unsplit_pool']} "
              f"examples - the export refused to split")
    else:
        print(f"                     {c['train_examples']} train / "
              f"{c['heldout_examples']} held out, "
              f"{c['train_documents']} documents")
    g = report["gpu"]
    print(f"training GPU       : "
          f"{'yes - ' + str(g.get('devices')) if g['available'] else 'NO - ' + g['reason']}")
    t = report["trainer"]
    print(f"QLoRA trainer      : "
          f"{'present' if t['available'] else 'not installed'}")
    print()
    print(f"CAN TRAIN          : {report['can_train']}")
    print(f"WOULD BE MEANINGFUL: {report['would_be_meaningful']}")

    for label, items in (("BLOCKER", report["blockers"]),
                         ("INVALIDATOR", report["invalidators"]),
                         ("warning", report["warnings"])):
        for item in items:
            print(f"  {label:<12} {item}")

    if report["blockers"] and not report["invalidators"]:
        print()
        print("Blocked but not invalidated: with enough data this experiment")
        print("would be worth running on rented hardware.")
    elif report["invalidators"]:
        print()
        print("An invalidator is the dangerous case: nothing would stop the run.")
        print("It would finish, print a number, and that number would be noise.")

    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / "preflight.json"
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"\nwrote {out}")
    return 0


def cmd_baseline(args) -> int:
    p = _dataset_paths(args.dataset)
    src = p["validation"] if p["validation"].exists() else p["unsplit"]
    if not src.exists():
        print(f"No examples found in {p['dir']}. Run "
              f"`python -m dataset.build` first.", file=sys.stderr)
        return 2

    examples = baseline.load_examples(src)
    if not examples:
        print(f"No extraction examples in {src}.", file=sys.stderr)
        return 2

    if src == p["unsplit"]:
        print("NOTE: measuring on the unsplit pool, because the export refused")
        print("      to split. This is the baseline on data the model has never")
        print("      been trained on (nothing has been trained), so it is a")
        print("      valid baseline - but it is NOT a held-out set in the sense")
        print("      a trained candidate would need.")
        print()

    print(f"measuring the prompt-only baseline on {len(examples)} example(s)")
    print(f"source: {src.name}  |  mode: {args.mode}")
    print()

    def progress(i, total, s):
        ok = "ok " if s.schema_valid else "BAD"
        _p, _r, ef = s.entity_prf
        print(f"  [{i}/{total}] schema={ok} entity_f1={ef:.3f} "
              f"claims={s.claims_predicted}/{s.claims_reference}", flush=True)

    report = baseline.run(examples, limit=args.limit,
                          mode=args.mode, on_progress=progress)

    print()
    for key in ("schema_validity_rate", "entity_precision", "entity_recall",
                "entity_f1", "type_accuracy", "claim_exact_f1",
                "claim_count_ratio"):
        print(f"  {key:<24} {report[key]}")
    print(f"  {'mean seconds/example':<24} {report['mean_s_per_example']}")

    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"baseline-{args.dataset}.json"
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"\nwrote {out}")
    print("\nThis is the number a fine-tune has to beat. Measuring it FIRST is")
    print("the point: a baseline taken after seeing the candidate's score is")
    print("not a comparison.")
    return 0


def cmd_config(args) -> int:
    p = _dataset_paths(args.dataset)
    cfg = config.build(dataset_dir=str(p["dir"]))
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = config.write(cfg, RESULTS / "finetune_config.json")
    print(f"wrote {path}\n")
    print("\n".join(config.commands(cfg)))
    return 0


def cmd_compare(args) -> int:
    base_path = RESULTS / f"baseline-{args.dataset}.json"
    cand_path = Path(args.candidate_report) if args.candidate_report else (
        RESULTS / f"candidate-{args.candidate}.json")
    if not base_path.exists():
        print(f"No baseline at {base_path}. Run "
              f"`python -m finetune.run baseline` first - there is nothing to "
              f"compare against.", file=sys.stderr)
        return 2
    if not cand_path.exists():
        print(f"No candidate report at {cand_path}.", file=sys.stderr)
        return 2

    b = json.loads(base_path.read_text(encoding="utf-8"))
    c = json.loads(cand_path.read_text(encoding="utf-8"))
    result = compare.compare(b, c)

    print(compare.render(result))
    out = RESULTS / "comparison.md"
    out.write_text(compare.render(result), encoding="utf-8")
    (RESULTS / "comparison.json").write_text(
        json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(f"wrote {out}")
    return 0 if result["verdict"] != "inconclusive" else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name, fn in (("preflight", cmd_preflight), ("baseline", cmd_baseline),
                     ("config", cmd_config), ("compare", cmd_compare)):
        s = sub.add_parser(name)
        s.add_argument("--dataset", default="v1")
        s.set_defaults(fn=fn)
        if name == "baseline":
            s.add_argument("--limit", type=int, default=None)
            s.add_argument("--mode", choices=("constrained", "raw"),
                           default="constrained",
                           help="constrained = the production path "
                                "(use this); raw = free-form, a "
                                "different question entirely")
        if name == "compare":
            s.add_argument("--candidate", default="extractor-ft")
            s.add_argument("--candidate-report", default=None)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
