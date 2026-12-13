# Jarvis shell

The Electron side of Jarvis. It draws the overlay on every monitor (ghost cursor, amber in-control border, captions, action timeline, confirm and handoff cards, orb), owns the tray icon, global shortcuts, the panel, the setup wizard and the hidden audio window, and starts and supervises the Python engine in `../engine`. The protocol between the two is in `../docs/protocol.md`.

## Requirements

- Windows 11, Node.js 22 or later, npm.
- [uv](https://docs.astral.sh/uv/) on PATH. It runs the engine in development and is bundled into the installer.

Install dependencies once:

```
npm install
```

## Development

`npm run dev` starts the Vite dev server and Electron. The shell spawns the engine with `uv run --project ../engine jarvis-engine`, gives it a fresh port and two secrets (`JARVIS_TOKEN`, and `JARVIS_SHELL_TOKEN`, which marks the shell's own connection as privileged), and restarts it with backoff if it dies.

To work on the shell without the Python engine, run the mock engine in one terminal and the shell in another:

```
npm run mock-engine
npm run dev:mock
```

The mock speaks the same protocol. A typed task plays a scripted run (cursor flights, timeline steps, captions, a short quiet test tone and a confirm card). It also implements the setup wizard's calls (onboarding status, API key, a fake voice model download, memory). It starts with first-run consent not given, so the wizard opens; set `MOCK_CONSENT=1` to skip that.

Other useful commands:

- `npm run build` type-checks everything and builds into `out/`.
- `npm run start` runs the built app (`npm run start:mock` against the mock).

Environment variables:

| Variable | Effect |
|---|---|
| `JARVIS_ATTACH=1` | Attach to an engine that is already running (reads its `runtime.json`) instead of spawning one. Attached connections are unprivileged: card answers, tasks and settings changes are refused. |
| `JARVIS_RUNTIME_FILE` | Where to read `runtime.json` in attach mode (default `%APPDATA%\Jarvis\runtime.json`). |
| `JARVIS_REPO_ROOT` | Repository root, if the shell is not run from `shell/`. |
| `JARVIS_NO_CONTENT_PROTECTION=1` | Let the overlay appear in screenshots (it is normally excluded from screen capture). |
| `JARVIS_FAKE_MIC=1` | Feed a quiet synthetic tone into the capture path instead of the microphone. |
| `JARVIS_DEBUG=1` | Copy all renderer console output into the main process log. |

`electron . --quit` asks a running instance to exit cleanly.

## Layout

- `src/main/` is the main process. `engineSupervisor.ts` and `engineClient.ts` handle the engine process and connection. `bridge.ts` turns engine events into overlay and panel updates. `overlays.ts` manages one overlay window per display. `audio.ts` runs the hidden audio window. `setup.ts`, `panel.ts` and `tray.ts` are the other windows. Everything operating-system specific lives in `src/main/platform/`.
- `src/preload/` holds the narrow, sandboxed bridges each window gets.
- `src/renderer/` holds the overlay, panel, setup wizard and audio pages. Mic capture and TTS playback share one renderer, because Chromium's echo cancellation only removes audio it plays itself.
- `scripts/` holds the mock engine, the dev launcher and the packaging stage script.

## Packaging

```
npm run dist
```

This builds the app, stages the extra resources, and runs electron-builder. The result is a per-user NSIS installer at `release/Jarvis-Setup-<version>.exe`. It installs into `%LOCALAPPDATA%\Programs\Jarvis` without administrator rights.

`scripts/stage-resources.mjs` copies these into `dist/stage/` for the installer:

- The engine source: `pyproject.toml`, `uv.lock`, `.python-version` and the `jarvis/` package. It leaves out `.venv`, tests, evals and bytecode caches.
- `uv.exe`, taken from `JARVIS_UV_EXE` if set, otherwise from the `uv` on PATH. Nothing is downloaded.
- The third-party license notices.

The installed app runs the bundled engine with:

```
<resources>\uv.exe run --frozen --no-dev --project <resources>\engine jarvis-engine
```

with `UV_PROJECT_ENVIRONMENT`, `UV_PYTHON_INSTALL_DIR`, `UV_CACHE_DIR`, `JARVIS_MODELS` and `PYTHONPYCACHEPREFIX` pointing into `%LOCALAPPDATA%\Jarvis`. On the first launch uv downloads Python and the engine's dependencies, so the first start needs an internet connection and takes a few minutes. The panel and the orb say "Setting up Jarvis" meanwhile, and the health check waits up to 20 minutes instead of one. The voice models (about 560 MB) are downloaded separately, from the setup wizard.

The installer is not code signed. Windows SmartScreen shows an "unknown publisher" warning until it is. "Start Jarvis when I sign in" in the panel only works in the installed app.
