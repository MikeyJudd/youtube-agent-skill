# Local narration evaluation

**Recommendation: trial Kokoro 82M first for quality and Piper with the `ljspeech` or `norman`
voice as the lightweight alternative.** Both can run on the CPU and both have a usable
commercial path. This replaces the earlier suggestion to start with Piper alone. Its own
documentation now shows which voices to avoid, and Kokoro's weights carry one clear license.
Neither engine is installed, no model was downloaded and nothing was heard. Quality comments
below come from the publishers.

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
floor for comparison. Neural engines will be far slower.

## Proposed trial, needs approval

1. A separate virtual environment outside this checkout's `.venv`, on the data disk.
2. Install `kokoro-onnx` with `kokoro-v1.0.onnx` and `voices-v1.0.bin`, and `piper-tts` with
   the medium `ljspeech` and `norman` voices. Allow 2 GB. Pin versions, record every checksum and
   save each model card.
3. Run the three tests with two CPU threads and a 4 GiB ceiling. Record speed and peak memory.
4. Listen blind at matched loudness. Pass marks: real-time factor under 1, no clipping, no
   wrong words in the standard script, level drift under 1 dB.
5. Build an adapter only for the winner, with voice and license recorded as a version 2
   [rights record](RIGHTS.md) of origin `ai_generated`.

No system packages, voice cloning, accounts or payments are involved.
