# Operating the local fork

Run as jarvis from /srv/data/personal/projects/youtube-agent-skill. Use Python 3.12 on Pantheon.
No daemon, external package, login or provider is required. Keep AppArmor and sandbox policy intact.

## Installation

Review git status, diff and untracked files. Pin a reviewed revision in your deployment notes.
HEAD alone omits uncommitted changes. From a reviewed working tree copy all skills together
into a fresh project skill directory. Choose one host. Stop if any destination already exists.

```bash
git rev-parse HEAD
git status --short
dest=.agents/skills
# For Claude Code instead set dest=.claude/skills
mkdir -p "$dest" && cp -Rn skills/yt-* "$dest/"
```

Use private directories you own without symlinks. For updates compare files and replace only
reviewed versions to avoid mixed dependencies. Restart the host and check discovery.
Claude plugin manifests describe the local pack. Codex may invoke by name instead of slash
commands. Resolve CLAUDE_SKILL_DIR manually to the installed skill directory if unsupported.
Run production commands from the fork checkout. Agent spawning is optional. Use a separate
human reviewer without delegation support. Live host discovery has not been exercised.
Use templates/voice.md locally with permission. Never include secrets, cookies or private
account exports in version control or model prompts.

## Utility migration from upstream 1.2.0

See README for all nine commands. Keep yt-edit/ytcore.py beside deadair.py even when only
using titles. Inputs are regular UTF-8 files without symlinks, up to 8 MiB per file, 200000
newlines and 65536 characters per line. Split larger material with explicit provenance and
offsets. Captions allow 20000 speech cues, 4096 characters per cue, increasing times and
no overlaps. Resolve overlaps manually. Review intentional silence and demos before edits.
Top zero returns no spans. Short windows require 0 < min <= max <= 180.
Validate arguments explicitly and use --title=VALUE for strings starting with a dash.
Malformed input normally exits 2, lint failures 1. Treat all output as untrusted.
Use --json for automation. Never pass output to a shell.

- Title results add valid and errors. Blank, angle brackets and over 100 trimmed characters
  fail. Desktop 60, mobile 40, thumbnail three words and scoring weights are advisory.
  Hook mix is 60% mean and 40% weakest. English word lists live in hookscore.py and
  title.py with patterns in hooks.json. Localize and test before comparing other languages.
- Sourcekit always recalculates. Old sidecars are ignored. Supply the same trusted --heading
  regex on index, find and show. Avoid untrusted patterns due to backtracking. Optional
  index --output new.json uses an atomic no-replace link in cwd. Search reports one result
  per starting line, up to 50. Cite the exact edition and lines and keep a separate review.
- Retention requires two columns with explicit units, e.g. seconds,retention (%) or
  elapsedVideoTimeRatio,audienceWatchRatio. For unlabeled columns pass --axis seconds
  --share percent or choose ratio as appropriate. Values over 100% can represent replays.
  Do not mix units. At least two increasing samples are needed. Loss is in percentage
  points and relative change uses the previous sample for cliffs. Slide is net loss per
  axis unit after the opening. Null indicates insufficient data. Supply matching duration
  and transcript. Caption overlap provides context only. Choose --opening seconds and
  --threshold points for comparable formats and lengths. Defaults 30 seconds and 0.8 points.
- Viral input accepts is_short boolean or video_type short/shorts/long/long-form.
  Otherwise landscape or duration above 180 implies long. Assume square/vertical uploads
  up to 180 seconds from 2024-10-15 qualify. Older uploads above 60 seconds are long,
  shorter ambiguous cases unknown. Use upload_date YYYYMMDD or published_at ISO date.
  Compare at a common collection time. Fixed --window 30 day publication buckets anchored
  to ordinal dates may separate neighbors. Undated rows compare only with undated rows.
  Exclude unknown formats, zero medians and samples below four. Missing views do not
  count as zero. Across files the first observation per case-sensitive ID wins, including known YouTube URL forms. Put the preferred export first. Missing IDs stay independent. See duplicates in JSON. No promotion, impression or causality inference.
- Platform rules are offline assumptions. Recheck official limits and rights before use.

## Single-owner ledger

