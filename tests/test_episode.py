"""F3: an episode file with a structural mistake is refused before any stage runs. Standard library only."""
import copy
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402


def episode():
    return dict(voices={"ann": {}, "bob": {}},
                beats=[dict(id="b1", speaker="ann", shots=[dict(id="b1a"), dict(id="b1b")]),
                       dict(id="b2", speaker="bob", shots=[dict(id="b2a")])])


class CheckEpisode(unittest.TestCase):
    def test_good_crafted(self):
        common.check_episode(episode())

    def test_every_problem_listed(self):
        ep = copy.deepcopy(episode())
        ep["beats"][0]["shots"][1]["id"] = "b2a"
        ep["beats"][1]["speaker"] = "carl"
        ep["beats"].append(dict(id="b3", speaker="ann", shots=[]))
        with self.assertRaises(ValueError) as cm:
            common.check_episode(ep)
        msg = str(cm.exception)
        for part in ("b3", "carl", "b2a"):
            self.assertIn(part, msg)

    def test_beat_without_shots(self):
        ep = episode()
        del ep["beats"][1]["shots"]
        self.assertRaisesRegex(ValueError, "b2", common.check_episode, ep)

    def test_load_episode_checks(self):
        ep = episode()
        ep["beats"][1]["speaker"] = "carl"
        with mock.patch.object(common.json, "loads", return_value=ep):
            self.assertRaisesRegex(ValueError, "carl", common.load_episode, "vows", "s01e01")

    def test_real_episode_passes(self):
        ep = common.load_episode("vows", "s01e01")
        common.check_episode(ep)


if __name__ == "__main__":
    unittest.main()
