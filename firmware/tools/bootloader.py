#!/usr/bin/env python3
"""Switch the macropad into the chip's USB boot loader and print its SCSI device. Writes nothing.

Works with both firmwares. If the program on the chip no longer starts: hold key 1 (custom firmware) while
plugging in; with an empty or half written flash the chip enters the boot loader by itself."""
import glob
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", ".."))
from vbmacropad.device import macropad as hw  # noqa: E402


def find_loader():
    """The /dev/sg node of the boot loader (SCSI inquiry "BD19" / "UBOOT...")."""
    for device in glob.glob("/sys/bus/scsi/devices/*"):
        try:
            with open(device + "/vendor") as a, open(device + "/model") as b:
                vendor, model = a.read().strip(), b.read().strip()
        except OSError:
            continue
        nodes = glob.glob(device + "/scsi_generic/sg*")
        if vendor == "BD19" and model.startswith("UBOOT") and nodes:
            return "/dev/" + os.path.basename(nodes[0])
    return None


def main():
    found = find_loader()
    if not found:
        device = hw.find_device()
        if not device:
            print("No macropad (514c:8850) found.", file=sys.stderr)
            return 1
        fd = os.open(device["path"], os.O_RDWR)
        try:
            os.write(fd, bytes([0x03, 0xEF, 0xEF]) + bytes(62))
        except OSError:
            pass                                            # the device leaves at once
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        for _ in range(40):
            time.sleep(0.25)
            found = find_loader()
            if found:
                break
    if not found:
        print("The boot loader did not appear.", file=sys.stderr)
        return 1
    print(found)
    return 0


if __name__ == "__main__":
    sys.exit(main())
