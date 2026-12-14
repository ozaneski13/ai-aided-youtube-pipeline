# AI-Aided YouTube Pipeline

A pipeline that runs a serialized YouTube Shorts channel with no human in the loop. Every morning it writes the next
three episodes of an ongoing story, produces them as vertical videos with open models running on your own GPU,
checks them, and schedules them on YouTube. Once a week it also joins the week's episodes into one long video, and
it leaves you a report of what happened.

It was built as an experiment: can a fully automatic system tell a story that stays consistent from day to day? It
does: the first channel ran on it in December 2026, with episodes written, produced and scheduled every day. Its
reach was small, so treat this as a working machine, not a recipe for views.

The example series in this repository is a soap-opera drama called **Vows & Lies** (`series/vows`). Drama is only the
genre of that example: the pipeline knows nothing about the story it is telling.

## How it works

```
06:00  story step (an AI; Claude in this project)  -> writes the next story day as a draft
       story_validate.py                           -> checks it with code, writes episode files, queues the day
06:00  morning run (Windows Task Scheduler)        -> takes the oldest ready day, then for each episode:
         speech -> timeline -> stills -> motion clips -> visual check -> music -> render -> check
       upload                                      -> private on YouTube with a scheduled publish time
       weekly compilation, morning report
```

- Each stage is its own process, so only one model is on the GPU at a time, and every stage resumes where it stopped.
- Every video is measured (length, loudness, black frames, a transcript of the final mix) and uploaded only if it passes.
- English and Turkish versions of each episode, about 2:30 each, 1080x1920.
- The pipeline code never calls a language model. The story is written by an outside step that only reads and
  writes files, so any AI, or you, can do it.

Details: [docs/how-it-works.md](docs/how-it-works.md).

## Models

All production models run locally and are open. They were chosen to fit the PC this was built on (RTX 5080 16 GB,
32 GB RAM); with a stronger or weaker machine you can use other models:
[docs/hardware-and-model-choices.md](docs/hardware-and-model-choices.md).

| Role | Model in this project |
|---|---|
| Stills, character sheets, covers | FLUX.2 klein 4B (ComfyUI) |
| Motion clips | Wan 2.2 TI2V-5B (ComfyUI) |
| Voices | VoxCPM2 |
| Music | ACE-Step 1.5 turbo (ComfyUI) |
| Speech check and caption timing | faster-whisper large-v3 |
| Visual defect check | Qwen3.5-4B |
| Clip upscaling | Real-ESRGAN animevideov3 |
| Story writing | Claude (Opus 5.5, desktop app scheduled task); replaceable: [docs/story-ai.md](docs/story-ai.md) |

## Quick start

1. On Windows 11 with an NVIDIA GPU (it was tested on a 16 GB card), install Git for Windows,
   [uv](https://docs.astral.sh/uv/) and ffmpeg with NVENC.
2. Clone ComfyUI into `tools/ComfyUI`, then run `bash scripts/setup_envs.sh` and download the models with
   `scripts/fetch_models.py` ([docs/setup.md](docs/setup.md) has every step).
3. Check the install: `bash scripts/run_tests.sh`.
4. Produce one episode by hand: `bash scripts/run_episode.sh vows s01e01`.
5. Connect YouTube ([docs/youtube-setup.md](docs/youtube-setup.md)) and try `scripts/upload.py vows s01e01 --dry-run`.
6. Set up the story step ([docs/story-ai.md](docs/story-ai.md)) and the morning task
   ([docs/scheduling.md](docs/scheduling.md)).

## Documentation

- [docs/how-it-works.md](docs/how-it-works.md): what it does, the daily flow, every stage, the story layer.
- [docs/models.md](docs/models.md): every model, sizes, licenses, where each is wired in.
- [docs/hardware-and-model-choices.md](docs/hardware-and-model-choices.md): stronger and lighter model options per role, and what to change.
- [docs/setup.md](docs/setup.md): the test machine, software and installation steps.
- [docs/youtube-setup.md](docs/youtube-setup.md): channel, OAuth sign-in, API quota.
- [docs/scheduling.md](docs/scheduling.md): the morning task, the story task, pause files.
- [docs/story-ai.md](docs/story-ai.md): how Claude was used, and how to use another AI or write by hand.
- [docs/customizing.md](docs/customizing.md): a new series, another language, quality settings.
- [docs/running-and-outputs.md](docs/running-and-outputs.md): commands, the `runs/` folder, the morning report.
- [docs/costs-and-limits.md](docs/costs-and-limits.md): machine time, electricity, AI usage, known issues.
- [docs/licenses-and-policy.md](docs/licenses-and-policy.md): model licenses, AI disclosure, YouTube policies.
- [docs/troubleshooting.md](docs/troubleshooting.md): common problems and fixes.
- [docs/folder-map.md](docs/folder-map.md): what is where.
- [docs/story-format.md](docs/story-format.md): story files and validator rules (reference).
- [docs/multilang.md](docs/multilang.md): several languages per episode (reference).
- [docs/engineering-log.md](docs/engineering-log.md): rulings, measurements, what was tried and dropped.
