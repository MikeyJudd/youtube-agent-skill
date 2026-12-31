# Pantheon implementation log

**Current entry point** — [Claude Code handoff](HANDOFF.md). Earlier sections are historical checkpoints. The last section, by Claude Code, contains the latest full test results.

- [x] 0 Baseline. Clean feature/production-platform at e0ac1e7476e71bed780a6e2ae19a929e40146c87, plugin 1.2.0. Origin MikeyJudd and upstream utillayer as expected. No AGENTS.md or prior log. Python 3.12.16. `python3 -m unittest discover -s tests` exit 0 (42). python3 -m coverage, ruff and mypy unavailable (No module named). No installs or external checks.

Implementation order and results appear below. Check marks indicate verified increments only.

## Baseline inventory
All nine Python utilities use stdlib and print text or --json. Paths under skills/yt-*/ relative to the skill pack. No production subprocess or HTTP calls. Tests use subprocess argument lists. Claude manifests reference upstream. Observed broad Bash wildcards, instructions for voice file writes and yt-dlp fetches, and automatic source sidecar overwrite/read. Possible risks include prompt injection via captions, symlink clobber and resource exhaustion. No evidence of compromise.

|yt- skill|utility and arguments|result or dependency|
|---|---|---|
|plan|hours and ideas|calendar draft|
|audit|titles, openings|package and script tools|
|seo|topic|description, tags|
|comment|thread|reply drafts|
|research|sourcekit.py index/find/show UTF-8 text --heading/--context|sections, citations, sidecar|
|script|hookscore.py file or --hook, scriptcheck.py txt/json --words --hook-min|hooks.json classifier, lint|
|package|title.py file or --title --thumb|ranked pairs|
|edit|deadair.py SRT/VTT/Whisper JSON --floor|cut proposals|
|chapters|chapters.py transcript --target|edit parser, draft labels|
|shorts|shorts.py transcript --min --max --top|edit parser and script scores|
|retention|retention.py CSV --duration --transcript|drops, optional edit parser|
|viral|swipe.py JSON files --min|channel medians and script classifier|

Offline assumptions requiring official recheck before release include title constraints, Shorts era and dimensions, rights rules, metadata limits and chapter eligibility.

- [x] 1 All eight groups in tests/test_boundaries.py reproduced failures before edits (5 failures, 3 errors). Updated all nine scripts and introduced yt-edit/ytcore.py. Strict timing, options, UTF-8, title validity, explicit units, format evidence, adjacent matches and fresh indexes. `python3 -W error::ResourceWarning -m unittest discover -s tests` exit 0 (50). This covers representative malformed data, not exhaustive fuzzing. Next consolidate imports, bound complexity and check exports.

- [x] 2 Core pass. Fixed path imports, shared clock and bounded input, linear filler scan, chapter word counting, export and literal argument tests. Added pyproject.toml, requirements-dev.txt and CI compile/read-only permissions. Same warning-strict command exit 0 (52). Remaining debt includes legacy formatting, duplicated loader bootstrap, model annotations, lint/type CI and measuring coverage before setting a threshold. Next improve analytics.

- [x] 3 retention.py and skill report intervals, relative and point changes, configurable thresholds and missing trends. swipe.py uses fixed publication buckets as a proxy for age under a common snapshot, with undated rows apart. Same warning-strict command exit 0 (54). No inference of impressions, promotion or causes. Next permission review.

- [x] 4 Removed allowed-tools from original skill pack, replaced automatic voice setup and fetch examples, added trust/approval and manual review guidance. Same command exit 0 (55). Trusted local operator and stable directories assumed. Custom regexes must be reviewed, filesystem race protection in hostile shared directories is out of scope. Next build the SQLite slice.

- [x] 5 Vertical slice in production/__main__.py, templates/channel.json, .gitignore, tests/test_workflow.py. SQLite immediate transactions serialize a single local owner. The initial demo exposed exit 1 on inspecting failed state. Fixed. Warning-strict suite exit 0 (58), `python3 tests/test_workflow.py Workflow.test_offline_demo` exit 0. Fixture bytes only. Hash protects revision identity, cannot validate codecs or human truth. Manual retries capped per revision. Only title lint runs automatically. Next add offline skill handoffs.

- [x] 6 Added ten SKILL.md handoffs, Claude manifest metadata and production/render_plan.py. Same command exit 0 (59). FFmpeg not found on PATH. Plan only, no service or provider. Discovery verified at file level only. Next finalize runbook, validate reporting and inspect status.

- [x] 7 README.md, docs/OPERATIONS.md and docs/ROADMAP.md explain the implemented subset, schema, migration and provider gates. Added CSV smoke test, database ownership and application ID checks, basic media signature checks and stricter fields. No live reporting service. Exact continuation is the duplicate-observation regression in docs/ROADMAP.md.

## Final verification on Python 3.12.16

|Command|Exit and result|
|---|---|
|python3 -m compileall -q skills production tests|0|
|python3 -W error::ResourceWarning -m unittest discover -s tests|0, 60 passed|
|python3 tests/test_workflow.py Workflow.test_offline_demo|0, one synthetic integration test, included in 60|
|git diff --check|0, tracked files|

