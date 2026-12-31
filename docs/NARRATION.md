# Local narration evaluation

**Default voice: Kokoro `am_michael`.** The owner chose it on 2026-12-30 by listening to sample
C-standard in the blind comparison below. The other three voices stay available with `--voice`.

Sources were read on 2026-12-30.

|Question|Piper|Kokoro 82M|
|---|---|---|
|Engine license|[GPL-3.0-or-later](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md)|[Apache 2.0 weights](https://huggingface.co/hexgrad/Kokoro-82M). The [ONNX package](https://github.com/thewh1teagle/kokoro-onnx) is MIT. Its espeak-ng and phonemizer dependencies are GPL-3.0.|
|Voice license|Separate for every voice, see below|Published with the Apache 2.0 weights. The card says training used permissive or non-copyrighted audio.|
|English voices|Many US and British voices of varying quality|20 American and 8 British. The [publisher's grades](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md) run from A (`af_heart`) to F+. Best male voices are C+.|
|Published speed|No CPU benchmark|"Near real-time" on an Apple M1, no figures|
|Published memory|None for CPU|None. Model file about 300 MB, or 110 MB quantized.|
|Long scripts|Returns one chunk per sentence. The caller adds pauses.|Best at 100 to 200 tokens per chunk, weak below 20, rushed above 400|
|Python|`pip install piper-tts`, module `piper_tts`|`pip install kokoro-onnx`, Python 3.10 to 3.14. The original `kokoro` package also needs a system espeak-ng.|
|Acceleration|NVIDIA CUDA through onnxruntime-gpu|GPU listed as supported, without details|
|On Pantheon|CPU only. No AMD support is documented.|CPU only. No AMD support is documented.|

## Piper voices and commercial use

Piper grants no rights to its voices. They depend on every dataset in the training chain, and
the project keeps a [commercial use list](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md).

|Voice (US English)|Dataset terms|Publisher's commercial list|
|---|---|---|
|ljspeech, norman, john, kristin|Public domain|Listed|
|joe|CC0|Listed|
|sam|Apache 2.0, CC0 base|Listed|
|lessac|Research only. Commercial use of its output is excluded.|**Avoid**|
|ryan|CC BY-NC-SA 4.0|**Avoid**|
|amy, bryce|License or base not documented|**Avoid**|

Some voices were retrained in late 2026 under the same filename. An older download can still
descend from lessac. Check the Training line of the exact model card and save it as rights
evidence. The GPL covers the engine when it is distributed. Whether that matters here depends
on how you share this project, so keep the engine as a separate program and get legal advice
before bundling it. None of this is legal advice.

## Test material

Every engine gets the same files from `templates/narration/`.

|Test|Input|What it shows|
|---|---|---|
|Standard|`standard.txt`, 226 words|Naturalness, pacing, a question, numbers and names|
|Pronunciation|`pronunciation.txt`, 83 words|Dates, units, homographs, place names, currency|
|Long form|`standard.txt` read 7 times without a restart, over 8 minutes|Drift. Identical passes make any change in pace or level visible.|

`python -m production.narration voice.wav --script FILE --elapsed SECONDS --repeats N` measures
any engine the same way: length, words per minute, real-time factor (synthesis time divided by
audio length), clipping, pauses and level drift. It cannot judge naturalness or wrong words.

### Baseline with the installed eSpeak NG test voice

|Input|Audio|Real-time factor|Words per minute|Longest pause|Level drift|
|---|---:|---:|---:|---:|---:|
|standard, once|71.6 s|0.0013|189|0.56 s|-0.45 dB|
|standard, 5 passes|357.9 s|0.0013|189|0.56 s|-0.01 dB|
|pronunciation|38.5 s|0.0012|129|0.52 s|0.14 dB|

Measured on Pantheon with `tests/narration_baseline.py`. This voice is mechanical and only a
floor for comparison.

## Trial results

Run on 2026-12-30 with two CPU threads on separate cores, through `production.speak` and the
normal worker limits. Four voices ran at once, on different cores.

|Voice|Script|Audio|Real-time factor|Words per minute|Peak memory|Clipped|Drift|
|---|---|---:|---:|---:|---:|---:|---:|
|Kokoro af_heart|standard|76.3 s|0.87|178|673 MiB|0|-0.19 dB|
|Kokoro af_heart|long, 7 passes|538.6 s|0.63|176|844 MiB|0|-0.02 dB|
|Kokoro am_michael|standard|86.5 s|0.81|157|681 MiB|0|-0.07 dB|
|Kokoro am_michael|long, 7 passes|609.5 s|0.60|156|870 MiB|0|0.00 dB|
|Piper ljspeech|standard|81.7 s|0.13|166|371 MiB|0|0.68 dB|
|Piper ljspeech|long, 7 passes|572.7 s|0.11|166|447 MiB|0|-0.09 dB|
|Piper norman|standard|72.3 s|0.13|188|320 MiB|0|0.51 dB|
|Piper norman|long, 7 passes|512.3 s|0.12|185|375 MiB|0|0.12 dB|

A real-time factor of 0.63 means ten minutes of speech takes about six minutes. Memory includes
the measuring process. Every voice met the pass marks set before the trial: factor under 1, no
clipping and drift under 1 dB on the long script. **Correct words and naturalness were not
checked by a program.** No speech recognizer was installed.

Piper's default first touched full scale in every sentence, which also makes short sentences
louder than long ones. The adapter turns that off.

An 81-second 720p test video with the Kokoro voice passed sync (0 ms), captions (21 of 21) and
speech level checks. Its picture was generated, not camera footage.

### Listening result

The owner compared the voices as A to D at similar loudness and chose C, Kokoro `am_michael`. No
scores or notes on wrong words were recorded, so check pronunciation in each real script. The
samples and their key are in `.narration/listen/`.

## Use

```bash
python -m production.speak script.txt voice.wav
```

|Voice file|Voice|
|---|---|
|kokoro-male.json (default)|am_michael|
|kokoro.json|af_heart|
|piper.json, piper-male.json|ljspeech, norman|

It writes `voice.wav`, `voice.srt` and `voice.rights.json` and never overwrites. Sentence times are
exact. Cues within a sentence are shared out by length. Captions start at zero, so keep
`delay_ms` at 0 in the render plan or move the captions by the same amount. The rights record
starts unverified, unapproved and not commercial. The media step refuses it until a person has
checked the license, added the saved model card as evidence and changed those fields.

Text is not rewritten. Spell out anything a voice reads wrongly.

## Installed files

Everything is under `.narration/` (about 700 MB, ignored by Git) in its own Python environment.

|Item|Version|Check|
|---|---|---|
|kokoro-onnx|0.7.0|Pinned, versions in `.narration/freeze.txt`|
|piper-tts|1.9.3|Pinned|
|Kokoro model and voices|release model-files-v1.1|SHA-256 matches GitHub's published digests|
|Piper ljspeech and norman|piper-voices revision 8d2c956a|SHA-256 matches Hugging Face. Both cards say public domain and trained from scratch.|

Voice files hold the checksums, and a changed model is refused. Piper and Kokoro's phonemizer
are GPL-3.0 and stay outside this repository and its environment.
