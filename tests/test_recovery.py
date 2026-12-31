"""Orphan inventory must never write, and must never offer valid media for cleanup."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

from production import recovery

ROOT = Path(__file__).resolve().parents[1]
OLD = time.time() - 3 * 86400


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def snapshot(root: Path):
    """Everything a mutation could change. Access time is excluded, reads may update it."""
    result: dict[str, tuple] = {}
    for path in [root, *sorted(root.rglob("*"))]:
        info = path.lstat()
        body = path.read_bytes() if path.is_file() and not path.is_symlink() else b""
        result[str(path)] = (info.st_mode, info.st_ino, info.st_nlink, info.st_size)
        result[str(path)] += (info.st_mtime_ns, info.st_ctime_ns, sha(body))
    return result


class Fixture(unittest.TestCase):
    """A ledger with hand-made files. No media tools required."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "ws"
        self.root.mkdir(mode=0o700)
        for args in (
            ["init", "--file", "templates/channel.json"],
            ["add", "--topic", "fixture"],
            ["create", "1"],
        ):
            subprocess.run(
                [sys.executable, "-m", "production", "--root", str(self.root), *args],
                cwd=ROOT,
                check=True,
                capture_output=True,
            )
        self.jobs = self.root / ".jobs"
        self.jobs.mkdir(mode=0o700)
        (self.root / "a.png").write_bytes(b"png source")
        self.plan = {"clips": [{"file": "a.png", "frames": 24}]}
        self.inputs = {"a.png": sha(b"png source")}
        self.event("media", plan=self.plan, input_sha256=self.inputs)
        self.key = sha(json.dumps([self.plan, self.inputs], sort_keys=True).encode())
        self.legacy = sha(json.dumps(self.plan, sort_keys=True).encode())

    def event(self, kind, revision=1, **payload):
        with closing(sqlite3.connect(self.root / "ledger.sqlite")) as db, db:
            db.execute(
                "INSERT INTO events(project,revision,kind,payload) VALUES(1,?,?,?)",
                (revision, kind, json.dumps(payload)),
            )

    def job(self, name="p1-r1", events=("start", "failed"), work=None, receipt=None, age=OLD):
        folder = self.jobs / name
        folder.mkdir(mode=0o700)
        (folder / "lock").touch()
        lines = [json.dumps(dict(time=age, event=event)) for event in events]
        (folder / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf8")
        if work is not None:
            (folder / "work-x").mkdir()
            (folder / "work-x/review.mp4").write_bytes(work)
            os.utime(folder / "work-x/review.mp4", (age, age))
            os.utime(folder / "work-x", (age, age))
        if receipt:
            (folder / "ready.json").write_text(json.dumps(receipt), encoding="utf8")
        return folder

    def receipt(self, data=b"movie", key=None):
        return dict(key=key or self.key, name="out.mp4", sha256=sha(data))

    def scan(self):
        before = snapshot(self.base)
        report = recovery.inventory(self.root)
        self.assertEqual(snapshot(self.base), before, "inventory changed the workspace")
        return report

    def states(self, report):
        return {item["path"]: item["state"] for item in report["items"]}

    def advice(self, report):
        return {item["path"]: item["advice"] for item in report["items"]}


class Inventory(Fixture):
    def test_abandoned_partial_encode_is_the_only_cleanup_candidate(self):
        self.job(events=("start",), work=b"partial")
        report = self.scan()
        self.assertEqual(self.states(report)[".jobs/p1-r1/work-x"], "partial_encode")
        self.assertEqual(self.advice(report)[".jobs/p1-r1/work-x"], "cleanup_candidate")
        self.assertEqual(self.advice(report)["a.png"], "keep")
        self.assertEqual(self.states(report)["a.png"], "plan_asset")
        self.assertEqual(report["jobs"][0]["state"], "interrupted")
        self.assertEqual(report["reclaimable_bytes"], 7)
        self.assertTrue(report["approval_required"])

    def test_active_lock_is_seen_without_taking_it(self):
        folder = self.job(events=("start",), work=b"partial")
        with (folder / "lock").open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            report = self.scan()
        self.assertEqual(report["jobs"][0]["state"], "active")
        self.assertEqual(self.advice(report)[".jobs/p1-r1/work-x"], "keep")

    def test_unreadable_lock_table_is_not_treated_as_idle(self):
        self.job(events=("start",), work=b"partial")
        report = recovery.inventory(self.root, locks=None)
        self.assertEqual(report["jobs"][0]["state"], "unknown")
        self.assertEqual(self.advice(report)[".jobs/p1-r1/work-x"], "review")

    def test_recent_partial_is_not_offered(self):
        self.job(events=("start",), work=b"partial", age=time.time())
        self.assertEqual(self.advice(self.scan())[".jobs/p1-r1/work-x"], "review")

    def test_verified_staged_file_is_kept(self):
        self.job(events=("start",), work=b"movie", receipt=self.receipt())
        report = self.scan()
        self.assertEqual(self.states(report)[".jobs/p1-r1/work-x"], "verified_staged")
        self.assertEqual(self.advice(report)[".jobs/p1-r1/work-x"], "keep")
        self.assertEqual(report["jobs"][0]["receipt"], "recoverable_staged")

    def test_linked_output_without_ledger_event_is_kept(self):
        self.job(receipt=self.receipt())
        (self.root / "out.mp4").write_bytes(b"movie")
        report = self.scan()
        self.assertEqual(self.states(report)["out.mp4"], "uncommitted_output")
        self.assertEqual(self.advice(report)["out.mp4"], "keep")
        self.assertEqual(report["jobs"][0]["receipt"], "recoverable_final")

    def test_committed_output_and_later_damage(self):
        self.job(events=("start", "finish"), receipt=self.receipt())
        (self.root / "out.mp4").write_bytes(b"movie")
        self.event("render", filename="out.mp4", sha256=sha(b"movie"))
        report = self.scan()
        self.assertEqual(self.states(report)["out.mp4"], "committed_output")
        self.assertEqual(report["jobs"][0]["receipt"], "committed")
        self.assertEqual(report["problems"], [])
        (self.root / "out.mp4").write_bytes(b"other")
        report = self.scan()
        self.assertEqual(self.states(report)["out.mp4"], "checksum_conflict")
        self.assertEqual(self.advice(report)["out.mp4"], "review")
        self.assertIn("output_checksum", [p["code"] for p in report["problems"]])
        (self.root / "out.mp4").unlink()
        self.assertIn("output_missing", [p["code"] for p in self.scan()["problems"]])

    def test_changed_and_missing_sources(self):
        (self.root / "a.png").write_bytes(b"edited")
        report = self.scan()
        self.assertEqual(self.states(report)["a.png"], "checksum_conflict")
        self.assertIn("asset_checksum", [p["code"] for p in report["problems"]])
        (self.root / "a.png").unlink()
        self.assertIn("asset_missing", [p["code"] for p in self.scan()["problems"]])

    def test_receipt_variants(self):
        folder = self.job(receipt=self.receipt(key=self.legacy))
        self.assertEqual(self.scan()["jobs"][0]["receipt"], "legacy_key")
        (folder / "ready.json").write_text(json.dumps(self.receipt(key="f" * 64)))
        self.assertEqual(self.scan()["jobs"][0]["receipt"], "conflict")
        (folder / "ready.json").write_text("{broken")
        self.assertEqual(self.scan()["jobs"][0]["receipt"], "malformed")

    def test_job_without_ledger_project_is_detached_and_never_cleanup(self):
        self.job(name="p9-r1", events=("start",), work=b"partial")
        report = self.scan()
        self.assertEqual(report["jobs"][0]["project"], "detached")
        self.assertEqual(self.advice(report)[".jobs/p9-r1/work-x"], "review")

    def test_symlinks_are_reported_not_followed(self):
        secret = self.base / "outside.mp4"
        secret.write_bytes(b"outside")
        (self.root / "link.mp4").symlink_to(secret)
        folder = self.job()
        (folder / "work-link").symlink_to(self.base)
        report = self.scan()
        self.assertEqual(self.states(report)["link.mp4"], "symlink")
        self.assertEqual(self.states(report)[".jobs/p1-r1/work-link"], "symlink")
        self.assertNotIn(sha(b"outside"), json.dumps(report))
        self.assertNotIn("cleanup_candidate", self.advice(report).values())

    def test_hard_linked_partial_is_kept_for_review(self):
        folder = self.job(events=("start",), work=b"partial")
        os.link(folder / "work-x/review.mp4", self.root / "kept.mp4")
        report = self.scan()
        self.assertEqual(self.advice(report)[".jobs/p1-r1/work-x"], "review")
        self.assertEqual(self.states(report)["kept.mp4"], "unreferenced")
        self.assertEqual(self.advice(report)["kept.mp4"], "review")

    def test_complete_encode_without_receipt_needs_review(self):
        movie = b"\0\0\0\x10ftypisom\0\0\0\0" + b"\0\0\0\x08moov" + b"\0\0\0\x09mdatx"
        self.job(events=("start",), work=movie)
        report = self.scan()
        self.assertEqual(self.states(report)[".jobs/p1-r1/work-x"], "complete_unverified")
        self.assertEqual(self.advice(report)[".jobs/p1-r1/work-x"], "review")

    def test_staged_file_known_to_another_job_is_kept(self):
        self.job(events=("start",), work=b"movie")
        self.job(name="p1-r2", receipt=self.receipt())
        self.assertEqual(self.advice(self.scan())[".jobs/p1-r1/work-x"], "keep")

    @unittest.skipIf(os.geteuid() == 0, "root ignores permissions")
    def test_unreadable_folder_is_reported_and_never_copied_as_empty(self):
        hidden = self.root / "extras"
        hidden.mkdir()
        (hidden / "master.mov").write_bytes(b"original")
        hidden.chmod(0)
        self.addCleanup(hidden.chmod, 0o700)
        report = recovery.inventory(self.root)
        self.assertIn("unreadable", [p["code"] for p in report["problems"]])
        self.assertFalse(report["complete"])
        with self.assertRaises(OSError):
            recovery.copy(self.root, self.base / "copy")
        self.assertFalse((self.base / "copy").exists())

    def test_unexpected_content_in_work_directory_needs_review(self):
        folder = self.job(events=("start",), work=b"partial")
        (folder / "work-x/notes.txt").write_text("mine")
        self.assertEqual(self.advice(self.scan())[".jobs/p1-r1/work-x"], "review")

    def test_leftover_journal_blocks_all_cleanup_advice(self):
        self.job(events=("start",), work=b"partial")
        (self.root / "ledger.sqlite-journal").write_bytes(b"\xd9\xd5\x05\xf9 journal")
        report = self.scan()
        self.assertIn("ledger_journal", [p["code"] for p in report["problems"]])
        self.assertNotIn("cleanup_candidate", self.advice(report).values())

    def test_damaged_ledger_blocks_all_cleanup_advice(self):
        self.job(events=("start",), work=b"partial")
        (self.root / "ledger.sqlite").write_bytes(b"SQLite format 3\x00" + b"junk" * 500)
        report = self.scan()
        self.assertIn("ledger_unreadable", [p["code"] for p in report["problems"]])
        self.assertNotIn("cleanup_candidate", self.advice(report).values())

    def test_guard_protects_everything_but_reviewed_candidates(self):
        self.job(events=("start",), work=b"partial")
        result = recovery.guard(self.root, [".jobs/p1-r1/work-x", "a.png", "nope", "../ws/a.png"])
        self.assertEqual([item["protected"] for item in result], [False, True, True, True])

    def test_command_line(self):
        self.job(events=("start",), work=b"partial")
        base = [sys.executable, "-m", "production.recovery"]
        done = subprocess.run([*base, "inventory", str(self.root)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["reclaimable_bytes"], 7)
        done = subprocess.run(
            [*base, "guard", str(self.root), "a.png"], capture_output=True, text=True
        )
        self.assertEqual(done.returncode, 1)


class Copying(Fixture):
    def test_copy_is_complete_and_source_untouched(self):
        self.job(events=("start",), work=b"movie", receipt=self.receipt())
        before = snapshot(self.root)
        report = recovery.copy(self.root, self.base / "copy")
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(report["inventory"]["problems"], [])
        self.assertEqual((self.base / "copy").stat().st_mode & 0o777, 0o700)
        names = {str(p.relative_to(self.root)) for p in self.root.rglob("*")}
        copied = {str(p.relative_to(self.base / "copy")) for p in (self.base / "copy").rglob("*")}
        self.assertEqual(names, copied)
        self.assertEqual(report["ledger"], "matches")

    def test_copy_refuses_unsafe_situations(self):
        with self.assertRaisesRegex(ValueError, "exists"):
            recovery.copy(self.root, self.base)
        with self.assertRaisesRegex(ValueError, "inside"):
            recovery.copy(self.root, self.root / "copy")
        folder = self.job()
        with (folder / "lock").open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, "running"):
                recovery.copy(self.root, self.base / "copy")
        (self.root / "link").symlink_to(self.base)
        with self.assertRaisesRegex(ValueError, "symlink"):
            recovery.copy(self.root, self.base / "copy")
        self.assertFalse((self.base / "copy").exists())

    def test_interrupted_transaction_is_rolled_back_only_in_the_copy(self):
        live = self.root / "ledger.sqlite"
        writer = sqlite3.connect(live, isolation_level=None)
        writer.execute("PRAGMA cache_size=1")
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE projects SET stage='published'")
        for _ in range(400):
            writer.execute("INSERT INTO events(project,kind,payload) VALUES(1,'x',?)", ("y" * 900,))
        # What a power loss would leave: the half-written database beside its journal.
        crashed = self.base / "crashed"
        crashed.mkdir(mode=0o700)
        (crashed / "a.png").write_bytes(b"png source")
        torn = {p.name: p.read_bytes() for p in self.root.glob("ledger.sqlite*")}
        writer.rollback()
        writer.close()
        for name, data in torn.items():
            (crashed / name).write_bytes(data)
        self.assertGreater(len(torn["ledger.sqlite-journal"]), 0)
        before = snapshot(crashed)
        report = recovery.copy(crashed, self.base / "copy")
        self.assertEqual(report["ledger"], "rolled_back_in_copy")
        self.assertEqual(report["inventory"]["problems"], [])
        self.assertEqual(snapshot(crashed), before)
        with closing(sqlite3.connect(self.base / "copy/ledger.sqlite")) as db:
            self.assertEqual(db.execute("SELECT stage FROM projects").fetchone()[0], "idea")

    def test_copy_detects_file_damaged_since_backup(self):
        (self.root / "a.png").write_bytes(b"bit rot")
        report = recovery.copy(self.root, self.base / "copy")
        self.assertIn("asset_checksum", [p["code"] for p in report["inventory"]["problems"]])


@unittest.skipUnless(shutil.which("ffprobe"), "media tools required")
class RecoverFromBackup(unittest.TestCase):
    """Kill a real render, copy the workspace, then finish the job only in the copy."""

    def test_killed_render_resumes_in_copy(self):
        from test_hardening import Hardening

        helper = Hardening()
        with tempfile.TemporaryDirectory() as name:
            base = Path(name)
            helper.root = base / "ws"
            helper.root.mkdir(mode=0o700)
            args = helper.setup_media(60)
            command = [sys.executable, "-m", "production", "--root"]
            with subprocess.Popen(
                [*command, str(helper.root), *args], stderr=subprocess.DEVNULL
            ) as proc:
                for _ in range(400):
                    if list(helper.root.glob(".jobs/*/work-*/progress")):
                        break
                    time.sleep(0.02)
                proc.kill()
            for _ in range(100):
                report = recovery.inventory(helper.root)
                if report["jobs"][0]["state"] != "active":
                    break
                time.sleep(0.05)
            self.assertEqual(report["jobs"][0]["state"], "interrupted")
            before = snapshot(helper.root)
            recovery.copy(helper.root, base / "copy")
            args[-1] = str(base / "copy/request.json")
            subprocess.run(
                [*command, str(base / "copy"), *args], check=True, capture_output=True, timeout=60
            )
            self.assertEqual(snapshot(helper.root), before)
            after = recovery.inventory(base / "copy")
            self.assertEqual(after["problems"], [])
            self.assertEqual(after["jobs"][0]["receipt"], "committed")
            leftover = [i for i in after["items"] if i["state"] == "partial_encode"]
            self.assertEqual([i["advice"] for i in leftover], ["review"])


if __name__ == "__main__":
    unittest.main()
