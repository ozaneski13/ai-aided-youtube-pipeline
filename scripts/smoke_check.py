"""Smoke check for runs started outside the Claude app (Task Scheduler, a double-click): can this environment start,
see the GPU, find ffmpeg and the speech-recogniser model, and write to the repo? No third-party packages are required;
torch is tried if the environment has it. Prints one line per check and exits 0 even when a check fails, so the .bat
always gets to log everything.

Usage: <venv>\\Scripts\\python.exe scripts\\smoke_check.py <label>
"""
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def line(ok, what, detail=""):
    print("%s %-28s %s" % ("ok  " if ok else "FAIL" if ok is False else "skip", what, detail), flush=True)


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else "?"
    print("== %s  %s" % (label, time.strftime("%Y-%m-%d %H:%M:%S")))
    line(True, "python", "%s %s" % (sys.executable, platform.python_version()))
    cfg = Path(sys.prefix) / "pyvenv.cfg"
    home = ""
    if cfg.exists():
        for row in cfg.read_text(encoding="utf-8").splitlines():
            if row.startswith("home"):
                home = row.split("=", 1)[1].strip()
    line(bool(home) and Path(home).exists(), "venv base python", home or "(no pyvenv.cfg)")
    line(True, "console", "stdout is a console" if sys.stdout and sys.stdout.isatty() else "stdout redirected")
    for tool in ("ffmpeg", "ffprobe", "nvidia-smi"):
        path = shutil.which(tool)
        line(path is not None, tool, path or "not on PATH")
    gpu = shutil.which("nvidia-smi")
    if gpu:
        out = subprocess.run([gpu, "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        line(out.returncode == 0, "gpu", out.stdout.strip())
    hf = Path.home() / ".cache" / "huggingface"
    whisper = sorted(p.name for p in (hf / "hub").glob("models--*whisper*")) if (hf / "hub").exists() else []
    line(bool(whisper), "whisper model (user cache)", ", ".join(whisper) or str(hf))
    line((ROOT / ".cache" / "hf").exists(), "repo model cache", str(ROOT / ".cache" / "hf"))
    try:
        import torch
        line(torch.cuda.is_available(), "torch cuda", "%s, %s" % (torch.__version__,
                                                                  torch.cuda.get_device_name(0) if torch.cuda.is_available() else "no cuda"))
    except ModuleNotFoundError:
        line(None, "torch", "not installed here (the download environment needs none)")
    except Exception as e:  # report, never stop
        line(False, "torch", "%s: %s" % (type(e).__name__, e))
    probe = ROOT / "runs" / "_smoke" / ("write_%s.txt" % label)
    try:
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        line(True, "write to runs", str(probe))
    except OSError as e:
        line(False, "write to runs", str(e))
    line(True, "user", "%s, appdata %s" % (os.environ.get("USERNAME"), os.environ.get("APPDATA")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
