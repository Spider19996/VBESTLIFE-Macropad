"""Above the function list: for which kind of press the function is chosen, and how it behaves."""
from PyQt6.QtCore import (pyqtSignal)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QCheckBox, QSpinBox,
                             QPushButton)

from vbmacropad.gui.common import icon

from vbmacropad import core as c
from vbmacropad.core import extras
from vbmacropad.i18n import T

LABELS = {"press": "Drücken", "hold": "Gedrückt halten", "double": "Doppelklick",
          "combo": "Zusammen mit zweiter Taste", "turned": "Drehen bei gedrücktem Knopf"}


class TriggerBar(QWidget):
    chosen = pyqtSignal(str, int)                   # trigger, second key (combo only, else 0)
    options_changed = pyqtSignal(int, int)          # option flags, repeat pause in 10 ms
    delete_requested = pyqtSignal()                 # remove the function that is shown

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        row = QHBoxLayout()
        row.addWidget(QLabel(T("Gilt beim:")))
        self.trigger = QComboBox()
        self.trigger.activated.connect(lambda _i: self._picked(self.trigger.currentData(), 0))
        row.addWidget(self.trigger, 1)
        self.partner = QComboBox()
        self.partner.activated.connect(lambda _i: self._picked("combo", self.partner.currentData()))
        row.addWidget(self.partner, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addStretch()
        self.delete_button = QPushButton(icon("edit-delete"), T("Belegung löschen"))
        self.delete_button.setToolTip(T("Löscht die Funktion, die gerade angezeigt wird. Auf das Makropad kommt es mit "
                                        "„Anwenden“."))
        self.delete_button.clicked.connect(lambda _c=False: self.delete_requested.emit())
        row.addWidget(self.delete_button)
        lay.addLayout(row)
        self.options = QWidget()
        row = QHBoxLayout(self.options)
        row.setContentsMargins(0, 0, 0, 0)
        self.repeat = QCheckBox(T("Wiederholen"))
        self.repeat.setToolTip(T("Solange die Taste gedrückt ist, wird die Funktion immer wieder ausgeführt."))
        self.every = QSpinBox()
        self.every.setRange(30, 2550)
        self.every.setSingleStep(10)
        self.every.setSuffix(" ms")
        self.every.setKeyboardTracking(False)
        self.every.setToolTip(T("Pause zwischen zwei Wiederholungen"))
        self.toggle = QCheckBox(T("Ein/Aus"))
        self.toggle.setToolTip(T("Einmal drücken schaltet ein, noch einmal drücken wieder aus. Mit „Wiederholen“ "
                                 "läuft die Funktion dazwischen immer weiter."))
        for widget in (self.repeat, self.every, self.toggle):
            row.addWidget(widget)
        row.addStretch()
        lay.addWidget(self.options)
        self.repeat.clicked.connect(lambda _on: self._options())
        self.toggle.clicked.connect(lambda _on: self._options())
        self.every.valueChanged.connect(lambda _v: self._options())

    def set_delete(self, text, enabled):
        """What the button removes, in words, and whether there is anything to remove."""
        self.delete_button.setText(text)
        self.delete_button.setEnabled(enabled)

    def _picked(self, trigger, partner):
        self.chosen.emit(trigger, partner or 0)

    def _options(self):
        flags = (extras.REPEAT if self.repeat.isChecked() else 0) | (extras.TOGGLE if self.toggle.isChecked() else 0)
        self.options_changed.emit(flags, round(self.every.value() / 10))

    def show_state(self, setup, layer, key, trigger, partner):
        """`partner` = chosen second key of a combination (0 = none chosen yet)."""
        available = setup.timing is not None
        self.setEnabled(available)
        self.setToolTip("" if available else T("Braucht die Custom-Firmware."))
        used = {t for (n, k, t, _p) in setup.extras if n == layer and k == key and t != "combo"}
        partners = {}
        for (n, k, t, p) in setup.extras:
            if n == layer and t == "combo" and key in (k, p):
                partners[p if k == key else k] = True
        if partners:
            used.add("combo")
        self.trigger.clear()
        for name in ("press", *extras.triggers_of(key)):
            self.trigger.addItem(T(LABELS[name]) + ("  ●" if name in used else ""), name)
        self.trigger.setCurrentIndex(max(self.trigger.findData(trigger), 0))
        self.partner.setVisible(trigger == "combo")
        if trigger == "combo":
            self.partner.clear()
            self.partner.addItem(T("Taste wählen …"), 0)
            for other in [*range(1, c.N_KEYS + 1), c.BUTTON_KEY]:
                if other != key and "combo" in extras.triggers_of(other):
                    self.partner.addItem(c.key_label(other) + ("  ●" if other in partners else ""), other)
            self.partner.setCurrentIndex(max(self.partner.findData(partner), 0))
        self.options.setVisible(trigger == "press" and "turned" not in extras.triggers_of(key))
        flags, every = setup.options.get((layer, key), (0, 10))
        for widget, value in ((self.repeat, bool(flags & extras.REPEAT)), (self.toggle, bool(flags & extras.TOGGLE))):
            widget.setChecked(value)
        self.every.blockSignals(True)
        self.every.setValue((every or 10) * 10)
        self.every.blockSignals(False)
        self.every.setEnabled(bool(flags & extras.REPEAT))
