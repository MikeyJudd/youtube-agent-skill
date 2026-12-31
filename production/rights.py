"""Per-revision rights attestations. No license is inferred from a filename."""

from datetime import date

from production.worker import RenderError

TEXT = "source creator license usage attribution voice_rights acquired reviewer sha256".split()
FLAGS = "commercial ai_generated verified approved".split()


def validate(records, hashes: dict, publishing=False):
    if not isinstance(records, dict) or not hashes or set(records) != set(hashes):
        raise RenderError("missing or unexpected asset rights records")
    for name, expected in hashes.items():
        item = records[name]
        if not isinstance(item, dict) or set(item) != set(TEXT + FLAGS):
            raise RenderError("incomplete rights record")
        for key in TEXT:
            value = item[key]
            if not isinstance(value, str) or value.strip().casefold() in {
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
            }:
                raise RenderError("unresolved rights evidence")
        if any(type(item[key]) is not bool for key in FLAGS):
            raise RenderError("expected explicit rights flags")
        if date.fromisoformat(item["acquired"]) > date.today() or item["sha256"] != expected:
            raise RenderError("invalid asset date or checksum")
        if not item["verified"] or not item["approved"]:
            raise RenderError("rights approval required")
        if publishing and not item["commercial"]:
            raise RenderError("commercial rights not confirmed")
