"""Spike 1: is the content-protected overlay excluded from dxcam and mss captures?

Run with the shell up (it spawns the engine). Shows a confirm card for a dummy
question, captures the card's monitor with both backends, then answers "no".

    uv run --project engine python spikes/spike1_content_protection.py OUT_PREFIX
"""

import json
import sys
import threading
import time

import mss
from PIL import Image
from websockets.sync.client import connect

from jarvis.config import runtime_file
from jarvis.platform.windows.screen import WindowsScreen


def main(prefix: str) -> None:
    info = json.loads(runtime_file().read_text("utf-8"))
    ws = connect(f"ws://127.0.0.1:{info['port']}/")
    ws.send(json.dumps({"type": "hello", "token": info["token"], "client": "cli"}))
    json.loads(ws.recv(timeout=5))
    ws.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ui.confirm",
                        "params": {"summary": "Spike test: is this card visible to screenshots?"}}))  # fmt: skip
    card = None
    deadline = time.time() + 5
    while card is None and time.time() < deadline:
        msg = json.loads(ws.recv(timeout=5))
        if msg.get("method") == "card":
            card = msg["params"]
    time.sleep(1.2)  # let the card animate in
    scr = WindowsScreen()
    mon = next(m for m in scr.monitors() if m.primary)
    dx = scr.capture(mon)
    dx.save(f"{prefix}-dxcam.png")
    with mss.mss() as s:
        g = s.grab({"left": mon.rect.left, "top": mon.rect.top, "width": mon.rect.width, "height": mon.rect.height})
        Image.frombytes("RGB", g.size, g.bgra, "raw", "BGRX").save(f"{prefix}-mss.png")
    print("captured with", scr.backend, "and mss")
    ws.send(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ui.answer",
                        "params": {"request_id": card["request_id"], "answer": "no"}}))  # fmt: skip
    deadline = time.time() + 5
    while time.time() < deadline:
        msg = json.loads(ws.recv(timeout=5))
        if msg.get("id") == 1:
            print("card answered:", msg.get("result"))
            break
    ws.close()


if __name__ == "__main__":
    main(sys.argv[1])
