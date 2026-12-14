"""Morning run: produce the oldest ready story day of a series, upload what is finished, write the morning report.
Started by the Windows task ai-dizi-sabah (scripts/register_morning_task.bat) with pythonw, so nothing it starts opens
a window. No third-party packages; no language model is called.

Usage: python scripts/morning_run.py <series> [--night NAME] [--dry-run] [--no-upload] [--wait-minutes M]
                                     [--night-hours H] [--upload-hours H] [--total-hours H] [--min-free-gb G]
                                     [--resume-only]

1. control/PAUSE_ALL present: exit 0, nothing done but a short report ("paused by control/PAUSE_ALL").
2. One copy at a time: runs/morning.lock holds the owner's pid and that process's creation time, made in one step. A
   lock whose owner has ended, whose pid now belongs to another process, or that is empty or unreadable is taken over.
   A second copy exits 0 and adds a line to the day's report. night_run.py and upload.py take the same lock (and run
   under the morning run that started them: it is an ancestor, or AIDIZI_LOCK_OWNER, set for the children, names it).
3. The day: the oldest queue file series/<slug>/queue/day-NNN.json with status "ready" whose episodes have not all
   passed the check (a ready day whose episodes all passed is marked "produced" without work). With none ready it
   waits up to --wait-minutes for the story task to write one; with none then, the report says "needs attention: no
   ready story day". PAUSE_ALL while waiting: a short report, exit 0.
4. With at least --min-free-gb free on the runs drive: scripts/night_run.py <series> <the day's episodes> --night
   <local date>, as a child tied to this process (it dies with it) and stopped after --night-hours. Every episode
   passed: the day is marked "produced". An episode that reached the check stage and failed its check: the day's
   "attempts" grows by one; at MAX_ATTEMPTS it is marked "failed" (with "failed_episodes"). A night that stopped
   before a check result (crash, time limit, busy port, out of memory, memory gate) is a machine problem: reported as
   deferred (exit 75) with its reason, not counted; the day's "machine_deferrals" counts such runs in a row, and the
   second one in a row makes the report "needs attention". The series is a serial: while a day is "failed", nothing
   more is produced or uploaded after it (earlier produced days still upload), every report says so at the top, and
   production resumes when the day's status is set back to "ready" by hand. A night stopped by PAUSE_ALL is reported
   as paused (exit 0) and does not count.
4b. Catching up (after the PC was off or runs were missed): when the day passed and fewer than AHEAD_DAYS days of
   episodes are made but not out on YouTube yet, the next ready day is produced too (night name <date>-2, -3), up to
   MAX_DAYS_PER_RUN days, and only while CATCH_UP_MARGIN times the first day's night time plus --upload-hours is left.
5. Unless --no-upload, PAUSE_UPLOAD or PAUSE_ALL: scripts/upload.py for the episodes of every "produced" day, in order,
   plus the passed first episodes of an unfinished day; stopped after --upload-hours. A day whose episodes have a video,
   a cover and a playlist entry on every channel of the series file is marked "uploaded". The uploader's FAILED and
   DEFERRED lines go into the report; its NOT CONFIGURED lines (exit 78: a sign-in file is missing) and NEEDS ATTENTION
   lines (a finished upload whose publish time has passed) make the report "needs attention".
   The waiting, the night and the upload share --total-hours: each child gets at most what is left, so the run ends
   and writes its report inside the task's 10 h limit.
5b. After a clean upload (exit 0, or nothing to upload) and with COMPILATION_MIN_S left: scripts/compilation.py, the
   weekly compilation (ruling 61); its FAILED, DEFERRED and NOT CONFIGURED lines go into the report like the upload's.
   Not after an upload that failed or was deferred (the channel's daily upload limit stays with the Shorts).
6. Report runs/<slug>/reports/<local date>.md (a second run the same day is appended) and latest.md; the log of this
   run and its children is runs/<slug>/reports/<local date>.log. It has a weekly compilation section (each channel's
   latest week and whether its episodes' descriptions link to it yet) and a YouTube Analytics section (scripts/analytics.py;
   "not configured" until the analytics sign-in exists) and a 60-second test cuts section (scripts/cuts.py, ruling 67;
   views of each cut next to its full episode). The buffer section says how many mornings production
   can go on without a new story day and when the story task last ran (story/task_log.md); a story task silent for
   STORY_SILENT_HOURS makes the report "needs attention". Nothing is deleted (retention: stills and clips stay
   until the Arabic decision); disk use per episode is reported. If the report cannot be written after a crash, a
   plain line is appended to the day's file, else nothing. A crash before that is possible (an import that fails, no
   reports folder) leaves its traceback in runs/<slug>/reports/crash-<date>.txt, else runs/morning-crash.txt.
--dry-run: nothing is started, locked, marked or written; what would be done and the report are printed.
--resume-only (the logon task ai-dizi-devam): run only when a run was cut off (the PC lost power or was shut down
   during it: its lock is left with a dead owner); otherwise exit 0 at once, writing nothing.

ffmpeg: config/local.json {"ffmpeg_dir": "..."} (git-ignored, optional; see config/local.example.json) is put first on
the children's PATH; without it, PATH is used. Python: the repository's .venv-comfy.
Exit code: 0 done (the report may still say "needs attention"), 1 something failed, 75 the night or the upload was
deferred.
"""
import argparse
import ctypes
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:  # a failed import must still leave a trace: main() writes it to a crash file
    from common import NO_WINDOW, ROOT, kill_tree, list_episodes, load_episode, log, read_json, run_path, runs_root, tie_to_parent, write_json  # noqa: E402
    import night_run  # noqa: E402
    import story  # noqa: E402
    import upload  # noqa: E402
    IMPORT_FAILURE = None
except Exception:
    IMPORT_FAILURE = traceback.format_exc()
    ROOT = Path(__file__).resolve().parents[1]

