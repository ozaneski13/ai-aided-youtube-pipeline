"""Story layer: check a day draft (three episodes) or a week of card drafts with code only and, if it passes, write
what the pipeline reads. Rules and file formats: docs/story-format.md. No language model, no network.

Usage: python scripts/story_validate.py <series> --day N [--dry-run]
       python scripts/story_validate.py <series> --cards-week N [--dry-run]

--day N: reads series/<series>/story/drafts/day-NNN.json; on pass writes episodes/<id>/episode.json for the day's
episodes, updates story/state.json, summaries.jsonl, tricks.json and leaves queue/day-NNN.json marked ready.
--cards-week N: reads story/drafts/cards-week-NN.json; on pass writes story/cards/week-NN.json.
On failure: exit 1, one line per error, nothing written. --dry-run checks and writes nothing.
"""
import argparse
import copy
import json
import re
import sys
from datetime import datetime

import story
from common import load_series, log, read_json, series_root, setup_env, write_json

DRAFT_KEYS = {"day": int, "episodes": list}
EPISODE_KEYS = {"number": int, "summary": str, "tags": list, "cliff_type": str, "youtube": dict, "clock": dict,
                "state_changes": list, "beats": list, "cover": dict, "opening": dict}
OPENING_KEYS, OPENING_OPTIONAL, OPENING_SIDES = {"beat": int}, {"from": str}, ("start", "end")
TITLE_CHARS, TITLE_FORBIDDEN = 40, set("|<>#")
BEAT_KEYS, BEAT_OPTIONAL = {"speaker": str, "loc": str, "text": dict, "shots": list}, {"delivery": str}
SHOT_KEYS, SHOT_OPTIONAL = {"desc": str, "chars": list}, {"plate": bool, "clip": str}
CHANGE_KEYS, CHANGE_OPTIONAL = {"who": str}, {"where": str, "outfit": str, "injury": (str, type(None)), "learns": list}
CLOCK_KEYS = {"story_day": int, "time": str}
COVER_KEYS, COVER_OPTIONAL = {"desc": str, "chars": list, "loc": str, "hook": dict}, {"plate": bool}
HOOK_WORDS, HOOK_CHARS, COVER_PEOPLE = (2, 4), 24, (1, 3)
HOOK_PUNCTUATION = set(" '’-.,?!")
STOP_WORDS = {"that", "this", "with", "from", "into", "they", "them", "their", "there", "then", "than", "what", "when",
              "where", "which", "while", "have", "will", "would", "about", "after", "before", "only", "even", "just",
              "does", "says", "said", "tells", "asks", "still", "again", "back", "over", "under", "your", "were"}
SAME_EVENT = 0.5
CARD_KEYS = {"episode": int, "day": int, "thread": str, "title": dict, "event": str, "hook": str, "cliff": str,
             "cliff_type": str, "reveals": list, "turning_point": bool}
ONLY_BY_STATE_CHANGE = {"outfit": "outfits", "injury": "injuries", "where": "places"}
MOVES = ["drift", "push_in", "hold"]
PUNCTUATION = set(" '’-.,?!;:\"“”‘«»„")
OPEN_QUOTES = "\"“‘«„'"
CLOSE_QUOTES = "\"”’»'"
WORD_EDGE = "'’-.,?!;:\"“”‘«»„"
ENGLISH_I = {"I", "I'm", "I'll", "I've", "I'd"}
PLACEHOLDER = re.compile(r"\{([^{}]+)\}")
TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def has_type(value, kind):
    if kind is int:
        return type(value) is int
    return isinstance(value, kind)


def key_errors(label, obj, required, optional=None, by_state_change=False):
    """Missing, mistyped and unknown keys of one object of the draft."""
    if not isinstance(obj, dict):
        return ["%s: not an object" % label]
    optional, errors = optional or {}, []
    for key, kind in list(required.items()) + list(optional.items()):
        if key not in obj:
            if key in required:
                errors.append("%s: missing key %s" % (label, key))
        elif not has_type(obj[key], kind):
            errors.append("%s: %s has the wrong type" % (label, key))
    for key in obj:
        if key not in required and key not in optional:
            hint = ONLY_BY_STATE_CHANGE.get(key) if by_state_change else None
            errors.append("%s: unknown key %s%s" % (label, key, " (%s change only through state_changes)" % hint
                                                    if hint else ""))
    return errors


