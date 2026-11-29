"""After writing, the program asks the firmware whether its flash really took it (it can be full)."""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad.device import macropad as hw  # noqa: E402


class Pad(hw.Macropad):
    """No USB: system_info() returns the given answers one after another."""

    def __init__(self, *answers):           # noqa: super().__init__ would open the device
        self.answers = list(answers)

    def system_info(self):
        return self.answers.pop(0)


def info(errors, entry=0, code=0):
    return {"save_errors": errors, "save_error_id": entry | ((code & 0xFFFF) << 16)}


class CheckStored(unittest.TestCase):
    def test_nothing_failed(self):
        pad = Pad(info(2), info(2))
        pad.check_stored(pad.save_errors(), wait=0)

    def test_full(self):
        pad = Pad(info(0), info(3, 35, -251))
        with self.assertRaises(hw.DeviceError) as e:
            pad.check_stored(pad.save_errors(), wait=0)
        self.assertIn("memory is full", str(e.exception))

    def test_other_error_names_entry_and_code(self):
        pad = Pad(info(0), info(1, 41, -254))
        with self.assertRaises(hw.DeviceError) as e:
            pad.check_stored(pad.save_errors(), wait=0)
        self.assertIn("41", str(e.exception))
        self.assertIn("-254", str(e.exception))

    def test_firmware_without_answer_is_not_asked_again(self):
        pad = Pad(None)
        self.assertIsNone(pad.save_errors())
        self.assertIsNone(pad.save_errors())    # would fail with an empty answer list if it asked again
        pad.check_stored(None, wait=0)


if __name__ == "__main__":
    unittest.main()
