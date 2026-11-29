"""What a key does: Chord and Action, their text form and typing text."""
import re
from dataclasses import dataclass, field

from vbmacropad.i18n import T, LANG
from vbmacropad.core.constants import CMD_BIND, KIND_KEYS, KIND_LAYER, KIND_MEDIA, KIND_MOUSE, KIND_NONE, MAX_DELAY, MAX_LAYERS, MAX_LONG, REPORT_ID
from vbmacropad.core.keys import ALIASES, KEYS, KEY_NAME, MEDIA, MEDIA_BY_NAME, MEDIA_LABEL, MIC_BY_NAME, MODIFIERS, MODIFIER_ORDER, MOUSE_ACTIONS, MOUSE_BY_NAME, MOUSE_MODS, MICROPHONE, display_key


# Higher layers know better names for some actions and plug them in here (see desktop.kde and
# storage.layer_names). Each returns "" or None if it has nothing to say.
NAMES = {"function": lambda action: None, "layer": lambda number: ""}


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
    layer_op: str = ""                             # KIND_LAYER: "next", "prev", "goto", "hold"
    layer: int = 0                                 # KIND_LAYER "goto" / "hold": target layer

    def entries(self):
        """Entry values of the bind message (one byte each)."""
        if self.kind == KIND_KEYS:
            out = []
            for c in self.chords:
                out += [MODIFIERS[m] for m in c.mods]
                if c.usage:
                    out.append(c.usage)
            if len(out) > MAX_LONG:
                raise ValueError(T("Zu viele Tasten (höchstens {n}).").format(n=MAX_LONG))
            return out
        if self.kind == KIND_MEDIA:
            return [self.media & 0xFF, self.media >> 8]
        if self.kind == KIND_LAYER:
            return [self.layer]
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
            audio = NAMES["function"](self)
            if audio:
                return audio
            mic = mic_of(self)
            if mic:
                return T(mic[3])
            text = chords_to_text(self.chords)
            if text and len(self.chords) > 1:
                return f"{T('Text')}: {text}"
            return ", ".join(c.display() for c in self.chords) or T("Nicht belegt")
        if self.kind == KIND_LAYER:
            if self.layer_op == "next":
                return T("Nächste Ebene")
            if self.layer_op == "prev":
                return T("Vorherige Ebene")
            text = NAMES["layer"](self.layer) or T("Ebene {n}").format(n=self.layer)
            return text + (" " + T("(beim Halten)") if self.layer_op == "hold" else "")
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
        if self.kind == KIND_LAYER:
            if self.layer_op in ("next", "prev"):
                return "layer:" + self.layer_op
            return "layer:" + ("hold:" if self.layer_op == "hold" else "") + str(self.layer)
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

def mic_action(name):
    return Action(KIND_KEYS, chords=[Chord([], KEYS[MIC_BY_NAME[name]])])


def mic_of(action):
    """The MICROPHONE entry an action stands for, or None."""
    if action.kind != KIND_KEYS or len(action.chords) != 1 or action.chords[0].mods:
        return None
    return next((m for m in MICROPHONE if KEYS[m[2]] == action.chords[0].usage), None)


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
    if kind == "layer":
        value = arg.strip().lower()
        if value in ("next", "prev"):
            return Action(KIND_LAYER, layer_op=value)
        op, _, number = value.rpartition(":")
        if op in ("", "hold") and number.isdigit() and 1 <= int(number) <= MAX_LAYERS:
            return Action(KIND_LAYER, layer_op=op or "goto", layer=int(number))
        raise ValueError(T("Unbekannte Taste: {part!r}").format(part=text))
    if kind == "raw":
        raw = bytes.fromhex(arg)
        from vbmacropad.core.protocol import decode  # (protocol imports this module)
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
