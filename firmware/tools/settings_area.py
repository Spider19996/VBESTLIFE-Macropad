#!/usr/bin/env python3
"""May the settings stay when a new image is written?   settings_area.py CHIP-DUMP NEW-IMAGE

Yes only if the custom firmware is on the chip and both use the same settings area. Then the start of that
area is printed (only the flash before it has to be written). Otherwise exit code 1."""
import re
import sys
import tempfile

import check_backup


def vm_area(image):
    """(start, length) of the settings area according to the file table of an image, or None."""
    with tempfile.TemporaryDirectory() as folder:
        out, _ = check_backup.unpack(image.ljust(check_backup.FLASH_SIZE, b"\xff"), folder)
    m = re.search(r'@(\w+)/\w+ \(\s*(\d+)/\s*\d+\) - \w+/\w+ / \d+ -- "VM"', out)
    return (int(m.group(1), 16), int(m.group(2))) if m else None


def keep_from(chip, new):
    if check_backup.problem(chip) != check_backup.OWN_REASON:
        return None, "the custom firmware is not on the chip"
    old, fresh = vm_area(chip), vm_area(new)
    if not old or old != fresh:
        return None, f"different settings area (chip {old}, new {fresh})"
    start = fresh[0]
    if start + fresh[1] != 0x3E000:                         # cross-check: it ends where the next area begins
        return None, "unexpected position of the settings area"
    if start % 0x1000 or not 0x8000 <= start < len(new) or set(new[start:]) - {0xFF}:
        return None, "the new image uses the settings area"
    return start, None


if __name__ == "__main__":
    with open(sys.argv[1], "rb") as a, open(sys.argv[2], "rb") as b:
        start, why = keep_from(a.read(), b.read())
    if start is None:
        print(why, file=sys.stderr)
        sys.exit(1)
    print(f"0x{start:X}")
