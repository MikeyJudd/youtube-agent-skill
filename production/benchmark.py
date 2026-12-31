"""Check the local long_form fixture, comparing decoded tracks to known markers."""

import array
import json
import re
import sys
from pathlib import Path

from production import worker
from production.render import asset, binary, fingerprints, require, verify


def check(root: Path):
    plan = json.loads(asset(root, "plan.json", (".json",)).read_text(encoding="utf8"))
    media = json.loads(asset(root, "media.json", (".json",)).read_text(encoding="utf8"))
    hashes = fingerprints(root, plan)
    require(hashes == {k: v["sha256"] for k, v in media["provenance"].items()}, "source changed")
    movie = asset(root, "study.mp4", (".mp4",))
    info = verify(movie, (1920, 1080, 24, 11520), True)
    decoder = [
        binary("ffmpeg"),
        "-v",
        "error",
        "-nostdin",
        "-xerror",
        "-threads",
        "2",
        "-protocol_whitelist",
        "file",
        "-f",
        "mov",
        "-i",
        str(movie),
    ]
    captions = worker.run([*decoder, "-map", "0:s:0", "-f", "srt", "pipe:1"], 60)
    source = (root / "clock.srt").read_text(encoding="utf8")
    require(source.strip() == captions.strip(), "subtitle timing or text mismatch")
    require(len(re.findall("-->", captions)) == 32, "missing cues")
    # Resample to 8 kHz. Detect first audible sample above a low threshold per cue.
    pcm = array.array(
        "h",
        worker.capture(
            [*decoder, "-map", "0:a:0", "-ar", "8000", "-ac", "1", "-f", "s16le", "pipe:1"], 120
        ),
    )
    offsets = []
    for start in range(1, 480, 15):
        window = pcm[start * 8000 - 2000 : start * 8000 + 4000]
        onset = next((i for i, v in enumerate(window) if abs(v) > 300), None)
        if onset is None:
            raise ValueError("missing voice marker")
        offsets.append((onset - 2000) / 8)
    # Top left patch changes between navy and plum. Check the actual blend, not just metadata.
    pixels = worker.capture(
        [
            *decoder,
            "-map",
            "0:v:0",
            "-vf",
            "fps=4,crop=16:16:0:0,scale=1:1",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        300,
    )
    transitions = []
    for second in range(60, 480, 60):
        left, middle, right = [pixels[(second * 4 + i) * 3] for i in (-1, 2, 5)]
        require(min(left, right) + 2 < middle < max(left, right) - 2, "missing crossfade")
        transitions.append([left, middle, right])
    require(max(map(abs, offsets)) < 250, "voice onset outside tolerance")
    return dict(
        probe=info,
        sha256=worker.checksum(movie),
        bytes=movie.stat().st_size,
        subtitle_matches=32,
        onset_ms=offsets,
        transition_red_samples=transitions,
    )


if __name__ == "__main__":
    folder = Path(sys.argv[1]).absolute()
    with worker.supervise(folder, "check"):
        print(json.dumps(check(folder), indent=2))
