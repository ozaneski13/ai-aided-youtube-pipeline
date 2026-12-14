"""Shared helpers for the episode pipeline. No third-party packages: both venvs import this."""
import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models"
FPS = 24
OUT_W, OUT_H = 1080, 1920
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def setup_env():
    """Keep caches inside the pilot folder and make console output UTF-8."""
    os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "hf"))
    os.environ.setdefault("TORCH_HOME", str(ROOT / ".cache" / "torch"))
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")


def series_root():
    """Where the series folders live: series/<slug>/series.json and series/<slug>/episodes/<ep>/episode.json.
    AIDIZI_SERIES points it elsewhere for one process (the tests use a fixture series)."""
    return Path(os.environ.get("AIDIZI_SERIES") or ROOT / "series")


def runs_root():
    """Where generated files go: runs/<slug>/ (shared by the series' episodes) and runs/<slug>/<ep>/."""
    return Path(os.environ.get("AIDIZI_RUNS") or ROOT / "runs")


def load_series(slug):
    return json.loads((series_root() / slug / "series.json").read_text(encoding="utf-8"))


def list_episodes(slug, root=None):
    """Episode ids of a series that have an episode file, ordered by the number after the last "e" (s01e11 before
    s01e100)."""
    folder = Path(root or series_root()) / slug / "episodes"
    return sorted((p.parent.name for p in folder.glob("*/episode.json")), key=episode_sort_key)


def episode_sort_key(ep_id):
    digits = ep_id.rpartition("e")[2]
    return (0, int(digits), ep_id) if digits.isdigit() else (1, 0, ep_id)


MERGED_TABLES = ("voices", "characters", "locations", "music")


def merge_episode(series, episode):
    """The episode file read on top of its series file: the tables are joined entry by entry (the episode may add a
    location or set a music seed), any other key the episode sets replaces the series' value."""
    ep = dict(series)
    for k, v in episode.items():
        ep[k] = dict(series.get(k, {}), **v) if k in MERGED_TABLES else v
    return ep


def load_episode(slug, ep_id):
    path = series_root() / slug / "episodes" / ep_id / "episode.json"
    ep = merge_episode(load_series(slug), json.loads(path.read_text(encoding="utf-8")))
    ep.update(id=ep_id, slug=slug, key="%s/%s" % (slug, ep_id))
    check_episode(ep)
    return ep


def episode_args(doc=None, langs=False):
    """<series> <episode> [<episode> ...] [--results FILE]: the arguments every stage takes; with langs, also
    [--langs en,tr] (the stages that work per language)."""
    ap = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("series")
    ap.add_argument("episodes", nargs="+")
    ap.add_argument("--results", default=None, help="write {episode: {ok, error, seconds}} to this file (night run)")
    if langs:
        ap.add_argument("--langs", default="", help="only these of the episode's languages, e.g. en,tr")
    return ap


def episode_languages(ep, only=""):
    """The episode's languages in series order (the first is the main language), or those named in `only`."""
    wanted = [x for x in only.split(",") if x]
    unknown = sorted(set(wanted) - set(ep["languages"]))
    if unknown:
        raise ValueError("%s: languages %s are not among the series' languages %s" % (ep["key"], unknown, ep["languages"]))
    return [lang for lang in ep["languages"] if not wanted or lang in wanted]


def text_for(ep, beat, lang):
    """A beat's line in a language: `text` in the first language, `text_i18n[lang]` in the others."""
    if lang == ep["languages"][0]:
        return beat["text"]
    value = beat.get("text_i18n", {}).get(lang)
    if value is None:
        raise ValueError("%s beat %s: no %s text (text_i18n.%s is missing)" % (ep.get("key"), beat["id"], lang, lang))
    return value


def field_for(ep, key, lang):
    """An episode-level text (title, next_title, series) in a language: `key` in the first language,
    `<key>_i18n[lang]` in the others."""
    if lang == ep["languages"][0]:
        return ep[key]
    value = ep.get(key + "_i18n", {}).get(lang)
    if value is None:
        raise ValueError("%s: no %s %s (%s_i18n.%s is missing)" % (ep.get("key"), lang, key, key, lang))
    return value


