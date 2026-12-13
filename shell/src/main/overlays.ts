// One transparent, click-through, always-on-top overlay window per display.

import { BrowserWindow, screen, type Display, type WebContents } from 'electron'
import { join } from 'node:path'
import { Channels, type DipPoint, type DipRect, type OverlayInit, type OverlayMessage, type OverlaySnapshot } from '../shared/ipc'
import { loadRenderer } from './windows'

interface OverlayEntry {
  win: BrowserWindow
  display: Display
  ready: boolean
  focused: boolean
}

export interface OverlayHost {
  snapshot(): OverlaySnapshot
  /** Called after an overlay (re)loads, so open cards can be re-sent to it. */
  onOverlayReady(displayId: number): void
}

const REBUILD_DEBOUNCE_MS = 250
const RAISE_THROTTLE_MS = 1000

export class OverlayManager {
  private entries = new Map<number, OverlayEntry>()
  private rebuildTimer: NodeJS.Timeout | null = null
  private lastRaise = 0
  private readonly contentProtection: boolean

  constructor(private readonly host: OverlayHost) {
    this.contentProtection = process.env.JARVIS_NO_CONTENT_PROTECTION !== '1'
    if (!this.contentProtection) console.warn('[shell] content protection disabled (JARVIS_NO_CONTENT_PROTECTION=1)')
  }

  start(): void {
    this.build()
    const schedule = (): void => this.scheduleRebuild()
    screen.on('display-added', schedule)
    screen.on('display-removed', schedule)
    screen.on('display-metrics-changed', schedule)
  }

  destroy(): void {
    if (this.rebuildTimer) clearTimeout(this.rebuildTimer)
    for (const e of this.entries.values()) if (!e.win.isDestroyed()) e.win.destroy()
    this.entries.clear()
  }

  broadcast(msg: OverlayMessage): void {
    for (const e of this.entries.values()) if (e.ready && !e.win.isDestroyed()) e.win.webContents.send(Channels.overlayMessage, msg)
  }

  sendTo(displayId: number, msg: OverlayMessage): boolean {
    const e = this.entries.get(displayId)
    if (!e || !e.ready || e.win.isDestroyed()) return false
    e.win.webContents.send(Channels.overlayMessage, msg)
    return true
  }

  /**
   * Re-assert topmost order. Every topmost window on Windows shares one band,
   * and whichever was raised last (taskbar, Start, another overlay app) wins,
   * so the overlays push themselves back up whenever the engine shows activity.
   * Throttled; never activates the windows.
   */
  raise(): void {
    const now = Date.now()
    if (now - this.lastRaise < RAISE_THROTTLE_MS) return
    this.lastRaise = now
    for (const e of this.entries.values()) {
      if (e.win.isDestroyed() || !e.win.isVisible()) continue
      e.win.setAlwaysOnTop(true, 'screen-saver')
      e.win.moveTop()
    }
  }

  hasDisplay(displayId: number): boolean {
    return this.entries.has(displayId)
  }

  /** Display id for a DIP point (nearest display if it falls in a gap). */
  displayIdAt(p: DipPoint): number {
    return screen.getDisplayNearestPoint({ x: Math.round(p.x), y: Math.round(p.y) }).id
  }

  primaryId(): number {
    return screen.getPrimaryDisplay().id
  }

  primaryCenter(): DipPoint {
    const wa = screen.getPrimaryDisplay().workArea
    return { x: wa.x + wa.width / 2, y: wa.y + wa.height / 2 }
  }

  // ------------------------------------------------------------ IPC from overlays

  markReady(sender: WebContents): void {
    const entry = this.entryFor(sender)
    if (!entry) return
    entry.ready = true
    const init: OverlayInit = {
      displayId: entry.display.id,
      bounds: rect(entry.display.bounds),
      workArea: rect(entry.display.workArea),
      primary: entry.display.id === screen.getPrimaryDisplay().id,
      scaleFactor: entry.display.scaleFactor
    }
    sender.send(Channels.overlayMessage, { type: 'init', init, snapshot: this.host.snapshot() } satisfies OverlayMessage)
    this.host.onOverlayReady(entry.display.id)
  }

  setInteractive(sender: WebContents, on: boolean): void {
    const entry = this.entryFor(sender)
    if (!entry || entry.win.isDestroyed()) return
    if (on) entry.win.setIgnoreMouseEvents(false)
    else entry.win.setIgnoreMouseEvents(true, { forward: true })
  }

  /** A visible card needs keyboard focus for Enter/Esc; the overlay is unfocusable otherwise. */
  setFocus(sender: WebContents, on: boolean): void {
    const entry = this.entryFor(sender)
    if (!entry || entry.win.isDestroyed() || entry.focused === on) return
    entry.focused = on
    // Changing focusability rewrites the window's extended styles on Windows,
    // which drops skip-taskbar; re-apply it each time.
    if (on) {
      entry.win.setFocusable(true)
      entry.win.setSkipTaskbar(true)
      entry.win.setAlwaysOnTop(true, 'screen-saver')
      entry.win.focus()
      entry.win.webContents.focus()
    } else {
      entry.win.blur()
      entry.win.setFocusable(false)
      entry.win.setSkipTaskbar(true)
      entry.win.setAlwaysOnTop(true, 'screen-saver')
      entry.win.setIgnoreMouseEvents(true, { forward: true })
    }
  }

  // ------------------------------------------------------------ windows

  private scheduleRebuild(): void {
    if (this.rebuildTimer) clearTimeout(this.rebuildTimer)
    this.rebuildTimer = setTimeout(() => this.build(), REBUILD_DEBOUNCE_MS)
  }

  private build(): void {
    for (const e of this.entries.values()) if (!e.win.isDestroyed()) e.win.destroy()
    this.entries.clear()
    for (const display of screen.getAllDisplays()) this.entries.set(display.id, this.create(display))
  }

  private create(display: Display): OverlayEntry {
    const b = display.bounds
    const win = new BrowserWindow({
      x: b.x,
      y: b.y,
      width: b.width,
      height: b.height,
      transparent: true,
      backgroundColor: '#00000000',
      frame: false,
      focusable: false,
      skipTaskbar: true,
      hasShadow: false,
      resizable: false,
      movable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      enableLargerThanScreen: true,
      show: false,
      title: 'Jarvis overlay',
      webPreferences: {
        preload: join(__dirname, '../preload/overlay.js'),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        backgroundThrottling: false,
        spellcheck: false
      }
    })
    win.setAlwaysOnTop(true, 'screen-saver')
    win.setIgnoreMouseEvents(true, { forward: true })
    win.setContentProtection(this.contentProtection)
    win.setMenu(null)
    const entry: OverlayEntry = { win, display, ready: false, focused: false }
    win.once('ready-to-show', () => {
      if (win.isDestroyed()) return
      win.showInactive()
      // On mixed-DPI setups the initial size can be computed with the wrong
      // scale factor; setting the bounds again after show corrects it.
      win.setBounds(b)
    })
    win.webContents.on('did-start-loading', () => {
      entry.ready = false
    })
    win.on('closed', () => {
      if (this.entries.get(display.id) === entry) this.entries.delete(display.id)
    })
    loadRenderer(win, 'overlay')
    return entry
  }

  private entryFor(sender: WebContents): OverlayEntry | undefined {
    for (const e of this.entries.values()) if (!e.win.isDestroyed() && e.win.webContents === sender) return e
    return undefined
  }
}

function rect(r: Electron.Rectangle): DipRect {
  return { x: r.x, y: r.y, width: r.width, height: r.height }
}
