import type { DipRect, OverlayInit, OverlayMessage } from '../../shared/ipc'
import type { AgentState, OrbMode } from '../../shared/protocol'
import { Captions } from './captions'
import { CardLayer } from './cards'
import { GhostCursor } from './ghost'
import { Timeline } from './timeline'

const api = window.jarvisOverlay
const $ = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T

const borderEl = $('border')
const pillEl = $('pill')
const orbEl = $('orb')
const bubbleEl = $('bubble')
const ghost = new GhostCursor($<HTMLCanvasElement>('ghost'))
const cards = new CardLayer($('cards'))
const timeline = new Timeline($('timeline'))
const captions = new Captions($('captions'))

let init: OverlayInit | null = null
let activeDisplayId = -1
let connected = false
let orbMode: OrbMode = 'idle'
let voiceOn = false
let micUnavailable = false
let firstRun = false

// ------------------------------------------------------------------ label bubble

const BUBBLE_OFFSET = { x: 12, y: 7 }
let labelTarget = ''
let labelShown = ''
let typeTimer = 0

function setLabel(text: string | null): void {
  const next = text ?? ''
  if (next === labelTarget) return
  labelTarget = next
  window.clearTimeout(typeTimer)
  labelShown = ''
  bubbleEl.textContent = ''
  if (next && ghost.visible) ghost.touch()
  typeNext()
}

function typeNext(): void {
  if (labelShown.length >= labelTarget.length) return
  labelShown = labelTarget.slice(0, labelShown.length + 1)
  bubbleEl.textContent = labelShown
  if (ghost.visible) ghost.touch()
  // 30-60 ms per character reads like speech rather than a ticker.
  typeTimer = window.setTimeout(typeNext, 30 + Math.random() * 30)
}

ghost.onFrame = (center, opacity) => {
  // With a card open beside the cursor, the card carries the message; the label would only sit under it.
  const show = center !== null && labelShown.length > 0 && opacity > 0.02 && cards.count === 0
  bubbleEl.classList.toggle('bubble--visible', show)
  if (show) {
    bubbleEl.style.opacity = String(opacity)
    bubbleEl.style.transform = `translate(${Math.round(center.x + BUBBLE_OFFSET.x)}px, ${Math.round(center.y + BUBBLE_OFFSET.y)}px)`
  }
}

// ------------------------------------------------------------------ state, orb, layout

function applyState(state: AgentState, reason: string | null): void {
  document.body.dataset.state = state
  borderEl.classList.toggle('border--on', state === 'running')
  pillEl.classList.toggle('pill--on', state === 'paused')
  pillEl.replaceChildren()
  if (state === 'paused') {
    const main = document.createElement('span')
    main.className = 'pill__main'
    main.textContent = 'Paused'
    const hint = document.createElement('span')
    hint.className = 'pill__hint'
    hint.textContent = 'press Ctrl+Alt+Enter or say "continue"'
    const dot = document.createElement('span')
    dot.className = 'pill__dot'
    pillEl.append(dot, main, hint)
    if (reason) {
      const r = document.createElement('span')
      r.className = 'pill__reason'
      r.textContent = reason
      pillEl.appendChild(r)
    }
  }
  timeline.setState(state)
}

function applyOrb(mode: OrbMode, level: number): void {
  orbMode = mode
  const muted = connected && (!voiceOn || micUnavailable)
  orbEl.className = `orb orb--${connected ? mode : 'offline'}${muted ? ' orb--muted' : ''}${connected && voiceOn && micUnavailable ? ' orb--mic-unavailable' : ''}`
  orbEl.title = !voiceOn ? 'Voice is off' : micUnavailable ? 'Microphone unavailable' : ''
  if (!connected && firstRun) {
    orbEl.className = 'orb orb--setup'
    orbEl.title = 'Setting up Jarvis (first run, a few minutes)'
  }
  orbEl.style.setProperty('--level', level.toFixed(3))
}

function applyLayout(i: OverlayInit): void {
  const b: DipRect = i.bounds
  const wa: DipRect = i.workArea
  const root = document.documentElement.style
  root.setProperty('--wa-top', `${wa.y - b.y}px`)
  root.setProperty('--wa-left', `${wa.x - b.x}px`)
  root.setProperty('--wa-right', `${b.x + b.width - (wa.x + wa.width)}px`)
  root.setProperty('--wa-bottom', `${b.y + b.height - (wa.y + wa.height)}px`)
  document.body.classList.toggle('is-primary', i.primary)
  ghost.setBounds(b)
  cards.setGeometry(b, wa)
}

function applyActiveDisplay(id: number): void {
  activeDisplayId = id
  const active = init !== null && init.displayId === id
  document.body.classList.toggle('is-active', active)
  if (!active) captions.clear()
}

// ------------------------------------------------------------------ messages

api.onMessage((msg: OverlayMessage) => {
  switch (msg.type) {
    case 'init': {
      init = msg.init
      applyLayout(msg.init)
      const s = msg.snapshot
      connected = s.connected
      voiceOn = s.voice
      micUnavailable = s.micUnavailable
      firstRun = s.setup
      applyState(s.state, s.reason)
      applyOrb(s.orb.mode, s.orb.level)
      timeline.reset(s.timeline)
      applyActiveDisplay(s.activeDisplayId)
      ghost.restoreAt(s.cursor)
      setLabel(timeline.currentStep)
      break
    }
    case 'state':
      applyState(msg.state, msg.reason)
      break
    case 'cursorPath':
      ghost.fly(msg.startedAt, msg.duration, msg.points)
      break
    case 'cursorClick':
      ghost.click(msg.x, msg.y, msg.count)
      break
    case 'cursorAbort':
      ghost.abort()
      break
    case 'caption':
      if (init && init.displayId === activeDisplayId) captions.show(msg.text, msg.role, msg.partial)
      break
    case 'timeline':
      timeline.upsert(msg.row)
      setLabel(timeline.currentStep)
      break
    case 'timelineClear':
      timeline.clear()
      setLabel(null)
      break
    case 'card':
      cards.show(msg.card, msg.anchor)
      ghost.setHold(msg.anchor !== null)
      break
    case 'cardClose':
      cards.close(msg.requestId)
      if (cards.count === 0) ghost.setHold(false)
      break
    case 'orb':
      applyOrb(msg.mode, msg.level)
      break
    case 'activeDisplay':
      applyActiveDisplay(msg.displayId)
      break
    case 'connection':
      connected = msg.connected
      applyOrb(orbMode, 0)
      break
    case 'voice':
      voiceOn = msg.enabled
      micUnavailable = msg.unavailable
      applyOrb(orbMode, 0)
      break
    case 'setup':
      firstRun = msg.active
      applyOrb(orbMode, 0)
      break
    case 'micLevel':
      // The engine decides when Jarvis is listening; the live level only animates that state.
      if (orbMode === 'listening') orbEl.style.setProperty('--level', msg.level.toFixed(3))
      break
  }
})

api.ready()
