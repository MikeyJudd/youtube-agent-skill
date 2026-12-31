"""Turn an approved script into narration, captions and a draft rights record, offline.

    python -m production.speak script.txt voice.wav

The engine runs in its own environment with the worker limits. Model files must match the
checksums in the voice file. Listen to the result before using it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import textwrap
from datetime import date
from pathlib import Path

from production import narration, worker
from production.worker import RenderError, checksum

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_VOICE = ROOT / "templates/narration/kokoro-male.json"
ENGINES = {"kokoro": {"model", "voices"}, "piper": {"model", "config"}}
SHORTEST, LONGEST = 40, 280  # Very short or long inputs sound worse in neural voices.
SENTENCE_PAUSE, PARAGRAPH_PAUSE = 0.3, 0.7
LINE = 42
ABBREVIATIONS = r"(?:Dr|Mr|Mrs|Ms|Prof|St|vs|etc|No|Jr|Sr|[ap]\.m|e\.g|i\.e|U\.S)"


def require(ok, message: str) -> None:
    if not ok:
        raise RenderError(message)


def segments(text: str, shortest: int = SHORTEST) -> list[dict]:
    """Split into sentence groups with the silence that follows each."""
    found: list[dict] = []
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        group: list[str] = []
        for sentence in sentences(" ".join(paragraph.split())):
            if group and len(group[-1]) < shortest:
                group[-1] += " " + sentence
            else:
                group.append(sentence)
        if len(group) > 1 and len(group[-1]) < shortest:
            last = group.pop()
            group[-1] += " " + last
        pieces = [piece for part in group for piece in divide(part)]
        found += [{"text": piece, "pause": SENTENCE_PAUSE} for piece in pieces]
        if pieces:
            found[-1]["pause"] = PARAGRAPH_PAUSE
    require(found, "empty script")
    found[-1]["pause"] = 0
    return found


def sentences(text: str) -> list[str]:
    result, start = [], 0
    for match in re.finditer(r"[.!?][\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])", text):
        if not re.search(rf"\b{ABBREVIATIONS}\.$", text[start : match.start() + 1]):
            result.append(text[start : match.end()].strip())
            start = match.end()
    return [*result, text[start:]] if text[start:] else result


def divide(text: str) -> list[str]:
    """Break an overlong sentence after a clause if possible, otherwise between words."""
    result = []
    while len(text) > LONGEST:
        window = text[:LONGEST]
        cut = max(window.rfind(mark) + 1 for mark in (", ", "; ", ": "))
        cut = cut if cut > LONGEST // 3 else window.rfind(" ")
        cut = cut if cut > 0 else LONGEST
        result.append(text[:cut].strip())
        text = text[cut:].strip()
    return [*result, text] if text else result


def stamp(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def captions(parts: list[dict], marks: list) -> str:
    """Two-line cues. Segment times are exact, cues inside one are shared out by length."""
    blocks: list[str] = []
    for part, (begin, end) in zip(parts, marks):
        lines = textwrap.wrap(part["text"], LINE, break_on_hyphens=False)
        cues = [lines[i : i + 2] for i in range(0, len(lines), 2)]
        size = sum(len(" ".join(cue)) for cue in cues)
        done = 0
        for cue in cues:
            first = begin + (end - begin) * done / size
            done += len(" ".join(cue))
            last = begin + (end - begin) * done / size
            text = "\n".join(cue)
            blocks.append(f"{len(blocks) + 1}\n{stamp(first)} --> {stamp(last)}\n{text}\n")
    return "\n".join(blocks)


def load(path: Path) -> dict:
    """Read a voice file. Relative paths start at the voice file, or @ for the checkout."""
    data = json.loads(path.read_text(encoding="utf8"))
    needed = {"engine", "python", "files", "voice", "license", "terms"}
    require(isinstance(data, dict) and needed <= set(data) <= needed | {"speed"}, "voice fields")
    require(data["engine"] in ENGINES, "unknown engine")
    require(all(isinstance(data[k], str) and data[k].strip() for k in needed - {"files"}), "text")
    speed = data.setdefault("speed", 1.0)
    require(type(speed) in (int, float) and 0.5 <= speed <= 2, "speed outside 0.5 to 2")

    def locate(name: str) -> Path:
        return ROOT / name[2:] if name.startswith("@/") else path.absolute().parent / name

    files = data["files"]
    require(isinstance(files, dict) and files, "missing model files")
    require(set(files) == ENGINES[data["engine"]], "wrong model files")
    data["checksums"] = {}
    for name, item in files.items():
        target = locate(item["path"])
        require(target.is_file(), f"missing {name} file")
        require(checksum(target) == item["sha256"], f"{name} checksum differs")
        data["checksums"][name] = item["sha256"]
        files[name] = str(target)
    data["python"] = str(locate(data["python"]))
    require(os.access(data["python"], os.X_OK), "missing narration interpreter")
    return data


def record(voice: dict, digest: str) -> dict:
    """A rights draft. A person must verify it, so every approval starts as false."""
    return {
        "version": 2,
        "origin": "ai_generated",
        "source": f"{voice['engine']} model {voice['checksums']['model']}",
        "creator": "production.speak",
        "license": voice["license"],
        "usage": "narration, review before publishing",
        "commercial": False,
        "attribution": f"Synthetic voice {voice['voice']}",
        "attribution_required": False,
        "ai_generated": True,
        "voice_rights": f"synthetic voice {voice['voice']}, {voice['license']}",
        "acquired": date.today().isoformat(),
        "expires": "perpetual",
        "restrictions": [],
        "evidence": [],
        "components": [],
        "generator": {
            "tool": voice["engine"],
            "model": voice["checksums"]["model"],
            "terms": voice["terms"],
        },
        "reviewer": "awaiting reviewer",
        "verified": False,
        "approved": False,
        "sha256": digest,
    }


def speak(script: Path, output: Path, config: Path) -> dict:
    output = output.absolute()
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,140}\.wav", output.name), "WAV name")
    targets = [output, output.with_suffix(".srt"), output.with_suffix(".rights.json")]
    require(not any(os.path.lexists(path) for path in targets), "output already exists")
    require(script.stat().st_size <= 1048576, "script over 1 MiB")
    text = script.read_text(encoding="utf-8-sig")
    parts = segments(text)
    voice = load(config)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="speech-") as folder:
        made = [Path(folder) / path.name for path in targets]
        request = {key: voice[key] for key in ("engine", "files", "voice", "speed")}
        request.update(threads=worker.limits().threads, segments=parts, output=str(made[0]))
        request["result"] = str(Path(folder) / "result")
        (Path(folder) / "request").write_text(json.dumps(request), encoding="utf8")
        helper = Path(__file__).with_name("_speak.py")
        worker.run(
            [voice["python"], "-I", str(helper), str(Path(folder) / "request")],
            worker.limits().timeout,
        )
        result = json.loads(Path(request["result"]).read_text(encoding="utf8"))
        require(len(result["marks"]) == len(parts), "engine skipped segments")
        elapsed = result.get("speak_seconds")
        measured = narration.measure(made[0], text, elapsed)
        made[1].write_text(captions(parts, result["marks"]), encoding="utf8")
        digest = checksum(made[0])
        draft = {output.name: record(voice, digest)}
        made[2].write_text(json.dumps(draft, indent=2), encoding="utf8")
        for source, target in zip(made, targets):
            os.link(source, target)
    return {
        "files": [path.name for path in targets],
        "sha256": digest,
        "segments": len(parts),
        "load_seconds": result.get("load_seconds"),
        "measurements": measured,
        "note": "Listen to all of it. The rights record needs a human reviewer.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("script", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--voice", type=Path, default=DEFAULT_VOICE, help="voice JSON file")
    args = parser.parse_args()
    print(json.dumps(speak(args.script, args.output, args.voice), indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(f"speech error: {error}")
