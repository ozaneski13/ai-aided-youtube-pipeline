# Story layer: file formats and rules

The story of a series is decided ahead in `series/<slug>/story/` (bible, season frame, weekly cards). Every day one
narrow Claude run (the story task, outside this repo's code) writes one *day* (three episodes) as a draft file.
`scripts/story_validate.py` checks the draft with code only; if it passes, it writes the episode files the pipeline
already reads, updates the story state and leaves a queue file marked ready. No script in this repo calls a language
model.

## Folder `series/<slug>/story/`
| File | Written by | Content |
|---|---|---|
| `bible.md` | hand, season start | world, tone, cast, wardrobe, places, content rules (prose for the writer) |
| `season.json` | hand, season start | frame: see below |
| `cards/week-NN.json` | story task (card mode), checked by code | one card per episode |
| `state.json` | code only | where everyone is, outfit, injury, known secrets, story clock |
| `summaries.jsonl` | code only (from the writer's summaries) | one line per episode: number, day, summary, tags |
| `tricks.json` | code only | cliffhanger types used: a list of `{"episode", "cliff_type"}` |
| `prompt_rules.md` | hand | what works and fails in still and clip prompts |
| `drafts/day-NNN.json` | story task | the day draft (format below) |
| `drafts/cards-week-NN.json` | story task | a week of card drafts |

Queue: `series/<slug>/queue/day-NNN.json` = `{"day": N, "status": "ready", "episodes": ["s01e03", ...], "written": "<iso time>"}`.
Production (later stage) sets `"status": "produced"`. NNN is zero-padded to 3 digits.

## Days and episode numbers
`season.json` gives `first_day_episode` (3 for vows: episodes 1 and 2 are canon, written by hand) and
`episodes_per_day` (3). Day d holds episodes `first_day_episode + 3(d-1)` .. `+2`. Week of day d: `(d-1)//7 + 1`.
Episode id: `<season prefix>e<NN>` with at least two digits (`s01e03`, `s01e100`); `common.list_episodes` must order by
the number, not by name.

## `season.json`
```json
{
  "id_prefix": "s01", "weeks": 8, "first_day_episode": 3, "episodes_per_day": 3,
  "canon_episodes": [1, 2],
  "length_window_seconds": [145, 165], "hard_limit_seconds": 175,
  "max_clips": 8,
  "narrator": "clara",
  "threads": {"A": "one line", "B": "..."},
  "cliff_types": ["reveal", "arrival", "threat", "choice", "discovery", "betrayal", "question", "danger"],
  "turning_points": [{"week": 1, "what": "one line"}],
  "secrets": [{"id": "S01", "question": "...", "answer": "...", "reveal_week": 2}],
  "finale": "one paragraph",
  "start_state": { same shape as state.json }
}
```

## `state.json`
```json
{
  "last_day": 0, "last_episode": 2,
  "clock": {"story_day": 1, "time": "17:40"},
  "characters": {
    "clara": {"where": "corridor", "outfit": "wedding", "injury": null, "knows": ["S01"]}
  }
}
```
`where` is a location id or `"away"`. `outfit` is a key of the character's wardrobe (below).

## Wardrobe in `series.json`
A character id in `characters` is `<cid>` for the default outfit and `<cid>@<outfit>` for the others, each with its
own `noun` and `look`; the reference sheet is made per entry, so every outfit has a sheet. `voices` stays keyed by the
plain `<cid>`. A character's outfits: `wardrobe: {"<cid>": {"<outfit>": "<character entry id>"}}` at the top level of
`series.json`, for example `"clara": {"wedding": "clara", "casual": "clara@casual"}`. Names the writer may use in
spoken text: `names: {"en": [...], "tr": [...]}` in `series.json`. Speaking rate per voice:
`voices.<cid>.words_per_second` (measured).

## Card (one per episode), `cards/week-NN.json` = `{"week": N, "cards": [ ... ]}`
```json
{"episode": 3, "day": 1, "thread": "A",
 "title": {"en": "The Locked Door", "tr": "Kilitli Kapı"},
 "event": "one line: what happens", "hook": "the opening line idea", "cliff": "how it ends",
 "cliff_type": "reveal", "reveals": ["S03"], "turning_point": false}
```
Every card must move the story somewhere new. YouTube does not pay channels whose videos feel interchangeable, for
example when "characters are put in the same situation over and over again with the same outcome". Before writing a
card, compare it with the summaries and earlier cards: no repeat of an earlier episode's situation and outcome (the same
offer, the same confrontation, the same walk-out), even with other words. If a character must face a similar choice
again, something must have changed: the stakes, who knows what, or the result.
Card checks (code): every episode of the week has exactly one card, days and numbers agree; thread exists;
cliff_type is in the list and differs from the previous 6 episodes' types; every revealed secret's `reveal_week` is this
week, and each secret is revealed at most once in the season; every turning point of this week has a card with
`"turning_point": true`; titles non-empty in every language of the series; a card whose `event` and `cliff` share half
or more of their content words with an earlier card's fails as a repeat.

## Day draft, `drafts/day-NNN.json`
The writer writes only what code cannot derive:
```json
{"day": 1, "episodes": [
  {"number": 3,
   "summary": "two or three sentences", "tags": ["birth certificate", "adrian"],
   "cliff_type": "reveal",
   "youtube": {"en": {"line": "one-sentence description hook", "title": "His mother wants my sister's baby"},
               "tr": {"line": "...", "title": "Kayınvalidem kardeşimin bebeğini istiyor"}},
   "opening": {"beat": 18, "from": "start"},
   "clock": {"story_day": 1, "time": "18:05"},
   "cover": {"desc": "Close-up of {vivienne} holding a sealed envelope towards {clara}, both faces tense, lamplight",
             "chars": ["vivienne", "clara"], "loc": "library", "hook": {"en": "Sign or lose him", "tr": "İmzala ya da kaybet"}},
   "state_changes": [{"who": "clara", "where": "library", "outfit": "wedding", "injury": null, "learns": ["S03"]}],
   "beats": [
     {"speaker": "vivienne", "loc": "library", "delivery": "cold and slow, a pause before the name",
      "text": {"en": "Sit down, Clara.", "tr": "Otur, Clara."},
      "shots": [
        {"desc": "{vivienne} stands by the fireplace in {loc}, lips closed.", "chars": ["vivienne"], "plate": true,
         "clip": "She turns her head slowly toward the door. The camera holds still."}
      ]}
   ]}
]}
```
- `shots[].desc` uses `{<cid>}` for a visible character (plain id, never an outfit id) and `{loc}` for the place; every
  placeholder's cid is in `chars`, every cid in `chars` appears as a placeholder. `plate: true` means the location itself
  is visible (its plate image is used). `clip` (optional) marks a motion clip, one sentence.
- `delivery`: how the line is spoken, a short English acting note for the speech model (at most 80 characters, no
  brackets): tone, pace, where to pause. Write one for every beat; the series decides in which languages it is used.
- `cover`: the episode's YouTube cover, the picture people decide on in the feed. `desc` is the single most dramatic
  moment of this episode as one picture, written like a shot (`{<cid>}` placeholders, `chars`, optional `plate`): 1 to
  3 people, close enough that faces read at thumbnail size, strong emotion, nothing calm. `loc` is the place of a beat
  of this episode, and each person on it is in a beat of this episode there. `hook`: 2 to 4 words per language, at most
  24 characters, letters and `. , ? ! ' -` only: the question or shock that makes someone tap ("Whose baby?",
  "She already signed"); never a hook an earlier episode used. The picture should show what the hook says. The cover
  has no text in it; code writes the hook on top.
- `youtube.<lang>.title`: the start of the video's title, the only part the Shorts feed shows (about 40 characters;
  code adds " | Vows & Lies Ep. N"). At most 40 characters, no `| < > #`. A curiosity phrase a stranger understands
  without any earlier episode: who by role (bride, fiancé, sister, his mother, the lawyer) and what is at stake, as
  a statement or a question; never the answer the episode ends on. Not the episode title, not the cover hook word for
  word. Good: "My fiancé held her baby first", "Who leaves lilies where Mom died?". Bad: "The Red Seal" (means nothing
  to a stranger), "Episode 4" (no promise).
