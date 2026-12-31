"""Single-user offline production ledger. One transaction per command."""

import argparse
import csv
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, nullcontext
from pathlib import Path

from production import rights, worker
from production.render import RenderError

ROOT = Path(__file__).resolve().parents[1]
STAGES = {
    "idea": "topic",
    "topic_approved": "research",
    "research": "script",
    "script": "verification",
    "verification": "script_approval",
    "script_approved": "packaging",
    "packaging": "media",
    "media": "render",
    "render": "final_review",
    "final_review": "final_approval",
    "publish_eligible": "publication_approval",
    "manual_handoff": "publication_receipt",
    "published": "analytics",
    "analytics_review": "analytics",
}
GATES = {"topic", "script_approval", "final_approval", "publication_approval"}
FIELDS = {
    "research": "source edition lines brief",
    "script": "author text",
    "verification": "reviewer evidence",
    "packaging": "title description thumbnail",
    "media": "assets rights",
    "render": "filename",
    "final_review": "reviewer notes",
    "publication_receipt": "video_id uploaded_at",
    "analytics": "observed_at",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS channels(name TEXT PRIMARY KEY, config TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ideas(id INTEGER PRIMARY KEY, channel TEXT REFERENCES channels,
    topic TEXT NOT NULL, UNIQUE(channel,topic));
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY REFERENCES ideas,
    stage TEXT DEFAULT 'idea', status TEXT DEFAULT 'pending', revision INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, project INTEGER REFERENCES projects,
    revision INTEGER, kind TEXT, actor TEXT, payload TEXT, elapsed_ms INTEGER,
    created TEXT DEFAULT CURRENT_TIMESTAMP);
"""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def regular(path):
    path = Path(path).absolute()
    require(not any(p.is_symlink() for p in [path, *path.parents]), "symlink rejected")
    require(path.is_file(), "expected regular file")
    return path


def read(path):
    with regular(path).open("rb") as stream:
        raw = stream.read(1048577)
    require(len(raw) <= 1048576, "input exceeds 1 MiB")
    return raw.decode("utf-8-sig")


def strings(data, keys):
    require(isinstance(data, dict), "expected JSON object")
    for key in keys.split():
        value = data.get(key)
        require(isinstance(value, str) and value.strip(), f"missing text field {key}")


def digest(root, name):
    require(
        Path(name).name == name and name.lower().endswith((".mp4", ".mov", ".webm")),
        "expected local video basename",
    )
    hasher = hashlib.sha256()
    with regular(root / name).open("rb") as stream:
        header = stream.read(12)
        if name.lower().endswith(".webm"):
            require(header.startswith(bytes.fromhex("1a45dfa3")), "expected WebM header")
        else:
            require(header[4:8] in (b"ftyp", b"moov", b"mdat"), "expected MP4 or MOV header")
        stream.seek(0)
        for block in iter(lambda: stream.read(1048576), b""):
            hasher.update(block)
    return hasher.hexdigest()


def validate(kind, data, previous, root):
    strings(data, FIELDS[kind])
    extras = {
        "verification": {"supported"},
        "media": {"cleared", "plan", "provenance"},
        "final_review": {"watched"},
        "analytics": {"views"},
    }
    require(set(data) <= set(FIELDS[kind].split()) | extras.get(kind, set()), "unexpected fields")
    if kind == "verification":
        require(
            data["reviewer"].strip().casefold() != previous("script")["author"].strip().casefold(),
            "reviewer must differ from author",
        )
        require(data.get("supported") is True, "unresolved factual claims")
    if kind == "media":
        require(data.get("cleared") is True, "confirm rights first")
        if "plan" in data:
            from production.render import fingerprints

            require(isinstance(data["plan"], dict), "invalid media plan")
            data["input_sha256"] = fingerprints(root, data["plan"])
            if "provenance" in data:
                rights.validate(data["provenance"], data["input_sha256"])
        elif "provenance" in data:
            # An imported file is hashed at the render step. Check the shape early.
            rights.outline(data["provenance"])
    if kind == "render":
        from production.render import fingerprints, render, verify

        media = previous("media")
        if "plan" in media:
            require(fingerprints(root, media["plan"]) == media["input_sha256"], "media changed")
            data["probe"] = render(root, data["filename"], media["plan"])
            require(
                fingerprints(root, media["plan"]) == media["input_sha256"],
                "media changed during render",
            )
        else:
            digest(root, data["filename"])
            data["probe"] = verify(root / data["filename"])
        data["sha256"] = digest(root, data["filename"])
    if kind == "final_review":
        require(data.get("watched") is True, "review the entire video")
    if kind == "analytics":
        require(type(data.get("views")) is int and data["views"] >= 0, "expected nonnegative views")
    if kind in ("publication_receipt", "analytics"):
        from datetime import datetime

        field = "uploaded_at" if kind == "publication_receipt" else "observed_at"
        datetime.fromisoformat(data[field].replace("Z", "+00:00"))
    if kind == "packaging":
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(ROOT / "skills/yt-package/title.py"),
                "--title=" + data["title"],
                "--json",
            ],
            capture_output=True,
            timeout=10,
            encoding="utf8",
        )
        require(result.returncode == 0, "title validation failed")
        data["analysis"] = json.loads(result.stdout)


def execute(db, args, root):
    started = time.monotonic()
    action, pid = args.action, args.id
    if action == "init":
        require(args.channel.strip(), "empty channel")
        config = json.loads(read(args.file))
        strings(config, "audience voice style policy format workflow")
        require(len(config) == 7, "unexpected profile fields")
        require(type(config.get("budget")) is int and config["budget"] >= 0, "invalid budget")
        db.execute(
            "INSERT OR IGNORE INTO channels VALUES (?,?)", (args.channel, json.dumps(config))
        )
        saved = db.execute("SELECT config FROM channels WHERE name=?", (args.channel,)).fetchone()
        require(json.loads(saved[0]) == config, "profile exists with different settings")
        return {"channel": args.channel}
    if action in ("add", "import"):
        topics = read(args.file).splitlines() if action == "import" else [args.topic]
        require(topics, "missing ideas")
        for topic in topics:
            require(topic and topic.strip(), "empty topic")
            db.execute(
                "INSERT OR IGNORE INTO ideas(channel,topic) VALUES (?,?)",
                (args.channel, topic.strip()),
            )
    if action == "create":
        require(pid is not None, "provide idea id")
        db.execute("INSERT OR IGNORE INTO projects(id) VALUES (?)", (pid,))
    if action in ("status", "list", "export", "inspect", "add", "import", "create"):
        query = """SELECT ideas.*, stage,status,revision FROM ideas
                   LEFT JOIN projects USING(id) WHERE ? IS NULL OR ideas.id=? ORDER BY ideas.id"""
        rows = [dict(row) for row in db.execute(query, (pid, pid))]
        for row in rows:
            row["next"] = STAGES.get(row["stage"], "create")
            if action in ("inspect", "export", "status"):
                events = db.execute(
                    "SELECT * FROM events WHERE project=? ORDER BY id", (row["id"],)
                )
                row["events"] = [dict(e, payload=json.loads(e["payload"])) for e in events]
        return rows

    project = db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    require(project, "unknown project")
    stage, status, rev = project["stage"], project["status"], project["revision"]
    kind = STAGES[stage]
    if action == "run":
        return {
            "stage": stage,
            "status": status,
            "required": kind,
            "action": {"failed": "retry", "blocked": "resume", "canceled": None}.get(
                status, "approve" if kind in GATES else "advance"
            ),
            "fields": FIELDS.get(kind),
            "revision": rev,
        }

    def previous(event):
        row = db.execute(
            "SELECT payload FROM events WHERE project=? AND revision=? AND kind=?",
            (pid, rev, event),
        ).fetchone()
        require(row, f"missing {event}")
        return json.loads(row[0])

    require(status != "canceled", "project canceled")
    require(args.revision == rev and args.step == kind, "stale step or revision, check run")
    event_revision = rev
    payload: dict = {"step": kind}
    blocked: dict | None = None
    event = action
    if action == "cancel":
        status = "canceled"
    elif action == "reject":
        require(stage not in ("published", "analytics_review"), "already published")
        stage, status = "idea", "pending"
        rev += 1
    elif action == "block":
        status = "blocked"
    elif action in ("resume", "retry"):
        require(status == ("failed" if action == "retry" else "blocked"), "wrong recovery command")
        if action == "retry":
            count = db.execute(
                """SELECT count(*) FROM events WHERE project=? AND revision=?
                                AND kind='retry'""",
                (pid, rev),
            ).fetchone()[0]
            require(count < 3, "retry limit reached, reject for rework")
        status = "pending"
    else:
        require(status == "pending", "resolve status first")
        require(
            (action == "approve") == (kind in GATES), "approval gate or manual deliverable required"
        )
        if stage in ("render", "final_review", "publish_eligible", "manual_handoff"):
            render = previous("render")
            require(digest(root, render["filename"]) == render["sha256"], "render changed")
        if kind in ("final_approval", "publication_approval"):
            media = previous("media")
            if "plan" in media:
                from production.render import fingerprints

                hashes = fingerprints(root, media["plan"])
                require(hashes == media["input_sha256"], "assets changed")
            else:
                hashes = {render["filename"]: render["sha256"]}
            try:
                rights.validate(
                    media.get("provenance"),
                    hashes,
                    publishing=True,
                    root=root,
                    description=previous("packaging")["description"],
                    imported="plan" not in media,
                )
            except rights.RightsBlocked as exc:
                blocked = {"step": kind, "reason": str(exc), "codes": exc.codes}
                blocked["issues"] = exc.issues
        event = kind
        if action == "approve":
            require(args.actor and args.actor.strip(), "explicit human --actor required")
            payload = {"approval": kind, "execution_authorized": False}
            if blocked:
                # Keep the refused attempt in the audit history. Stage and status do not move.
                event, payload = "rights_blocked", blocked
        else:
            job = worker.current.get()
            if job is not None:
                # No writer lock while encoding. Any intervening project event invalidates this attempt.
                def generation():
                    return db.execute(
                        "SELECT max(id) FROM events WHERE project=?", (pid,)
                    ).fetchone()[0]

                epoch = generation()
                job.stale = lambda: generation() != epoch
                db.commit()
            try:
                payload = json.loads(read(args.file))
                validate(kind, payload, previous, root)
                json.dumps(payload, allow_nan=False)
            except (
                ValueError,
                OSError,
                subprocess.SubprocessError,
                RecursionError,
                TypeError,
                KeyError,
                ZeroDivisionError,
            ) as exc:
                status, event, payload = (
                    "failed",
                    "failure",
                    {
                        "step": kind,
                        "reason": str(exc) if isinstance(exc, RenderError) else type(exc).__name__,
                    },
                )
            if job is not None:
                db.execute("BEGIN IMMEDIATE")
                require(not job.stale or not job.stale(), "project changed, result not committed")
                job.log("ledger_result", result=event)
        if blocked:
            pass
        elif status == "pending" and stage != "analytics_review":
            stage = list(STAGES)[list(STAGES).index(stage) + 1]
        elif status == "pending":
            samples = db.execute(
                "SELECT payload FROM events WHERE project=? AND kind='analytics'", (pid,)
            )
            require(
                all(
                    json.loads(sample[0])["observed_at"] != payload["observed_at"]
                    for sample in samples
                ),
                "duplicate analytics",
            )
    db.execute(
        "UPDATE projects SET stage=?, status=?, revision=? WHERE id=?", (stage, status, rev, pid)
    )
    db.execute(
        """INSERT INTO events(project,revision,kind,actor,payload,elapsed_ms)
               VALUES (?,?,?,?,?,?)""",
        (
            pid,
            event_revision,
            event,
            args.actor,
            json.dumps(payload, allow_nan=False),
            int((time.monotonic() - started) * 1000),
        ),
    )
    return {
        "stage": stage,
        "status": status,
        "revision": rev,
        "event": event,
        **({"reason": payload["reason"]} if event in ("failure", "rights_blocked") else {}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "init",
            "add",
            "import",
            "create",
            "list",
            "status",
            "run",
            "advance",
            "approve",
            "reject",
            "block",
            "retry",
            "resume",
            "cancel",
            "inspect",
            "export",
        ],
    )
    parser.add_argument("id", nargs="?", type=int)
    parser.add_argument("--root", type=Path, default=ROOT / ".production")
    parser.add_argument("--channel", default="default")
    parser.add_argument("--topic")
    parser.add_argument("--actor")
    parser.add_argument("--file")
    parser.add_argument("--step", choices=STAGES.values())
    parser.add_argument("--revision", type=int)
    parser.add_argument("--csv", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.action in ("init", "import", "advance") and not args.file:
        parser.error("--file required")
    if args.dry_run:
        print(json.dumps({"plan": args.action, "project": args.id, "step": args.step}))
        return
    root = args.root.absolute()
    require(
        ".." not in root.parts and not any(p.is_symlink() for p in [root, *root.parents]),
        "use direct workspace path",
    )
    if args.action == "init":
        root.mkdir(mode=0o700, exist_ok=True)
    require(
        root.is_dir() and root.stat().st_uid == os.getuid() and root.stat().st_mode & 0o077 == 0,
        "use private workspace (0700)",
    )
    path = root / "ledger.sqlite"
    require(not path.is_symlink(), "unsafe database")
    if path.exists() or args.action != "init":
        regular(path)
        require(path.stat().st_nlink == 1, "linked database")
        with path.open("rb") as stream:
            require(stream.read(16) == b"SQLite format 3\x00", "unexpected database file")
        with closing(sqlite3.connect(path)) as existing:
            require(
                existing.execute("PRAGMA application_id").fetchone()[0] == 1498697796,
                "foreign database",
            )
    rendering = args.action == "advance" and args.step == "render"
    guard = worker.supervise(root, f"p{args.id}-r{args.revision}") if rendering else nullcontext()
    with guard, closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if args.action == "init":
            db.executescript(
                "BEGIN IMMEDIATE; PRAGMA application_id=1498697796;" + SCHEMA + "COMMIT;"
            )
        with db:
            db.execute("BEGIN IMMEDIATE")
            result = execute(db, args, root)
    if args.csv and args.action == "export":
        writer = csv.writer(sys.stdout)
        writer.writerow(["id", "channel", "topic", "stage", "status", "revision", "events"])
        for row in result:
            writer.writerow(
                [
                    row["id"],
                    "'" + row["channel"],
                    "'" + row["topic"],
                    row["stage"],
                    row["status"],
                    row["revision"],
                    json.dumps(row["events"]),
                ]
            )
    else:
        print(json.dumps(result, indent=2))
    if isinstance(result, dict) and result.get("event") in ("failure", "rights_blocked"):
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error, RecursionError) as error:
        sys.exit(f"workflow error: {error}")
