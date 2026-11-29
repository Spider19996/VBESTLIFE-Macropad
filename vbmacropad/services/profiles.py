"""Named profiles: complete setups (all layers, keys and lighting) that can be loaded again (no Qt).

Every profile is one file in ~/.local/share/vbestlife-macropad/profiles/, in the same format as a
backup, so it also carries the audio and start functions behind its keys.
"""
import json, os, re

from vbmacropad.core.setup import Setup
from vbmacropad import core as c
from vbmacropad.desktop import kde
from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.services import backups as bk
from vbmacropad.storage import folders


def folder():
    d = os.path.join(folders.data_dir(), "profiles")
    os.makedirs(d, exist_ok=True)
    return d


def clean_name(name):
    """A profile name that is also safe as a file name. Raises ValueError."""
    name = " ".join(str(name).split())[:40]
    if not name or name.startswith(".") or re.search(r"[/\\\x00]", name):
        raise ValueError(T("Bitte einen Namen ohne Schrägstriche eingeben."))
    return name


def path(name):
    return os.path.join(folder(), clean_name(name) + ".json")


def names():
    try:
        return sorted((n[:-5] for n in os.listdir(folder()) if n.endswith(".json") and not n.startswith(".")),
                      key=str.lower)
    except OSError:
        return []


def exists(name):
    return os.path.exists(path(name))


def save(name, setup):
    """A profile holds keys, layer button, lighting and layer names. Settings of the device (brightness,
    pause time, ...) and the enabled layers are not part of it."""
    part = setup.copy()
    part.settings, part.mask = {}, 0
    bk.save_backup(path(name), bk.backup_data(bk.raw_of(part.keys), setup=part))


def load(name, base, in_use=()):
    """`base` with the profile loaded into it. Raises ValueError."""
    file = path(name)
    result = bk.load_into(file, base)
    result.settings, result.mask = dict(base.settings), base.mask
    kde.adopt_functions(bk.load_backup_functions(file), result.actions(), in_use)
    return result


def peek(name):
    """Key assignment as stored, without changing anything; None for a broken file."""
    try:
        return bk.load_backup(path(name))
    except ValueError:
        return None


def all_actions():
    """Key actions of all profiles: their KDE functions have to stay set up."""
    return [a for n in names() for cfg in [peek(n)] if cfg for acts in cfg.values() for a in acts] \
        + [a for n in names() for a in _button_of(n) + _extras_of(n)]


def _extras_of(name):
    try:
        with open(path(name), encoding="utf-8") as f:
            return [c.parse_action(row[4]) for row in (json.load(f).get("setup") or {}).get("extras") or []]
    except (OSError, ValueError, TypeError, IndexError, AttributeError):
        return []


def _button_of(name):
    try:
        with open(path(name), encoding="utf-8") as f:
            return [c.parse_action(t) for t in ((json.load(f).get("setup") or {}).get("button") or {}).values()]
    except (OSError, ValueError, AttributeError):
        return []


def delete(name):
    os.remove(path(name))


def rename(old, new):
    new = clean_name(new)
    if new != old and exists(new):
        raise ValueError(T("Ein Profil mit diesem Namen gibt es schon."))
    os.replace(path(old), path(new))
    return new


def remap(mapping):
    """KDE functions got new key combinations: adjust all stored profiles."""
    for name in names():
        file = path(name)
        try:
            with open(file, encoding="utf-8") as f:
                data = json.load(f)
            cfg = bk.load_backup(file)
            names_part = (data.get("setup") or {}).get("names") or {}
            part = data.get("setup") or {}
            whole = Setup(keys=cfg, lights=bk.load_backup_lights(file),
                          extras={(n, k, t, p): c.parse_action(text) for n, k, t, p, text in part.get("extras", [])},
                          options={(n, k): (flags, every) for n, k, flags, every in part.get("options", [])},
                          timing=tuple(part["timing"]) if part.get("timing") else None, button={int(k): c.parse_action(t) for k, t in
                                  ((data.get("setup") or {}).get("button") or {}).items()},
                          names={int(k): v for k, v in names_part.items()})
        except (OSError, ValueError):
            log.warning("Profil nicht lesbar: %s", name)
            continue
        functions = data.get("functions") or {}
        if not set(functions) & set(mapping):
            continue
        kde.remap(whole.actions(), mapping)
        save(name, whole)
