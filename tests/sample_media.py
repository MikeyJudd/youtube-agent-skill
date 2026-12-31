"""Build original geometric animation and offline speech in a fresh fixture directory."""

import ctypes
import math
import random
import subprocess
import wave
from pathlib import Path

LINES = (
    "Two worlds. One clock.",
    "Watch the inner planet complete two laps, while the outer planet completes one.",
)


def speak(path: Path):
    import espeakng_loader  # type: ignore[import-untyped]

    lib = espeakng_loader.load_library()
    rate = lib.espeak_Initialize(2, 0, espeakng_loader.get_data_path().encode(), 0)
    if rate <= 0 or lib.espeak_SetVoiceByName(b"en-us"):
        raise RuntimeError("voice unavailable")
    samples = bytearray()

    @ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
    def receive(pointer, count, events):
        if pointer:
            samples.extend(ctypes.string_at(pointer, count * 2))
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
    for i, line in enumerate(LINES):
        if i:
            samples.extend(bytes(max(0, int(3.0 * rate) * 2 - len(samples))))
        text = line.encode()
        if lib.espeak_Synth(text, len(text) + 1, 0, 1, 0, 1, 0, 0):
            raise RuntimeError("speech failed")
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "NONE"))
        wav.writeframes(samples)


def build(root: Path, vertical=False):
    from PIL import Image, ImageDraw, ImageFont

    w, h = (540, 960) if vertical else (960, 540)
    fps = 24
    base = Image.new("RGB", (w, h), "#071325")
    draw = ImageDraw.Draw(base)
    rng = random.Random(41)
    for _ in range(550):
        x, y = rng.randrange(w), rng.randrange(h)
        draw.circle(
            (x, y), rng.choice([0, 0, 1]), fill=rng.choice(["#324862", "#24405d", "#667b93"])
        )

    def label(canvas, point, text, size, color):
        canvas.text(point, text, font=ImageFont.load_default(size=size), fill=color, anchor="mm")

    cx, cy = (w // 2, h // 2 + 20) if vertical else (650, 270)

    def scene(t, cover=False):
        image = base.copy()
        canvas = ImageDraw.Draw(image)
        x, y = (w // 2, 137) if vertical else (207, 182)
        label(canvas, (x, y - 60), "O R B I T A L    /    0 1", 16, "#76e3ce")
        label(canvas, (x, y), "Two worlds" if cover else "Two to one", 52, "#f6f4ec")
        label(canvas, (x, y + 54), "One clock" if cover else "Orbital resonance", 27, "#a5bacf")
        for r, c in [
            (47, "#302939"),
            (37, "#573939"),
            (29, "#e38447"),
            (25, "#ffc375"),
            (19, "#ffeab2"),
        ]:
            canvas.circle((cx, cy), r, fill=c)
        for r, turns, colour in [(120, 2, "#56eacd"), (191, 1, "#ffa47a")]:
            canvas.circle((cx, cy), r, outline="#344962", width=2)
            angle = 360 * t * turns - 90
            for step in range(16):
                start = angle - 64 + step * 4
                canvas.arc(
                    (cx - r, cy - r, cx + r, cy + r),
                    start,
                    start + 4,
                    fill=colour,
                    width=1 + step // 5,
                )
            a = math.radians(angle)
            px, py = cx + r * math.cos(a), cy + r * math.sin(a)
            canvas.circle((px, py), 13, fill=colour)
            canvas.circle((px - 3, py - 4), 4, fill="#fbf8ef")
        ly = 760 if vertical else 340
        for index, (name, count, color) in enumerate(
            [("INNER", 2, "#56eacd"), ("OUTER", 1, "#ffa47a")]
        ):
            label(canvas, (x, ly + index * 37), f"{name}   /   {t * count:.2f} laps", 19, color)
        canvas.rounded_rectangle((50, h - 41, w - 50, h - 37), 2, fill="#324862")
        canvas.rounded_rectangle((50, h - 41, 51 + int((w - 101) * t), h - 37), 2, fill="#76e3ce")
        return image

    scene(0, True).save(root / "opening.png")
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{w}x{h}",
        "-r",
        str(fps),
        "-i",
        "pipe:0",
        "-c:v",
        "libx264",
        "-threads",
        "2",
        "-pix_fmt",
        "yuv420p",
        str(root / "orbit.mp4"),
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as job:
        assert job.stdin
        with job.stdin:
            for n in range(168):
                job.stdin.write(scene(max(0, min(1, (n - 12) / 144))).tobytes())
        if job.wait(timeout=30):
            raise RuntimeError("source clip failed")
    speak(root / "voice.wav")
    (root / "captions.srt").write_text(
        f"1\n00:00:00,250 --> 00:00:02,850\n{LINES[0]}\n\n2\n00:00:03,250 --> 00:00:09,200\n{LINES[1]}\n",
        encoding="utf8",
    )
    return {
        "width": w,
        "height": h,
        "fps": fps,
        "clips": [{"file": "opening.png", "frames": 72}, {"file": "orbit.mp4", "frames": 168}],
        "transition": "fade",
        "overlap": 12,
        "narration": "voice.wav",
        "delay_ms": 250,
        "subtitles": "captions.srt",
    }
