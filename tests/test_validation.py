"""Measurement tools must detect faults, not only accept good files."""

import array
import json
import math
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

from production import _limits, validate
from production.render import binary, render
from production.worker import RenderError

TOOLS = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


class Measurements(unittest.TestCase):
    def test_physical_cores_first(self):
        siblings = {0: (0, 1), 1: (0, 1), 2: (2, 3), 3: (2, 3)}
        self.assertEqual(_limits.choose({0, 1, 2, 3}, 2, siblings.get), [0, 2])
        self.assertEqual(_limits.choose({0, 1, 2, 3}, 3, siblings.get), [0, 1, 2])
        self.assertEqual(_limits.choose({1, 2, 3}, 2, siblings.get), [1, 2])

    def test_unknown_topology_keeps_lowest_cpus(self):
        self.assertEqual(_limits.choose({5, 6, 7}, 2, lambda cpu: None), [5, 6])

    def test_lag_sign_and_size(self):
        rng = random.Random(4)
        source = array.array("h", [rng.randrange(-9000, 9000) for _ in range(9000)])
        late = array.array("h", [0] * 40) + source
        lag, score = validate.best_lag(source[2000:4000], late, 2000, 200)
        self.assertEqual(lag, 40)
        self.assertGreater(score, 0.99)
        lag, _ = validate.best_lag(source[2000:4000], source[25:], 2000, 200)
        self.assertEqual(lag, -25)

    def test_silence_has_no_lag(self):
        quiet = array.array("h", [0] * 5000)
        self.assertIsNone(validate.best_lag(quiet[1000:2000], quiet, 1000, 100))

    def test_caption_speech_overlap(self):
        # Speech for one second, then one second silent, at 100 Hz.
        pcm = array.array("h", [5000] * 100 + [0] * 100)
        good = validate.speech_coverage(pcm, 100, [(0.0, 1.0)])
        self.assertEqual((good["silent_cues"], good["speech_outside_cues_pct"]), (0, 0.0))
        bad = validate.speech_coverage(pcm, 100, [(1.0, 2.0)])
        self.assertEqual((bad["silent_cues"], bad["speech_outside_cues_pct"]), (1, 100.0))

    def test_monitor_counts_whole_tree_and_temporary_disk(self):
        with tempfile.TemporaryDirectory() as name:
            script = (
                "import subprocess,sys,time,pathlib;p=pathlib.Path(sys.argv[1])/'t';"
                "p.write_bytes(b'x'*8000000);"
                "c=subprocess.Popen([sys.executable,'-c',"
                "'b=bytearray(80000000);import time;time.sleep(1)']);c.wait();p.unlink()"
            )
            result = validate.monitor([sys.executable, "-c", script, name], Path(name))
        self.assertEqual(result["exit"], 0)
        self.assertGreater(result["peak_tree_rss_mib"], 75)
        self.assertGreater(result["peak_workspace_growth_mib"], 7)
        self.assertGreaterEqual(result["peak_processes"], 2)

    def test_evidence_label_is_required_and_honest(self):
        self.assertFalse(validate.evidence("synthetic")["realistic_production_evidence"])
        self.assertTrue(validate.evidence("camera")["realistic_production_evidence"])
        with self.assertRaises(RenderError):
            validate.evidence("probably camera")


