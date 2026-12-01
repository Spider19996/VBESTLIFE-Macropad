#!/usr/bin/env python3
"""The files that run as root when flashing, and their root-owned copy.

Flashing needs root. Running scripts as root straight from this folder would let anything running as your user
change them first. So they are copied once to a place only root can write to (install), and the program starts
only that copy. The copy carries a checksum of the files; if the files here change, the copy is out of date and
has to be installed again.

  sudo python3 privileged.py install      copy to /usr/local/lib/vbestlife-macropad
  python3 privileged.py check             is the copy there and up to date? (exit code 0 = yes)
  sudo python3 privileged.py remove
"""
import hashlib
import os
import shutil
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
FIRMWARE = os.path.dirname(HERE)
DEST = "/usr/local/lib/vbestlife-macropad"
STAMP = ".digest"
LOADER = "vendor/sdk/cpu/bd19/tools/bd19loader.bin"


def files(root=FIRMWARE):
    """Paths (relative to the firmware folder) of everything flash.sh runs or reads as root."""
    found = [f"tools/{name}" for name in ("flash.sh", "jlflash.py", "check_backup.py", "chip_header.py",
                                          "settings_area.py")]
    for folder, _dirs, names in os.walk(os.path.join(root, "vendor", "jl")):
        found += [os.path.relpath(os.path.join(folder, n), root) for n in names
                  if n.endswith(".py") or n.startswith("LICENSE")]
    found.append(LOADER)
    return sorted(found)


def digest(root=FIRMWARE):
    total = hashlib.sha256()
    for path in files(root):
        with open(os.path.join(root, path), "rb") as f:
            total.update(path.encode() + b"\0" + hashlib.sha256(f.read()).digest())
    return total.hexdigest()


def installed(dest=DEST, root=FIRMWARE):
    """Is the root-owned copy there, owned by root, and the same as the files here?"""
    try:
        with open(os.path.join(dest, STAMP), encoding="utf-8") as f:
            return (f.read().strip() == digest(root) and os.stat(os.path.join(dest, STAMP)).st_uid == 0
                    and os.stat(dest).st_uid == 0)
    except (OSError, ValueError):
        return False


def install(dest=DEST, root=FIRMWARE):
    shutil.rmtree(dest, ignore_errors=True)
    for path in files(root):
        target = os.path.join(dest, "firmware", path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(root, path), target)
        os.chmod(target, 0o755 if path.endswith(".sh") else 0o644)
    for folder, _dirs, _names in os.walk(dest):
        os.chmod(folder, 0o755)
    stamp = os.path.join(dest, STAMP)
    with open(stamp, "w", encoding="utf-8") as f:
        f.write(digest(root) + "\n")
    os.chmod(stamp, 0o644)


if __name__ == "__main__":
    command = sys.argv[1:2]
    if command == ["install"]:
        if os.geteuid() != 0:
            sys.exit("Please run with sudo.")
        install()
        print(f"Installed: {DEST}")
    elif command == ["check"]:
        sys.exit(0 if installed() else 1)
    elif command == ["remove"]:
        if os.geteuid() != 0:
            sys.exit("Please run with sudo.")
        shutil.rmtree(DEST, ignore_errors=True)
    else:
        sys.exit(__doc__)
