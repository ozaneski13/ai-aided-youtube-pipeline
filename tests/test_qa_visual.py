"""The visual check's measuring harness: test-set expansion, scoring against the bar, reply parsing.
A fake judge stands in for the model: no GPU, no model files, no network. Run with .venv-comfy."""
import json
import shutil
import sys
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402
import qa_visual  # noqa: E402

TMP = common.ROOT / ".cache" / "test_tmp" / "qa_visual"


def png(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (40, 80, 120)).save(path)


class TempSet(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        TMP.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)


class LoadItems(TempSet):
    def make_set(self):
        png(TMP / "a" / "s1.png")
        png(TMP / "a" / "s2.png")
        for name in ("x1", "x2", "x3", "_contact"):
            png(TMP / "glob" / ("%s.png" % name))
        (TMP / "glob" / "_prompts.json").write_text("{}", encoding="utf-8")
        for k in range(10):
            png(TMP / "clip" / ("f_%04d.png" % k))
        manifest = {
            "bar": {"defects_caught_min": 0.9, "clean_flagged_max": 0.15},
            "stills": [{"id": "s1", "path": "a/s1.png", "label": "defect", "note": "n"},
                       {"id": "s2", "path": "a/s2.png", "label": "bak"}],
            "stills_clean_glob": {"dir": "glob", "except": ["x2"], "label": "clean"},
            "clips": [{"id": "c_tail", "dir": "clip", "frames": [2, -1], "label": "defect"},
                      {"id": "c_all", "dir": "clip", "frames": "all", "label": "clean"},
                      {"id": "c_short", "dir": "clip", "frames": [0, 2], "label": "clean"},
                      {"id": "c_mid", "dir": "clip", "frames": [3, 6], "label": "clean"}]}
        path = TMP / "manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return path

    def test_expansion(self):
        path = self.make_set()
        items = {it["id"]: it for it in qa_visual.load_items(path, root=TMP)}
        self.assertEqual(set(items), {"s1", "s2", "glob_x1", "glob_x3", "c_tail", "c_all", "c_short", "c_mid"})
        self.assertEqual(items["s1"]["images"], [str(TMP / "a" / "s1.png")])
        self.assertEqual((items["s1"]["label"], items["s1"]["kind"]), ("defect", "still"))
        self.assertEqual(items["s2"]["label"], "bak")
        self.assertEqual(items["glob_x1"]["label"], "clean")
        self.assertEqual(items["glob_x1"]["kind"], "still")

        def frames(item_id):
            self.assertEqual(items[item_id]["kind"], "clip")
            return [Path(p).name for p in items[item_id]["images"]]

        self.assertEqual(frames("c_tail"), ["f_0002.png", "f_0004.png", "f_0007.png", "f_0009.png"])
        self.assertEqual(frames("c_all"), ["f_0000.png", "f_0003.png", "f_0006.png", "f_0009.png"])
        self.assertEqual(frames("c_short"), ["f_0000.png", "f_0001.png", "f_0002.png"])
        self.assertEqual(frames("c_mid"), ["f_0003.png", "f_0004.png", "f_0005.png", "f_0006.png"])

    def test_paths_from_repo_root_by_default(self):
        path = TMP / "m.json"
        path.write_text(json.dumps({"stills": [{"id": "s", "path": "runs/x.png", "label": "clean"}]}), encoding="utf-8")
        self.assertEqual(qa_visual.load_items(path)[0]["images"], [str(common.ROOT / "runs" / "x.png")])

    def test_range_past_the_clip_is_refused(self):
        for k in range(5):
            png(TMP / "clip" / ("f_%04d.png" % k))
        path = TMP / "m.json"
        path.write_text(json.dumps({"clips": [{"id": "c", "dir": "clip", "frames": [2, 9], "label": "clean"}]}),
                        encoding="utf-8")
        with self.assertRaises(ValueError):
            qa_visual.load_items(path, root=TMP)


def item(item_id, label):
    return dict(id=item_id, label=label, kind="still", images=[item_id + ".png"])


class FakeJudge:
    def __init__(self, verdicts):
        self.verdicts = verdicts
        self.seen = []

    def judge(self, images, note=None):
        self.seen.append((images, note))
        defect, score = self.verdicts[Path(images[0]).stem]
        return dict(defect=defect, score=score, reason="r-" + Path(images[0]).stem)


