"""Attach local step editing and playback to an enabled X3 LED page."""

from __future__ import annotations

import hashlib
import struct
from typing import NamedTuple

import x3_preset

from . import x3_family as family
from .shoot_x3 import _clock
from .x3_program_code import MODULES

F = 0x08000000
PROFILE = 0x080F5B60
STATE = 0x2005FE00
ENTRIES, BLOCKS = MODULES["x3"]
SPACE = ((0x080EFB40, 0x080F0000), (0x080F1880, 0x080F2000), (0x080F5BE0, 0x080F6000))


class Sites(NamedTuple):
    init: int
    lv_init: int
    poll: int
    previous: int


SITES = {
    "x3c": Sites(0x33E90, 0x2C924, 0x3431E, 0x5D64),
    "x3s": Sites(0x33D72, 0x2C80C, 0x341FE, 0x5D68),
    "x3f": Sites(0x33D72, 0x2C80C, 0x341FE, 0x5D68),
    "x3n": Sites(0x33D72, 0x2C80C, 0x341FE, 0x5D68),
    "x3o": Sites(0x33D2E, 0x2C7C8, 0x341BA, 0x5D64),
    "x3l": Sites(0x33DD2, 0x2C86C, 0x3425E, 0x5D68),
}


def _branch(src, dst, link):
    a = family._Asm(src)
    (a.bl if link else a.b_w)(dst)
    return a.build()


DIAL = {
    "x3c": (0x15398, 0x19186),
    "x3s": (0x15280, 0x1906E),
    "x3f": (0x15280, 0x1906E),
    "x3n": (0x15280, 0x1906E),
    "x3o": (0x15248, 0x1902A),
    "x3l": (0x152D4, 0x190C2),
}


def _regions(spec, image):
    s = spec
    start = s.led_inj_base - s.base
    if image[start : start + 4] != bytes.fromhex("0e2901d1"):
        if any(
            image[addr - s.base : addr - s.base + len(code)] != b"\xff" * len(code)
            for addr, _, code in BLOCKS
        ):
            raise ValueError("Unexpected X3 program without LED page")
        return
    site = SITES[s.device_id]
    # The layout moves with installed menu tiles. Only inspect the known
    # tail of the LED constructor, never a matching string in another page.
    section = image[start : start + 0xB40]
    signature = bytes.fromhex("04b0f8bdf8b586b0")
    if section.count(signature) != 1:
        raise ValueError("X3 LED constructor boundary")
    mount = s.led_inj_base + section.index(signature) - 4
    if not s.led_inj_base + 0x380 <= mount < s.led_inj_base + 0x500:
        raise ValueError("Unexpected LED page geometry")
    if family.LED_GRP_WIRES not in (
        (80, 10, 11, 12, 13, 14, 15, 1, 2, 3),
        (80, 10, 11, 12, 13, 14, 15, *range(10)),
    ):
        raise ValueError("Unsupported X3 group order")
    cfg = x3_preset._X3_PRESET_MODELS[s.device_id]
    rebuild = cfg["enc_hook"] - 0x1E
    words = (
        mount + 9,
        F + site.lv_init + 1,
        F + site.previous + 1,
        s.send_prop + 1,
        s.send_short + 1,
        s.obj_card_fn + 1,
        s.lbl_create_fn + 1,
        s.lv_label_set_text + 1,
        s.lv_obj_set_bg_color + 1,
        s.lv_obj_set_bg_opa + 1,
        s.lv_obj_set_radius + 1,
        s.lv_obj_add_event_cb + 1,
        s.lv_obj_add_flag + 1,
        s.lv_obj_clear_flag + 1,
        s.lv_obj_is_valid + 1,
        s.lv_label_set_text + 0x188D,
        s.font_en_addr,
        s.ui_busy_ram,
        s.led_state_ram,
        s.prearm_flag_ram,
        s.tx_gate_ram,
        s.channel_ram,
        s.id_ram,
        s.key_on_flag_ram,
        _clock(s.device_id),
        family.LED_GRP_COUNT,
        s.lv_obj_set_border_width + 1,
        cfg["lv_group_add_obj"] + 1,
        cfg["enc_grp_ptr"],
        rebuild + 1,
        cfg["lv_group_add_obj"] + 0x215,
        int(family.detect_usb_trigger_from_image(s, image)),
    )
    profile = struct.pack("<32I", *words)
    yield PROFILE, b"\xff" * len(profile), profile, "layout"
    for (addr, digest, code), (lo, hi) in zip(BLOCKS, SPACE, strict=True):
        if (
            addr != lo
            or not code
            or addr + len(code) > hi
            or hashlib.sha256(code).hexdigest() != digest
        ):
            raise ValueError("X3 LED program bounds")
        yield addr, b"\xff" * len(code), code, "program"
    for src, old, key in (
        (F + site.init, F + site.lv_init, "reset"),
        (F + site.poll, F + site.previous, "service"),
        (mount, mount + 8, "mount"),
        *((F + k, rebuild, "encoder") for k in DIAL[s.device_id]),
        (s.hotshoe_fire + 0x44, s.send_short, "sent"),
        (
            s.hotshoe_fire + (0xE4 if s.device_id == "x3o" else 0xE6),
            s.send_short,
            "sent",
        ),
    ):
        dst = ENTRIES["seq_" + key]
        if dst & 1 or not any(a <= dst < a + len(b) for a, _, b in BLOCKS):
            raise ValueError("X3 program destination")
        link = src != F + DIAL[s.device_id][1]
        yield src, _branch(src, old, link), _branch(src, dst, link), key


def transform(spec, image, log=None):
    installed = log is None
    if len(image) != spec.image_size:
        raise ValueError("Wrong X3 program image")
    out = bytearray(image)
    for addr, old, new, kind in _regions(spec, image):
        off = addr - spec.base
        if installed:
            old, new = new, old
        if off < 0 or len(old) != len(new) or out[off : off + len(old)] != old:
            raise ValueError(f"X3 program {kind} mismatch {addr:#x}")
        out[off : off + len(old)] = new
        if log is not None:
            log.append(
                {
                    "addr": addr,
                    "offset": off,
                    "before": old[:8].hex(),
                    "after": new[:8].hex(),
                    "desc": "X3 LED sequence " + kind,
                }
            )
    return bytes(out)


def apply(spec, image, log):
    return transform(spec, image, log), log
