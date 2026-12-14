# Source this from every Bash call: keeps every cache inside the repository folder.
# ROOT is the repository root, found from this file's own location (on Git Bash as a Windows path, C:/...).
export ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && (pwd -W 2>/dev/null || pwd))"
export UV_CACHE_DIR="$ROOT/.cache/uv"
export HF_HOME="$ROOT/.cache/hf"
export TORCH_HOME="$ROOT/.cache/torch"
export HF_HUB_DISABLE_TELEMETRY=1
export HF_HUB_DISABLE_XET=1
export PYTHONUTF8=1
export PY_COMFY="$ROOT/.venv-comfy/Scripts/python.exe"
export PY_TTS="$ROOT/.venv-tts/Scripts/python.exe"
export PY_DL="$ROOT/.venv-dl/Scripts/python.exe"
