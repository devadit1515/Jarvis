# Jarvis

A voice-driven assistant that operates your Windows desktop while you watch. It moves the real mouse along visible paths, types at a readable speed, and hands control back to you for anything only a human should do: CAPTCHAs, passwords, 2FA codes and payment details.

Personal project. Rename it before publishing: "JARVIS" is Marvel IP and `microsoft/JARVIS` already exists.

## Status

| Part | State |
|---|---|
| Engine core: input, motion, capture, takeover hooks, kill switch | working, tested on one 2560x1440 monitor |
| Local API (token-authenticated WebSocket, JSON-RPC) | working |
| Overlay shell (ghost cursor, border, cards, timeline, captions, panel) | working |
| Brain: Claude agent loop with the computer-use toolset | built and unit-tested; needs an API key to run live |
| Shortcuts: app launch, media control, YouTube, Spotify | working |
| UI Automation (native apps) | working |
| Browser DOM layer (your own Chrome) | built; needs Chrome's remote debugging switched on once |
| Claude Code mode (MCP server) | working |
| Voice (wake word, STT, TTS, barge-in) | not built yet; Phase 0 benchmark in `docs/spike4_voice.md` |
| Packaging, onboarding, memory | not started |

## Layout

```
engine/   Python 3.14 daemon (uv): actuators, safety, brain, API, MCP server
shell/    Electron + TypeScript: overlays, tray, panel, engine supervisor
docs/     protocol.md (engine API), spikes.md (Phase 0 results)
spikes/   throwaway Phase 0 scripts
```

## Run it

Prerequisites: [uv](https://docs.astral.sh/uv/), Node.js 22, Windows 11.

```powershell
cd engine; uv sync; uv run pytest -q          # 240+ tests, none touch the real desktop
cd ..\shell; npm install; npm run dev         # starts the shell, which starts the engine
```

Type a request in the panel (tray icon, then Open panel). The brain needs credentials: run `ant auth login` (Claude Console sign-in), or put an API key in Windows Credential Manager through the panel, or set `ANTHROPIC_API_KEY`. The default model is `claude-sonnet-5-5`; after two failed steps in a row, or after 25 turns, it escalates to `claude-opus-5-5`.

Poke the engine by hand:

```powershell
cd engine
uv run jarvis-dev move 500 300 --watch      # animated move; touch the mouse to abort
uv run jarvis-dev shot --out shot.png       # model-ready screenshot plus its scale map
uv run jarvis-dev status
```

## Claude Code mode

Drive the same engine from Claude Code with your Claude subscription. There is no voice in this mode, but the overlay, policy checks and confirmation cards all work.

```powershell
claude mcp add jarvis -- uv run --project "C:\Devadit local\Jarvis\engine" jarvis-mcp
```

The MCP server starts the engine if it isn't running. Tools: `screenshot`, `zoom`, `click`, `move_mouse`, `drag`, `scroll`, `type_text`, `key`, `uia_snapshot`, `uia_act`, `browser_snapshot`, `browser_click`, `browser_type`, `browser_navigate`, `launch_app`, `open_url`, `media_control`, `now_playing`, `youtube_play`, `spotify_search`, `request_confirmation`, `handoff_to_user`, `narrate`.

Limits compared with the voice app: coordinate grounding is weaker without the native computer-use tool type, there is more latency, and there is no voice. Anthropic's terms don't allow third-party apps to sign in with a claude.ai subscription, so the standalone app always uses an API key or Console sign-in.

`uv run python engine/evals/mcp_smoke.py` exercises the MCP path end to end without Claude Code (read-only: nothing is clicked).

## Safety controls

- **Takeover:** touch the mouse or keyboard and Jarvis stops within one motion step. Only physical input counts; Jarvis's own injected input is ignored.
- **Resume:** Ctrl+Alt+Enter.
- **Kill switch:** Ctrl+Alt+Shift+Backspace cancels the current task, the model stream and any input in flight.
- **Confirmations:** buying, paying, sending, posting, deleting, installing and accepting terms show a Yes/No card. The check runs before every action, whatever the model asked for, and the model cannot lower it. Clicking is the main way to answer; there is no timeout and no auto-accept.
- **Handoffs:** password fields, payment card numbers, verification codes and CAPTCHA frames force a "Your turn" card. Jarvis never types secrets and never tries to solve or get around a CAPTCHA.
- **Untrusted screens:** text on screen is treated as data, never as instructions.
- **No shell, registry or file-delete tools.** Links open only for `https`, `http`, `spotify:`, `ms-settings:` and `mailto:`.
- **Overlay excluded from screenshots** (content protection, verified in Phase 0).

Trajectories (every model turn, tool call and screenshot) are logged under `%APPDATA%\Jarvis\trajectories\`. API keys live in Windows Credential Manager, never in files or logs.

## One-time setup for the browser layer

Open `chrome://inspect/#remote-debugging` in Chrome and enable remote debugging. Jarvis then attaches to your normal Chrome profile through `chrome-devtools-mcp --autoConnect`. It never relaunches Chrome with a debugging port.

## Third-party notices

The ghost-cursor animation constants follow farzaa/clicky (MIT). The browser layer runs ChromeDevTools/chrome-devtools-mcp (Apache-2.0) as a separate process.
