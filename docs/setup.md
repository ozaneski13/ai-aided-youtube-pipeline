# Setup

## What it was built and tested on

The pipeline was developed and run on one machine. Use this as a reference point, not as a minimum: other cards can
run it with other models or settings, see [hardware-and-model-choices.md](hardware-and-model-choices.md).

| | Test machine | Notes |
|---|---|---|
| OS | Windows 11 | Only Windows was tried. The Windows-specific parts: the Task Scheduler scripts, `pythonw.exe` to run without windows, `.venv/Scripts/python.exe` paths, a Windows job object that ties ComfyUI to its stage (`common.tie_to_parent`), and the caption font Segoe UI Black from `C:\Windows\Fonts`. Most of the code is plain Python and would port to Linux with work, but that has not been tried. |
| GPU | NVIDIA RTX 5080, 16 GB | Encoding uses NVENC (`h264_nvenc`). Each model loads alone, but whole-card VRAM peaked at 14 to 15.5 GB with a game and a browser also open. The torch builds (cu130 and cu128) need a recent NVIDIA driver. |
| RAM | 32 GB | |
| Disk | | About 65 GB for models and environments plus about 1.8 GiB per episode. |

Software:

- **[Git for Windows](https://git-scm.com/download/win)** (its Git Bash runs the `.sh` scripts).
- **[uv](https://docs.astral.sh/uv/)** to create the Python environments. It downloads Python 3.13 and 3.12 itself.
- **ffmpeg and ffprobe** with libass and NVENC, for example the "full" build from gyan.dev (`winget install Gyan.FFmpeg`).
- **An AI to write the story.** This project used the Claude desktop app with a subscription (a scheduled task).
  Any other capable LLM works, or you can write the story days yourself: [story-ai.md](story-ai.md).

## Steps

Run these in Git Bash from the repository root.

1. **Clone ComfyUI into `tools/ComfyUI`, pinned to the commit this was built and tested on:**
   ```bash
   git clone https://github.com/Comfy-Org/ComfyUI.git tools/ComfyUI
   git -C tools/ComfyUI checkout 4ff9e8438fef74e5953a852e9ce22b738f0c837a
   ```
   No custom nodes are needed; the graphs use only built-in ComfyUI nodes.

2. **Create the three Python environments:**
   ```bash
   bash scripts/setup_envs.sh
   ```
   This makes `.venv-comfy` (Python 3.13, torch 2.14.1+cu130, ComfyUI's requirements, OpenCV), `.venv-tts`
   (Python 3.12, torch 2.11.0+cu128, VoxCPM2 2.0.3, faster-whisper 1.2.1) and `.venv-dl` (Python 3.12,
   huggingface_hub, downloads only). The two main environments cannot be merged: they need different torch builds.
   The script ends with `=== ALL OK`; a numbered exit code tells you which step failed.

3. **Download the models:**
   ```bash
   .venv-dl/Scripts/python.exe scripts/fetch_models.py --set main
   .venv-dl/Scripts/python.exe scripts/fetch_models.py --ids qwen35-4b
   ```
   Downloads are resumable and checked by size and sha256 (`models/_state.json`).

4. **Download the speech recogniser** into your user Hugging Face cache, where the speech stage looks for it
   (`~/.cache/huggingface/hub`, not the repository's `.cache`):
   ```bash
   .venv-dl/Scripts/python.exe -c "from huggingface_hub import snapshot_download as s; s('Systran/faster-whisper-large-v3', cache_dir='$HOME/.cache/huggingface/hub')"
   ```

5. **Download the upscaler** to `models/upscale_models/realesr-animevideov3.pth` from
   <https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-animevideov3.pth>.
   (Or set `"render": {"clip_upscale": "lanczos"}` in `config/pipeline.json` to skip it, at some cost in sharpness.)

6. **Tell the pipeline where ffmpeg is (optional).** If ffmpeg is on your PATH you can skip this. Otherwise copy
   `config/local.example.json` to `config/local.json` (git-ignored) and set `ffmpeg_dir` to the folder that holds
   `ffmpeg.exe`. The morning run puts it first on PATH for everything it starts.

7. **Model paths for ComfyUI.** `config/extra_model_paths.yaml` points ComfyUI at `../models/`, relative to the
   config folder, so it works wherever the repository is. Nothing to edit.

8. **Check the setup:**
   ```bash
   bash scripts/run_tests.sh
   ```
   No model is loaded and nothing is uploaded; the fixture render needs ffmpeg with NVENC. On a fresh clone you
   should see 345 tests, all OK, with 7 skipped: six of them read a produced episode of the example series
   (`runs/vows/...`), which is not in git. To test the scheduled path without the story AI or Git Bash around it,
   double-click `scripts/smoke_outside_app.bat`: it checks the environments, GPU, ffmpeg, the recogniser and a
   windowless dry morning run, and writes `runs/_smoke/smoke.log`.

Then produce one episode by hand (see [running-and-outputs.md](running-and-outputs.md)) before you schedule anything.
Next: [youtube-setup.md](youtube-setup.md) and [scheduling.md](scheduling.md).

## Things that live outside the repository

A new clone or a moved folder needs each of these again (none are in git):

- ComfyUI in `tools/ComfyUI` and the models in `models/` (both inside the folder, git-ignored).
- The Python base interpreters uv installs for the environments.
- ffmpeg and ffprobe, and `config/local.json` if you use it.
- faster-whisper large-v3 in the user Hugging Face cache (step 4).
- The Segoe UI Black font from Windows.
- `secrets/youtube/` with the OAuth client and tokens ([youtube-setup.md](youtube-setup.md)).
- The scheduled tasks ([scheduling.md](scheduling.md)); the story task prompt has a `<REPO>` placeholder to fill in.
