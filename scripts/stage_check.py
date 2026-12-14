"""Stage: check, per language. Measures the finished file instead of trusting the pipeline. Run with .venv-tts.

Usage: python scripts/stage_check.py <series> <episode id> [<episode id> ...] [--langs en,tr]
Writes runs/<series>/<ep>/<lang>/check/: report.json, sheet.jpg (one frame every 3 s), frame_*.jpg (full size)
A file that starts with an opening (render/opening.json, ruling 64) is checked as the opening's words, then the episode
shifted by the opening's length.
Exit code 1 if a hard check fails in any language: an episode passes only when every language passes.
"""
import bisect
import json
import re
import subprocess
import sys

import numpy as np

from common import (FPS, NO_WINDOW, OUT_H, OUT_W, episode_args, episode_languages, for_each_episode, log, loudness,
                    read_json, run_dir, run_quiet, visual_verdict, write_json)
from languages import norm_words
from opening import offset as opening_offset
from stage_tts import Checker, allowed_errors, edit_distance, heard_as_written, speech_conf, tts_text_for

SHORTS_LIMIT = 180.0


def probe(path):
    out = run_quiet(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path]).stdout
    data = json.loads(out)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    audio = next(s for s in data["streams"] if s["codec_type"] == "audio")
    return dict(seconds=float(data["format"]["duration"]), megabytes=round(int(data["format"]["size"]) / 2 ** 20, 1),
                mbit=round(int(data["format"]["bit_rate"]) / 1e6, 2),
                video=dict(codec=video["codec_name"], profile=video.get("profile"), width=video["width"],
                           height=video["height"], rate=video["r_frame_rate"], pix_fmt=video["pix_fmt"]),
                audio=dict(codec=audio["codec_name"], rate=int(audio["sample_rate"]), channels=audio["channels"]))


def black_parts(path):
    """(start, end) of every stretch that is black for 0.4 s or more: a failed image shows up here."""
    err = run_quiet(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-an", "-vf", "blackdetect=d=0.4:pix_th=0.08",
                     "-f", "null", "-"]).stderr
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)]


def audio_16k(path):
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1",
                          "-ar", "16000", "-f", "f32le", "-"], capture_output=True, creationflags=NO_WINDOW).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def heard_words(audio, checker, lang, names=None, offset=0.0):
    """(word, start, end) for every word the recogniser hears in the 16 kHz audio in that language, in the compared
    form (heard_as_written with `names`); times shifted by `offset`."""
    return [(w, start + offset, end + offset)
            for word, start, end in heard_as_written(checker.hear(audio, 16000, lang), names or {}, lang)
            for w in norm_words(word, lang)]


def rehear_bad_lines(lines, heard, hear_window):
    """Over a whole file the recogniser sometimes skips a stretch it hears fine on its own. Each line bad_lines finds
    is heard again in its own window (hear_window(start, end) -> (word, start, end)), and those words replace the
    words heard there. Returns (heard, ids heard again)."""
    bad = [b[0] for b in bad_lines(lines, heard)]
    if not bad:
        return heard, []
    cuts = [(a[2] + b[1]) / 2 for a, b in zip(lines, lines[1:])]
    edges = [float("-inf")] + cuts + [float("inf")]
    index = {line[0]: i for i, line in enumerate(lines)}
    for lid in bad:
        i = index[lid]
        a, b = edges[i], edges[i + 1]
        heard = [h for h in heard if not a <= (h[1] + h[2]) / 2 < b] + \
            hear_window(max(a, 0.0), b if b != float("inf") else lines[-1][2] + 1.0)
    return sorted(heard, key=lambda h: h[1]), bad


def bad_lines(lines, heard):
    """(id, errors, words) of each line with more than half its words wrong. lines: (id, speech start, speech end,
    script words) in order; heard: (word, start, end). A word belongs to the line whose window holds its middle;
    two windows meet in the middle of the pause between their lines."""
    cuts = [(a[2] + b[1]) / 2 for a, b in zip(lines, lines[1:])]
    said = [[] for _ in lines]
    for word, start, end in heard:
        said[bisect.bisect(cuts, (start + end) / 2)].append(word)
    bad = []
    for (lid, _, _, words), got in zip(lines, said):
        errors = edit_distance(words, got)
        if errors > len(words) / 2:
            bad.append((lid, errors, len(words)))
    return bad


_CHECKER = []


def checker():
    """The recogniser, loaded once per process."""
    if not _CHECKER:
        _CHECKER.append(Checker())
    return _CHECKER[0]


def script_words(ep, lang):
    """{beat id: the words of its line in that language, in the compared form}."""
    return {beat["id"]: norm_words(tts_text_for(ep, beat, lang, names=False), lang) for beat in ep["beats"]}


def make(ep, langs):
    failed = [lang for lang in langs if check_language(ep, lang)]
    if failed:
        log("check: %s failed in %s" % (ep["key"], ", ".join(failed)))
    return 1 if failed else 0


