"""Effect and start animation settings."""
from PyQt6.QtGui import (QColor)
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QComboBox, QDialog, QFormLayout, QCheckBox,
    QColorDialog, QSpinBox)

from vbmacropad import core as c
from vbmacropad.i18n import T
from vbmacropad.gui.common import icon
from vbmacropad.gui.tabs.light import rgb_hex
from vbmacropad.gui.dialogs.basic import hint


# ---------------------------------------------------------------- main window
class FxDialog(QDialog):
    """Settings of one light effect (for this effect on all layers). Changes are shown on the macropad right
    away and written with "Apply" of the main window."""

    def __init__(self, window, mode):
        super().__init__(window)
        self.window, self.mode = window, mode
        self.setWindowTitle(T("Effekt: {name}").format(name=T(c.LIGHT_MODE_NAMES[mode])))
        self.setToolTip(T("Gilt für diesen Effekt auf allen Ebenen."))
        form = QFormLayout(self)
        self.spins = {}

        def spin(name, label, low, high, special, suffix=""):
            box = QSpinBox()
            box.setRange(low, high)
            box.setSuffix(suffix)
            box.setSpecialValueText(special)                   # shown for 0 = default
            box.setKeyboardTracking(False)
            box.valueChanged.connect(lambda v, n=name: self.store({n: v}))
            form.addRow(label, box)
            self.spins[name] = box

        if mode in c.FX_HAS_SPEED:
            spin("speed", T("Tempo:"), 0, 10, T("Standard"))
        if mode in c.FX_SIZE_LABEL:
            spin("size", T(c.FX_SIZE_LABEL[mode]), 0, 10, T("Standard"))
        spin("bright", T("Helligkeit:"), 0, 100, "100 %", " %")
        self.color_mode = self.color_button = self.color_label = self.reverse = None
        if mode in c.FX_HAS_COLOR:
            self.color_mode = QComboBox()
            for i, text in enumerate(("Tastenfarben", "Eine Farbe", "Regenbogen")):
                self.color_mode.addItem(T(text), i)
            self.color_mode.activated.connect(lambda _i: self.choose_color_mode(self.color_mode.currentData()))
            form.addRow(T("Farbe:"), self.color_mode)
            self.color_button = QPushButton()
            self.color_button.clicked.connect(self.pick_color)
            self.color_label = QLabel("")
            form.addRow(self.color_label, self.color_button)
        if mode in c.FX_HAS_REVERSE:
            self.reverse = QCheckBox(T("Andere Richtung"))
            self.reverse.clicked.connect(lambda on: self.store({"reverse": int(on)}))
            form.addRow(self.reverse)
        row = QHBoxLayout()
        test = QPushButton(icon("media-playback-start"), T("Testen"))
        test.clicked.connect(self.preview)
        row.addWidget(test)
        reset = QPushButton(icon("edit-undo"), T("Werkswerte"))
        reset.clicked.connect(lambda: self.store(c.FX_DEFAULTS))
        row.addWidget(reset)
        row.addStretch()
        close = QPushButton(T("Schließen"))
        close.clicked.connect(self.close)
        row.addWidget(close)
        form.addRow(row)
        self.status = hint("")
        form.addRow(self.status)
        self.show_values()

    def show_values(self):
        v = self.values
        for name, box in self.spins.items():
            box.blockSignals(True)
            box.setValue(v[name])
            box.blockSignals(False)
        if self.reverse:
            self.reverse.setChecked(bool(v["reverse"]))
        if self.color_mode:
            self.color_mode.setCurrentIndex(max(self.color_mode.findData(v["color"]), 0))
            rgb = rgb_hex((v["red"], v["green"], v["blue"]))
            self.color_button.setText(rgb)
            self.color_button.setStyleSheet(f"background-color: {rgb}; color: "
                                            + ("black" if v["red"] + v["green"] * 2 + v["blue"] > 500 else "white"))
            for widget in (self.color_label, self.color_button):
                widget.setVisible(v["color"] == 1)
        self.adjustSize()

    def choose_color_mode(self, mode):
        changes = {"color": mode}
        if mode == 1 and not any(self.values[k] for k in ("red", "green", "blue")):
            changes.update(red=255, green=255, blue=255)        # black would leave the keys dark
        self.store(changes)

    def pick_color(self):
        col = QColorDialog.getColor(QColor(self.values["red"], self.values["green"], self.values["blue"]), self)
        if col.isValid():
            self.store({"red": col.red(), "green": col.green(), "blue": col.blue()})

    def numbers(self):
        return {name: c.FX_BASE + self.mode * 8 + nr for name, nr in c.FX_FIELDS.items()}

    @property
    def values(self):
        found = self.window.doc.edit.settings
        return {name: found.get(nr, c.FX_DEFAULTS[name]) for name, nr in self.numbers().items()}

    def store(self, changes):
        numbers = self.numbers()
        changes = {k: v for k, v in changes.items() if self.values.get(k) != v}
        if not changes:
            return
        self.window.change_settings({numbers[k]: v for k, v in changes.items()})
        self.status.setText(T("Wird mit „Anwenden“ ins Makropad geschrieben."))
        self.preview()
        self.show_values()

    def preview(self):
        found = self.window.doc.edit.settings
        values = {nr: found[nr] for nr in self.numbers().values() if nr in found}
        colors = self.window.light_edit[self.window.layer][1]
        self.window.try_settings(values, lambda pad: pad.preview_light(self.mode, colors), 8)