def list_of_str(label, key, value):
    return [] if all(isinstance(v, str) for v in value) else ["%s: %s must hold strings" % (label, key)]


def schema_errors(season, day, draft):
    """Check 1: keys and types; exactly the day's episode numbers in order; 1 or 2 shots per beat."""
    errors = key_errors("draft", draft, DRAFT_KEYS)
    if errors:
        return errors
    if draft["day"] != day:
        errors.append("draft: day is %s, expected %d" % (draft["day"], day))
    for i, ep in enumerate(draft["episodes"]):
        label = "ep %s" % (ep.get("number") if isinstance(ep, dict) else i + 1)
        ep_errors = key_errors(label, ep, EPISODE_KEYS, by_state_change=True)
        errors += ep_errors
        if ep_errors:
            continue
        errors += list_of_str(label, "tags", ep["tags"])
        errors += key_errors(label + " clock", ep["clock"], CLOCK_KEYS)
        if isinstance(ep["clock"].get("time"), str) and not TIME.match(ep["clock"]["time"]):
            errors.append("%s clock: time %s is not HH:MM" % (label, ep["clock"]["time"]))
        for lang, entry in ep["youtube"].items():
            if not (isinstance(entry, dict) and set(entry) == {"line", "title"}
                    and all(isinstance(v, str) for v in entry.values())):
                errors.append("%s: youtube %s must be {\"line\": text, \"title\": text}" % (label, lang))
            elif len(entry["title"]) > TITLE_CHARS or set(entry["title"]) & TITLE_FORBIDDEN:
                errors.append("%s: youtube %s title must be at most %d characters, without | < > #"
                              % (label, lang, TITLE_CHARS))
        for k, change in enumerate(ep["state_changes"], 1):
            errors += key_errors("%s state change %d" % (label, k), change, CHANGE_KEYS, CHANGE_OPTIONAL)
            if isinstance(change, dict) and isinstance(change.get("learns"), list):
                errors += list_of_str("%s state change %d" % (label, k), "learns", change["learns"])
        cover_errors = key_errors(label + " cover", ep["cover"], COVER_KEYS, COVER_OPTIONAL)
        errors += cover_errors or list_of_str(label + " cover", "chars", ep["cover"]["chars"])
        if not ep["beats"]:
            errors.append("%s: no beats" % label)
        for b, beat in enumerate(ep["beats"], 1):
            errors += beat_schema_errors("%s beat %d" % (label, b), beat)
        errors += opening_errors(label, ep)
    if errors:
        return errors
    numbers, expected = [ep["number"] for ep in draft["episodes"]], story.day_numbers(season, day)
    if numbers != expected:
        errors.append("draft: episodes %s, day %d holds episodes %s" % (numbers, day, expected))
    return errors


def opening_errors(label, ep):
    """The line the video opens on (ruling 64): a beat after the first (the episode itself starts with the first), and
    from its start or up to its end."""
    errors = key_errors(label + " opening", ep["opening"], OPENING_KEYS, OPENING_OPTIONAL)
    if errors:
        return errors
    beat, side = ep["opening"]["beat"], ep["opening"].get("from", "start")
    if not 2 <= beat <= len(ep["beats"]):
        errors.append("%s opening: beat %d is not a beat after the first (2 to %d)" % (label, beat, len(ep["beats"])))
    if side not in OPENING_SIDES:
        errors.append("%s opening: from must be start or end" % label)
    return errors


def beat_schema_errors(label, beat):
    errors = key_errors(label, beat, BEAT_KEYS, BEAT_OPTIONAL, by_state_change=True)
    if errors:
        return errors
    note = beat.get("delivery", "")
    if len(note) > 80 or set(note) & set("()[]"):
        errors.append("%s: delivery must be a short note (at most 80 characters, no brackets)" % label)
    if not all(isinstance(v, str) for v in beat["text"].values()):
        errors.append("%s: text values must be strings" % label)
    if not 1 <= len(beat["shots"]) <= 2:
        errors.append("%s: %d shots, a beat has 1 or 2" % (label, len(beat["shots"])))
    for s, shot in enumerate(beat["shots"], 1):
        shot_label = "%s shot %d" % (label, s)
        shot_errors = key_errors(shot_label, shot, SHOT_KEYS, SHOT_OPTIONAL, by_state_change=True)
        errors += shot_errors or list_of_str(shot_label, "chars", shot["chars"])
    return errors


