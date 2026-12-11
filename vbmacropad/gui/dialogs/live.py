"""Live lighting from the PC and the light settings stored on the macropad (needs firmware support).

LiveController: while the program runs it shows the muted microphone (one key or all LEDs) and a volume
bar on the keys. The colours are only held in the macropad's RAM and expire on their own, so nothing stays
lit if the program ends. LightSettingsDialog: both these options and the settings stored on the device.
"""
import re, subprocess, time

from PyQt6.QtCore import QObject, QProcess, Qt, QTimer
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog, QFormLayout, QGroupBox,
                             QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QSpinBox, QVBoxLayout)

from vbmacropad import core as c
from vbmacropad.desktop import blackscreen_common as blackscreen, kde
from vbmacropad.gui.common import icon
from vbmacropad.homeassistant import claims
from vbmacropad.i18n import T

TTL = 3                                    # seconds a colour lives on the macropad unless renewed
RENEW = 1.0
BAR_TIME = 1.5                             # seconds the volume bar stays after the last change
# order in which the volume bar fills the 4 x 4 keys: bottom row first, left to right
BAR_ORDER = [13, 14, 15, 16, 9, 10, 11, 12, 5, 6, 7, 8, 1, 2, 3, 4]


def pactl(*args):
    try:
        return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=1,
                              env={"LC_ALL": "C", "PATH": "/usr/bin:/bin",
                                   **{k: v for k, v in __import__("os").environ.items()
                                      if k in ("XDG_RUNTIME_DIR", "PULSE_SERVER", "HOME")}}).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def mic_muted():
    out = pactl("get-source-mute", "@DEFAULT_SOURCE@")
    return "yes" in out if "Mute:" in out else None


def _volume(kind, name):
    found = re.findall(r"(\d+)%", pactl(f"get-{kind}-volume", name))
    if not found:
        return None
    return max(int(x) for x in found), "yes" in pactl(f"get-{kind}-mute", name)


def volume():
    """(percent, muted) of the default output, or None."""
    return _volume("sink", "@DEFAULT_SINK@")


def mic_volume():
    """(percent, muted) of the default microphone, or None."""
    return _volume("source", "@DEFAULT_SOURCE@")


# colours of the two bars: lower half..8 keys, next 4, top 4 - so output and microphone are easy to tell apart
OUTPUT_COLORS = ((0, 255, 60), (255, 160, 0), (255, 0, 0))
MIC_COLORS = ((0, 90, 255), (170, 0, 255), (255, 0, 0))


def bar_colors(percent, muted, colors=OUTPUT_COLORS, mute_rgb=(255, 200, 0)):
    """{key: (r, g, b)} of the volume bar; all 16 keys so that the light effect does not shine through."""
    lit = 0 if muted or percent <= 0 else max(1, min(16, round(percent * 16 / 100)))
    out = {}
    for i, key in enumerate(BAR_ORDER):
        on = i < lit
        out[key] = colors[2 if i >= 12 else 1 if i >= 8 else 0] if on else (0, 0, 0)
    if muted:
        out = {key: tuple(mute_rgb) for key in BAR_ORDER}
    return out


# who wins on a key that several want to colour, highest first; "ha" is Home Assistant
PRIORITY = {"volume_bar": "Lautstärkebalken", "mic_bar": "Mikrofonbalken", "ha": "Home Assistant",
            "mic": "Mikrofon stumm", "blackscreen": "Schwarzer Bildschirm"}


def priority_order(saved):
    """The saved order, complete and without anything unknown."""
    known = [name for name in dict.fromkeys(saved) if name in PRIORITY]
    return known + [name for name in PRIORITY if name not in known]


def wanted_colors(opts, muted, bar, ha=(), bar_name="volume_bar", black=None):
    """What the PC wants to show right now: {key: rgb}. `bar` is the volume bar called `bar_name`, `ha` are
    the keys Home Assistant colours; the PC leaves those out wherever Home Assistant ranks higher."""
    layers = {bar_name: bar or {}, "blackscreen": black or {}}
    if muted and opts["mic"] != "off":
        keys = range(1, c.N_LEDS + 1) if opts["mic"] == "all" else [opts["mic_key"]]
        layers["mic"] = {key: tuple(opts["mic_rgb"]) for key in keys}
    out = {}
    for name in reversed(priority_order(opts["order"])):          # lowest first, higher ones paint over it
        if name == "ha":
            for key in ha:
                out.pop(key, None)
        else:
            out.update(layers.get(name, {}))
    return out