- `opening`: the line the video opens on, before the episode runs from its start (ruling 64): `beat` is its number
  in this episode (2 or later; beat 1 plays right after it), `from` is `start` or `end` (which end of the line the
  piece is taken from). Code plays at most 4 seconds of it, whole sentences where they fit, over the cover with the
  hook in large letters. Pick the single line that would make a stranger stay: the turn, the threat, the reveal,
  usually spoken by a character (not the narrator) and late in the episode; with `from` choose the end of the line
  that carries the punch ("...The first arms that ever held Leo were Adrian's." → `end`).
- Cold open: the episode opens on its cover. The first beat is the cover moment: at the cover's `loc`, with every
  person of the cover speaking or in its shots, and its line says what is at stake. If that moment comes later in the
  story, the first beat is a short flash of it (one line), the next beats tell the episode from its start, and the
  moment is played again in its place with other lines, not the same one. Viewers decide in the first two seconds.
- 1 or 2 shots per beat. `state_changes` are applied after the episode, in order; omitted fields stay as they were.
- Places: a beat's `loc` must be where each visible character is in the state, or a `where` given for that character in
  this episode's `state_changes`. A character who moves (to the flat, the cottage...) needs a `state_changes` entry
  with the new `where` in the episode where the move happens.
- Secrets: every secret in this episode's card `reveals` must appear in some character's `learns` in this episode's
  `state_changes`, even if that character already knew it (the line records who learns it on screen).
- Length: aim for the middle of the window: 18 to 20 beats per episode, most lines 14 to 20 words. The estimate is printed
  by the validator; shorter lines are the usual reason for "too short".

