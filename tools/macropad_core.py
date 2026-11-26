"""Core module for the VBESTLIFE macropad (USB 514c:8850): device access, message format, actions.

All formats are described in docs/PROTOCOL.md.
No dependency on Qt. Used by macropad.py (command line) and macropad_gui.py.
"""
import datetime, glob, json, os, re, select, time
from dataclasses import dataclass, field

from macropad_i18n import T, LANG
from macropad_log import log

VERSION = "0.1"
USB_VID, USB_PID = 0x514C, 0x8850
USB_ID = "514c:8850"

REPORT_ID = 0x03
MSG_LEN = 64                                   # payload bytes after the report ID
CONFIG_DESC_START = bytes.fromhex("0600ff0901a1018503")

# commands (byte 1 of a message)
CMD_QUERY, CMD_BIND, CMD_READ = 0xFB, 0xFD, 0xFA
COMMIT = bytes([0xFD, 0xFE, 0xFF])
CMD_LIGHT_WRITE, LIGHT = 0xFE, 0xB0            # lighting: 03 FE B0 <layer 0..2> <mode> 16 x RGB
LIGHT_MODES = tuple(range(6))                  # mode numbers the device knows
LIGHT_MODE_NAMES = ["Aus", "Dauerhaft an", "Nur gedrückte Taste", "Umgebung beim Drücken",
                    "Neon-Effekt", "Wellen-Effekt"]          # index = mode number
N_LEDS = 16                                    # one colour per key
MIN_FIRMWARE = 10                              # older firmware uses another layout (not supported)

# layout of the 4x4 + 3 knobs model
LAYERS = (1, 2, 3)
N_BUTTONS, N_KNOBS = 16, 3
N_KEYS = N_BUTTONS + 3 * N_KNOBS               # key IDs 1..25
MAX_DELAY = 6000                               # ms pause before a step (longer ones are untested)
MAX_ENTRIES = 18                               # entries per bind message

KIND_NONE, KIND_KEYS, KIND_MEDIA, KIND_MOUSE = 0, 1, 2, 3
OFF_KEY, OFF_LAYER, OFF_KIND, OFF_SUB, OFF_COUNT, OFF_ENTRIES = 2, 3, 4, 5, 6, 7


def key_label(key_id):
    """Readable name of a key ID (1..25)."""
    if 1 <= key_id <= N_BUTTONS:
        return T("Taste {n}").format(n=key_id)
    knob, part = divmod(key_id - N_BUTTONS - 1, 3)
    text = ("Regler {n} links", "Regler {n} drücken", "Regler {n} rechts")[part]
    return T(text).format(n=knob + 1)


def key_short(key_id):
    """Short name for compact display: 'K1'..'K16', 'R1←', 'R1●', 'R1→'."""
    if key_id <= N_BUTTONS:
        return f"K{key_id}"
    knob, part = divmod(key_id - N_BUTTONS - 1, 3)
    return f"R{knob + 1}" + "←●→"[part]


# ---------------------------------------------------------------- key names (HID usage page 0x07)
# modifier name -> entry code inside a bind message
MODIFIERS = {"ctrl": 0xF1, "shift": 0xF2, "alt": 0xF3, "gui": 0xF4,
             "rctrl": 0xF5, "rshift": 0xF6, "ralt": 0xF7, "rgui": 0xF8}
MODIFIER_ORDER = list(MODIFIERS)
MODIFIER_NAME = {v: k for k, v in MODIFIERS.items()}

KEYS = {c: 4 + i for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
KEYS.update({c: 30 + i for i, c in enumerate("1234567890")})
KEYS.update({"enter": 40, "esc": 41, "backspace": 42, "tab": 43, "space": 44, "minus": 45,
             "equal": 46, "leftbracket": 47, "rightbracket": 48, "backslash": 49, "semicolon": 51,
             "quote": 52, "grave": 53, "comma": 54, "dot": 55, "slash": 56, "capslock": 57,
             "printscreen": 70, "scrolllock": 71, "pause": 72, "insert": 73, "home": 74,
             "pageup": 75, "delete": 76, "end": 77, "pagedown": 78, "right": 79, "left": 80,
             "down": 81, "up": 82, "numlock": 83, "kpdiv": 84, "kpmul": 85, "kpminus": 86,
             "kpplus": 87, "kpenter": 88, "kp0": 98, "kpdot": 99, "nonusbackslash": 100, "menu": 101})
KEYS.update({f"f{i}": 57 + i for i in range(1, 13)})               # F1..F12 = HID 58..69
KEYS.update({f"f{i}": 91 + i for i in range(13, 25)})              # F13..F24 = HID 104..115
KEYS.update({f"kp{i}": 88 + i for i in range(1, 10)})              # Num 1..9 = HID 89..97
# special keys of the HID keyboard page: name -> (usage, label)
SPECIAL_KEYS = {
    'undokey': (122, 'Rückgängig-Taste'),
    'againkey': (121, 'Wiederholen-Taste'),
    'cutkey': (123, 'Ausschneiden-Taste'),
    'copykey': (124, 'Kopieren-Taste'),
    'pastekey': (125, 'Einfügen-Taste'),
    'findkey': (126, 'Suchen-Taste'),
    'helpkey': (117, 'Hilfe-Taste'),
    'propskey': (118, 'Eigenschaften-Taste'),
    'selectkey': (119, 'Auswählen-Taste'),
    'stopkey': (120, 'Stopp-Taste'),
    'executekey': (116, 'Ausführen-Taste'),
    'powerkey': (102, 'Ein/Aus-Taste'),
    'kbmute': (127, 'Stumm (Tastatur)'),
    'kbvolup': (128, 'Lauter (Tastatur)'),
    'kbvoldown': (129, 'Leiser (Tastatur)'),
    'kpequal': (103, 'Num ='),
    'kpcomma': (133, 'Num Komma (extra)'),
    'nonushash': (50, 'ISO #'),
    'intl1': (135, 'International 1 (Ro)'),
    'intl2': (136, 'International 2 (Kana)'),
    'intl3': (137, 'International 3 (Yen)'),
    'intl4': (138, 'International 4 (Henkan)'),
    'intl5': (139, 'International 5 (Muhenkan)'),
    'lang1': (144, 'Sprache 1 (Hangul)'),
    'lang2': (145, 'Sprache 2 (Hanja)'),
}
KEYS.update({name: usage for name, (usage, _) in SPECIAL_KEYS.items()})
KEY_NAME = {v: k for k, v in KEYS.items()}

# alternative spellings for input (German, English, short forms) -> internal name
ALIASES = {"strg": "ctrl", "control": "ctrl", "umschalt": "shift", "umsch": "shift",
           "win": "gui", "super": "gui", "meta": "gui", "cmd": "gui", "altgr": "ralt",
           "rightctrl": "rctrl", "rightshift": "rshift", "rightalt": "ralt", "rightwin": "rgui",
           "rwin": "rgui", "eingabe": "enter", "return": "enter", "escape": "esc",
           "leertaste": "space", "leer": "space", "rücktaste": "backspace", "entf": "delete",
           "del": "delete", "einfg": "insert", "ins": "insert", "pos1": "home", "ende": "end",
           "bildauf": "pageup", "bildab": "pagedown", "pgup": "pageup", "pgdn": "pagedown",
           "hoch": "up", "runter": "down", "links": "left", "rechts": "right", "druck": "printscreen",
           "plus": "kpplus", "punkt": "dot", "komma": "comma"}

_DISPLAY_DE = {"ctrl": "Strg", "shift": "Umschalt", "alt": "Alt", "gui": "Win", "rctrl": "Strg rechts",
               "rshift": "Umschalt rechts", "ralt": "AltGr", "rgui": "Win rechts", "enter": "Eingabe",
               "space": "Leertaste", "backspace": "Rücktaste", "delete": "Entf", "insert": "Einfg",
               "home": "Pos1", "end": "Ende", "pageup": "Bild auf", "pagedown": "Bild ab",
               "up": "Pfeil hoch", "down": "Pfeil runter", "left": "Pfeil links",
               "right": "Pfeil rechts", "printscreen": "Druck", "menu": "Menü",
               "capslock": "Feststell", "scrolllock": "Rollen"}
_DISPLAY_EN = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "gui": "Win", "rctrl": "Right Ctrl",
               "rshift": "Right Shift", "ralt": "AltGr", "rgui": "Right Win", "enter": "Enter",
               "space": "Space", "backspace": "Backspace", "delete": "Delete", "insert": "Insert",
               "home": "Home", "end": "End", "pageup": "Page up", "pagedown": "Page down",
               "up": "Up", "down": "Down", "left": "Left", "right": "Right",
               "printscreen": "Print", "menu": "Menu", "capslock": "Caps Lock",
               "scrolllock": "Scroll Lock"}


