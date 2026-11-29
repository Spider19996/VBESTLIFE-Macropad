"""Names for the layers, e.g. "Games". They are kept on the PC, the macropad only knows numbers."""
import json
import os

from vbmacropad import i18n
from vbmacropad.core import actions
from vbmacropad.i18n import T
from vbmacropad.log import log

MAX_LENGTH = 24


def file():
    return os.path.join(i18n.CONF_DIR, "layer-names.json")


def load():
    """{layer number: name}. Missing or broken file -> no names."""
    try:
        with open(file(), encoding="utf-8") as f:
            found = json.load(f)
        return {int(k): str(v)[:MAX_LENGTH] for k, v in found.items() if str(v).strip()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


# The window puts the names being edited here, so that lists show them before they are saved.
shown = None


def name(layer):
    return (load() if shown is None else shown).get(layer, "")


def save(names):
    """Replace all names."""
    names = {k: v for k, v in sorted(names.items()) if v}
    try:
        os.makedirs(i18n.CONF_DIR, exist_ok=True)
        with open(file(), "w", encoding="utf-8") as f:
            json.dump(names, f, indent=1, ensure_ascii=False)
    except OSError as e:
        log.warning("Ebenennamen nicht gespeichert: %s", e)


def clean(text):
    return " ".join(str(text).split())[:MAX_LENGTH]


def set_name(layer, text):
    names = load()
    names[layer] = clean(text)
    save(names)


def title(layer):
    """For lists: "2: Games", or "Layer 2" without a name."""
    own = name(layer)
    return f"{layer}: {own}" if own else T("Ebene {n}").format(n=layer)


def announcement(layer):
    """For notifications: "Games (layer 2)", or "Layer 2" without a name. Uses the saved names."""
    own = load().get(layer, "")
    plain = T("Ebene {n}").format(n=layer)
    return f"{own} ({plain})" if own else plain


actions.NAMES["layer"] = name
