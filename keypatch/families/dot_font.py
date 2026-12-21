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
