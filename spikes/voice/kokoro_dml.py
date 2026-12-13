"""Kokoro TTFA / RTF on DirectML (Intel Arc iGPU) vs CPU, same onnxruntime-directml build.

Usage (from repo root):
  uv run --project spikes/voice/dml python spikes/voice/kokoro_dml.py
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

import onnxruntime as ort
from kokoro_onnx import Kokoro

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import MODELS_DIR, OUT_DIR, RTF_PARAGRAPH, TTFA_SENTENCE  # noqa: E402

K = MODELS_DIR / "kokoro"


def bench(model_file: str, providers: list) -> dict:
    t = time.perf_counter()
    so = ort.SessionOptions()
    if any(p == "DmlExecutionProvider" or (isinstance(p, tuple) and p[0] == "DmlExecutionProvider") for p in providers):
        # DirectML requires these (onnxruntime DML EP docs)
        so.enable_mem_pattern = False
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    else:
        so.intra_op_num_threads = 8
    sess = ort.InferenceSession(str(K / model_file), so, providers=providers)
    k = Kokoro.from_session(sess, str(K / "voices-v1.0.bin"))
    load = time.perf_counter() - t
    t = time.perf_counter()
    k.create("Hello.", voice="af_heart", lang="en-us")
    first = time.perf_counter() - t
    k.create("Warm up again.", voice="af_heart", lang="en-us")
    ttfa, dur = [], 0.0
    for _ in range(5):
        t = time.perf_counter()
        a, sr = k.create(TTFA_SENTENCE, voice="af_heart", lang="en-us")
        ttfa.append(time.perf_counter() - t)
        dur = len(a) / sr
    para = []
    for _ in range(3):
        t = time.perf_counter()
        a, sr = k.create(RTF_PARAGRAPH, voice="af_heart", lang="en-us")
        para.append(time.perf_counter() - t)
    pdur = len(a) / sr
    return {
        "providers_used": sess.get_providers(),
        "load_s": round(load, 2),
        "first_call_s": round(first, 2),
        "ttfa_short_s": round(statistics.median(ttfa), 3),
        "short_rtf": round(statistics.median(ttfa) / dur, 3),
        "para_rtf": round(statistics.median(para) / pdur, 3),
    }


def main():
    out = {"onnxruntime": ort.__version__, "available": ort.get_available_providers()}
    print(out)
    for model_file in ("kokoro-v1.0.onnx", "kokoro-v1.0.fp16-gpu.onnx", "kokoro-v1.0.int8.onnx"):
        if not (K / model_file).exists():
            continue
        for name, prov in (("cpu", ["CPUExecutionProvider"]),
                           ("dml", [("DmlExecutionProvider", {"device_id": 0}), "CPUExecutionProvider"])):
            try:
                r = bench(model_file, prov)
            except Exception as e:  # record failures, they are a result
                r = {"error": f"{type(e).__name__}: {e}"[:400]}
            out[f"{model_file}:{name}"] = r
            print(model_file, name, r)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "kokoro_dml.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