def display_key(name):
    """Display name of a key in the active language ('ctrl' -> 'Strg', 'a' -> 'A')."""
    if name in SPECIAL_KEYS:
        return T(SPECIAL_KEYS[name][1])
    n = (_DISPLAY_DE if LANG == "de" else _DISPLAY_EN).get(name)
    if n:
        return n
    if name.startswith("kp") and len(name) > 2:
        rest = {"div": "/", "mul": "*", "minus": "−", "plus": "+", "enter": "Enter", "dot": ","}
        return "Num " + rest.get(name[2:], name[2:])
    if len(name) == 1 or (name[0] == "f" and name[1:].isdigit()) or name == "esc":
        return name.upper() if name != "esc" else "Esc"
    return name.capitalize()


# ---------------------------------------------------------------- media keys (HID consumer page 0x0C)
# The device accepts any consumer usage up to 0x2FF (see its report descriptor). Whether a program
# reacts to a code depends on the desktop. Groups and labels are used by the window.
MEDIA_GROUPS = [
    ('Wiedergabe', [
        ('play', 'Play/Pause', 0xCD),
        ('play-only', 'Nur Play', 0xB0),
        ('pause', 'Nur Pause', 0xB1),
        ('stop', 'Stopp', 0xB7),
        ('next', 'Nächster Titel', 0xB5),
        ('prev', 'Vorheriger Titel', 0xB6),
        ('forward', 'Vorspulen', 0xB3),
        ('rewind', 'Zurückspulen', 0xB4),
        ('record', 'Aufnahme', 0xB2),
        ('shuffle', 'Zufallswiedergabe', 0xB9),
        ('repeat', 'Wiederholen', 0xBC),
        ('eject', 'Auswerfen', 0xB8),
    ]),
    ('Lautstärke', [
        ('vol-up', 'Lauter', 0xE9),
        ('vol-down', 'Leiser', 0xEA),
        ('mute', 'Stumm', 0xE2),
        ('bass-boost', 'Bass-Boost', 0xE5),
    ]),
    ('Bildschirm und Licht', [
        ('bright-up', 'Heller', 0x6F),
        ('bright-down', 'Dunkler', 0x70),
        ('bright-toggle', 'Hintergrundlicht an/aus', 0x72),
        ('bright-min', 'Helligkeit minimal', 0x73),
        ('bright-max', 'Helligkeit maximal', 0x74),
        ('bright-auto', 'Helligkeit automatisch', 0x75),
        ('kbd-light-up', 'Tastaturlicht heller', 0x79),
        ('kbd-light-down', 'Tastaturlicht dunkler', 0x7A),
        ('kbd-light-toggle', 'Tastaturlicht an/aus', 0x7C),
    ]),
    ('Programme', [
        ('media-player', 'Medienspieler', 0x183),
        ('calc', 'Rechner', 0x192),
        ('files', 'Dateimanager', 0x194),
        ('browser', 'Webbrowser', 0x196),
        ('mail', 'E-Mail', 0x18A),
        ('contacts', 'Kontakte', 0x18D),
        ('calendar', 'Kalender', 0x18E),
        ('editor', 'Textverarbeitung', 0x184),
        ('spreadsheet', 'Tabellen', 0x186),
        ('chat', 'Chat', 0x199),
        ('messenger', 'Messenger', 0x1BC),
        ('documents', 'Dokumente', 0x1A7),
        ('images', 'Bilder', 0x1B6),
        ('music', 'Musik', 0x1B7),
        ('videos', 'Videos', 0x1B8),
        ('control-panel', 'Systemeinstellungen', 0x19F),
    ]),
    ('Browser', [
        ('www-home', 'Browser-Startseite', 0x223),
        ('www-back', 'Browser zurück', 0x224),
        ('www-forward', 'Browser vor', 0x225),
        ('www-reload', 'Neu laden (Browser)', 0x227),
        ('www-stop', 'Laden abbrechen', 0x226),
        ('www-search', 'Websuche', 0x221),
        ('www-bookmarks', 'Lesezeichen', 0x22A),
    ]),
    ('Bearbeiten und Fenster', [
        ('new', 'Neu', 0x201),
        ('open', 'Öffnen', 0x202),
        ('close', 'Schließen', 0x203),
        ('save', 'Speichern', 0x207),
        ('print', 'Drucken', 0x208),
        ('undo', 'Rückgängig', 0x21A),
        ('redo', 'Wiederherstellen', 0x279),
        ('zoom-in', 'Vergrößern', 0x22D),
        ('zoom-out', 'Verkleinern', 0x22E),
        ('reply', 'Antworten', 0x289),
        ('mail-forward', 'Weiterleiten', 0x28B),
        ('send', 'Senden', 0x28C),
        ('all-windows', 'Alle Fenster zeigen', 0x29F),
        ('all-apps', 'Alle Programme zeigen', 0x2A2),
        ('next-layout', 'Tastaturlayout wechseln', 0x29D),
    ]),
    ('System', [
        ('power', 'Ein/Aus', 0x30),
        ('sleep', 'Ruhezustand', 0x32),
        ('lock', 'Bildschirm sperren', 0x19E),
        ('logoff', 'Abmelden', 0x19C),
        ('voice', 'Sprachbefehl', 0xCF),
    ]),
]
MEDIA = [item for _, items in MEDIA_GROUPS for item in items]
MEDIA_BY_NAME = {n: u for n, _, u in MEDIA}
MEDIA_LABEL = {u: lbl for _, lbl, u in MEDIA}

