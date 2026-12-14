"""Stage: visual check (plan 5.7). A local vision-language model (config/pipeline.json "visual") looks at every still
the episode uses and at 4 frames across the used part of every motion clip, and is asked only for defects a viewer
would notice at once. Run with .venv-comfy, after the clips stage and before music.

Usage: python scripts/stage_visual.py <series> <episode id> [<episode id> ...]

A flagged still's seed is rejected and the stills and clips stages are run again (they skip rejected seeds), then
the new pictures are judged: at most `rounds` rounds, so a shot gets three seeds. A flagged clip is made once more
with the next seed; flagged again, or flagged in the last round, it is turned off and its still is shown. A still
still flagged after the last round is kept and listed ("kept"; the check stage notes it): it need
not be perfect, and a shot flagged on every seed is often a false flag on what the prompt asked for. A reply the
judge gives that cannot be read is asked once more with a longer answer allowed; read neither time, it is no verdict
on the picture: nothing is rejected or turned off, and the item is listed with the kept ones (2026-12-07: s01e01's
clip b23a was turned off on two unreadable replies). Rejected seeds: runs/<series>/<ep>/qa/rejects.json. Verdict and every
judgement: qa/visual.json; a judgement is kept while its file is unchanged, so a rerun judges only what changed.
The stage itself fails only on an error.
"""
import subprocess
import sys
import time

import qa_visual
import stage_i2v
import stage_images
from comfy_client import pipeline_config
from common import (NO_WINDOW, ROOT, episode_args, for_each_episode, load_series, log, read_json, read_rejects,
                    read_timelines, run_dir, setup_env, write_json, write_rejects)
from common import visual_verdict as verdict_ok  # noqa: F401 (the check stage reads it from common)


class JudgeHolder:
    """One judge model for the whole stage run, loaded when the first item needs it and closed before the stills and
    clips stages run again (they need the card)."""

    def __init__(self, factory):
        self.factory, self.judge = factory, None

    def get(self):
        if self.judge is None:
            self.judge = self.factory()
        return self.judge

    def close(self):
        if self.judge is not None:
            self.judge.close()
            self.judge = None


def clip_picks(frames, used):
    """qa_visual.CLIP_FRAMES evenly spaced frames from the first `used` frames."""
    frames = frames[:max(1, min(used, len(frames)))]
    n = qa_visual.CLIP_FRAMES
    return [frames[int((len(frames) - 1) * k / (n - 1) + 0.5)] for k in range(n)]


def collect(ep):
    """The items to judge: every still some language's timeline uses, then each of those shots' current clip, then
    the episode's cover still if it has one."""
    rd = run_dir(ep["key"])
    on_screen = {}
    for timeline in read_timelines(ep).values():
        for s in timeline["shots"]:
            on_screen[s["id"]] = max(on_screen.get(s["id"], 0), s["end_f"] - s["start_f"])
    jobs = {j["id"]: j for j in stage_images.build_jobs(ep)}
    shots = {s["id"]: s for b in ep["beats"] for s in b["shots"]}
    items = []
    for sid in [s["id"] for b in ep["beats"] for s in b["shots"] if s["id"] in on_screen]:
        job = jobs[sid]
        seed = stage_images.picture_seed(job)
        if seed is None:
            raise RuntimeError("still %s is missing or out of date; run the stills stage first" % sid)
        items.append(dict(key="still:" + sid, kind="still", id=sid, images=[str(job["out"])], files=[job["out"]], seed=seed))
        if stage_i2v.clip_current(rd, shots[sid], ep["clip_style_tag"]):
            record_path = rd / "clips" / (sid + ".json")
            record = read_json(record_path)
            frames = sorted((rd / "clips" / sid).glob("f_*.png"))
            used = min(on_screen[sid], record.get("use_frames") or len(frames))
            items.append(dict(key="clip:" + sid, kind="clip", id=sid, images=[str(p) for p in clip_picks(frames, used)],
                              files=[record_path], seed=record["seed"]))
    if "cover" in jobs:
        job = jobs["cover"]
        seed = stage_images.picture_seed(job)
        if seed is None:
            raise RuntimeError("the cover still is missing or out of date; run the stills stage first")
        items.append(dict(key="still:cover", kind="still", id="cover", images=[str(job["out"])], files=[job["out"]],
                          seed=seed))
    return items


def signature(rd, files):
    return {p.relative_to(rd).as_posix(): [p.stat().st_size, p.stat().st_mtime_ns] for p in files}


RETRY_TOKENS = 600  # an unreadable reply is asked once more with this many tokens allowed


