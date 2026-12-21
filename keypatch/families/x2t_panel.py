
"""X2T panel profile and checked Thumb call sites, one per pinned payload."""

from __future__ import annotations

import hashlib
import struct

from trigger_native_ttl import _T1Asm
from .x2t_panel_code import CODE, ENTRIES, SHA256, START

PROFILE = 0x08018800
HELPERS = 0x08019C00
LIMIT = 0x0801A000
# Factory pack, C.Fn dispatch, native three-row draw, TTL-capable addresses.
# The last element counts the legal external groups beginning at A.
LAYOUTS = {
    "x2tc":     (0x08007E7C, 0x080150A0, 0x080099BC, 5),
    "x2tc_v1":  (0x08005C64, 0x08011788, 0x08007780, 5),
    "x2tf":     (0x08005A44, 0x0800EE0C, 0x08007468, 5),
    "x2tn":     (0x080059F8, 0x0800FD80, 0x080074BC, 3),
    "x2to":     (0x08005940, 0x0800DE60, 0x080073C8, 5),
    "x2tp":     (0x08005986, 0x0800E3D8, 0x0800744C, 3),
    "x2ts_v1":  (0x08005DD8, 0x0800EA28, 0x08007860, 3),
    "x2tc_z01": (0x08005E2A, 0x0801069C, 0x08007A30, 5),
    "x2tn_z01": (0x08005BEE, 0x0800ED88, 0x080076EC, 3),
    "x2ts":     (0x0800606E, 0x0800D6A0, 0x08007B2C, 3),
}


# MODE key dispatch and handler. Patch the UI call only. Radio and
# camera commands continue through the original control loop.
MODE_KEYS = {
    "x2tc": (0xe506, 0xf188), "x2tc_v1": (0xb68a, 0xc1f0),
    "x2tf": (0xb536, 0xbd14), "x2tn": (0xb456, 0xbcc8),
    "x2to": (0xafaa, 0xb798), "x2tp": (0xb23e, 0xba00),
    "x2ts_v1": (0xb6ea, 0xbed8), "x2tc_z01": (0x9d0e, 0xa92c),
    "x2tn_z01": (0x99ba, 0xa448), "x2ts": (0x9b32, 0xa4c4),
}


def size(spec):
    if not spec.x2t_enabled:
        return spec.image_size
    return LIMIT - spec.base + (spec.image_size - spec.payload_size if spec.container_builtin else 0)


def state(spec):
    # Above the initial MSP on all ten MCUs and below the HID window.
    return spec.x2t_ram_base + 0x3000


def buttons(native_ttl, floor, boost):
    return int(native_ttl) | (2 if floor > 80 else 0) | (4 if boost else 0)


