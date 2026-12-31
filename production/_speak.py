"""Speech process. Runs under the separate narration interpreter, never the main one.

Reads a request file with model paths and text segments, writes one WAV and a result file.
"""

import json
import sys
import time
import wave


def session(path, threads):
    import onnxruntime  # type: ignore[import-not-found]

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    return onnxruntime.InferenceSession(path, options, providers=["CPUExecutionProvider"])


def kokoro(request):
    from kokoro_onnx import Kokoro  # type: ignore[import-not-found]

    files = request["files"]
    engine = Kokoro.from_session(session(files["model"], request["threads"]), files["voices"])

    def say(text):
        audio, rate = engine.create(text, request["voice"], speed=request["speed"], lang="en-us")
        return (audio.clip(-1, 1) * 32767).astype("<i2").tobytes(), rate

    return say


def piper(request):
    from piper_tts import PiperVoice, SynthesisConfig  # type: ignore[import-not-found]
    from piper_tts.config import PiperConfig  # type: ignore[import-not-found]

    files = request["files"]
    with open(files["config"], encoding="utf8") as stream:
        config = PiperConfig.from_dict(json.load(stream))
    engine = PiperVoice(session=session(files["model"], request["threads"]), config=config)
    # The default stretches each sentence to full scale, so short ones become louder.
    options = SynthesisConfig(
        length_scale=config.length_scale / request["speed"], normalize_audio=False
    )

    def say(text):
        chunks = list(engine.synthesize(text, options))
        return b"".join(chunk.audio_int16_bytes for chunk in chunks), chunks[0].sample_rate

    return say


def main():
    with open(sys.argv[1], encoding="utf8") as stream:
        request = json.load(stream)
    start = time.perf_counter()
    say = {"kokoro": kokoro, "piper": piper}[request["engine"]](request)
    loaded = time.perf_counter()
    marks, total, rate = [], 0, 0
    with wave.open(request["output"], "wb") as audio:
        for segment in request["segments"]:
            data, found = say(segment["text"])
            if not rate:
                rate = found
                audio.setparams((1, 2, rate, 0, "NONE", "NONE"))
            quiet = int(segment["pause"] * rate)
            audio.writeframes(data + bytes(2 * quiet))
            marks.append([total / rate, (total + len(data) // 2) / rate])
            total += len(data) // 2 + quiet
    result = {
        "marks": marks,
        "load_seconds": loaded - start,
        "speak_seconds": time.perf_counter() - loaded,
    }
    with open(request["result"], "w", encoding="utf8") as stream:
        json.dump(result, stream)


if __name__ == "__main__":
    main()
