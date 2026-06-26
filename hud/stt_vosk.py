# JARVIS speech-to-text via Vosk (offline, free, accent-aware).
# Captures the mic continuously, recognizes speech, and prints:
#   - recognized phrases (one per line)
#   - "@LVL <0-100>" mic level for the orb
# Writes a debug log to hud/stt-debug.log.
import os
import sys
import json
import queue
import array

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, 'stt-debug.log')
MODEL_DIR = os.path.join(HERE, 'models', 'vosk-model-small-en-in-0.4')
SAMPLE_RATE = 16000
BLOCK = 2000  # samples per callback (~8 reads/sec)


def log(msg):
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(msg + '\n')
    except Exception:
        pass


def emit(line):
    sys.stdout.write(line + '\n')
    sys.stdout.flush()


def rms_level(data_bytes):
    a = array.array('h')          # int16
    a.frombytes(data_bytes)
    if not len(a):
        return 0
    # sample to keep it cheap
    step = max(1, len(a) // 400)
    acc = 0
    n = 0
    for i in range(0, len(a), step):
        v = a[i] / 32768.0
        acc += v * v
        n += 1
    rms = (acc / n) ** 0.5 if n else 0.0
    return int(min(100, rms * 300))


def main():
    try:
        from vosk import Model, KaldiRecognizer
        import sounddevice as sd
    except Exception as e:
        log('import failed: ' + repr(e))
        sys.exit(1)

    if not os.path.isdir(MODEL_DIR):
        log('model missing: ' + MODEL_DIR)
        sys.exit(1)

    try:
        model = Model(MODEL_DIR)
        rec = KaldiRecognizer(model, SAMPLE_RATE)
        rec.SetWords(False)
    except Exception as e:
        log('model load failed: ' + repr(e))
        sys.exit(1)

    q = queue.Queue()

    def cb(indata, frames, time_info, status):
        if status:
            log('audio status: ' + str(status))
        q.put(bytes(indata))

    try:
        stream = sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=BLOCK,
                                   dtype='int16', channels=1, callback=cb)
    except Exception as e:
        log('mic open failed: ' + repr(e))
        sys.exit(1)

    with stream:
        log('vosk listening (model=en-in, %d Hz)' % SAMPLE_RATE)
        while True:
            data = q.get()
            emit('@LVL ' + str(rms_level(data)))
            if rec.AcceptWaveform(data):
                res = json.loads(rec.Result())
                txt = (res.get('text') or '').strip()
                if txt:
                    log('REC: ' + txt)
                    emit(txt)


if __name__ == '__main__':
    main()
