# How it works

## What it is

Every morning, without anyone touching the PC:

1. A short AI writing run (in this project: a scheduled task in the Claude desktop app, see [story-ai.md](story-ai.md))
   writes the next *story day*: three episodes of dialogue, shot lists and YouTube texts, following a season plan
   that was written in advance.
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

The example series in this repository is a soap-opera drama called **Vows & Lies** (`series/vows`). Drama is only
the genre of that example: the pipeline itself knows nothing about the story it is telling.

## The daily flow

```mermaid
flowchart TD
    A["06:00 Story task (Claude app in this project)<br/>writes the next story day as a draft"] --> B["story_validate.py<br/>checks the draft, writes episode files<br/>and a 'ready' queue entry"]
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

## The stages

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

Which model each stage uses: [models.md](models.md).

## The story layer: story is planned, dialogue is daily

The story is decided ahead of time and written in small daily steps. Everything lives in `series/<slug>/story/`
(full format in [story-format.md](story-format.md)):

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

The pipeline's own code never calls a language model API. The only LLM in the loop is the story task, which in this
project ran in the Claude desktop app with the fixed prompt in `scripts/story_task_prompt.md`. Any other AI, or a
human, can take that role: [story-ai.md](story-ai.md).
