"""Runtime power and completed-shot controls for pinned X3 Pro images."""

from __future__ import annotations

import hashlib
import struct
from typing import NamedTuple

import x3pro_native_ttl as ttl

from . import x3pro_family as family
from .shoot_x3 import _clock
from .x3pro_layout import LAYOUTS
from .x3pro_panel_code import CODE, ENTRIES, SHA256, START

F = 0x08000000
PROFILE = 0x081E2000
END = 0x081E6000
STATE = 0x20183100
SAVED = 0x20000E12
SET = PROFILE + 128
QUEUE = SET + 8


class Sites(NamedTuple):
    step: int
    draw: int
    click: int
    drag: int
    adjust: tuple[int, ...]
    all_groups: tuple[int, ...]
    unpack: tuple[int, ...]
    factory: tuple[int, ...]
    fire: int
    fast: int
    finish: int


# Every address here is relative to FLASH, including the native STEP
# vtable. Two parallel UI paths and all observed reset paths are covered.
SITES = {
    "x3pro": Sites(
        0xBE744,
        0x9F86E,
        0x8FF6C,
        0x8FFA4,
        (0x28EA2, 0x297F0, 0x2C000, 0x2C0C0),
        (0x28BD4, 0x29586),
        (0x241FA, 0x2425C),
        (0x241E8, 0x2424C, 0x24F1E, 0x285B2, 0x8477A),
        0x254BC,
        0x25450,
        0x2ECB4,
    ),
    "x3pros": Sites(
        0xBB930,
        0x9D102,
        0x8D7F4,
        0x8D82C,
        (0x28F2A, 0x29868, 0x2C09C, 0x2C15C),
        (0x28C5E, 0x295FE),
        (0x2418E, 0x241F0),
        (0x2417C, 0x241E0, 0x24EB2, 0x28656, 0x82066),
        0x25478,
        0x25400,
        0x2ED34,
    ),
    "x3pron": Sites(
        0xBBDF8,
        0x9D4AA,
        0x8DB70,
        0x8DBA8,
        (0x2853A, 0x28E70, 0x2BFD0, 0x2C090),
        (0x28244, 0x28B9E),
        (0x24192, 0x241F4),
        (0x24180, 0x241E4, 0x24EB6, 0x29836, 0x82306),
        0x2548E,
        0x25416,
        0x2EC88,
    ),
    "x3prof": Sites(
        0xBB870,
        0x9CFBA,
        0x8D6A8,
        0x8D6E0,
        (0x28EC8, 0x29848, 0x2C078, 0x2C138),
        (0x28BFC, 0x295DA),
        (0x24186, 0x241E8),
        (0x24174, 0x241D8, 0x24EAA, 0x2860A, 0x81FF2),
        0x25470,
        0x253F8,
        0x2ECD0,
    ),
    "x3proo": Sites(
        0xBB884,
        0x9D05A,
        0x8D758,
        0x8D790,
        (0x28EE2, 0x29820, 0x2C024, 0x2C0E4),
        (0x28C16, 0x295B6),
        (0x2418E, 0x241F0),
        (0x2417C, 0x241E0, 0x24EB2, 0x2860E, 0x81FB2),
        0x25490,
        0x25418,
        0x2EC78,
    ),
}


def _branch(src, dst, call=False):
    a = family._Asm(src)
    (a.bl if call else a.b_w)(dst)
    return a.build()


def _radio(spec, original):
    # The existing radio adapter has a different entry point in each
    # build. Save only the destination, never a copy of the adapter.
    a, b = struct.unpack("<HH", original)
    offset = ((a & 0x3FF) << 12) | ((b & 0x7FF) << 1)
    dst = spec.tx4 + 4 + offset
    if (
        not spec.inj_base <= dst < spec.inj_base + spec.inj_size
        or _branch(spec.tx4, dst) != original
    ):
        raise ValueError("X3 Pro radio adapter mismatch")
    return dst


