#!/usr/bin/env bash
# Install the Python environments. Safe to re-run: uv skips what is already installed.
# torch always goes in first, from the PyTorch index, in its own step (a later resolver step must not replace it).
# Needs tools/ComfyUI cloned first (see README).
set -u
cd "$(dirname "$0")/.." || exit 1
source scripts/env.sh

step() { echo "=== $1"; }

step "comfy: venv"
[ -x "$PY_COMFY" ] || uv venv .venv-comfy --python 3.13 -q || exit 10
step "comfy: torch cu130"
uv pip install --python "$PY_COMFY" -q "torch==2.14.1+cu130" "torchvision==0.29.1+cu130" --index-url https://download.pytorch.org/whl/cu130 || exit 11
step "comfy: requirements"
uv pip install --python "$PY_COMFY" -q -r tools/ComfyUI/requirements.txt || exit 12
uv pip install --python "$PY_COMFY" -q opencv-python-headless || exit 13
step "comfy: selfcheck"
"$PY_COMFY" scripts/selfcheck_torch.py 13 || exit 14

step "tts: venv"
[ -x "$PY_TTS" ] || uv venv .venv-tts --python 3.12 -q || exit 21
step "tts: torch cu128"
uv pip install --python "$PY_TTS" -q "torch==2.11.0+cu128" "torchaudio==2.11.0+cu128" --index-url https://download.pytorch.org/whl/cu128 || exit 22
step "tts: packages"
uv pip install --python "$PY_TTS" -q "voxcpm==2.0.3" setuptools "faster-whisper==1.2.1" "ctranslate2>=4.9.1,<5" "av<19" soundfile || exit 23
step "tts: selfcheck"
"$PY_TTS" scripts/selfcheck_torch.py 12 || exit 24

step "dl: venv (model downloads only)"
[ -x "$PY_DL" ] || uv venv .venv-dl --python 3.12 -q || exit 31
uv pip install --python "$PY_DL" -q "huggingface_hub==2.6.0" || exit 32
echo "=== ALL OK"
