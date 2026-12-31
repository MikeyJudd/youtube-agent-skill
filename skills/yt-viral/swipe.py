#!/usr/bin/env python3
"""swipe.py - rank collected videos by how far each beat its OWN channel, then name the formula.

    python3 swipe.py collected.json
    python3 swipe.py collected.json --min 2.0 --json
    yt-dlp --flat-playlist -J "https://www.youtube.com/@somechannel/videos" > a.json
    python3 swipe.py a.json b.json c.json          # yt-dlp output works as-is, one file per channel

Input is either yt-dlp's JSON or a list you collected - one object per video:

    [{"channel":"Some Channel","title":"...","views":412000,"url":"...","duration":613}, ...]

Raw view counts rank channel size, not ideas. A 400k video on a 2M-subscriber channel is a normal
Tuesday; a 400k video on a channel whose median is 30k is the thing worth studying. So every video
is scored as a MULTIPLE OF ITS OWN CHANNEL'S MEDIAN, which needs at least four videos per channel
to mean anything - the tool says so rather than quietly ranking on noise.

Shorts and long videos are medianed separately. They are different audiences on the same channel,
and a Short at 2M views against a long-form median of 40k is not an outlier, it is a different
format. A video with no view count is left out rather than counted as zero, because a zero drags
the median down and inflates every multiple on that channel.

The formula comes from skills/yt-script/hooks.json, matched against the TITLE. It is a judgement
about the words on screen, not a claim about why the video worked.
"""

import argparse
import json
import os
import re
import statistics
from datetime import date
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

core = SimpleNamespace(**run_path(str(Path(__file__).resolve().parents[1] / "yt-edit/ytcore.py")))
cli, read_text, number = core.cli, core.read_text, core.number


HERE = os.path.dirname(os.path.abspath(__file__))
_classify = core.sibling("yt-script/hookscore.py").classify

SHORT_MAX = 180  # seconds. YouTube Shorts can run to three minutes.


def classify(title):
    return _classify(title)[0]


def identity(row):
    """Use case-sensitive IDs, never title or channel display names."""
    ids = set()
    for field in ("id", "video_id"):
        value = row.get(field)
        if value is not None and value != "":
            if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
                raise ValueError("invalid video ID")
            ids.add(value)
    for key in ("url", "webpage_url"):
        url = row.get(key)
        if not url:
            continue
        if not isinstance(url, str):
            raise ValueError("expected URL string")
        parsed = urlsplit(url)
        parts = parsed.path.strip("/").split("/")
        candidate = ""
        if parsed.hostname in ("youtu.be", "www.youtu.be"):
            candidate = parts[0]
        elif parsed.hostname in (
            "youtube.com",
            "www.youtube.com",
            "m.youtube.com",
            "music.youtube.com",
        ):
            if parts == ["watch"]:
                candidate = parse_qs(parsed.query, max_num_fields=100).get("v", [""])[0]
            elif len(parts) == 2 and parts[0] in ("shorts", "embed", "live"):
                candidate = parts[1]
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", candidate):
            ids.add(candidate)
    if len(ids) > 1:
        raise ValueError("conflicting video IDs")
    return next(iter(ids), None)


def unique(rows):
    seen = set()
    for row in rows:
        key = identity(row)
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        yield row


def videos(node, channel=None):
    """Flatten whatever was collected into (channel, title, views, url, duration) rows. yt-dlp nests a
    channel's tabs as playlists of entries and puts the channel name on the parent, not the video."""
    if isinstance(node, list):
        for n in node:
            yield from videos(n, channel)
        return
    if not isinstance(node, dict):
        raise ValueError("expected video object")
    ch = node.get("channel") or node.get("uploader") or node.get("playlist_uploader") or channel
    if "entries" in node or "videos" in node:
        children = node.get("entries", node.get("videos"))
        if not isinstance(children, list):
            raise ValueError("expected entries array")
        yield from videos(children, ch)
        return
    views = node.get("views", node.get("view_count"))
    if views is not None:
        if isinstance(views, str) and re.fullmatch(r"[0-9]{1,3}(,[0-9]{3})+", views):
            views = views.replace(",", "")
        views = number(views, "views")
        if not views.is_integer():
            raise ValueError("views must be whole")
    title = node.get("title")
    url = node.get("url") or node.get("webpage_url") or ""
    if not all(isinstance(x, str) and x.strip() for x in (ch, title)) or not isinstance(url, str):
        raise ValueError("expected channel and title strings and optional URL")
    if not isinstance(title, str):
        raise ValueError("invalid title")
    if len(title) > 4096:
        raise ValueError("oversized title")
    row = {
        k: node.get(k)
        for k in (
            "is_short",
            "video_type",
            "width",
            "height",
            "aspect_ratio",
            "duration",
            "upload_date",
            "published_at",
        )
    }
    row.update(video_id=identity(node), channel=ch, title=title, url=url, views=views)
    fmt(row)
    published(row)
    yield row


