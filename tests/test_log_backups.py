"""Offline tests for log filtering and backup cleanup."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad import log as macropad_log  # noqa: E402
from vbmacropad.services import backups as bk
from vbmacropad.storage import folders


class LogAndBackups(unittest.TestCase):
    def test_only_problems_keeps_tracebacks(self):
        text = ("2026-01-01 10:00:00 INFO     fine\n2026-01-01 10:00:01 ERROR    broken\n"
                "Traceback (most recent call last):\n  File x\n2026-01-01 10:00:02 INFO     fine again")
        self.assertEqual(macropad_log.only_problems(text).splitlines(),
                         ["2026-01-01 10:00:01 ERROR    broken", "Traceback (most recent call last):", "  File x"])

    def test_prune_keeps_original_and_newest(self):
        with tempfile.TemporaryDirectory() as d:
            old, folders.backup_dir = folders.backup_dir, lambda: d
            try:
                names = ["original-1.json", "manual-1.json"] + [f"auto-{i}.json" for i in range(6)]
                for i, n in enumerate(names):
                    open(os.path.join(d, n), "w").close()
                    os.utime(os.path.join(d, n), (1000 + i, 1000 + i))
                bk.prune_backups(2)
            finally:
                folders.backup_dir = old
            self.assertEqual(sorted(os.listdir(d)), ["auto-4.json", "auto-5.json", "manual-1.json", "original-1.json"])


if __name__ == "__main__":
    unittest.main()
