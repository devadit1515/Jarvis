import type { AudioStatus, EngineStatus, HistoryItem, PanelMessage } from '../../shared/ipc'
import type { Settings } from '../../shared/protocol'

const api = window.jarvis
const $ = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T

const connEl = $('conn')
const connText = $('conn-text')
const agentStateEl = $('agent-state')
const pauseBtn = $<HTMLButtonElement>('btn-pause')
const killBtn = $<HTMLButtonElement>('btn-kill')
const historyEl = $<HTMLOListElement>('history')
const emptyEl = $('empty')
const composer = $<HTMLFormElement>('composer')
const input = $<HTMLTextAreaElement>('input')
const sendBtn = $<HTMLButtonElement>('send')
const composerError = $('composer-error')
const settingsForm = $<HTMLFormElement>('settings')
const settingsStatus = $('settings-status')
const maxEdge = $<HTMLInputElement>('max-long-edge')
const maxEdgeOut = $<HTMLOutputElement>('max-long-edge-out')
const modelInput = $<HTMLInputElement>('model')
const cursorTestBtn = $<HTMLButtonElement>('cursor-test')
const cursorTestStatus = $('cursor-test-status')
const voiceInput = $<HTMLInputElement>('voice')
const wakeInput = $<HTMLInputElement>('wake-word')
const micStatus = $('mic-status')
let audio: AudioStatus = { supported: false, micOpen: false, micUnavailable: false, playing: false, error: null }

let status: EngineStatus | null = null
let partialEl: HTMLLIElement | null = null

// ------------------------------------------------------------------ tabs

const tabs = [
  { tab: $<HTMLButtonElement>('tab-chat'), view: $('view-chat') },
  { tab: $<HTMLButtonElement>('tab-settings'), view: $('view-settings') }
]
function selectTab(i: number): void {
  tabs.forEach((t, j) => {
    t.tab.setAttribute('aria-selected', String(i === j))
    t.view.hidden = i !== j
  })
  if (i === 1) {
    void loadSettings()
    void loadMemory()
    void loadLoginItem()
  }
}
tabs.forEach((t, i) => t.tab.addEventListener('click', () => selectTab(i)))

// ------------------------------------------------------------------ status

function renderStatus(s: EngineStatus): void {
  status = s
  const connected = s.phase === 'connected'
  connEl.dataset.phase = s.phase
  connText.textContent = connected
    ? `Connected${s.version ? ` · v${s.version}` : ''}`
    : s.firstRun
      ? 'Setting up'
      : s.phase === 'connecting'
        ? 'Connecting'
      : s.phase === 'stopped'
        ? 'Stopped'
        : 'Disconnected'
  connEl.title = s.detail
  agentStateEl.dataset.state = connected ? s.state : 'offline'
  agentStateEl.textContent = !connected
    ? s.firstRun
      ? 'Setting up Jarvis (first run, a few minutes)…'
      : 'Engine offline'
    : s.state === 'running'
      ? 'Working'
      : s.state === 'paused'
        ? `Paused${s.reason ? `: ${s.reason}` : ''}`
        : 'Ready'
  pauseBtn.textContent = s.state === 'paused' ? 'Resume' : 'Pause'
  pauseBtn.disabled = !connected
  killBtn.disabled = !connected
  sendBtn.disabled = !connected
  cursorTestBtn.disabled = !connected
  $('diag-phase').textContent = s.phase
  $('diag-mode').textContent = s.mode === 'attach' ? 'Attached to a running engine' : 'Spawned by the shell'
  $('diag-port').textContent = s.port ? String(s.port) : '-'
  $('diag-version').textContent = s.version ?? '-'
  $('diag-detail').textContent = s.detail || '-'
}

pauseBtn.addEventListener('click', async () => {
  const res = await api.control(status?.state === 'paused' ? 'resume' : 'pause')
  if (!res.ok) showComposerError(res.error.message)
})
killBtn.addEventListener('click', async () => {
  const res = await api.control('kill')
  if (!res.ok) showComposerError(res.error.message)
})

// ------------------------------------------------------------------ history

const ROLE_LABEL: Record<HistoryItem['role'], string> = { user: 'You', assistant: 'Jarvis', system: 'Jarvis asked' }

