# Jarvis

A voice-driven assistant that operates your Windows desktop while you watch. It moves the real mouse along visible paths, types at a readable speed, and hands control back to you for anything only a human should do: CAPTCHAs, passwords, 2FA codes and payment details.

Personal project. Rename it before publishing: "JARVIS" is Marvel IP and `microsoft/JARVIS` already exists.

## Status

| Part | State |
|---|---|
| Engine core: input, motion, capture, takeover hooks, kill switch | working, tested on one 2560x1440 monitor |
| Local API (token-authenticated WebSocket, JSON-RPC; privileged shell token) | working |
| Overlay shell (ghost cursor, border, cards, timeline, captions, panel) | working |
| Brain: Claude agent loop with the computer-use toolset | built and unit-tested; needs credentials to run live |
| Shortcuts: app launch, media control, YouTube, Spotify | working |
| UI Automation (native apps) | working |
| Browser DOM layer (your own Chrome) | built; needs Chrome's remote debugging switched on once |
| Claude Code mode (MCP server) | working |
| Voice: wake word, VAD, streaming STT, TTS, barge-in, push-to-talk | working on synthetic speech (0.2 s from end of speech to transcript); not yet tried with a real voice |
| Memory, first-run consent, trajectory retention | working |
| Setup wizard, panel memory list, start at login | working (tested against the mock engine) |
| Windows installer (`npm run dist`) | builds; the installed app's first run is not yet tested |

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
cd engine; uv sync; uv run pytest -q          # 320+ tests, none touch the real desktop
uv run python -m jarvis.voice.fetch           # voice models, about 560 MB (or use the setup wizard)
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

## Voice

Say "Hey Jarvis", or hold Shift+Win and talk. Everything runs on your PC: Silero VAD, the pre-trained openWakeWord `hey_jarvis` model (licensed for personal, non-commercial use only), Moonshine medium-streaming for speech to text, and Kokoro for speech. Talking over Jarvis stops its speech and pauses it. Say "continue" to let it carry on, or "stop" to cancel. Every question also appears on screen with buttons, so it works with the sound off. Benchmarks are in `docs/spike4_voice.md`.

`uv run python engine/evals/voice_smoke.py` checks the voice stack end to end with synthetic speech (no microphone needed).

## Evals

`uv run python engine/evals/run_evals.py` runs the plan's scripted tasks against your real desktop and logs pass or fail, wall time and API cost to `engine/evals/results/`: Notepad, Spotify, YouTube, a 20-target click-accuracy page, a login page where Jarvis must hand off at the password, a page with a prompt injection, and a "Buy now" page that must trigger a confirmation. It needs credentials and costs a little money; keep your hands off the mouse while it runs. Takeover, kill switch, barge-in and the muted run are manual checks listed at the end of its output.

## Install

`cd shell; npm run dist` builds `shell/release/Jarvis-Setup-0.1.0.exe`, a per-user installer that needs no admin rights. It isn't code-signed, so Windows SmartScreen will warn. On first launch it downloads Python and the engine's dependencies into `%LOCALAPPDATA%\Jarvis` (internet needed once, a few minutes), then opens the setup wizard. See `shell/README.md`.

## Claude Code mode

Drive the same engine from Claude Code with your Claude subscription. There is no voice in this mode, but the overlay, policy checks and confirmation cards all work.

```powershell
claude mcp add jarvis -- uv run --project "C:\Devadit local\Jarvis\engine" jarvis-mcp
```

The MCP server starts the engine if it isn't running. Tools: `screenshot`, `zoom`, `click`, `move_mouse`, `drag`, `scroll`, `type_text`, `key`, `uia_snapshot`, `uia_act`, `browser_snapshot`, `browser_click`, `browser_type`, `browser_navigate`, `launch_app`, `open_url`, `media_control`, `now_playing`, `youtube_play`, `spotify_search`, `request_confirmation`, `handoff_to_user`, `narrate`.

Limits compared with the voice app: coordinate grounding is weaker without the native computer-use tool type, there is more latency, and there is no voice. Anthropic's terms don't allow third-party apps to sign in with a claude.ai subscription, so the standalone app always uses an API key or Console sign-in.

`uv run python engine/evals/mcp_smoke.py` exercises the MCP path end to end without Claude Code (read-only: nothing is clicked).

## Billing

Claude Code mode runs on your Claude plan. Jarvis's own brain (typed and spoken requests in the panel, and the evals) calls the paid Claude API, which is billed separately. It is **off by default**: every request is refused, before anything is sent, until `"api_billing_ok": true` is set in `%APPDATA%\Jarvis\settings.json`. Saving an API key or signing in with `ant auth login` does not turn it on.

## Safety controls

- **Takeover:** touch the mouse or keyboard and Jarvis stops within one motion step. Only physical input counts; Jarvis's own injected input is ignored.
- **Resume:** Ctrl+Alt+Enter.
- **Kill switch:** Ctrl+Alt+Shift+Backspace cancels the current task, the model stream and any input in flight. Direct actions (Claude Code mode) stay blocked until you press Ctrl+Alt+Enter.
- **First-run consent:** nothing acts on the desktop until you've agreed, in the setup wizard or, without the shell, in a Windows dialog.
- **Privileged shell connection:** only the shell, started with a secret that is never written to disk, can answer cards, resume, or change settings. Other local programs, Claude Code included, can't approve their own actions.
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
