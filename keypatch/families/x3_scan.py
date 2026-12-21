"""Keep X3's 64-sample sort separate from the 48-value trimmed sum."""

from __future__ import annotations

SITES = {
    "x3c": 0x08011696,
    "x3s": 0x08011632,
    "x3n": 0x08011632,
    "x3f": 0x08011632,
    "x3o": 0x080115F2,
    "x3l": 0x0801167A,
}


def regions(spec):
    # Guard both loops. The outer pass counter starts at 1 and is incremented
    # to at most 64 before the unsigned comparison. Its byte mask is redundant.
    # R4 is scratch on swaps. Clear it on every outer pass, including the last
    # one even when no swap happened. Keep the flags and register R12 intact.
    before = bytes.fromhex(
        "c8b2 3f28 f0d3 0cf1010c 0cf0ff0c bcf1400f e8d3 0820 38f81010 2144 8cb2"
    )
    after = before[:10] + bytes.fromhex("4ff00004") + before[14:]
    return [
        (
            SITES[spec.device_id] - 10,
            before,
            after,
            "X3 scan / clear RSSI sum after sorting",
        )
    ]
