"""F1: a ComfyUI child must not outlive the stage that started it. Run with .venv-comfy (psutil)."""
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import psutil  # noqa: E402

import comfy_client  # noqa: E402
import common  # noqa: E402

# The real interpreter, not the venv redirector: Popen.kill() must hit the process that holds the job.
PY = getattr(sys, "_base_executable", sys.executable)
TMP = common.ROOT / ".cache" / "test_tmp" / "tie"
PARENT = """import subprocess, sys, time
sys.path.insert(0, %r)
import common
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], creationflags=common.NO_WINDOW)
if sys.argv[1] == "tie":
    common.tie_to_parent(child)
print(child.pid, flush=True)
time.sleep(120)
""" % str(SCRIPTS)


def gone_within(proc, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if not proc.is_running():
            return True
        time.sleep(0.2)
    return False


class TieToParent(unittest.TestCase):
    def setUp(self):
        self.started = []

    def tearDown(self):
        for p in self.started:
            if p.is_running():
                p.kill()

    def child_of_killed_parent(self, mode):
        parent = subprocess.Popen([PY, "-c", PARENT, mode], stdout=subprocess.PIPE, text=True,
                                  creationflags=common.NO_WINDOW)
        self.started.append(psutil.Process(parent.pid))
        child = psutil.Process(int(parent.stdout.readline()))
        self.started.append(child)
        parent.kill()
        parent.wait(timeout=10)
        parent.stdout.close()
        return child

    def test_untied_child_survives_parent(self):
        child = self.child_of_killed_parent("plain")
        self.assertFalse(gone_within(child, 2), "positive control: an untied child should outlive its parent")

    def test_tied_child_dies_with_parent(self):
        child = self.child_of_killed_parent("tie")
        self.assertTrue(gone_within(child, 5), "tied child still alive 5 s after its parent was killed")


class StartInterrupted(unittest.TestCase):
    def test_interrupt_while_waiting_stops_child(self):
        TMP.mkdir(parents=True, exist_ok=True)
        (TMP / "main.py").write_text("import time\ntime.sleep(120)\n", encoding="utf-8")
        seen = []

        class Server(comfy_client.ComfyServer):
            def _up(self):
                if self.proc is None:
                    return False
                seen.append(self.proc)
                raise KeyboardInterrupt

        try:
            with mock.patch.object(comfy_client, "PYTHON", PY), mock.patch.object(comfy_client, "COMFY", TMP), \
                    mock.patch.object(comfy_client, "memory_gate", lambda: None):
                with self.assertRaises(KeyboardInterrupt):
                    Server(TMP / "comfy.log").start()
            self.assertEqual(len(seen), 1)
            try:
                seen[0].wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            self.assertIsNotNone(seen[0].poll(), "dummy ComfyUI still running after an interrupted start")
        finally:
            for p in seen:
                if p.poll() is None:
                    p.kill()
                    p.wait()
            shutil.rmtree(TMP, ignore_errors=True)


class MemoryGate(unittest.TestCase):
    """common.memory_gate waits for free RAM, commit charge and VRAM before a model load, on a fake clock."""

    def gate(self, vram_free_mib, ram=(20.0, 30.0), **kw):
        """Run the gate with VRAM free per sleep taken from vram_free_mib (an int, a list, or an exception)."""
        clock = [1000.0]
        lines = []

        def gpu():
            if isinstance(vram_free_mib, Exception):
                raise vram_free_mib
            free = vram_free_mib[min(int((clock[0] - 1000) // 15), len(vram_free_mib) - 1)] \
                if isinstance(vram_free_mib, list) else vram_free_mib
            return 16000 - free, free

        def sleep(s):
            clock[0] += s

        with mock.patch.object(common, "memory_free_gb", lambda: ram), mock.patch.object(common, "gpu_memory_mib", gpu), \
                mock.patch.object(common.time, "time", lambda: clock[0]), mock.patch.object(common.time, "sleep", sleep), \
                mock.patch.object(common, "log", lines.append):
            try:
                return common.memory_gate(**kw), clock[0] - 1000, lines
            except RuntimeError as e:
                return e, clock[0] - 1000, lines

    def test_passes_when_everything_is_free(self):
        result, waited, lines = self.gate(14000)
        self.assertNotIsInstance(result, RuntimeError)
        self.assertEqual(waited, 0)
        self.assertEqual(lines, [])

    def test_waits_until_vram_frees_up(self):
        result, waited, lines = self.gate([4000] * 20 + [12000])
        self.assertNotIsInstance(result, RuntimeError)
        self.assertEqual(waited, 300)
        waiting = [s for s in lines if "waiting" in s]
        self.assertTrue(waiting and all("VRAM" in s for s in waiting), lines)
        self.assertLessEqual(len(waiting), 5, "the waiting line is logged at most once a minute")

    def test_gives_up_naming_vram(self):
        result, waited, lines = self.gate(4000, wait_s=600)
        self.assertIsInstance(result, RuntimeError)
        self.assertTrue(str(result).startswith("memory gate:"), result)
        self.assertIn("VRAM", str(result))
        self.assertGreater(waited, 600)
        self.assertLess(waited, 700)

    def test_default_waits_half_an_hour(self):
        result, waited, _ = self.gate(4000)
        self.assertIsInstance(result, RuntimeError)
        self.assertGreater(waited, 1800)

    def test_lower_vram_need(self):
        result, waited, _ = self.gate(8000, min_vram_gb=7.0)
        self.assertNotIsInstance(result, RuntimeError)
        self.assertEqual(waited, 0)

    def test_unreadable_nvidia_smi_skips_vram(self):
        for err in (FileNotFoundError("nvidia-smi"), IndexError("list index out of range")):
            result, waited, lines = self.gate(err)
            self.assertNotIsInstance(result, RuntimeError, err)
            self.assertEqual(waited, 0)
            self.assertEqual(len(lines), 1, lines)

    def test_ram_still_gates_without_nvidia_smi(self):
        result, _, _ = self.gate(FileNotFoundError("nvidia-smi"), ram=(1.0, 30.0), wait_s=60)
        self.assertIsInstance(result, RuntimeError)
        self.assertTrue(str(result).startswith("memory gate:"), result)


if __name__ == "__main__":
    unittest.main()
