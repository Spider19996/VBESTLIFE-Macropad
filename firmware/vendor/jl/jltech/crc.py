"""CRC16 of the chip's protocol and image format (CRC-16/XMODEM: polynomial 0x1021, start value 0).
Changed for this project: from the standard library instead of the package crcmod."""
from binascii import crc_hqx

__all__ = ['jl_crc16']


def jl_crc16(data, crc=0):
    return crc_hqx(bytes(data), crc)
