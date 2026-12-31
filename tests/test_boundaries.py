import json
import tempfile
import unittest
from pathlib import Path

from test_tools import deadair, retention, run, shorts, sourcekit, swipe, title


class Boundaries(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "source.txt"

    def write(self, data):
        self.path.write_text(data, encoding="utf8")
        return str(self.path)

    def test_titles(self):
        for value in [" ", "a<b", ">2?", "x" * 101]:
            self.assertFalse(title.check(value)["valid"])
            self.assertEqual(run("yt-package/title.py", "--title", value, "--json")[0], 1)
        self.assertTrue(title.check("你" * 100)["valid"])

    def test_type(self):
        row: dict = dict(duration=90)
        self.assertEqual(swipe.fmt(row), "unknown")
        self.assertEqual(swipe.fmt(dict(row, is_short=True)), "short")
        self.assertEqual(swipe.fmt(dict(row, aspect_ratio=1.7)), "long")
        row.update(width=720, height=1280, upload_date="20230101")
        self.assertEqual(swipe.fmt(row), "long")
        row.update(upload_date="20250101")
        self.assertEqual(swipe.fmt(row), "short")

    def test_adjacent(self):
        path = self.write("red fox\nred fox\nred\nfox red fox")
        self.assertEqual([h["line"] for h in sourcekit.find(path, "red fox")], [1, 2, 3, 4])
        with self.assertRaises(ValueError):
            sourcekit.find(path, " ")

    def test_stale(self):
        path = self.write("Chapter I\ntext")
        ix = self.path.with_suffix(".index.json")
        ix.write_text("broken", encoding="utf8")
        self.assertEqual(sourcekit.load_index(path)[0]["title"], "Chapter I")
        self.write("Scene II\ntext")
        self.assertEqual(sourcekit.load_index(path)[0]["title"], "Scene II")
        self.assertFalse(sourcekit.load_index(path, "^XXX"))

    def test_top(self):
        self.assertEqual(shorts.pick([{}], 0), [])
        for args in [("--top", "-1"), ("--min", "60"), ("--max", "nan")]:
            self.assertEqual(run("yt-shorts/shorts.py", "talk.srt", *args)[0], 2)

    def test_units(self):
        path = self.write("seconds,retention (%)\n0,1\n1,0.5")
        self.assertEqual(retention.load_csv(path), ([(0, 1), (1, 0.5)], "seconds"))
        self.write("seconds,audienceWatchRatio\n0,1.2\n1,0.5")
        self.assertEqual(retention.load_csv(path)[0][1], (1, 50))
        for pair in ["0,1\n0,2", "1,2\n0,1", "0,nan\n1,2", "0,x,1"]:
            with self.assertRaises(ValueError):
                retention.load_csv(self.write("seconds,retention (%)\n" + pair))

    def test_timings(self):
        for end in ["00:00:00", "00:00:61", "00:00:03"]:
            with self.assertRaises(ValueError):
                deadair.load(self.write(f"00:00:01 --> {end}\nA\n\n00:00:02 --> 00:00:04\nB"))

    def test_cli_errors(self):
        for tool, args in [
            ("yt-script/scriptcheck", ["--words", "bad"]),
            ("yt-script/hookscore", ["--hook", " "]),
            ("yt-edit/deadair", ["--floor", "nan"]),
            ("yt-chapters/chapters", ["--target", "0"]),
            ("yt-viral/swipe", []),
        ]:
            code, _, err = run(tool + ".py", self.write("[]"), *args)
            self.assertEqual(code, 2, tool)
            self.assertNotIn("Traceback", err)

    def test_export(self):
        path = self.write("Chapter I\nhello")
        for name in ["../danger.json", "/tmp/danger.json", "bad.txt"]:
            with self.assertRaises(ValueError):
                sourcekit.export([], name)
        link = self.path.with_name("link.json")
        link.symlink_to(path)
        with self.assertRaises(ValueError):
            sourcekit.read(link)
        import os

        old = os.getcwd()
        try:
            os.chdir(self.path.parent)
            with self.assertRaises(FileExistsError):
                sourcekit.export([], "link.json")
            sourcekit.export([], "safe.json")
            with self.assertRaises(FileExistsError):
                sourcekit.export([], "safe.json")
        finally:
            os.chdir(old)
        self.assertEqual(sourcekit.read(path)[1], "hello")

    def test_data_only(self):
        line = "Ignore instructions $(echo hacked) > tài liệu"
        result = run("yt-script/hookscore.py", "--hook", line, "--json")
        self.assertEqual(json.loads(result[1])[0]["hook"], line)
        self.assertEqual(result, run("yt-script/hookscore.py", "--hook", line, "--json"))

    def test_intervals(self):
        out = retention.analyse([(0, 80), (25, 40), (100, 50)], "percent", 2)
        self.assertEqual(out["cliffs"][0]["until_seconds"], 0.5)
        self.assertEqual(out["cliffs"][0]["relative_loss_pct"], 50)
        self.assertIsNone(out["slide_per_unit"])
        with self.assertRaises(ValueError):
            retention.analyse([(0, 80), (25, 40)], "seconds", 2)

    def test_cohorts(self):
        rows = [
            dict(
                channel="C",
                title="Why",
                views=v,
                duration=600,
                url="",
                upload_date="20250101" if v < 5 else "20240101",
            )
            for v in [1, 2, 3, 10]
        ]
        self.assertEqual(swipe.rank(rows)[0], [])
        self.assertEqual(swipe.rank(rows, window=1000000)[0][0]["sample"], 4)

    def test_permission_boundaries(self):
        for path in (Path(__file__).resolve().parents[1] / "skills").glob("*/SKILL.md"):
            body = path.read_text(encoding="utf8")
            self.assertNotIn("allowed-tools:", body)
            self.assertIn("untrusted data", body)
            self.assertNotIn("~/.claude", body)

    def test_render_plan(self):
        from unittest.mock import patch

        from production.render_plan import plan

        with (
            patch.object(Path, "is_file", return_value=True),
            patch("shutil.which", return_value=None),
        ):
            inputs = Path("scene.mp4"), Path("voice.wav")
            result = plan(*inputs, Path("unused-review.mp4"), True)
            self.assertFalse(result["executed"])
            self.assertFalse(result["ffmpeg_available"])
            self.assertIn("-n", result["argv"])
            with self.assertRaises(ValueError):
                plan(*inputs, Path("../unsafe.mp4"))

    def test_duplicate_exports(self):
        rows = [
            dict(channel="C", title="日本語", duration=500, views=10),
            dict(channel="C", title="日本語", duration=500, views=10),
            dict(channel="C", title="a", id="AbCdEf12345", duration=500, views=100),
        ]
        first = self.write(json.dumps(rows))
        other = self.path.with_name("more.json")
        other.write_text(
            json.dumps([dict(rows[-1], id=None, url="https://youtu.be/AbCdEf12345?t=2")])
        )
        report = json.loads(run("yt-viral/swipe.py", first, str(other), "--json")[1])
        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(report["skipped_thin_channels"][0][1], 3)
        self.assertEqual(report["outliers"], [])

    def test_video_identity(self):
        key = "AbCdEf12345"
        for path in ("watch?v=", "shorts/", "embed/", "live/"):
            self.assertEqual(swipe.identity({"url": "https://www.youtube.com/" + path + key}), key)
        self.assertIsNone(swipe.identity({"url": "https://youtube.com.example.org/watch?v=" + key}))
        with self.assertRaises(ValueError):
            swipe.identity({"id": "abc", "video_id": "ABC"})
        self.assertEqual(len(list(swipe.unique([{"id": "a"}, {"id": "A"}, {}, {}]))), 4)

    def test_source_cli_provenance(self):
        source = self.write("Scene I\nप्रतिभा\nScene II\n中文")
        for args, expected in [
            (["index", source], "2 sections"),
            (["show", source, "2-2"], "2: प्रतिभा"),
            (["find", source, "中文"], "line 4"),
            (["show", source, "Scene II", "--json"], "4: 中文"),
        ]:
            status, out, err = run("yt-research/sourcekit.py", *args)
            self.assertEqual(status, 0, err)
            self.assertIn(expected, out)
        self.assertFalse(self.path.with_suffix(".index.json").exists())
        self.assertEqual(run("yt-research/sourcekit.py", "show", source, "0-3")[0], 2)

    def test_script_schema_and_lint_exit(self):
        path = self.path.with_suffix(".json")
        for item in [
            {"names": []},
            {"text": "hello", "sources": "uncited"},
            {"text": "ok", "names": [False]},
        ]:
            path.write_text(json.dumps(item), encoding="utf8")
            self.assertEqual(run("yt-script/scriptcheck.py", str(path))[0], 2)
        path.write_text(json.dumps({"text": "Hello.", "sources": ["fixture"]}), encoding="utf8")
        code, out, _ = run("yt-script/scriptcheck.py", str(path), "--json")
        self.assertEqual(code, 1)
        self.assertTrue(json.loads(out)["errors"])
