# Render benchmarks

**No camera footage has been tested.** Pantheon holds no suitable authorized clips. The two
benchmarks here use generated video and are not evidence of real production performance.

## High-motion stress run, 2026-12-30

`tests/stress_media.py` makes native 1080p30 clips at 45 Mbps with fast panning over random
texture and new grain in every frame, plus eSpeak speech without gaps. Grain is close to the
worst case for an encoder, so camera footage will probably be faster and smaller. Everything
ran through the real `advance` step with FFmpeg 6.0-static on a Ryzen 7 7730U.

|Measure|1 minute, old CPU placement|1 minute, new CPU placement|8 minutes, 6 cores|
|---|---:|---:|---:|
|CPU and thread limit|2, sharing one core|2, separate cores|6, separate cores|
|Encode|143.0 s|111.7 s|274.4 s|
|Verification decode|20.4 s|20.4 s|68.0 s|
|Whole step|165.0 s|133.8 s|351.8 s|
|Speed against real time|0.36×|0.45×|1.36×|
|CPU time|310 s|242 s|1,879 s|
|Peak resident memory, whole process tree|468 MiB|475 MiB|1,020 MiB|
|Peak extra disk in workspace|305 MiB|305 MiB|2,463 MiB|
|Output bitrate|42.7 Mbps|42.7 Mbps|43.0 Mbps|

Single runs. The two one-minute runs happened together, with asset generation also active for
part of the time, so read the 19% saving as approximate. Their outputs were byte-identical.
The old placement pinned work to logical CPUs 0 and 1, which are two threads of one core.

|Output check|1 minute|8 minutes|
|---|---:|---:|
|Largest narration offset at 24 points|0 ms|0 ms|
|Drift, first to last point|0 ms|0 ms|
|Subtitle cues matching text and time|15 of 15|128 of 128|
|Speech outside captions|0%|0%|
|VMAF mean / minimum, every fifth frame|98.91 / 83.01|99.09 / 83.29|
|Luma PSNR mean / minimum, every frame|42.05 / 37.15 dB|42.00 / 37.09 dB|
|Chroma PSNR mean, weaker channel|43.56 dB|Not measured, check added later|
|Speech level change, median|-0.07 dB|-0.07 dB|
|Seconds of speech lost or over 10 dB off|0 of 56|0 of 478.5|
|Problems found|None|None|

Picture quality compares each output frame with the same frame rebuilt from the plan, so a
dropped or shifted frame would show as a very low PSNR. Together with the narration offset this
checks audio and video sync against the plan, to 0.125 ms for sound and one frame for picture.
Whether captions say the right words, and playback on real devices, were not checked.

### Planning limits

The first eight-minute attempt failed after one second. `memory_mb` limits virtual address
space, and six threads with eight open clips need more than 4096. It worked at 6144 in a
separate test, and the run above used 8192. Two threads work at the default.

