"""jarvis-dev: poke the engine by hand.

Talks to a running engine (via runtime.json) when there is one; otherwise runs
the action in-process with the takeover hooks and kill switch active.

    jarvis-dev move 500 300 --watch
    jarvis-dev click 640 400
    jarvis-dev type "hello"
    jarvis-dev key ctrl+s
    jarvis-dev shot --out shot.png
    jarvis-dev monitors | status | kill | resume
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import sys
from pathlib import Path

from jarvis.config import runtime_file


def _parse(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="jarvis-dev")
    p.add_argument("--local", action="store_true", help="run in-process even if an engine is running")
    p.add_argument("--events", action="store_true", help="print engine events")
    sub = p.add_subparsers(dest="cmd", required=True)

    def speed_flags(sp):
        g = sp.add_mutually_exclusive_group()
        g.add_argument("--watch", dest="speed", action="store_const", const="watch")
        g.add_argument("--fast", dest="speed", action="store_const", const="fast")

    sp = sub.add_parser("move")
    sp.add_argument("x", type=int)
    sp.add_argument("y", type=int)
    speed_flags(sp)
    sp = sub.add_parser("click")
    sp.add_argument("x", type=int)
    sp.add_argument("y", type=int)
    sp.add_argument("--button", default="left", choices=["left", "right", "middle"])
    sp.add_argument("--double", action="store_true")
    speed_flags(sp)
    sp = sub.add_parser("type")
    sp.add_argument("text")
    speed_flags(sp)
    sp = sub.add_parser("key")
    sp.add_argument("combo")
    sp = sub.add_parser("scroll")
    sp.add_argument("x", type=int)
    sp.add_argument("y", type=int)
    sp.add_argument("dy", type=int)
    sp = sub.add_parser("shot")
    sp.add_argument("--monitor", type=int)
    sp.add_argument("--edge", type=int, default=1280)
    sp.add_argument("--out", default="shot.png")
    sp = sub.add_parser("tour", help="fly the cursor around every monitor (demo)")
    speed_flags(sp)
    for name in ("monitors", "status", "kill", "resume", "position"):
        sub.add_parser(name)
    return p.parse_args(argv)


def _requests(a: argparse.Namespace) -> list[tuple[str, dict]]:
    sp = {"speed": a.speed} if getattr(a, "speed", None) else {}
    match a.cmd:
        case "move":
            return [("input.move", {"x": a.x, "y": a.y, **sp})]
        case "click":
            return [("input.click", {"x": a.x, "y": a.y, "button": a.button, "count": 2 if a.double else 1, **sp})]
        case "type":
            return [("input.type", {"text": a.text, **sp})]
        case "key":
            return [("input.key", {"combo": a.combo})]
        case "scroll":
            return [("input.scroll", {"x": a.x, "y": a.y, "dy": a.dy})]
        case "shot":
            return [("screen.capture", {"monitor": a.monitor, "max_long_edge": a.edge})]
        case "monitors":
            return [("screen.monitors", {})]
        case "status":
            return [("system.status", {})]
        case "kill":
            return [("control.kill", {})]
        case "resume":
            return [("control.resume", {})]
        case "position":
            return [("input.position", {})]
        case "tour":
            return [("__tour__", {"speed": a.speed})]
    raise SystemExit(f"unknown command {a.cmd}")


def _tour_points(monitors: list[dict]) -> list[tuple[int, int]]:
    pts = []
    for m in monitors:
        r = m["rect"]
        L, T, W, H = r["left"], r["top"], r["width"], r["height"]
        pts += [(L + W // 5, T + H // 5), (L + 4 * W // 5, T + H // 4), (L + 3 * W // 4, T + 4 * H // 5),
                (L + W // 4, T + 3 * H // 4), (L + W // 2, T + H // 2)]  # fmt: skip
    return pts


def _show(method: str, result, a: argparse.Namespace) -> None:
    if method == "screen.capture" and result:
        Path(a.out).write_bytes(base64.b64decode(result["image"]))
        print(f"saved {a.out}  scale_map={json.dumps(result['scale_map'])}")
    elif result is not None:
        print(json.dumps(result, indent=2))


# ------------------------------------------------------------------ remote
def _remote_info() -> dict | None:
    try:
        return json.loads(runtime_file().read_text("utf-8"))
    except (OSError, ValueError):
        return None


def run_remote(info: dict, reqs: list[tuple[str, dict]], a: argparse.Namespace) -> int:
    from websockets.sync.client import connect

    with connect(f"ws://127.0.0.1:{info['port']}/", open_timeout=3) as ws:
        ws.send(json.dumps({"type": "hello", "token": info["token"], "client": "cli"}))
        welcome = json.loads(ws.recv(timeout=5))
        if reqs[0][0] == "__tour__":
            sp = reqs[0][1].get("speed")
            reqs = [("input.move", {"x": x, "y": y, **({"speed": sp} if sp else {})}) for x, y in _tour_points(welcome["monitors"])]
        for i, (method, params) in enumerate(reqs, 1):
            ws.send(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}))
            while True:
                msg = json.loads(ws.recv(timeout=120))
                if msg.get("id") == i:
                    break
                if a.events:
                    print("event:", msg.get("method"), json.dumps(msg.get("params"))[:160], file=sys.stderr)
            if "error" in msg:
                print(f"error: {msg['error']['message']}", file=sys.stderr)
                if msg["error"].get("code") == -32003:
                    print("hint: the running engine only accepts this from the shell; use --local, or press "
                          "Ctrl+Alt+Enter to resume", file=sys.stderr)  # fmt: skip
                return 1
            _show(method, msg.get("result"), a)
    return 0


# ------------------------------------------------------------------ local
async def run_local(reqs: list[tuple[str, dict]], a: argparse.Namespace) -> int:
    from jarvis.engine import build_windows_engine

    engine = build_windows_engine(persist_settings=False)
    if a.events:
        engine.set_broadcast(lambda m, p: print("event:", m, json.dumps(p)[:160], file=sys.stderr))
    engine.start_hooks()
    try:
        if reqs[0][0] == "__tour__":
            sp = reqs[0][1].get("speed")
            mons = engine.welcome()["monitors"]
            reqs = [("input.move", {"x": x, "y": y, **({"speed": sp} if sp else {})}) for x, y in _tour_points(mons)]
        for i, (method, params) in enumerate(reqs, 1):
            msg = await engine.dispatcher.handle({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
            if "error" in msg:
                print(f"error: {msg['error']['message']}", file=sys.stderr)
                return 1
            _show(method, msg.get("result"), a)
    finally:
        engine.stop_hooks()
    return 0


def main(argv: list[str] | None = None) -> None:
    a = _parse(argv)
    reqs = _requests(a)
    info = None if a.local else _remote_info()
    if info:
        try:
            sys.exit(run_remote(info, reqs, a))
        except (OSError, TimeoutError) as e:
            print(f"engine at port {info.get('port')} not reachable ({e}); running locally", file=sys.stderr)
    if a.cmd in ("kill", "resume"):
        print("no running engine", file=sys.stderr)
        sys.exit(1)
    sys.exit(asyncio.run(run_local(reqs, a)))


if __name__ == "__main__":
    main()
