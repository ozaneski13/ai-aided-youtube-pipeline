# Models and how each is used

All production models run locally. Sizes come from [`manifest.json`](../manifest.json) (GiB, read from Hugging Face).
`scripts/fetch_models.py` downloads and sha256-checks everything listed there.

These are the models this project was built and tested with on one 16 GB card. They are a choice that fit that
machine, not a requirement: [hardware-and-model-choices.md](hardware-and-model-choices.md) lists stronger and lighter
options per role and what to change to swap them.

| Model | Used for | Run through | Files (repo) | Size | License |
|---|---|---|---|---|---|
| FLUX.2 klein 4B | stills, character sheets, location plates, covers (4 steps, fp8 weights, fp4 text encoder) | ComfyUI | `Comfy-Org/Flux-2-Klein-4B`: model, `qwen_3_4b_fp4_flux2` text encoder, VAE | 7.22 + 3.58 + 0.31 | Apache-2.0 |
| Wan 2.2 TI2V-5B | image-to-video motion clips (up to 8 per episode) | ComfyUI | `Comfy-Org/Wan-2.2`: 5B model, umt5-xxl fp8 text encoder, VAE | 9.31 + 6.27 + 1.31 | Apache-2.0 |
| VoxCPM2 | voices: designs one reference clip per character from a description, then clones it for every line | Python (`.venv-tts`) | `openbmb/VoxCPM2` | 4.62 | Apache-2.0 |
| ACE-Step 1.5 (turbo) | one instrumental music track per episode | ComfyUI | `Comfy-Org/ACE-Step-1.5` | 9.34 | Apache-2.0 (see [licenses-and-policy.md](licenses-and-policy.md)) |
| faster-whisper large-v3 | checks every spoken take, gives word timing for captions, transcribes the final mix in the check | Python (`.venv-tts`) | `Systran/faster-whisper-large-v3` (downloaded separately, see [setup.md](setup.md)) | about 3 GB | MIT |
| Qwen3.5-4B | visual defect check of stills and clip frames | Python (`.venv-comfy`, transformers) | `Qwen/Qwen3.5-4B` | 8.70 | Apache-2.0 |
| Real-ESRGAN `realesr-animevideov3` | upscales clip frames to 1080x1920 | Python (spandrel) | GitHub release file (see [setup.md](setup.md)) | 0.01 | BSD-3-Clause |
| Claude (Opus 5.5 was used) | writes the story: weekly cards and daily drafts | Claude desktop app scheduled task | - | - | subscription |

The last row is the only part that is not local and not open. It is replaceable by any capable LLM or by writing
the story days by hand: [story-ai.md](story-ai.md).

## Where each model is wired in

| Model | Code | Setting |
|---|---|---|
| FLUX.2 klein 4B | `scripts/graphs.py` `klein()`, called by `stage_images.py` | `config/pipeline.json` `klein`: `unet`, `text_encoder`, `vae`, `weight_dtype`, sizes, `steps` |
| Wan 2.2 TI2V-5B | `scripts/graphs.py` `wan_i2v()`, called by `stage_i2v.py` | `config/pipeline.json` `wan`: sizes, `frames`, `steps`, `cfg`, `shift`, `max_clips` (file names are written in `graphs.py`) |
| ACE-Step 1.5 turbo | `scripts/graphs.py` `ace_step()`, called by `stage_music.py` | checkpoint name written in `graphs.py` |
| VoxCPM2 | `scripts/stage_tts.py` class `Speaker` | model folder `models/VoxCPM2` |
| faster-whisper large-v3 | `scripts/stage_tts.py` class `Checker` (also used by `stage_check.py`) | Hugging Face cache path written in `Checker` |
| Qwen3.5-4B | `scripts/qa_visual.py` class `VlmJudge`, called by `stage_visual.py` | `config/pipeline.json` `visual.model`, `visual.rounds` |
| Real-ESRGAN | `scripts/stage_render.py` class `ClipScaler` | `config/pipeline.json` `render.clip_upscale` (`esrgan` or `lanczos`) |

## Disk

Main set (`fetch_models.py --set main`): about 42 GiB. Plus Qwen3.5-4B (8.7 GiB), faster-whisper (about 3 GB) and
the Python environments (about 10 GiB measured). Plan for **about 65 GB** for models and environments, plus about
**1.8 GiB per produced episode** (nothing is deleted automatically, see [running-and-outputs.md](running-and-outputs.md)).

## Alternates in the manifest

`manifest.json` also lists alternates that were evaluated but are not used:

- the Wan 2.2 I2V 14B pair (high-noise and low-noise experts, fp8) with their 4-step LoRAs and the Wan 2.1 VAE,
- the full-size `qwen_3_4b` text encoder for FLUX.2 klein,
- Chatterbox, for an A/B test of Turkish speech against VoxCPM2 (`scripts/setup_cbx_env.sh` makes its environment),
- Qwen3-VL-4B-Instruct as a backup visual judge,
- two OpenCV face models (YuNet detector, SFace recogniser) for face identity checks.

Download them with `fetch_models.py --set alternates`, `--set qa`, or `--ids <id>,<id>`. The research notes behind
each choice are in `research/` (`flux2-klein.md`, `wan22-i2v.md`, `tts-asr.md`, `comfyui.md`).
