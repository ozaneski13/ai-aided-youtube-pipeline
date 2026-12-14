# Lane tts-asr: VoxCPM2 speech + faster-whisper check (Windows, RTX 5080)
Researched 2026-12-05. English only. UNVERIFIED = not read in a primary source today.

## 1. VoxCPM2 install
- PyPI `voxcpm` latest **2.0.3** (2026-05-11), pure wheel `voxcpm-2.0.3-py3-none-any.whl`, `requires_python >=3.10`. https://pypi.org/pypi/voxcpm/json
- README: "Python ≥ 3.10 (<3.13), PyTorch ≥ 2.5.0, CUDA ≥ 12.0". FAQ: 3.10–3.12 recommended, 3.14+ fails. **Use CPython 3.12.** https://raw.githubusercontent.com/OpenBMB/VoxCPM/main/README.md , https://voxcpm.readthedocs.io/en/latest/faq.html
- Deps (PyPI): torch>=2.5.0, torchaudio>=2.5.0, torchcodec, transformers>=4.36.2, einops, gradio>=6,<7, inflect, addict, wetext, modelscope>=1.22.0, datasets>=3,<4, huggingface-hub, pydantic, tqdm, simplejson, sortedcontainers, soundfile, librosa, matplotlib, funasr, spaces, argbind, safetensors.
- Windows-risky deps, checked today:
  - `wetext` -> `kaldifst` 1.9.2 has cp310/311/312 win_amd64 wheels: OK.
  - `torchcodec` 1.0.0 (2026-12-02): win wheel, needs py>=3.11 and torch>=2.11 (compat table), CPU-only on Windows, needs **shared** FFmpeg DLLs (4–9). The gyan.dev "full" ffmpeg.exe is probably not the shared build (UNVERIFIED). VoxCPM2 inference loads audio with `librosa.load` (src/voxcpm/model/voxcpm2.py line ~417), not torchaudio, so torchcodec should not be hit. If `libtorchcodec` errors appear, use the FAQ fix (FFmpeg shared build on PATH) or save/load audio only via soundfile. https://raw.githubusercontent.com/meta-pytorch/torchcodec/main/README.md
  - `triton`: do **not** install. Without triton, `optimize()` raises "triton is not installed" internally, catches it and prints `Warning: torch.compile disabled`, so it falls back to eager (voxcpm2.py lines 286-299). Always pass `optimize=False` anyway. Issue #419 (open): with triton present but no C compiler, the first generate() crashes because the fallback never runs.
  - `funasr` and `gradio` are heavy pure-python packages. `pkg_resources` missing -> `uv pip install setuptools` (FAQ #189).
- torchaudio 2.11.0+cu128 win wheels exist for cp311/312/313 (checked https://download.pytorch.org/whl/cu128/torchaudio/).

```bash
cd <REPO>
uv venv .venv-tts --python 3.12
uv pip install --python .venv-tts/Scripts/python.exe torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu128
uv pip install --python .venv-tts/Scripts/python.exe voxcpm==2.0.3 setuptools "faster-whisper==1.2.1" "ctranslate2>=4.9.1,<5" "av<19"
.venv-tts/Scripts/python.exe -c "import torch;print(torch.__version__, torch.cuda.get_device_capability())"   # expect 2.11.0+cu128 (12, 0)
.venv-tts/Scripts/python.exe -c "import torch,os;print([f for f in os.listdir(os.path.join(os.path.dirname(torch.__file__),'lib')) if 'cublas' in f or 'cudnn' in f])"
```
Pitfall: check that the second install did not replace torch with a CPU build. If it did, re-run the first command with `--reinstall-package torch --reinstall-package torchaudio`.

Weights (HF `openbmb/VoxCPM2`, apache-2.0, ungated; files: audiovae.pth, config.json, model.safetensors, tokenizer.json, tokenizer_config.json, special_tokens_map.json, tokenization_voxcpm2.py). https://huggingface.co/api/models/openbmb/VoxCPM2
```bash
.venv-tts/Scripts/python.exe -c "from huggingface_hub import snapshot_download as s; print(s('openbmb/VoxCPM2', local_dir='<REPO>/models/VoxCPM2'))"
```

## 2. Python API (from core.py and README, read today)
`VoxCPM.from_pretrained(hf_model_id="openbmb/VoxCPM2", load_denoiser=True, zipenhancer_model_id="iic/speech_zipenhancer_ans_multiloss_16k_base", cache_dir=None, local_files_only=False, optimize=True, device=None, lora_config=None, lora_weights_path=None)`. `hf_model_id` can be a local folder.
`generate(text, prompt_wav_path=None, prompt_text=None, reference_wav_path=None, cfg_value=2.0, inference_timesteps=10, min_len=2, max_len=4096, normalize=False, denoise=False, retry_badcase=True, retry_badcase_max_times=3, retry_badcase_ratio_threshold=6.0, seed=None)` returns np.ndarray. `generate_streaming(...)` has the same arguments and yields chunks.
https://raw.githubusercontent.com/OpenBMB/VoxCPM/main/src/voxcpm/core.py
- Output rate: `model.tts_model.sample_rate` = 48 kHz (README "directly outputs 48kHz"; nano-vllm example writes 48000). Reference audio is encoded at 16 kHz internally.
- **No speed argument.** Speed and emotion are set only by a parenthesised instruction at the start of `text`.
- `load_denoiser=False` avoids the ModelScope ZipEnhancer download. Keep `denoise=False`.
- `normalize=True` expands numbers and dates; README example uses `seed=42`.

```python
import soundfile as sf
from voxcpm import VoxCPM
M = "<REPO>/models/VoxCPM2"
model = VoxCPM.from_pretrained(M, load_denoiser=False, optimize=False, device="cuda", local_files_only=True)
SR = model.tts_model.sample_rate  # 48000

# plain TTS
wav = model.generate(text="The lighthouse went dark at midnight.", cfg_value=2.0, inference_timesteps=10, seed=42, normalize=True)
sf.write("narr_001.wav", wav, SR)

# voice design: description in parentheses at the start of text (README format)
wav = model.generate(text="(A middle-aged man, deep calm narrator voice, slow pace)The lighthouse went dark at midnight, and nobody noticed.",
                     cfg_value=2.0, inference_timesteps=10, seed=7)
sf.write("voices/narrator_ref.wav", wav, SR)   # 5-30 s of clean speech is the guide's range for references

# controllable clone: timbre from the reference plus a style instruction (no transcript needed)
wav = model.generate(text="(slightly faster, cheerful tone)We made it!", reference_wav_path="voices/narrator_ref.wav", cfg_value=2.0, inference_timesteps=10, seed=7)

# hi-fi clone for character consistency: same clip as prompt and reference, with its exact transcript
wav = model.generate(text="Line 12 of the script.",
                     prompt_wav_path="voices/narrator_ref.wav", prompt_text="The lighthouse went dark at midnight, and nobody noticed.",
                     reference_wav_path="voices/narrator_ref.wav", cfg_value=2.0, inference_timesteps=10, seed=7)
```
Consistency recipe (usage guide "Keeping a consistent voice"):
- Design each character once, listen and pick a take, then freeze it as `voices/<char>.wav`.
- Get its transcript from faster-whisper (the guide says "Use ASR to get the transcript").
- Reuse the same reference for every line. Without a reference "generates a random voice each time".
- In hi-fi mode (prompt_wav + prompt_text) the control instruction is ignored. For per-line emotion, use reference_wav_path only with a "(angry, shouting)" prefix.
- LoRA fine-tuning is the "production-grade" option.
https://voxcpm.readthedocs.io/en/latest/usage_guide.html

CLI equivalent: `voxcpm design --text ... --control "..." --seed 42 --output out.wav`, `voxcpm clone --text ... --prompt-audio a.wav --prompt-text "..." --reference-audio a.wav --output out.wav`, `voxcpm batch --input in.txt --output-dir outs`. CPU flags: `--device cpu --no-optimize`.

## 3. Limits and behaviour
- `max_len=4096` is the token cap per call; the model KV cache is `max_length: 8192` (voxcpm2.py). No documented character limit. The guide says long text causes "gradual speed-up or buzzing", OOM from KV-cache growth, and "generations that never stop". **Split into one sentence (or 1-2 short sentences) per call** and concatenate with np.concatenate. Split on sentences rather than relying on punctuation for pauses.
- Very short inputs ("Hello") sound weak because training used a minimum of about 1 s. Make each call at least a few seconds long, or merge short lines.
- cfg 1.0–2.0: more natural, may drift from the text. 2.0: default. 2.0–3.0: more noise and artifacts. For noisy or buzzy long output use **1.5–1.6**. `inference_timesteps` 4–30 is recommended (more steps = more detail, slower).
- Leading or trailing artifacts: keep retry_badcase=True, lower cfg, trim with `librosa.effects.trim(wav)`. `retry_badcase` retries when the audio-to-text length ratio is beyond 6.0.
- Voice design and controllable clone "can vary between runs — try 1~3 times" (README Risks). Issue #483 (2026-12-05): frequent artifacts in all languages, regeneration needed. **Plan an ASR check plus an automatic retry with a new seed.**
- Speed and VRAM: README/FAQ give about 8 GB VRAM and RTF about 0.30 on an RTX 4090 *with torch.compile*. Eager mode (optimize=False) is slower; the number is not published. Issue #472: stock 2.0.3 peaked at 6.3 GB process VRAM, RTF 0.375 on a 10 GB card. With about 11 GB free here it fits, but **never load it together with ComfyUI models**. Unload with `del model; gc.collect(); torch.cuda.empty_cache()`.
- CUDA Graphs (compile mode) break when called from a background thread (FAQ). Call from the main thread.

## 4. License, watermark, cloning rules
- Code and weights are Apache-2.0 (README "License"; HF cardData license apache-2.0). No watermark found in core.py (grep "watermark" = 0) or in the README.
- README Risks: impersonation, fraud and disinformation are "strictly forbidden", and marking AI content is "strongly" recommended. Recommendation: clone only voices that are designed or owned. Open issues #475/#478 ask about licensing scope and training-data provenance; no answers yet.

## 5. English fallbacks
**Kokoro** (`kokoro` 0.9.4, 2025-04-05; py >=3.10,<3.13; weights hexgrad/Kokoro-82M apache-2.0). There is no voice cloning, only fixed voices, so character voices come from voice choice. Needs **espeak-ng** (Windows: the `.msi` from github.com/espeak-ng/espeak-ng/releases, a system install that needs the owner's OK). https://raw.githubusercontent.com/hexgrad/kokoro/main/README.md
```bash
uv pip install --python .venv-tts/Scripts/python.exe "kokoro>=0.9.4" soundfile
```
```python
from kokoro import KPipeline; import soundfile as sf
p = KPipeline(lang_code='a')   # 'a' = American English
for i,(gs,ps,audio) in enumerate(p("Text here.", voice='af_heart')): sf.write(f"k{i}.wav", audio, 24000)
```
UNVERIFIED: misaki[en] may download a spaCy English model on first run.

**Chatterbox** (`chatterbox-tts` 0.1.7, 2026-03-26; MIT code; HF ResembleAI/chatterbox and chatterbox-turbo are MIT). README: "retired research ... no longer maintained" since Aug 2026. Every output carries a **Perth watermark**. Pins `torch==2.6.0`, `torchaudio==2.6.0` (py<3.14), `transformers==5.2.0`, `numpy<2`, `gradio==6.8.0`. torch 2.6 predates cu128 Blackwell wheels, so use a separate venv with overrides (UNVERIFIED that it runs on torch 2.11):
```bash
uv venv .venv-cb --python 3.11
uv pip install --python .venv-cb/Scripts/python.exe torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu128
printf "torch==2.11.0\ntorchaudio==2.11.0\n" > cb-overrides.txt
uv pip install --python .venv-cb/Scripts/python.exe chatterbox-tts --override cb-overrides.txt
```
```python
import torchaudio as ta; from chatterbox.tts_turbo import ChatterboxTurboTTS
m = ChatterboxTurboTTS.from_pretrained(device="cuda"); wav = m.generate("Hi [laugh] there.", audio_prompt_path="ref10s.wav"); ta.save("cb.wav", wav, m.sr)
```
Original model: `from chatterbox.tts import ChatterboxTTS`; `generate(text, audio_prompt_path=..., exaggeration=0.5, cfg_weight=0.5)` (defaults from README tips). Turbo requires a reference clip. https://raw.githubusercontent.com/resemble-ai/chatterbox/master/README.md

## 6. faster-whisper on Windows + RTX 50
- `faster-whisper` **1.2.1** (2025-10-31) is still the latest on PyPI. Deps: ctranslate2>=4.0,<5, tokenizers, onnxruntime, `av>=11`, huggingface-hub.
- **Pin `av<19`**: PyAV 19 removed `metadata_errors`, so a fresh 1.2.1 install fails with `TypeError: open() got an unexpected keyword argument 'metadata_errors'`. Fixed on main, not on PyPI (issue #1738). Alternative: pass a numpy float32 16 kHz array instead of a path, since decode_audio is skipped then (UNVERIFIED).
- `ctranslate2` **4.9.2** (2026-12-04). Use **>=4.9.1**: "Add Blackwell targets to the CUDA 12 release builds" (CHANGELOG). The Windows wheel is built with CUDA **12.8**, `-DWITH_CUDNN=OFF`, `-DCUDA_DYNAMIC_LOADING=ON`, archs incl. `120-real` (python/tools/prepare_build_environment_windows.sh). **cuDNN is not needed on Windows; cuBLAS 12 is** (`cublas64_12.dll`, `cublasLt64_12.dll`).
- DLLs: ctranslate2/__init__.py only adds its own package dir and ROCm dirs. Issue #1726 (Win11, ct2 4.9.1): `os.add_dll_directory()` was **not enough**; putting `nvidia/cublas/bin` on **PATH** before creating the model worked, and cuDNN was not needed. Option A: put torch/lib on PATH (torch cu128 bundles cuBLAS; check with the listing command in section 1). Option B: `uv pip install nvidia-cublas-cu12` and put `site-packages/nvidia/cublas/bin` on PATH.
- compute_type: `float16` on GPU (README). `int8_float16` saves VRAM. Check with `ctranslate2.get_supported_compute_types("cuda")`.
- Cache: `"large-v3"` maps to `Systran/faster-whisper-large-v3` (utils.py), already in the HF cache. Use `local_files_only=True` (WhisperModel arg) for offline use.
```python
import os, torch
os.environ["PATH"] = os.path.join(os.path.dirname(torch.__file__), "lib") + os.pathsep + os.environ["PATH"]
# or: import nvidia.cublas; os.environ["PATH"] = os.path.join(nvidia.cublas.__path__[0], "bin") + os.pathsep + os.environ["PATH"]
from faster_whisper import WhisperModel
asr = WhisperModel("large-v3", device="cuda", compute_type="float16", local_files_only=True)
segments, info = asr.transcribe("line.wav", language="en", word_timestamps=True, beam_size=5, condition_on_previous_text=False)
for s in segments:            # generator: nothing runs until iterated
    for w in s.words:         # Word(start, end, word, probability)
        print(w.start, w.end, w.word, w.probability)
```
- QA use: normalise both texts (lowercase, strip punctuation), compute WER with your own Levenshtein. If WER > ~0.1 or a word has probability < 0.4, regenerate the line with another seed (thresholds are a suggestion and UNVERIFIED). Word timestamps also drive burned-in subtitle timing. Load ASR only after VoxCPM is unloaded, or run it on CPU with `compute_type="int8"` while VRAM is busy.
- Telemetry note: issue #1722/#1724 says the Silero VAD (onnxruntime) may emit ONNX Runtime telemetry. `vad_filter` is off by default in `WhisperModel.transcribe`; keep it off for short TTS lines.
https://raw.githubusercontent.com/SYSTRAN/faster-whisper/master/README.md , https://raw.githubusercontent.com/OpenNMT/CTranslate2/master/CHANGELOG.md

## 7. Pitfalls from the last 3 months (Sep–Dec 2026)
- faster-whisper 1.2.1 + PyAV 19 breaks decode: pin `av<19` (#1738, 2026-11-29).
- `cublas64_12.dll not found` on Windows: needs PATH, add_dll_directory is not enough (#1726, 2026-11-25).
- ctranslate2 <4.9.1 Windows wheels had no sm_120 target. Pin >=4.9.1 (CHANGELOG 2026-11-22).
- VoxCPM #419 (open): optimize=True with triton but no C compiler crashes on the first generate. Use optimize=False.
- VoxCPM #483 (2026-12-05): frequent artifacts, need to regenerate. #468/#471: attention runs over the whole 8192 KV cache (slow, unmerged). #472: low-VRAM patch (3.7 GB) only as a community proposal.
- torchcodec 1.0.0 (2026-12-02) needs py>=3.11 and torch>=2.11. With py3.10 the resolver picks an older torchcodec pinned to an older torch, which could pull a CPU torch: **use py3.12**.
- Chatterbox retired (Aug 2026), unmaintained.
