#!/usr/bin/env python3
"""Is a flash dump a usable backup of the manufacturer's firmware?   check_backup.py FILE...

Exit code 0 if at least one file is usable; the usable ones are printed, one per line. The content counts,
not the name: the full 512 KiB, a flash header with correct checksums, a program that can be unpacked and is
not this custom firmware."""
import os
import subprocess
import sys
import tempfile

import chip_header

UNPACK = os.path.join(chip_header.MISCTOOLS, "firmware", "fwunpack_newfw.py")
FLASH_SIZE = 0x80000
OWN = (b"macropad_", b"mp_state_machine", b"app_macropad")      # names the custom firmware contains
OWN_REASON = "this is the custom firmware"


def unpack(data, folder):
    """Run the unpacker on a copy in `folder`; returns its output and the path of the unpacked program."""
    copy = os.path.join(folder, "image.bin")
    with open(copy, "wb") as f:
        f.write(data)
    out = subprocess.run([sys.executable, "-B", UNPACK, copy], cwd=folder, capture_output=True, text=True,
                         errors="replace", timeout=90).stdout
    return out, os.path.join(copy + "_unpack", "files", "app.bin")


def problem(data):
    """None = usable, otherwise the reason."""
    if len(data) != FLASH_SIZE:
        return "not 512 KiB"
    try:
        header = chip_header.check(data)
    except Exception:                                       # any garbage can be in here
        return "no valid flash header"
    if not chip_header.ok(header):
        return "damaged flash header"
    with tempfile.TemporaryDirectory() as folder:
        _, program = unpack(data, folder)
        try:
            with open(program, "rb") as f:
                app = f.read()
        except OSError:
            return "the program cannot be unpacked"
    if len(app) < 0x8000:
        return "the program is incomplete"
    if any(name in app for name in OWN):
        return OWN_REASON
    return None


def problem_of_file(path):
    try:
        with open(path, "rb") as f:
            return problem(f.read())
    except OSError as e:
        return str(e)


if __name__ == "__main__":
    good = False
    for path in sys.argv[1:]:
        why = problem_of_file(path)
        if why is None:
            good = True
            print(path)
        else:
            print(f"{os.path.basename(path)}: {why}", file=sys.stderr)
    sys.exit(0 if good else 1)
