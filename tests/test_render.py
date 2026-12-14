"""F2: the picture track is rebuilt when what it was made from changes. Run with .venv-comfy."""
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from common import ROOT  # noqa: E402
import stage_render  # noqa: E402

TMP = ROOT / ".cache" / "test_tmp" / "render"


class PictureKey(unittest.TestCase):
    def setUp(self):
        (TMP / "stills").mkdir(parents=True, exist_ok=True)
        (TMP / "clips").mkdir(parents=True, exist_ok=True)
        (TMP / "stills" / "s1.png").write_bytes(b"still one")
        (TMP / "stills" / "s2.png").write_bytes(b"still two")
        (TMP / "clips" / "s2.json").write_text('{"seed": 1, "prompt": "a"}', encoding="utf-8")
        self.timeline = dict(frames=96, shots=[dict(id="s1", beat="b1", start_f=0, end_f=48, move="hold"),
                                               dict(id="s2", beat="b1", start_f=48, end_f=96, move="drift")])

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def key(self, timeline=None):
        return stage_render.picture_key(TMP, timeline or self.timeline, "esrgan", {"s2"})

    def test_stable(self):
        self.assertEqual(self.key(), self.key())

    def test_still_rewritten(self):
        before = self.key()
        (TMP / "stills" / "s1.png").write_bytes(b"still one, made again")
        self.assertNotEqual(before, self.key())

    def test_shot_frames_changed(self):
        before = self.key()
        self.timeline["shots"][1]["end_f"] = 97
        self.timeline["frames"] = 97
        self.assertNotEqual(before, self.key())

    def test_clip_record_changed(self):
        before = self.key()
        (TMP / "clips" / "s2.json").write_text('{"seed": 2, "prompt": "a"}', encoding="utf-8")
        self.assertNotEqual(before, self.key())

    def test_upscale_changed(self):
        self.assertNotEqual(self.key(), stage_render.picture_key(TMP, self.timeline, "lanczos", {"s2"}))

    def test_tiny_render_uses_chosen_sources(self):
        rng = np.random.default_rng(1)
        for sid in ("s1", "s2"):
            cv2.imwrite(str(TMP / "stills" / (sid + ".png")), rng.integers(0, 255, (96, 54, 3), dtype=np.uint8))
        (TMP / "clips" / "s2").mkdir()
        for k in range(3):
            cv2.imwrite(str(TMP / "clips" / "s2" / ("f_%04d.png" % k)), rng.integers(0, 255, (64, 36, 3), dtype=np.uint8))
        timeline = dict(frames=6, end_card_seconds=0.1, shots=[dict(id="s1", start_f=0, end_f=3, move="hold"),
                                                                dict(id="s2", start_f=3, end_f=6, move="drift")])
        with mock.patch.object(stage_render, "run_dir", lambda ep_id: TMP):
            self.assertEqual(stage_render.render_picture("x", timeline, TMP / "base.mp4", "lanczos", {"s2"}), (1, 1))
            self.assertEqual(stage_render.render_picture("x", timeline, TMP / "base.mp4", "lanczos", set()), (0, 2))
        self.assertGreater(os.path.getsize(TMP / "base.mp4"), 0)

    def test_unknown_move_fails_before_encoding(self):
        self.timeline["shots"][0]["move"] = "zoom_whip"
        with self.assertRaisesRegex(ValueError, "zoom_whip"):
            stage_render.render_picture("no_such_episode", self.timeline, TMP / "x.mp4", "lanczos", set())
        self.assertFalse(os.path.exists(TMP / "x.mp4"))
        self.assertFalse((ROOT / "runs" / "no_such_episode").exists())


if __name__ == "__main__":
    unittest.main()