VERDICTS = {"d1": (True, 0.9), "d2": (True, 0.6), "d3": (True, 0.4), "d4": (False, 0.9),
            "c1": (True, 0.8), "c2": (False, 0.1), "c3": (False, 0.9), "c4": (True, 0.3),
            "b1": (True, 0.9), "b2": (False, 0.2)}
ITEMS = ([item(i, "defect") for i in ("d1", "d2", "d3", "d4")] + [item(i, "clean") for i in ("c1", "c2", "c3", "c4")]
         + [item(i, "bak") for i in ("b1", "b2")])


class Measure(unittest.TestCase):
    def test_counts_at_default_threshold(self):
        judge = FakeJudge(VERDICTS)
        r = qa_visual.measure(ITEMS, judge)
        self.assertEqual((r["defects_caught"], r["defects"]), (2, 4))
        self.assertEqual((r["clean_flagged"], r["clean"]), (1, 4))
        self.assertAlmostEqual(r["caught_rate"], 0.5)
        self.assertAlmostEqual(r["clean_flagged_rate"], 0.25)
        self.assertFalse(r["passed"])
        self.assertEqual([(b["id"], b["flagged"]) for b in r["bak"]], [("b1", True), ("b2", False)])
        self.assertEqual(len(r["rows"]), 10)
        row = next(x for x in r["rows"] if x["id"] == "d2")
        self.assertEqual((row["flagged"], row["score"], row["reason"], row["label"]), (True, 0.6, "r-d2", "defect"))
        self.assertGreaterEqual(r["seconds_per_item"], 0.0)
        self.assertTrue(all(note is None for _, note in judge.seen))

    def test_threshold_moves_the_counts(self):
        r = qa_visual.measure(ITEMS, FakeJudge(VERDICTS), threshold=0.35)
        self.assertEqual((r["defects_caught"], r["clean_flagged"]), (3, 1))
        r = qa_visual.measure(ITEMS, FakeJudge(VERDICTS), threshold=0.3)
        self.assertEqual((r["defects_caught"], r["clean_flagged"]), (3, 2))

    def test_bar_edges_pass(self):
        items = [item("d%d" % k, "defect") for k in range(10)] + [item("c%d" % k, "clean") for k in range(20)]
        verdicts = {"d%d" % k: (k < 9, 0.9) for k in range(10)}
        verdicts.update({"c%d" % k: (k < 3, 0.9) for k in range(20)})
        r = qa_visual.measure(items, FakeJudge(verdicts), bar={"defects_caught_min": 0.9, "clean_flagged_max": 0.15})
        self.assertEqual((r["caught_rate"], r["clean_flagged_rate"]), (0.9, 0.15))
        self.assertTrue(r["passed"])

    def test_bar_fails_on_false_flags(self):
        items = [item("d0", "defect")] + [item("c%d" % k, "clean") for k in range(5)]
        verdicts = {"d0": (True, 1.0)}
        verdicts.update({"c%d" % k: (k < 1, 0.9) for k in range(5)})
        r = qa_visual.measure(items, FakeJudge(verdicts))
        self.assertEqual(r["clean_flagged_rate"], 0.2)
        self.assertFalse(r["passed"])

    def test_bak_items_are_outside_both_rates(self):
        all_wrong_bak = dict(VERDICTS, b1=(True, 1.0), b2=(True, 1.0))
        r1 = qa_visual.measure(ITEMS, FakeJudge(VERDICTS))
        r2 = qa_visual.measure(ITEMS, FakeJudge(all_wrong_bak))
        for k in ("defects_caught", "defects", "clean_flagged", "clean", "passed"):
            self.assertEqual(r1[k], r2[k])


