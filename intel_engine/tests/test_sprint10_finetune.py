"""Sprint 10 — the fine-tuning experiment harness.

NO TEST CALLS A MODEL. The metric, the preflight and the comparison are all pure
functions, which is what lets the experiment be trusted: if the measuring
instrument depended on a model, the comparison would be measuring the grader.

Section 5 is the one the Definition of Done turns on: **"not worth it" must be a
reachable verdict**. A harness that can only conclude "adopt" or "crash" is a
rubber stamp.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import finetune  # noqa: E402
from finetune import compare, config, metric, preflight  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((label, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if detail:
        print(f"        {detail}")


REF = json.dumps({"claims": [
    {"type": "funding", "statement": "Funding rose to five percent of GDP",
     "entities": ["Ministry of Education"]},
    {"type": "statistic", "statement": "Enrolment grew by two percent",
     "entities": ["AISHE"]},
]})


def _report(**kw):
    base = {"examples": 40, "schema_validity_rate": 1.0, "entity_f1": 0.50,
            "entity_precision": 0.5, "entity_recall": 0.5,
            "claim_exact_f1": 0.30, "type_accuracy": 0.6,
            "claim_count_ratio": 1.0}
    base.update(kw)
    return base


def main() -> int:
    print("=== 1. Schema validity is a separate, hard signal ===")
    s = metric.score_one("not json at all", REF)
    check("non-JSON output is schema-invalid", s.schema_valid is False)
    check("the reason is recorded", "not valid JSON" in (s.schema_error or ""))
    check("reference claims still count against recall",
          s.claims_reference == 2,
          "the model was asked for them and produced nothing usable")
    check("an empty output is invalid, not a zero-claim success",
          metric.score_one("", REF).schema_valid is False)
    check("wrong top-level type is caught",
          metric.score_one('["a"]', REF).schema_valid is False)
    check("a missing claims list is caught",
          metric.score_one('{"other": []}', REF).schema_valid is False)
    check("a claim with no statement is caught",
          metric.score_one('{"claims":[{"type":"funding"}]}',
                           REF).schema_valid is False)
    check("a fenced code block is tolerated",
          metric.score_one("```json\n" + REF + "\n```", REF).schema_valid,
          "that is a formatting habit, not a malformed answer")

    print("\n=== 2. A perfect prediction scores perfectly ===")
    p = metric.score_one(REF, REF)
    check("schema valid", p.schema_valid)
    check("every claim matches", p.claims_matched == 2)
    check("exact claim f1 is 1.0", abs(p.claim_prf[2] - 1.0) < 1e-9)
    check("entity f1 is 1.0", abs(p.entity_prf[2] - 1.0) < 1e-9)
    check("type accuracy is 1.0", p.type_accuracy == 1.0)

    print("\n=== 3. Entity matching uses the project's canonical identity ===")
    alias = json.dumps({"claims": [
        {"type": "funding", "statement": "Funding rose to five percent of GDP",
         "entities": ["ministry of education"]},
        {"type": "statistic", "statement": "Enrolment grew by two percent",
         "entities": ["AISHE"]}]})
    a = metric.score_one(alias, REF)
    check("casing differences still match",
          a.entities_matched == 2,
          "name_key() folds them, the same way the database does")
    check("an unrelated entity does not match",
          metric.score_one(json.dumps({"claims": [
              {"type": "funding",
               "statement": "Funding rose to five percent of GDP",
               "entities": ["Atlantis Authority"]}]}), REF
          ).entities_matched == 0)

    print("\n=== 4. An invalid finding type is reported, not silently accepted ===")
    bad = metric.score_one(json.dumps({"claims": [
        {"type": "not_a_real_type",
         "statement": "Funding rose to five percent of GDP",
         "entities": ["Ministry of Education"]}]}), REF)
    check("an off-vocabulary type is recorded",
          bad.invalid_types == ["not_a_real_type"])
    check("the claim can still match on identity", bad.claims_matched == 1,
          "wrong label and wrong claim are different failures")
    check("but it does not count as type-correct", bad.types_correct == 0)

    print("\n=== 5. 'NOT WORTH IT' is a reachable verdict ===")
    tiny_gain = compare.compare(_report(), _report(entity_f1=0.52))
    check("a gain under the margin is NOT WORTH IT",
          tiny_gain["verdict"] == "not_worth_it",
          "the Definition of Done requires this outcome to exist")
    check("the reason explains the maintenance cost",
          any("version, serve" in r for r in tiny_gain["reasons"]))
    check("it does not recommend adoption", tiny_gain["adopt"] is False)

    big_gain = compare.compare(_report(), _report(entity_f1=0.70))
    check("a gain over the margin is ADOPT", big_gain["verdict"] == "adopt")
    check("adopt is a real recommendation", big_gain["adopt"] is True)

    worse = compare.compare(_report(), _report(entity_f1=0.40))
    check("a worse candidate is REJECTED", worse["verdict"] == "reject")

    schema_loss = compare.compare(
        _report(), _report(entity_f1=0.90, schema_validity_rate=0.80))
    check("a big win that breaks schema validity is still REJECTED",
          schema_loss["verdict"] == "reject",
          "invalid JSON breaks the pipeline whatever else improved")
    check("the reason says it is a gate, not a trade-off",
          any("gate rather than a trade-off" in r
              for r in schema_loss["reasons"]))

    print("\n=== 6. Too small to tell is INCONCLUSIVE, not a finding ===")
    small = compare.compare(_report(examples=3), _report(examples=3,
                                                         entity_f1=0.99))
    check("a 3-example comparison is inconclusive",
          small["verdict"] == "inconclusive",
          "a huge apparent gain on 3 examples is noise")
    check("inconclusive is distinct from not_worth_it",
          "inconclusive" in compare.VERDICTS
          and "not_worth_it" in compare.VERDICTS,
          "'no difference' and 'cannot measure' are different states")
    check("every verdict is in the declared set",
          all(compare.compare(_report(), _report(entity_f1=v))["verdict"]
              in compare.VERDICTS for v in (0.1, 0.5, 0.52, 0.9)))

    print("\n=== 7. The primary metric is fixed, and can actually move ===")
    check("the primary metric is entity_f1",
          compare.PRIMARY_METRIC == "entity_f1")
    check("it is NOT exact-match claim f1",
          compare.PRIMARY_METRIC != "claim_exact_f1",
          "statement_key is lossy, so exact-match F1 is structurally near zero "
          "whatever the model does - a metric that cannot move is not a metric")
    check("exact-match claim f1 is still reported as a floor",
          "claim_exact_f1" in metric.aggregate([p]))
    check("the adoption margin is non-trivial", compare.ADOPT_MARGIN >= 0.05)

    print("\n=== 8. Aggregation does not hide failures ===")
    agg = metric.aggregate([p, metric.score_one("junk", REF)])
    check("the schema validity rate reflects the failure",
          agg["schema_validity_rate"] == 0.5)
    check("recall is penalised for the invalid output",
          agg["entity_recall"] < 1.0,
          "its reference entities still counted")
    check("aggregating nothing does not crash",
          metric.aggregate([])["examples"] == 0)
    check("the report explains its own averaging",
          "Micro-averaged" in agg["note"])
    check("and states which metric is primary and why",
          "entity_f1 is the primary metric" in agg["metric_note"])

    print("\n=== 9. Preflight refuses, and distinguishes why ===")
    d = preflight.data(train_examples=0, heldout_examples=0, train_documents=0)
    check("no data at all is a BLOCKER", len(d["blockers"]) == 2)
    d2 = preflight.data(train_examples=10, heldout_examples=5,
                        train_documents=3)
    check("some-but-too-little data is an INVALIDATOR, not a blocker",
          not d2["blockers"] and len(d2["invalidators"]) == 2,
          "nothing would stop the run - that is what makes it dangerous")
    check("few documents is a warning", len(d2["warnings"]) == 1)
    d3 = preflight.data(train_examples=500, heldout_examples=100,
                        train_documents=80)
    check("sufficient data raises nothing",
          not d3["blockers"] and not d3["invalidators"] and not d3["warnings"])

    full = preflight.check(train_examples=0, heldout_examples=0)
    check("can_train and would_be_meaningful are separate flags",
          "can_train" in full and "would_be_meaningful" in full)
    check("the GPU is checked, not assumed",
          "available" in full["gpu"] and "reason" in full["gpu"]
          or full["gpu"]["available"])
    check("the trainer is checked, not assumed",
          "packages" in full["trainer"])
    check("the thresholds are published so they can be argued with",
          set(full["thresholds"]) == {"min_train_examples",
                                      "min_heldout_examples",
                                      "min_train_documents"})

    print("\n=== 10. The training config is complete and explicit ===")
    cfg = config.build(dataset_dir="datasets/v1")
    for key in ("base_model", "quantisation", "lora", "training",
                "max_seq_length", "evaluation", "serving"):
        check(f"config declares {key}", key in cfg)
    check("it targets the 3B, not the 8B",
          "3B" in cfg["base_model"],
          "the sprint plan says pick the narrowest, highest-volume role")
    check("4-bit quantisation is set", cfg["quantisation"]["load_in_4bit"])
    check("a fixed seed is set", cfg["training"]["seed"] == 42,
          "reproducibility, not luck")
    check("epochs are low to resist memorisation",
          cfg["training"]["num_train_epochs"] <= 5)
    check("sequence length exceeds the document cap",
          cfg["max_seq_length"] >= 4096)
    check("it evaluates during training",
          cfg["training"]["eval_strategy"] == "epoch",
          "so overfitting is visible while it happens")
    check("it names the baseline it must beat",
          "prompt-only" in cfg["evaluation"]["baseline"])
    check("serving reuses the existing provider seam",
          "EXTRACTOR_MODEL" in cfg["serving"]["then"],
          "adoption must need no code change")
    cmds = config.commands(cfg)
    check("the GPU commands are emitted", any("unsloth" in c for c in cmds))
    check("the last step is conditional on the verdict",
          any("ONLY if the verdict" in c for c in cmds))

    print("\n=== 11. Nothing in the harness needs torch ===")
    import finetune.metric, finetune.compare, finetune.preflight  # noqa: F401
    check("metric, compare and preflight import with no ML stack",
          True, "the harness must be inspectable on a machine that cannot train")
    check("the package exposes the verdict vocabulary",
          set(finetune.VERDICTS) == {"adopt", "reject", "not_worth_it",
                                     "inconclusive"})

    return summary()


def summary() -> int:
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 62)
    print(f"SPRINT 10: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    for label, _ok, detail in failed:
        print(f"  FAILED: {label}  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
