"""Story layer helpers shared by story_validate.py and story_context.py: where the story files live, day, week and
episode numbers, cards, state and the length estimate. File formats and rules: docs/story-format.md.
No third-party packages, no language model, no network."""
import copy
import json
import os
from pathlib import Path

from common import ROOT, read_json, series_root

SPEC = ROOT / "docs" / "story-format.md"
DAYS_PER_WEEK = 7


def story_dir(slug, *parts):
    return series_root().joinpath(slug, "story", *parts)


def queue_dir(slug):
    return series_root() / slug / "queue"


def control_dir():
    """control/ at the repo root (PAUSE_ALL stops the story task); AIDIZI_CONTROL points it elsewhere (tests)."""
    return Path(os.environ.get("AIDIZI_CONTROL") or ROOT / "control")


def load_season(slug):
    return read_json(story_dir(slug, "season.json"))


def load_state(slug, season):
    """state.json, or the season's start_state before the first day is written."""
    state = read_json(story_dir(slug, "state.json"))
    return state if state is not None else copy.deepcopy(season["start_state"])


def languages(series):
    return series["languages"]


def day_numbers(season, day):
    first = season["first_day_episode"] + season["episodes_per_day"] * (day - 1)
    return list(range(first, first + season["episodes_per_day"]))


def day_of_episode(season, number):
    return (number - season["first_day_episode"]) // season["episodes_per_day"] + 1


def week_of_day(day):
    return (day - 1) // DAYS_PER_WEEK + 1


def week_days(week):
    return list(range((week - 1) * DAYS_PER_WEEK + 1, week * DAYS_PER_WEEK + 1))


def season_days(season):
    return season["weeks"] * DAYS_PER_WEEK


def episode_id(season, number):
    return "%se%02d" % (season["id_prefix"], number)


def cards_path(slug, week):
    return story_dir(slug, "cards", "week-%02d.json" % week)


def load_cards(slug, skip_week=None):
    """Every written card of the season by episode number (optionally without one week's file)."""
    cards = {}
    for path in sorted(story_dir(slug, "cards").glob("week-*.json")):
        doc = read_json(path)
        if doc.get("week") != skip_week:
            cards.update((c["episode"], c) for c in doc["cards"])
    return cards


def load_tricks(slug):
    return read_json(story_dir(slug, "tricks.json"), [])


def load_summaries(slug):
    path = story_dir(slug, "summaries.jsonl")
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def ready_days(slug):
    return sum(1 for p in queue_dir(slug).glob("day-*.json") if read_json(p).get("status") == "ready")


def outfit_entry(series, cid, outfit):
    """The character entry id a character wears in an outfit; a character without a wardrobe has only itself."""
    return series.get("wardrobe", {}).get(cid, {}).get(outfit, cid)


def estimate_seconds(series, episode):
    """Spoken length estimate of a draft episode in the series' first language: words / the speaker's
    words_per_second over the beats, plus 0.45 + 0.57 per beat + the end card."""
    lang = languages(series)[0]
    spoken = sum(len(b["text"][lang].split()) / series["voices"][b["speaker"]]["words_per_second"]
                 for b in episode["beats"])
    return spoken + 0.45 + 0.57 * len(episode["beats"]) + series["end_card_seconds"]


def spec_section(title_start):
    """The section of docs/story-format.md whose "## " heading starts with title_start, heading included."""
    lines, out = SPEC.read_text(encoding="utf-8").splitlines(), []
    for line in lines:
        if line.startswith("## "):
            if out:
                break
            if line[3:].startswith(title_start):
                out.append(line)
        elif out:
            out.append(line)
    return "\n".join(out).strip()
