"""Update the program from GitHub: a git clone is pulled, an unpacked ZIP gets the new files copied over it."""
import io
import os
import re
import shutil
import subprocess
import urllib.request
import zipfile

from vbmacropad import paths
from vbmacropad.core.constants import VERSION
from vbmacropad.i18n import T
from vbmacropad.services import ha_service

REPO = "Spider19996/VBESTLIFE-Macropad"
VERSION_FILE = "vbmacropad/core/constants.py"
VERSION_URL = f"https://raw.githubusercontent.com/{REPO}/main/{VERSION_FILE}"
ZIP_URL = f"https://github.com/{REPO}/archive/refs/heads/main.zip"
RULES_FILE = "packaging/70-vbestlife-macropad.rules"


def _download(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as answer:
            return answer.read()
    except OSError as e:
        raise RuntimeError(T("GitHub ist nicht erreichbar: {err}").format(err=e)) from e


def parse_version(source):
    found = re.search(r'^VERSION = "([0-9.]+)"', source, re.M)
    if not found:
        raise RuntimeError(T("Die Versionsnummer auf GitHub ist nicht lesbar."))
    return found.group(1)


def newer(a, b):
    """Is version a newer than version b?"""
    return tuple(map(int, a.split("."))) > tuple(map(int, b.split(".")))


def check():
    """The newer version on GitHub, or None."""
    latest = parse_version(_download(VERSION_URL).decode("utf-8"))
    return latest if newer(latest, VERSION) else None


def _rules(root):
    try:
        with open(os.path.join(root, RULES_FILE), "rb") as f:
            return f.read()
    except OSError:
        return None


def _pull(root):
    if not shutil.which("git"):
        raise RuntimeError(T("Der Ordner ist ein Git-Klon, aber git ist nicht installiert."))
    done = subprocess.run(["git", "-C", root, "pull", "--ff-only", f"https://github.com/{REPO}.git", "main"],
                          capture_output=True, text=True, timeout=120,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if done.returncode:
        raise RuntimeError(T("git konnte nicht aktualisieren (eigene Änderungen im Ordner?):\n{err}").format(
            err=done.stderr.strip()))


def unpack(data, root):
    """Copy the files of GitHub's ZIP over `root`. Files that are not in the ZIP stay (tools, firmware backups)."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {}
        for entry in archive.infolist():
            name = entry.filename.partition("/")[2]        # everything is inside one top folder
            if not name or entry.is_dir():
                continue
            if name.startswith("/") or ".." in name.split("/"):
                raise RuntimeError(T("Das heruntergeladene Archiv ist ungültig."))
            files[name] = entry
        if VERSION_FILE not in files:
            raise RuntimeError(T("Das heruntergeladene Archiv ist ungültig."))
        # read everything first: a broken download must not leave half an update behind
        contents = {name: archive.read(entry) for name, entry in files.items()}
    for name, content in contents.items():
        target = os.path.join(root, name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target + ".new", "wb") as f:
            f.write(content)
        mode = (files[name].external_attr >> 16) & 0o777
        os.chmod(target + ".new", mode or 0o644)
        os.replace(target + ".new", target)


def install(root=paths.ROOT):
    """Fetch the newest version. True if ./install.sh has to run again (the udev rule changed)."""
    rules = _rules(root)
    if os.path.exists(os.path.join(root, ".git")):
        _pull(root)
    else:
        unpack(_download(ZIP_URL), root)
    if ha_service.installed():                             # the background service still runs the old code
        ha_service._systemctl("try-restart", ha_service.UNIT)
    return _rules(root) != rules
