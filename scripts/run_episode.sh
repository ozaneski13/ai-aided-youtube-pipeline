#!/usr/bin/env bash
# One episode end to end. Every stage resumes where it stopped, so running this again is safe.
# Usage: bash scripts/run_episode.sh <series> <episode>      e.g. bash scripts/run_episode.sh vows s01e01
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/env.sh
SERIES="${1:?series slug, for example vows}"
EP="${2:?episode id, for example s01e01}"

"$PY_TTS" scripts/stage_tts.py "$SERIES" "$EP"
"$PY_TTS" scripts/stage_timeline.py "$SERIES" "$EP"
"$PY_COMFY" scripts/stage_images.py "$SERIES" "$EP"
"$PY_COMFY" scripts/stage_i2v.py "$SERIES" "$EP"
"$PY_COMFY" scripts/stage_visual.py "$SERIES" "$EP"
"$PY_COMFY" scripts/stage_music.py "$SERIES" "$EP"
"$PY_COMFY" scripts/stage_render.py "$SERIES" "$EP"
"$PY_TTS" scripts/stage_check.py "$SERIES" "$EP"
