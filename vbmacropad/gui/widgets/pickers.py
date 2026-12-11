"""Key picker and small helpers for choosing."""
import subprocess

from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QTabWidget,
    QDialog, QDialogButtonBox, QCheckBox, QSpinBox, QLineEdit, QStackedWidget)

from vbmacropad import core as c
from vbmacropad import i18n
from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.gui.dialogs.basic import hint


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
        self.search = QLineEdit()
        self.search.setPlaceholderText(T("Suchen …"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        self._punct = _PUNCT_DE if i18n.LANG == "de" else _PUNCT_US
        tabs = QTabWidget()
        for title, names in PICKER_PAGES:
            page = QWidget()
            self._fill_grid(page, names)
            tabs.addTab(page, T(title))
        self.results = QWidget()
        self.stack = QStackedWidget()
        self.stack.addWidget(tabs)
        self.stack.addWidget(self.results)
        lay.addWidget(self.stack)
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

    def _label(self, name):
        return self._punct.get(name) or c.display_key(name)

    def _fill_grid(self, page, names):
        grid = QGridLayout(page)
        cols = 3 if names and names[0] in c.SPECIAL_KEYS else 6
        for i, name in enumerate(names):
            b = QPushButton(self._label(name))
            b.setToolTip(name)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _, n=name: self._pick(n))
            grid.addWidget(b, i // cols, i % cols)
        grid.setRowStretch(len(names) // cols + 1, 1)

    def _filter(self, text):
        q = text.strip().lower()
        if not q:
            self.stack.setCurrentIndex(0)
            return
        found = []
        for _, names in PICKER_PAGES:
            for n in names:
                if n not in found and any(q in h.lower() for h in (n, self._label(n), c.display_key(n))):
                    found.append(n)
        old = self.results
        self.results = QWidget()
        self._fill_grid(self.results, found)
        if not found:
            self.results.layout().addWidget(QLabel(T("Keine Taste gefunden.")), 0, 0)
        self.stack.insertWidget(1, self.results)
        self.stack.removeWidget(old)
        old.deleteLater()
        self.stack.setCurrentIndex(1)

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
