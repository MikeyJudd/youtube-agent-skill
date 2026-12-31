"""Offline fixture driver. Always creates a fresh synthetic ledger and stops at review."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from sample_media import LINES, build


def demo(root: Path, vertical: bool):
    root = root.absolute()
    if root.parent.is_symlink() or ".." in root.parts or any(p.is_symlink() for p in root.parents):
        raise ValueError("unsafe directory")
    root.mkdir(mode=0o700)
    plan = build(root, vertical)
    files = [root / name for name in ("opening.png", "orbit.mp4", "voice.wav", "captions.srt")]

    def hashes():
        return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}

    before = hashes()

    def call(*args, fail=False):
        result = subprocess.run(
            [sys.executable, "-m", "production", "--root", str(root), *args],
            text=True,
            capture_output=True,
            timeout=90,
        )
        if not fail:
            print(result.stderr, end="", file=sys.stderr)
        if result.returncode != int(fail):
            raise RuntimeError(result.stdout or result.stderr)
        return json.loads(result.stdout) if result.stdout else None

    def step(kind, action="advance", fail=False, **payload):
        path = root / f"{kind}-{action}.json"
        if action == "advance":
            path.write_text(json.dumps(payload, indent=2), encoding="utf8")
        return call(
            action,
            "1",
            "--step",
            kind,
            "--revision",
            "1",
            "--actor",
            "synthetic-fixture",
            "--file",
            str(path),
            fail=fail,
        )

    call("init", "--file", "templates/channel.json")
    call("add", "--topic", "SIMULATION ONLY - Two worlds")
    call("create", "1")
    step("topic", "approve")
    step(
        "research",
        source="sample_media.py",
        edition="fixture",
        lines="scene()",
        brief="Animated 2:1 ratio",
    )
    step("script", author="test writer", text=" ".join(LINES))
    step("verification", reviewer="simulated reviewer", evidence="synthetic", supported=True)
    step("script_approval", "approve")
    step("packaging", title="Two worlds", description="Simulated orbits", thumbnail="Two to one")
    step(
        "media",
        assets=json.dumps(before),
        rights="Original procedural fixture and synthetic narration",
        cleared=True,
        plan=plan,
        provenance={
            name: dict(
                source="sample_media.py",
                creator="fixture",
                license="local test",
                usage="offline validation",
                commercial=False,
                attribution="none required",
                ai_generated=False,
                voice_rights="generic synthetic test" if name.endswith(".wav") else "no voice",
                acquired="2026-01-01",
                reviewer="synthetic-fixture",
                verified=True,
                approved=True,
                sha256=value,
            )
            for name, value in before.items()
        },
    )
    step("render", filename="orbit.mp4", fail=True)
    step("render", "retry")
    step("render", filename="review.mp4")
    step("final_review", "approve", fail=True)
    report = call("inspect", "1")[0]
    if report["stage"] != "render" or report["next"] != "final_review" or before != hashes():
        raise RuntimeError("review gate or asset preservation failed")
    return report["events"][-1]["payload"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--vertical", action="store_true")
    args = parser.parse_args()
    print(json.dumps(demo(args.directory, args.vertical), indent=2))
