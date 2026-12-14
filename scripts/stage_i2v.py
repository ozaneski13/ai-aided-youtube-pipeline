"""Stage: motion clips. Turns the highest-ranked stills into short videos with Wan 2.2 TI2V-5B (image to video).
Frames are kept as PNG; the render stage upscales and places them. A clip is as long as the longest language needs;
each language's render cuts what it uses. Run with .venv-comfy.

Usage: python scripts/stage_i2v.py <series> <episode id> [<episode id> ...] [--max-clips N] [--only id1,id2] [--frames N]
The clip style tag comes from the series file ("clip_style_tag") and is written before every motion prompt.
"""
import math
import os
import shutil
import sys
import time
import zlib

import cv2

import graphs
from comfy_client import LazyComfy, pipeline_config
from common import (episode_args, for_each_episode, log, read_json, read_rejects, read_timelines, run_dir, series_dir, setup_env,
                    timed, write_json)


def fit_start_image(src, dest, width, height):
    """Wan centre-crops the start image itself; do it here so the crop is ours and visible."""
    img = cv2.imread(str(src), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    scale = max(width / w, height / h)
    img = cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LANCZOS4)
    h, w = img.shape[:2]
    x, y = (w - width) // 2, (h - height) // 2
    cv2.imwrite(str(dest), img[y:y + height, x:x + width])


def candidates(ep, timelines):
    """Shots that have a motion prompt and are in some language's timeline, best first; each with its longest screen
    time in frames across the languages."""
    slot = {}
    for timeline in timelines:
        for s in timeline["shots"]:
            slot[s["id"]] = max(slot.get(s["id"], 0), s["end_f"] - s["start_f"])
    shots = [dict(s, slot=slot[s["id"]]) for b in ep["beats"] for s in b["shots"] if s.get("i2v") and s["id"] in slot]
    return sorted(shots, key=lambda s: (s.get("i2v_rank", 99), s["id"]))


def clip_length(shot, longest):
    """Frames to generate: no more than the shot is on screen, in the 4k+1 form the model needs, at least 2 s."""
    return max(49, min(shot.get("i2v_frames", longest), 4 * math.ceil((shot["slot"] - 1) / 4) + 1))


def clip_seed(shot, rejected=()):
    """The shot's motion seed, or the next one the visual check has not rejected."""
    seed = shot.get("i2v_seed", zlib.crc32(("i2v" + shot["id"]).encode()) % 2 ** 31)
    while seed in rejected:
        seed += 1
    return seed


def clip_prompt(ep, shot):
    return ep["clip_style_tag"] + shot["i2v"]


def clip_current(rd, shot, style_tag, frames=None):
    """The clip's record exists, was made from the shot's present motion prompt, seed and the series' clip style
    tag, has at least `frames` frames if given, and the still is not newer than the record. A clip the visual check
    turned off is never current. rd: the episode's run folder; shot: as in the episode file."""
    rejects = read_rejects(rd)
    if shot["id"] in rejects["clips_off"]:
        return False
    path = rd / "clips" / (shot["id"] + ".json")
    record = read_json(path)
    if (record is None or record.get("prompt") != shot.get("i2v")
            or record.get("seed") != clip_seed(shot, rejects["clips"].get(shot["id"], []))
            or record.get("style_tag") != style_tag or record.get("frames", 0) < (frames or 0)):
        return False
    still = rd / "stills" / (shot["id"] + ".png")
    return not (still.exists() and still.stat().st_mtime_ns > path.stat().st_mtime_ns)


def main(argv=None):
    setup_env()
    ap = episode_args(__doc__)
    ap.add_argument("--max-clips", type=int, default=None)
    ap.add_argument("--only", default="")
    ap.add_argument("--frames", type=int, default=None)
    args = ap.parse_args(argv)
    with LazyComfy(series_dir(args.series, "logs") / "comfy_i2v.log") as lazy:
        return for_each_episode(args.series, args.episodes, lambda ep: make(ep, args, lazy), args.results)


def make(ep, args, lazy):
    key = ep["key"]
    cfg = pipeline_config()["wan"]
    rd = run_dir(key)
    clips_dir = run_dir(key, "clips")
    only = {x for x in args.only.split(",") if x}
    limit = args.max_clips if args.max_clips is not None else cfg["max_clips"]
    timelines = list(read_timelines(ep).values())
    if not timelines:
        raise SystemExit("no timeline yet")
    rejects = read_rejects(rd)
    wanted = [s for s in candidates(ep, timelines) if not only or s["id"] in only][:limit]
    wanted = [s for s in wanted if s["id"] not in rejects["clips_off"]]
    todo = [s for s in wanted if not clip_current(rd, s, ep["clip_style_tag"], clip_length(s, cfg["frames"]))]
    for s in todo:
        if (clips_dir / (s["id"] + ".json")).exists():
            log("clip %s: prompt, seed, style tag or still changed, or a language needs %d frames; making it again"
                % (s["id"], clip_length(s, cfg["frames"])))
    if not todo:
        log("clips: nothing to do")
        return 0
    with lazy.use() as comfy:
        with timed(key, "i2v", count=len(todo), width=cfg["width"], height=cfg["height"], steps=cfg["steps"]) as rec:
            per_item = {}
            for shot in todo:
                still = rd / "stills" / (shot["id"] + ".png")
                if not still.exists():
                    raise RuntimeError("no still for %s" % shot["id"])
                frames = args.frames or clip_length(shot, cfg["frames"])
                name = "%s_%s_%s_start.png" % (ep["slug"], ep["id"], shot["id"])
                fitted = run_dir(key, "clips", "_start") / name
                fit_start_image(still, fitted, cfg["width"], cfg["height"])
                start = comfy.put_input(fitted, name)
                seed = clip_seed(shot, rejects["clips"].get(shot["id"], []))
                prefix = "%s/clip_%s_%d" % (key, shot["id"], int(time.time()))
                t0 = time.time()
                files = comfy.run_resilient(graphs.wan_i2v(cfg, start, clip_prompt(ep, shot), seed, prefix, frames))["save"]
                out_dir = clips_dir / shot["id"]
                if out_dir.exists():
                    shutil.rmtree(out_dir)
                out_dir.mkdir()
                for i, f in enumerate(sorted(files)):
                    os.replace(f, out_dir / ("f_%04d.png" % i))
                per_item[shot["id"]] = round(time.time() - t0, 1)
                write_json(clips_dir / (shot["id"] + ".json"), dict(frames=len(files), seconds=per_item[shot["id"]], seed=seed, prompt=shot["i2v"],
                                                                       style_tag=ep["clip_style_tag"]))
                log("clip %s: %d frames in %.0f s" % (shot["id"], len(files), per_item[shot["id"]]))
            rec["per_item"] = per_item
    return 0


if __name__ == "__main__":
    sys.exit(main())
