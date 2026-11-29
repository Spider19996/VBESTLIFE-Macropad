"""Key names, media functions, ready-made shortcuts, microphone and mouse tables."""


from vbmacropad.i18n import T, LANG
from vbmacropad.core.constants import BUTTON_KEY, N_BUTTONS


def key_label(key_id):
    """Readable name of a key ID (1..25, 26 = the layer button)."""
    if key_id == BUTTON_KEY:
        return T("Ebenentaste")
    if 1 <= key_id <= N_BUTTONS:
        return T("Taste {n}").format(n=key_id)
    knob, part = divmod(key_id - N_BUTTONS - 1, 3)
    text = ("Regler {n} links", "Regler {n} drücken", "Regler {n} rechts")[part]
    return T(text).format(n=knob + 1)

def key_short(key_id):
    """Short name for compact display: 'K1'..'K16', 'R1←', 'R1●', 'R1→'."""
    if key_id == BUTTON_KEY:
        return "E"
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
