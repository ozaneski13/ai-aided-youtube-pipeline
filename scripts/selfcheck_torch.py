"""Check that this venv's torch is the CUDA build we installed and that it runs on the RTX 5080.

Usage: python selfcheck_torch.py <expected CUDA major version>
"""
import sys

import torch

want_major = sys.argv[1]
cuda = torch.version.cuda or ""
problems = []
if not cuda.startswith(want_major + "."):
    problems.append("CUDA build is %r, expected %s.x (was torch replaced by another wheel?)" % (cuda, want_major))
if not torch.cuda.is_available():
    problems.append("torch.cuda.is_available() is False")
else:
    cap = torch.cuda.get_device_capability(0)
    if cap != (12, 0):
        problems.append("device capability %s, expected (12, 0)" % (cap,))
    x = torch.randn(2048, 2048, device="cuda", dtype=torch.float16)
    y = (x @ x).float().abs().mean().item()
    if not y == y:
        problems.append("GPU matmul returned NaN")
    free, total = torch.cuda.mem_get_info()
    print("torch %s | cuda %s | %s | free %.1f / %.1f GiB"
          % (torch.__version__, cuda, torch.cuda.get_device_name(0), free / 2 ** 30, total / 2 ** 30))
for p in problems:
    print("PROBLEM: " + p)
sys.exit(1 if problems else 0)
