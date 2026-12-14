"""Night run: several episodes stage by stage, one model load per stage, resumable, one failure does not stop the
rest, and a report per night. Everything runs against the tiny fixture series; ComfyUI is replaced by a fake that
writes pictures carrying the graph it was given, as the real one does. Run with .venv-comfy."""
import datetime
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image, PngImagePlugin

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import comfy_client  # noqa: E402
import common  # noqa: E402
import morning_run  # noqa: E402
import night_run  # noqa: E402
import stage_images  # noqa: E402
from test_fixture_series import ENV, RUNS, fake_speech, fake_stills  # noqa: E402

OUT = common.ROOT / ".cache" / "test_tmp" / "fake_comfy"


class FakeComfy:
    starts = 0

    def __init__(self, log_path):
        self.n = 0

    def start(self):
        FakeComfy.starts += 1

    def stop(self):
        pass

    def put_input(self, src, name):
        return name

    def run_resilient(self, graph, **kw):
        OUT.mkdir(parents=True, exist_ok=True)
        self.n += 1
        path = OUT / ("pic_%d_%d.png" % (FakeComfy.starts, self.n))
        info = PngImagePlugin.PngInfo()
        info.add_text("prompt", json.dumps(graph))
        noise = np.random.default_rng(self.n).integers(0, 255, (96, 64, 3), dtype=np.uint8)
        Image.fromarray(noise).save(path, pnginfo=info)
        return {"save": [str(path)]}


class EachEpisode(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, ENV)
        self.env.start()
        shutil.rmtree(RUNS, ignore_errors=True)
        RUNS.mkdir(parents=True)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(RUNS, ignore_errors=True)

    def test_one_failure_does_not_stop_the_others(self):
        seen = []

        def work(ep):
            seen.append(ep["id"])
            if ep["id"] == "t01e01":
                raise RuntimeError("boom")
            return 0

        results = RUNS / "r.json"
        code = common.for_each_episode("tiny", ["t01e01", "t01e02"], work, results)
        self.assertEqual(code, 1)
        self.assertEqual(seen, ["t01e01", "t01e02"])
        r = common.read_json(results)
        self.assertFalse(r["t01e01"]["ok"])
        self.assertIn("boom", r["t01e01"]["error"])
        self.assertTrue(r["t01e02"]["ok"])

    def test_non_zero_return_is_a_failure(self):
        r = RUNS / "r.json"
        self.assertEqual(common.for_each_episode("tiny", ["t01e01"], lambda ep: 1, r), 1)
        self.assertFalse(common.read_json(r)["t01e01"]["ok"])


class StillsForSeveralEpisodes(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, ENV)
        self.env.start()
        shutil.rmtree(RUNS, ignore_errors=True)
        shutil.rmtree(OUT, ignore_errors=True)
        FakeComfy.starts = 0

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(RUNS, ignore_errors=True)
        shutil.rmtree(OUT, ignore_errors=True)

    def run_images(self):
        with mock.patch.object(comfy_client, "ComfyServer", FakeComfy), \
                mock.patch.object(sys, "argv", ["stage_images.py", "tiny", "t01e01", "t01e02"]):
            return stage_images.main()

    def test_one_server_for_two_episodes_and_shared_refs(self):
        self.assertEqual(self.run_images(), 0)
        self.assertEqual(FakeComfy.starts, 1)
        refs = sorted(p.name for p in (RUNS / "tiny" / "refs").glob("*.png"))
        self.assertEqual(refs, ["hall.png", "kim.png", "kim@coat.png", "lab.png", "roof.png"])
        self.assertTrue((RUNS / "tiny" / "t01e01" / "stills" / "b02a.png").exists())
        self.assertTrue((RUNS / "tiny" / "t01e02" / "stills" / "b01a.png").exists())
        made = [r["count"] for r in common.read_json(RUNS / "tiny" / "t01e02" / "timings.json")]
        self.assertEqual(made, [2])

    def test_second_run_starts_no_server(self):
        self.run_images()
        self.run_images()
        self.assertEqual(FakeComfy.starts, 1)


