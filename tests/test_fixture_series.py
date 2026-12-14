"""Done-check for the series unit: every stage that needs no model on the GPU runs against a second, tiny
fixture series (tests/fixtures/series/tiny) with no code change. Speech, stills, clips, music and the final
transcription check need models; for those the test feeds hand-made outputs or checks what would be asked.
Run with .venv-comfy; the timeline stage runs in .venv-tts as a separate process, like in production."""
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import unittest
import wave
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402
import compilation  # noqa: E402
import stage_i2v  # noqa: E402
import stage_images  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "series"
RUNS = common.ROOT / ".cache" / "test_tmp" / "fixture_runs"
ENV = {"AIDIZI_SERIES": str(FIXTURES), "AIDIZI_RUNS": str(RUNS)}


def fake_line(path_wav, seconds, sr=24000):
    n = int(seconds * sr)
    with wave.open(str(path_wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * 220 * i / sr))) for i in range(n)))


def fake_speech(key, ep):
    for lang in ep["languages"]:
        tts = common.run_dir(key, lang, "tts")
        for beat in ep["beats"]:
            text = common.text_for(ep, beat, lang)
            words = text.split()
            seconds = 0.4 * len(words) + 0.2
            fake_line(tts / (beat["id"] + ".wav"), seconds)
            tokens = [dict(t=w, start=round(0.4 * i, 2), end=round(0.4 * i + 0.35, 2)) for i, w in enumerate(words)]
            common.write_json(tts / (beat["id"] + ".json"), dict(id=beat["id"], speaker=beat["speaker"], text=text,
                                                                 tokens=tokens, duration=seconds, accepted=True, errors=0))


def fake_stills(key, ep):
    stills = common.run_dir(key, "stills")
    ids = [s["id"] for b in ep["beats"] for s in b["shots"]] + (["cover"] if ep.get("cover") else [])
    for k, sid in enumerate(ids):
        img = np.zeros((960, 540, 3), np.uint8)
        img[:, :, 0] = np.linspace(40, 200, 540, dtype=np.uint8)[None, :]
        img[:, :, 1] = 60 + 50 * k
        cv2.imwrite(str(stills / (sid + ".png")), img)


