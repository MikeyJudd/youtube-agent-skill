#!/usr/bin/env python3
"""retention.py - find where viewers leave, from a YouTube Studio audience-retention export.

    python3 retention.py retention.csv
    python3 retention.py retention.csv --transcript transcript.srt   # what was said at each drop
    python3 retention.py retention.csv --duration 612 --json         # percent axis -> drops in seconds

The file: Studio -> the video -> Analytics -> Engagement -> audience-retention chart -> the download
icon -> "Audience retention". Two columns: a position (seconds, m:ss, percent or a 0-1 ratio) and
the share still watching.

Intervals show observed changes. Causes require separate evidence.
With --transcript it prints what was being said at each drop, so you can act on it without
scrubbing through the video.
"""

import argparse
import csv
import io
import json
import os
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace

core = SimpleNamespace(**run_path(str(Path(__file__).resolve().parents[1] / "yt-edit/ytcore.py")))
cli, read_text, number = core.cli, core.read_text, core.number


def unit_of(header):
    h = header.casefold().strip()
    if h.endswith("ratio") and not h.endswith("duration"):
        return "ratio"
    if "%" in h or "percent" in h:
        return "percent"
    if "second" in h or "(s)" in h or h in ("s", "sec"):
        return "seconds"
    return None


def load_csv(path, axis=None, share=None):
    rows = []
    reader = csv.reader(io.StringIO(read_text(path)), strict=True)
    for i, fields in enumerate(reader):
        if not fields:
            continue
        if len(fields) != 2:
            raise ValueError(f"expected two columns at row {i + 1}")
        x, y = (field.strip() for field in fields)
        if i == 0 and any(c.isalpha() for c in x) and any(c.isalpha() for c in y):
            if (axis and unit_of(x) and unit_of(x) != axis) or (
                share and unit_of(y) and unit_of(y) != share
            ):
                raise ValueError("unit flags conflict with header")
            axis = axis or unit_of(x)
            share = share or unit_of(y)
            continue
        if ":" in x:
            if axis and axis != "seconds":
                raise ValueError("clock requires seconds")
            axis = "seconds"
            x = str(core.clock(x))
        if x.endswith("%"):
            axis = axis or "percent"
        if y.endswith("%"):
            share = share or "percent"
        if axis not in ("percent", "seconds", "ratio") or share not in ("percent", "ratio"):
            raise ValueError("ambiguous units, supply --axis and --share")
        if (x.endswith("%") and axis != "percent") or (y.endswith("%") and share != "percent"):
            raise ValueError("conflicting percent sign")
        pos = number(x.removesuffix("%"), "position") * (100 if axis == "ratio" else 1)
        value = number(y.removesuffix("%"), "retention") * (100 if share == "ratio" else 1)
        rows.append((pos, value))
    unit = "percent" if axis == "ratio" else axis
    validate(rows, unit)
    return rows, unit


def validate(rows, unit, dur=None):
    if dur is not None:
        number(dur, "duration", 0.001)
    if len(rows) < 2 or unit not in ("seconds", "percent"):
        raise ValueError("need two or more points with explicit axis")
    previous = -1
    for x, y in rows:
        number(x, "position", 0, 100 if unit == "percent" else dur or 1e16)
        number(y, "retention")
        if x <= previous:
            raise ValueError("positions must increase strictly")
        previous = x


RetentionPoint = tuple[float, float]


def analyse(rows: list[RetentionPoint], unit=None, dur=None, threshold=0.8, opening=30):
    validate(rows, unit, dur)
    number(threshold, "cliff threshold")
    number(opening, "opening seconds", 0.001)
    percent = unit == "percent"

    def seconds(position):
        if not percent:
            return position
        return position / 100 * dur if dur else None

    cutoff = (opening / dur * 100 if dur else 10) if percent else opening
    start, end = rows[0][1], rows[-1][1]
    early = [y for x, y in rows if x <= cutoff]
    middle = [(x, y) for x, y in rows if x >= cutoff]
    slide = None
    if len(middle) > 1:
        elapsed = middle[-1][0] - middle[0][0]
        slide = round((middle[0][1] - middle[-1][1]) / elapsed, 3)
    drops = []
    for (left, before), (right, after) in zip(rows, rows[1:]):
        loss = before - after
        if loss > threshold:
            drops.append(
                {
                    "from": left,
                    "to": right,
                    "lost": round(loss, 4),
                    "relative_loss_pct": round(loss / before * 100, 4),
                    "at_seconds": seconds(left),
                    "until_seconds": seconds(right),
                    "rate": loss / (right - left),
                }
            )
    drops.sort(key=lambda item: -item["rate"])
    result = {
        "points": len(rows),
        "axis": unit,
        "start": start,
        "end": end,
        "change_pp": end - start,
        "relative_change_pct": (end - start) / start * 100 if start else None,
        "opening_until": min(cutoff, rows[-1][0]),
        "hook_leak": round(start - min(early), 2) if len(early) >= 2 else None,
        "cliffs": drops[:5],
        "slide_per_unit": slide,
        "slide_unit": "1% of the video" if percent else "second",
    }
    json.dumps(result, allow_nan=False)
    return result


def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("csv")
    p.add_argument(
        "--transcript", help="srt, vtt or whisper json, to print what was said at each cliff"
    )
    p.add_argument(
        "--duration", type=float, help="video length in seconds, when the export is in percent"
    )
    p.add_argument("--json", action="store_true")
    p.add_argument("--axis", choices=("seconds", "percent", "ratio"))
    p.add_argument("--share", choices=("percent", "ratio"))
    p.add_argument("--threshold", type=float, default=0.8, help="minimum loss in percentage points")
    p.add_argument(
        "--opening", type=float, default=30, help="opening seconds with known time scale"
    )
    a = p.parse_args()
    if not os.path.exists(a.csv):
        p.error(f"no such file: {a.csv}")
    rows, unit = load_csv(a.csv, a.axis, a.share)
    out = analyse(rows, unit, a.duration, a.threshold, a.opening)
    cliffs, said = out["cliffs"], {}
    if a.transcript:
        if unit == "percent" and not a.duration:
            p.error("transcript requires duration for percent positions")
        load_cues = core.sibling("yt-edit/deadair.py").load
        cues = load_cues(a.transcript)
        if a.duration and cues[-1][1] > a.duration:
            p.error("captions exceed duration")
        for c in cliffs:
            if c["at_seconds"] is None:
                continue
            t = c["at_seconds"]
            near = [q[2] for q in cues if q[0] < c["until_seconds"] and q[1] > t]
            said[str(c["from"])] = " ".join(near)[:140]
    out["said"] = said
    if a.json:
        print(json.dumps(out, indent=1, ensure_ascii=False))
        return
    ys = [r[1] for r in rows]
    hook_leak = out["hook_leak"]
    print(f"\n  {a.csv}   {len(rows)} points   {ys[0]:.1f}% -> {ys[-1]:.1f}%\n")
    print("Opening decline (percentage points)", hook_leak)
    for cliff in cliffs:
        print(
            cliff["from"],
            "to",
            cliff["to"],
            unit,
            "lost",
            cliff["lost"],
            "points",
            said.get(str(cliff["from"]), ""),
        )
    print("Later loss in points per", out["slide_unit"], out["slide_per_unit"])
    print("None means insufficient samples. Test hypotheses against comparable uploads.")


if __name__ == "__main__":
    cli(main)
