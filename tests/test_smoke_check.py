"""The smoke check for runs outside the Claude app: an environment without torch (the download venv) is not a failure.
Run with .venv-comfy."""
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import smoke_check  # noqa: E402

TMP = Path(__file__).resolve().parents[1] / ".cache" / "test_tmp" / "smoke"


class NoTorch(unittest.TestCase):
    def test_missing_torch_is_skipped_not_failed(self):
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"torch": None}), mock.patch.object(sys, "argv", ["smoke_check.py", "test"]), \
                mock.patch.object(smoke_check, "ROOT", TMP), redirect_stdout(out):
            smoke_check.main()
        rows = [r for r in out.getvalue().splitlines() if " torch" in r]
        self.assertEqual(len(rows), 1, out.getvalue())
        self.assertTrue(rows[0].startswith("skip"), rows[0])


if __name__ == "__main__":
    unittest.main()
