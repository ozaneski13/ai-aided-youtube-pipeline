"""Night run: several episodes of one series in a row, stage by stage, so every model is loaded once per stage
(speech for all episodes, then timelines, stills, clips, music, renders, checks). No third-party packages: it starts
each stage in its own environment and process, like scripts/run_episode.sh does for one episode.

Usage: python scripts/night_run.py <series> (<episode> ... | --next N) [--stages a,b] [--night NAME]
  --next N   the first N episodes of the series (in name order) that have no passed check yet
  --stages   a subset of: speech,timeline,stills,clips,visual,music,render,check (default: all, in that order)
  --night    report name; default is the date the night began (a run started before noon belongs to the
             previous evening), so a relaunch the same morning writes into the same report

Resumable: every stage skips what is already made and current, so after a kill the same command carries on.
An episode that fails a stage is left out of the later stages; the others go on.
Report: runs/<series>/nights/<night>.json and .md (what was made, seconds per stage, what failed).

One GPU user at a time: the run takes the morning run's lock (runs/morning.lock). Held by a live process that is not
an ancestor of this one nor named by AIDIZI_LOCK_OWNER: exit 0 with a log line. Held by the morning run that started
this (an ancestor, or the owner AIDIZI_LOCK_OWNER names): run under it.
Per-episode check results: the "check" stage's entry in the attempt (its results) and each language's check report
(runs/<series>/<ep>/<lang>/check/report.json, "failed" lists the failed checks); the morning run uses both to tell a
failed check from a night that stopped before one.
control/PAUSE_ALL present before a stage: stop, report the stages done so far as paused, exit 0.
"""
import argparse
import ctypes
import datetime
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import morning_run  # noqa: E402
import story  # noqa: E402
from common import NO_WINDOW, ROOT, list_episodes, load_episode, log, read_json, run_path, series_dir, write_json  # noqa: E402

VENV = {"tts": ROOT / ".venv-tts" / "Scripts" / "python.exe", "comfy": ROOT / ".venv-comfy" / "Scripts" / "python.exe"}
STAGES = [("speech", "stage_tts.py", "tts"), ("timeline", "stage_timeline.py", "tts"), ("stills", "stage_images.py", "comfy"),
          ("clips", "stage_i2v.py", "comfy"), ("visual", "stage_visual.py", "comfy"),
          ("music", "stage_music.py", "comfy"), ("render", "stage_render.py", "comfy"),
          ("check", "stage_check.py", "tts")]
CACHE_ENV = {"UV_CACHE_DIR": ROOT / ".cache" / "uv", "HF_HOME": ROOT / ".cache" / "hf", "TORCH_HOME": ROOT / ".cache" / "torch",
             "HF_HUB_DISABLE_TELEMETRY": "1", "HF_HUB_DISABLE_XET": "1", "PYTHONUTF8": "1"}


def night_name(now=None):
    """The date the night began: before noon counts as the previous evening."""
    now = now or datetime.datetime.now()
    return (now - datetime.timedelta(hours=12)).strftime("%Y-%m-%d")


def check_reports(slug, ep_id):
    """{language: its check report, or None before the check ran} for every language of the episode."""
    langs = load_episode(slug, ep_id)["languages"]
    return {lang: read_json(run_path("%s/%s" % (slug, ep_id), lang, "check", "report.json")) for lang in langs}


def check_passed(slug, ep_id):
    """An episode has passed when every one of its languages has passed."""
    return all(r is not None and not r.get("failed") for r in check_reports(slug, ep_id).values())


def next_episodes(slug, n):
    return [e for e in list_episodes(slug) if not check_passed(slug, e)][:n]


def made_since(key, langs, started):
    """Records the stages appended to the episode's timings.json and its languages' since `started` (a
    'YYYY-mm-dd HH:MM:SS' string)."""
    paths = [run_path(key, "timings.json")] + [run_path(key, lang, "timings.json") for lang in langs]
    rows = [r for path in paths for r in read_json(path, [])]
    return [{k: v for k, v in r.items() if k not in ("per_item",)} for r in rows if r.get("started", "") >= started]


