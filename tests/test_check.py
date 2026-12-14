"""F7: a line missing from the final mix fails the check even when the episode as a whole is close enough. Every
language is checked against its own script; the episode fails if any language fails. Run with .venv-tts."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402
import stage_check  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "series"

LINES = [("b1", 0.45, 2.0, ["where", "were", "you"]),
         ("b2", 2.6, 5.0, ["i", "was", "at", "the", "chapel", "gate"]),
         ("b3", 5.4, 6.4, ["clara", "come", "here"])]


def spoken(lines, skip=(), swap=None):
    """Recognised words spread evenly over each line's time, as (word, start, end)."""
    out = []
    for lid, start, end, words in lines:
        if lid in skip:
            continue
        step = (end - start) / len(words)
        for k, w in enumerate(words):
            out.append(((swap or {}).get((lid, w), w), start + k * step, start + (k + 1) * step))
    return out


class RehearBadLines(unittest.TestCase):
    """s01e03 tr 2026-12-06: over the whole file the recogniser skipped two lines that are in the mix at full level
    (heard alone, every word was right). A line heard badly is heard again in its own window before it fails."""

    def test_skipped_line_heard_again_in_its_window(self):
        asked = []

        def hear_window(a, b):
            asked.append((round(a, 2), round(b, 2)))
            return [w for w in spoken(LINES) if a <= (w[1] + w[2]) / 2 < b]

        heard, again = stage_check.rehear_bad_lines(LINES, spoken(LINES, skip={"b2"}), hear_window)
        self.assertEqual(again, ["b2"])
        self.assertEqual(asked, [(2.3, 5.2)])
        self.assertEqual(stage_check.bad_lines(LINES, heard), [])
        self.assertEqual([w for w, _, _ in heard], [w for w, _, _ in spoken(LINES)])

    def test_a_line_really_missing_still_fails(self):
        heard, again = stage_check.rehear_bad_lines(LINES, spoken(LINES, skip={"b3"}), lambda a, b: [])
        self.assertEqual(again, ["b3"])
        self.assertEqual(stage_check.bad_lines(LINES, heard), [("b3", 3, 3)])

    def test_nothing_bad_hears_nothing_again(self):
        heard, again = stage_check.rehear_bad_lines(LINES, spoken(LINES), lambda a, b: self.fail("heard again"))
        self.assertEqual(again, [])


class BadLines(unittest.TestCase):
    def test_all_heard(self):
        self.assertEqual(stage_check.bad_lines(LINES, spoken(LINES)), [])

    def test_missing_line(self):
        self.assertEqual(stage_check.bad_lines(LINES, spoken(LINES, skip={"b1"})), [("b1", 3, 3)])

    def test_misheard_name(self):
        self.assertEqual(stage_check.bad_lines(LINES, spoken(LINES, swap={("b3", "clara"): "clare"})), [])

    def test_windows_meet_in_the_middle_of_the_pause(self):
        lines = [("b1", 0.0, 2.0, ["yes"]), ("b2", 3.0, 5.0, ["no"])]
        self.assertEqual(stage_check.bad_lines(lines, [("yes", 2.1, 2.3), ("no", 3.5, 3.6)]), [])
        self.assertEqual(stage_check.bad_lines(lines, [("yes", 2.4, 2.8), ("no", 3.5, 3.6)]), [("b1", 1, 1), ("b2", 1, 1)])


class EveryLanguage(unittest.TestCase):
    def setUp(self):
        with mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(FIXTURES)}):
            self.ep = common.load_episode("tiny", "t01e01")

    def test_script_in_each_language(self):
        self.assertEqual(stage_check.script_words(self.ep, "en"), {"b01": ["the", "lab", "was", "quiet"], "b02": ["too", "quiet"]})
        self.assertEqual(stage_check.script_words(self.ep, "tr"), {"b01": ["laboratuvar", "sessizdi"], "b02": ["fazla", "sessiz"]})

    def test_script_keeps_the_written_names(self):
        """A name spoken in a Turkish spelling is compared in its written form: the recogniser writes it so."""
        ep = dict(self.ep, speech_i18n={"tr": {"spoken_names": {"Fazla": "Fazlaa"}}})
        self.assertEqual(stage_check.script_words(ep, "tr")["b02"], ["fazla", "sessiz"])

    def test_episode_fails_if_one_language_fails(self):
        seen = []
        with mock.patch.object(stage_check, "check_language", lambda ep, lang: seen.append(lang) or (lang == "en")):
            self.assertEqual(stage_check.make(self.ep, ["en", "tr"]), 1)
            self.assertEqual(seen, ["en", "tr"])
            self.assertEqual(stage_check.make(self.ep, ["tr"]), 0)


if __name__ == "__main__":
    unittest.main()