26 tracked files modified and 22 new untracked files. No staging, commit or push.
No live provider tests, host installation, scheduled jobs, security certification or
coverage estimate. Ruff, mypy and coverage unavailable. Only Python 3.12 tested locally.
The CLI demo and new skills are a manual-first MVP. Identity, human review, media
decoding, completeness of evidence and actual upload remain outside automated verification.

## Second pass on feature/production-platform

- [x] Rechecked the same HEAD and existing changes. Baseline 60 tests passed. Created .venv, installed pinned dev wheels, pip check exit 0. Subprocess baseline 81% combined coverage rounded. No system packages. FFmpeg and FFprobe missing on PATH. Installed test wheels in .venv for offline fixtures.
- [x] Duplicate export regression first failed with KeyError then passed. swipe.py uses first observation per case-sensitive ID, preserves unidentified records, rejects conflicting IDs. Formatted legacy sources. python -m unittest discover -s tests exit 0 (61), mypy production skills exit 0 (13 files). Next build rendering and rerun final checks.

- [x] Media pass. production/render.py, production/__main__.py and yt-render now support planned assembly, input fingerprints, progress, no-replace output, real probe and decode, and failed render retry. tests/sample_media.py and tests/render_demo.py create original synthetic assets and isolated fixture ledgers. tests/test_render.py verifies geometry, counts, narration delay, subtitle text, failures and preservation. Existing manual import now rejects dummy bytes and requires compatible native tools.
- [x] Quality pass. Centralized editorial weights, added types, reduced loader duplication and formatted the utilities and tests. Updated CI, pyproject.toml, requirements-dev.txt, requirements-media-test.txt, README and operations, rendering and roadmap guides. No remote CI run.

### Latest verification supersedes the earlier baseline

Use docs/RENDERING.md to activate the existing .venv and native test binaries.
Python 3.12.16, FFmpeg and FFprobe 6.0-static. No system installation.

|Command|Exit and result|
|---|---|
|python -m pip --no-cache-dir check|0, dependencies satisfied|
|python -m compileall -q skills production tests|0|
|ruff check production skills tests|0, Ruff 0.17.8|
|ruff format --check production skills tests|0, 42 files|
|mypy production skills tests|0, mypy 2.5.0, 20 source files|
|python -W error::ResourceWarning -m coverage run -m unittest discover -s tests|0, 68 passed, no skips|
|coverage report|0, coverage 7.18.1, 85.64% combined statement and branch, renderer 95.79%, ledger CLI 98.99%|
|python tests/render_demo.py .render-demo/standard|0, 960x540|
|python tests/render_demo.py .render-demo/vertical --vertical|0, 540x960|
|git diff --check|0|

Both review.mp4 files contain 228 frames at 24 fps, 9.5 s H.264 and AAC tracks
starting at zero and selectable mov_text captions. Reopened both ledgers, matched input and
output hashes and FFprobe metadata, repeated full decode and asserted final_review pending
(exit 0). Sampled frames visually inspected. No human playback approval or account operations.
The ignored .render-demo directory contains the original assets and test runs. Use fresh
names to repeat. The test binaries are older builds for synthetic inputs only. No independent
OS worker isolation, long-form stress test or crash recovery of partial encodes. See ROADMAP.md
for the interruption test as next action. The tree remains unstaged with 27 tracked files changed
and 28 new files. No commit, push or branch change.

## Third pass — worker hardening and long-form validation

Same checkout, branch and HEAD e0ac1e7476e71bed780a6e2ae19a929e40146c87.
Rechecked docs, source, pending diff and baseline (68 tests exit 0). No new installation,
model acquisition, cloning, host changes, account access, publishing or Git writes.

- [x] production/_limits.py and worker.py enforce per-child limits, job and workspace locks,
  process cleanup, polling, logs and durable verification receipts. templates/worker.json
  holds defaults. production/__main__.py releases the database lock for rendering and
  rejects stale completion. Tests cover concurrency, SIGKILL restart, cancellation, timeouts,
  memory and disk faults and rollback after output creation. A real host reboot was not run.
- [x] production/rights.py and media/final gates track hashes and attestations and deny
  eligibility without matching approved commercial rights. Tests cover omitted fields,
  unresolved flags and missing records. Manual imports still rely on composite evidence.
- [x] tests/long_form.py generated original private material with existing fixture tools.
  Fixed an initial eSpeak callback integration crash with explicit native argument types.
  The first long render failed frame-count verification. Fixed chained xfade timing in
  production/render.py. Both the short single-fade and chained regression pass.
  Workflow advance and python -m production.benchmark .render-demo/eight exited 0.
  See BENCHMARK.md for the measured 157.46 s run, 486.46 MiB peak RSS and verification.
  The ignored video remains at .render-demo/eight/study.mp4 awaiting human review.
- [x] Updated tests/test_hardening.py, tests/test_workflow.py, tests/render_demo.py,
  tests/sample_media.py, pyproject.toml, README and operations, rendering and roadmap docs.
  NARRATION.md compares options from public sources. No new engine was evaluated live.

### Latest verification

