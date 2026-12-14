"""F4b: a picture is current only if it was made from the job's prompt and seed, after its reference pictures.
Run with .venv-comfy. The real pictures are only read."""
import os
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from common import ROOT, load_episode, run_path  # noqa: E402
import stage_images  # noqa: E402

TMP = ROOT / ".cache" / "test_tmp" / "images"


class StillCurrent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs = {j["id"]: j for j in stage_images.build_jobs(load_episode("vows", "s01e01"))}

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    @unittest.skipUnless(run_path("vows/s01e01", "en", "timeline.json").exists(), "runs/vows not moved into en/ yet")
    def test_all_existing_pictures_current(self):
        self.assertEqual(len(self.jobs), 71)  # 14 sheets/plates + shots used by any language (b02b left tr 2026-12-06) + cover
        stale = [j for j in self.jobs.values() if not stage_images.still_current(self.jobs[j["id"]], self.jobs)]
        self.assertEqual([j["id"] for j in stale], [])

    def shot_with_refs(self):
        return next(j for j in self.jobs.values() if j["kind"] == "shot" and j["refs"])

    def test_altered_prompt(self):
        job = dict(self.shot_with_refs())
        job["prompt"] += " Rain falls."
        self.assertFalse(stage_images.still_current(job, self.jobs))

    def test_other_seed(self):
        job = dict(self.shot_with_refs())
        job["seed"] = stage_images.default_seed(job) + 3
        self.assertFalse(stage_images.still_current(job, self.jobs))

    def test_reference_out_of_date(self):
        job = self.shot_with_refs()
        jobs = dict(self.jobs)
        jobs[job["refs"][0]] = dict(jobs[job["refs"][0]], prompt="Another face.")
        self.assertFalse(stage_images.still_current(job, jobs))

    @unittest.skipUnless(run_path("vows/s01e01", "en", "timeline.json").exists(), "needs the produced runs/vows/s01e01 (not in git)")
    def test_reference_newer(self):
        TMP.mkdir(parents=True, exist_ok=True)
        job = self.shot_with_refs()
        jobs = dict(self.jobs)
        copy = dict(job, out=TMP / "shot.png")
        shutil.copy2(job["out"], copy["out"])
        ref_id = job["refs"][0]
        jobs[ref_id] = dict(jobs[ref_id], out=TMP / "ref.png")
        shutil.copy2(self.jobs[ref_id]["out"], jobs[ref_id]["out"])
        self.assertTrue(stage_images.still_current(copy, jobs))
        later = os.stat(copy["out"]).st_mtime_ns + 10 ** 9
        os.utime(jobs[ref_id]["out"], ns=(later, later))
        self.assertFalse(stage_images.still_current(copy, jobs))

    def test_missing_picture(self):
        job = dict(self.shot_with_refs(), out=TMP / "none.png")
        self.assertFalse(stage_images.still_current(job, self.jobs))


if __name__ == "__main__":
    unittest.main()
