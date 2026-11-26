"""Named profiles: complete setups (all layers, keys and lighting) that can be loaded again (no Qt).

Every profile is one file in ~/.local/share/vbestlife-macropad/profiles/, in the same format as a
backup, so it also carries the audio and start functions behind its keys.
"""
import json, os, re

import macropad_core as c
import macropad_kde as kde
from macropad_i18n import T
from macropad_log import log


def folder():
    d = os.path.join(c.data_dir(), "profiles")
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


def save(name, cfg, lights):
    raw = {layer: [c.encode(k + 1, layer, a) for k, a in enumerate(acts)] for layer, acts in cfg.items()}
    c.save_backup(path(name), c.backup_data(raw, lights=lights))


def load(name, in_use=()):
    """(key assignment, lighting) of a profile. Raises ValueError."""
    file = path(name)
    cfg, lights = c.load_backup(file), c.load_backup_lights(file)
    kde.adopt_functions(c.load_backup_functions(file), [a for acts in cfg.values() for a in acts], in_use)
    return cfg, lights


def peek(name):
    """Key assignment as stored, without changing anything; None for a broken file."""
    try:
        return c.load_backup(path(name))
    except ValueError:
        return None


def all_actions():
    """Key actions of all profiles: their KDE functions have to stay set up."""
    return [a for n in names() for cfg in [peek(n)] if cfg for acts in cfg.values() for a in acts]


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
            cfg, lights = c.load_backup(file), c.load_backup_lights(file)
        except (OSError, ValueError):
            log.warning("Profil nicht lesbar: %s", name)
            continue
        functions = data.get("functions") or {}
        if not set(functions) & set(mapping):
            continue
        kde.remap([a for acts in cfg.values() for a in acts], mapping)
        save(name, cfg, lights)