def for_each_episode(series, ep_ids, work, results_path=None):
    """work(ep) for every episode in order, in this one process (so a model loaded for the first serves the rest).
    A failure (an exception, SystemExit or a non-zero return) is logged and recorded; the next episode still runs.
    Returns 0 if every episode succeeded, else 1."""
    results = {}
    for ep_id in ep_ids:
        t0 = time.time()
        try:
            code = work(load_episode(series, ep_id))
            ok, error = not code, (None if not code else "returned %s" % code)
        except (Exception, SystemExit) as e:
            ok, error = False, "%s: %s\n%s" % (type(e).__name__, e, traceback.format_exc())
            log("%s/%s FAILED: %s: %s" % (series, ep_id, type(e).__name__, e))
        results[ep_id] = dict(ok=ok, error=error, seconds=round(time.time() - t0, 1))
        if results_path:
            write_json(results_path, results)
    return 0 if all(r["ok"] for r in results.values()) else 1


def check_episode(ep):
    """Refuse an episode with a beat that has no shots or no voice, or two shots with the same id."""
    problems, seen = [], set()
    for beat in ep["beats"]:
        if not beat.get("shots"):
            problems.append("beat %s has no shots" % beat["id"])
        if beat["speaker"] not in ep["voices"]:
            problems.append("beat %s: speaker %s has no voice" % (beat["id"], beat["speaker"]))
        for shot in beat.get("shots", []):
            if shot["id"] in seen:
                problems.append("shot id %s is used twice" % shot["id"])
            seen.add(shot["id"])
    if problems:
        raise ValueError("episode file: " + "; ".join(problems))


def run_dir(key, *parts):
    """runs/<slug>/<ep>/<parts>, created if missing. key: the episode's "slug/ep" (load_episode sets ep["key"])."""
    path = runs_root().joinpath(*key.split("/"), *parts)
    path.mkdir(parents=True, exist_ok=True)
    return path


def run_path(key, *parts):
    """runs/<slug>/<ep>/<parts> like run_dir, but nothing is created (for reading). Per-language outputs live in
    runs/<slug>/<ep>/<lang>/."""
    return runs_root().joinpath(*key.split("/"), *parts)


def read_timelines(ep):
    """{language: timeline} for each of the episode's languages whose timeline exists."""
    found = {lang: read_json(run_path(ep["key"], lang, "timeline.json")) for lang in ep["languages"]}
    return {lang: t for lang, t in found.items() if t is not None}


def series_dir(slug, *parts):
    """runs/<slug>/<parts>: generated files every episode of the series shares (reference sheets, voices)."""
    path = runs_root().joinpath(slug, *parts)
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def read_rejects(rd):
    """Seeds the visual check rejected in an episode (rd: its run folder): {"stills": {shot: [seed]}, "clips": {shot:
    [seed]}, "clips_off": [shot]}. The stills and clips stages skip those seeds; a shot in clips_off shows its still."""
    data = read_json(Path(rd) / "qa" / "rejects.json", {})
    return {"stills": data.get("stills", {}), "clips": data.get("clips", {}), "clips_off": data.get("clips_off", [])}


def write_rejects(rd, data):
    (Path(rd) / "qa").mkdir(parents=True, exist_ok=True)
    write_json(Path(rd) / "qa" / "rejects.json", data)


def visual_verdict(rd):
    """(ok, detail, kept) for the check stage: the verdict exists, passed, and every file it judged is unchanged;
    kept: "shot: reason" of each still kept although flagged on every seed, and of each item the judge gave no
    readable verdict on ("clip shot: ...")."""
    v = read_json(Path(rd) / "qa" / "visual.json")
    if v is None:
        return False, "no visual check verdict (qa/visual.json); run the visual stage", []
    kept = ["%s%s: %s" % ("" if k.get("kind", "still") == "still" else k["kind"] + " ", k["id"], k["reason"])
            for k in v.get("kept", [])]
    if not v["passed"]:
        return False, "not passed", kept
    def same(rel, size, mtime):
        path = Path(rd) / rel
        return path.exists() and [path.stat().st_size, path.stat().st_mtime_ns] == [size, mtime]
    changed = [rel for rel, (size, mtime) in v["files"].items() if not same(rel, size, mtime)]
    if changed:
        return False, "changed after the visual check: " + ", ".join(changed), kept
    return True, "%d files judged%s" % (len(v["files"]), ", %d kept although flagged or not judged" % len(kept) if kept else ""), kept


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def memory_free_gb():
    """Free physical RAM and free commit charge, in GiB."""
    st = _MemoryStatus()
    st.dwLength = ctypes.sizeof(st)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
    return st.ullAvailPhys / 2 ** 30, st.ullAvailPageFile / 2 ** 30


