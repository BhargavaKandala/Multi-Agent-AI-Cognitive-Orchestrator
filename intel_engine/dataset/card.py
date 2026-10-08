"""The dataset card.

A dataset without a card is a pile of JSONL that someone will eventually train
on while guessing what it contains. The card states what the data is, where it
came from, what was excluded and why, and — most importantly — **what it is not
fit for**.

That last section is the one that matters. Every number here is small, and a
card that reported only the counts would let a reader assume the data is
adequate. Saying plainly that it is not is the difference between a dataset and
a trap.
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import quality


def render(report: dict) -> str:
    """Build the card as Markdown from an export report."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    sp = report["split"]
    c = report["criteria"]
    by_task = report["by_task"]

    lines = [
        f"# Dataset card — `{report['label']}`",
        "",
        f"*Generated {now} from the project's own accumulated output.*",
        "",
        "## What this is",
        "",
        "Training examples built from research this system actually performed.",
        "Every example carries provenance back to the database row it came",
        "from — an example that cannot be traced is not training data for this",
        "project, it is an unsourced assertion.",
        "",
        "Two tasks:",
        "",
        "| Task | Examples | What it teaches |",
        "|---|---|---|",
        f"| `extraction` | {by_task.get('extraction', 0)} | document text → structured claims |",
        f"| `grounded_answer` | {by_task.get('grounded_answer', 0)} | question + passages → cited answer |",
        "",
        "## Size",
        "",
        "| | |",
        "|---|---|",
        f"| Examples | **{report['examples']}** |",
        f"| Distinct source documents | **{report['documents']}** |",
        f"| Candidates considered | {report['candidates']} |",
        f"| Rejected by the quality floor | {report['rejected_total']} |",
        f"| Exact duplicates removed | {report['duplicates_removed']} |",
        "",
        "## The quality floor",
        "",
        "Declared, not implied. Every threshold with its reason:",
        "",
        "| Rule | Value | Why |",
        "|---|---|---|",
        f"| Minimum document length | {c['min_document_chars']} chars | "
        "shorter documents were fetched but not really read; training on them "
        "teaches confident structure from no evidence |",
        f"| Minimum claims per document | {c['min_findings_per_document']} | "
        "nothing to learn the mapping from otherwise |",
        f"| Minimum answer score | {c['min_composite']} | "
        "requires every citation to resolve and essentially every assertion to "
        "carry one |",
        f"| Must have passed verification | {c['require_passed']} | "
        "a run can score well and still carry a fixable defect |",
        "",
        "### What was rejected",
        "",
    ]

    if report["rejected"]:
        lines += ["| Reason | Count |", "|---|---|"]
        for reason, n in sorted(report["rejected"].items(),
                                key=lambda kv: -kv[1]):
            lines.append(f"| `{reason}` | {n} |")
    else:
        lines.append("Nothing was rejected.")

    lines += [
        "",
        "## Train / validation split",
        "",
    ]

    if sp["usable"]:
        lines += [
            f"Split **by document**, never by example — several examples can "
            f"derive from one document, and splitting at the example level puts "
            f"the same source text on both sides.",
            "",
            f"- Train: {len(sp['train'])} examples from "
            f"{sp['train_documents']} documents",
            f"- Validation: {len(sp['validation'])} examples from "
            f"{sp['validation_documents']} documents",
            f"- **Leakage check: "
            f"{'FAILED' if sp['leakage'] else 'passed'}** — no document appears "
            f"on both sides",
            f"- Assignment is a stable hash (salt `{sp.get('salt')}`), so "
            f"re-exporting the same corpus reproduces the same split",
        ]
    else:
        lines += [
            "**There is no split, and that is deliberate.**",
            "",
        ]
        for reason in sp["reasons"]:
            lines.append(f"- {reason}")
        lines += [
            "",
            "The examples are written as a single unsplit pool. They are fine "
            "as examples; it is the *split* that this corpus cannot support. "
            "Producing a split anyway and labelling it a dataset is how a "
            "worthless benchmark gets taken seriously.",
        ]

    lines += [
        "",
        "## What this is NOT fit for",
        "",
        "Stated plainly, because every number above is small and a card that "
        "listed only counts would invite the wrong conclusion.",
        "",
        f"- **Not fit for fine-tuning.** {report['examples']} examples from "
        f"{report['documents']} documents is orders of magnitude below what "
        "would move a model's behaviour. A fine-tune on this would measure "
        "noise.",
        "- **Not fit for benchmarking.** With no usable validation split, there "
        "is nothing held out to score against."
        if not sp["usable"] else
        "- **Not yet fit for benchmarking.** The validation set is small enough "
        "that a few examples dominate any score.",
        "- **Not a measure of truth.** Examples were selected for being "
        "well-*sourced*, which is what the quality floor measures. A "
        "confidently wrong claim with a real citation passes it.",
        "- **Not independent.** Many examples trace back to the same few "
        "sources, so the data reflects those sources' style and coverage as "
        "much as the domain.",
        "",
        "## What would make it usable",
        "",
        "1. **More documents.** This is the whole constraint. The pipeline "
        "works; the archive is thin.",
        "2. **Longer documents.** Only the first 2,000 characters of each "
        "document are stored, so even a good source yields one short example.",
        "3. **More scored runs.** Grounded-answer examples come only from runs "
        "that cleared the floor, and there have been few runs.",
        "",
        "## Reproducing this export",
        "",
        "```bash",
        "venv\\Scripts\\python.exe -m dataset.build",
        "```",
        "",
        f"Content hash: `{report['content_hash']}`",
        "",
        "Two exports with the same hash are the same data, whatever their "
        "labels say. The quality floor is stored with the version record, so a "
        "change to the floor shows up in the history rather than as an "
        "unexplained change in the counts.",
        "",
    ]
    return "\n".join(lines) + "\n"
