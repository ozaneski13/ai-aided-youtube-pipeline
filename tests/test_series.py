"""A series is a unit: its own folder holds everything that belongs to it, an episode file is read on top of
its series file, and no series-specific text lives in the code. Standard library only."""
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "series"


class LoadEpisode(unittest.TestCase):
    def test_episode_read_on_top_of_series(self):
        ep = common.load_episode("vows", "s01e01")
        series = common.load_series("vows")
        self.assertEqual(ep["style"], series["style"])
        self.assertEqual(ep["clip_style_tag"], series["clip_style_tag"])
        self.assertEqual(ep["voices"], series["voices"])
        self.assertEqual(ep["id"], "s01e01")
        self.assertEqual(ep["slug"], "vows")
        self.assertEqual(ep["key"], "vows/s01e01")
        self.assertEqual(len(ep["beats"]), 24)

    def test_l1_look(self):
        ep = common.load_episode("vows", "s01e01")
        self.assertTrue(ep["style"].startswith("Cinematic polished digital illustration with realistic proportions"))
        self.assertEqual(ep["clip_style_tag"], "Polished realistic digital animation. ")

    def test_episode_adds_to_series_tables(self):
        series = dict(style="S", voices={"ann": {"a": 1}}, characters={"ann": {"look": "x"}}, locations={"hall": {}},
                      music={"tags": "piano", "bpm": 60})
        episode = dict(id="e1", characters={"bob": {"look": "y"}}, music={"seed": 7},
                       beats=[dict(id="b1", speaker="ann", shots=[dict(id="b1a")])])
        ep = common.merge_episode(series, episode)
        self.assertEqual(set(ep["characters"]), {"ann", "bob"})
        self.assertEqual(ep["music"], {"tags": "piano", "bpm": 60, "seed": 7})
        self.assertEqual(ep["style"], "S")
        self.assertEqual(series["characters"], {"ann": {"look": "x"}})

    def test_episode_style_overrides(self):
        ep = common.merge_episode(dict(style="S"), dict(style="T", beats=[]))
        self.assertEqual(ep["style"], "T")

    def test_series_root_from_environment(self):
        with mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(FIXTURES), "AIDIZI_RUNS": "C:/x/runs"}):
            ep = common.load_episode("tiny", "t01e01")
            self.assertEqual(ep["key"], "tiny/t01e01")
            self.assertEqual(common.runs_root(), Path("C:/x/runs"))
        self.assertEqual(common.runs_root(), common.ROOT / "runs")

    def test_run_folders(self):
        with mock.patch.dict(os.environ, {"AIDIZI_RUNS": str(common.ROOT / ".cache" / "test_tmp" / "series_dirs")}):
            self.assertEqual(common.run_dir("vows/s01e01", "clips"), common.runs_root() / "vows" / "s01e01" / "clips")
            self.assertEqual(common.series_dir("vows", "refs"), common.runs_root() / "vows" / "refs")
        import shutil
        shutil.rmtree(common.ROOT / ".cache" / "test_tmp" / "series_dirs", ignore_errors=True)

    def test_episodes_listed_in_order(self):
        self.assertEqual(common.list_episodes("tiny", FIXTURES), ["t01e01", "t01e02"])

    def test_episodes_listed_by_number_not_name(self):
        import shutil
        root = common.ROOT / ".cache" / "test_tmp" / "list_order"
        shutil.rmtree(root, ignore_errors=True)
        for ep_id in ("s01e100", "s01e11", "s01e03", "s01e02"):
            (root / "x" / "episodes" / ep_id).mkdir(parents=True)
            (root / "x" / "episodes" / ep_id / "episode.json").write_text("{}", encoding="utf-8")
        try:
            self.assertEqual(common.list_episodes("x", root), ["s01e02", "s01e03", "s01e11", "s01e100"])
        finally:
            shutil.rmtree(root, ignore_errors=True)


class NothingSeriesSpecificInCode(unittest.TestCase):
    def test_scripts_name_no_series(self):
        words = set()
        for slug in ("vows",):
            s = common.load_series(slug)
            words |= {s["series"], s["style"][:40], s["clip_style_tag"].strip()}
            words |= set(s["characters"]) | set(s["locations"]) | set(s["voices"])
        words.add("painterly")
        hits = []
        for py in sorted((common.ROOT / "scripts").glob("*.py")):
            text = py.read_text(encoding="utf-8")
            for w in words:
                if re.search(r"\b%s\b" % re.escape(w), text, flags=re.IGNORECASE):
                    hits.append("%s: %s" % (py.name, w))
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
