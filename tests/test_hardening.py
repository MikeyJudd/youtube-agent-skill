"""Real SQLite rollback, process death and resource fault tests on private fixtures."""

import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import wave
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from production import rights, worker
from production.render import binary, fingerprints


class Hardening(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def configure(self, **options):
        (self.root / "worker.json").write_text(json.dumps(options), encoding="utf8")

    def test_resource_limits(self):
        self.configure(cpus=1, temp_mb=10, memory_mb=512, cpu_seconds=30)
        script = """import resource,os,json
print(json.dumps([len(os.sched_getaffinity(0))]+[resource.getrlimit(k)[0] for k in (resource.RLIMIT_AS,resource.RLIMIT_FSIZE,resource.RLIMIT_CPU)]))"""
        with worker.supervise(self.root, "a"):
            limits = json.loads(worker.run([sys.executable, "-I", "-S", "-c", script], 5))
            self.assertEqual(limits, [1, 512 << 20, 10 << 20, 30])
        invalid: list[dict] = [
            dict(cpus=True),
            dict(concurrency=0),
            dict(threads=999),
            dict(extra=1),
        ]
        for bad in invalid:
            self.configure(**bad)
            with self.assertRaises(worker.RenderError):
                worker.Limits.load(self.root)

    def test_contention(self):
        self.configure(concurrency=2)
        with worker.supervise(self.root, "a"), worker.supervise(self.root, "b"):
            for name in ("a", "b", "c"):
                with self.assertRaises(worker.RenderError), worker.supervise(self.root, name):
                    self.fail()
        with worker.supervise(self.root, "a") as job:
            job.deadline = 0
            with self.assertRaisesRegex(worker.RenderError, "deadline"):
                job.check()

    def test_disk(self):
        with (
            worker.supervise(self.root, "disk") as job,
            patch("production.worker.shutil.disk_usage") as usage,
        ):
            usage.return_value.free = 0
            with self.assertRaisesRegex(worker.RenderError, "reserve"):
                job.check()

    def test_timeout_cancel_and_signal(self):
        with worker.supervise(self.root, "interrupt") as job:
            with self.assertRaisesRegex(worker.RenderError, "timed out"):
                worker.run([sys.executable, "-S", "-c", "import time;time.sleep(10)"], 0.12)
            with self.assertRaisesRegex(worker.RenderError, "native"):
                worker.run([sys.executable, "-S", "-c", "import os;os.kill(os.getpid(),9)"], 5)
            with self.assertRaisesRegex(worker.RenderError, "canceled"):
                worker.run(
                    [
                        sys.executable,
                        "-S",
                        "-c",
                        "import pathlib,time;pathlib.Path('"
                        + str(job.folder / "cancel")
                        + "').touch();time.sleep(10)",
                    ],
                    4,
                )

    def test_rights(self):
        item = dict(
            source="original",
            creator="fixture",
            license="licensed",
            usage="public",
            commercial=True,
            attribution="none required",
            ai_generated=False,
            voice_rights="no audio",
            acquired="2025-01-01",
            sha256="a" * 64,
            reviewer="owner",
            verified=True,
            approved=True,
        )
        hashes = {"clip": item["sha256"]}
        # Older records still support private drafts. Publishing needs a version 2 record.
        rights.validate({"clip": item}, hashes)
        with self.assertRaisesRegex(worker.RenderError, "legacy_record"):
            rights.validate({"clip": item}, hashes, True)
        for key in item:
            with self.assertRaises(worker.RenderError):
                rights.validate({"clip": {k: v for k, v in item.items() if k != key}}, hashes)
        edits: list[dict] = [
            dict(approved=False),
            dict(verified=False),
            dict(sha256="b" * 64),
            dict(license="unknown"),
            dict(ai_generated=1),
        ]
        for changes in edits:
            with self.assertRaises(worker.RenderError):
                rights.validate({"clip": {**item, **changes}}, hashes)

    def test_recover_staged(self):
        dest = self.root / "out.mp4"
        with worker.supervise(self.root, "stage") as job:
            p = job.folder / "work-test"
            p.mkdir()
            media = p / "review.mp4"
            media.write_bytes(b"fixture")
            with (
                patch("production.worker.os.link", side_effect=OSError("disk full")),
                self.assertRaises(OSError),
            ):
                job.publish(media, dest, "key")
        with worker.supervise(self.root, "stage") as job:
            self.assertTrue(job.recover(dest, "key"))
            with self.assertRaises(worker.RenderError):
                job.recover(dest, "wrong")
            dest.write_bytes(b"changed")
            with self.assertRaises(worker.RenderError):
                job.recover(dest, "key")

    def call(self, *args, fail=False):
        result = subprocess.run(
            [sys.executable, "-m", "production", "--root", str(self.root), *args],
            text=True,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, int(fail), result.stderr + result.stdout)
        return json.loads(result.stdout) if result.stdout else None

    def setup_media(self, seconds):
        self.call("init", "--file", "templates/channel.json")
        self.call("add", "--topic", "fixture")
        self.call("create", "1")
        subprocess.run(
            [
                binary("ffmpeg"),
                "-v",
                "error",
                "-n",
                "-f",
                "lavfi",
                "-i",
                "color=blue:s=320x180:r=1:d=1",
                "-threads",
                "1",
                str(self.root / "a.png"),
            ],
            check=True,
            timeout=10,
        )
        with wave.open(str(self.root / "n.wav"), "wb") as audio:
            audio.setparams((1, 2, 8000, 0, "NONE", "NONE"))
            audio.writeframes(bytes(8000))
        plan = dict(
            width=320,
            height=180,
            fps=24,
            clips=[dict(file="a.png", frames=seconds * 24)],
            narration="n.wav",
        )
        payload = dict(plan=plan, input_sha256=fingerprints(self.root, plan), cleared=True)
        with closing(sqlite3.connect(self.root / "ledger.sqlite")) as db, db:
            db.execute("UPDATE projects SET stage='media'")
            db.execute(
                "INSERT INTO events(project,revision,kind,payload) VALUES(1,1,'media',?)",
                (json.dumps(payload),),
            )
        request = self.root / "request.json"
        request.write_text('{"filename":"output.mp4"}', encoding="utf8")
        return ["advance", "1", "--step", "render", "--revision", "1", "--file", str(request)]

    @unittest.skipUnless(shutil.which("ffprobe"), "media tools required")
    def test_rollback_after_link(self):
        args = self.setup_media(1)
        with closing(sqlite3.connect(self.root / "ledger.sqlite")) as db, db:
            db.execute("""CREATE TRIGGER fail BEFORE INSERT ON events WHEN NEW.kind='render'
                            BEGIN SELECT RAISE(ABORT,'fault after link'); END""")
        self.call(*args, fail=True)
        output = self.root / "output.mp4"
        original = output.stat().st_ino
        self.assertEqual(self.call("run", "1")["stage"], "media")
        with closing(sqlite3.connect(self.root / "ledger.sqlite")) as db, db:
            db.execute("DROP TRIGGER fail")
        self.call(*args)
        self.assertEqual(output.stat().st_ino, original)
        self.call(*args, fail=True)
        log = (self.root / ".jobs/p1-r1/events.jsonl").read_text(encoding="utf8")
        self.assertEqual(log.count('"encode"'), 1)
        self.assertIn("reconciled", log)
        step = ["--step", "final_review", "--revision", "1"]
        request = Path(args[-1])
        request.write_text(
            '{"reviewer":"test","notes":"simulation","watched":true}', encoding="utf8"
        )
        self.call("advance", "1", *step, "--file", str(request))
        self.call(
            "approve",
            "1",
            "--step",
            "final_approval",
            "--revision",
            "1",
            "--actor",
            "fixture",
            fail=True,
        )
        self.assertEqual(self.call("run", "1")["stage"], "final_review")

    @unittest.skipUnless(shutil.which("ffprobe"), "media tools required")
    def test_cancel_during_encode(self):
        args = self.setup_media(3600)
        with subprocess.Popen(
            [sys.executable, "-m", "production", "--root", str(self.root), *args],
            stderr=subprocess.DEVNULL,
        ) as proc:
            try:
                for _ in range(200):
                    if list(self.root.glob(".jobs/*/work-*/progress")):
                        break
                    time.sleep(0.03)
                self.assertIsNone(proc.poll())
                self.call(*args, fail=True)
                self.call("cancel", "1", "--step", "render", "--revision", "1")
                self.assertNotEqual(proc.wait(timeout=8), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
        self.assertFalse((self.root / "output.mp4").exists())
        self.assertEqual(self.call("run", "1")["status"], "canceled")

    @unittest.skipUnless(shutil.which("ffprobe"), "media tools required")
    def test_missing_input(self):
        args = self.setup_media(1)
        (self.root / "a.png").rename(self.root / "moved.png")
        self.call(*args, fail=True)
        self.assertFalse((self.root / "output.mp4").exists())

    @unittest.skipUnless(shutil.which("ffprobe"), "media tools required")
    def test_killed_supervisor_restart(self):
        args = self.setup_media(30)
        with subprocess.Popen(
            [sys.executable, "-m", "production", "--root", str(self.root), *args],
            stderr=subprocess.DEVNULL,
        ) as proc:
            try:
                for _ in range(250):
                    if list(self.root.glob(".jobs/*/work-*/progress")):
                        break
                    time.sleep(0.02)
                else:
                    self.fail("encoder did not start")
                proc.kill()
                proc.wait(timeout=4)
            finally:
                if proc.poll() is None:
                    proc.kill()
        self.assertFalse((self.root / "output.mp4").exists())
        self.assertEqual(self.call("run", "1")["stage"], "media")
        self.call(*args)
        self.assertEqual(self.call("run", "1")["required"], "final_review")

    @unittest.skipUnless(shutil.which("ffprobe"), "media tools required")
    def test_chained_fades(self):
        from production.render import render

        self.setup_media(1)
        encoder = binary("ffmpeg")
        subprocess.run(
            [
                encoder,
                "-v",
                "error",
                "-n",
                "-f",
                "lavfi",
                "-i",
                "color=teal:s=256x144:r=12:d=3",
                "-c:v",
                "libx264",
                "-threads",
                "1",
                str(self.root / "clip.mp4"),
            ],
            check=True,
        )
        plan = dict(
            width=256,
            height=144,
            fps=24,
            clips=[dict(file="clip.mp4", frames=72)] * 8,
            narration="n.wav",
            transition="fade",
            overlap=24,
        )
        result = render(self.root, "fades.mp4", plan)
        self.assertEqual(result["streams"][0]["nb_frames"], "408")

    def test_file_cap(self):
        self.configure(temp_mb=1)
        with worker.supervise(self.root, "small"):
            path = self.root / "oversize"
            with self.assertRaises(worker.RenderError):
                worker.run(
                    [
                        sys.executable,
                        "-S",
                        "-c",
                        "import sys;open(sys.argv[1],'wb').write(bytes(2097152))",
                        str(path),
                    ],
                    3,
                )
            self.assertLessEqual(path.stat().st_size, 1 << 20)

    def test_memory_ceiling_and_unsafe_jobs(self):
        self.configure(memory_mb=96)
        with worker.supervise(self.root, "limit"):
            with self.assertRaises(worker.RenderError):
                worker.run([sys.executable, "-I", "-S", "-c", "bytearray(160*1024*1024)"], 5)
        for name in ("../escape", ".", ".."):
            with self.assertRaises(worker.RenderError), worker.supervise(self.root, name):
                self.fail()
        (self.root / ".jobs" / "symlink").symlink_to(self.root)
        with self.assertRaises(worker.RenderError), worker.supervise(self.root, "symlink"):
            self.fail()
