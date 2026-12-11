"""The extra memory: packing, long sequences, space limit, backups."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad import core as c  # noqa: E402
from vbmacropad.core import extras  # noqa: E402
from vbmacropad.core.setup import Setup, changes_between  # noqa: E402
from vbmacropad.services import backups as bk  # noqa: E402

LONG = "keys:" + ",".join(["shift+a", "b@100"] * 20)             # 60 entries


def sample():
    setup = Setup(timing=(40, 25))
    setup.keys[1][0] = c.parse_action(LONG)
    setup.keys[2][4] = c.parse_action("keys:ctrl+c")
    setup.extras = {(1, 1, "hold", 0): c.parse_action("media:mute"),
                    (1, 2, "double", 0): c.parse_action("mouse:ctrl+wheel-up"),
                    extras.combo_slot(2, 6, 3): c.parse_action("keys:ctrl+alt+t"),
                    (3, 17, "turned", 0): c.parse_action("layer:prev"),
                    (1, 26, "hold", 0): c.parse_action("keys:gui+d")}
    setup.options = {(1, 3): (extras.REPEAT | extras.TOGGLE, 12)}
    return setup


def as_read(setup):
    """What the program gets back from the macropad: key records plus the block."""
    raw = bk.raw_of(setup.keys)
    found = Setup(keys={n: [c.decode(r) for r in answers] for n, answers in raw.items()}, timing=(1, 1))
    extras.unpack(extras.pack(setup), found, raw)
    return found


class Block(unittest.TestCase):
    def test_everything_comes_back(self):
        setup, found = sample(), None
        found = as_read(setup)
        self.assertEqual(found.timing, (40, 25))
        self.assertEqual(found.options, setup.options)
        self.assertEqual({k: a.to_text() for k, a in found.extras.items()},
                         {k: a.to_text() for k, a in setup.extras.items()})
        self.assertEqual(found.keys[1][0].to_text(), setup.keys[1][0].to_text())
        self.assertFalse(c.diff(setup.keys, found.keys))
        self.assertEqual(extras.pack(found), extras.pack(setup))

    def test_only_what_is_used_takes_space(self):
        self.assertEqual(extras.used_bytes(Setup()), 8)
        setup = Setup()
        setup.extras[(1, 1, "hold", 0)] = c.parse_action("keys:ctrl+c")
        self.assertEqual(extras.used_bytes(setup), 8 + 7 + 6)
        self.assertEqual(extras.used_bytes(setup), len(extras.pack(setup)))

    def test_damaged_blocks_are_rejected(self):
        good = extras.pack(sample())
        for bad in (b"", good[:20], good[:-1] + bytes([good[-1] ^ 1]), b"\0" * 64):
            with self.assertRaises(ValueError):
                extras.parse(bad)

    def test_the_longest_sequence(self):
        self.assertEqual(len(c.parse_action("keys:" + ",".join("a" * 72)).entries()), 72)
        with self.assertRaises(ValueError):
            c.parse_action("keys:" + ",".join("a" * 73))

    def test_a_change_far_back_in_a_long_sequence_is_noticed(self):
        old, new = sample(), sample()
        new.keys[1][0].chords[-1].usage += 1
        changes = changes_between(old, new)
        self.assertEqual(list(changes.keys), [(1, 1)])
        self.assertIsNotNone(changes.pool)

    def test_extras_move_with_their_keys(self):
        setup = sample()
        extras.swap_keys(setup, 1, 1, 2)
        self.assertIn((1, 2, "hold", 0), setup.extras)
        self.assertIn((1, 1, "double", 0), setup.extras)
        extras.swap_keys(setup, 2, 6, 7)
        self.assertIn(extras.combo_slot(2, 7, 3), setup.extras)
        extras.swap_keys(setup, 1, 3, 17)                       # a knob turn cannot repeat on its own
        self.assertIn((1, 17), setup.options)

    def test_copying_leaves_the_source_alone(self):
        setup = sample()
        extras.swap_keys(setup, 1, 1, 5, copy=True)
        self.assertIn((1, 1, "hold", 0), setup.extras)
        self.assertEqual(setup.extras[(1, 5, "hold", 0)], setup.extras[(1, 1, "hold", 0)])

    def test_a_change_that_does_not_fit_is_taken_back(self):
        from vbmacropad.core.setup import Document
        doc = Document(Setup(timing=(40, 25)))
        for key in range(1, 17):
            for layer in (1, 2, 3):
                doc.edit.keys[layer][key - 1] = c.parse_action("keys:" + ",".join("a" * 72))
                if doc.refuse_overflow():
                    self.assertLessEqual(extras.used_bytes(doc.edit), c.POOL_SIZE)
                    self.assertEqual(len(doc.edit.keys[layer][key - 1].entries()), 0)        # taken back
                    return
                doc.track()
        self.fail("the memory never got full")

    def test_without_extra_memory_nothing_is_written_there(self):
        new = sample()
        old = Setup()
        self.assertIsNone(changes_between(old, new).pool)

    def test_backup_keeps_long_sequences_and_extras(self):
        setup = sample()
        with tempfile.TemporaryDirectory() as d:
            file = os.path.join(d, "b.json")
            bk.save_backup(file, bk.backup_data(bk.raw_of(setup.keys), setup=setup))
            loaded = bk.load_into(file, Setup(timing=(1, 1)))
        self.assertEqual(extras.pack(loaded), extras.pack(setup))
        self.assertFalse(c.diff(setup.keys, loaded.keys))


class LightPriority(unittest.TestCase):
    def test_upper_entry_wins(self):
        from vbmacropad.gui.dialogs import live
        bar = {1: (0, 255, 0), 2: (0, 255, 0)}
        opts = {**live.DEFAULTS, "mic": "all", "mic_rgb": [255, 0, 0]}
        shown = live.wanted_colors(opts, True, bar, {1, 3})       # bars, then Home Assistant, then mute
        self.assertEqual((shown[1], shown[2], 3 in shown, shown[4]), ((0, 255, 0), (0, 255, 0), False, (255, 0, 0)))
        shown = live.wanted_colors({**opts, "order": ["mic", "ha", "volume_bar"]}, True, bar, {1, 3})
        self.assertEqual((shown[1], shown[3]), ((255, 0, 0), (255, 0, 0)))
        shown = live.wanted_colors({**opts, "order": ["ha"]}, False, bar, {1})
        self.assertEqual(list(shown), [2])
        self.assertEqual(live.priority_order(["mic", "x", "mic"]), ["mic", "volume_bar", "mic_bar", "ha", "blackscreen"])

    def test_unticked_entries_go_out_in_standby(self):
        from vbmacropad.gui.dialogs import live
        bar = {1: (0, 255, 0)}
        opts = {**live.DEFAULTS, "mic": "key", "mic_key": 2, "mic_rgb": [255, 0, 0]}
        self.assertEqual(live.sleeping_keys(opts, True, bar), set())
        self.assertEqual(live.sleeping_keys({**opts, "standby_off": ["volume_bar"]}, True, bar), {1})
        self.assertEqual(live.sleeping_keys({**opts, "standby_off": ["mic", "ha"]}, True, bar), {2})


if __name__ == "__main__":
    unittest.main()
