"""Per-revision rights attestations. No license is inferred from a filename.

    python -m production.rights ROOT PROJECT_ID

Prints publishing eligibility, credits and the rights history of one project, read-only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from production.worker import RenderError, checksum

TEXT = "source creator license usage attribution voice_rights acquired reviewer sha256".split()
FLAGS = "commercial ai_generated verified approved".split()
UNRESOLVED = {
    "",
    "unknown",
    "tbd",
    "no",
    "denied",
    "restricted",
    "missing",
    "n/a",
    "not verified",
    "not approved",
    "none",
    "not cleared",
    "pending",
    "unverified",
    "unresolved",
    "?",
}
ORIGINS = ("original", "licensed", "ai_generated")
RESTRICTIONS = (
    "no_monetization",
    "editorial_only",
    "no_derivatives",
    "share_alike",
    "territory",
    "platform",
    "other",
)
PICTURE = {"video", "image", "graphics"}
SOUND = {"voice", "music", "sound", "silence"}
KINDS = PICTURE | SOUND | {"font", "text"}
DETAIL = {"origin", "attribution_required", "expires", "restrictions", "evidence"}
# Wording that denies a license. A word list cannot be complete, so a person still decides.
NEGATIVE = re.compile(
    r"(no|not)\b(?! rights reserved)|(un(licensed|resolved|known|verified|cleared|confirmed)"
    r"|expired|revoked|denied|pending|awaiting|waiting|to be|todo|tbd|tbc|missing)\b"
)
EXPIRY_NOTICE = timedelta(days=30)


class RightsBlocked(RenderError):
    def __init__(self, issues: list[dict]):
        self.issues = [issue for issue in issues if issue["blocking"]]
        self.codes = sorted({issue["code"] for issue in self.issues})
        super().__init__("publishing blocked: " + ", ".join(self.codes))


def settled(value) -> bool:
    return (
        isinstance(value, str)
        and value.strip().casefold() not in UNRESOLVED
        and plain(value) not in UNRESOLVED
    )


def plain(value: str) -> str:
    return re.sub(r"^[\W_]+|[\W_]+$", "", value).casefold()


def affirmed(value) -> bool:
    """Stricter than settled, for license terms and restriction resolutions."""
    return settled(value) and not NEGATIVE.match(plain(value))


def credited(credit: str, description: str) -> bool:
    text = flat(credit)
    if sum(map(str.isalnum, text)) < 2:
        return False
    return bool(re.search(rf"(?<!\w){re.escape(text)}(?!\w)", flat(description)))


def issue(name: str, code: str, detail: str, blocking=True) -> dict:
    return {"asset": name, "code": code, "detail": detail, "blocking": blocking}


def structure(name: str, record, expected: str | None, component=False) -> list[dict]:
    """Problems with the shape of a version 2 record. Content decisions come later."""
    found = []

    def bad(detail):
        found.append(issue(name, "invalid_record", detail))

    if not isinstance(record, dict):
        return [issue(name, "invalid_record", "expected an object")]
    text = [key for key in TEXT if not (component and key == "sha256")]
    needed = {*text, *FLAGS, *DETAIL}
    needed |= {"name", "kind"} if component else {"version", "components"}
    if not needed <= set(record) <= needed | {"generator"}:
        wrong = sorted(needed ^ (set(record) - {"generator"}), key=str)
        return [issue(name, "invalid_record", "missing or unknown fields " + ", ".join(wrong))]
    for key in text:
        if not settled(record[key]):
            bad(f"unresolved {key}")
    if settled(record["license"]) and not affirmed(record["license"]):
        bad("license wording says there is no valid license")
    for key in (*FLAGS, "attribution_required"):
        if type(record[key]) is not bool:
            bad(f"{key} must be true or false")
    if record["origin"] not in ORIGINS:
        bad("origin must be one of " + ", ".join(ORIGINS))
    try:
        acquired = date.fromisoformat(record["acquired"])
        if acquired > date.today():
            bad("acquired in the future")
        if record["expires"] != "perpetual" and date.fromisoformat(record["expires"]) < acquired:
            bad("expires before it was acquired")
    except (TypeError, ValueError):
        bad("acquired and expires must be ISO dates, or expires perpetual")
    if not component and expected is not None and record["sha256"] != expected:
        bad("checksum does not match the asset")
    for item in listed(record, "evidence", bad):
        if not isinstance(item, dict) or set(item) != {"file", "sha256", "describes"}:
            bad("evidence needs file, sha256 and describes")
        elif not (
            isinstance(item["file"], str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,150}", item["file"])
            and re.fullmatch(r"[0-9a-f]{64}", str(item["sha256"]))
            and settled(item["describes"])
        ):
            bad("evidence must be a simple workspace filename with its SHA-256")
    for item in listed(record, "restrictions", bad):
        if (
            not isinstance(item, dict)
            or not {"type", "detail"} <= set(item) <= {"type", "detail", "resolution", "resolved"}
            or type(item.get("resolved", False)) is not bool
            or item["type"] not in RESTRICTIONS
            or not settled(item["detail"])
        ):
            bad("restriction needs a known type and a detail")
    if component:
        if (
            not isinstance(record["kind"], str)
            or record["kind"] not in KINDS
            or not settled(record["name"])
        ):
            bad("component needs a name and a kind from " + ", ".join(sorted(KINDS)))
        return found
    for index, part in enumerate(listed(record, "components", bad)):
        label = part.get("name") if isinstance(part, dict) else None
        found += structure(f"{name} / {label or index + 1}", part, None, True)
    return found


def listed(record: dict, key: str, bad) -> list:
    if isinstance(record[key], list) and len(record[key]) <= 200:
        return record[key]
    bad(f"{key} must be a list")
    return []


def flat(text: str) -> str:
    return " ".join(text.split()).casefold()


def judge(
    name: str, record: dict, root: Path, description: str, today: date, assets: dict
) -> list[dict]:
    """Licensing decisions for one structurally valid record or component."""
    found = []

    def add(code, detail, blocking=True):
        found.append(issue(name, code, detail, blocking))

    if not record["commercial"]:
        add("not_commercial", "commercial use is not confirmed")
    if not record["verified"] or not record["approved"]:
        add("not_approved", "record is not verified and approved")
    if record["expires"] != "perpetual":
        end = date.fromisoformat(record["expires"])
        if end < today:
            add("expired", f"license ended {end}")
        elif end <= today + EXPIRY_NOTICE:
            add("expires_soon", f"license ends {end}", False)
    made = record["origin"] == "ai_generated"
    if made != record["ai_generated"]:
        add("origin_conflict", "origin and ai_generated disagree")
    elif made:
        generator = record.get("generator")
        if not isinstance(generator, dict) or not all(
            settled(generator.get(key)) for key in ("tool", "model", "terms")
        ):
            add("ai_details_missing", "generator needs tool, model and terms")
    if not record["evidence"] and record["origin"] != "original":
        add("evidence_missing", "no supporting document")
    for item in record["evidence"]:
        path = root / item["file"]
        if path.is_symlink() or not path.is_file():
            add("evidence_missing", f"{item['file']} is not in the workspace")
        elif not path.stat().st_size:
            add("evidence_missing", f"{item['file']} is empty")
        elif item["file"] in assets or item["sha256"] in assets.values():
            add("evidence_missing", f"{item['file']} is the asset, not a document about it")
        elif checksum(path) != item["sha256"]:
            add("evidence_changed", f"{item['file']} differs from the recorded document")
    for item in record["restrictions"]:
        if item.get("resolved") is not True or not affirmed(item.get("resolution")):
            add("restriction_unresolved", f"{item['type']}: {item['detail']}")
    if record["attribution_required"] and not credited(record["attribution"], description):
        add("attribution_missing", "required credit is not in the video description")
    return found


def review(
    records,
    hashes: dict,
    *,
    root: Path,
    description: str,
    imported=False,
    today: date | None = None,
) -> list[dict]:
    """Every publishing problem at once. An issue with blocking false is only a notice."""
    today = today or date.today()
    if not isinstance(records, dict) or not hashes or set(records) != set(hashes):
        return [issue("", "records_missing", "every asset needs exactly one rights record")]
    found = []
    for name, expected in hashes.items():
        record = records[name]
        if not isinstance(record, dict) or "version" not in record:
            found.append(issue(name, "legacy_record", "resubmit as a version 2 record"))
            continue
        problems = structure(name, record, expected)
        if record.get("version") != 2:
            problems.append(issue(name, "invalid_record", "unsupported record version"))
        found += problems
        if any(problem["asset"] == name for problem in problems) and not usable(record):
            continue
        found += judge(name, record, root, description, today, hashes)
        parts = [part for part in record["components"] if usable(part, True)]
        for part in parts:
            found += judge(f"{name} / {part['name']}", part, root, description, today, hashes)
        if not record["ai_generated"] and any(part["ai_generated"] for part in parts):
            found.append(issue(name, "contains_ai", "check the AI disclosure setting", False))
        kinds = {part["kind"] for part in parts}
        if imported and not (kinds & PICTURE and kinds & SOUND):
            found.append(
                issue(name, "components_missing", "list picture and sound sources, or silence")
            )
    return found


def usable(record, component=False) -> bool:
    """Shape is good enough to keep checking and report further problems."""
    problems = structure("", record, None, component)
    return all("expires before" in problem["detail"] for problem in problems)


def outline(records) -> None:
    """Refuse provenance that no later step could read."""
    if not isinstance(records, dict):
        raise RenderError("invalid_record: provenance must map filenames to records")
    for name, record in records.items():
        if isinstance(record, dict) and "version" in record:
            draft(name, record, None)
        elif not isinstance(record, dict) or set(record) != {*TEXT, *FLAGS}:
            raise RenderError("invalid_record: incomplete rights record")


def every(records) -> list[dict]:
    """All records and components, skipping anything malformed in older ledgers."""
    if not isinstance(records, dict):
        return []
    found = []
    for record in records.values():
        if isinstance(record, dict):
            parts = record.get("components")
            found += [record, *(parts if isinstance(parts, list) else [])]
    return [item for item in found if isinstance(item, dict)]


def draft(name: str, record: dict, expected: str | None) -> None:
    problems = structure(name, record, expected)
    if problems or record["version"] != 2:
        detail = problems[0]["detail"] if problems else "unsupported record version"
        raise RenderError(f"invalid_record: {detail}")
    if not record["verified"] or not record["approved"]:
        raise RenderError("rights approval required")


def validate(
    records,
    hashes: dict,
    publishing=False,
    root: Path | None = None,
    description="",
    imported=False,
):
    """Raise unless records allow private drafting or, with publishing, public release."""
    if publishing:
        found = review(
            records, hashes, root=root or Path(), description=description, imported=imported
        )
        if any(item["blocking"] for item in found):
            raise RightsBlocked(found)
        return
    if not isinstance(records, dict) or not hashes or set(records) != set(hashes):
        raise RenderError("missing or unexpected asset rights records")
    for name, expected in hashes.items():
        item = records[name]
        if isinstance(item, dict) and "version" in item:
            draft(name, item, expected)
            continue
        if not isinstance(item, dict) or set(item) != set(TEXT + FLAGS):
            raise RenderError("incomplete rights record")
        if not all(settled(item[key]) for key in TEXT):
            raise RenderError("unresolved rights evidence")
        if any(type(item[key]) is not bool for key in FLAGS):
            raise RenderError("expected explicit rights flags")
        if date.fromisoformat(item["acquired"]) > date.today() or item["sha256"] != expected:
            raise RenderError("invalid asset date or checksum")
        if not item["verified"] or not item["approved"]:
            raise RenderError("rights approval required")


def changes(before: dict, after: dict) -> dict:
    """Which fields of which assets differ between two submissions."""
    result = {}
    for name in sorted(set(before) | set(after)):
        old, new = before.get(name), after.get(name)
        if not isinstance(old, dict) or not isinstance(new, dict):
            if old != new:
                result[name] = ["added" if old is None else "removed" if new is None else "record"]
        elif old != new:
            result[name] = sorted(k for k in {*old, *new} if old.get(k) != new.get(k))
    return result


def report(root: Path, project: int) -> dict:
    """Eligibility now, plus the append-only history kept by the workflow ledger."""
    from production.recovery import open_ledger, workspace
    from production.render import fingerprints

    root = workspace(root)
    with closing(open_ledger(root / "ledger.sqlite")) as db:
        row = db.execute("SELECT * FROM projects WHERE id=?", (project,)).fetchone()
        if not row:
            raise RenderError("unknown project")
        rows = [
            dict(event, payload=json.loads(event["payload"]))
            for event in db.execute("SELECT * FROM events WHERE project=? ORDER BY id", (project,))
        ]
    latest = {e["kind"]: e["payload"] for e in rows if e["revision"] == row["revision"]}
    media, render = latest.get("media", {}), latest.get("render", {})
    records = media.get("provenance") or {}
    description = latest.get("packaging", {}).get("description", "")
    try:
        if "plan" in media:
            hashes = fingerprints(root, media["plan"])
        else:
            hashes = {render["filename"]: checksum(root / render["filename"])}
        issues = review(
            records, hashes, root=root, description=description, imported="plan" not in media
        )
    except (ValueError, OSError, KeyError):
        issues = [issue("", "assets_unavailable", "no media step, or files are missing")]
    everything = every(records)
    origins: dict[str, int] = {}
    for item in everything:
        origin = item.get("origin")
        origin = origin if isinstance(origin, str) else "unclassified"
        origins[origin] = origins.get(origin, 0) + 1
    history = []
    previous: dict = {}
    for event in rows:
        kind, payload = event["kind"], event["payload"]
        entry = {key: event[key] for key in ("id", "created", "revision", "actor")}
        entry["event"] = kind
        if kind == "media":
            submitted = payload.get("provenance")
            submitted = submitted if isinstance(submitted, dict) else {}
            entry["changed"] = changes(previous, submitted)
            previous = submitted
        elif kind == "rights_blocked":
            entry["codes"] = payload["codes"]
        elif kind not in ("final_approval", "publication_approval", "publication_receipt"):
            continue
        history.append(entry)
    return {
        "project": project,
        "revision": row["revision"],
        "stage": row["stage"],
        "eligible": not any(item["blocking"] for item in issues),
        "issues": issues,
        "origins": origins,
        "credits": sorted(
            {str(i.get("attribution")) for i in everything if i.get("attribution_required") is True}
        ),
        "history": history,
        "note": "Structure and checksums only. A person must read the license documents.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("root", type=Path)
    parser.add_argument("project", type=int)
    args = parser.parse_args()
    result = report(args.root, args.project)
    print(json.dumps(result, indent=2))
    return 0 if result["eligible"] else 1


if __name__ == "__main__":
    import sqlite3

    try:
        sys.exit(main())
    except (ValueError, OSError, sqlite3.Error) as error:
        sys.exit(f"rights error: {error}")
