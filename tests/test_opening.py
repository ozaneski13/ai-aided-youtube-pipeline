"""The opening (ruling 64): which line, which piece of it, where it sits in the episode's own mix, its captions, and
when there is none. Pure planning, no ffmpeg. Runs in either environment."""
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402
import opening  # noqa: E402

TMP = common.ROOT / ".cache" / "test_tmp" / "opening"


def tokens(text, start=0.0, step=0.35):
    """Word timings for a line: one word every `step` seconds."""
    return [dict(t=w, start=round(start + i * step, 3), end=round(start + i * step + step - 0.05, 3))
            for i, w in enumerate(text.split())]


def episode(**extra):
    ep = dict(languages=["en", "tr"], hook_opening=True,
              cover=dict(hook="Ten minutes", hook_i18n=dict(tr="On dakika")),
              beats=[dict(id="b01", kind="dialogue", speaker="vivienne"), dict(id="b02", kind="narration", speaker="clara"),
                     dict(id="b03", kind="dialogue", speaker="vivienne"), dict(id="b04", kind="narration", speaker="clara")])
    ep.update(extra)
    return ep


LINE = "Ten minutes. If you are not at the altar by then, you will never hear another word about your mother."


class Span(unittest.TestCase):
    def test_from_the_start_whole_sentences_or_up_to_a_comma(self):
        toks = tokens(LINE)
        self.assertEqual(opening.span(toks, "start", 4.0), (0, 10))  # "Ten minutes. If ... by then," (3.8 s)
        self.assertEqual(opening.span(toks, "start", 1.0), (0, 1))  # only "Ten minutes." fits
        self.assertEqual(opening.span(toks, "start", 30.0), (0, len(toks) - 1))  # the whole line

    def test_from_the_end_the_last_sentences_that_fit(self):
        toks = tokens("I am so sorry. Thank you all for coming. Today's wedding is postponed.")
        self.assertEqual(opening.span(toks, "end", 4.0), (4, 12))  # "Thank you all for coming. Today's ... postponed."
        self.assertEqual(opening.span(toks, "end", 2.0), (9, 12))  # "Today's wedding is postponed."

    def test_one_long_sentence_plays_whole_rather_than_cut_mid_phrase(self):
        toks = tokens("Some papers in this house are opened only at weddings or at funerals. Which one would you prefer?")
        self.assertEqual(opening.span(toks, "start", 4.0, 6.0), (0, 12))  # 4.5 s, the first sentence whole
        self.assertEqual(opening.span(toks, "start", 4.0), (0, 10))  # no allowance: cut between words
        toks = tokens("Around her neck were pearls. The same pearls Vivienne Hale wears every single day, morning and night.")
        self.assertEqual(opening.span(toks, "end", 4.0, 6.0), (5, 16))  # 4.15 s, the last sentence whole

    def test_a_long_sentence_is_cut_between_words_only_as_a_last_resort(self):
        toks = tokens("Nobody walked into Thomas Reed's office without knocking ever in thirty long years")
        self.assertEqual(opening.span(toks, "start", 2.0), (0, 4))


class Choice(unittest.TestCase):
    def test_the_episodes_own_choice(self):
        self.assertEqual(opening.choice(episode(opening=dict(beat="b02", **{"from": "end"}))), ("b02", "end"))

    def test_default_is_the_last_dialogue_line_after_the_first_beat(self):
        self.assertEqual(opening.choice(episode()), ("b03", "start"))
        no_dialogue = episode(beats=[dict(id="b01", kind="dialogue"), dict(id="b02", kind="narration")])
        self.assertEqual(opening.choice(no_dialogue), ("b02", "start"))


class Plan(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        TMP.mkdir(parents=True)
        common.write_json(TMP / "b03.json", dict(tokens=tokens(LINE)))
        self.timeline = dict(seconds=150.0, beats=[
            dict(id="b01", speaker="vivienne", speech_start=0.45, speech_end=3.0),
            dict(id="b02", speaker="clara", speech_start=3.5, speech_end=40.0),
            dict(id="b03", speaker="vivienne", speech_start=100.0, speech_end=106.6),
            dict(id="b04", speaker="clara", speech_start=107.2, speech_end=110.0)])

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_piece_of_the_mix_captions_and_hook(self):
        plan, why = opening.plan(episode(), self.timeline, TMP, "en")
        self.assertIsNone(why)
        self.assertEqual((plan["beat"], plan["speaker"], plan["hook"]), ("b03", "vivienne", "TEN MINUTES"))
        self.assertEqual(plan["words"], "Ten minutes. If you are not at the altar by then,")
        self.assertEqual(plan["start"], 99.88)  # 0.12 s before the first word
        self.assertEqual(plan["frames"], round((3.8 + 0.12 + 0.3) * 24))
        self.assertAlmostEqual(plan["seconds"], plan["frames"] / 24, places=3)
        self.assertEqual((plan["speech_start"], plan["speech_end"]), (0.12, 3.92))
        self.assertEqual([c["text"] for c in plan["captions"]], ["TEN MINUTES", "IF YOU ARE NOT", "AT THE ALTAR BY", "THEN"])
        self.assertEqual(plan["captions"][0]["start"], 0.08)
        self.assertLessEqual(plan["captions"][-1]["end"], plan["seconds"])

    def test_turkish_hook(self):
        plan, _ = opening.plan(episode(), self.timeline, TMP, "tr")
        self.assertEqual(plan["hook"], "ON DAKİKA")

    def test_the_piece_never_runs_into_the_next_line(self):
        self.timeline["beats"][3]["speech_start"] = 103.6
        plan, _ = opening.plan(episode(), self.timeline, TMP, "en")
        self.assertLessEqual(plan["start"] + plan["seconds"], 103.55 + 1 / 24)

    def test_no_opening(self):
        self.assertEqual(opening.plan(episode(hook_opening=False), self.timeline, TMP, "en")[0], None)
        self.assertIn("no cover hook", opening.plan(episode(cover=None), self.timeline, TMP, "en")[1])
        self.assertIn("no room", opening.plan(episode(), dict(self.timeline, seconds=174.0), TMP, "en")[1])
        self.assertIn("no word timings", opening.plan(episode(opening=dict(beat="b02")), self.timeline, TMP, "en")[1])

    def test_a_long_episode_gets_a_shorter_piece(self):
        plan, _ = opening.plan(episode(), dict(self.timeline, seconds=172.0), TMP, "en")
        self.assertEqual(plan["words"], "Ten minutes.")  # 2.58 s of room: "Ten minutes." is all that fits whole

    def test_offset_of_a_render_folder(self):
        self.assertEqual(opening.offset(TMP), 0.0)
        common.write_json(TMP / "opening.json", dict(seconds=3.25))
        self.assertEqual(opening.offset(TMP), 3.25)


if __name__ == "__main__":
    unittest.main()
