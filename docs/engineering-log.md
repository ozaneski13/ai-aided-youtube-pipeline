# Engineering log: status and runbook

> The development log of the first series (Vows & Lies), kept while the pipeline was built: rulings, measurements, dead ends. All numbers are from one RTX 5080 16 GB / 32 GB RAM Windows 11 PC.

Goal (2026-12-05): set everything up locally, then produce ONE episode to see what this PC can do. Done.
Phase 2 (2026-12-06): the English pipeline end to end in three milestones: (1) the L1 look, (2) a night run of several
episodes, (3) a YouTube uploader, dry run only. Arabic and Mandarin come after. More series will be added later; they share
one channel (umbrella brand, not named yet), each series a playlist with its own title prefix.
Scope: English only, genre "soap-opera drama", look L1, vertical Short 1080x1920, under 3 minutes, no upload anywhere.

## Rules for this folder
- Everything lives here (venvs, caches, models, runs), except what "Dependencies outside the repository" lists. Rollback = delete this folder and the two scheduled tasks (and the base Python copied for ruling 43, if nothing else uses it). No global installs, no env vars. Scheduled tasks: exactly two, `ai-dizi-sabah` (Windows) and `ai-dizi-hikaye` (Claude app), both created by the owner (see "Morning run and the two scheduled tasks"). Before this pilot: no ComfyUI, no generative models on the PC.
- Every job starts with `source scripts/env.sh` (caches inside the folder, the three Python paths).
- No visible windows: start everything from the Bash tool (python, git, ffmpeg inherit the hidden console). No powershell.exe wrappers, no `start`, no GUI. ComfyUI is private to each stage: `127.0.0.1:8189`, started and stopped by `scripts/comfy_client.py` (port 8188 belongs to another project).
- Two environments that cannot be merged: `.venv-comfy` (Python 3.13, torch 2.14.1+cu130, ComfyUI v0.47.0, OpenCV) and `.venv-tts` (Python 3.12, torch 2.11.0+cu128, voxcpm 2.0.3, faster-whisper). `scripts/setup_envs.sh` rebuilds both.
- Long jobs: one script per stage, run as a background Bash task, resumable per item (output file = done marker). A relaunch resumes.
- The owner uses the PC meanwhile (game, browser: about 5 GB VRAM and 22 GB RAM taken). Never touch those processes and never ask for them to be closed: the memory gate waits and the run retries. Memory gate before each model load (at least 3 GB free RAM, 8 GB free commit and 10 GB free VRAM, 7 GB for speech; waits up to 30 min; skips the VRAM part if nvidia-smi cannot be read).
- One model family on the GPU at a time: speech, stills, clips and music each run in their own process.
- Commits: English conventional commits, local only, no remote, no push.
- Scripts with backslashes or non-ASCII text are written with the Write tool and run by path (no heredoc, no `-c`).
- A series is a unit. Everything that belongs to one series lives in `series/<slug>/` (hand-written) and `runs/<slug>/`
  (generated); the code names no series. `tests/test_series.py` fails if a script names one; `tests/test_fixture_series.py`
  runs every stage that needs no model against a second, tiny fixture series.

## Series layout
- `series/<slug>/series.json`: series title (`series`), `title_prefix`, `languages` (a list; `vows` has `["en", "tr"]`; the old
  single `language` key is gone), still style sentence (`style`), clip style tag
  (`clip_style_tag`, written before every motion prompt), voices, characters, locations, music theme, `end_card_seconds`, and
  later `youtube` (channel and playlist ids, tags, publish slots) and `cover` (Shorts cover template).
- `series/<slug>/episodes/<ep>/episode.json`: number, title, next_title, beats. It is read on top of the series file: the
  voices, characters, locations and music tables are joined entry by entry (an episode may add a location or set a music
  seed); any other key the episode sets replaces the series' value.
- `runs/<slug>/refs/` (character sheets and location plates) and `runs/<slug>/voices/` (one designed clip per voice) are shared
  by every episode of the series; `runs/<slug>/<ep>/` holds the rest of one episode.
- First series: slug `vows` ("Vows & Lies"). Moved there on 2026-12-06. The pilot's L0 run `runs/s01e01_L0` and the probes
  `runs/zz_probe_{altyazi,gercekcilik,l1,l2}` went to the Recycle Bin on 2026-12-07; see ruling 63.
