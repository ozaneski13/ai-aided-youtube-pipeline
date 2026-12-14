"""F8: captions never overlap, are upper-cased by the language's rules, and the finished episode's English timeline
comes out unchanged. Run with .venv-tts. The real run folder is only read: the writes of stage_timeline.main are
captured in memory."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from common import read_json, run_path  # noqa: E402
import stage_timeline  # noqa: E402


def tok(t, start, end):
    return {"t": t, "start": start, "end": end}


class Captions(unittest.TestCase):
    def assert_no_overlap(self, caps):
        for a, b in zip(caps, caps[1:]):
            self.assertLessEqual(a["end"], b["start"], (a, b))
        for c in caps:
            self.assertLessEqual(c["start"], c["end"], c)

    def test_short_pause_between_lines(self):
        spoken = [(0.45, "clara", [tok("Wait.", 0.0, 0.4)]),
                  (0.45 + 0.4 + 0.1, "adrian", [tok("Clara,", 0.0, 0.3), tok("listen.", 0.3, 0.7)])]
        caps = stage_timeline.build_captions(spoken, "en")
        self.assertEqual([c["text"] for c in caps], ["WAIT", "CLARA LISTEN"])
        self.assert_no_overlap(caps)
        self.assertEqual(caps[0]["end"], caps[1]["start"])

    def test_zero_width_chunk(self):
        spoken = [(1.0, "nora", [tok("No,", 0.5, 0.5), tok("no.", 0.5, 0.5), tok("Please", 0.5, 0.9),
                                 tok("let", 0.9, 1.1), tok("me", 1.1, 1.2), tok("explain.", 1.2, 1.8)])]
        caps = stage_timeline.build_captions(spoken, "en")
        self.assertEqual(len(caps), 2)
        self.assert_no_overlap(caps)

    def test_turkish_upper_case(self):
        spoken = [(0.45, "clara", [tok("İçinde", 0.0, 0.4), tok("ışık", 0.4, 0.8), tok("vardı.", 0.8, 1.2)])]
        self.assertEqual([c["text"] for c in stage_timeline.build_captions(spoken, "tr")], ["İÇİNDE IŞIK VARDI"])

    @unittest.skipUnless(run_path("vows/s01e01", "en", "timeline.json").exists(), "runs/vows not moved into en/ yet")
    def test_real_timeline_unchanged(self):
        rd = run_path("vows/s01e01", "en")
        written = {}
        with mock.patch.object(stage_timeline, "write_json", lambda path, data: written.__setitem__(Path(path).name, data)), \
                mock.patch.object(stage_timeline.sf, "write", lambda *a, **kw: None):
            self.assertEqual(stage_timeline.main(["vows", "s01e01", "--langs", "en"]), 0)
        old = read_json(rd / "timeline.json")
        self.assertEqual(written["timeline.json"]["captions"], old["captions"])
        self.assertEqual(written["timeline.json"], old)


if __name__ == "__main__":
    unittest.main()
