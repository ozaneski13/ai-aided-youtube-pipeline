"""The visual check stage (plan 5.7): rejected seeds steer the stills and clips stages, the rounds of judging and
remaking, and the verdict the check stage reads. Fakes stand in for the judge and the remaking: no GPU, no models.
Run with .venv-comfy."""
import json
import os
import shutil
import sys
import unittest
from pathlib import Path

from PIL import Image
from PIL.PngImagePlugin import PngInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402
import stage_i2v  # noqa: E402
import stage_images  # noqa: E402
import stage_visual  # noqa: E402

TMP = common.ROOT / ".cache" / "test_tmp" / "visual"
TAG = "Polished realistic digital animation. "
SHOT = {"id": "s1", "i2v": "Leaves move.", "i2v_seed": 42}


def picture(path, prompt, seed):
    path.parent.mkdir(parents=True, exist_ok=True)
    info = PngInfo()
    info.add_text("prompt", json.dumps({"1": {"inputs": {"text": prompt, "seed": seed}}}))
    Image.new("RGB", (8, 8), (40, 80, 120)).save(path, pnginfo=info)


class Temp(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        TMP.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)


class Rejects(Temp):
    def test_missing_file_is_empty(self):
        self.assertEqual(common.read_rejects(TMP), {"stills": {}, "clips": {}, "clips_off": []})

    def test_round_trip(self):
        common.write_rejects(TMP, {"stills": {"a": [1]}, "clips": {}, "clips_off": ["b"]})
        self.assertEqual(common.read_rejects(TMP)["stills"], {"a": [1]})
        self.assertEqual(common.read_rejects(TMP)["clips_off"], ["b"])


class StillSeeds(Temp):
    def job(self, rejected=()):
        return dict(id="s1", kind="shot", prompt="A hall.", refs=[], out=TMP / "s1.png", seed=100, rejected=set(rejected))

    def test_three_seeds_skip_rejected(self):
        self.assertEqual(stage_images.shot_seeds(self.job()), [100, 101, 102])
        self.assertEqual(stage_images.shot_seeds(self.job([100, 101])), [102, 103, 104])

    def test_rejected_picture_is_not_current(self):
        picture(TMP / "s1.png", "A hall.", 100)
        job = self.job()
        self.assertTrue(stage_images.still_current(job, {"s1": job}))
        job = self.job([100])
        self.assertFalse(stage_images.still_current(job, {"s1": job}))

    def test_picture_from_a_later_seed_is_current(self):
        picture(TMP / "s1.png", "A hall.", 103)
        job = self.job([100, 101])
        self.assertTrue(stage_images.still_current(job, {"s1": job}))
        self.assertEqual(stage_images.picture_seed(job), 103)

    def test_build_jobs_reads_the_rejects(self):
        ep = common.load_episode("vows", "s01e01")
        rd = common.run_path(ep["key"])
        old = rd / "qa" / "rejects.json"
        if old.exists():
            self.skipTest("the real episode has rejects")
        jobs = {j["id"]: j for j in stage_images.build_jobs(ep)}
        self.assertTrue(all(j["rejected"] == set() for j in jobs.values() if j["kind"] == "shot"))


class ClipSeeds(Temp):
    def setUp(self):
        super().setUp()
        (TMP / "stills").mkdir()
        (TMP / "clips").mkdir()
        (TMP / "stills" / "s1.png").write_bytes(b"still")

    def record(self, seed):
        path = TMP / "clips" / "s1.json"
        common.write_json(path, dict(frames=49, seconds=1.0, prompt=SHOT["i2v"], seed=seed, style_tag=TAG))
        later = os.stat(TMP / "stills" / "s1.png").st_mtime_ns + 10 ** 9
        os.utime(path, ns=(later, later))

    def test_rejected_seed_moves_on(self):
        self.assertEqual(stage_i2v.clip_seed(SHOT), 42)
        self.assertEqual(stage_i2v.clip_seed(SHOT, {42}), 43)
        self.assertEqual(stage_i2v.clip_seed(SHOT, {42, 43}), 44)

    def test_rejected_clip_is_not_current(self):
        self.record(42)
        self.assertTrue(stage_i2v.clip_current(TMP, SHOT, TAG))
        common.write_rejects(TMP, {"stills": {}, "clips": {"s1": [42]}, "clips_off": []})
        self.assertFalse(stage_i2v.clip_current(TMP, SHOT, TAG))
        self.record(43)
        self.assertTrue(stage_i2v.clip_current(TMP, SHOT, TAG))

    def test_clip_turned_off_is_never_current(self):
        self.record(42)
        common.write_rejects(TMP, {"stills": {}, "clips": {}, "clips_off": ["s1"]})
        self.assertFalse(stage_i2v.clip_current(TMP, SHOT, TAG))


