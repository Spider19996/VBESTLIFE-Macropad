"""Keys with on/off light up while they are on: the settings and the dialog (no macropad needed)."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401

from vbmacropad import core as c  # noqa: E402
from vbmacropad.core.setup import EFFECT_SETTINGS  # noqa: E402

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    QApplication = None


class Numbers(unittest.TestCase):
    def test_the_settings_sit_on_the_place_of_the_effect_off(self):
        """The macropad stores them with the settings of the effects, so they are read and written like those."""
        self.assertEqual(sorted(c.LATCH_NUMBERS.values()), [66, 67, 68, 69, 70, 71])
        for number in c.LATCH_NUMBERS.values():
            self.assertIn(number, EFFECT_SETTINGS)
            self.assertEqual((number - c.FX_BASE) // 8, 0)            # mode 0 = "off"
        for name, field in (("bright", "bright"), ("color", "color"), ("red", "red"), ("green", "green"),
                            ("blue", "blue")):
            self.assertEqual(c.LATCH_NUMBERS[name], c.FX_BASE + c.FX_FIELDS[field])
        self.assertEqual(c.LATCH_NUMBERS["off"], c.FX_BASE + c.FX_FIELDS["reverse"])

    def test_all_zero_means_white_full_brightness_on(self):
        zero = {name: 0 for name in c.LATCH_NUMBERS}
        self.assertEqual({k: v for k, v in c.LATCH_DEFAULTS.items() if k in ("bright", "color", "off")},
                         {k: zero[k] for k in ("bright", "color", "off")})

    def test_the_menu_of_effects_does_not_offer_these_as_effect_settings(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "vbmacropad", "gui", "tabs", "light.py"),
                  encoding="utf-8") as f:
            self.assertIn("mode != 0", f.read())                       # the effect "off" has no settings dialog


@unittest.skipIf(QApplication is None, "PyQt6 is not installed")
class Dialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.mkdtemp()
        for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "HOME"):
            os.environ[name] = os.path.join(folder, name)
            os.makedirs(os.environ[name])
        os.environ.update(QT_QPA_PLATFORM="offscreen", MACROPAD_LANG="en", MACROPAD_SYSFS=os.path.join(folder, "none"))
        cls.app = QApplication.instance() or QApplication([])
        from vbmacropad.core.setup import Setup
        from vbmacropad.gui.dialogs.effects import LatchDialog
        from vbmacropad.gui.window import Window
        cls.Setup, cls.LatchDialog, cls.Window = Setup, LatchDialog, Window

    def window(self, build=34):
        window = self.Window(demo=True)
        setup = self.Setup()
        setup.settings = {nr: 0 for nr in EFFECT_SETTINGS}              # what a macropad with the new firmware reports
        window.doc.load(setup)
        window.firmware_build = build
        window.apply_firmware(True)
        return window

    def settings(self, window):
        return {name: window.doc.edit.settings[nr] for name, nr in c.LATCH_NUMBERS.items()}

    def test_the_button_needs_a_firmware_that_can_do_it(self):
        self.assertTrue(self.window(34).latch_button.isEnabled())
        self.assertFalse(self.window(33).latch_button.isEnabled())

    def test_changes_go_to_the_settings_that_are_written_with_apply(self):
        window = self.window()
        dialog = self.LatchDialog(window)
        self.assertTrue(dialog.enabled.isChecked())                     # all 0 = on
        dialog.enabled.click()
        self.assertEqual(self.settings(window)["off"], 1)
        dialog.enabled.click()
        self.assertEqual(self.settings(window)["off"], 0)
        dialog.color_mode.setCurrentIndex(1)
        dialog.color_mode.activated.emit(1)
        found = self.settings(window)
        self.assertEqual(found["color"], 1)
        self.assertEqual((found["red"], found["green"], found["blue"]), (0, 255, 0))     # not black
        dialog.bright.setValue(40)
        self.assertEqual(self.settings(window)["bright"], 40)
        dialog.bright.setValue(100)
        self.assertEqual(self.settings(window)["bright"], 0)            # 0 = full
        self.assertTrue(window.dirty())                                  # waits for "Apply"

    def test_werkswerte_go_back_to_white_full_brightness_on(self):
        window = self.window()
        dialog = self.LatchDialog(window)
        dialog.color_mode.setCurrentIndex(1)
        dialog.color_mode.activated.emit(1)
        dialog.bright.setValue(40)
        dialog.enabled.click()
        dialog.store(c.LATCH_DEFAULTS)
        found = self.settings(window)
        self.assertEqual((found["color"], found["bright"], found["off"]), (0, 0, 0))

    def test_the_colour_choices_are_only_shown_when_they_matter(self):
        window = self.window()
        dialog = self.LatchDialog(window)
        dialog.show()
        self.assertFalse(dialog.color_button.isVisible())                # white
        dialog.color_mode.setCurrentIndex(1)
        dialog.color_mode.activated.emit(1)
        self.assertTrue(dialog.color_button.isVisible())
        dialog.enabled.click()                                           # switched off: nothing to choose
        self.assertFalse(dialog.bright.isEnabled())


if __name__ == "__main__":
    unittest.main()
