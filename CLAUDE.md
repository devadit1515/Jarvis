# Jarvis — Project Context

> Master context file for the Jarvis project. Loaded every session. Keep this updated as the
> project's source of truth. Design identity lives in [PRODUCT.md](PRODUCT.md) — don't duplicate it.

## What this is

A **fully local, voice-driven AI assistant** for the user's Windows 11 PC — meant to feel like a
piece of 22nd-century technology (Iron Man's Jarvis, not a chatbot in a box). It listens,
understands, talks back, controls the computer, and automates tasks. The **look is half the point**:
insanely cool, futuristic, minimalist.

The user is a single operator, addressed as **"Master."** Personal system, no multi-user, no public
surface, runs only on their machine.

## HARD CONSTRAINT — FREE ONLY (non-negotiable)

**The user will NOT pay for ANYTHING except Claude Code itself.** This explicitly includes the
**Claude / Anthropic API** — it is OFF the table. Every component must be **free**: no paid APIs,
no paid SaaS, no paid keys, no metered services, no free-trials-that-bill.

**Clarification (user, updated):** Claude *may* be used as the brain "only wherever absolutely
necessary" — BUT only through the **existing Max subscription**, never via the metered Claude API.

Consequences to design around — the brain is a **hybrid**, both halves free:
- **Local LLM (Ollama, e.g. Llama/Qwen/Mistral):** free, offline, unlimited. Default for fast/simple
  work — wake/intent parsing, routing, quick replies, "what's the news" detection. Also satisfies
  "runs only on my computer."
- **Claude via the Max plan (NOT the API):** for the hard reasoning — news-briefing synthesis,
  multi-step automation. Drive it through **Claude Code headless (`claude -p`) or the Claude Agent
  SDK using subscription/OAuth auth** so tokens draw from the Max plan quota, not a separate bill.
  **NEVER** wire the app to `ANTHROPIC_API_KEY` / console.anthropic.com — that is separate
  pay-per-token billing the Max plan does not cover.
  - Trade-offs to respect: Max rolling usage caps (5-hour + weekly) → use sparingly, route easy
    things to the local LLM; higher latency than a raw API call → fine for briefings/automation.
- **News, STT, TTS, Face ID, etc.** must all use free/open/local options (RSS, local Whisper, local
  TTS, OpenCV/face_recognition). No paid news APIs.
- Before adding ANY dependency or service: confirm it is free with no billing. If unsure, ask.

## How we work together (operating agreement)

- **Claude writes 100% of the code.** The user writes nothing. Do not hand the user code to write.
- **Ponytail / lazy-efficient mode:** shortest diff that actually works, reuse before building,
  stdlib/native before new deps, no speculative scaffolding. Understand fully, then be lazy.
- **Every detail the user says is critical context** — capture decisions here as they're made.
- We are currently in **brainstorming / planning**, not building. Do not start implementation until
  the user explicitly says go.

## Target experience (the spine)

1. **Trigger** — a clap (or other action, TBD together) wakes Jarvis.
2. **Lock screen** — a futuristic lock screen appears.
3. **Face ID** — camera unlocks **only** when the user's face is present.
4. **Dashboard** — minimalist futuristic HUD, centerpiece *"Welcome Master — what do you want to do today?"*
5. **Acts** — executes voice commands; supports **scheduled automation** (e.g. do X daily at a set time).

## Architecture model (5 stages)

1. **Ears** — mic capture + trigger detection + speech-to-text (STT)
2. **Brain** — the LLM that interprets intent and decides actions
3. **Hands** — executes on the computer (the "full access" layer; needs a safety valve)
4. **Mouth** — text-to-speech (TTS)
5. **Face** — the futuristic HUD/dashboard UI

## Open decisions (revisit as we go)

- **Brain location:** local LLM (private/offline/free, weaker) vs cloud LLM (smarter, data leaves box,
  API cost). "Runs only on my computer" — needs clarification for the brain specifically.
- **"Full access" guardrails:** voice + LLM + arbitrary shell = a misheard command can wreck the machine.
  Need a confirmation/safety layer for destructive actions.
- **Trigger mechanism:** clap vs wake word vs hotkey — to be designed together later.
- **Tech stack:** not chosen yet. Likely a fancy web/Electron/Tauri HUD frontend + Python backend for
  AI/automation. Decide when we commit to building.

---

## FEATURE 1 (current focus): Daily News Briefing

On-command (for now), spoken + visual HUD briefing of detailed daily news.

### Locked
- **Delivery:** Spoken + visual HUD — Jarvis narrates aloud while the dashboard shows synced story cards.
- **Trigger:** On command ("Jarvis, what's the news?"). Scheduling deferred to the automation feature.

### Recommended approach (proposed, not final)
- **Source:** RSS feeds (free, no API key, no rate limits, robust) for the daily briefing. Consider a
  search API or web search later *only if* the user wants on-demand "research topic X" deep-dives.
- **"In detail":** feeds give headlines + short summaries; the **Brain (LLM)** synthesizes them into a
  cohesive ~2-3 min anchor-style briefing ranked by the user's interests. Mouth narrates, Face shows cards.

### Still discussing
- News source (RSS vs API) — user said "wait", wants to discuss further.
- Topics/categories — user said "wait", wants to discuss further.

---

## FEATURE 2 (captured, not yet detailed): Voice-Driven "Build & Do" from the HUD

The core realization: **Jarvis is a voice + HUD shell around Claude Code running on the Max plan.**
The "Hands" stage = Claude Code itself, driven by voice and pointed at the right folder.

The flow the user described:
1. From the dashboard, **speak** a request ("build me X", "make a Word doc that does Y") — just 1-2 lines.
2. Jarvis already knows **how the user works** (from imported past conversations) and **where projects go**
   (a workspace configured once), so the short request is enough.
3. Jarvis goes to the right folder, **does the work** (writes + runs code, generates the document), via
   Claude Code headless / Agent SDK on the Max subscription.
4. The **HUD shows the result** — file tree, run output, a rendered document preview — so the user
   **never has to open VS Code**.

### Key implications
- **The HUD is a result *viewer*, not a code editor** — render: (a) what got built (file tree), (b) what
  happened when it ran (stdout/preview), (c) documents (rendered .docx/PDF preview + "open it" button).
  No editor to build.
- **"How Master works" profile (personalization/memory):** one-time import of the user's past Claude
  conversation exports, distilled into a persistent profile injected into every build. Free + fully local.
- **Workspace setup once:** a configured projects root; a voice command creates/picks the subfolder.
- **Document generation is free + local:** Claude Code can produce .docx/PDF locally (python-docx, etc.).

### BUILT — Engine v1: `jarvis-build.ps1`
The headless engine the voice/HUD will call. Locked config (user-specified):
- **Project root:** `C:\Users\devad\OneDrive\Desktop` (folder made here on every "make a project").
- **Model:** `opus` (Opus 4.8) · **Effort:** `xhigh` — baked into a project-scoped
  `.claude/settings.json` per build (avoids the PS 5.1 `--settings` inline-JSON quoting bug).
- **Runs:** `claude -p --model opus --dangerously-skip-permissions` in the new folder → builds
  hands-free on the Max plan (no API cost) → lists files + opens the folder in Explorer.
- Usage: `.\jarvis-build.ps1 -Name "snake" -Request "a playable snake game in one html file"`.
- **Safety ceiling (ponytail):** `--dangerously-skip-permissions` bypasses ALL checks; acceptable
  only because each build starts in a fresh EMPTY folder. Upgrade path: scoped `--allowedTools`
  + a confirm gate for destructive ops once the HUD can prompt.

### BUILT — App launcher (v0 dashboard): `jarvis.ps1` + `install-jarvis-app.ps1`
- `jarvis.ps1`: minimal on-brand WinForms window (dark + cyan, "Welcome Master - what do you want
  to build?") with project-name + description inputs and a BUILD button → fires `jarvis-build.ps1`
  in a visible window. This is the clickable front door / seed of the real HUD.
- `install-jarvis-app.ps1`: generates `assets/jarvis.ico` (arc-reactor style, PNG-in-ICO), creates
  Desktop + Start Menu shortcuts (launch the launcher windowless), attempts taskbar pin.
- **Taskbar pin can't be scripted on Win11** (Microsoft blocked it) → user pins manually once:
  right-click Desktop JARVIS → "Pin to taskbar". Desktop + Start Menu are automatic.

### Open questions (to detail later)
- Live output streaming to a HUD (v1 shows Claude's final summary + file tree; not token-live yet).
- How to import/distill past conversations into the "how I work" profile (format, refresh cadence).
- HUD result-viewer scope: how rich the previews need to be (run output vs live app vs doc render).
- Voice trigger + STT layer that feeds the engine.

---

## Design identity

See [PRODUCT.md](PRODUCT.md) for the full strategic identity. In short: **register = product**;
persona = **loyal butler** (formal, devoted, "Master"); mood = **Iron Man / Stark HUD** (holographic,
warm gold/cyan glow, alive). Anti-references: generic smart-speaker apps, gamer RGB, corporate SaaS
dashboards, cluttered sci-fi noise. Principles: alive-not-cold, calm minimalism, voice-first, spectacle
is required, devoted restraint.
