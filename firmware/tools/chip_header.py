#!/usr/bin/env python3
"""The chip key stored in the flash header of a JieLi AC63x image.

  chip_header.py check IMAGE                  show the entry, the key and whether all checksums are right
  chip_header.py set   IMAGE KEY OUTPUT       store KEY, recompute the checksums
  chip_header.py key   IMAGE                  print the key if the header is valid (exit code 1 if it is not)

Layout: the second entry of the header table (32 bytes at 0x40, scrambled with the ENC method and key 0xFFFF)
points to isd_config.ini. The first 32 bytes of that file encode the chip key (the "chipkey.bin" format),
followed by their CRC16; the entry holds the CRC16 of the file and of itself. Uses vendor/jl.
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
VENDOR = os.path.join(HERE, "..", "vendor", "jl")
sys.path.insert(0, VENDOR)
from jltech.chipkeybin import chipkeybin_decode      # noqa: E402
from jltech.cipher import jl_enc_cipher              # noqa: E402
from jltech.crc import jl_crc16                      # noqa: E402

ENTRY = 0x40


def read_entry(image):
    entry = bytearray(image[ENTRY:ENTRY + 32])
    jl_enc_cipher(entry, 0, 32, 0xFFFF)
    head_crc, data_crc, offset, size = struct.unpack_from("<HHII", entry, 0)
    name = entry[16:32].split(b"\0")[0].decode()
    return entry, head_crc, data_crc, offset, size, name


def check(image):
    entry, head_crc, data_crc, offset, size, name = read_entry(image)
    data = image[offset:offset + size]
    key, key_crc = struct.unpack_from("<32sH", data, 0)
    return {"name": name, "entry_crc_ok": jl_crc16(bytes(entry[2:32])) == head_crc,
            "data_crc_ok": jl_crc16(data) == data_crc, "key_crc_ok": jl_crc16(key) == key_crc,
            "key": f"{chipkeybin_decode(key):04X}"}


def ok(result):
    return result["name"] == "isd_config.ini" and all(result[k] for k in ("entry_crc_ok", "data_crc_ok",
                                                                          "key_crc_ok"))


def encode_key(first16, key):
    """Second half of the 32 byte block: a set bit becomes a value below the threshold, a clear one above."""
    threshold = sum(first16) & 0xFF
    threshold = 0xAA if threshold >= 0xE0 else 0x55 if threshold <= 0x10 else threshold
    out = bytearray(first16)
    for i in range(16):
        value = 0 if key & (1 << i) else 0xFF
        assert (value < threshold) == bool(key & (1 << i))
        out.append(value ^ first16[15 - i])
    return bytes(out)


def set_key(image, key):
    image = bytearray(image)
    entry, _, _, offset, size, name = read_entry(image)
    assert name == "isd_config.ini", name
    block = encode_key(image[offset:offset + 16], key)
    image[offset:offset + 32] = block
    image[offset + 32:offset + 34] = struct.pack("<H", jl_crc16(block))
    struct.pack_into("<H", entry, 2, jl_crc16(bytes(image[offset:offset + size])))
    struct.pack_into("<H", entry, 0, jl_crc16(bytes(entry[2:32])))
    jl_enc_cipher(entry, 0, 32, 0xFFFF)
    image[ENTRY:ENTRY + 32] = entry
    result = check(bytes(image))
    assert ok(result) and result["key"] == f"{key:04X}", result
    return bytes(image)


if __name__ == "__main__":
    if sys.argv[1:2] == ["check"] and len(sys.argv) == 3:
        with open(sys.argv[2], "rb") as f:
            print(check(f.read()))
    elif sys.argv[1:2] == ["key"] and len(sys.argv) == 3:
        with open(sys.argv[2], "rb") as f:
            try:
                found = check(f.read())
            except Exception:                   # anything can be in a dump of a half written flash
                sys.exit(1)
        if not ok(found):
            sys.exit(1)
        print(found["key"])
    elif sys.argv[1:2] == ["set"] and len(sys.argv) == 5:
        with open(sys.argv[2], "rb") as f:
            result = set_key(f.read(), int(sys.argv[3], 0))
        with open(sys.argv[4], "wb") as f:
            f.write(result)
    else:
        sys.exit(__doc__)
