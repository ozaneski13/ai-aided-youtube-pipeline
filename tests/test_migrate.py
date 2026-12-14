"""scripts/migrate_lang_dirs.py: the outputs of a one-language series move into the first language's folders, once.
It only moves (never deletes or overwrites), a second run changes nothing, and a clash is reported and left alone.
Standard library only; run with .venv-comfy."""
import io
import os
import shutil
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402
import migrate_lang_dirs  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "series"
RUNS = common.ROOT / ".cache" / "test_tmp" / "migrate_runs"
OLD = {"t01e01/tts/b01.json": "take", "t01e01/tts/b01.wav": "wav", "t01e01/voice.wav": "voice",
       "t01e01/timeline.json": "timeline", "t01e01/fit/fast_b01.wav": "fast", "t01e01/render/base.mp4": "base",
       "t01e01/render/t01e01_en.mp4": "final", "t01e01/check/report.json": "report", "t01e01/upload.json": "upload",
       "t01e01/stills/b01a.png": "still", "t01e01/clips/b01a.json": "clip", "t01e01/music.flac": "music",
       "t01e01/timings.json": "timings", "t01e01/render_trial/x.mp4": "trial", "t01e02/tts/b01.json": "take2",
       "voices/kim.wav": "kim", "voices/kim.json": "kim record", "refs/kim.png": "sheet"}
NEW = {"t01e01/en/tts/b01.json": "take", "t01e01/en/tts/b01.wav": "wav", "t01e01/en/voice.wav": "voice",
       "t01e01/en/timeline.json": "timeline", "t01e01/en/fit/fast_b01.wav": "fast", "t01e01/en/render/base.mp4": "base",
       "t01e01/en/render/t01e01_en.mp4": "final", "t01e01/en/check/report.json": "report",
       "t01e01/en/upload_main.json": "upload", "t01e01/stills/b01a.png": "still", "t01e01/clips/b01a.json": "clip",
       "t01e01/music.flac": "music", "t01e01/timings.json": "timings", "t01e01/render_trial/x.mp4": "trial",
       "t01e02/en/tts/b01.json": "take2", "voices/en/kim.wav": "kim", "voices/en/kim.json": "kim record",
       "refs/kim.png": "sheet"}


def tree():
    root = RUNS / "tiny"
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}


class Migrate(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(RUNS, ignore_errors=True)
        for rel, text in OLD.items():
            path = RUNS / "tiny" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(FIXTURES), "AIDIZI_RUNS": str(RUNS)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(RUNS, ignore_errors=True)

    def run_main(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = migrate_lang_dirs.main(["tiny", *args])
        return code, out.getvalue()

    def test_moves_into_the_first_language(self):
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(tree(), NEW)

    def test_second_run_changes_nothing(self):
        self.run_main()
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("nothing to move", out)
        self.assertEqual(tree(), NEW)

    def test_dry_run_moves_nothing(self):
        code, out = self.run_main("--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("t01e01", out)
        self.assertEqual(tree(), OLD)

    def test_clash_is_left_alone(self):
        (RUNS / "tiny" / "t01e01" / "en" / "check").mkdir(parents=True)
        (RUNS / "tiny" / "t01e01" / "en" / "check" / "report.json").write_text("newer", encoding="utf-8")
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("check", out)
        files = tree()
        self.assertEqual(files["t01e01/check/report.json"], "report")
        self.assertEqual(files["t01e01/en/check/report.json"], "newer")
        self.assertEqual(files["t01e01/en/tts/b01.json"], "take")


if __name__ == "__main__":
    unittest.main()
