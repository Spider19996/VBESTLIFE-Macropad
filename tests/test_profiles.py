"""Offline tests for named profiles and keys with several actions."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
os.environ["MACROPAD_LANG"] = "en"

import macropad_core as c  # noqa: E402
import macropad_kde as kde  # noqa: E402
import macropad_profiles as profiles  # noqa: E402

STEPS = [("url", "example.org", ""), ("wait", "1,5", ""), ("command", "echo hi", "")]


class Isolated(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = kde.TABLE, kde.LOCKS, kde.key_owner, c.data_dir
        kde.TABLE = os.path.join(self.tmp.name, "t.json")
        kde.LOCKS = os.path.join(self.tmp.name, "locks.json")
        kde.key_owner = lambda letter: ""
        c.data_dir = lambda: self.tmp.name

    def tearDown(self):
        kde.TABLE, kde.LOCKS, kde.key_owner, c.data_dir = self.old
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

    def test_round_trip_with_lighting_and_function(self):
        cfg, lights, letter = self.setup_data()
        profiles.save("Work", cfg, lights)
        os.remove(kde.TABLE)                                    # e.g. a new installation
        loaded, loaded_lights = profiles.load("Work")
        self.assertFalse(c.diff(cfg, loaded))
        self.assertEqual({k: (m, [tuple(x) for x in v]) for k, (m, v) in loaded_lights.items()}, lights)
        letter = kde.letter_of(loaded[2][3])
        self.assertEqual(kde.load()[letter]["value"], "echo hi")
        self.assertIn(letter, {kde.letter_of(a) for a in profiles.all_actions()})

    def test_rename_delete_and_names(self):
        cfg, lights, _ = self.setup_data()
        profiles.save("b", cfg, lights)
        profiles.save("A", cfg, lights)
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
        cfg, lights, letter = self.setup_data()
        profiles.save("Work", cfg, lights)
        mapping = kde.move_functions([letter], {letter})
        profiles.remap(mapping)
        self.assertEqual(kde.letter_of(profiles.peek("Work")[2][3]), mapping[letter])


if __name__ == "__main__":
    unittest.main()
