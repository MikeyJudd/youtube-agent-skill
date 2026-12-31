"""Engine-neutral narration measurements on generated sound."""

import array
import json
import math
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

from production import narration

ROOT = Path(__file__).resolve().parents[1]
RATE = 16000


def tone(seconds, level):
    return [int(level * math.sin(i * 0.3)) for i in range(int(seconds * RATE))]


class Narration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def save(self, samples, channels=1):
        path = self.root / "voice.wav"
        with wave.open(str(path), "wb") as audio:
            audio.setparams((channels, 2, RATE, 0, "NONE", "NONE"))
            audio.writeframes(array.array("h", samples).tobytes())
        return path

    def test_timing_level_and_pauses(self):
        sound = [0] * RATE + tone(2, 8000) + [0] * (RATE * 3) + tone(2, 8000) + [0] * RATE
        result = narration.measure(self.save(sound), "one two three four", elapsed=0.9)
        self.assertEqual(result["seconds"], 9.0)
        self.assertEqual(result["words"], 4)
        self.assertEqual(result["words_per_minute"], 34.3)
        self.assertEqual(result["real_time_factor"], 0.1)
        self.assertAlmostEqual(result["longest_pause_seconds"], 3, delta=0.05)
        self.assertAlmostEqual(result["leading_silence_seconds"], 1, delta=0.05)
        self.assertAlmostEqual(result["peak_dbfs"], -12.2, delta=0.1)
        self.assertEqual(result["clipped_samples"], 0)

    def test_clipping(self):
        result = narration.measure(self.save(tone(1, 32767) + [32767] * 9), "word")
        self.assertGreaterEqual(result["clipped_samples"], 9)
        self.assertIsNone(result["real_time_factor"])

    def test_drift_between_identical_passes(self):
        steady = narration.measure(self.save(tone(2, 8000) * 4), "a b", repeats=4)
        self.assertLess(abs(steady["level_drift_db"]), 0.1)
        fading = tone(6, 8000) + tone(2, 4000)
        result = narration.measure(self.save(fading), "a b", repeats=4)
        self.assertAlmostEqual(result["level_drift_db"], -6, delta=0.1)
        self.assertEqual(result["words"], 8)

    def test_unusable_sound_is_rejected(self):
        for samples, channels in (([0] * RATE, 1), ([], 1), (tone(1, 8000), 2)):
            with self.assertRaises(ValueError):
                narration.measure(self.save(samples, channels), "word")

    def test_command_line_with_sample_script(self):
        path = self.save(tone(3, 8000))
        script = "templates/narration/standard.txt"
        command = [sys.executable, "-m", "production.narration", str(path), "--script", script]
        done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreater(json.loads(done.stdout)["words"], 200)


if __name__ == "__main__":
    unittest.main()
