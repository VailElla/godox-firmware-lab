"""Resize one G2 element while preserving its base, DFU metadata and suffix."""

import struct

from dfuse import calc_crc, unpack_dfu

BASE = 0x08003000
LIMIT = 0x08010000


def resize(data, payload):
    """Change only one single-element G2 image. Preserve its prefix and suffix."""
    info = unpack_dfu(data)
    if (
        info["payload_offset"] != 293
        or info["base_addr"] != BASE
        or info["payload_size"] + 309 != len(data)
        or len(info["targets"]) != 1
        or len(info["targets"][0]["elements"]) != 1
    ):
        raise ValueError("Unexpected single-element DFU profile")
    out = bytearray(data[:293] + payload + data[-16:])
    for addr, size in (
        (6, len(out) - 16),
        (277, len(payload) + 8),
        (289, len(payload)),
    ):
        struct.pack_into("<I", out, addr, size)
    struct.pack_into("<I", out, len(out) - 4, calc_crc(out[:-4]))
    if unpack_dfu(out)["payload"] != payload:
        raise ValueError("DFU element length mismatch")
    return bytes(out)
