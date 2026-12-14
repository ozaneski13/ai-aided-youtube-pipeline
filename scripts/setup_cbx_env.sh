#!/usr/bin/env bash
# The Chatterbox environment for the Turkish speech A/B (an optional experiment; not used by the pipeline): Python 3.12 + the same torch as
# .venv-tts (the package pins torch 2.6.0, which has no kernels for the RTX 5080), chatterbox from a fixed GitHub
# commit (PyPI 0.1.7 cannot load the V3 multilingual model) without its own dependency pins, then its runtime
# dependencies. Safe to re-run. Remove = delete .venv-cbx and models/chatterbox.
set -u
cd "$(dirname "$0")/.." || exit 1
source scripts/env.sh
PY_CBX="$ROOT/.venv-cbx/Scripts/python.exe"
CBX_COMMIT=ab55923c
step() { echo "=== $1"; }

step "cbx: venv"
[ -x "$PY_CBX" ] || uv venv .venv-cbx --python 3.12 -q || exit 31
step "cbx: torch cu128"
uv pip install --python "$PY_CBX" -q "torch==2.11.0+cu128" "torchaudio==2.11.0+cu128" --index-url https://download.pytorch.org/whl/cu128 || exit 32
step "cbx: chatterbox $CBX_COMMIT (no dependencies)"
uv pip install --python "$PY_CBX" -q --no-deps "chatterbox-tts @ git+https://github.com/resemble-ai/chatterbox@$CBX_COMMIT" || exit 33
step "cbx: dependencies"
uv pip install --python "$PY_CBX" -q "numpy>=1.24,<2" "librosa==0.11.0" s3tokenizer "transformers==5.2.0" "diffusers==0.29.0" \
  "resemble-perth>=1.0.0" "conformer==0.3.2" "safetensors==0.5.3" omegaconf pyloudnorm soundfile huggingface_hub \
  "torch==2.11.0+cu128" "torchaudio==2.11.0+cu128" --extra-index-url https://download.pytorch.org/whl/cu128 \
  --index-strategy unsafe-best-match || exit 34
step "cbx: selfcheck"
"$PY_CBX" scripts/selfcheck_torch.py 12 || exit 35
"$PY_CBX" -c "import torch, chatterbox.mtl_tts as m; print('torch', torch.__version__, 'chatterbox ok', len(m.SUPPORTED_LANGUAGES), 'languages')" || exit 36
echo "=== ALL OK"
