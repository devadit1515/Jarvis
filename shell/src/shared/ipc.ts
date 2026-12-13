// Messages and channel names between the main process and the renderers.
// Coordinates in overlay messages are DIP (Electron device-independent pixels)
// in global screen space; each overlay subtracts its own display origin.

import type {
  OnboardingStatus,
  VoiceInstallEvent,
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
  panelCursorTest: 'panel:cursor-test',
  panelAudioStatus: 'panel:audio-status',
  panelMemoryList: 'panel:memory-list',
  panelMemoryForget: 'panel:memory-forget',
  panelLoginItemGet: 'panel:login-item-get',
  panelLoginItemSet: 'panel:login-item-set',
  panelOpenSetup: 'panel:open-setup',
  setupMessage: 'setup:message',
  setupState: 'setup:state',
  setupOnboarding: 'setup:onboarding',
  setupAcceptConsent: 'setup:accept-consent',
  setupSetApiKey: 'setup:set-api-key',
  setupSetVoice: 'setup:set-voice',
  setupInstallVoice: 'setup:install-voice',
  setupMicCheck: 'setup:mic-check',
  setupCopy: 'setup:copy',
  setupClose: 'setup:close',
  audioPort: 'audio:port'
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
  voice: boolean
  micUnavailable: boolean
  setup: boolean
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
  | { type: 'voice'; enabled: boolean; unavailable: boolean }
  /** Packaged first run in progress (engine environment being installed). */
  | { type: 'setup'; active: boolean }
  /** Live mic RMS (0-1), ~20 Hz, only while the engine's orb mode is listening. */
  | { type: 'micLevel'; level: number }

export type ConnectionPhase = 'connecting' | 'connected' | 'disconnected' | 'stopped'

export interface EngineStatus {
  /** Packaged first run: Python and dependencies are being installed before the engine can start. */
  firstRun: boolean
  phase: ConnectionPhase
  mode: 'spawn' | 'attach'
  port: number | null
  version: string | null
  detail: string
  state: AgentState
  reason: string | null
}

export interface AudioStatus {
  /** Engine settings carry `voice`; false on engines without voice support. */
  supported: boolean
  micOpen: boolean
  /** The last attempt failed (denied / no response / no device); cleared when Voice is toggled on again. */
  micUnavailable: boolean
  playing: boolean
  error: string | null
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
  | { type: 'audio'; audio: AudioStatus }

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
  audioStatus(): Promise<AudioStatus>
  memoryList(): Promise<Result<Record<string, string>>>
  memoryForget(key: string): Promise<Result<{ forgotten: boolean }>>
  loginItem(): Promise<LoginItemState>
  setLoginItem(on: boolean): Promise<LoginItemState>
  openSetup(): void
}

export interface LoginItemState {
  /** Only the installed app can register itself; dev builds report unsupported. */
  supported: boolean
  openAtLogin: boolean
}

// ------------------------------------------------------------------ setup wizard

export interface SetupState {
  status: EngineStatus
  settings: Settings | null
  audio: AudioStatus
}

export type SetupMessage =
  | { type: 'status'; status: EngineStatus }
  | { type: 'settings'; settings: Settings }
  | { type: 'audio'; audio: AudioStatus }
  | { type: 'onboarding'; status: OnboardingStatus }
  | { type: 'voiceInstall'; event: VoiceInstallEvent }
  | { type: 'voiceReady' }
  | { type: 'micLevel'; level: number }

export interface SetupApi {
  onMessage(cb: (msg: SetupMessage) => void): void
  state(): Promise<SetupState>
  onboarding(): Promise<Result<OnboardingStatus>>
  acceptConsent(): Promise<Result<Settings>>
  /** The key goes straight to the engine (Windows Credential Manager); never logged or stored by the shell. */
  setApiKey(key: string): Promise<Result<{ has_key: boolean }>>
  setVoice(patch: { voice?: boolean; wake_word?: boolean }): Promise<Result<Settings>>
  installVoice(): Promise<Result<{ started: boolean }>>
  /** Open the mic for a level check without sending audio to the engine. */
  micCheck(on: boolean): void
  copy(text: string): void
  close(): void
}

// ------------------------------------------------------------------ audio window <-> main
// Carried over a MessageChannelMain port (binary payloads as ArrayBuffers, never JSON).

export type AudioToMain =
  | { t: 'mic'; pcm: ArrayBuffer; rms: number }
  | { t: 'playback'; playing: boolean }
  /** `unavailable`: denied, timed out or missing; main waits for Voice to be toggled on again before retrying. */
  | { t: 'mic-state'; open: boolean; error: string | null; unavailable: boolean }

export type MainToAudio =
  | { t: 'tts'; pcm: Uint8Array }
  | { t: 'flush' }
  /** `fake`: JARVIS_FAKE_MIC=1 test source (quiet oscillator) instead of the real mic. */
  | { t: 'mic'; on: boolean; fake?: boolean }