def check_language(ep, lang):
    """Every check of one language's final file; returns 1 if a hard check failed."""
    ep_id, key = ep["id"], ep["key"]
    rd, ld = run_dir(key), run_dir(key, lang)
    out_dir = run_dir(key, lang, "check")
    timeline = read_json(ld / "timeline.json")
    video = ld / "render" / ("%s_%s.mp4" % (ep_id, lang))
    report = probe(video)
    opening = read_json(ld / "render" / "opening.json")
    shift = opening_offset(ld / "render")
    expected = timeline["seconds"] + shift
    if opening:
        report["opening"] = {k: opening[k] for k in ("beat", "side", "hook", "words", "seconds")}
    fails = []

    def expect(name, ok, detail):
        report.setdefault("checks", {})[name] = dict(ok=bool(ok), detail=detail)
        if not ok:
            fails.append(name)
        log("%s %s %s: %s" % (lang, "ok  " if ok else "FAIL", name, detail))

    v, a = report["video"], report["audio"]
    expect("picture", (v["codec"], v["width"], v["height"], v["rate"], v["pix_fmt"]) == ("h264", OUT_W, OUT_H, "%d/1" % FPS, "yuv420p"),
           "%s %s %dx%d %s %s" % (v["codec"], v["profile"], v["width"], v["height"], v["rate"], v["pix_fmt"]))
    expect("sound format", (a["codec"], a["rate"], a["channels"]) == ("aac", 48000, 2), "%s %d Hz %d ch" % (a["codec"], a["rate"], a["channels"]))
    expect("length", report["seconds"] <= SHORTS_LIMIT - 5 and abs(report["seconds"] - expected) < 0.25,
           "%.2f s (timeline %.2f s%s, Shorts limit %d s)" % (report["seconds"], timeline["seconds"],
                                                            " + opening %.2f s" % shift if opening else "", SHORTS_LIMIT))

    lufs, peak = loudness(video)
    report["lufs"], report["true_peak"] = lufs, peak
    expect("loudness", abs(lufs + 14) <= 1.0 and peak <= -1.0, "%.1f LUFS, true peak %.1f dBFS (target -14, -1.5)" % (lufs, peak))

    edge = 0.6
    black = [(s, e) for s, e in black_parts(video) if e > edge and s < report["seconds"] - edge]
    report["black_parts"] = black
    expect("no black picture", not black, "none" if not black else str(black))
    visual_ok, visual_detail, kept = visual_verdict(rd)
    expect("visual check", visual_ok, visual_detail)

    script = script_words(ep, lang)
    target = [w for beat in ep["beats"] for w in script[beat["id"]]]
    names = speech_conf(ep, lang).get("spoken_names", {})
    audio = audio_16k(video)
    lines = [(b["id"], b["speech_start"] + shift, b["speech_end"] + shift, script[b["id"]]) for b in timeline["beats"]]
    if opening:
        said = [w for word, _, _ in heard_as_written([(t, 0, 0) for t in opening["words"].split()], names, lang)
                for w in norm_words(word, lang)]  # the take's own heard words, in the form the check compares
        target = said + target
        lines.insert(0, ("opening", opening["speech_start"], opening["speech_end"], said))
    heard_timed, again = rehear_bad_lines(
        lines, heard_words(audio, checker(), lang, names),
        lambda a, b: heard_words(audio[int(a * 16000):int(b * 16000)], checker(), lang, names, offset=a))
    heard = [w for w, _, _ in heard_timed]
    errors = edit_distance(target, heard)
    report["speech"] = dict(script_words=len(target), heard_words=len(heard), errors=errors,
                            error_rate=round(errors / len(target), 4), heard=" ".join(heard), heard_again=again)
    expect("speech under music", errors / len(target) <= 0.05, "%d of %d words differ (%.1f %%)" % (errors, len(target), 100 * errors / len(target)))
    bad = bad_lines(lines, heard_timed)
    report["speech"]["bad_lines"] = bad
    expect("every line heard", not bad, "no line has more than half its words wrong" if not bad else
           ", ".join("%s: %d of %d words wrong" % b for b in bad))

    notes = ["visual check kept this although flagged on every seed or not judged, look at it: %s" % k for k in kept]
    for beat in ep["beats"]:
        take = read_json(ld / "tts" / (beat["id"] + ".json"))
        if not take["accepted"]:
            n = len(script[beat["id"]])
            reason = ("%d word errors" % take["errors"] if take["errors"] > allowed_errors(n)
                      else "speaking rate %.1f words/s" % (n / take["duration"]))
            notes.append("line %s was kept although its take was not accepted: %s" % (beat["id"], reason))
    music = read_json(rd / "music.json")
    if music and music["silent_from"] is not None:
        notes.append("music goes silent from %.1f s" % music["silent_from"])
    for note in notes:
        log("note %s" % note)
    report["notes"] = notes

    run_quiet(["ffmpeg", "-hide_banner", "-y", "-i", video, "-an", "-vf", "fps=1/3,scale=180:-1,tile=10x6",
               "-frames:v", "1", "-q:v", "3", out_dir / "sheet.jpg"])
    marks = {"title": 1.5, "q1": report["seconds"] * 0.25, "mid": report["seconds"] * 0.5, "q3": report["seconds"] * 0.75,
             "card": report["seconds"] - 1.0}
    for name, t in marks.items():
        run_quiet(["ffmpeg", "-hide_banner", "-y", "-ss", "%.2f" % t, "-i", video, "-an", "-frames:v", "1", "-q:v", "3",
                   out_dir / ("frame_%s.jpg" % name)])

    report["failed"] = fails
    write_json(out_dir / "report.json", report)
    passed = "all passed" + (" (%d notes)" % len(notes) if notes else "")
    log("check %s: %s" % (lang, passed if not fails else "FAILED: " + ", ".join(fails)))
    return 1 if fails else 0


def main(argv=None):
    args = episode_args(__doc__, langs=True).parse_args(argv)
    return for_each_episode(args.series, args.episodes, lambda ep: make(ep, episode_languages(ep, args.langs)), args.results)


if __name__ == "__main__":
    sys.exit(main())
