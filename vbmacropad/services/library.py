"""Macro library: named actions that can be reused on any key (no Qt dependency).

File: ~/.local/share/vbestlife-macropad/library.json
Format: {"format": "vbestlife-macropad-library", "version": 1,
         "macros": [{"name": "...", "action": "<text form, see core.actions.parse_action>"}]}
The same format is used for import and export.
"""
import json, os

from vbmacropad import core as c
from vbmacropad.i18n import T
from vbmacropad.storage import folders

FORMAT, VERSION = "vbestlife-macropad-library", 1


def path():
    return os.path.join(folders.data_dir(), "library.json")


def _read(file):
    """Read a library file -> [(name, Action)]. Raises ValueError for invalid files."""
    try:
        with open(file, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("format") != FORMAT:
            raise ValueError
        out = []
        for m in d["macros"]:
            action = c.parse_action(m["action"])
            if m.get("function"):                       # an audio or launch function travels along
                from vbmacropad.desktop import kde as macropad_kde
                macropad_kde.adopt_functions(m["function"], [action])
            out.append((str(m["name"]), action))
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
        raise ValueError(T("Keine gültige Bibliotheksdatei.")) from None


def _write(file, macros):
    os.makedirs(os.path.dirname(file) or ".", exist_ok=True)
    tmp = file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        from vbmacropad.desktop import kde as macropad_kde
        entries = []
        for n, a in macros:
            entry = {"name": n, "action": a.to_text()}
            function = macropad_kde.export_functions([a])
            if function:
                entry["function"] = function
            entries.append(entry)
        json.dump({"format": FORMAT, "version": VERSION, "macros": entries},
                  f, indent=1, ensure_ascii=False)
    os.replace(tmp, file)


def load():
    """The user's library. A missing file is an empty library."""
    if not os.path.exists(path()):
        return []
    return _read(path())


def save(macros):
    _write(path(), macros)


def unique_name(macros, name):
    """'Name', 'Name (2)', ... so that names stay unique."""
    names = {n for n, _ in macros}
    if name not in names:
        return name
    i = 2
    while f"{name} ({i})" in names:
        i += 1
    return f"{name} ({i})"


def add(macros, name, action):
    """Add or replace an entry with this name. Returns the new list."""
    out = [(n, a) for n, a in macros if n != name]
    out.append((name, c.copy_action(action)))
    return sorted(out, key=lambda m: m[0].lower())


def export(file, macros):
    _write(file, macros)


def import_file(macros, file):
    """Merge the entries of a file into the library (renaming duplicates). Returns (list, count)."""
    new = _read(file)
    out = list(macros)
    for name, a in new:
        out.append((unique_name(out, name), a))
    return sorted(out, key=lambda m: m[0].lower()), len(new)