# ready-made key combinations (defaults of KDE Plasma and common programs; they can be changed there)
SHORTCUT_GROUPS = [
    ('Bearbeiten', [
        ('Kopieren', 'ctrl+c'),
        ('Einfügen', 'ctrl+v'),
        ('Ausschneiden', 'ctrl+x'),
        ('Rückgängig', 'ctrl+z'),
        ('Wiederherstellen', 'ctrl+shift+z'),
        ('Alles markieren', 'ctrl+a'),
        ('Speichern', 'ctrl+s'),
        ('Suchen', 'ctrl+f'),
    ]),
    ('Browser-Tabs', [
        ('Neuer Tab', 'ctrl+t'),
        ('Tab schließen', 'ctrl+w'),
        ('Tab wiederherstellen', 'ctrl+shift+t'),
        ('Nächster Tab', 'ctrl+tab'),
        ('Voriger Tab', 'ctrl+shift+tab'),
    ]),
    ('Fenster und Desktop (KDE)', [
        ('Fenster schließen', 'alt+f4'),
        ('Fenster wechseln', 'alt+tab'),
        ('Fenster maximieren', 'gui+pageup'),
        ('Fenster minimieren', 'gui+pagedown'),
        ('Desktop anzeigen', 'gui+d'),
        ('Übersicht', 'gui+w'),
        ('Desktop nach links', 'ctrl+gui+left'),
        ('Desktop nach rechts', 'ctrl+gui+right'),
        ('Bildschirm sperren', 'gui+l'),
        ('KRunner', 'alt+space'),
        ('Dateimanager öffnen', 'gui+e'),
        ('Konsole öffnen', 'ctrl+alt+t'),
        ('Zwischenablage-Verlauf', 'gui+v'),
    ]),
    ('Bildschirmfoto (KDE)', [
        ('Bildschirmfoto', 'printscreen'),
        ('Bereich fotografieren', 'gui+shift+printscreen'),
    ]),
]

# ---------------------------------------------------------------- microphone
# The macropad can only send keys, and there is no standard media code for the microphone. These
# functions are therefore F keys: Linux turns F20 into "microphone mute", which desktops handle out
# of the box. F14 / F15 are free keys that are bound once to the microphone volume in the desktop.
MICROPHONE = [("mute", "Mikrofon stumm", "f20", "Mikro stumm"),
              ("down", "Mikrofon leiser", "f14", "Mikro leiser"),
              ("up", "Mikrofon lauter", "f15", "Mikro lauter")]
MIC_BY_NAME = {name: key for name, _, key, _ in MICROPHONE}


def mic_action(name):
    return Action(KIND_KEYS, chords=[Chord([], KEYS[MIC_BY_NAME[name]])])


def mic_of(action):
    """The MICROPHONE entry an action stands for, or None."""
    if action.kind != KIND_KEYS or len(action.chords) != 1 or action.chords[0].mods:
        return None
    return next((m for m in MICROPHONE if KEYS[m[2]] == action.chords[0].usage), None)


# ---------------------------------------------------------------- mouse
MOUSE_MODS = {"": 0, "ctrl": 0xF1, "shift": 0xF2, "alt": 0xF3}
# name, label, (buttons, wheel, move x, move y). The device has 3 mouse buttons.
MOUSE_ACTIONS = [
    ('left', 'Linksklick', (1, 0, 0, 0)),
    ('right', 'Rechtsklick', (2, 0, 0, 0)),
    ('middle', 'Mittelklick', (4, 0, 0, 0)),
    ('left+right', 'Links+Rechts-Klick', (3, 0, 0, 0)),
    ('wheel-up', 'Mausrad hoch', (0, 1, 0, 0)),
    ('wheel-down', 'Mausrad runter', (0, -1, 0, 0)),
    ('wheel-up-fast', 'Mausrad hoch (schnell)', (0, 5, 0, 0)),
    ('wheel-down-fast', 'Mausrad runter (schnell)', (0, -5, 0, 0)),
    ('move-up', 'Maus nach oben', (0, 0, 0, -20)),
    ('move-down', 'Maus nach unten', (0, 0, 0, 20)),
    ('move-left', 'Maus nach links', (0, 0, -20, 0)),
    ('move-right', 'Maus nach rechts', (0, 0, 20, 0)),
]
MOUSE_BY_NAME = {n: v for n, _, v in MOUSE_ACTIONS}

# ---------------------------------------------------------------- actions
@dataclass
class Chord:
    """One step of a key sequence: modifiers (names) plus at most one key (HID usage or 0)."""
    mods: list = field(default_factory=list)
    usage: int = 0
    delay: int = 0                                  # pause before this step in milliseconds

    def text(self):
        keys = "+".join(self.mods + ([KEY_NAME.get(self.usage, f"usage{self.usage}")] if self.usage else []))
        return keys + (f"@{self.delay}" if self.delay else "")

    def display(self):
        names = self.mods + ([KEY_NAME.get(self.usage, f"usage{self.usage}")] if self.usage else [])
        text = "+".join(display_key(n) for n in names)
        return (f"[{self.delay} ms] " if self.delay else "") + text


