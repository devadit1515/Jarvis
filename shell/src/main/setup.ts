// First-run setup wizard window.

import { BrowserWindow, screen } from 'electron'
import { join } from 'node:path'
import { Channels, type SetupMessage } from '../shared/ipc'
import { appIcon, loadRenderer } from './windows'

export class SetupWindow {
  private win: BrowserWindow | null = null
  private quitting = false
  private loaded = false
  /** Called when the window is hidden or closed (e.g. to stop a running mic check). */
  onHidden: () => void = () => undefined

  setQuitting(): void {
    this.quitting = true
  }

  get webContents(): Electron.WebContents | null {
    return this.win && !this.win.isDestroyed() ? this.win.webContents : null
  }

  get visible(): boolean {
    return !!this.win && !this.win.isDestroyed() && this.win.isVisible()
  }

  /**
   * `focus: false` is for opening on its own at startup: the window appears
   * without taking keyboard focus from whatever the user is doing.
   */
  open(focus: boolean): void {
    const win = this.ensure()
    const show = (): void => {
      if (win.isDestroyed()) return
      if (win.isMinimized()) win.restore()
      if (focus) {
        win.show()
        win.focus()
      } else if (!win.isVisible()) {
        win.showInactive()
      }
    }
    if (this.loaded) show()
    else win.once('ready-to-show', show)
  }

  hide(): void {
    if (this.win && !this.win.isDestroyed() && this.win.isVisible()) {
      this.win.hide()
      this.onHidden()
    }
  }

  send(msg: SetupMessage): void {
    if (this.win && !this.win.isDestroyed() && this.loaded) this.win.webContents.send(Channels.setupMessage, msg)
  }

  destroy(): void {
    if (this.win && !this.win.isDestroyed()) this.win.destroy()
    this.win = null
  }

  private ensure(): BrowserWindow {
    if (this.win && !this.win.isDestroyed()) return this.win
    const wa = screen.getPrimaryDisplay().workArea
    const width = 620
    const height = Math.min(800, wa.height - 40)
    const win = new BrowserWindow({
      icon: appIcon(),
      width,
      height,
      x: wa.x + Math.round((wa.width - width) / 2),
      y: wa.y + Math.round((wa.height - height) / 2),
      minWidth: 520,
      minHeight: 560,
      show: false,
      title: 'Set up Jarvis',
      backgroundColor: '#0d1117',
      autoHideMenuBar: true,
      maximizable: false,
      fullscreenable: false,
      webPreferences: {
        preload: join(__dirname, '../preload/setup.js'),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        spellcheck: false
      }
    })
    win.setMenu(null)
    this.loaded = false
    win.webContents.on('did-finish-load', () => {
      this.loaded = true
    })
    win.on('close', (e) => {
      if (this.quitting) return
      e.preventDefault()
      this.hide()
    })
    win.on('closed', () => {
      if (this.win === win) this.win = null
    })
    loadRenderer(win, 'setup')
    this.win = win
    return win
  }
}
