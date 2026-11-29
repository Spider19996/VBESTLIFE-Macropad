"""The start scripts moved from tools/ to bin/: correct the entries that were created before."""
import os
import subprocess

from vbmacropad import paths
from vbmacropad.log import log

NAMES = ("macropad_gui.py", "macropad_kde.py", "macropad_listen.py", "macropad.py")


def entry_files():
    """Everything this program has created that names one of its scripts."""
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return [os.path.join(data, "applications", "vbestlife-macropad.desktop"),
            os.path.join(data, "applications", "vbestlife-macropad-audio.desktop"),
            os.path.join(config, "autostart", "vbestlife-macropad.desktop"),
            os.path.join(config, "systemd", "user", "vbestlife-macropad-ha.service")]


def old_paths(files=None):
    """Rewrite old script paths of THIS installation; returns the files that were changed."""
    changed = []
    for file in files or entry_files():
        try:
            with open(file, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            continue
        new = text
        for name in NAMES:
            new = new.replace(os.path.join(paths.ROOT, "tools", name), os.path.join(paths.BIN, name))
        if new == text:
            continue
        with open(file, "w", encoding="utf-8") as f:
            f.write(new)
        changed.append(file)
        log.info("Pfad angepasst: %s", file)
    return changed


def run():
    changed = old_paths()
    commands = []
    if any(f.endswith("-audio.desktop") for f in changed):
        # KDE keeps the old commands in memory until the entry is registered anew: a rebuilt cache is not enough
        from vbmacropad.desktop import kde
        try:
            kde.install(kde.load())
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("KDE: %s", e)
            commands.append(["kbuildsycoca6"])
    if any(f.endswith(".service") for f in changed):
        commands.append(["systemctl", "--user", "daemon-reload"])
    if any(f.endswith("autostart/vbestlife-macropad.desktop") for f in changed):
        commands.append(["systemctl", "--user", "daemon-reload"])
    for command in commands:
        try:
            subprocess.run(command, capture_output=True, timeout=15)
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("%s: %s", command[0], e)
