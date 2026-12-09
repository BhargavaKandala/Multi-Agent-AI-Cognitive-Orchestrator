"""Minimal Chrome DevTools Protocol client + screen recorder.

Drives a locally launched Chrome (separate throwaway profile, so the user's own
Chrome profile, cookies and session are never touched) and captures viewport
PNG frames while actions run. Frames are encoded to an animated GIF with
Pillow.

Why CDP rather than the Claude Chrome extension: the extension is not connected
in this environment. CDP needs no extension, and the whole run is a script that
can be re-run to reproduce the recording.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field

import requests
import websockets
from PIL import Image, ImageDraw, ImageFont

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = int(os.getenv("CDP_PORT", "9333"))
SCRATCH = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(SCRATCH, "chrome-profile")
WIDTH, HEIGHT = 1480, 1000


# --------------------------------------------------------------------------
# Chrome lifecycle
# --------------------------------------------------------------------------

def _port_live() -> bool:
    try:
        requests.get(f"http://127.0.0.1:{PORT}/json/version", timeout=2)
        return True
    except Exception:
        return False


def launch_chrome(reuse: bool = True) -> subprocess.Popen | None:
    """Launch Chrome with the debugging port, or reuse one already listening.

    Reuse matters here: relaunching while a previous debug Chrome still holds
    the profile lock makes the new process exit immediately, which looks
    exactly like a hang from the caller's side.
    """
    if reuse and _port_live():
        print(f"reusing Chrome already on port {PORT}", flush=True)
        return None

    # A fresh profile dir each run: no history, no logins, nothing of the
    # user's own in frame.
    shutil.rmtree(PROFILE, ignore_errors=True)
    os.makedirs(PROFILE, exist_ok=True)
    proc = subprocess.Popen([
        CHROME,
        f"--remote-debugging-port={PORT}",
        f"--user-data-dir={PROFILE}",
        f"--window-size={WIDTH},{HEIGHT}",
        "--window-position=0,0",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-sync",
        "--force-device-scale-factor=1",
        "--hide-crash-restore-bubble",
        "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        if _port_live():
            print(f"launched Chrome on port {PORT}", flush=True)
            return proc
        if proc.poll() is not None:
            raise RuntimeError(
                f"Chrome exited with {proc.returncode} without opening port "
                f"{PORT} — most often another Chrome already holds this "
                f"profile, or the port is taken.")
        time.sleep(0.5)
    raise RuntimeError("Chrome did not expose the debugging port")


def page_ws_url() -> str:
    for t in requests.get(f"http://127.0.0.1:{PORT}/json/list", timeout=5).json():
        if t.get("type") == "page":
            return t["webSocketDebuggerUrl"]
    raise RuntimeError("no page target")


# --------------------------------------------------------------------------
# CDP client
# --------------------------------------------------------------------------

class CDP:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self):
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                fut = self._pending.pop(msg.get("id"), None)
                if fut and not fut.done():
                    if "error" in msg:
                        fut.set_exception(RuntimeError(msg["error"]))
                    else:
                        fut.set_result(msg.get("result", {}))
        except Exception:
            pass

    async def send(self, method: str, **params):
        self._id += 1
        mid = self._id
        fut = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        await self.ws.send(json.dumps({"id": mid, "method": method,
                                       "params": params}))
        return await asyncio.wait_for(fut, timeout=120)

    # -- conveniences -----------------------------------------------------

    async def goto(self, url: str):
        await self.send("Page.navigate", url=url)

    async def js(self, expr: str):
        r = await self.send("Runtime.evaluate", expression=expr,
                            returnByValue=True, awaitPromise=True)
        return r.get("result", {}).get("value")

    async def shot(self) -> bytes:
        r = await self.send("Page.captureScreenshot", format="png",
                            captureBeyondViewport=False)
        return base64.b64decode(r["data"])

    async def box(self, selector: str):
        """Viewport-centre coordinates of a selector, or None."""
        return await self.js(f"""
            (() => {{
              const e = document.querySelector({selector!r});
              if (!e) return null;
              const r = e.getBoundingClientRect();
              if (r.width === 0 && r.height === 0) return null;
              return {{x: r.left + r.width/2, y: r.top + r.height/2}};
            }})()""")

    async def click(self, selector: str):
        b = await self.box(selector)
        if not b:
            raise RuntimeError(f"not clickable: {selector}")
        for ev in ("mousePressed", "mouseReleased"):
            await self.send("Input.dispatchMouseEvent", type=ev,
                            x=b["x"], y=b["y"], button="left", clickCount=1)
        return b

    async def type_text(self, text: str, per_chunk: float = 0.06):
        """Type in small chunks so the recording shows text appearing."""
        for i in range(0, len(text), 3):
            await self.send("Input.insertText", text=text[i:i + 3])
            await asyncio.sleep(per_chunk)

    async def wait_for(self, expr: str, timeout: float = 300,
                       on_tick=None, interval: float = 0.6) -> bool:
        """Poll a JS boolean expression; call on_tick() each poll."""
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                if await self.js(expr):
                    return True
            except Exception:
                pass
            if on_tick:
                await on_tick()
            await asyncio.sleep(interval)
        return False


# --------------------------------------------------------------------------
# Recording
# --------------------------------------------------------------------------

@dataclass
class Recorder:
    cdp: CDP
    frames: list = field(default_factory=list)   # (png_bytes, caption, hold_s)
    caption: str = ""

    async def grab(self, hold: float = 0.4, caption: str | None = None):
        png = await self.cdp.shot()
        self.frames.append((png, caption if caption is not None else self.caption,
                            hold))

    async def hold(self, seconds: float, caption: str | None = None,
                   fps: float = 2.0):
        """Record for `seconds` of real time at `fps`."""
        n = max(1, int(seconds * fps))
        for _ in range(n):
            await self.grab(1.0 / fps, caption)
            await asyncio.sleep(1.0 / fps)


def _font(size: int):
    for p in (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def encode_gif(frames, out_path: str, width: int = 1180, bar: int = 54):
    """Encode (png, caption, hold) frames into an animated GIF.

    A caption bar is burned in at the bottom so the clip explains itself
    without a separate voiceover.
    """
    if not frames:
        raise RuntimeError("no frames captured")
    font = _font(21)
    imgs, durations = [], []
    for png, caption, hold in frames:
        im = Image.open(io.BytesIO(png)).convert("RGB")
        if im.width != width:
            im = im.resize((width, round(im.height * width / im.width)),
                           Image.LANCZOS)
        canvas = Image.new("RGB", (im.width, im.height + bar), (17, 19, 24))
        canvas.paste(im, (0, 0))
        d = ImageDraw.Draw(canvas)
        if caption:
            d.text((18, im.height + bar // 2), caption, font=font,
                   fill=(235, 238, 245), anchor="lm")
        imgs.append(canvas)
        durations.append(max(40, int(hold * 1000)))

    pal = [im.convert("P", palette=Image.ADAPTIVE, colors=128) for im in imgs]
    pal[0].save(out_path, save_all=True, append_images=pal[1:],
                duration=durations, loop=0, optimize=True, disposal=2)
    return out_path, len(imgs), sum(durations) / 1000.0
