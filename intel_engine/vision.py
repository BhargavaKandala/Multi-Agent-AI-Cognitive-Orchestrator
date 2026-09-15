"""Vision layer — reading the article's picture, not just its words (v0.10).

A news article carries two evidence channels. Everything up to v0.9 read only one
of them: the text. This module reads the other — the lead photograph, chart, map
or document scan the publisher chose to represent the story — using a **local
vision-language model (VLM)** served by the same Ollama daemon as every other
model in the project.

Why this is worth the CPU time:
  * A protest photo shows scale, banners and policing posture that the copy rarely
    states outright.
  * A chart or infographic carries the actual numbers; the body text usually
    paraphrases only one of them.
  * A map or satellite frame carries location detail no sentence summarises.

Design rules this module follows, in keeping with the rest of the project:
  * **Same seam as every other model.** The VLM is reached over the OpenAI-wire
    `chat/completions` endpoint with an `image_url` content part, exactly like the
    text models — no Ollama SDK, no new compiled dependency (Smart-App-Control safe).
  * **Deterministic work stays deterministic.** Downloading and validating the
    image happens here in plain Python; only the *interpretation* is model work.
  * **Best-effort, never fatal.** Every failure path (no image, unreachable host,
    wrong content type, oversized file, model error, timeout) returns None and the
    run continues text-only. Vision is an enhancement, not a dependency.
  * **Honest output.** The prompt forbids guessing: if the frame is a stock photo
    or a logo with nothing to read, the model is told to say so, so the UI shows
    "nothing informative" rather than an invented scene.
"""

import base64
import os
import time

import requests
from dotenv import load_dotenv

from schema import VisualEvidence

load_dotenv()

# Vision is the most expensive step per source on a CPU-only machine, so it ships
# behind a switch. `1` = on (default), `0` = skip the whole layer.
VISION_ENABLED = os.getenv("VISION_ENABLED", "1") != "0"
# The VLM. A small model is the right call here: describing a news photo is far
# easier than reasoning over one, and a 1.8B runs in seconds on CPU.
VISION_MODEL = os.getenv("VISION_MODEL", "moondream-cpu")
VISION_PROVIDER = os.getenv("VISION_PROVIDER", "ollama")
# How many sources per run may pay for a VLM call. Bounds the added wall-clock
# time of vision to a known constant instead of scaling with source count.
VISION_MAX_IMAGES = int(os.getenv("VISION_MAX_IMAGES", "2"))
# Cap the description length — the same decode lever that governs the text models.
VISION_MAX_TOKENS = int(os.getenv("VISION_MAX_TOKENS", "160"))
# Hard ceiling on how long one image description may take before we give up and
# fall back to text-only. Protects a live demo from a stalled inference.
VISION_TIMEOUT = int(os.getenv("VISION_TIMEOUT", "90"))

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")

# Image download guards. These are deterministic sanity checks, not model work.
_MAX_IMAGE_BYTES = int(os.getenv("VISION_MAX_BYTES", str(6 * 1024 * 1024)))
_ALLOWED_TYPES = ("image/jpeg", "image/png", "image/webp", "image/jpg")

# What the VLM is asked to do. Written as an evidence-extraction instruction
# rather than "caption this", and with an explicit escape hatch so a decorative
# stock photo is reported as such instead of being embellished.
_PROMPT = (
    "You are examining the lead image of a news article as evidence. "
    "Describe ONLY what is actually visible: people and roughly how many, "
    "objects, setting, uniforms or insignia, and any text, numbers, labels or "
    "chart values you can read in the image. "
    "If it is a chart, map or document, report the figures and labels it shows. "
    "Do not guess who anyone is, do not infer the news story, and do not "
    "describe anything you cannot see. "
    "If the image is only a logo, a generic stock photo or otherwise carries no "
    "information, reply with exactly: NO INFORMATIVE CONTENT. "
    "Answer in 2-4 sentences."
)


def _fetch_image(url: str) -> str | None:
    """Download an image and return it as a base64 data URI, or None.

    Deterministic guards only: reachable, actually an image, not absurdly large.
    Streamed so an oversized file is abandoned rather than fully downloaded.
    """
    if not url or not url.startswith(("http://", "https://")):
        return None
    try:
        resp = requests.get(url, timeout=15, stream=True,
                            headers={"User-Agent": "Mozilla/5.0"})
    except requests.RequestException:
        return None
    if resp.status_code != 200:
        return None

    content_type = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if content_type not in _ALLOWED_TYPES:
        return None

    # Read with a ceiling: stop the moment the payload exceeds the limit.
    chunks, total = [], 0
    for chunk in resp.iter_content(64 * 1024):
        total += len(chunk)
        if total > _MAX_IMAGE_BYTES:
            return None
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw:
        return None

    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:{content_type};base64,{encoded}"


def describe_image(image_url: str) -> VisualEvidence | None:
    """Read one article image with the local VLM. Returns None on any failure.

    The image is sent inline as a base64 data URI rather than as a link, so the
    model never makes its own outbound request — the only thing that touched the
    publisher's server is the guarded download above.
    """
    if not VISION_ENABLED or not image_url:
        return None

    data_uri = _fetch_image(image_url)
    if not data_uri:
        return None

    started = time.perf_counter()
    try:
        # Raw OpenAI-wire call rather than LangChain: multimodal content parts are
        # the one place the wire format is simpler than the abstraction over it.
        resp = requests.post(
            f"{OLLAMA_BASE_URL}/chat/completions",
            json={
                "model": VISION_MODEL,
                "max_tokens": VISION_MAX_TOKENS,
                "temperature": 0.1,     # description, not creativity
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": _PROMPT},
                        {"type": "image_url", "image_url": {"url": data_uri}},
                    ],
                }],
            },
            timeout=VISION_TIMEOUT,
        )
    except requests.RequestException:
        return None
    if resp.status_code != 200:
        return None

    try:
        text = resp.json()["choices"][0]["message"]["content"].strip()
    except (ValueError, KeyError, IndexError):
        return None

    # The model's own "there is nothing here" signal — treat it as no evidence
    # rather than passing a non-answer up to the reasoning layer.
    if not text or "NO INFORMATIVE CONTENT" in text.upper():
        return None

    return VisualEvidence(
        image_url=image_url,
        description=text,
        model=f"{VISION_PROVIDER}:{VISION_MODEL}",
        seconds=round(time.perf_counter() - started, 1),
    )
