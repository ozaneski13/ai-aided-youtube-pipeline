"""Morning run: pause files, the single-copy lock, which queue day is produced, upload and its pauses, queue marks,
the report and the exit codes. Runs against a copy of the tiny fixture series; night_run and upload are replaced by
small fake scripts started as real child processes. No GPU, no network. Run with .venv-comfy."""
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402
import morning_run  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "series"
TMP = common.ROOT / ".cache" / "test_tmp" / "morning"
SERIES, RUNS, CONTROL, SECRETS = TMP / "series", TMP / "runs", TMP / "control", TMP / "secrets"
CALLS = TMP / "calls.jsonl"
SCRIPTS = str(common.ROOT / "scripts").replace("\\", "/")

FAKE_NIGHT = """import json, os, sys, time
sys.path.insert(0, %r)
import common
args = sys.argv[1:]
night = args[args.index("--night") + 1]
slug, eps = args[0], args[1:args.index("--night")]
with open(%r, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"tool": "night", "argv": args, "owner": os.environ.get("AIDIZI_LOCK_OWNER")}) + "\\n")
started = time.strftime("%%Y-%%m-%%d %%H:%%M:%%S")
time.sleep(float(os.environ.get("FAKE_NIGHT_SLEEP", "0")))
if os.environ.get("FAKE_NIGHT_PAUSE"):
    open(os.path.join(os.environ["AIDIZI_CONTROL"], "PAUSE_ALL"), "w").close()
    attempt = {"started": started, "ended": "e", "episodes": eps, "stages": [],
               "paused": "paused before stage speech: control/PAUSE_ALL is present"}
    common.write_json(common.series_dir(slug, "nights") / (night + ".json"), {"night": night, "series": slug, "attempts": [attempt]})
    sys.exit(0)
fail = os.environ.get("FAKE_NIGHT_FAIL", "").split(",")
crash = os.environ.get("FAKE_NIGHT_CRASH", "").split(",")
stills, check = {}, {}
for e in eps:
    stills[e] = {"ok": e not in crash, "error": "RuntimeError: memory gate: 1.0 GiB RAM free" if e in crash else None}
    if e in crash:
        continue
    ok = e not in fail
    check[e] = {"ok": ok, "error": None if ok else "returned 1"}
    for lang in common.load_episode(slug, e)["languages"]:
        common.write_json(common.run_dir("%%s/%%s" %% (slug, e), lang, "check") / "report.json",
                          {"failed": [] if ok else ["black frames"]})
stages = [{"stage": "stills", "seconds": 42.0, "episodes": eps, "results": stills}]
if check:
    stages.append({"stage": "check", "seconds": 7.0, "episodes": list(check), "results": check})
attempt = {"started": started, "ended": "e", "episodes": eps, "stages": stages}
common.write_json(common.series_dir(slug, "nights") / (night + ".json"), {"night": night, "series": slug, "attempts": [attempt]})
sys.exit(0 if all(r["ok"] for st in stages for r in st["results"].values()) else 1)
""" % (SCRIPTS, str(CALLS))

FAKE_UPLOAD = """import json, os, sys
sys.path.insert(0, %r)
import common
args = sys.argv[1:]
with open(%r, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"tool": "upload", "argv": args}) + "\\n")
if os.environ.get("FAKE_UPLOAD_SAY"):
    print(os.environ["FAKE_UPLOAD_SAY"], flush=True)
code = int(os.environ.get("FAKE_UPLOAD_EXIT", "0"))
if code == 0:
    for e in args[1:]:
        for lang, key in (("en", "main"), ("tr", "tr")):
            common.write_json(common.run_dir("%%s/%%s" %% (args[0], e), lang) / ("upload_%%s.json" %% key),
                              {"video_id": "vid_" + e + "_" + lang,
                               "publish_at": None if os.environ.get("FAKE_UPLOAD_NO_TIME") else "2026-12-08T09:00:00Z",
                               "thumbnail": True, "playlist_item": "pli"})
sys.exit(code)
""" % (SCRIPTS, str(CALLS))

FAKE_COMPILE = """import json, os, sys
with open(%r, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"tool": "compilation", "argv": sys.argv[1:]}) + "\\n")
if os.environ.get("FAKE_COMPILE_SAY"):
    print(os.environ["FAKE_COMPILE_SAY"], flush=True)
sys.exit(int(os.environ.get("FAKE_COMPILE_EXIT", "0")))
""" % str(CALLS)

RACER = """import json, sys, time
sys.path.insert(0, %r)
import morning_run
start = float(sys.argv[1])
while time.time() < start:
    pass
got, owner = morning_run.take_lock(morning_run.lock_path())
print(json.dumps(got), flush=True)
time.sleep(2)
if got:
    morning_run.release_lock(morning_run.lock_path())
""" % SCRIPTS


