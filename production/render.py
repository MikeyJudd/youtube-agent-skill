"""Local MP4 assembly. Only trusted binary installations and authorized local files."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

from production import worker
from production.worker import RenderError


def require(ok, message: str) -> None:
    if not ok:
        raise RenderError(message)


def binary(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RenderError("missing native FFmpeg or FFprobe")
    resolved = Path(path).resolve()
    # Reject downloader shims. This adapter is for local Linux binaries.
    with resolved.open("rb") as stream:
        require(stream.read(4) == b"\x7fELF", "use a native Linux media executable")
    return str(resolved)


def asset(root: Path, name: str, extensions: tuple[str, ...]) -> Path:
    require(
        isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,150}", name),
        "use a simple local asset name",
    )
    path = root / name
    require(path.suffix.lower() in extensions and not path.is_symlink(), "unsupported asset")
    require(path.is_file() and 0 < path.stat().st_size <= 16 * 1024**3, "missing or invalid asset")
    return path


def fingerprints(root: Path, plan: dict) -> dict[str, str]:
    """Bind the rights attestation to the actual assets in this revision."""
    clips = plan.get("clips")
    if not isinstance(clips, list) or not 1 <= len(clips) <= 64:
        raise ValueError("expected clips")
    paths = {asset(root, plan.get("narration", ""), (".wav",))}
    for clip in clips:
        if not isinstance(clip, dict):
            raise ValueError("expected clip")
        paths.add(asset(root, clip.get("file", ""), (".png", ".jpg", ".mp4")))
    if "subtitles" in plan:
        paths.add(asset(root, plan["subtitles"], (".srt",)))
    hashes = {}
    for path in sorted(paths):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1048576), b""):
                digest.update(chunk)
        hashes[path.name] = digest.hexdigest()
    return hashes


def execute(args: list[str], timeout: int = 60) -> str:
    return worker.run(args, timeout)


def probe(path: Path, demux: str = "mov") -> dict:
    return json.loads(
        execute(
            [
                binary("ffprobe"),
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-f",
                demux,
                "-show_entries",
                "stream=codec_type,codec_name,width,height,avg_frame_rate,start_time,duration,nb_frames,sample_rate:format=duration",
                "-of",
                "json",
                str(path),
            ]
        )
    )


def verify(path: Path, expected: tuple[int, int, int, int] | None = None, captions=False) -> dict:
    """Check metadata and decode the full timeline before exposing a file."""
    info = probe(path)
    streams = info["streams"]
    video = [s for s in streams if s["codec_type"] == "video"]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    require(len(video) == len(audio) == 1, "need one video and one audio stream")
    v, a = video[0], audio[0]
    require(v["codec_name"] == "h264" and a["codec_name"] == "aac", "expected H.264 and AAC")
    rate = Fraction(v["avg_frame_rate"])
    require(rate > 0 and float(v["duration"]) > 0, "empty timeline")
    require(
        abs(float(v["duration"]) - float(a["duration"])) < 0.08
        and abs(float(v["start_time"]) - float(a["start_time"])) < 0.05,
        "audio sync check failed",
    )
    if expected:
        w, h, fps, frames = expected
        require(
            (v["width"], v["height"], rate) == (w, h, fps) and int(v["nb_frames"]) == frames,
            "unexpected geometry, frame rate or frame count",
        )
        require(abs(float(info["format"]["duration"]) - frames / fps) < 0.08, "duration mismatch")
    if captions:
        require(any(s["codec_name"] == "mov_text" for s in streams), "missing subtitles")
    execute(
        [
            binary("ffmpeg"),
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-threads",
            str(worker.limits().threads),
            "-f",
            "mov",
            "-i",
            str(path),
            "-map",
            "0:v",
            "-map",
            "0:a",
            "-f",
            "null",
            "-",
        ],
        3600,
    )
    return info


def encode(args: list[str], folder: Path, frames: int) -> None:
    """Poll FFmpeg's machine progress without parsing input-dependent diagnostics."""

    progress = folder / "progress"
    command = [
        binary("ffmpeg"),
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-n",
        "-filter_complex_threads",
        str(worker.limits().threads),
        "-progress",
        str(progress),
        *args,
    ]
    worker.run(command, worker.limits().timeout, progress, frames)


