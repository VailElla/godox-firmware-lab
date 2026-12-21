"""Repack uncompressed LVGL glyphs without changing a pixel or a metric.

The objects, the cmap, the bitmap base and the descriptor table stay in
place. LVGL resolves each 4 bpp bitmap independently. Equal byte strings
can overlap. In particular, a run of FF in U+E697 is visible ink, not
erased space. Move all 18 icons away from the existing AD200 extension.
"""

from __future__ import annotations

import struct
from typing import NamedTuple

BASE = 0x0800C000
INDEX = 0xFFFFF


class Face(NamedTuple):
    bitmap: int
    records: int
    count: int
    fmt: int


FACES = {
    "ad200proii_mask": Face(0x08067E98, 0x08069F78, 18, 0x0806A024),
    "ad300proii": Face(0x0804A874, 0x08052280, 209, 0x08053280),
    "ad400proii": Face(0x08069AFC, 0x08071508, 209, 0x08072508),
    "ad600proii": Face(0x0804AA1C, 0x08052428, 209, 0x08053428),
}

# The fill segments of the indicator repeat. This order shares the full
# repeated rows; 14 is a byte-for-byte duplicate of 2.
ICON_ORDER = (0, 17, 7, 1, 2, 10, 9, 11, 8, 12, 4, 13, 3, 15, 5, 16, 6, 14)
ICON_END = 0x08068538


def read(image, face):
    bitmap, records = struct.unpack_from("<II", image, face.fmt - BASE)
    flags, = struct.unpack_from("<H", image, face.fmt - BASE + 18)
    if (bitmap, records, (flags & ~0x2000) >> 9) != (face.bitmap, face.records, 4):
        raise ValueError("Unexpected LVGL layout or compression")
    result = []
    for i in range(1, face.count + 1):
        word, w, h, x, y = struct.unpack_from("<IBBbb", image, records - BASE + i * 8)
        start = bitmap + (word & INDEX)
        end = start + (w * h + 1) // 2
        if end > records:
            raise ValueError("Glyph crosses descriptor array")
        result.append((word >> 20, w, h, x, y, image[start - BASE:end - BASE]))
    return result


def pack(glyphs, order):
    data = bytearray()
    offsets = [None] * len(glyphs)
    for i in order:
        pixels = glyphs[i][-1]
        offset = data.find(pixels)
        if offset < 0:
            shared = min(len(pixels), len(data))
            while shared and not data.endswith(pixels[:shared]):
                shared -= 1
            offset = len(data) - shared
            data.extend(pixels[shared:])
        offsets[i] = offset
    if any(x is None for x in offsets):
        raise ValueError("Incomplete glyph order")
    return bytes(data), offsets


def arrange(device, image):
    face = FACES[device]
    glyphs = read(image, face)
    icons = device == "ad200proii_mask"
    pixels, offsets = pack(glyphs, ICON_ORDER if icons else range(len(glyphs)))
    address = face.records - len(pixels) if icons else face.bitmap
    if icons:
        free = (0x080682C8, ICON_END)
        if address < free[1]:
            raise ValueError("AD200 icons overlap code")
    else:
        free = ((address + len(pixels) + 3) & ~3, face.records)
        if free[0] >= free[1]:
            raise ValueError("No space left after labels")
    records = bytearray()
    for (advance, w, h, x, y, _), offset in zip(glyphs, offsets, strict=True):
        word = (advance << 20) | (address - face.bitmap + offset)
        records.extend(struct.pack("<IBBbb", word, w, h, x, y))
    entries = [(address, pixels, "LVGL shared 4 bpp bitmap ranges"),
               (face.records + 8, bytes(records), "LVGL per-glyph bitmap offsets")]
    return free, entries
