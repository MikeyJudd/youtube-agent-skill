# Recovery administration

`production.recovery` inspects a workspace, protects valid media and makes verified copies.
It has no delete, move or repair command. Run it from the checkout with the project's Python.

```bash
python -m production.recovery inventory .production
python -m production.recovery guard .production .jobs/p1-r1/work-abc123
python -m production.recovery copy .production /srv/data/private/recovery-copy
```

|Command|Exit 0|Exit 1|
|---|---|---|
|inventory|Complete, no consistency problems|Problems found, or part of the state was unreadable|
|guard|Every named path is a cleanup candidate|At least one is protected|
|copy|Copy verified and consistent|Refused, or the copied data has problems|

## Inventory

The report lists problems, jobs and files. Reading does not take a lock, open the ledger for
writing or follow symlinks. Lock state comes from `/proc/locks`, because testing a lock by
taking it could make a real render fail to start. File access times may still change.

|File state|Advice|Meaning|
|---|---|---|
|committed_output, plan_asset, rights_evidence|keep|Named by the ledger and the checksum matches|
|uncommitted_output, verified_staged|keep|Verified render that the ledger has not recorded yet|
|in_use|keep|A running job holds the lock|
|partial_encode|cleanup_candidate or review|Unfinished encode. The reason says why review is needed.|
|complete_unverified|review|Playable encode that stopped before verification. Rendering again replaces it.|
|unreadable|review|Permission or read error. The report is marked incomplete.|
|checksum_conflict|review|Expected file with different content. Never overwrite it.|
|unreferenced, symlink|review|Unknown to the ledger. It may be the only original.|

A partial encode is a cleanup candidate only when all of these hold: the job is not running,
the ledger is readable and knows the project, no receipt is in doubt, the folder holds only
`review.mp4` and `progress`, nothing in it is hard-linked elsewhere, no checksum matches known
media, and nothing changed for 24 hours. Anything uncertain becomes review.

|Job state|Meaning|
|---|---|
|active|Lock held now|
|interrupted|Started without a recorded end and no lock. This is an abandoned render.|
|failed, finished|Ended normally|
|unknown|No usable log, or lock state unavailable|

|Receipt|Next step|
|---|---|
|committed|None|
|recoverable_final, recoverable_staged|Resubmit the original render step. It reuses the verified file.|
|legacy_key|Written before keys included input checksums. Keep as evidence, never edit it.|
|output_lost|Receipt exists but the file does not. Restore from backup or render again.|
|conflict, malformed, detached|Stop and investigate a copy|

## Recover from a backup

Always work on a copy. The original stays available if something goes wrong.

1. Stop rendering in the source workspace.
2. Run `copy`. It refuses running jobs, symlinks, special files, an existing target and a
   target inside the source. Each file is compared by SHA-256, and the ledger by a full dump.
   It also stops if the source changes during the copy.
3. Read `problems` in the result. `asset_checksum` or `asset_missing` means the backup itself is
   damaged. Use an earlier one.
4. Continue in the copy: `python -m production run 1 --root COPY`, then resubmit the pending
   render step with the same `--file` content. An interrupted encode starts again from the
   first frame. A verified file is reused.
5. Run `inventory` on the copy again before you treat it as the primary workspace.

If power fails during a database write, SQLite leaves `ledger.sqlite-journal`. The inventory
then reports `ledger_journal` and offers no cleanup. `copy` brings both files over and lets
SQLite roll back inside the copy, reported as `rolled_back_in_copy`. Never delete a journal.
Without it the database can be corrupt.

## Cleaning up

1. Run `inventory` and read each candidate and its reason.
2. Make a verified copy of the workspace.
3. Get the owner's explicit approval for the exact paths.
4. Run `guard` with those paths immediately before removing them. Stop unless it exits 0.
5. The owner removes them by hand. Run `inventory` again.

`guard` describes the moment it runs. It cannot stop a later `rm`, or protect a file that
starts being used afterwards.

## Tested and untested

Lock detection needs the host's `/proc/locks`. Do not run this inside a container that shares the
workspace, because it may not see locks held outside.

Tests cover running, stale and unreadable locks, partial, staged, committed, lost and damaged
files, receipts of each kind, symlinks, hard links, unreadable folders, a corrupt ledger, a half-written
transaction and a killed render finished only in the copy. Each inventory test compares
content, size, mode, inode, link count and modification times before and after. The saved
eight-minute workspace was also copied and inspected. A real reboot, power cut or full disk
was not tested.