def language_errors(series, ep):
    """Check 2: every text and youtube entry in every language of the series."""
    label, errors = "ep %d" % ep["number"], []
    for lang in story.languages(series):
        if not (ep["youtube"].get(lang, {}).get("line", "").strip() and ep["youtube"].get(lang, {}).get("title", "").strip()):
            errors.append("%s: youtube has no %s" % (label, lang))
        for b, beat in enumerate(ep["beats"], 1):
            if not beat["text"].get(lang, "").strip():
                errors.append("%s beat %d: text has no %s" % (label, b, lang))
        if not (isinstance(ep["cover"]["hook"].get(lang), str) and ep["cover"]["hook"][lang].strip()):
            errors.append("%s cover: hook has no %s" % (label, lang))
    return errors


def norm_hook(text):
    return " ".join(text.lower().replace("’", "'").strip(" .,?!").split())


def cover_errors(series, ep, earlier_hooks=None):
    """The episode's cover: one moment of this episode (its place is a beat's place and every person on it is in a
    beat there), 1-3 people, placeholders as in a shot, and a short hook in every language that no earlier episode
    used. Cold open: the first beat is that moment, at the cover's place with its people."""
    label, cover, errors = "ep %d cover" % ep["number"], ep["cover"], []
    if cover["loc"] not in series["locations"]:
        errors.append("%s: location %s is not in locations" % (label, cover["loc"]))
    errors += shot_reference_errors(series, {"characters": {}}, label, cover)
    low, high = COVER_PEOPLE
    if not low <= len(cover["chars"]) <= high:
        errors.append("%s: %d people, a cover shows %d to %d" % (label, len(cover["chars"]), low, high))
    beats_here = [b for b in ep["beats"] if b["loc"] == cover["loc"]]
    if not beats_here:
        errors.append("%s: no beat of this episode is in %s" % (label, cover["loc"]))
    for cid in cover["chars"]:
        if beats_here and not any(cid == b["speaker"] or cid in s["chars"] for b in beats_here for s in b["shots"]):
            errors.append("%s: %s is in no beat of this episode in %s" % (label, cid, cover["loc"]))
    first = ep["beats"][0] if ep["beats"] else None
    if first and first["loc"] != cover["loc"]:
        errors.append("%s: the first beat must be the cover moment (cold open), but it is in %s, not %s"
                      % (label, first["loc"], cover["loc"]))
    elif first:
        missing = [cid for cid in cover["chars"]
                   if cid != first["speaker"] and not any(cid in s["chars"] for s in first["shots"])]
        if missing:
            errors.append("%s: the first beat must be the cover moment (cold open), but %s is not in it"
                          % (label, ", ".join(missing)))
    for lang, hook in sorted(cover["hook"].items()):
        if not isinstance(hook, str):
            errors.append("%s: hook %s must be text" % (label, lang))
            continue
        words = hook.split()
        if not HOOK_WORDS[0] <= len(words) <= HOOK_WORDS[1] or len(hook) > HOOK_CHARS:
            errors.append("%s: hook %s must be %d to %d words and at most %d characters"
                          % (label, lang, HOOK_WORDS[0], HOOK_WORDS[1], HOOK_CHARS))
        if any(not c.isalpha() and c not in HOOK_PUNCTUATION for c in hook):
            errors.append("%s: hook %s may hold only letters, spaces and . , ? ! ' -" % (label, lang))
        if norm_hook(hook) in (earlier_hooks or {}).get(lang, ()):
            errors.append("%s: hook %s repeats an earlier episode's hook" % (label, lang))
    return errors


