#!/usr/bin/env node
// Mock Jarvis engine for shell development. Speaks the protocol in
// docs/protocol.md (hello/welcome, JSON-RPC, event notifications) and plays a
// scripted task so the overlay can be exercised without the Python engine.
//
//   npm run mock-engine            then, in another terminal:   npm run dev:mock
//
// Env: JARVIS_PORT (default: free port), JARVIS_TOKEN (default: random),
//      JARVIS_RUNTIME_FILE (default: <tmp>/jarvis-mock/runtime.json),
//      MOCK_MONITORS='[{"left":0,"top":0,"width":1920,"height":1080,"dpi_scale":1}]'
//
// task.submit text containing "ask" shows an ask card, "handoff" a handoff
// card, "error" a failed step; anything else runs the confirm-card script.

import { execFileSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { WebSocketServer } from 'ws'

const VERSION = '0.0.0-mock'
const runtimeFile = process.env.JARVIS_RUNTIME_FILE || join(tmpdir(), 'jarvis-mock', 'runtime.json')
const token = process.env.JARVIS_TOKEN || randomBytes(24).toString('base64url')
const port = Number(process.env.JARVIS_PORT || 0)

// ------------------------------------------------------------------ monitors

function detectMonitors() {
  if (process.env.MOCK_MONITORS) {
    return JSON.parse(process.env.MOCK_MONITORS).map((r, i) => ({
      id: i,
      rect: { left: r.left, top: r.top, width: r.width, height: r.height },
      dpi_scale: r.dpi_scale ?? 1,
      primary: r.left === 0 && r.top === 0,
      name: `MOCK${i}`
    }))
  }
  if (process.platform === 'win32') {
    // Physical pixel bounds need a per-monitor DPI aware process.
    const ps = `
$ErrorActionPreference='Stop'
Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class D { [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr v); }'
[D]::SetProcessDpiAwarenessContext([IntPtr](-4)) | Out-Null
Add-Type -AssemblyName System.Windows.Forms
[System.Windows.Forms.Screen]::AllScreens | ForEach-Object { [pscustomobject]@{ left=$_.Bounds.X; top=$_.Bounds.Y; width=$_.Bounds.Width; height=$_.Bounds.Height; primary=$_.Primary; name=$_.DeviceName } } | ConvertTo-Json -Compress`
    try {
      const out = execFileSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', ps], {
        encoding: 'utf8',
        windowsHide: true,
        timeout: 15000
      })
      const list = [].concat(JSON.parse(out))
      if (list.length) {
        return list.map((m, i) => ({
          id: i,
          rect: { left: m.left, top: m.top, width: m.width, height: m.height },
          dpi_scale: 1,
          primary: Boolean(m.primary),
          name: m.name
        }))
      }
    } catch (err) {
      console.warn(`[mock] monitor detection failed (${err.message.split('\n')[0]}); assuming 1920x1080`)
    }
  }
  return [{ id: 0, rect: { left: 0, top: 0, width: 1920, height: 1080 }, dpi_scale: 1, primary: true, name: 'MOCK0' }]
}

const monitors = detectMonitors()
const primary = monitors.find((m) => m.primary) ?? monitors[0]
const at = (fx, fy, m = primary) => [Math.round(m.rect.left + m.rect.width * fx), Math.round(m.rect.top + m.rect.height * fy)]

// ------------------------------------------------------------------ state

let settings = { speed: 'normal', narration: 'brief', max_long_edge: 1280, model: 'claude-sonnet-5-5' }
let state = 'idle'
let pauseReason = null
let cursor = at(0.5, 0.5)
let taskSeq = 0
let cardSeq = 0
let currentTask = null // { id, killed }
const pendingCards = new Map() // request_id -> resolve
let resumeWaiters = []

const clients = new Set()

function broadcast(method, params) {
  const msg = JSON.stringify({ jsonrpc: '2.0', method, params })
  for (const ws of clients) if (ws.readyState === ws.OPEN) ws.send(msg)
}

