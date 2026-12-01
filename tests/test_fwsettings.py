"""Keeping the settings of the macropad over a firmware update (a pretend macropad, no device)."""
import os, subprocess, struct, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401

from vbmacropad.core.setup import Setup  # noqa: E402
from vbmacropad.device import macropad as hw  # noqa: E402
from vbmacropad.services import fwsettings  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


class FakePad:
    """Holds a Setup; a reset firmware starts with fewer stored settings."""
    def __init__(self, setup, forget=0):
        self.state, self.forget = setup, forget      # forget: attempts for which writes seem not to stick
        self.writes, self.single = 0, {}

    def read_setup(self, names=None):
        return self.state.copy(), {}

    def write_setup(self, changes, show=None):
        self.writes += 1
        if self.forget:
            self.forget -= 1
            return
        self.state.settings.update(changes.settings)
        if changes.mask:
            self.state.mask = changes.mask

    def setting(self, number, value=None):
        if value is not None:
            self.state.settings[number] = value
        return self.state.settings.get(number)


def saved_setup():
    setup = Setup()
    setup.settings, setup.mask = {3: 5, 7: 9, 25: 255}, 0b111
    return setup


class WriteBack(unittest.TestCase):
    def test_nothing_to_do_when_everything_was_kept(self):
        pad = FakePad(saved_setup())
        self.assertEqual(fwsettings.write_difference(pad, saved_setup(), sleep=lambda s: None), 0)
        self.assertEqual(pad.writes, 0)

    def test_values_that_the_reset_pad_does_not_hold_are_written_too(self):
        current = Setup()
        current.settings, current.mask = {3: 0}, 0b001           # 7 and 25 do not exist after a reset
        pad = FakePad(current)
        written = fwsettings.write_difference(pad, saved_setup(), sleep=lambda s: None)
        self.assertGreaterEqual(written, 3)
        self.assertEqual(pad.state.settings, {3: 5, 7: 9, 25: 255})
        self.assertEqual(pad.state.mask, 0b111)

    def test_a_value_that_shows_up_late_is_tried_again(self):
        current = Setup()
        current.settings, current.mask = {3: 0, 7: 0, 25: 0}, 0b111
        pad = FakePad(current, forget=1)
        fwsettings.write_difference(pad, saved_setup(), sleep=lambda s: None)
        self.assertEqual(pad.state.settings, {3: 5, 7: 9, 25: 255})
        self.assertEqual(pad.writes, 2)

    def test_it_gives_up_with_an_error_instead_of_claiming_success(self):
        current = Setup()
        current.settings, current.mask = {3: 0, 7: 0, 25: 0}, 0b111
        with self.assertRaises(hw.DeviceError):
            fwsettings.write_difference(FakePad(current, forget=99), saved_setup(), sleep=lambda s: None)


class Waiting(unittest.TestCase):
    def test_restore_waits_until_the_pad_is_back(self):
        pad = FakePad(Setup())
        pad.state.settings, pad.state.mask = {3: 0, 7: 0, 25: 0}, 0b111

        class Channel:
            def __init__(self, path): pass
            def __enter__(self_): return pad
            def __exit__(self_, *a): pass
        pad.query = lambda: None
        pad.custom_version = lambda: (31, 2)
        pad.detect_layers = lambda: None
        calls = iter([None, None, {"path": "/dev/hidraw0"}])         # not there, not there, back
        with mock.patch.object(fwsettings.hw, "find_device", lambda: next(calls)), \
                mock.patch.object(fwsettings.hw, "Macropad", Channel):
            fwsettings.restore(saved_setup(), seconds=30, sleep=lambda s: None)
        self.assertEqual(pad.state.settings, {3: 5, 7: 9, 25: 255})

    def test_restore_fails_when_the_pad_never_comes_back(self):
        ticks = iter(range(1000))
        with mock.patch.object(fwsettings.hw, "find_device", lambda: None):
            with self.assertRaises(hw.DeviceError):
                fwsettings.restore(saved_setup(), seconds=5, sleep=lambda s: None, clock=lambda: next(ticks))

    def test_take_returns_nothing_without_a_pad(self):
        with mock.patch.object(fwsettings.hw, "find_device", lambda: None):
            self.assertIsNone(fwsettings.take())


class ChipKey(unittest.TestCase):
    """flash.sh refuses an image made for another chip's key: it reads the key from the headers."""

    def image(self, key):
        sys.path.insert(0, os.path.join(ROOT, "firmware", "tools"))
        import chip_header
        from jltech.cipher import jl_enc_cipher
        data = bytearray(0x200)
        data[0x100:0x120] = bytes(range(32))
        entry = bytearray(struct.pack("<HHII", 0, 0, 0x100, 0x22) + bytes(4) + b"isd_config.ini".ljust(16, b"\0"))
        jl_enc_cipher(entry, 0, 32, 0xFFFF)
        data[0x40:0x60] = entry
        return chip_header.set_key(bytes(data), key)

    def script(self, data):
        with tempfile.NamedTemporaryFile(suffix=".bin") as f:
            f.write(data)
            f.flush()
            return subprocess.run([sys.executable, "-B", os.path.join(ROOT, "firmware", "tools", "chip_header.py"),
                                   "key", f.name], capture_output=True, text=True)

    def test_the_key_is_printed(self):
        self.assertEqual(self.script(self.image(0x9B72)).stdout.strip(), "9B72")
        self.assertEqual(self.script(self.image(0x1234)).stdout.strip(), "1234")

    def test_garbage_has_no_key(self):
        done = self.script(os.urandom(5000))
        self.assertEqual((done.returncode, done.stdout), (1, ""))


if __name__ == "__main__":
    unittest.main()
