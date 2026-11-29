"""The configuration of all layers."""


from vbmacropad.core.constants import BASE_LAYERS, KIND_KEYS, MAX_LAYERS, N_KEYS
from vbmacropad.core.keys import KEYS
from vbmacropad.core.actions import Action, Chord, parse_action
from vbmacropad.core.protocol import encode


LAYERS = (1, 2, 3)                             # layers of the connected macropad, see set_layer_count()

# ---------------------------------------------------------------- configuration (all layers)
def set_layer_count(n):
    global LAYERS
    LAYERS = tuple(range(1, max(BASE_LAYERS, min(int(n), MAX_LAYERS)) + 1))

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
                  a.buttons, a.dx, a.dy, a.wheel, a.raw, a.layer_op, a.layer)

def config_to_json(cfg):
    return {str(layer): {str(k + 1): a.to_text() for k, a in enumerate(acts)} for layer, acts in cfg.items()}

def config_from_json(d):
    cfg = empty_config()
    for layer, keys in d.items():
        for k, text in keys.items():
            cfg.setdefault(int(layer), [Action() for _ in range(N_KEYS)])[int(k) - 1] = parse_action(text)
    return cfg

def diff(old_cfg, new_cfg):
    """{(layer, key_id): Action} of all keys that differ."""
    out = {}
    for layer in sorted(set(old_cfg) & set(new_cfg)):     # a layer missing on one side stays as it is
        for k in range(N_KEYS):
            a, b = old_cfg[layer][k], new_cfg[layer][k]
            if encode(k + 1, layer, a) != encode(k + 1, layer, b) \
                    or a.entries() != b.entries() or a.delays() != b.delays():      # long sequences
                out[(layer, k + 1)] = b
    return out
