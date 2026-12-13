"""Phase 0 spike 4: local voice stack benchmarks on this PC (CPU only).

Steps (all run by default, or pick with --only):
  synth     Kokoro synthesises the STT test set and wake-word clips -> 16 kHz WAVs
  kokoro    Kokoro TTFA / RTF (fp32 and int8 model), per-voice intelligibility
  moonshine Moonshine v2 streaming STT (tiny/small/medium): partials, latency, WER
  whisper   faster-whisper int8 on CPU: per-utterance latency, WER
  vad       Silero VAD v6.3 (raw ONNX via onnxruntime): per-frame cost, sanity check
  wakeword  openWakeWord hey_jarvis (ONNX): per-frame cost, fires / does not fire
  providers onnxruntime execution providers available

Usage (from repo root):
  uv run --project spikes/voice python spikes/voice/bench.py
  uv run --project spikes/voice python spikes/voice/bench.py --only whisper --whisper base.en,small.en
  ... --fast   feed Moonshine as fast as possible instead of at real-time pace

Run fetch_models.py first. Results go to spikes/out/voice/results.json (gitignored).
"""

from __future__ import annotations

import os

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_OFFLINE", "1")  # models are already on disk
os.environ.setdefault("DO_NOT_TRACK", "1")

import argparse
import asyncio
import json
import platform
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    MODELS_DIR,
    OUT_DIR,
    RTF_PARAGRAPH,
    TTFA_SENTENCE,
    UTTERANCES,
    WAKE_CLIPS,
    WHISPER_MODELS,
    normalize,
    wer,
)

CLIPS_DIR = OUT_DIR / "clips"
KOKORO_DIR = MODELS_DIR / "kokoro"
SR = 16000
FRAME = 320  # 20 ms at 16 kHz

RESULTS: dict = {}


def med(xs):
    return statistics.median(xs) if xs else float("nan")


def p95(xs):
    return float(np.percentile(xs, 95)) if xs else float("nan")


def to16k(audio: np.ndarray, sr: int) -> np.ndarray:
    return soxr.resample(audio.astype(np.float32), sr, SR).astype(np.float32)


def load_clip(name: str) -> np.ndarray:
    a, sr = sf.read(CLIPS_DIR / f"{name}.wav", dtype="float32")
    assert sr == SR
    return a


KOKORO_THREADS = 8  # best on the 285H; ORT's default (all 16 cores incl. LP E-cores) is ~2x slower


def kokoro(model_file: str = "kokoro-v1.0.onnx", threads: int = KOKORO_THREADS, providers=None):
    """threads=0 means onnxruntime's default (one per core)."""
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    so = ort.SessionOptions()
    so.intra_op_num_threads = threads
    sess = ort.InferenceSession(str(KOKORO_DIR / model_file), so,
                                providers=providers or ["CPUExecutionProvider"])
    return Kokoro.from_session(sess, str(KOKORO_DIR / "voices-v1.0.bin"))


# --------------------------------------------------------------------------- synth
def step_synth():
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    k = kokoro()
    lead, tail = np.zeros(int(0.2 * SR), np.float32), np.zeros(int(0.3 * SR), np.float32)
    total = 0.0
    for i, (text, voice) in enumerate(UTTERANCES):
        audio, sr = k.create(text, voice=voice, speed=1.0, lang="en-us" if voice[0] == "a" else "en-gb")
        a = np.concatenate([lead, to16k(audio, sr), tail])
        sf.write(CLIPS_DIR / f"utt{i:02d}.wav", a, SR, subtype="PCM_16")
        total += len(a) / SR
    pad = np.zeros(SR, np.float32)
    for name, text, voice, _ in WAKE_CLIPS:
        audio, sr = k.create(text, voice=voice, lang="en-us" if voice[0] == "a" else "en-gb")
        sf.write(CLIPS_DIR / f"{name}.wav", np.concatenate([pad, to16k(audio, sr), pad]), SR, subtype="PCM_16")
    (CLIPS_DIR / "references.json").write_text(
        json.dumps([{"clip": f"utt{i:02d}", "text": t, "voice": v} for i, (t, v) in enumerate(UTTERANCES)], indent=1)
    )
    print(f"synth: {len(UTTERANCES)} utterances ({total:.1f} s audio) + {len(WAKE_CLIPS)} wake clips -> {CLIPS_DIR}")
    RESULTS["synth"] = {"n_utterances": len(UTTERANCES), "audio_s": round(total, 2)}


def test_set():
    clips = [load_clip(f"utt{i:02d}") for i in range(len(UTTERANCES))]
    refs = [t for t, _ in UTTERANCES]
    return clips, refs


