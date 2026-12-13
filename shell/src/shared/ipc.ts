// Messages and channel names between the main process and the renderers.
// Coordinates in overlay messages are DIP (Electron device-independent pixels)
// in global screen space; each overlay subtracts its own display origin.

import type {
  AgentState,
  CaptionRole,
  CardEvent,
  MouseButton,
  OrbMode,
  Settings,
  Speed,
  TimelineStatus
} from './protocol'

export const Channels = {
  overlayReady: 'overlay:ready',
  overlayMessage: 'overlay:message',
  overlayInteractive: 'overlay:interactive',
  overlayFocus: 'overlay:focus',
  overlayAnswer: 'overlay:answer',
  overlayReplay: 'overlay:replay',
  panelMessage: 'panel:message',
  panelStatus: 'panel:status',
  panelHistory: 'panel:history',
  panelSubmit: 'panel:submit',
  panelSettingsGet: 'panel:settings-get',
  panelSettingsSet: 'panel:settings-set',
  panelControl: 'panel:control',
  panelCursorTest: 'panel:cursor-test'
} as const

export interface DipRect {
  x: number
  y: number
  width: number
  height: number
}

export interface DipPoint {
  x: number
  y: number
}

export interface TimelineRow {
  id: string
  text: string
  status: TimelineStatus
}

export interface OverlayInit {
  displayId: number
  bounds: DipRect
  workArea: DipRect
  primary: boolean
  scaleFactor: number
}

export interface OverlaySnapshot {
  state: AgentState
  reason: string | null
  timeline: TimelineRow[]
  orb: { mode: OrbMode; level: number }
  connected: boolean
  activeDisplayId: number
  cursor: DipPoint | null
}

export type OverlayMessage =
  | { type: 'init'; init: OverlayInit; snapshot: OverlaySnapshot }
  | { type: 'state'; state: AgentState; reason: string | null }
  | { type: 'cursorPath'; startedAt: number; duration: number; speed: Speed; points: [number, number, number][] }
  | { type: 'cursorClick'; x: number; y: number; button: MouseButton; count: number }
  | { type: 'cursorAbort' }
  | { type: 'caption'; text: string; role: CaptionRole; partial: boolean }
  | { type: 'timeline'; row: TimelineRow }
  | { type: 'timelineClear' }
  | { type: 'card'; card: CardEvent; anchor: DipPoint | null }
  | { type: 'cardClose'; requestId: string }
  | { type: 'orb'; mode: OrbMode; level: number }
  | { type: 'activeDisplay'; displayId: number }
  | { type: 'connection'; connected: boolean }

export type ConnectionPhase = 'connecting' | 'connected' | 'disconnected' | 'stopped'

export interface EngineStatus {
  phase: ConnectionPhase
  mode: 'spawn' | 'attach'
  port: number | null
  version: string | null
  detail: string
  state: AgentState
  reason: string | null
}

export interface HistoryItem {
  at: number
  role: CaptionRole | 'system'
  text: string
}

export type PanelMessage =
  | { type: 'status'; status: EngineStatus }
  | { type: 'history'; item: HistoryItem }
  | { type: 'partial'; text: string | null }
  | { type: 'settings'; settings: Settings }
  | { type: 'focusInput' }

export type ControlAction = 'pause' | 'resume' | 'kill'

/** Result envelope for renderer invocations, so errors arrive as data, not exceptions. */
export type Result<T> = { ok: true; value: T } | { ok: false; error: { code: number; message: string } }

export interface OverlayApi {
  ready(): void
  onMessage(cb: (msg: OverlayMessage) => void): void
  setInteractive(on: boolean): void
  setFocus(on: boolean): void
  answer(requestId: string, answer: string): Promise<Result<null>>
  replay(requestId: string): Promise<Result<null>>
}

export interface PanelApi {
  onMessage(cb: (msg: PanelMessage) => void): void
  status(): Promise<EngineStatus>
  history(): Promise<HistoryItem[]>
  submit(text: string): Promise<Result<{ task_id: string }>>
  getSettings(): Promise<Result<Settings>>
  setSettings(patch: Partial<Settings>): Promise<Result<Settings>>
  control(action: ControlAction): Promise<Result<null>>
  cursorTest(): Promise<Result<null>>
}
