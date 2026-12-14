"""Stage: stills. Character sheets and location plates first (text to image), then every shot of the episode,
with those sheets attached as reference images so faces, clothes and rooms stay the same. Run with .venv-comfy.

Usage: python scripts/stage_images.py <series> <episode id> [<episode id> ...] [--only id1,id2] [--candidates N]
Sheets and plates belong to the series (runs/<series>/refs) and are shared by its episodes.
"""
import json
import os
import sys
import time
import zlib

import cv2
from PIL import Image

import graphs
from comfy_client import LazyComfy, pipeline_config
from common import (episode_args, for_each_episode, log, read_rejects, read_timelines, run_dir, series_dir, setup_env, timed,
                    write_json)

SHEET = ("Character reference portrait of %s, shown from the waist up, facing the camera at a slight angle with a "
         "calm expression and lips closed, against a plain soft grey studio background with even soft light. %s")
PLATE = "Establishing view of %s, empty, with no people. %s"
KEEP_PEOPLE = " Keep the face, hairstyle and clothing of each person exactly as in their reference image."
KEEP_PLACE = " Keep the architecture, colours and lighting of image %d."
COVER = (" Vertical poster shot with tall dark empty headroom: the top part of the frame is plain dark background, the "
         "faces sit just below the middle of the frame, large and sharp, strong emotion, dramatic high-contrast light, "
         "no text or letters anywhere.")


def shot_prompt(ep, beat, shot, extra=""):
    """Fill the {character} and {loc} placeholders; returns (prompt, ids of the reference images in order). `extra`
    goes before the series style."""
    people = list(shot.get("refs", []))
    ref_ids = people + ([beat["loc"]] if shot.get("plate") else [])
    text = shot["prompt"]
    for cid, ch in ep["characters"].items():
        token = "{%s}" % cid
        if token in text:
            text = text.replace(token, "%s from image %d" % (ch["noun"], people.index(cid) + 1) if cid in people else ch["look"])
    loc = ep["locations"][beat["loc"]]
    text = text.replace("{loc}", "%s from image %d" % (loc["noun"], len(ref_ids)) if shot.get("plate") else loc["look"])
    if people:
        text += KEEP_PEOPLE
    if shot.get("plate"):
        text += KEEP_PLACE % len(ref_ids)
    return text + extra + " " + ep["style"], ref_ids


def looks_blank(path):
    """A failed decode comes out black or flat; such a picture must not reach the episode."""
    img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    return img is None or float(img.std()) < 6.0


def build_jobs(ep):
    """Sheets and plates (the series' own, shared by its episodes), then the shots. Once a language's timeline
    exists, only the shots some language's timeline uses. A shot job carries the seeds the visual check rejected.
    An episode with a `cover` gets one more still, "cover", made like a shot (the upload draws its hook on top)."""
    refs_dir, stills_dir = series_dir(ep["slug"], "refs"), run_dir(ep["key"], "stills")
    rejected = read_rejects(run_dir(ep["key"]))["stills"]
    timelines = read_timelines(ep).values()
    used = {s["id"] for t in timelines for s in t["shots"]} if timelines else None
    jobs = []
    for cid, ch in ep["characters"].items():
        jobs.append(dict(id=cid, kind="ref", prompt=SHEET % (ch["look"], ep["style"]), refs=[], out=refs_dir / (cid + ".png"), seed=ch.get("seed")))
    for lid, loc in ep["locations"].items():
        jobs.append(dict(id=lid, kind="ref", prompt=PLATE % (loc["look"], ep["style"]), refs=[], out=refs_dir / (lid + ".png"), seed=loc.get("seed")))
    for beat in ep["beats"]:
        for shot in beat["shots"]:
            if used is not None and shot["id"] not in used:
                continue
            prompt, ref_ids = shot_prompt(ep, beat, shot)
            jobs.append(dict(id=shot["id"], kind="shot", prompt=prompt, refs=ref_ids, out=stills_dir / (shot["id"] + ".png"), seed=shot.get("seed"),
                             rejected=set(rejected.get(shot["id"], []))))
    cover = ep.get("cover")
    if cover:
        prompt, ref_ids = shot_prompt(ep, {"loc": cover["loc"]}, cover, COVER)
        jobs.append(dict(id="cover", kind="shot", prompt=prompt, refs=ref_ids, out=stills_dir / "cover.png",
                         seed=cover.get("seed"), rejected=set(rejected.get("cover", []))))
    return jobs


def default_seed(job):
    return job["seed"] if job["seed"] is not None else zlib.crc32(job["id"].encode()) % 2 ** 31


def shot_seeds(job):
    """The three seeds to try in order: the job's seed and the next ones, skipping any the visual check rejected."""
    rejected, seeds, seed = job.get("rejected", set()), [], default_seed(job)
    while len(seeds) < 3:
        if seed not in rejected:
            seeds.append(seed)
        seed += 1
    return seeds


