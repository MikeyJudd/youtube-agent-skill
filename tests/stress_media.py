"""High-motion, grainy 1080p30 clips with unbroken speech. Synthetic load, not camera footage.

python tests/stress_media.py NEW_DIRECTORY --minutes 8
"""

import argparse
import ctypes
import json
import random
import shutil
import subprocess
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from long_form import prepare, stamp

FPS = 30
SUBJECTS = "The river,A passing train,The morning crowd,Heavy rain,The harbor crane".split(",")
VERBS = "moves past,slows beside,turns toward,disappears behind,circles around".split(",")
PLACES = "the old bridge,a narrow street,the glass tower,the empty market,the far shore".split(",")
ENDINGS = (
    "before the light changes,while the camera keeps moving,and the frame never settles".split(",")
)


def narrate(root: Path, seconds: int):
    """Speak different sentences back to back and caption each one from its sample range."""
    import espeakng_loader  # type: ignore[import-untyped]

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
    rng = random.Random(17)
    captions: list[str] = []
    while True:
        line = " ".join(rng.choice(part) for part in (SUBJECTS, VERBS, PLACES, ENDINGS)) + "."
        begin = len(pcm)
        text = line.encode()
        if lib.espeak_Synth(text, len(text) + 1, 0, 1, 0, 1, 0, 0):
            raise RuntimeError("speech generation failed")
        if len(pcm) > (seconds - 1) * rate * 2:
            del pcm[begin:]
            break
        times = [round(offset * 500 / rate) for offset in (begin, len(pcm))]
        captions.append(f"{len(captions) + 1}\n{stamp(times[0])} --> {stamp(times[1])}\n{line}\n")
    with wave.open(str(root / "clock.wav"), "wb") as audio:
        audio.setparams((1, 2, rate, 0, "NONE", "NONE"))
        audio.writeframes(pcm)
    (root / "clock.srt").write_text("\n".join(captions), encoding="utf8")


def footage(root: Path, index: int, seconds: int):
    from PIL import Image, ImageFilter

    size = (2880, 1620)
    bands = []
    for band in range(3):
        coarse = Image.effect_noise((90, 51), 90 + 20 * ((index + band) % 3)).resize(size)
        fine = Image.effect_noise(size, 70).filter(ImageFilter.GaussianBlur(2.5))
        bands.append(Image.blend(coarse, fine, 0.45))
    texture = root / f"texture-{index}.png"
    Image.merge("RGB", bands).save(texture, compress_level=1)
    # Fast handheld-like panning of 15 to 40 pixels per frame, plus fresh grain in every frame.
    pan = (
        "format=yuv420p,loop=loop=-1:size=1,setpts=N,"
        f"crop=1920:1080:x='480+470*sin(n/{13 + index})':y='270+260*sin(n/{17 + index}+1)',"
        "noise=alls=10:allf=t"
    )
    subprocess.run(
        [shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-nostdin", "-n"]
        + ["-framerate", str(FPS), "-i", str(texture), "-vf", pan]
        + ["-frames:v", str(seconds * FPS), "-c:v", "libx264", "-preset", "ultrafast"]
        + [
            "-b:v",
            "45M",
            "-maxrate",
            "50M",
            "-bufsize",
            "50M",
            "-threads",
            "2",
            str(root / f"motion-{index}.mp4"),
        ],
        check=True,
    )
    texture.unlink()


def build(root: Path, minutes: int):
    root.mkdir(mode=0o700)
    # Short timelines still exercise chained transitions.
    count = max(4, minutes)
    length = minutes * 60 // count
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda i: footage(root, i, length + 1), range(count)))
    narrate(root, minutes * 60)
    clips = [
        {"file": f"motion-{i}.mp4", "frames": (length + (i < count - 1)) * FPS}
        for i in range(count)
    ]
    plan = dict(width=1920, height=1080, fps=FPS, clips=clips, narration="clock.wav")
    plan.update(subtitles="clock.srt", transition="fade", overlap=FPS)
    (root / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--minutes", type=int, default=1, choices=range(1, 31))
    options = parser.parse_args()
    build(options.directory, options.minutes)
    prepare(options.directory)