EXIT_OK, EXIT_FAILED, EXIT_DEFERRED = 0, 1, 75
MAX_ATTEMPTS = 2  # productions of one day whose checks failed before it is set aside
MAX_DAYS_PER_RUN = 3  # a run that is behind produces more ready days, up to this many (ruling 58)
AHEAD_DAYS = 3  # behind: fewer than this many days of episodes are made but not out on YouTube yet
CATCH_UP_MARGIN = 1.25  # another day starts only if 1.25 times the first day's night time is left, plus the upload's
MIN_DAY_SECONDS = 3 * 3600  # ...counting the first day as at least this long (it may have been mostly made before)
COMPILATION_MIN_S = 45 * 60  # the weekly compilation (build about 15 min, upload) starts only with this much time left
STORY_SILENT_HOURS = 30  # the story task's last run longer ago than this: needs attention (the Claude app was closed)
LOCAL_CONFIG = ROOT / "config" / "local.json"
PYTHON = ROOT / ".venv-comfy" / "Scripts" / "python.exe"
POLL_S = 60


def say(out, msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    if out:
        out.write(line + "\n")
        out.flush()
    if sys.stdout:
        print(line, flush=True)


def local_config(path=LOCAL_CONFIG):
    return read_json(path, {})


def child_env(config):
    """The children's environment: ffmpeg_dir from the local settings first on PATH, UTF-8 output, and
    AIDIZI_LOCK_OWNER naming this process as the lock's owner (so a child runs under the lock it holds)."""
    env = dict(os.environ, PYTHONUTF8="1", AIDIZI_LOCK_OWNER=lock_owner(lock_record()))
    if config.get("ffmpeg_dir"):
        env["PATH"] = str(Path(config["ffmpeg_dir"])) + os.pathsep + env.get("PATH", "")
    return env


def night_command(slug, episodes, night):
    return [str(PYTHON), str(ROOT / "scripts" / "night_run.py"), slug, *episodes, "--night", night]


def upload_command(slug, episodes):
    return [str(PYTHON), str(ROOT / "scripts" / "upload.py"), slug, *episodes]


def compilation_command(slug):
    return [str(PYTHON), str(ROOT / "scripts" / "compilation.py"), slug]


def process_created(pid):
    """The creation time of a live process (FILETIME, 100 ns units), or None when it has ended or cannot be queried
    (every run is this user's own python process, so one that cannot be opened is not a run)."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = ctypes.c_void_p
    handle = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    handle = ctypes.c_void_p(handle)
    code, times = ctypes.c_ulong(), [ctypes.c_ulonglong() for _ in range(4)]
    try:
        if not k32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:  # STILL_ACTIVE
            return None
        if not k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return None
        return times[0].value
    finally:
        k32.CloseHandle(handle)


def lock_record(pid=None):
    """What a lock holds: the owner's pid and that process's creation time (a pid is reused, the pair is not)."""
    pid = pid or os.getpid()
    return {"pid": pid, "created": process_created(pid), "started": time.strftime("%Y-%m-%d %H:%M:%S")}


def lock_owner(owner):
    """A lock record as AIDIZI_LOCK_OWNER names it: "<pid>:<creation time>"."""
    return "%s:%s" % (owner.get("pid"), owner.get("created"))


def owner_alive(owner):
    return bool(owner and owner.get("pid") and owner.get("created") is not None
                and process_created(owner["pid"]) == owner["created"])


def lock_path():
    return runs_root() / "morning.lock"


def read_lock(path):
    """(raw bytes or None when there is no lock, the owner record or None when empty or unreadable)."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None, None
    except OSError:
        return b"", None
    try:
        owner = json.loads(raw.decode("utf-8"))
    except ValueError:
        return raw, None
    return raw, owner if isinstance(owner, dict) else None


def _link_new(path, data):
    """Make the lock with its content in one step: written beside it, then linked to the lock name (fails if it exists)."""
    tmp = path.with_name("%s.%d.tmp" % (path.name, os.getpid()))
    tmp.write_bytes(data)
    try:
        os.link(tmp, path)
        return True
    except FileExistsError:
        return False
    except OSError:  # no hard links on this file system: create the lock name exclusively, then write it
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0))
        except FileExistsError:
            return False
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        return True
    finally:
        tmp.unlink(missing_ok=True)


def _set_aside(path, seen):
    """Remove the stale lock that was read as `seen`, and only that one: a lock that differs (made by another run in
    between) is left in place, or put back if it was already moved."""
    if read_lock(path)[0] != seen:
        return
    aside = path.with_name("%s.%d.stale" % (path.name, os.getpid()))
    try:
        os.replace(path, aside)
    except OSError:
        return
    try:
        moved = aside.read_bytes()
    except OSError:
        moved = seen
    if moved != seen:
        try:
            os.link(aside, path)
        except OSError:
            pass
    aside.unlink(missing_ok=True)


