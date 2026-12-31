"""Read-only workspace inventory, deletion guard and verified copies.

    python -m production.recovery inventory ROOT
    python -m production.recovery guard ROOT PATH ...
    python -m production.recovery copy ROOT NEW_DIRECTORY

Nothing here deletes, moves or repairs files. Cleanup advice is for a human to act on.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import time
from contextlib import closing
from pathlib import Path

from production.__main__ import STAGES
from production.rights import every
from production.worker import checksum

APPLICATION = 1498697796
MIN_AGE = 86400
OWN = {"ledger.sqlite", "worker.json", "analytics.sqlite"}
STATUSES = {"pending", "failed", "blocked", "canceled"}
RENDERED = set(list(STAGES)[list(STAGES).index("render") :])
SYSTEM = object()


def require(ok, message: str) -> None:
    if not ok:
        raise ValueError(message)


def workspace(root: Path) -> Path:
    root = Path(root).absolute()
    require(".." not in root.parts, "use direct workspace path")
    require(not any(p.is_symlink() for p in (root, *root.parents)), "symlink in workspace path")
    require(root.is_dir(), "missing workspace")
    return root


def held_inodes() -> dict[int, str] | None:
    """Inodes with any lock, from the kernel table. Taking a lock to test it could stop a job.

    Device numbers are ignored because some filesystems report them differently. A chance
    inode collision therefore looks active, which errs toward keeping files.
    """
    try:
        text = Path("/proc/locks").read_text(encoding="ascii")
    except OSError:
        return None
    return {
        int(inode): pid for pid, inode in re.findall(r"\s(-?\d+) [0-9a-f]+:[0-9a-f]+:(\d+)\s", text)
    }


def open_ledger(path: Path) -> sqlite3.Connection:
    with path.open("rb") as stream:
        header = stream.read(20)
    require(header.startswith(b"SQLite format 3\x00"), "not a database")
    # A read-only connection to a WAL database may still create side files.
    require(header[18:20] == b"\x01\x01", "unexpected journal mode")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def read_ledger(root: Path, problems: list) -> dict | None:
    path = root / "ledger.sqlite"

    def problem(code, detail):
        problems.append({"code": code, "path": "ledger.sqlite", "detail": detail})

    if path.is_symlink() or not path.is_file():
        problem("ledger_unreadable", "missing or not a regular file")
        return None
    journal = root / "ledger.sqlite-journal"
    if journal.exists() and journal.stat().st_size:
        problem("ledger_journal", "write in progress or interrupted, copy before opening")
        return None
    try:
        with closing(open_ledger(path)) as db:
            db.execute("BEGIN")
            require(
                db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION, "foreign database"
            )
            checked = [row[0] for row in db.execute("PRAGMA integrity_check")]
            require(checked == ["ok"], "integrity check failed")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                problem("ledger_references", "broken foreign key")
            projects = {row["id"]: dict(row) for row in db.execute("SELECT * FROM projects")}
            events = []
            for row in db.execute("SELECT * FROM events ORDER BY id"):
                event = dict(row)
                event["payload"] = json.loads(row["payload"])
                events.append(event)
    except (sqlite3.Error, ValueError, OSError, TypeError) as error:
        problem("ledger_unreadable", str(error)[:200])
        return None
    ledger: dict = {"projects": projects, "media": {}, "render": {}}
    for event in events:
        if event["kind"] in ("media", "render") and isinstance(event["payload"], dict):
            ledger[event["kind"]][event["project"], event["revision"]] = event["payload"]
    for pid, project in projects.items():
        if project["stage"] not in STAGES or project["status"] not in STATUSES:
            problem("project_state", f"project {pid} has an unknown stage or status")
        elif project["stage"] in RENDERED and (pid, project["revision"]) not in ledger["render"]:
            problem("render_event_missing", f"project {pid} is past rendering without a record")
    return ledger


def current(ledger: dict, key: tuple[int, int]) -> bool:
    project = ledger["projects"].get(key[0])
    return bool(project and project["revision"] == key[1] and project["status"] != "canceled")


def evidence_files(media: dict) -> dict[str, str]:
    """Supporting licence documents named by rights records, at any component depth."""
    found: dict[str, str] = {}
    for record in every(media.get("provenance")):
        evidence = record.get("evidence")
        for item in evidence if isinstance(evidence, list) else []:
            if (
                isinstance(item, dict)
                and isinstance(item.get("file"), str)
                and isinstance(item.get("sha256"), str)
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,150}", item["file"])
            ):
                found[item["file"]] = item["sha256"]
    return found


def pairs(value) -> list[tuple[str, str]]:
    if not isinstance(value, dict):
        return []
    return [(k, v) for k, v in value.items() if isinstance(v, str) and Path(k).name == k]


def last_event(folder: Path) -> tuple[str | None, float | None]:
    path = folder / "events.jsonl"
    if path.is_symlink() or not path.is_file():
        return None, None
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 65536))
        lines = stream.read().splitlines()
    for line in reversed(lines):
        try:
            event = json.loads(line)
            if event["event"] in ("start", "finish", "failed"):
                return event["event"], event["time"]
        except (ValueError, KeyError, TypeError):
            continue
    return None, None


def read_receipt(folder: Path) -> dict | None:
    path = folder / "ready.json"
    if not path.exists() and not path.is_symlink():
        return None
    try:
        require(not path.is_symlink() and path.stat().st_size < 65536, "unsafe receipt")
        data = json.loads(path.read_text(encoding="utf8"))
        require(all(isinstance(data[k], str) for k in ("key", "name", "sha256")), "bad receipt")
        require(Path(data["name"]).name == data["name"], "unsafe name")
        return data
    except (ValueError, OSError, KeyError, TypeError):
        return {}


def size_of(path: Path) -> int:
    if path.is_symlink() or not path.is_dir():
        return path.lstat().st_size
    return sum(p.lstat().st_size for p in walk(path) if p.is_symlink() or not p.is_dir())


def walk(root: Path) -> list[Path]:
    """Every path below root. Raises on an unreadable folder, unlike Path.rglob."""

    def stop(error):
        raise error

    found = []
    for folder, folders, files in os.walk(root, onerror=stop):
        found += [Path(folder, name) for name in (*folders, *files)]
    return sorted(found)


def inventory(root: Path, locks=SYSTEM, now: float | None = None) -> dict:
    """Classify files and jobs without writing or locking anything."""
    root = workspace(root)
    now = time.time() if now is None else now
    held = held_inodes() if locks is SYSTEM else locks
    problems: list[dict] = []
    items: list[dict] = []
    jobs: list[dict] = []
    ledger = read_ledger(root, problems)
    hashes: dict[Path, str] = {}

    def sha(path: Path) -> str:
        if path not in hashes:
            try:
                hashes[path] = checksum(path)
            except OSError:
                unreadable(path)
                hashes[path] = "unreadable"
        return hashes[path]

    def unreadable(path: Path) -> None:
        entry = {"code": "unreadable", "path": str(path.relative_to(root))}
        entry["detail"] = "permission or read error"
        if entry not in problems:
            problems.append(entry)

    def add(path: Path, state: str, advice: str, reason: str) -> None:
        try:
            size = size_of(path)
        except OSError:
            unreadable(path)
            size, state, advice, reason = 0, "unreadable", "review", "could not be read"
        items.append(
            {
                "path": str(path.relative_to(root)),
                "state": state,
                "advice": advice,
                "reason": reason,
                "bytes": size,
            }
        )

    # Expected checksums by name. The newest revision decides whether a mismatch is a problem.
    outputs: dict[str, set[str]] = {}
    assets: dict[str, set[str]] = {}
    documents: dict[str, set[str]] = {}
    known = ledger or {"projects": {}, "media": {}, "render": {}}
    for key, payload in known["render"].items():
        name, value = payload.get("filename"), payload.get("sha256")
        if isinstance(name, str) and isinstance(value, str):
            outputs.setdefault(name, set()).add(value)
            check_file(root, name, value, "output", current(known, key), problems, sha)
    for key, payload in known["media"].items():
        for name, value in pairs(payload.get("input_sha256")):
            assets.setdefault(name, set()).add(value)
            check_file(root, name, value, "asset", current(known, key), problems, sha)
        for name, value in evidence_files(payload).items():
            documents.setdefault(name, set()).add(value)
            check_file(root, name, value, "evidence", current(known, key), problems, sha)

    receipts: dict[str, str] = {}
    accepted = {v for group in (outputs, assets, documents) for vs in group.values() for v in vs}
    for payload in known["media"].values():
        for record in every(payload.get("provenance")):
            if isinstance(record.get("sha256"), str):
                accepted.add(record["sha256"])
    base = root / ".jobs"
    folders = []
    if base.is_symlink():
        add(base, "symlink", "review", "never followed")
    elif base.is_dir():
        folders = [p for p in sorted(base.iterdir()) if not re.fullmatch(r"slot-\d+", p.name)]
    for folder in folders:
        receipt = None if folder.is_symlink() or not folder.is_dir() else read_receipt(folder)
        if receipt:
            receipts[receipt["name"]] = receipt["sha256"]
            accepted.add(receipt["sha256"])
    for folder in folders:
        if folder.is_symlink() or not folder.is_dir():
            add(folder, "symlink" if folder.is_symlink() else "unreferenced", "review", "not a job")
            continue
        jobs.append(inspect_job(root, folder, known, ledger is not None, held, sha))
        for path in sorted(folder.iterdir()):
            if path.is_symlink():
                add(path, "symlink", "review", "never followed")
            elif path.name in ("lock", "events.jsonl", "ready.json"):
                continue
            elif path.is_dir() and path.name.startswith("work-"):
                add(path, *judge_work(path, jobs[-1], accepted, ledger, now, sha))
            else:
                add(path, "unreferenced", "review", "not created by a known step")

    for path in sorted(root.iterdir()):
        if path.name in OWN | {".jobs"} and not path.is_symlink():
            continue
        if path.is_symlink():
            add(path, "symlink", "review", "never followed")
        elif not path.is_file():
            add(path, "unreferenced", "review", "directory outside the workflow")
        elif path.name in outputs:
            good = sha(path) in outputs[path.name]
            judge(add, path, good, "committed_output", "recorded in the ledger")
        elif path.name in assets:
            judge(add, path, sha(path) in assets[path.name], "plan_asset", "source of a revision")
        elif path.name in documents:
            good = sha(path) in documents[path.name]
            judge(add, path, good, "rights_evidence", "supports a rights record")
        elif path.name in receipts:
            good = sha(path) == receipts[path.name]
            judge(add, path, good, "uncommitted_output", "verified, resume the render step")
        else:
            add(path, "unreferenced", "review", "unknown to the ledger, may be original material")

    return {
        "root": str(root),
        "complete": ledger is not None
        and held is not None
        and not any(problem["code"] == "unreadable" for problem in problems),
        "problems": problems,
        "jobs": jobs,
        "items": items,
        "reclaimable_bytes": sum(i["bytes"] for i in items if i["advice"] == "cleanup_candidate"),
        "approval_required": True,
        "note": "No files were changed. Deleting any candidate needs explicit human approval.",
    }


def judge(add, path: Path, good: bool, state: str, reason: str) -> None:
    if good:
        add(path, state, "keep", reason)
    else:
        add(path, "checksum_conflict", "review", f"expected {state} but content differs")


def check_file(root, name, expected, kind, live, problems, sha) -> None:
    path = root / name
    if not live or Path(name).name != name:
        return
    if path.is_symlink() or not path.is_file():
        problems.append({"code": f"{kind}_missing", "path": name, "detail": "needed by ledger"})
    elif sha(path) != expected:
        problems.append({"code": f"{kind}_checksum", "path": name, "detail": "content differs"})


def inspect_job(root: Path, folder: Path, ledger: dict, readable: bool, held, sha) -> dict:
    match = re.fullmatch(r"p(\d+)-r(\d+)", folder.name)
    key = (int(match[1]), int(match[2])) if match else (0, 0)
    event, seen = last_event(folder)
    lock = folder / "lock"
    if held is None:
        state = "unknown"
    elif lock.exists() and not lock.is_symlink() and lock.stat().st_ino in held:
        state = "active"
    else:
        state = {"start": "interrupted", "finish": "finished", "failed": "failed"}.get(
            event or "", "unknown"
        )
    project = ledger["projects"].get(key[0])
    if not readable:
        relation = "unknown"
    elif not project or key[1] > project["revision"]:
        relation = "detached"
    else:
        relation = project["status"] if project["revision"] == key[1] else "old_revision"
    return {
        "job": folder.name,
        "state": state,
        "last_event_time": seen,
        "project": relation,
        **judge_receipt(root, folder, key, ledger, sha),
    }


def judge_receipt(root: Path, folder: Path, key, ledger: dict, sha) -> dict:
    receipt = read_receipt(folder)
    if receipt is None:
        return {"receipt": "none", "key_format": None}
    if not receipt:
        return {"receipt": "malformed", "key_format": None}
    media = ledger["media"].get(key, {})
    form = "unknown"
    if "plan" in media:
        plan, sources = media["plan"], media.get("input_sha256")
        for name, value in (("current", [plan, sources]), ("legacy", plan)):
            text = json.dumps(value, sort_keys=True)
            if hashlib.sha256(text.encode()).hexdigest() == receipt["key"]:
                form = name
    render = ledger["render"].get(key, {})
    target = root / receipt["name"]
    if (render.get("filename"), render.get("sha256")) == (receipt["name"], receipt["sha256"]):
        state = "committed"
    elif not media:
        state = "detached"
    elif form == "legacy":
        state = "legacy_key"
    elif form == "unknown" or target.is_symlink():
        state = "conflict"
    elif target.exists():
        good = target.is_file() and sha(target) == receipt["sha256"]
        state = "recoverable_final" if good else "conflict"
    else:
        staged = [
            path
            for path in folder.glob("work-*/review.mp4")
            if not path.is_symlink() and not path.parent.is_symlink() and path.is_file()
        ]
        good = any(sha(path) == receipt["sha256"] for path in staged)
        state = "recoverable_staged" if good else "output_lost"
    return {"receipt": state, "key_format": form}


def judge_work(path: Path, job: dict, accepted: set, ledger, now: float, sha):
    """Return state, advice and reason. Anything uncertain is review, never cleanup."""
    try:
        files = list(path.iterdir())
    except OSError:
        return "unreadable", "review", "could not be read"
    regular = [f for f in files if stat.S_ISREG(f.lstat().st_mode)]
    if job["state"] == "active":
        return "in_use", "keep", "a running job holds the lock"
    if any(sha(f) in accepted for f in regular):
        return "verified_staged", "keep", "matches a receipt or ledger checksum"
    if any(sha(f) == "unreadable" for f in regular):
        return "unreadable", "review", "could not be read"
    if any(finished(f) for f in regular):
        return "complete_unverified", "review", "playable encode that was never verified"
    reasons = []
    if job["state"] == "unknown":
        reasons.append("job state unknown")
    if ledger is None:
        reasons.append("ledger not readable")
    if job["project"] in ("detached", "unknown"):
        reasons.append("no matching project")
    if job["receipt"] in ("malformed", "conflict", "legacy_key", "output_lost", "detached"):
        reasons.append(f"receipt is {job['receipt']}")
    if len(regular) != len(files) or {f.name for f in files} - {"review.mp4", "progress"}:
        reasons.append("unexpected content")
    if any(f.lstat().st_nlink > 1 for f in regular):
        reasons.append("shared with another path")
    if now - max(p.lstat().st_mtime for p in (path, *files)) < MIN_AGE:
        reasons.append("changed within 24 hours")
    if reasons:
        return "partial_encode", "review", ", ".join(reasons)
    return "partial_encode", "cleanup_candidate", "unfinished encode, cannot be resumed"


def finished(path: Path) -> bool:
    """An MP4 gets its index, the moov atom, only when encoding ends."""
    with path.open("rb") as stream:
        end, position = path.stat().st_size, 0
        while position + 8 <= end:
            stream.seek(position)
            header = stream.read(16)
            if header[4:8] == b"moov":
                return True
            size = int.from_bytes(header[:4], "big")
            if size == 1:
                size = int.from_bytes(header[8:16], "big")
            if size < 8:
                return False
            position += size
    return False


def guard(root: Path, names: list[str]) -> list[dict]:
    """Say whether each path is protected. Only exact cleanup candidates are not."""
    found = {item["path"]: item for item in inventory(root)["items"]}
    result = []
    for name in names:
        item = found.get(name)
        result.append(
            {
                "path": name,
                "protected": not item or item["advice"] != "cleanup_candidate",
                "reason": item["reason"] if item else "not an exact inventory path",
            }
        )
    return result


def listing(root: Path) -> dict[str, tuple]:
    found = {}
    for path in walk(root):
        info = path.lstat()
        require(not path.is_symlink(), "symlink in workspace, copy refused")
        require(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode), "special file refused")
        size = 0 if path.is_dir() else info.st_size
        found[str(path.relative_to(root))] = (path.is_dir(), size, info.st_mtime_ns, info.st_ino)
    return found


def dump(db: sqlite3.Connection) -> str:
    digest = hashlib.sha256()
    for line in db.iterdump():
        digest.update(line.encode() + b"\n")
    return digest.hexdigest()


def copy_database(source: Path, target: Path) -> str:
    journal = source.with_name(source.name + "-journal")
    if journal.exists() and journal.stat().st_size:
        # Interrupted transaction. SQLite rolls it back in the copy, never in the original.
        held = held_inodes()
        require(held is not None and source.stat().st_ino not in held, "database is in use")
        for path in (source, journal):
            shutil.copy2(path, target.with_name(path.name))
        with closing(sqlite3.connect(target)) as db:
            state = db.execute("PRAGMA integrity_check").fetchone()[0]
        require(state == "ok", "database damaged, use an earlier backup")
        return "rolled_back_in_copy"
    with closing(open_ledger(source)) as origin, closing(sqlite3.connect(target)) as made:
        origin.execute("BEGIN")
        state = origin.execute("PRAGMA integrity_check").fetchone()[0]
        require(state == "ok", "database damaged, use an earlier backup")
        origin.backup(made)
        same = dump(origin) == dump(made)
    require(same, "database copy differs")
    shutil.copystat(source, target)
    return "matches"


def copy(source: Path, target: Path) -> dict:
    """Copy an idle workspace, verify every file, then inspect only the copy."""
    source, target = workspace(source), Path(target).absolute()
    require(".." not in target.parts and not target.is_symlink(), "use direct target path")
    require(not target.exists(), "target already exists")
    require(source not in target.parents, "target is inside the source workspace")
    workspace(target.parent)
    before = listing(source)
    held = held_inodes()
    require(held is not None, "cannot confirm that jobs are idle")
    for name, (_, _, _, inode) in before.items():
        if name.startswith(".jobs/"):
            require(inode not in (held or {}), "a job is running, copy refused")
    need = sum(entry[1] for entry in before.values())
    require(shutil.disk_usage(target.parent).free > need + (1 << 30), "not enough free space")
    databases = {name for name in before if re.fullmatch(r"[^/]+\.sqlite", name)}
    skipped = {name + "-journal" for name in databases}
    result: dict = {"source": str(source), "copy": str(target), "bytes": need, "files": 0}
    target.mkdir(mode=0o700)
    try:
        for name, (is_dir, *_) in before.items():
            path, made = source / name, target / name
            if is_dir:
                made.mkdir(mode=0o700)
            elif name in databases:
                state = copy_database(path, made)
                result["ledger" if name == "ledger.sqlite" else name] = state
            elif name not in skipped:
                shutil.copy2(path, made)
                require(checksum(path) == checksum(made), f"copy differs {name}")
                result["files"] += 1
        for name, (is_dir, *_) in reversed(list(before.items())):
            if is_dir:
                shutil.copystat(source / name, target / name)
        require(listing(source) == before, "source changed while copying")
    except BaseException:
        shutil.rmtree(target)  # Only the directory created above.
        raise
    result["inventory"] = inventory(target)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("inventory").add_argument("root", type=Path)
    protect = actions.add_parser("guard")
    protect.add_argument("root", type=Path)
    protect.add_argument("paths", nargs="+")
    duplicate = actions.add_parser("copy")
    duplicate.add_argument("root", type=Path)
    duplicate.add_argument("target", type=Path)
    args = parser.parse_args()
    if args.action == "inventory":
        report = inventory(args.root)
        code = 1 if report["problems"] or not report["complete"] else 0
    elif args.action == "guard":
        checked = guard(args.root, args.paths)
        report = {"paths": checked}
        code = 1 if any(item["protected"] for item in checked) else 0
    else:
        report = copy(args.root, args.target)
        code = 1 if report["inventory"]["problems"] else 0
    print(json.dumps(report, indent=2))
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, sqlite3.Error) as error:
        sys.exit(f"recovery error: {error}")
