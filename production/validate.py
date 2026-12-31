"""Measure a finished local render against its plan, and the resources used to make it.

    python -m production.validate capabilities
    python -m production.validate output ROOT --plan plan.json --movie out.mp4 --media-kind camera
    python -m production.validate measure ROOT -- COMMAND ...

Reports state whether the footage was camera material. Synthetic results are never
evidence of production performance.
"""

from __future__ import annotations

import argparse
import array
import json
import math
import operator
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from production import worker
from production.render import asset, binary, fingerprints, require, timeline, verify

RATE = 8000
SPEECH = 300  # Absolute 16-bit sample level treated as audible.
SYNC_LIMIT_MS = 40
VMAF_FLOOR = 80
PSNR_MEAN_FLOOR = 37  # Stands in for VMAF where FFmpeg lacks it. Slightly stricter.
PSNR_FLOOR = 25  # A single misplaced high-motion frame falls below this.
CHROMA_FLOOR = 30  # Mean. Wrong or missing colour is invisible to VMAF and luma PSNR.
KINDS = ("camera", "synthetic")
HARDWARE = {
    "vaapi": ("h264_vaapi", "/dev/dri/renderD128"),
    "nvenc": ("h264_nvenc", "/dev/nvidia0"),
    "qsv": ("h264_qsv", "/dev/dri/renderD128"),
    "amf": ("h264_amf", "/dev/dri/renderD128"),
}


def evidence(kind: str) -> dict:
    require(kind in KINDS, "declare media kind as camera or synthetic")
    return {
        "media_kind": kind,
        "realistic_production_evidence": kind == "camera",
        "note": "Kind is declared by the operator and is not detected.",
    }


def has_vmaf() -> bool:
    """Ubuntu's FFmpeg is built without libvmaf."""
    listing = worker.run([binary("ffmpeg"), "-hide_banner", "-filters"], 20)
    return re.search(r"^ \S+ libvmaf ", listing, re.MULTILINE) is not None


def capabilities() -> dict:
    """Describe installed tools. Compiled support alone does not make hardware usable."""
    tool = binary("ffmpeg")
    listing = worker.run([tool, "-hide_banner", "-encoders"], 20)
    names = set(re.findall(r"^ [VAS][.A-Z]{5} (\S+)", listing, re.MULTILINE))
    hardware = {}
    for name, (encoder, device) in HARDWARE.items():
        compiled = encoder in names
        access = os.access(device, os.R_OK | os.W_OK)
        hardware[name] = {
            "compiled": compiled,
            "device_access": access,
            "usable": compiled and access,
        }
    wanted = ("libx264", "libx265", "libsvtav1", "libaom-av1", "aac", "mov_text")
    return {
        "path": tool,
        "version": worker.run([tool, "-version"], 20).splitlines()[0],
        "encoders": [name for name in wanted if name in names],
        "vmaf": has_vmaf(),
        "hardware": hardware,
        "note": "usable means compiled and permitted, a trial encode is still required",
    }


def decoder(movie: Path) -> list[str]:
    return [
        binary("ffmpeg"),
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-threads",
        str(worker.limits().threads),
        "-protocol_whitelist",
        "file",
        "-f",
        "wav" if movie.suffix.lower() == ".wav" else "mov",
        "-i",
        str(movie),
    ]


