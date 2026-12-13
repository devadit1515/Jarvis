// Turns engine events into overlay and panel messages, converting physical
// pixels to DIP, and keeps the state a freshly loaded window needs to catch up.

import type { DipPoint, HistoryItem, OverlaySnapshot, TimelineRow } from '../shared/ipc'
import type { AgentState, CardEvent, EngineEventName, EngineEvents, Monitor, OrbMode, Settings } from '../shared/protocol'
import type { OverlayManager } from './overlays'
import type { PanelWindow } from './panel'
import { platform } from './platform'

const HISTORY_LIMIT = 300
const TIMELINE_LIMIT = 50
/** Events that mean the overlay is about to show something and must be on top. */
const RAISE_ON = new Set<EngineEventName>(['state', 'cursor_path', 'cursor_click', 'card', 'caption', 'timeline'])

interface OpenCard {
  card: CardEvent
  displayId: number
  anchor: DipPoint | null
}

export class ShellBridge {
  state: AgentState = 'idle'
  reason: string | null = null
  monitors: Monitor[] = []
  settings: Settings | null = null
  private timeline = new Map<string, TimelineRow>()
  private orb: { mode: OrbMode; level: number } = { mode: 'idle', level: 0 }
  private connected = false
  private activeDisplayId: number
  private cursor: DipPoint | null = null
  private cards = new Map<string, OpenCard>()
  private history: HistoryItem[] = []
  private partial: string | null = null

  onStateChange: (state: AgentState, reason: string | null) => void = () => undefined
  onSettings: (settings: Settings) => void = () => undefined
  onConnection: (connected: boolean) => void = () => undefined
  private voice = false
  private micUnavailable = false
  private firstRun = false
  onOnboardingNeeded: () => void = () => undefined
  onVoiceInstall: (event: EngineEvents['voice_install']) => void = () => undefined
  onVoiceReady: () => void = () => undefined

  constructor(
    private readonly overlays: OverlayManager,
    private readonly panel: PanelWindow
  ) {
    this.activeDisplayId = overlays.primaryId()
  }

  snapshot(): OverlaySnapshot {
    return {
      state: this.state,
      reason: this.reason,
      timeline: [...this.timeline.values()],
      orb: this.orb,
      connected: this.connected,
      activeDisplayId: this.activeDisplayId,
      cursor: this.cursor,
      voice: this.voice,
      micUnavailable: this.micUnavailable,
      setup: this.firstRun
    }
  }

  getHistory(): HistoryItem[] {
    return this.history
  }

  onOverlayReady(displayId: number): void {
    // Re-home cards whose display disappeared, then (re)send this display's cards.
    for (const open of this.cards.values()) {
      if (!this.overlays.hasDisplay(open.displayId)) {
        open.displayId = this.overlays.primaryId()
        open.anchor = null
      }
      if (open.displayId === displayId) this.overlays.sendTo(displayId, { type: 'card', card: open.card, anchor: open.anchor })
    }
  }

  setConnected(connected: boolean): void {
    if (this.connected === connected) return
    this.connected = connected
    this.overlays.broadcast({ type: 'connection', connected })
    this.onConnection(connected)
    if (!connected) {
      // Nothing is in control without an engine: drop the border, cards and orb state.
      this.applyState('idle', null)
      for (const id of [...this.cards.keys()]) this.closeCard(id)
      this.applyOrb('idle', 0)
      this.overlays.broadcast({ type: 'cursorAbort' })
    }
  }

  addHistory(role: HistoryItem['role'], text: string): void {
    const item: HistoryItem = { at: Date.now(), role, text }
    this.history.push(item)
    if (this.history.length > HISTORY_LIMIT) this.history.splice(0, this.history.length - HISTORY_LIMIT)
    this.panel.send({ type: 'history', item })
  }

  setSettings(settings: Settings): void {
    this.settings = settings
    this.panel.send({ type: 'settings', settings })
    const voice = settings.voice === true
    if (voice !== this.voice) {
      this.voice = voice
      this.overlays.broadcast({ type: 'voice', enabled: voice, unavailable: this.micUnavailable })
    }
    this.onSettings(settings)
  }

  /** Packaged first run: the engine environment is being installed. */
  setFirstRun(active: boolean): void {
    if (active === this.firstRun) return
    this.firstRun = active
    this.overlays.broadcast({ type: 'setup', active })
  }

  setMicUnavailable(unavailable: boolean): void {
    if (unavailable === this.micUnavailable) return
    this.micUnavailable = unavailable
    this.overlays.broadcast({ type: 'voice', enabled: this.voice, unavailable })
  }

  /** Live mic level from the audio window; only animates the orb while the engine says it is listening. */
  micLevel(level: number): void {
    if (this.orb.mode !== 'listening' && level > 0) return
    this.overlays.sendTo(this.overlays.primaryId(), { type: 'micLevel', level })
  }

  applyState(state: AgentState, reason: string | null): void {
    const prev = this.state
    // A new run starting after an idle period begins a fresh timeline.
    if (state === 'running' && prev === 'idle' && this.timeline.size > 0) {
      const anyRunning = [...this.timeline.values()].some((r) => r.status === 'running')
      if (!anyRunning) {
        this.timeline.clear()
        this.overlays.broadcast({ type: 'timelineClear' })
      }
    }
    this.state = state
    this.reason = reason
    this.overlays.broadcast({ type: 'state', state, reason })
    if (prev !== state) this.onStateChange(state, reason)
  }

