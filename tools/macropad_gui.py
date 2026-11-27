#!/usr/bin/env python3
"""Graphical configuration tool for the VBESTLIFE macropad (USB 514c:8850, 4x4 keys + 3 knobs).

Start:  python3 tools/macropad_gui.py           (normal)
        python3 tools/macropad_gui.py --demo    (look around without a macropad)
"""
import json, os, re, signal, subprocess, sys, time
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt6.QtCore import Qt, QEvent, QMimeData, QThread, QTimer, pyqtSignal
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtGui import QColor, QDrag, QFont, QFontDatabase, QFontMetrics, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox, QLabel,
    QPushButton, QToolButton, QComboBox, QLineEdit, QPlainTextEdit, QTabWidget, QButtonGroup,
    QMessageBox, QFileDialog, QDialog, QDialogButtonBox, QStackedWidget, QFormLayout, QSizePolicy,
    QListWidget, QCheckBox, QMenu, QSystemTrayIcon, QInputDialog, QListWidgetItem, QFrame, QColorDialog, QSpinBox, QTreeWidget, QTreeWidgetItem, QAbstractItemView, QCompleter)

import macropad_core as c
import macropad_kde as kde
import macropad_i18n as i18n
import macropad_library
import macropad_listen
import macropad_log
import macropad_mqtt as mqtt
import macropad_profiles as profiles
import macropad_system
from macropad_i18n import T
from macropad_log import log

APP_ID = "vbestlife-macropad"
HERE = os.path.dirname(os.path.abspath(__file__))
ICON_FILE = os.path.join(HERE, "..", "packaging", "vbestlife-macropad.svg")
ACCEPTED_FILE = os.path.join(i18n.CONF_DIR, "disclaimer-accepted")
SETTINGS_FILE = os.path.join(i18n.CONF_DIR, "settings.json")
AUTOSTART_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                              "autostart", APP_ID + ".desktop")
INSTANCE_NAME = f"{APP_ID}-{os.getuid()}"                # local socket for "only one window"


def load_settings():
    """Window settings (JSON). Missing or broken file -> defaults."""
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_setting(key, value):
    d = load_settings()
    d[key] = value
    try:
        os.makedirs(i18n.CONF_DIR, exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1)
    except OSError as e:
        log.warning("Einstellungen nicht gespeichert: %s", e)


def icon(name):
    return QIcon.fromTheme(name)


# ---------------------------------------------------------------- Linux key codes -> HID usages
# evdev key code (Qt nativeScanCode() - 8 on Linux) -> HID usage. Layout independent.
_EVDEV = {1: 41, 2: 30, 3: 31, 4: 32, 5: 33, 6: 34, 7: 35, 8: 36, 9: 37, 10: 38, 11: 39, 12: 45, 13: 46,
          14: 42, 15: 43, 16: 20, 17: 26, 18: 8, 19: 21, 20: 23, 21: 28, 22: 24, 23: 12, 24: 18, 25: 19,
          26: 47, 27: 48, 28: 40, 30: 4, 31: 22, 32: 7, 33: 9, 34: 10, 35: 11, 36: 13, 37: 14, 38: 15,
          39: 51, 40: 52, 41: 53, 43: 49, 44: 29, 45: 27, 46: 6, 47: 25, 48: 5, 49: 17, 50: 16, 51: 54,
          52: 55, 53: 56, 55: 85, 57: 44, 58: 57, 59: 58, 60: 59, 61: 60, 62: 61, 63: 62, 64: 63, 65: 64,
          66: 65, 67: 66, 68: 67, 69: 83, 70: 71, 71: 95, 72: 96, 73: 97, 74: 86, 75: 92, 76: 93, 77: 94,
          78: 87, 79: 89, 80: 90, 81: 91, 82: 98, 83: 99, 86: 100, 87: 68, 88: 69, 96: 88, 98: 84,
          99: 70, 102: 74, 103: 82, 104: 75, 105: 80, 106: 79, 107: 77, 108: 81, 109: 78, 110: 73,
          111: 76, 119: 72, 127: 101}
_EVDEV.update({183 + i: 104 + i for i in range(12)})                 # F13..F24
_EVDEV_MODS = {29: "ctrl", 42: "shift", 56: "alt", 125: "gui", 97: "rctrl", 54: "rshift",
               100: "ralt", 126: "rgui"}


def event_key(ev):
    """QKeyEvent -> ('mod', name) | ('key', usage) | None."""
    code = ev.nativeScanCode() - 8
    if code in _EVDEV_MODS:
        return ("mod", _EVDEV_MODS[code])
    if code in _EVDEV:
        return ("key", _EVDEV[code])
    return None


class ChordInput(QLineEdit):
    """Records key presses. single=True: one combination; otherwise a sequence of combinations."""
    changed = pyqtSignal()

    def __init__(self, single=True):
        super().__init__()
        self.single = single
        self.chords = []
        self._mods = []
        self._used = False
        self.setReadOnly(True)
        self.setPlaceholderText(T("Aufnehmen"))

    def set_chords(self, chords):
        self.chords = [c.Chord(list(ch.mods), ch.usage, ch.delay) for ch in chords]
        self._show()

    def clear_chords(self):
        self.chords = []
        self._show()
        self.changed.emit()

    def _show(self):
        self.setText(", ".join(ch.display() for ch in self.chords))

    def focusInEvent(self, ev):
        super().focusInEvent(ev)
        self.setPlaceholderText(T("Aufnahme läuft – Tasten drücken …"))

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        self.setPlaceholderText(T("Aufnehmen"))

    def event(self, ev):
        # Tab / Shift+Tab normally move the focus to the next field; here they are keys to record
        if ev.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and \
                ev.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            (self.keyPressEvent if ev.type() == QEvent.Type.KeyPress else self.keyReleaseEvent)(ev)
            return True
        if ev.type() == QEvent.Type.ShortcutOverride:       # while recording, Ctrl+Z is a key too
            ev.accept()
            return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        if ev.isAutoRepeat():
            return
        k = event_key(ev)
        if not k:
            return
        if k[0] == "mod":
            if k[1] not in self._mods:
                self._mods.append(k[1])
                self._used = False
            return
        chord = c.Chord(sorted(self._mods, key=c.MODIFIER_ORDER.index), k[1])
        self._used = True
        if self.single:
            self.chords = [chord]
        elif sum(len(ch.mods) + 1 for ch in self.chords) + len(chord.mods) + 1 <= c.MAX_ENTRIES:
            self.chords.append(chord)
        self._show()
        self.changed.emit()

    def keyReleaseEvent(self, ev):
        if ev.isAutoRepeat():
            return
        k = event_key(ev)
        if k and k[0] == "mod" and k[1] in self._mods:
            if not self._used and len(self._mods) == 1:             # modifier pressed alone
                chord = c.Chord([k[1]], 0)
                self.chords = [chord] if self.single else self.chords + [chord]
                self._show()
                self.changed.emit()
            self._mods.remove(k[1])
            if not self._mods:
                self._used = False


# ---------------------------------------------------------------- background work
class Worker(QThread):
    """Runs one device function outside the GUI thread."""
    done = pyqtSignal(object, object)                              # result, error text

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(), None)
        except Exception as e:                                     # shown to the user, also logged
            log.exception("Fehler")
            self.done.emit(None, str(e))


class EventThread(QThread):
    """Reads the key presses of the macropad (key test)."""
    pressed = pyqtSignal(str)

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.running = True

    def run(self):
        try:
            lst = c.EventListener(self.path)
        except OSError:
            return
        try:
            while self.running:
                r = lst.read(0.3)
                if r:
                    text = c.describe_event(r)
                    if text:
                        self.pressed.emit(text)
        except OSError as e:                               # macropad unplugged
            log.info("Tastentest beendet: %s", e)
        finally:
            lst.close()

    def stop(self):
        self.running = False
        self.wait(1000)


# ---------------------------------------------------------------- key picker
PICKER_PAGES = [
    ("Buchstaben und Zahlen", list("abcdefghijklmnopqrstuvwxyz") + list("1234567890")),
    ("F-Tasten", [f"f{i}" for i in range(1, 25)]),
    ("Navigation und Bearbeiten", ["esc", "enter", "tab", "space", "backspace", "delete", "insert", "home",
                                   "end", "pageup", "pagedown", "up", "down", "left", "right",
                                   "printscreen", "scrolllock", "pause", "capslock", "numlock", "menu"]),
    ("Ziffernblock", [f"kp{i}" for i in range(10)] + ["kpdiv", "kpmul", "kpminus", "kpplus", "kpenter",
                                                       "kpdot"]),
    ("Spezialtasten", list(c.SPECIAL_KEYS)),
    ("Sonderzeichen-Tasten", ["minus", "equal", "leftbracket", "rightbracket", "backslash", "semicolon",
                              "quote", "grave", "comma", "dot", "slash", "nonusbackslash"]),
]
# key labels on a German keyboard for the punctuation keys (HID names follow the US layout)
_PUNCT_DE = {"minus": "ß ?", "equal": "´ `", "leftbracket": "Ü", "rightbracket": "+ *", "backslash": "# '",
             "semicolon": "Ö", "quote": "Ä", "grave": "^ °", "comma": ", ;", "dot": ". :", "slash": "- _",
             "nonusbackslash": "< >"}
_PUNCT_US = {"minus": "- _", "equal": "= +", "leftbracket": "[ {", "rightbracket": "] }", "backslash": "\\ |",
             "semicolon": "; :", "quote": "' \"", "grave": "` ~", "comma": ", <", "dot": ". >", "slash": "/ ?",
             "nonusbackslash": "< >"}