@dataclass
class Action:
    """What a key does. kind: KIND_NONE, KIND_KEYS, KIND_MEDIA, KIND_MOUSE (or another raw kind)."""
    kind: int = KIND_NONE
    chords: list = field(default_factory=list)     # KIND_KEYS
    media: int = 0                                 # KIND_MEDIA: consumer usage
    mouse_mod: str = ""                            # KIND_MOUSE: "", "ctrl", "shift", "alt"
    buttons: int = 0                               # KIND_MOUSE: 1 left, 2 right, 4 middle
    dx: int = 0
    dy: int = 0
    wheel: int = 0
    raw: bytes = b""                               # unknown kinds are kept byte for byte

    def entries(self):
        """Entry values of the bind message (one byte each)."""
        if self.kind == KIND_KEYS:
            out = []
            for c in self.chords:
                out += [MODIFIERS[m] for m in c.mods]
                if c.usage:
                    out.append(c.usage)
            if len(out) > MAX_ENTRIES:
                raise ValueError(T("Zu viele Tasten (höchstens {n}).").format(n=MAX_ENTRIES))
            return out
        if self.kind == KIND_MEDIA:
            return [self.media & 0xFF, self.media >> 8]
        if self.kind == KIND_MOUSE:
            return [MOUSE_MODS[self.mouse_mod], self.buttons & 0xFF, self.dx & 0xFF, self.dy & 0xFF,
                    self.wheel & 0xFF]
        return []

    def delays(self):
        """Pause before each entry (same order as entries()); a step's pause sits on its first entry."""
        if self.kind != KIND_KEYS:
            return [0] * len(self.entries())
        out = []
        for ch in self.chords:
            n = len(ch.mods) + (1 if ch.usage else 0)
            if n:
                out += [max(0, min(MAX_DELAY, ch.delay))] + [0] * (n - 1)
        return out

    def describe(self):
        """Short readable text for lists and buttons."""
        if self.kind == KIND_NONE:
            return T("Nicht belegt")
        if self.kind == KIND_KEYS:
            import macropad_kde                          # (imports this module itself)
            audio = macropad_kde.describe(self)
            if audio:
                return audio
            mic = mic_of(self)
            if mic:
                return T(mic[3])
            text = chords_to_text(self.chords)
            if text and len(self.chords) > 1:
                return f"{T('Text')}: {text}"
            return ", ".join(c.display() for c in self.chords) or T("Nicht belegt")
        if self.kind == KIND_MEDIA:
            lbl = MEDIA_LABEL.get(self.media)
            return T(lbl) if lbl else f"{T('Medien')} 0x{self.media:03X}"
        if self.kind == KIND_MOUSE:
            parts = []
            if self.mouse_mod:
                parts.append(display_key(self.mouse_mod))
            for name, lbl, value in MOUSE_ACTIONS:
                if value == (self.buttons, self.wheel, self.dx, self.dy):
                    parts.append(T(lbl))
                    break
            else:
                parts.append(f"{T('Maus')} b={self.buttons} dx={self.dx} dy={self.dy} w={self.wheel}")
            return "+".join(parts)
        return T("Unbekannt ({kind})").format(kind=self.kind)

    def to_text(self):
        """Text form used by the command line and the backup files (see parse_action)."""
        if self.kind == KIND_NONE:
            return "off"
        if self.kind == KIND_KEYS:
            return "keys:" + ",".join(c.text() for c in self.chords)
        if self.kind == KIND_MEDIA:
            name = next((n for n, _, u in MEDIA if u == self.media), f"0x{self.media:x}")
            return "media:" + name
        if self.kind == KIND_MOUSE:
            value = (self.buttons, self.wheel, self.dx, self.dy)
            name = next((n for n, _, v in MOUSE_ACTIONS if v == value), None)
            if name:
                return "mouse:" + (self.mouse_mod + "+" if self.mouse_mod else "") + name
            return f"mouse:raw:{self.mouse_mod or '-'}:{self.buttons}:{self.dx}:{self.dy}:{self.wheel}"
        return "raw:" + self.raw.hex()


def _signed(b):
    return b - 256 if b > 127 else b


def parse_chord(text):
    """'ctrl+shift+a' -> Chord. Raises ValueError."""
    mods, usage = [], 0
    text, _, pause = text.partition("@")                 # "b@500" = wait 500 ms before b
    delay = 0
    if pause.strip():
        if not pause.strip().isdigit() or int(pause) > MAX_DELAY:
            raise ValueError(T("Pause muss zwischen 0 und {n} ms liegen.").format(n=MAX_DELAY))
        delay = int(pause)
    for part in text.lower().replace(" ", "").split("+"):
        if not part:
            continue
        part = ALIASES.get(part, part)
        if part in MODIFIERS:
            if part not in mods:
                mods.append(part)
        elif part in KEYS and not usage:
            usage = KEYS[part]
        elif part.startswith("usage") and part[5:].isdigit() and not usage:
            usage = int(part[5:])
        else:
            raise ValueError(T("Unbekannte Taste: {part!r}").format(part=part))
    mods.sort(key=MODIFIER_ORDER.index)
    return Chord(mods, usage, delay)


