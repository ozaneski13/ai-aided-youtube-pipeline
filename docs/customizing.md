# Customizing

## A new series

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

Then write the bible and the season frame by hand ([story-format.md](story-format.md) describes every field), write
the first episodes yourself if you want canon episodes, and let the story task write the cards and days. Point the
story task prompt and the morning task at the new slug ([scheduling.md](scheduling.md),
[story-ai.md](story-ai.md)). Several series can share one channel: publish slots are shared across series on the same
channel key.

## Another language

[multilang.md](multilang.md) describes it. In short: add a profile to `scripts/languages.py` (recogniser language,
alphabet, upper/lower case rules, font, the YouTube text templates), add the language to the series' `languages`,
give each voice a `ref_text_i18n` entry and the series a `series_i18n` title, and give it a channel under
`youtube.channels` (or park it under `channels_parked`). Pictures and music are shared, so a language adds only
speech, captions, render and check time. Segoe UI Black covers Latin scripts; another script needs another font.
Check that the speech model and the recogniser support the language well (see [models.md](models.md)).

## Other things you can change

- **Publish times:** `youtube.publish_times_utc` (or `times_utc` per channel) and `publish_delay_days`.
- **Title format and opening hook:** the per-language templates in `scripts/languages.py` (`title`, for example
  `"{hook} | {prefix} Ep. {number}"`). The hook is the episode's YouTube title, at most 40 characters, which the
  story task writes; the validator enforces the length.
- **Quality versus time:** `config/pipeline.json`: still and clip sizes, steps, `wan.max_clips` (clips per episode;
  clips take about 60 % of the machine time), `render.clip_upscale` (`esrgan` or `lanczos`), `visual.rounds`.
  More in [hardware-and-model-choices.md](hardware-and-model-choices.md).
- **Models:** see [hardware-and-model-choices.md](hardware-and-model-choices.md) for what to change per role.
- **The story writer:** see [story-ai.md](story-ai.md).
- **Without uploading:** `morning_run.py <series> --no-upload`, or the `PAUSE_UPLOAD` file.