def published(row):
    value = row.get("upload_date") or row.get("published_at")
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("expected date string")
    if re.fullmatch(r"\d{8}", value):
        value = f"{value[:4]}-{value[4:6]}-{value[6:]}"
    return date.fromisoformat(value.split("T")[0])


def fmt(v):
    duration = v.get("duration")
    if duration is not None:
        duration = number(duration, "duration", 0.001)
    explicit = v.get("is_short")
    if explicit is not None:
        if not isinstance(explicit, bool):
            raise ValueError("is_short must be boolean")
        return "short" if explicit else "long"
    kind = v.get("video_type")
    if kind in ("short", "shorts"):
        return "short"
    if kind in ("long", "long-form"):
        return "long"
    ratio = v.get("aspect_ratio")
    if ratio is None and v.get("width") is not None and v.get("height") is not None:
        ratio = number(v["width"], "width", 1) / number(v["height"], "height", 1)
    if ratio is not None and number(ratio, "aspect ratio", 0.001) > 1:
        return "long"
    if duration and duration > SHORT_MAX:
        return "long"
    day = published(v)
    if duration and day and day < date(2024, 10, 15) and duration > 60:
        return "long"
    if not duration or not day or ratio is None or day < date(2024, 10, 15):
        return "unknown"
    return "short"


def rank(rows, lo=1.5, window=30):
    number(lo, "minimum")
    if window < 1:
        raise ValueError("positive window required")
    by: dict[tuple, list[dict]] = {}
    missing = 0
    for v in unique(rows):
        if v["views"] is None:
            missing += 1
            continue
        day = published(v)
        bucket = day.toordinal() // window if day else None
        by.setdefault((v["channel"], fmt(v), bucket), []).append(v)
    out, thin = [], []
    for (ch, kind, bucket), vids in by.items():
        if len(vids) < 4:
            thin.append((ch if kind == "unknown" else f"{ch} [{kind}s]", len(vids)))
            continue
        med = statistics.median(v["views"] for v in vids)
        if not med or kind == "unknown":
            continue
        for v in vids:
            m = v["views"] / med if med else 0
            out.append(
                {
                    "channel": ch,
                    "format": kind,
                    "title": v["title"],
                    "views": int(v["views"]),
                    "sample": len(vids),
                    "dated": bucket is not None,
                    "median": med,
                    "multiple": round(m, 2),
                    "formula": classify(v["title"]),
                    "url": v["url"],
                }
            )
    out = [r for r in out if r["multiple"] >= lo]
    out.sort(key=lambda r: -r["multiple"])
    return out, thin, missing, len(by)


def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("files", nargs="+", help="collected.json, or yt-dlp -J output, one or more")
    p.add_argument("--min", type=float, default=1.5, help="lowest multiple worth showing")
    p.add_argument("--json", action="store_true")
    p.add_argument("--window", type=int, default=30, help="publication cohort days")
    a = p.parse_args()
    rows = []
    for f in a.files:
        if not os.path.exists(f):
            p.error(f"no such file: {f}")
        rows += list(videos(json.loads(read_text(f))))
    if not rows:
        p.error("no videos")
    total = len(rows)
    rows = list(unique(rows))
    duplicates = total - len(rows)
    out, thin, missing, groups = rank(rows, a.min, a.window)
    if not a.json:
        print(
            f"{duplicates} repeated IDs excluded. {sum(fmt(v) == 'unknown' for v in rows)} unknown formats excluded, "
            f"{sum(not published(v) for v in rows)} undated. Zero medians excluded."
        )
    if a.json:
        print(
            json.dumps(
                {
                    "duplicates": duplicates,
                    "unknown_format": sum(fmt(v) == "unknown" for v in rows),
                    "undated": sum(not published(v) for v in rows),
                    "outliers": out,
                    "skipped_thin_channels": thin,
                    "missing_views": missing,
                },
                indent=1,
                ensure_ascii=False,
            )
        )
        return
    print(f"\n  {len(rows)} videos, {groups} channel groups, outliers at {a.min}x or better\n")
    for r in out[:25]:
        tag = "" if r["format"] == "video" else f"[{r['format']}] "
        print(
            f"    {r['multiple']:5.2f}x  {r['views']:>9,}  vs {r['median']:>9,} median   {r['channel'][:22]:<22} {tag}{r['title'][:52]}"
        )
        print(f"            {r['formula']} (n={r['sample']})")
    if not out:
        print("    nothing cleared the threshold - collect more per channel or lower --min")
    if thin:
        print(
            f"\n  skipped {len(thin)} group(s) with under 4 videos collected - a median off one or"
        )
        print("  two videos is not a median: " + ", ".join(f"{c} ({n})" for c, n in thin[:6]))
    if missing:
        print(
            f"\n  left out {missing} video(s) with no view count - flat listings sometimes omit it"
        )
    counts: dict[str, int] = {}
    for r in out:
        counts[r["formula"]] = counts.get(r["formula"], 0) + 1
    if counts:
        print("\n  formulas among the outliers")
        for f, n in sorted(counts.items(), key=lambda x: -x[1]):
            print(f"    {n:2d}x  {f}")
    print()


if __name__ == "__main__":
    cli(main)
