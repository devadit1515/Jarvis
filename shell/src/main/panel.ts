// The panel: a normal framed window opened from the tray.

import { BrowserWindow, screen } from 'electron'
import { join } from 'node:path'
import { Channels, type PanelMessage } from '../shared/ipc'
import { appIcon, loadRenderer } from './windows'

export class PanelWindow {
  private win: BrowserWindow | null = null
  private quitting = false
  private pending: PanelMessage[] = []
  private loaded = false

  setQuitting(): void {
    this.quitting = true
  }

  get webContents(): Electron.WebContents | null {
    return this.win && !this.win.isDestroyed() ? this.win.webContents : null
  }

  show(focusInput = false): void {
    const win = this.ensure()
    if (win.isMinimized()) win.restore()
    win.show()
    win.focus()
    if (focusInput) this.send({ type: 'focusInput' })
  }

  /** Ctrl+Alt+Space: bring the panel up with the text box focused, or hide it if it already has focus. */
  toggleFocus(): void {
    if (this.win && !this.win.isDestroyed() && this.win.isVisible() && this.win.isFocused()) {
      this.win.hide()
      return
    }
    this.show(true)
  }

  send(msg: PanelMessage): void {
    if (!this.win || this.win.isDestroyed()) return
    if (!this.loaded) {
      if (msg.type === 'focusInput') this.pending.push(msg)
      return
    }
    this.win.webContents.send(Channels.panelMessage, msg)
  }

  destroy(): void {
    if (this.win && !this.win.isDestroyed()) this.win.destroy()
    this.win = null
  }

  private ensure(): BrowserWindow {
    if (this.win && !this.win.isDestroyed()) return this.win
    const wa = screen.getPrimaryDisplay().workArea
    const width = 440
    const height = Math.min(760, wa.height - 48)
    const win = new BrowserWindow({
      icon: appIcon(),
      width,
      height,
      x: wa.x + wa.width - width - 24,
      y: wa.y + Math.round((wa.height - height) / 2),
      minWidth: 380,
      minHeight: 480,
      show: false,
      title: 'Jarvis',
      backgroundColor: '#0d1117',
      autoHideMenuBar: true,
      webPreferences: {
        preload: join(__dirname, '../preload/panel.js'),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        spellcheck: true
      }
    })
    win.setMenu(null)
    this.loaded = false
    win.webContents.on('did-finish-load', () => {
      this.loaded = true
      for (const m of this.pending.splice(0)) win.webContents.send(Channels.panelMessage, m)
    })
    win.webContents.on('did-start-loading', () => {
      this.loaded = false
    })
    win.on('close', (e) => {
      if (this.quitting) return
      e.preventDefault()
      win.hide()
    })
    win.on('closed', () => {
      if (this.win === win) this.win = null
    })
    loadRenderer(win, 'panel')
    this.win = win
    return win
  }
}
