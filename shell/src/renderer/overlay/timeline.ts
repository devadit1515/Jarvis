// Collapsible action timeline (primary display, top-right). Rows are upserted by id.

import type { TimelineRow } from '../../shared/ipc'
import type { AgentState } from '../../shared/protocol'
import { makeInteractive } from './interactive'

const MAX_VISIBLE_ROWS = 8
const HIDE_AFTER_IDLE_MS = 8000

export class Timeline {
  private rows = new Map<string, TimelineRow>()
  private rowEls = new Map<string, HTMLLIElement>()
  private collapsed = false
  private state: AgentState = 'idle'
  private hideTimer = 0
  private readonly head: HTMLButtonElement
  private readonly headText: HTMLSpanElement
  private readonly count: HTMLSpanElement
  private readonly list: HTMLOListElement

  constructor(private readonly root: HTMLElement) {
    this.head = document.createElement('button')
    this.head.type = 'button'
    this.head.className = 'timeline__head'
    this.head.setAttribute('aria-expanded', 'true')
    const title = document.createElement('span')
    title.className = 'timeline__title'
    title.textContent = 'Steps'
    this.headText = document.createElement('span')
    this.headText.className = 'timeline__current'
    this.count = document.createElement('span')
    this.count.className = 'timeline__count'
    const chevron = document.createElement('span')
    chevron.className = 'timeline__chevron'
    chevron.setAttribute('aria-hidden', 'true')
    this.head.append(title, this.headText, this.count, chevron)
    this.head.addEventListener('click', () => this.setCollapsed(!this.collapsed))
    makeInteractive(this.head, { dwellMs: 450 })

    this.list = document.createElement('ol')
    this.list.className = 'timeline__rows'
    root.append(this.head, this.list)
  }

  /** Text of the step in progress (used for the ghost cursor's label). */
  get currentStep(): string | null {
    let latest: TimelineRow | null = null
    for (const r of this.rows.values()) if (r.status === 'running') latest = r
    return latest?.text ?? null
  }

  setState(state: AgentState): void {
    this.state = state
    this.refreshVisibility()
  }

  reset(rows: TimelineRow[]): void {
    this.clear()
    for (const r of rows) this.upsert(r)
  }

  clear(): void {
    this.rows.clear()
    this.rowEls.clear()
    this.list.replaceChildren()
    this.refreshHead()
    this.refreshVisibility()
  }

  upsert(row: TimelineRow): void {
    this.rows.set(row.id, row)
    let li = this.rowEls.get(row.id)
    if (!li) {
      li = document.createElement('li')
      const icon = document.createElement('span')
      icon.className = 'row__icon'
      icon.setAttribute('aria-hidden', 'true')
      const text = document.createElement('span')
      text.className = 'row__text'
      li.append(icon, text)
      this.rowEls.set(row.id, li)
      this.list.appendChild(li)
      requestAnimationFrame(() => li!.classList.add('row--in'))
    }
    li.className = `row row--${row.status}${li.classList.contains('row--in') ? ' row--in' : ''}`
    li.querySelector('.row__text')!.textContent = row.text
    li.setAttribute('aria-label', `${row.text}: ${row.status}`)
    // Only the most recent rows stay on screen.
    const els = [...this.rowEls.values()]
    els.forEach((el, i) => el.classList.toggle('row--hidden', i < els.length - MAX_VISIBLE_ROWS))
    this.refreshHead()
    this.refreshVisibility()
  }

  private setCollapsed(c: boolean): void {
    this.collapsed = c
    this.root.classList.toggle('timeline--collapsed', c)
    this.head.setAttribute('aria-expanded', String(!c))
  }

  private refreshHead(): void {
    const all = [...this.rows.values()]
    const done = all.filter((r) => r.status === 'done').length
    this.count.textContent = all.length ? `${done}/${all.length}` : ''
    const failed = all.some((r) => r.status === 'failed')
    const running = all.some((r) => r.status === 'running')
    this.root.classList.toggle('timeline--running', running)
    this.root.classList.toggle('timeline--failed', failed && !running)
    this.headText.textContent = this.currentStep ?? all[all.length - 1]?.text ?? ''
  }

  private refreshVisibility(): void {
    window.clearTimeout(this.hideTimer)
    const hasRows = this.rows.size > 0
    const active = this.state !== 'idle' || [...this.rows.values()].some((r) => r.status === 'running')
    if (hasRows && active) {
      this.root.classList.add('timeline--visible')
    } else if (hasRows) {
      this.root.classList.add('timeline--visible')
      this.hideTimer = window.setTimeout(() => this.root.classList.remove('timeline--visible'), HIDE_AFTER_IDLE_MS)
    } else {
      this.root.classList.remove('timeline--visible')
    }
  }
}
