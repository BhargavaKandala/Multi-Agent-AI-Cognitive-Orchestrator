# Local Model & Fine-tuning Plan

Goal: run the cognitive layer on a **local, open-weights Sarvam model**
(`sarvam-30b`, Apache-2.0) for sovereign / air-gapped deployment, and later
**fine-tune** it on our own data. This document is the grounded plan — what runs
where, what to download, and what the code already supports.

---

## 1. The key architectural fact: no code change is needed

`sarvam-30b` is served over an **OpenAI-compatible** API, exactly like the hosted
Sarvam endpoint we use today. Our provider seam (`get_llm()` in `engine.py`)
already talks to that interface and reads its base URL from `.env`
(`SARVAM_BASE_URL`). So switching from hosted → local is a **configuration
change**, not a rewrite:

```
# .env — point the same engine at a local server
SARVAM_API_KEY=local-not-checked         # any non-empty string
SARVAM_BASE_URL=http://localhost:8000/v1 # a local vLLM / llama.cpp server
LLM_MODEL=sarvam-30b
```

The LangGraph engine, the API, and the UI never learn the model moved. This is
the whole point of the model-agnostic boundary.

---

## 2. Hardware reality — this machine vs. what 30b needs

| | This laptop | 30b needs (inference) | 30b needs (LoRA fine-tune) |
|---|---|---|---|
| GPU VRAM | **4 GB** (RTX 3050 Laptop) | ~18–24 GB (quantized) | ~24–40 GB+ |
| System RAM | **15.3 GB** | fits only a ≤~11 GB quant on CPU | n/a |
| Disk free | **73 GB** | GGUF quant 12–20 GB ✓ / bf16 64 GB ✗ | n/a |

**Conclusion:**
- **Fine-tuning 30b on this laptop: not possible.** It belongs on a cloud GPU.
- **Running 30b on this laptop: marginal** — only a heavily quantized (Q2/Q3)
  GGUF, on CPU, at a few tokens/sec, and RAM is tight. Usable to *prove* local
  inference works; not a smooth demo.
- **The laptop's real job:** stay the development / orchestration box, running the
  engine against the Sarvam **API** (as it does now) or against a **cloud** model
  server. That is the fast, reliable path.

---

## 3. Where each task actually runs

| Task | Where | Why |
|---|---|---|
| Day-to-day engine + demos | **Sarvam hosted API** (current) | fast, no infra, ~₹0.04/run |
| Prove *local / air-gapped* inference | GGUF quant on **this laptop** (experimental) | sovereignty story; slow |
| Serious local inference | **Cloud GPU** (A100/L4) running vLLM | full quality + speed |
| **Fine-tuning 30b (LoRA/QLoRA)** | **Cloud GPU** — Kaggle 2×T4, Colab A100, or rented RunPod/Lambda | 30b LoRA needs 24 GB+ VRAM |

Calibrate the expectation with your mentor: **fine-tuning 30b is a real-compute
task** (a rented A100 for a few hours, or Kaggle's dual-T4), not a laptop task.
The pipeline and data prep happen here; the GPU work happens on cloud.

---

## 4. What to download — options, honestly ranked

Everything is Apache-2.0 (open, no licence gate). Repos:
`sarvamai/sarvam-30b-gguf` (quantized) · `sarvamai/sarvam-30b-fp8` (fp8, cloud-GPU).

**A. Recommended for this laptop — a GGUF quant (to experiment with local inference)**
```bash
pip install -U "huggingface_hub[cli]"
huggingface-cli login                     # paste a token from huggingface.co/settings/tokens
# pick the SMALLEST quant that fits your 15 GB RAM (a Q3/Q2 variant, ~12–15 GB):
huggingface-cli download sarvamai/sarvam-30b-gguf --include "*Q3*" --local-dir ./sarvam-30b-gguf
```
> Caveat: **Ollama does not yet recognise the `sarvam_moe` architecture** — you
> need a build of **llama.cpp** with `sarvam_moe` support to run these GGUFs.
> Check llama.cpp releases before relying on it. This path is bleeding-edge.

**B. For cloud fine-tuning later — download on the cloud box, not here**
On a Kaggle/Colab/RunPod GPU session, pull the fp8 or bf16 weights *there* (fast
disk, real VRAM) and run LoRA. Do **not** download the 32–64 GB full weights onto
this laptop's 73 GB disk — it can't run them anyway.

**C. Only if the "runs locally *now*" demo matters more than the 30b size**
A smaller Sarvam open model would actually run on the 3050. This conflicts with
the "insist on 30b" instruction, so raise it as a fallback, not a default.

---

## 5. Fine-tuning path (LoRA) — the shape of it

1. **Collect data here** — capture approved engine runs as a JSONL of
   `{prompt → desired ResearchNotes / brief}` pairs (a few hundred quality
   examples). This is the "output as a file" step and is machine-independent.
2. **Spin up a cloud GPU** (Kaggle dual-T4 free, or rent an A100).
3. **QLoRA fine-tune** with Unsloth or HuggingFace PEFT + TRL — trains a small
   adapter, not all 32B weights.
4. **Evaluate** on a held-out set (did format/quality actually improve?).
5. **Serve** the adapter with vLLM behind an OpenAI-compatible endpoint, then set
   `SARVAM_BASE_URL` to it. Zero engine code changes.

Smart order: hosted API (now) → few-shot from the collected file → LoRA only when
prompting plateaus.

---

## 6. This session's decision

We are **not** force-downloading 30b onto a machine that cannot fine-tune it.
Instead: this plan is documented, the `.env` local-serving seam is ready, and the
"download meanwhile" steps (§4A) are actionable on your side. The GPU work moves
to cloud when we start fine-tuning.
