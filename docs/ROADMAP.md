# Remaining work in priority order

Start with [the Claude Code handoff](HANDOFF.md). This is a backlog, not authorization to implement, install, publish or change the host. The working tree contains the uncommitted implementation.

|Priority and size|Acceptance and dependencies|Approval boundary|
|---|---|---|
|P1 medium, production media|Tools are ready in production/validate.py. Repeat with maintained FFmpeg and high-motion 1080p camera clips, one vertical job, and playback on two devices. Report with `--media-kind camera`.|Approve FFmpeg packages and supply cleared camera footage.|
|P1 small, GPU encoding|Try h264_vaapi on the Radeon GPU against libx264 at equal VMAF. Add an encoder option only if it is clearly faster at acceptable quality.|Approve packages and adding jarvis to the render group (sudo).|
|P1 small, recovery|Rehearse one real reboot during a render with a workspace copy|Approve the reboot and any deletion.|
|P1 medium, evidence|Review platform assumptions against official sources, add structured per-claim review evidence, test conflicting snapshots and record collection timestamps|Approve public documentation access and licensed fixtures|
|P2 small, local narration|Run the trial in NARRATION.md with Kokoro and two public-domain Piper voices on the prepared scripts|Approve packages, voices and about 2 GB of downloads.|
|P2 small, quality|Run the updated CI matrix, verify package provenance and pin transitive dependencies by hash. Increase coverage floor as weak CLI paths gain tests|Review package sources before upgrades|
|P2 medium, workflow|Add explicit manual task queue, dispatch remaining tools, schema migrations, retry diagnostics and revision-specific profile snapshots. Test crash and concurrent replay|Review paths, resource limits and data retention|
|P2 medium, providers|Choose one narration adapter, typed input script digest, voice rights, quote and budget ceiling, output file and provenance. Simulate timeout and duplicate calls. Repeat for visuals|Explicit vendor, data sharing, voice consent, secrets and spending approval|
|P2 small, analytics|Confirm column names on one real export. Add daily exports by date and other header languages if needed.|Supply an export. Separate approval for authenticated reads.|
|P3 large, publishing|Design least privilege adapter requiring fresh execution grant bound to reviewed digest and visibility. Test revoked grants and duplicate submissions offline|Keep disabled until explicit authentication and outbound approval|
|P3 large, reporting|Only for multiple users, migrate tested backups to PostgreSQL and restricted Grafana views with access tests|Approve services, users and retention policy|

## Completed local increments

Case-sensitive duplicate IDs and supported URL variants are filtered across exports.
The local Python 3.12 environment, lint, formatting, static checks and subprocess coverage
are verified. The 80% minimum is configured in pyproject.toml. The gated FFmpeg renderer
produces both orientations with local narration, SRT, transitions, progress, source hashes,
no-replace output, probing and full decode. See [reproduction instructions](RENDERING.md).

The [eight-minute benchmark](BENCHMARK.md) passed full decode, transition, caption
and synchronization checks. Linux child limits, job locks, recovery receipts, transaction
rollback tests, cancellation and asset rights checks are in place. The [narration
comparison](NARRATION.md) is research only.

Recovery administration, version 2 rights records, Studio export analytics and measurement
tools for renders and narration were completed on 2026-12-30. See [the handoff](HANDOFF.md).
The saved eight-minute receipt keeps its older plan-only key. Never migrate or reuse it.
