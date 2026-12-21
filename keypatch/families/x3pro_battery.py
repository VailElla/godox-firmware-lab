"""Display a successful native X3 Pro percentage sample on Device Info."""

from __future__ import annotations

import hashlib
import struct
from typing import NamedTuple

from .shoot_x3 import _clock
from .x3pro_battery_code import CODE, ENTRIES, SHA256, START
from .x3pro_family import _Asm
from .x3pro_layout import LAYOUTS

OPTION = {
    "id": "devinfo_batt",
    "type": "bool",
    "default": True,
    "label": "信息页电量",
    "description": "在设备信息的版本号下显示电量百分比。使用机内最近一次有效读数，未读到或读数失效时显示 --。不改变采样或低电保护。",
    "filename_tag": {False: "nobatt"},
}
F = 0x08000000
PROFILE = 0x081DD000
END = 0x081DE000
STATE = 0x20183300


class Sites(NamedTuple):
    model: int
    read: int
    draw: int
    tick: int


# Model constructor, periodic read, Device Info draw and tick.
SITES = {
    "x3pro": Sites(0x804B4, 0x2B378, 0x9F86E, 0x8AD9C),
    "x3pros": Sites(0x7DE74, 0x2B406, 0x9D102, 0x88618),
    "x3pron": Sites(0x7E034, 0x2B33A, 0x9D4AA, 0x88928),
    "x3prof": Sites(0x7DD54, 0x2B3E2, 0x9CFBA, 0x884C0),
    "x3proo": Sites(0x7DDB8, 0x2B38A, 0x9D05A, 0x88578),
}


def _branch(src, dst, call=False):
    a = _Asm(src)
    (a.bl if call else a.b_w)(dst)
    return a.build()


def _parts(spec):
    if (
        not CODE
        or START != PROFILE + 256
        or START + len(CODE) > END
        or hashlib.sha256(CODE).hexdigest() != SHA256
        or any(not START <= a < START + len(CODE) or a & 1 for a in ENTRIES.values())
    ):
        raise ValueError("Invalid X3 Pro battery display")
    d = spec.device_id
    hw = SITES[d]
    ui = LAYOUTS[d]
    table = spec.extras.ver_addr + 0x1C
    model = F + hw.model
    site = F + hw.read
    profile = struct.pack(
        "<8I",
        model + 7,
        F + hw.draw + 1,
        F + hw.tick + 1,
        ui.hal,
        ui.draw_text,
        ui.invalidate,
        _clock(d),
        0x20001089 + ui.ram_shift,
    )
    yield PROFILE, b"\xff" * len(profile), profile, "hardware"
    yield START, b"\xff" * len(CODE), CODE, "program"
    yield (
        model,
        bytes.fromhex("00222de9f04f"),
        _branch(model, ENTRIES["battery_start"]) + b"\0\xbf",
        "clear",
    )
    yield (
        site,
        _branch(site, F + 0x20D1C, True),
        _branch(site, ENTRIES["battery_read"], True),
        "sample",
    )
    for offset, name in [(8, "draw"), (36, "tick")]:
        prev = F + getattr(hw, name) + 1
        yield (
            table + offset,
            struct.pack("<I", prev),
            struct.pack("<I", ENTRIES["battery_" + name] + 1),
            name,
        )


def install(spec, image, log):
    out = bytearray(image)
    if len(image) != LAYOUTS[spec.device_id].size:
        raise ValueError("Wrong X3 Pro image")
    for addr, old, new, key in _parts(spec):
        off = addr - spec.base
        if len(old) != len(new) or off < 0 or out[off : off + len(old)] != old:
            raise ValueError(f"X3 Pro battery {key} mismatch {addr:#x}")
        out[off : off + len(new)] = new
        log.append(
            {
                "addr": addr,
                "offset": off,
                "before": old[:8].hex(),
                "after": new[:8].hex(),
                "desc": "X3 Pro battery " + key,
            }
        )
    return bytes(out)


def restore(spec, image, enabled):
    off = PROFILE - spec.base
    present = image[off : off + 4] != b"\xff" * 4
    if enabled is not None and enabled != present:
        return image, [(False, "X3 Pro battery option mismatch")]
    if len(image) != LAYOUTS[spec.device_id].size:
        return image, [(False, "Wrong X3 Pro image size")]
    out = bytearray(image)
    for addr, old, new, key in _parts(spec):
        off = addr - spec.base
        if out[off : off + len(old)] != (new if present else old):
            return image, [(False, f"X3 Pro battery {key} mismatch {addr:#x}")]
        out[off : off + len(old)] = old
    return bytes(out), [
        (True, "X3 Pro battery display" if present else "Unmodified Device Info")
    ]
