"""Studio export ingestion. All numbers are invented fixtures."""

import csv
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from production import analytics

ROOT = Path(__file__).resolve().parents[1]
HEADER = (
    "Content,Video title,Video publish time,Duration,Views,Watch time (hours),Subscribers,"
    "Impressions,Impressions click-through rate (%),Average percentage viewed (%)\n"
)
JAN = (
    HEADER
    + "Total,,,,1500,75.5,12,30000,4.2,41.0\n"
    + 'aaaaaaaaaaa,"=Bad, title","Jan 5, 2026",600,1000,50.0,10,20000,5.0,45.5\n'
    + 'bbbbbbbbbbb,Second,"Jan 12, 2026",45,400,5.5,2,10000,,38.0\n'
)
FEB = (
    HEADER
    + "Total,,,,2000,90,9,50000,4.0,40.0\n"
    + 'aaaaaaaaaaa,Renamed,"Jan 5, 2026",600,500,30.0,3,15000,3.0,44.0\n'
    + 'bbbbbbbbbbb,Second,"Jan 12, 2026",45,900,10,1,15000,6.0,\n'
    + 'ccccccccccc,Third,"Feb 2, 2026",700,600,50,5,20000,4.0,42.0\n'
)


class Analytics(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = analytics.connect(self.root)
        self.addCleanup(self.db.close)

    def file(self, text, name="t.csv"):
        path = self.root / name
        path.write_text(text, encoding="utf-8-sig")
        return path

    def load(self, text=JAN, start="2026-01-01", end="2026-01-31", collected="2026-02-03", **more):
        options = dict(channel="main", start=start, end=end, collected=collected, **more)
        return analytics.import_table(self.db, self.file(text), **options)

    def both(self):
        self.load()
        self.load(FEB, "2026-02-01", "2026-02-28", "2026-03-03")

    def test_import_and_missing_values(self):
        result = self.load()
        self.assertEqual((result["status"], result["videos"]), ("imported", 2))
        self.assertEqual(result["missing_values"], {"ctr_pct": 1})
        self.assertEqual(result["ignored_columns"], [])
        report = analytics.channel_report(self.db, "main")
        videos = {v["video"]: v for v in report["periods"][0]["videos"]}
        self.assertIsNone(videos["bbbbbbbbbbb"]["metrics"]["ctr_pct"])
        self.assertEqual(videos["aaaaaaaaaaa"]["metrics"]["views"], 1000)

    def test_same_file_is_skipped_even_when_renamed(self):
        self.load()
        again = analytics.import_table(
            self.db,
            self.file(JAN, "copy.csv"),
            channel="main",
            start="2026-01-01",
            end="2026-01-31",
            collected="2026-02-03",
        )
        self.assertEqual(again["status"], "duplicate")
        self.assertEqual(self.db.execute("SELECT count(*) FROM imports").fetchone()[0], 1)

    def test_same_file_for_another_period_is_refused(self):
        self.load()
        with self.assertRaisesRegex(ValueError, "already imported"):
            self.load(start="2026-02-01", end="2026-02-28", collected="2026-03-03")

    def test_conflicting_snapshot_is_refused(self):
        self.load()
        with self.assertRaisesRegex(ValueError, "different data"):
            self.load(JAN.replace("1000,50.0", "1001,50.0"))

    def test_newer_collection_replaces_older_in_reports_but_both_are_kept(self):
        self.load()
        self.load(JAN.replace("1000,50.0", "1100,50.0"), collected="2026-02-10")
        report = analytics.channel_report(self.db, "main")
        self.assertEqual(len(report["periods"]), 1)
        self.assertEqual(report["periods"][0]["collected"], "2026-02-10")
        self.assertEqual(self.db.execute("SELECT count(*) FROM imports").fetchone()[0], 2)

    def test_bad_files_change_nothing(self):
        bad = {
            "duplicate video": JAN + JAN.splitlines()[-1] + "\n",
            "unknown layout": "Name,Score\na,1\n",
            "negative": JAN.replace("1000,50.0", "-5,50.0"),
            "not a number": JAN.replace("1000,50.0", "many,50.0"),
            "short row": JAN + "ddddddddddd,x\n",
            "spreadsheet damage": JAN.replace("aaaaaaaaaaa", "1.2E+10"),
        }
        for name, text in bad.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.load(text)
        for dates in (("2026-02-01", "2026-01-01"), ("2026-01-01", "2026-02-20")):
            with self.assertRaises(ValueError):
                self.load(start=dates[0], end=dates[1])
        for table in ("imports", "videos", "metrics"):
            self.assertEqual(self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_partial_views_are_never_presented_as_a_total(self):
        no_total = "\n".join(line for line in JAN.splitlines() if not line.startswith("Total"))
        self.load(no_total, end="2026-01-28")
        blank = no_total.replace(",45,400,", ",45,,")
        self.load(blank, "2026-01-29", "2026-02-25", "2026-03-03")
        report = analytics.channel_report(self.db, "main")
        self.assertEqual(
            report["periods"][1]["totals"]["views"], {"value": 1000, "source": "partial_sum"}
        )
        self.assertEqual(
            (report["changes"][0]["comparable"], report["changes"][0]["reason"]),
            (False, "partial views"),
        )
        self.assertNotIn("views_per_day", report["changes"][0])

    def test_unlisted_views_unknown_when_a_listed_video_is_blank(self):
        self.load(JAN.replace(",45,400,", ",45,,"))
        period = analytics.channel_report(self.db, "main")["periods"][0]
        self.assertIsNone(period["unlisted_views"])

    def test_returning_to_earlier_values_is_a_new_collection(self):
        self.load(collected="2026-02-03")
        self.load(JAN.replace("1000,50.0", "900,50.0"), collected="2026-02-05")
        self.assertEqual(self.load(collected="2026-02-09")["status"], "imported")
        self.assertEqual(self.load(collected="2026-02-10")["status"], "duplicate")
        period = analytics.channel_report(self.db, "main")["periods"][0]
        self.assertEqual(period["videos"][0]["metrics"]["views"], 1000)

    def test_two_columns_for_one_metric_are_refused(self):
        lines = JAN.splitlines()
        text = [lines[0] + ",Comments added,Comments"] + [line + ",7," for line in lines[1:]]
        with self.assertRaisesRegex(ValueError, "same metric"):
            self.load("\n".join(text))

    def test_empty_database_from_interrupted_start_is_initialized(self):
        with tempfile.TemporaryDirectory() as name:
            (Path(name) / "analytics.sqlite").touch(mode=0o600)
            with closing(analytics.connect(Path(name))) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM imports").fetchone()[0], 0)

    def test_short_curve_has_no_end_value(self):
        self.load()
        analytics.import_retention(
            self.db,
            self.file("seconds,retention (%)\n0,100\n60,80\n120,60\n", "r"),
            channel="main",
            video="aaaaaaaaaaa",
            collected="2026-02-03",
        )
        row = analytics.channel_report(self.db, "main")["retention"]["videos"][0]
        self.assertEqual((row["at_30s_pct"], row["at_half_pct"], row["end_pct"]), (90, None, None))

    def test_unknown_columns_are_reported(self):
        lines = JAN.splitlines()
        text = "\n".join([lines[0] + ",New thing"] + [line + ",7" for line in lines[1:]])
        self.assertEqual(self.load(text)["ignored_columns"], ["New thing"])

    def test_row_limit_is_flagged(self):
        rows = [f'v{i:010d},T,"Jan 5, 2026",60,1,1,0,10,1,50' for i in range(500)]
        result = self.load(HEADER + "\n".join(rows) + "\n")
        self.assertIn("possibly_truncated", result["warnings"])
        period = analytics.channel_report(self.db, "main")["periods"][0]
        self.assertTrue(period["possibly_truncated"])
        self.assertEqual(period["totals"]["views"]["source"], "partial_sum")

    def test_channel_totals_prefer_export_and_expose_unlisted(self):
        self.both()
        jan, feb = analytics.channel_report(self.db, "main")["periods"]
        self.assertEqual(jan["totals"]["views"], {"value": 1500, "source": "export_total"})
        self.assertEqual(jan["unlisted_views"], 100)
        self.assertEqual(feb["unlisted_views"], 0)
        no_total = "\n".join(line for line in JAN.splitlines() if not line.startswith("Total"))
        self.load(no_total, "2025-12-01", "2025-12-31", "2026-01-02")
        first = analytics.channel_report(self.db, "main")["periods"][0]
        self.assertEqual(first["totals"]["views"], {"value": 1400, "source": "sum_of_listed"})
        # Click-through is a ratio. A sum or an unweighted mean would be wrong.
        self.assertEqual(first["totals"]["ctr_pct"], {"value": None, "source": "unavailable"})

    def test_changes_need_adjacent_equal_length_periods(self):
        self.load(start="2026-01-01", end="2026-01-28")
        self.load(FEB, "2026-01-29", "2026-02-25", "2026-03-03")
        report = analytics.channel_report(self.db, "main")
        change = report["changes"][0]
        self.assertTrue(change["comparable"])
        self.assertEqual(change["views"], {"absolute": 500, "percent": 33.33})
        self.load(FEB.replace("2000,90", "2100,90"), "2026-03-01", "2026-03-10", "2026-03-12")
        change = analytics.channel_report(self.db, "main")["changes"][1]
        self.assertEqual((change["comparable"], change["reason"]), (False, "different length"))

    def test_calendar_months_compare_as_daily_rates(self):
        self.both()
        change = analytics.channel_report(self.db, "main")["changes"][0]
        self.assertFalse(change["comparable"])
        self.assertEqual(change["views_per_day"], {"from": 48.39, "to": 71.43, "percent": 47.62})

    def test_overlapping_periods_are_marked(self):
        self.load()
        self.load(FEB, "2026-01-15", "2026-02-14", "2026-03-03")
        self.assertEqual(
            analytics.channel_report(self.db, "main")["changes"][0]["reason"], "overlap"
        )

    def test_video_history(self):
        self.both()
        video = analytics.video_report(self.db, "main", "aaaaaaaaaaa")
        self.assertEqual([p["metrics"]["views"] for p in video["periods"]], [1000, 500])
        self.assertEqual(video["title"], "Renamed")
        with self.assertRaises(ValueError):
            analytics.video_report(self.db, "main", "nope")

    def test_performance_compares_within_category_and_format(self):
        self.both()
        path = self.file(
            "video,category,format\naaaaaaaaaaa,guides,long\nccccccccccc,guides,long\n"
            "bbbbbbbbbbb,clips,short\n",
            "c.csv",
        )
        self.assertEqual(analytics.categorize(self.db, path, "main")["updated"], 3)
        groups = analytics.channel_report(self.db, "main")["categories"]
        self.assertEqual(groups["guides"]["videos"], 2)
        self.assertEqual(groups["guides"]["median_views"], 550)
        ranked = analytics.channel_report(self.db, "main")["comparisons"]
        third = next(row for row in ranked if row["video"] == "ccccccccccc")
        self.assertEqual((third["cohort"], third["cohort_size"]), ("long", 2))
        self.assertEqual(third["views_vs_cohort_median"], 1.09)
        alone = next(row for row in ranked if row["video"] == "bbbbbbbbbbb")
        self.assertIsNone(alone["views_vs_cohort_median"])

    def test_unknown_category_is_not_guessed(self):
        self.load()
        report = analytics.channel_report(self.db, "main")
        self.assertEqual(list(report["categories"]), ["uncategorized"])
        self.assertTrue(all(row["cohort"] == "unknown format" for row in report["comparisons"]))
        with self.assertRaises(ValueError):
            analytics.categorize(self.db, self.file("video,category\nzzzzzzzzzzz,x\n", "c"), "main")

    def test_publishing_frequency(self):
        self.both()
        pace = analytics.channel_report(self.db, "main")["publishing"]
        self.assertEqual(pace["by_month"], {"2026-01": 2, "2026-02": 1})
        self.assertEqual((pace["median_gap_days"], pace["longest_gap_days"]), (14, 21))
        self.assertEqual(pace["undated_videos"], 0)

    def test_retention_trend(self):
        self.both()
        curves = {
            "aaaaaaaaaaa": "seconds,retention (%)\n0,100\n20,80\n40,60\n600,30\n",
            "ccccccccccc": "seconds,retention (%)\n0,100\n20,90\n40,70\n700,40\n",
        }
        for video, text in curves.items():
            done = analytics.import_retention(
                self.db, self.file(text, video), channel="main", video=video, collected="2026-03-03"
            )
            self.assertEqual(done["points"], 4)
        trend = analytics.channel_report(self.db, "main")["retention"]
        self.assertEqual([r["at_30s_pct"] for r in trend["videos"]], [70, 80])
        self.assertEqual([r["at_half_pct"] for r in trend["videos"]], [46.07, 55.91])
        self.assertEqual(trend["missing_videos"], 1)
        again = analytics.import_retention(
            self.db,
            self.root / "aaaaaaaaaaa",
            channel="main",
            video="aaaaaaaaaaa",
            collected="2026-03-03",
        )
        self.assertEqual(again["status"], "duplicate")
        with self.assertRaisesRegex(ValueError, "unknown video"):
            analytics.import_retention(
                self.db,
                self.root / "aaaaaaaaaaa",
                channel="main",
                video="zzzzzzzzzzz",
                collected="2026-03-03",
            )

    def test_channels_do_not_mix(self):
        self.load()
        with self.assertRaises(ValueError):
            analytics.channel_report(self.db, "other")

    def test_metric_export_is_long_form_and_omits_missing(self):
        self.both()
        out = io.StringIO()
        count = analytics.export_metrics(self.db, "main", out, "csv")
        rows = list(csv.DictReader(io.StringIO(out.getvalue())))
        self.assertEqual(len(rows), count)
        self.assertEqual(
            list(rows[0]),
            "time,channel,scope,video,title,category,format,metric,value,"
            "period_start,period_end".split(","),
        )
        missing = [r for r in rows if r["video"] == "bbbbbbbbbbb" and r["metric"] == "ctr_pct"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(rows[0]["time"], "2026-01-31T00:00:00Z")
        self.db.execute("UPDATE videos SET title='=cmd()'")
        out = io.StringIO()
        analytics.export_metrics(self.db, "main", out, "csv")
        self.assertIn("'=cmd()", out.getvalue())
        out = io.StringIO()
        analytics.export_metrics(self.db, "main", out, "jsonl")
        self.assertEqual(json.loads(out.getvalue().splitlines()[0])["scope"], "channel")

    def test_command_line_and_foreign_database(self):
        self.db.close()
        path = self.file(JAN)
        base = [sys.executable, "-m", "production.analytics", "--root", str(self.root)]
        options = ["--start", "2026-01-01", "--end", "2026-01-31", "--collected", "2026-02-03"]
        run: dict = dict(cwd=ROOT, capture_output=True, text=True)
        done = subprocess.run([*base, "import", str(path), *options], **run)
        self.assertEqual(done.returncode, 0, done.stderr)
        done = subprocess.run([*base, "report"], **run)
        self.assertEqual(len(json.loads(done.stdout)["periods"]), 1)
        done = subprocess.run([*base, "export", "--format", "csv"], **run)
        self.assertTrue(done.stdout.startswith("time,channel"))
        with closing(sqlite3.connect(self.root / "analytics.sqlite")) as db:
            db.execute("PRAGMA application_id=5")
        done = subprocess.run([*base, "report"], **run)
        self.assertEqual(done.returncode, 1)
        self.assertNotIn("Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()
