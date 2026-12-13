# Spike 4: local voice stack on this PC

Machine: Intel Core Ultra 9 285H (16 cores: 6P + 8E + 2LP-E), 31 GB RAM, Intel Arc 140T iGPU. No NVIDIA GPU, so no CUDA. Windows 11, Python 3.14.3, onnxruntime 1.32.0. Normal desktop load during the runs (Chrome, Spotify, VS Code, about 18% CPU), so expect some run-to-run noise.

**Result: pass.** Everything in the voice plan installs and runs on Python 3.14 and CPU only. Moonshine v2 streaming is the clear STT default. Kokoro int8 gives about 0.5 s to first audio for a short sentence. Silero VAD and openWakeWord `hey_jarvis` cost under 3% of one core. Nothing forces the engine down to Python 3.13.

Re-run with:

```
uv run --project spikes/voice python spikes/voice/fetch_models.py   # once, about 4.6 GB
uv run --project spikes/voice python spikes/voice/bench.py          # about 12 min, mostly the large Whisper models
uv run --project spikes/voice/dml python spikes/voice/kokoro_dml.py # optional DirectML check
```

Raw results are written to `spikes/out/voice/results.json`, test clips to `spikes/out/voice/clips/`, and voice samples for listening to `spikes/out/voice/voices/`.

## Method

Kokoro synthesised 16 assistant-style commands, rotating through six voices (US and UK, female and male). They include names (Priya, Arjun, Doctor Mehta), numbers, times, "example dot com" and "The Weeknd": 54 s of audio and 141 reference words. Clips were resampled to 16 kHz mono with 0.2 s of leading silence and 0.3 s of trailing silence. Both reference and hypothesis were normalised before computing WER: case, punctuation, number words to digits, "Dr" to "doctor", "a.m." to "am". Spelling a proper noun differently ("weekend" for "Weeknd", "Mater" for "Mehta") still counts as an error. With 141 words, each error adds 0.7 points of WER.

**Caveat: synthetic speech is much easier than a real voice on a laptop mic** (no room noise, accent, disfluency or mic colouring). Use the WERs here only to rank the engines against each other, not as absolute figures. The latency and RTF numbers do carry over to real use.

Moonshine was fed 20 ms frames at real-time pace. Latency runs from the moment the last frame would arrive in real time to the moment `stream.stop()` returns the final text. For Whisper, latency is the time from handing over the complete utterance to the final text. RTF is compute time divided by audio duration (below 1 is faster than real time).

## STT results

| Engine (CPU) | Model size | Latency median / p95 (end of audio to final text) | RTF | WER | Partials while speaking |
|---|---|---|---|---|---|
| Moonshine tiny-streaming | 44 MB | **0.03 / 0.08 s** | 0.09 | 5.0% | yes |
| Moonshine small-streaming | 136 MB | **0.07 / 0.14 s** | 0.16 | 2.1% | yes |
| Moonshine medium-streaming | 257 MB | **0.09 / 0.27 s** | 0.26 | 2.1% | yes |
| faster-whisper base.en int8, beam 5 | 148 MB | 0.41 / 0.59 s | 0.13 | 3.5% | no |
| faster-whisper small.en int8, beam 1 | 486 MB | 1.29 / 1.42 s | 0.38 | 0.7% | no |
| faster-whisper large-v3-turbo int8, beam 1 | 1.6 GB | 4.63 / 5.07 s | 1.39 | 1.4% | no |
| faster-whisper distil-large-v3 int8, beam 1 | 1.5 GB | 5.23 / 5.79 s | 1.54 | 2.1% | no |

Notes:
- **Moonshine streams partial transcripts.** Every one of the 16 utterances produced partials before the end of audio: a median of 5 text updates per utterance, the first about 1.0 s into speech (the default `update_interval=0.5`). Because the transcript is already up to date when speech ends, the final result arrives in tens of milliseconds. Non-streaming Moonshine, which receives the whole clip at once, takes 0.10, 0.20 and 0.33 s for tiny, small and medium.
- Moonshine errors on this set were "weekend" for Weeknd, "Dr Mater" for Doctor Mehta, and a duplicated "and. And" at a pause, which all three sizes produced. Tiny also wrote "note pad" and "sea drive".
- faster-whisper small.en was the most accurate, but it costs 1.3 s per utterance after speech ends, plus the VAD hang-time. That is too slow for the plan's 1.5 s first-acknowledgement target once LLM time is added.
- On this CPU, distil-large-v3 and large-v3-turbo are **slower than real time** (RTF 1.4 to 1.6, about 5 s per short command). Whisper's encoder always processes a 30 s window, so short commands get no discount. They are not practical without an NVIDIA GPU.
- ctranslate2 thread count matters. The library default (4 threads) was 10% to 30% slower than `cpu_threads=8`; the table uses 8. Beam 5 versus beam 1 made no useful accuracy difference on this set.

