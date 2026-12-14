"""Download the approved model files into the pilot folder (resumable, size and sha256 checked).

Usage: python scripts/fetch_models.py [--set main|alternates|qa] [--ids a,b] [--workers 3]
Run with the small download venv (.venv-dl). Reads manifest.json, writes models/_state.json.
"""
import argparse
import hashlib
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "hf"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

from huggingface_hub import HfApi, hf_hub_download, snapshot_download  # noqa: E402

MODELS = ROOT / "models"
STAGE = MODELS / "_dl"
STATE = MODELS / "_state.json"
LOCK = threading.Lock()
GIB = 2 ** 30


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {}


def save_state(state):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, STATE)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(8 * 2 ** 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def expected_files(api, repo):
    info = api.model_info(repo, files_metadata=True)
    out = {}
    for s in info.siblings:
        lfs = getattr(s, "lfs", None)
        sha = None
        if lfs:
            sha = lfs.get("sha256") if isinstance(lfs, dict) else getattr(lfs, "sha256", None)
        out[s.rfilename] = {"size": s.size, "sha256": sha}
    return out


def already_ok(entry, state):
    rec = state.get(entry["id"])
    if not rec or not rec.get("ok"):
        return False
    for rel, meta in rec["files"].items():
        p = ROOT / rel
        if not p.exists() or p.stat().st_size != meta["size"]:
            return False
    return True


def fetch_one(api, entry, state):
    eid = entry["id"]
    with LOCK:
        if already_ok(entry, state):
            print("skip %s (verified earlier)" % eid, flush=True)
            return True
    t0 = time.time()
    repo = entry["repo"]
    meta = expected_files(api, repo)
    if entry["file"] == "*":
        dest_dir = ROOT / entry["dest"]
        snapshot_download(repo, local_dir=str(dest_dir))
        files = [(dest_dir / name, m) for name, m in meta.items()]
    else:
        m = meta[entry["file"]]
        target = ROOT / entry["dest"] / Path(entry["file"]).name
        if not (target.exists() and target.stat().st_size == m["size"]):
            stage = STAGE / repo.replace("/", "__")
            got = Path(hf_hub_download(repo, entry["file"], local_dir=str(stage)))
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(got, target)
        files = [(target, m)]
    dl_seconds = time.time() - t0
    record = {"ok": True, "files": {}, "download_seconds": round(dl_seconds, 1)}
    for path, m in files:
        size = path.stat().st_size if path.exists() else -1
        if size != m["size"]:
            print("FAIL %s: %s size %d, expected %d" % (eid, path.name, size, m["size"]), flush=True)
            record["ok"] = False
            continue
        digest = None
        if m["sha256"]:
            digest = sha256_of(path)
            if digest != m["sha256"]:
                print("FAIL %s: %s sha256 mismatch" % (eid, path.name), flush=True)
                record["ok"] = False
                continue
        record["files"][path.relative_to(ROOT).as_posix()] = {"size": size, "sha256": digest}
    record["total_seconds"] = round(time.time() - t0, 1)
    with LOCK:
        state[eid] = record
        save_state(state)
    total = sum(f["size"] for f in record["files"].values())
    print("%s %s: %.2f GiB in %.0f s" % ("ok  " if record["ok"] else "FAIL", eid, total / GIB, dl_seconds), flush=True)
    return record["ok"]


def tree_bytes(root):
    total = 0
    for base, _dirs, names in os.walk(root):
        for n in names:
            try:
                total += os.path.getsize(os.path.join(base, n))
            except OSError:
                pass
    return total


def progress_loop(stop, want_gib):
    last, last_t = tree_bytes(MODELS), time.time()
    while not stop.wait(30):
        now, now_t = tree_bytes(MODELS), time.time()
        speed = (now - last) / max(now_t - last_t, 1e-6) / 2 ** 20
        print("[%s] on disk %.1f GiB (this run wants about %.1f) | %.0f MiB/s"
              % (time.strftime("%H:%M:%S"), now / GIB, want_gib, speed), flush=True)
        last, last_t = now, now_t


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="main", choices=["main", "alternates", "qa"])
    ap.add_argument("--ids", default="")
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()

    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    entries = manifest["main"] + manifest["alternates"] + manifest["qa"] if args.ids else manifest[args.set]
    if args.ids:
        wanted = [x.strip() for x in args.ids.split(",") if x.strip()]
        by_id = {e["id"]: e for e in entries}
        missing = [w for w in wanted if w not in by_id]
        if missing:
            print("unknown ids: %s" % ", ".join(missing))
            return 2
        entries = [by_id[w] for w in wanted]

    MODELS.mkdir(parents=True, exist_ok=True)
    state = load_state()
    api = HfApi()
    stop = threading.Event()
    threading.Thread(target=progress_loop, args=(stop, sum(e["gb"] for e in entries)), daemon=True).start()
    results = {}

    def run(entry):
        try:
            results[entry["id"]] = fetch_one(api, entry, state)
        except Exception as exc:  # one failed file must not stop the others
            results[entry["id"]] = False
            print("FAIL %s: %s: %s" % (entry["id"], type(exc).__name__, exc), flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(run, entries))
    stop.set()
    bad = [k for k, v in results.items() if not v]
    print("DONE ok=%d fail=%d %s" % (len(results) - len(bad), len(bad), ",".join(bad)), flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
