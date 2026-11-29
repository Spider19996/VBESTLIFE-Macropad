"""Entries that were created while the start scripts were still in tools/ get the new paths."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from vbmacropad import paths  # noqa: E402
from vbmacropad.desktop import migrate  # noqa: E402


class OldPaths(unittest.TestCase):
    def test_only_this_installation_is_rewritten(self):
        with tempfile.TemporaryDirectory() as d:
            file = os.path.join(d, "x.desktop")
            own = f'Exec=python3 -B "{paths.ROOT}/tools/macropad_kde.py" run up mic\n'
            other = 'Exec=python3 "/somewhere/else/tools/macropad_kde.py"\n'
            with open(file, "w") as f:
                f.write(own + other)
            self.assertEqual(migrate.old_paths([file, os.path.join(d, "missing")]), [file])
            with open(file) as f:
                self.assertEqual(f.read(), own.replace("/tools/", "/bin/") + other)
            self.assertEqual(migrate.old_paths([file]), [])


if __name__ == "__main__":
    unittest.main()