## TTS results (Kokoro-82M via kokoro-onnx, CPU, voice `af_heart`)

Short sentence (10 words, 3.8 s of audio): "Okay, opening Spotify and playing Blinding Lights for you now."

| Model | ORT threads | TTFA, short sentence | RTF, short | RTF, 14 s paragraph | Load + first call |
|---|---|---|---|---|---|
| kokoro-v1.0.onnx (fp32, 326 MB) | default (16) | 2.0 to 2.6 s | 0.53 to 0.69 | 0.40 | 1.3 s + 0.9 s |
| kokoro-v1.0.onnx (fp32) | 8 | 0.95 to 1.08 s | 0.25 to 0.28 | 0.18 | 1.1 s + 0.3 s |
| **kokoro-v1.0.int8.onnx (92 MB)** | **8** | **0.47 to 0.77 s** | **0.13 to 0.20** | **0.13** | 0.4 s + 0.2 s |

Ranges come from three separate runs.
- **Set `intra_op_num_threads` to 6 to 8.** onnxruntime's default spreads work over all 16 cores, including the slow LP E-cores, and is 2x slower here.
- **TTFA equals the time to synthesise the whole first sentence**, because kokoro-onnx has no streaming inside a sentence. `create_stream()` only splits at its 510-phoneme batch limit, so a 4-sentence reply came back as a single chunk after 1.8 s (int8). The engine must split replies into sentences itself and synthesise them one by one, as the plan says. Done that way, the paragraph's first audio arrived after 0.39 s.
- int8 is about twice as fast as fp32. Nobody has done a listening comparison yet; listen to `spikes/out/voice/voices/*.wav` (rendered with fp32) against an int8 render before deciding for good. If int8 sounds noticeably worse, fp32 at 8 threads (about 1.0 s TTFA) is the fallback.
- Default voice: **`af_heart`** (American English, female). It is the highest-rated voice in Kokoro v1.0's own voice notes. Nobody has listened to it on this machine yet; do that once before locking it in. As an objective check, I synthesised the same 50-word text with 10 voices (af_heart, af_bella, af_nicole, af_sarah, am_michael, am_adam, am_fenrir, bf_emma, bm_george, bm_fable) and transcribed each with Whisper small.en. All 10 came back with 0% WER, so that check confirms intelligibility but does not separate the voices. Suggested male alternative: `am_michael`; British: `bf_emma` or `bm_george` (use `lang="en-gb"`).

## VAD and wake word

| Component | Installs on 3.14? | Cost per 20 ms frame (mean / p99) | Behaviour |
|---|---|---|---|
| Silero VAD v6.3, raw `silero_vad.onnx` through onnxruntime | yes | 0.05 to 0.17 ms / under 4 ms (under 1% of one core) | Detected speech in 16 of 16 clips; median onset 0.26 s against the true 0.20 s; peak probability on low noise 0.13 |
| openWakeWord 0.6.0, `hey_jarvis_v0.1.onnx` | yes | 0.35 to 0.46 ms / 2.1 to 2.7 ms (about 2% of one core; the model runs every 4th frame, about 1.7 ms per 80 ms hop) | See below |

openWakeWord on Kokoro clips, threshold 0.5:
- "Hey Jarvis, open Spotify." in 3 voices: fired every time (score 0.997 to 0.999, 6 to 8 consecutive 80 ms hops above threshold, peak about 0.4 s after the phrase ends).
- "Open Spotify and play some music." scored 0.000 and "Put the jars on the shelf, please." scored 0.001: no fire. No false fires on any of the 16 STT clips.
- **"Hey Travis, open Spotify." scored 0.639, a false fire at 0.5**, but only for a single 80 ms hop. Requiring 2 or more consecutive hops (the `patience` argument of `predict`) or using a threshold of 0.7 rejects it and still keeps every true detection. Use patience=2 or 3.

Silero detail: the v6 graph takes 512-sample windows (32 ms) plus 64 samples of context and a `(2,1,128)` state. 20 ms frames therefore have to be buffered; the wrapper in `bench.py` (`SileroVAD`) does this. The `silero-vad` PyPI package (6.3) resolves on 3.14 but pulls in torch 2.15 (about 250 MB) just for its helper code. Use the raw ONNX file with onnxruntime instead.

