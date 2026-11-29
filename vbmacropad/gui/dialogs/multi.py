"""Several actions on one key."""
import os

from PyQt6.QtCore import (Qt)
from PyQt6.QtWidgets import (QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox, QLabel, QPushButton, QComboBox,
    QLineEdit, QFileDialog, QDialog, QDialogButtonBox, QStackedWidget, QSizePolicy, QListWidget, QCompleter)

from vbmacropad.desktop import kde
from vbmacropad.i18n import T
from vbmacropad.gui.common import icon
from vbmacropad.gui.dialogs.basic import hint, tool_button


class ErrorLabel(QLabel):
    """Only takes space while there is a message."""

    def __init__(self):
        super().__init__()
        self.hide()

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))

    def clear(self):
        self.setText("")


# ---------------------------------------------------------------- several actions on one key
class MultiDialog(QDialog):
    """The list of actions one key starts, from top to bottom."""

    def __init__(self, parent, steps, name):
        super().__init__(parent)
        self.setWindowTitle(T("Mehrere Aktionen"))
        self.steps = list(steps)
        lay = QVBoxLayout(self)
        lay.addWidget(hint(T("Die Aktionen werden der Reihe nach ausgeführt. „Warten“ lässt einem Programm "
                             "Zeit, bevor es weitergeht.")))
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.setAlternatingRowColors(True)
        row.addWidget(self.list, 1)
        side = QVBoxLayout()
        for text, ico, fn in ((T("Nach oben"), "go-up", lambda: self.move(-1)),
                              (T("Nach unten"), "go-down", lambda: self.move(1)),
                              (T("Entfernen"), "list-remove", self.remove)):
            b = QPushButton(icon(ico), text)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            side.addWidget(b)
        side.addStretch()
        row.addLayout(side)
        lay.addLayout(row)

        add = QGroupBox(T("Aktion hinzufügen"))
        grid = QGridLayout(add)
        self.kind = QComboBox()
        for key, text in kde.STEP_KINDS:
            self.kind.addItem(T(text), key)
        grid.addWidget(self.kind, 0, 0)
        self.value_stack = QStackedWidget()
        self.program = QComboBox()
        self.program.setEditable(True)
        self.program.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.program.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.program.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.program.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        for label, file in kde.programs():
            self.program.addItem(label, file)
        self.program.setCurrentIndex(-1)
        self.program.lineEdit().setPlaceholderText(T("Programm suchen …"))
        self.value = QLineEdit()
        self.value_stack.addWidget(self.program)
        self.value_stack.addWidget(self.value)
        self.value_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        grid.addWidget(self.value_stack, 0, 1)
        self.browse = tool_button("folder-open", T("Ordner wählen"), "…")
        self.browse.clicked.connect(self._browse)
        grid.addWidget(self.browse, 0, 2)
        self.add_button = QPushButton(icon("list-add"), T("Hinzufügen"))
        self.add_button.clicked.connect(lambda _c=False: self.add())
        grid.addWidget(self.add_button, 0, 3)
        grid.setColumnStretch(1, 1)
        self.error = ErrorLabel()
        self.error.setStyleSheet("color: #d04040")
        grid.addWidget(self.error, 1, 0, 1, 4)
        lay.addWidget(add)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self._kind_changed()

        row = QHBoxLayout()
        row.addWidget(QLabel(T("Name auf der Taste:")))
        self.name = QLineEdit(name)
        self.name.setMaxLength(40)
        self.name.setPlaceholderText(T("freiwillig"))
        row.addWidget(self.name, 1)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(T("Abbrechen"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        for b in bb.buttons():
            b.setAutoDefault(False)
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        lay.addWidget(bb)
        self.add_button.setDefault(True)                    # Enter adds the action, it does not close
        self.resize(640, 460)
        self.show_steps()

    def _kind_changed(self, *_):
        kind = self.kind.currentData()
        self.value_stack.setCurrentWidget(self.program if kind == "program" else self.value)
        self.browse.setVisible(kind == "folder")
        self.value.setPlaceholderText({"url": "example.org", "folder": "~/Downloads", "wait": T("Sekunden, z. B. 2"),
                                       "mqtt": T("Name, z. B. Licht Wohnzimmer"),
                                       "command": T("Befehl, z. B. konsole -e htop")}.get(kind, ""))
        self.value.clear()

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, T("Ordner wählen"), os.path.expanduser("~"))
        if folder:
            self.value.setText(folder)

    def show_steps(self, current=-1):
        self.list.clear()
        for i, (kind, value, name) in enumerate(self.steps, 1):
            shown = f"{T('Programm')}: {name}" if kind == "program" else kde.step_text(kind, value)
            self.list.addItem(f"{i}.  {shown}")
            self.list.item(i - 1).setToolTip(kde.step_text(kind, value))
        self.list.setCurrentRow(current)
        self.ok.setEnabled(bool(self.steps))
        self.add_button.setEnabled(len(self.steps) < kde.MAX_STEPS)

    def add(self):
        kind = self.kind.currentData()
        name = ""
        if kind == "program":
            i = self.program.currentIndex()
            if i < 0 or self.program.currentText() != self.program.itemText(i):
                self.error.setText(T("Bitte ein Programm aus der Liste wählen."))
                return
            value, name = self.program.itemData(i), self.program.itemText(i)
        else:
            value = self.value.text()
        try:
            self.steps.append(kde.normalize_step(kind, value, name))
        except ValueError as e:
            self.error.setText(str(e))
            return
        self.error.clear()
        self.value.clear()
        self.program.setCurrentIndex(-1)
        self.show_steps(len(self.steps) - 1)

    def remove(self):
        i = self.list.currentRow()
        if 0 <= i < len(self.steps):
            del self.steps[i]
            self.show_steps(min(i, len(self.steps) - 1))

    def move(self, by):
        i = self.list.currentRow()
        if 0 <= i < len(self.steps) and 0 <= i + by < len(self.steps):
            self.steps[i], self.steps[i + by] = self.steps[i + by], self.steps[i]
            self.show_steps(i + by)
