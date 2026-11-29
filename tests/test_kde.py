"""Offline tests for the KDE audio entry (KDE and the audio system are not touched)."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad import core as c  # noqa: E402
from vbmacropad.desktop import kde  # noqa: E402


class Kde(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = kde.TABLE, kde.APPS, kde.key_owner
        kde.TABLE, kde.APPS = os.path.join(self.tmp.name, "t.json"), self.tmp.name
        self.old_locks, kde.LOCKS = kde.LOCKS, os.path.join(self.tmp.name, "locks.json")
        kde.key_owner = lambda letter: "kwin" if letter == "a" else ""

    def tearDown(self):
        kde.TABLE, kde.APPS, kde.key_owner = self.old
        kde.LOCKS = self.old_locks
        self.tmp.cleanup()

    def test_used_shortcuts_are_skipped_and_functions_reused(self):
        first = kde.letter_for("sink.a", "up", "Monitor")
        self.assertEqual(first, "b")                                    # "a" belongs to someone else
        self.assertEqual(kde.letter_for("sink.a", "up", "Monitor"), first)

    def test_action_survives_the_device_format(self):
        for letter in kde.LETTERS:
            back = c.decode(c.encode(1, 1, kde.action_for(letter)))
            self.assertEqual(kde.letter_of(back), letter)
        self.assertIsNone(kde.letter_of(c.parse_action("keys:ctrl+c")))

    def test_desktop_file(self):
        table = {"b": {"target": "sink.a", "op": "up", "label": "Monitor"},
                 "c": {"target": "mic", "op": "mute", "label": "Mic"}}
        text = kde.desktop_file(table)
        self.assertIn("Actions=key-b;key-c;", text)
        self.assertIn('macropad_kde.py" run up sink.a\n', text)
        self.assertIn('macropad_kde.py" run mute mic\n', text)
        self.assertEqual(text.count("[Desktop Entry]"), 1)
        self.assertNotIn("CommandShortcut", text)                # would hide the action names
        self.assertNotIn("Exec=true", text)

    def test_other_output_follows_the_active_one(self):
        self.assertEqual(kde.other_of("mon", "mon", "sur"), "sur")
        self.assertEqual(kde.other_of("sur", "mon", "sur"), "mon")
        self.assertEqual(kde.other_of("headset", "mon", "sur"), "mon")

    def test_other_output_entry(self):
        a = kde.letter_for(kde.OTHER, "up", "x", pair=["mon", "sur"])
        self.assertEqual(kde.letter_for(kde.OTHER, "up", "x", pair=["mon", "hp"]), a)     # same function
        self.assertEqual(kde.load()[a]["pair"], ["mon", "hp"])
        self.assertIn(f'macropad_kde.py" other up mon hp\n', kde.desktop_file(kde.load()))
        for bad in (["mon", "mon"], ["mon", "a b"], None):
            with self.assertRaises(ValueError):
                kde.letter_for(kde.OTHER, "down", "x", pair=bad)

    def test_run_other_picks_the_inactive_output(self):
        calls, old = [], kde._run
        kde._run = lambda *a: calls.append(a) or "sur\n"
        try:
            kde.run_other("down", "mon", "sur")
        finally:
            kde._run = old
        self.assertIn(("pactl", "set-sink-volume", "mon", "-5%"), calls)

    def test_overlay_shows_the_changed_device(self):
        calls, old = [], kde._run

        def fake(*args):
            calls.append(args)
            if args[1].endswith("-mute"):
                return "Mute: no\n"
            if args[1].startswith("get-sink-volume"):
                return "Volume: front-left: 29491 /  45% / -20 dB,   front-right: 29491 /  45%"
            if args[1:3] == ("list", "sinks"):
                return "\tName: sur\n\tDescription: Surround\n"
            return ""
        kde._run = fake
        try:
            kde.run_one("up", "sur")
        finally:
            kde._run = old
        self.assertIn(("pactl", "set-sink-volume", "sur", "50%"), calls)
        self.assertEqual(calls[-1][-5:], ("mediaPlayerVolumeChanged", "iss", "45", "Surround", "audio-volume-medium"))

    def test_louder_never_exceeds_100_percent(self):
        for now, expected in ((40, "45%"), (97, "100%"), (100, "100%"), (200, "100%")):
            calls, old = [], kde._run

            def fake(*args):
                calls.append(args)
                return f"Volume: front-left: 1 / {now}% / 0 dB" if args[1].startswith("get-sink-volume") else ""
            kde._run = fake
            try:
                kde.apply_op("up", "sur")
            finally:
                kde._run = old
            self.assertIn(("pactl", "set-sink-volume", "sur", expected), calls, now)

    def test_functions_travel_with_files(self):
        letter = kde.letter_for("sink.a", "up", "Monitor")
        action = kde.action_for(letter)
        exported = kde.export_functions([action])
        self.assertEqual(list(exported), [letter])
        os.remove(kde.TABLE)                                            # a new PC
        other = kde.letter_for("sink.z", "mute", "Z")                   # that already uses this letter
        self.assertEqual(other, letter)
        copy = kde.action_for(letter)
        kde.adopt_functions(exported, [copy])
        new = kde.letter_of(copy)
        self.assertNotEqual(new, letter)
        self.assertEqual(kde.load()[new]["target"], "sink.a")
        again = kde.action_for(letter)
        kde.adopt_functions(exported, [again])                          # importing twice adds nothing
        self.assertEqual(kde.letter_of(again), new)
        self.assertEqual(len(kde.load()), 2)

    def test_launch_values(self):
        a = kde.letter_for_launch("url", "www.example.org")
        self.assertEqual(kde.load()[a]["value"], "https://www.example.org")
        self.assertEqual(kde.letter_for_launch("url", "https://www.example.org"), a)
        for kind, bad in (("url", "javascript:alert(1)"), ("folder", "/does/not/exist"), ("command", "a\nb"), ("command", " ")):
            with self.assertRaises(ValueError, msg=bad):
                kde.letter_for_launch(kind, bad)

    def test_command_cannot_break_the_desktop_file(self):
        nasty = 'echo "%f" ; $(id) [Desktop Action x] \\'
        kde.letter_for_launch("command", nasty)
        text = kde.desktop_file(kde.load())
        line = [l for l in text.splitlines() if l.startswith("Exec=") and " start command " in l][0]
        self.assertRegex(line, r'^Exec=python3 -B "[^"]+" start command [A-Za-z0-9_-]+$')
        calls, old = [], kde._run
        kde._run = lambda *a: calls.append(a) or ""
        try:
            kde.run_start("command", line.split()[-1])
        finally:
            kde._run = old
        self.assertEqual(calls[0][-3:], ("sh", "-c", nasty))

    def test_locked_letters_are_never_used(self):
        kde.set_locked({"b", "c"})
        self.assertEqual(kde.letter_for("sink.a", "up", "M"), "d")          # a: other program, b c: locked

    def test_later_conflicts_move_the_function(self):
        first = kde.letter_for("sink.a", "up", "M")
        second = kde.letter_for_launch("url", "example.org")
        action = kde.action_for(first)
        self.assertEqual(kde.conflicts([first, second]), {})
        kde.key_owner = lambda x: "discord" if x in ("a", first) else ""     # taken afterwards
        kde.set_locked({second})
        bad = kde.conflicts([first, second])
        self.assertEqual(bad, {first: "discord", second: None})
        mapping = kde.move_functions(bad, {first, second})
        self.assertEqual(set(mapping), {first, second})
        self.assertFalse(set(mapping.values()) & {"a", first, second})
        kde.remap([action], mapping)
        self.assertEqual(kde.letter_of(action), mapping[first])
        self.assertEqual(kde.load()[mapping[first]]["target"], "sink.a")
        self.assertNotIn(first, kde.load())

    def test_nothing_changes_without_a_free_letter(self):
        first = kde.letter_for("sink.a", "up", "M")
        kde.set_locked(set(kde.LETTERS))
        before = kde.load()
        with self.assertRaises(ValueError):
            kde.move_functions([first], {first})
        self.assertEqual(kde.load(), before)

    def test_unsafe_device_names_are_refused(self):
        for bad in ("x; rm -rf ~", "a b", "$(id)", "a\nExec=evil"):
            with self.assertRaises(ValueError):
                kde.letter_for(bad, "up", "x")


if __name__ == "__main__":
    unittest.main()
