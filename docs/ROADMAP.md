# Remaining work in priority order

Start with [the Claude Code handoff](HANDOFF.md). This is a backlog, not authorization to implement, install, publish or change the host. The working tree contains the uncommitted implementation.

|Priority and size|Acceptance and dependencies|Approval boundary|
|---|---|---|
|P1 medium, restart safety|First offline task. Build a read-only orphan inventory. Distinguish active locks, partial work, staged and committed artifacts, detached receipts, legacy keys and conflicts. Test on temporary fixtures and a private copy. Prove no mutations. Then rehearse restart recovery on the copy.|No cleanup. Obtain separate approval for a machine reboot, permanent deletion or stronger host controls.|
|P1 medium, production media|Repeat with maintained native tools and high-motion 1080p camera clips. Include a vertical job, continuous narration, native source frame rates, playback on two devices, peak aggregate memory and disk sampling.|Approve production binaries and cleared camera footage. Keep old test tools on synthetic data only.|
|P1 medium, rights|Require component-level manifests on manual imports, immutable evidence references, expiration checks and attribution review.|Creator verifies contracts and voice consent before public use.|
|P1 medium, evidence|Review platform assumptions against official sources, add structured per-claim review evidence, test conflicting snapshots and record collection timestamps|Approve public documentation access and licensed fixtures|
|P2 small, local narration|Compare one verified Piper voice against the eSpeak baseline on the same 90-second text, measure CPU, RSS and listening quality, then scale to eight minutes. See NARRATION.md.|Obtain approval for exact voice, model revision and packages before downloads.|
|P2 small, quality|Run the updated CI matrix, verify package provenance and pin transitive dependencies by hash. Increase coverage floor as weak CLI paths gain tests|Review package sources before upgrades|
|P2 medium, workflow|Add explicit manual task queue, dispatch remaining tools, schema migrations, retry diagnostics and revision-specific profile snapshots. Test crash and concurrent replay|Review paths, resource limits and data retention|
|P2 medium, providers|Choose one narration adapter, typed input script digest, voice rights, quote and budget ceiling, output file and provenance. Simulate timeout and duplicate calls. Repeat for visuals|Explicit vendor, data sharing, voice consent, secrets and spending approval|
|P2 medium, analytics|Validate bulk Studio snapshots and export channel metrics with upload age and failure counts. Test duplicate imports and missing values|Local anonymized exports first. Separate approval for authenticated reads|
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

Resume by checking git status and HEAD and running the commands in RENDERING.md.
The next offline engineering task is an orphan inventory that classifies abandoned work
without deleting files. The saved eight-minute receipt uses a plan-only key.
Current recovery keys include input hashes. Treat the old receipt as legacy evidence,
never silently migrate or reuse it. Test current-version recovery on fresh fixtures. Repeat the benchmark with production media only after the stated approvals.
