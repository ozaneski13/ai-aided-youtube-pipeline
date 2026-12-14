# Troubleshooting

Start with the morning report, `runs/<series>/reports/latest.md`: its first line is the result and the reasons. The
full output of the run and every script it started is in `runs/<series>/reports/<date>.log`; each night run also
writes `runs/<series>/nights/<night>.md` and `.log`.

| Symptom | Likely cause | What to do |
|---|---|---|
| The morning task never ran | Tasks are registered **disabled**; they only run while you are logged on | Enable them ([scheduling.md](scheduling.md)); check "Last Run Result" in Task Scheduler |
| "needs attention: no ready story day" | The story step did not write a day before the morning run gave up waiting (60 min) | Check `series/<slug>/story/task_log.md`; run `story_context.py <series>` and the validate command by hand ([story-ai.md](story-ai.md)) |
| "the story task has not run since ..." | No dated line in `task_log.md` for 30 hours (in this project: the Claude app was closed) | Open the app or fix your scheduler; production goes on while ready days last |
| Story task log says `FAILED: ...` | The draft failed validation twice | Run the validate command yourself to see all errors; fix the draft or delete it and let the next run write it again |
| Validator: "length estimate ... outside the window" | Lines too short or too long for the season's 145 to 165 s | Aim for 18 to 20 beats, most lines 14 to 20 words ([story-format.md](story-format.md)) |
| Report banner: a day is `failed` | An episode failed its check twice; the serial stops behind it | Fix the episode (see its `check/report.json`), then set `"status": "ready"` in `series/<slug>/queue/day-NNN.json`; it gets 2 new tries |
| "deferred" (exit 75) | The night stopped before a check result: crash, time limit, ComfyUI port busy, out of memory, or the memory gate | Read the night's log. Not counted as a failed attempt; the second deferral in a row makes the report "needs attention" |
| Log: "memory gate waiting" | Less free VRAM, RAM or commit memory than the stage needs (10 GiB VRAM for ComfyUI and the judge, 7 GiB for speech) | Close GPU-heavy programs, or lower the thresholds on a smaller card ([hardware-and-model-choices.md](hardware-and-model-choices.md)) |
| ComfyUI does not start, port busy | Another ComfyUI or program on port 8189 (`scripts/comfy_client.py`) | Close it; the next run retries |
| The desktop stutters during generation | A known ComfyUI issue on Windows with 16 GB cards (`research/comfyui.md`) | The pipeline already starts ComfyUI with `--disable-pinned-memory`; raise `comfy.reserve_vram_gb` if you use the PC at the same time |
| Uploads stopped after about a week | OAuth consent screen left in "Testing": tokens expire after 7 days | Publish the app "In production" and sign in again with `youtube_auth.py` ([youtube-setup.md](youtube-setup.md)) |
| "NOT CONFIGURED" (uploader exit 78) | A sign-in token or the client file is missing | Run `youtube_auth.py <channel key>`; production goes on meanwhile |
| `uploadLimitExceeded` | YouTube's per-channel daily upload cap (a new channel was capped at 10 a day) | Nothing; the uploader defers to the next run |
| Video uploaded but has no publish time | `control/REHEARSAL` exists | Delete it; the next run schedules those videos in order |
| Production refused: low disk | Less than 15 GiB free on the runs drive | Delete old episode folders under `runs/` ([running-and-outputs.md](running-and-outputs.md)) |
| No report at all | The run crashed before it could write one | Look for `runs/<series>/reports/crash-<date>.txt`, else `runs/morning-crash.txt` |
| PC lost power during a run | The lock is left with a dead owner | Nothing; the logon task resumes it, and a stale lock is taken over |
| Tests: 7 skipped | Six read a produced episode that is not in git | Normal on a fresh clone |

A quick health check that runs no models and uploads nothing: double-click `scripts/smoke_outside_app.bat` and read
`runs/_smoke/smoke.log`. For questions about *why* something is built the way it is, search
[engineering-log.md](engineering-log.md): it records every ruling and measurement.
