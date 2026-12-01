"""State of the custom firmware on this PC: backups, the built image and the commands of the firmware scripts."""
import glob
import os
import shutil
import subprocess
import sys

from vbmacropad import paths
from vbmacropad.services import fwtools

FOLDER = os.path.join(paths.ROOT, "firmware")
BACKUPS = os.path.join(FOLDER, "backups")
BUILD = os.path.join(FOLDER, "build")
IMAGE = os.path.join(BUILD, "macropad.bin")
_checked = {}                               # (path, size, time) -> usable?


def tools_ready():
    return all(ready for _name, _link, ready in fwtools.status())


def _key(path):
    info = os.stat(path)
    return (path, info.st_size, info.st_mtime_ns)


def known(path):
    """True/False if this file was already checked, None if not (no subprocess, safe in the window thread)."""
    try:
        return _checked.get(_key(path))
    except OSError:
        return False


def usable_backup(path):
    """Is this a complete dump of the manufacturer's firmware? The content counts, not the name. Starts a
    subprocess the first time (seconds): not for the window thread, see scan()."""
    try:
        key = _key(path)
    except OSError:
        return False
    if key not in _checked:
        try:
            done = subprocess.run([sys.executable, "-B",
                                   os.path.join(FOLDER, "tools", "check_backup.py"), path],
                                  capture_output=True, timeout=90)
        except (OSError, subprocess.SubprocessError):
            return False                    # when in doubt: locked (and checked again next time)
        _checked[key] = done.returncode == 0
    return _checked[key]


def pending(folder=None):
    """Dumps that were not checked yet."""
    return [p for p in glob.glob(os.path.join(folder or BACKUPS, "*.bin")) if known(p) is None]


def scan(folder=None):
    """Check every dump not checked yet (for a worker thread); returns how many."""
    todo = pending(folder)
    for path in todo:
        usable_backup(path)
    return len(todo)


def backup(folder=None, usable=None):
    """The newest usable backup of the manufacturer's firmware, or None. Without `usable` only dumps that scan() has
    already checked count, so this never waits."""
    usable = usable or (lambda path: known(path) is True)
    found = glob.glob(os.path.join(folder or BACKUPS, "*.bin"))
    return next((p for p in sorted(found, key=os.path.getmtime, reverse=True) if usable(p)), None)


def import_backup(path, folder=None, usable=usable_backup):
    """Copy a backup made earlier into the backup folder; None if it is not usable. Never overwrites."""
    if not usable(path):
        return None
    folder = folder or BACKUPS
    os.makedirs(folder, exist_ok=True)
    stem = os.path.splitext(os.path.basename(path))[0]
    target, number = os.path.join(folder, stem + ".bin"), 1
    while os.path.exists(target):
        number += 1
        target = os.path.join(folder, f"{stem}-{number}.bin")
    shutil.copy2(path, target)
    _checked[_key(target)] = True                # the content was checked just now
    return target


def built_image(image=IMAGE):
    """(release, build) of the built image, or None. Read from the .info file that build.py writes next to
    it (not from VERSION, which describes the sources); the checksum ties the two together."""
    try:
        with open(os.path.splitext(image)[0] + ".info", encoding="utf-8") as f:
            info = dict(line.split() for line in f if line.strip())
        if fwtools.file_hash(image) != info["sha256"]:
            return None
        return int(info["release"]), int(info["build"])
    except (OSError, ValueError, KeyError):
        return None


# -- commands as [program, arguments...]
def setup_command(local=None):
    options = {"Toolchain": "--toolchain-file", "Post-build tools": "--postbuild-file"}
    files = [part for name, path in (local or {}).items() for part in (options[name], path)]
    return [sys.executable, "-u", "-B", os.path.join(FOLDER, "get_tools.py"), "--yes", *files]


def build_command(backup_path):
    return [sys.executable, "-u", "-B", os.path.join(FOLDER, "build.py"),
            "--backup", backup_path]


RULE = "/etc/udev/rules.d/70-vbestlife-macropad.rules"


class NoAccess(Exception):
    """The udev rule that lets the user open the macropad's boot loader is not installed."""


def access_ready(rule=RULE):
    """Is the rule for the boot loader installed? Without it only root can flash."""
    try:
        with open(rule, encoding="utf-8") as f:
            return 'SUBSYSTEM=="scsi_generic"' in f.read()
    except OSError:
        return False


def flash_command(mode, image=None, rule=RULE):
    """flash.sh as the user: the rule installed by install.sh lets the logged-in user open the boot loader."""
    if not access_ready(rule):
        raise NoAccess(rule)
    return ["bash", os.path.join(FOLDER, "tools", "flash.sh"), mode, *([image] if image else [])]