## What code fills in (validator, when writing the episode file)
`id`, `number`, `title` and `next_title` (from the cards, in the series' first language; next of the last episode of a
day comes from the next day's first card), beat ids `b01`.., `kind` (`narration` when the speaker is the season's
narrator, else `dialogue`), shot ids `b01a`, `b01b`, `refs` = the chars mapped to outfit entries from the state at the
start of the episode (and `{cid}` → `{cid@outfit}` in the prompt), `move` (clip shots `push_in`; others in turn
`drift`, `push_in`, `hold`), `i2v` = clip sentence, `i2v_rank` = order of the clips in the episode, `text` = the
series' first language text (other languages kept under `text_i18n`), `youtube_i18n` = the youtube lines,
`delivery` as written, `cover` = `{loc, refs, prompt, plate, hook, hook_i18n}` (refs and placeholders mapped to the
outfits at the start of the episode like a shot, the first language's hook in `hook`), `opening` = `{beat: "bNN",
from}`.
No `seed` (default seeds), no `tts_text`, no `pad_after`.

## Validator checks on a day draft (`scripts/story_validate.py <slug> --day N [--dry-run]`)
1. Schema: the keys above, right types; exactly `episodes_per_day` episodes with the day's numbers in order.
2. Languages: every `text`, `youtube` entry has every language of the series (`languages` in `series.json`, default
   `[language]`).
3. Speaker in `voices`; chars in `characters` (plain ids); loc in `locations`; outfits in the wardrobe.
4. Spoken text, each language: only letters (any script), spaces, apostrophes, hyphens, `. , ? ! ; :` and quotes;
   no digits, no symbols; not starting with `(`; every capitalised word that is not sentence-initial is in `names` for
   that language (English also allows `I`, `I'm`, `I'll`, `I've`, `I'd`).
5. Length estimate per episode (first language): sum over beats of words / speaker's `words_per_second`, plus
   0.45 + 0.57 × beats + end card seconds. Fail outside `length_window_seconds`; the estimate is printed.
6. Clips: at most `max_clips` per episode.
6b. Cover: keys and types; location exists and a beat of the episode is there; 1 to 3 people, each in a beat there;
   placeholders match chars; hook in every language, 2 to 4 words, at most 24 characters, letters and `. , ? ! ' -`;
   a hook used by an earlier episode (episode files, or earlier in the draft) fails; the first beat is at the
   cover's place with every person of the cover in it (cold open).
6c. Title and opening: `youtube.<lang>` holds `line` and `title`, the title at most 40 characters without `| < > #`;
   `opening.beat` is 2 to the number of beats, `opening.from` (optional, default `start`) is `start` or `end`.
7. Story consistency against `state.json` (and earlier episodes of the same draft):
   - a speaker or visible character must be at the beat's location, unless a state change in an earlier episode of
     the draft or the same episode's beat moved them (a character's `where` is updated by `state_changes` only; a beat
     at a new place by a character who is not there fails unless the episode's state_changes move them there);
     simple rule used: for each episode, allowed places of a character = {state where} ∪ {where in that episode's
     state_changes};
   - clock never goes back (story_day, time);
   - outfit or injury of a visible character changes only through `state_changes`;
   - `learns` and card `reveals` only for secrets whose `reveal_week` ≤ this week; an episode whose card reveals a
     secret must have someone learn it;
   - cliff_type equals the card's.
8. The draft's episodes match the cards of that day (numbers).

On pass (not dry run): write `series/<slug>/episodes/<id>/episode.json` for the three episodes, apply state changes to
`state.json` (`last_day`, `last_episode`, `clock`), append to `summaries.jsonl`, add to `tricks.json`, write the queue
file. Refuse if the day is not `last_day + 1` or an episode file already exists. On fail: exit 1, print one line per
error (`ep 3 beat 4: speaker nora is in terrace, beat is in library`), change nothing.

## `scripts/story_context.py <slug> [--target-ready 3] [--max-days 2]`
Prints (stdout, UTF-8) everything the writer needs for the next run, or the single line `NOTHING TO WRITE`.
Ready days = queue files with status ready. If ready < target, the days to write are `last_day+1` .. (at most
`max-days` of them). If the cards of those days do not exist, or fewer than 3 days of cards remain beyond them, the
output asks for card mode first (next 7 days = the next week's cards). Output sections: task line (which day or
week, which draft file to write, the validate command), series languages and names, bible (whole file), season frame
(threads, this and next week's turning points, secrets with reveal_week ≤ week+1, finale), state, cards of the days to
write (+ the next day's first card for continuity), last 3 summaries and older summaries sharing a tag with the cards,
cliff types of the last 6 episodes, prompt rules, wardrobe and locations (ids and nouns), the draft format (this file's
"Day draft" section). With `PAUSE_ALL` in `control/` at the repo root: prints `PAUSED` and exits 0.
