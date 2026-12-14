"""F5: the music track is made again when the episode grew past the length it was made for; it is sized to the
longest language. Run with .venv-comfy."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import stage_music  # noqa: E402


class MusicCurrent(unittest.TestCase):
    def test_no_record(self):
        self.assertFalse(stage_music.music_current(None, 156.4))

    def test_made_for_this_length(self):
        self.assertTrue(stage_music.music_current(dict(seed=1, needed=156.4, silent_from=None, tries=1), 156.4))

    def test_made_for_longer(self):
        self.assertTrue(stage_music.music_current(dict(seed=1, needed=170.0, silent_from=None, tries=2), 156.4))

    def test_within_tolerance(self):
        self.assertTrue(stage_music.music_current(dict(seed=1, needed=156.0, silent_from=None, tries=1), 156.4))

    def test_made_for_shorter(self):
        self.assertFalse(stage_music.music_current(dict(seed=1, needed=150.0, silent_from=None, tries=1), 156.4))

    def test_silent_record_still_counts(self):
        self.assertTrue(stage_music.music_current(dict(seed=1, needed=156.4, silent_from=140.2, tries=5), 156.4))


class NeededSeconds(unittest.TestCase):
    def test_longest_language(self):
        ep = dict(music={"seconds": 10})
        self.assertEqual(stage_music.needed_seconds(ep, {"en": dict(seconds=120.5), "tr": dict(seconds=131.2)}), 131.2)

    def test_no_timeline_yet(self):
        self.assertEqual(stage_music.needed_seconds(dict(music={"seconds": 10}), {}), 10)


if __name__ == "__main__":
    unittest.main()
