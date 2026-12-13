// Confirm / ask / handoff cards. They stay until answered: no timeout, no
// auto-accept. Enter = Yes / Done / first option, Esc = No / Cancel.

import type { DipPoint, DipRect } from '../../shared/ipc'
import type { CardEvent } from '../../shared/protocol'
import { forgetInteractive, makeInteractive } from './interactive'

interface CardView {
  card: CardEvent
  el: HTMLElement
  buttons: HTMLButtonElement[]
  input: HTMLInputElement | null
  error: HTMLElement
  busy: boolean
  shownAt: number
  primary: () => void
  secondary: (() => void) | null
}

const ANCHOR_GAP = 28
/**
 * Keyboard answers are ignored for this long after a card appears. The card
 * takes focus from whatever the user was typing in, and an Enter meant for
 * their document must not confirm a risky action.
 */
const KEY_ARM_MS = 700
const EDGE_MARGIN = 20

const KIND_LABEL: Record<CardEvent['kind'], string> = {
  confirm: 'Confirm',
  ask: 'Question',
  handoff: 'Your turn'
}

export class CardLayer {
  private views = new Map<string, CardView>()
  private order: string[] = []
  private origin: DipRect = { x: 0, y: 0, width: 0, height: 0 }
  private workArea: DipRect = { x: 0, y: 0, width: 0, height: 0 }

  constructor(private readonly root: HTMLElement) {
    // Capture phase so a focused button doesn't also fire its own click on Enter.
    document.addEventListener('keydown', (e) => this.onKey(e), true)
  }

  setGeometry(bounds: DipRect, workArea: DipRect): void {
    this.origin = bounds
    this.workArea = workArea
  }

  get count(): number {
    return this.views.size
  }

  show(card: CardEvent, anchor: DipPoint | null): void {
    if (this.views.has(card.request_id)) return
    const view = this.build(card)
    this.views.set(card.request_id, view)
    this.order.push(card.request_id)
    this.root.appendChild(view.el)
    this.place(view.el, anchor)
    requestAnimationFrame(() => view.el.classList.add('card--in'))
    if (this.views.size === 1) window.jarvisOverlay.setFocus(true)
    // Give main a moment to make the window focusable before moving focus.
    setTimeout(() => {
      if (!view.el.isConnected) return
      if (view.input && !card.options?.length) view.input.focus()
      else view.buttons[0]?.focus()
    }, 60)
  }

  close(requestId: string): void {
    const view = this.views.get(requestId)
    if (!view) return
    this.views.delete(requestId)
    this.order = this.order.filter((id) => id !== requestId)
    view.el.classList.remove('card--in')
    view.el.classList.add('card--out')
    forgetInteractive(view.el)
    setTimeout(() => view.el.remove(), 220)
    if (this.views.size === 0) window.jarvisOverlay.setFocus(false)
    else this.views.get(this.order[this.order.length - 1])?.buttons[0]?.focus()
  }

  private top(): CardView | undefined {
    const id = this.order[this.order.length - 1]
    return id ? this.views.get(id) : undefined
  }

  private onKey(e: KeyboardEvent): void {
    const view = this.top()
    if (!view || view.busy) return
    if ((e.key === 'Enter' || e.key === 'Escape') && (e.repeat || performance.now() - view.shownAt < KEY_ARM_MS)) {
      e.preventDefault()
      e.stopPropagation()
      return
    }
    if (e.key === 'Enter') {
      e.preventDefault()
      e.stopPropagation()
      const active = document.activeElement
      // A focused option button answers with itself; otherwise Enter is the primary answer.
      if (active instanceof HTMLButtonElement && view.buttons.includes(active)) active.click()
      else view.primary()
    } else if (e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      if (view.secondary) view.secondary()
      else if (view.input && view.input.value) view.input.value = ''
    }
  }