At this worst-case load the [defaults](RENDERING.md#worker-configuration) are reached at about:

|Default|Longest video|
|---|---|
|temp_mb 4096|13 minutes|
|cpu_seconds 5400|26 minutes|
|timeout 3600|27 minutes with 2 CPUs|

These are estimates from the figures above. Raise the limits in `worker.json` for longer or
grainier projects. Free disk was never below 1.8 TB.

### Hardware encoding

The Radeon GPU cannot be used now, for two reasons. This FFmpeg build has no VAAPI encoder, and
`jarvis` is not in the `render` group that owns `/dev/dri/renderD128`. Ubuntu offers FFmpeg
6.1.1, which needs approval to install. GPU encoding should cut CPU load a lot, but often looks
worse at the same bitrate, so compare VMAF before adopting it.

### Repeat

After the environment setup in RENDERING.md:

```bash
python tests/stress_media.py .render-demo/new-run --minutes 1
python -m production.validate capabilities
python -m production.validate measure .render-demo/new-run -- python -m production advance 1 \
  --root .render-demo/new-run --step render --revision 1 --file .render-demo/new-run/render.json
python -m production.validate output .render-demo/new-run --plan plan.json --movie study.mp4 \
  --media-kind synthetic
```

For real footage put the plan JSON in the workspace and use `--media-kind camera`. The kind is
your statement. The tool cannot detect it.

## Earlier low-motion run: Time in motion

The original eight-minute private fixture is in `.render-demo/eight/study.mp4`.
The files and SQLite workspace are ignored by Git. Reproduction needs the existing
development environment and its native FFmpeg 6.0 static binaries. Use these older
test tools only with the project's synthetic inputs.

Eight 640×360, 12 fps procedural dial videos, a mono eSpeak NG test WAV and an SRT
track feed a 1920×1080, 24 fps timeline. Seven 61-second clips plus a final 60-second
clip overlap for one second each. The animation is mostly flat color and the voice
has long gaps. This is a duration and synchronization stress test. It does not
predict throughput for high-motion native 1080p camera footage or continuous speech.

|Measure|Observed|
|---|---|
|Video|11,520 frames, H.264 High level 4.0, yuv420p, 480.000 s|
|Audio|AAC LC mono, 48 kHz, 480.000 s, both streams start at zero|
|SRT to mov_text and back|32/32 exact cue and timestamp matches|
|Decoded speech onset relative to cue|0.875–14.500 ms, median 7.125 ms|
|Transition checks|7/7 sampled background blends between the two adjacent colors|
|FFmpeg encoding|137.992 s wall, 254.375 CPU seconds|
|Full error-fatal video and audio decode|19.314 s|
|Timed advance command|157.46 s wall, 287.39 user + 2.40 system CPU seconds, 184% CPU, 3.05× real time|
|Maximum RSS from GNU time|498,140 KiB (486.46 MiB), zero swaps reported|
|Allocated workspace before and after advance|21,819,392 → 30,404,608 bytes, via du -B1 -s|
|MP4 size|8,550,325 bytes (8.15 MiB)|
|SHA-256|8f8297d852d0bb0be0e49d3fd52e8fe833a4d2750ee559812f61b92fcb837103|

Single successful run, two logical CPUs available to the encoder. Other development
checks ran concurrently. CPU percent uses one logical CPU as 100%. GNU time reports
the largest process high-water RSS, not a sampled sum across the process tree. Disk
figures are snapshots, not high-water marks. Asset generation, earlier failed run
and independent verification are outside the timed advance command.

FFprobe metadata, strict full decode, output checksum, source fingerprints and
SQLite integrity passed. For the second check, production.benchmark extracts SRT,
finds the first sample above magnitude 300 around each expected marker at 8 kHz,
and samples the red channel at four frames per second before, during and after
each transition. This checks onset against designed markers, not word alignment.
A frame was inspected visually. Hardware player compatibility and a complete human
watch-through remain untested. The project is pending final review. Synthetic rights
records explicitly deny commercial use.

The initial eight-clip encode failed the exact frame check. A smaller reproduction
showed 11,521 frames. FFmpeg 6 chained fades need constant-rate normalization before
trimming to the requested frame count. Applying this to a single fade removed one
frame in the vertical fixture, so the change is restricted to chained overlaps.
The final benchmark exercised the corrected timeline. Later edits tightened recovery
identity and input rechecks, so repeat the test before using these timings as a baseline
for an exact release build.

### Reproduce in a fresh subdirectory

Run from the checkout after the environment setup in RENDERING.md. The fixture
script issues simulated approvals only inside a newly created private workspace.

```bash
source .venv/bin/activate
export PATH="$VIRTUAL_ENV/lib/python3.12/site-packages/ffmpeg/binaries:$PATH"
mkdir -p .render-demo
root=.render-demo/eight-repeat
python tests/long_form.py "$root"
du -B1 -s "$root"
/usr/bin/time -v -o "$root/time.txt" python -m production advance 1 --root "$root" --step render --revision 1 --file "$root/render.json"
du -B1 -s "$root"
python -m production.benchmark "$root"
python -m production inspect 1 --root "$root"
```

Stop on any error. Never reuse an existing directory for the generator. To check
the saved result without rendering again run
`python -m production.benchmark .render-demo/eight`. The independent check output
was saved at `.render-demo/validation.json`. Timing and worker logs are in
`.render-demo/eight/time.txt` and `.render-demo/eight/.jobs/p1-r1/events.jsonl`.
