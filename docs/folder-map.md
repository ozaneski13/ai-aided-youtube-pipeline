# Folder map

```
config/            pipeline.json (sizes, steps, models), extra_model_paths.yaml (ComfyUI), local.example.json
docs/              this documentation; story-format.md (story files and rules), multilang.md (languages),
                   engineering-log.md (the development log of the first series: rulings and measurements)
research/          notes from the model and API research done before building (ComfyUI, FLUX.2, Wan 2.2,
                   speech, post-processing, YouTube API, a critique of the first plan)
scripts/           every stage, the night and morning runs, upload, story tools, setup and task scripts
series/vows/       the example series "Vows & Lies": series.json, episodes, queue, story
tests/             unit tests and the tiny fixture series
manifest.json      every model file: repo, size, license, what it is for

git-ignored, created by setup or by runs:
tools/ComfyUI/     ComfyUI clone            models/        model files
.venv-comfy/ .venv-tts/ .venv-dl/           runs/          everything generated
comfy_data/        ComfyUI's working dirs   .cache/        uv, Hugging Face and torch caches
secrets/youtube/   OAuth client and tokens  control/       pause files
config/local.json  your ffmpeg path
```

## Main scripts

| Script | Role |
|---|---|
| `morning_run.py` | The daily driver: lock, pause files, picking the day, night run, upload, compilation, report |
| `night_run.py` | Runs the stages over several episodes |
| `stage_*.py` | One stage each (see [how-it-works.md](how-it-works.md)) |
| `graphs.py`, `comfy_client.py` | ComfyUI graphs for stills, clips and music, and the client that starts ComfyUI and runs them |
| `qa_visual.py` | The visual judge and face identity helpers |
| `story.py`, `story_context.py`, `story_validate.py` | The story layer ([story-format.md](story-format.md)) |
| `story_task_prompt.md` | The prompt of the scheduled story task ([story-ai.md](story-ai.md)) |
| `upload.py`, `youtube_auth.py`, `analytics.py`, `compilation.py`, `cuts.py` | YouTube |
| `languages.py` | Per-language profiles ([multilang.md](multilang.md)) |
| `common.py` | Shared paths, series loading, memory gate, timing |
| `fetch_models.py`, `setup_envs.sh`, `env.sh` | Setup |
| `register_morning_task.*`, `unregister_morning_task.bat`, `smoke_outside_app.bat` | Scheduling and smoke test |

[engineering-log.md](engineering-log.md) is worth reading before you change anything: it records why things are the
way they are, what was measured, and what was tried and dropped.
