"""Build-time helpers for the per-mount Thumb overlays (never read firmware)."""

from __future__ import annotations

import hashlib
import textwrap
import zlib


def packed(reference: bytes, code: bytes, indent: str = "        ") -> list[str]:
    """Keep one full build and compress sibling builds against it."""
    encoder = zlib.compressobj(level=9, zdict=reference)
    stream = encoder.compress(code) + encoder.flush()
    return [
        f'{indent}"{hashlib.sha256(code).hexdigest()}",',
        f'{indent}bytes.fromhex(',
        *(f'{indent}    "{line}"' for line in textwrap.wrap(stream.hex(), 96)),
        f'{indent}),',
    ]


def variant(name, entries, reference, code):
    return [
        f'    "{name}": (',
        "        {",
        *(f'            "{key}": {addr:#010x},' for key, addr in entries.items()),
        "        },",
        *packed(reference, code),
        "    ),",
    ]
