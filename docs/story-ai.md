# The story AI: what Claude did here, and how to use another AI

## What was used in this project

The only part of the pipeline that uses a large language model is **writing the story**: a week of episode cards
now and then, and every day the next *story day* (three episodes of dialogue, shot descriptions, cover, YouTube
texts). In this project that was done by **Claude**:

- a **scheduled task in the Claude desktop app**, daily at 06:00,
- model **Opus 5.5**, permission mode **Auto** (no approval prompts),
- with the prompt in `scripts/story_task_prompt.md`, word for word, with `<REPO>` filled in.

One run (two drafts) used 117k to 154k tokens and 4 to 9 minutes; a week of story used about 2 % of the weekly usage
limit of the subscription it ran on ([costs-and-limits.md](costs-and-limits.md)).

**The pipeline code itself never calls Claude or any other LLM API.** No script in this repository sends text to a
language model. The writer is an outside step that reads files and writes files. That makes it easy to replace:
any AI (or a person) that produces the same files works, and the rest of the pipeline cannot tell the difference.

## The contract: what the story step must do

### 1. Read the context

```bash
.venv-comfy/Scripts/python.exe scripts/story_context.py <series>
```

It prints one of three things:

| Output | Meaning |
|---|---|
| `PAUSED` | `control/PAUSE_ALL` exists. Write nothing. |
| `NOTHING TO WRITE` | Enough ready days are queued (3 by default) or the season is complete. Write nothing. |
| A first line starting `TASK:`, then sections | What to write, where, and how to validate it. |

The `TASK:` line names the mode, the exact draft path and the exact validate command, for example:

```
TASK: write day 8 (episodes 24-26) to .../series/vows/story/drafts/day-008.json, then run python scripts/story_validate.py vows --day 8
TASK: write the cards of week 2 (days 8-14, episodes 24-44) to .../story/drafts/cards-week-02.json, then run python scripts/story_validate.py vows --cards-week 2
```

The sections after it are everything the writer needs, so it does not have to open other files: series languages
and the names allowed in dialogue, the whole bible (`story/bible.md`), the season frame for this week (threads,
turning points, secrets that may be revealed, the finale), the current `state.json`, the cards of the days to write,
recent summaries, the cliffhanger types of the last 6 episodes, the prompt rules (`story/prompt_rules.md`), wardrobe
and locations, and the exact draft format (copied from [story-format.md](story-format.md)). Options:
`--target-ready N` (days to keep ready, default 3) and `--max-days N` (days per run, default 2).

### 2. Write the draft file

One JSON file at the path the `TASK:` line gives:

| Mode | File | Format |
|---|---|---|
| Cards | `series/<slug>/story/drafts/cards-week-NN.json` | `{"week": N, "cards": [...]}`, one card per episode of the week (section "Card" of [story-format.md](story-format.md)) |
| Day | `series/<slug>/story/drafts/day-NNN.json` | `{"day": N, "episodes": [...]}`, `episodes_per_day` episodes (section "Day draft" of [story-format.md](story-format.md)) |

The file must be plain JSON (UTF-8, no Markdown code fences around it, no comments). Every spoken line must be given
in every language of the series; in the example the Turkish lines are written as natural Turkish, not translated
word for word.

### 3. Validate, fix once, validate again

```bash
.venv-comfy/Scripts/python.exe scripts/story_validate.py <series> --day N
.venv-comfy/Scripts/python.exe scripts/story_validate.py <series> --cards-week N
```

Exit 0 means passed. On a pass the validator itself writes what production reads: episode files
`series/<slug>/episodes/<id>/episode.json`, updates `story/state.json`, `summaries.jsonl`, `tricks.json`, and writes
`queue/day-NNN.json` with status `ready` (for cards: `story/cards/week-NN.json`). On failure it exits 1 and prints one
line per error, for example `ep 3 beat 4: speaker nora is in terrace, beat is in library`, and writes nothing.
`--dry-run` checks without writing. The full list of checks is in
[story-format.md](story-format.md) (section "Validator checks on a day draft"):
schema and types, every language present, known cast, places and outfits, only letters and allowed punctuation in
spoken text (no digits), capitalised words must be listed names, the length estimate inside the season's window,
clip count, cover and hook rules, title at most 40 characters, consistency with the story state (who is where, who
may know which secret, the clock never goes back), and no repeated cliffhanger types or situations.

The Claude prompt allows one fix and one retry, then gives up for the day. A script can retry more, but each
retry costs tokens.

### 4. Repeat or stop, and log

Run the context again once; if it asks for another day, do it (at most two drafts per run). Then append one line to
`series/<slug>/story/task_log.md` that starts with the local date and time as `YYYY-MM-DD HH:MM`, for example
`2026-12-06 04:15 cards week 2 written; day 4 written`. The morning report reads the last dated line of this file;
if it is older than 30 hours, the report says "needs attention" (`STORY_SILENT_HOURS` in `morning_run.py`).

