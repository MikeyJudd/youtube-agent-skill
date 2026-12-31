"""Print an offline assembly plan for one local video and one narration track."""

import argparse
import json
import shutil
from pathlib import Path


def plan(video: Path, narration: Path, output: Path, vertical=False):
    for path in (video, narration, output):
        if path.name != str(path) or path.is_symlink() or path.name.startswith("-"):
            raise ValueError("use direct local filenames")
    if not video.is_file() or not narration.is_file() or output.exists():
        raise ValueError("need two regular inputs and an unused output")
    if video.suffix != ".mp4" or narration.suffix != ".wav" or output.suffix != ".mp4":
        raise ValueError("expected MP4, WAV, MP4")
    command = ["ffmpeg", "-nostdin", "-n"]
    for path in (video, narration):
        command.extend(["-protocol_whitelist", "file", "-i", str(path.resolve())])
    command.extend(["-map", "0:v:0", "-map", "1:a:0"])
    if vertical:
        command.extend(
            [
                "-vf",
                "scale=1080:1920:force_original_aspect_ratio=decrease,"
                "pad=1080:1920:(ow-iw)/2:(oh-ih)/2",
            ]
        )
    command.extend(["-c:v", "libx264", "-c:a", "aac", "-shortest", str(output.resolve())])
    return {
        "executed": False,
        "ffmpeg_available": bool(shutil.which("ffmpeg")),
        "review": "Verify rights, framing and shorter track truncation.",
        "argv": command,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("video", "narration", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--vertical", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(plan(**vars(args)), indent=2))
    except (OSError, ValueError) as error:
        parser.error(str(error))
