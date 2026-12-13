import { app, clipboard, ipcMain, screen, type IpcMainInvokeEvent } from 'electron'
import { resolve } from 'node:path'
import { Channels, type ControlAction, type LoginItemState, type Result, type SetupState } from '../shared/ipc'
import { RpcErrorCode, type RpcMethod, type RpcMethods, type Settings } from '../shared/protocol'
import { AudioBridge } from './audio'
import { ShellBridge } from './bridge'
import { LOCAL_ERROR_CODE, RpcCallError } from './engineClient'
import { EngineSupervisor } from './engineSupervisor'
import { OverlayManager } from './overlays'
import { PanelWindow } from './panel'
import { platform } from './platform'
import { SetupWindow } from './setup'
import { registerShortcuts, unregisterShortcuts } from './shortcuts'
import { TrayController } from './tray'
import { hardenSecurity } from './windows'

// `--quit` only signals a running instance (see 'second-instance'); it never starts one.
if (!app.requestSingleInstanceLock() || process.argv.includes('--quit')) {
  app.quit()
} else {
  app.setAppUserModelId('local.jarvis.desktop')
  void app.whenReady().then(main)
}

function main(): void {
  // Media permission is granted only to the audio window, which is created below.
  let audio: AudioBridge | null = null
  hardenSecurity((wc) => wc !== null && audio?.webContents === wc)

  const attach = process.env.JARVIS_ATTACH === '1'
  const runtimeFile = process.env.JARVIS_RUNTIME_FILE || platform().defaultRuntimeFile()
  const repoRoot = process.env.JARVIS_REPO_ROOT || resolve(app.getAppPath(), '..')

  const panel = new PanelWindow()
  const setup = new SetupWindow()
  const supervisor = new EngineSupervisor({
    mode: attach ? 'attach' : 'spawn',
    repoRoot,
    runtimeFile,
    packaged: app.isPackaged,
    resourcesPath: process.resourcesPath
  })
  const client = supervisor.client

  // OverlayManager and ShellBridge reference each other through this host shim.
  let bridge: ShellBridge | null = null
  const overlays = new OverlayManager({
    snapshot: () => bridge!.snapshot(),
    onOverlayReady: (id) => bridge?.onOverlayReady(id)
  })
  bridge = new ShellBridge(overlays, panel)
  const b = bridge

  async function call<M extends RpcMethod>(method: M, params: RpcMethods[M]['params'], timeoutMs?: number): Promise<Result<RpcMethods[M]['result']>> {
    try {
      // The rest-args signature of request() can't be satisfied generically here.
      const value = await (client.request as (m: string, p: unknown, t?: number) => Promise<RpcMethods[M]['result']>)(method, params, timeoutMs)
      return { ok: true, value }
    } catch (err) {
      const code = err instanceof RpcCallError ? err.code : LOCAL_ERROR_CODE
      if (code === RpcErrorCode.NotPrivileged) {
        const what = method === 'ui.answer' ? 'answers' : 'this request'
        return { ok: false, error: { code, message: `Attached engines can't accept ${what}; start the engine from the shell.` } }
      }
      return { ok: false, error: { code, message: (err as Error).message } }
    }
  }

  const control = (action: ControlAction): Promise<Result<null>> => {
    if (action === 'pause') return call('control.pause', { reason: 'paused from the shell' })
    if (action === 'resume') return call('control.resume', undefined)
    return call('control.kill', undefined)
  }

  // ---------------------------------------------------------------- audio (Phase 7)
  let playbackWarned = false
  let setupMicCheck = false
  audio = new AudioBridge({
    sendBinary: (frame) => client.sendBinary(frame),
    connected: () => client.connected,
    reportPlayback: (playing) => {
      void call('audio.playback', { playing }).then((res) => {
        if (res.ok || playbackWarned) return
        playbackWarned = true
        console.warn(`[audio] audio.playback rejected: ${res.error.message}`)
      })
    },
    onLevel: (level) => {
      b.micLevel(level)
      if (setupMicCheck) setup.send({ type: 'micLevel', level })
    },
    onStatus: (status) => {
      panel.send({ type: 'audio', audio: status })
      setup.send({ type: 'audio', audio: status })
      b.setMicUnavailable(status.micUnavailable)
    }
  })
  const audioBridge = audio
  client.audioSink = audioBridge
  b.onSettings = (settings) => {
    audioBridge.setVoice(settings.voice)
    setup.send({ type: 'settings', settings })
  }
  b.onConnection = () => audioBridge.onConnection()
  setup.onHidden = () => {
    setupMicCheck = false
    audioBridge.setMicCheck(false)
  }

  // ---------------------------------------------------------------- setup wizard (Phase 9)
  const pushOnboarding = async (): Promise<void> => {
    const res = await call('onboarding.status', undefined)
    if (res.ok) setup.send({ type: 'onboarding', status: res.value })
  }
  b.onOnboardingNeeded = () => {
    // The engine refused an action because first-run consent is missing; the user just asked for something.
    setup.open(true)
    void pushOnboarding()
  }
  b.onVoiceInstall = (event) => {
    setup.send({ type: 'voiceInstall', event })
    if (event.status === 'done' || event.status === 'error') void pushOnboarding()
  }
  b.onVoiceReady = () => {
    setup.send({ type: 'voiceReady' })
    void pushOnboarding()
  }

  // ---------------------------------------------------------------- engine wiring
  client.on('event', (name, params) => b.handleEvent(name, params))
  supervisor.on('welcome', (w) => {
    b.monitors = Array.isArray(w.monitors) ? w.monitors : []
    if (w.settings) b.setSettings(w.settings)
    b.setConnected(true)
    b.applyState(w.state ?? 'idle', null)
    // First launch (or consent withdrawn): open the wizard without taking focus.
    void call('onboarding.status', undefined).then((res) => {
      if (res.ok && !res.value.consent_accepted) setup.open(false)
      if (res.ok) setup.send({ type: 'onboarding', status: res.value })
    })
  })
  supervisor.on('status', (status) => {
    if (status.phase !== 'connected') b.setConnected(false)
    tray.update(status)
    panel.send({ type: 'status', status })
    setup.send({ type: 'status', status })
    b.setFirstRun(status.firstRun && status.phase !== 'connected')
  })
  b.onStateChange = (state, reason) => supervisor.setAgentState(state, reason)

  // ---------------------------------------------------------------- tray, shortcuts
  const tray = new TrayController({
    openPanel: () => panel.show(),
    openSetup: () => setup.open(true),
    pause: () => void control('pause'),
    resume: () => void control('resume'),
    kill: () => void control('kill'),
    quit: () => app.quit()
  })
  registerShortcuts({
    kill: () => void control('kill'),
    resume: () => void control('resume'),
    togglePanel: () => panel.toggleFocus()
  })

  // ---------------------------------------------------------------- IPC: overlay
  const fromOverlay = (e: Electron.IpcMainEvent | IpcMainInvokeEvent): boolean => panel.webContents !== e.sender
  ipcMain.on(Channels.overlayReady, (e) => overlays.markReady(e.sender))
  ipcMain.on(Channels.overlayInteractive, (e, on: unknown) => {
    if (fromOverlay(e)) overlays.setInteractive(e.sender, on === true)
  })
  ipcMain.on(Channels.overlayFocus, (e, on: unknown) => {
    if (fromOverlay(e)) overlays.setFocus(e.sender, on === true)
  })
  ipcMain.handle(Channels.overlayAnswer, async (_e, requestId: unknown, answer: unknown) => {
    if (typeof requestId !== 'string' || typeof answer !== 'string') return badParams()
    // Logged before the call so it lands ahead of the engine's reply captions.
    b.addHistory('user', answer)
    const res = await call('ui.answer', { request_id: requestId, answer })
    if (res.ok) b.closeCard(requestId)
    else b.addHistory('system', `Answer not delivered: ${res.error.message}`)
    return res
  })
  ipcMain.handle(Channels.overlayReplay, (_e, requestId: unknown) => {
    if (typeof requestId !== 'string') return badParams()
    return call('ui.replay', { request_id: requestId })
  })

  // ---------------------------------------------------------------- IPC: panel
  ipcMain.handle(Channels.panelStatus, () => supervisor.status)
  ipcMain.handle(Channels.panelHistory, () => b.getHistory())
  ipcMain.handle(Channels.panelAudioStatus, () => audioBridge.status)
  ipcMain.handle(Channels.panelSubmit, async (_e, text: unknown) => {
    if (typeof text !== 'string' || !text.trim()) return badParams()
    b.addHistory('user', text.trim())
    return call('task.submit', { text: text.trim() })
  })
  ipcMain.handle(Channels.panelSettingsGet, async () => {
    const res = await call('settings.get', undefined)
    if (res.ok) b.setSettings(res.value)
    return res
  })
  ipcMain.handle(Channels.panelSettingsSet, async (_e, patch: unknown) => {
    const clean = sanitizeSettingsPatch(patch)
    if (!clean) return badParams()
    const res = await call('settings.set', clean)
    if (res.ok) b.setSettings(res.value)
    return res
  })
  ipcMain.handle(Channels.panelControl, (_e, action: unknown) => {
    if (action !== 'pause' && action !== 'resume' && action !== 'kill') return badParams()
    return control(action)
  })
  ipcMain.handle(Channels.panelMemoryList, () => call('memory.list', undefined))
  ipcMain.handle(Channels.panelMemoryForget, (_e, key: unknown) => {
    if (typeof key !== 'string' || !key) return badParams()
    return call('memory.forget', { key })
  })
  // Start at login only makes sense for the installed app; a dev build would register bare electron.exe.
  const loginItem = (): LoginItemState => ({
    supported: app.isPackaged,
    openAtLogin: app.isPackaged ? app.getLoginItemSettings({ args: ['--hidden'] }).openAtLogin : false
  })
  ipcMain.handle(Channels.panelLoginItemGet, () => loginItem())
  ipcMain.handle(Channels.panelLoginItemSet, (_e, on: unknown) => {
    if (app.isPackaged) app.setLoginItemSettings({ openAtLogin: on === true, args: ['--hidden'] })
    return loginItem()
  })
  ipcMain.on(Channels.panelOpenSetup, () => setup.open(true))

  // ---------------------------------------------------------------- IPC: setup wizard
  const fromSetup = (e: Electron.IpcMainEvent | IpcMainInvokeEvent): boolean => setup.webContents === e.sender
  ipcMain.handle(Channels.setupState, (): SetupState => ({ status: supervisor.status, settings: b.settings, audio: audioBridge.status }))
  ipcMain.handle(Channels.setupOnboarding, () => call('onboarding.status', undefined))
  ipcMain.handle(Channels.setupAcceptConsent, async (e) => {
    if (!fromSetup(e)) return badParams()
    const res = await call('settings.set', { consent_accepted: true })
    if (res.ok) b.setSettings(res.value)
    return res
  })
  ipcMain.handle(Channels.setupSetApiKey, async (e, key: unknown) => {
    // The key is passed straight through to the engine and never logged or kept here.
    if (!fromSetup(e) || typeof key !== 'string' || !key.trim()) return badParams()
    return call('secrets.set_api_key', { key: key.trim() })
  })
  ipcMain.handle(Channels.setupSetVoice, async (e, patch: unknown) => {
    if (!fromSetup(e)) return badParams()
    const p = (patch ?? {}) as Record<string, unknown>
    const clean: Partial<Settings> = {}
    if (typeof p.voice === 'boolean') clean.voice = p.voice
    if (typeof p.wake_word === 'boolean') clean.wake_word = p.wake_word
    if (!Object.keys(clean).length) return badParams()
    const res = await call('settings.set', clean)
    if (res.ok) b.setSettings(res.value)
    return res
  })
  ipcMain.handle(Channels.setupInstallVoice, (e) => (fromSetup(e) ? call('voice.install', undefined) : badParams()))
  ipcMain.on(Channels.setupMicCheck, (e, on: unknown) => {
    if (!fromSetup(e)) return
    setupMicCheck = on === true
    audioBridge.setMicCheck(setupMicCheck)
  })
  ipcMain.on(Channels.setupCopy, (e, text: unknown) => {
    if (fromSetup(e) && typeof text === 'string' && text.length < 200) clipboard.writeText(text)
  })
  ipcMain.on(Channels.setupClose, (e) => {
    if (fromSetup(e)) setup.hide()
  })

  ipcMain.handle(Channels.panelCursorTest, async (): Promise<Result<null>> => {
    for (const [x, y] of cursorTestPoints(b.monitors)) {
      const res = await call('input.move', { x, y }, 20000)
      if (!res.ok) return res
    }
    return { ok: true, value: null }
  })

  // ---------------------------------------------------------------- lifecycle
  overlays.start()
  audioBridge.start()
  void supervisor.start()

  // Opening Jarvis (desktop shortcut, Start menu) brings up the panel with the text box focused.
  // Start-at-login passes --hidden so signing in to Windows doesn't pop a window.
  if (!process.argv.includes('--hidden')) panel.show(true)

  // A second launch opens the panel; `--quit` asks the running instance to exit cleanly.
  app.on('second-instance', (_e, argv) => {
    if (argv.includes('--quit')) app.quit()
    else panel.show(true)
  })
  for (const sig of ['SIGINT', 'SIGTERM'] as const) process.on(sig, () => app.quit())
  app.on('window-all-closed', () => {
    // Stay in the tray.
  })
  let cleaned = false
  app.on('before-quit', () => {
    if (cleaned) return
    cleaned = true
    panel.setQuitting()
    setup.setQuitting()
    unregisterShortcuts()
    supervisor.stop()
    audioBridge.destroy()
    overlays.destroy()
    setup.destroy()
    tray.destroy()
  })
}