def graph_inputs(path):
    """Every input value of the ComfyUI graph embedded in a picture, or None if there is none."""
    if not path.exists():
        return None
    with Image.open(path) as img:
        graph = img.info.get("prompt")
    return None if graph is None else [v for node in json.loads(graph).values() for v in node["inputs"].values()]


def picture_seed(job):
    """The seed the job's present picture was made with (one of shot_seeds), or None."""
    inputs = graph_inputs(job["out"]) or []
    ints = {v for v in inputs if type(v) is int}
    return next((s for s in shot_seeds(job) if s in ints), None)


def still_current(job, jobs):
    """The picture exists, its embedded ComfyUI graph holds the job's prompt and one of its seeds (shot_seeds), and
    each reference picture is current and not newer than it. jobs: every job by id."""
    inputs = graph_inputs(job["out"])
    if inputs is None or job["prompt"] not in inputs or picture_seed(job) is None:
        return False
    made = job["out"].stat().st_mtime_ns
    return all(still_current(jobs[r], jobs) and jobs[r]["out"].stat().st_mtime_ns <= made for r in job["refs"])


def main(argv=None):
    setup_env()
    ap = episode_args(__doc__)
    ap.add_argument("--only", default="")
    ap.add_argument("--candidates", type=int, default=0,
                    help="with --only: make N seed variants in candidates/ to choose from; stills are not touched")
    args = ap.parse_args(argv)
    with LazyComfy(series_dir(args.series, "logs") / "comfy_images.log") as lazy:
        return for_each_episode(args.series, args.episodes, lambda ep: make(ep, args, lazy), args.results)


def make(ep, args, lazy):
    key = ep["key"]
    cfg = pipeline_config()["klein"]
    jobs = build_jobs(ep)
    write_json(run_dir(key, "stills") / "_prompts.json", {j["id"]: j["prompt"] for j in jobs})
    only = {x for x in args.only.split(",") if x}
    if args.candidates:
        todo = [j for j in jobs if j["id"] in only]
    else:
        by_id = {j["id"]: j for j in jobs}
        todo = [j for j in jobs if (not only or j["id"] in only) and not still_current(j, by_id)]
        for j in todo:
            if j["out"].exists():
                log("%s: picture out of date (prompt, seed or a reference picture changed); making it again" % j["id"])
    if not todo:
        log("stills: nothing to do")
        return 0
    refs_dir = series_dir(ep["slug"], "refs")
    seconds = {}
    with lazy.use() as comfy:
        def publish(ref_id):
            comfy.put_input(refs_dir / (ref_id + ".png"), "%s_%s.png" % (ep["slug"], ref_id))

        def make(job, seed):
            prefix = "%s/%s_%d_%d" % (key, job["id"], seed, int(time.time()))
            graph = graphs.klein(shot_cfg if job["kind"] == "shot" else cfg, job["prompt"], seed, prefix,
                                 ["%s_%s.png" % (ep["slug"], r) for r in job["refs"]])
            return comfy.run_resilient(graph)["save"][0]

        for ref in refs_dir.glob("*.png"):
            publish(ref.stem)
        shot_cfg = dict(cfg, width=cfg["shot_width"], height=cfg["shot_height"])
        if args.candidates:
            out_dir = run_dir(key, "candidates")
            for job in todo:
                for k in range(1, args.candidates + 1):
                    seed = (default_seed(job) + 7919 * k) % 2 ** 31
                    os.replace(make(job, seed), out_dir / ("%s_%d.png" % (job["id"], seed)))
                    log("candidate %s, seed %d" % (job["id"], seed))
            return 0
        with timed(key, "images", count=len(todo), ref_size="%dx%d" % (cfg["width"], cfg["height"]),
                   shot_size="%dx%d" % (cfg["shot_width"], cfg["shot_height"])) as rec:
            for job in todo:
                missing = [r for r in job["refs"] if not (refs_dir / (r + ".png")).exists()]
                if missing:
                    raise RuntimeError("%s needs reference images that do not exist yet: %s" % (job["id"], missing))
                t0 = time.time()
                for seed in shot_seeds(job):
                    picture = make(job, seed)
                    if not looks_blank(picture):
                        break
                    log("%s: blank picture with seed %d, trying another seed" % (job["id"], seed))
                else:
                    raise RuntimeError("%s: three blank pictures in a row" % job["id"])
                os.replace(picture, job["out"])
                seconds[job["id"]] = round(time.time() - t0, 2)
                if job["kind"] == "ref":
                    publish(job["id"])
                log("%s %s: %.1f s (%d reference image(s))" % (job["kind"], job["id"], seconds[job["id"]], len(job["refs"])))
            times = list(seconds.values())
            rec.update(first_seconds=times[0], later_avg=round(sum(times[1:]) / max(len(times) - 1, 1), 2), per_item=seconds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