class KeyPicker(QDialog):
    """Choose a key (with modifiers) from lists, also keys that cannot be typed (F13-F24 ...)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(T("Taste auswählen"))
        lay = QVBoxLayout(self)
        mods = QHBoxLayout()
        self.mod_boxes = {}
        for name in c.MODIFIER_ORDER:
            cb = QCheckBox(c.display_key(name))
            self.mod_boxes[name] = cb
            mods.addWidget(cb)
        mods.addStretch()
        lay.addLayout(mods)
        self.usage = 0
        tabs = QTabWidget()
        punct = _PUNCT_DE if i18n.LANG == "de" else _PUNCT_US
        for title, names in PICKER_PAGES:
            page = QWidget()
            grid = QGridLayout(page)
            cols = 3 if names and names[0] in c.SPECIAL_KEYS else 6
            for i, name in enumerate(names):
                b = QPushButton(punct.get(name) or c.display_key(name))
                b.setToolTip(name)
                b.setAutoDefault(False)
                b.clicked.connect(lambda _, n=name: self._pick(n))
                grid.addWidget(b, i // cols, i % cols)
            grid.setRowStretch(len(names) // cols + 1, 1)
            tabs.addTab(page, T(title))
        lay.addWidget(tabs)
        note = QLabel(T("F13–F24 gibt es auf normalen Tastaturen nicht. Sie eignen sich gut für eigene "
                        "Kurzbefehle in KDE (z. B. Mikrofon stumm)."))
        note.setWordWrap(True)
        lay.addWidget(note)
        mod_only = QPushButton(T("Nur Modifier"))
        mod_only.clicked.connect(lambda: self._pick(None))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        bb.addButton(mod_only, QDialogButtonBox.ButtonRole.ActionRole)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _pick(self, name):
        mods = [n for n, cb in self.mod_boxes.items() if cb.isChecked()]
        if name is None and not mods:
            return
        self.usage = c.KEYS[name] if name else 0
        self.chord = c.Chord(mods, self.usage)
        self.accept()

    @staticmethod
    def ask(parent):
        """Returns a Chord or None."""
        dlg = KeyPicker(parent)
        return dlg.chord if dlg.exec() == QDialog.DialogCode.Accepted else None


def open_shortcut_settings():
    """Open the keyboard shortcut page of the KDE system settings."""
    for cmd in (["systemsettings", "kcm_keys"], ["kcmshell6", "kcm_keys"]):
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            continue
    log.warning("KDE-Systemeinstellungen nicht gefunden")


def fill_grouped(combo, groups):
    """Add [(group, [(label, data)])] to a combo box; the group names are unselectable headings."""
    for group, items in groups:
        if combo.count():
            combo.insertSeparator(combo.count())
        combo.addItem(T(group))
        heading = combo.model().item(combo.count() - 1)
        heading.setEnabled(False)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        for label, data in items:
            combo.addItem("  " + T(label), data)


def first_choice(combo):
    """Index of the first entry that is not a heading."""
    return next((i for i in range(combo.count()) if combo.itemData(i) is not None), 0)


# ---------------------------------------------------------------- pauses between the steps
class DelayDialog(QDialog):
    """One pause per step: how long the macropad waits before it sends the step."""

    def __init__(self, parent, chords):
        super().__init__(parent)
        self.setWindowTitle(T("Pausen einstellen"))
        lay = QVBoxLayout(self)
        lay.addWidget(hint(T("Pause vor jedem Schritt in Millisekunden (1000 ms = 1 Sekunde).")))
        grid = QGridLayout()
        self.spins = []
        rows = (len(chords) + 1) // 2
        for i, ch in enumerate(chords):
            name = c.Chord(ch.mods, ch.usage).display()
            spin = QSpinBox()
            spin.setRange(0, c.MAX_DELAY)
            spin.setSingleStep(50)
            spin.setSuffix(" ms")
            spin.setValue(ch.delay)
            self.spins.append(spin)
            col = 0 if i < rows else 2                       # two columns keep the window small
            grid.addWidget(QLabel(f"{i + 1}.  {name}"), i % rows, col)
            grid.addWidget(spin, i % rows, col + 1)
        lay.addLayout(grid)
        row = QHBoxLayout()
        row.addWidget(QLabel(T("Alle gleich:")))
        every = QSpinBox()
        every.setRange(0, c.MAX_DELAY)
        every.setSingleStep(50)
        every.setSuffix(" ms")
        row.addWidget(every)
        b = QPushButton(T("Ab Schritt 2 setzen"))
        b.clicked.connect(lambda: [s.setValue(every.value()) for s in self.spins[1:]])
        row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(T("Abbrechen"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self):
        return [s.value() for s in self.spins]


# ---------------------------------------------------------------- function list
LEAF = Qt.ItemDataRole.UserRole                              # (editor page, value) of a selectable entry


def function_groups(audio_outputs):
    """The list of all functions: [(title, [(label, page, value) or (title, [...])])].
    audio_outputs is None when audio through KDE is not available."""
    def media(index):
        return [(T(lbl), "media", usage) for _, lbl, usage in c.MEDIA_GROUPS[index][1]]

    audio = media(1)                                           # system volume
    mic = [(T("Mikrofon stumm"), "media", "mic:mute")]
    if audio_outputs is not None:
        for name, label in audio_outputs:
            audio.append((label, [(f"{kde.short_name(label)}: {T(text)}", "audio", (name, op))
                                  for op, text in kde.OPS]))
        audio.append((T("Andere Ausgabe (nicht die aktive)"),
                      [(f"{T('Andere Ausgabe')}: {T(text)}", "audio", (kde.OTHER, op))
                       for op, text in kde.OPS if op != "default"]))
        mic += [(f"{T('Mikro')} {T(text)}", "audio", (kde.MIC, op))
                for op, text in kde.OPS if op in ("up", "down")]
    for name, lbl, key, _ in c.MICROPHONE:
        if name != "mute" and audio_outputs is None:          # without KDE: assign the F key yourself
            mic.append((f"{T(lbl)} ({key.upper()}, {T('selbst zuweisen')})", "media", "mic:" + name))
    audio.append((T("Mikrofon"), mic))

    groups = [(T("Tastatur"), [(T("Tastenkombination"), "combo", None),
                               (T("Tasten nacheinander"), "sequence", None),
                               (T("Text eingeben"), "text", None)]),
              (T("Lautstärke und Audio"), audio),
              (T(c.MEDIA_GROUPS[0][0]), media(0))]
    groups += [(T(title), media(i)) for i, (title, _) in enumerate(c.MEDIA_GROUPS) if i > 1]
    groups.append((T("Maus"), [(T(lbl), "mouse", name) for name, lbl, _ in c.MOUSE_ACTIONS]))
    if audio_outputs is not None:                              # launching also goes through KDE
        groups.insert(1, (T("Starten"), [(T(label) if kind == "mqtt" else f"{T(label)} …", "launch", kind)
                                          for kind, label in kde.LAUNCH_KINDS]))
    groups.append((T("Fertige Kurzbefehle"),
                   [(T(title), [(T(lbl), "shortcut", keys) for lbl, keys in items])
                    for title, items in c.SHORTCUT_GROUPS]))
    return groups


class DragTree(QTreeWidget):
    """The function list; its entries can be dragged onto a key."""
    drag_done = pyqtSignal()
    key_dropped = pyqtSignal(int)                              # a key was dragged onto the list

    def _key_of(self, ev):
        source = ev.source()
        if ev.mimeData().hasFormat(KEY_MIME) and isinstance(source, KeyButton) and \
                source.window() is self.window():
            return source.kid
        return None

    def dragEnterEvent(self, ev):
        if self._key_of(ev) is None:
            ev.ignore()                                        # the list accepts nothing but keys
        else:
            ev.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, ev):
        kid = self._key_of(ev)
        if kid is None:
            ev.ignore()
            return
        ev.acceptProposedAction()
        self.key_dropped.emit(kid)

    def startDrag(self, _actions):
        item = self.currentItem()
        data = item.data(0, LEAF) if item else None
        if data is None:                                       # headings cannot be dragged
            return
        mime = QMimeData()
        mime.setData(FUNCTION_MIME, json.dumps([data[0], data[1]]).encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        label = QLabel(item.text(0))
        label.setStyleSheet("background: palette(highlight); color: palette(highlighted-text); "
                            "padding: 4px 8px; border-radius: 4px;")
        label.adjustSize()
        drag.setPixmap(label.grab())
        drag.exec(Qt.DropAction.CopyAction)
        self.drag_done.emit()


class FunctionTree(QWidget):
    """Search field above a collapsible list of all functions."""
    chosen = pyqtSignal(str, object)                           # editor page, value
    drag_done = pyqtSignal()
    key_dropped = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText(T("Funktion suchen …"))
        self.search.setClearButtonEnabled(True)
        self.tree = DragTree()
        self.tree.setDragEnabled(True)
        self.tree.setAutoScroll(False)                       # selecting must not move or unfold the list
        self.tree.drag_done.connect(self.drag_done.emit)
        self.tree.setAcceptDrops(True)
        self.tree.viewport().setAcceptDrops(True)
        self.tree.key_dropped.connect(self.key_dropped.emit)
        self.tree.setToolTip(T("Eintrag anklicken oder auf eine Taste ziehen. Eine Taste hierher ziehen leert sie."))
        self.tree.setHeaderHidden(True)
        self.tree.setAlternatingRowColors(True)              # striped rows like in KDE lists
        self.tree.setIndentation(14)
        self.tree.setMinimumHeight(130)                  # shrinks when input fields are shown below
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.top = QHBoxLayout()                            # search field, buttons are added to the right
        self.top.addWidget(self.search, 1)
        lay.addLayout(self.top)
        lay.addWidget(self.tree, 1)
        self.leaves = []
        self.search.textChanged.connect(self._filter)
        # a finished click (or Enter) chooses; merely pressing the button may be the start of a drag
        self.tree.itemActivated.connect(lambda item, _col: self._current(item))
        self._open_before_search = None
        self.tree.itemClicked.connect(self._clicked)

    def fill(self, groups):
        self.tree.blockSignals(True)
        self.tree.clear()
        self.leaves = []
        self._open_before_search = None

        def add(parent, entry):
            item = QTreeWidgetItem(parent, [entry[0]])
            item.setToolTip(0, entry[0])
            if len(entry) == 2:                                # heading
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                font = item.font(0)
                font.setBold(True)
                item.setFont(0, font)
                for child in entry[1]:
                    add(item, child)
            else:
                item.setData(0, LEAF, (entry[1], entry[2]))
                self.leaves.append(item)

        for group in groups:
            add(self.tree.invisibleRootItem(), group)
        self.tree.blockSignals(False)
        self._filter(self.search.text())

    def _clicked(self, item, _column):
        if item.data(0, LEAF) is None:                         # a click anywhere on a heading folds it
            item.setExpanded(not item.isExpanded())
        else:
            self._current(item)

    def _current(self, item):
        data = item.data(0, LEAF) if item else None
        if data is not None:
            self.chosen.emit(data[0], tuple(data[1]) if isinstance(data[1], list) else data[1])

    def _headings(self):
        todo = [self.tree.invisibleRootItem()]
        while todo:
            item = todo.pop()
            for i in range(item.childCount()):
                child = item.child(i)
                if child.childCount():
                    todo.append(child)
                    yield child

    def _filter(self, text):
        """Show the entries whose name, or whose group's name, contains every word."""
        words = text.lower().split()
        if words and self._open_before_search is None:         # remember what was unfolded
            self._open_before_search = [h for h in self._headings() if h.isExpanded()]

        def visit(item, trail):
            trail = f"{trail} {item.text(0).lower()}"
            if not item.childCount():
                hit = all(w in trail for w in words)
            else:
                hit = any([visit(item.child(i), trail) for i in range(item.childCount())])
            item.setHidden(not hit)
            if item.childCount() and words:
                item.setExpanded(hit)
            return hit

        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            visit(root.child(i), "")
        if not words and self._open_before_search is not None:
            for heading in self._headings():
                heading.setExpanded(heading in self._open_before_search)
            self._open_before_search = None

    def select(self, page, value):
        """Highlight the entry of the shown action. The list stays as the user left it: nothing is
        folded, unfolded, filtered or scrolled."""
        found = None
        for item in self.leaves:
            p, v = item.data(0, LEAF)
            v = tuple(v) if isinstance(v, list) else v
            if p == page and (v == value or page in ("combo", "sequence", "text")):
                found = item
                break
        position = self.tree.verticalScrollBar().value()
        self.tree.setCurrentItem(found)
        if found is None:
            self.tree.clearSelection()
        self.tree.verticalScrollBar().setValue(position)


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


