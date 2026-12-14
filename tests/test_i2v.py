"""F4c: a motion clip is current only if it was made from the shot's present prompt, seed and still.
Run with .venv-comfy. The real clips are only read."""
import os
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from comfy_client import pipeline_config  # noqa: E402
from common import ROOT, load_episode, read_rejects, read_timelines, run_dir, run_path, write_json  # noqa: E402
import stage_i2v  # noqa: E402

TMP = ROOT / ".cache" / "test_tmp" / "i2v"
SHOT = {"id": "s1", "i2v": "Leaves move. The camera holds still.", "i2v_seed": 42}
TAG = "Polished realistic digital animation. "


class ClipCurrent(unittest.TestCase):
    def setUp(self):
        (TMP / "stills").mkdir(parents=True, exist_ok=True)
        (TMP / "clips").mkdir(parents=True, exist_ok=True)
        (TMP / "stills" / "s1.png").write_bytes(b"still")
        self.record(prompt=SHOT["i2v"], seed=42, style_tag=TAG)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def record(self, **kw):
        path = TMP / "clips" / "s1.json"
        write_json(path, dict(frames=49, seconds=1.0, **kw))
        later = os.stat(TMP / "stills" / "s1.png").st_mtime_ns + 10 ** 9
        os.utime(path, ns=(later, later))

    def test_current(self):
        self.assertTrue(stage_i2v.clip_current(TMP, SHOT, TAG))

    def test_no_record(self):
        os.remove(TMP / "clips" / "s1.json")
        self.assertFalse(stage_i2v.clip_current(TMP, SHOT, TAG))

    def test_prompt_edited(self):
        self.assertFalse(stage_i2v.clip_current(TMP, dict(SHOT, i2v="Leaves move. Slow push-in."), TAG))

    def test_i2v_removed(self):
        shot = dict(SHOT)
        del shot["i2v"]
        self.assertFalse(stage_i2v.clip_current(TMP, shot, TAG))

    def test_other_seed(self):
        self.assertFalse(stage_i2v.clip_current(TMP, dict(SHOT, i2v_seed=43), TAG))

    def test_default_seed(self):
        shot = dict(SHOT)
        del shot["i2v_seed"]
        self.assertFalse(stage_i2v.clip_current(TMP, shot, TAG))
        self.record(prompt=SHOT["i2v"], seed=stage_i2v.clip_seed(shot), style_tag=TAG)
        self.assertTrue(stage_i2v.clip_current(TMP, shot, TAG))

    def test_style_tag_changed(self):
        self.assertFalse(stage_i2v.clip_current(TMP, SHOT, "Soft painterly animation. "))

    def test_record_without_style_tag(self):
        self.record(prompt=SHOT["i2v"], seed=42)
        self.assertFalse(stage_i2v.clip_current(TMP, SHOT, TAG))

    def test_prompt_is_tag_then_motion(self):
        ep = dict(clip_style_tag=TAG)
        self.assertEqual(stage_i2v.clip_prompt(ep, SHOT), TAG + SHOT["i2v"])

    def test_still_newer(self):
        later = os.stat(TMP / "clips" / "s1.json").st_mtime_ns + 10 ** 9
        os.utime(TMP / "stills" / "s1.png", ns=(later, later))
        self.assertFalse(stage_i2v.clip_current(TMP, SHOT, TAG))

    def test_clip_too_short_for_a_language(self):
        self.assertTrue(stage_i2v.clip_current(TMP, SHOT, TAG, frames=49))
        self.assertFalse(stage_i2v.clip_current(TMP, SHOT, TAG, frames=53))

    def test_clip_sized_for_the_longest_language(self):
        ep = dict(beats=[dict(id="b1", shots=[dict(SHOT, id="s1"), dict(id="s2")])])
        en = dict(shots=[dict(id="s1", start_f=0, end_f=60), dict(id="s2", start_f=60, end_f=90)])
        tr = dict(shots=[dict(id="s1", start_f=0, end_f=80), dict(id="s2", start_f=80, end_f=100)])
        self.assertEqual([(s["id"], s["slot"]) for s in stage_i2v.candidates(ep, [en])], [("s1", 60)])
        shot = stage_i2v.candidates(ep, [en, tr])[0]
        self.assertEqual(shot["slot"], 80)
        self.assertEqual(stage_i2v.clip_length(shot, 97), 81)
        self.assertEqual(stage_i2v.candidates(ep, [dict(shots=[dict(id="s2", start_f=0, end_f=9)])]), [])

    @unittest.skipUnless(run_path("vows/s01e01", "en", "timeline.json").exists(), "needs the produced runs/vows/s01e01 (not in git)")
    def test_existing_clips_current(self):
        ep = load_episode("vows", "s01e01")
        rd = run_dir(ep["key"])
        shots = {s["id"]: s for b in ep["beats"] for s in b["shots"]}
        off = read_rejects(rd)["clips_off"]
        made = sorted(p.stem for p in (rd / "clips").glob("*.json") if p.stem not in off)
        self.assertEqual(len(made) + len(off), 8, "clips turned off by the visual check show their stills")
        self.assertEqual([c for c in made if not stage_i2v.clip_current(rd, shots[c], ep["clip_style_tag"])], [])

    @unittest.skipUnless(run_path("vows/s01e01", "en", "timeline.json").exists(), "runs/vows not moved into en/ yet")
    def test_existing_clips_long_enough(self):
        """Read-only: no clip of the finished episodes is too short for its languages' timelines."""
        longest = pipeline_config()["wan"]["frames"]
        for ep_id in ("s01e01", "s01e02"):
            ep = load_episode("vows", ep_id)
            rd = run_dir(ep["key"])
            short = [s["id"] for s in stage_i2v.candidates(ep, list(read_timelines(ep).values()))
                     if (rd / "clips" / (s["id"] + ".json")).exists() and s["id"] not in read_rejects(rd)["clips_off"]
                     and not stage_i2v.clip_current(rd, s, ep["clip_style_tag"], stage_i2v.clip_length(s, longest))]
            self.assertEqual(short, [], ep_id)


if __name__ == "__main__":
    unittest.main()
