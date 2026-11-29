"""Main window: library tab."""
import os

from PyQt6.QtCore import (Qt)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QMessageBox, QFileDialog, QListWidget,
    QInputDialog, QListWidgetItem)

from vbmacropad import core as c
from vbmacropad.services import library as macropad_library
from vbmacropad.i18n import T
from vbmacropad.gui.common import icon
from vbmacropad.gui.dialogs.basic import hint


class LibraryTab:
    """Part of the main window."""

    # -- macro library
    def library_save(self, action):
        if action.kind == c.KIND_NONE:
            return
        name, ok = QInputDialog.getText(self, T("In Bibliothek speichern …"), T("Name:"),
                                        text=action.describe())
        if ok and name.strip():
            self.library = macropad_library.add(self.library, name.strip(), action)
            self.save_library()

    def save_library(self):
        try:
            macropad_library.save(self.library)
        except OSError as e:
            QMessageBox.warning(self, T("Fehler"), str(e))
        self.fill_library()

    def _library_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(hint(T("Gespeicherte Belegungen. Doppelklick legt sie auf die gewählte Taste.")))
        row = QHBoxLayout()
        self.library_list = QListWidget()
        self.library_list.itemDoubleClicked.connect(lambda it: self.library_assign())
        row.addWidget(self.library_list, 1)
        buttons = QVBoxLayout()
        for text, ico, fn in ((T("Auf gewählte Taste legen"), "go-next", self.library_assign),
                              (T("Umbenennen …"), "edit-rename", self.library_rename),
                              (T("Löschen"), "edit-delete", self.library_delete),
                              (T("Importieren …"), "document-import", self.library_import),
                              (T("Exportieren …"), "document-export", self.library_export)):
            b = QPushButton(icon(ico), text)
            b.clicked.connect(fn)
            buttons.addWidget(b)
        buttons.addStretch()
        row.addLayout(buttons)
        lay.addLayout(row)
        self.fill_library()
        return w

    def fill_library(self):
        if not hasattr(self, "library_list"):
            return
        self.library_list.clear()
        for name, a in self.library:
            it = QListWidgetItem(f"{name}    —    {a.describe()}")
            it.setData(Qt.ItemDataRole.UserRole, name)
            self.library_list.addItem(it)

    def _library_current(self):
        it = self.library_list.currentItem()
        if not it:
            return None
        name = it.data(Qt.ItemDataRole.UserRole)
        return next(((n, a) for n, a in self.library if n == name), None)

    def library_assign(self):
        cur = self._library_current()
        if cur:
            self.set_action(self.key, cur[1])
            self._set_status(T("„{name}“ auf {key} gelegt (noch nicht geschrieben).")
                             .format(name=cur[0], key=f"{T('Ebene {n}').format(n=self.layer)}, "
                                                      f"{c.key_label(self.key)}"))

    def library_rename(self):
        cur = self._library_current()
        if not cur:
            return
        name, ok = QInputDialog.getText(self, T("Umbenennen …"), T("Name:"), text=cur[0])
        if ok and name.strip() and name.strip() != cur[0]:
            rest = [(n, a) for n, a in self.library if n != cur[0]]
            self.library = macropad_library.add(rest, macropad_library.unique_name(rest, name.strip()), cur[1])
            self.save_library()

    def library_delete(self):
        cur = self._library_current()
        if cur and QMessageBox.question(self, T("Löschen"), T("„{name}“ löschen?").format(name=cur[0])) \
                == QMessageBox.StandardButton.Yes:
            self.library = [(n, a) for n, a in self.library if n != cur[0]]
            self.save_library()

    def library_import(self):
        path, _ = QFileDialog.getOpenFileName(self, T("Importieren …"), os.path.expanduser("~"), "JSON (*.json)")
        if not path:
            return
        try:
            self.library, n = macropad_library.import_file(self.library, path)
        except ValueError as e:
            QMessageBox.warning(self, T("Fehler"), str(e))
            return
        self.save_library()
        self._set_status(T("{n} Einträge importiert.").format(n=n))

    def library_export(self):
        path, _ = QFileDialog.getSaveFileName(self, T("Exportieren …"),
                                              os.path.expanduser("~/macropad-library.json"), "JSON (*.json)")
        if path:
            try:
                macropad_library.export(path, self.library)
            except OSError as e:
                QMessageBox.warning(self, T("Fehler"), str(e))
