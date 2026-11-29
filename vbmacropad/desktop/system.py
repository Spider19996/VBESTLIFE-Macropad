"""What this program (and its installer) has changed on the computer (no Qt).

The list is checked live, so it shows what is really there right now.
"""
import base64, os, re

from vbmacropad import i18n
from vbmacropad.desktop import kde
from vbmacropad import log as macropad_log
from vbmacropad.i18n import T
from vbmacropad.storage import folders

APP_ID = "vbestlife-macropad"
UDEV_RULE = "/etc/udev/rules.d/70-vbestlife-macropad.rules"


def _home(variable, fallback):
    return os.environ.get(variable) or os.path.expanduser(fallback)


def paths():
    config, data = _home("XDG_CONFIG_HOME", "~/.config"), _home("XDG_DATA_HOME", "~/.local/share")
    return {"udev": UDEV_RULE,
            "menu": os.path.join(data, "applications", APP_ID + ".desktop"),
            "icon": os.path.join(data, "icons/hicolor/scalable/apps", APP_ID + ".svg"),
            "autostart": os.path.join(config, "autostart", APP_ID + ".desktop"),
            "kde_file": os.path.join(kde.APPS, kde.COMPONENT),
            "kde_shortcuts": os.path.join(config, "kglobalshortcutsrc")}


def readable(command):
    """The target of a start command is stored encoded in the KDE entry: show it in plain text."""
    m = re.search(r" start (\w+) ([A-Za-z0-9_-]+)$", command)
    if not m:
        return command
    try:
        value = base64.urlsafe_b64decode(m.group(2) + "=" * (-len(m.group(2)) % 4)).decode()
    except ValueError:
        return command
    if m.group(1) == "multi":
        value = "; ".join(kde.details({"op": "multi", "value": value}))
    return f"{command[:m.start()]} start {m.group(1)} → {value}"


def kde_shortcuts(shortcut_file, entry_file):
    """[(shortcut, name, command)] that KDE has stored for our entry."""
    try:
        with open(shortcut_file, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    block = re.search(r"^\[services\]\[%s\]\n((?:[^\[\n].*\n?)*)" % re.escape(kde.COMPONENT), text, re.M)
    if not block:
        return []
    try:
        with open(entry_file, encoding="utf-8", errors="replace") as f:
            entry = f.read()
    except OSError:
        entry = ""
    actions = {m[0]: (m[1], m[2]) for m in
               re.findall(r"^\[Desktop Action ([\w-]+)\]\nName=(.*)\nExec=(.*)$", entry, re.M)}
    out = []
    for line in block.group(1).splitlines():
        action, _, keys = line.partition("=")
        if keys and keys != "none":
            name, command = actions.get(action, (action, ""))
            out.append((keys.split("\\t")[0].split(",")[0], name, readable(command)))
    return out


def changes():
    """[{"title", "path", "present", "by", "removed", "details": [str]}]"""
    p = paths()
    by_installer, by_program = T("Installer (install.sh)"), T("Programm")
    uninstall, stays = T("wird durch ./install.sh --uninstall entfernt"), T("bleibt erhalten, kann gelöscht werden")

    def item(title, path, by, removed, details=()):
        return {"title": title, "path": path, "present": os.path.exists(path), "by": by, "removed": removed,
                "details": list(details)}

    shortcuts = kde_shortcuts(p["kde_shortcuts"], p["kde_file"])
    out = [item(T("Zugriffsrecht für das Makropad (udev-Regel, mit Administratorrechten)"), p["udev"],
                by_installer, uninstall),
           item(T("Eintrag im Anwendungsmenü"), p["menu"], by_installer, uninstall),
           item(T("Programmsymbol"), p["icon"], by_installer, uninstall),
           item(T("Autostart (nur wenn eingeschaltet)"), p["autostart"], by_program, uninstall),
           item(T("KDE-Eintrag „Makropad“"), p["kde_file"], by_program, uninstall),
           {"title": T("KDE-Kurzbefehle (nur der Abschnitt dieses Programms)"), "path": p["kde_shortcuts"],
            "present": bool(shortcuts), "by": by_program, "removed": uninstall,
            "details": [f"{keys}  →  {name}" + (f"   [{command}]" if command else "")
                        for keys, name, command in shortcuts]},
           item(T("Einstellungen, Tastenkombinationen, Sperren"), i18n.CONF_DIR, by_program, stays),
           item(T("Hintergrunddienst für Home-Assistant-Tasten (nur solange welche belegt sind)"),
                os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                             "systemd/user/vbestlife-macropad-ha.service"), by_program, uninstall),
           item(T("MQTT-Zugang für Home Assistant (mit Passwort, nur für dich lesbar)"),
                os.path.join(i18n.CONF_DIR, "mqtt.json"), by_program, stays),
           item(T("Sicherungen, Profile und Bibliothek"), folders.data_dir(), by_program, stays),
           item(T("Log und Absturzbericht"), macropad_log.STATE_DIR, by_program, stays)]
    return out


def as_text(items):
    lines = []
    for i in items:
        lines.append(f"{'[x]' if i['present'] else '[ ]'} {i['title']}\n    {i['path']}\n    {i['by']}; {i['removed']}")
        lines += [f"      {d}" for d in i["details"]]
    lines.append(T("Außerdem: Tasten und Beleuchtung werden im Speicher des Makropads selbst geändert (nur mit „Anwenden“)."))
    return "\n".join(lines)
