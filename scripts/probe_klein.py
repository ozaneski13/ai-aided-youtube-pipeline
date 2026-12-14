"""Measurement: how long one still takes at different sizes and weight types, with its reference images.
Each variant runs twice; the second run is the steady-state number. Run with .venv-comfy.

Usage: python scripts/probe_klein.py <series> <episode id> <shot id> <WxH:weight_dtype> [more variants...]
Example: python scripts/probe_klein.py <series> s01e01 b13a 704x1280:fp8_e4m3fn 1088x1920:fp8_e4m3fn 1088x1920:default
Writes runs/<series>/<ep>/probe/<shot>_<variant>.png and klein.json
"""
import shutil
import sys
import threading
import time

import graphs
from comfy_client import ComfyServer, pipeline_config
from common import gpu_memory_mib, load_episode, log, read_json, run_dir, series_dir, setup_env, write_json
from stage_images import shot_prompt


class PeakVram(threading.Thread):
    """Highest VRAM use of the whole card while the block runs."""

    def __init__(self):
        super().__init__(daemon=True)
        self.peak, self._stop_flag = 0, threading.Event()

    def run(self):
        while not self._stop_flag.is_set():
            self.peak = max(self.peak, gpu_memory_mib()[0])
            time.sleep(0.25)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self._stop_flag.set()
        self.join()


def main(series, ep_id, shot_id, variants):
    setup_env()
    ep = load_episode(series, ep_id)
    key = ep["key"]
    cfg = pipeline_config()["klein"]
    beat, shot = next((b, s) for b in ep["beats"] for s in b["shots"] if s["id"] == shot_id)
    prompt, ref_ids = shot_prompt(ep, beat, shot)
    refs_dir, out_dir = series_dir(series, "refs"), run_dir(key, "probe")
    rows = read_json(out_dir / "klein.json", [])
    with ComfyServer(run_dir(key, "logs") / "comfy_probe.log") as comfy:
        names = [comfy.put_input(refs_dir / (r + ".png"), "%s_%s.png" % (series, r)) for r in ref_ids]
        for variant in variants:
            size, dtype = variant.split(":")
            w, h = (int(x) for x in size.split("x"))
            vcfg = dict(cfg, width=w, height=h, weight_dtype=dtype)
            seconds = []
            with PeakVram() as vram:
                for run in (1, 2):
                    t0 = time.time()
                    # a new seed each run: with the same seed ComfyUI answers from its cache and measures nothing
                    files = comfy.run(graphs.klein(vcfg, prompt, 1234 + run, "%s/probe_%s_%s_%d_%d" % (key, size, dtype, run, int(t0)), names))["save"]
                    seconds.append(round(time.time() - t0, 2))
            shutil.copyfile(files[0], out_dir / ("%s_%s_%s.png" % (shot_id, size, dtype)))
            rows.append(dict(shot=shot_id, size=size, weight_dtype=dtype, references=len(names), first=seconds[0],
                             second=seconds[1], peak_vram_mib=vram.peak))
            log("%s %s, %d reference(s): first %.1f s, second %.1f s, peak VRAM %d MiB" % (size, dtype, len(names), seconds[0], seconds[1], vram.peak))
            write_json(out_dir / "klein.json", rows)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]))