  private build(card: CardEvent): CardView {
    const el = document.createElement('div')
    el.className = `card card--${card.kind}`
    el.setAttribute('role', 'dialog')
    el.setAttribute('aria-modal', 'false')
    const titleId = `card-title-${card.request_id}`
    el.setAttribute('aria-labelledby', titleId)

    const head = div('card__head')
    const kind = span('card__kind', KIND_LABEL[card.kind] ?? 'Jarvis')
    head.appendChild(kind)
    if (card.risk) head.appendChild(span(`card__risk card__risk--${riskTone(card.risk)}`, riskLabel(card.risk)))
    const replay = document.createElement('button')
    replay.type = 'button'
    replay.className = 'card__replay'
    replay.setAttribute('aria-label', 'Say the question again')
    replay.title = 'Say the question again'
    replay.appendChild(speakerIcon())
    replay.addEventListener('click', () => void window.jarvisOverlay.replay(card.request_id))
    head.appendChild(replay)
    el.appendChild(head)

    const title = document.createElement('h2')
    title.className = 'card__title'
    title.id = titleId
    title.textContent = card.title
    el.appendChild(title)
    if (card.body) el.appendChild(p('card__body', card.body))

    const actions = div('card__actions')
    const buttons: HTMLButtonElement[] = []
    const error = div('card__error')
    error.setAttribute('role', 'alert')
    let input: HTMLInputElement | null = null
    let primary: () => void
    let secondary: (() => void) | null = null

    const view: CardView = {
      card,
      el,
      buttons,
      input: null,
      error,
      busy: false,
      shownAt: performance.now(),
      primary: () => undefined,
      secondary: null
    }
    const send = (answer: string): void => void this.answer(view, answer)
    const addButton = (label: string, answer: string, variant: 'primary' | 'secondary' | 'option', key?: string): void => {
      const b = document.createElement('button')
      b.type = 'button'
      b.className = `btn btn--${variant}`
      b.appendChild(span('btn__label', label))
      if (key) b.appendChild(span('btn__key', key))
      b.addEventListener('click', () => send(answer))
      actions.appendChild(b)
      buttons.push(b)
    }

    if (card.kind === 'confirm') {
      const [yes, no] = labelsFrom(card.options, 'Yes', 'No')
      addButton(yes, 'yes', 'primary', 'Enter')
      addButton(no, 'no', 'secondary', 'Esc')
      primary = () => send('yes')
      secondary = () => send('no')
    } else if (card.kind === 'handoff') {
      const [done, cancel] = labelsFrom(card.options, 'Done', 'Cancel')
      addButton(done, 'done', 'primary', 'Enter')
      addButton(cancel, 'cancel', 'secondary', 'Esc')
      primary = () => send('done')
      secondary = () => send('cancel')
    } else {
      const options = (card.options ?? []).filter((o) => typeof o === 'string' && o.trim())
      options.forEach((o, i) => addButton(o, o, i === 0 ? 'primary' : 'option', i === 0 ? 'Enter' : undefined))
      actions.classList.add('card__actions--options')
      const form = document.createElement('form')
      form.className = 'card__free'
      input = document.createElement('input')
      input.type = 'text'
      input.className = 'card__input'
      input.placeholder = options.length ? 'Or type an answer' : 'Type your answer'
      input.setAttribute('aria-label', 'Your answer')
      input.autocomplete = 'off'
      input.spellcheck = true
      const sendBtn = document.createElement('button')
      sendBtn.type = 'submit'
      sendBtn.className = 'btn btn--option btn--send'
      sendBtn.textContent = 'Send'
      form.appendChild(input)
      form.appendChild(sendBtn)
      form.addEventListener('submit', (e) => {
        e.preventDefault()
        const text = input!.value.trim()
        if (text) send(text)
      })
      buttons.push(sendBtn)
      const inp = input
      primary = () => {
        const text = inp.value.trim()
        if (text) send(text)
        else if (options.length) send(options[0])
      }
    }

    if (buttons.length && card.kind !== 'ask') el.appendChild(actions)
    if (card.kind === 'ask') {
      if (actions.childElementCount) el.appendChild(actions)
      el.appendChild(input!.parentElement!)
    }
    el.appendChild(error)

    view.input = input
    view.primary = primary
    view.secondary = secondary
    makeInteractive(el)
    return view
  }

