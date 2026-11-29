"""Offline tests for the macro library and factory defaults: python3 -m unittest discover tests"""
import json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad import core as c  # noqa: E402
from vbmacropad.services import library as lib  # noqa: E402


class Library(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["XDG_DATA_HOME"] = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()
        del os.environ["XDG_DATA_HOME"]

    def test_empty_when_missing(self):
        self.assertEqual(lib.load(), [])

    def test_save_load_roundtrip(self):
        m = lib.add([], "Copy", c.parse_action("keys:ctrl+c"))
        m = lib.add(m, "louder", c.parse_action("media:vol-up"))
        lib.save(m)
        back = lib.load()
        self.assertEqual([(n, a.to_text()) for n, a in back],
                         [("Copy", "keys:ctrl+c"), ("louder", "media:vol-up")])

    def test_add_replaces_same_name(self):
        m = lib.add([], "x", c.parse_action("keys:a"))
        m = lib.add(m, "x", c.parse_action("keys:b"))
        self.assertEqual([(n, a.to_text()) for n, a in m], [("x", "keys:b")])

    def test_import_renames_duplicates(self):
        m = lib.add([], "Mute", c.parse_action("media:mute"))
        p = os.path.join(self.tmp.name, "exp.json")
        lib.export(p, m)
        m2, n = lib.import_file(m, p)
        self.assertEqual(n, 1)
        self.assertEqual([name for name, _ in m2], ["Mute", "Mute (2)"])

    def test_invalid_file(self):
        p = os.path.join(self.tmp.name, "bad.json")
        with open(p, "w") as f:
            json.dump({"format": "something else"}, f)
        with self.assertRaises(ValueError):
            lib.import_file([], p)

    def test_copy_is_independent(self):
        a = c.parse_action("keys:ctrl+c")
        m = lib.add([], "x", a)
        a.chords[0].mods.append("shift")
        self.assertEqual(m[0][1].to_text(), "keys:ctrl+c")


class Factory(unittest.TestCase):
    def test_factory_layer_matches_device(self):
        # read from the device (firmware 11): a..p on the keys, q..y on the knobs
        texts = [a.to_text() for a in c.factory_layer()]
        self.assertEqual(texts[0], "keys:a")
        self.assertEqual(texts[15], "keys:p")
        self.assertEqual(texts[24], "keys:y")
        msg = c.encode(18, 2, c.factory_action(18))
        self.assertEqual(msg[:10], bytes.fromhex("03fd120201010100" "0015"))


if __name__ == "__main__":
    unittest.main()
