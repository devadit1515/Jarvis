// Types for the engine's local WebSocket API (docs/protocol.md).
// All engine coordinates are physical virtual-desktop pixels.

export type AgentState = 'idle' | 'running' | 'paused'
export type Speed = 'watch' | 'normal' | 'fast'
export type Narration = 'off' | 'brief' | 'detailed'
export type MouseButton = 'left' | 'right' | 'middle'
export type CardKind = 'confirm' | 'ask' | 'handoff'
export type OrbMode = 'idle' | 'listening' | 'thinking' | 'speaking'
export type TimelineStatus = 'running' | 'done' | 'failed'
export type CaptionRole = 'assistant' | 'user'

export interface Rect {
  left: number
  top: number
  width: number
  height: number
}

export interface Monitor {
  id: number
  rect: Rect
  dpi_scale: number
  primary: boolean
  name: string
}

export interface Settings {
  speed: Speed
  narration: Narration
  max_long_edge: number
  model: string
  effort?: string
  /** Mic open and voice pipeline running. Absent on engines without voice support. */
  voice?: boolean
  /** "Hey Jarvis" wake word. Absent on engines without voice support. */
  wake_word?: boolean
}

// ---------------------------------------------------------------- handshake

export interface HelloMessage {
  type: 'hello'
  token: string
  client: 'shell' | 'cli' | 'mcp'
}

export interface WelcomeMessage {
  type: 'welcome'
  version: string
  state: AgentState
  monitors: Monitor[]
  settings: Settings
  /** True when the hello carried the shell token (spawn mode). Absent on older engines. */
  privileged?: boolean
}

export interface RuntimeInfo {
  port: number
  token: string
  pid?: number
  version?: string
}

/** Close code the engine uses for a missing or wrong hello. */
export const CLOSE_UNAUTHORIZED = 4401

// ---------------------------------------------------------------- JSON-RPC

export interface RpcRequest {
  jsonrpc: '2.0'
  id: number
  method: string
  params?: unknown
}

export interface RpcError {
  code: number
  message: string
  data?: unknown
}

export interface RpcResponse {
  jsonrpc: '2.0'
  id: number
  result?: unknown
  error?: RpcError
}

export interface RpcNotification {
  jsonrpc: '2.0'
  method: string
  params?: unknown
}

export const RpcErrorCode = {
  UnknownMethod: -32601,
  BadParams: -32602,
  ActionFailed: -32000,
  Interrupted: -32001,
  BlockedByPolicy: -32002,
  /** Privileged method on a connection that did not authenticate with the shell token (attach mode). */
  NotPrivileged: -32003
} as const

/** Request methods and their params/results. */
export interface RpcMethods {
  'system.ping': { params: undefined; result: 'pong' }
  'system.status': {
    params: undefined
    result: {
      state: AgentState
      pause_reason: string | null
      monitors: Monitor[]
      settings: Settings
      capture_backend: string
    }
  }
  'control.pause': { params: { reason?: string } | undefined; result: null }
  'control.resume': { params: undefined; result: null }
  'control.kill': { params: undefined; result: null }
  'input.position': { params: undefined; result: { x: number; y: number } }
  'input.move': { params: { x: number; y: number; speed?: Speed }; result: { x: number; y: number; landing_error: number } }
  'input.click': { params: { x: number; y: number; button?: MouseButton; count?: number }; result: null }
  'screen.monitors': { params: undefined; result: Monitor[] }
  'settings.get': { params: undefined; result: Settings }
  'settings.set': { params: Partial<Settings>; result: Settings }
  'task.submit': { params: { text: string }; result: { task_id: string } }
  'ui.answer': { params: { request_id: string; answer: string }; result: null }
  /** Re-shows (and later re-speaks) a pending card's question. */
  'ui.replay': { params: { request_id: string }; result: null }
  /** Phase 7: TTS became audible (true) or the playback queue drained / was flushed (false). */
  'audio.playback': { params: { playing: boolean }; result: null }
}

export type RpcMethod = keyof RpcMethods

// ---------------------------------------------------------------- events

/** [t seconds from start, x, y] */
export type PathPoint = [number, number, number]

export interface EngineEvents {
  state: { state: AgentState; reason?: string | null }
  cursor_path: { points: PathPoint[]; duration: number; speed: Speed }
  cursor_click: { x: number; y: number; button: MouseButton; count: number }
  cursor_abort: Record<string, never> | undefined
  caption: { text: string; role: CaptionRole; partial?: boolean }
  timeline: { id: string; text: string; status: TimelineStatus }
  card: CardEvent
  card_close: { request_id: string }
  orb: { mode: OrbMode; level?: number }
  settings: Settings
}

export type EngineEventName = keyof EngineEvents

export interface CardEvent {
  request_id: string
  kind: CardKind
  title: string
  body?: string
  options?: string[]
  risk?: string
}

// ---------------------------------------------------------------- binary frames (Phase 7)

export const AudioFrameKind = {
  MicPcm16k: 0x01,
  TtsPcm24k: 0x02,
  TtsFlush: 0x03
} as const

export type AudioFrameKindValue = (typeof AudioFrameKind)[keyof typeof AudioFrameKind]

export interface AudioFrame {
  kind: AudioFrameKindValue
  seq: number
  payload: Uint8Array
}

export const AUDIO_HEADER_BYTES = 8
