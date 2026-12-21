"""XPro II control adapters. Keep preset loads separate from device startup."""

from __future__ import annotations

import hashlib
import struct

from trigger_native_ttl import TRIGGER_NATIVE_TTL_SPECS, _T1Asm
from trigger_usb_hid import USB_HID_SPECS

from .xpro2_panel_code import CODE, ENTRIES, SHA256, START

F, R = 0x08000000, 0x20000000
PROFILE = F + 0x18800
HELPERS = F + 0x1B400
LIMIT = F + 0x1B800
PAGES = F + 0x1D800
STATE = R + 0x3000

# Two PRE SETTING callers each for recall/save/reset. Native factory pack,
# startup validation pack, normal save paths. Unpack and menu, six power
# callers, flash targets, common screen exit and property scratch address.
SITES = {
    "xpro2c": (
        (0x117C4, 0x11926),
        (0x117BA, 0x11910),
        (0x117B0, 0x11966),
        (0x68A0, 0x10782, 0x10ED8, 0x10F3A),
        (0x105D4, 0x14510),
        (0x64F8, 0x65AE, 0x6706, 0xDE92, 0xDF46, 0xE082),
        (0xB564, 0xC094, 0xC018, 0xC004),
        (0x14446, 0x286),
    ),
    "xpro2f": (
        (0x115EC, 0x1174E),
        (0x115E2, 0x11738),
        (0x115D8, 0x1178E),
        (0x6604, 0x100FE, 0x10EEC, 0x10F4E),
        (0xFF80, 0x1266E),
        (0x6266, 0x631A, 0x646E, 0xDB18, 0xDBCC, 0xDCFC),
        (0xB0DC, 0xBCA4, 0xBC28, 0xBC14),
        (0x125A2, 0x17B),
    ),
    "xpro2l": (
        (0x1118C, 0x112F2),
        (0x11182, 0x112DC),
        (0x11178, 0x11332),
        (0x66EC, 0xFFAA, 0x1093E, 0x109AA),
        (0xFE08, 0x1246E),
        (0x6350, 0x6404, 0x6556, 0xDA5A, 0xDB0E, 0xDC44),
        (0xB044, 0xBBBC, 0xBB40, 0xBB2C),
        (0x123A2, 0x185),
    ),
    "xpro2n": (
        (0x1118C, 0x112EE),
        (0x11182, 0x112D8),
        (0x11178, 0x1132E),
        (0x66E8, 0x1026E, 0x109DA, 0x10A42),
        (0x100F6, 0x12858),
        (0x634C, 0x6400, 0x6552, 0xDC4C, 0xDCFE, 0xDE30),
        (0xB154, 0xBC94, 0xBC18, 0xBC04),
        (0x1278A, 0x17C),
    ),
    "xpro2o": (
        (0x10560, 0x106C2),
        (0x10556, 0x106AC),
        (0x1054C, 0x10702),
        (0x658C, 0xFC46, 0xFE18, 0xFE7A),
        (0xFAC8, 0x11938),
        (0x61F4, 0x62A8, 0x63F8, 0xD690, 0xD744, 0xD874),
        (0xB0D0, 0xBB1C, 0xBAA0, 0xBA8C),
        (0x1186E, 0x17B),
    ),
    "xpro2s": (
        (0x11454, 0x115B6),
        (0x1144A, 0x115A0),
        (0x11440, 0x115F6),
        (0x69F8, 0x10412, 0x10CDC, 0x10D3E),
        (0x10294, 0x125B4),
        (0x665A, 0x670E, 0x6862, 0xDDD0, 0xDE84, 0xDFB4),
        (0xB450, 0xBF60, 0xBEE4, 0xBED0),
        (0x124EA, 0x17B),
    ),
}

# Millisecond counter, normal / zoom TCM calls and original callee,
# camera preparation interval, sync field and mask. S, L and N limit the
# actual MODE key to A-C. Never widen that guard based on buffer length.
METER = {
    "xpro2c": (0x29C, 0xF628, 0xF690, 0x13D14, 0x110E8, 0x111A0, 0x230, 0x10),
    "xpro2n": (0x3E8, 0xF1B6, 0xF230, 0x11FC8, 0x10AB8, 0x10D50, 0x24D, 1),
    "xpro2s": (0x2A4, 0xF38A, 0xF400, 0x11E30, 0x10DB8, 0x1100C, 0x21E, 0x10),
    "xpro2f": (0x3B4, 0xF0E0, 0xF148, 0x11EA8, 0x10FF4, 0x111AC, 0x245, 1),
    "xpro2o": (0x2C8, 0xEC30, 0xEC98, 0x10DFC, 0xFF2C, 0x10120, 0x21A, 0x10),
    "xpro2l": (0x2BC, 0xF002, 0xF078, 0x11B8C, 0x10A9C, 0x10D48, 0x24C, 0x10),
}


