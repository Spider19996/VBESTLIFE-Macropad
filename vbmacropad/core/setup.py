"""One complete configuration (Setup) and the one being edited (Document).

Everything the window can change is part of a Setup. Changes stay in `Document.edit` until they are written,
so "unwritten changes", "apply", "discard" and undo work the same way for every kind of change.
"""
import time
from dataclasses import dataclass, field

from vbmacropad.core import config, extras
from vbmacropad.core.actions import Action
from vbmacropad.core.constants import POOL_SIZE, ANIM_NUMBERS, FX_BASE, FX_FIELDS, LIGHT_MODES, LIGHT_NUMBERS, N_KEYS, N_LEDS
from vbmacropad.core.constants import MAX_LAYERS, SETTING_IDLE_SECONDS, SETTING_KNOBS, SETTING_LAYER_RGB

# every setting the custom firmware stores on the macropad (numbers of the setting command)
DEVICE_SETTINGS = tuple(sorted({SETTING_IDLE_SECONDS, SETTING_KNOBS, *LIGHT_NUMBERS.values(), *ANIM_NUMBERS.values(),
                                *range(SETTING_LAYER_RGB, SETTING_LAYER_RGB + 3 * MAX_LAYERS)}))
EFFECT_SETTINGS = tuple(FX_BASE + mode * 8 + nr for mode in LIGHT_MODES for nr in sorted(FX_FIELDS.values()))


def default_lights():
    return {layer: (1, [(255, 255, 255)] * N_LEDS) for layer in config.LAYERS}


@dataclass
class Setup:
    keys: dict = field(default_factory=config.empty_config)     # {layer: [Action] * N_KEYS}
    lights: dict = field(default_factory=default_lights)        # {layer: (mode, [16 colours])}
    button: dict = field(default_factory=dict)                  # {layer: Action}; {} = cannot be changed
    settings: dict = field(default_factory=dict)                # {number: value} stored on the macropad
    mask: int = 0                                               # enabled layers, bit 0 = layer 1; 0 = unknown
    names: dict = field(default_factory=dict)                   # {layer: name}, kept on the PC
    extras: dict = field(default_factory=dict)    # {(layer, key, trigger, partner or 0): Action}
    options: dict = field(default_factory=dict)   # {(layer, key): (flags, repeat pause in 10 ms)}
    timing: tuple = None                          # (hold, double click) in 10 ms; None = no extra memory

    def copy(self):
        return Setup({n: [config.copy_action(a) for a in acts] for n, acts in self.keys.items()},
                     {n: (mode, [tuple(x) for x in colors]) for n, (mode, colors) in self.lights.items()},
                     {n: config.copy_action(a) for n, a in self.button.items()},
                     dict(self.settings), self.mask, dict(self.names),
                     {slot: config.copy_action(a) for slot, a in self.extras.items()}, dict(self.options),
                     self.timing)

    def actions(self):
        """All assigned actions, the layer button included."""
        return [a for acts in self.keys.values() for a in acts] + list(self.button.values()) \
            + list(self.extras.values())


@dataclass
class Changes:
    """What differs between two setups: exactly this has to be written."""
    keys: dict = field(default_factory=dict)                    # {(layer, key): Action}
    lights: dict = field(default_factory=dict)
    button: dict = field(default_factory=dict)
    settings: dict = field(default_factory=dict)
    mask: int = 0                                               # 0 = unchanged
    names: dict = None                                          # all names, or None = unchanged
    pool: bytes = None                                          # the whole extra memory, or None
    extra_items: int = 0                                        # how many extra functions differ

    def count(self):
        return (len(self.keys) + len(self.lights) + len(self.button) + len(self.settings) + bool(self.mask)
                + (self.names is not None) + self.extra_items)

    def __bool__(self):
        return self.count() > 0 or self.pool is not None

    def for_device(self):
        return bool(self.keys or self.lights or self.button or self.settings or self.mask or self.pool)


def _differing(old, new):
    return sum(old.get(k) != new.get(k) for k in set(old) | set(new))


def changes_between(old, new):
    pool, items = None, 0
    if old.timing and new.timing:                       # both have the extra memory
        pool = extras.pack(new) if extras.pack(new) != extras.pack(old) else None
        items = _differing(old.extras, new.extras) + _differing(old.options, new.options) \
            + (old.timing != new.timing)
    return Changes(
        config.diff(old.keys, new.keys),
        {n: v for n, v in new.lights.items() if n in old.lights and v != old.lights[n]},
        {n: a for n, a in new.button.items() if n in old.button and a != old.button[n]},
        {n: v for n, v in new.settings.items() if n in old.settings and v != old.settings[n]},
        new.mask if old.mask and new.mask and new.mask != old.mask else 0,
        dict(new.names) if new.names != old.names else None, pool, items)


class Document:
    UNDO_LIMIT = 200
    MERGE_SECONDS = 1.5                      # quick changes of the same thing count as one step

    def __init__(self, setup=None, clock=time.monotonic):
        self._clock = clock
        self.load(setup or Setup())

    def load(self, setup):
        """A setup was read from or written to the macropad: nothing is unwritten, no history."""
        self.stored, self.edit = setup, setup.copy()
        self.forget_history()

    def forget_history(self):
        self.undo_stack, self.redo_stack = [], []
        self._last, self._last_what, self._last_time = self.edit.copy(), None, 0.0

    def changes(self):
        return changes_between(self.stored, self.edit)

    def dirty(self):
        return bool(self.changes())

    def discard(self):
        self.edit = self.stored.copy()

    def refuse_overflow(self):
        """Take back the last change if it no longer fits into the extra memory (and did not shrink it).
        Returns the bytes it would have needed, or 0 if everything fits."""
        if self.edit.timing is None:
            return 0
        needed = extras.used_bytes(self.edit)
        if needed <= POOL_SIZE or needed <= extras.used_bytes(self._last):
            return 0
        self.edit = self._last.copy()
        return needed

    def track(self):
        """Call after changes: remembers the state before them for undo."""
        if self.edit == self._last:
            return
        step = changes_between(self._last, self.edit)
        what = (tuple(step.keys), tuple(step.lights), tuple(step.button), tuple(step.settings), bool(step.mask),
                step.names is not None, step.extra_items)
        now = self._clock()
        merge = (what == self._last_what and sum(len(x) for x in what[:4]) == 1 and self.undo_stack
                 and now - self._last_time < self.MERGE_SECONDS)
        if not merge:
            self.undo_stack.append(self._last)
            del self.undo_stack[:-self.UNDO_LIMIT]
        self.redo_stack = []
        self._last, self._last_what, self._last_time = self.edit.copy(), what, now

    def _step(self, source, target):
        if not source:
            return False
        target.append(self.edit.copy())
        self.edit = source.pop()
        self._last, self._last_what = self.edit.copy(), None
        return True

    def undo(self):
        return self._step(self.undo_stack, self.redo_stack)

    def redo(self):
        return self._step(self.redo_stack, self.undo_stack)


__all__ = ["Action", "Changes", "DEVICE_SETTINGS", "Document", "EFFECT_SETTINGS", "N_KEYS", "Setup",
           "changes_between", "default_lights"]