def parse_action(text):
    """Text form -> Action. Examples:
       off | keys:ctrl+c | keys:ctrl+c,ctrl+v | text:Hello | media:vol-up | mouse:left |
       mouse:ctrl+wheel-up | mouse:raw:-:1:0:0:0 | raw:<hex>"""
    text = text.strip()
    kind, _, arg = text.partition(":")
    kind = kind.lower()
    if kind in ("off", "none", ""):
        return Action()
    if kind == "keys":
        chords = [parse_chord(p) for p in arg.split(",") if p.strip()]
        a = Action(KIND_KEYS, chords=chords)
        a.entries()                                                 # checks the length
        return a
    if kind == "text":
        a = Action(KIND_KEYS, chords=text_to_chords(arg))
        a.entries()
        return a
    if kind == "mic":
        if arg.lower() not in MIC_BY_NAME:
            raise ValueError(T("Unbekannte Medienfunktion: {name!r}").format(name=arg))
        return mic_action(arg.lower())
    if kind == "media":
        name = arg.lower()
        if name in MEDIA_BY_NAME:
            return Action(KIND_MEDIA, media=MEDIA_BY_NAME[name])
        if re.fullmatch(r"0x[0-9a-f]{1,3}", name):
            return Action(KIND_MEDIA, media=int(name, 16))
        raise ValueError(T("Unbekannte Medienfunktion: {name!r}").format(name=arg))
    if kind == "mouse":
        if arg.startswith("raw:"):
            _, mod, b, dx, dy, w = arg.split(":")
            mod = "" if mod == "-" else mod
            if mod not in MOUSE_MODS:
                raise ValueError(T("Unbekannte Mausaktion: {name!r}").format(name=arg))
            return Action(KIND_MOUSE, mouse_mod=mod, buttons=int(b), dx=int(dx), dy=int(dy), wheel=int(w))
        mod, _, name = arg.lower().partition("+")             # optional modifier in front
        mod = ALIASES.get(mod, mod)
        if mod not in MOUSE_MODS or not name:
            mod, name = "", arg.lower()
        if mod not in MOUSE_MODS or name not in MOUSE_BY_NAME:
            raise ValueError(T("Unbekannte Mausaktion: {name!r}").format(name=arg))
        b, w, dx, dy = MOUSE_BY_NAME[name]
        return Action(KIND_MOUSE, mouse_mod=mod, buttons=b, wheel=w, dx=dx, dy=dy)
    if kind == "raw":
        raw = bytes.fromhex(arg)
        return decode(bytes([REPORT_ID, CMD_BIND]) + raw)
    raise ValueError(T("Unbekannte Taste: {part!r}").format(part=text))


# ---------------------------------------------------------------- typing text
# characters -> (shift?, key name) for a US and a German host keyboard layout
_US = {"-": (0, "minus"), "=": (0, "equal"), "[": (0, "leftbracket"), "]": (0, "rightbracket"),
       "\\": (0, "backslash"), ";": (0, "semicolon"), "'": (0, "quote"), "`": (0, "grave"),
       ",": (0, "comma"), ".": (0, "dot"), "/": (0, "slash"), "_": (1, "minus"), "+": (1, "equal"),
       "{": (1, "leftbracket"), "}": (1, "rightbracket"), "|": (1, "backslash"), ":": (1, "semicolon"),
       '"': (1, "quote"), "~": (1, "grave"), "<": (1, "comma"), ">": (1, "dot"), "?": (1, "slash"),
       "!": (1, "1"), "@": (1, "2"), "#": (1, "3"), "$": (1, "4"), "%": (1, "5"), "^": (1, "6"),
       "&": (1, "7"), "*": (1, "8"), "(": (1, "9"), ")": (1, "0")}
_DE = {"ß": (0, "minus"), "?": (1, "minus"), "´": (0, "equal"), "`": (1, "equal"),
       "ü": (0, "leftbracket"), "Ü": (1, "leftbracket"), "+": (0, "rightbracket"), "*": (1, "rightbracket"),
       "#": (0, "backslash"), "'": (1, "backslash"), "ö": (0, "semicolon"), "Ö": (1, "semicolon"),
       "ä": (0, "quote"), "Ä": (1, "quote"), "^": (0, "grave"), "°": (1, "grave"),
       ",": (0, "comma"), ";": (1, "comma"), ".": (0, "dot"), ":": (1, "dot"), "-": (0, "slash"),
       "_": (1, "slash"), "<": (0, "nonusbackslash"), ">": (1, "nonusbackslash"),
       "!": (1, "1"), '"': (1, "2"), "§": (1, "3"), "$": (1, "4"), "%": (1, "5"), "&": (1, "6"),
       "/": (1, "7"), "(": (1, "8"), ")": (1, "9"), "=": (1, "0")}
_DE_ALTGR = {"@": "q", "€": "e", "{": "7", "[": "8", "]": "9", "}": "0", "\\": "minus", "~": "rightbracket",
             "|": "nonusbackslash"}


def text_to_chords(text, layout=None):
    """Text -> chords for typing it on a host with the given keyboard layout ('de' or 'us')."""
    layout = layout or ("de" if LANG == "de" else "us")
    out = []
    for ch in text:
        if ch == "\n":
            out.append(Chord([], KEYS["enter"]))
            continue
        if ch == " ":
            out.append(Chord([], KEYS["space"]))
            continue
        if ch == "\t":
            out.append(Chord([], KEYS["tab"]))
            continue
        low = ch.lower()
        if layout == "de" and low in ("y", "z"):
            low = "z" if low == "y" else "y"                          # German QWERTZ
        if low in KEYS and len(low) == 1:
            out.append(Chord(["shift"] if ch != ch.lower() else [], KEYS[low]))
            continue
        table = _DE if layout == "de" else _US
        if ch in table:
            sh, name = table[ch]
            out.append(Chord(["shift"] if sh else [], KEYS[name]))
        elif layout == "de" and ch in _DE_ALTGR:
            out.append(Chord(["ralt"], KEYS[_DE_ALTGR[ch]]))
        else:
            raise ValueError(T("Unbekannte Taste: {part!r}").format(part=ch))
    return out


def chords_to_text(chords, layout=None):
    """Reverse of text_to_chords: the typed text, or None if the chords are not plain typing."""
    layout = layout or ("de" if LANG == "de" else "us")
    table = {}
    for ch in [chr(i) for i in range(32, 127)] + list("äöüÄÖÜß§°´€"):
        try:
            (chord,) = text_to_chords(ch, layout)
        except ValueError:
            continue
        table.setdefault((tuple(chord.mods), chord.usage), ch)
    out = []
    for chord in chords:
        if chord.delay:                                  # typing with pauses is shown step by step
            return None
        ch = table.get((tuple(chord.mods), chord.usage))
        if ch is None:
            return None
        out.append(ch)
    return "".join(out)


# ---------------------------------------------------------------- messages
def message(payload):
    """Report ID + payload, padded to 64 bytes."""
    if len(payload) > MSG_LEN:
        raise ValueError("message too long")
    return bytes([REPORT_ID]) + bytes(payload) + bytes(MSG_LEN - len(payload))


