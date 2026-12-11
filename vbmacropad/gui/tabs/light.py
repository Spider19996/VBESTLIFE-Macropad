"""The lighting tab."""
import re

from PyQt6.QtCore import (Qt, QEvent, pyqtSignal)
from PyQt6.QtGui import (QColor)
from PyQt6.QtWidgets import (QCheckBox, QFrame, QSpinBox, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox, QLabel, QPushButton,
    QToolButton, QComboBox, QMenu, QColorDialog)

from vbmacropad import core as c
from vbmacropad.i18n import T
from vbmacropad.gui.common import icon, load_settings, save_setting
from vbmacropad.gui.widgets.padview import PadView
from vbmacropad.gui.dialogs.basic import tool_button


# ---------------------------------------------------------------- lighting
def rgb_hex(rgb):
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def hex_rgb(text):
    """"#rrggbb" -> (r, g, b), or None."""
    if isinstance(text, str) and re.fullmatch("#[0-9a-fA-F]{6}", text):
        return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))
    return None


def colour_list(value, default):
    """A list of colours from the settings file; anything unusable gives the default."""
    if not isinstance(value, list):
        return list(default)
    return [rgb for rgb in map(hex_rgb, value) if rgb]


def swatch_style(rgb, radius, marked=False):
    text = "#000000" if rgb[0] * 299 + rgb[1] * 587 + rgb[2] * 114 > 128000 else "#ffffff"
    border = "3px solid palette(highlight)" if marked else "1px solid palette(mid)"
    return (f"QToolButton {{ background: {rgb_hex(rgb)}; color: {text}; border: {border}; "
            f"border-radius: {radius}px; }}")


