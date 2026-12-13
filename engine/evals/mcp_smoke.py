"""End-to-end smoke test of Claude Code mode, without Claude Code.

Spawns `jarvis-mcp` over stdio exactly as Claude Code would, which starts the
engine if needed, then calls read-only tools. Nothing is clicked or typed.

    uv run --project engine python engine/evals/mcp_smoke.py [--out shot.png]
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import sys
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main(out: str | None) -> int:
    params = StdioServerParameters(command=sys.executable, args=["-m", "jarvis.mcp_server"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = sorted(t.name for t in tools.tools)
            print(f"{len(names)} tools:", ", ".join(names))

            t = time.perf_counter()
            r = await session.call_tool("now_playing", {})
            print(f"now_playing ({time.perf_counter() - t:.2f}s):", r.content[0].text, "| error" if r.is_error else "")

            t = time.perf_counter()
            r = await session.call_tool("screenshot", {})
            kinds = [c.type for c in r.content]
            print(f"screenshot ({time.perf_counter() - t:.2f}s): blocks={kinds} error={r.is_error}")
            print("  ", r.content[0].text if kinds and kinds[0] == "text" else "")
            img = next((c for c in r.content if c.type == "image"), None)
            if img and out:
                with open(out, "wb") as f:
                    f.write(base64.b64decode(img.data))
                print("   saved", out)

            t = time.perf_counter()
            r = await session.call_tool("uia_snapshot", {})
            first = r.content[0].text.splitlines()
            print(f"uia_snapshot ({time.perf_counter() - t:.2f}s):", first[0][:110], f"(+{len(first) - 1} lines)")

            r = await session.call_tool("narrate", {"text": "Jarvis MCP smoke test."})
            print("narrate:", r.content[0].text)

            r = await session.call_tool("click", {"x": 99999, "y": 5})
            print("out-of-range click is refused:", r.is_error, "-", r.content[0].text[:90])
            ok = img is not None and r.is_error
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out")
    sys.exit(asyncio.run(main(p.parse_args().out)))