## Intel iGPU (DirectML / OpenVINO)

- The default `onnxruntime` 1.32.0 wheel offers only `['AzureExecutionProvider', 'CPUExecutionProvider']`.
- `onnxruntime-directml` 1.24.4 has a cp314 wheel and exposes `DmlExecutionProvider`. **Kokoro fails on it**: a ConvTranspose node in the F0/N predictor (`/encoder/F0.1/pool/ConvTranspose`) throws `80070057 The parameter is incorrect`. This happened with the fp32, fp16-gpu and int8 models, even with `enable_mem_pattern=False` and sequential execution. It also ships the same `onnxruntime` module as the CPU wheel, so it needs its own environment (`spikes/voice/dml/`). Not worth pursuing.
- `onnxruntime-openvino`: **no cp314 wheel** (latest 1.24.1 ships cp311 to cp313 only).
- Conclusion: run on CPU. It meets the latency targets anyway.

## Recommended defaults for this machine

- **STT: Moonshine v2 `medium-streaming` (English, MIT) through `moonshine-voice`.** Final text arrives under 0.3 s p95 after speech ends, partial captions appear while the user speaks, and it uses about a quarter of one core in real time. On synthetic speech it ties with small-streaming; medium is picked because the margin should matter on real mic audio. Switch to `small-streaming` if CPU contention shows up. Keep faster-whisper `small.en` only as an optional "accurate re-transcribe" path; the large Whisper models are out without an NVIDIA GPU.
- **TTS: Kokoro-82M `kokoro-v1.0.int8.onnx` through `kokoro-onnx`, voice `af_heart`, 8 ORT threads, sentence-by-sentence synthesis, pre-warmed at startup.**
- **VAD: Silero v6.3 raw ONNX through onnxruntime** (no torch).
- **Wake word: openWakeWord 0.6.0 `hey_jarvis_v0.1.onnx`, `inference_framework="onnx"`, threshold 0.5 with patience 2 to 3.**

## Packages that worked on Python 3.14.3 (Windows x64, all prebuilt wheels, no source builds)

`moonshine-voice==0.1.6`, `kokoro-onnx==0.6.1` (pulls in `espeakng-loader==0.2.4`, `phonemizer==3.6.0`), `onnxruntime==1.32.0`, `openwakeword==0.6.0` (pulls in `scipy==1.18.1`, `scikit-learn==1.10.0`), `faster-whisper==1.2.1` (`ctranslate2==4.9.3`, `av==19.1.0`, `tokenizers==0.23.3`), `numpy==2.5.5`, `soundfile==0.14.0`, `soxr==1.2.0`, `jiwer==4.0.0`. Optional: `onnxruntime-directml==1.24.4`, which installs but is useless for Kokoro.

## Python 3.14 issues found

- **None blocking.**
- **openWakeWord lock pitfall:** with uv's default universal (all-platform) lock, `openwakeword` silently resolves to **0.4.0**, because 0.6.0's Linux-only `tflite-runtime` marker has no cp314 wheel. Add `[tool.uv] environments = ["sys_platform == 'win32'"]` to the engine's pyproject (or pin `openwakeword>=0.6.0`), or the engine will get the old version.
- `onnxruntime-openvino`: no cp314 wheel (see above).
- `moonshine-voice` bundles its own `onnxruntime.dll` next to `moonshine.dll`. I checked that it works in the same process as the `onnxruntime` 1.32 wheel, loading either one first.

## Model files (all under `models/`, which is gitignored)

| Path | Size | Source |
|---|---|---|
| `models/moonshine/download.moonshine.ai/model/medium-streaming-en/quantized_26_11_02/` | 257 MB | `moonshine_voice` downloader |
| `models/moonshine/download.moonshine.ai/model/small-streaming-en/quantized_26_11_02/` | 136 MB | same |
| `models/moonshine/download.moonshine.ai/model/tiny-streaming-en/quantized_26_11_02/` | 44 MB | same |
| `models/moonshine/download.moonshine.ai/model/spelling-en/` | 1.6 MB | same (optional alphanumeric model) |
| `models/kokoro/kokoro-v1.0.int8.onnx` | 92,361,271 B | GitHub release `model-files-v1.0` of thewh1teagle/kokoro-onnx |
| `models/kokoro/kokoro-v1.0.onnx` | 325,532,387 B | same |
| `models/kokoro/voices-v1.0.bin` | 28,214,398 B | same |
| `models/kokoro/kokoro-v1.0.fp16-gpu.onnx` | 177,464,787 B | same (DirectML test only) |
| `models/silero-vad/silero_vad.onnx` | 2,204,103 B | snakers4/silero-vad tag v6.3 |
| `models/openwakeword/hey_jarvis_v0.1.onnx` | 1,271,370 B | `openwakeword.utils.download_models` (GitHub release v0.5.1) |
| `models/openwakeword/melspectrogram.onnx` | 1,087,958 B | same |
| `models/openwakeword/embedding_model.onnx` | 1,326,578 B | same |
| `models/whisper/base.en`, `small.en`, `distil-large-v3`, `large-v3-turbo` | 148 MB, 486 MB, 1.5 GB, 1.6 GB | Hugging Face (Systran, mobiuslabsgmbh) |

