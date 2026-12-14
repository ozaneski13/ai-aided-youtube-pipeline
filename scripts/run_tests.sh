#!/usr/bin/env bash
# Unit tests in both environments. Exit code is non-zero if either set fails.
# Usage: bash scripts/run_tests.sh
cd "$(dirname "$0")/.."
source scripts/env.sh

"$PY_COMFY" -m unittest tests.test_tie tests.test_episode tests.test_render tests.test_images tests.test_i2v tests.test_music tests.test_series tests.test_fixture_series tests.test_night tests.test_upload tests.test_story tests.test_qa_visual tests.test_visual tests.test_morning tests.test_migrate tests.test_smoke_check tests.test_compilation tests.test_analytics tests.test_opening tests.test_cuts
comfy=$?
"$PY_TTS" -m unittest tests.test_tts tests.test_check tests.test_timeline tests.test_timeline_fit tests.test_languages
tts=$?
echo "comfy venv tests: exit $comfy; speech venv tests: exit $tts"
[ "$comfy" -eq 0 ] && [ "$tts" -eq 0 ]
