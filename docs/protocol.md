# Engine local API

The engine daemon listens on a WebSocket at `ws://127.0.0.1:<port>/`. The Electron shell, the `jarvis-dev` CLI and the `jarvis-mcp` shim all connect to it the same way.

## Discovery and auth

When the shell spawns the engine, it passes `JARVIS_PORT` and `JARVIS_TOKEN` in the environment. If they are absent, the engine picks a free port and a random token itself. Either way, it writes them to `%APPDATA%\Jarvis\runtime.json`:

```json
{ "port": 51234, "token": "…", "pid": 1234, "version": "0.1.0" }
```

The first message on every connection must be a hello. Anything else, or a wrong token, closes the socket with code 4401.

```json
{ "type": "hello", "token": "…", "client": "shell" }
```

`client` is one of `shell`, `cli`, `mcp`; it is informational only.

There are two tokens. The runtime token in `runtime.json` is readable by any local process (Claude Code included), so it grants only unprivileged access. When the shell spawns the engine it also passes `JARVIS_SHELL_TOKEN`, which is never written to disk. A hello with that token makes the connection **privileged**. Only privileged connections may call `input.*` (raw input that bypasses the policy gate), `ui.answer`, `ui.replay`, `control.resume`, `settings.set`, `secrets.set_api_key`, `audio.playback` and `task.submit`. Anything else gets error `-32003`. When no privileged client is connected, confirmation and handoff cards fall back to a native Windows dialog that only a real click can answer.

The engine answers:

```json
{ "type": "welcome", "privileged": true, "version": "0.1.0", "state": "idle", "monitors": [ … ], "settings": { … } }
```

## Requests

After the welcome, text frames carry JSON-RPC 2.0. Requests have an `id`; the engine replies with `result` or `error`.

```json
{ "jsonrpc": "2.0", "id": 7, "method": "input.click", "params": { "x": 640, "y": 400 } }
```

Error codes: `-32601` unknown method, `-32602` bad params, `-32000` action failed, `-32001` interrupted (user took over or kill switch), `-32002` blocked by safety policy, `-32003` not allowed on this connection (privileged method).

Direct actions (`input.*`, and the MCP surface below) are refused while the user has taken over, for 2 s after any physical input, and after the kill switch until the user resumes with Ctrl+Alt+Enter.

All coordinates are **physical virtual-desktop pixels**. Monitors left of or above the primary have negative coordinates.

| Method | Params | Result |
|---|---|---|
| `system.ping` | | `"pong"` |
| `system.status` | | `{state, pause_reason, monitors, settings, capture_backend}` |
| `control.pause` | `{reason?}` | `null` |
| `control.resume` | | `null` |
| `control.kill` | | `null` |
| `input.position` | | `{x, y}` |
| `input.move` | `{x, y, speed?}` | `{x, y, landing_error}` |
| `input.click` | `{x, y, button?, count?}` | `null` |
| `input.drag` | `{x0, y0, x1, y1}` | `null` |
| `input.scroll` | `{x, y, dx?, dy}` | `null` |
| `input.type` | `{text}` | `null` |
| `input.key` | `{combo}` e.g. `"ctrl+shift+t"` or `"ctrl+a Delete"` | `null` |
| `screen.monitors` | | `[Monitor]` |
| `screen.capture` | `{monitor?, max_long_edge?, format?}` | `{image (base64), media_type, scale_map}` |
| `settings.get` | | `Settings` |
| `settings.set` | partial `Settings` | `Settings` |
| `task.submit` | `{text}` | `{task_id}` (Phase 3) |
| `ui.answer` | `{request_id, answer}` | `null` |
| `ui.replay` | `{request_id}` | `null`; re-shows (and later re-speaks) a pending card's question |
| `task.cancel` | | `null`; same as `control.kill` |
| `secrets.set_api_key` | `{key}` | `{has_key}`; stored in Windows Credential Manager |
| `secrets.status` | | `{has_key}` |
| `computer.act` | `{action, input}` | policy-gated computer-toolset action in screenshot coordinates (MCP shim) |
| `shortcut.run` | `{name, input}` | `launch_app`, `media_control`, `now_playing`, `youtube_play`, `spotify_search` |
| `uia.snapshot` / `uia.act` | `{}` / `{id, action, value}` | UI Automation |
| `browser.run` | `{name, input}` | `browser_snapshot`, `browser_click`, `browser_type`, `browser_navigate` |
| `link.open` | `{url}` | open an allowed link |
| `ui.confirm` / `ui.handoff` / `ui.narrate` | | cards and captions requested by the MCP client |
| `onboarding.status` | | `{consent_accepted, has_api_key, chrome_remote_debugging, voice_ready, voice_models_installed, voice_installing}` |
| `voice.install` | | `{started}`; privileged; downloads the voice models (about 560 MB) and starts voice; progress via `voice_install` events |
| `memory.list` / `memory.forget` | `{}` / `{key}` | remembered preferences; `forget` is privileged |
| `audio.playback` | `{playing}` | privileged; the shell reports when TTS audio actually starts and stops |

