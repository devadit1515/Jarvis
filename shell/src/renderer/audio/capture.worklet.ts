// Mic capture worklet: mono mixdown, anti-alias low-pass, resample to 16 kHz,
// and emit 20 ms frames (320 samples) as PCM16 with the frame's RMS level.
// Runs on the audio rendering thread.

// AudioWorkletGlobalScope members (not part of the DOM lib).
declare const sampleRate: number
declare function registerProcessor(name: string, ctor: new () => AudioWorkletProcessor): void
declare abstract class AudioWorkletProcessor {
  readonly port: MessagePort
  abstract process(inputs: Float32Array[][], outputs: Float32Array[][], params: Record<string, Float32Array>): boolean
}

const OUT_RATE = 16000
const FRAME_SAMPLES = 320 // 20 ms at 16 kHz
const TAPS = 63
const CUTOFF_HZ = 7200

/** Windowed-sinc (Blackman) low-pass, normalised to unity DC gain. */
function lowpass(rate: number): Float32Array {
  const fc = Math.min(0.5, CUTOFF_HZ / rate)
  const h = new Float32Array(TAPS)
  const m = TAPS - 1
  let sum = 0
  for (let n = 0; n < TAPS; n++) {
    const x = n - m / 2
    const sinc = x === 0 ? 2 * fc : Math.sin(2 * Math.PI * fc * x) / (Math.PI * x)
    const w = 0.42 - 0.5 * Math.cos((2 * Math.PI * n) / m) + 0.08 * Math.cos((4 * Math.PI * n) / m)
    h[n] = sinc * w
    sum += h[n]
  }
  for (let n = 0; n < TAPS; n++) h[n] /= sum
  return h
}

class CaptureProcessor extends AudioWorkletProcessor {
  private readonly step = sampleRate / OUT_RATE
  private readonly taps = lowpass(sampleRate)
  // FIR delay line, doubled so a contiguous window is always available.
  private readonly delay = new Float32Array(TAPS * 2)
  private delayPos = 0
  // Filtered input samples waiting to be resampled.
  private filtered = new Float32Array(1024)
  private filteredLen = 0
  private readPos = 0
  private frame = new Int16Array(FRAME_SAMPLES)
  private frameLen = 0
  private sumSq = 0

  process(inputs: Float32Array[][]): boolean {
    const channels = inputs[0]
    if (!channels || channels.length === 0 || !channels[0]) return true
    const n = channels[0].length
    for (let i = 0; i < n; i++) {
      let x = 0
      for (let c = 0; c < channels.length; c++) x += channels[c][i]
      x /= channels.length
      this.pushFiltered(this.filter(x))
    }
    this.resample()
    return true
  }

  private filter(x: number): number {
    const d = this.delay
    d[this.delayPos] = x
    d[this.delayPos + TAPS] = x
    this.delayPos = (this.delayPos + 1) % TAPS
    // d[delayPos .. delayPos+TAPS) is the window, oldest first.
    let acc = 0
    const base = this.delayPos
    const h = this.taps
    for (let k = 0; k < TAPS; k++) acc += h[k] * d[base + k]
    return acc
  }

  private pushFiltered(y: number): void {
    if (this.filteredLen === this.filtered.length) {
      const bigger = new Float32Array(this.filtered.length * 2)
      bigger.set(this.filtered)
      this.filtered = bigger
    }
    this.filtered[this.filteredLen++] = y
  }

  private resample(): void {
    const f = this.filtered
    while (this.readPos + 1 < this.filteredLen) {
      const i = Math.floor(this.readPos)
      const frac = this.readPos - i
      this.emit(f[i] + (f[i + 1] - f[i]) * frac)
      this.readPos += this.step
    }
    // Drop consumed samples, keeping the one the next interpolation starts from.
    const used = Math.min(Math.floor(this.readPos), this.filteredLen)
    if (used > 0) {
      f.copyWithin(0, used, this.filteredLen)
      this.filteredLen -= used
      this.readPos -= used
    }
  }

  private emit(sample: number): void {
    const s = sample > 1 ? 1 : sample < -1 ? -1 : sample
    this.sumSq += s * s
    this.frame[this.frameLen++] = s < 0 ? Math.round(s * 32768) : Math.round(s * 32767)
    if (this.frameLen < FRAME_SAMPLES) return
    const rms = Math.sqrt(this.sumSq / FRAME_SAMPLES)
    // Int16Array is little-endian on every platform Electron ships for (x64, arm64).
    const pcm = this.frame.buffer as ArrayBuffer
    this.port.postMessage({ pcm, rms }, [pcm])
    this.frame = new Int16Array(FRAME_SAMPLES)
    this.frameLen = 0
    this.sumSq = 0
  }
}

registerProcessor('jarvis-capture', CaptureProcessor)