function setState(next, reason = null) {
  state = next
  pauseReason = next === 'paused' ? reason : null
  broadcast('state', { state: next, reason })
  if (next !== 'paused') {
    const w = resumeWaiters
    resumeWaiters = []
    w.forEach((fn) => fn())
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

class Killed extends Error {}

async function checkpoint(task) {
  if (task?.killed) throw new Killed()
  while (state === 'paused') await new Promise((r) => resumeWaiters.push(r))
  if (task?.killed) throw new Killed()
}

// ------------------------------------------------------------------ motion (mirrors engine/jarvis/actuators/motion.py)

const SPEED_MULT = { watch: 1.6, normal: 1.0, fast: 0 }

function easeInOut(u) {
  return u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2
}

function bezierPath([x0, y0], [x3, y3], speed, durationOverride) {
  const dx = x3 - x0
  const dy = y3 - y0
  const dist = Math.hypot(dx, dy)
  if ((speed === 'fast' && !durationOverride) || dist < 1) return [[0, x3, y3]]
  const nx = -dy / dist
  const ny = dx / dist
  const offset = Math.min(0.2 * dist, 80) * (0.5 + Math.random() * 0.5) * (Math.random() < 0.5 ? -1 : 1)
  const x1 = x0 + dx / 3 + nx * offset
  const y1 = y0 + dy / 3 + ny * offset
  const x2 = x0 + (2 * dx) / 3 + nx * offset
  const y2 = y0 + (2 * dy) / 3 + ny * offset
  const duration = durationOverride ?? Math.min(Math.max(dist / 800, 0.25), 1.0) * SPEED_MULT[speed]
  const n = Math.max(1, Math.ceil(duration * 120))
  const pts = []
  for (let i = 0; i <= n; i++) {
    const u = easeInOut(i / n)
    const a = (1 - u) ** 3
    const b = 3 * (1 - u) ** 2 * u
    const c = 3 * (1 - u) * u * u
    const d = u ** 3
    pts.push([+((duration * i) / n).toFixed(4), Math.round(a * x0 + b * x1 + c * x2 + d * x3), Math.round(a * y0 + b * y1 + c * y2 + d * y3)])
  }
  pts[0] = [0, x0, y0]
  pts[pts.length - 1] = [duration, x3, y3]
  return pts
}

async function move(x, y, { speed = settings.speed, duration, task } = {}) {
  const points = bezierPath(cursor, [x, y], speed, duration)
  const total = points[points.length - 1][0]
  broadcast('cursor_path', { points, duration: total, speed })
  const started = Date.now()
  while (Date.now() - started < total * 1000) {
    if (task?.killed || state === 'paused') {
      broadcast('cursor_abort', {})
      await checkpoint(task)
      // resumed: fly the rest of the way
      return move(x, y, { speed, task })
    }
    await sleep(16)
  }
  cursor = [x, y]
  return { x, y, landing_error: 0 }
}

async function click(x, y, task) {
  await move(x, y, { task })
  broadcast('cursor_click', { x, y, button: 'left', count: 1 })
  await sleep(150)
}

// ------------------------------------------------------------------ cards

function showCard(card) {
  const request_id = `card-${++cardSeq}`
  const full = { request_id, ...card }
  if (card.kind === 'confirm') full.options = ['Yes', 'No']
  if (card.kind === 'handoff') full.options = ['Done', 'Cancel']
  broadcast('card', full)
  return {
    request_id,
    answer: new Promise((resolve) => pendingCards.set(request_id, resolve))
  }
}

// ------------------------------------------------------------------ scripted task

async function say(text) {
  broadcast('orb', { mode: 'speaking' })
  broadcast('caption', { text, role: 'assistant' })
  await sleep(500 + text.length * 25)
  broadcast('orb', { mode: 'thinking' })
}

async function step(task, id, text, fn) {
  broadcast('timeline', { id, text, status: 'running' })
  try {
    const ok = await fn()
    broadcast('timeline', { id, text: ok === false ? `${text} (skipped)` : text, status: ok === false ? 'failed' : 'done' })
    return ok
  } catch (err) {
    broadcast('timeline', { id, text, status: 'failed' })
    throw err
  }
}

async function runTask(task, text) {
  const lower = text.toLowerCase()
  const tid = (n) => `${task.id}-${n}`
  try {
    setState('running')
    broadcast('orb', { mode: 'thinking' })
    await sleep(400)
    await say('On it.')
    await checkpoint(task)

    await step(task, tid(1), 'Open Notepad', async () => {
      await click(...at(0.12, 0.96), task)
      await sleep(700)
    })
    await checkpoint(task)

    await step(task, tid(2), 'Type a haiku', async () => {
      await click(...at(0.42, 0.38), task)
      await say('Writing a haiku.')
      await sleep(900)
    })
    await checkpoint(task)

    if (lower.includes('error')) {
      await step(task, tid(3), 'Find the Save button', async () => {
        await move(...at(0.08, 0.06), { task })
        throw new Error('not found')
      }).catch(() => undefined)
      await say("I couldn't find the Save button.")
    } else if (lower.includes('handoff')) {
      await step(task, tid(3), 'Wait for you to sign in', async () => {
        await move(...at(0.55, 0.45), { task })
        const { answer } = showCard({
          kind: 'handoff',
          title: 'Please sign in',
          body: 'There is a password field. Type it yourself, then press Done.'
        })
        await say("Your turn. I'll wait.")
        const a = await answer
        if (task.killed) throw new Killed()
        return a === 'done'
      })
    } else if (lower.includes('ask')) {
      await step(task, tid(3), 'Choose a file name', async () => {
        await move(...at(0.6, 0.3), { task })
        const { answer } = showCard({
          kind: 'ask',
          title: 'What should I call the file?',
          options: ['haiku.txt', 'poem.txt', 'notes.txt']
        })
        const a = await answer
        if (task.killed) throw new Killed()
        await say(`Saving it as ${a}.`)
      })
    } else {
      await step(task, tid(3), 'Save to Desktop', async () => {
        await move(...at(0.07, 0.06), { task })
        const { answer } = showCard({
          kind: 'confirm',
          title: 'Save haiku.txt to your Desktop?',
          body: 'This creates a new file. Nothing is overwritten.',
          risk: 'low'
        })
        const a = await answer
        if (task.killed) throw new Killed()
        if (a !== 'yes') {
          await say("Okay, I won't save it.")
          return false
        }
        await click(...at(0.07, 0.06), task)
        await say('Saved.')
      })
    }

    await say('All done.')
    broadcast('orb', { mode: 'idle' })
    setState('idle')
  } catch (err) {
    if (!(err instanceof Killed)) console.error('[mock] task error', err)
    broadcast('cursor_abort', {})
    broadcast('caption', { text: 'Stopped.', role: 'assistant' })
    broadcast('orb', { mode: 'idle' })
    setState('idle')
  } finally {
    if (currentTask === task) currentTask = null
  }
}

function killTask() {
  if (currentTask) currentTask.killed = true
  for (const [id, resolve] of pendingCards) {
    broadcast('card_close', { request_id: id })
    resolve('cancel')
  }
  pendingCards.clear()
  if (state === 'paused') setState('running')
}

// ------------------------------------------------------------------ RPC

class RpcError extends Error {
  constructor(code, message) {
    super(message)
    this.code = code
  }
}

function validateSettings(patch) {
  const allowed = ['speed', 'narration', 'max_long_edge', 'model']
  for (const k of Object.keys(patch ?? {})) if (!allowed.includes(k)) throw new RpcError(-32602, `unknown setting ${k}`)
  const next = { ...settings, ...patch }
  if (!['watch', 'normal', 'fast'].includes(next.speed)) throw new RpcError(-32602, 'bad speed')
  if (!['off', 'brief', 'detailed'].includes(next.narration)) throw new RpcError(-32602, 'bad narration')
  if (!(next.max_long_edge >= 640 && next.max_long_edge <= 1920)) throw new RpcError(-32602, 'max_long_edge must be between 640 and 1920')
  next.max_long_edge = Math.round(next.max_long_edge)
  return next
}

const methods = {
  'system.ping': () => 'pong',
  'system.status': () => ({ state, pause_reason: pauseReason, monitors, settings, capture_backend: 'mock' }),
  'control.pause': (p) => {
    if (state === 'running') setState('paused', p?.reason ?? 'paused by user')
    return null
  },
  'control.resume': () => {
    if (state === 'paused') setState(currentTask ? 'running' : 'idle')
    return null
  },
  'control.kill': () => {
    killTask()
    return null
  },
  'input.position': () => ({ x: cursor[0], y: cursor[1] }),
  'input.move': async (p) => {
    if (typeof p?.x !== 'number' || typeof p?.y !== 'number') throw new RpcError(-32602, 'x and y are required')
    const wasIdle = state === 'idle'
    if (wasIdle) setState('running')
    try {
      // `_duration` is a mock-only knob for slow flights during visual checks.
      return await move(Math.round(p.x), Math.round(p.y), { speed: p.speed ?? settings.speed, duration: p._duration })
    } finally {
      if (wasIdle && state === 'running' && !currentTask) setState('idle')
    }
  },
  'input.click': async (p) => {
    if (typeof p?.x !== 'number' || typeof p?.y !== 'number') throw new RpcError(-32602, 'x and y are required')
    await move(p.x, p.y)
    broadcast('cursor_click', { x: p.x, y: p.y, button: p.button ?? 'left', count: p.count ?? 1 })
    return null
  },
  'screen.monitors': () => monitors,
  'settings.get': () => settings,
  'settings.set': (p) => {
    settings = validateSettings(p)
    broadcast('settings', settings)
    return settings
  },
  'task.submit': (p) => {
    if (typeof p?.text !== 'string' || !p.text.trim()) throw new RpcError(-32602, 'text is required')
    if (currentTask) throw new RpcError(-32000, 'a task is already running')
    const task = { id: `task-${++taskSeq}`, killed: false }
    currentTask = task
    void runTask(task, p.text)
    return { task_id: task.id }
  },
  'ui.answer': (p) => {
    const resolve = pendingCards.get(p?.request_id)
    if (!resolve) throw new RpcError(-32602, `no open card ${p?.request_id}`)
    pendingCards.delete(p.request_id)
    console.log(`[mock] card ${p.request_id} answered: ${JSON.stringify(p.answer)}`)
    broadcast('card_close', { request_id: p.request_id })
    resolve(String(p.answer))
    return null
  },
  'ui.replay': () => null,
  // Mock-only helpers for visual testing.
  'mock.event': (p) => {
    broadcast(p.method, p.params)
    return null
  }
}

// ------------------------------------------------------------------ server

const wss = new WebSocketServer({ host: '127.0.0.1', port })

wss.on('connection', (ws) => {
  let authed = false
  const helloTimer = setTimeout(() => ws.close(4401, 'hello required'), 5000)
  ws.on('message', async (data, isBinary) => {
    if (isBinary) return // Phase 7 audio: ignored by the mock
    let msg
    try {
      msg = JSON.parse(data.toString())
    } catch {
      ws.close(4400, 'bad json')
      return
    }
    if (!authed) {
      clearTimeout(helloTimer)
      if (msg?.type !== 'hello' || msg.token !== token) {
        ws.close(4401, 'unauthorized')
        return
      }
      authed = true
      clients.add(ws)
      console.log(`[mock] ${msg.client ?? 'client'} connected`)
      ws.send(JSON.stringify({ type: 'welcome', version: VERSION, state, monitors, settings }))
      return
    }
    if (msg?.jsonrpc !== '2.0' || typeof msg.method !== 'string') return
    const fn = methods[msg.method]
    const reply = (body) => {
      if (msg.id !== undefined && ws.readyState === ws.OPEN) ws.send(JSON.stringify({ jsonrpc: '2.0', id: msg.id, ...body }))
    }
    if (!fn) {
      reply({ error: { code: -32601, message: `unknown method ${msg.method}` } })
      return
    }
    try {
      reply({ result: (await fn(msg.params)) ?? null })
    } catch (err) {
      reply({ error: { code: err.code ?? -32000, message: err.message } })
    }
  })
  ws.on('close', () => {
    clearTimeout(helloTimer)
    clients.delete(ws)
  })
})

wss.on('listening', () => {
  const actual = wss.address().port
  mkdirSync(dirname(runtimeFile), { recursive: true })
  writeFileSync(runtimeFile, JSON.stringify({ port: actual, token, pid: process.pid, version: VERSION }))
  console.log(`[mock] listening on ws://127.0.0.1:${actual}/`)
  console.log(`[mock] runtime file: ${runtimeFile}`)
  console.log(`[mock] monitors: ${monitors.map((m) => `${m.name} ${m.rect.width}x${m.rect.height}@${m.rect.left},${m.rect.top}${m.primary ? ' (primary)' : ''}`).join('; ')}`)
})

function shutdown() {
  try {
    rmSync(runtimeFile, { force: true })
  } catch {
    // ignore
  }
  process.exit(0)
}
process.on('SIGINT', shutdown)
process.on('SIGTERM', shutdown)