def reference_errors(series, season, state, ep):
    """Check 3: speakers have voices, characters, places, outfits and secrets exist; placeholders match chars."""
    label, errors = "ep %d" % ep["number"], []
    secrets = {s["id"] for s in season["secrets"]}
    for b, beat in enumerate(ep["beats"], 1):
        where = "%s beat %d" % (label, b)
        voice = series["voices"].get(beat["speaker"])
        if voice is None:
            errors.append("%s: speaker %s has no voice" % (where, beat["speaker"]))
        elif not voice.get("words_per_second"):
            errors.append("%s: voice %s has no words_per_second" % (where, beat["speaker"]))
        if beat["loc"] not in series["locations"]:
            errors.append("%s: location %s is not in locations" % (where, beat["loc"]))
        for s, shot in enumerate(beat["shots"], 1):
            errors += shot_reference_errors(series, state, "%s shot %d" % (where, s), shot)
    for k, change in enumerate(ep["state_changes"], 1):
        where, who = "%s state change %d" % (label, k), change["who"]
        if who not in series["characters"] or "@" in who:
            errors.append("%s: %s is not a character" % (where, who))
        if "where" in change and change["where"] != "away" and change["where"] not in series["locations"]:
            errors.append("%s: location %s is not in locations" % (where, change["where"]))
        if "outfit" in change and change["outfit"] not in series.get("wardrobe", {}).get(who, {}):
            errors.append("%s: outfit %s is not in %s's wardrobe" % (where, change["outfit"], who))
        for secret in change.get("learns", []):
            if secret not in secrets:
                errors.append("%s: unknown secret %s" % (where, secret))
    return errors


def shot_reference_errors(series, state, label, shot):
    errors = []
    for cid in shot["chars"]:
        if "@" in cid and cid in series["characters"]:
            plain = cid.split("@")[0]
            outfit = state["characters"].get(plain, {}).get("outfit")
            errors.append("%s: %s is an outfit entry; %s wears %s here (outfits change only through state_changes)"
                          % (label, cid, plain, outfit))
        elif cid not in series["characters"] or "@" in cid:
            errors.append("%s: character %s is not in characters" % (label, cid))
    used = set(PLACEHOLDER.findall(shot["desc"])) - {"loc"}
    for cid in sorted(used - set(shot["chars"])):
        errors.append("%s: placeholder {%s} is not in chars" % (label, cid))
    for cid in sorted(set(shot["chars"]) - used):
        errors.append("%s: %s is in chars but not in desc" % (label, cid))
    return errors


def spoken_text_errors(label, text, lang, names):
    """Check 4: letters, spaces and plain punctuation only; capitalised words inside a sentence must be names."""
    errors = []
    digit = next((c for c in text if c.isdigit()), None)
    symbol = next((c for c in text if not c.isdigit() and not c.isalpha() and c not in PUNCTUATION), None)
    if digit:
        errors.append("%s: digit '%s' in spoken text" % (label, digit))
    if symbol:
        errors.append("%s: symbol '%s' in spoken text" % (label, symbol))
    if text.lstrip().startswith("("):
        errors.append("%s: spoken text starts with (" % label)
    allowed = {part for name in names.get(lang, []) for part in name.split()}
    sentence_start = True
    for word in text.split():
        core = word.strip(WORD_EDGE).replace("’", "'")
        if core and core[0].isupper() and not sentence_start and word[0] not in OPEN_QUOTES:
            if not (core in allowed or core.split("'")[0] in allowed or (lang == "en" and core in ENGLISH_I)):
                errors.append("%s: %s is capitalised but not in names" % (label, core))
        sentence_start = word.rstrip(CLOSE_QUOTES).endswith((".", "?", "!"))
    return errors


def text_errors(series, ep):
    errors, names = [], series.get("names", {})
    for b, beat in enumerate(ep["beats"], 1):
        for lang in story.languages(series):
            if beat["text"].get(lang, "").strip():
                errors += spoken_text_errors("ep %d beat %d %s" % (ep["number"], b, lang), beat["text"][lang], lang,
                                             names)
    return errors


def clock_key(clock):
    return clock["story_day"], clock["time"]


