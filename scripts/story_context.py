"""Story layer: print everything the story writer needs for its next run, or the single line NOTHING TO WRITE.
Rules and file formats: docs/story-format.md. No language model, no network.

Usage: python scripts/story_context.py <series> [--target-ready 3] [--max-days 2]

Ready days = queue files with status ready. Below the target, the next days to write (at most --max-days, and no
more than the target is short by). If their cards are missing, or fewer than 3 days of cards remain after them, it
asks for the next week's cards first (card mode). With PAUSE_ALL in control/ at the repo root it prints PAUSED.
"""
import argparse
import json
import sys

import story
from common import load_series, setup_env

CARDS_AHEAD = 3


def has_cards(season, cards, day):
    return all(n in cards for n in story.day_numbers(season, day))


def plan(slug, season, state, cards, ready, target, max_days):
    """(mode, days or week): ("nothing", None), ("days", [d, ...]) or ("cards", week)."""
    last_season_day, first = story.season_days(season), state["last_day"] + 1
    if ready >= target or first > last_season_day:
        return "nothing", None
    days = list(range(first, min(first + min(max_days, target - ready), last_season_day + 1)))
    ahead = 0
    while days[-1] + ahead + 1 <= last_season_day and has_cards(season, cards, days[-1] + ahead + 1):
        ahead += 1
    short = ahead < min(CARDS_AHEAD, last_season_day - days[-1])
    if not all(has_cards(season, cards, d) for d in days) or short:
        week = next((w for w in range(1, season["weeks"] + 1) if not story.cards_path(slug, w).exists()),
                    None)
        if week is not None:
            return "cards", week
    return "days", days


def section(title, body):
    print("\n== %s ==" % title)
    print(body.rstrip() if body else "(none)")


def read_text(slug, name):
    path = story.story_dir(slug, name)
    return path.read_text(encoding="utf-8") if path.exists() else ""


def season_frame(season, week):
    lines = ["threads:"] + ["  %s: %s" % kv for kv in season["threads"].items()]
    lines.append("length window %g-%g s per episode, at most %d clips, narrator %s"
                 % (*season["length_window_seconds"], season["max_clips"], season["narrator"]))
    lines.append("cliff types: " + ", ".join(season["cliff_types"]))
    lines.append("turning points (weeks %d-%d):" % (week, week + 1))
    lines += ["  week %d: %s" % (tp["week"], tp["what"]) for tp in season.get("turning_points", [])
              if week <= tp["week"] <= week + 1]
    lines.append("secrets (reveal_week <= %d):" % (week + 1))
    lines += ["  %s (week %d): %s -> %s" % (s["id"], s["reveal_week"], s["question"], s["answer"])
              for s in season["secrets"] if s["reveal_week"] <= week + 1]
    lines.append("finale: " + season["finale"])
    return "\n".join(lines)


def summaries_text(summaries, shown_cards):
    """The last 3 summaries, and older ones with a tag that appears in the shown cards' text."""
    text = " ".join(json.dumps(c, ensure_ascii=False) for c in shown_cards).lower()
    recent = summaries[-3:]
    older = [s for s in summaries[:-3] if any(t.lower() in text for t in s["tags"])]
    return "\n".join(json.dumps(s, ensure_ascii=False) for s in older + recent)


def wardrobe_and_locations(series):
    lines = []
    for cid, outfits in series.get("wardrobe", {}).items():
        lines.append("%s: %s" % (cid, ", ".join("%s = %s (%s)" % (o, e, series["characters"][e]["noun"])
                                                 for o, e in outfits.items())))
    lines += ["%s: %s" % (lid, loc["noun"]) for lid, loc in series["locations"].items()]
    return "\n".join(lines)


def task_line(slug, season, mode, what):
    validate = "python scripts/story_validate.py %s" % slug
    if mode == "cards":
        days = story.week_days(what)
        numbers = [n for d in days for n in story.day_numbers(season, d)]
        return ("TASK: write the cards of week %d (days %d-%d, episodes %d-%d) to %s, then run %s --cards-week %d"
                % (what, days[0], days[-1], numbers[0], numbers[-1],
                   story.story_dir(slug, "drafts", "cards-week-%02d.json" % what), validate, what))
    parts = []
    for d in what:
        numbers = story.day_numbers(season, d)
        parts.append("write day %d (episodes %d-%d) to %s, then run %s --day %d"
                     % (d, numbers[0], numbers[-1], story.story_dir(slug, "drafts", "day-%03d.json" % d), validate, d))
    return "TASK: " + "; ".join(parts)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("series")
    ap.add_argument("--target-ready", type=int, default=3)
    ap.add_argument("--max-days", type=int, default=2)
    args = ap.parse_args(argv)
    if (story.control_dir() / "PAUSE_ALL").exists():
        print("PAUSED")
        return 0
    slug = args.series
    series, season = load_series(slug), story.load_season(slug)
    state, cards = story.load_state(slug, season), story.load_cards(slug)
    mode, what = plan(slug, season, state, cards, story.ready_days(slug), args.target_ready, args.max_days)
    if mode == "nothing":
        print("NOTHING TO WRITE")
        return 0
    if mode == "days":
        week = story.week_of_day(what[0])
        shown = [cards[n] for d in what for n in story.day_numbers(season, d)]
        nxt = story.day_numbers(season, what[-1] + 1)[0]
        shown += [cards[nxt]] if nxt in cards else []
    else:
        week = what
        shown = [c for n, c in sorted(cards.items()) if story.day_of_episode(season, n) in story.week_days(week - 1)]
    print(task_line(slug, season, mode, what))
    langs = story.languages(series)
    section("Series", "\n".join(["languages: " + ", ".join(langs)]
                                + ["names %s: %s" % (lang, ", ".join(series.get("names", {}).get(lang, [])))
                                   for lang in langs]))
    section("Bible", read_text(slug, "bible.md"))
    section("Season frame (week %d)" % week, season_frame(season, week))
    section("State", json.dumps(state, indent=1, ensure_ascii=False))
    section("Cards of the days to write (+ the next day's first card)" if mode == "days"
            else "Cards of the previous week", "\n".join(json.dumps(c, ensure_ascii=False) for c in shown))
    section("Summaries", summaries_text(story.load_summaries(slug), shown))
    tricks = story.load_tricks(slug)[-6:]
    section("Cliff types of the last 6 episodes",
            "episodes %d-%d: %s" % (tricks[0]["episode"], tricks[-1]["episode"],
                                    ", ".join(t["cliff_type"] for t in tricks)) if tricks else "")
    section("Prompt rules", read_text(slug, "prompt_rules.md"))
    section("Wardrobe and locations", wardrobe_and_locations(series))
    section("Draft format", story.spec_section("Day draft" if mode == "days" else "Card"))
    return 0


if __name__ == "__main__":
    setup_env()
    sys.exit(main())
