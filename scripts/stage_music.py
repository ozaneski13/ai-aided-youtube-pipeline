"""Stage: music. One instrumental underscore for the whole episode with ACE-Step 1.5, shared by its languages and
as long as the longest one. A track that goes silent before the episode ends is made again with another seed.
Run with .venv-comfy.

Usage: python scripts/stage_music.py <series> <episode id> [<episode id> ...]
"""
import math
import os
import re
import sys
import time
import zlib

import graphs
from comfy_client import LazyComfy
from common import episode_args, for_each_episode, log, read_json, read_timelines, run_dir, run_quiet, series_dir, setup_env, timed, write_json

MAX_TRIES = 5
EXTRA = 1.3  # the model ends its piece before the requested length, so ask for more than the episode needs


def first_silence(path, upto):
    """Start of the first stretch quieter than -45 dB for 2.5 s or more within the first `upto` seconds, or None."""
    err = run_quiet(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", "silencedetect=n=-45dB:d=2.5",
                     "-f", "null", "-"]).stderr
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", err)]
    return next((s for s in starts if s < upto), None)


def music_current(record, needed):
    """The track's record says it was made for at least the episode's present length (0.5 s tolerance)."""
    return record is not None and record["needed"] >= needed - 0.5


def needed_seconds(ep, timelines):
    """The longest language's timeline, or the series' music length before any timeline exists."""
    return max(t["seconds"] for t in timelines.values()) if timelines else ep["music"]["seconds"]


def make(ep, lazy):
    ep_id, key = ep["id"], ep["key"]
    rd = run_dir(key)
    out, record_path = rd / "music.flac", rd / "music.json"
    needed = needed_seconds(ep, read_timelines(ep))
    record = read_json(record_path)
    if out.exists() and record is None:
        length = float(run_quiet(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out]).stdout)
        if length >= needed and first_silence(out, needed) is None:
            record = dict(seed=None, needed=round(needed, 3), silent_from=None, tries=None)
            write_json(record_path, record)
            log("music: the track without a record is %.1f s and has no silence within %.1f s; recorded as made for it"
                % (length, needed))
    if out.exists():
        if music_current(record, needed):
            log("music: nothing to do")
            return 0
        log("music: the track is too short or goes silent for a %.1f s episode; making a new one" % needed)
    seconds = math.ceil(needed * EXTRA)
    base_seed = ep["music"].get("seed", zlib.crc32(ep_id.encode()) % 2 ** 31)
    tags = ep["music"]["tags"] + ", instrumental, no vocals"
    best = None
    with lazy.use() as comfy:
        with timed(key, "music", audio_seconds=seconds) as rec:
            for attempt in range(MAX_TRIES):
                seed = base_seed + attempt
                graph = graphs.ace_step(tags, seconds, ep["music"]["bpm"], seed, "%s/music_%d_%d" % (key, seed, int(time.time())))
                track = comfy.run_resilient(graph)["save"][0]
                gap = first_silence(track, needed)
                if best is None or (gap or needed) > best[0]:
                    best = (gap or needed, track, seed)
                if gap is None:
                    break
                log("music seed %d goes silent at %.0f s of %.0f s; trying another seed" % (seed, gap, needed))
            rec.update(tries=attempt + 1, seed=best[2], silent_from=None if best[0] >= needed else round(best[0], 1))
            os.replace(best[1], out)
            write_json(record_path, dict(seed=best[2], needed=round(needed, 3), silent_from=rec["silent_from"], tries=rec["tries"]))
    log("music: %s (seed %d, %d s requested for a %.0f s episode)" % (out.name, best[2], seconds, needed))
    return 0


def main(argv=None):
    setup_env()
    args = episode_args(__doc__).parse_args(argv)
    with LazyComfy(series_dir(args.series, "logs") / "comfy_music.log") as lazy:
        return for_each_episode(args.series, args.episodes, lambda ep: make(ep, lazy), args.results)


if __name__ == "__main__":
    sys.exit(main())