def consistency_errors(season, state, card, week, ep):
    """Check 7 against the state at the start of the episode: places, clock, secrets, cliff type."""
    label, errors, chars = "ep %d" % ep["number"], [], state["characters"]
    moves = {}
    for change in ep["state_changes"]:
        if "where" in change:
            moves.setdefault(change["who"], set()).add(change["where"])

    def place_error(cid, loc):
        here = chars[cid].get("where")
        return None if loc == here or loc in moves.get(cid, ()) else here

    for b, beat in enumerate(ep["beats"], 1):
        speaker = beat["speaker"]
        checked = set()
        if speaker != season["narrator"] and speaker in chars:
            checked.add(speaker)
            here = place_error(speaker, beat["loc"])
            if here is not None:
                errors.append("%s beat %d: speaker %s is in %s, beat is in %s" % (label, b, speaker, here, beat["loc"]))
        for s, shot in enumerate(beat["shots"], 1):
            for cid in (c.split("@")[0] for c in shot["chars"]):
                if cid in checked:
                    continue
                checked.add(cid)
                if cid not in chars:
                    errors.append("%s beat %d shot %d: %s has no entry in state.json" % (label, b, s, cid))
                    continue
                here = place_error(cid, beat["loc"])
                if here is not None:
                    errors.append("%s beat %d shot %d: %s is in %s, shot is in %s" % (label, b, s, cid, here,
                                                                                     beat["loc"]))
    if clock_key(ep["clock"]) < clock_key(state["clock"]):
        errors.append("%s: clock goes back (day %d %s after day %d %s)" % (
            label, ep["clock"]["story_day"], ep["clock"]["time"], state["clock"]["story_day"], state["clock"]["time"]))
    reveal_week = {s["id"]: s["reveal_week"] for s in season["secrets"]}
    learned = set()
    for change in ep["state_changes"]:
        for secret in change.get("learns", []):
            learned.add(secret)
            if reveal_week.get(secret, 0) > week:
                errors.append("%s: %s learns %s, revealed in week %d (this is week %d)"
                              % (label, change["who"], secret, reveal_week[secret], week))
    if card is not None:
        for secret in card.get("reveals", []):
            if reveal_week.get(secret, 0) > week:
                errors.append("%s: the card reveals %s, revealed in week %d (this is week %d)"
                              % (label, secret, reveal_week[secret], week))
            if secret not in learned:
                errors.append("%s: the card reveals %s but nobody learns it" % (label, secret))
        if ep["cliff_type"] != card["cliff_type"]:
            errors.append("%s: cliff_type %s, the card says %s" % (label, ep["cliff_type"], card["cliff_type"]))
    return errors


def card_errors(season, cards, lang, day, ep):
    """Check 8: the episode has a card of this day, and the next episode has a card for next_title."""
    n, errors = ep["number"], []
    card = cards.get(n)
    if card is None:
        errors.append("ep %d: no card" % n)
    elif card["day"] != day:
        errors.append("ep %d: the card puts it on day %d" % (n, card["day"]))
    last = n == story.day_numbers(season, story.season_days(season))[-1]
    if not last and n + 1 not in cards:
        errors.append("ep %d: no card for episode %d (next_title)" % (n, n + 1))
    for c in (cards.get(n), cards.get(n + 1)):
        if c is not None and not c["title"].get(lang):
            errors.append("ep %d: the card of episode %d has no %s title" % (n, c["episode"], lang))
    return errors


def apply_changes(state, ep):
    for change in ep["state_changes"]:
        entry = state["characters"].setdefault(change["who"], {"where": "away", "outfit": None, "injury": None,
                                                               "knows": []})
        for key in ("where", "outfit", "injury"):
            if key in change:
                entry[key] = change[key]
        entry.setdefault("knows", [])
        entry["knows"] += [s for s in change.get("learns", []) if s not in entry["knows"]]
    state["clock"] = dict(ep["clock"])


