"""Offline tests for named profiles and keys with several actions."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad import core as c  # noqa: E402
from vbmacropad.core.setup import Setup  # noqa: E402
from vbmacropad.services import backups as bk  # noqa: E402
from vbmacropad.desktop import kde  # noqa: E402
from vbmacropad.services import profiles  # noqa: E402
from vbmacropad.storage import folders

STEPS = [("url", "example.org", ""), ("wait", "1,5", ""), ("command", "echo hi", "")]


class Isolated(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = kde.TABLE, kde.LOCKS, kde.key_owner, folders.data_dir
        kde.TABLE = os.path.join(self.tmp.name, "t.json")
        kde.LOCKS = os.path.join(self.tmp.name, "locks.json")
        kde.key_owner = lambda letter: ""
        folders.data_dir = lambda: self.tmp.name

    def tearDown(self):
        kde.TABLE, kde.LOCKS, kde.key_owner, folders.data_dir = self.old
        self.tmp.cleanup()


class Multi(Isolated):
    def value(self):
        return kde.pack_steps(kde.normalize_step(*s) for s in STEPS)

    def test_steps_are_tidied_and_listed_in_full(self):
        steps = kde.steps_of(self.value())
        self.assertEqual([s[:2] for s in steps],
                         [("url", "https://example.org"), ("wait", "1.5"), ("command", "echo hi")])
        letter = kde.letter_for_launch("multi", self.value(), "Start")
        lines = kde.details(kde.load()[letter])
        self.assertEqual(len(lines), 3)
        self.assertIn("echo hi", lines[2])

    def test_invalid_steps_are_rejected(self):
        for bad in ("", "[]", '[["multi","x"]]', kde.pack_steps([("wait", "1", "")] * (kde.MAX_STEPS + 1))):
            with self.assertRaises(ValueError):
                kde.normalize_value("multi", bad)
        for bad in (("wait", "0"), ("wait", "99"), ("wait", "x"), ("url", "javascript:alert(1)"),
                    ("command", "a\nb")):
            with self.assertRaises(ValueError):
                kde.normalize_step(*bad)

    def test_one_failing_action_does_not_stop_the_others(self):
        ran, old = [], (kde._run, kde.STEP_GAP, kde.time.sleep)

        def run(*args):
            ran.append(args[-1])
            if len(ran) == 1:
                raise OSError("broken")
        kde._run, kde.time.sleep = run, lambda seconds: None
        try:
            encoded = kde.base64.urlsafe_b64encode(self.value().encode()).decode().rstrip("=")
            with self.assertRaises(SystemExit):
                kde.run_start("multi", encoded)
        finally:
            kde._run, kde.STEP_GAP, kde.time.sleep = old
        self.assertEqual(len(ran), 2)


class Profiles(Isolated):
    def setup_data(self):
        cfg = {layer: c.factory_layer() for layer in c.LAYERS}
        letter = kde.letter_for_launch("command", "echo hi")
        cfg[2][3] = kde.action_for(letter)
        lights = {layer: (1, [(layer, 2, 3)] * 16) for layer in c.LAYERS}
        return cfg, lights, letter

    def whole(self):
        cfg, lights, letter = self.setup_data()
        button = {n: c.parse_action("layer:next") for n in c.LAYERS}
        button[2] = kde.action_for(letter)
        return Setup(keys=cfg, lights=lights, button=button, settings={15: 5}, mask=3, names={2: "Games"}), letter

    def current(self):
        """What a freshly read macropad looks like."""
        return Setup(button={n: c.Action() for n in c.LAYERS}, settings={15: 0}, mask=7)

    def test_round_trip_keeps_everything_a_profile_contains(self):
        setup, _ = self.whole()
        profiles.save("Work", setup)
        os.remove(kde.TABLE)                                    # e.g. a new installation
        loaded = profiles.load("Work", self.current())
        self.assertFalse(c.diff(setup.keys, loaded.keys))
        self.assertEqual(loaded.lights, setup.lights)
        self.assertEqual(loaded.names, {2: "Games"})
        self.assertEqual(loaded.button[1].to_text(), "layer:next")
        self.assertEqual((loaded.settings, loaded.mask), ({15: 0}, 7))      # device preferences stay
        letter = kde.letter_of(loaded.button[2])
        self.assertEqual(kde.load()[letter]["value"], "echo hi")
        self.assertIn(letter, {kde.letter_of(a) for a in profiles.all_actions()})

    def test_backup_also_restores_settings_and_layers(self):
        setup, _ = self.whole()
        file = os.path.join(self.tmp.name, "b.json")
        bk.save_backup(file, bk.backup_data(bk.raw_of(setup.keys), setup=setup))
        loaded = bk.load_into(file, self.current())
        self.assertEqual((loaded.settings, loaded.mask, loaded.names), ({15: 5}, 3, {2: "Games"}))

    def test_old_backups_leave_the_new_parts_alone(self):
        setup, _ = self.whole()
        file = os.path.join(self.tmp.name, "old.json")
        bk.save_backup(file, bk.backup_data(bk.raw_of(setup.keys), lights=setup.lights))
        base = self.current()
        base.names = {1: "Mine"}
        loaded = bk.load_into(file, base)
        self.assertEqual((loaded.button, loaded.settings, loaded.mask, loaded.names),
                         (base.button, base.settings, base.mask, base.names))

    def test_rename_delete_and_names(self):
        setup, _ = self.whole()
        profiles.save("b", setup)
        profiles.save("A", setup)
        self.assertEqual(profiles.names(), ["A", "b"])
        with self.assertRaises(ValueError):
            profiles.rename("b", "A")
        profiles.rename("b", "c")
        profiles.delete("A")
        self.assertEqual(profiles.names(), ["c"])
        for bad in ("", "  ", "../x", ".hidden", "a/b"):
            with self.assertRaises(ValueError):
                profiles.clean_name(bad)

    def test_new_key_combinations_reach_stored_profiles(self):
        setup, letter = self.whole()
        profiles.save("Work", setup)
        mapping = kde.move_functions([letter], {letter})
        profiles.remap(mapping)
        self.assertEqual(kde.letter_of(profiles.peek("Work")[2][3]), mapping[letter])
        loaded = profiles.load("Work", self.current())
        self.assertEqual(kde.letter_of(loaded.button[2]), mapping[letter])
        self.assertEqual(loaded.names, {2: "Games"})


if __name__ == "__main__":
    unittest.main()
