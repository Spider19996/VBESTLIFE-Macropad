"""The extra memory of the custom firmware: everything that does not fit into the fixed record of a key.

Holding, double click, two keys together, turning a pressed knob, repeat / on-off, and the rest of long
key sequences share one block of POOL_SIZE bytes (format: see macropad_extra.c / docs/PROTOCOL.md). Only what
is used takes space. This module turns the parts of a Setup into that block and back.
"""
from vbmacropad.core.actions import Action
from vbmacropad.core.constants import BUTTON_KEY, KIND_KEYS, KIND_MOUSE, KIND_NONE, MAX_ENTRIES, MAX_LAYERS
from vbmacropad.core.constants import MSG_LEN, N_BUTTONS, N_KEYS, OFF_COUNT, OFF_ENTRIES, OFF_KIND, OFF_SUB
from vbmacropad.core.constants import REPORT_ID, CMD_BIND, POOL_SIZE
from vbmacropad.core.protocol import decode, encode

HEAD = 8
TRIGGERS = {"hold": 1, "double": 2, "combo": 3, "turned": 4}
MORE, OPTIONS = 5, 6
REPEAT, TOGGLE = 1, 2                              # option flags
DEFAULT_TIMING = (40, 25)                          # hold and double click time in steps of 10 ms


def knob_press(key):
    """The press key of the knob a turn key belongs to, or None for other keys."""
    if N_BUTTONS < key <= N_KEYS:
        return N_BUTTONS + 2 + 3 * ((key - N_BUTTONS - 1) // 3)
    return None


def triggers_of(key):
    """Which extra functions a key can have. Knob turns only know "turned" (while the knob is pressed)."""
    if N_BUTTONS < key <= N_KEYS and key != knob_press(key):
        return ("turned",)
    return ("hold", "double", "combo")


def combo_slot(layer, key, partner):
    """The key of Setup.extras for two keys pressed together (the order does not matter)."""
    first, second = sorted((key, partner))
    return (layer, first, "combo", second)


def swap_keys(setup, layer, a, b, copy=False):
    """The extra functions move with their keys: swap those of keys `a` and `b` on one layer, or with `copy`
    give `b` those of `a`. A function the other key cannot have (e.g. holding on a knob turn) stays."""
    other = {a: b, b: a}
    moved = {}
    for (n, key, trigger, partner), action in setup.extras.items():
        slot = (n, key, trigger, partner)
        if n == layer and trigger != "combo":
            if copy:
                moved.setdefault(slot, action)
                if key == b and "".join(triggers_of(a)) == "".join(triggers_of(b)):
                    moved.pop(slot)
                if key == a and trigger in triggers_of(b):
                    moved[(n, b, trigger, 0)] = action
                continue
            if key in other and trigger in triggers_of(other[key]):
                slot = (n, other[key], trigger, 0)
        elif n == layer and not copy:                       # a combination follows both of its keys
            first, second = other.get(key, key), other.get(partner, partner)
            if "combo" in triggers_of(first) and "combo" in triggers_of(second):
                slot = combo_slot(n, first, second)
        moved[slot] = action
    setup.extras = moved
    options = dict(setup.options)
    first, second = setup.options.get((layer, a)), setup.options.get((layer, b))
    for key, value in ((b, first), (a, first if copy else second)):
        if copy and key == a:
            continue
        options.pop((layer, key), None)
        if value:
            options[(layer, key)] = value
    setup.options = options


def _record(layer, key, trigger, arg, kind, sub, entries):
    out = bytearray([layer, key, trigger, arg, kind, sub, len(entries)])
    for value, pause in entries:
        out += bytes([pause >> 8, pause & 0xFF, value])
    return bytes(out)


def _entries(action):
    return list(zip(action.entries(), action.delays()))


def records(setup):
    """{identifier: bytes} of everything that goes into the block."""
    found = {}
    for layer, actions in setup.keys.items():
        for index, action in enumerate(actions):
            if action.kind == KIND_KEYS:
                rest = _entries(action)[MAX_ENTRIES:]
                if rest:
                    found[(layer, index + 1, MORE, 0)] = _record(layer, index + 1, MORE, 0, KIND_KEYS, 1, rest)
    for (layer, key, trigger, arg), action in setup.extras.items():
        if action.kind == KIND_NONE:
            continue
        message = encode(key, layer, action)
        entries = _entries(action)[:MAX_ENTRIES]
        number = TRIGGERS[trigger]
        found[(layer, key, number, arg)] = _record(layer, key, number, arg, message[OFF_KIND], message[OFF_SUB],
                                                   entries)
    for (layer, key), (flags, every) in setup.options.items():
        if flags:
            found[(layer, key, OPTIONS, 0)] = bytes([layer, key, OPTIONS, every, 0, flags, 0])
    return found


def pack(setup):
    """The block as bytes (it may be longer than POOL_SIZE: check with free_bytes)."""
    body = b"".join(record for _ident, record in sorted(records(setup).items()))
    hold, double = setup.timing or DEFAULT_TIMING
    length = HEAD + len(body)
    return bytes([0x4D, 1, hold, double, length & 0xFF, length >> 8, sum(body) & 0xFF, 0]) + body


def used_bytes(setup):
    return HEAD + sum(len(r) for r in records(setup).values())


def free_bytes(setup):
    return POOL_SIZE - used_bytes(setup)


def parse(blob):
    """(timing, [(layer, key, trigger, arg, kind, sub, raw entries)]) of a block. Raises ValueError."""
    blob = bytes(blob)
    if len(blob) < HEAD or blob[0] != 0x4D or blob[1] != 1:
        raise ValueError("not an extra memory block")
    length = blob[4] | blob[5] << 8
    if not HEAD <= length <= len(blob) or sum(blob[HEAD:length]) & 0xFF != blob[6]:
        raise ValueError("damaged extra memory block")
    found, i = [], HEAD
    while i < length:
        if i + 7 > length or i + 7 + 3 * blob[i + 6] > length:
            raise ValueError("damaged extra memory block")
        layer, key, trigger, arg, kind, sub, count = blob[i:i + 7]
        if not 1 <= layer <= MAX_LAYERS or not 1 <= key <= BUTTON_KEY:
            raise ValueError("damaged extra memory block")
        found.append((layer, key, trigger, arg, kind, sub, blob[i + 7:i + 7 + 3 * count]))
        i += 7 + 3 * count
    return (blob[2], blob[3]), found


def _action(key, layer, kind, sub, entries):
    """Entries of any length -> Action, with the same rules as for a key record."""
    chunks = [entries[i:i + 3 * MAX_ENTRIES] for i in range(0, len(entries), 3 * MAX_ENTRIES)] or [b""]

    def message(part):
        count = 4 if kind == KIND_MOUSE else len(part) // 3
        data = bytearray([REPORT_ID, CMD_BIND, key, layer, kind, sub, count]) + part[:3 * MAX_ENTRIES]
        return bytes(data.ljust(MSG_LEN + 1, b"\0"))
    if kind != KIND_KEYS or len(chunks) == 1:
        return decode(message(chunks[0]))
    values = [(entries[i] << 8 | entries[i + 1], entries[i + 2]) for i in range(0, len(entries), 3)]
    return Action(KIND_KEYS, chords=chords_from(values))


def chords_from(values):
    """[(pause, entry value)] -> chords."""
    from vbmacropad.core.actions import Chord
    from vbmacropad.core.keys import MODIFIER_NAME, MODIFIER_ORDER
    chords, mods, pause = [], [], 0
    for wait, value in values:
        pause += wait
        if value in MODIFIER_NAME:
            mods.append(MODIFIER_NAME[value])
        else:
            chords.append(Chord(sorted(mods, key=MODIFIER_ORDER.index), value, pause))
            mods, pause = [], 0
    if mods:
        chords.append(Chord(sorted(mods, key=MODIFIER_ORDER.index), 0, pause))
    return [ch for ch in chords if ch.mods or ch.usage]


def unpack(blob, setup, raw):
    """Fill extras, options and timing of `setup` from the block and join long sequences with their keys.
    `raw` are the key records as read from the device: {layer: [message]}."""
    setup.timing, entries = parse(blob)
    setup.extras, setup.options = {}, {}
    names = {number: name for name, number in TRIGGERS.items()}
    for layer, key, trigger, arg, kind, sub, data in entries:
        if trigger in names:
            setup.extras[(layer, key, names[trigger], arg)] = _action(key, layer, kind, sub, data)
        elif trigger == OPTIONS:
            setup.options[(layer, key)] = (sub, arg)
        elif trigger == MORE and layer in setup.keys and key <= N_KEYS:
            first = bytes(raw[layer][key - 1])
            head = first[OFF_ENTRIES:OFF_ENTRIES + 3 * min(first[OFF_COUNT], MAX_ENTRIES)]
            if first[OFF_KIND] == KIND_KEYS:
                setup.keys[layer][key - 1] = _action(key, layer, KIND_KEYS, 1, head + data)