# --------------------------------------------------------------------------- kokoro
def kokoro_ttfa(k, voice: str, reps: int = 5) -> dict:
    """TTFA for one short sentence = full synth time of that sentence (kokoro-onnx
    does not stream inside a sentence). RTF from a 4-sentence paragraph.

    create_stream() only splits at its 510-phoneme batch limit, so a paragraph
    this size comes back as ONE chunk; para_first_sentence_s is what TTFA becomes
    if the engine splits replies into sentences itself (the plan's approach)."""
    lang = "en-us" if voice[0] == "a" else "en-gb"
    k.create("Warm up.", voice=voice, lang=lang)
    ttfa, dur = [], 0.0
    for _ in range(reps):
        t = time.perf_counter()
        audio, sr = k.create(TTFA_SENTENCE, voice=voice, lang=lang)
        ttfa.append(time.perf_counter() - t)
        dur = len(audio) / sr

    async def first_chunk():
        t = time.perf_counter()
        first, n, chunks = None, 0, 0
        async for audio, sr in k.create_stream(RTF_PARAGRAPH, voice=voice, lang=lang):
            if first is None:
                first = time.perf_counter() - t
            n += len(audio)
            chunks += 1
        return first, time.perf_counter() - t, n / sr, chunks

    para = [asyncio.run(first_chunk()) for _ in range(3)]
    first_sentence = RTF_PARAGRAPH.split(". ")[0] + "."
    fs = []
    for _ in range(3):
        t = time.perf_counter()
        k.create(first_sentence, voice=voice, lang=lang)
        fs.append(time.perf_counter() - t)
    return {
        "ttfa_short_s": round(med(ttfa), 3),
        "short_audio_s": round(dur, 2),
        "short_rtf": round(med(ttfa) / dur, 3),
        "para_stream_chunks": para[0][3],
        "para_first_chunk_s": round(med([p[0] for p in para]), 3),
        "para_total_s": round(med([p[1] for p in para]), 3),
        "para_audio_s": round(para[0][2], 2),
        "para_rtf": round(med([p[1] for p in para]) / para[0][2], 3),
        "para_first_sentence_s": round(med(fs), 3),
    }


def step_kokoro():
    import onnxruntime as ort

    out = {"providers": ort.get_available_providers(), "threads_used_below": KOKORO_THREADS}
    for model_file in ("kokoro-v1.0.onnx", "kokoro-v1.0.int8.onnx"):
        for threads in (0, KOKORO_THREADS):
            t = time.perf_counter()
            k = kokoro(model_file, threads)
            load = time.perf_counter() - t
            t = time.perf_counter()
            k.create("Hello.", voice="af_heart", lang="en-us")
            first = time.perf_counter() - t
            r = kokoro_ttfa(k, "af_heart")
            r.update(load_s=round(load, 2), first_call_s=round(first, 2),
                     size_mb=round((KOKORO_DIR / model_file).stat().st_size / 1e6, 1))
            out[f"{model_file}:threads={threads or 'default'}"] = r
            print(f"kokoro {model_file} threads={threads or 'default'}: {r}")
            del k

    # Candidate voices: save samples for listening and do an STT round-trip as an
    # objective intelligibility proxy (small.en, beam 5).
    from faster_whisper import WhisperModel

    wm = WhisperModel(str(MODELS_DIR / "whisper" / "small.en"), device="cpu", compute_type="int8")
    k = kokoro("kokoro-v1.0.onnx")
    samples = OUT_DIR / "voices"
    samples.mkdir(parents=True, exist_ok=True)
    voices = {}
    text = TTFA_SENTENCE + " " + RTF_PARAGRAPH
    for v in ("af_heart", "af_bella", "af_nicole", "af_sarah", "am_michael", "am_adam",
              "am_fenrir", "bf_emma", "bm_george", "bm_fable"):
        lang = "en-us" if v[0] == "a" else "en-gb"
        audio, sr = k.create(text, voice=v, lang=lang)
        sf.write(samples / f"{v}.wav", audio, sr, subtype="PCM_16")
        segs, _ = wm.transcribe(to16k(audio, sr), language="en", beam_size=5, condition_on_previous_text=False)
        hyp = " ".join(s.text for s in segs)
        voices[v] = {"roundtrip_wer": round(wer([text], [hyp]), 3), "audio_s": round(len(audio) / sr, 2)}
    out["voices"] = voices
    print(f"kokoro voices (STT round-trip WER): {voices}")
    RESULTS["kokoro"] = out


