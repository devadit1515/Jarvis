// Binary audio frame codec (docs/protocol.md, "Binary frames"). Phase 7.
// Byte 0 = kind, bytes 1-3 reserved (zero), bytes 4-7 = LE uint32 sequence,
// rest = payload. Nothing sends or plays audio yet; the engine client routes
// incoming binary frames to an AudioSink, which is a no-op until Phase 7.

import { AUDIO_HEADER_BYTES, AudioFrameKind, type AudioFrame, type AudioFrameKindValue } from './protocol'

const KNOWN_KINDS = new Set<number>(Object.values(AudioFrameKind))

export function encodeAudioFrame(kind: AudioFrameKindValue, seq: number, payload: Uint8Array): Uint8Array {
  const out = new Uint8Array(AUDIO_HEADER_BYTES + payload.byteLength)
  const view = new DataView(out.buffer)
  view.setUint8(0, kind)
  view.setUint32(4, seq >>> 0, true)
  out.set(payload, AUDIO_HEADER_BYTES)
  return out
}

export function decodeAudioFrame(data: Uint8Array): AudioFrame | null {
  if (data.byteLength < AUDIO_HEADER_BYTES) return null
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength)
  const kind = view.getUint8(0)
  if (!KNOWN_KINDS.has(kind)) return null
  return {
    kind: kind as AudioFrameKindValue,
    seq: view.getUint32(4, true),
    payload: data.subarray(AUDIO_HEADER_BYTES)
  }
}

/** Receives audio frames from the engine. Phase 7 implements TTS playback and flush. */
export interface AudioSink {
  onFrame(frame: AudioFrame): void
}

export const nullAudioSink: AudioSink = {
  onFrame() {
    // Phase 7: forward TTS frames to the audio renderer; flush on 0x03.
  }
}
