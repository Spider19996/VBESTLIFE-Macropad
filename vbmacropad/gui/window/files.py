"""Main window: files."""
import os

from PyQt6.QtCore import (Qt)
from PyQt6.QtWidgets import (QMessageBox, QFileDialog, QListWidgetItem)

from vbmacropad.storage import layer_names
from vbmacropad.desktop import kde
from vbmacropad.i18n import T
from vbmacropad.gui.threads import EventThread
from vbmacropad.services import backups as bk
from vbmacropad.storage import folders


class Files:
    """Part of the main window."""

    def start_key_test(self):
        if self.events and self.events.isFinished():       # ended by unplugging: start again
            self.events = None
        if self.events or not self.device or not self.device.get("events"):
            return
        self.events = EventThread(self.device["events"])
        self.events.pressed.connect(lambda t: self.test_label.setText(self.test_label.fontMetrics().elidedText(
                T("Gedrückt: {what}").format(what=t), Qt.TextElideMode.ElideRight, 200)))
        self.events.start()

    # -- backups
    def fill_backups(self):
        self.backup_list.clear()
        try:
            names = sorted((n for n in os.listdir(folders.backup_dir()) if n.endswith(".json")), reverse=True)
        except OSError:
            names = []
        standard = bk.standard_backup()
        if standard in names:                                # always first and clearly marked
            names.remove(standard)
            names.insert(0, standard)
        for name in names:
            item = QListWidgetItem(T("Standard-Sicherung (Ausgangszustand)") if name == standard else name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setToolTip(name)
            if name == standard:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.backup_list.addItem(item)

    def export_file(self):
        if not self.raw:
            return
        path, _ = QFileDialog.getSaveFileName(self, T("Datei exportieren …"),
                                              os.path.expanduser("~/macropad.json"), "JSON (*.json)")
        if path:
            bk.save_backup(path, bk.backup_data(self.raw, self.info[1], self.info[0], setup=self.doc.stored))
            self._set_status(T("Sicherung gespeichert: {path}").format(path=path))

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, T("Datei importieren …"), os.path.expanduser("~"),
                                              "JSON (*.json)")
        if path:
            self.load_into_window(path)

    def load_into_window(self, path):
        """Load a backup into the window; it is written with 'Apply'."""
        try:
            loaded = bk.load_into(path, self.doc.edit)
            kde.adopt_functions(bk.load_backup_functions(path), loaded.actions(), self.audio_letters_in_use())
        except ValueError as e:
            QMessageBox.warning(self, T("Fehler"), str(e))
            return
        self.show_loaded(loaded)

    def show_loaded(self, setup):
        """A loaded backup or profile becomes the edited state (one undo step, nothing written yet)."""
        self.doc.edit = setup
        layer_names.shown = setup.names
        self.show_names()
        self.editor.load(self.action_at(self.key))
        self.refresh()