class World:
    """A fake episode: stills and clips with a seed each; `bad` says which (kind, id, seed) the judge flags.
    remake() gives every item whose seed was rejected the next free seed, as the real stages would."""

    def __init__(self, rd, stills, clips, bad):
        self.rd, self.bad = rd, set(bad)
        self.seeds = {("still", s): 100 for s in stills}
        self.seeds.update({("clip", c): 200 for c in clips})
        self.judged, self.remakes, self.judges_made = [], 0, 0
        self.unreadable = {}  # (kind, id) -> how many replies in a row cannot be read
        for key in self.seeds:
            self.write(key)

    def path(self, key):
        return self.rd / ("%s_%s.bin" % key)

    def write(self, key):
        """Each write is one second later than the last, so a remade file always looks newer."""
        self.clock = getattr(self, "clock", 1_700_000_000 * 10 ** 9) + 10 ** 9
        self.path(key).write_text("%s %d" % (key, self.seeds[key]))
        os.utime(self.path(key), ns=(self.clock, self.clock))

    def collect(self, ep):
        rj = common.read_rejects(self.rd)
        out = []
        for (kind, sid), seed in sorted(self.seeds.items()):
            if kind == "clip" and sid in rj["clips_off"]:
                continue
            if seed in rj["stills" if kind == "still" else "clips"].get(sid, []):
                raise RuntimeError("%s %s: present seed %d is rejected (the real stage finds no current file)"
                                   % (kind, sid, seed))
            out.append(dict(key="%s:%s" % (kind, sid), kind=kind, id=sid, images=[str(self.path((kind, sid)))],
                            files=[self.path((kind, sid))], seed=seed))
        return out

    def make_judge(self):
        world = self
        world.judges_made += 1

        class Judge:
            def judge(self, images, note=None, max_new_tokens=None):
                key = tuple(Path(images[0]).stem.split("_", 1))
                world.judged.append(key)
                if world.unreadable.get(key, 0) > 0:
                    world.unreadable[key] -= 1
                    return dict(defect=True, score=1.0, reason="unparseable")
                flagged = (key[0], key[1], world.seeds[key]) in world.bad
                return dict(defect=flagged, score=0.95, reason="bad" if flagged else "")

            def close(self):
                pass
        return Judge()

    def remake(self, ep):
        self.remakes += 1
        rj = common.read_rejects(self.rd)
        for (kind, sid), seed in list(self.seeds.items()):
            rejected = rj["stills" if kind == "still" else "clips"].get(sid, [])
            stale = seed in rejected or (kind == "clip" and ("still", sid) in self.seeds and
                                         self.path(("still", sid)).stat().st_mtime_ns > self.path((kind, sid)).stat().st_mtime_ns)
            if stale:
                nxt = seed
                while nxt in rejected or nxt == seed:
                    nxt += 1
                self.seeds[(kind, sid)] = nxt
                self.write((kind, sid))


