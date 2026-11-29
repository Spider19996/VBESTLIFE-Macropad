"""Offline tests for the list of system changes."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad.desktop import system  # noqa: E402


class SystemChanges(unittest.TestCase):
    def test_only_our_shortcuts_are_listed(self):
        with tempfile.TemporaryDirectory() as d:
            rc, entry = os.path.join(d, "rc"), os.path.join(d, "e.desktop")
            with open(rc, "w") as f:
                f.write("[kwin]\nsecret=Meta+Q\n\n[services][vbestlife-macropad-audio.desktop]\nkey-d=Meta+Ctrl+Alt+D\n\n"
                        "[services][other.desktop]\n_launch=Meta+X\n")
            with open(entry, "w") as f:
                f.write("[Desktop Entry]\nName=Makropad\n\n[Desktop Action key-d]\nName=Louder\nExec=cmd x\n")
            self.assertEqual(system.kde_shortcuts(rc, entry), [("Meta+Ctrl+Alt+D", "Louder", "cmd x")])

    def test_start_targets_are_shown_in_plain_text(self):
        self.assertEqual(system.readable('python3 -B "x.py" start url aHR0cHM6Ly9leGFtcGxlLm9yZw'),
                         'python3 -B "x.py" start url → https://example.org')
        self.assertEqual(system.readable("pactl x"), "pactl x")

    def test_uninstaller_covers_what_the_list_promises(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "install.sh")) as f:
            script = f.read().split('if [ "$1" = "--uninstall" ]')[1].split("exit 0")[0]
        for needle in ("$ICON", "$DESKTOP", "$RULE", "autostart/vbestlife-macropad.desktop", "macropad_kde.py remove"):
            self.assertIn(needle, script)


if __name__ == "__main__":
    unittest.main()