class NightRun(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, dict(ENV, AIDIZI_CONTROL=str(RUNS / "control")))
        self.env.start()
        shutil.rmtree(RUNS, ignore_errors=True)
        self.ep = common.load_episode("tiny", "t01e01")
        fake_speech(self.ep["key"], self.ep)
        fake_stills(self.ep["key"], self.ep)
        rd = common.run_dir(self.ep["key"])
        common.run_quiet(["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", "sine=frequency=330:duration=12",
                          "-c:a", "flac", rd / "music.flac"])
        common.write_json(rd / "music.json", dict(seed=1, needed=12.0, silent_from=None, tries=1))

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(RUNS, ignore_errors=True)

    def test_night_name(self):
        self.assertEqual(night_run.night_name(datetime.datetime(2026, 12, 7, 3, 0)), "2026-12-06")
        self.assertEqual(night_run.night_name(datetime.datetime(2026, 12, 6, 23, 0)), "2026-12-06")

    def test_next_episodes(self):
        self.assertEqual(night_run.next_episodes("tiny", 1), ["t01e01"])
        for lang in ("en", "tr"):
            common.write_json(common.run_dir("tiny/t01e01", lang, "check") / "report.json", dict(failed=[]))
        self.assertEqual(night_run.next_episodes("tiny", 3), ["t01e02"])

    def test_check_needs_every_language(self):
        self.assertFalse(night_run.check_passed("tiny", "t01e01"))
        common.write_json(common.run_dir("tiny/t01e01", "en", "check") / "report.json", dict(failed=[]))
        self.assertFalse(night_run.check_passed("tiny", "t01e01"))
        common.write_json(common.run_dir("tiny/t01e01", "tr", "check") / "report.json", dict(failed=["loudness"]))
        self.assertFalse(night_run.check_passed("tiny", "t01e01"))
        common.write_json(common.run_dir("tiny/t01e01", "tr", "check") / "report.json", dict(failed=[], notes=["n"]))
        self.assertTrue(night_run.check_passed("tiny", "t01e01"))
        summary = night_run.episode_summary("tiny", "t01e01", "2000-01-01 00:00:00")
        self.assertEqual(summary["check"], "passed (1 notes: tr: n)")

    def test_failure_isolated_report_and_resume(self):
        args = ["tiny", "t01e01", "t01e02", "--stages", "timeline,render", "--night", "n1"]
        self.assertEqual(night_run.main(args), 1)
        report = common.read_json(RUNS / "tiny" / "nights" / "n1.json")
        attempt = report["attempts"][0]
        timeline, render = attempt["stages"]
        self.assertEqual(timeline["stage"], "timeline")
        self.assertTrue(timeline["results"]["t01e01"]["ok"])
        self.assertFalse(timeline["results"]["t01e02"]["ok"])
        self.assertIn("no speech yet", timeline["results"]["t01e02"]["error"])
        self.assertEqual(render["episodes"], ["t01e01"])
        self.assertTrue(render["results"]["t01e01"]["ok"])
        out = attempt["episodes_out"]["t01e01"]
        self.assertTrue(out["videos"]["en"].endswith("t01e01_en.mp4"))
        self.assertTrue(out["videos"]["tr"].endswith("t01e01_tr.mp4"))
        self.assertEqual(out["check"], "en: not run; tr: not run")
        self.assertIn("render.picture", [m["stage"] for m in attempt["episodes_out"]["t01e01"]["made"]])
        md = (RUNS / "tiny" / "nights" / "n1.md").read_text(encoding="utf-8")
        self.assertIn("| render |", md)
        self.assertIn("t01e02: ", md)

        night_run.main(args)
        report = common.read_json(RUNS / "tiny" / "nights" / "n1.json")
        self.assertEqual(len(report["attempts"]), 2)
        again = report["attempts"][1]["episodes_out"]["t01e01"]["made"]
        self.assertNotIn("render.picture", [m["stage"] for m in again])

    def test_unknown_stage_refused(self):
        with self.assertRaises(SystemExit):
            night_run.main(["tiny", "t01e01", "--stages", "stills,dance"])


