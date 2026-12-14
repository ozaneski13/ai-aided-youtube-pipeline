"""Visual defect check: measure a local vision-language judge against a labelled test set.

  python scripts/qa_visual.py measure <manifest.json> --model <model folder> [--threshold 0.5] [--out <dir>]

The manifest (see runs/_qa_testset/*/manifest.json) lists stills, a folder of presumed-clean stills and frame ranges
of clips, each labelled defect, clean or bak (borderline: reported, outside the bar). Each item goes to the judge on
its own: a still as one picture, a clip range as 4 evenly spaced frames in one message. An item is flagged when the
judge says defect with a score at or above the threshold. The bar (manifest "bar") passes when the share of defects
caught is at least defects_caught_min and the share of clean items flagged is at most clean_flagged_max.
Writes report.json and report.md into --out (default: measure-<model folder name>-<date>/ next to the manifest).
Exit 0 if the bar passed, 1 if not, 2 on error. Run with .venv-comfy.
"""
import argparse
import json
import re
import sys
import time
import traceback
from pathlib import Path

import common

DEFAULT_BAR = {"defects_caught_min": 0.90, "clean_flagged_max": 0.15}
CLIP_FRAMES = 4
MAX_SIDE = 1024

PROMPT_TEMPLATE = """You are checking AI-generated video frames of {subject} before they are published. \
Report only a defect that a casual viewer would notice within a second on a phone screen. Do NOT report small hand or \
finger details, {style}, blur from depth of field, lighting or style. Obvious defects are:
- a body that is clearly broken: a head turned backwards, a body bent in an impossible way, limbs melting into walls
- a duplicated head or face, or an extra person who should not be there
- a face that turns into a doll or a mask across frames
- a large object that melts or changes into another object across frames
- a blurred body part filling part of the frame
- a large colour blob or shape that appears and disappears
- something spilling out of a picture frame or photo
Most frames have no such defect. Answer with exactly one JSON line and nothing else:
{"defect": true or false, "confidence": 0-100, "where": "where in the picture", "what": "what is wrong"}"""
DEFAULT_LOOK = {"subject": "a drama series", "style": "the drawing style or soft rendering"}


def prompt_for(look=None):
    """The judge's prompt with the series' "visual_look" (subject, style) filled in; the defaults are series-neutral.
    The words matter: a small rewording moved the measured catch rate from 10/15 to 8/15."""
    look = dict(DEFAULT_LOOK, **(look or {}))
    return PROMPT_TEMPLATE.replace("{subject}", look["subject"]).replace("{style}", look["style"])


PROMPT = prompt_for()


def load_items(manifest_path, root=None):
    """The manifest expanded into items {id, label, kind, images}; image paths are absolute, built from root (the
    repo root by default)."""
    root = Path(root or common.ROOT)
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    items = []
    for s in manifest.get("stills", []):
        items.append(dict(id=s["id"], label=s["label"], kind="still", images=[str(root / s["path"])]))
    glob = manifest.get("stills_clean_glob")
    if glob:
        skip = set(glob.get("except", []))
        for p in sorted((root / glob["dir"]).glob("*.png")):
            if p.stem not in skip and not p.name.startswith("_"):
                items.append(dict(id="glob_" + p.stem, label=glob["label"], kind="still", images=[str(p)]))
    for c in manifest.get("clips", []):
        frames = sorted((root / c["dir"]).glob("f_*.png"))
        first, last = (0, -1) if c["frames"] == "all" else c["frames"]
        last = len(frames) - 1 if last == -1 else last
        if not frames or not 0 <= first <= last < len(frames):
            raise ValueError("clip %s: frames %s outside the %d frame files in %s" % (c["id"], c["frames"], len(frames),
                                                                                    c["dir"]))
        picks = sorted({int(first + (last - first) * k / (CLIP_FRAMES - 1) + 0.5) for k in range(CLIP_FRAMES)})
        items.append(dict(id=c["id"], label=c["label"], kind="clip", images=[str(frames[k]) for k in picks]))
    return items


