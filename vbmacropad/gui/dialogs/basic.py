"""Log, locks, system changes and other small dialogs."""
import os
import subprocess

from PyQt6.QtCore import (Qt, QTimer)
from PyQt6.QtGui import (QFontDatabase)
from PyQt6.QtWidgets import (QApplication, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QToolButton,
    QPlainTextEdit, QMessageBox, QDialog, QDialogButtonBox, QCheckBox, QTreeWidget, QTreeWidgetItem)

from vbmacropad.desktop import kde
from vbmacropad import log as macropad_log
from vbmacropad.desktop import system as macropad_system
from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.gui.common import icon, load_settings, save_setting
from vbmacropad.gui.widgets.functions import LEAF


# ---------------------------------------------------------------- small helpers and dialogs
def hint(text):
    """Dimmed explanation text like in the KDE settings."""
    label = QLabel(text)
    label.setWordWrap(True)
    label.setEnabled(False)
    return label


class PageDialog(QDialog):
    """A page (settings, info) in its own small window."""

    def __init__(self, parent, title, page):
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        lay.addWidget(page)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Close).setText(T("Schließen"))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.setMinimumWidth(460)

    def open_front(self):
        self.show()
        self.raise_()
        self.activateWindow()


def tool_button(icon_name, tip, fallback):
    """Icon-only button; shows a character when the icon theme lacks the icon."""
    b = QToolButton()
    b.setIcon(icon(icon_name))
    if b.icon().isNull():
        b.setText(fallback)
    b.setToolTip(tip)
    return b


# ---------------------------------------------------------------- log window
def open_folder(path):
    try:
        subprocess.Popen(["xdg-open", path])
    except OSError as e:
        log.warning("Ordner öffnen: %s", e)


class LogDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Log")
        lay = QVBoxLayout(self)
        self.crash_label = QLabel(T("⚠ Der letzte Lauf des Programms endete unsauber (Absturz?). "
                                    "Details stehen im Absturzbericht."))
        self.crash_label.setWordWrap(True)
        self.crash_label.setStyleSheet("color: #da4453; font-weight: bold;")
        self.crash_label.setVisible(macropad_log.previous_crash)
        lay.addWidget(self.crash_label)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        for text, ico, fn in ((T("Aktualisieren"), "view-refresh", self.refresh),
                              (T("Kopieren"), "edit-copy", self.copy),
                              (T("Absturzbericht …"), "dialog-warning", self.show_crash),
                              (T("Log leeren"), "edit-clear", self.clear),
                              (T("Ordner öffnen"), "folder-open", lambda: open_folder(macropad_log.STATE_DIR))):
            b = QPushButton(icon(ico), text)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        row = QHBoxLayout()
        self.problems = QCheckBox(T("Nur Warnungen und Fehler"))
        self.problems.toggled.connect(self.refresh)
        self.auto = QCheckBox(T("Automatisch aktualisieren"))
        self.auto.setChecked(True)
        self.debug = QCheckBox(T("Ausführlich (Debug)"))
        self.debug.setToolTip(T("Schreibt zusätzlich jede Nachricht an das Makropad ins Log. "
                                "Das Log wird dadurch sehr groß."))
        self.debug.setChecked(bool(load_settings().get("debug", False)))
        self.debug.toggled.connect(self.set_debug)
        for w in (self.problems, self.auto, self.debug):
            row.addWidget(w)
        row.addStretch()
        lay.addLayout(row)
        path = hint(T("Logdatei: {p}").format(p=macropad_log.LOG_FILE))
        lay.addWidget(path)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Close).setText(T("Schließen"))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(820, 480)
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.isVisible() and self.auto.isChecked() and self.refresh())
        self.timer.start(2000)

    def refresh(self, *_):
        text = macropad_log.tail(500)
        if self.problems.isChecked():
            text = macropad_log.only_problems(text)
        if text != self.view.toPlainText():
            self.view.setPlainText(text)
            self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().maximum())

    def copy(self):
        QApplication.clipboard().setText(self.view.toPlainText())

    def clear(self):
        if QMessageBox.question(self, "Log", T("Das Log leeren?")) == QMessageBox.StandardButton.Yes:
            macropad_log.clear()
            self.refresh()

    def show_crash(self):
        self.auto.setChecked(False)
        self.view.setPlainText(macropad_log.tail(300, macropad_log.CRASH_FILE)
                               or T("Kein Absturzbericht vorhanden."))

    def set_debug(self, on):
        save_setting("debug", bool(on))
        macropad_log.setup(on)