# ---------------------------------------------------------------- Home Assistant
class MqttDialog(QDialog):
    """Connection to the MQTT broker that Home Assistant uses. Stored in its own file, see macropad_mqtt."""

    def __init__(self, parent, names):
        super().__init__(parent)
        self.setWindowTitle(T("Home Assistant (MQTT)"))
        self.names = names
        self.old = mqtt.load_config()
        self.job = None
        lay = QVBoxLayout(self)
        lay.addWidget(hint(T("Trag hier den MQTT-Server ein, den Home Assistant benutzt. Das Makropad erscheint "
                             "dann dort als Gerät, und jede Taste als Auslöser für Automationen.")))
        form = QFormLayout()
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setMinimumHeight(self.state.fontMetrics().lineSpacing() * 2 + 4)   # room for error texts
        self.state.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow(T("Verbindung:"), self.state)
        self.enabled = QCheckBox(T("MQTT einschalten"))
        self.enabled.setChecked(self.old["enabled"])
        form.addRow("", self.enabled)
        self.host = QLineEdit(self.old["host"])
        self.host.setPlaceholderText(T("IP-Adresse oder Rechnername"))
        form.addRow(T("Server:"), self.host)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(self.old["port"])
        form.addRow(T("Port:"), self.port)
        self.user = QLineEdit(self.old["user"])
        self.user.setPlaceholderText(T("leer = ohne Anmeldung"))
        form.addRow(T("Benutzer:"), self.user)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        if self.old["password"]:
            self.password.setPlaceholderText(T("leer = gespeichertes Passwort behalten"))
        eye = self.password.addAction(icon("view-visible"), QLineEdit.ActionPosition.TrailingPosition)
        eye.setToolTip(T("Passwort anzeigen"))
        eye.triggered.connect(lambda: self.password.setEchoMode(
            QLineEdit.EchoMode.Normal if self.password.echoMode() == QLineEdit.EchoMode.Password
            else QLineEdit.EchoMode.Password))
        form.addRow(T("Passwort:"), self.password)
        self.tls = QCheckBox(T("Verschlüsselt verbinden (TLS)"))
        self.tls.setChecked(self.old["tls"])
        self.tls.toggled.connect(lambda on: self.port.setValue(8883 if on else 1883)
                                 if self.port.value() in (1883, 8883) else None)
        form.addRow("", self.tls)
        self.topic = QLineEdit(self.old["topic"])
        self.topic.setPlaceholderText(T("leer = {name}").format(name=mqtt.NODE))
        form.addRow(T("Topic-Präfix:"), self.topic)
        self.discovery = QCheckBox(T("Bei Home Assistant automatisch anmelden"))
        self.discovery.setChecked(self.old["discovery"])
        form.addRow(T("HA-Erkennung:"), self.discovery)
        self.prefix = QLineEdit(self.old["prefix"])
        self.prefix.setPlaceholderText(T("leer = {name}").format(name=mqtt.DEFAULT_PREFIX))
        self.discovery.toggled.connect(self.prefix.setEnabled)
        self.prefix.setEnabled(self.discovery.isChecked())
        form.addRow(T("HA-Präfix:"), self.prefix)
        self.long_ms = QSpinBox()
        self.long_ms.setRange(300, 3000)
        self.long_ms.setSingleStep(50)
        self.long_ms.setSuffix(" ms")
        self.long_ms.setValue(self.old["long_ms"])
        form.addRow(T("Hold ab:"), self.long_ms)
        self.double_ms = QSpinBox()
        self.double_ms.setRange(0, 1000)
        self.double_ms.setSingleStep(50)
        self.double_ms.setSuffix(" ms")
        self.double_ms.setSpecialValueText(T("aus"))
        self.double_ms.setValue(self.old["double_ms"])
        self.double_ms.setToolTip(T("So lange wartet ein Klick, ob noch ein zweiter folgt. "
                                    "„aus“ schickt ihn sofort, dann gibt es keinen Doppelklick."))
        form.addRow(T("Zeit für Doppelklick:"), self.double_ms)
        lay.addLayout(form)
        lay.addWidget(hint(T("Gespeichert wird in einer eigenen Datei, lesbar nur für dich: {file}. Ohne TLS "
                             "geht das Passwort unverschlüsselt durch dein Netzwerk.").format(file=mqtt.CONFIG)))
        self.test = QPushButton(icon("network-connect"), T("Speichern, testen und Tasten anmelden"))
        self.test.setAutoDefault(False)
        self.test.clicked.connect(lambda _c=False: self.register())
        lay.addWidget(self.test)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Save).setText(T("Speichern"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(T("Abbrechen"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.setMinimumWidth(520)
        self.poll = QTimer(self)
        self.poll.setInterval(100)
        self.poll.timeout.connect(self._poll)
        if self.old["enabled"] and self.old["host"]:
            self._run(lambda: mqtt.check(self.old) or T("Verbunden mit {server}").format(
                server=f"{self.old['host']}:{self.old['port']}"))
        else:
            self.state.setText(T("Nicht eingerichtet") if not self.old["host"] else T("MQTT ist ausgeschaltet."))

    # -- talking to the broker must not freeze the window
    def _run(self, work):
        job = self.job = {}

        def run():
            try:
                job["text"] = work()
            except (OSError, ValueError) as e:
                log.warning("MQTT: %s", e)
                job["text"] = str(e)
        self.state.setText(T("Verbinde …"))
        self.test.setEnabled(False)
        job["thread"] = threading.Thread(target=run, daemon=True)
        job["thread"].start()
        self.poll.start()

    def _poll(self):
        if self.job and not self.job["thread"].is_alive():
            self.poll.stop()
            self.state.setText(self.job.get("text", ""))
            self.test.setEnabled(True)

    # -- settings
    def config(self):
        """The settings as entered. Raises ValueError."""
        current = mqtt.load_config()
        user = self.user.text().strip()
        cfg = {**current, "enabled": self.enabled.isChecked(), "host": self.host.text().strip(),
               "port": self.port.value(), "user": user, "tls": self.tls.isChecked(),
               "password": (self.password.text() or current["password"]) if user else "",
               "topic": mqtt.clean_prefix(self.topic.text()), "discovery": self.discovery.isChecked(),
               "prefix": mqtt.clean_prefix(self.prefix.text()),
               "long_ms": self.long_ms.value(), "double_ms": self.double_ms.value()}
        if (cfg["host"], cfg["port"]) != (current["host"], current["port"]):
            cfg["announced"] = []                           # another server knows nothing yet
        return cfg

    def save(self):
        try:
            mqtt.save_config(self.config())
            return True
        except (OSError, ValueError) as e:
            self.state.setText(str(e))
            return False

    def register(self):
        if self.save():
            self._run(lambda: T("Verbindung klappt. {n} Auslöser angemeldet.").format(n=mqtt.announce(self.names)))

    def accept(self):
        if self.save():
            super().accept()


# ---------------------------------------------------------------- action editor
class ActionEditor(QWidget):
    """Edits the action of the selected key."""
    applied = pyqtSignal(object)
    press_changed = pyqtSignal()

    PAGES = ["off", "combo", "sequence", "text", "media", "mouse", "shortcut", "audio", "launch"]

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.kind = QComboBox()
        for text in (T("Nicht belegt"), T("Tastenkombination"), T("Tasten nacheinander"),
                     T("Text eingeben"), T("Medien und System"), T("Maus"),
                     T("Fertige Kurzbefehle")) + ((T("Audio (über KDE)"), T("Starten")) if kde.available() else ()):
            self.kind.addItem(text)
        self.kind.hide()                                   # holds the current page; chosen via the list
        self.functions = FunctionTree()
        lay.addWidget(self.functions, 1)

        self.stack = QStackedWidget()
        self.stack.addWidget(QWidget())                                         # off

        self.combo = ChordInput(single=True)                                   # combination
        self.stack.addWidget(self._with_clear(self.combo))

        self.sequence = ChordInput(single=False)                               # sequence
        self.stack.addWidget(self._with_clear(self.sequence))

        page = QWidget()                                                        # text
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.text = QLineEdit()
        self.layout_box = QComboBox()
        self.layout_box.addItem("Deutsch (QWERTZ)", "de")
        self.layout_box.addItem("English (US)", "us")
        self.layout_box.setCurrentIndex(0 if i18n.LANG == "de" else 1)
        pl.addWidget(self.text)
        pl.addWidget(self.layout_box)
        self.stack.addWidget(page)

        page = QWidget()                                                        # media and system
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.media = QComboBox()
        groups = [(g, [(lbl, usage) for _, lbl, usage in items]) for g, items in c.MEDIA_GROUPS]
        groups.insert(2, ("Mikrofon", [(lbl, "mic:" + name) for name, lbl, _, _ in c.MICROPHONE]))
        fill_grouped(self.media, groups)
        pl.addWidget(self.media)
        self.mic_help = hint("")
        self.mic_help.setEnabled(True)                          # enabled, so the tool tip works
        pl.addWidget(self.mic_help)
        self.mic_button = QPushButton(icon("preferences-desktop-keyboard-shortcut"), T("KDE-Kurzbefehle öffnen"))
        self.mic_button.clicked.connect(open_shortcut_settings)
        pl.addWidget(self.mic_button)
        self.media.currentIndexChanged.connect(self._mic_help)
        self.stack.addWidget(page)

        page = QWidget()                                                        # mouse
        pf = QFormLayout(page)
        pf.setContentsMargins(0, 0, 0, 0)
        self.mouse = QComboBox()
        for name, lbl, _ in c.MOUSE_ACTIONS:
            self.mouse.addItem(T(lbl), name)             # names: findData cannot search for tuples
        self.mouse_mod = QComboBox()
        for name in c.MOUSE_MODS:
            self.mouse_mod.addItem(c.display_key(name) if name else T("Keiner"), name)
        pf.addRow(T("Mausaktion"), self.mouse)
        pf.addRow(T("Modifier"), self.mouse_mod)
        self.stack.addWidget(page)

        page = QWidget()                                                        # ready-made shortcuts
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.shortcut = QComboBox()
        self.shortcut.addItem(T("Bitte auswählen …"), None)
        fill_grouped(self.shortcut, [(g, items) for g, items in c.SHORTCUT_GROUPS])
        self.shortcut.setCurrentIndex(0)
        pl.addWidget(self.shortcut)
        pl.addWidget(hint(T("Standard-Tastenkürzel von KDE Plasma und üblichen Programmen. "
                            "Haben Sie sie dort geändert, gilt Ihre Einstellung.")))
        self.stack.addWidget(page)

        self._mic_help()
        page = QWidget()                                                        # audio via KDE
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.audio_target = QComboBox()
        self.audio_target.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.audio_op = QComboBox()
        for op, text in kde.OPS:
            self.audio_op.addItem(T(text), op)
        self._fill_targets()
        pl.addWidget(self.audio_target)
        pl.addWidget(self.audio_op)
        self.pair_box = QWidget()                       # the two outputs of "other output"
        pf = QGridLayout(self.pair_box)                  # labels left, device names get the whole width
        pf.setContentsMargins(0, 0, 0, 0)
        pf.setColumnStretch(1, 1)
        self.pair = [QComboBox(), QComboBox()]
        for i, box in enumerate(self.pair):
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            pf.addWidget(QLabel(T("Ausgabe {n}:").format(n=i + 1)), i, 0)
            pf.addWidget(box, i, 1)
        pf.addWidget(hint(T("Regelt immer die Ausgabe von beiden, die gerade nicht aktiv ist.")), 2, 0, 1, 2)
        pl.addWidget(self.pair_box)
        self.pair_changed = lambda: None
        self.knob_button = QPushButton(icon("audio-volume-high"), T("Ganzen Regler belegen"))
        self.knob_button.setToolTip(T("links leiser, drücken stumm, rechts lauter"))
        pl.addWidget(self.knob_button)
        page.setToolTip(T("Beim „Anwenden“ wird der KDE-Eintrag „Makropad“ angelegt. KDE führt "
                          "die Funktionen selbst aus."))
        self.stack.addWidget(page)
        self.letters_in_use = lambda: ()
        self.input_id = lambda: mqtt.input_id(1, 1)             # trigger id of the selected key

        page = QWidget()                                                        # start something
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.launch_kind = "program"
        self.program = QComboBox()
        self.program.setEditable(True)                      # typing filters the list
        self.program.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.program.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.program.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.program.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        pl.addWidget(self.program)
        self.launch_row = QWidget()
        row = QHBoxLayout(self.launch_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.launch_value = QLineEdit()
        row.addWidget(self.launch_value, 1)
        self.browse = tool_button("folder-open", T("Ordner wählen"), "…")
        row.addWidget(self.browse)
        pl.addWidget(self.launch_row)
        self.multi_button = QPushButton(icon("view-list-details"), T("Aktionen bearbeiten …"))
        self.multi_button.clicked.connect(lambda _c=False: self.edit_multi())
        pl.addWidget(self.multi_button)
        self.multi_steps, self.multi_name = [], ""
        self.press_box = QCheckBox(T("Zusätzlich „press“ beim Herunterdrücken senden"))
        self.press_box.setToolTip(T("Gilt nur für diese Taste. „press“ kommt sofort, noch vor click, "
                                    "double_click oder hold. Ausgeschaltet lassen, wenn es bei einer mehrfach "
                                    "genutzten Taste stört."))
        self.press_box.toggled.connect(self.toggle_press)
        pl.addWidget(self.press_box)
        self.launch_name = QLineEdit()
        self.launch_name.setPlaceholderText(T("Name auf der Taste (freiwillig)"))
        self.launch_name.setMaxLength(40)
        pl.addWidget(self.launch_name)
        self.launch_hint = hint(T("Mit der Eingabetaste bestätigen. Beim „Anwenden“ zeigt das Programm vorher, "
                                  "was in KDE eingetragen wird."))
        pl.addWidget(self.launch_hint)
        self.stack.addWidget(page)

        self.stack.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.delay_button = QPushButton(icon("chronometer"), T("Pausen einstellen …"))
        self.delay_button.clicked.connect(self.edit_delays)
        lay.addWidget(self.stack)
        lay.addWidget(self.delay_button)
        self.kind.currentIndexChanged.connect(
            lambda i: self.delay_button.setVisible(self.PAGES[i] in ("sequence", "text")))
        self.delay_button.setVisible(False)
        self.error = ErrorLabel()
        self.error.setStyleSheet("color: #d04040")
        self.error.setWordWrap(True)
        lay.addWidget(self.error)
        for hidden in (self.media, self.shortcut, self.audio_target, self.audio_op):
            hidden.hide()                                  # their value is set by the function list
        self.mouse.hide()
        label = self.mouse.parentWidget().layout().labelForField(self.mouse)
        if label:
            label.hide()
        self._outputs = False                              # forces the first fill of the list
        self.fill_functions()
        self.functions.chosen.connect(self._choose)
        self.program.activated.connect(self._apply)
        self.launch_value.editingFinished.connect(self._apply)  # not on every letter typed
        self.launch_name.editingFinished.connect(self._apply)
        self.browse.clicked.connect(self._browse)
        self.functions.drag_done.connect(self.mark_function)    # pressing for a drag moved the highlight
        for box in self.pair:
            box.activated.connect(self._pair_edited)

        self.kind.currentIndexChanged.connect(self._page)
        self.raw = None
        self._loading = False                       # True while load() fills the fields
        # every change goes to the selected key right away (the device is only written on demand)
        for signal_ in (self.kind.currentIndexChanged, self.combo.changed, self.sequence.changed,
                        self.text.textEdited, self.layout_box.currentIndexChanged,
                        self.media.currentIndexChanged, self.mouse.currentIndexChanged,
                        self.mouse_mod.currentIndexChanged,
                        self.shortcut.currentIndexChanged, self.audio_target.currentIndexChanged,
                        self.audio_op.currentIndexChanged):
            signal_.connect(self._apply)

    def _mic_help(self, *_):
        data = self.media.currentData()
        name = data[4:] if isinstance(data, str) else None
        self.mic_help.setVisible(name is not None)
        self.mic_button.setVisible(name not in (None, "mute"))
        if name is None:
            return
        key = c.MIC_BY_NAME[name].upper()
        if name == "mute":
            self.mic_help.setText(T("Funktioniert sofort ({key}).").format(key=key))
            self.mic_help.setToolTip(T("Sendet {key}. KDE schaltet damit das Mikrofon stumm, "
                                       "ohne weitere Einrichtung.").format(key=key))
        else:
            action = T("Mikrofonlautstärke erhöhen") if name == "up" else T("Mikrofonlautstärke verringern")
            self.mic_help.setText(T("{key}: in KDE selbst zuweisen (Maus auf diesen Text für die "
                                    "Anleitung).").format(key=key))
            self.mic_help.setToolTip(T("Sendet {key}. Einmal einrichten: erst „Anwenden“, dann in den "
                                       "KDE-Kurzbefehlen unter „Audio-Lautstärke“ bei „{action}“ einen "
                                       "eigenen Kurzbefehl hinzufügen und diese Makropad-Taste drücken.")
                                     .format(key=key, action=action))
            if kde.available():
                self.mic_help.setText(T("Einfacher: den Eintrag „Mikro {what}“ nehmen, der richtet sich "
                                        "selbst ein.").format(what=T("lauter") if name == "up" else T("leiser")))

    def fill_functions(self):
        """(Re)build the function list when the set of audio outputs has changed."""
        outputs = kde.outputs() if kde.available() else None
        if outputs != self._outputs:
            self._outputs = outputs
            self.functions.fill(function_groups(outputs))

    def _choose(self, page, value):
        """An entry of the function list was chosen: set the fields and apply."""
        self._loading = True
        try:
            if page == "media":
                self.media.setCurrentIndex(self.media.findData(value))
            elif page == "mouse":
                self.mouse.setCurrentIndex(self.mouse.findData(value))
            elif page == "shortcut":
                self.shortcut.setCurrentIndex(self.shortcut.findData(value))
            elif page == "launch":
                self.launch_value.clear()
                self.launch_name.clear()
                self.multi_steps, self.multi_name = [], ""
                self.program.setCurrentIndex(-1)
                self.show_launch(value)
            elif page == "audio":
                self.audio_target.setCurrentIndex(self.audio_target.findData(value[0]))
                self.audio_op.setCurrentIndex(self.audio_op.findData(value[1]))
            self.kind.setCurrentIndex(self.PAGES.index(page))
        finally:
            self._loading = False
        self._fit_fields()
        self.error.clear()
        if page == "launch" and value != "mqtt":                # Home Assistant needs no input
            if value == "multi":
                self.multi_button.setFocus()
            else:
                (self.program if value == "program" else self.launch_value).setFocus()
            return                                          # applied once something is entered
        if page in ("combo", "sequence", "text"):
            # only choosing the input kind must not clear the key: apply once there is something
            field = {"combo": self.combo.chords, "sequence": self.sequence.chords, "text": self.text.text()}[page]
            (self.text if page == "text" else getattr(self, page)).setFocus()
            if not field:
                return
        self._apply()

    def mark_function(self):
        """Select the list entry that belongs to the fields."""
        page = self.PAGES[max(self.kind.currentIndex(), 0)]
        value = None
        if page == "media":
            value = self.media.currentData()
        elif page == "mouse":
            value = self.mouse.currentData()
        elif page == "shortcut":
            value = self.shortcut.currentData()
        elif page == "launch":
            value = self.launch_kind
        elif page == "audio":
            value = (self.audio_target.currentData(), self.audio_op.currentData())
        self.functions.select(page, value)

    def _fill_targets(self):
        """Audio outputs that exist right now, plus the microphone."""
        self.audio_target.clear()
        self.audio_target.addItem(T("Gerät wählen …"), None)
        if kde.available():
            for name, label in kde.outputs():
                self.audio_target.addItem(label, name)
        self.audio_target.addItem(T("Mikrofon (Standard)"), kde.MIC)
        self.audio_target.addItem(T("Andere Ausgabe"), kde.OTHER)

    def audio_action(self, op):
        """Macropad action for the chosen device and `op`. Raises ValueError."""
        letter = kde.letter_for(self.audio_target.currentData(), op, self.audio_target.currentText(),
                                self.letters_in_use(), self.current_pair())
        return kde.action_for(letter)

    def show_launch(self, kind):
        """Show the input fields for one kind of launch function."""
        self.launch_kind = kind
        if kind == "program" and not self.program.count():
            for label, path in kde.programs():
                self.program.addItem(label, path)
            self.program.setCurrentIndex(-1)
            self.program.lineEdit().setPlaceholderText(T("Programm suchen …"))
        self.program.setVisible(kind == "program")
        self.launch_row.setVisible(kind not in ("program", "multi", "mqtt"))
        multi = kind == "multi"
        self.multi_button.setVisible(multi)
        self.launch_name.setVisible(kind not in ("multi", "mqtt"))   # they have their own name
        self.launch_hint.setVisible(kind not in ("multi", "mqtt"))
        self.browse.setVisible(kind == "folder")
        name = self.input_id()
        self.press_box.setVisible(kind == "mqtt" and mqtt.can_press(name))
        self.press_box.blockSignals(True)
        self.press_box.setChecked(name in mqtt.load_config()["press_keys"])
        self.press_box.blockSignals(False)
        self.launch_value.setPlaceholderText({"url": "example.org", "folder": "~/Downloads",
                                              "command": T("Befehl, z. B. konsole -e htop")}.get(kind, ""))

    def toggle_press(self, on):
        try:
            mqtt.set_press(self.input_id(), on)
        except OSError as e:
            self.error.setText(str(e))
            return
        self.press_changed.emit()

    @staticmethod
    def run_multi(dialog):
        return dialog.exec()

    def edit_multi(self):
        dialog = MultiDialog(self, self.multi_steps, self.multi_name)
        if self.run_multi(dialog) != QDialog.DialogCode.Accepted or not dialog.steps:
            return
        self.multi_steps, self.multi_name = dialog.steps, dialog.name.text().strip()
        self._apply()
        self.mark_function()

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, T("Ordner wählen"), os.path.expanduser("~"))
        if path:
            self.launch_value.setText(path)
            self._apply()

    def current_pair(self):
        return [box.currentData() for box in self.pair]

    def fill_pair(self):
        """Offer all outputs; preselect the pair in use, else the active output and a virtual (surround) one."""
        outputs = self._outputs or []
        names = [n for n, _ in outputs]
        wanted = next((e["pair"] for e in kde.load().values() if e["target"] == kde.OTHER), None)
        if not wanted and len(names) > 1:
            try:
                active = kde._run("pactl", "get-default-sink").strip()
            except (OSError, subprocess.SubprocessError):
                active = ""
            first = active if active in names else names[0]
            rest = [n for n in names if n != first]
            wanted = [first, next((n for n in rest if n.startswith("effect_input")), rest[0])]
        for i, box in enumerate(self.pair):
            box.blockSignals(True)
            box.clear()
            for name, label in outputs:
                box.addItem(label, name)
            if wanted:
                if box.findData(wanted[i]) < 0:
                    box.addItem(wanted[i], wanted[i])
                box.setCurrentIndex(box.findData(wanted[i]))
            box.blockSignals(False)

    def _pair_edited(self, *_):
        if self._loading:
            return
        if not kde.valid_pair(self.current_pair()):
            self.error.setText(T("Bitte zwei verschiedene Ausgaben wählen."))
            return
        self.error.clear()
        if kde.set_pair(self.current_pair()):
            self.pair_changed()

    def edit_delays(self):
        try:
            action = self.current()
        except ValueError as e:
            self.error.setText(str(e))
            return
        chords = action.chords if action and action.kind == c.KIND_KEYS else []
        if not chords:
            self.error.setText(T("Erst Tasten oder Text eingeben."))
            return
        dlg = DelayDialog(self, chords)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        for ch, ms in zip(chords, dlg.values()):
            ch.delay = ms
        self.load(c.Action(c.KIND_KEYS, chords=chords))      # shows text without pauses as text again
        self.applied.emit(c.Action(c.KIND_KEYS, chords=chords))

    def _page(self, i):
        """Show only the fields of the chosen type (hidden pages take no space)."""
        self.stack.setCurrentIndex(i)
        for n in range(self.stack.count()):
            w = self.stack.widget(n)
            w.setSizePolicy(QSizePolicy.Policy.Preferred,
                            QSizePolicy.Policy.Preferred if n == i else QSizePolicy.Policy.Ignored)
        self.stack.adjustSize()
        self._fit_fields()

    def _fit_fields(self):
        """Without input fields the space belongs to the function list."""
        other = self.PAGES[max(self.stack.currentIndex(), 0)] == "audio" and \
            self.audio_target.currentData() == kde.OTHER
        if other and not self.pair_box.isVisibleTo(self):
            self.fill_pair()
        self.pair_box.setVisible(other)
        page = self.PAGES[max(self.stack.currentIndex(), 0)]
        mic = page == "media" and isinstance(self.media.currentData(), str)
        self.stack.setVisible(page in ("combo", "sequence", "text", "mouse", "audio", "launch") or mic)

    def _with_clear(self, w):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(w)
        pick = QToolButton()
        pick.setIcon(icon("input-keyboard"))
        if pick.icon().isNull():
            pick.setText("⌨")
        pick.setToolTip(T("Taste auswählen"))
        pick.clicked.connect(lambda: self._pick_into(w))
        h.addWidget(pick)
        b = QToolButton()
        b.setIcon(icon("edit-clear"))
        if b.icon().isNull():
            b.setText("✕")
        b.setToolTip(T("Leeren"))
        b.clicked.connect(w.clear_chords)
        h.addWidget(b)
        return box

    def _pick_into(self, w):
        """Key picker: replaces the combination, or appends to the sequence."""
        chord = KeyPicker.ask(self)
        if not chord:
            return
        chords = [chord] if w.single else w.chords + [chord]
        if sum(len(ch.mods) + (1 if ch.usage else 0) for ch in chords) > c.MAX_ENTRIES:
            self.error.setText(T("Zu viele Tasten (höchstens {n}).").format(n=c.MAX_ENTRIES))
            return
        w.set_chords(chords)
        w.changed.emit()

    def load(self, action):
        """Show an action in the editor (without applying anything)."""
        self._loading = True
        try:
            self.fill_functions()
            self._load(action)
            self._fit_fields()
            self.mark_function()
        finally:
            self._loading = False

    def _load(self, action):
        self.error.clear()
        self.raw = None
        # empty all fields, so nothing of the previously selected key can slip into this one
        self.combo.set_chords([])
        self.sequence.set_chords([])
        self.text.clear()
        self.media.setCurrentIndex(first_choice(self.media))
        self.shortcut.setCurrentIndex(0)
        self._fill_targets()
        self.audio_target.setCurrentIndex(0)
        self.audio_op.setCurrentIndex(0)
        self.mouse.setCurrentIndex(0)
        self.mouse_mod.setCurrentIndex(0)
        self.multi_steps, self.multi_name = [], ""
        page = 0
        typed = c.chords_to_text(action.chords, self.layout_box.currentData()) \
            if action.kind == c.KIND_KEYS and len(action.chords) > 1 else None
        letter = kde.letter_of(action)
        entry = kde.load().get(letter) if letter and kde.available() else None
        mic = c.mic_of(action)
        if entry and entry["target"] == kde.LAUNCH:
            page = 8
            self.show_launch(entry["op"])
            if entry["op"] == "program":
                if self.program.findData(entry["value"]) < 0:       # program not installed here
                    self.program.addItem(entry.get("label", entry["value"]), entry["value"])
                self.program.setCurrentIndex(self.program.findData(entry["value"]))
            elif entry["op"] == "multi":
                self.multi_steps = kde.steps_of(entry["value"])
                self.multi_name = entry.get("label", "")
            else:
                self.launch_value.setText(entry["value"])
            self.launch_name.setText(entry.get("label", ""))
        elif entry:
            page = 7
            if self.audio_target.findData(entry["target"]) < 0:         # device not connected right now
                self.audio_target.addItem(entry.get("label", entry["target"]), entry["target"])
            self.audio_target.setCurrentIndex(self.audio_target.findData(entry["target"]))
            self.audio_op.setCurrentIndex(self.audio_op.findData(entry["op"]))
        elif mic:
            page = 4
            self.media.setCurrentIndex(self.media.findData("mic:" + mic[0]))
        elif typed:
            page = 3
            self.text.setText(typed)
            self.sequence.set_chords(action.chords)
        elif action.kind == c.KIND_KEYS:
            if len(action.chords) == 1:
                page = 1
                self.combo.set_chords(action.chords)
                self.sequence.set_chords(action.chords)
            else:
                page = 2
                self.sequence.set_chords(action.chords)
                self.combo.set_chords([])
        elif action.kind == c.KIND_MEDIA:
            page = 4
            i = self.media.findData(action.media)
            if i < 0:
                self.media.addItem(f"0x{action.media:03X}", action.media)
                i = self.media.count() - 1
            self.media.setCurrentIndex(i)
        elif action.kind == c.KIND_MOUSE:
            page = 5
            value = (action.buttons, action.wheel, action.dx, action.dy)
            i = self.mouse.findData(next((n for n, _, v in c.MOUSE_ACTIONS if v == value), None))
            self.mouse.setCurrentIndex(max(i, 0))
            self.mouse_mod.setCurrentIndex(max(self.mouse_mod.findData(action.mouse_mod), 0))
        elif action.kind != c.KIND_NONE:
            self.raw = action                                        # unknown kind: kept as it is
        self.kind.setCurrentIndex(page)

    def current(self):
        """Action from the editor fields. Raises ValueError."""
        page = self.PAGES[self.kind.currentIndex()]
        if page == "off":
            return self.raw or c.Action()
        if page == "combo":
            return c.Action(c.KIND_KEYS, chords=list(self.combo.chords)) if self.combo.chords else c.Action()
        if page == "sequence":
            a = c.Action(c.KIND_KEYS, chords=list(self.sequence.chords))
            a.entries()
            return a if a.chords else c.Action()
        if page == "text":
            a = c.Action(c.KIND_KEYS, chords=c.text_to_chords(self.text.text(), self.layout_box.currentData()))
            for new, previous in zip(a.chords, self.sequence.chords):
                if (new.mods, new.usage) == (previous.mods, previous.usage):
                    new.delay = previous.delay
            a.entries()
            return a if a.chords else c.Action()
        if page == "launch":
            kind = self.launch_kind
            name = self.launch_name.text().strip()
            if kind == "mqtt":
                value, name = self.input_id(), ""
            elif kind == "multi":
                if not self.multi_steps:
                    return None
                value, name = kde.pack_steps(self.multi_steps), self.multi_name
            elif kind == "program":
                value = self.program.currentData()
                if not value or self.program.currentText() != self.program.itemText(self.program.currentIndex()):
                    return None
                name = name or self.program.currentText()
            else:
                value = self.launch_value.text()
                if not value.strip():
                    return None
            return kde.action_for(kde.letter_for_launch(kind, value, name, self.letters_in_use()))
        if page == "audio":
            if self.audio_target.currentData() is None:
                return None                                          # nothing chosen yet
            return self.audio_action(self.audio_op.currentData())
        if page == "shortcut":
            keys = self.shortcut.currentData()
            return c.parse_action("keys:" + keys) if keys else None      # nothing chosen yet
        if page == "media":
            data = self.media.currentData()
            if isinstance(data, str):                       # microphone entries are F keys
                return c.mic_action(data[4:])
            return c.Action(c.KIND_MEDIA, media=data)
        b, w, dx, dy = c.MOUSE_BY_NAME[self.mouse.currentData()]
        return c.Action(c.KIND_MOUSE, mouse_mod=self.mouse_mod.currentData(), buttons=b, wheel=w, dx=dx, dy=dy)

    def _apply(self, *_):
        if self._loading:
            return
        try:
            a = self.current()
        except ValueError as e:
            self.error.setText(str(e))
            return
        self.error.clear()
        if a is None:
            return
        if self.kind.currentIndex() != 0:
            self.raw = None
        self.applied.emit(a)


# ---------------------------------------------------------------- the macropad picture
def wrap_label(metrics, text, width, max_lines):
    """Break a label into at most max_lines lines of the given pixel width (breaks after spaces
    and '+'); whatever still does not fit is shortened with '…'."""
    parts = re.findall(r"[^ +,]+[ +,]*|[ +,]+", text)
    lines, line = [], ""
    for i, part in enumerate(parts):
        if not line or metrics.horizontalAdvance((line + part).rstrip()) <= width:
            line += part
            continue
        if len(lines) == max_lines - 1:                        # last line: keep the rest, elide below
            line += "".join(parts[i:])
            break
        lines.append(line.rstrip())
        line = part
    lines.append(line.rstrip())
    return "\n".join(metrics.elidedText(x, Qt.TextElideMode.ElideRight, width) for x in lines)


KEY_MIME = "application/x-vbestlife-macropad-key"
FUNCTION_MIME = "application/x-vbestlife-macropad-function"      # an entry dragged from the function list


class KeyButton(QToolButton):
    """A key or knob button that can be dragged onto another one."""
    dropped = pyqtSignal(int, int, bool)                       # source key, target key, copy (Ctrl held)
    function_dropped = pyqtSignal(int, str, object)            # target key, editor page, value

    def __init__(self, kid):
        super().__init__()
        self.kid = kid
        self._press = None
        self.setAcceptDrops(True)

    def mousePressEvent(self, ev):
        self._press = ev.position().toPoint() if ev.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        self._press = None
        super().mouseReleaseEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._press is None or not ev.buttons() & Qt.MouseButton.LeftButton or \
                (ev.position().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance():
            return super().mouseMoveEvent(ev)
        grabbed, spot = self.grab(), self._press
        self._press = None
        self.setDown(False)                                    # this is not a click any more
        drag = QDrag(self)
        data = QMimeData()
        data.setData(KEY_MIME, str(self.kid).encode())
        drag.setMimeData(data)
        drag.setPixmap(grabbed)
        drag.setHotSpot(spot)
        drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, Qt.DropAction.MoveAction)

    def _source(self, ev):
        """Key being dragged over this button, if it comes from this window."""
        source = ev.source()
        if ev.mimeData().hasFormat(KEY_MIME) and isinstance(source, KeyButton) and \
                source.window() is self.window() and source is not self:
            return source.kid
        return None

    def dragEnterEvent(self, ev):
        if self._source(ev) is not None or ev.mimeData().hasFormat(FUNCTION_MIME):
            ev.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, ev):
        if ev.mimeData().hasFormat(FUNCTION_MIME):
            try:
                page, value = json.loads(bytes(ev.mimeData().data(FUNCTION_MIME)).decode())
            except (ValueError, TypeError):
                return
            ev.acceptProposedAction()
            self.function_dropped.emit(self.kid, page, tuple(value) if isinstance(value, list) else value)
            return
        source = self._source(ev)
        if source is not None:
            copy = bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
            ev.acceptProposedAction()
            self.dropped.emit(source, self.kid, copy)


class PadView(QWidget):
    """The macropad as it lies on the desk: a 4x4 grid of square keys and 3 knobs.
    Every knob has three square buttons side by side (turn left / press / turn right). With the knobs
    at a side, the three knobs share exactly the height of the keys.

    rotation = where the knobs are, seen by the user:
      0 = back (default, knobs above the keys), 90 = right, 180 = front, 270 = left.
    The device itself is turned clockwise by that angle, so key and knob positions turn with it.
    """
    selected = pyqtSignal(int)
    context = pyqtSignal(int, object)                  # key id, global position (right click)
    moved = pyqtSignal(int, int, bool)                 # drag and drop: source, target, copy
    function_dropped = pyqtSignal(int, str, object)    # a function from the list: key, page, value
    ROTATIONS = (0, 90, 180, 270)
    KEY, GAP = 76, 6                                   # edge length of a key, space between keys
    GRID = 4 * KEY + 3 * GAP
    TITLE = 16                                         # height of the "Knob n" line
    KNOB_GAP = 4                                       # space between the 3 buttons of a knob
    SIDE_KNOB = (GRID - 2 * GAP) // 3 - TITLE          # square edge: 3 knobs fill the height of the keys
    FLAT_KNOB = 62                                     # square edge above / below the keys (9 in a row)

    def knob_edge(self):
        return self.SIDE_KNOB if getattr(self, "rotation", 0) in (90, 270) else self.FLAT_KNOB

    def __init__(self, rotation=0):
        super().__init__()
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        for n in range(c.N_KNOBS):
            for part in range(3):
                self._button(c.N_BUTTONS + 1 + 3 * n + part, "←●→"[part])
        for kid in range(1, c.N_BUTTONS + 1):
            self._button(kid, str(kid)).setFixedSize(self.KEY, self.KEY)
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(0, 0, 0, 0)
        self.body = None
        self.set_rotation(rotation)

    @staticmethod
    def cell(kid, rotation):
        """(row, column) of key 1..16 in the 4x4 grid for an orientation (where the knobs are).
        The device numbers its keys row by row, starting top left, with the knobs on the RIGHT."""
        r, col = divmod(kid - 1, 4)
        turned = (rotation - 90) % 360                     # clockwise turn away from "knobs right"
        return {0: (r, col), 90: (col, 3 - r), 180: (3 - r, 3 - col), 270: (3 - col, r)}[turned]

    def set_rotation(self, rotation):
        """Lay out keys and knobs for one orientation (rebuilds the widget tree, keeps the buttons)."""
        self.rotation = rotation if rotation in self.ROTATIONS else 0
        side = self.rotation in (90, 270)
        body = QWidget()
        main = QGridLayout(body)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(2 * self.GAP)

        grid = QGridLayout()
        grid.setSpacing(self.GAP)
        for kid in range(1, c.N_BUTTONS + 1):
            grid.addWidget(self.buttons[kid], *self.cell(kid, self.rotation))

        knobs = QVBoxLayout() if side else QHBoxLayout()
        knobs.setSpacing(self.GAP if side else 2 * self.GAP)
        knobs.setContentsMargins(0, 0, 0, 0)
        # Knob 1 is left when the knobs are at the back; turning the pad moves it around clockwise:
        # right side -> top, front -> right, left side -> bottom.
        order = list(range(c.N_KNOBS))
        if self.rotation in (180, 270):
            order.reverse()
        edge = self.knob_edge()
        free = self.GRID - 2 * self.GAP                # height of the 3 knob blocks at a side
        spans = [free // 3 + (1 if i < free % 3 else 0) for i in range(3)]
        for span, n in zip(spans, order):
            block = QWidget()
            column = QVBoxLayout(block)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(0)
            title = QLabel(T("Regler {n}").format(n=n + 1))
            font = title.font()
            font.setBold(True)
            font.setPointSizeF(max(7.0, font.pointSizeF() - 1.0))
            title.setFont(font)
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            title.setFixedHeight(self.TITLE)
            column.addWidget(title)
            if side:
                column.addStretch()                    # a spare pixel goes between title and buttons
            row = QHBoxLayout()
            row.setSpacing(self.KNOB_GAP)
            for part in range(3):                      # left, press, right side by side
                b = self.buttons[c.N_BUTTONS + 1 + 3 * n + part]
                b.setFixedSize(edge, edge)
                row.addWidget(b)
            column.addLayout(row)
            block.setFixedSize(3 * edge + 2 * self.KNOB_GAP, span if side else self.TITLE + edge)
            knobs.addWidget(block)

        pos = {0: ((0, 0), (1, 0)), 180: ((1, 0), (0, 0)),
               90: ((0, 1), (0, 0)), 270: ((0, 0), (0, 1))}[self.rotation]
        main.addLayout(knobs, *pos[0], Qt.AlignmentFlag.AlignTop)
        main.addLayout(grid, *pos[1], Qt.AlignmentFlag.AlignTop if side else Qt.AlignmentFlag.AlignHCenter)

        if self.body is not None:                      # buttons now belong to the new body
            self.outer.removeWidget(self.body)
            self.body.hide()
            self.body.deleteLater()
        self.body = body
        self.outer.addWidget(body, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        body.show()                        # a widget that is not shown yet would not count for the size
        if getattr(self, "_shown", None):
            self.show_actions(*self._shown)

    def _button(self, kid, title):
        b = KeyButton(kid)
        b.dropped.connect(self.moved.emit)
        b.function_dropped.connect(self.function_dropped.emit)
        b.setCheckable(True)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        b.setProperty("title", title)
        self.group.addButton(b, kid)
        b.clicked.connect(lambda _, k=kid: self.selected.emit(k))
        b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        b.customContextMenuRequested.connect(
            lambda pos, k=kid, w=b: (self.selected.emit(k), self.context.emit(k, w.mapToGlobal(pos))))
        self.buttons[kid] = b
        return b

    def show_actions(self, actions, changed):
        self._shown = (actions, changed)
        for kid, b in self.buttons.items():
            a = actions[kid - 1]
            text = a.describe() if a.kind != c.KIND_NONE else "–"
            b.setToolTip(f"{c.key_label(kid)}: {text}")
            # shorter wording on the buttons, the tooltip keeps the full text
            for full, brief in (("Mausrad hoch", T("Rad hoch")), ("Mausrad runter", T("Rad runter"))):
                text = text.replace(T(full), brief)
            font = QFont(self.font())
            knob = kid > c.N_BUTTONS
            font.setPointSizeF(max(7.0, font.pointSizeF() - (1.5 if knob else 1.0)))
            font.setBold(kid in changed)
            b.setFont(font)
            metrics = QFontMetrics(font)
            edge = self.knob_edge() if knob else self.KEY
            lines = max(1, min(4, (edge - 6) // metrics.height() - 1))          # one line is the title
            # the style needs about 6 px on each side, otherwise it shortens the text itself
            b.setText(f"{b.property('title')}\n{wrap_label(metrics, text, edge - 12, lines)}")
            # orange frame = changed but not written yet; blue background = selected key
            border = "2px solid #e0a030" if kid in changed else "1px solid palette(mid)"
            b.setStyleSheet(f"QToolButton {{ border: {border}; border-radius: 6px; padding: 0; background: palette(button); }}"
                            "QToolButton:checked { background: palette(highlight); color: palette(highlighted-text); }")

    def select(self, kid):
        self.buttons[kid].setChecked(True)


# ---------------------------------------------------------------- lighting
def default_lights():
    """Placeholder until the macropad has been read (all white, mode 0)."""
    return {layer: (0, [(255, 255, 255)] * c.N_LEDS) for layer in c.LAYERS}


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
        left = QWidget()
        self.grid = QGridLayout(left)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(6)
        self.tiles = []
        for i in range(c.N_LEDS):
            b = QToolButton()
            b.setFixedSize(56, 56)
            b.setText(str(i + 1))
            b.installEventFilter(self)                      # press and drag paint, right click picks up
            self.tiles.append(b)
        lay.addWidget(left, 0, Qt.AlignmentFlag.AlignTop)
        right = QVBoxLayout()
        row = QHBoxLayout()
        row.addWidget(QLabel(T("Modus:")))
        self.mode_box = QComboBox()
        for m in c.LIGHT_MODES:
            self.mode_box.addItem(f"{m} – {T(c.LIGHT_MODE_NAMES[m])}", m)
        self.mode_box.activated.connect(lambda _i: self.emit(self.mode_box.currentData(), self.colors))
        row.addWidget(self.mode_box, 1)
        right.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel(T("Pinsel:")))
        self.brush_button = QToolButton()
        self.brush_button.setFixedSize(64, 30)
        self.brush_button.setToolTip(T("Farbe wählen"))
        self.brush_button.clicked.connect(lambda _c=False: self.choose_brush())
        row.addWidget(self.brush_button)
        for text, ico, fn in ((T("Farbe wählen …"), "color-picker", self.choose_brush),
                              (T("Zu Favoriten"), "bookmark-new", self.add_favorite)):
            b = QPushButton(icon(ico), text)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            row.addWidget(b)
        row.addStretch()
        right.addLayout(row)
        self.swatches = {}
        for name, title in (("favorites", T("Favoriten")), ("recent", T("Zuletzt benutzt"))):
            right.addWidget(QLabel(title))
            grid = QGridLayout()
            grid.setSpacing(4)
            grid.setAlignment(Qt.AlignmentFlag.AlignLeft)
            right.addLayout(grid)
            self.swatches[name] = grid
        row = QHBoxLayout()
        for text, ico, fn in ((T("Alle Tasten einfärben"), "color-fill", self.fill),
                              (T("Auf alle 3 Ebenen übernehmen"), "edit-copy", self.all_layers.emit)):
            b = QPushButton(icon(ico), text)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            row.addWidget(b)
        right.addLayout(row)
        right.addWidget(hint(T("Tasten anklicken oder darüberziehen zum Einfärben, Rechtsklick übernimmt die Farbe "
                               "einer Taste. Geschrieben wird erst mit „Anwenden“.")))
        right.addWidget(hint(T("Jede Ebene (unten wählbar) hat ihr eigenes Licht. Nach dem Schreiben zeigt das "
                               "Makropad die hier gewählte Ebene, auch wenn eine andere aktiv ist. Einmal die "
                               "Ebene umschalten, dann stimmt die Anzeige.")))
        right.addStretch()
        lay.addLayout(right, 1)
        self.fill_swatches()
        self.set_brush(self.brush)

    def set_rotation(self, rotation):
        for i, b in enumerate(self.tiles):
            self.grid.addWidget(b, *PadView.cell(i + 1, rotation))

    def show_light(self, mode, colors):
        self.mode, self.colors = mode, [tuple(x) for x in colors]
        self.mode_box.setCurrentIndex(self.mode_box.findData(mode))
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


# ---------------------------------------------------------------- main window
class Window(QMainWindow):
    def __init__(self, demo=False):
        super().__init__()
        self.setWindowTitle(T("Makropad"))
        self.setWindowIcon(QIcon(ICON_FILE))
        self.demo = demo
        self.device = None                       # {'path', 'events', ...}
        self.info = None                         # (layout, firmware)
        self.stored = c.empty_config()           # state in the macropad (as last read / written)
        self.raw = None                          # raw answers of the last read (for backups)
        self.edit = c.empty_config()             # state in the window
        self.layer = 1
        self.key = 1
        self.worker = None
        self.events = None
        self.clip = None                         # copied action
        self.log_dialog = None
        self._profile_cache = {}
        self.undo_stack, self.redo_stack = [], []
        self._history_base, self._last_state, self._last_change = None, None, (None, 0.0)
        c.set_selected(load_settings().get("device"))
        self.light_stored = default_lights()     # lighting in the macropad
        self.light_edit = default_lights()       # lighting in the window
        self.tray = None
        self.quitting = False
        try:
            self.library = macropad_library.load()
        except ValueError as e:
            log.warning("Bibliothek: %s", e)
            self.library = []

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._keys_tab(), icon("input-keyboard"), T("Tasten"))
        self.tabs.addTab(self._library_tab(), icon("document-multiple"), T("Bibliothek"))
        self.light_tab = LightTab()
        self.light_tab.set_rotation(self.pad.rotation)
        self.light_tab.changed.connect(self.set_light)
        self.light_tab.all_layers.connect(self.light_to_all)
        self.tabs.addTab(self.light_tab, icon("color-management"), T("Beleuchtung"))
        self.tabs.addTab(self._profile_tab(), icon("document-multiple"), T("Profile"))
        self.tabs.addTab(self._backup_tab(), icon("document-save"), T("Sicherung"))
        root.addWidget(self.tabs, 1)
        root.addLayout(self._action_bar())              # layer and actions at the bottom
        self.settings_dialog = PageDialog(self, T("Einstellungen"), self._settings())
        self.info_dialog = PageDialog(self, T("Info"), self._info())

        self.statusBar().setSizeGripEnabled(False)
        self.status = QLabel()
        self.statusBar().addWidget(self.status, 1)
        self.changes_label = QLabel()
        self.test_label = QLabel()
        self.statusBar().addPermanentWidget(self.changes_label)
        self.statusBar().addPermanentWidget(self.test_label)
        for ico, tip, fallback, dlg in (("configure", T("Einstellungen"), "⚙", self.settings_dialog),
                                        ("help-about", T("Info"), "ⓘ", self.info_dialog)):
            b = tool_button(ico, tip, fallback)
            b.setAutoRaise(True)
            b.clicked.connect(lambda _c=False, d=dlg: self.open_info() if d is self.info_dialog else d.open_front())
            self.statusBar().addPermanentWidget(b)
        if self.tray_box.isChecked():
            self.set_tray(True)
        self.refresh()
        self.fit_window()
        if demo:
            self._set_status(T("Ohne Makropad (Demo)"))
        else:
            QTimer.singleShot(0, self.read)

    def fit_window(self):
        """Fixed, compact window size that follows from the content (font and scaling of the system)."""
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        widget = self.pad.body
        while widget is not None:                      # recompute all sizes from the pad upwards
            if widget.layout():
                widget.layout().invalidate()
                widget.layout().activate()
            widget.updateGeometry()
            widget = widget.parentWidget()
        self.setFixedSize(self.sizeHint())

    # -- tabs
    def _keys_tab(self):
        w = QWidget()
        lay = QHBoxLayout(w)
        self.pad = PadView(load_settings().get("rotation", 0))
        self.pad.selected.connect(self.set_key)
        self.pad.context.connect(self.key_context_menu)
        self.pad.moved.connect(self.move_key)
        # queued: assigning may rebuild things while the drag is still running
        self.pad.function_dropped.connect(self.drop_function, Qt.ConnectionType.QueuedConnection)
        lay.addWidget(self.pad, 0, Qt.AlignmentFlag.AlignVCenter)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        lay.addWidget(line)
        panel = QWidget()
        panel.setFixedWidth(380)
        panel.setMinimumHeight(480)                      # sets the window height
        right = QVBoxLayout(panel)
        right.setContentsMargins(0, 0, 0, 0)
        self.editor = ActionEditor()
        self.editor.applied.connect(self.apply_action)
        self.editor.press_changed.connect(self.announce_triggers)
        self.editor.letters_in_use = self.audio_letters_in_use
        self.editor.input_id = lambda: mqtt.input_id(self.layer, self.key)
        self.editor.knob_button.clicked.connect(self.assign_knob_audio)
        self.editor.functions.key_dropped.connect(self.clear_key, Qt.ConnectionType.QueuedConnection)
        # other devices chosen: offer to update KDE right away (the macropad itself does not change)
        self.editor.pair_changed = lambda: kde.installed() and QTimer.singleShot(0, self.sync_kde)
        right.addWidget(self.editor, 1)
        b = tool_button("edit-undo", T("Taste auf Werkseinstellung"), "↶")
        b.clicked.connect(lambda: self.set_action(self.key, c.factory_action(self.key)))
        more = tool_button("application-menu", T("Kopieren, Einfügen, Bibliothek …"), "≡")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        more.setMenu(QMenu(more))
        more.menu().aboutToShow.connect(lambda m=more.menu(): self.fill_key_menu(m, self.key))
        side = self.editor.functions.search.sizeHint().height()
        for button in (b, more):
            button.setFixedSize(side, side)                  # as high as the search field
            self.editor.functions.top.addWidget(button)
        lay.addWidget(panel)
        return w

    def _action_bar(self):
        """Below the tabs: layer on the left, write / factory / reload on the right."""
        bar = QHBoxLayout()
        layer_menu = tool_button("document-edit", T("Ebene kopieren, zurücksetzen, leeren …"), "✎")
        layer_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        layer_menu.setMenu(QMenu(layer_menu))
        layer_menu.menu().aboutToShow.connect(lambda m=layer_menu.menu(): self.fill_layer_menu(m))
        bar.addWidget(layer_menu)
        self.layer_box = QComboBox()
        self.layer_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.layer_box.setMinimumContentsLength(16)
        for layer in c.LAYERS:
            self.layer_box.addItem(T("Ebene {n}").format(n=layer), layer)
        self.layer_box.currentIndexChanged.connect(lambda _i: self.set_layer(self.layer_box.currentData()))
        bar.addWidget(self.layer_box)
        bar.addStretch()
        self.write_btn = QPushButton(icon("document-save"), T("Anwenden"))
        self.write_btn.setToolTip(T("Ins Makropad schreiben"))
        self.write_btn.setDefault(True)
        self.write_btn.clicked.connect(self.write)
        bar.addWidget(self.write_btn)
        b = QPushButton(icon("edit-undo"), T("Werkseinstellung"))
        b.setToolTip(T("Ebene auf Werkszustand (erst mit „Anwenden“ geschrieben)"))
        b.clicked.connect(lambda: self.replace_layer(c.factory_layer()))
        bar.addWidget(b)
        self.undo_button = tool_button("edit-undo", T("Letzten Schritt rückgängig (Strg+Z, wiederholen: Strg+Umschalt+Z)"), "↶")
        self.undo_button.clicked.connect(self.undo)
        bar.addWidget(self.undo_button)
        for keys, fn in ((QKeySequence.StandardKey.Undo, self.undo), (QKeySequence("Ctrl+Shift+Z"), self.redo)):
            QShortcut(QKeySequence(keys), self).activated.connect(fn)
        self.read_btn = tool_button("view-refresh", T("Neu laden (verwirft ungeschriebene Änderungen)"), "⟳")
        self.read_btn.clicked.connect(self.read)
        bar.addWidget(self.read_btn)
        return bar

    def _backup_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(hint(T("Vor jedem Schreiben wird der alte Zustand gesichert. "
                             "Eine geladene Sicherung wird erst mit „Anwenden“ ins Makropad geschrieben.")))
        row = QHBoxLayout()
        self.backup_list = QListWidget()
        self.backup_list.itemDoubleClicked.connect(lambda it: self.load_into_window(
            os.path.join(c.backup_dir(), it.data(Qt.ItemDataRole.UserRole))))
        row.addWidget(self.backup_list, 1)
        buttons = QVBoxLayout()
        for text, ico, fn in (
                (T("Sicherung laden"), "document-revert", lambda: self.backup_list.currentItem() and
                 self.load_into_window(os.path.join(c.backup_dir(), self.backup_list.currentItem().data(Qt.ItemDataRole.UserRole)))),
                (T("Datei importieren …"), "document-import", self.import_file),
                (T("Datei exportieren …"), "document-export", self.export_file),
                (T("Ordner öffnen"), "folder-open", lambda: subprocess.Popen(["xdg-open", c.backup_dir()]))):
            b = QPushButton(icon(ico), text)
            b.clicked.connect(fn)
            buttons.addWidget(b)
        buttons.addStretch()
        row.addLayout(buttons)
        lay.addLayout(row)
        self.fill_backups()
        return w

    # -- dialogs behind the two buttons in the status bar
    def _settings(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        box = QGroupBox(T("Sprache"))
        f = QFormLayout(box)
        lang = QComboBox()
        for key, text in (("system", T("System")), ("de", "Deutsch"), ("en", "English")):
            lang.addItem(text, key)
        lang.setCurrentIndex(max(lang.findData(i18n.saved()), 0))
        lang.setToolTip(T("Nach dem Wechsel startet das Fenster neu."))
        lang.activated.connect(lambda _i: self.set_language(lang, lang.currentData()))
        f.addRow(T("Sprache:"), lang)
        lay.addWidget(box)

        box = QGroupBox(T("Anzeige"))
        f = QFormLayout(box)
        orient = QComboBox()
        for deg, text in ((0, T("Regler hinten")), (90, T("Regler rechts")),
                          (180, T("Regler vorne")), (270, T("Regler links"))):
            orient.addItem(text, deg)
        orient.setCurrentIndex(max(orient.findData(self.pad.rotation), 0))
        orient.setToolTip(T("Wie das Makropad auf dem Tisch liegt. Ändert nur die Anzeige."))
        orient.currentIndexChanged.connect(lambda: self.set_rotation(orient.currentData()))
        f.addRow(T("Ausrichtung:"), orient)
        lay.addWidget(box)

        lay.addWidget(self.device_settings())

        box = QGroupBox(T("Sicherungen"))
        f = QFormLayout(box)
        keep = QSpinBox()
        keep.setRange(c.KEEP_MIN, c.KEEP_MAX)
        keep.setValue(int(load_settings().get("keep_backups", c.KEEP_BACKUPS)))
        c.KEEP_BACKUPS = keep.value()

        def set_keep():
            c.KEEP_BACKUPS = keep.value()
            save_setting("keep_backups", keep.value())
            c.prune_backups()
            self.fill_backups()
        keep.editingFinished.connect(set_keep)             # only a finished input deletes old files
        keep.setToolTip(T("Ältere Sicherungen werden automatisch gelöscht. Die Standard-Sicherung (Ausgangszustand) "
                          "bleibt zusätzlich immer erhalten."))
        f.addRow(T("Sicherungen behalten:"), keep)
        f.addRow(hint(T("Dazu kommt immer die Standard-Sicherung (Ausgangszustand).")))
        lay.addWidget(box)

        box = QGroupBox(T("Tray-Symbol"))
        v = QVBoxLayout(box)
        self.tray_box = QCheckBox(T("Tray-Symbol anzeigen"))
        self.tray_close_box = QCheckBox(T("Beim Schließen des Fensters im Tray weiterlaufen"))
        settings = load_settings()
        self.tray_box.setChecked(bool(settings.get("tray", False)))
        self.tray_close_box.setChecked(bool(settings.get("tray_close", True)))
        self.tray_box.setEnabled(QSystemTrayIcon.isSystemTrayAvailable())
        self.tray_close_box.setEnabled(self.tray_box.isChecked())
        self.tray_box.toggled.connect(self.set_tray)
        self.tray_box.toggled.connect(self.tray_close_box.setEnabled)
        self.tray_close_box.toggled.connect(lambda on: save_setting("tray_close", on))
        v.addWidget(self.tray_box)
        v.addWidget(self.tray_close_box)
        auto = QCheckBox(T("Beim Anmelden automatisch starten (minimiert im Tray, falls aktiv)"))
        auto.setChecked(os.path.exists(AUTOSTART_FILE))
        auto.toggled.connect(self.set_autostart)
        v.addWidget(auto)
        lay.addWidget(box)

        if kde.available():
            box = QGroupBox(T("KDE-Eintrag „Makropad“"))
            row = QHBoxLayout(box)
            b = QPushButton(icon("view-refresh"), T("In KDE eintragen"))
            b.clicked.connect(lambda: self.sync_kde())
            row.addWidget(b)
            b = QPushButton(icon("edit-delete"), T("Aus KDE entfernen"))
            b.clicked.connect(self.remove_kde)
            row.addWidget(b)
            b = QPushButton(icon("object-locked"), T("Kombinationen sperren …"))
            b.clicked.connect(lambda _c=False: self.edit_locks())
            row.addWidget(b)
            lay.addWidget(box)

        if kde.available():
            box = QGroupBox(T("Home Assistant"))
            row = QHBoxLayout(box)
            b = QPushButton(icon("network-server"), T("MQTT einrichten …"))
            b.clicked.connect(lambda _c=False: self.edit_mqtt())
            row.addWidget(b)
            lay.addWidget(box)

        box = QGroupBox(T("Alle Ebenen"))
        row = QHBoxLayout(box)
        b = QPushButton(icon("edit-clear-all"), T("Alle Tasten leeren …"))
        b.clicked.connect(self.clear_all)
        row.addWidget(b)
        b = QPushButton(icon("edit-undo"), T("Alles auf Werkszustand …"))
        b.clicked.connect(self.factory_all)
        row.addWidget(b)
        lay.addWidget(box)
        lay.addStretch()
        return w

    def _info(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        title = QLabel(f"VBESTLIFE Macropad for Linux {c.VERSION}")
        f = title.font()
        f.setBold(True)
        title.setFont(f)
        lay.addWidget(title)
        lay.addWidget(hint(T("Dieses Programm ist nicht vom Hersteller.")))
        self.info_values = {}

        def box(title_, rows):
            group = QGroupBox(title_)
            form = QFormLayout(group)
            for key, text in rows:
                value = QLabel("–")
                value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                value.setWordWrap(True)
                self.info_values[key] = value
                form.addRow(text, value)
            lay.addWidget(group)

        box(T("Programm"), (("version", T("Version:")), ("license", T("Lizenz:")),
                            ("session", T("Fenstersystem:")), ("language", T("Sprache:"))))
        box(T("Makropad"), (("status", T("Status:")), ("path", T("Gerät:")), ("port", T("Anschluss:")),
                            ("layout", T("Tasten und Regler:")), ("firmware", T("Firmware:"))))
        box(T("Dateien und Ordner"), (("backups", T("Sicherungen:")), ("library", T("Bibliothek:")),
                                      ("logfile", T("Logdatei:")), ("settings", T("Einstellungen:"))))
        row = QHBoxLayout()
        b = QPushButton(icon("view-refresh"), T("Aktualisieren"))
        b.clicked.connect(self.fill_info)
        row.addWidget(b)
        b = QPushButton(icon("text-x-log"), "Log …")
        b.clicked.connect(lambda: self.show_log())
        row.addWidget(b)
        b = QPushButton(icon("document-properties"), T("Änderungen am System …"))
        b.clicked.connect(lambda _c=False: self.run_dialog(ChangesDialog(self)))
        row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        lay.addStretch()
        return w

    def fill_info(self):
        """Current values of the info window."""
        dev = None if self.demo else c.find_device()
        connected = bool(dev and self.info)
        values = {"version": c.VERSION, "license": "GPL-3.0-or-later",
                  "session": f"{os.environ.get('XDG_CURRENT_DESKTOP', '?')} "
                             f"({QApplication.platformName()})",
                  "language": {"de": "Deutsch", "en": "English"}.get(i18n.LANG, i18n.LANG),
                  "status": T("Verbunden") if connected else T("Nicht verbunden"),
                  "path": dev["path"] if dev else "–", "port": dev["port"] if dev else "–",
                  "layout": f"{self.info[0][0]} + {self.info[0][1]}" if connected else "–",
                  "firmware": str(self.info[1]) if connected else "–",
                  "backups": c.backup_dir(), "library": macropad_library.path(),
                  "logfile": macropad_log.LOG_FILE, "settings": i18n.CONF_DIR}
        for key, value in values.items():
            self.info_values[key].setText(value)

    def open_info(self):
        self.fill_info()
        self.info_dialog.open_front()

    # -- several macropads
    def device_settings(self):
        """Settings box to choose between several connected macropads."""
        box = QGroupBox(T("Makropad"))
        row = QHBoxLayout(box)
        self.device_box = QComboBox()
        self.device_box.setToolTip(T("Bei mehreren Makropads merkt sich die Auswahl den USB-Anschluss."))
        self.device_box.activated.connect(lambda _i: self.choose_device(self.device_box.currentData()))
        row.addWidget(self.device_box, 1)
        b = QPushButton(icon("view-refresh"), T("Neu suchen"))
        b.clicked.connect(lambda: self.fill_devices(rescan=True))
        row.addWidget(b)
        self.fill_devices()
        return box

    def fill_devices(self, rescan=False):
        devices = [] if self.demo else c.find_devices()
        self.device_box.clear()
        self.device_box.addItem(T("Automatisch (das erste gefundene)"), None)
        for d in devices:
            self.device_box.addItem(d["label"], d["phys"])
        wanted = load_settings().get("device")
        if wanted and self.device_box.findData(wanted) < 0:
            self.device_box.addItem(T("Gemerktes Makropad (nicht angeschlossen)"), wanted)
        self.device_box.setCurrentIndex(max(self.device_box.findData(wanted), 0))
        if rescan:
            self._set_status(T("{n} Makropad(s) gefunden.").format(n=len(devices)))

    def choose_device(self, phys):
        old = load_settings().get("device")
        if phys == old:
            return
        if self.dirty() and QMessageBox.question(
                self, T("Makropad"), T("Ungeschriebene Änderungen verwerfen?")) != QMessageBox.StandardButton.Yes:
            self.fill_devices()
            return
        save_setting("device", phys)
        c.set_selected(phys)
        if self.events:                                    # listen to the newly chosen macropad
            self.events.stop()
            self.events = None
        self.device = self.raw = self.info = None
        self.stored, self.edit = c.empty_config(), c.empty_config()
        self.light_stored, self.light_edit = default_lights(), default_lights()
        self.editor.load(self.edit[self.layer][self.key - 1])
        self.refresh()
        if not self.demo:
            self.read()

    # -- named profiles
    def _profile_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(hint(T("Ein Profil ist die komplette Belegung aller 3 Ebenen mit Beleuchtung. Beim "
                             "Anwenden wird nur geschrieben, was sich ändert.")))
        row = QHBoxLayout()
        self.profile_list = QListWidget()
        self.profile_list.setAlternatingRowColors(True)
        self.profile_list.itemDoubleClicked.connect(lambda _it: self.profile_apply(self._profile_current()))
        self.profile_list.currentRowChanged.connect(lambda _i: self._profile_buttons())
        row.addWidget(self.profile_list, 1)
        side = QVBoxLayout()
        self.profile_needs_selection = []
        for text, ico, fn, needs in (
                (T("Auf Makropad anwenden"), "document-save", lambda: self.profile_apply(self._profile_current()), True),
                (T("Nur ins Fenster laden"), "document-revert", lambda: self.profile_load(self._profile_current()), True),
                (T("Neues Profil speichern …"), "list-add", self.profile_new, False),
                (T("Mit aktuellem Stand überschreiben"), "document-save-as", self.profile_overwrite, True),
                (T("Umbenennen …"), "edit-rename", self.profile_rename, True),
                (T("Löschen"), "edit-delete", self.profile_delete, True)):
            b = QPushButton(icon(ico), text)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            side.addWidget(b)
            if needs:
                self.profile_needs_selection.append(b)
        side.addStretch()
        row.addLayout(side)
        lay.addLayout(row)
        self.fill_profiles()
        return w

    def _profile_current(self):
        item = self.profile_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _profile_buttons(self):
        for b in self.profile_needs_selection:
            b.setEnabled(self._profile_current() is not None)

    def fill_profiles(self, select=None):
        select = select or self._profile_current()
        self.profile_list.clear()
        for name in profiles.names():
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.profile_list.addItem(item)
            if name == select:
                self.profile_list.setCurrentItem(item)
        self._profile_buttons()
        self.mark_active_profile()

    def mark_active_profile(self):
        """Mark the profile whose keys are exactly what the macropad has now."""
        if not hasattr(self, "profile_list"):
            return
        known = self.raw is not None
        for i in range(self.profile_list.count()):
            item = self.profile_list.item(i)
            name = item.data(Qt.ItemDataRole.UserRole)
            cfg = self._profile_cache.get(name) if name in self._profile_cache else profiles.peek(name)
            self._profile_cache[name] = cfg
            active = known and cfg is not None and not c.diff(self.stored, cfg)
            item.setText(f"{name}    ✓ {T('auf dem Makropad')}" if active else name)

    def _profiles_changed(self, select=None):
        self._profile_cache = {}
        self.fill_profiles(select)
        self.announce_triggers()
        self.update_ha_service()

    def profile_new(self):
        name, ok = QInputDialog.getText(self, T("Neues Profil speichern …"), T("Name:"))
        if not ok:
            return
        try:
            name = profiles.clean_name(name)
            if profiles.exists(name) and QMessageBox.question(
                    self, T("Profile"), T("„{name}“ überschreiben?").format(name=name)) != QMessageBox.StandardButton.Yes:
                return
            profiles.save(name, self.edit, self.light_edit)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, T("Fehler"), str(e))
            return
        self._profiles_changed(name)
        self._set_status(T("Profil „{name}“ gespeichert.").format(name=name))

    def profile_overwrite(self):
        name = self._profile_current()
        if name and QMessageBox.question(self, T("Profile"), T("„{name}“ überschreiben?").format(name=name)) \
                == QMessageBox.StandardButton.Yes:
            try:
                profiles.save(name, self.edit, self.light_edit)
            except (ValueError, OSError) as e:
                QMessageBox.warning(self, T("Fehler"), str(e))
            self._profiles_changed(name)

    def profile_rename(self):
        old = self._profile_current()
        if not old:
            return
        name, ok = QInputDialog.getText(self, T("Umbenennen …"), T("Name:"), text=old)
        if ok:
            try:
                self._profiles_changed(profiles.rename(old, name))
            except (ValueError, OSError) as e:
                QMessageBox.warning(self, T("Fehler"), str(e))

    def profile_delete(self):
        name = self._profile_current()
        if name and QMessageBox.question(self, T("Löschen"), T("„{name}“ löschen?").format(name=name)) \
                == QMessageBox.StandardButton.Yes:
            try:
                profiles.delete(name)
            except OSError as e:
                QMessageBox.warning(self, T("Fehler"), str(e))
            self._profiles_changed()

    def profile_load(self, name):
        """Put a profile into the window (nothing is written yet). Returns True on success."""
        if not name:
            return False
        try:
            cfg, lights = profiles.load(name, self.audio_letters_in_use())
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, T("Fehler"), str(e))
            return False
        self.edit = cfg
        self.light_edit = {**self.light_edit, **lights}
        self.editor.load(self.edit[self.layer][self.key - 1])
        self.refresh()
        self._set_status(T("Profil „{name}“ geladen (noch nicht geschrieben).").format(name=name))
        return True

    def profile_apply(self, name):
        """Load a profile and write it to the macropad."""
        if not name:
            return
        if self.worker or not self.device or self.raw is None:
            self.show_window()
            QMessageBox.information(self, T("Profile"), T("Das Makropad ist gerade nicht bereit. Bitte erst "
                                                           "anschließen und neu laden."))
            return
        if self.dirty():
            self.show_window()
            if QMessageBox.question(self, T("Profile"), T("Ungeschriebene Änderungen verwerfen?")) \
                    != QMessageBox.StandardButton.Yes:
                return
        if not self.profile_load(name):
            return
        if self.dirty():
            self.write()
        else:
            self._set_status(T("Profil „{name}“ ist schon auf dem Makropad.").format(name=name))

    def fill_tray_profiles(self, menu):
        menu.clear()
        for name in profiles.names():
            action = menu.addAction(name.replace("&", "&&"))
            action.triggered.connect(lambda _c=False, n=name: self.profile_apply(n))
        menu.setEnabled(bool(profiles.names()))

    # -- audio functions through KDE
    def assign_knob_audio(self):
        """Left = quieter, press = mute, right = louder for the chosen device, on the selected knob."""
        if self.editor.audio_target.currentData() is None:
            self.editor.error.setText(T("Bitte zuerst ein Gerät wählen."))
            return
        first = c.N_BUTTONS + 1 + 3 * ((self.key - c.N_BUTTONS - 1) // 3)
        try:
            for offset, op in enumerate(("down", "mute", "up")):
                self.edit[self.layer][first + offset - 1] = self.editor.audio_action(op)
        except ValueError as e:
            self.editor.error.setText(str(e))
            return
        self.editor.load(self.edit[self.layer][self.key - 1])
        self.refresh()

    def audio_letters_in_use(self):
        actions = [a for cfg in (self.edit, self.stored) for acts in cfg.values() for a in acts]
        actions += [a for _, a in self.library] + profiles.all_actions()
        return {kde.letter_of(a) for a in actions} - {None}

    def audio_wanted(self):
        """Audio functions that keys (or library entries) use: exactly these belong into KDE."""
        actions = [a for acts in self.edit.values() for a in acts] + [a for _, a in self.library]
        actions += profiles.all_actions()           # all profiles stay set up: switching changes nothing in KDE
        used = {kde.letter_of(a) for a in actions} - {None}
        return {k: v for k, v in kde.load().items() if k in used}

    def resolve_conflicts(self):
        """Before anything goes into KDE: functions whose combination is locked or has been taken by
        another shortcut get a new one. Returns the number of moved functions, None if cancelled."""
        if self.demo or not kde.available():
            return 0
        bad = kde.conflicts(self.audio_wanted())
        if not bad:
            return 0
        table = kde.load()
        lines = []
        for letter, owner in bad.items():
            keys = [f"{T('Ebene {n}').format(n=lay)}, {c.key_label(i + 1)}" for lay, acts in self.edit.items()
                    for i, a in enumerate(acts) if kde.letter_of(a) == letter]
            reason = T("von dir gesperrt") if owner is None else T("jetzt belegt durch „{owner}“").format(owner=owner)
            where = "; ".join(keys) or T("Bibliothek")
            lines.append(f"• Meta+Ctrl+Alt+{letter.upper()} – {reason}\n      {kde.entry_name(table[letter])}: {where}")
        box = QMessageBox(QMessageBox.Icon.Warning, T("KDE-Kurzbefehle"),
                          T("Diese Kombinationen dürfen nicht mehr benutzt werden. Die Funktionen bekommen "
                            "neue, die betroffenen Tasten werden neu belegt:") + "\n\n" + "\n".join(lines),
                          QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel, self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        if self.ask_box(box) != QMessageBox.StandardButton.Ok:
            return None
        try:
            mapping = kde.move_functions(bad, self.audio_letters_in_use())
        except ValueError as e:
            QMessageBox.warning(self, T("Fehler"), str(e))
            return None
        everything = [a for acts in self.edit.values() for a in acts] + [a for _, a in self.library]
        kde.remap(everything, mapping)                        # `stored` stays: it is what the device has
        if any(kde.letter_of(a) in mapping.values() for _, a in self.library):
            self.save_library()
        profiles.remap(mapping)
        self._history_base = None                             # old steps would bring back the old letters
        self.editor.load(self.edit[self.layer][self.key - 1])
        self.refresh()
        return len(mapping)

    def edit_locks(self):
        dlg = LockDialog(self)
        if self.run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        kde.set_locked(dlg.chosen())
        self._set_status(T("{n} Kombinationen gesperrt.").format(n=len(kde.locked())))
        if kde.conflicts(self.audio_wanted()):
            self.sync_kde()

    @staticmethod
    def run_dialog(dlg):
        return dlg.exec()

    def sync_kde(self, ask=True):
        if self.demo or not kde.available():
            return
        if self.resolve_conflicts() is None:
            return
        if self.changes() and self.audio_wanted():
            # the macropad does not send the new combinations yet: write first, KDE follows afterwards
            self._set_status(T("Bitte jetzt „Anwenden“ klicken, danach wird KDE eingetragen."))
            return
        wanted = self.audio_wanted()
        if not wanted and not kde.installed():
            return
        if wanted and not kde.pending(wanted):
            return
        if ask:
            def line(k, e):                    # for things that get started: show exactly what
                what = "".join(f"\n      {x}" for x in kde.details(e)) if e["target"] == kde.LAUNCH else ""
                return f"• {kde.entry_name(e)}   (Meta+Ctrl+Alt+{k.upper()}){what}"
            listing = "\n".join(line(k, e) for k, e in sorted(wanted.items())) \
                or T("(keine – der Eintrag wird entfernt)")
            box = QMessageBox(QMessageBox.Icon.Question, T("KDE-Kurzbefehle"),
                              T("Den KDE-Eintrag „Makropad“ so einrichten?") + "\n\n" + listing,
                              QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
            box.setTextFormat(Qt.TextFormat.PlainText)          # commands must be shown as they are
            if self.ask_box(box) != QMessageBox.StandardButton.Yes:
                return
        try:
            kde.install(wanted)
            self._set_status(T("KDE-Kurzbefehle eingerichtet."))
            if kde.trigger_names(wanted) and not mqtt.configured():
                self._set_status(T("MQTT ist noch nicht eingerichtet (Einstellungen → Home Assistant)."))
        except (OSError, subprocess.SubprocessError) as e:
            log.error("KDE: %s", e)
            QMessageBox.warning(self, T("Fehler"), T("KDE-Kurzbefehle konnten nicht eingerichtet werden: {err}")
                                .format(err=e))

    @staticmethod
    def ask_box(box):
        return box.exec()

    def edit_mqtt(self):
        if self.run_dialog(MqttDialog(self, self.ha_names())) == QDialog.DialogCode.Accepted:
            self.announce_triggers()
            self.update_ha_service()

    def update_ha_service(self, restart=False):
        """The background service runs exactly while Home Assistant keys are assigned."""
        if self.demo or self.raw is None or not kde.available():
            return
        table = kde.load()
        actions = [a for acts in self.stored.values() for a in acts] + profiles.all_actions()
        needed = mqtt.configured() and any(
            table.get(kde.letter_of(a), {}).get("op") == "mqtt" for a in actions)
        try:
            macropad_listen.set_service(needed, restart)
        except (OSError, subprocess.SubprocessError) as e:
            log.error("Home-Assistant-Dienst: %s", e)
            self._set_status(T("Der Hintergrunddienst ließ sich nicht einrichten: {err}").format(err=e))

    def ha_names(self):
        """Home Assistant shows only what is really assigned: on the macropad or in a saved profile."""
        actions = [a for acts in self.stored.values() for a in acts] + profiles.all_actions()
        table = kde.load()
        used = {kde.letter_of(a) for a in actions}
        return kde.trigger_names({letter: e for letter, e in table.items() if letter in used})

    def announce_triggers(self):
        """Tell Home Assistant about new or removed keys, without blocking the window."""
        if self.demo or self.raw is None:                   # without knowing the keys nothing is removed
            return
        names = self.ha_names()
        cfg = mqtt.load_config()
        if not mqtt.configured() or mqtt.up_to_date(cfg, names):
            return

        def work():
            try:
                mqtt.announce(names)
            except OSError as e:
                log.warning("MQTT: %s", e)
        threading.Thread(target=work, daemon=True).start()

    def remove_kde(self):
        if QMessageBox.question(self, T("KDE-Kurzbefehle"),
                                T("Den KDE-Eintrag „Makropad“ entfernen?")) != QMessageBox.StandardButton.Yes:
            return
        try:
            kde.remove()
            self._set_status(T("KDE-Eintrag entfernt."))
        except (OSError, subprocess.SubprocessError) as e:
            QMessageBox.warning(self, T("Fehler"), str(e))

    # -- lighting
    def light_changes(self):
        return {layer: v for layer, v in self.light_edit.items() if v != self.light_stored[layer]}

    def dirty(self):
        return bool(self.changes() or self.light_changes())

    def set_light(self, mode, colors):
        self.light_edit[self.layer] = (mode, colors)
        self.refresh()

    def light_to_all(self):
        mode, colors = self.light_edit[self.layer]
        self.light_edit = {layer: (mode, list(colors)) for layer in c.LAYERS}
        self.refresh()

    # -- state
    def changes(self):
        return c.diff(self.stored, self.edit)

    # -- undo / redo of changes that are not written yet
    UNDO_LIMIT = 200
    MERGE_SECONDS = 1.5                      # quick changes of the same key count as one step

    def _snapshot(self):
        return ({lay: [c.copy_action(a) for a in acts] for lay, acts in self.edit.items()},
                {lay: (mode, list(colors)) for lay, (mode, colors) in self.light_edit.items()})

    def _track_history(self):
        """Called on every refresh: remembers the state before each change of the window."""
        state = self._snapshot()
        if self._history_base is not self.stored:            # read or written: start over
            self._history_base, self._last_state = self.stored, state
            self.undo_stack, self.redo_stack = [], []
        elif state != self._last_state:
            old_keys, old_light = self._last_state
            what = tuple((lay, k) for lay in c.LAYERS for k in range(c.N_KEYS) if state[0][lay][k] != old_keys[lay][k])
            what = (what, tuple(lay for lay in c.LAYERS if state[1][lay] != old_light[lay]))
            now = time.monotonic()
            same = what == self._last_change[0] and len(what[0]) + len(what[1]) == 1 \
                and now - self._last_change[1] < self.MERGE_SECONDS and self.undo_stack
            if not same:
                self.undo_stack.append(self._last_state)
                del self.undo_stack[:-self.UNDO_LIMIT]
            self.redo_stack = []
            self._last_state, self._last_change = state, (what, now)
        if hasattr(self, "undo_button"):
            self.undo_button.setEnabled(bool(self.undo_stack) and self.worker is None)

    def _step(self, source, target, text):
        if not source or self.worker:
            return
        target.append(self._snapshot())
        keys, lights = source.pop()
        self.edit, self.light_edit = keys, lights
        self._last_state, self._last_change = self._snapshot(), (None, 0.0)
        self.editor.load(self.edit[self.layer][self.key - 1])
        self._set_status(text)
        self.refresh()

    def undo(self):
        self._step(self.undo_stack, self.redo_stack, T("Rückgängig gemacht."))

    def redo(self):
        self._step(self.redo_stack, self.undo_stack, T("Wiederhergestellt."))

    def bind_inputs(self):
        if not kde.available():
            return
        try:
            kde.bind_inputs(self.edit, self.audio_letters_in_use())
        except ValueError as e:                             # no key combination left
            self._set_status(str(e))

    def refresh(self):
        self.bind_inputs()
        self._track_history()
        self.mark_active_profile()
        ch = self.changes()
        changed_here = {k for (lay, k) in ch if lay == self.layer}
        self.pad.show_actions(self.edit[self.layer], changed_here)
        self.pad.select(self.key)
        self.editor.knob_button.setVisible(self.key > c.N_BUTTONS)
        lights = self.light_changes()
        self.light_tab.show_light(*self.light_edit[self.layer])
        n = len(ch) + len(lights)
        self.changes_label.setText(T("{n} ungeschriebene Änderungen").format(n=n) if n else "")
        busy = self.worker is not None
        self.write_btn.setEnabled(bool(n) and not busy and not self.demo)
        self.read_btn.setEnabled(not busy and not self.demo)
        self.layer_box.blockSignals(True)
        for i, layer in enumerate(c.LAYERS):
            self.layer_box.setItemText(i, T("Ebene {n}").format(n=layer)
                                       + (" *" if layer in lights or any(lay == layer for lay, _ in ch) else ""))
        self.layer_box.setCurrentIndex(self.layer_box.findData(self.layer))
        self.layer_box.blockSignals(False)

    def set_language(self, box, value):
        """Save the language and restart the program (texts are chosen at startup)."""
        old = i18n.saved()
        if value == old:
            return
        if self.dirty() and QMessageBox.question(
                self, T("Makropad"), T("Ungeschriebene Änderungen verwerfen?")) != QMessageBox.StandardButton.Yes:
            box.blockSignals(True)
            box.setCurrentIndex(max(box.findData(old), 0))
            box.blockSignals(False)
            return
        i18n.set_saved(value)
        log.info("Sprache %s, Neustart", value)
        if self.events:
            self.events.stop()
        if self.tray:
            self.tray.hide()
        server = getattr(self, "instance_server", None)
        if server:
            server.close()                                 # free the name for the new process
        args = [a for a in sys.argv[1:] if a != "--tray"]
        os.execv(sys.executable, [sys.executable, "-B", os.path.abspath(__file__), *args])

    # -- tray and autostart
    def set_tray(self, on):
        save_setting("tray", bool(on))
        if on and not self.tray and QSystemTrayIcon.isSystemTrayAvailable():
            # monochrome Breeze symbol like the other KDE tray icons (the theme recolors it);
            # the colored app icon is only the fallback
            self.tray = QSystemTrayIcon(QIcon.fromTheme("input-keyboard-symbolic", QIcon(ICON_FILE)), self)
            self.tray.setToolTip(T("Makropad"))
            menu = QMenu()
            show = menu.addAction(icon("window"), T("Fenster anzeigen"), self.toggle_window)
            menu.aboutToShow.connect(lambda a=show: a.setText(
                T("Fenster verbergen") if self.isVisible() else T("Fenster anzeigen")))
            menu.addSeparator()
            sub = menu.addMenu(icon("document-multiple"), T("Profile"))
            menu.aboutToShow.connect(lambda m=sub: self.fill_tray_profiles(m))
            self.fill_tray_profiles(sub)
            self.tray_profile_menu = sub
            menu.addSeparator()
            menu.addAction(icon("application-exit"), T("Beenden"), self.quit)
            self.tray.setContextMenu(menu)
            self.tray_menu = menu                       # keep a reference, the tray does not own it
            self.tray.activated.connect(lambda reason: self.toggle_window()
                                        if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
            self.tray.show()
        elif not on and self.tray:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None
            self.show_window()

    def show_window(self):
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.raise_()
        self.activateWindow()

    def toggle_window(self):
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_window()

    def quit(self):
        self.quitting = True
        if self.close():
            QApplication.instance().quit()
        self.quitting = False

    def set_autostart(self, on):
        try:
            if on:
                os.makedirs(os.path.dirname(AUTOSTART_FILE), exist_ok=True)
                with open(AUTOSTART_FILE, "w") as f:
                    f.write("[Desktop Entry]\nType=Application\nName=Macropad\n"
                            f"Exec=python3 -B \"{os.path.abspath(__file__)}\" --tray\n"
                            "Icon=vbestlife-macropad\nX-GNOME-Autostart-enabled=true\n")
                if not self.tray_box.isChecked():
                    self.tray_box.setChecked(True)            # started in the background = needs the tray
            elif os.path.exists(AUTOSTART_FILE):
                os.remove(AUTOSTART_FILE)
        except OSError as e:
            QMessageBox.warning(self, T("Fehler"), str(e))

    def set_rotation(self, deg):
        self.pad.set_rotation(deg)
        self.light_tab.set_rotation(deg)
        save_setting("rotation", deg)
        self.refresh()
        self.fit_window()

    def set_layer(self, layer):
        self.layer = layer
        self.editor.load(self.edit[layer][self.key - 1])
        self.refresh()

    def set_key(self, kid):
        self.key = kid
        self.editor.load(self.edit[self.layer][kid - 1])
        self.refresh()

    def apply_action(self, action):
        self.edit[self.layer][self.key - 1] = action
        self.refresh()

    def discard(self):
        self.light_edit = dict(self.light_stored)
        self.edit = {lay: list(acts) for lay, acts in self.stored.items()}
        self.editor.load(self.edit[self.layer][self.key - 1])
        self.refresh()

    # -- copy / paste / layers (changes stay in the window until "Apply")
    def set_action(self, kid, action):
        self.edit[self.layer][kid - 1] = c.copy_action(action)
        if kid == self.key:
            self.editor.load(self.edit[self.layer][kid - 1])
        self.refresh()

    def fill_key_menu(self, menu, kid):
        menu.clear()
        a = self.edit[self.layer][kid - 1]
        menu.addAction(icon("edit-copy"), T("Kopieren"), lambda: setattr(self, "clip", c.copy_action(a)))
        paste = menu.addAction(icon("edit-paste"), T("Einfügen"), lambda: self.set_action(kid, self.clip))
        paste.setEnabled(self.clip is not None)
        menu.addSeparator()
        menu.addAction(icon("bookmark-new"), T("In Bibliothek speichern …"), lambda: self.library_save(a))
        lib = menu.addMenu(icon("bookmarks"), T("Aus Bibliothek"))
        for name, act in self.library:
            lib.addAction(name, lambda act=act: self.set_action(kid, act))
        lib.setEnabled(bool(self.library))
        menu.addSeparator()
        menu.addAction(icon("edit-undo"), T("Werkszustand"), lambda: self.set_action(kid, c.factory_action(kid)))
        menu.addAction(icon("edit-clear"), T("Nicht belegt"), lambda: self.set_action(kid, c.Action()))

    def clear_key(self, kid):
        """A key was dragged onto the function list: remove its assignment."""
        had = self.edit[self.layer][kid - 1].kind != c.KIND_NONE
        self.key = kid
        self.edit[self.layer][kid - 1] = c.Action()
        self.editor.load(self.edit[self.layer][kid - 1])
        if had:
            self._set_status(T("{a} geleert (noch nicht geschrieben).").format(a=c.key_label(kid)))
        self.refresh()

    def drop_function(self, kid, page, value):
        """A function dragged from the list onto a key."""
        if page not in self.editor.PAGES:
            return
        self.set_key(kid)
        self.editor._choose(page, value)
        self.editor.mark_function()

    def move_key(self, source, target, copy=False):
        """Drag and drop: swap the two assignments (an empty target = move), with Ctrl copy."""
        acts = self.edit[self.layer]
        a, b = c.copy_action(acts[source - 1]), c.copy_action(acts[target - 1])
        acts[target - 1] = a
        if not copy:
            acts[source - 1] = b
        self.key = target
        self.editor.load(acts[target - 1])
        if copy:
            text = T("{a} auf {b} kopiert (noch nicht geschrieben).")
        elif b.kind == c.KIND_NONE:
            text = T("{a} nach {b} verschoben (noch nicht geschrieben).")
        else:
            text = T("{a} und {b} getauscht (noch nicht geschrieben).")
        self._set_status(text.format(a=c.key_label(source), b=c.key_label(target)))
        self.refresh()

    def key_context_menu(self, kid, pos):
        menu = QMenu(self)
        self.fill_key_menu(menu, kid)
        menu.exec(pos)

    def fill_layer_menu(self, menu):
        menu.clear()
        copy = menu.addMenu(icon("edit-copy"), T("Ebene {n} kopieren nach").format(n=self.layer))
        for target in c.LAYERS:
            if target != self.layer:
                copy.addAction(T("Ebene {n}").format(n=target), lambda t=target: self.copy_layer(self.layer, t))
        menu.addAction(icon("edit-undo"), T("Ebene {n} auf Werkszustand").format(n=self.layer),
                       lambda: self.replace_layer(c.factory_layer()))
        menu.addAction(icon("edit-clear"), T("Ebene {n} leeren").format(n=self.layer),
                       lambda: self.replace_layer([c.Action() for _ in range(c.N_KEYS)]))
        menu.addSeparator()
        menu.addAction(icon("edit-clear-all"), T("Alle Tasten leeren …"), self.clear_all)
        menu.addAction(icon("edit-undo"), T("Alles auf Werkszustand …"), self.factory_all)

    def copy_layer(self, src, dst):
        self.edit[dst] = [c.copy_action(a) for a in self.edit[src]]
        self._set_status(T("Ebene {a} nach Ebene {b} kopiert (noch nicht geschrieben).").format(a=src, b=dst))
        self.refresh()

    def replace_layer(self, actions):
        self.edit[self.layer] = actions
        self.editor.load(self.edit[self.layer][self.key - 1])
        self.refresh()

    def _replace_all(self, make, question, done):
        if QMessageBox.question(self, T("Makropad"), question) != QMessageBox.StandardButton.Yes:
            return
        for layer in c.LAYERS:
            self.edit[layer] = make()
        self.editor.load(self.edit[self.layer][self.key - 1])
        self._set_status(done)
        self.refresh()

    def clear_all(self):
        """All keys and knobs on all 3 layers -> not assigned (written with 'Apply')."""
        self._replace_all(lambda: [c.Action() for _ in range(c.N_KEYS)],
                          T("Alle Tasten und Regler auf allen 3 Ebenen leeren?"),
                          T("Alle Tasten geleert (noch nicht geschrieben)."))

    def factory_all(self):
        self._replace_all(c.factory_layer, T("Alle 3 Ebenen auf Werkszustand setzen?"),
                          T("Alles auf Werkszustand gesetzt (noch nicht geschrieben)."))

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

    def _set_status(self, text):
        self.status.setText(text)

    # -- device work
    def run(self, fn, done, busy_text):
        self.worker = Worker(fn)
        self.worker.done.connect(lambda res, err: self._finished(done, res, err))
        self._set_status(busy_text)
        self.refresh()
        self.worker.start()

    def _finished(self, done, res, err):
        # The signal arrives while run() is still returning: wait for the thread to end
        # before dropping the last reference, otherwise Qt aborts the program.
        worker, self.worker = self.worker, None
        if worker:
            worker.wait()
            worker.deleteLater()
        if err:
            self._set_status(T("Fehler") + ": " + err)
            QMessageBox.warning(self, T("Fehler"), err)
        else:
            done(res)
        self.refresh()

    def read(self):
        if self.dirty() and QMessageBox.question(self, T("Makropad"),
                                                   T("Ungeschriebene Änderungen verwerfen?")) \
                != QMessageBox.StandardButton.Yes:
            return

        def work():
            dev = c.find_device()
            if not dev:
                raise c.DeviceError(T("Kein Makropad gefunden (USB 514c:8850)."))
            with c.Macropad(dev["path"]) as pad:
                info = pad.query()
                pad.check_supported()
                return dev, info, pad.read_all_raw(), pad.read_lights()

        self.run(work, self._read_done, T("Lese …"))

    def _read_done(self, res):
        self.device, self.info, self.raw, lights = res
        self.light_stored = lights
        self.light_edit = dict(lights)
        self.stored = {lay: [c.decode(r) for r in ans] for lay, ans in self.raw.items()}
        self.edit = {lay: list(acts) for lay, acts in self.stored.items()}
        self.editor.load(self.edit[self.layer][self.key - 1])
        self.announce_triggers()
        # once per program start the service is restarted, so that it runs the current version
        self.update_ha_service(restart=not getattr(self, "_service_checked", False))
        self._service_checked = True
        (l1, l2), fw = self.info
        self._set_status(T("Verbunden: Firmware {fw}, Layout {layout}").format(fw=fw, layout=f"{l1}+{l2}")
                         )
        self.start_key_test()

    def write(self):
        if self.resolve_conflicts() is None:                  # the user cancelled
            return
        changes, lights = self.changes(), self.light_changes()
        if not (changes or lights) or not self.device:
            return
        raw, info, old_lights = self.raw, self.info, dict(self.light_stored)
        shown_layer = self.layer
        self._light_note = shown_layer if lights else None

        def work():
            backup = c.auto_backup(raw, info[1], info[0], old_lights)
            with c.Macropad() as pad:                      # looks the device up again
                pad.query()
                pad.write_changes(changes)
                if lights:
                    pad.write_lights(lights, show=shown_layer)
                return backup, pad.read_all_raw(), pad.read_lights()

        self.run(work, self._write_done, T("Schreibe …"))

    def _write_done(self, res):
        _, self.raw, lights = res
        self.light_stored = lights
        self.light_edit = dict(lights)
        self.stored = {lay: [c.decode(r) for r in ans] for lay, ans in self.raw.items()}
        self.edit = {lay: list(acts) for lay, acts in self.stored.items()}
        note = getattr(self, "_light_note", None)
        self._set_status(T("Geschrieben. Das Licht zeigt jetzt Ebene {n}; nach dem Umschalten stimmt es wieder.")
                         .format(n=note) if note else T("Geschrieben und geprüft."))
        QTimer.singleShot(0, self.sync_kde)
        self.announce_triggers()
        self.update_ha_service()
        self.fill_backups()

    def start_key_test(self):
        if self.events and self.events.isFinished():       # ended by unplugging: start again
            self.events = None
        if self.events or not self.device or not self.device.get("events"):
            return
        self.events = EventThread(self.device["events"])
        self.events.pressed.connect(lambda t: self.test_label.setText(self.test_label.fontMetrics().elidedText(
                T("Gedrückt: {what}").format(what=t), Qt.TextElideMode.ElideRight, 200)))
        self.events.start()

    # -- backups
    def fill_backups(self):
        self.backup_list.clear()
        try:
            names = sorted((n for n in os.listdir(c.backup_dir()) if n.endswith(".json")), reverse=True)
        except OSError:
            names = []
        standard = c.standard_backup()
        if standard in names:                                # always first and clearly marked
            names.remove(standard)
            names.insert(0, standard)
        for name in names:
            item = QListWidgetItem(T("Standard-Sicherung (Ausgangszustand)") if name == standard else name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setToolTip(name)
            if name == standard:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.backup_list.addItem(item)

    def export_file(self):
        if not self.raw:
            return
        path, _ = QFileDialog.getSaveFileName(self, T("Datei exportieren …"),
                                              os.path.expanduser("~/macropad.json"), "JSON (*.json)")
        if path:
            c.save_backup(path, c.backup_data(self.raw, self.info[1], self.info[0], self.light_stored))
            self._set_status(T("Sicherung gespeichert: {path}").format(path=path))

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, T("Datei importieren …"), os.path.expanduser("~"),
                                              "JSON (*.json)")
        if path:
            self.load_into_window(path)

    def load_into_window(self, path):
        """Load a backup into the window; it is written with 'Apply'."""
        try:
            cfg = c.load_backup(path)
            lights = c.load_backup_lights(path)
            kde.adopt_functions(c.load_backup_functions(path), [a for acts in cfg.values() for a in acts],
                                self.audio_letters_in_use())
        except ValueError as e:
            QMessageBox.warning(self, T("Fehler"), str(e))
            return
        self.edit = cfg
        self.light_edit.update(lights)
        self.editor.load(self.edit[self.layer][self.key - 1])
        self.refresh()

    def show_log(self, crash=False):
        if self.log_dialog is None:
            self.log_dialog = LogDialog(self)
        self.log_dialog.refresh()
        if crash:
            self.log_dialog.show_crash()
        self.log_dialog.show()
        self.log_dialog.raise_()
        self.log_dialog.activateWindow()

    def closeEvent(self, ev):
        if self.tray and self.tray_close_box.isChecked() and not self.quitting:   # only hide the window
            self.hide()
            ev.ignore()
            return
        if self.dirty() and QMessageBox.question(self, T("Makropad"),
                                                   T("Ungeschriebene Änderungen verwerfen?")) \
                != QMessageBox.StandardButton.Yes:
            ev.ignore()
            return
        if self.events:
            self.events.stop()
        if self.worker:
            self.worker.wait(3000)
        if self.tray:
            self.tray.hide()
        ev.accept()
        QApplication.instance().quit()           # quitOnLastWindowClosed is off because of the tray


def ask_disclaimer():
    """Shown once at the first start."""
    if os.path.exists(ACCEPTED_FILE):
        return True
    box = QMessageBox(QMessageBox.Icon.Warning, T("Benutzung auf eigene Gefahr"),
                      T("Dieses Programm ist nicht vom Hersteller. Es schreibt direkt in das Makropad. "
                        "Vor jedem Schreiben wird eine Sicherung angelegt, trotzdem gibt es keine Garantie."))
    ok = box.addButton(T("Verstanden"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(T("Abbrechen"), QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is not ok:
        return False
    os.makedirs(i18n.CONF_DIR, exist_ok=True)
    open(ACCEPTED_FILE, "w").close()
    return True


def other_instance_running():
    """True if another window is already open; that window is asked to show itself."""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_NAME)
    if sock.waitForConnected(300):
        sock.write(b"show\n")
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return True
    return False


def listen_for_instances(window):
    """Second starts connect here; the running window then comes to the front."""
    QLocalServer.removeServer(INSTANCE_NAME)               # stale socket after a crash
    server = QLocalServer(window)
    server.listen(INSTANCE_NAME)

    def on_connect():
        conn = server.nextPendingConnection()
        if conn:
            conn.readyRead.connect(lambda: (conn.readAll(), window.show_window()))
    server.newConnection.connect(on_connect)
    return server


def show_crash_report(parent):
    """Offer the crash report when the previous run ended uncleanly."""
    box = QMessageBox(QMessageBox.Icon.Warning, T("Absturzbericht"),
                      T("Das Programm wurde beim letzten Mal nicht sauber beendet. "
                        "Log und Absturzbericht ansehen?"), parent=parent)
    show = box.addButton(T("Ansehen"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(T("Abbrechen"), QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is show:
        parent.show_log(crash=True)


def main():
    demo = "--demo" in sys.argv
    macropad_log.setup("--debug" in sys.argv or bool(load_settings().get("debug")), track_run=not demo)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_ID)
    app.setDesktopFileName(APP_ID)
    app.setQuitOnLastWindowClosed(False)                   # the tray icon keeps the program running
    # SIGTERM / Ctrl+C end the program cleanly (no false crash report at the next start).
    # Python only runs signal handlers between bytecodes, so a timer wakes the interpreter.
    signal.signal(signal.SIGTERM, lambda *a: app.quit())
    signal.signal(signal.SIGINT, lambda *a: app.quit())
    wake = QTimer()
    wake.start(500)
    wake.timeout.connect(lambda: None)
    if not demo and other_instance_running():
        return 0
    if not demo and not ask_disclaimer():
        return 0
    w = Window(demo=demo)
    if not demo:
        w.instance_server = listen_for_instances(w)
    if demo and len(sys.argv) > 2 and sys.argv[-1].endswith(".json"):
        w.load_into_window(sys.argv[-1])
    if not ("--tray" in sys.argv and w.tray):
        w.show()
    if macropad_log.previous_crash:
        QTimer.singleShot(500, lambda: show_crash_report(w))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
