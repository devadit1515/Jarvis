// One authenticated WebSocket connection to the engine: hello/welcome, JSON-RPC
// requests with timeouts, and event notifications.

import { EventEmitter } from 'node:events'
import WebSocket from 'ws'
import { decodeAudioFrame, nullAudioSink, type AudioSink } from '../shared/audio'
import type {
  EngineEventName,
  EngineEvents,
  HelloMessage,
  RpcMethod,
  RpcMethods,
  RpcRequest,
  RpcResponse,
  WelcomeMessage
} from '../shared/protocol'

const HANDSHAKE_TIMEOUT_MS = 5000
const DEFAULT_REQUEST_TIMEOUT_MS = 30000

export class RpcCallError extends Error {
  constructor(
    readonly code: number,
    message: string,
    readonly data?: unknown
  ) {
    super(message)
    this.name = 'RpcCallError'
  }
}

/** Code used locally (not by the engine) when there is no connection or the call timed out. */
export const LOCAL_ERROR_CODE = -1

interface Pending {
  resolve: (value: unknown) => void
  reject: (err: Error) => void
  timer: NodeJS.Timeout
}

export interface EngineClientEvents {
  event: [name: EngineEventName, params: EngineEvents[EngineEventName]]
  close: [code: number, reason: string]
}

export class EngineClient extends EventEmitter<EngineClientEvents> {
  private ws: WebSocket | null = null
  private nextId = 1
  private pending = new Map<number, Pending>()
  private welcomed = false
  audioSink: AudioSink = nullAudioSink

  get connected(): boolean {
    return this.welcomed && this.ws?.readyState === WebSocket.OPEN
  }

  connect(port: number, token: string): Promise<WelcomeMessage> {
    this.close()
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(`ws://127.0.0.1:${port}/`, {
        handshakeTimeout: HANDSHAKE_TIMEOUT_MS,
        perMessageDeflate: false
      })
      this.ws = ws
      this.welcomed = false
      let settled = false
      const fail = (err: Error): void => {
        if (settled) return
        settled = true
        clearTimeout(timer)
        ws.removeAllListeners()
        ws.on('error', () => undefined)
        ws.terminate()
        if (this.ws === ws) this.ws = null
        reject(err)
      }
      const timer = setTimeout(() => fail(new Error('engine did not send welcome in time')), HANDSHAKE_TIMEOUT_MS)

      ws.on('open', () => {
        const hello: HelloMessage = { type: 'hello', token, client: 'shell' }
        ws.send(JSON.stringify(hello))
      })
      ws.on('error', (err) => fail(err))
      ws.on('close', (code, reasonBuf) => {
        const reason = reasonBuf.toString()
        if (!settled) {
          fail(new Error(code === 4401 ? 'engine rejected the token (4401)' : `closed during handshake (${code}) ${reason}`))
          return
        }
        if (this.ws === ws) this.handleClose(code, reason)
      })
      ws.on('message', (data, isBinary) => {
        if (isBinary) {
          this.handleBinary(data)
          return
        }
        const text = data.toString()
        let msg: unknown
        try {
          msg = JSON.parse(text)
        } catch {
          console.warn('[engine] non-JSON text frame ignored')
          return
        }
        if (!settled) {
          const m = msg as Partial<WelcomeMessage>
          if (m && m.type === 'welcome') {
            settled = true
            clearTimeout(timer)
            this.welcomed = true
            resolve(m as WelcomeMessage)
          } else {
            fail(new Error('first message from engine was not a welcome'))
          }
          return
        }
        this.handleMessage(msg)
      })
    })
  }

  request<M extends RpcMethod>(
    method: M,
    ...args: RpcMethods[M]['params'] extends undefined
      ? [params?: RpcMethods[M]['params'], timeoutMs?: number]
      : [params: RpcMethods[M]['params'], timeoutMs?: number]
  ): Promise<RpcMethods[M]['result']> {
    const [params, timeoutMs = DEFAULT_REQUEST_TIMEOUT_MS] = args
    const ws = this.ws
    if (!ws || !this.connected) {
      return Promise.reject(new RpcCallError(LOCAL_ERROR_CODE, 'Engine is not connected'))
    }
    const id = this.nextId++
    const req: RpcRequest = { jsonrpc: '2.0', id, method }
    if (params !== undefined) req.params = params
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id)
        reject(new RpcCallError(LOCAL_ERROR_CODE, `${method} timed out`))
      }, timeoutMs)
      this.pending.set(id, { resolve: resolve as (v: unknown) => void, reject, timer })
      ws.send(JSON.stringify(req), (err) => {
        if (!err) return
        const p = this.pending.get(id)
        if (!p) return
        clearTimeout(p.timer)
        this.pending.delete(id)
        reject(new RpcCallError(LOCAL_ERROR_CODE, `send failed: ${err.message}`))
      })
    })
  }

  /** Phase 7: send a binary audio frame. */
  sendBinary(frame: Uint8Array): void {
    if (this.connected) this.ws?.send(frame, { binary: true })
  }

  close(): void {
    const ws = this.ws
    if (!ws) return
    this.ws = null
    this.welcomed = false
    ws.removeAllListeners()
    ws.on('error', () => undefined)
    try {
      ws.close(1000, 'shell closing')
    } catch {
      ws.terminate()
    }
    this.rejectAll('connection closed')
  }

  private handleClose(code: number, reason: string): void {
    this.ws = null
    this.welcomed = false
    this.rejectAll(`connection closed (${code})`)
    this.emit('close', code, reason)
  }

  private rejectAll(message: string): void {
    for (const [id, p] of this.pending) {
      clearTimeout(p.timer)
      p.reject(new RpcCallError(LOCAL_ERROR_CODE, message))
      this.pending.delete(id)
    }
  }

  private handleMessage(msg: unknown): void {
    if (!msg || typeof msg !== 'object') return
    const m = msg as Partial<RpcResponse> & { method?: unknown; params?: unknown }
    if (typeof m.id === 'number' && ('result' in m || 'error' in m)) {
      const p = this.pending.get(m.id)
      if (!p) return
      clearTimeout(p.timer)
      this.pending.delete(m.id)
      if (m.error) p.reject(new RpcCallError(m.error.code, m.error.message, m.error.data))
      else p.resolve(m.result ?? null)
      return
    }
    if (typeof m.method === 'string' && m.id === undefined) {
      this.emit('event', m.method as EngineEventName, m.params as EngineEvents[EngineEventName])
    }
  }

  private handleBinary(data: WebSocket.RawData): void {
    const buf = Array.isArray(data) ? Buffer.concat(data) : Buffer.from(data as ArrayBuffer)
    const frame = decodeAudioFrame(new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength))
    if (frame) this.audioSink.onFrame(frame)
  }
}