function badParams(): Result<never> {
  return { ok: false, error: { code: -32602, message: 'bad params' } }
}

function sanitizeSettingsPatch(patch: unknown): Partial<Settings> | null {
  if (!patch || typeof patch !== 'object') return null
  const p = patch as Record<string, unknown>
  const out: Partial<Settings> = {}
  if (p.speed === 'watch' || p.speed === 'normal' || p.speed === 'fast') out.speed = p.speed
  if (p.narration === 'off' || p.narration === 'brief' || p.narration === 'detailed') out.narration = p.narration
  if (typeof p.max_long_edge === 'number' && Number.isFinite(p.max_long_edge)) out.max_long_edge = Math.round(p.max_long_edge)
  if (typeof p.model === 'string' && p.model.trim()) out.model = p.model.trim()
  if (typeof p.voice === 'boolean') out.voice = p.voice
  if (typeof p.wake_word === 'boolean') out.wake_word = p.wake_word
  return Object.keys(out).length ? out : null
}

/**
 * A short tour in physical pixels: each monitor's centre, then two inset
 * corners, so the ghost cursor visibly crosses monitors on multi-display setups.
 */
function cursorTestPoints(monitors: { rect: { left: number; top: number; width: number; height: number } }[]): [number, number][] {
  let rects = monitors.map((m) => m.rect)
  if (rects.length === 0) {
    const plat = platform()
    rects = screen.getAllDisplays().map((d) => {
      const tl = plat.dipToPhysical(d.bounds.x, d.bounds.y)
      return { left: tl.x, top: tl.y, width: Math.round(d.bounds.width * d.scaleFactor), height: Math.round(d.bounds.height * d.scaleFactor) }
    })
  }
  const pts: [number, number][] = []
  for (const r of rects) {
    pts.push([Math.round(r.left + r.width * 0.5), Math.round(r.top + r.height * 0.5)])
    pts.push([Math.round(r.left + r.width * 0.2), Math.round(r.top + r.height * 0.25)])
    pts.push([Math.round(r.left + r.width * 0.78), Math.round(r.top + r.height * 0.7)])
  }
  if (rects.length > 0) pts.push([Math.round(rects[0].left + rects[0].width * 0.5), Math.round(rects[0].top + rects[0].height * 0.5)])
  return pts
}
