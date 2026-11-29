"""USB messages: key bindings and lighting."""


from vbmacropad.core.constants import BUTTON_KEY, CMD_BIND, CMD_LIGHT_WRITE, KIND_KEYS, KIND_LAYER, KIND_MEDIA, KIND_MOUSE, KIND_NONE, LAYER_OPS, LIGHT, LIGHT_MODES, MAX_ENTRIES, MAX_LAYERS, MSG_LEN, N_KEYS, N_LEDS, OFF_COUNT, OFF_ENTRIES, OFF_KEY, OFF_KIND, OFF_LAYER, OFF_SUB, REPORT_ID
from vbmacropad.core.keys import MODIFIER_NAME, MODIFIER_ORDER, MOUSE_MODS
from vbmacropad.core.actions import Action, Chord, _signed


# ---------------------------------------------------------------- messages
def message(payload):
    """Report ID + payload, padded to 64 bytes."""
    if len(payload) > MSG_LEN:
        raise ValueError("message too long")
    return bytes([REPORT_ID]) + bytes(payload) + bytes(MSG_LEN - len(payload))

def encode(key_id, layer, action):
    """Bind message (65 bytes) for one key on one layer."""
    if not (1 <= key_id <= N_KEYS or key_id == BUTTON_KEY) or not 1 <= layer <= MAX_LAYERS:
        raise ValueError("invalid key or layer")
    if action.kind not in (KIND_NONE, KIND_KEYS, KIND_MEDIA, KIND_MOUSE, KIND_LAYER):
        body = bytearray(action.raw.ljust(MSG_LEN - 1, b"\0")[:MSG_LEN - 1])   # keep unknown kinds as they are
        body[OFF_KEY - 2], body[OFF_LAYER - 2] = key_id, layer       # body starts at byte 2
        return message(bytes([CMD_BIND]) + bytes(body))
    entries = action.entries()[:MAX_ENTRIES]           # the rest of a long sequence: see core.extras
    # "Not assigned" is a keyboard binding without keys: with kind 0 the device only changes the
    # kind byte and keeps the old keys (measured on firmware 11).
    kind = KIND_KEYS if action.kind == KIND_NONE else action.kind
    count = 4 if action.kind == KIND_MOUSE else len(entries)
    sub = LAYER_OPS[action.layer_op] if action.kind == KIND_LAYER else 1     # otherwise byte 5 is always 1
    msg = bytearray(message([CMD_BIND, key_id, layer, kind, sub, count]))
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
    if kind == KIND_LAYER:
        op = next((name for name, n in LAYER_OPS.items() if n == r[OFF_SUB]), None)
        if op:
            return Action(KIND_LAYER, layer_op=op, layer=vals[0] if op in ("goto", "hold") else 0)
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
    if not 1 <= layer <= MAX_LAYERS or mode not in LIGHT_MODES or len(colors) != N_LEDS:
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