def install(spec, preset, patches, build, floor):
    from .trigger_cm0_m4 import _t_bl, _t_b_w

    did = spec.device_id
    factory, menu, main, groups = LAYOUTS[did]
    _, _, _, saved, pack, chip, unlock, erase, program, lock, pages, _, segments = preset
    cm4 = chip == "m4"
    offset = {pos: spec.x2t_ram_base + addr for pos, addr, length in segments}
    settings = spec.id_addr - 6
    if (offset[4], offset[36], offset[68], offset[172]) != (
        settings - 64, settings - 48, settings - 32, settings
    ):
        raise ValueError("Unexpected group array layout")
    mode_site, mode_key = (0x08000000 + off for off in MODE_KEYS[did])
    if offset[100] + 64 != offset[4]:
        raise ValueError("Unexpected D3/D6/D1 arrays")
    fields = [
        state(spec), settings, spec.x2t_state_base, spec.x2t_page2_addr, spec.x2t_cursor_addr,
        spec.x2t_fb_addr, spec.x2t_draw_glyph, main, spec.x2t_cfn_draw_fn,
        saved, pack, spec.pack_fn, unlock, erase, program, lock, pages,
        offset[20], offset[100], spec.x2t_a9_fn, build, floor, spec.x2t_cfn_orig_count,
        {"g0": 0, "f0": 1, "m4": 2}[chip], groups, 3 if spec.x2t_is_9step else 2,
        13 if did == "x2tp" else 15, mode_key,
    ]
    table = struct.pack("<28I", *fields)
    old_end = spec.base + (spec.payload_size if spec.container_builtin else spec.image_size)
    if not (old_end <= PROFILE and PROFILE + len(table) <= START and START + len(CODE) <= HELPERS
            and LIMIT + 0x800 <= pages and PROFILE + 128 == START):
        raise ValueError("X2T panel crosses a reserved region")
    if (hashlib.sha256(CODE).hexdigest() != SHA256 or
            any(v & 1 or not START <= v < START + len(CODE) for v in ENTRIES.values())):
        raise ValueError("Invalid X2T panel code or entry")
    a = _T1Asm(HELPERS)

    def call(site, target, original, label, tail=False):
        func = _t_b_w if tail else _t_bl
        patches.append((site, func(site, original), func(site, ENTRIES[target]), label))

    call(mode_site, "panel_mode", mode_key, "X2T manual-only mode")
    call(factory, "panel_factory", spec.pack_fn, "X2T reset preferences")
    call(menu, "panel_menu", spec.x2t_cfn_draw_fn, "X2T TX settings", cm4)
    call(menu - (16 if cm4 else 10), "panel_main", main, "X2T three-row browse/edit")

    # CW normally increments settings[index] BEFORE testing its upper
    # bound. Handle all non-native rows before the indexed store, so not
    # even one transient write can touch a neighbouring setting or epoch.
    inc = spec.x2t_inc_cmp_addr - 8
    original = bytes.fromhex("8c5c641ce4b28c54" if cm4 else
                             "9c5c641ce4b29c54" if did == "x2tc" else "5c5c641ce4b25c54")
    patches.append((inc, original, _t_bl(inc, a.pc()) + b"\x00\xbf" * 2, "X2T virtual menu guard"))
    a.cmp_imm(spec.x2t_inc_item_r, spec.x2t_cfn_orig_count + 1)
    a.bcc("bhs", "virtual")
    a.raw(original)
    a.bx_lr()
    a.label("virtual")
    a.movs(4, 0)
    a.bx_lr()

    # Route only the property value through the local power gate. Keep
    # the original sender, guard, delay, and channel handling.
    start = spec.x2t_a9_fn
    mode = spec.x2t_page2_addr - 1
    if did == "x2tn":
        mode = spec.x2t_state_base + 31
    if cm4:
        before = bytes.fromhex("094b30b4" if did == "x2tc_z01" else "084b30b4")
        patches.append((start, before, _t_b_w(start, a.pc()), "X2T M4 group requests"))
    else:
        before = bytes.fromhex("074b1b78" if did == "x2tp" else "094b1b78")
        patches.append((start + 2, before, _t_bl(start + 2, a.pc()), "X2T M0 group requests"))
    a.push(0x10B)
    a.bl(ENTRIES["panel_value"])
    a.mov(2, 0)
    if cm4:
        a.raw(bytes.fromhex("bde80b40"))  # pop.w {r0,r1,r3,lr}
        a.ldr_lit(3, mode)
        a.push(0x30)
        a.raw(_t_b_w(a.pc(), start + 4))
    else:
        a.pop(0x0B)
        a.ldr_lit(3, mode)
        a.ldrb_imm(3, 3)
        a.pop(0x100)

    helpers = a.finish()[0]
    if HELPERS + len(helpers) > LIMIT:
        raise ValueError("X2T stubs overflow")
    for address, data, label in (
        (PROFILE, table, "profile"), (START, CODE, "controls"), (HELPERS, helpers, "stubs")
    ):
        patches.append((address, b"\xff" * len(data), data, "X2T " + label))