def parse_reply(reply):
    """{defect, score 0..1, reason} from the model's reply: the first {...} after any thinking block. Anything that
    cannot be read counts as a defect, so a broken answer never passes a shot."""
    text = re.sub(r"<think>.*?</think>", "", reply, flags=re.DOTALL)
    m = re.search(r"\{.*?\}", text, flags=re.DOTALL)
    try:
        data = json.loads(m.group(0))
        defect, confidence = data["defect"], float(data["confidence"])
        if not isinstance(defect, bool):
            raise ValueError("defect is not true or false")
    except (AttributeError, ValueError, KeyError, TypeError):
        return dict(defect=True, score=1.0, reason="unparseable", raw=reply)
    reason = ": ".join(str(data.get(k) or "").strip() for k in ("where", "what")).strip(": ")
    return dict(defect=defect, score=min(max(confidence / 100.0, 0.0), 1.0), reason=reason, raw=reply)


class VlmJudge:
    """A vision-language model from a local folder, on the GPU in bfloat16. judge(images, note) -> {defect, score,
    reason}; close() frees the card."""

    def __init__(self, model_dir, max_new_tokens=200, prompt=None):
        import torch
        import transformers
        self.torch = torch
        model_dir = str(model_dir)
        common.memory_gate()
        common.log("loading judge model from %s" % model_dir)
        self.processor = transformers.AutoProcessor.from_pretrained(model_dir)
        try:
            model = transformers.AutoModelForImageTextToText.from_pretrained(model_dir, dtype=torch.bfloat16)
        except ValueError:
            config = json.loads((Path(model_dir) / "config.json").read_text(encoding="utf-8"))
            model_cls = getattr(transformers, config["architectures"][0])
            model = model_cls.from_pretrained(model_dir, dtype=torch.bfloat16)
        self.model = model.to("cuda").eval()
        self.max_new_tokens = max_new_tokens
        self.prompt = prompt or PROMPT
        template = getattr(self.processor, "chat_template", None) or ""
        self.template_kw = {"enable_thinking": False} if "enable_thinking" in template else {}

    def judge(self, images, note=None, max_new_tokens=None):
        from PIL import Image
        pictures = []
        for path in images:
            img = Image.open(path).convert("RGB")
            img.thumbnail((MAX_SIDE, MAX_SIDE))
            pictures.append(img)
        text = self.prompt
        if len(pictures) > 1:
            text = "These %d pictures are frames of one video clip, in order.\n%s" % (len(pictures), text)
        if note:
            text += "\nContext about this shot: %s" % note
        messages = [{"role": "user", "content": [{"type": "image"} for _ in pictures] + [{"type": "text", "text": text}]}]
        prompt = self.processor.apply_chat_template(messages, add_generation_prompt=True, tokenize=False,
                                                    **self.template_kw)
        inputs = self.processor(text=[prompt], images=pictures, return_tensors="pt").to("cuda")
        with self.torch.inference_mode():
            out = self.model.generate(**inputs, max_new_tokens=max_new_tokens or self.max_new_tokens, do_sample=False)
        reply = self.processor.batch_decode(out[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0]
        return parse_reply(reply)

    def close(self):
        del self.model
        self.model = None
        import gc
        gc.collect()
        self.torch.cuda.empty_cache()


class FaceId:
    """Face identity from two ONNX models (YuNet detector, SFace recogniser) through OpenCV."""

    def __init__(self, yunet_onnx, sface_onnx):
        import cv2
        for path in (yunet_onnx, sface_onnx):
            if not Path(path).is_file():
                raise FileNotFoundError("face model file not found: %s" % path)
        self.cv2 = cv2
        self.detector = cv2.FaceDetectorYN.create(str(yunet_onnx), "", (320, 320))
        self.recognizer = cv2.FaceRecognizerSF.create(str(sface_onnx), "")

    def _feature(self, img_path):
        import numpy as np
        img = self.cv2.imread(str(img_path))
        h, w = img.shape[:2]
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(img)
        if faces is None or len(faces) == 0:
            return None
        face = max(faces, key=lambda f: f[2] * f[3])
        feat = self.recognizer.feature(self.recognizer.alignCrop(img, face)).flatten()
        return feat / np.linalg.norm(feat)

    def similarity(self, img_path, ref_path):
        """Cosine similarity of the largest face in each picture; None if either has no face."""
        a, b = self._feature(img_path), self._feature(ref_path)
        return None if a is None or b is None else float(a @ b)


def measure(items, judge, threshold=0.5, bar=None):
    """Run the judge over every item and score it against the labels; bak items are reported, outside both rates."""
    bar = bar or DEFAULT_BAR
    rows, t_all = [], time.time()
    for n, it in enumerate(items, 1):
        t0 = time.time()
        v = judge.judge(it["images"])
        flagged = bool(v["defect"]) and v["score"] >= threshold
        rows.append(dict(id=it["id"], label=it["label"], kind=it["kind"], flagged=flagged, defect=bool(v["defect"]),
                         score=round(float(v["score"]), 3), reason=v.get("reason", ""),
                         seconds=round(time.time() - t0, 2)))
        common.log("%d/%d %s (%s): %s %.2f %s" % (n, len(items), it["id"], it["label"],
                                                 "FLAG" if flagged else "ok", v["score"], v.get("reason", "")))
    defects = [r for r in rows if r["label"] == "defect"]
    clean = [r for r in rows if r["label"] == "clean"]
    caught = sum(r["flagged"] for r in defects)
    false_flags = sum(r["flagged"] for r in clean)
    caught_rate = caught / len(defects) if defects else 0.0
    clean_rate = false_flags / len(clean) if clean else 0.0
    return dict(threshold=threshold, bar=bar, defects_caught=caught, defects=len(defects), clean_flagged=false_flags,
                clean=len(clean), caught_rate=caught_rate, clean_flagged_rate=clean_rate,
                passed=caught_rate >= bar["defects_caught_min"] and clean_rate <= bar["clean_flagged_max"],
                bak=[r for r in rows if r["label"] == "bak"], rows=rows,
                seconds_per_item=round((time.time() - t_all) / len(rows), 2) if rows else 0.0)


def write_reports(out, result):
    out.mkdir(parents=True, exist_ok=True)
    common.write_json(out / "report.json", result)
    lines = ["# Visual check measurement", "",
             "- model: %s" % result["model"], "- manifest: %s" % result["manifest"],
             "- threshold: %s" % result["threshold"],
             "- defects caught: %d / %d (%.0f%%, bar >= %.0f%%)" % (
                 result["defects_caught"], result["defects"], 100 * result["caught_rate"],
                 100 * result["bar"]["defects_caught_min"]),
             "- clean flagged: %d / %d (%.0f%%, bar <= %.0f%%)" % (
                 result["clean_flagged"], result["clean"], 100 * result["clean_flagged_rate"],
                 100 * result["bar"]["clean_flagged_max"]),
             "- bak flagged: %d / %d" % (sum(r["flagged"] for r in result["bak"]), len(result["bak"])),
             "- seconds per item: %s" % result["seconds_per_item"],
             "- bar: %s" % ("PASSED" if result["passed"] else "FAILED"), "",
             "| id | label | flagged | score | reason |", "|---|---|---|---|---|"]
    for r in result["rows"]:
        reason = str(r["reason"]).replace("|", "/").replace("\n", " ")
        lines.append("| %s | %s | %s | %.2f | %s |" % (r["id"], r["label"], "yes" if r["flagged"] else "no",
                                                        r["score"], reason))
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None, make_judge=VlmJudge):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    m = sub.add_parser("measure", help="score a judge model against a labelled test set")
    m.add_argument("manifest")
    m.add_argument("--model", required=True, help="folder of the judge model")
    m.add_argument("--threshold", type=float, default=0.5)
    m.add_argument("--out", default=None)
    m.add_argument("--series", default=None, help="fill the prompt with this series' visual_look")
    args = ap.parse_args(argv)
    judge = None
    try:
        manifest = Path(args.manifest)
        bar = json.loads(manifest.read_text(encoding="utf-8")).get("bar") or DEFAULT_BAR
        items = load_items(manifest)
        out = Path(args.out) if args.out else manifest.parent / ("measure-%s-%s" % (
            Path(args.model).name, time.strftime("%Y-%m-%d")))
        common.log("%d items from %s; judge %s" % (len(items), manifest, args.model))
        look = common.load_series(args.series).get("visual_look") if args.series else None
        judge = make_judge(args.model, prompt=prompt_for(look))
        result = measure(items, judge, threshold=args.threshold, bar=bar)
        result.update(model=str(args.model), manifest=str(manifest))
        write_reports(out, result)
        common.log("caught %d/%d defects, flagged %d/%d clean: bar %s; report in %s" % (
            result["defects_caught"], result["defects"], result["clean_flagged"], result["clean"],
            "passed" if result["passed"] else "FAILED", out))
        return 0 if result["passed"] else 1
    except Exception as e:
        common.log("measure FAILED: %s: %s\n%s" % (type(e).__name__, e, traceback.format_exc()))
        return 2
    finally:
        if judge is not None and hasattr(judge, "close"):
            judge.close()


if __name__ == "__main__":
    common.setup_env()
    sys.exit(main())
