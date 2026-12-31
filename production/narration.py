"""Measure a narration WAV from any engine against the script it should speak.

    python -m production.narration voice.wav --script templates/narration/standard.txt --elapsed 4.2

Measures timing and level only. Naturalness and correct words need a listener.
"""

from __future__ import annotations

import argparse
import array
import json
import math
import sys
import wave
from pathlib import Path

SILENCE = 200
WINDOW = 0.02


def decibels(value: float) -> float:
    return 20 * math.log10(value / 32768)


def loudness(samples) -> float:
    return math.sqrt(sum(value * value for value in samples) / len(samples))


def measure(path: Path, script: str, elapsed: float | None = None, repeats: int = 1) -> dict:
    """Repeats means the script was read that many times without a restart."""
    if repeats < 1 or (elapsed is not None and not 0 < elapsed < math.inf):
        raise ValueError("repeats and elapsed must be positive")
    with wave.open(str(path), "rb") as audio:
        if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
            raise ValueError("expected mono 16-bit WAV")
        rate = audio.getframerate()
        pcm = array.array("h", audio.readframes(audio.getnframes()))
    if sys.byteorder == "big":
        pcm.byteswap()
    step = max(1, int(rate * WINDOW))
    blocks = [pcm[i : i + step] for i in range(0, len(pcm), step)]
    loud = [max(map(abs, block)) > SILENCE for block in blocks]
    if not any(loud):
        raise ValueError("no audible speech")
    first, last = loud.index(True), len(loud) - 1 - loud[::-1].index(True)
    pause = longest = 0
    for heard in loud[first : last + 1]:
        pause = 0 if heard else pause + 1
        longest = max(longest, pause)

    def level(part) -> float:
        spoken = [value for block, heard in part if heard for value in block]
        return decibels(loudness(spoken)) if spoken else -math.inf

    pairs = list(zip(blocks, loud))[first : last + 1]
    share = max(1, len(pairs) // max(repeats, 5 if repeats == 1 else repeats))
    drift = level(pairs[-share:]) - level(pairs[:share])
    words = len(script.split()) * repeats
    seconds = len(pcm) / rate
    spoken = (last + 1 - first) * step / rate
    peak = max(map(abs, pcm))
    return {
        "seconds": round(seconds, 2),
        "sample_rate": rate,
        "words": words,
        "words_per_minute": round(words * 60 / spoken, 1),
        "real_time_factor": round(elapsed / seconds, 4) if elapsed else None,
        "peak_dbfs": round(decibels(peak), 1),
        "speech_level_dbfs": round(level(pairs), 1),
        "clipped_samples": sum(abs(value) >= 32767 for value in pcm),
        "leading_silence_seconds": round(first * step / rate, 2),
        "longest_pause_seconds": round(longest * step / rate, 2),
        "level_drift_db": round(drift, 2) if math.isfinite(drift) else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("wav", type=Path)
    parser.add_argument("--script", type=Path, required=True)
    parser.add_argument("--elapsed", type=float, help="synthesis wall time in seconds")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    script = args.script.read_text(encoding="utf8")
    print(json.dumps(measure(args.wav, script, args.elapsed, args.repeats), indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, EOFError, wave.Error) as error:
        sys.exit(f"narration error: {error}")
