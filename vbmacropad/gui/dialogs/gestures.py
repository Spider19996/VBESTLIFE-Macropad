"""Times of the gestures, behaviour of the knobs and what the extra memory is used for."""
from PyQt6.QtWidgets import (QCheckBox, QVBoxLayout, QHBoxLayout, QGroupBox, QLabel, QPushButton, QComboBox, QDialog,
    QFormLayout, QSpinBox, QProgressBar, QTreeWidget, QTreeWidgetItem, QHeaderView)

from vbmacropad import core as c
from vbmacropad.core import extras
from vbmacropad.i18n import T
from vbmacropad.storage import layer_names
from vbmacropad.desktop import kde
from vbmacropad.gui.common import icon
from vbmacropad.gui.widgets.triggers import LABELS


def describe_record(setup, ident):
    """(where, what) of one entry of the extra memory."""
    layer, key, number, arg = ident
    where = f"{layer_names.title(layer)}, {c.key_label(key)}"
    if number == extras.MORE:
        return where, T("Fortsetzung einer langen Tastenfolge")
    if number == extras.OPTIONS:
        return where, T("Wiederholen / Ein/Aus")
    name = next(n for n, v in extras.TRIGGERS.items() if v == number)
    if name == "combo":
        where += f" + {c.key_label(arg)}"
    action = setup.extras.get((layer, key, name, arg))
    return where, f"{T(LABELS[name])}: {action.describe() if action else ''}"


class GestureDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle(T("Gesten und Regler"))
        self.setMinimumWidth(560)
        root = QVBoxLayout(self)

        box = QGroupBox(T("Zeiten"))
        form = QFormLayout(box)
        self.hold, self.double = QSpinBox(), QSpinBox()
        for spin, label, low in ((self.hold, T("Gedrückt halten ab:"), 100), (self.double, T("Doppelklick innerhalb:"), 100)):
            spin.setRange(low, 2550)
            spin.setSingleStep(10)
            spin.setSuffix(" ms")
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(lambda _v: self.store_timing())
            form.addRow(label, spin)
        root.addWidget(box)

        box = QGroupBox(T("Drehregler"))
        form = QFormLayout(box)
        self.steps = []
        row = QHBoxLayout()
        for knob, step in enumerate(kde.knob_steps()):
            spin = QSpinBox()
            spin.setRange(*kde.STEP_RANGE)
            spin.setPrefix(T("Regler {n}: ").format(n=knob + 1))
            spin.setSuffix(" %")
            spin.setKeyboardTracking(False)
            spin.setValue(step)
            spin.setToolTip(T("Lauter/Leiser auf diesem Regler (auch Mikrofon und andere Ausgabe). Für die "
                              "Lautstärketasten gibt es in KDE nur einen Wert für alle. Wird auf dem PC "
                              "gespeichert; geänderte Tasten mit „Anwenden“ schreiben."))
            spin.valueChanged.connect(lambda v, k=knob: self.store_step(k, v))
            row.addWidget(spin)
            self.steps.append(spin)
        row.addStretch()
        form.addRow(T("Lautstärke je Schritt:"), row)
        row = QHBoxLayout()
        for knob, on in enumerate(kde.knob_snap()):
            box_ = QCheckBox(T("Regler {n}").format(n=knob + 1))
            box_.setChecked(on)
            box_.setEnabled(kde.available() and not window.demo)
            box_.setToolTip(T("Lauter/Leiser auf diesem Regler springt zuerst auf das nächste Vielfache der "
                              "Schrittweite (43 % → 45 % oder 40 %). Die anderen Regler und Tasten bleiben, wie "
                              "sie sind. Mit „Anwenden“ ins Makropad schreiben."))
            box_.clicked.connect(lambda on, k=knob: self.store_snap(k, on))
            row.addWidget(box_)
        row.addStretch()
        form.addRow(T("Auf glatte Schritte einrasten:"), row)
        self.acceleration = QComboBox()
        for level, text in enumerate((T("aus"), T("leicht (2-fach)"), T("mittel (3-fach)"), T("stark (5-fach)"))):
            self.acceleration.addItem(text, level)
        self.acceleration.setToolTip(T("Schnelles Drehen zählt mehrfach, zum Beispiel für die Lautstärke."))
        self.acceleration.activated.connect(lambda _i: self.store_knobs())
        form.addRow(T("Schneller bei schnellem Drehen:"), self.acceleration)
        root.addWidget(box)

        box = QGroupBox(T("Zusatzspeicher im Makropad"))
        column = QVBoxLayout(box)
        self.bar = QProgressBar()
        self.bar.setRange(0, c.POOL_SIZE)
        column.addWidget(self.bar)
        self.entries = QTreeWidget()
        self.entries.setHeaderLabels([T("Wo"), T("Was"), T("Byte")])
        self.entries.setRootIsDecorated(False)
        self.entries.setAlternatingRowColors(True)
        self.entries.header().setStretchLastSection(False)
        self.entries.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for number in (0, 2):
            self.entries.header().setSectionResizeMode(number, QHeaderView.ResizeMode.ResizeToContents)
        self.entries.setMinimumHeight(160)
        column.addWidget(self.entries)
        remove = QPushButton(icon("edit-delete"), T("Gewählten Eintrag entfernen"))
        remove.clicked.connect(lambda _c=False: self.remove())
        column.addWidget(remove)
        root.addWidget(box)

        row = QHBoxLayout()
        note = QLabel(T("Wird mit „Anwenden“ ins Makropad geschrieben."))
        note.setEnabled(False)
        row.addWidget(note, 1)
        close = QPushButton(T("Schließen"))
        close.clicked.connect(self.close)
        row.addWidget(close)
        root.addLayout(row)
        self.show_values()

    def show_values(self):
        setup = self.window.doc.edit
        hold, double = setup.timing or extras.DEFAULT_TIMING
        for spin, value in ((self.hold, hold * 10), (self.double, double * 10)):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
        stored = setup.settings.get(c.SETTING_KNOBS, 0)
        bits = stored - 100 if 100 <= stored < 132 else 0
        self.acceleration.setCurrentIndex(bits >> 3)
        used = extras.used_bytes(setup)
        self.bar.setValue(min(used, c.POOL_SIZE))
        self.bar.setFormat(T("{used} von {total} Byte belegt").format(used=used, total=c.POOL_SIZE))
        self.entries.clear()
        found = extras.records(setup)
        for ident, record in sorted(found.items(), key=lambda item: -len(item[1])):    # biggest first
            where, what = describe_record(setup, ident)
            item = QTreeWidgetItem([where, what, str(len(record))])
            item.setData(0, 0x100, ident)
            self.entries.addTopLevelItem(item)

    def store_timing(self):
        if self.window.doc.edit.timing:
            self.window.doc.edit.timing = (round(self.hold.value() / 10), round(self.double.value() / 10))
            self.window.refresh()

    def store_knobs(self):
        bits = self.acceleration.currentData() << 3        # no reversed direction: swap the keys instead
        self.window.change_settings({c.SETTING_KNOBS: 100 + bits})

    def store_snap(self, knob, on):
        kde.set_knob_snap(knob, on)
        self.window.apply_knob_steps()

    def store_step(self, knob, value):
        kde.set_knob_step(knob, value)
        self.window.apply_knob_steps()

    def remove(self):
        item = self.entries.currentItem()
        if not item:
            return
        layer, key, number, arg = item.data(0, 0x100)
        setup = self.window.doc.edit
        if number == extras.MORE:                           # cut the long sequence down to the key record
            action = setup.keys[layer][key - 1]
            while len(action.entries()) > c.MAX_ENTRIES:
                action.chords.pop()
        elif number == extras.OPTIONS:
            setup.options.pop((layer, key), None)
        else:
            name = next(n for n, v in extras.TRIGGERS.items() if v == number)
            setup.extras.pop((layer, key, name, arg), None)
        self.window.editor.load(self.window.action_at(self.window.key))
        self.window.refresh()
        self.show_values()
