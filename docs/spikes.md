# Phase 0 spike results

Machine: Windows 11 (build 26300), Intel Core Ultra 9 285H, Intel Arc 140T iGPU (no CUDA), 31 GB RAM, one 2560x1440 monitor at 100% scaling. Chrome 158.

| # | Question | Result |
|---|---|---|
| 1 | Is the content-protected overlay excluded from captures? | **Pass** for both dxcam and mss |
| 2 | Does SendInput absolute positioning land within 2 px? | **Pass** on this monitor (30/30 exact); multi-monitor and mixed DPI not testable here |
| 3 | Does chrome-devtools-mcp `--autoConnect` attach to the user's Chrome? | **Blocked on a one-time user step**: remote debugging is off |
| 4 | STT/TTS latency and accuracy on this PC | See `spike4_voice.md` |
| 5 | Does Chromium echo cancellation stop Jarvis transcribing its own TTS? | **Not run yet**: needs the Phase 7 audio bridge and speakers on |

## 1. Content protection

`spikes/spike1_content_protection.py` shows a confirm card through the real shell and engine, then captures the primary monitor with dxcam and with mss.

- With `setContentProtection(true)`, neither capture contains the card or its caption.
- With protection disabled (`JARVIS_NO_CONTENT_PROTECTION=1`), both captures show them.

The overlay therefore never appears in the agent's own screenshots, and the hide-for-one-frame fallback in the plan is not needed.

## 2. SendInput accuracy

`spikes/spike2_sendinput_accuracy.py` moves the cursor to a 6x5 grid on each monitor through the raw normalised mapping (`MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK`, `x * 65535 / (width - 1)`) with no correction, then reads `GetCursorPos`.

- With hands off the mouse, all 30 points land exactly (0 px error).
- An earlier run reported misses of up to 33 px. Those came from the user moving the mouse during the run; the low-level hook confirmed physical input at the time.
- The actuator still checks where each move landed and corrects any systematic offset, so mixed-DPI layouts that map slightly differently are covered.

To do on a multi-monitor, mixed-DPI setup: rerun the spike there, including a monitor left of or above the primary.

## 3. Chrome attach

`chrome-devtools-mcp@latest --autoConnect --no-usage-statistics` starts, and it exposes `take_snapshot`, `click`, `fill`, `evaluate_script`, `navigate_page` and other tools. `list_pages` fails with "Could not find DevToolsActivePort" because remote debugging is not enabled.

To finish this spike, the user opens `chrome://inspect/#remote-debugging` once and turns it on. The DOM-to-screen mapping uses the UIA Document element of the Chrome window as the content pane. That lookup works today: it returned `(0, 121, 2560x1271)` for a maximised Chrome window. What remains is checking the 3 px tolerance at 100% and 150% page zoom.

## 5. Echo cancellation

Still to do once the audio bridge exists: play TTS through the overlay renderer while the mic is open in the same renderer, and confirm that STT does not pick up Jarvis's own voice.