  handleEvent(name: EngineEventName, params: unknown): void {
    if (RAISE_ON.has(name)) this.overlays.raise()
    switch (name) {
      case 'state': {
        const p = params as EngineEvents['state']
        if (p && (p.state === 'idle' || p.state === 'running' || p.state === 'paused')) this.applyState(p.state, p.reason ?? null)
        break
      }
      case 'cursor_path': {
        const p = params as EngineEvents['cursor_path']
        if (!p || !Array.isArray(p.points) || p.points.length === 0) break
        const plat = platform()
        const points = p.points.map(([t, x, y]): [number, number, number] => {
          const d = plat.physicalToDip(x, y)
          return [t, d.x, d.y]
        })
        const last = points[points.length - 1]
        const duration = typeof p.duration === 'number' ? p.duration : last[0]
        this.setCursor({ x: last[1], y: last[2] })
        this.overlays.broadcast({ type: 'cursorPath', startedAt: Date.now(), duration, speed: p.speed ?? 'normal', points })
        break
      }
      case 'cursor_click': {
        const p = params as EngineEvents['cursor_click']
        if (!p) break
        const d = platform().physicalToDip(p.x, p.y)
        this.setCursor(d)
        this.overlays.broadcast({ type: 'cursorClick', x: d.x, y: d.y, button: p.button ?? 'left', count: p.count ?? 1 })
        break
      }
      case 'cursor_abort':
        this.overlays.broadcast({ type: 'cursorAbort' })
        break
      case 'caption': {
        const p = params as EngineEvents['caption']
        if (!p || typeof p.text !== 'string') break
        const role = p.role === 'user' ? 'user' : 'assistant'
        const partial = Boolean(p.partial)
        this.overlays.broadcast({ type: 'caption', text: p.text, role, partial })
        if (partial && role === 'user') {
          this.partial = p.text
          this.panel.send({ type: 'partial', text: p.text })
        } else {
          if (role === 'user' && this.partial !== null) {
            this.partial = null
            this.panel.send({ type: 'partial', text: null })
          }
          if (p.text.trim()) this.addHistory(role, p.text)
        }
        break
      }
      case 'timeline': {
        const p = params as EngineEvents['timeline']
        if (!p || typeof p.id !== 'string') break
        const row: TimelineRow = { id: p.id, text: String(p.text ?? ''), status: p.status ?? 'running' }
        this.timeline.set(row.id, row)
        while (this.timeline.size > TIMELINE_LIMIT) this.timeline.delete(this.timeline.keys().next().value as string)
        this.overlays.broadcast({ type: 'timeline', row })
        break
      }
      case 'card': {
        const card = params as CardEvent
        if (!card || typeof card.request_id !== 'string') break
        const anchor = this.cursor
        const displayId = anchor ? this.overlays.displayIdAt(anchor) : this.overlays.primaryId()
        this.cards.set(card.request_id, { card, displayId, anchor })
        this.overlays.sendTo(displayId, { type: 'card', card, anchor })
        this.addHistory('system', `${cardLabel(card.kind)}: ${card.title}`)
        break
      }
      case 'card_close': {
        const p = params as EngineEvents['card_close']
        if (p && typeof p.request_id === 'string') this.closeCard(p.request_id)
        break
      }
      case 'orb': {
        const p = params as EngineEvents['orb']
        if (p && typeof p.mode === 'string') this.applyOrb(p.mode, typeof p.level === 'number' ? p.level : 0)
        break
      }
      case 'settings':
        if (params && typeof params === 'object') this.setSettings(params as Settings)
        break
      case 'onboarding':
        if ((params as EngineEvents['onboarding'])?.needed) this.onOnboardingNeeded()
        break
      case 'voice':
        if ((params as EngineEvents['voice'])?.ready) this.onVoiceReady()
        break
      case 'voice_install': {
        const p = params as EngineEvents['voice_install']
        if (p && typeof p.status === 'string') this.onVoiceInstall(p)
        break
      }
      default:
        // Unknown events are ignored by design (forward compatibility).
        break
    }
  }

  /** Locally forget a card the user answered (the engine will also send card_close). */
  closeCard(requestId: string): void {
    const open = this.cards.get(requestId)
    if (!open) return
    this.cards.delete(requestId)
    this.overlays.sendTo(open.displayId, { type: 'cardClose', requestId })
  }

  private applyOrb(mode: OrbMode, level: number): void {
    this.orb = { mode, level: Math.max(0, Math.min(1, level)) }
    this.overlays.broadcast({ type: 'orb', mode: this.orb.mode, level: this.orb.level })
  }

  private setCursor(p: DipPoint): void {
    this.cursor = p
    const id = this.overlays.displayIdAt(p)
    if (id !== this.activeDisplayId) {
      this.activeDisplayId = id
      this.overlays.broadcast({ type: 'activeDisplay', displayId: id })
    }
  }
}

function cardLabel(kind: CardEvent['kind']): string {
  return kind === 'confirm' ? 'Confirm' : kind === 'handoff' ? 'Your turn' : 'Question'
}
