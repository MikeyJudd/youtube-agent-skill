# Rights records and publishing eligibility

A version 2 record describes where an asset came from, which document supports it, how long
the license lasts and what credit it needs. Put records in the `provenance` object of the
media submission, one per plan file, or one for the finished file when importing a video.
The tools check structure, dates, checksums and credits. They cannot read a contract, so a
person must.

## Record

```json
{
  "provenance": {
    "harbor.mp4": {
      "version": 2,
      "origin": "licensed",
      "source": "stock library, item 1234",
      "creator": "Example Studio",
      "license": "Example Standard License, March 2026",
      "usage": "monetized online video, worldwide",
      "commercial": true,
      "attribution": "Harbor footage by Example Studio",
      "attribution_required": true,
      "ai_generated": false,
      "voice_rights": "no voice in this clip",
      "acquired": "2026-03-01",
      "expires": "2028-03-01",
      "restrictions": [
        {
          "type": "platform",
          "detail": "online video only",
          "resolution": "published to YouTube only",
          "resolved": true
        }
      ],
      "evidence": [
        {
          "file": "harbor-license.pdf",
          "sha256": "0000000000000000000000000000000000000000000000000000000000000000",
          "describes": "license certificate and terms"
        }
      ],
      "components": [],
      "reviewer": "name of the person who read the license",
      "verified": true,
      "approved": true,
      "sha256": "1111111111111111111111111111111111111111111111111111111111111111"
    }
  }
}
```

|Field|Rule|
|---|---|
|origin|`original`, `licensed` or `ai_generated`. Must agree with `ai_generated`.|
|expires|ISO date, valid through that day, or `perpetual`. It cannot be left out.|
|evidence|Documents stored directly in the workspace, with SHA-256. Required unless `original`. Empty files and the asset itself do not count.|
|restrictions|`no_monetization`, `editorial_only`, `no_derivatives`, `share_alike`, `territory`, `platform` or `other`. Each blocks publishing until `resolved` is true and `resolution` says how it is met.|
|attribution_required|When true, the `attribution` text must appear in the packaged description as whole words.|
|generator|For AI output: `tool`, `model` and the `terms` that allow the use.|
|components|For an imported video, one entry per source. Same fields without `version`, `sha256` and `components`, plus `name` and `kind`.|

Component kinds are video, image, graphics, voice, music, sound, silence, font and text.
An imported video needs at least one picture and one sound entry. Use `silence` when there
is no sound, so an omission is a statement and not an oversight.

## When records are checked

- **Media step** checks structure and approval, so a mistake shows up before rendering.
  Unresolved terms are allowed for a private draft.
- **Final approval and publication approval** repeat every check against the files on disk and
  today's date. A license that lapses between the two gates stops the handoff.
- A refused approval exits with status 1 and is saved as a `rights_blocked` event with the
  reason codes. The project does not move.

|Code|Meaning|
|---|---|
|records_missing, invalid_record|No record for a file, or a malformed one|
|legacy_record|Record predates version 2. Reject the revision and resubmit.|
|evidence_missing, evidence_changed|Document absent, or different from the recorded one|
|expired, expires_soon|License ended. The second is a notice for the last 30 days.|
|not_commercial, not_approved|Flag is false|
|restriction_unresolved|A restriction has no resolution|
|attribution_missing|Required credit is not in the description|
|origin_conflict, ai_details_missing|AI flags disagree, or the generator is incomplete|
|contains_ai|Notice only. A component is AI-generated, so check the disclosure setting.|
|components_missing|Imported video without picture and sound sources|

The tools reject common wording for "no license", such as unlicensed, expired or to be confirmed.
They cannot recognize every phrase, or tell a real certificate from any other file. A finished
third-party video used as a clip inside a plan is one asset to the tools. List what it contains
in `components` yourself, because only imported finished videos are forced to have them.

## Audit report

```bash
python -m production.rights .production 1
```

This read-only command shows current eligibility, required credits, counts by origin, and each
rights submission, refusal and approval with time, actor and changed fields. It exits 1 when
the project is not eligible. Run it again after publishing to notice licenses that lapse.

Actor names are not authenticated, and the owner of the SQLite file can edit it. The history
is a working record, not tamper-proof evidence.

## Older records

The original 13-field records still load, render and stay in history. They cannot pass the two
publishing gates, because they carry no evidence, expiry or components. No saved project was
eligible under the old rules, so nothing loses clearance.
