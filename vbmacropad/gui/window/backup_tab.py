"""Main window: backup tab."""
import os
import subprocess

from PyQt6.QtCore import (Qt)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QListWidget,
    QGroupBox)

from vbmacropad.i18n import T
from vbmacropad.gui.common import icon
from vbmacropad.gui.dialogs.basic import hint
from vbmacropad.storage import folders


class BackupTab:
    """Part of the main window."""

    def _backup_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(hint(T("Vor jedem Schreiben wird der alte Zustand gesichert. "
                             "Eine geladene Sicherung wird erst mit „Anwenden“ ins Makropad geschrieben.")))
        row = QHBoxLayout()
        self.backup_list = QListWidget()
        self.backup_list.itemDoubleClicked.connect(lambda it: self.load_into_window(
            os.path.join(folders.backup_dir(), it.data(Qt.ItemDataRole.UserRole))))
        row.addWidget(self.backup_list, 1)
        buttons = QVBoxLayout()
        for text, ico, fn in (
                (T("Sicherung laden"), "document-revert", lambda: self.backup_list.currentItem() and
                 self.load_into_window(os.path.join(folders.backup_dir(), self.backup_list.currentItem().data(Qt.ItemDataRole.UserRole)))),
                (T("Datei importieren …"), "document-import", self.import_file),
                (T("Datei exportieren …"), "document-export", self.export_file),
                (T("Ordner öffnen"), "folder-open", lambda: subprocess.Popen(["xdg-open", folders.backup_dir()]))):
            b = QPushButton(icon(ico), text)
            b.clicked.connect(fn)
            buttons.addWidget(b)
        buttons.addStretch()
        row.addLayout(buttons)
        lay.addLayout(row)
        box = QGroupBox(T("Alle Ebenen zurücksetzen"))
        row = QHBoxLayout(box)
        for text, ico, fn in ((T("Alle Tasten leeren …"), "edit-clear-all", self.clear_all),
                              (T("Alles auf Werkszustand …"), "edit-undo", self.factory_all)):
            b = QPushButton(icon(ico), text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addWidget(box)
        self.fill_backups()
        return w
