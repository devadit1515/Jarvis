// Caption strip (bottom centre of the active display). A partial user caption
// replaces the previous partial; captions fade after a few seconds.

import type { CaptionRole } from '../../shared/protocol'

const MAX_LINES = 2
const BASE_HOLD_MS = 3500
const PER_CHAR_MS = 45
const MAX_HOLD_MS = 9000

interface Line {
  el: HTMLDivElement
  timer: number
}

export class Captions {
  private lines: Line[] = []
  private partial: Line | null = null

  constructor(private readonly root: HTMLElement) {}

  show(text: string, role: CaptionRole, partial: boolean): void {
    if (role === 'user' && this.partial) {
      // Update the in-progress user line in place; a final user caption settles it.
      const line = this.partial
      this.fill(line.el, text, role)
      this.arm(line, partial ? MAX_HOLD_MS : holdFor(text))
      if (!partial) this.partial = null
      return
    }
    const el = document.createElement('div')
    this.fill(el, text, role)
    this.root.appendChild(el)
    requestAnimationFrame(() => el.classList.add('caption--in'))
    const line: Line = { el, timer: 0 }
    this.lines.push(line)
    if (role === 'user' && partial) this.partial = line
    this.arm(line, partial ? MAX_HOLD_MS : holdFor(text))
    while (this.lines.length > MAX_LINES) this.remove(this.lines[0])
  }

  clear(): void {
    for (const l of [...this.lines]) this.remove(l)
  }

  private fill(el: HTMLDivElement, text: string, role: CaptionRole): void {
    el.className = `caption caption--${role}${el.classList.contains('caption--in') ? ' caption--in' : ''}`
    el.replaceChildren()
    if (role === 'user') {
      const who = document.createElement('span')
      who.className = 'caption__who'
      who.textContent = 'You'
      el.appendChild(who)
    }
    const t = document.createElement('span')
    t.className = 'caption__text'
    t.textContent = text
    el.appendChild(t)
  }

  private arm(line: Line, ms: number): void {
    window.clearTimeout(line.timer)
    line.timer = window.setTimeout(() => this.remove(line), ms)
  }

  private remove(line: Line): void {
    window.clearTimeout(line.timer)
    this.lines = this.lines.filter((l) => l !== line)
    if (this.partial === line) this.partial = null
    line.el.classList.remove('caption--in')
    line.el.classList.add('caption--out')
    window.setTimeout(() => line.el.remove(), 300)
  }
}

function holdFor(text: string): number {
  return Math.min(MAX_HOLD_MS, BASE_HOLD_MS + text.length * PER_CHAR_MS)
}
