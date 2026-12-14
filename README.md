# AI-Aided YouTube Pipeline

A pipeline that runs a serialized YouTube Shorts channel with no human in the loop. Every morning it writes the
next three episodes of an ongoing story, produces them as vertical videos with open models running on your own
GPU, checks them, and schedules them on YouTube. Once a week it also joins the week's episodes into one long video,
and it leaves you a report of what happened.

The example series in this repository is a soap-opera drama called **Vows & Lies** (`series/vows`). Drama is only
the genre of that example: the pipeline itself knows nothing about the story it is telling.

- [What it is](#what-it-is)
- [How it works](#how-it-works)
- [Models and how each is used](#models-and-how-each-is-used)
- [Requirements and setup](#requirements-and-setup)
- [YouTube setup](#youtube-setup)
- [Scheduling](#scheduling)
- [Customizing](#customizing)
- [Running by hand](#running-by-hand)
- [Outputs and reports](#outputs-and-reports)
- [Costs, limits and known issues](#costs-limits-and-known-issues)
- [Folder map](#folder-map)

---

## What it is

Every morning, without anyone touching the PC:

1. A short Claude run (a scheduled task in the Claude desktop app) writes the next *story day*: three episodes of
   dialogue, shot lists and YouTube texts, following a season plan that was written in advance.
2. Python code checks that draft against the story rules and turns it into episode files.
3. The episodes are produced on the local GPU: voices, stills, short motion clips, music, captions, a final
   1080x1920 vertical video of about 2:30 per episode, in **English and Turkish**.
4. A local vision model looks for obvious visual defects and has bad shots remade.
5. Each finished video is measured (length, loudness, black frames, a transcript of the final mix against the
   script) and only uploaded if it passes.
6. Passed episodes are uploaded to YouTube as private videos with a scheduled publish time, with a cover, a
   playlist entry and links between episodes.
7. A morning report says what was written, produced, uploaded, what failed and how the videos are doing.

On top of that: a weekly compilation (21 episodes in one long video per channel), 60-second test cuts of episodes,
and a YouTube Analytics section in the report.

**Why it was built.** As an experiment: can a fully automatic system tell a *serialized* story, one that stays
consistent from day to day, and run a Shorts channel with it? The first channel ran on this pipeline in December 2026.
Technically it works: episodes came out every day, on time, from story to scheduled upload. Its reach was small, though.
YouTube Studio showed each episode reaching only 2 to 20 people in the Shorts feed, and the first two episodes
had about 20 views and no subscribers. Treat this repository as a working machine, not a recipe for views.

**What you could use it for.**
- Your own Shorts channel, in another genre (mystery, comedy, horror, kids' science stories...) or language.
- Short ad or brand mini-dramas made from a written plan.
- Prototyping: storyboards and animatics from a script, with voices and music, in under an hour per episode.
- Research on automated storytelling: the story layer, its validator and its logs are a good test bed.

## How it works

### The daily flow

```mermaid
flowchart TD
    A["06:00 Story task (Claude app)<br/>writes the next story day as a draft"] --> B["story_validate.py<br/>checks the draft, writes episode files<br/>and a 'ready' queue entry"]
    C["06:00 Morning run (Windows Task Scheduler)"] --> D{"a ready day<br/>in the queue?"}
    B --> D
    D -- "no: waits up to 60 min" --> D
    D -- yes --> E["Night run: speech, timeline, stills, clips,<br/>visual check, music, render, check"]
    E --> F["Upload: private + scheduled publish time,<br/>cover, playlist, episode links"]
    F --> G["Weekly compilation (when a week is complete)"]
    G --> H["Morning report: runs/&lt;series&gt;/reports/latest.md"]
```

The story task and the production run are independent. The story task keeps a buffer of ready days ahead (up to 3,
normally 2), so production does not depend on the story task having run that same morning. If the PC was off, the
next run catches up: it produces up to three days in one run, keeps episode order, and never schedules a video in the past.

Publishing itself is YouTube's job: videos are uploaded private with a `publishAt` time (in the example 13:00,
18:00 and 23:00 UTC, one day after upload), so the PC does not need to be on at publish time.

### The stages

Each stage is its own script and its own process, so only one model family is on the GPU at a time. Every stage is
resumable: an output file is its own "done" marker, and an edit to the episode file only redoes what it touched.

| Stage | Script | What it does |
|---|---|---|
| speech | `stage_tts.py` | Designs one reference voice per character from a text description, then speaks every line by cloning it. Each take is transcribed and spoken again if the words do not match. |
| timeline | `stage_timeline.py` | Lays out the episode from the lengths of the spoken lines. Sound comes first and the pictures follow it. |
| stills | `stage_images.py` | Makes character sheets and location plates once per series, then every shot with those sheets as reference images so faces, clothes and rooms stay the same. Also makes the episode's cover still. |
| clips | `stage_i2v.py` | Turns the highest-ranked shots (up to 8 per episode) into short motion clips. Other shots get slow camera moves. |
| visual | `stage_visual.py` | A local vision model judges every still and a few frames of every clip. Flagged stills are remade with a new seed (up to 3 rounds); a clip flagged twice is turned off and its still shows. |
| music | `stage_music.py` | One instrumental track per episode. A track with silence inside the episode is rejected. |
| render | `stage_render.py` | Picture track (clips upscaled, stills with camera moves), sound mix (music ducked under speech, -14 LUFS), burned-in captions with word timing and a colour per speaker, the opening hook, the end card. |
| check | `stage_check.py` | Measures the finished file instead of trusting the pipeline: length, loudness, black frames, a transcript of the final mix against the script, the visual check's verdict, a frame sheet. |
| upload | `upload.py` | YouTube Data API v3 with the standard library only. Resumable, never uploads twice, refuses an episode whose check has not passed. |
| compilation | `compilation.py` | Joins a week's 21 episodes into one long vertical video with chapters and a 16:9 cover, per channel. |
| analytics | `analytics.py` | YouTube Analytics numbers for the morning report (read-only). |
| test cuts | `cuts.py` | Optional: 60-second versions of chosen episodes, to test whether shorter Shorts reach more people. |

Nobody is shown speaking. Mouths are closed in every prompt, and dialogue plays over reaction shots,
over-the-shoulder shots and objects, so there is no lip-sync to get wrong. Every episode opens with a few seconds of
its strongest line over its cover with a big hook text, then plays from the start.

`night_run.py` runs these stages over several episodes, each model loaded once per stage. `morning_run.py` is the
daily driver around it: lock, pause files, picking the day, the night run, upload, compilation, report.

### The story layer: story is planned, dialogue is daily

The story is decided ahead of time and written in small daily steps. Everything lives in `series/<slug>/story/`
(full format in `docs/story-format.md`):

- **Bible** (`bible.md`, by hand): world, tone, cast, wardrobe, places, content rules.
- **Season frame** (`season.json`, by hand): number of weeks, episodes per day, length window (145 to 165 s), the
  threads, secrets and the week each one is revealed, turning points, the finale.
- **Cards** (`cards/week-NN.json`): one card per episode (event, cliffhanger, title), a week at a time, written by
  the story task and checked by code.
- **State** (`state.json`, code only): where everyone is, what they wear, who knows which secret, the story clock.
- **Day drafts** (`drafts/day-NNN.json`): the daily output of the story task, three episodes with beats, lines in
  every language, shot prompts, cover, YouTube title and opening line.
- **Validator** (`scripts/story_validate.py`): code-only checks on a draft (cast, wardrobe, places, who can know
  what, cliffhanger type not repeated, estimated length, title length, cold open...). A passed draft becomes episode
  files plus a queue entry `queue/day-NNN.json` with status `ready`.
- **Queue**: `ready` → `produced` → `uploaded`. Two failed checks mark a day `failed`, and the serial stops behind it
  until you fix it and set it back to `ready`.

The pipeline's own code never calls a language model API. The only LLM in the loop is the story task, which runs in
the Claude desktop app with the fixed prompt in `scripts/story_task_prompt.md`.

## Models and how each is used

All models run locally. Sizes come from `manifest.json` (GiB, read from Hugging Face). `scripts/fetch_models.py`
downloads and sha256-checks everything marked below as "fetch_models".

| Model | Used for | Run through | Files (repo) | Size | License |
|---|---|---|---|---|---|
| FLUX.2 klein 4B | stills, character sheets, location plates, covers (4 steps, fp8 weights, fp4 text encoder) | ComfyUI | `Comfy-Org/Flux-2-Klein-4B`: model, `qwen_3_4b_fp4_flux2` text encoder, VAE | 7.22 + 3.58 + 0.31 | Apache-2.0 |
| Wan 2.2 TI2V-5B | image-to-video motion clips (up to 8 per episode) | ComfyUI | `Comfy-Org/Wan-2.2`: 5B model, umt5-xxl fp8 text encoder, VAE | 9.31 + 6.27 + 1.31 | Apache-2.0 |
| VoxCPM2 | voices: designs one reference clip per character from a description, then clones it for every line | Python (`.venv-tts`) | `openbmb/VoxCPM2` | 4.62 | Apache-2.0 |
| ACE-Step 1.5 (turbo) | one instrumental music track per episode | ComfyUI | `Comfy-Org/ACE-Step-1.5` | 9.34 | Apache-2.0 |
| faster-whisper large-v3 | checks every spoken take, gives word timing for captions, transcribes the final mix in the check | Python (`.venv-tts`) | `Systran/faster-whisper-large-v3` (downloaded separately, see setup) | about 3 GB | MIT |
| Qwen3.5-4B | visual defect check of stills and clip frames | Python (`.venv-comfy`, transformers) | `Qwen/Qwen3.5-4B` | 8.70 | Apache-2.0 |
| Real-ESRGAN `realesr-animevideov3` | upscales clip frames to 1080x1920 | Python (spandrel) | GitHub release file (see setup) | 0.01 | BSD-3-Clause |
| Claude (Opus 5.5 was used) | writes the story: weekly cards and daily drafts | Claude desktop app scheduled task | - | - | subscription |

Main set (`fetch_models.py --set main`): about 42 GiB. Plus Qwen3.5-4B (8.7 GiB), faster-whisper (about 3 GB) and
the Python environments (about 10 GiB measured). Plan for **about 65 GB** for models and environments, plus about
**1.8 GiB per produced episode** (nothing is deleted automatically, see [Outputs](#outputs-and-reports)).

`manifest.json` also lists alternates that were evaluated but are not used (the 14B Wan pair, the full-size text
encoder, Chatterbox for Turkish speech, Qwen3-VL-4B as a backup judge, two OpenCV face models).

## Requirements and setup

### What you need

- **Windows 11.** The pipeline was built and run on Windows only. The Windows-specific parts: the Task Scheduler
  scripts, `pythonw.exe` to run without windows, `.venv/Scripts/python.exe` paths, a Windows job object that ties
  ComfyUI to its stage (`common.tie_to_parent`), and the caption font Segoe UI Black from `C:\Windows\Fonts`. Most of
  the code is plain Python and would port to Linux with work, but that has not been tried.
- **An NVIDIA GPU with 16 GB of VRAM.** Built on an RTX 5080 16 GB with 32 GB of system RAM. Encoding uses NVENC
  (`h264_nvenc`). Each model loads alone, but whole-card VRAM peaked at 14 to 15.5 GB with a game and a browser
  also open. The torch builds (cu130 and cu128) need a recent NVIDIA driver.
- **Disk:** about 65 GB for models and environments plus about 1.8 GiB per episode.
- **[Git for Windows](https://git-scm.com/download/win)** (its Git Bash runs the `.sh` scripts).
- **[uv](https://docs.astral.sh/uv/)** to create the Python environments. It downloads Python 3.13 and 3.12 itself.
- **ffmpeg and ffprobe** with libass and NVENC, for example the "full" build from gyan.dev (`winget install Gyan.FFmpeg`).
- **The Claude desktop app** with a subscription, for the story task. Optional if you write the story days yourself.

### Steps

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
   (`runs/vows/...`), which is not in git. To test the scheduled path
   without Claude or Git Bash around it, double-click `scripts/smoke_outside_app.bat`: it checks the environments,
   GPU, ffmpeg, the recogniser and a windowless dry morning run, and writes `runs/_smoke/smoke.log`.

Then produce one episode by hand (see [Running by hand](#running-by-hand)) before you schedule anything.

## YouTube setup

Nothing is uploaded until you do this. Without the OAuth client file the uploader only does a dry run and prints the
requests it would send. **Never commit `secrets/`** (it is in `.gitignore`).

1. **Channel.** Create the channel (a brand channel on your Google account works) and verify it by phone in YouTube
   Studio: custom covers and videos longer than 15 minutes (the weekly compilation is about 50 minutes) need it.
2. **Google Cloud project.** In the [Google Cloud Console](https://console.cloud.google.com/) create a project and
   enable **YouTube Data API v3** (and **YouTube Analytics API** if you want the analytics section).
3. **OAuth consent screen.** User type External. **Publish the app "In production".** A project left in "Testing"
   issues tokens that stop working after 7 days, and your morning uploads would quietly stop.
4. **OAuth client.** Create an OAuth client ID of type **Desktop app**, download its JSON and save it as
   `secrets/youtube/client_secret.json`. One project and one client serve all your channels.
5. **Sign in once per channel:**
   ```bash
   .venv-comfy/Scripts/python.exe scripts/youtube_auth.py main              # uploads (scope youtube.force-ssl)
   .venv-comfy/Scripts/python.exe scripts/youtube_auth.py main --analytics  # optional, read-only analytics
   ```
   `main` is the channel's `key` in the series file. Open the printed link, pick the account and the channel, allow.
   The tokens go to `secrets/youtube/token_main.json` (and `token_main_analytics.json`). The uploader refreshes
   them by itself and never prints them.
6. **Channel and playlist ids.** Create a season playlist in YouTube Studio. Then put your channel id (`UC...`)
   and playlist id (`PL...`) into `series/<slug>/series.json` under `youtube.channels.<lang>`, replacing
   `YOUR_CHANNEL_ID` and `YOUR_PLAYLIST_ID`. A placeholder counts as not set. Without a channel id there is no real
   upload; without a playlist id videos are simply not added to a playlist.
7. **First test:** `.venv-comfy/Scripts/python.exe scripts/upload.py vows s01e01 --dry-run`, then without
   `--dry-run`. The video stays private until its publish slot.

**Quota facts** (from the API docs, December 2026; details in `research/youtube_api_2026-12-06.md`): a project gets
10,000 units a day plus a separate bucket of 100 uploads a day, shared by every channel it serves, reset at
midnight Pacific time. One episode costs 1 upload and about 150 to 160 units (upload, cover 50, playlist 50,
updating the previous episode's link 50, a few status reads), so three episodes a day use about 450 units per
channel. A weekly compilation costs about 220 units. The uploader logs every call to
`runs/_youtube/quota/<Pacific date>.jsonl` and stops before a day's quota would run out. Separately, YouTube caps
uploads per *channel* per day: a new channel was refused (`uploadLimitExceeded`) after 10 uploads in one day. The
uploader defers to the next run when that happens.

## Scheduling

### The morning task (Windows Task Scheduler)

Double-click `scripts\register_morning_task.bat` (optionally with a series slug; the default is `vows`). It registers
two tasks, both **disabled**, with paths taken from wherever the repository is:

- **`ai-dizi-sabah`**: daily at 06:00, runs `.venv-comfy\Scripts\pythonw.exe scripts\morning_run.py vows` in the repo
  root (no window opens). It wakes the PC, starts when available if 06:00 was missed, ignores a second start
  while one runs, and is stopped by Task Scheduler after 10 hours (the run keeps its own 9.5-hour budget so it
  always writes its report first).
- **`ai-dizi-devam`**: 3 minutes after you log on, runs the same with `--resume-only`. It carries on a morning run
  that a power cut or shutdown stopped, and does nothing otherwise.

Both run as you, with logon type Interactive and no stored password, so **they run only while you are logged on**.
Enable them in Task Scheduler (Task Scheduler Library, right-click, Enable) or with
`Enable-ScheduledTask -TaskName ai-dizi-sabah` in PowerShell. Remove both with `scripts\unregister_morning_task.bat`.
`register_morning_task.ps1 -Check` prints what would be registered without registering it. In Task Scheduler,
"Last Run Result" is the exit code: 0x0 ok, 0x1 failed, 0x4B (75) deferred.

### The story task (Claude desktop app)

The pipeline code cannot create this one; you make it once in the Claude desktop app's scheduled tasks:

1. Open `scripts/story_task_prompt.md`, replace `<REPO>` (two places) with the absolute path of your clone, written
   with forward slashes (`C:/.../ai-aided-youtube-pipeline`). If your series is not `vows`, replace that too.
2. Create a new scheduled task with that text as its prompt, word for word. Model: Opus 5.5 was used. Schedule: daily
   06:00.
3. Set its permission mode to **Auto**, so it runs its commands without stopping for approval prompts nobody is
   there to answer. Use "Run now" once and check `series/<slug>/story/task_log.md` for a new line.

The Claude app has to be open at 06:00 (it does not start with Windows unless you turn that on). Each run writes at
most two drafts (a week of cards, or a day) and keeps up to 3 ready days ahead. The morning report shows how many
mornings production can go on without the story task and says "needs attention" if it has been silent for 30 hours.

### Pause files

Empty files in `control/` at the repository root. Create one to stop, delete it to go on.

| File | Effect |
|---|---|
| `control/PAUSE_UPLOAD` | Production goes on, nothing is uploaded. |
| `control/PAUSE_ALL` | Story task, morning run, night run (before its next stage) and uploader all stop. |
| `control/REHEARSAL` | Uploads go up private with **no** publish time. Delete it to go live: the next run gives every such video a slot, in episode order, without uploading again. |

## Customizing

### A new series

Copy the layout of `series/vows` (or the minimal fixture `tests/fixtures/series/tiny`, which every test uses):

```
series/<slug>/
  series.json          everything about the look, cast, voices and YouTube settings
  episodes/            episode files (the first canon episodes by hand; later ones written by the validator)
  queue/               one file per story day
  story/bible.md, season.json, prompt_rules.md, state.json, cards/, drafts/
```

Main fields of `series.json`:

- `series`, `series_i18n`, `title_prefix`: the series title per language.
- `languages`: ordered list, the first is the main language (`["en", "tr"]`).
- `style`: the sentence that sets the look of every still. `clip_style_tag`: written before every motion prompt.
  `visual_look`: tells the visual judge what style is intended, so style is not flagged as a defect.
- `characters` (looks, one entry per outfit) and `wardrobe` (which outfit key a character can wear), `locations`
  (looks and an optional fixed seed), `names` (every name the dialogue may use, per language).
- `voices`: a text description per character for voice design, the reference sentence and its translations;
  `speech_i18n` per language (design a new voice or clone the main one, name spellings for the speech model, pause
  lengths).
- `music`: style tags, tempo, length. `end_card_seconds`. `cover_style`.
- `youtube`: category, tags, `hashtags` per language (at most 3), `description_footer`, `publish_times_utc`,
  `publish_delay_days`, `channels` per language (`key`, `channel_id`, `playlist_id`, optional `times_utc`),
  `channels_parked` (a language that is produced but not uploaded), `compilation` (`episodes` per week,
  `publish_time_utc`, `schedule`: false keeps each compilation private with no publish time until you have looked
  at it).
- `hook_opening`: set to `false` to turn off the opening hook.

Then write the bible and the season frame by hand (`docs/story-format.md` describes every field), write the first
episodes yourself if you want canon episodes, and let the story task write the cards and days. Point the story task
prompt and the morning task at the new slug. Several series can share one channel: publish slots are shared across
series on the same channel key.

### Another language

`docs/multilang.md` describes it. In short: add a profile to `scripts/languages.py` (recogniser language, alphabet,
upper/lower case rules, font, the YouTube text templates), add the language to the series' `languages`, give each
voice a `ref_text_i18n` entry and the series a `series_i18n` title, and give it a channel under
`youtube.channels` (or park it under `channels_parked`). Pictures and music are shared, so a language adds only
speech, captions, render and check time. Segoe UI Black covers Latin scripts; another script needs another font.

### Other things you can change

- **Publish times:** `youtube.publish_times_utc` (or `times_utc` per channel) and `publish_delay_days`.
- **Title format and opening hook:** the per-language templates in `scripts/languages.py` (`title`, for example
  `"{hook} | {prefix} Ep. {number}"`). The hook is the episode's YouTube title, at most 40 characters, which the
  story task writes; the validator enforces the length.
- **Quality versus time:** `config/pipeline.json`: still and clip sizes, steps, `wan.max_clips` (clips per episode;
  clips take about 60 % of the machine time), `render.clip_upscale` (`esrgan` or `lanczos`), `visual.rounds`.
- **Without uploading:** `morning_run.py <series> --no-upload`, or the `PAUSE_UPLOAD` file.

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

## Outputs and reports

Everything generated goes to `runs/` (git-ignored):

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

**The morning report** (`runs/<series>/reports/latest.md`) starts with one result: FAILED, needs attention (with
the reasons), paused, deferred, or ok. Then: what the story task wrote, what was produced (with the night's stage
timings), what was uploaded (video ids and publish times), failures and deferrals, the story buffer (days per
status, cards left, mornings left without a new story day), disk (free space, size per episode), English summaries
of the day's episodes, the weekly compilation status, YouTube Analytics (views, engaged views, watch time, average
view duration, subscribers, per episode, for the latest processed day and 7 days; YouTube's data is 48 to 72 hours
late) and the 60-second test cuts. On Sundays it also lists next week's cards.

**Retention:** nothing is deleted automatically. Stills, clips and every intermediate file stay, about 1.8 GiB per
episode, so a remake or a new language can reuse them. The report shows free disk space, and a run refuses to start
production with less than 15 GiB free (`--min-free-gb`). Delete old episode folders under `runs/` yourself once
their videos are published and you no longer need them.

## Costs, limits and known issues

All timings below were measured on one PC: RTX 5080 16 GB, 32 GB RAM, Windows 11, with a game and a browser open
at the same time. `docs/engineering-log.md` has the full tables.

**Machine time.** About 45 to 55 minutes per new episode: speech 4 to 5 min, stills about 10, clips 25 to 35, the
rest about 5. Three episodes take about 2.5 to 3 hours. Clips are the largest part: about 63 seconds of compute per
second of motion. The visual check adds 3.5 to 14 minutes per episode when it has remakes to do.

**Electricity.** Not measured. As a rough estimate, if the PC draws 400 to 500 W under this load (an assumption),
3 hours a day is about 1.2 to 1.5 kWh a day, roughly 40 kWh a month. Multiply by your electricity price.

**Claude.** One story-task run (two drafts: a week of cards plus a day, or two days) used 117k to 154k tokens and
4 to 9 minutes. A week of story (five runs) used about 2 % of the weekly usage limit of the subscription it ran on,
about 0.4 % per run. The pipeline itself makes no paid API calls; YouTube's API is free within its quota.

**Known issues and limits.**
- **Visual defects reach YouTube.** The local judge (Qwen3.5-4B) caught about two thirds of *obvious* defects
  in a labelled test set (10 of 15) and flagged 15 % of clean images. So roughly one obvious defect in three gets
  through: extra fingers, a duplicated head, an object that morphs. On clips it errs the other way: about one clip
  in three lost its motion to a false flag. A stronger judge (Claude, blind, 13 of 15) was measured but not wired in.
- **Hands, text and particles.** The image model misspells longer words, so readable text is kept out of pictures.
  Prompts that ask for hands doing things, and motion that does not start from what the still shows, fail most
  often. `series/vows/story/prompt_rules.md` collects what worked.
- **Turkish voices** are designed per language and were judged acceptable, not great. The speech check transcribes
  every line, but nobody listens to every episode.
- **Reach.** The example channel got very little: a few to 20 people per episode in the Shorts feed, many swiping
  away in the first seconds. The opening hook and curiosity titles were added in response; their effect was not
  measured yet. Automation does not solve distribution.
- **Not verified:** where YouTube shows an API-set cover for a Short, whether hashtags change reach, auto-dubbing on
  long videos, a real power cut during an upload (covered by tests, not observed).
- **Windows only**, and the scheduled task needs you logged on.

**Policies.**
- Every upload is declared as altered or synthetic content (`containsSyntheticMedia: true`), and the default
  description footer says the images, video and voices are AI-generated. Keep both.
- YouTube's Partner Program does not monetize *inauthentic* (mass-produced or repetitive) content. The story layer
  checks for repeated situations and cliffhangers, but that is no guarantee your channel will be accepted.
- Music is generated per episode by ACE-Step, nothing licensed. A Content ID claim is still possible in principle.
- Follow YouTube's community guidelines for your genre. The example bible rules out shown violence, sexual content
  and self-harm.

## Folder map

```
config/            pipeline.json (sizes, steps, models), extra_model_paths.yaml (ComfyUI), local.example.json
docs/              story-format.md (story files and rules), multilang.md (languages),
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

`docs/engineering-log.md` is worth reading before you change anything: it records why things are the way they are,
what was measured, and what was tried and dropped.
