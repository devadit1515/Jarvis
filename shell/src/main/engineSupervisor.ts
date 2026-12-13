// Engine lifecycle: spawn (or attach to) the engine daemon, keep one
// authenticated connection open, health-check it, and restart with backoff.

import { spawn, type ChildProcess } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { EventEmitter } from 'node:events'
import { readFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import type { EngineStatus } from '../shared/ipc'
import type { AgentState, RuntimeInfo, WelcomeMessage } from '../shared/protocol'
import { EngineClient } from './engineClient'
import { platform } from './platform'

const PING_INTERVAL_MS = 5000
const PING_TIMEOUT_MS = 3000
const PING_FAILURES_BEFORE_RECONNECT = 2
const CONNECT_RETRY_MS = 500
const CONNECT_RETRY_MAX_MS = 3000
/** Spawned engine that never answers within this window is restarted. */
const SPAWN_CONNECT_DEADLINE_MS = 60000
/** Packaged first run: uv downloads Python and every dependency before the engine can start. */
const FIRST_RUN_CONNECT_DEADLINE_MS = 20 * 60000
const FIRST_RUN_DETAIL = 'Setting up Jarvis (first run, a few minutes)…'
const RESTART_BACKOFF_MS = [1000, 2000, 4000, 8000, 15000, 30000]
const HEALTHY_RESET_MS = 60000

export interface SupervisorOptions {
  mode: 'spawn' | 'attach'
  repoRoot: string
  packaged: boolean
  resourcesPath: string
  runtimeFile: string
}

export interface SupervisorEvents {
  status: [EngineStatus]
  welcome: [WelcomeMessage]
}

export class EngineSupervisor extends EventEmitter<SupervisorEvents> {
  readonly client = new EngineClient()
  private child: ChildProcess | null = null
  private port: number | null = null
  private token = ''
  private shellToken = ''
  private stopping = false
  private restartAttempt = 0
  private connectLoopId = 0
  private pingTimer: NodeJS.Timeout | null = null
  private healthyTimer: NodeJS.Timeout | null = null
  private restartTimer: NodeJS.Timeout | null = null
  private pingFailures = 0
  private _status: EngineStatus

  constructor(private readonly opts: SupervisorOptions) {
    super()
    this._status = {
      firstRun: false,
      phase: 'connecting',
      mode: opts.mode,
      port: null,
      version: null,
      detail: opts.mode === 'attach' ? `Attaching via ${opts.runtimeFile}` : 'Starting engine',
      state: 'idle',
      reason: null
    }
    this.client.on('close', (code, reason) => {
      this.stopPing()
      if (this.stopping) return
      this.setStatus({ phase: 'disconnected', detail: `Connection closed (${code}${reason ? `: ${reason}` : ''})` })
      this.startConnectLoop()
    })
  }

  get status(): EngineStatus {
    return this._status
  }

  /** True when we spawned the engine and authenticated with the shell token. */
  get privileged(): boolean {
    return this.opts.mode === 'spawn'
  }

  /** Engine agent state as last reported (kept here so tray and panel agree). */
  setAgentState(state: AgentState, reason: string | null): void {
    this.setStatus({ state, reason })
  }

  async start(): Promise<void> {
    this.stopping = false
    if (this.opts.mode === 'spawn') await this.spawnEngine()
    this.startConnectLoop()
  }

  stop(): void {
    this.stopping = true
    this.connectLoopId++
    this.stopPing()
    if (this.healthyTimer) clearTimeout(this.healthyTimer)
    if (this.restartTimer) clearTimeout(this.restartTimer)
    this.client.close()
    this.killChild()
    this.setStatus({ phase: 'stopped', detail: 'Stopped' })
  }

  // ------------------------------------------------------------ spawn mode

  private async spawnEngine(): Promise<void> {
    this.port = await freePort()
    this.token = randomBytes(32).toString('base64url')
    // Second secret, handed only to our child and never written to disk or logged. A hello with
    // it marks this connection privileged (card answers, resume, settings, audio.playback, input).
    // runtime.json's token stays readable by any local process, so attach mode is unprivileged.
    this.shellToken = randomBytes(32).toString('base64url')
    const launch = platform().engineLaunch({
      packaged: this.opts.packaged,
      repoRoot: this.opts.repoRoot,
      resourcesPath: this.opts.resourcesPath
    })
    // JARVIS_WATCH_STDIN: the engine exits when our end of its stdin pipe closes, so a crashed or
    // force-killed shell never leaves an orphaned engine holding the input hooks.
    const env: NodeJS.ProcessEnv = {
      ...process.env,
      ...launch.env,
      JARVIS_PORT: String(this.port),
      JARVIS_TOKEN: this.token,
      JARVIS_SHELL_TOKEN: this.shellToken,
      JARVIS_WATCH_STDIN: '1',
      PYTHONUNBUFFERED: '1'
    }
    // Never hand the attach override down to the child.
    delete env.JARVIS_ATTACH
    this.setStatus({
      phase: 'connecting',
      port: this.port,
      firstRun: launch.firstRun,
      detail: launch.firstRun ? FIRST_RUN_DETAIL : 'Starting engine'
    })
    if (launch.firstRun) console.log('[shell] first run: the engine environment is being installed')
    let child: ChildProcess
    try {
      child = spawn(launch.command, launch.args, {
        cwd: launch.cwd,
        env,
        windowsHide: true,
        stdio: ['pipe', 'pipe', 'pipe']
      })
    } catch (err) {
      this.onChildGone(`spawn failed: ${(err as Error).message}`)
      return
    }
    this.child = child
    child.stdout?.on('data', (d: Buffer) => logLines('[engine]', d))
    child.stderr?.on('data', (d: Buffer) => logLines('[engine]', d))
    child.on('error', (err) => {
      if (this.child === child) this.onChildGone(`engine process error: ${err.message}`)
    })
    child.on('exit', (code, signal) => {
      if (this.child === child) this.onChildGone(`engine exited (${signal ?? code})`)
    })
  }

  private onChildGone(detail: string): void {
    this.child = null
    this.connectLoopId++
    this.stopPing()
    this.client.close()
    if (this.stopping) return
    const delay = RESTART_BACKOFF_MS[Math.min(this.restartAttempt, RESTART_BACKOFF_MS.length - 1)]
    this.restartAttempt++
    this.setStatus({ phase: 'disconnected', detail: `${detail}; restarting in ${Math.round(delay / 1000)} s` })
    console.warn(`[shell] ${detail}; restart #${this.restartAttempt} in ${delay} ms`)
    if (this.restartTimer) clearTimeout(this.restartTimer)
    this.restartTimer = setTimeout(() => {
      if (this.stopping) return
      void this.spawnEngine().then(() => this.startConnectLoop())
    }, delay)
  }

  private restartHungEngine(reason: string): void {
    console.warn(`[shell] ${reason}; restarting engine`)
    const child = this.child
    if (child?.pid) {
      // onChildGone runs from the exit handler and schedules the restart.
      platform().killProcessTree(child.pid)
    } else {
      this.onChildGone(reason)
    }
  }

  private killChild(): void {
    const child = this.child
    this.child = null
    if (child?.pid && child.exitCode === null) platform().killProcessTree(child.pid)
  }

  // ------------------------------------------------------------ connection

  private startConnectLoop(): void {
    const loopId = ++this.connectLoopId
    const startedAt = Date.now()
    let delay = CONNECT_RETRY_MS
    const attempt = async (): Promise<void> => {
      if (this.stopping || loopId !== this.connectLoopId) return
      try {
        if (this.opts.mode === 'attach') {
          const info = await readRuntime(this.opts.runtimeFile)
          this.port = info.port
          this.token = info.token
          this.shellToken = ''
        }
        if (this.port == null) throw new Error('no port yet')
        this.setStatus({ phase: 'connecting', port: this.port })
        const welcome = await this.client.connect(this.port, this.shellToken || this.token)
        if (this.stopping || loopId !== this.connectLoopId) {
          this.client.close()
          return
        }
        this.onConnected(welcome)
      } catch (err) {
        if (this.stopping || loopId !== this.connectLoopId) return
        const msg = (err as Error).message
        const deadline = this._status.firstRun ? FIRST_RUN_CONNECT_DEADLINE_MS : SPAWN_CONNECT_DEADLINE_MS
        if (this.opts.mode === 'spawn' && this.child && Date.now() - startedAt > deadline) {
          this.restartHungEngine(`engine did not accept a connection within ${Math.round(deadline / 1000)} s`)
          return
        }
        this.setStatus({
          phase: 'connecting',
          detail:
            this.opts.mode === 'attach'
              ? `Waiting for engine (${msg})`
              : this._status.firstRun
                ? FIRST_RUN_DETAIL
                : `Waiting for engine to start (${msg})`
        })
        setTimeout(() => void attempt(), delay)
        delay = Math.min(delay * 1.5, CONNECT_RETRY_MAX_MS)
      }
    }
    void attempt()
  }

  private onConnected(welcome: WelcomeMessage): void {
    this.pingFailures = 0
    this.setStatus({
      firstRun: false,
      phase: 'connected',
      version: welcome.version ?? null,
      detail: connectedDetail(this.opts.mode, welcome.privileged),
      state: welcome.state ?? 'idle',
      reason: null
    })
    this.emit('welcome', welcome)
    this.startPing()
    if (this.healthyTimer) clearTimeout(this.healthyTimer)
    this.healthyTimer = setTimeout(() => {
      this.restartAttempt = 0
    }, HEALTHY_RESET_MS)
  }

  private startPing(): void {
    this.stopPing()
    this.pingTimer = setInterval(() => {
      this.client
        .request('system.ping', undefined, PING_TIMEOUT_MS)
        .then(() => {
          this.pingFailures = 0
        })
        .catch(() => {
          this.pingFailures++
          if (this.pingFailures < PING_FAILURES_BEFORE_RECONNECT) return
          this.pingFailures = 0
          this.stopPing()
          if (this.opts.mode === 'spawn' && this.child) {
            this.restartHungEngine('engine stopped answering pings')
          } else {
            this.client.close()
            this.setStatus({ phase: 'disconnected', detail: 'Engine stopped answering pings' })
            this.startConnectLoop()
          }
        })
    }, PING_INTERVAL_MS)
  }

  private stopPing(): void {
    if (this.pingTimer) clearInterval(this.pingTimer)
    this.pingTimer = null
  }

  private setStatus(patch: Partial<EngineStatus>): void {
    const next = { ...this._status, ...patch }
    const changed = (Object.keys(next) as (keyof EngineStatus)[]).some((k) => next[k] !== this._status[k])
    this._status = next
    if (changed) this.emit('status', next)
  }
}

function connectedDetail(mode: 'spawn' | 'attach', privileged: boolean | undefined): string {
  if (mode === 'spawn') return privileged === false ? 'Engine running, but it did not accept the shell token' : 'Engine running'
  return privileged === false
    ? "Attached (read-only: answers, tasks and settings need an engine started by the shell)"
    : 'Attached'
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = createServer()
    srv.unref()
    srv.on('error', reject)
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address()
      const port = typeof addr === 'object' && addr ? addr.port : 0
      srv.close(() => resolve(port))
    })
  })
}

async function readRuntime(file: string): Promise<RuntimeInfo> {
  let raw: string
  try {
    raw = await readFile(file, 'utf8')
  } catch {
    throw new Error(`no runtime file at ${file}`)
  }
  const info = JSON.parse(raw.replace(/^﻿/, '')) as Partial<RuntimeInfo>
  if (typeof info.port !== 'number' || typeof info.token !== 'string') throw new Error('runtime file is missing port or token')
  return { port: info.port, token: info.token, pid: info.pid, version: info.version }
}

function logLines(prefix: string, data: Buffer): void {
  for (const line of data.toString().split(/\r?\n/)) if (line.trim()) console.log(`${prefix} ${line}`)
}
