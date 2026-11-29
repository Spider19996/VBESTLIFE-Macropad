"""Backup files."""
import datetime, json, os

from vbmacropad.desktop import kde
from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.storage import folders
from vbmacropad.core import extras
from vbmacropad.core.constants import MAX_ENTRIES, MAX_LAYERS, MSG_LEN, N_KEYS, REPORT_ID
from vbmacropad.core.actions import Action, parse_action
from vbmacropad.core.protocol import decode, encode, encode_light, lights_from_json, lights_to_json


# ---------------------------------------------------------------- backups
BACKUP_FORMAT, BACKUP_VERSION = "vbestlife-macropad-backup", 1

KEEP_BACKUPS = int(os.environ.get("MACROPAD_KEEP_BACKUPS", 10))   # plus the standard backup

KEEP_MIN, KEEP_MAX = 3, 100

def backup_data(raw, firmware=None, layout=None, lights=None, setup=None):
    """raw: {layer: [65-byte answers]} -> JSON-able dict (raw bytes plus readable text)."""
    lights = lights or (setup.lights if setup else None)
    extra = {"lights": lights_to_json(lights)} if lights else {}
    if setup:
        extra["setup"] = {"button": {str(n): a.to_text() for n, a in setup.button.items()},
                          "settings": {str(n): v for n, v in setup.settings.items()},
                          "mask": setup.mask, "names": {str(n): v for n, v in setup.names.items()},
                          # key records hold 18 entries; longer sequences are repeated here in full
                          "long": {f"{n}-{k + 1}": a.to_text() for n, acts in setup.keys.items()
                                   for k, a in enumerate(acts) if len(a.entries()) > MAX_ENTRIES}}
        if setup.timing:
            extra["setup"].update({
                "timing": list(setup.timing),
                "extras": [[*slot, a.to_text()] for slot, a in sorted(setup.extras.items())],
                "options": [[*slot, *value] for slot, value in sorted(setup.options.items())]})
    functions = kde.export_functions([decode(r) for answers in raw.values() for r in answers]
                                     + (list(setup.button.values()) + list(setup.extras.values())
                                        if setup else []))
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
        cfg = {}                                    # only the layers the file really contains
        for layer, keys in d["layers"].items():
            if not 1 <= int(layer) <= MAX_LAYERS:
                raise ValueError
            cfg[int(layer)] = [Action() for _ in range(N_KEYS)]
            for k, entry in keys.items():
                raw = bytes([REPORT_ID]) + bytes.fromhex(entry["raw"])
                cfg[int(layer)][int(k) - 1] = decode(raw)
        for slot, text in ((d.get("setup") or {}).get("long") or {}).items():
            layer, key = (int(x) for x in slot.split("-"))
            if layer in cfg and 1 <= key <= N_KEYS:
                cfg[layer][key - 1] = parse_action(text)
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

def raw_of(keys):
    """{layer: [bind messages]} of {layer: [Action]}, for setups that were not read as raw records."""
    return {layer: [encode(k + 1, layer, a) for k, a in enumerate(acts)] for layer, acts in keys.items()}


def load_into(path, base):
    """A copy of the setup `base` with everything the backup file contains. Parts and layers the file does
    not have (older files) stay as they are. Raises ValueError."""
    result = base.copy()
    keys, lights = load_backup(path), load_backup_lights(path)
    result.keys.update({n: acts for n, acts in keys.items() if n in result.keys})
    result.lights.update({n: v for n, v in lights.items() if n in result.lights})
    try:
        with open(path, encoding="utf-8") as f:
            part = json.load(f).get("setup") or {}
        for n, text in (part.get("button") or {}).items():
            if int(n) in result.button:
                result.button[int(n)] = parse_action(text)
        for n, value in (part.get("settings") or {}).items():
            if int(n) in result.settings and 0 <= int(value) <= 255:
                result.settings[int(n)] = int(value)
        if result.mask and 0 < int(part.get("mask") or 0) < 1 << MAX_LAYERS:
            result.mask = int(part["mask"])
        if result.timing and "timing" in part:          # only if this macropad has the extra memory
            hold, double = (int(x) for x in part["timing"])
            if 0 < hold <= 255 and 0 < double <= 255:
                result.timing = (hold, double)
            result.extras = {(int(n), int(k), str(t), int(p)): parse_action(text)
                             for n, k, t, p, text in part.get("extras", []) if t in extras.TRIGGERS}
            result.options = {(int(n), int(k)): (int(flags), int(every))
                              for n, k, flags, every in part.get("options", [])}
        if "names" in part:
            result.names = {int(n): str(v)[:24] for n, v in part["names"].items()}
    except (OSError, ValueError, TypeError, AttributeError):
        raise ValueError(T("Keine gültige Sicherungsdatei.")) from None
    return result


def standard_backup():
    """File name of the standard backup (state before the first write), or None."""
    names = sorted(n for n in os.listdir(folders.backup_dir()) if n.startswith("original-") and n.endswith(".json"))
    return names[0] if names else None

def prune_backups(keep=None):
    """Delete the oldest automatic backups. The very first one ("original-...") and manual files stay."""
    keep = max(1, keep or KEEP_BACKUPS)
    d = folders.backup_dir()
    autos = sorted((n for n in os.listdir(d) if n.startswith("auto-") and n.endswith(".json")),
                   key=lambda n: (os.path.getmtime(os.path.join(d, n)), n))
    for n in autos[:-keep]:
        try:
            os.remove(os.path.join(d, n))
        except OSError:
            pass

def auto_backup(raw, firmware=None, layout=None, lights=None, setup=None):
    """Save the state before a write. The very first backup is never deleted."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    d = folders.backup_dir()
    first = not any(n.startswith("original") for n in os.listdir(d))
    prefix = "original-" if first else "auto-"
    path, n = os.path.join(d, prefix + stamp + ".json"), 1
    while os.path.exists(path):                                    # never overwrite a backup
        n += 1
        path = os.path.join(d, f"{prefix}{stamp}-{n}.json")
    save_backup(path, backup_data(raw, firmware, layout, lights, setup))
    prune_backups()
    log.info("Sicherung: %s", path)
    return path