Run from the checkout with the environment in docs/RENDERING.md. All commands below
exited 0. The coverage denominator now includes unexecuted production modules.
The isolated -I -S launcher runs outside coverage instrumentation and the long benchmark
checker ran separately. Both count as uncovered in this suite.

|Command|Observed|
|---|---|
|python -m compileall -q production skills tests|passed|
|ruff check production skills tests|passed|
|ruff format --check production skills tests|48 files formatted|
|mypy production skills tests|26 source files passed|
|python -m pip --no-cache-dir check|no broken requirements|
|python -W error::ResourceWarning -m coverage run -m unittest discover -s tests|81 passed, 0 skipped|
|coverage report|84.87% combined branches and statements, worker 93.28%, renderer 99.49%, rights 100%|
|git diff --check|passed|

27 tracked files modified, 37 untracked files, no staging. Next build a read-only
inventory of abandoned temporary artifacts and test offline recovery on a copy.
No deletion or service installation. Further production media and voice trials need
the approvals described in ROADMAP.md.


## Claude Code handoff — 2026-12-30

- [x] Added docs/HANDOFF.md and synchronized this log and docs/ROADMAP.md. No code, configuration or generated media changed during handoff. No test or benchmark rerun. The latest full results remain 81 passing tests, 84.87% combined coverage and successful Ruff and mypy checks.
- [x] Verified checkout, branch, HEAD, remotes, tracked and untracked inventory, empty staging area and saved render evidence. The eight-minute MP4 hash matches SQLite and the receipt. Read-only SQLite integrity check returned ok. Both long-run job logs end in finish. All seven demo projects await final review. No active work-* directory was found in .render-demo.
- [x] Confirmed the long-run receipt predates the current input-bound recovery key. Preserve it unchanged. The earlier .render-demo/study benchmark failed validation and is separate from the successful .render-demo/eight project.
- [x] Handoff snapshot on feature/production-platform at e0ac1e7476e71bed780a6e2ae19a929e40146c87 has 27 modified tracked files and 38 untracked files including the new handoff. No commit or push. A fresh clone will omit these changes.

The documentation request is complete. After the owner authorizes development, start with the
read-only orphan inventory tests in [the roadmap](ROADMAP.md). Preserve existing fixtures,
uncommitted work and all approval boundaries.

## Claude Code continuation, 2026-12-30

Same checkout, branch and HEAD e0ac1e7. No installs, commits, pushes, network media or account access.

- [x] Verified Codex's results first: 81 tests, 84.87% coverage, Ruff and mypy clean. All seven
  demo ledgers pass integrity checks and match their video checksums. The saved eight-minute
  timing log matches the reported figures.
- [x] Priority 1, as far as local media allow. Added production/validate.py and
  tests/stress_media.py. Rendered one and eight minutes of high-motion 1080p30 with continuous
  speech, all checks passed. Found and fixed CPU placement on one shared core. Found that
  memory_mb must rise with threads. No camera footage exists here, so realistic validation is
  still open. See BENCHMARK.md.
- [x] Priority 2. Added production/recovery.py and RECOVERY.md. A killed render was finished in
  an isolated copy while the original stayed unchanged. Nothing was deleted from saved work.
- [x] Priority 3, up to the approval point. Updated NARRATION.md from the publishers' pages,
  added sample scripts, production/narration.py and an eSpeak baseline.
- [x] Priority 4. Version 2 rights records, publishing review, recorded refusals and an audit
  report. See RIGHTS.md. Older records can no longer publish.
- [x] Priority 5. Added production/analytics.py for Studio tables and retention curves. See
  ANALYTICS.md. Tested with invented files only.
- [x] A separate review reproduced ten defects in the new code, including license wording such as
  "unlicensed" passing the gate, empty evidence files, muted narration passing validation and
  blank views lowering a total. Each has a regression test that failed before its fix.

|Command|Result|
|---|---|
|unittest, all modules|174 passed, 0 skipped with FFmpeg|
|New modules without FFmpeg on PATH|93 run, 8 skipped, 0 failed|
|coverage report|86.59% combined, minimum 80%|
|ruff check, ruff format --check|Passed|
|mypy production skills tests|Passed, 37 files|
|compileall, git diff --check|Passed|

Only Python 3.12 was run. The code was checked against 3.9 syntax. Remote CI has not run.

## Next phase, 2026-12-30

- [x] Committed all earlier work to feature/production-platform in two commits.
- [x] The owner installed Ubuntu FFmpeg 6.1.1. Fixed output validation, which failed because that
  build has no libvmaf. A 49 second synthetic render with the default voice passed.
- [ ] Real footage. No authorized camera footage exists on this machine.
- [x] Installed Kokoro and Piper in .narration/ with verified checksums. Ran four voices on three
  scripts. Added production/speak.py, its engine process and four voice files. See NARRATION.md.
- [x] Voice choice. The owner chose Kokoro am_michael by listening. It is now the default.

Checks: 190 tests passed with system FFmpeg, 85.97% coverage, Ruff, mypy and compileall passed. The engine process runs
in its own environment, so coverage counts it as untested although one test runs it with both
engines when they are installed.