def take_lock(path):
    """(True, None) when this process now holds the lock, else (False, the live owner's record). A lock is stale when
    its owner has ended, its pid now belongs to another process (creation time differs), or it is empty or unreadable."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mine = json.dumps(lock_record()).encode("utf-8")
    owner = None
    for _ in range(5):
        if _link_new(path, mine):
            if read_lock(path)[0] == mine:
                return True, None
            continue
        raw, owner = read_lock(path)
        if raw is None:
            continue
        if owner_alive(owner):
            return False, owner
        _set_aside(path, raw)
    return False, owner or {}


def release_lock(path):
    if (read_lock(path)[1] or {}).get("pid") == os.getpid():
        path.unlink(missing_ok=True)


def hold_lock(who):
    """For a run that may be started by the morning run: True: it took the lock. False: the morning run that started
    it holds it (AIDIZI_LOCK_OWNER names the lock's owner, or the owner is an ancestor). None: another live process
    holds it (logged)."""
    got, owner = take_lock(lock_path())
    if got:
        return True
    if os.environ.get("AIDIZI_LOCK_OWNER") == lock_owner(owner):
        return False
    if owner.get("pid") in night_run.ancestors():
        return False
    log("%s: the lock %s is held by pid %s (since %s): exiting" % (who, lock_path(), owner.get("pid"), owner.get("started")))
    return None


def queue_days(slug):
    """[(path, queue record)] in day order."""
    found = [(p, read_json(p)) for p in story.queue_dir(slug).glob("day-*.json")]
    return sorted(found, key=lambda item: item[1]["day"])


def mark(path, doc, status):
    doc = dict(doc, status=status, **{status: datetime.datetime.now().isoformat(timespec="seconds")})
    write_json(path, doc)
    return doc


def pick_day(slug, dry, out, notes):
    """The oldest ready day with an episode that has not passed the check; ready days already done are marked."""
    for path, doc in queue_days(slug):
        if doc.get("status") != "ready":
            continue
        if not all(night_run.check_passed(slug, e) for e in doc["episodes"]):
            return path, doc
        notes.append("day %d was ready but every episode had already passed the check: %s" % (
            doc["day"], "would be marked produced (dry run)" if dry else "marked produced"))
        say(out, notes[-1])
        if not dry:
            mark(path, doc, "produced")
    return None


def episode_uploaded(slug, ep_id):
    """Every language with a channel in the series file has a video, its cover and its playlist entry (when the channel
    has a playlist_id), and (outside a
    rehearsal, control/REHEARSAL) a publish time or a public state: a rehearsal's video without one is not done."""
    rehearsal = (story.control_dir() / upload.UNSCHEDULED_FILE).exists()
    ep = load_episode(slug, ep_id)
    channels = [(lang, upload.channel_conf(ep, lang)) for lang in ep["languages"]]
    channels = [(lang, ch) for lang, ch in channels if ch]
    if not channels:
        return False
    for lang, ch in channels:
        rec = upload.upload_record(slug, ep_id, lang, ch["key"])
        if not (rec.get("video_id") and rec.get("thumbnail") and (rec.get("playlist_item") or not ch.get("playlist_id"))):
            return False
        if not (rehearsal or rec.get("publish_at") or rec.get("published")):
            return False
    return True


def waits_for_slot(slug, ep_id):
    """A channel's video of this episode is up with no publish time (uploaded in the rehearsal: the first live run
    gives it its slot), or its record has no video (a re-cut whose new upload has not gone up yet): its day goes back
    into the upload list."""
    ep = load_episode(slug, ep_id)
    for lang in ep["languages"]:
        ch = upload.channel_conf(ep, lang)
        rec = upload.upload_record(slug, ep_id, lang, ch["key"]) if ch else {}
        if rec and not rec.get("video_id"):
            return True
        if rec.get("video_id") and not rec.get("publish_at") and not rec.get("published"):
            return True
    return False


def run_child(cmd, env, out, limit_s):
    """(exit code, timed out). The child and everything it starts die with this process."""
    if out:
        out.flush()
    log = out.name if out else os.devnull
    with open(log, "a", encoding="utf-8") as fh:
        proc = subprocess.Popen([str(c) for c in cmd], stdout=fh, stderr=subprocess.STDOUT, env=env, cwd=str(ROOT),
                                creationflags=NO_WINDOW)
        tie_to_parent(proc)
        try:
            return proc.wait(timeout=limit_s), False
        except subprocess.TimeoutExpired:
            kill_tree(proc.pid)
            proc.wait()
            return None, True


def upload_log(log_file, start, what="upload"):
    """The uploader's lines for the report, from its output in the log, which begins at byte `start` (they name the
    episode or channel and the reason): {"failures": FAILED lines, "deferred": DEFERRED lines, "attention": NOT
    CONFIGURED lines (a sign-in file is missing) and NEEDS ATTENTION lines}."""
    with open(log_file, "rb") as fh:
        fh.seek(start)
        text = fh.read().decode("utf-8", "replace")
    found = dict(failures=[], deferred=[], attention=[])
    for line in text.splitlines():
        said = "%s: %s" % (what, line.split("] ", 1)[-1].strip()[:400])
        if " NOT CONFIGURED: " in line:
            found["attention"].append("%s not configured: %s" % (what, line.split(" NOT CONFIGURED: ", 1)[1].strip()[:400]))
        elif " NEEDS ATTENTION: " in line:
            found["attention"].append(said)
        elif " DEFERRED to the next run" in line:
            found["deferred"].append(said)
        elif " FAILED: " in line:
            found["failures"].append(said)
    return found


def folder_bytes(path):
    total = 0
    for entry in os.scandir(path):
        if entry.is_dir(follow_symlinks=False):
            total += folder_bytes(entry.path)
        elif entry.is_file(follow_symlinks=False):
            total += entry.stat(follow_symlinks=False).st_size
    return total


def gib(n):
    return "%.2f GiB" % (n / 2 ** 30)


def night_section(slug, night):
    rep = read_json(runs_root() / slug / "nights" / ("%s.json" % night))
    if not rep or not rep.get("attempts"):
        return ["No night report %s." % night], []
    attempt = rep["attempts"][-1]
    lines = ["Night report `runs/%s/nights/%s.md`, last attempt started %s, ended %s." %
             (slug, night, attempt["started"], attempt.get("ended") or "(did not end)"), "",
             "| Stage | Seconds | Episodes | Failed |", "|---|---|---|---|"]
    failures = []
    for st in attempt["stages"]:
        bad = ["%s: %s" % (e, (r.get("error") or "").splitlines()[0][:200] if r.get("error") else "failed")
               for e, r in st["results"].items() if not r.get("ok")]
        failures += ["stage %s, %s" % (st["stage"], b) for b in bad]
        lines.append("| %s | %.0f | %s | %s |" % (st["stage"], st["seconds"], ", ".join(st["episodes"]), "; ".join(bad) or "-"))
    lines.append("")
    for ep, info in attempt.get("episodes_out", {}).items():
        lines.append("- %s: check %s; files %s" % (ep, info["check"], ", ".join("%s %s" % (lang, Path(v).name if v else "none")
                                                                              for lang, v in info["videos"].items())))
    return lines, failures


def upload_lines(slug, episodes):
    lines = []
    for ep_id in episodes:
        ep = load_episode(slug, ep_id)
        for lang in ep["languages"]:
            ch = upload.channel_conf(ep, lang)
            if not ch:
                lines.append("- %s %s: no channel in the series file" % (ep_id, lang))
                continue
            rec = upload.upload_record(slug, ep_id, lang, ch["key"])
            if rec.get("video_id"):
                lines.append("- %s %s (channel %s): video %s, publishes %s%s%s" % (
                    ep_id, lang, ch["key"], rec["video_id"], rec.get("publish_at") or "(no publish time yet)",
                    "" if rec.get("thumbnail") else ", cover not set yet", "" if rec.get("playlist_item") or not ch.get("playlist_id") else ", not in the playlist yet"))
            else:
                lines.append("- %s %s (channel %s): not uploaded" % (ep_id, lang, ch["key"]))
    return lines


def story_last_run(slug):
    """The time of the story task's last run, from the last dated line of story/task_log.md, or None."""
    try:
        text = story.story_dir(slug, "task_log.md").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in reversed(text.splitlines()):
        m = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2})", line)
        if m:
            return datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M")
    return None


