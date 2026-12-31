"""Eight one-minute visual counting exercises with known transition and audio markers."""

import ctypes
import json
import math
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path

import espeakng_loader  # type: ignore[import-untyped]
from PIL import Image, ImageDraw, ImageFont


def stamp(ms):
    return f"00:{ms // 60000:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def build(root: Path, fps: int = 24):
    encoder = shutil.which("ffmpeg")
    if not encoder:
        raise RuntimeError("ffmpeg required")
    root.mkdir(mode=0o700)
    lib = espeakng_loader.load_library()
    rate = lib.espeak_Initialize(2, 0, espeakng_loader.get_data_path().encode(), 0)
    if rate <= 0 or lib.espeak_SetVoiceByName(b"en-us"):
        raise RuntimeError("fixture voice unavailable")
    samples = bytearray()

    @ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
    def receive(ptr, count, events):
        if ptr:
            samples.extend(ctypes.string_at(ptr, count * 2))
        return 0

    lib.espeak_SetSynthCallback(receive)
    lib.espeak_Synth.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    captions: list[str] = []
    clips = []
    fonts = {n: ImageFont.load_default(size=n) for n in [13, 16, 21, 32, 51]}
    for i in range(8):
        laps = i + 1
        seconds = 60 / laps
        lines = [
            f"Study {laps}. Follow the bright point around the dial.",
            f"The dial makes {laps} full {'turn' if laps == 1 else 'turns'} in one minute.",
            f"At thirty seconds, the point passed the {'bottom' if laps % 2 else 'top'} of the dial.",
            f"One lap takes about {seconds:.1f} seconds. Watch where the point finishes.",
        ]
        for n, line in enumerate(lines):
            start = (60 * i + 15 * n + 1) * 1000
            samples.extend(bytes(start * rate // 1000 * 2 - len(samples)))
            text = line.encode()
            if lib.espeak_Synth(text, len(text) + 1, 0, 1, 0, 1, 0, 0):
                raise RuntimeError("speech generation failed")
            end = round(len(samples) * 500 / rate)
            captions.append(f"{len(captions) + 1}\n{stamp(start)} --> {stamp(end)}\n{line}\n")
        name = f"dial-{laps}.mp4"
        length = 60 if i == 7 else 61
        clips.append({"file": name, "frames": length * fps})
        color = ["#54ebc1", "#ffa759", "#91c8ff", "#ff8c98"][i % 4]
        bg = Image.new("RGB", (640, 360), "#0b192b" if i % 2 == 0 else "#241835")
        pen = ImageDraw.Draw(bg)
        for y in [34, 318]:
            pen.line((32, y, 608, y), fill="#405268")
        for x, y, label, size in [
            (36, 61, f"FIELD NOTES    /    {laps:02}   OF   08", 13),
            (34, 96, "Time in", 32),
            (32, 129, "motion", 51),
            (36, 217, f"{laps} RPM", 21),
            (36, 245, f"{seconds:.2f} seconds per lap", 16),
        ]:
            pen.text((x, y), label, font=fonts[size], fill=color if size in (13, 21) else "#faf6ec")
        for mark in range(60):
            a = mark * math.pi / 30
            pen.line(
                [
                    (466 + r * math.sin(a), 175 - r * math.cos(a))
                    for r in (121, 108 if mark % 5 == 0 else 117)
                ],
                fill="#8a9fb8",
                width=2,
            )
        with subprocess.Popen(
            [
                encoder,
                "-v",
                "error",
                "-nostdin",
                "-n",
                "-f",
                "rawvideo",
                "-s",
                "640x360",
                "-r",
                "12",
                "-pix_fmt",
                "rgb24",
                "-i",
                "pipe:0",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
                str(root / name),
            ],
            stdin=subprocess.PIPE,
        ) as proc:
            assert proc.stdin
            with proc.stdin:
                for frame in range(12 * length):
                    im = bg.copy()
                    draw = ImageDraw.Draw(im)
                    t = min(60, frame / 12)
                    angle = 360 * t / seconds - 90
                    draw.arc((368, 77, 564, 273), angle - 86, angle, fill=color, width=4)
                    a = math.radians(angle)
                    draw.circle((466 + 96 * math.cos(a), 175 + 96 * math.sin(a)), 8, fill=color)
                    draw.text(
                        (466, 175), f"{int(t):02} s", anchor="mm", font=fonts[32], fill="white"
                    )
                    draw.line((32, 318, 32 + 576 * t / 60, 318), width=3, fill=color)
                    proc.stdin.write(im.tobytes())
            if proc.wait(timeout=15):
                raise RuntimeError("fixture failed")
    with wave.open(str(root / "clock.wav"), "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "NONE"))
        wav.writeframes(samples)
    (root / "clock.srt").write_text("\n".join(captions), encoding="utf8")
    plan = dict(
        width=1920,
        height=1080,
        fps=fps,
        clips=clips,
        narration="clock.wav",
        subtitles="clock.srt",
        transition="fade",
        overlap=fps,
    )
    (root / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf8")
    print("assets ready", time.time())


def prepare(root: Path):
    import hashlib
    from datetime import date

    def call(*args):
        subprocess.run(
            [sys.executable, "-m", "production", "--root", str(root), *args],
            check=True,
            stdout=subprocess.DEVNULL,
        )

    def step(kind, action="advance", **data):
        path = root / f"{kind}.json"
        path.write_text(json.dumps(data, indent=2), encoding="utf8")
        call(
            action,
            "1",
            "--revision",
            "1",
            "--actor",
            "synthetic",
            "--step",
            kind,
            "--file",
            str(path),
        )

    call("init", "--file", "templates/channel.json")
    call("add", "--topic", "Time in motion - synthetic benchmark only")
    call("create", "1")
    step("topic", "approve")
    step(
        "research",
        source="tests/long_form.py",
        edition="fixture",
        lines="build",
        brief="Counting rotations",
    )
    step("script", author="fixture", text=(root / "clock.srt").read_text(encoding="utf8"))
    step("verification", reviewer="simulation", supported=True, evidence="synthetic only")
    step("script_approval", "approve")
    step(
        "packaging",
        title="Time in motion",
        description="Study eight rotating dials",
        thumbnail="Eight rates",
    )
    plan = json.loads((root / "plan.json").read_text(encoding="utf8"))
    provenance = {}
    for name in ["clock.wav", "clock.srt", *[clip["file"] for clip in plan["clips"]]]:
        provenance[name] = dict(
            source="tests/long_form.py",
            creator="local fixture",
            license="private validation",
            usage="benchmark only",
            commercial=False,
            attribution="fixture only",
            ai_generated=False,
            voice_rights="synthetic eSpeak NG test voice" if name == "clock.wav" else "no voice",
            acquired=date.today().isoformat(),
            sha256=hashlib.sha256((root / name).read_bytes()).hexdigest(),
            reviewer="synthetic",
            verified=True,
            approved=True,
        )
    step(
        "media",
        assets=", ".join(provenance),
        rights="private simulation",
        cleared=True,
        plan=plan,
        provenance=provenance,
    )
    (root / "render.json").write_text('{"filename":"study.mp4"}', encoding="utf8")


if __name__ == "__main__":
    workspace = Path(sys.argv[1])
    build(workspace)
    prepare(workspace)
