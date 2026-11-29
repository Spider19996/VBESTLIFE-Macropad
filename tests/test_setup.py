"""The central data model: what counts as unwritten, undo and discard."""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from vbmacropad import core as c  # noqa: E402
from vbmacropad.core.setup import Document, Setup  # noqa: E402


def read():
    return Setup(button={1: c.parse_action("layer:next")}, settings={15: 0, 12: 100}, mask=7)


class Unwritten(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.doc = Document(read(), clock=lambda: self.now)

    def edit(self, change):
        self.now += 10
        change(self.doc.edit)
        self.doc.track()

    def test_every_kind_of_change_waits_for_apply(self):
        self.assertFalse(self.doc.dirty())
        self.edit(lambda s: s.keys[1].__setitem__(0, c.parse_action("keys:a")))
        self.edit(lambda s: s.button.__setitem__(1, c.parse_action("layer:prev")))
        self.edit(lambda s: s.settings.__setitem__(15, 5))
        self.edit(lambda s: setattr(s, "mask", 3))
        self.edit(lambda s: s.names.__setitem__(2, "Games"))
        changes = self.doc.changes()
        self.assertEqual((list(changes.keys), list(changes.button), changes.settings, changes.mask, changes.names),
                         ([(1, 1)], [1], {15: 5}, 3, {2: "Games"}))
        self.assertEqual(changes.count(), 5)
        self.assertEqual(self.doc.stored.settings[15], 0)

    def test_undo_covers_button_and_settings(self):
        self.edit(lambda s: s.button.__setitem__(1, c.parse_action("layer:prev")))
        self.edit(lambda s: s.settings.__setitem__(12, 50))
        self.assertTrue(self.doc.undo())
        self.assertEqual(self.doc.edit.settings[12], 100)
        self.assertTrue(self.doc.undo())
        self.assertFalse(self.doc.dirty())
        self.assertTrue(self.doc.redo())
        self.assertTrue(self.doc.dirty())

    def test_quick_changes_of_one_value_are_one_step(self):
        self.edit(lambda s: s.settings.__setitem__(12, 90))
        self.now -= 9.5
        self.edit(lambda s: s.settings.__setitem__(12, 80))
        self.assertEqual(len(self.doc.undo_stack), 1)

    def test_discard_and_unknown_values(self):
        self.edit(lambda s: s.settings.__setitem__(99, 1))          # the macropad does not have it
        self.assertFalse(self.doc.dirty())
        self.edit(lambda s: setattr(s, "mask", 1))
        self.doc.discard()
        self.assertFalse(self.doc.dirty())


if __name__ == "__main__":
    unittest.main()
