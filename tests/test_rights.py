"""Licensing records must fail closed when evidence, terms or credit are unresolved."""

import copy
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from production import rights
from production.worker import RenderError, checksum

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 6, 15)


class Records(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "licence.pdf").write_bytes(b"%PDF signed licence")
        self.proof = {
            "file": "licence.pdf",
            "sha256": checksum(self.root / "licence.pdf"),
            "describes": "signed licence",
        }
        self.record = dict(
            version=2,
            origin="licensed",
            source="library item 7",
            creator="A. Artist",
            license="Standard licence 3",
            usage="online video",
            commercial=True,
            attribution="Clip by A. Artist",
            attribution_required=True,
            ai_generated=False,
            voice_rights="no voice",
            acquired="2026-01-01",
            expires="2027-01-01",
            restrictions=[],
            evidence=[self.proof],
            components=[],
            reviewer="owner",
            verified=True,
            approved=True,
            sha256="a" * 64,
        )

    def codes(self, description="Credits: Clip by A. Artist", imported=False, **changes):
        record = {**copy.deepcopy(self.record), **changes}
        found = rights.review(
            {"clip.mp4": record},
            {"clip.mp4": "a" * 64},
            root=self.root,
            description=description,
            imported=imported,
            today=TODAY,
        )
        return sorted(issue["code"] for issue in found if issue["blocking"])

    def component(self, **changes):
        base = {
            k: v for k, v in self.record.items() if k not in ("version", "sha256", "components")
        }
        return {**copy.deepcopy(base), "name": "shot 1", "kind": "video", **changes}

    def test_complete_record_is_eligible(self):
        self.assertEqual(self.codes(), [])

    def test_expiry(self):
        self.assertEqual(self.codes(expires="2026-06-14"), ["expired"])
        self.assertEqual(self.codes(expires="2026-06-15"), [])
        self.assertEqual(self.codes(expires="perpetual"), [])
        self.assertEqual(self.codes(expires="2025-12-01"), ["expired", "invalid_record"])
        found = rights.review(
            {"c": {**self.record, "expires": "2026-06-20"}},
            {"c": "a" * 64},
            root=self.root,
            description="Clip by A. Artist",
            today=TODAY,
        )
        self.assertEqual([(i["code"], i["blocking"]) for i in found], [("expires_soon", False)])

    def test_evidence_must_exist_and_match(self):
        self.assertEqual(self.codes(evidence=[]), ["evidence_missing"])
        (self.root / "licence.pdf").write_bytes(b"%PDF replaced")
        self.assertEqual(self.codes(), ["evidence_changed"])
        (self.root / "licence.pdf").unlink()
        self.assertEqual(self.codes(), ["evidence_missing"])
        outside = [dict(self.proof, file="../licence.pdf")]
        self.assertEqual(self.codes(evidence=outside), ["invalid_record"])

    def test_original_work_needs_no_licence_document(self):
        self.assertEqual(self.codes(origin="original", evidence=[], expires="perpetual"), [])

    def test_origin_must_agree_with_ai_flag(self):
        self.assertEqual(self.codes(ai_generated=True), ["origin_conflict"])
        ai = dict(origin="ai_generated", ai_generated=True)
        self.assertEqual(self.codes(**ai), ["ai_details_missing"])
        ai["generator"] = {"tool": "engine", "model": "voice 2", "terms": "output terms 2026"}
        self.assertEqual(self.codes(**ai), [])
        self.assertEqual(self.codes(origin="found online"), ["invalid_record"])

    def test_restrictions_block_until_resolved(self):
        limit: dict = {"type": "no_monetization", "detail": "personal channels only"}
        self.assertEqual(self.codes(restrictions=[limit]), ["restriction_unresolved"])
        limit.update(resolution="written waiver, licence.pdf page 2", resolved=True)
        self.assertEqual(self.codes(restrictions=[limit]), [])
        limit["resolved"] = False
        self.assertEqual(self.codes(restrictions=[limit]), ["restriction_unresolved"])
        limit.update(resolution="not resolved.", resolved=True)
        self.assertEqual(self.codes(restrictions=[limit]), ["restriction_unresolved"])

    def test_commercial_and_approval_flags(self):
        self.assertEqual(self.codes(commercial=False), ["not_commercial"])
        self.assertEqual(self.codes(approved=False), ["not_approved"])
        self.assertEqual(self.codes(license="unknown"), ["invalid_record"])

    def test_required_credit_must_be_in_description(self):
        self.assertEqual(self.codes(description="No credits"), ["attribution_missing"])
        self.assertEqual(self.codes(description="No credits", attribution_required=False), [])
        self.assertEqual(self.codes(description="CLIP BY\n a. artist"), [])

    def test_imported_video_needs_component_provenance(self):
        self.assertEqual(self.codes(imported=True), ["components_missing"])
        picture = self.component()
        self.assertEqual(self.codes(imported=True, components=[picture]), ["components_missing"])
        sound = self.component(name="theme", kind="music", expires="2026-02-01")
        self.assertEqual(self.codes(imported=True, components=[picture, sound]), ["expired"])
        sound["expires"] = "perpetual"
        self.assertEqual(self.codes(imported=True, components=[picture, sound]), [])

    def test_negative_license_wording_is_not_a_license(self):
        for text in ("unlicensed", "Expired", "revoked", "no license", "Not licensed", "N/A.", "-"):
            with self.subTest(text):
                self.assertEqual(self.codes(license=text), ["invalid_record"])
        for text in ("to be confirmed", "TODO"):
            self.assertEqual(self.codes(license=text), ["invalid_record"])
        for text in ("The Unlicense", "Unlicense", "CC0, no rights reserved", "No rights reserved"):
            self.assertEqual(self.codes(license=text), [], text)

    def test_credit_matches_whole_words(self):
        about = "A video about smart cats."
        self.assertEqual(self.codes(attribution="Art", description=about), ["attribution_missing"])
        self.assertEqual(self.codes(attribution="Art", description="Music: Art."), [])
        self.assertEqual(
            self.codes(attribution=". a", description="a . a"), ["attribution_missing"]
        )

    def test_empty_or_circular_evidence_is_worthless(self):
        (self.root / "licence.pdf").write_bytes(b"")
        empty = dict(self.proof, sha256=checksum(self.root / "licence.pdf"))
        self.assertEqual(self.codes(evidence=[empty]), ["evidence_missing"])
        (self.root / "copy.mp4").write_bytes(b"movie")
        digest = checksum(self.root / "copy.mp4")
        found = rights.review(
            {
                "clip.mp4": dict(
                    self.record,
                    sha256=digest,
                    evidence=[{"file": "copy.mp4", "sha256": digest, "describes": "proof"}],
                )
            },
            {"clip.mp4": digest},
            root=self.root,
            description="Clip by A. Artist",
            today=TODAY,
        )
        self.assertEqual([item["code"] for item in found], ["evidence_missing"])

    def test_wrong_types_never_crash(self):
        for changes in (dict(kind=["video"]), dict(origin=[1]), dict(evidence=5), dict(name=3)):
            part = self.component(**changes)
            self.assertIn("invalid_record", self.codes(imported=True, components=[part]))

    def test_ai_component_is_noted_on_a_mixed_video(self):
        details = {"tool": "engine", "model": "m", "terms": "t 2026"}
        part = self.component(origin="ai_generated", ai_generated=True, generator=details)
        found = rights.review(
            {"c": {**self.record, "components": [part]}},
            {"c": "a" * 64},
            root=self.root,
            description="Clip by A. Artist",
            today=TODAY,
        )
        self.assertEqual([(i["code"], i["blocking"]) for i in found], [("contains_ai", False)])

    def test_unknown_fields_are_rejected(self):
        self.assertEqual(self.codes(licence_ok=True), ["invalid_record"])

    def test_older_record_still_drafts_but_cannot_publish(self):
        fields = (*rights.TEXT, *rights.FLAGS)
        old = {key: self.record[key] for key in fields}
        rights.validate({"clip.mp4": old}, {"clip.mp4": "a" * 64})
        with self.assertRaisesRegex(RenderError, "legacy_record"):
            rights.validate({"clip.mp4": old}, {"clip.mp4": "a" * 64}, publishing=True)

    def test_component_example_in_documentation_is_valid(self):
        text = (ROOT / "docs/RIGHTS.md").read_text(encoding="utf8")
        example = json.loads(text.split("```json", 1)[1].split("```", 1)[0])
        name, record = next(iter(example["provenance"].items()))
        self.assertEqual(rights.structure(name, record, record["sha256"]), [])


