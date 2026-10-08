"""Build a versioned training dataset from the project's own output.

    venv\\Scripts\\python.exe -m dataset.build --dry-run
    venv\\Scripts\\python.exe -m dataset.build --label v1

Writes JSONL plus a dataset card, and records the export in `dataset_versions`
so it is reproducible: the quality floor that was applied, the counts that
cleared it, and a content hash are all stored with the version.

JSONL via the standard library. The `datasets` library is optional in the sprint
plan and is deliberately not adopted — it pulls pyarrow, which is exactly the
kind of large compiled dependency Smart App Control has already blocked
mid-session on this machine. JSONL is the interchange format anyway.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import storage as store

from . import card, export, quality, split as splitter

OUT_DIR = Path(__file__).resolve().parents[2] / "datasets"


def _hash(examples: list[dict]) -> str:
    h = hashlib.sha256()
    for ex in examples:
        h.update(json.dumps(
            {k: ex[k] for k in ("task", "instruction", "input", "output")},
            sort_keys=True, ensure_ascii=False).encode("utf-8"))
    return h.hexdigest()


def build(label: str | None = None) -> dict:
    """Assemble, filter, dedupe and split. No files written."""
    extractions, ex_stats = export.extraction_examples()
    answers, an_stats = export.answer_examples()

    rejected: dict[str, int] = {}
    for src in (ex_stats["rejected"], an_stats["rejected"]):
        for k, v in src.items():
            rejected[k] = rejected.get(k, 0) + v

    examples = extractions + answers
    examples, dupes = splitter.dedupe(examples)
    if dupes:
        rejected["duplicate"] = rejected.get("duplicate", 0) + dupes

    sp = splitter.split(examples)

    by_task: dict[str, int] = {}
    for ex in examples:
        by_task[ex["task"]] = by_task.get(ex["task"], 0) + 1

    return {
        "label": label or datetime.now(timezone.utc).strftime("v%Y%m%d-%H%M"),
        "criteria": quality.criteria(),
        "examples": len(examples),
        "by_task": by_task,
        "documents": sp["documents"],
        "candidates": ex_stats["candidates"] + an_stats["candidates"],
        "rejected": rejected,
        "rejected_total": sum(rejected.values()),
        "duplicates_removed": dupes,
        "split": sp,
        "content_hash": _hash(examples),
        "all_examples": examples,
    }


def write(report: dict) -> dict:
    """Write JSONL + card, and record the version. Returns the paths."""
    out = OUT_DIR / report["label"]
    out.mkdir(parents=True, exist_ok=True)
    sp = report["split"]
    written: dict[str, str] = {}

    def dump(name: str, rows: list[dict]) -> None:
        path = out / name
        with path.open("w", encoding="utf-8") as fh:
            for ex in rows:
                fh.write(json.dumps(ex, ensure_ascii=False) + "\n")
        written[name] = str(path)

    if sp["usable"]:
        dump("train.jsonl", sp["train"])
        dump("validation.jsonl", sp["validation"])
    else:
        # One pool, named so nobody mistakes it for a training split.
        dump("examples-unsplit.jsonl", sp["train"])

    (out / "dataset_card.md").write_text(card.render(report), encoding="utf-8")
    written["dataset_card.md"] = str(out / "dataset_card.md")

    try:
        report["dataset_version_id"] = store.save_dataset_version(
            label=report["label"], criteria=report["criteria"],
            examples_total=report["examples"],
            examples_train=len(sp["train"]),
            examples_validation=len(sp["validation"]),
            documents=report["documents"], candidates=report["candidates"],
            rejected=report["rejected"],
            duplicates_removed=report["duplicates_removed"],
            split_usable=sp["usable"], split_reasons=sp["reasons"],
            content_hash=report["content_hash"])
    except Exception as exc:                                   # noqa: BLE001
        print(f"  warning: version not recorded ({exc})", file=sys.stderr)

    report["files"] = written
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--label", default=None, help="name for this export")
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would be written, write nothing")
    args = ap.parse_args(argv)

    report = build(args.label)
    sp = report["split"]

    print(f"label        : {report['label']}")
    print(f"candidates   : {report['candidates']}")
    print(f"accepted     : {report['examples']}  {report['by_task']}")
    print(f"rejected     : {report['rejected_total']}  {report['rejected']}")
    print(f"duplicates   : {report['duplicates_removed']}")
    print(f"documents    : {report['documents']}")
    print(f"content hash : {report['content_hash'][:16]}...")
    print()

    if sp["usable"]:
        print(f"split        : {len(sp['train'])} train / "
              f"{len(sp['validation'])} validation")
        print(f"leakage      : {'FAILED' if sp['leakage'] else 'passed'} "
              f"(no document on both sides)")
    else:
        print("split        : REFUSED")
        for r in sp["reasons"]:
            print(f"               - {r}")
        print("               examples written as one unsplit pool")

    if args.dry_run:
        print("\n(dry run — nothing written)")
        return 0

    report = write(report)
    print()
    for name, path in report["files"].items():
        print(f"  wrote {name:<26} {path}")
    if "dataset_version_id" in report:
        print(f"  recorded as dataset_version {report['dataset_version_id']}")

    print()
    print("Read the dataset card before using any of this. It states what the")
    print("data is NOT fit for, which at this size is the important part.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