# --------------------------------------------------------------------------- moonshine
def step_moonshine(fast: bool):
    from moonshine_voice.download import get_model_for_language
    from moonshine_voice.moonshine_api import ModelArch
    from moonshine_voice.transcriber import LineTextChanged, Transcriber

    clips, refs = test_set()
    audio_total = sum(len(c) for c in clips) / SR
    out = {}
    for arch in (ModelArch.TINY_STREAMING, ModelArch.SMALL_STREAMING, ModelArch.MEDIUM_STREAMING):
        path, _ = get_model_for_language("en", arch, cache_root=MODELS_DIR / "moonshine")
        t = time.perf_counter()
        tr = Transcriber(path, arch, update_interval=0.5)
        load = time.perf_counter() - t
        tr.transcribe_without_streaming(list(clips[0]), SR)  # warm-up

        # Non-streaming: whole utterance handed over after it ends.
        ns_lat, ns_hyp = [], []
        for c in clips:
            t = time.perf_counter()
            res = tr.transcribe_without_streaming(list(c), SR)
            ns_lat.append(time.perf_counter() - t)
            ns_hyp.append(" ".join(l.text for l in res.lines))

        # Streaming: 20 ms frames at real-time pace, stop() at end of audio.
        st_lat, st_hyp, partials, first_partial, compute = [], [], [], [], []
        for c in clips:
            events = []
            stream = tr.create_stream(update_interval=0.5)
            t0 = None

            def on_event(ev, events=events):
                if isinstance(ev, LineTextChanged):
                    events.append((time.perf_counter(), ev.line.text, ev.line.is_complete))

            stream.add_listener(on_event)
            stream.start()
            busy = 0.0
            t0 = time.perf_counter()
            n = len(c) // FRAME
            for i in range(n):
                if not fast:
                    delay = t0 + i * FRAME / SR - time.perf_counter()
                    if delay > 0:
                        time.sleep(delay)
                ts = time.perf_counter()
                stream.add_audio(c[i * FRAME:(i + 1) * FRAME].tolist(), SR)
                busy += time.perf_counter() - ts
            audio_end = t0 + n * FRAME / SR if not fast else time.perf_counter()
            if not fast:
                delay = audio_end - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
            ts = time.perf_counter()
            res = stream.stop()
            t_final = time.perf_counter()
            busy += t_final - ts
            st_lat.append(t_final - max(audio_end, ts))
            compute.append(busy)
            st_hyp.append(" ".join(l.text for l in res.lines) if res else "")
            pre_stop = [e for e in events if e[0] < ts]
            partials.append(len(pre_stop))
            if pre_stop:
                first_partial.append(pre_stop[0][0] - t0)
            if hasattr(stream, "close"):
                stream.close()
        tr.close()
        r = {
            "load_s": round(load, 2),
            "stream_latency_median_s": round(med(st_lat), 3),
            "stream_latency_p95_s": round(p95(st_lat), 3),
            "stream_rtf": round(sum(compute) / audio_total, 3),
            "stream_wer": round(wer(refs, st_hyp), 3),
            "partials_per_utt_median": med(partials),
            "utts_with_partials": sum(1 for p in partials if p > 0),
            "first_partial_after_s_median": round(med(first_partial), 2),
            "nonstream_latency_median_s": round(med(ns_lat), 3),
            "nonstream_rtf": round(sum(ns_lat) / audio_total, 3),
            "nonstream_wer": round(wer(refs, ns_hyp), 3),
            "paced_realtime": not fast,
            "hyps_stream": st_hyp,
        }
        out[arch.name.lower()] = r
        print(f"moonshine {arch.name}: " + json.dumps({k: v for k, v in r.items() if k != 'hyps_stream'}))
        for ref, hyp in zip(refs, st_hyp):
            if normalize(ref) != normalize(hyp):
                print(f"    REF {ref}\n    HYP {hyp}")
    RESULTS["moonshine"] = out


