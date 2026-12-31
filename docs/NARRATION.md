# Local narration candidates for Pantheon

Recommend auditioning **Piper first**, on CPU, using an exact, reviewed voice revision.
For US English consider the retrained Sam medium model if its training chain and use
terms check out. Compare Kokoro second for delivery quality. Keep the existing eSpeak
NG fixture for rapid timing tests. No new engine was installed, no model was downloaded
and no voice was cloned in this evaluation.

|Candidate|Delivery and voices|CPU, memory and acceleration|Setup and long scripts|Commercial review|
|---|---|---|---|---|
|[eSpeak NG](https://github.com/espeak-ng/espeak-ng)|Compact formant voice, clear for tests but mechanical for extended listening. More than 100 languages and accents.|CPU only in this workflow. Least memory pressure expected. No neural weights.|Existing test wheel with native callback. Feed one utterance at a time. Useful for validating alignment and pauses.|GPL software. Review distribution and voice data separately. Keep test outputs private.|
|[Piper](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/API_PYTHON.md)|Neural voices vary by recording and language. Good first candidate for consistent explanatory speech. [Voice catalog](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/sam/medium) lists 35 languages.|CPU ONNX inference with optional CUDA via onnxruntime-gpu. Example medium voice is about 63 MB on disk. Lower expected footprint than Kokoro.|Moderate. Python package, model and matching configuration. Reuse one loaded voice, stream sentence chunks and insert measured silence.|[Engine GPL-3.0-or-later](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md). Check every base dataset and model card against the [commercial use notes](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md). Names can survive retraining. Older Lessac-derived copies may have restrictive terms.|
|[Kokoro 82M](https://huggingface.co/hexgrad/Kokoro-82M)|Promising for expressive delivery. [Voice guide](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md) lists 20 US and eight British English voices and multilingual choices.|82 million parameters, roughly 328 MB for FP32 weights alone. [ONNX implementation](https://github.com/thewh1teagle/kokoro-onnx) reports near real time on Apple M1. That does not establish Pantheon speed. CPU or compatible accelerator via runtime.|More moving parts. Python pipeline or ONNX plus voices and language front end. Split at punctuation, aim for 100–200 tokens, check short fragments and names.|Apache 2.0 weights. Check voice pack, conversion and phonemizer licenses, attribution and any voice restrictions separately.|

Disk sizes are not RAM measurements. No unapproved neural benchmarks or subjective voice
tests were performed. No GPU assumed. With 32 GB shared memory, start with one CPU-only
voice process, two available logical CPUs and a 4 GiB trial budget, separate from encoding.
Measure real-time factor (elapsed seconds divided by generated seconds), peak RSS and
first-sentence latency on the same 90-second script. Test an eight-minute script only
after checking pronunciation, listening fatigue, pacing and gaps. Compare blind at
matched loudness. Prefer a real-time factor below 1, no clipped words, consistent names
and approved model provenance. Save segment durations and checksums for selective retries.

Before acquiring anything, approve the exact engine, voice, version, download source,
license evidence and storage budget. Model terms do not establish individual consent.
Keep credentials and user data out of benchmark material.
