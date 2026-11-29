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


if __name__ == "__main__":
    unittest.main()