def judge_item(holder, it):
    """The judge's verdict on one item; an unreadable reply is asked once more, and unreadable twice is no verdict."""
    v = holder.get().judge(it["images"])
    if v.get("reason") == "unparseable":
        v = holder.get().judge(it["images"], max_new_tokens=RETRY_TOKENS)
    if v.get("reason") == "unparseable":
        return dict(defect=False, score=0.0, reason="no verdict: the judge's reply could not be read twice", unread=True)
    return v


def run(ep, rd, holder, collect_items, remake, rounds):
    """Judge, reject, remake, for at most `rounds` rounds; write qa/visual.json. Returns 0 (see the module doc)."""
    state = read_json(rd / "qa" / "visual.json", {})
    judged = state.get("judged", {})
    was_kept = {k["id"]: k["seed"] for k in state.get("kept", []) if k.get("kind", "still") == "still"}
    history = []
    for rnd in range(1, rounds + 1):
        items = collect_items(ep)
        for it in items:
            sig = signature(rd, it["files"])
            if judged.get(it["key"], {}).get("sig") == sig:
                continue
            v = judge_item(holder, it)
            judged[it["key"]] = dict(sig=sig, seed=it["seed"], flagged=bool(v["defect"]), score=round(float(v["score"]), 3),
                                     reason=v.get("reason", ""), **({"unread": True} if v.get("unread") else {}))
            log("%s %s: %s %s" % (ep["key"], it["key"], "FLAG" if judged[it["key"]]["flagged"] else "ok",
                                  judged[it["key"]]["reason"]))
        flagged = [it for it in items if judged[it["key"]]["flagged"]
                   and not (it["kind"] == "still" and was_kept.get(it["id"]) == it["seed"])]
        history.append(dict(round=rnd, items=len(items), flagged=[it["key"] for it in flagged]))
        if not flagged:
            break
        rejects = read_rejects(rd)
        bad_stills = {it["id"] for it in flagged if it["kind"] == "still"}
        new_seeds = bool(bad_stills)
        for it in flagged:
            if it["kind"] == "still":
                if rnd < rounds:
                    rejects["stills"].setdefault(it["id"], []).append(it["seed"])
            elif it["id"] in bad_stills:
                continue
            elif rejects["clips"].get(it["id"]) or rnd == rounds:
                rejects["clips_off"].append(it["id"])
                log("%s clip %s turned off; its still is shown" % (ep["key"], it["id"]))
            else:
                rejects["clips"].setdefault(it["id"], []).append(it["seed"])
                new_seeds = True
        write_rejects(rd, rejects)
        if rnd == rounds:
            break
        if new_seeds:
            holder.close()
            remake(ep)
    items = collect_items(ep)
    kept = [dict(id=it["id"], kind=it["kind"], seed=it["seed"], reason=judged[it["key"]]["reason"]) for it in items
            if (it["kind"] == "still" and judged.get(it["key"], {}).get("flagged")) or judged.get(it["key"], {}).get("unread")]
    files = {}
    (rd / "qa").mkdir(parents=True, exist_ok=True)
    for it in items:
        files.update(signature(rd, it["files"]))
    write_json(rd / "qa" / "visual.json", dict(passed=True, kept=kept, files=files, judged=judged, rounds=history,
                                               when=time.strftime("%Y-%m-%d %H:%M:%S")))
    log("%s visual check: passed%s" % (ep["key"], "; kept although flagged on every seed or not judged: " +
                                       ", ".join("%s (%s)" % (k["id"], k["reason"]) for k in kept) if kept else ""))
    return 0


def remake_stages(ep):
    """Run the stills and clips stages again for this episode; they redo only what is out of date."""
    for script in ("stage_images.py", "stage_i2v.py"):
        log("visual check: running %s for %s" % (script, ep["key"]))
        code = subprocess.call([sys.executable, str(ROOT / "scripts" / script), ep["slug"], ep["id"]], cwd=str(ROOT),
                               creationflags=NO_WINDOW)
        if code:
            raise RuntimeError("%s ended with exit %d" % (script, code))


def main(argv=None):
    setup_env()
    args = episode_args(__doc__).parse_args(argv)
    cfg = pipeline_config()["visual"]
    prompt = qa_visual.prompt_for(load_series(args.series).get("visual_look"))
    holder = JudgeHolder(lambda: qa_visual.VlmJudge(ROOT / cfg["model"], prompt=prompt))
    try:
        return for_each_episode(args.series, args.episodes,
                                lambda ep: run(ep, run_dir(ep["key"]), holder, collect, remake_stages, cfg["rounds"]),
                                args.results)
    finally:
        holder.close()


if __name__ == "__main__":
    sys.exit(main())
