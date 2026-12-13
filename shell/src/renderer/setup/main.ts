import type { AudioStatus, EngineStatus, SetupMessage } from '../../shared/ipc'
import type { OnboardingStatus, Settings, VoiceInstallEvent } from '../../shared/protocol'

const api = window.jarvisSetup
const $ = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T

const LAST_STEP = 4
const MIC_CHECK_MS = 5000
/** Orb-scaled level (see main/audio.ts) above which the check counts as "heard you". */
const HEARD_LEVEL = 0.22

const steps = [...document.querySelectorAll<HTMLElement>('section.step')]
// Step headings take focus on navigation (for screen readers) without a visible ring.
for (const s of steps) {
  const h = s.querySelector('h1')
  if (h) h.tabIndex = -1
}
const stepDots = [...document.querySelectorAll<HTMLLIElement>('#steps li')]
const banner = $('engine-banner')
const backBtn = $<HTMLButtonElement>('back')
const nextBtn = $<HTMLButtonElement>('next')
const consentState = $('consent-state')
const keyForm = $<HTMLFormElement>('key-form')
const keyInput = $<HTMLInputElement>('api-key')
const saveKeyBtn = $<HTMLButtonElement>('save-key')
const keyState = $('key-state')
const voiceInput = $<HTMLInputElement>('voice')
const wakeInput = $<HTMLInputElement>('wake')
const modelsState = $('models-state')
const modelsProgress = $('models-progress')
const modelsBar = modelsProgress.querySelector<HTMLElement>('.progress__bar')!
const installBtn = $<HTMLButtonElement>('install-models')
const micBtn = $<HTMLButtonElement>('mic-check')
const meterBar = $('meter-bar')
const micState = $('mic-state')
const chromeBtn = $<HTMLButtonElement>('check-chrome')
const chromeState = $('chrome-state')

let step = 0
let status: EngineStatus | null = null
let settings: Settings | null = null
let audio: AudioStatus | null = null
let onboarding: OnboardingStatus | null = null
let installEvent: VoiceInstallEvent | null = null
let busy = false
let micTimer = 0
let micPeak = 0
let micRunning = false

const connected = (): boolean => status?.phase === 'connected'

// ------------------------------------------------------------------ navigation

function show(i: number): void {
  step = Math.max(0, Math.min(LAST_STEP, i))
  steps.forEach((s) => (s.hidden = Number(s.dataset.step) !== step))
  stepDots.forEach((d) => {
    const n = Number(d.dataset.step)
    d.classList.toggle('is-current', n === step)
    d.classList.toggle('is-done', n < step)
    if (n === step) d.setAttribute('aria-current', 'step')
    else d.removeAttribute('aria-current')
  })
  if (step !== 2) stopMicCheck(false)
  render()
  steps[step]?.querySelector('h1')?.focus()
}

backBtn.addEventListener('click', () => show(step - 1))
nextBtn.addEventListener('click', async () => {
  if (busy) return
  if (step === 0 && !onboarding?.consent_accepted) {
    busy = true
    render()
    const res = await api.acceptConsent()
    busy = false
    if (!res.ok) {
      consentState.dataset.tone = 'error'
      consentState.textContent = `Couldn't save that: ${res.error.message}`
      render()
      return
    }
    await refreshOnboarding()
  }
  if (step === LAST_STEP) {
    api.close()
    return
  }
  show(step + 1)
})

// ------------------------------------------------------------------ rendering

