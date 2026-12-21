"""Eight lighting-only slots for pinned X3 Pro builds."""

from __future__ import annotations

import hashlib
import struct
from typing import NamedTuple

import x3pro_native_ttl as ttl

from . import x3pro_family as family
from .shoot_x3 import _clock
from .x3pro_layout import LAYOUTS
from .x3pro_scene_code import CODE, ENTRIES, SHA256, START

F = 0x08000000
PROFILE = 0x081E6000
END = 0x081E8000
RECORDS = 0x081F0000
STOP = 0x081F4000
STATE = 0x20183200
SCRATCH = 0x20000688


class Sites(NamedTuple):
    draw: int
    unlock: int
    erase: int
    cache: int
    boot: int
    key_mask: int
    touch_mask: int


SITES = {
    "x3pro": Sites(0x9F86E, 0x324D4, 0x236A8, 0x32AF4, 0x24D14, 0x27BAE, 0x81080),
    "x3pros": Sites(0x9D102, 0x3252C, 0x2363C, 0x32B4C, 0x24CA8, 0x27C30, 0x7EA60),
    "x3pron": Sites(0x9D4AA, 0x32484, 0x2363C, 0x32AA4, 0x24CAC, 0x277F6, 0x7EC40),
    "x3prof": Sites(0x9CFBA, 0x324B4, 0x23634, 0x32AD4, 0x24CA0, 0x27BE4, 0x7E940),
    "x3proo": Sites(0x9D05A, 0x3248C, 0x2363C, 0x32AAC, 0x24CA8, 0x27BE8, 0x7E9AA),
}


def _parts(spec, image, panel=0):
    e = spec.extras
    d = spec.device_id
    ui = LAYOUTS[d]
    s = SITES[d]
    n = ttl.get_spec(d)
    low, od = family._detect_power_ext(spec, image)
    _, _, limit, _, boost = family._resolve_x3pro_power_opts(low, od)
    if (
        START != PROFILE + 128
        or not CODE
        or START + len(CODE) > END
        or hashlib.sha256(CODE).hexdigest() != SHA256
    ):
        raise ValueError("Invalid X3 Pro scene body")
    if any(not START <= x < START + len(CODE) or x & 1 for x in ENTRIES.values()):
        raise ValueError("Invalid X3 Pro scene entry")
    if (
        ui.size != len(image)
        or e.g_groups != 0x20001644 + ui.ram_shift
        or e.g_sys_cfg != e.g_groups + 256
        or n.glob_flags_ram != e.g_groups - 0x53C
        or F + s.boot != e.default_lang_store + 0xB9C
        or (panel and (panel & 1 or not 0x081E2100 <= panel < PROFILE))
    ):
        raise ValueError("Unexpected X3 Pro scene layout")
    draw = panel or F + s.draw
    table = struct.pack(
        "<19I",
        draw,
        ui.hal,
        ui.draw_text,
        _clock(d),
        ui.modal,
        ui.drawer,
        e.g_groups,
        e.g_sys_cfg,
        n.glob_flags_ram,
        n.glob_flags_ram + 7,
        n.tcm_buf_ram,
        3 if ui.n_encoder else 5,
        limit,
        int(boost),
        int(bool(panel)),
        F + s.unlock,
        F + s.erase,
        F + s.cache,
        SCRATCH,
    )
    parts = [
        (PROFILE, b"\xff" * len(table), table, "layout"),
        (START, b"\xff" * len(CODE), CODE, "scene code"),
        (
            ui.vtable + 8,
            struct.pack("<I", draw | 1),
            struct.pack("<I", ENTRIES["scene_screen"] | 1),
            "status",
        ),
    ]
    # Both the dial and the touch presenter mark an empty slot
    # before the save request has run. Keep deletions synchronous but
    # publish additions only from the successful commit.
    bridge = PROFILE + 96
    ret = F + s.touch_mask + 4
    # push {r1,r4}, ldrb r1,[r3], ands r2,r1, strb r2,[r3], pop {r1,r4}
    prefix = struct.pack("<5H", 0xB412, 0x7819, 0x400A, 0x701A, 0xBC12)
    asm = family._Asm(bridge + len(prefix))
    asm.b_w(ret)
    code = prefix + asm.build()
    asm = family._Asm(ret - 4)
    asm.b_w(bridge)
    parts.extend(
        [
            (
                F + s.key_mask,
                bytes.fromhex("3470"),
                bytes.fromhex("00bf"),
                "key pending",
            ),
            (bridge, b"\xff" * len(code), code, "slot mask"),
            (ret - 4, bytes.fromhex("d2b21a70"), asm.build(), "touch pending"),
        ]
    )
    for addr, expected, fn in (
        (e.preset_apply - 248, "2de9f043", "scene_save"),
        (e.preset_apply, "2d4b2e4a", "scene_load"),
        (F + s.boot, "70b572b6", "scene_boot"),
        (F + s.boot + 244, "70b572b6", "scene_flush"),
    ):
        asm = family._Asm(addr)
        asm.b_w(ENTRIES[fn])
        parts.append((addr, bytes.fromhex(expected), asm.build(), fn))
    if any(
        len(a) != len(b) or not spec.base <= addr <= END - len(a)
        for addr, a, b, _ in parts
    ):
        raise ValueError("Invalid X3 Pro scene interval")
    return parts


def install(spec, image, log, panel=0):
    buf = bytearray(image)
    for addr, before, after, key in _parts(spec, image, panel):
        off = addr - spec.base
        if buf[off : off + len(before)] != before:
            raise ValueError(f"X3 Pro scene conflict 0x{addr:08x} {key}")
        buf[off : off + len(after)] = after
        log.append(
            {
                "addr": addr,
                "offset": off,
                "before": before[:4].hex(),
                "after": after[:4].hex(),
                "desc": f"X3 Pro scenes {key}",
            }
        )
    return bytes(buf)


def restore(spec, image, panel=0):
    if len(image) != spec.image_size:
        return image, [(False, "X3 Pro image size")]
    try:
        parts = _parts(spec, image, panel)
    except (ValueError, struct.error, AssertionError) as exc:
        return image, [(False, f"X3 Pro scenes {exc}")]
    buf = bytearray(image)
    result = []
    for addr, before, after, key in parts:
        off = addr - spec.base
        valid = buf[off : off + len(after)] == after
        result.append((valid, f"X3 Pro scenes {key} 0x{addr:08X}"))
        if valid:
            buf[off : off + len(before)] = before
    return bytes(buf), result