class ParseReply(unittest.TestCase):
    def test_clean_json(self):
        v = qa_visual.parse_reply('{"defect": false, "confidence": 80, "where": "", "what": ""}')
        self.assertEqual((v["defect"], v["score"]), (False, 0.8))

    def test_json_inside_prose(self):
        reply = 'Looking at the frames.\n```json\n{"defect": true, "confidence": 95, "where": "left hand", ' \
                '"what": "six fingers"}\n```\nDone {not json}'
        v = qa_visual.parse_reply(reply)
        self.assertEqual((v["defect"], v["score"]), (True, 0.95))
        self.assertIn("left hand", v["reason"])
        self.assertIn("six fingers", v["reason"])

    def test_thinking_block_is_skipped(self):
        v = qa_visual.parse_reply('<think>maybe {x}</think>{"defect": true, "confidence": 60, "where": "a", "what": "b"}')
        self.assertEqual((v["defect"], v["score"]), (True, 0.6))

    def test_garbage(self):
        for reply in ("I cannot tell.", '{"defect": maybe}', '{"confidence": 50}', ""):
            v = qa_visual.parse_reply(reply)
            self.assertTrue(v["defect"], reply)
            self.assertEqual(v["reason"], "unparseable")
            self.assertEqual(v["score"], 1.0)


class FaceIdFiles(TempSet):
    def test_missing_model_file(self):
        with self.assertRaises(FileNotFoundError) as ctx:
            qa_visual.FaceId(TMP / "yunet.onnx", TMP / "sface.onnx")
        self.assertIn("yunet.onnx", str(ctx.exception))


class Cli(TempSet):
    def write_set(self, verdict):
        png(TMP / "set1" / "d.png")
        png(TMP / "set1" / "c.png")
        manifest = TMP / "set1" / "manifest.json"
        manifest.write_text(json.dumps({
            "bar": {"defects_caught_min": 0.9, "clean_flagged_max": 0.15},
            "stills": [{"id": "d", "path": str(TMP / "set1" / "d.png"), "label": "defect"},
                       {"id": "c", "path": str(TMP / "set1" / "c.png"), "label": "clean"}]}), encoding="utf-8")

        class Judge(FakeJudge):
            closed = False

            def close(self):
                Judge.closed = True

        return manifest, Judge, lambda model_dir, **kw: Judge(verdict)

    def test_pass_writes_reports(self):
        manifest, judge_cls, factory = self.write_set({"d": (True, 0.9), "c": (False, 0.9)})
        out = TMP / "out"
        code = qa_visual.main(["measure", str(manifest), "--model", "models/x", "--out", str(out)], make_judge=factory)
        self.assertEqual(code, 0)
        self.assertTrue(judge_cls.closed)
        report = json.loads((out / "report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["passed"])
        self.assertEqual(report["model"], "models/x")
        md = (out / "report.md").read_text(encoding="utf-8")
        self.assertIn("| d | defect |", md)

    def test_fail_and_default_out(self):
        manifest, _, factory = self.write_set({"d": (False, 0.9), "c": (False, 0.9)})
        code = qa_visual.main(["measure", str(manifest), "--model", "models/judge_m"], make_judge=factory)
        self.assertEqual(code, 1)
        outs = list((TMP / "set1").glob("measure-judge_m-*"))
        self.assertEqual(len(outs), 1)
        self.assertTrue((outs[0] / "report.md").exists())

    def test_error_exit(self):
        code = qa_visual.main(["measure", str(TMP / "nope.json"), "--model", "m", "--out", str(TMP / "o")],
                              make_judge=lambda d, **kw: FakeJudge({}))
        self.assertEqual(code, 2)


class PromptLook(unittest.TestCase):
    def test_default_is_series_neutral(self):
        text = qa_visual.prompt_for()
        self.assertIn("video frames of a drama series before", text)
        self.assertIn('{"defect": true or false', text)

    def test_series_look_fills_both_places(self):
        text = qa_visual.prompt_for({"subject": "a puppet show", "style": "felt texture"})
        self.assertIn("video frames of a puppet show before", text)
        self.assertIn("finger details, felt texture, blur", text)

    def test_vows_gives_the_measured_prompt(self):
        """The wording measured on 2026-12-06 (10/15 obvious defects, 15 % clean flagged); a small rewording
        measured 8/15, so the words matter."""
        text = qa_visual.prompt_for(common.load_series("vows")["visual_look"])
        self.assertTrue(text.startswith("You are checking AI-generated video frames of a painted-style drama before"))
        self.assertIn("finger details, soft or painterly rendering, blur from depth of field", text)


if __name__ == "__main__":
    unittest.main()