function render(): void {
  // Banner: the wizard needs the engine for every step except reading.
  if (connected()) {
    banner.hidden = true
  } else {
    banner.hidden = false
    banner.textContent = status?.firstRun
      ? 'Setting up Jarvis (first run, a few minutes)… You can read on while it finishes.'
      : status?.mode === 'attach'
        ? 'Waiting for the Jarvis engine…'
        : 'Starting the Jarvis engine…'
  }

  backBtn.hidden = step === 0
  const consent = onboarding?.consent_accepted === true
  if (step === 0) {
    nextBtn.textContent = consent ? 'Next' : busy ? 'Saving…' : 'I agree'
    nextBtn.disabled = busy || (!consent && !connected())
    if (!consentState.dataset.tone) consentState.textContent = consent ? 'You have agreed. You can change your mind by uninstalling Jarvis.' : ''
  } else if (step === 1) {
    nextBtn.textContent = onboarding?.has_api_key ? 'Next' : 'Skip for now'
    nextBtn.disabled = false
  } else if (step === 3) {
    nextBtn.textContent = onboarding?.chrome_remote_debugging ? 'Next' : 'Skip for now'
    nextBtn.disabled = false
  } else if (step === LAST_STEP) {
    nextBtn.textContent = 'Finish'
    nextBtn.disabled = false
  } else {
    nextBtn.textContent = 'Next'
    nextBtn.disabled = false
  }

  // Claude access
  saveKeyBtn.disabled = !connected()
  keyInput.disabled = !connected()
  if (!keyState.dataset.tone) {
    keyState.textContent = !onboarding
      ? ''
      : onboarding.has_api_key
        ? 'An API key is saved.'
        : 'No API key saved. Skip this step if you signed in with ant auth login.'
  }

  // Voice toggles
  const voiceSupported = typeof settings?.voice === 'boolean'
  voiceInput.disabled = !connected() || !voiceSupported
  wakeInput.disabled = !connected() || !voiceSupported || settings?.voice !== true
  voiceInput.checked = settings?.voice === true
  wakeInput.checked = settings?.wake_word === true

  renderModels()
  chromeBtn.disabled = !connected()
}

function renderModels(): void {
  const installing = installEvent ? installEvent.status === 'downloading' || installEvent.status === 'loading' : onboarding?.voice_installing === true
  installBtn.hidden = true
  modelsProgress.hidden = true
  modelsState.dataset.tone = ''
  if (!onboarding) {
    modelsState.textContent = connected() ? 'Checking…' : 'Waiting for the engine.'
    return
  }
  if (installing) {
    modelsProgress.hidden = false
    const p = installEvent?.progress
    modelsProgress.classList.toggle('progress--indeterminate', typeof p !== 'number')
    modelsBar.style.transform = typeof p === 'number' ? `scaleX(${Math.max(0, Math.min(1, p)).toFixed(3)})` : ''
    modelsState.textContent =
      installEvent?.status === 'loading'
        ? 'Loading the voice models…'
        : typeof p === 'number'
          ? `Downloading voice models… ${Math.round(p * 100)}%`
          : 'Downloading voice models…'
    return
  }
  if (installEvent?.status === 'error') {
    modelsState.dataset.tone = 'error'
    modelsState.textContent = `The download failed: ${installEvent.error ?? 'unknown error'}. You can try again.`
    installBtn.hidden = false
    installBtn.disabled = !connected()
    return
  }
  if (onboarding.voice_models_installed) {
    modelsState.textContent = onboarding.voice_ready ? 'Installed. Voice is ready.' : 'Installed. Voice is starting…'
    return
  }
  modelsState.textContent = 'Voice needs speech models on this PC (a one-time download).'
  installBtn.hidden = false
  installBtn.disabled = !connected()
}

async function refreshOnboarding(): Promise<void> {
  const res = await api.onboarding()
  if (res.ok) onboarding = res.value
  render()
}

// ------------------------------------------------------------------ Claude access

keyForm.addEventListener('submit', async (e) => {
  e.preventDefault()
  const key = keyInput.value.trim()
  if (!key) return
  saveKeyBtn.disabled = true
  const res = await api.setApiKey(key)
  // Never keep the key around in the page.
  keyInput.value = ''
  if (res.ok) {
    keyState.dataset.tone = ''
    await refreshOnboarding()
    if (onboarding) onboarding.has_api_key = res.value.has_key
    keyState.textContent = res.value.has_key ? 'Saved. Jarvis can use Claude now.' : 'The key was not accepted.'
    keyState.dataset.tone = res.value.has_key ? 'ok' : 'error'
  } else {
    keyState.dataset.tone = 'error'
    keyState.textContent = `Couldn't save the key: ${res.error.message}`
  }
  render()
})

