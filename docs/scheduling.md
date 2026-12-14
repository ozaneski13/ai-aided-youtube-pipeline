# Scheduling

Two things run every morning, independently of each other:

| What | Where | When | Writes |
|---|---|---|---|
| Story task | in this project: the Claude desktop app (any scheduler works, see [story-ai.md](story-ai.md)) | daily 06:00 | story drafts, then episode files and `ready` queue entries through the validator |
| Morning run | Windows Task Scheduler | daily 06:00, plus a resume task at logon | videos, uploads, the morning report |

The story task keeps up to 3 ready days ahead, so production goes on for a few mornings even if it does not run.

## The morning task (Windows Task Scheduler)

Double-click `scripts\register_morning_task.bat` (optionally with a series slug; the default is `vows`). It registers
two tasks, both **disabled**, with paths taken from wherever the repository is:

- **`ai-dizi-sabah`**: daily at 06:00, runs `.venv-comfy\Scripts\pythonw.exe scripts\morning_run.py vows` in the repo
  root (no window opens). It wakes the PC, starts when available if 06:00 was missed, ignores a second start
  while one runs, and is stopped by Task Scheduler after 10 hours (the run keeps its own 9.5-hour budget so it
  always writes its report first).
- **`ai-dizi-devam`**: 3 minutes after you log on, runs the same with `--resume-only`. It carries on a morning run
  that a power cut or shutdown stopped, and does nothing otherwise.

(The names are Turkish: *sabah* is "morning", *devam* is "carry on". To rename them, change `$Name` and `$ResumeName`
in `scripts/register_morning_task.ps1` and the names in `scripts/unregister_morning_task.bat`.)

Both run as you, with logon type Interactive and no stored password, so **they run only while you are logged on**.
Enable them in Task Scheduler (Task Scheduler Library, right-click, Enable) or with
`Enable-ScheduledTask -TaskName ai-dizi-sabah` in PowerShell. Remove both with `scripts\unregister_morning_task.bat`.
`register_morning_task.ps1 -Check` prints what would be registered without registering it. In Task Scheduler,
"Last Run Result" is the exit code: 0x0 ok, 0x1 failed, 0x4B (75) deferred.

If no ready story day exists at 06:00, the morning run waits up to 60 minutes (`--wait-minutes`) for the story task,
looking once a minute. Still none: the report says "needs attention: no ready story day".

## The story task (Claude desktop app, as used in this project)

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

To use another AI, a script, or your own writing instead, see [story-ai.md](story-ai.md). The morning run does not
care who wrote the story days, only that they passed the validator.

## Pause files

Empty files in `control/` at the repository root. Create one to stop, delete it to go on.

| File | Effect |
|---|---|
| `control/PAUSE_UPLOAD` | Production goes on, nothing is uploaded. |
| `control/PAUSE_ALL` | Story task, morning run, night run (before its next stage) and uploader all stop. |
| `control/REHEARSAL` | Uploads go up private with **no** publish time. Delete it to go live: the next run gives every such video a slot, in episode order, without uploading again. |

The tests move this folder with the `AIDIZI_CONTROL` environment variable.

## The morning run step by step

1. `control/PAUSE_ALL` present: a short report "paused", exit 0.
2. Takes the lock `runs/morning.lock`; another live run holds it: a short report "skipped", exit 0.
3. Picks the oldest `ready` day whose episodes have not all passed the check, or waits for one (above). A `failed`
   day stops the serial (see [troubleshooting.md](troubleshooting.md)).
4. Needs ffmpeg and at least 15 GiB free on the runs drive (`--min-free-gb`). Runs `night_run.py` for the day's
   episodes, at most 6 hours (`--night-hours`). After a missed morning it catches up with up to three days.
5. Uploads every produced day in order (at most 1.5 hours, `--upload-hours`), unless paused or `--no-upload`.
6. Builds the weekly compilation when a week is complete and enough time is left.
7. Writes the report (see [running-and-outputs.md](running-and-outputs.md)).

The waiting, the night and the upload share the 9.5-hour budget (`--total-hours`). Every option is listed at the top
of `scripts/morning_run.py`; the full description is in [engineering-log.md](engineering-log.md).
