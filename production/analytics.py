"""Import YouTube Studio table exports and report on a channel over time. Offline only.

    python -m production.analytics import "Table data.csv" --start 2026-01-01 --end 2026-01-31 \\
        --collected 2026-02-03
    python -m production.analytics retention curve.csv --video VIDEO_ID --collected 2026-02-03
    python -m production.analytics categorize categories.csv
    python -m production.analytics report [--video VIDEO_ID]
    python -m production.analytics export --format csv

Exports do not contain their own date range, so state it. Missing values stay missing.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from statistics import median

from production.recovery import workspace

ROOT = Path(__file__).resolve().parents[1]
APPLICATION = 1498697797
ROW_LIMIT = 500  # Studio documents this as the export limit.
VIDEO = r"[A-Za-z0-9_-]{11}"
# Ratios and averages cannot be added across videos.
ADDITIVE = {"views", "watch_hours", "subscribers", "impressions", "likes", "comments", "shares"}
SIGNED = {"subscribers"}
COLUMNS = {
    "views": "views",
    "watch time (hours)": "watch_hours",
    "subscribers": "subscribers",
    "impressions": "impressions",
    "impressions click-through rate (%)": "ctr_pct",
    "average percentage viewed (%)": "average_viewed_pct",
    "average view duration": "average_view_seconds",
    "likes": "likes",
    "comments added": "comments",
    "comments": "comments",
    "shares": "shares",
}
ABOUT = {"content", "video", "video title", "video publish time", "duration"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS imports(id INTEGER PRIMARY KEY, channel TEXT NOT NULL,
    sha256 TEXT NOT NULL, name TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
    collected TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(channel, start, end, collected));
CREATE TABLE IF NOT EXISTS videos(channel TEXT, video TEXT, title TEXT, published TEXT,
    duration REAL, category TEXT, format TEXT, updated TEXT, PRIMARY KEY(channel, video));
CREATE TABLE IF NOT EXISTS metrics(import INTEGER REFERENCES imports, video TEXT NOT NULL,
    metric TEXT NOT NULL, value REAL, PRIMARY KEY(import, video, metric));
CREATE TABLE IF NOT EXISTS retention(channel TEXT, video TEXT, sha256 TEXT, collected TEXT,
    axis TEXT, points TEXT, PRIMARY KEY(channel, video, collected),
    FOREIGN KEY(channel, video) REFERENCES videos);
CREATE VIEW IF NOT EXISTS latest_imports AS SELECT * FROM imports AS i WHERE collected =
    (SELECT max(collected) FROM imports WHERE channel=i.channel AND start=i.start AND end=i.end);
CREATE VIEW IF NOT EXISTS metric_points AS
    SELECT i.end || 'T00:00:00Z' AS time, i.channel AS channel,
        CASE m.video WHEN '' THEN 'channel' ELSE 'video' END AS scope, m.video AS video,
        v.title AS title, v.category AS category, v.format AS format, m.metric AS metric,
        m.value AS value, i.start AS period_start, i.end AS period_end
    FROM latest_imports i JOIN metrics m ON m.import=i.id
    LEFT JOIN videos v ON v.channel=i.channel AND v.video=m.video WHERE m.value IS NOT NULL;
"""