function wireCopy(btn: HTMLButtonElement, text: string): void {
  btn.addEventListener('click', () => {
    api.copy(text)
    const label = btn.textContent
    btn.textContent = 'Copied'
    window.setTimeout(() => (btn.textContent = label), 1400)
  })
}
wireCopy($<HTMLButtonElement>('copy-login'), 'ant auth login')
wireCopy($<HTMLButtonElement>('copy-chrome'), 'chrome://inspect/#remote-debugging')

// ------------------------------------------------------------------ voice

async function setVoice(patch: { voice?: boolean; wake_word?: boolean }): Promise<void> {
  const res = await api.setVoice(patch)
  if (res.ok) settings = res.value
  else {
    micState.dataset.tone = 'error'
    micState.textContent = `Couldn't change that: ${res.error.message}`
  }
  render()
}
voiceInput.addEventListener('change', () => void setVoice({ voice: voiceInput.checked }))
wakeInput.addEventListener('change', () => void setVoice({ wake_word: wakeInput.checked }))

installBtn.addEventListener('click', async () => {
  installBtn.disabled = true
  installEvent = { status: 'downloading' }
  render()
  const res = await api.installVoice()
  if (!res.ok) installEvent = { status: 'error', error: res.error.message }
  render()
})

micBtn.addEventListener('click', () => {
  if (micRunning) return
  micRunning = true
  micPeak = 0
  micBtn.disabled = true
  micBtn.textContent = 'Listening…'
  micState.dataset.tone = ''
  micState.textContent = 'Speak now.'
  api.micCheck(true)
  micTimer = window.setTimeout(() => stopMicCheck(true), MIC_CHECK_MS)
})

function stopMicCheck(report: boolean): void {
  if (!micRunning) return
  micRunning = false
  window.clearTimeout(micTimer)
  api.micCheck(false)
  micBtn.disabled = false
  micBtn.textContent = 'Test microphone'
  meterBar.style.transform = 'scaleX(0)'
  if (!report) return
  if (audio?.micUnavailable || audio?.error) {
    micState.dataset.tone = 'error'
    micState.textContent = audio.error ?? 'The microphone is unavailable.'
  } else if (micPeak >= HEARD_LEVEL) {
    micState.dataset.tone = 'ok'
    micState.textContent = 'Jarvis can hear you.'
  } else {
    micState.dataset.tone = 'error'
    micState.textContent = "That was very quiet. Check that the right microphone is selected in Windows sound settings."
  }
}

function onLevel(level: number): void {
  if (!micRunning) return
  micPeak = Math.max(micPeak, level)
  meterBar.style.transform = `scaleX(${Math.max(0.02, Math.min(1, level)).toFixed(3)})`
}

// ------------------------------------------------------------------ Chrome

chromeBtn.addEventListener('click', async () => {
  chromeBtn.disabled = true
  chromeState.dataset.tone = ''
  chromeState.textContent = 'Checking…'
  await refreshOnboarding()
  chromeState.dataset.tone = onboarding?.chrome_remote_debugging ? 'ok' : 'error'
  chromeState.textContent = onboarding?.chrome_remote_debugging
    ? 'Chrome is connected.'
    : 'Not detected yet. Make sure Chrome is open and remote debugging is on.'
  render()
})

// ------------------------------------------------------------------ messages

api.onMessage((msg: SetupMessage) => {
  switch (msg.type) {
    case 'status': {
      const wasConnected = connected()
      status = msg.status
      if (!wasConnected && connected()) void refreshOnboarding()
      render()
      break
    }
    case 'settings':
      settings = msg.settings
      render()
      break
    case 'audio':
      audio = msg.audio
      break
    case 'onboarding':
      onboarding = msg.status
      if (!onboarding.voice_installing && installEvent && installEvent.status !== 'error') installEvent = null
      render()
      break
    case 'voiceInstall':
      installEvent = msg.event
      if (msg.event.status === 'done') installEvent = null
      render()
      break
    case 'voiceReady':
      if (onboarding) onboarding.voice_ready = true
      render()
      break
    case 'micLevel':
      onLevel(msg.level)
      break
  }
})

void (async () => {
  const s = await api.state()
  status = s.status
  settings = s.settings
  audio = s.audio
  show(0)
  if (connected()) await refreshOnboarding()
})()