def sleeping_keys(opts, muted, bar, bar_name="volume_bar"):
    """The keys of wanted_colors() that go out in standby: those of the entries in opts["standby_off"]."""
    off = opts["standby_off"]
    stays = wanted_colors(opts, muted and "mic" not in off, None if bar_name in off else bar, bar_name=bar_name)
    everything = wanted_colors(opts, muted, bar, bar_name=bar_name)
    return {key for key, rgb in everything.items() if stays.get(key) != rgb}


DEFAULTS = {"order": list(PRIORITY), "standby_off": [], "mic": "off", "mic_key": 16, "mic_rgb": [255, 0, 0], "volume_bar": False,
            "mic_bar": False, "volume_mute_rgb": [255, 200, 0], "mic_mute_bar_rgb": [255, 0, 0]}
# option name -> (reads the volume, colours of its bar, option with the colour while muted)
BARS = {"volume_bar": (lambda: volume(), OUTPUT_COLORS, "volume_mute_rgb"),
        "mic_bar": (lambda: mic_volume(), MIC_COLORS, "mic_mute_bar_rgb")}


def black_colors(actions, table):
    """{key: rgb} of the black screen keys that show their state (`actions` of the active layer)."""
    out = {}
    for key, action in enumerate(actions[:c.N_LEDS], 1):
        e = table.get(kde.letter_of(action) or "")
        if not e or e.get("target") != kde.LAUNCH or e.get("op") != "blackscreen":
            continue
        try:
            monitor, _delay, colors = blackscreen.parse(e["value"])
        except ValueError:
            continue
        rgb = colors and colors[0 if blackscreen.active(monitor) else 1]
        if rgb:                                       # else the key keeps its normal light
            out[key] = tuple(rgb)
    return out


class LiveController(QObject):
    def __init__(self, window, load, save):
        super().__init__(window)
        self.window, self.save = window, save
        self.opts = {**DEFAULTS, **(load().get("live") or {})}
        self.shown = {}                    # {key: rgb} currently overlaid on the macropad
        self.supported = False
        self.last = {}                             # option name -> last seen (percent, muted)
        self.bar, self.bar_until, self.renewed = None, 0.0, 0.0
        self.bar_name = "volume_bar"               # which of the two bars `bar` is
        self.timer = QTimer(self)                  # renews the colours and ends the volume bar
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.tick)
        self.soon = QTimer(self)                   # several events at once -> one update
        self.soon.setSingleShot(True)
        self.soon.setInterval(5)
        self.soon.timeout.connect(self.tick)
        self.events = None                         # "pactl subscribe": the sound system reports changes at once

    def set_option(self, name, value):
        self.opts[name] = value
        self.save("live", self.opts)
        self.last = {}
        self.watch_sound()
        self.tick()

    def set_supported(self, on):
        self.supported = on
        if on and not self.window.demo:
            self.timer.start()
        else:
            self.timer.stop()
            self.shown = {}
        self.watch_sound()

    def watch_sound(self):
        """Listen for changes of the sound system only while an option needs it."""
        want = self.timer.isActive() and (self.opts["mic"] != "off" or any(self.opts[n] for n in BARS))
        if want and self.events is None:
            self.events = QProcess(self)
            self.events.readyReadStandardOutput.connect(self.sound_event)
            env = self.events.processEnvironment().systemEnvironment()
            env.insert("LC_ALL", "C")
            self.events.setProcessEnvironment(env)
            self.events.start("pactl", ["subscribe"])
            self.last = {name: read() for name, (read, _, _m) in BARS.items() if self.opts[name]}
        elif not want and self.events is not None:
            proc, self.events = self.events, None
            proc.kill()
            proc.waitForFinished(500)
            proc.deleteLater()

    def sound_event(self):
        text = bytes(self.events.readAllStandardOutput()).decode(errors="replace") if self.events else ""
        if re.search(r"'change' on (sink|source|server) ", text) and not self.soon.isActive():
            self.soon.start()

    def black_keys(self):
        """Colours of the black screen keys on the layer that is active on the macropad."""
        if not kde.available():
            return {}
        layer = getattr(self.window, "active_layer", None) or 1
        actions = self.window.doc.stored.keys.get(layer) or []
        try:
            return black_colors(actions, kde.load())
        except (OSError, ValueError, AttributeError):
            return {}

    def tick(self):
        if not self.supported or self.window.worker:
            return
        now = time.monotonic()
        muted = bool(mic_muted()) if self.opts["mic"] != "off" else False
        for name, (read, colors, mute_option) in BARS.items():
            if not self.opts[name]:
                continue
            current, before = read(), self.last.get(name)
            if current and before and current != before:
                self.bar, self.bar_until = bar_colors(*current, colors, self.opts[mute_option]), now + BAR_TIME
                self.bar_name = name
            self.last[name] = current or before
        if self.bar and now >= self.bar_until:
            self.bar = None
        black = self.black_keys()
        wanted = wanted_colors(self.opts, muted, self.bar, claims.claimed("ha"), self.bar_name, black)
        sleeping = sleeping_keys(self.opts, muted, self.bar, self.bar_name) | set(black)
        renew = now - self.renewed >= RENEW
        gone = [k for k in self.shown if k not in wanted]
        new = {k: v for k, v in wanted.items() if renew or self.shown.get(k) != v}
        if renew:
            self.renewed = now
        if renew or gone or new:                   # before writing: also still holds the keys being freed
            claims.claim("pc", set(wanted) | set(gone), TTL)
        if not gone and not new:
            return

        def send(pad):
            for key in gone:
                pad.live_clear(key)
            for key, rgb in new.items():
                pad.live_led(key, rgb, TTL, key in sleeping)
            return True
        if self.window.with_macropad(send):
            self.shown = wanted
            claims.claim("pc", wanted, TTL)        # the freed keys now belong to Home Assistant again
        else:
            self.shown = {}                # unreachable: send everything again later