def encode(key_id, layer, action):
    """Bind message (65 bytes) for one key on one layer."""
    if not 1 <= key_id <= N_KEYS or layer not in LAYERS:
        raise ValueError("invalid key or layer")
    if action.kind not in (KIND_NONE, KIND_KEYS, KIND_MEDIA, KIND_MOUSE):
        body = bytearray(action.raw.ljust(MSG_LEN - 1, b"\0")[:MSG_LEN - 1])   # keep unknown kinds as they are
        body[OFF_KEY - 2], body[OFF_LAYER - 2] = key_id, layer       # body starts at byte 2
        return message(bytes([CMD_BIND]) + bytes(body))
    entries = action.entries()
    # "Not assigned" is a keyboard binding without keys: with kind 0 the device only changes the
    # kind byte and keeps the old keys (measured on firmware 11).
    kind = KIND_KEYS if action.kind == KIND_NONE else action.kind
    count = 4 if action.kind == KIND_MOUSE else len(entries)
    msg = bytearray(message([CMD_BIND, key_id, layer, kind, 1, count]))      # byte 5 is always 1
    # each entry is: pause before it in ms (2 bytes, high byte first), value
    for i, (v, pause) in enumerate(zip(entries, action.delays())):
        msg[OFF_ENTRIES + 3 * i:OFF_ENTRIES + 3 * i + 3] = bytes([pause >> 8, pause & 0xFF, v])
    return bytes(msg)


def decode(report):
    """Bind message or read-back answer (65 bytes incl. report ID) -> Action."""
    r = bytes(report).ljust(MSG_LEN + 1, b"\0")
    kind, count = r[OFF_KIND], r[OFF_COUNT]
    vals = [r[OFF_ENTRIES + 3 * i + 2] for i in range(MAX_ENTRIES)]
    if kind == KIND_NONE:
        return Action()
    if kind == KIND_KEYS:
        chords, mods, pause = [], [], 0
        for i, v in enumerate(vals[:count]):
            pause += (r[OFF_ENTRIES + 3 * i] << 8) | r[OFF_ENTRIES + 3 * i + 1]
            if v in MODIFIER_NAME:
                mods.append(MODIFIER_NAME[v])
            else:
                chords.append(Chord(sorted(mods, key=MODIFIER_ORDER.index), v, pause))
                mods, pause = [], 0
        if mods:                                                      # modifier alone at the end
            chords.append(Chord(sorted(mods, key=MODIFIER_ORDER.index), 0, pause))
        chords = [ch for ch in chords if ch.mods or ch.usage]
        return Action(KIND_KEYS, chords=chords) if chords else Action()      # no keys = not assigned
    if kind == KIND_MEDIA:
        return Action(KIND_MEDIA, media=vals[0] | (vals[1] << 8))
    if kind == KIND_MOUSE and r[OFF_SUB] == 1:
        mod = next((k for k, v in MOUSE_MODS.items() if v == vals[0]), "")
        return Action(KIND_MOUSE, mouse_mod=mod, buttons=vals[1], dx=_signed(vals[2]),
                      dy=_signed(vals[3]), wheel=_signed(vals[4]))
    return Action(kind, raw=r[2:])


def same_binding(a, b):
    """True if two bind messages store the same thing (bytes 2..63, the rest is padding)."""
    return bytes(a)[2:MSG_LEN] == bytes(b)[2:MSG_LEN]


def encode_light(layer, mode, colors):
    """Lighting message (65 bytes) for one layer."""
    if layer not in LAYERS or mode not in LIGHT_MODES or len(colors) != N_LEDS:
        raise ValueError("invalid lighting")
    return message([CMD_LIGHT_WRITE, LIGHT, layer - 1, mode] + [v for rgb in colors for v in rgb])


def send_order(lights, show=None):
    """Layers in ascending order, the one to be displayed at the end."""
    return sorted(lights.items(), key=lambda item: (item[0] == show, item[0]))


def decode_light(answer):
    """Answer to the lighting read command: 03 FA <mode> 16 x RGB."""
    a = bytes(answer)
    return a[2], [tuple(a[3 + 3 * i:6 + 3 * i]) for i in range(N_LEDS)]


def lights_to_json(lights):
    return {str(layer): {"mode": mode, "colors": ["%02x%02x%02x" % tuple(x) for x in colors]}
            for layer, (mode, colors) in lights.items()}


def lights_from_json(d):
    return {int(layer): (int(v["mode"]), [tuple(bytes.fromhex(x)) for x in v["colors"]])
            for layer, v in d.items()}


# ---------------------------------------------------------------- configuration (all layers)
def empty_config():
    return {layer: [Action() for _ in range(N_KEYS)] for layer in LAYERS}


def factory_action(key_id):
    """Factory assignment (same on all layers): keys a..p, knobs q r s / t u v / w x y."""
    return Action(KIND_KEYS, chords=[Chord([], KEYS["abcdefghijklmnopqrstuvwxy"[key_id - 1]])])


def factory_layer():
    return [factory_action(k + 1) for k in range(N_KEYS)]


def copy_action(a):
    """Independent copy of an action (chords are mutable lists)."""
    return Action(a.kind, [Chord(list(ch.mods), ch.usage, ch.delay) for ch in a.chords], a.media, a.mouse_mod,
                  a.buttons, a.dx, a.dy, a.wheel, a.raw)


def config_to_json(cfg):
    return {str(layer): {str(k + 1): a.to_text() for k, a in enumerate(acts)} for layer, acts in cfg.items()}


def config_from_json(d):
    cfg = empty_config()
    for layer, keys in d.items():
        for k, text in keys.items():
            cfg[int(layer)][int(k) - 1] = parse_action(text)
    return cfg


# ---------------------------------------------------------------- device discovery
SYSFS = os.environ.get("MACROPAD_SYSFS") or "/sys/class/hidraw"     # replaceable for tests
_selected = None                                                    # selected device (port id)


def _uevent(text):
    return dict(ln.split("=", 1) for ln in text.splitlines() if "=" in ln)


def find_devices():
    """All connected macropads: [{'path', 'phys', 'port', 'label', 'events'}].
    'path' is the configuration node, 'events' the hidraw node that sends the key presses."""
    nodes = {}
    for d in sorted(glob.glob(SYSFS + "/hidraw*")):
        try:
            with open(d + "/device/uevent") as f:
                uevent = f.read()
            with open(d + "/device/report_descriptor", "rb") as f:
                desc = f.read()
        except OSError:
            continue
        if f"0000{USB_VID:04X}:0000{USB_PID:04X}" not in uevent.upper():
            continue                                                # other devices are never touched
        ev = _uevent(uevent)
        base = ev.get("HID_PHYS", "").rsplit("/", 1)[0] or os.path.basename(d)
        entry = nodes.setdefault(base, {"phys": base, "port": base.rsplit("-", 1)[-1],
                                        "path": None, "events": None})
        if desc.startswith(CONFIG_DESC_START):
            entry["path"] = "/dev/" + os.path.basename(d)
        else:
            entry["events"] = "/dev/" + os.path.basename(d)
    out = []
    for e in nodes.values():
        if e["path"]:
            e["label"] = T("Makropad (USB {port})").format(port=e["port"])
            out.append(e)
    return out