def timeline(root: Path, plan: dict) -> tuple[list[str], list[str], str, tuple[int, int, int, int]]:
    """Validate a plan and build its video graph. Returns inputs, filters, label and geometry."""
    require(
        isinstance(plan, dict)
        and set(plan)
        <= {
            "width",
            "height",
            "fps",
            "clips",
            "transition",
            "overlap",
            "narration",
            "subtitles",
            "delay_ms",
        },
        "invalid render plan",
    )
    width, height, fps = (plan.get(key, 0) for key in ("width", "height", "fps"))
    require(
        all(type(x) is int for x in (width, height, fps))
        and 1 <= fps <= 60
        and 144 <= min(width, height)
        and max(width, height) <= 3840
        and not (width % 2 or height % 2)
        and max(width, height) * 9 == min(width, height) * 16,
        "expected even 16:9 or 9:16 dimensions and 1..60 fps",
    )
    transition = plan.get("transition", "cut")
    require(
        transition in ("cut", "fade", "wipeleft", "slideright", "dissolve"), "unknown transition"
    )
    overlap = plan.get("overlap", 0)
    require(
        type(overlap) is int
        and 0 <= overlap <= fps * 5
        and (overlap == 0) == (transition == "cut"),
        "invalid transition frame count",
    )
    clips = plan.get("clips", [])
    require(isinstance(clips, list) and 1 <= len(clips) <= 64, "expected 1..64 clips")
    inputs: list[str] = []
    filters: list[str] = []
    total = 0
    label = ""
    for index, clip in enumerate(clips):
        require(
            isinstance(clip, dict) and set(clip) == {"file", "frames"}, "expected file and frames"
        )
        frames = clip["frames"]
        require(type(frames) is int and 2 * overlap < frames <= fps * 3600, "invalid clip length")
        path = asset(root, clip["file"], (".png", ".jpg", ".mp4"))
        inputs += ["-protocol_whitelist", "file", "-threads", str(worker.limits().threads)]
        if path.suffix.lower() == ".mp4":
            inputs += ["-f", "mov"]
        else:
            inputs += [
                "-f",
                "image2",
                "-c:v",
                "png" if path.suffix.lower() == ".png" else "mjpeg",
                "-pattern_type",
                "none",
                "-loop",
                "1",
                "-framerate",
                str(fps),
            ]
        inputs += ["-i", str(path)]
        filters.append(
            f"[{index}:v]fps={fps},scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv444p,"
            f"trim=end_frame={frames},settb=1/{fps},setpts=N[v{index}]"
        )
        if index:
            merge = (
                "concat=n=2:v=1:a=0"
                if not overlap
                else (
                    f"xfade=transition={transition}:duration={overlap / fps}:offset={(total - overlap) / fps}"
                )
            )
            filters.append(f"{label}[v{index}]{merge}[mix{index}]")
            label = f"[mix{index}]"
            total -= overlap
        else:
            label = "[v0]"
        total += frames
    # FFmpeg 6 xfade can emit an extra terminal frame on chained overlaps.
    # Cap only excess frames. A short input must still fail verification.
    if overlap and len(clips) > 2:
        filters.append(f"{label}fps={fps},trim=end_frame={total}[timeline]")
        label = "[timeline]"
    require(total <= fps * 3600, "timeline over one hour")
    return inputs, filters, label, (width, height, fps, total)


def render(root: Path, name: str, plan: dict) -> dict:
    root = root.absolute()
    require(
        root.is_dir() and not any(p.is_symlink() for p in (root, *root.parents)), "unsafe workspace"
    )
    require(
        isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,100}\.mp4", name),
        "expected new MP4 basename",
    )
    destination = root / name
    job = worker.current.get()

    inputs, filters, label, spec = timeline(root, plan)
    clips, fps, total = plan["clips"], spec[2], spec[3]
    duration = total / fps
    narration = asset(root, plan.get("narration", ""), (".wav",))
    delay = plan.get("delay_ms", 0)
    require(
        type(delay) is int
        and delay >= 0
        and float(probe(narration, "wav")["format"]["duration"]) + delay / 1000 <= duration + 0.001,
        "narration would be truncated",
    )
    inputs += ["-protocol_whitelist", "file", "-f", "wav", "-i", str(narration)]
    filters.append(
        f"[{len(clips)}:a]aresample=48000,adelay={delay}:all=1,apad,atrim=duration={duration}[voice]"
    )
    maps = ["-map", label, "-map", "[voice]"]
    if "subtitles" in plan:
        subs = asset(root, plan["subtitles"], (".srt",))
        require(subs.stat().st_size <= 1048576, "subtitle file too large")
        validate_srt(subs.read_text(encoding="utf-8-sig"), duration)
        inputs += ["-protocol_whitelist", "file", "-f", "srt", "-i", str(subs)]
        maps += ["-map", f"{len(clips) + 1}:s", "-c:s", "mov_text", "-disposition:s:0", "default"]
    sources = fingerprints(root, plan) if job else {}
    key = hashlib.sha256(json.dumps([plan, sources], sort_keys=True).encode()).hexdigest()
    if job and job.recover(destination, key):
        return verify(destination, spec, "subtitles" in plan)
    require(not destination.exists() and not destination.is_symlink(), "output already exists")
    with tempfile.TemporaryDirectory(dir=job.folder if job else root, prefix="work-") as directory:
        temp = Path(directory) / "review.mp4"
        print("Encoding 0%", file=sys.stderr)
        encode(
            [
                *inputs,
                "-filter_complex",
                ";".join(filters),
                *maps,
                "-map_metadata",
                "-1",
                "-c:v",
                "libx264",
                "-threads",
                str(worker.limits().threads),
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "18",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                str(temp),
            ],
            temp.parent,
            total,
        )
        info = verify(temp, spec, "subtitles" in plan)
        if job:
            require(fingerprints(root, plan) == sources, "media changed during render")
            job.publish(temp, destination, key)
        else:
            os.link(temp, destination)
    print("Validated 100%", file=sys.stderr)
    return info


def validate_srt(text: str, duration: float) -> None:
    previous = 0
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.splitlines()
        require(len(lines) >= 3 and lines[0].isdigit(), "malformed SRT")
        times = lines[1].split(" --> ")
        require(len(times) == 2, "invalid cue")
        values = []
        for stamp in times:
            require(re.fullmatch(r"\d\d:[0-5]\d:[0-5]\d,\d{3}", stamp), "invalid subtitle time")
            h, m, s, ms = map(int, re.split("[:,]", stamp))
            values.append(((h * 60 + m) * 60 + s) * 1000 + ms)
        require(
            previous <= values[0] < values[1] <= duration * 1000, "caption overlap or out of bounds"
        )
        previous = values[1]