class AnimDialog(QDialog):
    """Start animation: changes are shown once on the macropad and written with "Apply" of the main window."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle(T("Startanimation"))
        form = QFormLayout(self)
        self.enabled = QCheckBox(T("Beim Einstecken abspielen"))
        form.addRow(self.enabled)
        self.pattern = QComboBox()
        for i, text in enumerate(("Diagonal", "Spaltenweise", "Reihenweise", "Von der Mitte", "Taste für Taste")):
            self.pattern.addItem(T(text), i)
        form.addRow(T("Muster:"), self.pattern)
        self.speed = QSpinBox()
        self.speed.setRange(20, 300)
        self.speed.setSingleStep(10)
        self.speed.setSuffix(" ms")
        self.speed.setToolTip(T("Zeit je Schritt der Welle: kleiner = schneller"))
        form.addRow(T("Tempo (je Schritt):"), self.speed)
        self.tail = QSpinBox()
        self.tail.setRange(0, 6)
        form.addRow(T("Nachleuchten:"), self.tail)
        self.runs = QSpinBox()
        self.runs.setRange(1, 10)
        self.runs.setToolTip(T("Wie oft die Welle über die Tasten läuft, abwechselnd hin und zurück: "
                               "1 = nur hin, 2 = hin und zurück, 3 = hin, zurück, hin …"))
        form.addRow(T("Läufe (hin und her):"), self.runs)
        self.bright = QSpinBox()
        self.bright.setRange(5, 100)
        self.bright.setSingleStep(5)
        self.bright.setSuffix(" %")
        form.addRow(T("Helligkeit:"), self.bright)
        self.color_mode = QComboBox()
        for i, text in enumerate(("Tastenfarben", "Eine Farbe", "Regenbogen")):
            self.color_mode.addItem(T(text), i)
        form.addRow(T("Farbe:"), self.color_mode)
        self.color_button = QPushButton()
        self.color_button.clicked.connect(self.pick_color)
        self.color_label = QLabel("")
        form.addRow(self.color_label, self.color_button)
        row = QHBoxLayout()
        play = QPushButton(icon("media-playback-start"), T("Abspielen"))
        play.clicked.connect(self.play)
        row.addWidget(play)
        reset = QPushButton(icon("edit-undo"), T("Werkswerte"))
        reset.clicked.connect(lambda: self.store(c.ANIM_DEFAULTS))
        row.addWidget(reset)
        row.addStretch()
        close = QPushButton(T("Schließen"))
        close.clicked.connect(self.close)
        row.addWidget(close)
        form.addRow(row)
        self.status = hint("")
        form.addRow(self.status)
        self.show_values()
        self.enabled.clicked.connect(lambda on: self.store({"enabled": int(on)}))
        self.pattern.activated.connect(lambda _i: self.store({"pattern": self.pattern.currentData()}))
        self.color_mode.activated.connect(lambda _i: self.store({"color": self.color_mode.currentData()}))
        for box, name, scale in ((self.speed, "speed", 10), (self.tail, "tail", 1), (self.runs, "runs", 1),
                                 (self.bright, "bright", 1)):
            box.setKeyboardTracking(False)                  # store finished input only, not every digit
            box.valueChanged.connect(lambda v, n=name, f=scale: self.store({n: max(round(v / f), 0)}))

    def show_values(self):
        v = self.values
        widgets = (self.enabled, self.speed, self.tail, self.runs, self.bright)
        for w in widgets:
            w.blockSignals(True)
        self.enabled.setChecked(bool(v["enabled"]))
        self.speed.setValue(v["speed"] * 10)
        self.tail.setValue(v["tail"])
        self.runs.setValue(v["runs"] or 2)
        self.bright.setValue(v["bright"])
        for w in widgets:
            w.blockSignals(False)
        self.pattern.setCurrentIndex(max(self.pattern.findData(v["pattern"]), 0))
        self.color_mode.setCurrentIndex(max(self.color_mode.findData(v["color"]), 0))
        rgb = rgb_hex((v["red"], v["green"], v["blue"]))
        self.color_button.setText(rgb)
        self.color_button.setStyleSheet(f"background-color: {rgb}; color: "
                                        + ("black" if v["red"] + v["green"] * 2 + v["blue"] > 500 else "white"))
        for widget in (self.color_label, self.color_button):    # only "one colour" has a colour to choose
            widget.setVisible(v["color"] == 1)
        self.adjustSize()

    def pick_color(self):
        col = QColorDialog.getColor(QColor(self.values["red"], self.values["green"], self.values["blue"]), self)
        if col.isValid():
            self.store({"red": col.red(), "green": col.green(), "blue": col.blue()})

    @property
    def values(self):
        found = self.window.doc.edit.settings
        return {name: found.get(nr, c.ANIM_DEFAULTS[name]) for name, nr in c.ANIM_NUMBERS.items()}

    def store(self, changes):
        changes = {k: v for k, v in changes.items() if self.values.get(k) != v}
        if not changes:
            return
        self.window.change_settings({c.ANIM_NUMBERS[k]: v for k, v in changes.items()})
        self.status.setText(T("Wird mit „Anwenden“ ins Makropad geschrieben."))
        if set(changes) != {"enabled"}:
            self.play()
        self.show_values()

    def play(self):
        found = self.window.doc.edit.settings
        values = {nr: found[nr] for nr in c.ANIM_NUMBERS.values() if nr in found}
        values.pop(c.SETTING_BOOT_ANIM, None)               # switching it on only counts when written
        self.window.try_settings(values, lambda pad: pad.play_animation(), 12)


class LatchDialog(QDialog):
    """Keys with "on/off" light up while they are on. Changes are shown on a key right away and written with
    "Apply" of the main window."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle(T("Einrastende Tasten"))
        form = QFormLayout(self)
        form.addRow(hint(T("Eine Taste mit „Ein/Aus“ (bei „Gilt beim: Drücken“) leuchtet, solange sie eingeschaltet "
                           "ist, egal welcher Lichteffekt läuft.")))
        self.enabled = QCheckBox(T("Dauerhaft leuchten"))
        form.addRow(self.enabled)
        self.color_mode = QComboBox()
        for i, text in enumerate(("Weiß", "Eigene Farbe")):
            self.color_mode.addItem(T(text), i)
        form.addRow(T("Farbe:"), self.color_mode)
        self.color_button = QPushButton()
        self.color_button.clicked.connect(self.pick_color)
        self.color_label = QLabel("")
        form.addRow(self.color_label, self.color_button)
        self.bright = QSpinBox()
        self.bright.setRange(5, 100)
        self.bright.setSingleStep(5)
        self.bright.setSuffix(" %")
        form.addRow(T("Helligkeit:"), self.bright)
        row = QHBoxLayout()
        reset = QPushButton(icon("edit-undo"), T("Werkswerte"))
        reset.clicked.connect(lambda: self.store(c.LATCH_DEFAULTS))
        row.addWidget(reset)
        row.addStretch()
        close = QPushButton(T("Schließen"))
        close.clicked.connect(self.close)
        row.addWidget(close)
        form.addRow(row)
        self.status = hint("")
        form.addRow(self.status)
        self.show_values()
        self.enabled.clicked.connect(lambda on: self.store({"off": int(not on)}))
        self.color_mode.activated.connect(self.mode_chosen)
        self.bright.setKeyboardTracking(False)
        self.bright.valueChanged.connect(lambda v: self.store({"bright": 0 if v >= 100 else v}))

    @property
    def values(self):
        found = self.window.doc.edit.settings
        return {name: found.get(nr, c.LATCH_DEFAULTS[name]) for name, nr in c.LATCH_NUMBERS.items()}

    def show_values(self):
        v = self.values
        for w in (self.enabled, self.bright):
            w.blockSignals(True)
        self.enabled.setChecked(not v["off"])
        self.bright.setValue(v["bright"] or 100)
        for w in (self.enabled, self.bright):
            w.blockSignals(False)
        self.color_mode.setCurrentIndex(max(self.color_mode.findData(min(v["color"], 1)), 0))
        rgb = rgb_hex((v["red"], v["green"], v["blue"]))
        self.color_button.setText(rgb)
        self.color_button.setStyleSheet(f"background-color: {rgb}; color: "
                                        + ("black" if v["red"] + v["green"] * 2 + v["blue"] > 500 else "white"))
        for widget in (self.color_label, self.color_button):
            widget.setVisible(v["color"] == 1)
        for widget in (self.color_mode, self.color_label, self.color_button, self.bright):
            widget.setEnabled(not v["off"])
        self.adjustSize()

    def mode_chosen(self, _index):
        changes = {"color": self.color_mode.currentData()}
        v = self.values
        if changes["color"] == 1 and not (v["red"] or v["green"] or v["blue"]):      # nothing stored yet: not black
            changes.update({"red": 0, "green": 255, "blue": 0})
        self.store(changes)

    def pick_color(self):
        v = self.values
        col = QColorDialog.getColor(QColor(v["red"], v["green"], v["blue"]), self)
        if col.isValid():
            self.store({"red": col.red(), "green": col.green(), "blue": col.blue()})

    def store(self, changes):
        changes = {k: v for k, v in changes.items() if self.values.get(k) != v}
        if not changes:
            return
        self.window.change_settings({c.LATCH_NUMBERS[k]: v for k, v in changes.items()})
        self.status.setText(T("Wird mit „Anwenden“ ins Makropad geschrieben."))
        self.show_values()
        self.preview()

    def preview(self):
        """Light the selected key for a moment the way a latched key will look (not stored)."""
        v = self.values
        if v["off"]:
            return
        rgb = (v["red"], v["green"], v["blue"]) if v["color"] == 1 else (255, 255, 255)
        level = v["bright"] or 100
        shown = tuple(part * level // 100 for part in rgb)
        key = self.window.key if 1 <= self.window.key <= c.N_LEDS else 1
        if self.window.with_macropad(lambda pad: (pad.live_led(key, shown, 4), True)[1]):
            self.window._set_status(T("Vorschau auf dem Makropad (noch nicht gespeichert)."))

