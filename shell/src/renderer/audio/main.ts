// Hidden audio renderer. Mic capture and TTS playback share one AudioContext in
// this one renderer: Chromium's echo canceller only removes playback it can see,
// so splitting them across windows would let Jarvis hear itself.

import type { AudioToMain, MainToAudio } from '../../shared/ipc'
import workletUrl from './capture.worklet.ts?worker&url'
import { TtsPlayer } from './player'

const ctx = new AudioContext({ latencyHint: 'interactive' })
const ttsGain = ctx.createGain()
ttsGain.connect(ctx.destination)
// The capture worklet must be pulled by the graph; route it into a muted gain.
const sink = ctx.createGain()
sink.gain.value = 0
sink.connect(ctx.destination)

let port: MessagePort | null = null
let workletReady: Promise<void> | null = null
interface Mic {
  stop(): void
}
let mic: Mic | null = null
let micWanted = false
let micFake = false
let micBusy = Promise.resolve()

/** Windows can gate desktop-app mic access behind a consent prompt; never wait on it for long. */
const MIC_OPEN_TIMEOUT_MS = 5000

const player = new TtsPlayer(ctx, ttsGain, (playing) => send({ t: 'playback', playing }))

// Binary data goes to main by structured clone (raw bytes, no JSON/base64). The
// transfer list is deliberately empty: Electron's MessagePortMain only accepts
// transferred ports, and a process hop copies the bytes regardless. The worklet
// -> page hop does transfer, since it stays in this process.
function send(msg: AudioToMain): void {
  port?.postMessage(msg)
}

function loadWorklet(): Promise<void> {
  if (!workletReady) workletReady = ctx.audioWorklet.addModule(workletUrl)
  return workletReady
}

class MicError extends Error {
  constructor(
    message: string,
    readonly unavailable: boolean
  ) {
    super(message)
  }
}

function captureNode(): AudioWorkletNode {
  const node = new AudioWorkletNode(ctx, 'jarvis-capture', { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1, channelCountMode: 'explicit' })
  node.port.onmessage = (e: MessageEvent<{ pcm: ArrayBuffer; rms: number }>) => {
    const { pcm, rms } = e.data
    send({ t: 'mic', pcm, rms })
  }
  node.connect(sink)
  return node
}

/** getUserMedia raced against a timeout; a stream that arrives after the timeout is stopped at once. */
function requestMic(): Promise<MediaStream> {
  return new Promise((resolve, reject) => {
    let done = false
    const timer = window.setTimeout(() => {
      done = true
      reject(new MicError('Microphone unavailable (no response from Windows; check Settings > Privacy > Microphone)', true))
    }, MIC_OPEN_TIMEOUT_MS)
    navigator.mediaDevices
      .getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
        video: false
      })
      .then((stream) => {
        if (done) {
          stream.getTracks().forEach((t) => t.stop())
          return
        }
        done = true
        window.clearTimeout(timer)
        resolve(stream)
      })
      .catch((err: unknown) => {
        if (done) return
        done = true
        window.clearTimeout(timer)
        reject(err)
      })
  })
}

async function openRealMic(): Promise<Mic | null> {
  const stream = await requestMic()
  if (!micWanted) {
    stream.getTracks().forEach((t) => t.stop())
    return null
  }
  const source = ctx.createMediaStreamSource(stream)
  const node = captureNode()
  source.connect(node)
  const handle: Mic = {
    stop() {
      node.port.onmessage = null
      source.disconnect()
      node.disconnect()
      stream.getTracks().forEach((t) => t.stop())
    }
  }
  // A device unplugged mid-session ends the track; report it so main can show it.
  for (const track of stream.getAudioTracks()) {
    track.onended = () => {
      if (mic !== handle) return
      handle.stop()
      mic = null
      send({ t: 'mic-state', open: false, error: 'Microphone disconnected', unavailable: true })
    }
  }
  return handle
}

/** JARVIS_FAKE_MIC=1: a quiet oscillator through the same worklet, never routed to the speakers. */
function openFakeMic(): Mic {
  const osc = ctx.createOscillator()
  osc.frequency.value = 220
  const level = ctx.createGain()
  level.gain.value = 0.05
  const node = captureNode()
  osc.connect(level)
  level.connect(node)
  osc.start()
  return {
    stop() {
      node.port.onmessage = null
      osc.stop()
      osc.disconnect()
      level.disconnect()
      node.disconnect()
    }
  }
}

async function openMic(): Promise<void> {
  if (mic) return
  await loadWorklet()
  if (ctx.state === 'suspended') await ctx.resume()
  const handle = micFake ? openFakeMic() : await openRealMic()
  if (!handle) return
  if (!micWanted) {
    handle.stop()
    return
  }
  mic = handle
  send({ t: 'mic-state', open: true, error: null, unavailable: false })
}

function setMic(on: boolean, fake: boolean): void {
  micWanted = on
  micFake = fake
  // Serialise open/close so quick toggles can't leave a stream behind. The
  // request itself is time-boxed, so the chain can never stall.
  micBusy = micBusy.then(async () => {
    if (micWanted && !mic) {
      try {
        await openMic()
      } catch (err) {
        const unavailable = err instanceof MicError ? err.unavailable : isUnavailable(err)
        send({ t: 'mic-state', open: false, error: describe(err), unavailable })
      }
    } else if (!micWanted && mic) {
      mic.stop()
      mic = null
      send({ t: 'mic-state', open: false, error: null, unavailable: false })
    }
  })
}

function isUnavailable(err: unknown): boolean {
  const name = (err as { name?: string })?.name
  return name === 'NotAllowedError' || name === 'NotFoundError' || name === 'NotReadableError' || name === 'SecurityError'
}

function describe(err: unknown): string {
  const e = err as { name?: string; message?: string }
  if (err instanceof MicError) return err.message
  if (e?.name === 'NotAllowedError' || e?.name === 'SecurityError') return 'Microphone unavailable (access denied; check Settings > Privacy > Microphone)'
  if (e?.name === 'NotFoundError') return 'Microphone unavailable (none found)'
  if (e?.name === 'NotReadableError') return 'Microphone unavailable (in use by another app)'
  return `Microphone unavailable (${e?.message || String(err)})`
}

function onMessage(msg: MainToAudio): void {
  switch (msg.t) {
    case 'tts':
      player.enqueue(msg.pcm instanceof Uint8Array ? msg.pcm : new Uint8Array(msg.pcm as ArrayBufferLike))
      break
    case 'flush':
      player.flush()
      break
    case 'mic':
      setMic(msg.on, msg.fake === true)
      break
  }
}

window.addEventListener('message', (e: MessageEvent) => {
  if (e.source !== window || e.data?.type !== 'jarvis-audio-port' || !e.ports[0]) return
  // A new port (main reconnected) replaces the old one; playback state starts fresh.
  port?.close()
  player.flush()
  port = e.ports[0]
  port.onmessage = (ev: MessageEvent<MainToAudio>) => onMessage(ev.data)
  port.start()
})

// Warm the worklet so the first mic open is quick.
void loadWorklet().catch((err) => console.error('capture worklet failed to load', err))