def check_day(series, season, state, cards, day, draft, earlier_hooks=None):
    """All checks of a day draft; returns (errors, estimate lines). earlier_hooks: {lang: normalised cover hooks of
    the episodes already written}."""
    errors = schema_errors(season, day, draft)
    if errors:
        return errors, []
    hooks = {k: set(v) for k, v in (earlier_hooks or {}).items()}
    running, week, lang = copy.deepcopy(state), story.week_of_day(day), story.languages(series)[0]
    low, high = season["length_window_seconds"]
    estimates = []
    for ep in draft["episodes"]:
        errors += card_errors(season, cards, lang, day, ep)
        errors += language_errors(series, ep)
        ref_errors = reference_errors(series, season, running, ep)
        errors += ref_errors + text_errors(series, ep) + cover_errors(series, ep, hooks)
        for lang, hook in ep["cover"]["hook"].items():
            if isinstance(hook, str):
                hooks.setdefault(lang, set()).add(norm_hook(hook))
        if all(series["voices"].get(b["speaker"], {}).get("words_per_second") and b["text"].get(lang, "").strip()
               for b in ep["beats"]):
            seconds = story.estimate_seconds(series, ep)
            estimates.append("ep %d: length estimate %.1f s (window %g-%g s)" % (ep["number"], seconds, low, high))
            if not low <= seconds <= high:
                errors.append("ep %d: length estimate %.1f s outside the window %g-%g s" % (ep["number"], seconds,
                                                                                          low, high))
        clips = sum(1 for beat in ep["beats"] for shot in beat["shots"] if "clip" in shot)
        if clips > season["max_clips"]:
            errors.append("ep %d: %d clips, at most %d" % (ep["number"], clips, season["max_clips"]))
        if not ref_errors:
            errors += consistency_errors(season, running, cards.get(ep["number"]), week, ep)
        apply_changes(running, ep)
    return errors, estimates


def build_episode(series, season, state, cards, ep):
    """The episode file the pipeline reads, from a checked draft episode and the state at its start."""
    langs, n = story.languages(series), ep["number"]
    lang = langs[0]
    entry = {cid: story.outfit_entry(series, cid, state["characters"].get(cid, {}).get("outfit"))
             for cid in series.get("wardrobe", {})}
    beats, still_moves, clip_rank = [], 0, 0
    for b, beat in enumerate(ep["beats"], 1):
        shots = []
        for s, shot in enumerate(beat["shots"]):
            refs = [entry.get(cid, cid) for cid in shot["chars"]]
            prompt = PLACEHOLDER.sub(lambda m: "{%s}" % entry.get(m.group(1), m.group(1)), shot["desc"])
            out = {"id": "b%02d%s" % (b, "ab"[s]), "refs": refs}
            if shot.get("plate"):
                out["plate"] = True
            if "clip" in shot:
                clip_rank += 1
                out.update(move="push_in", prompt=prompt, i2v=shot["clip"], i2v_rank=clip_rank)
            else:
                out.update(move=MOVES[still_moves % len(MOVES)], prompt=prompt)
                still_moves += 1
            shots.append(out)
        beats.append({"id": "b%02d" % b, "speaker": beat["speaker"],
                      "kind": "narration" if beat["speaker"] == season["narrator"] else "dialogue",
                      "loc": beat["loc"], "text": beat["text"][lang],
                      "text_i18n": {k: beat["text"][k] for k in langs[1:]}, "shots": shots})
        if beat.get("delivery"):
            beats[-1]["delivery"] = beat["delivery"]
    c = ep["cover"]
    cover = {"loc": c["loc"], "refs": [entry.get(cid, cid) for cid in c["chars"]],
             "prompt": PLACEHOLDER.sub(lambda m: "{%s}" % entry.get(m.group(1), m.group(1)), c["desc"]),
             "hook": c["hook"][lang], "hook_i18n": {k: c["hook"][k] for k in langs[1:]}}
    if c.get("plate"):
        cover["plate"] = True
    nxt = cards.get(n + 1)
    return {"id": story.episode_id(season, n), "number": n, "title": cards[n]["title"][lang],
            "next_title": nxt["title"][lang] if nxt else "",
            "title_i18n": {k: cards[n]["title"][k] for k in langs[1:]},
            "next_title_i18n": {k: nxt["title"][k] if nxt else "" for k in langs[1:]},
            "youtube_i18n": ep["youtube"], "cover": cover,
            "opening": {"beat": "b%02d" % ep["opening"]["beat"], "from": ep["opening"].get("from", "start")},
            "beats": beats}


def written_hooks(slug, first_lang):
    """{lang: normalised cover hooks} of the series' episode files."""
    hooks = {}
    for path in (series_root() / slug / "episodes").glob("*/episode.json"):
        cover = read_json(path).get("cover")
        if not cover:
            continue
        for lang, hook in ({first_lang: cover["hook"]} | cover.get("hook_i18n", {})).items():
            hooks.setdefault(lang, set()).add(norm_hook(hook))
    return hooks


