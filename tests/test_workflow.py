"""Offline demo uses synthetic evidence and local media, never external accounts."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.call("init", "--file", "templates/channel.json")
        self.call("add", "--topic", "Synthetic test")
        self.call("add", "--topic", "Synthetic test")
        self.assertEqual(len(self.call("create", 1)), 1)

    def call(self, *args, code=0):
        result = subprocess.run(
            [sys.executable, "-m", "production", "--root", str(self.root), *map(str, args)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return json.loads(result.stdout) if result.stdout else None

    def step(self, kind, action="advance", code=0, **data):
        path = self.root / "fixture.json"
        path.write_text(json.dumps(data), encoding="utf8")
        return self.call(
            action,
            1,
            "--step",
            kind,
            "--revision",
            1,
            "--actor",
            "fixture",
            "--file",
            path,
            code=code,
        )

    def test_offline_demo(self):
        self.step("topic", code=1)
        self.step("topic", "approve")
        self.step("topic", "approve", code=1)
        self.step("research", "block")
        self.step("research", "resume")
        self.step("research", source="fiction", edition="demo", lines="1-2", brief="test")
        self.step("script", author="writer", text="Synthetic script")
        self.step("verification", reviewer="writer", supported=True, evidence="test", code=1)
        self.assertEqual(self.call("run", 1)["status"], "failed")
        self.step("verification", "retry")
        self.step("verification", reviewer="other", supported=True, evidence="line 1")
        self.step("script_approval", code=1)
        self.step("script_approval", "approve")
        self.step("packaging", title="Demo", description="Test", thumbnail="brief")
        render = self.root / "test.mp4"
        encoder = shutil.which("ffmpeg")
        if not encoder or not shutil.which("ffprobe"):
            self.skipTest("FFmpeg and FFprobe required for the render stage")
        render = self.root / "valid.mp4"
        subprocess.run(
            [
                encoder,
                "-nostdin",
                "-n",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=blue:s=256x144:d=1",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=d=1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                str(render),
            ],
            check=True,
            timeout=20,
        )
        original = render.read_bytes()
        record = dict(
            source="lavfi",
            creator="test",
            license="fixture",
            usage="simulated",
            attribution="none required",
            voice_rights="silent",
            acquired="2025-01-01",
            reviewer="fixture",
            sha256=hashlib.sha256(original).hexdigest(),
            commercial=True,
            ai_generated=False,
            verified=True,
            approved=True,
            origin="original",
            expires="perpetual",
            attribution_required=False,
            restrictions=[],
            evidence=[],
        )
        part = {k: v for k, v in record.items() if k != "sha256"}
        record["version"] = 2
        record["components"] = [
            dict(part, name="blue card", kind="graphics"),
            dict(part, name="no sound", kind="silence"),
        ]
        self.step(
            "media",
            assets="test",
            rights="synthetic",
            cleared=True,
            provenance={render.name: record},
        )
        bad = self.root / "test.mp4"
        bad.write_bytes(b"0000ftypfixture only")
        self.step("render", filename=bad.name, code=1)
        self.step("render", "retry")
        self.step("render", filename=render.name)
        self.step("final_review", reviewer="fixture", notes="simulation", watched=True)
        render.write_bytes(b"0000ftypchanged")
        self.step("final_approval", "approve", code=1)
        render.write_bytes(original)
        self.step("final_approval", "approve")
        self.step("publication_approval", code=1)
        self.step("publication_approval", "approve")
        self.assertEqual(self.call("run", 1)["stage"], "manual_handoff")
        self.step("publication_receipt", video_id="fixture", uploaded_at="2025-01-02")
        self.step("analytics", observed_at="2025-01-03", views=1)
        self.step("analytics", observed_at="2025-01-03", views=1, code=1)
        report = self.call("export", 1)[0]
        self.assertEqual(report["stage"], "analytics_review")
        self.assertIn("failure", [e["kind"] for e in report["events"]])
        if __name__ == "__main__":
            print("SYNTHETIC DEMO ONLY")
            print(json.dumps(report, indent=2))

    def test_csv(self):
        result = subprocess.run(
            [sys.executable, "-m", "production", "export", "--csv", "--root", str(self.root)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertIn("Synthetic test", result.stdout)

    def test_rework(self):
        self.step("topic", "approve")
        self.step("research", "reject")
        self.step("topic", "approve", code=1)
        self.assertEqual(self.call("run", 1)["revision"], 2)

    def test_cancel_and_dry(self):
        self.call("cancel", 1, "--dry-run")
        self.step("topic", "cancel")
        self.step("topic", "approve", code=1)


if __name__ == "__main__":
    unittest.main()
