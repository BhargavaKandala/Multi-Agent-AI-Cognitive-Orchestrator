"""The QLoRA training configuration, emitted for the rented GPU.

Training happens **offline on rented hardware**, by design — so this module's
job is not to train but to emit a config that is complete, explicit, and
reproducible, plus the exact commands to run with it.

Every value has a reason beside it. A training config full of unexplained
numbers is a config nobody can safely change, and the first thing anyone will
want to do is change it.

Nothing here imports torch. The harness must be inspectable on a machine that
cannot train, which is the machine it was written on.
"""
from __future__ import annotations

import json
from pathlib import Path

# The base model. Deliberately the 3B rather than the 8B: the sprint plan says
# pick "the narrowest, highest-volume, most repetitive role", which is the
# extraction task, and the 3B is what serves it today. It is also the model the
# 8B lost to when the two were measured head to head.
BASE_MODEL = "meta-llama/Llama-3.2-3B-Instruct"

# QLoRA in 4-bit. The point is to fit a 3B plus optimiser state on one rented
# L4 or A100 rather than to squeeze the last fraction of quality out of a full
# fine-tune, which this experiment does not need in order to answer its
# question.
QUANTISATION = {
    "load_in_4bit": True,
    "bnb_4bit_compute_dtype": "bfloat16",
    "bnb_4bit_quant_type": "nf4",
    "bnb_4bit_use_double_quant": True,
}

LORA = {
    # 16 is a middle setting. Higher ranks can fit more, and on a few hundred
    # examples the extra capacity goes into memorising rather than learning.
    "r": 16,
    "lora_alpha": 32,
    "lora_dropout": 0.05,
    "bias": "none",
    "task_type": "CAUSAL_LM",
    # Attention and MLP projections. Omitting the MLP ones trains faster and
    # measurably less well on structured-output tasks.
    "target_modules": ["q_proj", "k_proj", "v_proj", "o_proj",
                       "gate_proj", "up_proj", "down_proj"],
}

TRAINING = {
    # Low epochs on purpose. With a few hundred examples, more passes produce
    # memorisation, and memorisation shows up as a flattering score on anything
    # resembling the training set.
    "num_train_epochs": 3,
    "per_device_train_batch_size": 2,
    "gradient_accumulation_steps": 8,       # effective batch 16
    "learning_rate": 2e-4,                  # standard for LoRA; 10x full-FT
    "lr_scheduler_type": "cosine",
    "warmup_ratio": 0.03,
    "weight_decay": 0.01,
    "max_grad_norm": 0.3,
    "optim": "paged_adamw_8bit",
    "bf16": True,
    "logging_steps": 5,
    # Evaluate against the held-out split during training, so a run that starts
    # overfitting is visible while it happens rather than afterwards.
    "eval_strategy": "epoch",
    "save_strategy": "epoch",
    "load_best_model_at_end": True,
    "metric_for_best_model": "eval_loss",
    "seed": 42,                             # reproducibility, not luck
}

# Must comfortably exceed the longest training example. A document truncated
# mid-way teaches the model to emit claims for text it cannot see.
MAX_SEQ_LENGTH = 4096


def build(*, dataset_dir: str, output_dir: str = "out/extractor-qlora",
          base_model: str = BASE_MODEL) -> dict:
    """The complete config, as data."""
    return {
        "experiment": "extraction-task-qlora",
        "task": "extraction",
        "why_this_task": ("the narrowest, highest-volume, most repetitive role "
                          "in the system - the sprint plan names it explicitly"),
        "base_model": base_model,
        "dataset_dir": dataset_dir,
        "output_dir": output_dir,
        "max_seq_length": MAX_SEQ_LENGTH,
        "quantisation": QUANTISATION,
        "lora": LORA,
        "training": TRAINING,
        "serving": {
            "export": "GGUF",
            "then": ("ollama create extractor-ft -f Modelfile, then point "
                     "EXTRACTOR_MODEL at it - the same seam every current model "
                     "uses, so adoption needs no code change"),
        },
        "evaluation": {
            "metric": "finetune/metric.py (no model involved)",
            "baseline": "the current prompt-only 3B, measured on the same "
                        "held-out examples",
            "decision": "finetune/compare.py - adopt only if it wins by the "
                        "stated margin",
        },
    }


def commands(cfg: dict) -> list[str]:
    """The exact sequence to run on the rented GPU."""
    return [
        "# 1. On the rented GPU (A100 or L4), in a fresh environment:",
        "pip install 'unsloth[cu121]' trl peft accelerate bitsandbytes",
        "",
        "# 2. Copy the dataset and this config across:",
        f"#    {cfg['dataset_dir']}/train.jsonl",
        f"#    {cfg['dataset_dir']}/validation.jsonl",
        "#    finetune_config.json",
        "",
        "# 3. Train:",
        "python train_qlora.py --config finetune_config.json",
        "",
        "# 4. Export for serving, the same way every other model here is served:",
        "python -m llama_cpp.convert --outtype q4_k_m "
        f"{cfg['output_dir']} -o extractor-ft.gguf",
        "",
        "# 5. Back on this machine:",
        "ollama create extractor-ft -f models/extractor-ft.Modelfile",
        "",
        "# 6. Measure it against the baseline, same metric, same examples:",
        "venv\\Scripts\\python.exe -m finetune.run compare "
        "--candidate extractor-ft",
        "",
        "# 7. Adopt ONLY if the verdict says adopt. Set EXTRACTOR_MODEL in .env;",
        "#    no code changes - that is what the provider seam is for.",
    ]


def write(cfg: dict, path: str | Path) -> str:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return str(p)