def set_selected(phys):
    global _selected
    _selected = phys or None


def find_device():
    devs = find_devices()
    if _selected:
        return next((d for d in devs if d["phys"] == _selected), None)
    return devs[0] if devs else None


class DeviceError(Exception):
    pass


# ---------------------------------------------------------------- device access
class Macropad:
    """Open configuration channel of one macropad."""

    TIMEOUT = float(os.environ.get("MACROPAD_TIMEOUT", 1.0))      # seconds per answer
    COMMIT_WAIT = 0.2

    def __init__(self, path=None):
        if path is None:
            dev = find_device()
            if not dev:
                raise DeviceError(T("Kein Makropad gefunden (USB 514c:8850)."))
            path = dev["path"]
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError:
            raise DeviceError(T("Keine Berechtigung für {path}. Bitte ./install.sh ausführen und das "
                                "Makropad neu einstecken.").format(path=path)) from None
        except OSError as e:
            raise DeviceError(str(e)) from None
        self.layout = None
        self.firmware = None

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # -- low level
    def _drain(self):
        """Throw away answers that are still waiting."""
        while select.select([self.fd], [], [], 0)[0]:
            try:
                os.read(self.fd, 128)
            except BlockingIOError:
                break

    def send(self, payload):
        msg = payload if len(payload) == MSG_LEN + 1 else message(payload)
        log.debug("-> %s", msg[:24].hex(" "))
        try:
            os.write(self.fd, msg)
        except OSError as e:
            raise DeviceError(T("Schreiben fehlgeschlagen: {err}").format(err=e)) from None

    def receive(self, expect=None, timeout=None):
        """One answer (65 bytes incl. report ID) to the command `expect`. Other answers are skipped:
        every program that has the device open sees all answers. Raises DeviceError on timeout."""
        end = time.monotonic() + (timeout or self.TIMEOUT)
        while True:
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                raise DeviceError(T("Das Makropad antwortet nicht."))
            try:
                data = os.read(self.fd, 128)
            except BlockingIOError:
                continue
            if len(data) > 1 and data[0] == REPORT_ID and expect in (None, data[1]):
                log.debug("<- %s", data[:24].hex(" "))
                return data.ljust(MSG_LEN + 1, b"\0")

    # -- lighting (one mode and 16 colours per layer)
    def read_light(self, layer):
        """(mode, [16 x (r, g, b)]) of one layer (1..3)."""
        self.check_supported()
        self._drain()
        self.send([CMD_READ, LIGHT, layer - 1])
        return decode_light(self.receive(CMD_READ))

    def read_lights(self):
        return {layer: self.read_light(layer) for layer in LAYERS}

    def write_lights(self, lights, show=None):
        """lights: {layer: (mode, colors)}. Shown and stored right away; verified by reading back.
        The device displays whatever lighting message it received LAST, even if another layer is
        active (it is correct again after switching layers). `show` = layer to send last.
        No commit here: a commit after lighting messages keeps the device from showing them."""
        self.check_supported()
        lights = {layer: (mode, [tuple(x) for x in colors]) for layer, (mode, colors) in lights.items()}
        if show is not None and lights and show not in lights:
            lights[show] = self.read_light(show)                      # unchanged, only to display it
        for layer, (mode, colors) in send_order(lights, show):
            log.info("Schreibe Beleuchtung Ebene %d: Modus %d", layer, mode)
            self.send(encode_light(layer, mode, colors))
            time.sleep(0.002)
        time.sleep(self.COMMIT_WAIT)                    # give the device time to store it
        for layer, (mode, colors) in sorted(lights.items()):
            got = self.read_light(layer)
            if got != (mode, [tuple(x) for x in colors]):
                log.error("Prüfung Beleuchtung %d: geschrieben %s, gelesen %s", layer, (mode, colors), got)
                raise DeviceError(T("Prüfung fehlgeschlagen: {what} stimmt nach dem Schreiben nicht.")
                                  .format(what=f"{T('Beleuchtung')}, {T('Ebene {n}').format(n=layer)}"))

    # -- commands
    def query(self):
        """Ask for layout and firmware. Returns ((keys, knobs), firmware version).
        Answer: 03 FB <keys> <knobs> <firmware>."""
        self._drain()
        self.send([CMD_QUERY, CMD_QUERY, CMD_QUERY])
        r = self.receive(CMD_QUERY)
        self.layout, self.firmware = (r[2], r[3]), r[4]
        log.info("Makropad %s: %d Tasten, %d Regler, Firmware %d", self.path, r[2], r[3], r[4])
        return self.layout, self.firmware

    def check_supported(self):
        if self.firmware is None:
            self.query()
        if self.firmware < MIN_FIRMWARE:
            raise DeviceError(T("Firmware {fw} wird nicht unterstützt (nur Firmware 10 und neuer).")
                              .format(fw=self.firmware))

    def read_layer_raw(self, layer):
        """Stored bind messages of all keys of one layer: list of N_KEYS answers."""
        self.check_supported()
        self._drain()
        self.send([CMD_READ, N_KEYS, 0, layer])
        out = []
        while len(out) < N_KEYS:                    # answer k belongs to key k of this layer
            r = self.receive(CMD_READ)
            if r[OFF_KEY] == len(out) + 1 and r[OFF_LAYER] == layer:
                out.append(r)
        return out

    def read_layer(self, layer):
        return [decode(r) for r in self.read_layer_raw(layer)]

    def read_all_raw(self):
        return {layer: self.read_layer_raw(layer) for layer in LAYERS}

    def bind(self, key_id, layer, action):
        self.check_supported()
        self.send(encode(key_id, layer, action))

    def commit(self):
        self.send(COMMIT)
        time.sleep(self.COMMIT_WAIT)

    def write_changes(self, changes, verify=True):
        """changes: {(layer, key_id): Action}. Writes, commits and reads back the touched layers."""
        if not changes:
            return
        self.check_supported()
        wanted = {}
        for (layer, key_id), action in sorted(changes.items()):
            msg = encode(key_id, layer, action)
            wanted[(layer, key_id)] = msg
            log.info("Schreibe Ebene %d %s: %s", layer, key_short(key_id), action.to_text())
            self.send(msg)
        self.commit()
        if verify:
            for layer in sorted({lay for lay, _ in wanted}):
                got = self.read_layer_raw(layer)
                for (lay, key_id), msg in wanted.items():
                    if lay == layer and not same_binding(got[key_id - 1], msg):
                        log.error("Prüfung %d/%d: erwartet %s, gelesen %s", layer, key_id,
                                  msg[:24].hex(" "), got[key_id - 1][:24].hex(" "))
                        raise DeviceError(T("Prüfung fehlgeschlagen: {what} stimmt nach dem Schreiben "
                                            "nicht.").format(what=f"{T('Ebene {n}').format(n=layer)}, "
                                                              f"{key_label(key_id)}"))


