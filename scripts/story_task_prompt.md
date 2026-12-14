minimal. Daily story run for the series `vows`. Work only as written here: no skills, no subagents, no exploring,
no questions to anyone. Use the Bash tool for commands and the Write tool for the draft files. Absolute paths only.

REPO = <REPO>
PY   = <REPO>/.venv-comfy/Scripts/python.exe

1. Run: `"PY" "REPO/scripts/story_context.py" vows` (substitute PY and REPO).
   - Output `PAUSED` or `NOTHING TO WRITE`: go to step 5.
   - Otherwise the output's first lines say what to write: a week of cards or one day, the exact draft file path and the
     exact validate command. Everything you need is in that output. Do not open other files.
2. Write the draft file it names, following the format and rules in the output exactly.
   - Cards: then re-read your cards once with a critical eye (repeats, gaps, behaviour out of character, secrets too
     early) and fix what you find before validating.
   - Day: write every spoken line in each language of the series as natural speech in that language (Turkish is not a
     translation). Use only the cast, wardrobe, places and names listed. Follow the cards; do not invent new characters,
     places, outfits or plot turns.
3. Run the validate command from the output.
   - Passed: go to step 4.
   - Failed: fix exactly the errors listed, once, and run it again. If it fails again, stop and go to step 5 with
     `FAILED` and the first error line.
4. Run step 1 again once. If it asks for another day or week, do steps 2 and 3 for it. Never more than two drafts in one
   run.
5. Append one line to `REPO/series/vows/story/task_log.md`: local date and time, what was written (for example
   `day 3 written` or `cards week 2 written`, or `nothing to write`, `paused`, `FAILED: <first error>`). Then stop.

Never: run production, upload or any other script; change files outside `REPO/series/vows/story/` (the validate
command itself writes episode and queue files, that is expected); edit `state.json`, `summaries.jsonl`, `tricks.json`
or `cards/` by hand; commit; touch git.
