# Backlog

Things to add or improve later, roughly in order of value. None of this is needed for the current version to work.

## Brains and providers

- **Local model brain through Ollama.** A second agent loop behind a `provider` setting (`anthropic` | `ollama`), talking to `http://localhost:11434/api/chat`. Translate the existing tools into Ollama's function-calling format. Re-create the computer actions (screenshot, click, type, key, scroll) as ordinary functions, so the existing `ComputerTools` still executes them through the policy gate. Send screenshots as images on user messages. Needs an installed model with tool calling, and ideally vision (check with `ollama show <model>`). Expect weaker click accuracy than Claude's native computer use, so this brain should lean on shortcuts, UI Automation and the browser layer.
- **Other cloud providers:** OpenAI or Gemini, with the same approach as the Ollama brain.
- **Claude through Amazon Bedrock, Google Vertex AI or Microsoft Foundry.** These use different credentials but the same models and computer-use tools, so it's a small change: a different SDK client class and a provider setting.
- **Claude Haiku 5.5 for pure conversation** (questions that need no tools), to cut cost and latency.
- **Server-side compaction** for very long conversations. Today the conversation resets after 30 minutes idle.

## Voice

- **Try it with a real voice.** Everything so far was tested with synthetic speech. Tune VAD thresholds, the end-of-turn silence (0.7 s) and the barge-in threshold (250 ms) on a real laptop mic.
- **Phase 0 spike 5:** confirm echo cancellation stops Jarvis from hearing its own TTS through the speakers.
- **Pipecat Smart Turn v3** on top of the silence threshold, for more natural end-of-turn detection.
- **Listen to the Kokoro voices** and pick a default by ear (`af_heart` was chosen from Kokoro's notes). Also compare int8 against fp32 quality.
- **Optional cloud voice plug-ins:** Deepgram Flux (STT), ElevenLabs Flash or Cartesia (TTS).
- **Custom wake-word model** trained with openWakeWord's notebook. Required before any commercial release, because the pre-trained `hey_jarvis` model is licensed for non-commercial use only.
- **Pin SHA-256 hashes** for downloaded model files (today only file sizes are checked).

## Desktop control

- **Multi-monitor and mixed-DPI testing:** rerun `spikes/spike2_sendinput_accuracy.py`, including a monitor to the left of or above the primary. Check that the ghost cursor crosses monitors cleanly.
- **Phase 0 spike 3:** turn on Chrome remote debugging, then check the DOM-to-screen mapping stays within 3 px at 100% and 150% page zoom.
- **OmniParser v2** grounding for canvas and custom-drawn apps where UI Automation sees nothing.
- **Spotify Web API** to play a track directly by ID (needs Spotify Premium and a developer app). Today Jarvis opens a search and clicks the top result.
- **Smarter `wait_for`:** wait for an element to appear (UIA or DOM), not just a window title or now-playing text.
- **Reflex mode for real-time tasks** such as Chrome's dinosaur game and similar "react when something appears" jobs. The normal loop (screenshot, think, act) takes seconds per step, far too slow for games that need reactions within about 100 ms. Instead, Claude looks at the screen once and sets up a small local controller, which then runs on its own at about 60 frames a second with no model calls. Design:
  - **Rules:** each rule says "if this zone fills with something unlike the background, press this key", optionally holding the key for a set time.
  - **Background:** taken fresh every frame as the most common colour, so night mode and dark themes work.
  - **Speed-ups:** zones drift further ahead over time as the game gets faster.
  - **Endless play:** a restart rule presses a key when the scene freezes after a crash.
  - **Runner preset:** builds the zones from the player's box and the ground line, so it works for any runner game, not just the dinosaur.
  - **Safety:** an allowlist of keys (no Enter, Tab, Win, Alt or Ctrl), a time cap, stop as soon as the focused window changes, stop on takeover or the kill switch, release every held key on exit, and one policy check at the start.
  - **Testing:** an original synthetic runner game in numpy, rather than a copy of the dinosaur game, so the controller can be tested without touching the desktop.

## Safety

- **Run the evals with credentials** (`engine/evals/run_evals.py`) and the manual checks it prints: takeover, kill switch, barge-in, muted run. Fix whatever fails.
- **More policy coverage** as real use turns up gaps, for example app-specific send buttons and file managers other than Explorer.
- **Consent reset** from the panel, so consent can be revoked without editing `settings.json`.

## Product and packaging

- **Code signing** for the installer, so Windows SmartScreen doesn't warn.
- **Auto-update** for the shell and engine.
- **Bundled offline engine** (PyInstaller or a prebuilt environment), so first launch doesn't need to download Python and dependencies.
- **Trajectory viewer** in the panel for replaying past tasks step by step.
- **macOS port** behind `engine/jarvis/platform/` (input, screen, accessibility tree, hooks) and the shell's platform module.
- **Rename before publishing.** "JARVIS" is Marvel IP, and `microsoft/JARVIS` already exists on GitHub. The app icon (`shell/build/icon.ico`, from `jarvis logo.jpg`) is arc-reactor artwork from the same franchise, so replace it with original artwork too. Both are fine for personal use.
