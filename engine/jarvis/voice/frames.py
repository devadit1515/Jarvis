"""Binary audio frames between shell and engine (docs/protocol.md).

byte 0: kind, bytes 1-3: reserved (0), bytes 4-7: uint32 LE sequence, rest: payload.
"""

from __future__ import annotations

import struct

MIC = 0x01  # shell -> engine: 16 kHz mono PCM16 LE, 20 ms (640 bytes), echo-cancelled
TTS = 0x02  # engine -> shell: 24 kHz mono PCM16 LE
FLUSH = 0x03  # engine -> shell: stop playback now

MIC_RATE = 16000
MIC_FRAME_BYTES = 640
TTS_RATE = 24000
_HEADER = struct.Struct("<B3xI")


def encode(kind: int, seq: int, payload: bytes = b"") -> bytes:
    return _HEADER.pack(kind, seq & 0xFFFFFFFF) + payload


def decode(data: bytes) -> tuple[int, int, bytes]:
    if len(data) < _HEADER.size:
        raise ValueError("frame too short")
    kind, seq = _HEADER.unpack_from(data)
    return kind, seq, data[_HEADER.size :]