The openWakeWord helper also drops `.tflite` copies and an old `silero_vad.onnx` into its folder; the engine does not need them.

## Minimal API per adapter

```python
# STT: Moonshine streaming
from moonshine_voice.download import get_model_for_language
from moonshine_voice.moonshine_api import ModelArch
from moonshine_voice.transcriber import Transcriber, LineTextChanged, LineCompleted
path, arch = get_model_for_language("en", ModelArch.MEDIUM_STREAMING, cache_root=MODELS / "moonshine")
tr = Transcriber(path, arch, update_interval=0.5)       # load once (0.75 s)
stream = tr.create_stream()                              # one per utterance/session
stream.add_listener(lambda ev: ...)                      # LineTextChanged -> partial caption (ev.line.text),
stream.start()                                           # LineCompleted -> final line
stream.add_audio(frame_float32.tolist(), 16000)          # per 20 ms frame, floats in [-1, 1]
final = stream.stop()                                    # Transcript; " ".join(l.text for l in final.lines)
# tr.set_keyterms(["Spotify", "Priya"]) biases toward names (streaming models only); not benchmarked.

# TTS: Kokoro
import onnxruntime as ort
from kokoro_onnx import Kokoro
so = ort.SessionOptions(); so.intra_op_num_threads = 8
k = Kokoro.from_session(ort.InferenceSession(str(MODELS/"kokoro"/"kokoro-v1.0.int8.onnx"), so,
                        providers=["CPUExecutionProvider"]), str(MODELS/"kokoro"/"voices-v1.0.bin"))
k.create("Ready.", voice="af_heart", lang="en-us")       # pre-warm at startup
audio, sr = k.create(sentence, voice="af_heart", lang="en-us")  # float32 mono, sr = 24000; call per sentence

# VAD: Silero v6.3 raw ONNX (see SileroVAD in spikes/voice/bench.py)
#   inputs: input float32 [1, 64 context + 512], state float32 [2,1,128], sr int64 scalar 16000
#   outputs: prob [1,1], new state; buffer 20 ms frames into 512-sample windows; 1 intra-op thread

# Wake word: openWakeWord
from openwakeword.model import Model
ww = Model(wakeword_models=[str(MODELS/"openwakeword"/"hey_jarvis_v0.1.onnx")], inference_framework="onnx",
           melspec_model_path=str(MODELS/"openwakeword"/"melspectrogram.onnx"),
           embedding_model_path=str(MODELS/"openwakeword"/"embedding_model.onnx"))
score = ww.predict(frame_int16)["hey_jarvis_v0.1"]       # 20 ms int16 frames OK; or predict(x, patience={"hey_jarvis_v0.1": 2}, threshold={"hey_jarvis_v0.1": 0.5})
ww.reset()                                               # after a detection
```

Telemetry: none found in `moonshine-voice` (it only contacts download.moonshine.ai when fetching models). Set `HF_HUB_DISABLE_TELEMETRY=1`, and `HF_HUB_OFFLINE=1` once models are on disk, so faster-whisper and huggingface_hub stay quiet.

## Files

- `spikes/voice/pyproject.toml`, `uv.lock`, `.python-version`: uv project pinned to 3.14, Windows-only lock.
- `spikes/voice/fetch_models.py`: downloads every model into `models/` and skips files already present.
- `spikes/voice/bench.py`: all measurements (`--only synth,kokoro,moonshine,whisper,vad,wakeword,providers`, `--threads`, `--fast`).
- `spikes/voice/common.py`: test utterances, wake clips, WER normaliser.
- `spikes/voice/kokoro_dml.py` with `spikes/voice/dml/pyproject.toml`: DirectML check in a separate environment.