# ---------------------------------------------------------------- locked key combinations
class LockDialog(QDialog):
    """The 24 combinations the program can use for KDE; ticked ones are locked."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(T("Tastenkombinationen sperren"))
        lay = QVBoxLayout(self)
        lay.addWidget(hint(T("Angehakte Kombinationen benutzt das Programm nie. Nützlich, wenn ein Programm "
                             "selbst ein Kürzel darauf hat, das hier nicht erkannt werden kann.")))
        grid = QGridLayout()
        table, locked = kde.load(), kde.locked()
        used = parent.audio_wanted() if kde.available() else {}
        self.boxes = {}
        rows = (len(kde.LETTERS) + 1) // 2
        for i, letter in enumerate(kde.LETTERS):
            box = QCheckBox(f"Meta+Ctrl+Alt+{letter.upper()}")
            box.setChecked(letter in locked)
            owner = kde.key_owner(letter)
            if letter in used:
                info = kde.entry_name(table[letter])
            elif owner not in ("", kde.COMPONENT):
                info = T("KDE: {owner}").format(owner=owner)
            else:
                info = ""
            note = QLabel(box.fontMetrics().elidedText(info, Qt.TextElideMode.ElideRight, 170))
            note.setToolTip(info)
            note.setEnabled(False)
            col = 0 if i < rows else 2
            grid.addWidget(box, i % rows, col)
            grid.addWidget(note, i % rows, col + 1)
            self.boxes[letter] = box
        grid.setColumnMinimumWidth(1, 175)
        grid.setColumnMinimumWidth(3, 175)
        lay.addLayout(grid)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(T("Abbrechen"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def chosen(self):
        return {letter for letter, box in self.boxes.items() if box.isChecked()}


# ---------------------------------------------------------------- what the program changed
class ChangesDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(T("Änderungen am System"))
        lay = QVBoxLayout(self)
        lay.addWidget(hint(T("Alles, was dieses Programm und sein Installer auf diesem PC anlegen oder ändern. "
                             "Doppelklick öffnet den Ordner. Außerdem werden Tasten und Beleuchtung im Speicher "
                             "des Makropads geändert (nur mit „Anwenden“).")))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([T("Was"), T("Vorhanden"), T("Wo")])
        self.tree.setAlternatingRowColors(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.tree.itemDoubleClicked.connect(lambda it, _c: it.data(0, LEAF) and open_folder(it.data(0, LEAF)))
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        for text, ico, fn in ((T("Aktualisieren"), "view-refresh", self.refresh), (T("Kopieren"), "edit-copy", self.copy)):
            b = QPushButton(icon(ico), text)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            row.addWidget(b)
        row.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Close).setText(T("Schließen"))
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)
        self.resize(980, 560)
        self.refresh()

    def refresh(self):
        self.tree.clear()
        self.items = macropad_system.changes()
        home = os.path.expanduser("~")
        for i in self.items:
            shown = "~" + i["path"][len(home):] if i["path"].startswith(home + "/") else i["path"]
            it = QTreeWidgetItem(self.tree, [i["title"], T("ja") if i["present"] else T("nein"), shown])
            for column in range(3):
                it.setToolTip(column, f"{i['title']}\n{i['path']}\n{i['by']}; {i['removed']}")
            folder = i["path"] if os.path.isdir(i["path"]) else os.path.dirname(i["path"])
            it.setData(0, LEAF, folder)
            for detail in [f"{i['by']}; {i['removed']}"] + i["details"]:
                child = QTreeWidgetItem(it, [detail])
                child.setToolTip(0, detail)
                child.setFirstColumnSpanned(True)
            it.setExpanded(bool(i["details"]))
        self.tree.setColumnWidth(0, 440)
        self.tree.setColumnWidth(1, 80)                  # the path gets the rest, shortened in the middle

    def copy(self):
        QApplication.clipboard().setText(macropad_system.as_text(self.items))