class Morning(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        shutil.copytree(FIXTURES / "tiny", SERIES / "tiny")
        for d in (RUNS, CONTROL, SECRETS):
            d.mkdir(parents=True)
        (TMP / "fake_night.py").write_text(FAKE_NIGHT, encoding="utf-8")
        (TMP / "fake_upload.py").write_text(FAKE_UPLOAD, encoding="utf-8")
        (TMP / "fake_compile.py").write_text(FAKE_COMPILE, encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(SERIES), "AIDIZI_RUNS": str(RUNS),
                                                "AIDIZI_CONTROL": str(CONTROL), "AIDIZI_SECRETS": str(SECRETS)})
        self.env.start()
        self.patches = [
            mock.patch.object(morning_run, "night_command",
                              lambda slug, eps, night: [sys.executable, str(TMP / "fake_night.py"), slug, *eps, "--night", night]),
            mock.patch.object(morning_run, "upload_command",
                              lambda slug, eps: [sys.executable, str(TMP / "fake_upload.py"), slug, *eps]),
            mock.patch.object(morning_run, "compilation_command",
                              lambda slug: [sys.executable, str(TMP / "fake_compile.py"), slug]),
            mock.patch.object(morning_run, "AHEAD_DAYS", 0),  # catching up is tested on its own (test_behind_*)
        ]
        for p in self.patches:
            p.start()
        self.queue("t01e01", day=1)
        self.queue("t01e02", day=2)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.env.stop()
        shutil.rmtree(TMP, ignore_errors=True)

    def queue(self, *eps, day, status="ready", written="2026-12-01T05:00:00"):
        q = SERIES / "tiny" / "queue"
        q.mkdir(exist_ok=True)
        common.write_json(q / ("day-%03d.json" % day), {"day": day, "status": status, "episodes": list(eps), "written": written})

    def status(self, day):
        return common.read_json(SERIES / "tiny" / "queue" / ("day-%03d.json" % day))["status"]

    def calls(self, tool=None):
        if not CALLS.exists():
            return []
        rows = [json.loads(line) for line in CALLS.read_text(encoding="utf-8").splitlines()]
        return [r["argv"] for r in rows if tool is None or r["tool"] == tool]

    def run_morning(self, *extra):
        out = io.StringIO()
        with redirect_stdout(out):
            code = morning_run.main(["tiny", "--wait-minutes", "0", *extra])
        self.out = out.getvalue()
        return code

    def report(self):
        return (RUNS / "tiny" / "reports" / ("%s.md" % datetime.date.today().isoformat())).read_text(encoding="utf-8")

    def passed(self, ep):
        for lang in ("en", "tr"):
            common.write_json(common.run_dir("tiny/" + ep, lang, "check") / "report.json", {"failed": []})

    def test_pause_all_does_nothing_but_says_so(self):
        (CONTROL / "PAUSE_ALL").write_text("", encoding="utf-8")
        self.assertEqual(self.run_morning(), 0)
        self.assertEqual(self.calls(), [])
        self.assertIn("paused by control/PAUSE_ALL", self.report())
        self.assertEqual(self.status(1), "ready")
        self.assertFalse((RUNS / "morning.lock").exists())

    def test_pause_all_while_waiting_says_so(self):
        self.queue("t01e01", day=1, status="uploaded")
        self.queue("t01e02", day=2, status="uploaded")
        real = morning_run.pick_day

        def pick(*a):
            (CONTROL / "PAUSE_ALL").write_text("", encoding="utf-8")
            return real(*a)

        with mock.patch.object(morning_run, "pick_day", pick):
            self.assertEqual(self.run_morning("--wait-minutes", "5"), 0)
        self.assertEqual(self.calls(), [])
        self.assertIn("paused by control/PAUSE_ALL", self.report())

    def test_oldest_ready_day_produced_uploaded_and_reported(self):
        self.assertEqual(self.run_morning(), 0)
        night = self.calls("night")
        self.assertEqual(len(night), 1)
        self.assertEqual(night[0][:2], ["tiny", "t01e01"])
        self.assertEqual(night[0][night[0].index("--night") + 1], datetime.date.today().isoformat())
        self.assertEqual(self.calls("upload"), [["tiny", "t01e01"]])
        self.assertEqual(self.status(1), "uploaded")
        self.assertEqual(self.status(2), "ready")
        md = self.report()
        for section in ("## Written by the story task", "## Produced", "## Uploaded", "## Failed", "## Buffer", "## Disk",
                        "## Episodes of the day"):
            self.assertIn(section, md)
        self.assertIn("| stills | 42 | t01e01 | - |", md)
        self.assertIn("video vid_t01e01_en, publishes 2026-12-08T09:00:00Z", md)
        self.assertIn("days ready (not produced): 1 (2)", md)
        self.assertIn("| t01e01 |", md)
        self.assertIn("Turkish one-line summary is not available", md)
        self.assertEqual((RUNS / "tiny" / "reports" / "latest.md").read_text(encoding="utf-8"), md)
        self.assertFalse((RUNS / "morning.lock").exists())

    def test_day_zero_uploads_first(self):
        """2026-12-07: s01e01-02 were made before the queue began; a produced day 0 puts them first."""
        (SERIES / "tiny" / "queue" / "day-002.json").unlink()
        self.queue("t01e01", day=0, status="produced")
        self.queue("t01e02", day=1)
        self.passed("t01e01")
        self.assertEqual(self.run_morning(), 0)
        self.assertEqual([c[1:2] for c in self.calls("night")], [["t01e02"]])
        self.assertEqual(self.calls("upload"), [["tiny", "t01e01", "t01e02"]])
        self.assertEqual((self.status(0), self.status(1)), ("uploaded", "uploaded"))

    def test_behind_produces_the_next_ready_days_in_order(self):
        """After the PC was off: too few episodes made but not out, so the run produces another ready day."""
        with mock.patch.object(morning_run, "AHEAD_DAYS", 3):
            self.assertEqual(self.run_morning(), 0)
        night = self.calls("night")
        today = datetime.date.today().isoformat()
        self.assertEqual([(c[1], c[c.index("--night") + 1]) for c in night], [("t01e01", today), ("t01e02", today + "-2")])
        self.assertEqual(self.calls("upload"), [["tiny", "t01e01", "t01e02"]])
        self.assertEqual((self.status(1), self.status(2)), ("uploaded", "uploaded"))
        md = self.report()
        self.assertIn("Day 2 (catching up): t01e02.", md)
        self.assertIn("behind (1 produced episodes not out yet, 3 wanted): producing day 2 too", md)
        self.assertIn('t01e02 "', md.split("## Episodes of the day")[1])

    def test_behind_is_measured_on_episodes_not_out_yet(self):
        self.passed("t01e02")
        record = {"video_id": "v", "publish_at": "2030-01-01T09:00:00Z"}
        for lang, key in (("en", "main"), ("tr", "tr")):
            common.write_json(common.run_dir("tiny/t01e02", lang) / ("upload_%s.json" % key), record)
        self.assertEqual(morning_run.episodes_ahead("tiny"), 1)
        common.write_json(common.run_dir("tiny/t01e02", "en") / "upload_main.json", dict(record, publish_at="2020-01-01T09:00:00Z"))
        self.assertEqual(morning_run.episodes_ahead("tiny"), 0)
        self.passed("t01e01")
        self.assertEqual(morning_run.episodes_ahead("tiny"), 1)

    def test_behind_but_no_time_left_waits_for_the_next_run(self):
        with mock.patch.object(morning_run, "AHEAD_DAYS", 3):
            self.assertEqual(self.run_morning("--upload-hours", "20"), 0)
        self.assertEqual(len(self.calls("night")), 1)
        self.assertEqual(self.status(2), "ready")
        self.assertIn("day 2 waits for the next run", self.report())

    def test_behind_stops_at_the_last_ready_day(self):
        (SERIES / "tiny" / "queue" / "day-002.json").unlink()
        with mock.patch.object(morning_run, "AHEAD_DAYS", 3):
            self.assertEqual(self.run_morning(), 0)
        self.assertEqual(len(self.calls("night")), 1)
        self.assertIn("but no other ready story day", self.report())

    def test_story_task_silent_needs_attention_and_buffer_is_counted(self):
        log_file = SERIES / "tiny" / "story" / "task_log.md"
        old = (datetime.datetime.now() - datetime.timedelta(hours=50)).strftime("%Y-%m-%d %H:%M")
        log_file.write_text("2026-12-01 06:00 day 1 written\n- %s nothing to write\n" % old, encoding="utf-8")
        self.assertEqual(self.run_morning("--no-upload"), 0)
        md = self.report()
        self.assertIn("needs attention: the story task has not run since %s (is the Claude app open?); production goes "
                      "on for 1 more ready day(s)" % old, md)
        self.assertIn("- production can go on for 1 more morning(s) with no new story day", md)
        self.assertIn("- story task last ran: %s" % old, md)
        recent = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        log_file.write_text("- %s nothing to write\n" % recent, encoding="utf-8")
        self.run_morning("--no-upload")
        self.assertNotIn("story task has not run", self.report().split("---")[-1])

    def test_rehearsal_days_are_scheduled_when_going_live(self):
        """Review 2026-12-07: a day uploaded in the rehearsal (videos with no publish time) must be uploaded again by the
        first live run, so its videos get their slots before later episodes."""
        (CONTROL / "REHEARSAL").write_text("", encoding="utf-8")
        with mock.patch.dict(os.environ, {"FAKE_UPLOAD_NO_TIME": "1"}):
            self.assertEqual(self.run_morning(), 0)
        self.assertEqual(self.status(1), "uploaded")
        (CONTROL / "REHEARSAL").unlink()
        self.assertEqual(self.run_morning(), 0)
        self.assertEqual(self.calls("upload"), [["tiny", "t01e01"], ["tiny", "t01e01", "t01e02"]])
        self.assertEqual((self.status(1), self.status(2)), ("uploaded", "uploaded"))
        self.run_morning()
        self.assertEqual(len(self.calls("upload")), 2, "a day whose videos have their times is not opened again")

    def test_recut_whose_new_upload_did_not_go_up_reopens_its_day(self):
        """Review 3 (2026-12-07): a re-cut rewrites the record with no video; if the new upload does not go up that
        run, its day ("uploaded") must come back, or the episode would be skipped for good."""
        self.assertEqual(self.run_morning(), 0)
        self.assertEqual(self.status(1), "uploaded")
        common.write_json(common.run_dir("tiny/t01e01", "en") / "upload_main.json",
                          {"superseded": ["vid_t01e01_en"], "publish_at": "2026-12-08T09:00:00Z"})
        self.run_morning()
        self.assertEqual(self.calls("upload")[-1][:2], ["tiny", "t01e01"])

    def test_ready_day_already_passed_is_marked_and_skipped(self):
        self.passed("t01e01")
        self.assertEqual(self.run_morning(), 0)
        self.assertEqual([c[1:2] for c in self.calls("night")], [["t01e02"]])
        self.assertEqual(self.calls("upload"), [["tiny", "t01e01", "t01e02"]])
        self.assertEqual((self.status(1), self.status(2)), ("uploaded", "uploaded"))

    def test_no_ready_day_needs_attention(self):
        self.queue("t01e01", day=1, status="uploaded")
        self.queue("t01e02", day=2, status="uploaded")
        self.assertEqual(self.run_morning(), 0)
        self.assertEqual(self.calls("night") + self.calls("upload"), [])
        self.assertEqual(self.calls("compilation"), [["tiny"]])  # nothing to upload counts as a clean upload
        md = self.report()
        self.assertIn("Result: needs attention: no ready story day.", md)
        self.assertTrue(md.startswith("# Morning %s, series tiny: needs attention: no ready story day\n"
                                      % datetime.date.today().isoformat()), md[:200])
        self.assertNotIn("nothing to do", md)
        self.assertIn("no ready day to produce", md)

    def test_written_today_listed(self):
        self.queue("t01e02", day=2, written=datetime.date.today().isoformat() + "T06:05:00")
        self.run_morning("--no-upload")
        self.assertIn("- day 2: t01e02", self.report())

    def test_no_upload_flag(self):
        self.assertEqual(self.run_morning("--no-upload"), 0)
        self.assertEqual(len(self.calls("night")), 1)
        self.assertEqual(self.calls("upload"), [])
        self.assertEqual(self.status(1), "produced")
        self.assertIn("Upload not run: --no-upload.", self.report())

    def test_pause_upload_then_backlog_uploaded_in_order(self):
        (CONTROL / "PAUSE_UPLOAD").write_text("", encoding="utf-8")
        self.assertEqual(self.run_morning(), 0)
        self.assertEqual(self.calls("upload"), [])
        self.assertEqual(self.status(1), "produced")
        self.assertIn("PAUSE_UPLOAD is present", self.report())
        (CONTROL / "PAUSE_UPLOAD").unlink()
        self.assertEqual(self.run_morning(), 0)
        self.assertEqual(self.calls("upload"), [["tiny", "t01e01", "t01e02"]])
        self.assertEqual((self.status(1), self.status(2)), ("uploaded", "uploaded"))
        self.assertEqual(self.report().count("# Morning "), 2)

    def test_night_failure_exit_1_day_stays_ready(self):
        with mock.patch.dict(os.environ, {"FAKE_NIGHT_FAIL": "t01e01"}):
            self.assertEqual(self.run_morning(), 1)
        self.assertEqual(self.status(1), "ready")
        self.assertEqual(self.calls("upload"), [])
        md = self.report()
        self.assertIn("Result: FAILED", md)
        self.assertIn("day 1 not produced: t01e01 did not pass the check", md)
        self.assertIn("stage check, t01e01: returned 1", md)
        self.assertEqual(common.read_json(SERIES / "tiny" / "queue" / "day-001.json")["attempts"], 1)

    def test_upload_deferred_exit_75(self):
        say = "[06:10:00] upload tiny/t01e01 en DEFERRED to the next run: quota for today would run out"
        with mock.patch.dict(os.environ, {"FAKE_UPLOAD_EXIT": "75", "FAKE_UPLOAD_SAY": say}):
            self.assertEqual(self.run_morning(), 75)
        self.assertEqual(self.status(1), "produced")
        md = self.report()
        self.assertIn("Result: upload deferred", md)
        self.assertIn("upload tiny/t01e01 en DEFERRED to the next run: quota for today would run out", md.split("## Deferred")[1])

    def test_weekly_compilation_runs_after_a_clean_upload(self):
        """Ruling 61: after the Shorts went up cleanly; its lines reach the report; analytics says not configured."""
        say = "[06:20:00] compilation week 1 en DEFERRED to the next run: HTTP 400 uploadLimitExceeded"
        with mock.patch.dict(os.environ, {"FAKE_COMPILE_EXIT": "75", "FAKE_COMPILE_SAY": say}):
            self.assertEqual(self.run_morning(), 75)
        self.assertEqual(self.calls("compilation"), [["tiny"]])
        md = self.report()
        self.assertIn("## Weekly compilation\n\nExit code 75.", md)
        self.assertIn("compilation week 1 en DEFERRED to the next run", md.split("## Deferred")[1])
        self.assertIn("Result: weekly compilation deferred", md)
        self.assertIn("## YouTube Analytics", md)
        self.assertIn("en (channel main): not configured: no analytics sign-in (run scripts/youtube_auth.py main --analytics)", md)
        self.assertIn("Not in the API (Studio only)", md)
        self.assertIn("## 60-second test cuts\n\n- no test cut uploaded", md)
        self.assertNotIn("Yesterday's videos on YouTube: not checked", md)

    def test_weekly_compilation_waits_when_the_upload_did_not_finish(self):
        """A deferred Shorts upload (the channel's daily limit) keeps the compilation out of that run."""
        with mock.patch.dict(os.environ, {"FAKE_UPLOAD_EXIT": "75"}):
            self.assertEqual(self.run_morning(), 75)
        self.assertEqual(self.calls("compilation"), [])
        self.assertIn("Not run: the Shorts upload did not finish cleanly this run", self.report())

    def test_weekly_compilation_failure_fails_the_run(self):
        say = "[06:20:00] compilation week 1 en FAILED: RuntimeError: week 1 en: built 10.0 s, expected 20.0 s"
        with mock.patch.dict(os.environ, {"FAKE_COMPILE_EXIT": "1", "FAKE_COMPILE_SAY": say}):
            self.assertEqual(self.run_morning(), 1)
        self.assertIn("compilation: compilation week 1 en FAILED: RuntimeError", self.report().split("## Failed")[1])

    def test_upload_failed_exit_1(self):
        with mock.patch.dict(os.environ, {"FAKE_UPLOAD_EXIT": "1"}):
            self.assertEqual(self.run_morning(), 1)
        self.assertEqual(self.status(1), "produced")

    def test_upload_not_configured_needs_attention(self):
        say = "[06:10:00] upload NOT CONFIGURED: channel tr has no token file: run scripts/youtube_auth.py tr"
        with mock.patch.dict(os.environ, {"FAKE_UPLOAD_EXIT": "78", "FAKE_UPLOAD_SAY": say}):
            self.assertEqual(self.run_morning(), 0)
            md = self.report()
            self.assertIn("Result: needs attention: upload not configured: channel tr has no token file: run "
                          "scripts/youtube_auth.py tr.", md)
            self.assertIn("- upload not configured: channel tr has no token file: run scripts/youtube_auth.py tr",
                          md.split("## Needs attention")[1])
            self.assertNotIn("Result: ok", md)
            self.assertEqual(self.status(1), "produced")
            self.assertEqual(self.run_morning(), 0)
        self.assertEqual([c[1:2] for c in self.calls("night")], [["t01e01"], ["t01e02"]])

    def test_upload_not_configured_without_a_reason_line(self):
        with mock.patch.dict(os.environ, {"FAKE_UPLOAD_EXIT": "78"}):
            self.assertEqual(self.run_morning(), 0)
        self.assertIn("Result: needs attention: upload not configured (exit 78); see the log.", self.report())

    def test_uploaded_video_past_its_publish_time_needs_attention(self):
        say = ("[06:10:00] tiny/t01e01 en NEEDS ATTENTION: uploaded by an earlier run for 2026-12-01T09:00:00Z, which has "
               "passed or is close: check it in Studio")
        with mock.patch.dict(os.environ, {"FAKE_UPLOAD_SAY": say}):
            self.assertEqual(self.run_morning(), 0)
        md = self.report()
        self.assertIn("Result: needs attention: upload: tiny/t01e01 en NEEDS ATTENTION: uploaded by an earlier run", md)

    def test_night_time_limit_kills_the_child(self):
        with mock.patch.dict(os.environ, {"FAKE_NIGHT_SLEEP": "60"}):
            self.assertEqual(self.run_morning("--night-hours", "0.0005"), 75)
        md = self.report()
        self.assertIn("night run stopped at the time limit", md.split("## Deferred")[1])
        self.assertIn("Result: night run deferred", md)
        self.assertEqual(self.status(1), "ready")
        self.assertNotIn("attempts", common.read_json(SERIES / "tiny" / "queue" / "day-001.json"))

    def test_machine_failure_is_deferred_not_counted(self):
        with mock.patch.dict(os.environ, {"FAKE_NIGHT_CRASH": "t01e01"}):
            self.assertEqual(self.run_morning("--no-upload"), 75)
            md = self.report()
            self.assertIn("Result: night run deferred", md)
            self.assertIn("memory gate", md.split("## Deferred")[1])
            self.assertNotIn("day 1 not produced", md)
            self.assertEqual(self.run_morning("--no-upload"), 75)
            self.assertEqual(self.run_morning("--no-upload"), 75)
        day = common.read_json(SERIES / "tiny" / "queue" / "day-001.json")
        self.assertEqual(day["status"], "ready")
        self.assertNotIn("attempts", day)
        last = self.report().split("\n---\n")[-1]
        self.assertIn("Result: needs attention: day 1 was deferred for a machine problem on the previous run too", last)
        self.assertEqual(self.run_morning("--no-upload"), 0)
        day = common.read_json(SERIES / "tiny" / "queue" / "day-001.json")
        self.assertEqual(day["status"], "produced")
        self.assertNotIn("machine_deferrals", day)

    def test_first_machine_deferral_is_not_attention(self):
        with mock.patch.dict(os.environ, {"FAKE_NIGHT_CRASH": "t01e01"}):
            self.assertEqual(self.run_morning("--no-upload"), 75)
        self.assertNotIn("needs attention", self.report())

    def test_lock_held_by_a_live_process(self):
        lock = RUNS / "morning.lock"
        common.write_json(lock, morning_run.lock_record(os.getpid()))
        self.assertEqual(self.run_morning(), 0)
        self.assertEqual(self.calls(), [])
        self.assertTrue(lock.exists())
        self.assertEqual(self.status(1), "ready")
        self.assertIn("another run holds the lock (pid %d" % os.getpid(), self.report())

    def test_stale_lock_taken_over(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        self.assertIsNone(morning_run.process_created(dead.pid))
        self.assertIsInstance(morning_run.process_created(os.getpid()), int)
        common.write_json(RUNS / "morning.lock", {"pid": dead.pid, "created": 1, "started": "x"})
        self.assertEqual(self.run_morning(), 0)
        self.assertEqual(len(self.calls("night")), 1)
        self.assertFalse((RUNS / "morning.lock").exists())

    def test_resume_only_runs_after_a_run_was_cut_off(self):
        """2026-12-07: the logon task carries on a run the PC's power cut stopped, and does nothing otherwise."""
        lock = RUNS / "morning.lock"
        self.assertEqual(self.run_morning("--resume-only"), 0)
        self.assertEqual(self.calls(), [])
        self.assertFalse((RUNS / "tiny" / "reports").exists(), "nothing is written when no run was cut off")
        common.write_json(lock, morning_run.lock_record(os.getpid()))
        self.assertEqual(self.run_morning("--resume-only"), 0)
        self.assertEqual(self.calls(), [])
        self.assertFalse((RUNS / "tiny" / "reports").exists(), "a run going on is left alone, with no report line")
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        common.write_json(lock, {"pid": dead.pid, "created": 1, "started": "x"})
        self.assertEqual(self.run_morning("--resume-only"), 0)
        self.assertEqual(len(self.calls("night")), 1)
        self.assertFalse(lock.exists())

    def test_lock_of_a_reused_pid_is_stale(self):
        """The owner's pid now belongs to another live process (here: this one, started at another time)."""
        rec = morning_run.lock_record(os.getpid())
        common.write_json(RUNS / "morning.lock", dict(rec, created=rec["created"] - 1))
        self.assertEqual(self.run_morning(), 0)
        self.assertEqual(len(self.calls("night")), 1)
        self.assertFalse((RUNS / "morning.lock").exists())

    def test_empty_or_unreadable_lock_is_stale(self):
        for content in (b"", b"{not json", b"\xff\xfe", b"[1, 2]"):
            (RUNS / "morning.lock").write_bytes(content)
            got, owner = morning_run.take_lock(RUNS / "morning.lock")
            self.assertTrue(got, content)
            self.assertEqual(common.read_json(RUNS / "morning.lock")["pid"], os.getpid())
            morning_run.release_lock(RUNS / "morning.lock")
            self.assertFalse((RUNS / "morning.lock").exists())
        self.assertEqual([p.name for p in RUNS.iterdir()], [])

    def test_stale_takeover_keeps_a_lock_made_meanwhile(self):
        """Between reading a stale lock and replacing it, another run made a fresh lock: it must survive."""
        lock = RUNS / "morning.lock"
        common.write_json(lock, {"pid": 1, "created": 1, "started": "old"})
        fresh = dict(morning_run.lock_record(os.getpid()), started="fresh")
        real = morning_run.owner_alive

        def alive(owner):
            if owner.get("started") == "old":
                common.write_json(lock, fresh)
                return False
            return real(owner)

        with mock.patch.object(morning_run, "owner_alive", alive):
            got, owner = morning_run.take_lock(lock)
        self.assertFalse(got)
        self.assertEqual(owner["started"], "fresh")
        self.assertEqual(common.read_json(lock), fresh)

    def test_racing_runs_one_wins(self):
        racer = TMP / "racer.py"
        racer.write_text(RACER, encoding="utf-8")
        common.write_json(RUNS / "morning.lock", {"pid": 1, "created": 1, "started": "old"})
        start = "%.3f" % (time.time() + 3)
        procs = [subprocess.Popen([sys.executable, str(racer), start], stdout=subprocess.PIPE, text=True) for _ in range(6)]
        results = [json.loads(p.communicate(timeout=60)[0]) for p in procs]
        self.assertEqual(results.count(True), 1, results)
        self.assertFalse((RUNS / "morning.lock").exists())

    def test_total_budget_limits_the_children(self):
        self.queue("t01e01", day=1, status="produced")
        self.passed("t01e01")
        t0 = time.time()
        with mock.patch.dict(os.environ, {"FAKE_NIGHT_SLEEP": "60"}):
            self.assertEqual(self.run_morning("--total-hours", "0.001"), 1)
        self.assertLess(time.time() - t0, 30)
        md = self.report()
        self.assertIn("night run stopped at the time limit", md)
        self.assertIn("upload not run: the 0.0 h budget of this run is used up", md)
        self.assertEqual(self.calls("upload"), [])

    def test_task_limit_leaves_room_for_the_report(self):
        ps1 = (common.ROOT / "scripts" / "register_morning_task.ps1").read_text(encoding="utf-8")
        hours = float(re.search(r"-ExecutionTimeLimit \(New-TimeSpan -Hours (\d+(?:\.\d+)?)\)", ps1).group(1))
        args = morning_run.parse_args(["vows"])
        self.assertEqual((hours, args.total_hours), (10, 9.5))
        self.assertGreaterEqual(args.total_hours, args.wait_minutes / 60 + 6)

    def test_day_failing_twice_is_set_aside(self):
        with mock.patch.dict(os.environ, {"FAKE_NIGHT_FAIL": "t01e01"}):
            self.assertEqual(self.run_morning("--no-upload"), 1)
            day = common.read_json(SERIES / "tiny" / "queue" / "day-001.json")
            self.assertEqual((day["status"], day["attempts"]), ("ready", 1))
            self.assertEqual(self.run_morning("--no-upload"), 1)
        day = common.read_json(SERIES / "tiny" / "queue" / "day-001.json")
        self.assertEqual((day["status"], day["attempts"], day["failed_episodes"]), ("failed", 0, ["t01e01"]))
        banner = "**Day 1: episodes t01e01 failed their checks twice. It needs a hand; production stopped."
        for _ in range(2):
            last = self.report().split("\n---\n")[-1]
            self.assertIn(banner, last)
            self.assertIn('set "status": "ready" in series/tiny/queue/day-001.json', last)
            self.assertLess(last.index(banner), last.index("## Written by the story task"))
            self.assertEqual(self.run_morning(), 1)
        self.assertEqual([c[1:2] for c in self.calls("night")], [["t01e01"], ["t01e01"]])
        self.assertEqual(self.calls("upload"), [])
        self.assertEqual((self.status(1), self.status(2)), ("failed", "ready"))
        self.assertIn("days failed: 1", self.report())
        self.queue("t01e01", day=1)
        self.assertEqual(self.run_morning("--no-upload"), 0)
        self.assertEqual([c[1:2] for c in self.calls("night")], [["t01e01"]] * 3)
        self.assertEqual(self.status(1), "produced")

    def test_failed_day_still_lets_earlier_days_upload(self):
        self.queue("t01e01", day=1, status="produced")
        self.passed("t01e01")
        with mock.patch.dict(os.environ, {"FAKE_NIGHT_FAIL": "t01e02"}):
            for _ in range(2):
                self.assertEqual(self.run_morning("--no-upload"), 1)
        self.assertEqual(self.status(2), "failed")
        self.assertEqual(self.run_morning(), 1)
        self.assertEqual(len(self.calls("night")), 2)
        self.assertEqual(self.calls("upload"), [["tiny", "t01e01"]])
        self.assertEqual((self.status(1), self.status(2)), ("uploaded", "failed"))

    def test_low_disk_skips_production(self):
        self.assertEqual(self.run_morning("--min-free-gb", "1000000", "--no-upload"), 1)
        self.assertEqual(self.calls("night"), [])
        self.assertEqual(self.status(1), "ready")
        self.assertNotIn("attempts", common.read_json(SERIES / "tiny" / "queue" / "day-001.json"))
        self.assertIn("1000000 GiB needed: night run not started", self.report())

    def test_report_write_in_the_crash_path_never_raises(self):
        def boom(*a):
            raise RuntimeError("run broke")

        def no_disk(*a):
            raise OSError(28, "No space left on device")

        with mock.patch.object(morning_run, "run", boom), mock.patch.object(morning_run, "write_report", no_disk):
            self.assertEqual(self.run_morning(), 1)
        self.assertIn("crashed: RuntimeError: run broke", self.report())
        self.assertFalse((RUNS / "morning.lock").exists())
        with mock.patch.object(morning_run, "run", boom), mock.patch.object(morning_run, "write_report", no_disk), \
                mock.patch("builtins.open", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(morning_run.report_safely(RUNS / "tiny" / "reports", datetime.date.today(), "x"), None)

    def test_crash_before_the_run_leaves_a_crash_file(self):
        (RUNS / "tiny").mkdir(parents=True)
        (RUNS / "tiny" / "reports").write_text("not a folder", encoding="utf-8")
        self.assertEqual(self.run_morning(), 1)
        text = (RUNS / "morning-crash.txt").read_text(encoding="utf-8")
        self.assertIn("Traceback", text)
        self.assertIn("tiny", text)
        self.assertEqual(self.calls(), [])
        self.assertFalse((RUNS / "morning.lock").exists())

    def test_import_error_leaves_a_crash_file(self):
        script = str(common.ROOT / "scripts" / "morning_run.py")
        code = ("import runpy, sys; sys.modules['story'] = None; sys.argv = [%r] + sys.argv[1:]; "
                "runpy.run_path(%r, run_name='__main__')" % (script, script))
        for argv, crash in ((["tiny"], RUNS / "tiny" / "reports" / ("crash-%s.txt" % datetime.date.today().isoformat())),
                            ([], RUNS / "morning-crash.txt")):
            done = subprocess.run([sys.executable, "-c", code, *argv], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
            text = crash.read_text(encoding="utf-8")
            self.assertIn("ModuleNotFoundError: import of story halted", text)
            self.assertIn("Traceback", text)

    def test_children_are_told_who_holds_the_lock(self):
        mine = "%d:%d" % (os.getpid(), morning_run.process_created(os.getpid()))
        self.assertEqual(morning_run.child_env({})["AIDIZI_LOCK_OWNER"], mine)
        self.run_morning("--no-upload")
        rows = [json.loads(line) for line in CALLS.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["owner"] for r in rows], [mine])

    def test_lock_without_hard_links(self):
        lock = RUNS / "morning.lock"
        with mock.patch.object(morning_run.os, "link", side_effect=OSError(1, "hard links not supported")):
            got, _ = morning_run.take_lock(lock)
            self.assertTrue(got)
            self.assertEqual(common.read_json(lock)["pid"], os.getpid())
            got, owner = morning_run.take_lock(lock)
            self.assertFalse(got)
            self.assertEqual(owner["pid"], os.getpid())
        morning_run.release_lock(lock)
        self.assertEqual([p.name for p in RUNS.iterdir()], [])

    def test_pause_all_during_the_night_is_paused_not_failed(self):
        with mock.patch.dict(os.environ, {"FAKE_NIGHT_PAUSE": "1"}):
            self.assertEqual(self.run_morning(), 0)
        md = self.report()
        self.assertIn("Result: paused", md)
        self.assertIn("paused before stage speech", md)
        self.assertNotIn("day 1 not produced", md)
        self.assertIn("## Failed\n\n- nothing", md)
        self.assertEqual(self.calls("upload"), [])
        self.assertIn("PAUSE_ALL is present", md)
        self.assertEqual(self.status(1), "ready")
        self.assertNotIn("attempts", common.read_json(SERIES / "tiny" / "queue" / "day-001.json"))

    def test_upload_failure_reasons_reach_the_report(self):
        say = "[06:10:00] upload tiny/t01e01 en FAILED: channel main: the sign-in was revoked or has expired " \
              "(invalid_grant): run scripts/youtube_auth.py main"
        with mock.patch.dict(os.environ, {"FAKE_UPLOAD_EXIT": "1", "FAKE_UPLOAD_SAY": say}):
            self.assertEqual(self.run_morning(), 1)
        self.assertIn("run scripts/youtube_auth.py main", self.report().split("## Failed")[1])

    def test_dry_run_starts_and_writes_nothing(self):
        self.assertEqual(self.run_morning("--dry-run"), 0)
        self.assertEqual(self.calls(), [])
        self.assertFalse((RUNS / "tiny" / "reports").exists())
        self.assertFalse((RUNS / "morning.lock").exists())
        self.assertEqual(self.status(1), "ready")
        self.assertIn("would run: ", self.out)
        self.assertIn("t01e01 --night %s" % datetime.date.today().isoformat(), self.out)
        self.assertIn("DRY RUN", self.out)

    def test_dry_run_does_not_mark_a_done_day_and_says_so(self):
        """Smoke test 2026-12-06: the dry run printed "marked produced" though it wrote nothing."""
        self.passed("t01e01")
        self.assertEqual(self.run_morning("--dry-run"), 0)
        self.assertEqual(self.status(1), "ready")
        self.assertIn("would be marked produced (dry run)", self.out)
        self.assertNotIn("check: marked produced", self.out)

    def test_ffmpeg_dir_from_local_settings(self):
        cfg = TMP / "local.json"
        common.write_json(cfg, {"ffmpeg_dir": "C:/tools/ffmpeg/bin"})
        env = morning_run.child_env(morning_run.local_config(cfg))
        self.assertTrue(env["PATH"].startswith(str(Path("C:/tools/ffmpeg/bin")) + os.pathsep))
        self.assertEqual(morning_run.child_env(morning_run.local_config(TMP / "missing.json"))["PATH"], os.environ["PATH"])


if __name__ == "__main__":
    unittest.main()