def write_day(slug, series, season, state, cards, day, draft):
    running, ids = copy.deepcopy(state), []
    for ep in draft["episodes"]:
        episode = build_episode(series, season, running, cards, ep)
        folder = series_root() / slug / "episodes" / episode["id"]
        folder.mkdir(parents=True, exist_ok=True)
        write_json(folder / "episode.json", episode)
        ids.append(episode["id"])
        apply_changes(running, ep)
    with story.story_dir(slug, "summaries.jsonl").open("a", encoding="utf-8", newline="\n") as f:
        for ep in draft["episodes"]:
            f.write(json.dumps({"number": ep["number"], "day": day, "summary": ep["summary"], "tags": ep["tags"]},
                               ensure_ascii=False) + "\n")
    tricks = story.load_tricks(slug) + [{"episode": ep["number"], "cliff_type": ep["cliff_type"]}
                                        for ep in draft["episodes"]]
    write_json(story.story_dir(slug, "tricks.json"), tricks)
    running.update(last_day=day, last_episode=draft["episodes"][-1]["number"])
    write_json(story.story_dir(slug, "state.json"), running)
    story.queue_dir(slug).mkdir(parents=True, exist_ok=True)
    write_json(story.queue_dir(slug) / ("day-%03d.json" % day),
               {"day": day, "status": "ready", "episodes": ids, "written": datetime.now().isoformat(timespec="seconds")})
    log("day %d written: %s; queue/day-%03d.json ready" % (day, ", ".join(ids), day))


def refusals(slug, season, state, day):
    if day != state["last_day"] + 1:
        return ["day %d: the next day to write is %d" % (day, state["last_day"] + 1)]
    if day > story.season_days(season):
        return ["day %d: the season has %d days" % (day, story.season_days(season))]
    errors = []
    for n in story.day_numbers(season, day):
        ep_id = story.episode_id(season, n)
        if (series_root() / slug / "episodes" / ep_id / "episode.json").exists():
            errors.append("%s already has an episode file" % ep_id)
    return errors


def validate_day(slug, day, dry_run):
    series, season = load_series(slug), story.load_season(slug)
    state = story.load_state(slug, season)
    errors = refusals(slug, season, state, day)
    if errors:
        return fail(errors)
    path = story.story_dir(slug, "drafts", "day-%03d.json" % day)
    draft = read_json(path)
    if draft is None:
        return fail(["no draft: %s" % path])
    cards = story.load_cards(slug)
    errors, estimates = check_day(series, season, state, cards, day, draft, written_hooks(slug, story.languages(series)[0]))
    for line in estimates:
        print(line)
    if errors:
        return fail(errors)
    if dry_run:
        print("day %d passes (dry run, nothing written)" % day)
        return 0
    write_day(slug, series, season, state, cards, day, draft)
    return 0