def memory_gate(min_ram_gb=3.0, min_commit_gb=8.0, min_vram_gb=10.0, wait_s=1800):
    """Wait until the machine has room for a model load (free RAM, commit charge and VRAM on the card, which other
    programs such as a game may hold); give up after wait_s. If nvidia-smi cannot be read, VRAM is not checked."""
    deadline = time.time() + wait_s
    said_no_smi = False
    last_said = None
    while True:
        ram, commit = memory_free_gb()
        try:
            vram = gpu_memory_mib()[1] / 1024
        except Exception as e:
            vram = None
            if not said_no_smi:
                log("memory gate: cannot read free VRAM from nvidia-smi (%s: %s); not checking VRAM"
                    % (type(e).__name__, e))
                said_no_smi = True
        if ram >= min_ram_gb and commit >= min_commit_gb and (vram is None or vram >= min_vram_gb):
            return ram, commit, vram
        free = "%.1f GiB RAM, %.1f GiB commit and %s free" % (
            ram, commit, "unknown VRAM" if vram is None else "%.1f GiB VRAM" % vram)
        if time.time() > deadline:
            raise RuntimeError("memory gate: %s after %.0f min, need %.1f, %.1f and %.1f GiB VRAM"
                               % (free, wait_s / 60, min_ram_gb, min_commit_gb, min_vram_gb))
        if last_said is None or time.time() - last_said >= 60:
            log("memory gate waiting: " + free)
            last_said = time.time()
        time.sleep(15)


def gpu_memory_mib():
    """(used, free) VRAM in MiB for the whole card, all processes included."""
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.free", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    used, free = (int(x) for x in out.strip().splitlines()[0].split(","))
    return used, free


@contextmanager
def timed(key, stage, lang=None, **extra):
    """Append one record to runs/<slug>/<ep>/timings.json (runs/<slug>/<ep>/<lang>/timings.json for a language's
    work): how long the block took and how many items it made."""
    record = dict(stage=stage, started=time.strftime("%Y-%m-%d %H:%M:%S"), **extra)
    t0 = time.time()
    try:
        yield record
    finally:
        record["seconds"] = round(time.time() - t0, 2)
        path = run_dir(key, *([lang] if lang else [])) / "timings.json"
        rows = read_json(path, [])
        rows.append(record)
        write_json(path, rows)
        log("timing %s: %.1f s %s" % (stage, record["seconds"],
                                      {k: v for k, v in record.items() if k not in ("stage", "started", "seconds")}))


def run_quiet(cmd, log_path=None, **kw):
    """Run a console program without opening a window; returns the CompletedProcess."""
    cmd = [str(c) for c in cmd]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          creationflags=NO_WINDOW, **kw)
    if log_path:
        Path(log_path).write_text("$ %s\n\n%s\n%s" % (" ".join(cmd), proc.stdout, proc.stderr), encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError("command failed (%d): %s\n%s" % (proc.returncode, " ".join(cmd[:6]), proc.stderr[-1500:]))
    return proc


def loudness(path):
    """(integrated loudness in LUFS, true peak in dBFS) of a sound or video file, measured by ffmpeg."""
    err = run_quiet(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0",
                     "-af", "ebur128=peak=true", "-f", "null", "-"]).stderr
    tail = err[err.rindex("Summary:"):]
    return (float(re.search(r"I:\s+(-?[\d.]+) LUFS", tail).group(1)),
            float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", tail).group(1)))


class _JobLimits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION (basic limits, I/O counters, memory limits)."""
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", ctypes.c_uint32), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32), ("SchedulingClass", ctypes.c_uint32),
                ("IoCounters", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


_JOBS = []  # job handles stay open for the life of this process; closing one would kill its children


def tie_to_parent(proc):
    """Put a child in a job object that Windows closes, killing the child, when this process ends in any way."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    k32.CreateJobObjectW.restype = ctypes.c_void_p
    k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    k32.SetInformationJobObject.restype = ctypes.c_int
    k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k32.AssignProcessToJobObject.restype = ctypes.c_int
    job = k32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    _JOBS.append(job)
    limits = _JobLimits(LimitFlags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):  # 9: extended limits
        raise ctypes.WinError(ctypes.get_last_error())
    if not k32.AssignProcessToJobObject(job, int(proc._handle)):
        raise ctypes.WinError(ctypes.get_last_error())


def kill_tree(pid):
    """Stop one of OUR processes and its children."""
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
