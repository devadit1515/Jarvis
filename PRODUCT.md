# Product

## Register

product

## Users

A single user — the owner of the machine, addressed as **"Master."** This is a personal,
single-operator system running locally on their Windows 11 PC. There is no multi-user,
no onboarding-for-strangers, no public surface. Every design decision optimizes for one
person who uses this daily and wants it to feel like *their* piece of future tech.

Context of use: at their personal computer, hands-free where possible (voice-first), often
glancing at a HUD-style dashboard rather than reading dense screens. The job to be done:
*"Talk to my computer and have it understand me, brief me, and act on my behalf."*

## Product Purpose

**Jarvis** — a fully local, voice-driven assistant that listens, understands, and acts on the
user's computer. It is meant to feel like a piece of 22nd-century technology: a loyal AI that
greets its master, can be commanded by voice, automates tasks, and controls the machine.

Experience spine: a clap/action trigger → a futuristic lock screen → camera-based Face ID (opens
only for the user) → a minimalist HUD dashboard centered on *"Welcome Master — what do you want
to do today?"* → voice commands, scheduled automations, and real computer control.

**First feature:** an on-command, detailed **daily news briefing** — spoken aloud by Jarvis while
a synced visual HUD shows the stories.

Success looks like: the user feels they are commanding bespoke future tech, not operating an app.
Function and *spectacle* are equally weighted — the look is half the product.

## Brand Personality

Three words: **futuristic, devoted, effortless.**

Persona — **the loyal butler.** Formal, composed, anticipatory. Addresses the user as "Master,"
never overfamiliar, never chatty for its own sake. Calm confidence; it makes hard things look
easy. Visual mood: **Iron Man / Stark HUD** — holographic depth, layered floating panels, warm
glowing energy (gold/cyan family), subtle ambient motion that makes the interface feel *alive*
and personal rather than cold. "Welcome Master" should land with warmth, not like a system prompt.

## Anti-references

This must NOT look or feel like any of the following:

- **Generic smart-speaker apps** (Alexa / Google Home) — rounded friendly cards, pastel, consumer-y.
- **Gamer RGB / edgy chrome** — rainbow RGB, angular aggression, "dragon energy." Tacky, not premium.
- **Corporate SaaS dashboards** — white cards, blue links, charts-everywhere analytics-tool look.
- **Cluttered sci-fi noise** — walls of fake readouts and panels. Sci-fi should be calm and confident,
  not busy. Minimalism is the rule; every element must earn its place.

## Design Principles

1. **Alive, not cold.** Ambient motion, glow, and depth make it feel like a companion that's awake —
   warmth via Iron Man energy, not HAL-style sterility. Motion is part of the build, never an afterthought.
2. **Calm minimalism over sci-fi clutter.** One confident focal point per screen. Negative space is
   a feature. Never add a readout just because it "looks futuristic."
3. **Voice-first, glance-second.** The primary interface is speech; the screen confirms and dramatizes.
   The HUD supports the conversation, it doesn't replace it.
4. **Spectacle is a requirement, not a nice-to-have.** Each surface should make the user feel they own
   future tech. If a screen is merely functional, it's unfinished.
5. **Devoted restraint.** The butler persona shows in the design: composed, premium, anticipatory —
   never loud, never demanding attention it didn't earn.

## Accessibility & Inclusion

Single-user personal system, so no broad audience matrix — but craft baselines still hold:

- **Contrast:** glowing accents on dark backgrounds must keep body text ≥4.5:1. Glow ≠ legibility;
  text never relies on a faint neon-on-near-black that fails contrast.
- **Reduced motion:** the experience leans heavily on ambient motion — every animation needs a
  `prefers-reduced-motion: reduce` fallback (crossfade/instant) so it degrades gracefully.
- **Voice-first means audio-first:** spoken output is primary, but all spoken content also appears
  on-screen (the synced HUD), so nothing is audio-only.
