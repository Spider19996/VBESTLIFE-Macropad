"""Main window: the document being edited, with undo and redo."""
from vbmacropad import core as c
from vbmacropad.i18n import T
from vbmacropad.storage import layer_names


def part(side, name):
    """A window attribute that is really a part of the document."""
    def get(window):
        return getattr(getattr(window.doc, side), name)

    def put(window, value):
        setattr(getattr(window.doc, side), name, value)
    return property(get, put)


class History:
    """Part of the main window."""
    stored, edit = part("stored", "keys"), part("edit", "keys")
    light_stored, light_edit = part("stored", "lights"), part("edit", "lights")
    button_stored, button_edit = part("stored", "button"), part("edit", "button")

    # -- lighting
    def set_light(self, mode, colors):
        self.light_edit[self.layer] = (mode, colors)
        self.refresh()

    def light_to_all(self):
        mode, colors = self.light_edit[self.layer]
        self.light_edit = {layer: (mode, list(colors)) for layer in c.LAYERS}
        self.refresh()

    # -- state
    def changes(self):
        """Changed keys: {(layer, key): Action}."""
        return self.doc.changes().keys

    def light_changes(self):
        return self.doc.changes().lights

    def button_changes(self):
        return self.doc.changes().button

    def dirty(self):
        return self.doc.dirty()

    def change_settings(self, values):
        """{number: value} stored on the macropad; written with "Apply" like everything else."""
        self.doc.edit.settings.update({n: v for n, v in values.items() if n in self.doc.edit.settings})
        self.refresh()

    def sync_document_views(self):
        """Widgets that show parts of the document, e.g. after undo."""
        layer_names.shown = self.doc.edit.names
        self.show_idle()
        self.show_layer_state()

    # -- undo / redo of changes that are not written yet
    def _track_history(self):
        """Called on every refresh. The one place where the limit of the extra memory is checked, so it holds
        for every way of changing something (choosing, pasting, library, profiles, backups)."""
        needed = self.doc.refuse_overflow()
        if needed:
            layer_names.shown = self.doc.edit.names
            self.memory_full(needed)
        self.doc.track()
        if hasattr(self, "undo_button"):
            self.undo_button.setEnabled(bool(self.doc.undo_stack) and self.worker is None)

    def _step(self, step, text):
        if self.worker:
            return
        names = dict(self.doc.edit.names)
        if not step():
            return
        layer_names.shown = self.doc.edit.names
        if names != self.doc.edit.names:
            self.show_names()
        self.editor.load(self.action_at(self.key))
        self._set_status(text)
        self.refresh()

    def undo(self):
        self._step(self.doc.undo, T("Rückgängig gemacht."))

    def redo(self):
        self._step(self.doc.redo, T("Wiederhergestellt."))