### Rules the writer must keep

From `scripts/story_task_prompt.md`: change nothing outside `series/<slug>/story/` (the validator's own writes are
expected); never edit `state.json`, `summaries.jsonl`, `tricks.json` or `cards/` by hand; do not run production,
upload or other scripts; no git. A replacement should keep these rules, best by giving it access only to the
commands it needs.

### Timing

- Run it **before or around 06:00**, the time of the morning run. The morning run waits up to 60 minutes for a ready
  day; with a buffer of ready days it does not need to wait at all.
- It can run at any other time too: it only writes when fewer than 3 days are ready, so extra runs are harmless.
- It must not run twice at the same moment (two writers could pick the same day). Scheduling it once a day avoids that.

## Options for using a different AI

### A. Another agent app or CLI with file access and a scheduler

Any assistant that can run shell commands, write files and run on a schedule can use
`scripts/story_task_prompt.md` almost as it is. Change:

- the Claude-specific wording: the first word `minimal.` and "no skills, no subagents" were cues for the Claude app's
  own features; "Use the Bash tool ... and the Write tool" names Claude's tools. Replace them with your tool's
  terms or drop them.
- `<REPO>` (two places), the series slug `vows` (several places), and the Python path if yours differs.
- the schedule (daily, before 06:00) and a mode that runs commands without asking for approval, limited to this
  folder if your tool allows it.

### B. A small script that calls an LLM API

The most portable option: a script you schedule yourself (Windows Task Scheduler, cron), calling any LLM API, for
example an OpenAI-compatible endpoint, the Anthropic API, or a local server such as Ollama, llama.cpp or vLLM. It is
not part of this repository; the outline:

1. Run `story_context.py <series>`. Stop on `PAUSED` or `NOTHING TO WRITE`.
2. Parse the draft path and the validate command from the `TASK:` line. If the line lists two days, handle them one
   after the other: the second needs the state the first one's validation wrote, so run `story_context.py` again
   after each pass.
3. Build the prompt: the writing rules from steps 2 and 3 of `story_task_prompt.md` (the parts about cards and day
   writing) plus the whole context output. Ask for **only** the JSON of the draft file.
4. Call the model. Strip code fences if it adds them, check that the reply parses as JSON, write it to the draft path.
5. Run the validate command. On exit 1, send the error lines back to the model with its previous draft and ask for
   a corrected file; retry a fixed number of times (the Claude task used one retry).
6. Append the `task_log.md` line (format above), including `FAILED: <first error>` when it gave up.

Keep the API key in an environment variable or a git-ignored file (for example a placeholder name like
`STORY_LLM_API_KEY`, read by your script), never in the repository. The pipeline itself uses no such variable.

### C. Write the story days yourself

Run `story_context.py`, write the draft by hand following [story-format.md](story-format.md), and run the validate
command until it passes. The validator gives the same guarantees as for an AI. (The first two episodes of the
example series, its "canon" episodes, were written by hand.)

## Things to change in the repository

| What | Where | Why |
|---|---|---|
| Prompt wording | `scripts/story_task_prompt.md` | Claude app terms (`minimal.`, skills, subagents, Bash and Write tools), `<REPO>`, the slug `vows`, the Python path |
| Scheduling | your scheduler | The Claude app's scheduled task is not in the repository; replace it with yours |
| Report wording | `story_attention()` in `scripts/morning_run.py` | The "needs attention" text asks "is the Claude app open?"; only the wording is Claude-specific |
| Paths | none | `story_context.py` prints absolute paths; `story.py` finds the series under the repository (`AIDIZI_SERIES` and `AIDIZI_CONTROL` move the series and control folders, used by the tests) |
| Validation loop | your script or prompt | Must run `story_validate.py` and react to its exit code |

Nothing else changes: production, upload and the morning report work the same whoever wrote the story.

## Tips

- **Context length.** The context output holds the whole bible, the state, cards, summaries and the format, and a
  day draft is long (three episodes of 18 to 20 beats, each line in every language). The Claude runs used 117k to
  154k tokens for two drafts including retries. Use a model with a long context window (100k tokens or more is a
  safe target) and a large output limit.
- **JSON reliability.** Ask for JSON only, and use the API's JSON or structured-output mode if it has one. Most
  failures in practice are rule failures (length window, a capitalised word that is not a listed name, a character
  in the wrong room), which the validator reports precisely, so passing its error lines back works well.
- **Quality.** The validator checks consistency, not whether the story is good. A weaker model will pass the checks
  with flatter dialogue. Read a few days before you let it run alone.
- **Cost.** With a pay-per-token API, about 100k to 150k input and output tokens per day is the order of magnitude
  to price (one run a day, two drafts at most). A local model costs only electricity but needs VRAM while it runs;
  schedule it so it does not overlap the morning run on the same GPU.
- **Languages.** Lines in every series language are written by the AI, not translated by code. Pick a model that
  writes all of your languages well.
