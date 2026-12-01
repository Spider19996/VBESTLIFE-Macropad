"""The right-click menu of a key works on the function that is shown, e.g. a combination of two keys."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401

try:
    from PyQt6.QtCore import QPoint
    from PyQt6.QtWidgets import QApplication, QMenu
except ImportError:                                  # the window needs PyQt6
    QApplication = None


@unittest.skipIf(QApplication is None, "PyQt6 is not installed")
class RightClick(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.mkdtemp()
        for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "HOME"):
            os.environ[name] = os.path.join(folder, name)
            os.makedirs(os.environ[name])
        os.environ.update(QT_QPA_PLATFORM="offscreen", MACROPAD_LANG="en", MACROPAD_SYSFS=os.path.join(folder, "none"))
        cls.app = QApplication.instance() or QApplication([])
        from vbmacropad import core as c
        from vbmacropad.core import extras
        from vbmacropad.core.setup import Setup
        from vbmacropad.gui.window import Window
        cls.c, cls.extras, cls.Setup, cls.Window = c, extras, Setup, Window

    def window(self):
        setup = self.Setup()
        setup.timing = self.extras.DEFAULT_TIMING
        setup.extras = {self.extras.combo_slot(1, 3, 4): self.c.parse_action("keys:ctrl+shift+s"),
                        (1, 3, "hold", 0): self.c.parse_action("keys:ctrl+a")}
        setup.keys[1][2] = self.c.parse_action("keys:ctrl+c")                  # the normal function of key 3
        window = self.Window(demo=True)
        window.doc.load(setup)
        window.custom_firmware = True
        window.apply_firmware(True)
        window.layer = 1
        return window

    def right_click(self, window, key, entry):
        """Right-click on the key's button and choose `entry` in the menu that opens."""
        chosen = []

        def show(kid, _pos):
            menu = QMenu()
            window.fill_key_menu(menu, kid)
            action = next(a for a in menu.actions() if a.text() == entry)
            chosen.append(action.text())
            action.trigger()
        window.pad.context.disconnect()
        window.pad.context.connect(show)
        window.pad.buttons[key].customContextMenuRequested.emit(QPoint(3, 3))
        self.assertEqual(chosen, [entry])

    def test_not_assigned_clears_the_combination_not_the_normal_function(self):
        window = self.window()
        window.pad.buttons[3].click()                         # select key 3
        window.choose_trigger("combo", 4)                     # "together with a second key", second key 4
        self.right_click(window, 3, window.delete_text())
        self.assertNotIn(self.extras.combo_slot(1, 3, 4), window.doc.edit.extras)
        self.assertEqual(window.edit[1][2].to_text(), "keys:ctrl+c")           # normal function untouched
        self.assertIn((1, 3, "hold", 0), window.doc.edit.extras)                # so is holding

    def test_not_assigned_clears_holding_when_that_is_what_is_shown(self):
        window = self.window()
        window.pad.buttons[3].click()
        window.choose_trigger("hold", 0)
        self.right_click(window, 3, window.delete_text())
        self.assertNotIn((1, 3, "hold", 0), window.doc.edit.extras)
        self.assertIn(self.extras.combo_slot(1, 3, 4), window.doc.edit.extras)

    def test_a_key_that_is_not_selected_is_selected_by_the_right_click(self):
        window = self.window()
        window.pad.buttons[3].click()
        window.choose_trigger("combo", 4)
        self.right_click(window, 5, "Not assigned")           # another key: it becomes the selected one, normal function
        self.assertEqual((window.key, window.trigger), (5, "press"))
        self.assertIn(self.extras.combo_slot(1, 3, 4), window.doc.edit.extras)


    def test_the_menu_says_which_function_it_is_about(self):
        window = self.window()
        window.pad.buttons[3].click()
        window.choose_trigger("combo", 4)
        menu = QMenu()
        window.fill_key_menu(menu, 3)
        texts = [a.text() for a in menu.actions()]
        self.assertIn(window.delete_text(), texts)
        self.assertEqual(window.delete_text(), "Delete combination with " + self.c.key_label(4))
        self.assertTrue(any(a.isSeparator() and "combination" in a.text() for a in menu.actions()))   # the title
        self.assertNotIn("Factory default", texts)             # the same as deleting here: not offered twice
        window.choose_trigger("press", 0)
        menu = QMenu()
        window.fill_key_menu(menu, 3)
        texts = [a.text() for a in menu.actions()]
        self.assertIn("Not assigned", texts)                 # the normal function keeps the plain wording
        self.assertIn("Factory default", texts)


@unittest.skipIf(QApplication is None, "PyQt6 is not installed")
class DeleteButton(RightClick):
    """The button next to "applies to": it names what it removes and removes exactly that."""

    def test_text_and_state_follow_what_is_shown(self):
        window = self.window()
        window.pad.buttons[3].click()
        bar = window.trigger_bar
        self.assertEqual(bar.delete_button.toolTip().split("\n")[0], "Delete assignment")
        self.assertIn(bar.delete_button.text(), ("", "✕"))                    # a symbol only (the character without icon theme)
        self.assertTrue(bar.delete_button.isEnabled())                      # key 3 has a normal function
        window.choose_trigger("hold", 0)
        self.assertEqual(bar.delete_button.toolTip().split("\n")[0], "Delete holding")
        window.choose_trigger("double", 0)
        self.assertEqual(bar.delete_button.toolTip().split("\n")[0], "Delete Double click")
        self.assertFalse(bar.delete_button.isEnabled())                     # nothing there: nothing to delete
        window.choose_trigger("combo", 0)
        self.assertEqual(bar.delete_button.toolTip().split("\n")[0], "Delete combination")
        self.assertFalse(bar.delete_button.isEnabled())                     # no second key chosen yet
        window.choose_trigger("combo", 4)
        self.assertEqual(bar.delete_button.toolTip().split("\n")[0], "Delete combination with " + self.c.key_label(4))
        self.assertTrue(bar.delete_button.isEnabled())

    def test_clicking_deletes_only_what_is_shown(self):
        window = self.window()
        window.pad.buttons[3].click()
        window.choose_trigger("combo", 4)
        window.trigger_bar.delete_button.click()
        self.assertNotIn(self.extras.combo_slot(1, 3, 4), window.doc.edit.extras)
        self.assertIn((1, 3, "hold", 0), window.doc.edit.extras)
        self.assertEqual(window.edit[1][2].to_text(), "keys:ctrl+c")
        self.assertFalse(window.trigger_bar.delete_button.isEnabled())      # gone: nothing left to delete
        self.assertIn("deleted", window.status.text())

    def test_the_normal_function_is_deleted_by_the_button_too(self):
        window = self.window()
        window.pad.buttons[3].click()
        window.trigger_bar.delete_button.click()
        self.assertEqual(window.edit[1][2].to_text(), "off")
        self.assertIn(self.extras.combo_slot(1, 3, 4), window.doc.edit.extras)


if __name__ == "__main__":
    unittest.main()