# Radio serializer, camera main-flash callers (first transmission, plus
# alternative hardware paths). Exclude test, remote control and USB.
SHUTTER = {
    "xpro2c": (0x13FB0, 0x110D4, 0x110BE, 0xF8FE),
    "xpro2f": (0x1210C, 0x10FE0, 0x10FCC),
    "xpro2l": (0x11F0C, 0x10A88, 0x10A50, 0xFC70),
    "xpro2n": (0x122F4, 0x10AA4, 0xAC2E, 0x569C, 0x56C8, 0x5732),
    "xpro2o": (0x10FFC, 0xFF18, 0xFEF8),
    "xpro2s": (0x12054, 0x10DA4, 0xAF28, 0x5A80, 0x5AD8, 0x5B46),
}


def size(spec):
    if spec.base + spec.image_size > PROFILE or LIMIT > PAGES:
        raise ValueError("XPro II panel overlaps native flash")
    return LIMIT - spec.base


def install(spec, patches, linear, floor, boost):
    from .trigger_cm0_m4 import _XPRO2_PRESET_LOAD_BL, _t_bl

    name = spec.device_id
    loads, saves, resets, packs, (boot, display), steps, flash, (line, scratch) = SITES[
        name
    ]
    tick, tc1, tc2, take, first, end, sync, mask = METER[name]
    cfg = spec.xpro_settings_base
    controls = ENTRIES
    ttl = TRIGGER_NATIVE_TTL_SPECS[name]
    original = _XPRO2_PRESET_LOAD_BL[name] - 40
    key = spec.xpro_key_cur
    supported = int(linear) | (2 if floor > 90 else 0) | (4 if boost else 0)
    limit = key + supported.bit_count()
    c = name == "xpro2c"
    if tuple(ptr - cfg for i, ptr in enumerate(spec.xpro_unpack_dsts) if i != 1) != (
        -64,
        -48,
        -32,
        -16,
        -112,
        -96,
    ):
        raise ValueError("XPro II group array layout changed")
    if (
        START != PROFILE + 128
        or START + len(CODE) > HELPERS
        or any(not START <= v < START + len(CODE) or v & 1 for v in controls.values())
        or hashlib.sha256(CODE).hexdigest() != SHA256
    ):
        raise ValueError("Invalid XPro II panel")
    serializer, *shutter = SHUTTER[name]
    items = [
        cfg,
        spec.xpro_cfn_cur_addr,
        spec.xpro_fb_addr,
        spec.xpro_cfn_chr_fn,
        spec.xpro_ver_addr - 124,
        spec.pack_fn,
        spec.xpro_unpack_fn,
        spec.xpro_reset_fn,
        spec.xpro_step_fn,
        *(F + x for x in flash),
        F + 0x137B4 if name == "xpro2n" else 0,
        PAGES,
        spec.xpro_unpack_dsts[1],
        supported,
        floor,
        key,
        3 if name in ("xpro2n", "xpro2s", "xpro2l") else 5,
        ttl.stock_brand,
        ttl.norm_off,
        ttl.hss_off,
        R + tick,
        F + first,
        F + end,
        R + sync,
        mask,
        spec.xpro_ch_addr + 4,
        0 if c else R + scratch,
        LIMIT - 20,
    ]
    table = struct.pack("<31I", *items)
    callers = struct.pack("<5I", *(shutter + [0] * (5 - len(shutter))))
    patches.append((LIMIT - 20, b"\xff" * 20, callers, "XPro II camera events"))

    def call(site, before, after):
        va = site + F
        patches.append(
            (
                va,
                _t_bl(va, before),
                _t_bl(va, controls["panel_" + after]),
                "XPro II " + after,
            )
        )

    for site in loads:
        call(site, original, "load")
    for site in saves:
        call(site, original + 60, "save")
    for site in resets:
        call(site, spec.xpro_reset_fn, "reset")
    for i, site in enumerate(packs):
        call(site, spec.pack_fn, "pack" if i else "factory")
    for site in steps:
        call(site, spec.xpro_step_fn, "step")
    for site in (tc1, tc2):
        call(site, F + take, "take")
    call(boot, spec.xpro_unpack_fn, "boot")
    call(display, spec.xpro_ver_addr - 124, "menu")

    a = _T1Asm(HELPERS)
    pending = {
        spec.xpro_cfn_cw_max_addr,
        spec.xpro_cfn_ccw_max_addr,
        spec.xpro_cfn_cw_hook_addr,
        spec.xpro_cfn_ccw_hook_addr,
    }
    for i, (address, before, patched, label) in enumerate(patches):
        if address not in pending:
            continue
        pending.remove(address)
        if address in (spec.xpro_cfn_cw_max_addr, spec.xpro_cfn_ccw_max_addr):
            if len(patched) != 2 or patched[0] != key:
                raise ValueError("XPro II menu limit")
            patches[i] = (
                address,
                before,
                bytes([limit, patched[1]]),
                "XPro II settings cursor",
            )
            continue
        # Native KEY is the final real settings index. Dispatch the new
        # rows before the indexed store. For existing rows re-enter the
        # original KEY dispatcher with all registers and LR intact.
        cw = address == spec.xpro_cfn_cw_hook_addr
        reg = spec.xpro_cfn_cw_cur_reg if cw else 2
        dest = "increase" if cw else "decrease"
        h1, h2 = struct.unpack("<HH", patched)
        delta = ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
        if h1 & 0x400:
            delta -= 1 << 22
        previous = address + 4 + delta
        if _t_bl(address, previous) != patched or not spec.base <= previous < PROFILE:
            raise ValueError("XPro II native dial dispatch")
        patches[i] = (address, before, _t_bl(address, a.pc()), "XPro II " + dest)
        a.cmp_imm(reg, key)
        a.bcc("bhi", dest)
        a.push(0x108)
        a.ldr_lit(3, previous | 1)
        a.emit16(0x9301)
        a.pop(0x108)
        a.label(dest)
        a.mov(0, reg)
        a.bl(controls["panel_toggle"])
        a.pop(0x1F8)
    if pending:
        raise ValueError("XPro II incomplete settings hooks")
    # In each ALL preflight loop, replace the indexed power read and
    # CMP. Preserve live registers and return Z=1 to block the whole move.
    edges = {
        x[1]: x[0] for x in spec.extra_patches if x[1] in ("002a", "02e0502700e05a27")
    }
    inc, dec = edges["002a"] - 2, edges["02e0502700e05a27"] + 34
    if boost:
        previous = next(x for x in patches if x[0] == inc + 2)
        patches.remove(previous)
    for addr, data, direction in (
        (inc, "2a5c002a" if name in ("xpro2c", "xpro2l") else "225c002a", 0),
        (dec, "135cbb42" if name in ("xpro2c", "xpro2n", "xpro2o") else "235cbb42", 1),
    ):
        patches.append(
            (addr, bytes.fromhex(data), _t_bl(addr, a.pc()), "XPro II ALL boundary")
        )
        a.raw(bytes.fromhex(data[:4]))
        a.push(0x11F)
        a.mov(1, 3 if direction else 2)
        a.movs(0, direction)
        a.bl(controls["panel_edge"])
        a.cmp_imm(0, 1)
        a.pop(0x11F)
    # Common screen return. The frame is final, before display I/O.
    patches.append(
        (
            F + line,
            b"\x05\xb0\xf0\xbd",
            _t_bl(F + line, a.pc()),
            "XPro II scene feedback",
        )
    )
    a.bl(controls["panel_banner"])
    a.emit16(0xB005)
    a.emit16(0xBDF0)
    # Both native senders start by saving r4/lr. Restore their pointer
    # loads after observing the frame. Do not replace RF I/O or timing.
    prop = spec.xpro_rf_a9_fn + 2
    patches.append(
        (
            prop,
            bytes.fromhex("064ba924" if c else "094b1b78"),
            _t_bl(prop, a.pc()),
            "XPro II group value and protocol",
        )
    )
    a.push(0x10B)
    a.emit16(0x9B05)  # LR of the property caller
    a.bl(controls["panel_value"])
    a.mov(2, 0)
    a.lsrs(3, 2, 8)
    a.bcc("bne", "skip")
    a.pop(0xB)
    a.ldr_lit(3, R + scratch)
    if c:
        a.movs(4, 0xA9)
    else:
        a.ldrb_imm(3, 3)
    a.pop(0x100)
    a.label("skip")
    a.emit16(0xB004)
    a.pop(0x110)
    # Commit only after the radio routine returns. This BL is below
    # the mute guard and receives the original command in r0.
    short = USB_HID_SPECS[name].d5_fn + (10 if c else 22)
    patches.append(
        (
            short,
            _t_bl(short, F + serializer),
            _t_bl(short, a.pc()),
            "XPro II main flash event",
        )
    )
    a.push(0x101)
    a.bl(F + serializer)
    a.emit16(0x9800)  # preserved command
    a.emit16(0x9903)  # D5 caller LR
    a.bl(controls["panel_fire"])
    a.pop(0x101)
    stubs = a.finish()[0]
    if HELPERS + len(stubs) > LIMIT - 20:
        raise ValueError("XPro II helper region full")
    for va, data, part in (
        (PROFILE, table, "profile"),
        (START, CODE, "controls"),
        (HELPERS, stubs, "calls"),
    ):
        patches.append((va, b"\xff" * len(data), data, "XPro II " + part))