  private async answer(view: CardView, answer: string): Promise<void> {
    if (view.busy) return
    view.busy = true
    view.error.textContent = ''
    view.el.classList.add('card--busy')
    for (const b of view.buttons) b.disabled = true
    if (view.input) view.input.disabled = true
    const res = await window.jarvisOverlay.answer(view.card.request_id, answer)
    if (res.ok) {
      this.close(view.card.request_id)
      return
    }
    view.busy = false
    view.el.classList.remove('card--busy')
    for (const b of view.buttons) b.disabled = false
    if (view.input) view.input.disabled = false
    view.error.textContent = `Couldn't send that: ${res.error.message}`
    view.buttons[0]?.focus()
  }

  /** Beside the ghost cursor (below-right, flipping to stay on screen), or centred in the work area. */
  private place(el: HTMLElement, anchor: DipPoint | null): void {
    const w = el.offsetWidth
    const h = el.offsetHeight
    const wa = {
      left: this.workArea.x - this.origin.x + EDGE_MARGIN,
      top: this.workArea.y - this.origin.y + EDGE_MARGIN,
      right: this.workArea.x - this.origin.x + this.workArea.width - EDGE_MARGIN,
      bottom: this.workArea.y - this.origin.y + this.workArea.height - EDGE_MARGIN
    }
    let x: number
    let y: number
    if (anchor) {
      const ax = anchor.x - this.origin.x
      const ay = anchor.y - this.origin.y
      x = ax + ANCHOR_GAP
      y = ay + ANCHOR_GAP
      if (x + w > wa.right) x = ax - ANCHOR_GAP - w
      if (y + h > wa.bottom) y = ay - ANCHOR_GAP - h
    } else {
      x = (wa.left + wa.right - w) / 2
      y = (wa.top + wa.bottom - h) / 2
    }
    x = Math.max(wa.left, Math.min(x, wa.right - w))
    y = Math.max(wa.top, Math.min(y, wa.bottom - h))
    // Several open cards cascade slightly so none hides another completely.
    const offset = (this.views.size - 1) * 18
    el.style.left = `${Math.round(x + offset)}px`
    el.style.top = `${Math.round(y + offset)}px`
  }
}

function labelsFrom(options: string[] | undefined, a: string, b: string): [string, string] {
  if (options && options.length === 2 && options.every((o) => typeof o === 'string' && o.trim())) return [options[0], options[1]]
  return [a, b]
}

function riskTone(risk: string): 'high' | 'medium' | 'low' {
  const r = risk.toLowerCase()
  if (r.includes('high')) return 'high'
  if (r.includes('low')) return 'low'
  return 'medium'
}

function riskLabel(risk: string): string {
  const r = risk.trim()
  if (!r) return ''
  const pretty = r.charAt(0).toUpperCase() + r.slice(1)
  return /risk/i.test(r) ? pretty : `${pretty} risk`
}

function div(cls: string): HTMLDivElement {
  const d = document.createElement('div')
  d.className = cls
  return d
}

function span(cls: string, text: string): HTMLSpanElement {
  const s = document.createElement('span')
  s.className = cls
  s.textContent = text
  return s
}

function p(cls: string, text: string): HTMLParagraphElement {
  const e = document.createElement('p')
  e.className = cls
  e.textContent = text
  return e
}

function speakerIcon(): SVGSVGElement {
  const ns = 'http://www.w3.org/2000/svg'
  const svg = document.createElementNS(ns, 'svg')
  svg.setAttribute('viewBox', '0 0 24 24')
  svg.setAttribute('width', '18')
  svg.setAttribute('height', '18')
  svg.setAttribute('aria-hidden', 'true')
  const body = document.createElementNS(ns, 'path')
  body.setAttribute('d', 'M4 9.5v5h3.5L12 18.5v-13L7.5 9.5H4z')
  body.setAttribute('fill', 'currentColor')
  const wave1 = document.createElementNS(ns, 'path')
  wave1.setAttribute('d', 'M15.5 9a4 4 0 0 1 0 6')
  const wave2 = document.createElementNS(ns, 'path')
  wave2.setAttribute('d', 'M18 6.5a7.5 7.5 0 0 1 0 11')
  for (const w of [wave1, wave2]) {
    w.setAttribute('fill', 'none')
    w.setAttribute('stroke', 'currentColor')
    w.setAttribute('stroke-width', '1.8')
    w.setAttribute('stroke-linecap', 'round')
  }
  svg.append(body, wave1, wave2)
  return svg
}