def run_stage(script, venv, slug, episodes, results_path, log_path):
    """One stage for the given episodes in one process. Returns (exit code, {episode: result})."""
    if results_path.exists():
        results_path.unlink()
    env = dict(os.environ, **{k: str(v) for k, v in CACHE_ENV.items()})
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write("\n=== %s %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), script, " ".join(episodes)))
        fh.flush()
        code = subprocess.call([str(VENV[venv]), str(ROOT / "scripts" / script), slug, *episodes, "--results", str(results_path)],
                               stdout=fh, stderr=subprocess.STDOUT, env=env, cwd=str(ROOT), creationflags=NO_WINDOW)
    results = read_json(results_path, {})
    for ep in episodes:
        if ep not in results:
            results[ep] = dict(ok=False, error="the stage ended (exit %d) without a result for this episode; see %s" % (code, log_path.name))
    return code, results


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


def ancestors():
    """Process ids above this one, parent first. A venv's python.exe is a launcher that starts the real interpreter
    as its child, so the morning run is this process's grandparent, not its parent."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snap is None or snap == ctypes.c_void_p(-1).value:
        return [os.getppid()]
    parent = {}
    entry = PROCESSENTRY32W(dwSize=ctypes.sizeof(PROCESSENTRY32W))
    try:
        ok = k32.Process32FirstW(ctypes.c_void_p(snap), ctypes.byref(entry))
        while ok:
            parent[entry.th32ProcessID] = entry.th32ParentProcessID
            ok = k32.Process32NextW(ctypes.c_void_p(snap), ctypes.byref(entry))
    finally:
        k32.CloseHandle(ctypes.c_void_p(snap))
    chain, pid = [], os.getpid()
    while pid in parent and parent[pid] and parent[pid] not in chain and len(chain) < 16:
        pid = parent[pid]
        chain.append(pid)
    return chain


def write_report(path, report):
    write_json(path.with_suffix(".json"), report)
    lines = ["# Night %s, series %s" % (report["night"], report["series"]), ""]
    for attempt in report["attempts"]:
        lines.append("## Run started %s, ended %s" % (attempt["started"], attempt.get("ended") or "(did not end)"))
        if attempt.get("paused"):
            lines.append("Stopped: %s" % attempt["paused"])
        lines.append("Episodes: %s" % ", ".join(attempt["episodes"]))
        lines.append("")
        lines.append("| Stage | Seconds | Episodes | Failed |")
        lines.append("|---|---|---|---|")
        for st in attempt["stages"]:
            failed = "; ".join("%s: %s" % (e, r["error"].splitlines()[0][:160]) for e, r in st["results"].items() if not r["ok"])
            lines.append("| %s | %.0f | %s | %s |" % (st["stage"], st["seconds"], ", ".join(st["episodes"]), failed or "-"))
        lines.append("")
        for ep, info in attempt.get("episodes_out", {}).items():
            lines.append("### %s" % ep)
            for lang, video in info["videos"].items():
                lines.append("- final file %s: %s" % (lang, video or "none"))
            lines.append("- check: %s" % info["check"])
            for row in info["made"]:
                extra = ", ".join("%s=%s" % (k, v) for k, v in row.items() if k not in ("stage", "started", "seconds"))
                lines.append("- made: %s %.0f s%s" % (row["stage"], row["seconds"], " (%s)" % extra if extra else ""))
            lines.append("")
    path.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def episode_summary(slug, ep_id, started):
    key = "%s/%s" % (slug, ep_id)
    reports = check_reports(slug, ep_id)
    videos = {lang: run_path(key, lang, "render", "%s_%s.mp4" % (ep_id, lang)) for lang in reports}
    if check_passed(slug, ep_id):
        notes = ["%s: %s" % (lang, n) for lang, r in reports.items() for n in r.get("notes", [])]
        check = "passed" + (" (%d notes: %s)" % (len(notes), "; ".join(notes)) if notes else "")
    else:
        check = "; ".join("%s: %s" % (lang, "not run" if r is None else "FAILED: " + ", ".join(r["failed"]) if r.get("failed")
                                      else "passed") for lang, r in reports.items())
    return dict(videos={lang: str(v) if v.exists() else None for lang, v in videos.items()}, check=check,
                made=made_since(key, list(reports), started))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("series")
    ap.add_argument("episodes", nargs="*")
    ap.add_argument("--next", type=int, default=0)
    ap.add_argument("--stages", default=",".join(s[0] for s in STAGES))
    ap.add_argument("--night", default=None)
    args = ap.parse_args(argv)
    slug = args.series
    wanted_stages = [s for s in args.stages.split(",") if s]
    unknown = set(wanted_stages) - {s[0] for s in STAGES}
    if unknown:
        raise SystemExit("unknown stage(s): %s" % ", ".join(sorted(unknown)))
    episodes = list(args.episodes) or next_episodes(slug, args.next)
    if not episodes:
        log("night run: no episode to make")
        return 0
    held = morning_run.hold_lock("night run")
    if held is None:
        return 0
    try:
        return produce(slug, episodes, wanted_stages, args.night)
    finally:
        if held:
            morning_run.release_lock(morning_run.lock_path())


def produce(slug, episodes, wanted_stages, night):
    night = night or night_name()
    nights = series_dir(slug, "nights")
    path = nights / night
    report = read_json(path.with_suffix(".json"), dict(night=night, series=slug, attempts=[]))
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    attempt = dict(started=started, ended=None, episodes=episodes, stages=[])
    report["attempts"].append(attempt)
    write_report(path, report)
    log("night %s, series %s: %s" % (night, slug, ", ".join(episodes)))
    alive = list(episodes)
    pause = story.control_dir() / "PAUSE_ALL"
    for name, script, venv in STAGES:
        if name not in wanted_stages or not alive:
            continue
        if pause.exists():
            attempt["paused"] = "paused before stage %s: %s is present" % (name, pause)
            log("night run %s" % attempt["paused"])
            break
        t0 = time.time()
        log("stage %s: %s" % (name, ", ".join(alive)))
        code, results = run_stage(script, venv, slug, alive, nights / ("%s_%s.result.json" % (night, name)),
                                  nights / ("%s.log" % night))
        st = dict(stage=name, seconds=round(time.time() - t0, 1), episodes=list(alive), exit=code, results=results)
        attempt["stages"].append(st)
        failed = [e for e in alive if not results[e]["ok"]]
        for e in failed:
            log("stage %s FAILED for %s: %s" % (name, e, results[e]["error"].splitlines()[0]))
        if name != "check":
            alive = [e for e in alive if e not in failed]
        write_report(path, report)
    attempt["episodes_out"] = {e: episode_summary(slug, e, started) for e in episodes}
    attempt["ended"] = time.strftime("%Y-%m-%d %H:%M:%S")
    write_report(path, report)
    bad = [e for e in episodes if not attempt["episodes_out"][e]["check"].startswith("passed") and "check" in wanted_stages]
    log("night run done: report %s.md%s" % (path, "; not finished: " + ", ".join(bad) if bad else ""))
    if attempt.get("paused"):
        return 0
    return 1 if any(not r["ok"] for st in attempt["stages"] for r in st["results"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
