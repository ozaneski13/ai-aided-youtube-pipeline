"""Story layer (docs/story-format.md): the day validator, the card validator and the context printer, run against
a copy of the tiny fixture series. No third-party packages; run with .venv-comfy."""
import copy
import io
import json
import os
import shutil
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402
import story  # noqa: E402
import story_context  # noqa: E402
import story_validate  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "series"
TMP = common.ROOT / ".cache" / "test_tmp" / "story"
SERIES = TMP / "series"
TINY = SERIES / "tiny"
STORY = TINY / "story"
TYPES = ["reveal", "arrival", "threat", "choice", "discovery", "betrayal", "question", "danger"]


def call(main, *argv):
    out = io.StringIO()
    with redirect_stdout(out):
        code = main(list(argv))
    return code, out.getvalue()


def snapshot():
    return {str(p.relative_to(TINY)): p.read_bytes() for p in TINY.rglob("*") if p.is_file()}


class StoryCase(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        shutil.copytree(FIXTURES / "tiny", TINY)
        self.env = mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(SERIES), "AIDIZI_CONTROL": str(TMP / "control")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(TMP, ignore_errors=True)

    def draft(self):
        return json.loads((STORY / "drafts" / "day-001.json").read_text(encoding="utf-8"))

    def write_draft(self, draft, day=1):
        common.write_json(STORY / "drafts" / ("day-%03d.json" % day), draft)

    def set_state(self, **changes):
        state = common.read_json(STORY / "state.json")
        state.update(changes)
        common.write_json(STORY / "state.json", state)


class LengthEstimate(StoryCase):
    def test_formula_by_hand(self):
        series, draft = common.load_series("tiny"), self.draft()
        # ep 3: lee 5 words / 2.0 + kim 6 / 2.5 + kim 5 / 2.5 = 6.9; + 0.45 + 0.57 * 3 beats + 1.0 end card
        self.assertAlmostEqual(story.estimate_seconds(series, draft["episodes"][0]), 10.06, places=6)
        # ep 4: 5 / 2.0 + 6 / 2.5 + 3 / 2.5 = 6.1
        self.assertAlmostEqual(story.estimate_seconds(series, draft["episodes"][1]), 9.26, places=6)
        self.assertAlmostEqual(story.estimate_seconds(series, draft["episodes"][2]), 10.06, places=6)


class ValidDay(StoryCase):
    def test_valid_day_writes_episodes_and_state(self):
        code, out = call(story_validate.main, "tiny", "--day", "1")
        self.assertEqual(code, 0, out)
        self.assertIn("ep 3: length estimate 10.1 s", out)
        ep3 = common.read_json(TINY / "episodes" / "t01e03" / "episode.json")
        ep4 = common.read_json(TINY / "episodes" / "t01e04" / "episode.json")
        ep5 = common.read_json(TINY / "episodes" / "t01e05" / "episode.json")
        self.assertEqual((ep3["id"], ep3["number"], ep3["title"], ep3["next_title"]),
                         ("t01e03", 3, "The Hum", "The Brass Key"))
        self.assertEqual(ep5["next_title"], "The Stranger")
        self.assertEqual((ep3["title_i18n"], ep3["next_title_i18n"]), ({"tr": "Uğultu"}, {"tr": "Pirinç Anahtar"}))
        self.assertEqual(ep5["next_title_i18n"], {"tr": "Yabancı"})
        series, season = common.load_series("tiny"), story.load_season("tiny")
        last = story_validate.build_episode(series, season, common.read_json(STORY / "state.json"),
                                            {5: {"title": {"en": "Last", "tr": "Son"}}}, self.draft()["episodes"][2])
        self.assertEqual((last["next_title"], last["next_title_i18n"]), ("", {"tr": ""}))
        self.assertEqual([b["id"] for b in ep3["beats"]], ["b01", "b02", "b03"])
        self.assertEqual([b["kind"] for b in ep3["beats"]], ["narration", "dialogue", "dialogue"])
        b1, b2 = ep3["beats"][0], ep3["beats"][1]
        self.assertEqual(b1["text"], "The lab woke before dawn.")
        self.assertEqual(b1["text_i18n"], {"tr": "Laboratuvar şafaktan önce uyandı."})
        self.assertEqual(b1["loc"], "lab")
        self.assertEqual(b1["shots"][0], {"id": "b01a", "refs": ["kim"], "plate": True, "move": "push_in",
                                          "prompt": "{kim} checks a dial in {loc}, lips closed.",
                                          "i2v": "She taps the dial twice. The camera holds.", "i2v_rank": 1})
        self.assertEqual([(s["id"], s["move"]) for s in b2["shots"]], [("b02a", "drift"), ("b02b", "push_in")])
        self.assertEqual(ep3["beats"][2]["shots"][0]["move"], "hold")
        self.assertEqual(b2["shots"][0]["refs"], [])
        self.assertEqual(ep3["youtube_i18n"]["tr"], {"line": "Laboratuvar yanlış notayla uğulduyor.",
                                                     "title": "Laboratuvar neden yanlış uğulduyor?"})
        self.assertEqual(ep3["opening"], {"beat": "b03", "from": "start"})
        for shot in (s for ep in (ep3, ep4, ep5) for b in ep["beats"] for s in b["shots"]):
            self.assertFalse({"seed", "desc", "chars", "clip"} & set(shot), shot)
        for beat in (b for ep in (ep3, ep4, ep5) for b in ep["beats"]):
            self.assertFalse({"tts_text", "pad_after"} & set(beat), beat)
        self.assertEqual(ep4["beats"][2]["shots"][0]["refs"], ["kim"])
        coat = ep5["beats"][0]["shots"][0]
        self.assertEqual(coat["refs"], ["kim@coat"])
        self.assertEqual(coat["prompt"], "{kim@coat} in {loc} turns toward the stairs, lips closed.")
        self.assertEqual(ep5["beats"][1]["shots"][0]["i2v_rank"], 1)
        with mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(SERIES)}):
            loaded = common.load_episode("tiny", "t01e05")
        self.assertEqual(loaded["characters"]["kim@coat"]["noun"], "the fixture keeper")
        self.assertEqual(common.list_episodes("tiny", SERIES)[-3:], ["t01e03", "t01e04", "t01e05"])

        state = common.read_json(STORY / "state.json")
        self.assertEqual((state["last_day"], state["last_episode"]), (1, 5))
        self.assertEqual(state["clock"], {"story_day": 1, "time": "10:30"})
        self.assertEqual(state["characters"]["kim"],
                         {"where": "lab", "outfit": "coat", "injury": "cut hand", "knows": ["S01"]})
        lines = (STORY / "summaries.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(x)["number"] for x in lines], [3, 4, 5])
        self.assertEqual(json.loads(lines[1]), {"number": 4, "day": 1, "tags": ["brass key", "hall"],
                                                "summary": "In the hall Kim finds the brass key and puts on her coat."})
        self.assertEqual(common.read_json(STORY / "tricks.json"),
                         [{"episode": 3, "cliff_type": "reveal"}, {"episode": 4, "cliff_type": "arrival"},
                          {"episode": 5, "cliff_type": "threat"}])
        queue = common.read_json(TINY / "queue" / "day-001.json")
        self.assertEqual((queue["day"], queue["status"], queue["episodes"]),
                         (1, "ready", ["t01e03", "t01e04", "t01e05"]))
        self.assertTrue(queue["written"])

    def test_delivery_note_is_kept_on_its_beat(self):
        """Turkish voice, option C: a beat may carry a short acting note for the speech model."""
        draft = self.draft()
        beat(draft, 3, 1)["delivery"] = "quiet and tense, a pause before the last words"
        self.write_draft(draft)
        code, out = call(story_validate.main, "tiny", "--day", "1")
        self.assertEqual(code, 0, out)
        ep3 = common.read_json(TINY / "episodes" / "t01e03" / "episode.json")
        self.assertEqual(ep3["beats"][0]["delivery"], "quiet and tense, a pause before the last words")
        self.assertNotIn("delivery", ep3["beats"][1])

    def test_cover_is_written_with_the_outfit_of_the_episode(self):
        """Every episode gets its own cover, a moment of the episode and a short hook per language."""
        self.write_draft(self.draft())
        code, out = call(story_validate.main, "tiny", "--day", "1")
        self.assertEqual(code, 0, out)
        ep3 = common.read_json(TINY / "episodes" / "t01e03" / "episode.json")
        self.assertEqual(ep3["cover"], {"loc": "lab", "refs": ["kim"], "prompt": "Close-up of {kim} in {loc}, eyes wide, listening.",
                                        "hook": "Wrong hum", "hook_i18n": {"tr": "Yanlış uğultu"}})
        ep4 = common.read_json(TINY / "episodes" / "t01e04" / "episode.json")
        self.assertTrue(ep4["cover"]["plate"])
        ep5 = common.read_json(TINY / "episodes" / "t01e05" / "episode.json")
        self.assertEqual(ep5["cover"]["refs"], ["kim@coat"])
        self.assertEqual(ep5["cover"]["prompt"], "{kim@coat} turns toward a shadow on the stairs of {loc}.")

    def test_cover_hook_of_an_earlier_episode_fails(self):
        ep1 = common.read_json(TINY / "episodes" / "t01e01" / "episode.json")
        ep1["cover"] = {"loc": "lab", "refs": ["kim"], "prompt": "{kim}.", "hook": "The lost key!", "hook_i18n": {"tr": "Eski"}}
        common.write_json(TINY / "episodes" / "t01e01" / "episode.json", ep1)
        self.write_draft(self.draft())
        code, out = call(story_validate.main, "tiny", "--day", "1")
        self.assertEqual(code, 1, out)
        self.assertIn("ep 4 cover: hook en repeats an earlier episode's hook", out.splitlines())

    def test_dry_run_changes_nothing(self):
        before = snapshot()
        code, out = call(story_validate.main, "tiny", "--day", "1", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("dry run", out)
        self.assertEqual(snapshot(), before)

    def test_refuses_a_day_that_is_not_next(self):
        self.write_draft(dict(self.draft(), day=2), day=2)
        before = snapshot()
        code, out = call(story_validate.main, "tiny", "--day", "2")
        self.assertEqual(code, 1)
        self.assertIn("day 2: the next day to write is 1", out)
        self.assertEqual(snapshot(), before)

    def test_refuses_when_an_episode_file_exists(self):
        (TINY / "episodes" / "t01e04").mkdir()
        common.write_json(TINY / "episodes" / "t01e04" / "episode.json", {"beats": []})
        before = snapshot()
        code, out = call(story_validate.main, "tiny", "--day", "1")
        self.assertEqual(code, 1)
        self.assertIn("t01e04 already has an episode file", out)
        self.assertEqual(snapshot(), before)


def ep(d, n):
    return d["episodes"][n - 3]


def beat(d, n, b):
    return ep(d, n)["beats"][b - 1]


def m_location(d):
    beat(d, 4, 3)["loc"] = "lab"


def m_secret(d):
    ep(d, 4)["state_changes"][0]["learns"] = ["S01", "S02"]


def m_clock(d):
    ep(d, 4)["clock"] = {"story_day": 1, "time": "09:00"}


def m_outfit(d):
    beat(d, 3, 2)["shots"][1].update(desc="Close-up of {kim@coat} listening.", chars=["kim@coat"])


def m_injury(d):
    beat(d, 3, 1)["shots"][0]["injury"] = "cut hand"


def m_speaker(d):
    beat(d, 3, 2)["speaker"] = "zed"


def m_digit(d):
    beat(d, 3, 2)["text"]["en"] = "Something is wrong with hum 2."


def m_turkish(d):
    del beat(d, 3, 1)["text"]["tr"]


def m_length(d):
    beat(d, 3, 2)["text"]["en"] = ("Something is wrong with the hum and the dial and the door and the stairs and the "
                                   "hall tonight.")


def m_clips(d):
    for shot in beat(d, 3, 2)["shots"]:
        shot["clip"] = "It shakes. The camera holds."


def m_name(d):
    beat(d, 3, 3)["text"]["en"] = "Did you hear that, Bob?"


def m_cliff(d):
    ep(d, 3)["cliff_type"] = "danger"


def m_delivery(d):
    beat(d, 3, 1)["delivery"] = "quiet (tense)"


def m_no_cover(d):
    del ep(d, 3)["cover"]


def m_cover_long_hook(d):
    ep(d, 3)["cover"]["hook"]["tr"] = "Laboratuvardaki uğultu yanlış nota çalıyor"


def m_cover_symbol(d):
    ep(d, 3)["cover"]["hook"]["en"] = "Hum #2"


def m_cover_place(d):
    ep(d, 4)["cover"]["loc"] = "lab"


def m_cover_nobody(d):
    ep(d, 3)["cover"].update(desc="An empty lab.", chars=[])


def m_cover_same_hook(d):
    ep(d, 5)["cover"]["hook"]["en"] = "wrong hum?"


def m_cover_not_first(d):
    beat(d, 3, 1)["shots"] = [{"desc": "Wide view of {loc}.", "chars": [], "plate": True}]


def m_no_title(d):
    del ep(d, 3)["youtube"]["tr"]["title"]


def m_long_title(d):
    ep(d, 4)["youtube"]["en"]["title"] = "The key that was never lost, not even once"


def m_title_bar(d):
    ep(d, 4)["youtube"]["en"]["title"] = "The key | part one"


def m_no_opening(d):
    del ep(d, 3)["opening"]


def m_opening_first_beat(d):
    ep(d, 3)["opening"]["beat"] = 1


def m_opening_side(d):
    ep(d, 5)["opening"]["from"] = "middle"


def m_reveal_unlearned(d):
    ep(d, 4)["state_changes"][0]["learns"] = []


BROKEN = [
    ("location contradiction", m_location, "ep 4 beat 3: speaker kim is in hall, beat is in lab"),
    ("secret before its week", m_secret, "ep 4: kim learns S02, revealed in week 2 (this is week 1)"),
    ("clock goes back", m_clock, "ep 4: clock goes back (day 1 09:00 after day 1 09:30)"),
    ("outfit change", m_outfit, "ep 3 beat 2 shot 2: kim@coat is an outfit entry; kim wears plain here "
                                "(outfits change only through state_changes)"),
    ("injury change", m_injury, "ep 3 beat 1 shot 1: unknown key injury (injuries change only through state_changes)"),
    ("unknown speaker", m_speaker, "ep 3 beat 2: speaker zed has no voice"),
    ("digit", m_digit, "ep 3 beat 2 en: digit '2' in spoken text"),
    ("missing turkish", m_turkish, "ep 3 beat 1: text has no tr"),
    ("length", m_length, "ep 3: length estimate 15.3 s outside the window 8-14 s"),
    ("too many clips", m_clips, "ep 3: 3 clips, at most 2"),
    ("unknown name", m_name, "ep 3 beat 3 en: Bob is capitalised but not in names"),
    ("cliff type", m_cliff, "ep 3: cliff_type danger, the card says reveal"),
    ("card reveal unlearned", m_reveal_unlearned, "ep 4: the card reveals S01 but nobody learns it"),
    ("delivery note", m_delivery, "ep 3 beat 1: delivery must be a short note (at most 80 characters, no brackets)"),
    ("no cover", m_no_cover, "ep 3: missing key cover"),
    ("cover hook too long", m_cover_long_hook, "ep 3 cover: hook tr must be 2 to 4 words and at most 24 characters"),
    ("cover hook symbol", m_cover_symbol, "ep 3 cover: hook en may hold only letters, spaces and . , ? ! ' -"),
    ("cover in a place of no beat", m_cover_place, "ep 4 cover: no beat of this episode is in lab"),
    ("cover without people", m_cover_nobody, "ep 3 cover: 0 people, a cover shows 1 to 3"),
    ("cover hook used the same day", m_cover_same_hook, "ep 5 cover: hook en repeats an earlier episode's hook"),
    ("cover not the first beat", m_cover_not_first,
     "ep 3 cover: the first beat must be the cover moment (cold open), but kim is not in it"),
    ("no title", m_no_title, 'ep 3: youtube tr must be {"line": text, "title": text}'),
    ("title too long", m_long_title, "ep 4: youtube en title must be at most 40 characters, without | < > #"),
    ("title with a bar", m_title_bar, "ep 4: youtube en title must be at most 40 characters, without | < > #"),
    ("no opening", m_no_opening, "ep 3: missing key opening"),
    ("opening on the first beat", m_opening_first_beat, "ep 3 opening: beat 1 is not a beat after the first (2 to 3)"),
    ("opening side", m_opening_side, "ep 5 opening: from must be start or end"),
]


class BrokenDays(StoryCase):
    def test_each_broken_draft_fails_with_its_reason(self):
        valid = self.draft()
        for name, mutate, message in BROKEN:
            with self.subTest(name):
                broken = copy.deepcopy(valid)
                mutate(broken)
                self.write_draft(broken)
                before = snapshot()
                code, out = call(story_validate.main, "tiny", "--day", "1")
                self.assertEqual(code, 1, out)
                self.assertIn(message, out.splitlines())
                self.assertEqual(snapshot(), before)


def week2_cards():
    cards = []
    for n in range(24, 45):
        cards.append({"episode": n, "day": (n - 3) // 3 + 1, "thread": "A" if n % 2 else "B",
                      "title": {"en": "Card %d" % n, "tr": "Kart %d" % n}, "event": "e", "hook": "h", "cliff": "c",
                      "cliff_type": TYPES[(n - 3) % 8], "reveals": {30: ["S02"], 35: ["S03"]}.get(n, []),
                      "turning_point": n == 40})
    return {"week": 2, "cards": cards}


class Cards(StoryCase):
    def check(self, doc):
        common.write_json(STORY / "drafts" / "cards-week-02.json", doc)
        return call(story_validate.main, "tiny", "--cards-week", "2")

    def test_valid_week_is_written(self):
        doc = week2_cards()
        code, out = self.check(doc)
        self.assertEqual(code, 0, out)
        self.assertEqual(common.read_json(STORY / "cards" / "week-02.json"), doc)

    def test_dry_run_writes_nothing(self):
        common.write_json(STORY / "drafts" / "cards-week-02.json", week2_cards())
        code, out = call(story_validate.main, "tiny", "--cards-week", "2", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertFalse((STORY / "cards" / "week-02.json").exists())

    def test_broken_weeks(self):
        def repeat(doc):
            doc["cards"][2]["cliff_type"] = doc["cards"][0]["cliff_type"]

        def wrong_week(doc):
            doc["cards"][6]["reveals"] = ["S01"]

        def missing(doc):
            del doc["cards"][9]

        def no_turning_point(doc):
            doc["cards"][16]["turning_point"] = False

        def empty_title(doc):
            doc["cards"][0]["title"]["tr"] = ""

        def bad_day(doc):
            doc["cards"][0]["day"] = 9

        def same_situation(doc):
            doc["cards"][0].update(event="Vivienne offers Clara the truth about her mother if she marries Adrian today",
                                   cliff="Clara must choose before the bells ring")
            doc["cards"][5].update(event="Vivienne offers Clara the truth about her mother if Clara marries Adrian",
                                   cliff="Clara must choose before the bells ring again")

        cases = [
            (repeat, "ep 26: cliff_type betrayal was used by episode 24"),
            (wrong_week, "ep 30: reveals S01, whose reveal_week is 1"),
            (wrong_week, "ep 30: S01 is revealed again (already by episode 4)"),
            (missing, "week 2: no card for episode 33"),
            (no_turning_point, "week 2: 1 turning point(s) but 0 card(s) marked turning_point"),
            (empty_title, "ep 24: title has no tr"),
            (bad_day, "ep 24: day 9, episode 24 is on day 8"),
            (same_situation, "ep 29: event and cliff repeat episode 24's (same situation, same outcome)"),
        ]
        for mutate, message in cases:
            with self.subTest(message):
                doc = week2_cards()
                mutate(doc)
                code, out = self.check(doc)
                self.assertEqual(code, 1, out)
                self.assertIn(message, out.splitlines())
                self.assertFalse((STORY / "cards" / "week-02.json").exists())


class Context(StoryCase):
    def test_paused(self):
        (TMP / "control").mkdir(parents=True)
        (TMP / "control" / "PAUSE_ALL").write_text("", encoding="utf-8")
        code, out = call(story_context.main, "tiny")
        self.assertEqual((code, out), (0, "PAUSED\n"))

    def test_nothing_to_write_when_enough_days_are_ready(self):
        (TINY / "queue").mkdir()
        for d in (1, 2, 3):
            common.write_json(TINY / "queue" / ("day-%03d.json" % d), {"day": d, "status": "ready"})
        code, out = call(story_context.main, "tiny")
        self.assertEqual((code, out), (0, "NOTHING TO WRITE\n"))

    def test_produced_days_do_not_count(self):
        (TINY / "queue").mkdir()
        for d in (1, 2, 3):
            common.write_json(TINY / "queue" / ("day-%03d.json" % d), {"day": d, "status": "produced"})
        self.set_state(last_day=1, last_episode=5)
        code, out = call(story_context.main, "tiny")
        self.assertIn("day 2 (episodes 6-8)", out.splitlines()[0])

    def test_names_the_day_drafts_to_write(self):
        code, out = call(story_context.main, "tiny")
        self.assertEqual(code, 0)
        task = out.splitlines()[0]
        self.assertIn("day 1 (episodes 3-5)", task)
        self.assertIn("day 2 (episodes 6-8)", task)
        self.assertNotIn("day 3", task)
        self.assertIn(str(STORY / "drafts" / "day-001.json"), out)
        self.assertIn("story_validate.py tiny --day 1", out)
        self.assertIn("Cast: Kim, the fixture keeper", out)
        self.assertIn("Clips: one slow motion", out)
        self.assertIn("The writer writes only what code cannot derive", out)
        self.assertIn("The Hum", out)
        self.assertIn('"episode": 9', out)
        self.assertNotIn('"episode": 10', out)
        self.assertIn("S01", out)
        self.assertIn("kim@coat", out)
        self.assertIn("the fixture hall", out)
        self.assertIn("Kim, Lee", out)

    def test_max_days_and_target(self):
        (TINY / "queue").mkdir()
        for d in (1, 2):
            common.write_json(TINY / "queue" / ("day-%03d.json" % d), {"day": d, "status": "ready"})
        self.set_state(last_day=2, last_episode=8)
        code, out = call(story_context.main, "tiny", "--max-days", "2")
        task = out.splitlines()[0]
        self.assertIn("day 3 (episodes 9-11)", task)
        self.assertNotIn("day 4", task)

    def test_card_mode_when_cards_run_short(self):
        self.set_state(last_day=5, last_episode=17)
        code, out = call(story_context.main, "tiny")
        self.assertEqual(code, 0)
        task = out.splitlines()[0]
        self.assertIn("cards of week 2", task)
        self.assertIn(str(STORY / "drafts" / "cards-week-02.json"), out)
        self.assertIn("story_validate.py tiny --cards-week 2", out)
        self.assertIn("cliff_type is in the list", out)

    def test_card_mode_when_cards_are_missing(self):
        self.set_state(last_day=7, last_episode=23)
        code, out = call(story_context.main, "tiny")
        self.assertIn("cards of week 2", out.splitlines()[0])

    def test_summaries_and_cliff_types_after_a_day(self):
        self.assertEqual(call(story_validate.main, "tiny", "--day", "1")[0], 0)
        code, out = call(story_context.main, "tiny")
        self.assertIn("day 2 (episodes 6-8)", out.splitlines()[0])
        self.assertIn("Someone climbs the stairs", out)
        self.assertIn("reveal, arrival, threat", out)


if __name__ == "__main__":
    unittest.main()