def load_tool(relative: str):
    path = ROOT / "skills" / relative
    spec = importlib.util.spec_from_file_location("analytics_" + path.stem, path)
    if spec is None or spec.loader is None:
        raise ImportError(relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


core = load_tool("yt-edit/ytcore.py")


def require(ok, message: str) -> None:
    if not ok:
        raise ValueError(message)


def connect(root: Path) -> sqlite3.Connection:
    """Open the analytics database, kept apart from the production ledger."""
    root = workspace(root)
    info = root.stat()
    require(info.st_uid == os.getuid() and not info.st_mode & 0o077, "use private workspace (0700)")
    path = root / "analytics.sqlite"
    require(not path.is_symlink(), "unsafe database")
    # Zero bytes means an earlier first run stopped before writing anything.
    fresh = not path.exists() or not path.stat().st_size
    if not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        if fresh:
            db.executescript(f"PRAGMA application_id={APPLICATION};" + SCHEMA)
        require(
            db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION, "foreign database"
        )
        db.execute("PRAGMA foreign_keys=ON")
    except BaseException:
        db.close()
        raise
    return db


def day(text: str, label: str) -> date:
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be an ISO date") from None


def published(text: str) -> str | None:
    if not text:
        return None
    for form in ("%b %d, %Y", "%B %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, form).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"unrecognized publish date {text[:40]!r}")


def amount(text: str, metric: str) -> float | None:
    if text in ("", "-", "—"):
        return None
    if ":" in text:
        require(metric in ("average_view_seconds", "duration"), f"clock value in {metric}")
        return core.clock(text)
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", text):
        text = text.replace(",", "")
    require(re.fullmatch(r"-?\d+(\.\d+)?", text), f"invalid number in {metric}")
    value = float(text)
    require(math.isfinite(value) and (value >= 0 or metric in SIGNED), f"{metric} out of range")
    return value


def parse(text: str) -> dict:
    """Read one Studio table. Rejects the whole file on the first inconsistency."""
    rows = [row for row in csv.reader(io.StringIO(text), strict=True) if row]
    header = [cell.strip() for cell in rows[0]]
    names = [cell.casefold() for cell in header]
    require(names[0] in ("content", "video"), "expected a Studio table by content")
    require("views" in names and len(set(names)) == len(names), "missing views or repeated column")
    mapped = [COLUMNS[name] for name in names if name in COLUMNS]
    require(len(set(mapped)) == len(mapped), "two columns hold the same metric")
    result: dict = {"videos": {}, "total": None, "missing": {}, "ignored": []}
    result["ignored"] = [h for h, n in zip(header, names) if n not in COLUMNS and n not in ABOUT]
    for number, row in enumerate(rows[1:], 2):
        require(len(row) == len(header), f"wrong column count at row {number}")
        cells = dict(zip(names, (cell.strip() for cell in row)))
        metrics = {
            COLUMNS[name]: amount(value, COLUMNS[name])
            for name, value in cells.items()
            if name in COLUMNS
        }
        key = row[0].strip()
        if key == "Total":
            require(result["total"] is None, "repeated total row")
            result["total"] = metrics
            continue
        require(re.fullmatch(VIDEO, key), f"invalid video id at row {number}")
        require(key not in result["videos"], f"repeated video at row {number}")
        for metric, value in metrics.items():
            if value is None:
                result["missing"][metric] = result["missing"].get(metric, 0) + 1
        result["videos"][key] = {
            "title": cells.get("video title") or None,
            "published": published(cells.get("video publish time", "")),
            "duration": amount(cells.get("duration", ""), "duration"),
            "metrics": metrics,
        }
    require(result["videos"], "no videos in export")
    return result


def import_table(db, path: Path, *, channel: str, start: str, end: str, collected: str) -> dict:
    first, last, taken = day(start, "start"), day(end, "end"), day(collected, "collected")
    require(first <= last <= taken, "expected start <= end <= collected")
    require(taken <= date.today(), "collected in the future")
    require(channel.strip(), "empty channel")
    text = core.read_text(str(path))
    digest = hashlib.sha256(text.encode()).hexdigest()
    period = (channel, first.isoformat(), last.isoformat(), taken.isoformat())
    data = parse(text)
    with db:
        db.execute("BEGIN IMMEDIATE")
        for same in db.execute(
            "SELECT * FROM imports WHERE channel=? AND sha256=?", (channel, digest)
        ):
            require(
                (same["start"], same["end"]) == period[1:3],
                f"file already imported for {same['start']} to {same['end']}",
            )
        # Values can return to an earlier state, so compare only with the previous collection.
        last_seen = db.execute(
            "SELECT id, sha256 FROM imports WHERE channel=? AND start=? AND end=? "
            "AND collected<=? ORDER BY collected DESC LIMIT 1",
            period,
        ).fetchone()
        if last_seen and last_seen["sha256"] == digest:
            return {"status": "duplicate", "import": last_seen["id"]}
        clash = db.execute(
            "SELECT id FROM imports WHERE channel=? AND start=? AND end=? AND collected=?", period
        ).fetchone()
        require(not clash, "this period and collection date already hold different data")
        cursor = db.execute(
            "INSERT INTO imports(channel,start,end,collected,sha256,name) VALUES(?,?,?,?,?,?)",
            (*period, digest, Path(path).name),
        )
        entries = [("", data["total"])] if data["total"] else []
        for video, item in data["videos"].items():
            db.execute(
                """INSERT INTO videos(channel,video,title,published,duration,updated)
                VALUES(?,?,?,?,?,?) ON CONFLICT(channel,video) DO UPDATE SET
                title=coalesce(excluded.title,title), updated=excluded.updated,
                published=coalesce(excluded.published,published),
                duration=coalesce(excluded.duration,duration)
                WHERE excluded.updated >= updated""",
                (channel, video, item["title"], item["published"], item["duration"], period[3]),
            )
            entries.append((video, item["metrics"]))
        db.executemany(
            "INSERT INTO metrics VALUES(?,?,?,?)",
            [(cursor.lastrowid, video, m, v) for video, group in entries for m, v in group.items()],
        )
    return {
        "status": "imported",
        "import": cursor.lastrowid,
        "videos": len(data["videos"]),
        "missing_values": data["missing"],
        "ignored_columns": data["ignored"],
        "warnings": ["possibly_truncated"] if len(data["videos"]) >= ROW_LIMIT else [],
    }


def import_retention(db, path: Path, *, channel: str, video: str, collected: str) -> dict:
    taken = day(collected, "collected")
    require(taken <= date.today(), "collected in the future")
    text = core.read_text(str(path))
    digest = hashlib.sha256(text.encode()).hexdigest()
    rows, axis = load_tool("yt-retention/retention.py").load_csv(str(path))
    with db:
        db.execute("BEGIN IMMEDIATE")
        known = db.execute(
            "SELECT 1 FROM videos WHERE channel=? AND video=?", (channel, video)
        ).fetchone()
        require(known, "unknown video, import a table export first")
        old = db.execute(
            "SELECT sha256, collected FROM retention WHERE channel=? AND video=? "
            "AND collected<=? ORDER BY collected DESC LIMIT 1",
            (channel, video, taken.isoformat()),
        ).fetchone()
        if old and old["sha256"] == digest:
            return {"status": "duplicate", "video": video}
        require(
            not old or old["collected"] != taken.isoformat(),
            "this collection date already holds different data",
        )
        db.execute(
            "INSERT INTO retention VALUES(?,?,?,?,?,?)",
            (channel, video, digest, taken.isoformat(), axis, json.dumps(rows)),
        )
    return {"status": "imported", "video": video, "points": len(rows), "axis": axis}


def categorize(db, path: Path, channel: str) -> dict:
    """Set categories from a file. Format is never guessed from length."""
    reader = csv.DictReader(io.StringIO(core.read_text(str(path))), strict=True)
    fields = set(reader.fieldnames or [])
    require({"video", "category"} <= fields <= {"video", "category", "format"}, "bad header")
    count = 0
    with db:
        db.execute("BEGIN IMMEDIATE")
        for row in reader:
            form = (row.get("format") or "").strip() or None
            require(form in (None, "short", "long", "live"), "format is short, long or live")
            category = (row["category"] or "").strip()
            require(category, "empty category")
            changed = db.execute(
                "UPDATE videos SET category=?, format=coalesce(?,format) "
                "WHERE channel=? AND video=?",
                (category, form, channel, row["video"]),
            )
            require(changed.rowcount == 1, f"unknown video {str(row['video'])[:20]!r}")
            count += 1
    return {"updated": count}


def percent(old, new):
    return round((new - old) * 100 / old, 2) if old else None


def length(period) -> int:
    return (day(period["end"], "end") - day(period["start"], "start")).days + 1


def load_periods(db, channel: str) -> list[dict]:
    rows = db.execute(
        "SELECT * FROM latest_imports WHERE channel=? ORDER BY start, end", (channel,)
    ).fetchall()
    require(rows, "no imports for this channel")
    videos = {
        row["video"]: dict(row)
        for row in db.execute("SELECT * FROM videos WHERE channel=?", (channel,))
    }
    periods = []
    for row in rows:
        listed: dict[str, dict] = {}
        for item in db.execute("SELECT * FROM metrics WHERE import=?", (row["id"],)):
            listed.setdefault(item["video"], {})[item["metric"]] = item["value"]
        total = listed.pop("", None)
        names = sorted({m for group in [*listed.values(), total or {}] for m in group})
        full = len(listed) >= ROW_LIMIT
        totals = {}
        for name in names:
            values = [g[name] for g in listed.values() if g.get(name) is not None]
            if total and total.get(name) is not None:
                totals[name] = {"value": total[name], "source": "export_total"}
            elif name in ADDITIVE and values:
                partial = full or len(values) < len(listed)
                source = "partial_sum" if partial else "sum_of_listed"
                totals[name] = {"value": round(sum(values), 4), "source": source}
            else:
                totals[name] = {"value": None, "source": "unavailable"}
        seen = [g["views"] for g in listed.values() if g.get("views") is not None]
        known = totals["views"]["source"] != "partial_sum" and len(seen) == len(listed)
        overall = totals["views"]["value"] if known else None
        periods.append(
            {
                "start": row["start"],
                "end": row["end"],
                "collected": row["collected"],
                "totals": totals,
                "unlisted_views": None if overall is None else overall - sum(seen),
                "possibly_truncated": full,
                "videos": [
                    {"video": key, "title": videos[key]["title"], "metrics": group}
                    for key, group in sorted(
                        listed.items(), key=lambda pair: -(pair[1].get("views") or 0)
                    )
                ],
            }
        )
    return periods


def change(old: dict, new: dict) -> dict:
    before, after = (period["totals"]["views"]["value"] for period in (old, new))
    result: dict = {"from": old["end"], "to": new["end"], "comparable": False}
    if new["start"] <= old["end"]:
        return {**result, "reason": "overlap"}
    if before is None or after is None:
        return {**result, "reason": "missing views"}
    if "partial_sum" in [period["totals"]["views"]["source"] for period in (old, new)]:
        return {**result, "reason": "partial views"}
    rates = [round(v / length(p), 2) for v, p in ((before, old), (after, new))]
    result["views_per_day"] = {
        "from": rates[0],
        "to": rates[1],
        "percent": percent(before / length(old), after / length(new)),
    }
    if length(old) != length(new):
        return {**result, "reason": "different length"}
    result["comparable"] = True
    result["views"] = {"absolute": after - before, "percent": percent(before, after)}
    return result


def publishing(videos: list[dict]) -> dict:
    dates = sorted(date.fromisoformat(v["published"]) for v in videos if v["published"])
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    months: dict[str, int] = {}
    for item in dates:
        months[item.strftime("%Y-%m")] = months.get(item.strftime("%Y-%m"), 0) + 1
    return {
        "dated_videos": len(dates),
        "undated_videos": len(videos) - len(dates),
        "by_month": months,
        "median_gap_days": median(gaps) if gaps else None,
        "longest_gap_days": max(gaps, default=None),
        "note": "Counts only videos that appear in an import.",
    }


def at(points: list, position: float | None) -> float | None:
    """Linear interpolation inside the measured range only."""
    if position is None or not points[0][0] <= position <= points[-1][0]:
        return None
    for (left, before), (right, after) in zip(points, points[1:]):
        if left <= position <= right:
            return round(before + (after - before) * (position - left) / (right - left), 2)
    return None


def retention(db, channel: str, videos: list[dict]) -> dict:
    """Newest curve per video in publication order."""
    curves = {
        row["video"]: row
        for row in db.execute(
            "SELECT * FROM retention WHERE channel=? ORDER BY collected", (channel,)
        )
    }
    rows = []
    for video in sorted(videos, key=lambda v: (v["published"] or "9999", v["video"])):
        curve = curves.get(video["video"])
        if not curve:
            continue
        points, size = json.loads(curve["points"]), video["duration"]
        percents = curve["axis"] == "percent"
        opening = (30 * 100 / size if size else None) if percents else 30
        half = 50 if percents else (size / 2 if size else None)
        length_known = 100 if percents else size
        # A curve that stops early says nothing about the end of the video.
        reached = bool(length_known) and points[-1][0] >= length_known * 0.95
        rows.append(
            {
                "video": video["video"],
                "published": video["published"],
                "collected": curve["collected"],
                "at_30s_pct": at(points, opening),
                "at_half_pct": at(points, half),
                "end_pct": points[-1][1] if reached else None,
            }
        )
    return {
        "videos": rows,
        "missing_videos": len(videos) - len(rows),
        "note": "Compare videos of similar length and format. Curves do not show causes.",
    }


def channel_report(db, channel: str) -> dict:
    periods = load_periods(db, channel)
    videos = [dict(row) for row in db.execute("SELECT * FROM videos WHERE channel=?", (channel,))]
    details = {video["video"]: video for video in videos}
    views = {
        item["video"]: item["metrics"]["views"]
        for item in periods[-1]["videos"]
        if item["metrics"].get("views") is not None
    }
    categories: dict[str, dict] = {}
    for video in videos:
        name = video["category"] or "uncategorized"
        group = categories.setdefault(name, {"videos": 0, "views": []})
        group["videos"] += 1
        if video["video"] in views:
            group["views"].append(views[video["video"]])
    for group in categories.values():
        values = group.pop("views")
        group["with_views"] = len(values)
        group["median_views"] = median(values) if values else None
    cohorts: dict[str, list[float]] = {}
    for key, value in views.items():
        cohorts.setdefault(details[key]["format"] or "unknown format", []).append(value)
    comparisons = []
    for key, value in views.items():
        cohort = details[key]["format"] or "unknown format"
        middle = median(cohorts[cohort])
        usable = len(cohorts[cohort]) > 1 and middle
        comparisons.append(
            {
                "video": key,
                "title": details[key]["title"],
                "published": details[key]["published"],
                "views": value,
                "cohort": cohort,
                "cohort_size": len(cohorts[cohort]),
                "views_vs_cohort_median": round(value / middle, 2) if usable else None,
            }
        )
    return {
        "channel": channel,
        "periods": periods,
        "changes": [change(old, new) for old, new in zip(periods, periods[1:])],
        "comparisons": comparisons,
        "categories": categories,
        "publishing": publishing(videos),
        "retention": retention(db, channel, videos),
        "notes": [
            "Comparisons and categories use the last period only.",
            "Views in one period favor videos that were live for all of it.",
            "Null means the export had no value. It never means zero.",
        ],
    }


def video_report(db, channel: str, video: str) -> dict:
    row = db.execute(
        "SELECT * FROM videos WHERE channel=? AND video=?", (channel, video)
    ).fetchone()
    require(row, "unknown video")
    history = []
    for period in load_periods(db, channel):
        found = next((v for v in period["videos"] if v["video"] == video), None)
        if found:
            history.append({**{k: period[k] for k in ("start", "end", "collected")}, **found})
    curves = db.execute(
        "SELECT collected, axis, points FROM retention WHERE channel=? AND video=? "
        "ORDER BY collected",
        (channel, video),
    )
    return {
        **dict(row),
        "periods": history,
        "retention": [dict(curve, points=json.loads(curve["points"])) for curve in curves],
    }


def export_metrics(db, channel: str, stream, form: str) -> int:
    """One row per known value, the shape a Grafana CSV or SQL source expects."""
    rows = db.execute(
        "SELECT * FROM metric_points WHERE channel=? ORDER BY time, scope, video, metric",
        (channel,),
    )
    names = [column[0] for column in rows.description]
    writer = csv.writer(stream, lineterminator="\n")
    if form == "csv":
        writer.writerow(names)
    count = 0
    for count, row in enumerate(rows, 1):  # noqa: B007
        if form == "jsonl":
            print(json.dumps(dict(row), ensure_ascii=False), file=stream)
        else:
            # A leading formula character would execute when opened as a spreadsheet.
            writer.writerow(
                [
                    "'" + cell
                    if isinstance(cell, str) and cell[:1] in "=+-@\t\r" and cell
                    else cell
                    for cell in row
                ]
            )
    return count


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--root", type=Path, default=ROOT / ".production")
    parser.add_argument("--channel", default="default")
    actions = parser.add_subparsers(dest="action", required=True)
    table = actions.add_parser("import")
    table.add_argument("file", type=Path)
    for name in ("--start", "--end", "--collected"):
        table.add_argument(name, required=True)
    curve = actions.add_parser("retention")
    curve.add_argument("file", type=Path)
    curve.add_argument("--video", required=True)
    curve.add_argument("--collected", required=True)
    actions.add_parser("categorize").add_argument("file", type=Path)
    actions.add_parser("report").add_argument("--video")
    actions.add_parser("export").add_argument("--format", choices=("csv", "jsonl"), default="csv")
    args = parser.parse_args()
    with closing(connect(args.root)) as db:
        if args.action == "export":
            export_metrics(db, args.channel, sys.stdout, args.format)
            return
        if args.action == "import":
            dates = {name: getattr(args, name) for name in ("start", "end", "collected")}
            result = import_table(db, args.file, channel=args.channel, **dates)
        elif args.action == "retention":
            result = import_retention(
                db,
                args.file,
                channel=args.channel,
                video=args.video,
                collected=args.collected,
            )
        elif args.action == "categorize":
            result = categorize(db, args.file, args.channel)
        elif args.video:
            result = video_report(db, args.channel, args.video)
        else:
            result = channel_report(db, args.channel)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error, csv.Error) as error:
        sys.exit(f"analytics error: {error}")
