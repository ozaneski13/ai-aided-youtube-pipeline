# Running by hand, outputs and reports

## Running by hand

All commands from the repository root in Git Bash. `source scripts/env.sh` first to keep caches inside the repo and
get `$PY_COMFY` and `$PY_TTS`.

```bash
# one episode, every stage in order (safe to repeat: done work is skipped)
bash scripts/run_episode.sh vows s01e01

# a single stage
"$PY_COMFY" scripts/stage_images.py vows s01e01 --only b04a --candidates 4   # pick among 4 seeds for one shot

# a night run: the next 3 episodes whose check has not passed, or named episodes
"$PY_COMFY" scripts/night_run.py vows --next 3
"$PY_COMFY" scripts/night_run.py vows s01e03 s01e04 --stages render,check

# the whole morning run without doing anything (prints the report it would write)
"$PY_COMFY" scripts/morning_run.py vows --dry-run

# story tools
"$PY_COMFY" scripts/story_context.py vows                 # what the story task should write next
"$PY_COMFY" scripts/story_validate.py vows --day 8        # check and publish a day draft

# upload, compilation, analytics, test cuts
"$PY_COMFY" scripts/upload.py vows s01e01 --dry-run
"$PY_COMFY" scripts/compilation.py vows --dry-run
"$PY_COMFY" scripts/analytics.py vows
"$PY_COMFY" scripts/cuts.py build vows s01e01

# tests
bash scripts/run_tests.sh
```

The speech, timeline and check stages run with `$PY_TTS` (`.venv-tts`), the others with `$PY_COMFY`; `night_run.py`
and `run_episode.sh` pick the right one for each stage. Each script explains its options in the docstring at its top.

## Outputs

Everything generated goes to `runs/` (git-ignored; `AIDIZI_RUNS` moves it, used by the tests):

```
runs/<series>/
  refs/                      character sheets and location plates (shared by every episode)
  voices/<lang>/             one designed reference clip per voice
  <episode>/
    stills/  clips/  music.flac  qa/  timings.json
    <lang>/
      tts/  voice.wav  timeline.json
      render/<episode>_<lang>.mp4   the final video, cover.jpg
      check/report.json             the check, plus a frame sheet
      upload_<channel>.json         what was uploaded, when it publishes
  nights/<night>.md, .json, .log    one report per night run: per episode and stage, seconds, failures
  reports/<date>.md, latest.md      the morning report, and <date>.log with every child's output
  _weekly/week-NN/<lang>/           the weekly compilations
runs/_youtube/quota/<date>.jsonl    every API call and its cost
runs/morning.lock                   the one-run-at-a-time lock
```

## The morning report

`runs/<series>/reports/latest.md` starts with one result: FAILED, needs attention (with the reasons), paused,
deferred, or ok. Then: what the story task wrote, what was produced (with the night's stage timings), what was
uploaded (video ids and publish times), failures and deferrals, the story buffer (days per status, cards left,
mornings left without a new story day), disk (free space, size per episode), English summaries of the day's
episodes, the weekly compilation status, YouTube Analytics (views, engaged views, watch time, average view duration,
subscribers, per episode, for the latest processed day and 7 days; YouTube's data is 48 to 72 hours late) and the
60-second test cuts. On Sundays it also lists next week's cards.

## Retention

Nothing is deleted automatically. Stills, clips and every intermediate file stay, about 1.8 GiB per episode, so a
remake or a new language can reuse them. The report shows free disk space, and a run refuses to start production
with less than 15 GiB free (`--min-free-gb`). Delete old episode folders under `runs/` yourself once their videos are
published and you no longer need them.