@unittest.skipUnless(TOOLS, "native FFmpeg and FFprobe needed")
class RenderedOutput(unittest.TestCase):
    root: Path
    plan: dict

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        subprocess.run(
            [binary("ffmpeg"), "-v", "error", "-n", "-f", "lavfi", "-i"]
            + ["testsrc2=s=320x180:r=24:d=5", "-c:v", "libx264", "-threads", "1"]
            + ["-crf", "10", str(cls.root / "clip.mp4")],
            check=True,
            timeout=20,
        )
        rng = random.Random(8)
        samples = array.array(
            "h",
            [
                int(9000 * math.sin(i * 0.4) * rng.random()) if i // 4000 % 2 == 0 else 0
                for i in range(8000 * 4)
            ],
        )
        with wave.open(str(cls.root / "n.wav"), "wb") as audio:
            audio.setparams((1, 2, 8000, 0, "NONE", "NONE"))
            audio.writeframes(samples.tobytes())
        cues = [f"{i + 1}\n00:00:0{i},100 --> 00:00:0{i},600\nCue {i}\n" for i in range(4)]
        (cls.root / "s.srt").write_text("\n".join(cues), encoding="utf8")
        cls.plan = dict(
            width=320,
            height=180,
            fps=24,
            clips=[dict(file="clip.mp4", frames=54)] * 2,
            transition="fade",
            overlap=6,
            narration="n.wav",
            delay_ms=100,
            subtitles="s.srt",
        )
        render(cls.root, "out.mp4", cls.plan)

    def test_good_render_passes(self):
        report = validate.assess(self.root, self.plan, "out.mp4", "synthetic")
        self.assertEqual(report["failures"], [])
        self.assertLess(report["sync"]["max_abs_lag_ms"], 5)
        self.assertEqual(report["subtitles"]["cues"], 4)
        if validate.has_vmaf():
            self.assertGreater(report["quality"]["vmaf_mean"], 80)
        self.assertGreater(report["quality"]["psnr_y_min"], 25)

    def test_shifted_audio_and_wrong_subtitles_are_reported(self):
        plan = dict(self.plan, delay_ms=160)
        path = self.root / "other.srt"
        text = (self.root / "s.srt").read_text(encoding="utf8")
        path.write_text(text.replace("Cue 2", "Cue two"), encoding="utf8")
        self.addCleanup(path.unlink)
        report = validate.assess(
            self.root, dict(plan, subtitles="other.srt"), "out.mp4", "synthetic", quality=False
        )
        self.assertAlmostEqual(report["sync"]["max_abs_lag_ms"], 60, delta=3)
        self.assertEqual(report["failures"], ["audio_sync", "subtitles"])

    def test_wrong_picture_order_is_reported(self):
        # The same movie judged against a plan whose second clip starts elsewhere.
        plan = dict(
            self.plan, clips=[dict(file="clip.mp4", frames=30), dict(file="clip.mp4", frames=78)]
        )
        report = validate.assess(self.root, plan, "out.mp4", "synthetic")
        self.assertIn("picture", report["failures"])

    def altered(self, name, *options):
        path = self.root / name
        subprocess.run(
            [binary("ffmpeg"), "-v", "error", "-n", "-i", str(self.root / "out.mp4"), "-map", "0"]
            + ["-c", "copy", *options, str(path)],
            check=True,
            timeout=30,
        )
        self.addCleanup(path.unlink)
        return validate.assess(self.root, self.plan, name, "synthetic")["failures"]

    def test_muted_and_quiet_narration_are_reported(self):
        encode = ["-c:a", "aac", "-af"]
        muted = self.altered("muted.mp4", *encode, "volume=0:enable='gte(t,0.8)'")
        self.assertIn("audio_level", muted)
        self.assertIn("audio_level", self.altered("quiet.mp4", *encode, "volume=0.01"))

    def test_wrong_colour_is_reported(self):
        encode = ["-c:v", "libx264", "-threads", "1", "-crf", "12", "-vf"]
        self.assertEqual(self.altered("grey.mp4", *encode, "hue=s=0"), ["picture"])
        self.assertEqual(self.altered("hue.mp4", *encode, "hue=h=180"), ["picture"])

    def test_soft_picture_is_reported_with_and_without_vmaf(self):
        # Ubuntu builds FFmpeg without libvmaf.
        encode = ["-c:v", "libx264", "-threads", "1", "-crf", "12", "-vf", "gblur=2"]
        for available in {False, validate.has_vmaf()}:
            with mock.patch.object(validate, "has_vmaf", return_value=available):
                self.assertEqual(self.altered(f"soft-{available}.mp4", *encode), ["picture"])

    def test_missing_vmaf_is_stated_and_not_scored(self):
        with mock.patch.object(validate, "has_vmaf", return_value=False):
            report = validate.assess(self.root, self.plan, "out.mp4", "synthetic")
        self.assertEqual(report["failures"], [])
        self.assertIsNone(report["quality"]["vmaf_mean"])
        self.assertIsNone(report["quality"]["vmaf_min"])
        self.assertIn("not measured", report["quality"]["vmaf_sampling"])

    def test_command_line_reports_failure_with_exit_code(self):
        (self.root / "plan.json").write_text(json.dumps(self.plan), encoding="utf8")
        command = [sys.executable, "-m", "production.validate", "output", str(self.root)]
        command += ["--plan", "plan.json", "--movie", "out.mp4", "--media-kind", "synthetic"]
        command += ["--threads", "3"]
        started = time.monotonic()
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(json.loads(result.stdout)["evidence"]["realistic_production_evidence"])
        self.assertLess(time.monotonic() - started, 60)

    def test_capabilities_do_not_claim_unusable_hardware(self):
        info = validate.capabilities()
        self.assertIn("libx264", info["encoders"])
        self.assertIn("version", info)
        for name, state in info["hardware"].items():
            self.assertEqual(set(state), {"compiled", "device_access", "usable"}, name)
            self.assertLessEqual(state["usable"], state["compiled"] and state["device_access"])


if __name__ == "__main__":
    unittest.main()
