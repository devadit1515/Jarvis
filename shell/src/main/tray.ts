// Tray icon and menu. The icon is drawn in code (no binary assets): a ring
// whose colour follows the agent state: cyan idle, amber in control, grey offline.

import { Menu, Tray, nativeImage, type NativeImage } from 'electron'
import type { EngineStatus } from '../shared/ipc'

export interface TrayActions {
  openPanel(): void
  openSetup(): void
  pause(): void
  resume(): void
  kill(): void
  quit(): void
}

type Tone = 'idle' | 'running' | 'paused' | 'offline'

const TONES: Record<Tone, [number, number, number]> = {
  idle: [70, 200, 255],
  running: [255, 176, 46],
  paused: [255, 176, 46],
  offline: [130, 138, 150]
}

export class TrayController {
  private tray: Tray
  private icons = new Map<Tone, NativeImage>()
  private status: EngineStatus | null = null

  constructor(private readonly actions: TrayActions) {
    this.tray = new Tray(this.icon('offline'))
    this.tray.setToolTip('Jarvis')
    this.tray.on('click', () => actions.openPanel())
    this.tray.on('double-click', () => actions.openPanel())
    this.render()
  }

  update(status: EngineStatus): void {
    this.status = status
    this.render()
  }

  destroy(): void {
    this.tray.destroy()
  }

  private render(): void {
    const s = this.status
    const connected = s?.phase === 'connected'
    const tone: Tone = !connected ? 'offline' : s.state === 'running' ? 'running' : s.state === 'paused' ? 'paused' : 'idle'
    this.tray.setImage(this.icon(tone))
    const stateLabel = !s
      ? 'Starting'
      : !connected
        ? `Engine: ${s.phase}`
        : s.state === 'running'
          ? 'Working'
          : s.state === 'paused'
            ? 'Paused'
            : 'Ready'
    this.tray.setToolTip(`Jarvis: ${stateLabel}`)
    const paused = s?.state === 'paused'
    this.tray.setContextMenu(
      Menu.buildFromTemplate([
        { label: `Jarvis: ${stateLabel}`, enabled: false },
        { type: 'separator' },
        { label: 'Open panel', click: () => this.actions.openPanel() },
        { label: 'Setup…', click: () => this.actions.openSetup() },
        {
          label: paused ? 'Resume' : 'Pause',
          enabled: connected,
          click: () => (paused ? this.actions.resume() : this.actions.pause())
        },
        { label: 'Stop current task', accelerator: 'Ctrl+Alt+Shift+Backspace', enabled: connected, click: () => this.actions.kill() },
        { type: 'separator' },
        { label: 'Quit Jarvis', click: () => this.actions.quit() }
      ])
    )
  }

  private icon(tone: Tone): NativeImage {
    const cached = this.icons.get(tone)
    if (cached) return cached
    const img = nativeImage.createEmpty()
    for (const scale of [1, 1.5, 2]) {
      const size = Math.round(16 * scale)
      img.addRepresentation({ scaleFactor: scale, width: size, height: size, buffer: ringBitmap(size, TONES[tone]) })
    }
    this.icons.set(tone, img)
    return img
  }
}

/** BGRA bitmap of an anti-aliased ring with a filled centre dot. */
function ringBitmap(size: number, [r, g, b]: [number, number, number]): Buffer {
  const buf = Buffer.alloc(size * size * 4)
  const c = (size - 1) / 2
  const outer = size * 0.46
  const inner = size * 0.3
  const dot = size * 0.16
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const d = Math.hypot(x - c, y - c)
      const ring = Math.min(clamp01(outer - d + 0.5), clamp01(d - inner + 0.5))
      const centre = clamp01(dot - d + 0.5)
      const a = Math.max(ring, centre)
      const i = (y * size + x) * 4
      // premultiplied BGRA
      buf[i] = Math.round(b * a)
      buf[i + 1] = Math.round(g * a)
      buf[i + 2] = Math.round(r * a)
      buf[i + 3] = Math.round(255 * a)
    }
  }
  return buf
}

function clamp01(v: number): number {
  return v < 0 ? 0 : v > 1 ? 1 : v
}