def story_attention(slug, now=None):
    """A "needs attention" line when the story task has not run for STORY_SILENT_HOURS (the Claude app closed), or ""."""
    last = story_last_run(slug)
    if story.load_season(slug) is None or last is None:
        return ""
    now = now or datetime.datetime.now()
    if now - last < datetime.timedelta(hours=STORY_SILENT_HOURS):
        return ""
    ready = sum(1 for _, d in queue_days(slug) if d.get("status") == "ready")
    return ("the story task has not run since %s (is the Claude app open?); production goes on for %d more ready "
            "day(s)" % (last.strftime("%Y-%m-%d %H:%M"), ready))


def buffer_lines(slug, today):
    days = queue_days(slug)
    ready = [d["day"] for _, d in days if d.get("status") == "ready"]
    lines = ["- days ready (not produced): %d%s" % (len(ready), " (%s)" % ", ".join(map(str, ready)) if ready else ""),
             "- production can go on for %d more morning(s) with no new story day" % len(ready)]
    last = story_last_run(slug)
    if last:
        lines.append("- story task last ran: %s" % last.strftime("%Y-%m-%d %H:%M"))
    for status in ("produced", "uploaded", "failed"):
        n = [d["day"] for _, d in days if d.get("status") == status]
        if n:
            lines.append("- days %s: %s" % (status, ", ".join(map(str, n))))
    season = story.load_season(slug)
    if season is None:
        return lines + ["- cards: the series has no story layer"], []
    state = story.load_state(slug, season)
    cards = story.load_cards(slug)
    left = sorted(n for n in cards if n > state["last_episode"])
    per_day = season["episodes_per_day"]
    lines.append("- cards left after episode %d: %d (%d days)" % (state["last_episode"], len(left), len(left) // per_day))
    weekly = []
    if today.weekday() == 6:
        weekly = ["## Next week's cards (Sundays)", ""]
        for n in left[:story.DAYS_PER_WEEK * per_day]:
            c = cards[n]
            title = c["title"].get("tr") or next(iter(c["title"].values()))
            weekly.append("- %s: %s. %s" % (story.episode_id(season, n), title, c["event"]))
        weekly += ["", "Titles in Turkish where the card has one; the event lines are written in English.", ""]
    return lines, weekly


def summary_lines(slug, episodes):
    by_number = {s["number"]: s for s in story.load_summaries(slug)}
    lines = []
    for ep_id in episodes:
        ep = load_episode(slug, ep_id)
        s = by_number.get(ep.get("number"))
        lines.append("- %s \"%s\": %s" % (ep_id, ep.get("title", ""), s["summary"] if s else "(no summary)"))
    if lines:
        lines += ["", "The story layer writes English summaries only; a Turkish one-line summary is not available."]
    return lines


def disk_lines(slug):
    free = shutil.disk_usage(runs_root())
    lines = ["- free: %s of %s" % (gib(free.free), gib(free.total)), "",
             "| Episode | Size |", "|---|---|"]
    total = 0
    for ep_id in list_episodes(slug):
        folder = runs_root() / slug / ep_id
        if folder.is_dir():
            size = folder_bytes(folder)
            total += size
            lines.append("| %s | %s |" % (ep_id, gib(size)))
    lines += ["| all | %s |" % gib(total), "",
              "Nothing was deleted: stills and clips stay until the Arabic decision."]
    return lines


def section_lines(which, slug, dry):
    """The weekly compilation's, YouTube Analytics' or the test cuts' lines for the report; a failure becomes a line."""
    try:
        if which == "compilation":
            import compilation
            return compilation.report_lines(slug)
        if which == "cuts":
            import cuts
            return cuts.report_lines(slug, dry)
        import analytics
        return analytics.report_lines(slug, dry)
    except Exception as e:  # noqa: BLE001 - the report is written whatever happens here
        return ["- not available: %s: %s" % (type(e).__name__, str(e)[:300])]


def build_report(slug, today, r):
    if r["code"] == EXIT_FAILED:
        result = "FAILED"
    elif r["attention"]:
        result = "needs attention: %s" % "; ".join(r["attention"])
    elif r["paused"]:
        result = "paused"
    elif r["code"] == EXIT_DEFERRED:
        result = "%s deferred" % " and ".join(r["deferred_what"])
    else:
        result = "ok"
    out = ["# Morning %s, series %s: %s%s" % (today.isoformat(), slug, result,
                                             " (DRY RUN: nothing was started)" if r["dry"] else ""), ""]
    out += ["**%s**" % b for b in r["banner"]] + ([""] if r["banner"] else [])
    out += ["Run started %s, ended %s. Result: %s. Night name: %s. ffmpeg: %s." % (r["started"], r["ended"], result,
                                                                              r["night"], r["ffmpeg"]), ""]
    if r["attention"]:
        out += ["## Needs attention", ""] + ["- %s" % a for a in r["attention"]] + [""]
    written = [d for _, d in queue_days(slug) if str(d.get("written", "")).startswith(today.isoformat())]
    out += ["## Written by the story task", ""]
    out += ["- day %d: %s (%s)" % (d["day"], ", ".join(d["episodes"]), d["written"]) for d in written] or ["- no day written today"]
    out += ["", "## Produced", ""]
    if r["day"]:
        out.append("Day %d: %s." % (r["day"]["day"], ", ".join(r["day"]["episodes"])))
        if r["night_status"]:
            out.append(r["night_status"])
        out.append("")
        out += night_section(slug, r["night"])[0]
        for more in r["more"]:
            out += ["", "Day %d (catching up): %s." % (more["day"]["day"], ", ".join(more["day"]["episodes"]))]
            out += ([more["night_status"]] if more["night_status"] else []) + [""] + night_section(slug, more["night"])[0]
    else:
        out.append("- no ready day to produce")
    out += [""] + ["- %s" % n for n in r["notes"]]
    out += ["", "## Uploaded", "", r["upload_status"], ""]
    out += upload_lines(slug, r["upload_eps"])
    out += ["", "## Weekly compilation", "", r["compilation_status"]] + section_lines("compilation", slug, r["dry"])
    out += ["", "## YouTube Analytics", ""] + section_lines("analytics", slug, r["dry"])
    out += ["", "## 60-second test cuts", ""] + section_lines("cuts", slug, r["dry"])
    out += ["", "## Failed", ""]
    out += ["- %s" % f for f in r["failures"]] or ["- nothing"]
    if r["deferred"]:
        out += ["", "## Deferred", ""] + ["- %s" % d for d in r["deferred"]]
    buffer, weekly = buffer_lines(slug, today)
    out += ["", "## Buffer", ""] + buffer + ["", "## Disk", ""] + disk_lines(slug)
    day_eps = [e for d in ([r["day"]] if r["day"] else []) + [m["day"] for m in r["more"]] for e in d["episodes"]]
    out += ["", "## Episodes of the day", ""] + (summary_lines(slug, day_eps) if day_eps else ["- none"])
    out += [""] + weekly
    return "\n".join(out).rstrip() + "\n"


def write_report(reports, today, text):
    day_file = reports / ("%s.md" % today.isoformat())
    full = (day_file.read_text(encoding="utf-8") + "\n---\n\n" + text) if day_file.exists() else text
    for path in (day_file, reports / "latest.md"):
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(full, encoding="utf-8")
        os.replace(tmp, path)


def report_safely(reports, today, text):
    """write_report; if that fails, the text appended as plain text to the day's file; if that fails too, nothing."""
    try:
        write_report(reports, today, text)
        return
    except Exception:
        pass
    try:
        with open(reports / ("%s.md" % today.isoformat()), "a", encoding="utf-8") as fh:
            fh.write("\n" + text)
    except Exception:
        pass


def short_report(slug, today, result, msg):
    """The report of a run that did nothing (paused, or another run holds the lock)."""
    return "# Morning %s, series %s: %s\n\nAt %s: %s.\n" % (today.isoformat(), slug, result, time.strftime("%H:%M:%S"), msg)


def crash_note(argv, text):
    """Last resort when the run could not start or report (stdlib only): the traceback appended to
    runs/<series>/reports/crash-<date>.txt, or to runs/morning-crash.txt when the series is unknown or that fails."""
    runs = Path(os.environ.get("AIDIZI_RUNS") or ROOT / "runs")
    series = argv[0] if argv and re.fullmatch(r"[A-Za-z0-9_-]+", argv[0]) else None
    paths = ([runs / series / "reports" / ("crash-%s.txt" % datetime.date.today().isoformat())] if series else [])
    note = "%s: morning_run.py %s crashed (pid %d)\n%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), " ".join(argv),
                                                          os.getpid(), text)
    for path in paths + [runs / "morning-crash.txt"]:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(note)
            return
        except Exception:
            pass


def check_failed(slug, night, ep_id):
    """True when the night's last attempt ran the check stage on the episode and the check gave a failing verdict: a
    check report naming failed checks, written during that attempt. A night that stopped before a verdict (crash, time
    limit, busy port, out of memory, memory gate) is a machine problem, not a failed check."""
    attempt = (read_json(runs_root() / slug / "nights" / ("%s.json" % night)) or {}).get("attempts") or [{}]
    attempt = attempt[-1]
    if not any(st.get("stage") == "check" and ep_id in st.get("results", {}) for st in attempt.get("stages", [])):
        return False
    try:
        since = time.mktime(time.strptime(attempt["started"], "%Y-%m-%d %H:%M:%S"))
    except (KeyError, TypeError, ValueError):
        return False
    for lang in load_episode(slug, ep_id)["languages"]:
        path = run_path("%s/%s" % (slug, ep_id), lang, "check", "report.json")
        rep = read_json(path)
        if rep and rep.get("failed") and path.stat().st_mtime >= since:
            return True
    return False


def night_paused(slug, night):
    """The reason the night run's last attempt stopped early for PAUSE_ALL, or ""."""
    rep = read_json(runs_root() / slug / "nights" / ("%s.json" % night)) or {}
    return (rep.get("attempts") or [{}])[-1].get("paused") or ""


def failed_day(slug):
    """The first queue day marked "failed" as (path, record), or None. While there is one, nothing is produced: the
    series is a serial and a later day must not come out before it."""
    return next(((p, d) for p, d in queue_days(slug) if d.get("status") == "failed"), None)


def stopped_banner(slug, path, doc):
    return ("Day %d: episodes %s failed their checks twice. It needs a hand; production stopped. To resume, fix the "
            "episodes, then set \"status\": \"ready\" in series/%s/queue/%s (it gets %d new tries)."
            % (doc["day"], ", ".join(doc.get("failed_episodes", [])), slug, path.name, MAX_ATTEMPTS))


def count_failed_attempt(path, doc, failed):
    """One more production of a day whose checks failed; at MAX_ATTEMPTS the day is marked "failed" (attempts back to
    0, so a day set back to "ready" by hand gets MAX_ATTEMPTS new tries). The machine-problem streak ends."""
    doc = dict({k: v for k, v in doc.items() if k != "machine_deferrals"}, attempts=doc.get("attempts", 0) + 1)
    if doc["attempts"] < MAX_ATTEMPTS:
        write_json(path, doc)
        return doc
    return mark(path, dict(doc, attempts=0, failed_episodes=failed), "failed")


def count_machine_deferral(path, doc):
    """One more run in a row that a machine problem stopped before the day's checks (not a failed attempt)."""
    doc = dict(doc, machine_deferrals=doc.get("machine_deferrals", 0) + 1)
    write_json(path, doc)
    return doc


def produce_day(args, slug, path, doc, night, env, ffmpeg, out, r, end, reserve, main=None):
    """One day's night run, with its queue marks. `r` gets the day's night_status (and, for the first day, its
    failures, deferrals and attention: `main` is the run's record when `r` is a catch-up day's). Returns (the queue
    record, the passed episodes up to the first that did not pass, every episode passed, the night's seconds)."""
    main = main or r
    eps = doc["episodes"]
    say(out, "day %d: %s, night %s" % (doc["day"], ", ".join(eps), night))
    free = shutil.disk_usage(runs_root()).free
    if not ffmpeg:
        main["failures"].append("ffmpeg not found (config/local.json ffmpeg_dir, then PATH): night run not started")
        return doc, [], False, 0
    if free < args.min_free_gb * 2 ** 30:
        main["failures"].append("only %s free on the runs drive %s, %.0f GiB needed: night run not started"
                                % (gib(free), runs_root().anchor, args.min_free_gb))
        return doc, [], False, 0
    if args.dry_run:
        say(out, "would run: %s" % " ".join(night_command(slug, eps, night)))
        return doc, [], False, 0
    limit = min(args.night_hours * 3600, max(end - time.time() - reserve, 0))
    began = time.time()
    code, timed_out = run_child(night_command(slug, eps, night), env, out, limit)
    seconds = time.time() - began
    r["night_status"] = "Night run stopped after %.1f h (time limit)." % (limit / 3600) if timed_out \
        else "Night run exit code %d." % code
    passed = [e for e in eps if night_run.check_passed(slug, e)]
    main["paused"] = "" if timed_out else night_paused(slug, night)
    failed = [e for e in eps if e not in passed]
    stage_failures = night_section(slug, night)[1]
    if passed == eps:
        doc = mark(path, {k: v for k, v in doc.items() if k != "machine_deferrals"}, "produced")
        say(out, "day %d produced" % doc["day"])
    elif main["paused"]:
        r["night_status"] += " Night run %s." % main["paused"]
        say(out, "night run %s" % main["paused"])
    elif not timed_out and any(check_failed(slug, night, e) for e in failed):
        main["failures"].append("day %d not produced: %s did not pass the check" % (doc["day"], ", ".join(failed)))
        main["failures"] += stage_failures
        doc = count_failed_attempt(path, doc, failed)
    else:
        main["deferred"].append("night run stopped at the time limit of %.1f h" % (limit / 3600) if timed_out else
                                "night run exit code %d before a check result for %s (a machine problem; not "
                                "counted as a failed attempt)" % (code, ", ".join(failed)))
        main["deferred"] += ["night run: %s" % f for f in stage_failures]
        main["deferred_what"].append("night run")
        say(out, "day %d deferred: %s" % (doc["day"], main["deferred"][-1]))
        doc = count_machine_deferral(path, doc)
        if doc["machine_deferrals"] > 1:
            main["attention"].append("day %d was deferred for a machine problem on the previous run too (%d runs "
                                     "in a row)" % (doc["day"], doc["machine_deferrals"]))
    up = []
    for e in eps:
        if e not in passed:
            break
        up.append(e)
    return doc, up, passed == eps, seconds


def episodes_ahead(slug):
    """Episodes made but not out on YouTube yet: their check passed and no channel's upload record holds a publish
    time that has come (not uploaded, uploaded with no publish time, or one still ahead)."""
    now = upload.stamp(upload.utc_now())
    n = 0
    for ep_id in list_episodes(slug):
        if not night_run.check_passed(slug, ep_id):
            continue
        ep = load_episode(slug, ep_id)
        times = [upload.upload_record(slug, ep_id, lang, ch["key"]).get("publish_at")
                 for lang, ch in ((lang, upload.channel_conf(ep, lang)) for lang in ep["languages"]) if ch]
        n += not any(t and t <= now for t in times)
    return n


def compile_step(args, slug, r, env, out, end, upload_clean):
    """The weekly compilation, after a clean Shorts upload only (so it never takes a Short's place under the channel's
    daily upload limit) and with COMPILATION_MIN_S left."""
    control = story.control_dir()
    if args.no_upload or any((control / n).exists() for n in upload.PAUSE_FILES):
        r["compilation_status"] = "Not run: the upload is paused or off this run."
    elif args.dry_run:
        say(out, "would run: %s" % " ".join(compilation_command(slug)))
        r["compilation_status"] = "Would run after a clean Shorts upload (dry run)."
    elif not upload_clean:
        r["compilation_status"] = "Not run: the Shorts upload did not finish cleanly this run; the next run tries again."
    elif end - time.time() < COMPILATION_MIN_S:
        r["compilation_status"] = "Not run: less than %d min of this run's budget left." % (COMPILATION_MIN_S // 60)
    else:
        out.flush()
        start = os.path.getsize(out.name)
        code, timed_out = run_child(compilation_command(slug), env, out, min(args.upload_hours * 3600, end - time.time()))
        found = upload_log(out.name, start, "compilation")
        for kind in ("failures", "deferred", "attention"):
            r[kind] += found[kind]
        if timed_out:
            r["failures"].append("weekly compilation stopped at the time limit")
        elif code == EXIT_FAILED and not found["failures"]:
            r["failures"].append("weekly compilation failed (exit 1); see the log")
        elif code == EXIT_DEFERRED:
            r["deferred_what"].append("weekly compilation")
            if not found["deferred"]:
                r["deferred"].append("weekly compilation deferred (exit 75); see the log")
        r["compilation_status"] = "Exit code %s%s." % (code, " (time limit)" if timed_out else "")


def run(args, slug, today, out):
    dry = args.dry_run
    control = story.control_dir()
    end = time.time() + args.total_hours * 3600
    r = dict(started=time.strftime("%Y-%m-%d %H:%M:%S"), ended=None, night=args.night or today.isoformat(), dry=dry,
             day=None, more=[], night_status="", notes=[], failures=[], upload_eps=[], upload_status="", code=EXIT_OK,
             paused="", banner=[], attention=[], deferred=[], deferred_what=[], compilation_status="")
    env = child_env(local_config())
    ffmpeg = shutil.which("ffmpeg", path=env.get("PATH", ""))
    r["ffmpeg"] = ffmpeg or "NOT FOUND"
    blocked = failed_day(slug)
    if blocked:
        r["failures"].append("production stopped: the episodes of day %d failed their checks twice (see the top of the "
                             "report)" % blocked[1]["day"])
        say(out, r["failures"][-1])
    pick = None if blocked else pick_day(slug, dry, out, r["notes"])
    deadline = time.time() if blocked else min(time.time() + args.wait_minutes * 60, end)
    while pick is None and not dry and time.time() < deadline:
        if (control / "PAUSE_ALL").exists():
            say(out, "PAUSE_ALL appeared while waiting for a ready day: stopping")
            write_report(runs_root() / slug / "reports", today, short_report(
                slug, today, "paused", "paused by control/PAUSE_ALL while waiting for a ready story day; nothing done"))
            return EXIT_OK
        say(out, "no ready day yet; waiting up to %d more minutes" % ((deadline - time.time()) / 60))
        time.sleep(POLL_S)
        pick = pick_day(slug, dry, out, r["notes"])
    upload_up_to = []
    if pick is None:
        say(out, "no ready day to produce")
        if not blocked:
            r["attention"].append("no ready story day")
    else:
        path, doc = pick
        r["day"] = doc
        doc, upload_up_to, done, seconds = produce_day(args, slug, path, doc, r["night"], env, ffmpeg, out, r, end, 0)
        while done and not dry and len(r["more"]) + 1 < MAX_DAYS_PER_RUN:
            ahead, wanted = episodes_ahead(slug), AHEAD_DAYS * len(doc["episodes"])
            if ahead >= wanted:
                break
            nxt = pick_day(slug, dry, out, r["notes"])
            if nxt is None:
                r["notes"].append("behind (%d produced episodes not out yet, %d wanted), but no other ready story day"
                                  % (ahead, wanted))
                break
            reserve = args.upload_hours * 3600
            seconds = max(seconds, MIN_DAY_SECONDS)
            if end - time.time() - reserve < CATCH_UP_MARGIN * seconds:
                r["notes"].append("behind (%d produced episodes not out yet, %d wanted), but %.1f h are left and a day "
                                  "took %.1f h: day %d waits for the next run" % (ahead, wanted, (end - time.time()) / 3600,
                                                                                  seconds / 3600, nxt[1]["day"]))
                break
            night = "%s-%d" % (r["night"], len(r["more"]) + 2)
            r["notes"].append("behind (%d produced episodes not out yet, %d wanted): producing day %d too (night %s)"
                              % (ahead, wanted, nxt[1]["day"], night))
            say(out, r["notes"][-1])
            more = dict(day=nxt[1], night=night, night_status="")
            r["more"].append(more)
            doc, up, done, _ = produce_day(args, slug, nxt[0], nxt[1], night, env, ffmpeg, out, more, end, reserve, r)
            upload_up_to += up
    blocked = failed_day(slug)
    if blocked:
        r["banner"].append(stopped_banner(slug, *blocked))
    rehearsal = (control / upload.UNSCHEDULED_FILE).exists()
    produced = [(p, d) for p, d in queue_days(slug)
                if (d.get("status") == "produced" or (d.get("status") == "uploaded" and not rehearsal and any(
                    waits_for_slot(slug, e) for e in d["episodes"])))
                and not (blocked and d["day"] > blocked[1]["day"])]
    upload_eps = [e for _, d in produced for e in d["episodes"]]
    r["upload_eps"] = upload_eps + [e for e in upload_up_to if e not in upload_eps]
    upload_clean = not r["upload_eps"]  # nothing to upload counts as clean; a real upload sets it below
    if not r["upload_eps"]:
        r["upload_status"] = "Nothing to upload."
    elif args.no_upload:
        r["upload_status"] = "Upload not run: --no-upload."
    elif any((control / n).exists() for n in upload.PAUSE_FILES):
        r["upload_status"] = "Upload not run: %s is present." % next(control / n for n in upload.PAUSE_FILES
                                                                      if (control / n).exists())
    elif not dry and end - time.time() <= 0:
        r["upload_status"] = "Upload not run: no time left."
        r["failures"].append("upload not run: the %.1f h budget of this run is used up" % args.total_hours)
    else:
        cmd = upload_command(slug, r["upload_eps"])
        no_client = not (upload.secrets_dir() / "client_secret.json").exists()
        note = " (no OAuth client file: upload.py only prints its requests)" if no_client else ""
        if dry:
            say(out, "would run: %s" % " ".join(cmd))
            r["upload_status"] = "Upload would run for %s%s." % (", ".join(r["upload_eps"]), note)
        else:
            limit = min(args.upload_hours * 3600, end - time.time())
            out.flush()
            start = os.path.getsize(out.name)
            code, timed_out = run_child(cmd, env, out, limit)
            found = upload_log(out.name, start)
            for kind in ("failures", "deferred", "attention"):
                r[kind] += found[kind]
            if timed_out:
                r["failures"].append("upload stopped at the time limit of %.1f h" % (limit / 3600))
                r["upload_status"] = "Upload stopped after %.1f h (time limit)%s." % (limit / 3600, note)
            else:
                r["upload_status"] = "Upload exit code %d%s." % (code, note)
                if code == EXIT_FAILED and not found["failures"]:
                    r["failures"].append("upload failed (exit 1); see the log")
                elif code == EXIT_DEFERRED:
                    r["deferred_what"].append("upload")
                    if not found["deferred"]:
                        r["deferred"].append("upload deferred (exit 75); see the log")
                elif code == upload.EXIT_NOT_CONFIGURED and not any(a.startswith("upload not configured")
                                                                    for a in found["attention"]):
                    r["attention"].append("upload not configured (exit 78); see the log")
            for p, d in produced:
                if all(episode_uploaded(slug, e) for e in d["episodes"]):
                    mark(p, d, "uploaded")
                    say(out, "day %d uploaded" % d["day"])
            upload_clean = not timed_out and code == EXIT_OK
    compile_step(args, slug, r, env, out, end, upload_clean)
    silent = story_attention(slug)
    if silent:
        r["attention"].append(silent)
    if r["failures"]:
        r["code"] = EXIT_FAILED
    elif r["deferred_what"]:
        r["code"] = EXIT_DEFERRED
    r["ended"] = time.strftime("%Y-%m-%d %H:%M:%S")
    text = build_report(slug, today, r)
    if dry:
        print("\n--- report that would be written to runs/%s/reports/%s.md ---\n%s" % (slug, today.isoformat(), text))
    else:
        write_report(runs_root() / slug / "reports", today, text)
        say(out, "report runs/%s/reports/%s.md; exit %d" % (slug, today.isoformat(), r["code"]))
    for f in r["failures"]:
        say(out, "FAILED: %s" % f)
    return r["code"]


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("series")
    ap.add_argument("--night", default=None, help="night report name (default: today's local date)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-upload", action="store_true")
    ap.add_argument("--wait-minutes", type=float, default=60, help="how long to wait for a ready day")
    ap.add_argument("--night-hours", type=float, default=6.0)
    ap.add_argument("--upload-hours", type=float, default=1.5)
    ap.add_argument("--total-hours", type=float, default=9.5,
                    help="the whole run's budget; each child gets at most what is left (the task's limit is 10 h)")
    ap.add_argument("--min-free-gb", type=float, default=15, help="free GiB the runs drive needs before a night run")
    ap.add_argument("--resume-only", action="store_true", help="run only if a run was cut off (its lock is stale)")
    return ap.parse_args(argv)


def main(argv=None):
    """start(), guarded: a failed import or any exception it lets out leaves its traceback in a crash file."""
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        if IMPORT_FAILURE:
            crash_note(argv, IMPORT_FAILURE)
            return EXIT_FAILED
        return start(argv)
    except Exception:
        crash_note(argv, traceback.format_exc())
        return EXIT_FAILED


def start(argv):
    args = parse_args(argv)
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    slug = args.series
    today = datetime.date.today()
    control = story.control_dir()
    reports = runs_root() / slug / "reports"
    if (control / "PAUSE_ALL").exists():
        say(None, "%s is present: nothing done" % (control / "PAUSE_ALL"))
        if not args.dry_run:
            reports.mkdir(parents=True, exist_ok=True)
            report_safely(reports, today, short_report(slug, today, "paused", "paused by control/PAUSE_ALL; nothing done"))
        return EXIT_OK
    if args.resume_only:
        raw, held = read_lock(lock_path())
        if raw is None or owner_alive(held):
            say(None, "resume only: %s" % ("no run was cut off" if raw is None else "a run is going on"))
            return EXIT_OK
        say(None, "resume only: the run of %s was cut off; carrying on" % (held or {}).get("started"))
    if args.dry_run:
        raw, held = read_lock(lock_path())
        say(None, "dry run; lock %s" % ("free" if raw is None else "held by pid %s since %s%s" % (
            (held or {}).get("pid"), (held or {}).get("started"), "" if owner_alive(held) else " (stale)")))
        return run(args, slug, today, None)
    reports.mkdir(parents=True, exist_ok=True)
    with open(reports / ("%s.log" % today.isoformat()), "a", encoding="utf-8") as out:
        got = False
        try:
            got, owner = take_lock(lock_path())
            if not got:
                msg = "another run holds the lock (pid %s, since %s): nothing done" % (owner.get("pid"), owner.get("started"))
                say(out, msg)
                report_safely(reports, today, short_report(slug, today, "skipped", msg))
                return EXIT_OK
            say(out, "morning run, series %s, pid %d" % (slug, os.getpid()))
            return run(args, slug, today, out)
        except Exception as e:
            try:
                say(out, "CRASHED: %s\n%s" % (e, traceback.format_exc()))
            except Exception:
                pass
            report_safely(reports, today, "# Morning %s, series %s: FAILED (crashed)\n\nThe morning run crashed: %s: %s. "
                          "See %s.log.\n" % (today.isoformat(), slug, type(e).__name__, e, today.isoformat()))
            return EXIT_FAILED
        finally:
            if got:
                release_lock(lock_path())


if __name__ == "__main__":
    sys.exit(main())
