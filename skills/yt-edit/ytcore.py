"""Shared offline input boundaries for the skill pack."""

import csv
import math
import re
import sys
from pathlib import Path
from typing import Callable, Tuple

Cue = Tuple[float, float, str]
# Editorial heuristics, calibrated only for English. Never admission criteria.
HOOK_MEAN, HOOK_WEAKEST = 0.60, 0.40
HOOK_STRONG, HOOK_WORKABLE = 72, 55
CLIP_HOOK, CLIP_OPEN, CLIP_CLOSE = 0.45, 0.30, 0.25
TITLE_PENALTY, TITLE_BONUS = 14, 4
MAX_BYTES = 8 * 1024 * 1024


def read_text(path: str) -> str:
    source = Path(path).absolute()
    if any(p.is_symlink() for p in (source, *source.parents)) or not source.is_file():
        raise ValueError("expected regular input file without symlinks")
    with source.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("input exceeds 8 MiB")
    text = data.decode("utf-8-sig")
    if not text.strip() or "\x00" in text:
        raise ValueError("empty or binary input")
    if text.count("\n") > 200000 or any(len(line) > 65536 for line in text.splitlines()):
        raise ValueError("too many lines or line over 65536 characters")
    return text


def number(value, label: str, minimum=0, maximum=1e16) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int, str)):
        raise ValueError(f"expected numeric {label}")
    try:
        result = float(value)
    except (ValueError, OverflowError):
        raise ValueError(f"invalid {label}") from None
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise ValueError(f"{label} outside {minimum}..{maximum}")
    return result


def clock(value: str) -> float:
    if not re.fullmatch(r"(?:\d+:)?\d+:[0-5]\d(?:[.,]\d+)?", value):
        raise ValueError("expected m:ss or h:mm:ss timestamp")
    fields = value.replace(",", ".").split(":")
    if len(fields) == 3 and int(fields[1]) >= 60:
        raise ValueError("invalid minutes")
    seconds = 0.0
    for part in fields:
        seconds = seconds * 60 + float(part)
    return number(seconds, "timestamp")


def cli(main: Callable[[], None]) -> None:
    try:
        main()
    except (ValueError, OSError, csv.Error, re.error, RecursionError, OverflowError) as error:
        print(f"input error: {error}", file=sys.stderr)
        sys.exit(2)


def sibling(relative: str):
    """Load a bundled dependency by fixed path, independently of cwd and PYTHONPATH."""
    import importlib.util

    path = Path(__file__).resolve().parents[1] / relative
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"missing skill dependency {relative}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
