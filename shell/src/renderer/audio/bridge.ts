// Phase 7 placeholder for the audio renderer.
//
// Plan: a hidden renderer captures the mic with getUserMedia
// ({ echoCancellation, noiseSuppression, autoGainControl }) and plays TTS
// through Web Audio in the same renderer, so Chromium's echo canceller can see
// the playback signal. An AudioWorklet resamples to 16 kHz mono PCM16 and
// emits 20 ms (640 byte) frames, which main forwards to the engine as binary
// frames of kind 0x01. TTS frames (0x02) go into a playback queue that a flush
// frame (0x03) empties immediately for barge-in.
//
// Nothing here is wired up yet.

export interface MicCapture {
  start(onFrame: (pcm16: Int16Array) => void): Promise<void>
  stop(): void
}

export interface TtsPlayer {
  enqueue(pcm16At24k: Int16Array): void
  flush(): void
}