def check_cards(series, season, written, tricks, week, doc):
    """Card checks of one week; written: the season's cards of the other weeks by episode number."""
    errors = key_errors("cards", doc, {"week": int, "cards": list})
    if errors:
        return errors
    if doc["week"] != week:
        errors.append("cards: week is %s, expected %d" % (doc["week"], week))
    for card in doc["cards"]:
        errors += key_errors("ep %s" % (card.get("episode") if isinstance(card, dict) else "?"), card, CARD_KEYS)
    if errors:
        return errors
    expected = [n for d in story.week_days(week) for n in story.day_numbers(season, d)]
    mine = {}
    for card in doc["cards"]:
        n = card["episode"]
        if n in mine:
            errors.append("ep %d: more than one card" % n)
        elif n not in expected:
            errors.append("ep %d: not an episode of week %d" % (n, week))
        mine[n] = card
    errors += ["week %d: no card for episode %d" % (week, n) for n in expected if n not in mine]
    errors += repeat_errors(written, mine)
    types = {n: c["cliff_type"] for n, c in written.items()}
    types.update((t["episode"], t["cliff_type"]) for t in tricks)
    types.update((n, c["cliff_type"]) for n, c in mine.items())
    reveal_week = {s["id"]: s["reveal_week"] for s in season["secrets"]}
    revealed = {s: n for n, c in sorted(written.items()) for s in c["reveals"]}
    for n in sorted(mine):
        card, label = mine[n], "ep %d" % n
        if card["day"] != story.day_of_episode(season, n):
            errors.append("%s: day %d, episode %d is on day %d" % (label, card["day"], n,
                                                                  story.day_of_episode(season, n)))
        if card["thread"] not in season["threads"]:
            errors.append("%s: thread %s is not in the season's threads" % (label, card["thread"]))
        if card["cliff_type"] not in season["cliff_types"]:
            errors.append("%s: cliff_type %s is not in cliff_types" % (label, card["cliff_type"]))
        for m in range(n - 6, n):
            if types.get(m) == card["cliff_type"]:
                errors.append("%s: cliff_type %s was used by episode %d" % (label, card["cliff_type"], m))
        for secret in card["reveals"]:
            if secret not in reveal_week:
                errors.append("%s: unknown secret %s" % (label, secret))
                continue
            if reveal_week[secret] != week:
                errors.append("%s: reveals %s, whose reveal_week is %d" % (label, secret, reveal_week[secret]))
            if secret in revealed:
                errors.append("%s: %s is revealed again (already by episode %d)" % (label, secret, revealed[secret]))
            revealed.setdefault(secret, n)
        for lang in story.languages(series):
            if not (isinstance(card["title"].get(lang), str) and card["title"][lang].strip()):
                errors.append("%s: title has no %s" % (label, lang))
    points = sum(1 for tp in season.get("turning_points", []) if tp["week"] == week)
    marked = sum(1 for c in mine.values() if c["turning_point"])
    if marked < points:
        errors.append("week %d: %d turning point(s) but %d card(s) marked turning_point" % (week, points, marked))
    return errors


def content_words(text):
    words = (w.strip(WORD_EDGE).lower() for w in text.split())
    return {w for w in words if len(w) > 3 and w not in STOP_WORDS}


def repeat_errors(written, mine):
    """YouTube's repetitive-content rule (no character put in the same situation with the same outcome again): a card
    whose event and cliff share at least SAME_EVENT of their content words with an earlier card's fails."""
    errors, earlier = [], sorted(written.items())
    for n in sorted(mine):
        words = content_words(mine[n]["event"] + " " + mine[n]["cliff"])
        if len(words) >= 4:
            for m, other in earlier:
                theirs = content_words(other["event"] + " " + other["cliff"])
                if len(theirs) >= 4 and len(words & theirs) / len(words | theirs) >= SAME_EVENT:
                    errors.append("ep %d: event and cliff repeat episode %d's (same situation, same outcome)" % (n, m))
                    break
        earlier.append((n, mine[n]))
    return errors


def validate_cards(slug, week, dry_run):
    series, season = load_series(slug), story.load_season(slug)
    if not 1 <= week <= season["weeks"]:
        return fail(["week %d: the season has weeks 1-%d" % (week, season["weeks"])])
    out = story.cards_path(slug, week)
    if out.exists():
        return fail(["week %d: %s already exists" % (week, out)])
    path = story.story_dir(slug, "drafts", "cards-week-%02d.json" % week)
    doc = read_json(path)
    if doc is None:
        return fail(["no draft: %s" % path])
    errors = check_cards(series, season, story.load_cards(slug, skip_week=week), story.load_tricks(slug), week, doc)
    if errors:
        return fail(errors)
    if dry_run:
        print("week %d: %d cards pass (dry run, nothing written)" % (week, len(doc["cards"])))
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, doc)
    log("week %d: %d cards written to %s" % (week, len(doc["cards"]), out))
    return 0


def fail(errors):
    for line in errors:
        print(line)
    print("FAILED: %d error(s), nothing written" % len(errors))
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("series")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--day", type=int)
    mode.add_argument("--cards-week", type=int)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    if args.day is not None:
        return validate_day(args.series, args.day, args.dry_run)
    return validate_cards(args.series, args.cards_week, args.dry_run)


if __name__ == "__main__":
    setup_env()
    sys.exit(main())