class Rounds(Temp):
    def run_world(self, world, rounds=3):
        holder = stage_visual.JudgeHolder(world.make_judge)
        code = stage_visual.run({"key": "t/e"}, TMP, holder, world.collect, world.remake, rounds)
        holder.close()
        return code, common.read_json(TMP / "qa" / "visual.json"), common.read_rejects(TMP)

    def test_all_clean_one_round(self):
        w = World(TMP, ["a", "b"], ["a"], bad=[])
        code, verdict, rj = self.run_world(w)
        self.assertEqual(code, 0)
        self.assertTrue(verdict["passed"])
        self.assertEqual(w.remakes, 0)
        self.assertEqual(len(w.judged), 3)
        self.assertEqual(rj["stills"], {})

    def test_bad_still_remade_once(self):
        w = World(TMP, ["a", "b"], [], bad=[("still", "a", 100)])
        code, verdict, rj = self.run_world(w)
        self.assertTrue(verdict["passed"])
        self.assertEqual(w.remakes, 1)
        self.assertEqual(rj["stills"], {"a": [100]})
        self.assertEqual(w.seeds[("still", "a")], 101)

    def test_still_bad_every_time_is_kept_after_three_seeds(self):
        """It need not be perfect. A shot flagged on every seed (often a false flag on what the prompt asked
        for, such as spilled champagne) is kept and listed; it does not stop the episode."""
        w = World(TMP, ["a"], [], bad=[("still", "a", s) for s in range(100, 110)])
        code, verdict, rj = self.run_world(w)
        self.assertEqual(code, 0)
        self.assertTrue(verdict["passed"])
        self.assertEqual([k["id"] for k in verdict["kept"]], ["a"])
        self.assertEqual(w.remakes, 2)
        self.assertEqual(rj["stills"]["a"], [100, 101], "the third seed is kept, not rejected")
        self.assertEqual(w.seeds[("still", "a")], 102)

    def test_kept_still_is_not_judged_or_remade_again(self):
        w = World(TMP, ["a"], [], bad=[("still", "a", s) for s in range(100, 110)])
        self.run_world(w)
        w.judged.clear()
        _, verdict, _ = self.run_world(w)
        self.assertEqual(w.judged, [])
        self.assertEqual(w.remakes, 2)
        self.assertEqual([k["id"] for k in verdict["kept"]], ["a"])

    def test_bad_clip_remade_once_then_turned_off(self):
        w = World(TMP, ["a"], ["a"], bad=[("clip", "a", 200), ("clip", "a", 201)])
        code, verdict, rj = self.run_world(w)
        self.assertTrue(verdict["passed"])
        self.assertEqual(rj["clips"]["a"], [200])
        self.assertEqual(rj["clips_off"], ["a"])
        self.assertEqual(w.remakes, 1)

    def test_clip_of_a_bad_still_keeps_its_seed(self):
        w = World(TMP, ["a"], ["a"], bad=[("still", "a", 100), ("clip", "a", 200)])
        code, verdict, rj = self.run_world(w)
        self.assertTrue(verdict["passed"])
        self.assertEqual(rj["clips"], {})
        self.assertEqual(rj["clips_off"], [])

    def test_clip_bad_in_the_last_round_is_turned_off(self):
        w = World(TMP, ["a"], ["a"], bad=[("clip", "a", 200)])
        code, verdict, rj = self.run_world(w, rounds=1)
        self.assertTrue(verdict["passed"])
        self.assertEqual(rj["clips_off"], ["a"])

    def test_unreadable_reply_is_asked_again(self):
        w = World(TMP, ["a"], ["a"], bad=[])
        w.unreadable[("clip", "a")] = 1
        code, verdict, rj = self.run_world(w)
        self.assertTrue(verdict["passed"])
        self.assertEqual(w.judged.count(("clip", "a")), 2)
        self.assertEqual(rj["clips_off"], [])
        self.assertEqual(verdict["kept"], [])

    def test_clip_unreadable_twice_is_not_turned_off(self):
        """2026-12-07: s01e01's clip b23a was turned off on two replies the judge gave that could not be read."""
        w = World(TMP, ["a"], ["a"], bad=[])
        w.unreadable[("clip", "a")] = 2
        code, verdict, rj = self.run_world(w)
        self.assertTrue(verdict["passed"])
        self.assertEqual(rj, {"stills": {}, "clips": {}, "clips_off": []})
        self.assertEqual(w.remakes, 0)
        self.assertEqual(verdict["kept"], [dict(id="a", kind="clip", seed=200,
                                                reason="no verdict: the judge's reply could not be read twice")])

    def test_unchanged_items_are_not_judged_again(self):
        w = World(TMP, ["a", "b"], [], bad=[])
        self.run_world(w)
        w.judged.clear()
        self.run_world(w)
        self.assertEqual(w.judged, [])
        self.assertEqual(w.judges_made, 1, "no model is loaded when nothing needs judging")

    def test_verdict_names_the_files(self):
        w = World(TMP, ["a"], [], bad=[])
        _, verdict, _ = self.run_world(w)
        self.assertEqual(list(verdict["files"]), ["still_a.bin"])


class VisualVerdict(Temp):
    def setUp(self):
        super().setUp()
        self.world = World(TMP, ["a"], [], bad=[])
        holder = stage_visual.JudgeHolder(self.world.make_judge)
        stage_visual.run({"key": "t/e"}, TMP, holder, self.world.collect, self.world.remake, 3)

    def test_passes(self):
        ok, detail, kept = stage_visual.verdict_ok(TMP)
        self.assertTrue(ok, detail)
        self.assertEqual(kept, [])

    def test_missing_verdict_fails(self):
        os.remove(TMP / "qa" / "visual.json")
        self.assertFalse(stage_visual.verdict_ok(TMP)[0])

    def test_file_changed_after_the_check_fails(self):
        p = TMP / "still_a.bin"
        later = os.stat(p).st_mtime_ns + 10 ** 9
        os.utime(p, ns=(later, later))
        ok, detail, _ = stage_visual.verdict_ok(TMP)
        self.assertFalse(ok)
        self.assertIn("still_a.bin", detail)

    def test_kept_still_passes_with_its_reason(self):
        v = common.read_json(TMP / "qa" / "visual.json")
        v.update(kept=[dict(id="a", seed=102, reason="a second head")])
        common.write_json(TMP / "qa" / "visual.json", v)
        ok, detail, kept = stage_visual.verdict_ok(TMP)
        self.assertTrue(ok)
        self.assertEqual(kept, ["a: a second head"])


class ClipPicks(unittest.TestCase):
    def test_four_frames_across_the_used_part(self):
        frames = ["f%d" % i for i in range(97)]
        self.assertEqual(stage_visual.clip_picks(frames, 40), ["f0", "f13", "f26", "f39"])
        self.assertEqual(stage_visual.clip_picks(frames, 200), ["f0", "f32", "f64", "f96"])


if __name__ == "__main__":
    unittest.main()
