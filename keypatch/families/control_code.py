"""Decode a compiled control module, using the original build as a DEFLATE dictionary."""

from __future__ import annotations

import hashlib
import zlib


def expand(reference: bytes, compressed: bytes, sha256: str, limit: int) -> bytes:
    """Only the authored UI code is shared. No user image is a dictionary."""
    try:
        decoder = zlib.decompressobj(zdict=reference)
        code = decoder.decompress(compressed, limit + 1)
    except zlib.error as exc:
        raise ValueError("Invalid compressed control module") from exc
    if (not decoder.eof or decoder.unused_data or not 0 < len(code) <= limit
            or hashlib.sha256(code).hexdigest() != sha256):
        raise ValueError("Invalid control module length or checksum")
    return code