def _parts(spec, image, radio):
    e = spec.extras
    d = spec.device_id
    ui = LAYOUTS[d]
    s = SITES[d]
    n = ttl.get_spec(d)
    if not spec.inj_base <= radio < spec.inj_base + spec.inj_size or radio & 1:
        raise ValueError("Invalid X3 Pro adapter offset")
    mode = ttl.NTTL_INJ_BASE - spec.base
    linear = image[mode : mode + 4] == ttl.NTTL_MAGIC
    low, od = family._detect_power_ext(spec, image)
    _, _, limit, _, boost = family._resolve_x3pro_power_opts(low, od)
    if (
        START != PROFILE + 256
        or START + len(CODE) > END
        or hashlib.sha256(CODE).hexdigest() != SHA256
    ):
        raise ValueError("Invalid X3 Pro controls")
    if any(not START <= x < START + len(CODE) or x & 1 for x in ENTRIES.values()):
        raise ValueError("Invalid X3 Pro entry point")
    if (
        ui.size != len(image)
        or e.g_groups + 0x100 != e.g_sys_cfg
        or ui.vtable + 8 >= PROFILE
        or e.g_groups != 0x20001644 + ui.ram_shift
    ):
        raise ValueError("Unexpected group layout")
    factory = e.default_lang_store - 88
    all_fn = e.pwr_all_top - 56
    setter = e.sgp_cmp - 92
    targets = [
        F + s.draw,
        F + s.click,
        F + s.drag,
        ui.hal,
        ui.draw_text,
        ui.invalidate,
        e.g_sys_cfg,
        e.g_groups,
        e.unpack_settings,
        factory,
        e.pwr_adj,
        all_fn,
        SET,
        radio,
        QUEUE,
        spec.tx_buf,
        n.rf_mute_ram,
        F + s.finish,
        n.send_short_fn,
        n.spi_rx_fn,
        n.tcm_en_base_ram,
        n.tcm_conv_fn,
        n.rx_hss_ram,
        ttl.TTL_PROTO_RAM if linear else 0,
        limit,
        int(boost),
        3 if ui.n_encoder else 5,
        _clock(d),
        ui.modal,
        ui.drawer,
        SAVED,
        e.preset_apply,
    ]
    table = struct.pack("<32I", *targets)
    parts = []

    def put(addr, old, new, label):
        if len(old) != len(new) or not spec.base <= addr <= END - len(old):
            raise ValueError(f"Invalid X3 Pro site {label}")
        parts.append((addr, old, new, label))

    def blank(addr, body, label):
        put(addr, b"\xff" * len(body), body, label)

    def entry(key):
        return ENTRIES["panel_" + key]

    def point(addr, old, key):
        put(addr, struct.pack("<I", old | 1), struct.pack("<I", entry(key) | 1), key)

    def call(site, old, key, link=True):
        src = F + site
        put(src, _branch(src, old, link), _branch(src, entry(key), link), key)

    for key, where, address, data in (
        ("set", SET, setter, "30b50546"),
        ("queue", QUEUE, spec.rf_enq, "30b40024"),
    ):
        prior = bytes.fromhex(data)
        blank(where, prior + _branch(where + 4, address + 4), key + " return")
        put(address, prior, _branch(address, entry(key)), key)
    blank(PROFILE, table, "profile")
    blank(START, CODE, "controls")
    point(F + s.step + 8, F + s.draw, "step_screen")
    point(F + s.step + 24, F + s.click, "click")
    point(F + s.step + 28, F + s.drag, "drag")
    point(ui.vtable + 8, F + s.draw, "main_screen")
    for index, site in enumerate(s.adjust):
        call(site, e.pwr_adj, "adjust", index >= 2)
    for site in s.all_groups:
        call(site, all_fn, "all", False)
    for site in s.unpack:
        call(site, e.unpack_settings, "boot")
    for site in s.factory:
        call(site, factory, "reset")
    call(s.fire, n.send_short_fn, "fire")
    call(s.fast, F + s.finish, "fast")
    call(spec.tx4 - F, radio, "transmit", False)
    for fn, old, key in (
        (e.preset_apply - 0x1A4, "30b4164d", "reconcile"),
        (n.tcm_caller_fn, "0b4bdb78", "take"),
    ):
        put(fn, bytes.fromhex(old), _branch(fn, entry(key)), key)
    return parts


def install(spec, image, log):
    off = spec.tx4 - spec.base
    parts = _parts(spec, image, _radio(spec, image[off : off + 4]))
    buf = bytearray(image)
    for addr, before, after, key in parts:
        off = addr - spec.base
        if buf[off : off + len(before)] != before:
            raise ValueError(f"X3 Pro controls conflict 0x{addr:08x} {key}")
        buf[off : off + len(after)] = after
        log.append(
            {
                "addr": addr,
                "offset": off,
                "before": before[:4].hex(),
                "after": after[:4].hex(),
                "desc": f"X3 Pro runtime {key}",
            }
        )
    return bytes(buf)


def restore(spec, image):
    if len(image) != spec.image_size:
        return image, [(False, "X3 Pro image size")]
    try:
        radio = struct.unpack_from("<I", image, PROFILE - spec.base + 13 * 4)[0]
        parts = _parts(spec, image, radio)
    except (ValueError, struct.error, AssertionError) as exc:
        return image, [(False, f"X3 Pro controls: {exc}")]
    buf = bytearray(image)
    result = []
    for addr, before, after, key in parts:
        off = addr - spec.base
        valid = buf[off : off + len(after)] == after
        result.append((valid, f"X3 Pro runtime {key} 0x{addr:08X}"))
        if valid:
            buf[off : off + len(before)] = before
    return bytes(buf), result
