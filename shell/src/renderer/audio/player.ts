// Gapless TTS playback: 24 kHz mono PCM16 LE chunks of any length are turned
// into AudioBuffers and scheduled back to back on the shared AudioContext.
// Reports when audio actually becomes audible and when the queue drains, using
// the context's output timestamp so the times include output latency.

const TTS_RATE = 24000
/** Jitter cushion before the first chunk of a run, so the next chunk can arrive in time. */
const START_LEAD_S = 0.04
/** Silence shorter than this between chunks does not end a playing run. */
const DRAIN_GRACE_MS = 40

type State = 'idle' | 'pending' | 'playing'

export class TtsPlayer {
  private nextTime = 0
  private sources = new Set<AudioBufferSourceNode>()
  private carry: number | null = null
  private state: State = 'idle'
  private startTimer = 0
  private drainTimer = 0
  private flushTimer = 0
  private flushEndPending = false

  constructor(
    private readonly ctx: AudioContext,
    private readonly out: AudioNode,
    private readonly onPlaying: (playing: boolean) => void
  ) {}

  enqueue(bytes: Uint8Array): void {
    const samples = this.toFloat(bytes)
    if (samples.length === 0) return
    window.clearTimeout(this.drainTimer)
    if (this.ctx.state === 'suspended') void this.ctx.resume()

    const buffer = this.ctx.createBuffer(1, samples.length, TTS_RATE)
    buffer.copyToChannel(samples, 0)
    const src = this.ctx.createBufferSource()
    src.buffer = buffer
    src.connect(this.out)

    const now = this.ctx.currentTime
    if (this.nextTime < now + 0.005) this.nextTime = now + START_LEAD_S
    const startAt = this.nextTime
    src.start(startAt)
    this.nextTime += buffer.duration
    this.sources.add(src)
    src.onended = () => {
      this.sources.delete(src)
      src.disconnect()
      if (this.sources.size === 0) this.scheduleDrain()
    }

    if (this.state === 'idle') {
      this.state = 'pending'
      window.clearTimeout(this.startTimer)
      this.startTimer = window.setTimeout(() => {
        if (this.state !== 'pending') return
        this.emitFlushEnd() // a previous run's flush end always precedes this start
        this.state = 'playing'
        this.onPlaying(true)
      }, this.msUntilAudible(startAt))
    }
  }

  /** Barge-in: silence now and forget everything queued. */
  flush(): void {
    window.clearTimeout(this.startTimer)
    window.clearTimeout(this.drainTimer)
    for (const src of this.sources) {
      src.onended = null
      try {
        src.stop()
      } catch {
        // not started yet
      }
      src.disconnect()
    }
    this.sources.clear()
    this.nextTime = 0
    this.carry = null
    const was = this.state
    this.state = 'idle'
    if (was === 'pending') {
      // Nothing reached the speakers yet.
      this.onPlaying(false)
    } else if (was === 'playing') {
      // stop() is immediate in the graph, but the device still plays what it already
      // received; report the end when that tail has actually played out.
      window.clearTimeout(this.flushTimer)
      this.flushTimer = window.setTimeout(() => this.emitFlushEnd(), this.msUntilAudible(this.ctx.currentTime))
      this.flushEndPending = true
    }
  }

  private emitFlushEnd(): void {
    if (!this.flushEndPending) return
    this.flushEndPending = false
    window.clearTimeout(this.flushTimer)
    this.onPlaying(false)
  }

  private scheduleDrain(): void {
    window.clearTimeout(this.drainTimer)
    // `ended` fires when the context finishes the buffer; the device plays it a little later.
    const tail = Math.max(0, this.msUntilAudible(this.ctx.currentTime))
    this.drainTimer = window.setTimeout(() => {
      if (this.sources.size > 0) return
      const was = this.state
      this.state = 'idle'
      this.nextTime = 0
      window.clearTimeout(this.startTimer)
      if (was === 'playing') this.onPlaying(false)
    }, tail + DRAIN_GRACE_MS)
  }

  /** Milliseconds from now until context time `t` reaches the speakers. */
  private msUntilAudible(t: number): number {
    const ts = this.ctx.getOutputTimestamp?.()
    if (ts && typeof ts.contextTime === 'number' && typeof ts.performanceTime === 'number' && ts.performanceTime > 0) {
      return Math.max(0, ts.performanceTime + (t - ts.contextTime) * 1000 - performance.now())
    }
    const latency = (this.ctx.baseLatency || 0) + (this.ctx.outputLatency || 0)
    return Math.max(0, (t - this.ctx.currentTime + latency) * 1000)
  }

  /** PCM16 LE -> Float32, carrying an odd trailing byte into the next chunk. */
  private toFloat(bytes: Uint8Array): Float32Array<ArrayBuffer> {
    let data = bytes
    if (this.carry !== null) {
      const joined = new Uint8Array(bytes.length + 1)
      joined[0] = this.carry
      joined.set(bytes, 1)
      data = joined
      this.carry = null
    }
    if (data.length % 2 === 1) {
      this.carry = data[data.length - 1]
      data = data.subarray(0, data.length - 1)
    }
    const n = data.length / 2
    const view = new DataView(data.buffer, data.byteOffset, data.length)
    const out = new Float32Array(n)
    for (let i = 0; i < n; i++) out[i] = view.getInt16(i * 2, true) / 32768
    return out
  }
}
