"""Main window: functions for holding, double click, two keys and pressed turning."""
from PyQt6.QtCore import (QTimer)
from PyQt6.QtWidgets import (QMessageBox)

from vbmacropad import core as c
from vbmacropad.core import extras
from vbmacropad.i18n import T
from vbmacropad.gui.dialogs.gestures import GestureDialog


class Gestures:
    """Part of the main window. `trigger` and `partner` say which function of the selected key is edited."""

    def extra_slot(self, kid, layer):
        """Key of Setup.extras that is being edited for this key, or None for its normal function."""
        if self.trigger == "press" or kid != self.key or layer != self.layer:
            return None
        if self.trigger == "combo":
            return extras.combo_slot(layer, kid, self.partner) if self.partner else (layer, kid, "combo", 0)
        return (layer, kid, self.trigger, 0)

    def put_extra(self, slot, action):
        if slot[2] == "combo" and not slot[3]:
            self.editor.error.setText(T("Bitte zuerst die zweite Taste wählen."))
            return
        if len(action.entries()) > c.MAX_ENTRIES:
            self.editor.error.setText(T("Zu viele Tasten (höchstens {n}).").format(n=c.MAX_ENTRIES))
            return
        if action.kind == c.KIND_NONE:
            self.doc.edit.extras.pop(slot, None)
        else:
            self.doc.edit.extras[slot] = c.copy_action(action)

    def function_name(self):
        """In words, which function of the selected key the editor shows; None for its normal function."""
        if self.trigger == "press":
            return None
        if self.trigger == "combo":
            return T("Doppelbelegung mit {key}").format(key=c.key_label(self.partner)) if self.partner \
                else T("Doppelbelegung")
        return {"hold": T("Halten"), "double": T("Doppelklick"),
                "turned": T("Drehen bei gedrücktem Knopf")}.get(self.trigger, self.trigger)

    def delete_text(self):
        what = self.function_name()
        return T("{what} löschen").format(what=what) if what else T("Belegung löschen")

    def delete_shown(self):
        """The delete button: empty exactly the function that is shown (normal, holding, combination, ...)."""
        what = self.function_name() or c.key_label(self.key)
        had = self.action_at(self.key).kind != c.KIND_NONE
        self.put_action(self.key, c.Action())
        self.editor.load(self.action_at(self.key))
        if had:
            self._set_status(T("{what} gelöscht (noch nicht geschrieben).").format(what=what))
        self.refresh()

    def choose_trigger(self, trigger, partner):
        self.trigger, self.partner = trigger, partner
        self.editor.load(self.action_at(self.key))
        self.refresh()

    def set_options(self, flags, every):
        slot = (self.layer, self.key)
        if flags:
            self.doc.edit.options[slot] = (flags, every)
        else:
            self.doc.edit.options.pop(slot, None)
        self.refresh()

    def show_triggers(self):
        if self.trigger != "press" and self.trigger not in extras.triggers_of(self.key):
            self.trigger, self.partner = "press", 0
        self.trigger_bar.show_state(self.doc.edit, self.layer, self.key, self.trigger, self.partner)
        assigned = self.action_at(self.key).kind != c.KIND_NONE
        self.trigger_bar.set_delete(self.delete_text(), assigned and bool(self.trigger != "combo" or self.partner))
        text = T("Gesten und Regler …")
        if self.doc.edit.timing:                        # how full the extra memory is, always in sight
            percent = round(100 * extras.used_bytes(self.doc.edit) / c.POOL_SIZE)
            text += "   " + T("(Speicher {percent} % belegt)").format(percent=percent)
        self.gesture_button.setText(text)

    def keys_with_extras(self, layer):
        """Keys that have more than their normal function on this layer."""
        found = {k for (n, k, _t, _p) in self.doc.edit.extras if n == layer}
        found |= {p for (n, _k, t, p) in self.doc.edit.extras if n == layer and t == "combo"}
        return found | {k for (n, k) in self.doc.edit.options if n == layer}

    def clear_layer_extras(self, layer):
        setup = self.doc.edit
        setup.extras = {slot: a for slot, a in setup.extras.items() if slot[0] != layer}
        setup.options = {slot: v for slot, v in setup.options.items() if slot[0] != layer}

    def copy_layer_extras(self, source, target):
        self.clear_layer_extras(target)
        setup = self.doc.edit
        setup.extras.update({(target, *slot[1:]): c.copy_action(a) for slot, a in list(setup.extras.items())
                             if slot[0] == source})
        setup.options.update({(target, k): v for (n, k), v in list(setup.options.items()) if n == source})

    def open_gesture_dialog(self):
        self.gesture_dialog = GestureDialog(self)
        self.gesture_dialog.show()

    def memory_full(self, needed):
        """The last change did not fit and has been taken back."""
        self.editor.load(self.action_at(self.key))

        def tell():
            box = QMessageBox(QMessageBox.Icon.Warning, T("Zusatzspeicher voll"),
                              T("Dafür reicht der Zusatzspeicher im Makropad nicht: gebraucht würden {needed} von "
                                "{total} Byte. Die Änderung wurde nicht übernommen, alles andere ist "
                                "unverändert.").format(needed=needed, total=c.POOL_SIZE), parent=self)
            show = box.addButton(T("Belegung ansehen …"), QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Ok)
            self.ask_box(box)
            if box.clickedButton() is show:
                self.open_gesture_dialog()
        QTimer.singleShot(0, tell)
