// Audio bridge (Phase 7). Owns the hidden audio window, which does both mic
// capture and TTS playback (one renderer, so Chromium's echo canceller works),
// and moves audio between it and the engine connection:
//   mic:  window --(MessagePort, ArrayBuffer)--> main --(binary 0x01)--> engine
//   tts:  engine --(binary 0x02 / 0x03)--> main --(MessagePort)--> window

import { BrowserWindow, MessageChannelMain, type MessagePortMain } from 'electron'
import { join } from 'node:path'
import { encodeAudioFrame, type AudioSink } from '../shared/audio'
import { Channels, type AudioStatus, type AudioToMain, type MainToAudio } from '../shared/ipc'
import { AudioFrameKind, type AudioFrame } from '../shared/protocol'
import { loadRenderer } from './windows'

const MIC_FRAME_BYTES = 640
const LEVEL_INTERVAL_MS = 50

export interface AudioBridgeHost {
  sendBinary(frame: Uint8Array): void
  connected(): boolean
  /** Report playback state to the engine (`audio.playback`). */
  reportPlayback(playing: boolean): void
  /** Live mic level for the orb (already throttled). */
  onLevel(level: number): void
  onStatus(status: AudioStatus): void
}

export class AudioBridge implements AudioSink {
  private win: BrowserWindow | null = null
  private port: MessagePortMain | null = null
  private seq = 0
  private voiceOn = false
  private supported = false
  private lastLevelAt = 0
  /** Set when opening failed; only toggling Voice on again (off -> on) retries. */
  private micUnavailable = false
  private readonly fakeMic = process.env.JARVIS_FAKE_MIC === '1'
  /** Setup wizard mic check: mic open for the level meter, audio not sent to the engine. */
  private micCheck = false
  private _status: AudioStatus = { supported: false, micOpen: false, micUnavailable: false, playing: false, error: null }

  constructor(private readonly host: AudioBridgeHost) {}

  get webContents(): Electron.WebContents | null {
    return this.win && !this.win.isDestroyed() ? this.win.webContents : null
  }

  get status(): AudioStatus {
    return this._status
  }

  start(): void {
    const win = new BrowserWindow({
      show: false,
      focusable: false,
      skipTaskbar: true,
      width: 1,
      height: 1,
      title: 'Jarvis audio',
      webPreferences: {
        preload: join(__dirname, '../preload/audio.js'),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        backgroundThrottling: false,
        autoplayPolicy: 'no-user-gesture-required',
        spellcheck: false
      }
    })
    this.win = win
    win.webContents.on('did-finish-load', () => this.connectPort())
    win.webContents.on('render-process-gone', (_e, details) => {
      console.warn(`[audio] renderer gone (${details.reason}); reloading`)
      this.port?.close()
      this.port = null
      this.setStatus({ micOpen: false, playing: false })
      if (!win.isDestroyed()) loadRenderer(win, 'audio')
    })
    loadRenderer(win, 'audio')
  }

  destroy(): void {
    this.port?.close()
    this.port = null
    if (this.win && !this.win.isDestroyed()) this.win.destroy()
    this.win = null
  }

  /**
   * Engine settings changed. `voice` absent means an engine without voice
   * support: the mic stays closed.
   */
  setVoice(voice: boolean | undefined): void {
    const turnedOn = voice === true && !this.voiceOn
    this.supported = typeof voice === 'boolean'
    this.voiceOn = voice === true
    if (turnedOn && this.micUnavailable) {
      this.micUnavailable = false
      this.setStatus({ micUnavailable: false, error: null })
    }
    this.setStatus({ supported: this.supported })
    this.syncMic()
  }

  /** Engine connection changed: the mic is only open while there is an engine to hear it. */
  onConnection(): void {
    if (!this.host.connected()) this.post({ t: 'flush' })
    this.syncMic()
  }

  // AudioSink: binary frames from the engine.
  onFrame(frame: AudioFrame): void {
    if (frame.kind === AudioFrameKind.TtsPcm24k) {
      // Copy: the payload is a view into ws's receive buffer, and structured clone
      // would ship the whole underlying buffer.
      if (frame.payload.byteLength > 0) this.post({ t: 'tts', pcm: new Uint8Array(frame.payload) })
    } else if (frame.kind === AudioFrameKind.TtsFlush) {
      this.post({ t: 'flush' })
    }
  }

  /** Open (or close) the mic for the setup wizard's level check. A user-initiated check retries an unavailable mic. */
  setMicCheck(on: boolean): void {
    if (on === this.micCheck) return
    this.micCheck = on
    if (on && this.micUnavailable) {
      this.micUnavailable = false
      this.setStatus({ micUnavailable: false, error: null })
    }
    this.syncMic()
  }

  private get streaming(): boolean {
    return this.voiceOn && this.host.connected()
  }

  private syncMic(): void {
    const on = (this.streaming || this.micCheck) && !this.micUnavailable
    this.post({ t: 'mic', on, fake: this.fakeMic })
  }

  private connectPort(): void {
    this.port?.close()
    const { port1, port2 } = new MessageChannelMain()
    this.port = port1
    port1.on('message', (e) => this.onAudioMessage(e.data as AudioToMain))
    port1.start()
    this.win?.webContents.postMessage(Channels.audioPort, null, [port2])
    if (this.fakeMic) console.warn('[audio] JARVIS_FAKE_MIC=1: using a synthetic test tone instead of the microphone')
    this.syncMic()
  }

  private post(msg: MainToAudio): void {
    this.port?.postMessage(msg)
  }

  private onAudioMessage(msg: AudioToMain): void {
    switch (msg.t) {
      case 'mic': {
        const pcm = new Uint8Array(msg.pcm)
        if (pcm.byteLength !== MIC_FRAME_BYTES) return
        if (this.streaming) {
          this.host.sendBinary(encodeAudioFrame(AudioFrameKind.MicPcm16k, this.seq, pcm))
          this.seq = (this.seq + 1) >>> 0
        }
        const now = Date.now()
        if (now - this.lastLevelAt >= LEVEL_INTERVAL_MS) {
          this.lastLevelAt = now
          // Speech RMS sits around 0.02-0.2; scale so normal speech fills the orb's range.
          this.host.onLevel(Math.min(1, Math.sqrt(Math.max(0, msg.rms)) * 2.2))
        }
        break
      }
      case 'playback':
        this.setStatus({ playing: msg.playing })
        this.host.reportPlayback(msg.playing)
        break
      case 'mic-state':
        if (msg.error) console.warn(`[audio] mic: ${msg.error}`)
        if (msg.unavailable) this.micUnavailable = true
        this.setStatus({ micOpen: msg.open, micUnavailable: this.micUnavailable, error: msg.error })
        if (!msg.open) this.host.onLevel(0)
        break
    }
  }

  private setStatus(patch: Partial<AudioStatus>): void {
    const next = { ...this._status, ...patch }
    if ((Object.keys(next) as (keyof AudioStatus)[]).every((k) => next[k] === this._status[k])) return
    this._status = next
    this.host.onStatus(next)
  }
}
