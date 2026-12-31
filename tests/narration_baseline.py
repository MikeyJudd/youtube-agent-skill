"""Speak a sample script with the installed eSpeak NG fixture voice, for comparison only.

python tests/narration_baseline.py templates/narration/standard.txt out.wav --repeats 5
"""

import argparse
import ctypes
import json
import resource
import time
import wave
from pathlib import Path

import espeakng_loader  # type: ignore[import-untyped]

from production.narration import measure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("script", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    lib = espeakng_loader.load_library()
    rate = lib.espeak_Initialize(2, 0, espeakng_loader.get_data_path().encode(), 0)
    if rate <= 0 or lib.espeak_SetVoiceByName(b"en-us"):
        raise RuntimeError("fixture voice unavailable")
    pcm = bytearray()

    @ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
    def receive(pointer, count, events):
        if pointer:
            pcm.extend(ctypes.string_at(pointer, count * 2))
        return 0

    lib.espeak_SetSynthCallback(receive)
    lib.espeak_Synth.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint, ctypes.c_int]
    lib.espeak_Synth.argtypes += [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    script = args.script.read_text(encoding="utf8")
    text = script.encode()
    start = time.perf_counter()
    for _ in range(args.repeats):
        # Flag 1 marks UTF-8 input.
        if lib.espeak_Synth(text, len(text) + 1, 0, 1, 0, 1, 0, 0):
            raise RuntimeError("speech failed")
    elapsed = time.perf_counter() - start
    with wave.open(str(args.output), "wb") as audio:
        audio.setparams((1, 2, rate, 0, "NONE", "NONE"))
        audio.writeframes(pcm)
    result = measure(args.output, script, elapsed, args.repeats)
    result["peak_rss_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
