"""Record the DYSL / Multi-Agent AI Cognitive Orchestrator demo.

Three clips, all of the real running system at http://127.0.0.1:8000:

  demo-1-ask.gif        a question answered from the archive, citations checked
  demo-2-refusal.gif    a question the archive cannot support, declined
  demo-3-dashboard.gif  corpus, claims with provenance, entities, regions

Usage:  python record_demo.py [1|2|3|all]

The CPU-pinned models take 30-110s per question. The wait is recorded at a low
frame rate and time-lapsed in the GIF; the elapsed time the UI itself reports is
left on screen, so the clip never understates how slow it really is.
"""
from __future__ import annotations

import asyncio
import os
import sys

import websockets

from cdp import (CDP, Recorder, encode_gif, launch_chrome, page_ws_url)

BASE = "http://127.0.0.1:8000"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")

ANSWERABLE = "What has happened to the UGC equity regulations?"
REFUSAL = "Which private universities had their accreditation revoked in 2025?"

DONE = ("(() => { const o = document.querySelector('#ask-out');"
        " return !!o && /Answer|Declined|could not be answered/"
        ".test(o.textContent); })()")


async def settle(cdp: CDP, expr: str = "true", timeout: float = 60):
    await cdp.wait_for(expr, timeout=timeout, interval=0.4)


async def scene_ask(cdp: CDP, rec: Recorder, question: str, *, refusal: bool,
                    out_name: str):
    # A hard reload, NOT just a hash change. Navigating to a URL that differs
    # only in its fragment leaves the SPA exactly as it was, so the previous
    # scene's question stays in the textarea and the next scene types onto the
    # end of it.
    await cdp.goto("about:blank")
    await asyncio.sleep(0.8)
    await cdp.goto(f"{BASE}/#/ask")
    if not await cdp.wait_for("!!document.querySelector('#ask-q')",
                              timeout=60, interval=0.5):
        raise RuntimeError("the Ask view never rendered")
    await cdp.js("document.querySelector('#ask-q').value = ''")
    await asyncio.sleep(1.5)

    rec.caption = "Ask the archive — stored documents only, nothing fetched from the web"
    await rec.hold(2.0)

    # Focus the box and type the question so it is readable on screen.
    await cdp.click("#ask-q")
    await rec.grab(0.5)
    rec.caption = ("Asking a question the archive CAN support"
                   if not refusal else
                   "Asking a question the archive CANNOT support")
    await cdp.type_text(question, per_chunk=0.05)
    await rec.hold(1.5)

    await cdp.click("#ask-go")
    rec.caption = "Retrieving passages, then answering — models pinned to the CPU"
    await rec.hold(2.0)

    # The long wait: ~1 frame every 3s, time-lapsed in the GIF.
    ticks = {"n": 0}

    async def tick():
        ticks["n"] += 1
        if ticks["n"] % 5 == 0:
            await rec.grab(0.25, "…CPU inference in progress (time-lapsed)")

    ok = await cdp.wait_for(DONE, timeout=300, on_tick=tick, interval=0.6)
    if not ok:
        raise RuntimeError("the answer never rendered")

    # The clip is worthless if the system did the opposite of what the scene
    # claims, so assert the outcome rather than trusting it.
    declined = await cdp.js(
        "/Declined/.test(document.querySelector('#ask-out').textContent)")
    if bool(declined) != refusal:
        raise RuntimeError(
            f"scene expected refusal={refusal} but the system "
            f"{'declined' if declined else 'answered'}")
    asked = await cdp.js("document.querySelector('#ask-q').value")
    if asked.strip() != question:
        raise RuntimeError(f"the box held {asked!r}, not the scene's question")

    if refusal:
        rec.caption = "Declined — and shown as a RESULT, in neutral grey, not an error"
        await rec.hold(4.0)
        rec.caption = "The archive holds nothing to support this. Saying so is the correct outcome."
        await rec.hold(4.0)
    else:
        rec.caption = "Answered — elapsed time and citation count reported on screen"
        await rec.hold(3.5)
        await cdp.js("window.scrollTo({top: document.body.scrollHeight, behavior: 'smooth'})")
        await asyncio.sleep(1.2)
        rec.caption = "Every citation is checked against the passages actually retrieved"
        await rec.hold(4.0)
        rec.caption = "A citation number the model invents is caught and reported, never rendered as real"
        await rec.hold(3.5)

    path, n, secs = encode_gif(rec.frames, os.path.join(OUT, out_name))
    print(f"  {out_name}: {n} frames, {secs:.1f}s playback -> {path}")
    rec.frames.clear()


async def scene_dashboard(cdp: CDP, rec: Recorder):
    # Load the app first. Setting location.hash on about:blank films a blank
    # page very convincingly.
    await cdp.goto(f"{BASE}/#/overview")
    if not await cdp.wait_for("!!document.querySelector('#nav .nav-item')",
                              timeout=60, interval=0.5):
        raise RuntimeError("dashboard never rendered its navigation")
    await asyncio.sleep(2.0)

    stops = [
        ("#/overview", "Corpus overview — documents, claims, indexed chunks",
         "Composition by type and by source, always with the denominator"),
        ("#/findings", "Claims — each one tied to the document it came from",
         "Provenance is enforced by the database: a claim cannot be stored without its source"),
        ("#/entities", "Entities — canonical actors, resolved without asking a model",
         "Identity matching is fixed code, so it answers the same way every run"),
        ("#/geography", "Regions — coordinates from a static gazetteer, never from a model",
         "A model asked for a latitude returns a plausible number, which is wrong and confident"),
    ]
    for route, cap_a, cap_b in stops:
        await cdp.js(f"location.hash = {route!r}; window.scrollTo(0,0)")
        await asyncio.sleep(3.0)
        rec.caption = cap_a
        await rec.hold(3.0)
        await cdp.js("window.scrollTo({top: 520, behavior: 'smooth'})")
        await asyncio.sleep(1.2)
        rec.caption = cap_b
        await rec.hold(3.0)

    path, n, secs = encode_gif(rec.frames,
                               os.path.join(OUT, "demo-3-dashboard.gif"))
    print(f"  demo-3-dashboard.gif: {n} frames, {secs:.1f}s playback -> {path}")
    rec.frames.clear()


async def main():
    which = (sys.argv[1] if len(sys.argv) > 1 else "all").lower()
    os.makedirs(OUT, exist_ok=True)
    proc = launch_chrome()
    try:
        async with websockets.connect(page_ws_url(), max_size=64 * 1024 * 1024) as ws:
            cdp = CDP(ws)
            await cdp.send("Page.enable")
            await cdp.send("Runtime.enable")
            # Pin the viewport so every clip is framed identically regardless
            # of how the window happens to be sized.
            await cdp.send("Emulation.setDeviceMetricsOverride", width=1440,
                           height=900, deviceScaleFactor=1, mobile=False)
            rec = Recorder(cdp)

            if which in ("1", "all"):
                print("scene 1: answering")
                await scene_ask(cdp, rec, ANSWERABLE, refusal=False,
                                out_name="demo-1-ask.gif")
            if which in ("2", "all"):
                print("scene 2: refusing")
                await scene_ask(cdp, rec, REFUSAL, refusal=True,
                                out_name="demo-2-refusal.gif")
            if which in ("3", "all"):
                print("scene 3: dashboard")
                await scene_dashboard(cdp, rec)
    finally:
        if proc is not None:
            proc.terminate()


if __name__ == "__main__":
    asyncio.run(main())