# --------------------------------------------------------------------------- whisper
def step_whisper(models: list[str], threads: int):
    from faster_whisper import WhisperModel

    clips, refs = test_set()
    audio_total = sum(len(c) for c in clips) / SR
    out = {}
    for name in models:
        path = MODELS_DIR / "whisper" / name
        if not path.exists():
            print(f"whisper {name}: not downloaded, skipped")
            continue
        t = time.perf_counter()
        m = WhisperModel(str(path), device="cpu", compute_type="int8", cpu_threads=threads)
        load = time.perf_counter() - t
        list(m.transcribe(clips[0], language="en", beam_size=1)[0])  # warm-up
        r = {"load_s": round(load, 2), "size_mb": round(sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) / 1e6)}
        for beam in (1, 5):
            lat, hyp = [], []
            for c in clips:
                t = time.perf_counter()
                segs, _ = m.transcribe(c, language="en", beam_size=beam, condition_on_previous_text=False,
                                       without_timestamps=True, vad_filter=False)
                hyp.append(" ".join(s.text.strip() for s in segs))
                lat.append(time.perf_counter() - t)
            r[f"beam{beam}"] = {
                "latency_median_s": round(med(lat), 3),
                "latency_p95_s": round(p95(lat), 3),
                "rtf": round(sum(lat) / audio_total, 3),
                "wer": round(wer(refs, hyp), 3),
                "hyps": hyp,
            }
            print(f"whisper {name} beam{beam}: lat med {med(lat):.3f}s p95 {p95(lat):.3f}s "
                  f"rtf {sum(lat) / audio_total:.3f} wer {wer(refs, hyp):.3f}")
            for ref, h in zip(refs, hyp):
                if normalize(ref) != normalize(h):
                    print(f"    REF {ref}\n    HYP {h}")
        out[name] = r
        del m
    RESULTS["whisper"] = {"cpu_threads": threads, **out}


# --------------------------------------------------------------------------- vad
class SileroVAD:
    """Minimal onnxruntime wrapper for silero_vad.onnx (v5/v6 graph): 512-sample
    windows at 16 kHz with 64 samples of left context and a recurrent state."""

    WINDOW, CONTEXT = 512, 64

    def __init__(self, path: Path):
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self):
        self.state = np.zeros((2, 1, 128), np.float32)
        self.context = np.zeros((1, self.CONTEXT), np.float32)
        self.buf = np.zeros(0, np.float32)

    def window(self, x: np.ndarray) -> float:
        inp = np.concatenate([self.context, x[None, :]], axis=1)
        out, self.state = self.sess.run(None, {"input": inp, "state": self.state, "sr": np.array(SR, np.int64)})
        self.context = inp[:, -self.CONTEXT:]
        return float(out[0][0])

    def feed(self, frame: np.ndarray) -> list[float]:
        """Accept any frame size (e.g. 20 ms); returns probs for completed windows."""
        self.buf = np.concatenate([self.buf, frame])
        probs = []
        while len(self.buf) >= self.WINDOW:
            probs.append(self.window(self.buf[: self.WINDOW]))
            self.buf = self.buf[self.WINDOW:]
        return probs