function addHistory(item: HistoryItem): void {
  const li = document.createElement('li')
  li.className = `msg msg--${item.role}`
  const who = document.createElement('span')
  who.className = 'msg__who'
  who.textContent = ROLE_LABEL[item.role]
  const time = document.createElement('time')
  time.className = 'msg__time'
  time.dateTime = new Date(item.at).toISOString()
  time.textContent = new Date(item.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  const text = document.createElement('p')
  text.className = 'msg__text'
  text.textContent = item.text
  li.append(who, time, text)
  if (partialEl) historyEl.insertBefore(li, partialEl)
  else historyEl.appendChild(li)
  emptyEl.hidden = true
  scrollToEnd()
}

function setPartial(text: string | null): void {
  if (text === null) {
    partialEl?.remove()
    partialEl = null
    return
  }
  if (!partialEl) {
    partialEl = document.createElement('li')
    partialEl.className = 'msg msg--user msg--partial'
    const who = document.createElement('span')
    who.className = 'msg__who'
    who.textContent = 'You (listening)'
    const p = document.createElement('p')
    p.className = 'msg__text'
    partialEl.append(who, p)
    historyEl.appendChild(partialEl)
  }
  partialEl.querySelector('.msg__text')!.textContent = text
  emptyEl.hidden = true
  scrollToEnd()
}

function scrollToEnd(): void {
  historyEl.scrollTop = historyEl.scrollHeight
}

// ------------------------------------------------------------------ composer

function showComposerError(msg: string): void {
  composerError.textContent = msg
}

async function submit(): Promise<void> {
  const text = input.value.trim()
  if (!text || sendBtn.disabled) return
  composerError.textContent = ''
  sendBtn.disabled = true
  const res = await api.submit(text)
  sendBtn.disabled = status?.phase !== 'connected'
  if (res.ok) input.value = ''
  else showComposerError(`Couldn't start that: ${res.error.message}`)
  input.focus()
}

composer.addEventListener('submit', (e) => {
  e.preventDefault()
  void submit()
})
input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    void submit()
  }
})

// ------------------------------------------------------------------ settings

function fillSettings(s: Settings): void {
  for (const name of ['speed', 'narration'] as const) {
    const radio = settingsForm.querySelector<HTMLInputElement>(`input[name="${name}"][value="${s[name]}"]`)
    if (radio) radio.checked = true
  }
  maxEdge.value = String(s.max_long_edge)
  maxEdgeOut.textContent = `${s.max_long_edge} px`
  if (document.activeElement !== modelInput) modelInput.value = s.model
  // Engines without voice support don't send these keys; never send them back to such an engine.
  const supported = typeof s.voice === 'boolean'
  voiceInput.disabled = !supported
  wakeInput.disabled = !supported || s.voice !== true
  voiceInput.checked = s.voice === true
  wakeInput.checked = s.wake_word === true
  renderAudio()
}

function renderAudio(): void {
  micStatus.dataset.tone = audio.error ? 'error' : ''
  if (voiceInput.disabled) micStatus.textContent = "This engine doesn't support voice yet."
  else if (audio.error) micStatus.textContent = audio.micUnavailable ? `${audio.error}. Turn Voice off and on to try again.` : audio.error
  else if (!voiceInput.checked) micStatus.textContent = 'Microphone off.'
  else if (audio.micOpen) micStatus.textContent = audio.playing ? 'Microphone on. Jarvis is speaking.' : 'Microphone on.'
  else micStatus.textContent = 'Opening the microphone.'
}

async function loadSettings(): Promise<void> {
  const res = await api.getSettings()
  if (res.ok) fillSettings(res.value)
  else settingsStatus.textContent = `Couldn't load settings: ${res.error.message}`
}

let statusTimer = 0
async function saveSettings(patch: Partial<Settings>): Promise<void> {
  window.clearTimeout(statusTimer)
  settingsStatus.dataset.tone = ''
  settingsStatus.textContent = 'Saving'
  const res = await api.setSettings(patch)
  if (res.ok) {
    fillSettings(res.value)
    settingsStatus.textContent = 'Saved'
    statusTimer = window.setTimeout(() => (settingsStatus.textContent = ''), 1600)
  } else {
    settingsStatus.dataset.tone = 'error'
    settingsStatus.textContent = `Couldn't save: ${res.error.message}`
    void loadSettings()
  }
}