def run_stage(python, script, *args):
    env = dict(os.environ, **ENV)
    proc = subprocess.run([python, str(common.ROOT / "scripts" / script), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env, creationflags=common.NO_WINDOW)
    if proc.returncode != 0:
        raise AssertionError("%s failed:\n%s\n%s" % (script, proc.stdout[-2000:], proc.stderr[-2000:]))
    return proc.stdout


class FixtureSeries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        shutil.rmtree(RUNS, ignore_errors=True)
        cls.env = mock.patch.dict(os.environ, ENV)
        cls.env.start()
        cls.ep = common.load_episode("tiny", "t01e01")

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        shutil.rmtree(RUNS, ignore_errors=True)

    def test_still_prompts_use_the_series(self):
        jobs = {j["id"]: j for j in stage_images.build_jobs(self.ep)}
        self.assertEqual(set(jobs), {"kim", "kim@coat", "lab", "hall", "b01a", "b02a", "cover"})
        self.assertEqual(jobs["cover"]["out"], RUNS / "tiny" / "t01e01" / "stills" / "cover.png")
        self.assertIn("Close-up of the fixture keeper from image 1 in a small white fixture lab, startled.",
                      jobs["cover"]["prompt"])
        self.assertIn("no text or letters anywhere.", jobs["cover"]["prompt"])
        for job in jobs.values():
            self.assertTrue(job["prompt"].endswith("Flat pastel fixture style used only by the tests."), job)
        self.assertEqual(jobs["kim"]["out"], RUNS / "tiny" / "refs" / "kim.png")
        self.assertEqual(jobs["b01a"]["out"], RUNS / "tiny" / "t01e01" / "stills" / "b01a.png")
        self.assertIn("the fixture keeper from image 1", jobs["b01a"]["prompt"])

    def test_stills_for_every_language_timeline(self):
        key = self.ep["key"]
        try:
            common.write_json(common.run_dir(key, "en") / "timeline.json", dict(seconds=5.0, shots=[dict(id="b01a")]))
            shots = {j["id"] for j in stage_images.build_jobs(self.ep) if j["kind"] == "shot"}
            self.assertEqual(shots, {"b01a", "cover"})
            common.write_json(common.run_dir(key, "tr") / "timeline.json", dict(seconds=6.0, shots=[dict(id="b02a")]))
            shots = {j["id"] for j in stage_images.build_jobs(self.ep) if j["kind"] == "shot"}
            self.assertEqual(shots, {"b01a", "b02a", "cover"})
        finally:
            for lang in ("en", "tr"):
                (common.run_path(key, lang, "timeline.json")).unlink(missing_ok=True)

    def test_second_episode_adds_a_location_and_shares_refs(self):
        ep2 = common.load_episode("tiny", "t01e02")
        jobs = {j["id"]: j for j in stage_images.build_jobs(ep2)}
        self.assertEqual(jobs["roof"]["out"], RUNS / "tiny" / "refs" / "roof.png")
        self.assertEqual(jobs["kim"]["out"], RUNS / "tiny" / "refs" / "kim.png")

    def test_clip_prompt_uses_the_series_tag(self):
        shot = self.ep["beats"][0]["shots"][0]
        self.assertEqual(stage_i2v.clip_prompt(self.ep, shot), "Fixture motion tag. She breathes. The camera holds.")

    def test_timeline_and_render(self):
        key = self.ep["key"]
        fake_speech(key, self.ep)
        fake_stills(key, self.ep)
        rd = common.run_dir(key)
        common.run_quiet(["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", "sine=frequency=330:duration=12",
                          "-c:a", "flac", rd / "music.flac"])
        common.write_json(rd / "music.json", dict(seed=1, needed=12.0, silent_from=None, tries=1))
        run_stage(os.environ["PY_TTS"], "stage_timeline.py", "tiny", "t01e01")
        for lang in ("en", "tr"):
            timeline = common.read_json(rd / lang / "timeline.json")
            self.assertEqual([s["id"] for s in timeline["shots"]], ["b01a", "b02a"])
            self.assertAlmostEqual(timeline["end_card_seconds"], 1.0)
            self.assertTrue((rd / lang / "voice.wav").exists())
        self.assertFalse((rd / "timeline.json").exists())
        run_stage(sys.executable, "stage_render.py", "tiny", "t01e01", "--clip-upscale", "lanczos")
        for lang in ("en", "tr"):
            self.assertGreater((rd / lang / "render" / ("t01e01_%s.mp4" % lang)).stat().st_size, 10000)
            self.assertTrue((rd / lang / "render" / "base.mp4").exists())
            self.assertIn("render.final", [t["stage"] for t in common.read_json(rd / lang / "timings.json")])
        self.assertFalse((rd / "render").exists())
        subs = (rd / "en" / "render" / "subs.ass").read_text(encoding="utf-8")
        self.assertIn("Style: Cap,Segoe UI Black,78", subs)
        self.assertIn("TINY FIXTURE  ·  EPISODE 1", subs)
        self.assertIn("NEXT EPISODE\\N{\\fs70}SECOND FIXTURE", subs)
        self.assertIn("\\c&HA0FFA0&}THE LAB WAS QUIET", subs)
        self.assertIn("\\c&HA0A0FF&", subs)
        subs = (rd / "tr" / "render" / "subs.ass").read_text(encoding="utf-8")
        self.assertIn("MİNİK FİKSTÜR  ·  BÖLÜM 1", subs)
        self.assertIn("SONRAKİ BÖLÜM\\N{\\fs70}İKİNCİ FİKSTÜR", subs)
        self.assertIn("\\c&HA0FFA0&}LABORATUVAR SESSİZDİ", subs)
        self.assertNotIn("EPISODE", subs)
        # ruling 64: the final file opens on the last dialogue line (b02) over the cover, the hook on top
        for lang, hook in (("en", "TOO QUIET?"), ("tr", "FAZLA SESSİZ Mİ?")):
            meta = common.read_json(rd / lang / "render" / "opening.json")
            self.assertEqual((meta["beat"], meta["hook"]), ("b02", hook))
            self.assertIn(r"Hook,,0,0,0,,{\fscx135\fscy135\t(0,180,\fscx100\fscy100)}" + hook,
                          (rd / lang / "render" / "opening.ass").read_text(encoding="utf-8"))
            timeline = common.read_json(rd / lang / "timeline.json")
            final = rd / lang / "render" / ("t01e01_%s.mp4" % lang)
            self.assertAlmostEqual(compilation.probe_seconds(final), timeline["seconds"] + meta["seconds"], delta=0.1)
        self.assertFalse((common.ROOT / "runs" / "tiny").exists())


if __name__ == "__main__":
    unittest.main()
