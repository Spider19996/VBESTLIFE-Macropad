#!/usr/bin/env python3
"""Read, erase and write the flash of the macropad's chip (AC632N / BD19) through its USB boot loader.

  jlflash.py DEVICE "read ADDRESS LENGTH FILE" "erase ADDRESS LENGTH" "write ADDRESS FILE" "key" "reset" ...

DEVICE is the /dev/sg node that bootloader.py prints. The commands run in the given order. `write` erases the
sectors it writes to first. Nothing else of the chip is changed; in particular this cannot burn the chip key.

The way the loader is started follows jluboottool.py of jl-uboot-tool by kagaimiq (MIT, see vendor/jl).
"""
import os
import sys

VENDOR = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "vendor", "jl")
sys.path.insert(0, VENDOR)
from jltech.uboot import JL_MSCDevice, JL_UBOOT, JL_LoaderV2  # noqa: E402

LOADER = os.path.join(VENDOR, "..", "sdk", "cpu", "bd19", "tools", "bd19loader.bin")
ADDRESS, ARGUMENT, BLOCK = 0x2000, 0x0001, 512     # where it runs; argument 1 = SPI NOR flash


def start_loader(device):
    """Put the loader into the chip's memory and run it, unless it runs already."""
    vendor, product, _revision = device.inquiry()
    if vendor.lower() != "bd19":
        sys.exit(f"This is not the expected chip (BD19) but {vendor!r}. Nothing was done.")
    if product == "UBOOT1.00":
        rom = JL_UBOOT(device.dev)
        with open(LOADER, "rb") as f:
            address = ADDRESS
            for block in iter(lambda: f.read(BLOCK), b""):
                rom.mem_write(address, block)
                address += len(block)
        rom.mem_jump(ADDRESS, ARGUMENT)
    return JL_LoaderV2(device.dev)


class Flash:
    def __init__(self, loader):
        self.loader = loader
        try:
            self.io_max = loader.usb_buffer_size()
        except Exception:
            self.io_max = 512

    def progress(self, what, done, total):
        print(f"\r{what}: {100 * done // max(total, 1):3}%", end="" if done < total else "\n", flush=True)

    def erase(self, address, length):
        start, end = address & ~0xFFF, (address + length + 0xFFF) & ~0xFFF
        address = start
        while address < end:
            if address & 0xFFFF == 0 and end - address >= 0x10000:
                self.loader.flash_erase_block(address)
                address += 0x10000
            else:
                self.loader.flash_erase_sector(address)
                address += 0x1000
            self.progress("Erasing", address - start, end - start)

    def write(self, address, path):
        with open(path, "rb") as f:
            data = f.read()
        self.erase(address, len(data))
        for at in range(0, len(data), self.io_max):
            part = data[at:at + self.io_max]
            self.loader.flash_write(address + at, part)
            self.progress("Writing", at + len(part), len(data))

    def read(self, address, length, path):
        with open(path, "wb") as f:
            done = 0
            while done < length:
                part = self.loader.flash_read(address + done, min(length - done, self.io_max))
                f.write(part)
                done += len(part)
                self.progress("Reading", done, length)

    def key(self):
        """Print the key that is burnt into the chip itself (not the one in the flash)."""
        print(f"Chip key: {self.loader.chip_key():04X}")

    def reset(self):
        try:
            self.loader.run_app(1)
        except Exception as error:              # the device may leave before it answers
            print("Restarting:", error)


def parse(command):
    """("name", [arguments]); stops before anything touches the device if a command is wrong."""
    if not command.split():
        sys.exit("Empty command.")
    name, *words = command.split(maxsplit=3 if command.startswith("read ") else 2)
    kinds = {"read": (int, int, str), "erase": (int, int), "write": (int, str), "key": (), "reset": ()}.get(name)
    if kinds is None or len(words) != len(kinds):
        sys.exit(f"Unknown or incomplete command: {command!r}")
    return name, [int(w, 0) if kind is int else w for kind, w in zip(kinds, words)]


def main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    commands = [parse(command) for command in argv[1:]]
    with JL_MSCDevice(argv[0]) as device:
        flash = Flash(start_loader(device))
        for name, arguments in commands:
            getattr(flash, name)(*arguments)


if __name__ == "__main__":
    main(sys.argv[1:])