- `AIDIZI_SERIES` and `AIDIZI_RUNS` point a process at other folders (the tests' fixture series); never set globally.

## How to run
```
bash scripts/run_episode.sh vows s01e01        # every stage in order; safe to repeat
```
Every stage takes the series first: `"$PY_TTS" scripts/stage_tts.py vows s01e01`, `stage_timeline.py` (same venv); `"$PY_COMFY" scripts/stage_images.py vows s01e01 [--only id,id] [--candidates N]`, `stage_i2v.py [--max-clips N] [--frames N]`, `stage_visual.py`, `stage_music.py`, `stage_render.py`; `"$PY_TTS" scripts/stage_check.py vows s01e01`.
After an edit to the episode file, run the whole chain again: each stage redoes only what the edit touched. A line whose text or speaker changed is spoken again. A still whose prompt, seed or reference picture changed is made again (prompt and seed are read from the graph ComfyUI embeds in every PNG). A clip whose motion prompt, seed, still or series clip style tag changed is made again. Music is made again when the episode has outgrown the track. The picture track is rebuilt when its shots, stills or clips changed (`render/base.json` holds the fingerprint).
To choose among seeds for one shot, sheet or plate: `stage_images.py vows s01e01 --only <id> --candidates 4`, look at `runs/vows/s01e01/candidates/`, then put the chosen `"seed"` on the shot (or on the character or location in `series.json`). To cut a clip before a defect: add `"use_frames": N` to `runs/vows/s01e01/clips/<shot>.json` (a remade clip loses it).
Not noticed automatically: a changed voice description (delete `voices/<voice>.*` and that voice's `tts/<beat>.*`), and changes to the code or to `config/pipeline.json` other than the clip upscaler (delete the outputs concerned).
Night run (several episodes, one model load per stage, safe to kill and start again):
```
"$PY_COMFY" scripts/night_run.py vows --next 3              # the next 3 episodes whose check has not passed
"$PY_COMFY" scripts/night_run.py vows s01e01 s01e02 [--stages speech,timeline,stills,clips,music,render,check] [--night NAME]
```
Each stage runs once, as its own process in its own environment, over all the night's episodes, so each model loads once
(ComfyUI starts when the first item needs it). Every stage script also takes several episodes: `stage_images.py vows s01e01 s01e02`.
An episode that fails a stage is dropped from the later stages of that run and the others go on. The report is
`runs/<slug>/nights/<night>.md` (and `.json`): what was made per episode, seconds per stage, what failed and why; the full
log is `runs/<slug>/nights/<night>.log`. Starting it again the same night adds an attempt to the same report and redoes only
what is missing.
One GPU user at a time: a night run takes the morning run's lock `runs/morning.lock` (see "Morning run"). If another live
run holds it (a morning run that did not start this one, another night run, an upload), it logs one line and exits 0
without doing anything. `control/PAUSE_ALL` present before a stage: it stops there, the report says "paused before stage
<name>", exit 0. Exit 1 when any stage failed for any episode.
Not scheduled any more: the morning run (`ai-dizi-sabah`) starts the night run itself. `scripts/night_run.bat [series]
[count]` (defaults `vows 3`; appends to `runs/<slug>/nights/scheduler.log`) is kept for a manual night and is not
registered; the old recipe for registering it in Task Scheduler is withdrawn (two GPU runs would only wait on the lock).
Upload (YouTube Data API v3, standard library only; facts in `research/youtube_api_2026-12-06.md`):
```
"$PY_COMFY" scripts/upload.py vows s01e01 s01e02 [--publish-at 2026-12-08T13:00:00Z] [--dry-run]
```
While `secrets/youtube/client_secret.json` is missing it is a dry run: it sends nothing, writes nothing but the cover and
the quota log, and prints every request it would send; without `--dry-run` it then exits 78 (not configured). Each language goes to its own channel (`youtube.channels`, see
"First private upload"). Per episode, language and channel, in order, each step recorded in
`runs/<slug>/<ep>/<lang>/upload_<channel key>.json` so a rerun goes on where it stopped: resumable `videos.insert` (the
session is recorded before any byte is sent, so a killed run resumes the same upload; a record with a video id is never
uploaded again; private, `publishAt` = the channel's first free slot, across every series on that channel, on the day
`publish_delay_days` ahead and at least 2 hours ahead; a recorded time that is no longer 2 hours ahead is recomputed;
`containsSyntheticMedia: true`, title, description, `defaultLanguage` and `defaultAudioLanguage` in the video's language,
tags and category from the series file); wait for processing, then `thumbnails.set` with
`runs/<slug>/<ep>/<lang>/render/cover.jpg` (a still of the episode with the series band; the episode may set `"cover_shot"`);
`playlistItems.insert` into the channel's season playlist; `videos.update` of the previous episode's description so it
links to this one. An episode whose check has not passed is refused. If an episode is not uploaded, that channel's later
episodes wait for the next run (other channels go on). Quota, rate-limit and server errors are retried after 15, 60 and
180 s, then left to the next run. Exit code: 0 done or paused, 1 failed, 75 deferred, 78 not configured (no OAuth client
file, or a channel of the series has no token: one "NOT CONFIGURED" line per channel naming `youtube_auth.py <key>`; the
channels that have a token still upload); when several apply, 1 before 75 before 78 before 0. `control/PAUSE_UPLOAD` or
`control/PAUSE_ALL` (`AIDIZI_CONTROL` moves the folder; tests only): nothing is sent, exit 0. A real run takes
`runs/morning.lock`; held by another live run that is not the morning run that started it: nothing is sent, exit 75.
A finished upload whose publish time has passed or is close is logged as "NEEDS ATTENTION". Every request is appended to
`runs/_youtube/quota/<Pacific date>.jsonl` (dry runs marked); a real run stops before an episode that would pass 10,000
units or 100 uploads that Pacific day (one project's quota, shared by the channels). One episode costs 1 upload and 150
units, so three a day use 3 and 450 per channel.
Sign-in: `scripts/youtube_auth.py <channel key>`, run by the owner once per channel.
Weekly compilation (ruling 61; the morning run starts it after a clean upload):
```
"$PY_COMFY" scripts/compilation.py vows [--dry-run]      # builds and uploads the next ready week per channel
"$PY_COMFY" scripts/analytics.py vows                     # the morning report's YouTube Analytics section
```
Analytics sign-in (ruling 62): `scripts/youtube_auth.py <channel key> --analytics`, a separate read-only token.
Tests: `bash scripts/run_tests.sh` (222 test methods by a grep count on 2026-12-06: 186 in `.venv-comfy`, 36 in
`.venv-tts`; the script has no `--list`; run time not measured since the count was 78; no model is loaded, the fixture
render uses the NVENC encoder).

## Morning run and the two scheduled tasks
Two registrations, both made by the owner (ruling 44: the app cannot register a Windows task). 2026-12-06 evening: the
story task exists (manual only, see below); no task `ai-dizi-sabah` yet; the smoke test passed (`runs/_smoke/smoke.log`).

| Task | Where | What | Made by |
|---|---|---|---|
| `ai-dizi-hikaye` | Claude desktop app, scheduled task (manual only for now; daily 06:00 after the rehearsal) | the story task: writes story days | created by the owner 2026-12-06 |
| `ai-dizi-sabah` | Windows Task Scheduler, daily 06:00 | `scripts/morning_run.py vows`: produce, upload, report | the owner, by double-clicking `scripts\register_morning_task.bat` |

**Story task `ai-dizi-hikaye`.** Prompt: the text of `scripts/story_task_prompt.md`, word for word; model Opus 5.5. It
runs `scripts/story_context.py vows` (keeps up to 3 ready days, at most 2 drafts per run; writes a week of cards first
when fewer than 3 days of cards are left), writes the draft, and `scripts/story_validate.py` turns a passed draft into
episode files and a queue file `series/vows/queue/day-NNN.json` with status "ready". Every run appends one line to
`series/vows/story/task_log.md`. It needs the PC on and the Claude app open at 06:00. To stop it: disable or delete it in
the app's scheduled tasks, or create `control\PAUSE_ALL` (the context prints PAUSED and nothing is written). Until the owner
approves its model card, its runs are made by a subagent (ruling 46).
Created by the owner on 2026-12-06 (task file `%USERPROFILE%\.claude\scheduled-tasks\ai-dizi-hikaye\SKILL.md`): model Opus
5.5, prompt identical to `scripts/story_task_prompt.md`, no schedule yet (started by hand), saved in Manual permission
mode, then switched to Auto by the owner; its "Run now" at 19:55 local ran without asking for approval and succeeded in
26 s ("nothing to write": 7 days were ready).

**Morning task `ai-dizi-sabah`.** `scripts\register_morning_task.bat [series]` (default `vows`) runs
`register_morning_task.ps1`, which registers the task **disabled**: program `.venv-comfy\Scripts\pythonw.exe` (no
window), arguments `scripts\morning_run.py vows`, start in the repo root; daily 06:00; a missed run starts when
available; wakes the PC; a second start is ignored while one runs; Task Scheduler stops it after 10 h. It runs as the user who registered it,
with logon type Interactive and no stored password, so **it runs only while that user is logged on**; a morning the
user is not logged on has no run. The script refuses if the task already exists; `register_morning_task.ps1 -Check` builds and prints
the task without registering it. Enable: Task Scheduler (taskschd.msc), Task Scheduler Library, right-click
`ai-dizi-sabah`, Enable (or `Enable-ScheduledTask -TaskName ai-dizi-sabah` in PowerShell); disable the same way
(`Disable-ScheduledTask`); remove with `scripts\unregister_morning_task.bat`. Logs and reports: see step 7 below; Task
Scheduler's "Last Run Result" shows the exit code (0x0, 0x1, 0x4B = 75).

What `morning_run.py <series>` does, in order (no language model is called, no third-party packages):
1. `control/PAUSE_ALL` present: a short report "paused", exit 0, nothing else.
2. Takes the lock `runs/morning.lock` (below). Held by another live run: a short report "skipped", exit 0.
3. A day marked "failed" in the queue stops production (the series is a serial): no day is picked, the report says so
   in a banner at the top, and it is a failure (exit 1). Otherwise the day is the oldest queue file with status "ready"
   that still has an episode without a passed check (a ready day whose episodes all passed is marked "produced" without
   work). With none, it waits up to 60 min (`--wait-minutes`) for the story task, looking once a minute; still none:
   "needs attention: no ready story day". `PAUSE_ALL` appearing while it waits: a short report "paused", exit 0.
4. Production: needs ffmpeg (from `config/local.json` `ffmpeg_dir`, then PATH) and at least 15 GiB free on the runs drive
   (`--min-free-gb`); without either the night is not started and that is a failure. Then `night_run.py <series> <the
   day's episodes> --night <local date>` as a child tied to this process (killed with it), for at most 6 h
   (`--night-hours`). The night name is the local calendar date, given explicitly (the 12-hour rule of ruling 28 would
   have named a 06:00 run after the previous day).
   - Every episode passed its check: the day is marked "produced".
   - The night stopped for `PAUSE_ALL`: reported as paused, nothing counted.
   - The check stage ran and wrote a failing check report during this attempt: a **counted attempt** (`attempts` + 1 in
     the queue file). At `MAX_ATTEMPTS` (2) the day is marked "failed" with `failed_episodes`, `attempts` back to 0.
   - Anything that stopped the night before a check verdict (crash, time limit, busy port, out of memory, memory gate)
     is a **machine deferral**: exit 75 with the reason, not counted as an attempt; `machine_deferrals` in the queue file
     counts such runs in a row (reset by a produced day or a counted attempt), and the second in a row makes the
     report "needs attention".
5. Upload, unless `--no-upload`, `control/PAUSE_UPLOAD` or `control/PAUSE_ALL`: `upload.py` for the episodes of every
   "produced" day in order (not those after a failed day), plus this day's leading episodes that passed; at most 1.5 h
   (`--upload-hours`). A day whose episodes all have a video, a cover and a playlist entry on every channel of the series
   file is marked "uploaded". The uploader's FAILED lines go to "Failed", its DEFERRED lines to "Deferred"; its NOT
   CONFIGURED lines (exit 78) and NEEDS ATTENTION lines make the report "needs attention". Exit 78 is not a failure:
   the day is not marked failed and production goes on.
6. Budget: the waiting, the night and the upload share 9.5 h (`--total-hours`); each child gets at most what is left, so
   the run writes its report inside the task's 10 h limit. No time left for the upload: a failure.
7. Report `runs/<series>/reports/<local date>.md` (a second run the same day is appended after a `---`) and `latest.md`;
   the log of the run and its children is `runs/<series>/reports/<local date>.log`. Report sections: Needs attention,
   Written by the story task, Produced (with the night report's stage table), Uploaded (video ids and publish times),
   Failed, Deferred, Buffer (days per status, cards left), Disk (free space, size per episode), Episodes of the day
   (English summaries); on Sundays also next week's cards. Nothing is deleted (stills and clips stay until the Arabic
   decision). A crash in the run: a report "FAILED (crashed)" naming the log. A crash before a report is possible (a
   failed import, no reports folder): the traceback goes to `runs/<series>/reports/crash-<date>.txt`, else
   `runs/morning-crash.txt`.

Report result, first that applies: "FAILED" (exit 1), "needs attention: <reasons>", "paused", "<night run and/or
upload> deferred" (exit 75), "ok". "needs attention" does not change the exit code. Short reports: "paused", "skipped".
Exit code: 0 done (the report may still say "needs attention"), 1 something failed, 75 the night or the upload was
deferred. `--dry-run` starts, locks, marks and writes nothing and prints the report it would write
(`scripts\smoke_outside_app.bat` runs one, windowless, outside the app).

**Lock** `runs/morning.lock`: JSON with the owner's pid, that process's creation time and the start time, made in one
step (written beside it, then hard-linked to the lock name; where hard links are not supported, the name is created
with `os.open(O_CREAT | O_EXCL)` and then written). A lock whose owner has ended, whose pid now belongs to another
process (creation time differs) or that is empty or unreadable is stale and taken over. `night_run.py` and `upload.py`
take the same lock. A child runs under the morning run's lock when that run is one of its ancestors or when
`AIDIZI_LOCK_OWNER` (set by the morning run for its children, `<pid>:<creation time>`) names the lock's owner.

**Controls** (empty files in `control\` at the repo root; create to stop, delete to go on; `AIDIZI_CONTROL` moves the
folder, tests only): `PAUSE_UPLOAD` stops uploads only; `PAUSE_ALL` stops the story task, the morning run, the night run
(before its next stage) and the uploader.

**Queue states** (`series/<slug>/queue/day-NNN.json`; each change also writes a timestamp under the status' name):
"ready" (written by the story validator) → "produced" (every episode passed its check) → "uploaded" (every episode on
every channel with video, cover and playlist entry); "ready" → "failed" after 2 counted attempts. **Failed day:** every
report starts with a bold banner naming the day and its episodes; nothing after it is produced or uploaded (earlier
produced days still upload). To resume: fix the episodes, then set `"status": "ready"` by hand in that day's queue file;
it gets 2 new tries.

## Dependencies outside the repository
Not in git; a new clone or a moved folder needs each of them.
- Base interpreters in `%USERPROFILE%\.uv-python`: `cpython-3.13.14-windows-x86_64-none` for `.venv-comfy` (ruling 43),
  `cpython-3.12.13-windows-x86_64-none` for `.venv-tts` and `.venv-dl` (the `home` line of each `pyvenv.cfg`).
- ffmpeg and ffprobe: the WinGet build `Gyan.FFmpeg` (path in `config/local.example.json`), found on the user PATH by
  the Bash-tool runs; the morning run puts `config/local.json` `ffmpeg_dir` first on its children's PATH. NVENC (the
  NVIDIA driver) for the encodes.
- `config/local.json` (git-ignored, optional): `{"ffmpeg_dir": "..."}`, copied from `config/local.example.json`.
- ComfyUI v0.47.0 in `tools/ComfyUI` and the models in `models/` (both git-ignored, inside this folder;
  `scripts/fetch_models.py`). `config/extra_model_paths.yaml` names `../models/` relative to itself and `scripts/env.sh` finds the
  repository from its own location; `scripts/story_task_prompt.md` has a `<REPO>` placeholder to fill in when the
  story task is created.
- faster-whisper large-v3 in the user's Hugging Face cache `%USERPROFILE%\.cache\huggingface\hub\models--Systran--faster-whisper-large-v3`
  (read from there by the speech stage, not from `.cache/hf`).
- Windows fonts: `C:\Windows\Fonts\seguibl.ttf` (Segoe UI Black), captions and covers in English and Turkish (ruling 5).
- `secrets\youtube\` (git-ignored; `AIDIZI_SECRETS` moves it): `client_secret.json` and `token_<channel key>.json`
  (ruling 36).
- The two scheduled tasks above.

## Pipeline (as built)
- `series/<slug>/series.json` + `series/<slug>/episodes/<ep>/episode.json` (see "Series layout"): voices, characters, locations, music and ordered beats; each beat has one spoken line and 1-3 shots.
- Sound first: every line is spoken (VoxCPM2: one designed reference clip per voice, then cloning), transcribed (faster-whisper large-v3) and spoken again if the text does not match. The line lengths make the timeline; pictures follow it.
- Stills: FLUX.2 klein 4B (4 steps) through ComfyUI. Character sheets and location plates are made first and attached to every shot as reference images.
- Nobody is shown speaking: mouths are closed in every prompt and dialogue plays over reaction, over-the-shoulder and object shots. There is no lip-sync.
- Motion: slow sub-pixel camera moves on stills (OpenCV), plus Wan 2.2 TI2V-5B clips for the highest-ranked shots.
- Music: one ACE-Step 1.5 instrumental per episode, ducked under speech; mix normalised to -14 LUFS.
- Captions: ASS burned in by libass, one colour per speaker, word timing from the transcription.
- Opening: the final file starts with a few seconds of the episode's strongest line over its cover with the hook in
  large letters, then the episode from beat 1 (ruling 64). Titles start with a curiosity phrase (ruling 65).
- Visual check (stage `visual`): Qwen3.5-4B judges the stills and clips; flagged ones are remade or turned off (ruling 54).
- Check: ffprobe facts, loudness, black-picture scan, transcription of the final mix against the script, the visual
  check's verdict, frame sheet.
- Every stage appends its seconds to `runs/<slug>/<ep>/timings.json`.

## Rulings (decisions taken without asking; cost if wrong)
1. ComfyUI environment on Python 3.13 + torch 2.14.1+cu130, not the cu128 build that was known good here. Why: ComfyUI v0.47 warns below CUDA 13 and its fast kernels need it; selfcheck is green. Cost if wrong: rebuild one venv (about 5 minutes).
2. Text encoder `qwen_3_4b_fp4_flux2` (3.7 GB) instead of the fp16 file, and the FLUX weights loaded as fp8. Why: about 10 GB of VRAM is free while the owner's apps run. Cost: slightly less prompt fidelity; the fp16 file is an approved alternate if stills are poor.
3. `--reserve-vram 1.5` and port 8189. Research suggested 5.5 GB; its meaning under ComfyUI's dynamic VRAM is unverified, so it is tuned by observation. Cost: slower runs if VRAM is oversubscribed.
4. Every line is spoken in clone mode from one designed clip per voice. Why: the same voice in every line matters more than per-line acting directions (which clone mode ignores). Cost: flatter delivery.
5. Captions with libass and the system font Segoe UI Black. Why: libass shapes Arabic and Chinese too, so the other languages need no new code. Cost: none known.
6. The superpowers plan helper scripts were not used (the plan is not in that format) and the work is on `master` of a fresh local repository with no remote.
7. A line that fails only the speaking-rate window after five takes is kept (the take closest to the target rate). Why: short urgent lines are naturally fast. Cost: one hurried line.
8. Shot stills are generated at 1248x2208, not at 704x1280 with an upscaler. Why: the probe showed 16.2 s against 14.6 s for a picture that needs no upscaling and leaves room for camera moves. Cost: about two more minutes of stills per episode.
9. Clip frames are upscaled with Real-ESRGAN (`realesr-animevideov3`), not Lanczos. Why: the side-by-side crop `runs/s01e01/probe/upscale_lanczos_vs_esrgan.png` is visibly sharper. Cost: a slower picture render (108 s for this episode).
10. Readable text is kept out of the image model: the note in b04a is shown unreadable and the caption carries the line. Why: five seeds and two wordings all misspelled "certificate". Cost: a weaker insert shot.
11. Clip b24a is cut at frame 104 of 121 (`use_frames` in its record) and its last good frame is held. Why: defects from about frame 108. Cost: 0.7 s less motion.
12. Clip b14a was made again with a motion prompt that names no falling particles. Cost: 144 s.
13. Music is requested at 1.3 times the episode length, and a track with 2.5 s of silence inside the episode is rejected (up to five seeds). Why: three of four tracks ended early. Cost: about 30 s per extra try.
14. A clip is only as long as its time on screen (at least 49 frames) and the budget stays at 8 clips. Why: clip time grows with the frame count and is 59 % of the run. Cost: 29 s of real motion in a 156 s episode.
15. Music level comes from measured loudness: 6 dB under the voice between lines and about 10 dB lower under speech. Cost if wrong: music too quiet or too loud; it could not be judged by ear here.

21. The first series' slug is `vows`. Why: short, from the title, no season number in it. Cost if wrong: one folder rename.
22. The L1 style sentence and clip tag went into `series/vows/series.json`, not into the episode file the brief named. Why: the
    series rule (nothing of one series global, one place per series); an episode can still override `style`. Cost: none known.
23. Reference sheets, plates and voice clips are shared by the series (`runs/<slug>/refs`, `runs/<slug>/voices`), not made per
    episode. Why: the same face and voice in every episode. Cost: changing a sheet's seed puts every episode's stills out of date.
24. A clip record now holds the clip style tag it was made with; a record without one (all L0 clips) counts as out of date.
25. Stage commands take `<series> <episode>`; the run folder moved from `runs/<ep>` to `runs/<slug>/<ep>`.
26. L1 seeds and wordings chosen by looking at 4 candidates each (2026-12-06): plate `dressing_room` 349762371 (the default seed
    gave two mirrors again); b01a 1760064103 (two mirrors); b04a 362800411, new wording that shows the photograph edge-on (the
    old one drew legible nonsense handwriting); b14b 223664782, new wording with the vows folded shut (legible nonsense text;
    the first pick had a third hand); b15a 222811348 (the blank back of the photograph reads clearly); b23a 1499176750 (a glass
    that is visibly broken).
27. L1 clip cuts: b24a needs none now (all 121 frames clean); b23a is cut at frame 52 (the glass's foot turns inside out after
    about 54) and b14a at 40 (the groom doubles over after about 42). Cost: 1.4 s and 1.0 s less motion.
28. A night is named by the date of the evening it started (start time minus 12 hours), so a run that passes midnight or is
    started again at 03:00 writes to the same report. Cost if wrong: two report files for one night.
29. `--next N` takes the first N episodes, in name order, whose check has not passed. An episode that fails a stage is dropped
    from the later stages of that run; the other episodes go on. Cost: a failed episode waits for the next night.
30. s01e02 ("The Other Daughter", 23 beats, 42 shots, 264 words, new location `library`) came out at 122 s, under the
    2:45 target; it was not lengthened, to save quota. Cost: one shorter episode, or a rewrite plus speech and stills again.
31. s01e02 picture faults left as they are (seen on the frame sheet): b03a's over-the-shoulder figure (Clara) wears a white
    coat like Nora; b14a's foreground figure is dark-clad; in b01b the glass is not visibly shattered. The owner then saw broken
    hands and bodies; fixed 2026-12-06 (ruling 38).
32. Render always rebuilds the sound mix and the final encode (about 20 s per episode), even when nothing changed; left as is.
33. Uploads use the standard library (urllib), not Google's client library: nothing to install. Cost: about 150 lines of
    request code to keep up with the API.
34. Publish slots for `vows` are 13:00, 18:00 and 23:00 UTC (08:00, 13:00 and 18:00 in New York; 13, 18, 23 in London) for an
    English audience. Cost if wrong: one line in the series file.
35. Category 24 (Entertainment); every video is declared as altered or synthetic (`containsSyntheticMedia`) and not made
    for kids. Cost if wrong: one setting per video, changeable later.
36. The OAuth client file and token live in `secrets/youtube/` (git-ignored); the uploader refreshes the token itself and
    never prints it. Scope `youtube.force-ssl`, needed for the playlist and description updates.
37. s01e02's cover uses its first shot (a crowd on the steps, no main character): the series default. Cost: a weaker cover
    until `"cover_shot"` is set on the episode.
38. s01e02 hand and body faults, found by contact sheets of every still and 8 frames per clip after broken hands and feet
    were seen on it (2026-12-06). Stills made again from 4 candidates each with a clearer prompt: b04c (two hands merged on a lily ->
    a lily on the grass, no people), b08a (wrong hand), b10a (head and bun twisted: "back half turned" -> "seen in
    profile"), b12b (the framed man's hand came out of the frame -> head-and-shoulders portrait), b14b (mixed fingers).
    Clips: b16b's motion asked a man standing with a hand in his pocket to "push himself off the wall" (he squatted and
    stretched his arms): new motion sentence; b09b (hand and lock melted): new motion sentence, then cut at frame 58;
    b07b cut at 38 (a blurred head enters the frame); b19a cut at 40 (the face turns doll-like). Not changed: b13a (a whole
    lily drops in from outside the frame instead of a petal). Cost: 73 s stills, 400 s clips, two renders and checks.
    Lessons are in `series/vows/story/prompt_rules.md`. Cause in common: a motion sentence that does not start from what the
    still shows, and prompts that ask for hands doing things.
39. Story layer, format and checks: `docs/story-format.md`. Cast, wardrobe (one character entry per outfit), places, names
    and measured speaking rates are in `series/vows/series.json`; the `library` location moved there from s01e02's file;
    an episode file no longer defines characters or locations. Season frame, secrets and their weeks:
    `series/vows/story/season.json`; Turkish one-page summary: `series/vows/story/OZET-TR.md`.
40. Clara and Adrian are not related; Nora is Richard Hale's daughter (Adrian's half-sister). Why: keeps the soap twist
    without a half-sibling marriage. Cost if this is rejected later: a rewrite of secrets S08 and S09 before week 6.
41. The first 14 days of cards are written by the story task's own card mode on its first runs, not by hand. Why: it is
    the path the system uses every week, so the first run tests it. Cost: two card runs of quota before the first day.
42. New voices `thomas` and `elena` have estimated speaking rates (2.8 and 2.4 words per second) until their first lines
    are spoken; the four canon voices are measured (clara 2.13, vivienne 2.92, adrian 2.84, nora 2.73).
43. `.venv-comfy` now runs on a copy of its base Python in `%USERPROFILE%\.uv-python\cpython-3.13.14-windows-x86_64-none`
    (copied from the Claude app's private `AppData\Roaming\uv\python`, which other programs cannot see; no download).
    Its `python.exe`/`pythonw.exe` were uv launchers with that private path built in, so they were replaced by the
    standard `venvlauncher.exe`/`venvwlauncher.exe` of the copy, which read `home` from `pyvenv.cfg`. Backups:
    `.venv-comfy/pyvenv.cfg.bak-2026-12-06`, `.venv-comfy/launcher-bak-2026-12-06/`. All tests pass afterwards. Why: a
    scheduled run starts outside the app and would not find the base Python. Cost if wrong: copy the two backups back.
44. A Windows scheduled task cannot be registered from inside the Claude app (refused by the app's permission check on
    2026-12-06, a one-off smoke-test task). The smoke test therefore waits for the owner's double-click on
    `scripts\smoke_outside_app.bat`, and the morning task is registered by a `.bat` the owner runs once (Stage 7).
45. The QA test set (plan 5.7) is `runs/_qa_testset/s01e02_defects_2026-12-06/` (`LABELS.md`, `manifest.json`): 8
    defective stills, 7 defective clip ranges, the rest clean or "bak". The fixed s01e02 still has a defect: b08a shows a
    blurred copy of Vivienne's head behind her. Remade the same night with the clean candidate seed 959144941; the
    video is rebuilt in Stage 5. b04c (umbrellas without holders) and b10a (a second, lit fireplace) stay "bak".
46. Until the owner approves the story task's model card, its runs are made by a fresh subagent (Opus 5.5) given
    `scripts/story_task_prompt.md` word for word (plus one note: run the validate command with the venv's python).
    Why: the night instruction says go on without waiting; the prompt, scripts and checks are the same. Cost: the real
    scheduled task's first run is still untested (its tools, paths and permissions in the app).
47. The bible now asks for 16-19 beats per episode (was 20-24). Why: the length estimate gives about 8.5 s per beat, so
    20 beats are already about 170 s, over the 145-165 s window; the first day draft failed on length for that reason.
48. Story runs, measured (weekly all-models quota, Ultra): run 1 = cards week 1 (first try) + day 1 (second try: too
    long, and a place mismatch); 154 k subagent tokens, 9 min, quota 40 % → 41 %. Run 2 = days 2 and 3 (both on the
    second try: too short, a place mismatch, reveals without "learns"); 143 k tokens, 8 min, 41 % → 42 %. After run 2
    the two missing rules (places, reveals need "learns") and a length hint were added to docs/story-format.md.
    Run 3 (target 7 days) = cards week 2 (first try) + day 4 (second try: two episodes too short); 151 k tokens,
    8 min, quota stayed 42 %. Run 4 = days 5 (second try: short) and 6 (first try); 141 k tokens, 7 min. The
    length hint was then raised to 18-20 beats of 14-20 words (writers kept landing under 145 s). Run 5 = day 7
    (second try: 1.5 s too long, and a weekday name not in names; weekday names were then added to names); 117 k
    tokens, 4 min. Week 1 total: 5 runs, about 700 k subagent tokens, weekly quota 40 % → 42 % (about 0.4 % a run).
49. The morning task's time limit is 10 h, not the 8 h of the plan, and the run's own budget is 9.5 h shared by the
    waiting, the night and the upload. Why: the run then always ends and writes its report before Task Scheduler stops
    it. Cost if wrong: a slow morning can still be running in the afternoon while the PC is in use.
50. The morning task runs only while its user is logged on (Interactive, no stored password). Why: the plan (Stage 7
    step 6) keeps no password in Task Scheduler. Cost: a morning the user is not logged on has no run (a missed run starts when available).
51. Only a failing check verdict counts against a day; a night stopped before one (crash, time limit, busy port, out of
    memory, memory gate) is deferred and counted separately, and two such runs in a row make the report "needs
    attention". After 2 counted attempts the day is "failed" and the series stops behind it until the owner sets it back
    to "ready". Why: the series is a serial, so a later day must not come out first, and a machine problem is not the
    episode's fault. Cost: one bad episode stops production and uploads until the owner steps in.
52. A missing sign-in (no OAuth client file, or a channel without a token) is exit 78 and "needs attention", not a
    failure: the day is not marked failed and production goes on. Cost: the report asks every morning until the
    channel is signed in.
53. Visual check bar, measured 2026-12-06 on the ruling 45 set (19 defects, 61 clean, 6 bak; `qa_visual.py measure`,
    threshold 0.5, reports in `measure-<model>-2026-12-06/` next to the manifest): Qwen3.5-4B caught 12/19 (63 %) and
    flagged 21/61 clean (34 %), 3.4 s per item; most false flags are "fingers fused" on clean hands, 7 replies
    unparseable (all clip items, counted as defects). Qwen3-VL-4B-Instruct said "no defect" to all 86 items, 1.4 s per
    item. Both fail the bar (>= 90 % caught, <= 15 % clean flagged). Confidence is almost always 0.95 or 1.0, so a
    threshold does not help. Per plan 5.7 the choice went to the owner (Claude backup or a daily look by eye); no rehearsal
    until a judge passes.
    Claude Opus 5.5, same set, blind (items renamed and shuffled, 3 subagents, same defect list plus "painterly
    softness is style"; `measure-claude-opus-5.5-2026-12-06/`): caught 14/19 (74 %), flagged 11/61 clean (18 %), also
    fails. Cost 415k subagent tokens for 86 items (158 pictures); the weekly gauge stayed at 45 %. Misses are subtle
    hands (b04c_old, b14b_old, b07b_end), the second fireplace and a paper morph. At least 4 "false" flags look like real
    defects on a second look: glob_b02a (flute stems become the table's legs), glob_b14a (floating lily),
    glob_b22b (possible sixth finger) and cand_b08a_959144941, the b08a still now in s01e02 (a lace panel floating
    with no arm). The glob stills were never confirmed clean shot by shot, so the clean rate is partly label noise.
    The owner, same day: it need not be perfect; defects that do not catch the eye need not be found. Re-scored on the 15
    obvious defects (finger-level b04c/b08a/b14b old stills and the free-standing fireplace moved out, chosen from the
    LABELS.md descriptions): Claude 13/15 (87 %), 18 % clean flagged; Qwen3.5-4B, original prompt, 12/15 (80 %, 2 of
    them only through unparseable replies), 34 %; Qwen3.5-4B with an obvious-only prompt (scratch run,
    `measure-Qwen3.5-4B-obvious-2026-12-06/`) 10/15 (67 %), 15 %; it misses both duplicate-head stills, the crouching
    figure, the blurred head entering and the groom doubling over. Choice between free Qwen and Claude went to the owner.
54. The owner chose the free local judge (Qwen3.5-4B, obvious-only prompt) on 2026-12-06. Built as the stage `visual`
    (`scripts/stage_visual.py`, between clips and music): every used still and 4 frames across the used part of every
    clip; a flagged still's seed goes to `qa/rejects.json` and the stills and clips stages run again (3 seeds at most);
    a flagged clip is made once more with the next seed, then turned off (its still shows). A still flagged on all 3
    seeds is kept and becomes a check note ("look at it"), not a failure: first real run (s01e02, 17:40) flagged b01b,
    a cracked glass and spilled champagne the prompt asked for, on every seed; blocking it would have stopped the
    series after two days. s01e02 round 1 flagged 3 of 41 stills and 3 of 8 clips; the 3 clips were flagged again
    after one remake and now show stills. Visual stage 3.5-14 min per episode (with remakes).
    The other four made episodes (night qa4-2026-12-06, 65 min visual): e01 kept b23a (again a cracked glass with
    champagne, a false flag), turned off 2 clips; e03 turned off 3 clips; e04 remade still b02a (a ghost figure by the
    fireplace, a real catch) and turned off 1 clip; e05 turned off 2 clips. All five episodes pass the check in en and
    tr. Over the five, 11 of about 35 clips lost their motion: the clip judge is the strict side.
    The prompt's style words come from the series file (`visual_look`): a series-neutral rewording measured 8/15
    instead of 10/15, so the measured wording is kept for vows. Not built from plan 5.7: the face identity check, the
    second look at the finished video, before/after thumbnails in the report. Cost if wrong: about 1 obvious defect in
    3 reaches YouTube (accepted: it need not be perfect), a false flag costs a remake, and a
    false clip flag costs that shot its motion (clean clips were flagged 5 of 15 times in the test set). With that
    choice the 5.7 bar is replaced by this measured judge, so the rehearsal no longer waits for it.
55. Turkish voice (2026-12-06, after a listen: weak, foreign names, flat intonation and pauses; Turkish
    upload stays off). Facts then: each Turkish voice was a clone of the English one (an English speaker reading
    Turkish), 8 of 101 Turkish lines failed the recogniser check (English 1), 137 takes for 101 lines (English 105),
    and a fixed 0.45 s after every line. A+B+D was approved on s01e01 only (not the
    Chatterbox download): series `speech_i18n.tr` speaks six names in a Turkish spelling (Clara → Klara, Vivienne →
    Viviyen, Richard → Riçırd, Hale → Heyl, Thomas → Tomas, Reed → Riid; captions keep the names), designs the Turkish
    voices from the same descriptions instead of cloning (timbre differs from the English channel, whose audience is
    another), and pauses 0.35 s (same speaker) / 0.6 s (other speaker) / 0.9 s (other place) (`bebc82b`). Old Turkish
    voices and s01e01/tr: `runs/vows/_backup/tr-before-2026-12-06/`. Not done yet: per-line acting notes (C, needs
    the story layer), another model (E, Chatterbox Multilingual V3, MIT, about 3 GiB plus its own environment).
    s01e02-05 Turkish still speak with the old voices until they are run again.
    First remake failed the check (7.3 % word errors), all of it the recogniser's habits: it writes "Clara" when "Klara"
    is said and a Turkish suffix as its own word ("Adrian 'ı"); heard words are now compared in the written form
    (`4c04b5a`). Result s01e01 tr: check all passed, 0 of 220 words differ, 142.9 s; lines not accepted 1 of 24 (was 4;
    b18 only for a slow 1.2 words/s), 29 takes (was 40). Waiting for a listen to
    `runs\vows\s01e01\tr\render\s01e01_tr.mp4` before s01e02-05 get the same.
    Listened: partly better; two steps approved: A+B+D stays the base for s01e02-05, and
    Chatterbox Multilingual V3 (ResembleAI/chatterbox, MIT, 3.0 GiB in `models/chatterbox`, own `.venv-cbx` 4.7 GB from
    `scripts/setup_cbx_env.sh`, `7cf9c07`) goes against it blind. s01e02-05 tr remade; s01e02's new pauses put shot
    b20b on screen, whose still no language had used, so stills, clips and the visual check ran for it (night
    tr-voice-2026-12-06). s01e03 tr failed its check although b16-b17 are in the mix at full level: over the whole
    file the recogniser skipped them; a badly heard line is now heard again in its own window (`ddc8492`). All five
    episodes pass in en and tr (speech errors 0-2.3 %). Blind A/B: 8 s01e01 lines (all four speakers), Chatterbox
    cloning the same Turkish reference clips, 3 seeds per line, best take picked like VoxCPM2's, both sides at the
    same level and 48 kHz: `runs\_qa_dl\tr_ab\dinle` (hepsi.wav, NN_X/NN_Y.wav, OKU.txt); key kept apart in
    `runs\_qa_dl\tr_ab_cevap_anahtari.json`. Recogniser on the 8: both 0 errors on 7 lines, 1 on b07 ("Heyl").
    Chatterbox speaks about 1.4x real time on the 5080 and puts Resemble's inaudible Perth watermark in its audio.
    Blind verdict: VoxCPM2 5, Chatterbox 3 (VoxCPM2 won 01 b01, 02 b05, 04 b11, 06 b18
    adrian, 07 b21 nora; Chatterbox won 03 b07, 05 b15, 08 b23). The second-played clip was chosen 6 times of 8, so
    some of it may be order. VoxCPM2 with A+B+D stays the Turkish voice; Chatterbox is not wired in.
    Then approved: delete Chatterbox (`.venv-cbx` and `models/chatterbox` only; the listening
    files and `scripts/setup_cbx_env.sh` stay) and try C in Turkish only. A beat may carry `delivery`, a short English
    acting note (at most 80 characters, no brackets); the story format asks for one on every beat. Where
    `speech_i18n.<lang>.delivery` is on, every line of that language is cloned from the reference clip alone (the model
    card's style-controlled cloning) with the note in brackets before the text (`37e2438`). On for vows tr; s01e01 has
    notes on all 24 beats. Turning it on makes every Turkish line of every episode stale on its next speech run;
    s01e02-07 have no notes yet, so a rerun would speak them reference-only without a note. A+B+D s01e01/tr kept in
    `runs/vows/_backup/tr-abd-2026-12-06/`. Result s01e01 tr: check all passed, 8 of 220 words differ under music
    (3.6 %, was 0), 145.2 s (was 142.9), 35 takes (was 29); 4 lines kept with 1 word off (b07, b12, b13, b19), and
    the slow notes cost takes on the pace floor (b10, b18, b20). Waiting for a listen to
    `runs\vows\s01e01\tr\render\s01e01_tr.mp4`: if it is liked, s01e02-05 get notes and are respoken; if not,
    `delivery` goes off for tr.
    Listened: not liked (the voice changes
    person from line to line). Measured (no speaker-verification model here, so a voice signature of mean MFCC 1-19
    over voiced frames plus median pitch; it separates the four speakers' reference clips, 64 apart against 18-22
    between one speaker's lines): Clara's 17 lines, distance to the next line 16.6 old clone / 18.3 A+B+D / 32.6 notes,
    pitch spread 0.31 / 0.95 / 2.13 semitones (b04 to b05 jumps 6.5); Vivienne's b09 went to about 500 Hz, both Nora
    lines sit nearer another speaker's reference than her own. Cause, isolated on 13 lines with the same seed four ways
    (`runs/_qa_dl/tr_timbre/`): the notes mode itself. A note needs reference-only cloning (with the transcript
    continuation the model reads the English note aloud: "soft and wistful, like a quiet confession" heard on 9 of
    13), and both halves loosen the voice: Clara next-line 21.8 continuation / 30.8 reference only / 45.4 reference
    plus note; Vivienne 33.9 / 38.9 / 87.9. The model card warns style control varies between runs. Not the cause:
    seeds (A+B+D varies seeds too and holds) and the designed voices (every line clones the same clip in all modes).
    Proposal: notes off for tr, back to A+B+D. Comparison: `runs\_qa_dl\tr_notlu_notsuz_karsilastirma.wav`.
    The same problem was heard in the A+B+D half (not in the first Turkish, cloned from the
    English voice). Notes turned off for tr (`11a1a84`); s01e01/tr back to A+B+D, the noted one kept in
    `runs/vows/_backup/tr-notes-2026-12-06-s01e01/`. A+B+D already clones every line fully (clip + its transcript), so
    the difference is the reference clip itself. Clara's 17 lines, full cloning, stage_tts seeds and retakes, Turkish
    name spellings, from (a) the old clip cloned from the English voice and (b) the designed Turkish clip
    (`runs/_qa_dl/tr_ref_ab/`, interrupted by a restart and finished; no broken files): distance to the next line
    16.4 (a) / 18.7 (b), pitch spread 0.32 / 0.96 semitones; 17 takes / 18, all accepted. (b) reproduces A+B+D's takes.
    The designed clip carries a wider pitch, and every line clones it. Listening file (a first, beep, then b; b01-b06,
    0.35 s pauses): `runs\_qa_dl\tr_klon_tasarim_karsilastirma.wav`.
    (b) was chosen on 2026-12-06 ((a) sounded lifeless). The Turkish voice stays the designed clip with
    A+B+D and no notes, as all five episodes are now: no Turkish line of s01e01-05 would be respoken (checked with
    stage_tts's own line_done) and every Turkish check passes. Option (a) trial files kept, not used:
    `runs/_qa_dl/tr_ref_ab/a_clone/` (17 Clara lines), scripts and logs in `runs/_qa_dl/tr_timbre/`. Not an upload
    approval: Turkish upload stays off.

56. Reach and covers (2026-12-07: settings to help the Shorts reach as many people as possible, and an eye-catching
    cover for every episode that belongs to that episode). Built in `196e3ec` and the commit after it:
    - Cover per episode: a draft episode carries `cover` {desc, chars, loc, hook per language, optional plate}; the
      validator wants 1-3 people, each in a beat at that place, and a hook of 2-4 words, at most 24 characters, not
      used by an earlier episode. The stills stage makes `stills/cover.png` from the outfits and plate (framing words
      in `stage_images.COVER`: dark headroom, faces just below the middle, no lettering) and the visual check judges it
      like any still. The uploader draws the hook in upper case in the upper middle (y 250-820 of 1920) with a small
      "<SERIES> · EPISODE N" line above it; nothing in the bottom quarter or at the right edge (the Shorts buttons),
      1080x1920, under 2 MB. s01e01-23 got their cover blocks by hand (`runs/_qa_dl/covers/fill_covers.py`, checked
      with the validator's own rules); the story task writes them from now on. Samples, s01e01-03 in en and
      tr: `runs/_qa_dl/covers/samples/`, approved on 2026-12-07. s01e04-23 were made with
      `runs/_qa_dl/covers/backfill_covers.py` (stills stage `--only cover`, the visual stage's judge and prompt, flagged
      seeds into qa/rejects.json, at most 3 seeds; most of those episodes have no other stills yet, so the visual
      stage itself cannot run on them). The judge passed all 20 on the first seed. Looked at by eye: in two the hook
      crossed a face on every seed (e10 Vivienne leaning over a desk, e19 Clara standing behind Vivienne); both got a
      new wording with the faces low and a seed chosen from 4 candidates (`seed` in their cover block). All 23 covers
      in en and tr: `runs/_qa_dl/covers/all/`, contact sheets `kapaklar_tumu_en.jpg` and `kapaklar_tumu_tr.jpg` next
      to it. Cost if the framing is wrong: one cover still per episode again (about 12 s each plus the judge).
      Side effect found on the first sample run: the visual check judged s01e01 again (clip b23a's record had changed
      after its last verdict), flagged clip b23a twice ("unparseable", a judge failure) and turned it off. The
      uploaded video and the en/tr renders still have the clip; only a new render of s01e01 would show the still.
    - Thumbnail: set once processing has succeeded and again whenever the cover file changes (the record keeps a
      16-character digest; an old record with `thumbnail: true` gets the new cover once).
    - Hashtags: `youtube.hashtags` per language, at most 3 (YouTube shows 3), at the end of the description:
      en #shorts #drama #vowsandlies, tr #shorts #dizi #yeminlerveyalanlar.
    - Re-scheduling the test video: s01e01/en has `publish_at: null` (its schedule was cleared after
      the private test). On the first real upload run the uploader sees a recorded video with no publish time, picks
      the next free slot like a new upload and sends videos.update part=status (50 units), then sets the cover.
      Tested with the fake API (`test_test_upload_without_a_publish_time_is_scheduled`).
    - Repetition (YPP "repetitious content"): already in place were a cliff type different from the last 6 episodes,
      each secret revealed once, and the critique step of the story task. Added: the card rule in story-format (no
      event and cliff that repeat an earlier card's situation and outcome) and a code check (an event+cliff sharing
      half or more of its content words with an earlier card fails). The code check catches only near-verbatim
      repeats: on the written cards the highest overlap is 0.23. Repeats by meaning found by reading: Vivienne's
      marriage-for-X price (e04, e10, e23, e33, e44), Clara finding Thomas alone in the library at night (e20, e38),
      visits to Thomas's office (e09, e15, e29, e41). Proposal: rewrite cards e38 and e44 before their days are
      written (the owner's call).
    - Cold open: proposed, not built (it touches the canon of s01e01-02). (1) A story-format rule that the first shot
      shows the cover's moment and the first line states the stakes; for s01e01 that means opening on the photograph
      (b03), a new render. (2) Code only: the cover still for about 1.2 s at the start of every video, which costs
      length inside the Shorts window.
    - Channel art for the channel as a whole (not one series), from FLUX.2 klein with lettering drawn by Pillow
      (`runs/_qa_dl/channel_art/make_channel_art.py`, 3 profile pictures and 3 banners). Banner `banner_2_tul` (sheer
      veils in a dark hall, the channel name and "SHORT DRAMA SERIES · NEW EPISODES EVERY DAY" inside the 1546x423 centre) is on
      the main channel: channelBanners.insert, then channels.update with the channel fields read just before, read
      back and verified (`set_banner.py`, state before in `branding_before.json`, 150 units). Chosen because the other
      two lose their faces or props in the 2560x423 desktop strip. The API cannot set the profile picture: the owner
      uploads `runs/_qa_dl/channel_art/SECILEN_profil_resmi.png` (gold "P" in a gold ring on burgundy silk, the most
      readable at 98 px) in Studio, Customisation, Branding.
    Not verified: where YouTube shows an API-set cover for a Short (the Shorts feed shows a frame; the cover shows on
    the channel page and in search), and whether the hashtags change reach.

57. Repeats and the cold open (2026-12-07).
    - Week 2 cards rewritten before their days are written (`runs/_qa_dl/cards_rewrite/rewrite_week2.py`; the old
      files are next to it), revalidated with `story_validate.py vows --cards-week 2`. e38 (Thomas alone in the library
      at night lets Clara at the papers, as in e20): Clara waits for him at his car in the rain and he refuses, but
      says the safe opens to Saturday's date; e39 still opens the safe after midnight. e44 (Vivienne's fifth bargain):
      she asks for nothing and offers nothing; the letter stays. e29 and e41 (the third and fourth visit to Thomas's
      office): the chapel gate, Clara holding the torn halves; the hospital birth register, where the clerk tells what
      Thomas used to tell. Plot, secrets, threads and cliff types unchanged. Still in the cards: Vivienne names a price
      in e33 (the christening), the fourth in the season.
    - Cold open from now on: a day draft's first beat is the cover moment, at the cover's place with its people
      (story-format, Day draft; the validator checks it). Days already written stay as they are.
    - s01e01 re-cut to open on the photograph: beats b03 b04 b01 b02 b05..., no line changed, so no new speech
      (`runs/_qa_dl/covers/recut_s01e01.py`). Rendered again in en and tr; both checks pass. Before: episode file, qa,
      the b23a clip, both timelines, both final videos and the upload record in `runs/vows/_backup/s01e01-recut-2026-12-07/`.
    - Unreadable judge replies: s01e01's clip b23a had been turned off on two replies the judge gave that could not be
      read. Now an unreadable reply is asked once more with 600 tokens allowed; unreadable twice is no verdict: nothing
      is rejected or turned off, and the item is listed with the kept ones so the check notes it. With that, b23a's
      original clip (seed 1149001481, the one in the uploaded test video, remade identical) was judged again and
      flagged for a real fault: the broken flute turns into a whole tumbler within the first second (it is in the
      uploaded video too). Its next seed was flagged for a broken piece that turns from gold metal into a second glass
      stem (seen by eye at frames 28-34). So b23a now shows its still, by the normal rule. Cost: 3.5 s without motion.
    - Replacing the test video: YouTube cannot swap a video's file, so the re-cut goes up as a new video. A record
      with `replace` set is moved aside (`upload_main.replaced-<id>.json`), the title search never takes the old id
      again (`superseded`), and the log asks the owner to delete the old video in Studio; code never deletes a video.
      `runs/vows/s01e01/en/upload_main.json` has `replace` set for <video id>; a dry run shows a fresh upload, cover
      and playlist item and no deletion. Nothing goes up until the owner approves; then the owner deletes <video id> in Studio
      (it is private; deleting it also takes it out of the playlist).

58. Going live and picking up after the PC was off (2026-12-07: the roadmap is fine, but if the PC is off at publish
    times it must carry on from where it stopped as soon as it is on again).
    - Publishing is YouTube's (private + publishAt), so a PC that is off at a publish time changes nothing. What has to
      hold: the next run after a stop carries on with no second copy, no skipped episode and no publish time in the past.
    - `series/vows/queue/day-000.json` (status produced: s01e01, s01e02) puts the two episodes made before the queue
      began first in the upload order; the first live run gives e01 (uploaded, no publish time) a slot and uploads e02.
    - The Turkish channel is parked (`youtube.channels_parked.tr`, with a note): Turkish is still produced every night,
      nothing is uploaded for it and the reports no longer say "not configured" each morning. Back on when wanted:
      move the entry back into `youtube.channels`.
    - Slots keep episode order: a slot is never handed out before a future slot already held (a hole left between held
      slots stays empty rather than letting a later episode publish first).
    - Catching up: a run whose day passed produces the next ready day too while fewer than 3 days of episodes are made
      but not out on YouTube (uploaded with a publish time still ahead, uploaded with none, or not uploaded), up to 3
      days a run, and only if 1.25 times the first day's night time plus the upload's 1.5 h is left of the 9.5 h. Why:
      after a stop the next uploads go to the first slot after the last held one, so order holds by itself, but the
      stock ahead of YouTube is short and one more missed morning would leave a gap; producing more days refills it
      from the ready story days (2 at the steady state, the story task writes up to 2 a run). Days produced this way
      get the night name <date>-2, -3.
    - The story task's silence: the buffer section says how many more mornings production can go on with no new story
      day and when the story task last ran (task_log.md); not run for 30 h makes the report "needs attention" (the
      Claude app was closed: it does not start with Windows unless that is turned on).
    - Rehearsal mode: with `control/REHEARSAL` present uploads are private with no publish time and a recorded video
      without one keeps none; a killed upload resumes its session (no publish time is never "too soon"). Removing the
      file is the switch to live: the next run gives every such video a slot in order and uploads nothing again.

59. Reviews and rehearsal of ruling 58 (2026-12-07, overnight, unattended).
    - Three independent review rounds; every blocking or important finding fixed with a test (01c00ec, 85c1036,
      14980da): rehearsal days ("uploaded", videos with no time) come back at go-live (`waits_for_slot`); a video that
      cannot get its time stops its channel so a later episode never takes an earlier slot; a video found by title or
      whose time reached YouTube but not the record keeps YouTube's state (read with videos.list part=status, never made
      private again, publishAt normalised); a re-cut keeps the old slot and takes the old copy's time away (private, not
      deleted); an uploaded day whose record lost its video (re-cut not up yet) comes back; one catch-up day needs at
      least 3 h. Left as is (minor): a re-cut whose old slot is under 2 h ahead goes to the end of the order (logged); a
      second run on the same date (a restart) produces the next ready day before it uploads, and its night report
      shares the date's name (the report keeps both as attempts).
    - Rehearsal through the real Task Scheduler path (Start-ScheduledTask), control/REHEARSAL present, 01:42–09:11:
      day 1 marked produced without work; day 2 (e06–e08) produced; killed during stills (Stop-ScheduledTask: no
      process, port or GPU memory left, stale lock kept); restarted: lock taken over, done stages "nothing to do", day 2
      produced, then "behind (8 not out, 9 wanted)": day 3 (e09–e11) produced as night 2026-12-07-2; upload: e01 kept
      no time, e02 uploaded; killed right after it (before cover and playlist); restarted: day 4
      (e12–e14) produced first (a restart is a new run); killed again during speech and carried on by ai-dizi-devam;
      upload: e02 not uploaded again (cover and playlist added), e03–e09 uploaded once each. e10 got HTTP 400
      uploadLimitExceeded (the channel's cap: 10 uploads that Pacific day with e01's replacement), the channel stopped,
      e11–e14 waited in order; now deferred at once (6b768b0). Channel check (videos.list): e01–e09 all private, no
      publishAt, one video per episode. Days 0–2 uploaded, 3–4 produced, 5–7 ready.
    - Go-live (09:13): control/REHEARSAL removed. Dry runs: the morning run reopens days 0–4 and uploads/schedules
      e01..e14 in order; the uploader gives e01..e09 a slot each (13:00/18:00/23:00 UTC, in order) and uploads nothing
      again. The real first run is 2026-12-08 06:00, so e01 gets 2026-12-09 13:00 UTC. ai-dizi-sabah enabled with its
      trigger moved to start 2026-12-08 06:00 (not today); ai-dizi-devam enabled. The Claude task ai-dizi-hikaye is
      still "manual only": giving it a daily 06:00 schedule was refused by the app's permission check; the owner sets it on
      the task's page (ready days 5–7 carry production to the 2026-12-10 morning without it).
    - A run cut off by a power cut or shutdown after its 06:00 start is not started again by ai-dizi-sabah (it did
      start). So a second task, ai-dizi-devam (scripts/register_morning_task.ps1 registers both), runs
      `morning_run.py vows --resume-only` 3 minutes after the user logs on: with runs/morning.lock left by a dead owner it
      carries the run on (the lock is taken over; done stages say "nothing to do"); with no lock, or a live run, it
      exits 0 at once and writes nothing. Fired once through Task Scheduler while a run was going on: exit 0, nothing
      written, the run untouched.
    - Not observed: a missed 06:00 starting at the next logon (settings only: StartWhenAvailable, WakeToRun); a real
      power cut (Stop-ScheduledTask kills the same process tree); a cut during the bytes of an upload (uploads take
      seconds; the resumable-session path is covered by unit tests).
    - Done later on 2026-12-07: e01–e09 were given their
      publish times with upload.py, e01 at 2026-12-08T13:00Z (the first publish was moved a day earlier) and then
      13/18/23 UTC, read back from the API; `publish_delay_days` stays 1. The channel setting that held automatic
      dubbing for manual review is off (all languages, no review); the draft dubs of e01–e09 in 20 languages went live.
      e05: Studio says it cannot be translated automatically, so it has no dub (its caption track, en
      asr, is like the others'); left as it is for now. Turkish is still produced, not uploaded. The channel has its
      intermediate features; advanced features (which lift the daily upload limit) are eligible but not turned on.

60. Two logic gaps in e19–e21 closed before their days are produced (2026-12-07; found in the
    week 1 read-through, HAFTA-01-TR.md). Beat text only, EN and TR together, in the day drafts and the episode files;
    plot, secrets, threads, cliffs, covers, hooks and YouTube lines unchanged.
    - e18 has Adrian call his mother, against the Adrian of e13 ("not until Nora is safe"), and e19's "why would a
      Hale sign for him" was never answered. e19 b04–b10 now: she was the last person he wanted near Leo; Leo is on
      the Hale family's medical cover, which Adrian put him on the week he was born, so at midnight only its holder,
      Vivienne, could sign; he made her promise never to use Leo against Nora (the promise e23 b13 throws back at
      her). Why he put Leo on it stays "not yet" (S03 is week 2); the refusal now gives one concrete fact (bible).
    - e21 had Nora say she signed "yesterday at your kitchen table" with the signing never told and Clara noticing
      nothing (bible: a signature is shown or told as a scene). e21 b07: Vivienne came the morning before, after Clara
      left (for the e19 terrace), and Nora signed at the kitchen table; b09 "what changed in one morning?". e20 b02:
      Nora had barely spoken to Clara all evening.
    - summaries.jsonl and the drafts' summaries (e19–e21) and e19's tags updated; state.json needs no change.
    - Check (`story_validate.check_day` on the drafts of days 6 and 7, state rebuilt from the start state and days
      1–5, covers taken from the episode files because these drafts predate covers): the same result as before the
      change, only the cold-open notes of days written before ruling 57 (e19, e21, e22, e23). Length estimates: e19
      149.4 s, e20 150.6 s, e21 164.4 s (window 145–165). Rebuilt state after day 7 equals state.json; draft beat texts
      equal the episode files. Nothing of e18–e21 was rendered yet but covers, which do not change.

61. Weekly compilation (plan stage 9; 2026-12-07): `scripts/compilation.py`, a morning run step.
    The 21 episodes of a publishing week are joined into one long video per channel. Nothing new is produced, and no
    language model runs. Decisions:
    - **Shape.** Still vertical 1080x1920, not horizontal over a blurred copy. The audience comes from Shorts, on
      phones; vertical long-form fills a phone, and YouTube pillarboxes it on TV and desktop by itself. A blurred
      16:9 frame would shrink the picture on the phone and add a render pass.
    - **End cards.** Each episode but the week's last is cut where its "NEXT EPISODE" card starts. The cut is never
      sooner than 0.4 s after its last line ends, and has a 0.4 s video and audio fade. The week's last episode keeps
      its card. Twenty cards in a row would be noise, and the next episode follows at once anyway. The top tag
      "SERIES · EPISODE N" stays, since it marks the chapter.
    - **No "previously" part.** The episodes open cold (ruling 57), so there is no recap to cut.
    - **Chapters.** One chapter per episode in the description ("0:00 Ep. 1: The Envelope"; h:mm:ss after an hour).
    - **Title.** en "{series} | Week N: Episodes a–b (Full Story)"; tr "{series} | N. Hafta: Bölüm a–b (Tamamı)".
    - **Cover.** 16:9 1280x720, made from the cover stills of the week's first, middle and last episodes, with the
      series name, "WEEK N" and the episode range.
    - **Publish time.** The first `publish_time_utc` (20:30 UTC) after the week's last episode publishes, and at least
      2 h ahead. 20:30 sits between the 18:00 and 23:00 Short slots, so it never takes one. Week 1's last episode
      (e21) publishes on 14 Dec at 23:00 UTC, so week 1 would go out on 15 Dec at 20:30 UTC.
    - **First compilation.** `youtube.compilation.schedule` is false. Until the owner looks at the first compilation in
      Studio and approves it, it goes up private with no publish time. After that, set schedule to true; the next
      morning run gives the recorded video its publish time, and later weeks are automatic.
    - **Daily upload limit.** The compilation starts only after a clean Shorts upload (exit 0, or nothing to upload)
      and with at least 45 min of the run left. So it never takes a Short's place under the channel's daily upload
      limit. If YouTube refuses it with `uploadLimitExceeded`, it is deferred to the next run. It costs one upload
      and about 220 units of the project's 100 uploads / 10,000 units a day.
    - **Readiness.** A week waits until each of its 21 episodes has a video id with a publish time (or is public),
      a final file, and a passed check.
    - **Pace.** At most one week per channel per run, in week order. A parked language (no channel) is skipped.
    - **Records.** Each upload is recorded in `runs/<slug>/_weekly/week-NN/<lang>/compilation_<channel>.json`. These
      records are not `upload_*.json`, so they never count as Short slots. The video is found by title if a run dies
      after sending.
    - **Playlist.** The compilation is not added to the Shorts season playlist, which stays episode by episode. It
      goes into a playlist only if `youtube.compilation.playlist_id` is set.
    - **Music.** Only the episodes' own generated music and voices, nothing licensed. A Content ID claim on our own
      generated music is still possible (plan risk table); it would show in Studio at the first upload.
    - **Dubbing on long videos is not verified.** Check in Studio at the first compilation whether auto-dubbing
      covers it.
    - **Linking Shorts to the compilation.** The API cannot set a Short's "related video". The morning report lists
      which Shorts (episode and video id) to link to which compilation; that is done by hand in Studio.
    - **Trial on real episodes (2026-12-07).** s01e01–s01e09 en, into the scratchpad, with the same planner and
      ffmpeg command: 1235.9 s of video (planned 1235.74) in 95.9 s, 12.9x real time, 1.26 GB at 8 Mbit/s. A full
      week (about 50 min) is therefore about 4 min of NVENC and about 3 GB to upload. Frames 0.6 s before and 0.3 s
      after two joins: no "NEXT EPISODE" card before the cut, and the next episode's tag after it. The trial file
      was deleted.
    - **Dry run on vows.** "compilation week 1 en: waits (s01e10 is not uploaded with a publish time yet)".
    - **Tests.** `tests/test_compilation.py` (11): block, readiness, cut points, a real ffmpeg build from small inputs,
      upload private with and without schedule, the publish slot, deferral. Plus three morning run tests.

62. YouTube Analytics in the morning report (`scripts/analytics.py`, "## YouTube Analytics" section). Facts are from
    the YouTube Analytics API v2 docs, read 2026-12-07.
    - **Per channel.** Channel totals for the latest processed day. A table per episode and compilation for that day,
      and for the 7 days ending on it: views, engaged views, minutes watched, average view duration and percentage,
      and subscribers gained minus lost. It also shows a "Views now" column: the live counter, from `videos.list
      part=statistics` with the upload token, 1 unit per 50 videos. Other videos of the channel are summed in one
      line.
    - **Latency.** Analytics data is 48–72 h late. If yesterday is not processed, the report says so and uses the
      latest day with data.
    - **Views since Aug 2026.** A view counts from the first frame; "engaged views" means played past it.
    - **Not in the API: Shorts swiped away.** The Shorts feed's "chose to view" vs. "swiped away" is in Studio only.
      The report says "Not in the API (Studio only)" for it.
    - **Not in the API: audio language.** Views by audio track or dubbed language are not in the API either. The
      report says "Not in the API (Studio only)" for this too.
    - **Separate sign-in.** Scope `yt-analytics.readonly` gets its own token file,
      `secrets/youtube/token_<key>_analytics.json`, from `youtube_auth.py <key> --analytics`. The upload token is
      never touched, so a failed or revoked analytics consent cannot stop uploads.
    - **Failure.** With no token the section says "not configured". An API error becomes one "not available: …"
      line and never fails the morning run.
    - **What the owner does, once.** Enable "YouTube Analytics API" in the same Google Cloud project, then run
      `.venv-comfy\Scripts\python.exe scripts\youtube_auth.py main --analytics` and allow read-only analytics on the
      main channel. Repeat with `tr` when the Turkish channel goes live.
    - **Not verified.** The API itself against the real channel; no token exists yet.
    - **Tests.** `tests/test_analytics.py` (5), against a fake API.

63. e33 no longer has Vivienne name a price (2026-12-07, on the open e33 item).
    It would have been her fourth in the season, after e04, e10 and e23 (ruling 57 left it in the cards). The same
    rule as e38 and e44 applies: plot, secrets, threads and cliff type stay unchanged; only the "Vivienne names a
    price" pattern turns into another kind of pressure.
    - **The change.** In the library she lets Clara know she was seen at the bend, does not empty Nora's room, and
      asks for nothing. She slides a printed order of service across the table: Leo is to be christened in the chapel
      with the Hale name on the morning of the wedding. It is already arranged; there is nothing to agree to. The
      pressure is a thing already done, not a deal.
    - **Unchanged.** The title "The Hale Name", the hook, and the cliff (threat: one more broken rule and the signed
      original goes to the court that day). The christening that e34 and e36 build on is unchanged too.
    - **Revalidation.** `runs/_qa_dl/cards_rewrite/rewrite_e33.py` edits `story/drafts/cards-week-02.json`. The
      published `story/cards/week-02.json` was moved aside to `runs/_qa_dl/cards_rewrite/week-02.before-e33.json`,
      the validator refuses to overwrite it. Then `story_validate.py vows --cards-week 2` passed: 21 cards written,
      equal to the draft.
    - **Downstream.** Day 11 (e31–e33) is not written yet, so no day draft, episode or summary had to change.
    - **Trial output removed (same day).** `runs/s01e01_L0` and
      `runs/zz_probe_{altyazi,gercekcilik,l1,l2}` went to the Recycle Bin. The one test-set item that lived there was
      copied first: the L0 clip `e01L0_b24a` (121 frames) is now
      `runs/_qa_testset/s01e02_defects_2026-12-06/extra/e01L0_b24a`, and the test set's `manifest.json` (two `dir`
      fields) and `LABELS.md` point to it. Check with no model loaded: `qa_visual.load_items` on that manifest resolves
      88 items and 160 frame files, none missing; `e01L0_b24a_end` (defect, f_0108–f_0120) and `e01L0_b24a_start`
      (clean, f_0000–f_0103) read from the new folder, which holds all 121 frames.
64. Every episode opens on its strongest moment (2026-12-09). Evidence: in the Shorts feed half the viewers swiped e01 away and all of them swiped e02; 20 views, no
    subscribers. A stranger has to meet something that matters in the first second.
    - **What a viewer sees.** One of the episode's own lines plays first, for 1.5 to 6 s, over the episode's cover still
      as it slowly pushes in. The cover hook sits on top in large yellow letters from the first frame (it pops in over
      0.18 s), and the line has its own captions in the speaker's colour. The sound is the episode's final mix at that
      moment, music and voice together, with a 0.03 s fade in and a 0.12 s fade out. Then the episode runs unchanged
      from beat 1.
    - **Which line.** The episode key `opening` = `{beat: "bNN", from: "start" | "end"}`. The writer picks it in the day
      draft (docs/story-format.md, validator rule 6c). Without one, it is the last dialogue line after beat 1.
      - e01–e23 got theirs by hand (`runs/_qa_dl/hook_open/apply.py`; `preview.py` prints the piece each one plays).
      - e24–e26 are the story run's untracked output and were left alone. They open on their last dialogue line
        until someone adds `opening` (`apply.py --write s01e24 s01e25 s01e26` holds choices for them).
    - **Which piece (`scripts/opening.py`).** In this order:
      - whole sentences of 1.5 to 4 s, from the line's start or up to its end;
      - else a piece that stops at a comma;
      - else one whole sentence of up to 6 s;
      - a cut between words only when the sentence is longer than that.

      The piece never runs into the next line. Near the 175 s ceiling it gets shorter, and with less than 1 s of room
      there is no opening.
    - **Where it is used.**
      - Render writes `render/opening.json` and `opening.ass`; the final file is the opening followed by the episode.
      - The check expects the timeline length plus the opening, and hears the opening's words as one more line.
      - The weekly compilation leaves each episode's opening out (`skips` in `compilation.json`).
      - The series key `"hook_opening": false` turns the opening off.
    - **e01.** The video on YouTube is already the cold-open cut of ruling 57: rendered 7 Dec 01:04,
      uploaded 01:21, replacing <video id>. It opens on the cover moment but has no hook-line opening.
    - **Production.** From the next morning run, every newly rendered episode gets the opening, e18–e20 first
      (10 Dec 06:00). e01–e17 were uploaded before the rule. YouTube cannot swap a video's file, so the samples below
      went up as new videos (ruling 66).
    - **Proof on a real episode.** s01e16 en ran in a scratch runs root with hard-linked inputs (production files
      untouched). Render took 26 s, with the picture track reused. The check passed everything:
      - length 142.79 s = 139.29 s timeline + 3.50 s opening;
      - speech: 4 of 333 words differ (the published file: 3 of 322).
    - **Samples.** e04–e17 en were re-rendered with the opening the same way (`runs/_qa_dl/hook_open/samples.sh`), and
      all 14 checks passed with no new notes and at most 5 words different.
      - `runs/vows/<ep>/en/render_hook/` holds the final file, `opening.json` and `check_report.json` (1.9 GB in all).
      - Openings run 2.2–5.0 s; the longest episode, e06, is 157.1 s.
      - The scratch root `runs/_qa_dl/hook_open/e2e` holds hard links and the trial outputs, and can be deleted.
65. Titles start with a curiosity phrase (same request).
    - **Format.** `<phrase> | Vows & Lies Ep. N`; in Turkish, `<phrase> | Yeminler ve Yalanlar Bölüm N`. The phrase is
      the episode's `youtube_i18n.<lang>.title`, else the cover hook, else the episode title. It is at most 40
      characters, because the Shorts feed shows about the first 40 characters of a title. YouTube publishes no figure;
      the source is third-party guides:
      - vidiq.com/blog/post/youtube-shorts-titles
      - fluxnote.io/guides/youtube-title-character-limit-2026
      - tunepocket.com/youtube-shorts-video-titles

      The 100-character YouTube limit is still checked.
    - **The writer's rule.** Day drafts need `youtube.<lang>.title`. Per docs/story-format.md, a stranger must
      understand it without earlier episodes: who, by role, and what is at stake, never the answer. The validator
      refuses a title that is missing, over 40 characters, or holds `| < > #`.
    - **Uploaded videos keep their titles.** The uploader now uses the title from the upload record, the one sent at
      upload, in two places: when it looks for a video on the channel, and when it puts the next-episode link into the
      previous episode's description. That update re-sends the title. Before this change it built the title from the
      current rule, so with the new format it would have renamed e17 when e18 goes up. Test:
      `test_second_episode_links_back_and_updates_the_first`.
    - **e01–e17 on YouTube.** All 17 carry the new titles since 2026-12-09 (ruling 66).
66. e05–e17 replaced by their opening cut, e01–e17 retitled (2026-12-09). The approval covered deleting those 13
    private videos, and nothing else.
    - **How.** `runs/_qa_dl/hook_open/replace.py`, a one-off; pipeline code still never deletes a video. Per episode,
      in publish order:
      - check the old video: private, with the recorded publishAt;
      - upload `render_hook/<ep>_en.mp4` private with the same publishAt;
      - wait until processed, then confirm private + the same publishAt through the API;
      - set the thumbnail and add it to the playlist;
      - only then delete the old video and confirm it is gone;
      - give the previous episode the new title and its next link.

      The old record is kept as `upload_main.replaced-<old>.json`, and the new record lists it in `superseded`.
    - **Old → new (en, all publishAt verified through the API afterwards):** e05–e17, one new video each, keeping
      the old publish times (12-09 18:00Z to 12-13 18:00Z, three a day).
    - **Titles.** e01–e04 (public, same videos) were retitled with videos.update. Each description was rebuilt with
      the right previous and next links: all 17 checked; e17's next reads "coming soon" until e18 goes up.
    - **Playlist.** The 13 deleted videos' entries were removed; the season playlist now holds e01–e17 in order. It is
      still headed by a dead entry of <video id>, e01's old test video, which was already deleted. That entry was
      outside the approval and was left.
    - **Trap.** videos.list still listed e14's old video right after the delete's HTTP 204, and listed nothing a
      minute later. The script now waits up to a minute; the sequence stopped there once and was finished with
      `--finish`.
    - **Quota.** 3479 units and 13 uploads (Pacific day 2026-12-09) by real calls. The daily limit is 10000.
    - **Not verifiable.** containsSyntheticMedia was sent on every upload, but videos.list does not return it.
      Auto-dubbing of the new videos was not checked, and the old ones' dubs went with them. Local `render/` keeps the
      cut without the opening: the weekly compilation leaves openings out, so it is the same either way.
67. 60-second test cuts (2026-12-11). The question: does a shorter Short get more Shorts-feed
    impressions on this new channel? Studio on 11 Dec showed each episode reaching only 2-20 people in the feed. The
    approval covers uploading three test Shorts and nothing else: no deletion, no change to an existing video.
    - **Cuts.** `scripts/cuts.py build vows <ep>` takes each cut from the episode's final file with the opening. No new
      generation. The pieces:
      - the opening;
      - whole beats from PLAN (story order, adjacent ones merged), hard cuts with 50 ms audio fades;
      - the last beat ends where the "next episode" card starts, with a 0.4 s fade.

      The cuts, in `runs/vows/_cuts/<ep>/en/`:
      - Ep. 1: 57.0 s. Opening "Whose child is it, Adrian?", then the photograph, the birth certificate and "forty
        minutes" (b03 b04 b01), the rose garden (b15 b16), the sister and Vivienne's dropped glass (b20-b24). e01 had
        no opening cut, so its render_hook was made first with samples.sh: opening 1.83 s, check passed.
      - Ep. 5: 55.6 s. b03 b06 b07 b09 b12 b15 b16.
      - Ep. 9: 56.5 s. b04 b09 b10 b12 b14 b18 b19.

      All three are 1080x1920 at -14 LUFS, with no card. A local faster-whisper transcript (CPU) shows every line
      whole.
    - **Uploaded 2026-12-11 12:51-12:55 UTC** (approved by the owner, after the auto-mode check had
      refused the first try). `scripts/cuts.py upload vows s01e01 s01e05 s01e09`:
      - private, publishAt 15:30 UTC one a day, outside the episode slots;
      - title "<hook> | Vows & Lies Ep. N (1 min)";
      - the description's first line is "Full episode: <link>";
      - synthetic-media flag, the episode's cover;
      - not in the season playlist, where it would sit between the episodes.

      Read back through the API: all three processed, private, with the publishAt below.
      - Ep. 1: 2026-12-12T15:30Z, 58 s.
      - Ep. 5: 2026-12-13T15:30Z, 56 s.
      - Ep. 9: 2026-12-14T15:30Z, 57 s.

      Quota: 159 units and 3 uploads. containsSyntheticMedia was sent, but the API does not return it.
    - **Records.** `runs/vows/_cuts/<ep>/en/cut_main.json`, one folder deeper than the episode records. upload_record,
      used_slots (publish slots), the next-episode links, analytics.videos_of and the weekly compilation never see
      them (test_cuts).
    - **Morning report.** A "60-second test cuts" section. For each cut:
      - its age in hours since publish and its views now;
      - the full episode's age and views now;
      - both videos' views over their first N Pacific days, from YouTube Analytics (48-72 h late).

      Until a cut is uploaded the section reads "no test cut uploaded".
68. Episodes link to their weekly compilation in the description; every Short's related video stays the next episode
    (2026-12-11). The owner had looked at week 1 and approved it, and schedule became true
    (6b02f29). The report's advice to make the compilation the related video of its 21 Shorts would have broken the
    episode chain, since a Short has one related video. On that conflict the owner took the proposed solution.
    That approves this change, including editing the descriptions of that week's uploaded episodes.
    - **When.** compilation.py, after its upload step: a week's video is asked about (videos.list status, 1 unit)
      only once its publish time has passed. Only when YouTube answers privacyStatus public does the record get
      public_seen; a private or scheduled week is never linked.
    - **What.** Each of the week's episodes is read (videos.list snippet). One line is added after the season playlist
      line: "Watch all of week N in one video: https://youtu.be/<id>" (tr: "N. haftanın tamamını tek videoda izle").
      It is sent with videos.update part=snippet: the title, tags, category and languages as YouTube had them, the
      description otherwise unchanged. Nothing else is touched: no thumbnail, privacy or related video.
    - **Once only.** The week record keeps linked {episode: video id}, and a recorded episode is not read again. A
      description that already has the line is recorded without an update. Cost is 51 units an episode, about 1070
      for a week of 21. With too little quota left the step is DEFERRED to the next run.
    - **Later uploads.** upload.description() adds the same line in the same place once the week has public_seen. So
      an episode uploaded after that carries it, and a rebuilt description (the "next episode" link to the following
      upload) keeps it.
    - **Report.** The compilation section's line "Shorts to give it as related video (Studio)" became "episode
      descriptions: not linked yet / N of 21 link to it; not yet: ... / all 21 link to it".
    - **First real run.** Week 1 goes public on 15 Dec at 20:30 UTC. The 16 Dec 06:00 run should add the lines, but
      only if its Shorts upload is clean: the morning run starts compilation.py only then. Not run against YouTube
      yet: tested with a fake API (test_compilation Links) and a dry run.

## Progress
- [x] Preflight: quota, memory notes, machine state (2026-12-05 18:00)
- [x] Manifest, research notes (`research/*.md`), download approval, genre
- [x] git init, both venvs, ComfyUI v0.47.0, selfchecks green
- [x] Models downloaded and verified by sha256 (42 GiB, about 9 minutes)
- [x] Episode script and shot list (`episodes/s01e01/episode.json`: 24 beats, 49 shots, 303 words)
- [x] Stage scripts written
- [x] Speed probes: stills at two sizes and two weight types (`runs/s01e01/probe/klein.json`), one clip
- [x] Episode produced (English): `runs/s01e01/render/s01e01_en.mp4`, 156.4 s, 161 MB
- [x] Output checked (`runs/s01e01/check/report.json`: all passed), timings recorded below
- [x] Fresh-context review of the whole pipeline, one fix pass (see "Review")
- [x] The owner watched the pilot and chose to go on: L1 look, English pipeline first, more series later (2026-12-06)
- [x] Milestone 1 (2026-12-06): series unit (`series/vows`, fixture series test), clip style tag out of the code, L1 sheets,
  stills, 8 clips, picture track and English video regenerated and checked; L0 run kept in `runs/s01e01_L0` (in the
  Recycle Bin since 2026-12-07, ruling 63)
- [x] Milestone 2 (2026-12-06): `scripts/night_run.py` + `night_run.bat`, every stage takes several episodes, s01e02 written;
  night run on s01e01 + s01e02 killed during stills and started again: both checks passed (`runs/vows/nights/2026-12-05.md`)
- [x] Milestone 3 (2026-12-06): `scripts/upload.py` + `scripts/youtube_auth.py`, dry run on vows s01e01 + s01e02 (slots
  13:00 and 18:00 UTC, episode 2 links back, covers made); no real upload, no sign-in
- [x] Stage 7 code (2026-12-06): `scripts/morning_run.py`, the shared lock, the pause files, the task scripts, a dry
  morning run in the smoke test (`0842c70`, `c30ce53`); two review rounds fixed (`1512565`, `b4893a8`)
- [x] Visual check (2026-12-06): judge chosen and measured (rulings 53, 54), stage `visual` built (`16dc764`)
- [x] Owner: smoke test outside the app (2026-12-06 19:44, `runs\_smoke\smoke.log`): comfy and tts environments, GPU,
  ffmpeg, whisper, windowless pythonw and the morning dry run all ok; the one FAIL, torch missing in `.venv-dl`, is
  expected (downloads only) and is now reported as skipped (`e72d4d2`)
- [x] Owner: story task `ai-dizi-hikaye` created in the Claude app (2026-12-06; manual, no schedule yet)
- [x] Owner: story task to Auto permission mode and one "Run now" (2026-12-06 19:55 local): no approval asked,
  succeeded in 26 s, task_log "nothing to write" (7 days ready)
- [ ] Owner: double-click `scripts\register_morning_task.bat`; enable both tasks after the rehearsal (plan Stage 7
  steps 9 and 11)
- [ ] Owner: channel, Google Cloud project, OAuth client file, sign-in, season playlist (list in "First private upload")
- [ ] First private test upload of s01e01

## First private upload: what the owner does
Each language has its own channel: English on the main channel (key `main`), Turkish on a separate Turkish channel
(key `tr`). The keys and ids live in `series/vows/series.json` under `youtube.channels`:
`{"en": {"key": "main", "channel_id": "UC...", "playlist_id": "PL..."}, "tr": {"key": "tr", "channel_id": "UC...", "playlist_id": "PL..."}}`;
a channel may add its own `"times_utc": ["HH:MM", ...]` (otherwise `youtube.publish_times_utc`). `youtube.publish_delay_days`
(1) puts a video on the first free slot of the day after its upload. The old top-level `youtube.channel_id` and
`youtube.playlist_id` are no longer read. A channel with no token yet is skipped by the uploader, but no longer quietly:
it logs a "NOT CONFIGURED" line naming `youtube_auth.py <key>`, exits 78 (the other channels still upload), and the
morning report says "needs attention: upload not configured: ...". The Turkish channel can still come later; until then
every morning report asks for it. (A language with no entry in `youtube.channels` at all is skipped with a log line.)
1. Create the channels under the umbrella brand (brand channels on the Google account; verify each by phone, which uploads
   longer than 15 minutes and custom covers need): the main (English) channel and the Turkish channel.
2. In Google Cloud Console: create one project, enable "YouTube Data API v3", set up the OAuth consent screen (External;
   add the channels' Google account as a test user, or publish the app "In production": a project left in "Testing" has
   tokens that stop working after 7 days). One project and one client serve both channels (and share one daily quota).
3. Create an OAuth client ID of type "Desktop app", download its JSON and save it as
   `<REPO>\secrets\youtube\client_secret.json`.
4. Sign in once per channel: `.venv-comfy\Scripts\python.exe scripts\youtube_auth.py main`, open the printed link, choose
   the main channel, allow; it writes `secrets/youtube/token_main.json`. Then the same with `tr` and the Turkish channel
   (`token_tr.json`).
5. In YouTube Studio create the season playlist on each channel ("Vows & Lies: Season 1", and its Turkish title on the
   Turkish channel); put each channel id (`UC...`) and playlist id (`PL...`) into its entry under `youtube.channels`.
6. First private test: `.venv-comfy\Scripts\python.exe scripts\upload.py vows s01e01`. It stays private until its slot.
   To stop uploads without stopping production, create an empty file `control\PAUSE_UPLOAD` (`control\PAUSE_ALL` stops
   everything); delete it to go on.

## Measured on this PC
Source: `runs/s01e01/timings.json`, 2026-12-05. RTX 5080 16 GB, 32 GB RAM. A game and a browser were open and held about 5 GB of VRAM; whole-card VRAM peaked at 14 to 15.5 GB. Episode: 156.4 s (2:36), 24 lines, 47 shots, 8 motion clips, English only.

| Stage | Work | Seconds | Notes |
|---|---|---|---|
| Speech | load both models | 27.7 | VoxCPM2 and faster-whisper large-v3, both on the GPU |
| | 4 voice reference clips (once per series) | 70.9 | 37.5 s of audio |
| | 24 lines, 28 takes | 215.2 | 139.2 s of audio: 1.55 x real time including the transcription check; peak 5.8 GiB (torch's own count) |
| Stills | first 5 reference sheets, 704x1280 | 30.4 | 2.0 s each once warm, 22 s for the first |
| | 47 shots at 1248x2208 and 4 more sheets | 686.0 | median 9.6 s; about 7 s with no reference image, 10 to 11 s with one, 15 to 16 s with two or three; four shots took 51 to 69 s (b01a, b07a, b08b, b12a), cause not established |
| Clips | 8 clips, 704 frames = 29.3 s of video | 1857.4 | 65 frames 144 to 146 s, 77 frames 186 s, 85 frames 239 s, 93 frames 228 s, 97 frames 240 to 265 s, 121 frames 367 s: about 63 s of compute per second of video |
| Music | 204 s track, 3 tries | 87.3 | about 29 s per try |
| Render | picture, 3753 frames | 108.5 | 8 clips upscaled with Real-ESRGAN, 39 stills with camera moves; a second build took 115.8 s |
| | sound mix, two-pass loudness | 5.8 | |
| | final encode with captions | 16.5 | 1080x1920, 24 fps, 8.25 Mbit/s |
| Check | | about 30 | from the log timestamps |
| **One pass** | | **about 3130 (52 min)** | 20 minutes of machine time per finished minute of video; the clips are 59 % of it |

L1 regeneration, 2026-12-06 (same PC, owner's applications open; speech, timeline and music reused):

| Stage | Work | Seconds | Notes |
|---|---|---|---|
| Stills | 9 sheets and plates + 47 shots | 671.3 | sheets 3 to 4 s once warm; shots median 13 s, 7.6 to 24.7 s by reference count |
| | 4 candidates for 1 plate, then 4 each for 5 shots | about 50 + 100 | including a ComfyUI start each time |
| | 5 + 1 shots made again with the chosen seeds | 69.3 + 12.3 | |
| Clips | 8 clips, 704 frames | 2061.0 | 11 % slower than the L0 run (1857 s): 65 frames 166 s, 121 frames 445 s |
| Render | picture, 3753 frames | 112.4 | 8 clips with Real-ESRGAN, 39 stills |
| | sound mix + final encode | 6.0 + 16.4 | |
| Check | | about 33 | all passed, 7 of 306 words differ, the same one note (b16) |

What L1 needed before it was acceptable: 1 of 9 sheets and plates (the mirror plate again), 6 of 47 shots (two new wordings,
four seeds; the new b14b seed's first pick had a third hand), 2 of 8 clips cut short. Judged from contact sheets of every
sheet, still and clip (`runs/vows/s01e01/sheets/`) and the frame sheet of the finished file, not by watching it.

Night run, 2026-12-06 (night `2026-12-05`), s01e01 (finished) + s01e02 (new). Attempt 1 made s01e02's speech (model load
40.2 s; 23 lines, 23 takes, 106 s of audio in 219.3 s) and was killed during stills (`taskkill /T`; VRAM back to 3.9 GB).
Attempt 2, the same command:

| Stage | Seconds | Notes |
|---|---|---|
| speech | 8 | nothing left to do |
| timeline | 0 | |
| stills | 304 | only the 33 not made before the kill |
| clips | 1521 | 8 clips for s01e02 (1497 s of generation) |
| music | 86 | s01e02 |
| render | 149 | s01e02 in full; s01e01 sound mix and final encode only |
| check | 62 | both passed; s01e02 122.04 s, -14.0 LUFS, true peak -1.4 dBFS, 0 of 264 words differ, one note (b16 speaking rate) |

A new episode costs about 45 to 55 minutes of machine time (speech 4 to 5 min, stills about 10, clips 25 to 35, the rest
about 5), so three a night is about 2.5 to 3 hours.

Still probe (three reference images, first run of each): 1088x1920 14.6 s, 1248x2208 16.2 s; default and fp8 weights look the same.
Disk, as `du` reports it: models 42 GiB, the two environments 10 GiB, one episode's run folder 1.8 GiB (of which 0.4 GiB is a trial render).

What the output needed before it was acceptable:
- Stills: 3 of 47 shots needed a new prompt and a chosen seed (b04a, b15a, b23a). FLUX.2 klein misspells long words, so readable text does not come from the image model.
- Clips: 2 of 9 generated clips were defective. b24a (121 frames) breaks down from about frame 108 and is cut at 104; b14a ("petals drift down") filled the frame with giant petals and was made again.
- Music: 3 of 4 generated tracks went silent before the episode ended.
- Speech: 28 takes for 24 lines; b16 was kept although it is faster than the speaking-rate window (no word errors).
- Final check: 7 of 306 words differ in the transcription of the finished mix, all of them name and spelling variants.

## Review (2026-12-05)
A fresh-context reviewer read the whole pipeline after the first episode and reported 2 critical, 6 important and 4 minor findings. None of them affected the delivered episode (measured before any change: all 56 pictures match the episode file, no captions overlap, no input was newer than the render). One fix pass followed, each fix with a test that failed first (`tests/`, 47 tests), then two full chain runs: the first rebuilt the picture track once and passed the check, the second rebuilt nothing.

Fixed:
- A stage that is killed no longer leaves its ComfyUI behind holding the GPU: the server is tied to the stage's process with a Windows job object, and an interrupted start stops it (`common.tie_to_parent`; `tests/test_tie.py` includes the positive control).
- An output is no longer trusted just because its file exists: lines, stills, clips, music and the picture track are redone when what they were made from has changed (see "How to run").
- An episode file with a beat without shots, a speaker without a voice or a duplicate shot id is refused before any work starts; an unknown camera move fails before the encoder starts.
- Stills, clip frames and music are moved into place with `os.replace`: no half-written file can count as done, and no second copy stays in `comfy_data/output`.
- The check fails when more than half the words of any single line are wrong in the finished mix. It prints a note for every take that was kept without being accepted and for music that goes silent early.
- A caption can no longer overlap the next one.

Rulings on what was left as it is (cost if wrong):
16. The speech check stays English-only. Why: a second language cannot be proven without speaking it, and the trial was English only. Cost: the first non-English run needs that change first (recogniser language from the episode file, word normalisation that keeps non-ASCII letters).
17. A changed voice description is not detected. Why: voices are chosen once per series. Cost: a manual delete, described under "How to run".
18. Line b16 stays as it is; the check reports it as a note, not as a failure (ruling 7).
19. Temporary files and the GPU driver's cache are not redirected into this folder. Why: they are transient or shared with every other application. Cost: deleting this folder leaves those behind.
20. A clip that exists stays in use even if the clip budget is lowered later, and a music track that still goes silent after five tries is used and reported by the check.

Deferred, minor:
- A missing still or an emptied clip folder crashes the render in the middle of the encode instead of failing before it starts.
- `common.loudness` cannot read "-inf" (a completely silent file) and raises.
- With `--only`, a shot whose reference picture is out of date is redone on every such run until a full run redoes the reference.
- A caption whose words all carry the same timestamp gets zero length and is not shown.
- The end card dims the last picture to 30 %; a very dark final still could trip the black-picture check (a false alarm, not a miss).
- `comfy_data/output` still holds 274 MB of copies from before the fix.

Not verified:
- Nobody has listened to it. Voice quality, acting and the music are judged only by transcription, loudness figures and a spectrogram. Motion was judged from sampled frames, not by watching.
- The speech check is written for English only (the recogniser language is fixed and words are normalised to a-z). That is the first job of a multi-language phase.
- The caption safe area for Shorts comes from third-party figures.
- Every timing above was taken with the owner's applications open.
