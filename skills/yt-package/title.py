#!/usr/bin/env python3
"""title.py - check a title and its thumbnail text together before the video goes live.

    python3 title.py --title "..." --thumb "THREE WORDS"
    python3 title.py titles.txt            # one per line, ranked
    python3 title.py --title "..." --json

The viewer reads both in one glance, so they are checked as a pair. The most common waste it catches
is a thumbnail that repeats the title, which spends two surfaces on one message.

Length is reported twice because the two cuts fail differently: desktop search shows about 60
characters (the end goes missing), a phone feed about 40 (the subject can go missing). YouTube
publishes neither number; both are the safe side of what fits.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
from typing import Optional, TypedDict

core = SimpleNamespace(**run_path(str(Path(__file__).resolve().parents[1] / "yt-edit/ytcore.py")))
cli, read_text, number = core.cli, core.read_text, core.number


DESKTOP, MOBILE, HARD = 60, 40, 100
VAGUE = {
    "amazing",
    "incredible",
    "insane",
    "crazy",
    "huge",
    "massive",
    "ultimate",
    "best",
    "powerful",
    "secret",
    "revolutionary",
    "mindblowing",
    "epic",
    "perfect",
    "complete",
    "everything",
}
STOP = {
    "the",
    "a",
    "an",
    "of",
    "for",
    "to",
    "in",
    "on",
    "and",
    "or",
    "is",
    "are",
    "with",
    "your",
    "you",
    "my",
    "i",
    "this",
    "that",
    "it",
    "how",
    "what",
    "why",
}


# Words in any script. An ASCII-only class saw an all-Arabic or all-Hindi title as zero words, so it
# flagged the front as filler and could never spot the thumbnail repeating the title.
def words(t):
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)*", t.casefold())


class Validation(TypedDict):
    valid: bool
    errors: list[str]
    title: str
    chars: int
    score: int
    issues: list[tuple[str, str]]
    good: list[str]


def check(title: str, thumb: Optional[str] = None) -> Validation:
    t = title.strip()
    n = len(t)
    errors = []
    if not t:
        errors.append("empty title")
    if "<" in t or ">" in t:
        errors.append("forbidden angle bracket")
    if n > HARD:
        errors.append("title exceeds 100 characters")
    issues, good = [], []
    if n > HARD:
        issues.append(("length", f"{n} characters - YouTube's hard limit is {HARD}"))
    elif n > DESKTOP:
        issues.append(("length", f"{n} characters - desktop search cuts near {DESKTOP}"))
    else:
        good.append(f"{n} characters, inside the {DESKTOP}-character desktop cut")
    if n > MOBILE:
        head = t[:MOBILE].rsplit(" ", 1)[0]
        issues.append(
            ("mobile", f'a mobile feed shows about "{head}..." - check the subject survives')
        )
    caps = [w for w in t.split() if len(w) > 2 and w.isupper()]
    if len(caps) > 2:
        issues.append(
            ("shouting", f"{len(caps)} all-caps words - two is the ceiling before it reads as spam")
        )
    elif caps:
        good.append(f"{len(caps)} all-caps word for emphasis")
    v = [w for w in words(t) if w in VAGUE]
    if v:
        issues.append(
            ("vague", f"{', '.join(sorted(set(v)))} - swap for a number, a name or a date")
        )
    nums = re.findall(r"\d[\d,.]*%?", t)
    if nums:
        good.append(f"carries a concrete figure ({', '.join(nums[:3])})")
    else:
        issues.append(
            ("no-number", "no figure - if there is a real number, name or date for this, use it")
        )
    if t.rstrip().endswith(("?", "؟", "？")):
        good.append("open question in the title")
    front = [w for w in words(t)[:3] if w not in STOP]
    if not front:
        issues.append(
            ("front-load", "the first three words are all filler - move the subject forward")
        )
    if thumb:
        tw, hw = set(words(t)) - STOP, set(words(thumb)) - STOP
        shared = tw & hw
        if shared:
            issues.append(
                (
                    "duplicate",
                    f"thumbnail repeats the title on {', '.join(sorted(shared))} - "
                    "the thumbnail should say what the title does not",
                )
            )
        else:
            good.append("thumbnail and title carry different words")
        if len(words(thumb)) > 3:
            issues.append(
                (
                    "thumb-length",
                    f"{len(words(thumb))} words on the thumbnail - three is the ceiling at feed size",
                )
            )
    score = max(0, min(100, 100 - core.TITLE_PENALTY * len(issues) + core.TITLE_BONUS * len(good)))
    return {
        "valid": not errors,
        "errors": errors,
        "title": t,
        "chars": n,
        "score": score,
        "issues": issues,
        "good": good,
    }


def show(r):
    print(f'\n  "{r["title"]}"')
    print(f"  {r['chars']} chars   score {r['score']}/100")
    for error in r["errors"]:
        print("    INVALID", error)
    for k, m in r["issues"]:
        print(f"    x  {k:<12} {m}")
    for m in r["good"]:
        print(f"    ok              {m}")


def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("file", nargs="?", help="one title per line")
    p.add_argument("--title")
    p.add_argument("--thumb", help="the words on the thumbnail")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    if a.file and a.title is not None:
        p.error("choose file or --title")
    if a.title is not None:
        rows = [check(a.title, a.thumb)]
    elif a.file and os.path.exists(a.file):
        rows = [check(line, a.thumb) for line in read_text(a.file).splitlines() if line.strip()]
    else:
        p.error(f"no such file: {a.file}" if a.file else 'give a file of titles or --title "..."')
    if not rows:
        p.error("no titles")
    rows.sort(key=lambda r: (not r["valid"], -r["score"]))
    if a.json:
        print(json.dumps(rows, indent=1, ensure_ascii=False))
    else:
        for r in rows:
            show(r)
    if any(not r["valid"] for r in rows):
        sys.exit(1)


if __name__ == "__main__":
    cli(main)
