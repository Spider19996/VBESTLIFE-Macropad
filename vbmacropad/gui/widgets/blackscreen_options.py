"""Settings of a black screen key in the key editor: monitor, pointer delay and the key's colours."""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QWidget

from vbmacropad.desktop import blackscreen_common as blackscreen
from vbmacropad.gui.dialogs.live import color_button
from vbmacropad.i18n import T

ON, OFF = (255, 0, 0), (0, 255, 0)              # key colours offered at first: while on, while off


class BlackScreenOptions(QWidget):
    changed = pyqtSignal()                      # the user changed something: store the key again

    def __init__(self, parent=None):
        super().__init__(parent)
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.monitor = QComboBox()
        self.monitor.currentIndexChanged.connect(self.changed)
        form.addRow(T("Monitor:"), self.monitor)
        self.delay = QDoubleSpinBox()
        self.delay.setRange(blackscreen.DELAY[0], blackscreen.DELAY[1])
        self.delay.setSingleStep(0.5)
        self.delay.setDecimals(1)
        self.delay.setSuffix(" s")
        self.delay.setValue(blackscreen.DELAY[2])
        self.delay.setToolTip(T("So lange darf die Maus stillstehen, bevor der Mauszeiger ausgeblendet wird."))
        self.delay.editingFinished.connect(self.changed)
        form.addRow(T("Zeiger ausblenden nach:"), self.delay)
        # the key's colour while the screen is black and while it is not, each on its own
        self.lights = []
        for text, rgb in ((T("Taste leuchtet, solange das Bild an ist:"), ON),
                          (T("Taste leuchtet, solange das Bild aus ist:"), OFF)):
            box = QCheckBox(text)
            box.setToolTip(T("Ohne Häkchen zeigt die Taste ihr normales Licht."))
            button = color_button(rgb, lambda _rgb: self.changed.emit(), self)
            box.toggled.connect(lambda on, b=button: (b.setEnabled(on), self.changed.emit()))
            button.setEnabled(False)
            row = QHBoxLayout()
            row.addWidget(box, 1)
            row.addWidget(button)
            form.addRow(row)
            self.lights.append((box, button))

    def show_value(self, stored=blackscreen.TOGGLE):
        """Show a stored value; the monitor list holds the monitors connected now."""
        monitor, delay, colors = blackscreen.parse(stored)
        boxes = [box for box, _b in self.lights]
        for w in [self.monitor] + boxes:
            w.blockSignals(True)
        self.monitor.clear()
        self.monitor.addItem(T("Monitor mit der Maus"), "")
        self.monitor.addItem(T("Alle Monitore"), blackscreen.ALL)
        for screen in QGuiApplication.screens():
            model = screen.model() or screen.name()
            self.monitor.addItem(f"{model} ({screen.name()})", model)
        if self.monitor.findData(monitor) < 0:          # not connected right now
            self.monitor.addItem(monitor, monitor)
        self.monitor.setCurrentIndex(self.monitor.findData(monitor))
        self.delay.setValue(delay)
        for (box, button), rgb, default in zip(self.lights, colors or (None, None), (ON, OFF)):
            box.setChecked(bool(rgb))
            button.setEnabled(bool(rgb))
            button.paint(rgb or default)
        for w in [self.monitor] + boxes:
            w.blockSignals(False)

    def value(self):
        colors = tuple(button.value if box.isChecked() else None for box, button in self.lights)
        return blackscreen.value(self.monitor.currentData() or "", round(self.delay.value(), 1), colors)
