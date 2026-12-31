"""Narration adapter tests. A stand-in engine process replaces neural models."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from production import rights, speak
from production.render import validate_srt
from production.worker import RenderError, checksum

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / ".narration"
STUB = """#!/bin/sh
exec {python} -c '
import json, sys, wave
r = json.load(open(sys.argv[-1]))
rate, marks, total = 8000, [], 0
with wave.open(r["output"], "wb") as w:
    w.setparams((1, 2, rate, 0, "NONE", "NONE"))
    for s in r["segments"]:
        n = len(s["text"]) * 400
        marks.append([total / rate, (total + n) / rate])
        quiet = int(s["pause"] * rate)
        w.writeframes(bytes([0, 32]) * n + bytes(2 * quiet))
        total += n + quiet
{extra}
json.dump(dict(marks=marks, threads=r["threads"]), open(r["result"], "w"))
' "$@"
"""


class Text(unittest.TestCase):
    def test_sentences_survive_numbers_and_abbreviations(self):
        text = "Dr. Nguyen paid $4.50 at 9:05 a.m. for version 2.10 of it. Then she left the shop."
        parts = [item["text"] for item in speak.segments(text, shortest=1)]
        self.assertEqual(
            parts,
            [
                "Dr. Nguyen paid $4.50 at 9:05 a.m. for version 2.10 of it.",
                "Then she left the shop.",
            ],
        )

    def test_short_sentences_join_a_neighbor_within_the_paragraph(self):
        text = "Stop. Wait. Now listen to this longer line of speech, please.\n\nEnd."
        parts = speak.segments(text)
        self.assertEqual(len(parts), 2)
        self.assertTrue(parts[0]["text"].startswith("Stop. Wait. Now"))
        self.assertGreater(parts[0]["pause"], 0.5)
        self.assertEqual(parts[-1]["pause"], 0)

    def test_every_word_is_kept_in_order(self):
        for name in ("standard", "pronunciation"):
            text = (ROOT / f"templates/narration/{name}.txt").read_text(encoding="utf8")
            joined = " ".join(item["text"] for item in speak.segments(text))
            self.assertEqual(joined.split(), text.split())

    def test_long_sentence_is_divided(self):
        text = "word " * 200
        self.assertLessEqual(max(len(s["text"]) for s in speak.segments(text)), speak.LONGEST)

    def test_empty_script_is_refused(self):
        with self.assertRaises(RenderError):
            speak.segments(" \n ")

    def test_captions_are_readable_and_ordered(self):
        text = "This is a much longer sentence that would never fit on a single caption line, " * 2
        srt = speak.captions([{"text": text.strip()}, {"text": "End."}], [[0, 9.5], [10, 10.6]])
        validate_srt(srt, 11)
        for block in srt.strip().split("\n\n"):
            lines = block.splitlines()[2:]
            self.assertLessEqual(len(lines), 2)
            self.assertLessEqual(max(map(len, lines)), 42)
        words = " ".join(" ".join(b.splitlines()[2:]) for b in srt.strip().split("\n\n"))
        self.assertEqual(words.split(), (text + " End.").split())


class Adapter(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "model.onnx").write_bytes(b"model")
        self.script = self.root / "script.txt"
        self.script.write_text("A first sentence that is long enough to stand on its own here.")
        self.configure()

    def configure(self, extra="", **changes):
        stub = self.root / "python"
        stub.write_text(STUB.format(python=sys.executable, extra=extra))
        stub.chmod(0o700)
        config = dict(
            engine="piper",
            python=str(stub),
            files={
                name: {"path": "model.onnx", "sha256": checksum(self.root / "model.onnx")}
                for name in ("model", "config")
            },
            voice="test voice",
            license="public domain dataset",
            terms="card revision 1",
        )
        self.config = self.root / "voice.json"
        self.config.write_text(json.dumps({**config, **changes}))

    def test_creates_sound_captions_and_unapproved_rights_record(self):
        result = speak.speak(self.script, self.root / "voice.wav", self.config)
        with wave.open(str(self.root / "voice.wav")) as audio:
            self.assertGreater(audio.getnframes(), 0)
        captions = (self.root / "voice.srt").read_text(encoding="utf8")
        validate_srt(captions, result["measurements"]["seconds"])
        record = json.loads((self.root / "voice.rights.json").read_text())["voice.wav"]
        self.assertEqual(rights.structure("voice.wav", record, record["sha256"]), [])
        self.assertEqual((record["origin"], record["ai_generated"]), ("ai_generated", True))
        self.assertFalse(record["approved"] or record["verified"] or record["commercial"])
        self.assertEqual(record["sha256"], checksum(self.root / "voice.wav"))

    def test_changed_model_is_refused(self):
        (self.root / "model.onnx").write_bytes(b"other")
        with self.assertRaisesRegex(RenderError, "checksum"):
            speak.speak(self.script, self.root / "voice.wav", self.config)

    def test_nothing_is_overwritten_or_left_behind(self):
        (self.root / "voice.srt").write_text("mine")
        with self.assertRaisesRegex(RenderError, "exists"):
            speak.speak(self.script, self.root / "voice.wav", self.config)
        self.assertEqual((self.root / "voice.srt").read_text(), "mine")
        self.assertFalse((self.root / "voice.wav").exists())

    def test_engine_failure_leaves_no_output(self):
        self.configure(extra="sys.exit(3)")
        before = sorted(os.listdir(self.root))
        with self.assertRaises(RenderError):
            speak.speak(self.script, self.root / "voice.wav", self.config)
        self.assertEqual(sorted(os.listdir(self.root)), before)

    def test_missing_segments_are_detected(self):
        self.configure(extra="marks = marks[1:]")
        with self.assertRaisesRegex(RenderError, "segments"):
            speak.speak(self.script, self.root / "voice.wav", self.config)

    def test_bad_configuration(self):
        cases: list[dict] = [dict(engine="cloud"), dict(license=""), dict(files={}), dict(x=1)]
        for changes in cases:
            self.configure(**changes)
            with self.assertRaises(RenderError):
                speak.speak(self.script, self.root / "voice.wav", self.config)

    def test_chosen_voice_is_the_default(self):
        arguments = ["speak", str(self.script), str(self.root / "voice.wav")]
        with (
            mock.patch.object(sys, "argv", arguments),
            mock.patch.object(speak, "speak", return_value={}) as called,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            try:
                speak.main()
            except SystemExit:
                self.fail("a voice file was required")
        chosen = json.loads(called.call_args.args[2].read_text(encoding="utf8"))
        self.assertEqual((chosen["engine"], chosen["voice"]), ("kokoro", "am_michael"))

    @unittest.skipUnless((TRIAL / "venv").is_dir(), "narration engines are not installed")
    def test_installed_engines(self):
        for name in ("kokoro", "piper"):
            path = self.root / f"{name}.wav"
            config = ROOT / f"templates/narration/{name}.json"
            command = [sys.executable, "-m", "production.speak", str(self.script), str(path)]
            done = subprocess.run(
                [*command, "--voice", str(config)], cwd=ROOT, capture_output=True, text=True
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            measured = json.loads(done.stdout)["measurements"]
            self.assertGreater(measured["seconds"], 2)
            self.assertEqual(measured["clipped_samples"], 0, name)


if __name__ == "__main__":
    unittest.main()
