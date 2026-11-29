"""The gesture engine of the custom firmware, built and run on the PC (skipped without a C compiler), and what
has to agree between firmware and program."""
import os, re, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
FIRMWARE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "firmware")
sys.path.insert(0, os.path.join(FIRMWARE, "tests"))

from vbmacropad import core as c  # noqa: E402
from vbmacropad.core import extras  # noqa: E402
import run as firmware_tests  # noqa: E402


def source(name):
    with open(os.path.join(FIRMWARE, "src", name), encoding="utf-8") as f:
        return f.read()


class Firmware(unittest.TestCase):
    def test_gestures_on_the_pc(self):
        result = firmware_tests.run()
        if result is None:
            self.skipTest("no C compiler")
        self.assertTrue(result)

    def test_numbers_agree_with_the_program(self):
        header = source("macropad.h")

        def number(name):
            return int(re.search(rf"#define {name}\s+\(?(\d+)", header).group(1))
        self.assertEqual(number("MP_POOL_PART") * number("MP_POOL_PARTS"), c.POOL_SIZE)
        self.assertEqual(c.MAX_ENTRIES + number("MP_MAX_MORE"), c.MAX_LONG)
        self.assertEqual((number("MP_HOLD_DEFAULT"), number("MP_DOUBLE_DEFAULT")), extras.DEFAULT_TIMING)
        self.assertEqual(number("MP_LAYERS"), c.MAX_LAYERS)



class TestVersion(unittest.TestCase):
    """The firmware reports an internal build counter and, from firmware 2 on, the version shown to people."""

    def test_reply_carries_release_after_build(self):
        self.assertRegex(source("macropad_config.c"),
                         r"\{0xF6, mp_layer \+ 1, MP_LAYERS, mp_layer_mask & 0xFF, MP_BUILD, "
                         r"mp_layer_mask >> 8, MP_RELEASE\}")

    def test_version_file(self):
        with open(os.path.join(FIRMWARE, "VERSION"), encoding="utf-8") as f:
            numbers = dict(line.split() for line in f if line.strip())
        self.assertEqual(set(numbers), {"release", "build"})
        self.assertLessEqual(int(numbers["release"]), 255)
        self.assertLessEqual(int(numbers["build"]), 255)

    def test_name(self):
        from vbmacropad.device.macropad import firmware_name
        self.assertIn("2", firmware_name((30, 2), 11))
        self.assertIn("30", firmware_name((30, 2), 11))
        self.assertIn("29", firmware_name((29, None), 11))
        self.assertIn("11", firmware_name(None, 11))


if __name__ == "__main__":
    unittest.main()
