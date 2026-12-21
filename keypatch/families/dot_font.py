"""Build lossless column dictionaries from the model's own 16-pixel character banks."""

from __future__ import annotations

import struct
from collections import Counter


def pack_columns(table: bytes, widths: list[int]) -> tuple[bytes, int]:
    """Return the bank and its dictionary offset. 0xff marks a literal pair."""
    if not widths or any(w not in (17, 33) for w in widths) or sum(widths) != len(table):
        raise ValueError("Invalid glyph bank dimensions")
    columns = []
    start = 0
    for width in widths:
        line = table[start : start + width]
        if not 0 < line[0] < 16 or 2 * line[0] >= len(line):
            raise ValueError("Invalid column count")
        columns.append(tuple(line[1 + 2 * i : 3 + 2 * i] for i in range(line[0])))
        start += width
    pairs = Counter(c for char in columns for c in char)
    lookup = {c: i for i, (c, _) in enumerate(pairs.most_common(255))}
    dictionary = b"".join(lookup)
    header = bytearray()
    compressed = bytearray()
    for char in columns:
        offset = 2 * len(columns) + len(dictionary) + len(compressed)
        if offset > 4095:
            raise ValueError("Glyph overflow")
        header.extend(struct.pack("<H", len(char) << 12 | offset))
        for pair in char:
            if pair in lookup:
                compressed.append(lookup[pair])
            else:
                compressed.append(255)
                compressed.extend(pair)
    return bytes(header) + dictionary + bytes(compressed), len(header)


# Only new labels use these letterforms. The stock W/X slots have a
# diagonal above the cap line, and W is clipped to six columns.
LABEL_EXTRAS = bytes.fromhex(
    "0703f003fe000e0070000e03fe03f00000"
    "06030e039e00f000f0039e030e00000000"
)


def menu_label(label: str, length: int, first_extra: int) -> bytes:
    """Encode a fixed-size label. The control on the right may use every byte."""
    if len(label) > length:
        raise ValueError("Label does not fit")
    special = {" ": 254, "W": first_extra, "X": first_extra + 1}
    return bytes(special.get(c, ord(c) - 55) for c in label).ljust(length, b"\xff")
