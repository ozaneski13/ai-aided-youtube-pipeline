"""Smoke test driver for a run started by Windows Task Scheduler (outside the Claude app), with no window.
Started with pythonw from the speech environment, whose base Python lives outside the app's private folders. It runs
scripts/smoke_check.py with each environment's python.exe (no console window) and the comfy environment's pythonw, and
writes everything to runs/_smoke/smoke_task.log.

Usage: <.venv-tts>\\Scripts\\pythonw.exe scripts\\smoke_task.py
"""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def main():
    log_path = ROOT / "runs" / "_smoke" / "smoke_task.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as log:
        log.write("==== %s driver %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), sys.executable))
        cfg = ROOT / ".venv-comfy" / "pyvenv.cfg"
        log.write("-- comfy pyvenv.cfg:\n%s\n" % (cfg.read_text(encoding="utf-8") if cfg.exists() else "(missing)"))
        runs = [(".venv-%s" % v, "python.exe", v) for v in ("comfy", "tts", "dl")]
        runs.append((".venv-comfy", "pythonw.exe", "comfy_pythonw"))
        for venv, exe, label in runs:
            path = ROOT / venv / "Scripts" / exe
            if not path.exists():
                log.write("FAIL %s has no %s\n" % (venv, exe))
                continue
            try:
                out = subprocess.run([str(path), str(ROOT / "scripts" / "smoke_check.py"), label], cwd=ROOT,
                                     capture_output=True, text=True, encoding="utf-8", errors="replace",
                                     timeout=300, creationflags=NO_WINDOW)
                log.write(out.stdout + out.stderr + "-- exit %d\n" % out.returncode)
            except Exception as e:  # log, never stop
                log.write("FAIL %s %s: %s: %s\n" % (venv, exe, type(e).__name__, e))
            log.flush()
        log.write("==== done %s\n" % time.strftime("%H:%M:%S"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