class LightTab(QWidget):
    """Colour of every key and the lighting mode, per layer (the layer is chosen at the bottom).
    Choose a colour once, then click keys (or drag over them) to paint them."""
    changed = pyqtSignal(int, object)                       # mode, colours of the shown layer
    all_layers = pyqtSignal()
    preview = pyqtSignal(int, object)                       # show this effect on the macropad, without saving
    settings = pyqtSignal(int)                              # open the settings of this effect
    idle_chosen = pyqtSignal(int)                           # seconds until the LEDs go off (0 = never)
    pc_chosen = pyqtSignal()                                # one of the two boxes about the PC was clicked
    MAX_FAVORITES, MAX_RECENT = 20, 10
    PER_ROW = 10
    START_FAVORITES = [(255, 0, 0), (255, 128, 0), (255, 220, 0), (0, 255, 0), (0, 255, 200),
                       (0, 128, 255), (0, 0, 255), (150, 0, 255), (255, 255, 255), (0, 0, 0)]

    def __init__(self):
        super().__init__()
        self.mode, self.colors = 0, [(255, 255, 255)] * c.N_LEDS
        settings = load_settings()
        self.brush = hex_rgb(settings.get("light_brush")) or self.START_FAVORITES[5]
        self.favorites = colour_list(settings.get("light_favorites"), self.START_FAVORITES)[:self.MAX_FAVORITES]
        self.recent = colour_list(settings.get("light_recent"), [])[:self.MAX_RECENT]
        self._painting = False
        lay = QHBoxLayout(self)
        lay.setSpacing(14)
        left = QWidget()
        self.grid = QGridLayout(left)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(6)
        left.setToolTip(T("Tasten anklicken oder darüberziehen zum Einfärben, Rechtsklick übernimmt die Farbe einer "
                          "Taste. Geschrieben wird erst mit „Anwenden“."))
        self.tiles = []
        for i in range(c.N_LEDS):
            b = QToolButton()
            b.setFixedSize(60, 60)
            b.setText(str(i + 1))
            b.installEventFilter(self)                      # press and drag paint, right click picks up
            self.tiles.append(b)
        # left: the keys, below them the dialogs with further settings (the window adds their buttons)
        column = QVBoxLayout()
        column.setSpacing(6)
        column.addWidget(left)
        column.addSpacing(8)
        self.device_row = QVBoxLayout()
        self.device_row.setSpacing(6)
        column.addLayout(self.device_row)
        column.addStretch()
        lay.addLayout(column)
        right = QVBoxLayout()
        right.setSpacing(10)

        # 1) the effect of the chosen layer
        box = QGroupBox(T("Effekt dieser Ebene"))
        row = QHBoxLayout(box)
        self.mode_box = QComboBox()
        self.extended = None
        self.set_extended(False)
        self.mode_box.activated.connect(lambda _i: self.choose_mode(self.mode_box.currentData()))
        row.addWidget(self.mode_box, 1)
        self.test_button = QPushButton(icon("media-playback-start"), T("Testen"))
        self.test_button.setToolTip(T("Zeigt den Effekt ein paar Sekunden auf dem Makropad. Gespeichert wird erst mit "
                                      "„Anwenden“."))
        self.test_button.clicked.connect(lambda _c=False: self.preview.emit(self.mode, list(self.colors)))
        self.test_button.setEnabled(False)                      # needs a firmware that can preview
        row.addWidget(self.test_button)
        self.fx_button = tool_button("configure", T("Einstellungen dieses Effekts"), "⚙")
        self.fx_button.clicked.connect(lambda _c=False: self.settings.emit(self.mode))
        self.fx_button.setEnabled(False)
        row.addWidget(self.fx_button)
        b = QPushButton(icon("edit-copy"), T("Auf alle Ebenen übernehmen"))
        b.setToolTip(T("Effekt und Tastenfarben dieser Ebene für alle Ebenen übernehmen"))
        b.clicked.connect(lambda _c=False: self.all_layers.emit())
        row.addWidget(b)
        right.addWidget(box)

        # 2) the key colours
        self.color_box = QGroupBox(T("Tastenfarben"))
        form = QGridLayout(self.color_box)
        form.setColumnStretch(1, 1)
        form.setVerticalSpacing(8)
        form.addWidget(QLabel(T("Pinsel:")), 0, 0)
        row = QHBoxLayout()
        self.brush_button = QToolButton()
        self.brush_button.setFixedSize(64, 30)
        self.brush_button.setToolTip(T("Farbe wählen"))
        self.brush_button.clicked.connect(lambda _c=False: self.choose_brush())
        row.addWidget(self.brush_button)
        b = tool_button("bookmark-new", T("Zu Favoriten"), "★")
        b.clicked.connect(lambda _c=False: self.add_favorite())
        row.addWidget(b)
        row.addStretch()
        b = QPushButton(icon("color-fill"), T("Alle Tasten einfärben"))
        b.clicked.connect(lambda _c=False: self.fill())
        row.addWidget(b)
        presets = QPushButton(icon("color-gradient"), T("Vorlagen"))
        menu = QMenu(presets)
        for key, text in (("rainbow", "Regenbogen"), ("rows", "Eine Farbe je Reihe"),
                          ("columns", "Eine Farbe je Spalte"), ("fade", "Verlauf der Pinselfarbe")):
            menu.addAction(T(text), lambda k=key: self.preset(k))
        presets.setMenu(menu)
        row.addWidget(presets)
        form.addLayout(row, 0, 1)
        self.swatches = {}
        for line, (name, title) in enumerate((("favorites", T("Favoriten:")), ("recent", T("Zuletzt:"))), 1):
            form.addWidget(QLabel(title), line, 0)
            grid = QGridLayout()
            grid.setSpacing(4)
            grid.setAlignment(Qt.AlignmentFlag.AlignLeft)
            holder = QHBoxLayout()                          # keeps the colour fields together on the left
            holder.addLayout(grid)
            holder.addStretch()
            form.addLayout(holder, line, 1)
            self.swatches[name] = grid
        right.addWidget(self.color_box)

        # 3) when the LEDs go off
        box = QGroupBox(T("Standby"))
        inside = QVBoxLayout(box)
        inside.setSpacing(6)
        row = QHBoxLayout()
        row.addWidget(QLabel(T("LEDs ausschalten nach:")))
        tip = T("So lange ohne Tastendruck oder Drehen, dann gehen die LEDs aus; die nächste Eingabe schaltet sie "
                "wieder ein. 0 min 0 s = anlassen. Das macht das Makropad selbst, auch ohne dieses Programm.")
        self.idle_minutes, self.idle_seconds = QSpinBox(), QSpinBox()
        for spin, high, unit in ((self.idle_minutes, 255, " min"), (self.idle_seconds, 59, " s")):
            spin.setRange(0, high)
            spin.setSuffix(unit)
            spin.setKeyboardTracking(False)                 # store a typed number only when it is complete
            spin.setToolTip(tip)
            spin.valueChanged.connect(lambda _v: self.idle_changed())
            row.addWidget(spin)
        self.idle_state = QLabel()
        self.idle_state.setEnabled(False)
        row.addWidget(self.idle_state, 1)
        self.fill_idle(0)
        self.enable_idle(False)
        inside.addLayout(row)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        inside.addWidget(line)
        note = QLabel(T("Nur solange dieses Programm läuft:"))
        note.setEnabled(False)
        inside.addWidget(note)
        self.pc_activity_box = QCheckBox(T("PC-Nutzung zählt als Aktivität"))
        self.pc_activity_box.setToolTip(T("Solange Maus oder Tastatur benutzt werden, bleiben die LEDs an."))
        self.blockers_box = QCheckBox(T("Auch an lassen, solange ein Programm den Standby blockiert"))
        self.blockers_box.setToolTip(T("Zum Beispiel bei einem Video oder einer Präsentation."))
        self.lock_off_box = QCheckBox(T("LEDs aus, solange der Bildschirm gesperrt ist"))
        for check, key in ((self.pc_activity_box, "leds_pc_activity"), (self.blockers_box, "leds_blockers"),
                           (self.lock_off_box, "leds_off_locked")):
            check.setChecked(bool(settings.get(key)))
            check.setEnabled(False)                         # needs a firmware that knows this
            check.toggled.connect(lambda on, k=key: (save_setting(k, on), self.pc_chosen.emit()))
        inside.addWidget(self.pc_activity_box)
        indented = QHBoxLayout()                            # belongs to the box above
        indented.addSpacing(24)
        indented.addWidget(self.blockers_box)
        inside.addLayout(indented)
        inside.addWidget(self.lock_off_box)
        right.addWidget(box)
        right.addStretch()
        lay.addLayout(right, 1)
        self.fill_swatches()
        self.set_brush(self.brush)

    def idle_time(self):
        return self.idle_minutes.value() * 60 + self.idle_seconds.value()

    def idle_changed(self):
        self.idle_state.setText("" if self.idle_time() else T("(LEDs bleiben an)"))
        self.idle_chosen.emit(self.idle_time())

    def fill_idle(self, total):
        """Show the stored time without storing it again."""
        for box, value in zip((self.idle_minutes, self.idle_seconds), divmod(total, 60)):
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        self.idle_state.setText("" if total else T("(LEDs bleiben an)"))

    def enable_idle(self, enabled):
        self.idle_minutes.setEnabled(enabled)
        self.idle_seconds.setEnabled(enabled)

    def set_rotation(self, rotation):
        for i, b in enumerate(self.tiles):
            self.grid.addWidget(b, *PadView.cell(i + 1, rotation))

    def set_extended(self, extended):
        """The additional effects can only be chosen if the firmware has them."""
        if extended == self.extended:
            return
        self.extended = extended
        current = self.mode_box.currentData()
        self.mode_box.clear()
        for m in c.LIGHT_MODES:
            self.mode_box.addItem(T(c.LIGHT_MODE_NAMES[m]), m)
            offered = extended or m < c.BASIC_LIGHT_MODES
            tip = T(c.LIGHT_MODE_TIPS[m]) if offered else T("Braucht die Custom-Firmware.")
            self.mode_box.setItemData(self.mode_box.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
            self.mode_box.model().item(self.mode_box.count() - 1).setEnabled(offered)
        if current is not None:
            self.mode_box.setCurrentIndex(max(self.mode_box.findData(current), 0))

    def choose_mode(self, mode):
        """A new effect was picked: take it over and show it on the macropad right away."""
        self.emit(mode, self.colors)
        self.preview.emit(mode, list(self.colors))

    def preset(self, kind):
        """Fill all keys with a ready-made pattern (written with "Apply" like every change)."""
        def hue(h):
            col = QColor.fromHsv(int(h) % 360, 255, 255)
            return col.red(), col.green(), col.blue()
        colors = []
        for i in range(c.N_LEDS):
            row, column = divmod(i, 4)
            if kind == "rainbow":
                colors.append(hue(i * 360 / c.N_LEDS))
            elif kind == "rows":
                colors.append(hue(row * 90))
            elif kind == "columns":
                colors.append(hue(column * 90))
            else:                                           # brush colour, from full to dim
                colors.append(tuple(v * (c.N_LEDS + 4 - i) // (c.N_LEDS + 4) for v in self.brush))
        self.emit(self.mode, colors)

    def show_light(self, mode, colors):
        self.mode, self.colors = mode, [tuple(x) for x in colors]
        self.mode_box.setCurrentIndex(self.mode_box.findData(mode))
        self.mode_box.setToolTip(T(c.LIGHT_MODE_TIPS[mode]))
        self.fx_button.setEnabled(bool(self.extended) and mode != 0)        # "off" has no settings
        unused = mode in c.OWN_COLOR_MODES
        self.color_box.setTitle(T("Tastenfarben (bei diesem Effekt ohne Wirkung)") if unused else T("Tastenfarben"))
        for b, rgb in zip(self.tiles, self.colors):
            b.setStyleSheet(swatch_style(rgb, 6))

    def emit(self, mode, colors):
        self.changed.emit(mode, list(colors))

    # -- painting
    def eventFilter(self, tile, event):
        kind = event.type()
        if tile in self.tiles and kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            if event.button() == Qt.MouseButton.RightButton:
                self.set_brush(self.colors[self.tiles.index(tile)])
            elif event.button() == Qt.MouseButton.LeftButton:
                self._painting = True
                self.paint(self.tiles.index(tile))
            return True
        if tile in self.tiles and kind == QEvent.Type.MouseMove and self._painting:
            # looked up inside the key field only: global positions are unreliable on Wayland
            under = tile.parentWidget().childAt(tile.mapToParent(event.position().toPoint()))
            if under in self.tiles:
                self.paint(self.tiles.index(under))
            return True
        if tile in self.tiles and kind == QEvent.Type.MouseButtonRelease:
            self._painting = False
            return True
        if kind == QEvent.Type.KeyRelease and tile in self.tiles and event.key() == Qt.Key.Key_Space:
            self.paint(self.tiles.index(tile))
            return True
        return super().eventFilter(tile, event)

    def paint(self, i):
        if self.colors[i] == self.brush:
            return
        self.remember(self.brush)
        self.emit(self.mode, self.colors[:i] + [self.brush] + self.colors[i + 1:])

    def fill(self):
        if any(x != self.brush for x in self.colors):
            self.remember(self.brush)
            self.emit(self.mode, [self.brush] * c.N_LEDS)

    # -- the brush, favourites and recent colours
    def set_brush(self, rgb):
        self.brush = tuple(rgb)
        save_setting("light_brush", rgb_hex(self.brush))
        self.brush_button.setStyleSheet(swatch_style(self.brush, 6))
        self.mark_swatches()

    def _ask(self, start):
        col = QColorDialog.getColor(QColor(*start), self, T("Farbe wählen"))
        return (col.red(), col.green(), col.blue()) if col.isValid() else None

    def choose_brush(self):
        rgb = self._ask(self.brush)
        if rgb:
            self.set_brush(rgb)

    def add_favorite(self):
        if self.brush not in self.favorites:
            self.favorites = (self.favorites + [self.brush])[-self.MAX_FAVORITES:]
            self._save_colours("favorites")

    def remove_favorite(self, rgb):
        self.favorites = [x for x in self.favorites if x != rgb]
        self._save_colours("favorites")

    def remember(self, rgb):
        if self.recent[:1] != [rgb]:
            self.recent = ([rgb] + [x for x in self.recent if x != rgb])[:self.MAX_RECENT]
            self._save_colours("recent")

    def _save_colours(self, name):
        save_setting("light_" + name, [rgb_hex(x) for x in getattr(self, name)])
        self.fill_swatches()

    def fill_swatches(self):
        for name, grid in self.swatches.items():
            while grid.count():
                widget = grid.takeAt(0).widget()
                widget.hide()
                widget.deleteLater()
            colours = getattr(self, name)
            for n, rgb in enumerate(colours):
                b = QToolButton()
                b.setFixedSize(28, 28)
                b.rgb = rgb
                b.setToolTip(rgb_hex(rgb) + ("\n" + T("Rechtsklick: aus den Favoriten entfernen")
                                             if name == "favorites" else ""))
                b.clicked.connect(lambda _c=False, rgb=rgb: self.set_brush(rgb))
                if name == "favorites":
                    b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                    b.customContextMenuRequested.connect(lambda _p, rgb=rgb: self.remove_favorite(rgb))
                grid.addWidget(b, n // self.PER_ROW, n % self.PER_ROW)
            if not colours:                                 # keeps the height, so nothing jumps later
                empty = QLabel("–")
                empty.setFixedHeight(28)
                grid.addWidget(empty, 0, 0)
        self.mark_swatches()

    def mark_swatches(self):
        for grid in getattr(self, "swatches", {}).values():
            for n in range(grid.count()):
                b = grid.itemAt(n).widget()
                if hasattr(b, "rgb"):
                    b.setStyleSheet(swatch_style(b.rgb, 5, b.rgb == self.brush))