Default .production is git-ignored. For a separately authorized private local SSD directory
pass --root /srv/data/youtube-production on every command. Parent must exist. Init creates
the final directory mode 0700. Use umask 077. Never point at a shared or foreign database.
The channel template has audience, voice, style, policy, format, workflow and nonnegative
integer budget. These settings document intent. No billing, provider calls or automatic
policy enforcement. Use --channel NAME on init and add/import for additional profiles.

After README initialization, examples for project 1 follow. Only a human choosing that
topic should run the approval command. Check current revision before every decision.

```bash
python3 -m production import --file ideas.txt
python3 -m production list
python3 -m production status 1
python3 -m production approve 1 --step topic --revision 1 --actor jarvis
python3 -m production advance 1 --step research --revision 1 --file brief.json
python3 -m production run 1
python3 -m production inspect 1
python3 -m production export 1
python3 -m production export --csv
```

Example brief.json for a synthetic practice project

```json
{"source":"fixture.txt","edition":"demo","lines":"1-2","brief":"Synthetic exercise only"}
```

Run describes the next task. Submit a UTF-8 JSON object up to 1 MiB with advance.
Use approve with --actor for gates. Each command takes --step and --revision as above.
The actor is a local attestation without authentication. Never let an agent sign a gate.
No approval grants execution authority. Keep external originals separately.

|Step in order|Evidence|
|---|---|
|topic|human approval|
|research|source, edition, lines, brief|
|script|author, text|
|verification|different reviewer, evidence, supported boolean true|
|script_approval|human factual and script approval|
|packaging|title, description, thumbnail. Title subprocess must pass|
|media|assets, rights, cleared boolean true, optional plan and [per-file provenance](RENDERING.md#rights-records) required for eligibility|
|render|filename for new MP4 with a plan, or existing H.264/AAC MP4 without one. FFprobe, decode and SHA-256 checks|
|final_review|reviewer, notes, watched boolean true|
|final_approval|human render approval|
|publication_approval|human handoff approval only|
|publication_receipt|video_id, uploaded_at ISO date from a completed manual upload|
|analytics|observed_at unique ISO timestamp and nonnegative integer views, repeatable|

Use text for fields unless specified. No extra fields. Validation is structural.
The operator must check evidence, independence, licenses, dates and complete playback.
A decode pass cannot verify editorial quality. Never submit a receipt for a planned upload.
Store no secrets in evidence. Never use a real approval in a fixture.

Use block/resume, retry after correcting a failed submission (three per revision),
reject for a fresh revision starting at idea before publication, or cancel permanently.
Example recovery after failed research

```bash
python3 -m production retry 1 --step research --revision 1
python3 -m production advance 1 --step research --revision 1 --file brief.json
```

Dry-run prints intent without opening the database or checking eligibility. Each mutation
locks SQLite with BEGIN IMMEDIATE. A crash rolls back an unfinished transaction. Re-read
run before retrying. Single-owner only. Long media hashing can delay competing commands.
Optional cron example for an explicitly enabled daily read-only check, never installed here

```text
0 9 * * * cd /srv/data/personal/projects/youtube-agent-skill && /usr/bin/python3 -m production list
```

Review cron output privacy first. Stop all writers before copying the complete workspace
and source assets into encrypted backup storage. Restore into a new private directory,
check SQLite integrity and compare retained hashes before resuming.

## Data flow and reporting

Local files → manual review or deterministic tool → transactional ledger → human gates →
manual handoff → supplied observations. SQLite avoids a server for one writer. channels
stores profile JSON keyed by name. ideas stores unique channel/topic pairs. projects uses
the idea ID and tracks stage, status and revision. events stores project, revision, kind,
actor, JSON payload, elapsed_ms for command processing and UTC created. This is also the
artifact and approval history. JSON exports nest events per idea. CSV embeds that history
as JSON and prefixes user topic/channel cells with an apostrophe. Command time excludes
human labor. No live dashboard. For future multi-user reporting migrate events to
PostgreSQL and expose restricted aggregate views without script or evidence payloads.

For a local render plan from the checkout with reviewed inputs run
`python3 -m production.render_plan scene.mp4 voice.wav review.mp4 --vertical`.
Inspect the argument list and truncation warning. This planning command never executes FFmpeg. Use [the gated render step](RENDERING.md) for execution.
No credentials or provider configuration are used. Any future integration needs explicit
cost and permission review and secret injection outside the repository.