class Ledger(unittest.TestCase):
    """Drive the real gate and read back its audit trail."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.call("production", "init", "--file", "templates/channel.json")
        self.call("production", "add", "--topic", "fixture")
        self.call("production", "create", "1")
        (self.root / "out.mp4").write_bytes(b"0000ftyp simulated")
        (self.root / "licence.txt").write_text("fixture licence", encoding="utf8")

    def call(self, module, *args, code=0):
        extra = ["--root", str(self.root)] if module == "production" else []
        result = subprocess.run(
            [sys.executable, "-m", module, *extra, *args], cwd=ROOT, capture_output=True, text=True
        )
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return json.loads(result.stdout) if result.stdout else None

    def records(self, expires):
        evidence = [
            {
                "file": "licence.txt",
                "sha256": checksum(self.root / "licence.txt"),
                "describes": "fixture",
            }
        ]
        item = dict(
            origin="licensed",
            source="fixture",
            creator="fixture",
            license="fixture",
            usage="test",
            commercial=True,
            attribution="Fixture credit",
            attribution_required=True,
            ai_generated=False,
            voice_rights="no voice",
            acquired="2020-01-01",
            expires=expires,
            restrictions=[],
            evidence=evidence,
            reviewer="fixture",
            verified=True,
            approved=True,
        )
        parts = [
            dict(item, name="picture", kind="video"),
            dict(item, name="no sound", kind="silence"),
        ]
        video = checksum(self.root / "out.mp4")
        return {"out.mp4": dict(item, version=2, sha256=video, components=parts)}

    def review_stage(self, expires, description="Fixture credit"):
        events = [
            ("packaging", dict(title="T", description=description, thumbnail="x")),
            ("media", dict(cleared=True, provenance=self.records(expires))),
            ("render", dict(filename="out.mp4", sha256=checksum(self.root / "out.mp4"))),
        ]
        with closing(sqlite3.connect(self.root / "ledger.sqlite")) as db, db:
            db.execute("DELETE FROM events")
            db.execute("UPDATE projects SET stage='final_review', status='pending'")
            for kind, payload in events:
                db.execute(
                    "INSERT INTO events(project,revision,kind,payload) VALUES(1,1,?,?)",
                    (kind, json.dumps(payload)),
                )

    def approve(self, step, code=0):
        args = ["approve", "1", "--step", step, "--revision", "1", "--actor", "fixture"]
        return self.call("production", *args, code=code)

    def test_blocked_gate_is_recorded_without_moving_the_project(self):
        self.review_stage("2024-01-01")
        result = self.approve("final_approval", code=1)
        self.assertEqual((result["event"], result["stage"]), ("rights_blocked", "final_review"))
        self.assertIn("expired", result["reason"])
        self.assertEqual(self.call("production", "run", "1")["status"], "pending")
        report = self.call("production.rights", str(self.root), "1", code=1)
        self.assertFalse(report["eligible"])
        blocked = [entry for entry in report["history"] if entry["event"] == "rights_blocked"]
        self.assertEqual((blocked[0]["actor"], blocked[0]["codes"]), ("fixture", ["expired"]))

    def test_licence_expiring_between_gates_stops_handoff(self):
        soon = (date.today() + timedelta(days=5)).isoformat()
        self.review_stage(soon)
        self.approve("final_approval")
        with closing(sqlite3.connect(self.root / "ledger.sqlite")) as db, db:
            text = db.execute("SELECT payload FROM events WHERE kind='media'").fetchone()[0]
            db.execute(
                "UPDATE events SET payload=? WHERE kind='media'",
                (text.replace(soon, "2024-02-02"),),
            )
        self.approve("publication_approval", code=1)

    def test_report_lists_eligible_project_and_changes_between_revisions(self):
        self.review_stage("perpetual")
        with closing(sqlite3.connect(self.root / "ledger.sqlite")) as db, db:
            payload = dict(cleared=True, provenance=self.records("2030-01-01"))
            db.execute(
                "INSERT INTO events(project,revision,kind,payload) VALUES(1,2,'media',?)",
                (json.dumps(payload),),
            )
        report = self.call("production.rights", str(self.root), "1")
        self.assertTrue(report["eligible"])
        self.assertEqual(report["credits"], ["Fixture credit"])
        self.assertEqual(report["origins"], {"licensed": 3})
        self.assertIn("expires", report["history"][-1]["changed"]["out.mp4"])

    def test_malformed_saved_records_do_not_break_reports(self):
        from production import recovery

        cases: list = [[1], "text", {"x.mp4": {"components": 5}}, {"x.mp4": 1}]
        cases += [{"x.mp4": {"evidence": 5, "attribution_required": True, "origin": [1]}}]
        cases += [{"x.mp4": {"evidence": [{"file": "n" * 300, "sha256": [1]}]}}]
        for case in cases:
            with self.subTest(case):
                self.review_stage("perpetual")
                with closing(sqlite3.connect(self.root / "ledger.sqlite")) as db, db:
                    db.execute(
                        "UPDATE events SET payload=? WHERE kind='media'",
                        (json.dumps({"cleared": True, "provenance": case}),),
                    )
                self.assertFalse(rights.report(self.root, 1)["eligible"])
                recovery.inventory(self.root)

    def test_media_step_rejects_shapeless_provenance(self):
        path = self.root / "m.json"
        args = ["advance", "1", "--step", "media", "--revision", "1", "--file", str(path)]
        for case in ([1], {"x.mp4": {"components": 5}}):
            with closing(sqlite3.connect(self.root / "ledger.sqlite")) as db, db:
                db.execute("UPDATE projects SET stage='packaging', status='pending'")
            body = dict(assets="x", rights="x", cleared=True, provenance=case)
            path.write_text(json.dumps(body), "utf8")
            self.assertEqual(self.call("production", *args, code=1)["event"], "failure")

    def test_media_step_rejects_malformed_new_record_early(self):
        with closing(sqlite3.connect(self.root / "ledger.sqlite")) as db, db:
            db.execute("UPDATE projects SET stage='packaging'")
        records = self.records("perpetual")
        del records["out.mp4"]["evidence"]
        path = self.root / "m.json"
        path.write_text(
            json.dumps(dict(assets="x", rights="x", cleared=True, provenance=records)), "utf8"
        )
        args = ["advance", "1", "--step", "media", "--revision", "1", "--file", str(path)]
        self.assertIn("invalid_record", self.call("production", *args, code=1)["reason"])


if __name__ == "__main__":
    unittest.main()
