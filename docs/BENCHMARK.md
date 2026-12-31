# Time in motion — local 1080p benchmark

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

## Reproduce in a fresh subdirectory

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
