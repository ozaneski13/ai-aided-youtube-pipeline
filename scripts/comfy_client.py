"""A private headless ComfyUI on 127.0.0.1:8189 and the few HTTP calls the stages need. No third-party packages."""
import contextlib
import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from common import NO_WINDOW, ROOT, kill_tree, log, memory_gate, read_json, tie_to_parent

PORT = 8189
HOST = "http://127.0.0.1:%d" % PORT
COMFY = ROOT / "tools" / "ComfyUI"
DATA = ROOT / "comfy_data"
PYTHON = ROOT / ".venv-comfy" / "Scripts" / "python.exe"
CONFIG = ROOT / "config"


class ServerDied(RuntimeError):
    pass


class PromptFailed(RuntimeError):
    pass


def pipeline_config():
    return read_json(CONFIG / "pipeline.json")


class LazyComfy:
    """One ComfyUI for a whole stage run over several episodes, started only when the first item needs it:
    `with LazyComfy(log) as lazy: ... with lazy.use() as comfy: comfy.run(graph)`."""

    def __init__(self, log_path):
        self.log_path = log_path
        self.server = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.server is not None:
            self.server.stop()

    def use(self):
        if self.server is None:
            server = ComfyServer(self.log_path)
            server.start()
            self.server = server
        return contextlib.nullcontext(self.server)


class ComfyServer:
    """Owns one ComfyUI process: `with ComfyServer(log_path) as comfy: comfy.run(graph)`."""

    def __init__(self, log_path):
        self.log_path = Path(log_path)
        self.proc = None
        self.log_file = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    def start(self):
        if self._up():
            raise RuntimeError("something already answers on port %d; not starting a second server" % PORT)
        memory_gate()
        reserve = pipeline_config()["comfy"]["reserve_vram_gb"]
        args = [PYTHON, "main.py", "--listen", "127.0.0.1", "--port", PORT, "--disable-auto-launch",
                "--base-directory", DATA, "--extra-model-paths-config", CONFIG / "extra_model_paths.yaml",
                "--disable-pinned-memory", "--reserve-vram", reserve, "--cache-ram", 3,
                "--offline", "--log-stdout", "--disable-product-tips"]
        DATA.mkdir(exist_ok=True)
        self.log_file = open(self.log_path, "ab")
        self.proc = subprocess.Popen([str(a) for a in args], cwd=COMFY, stdout=self.log_file,
                                     stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        t0 = time.time()
        try:
            tie_to_parent(self.proc)
            while not self._up():
                if self.proc.poll() is not None:
                    raise ServerDied("ComfyUI exited during start (code %s); see %s" % (self.proc.returncode, self.log_path))
                if time.time() - t0 > 300:
                    raise ServerDied("ComfyUI did not answer within 300 s; see %s" % self.log_path)
                time.sleep(1.0)
        except BaseException:
            self.stop()
            raise
        log("ComfyUI up in %.0f s (pid %d)" % (time.time() - t0, self.proc.pid))

    def stop(self):
        if self.proc and self.proc.poll() is None:
            kill_tree(self.proc.pid)
            self.proc.wait(timeout=30)
        if self.log_file:
            self.log_file.close()
        self.proc = self.log_file = None

    def restart(self):
        self.stop()
        time.sleep(3)
        self.start()

    def _up(self):
        try:
            self.get("/system_stats", timeout=3)
            return True
        except (urllib.error.URLError, OSError):
            return False

    def get(self, path, timeout=30):
        with urllib.request.urlopen(HOST + path, timeout=timeout) as r:
            return json.load(r)

    def post(self, path, body, timeout=60):
        req = urllib.request.Request(HOST + path, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}

    def put_input(self, src, name):
        """Make a file visible to LoadImage under `name`."""
        dest = DATA / "input" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        return name

    def run(self, graph, timeout=3600):
        """Queue one graph and wait. Returns {node id: [output file paths]}."""
        try:
            queued = self.post("/prompt", {"prompt": graph, "client_id": uuid.uuid4().hex})
        except urllib.error.HTTPError as exc:
            raise PromptFailed("rejected: %s" % exc.read().decode("utf-8", "replace")[:1500])
        except (urllib.error.URLError, OSError) as exc:
            raise ServerDied("cannot queue: %s" % exc)
        pid = queued["prompt_id"]
        t0 = time.time()
        while True:
            if self.proc.poll() is not None:
                raise ServerDied("ComfyUI exited (code %s) while running a prompt" % self.proc.returncode)
            try:
                entry = self.get("/history/" + pid).get(pid)
            except (urllib.error.URLError, OSError):
                entry = None
            if entry:
                status = entry.get("status", {})
                if status.get("status_str") != "success":
                    errors = [m[1] for m in status.get("messages", []) if m[0] == "execution_error"]
                    detail = errors[0] if errors else status
                    raise PromptFailed("%s in %s: %s" % (detail.get("exception_type", "error"), detail.get("node_type", "?"),
                                                         str(detail.get("exception_message", detail))[:800]))
                files = {}
                for node, out in entry.get("outputs", {}).items():
                    for key in ("images", "audio"):
                        for item in out.get(key, []):
                            files.setdefault(node, []).append(DATA / item["type"] / item["subfolder"] / item["filename"])
                return files
            if time.time() - t0 > timeout:
                self.post("/interrupt", {})
                raise PromptFailed("timeout after %d s" % timeout)
            time.sleep(0.5)

    def run_resilient(self, graph, restarts=2, **kw):
        """run(), restarting the server and queueing again if it crashes."""
        for left in range(restarts, -1, -1):
            try:
                return self.run(graph, **kw)
            except ServerDied as exc:
                if not left:
                    raise
                log("ComfyUI died (%s); restarting, %d restart(s) left" % (exc, left))
                self.restart()