# ---------------------------------------------------------------- key press listener (key test)
class EventListener:
    """Reads the normal HID reports of the macropad (keyboard / mouse / media) for the key test."""

    def __init__(self, path):
        self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)

    def read(self, timeout=0.5):
        if not select.select([self.fd], [], [], timeout)[0]:
            return None
        try:
            return os.read(self.fd, 64)
        except BlockingIOError:
            return None

    def close(self):
        os.close(self.fd)


def describe_event(report):
    """HID input report -> readable text, or None for 'all keys released'."""
    if not report:
        return None
    rid, data = report[0], report[1:]
    if rid in (1, 4) and len(data) >= 2:                              # keyboard
        mods = [n for i, n in enumerate(("ctrl", "shift", "alt", "gui", "rctrl", "rshift", "ralt", "rgui"))
                if data[0] & (1 << i)]
        keys = [KEY_NAME.get(u, f"usage{u}") for u in data[2:] if u]
        if not mods and not keys:
            return None
        return "+".join(display_key(n) for n in mods + keys)
    if rid == 5 and len(data) >= 2:                                   # consumer control
        u = data[0] | (data[1] << 8)
        if not u:
            return None
        lbl = MEDIA_LABEL.get(u)
        return T(lbl) if lbl else f"{T('Medien')} 0x{u:03X}"
    if rid == 2 and len(data) >= 4:                                   # mouse
        b, w = data[0], _signed(data[3])
        if not b and not w and not data[1] and not data[2]:
            return None
        return f"{T('Maus')} b={b} dx={_signed(data[1])} dy={_signed(data[2])} w={w}"
    return report.hex(" ")


# ---------------------------------------------------------------- backups
def data_dir():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
                        "vbestlife-macropad")


def backup_dir():
    d = os.path.join(data_dir(), "backups")
    os.makedirs(d, exist_ok=True)
    return d


BACKUP_FORMAT, BACKUP_VERSION = "vbestlife-macropad-backup", 1
KEEP_BACKUPS = int(os.environ.get("MACROPAD_KEEP_BACKUPS", 10))   # plus the standard backup
KEEP_MIN, KEEP_MAX = 3, 100


def backup_data(raw, firmware=None, layout=None, lights=None):
    """raw: {layer: [65-byte answers]} -> JSON-able dict (raw bytes plus readable text)."""
    extra = {"lights": lights_to_json(lights)} if lights else {}
    import macropad_kde                                          # (imports this module itself)
    functions = macropad_kde.export_functions([decode(r) for answers in raw.values() for r in answers])
    if functions:
        extra["functions"] = functions
    return {**extra, "format": BACKUP_FORMAT, "version": BACKUP_VERSION,
            "created": datetime.datetime.now().isoformat(timespec="seconds"),
            "firmware": firmware, "layout": list(layout) if layout else None,
            "layers": {str(layer): {str(k + 1): {"raw": bytes(r[1:MSG_LEN]).hex(),
                                                 "action": decode(r).to_text()}
                                    for k, r in enumerate(answers)}
                       for layer, answers in raw.items()}}


def load_backup(path):
    """Backup file -> {layer: [Action]}. Raises ValueError."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("format") != BACKUP_FORMAT:
            raise ValueError
        cfg = empty_config()
        for layer, keys in d["layers"].items():
            for k, entry in keys.items():
                raw = bytes([REPORT_ID]) + bytes.fromhex(entry["raw"])
                cfg[int(layer)][int(k) - 1] = decode(raw)
        return cfg
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise ValueError(T("Keine gültige Sicherungsdatei.")) from None


def save_backup(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def load_backup_functions(path):
    """KDE functions stored in a backup file ({} if it has none)."""
    try:
        with open(path, encoding="utf-8") as f:
            found = json.load(f).get("functions") or {}
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def load_backup_lights(path):
    """Lighting stored in a backup file ({} if it has none). Raises ValueError."""
    try:
        with open(path, encoding="utf-8") as f:
            lights = lights_from_json(json.load(f).get("lights") or {})
        for layer, (mode, colors) in lights.items():
            encode_light(layer, mode, colors)                     # checks the values
        return lights
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise ValueError(T("Keine gültige Sicherungsdatei.")) from None


def standard_backup():
    """File name of the standard backup (state before the first write), or None."""
    names = sorted(n for n in os.listdir(backup_dir()) if n.startswith("original-") and n.endswith(".json"))
    return names[0] if names else None


def prune_backups(keep=None):
    """Delete the oldest automatic backups. The very first one ("original-...") and manual files stay."""
    keep = max(1, keep or KEEP_BACKUPS)
    d = backup_dir()
    autos = sorted((n for n in os.listdir(d) if n.startswith("auto-") and n.endswith(".json")),
                   key=lambda n: (os.path.getmtime(os.path.join(d, n)), n))
    for n in autos[:-keep]:
        try:
            os.remove(os.path.join(d, n))
        except OSError:
            pass


def auto_backup(raw, firmware=None, layout=None, lights=None):
    """Save the state before a write. The very first backup is never deleted."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    d = backup_dir()
    first = not any(n.startswith("original") for n in os.listdir(d))
    prefix = "original-" if first else "auto-"
    path, n = os.path.join(d, prefix + stamp + ".json"), 1
    while os.path.exists(path):                                    # never overwrite a backup
        n += 1
        path = os.path.join(d, f"{prefix}{stamp}-{n}.json")
    save_backup(path, backup_data(raw, firmware, layout, lights))
    prune_backups()
    log.info("Sicherung: %s", path)
    return path


def diff(old_cfg, new_cfg):
    """{(layer, key_id): Action} of all keys that differ."""
    out = {}
    for layer in LAYERS:
        for k in range(N_KEYS):
            a, b = old_cfg[layer][k], new_cfg[layer][k]
            if encode(k + 1, layer, a) != encode(k + 1, layer, b):
                out[(layer, k + 1)] = b
    return out