`speed` is `watch`, `normal` or `fast`. `button` is `left`, `right` or `middle`.

Input methods called from a client mark a task as running for their duration, so takeover and the kill switch work the same way they do for agent tasks.

## Events (engine to clients)

Events are JSON-RPC notifications: no `id`, the event name in `method`, the payload in `params`. Every client receives every event; clients ignore what they don't need.

| Event | Params | Shell behaviour |
|---|---|---|
| `state` | `{state: idle\|running\|paused, reason}` | amber border while `running`; "Paused, say continue" pill while `paused` |
| `cursor_path` | `{points: [[t, x, y], …], duration, speed}` | ghost cursor animates along the points, starting now; `t` is seconds from start |
| `cursor_click` | `{x, y, button, count}` | ripple at the point |
| `cursor_abort` | | ghost cursor stops where it is and fades |
| `caption` | `{text, role: assistant\|user, partial?}` | caption strip; partial user captions replace the previous partial |
| `timeline` | `{id, text, status: running\|done\|failed}` | upsert a row in the action timeline |
| `card` | `{request_id, kind: confirm\|ask\|handoff, title, body?, options?, risk?}` | show the card; answer with `ui.answer` |
| `card_close` | `{request_id}` | remove the card |
| `orb` | `{mode: idle\|listening\|thinking\|speaking, level?}` | orb state; `level` is 0–1 mic RMS |
| `settings` | `Settings` | refresh the panel |
| `onboarding` | `{needed: true}` | an action was refused because first-run consent is missing: open the setup wizard |
| `voice` | `{ready: true}` | the voice pipeline finished loading |
| `voice_install` | `{status: downloading\|loading\|done\|error, error?}` | model download progress |

Card answers: `confirm` takes `"yes"` or `"no"`; `ask` takes one of `options` or free text; `handoff` takes `"done"` or `"cancel"`. `options` on confirm and handoff cards only label the buttons; the answer values above do not change. An ask card has no cancel; Esc does nothing on it.

`cursor_path` is one event per move carrying the whole path. A new one replaces any flight in progress. `t` counts from when the client receives it. A single point (or zero duration) is a teleport: draw a ripple at the target.

The shell clears the timeline when state goes from `idle` to `running`. On disconnect it drops to idle and removes any cards, so a dead engine never leaves the border on.

`control.kill` and `control.resume` are idempotent: the shell's global shortcuts and the engine's own keyboard hook may both fire for the same key press.

## Binary frames (Phase 7)

Binary frames carry audio. Byte 0 is the kind, bytes 1–3 are reserved (zero), bytes 4–7 are a little-endian uint32 sequence number, and the rest is the payload.

| Kind | Direction | Payload |
|---|---|---|
| `0x01` | shell to engine | mic audio, 16 kHz mono PCM16 LE, 20 ms (640 bytes), already echo-cancelled |
| `0x02` | engine to shell | TTS audio, 24 kHz mono PCM16 LE, any length |
| `0x03` | engine to shell | flush: stop TTS playback now (barge-in); empty payload |

## Settings

```json
{ "speed": "normal", "narration": "brief", "max_long_edge": 1280, "model": "claude-sonnet-5-5", "effort": "medium",
  "voice": true, "wake_word": true, "keep_trajectories_days": 14, "consent_accepted": false }
```

`voice`, `wake_word`: booleans. `keep_trajectories_days`: 1–365. `consent_accepted`: boolean, set by the setup wizard; until it is true, nothing acts on the desktop. `speed`: `watch` | `normal` | `fast`. `narration`: `off` | `brief` | `detailed`. `max_long_edge`: 640–1920. `model`: `claude-sonnet-5-5` | `claude-opus-5-5`. `effort`: `low` | `medium` | `high` | `xhigh` | `max`.

## Engine-side shortcuts and lifecycle

The engine's own keyboard hook handles Ctrl+Alt+Shift+Backspace (kill) and Ctrl+Alt+Enter (resume), so both work in Claude Code mode without the shell. When spawned with `JARVIS_WATCH_STDIN=1`, the engine exits as soon as its stdin closes; the shell keeps that pipe open for the engine's lifetime.
