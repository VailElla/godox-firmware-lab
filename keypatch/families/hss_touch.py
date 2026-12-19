"""Touchscreen M power ranges. Keep the camera and RF sync flags intact."""

from __future__ import annotations

import struct

# Branches within the M-only controls, in order: Gr slider, receiver and
# local sliders, local and receiver refresh, Gr refresh. Offsets from
# flash base, not file offsets. The HSS copies use 40 tenths or 12 thirds
# for 1/16 and a 41-point bar. The sibling normal path already uses the
# selected M range and the original LVGL drag state and release handling.
_IT = {
    "it30proc": (0x1AB2E, 0x1B432, 0x1E32E, 0x491E0, 0x49316, 0x494AE),
    "it30pros": (0x1A932, 0x1B226, 0x1E342, 0x49124, 0x4925A, 0x493F2),
    "it30pron": (0x1A5A6, 0x1AE9A, 0x1D862, 0x48768, 0x4889E, 0x48A36),
    "it30prof": (0x1AE8A, 0x1B76E, 0x1E21A, 0x48FCC, 0x49102, 0x4929A),
    "it30proo": (0x1AB62, 0x1B446, 0x1DE7E, 0x48D1C, 0x48E52, 0x48FEA),
    "it30prol": (0x1A9F2, 0x1B2D6, 0x1DDBE, 0x48D24, 0x48E5A, 0x48FF2),
    "it32": (0x25870, 0x26416, 0x2AAC2, 0x593B8, 0x59530, 0x5973E),
    "it32r": (0x25874, 0x2641A, 0x2AAAE, 0x5933C, 0x594B4, 0x596C2),
    "it32_wz": (0x25904, 0x264AA, 0x2AB6A, 0x595AC, 0x59724, 0x59932),
}


def it_sliders(device):
    # Keep the destination of each BEQ or CBZ, irrespective of HSS.
    if device.startswith("it32"):
        branches = (0xD007, 0xD066, 0xD066, 0xD01F, 0xD020, 0xB120)
    elif device == "it30proc":
        branches = (0xD044, 0xD066, 0xD066, 0xD01C, 0xD01C, 0xB3E8)
    else:
        branches = (0xD002, 0xD066, 0xD066, 0xD01C, 0xD01C, 0xB100)
    for offset, old in zip(_IT[device], branches):
        delta = (old & 255) if old >> 8 == 0xD0 else ((old >> 4) & 32) | ((old >> 3) & 31)
        yield (
            0x08000000 + offset,
            struct.pack("<H", old),
            struct.pack("<H", 0xE000 | delta),
            "HSS M touch: share drag and refresh range",
        )


def multi_refresh(ext):
    """V480/V1 mid N. The level is relative to the last slider position.

    The existing 1/1024 extension sets Multi's maximum to 8 in all three
    views, but the refresh still writes 6 into the previous-position byte.
    This loses two detents before the next gesture. Guard both the shared
    replacement constant and each compare against their stock opcodes.
    """
    scale = [va for va, _, _, name in ext.imm_patches if name == "bar_r8_50->64"]
    bars = [va for va, _, _, name in ext.imm_patches if name == "mslider6->8"]
    if len(scale) != 1 or len(bars) != 3:
        raise ValueError("Multi refresh needs a scale and three slider views")
    yield (
        scale[0] - 4,
        bytes.fromhex("4ff0060a"),
        bytes.fromhex("4ff0080a"),
        "Multi position 6 -> 8",
    )
    for va, distance in zip(bars, (10, 10, 14)):
        yield va + distance, b"\x06\x28", b"\x08\x28", "Multi refresh previous position 6 -> 8"