def step_vad():
    import onnxruntime as ort

    path = MODELS_DIR / "silero-vad" / "silero_vad.onnx"
    sess = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    io = {"inputs": [(i.name, i.shape, i.type) for i in sess.get_inputs()],
          "outputs": [(o.name, o.shape) for o in sess.get_outputs()]}
    vad = SileroVAD(path)
    clips, _ = test_set()
    per_frame, detected = [], []
    for c in clips:
        vad.reset()
        probs = []
        for i in range(len(c) // FRAME):
            t = time.perf_counter()
            probs += vad.feed(c[i * FRAME:(i + 1) * FRAME])
            per_frame.append(time.perf_counter() - t)
        probs = np.array(probs)
        speech = probs > 0.5
        # first/last speech window vs the known 0.2 s lead / 0.3 s tail padding
        idx = np.flatnonzero(speech)
        detected.append({
            "speech_frac": round(float(speech.mean()), 2),
            "onset_s": round(idx[0] * 512 / SR, 2) if len(idx) else None,
            "offset_s": round((idx[-1] + 1) * 512 / SR, 2) if len(idx) else None,
            "clip_s": round(len(c) / SR, 2),
        })
    # pure silence and low noise should not trigger
    vad.reset()
    noise = (np.random.default_rng(0).standard_normal(SR * 3) * 0.003).astype(np.float32)
    noise_probs = [p for i in range(len(noise) // FRAME) for p in vad.feed(noise[i * FRAME:(i + 1) * FRAME])]
    pf = np.array(per_frame) * 1e3
    r = {
        "model_io": io,
        "size_kb": round(path.stat().st_size / 1e3),
        "per_20ms_frame_ms_mean": round(float(pf.mean()), 4),
        "per_20ms_frame_ms_p99": round(float(np.percentile(pf, 99)), 4),
        "per_32ms_window_ms_mean": round(float(pf.sum() / (sum(len(c) for c in clips) / 512)), 4),
        "cpu_fraction_of_realtime": round(float(pf.mean()) / 20.0, 5),
        "all_utts_detected": all(d["onset_s"] is not None for d in detected),
        "onset_median_s": med([d["onset_s"] for d in detected if d["onset_s"] is not None]),
        "noise_max_prob": round(max(noise_probs), 3),
        "per_clip": detected,
    }
    print("vad: " + json.dumps({k: v for k, v in r.items() if k not in ("per_clip",)}))
    RESULTS["vad"] = r


# --------------------------------------------------------------------------- wakeword
def step_wakeword():
    import importlib.metadata

    from openwakeword.model import Model

    d = MODELS_DIR / "openwakeword"
    m = Model(
        wakeword_models=[str(d / "hey_jarvis_v0.1.onnx")],
        inference_framework="onnx",
        melspec_model_path=str(d / "melspectrogram.onnx"),
        embedding_model_path=str(d / "embedding_model.onnx"),
    )
    key = list(m.models.keys())[0]
    clips = {}
    per_frame = []
    for name, text, voice, should in WAKE_CLIPS:
        a = load_clip(name)
        x = (np.clip(a, -1, 1) * 32767).astype(np.int16)
        m.reset()
        scores = []
        for i in range(len(x) // FRAME):
            t = time.perf_counter()
            p = m.predict(x[i * FRAME:(i + 1) * FRAME])
            per_frame.append(time.perf_counter() - t)
            scores.append(p[key])
        mx = float(max(scores))
        peak_t = (int(np.argmax(scores)) + 1) * FRAME / SR
        # predictions only change every 80 ms (4 frames); count distinct 80 ms hops
        above = int(np.sum(np.array(scores[3::4]) >= 0.5))
        clips[name] = {"text": text, "should_fire": should, "max_score": round(mx, 3),
                       "hops_80ms_above_0.5": above,
                       "fired@0.5": mx >= 0.5, "peak_at_s": round(peak_t, 2), "ok": (mx >= 0.5) == should}
    # also the STT test set: none contains the wake phrase
    fp = 0
    for i in range(len(UTTERANCES)):
        x = (np.clip(load_clip(f"utt{i:02d}"), -1, 1) * 32767).astype(np.int16)
        m.reset()
        mx = max(m.predict(x[j * FRAME:(j + 1) * FRAME])[key] for j in range(len(x) // FRAME))
        fp += mx >= 0.5
    pf = np.array(per_frame) * 1e3
    r = {
        "openwakeword_version": importlib.metadata.version("openwakeword"),
        "model_key": key,
        "per_20ms_frame_ms_mean": round(float(pf.mean()), 3),
        "per_20ms_frame_ms_p99": round(float(np.percentile(pf, 99)), 3),
        "per_80ms_inference_ms_approx": round(float(pf.mean()) * 4, 3),
        "cpu_fraction_of_realtime": round(float(pf.mean()) / 20.0, 4),
        "clips": clips,
        "false_fires_on_stt_set": int(fp),
        "all_ok": all(c["ok"] for c in clips.values()) and fp == 0,
    }
    print("wakeword: " + json.dumps(r))
    RESULTS["wakeword"] = r


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="synth,kokoro,moonshine,whisper,vad,wakeword,providers")
    ap.add_argument("--whisper", default=",".join(WHISPER_MODELS))
    ap.add_argument("--threads", type=int, default=8, help="ctranslate2 cpu_threads (0 = library default, 4)")
    ap.add_argument("--fast", action="store_true", help="do not pace Moonshine streaming at real time")
    args = ap.parse_args()
    steps = args.only.split(",")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    res_path = OUT_DIR / "results.json"
    if res_path.exists():
        RESULTS.update(json.loads(res_path.read_text()))
    RESULTS["machine"] = {"platform": platform.platform(), "python": sys.version.split()[0],
                          "processor": platform.processor(), "cpu_count": os.cpu_count()}
    if "synth" in steps or not (CLIPS_DIR / "utt00.wav").exists():
        step_synth()
    if "providers" in steps:
        import onnxruntime as ort

        RESULTS["onnxruntime"] = {"version": ort.__version__, "providers": ort.get_available_providers()}
        print(f"onnxruntime {ort.__version__}: {ort.get_available_providers()}")
    if "vad" in steps:
        step_vad()
    if "wakeword" in steps:
        step_wakeword()
    if "kokoro" in steps:
        step_kokoro()
    if "moonshine" in steps:
        step_moonshine(args.fast)
    if "whisper" in steps:
        step_whisper(args.whisper.split(","), args.threads)
    res_path.write_text(json.dumps(RESULTS, indent=1, default=str))
    print(f"results -> {res_path}")


if __name__ == "__main__":
    main()