def color_button(rgb, chosen, parent):
    b = QPushButton()

    def paint(value):
        name = "#{:02x}{:02x}{:02x}".format(*value)
        dark = value[0] + value[1] * 2 + value[2] <= 500
        b.setText(name)
        b.setStyleSheet(f"background-color: {name}; color: {'white' if dark else 'black'}")
        b.value = tuple(value)

    def pick():
        col = QColorDialog.getColor(QColor(*b.value), parent)
        if col.isValid():
            paint((col.red(), col.green(), col.blue()))
            chosen(b.value)
    paint(rgb)
    b.paint = paint                                     # set from outside without asking
    b.clicked.connect(pick)
    return b


class LightSettingsDialog(QDialog):
    def __init__(self, window, controller):
        super().__init__(window)
        self.window, self.controller = window, controller
        found = window.doc.edit.settings
        values = {name: found.get(number, 0) for name, number in c.LIGHT_NUMBERS.items()}
        values["bright"] = values["bright"] or 100
        values["speed"] = values["speed"] or 5
        self.setWindowTitle(T("Anzeige und Live-Licht"))
        root = QVBoxLayout(self)

        box = QGroupBox(T("Live vom PC (solange das Programm läuft)"))
        form = QFormLayout(box)
        opts = controller.opts
        self.mic = QComboBox()
        for key, text in (("off", "Aus"), ("key", "Eine Taste"), ("all", "Alle LEDs")):
            self.mic.addItem(T(text), key)
        self.mic.setCurrentIndex(max(self.mic.findData(opts["mic"]), 0))
        form.addRow(T("Mikrofon stumm anzeigen:"), self.mic)
        self.mic_key = QSpinBox()
        self.mic_key.setRange(1, c.N_LEDS)
        self.mic_key.setValue(opts["mic_key"])
        form.addRow(T("Taste:"), self.mic_key)
        self.mic_color = color_button(opts["mic_rgb"], lambda v: controller.set_option("mic_rgb", list(v)), self)
        form.addRow(T("Farbe:"), self.mic_color)
        self.bar = QCheckBox(T("Lautstärke als Balken zeigen, wenn sie sich ändert"))
        self.bar.setChecked(opts["volume_bar"])
        form.addRow(self.bar)
        self.volume_mute_color = color_button(opts["volume_mute_rgb"],
                                              lambda v: controller.set_option("volume_mute_rgb", list(v)), self)
        form.addRow(T("Farbe bei Ton stumm:"), self.volume_mute_color)
        self.mic_bar = QCheckBox(T("Mikrofonlautstärke als Balken zeigen (Blau/Violett)"))
        self.mic_bar.setChecked(opts["mic_bar"])
        self.mic_bar.clicked.connect(lambda on: (controller.set_option("mic_bar", on), self.update_rows()))
        form.addRow(self.mic_bar)
        self.mic_mute_bar_color = color_button(opts["mic_mute_bar_rgb"],
                                               lambda v: controller.set_option("mic_mute_bar_rgb", list(v)), self)
        form.addRow(T("Farbe bei Mikrofon stumm (Balken):"), self.mic_mute_bar_color)
        self.order = QListWidget()
        for name in priority_order(opts["order"]):
            item = QListWidgetItem(icon("handle-sort"), T(PRIORITY[name]))
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if name in opts["standby_off"] else Qt.CheckState.Checked)
            self.order.addItem(item)
        self.order.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.order.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.order.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.order.ensurePolished()                 # the desktop style decides how high a row is
        rows = sum(self.order.sizeHintForRow(i) for i in range(self.order.count()))
        self.order.setFixedHeight(rows + 2 * self.order.frameWidth() + 8)
        self.order.setToolTip(T("Zum Sortieren ziehen. Wollen mehrere dieselbe Taste färben, gewinnt der "
                                "obere Eintrag. Mit Haken leuchtet der Eintrag auch im Standby."))
        self.order.itemChanged.connect(lambda _item: controller.set_option("standby_off", [
            self.order.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.order.count())
            if self.order.item(i).checkState() == Qt.CheckState.Unchecked]))
        self.order.model().rowsMoved.connect(lambda *_a: controller.set_option(
            "order", [self.order.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.order.count())]))
        form.addRow(T("Vorrang (oben gewinnt):"), self.order)
        note = QLabel(T("Haken: leuchtet auch im Standby."))
        note.setEnabled(False)
        form.addRow("", note)
        root.addWidget(box)
        self.live_form = form
        self.mic.activated.connect(lambda _i: (controller.set_option("mic", self.mic.currentData()),
                                               self.update_rows()))
        self.mic_key.valueChanged.connect(lambda v: controller.set_option("mic_key", v))
        self.bar.clicked.connect(lambda on: (controller.set_option("volume_bar", on), self.update_rows()))

        box = QGroupBox(T("Im Makropad (wird mit „Anwenden“ geschrieben)"))
        form = QFormLayout(box)
        for name, label, low, high, step, suffix, scale in (
                ("bright", "Helligkeit:", 5, 100, 5, " %", 1), ("speed", "Tempo der Lichteffekte:", 1, 10, 1, "", 1),
                ("flash", "Ebenenfarbe beim Wechsel zeigen:", 0, 5000, 100, " ms", 100)):
            spin = QSpinBox()
            spin.setRange(low, high)
            spin.setSingleStep(step)
            spin.setSuffix(suffix)
            if name == "flash":
                spin.setSpecialValueText(T("aus"))
            spin.setValue(values[name] * scale)
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(lambda v, n=name, f=scale: self.store(n, round(v / f)))
            form.addRow(T(label), spin)
        if c.LIGHT_NUMBERS["indicator"] in found:          # firmware from v4 on
            self.indicator = QComboBox()
            for _key, text in c.INDICATOR_MODES:
                self.indicator.addItem(T(text))
            self.indicator.setCurrentIndex(min(values["indicator"], len(c.INDICATOR_MODES) - 1))
            self.indicator.setToolTip(T("Die drei LEDs zeigen die aktive Ebene in ihrer Farbe. Ohne gedrückte "
                                        "Ebenentaste bekommen sie normalerweise keinen Strom; „dauerhaft“ "
                                        "versucht, sie trotzdem zu versorgen."))
            form.addRow(T("Ebenen-LEDs:"), self.indicator)
            self.indicator_note = QLabel(T("Ohne gedrückte Ebenentaste leuchten die LEDs dunkler. Blau und "
                                           "Mischfarben mit Blau gehen dann nicht richtig (rotes Flackern)."))
            self.indicator_note.setWordWrap(True)
            form.addRow(self.indicator_note)
            always = [key for key, _text in c.INDICATOR_MODES].index("always")
            self.indicator_note.setVisible(self.indicator.currentIndex() == always)
            self.indicator.activated.connect(lambda i, a=always: (self.store("indicator", i),
                                             self.indicator_note.setVisible(i == a), self.adjustSize()))
        root.addWidget(box)

        row = QHBoxLayout()
        self.status = QLabel()
        self.status.setEnabled(False)
        row.addWidget(self.status, 1)
        close = QPushButton(T("Schließen"))
        close.clicked.connect(self.close)
        row.addWidget(close)
        root.addLayout(row)
        self.update_rows()

    def update_rows(self):
        mode = self.mic.currentData()
        for widget, show in ((self.mic_key, mode == "key"), (self.mic_color, mode != "off"),
                             (self.volume_mute_color, self.bar.isChecked()),
                             (self.mic_mute_bar_color, self.mic_bar.isChecked())):
            widget.setVisible(show)
            self.live_form.labelForField(widget).setVisible(show)
        self.adjustSize()

    def store(self, name, value):
        self.window.change_settings({c.LIGHT_NUMBERS[name]: value})
        self.status.setText(T("Wird mit „Anwenden“ ins Makropad geschrieben."))