settingsForm.addEventListener('change', (e) => {
  const t = e.target as HTMLInputElement
  if (t.name === 'speed' || t.name === 'narration') void saveSettings({ [t.name]: t.value } as Partial<Settings>)
  else if (t.name === 'max_long_edge') void saveSettings({ max_long_edge: Number(t.value) })
  else if (t.name === 'voice' || t.name === 'wake_word') void saveSettings({ [t.name]: t.checked } as Partial<Settings>)
  else if (t.name === 'model' && t.value.trim()) void saveSettings({ model: t.value.trim() })
})
maxEdge.addEventListener('input', () => (maxEdgeOut.textContent = `${maxEdge.value} px`))
settingsForm.addEventListener('submit', (e) => e.preventDefault())

// ------------------------------------------------------------------ memory

const memoryList = $<HTMLUListElement>('memory-list')
const memoryStatus = $('memory-status')

async function loadMemory(): Promise<void> {
  const res = await api.memoryList()
  memoryList.replaceChildren()
  if (!res.ok) {
    memoryStatus.dataset.tone = 'error'
    memoryStatus.textContent = status?.phase === 'connected' ? `Couldn't load memory: ${res.error.message}` : ''
    return
  }
  memoryStatus.dataset.tone = ''
  const entries = Object.entries(res.value ?? {})
  memoryStatus.textContent = entries.length ? '' : 'Nothing remembered yet.'
  for (const [key, value] of entries) {
    const li = document.createElement('li')
    li.className = 'memory__item'
    const text = document.createElement('div')
    text.className = 'memory__text'
    const k = document.createElement('span')
    k.className = 'memory__key'
    k.textContent = key
    const v = document.createElement('span')
    v.className = 'memory__value'
    v.textContent = String(value)
    text.append(k, v)
    const forget = document.createElement('button')
    forget.type = 'button'
    forget.className = 'btn btn--ghost btn--small'
    forget.textContent = 'Forget'
    forget.setAttribute('aria-label', `Forget ${key}`)
    forget.addEventListener('click', async () => {
      forget.disabled = true
      const r = await api.memoryForget(key)
      if (r.ok) {
        li.remove()
        if (!memoryList.childElementCount) memoryStatus.textContent = 'Nothing remembered yet.'
      } else {
        forget.disabled = false
        memoryStatus.dataset.tone = 'error'
        memoryStatus.textContent = `Couldn't forget that: ${r.error.message}`
      }
    })
    li.append(text, forget)
    memoryList.appendChild(li)
  }
}
$('memory-refresh').addEventListener('click', () => void loadMemory())

// ------------------------------------------------------------------ app

const loginInput = $<HTMLInputElement>('login-item')
const loginHint = $('login-hint')

async function loadLoginItem(): Promise<void> {
  const s = await api.loginItem()
  loginInput.checked = s.openAtLogin
  loginInput.disabled = !s.supported
  loginHint.textContent = s.supported ? 'Runs in the tray after you sign in to Windows.' : 'Available in the installed app.'
}
loginInput.addEventListener('change', async () => {
  const s = await api.setLoginItem(loginInput.checked)
  loginInput.checked = s.openAtLogin
})
$('open-setup').addEventListener('click', () => api.openSetup())

// ------------------------------------------------------------------ cursor test

cursorTestBtn.addEventListener('click', async () => {
  cursorTestBtn.disabled = true
  cursorTestStatus.dataset.tone = ''
  cursorTestStatus.textContent = 'Moving the cursor. Keep your hands off the mouse.'
  const res = await api.cursorTest()
  cursorTestBtn.disabled = status?.phase !== 'connected'
  if (res.ok) cursorTestStatus.textContent = 'Done.'
  else {
    cursorTestStatus.dataset.tone = 'error'
    cursorTestStatus.textContent = `Stopped: ${res.error.message}`
  }
})

// ------------------------------------------------------------------ wiring

api.onMessage((msg: PanelMessage) => {
  switch (msg.type) {
    case 'status':
      renderStatus(msg.status)
      break
    case 'history':
      addHistory(msg.item)
      break
    case 'partial':
      setPartial(msg.text)
      break
    case 'settings':
      fillSettings(msg.settings)
      break
    case 'audio':
      audio = msg.audio
      renderAudio()
      break
    case 'focusInput':
      selectTab(0)
      input.focus()
      input.select()
      break
  }
})

void (async () => {
  renderStatus(await api.status())
  audio = await api.audioStatus()
  renderAudio()
  for (const item of await api.history()) addHistory(item)
  if ((status as EngineStatus | null)?.phase === 'connected') void loadSettings()
})()
