# Local rendering on Pantheon

## Development setup

Python 3.12 on Linux x86-64 was tested. The original tools use the standard library.
The optional fixture extras supply Pillow for procedural graphics, offline eSpeak NG
for a generic test voice, and a wheel containing native FFmpeg and FFprobe. Use this
older FFmpeg 6.0 static build only with the trusted synthetic fixtures. For production,
use reviewed, maintained native Linux binaries on PATH with libx264, AAC, mov_text,
image2, WAV and xfade support. The usual Ubuntu package command is
`sudo apt install ffmpeg`. It was not run. No changes to system Python are needed.

From the checkout, only for a new development environment

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements-dev.txt -r requirements-media-test.txt
```

For the existing development environment use the native binary directory ahead of the
wheel's Python wrapper. The renderer rejects script wrappers. This applies only to the
current shell. Use a separate shell with the system tools for real projects.

```bash
source .venv/bin/activate
export PATH="$VIRTUAL_ENV/lib/python3.12/site-packages/ffmpeg/binaries:$PATH"
ffmpeg -version
ffprobe -version
python -m pip check
ruff check production skills tests
ruff format --check production skills tests
mypy production skills tests
python -W error::ResourceWarning -m coverage run -m unittest discover -s tests
coverage report
```

Coverage measures application and utility code with branches and subprocess tracing.
The 80 percent minimum follows the initial 81 percent baseline. Tests requiring native
tools or fixture extras skip without them. CI has a dedicated Python 3.12 quality job.
A remote CI run is still pending.

## Reproduce the original animation

The following commands create new private directories. Choose unused names on each run.
The parent .render-demo is ignored. All ledger decisions here are synthetic fixtures.
The demo deliberately tests an existing output, retries to a new name, verifies all input
hashes and confirms approval cannot substitute for reviewing the finished file.

```bash
mkdir -p .render-demo
python tests/render_demo.py .render-demo/wide-run
python tests/render_demo.py .render-demo/short-run --vertical
python -m production inspect 1 --root .render-demo/short-run
ffprobe -v error -show_streams -show_format .render-demo/short-run/review.mp4
ffmpeg -nostdin -v error -xerror -i .render-demo/short-run/review.mp4 -f null -
```

The two existing runs are in .render-demo/standard and .render-demo/vertical.
Each includes the opening PNG, original animation, spoken WAV, UTF-8 captions, media
manifest, SQLite ledger and review.mp4. Enable the selectable subtitle track in a player.
Both are 228 frames at 24 fps, lasting 9.5 seconds. The diagram illustrates a 2:1 period
ratio. Its circular tracks are a schematic.

## Use with a project

Follow OPERATIONS.md through packaging. Only use local media the creator has reviewed
and cleared. Put the assets inside the private workspace as direct regular files.
Use this media.json structure with your own provenance. The rights flag is an actual
attestation and must only be set after clearance.

```json
{
  "assets": "opening.png, orbit.mp4, voice.wav, captions.srt",
  "rights": "Original orbital fixture, local test voice",
  "cleared": true,
  "plan": {
    "width": 960, "height": 540, "fps": 24,
    "transition": "fade", "overlap": 12,
    "clips": [
      {"file": "opening.png", "frames": 72},
      {"file": "orbit.mp4", "frames": 168}
    ],
    "narration": "voice.wav", "delay_ms": 250,
    "subtitles": "captions.srt"
  }
}
```

Use `{"filename":"review.mp4"}` in render.json. Confirm current ID and revision first.

```bash
python -m production run 1
python -m production advance 1 --step media --revision 1 --file media.json
python -m production advance 1 --step render --revision 1 --file render.json
python -m production inspect 1
```

- Dimensions must be even, exact 16:9 or 9:16, short edge at least 144 and long edge
  at most 3840. Integer frame rates 1–60. Scale and pad preserve the frame. Prepare
  native vertical composition if letterboxing would obscure the subject.
- Allow 1–64 PNG, JPG or MP4 clips. Use positive frame counts. Video runs from the
  start. Ensure the source is long enough. The maximum timeline is one hour.
  Choose cut with zero overlap, or fade, wipeleft, slideright or dissolve with
  positive overlap in frames, at most five seconds and under half each clip.
  Duration is total frames less one overlap per join, divided by fps.
- The WAV replaces source sound. Delay is nonnegative milliseconds. Audio is padded
  with silence to timeline length. Overlong narration fails. Optional SRT uses ordered
  non-overlapping numbered cues within the finished timeline. Captions are selectable.
- Without a plan, the render step imports an existing H.264/AAC MP4 with the same
  probe and decode requirements. This replaces the previous header-only validation.
- Plan assets are hashed at media acceptance and checked again before encoding.
  Progress goes to stderr and events retain probe metadata, elapsed time and digest.
  The write lock is released during native processing. Do not modify assets while
  running. Output is created using a no-replace hard link from a private temporary
  directory after verification. Use a local filesystem supporting hard links.
- After a failed attempt inspect status, correct a transient issue or choose a fresh
  output name, then run `python -m production retry 1 --step render --revision 1`
  and resubmit render.json. Changes to the cleared inputs or plan require rework
  and new approvals. A hard kill may leave a temporary directory or a complete
  unrecorded output. Follow the reconciliation procedure below before changing paths.
- Playback review, rights and factual approval are human decisions. Verify sound,
  framing, subtitle legibility and editorial sync before final_review. Probe validation
  cannot evaluate those qualities. The implementation uses argument arrays, forced
  demuxers, local-file protocols, timeouts and fixed filters. No separate OS isolation
  or hard disk quotas are provided. Do not process hostile or unknown media.

## Worker configuration

Use [templates/worker.json](../templates/worker.json) as the example for an optional
worker.json inside each private workspace. Partial overrides use the defaults below.
All values must be positive integers. Change the profile only while workers are idle.
These controls apply to production advance --step render. Direct internal helpers
and fixture generators do not provide the full workflow protections.

|Setting|Default|Behavior|
|---|---:|---|
|memory_mb|4096|Linux RLIMIT_AS per native process in MiB. Virtual memory, not aggregate RSS.|
|cpus|2|Hard affinity to at most this many permitted logical CPUs, with niceness increased by 8. No bandwidth reservation.|
|threads|2|FFmpeg video decoder, complex filter and encoder options. Helper threads can exceed this count.|
|cpu_seconds|5400|Hard CPU-time limit for each native process, summed across threads.|
|timeout|3600|Monotonic job deadline checked around subprocess work, normally every 250 ms. Probe and decoder calls also have their own timeouts. File hashing and SQLite operations can exceed the deadline.|
|temp_mb|4096|Hard per-file RLIMIT_FSIZE for child processes. The active work directory is also sampled during encoding. No aggregate quota for other jobs, orphan files, logs or final assets.|
|reserve_mb|4096|Best-effort free space floor in MiB before and during processing. Other writers may race the check.|
|concurrency|1|Nonblocking flock slots per workspace, maximum four. Identical project and revision cannot run concurrently. Other workspaces have independent slots.|

All workers use the same first permitted CPUs. Increasing concurrency may slow every
job. Start with one job on the shared 32 GB host. Avoid running multiple workspaces
simultaneously. Child limits are set before exec by an isolated Python launcher.
The controller, SQLite, in-memory captured diagnostics and other programs have no
new OS limits. This is resource containment, not a VM, cgroup or untrusted-media
sandbox. No system services, accounts or host policy are required.

## Reconciliation and cancellation

Each project revision has a private .jobs/pID-rREV directory. events.jsonl contains
timings, progress, limits, return codes and outcomes. The child peak field is the
cumulative maximum child RSS for the supervisor. JSON logs contain no raw media or
FFmpeg stderr. Preserve .jobs together with ledger.sqlite and source and output files.

1. Inspect `python -m production run 1` and `python -m production status 1`.
   Check the workspace and revision. Do not resubmit a project already at review.
2. For a failed step resolve the cause and run
   `python -m production retry 1 --step render --revision 1`. For a pending step
   after process death or SQLite rollback skip retry. Resubmit the original
   `python -m production advance 1 --step render --revision 1 --file render.json`.
   Include the same --root on every command for a non-default workspace.
3. The worker locks the job and checks the source hashes. After verification it
   fsyncs the staged file and writes ready.json atomically before a no-replace link.
   It flushes the destination directory before the SQLite transaction completes.
   A restart can recover a matching staged or final file using the same plan,
   inputs and output name. The file is probed and decoded again. Conflicting files
   fail closed. A partial encode without verified evidence restarts from frame zero.
4. After an abrupt kill, inspect orphan work-* directories under the job. Do not
   delete, reuse or move material needed for recovery. Orphans can consume disk
   until manually reviewed. Keep the same software version during recovery.
5. `python -m production cancel 1 --step render --revision 1` cancels the project
   permanently. The supervisor detects intervening project events, kills and reaps
   running native work and refuses stale completion. Linux parent-death signaling
   protects against abrupt supervisor exit. A verified artifact can survive a race
   with cancellation but never acts as approval. Use block and resume instead for
   a reversible stop. Work is not automatically scheduled on boot.

## Rights records

Add a provenance object to the media submission with one entry keyed by each
actual plan filename including WAV and SRT. For an imported render supply a record
for the finished file covering all embedded rights and keep the per-component
evidence separately. Obtain hashes with `sha256sum -- opening.png` etc. The
following noncommercial example illustrates the schema. Replace the digest with
the real hash. Do not change commercial to true without documented permission.

```json
{
  "provenance": {
    "opening.png": {
      "source": "fixture drawing code, revision 1",
      "creator": "local fixture",
      "license": "private test authorization",
      "usage": "offline testing only",
      "commercial": false,
      "attribution": "none required",
      "ai_generated": false,
      "voice_rights": "no voice in this image",
      "acquired": "2026-01-01",
      "sha256": "replace with file digest",
      "verified": true,
      "approved": true,
      "reviewer": "synthetic fixture only"
    }
  }
}
```

Record voice consent scope or a synthetic voice license and version for narration.
Save the original license and attribution evidence privately. Human verification,
approval and explicit commercial clearance are required before final approval and
again at publication handoff. Missing provenance permits private draft review only.
Legacy projects without evidence must reject and resubmit a revision. The checks
validate structure, flags and digests. They cannot establish truth, interpret
contracts, authenticate reviewers or determine whether an attribution was displayed.