class NightLockAndPause(unittest.TestCase):
    """The morning lock keeps a manual night run and the morning run off the GPU together; PAUSE_ALL stops between
    stages. Stages are replaced by a fake that records what ran."""

    def setUp(self):
        shutil.rmtree(RUNS, ignore_errors=True)
        RUNS.mkdir(parents=True)
        self.control = RUNS / "control"
        self.control.mkdir()
        self.env = mock.patch.dict(os.environ, dict(ENV, AIDIZI_CONTROL=str(self.control)))
        self.env.start()
        self.lock = RUNS / "morning.lock"
        self.ran = []
        self.pause_after = None
        self.stage = mock.patch.object(night_run, "run_stage", self.fake_stage)
        self.stage.start()

    def tearDown(self):
        self.stage.stop()
        self.env.stop()
        shutil.rmtree(RUNS, ignore_errors=True)

    def fake_stage(self, script, venv, slug, episodes, results_path, log_path):
        self.ran.append(script)
        if script == self.pause_after:
            (self.control / "PAUSE_ALL").write_text("", encoding="utf-8")
        return 0, {e: dict(ok=True) for e in episodes}

    def night(self):
        return night_run.main(["tiny", "t01e01", "--stages", "timeline,render", "--night", "n1"])

    def hold(self, pid):
        common.write_json(self.lock, morning_run.lock_record(pid))

    def test_lock_of_a_reused_pid_is_taken(self):
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            rec = morning_run.lock_record(other.pid)
            common.write_json(self.lock, dict(rec, created=rec["created"] + 1))
            self.assertEqual(self.night(), 0)
        finally:
            other.kill()
            other.wait()
        self.assertEqual(self.ran, ["stage_timeline.py", "stage_render.py"])
        self.assertFalse(self.lock.exists())

    def test_lock_held_by_another_live_process(self):
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            self.hold(other.pid)
            self.assertEqual(self.night(), 0)
        finally:
            other.kill()
            other.wait()
        self.assertEqual(self.ran, [])
        self.assertFalse((RUNS / "tiny" / "nights" / "n1.json").exists())
        self.assertEqual(common.read_json(self.lock)["pid"], other.pid)

    def test_stale_lock_taken_and_released(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        common.write_json(self.lock, {"pid": dead.pid, "created": 1, "started": "x"})
        seen = []
        real = self.fake_stage

        def stage(*a):
            seen.append(common.read_json(self.lock)["pid"])
            return real(*a)

        with mock.patch.object(night_run, "run_stage", stage):
            self.assertEqual(self.night(), 0)
        self.assertEqual(self.ran, ["stage_timeline.py", "stage_render.py"])
        self.assertEqual(seen, [os.getpid(), os.getpid()])
        self.assertFalse(self.lock.exists())

    def test_runs_under_the_morning_run_that_holds_the_lock(self):
        self.hold(os.getppid())
        self.assertEqual(self.night(), 0)
        self.assertEqual(self.ran, ["stage_timeline.py", "stage_render.py"])
        self.assertEqual(common.read_json(self.lock)["pid"], os.getppid())

    def test_runs_under_the_lock_owner_named_in_its_environment(self):
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            self.hold(other.pid)
            owner = "%d:%d" % (other.pid, common.read_json(self.lock)["created"])
            with mock.patch.dict(os.environ, {"AIDIZI_LOCK_OWNER": owner}), \
                    mock.patch.object(night_run, "ancestors", lambda: []):
                self.assertEqual(self.night(), 0)
            self.assertEqual(self.ran, ["stage_timeline.py", "stage_render.py"])
            self.assertEqual(common.read_json(self.lock)["pid"], other.pid)
            self.ran.clear()
            with mock.patch.dict(os.environ, {"AIDIZI_LOCK_OWNER": "%d:1" % other.pid}):
                self.assertEqual(self.night(), 0)
            self.assertEqual(self.ran, [])
        finally:
            other.kill()
            other.wait()

    def test_morning_run_is_an_ancestor_of_its_child(self):
        code = "import sys; sys.path.insert(0, %r); import night_run; print(night_run.ancestors())" % str(common.ROOT / "scripts")
        out = subprocess.check_output([sys.executable, "-c", code], text=True)
        self.assertIn(os.getpid(), eval(out))

    def test_pause_all_between_stages(self):
        self.pause_after = "stage_timeline.py"
        self.assertEqual(self.night(), 0)
        self.assertEqual(self.ran, ["stage_timeline.py"])
        attempt = common.read_json(RUNS / "tiny" / "nights" / "n1.json")["attempts"][0]
        self.assertEqual([st["stage"] for st in attempt["stages"]], ["timeline"])
        self.assertIn("paused", attempt["paused"])
        self.assertIsNotNone(attempt["ended"])
        self.assertIn("paused", (RUNS / "tiny" / "nights" / "n1.md").read_text(encoding="utf-8"))
        self.assertFalse(self.lock.exists())


if __name__ == "__main__":
    unittest.main()
