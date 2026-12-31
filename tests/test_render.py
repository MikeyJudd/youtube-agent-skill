import array
import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from production.render import asset, binary, fingerprints, render, validate_srt, verify

TOOLS = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FIXTURES = TOOLS and all(importlib.util.find_spec(m) for m in ("PIL", "espeakng_loader"))


class Rendering(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_safety(self):
        for name in ["../x.mp4", "-i.mp4", "https://example.org/x.mp4", "a;echo.mp4"]:
            with self.assertRaises(ValueError):
                asset(self.root, name, (".mp4",))
        with self.assertRaises(ValueError):
            binary("definitely-not-a-media-tool")
        for cue in [
            "",
            "1\n00:00:00,000 --> 00:00:04,000\nhello",
            "1\n00:00:01,000 --> 00:00:00,000\nhello",
        ]:
            with self.assertRaises(ValueError):
                validate_srt(cue, 2)

    def test_invalid_plans(self):
        valid = {"width": 320, "height": 180, "fps": 30}
        edits: list[dict] = [
            {"fps": 0},
            {"width": 301},
            {"transition": "fade"},
            {"overlap": 3},
            {"transition": "fade;movie=secret"},
            {"clips": []},
            {"clips": [{"file": "x", "frames": False}]},
        ]
        for edit in edits:
            with self.assertRaises(ValueError):
                render(self.root, "out.mp4", {**valid, **edit})
        self.assertFalse(list(self.root.iterdir()))

    @unittest.skipUnless(FIXTURES, "install test media extras")
    def test_gated_vertical(self):
        from render_demo import demo

        result = demo(self.root / "vertical", True)
        streams = result["probe"]["streams"]
        self.assertEqual(streams[0]["width"], 540)
        self.assertEqual(streams[1]["sample_rate"], "48000")
        self.assertEqual(streams[2]["codec_name"], "mov_text")
        read = [
            binary("ffmpeg"),
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(self.root / "vertical/review.mp4"),
        ]
        samples = array.array(
            "h",
            subprocess.check_output([*read, "-map", "0:a", "-f", "s16le", "pipe:1"], timeout=10),
        )
        self.assertLess(max(map(abs, samples[:9600])), 50)
        self.assertGreater(max(map(abs, samples[12000:48000])), 500)
        self.assertGreater(max(map(abs, samples[160000:300000])), 500)
        subtitles = subprocess.check_output(
            [*read, "-map", "0:s", "-f", "srt", "pipe:1"], timeout=10
        )
        self.assertIn(b"Two worlds", subtitles)
        self.assertIn(b"00:00:03,250", subtitles)

    @unittest.skipUnless(TOOLS, "native FFmpeg and FFprobe needed")
    def test_sequence_and_failure(self):
        image = self.root / "a.png"
        audio = self.root / "n.wav"

        def generate(src, path):
            subprocess.run(
                [
                    binary("ffmpeg"),
                    "-nostdin",
                    "-n",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    src,
                    "-threads",
                    "1",
                    str(path),
                ],
                check=True,
                timeout=10,
            )

        generate("color=teal:s=320x180:r=1:d=1", image)
        generate("sine=d=0.5", audio)
        plan = {
            "width": 320,
            "height": 180,
            "fps": 30,
            "clips": [{"file": image.name, "frames": 30}] * 2,
            "narration": audio.name,
            "delay_ms": 150,
        }
        before = fingerprints(self.root, plan)
        result = render(self.root, "cut.mp4", plan)
        self.assertEqual(result["streams"][0]["nb_frames"], "60")
        self.assertEqual(fingerprints(self.root, plan), before)
        with self.assertRaises(ValueError):
            render(self.root, "cut.mp4", plan)
        with self.assertRaises(ValueError):
            render(self.root, "bad.mp4", {**plan, "delay_ms": 1800})
        with self.assertRaises(ValueError):
            verify(self.root / "cut.mp4", (320, 180, 20, 60))
        image.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            render(self.root, "bad.mp4", plan)
        self.assertFalse((self.root / "bad.mp4").exists())
        self.assertEqual(len(list(self.root.iterdir())), 3)
