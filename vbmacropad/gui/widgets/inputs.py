"""Fields and dialogs that record key presses."""
from PyQt6.QtCore import (Qt, QEvent, pyqtSignal)
from PyQt6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QDialog, QFrame)

from vbmacropad import core as c
from vbmacropad.i18n import T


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
        elif sum(len(ch.mods) + 1 for ch in self.chords) + len(chord.mods) + 1 <= c.MAX_LONG:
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


# evdev key code -> consumer usage: media keys of the PC keyboard that can be recorded
_EVDEV_MEDIA = {113: 0xE2, 114: 0xEA, 115: 0xE9, 164: 0xCD, 163: 0xB5, 165: 0xB6, 166: 0xB7}


class CaptureArea(QLabel):
    """Waits for one key (or combination), mouse button, wheel step or media key and reports the action."""
    captured = pyqtSignal(object)

    def __init__(self):
        super().__init__(T("Jetzt drücken:\nTaste oder Kombination, Maustaste, Mausrad\n(Maus in dieses Feld halten)"))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(360, 170)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self._mods = []

    def event(self, ev):
        if ev.type() == QEvent.Type.ShortcutOverride:          # shortcuts of the program are keys here
            ev.accept()
            return True
        if ev.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and \
                ev.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            (self.keyPressEvent if ev.type() == QEvent.Type.KeyPress else self.keyReleaseEvent)(ev)
            return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        if ev.isAutoRepeat():
            return
        media = _EVDEV_MEDIA.get(ev.nativeScanCode() - 8)
        if media:
            self.captured.emit(c.Action(c.KIND_MEDIA, media=media))
            return
        k = event_key(ev)
        if not k:
            return
        if k[0] == "mod":
            if k[1] not in self._mods:
                self._mods.append(k[1])
            return
        chord = c.Chord(sorted(self._mods, key=c.MODIFIER_ORDER.index), k[1])
        self.captured.emit(c.Action(c.KIND_KEYS, chords=[chord]))

    def keyReleaseEvent(self, ev):
        if ev.isAutoRepeat():
            return
        k = event_key(ev)
        if k and k[0] == "mod" and k[1] in self._mods:          # a modifier pressed and released on its own
            chord = c.Chord(sorted(self._mods, key=c.MODIFIER_ORDER.index), 0)
            self._mods = []
            self.captured.emit(c.Action(c.KIND_KEYS, chords=[chord]))

    def _mouse(self, ev, buttons=0, wheel=0):
        held = ev.modifiers()
        mod = next((name for name, flag in (("ctrl", Qt.KeyboardModifier.ControlModifier),
                                             ("shift", Qt.KeyboardModifier.ShiftModifier),
                                             ("alt", Qt.KeyboardModifier.AltModifier)) if held & flag), "")
        self._mods = []
        self.captured.emit(c.Action(c.KIND_MOUSE, mouse_mod=mod, buttons=buttons, wheel=wheel))

    def mousePressEvent(self, ev):
        button = {Qt.MouseButton.LeftButton: 1, Qt.MouseButton.RightButton: 2,
                  Qt.MouseButton.MiddleButton: 4}.get(ev.button())
        if button:                                              # the macropad knows three mouse buttons
            self._mouse(ev, buttons=button)

    def wheelEvent(self, ev):
        if ev.angleDelta().y():
            self._mouse(ev, wheel=1 if ev.angleDelta().y() > 0 else -1)
        ev.accept()


class CaptureDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(T("Aufnehmen"))
        self.action = None
        root = QVBoxLayout(self)
        self.area = CaptureArea()
        self.area.captured.connect(self.take)
        root.addWidget(self.area)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton(T("Abbrechen"))
        cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)          # Space and Enter belong to the recording
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        root.addLayout(row)

    def keyPressEvent(self, ev):                                # Esc is a key to record, not "close"
        self.area.keyPressEvent(ev)

    def showEvent(self, ev):
        super().showEvent(ev)
        self.area.setFocus()
        self.area.grabKeyboard()

    def done(self, result):
        self.area.releaseKeyboard()
        super().done(result)

    def take(self, action):
        if self.action is None:
            self.action = action
            self.accept()