def samples(path: Path) -> array.array:
    output = worker.capture(
        [*decoder(path), "-map", "0:a:0", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"],
        600,
    )
    pcm = array.array("h", output)
    if sys.byteorder == "big":
        pcm.byteswap()
    return pcm


def best_lag(window, signal, position: int, reach: int):
    """Shift of window within signal around position by normalized correlation.

    Returns (samples, score). Positive means the signal is late. None for silence.
    """
    energy = sum(map(operator.mul, window, window))
    if energy < len(window) * SPEECH**2 / 9:
        return None
    best = None
    for lag in range(-reach, reach + 1):
        start = position + lag
        if start < 0 or start + len(window) > len(signal):
            continue
        part = signal[start : start + len(window)]
        other = sum(map(operator.mul, part, part))
        if not other:
            continue
        score = sum(map(operator.mul, window, part)) / math.sqrt(energy * other)
        if best is None or score > best[1]:
            best = (lag, score)
    return best


def sync(root: Path, plan: dict, movie: list | array.array) -> dict:
    """Compare decoded sound with the source narration at points across the timeline."""
    source = samples(asset(root, plan["narration"], (".wav",)))
    delay = plan.get("delay_ms", 0) * RATE // 1000
    size = RATE // 2
    points = []
    slots = min(24, max(1, len(source) // (size * 2)))
    for slot in range(slots):
        begin = slot * (len(source) - size) // max(1, slots - 1) if slots > 1 else 0
        found = best_lag(source[begin : begin + size], movie, begin + delay, RATE // 10)
        window = source[begin : begin + size]
        if not found and rms(window) > SPEECH:
            # Speech in the source, nothing usable in the movie.
            points.append({"at": round((begin + delay) / RATE, 3), "correlation": 0.0})
        elif found:
            points.append(
                {
                    "at": round((begin + delay) / RATE, 3),
                    "lag_ms": found[0] * 1000 / RATE,
                    "correlation": round(found[1], 4),
                }
            )
    lags = [point["lag_ms"] for point in points if "lag_ms" in point]
    return {
        "level": level(source, movie, delay),
        "points": points,
        "max_abs_lag_ms": max(map(abs, lags)) if lags else None,
        "drift_ms": lags[-1] - lags[0] if lags else None,
        "min_correlation": min((p["correlation"] for p in points), default=None),
    }


def rms(part) -> float:
    return math.sqrt(sum(map(operator.mul, part, part)) / len(part)) if len(part) else 0.0


def level(source, movie, delay: int) -> dict:
    """Find speech that became much quieter or louder anywhere in the timeline."""
    size, changed, loud = RATE // 2, 0, []
    for begin in range(0, len(source) - size + 1, size):
        before = rms(source[begin : begin + size])
        if before > SPEECH:
            after = rms(movie[begin + delay : begin + delay + size])
            change = 20 * math.log10(max(after, 1) / before)
            loud.append(change)
            changed += abs(change) > 10
    loud.sort()
    return {
        "median_change_db": round(loud[len(loud) // 2], 2) if loud else None,
        "changed_seconds": changed / 2,
        "speech_seconds": len(loud) / 2,
    }


def cues(text: str) -> list[tuple[float, float, str]]:
    found = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "").strip()):
        lines = block.splitlines()
        require(len(lines) >= 3 and " --> " in lines[1], "malformed SRT")
        times = []
        for stamp in lines[1].split(" --> "):
            hours, minutes, seconds, ms = map(int, re.split("[:,]", stamp))
            times.append(((hours * 60 + minutes) * 60 + seconds) + ms / 1000)
        found.append((times[0], times[1], "\n".join(lines[2:])))
    return found


def speech_coverage(pcm, rate: int, spans: list) -> dict:
    """Do captions cover audible sound? This cannot judge whether the words are right."""
    step = max(1, rate // 20)
    frames = [max(map(abs, pcm[i : i + step])) > SPEECH for i in range(0, len(pcm), step)]
    inside = [False] * len(frames)
    silent = 0
    for begin, end, *_ in spans:
        first, last = int(begin * rate / step), math.ceil(end * rate / step)
        silent += not any(frames[first:last])
        for index in range(first, min(last, len(frames))):
            inside[index] = True
    audible = sum(frames)
    outside = sum(loud and not covered for loud, covered in zip(frames, inside))
    return {
        "silent_cues": silent,
        "speech_outside_cues_pct": round(outside * 100 / audible, 2) if audible else 0.0,
    }


def subtitles(root: Path, plan: dict, movie: Path, pcm) -> dict:
    source = cues(asset(root, plan["subtitles"], (".srt",)).read_text(encoding="utf-8-sig"))
    output = cues(worker.run([*decoder(movie), "-map", "0:s:0", "-f", "srt", "pipe:1"], 120))
    wrong = abs(len(source) - len(output))
    shift = 0.0
    for left, right in zip(source, output):
        wrong += left[2].strip() != right[2].strip()
        shift = max(shift, abs(left[0] - right[0]), abs(left[1] - right[1]))
    return {
        "cues": len(source),
        "mismatched_cues": wrong,
        "max_time_shift_ms": round(shift * 1000, 3),
        **speech_coverage(pcm, RATE, source),
    }


def picture(root: Path, plan: dict, movie: Path) -> dict:
    """Rebuild the uncompressed planned timeline and compare every frame with the output."""
    inputs, filters, label, (_, _, fps, total) = timeline(root, plan)
    count = len(plan["clips"])
    scored = has_vmaf()
    with tempfile.TemporaryDirectory(prefix="quality-") as directory:
        folder = Path(directory)
        graph = [
            *filters,
            f"{label}format=yuv420p,split[r0][r1]",
            f"[{count}:v]fps={fps},settb=1/{fps},setpts=N,split[d0][d1]",
            f"[d0][r0]libvmaf=n_threads={worker.limits().threads}:n_subsample=5:"
            f"log_fmt=json:log_path={folder}/vmaf.json[a]"
            if scored
            else "[r0]nullsink;[d0]null[a]",
            f"[d1][r1]psnr=stats_file={folder}/psnr.txt[b]",
        ]
        worker.run(
            [binary("ffmpeg"), "-nostdin", "-v", "error", "-xerror"]
            + ["-filter_complex_threads", str(worker.limits().threads), *inputs]
            + ["-protocol_whitelist", "file", "-f", "mov", "-i", str(movie)]
            + ["-filter_complex", ";".join(graph), "-map", "[a]", "-map", "[b]", "-f", "null", "-"],
            worker.limits().timeout,
        )
        vmaf = {}
        if scored:
            data = json.loads((folder / "vmaf.json").read_text(encoding="utf8"))
            vmaf = data["pooled_metrics"]["vmaf"]
        found = re.findall(
            r"psnr_y:(\S+) psnr_u:(\S+) psnr_v:(\S+)", (folder / "psnr.txt").read_text()
        )
    values, *chroma = [[min(100.0, float(row[i])) for row in found] for i in range(3)]
    require(len(values) == total, "compared frame count differs from plan")
    low = min(range(len(values)), key=values.__getitem__)
    return {
        "frames_compared": len(values),
        "vmaf_mean": round(vmaf["mean"], 2) if scored else None,
        "vmaf_min": round(vmaf["min"], 2) if scored else None,
        "vmaf_sampling": "every fifth frame"
        if scored
        else "not measured, this FFmpeg lacks libvmaf",
        "psnr_y_mean": round(sum(values) / len(values), 2),
        "psnr_y_min": round(values[low], 2),
        "psnr_y_min_frame": low,
        "psnr_chroma_mean": round(min(sum(c) / len(c) for c in chroma), 2),
    }


def assess(root: Path, plan: dict, name: str, kind: str, quality=True) -> dict:
    """Independent checks of one output. Never edits the workspace."""
    label = evidence(kind)
    root = Path(root).absolute()
    movie = asset(root, name, (".mp4",))
    before = worker.checksum(movie), fingerprints(root, plan)
    spec = timeline(root, plan)[3]
    failures = []
    report: dict = {"evidence": label, "sha256": before[0], "bytes": movie.stat().st_size}
    report["bitrate_kbps"] = round(movie.stat().st_size * 8 / 1000 / (spec[3] / spec[2]))
    report["probe"] = verify(movie, spec, "subtitles" in plan)
    pcm = samples(movie)
    report["sync"] = sync(root, plan, pcm)
    lag, score = report["sync"]["max_abs_lag_ms"], report["sync"]["min_correlation"]
    if lag is None or lag > SYNC_LIMIT_MS or score < 0.8:
        failures.append("audio_sync")
    loudness = report["sync"]["level"]
    if loudness["changed_seconds"] or abs(loudness["median_change_db"] or 0) > 3:
        failures.append("audio_level")
    if "subtitles" in plan:
        report["subtitles"] = subtitles(root, plan, movie, pcm)
        if report["subtitles"]["mismatched_cues"] or report["subtitles"]["max_time_shift_ms"] > 2:
            failures.append("subtitles")
    if quality:
        report["quality"] = picture(root, plan, movie)
        vmaf = report["quality"]["vmaf_mean"]
        soft = report["quality"]["psnr_y_mean"] < PSNR_MEAN_FLOOR
        if (
            (soft if vmaf is None else vmaf < VMAF_FLOOR)
            or report["quality"]["psnr_y_min"] < PSNR_FLOOR
            or report["quality"]["psnr_chroma_mean"] < CHROMA_FLOOR
        ):
            failures.append("picture")
    require((worker.checksum(movie), fingerprints(root, plan)) == before, "files changed")
    report["failures"] = failures
    return report


def _tree(pid: int) -> list[int]:
    """The process and its living descendants, from /proc."""
    parents: dict[int, list[int]] = {}
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                stat = Path("/proc", entry, "stat").read_text(encoding="utf8", errors="replace")
            except OSError:
                continue
            parents.setdefault(int(stat.rsplit(")", 1)[1].split()[1]), []).append(int(entry))
    found, queue = [], [pid]
    while queue:
        current = queue.pop()
        found.append(current)
        queue.extend(parents.get(current, []))
    return found


def _rss(pid: int) -> int:
    try:
        text = Path("/proc", str(pid), "statm").read_text(encoding="ascii")
        return int(text.split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, IndexError):
        return 0


def _allocated(root: Path) -> int:
    """Allocated bytes, counting each hard-linked file once."""
    seen = {}
    for folder, _, names in os.walk(root):
        for name in names:
            try:
                info = os.lstat(os.path.join(folder, name))
            except OSError:
                continue
            seen[info.st_dev, info.st_ino] = info.st_blocks * 512
    return sum(seen.values())


def monitor(command: list[str], root: Path, interval: float = 0.2) -> dict:
    """Run a command, sampling memory across its whole process tree and workspace disk use."""
    baseline = _allocated(root)
    free = shutil.disk_usage(root).free
    peak = disk = processes = count = 0
    lowest = free
    before = os.times()
    start = time.monotonic()
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL) as proc:
        while True:
            tree = _tree(proc.pid)
            peak = max(peak, sum(map(_rss, tree)))
            processes = max(processes, len(tree))
            disk = max(disk, _allocated(root) - baseline)
            lowest = min(lowest, shutil.disk_usage(root).free)
            count += 1
            try:
                proc.wait(interval)
                break
            except subprocess.TimeoutExpired:
                continue
    wall = time.monotonic() - start
    after = os.times()
    cpu = after[2] + after[3] - before[2] - before[3]
    return {
        "exit": proc.returncode,
        "wall_seconds": round(wall, 2),
        "cpu_seconds": round(cpu, 2),
        "cpu_percent_of_one": round(cpu * 100 / wall),
        "peak_tree_rss_mib": round(peak / 1048576, 1),
        "peak_processes": processes,
        "peak_workspace_growth_mib": round(disk / 1048576, 1),
        "final_workspace_growth_mib": round((_allocated(root) - baseline) / 1048576, 1),
        "lowest_free_gib": round(lowest / 1024**3, 1),
        "samples": count,
        "note": "Sampled peaks may miss short spikes. RSS counts shared pages once per process.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("capabilities")
    output = actions.add_parser("output")
    output.add_argument("root", type=Path)
    output.add_argument("--plan", required=True, help="plan JSON inside the workspace")
    output.add_argument("--movie", required=True)
    output.add_argument("--media-kind", required=True, choices=KINDS)
    output.add_argument("--skip-quality", action="store_true")
    output.add_argument("--threads", type=int, default=2, choices=range(1, 13))
    measure = actions.add_parser("measure")
    measure.add_argument("root", type=Path)
    measure.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.action == "capabilities":
        report = capabilities()
    elif args.action == "output":
        # Address space, not resident memory, grows with threads and open inputs.
        worker.unsupervised.set(
            worker.Limits(cpus=args.threads, threads=args.threads, memory_mb=16384)
        )
        root = args.root.absolute()
        plan = json.loads(asset(root, args.plan, (".json",)).read_text(encoding="utf8"))
        report = assess(root, plan, args.movie, args.media_kind, not args.skip_quality)
    else:
        command = args.command[1:] if args.command[:1] == ["--"] else args.command
        require(command and args.root.is_dir(), "provide a workspace and a command after --")
        report = monitor(command, args.root)
    print(json.dumps(report, indent=2))
    return 1 if report.get("failures") or report.get("exit") else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"validation error: {error}")
