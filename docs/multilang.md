# Several languages per episode (Stage 5)

One episode is made once in pictures and once per language in sound, captions and video. The series lists its
languages in order (`series.json` `languages`, first = the main language). `language` (single) is gone.

## What is shared and what is per language

Shared by all languages of an episode (as today): `stills/`, `clips/`, `candidates/`, `music.flac` + `music.json`,
`sheets/`, the series' `refs/`.

Per language, under `runs/<slug>/<ep>/<lang>/`:
- `tts/` (line takes and their records), `voice.wav`, `timings.json`
- `timeline.json`
- `render/` (`base.mp4` picture track, `subs.ass`, `mix.wav`, `<ep>_<lang>.mp4`)
- `check/` (report and contact sheet)

Per language per voice, under `runs/<slug>/voices/<lang>/` (today `runs/<slug>/voices/`).
Upload records: keyed by episode, language and channel (Stage 6 fills the channel; until then the channel key is
`main` for the first language and the language code otherwise).

Existing English outputs of `vows/s01e01`, `vows/s01e02` move once into `en/` (a move, nothing deleted; a small
`scripts/migrate_lang_dirs.py` that is idempotent and only moves). The English voices move into `voices/en/`.

## Text in the episode file

A beat's `text` is the main language. Other languages: `text_i18n: {"tr": "..."}` (story_validate already writes this).
Episode-level: `title` / `next_title` stay the main language; add `title_i18n` and `next_title_i18n` (validator writes
them from the cards' title objects; the season's last episode gets `""`). YouTube texts: `youtube_i18n` (already).
Series-level: `series_i18n` (series title per language, e.g. `{"tr": "Yeminler ve Yalanlar"}`), and per voice
`ref_text_i18n` (the reference sentence in each language).
Helper `common.text_for(ep, beat, lang)` and `common.field_for(ep, key, lang)` return the main value for the first
language and the `_i18n` value otherwise, and raise a clear error naming the episode, beat and language when missing.

## Language profile (one table, `scripts/languages.py`)

Per language code: whisper code; `upper(text)` (Turkish: i→İ, ı→I before upper; English: str.upper); word
normalisation for the speech check (keep the language's letters: Turkish keeps ç ğ ı ö ş ü, maps İ→i and I→ı before
lowercasing; English as today, a-z with digits spelled by inflect); caption font (Segoe UI Black for both; check that
the font has every letter of the language: Turkish ÇĞİÖŞÜçğıöşü); right-to-left flag (False for both; an Arabic entry
would wrap caption lines in U+202B…U+202C and use Segoe UI Bold, no upper case; not added now); speaking-rate window
for the take check (English as today; Turkish starts with the same window and is tuned from the 20-line measurement);
labels: episode tag (`EPISODE` / `BÖLÜM`), end card (`NEXT EPISODE` / `SONRAKİ BÖLÜM`), cover texts; upload title
pattern (as today for English; Turkish `<series_tr> | Bölüm <n>: <title>` with the same 100-character cut).

## Stages

- **speech** (`stage_tts.py`): for each language of the episode (option `--langs en,tr` to restrict): reference clip
  per voice per language. The first language's reference is designed from the description as today. Another
  language's reference is made by cloning the first language's reference clip to speak `ref_text_i18n[lang]`, so the
  voice stays the same person. Then every line in that language. The recogniser runs with the language's whisper code
  and the language's normalisation. Outputs per language as above.
- **timeline**: per language, from that language's takes. The 175 s limit and the fit (pauses, then ≤ 8 % speed-up) are
  per language. Shot choice may differ between languages.
- **stills**: the union of shots used by any language's timeline.
- **clips**: a clip is made for the longest need across the languages; the clip record keeps `frames`; if a language
  later needs more frames than the record has, the clip is made again. Each language cuts what it needs.
- **music**: sized to the longest timeline of the episode; each language's mix fades it at its own end.
- **render**: per language: picture track (`base.mp4`) from that language's timeline, captions with the language's
  `upper` and labels, mix, final `<ep>_<lang>.mp4`.
- **check**: per language, recogniser in that language, report in `<lang>/check/`. An episode passes only when every
  language passes. `night_run.check_passed` follows that.
- **upload**: picks `<lang>/render/<ep>_<lang>.mp4`; `defaultLanguage` / `defaultAudioLanguage` = the language; title,
  description from the language's texts. Only the first language is uploaded until Stage 6 adds channels (a language
  without a channel is skipped with a log line, never an error).

## Must hold

- English output unchanged: rebuilding `vows/s01e01` and `s01e02` after the move gives the same durations (±0.05 s) and
  passes the check, with nothing regenerated except render and check (stills, clips, takes stay current).
- The `tiny` fixture gets `languages: ["en", "tr"]` with Turkish texts; tests cover: paths, text_for errors, Turkish
  upper and normalisation (`İstanbul`, `ırmak`, `Işık` etc.), clip frames grow when one language needs more, check
  needs every language, upload skips a language without a channel.
