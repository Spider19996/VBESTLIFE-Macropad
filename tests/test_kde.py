"""Offline tests for the KDE audio entry (KDE and the audio system are not touched)."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad import core as c  # noqa: E402
from vbmacropad.desktop import kde  # noqa: E402
from vbmacropad.desktop import blackscreen_common as blackscreen  # noqa: E402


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

    def test_black_screen_needs_no_input_and_starts_its_own_script(self):
        self.assertEqual(kde.normalize_value("blackscreen", ""), blackscreen.TOGGLE)
        letter = kde.letter_for_launch("blackscreen", "")
        entry = kde.load()[letter]
        self.assertTrue(kde.valid_entry(entry))
        self.assertEqual(entry["label"], "Black screen")
        self.assertEqual(kde.details(entry), ["Black screen on/off", "Monitor: Monitor with the mouse",
                                              "Hide pointer after 2 s"])
        command = kde.start_command("blackscreen", blackscreen.TOGGLE)
        self.assertEqual(command[-5:], ["python3", "-B", kde.paths.BLACKSCREEN_SCRIPT, "-d", "2"])
        self.assertTrue(os.path.exists(kde.paths.BLACKSCREEN_SCRIPT))
        self.assertNotIn("blackscreen", dict(kde.STEP_KINDS))
        value = kde.normalize_value("blackscreen", "toggle;monitor=Odyssey G93SC;delay=5")
        self.assertEqual(value, "toggle;monitor=Odyssey G93SC;delay=5")
        self.assertEqual(kde.start_command("blackscreen", value)[-4:], ["-d", "5", "-m", "Odyssey G93SC"])
        self.assertEqual(kde.start_command("blackscreen", "toggle;monitor=all")[-2:], ["2", "-a"])
        self.assertEqual(blackscreen.value("", 2.0), blackscreen.TOGGLE)
        self.assertRaises(ValueError, kde.normalize_value, "blackscreen", "toggle;delay=99")
        value = kde.normalize_value("blackscreen", "toggle;monitor=all;on=FF0000;off=00ff00")
        self.assertEqual(blackscreen.parse(value), ("all", 2.0, ((255, 0, 0), (0, 255, 0))))
        self.assertRaises(ValueError, kde.normalize_value, "blackscreen", "toggle;on=red")
        only_on = kde.normalize_value("blackscreen", "toggle;on=ff0000")
        self.assertEqual(blackscreen.parse(only_on)[2], ((255, 0, 0), None))
        self.assertEqual(blackscreen.value("", 2.0, (None, (0, 0, 255))), "toggle;off=0000ff")

    def test_black_screen_key_shows_its_state(self):
        try:
            from vbmacropad.gui.dialogs import live
        except ImportError:
            self.skipTest("no PyQt6")
        letter = kde.letter_for_launch("blackscreen", "toggle;monitor=Odyssey;on=ff0000;off=00ff00")
        actions = [c.Action()] * 3 + [kde.action_for(letter)]
        old_folder = blackscreen.folder
        blackscreen.folder = lambda: self.tmp.name
        try:
            self.assertEqual(live.black_colors(actions, kde.load()), {4: (0, 255, 0)})
            held = blackscreen.take(blackscreen.lock_path("x"), "Samsung Odyssey G93SC")
            with open(blackscreen.lock_path("x"), "a+"):
                pass
            # the holder is this process: another open file description still sees the lock
            self.assertEqual(blackscreen.open_monitors(), ["Samsung Odyssey G93SC"])
            self.assertEqual(live.black_colors(actions, kde.load()), {4: (255, 0, 0)})
            held.close()
            self.assertEqual(live.black_colors(actions, kde.load()), {4: (0, 255, 0)})
            only_on = kde.letter_for_launch("blackscreen", "toggle;monitor=Odyssey;on=ff0000")
            self.assertEqual(live.black_colors([kde.action_for(only_on)], kde.load()), {})   # off: normal light
        finally:
            blackscreen.folder = old_folder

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

    def test_snapping_goes_to_multiples_of_the_step(self):
        for current, op, step, expected in ((43, "up", 5, 45), (43, "down", 5, 40), (45, "up", 5, 50),
                                            (45, "down", 5, 40), (99, "up", 3, 100), (100, "down", 3, 99),
                                            (2, "down", 5, 0), (0, "down", 5, 0), (120, "up", 5, 100)):
            self.assertEqual(kde.snapped(current, op, step), expected, (current, op, step))

    def test_snapping_function_of_its_own(self):
        a = kde.letter_for(kde.DEFAULT_SINK, "up", "", step=5, snap=True)
        self.assertNotEqual(a, kde.letter_for(kde.DEFAULT_SINK, "up", "", step=5))
        self.assertIn('run up @DEFAULT_SINK@ 5 snap\n', kde.desktop_file(kde.load()))

    def test_every_exec_line_is_understood(self):
        """What KDE calls has to get through main(), with and without step and snapping."""
        for target, pair in ((kde.MIC, None), ("sur", None), (kde.OTHER, ["mon", "sur"])):
            for step, snap in ((None, False), (5, False), (None, True), (5, True)):
                line = kde.exec_line({"target": target, "op": "up", "pair": pair, "step": step, "snap": snap})
                argv = [x.strip('"') for x in line.replace("%%", "%").split()[2:]]
                seen, old = [], (kde.apply_op, kde._run, kde.sys.argv, kde.macropad_log.setup)
                kde.apply_op = lambda *a: seen.append(a)
                kde._run, kde.macropad_log.setup, kde.sys.argv = lambda *a: "mon\n", lambda *a: None, argv
                try:
                    kde.main()
                finally:
                    kde.apply_op, kde._run, kde.sys.argv, kde.macropad_log.setup = old
                self.assertEqual(seen[0][2:], (step, snap), line)

    def test_no_second_overlay_on_the_active_output(self):
        for default, changes, shown in (("sur", True, 0), ("sur", False, 1), ("mon", True, 1)):
            volume, overlays, old = [45], [], (kde._run, kde.show_overlay)

            def fake(*args):
                if args[1] == "get-default-sink":
                    return default + "\n"
                if args[1] == "set-sink-volume" and changes:
                    volume[0] = 50
                return f"Volume: front-left: 1 / {volume[0]}% / 0 dB"
            kde._run, kde.show_overlay = fake, lambda *a: overlays.append(a)
            try:
                kde.apply_op("up", "sur", 5)
            finally:
                kde._run, kde.show_overlay = old
            self.assertEqual(len(overlays), shown, (default, changes))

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
