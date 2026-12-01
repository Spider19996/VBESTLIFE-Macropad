"""Main window: key actions."""
from PyQt6.QtWidgets import (QMessageBox, QMenu)

from vbmacropad.core import extras
from vbmacropad import core as c
from vbmacropad.i18n import T
from vbmacropad.gui.common import icon
from vbmacropad.storage import layer_names


class KeyActions:
    """Part of the main window."""

    def rebuild_layer_box(self):
        """After reading: the macropad may have more (or fewer) layers than shown so far."""
        if self.layer not in c.LAYERS:
            self.layer = 1
        if self.layer_box.count() != len(c.LAYERS):
            self.layer_box.blockSignals(True)
            self.layer_box.clear()
            for layer in c.LAYERS:
                self.layer_box.addItem(layer_names.title(layer), layer)
            self.layer_box.setCurrentIndex(self.layer_box.findData(self.layer))
            self.layer_box.blockSignals(False)
            self.fill_layer_choices()

    def set_layer(self, layer):
        self.trigger, self.partner = "press", 0
        self.layer = layer
        self.update_activate_button()
        self.editor.load(self.action_at(self.key, layer))
        self.refresh()

    def set_key(self, kid):
        self.trigger, self.partner = "press", 0
        self.key = kid
        self.editor.load(self.action_at(kid))
        self.refresh()

    def action_at(self, kid, layer=None):
        """The action of a key (or of the layer button) as shown in the window."""
        layer = layer or self.layer
        slot = self.extra_slot(kid, layer)
        if slot:
            return self.doc.edit.extras.get(slot) or c.Action()
        if kid == c.BUTTON_KEY:
            return self.button_edit.get(layer) or c.Action()
        return self.edit[layer][kid - 1]

    def put_action(self, kid, action):
        slot = self.extra_slot(kid, self.layer)
        if slot:
            self.put_extra(slot, action)
            return
        if kid == c.BUTTON_KEY:
            if self.layer in self.button_edit:
                self.button_edit[self.layer] = action
        else:
            self.edit[self.layer][kid - 1] = action

    def button_to_all_layers(self):
        action = self.action_at(c.BUTTON_KEY)
        self.button_edit = {n: c.copy_action(action) for n in self.button_edit}
        self.refresh()

    def apply_action(self, action):
        self.put_action(self.key, action)
        self.refresh()
        if c.N_BUTTONS < self.key <= c.N_KEYS:          # a knob: louder/quieter take the knob's step
            self.apply_knob_steps()

    def discard(self):
        self.doc.discard()
        self.sync_document_views()
        self.editor.load(self.action_at(self.key))
        self.refresh()

    # -- copy / paste / layers (changes stay in the window until "Apply")
    def set_action(self, kid, action):
        self.put_action(kid, c.copy_action(action))
        if kid == self.key:
            self.editor.load(self.action_at(kid))
        self.refresh()

    def fill_key_menu(self, menu, kid):
        menu.clear()
        what = self.function_name() if kid == self.key else None       # shown now: holding, combination, ...
        if what:
            menu.addSection(T("Gerade angezeigt: {what}").format(what=what))
        a = self.action_at(kid)
        menu.addAction(icon("edit-copy"), T("Kopieren"), lambda: setattr(self, "clip", c.copy_action(a)))
        paste = menu.addAction(icon("edit-paste"), T("Einfügen"), lambda: self.set_action(kid, self.clip))
        paste.setEnabled(self.clip is not None)
        menu.addSeparator()
        menu.addAction(icon("bookmark-new"), T("In Bibliothek speichern …"), lambda: self.library_save(a))
        lib = menu.addMenu(icon("bookmarks"), T("Aus Bibliothek"))
        for name, act in self.library:
            lib.addAction(name, lambda act=act: self.set_action(kid, act))
        lib.setEnabled(bool(self.library))
        menu.addSeparator()
        if kid == c.BUTTON_KEY:
            menu.addAction(icon("edit-copy"), T("Auf alle Ebenen übernehmen"), self.button_to_all_layers)
        if not what:                                    # for an extra function "factory state" is the same as deleting
            menu.addAction(icon("edit-undo"), T("Werkszustand"), lambda: self.set_action(kid, self.factory_of(kid)))
        menu.addAction(icon("edit-clear"), self.delete_text() if what else T("Nicht belegt"),
                       lambda: self.set_action(kid, c.Action()))

    def factory_of(self, kid):
        if kid == c.BUTTON_KEY:
            return c.parse_action("layer:next")
        return c.Action() if self.custom_firmware else c.factory_action(kid)

    def factory_layer(self):
        """Factory state of a layer: nothing assigned with the custom firmware, a..y with the manufacturer's."""
        return [c.Action() for _ in range(c.N_KEYS)] if self.custom_firmware else c.factory_layer()

    def clear_key(self, kid):
        """A key was dragged onto the function list: remove its assignment."""
        had = self.action_at(kid).kind != c.KIND_NONE
        self.key = kid
        self.put_action(kid, c.Action())
        self.editor.load(self.action_at(kid))
        if had:
            self._set_status(T("{a} geleert (noch nicht geschrieben).").format(a=c.key_label(kid)))
        self.refresh()

    def drop_function(self, kid, page, value):
        """A function dragged from the list onto a key."""
        if page not in self.editor.PAGES:
            return
        self.set_key(kid)
        self.editor._choose(page, value)
        self.editor.mark_function()

    def move_key(self, source, target, copy=False):
        """Drag and drop: swap the two assignments (an empty target = move), with Ctrl copy."""
        self.trigger, self.partner = "press", 0
        a, b = c.copy_action(self.action_at(source)), c.copy_action(self.action_at(target))
        self.put_action(target, a)
        extras.swap_keys(self.doc.edit, self.layer, source, target, copy)
        if not copy:
            self.put_action(source, b)
        self.key = target
        self.editor.load(self.action_at(target))
        if copy:
            text = T("{a} auf {b} kopiert (noch nicht geschrieben).")
        elif b.kind == c.KIND_NONE:
            text = T("{a} nach {b} verschoben (noch nicht geschrieben).")
        else:
            text = T("{a} und {b} getauscht (noch nicht geschrieben).")
        self._set_status(text.format(a=c.key_label(source), b=c.key_label(target)))
        self.refresh()

    def key_context_menu(self, kid, pos):
        menu = QMenu(self)
        self.fill_key_menu(menu, kid)
        menu.exec(pos)

    def fill_layer_menu(self, menu):
        menu.clear()
        copy = menu.addMenu(icon("edit-copy"), T("Ebene {n} kopieren nach").format(n=self.layer))
        for target in c.LAYERS:
            if target != self.layer:
                copy.addAction(layer_names.title(target), lambda t=target: self.copy_layer(self.layer, t))
        menu.addAction(icon("edit-undo"), T("Ebene {n} auf Werkszustand").format(n=self.layer),
                       lambda: self.replace_layer(self.factory_layer()))
        menu.addAction(icon("edit-clear"), T("Ebene {n} leeren").format(n=self.layer),
                       lambda: self.replace_layer([c.Action() for _ in range(c.N_KEYS)]))
        menu.addSection(T("Alle Ebenen"))
        menu.addAction(icon("edit-clear-all"), T("Alle Tasten leeren …"), self.clear_all)
        menu.addAction(icon("edit-undo"), T("Alles auf Werkszustand …"), self.factory_all)

    def copy_layer(self, src, dst):
        self.copy_layer_extras(src, dst)
        self.edit[dst] = [c.copy_action(a) for a in self.edit[src]]
        self._set_status(T("Ebene {a} nach Ebene {b} kopiert (noch nicht geschrieben).").format(a=src, b=dst))
        self.refresh()

    def replace_layer(self, actions):
        self.clear_layer_extras(self.layer)
        self.edit[self.layer] = actions
        self.editor.load(self.action_at(self.key))
        self.refresh()

    def _replace_all(self, make, question, done):
        if QMessageBox.question(self, T("Makropad"), question) != QMessageBox.StandardButton.Yes:
            return
        for layer in c.LAYERS:
            self.edit[layer] = make()
            self.clear_layer_extras(layer)
        self.editor.load(self.action_at(self.key))
        self._set_status(done)
        self.refresh()

    def clear_all(self):
        """All keys and knobs on all layers -> not assigned (written with 'Apply')."""
        self._replace_all(lambda: [c.Action() for _ in range(c.N_KEYS)],
                          T("Alle Tasten und Regler auf allen Ebenen leeren?"),
                          T("Alle Tasten geleert (noch nicht geschrieben)."))

    def factory_all(self):
        self._replace_all(self.factory_layer, T("Alle Ebenen auf Werkszustand setzen?"),
                          T("Alles auf Werkszustand gesetzt (noch nicht geschrieben)."))
