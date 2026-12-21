"""Independent protocol and remote power choices on 168 x 96 speedlights.

All font bytes are obtained at build time from the device's own pinned input.
Only the existing two-page draw routines are replaced. No external font,
additional RAM buffer, extra settings page or change to payload size.
"""

from __future__ import annotations

import hashlib
import struct

from . import speedlite_menu_code as blob
from .dot_font import pack_columns

BASE = 0x08003000
FLAG = 15
TX, RX, LOW, OD = 1, 2, 4, 8
FONT_LENGTH = 79 * 17 + 42 * 33
FONT_SHA256 = "24dc52b2b126405204e333855413ad2a3bf5773b6579a58f16d7e30664674972"


def word(rom, va):
    return struct.unpack_from("<I", rom, va - BASE)[0]


def pack_font(table):
    if len(table) != FONT_LENGTH or hashlib.sha256(table).hexdigest() != FONT_SHA256:
        raise ValueError("Unexpected 168x96 font bank")
    return pack_columns(table, [17] * 79 + [33] * 42)


def _text(s, n):
    if len(s) > n:
        raise ValueError("Label does not fit")
    return bytes(254 if ch == " " else ord(ch) - 55 for ch in s).ljust(n, b"\xff")


def rows(mask):
    for bit, title, off, on in (
        (TX, "TTL TX", "STD", "LIN"),
        (RX, "TTL RX", "AUTO", "STD"),
        (LOW, "LOW", "OFF", "ON"),
        (OD, "OD", "OFF", "ON"),
    ):
        if mask & bit:
            yield bytes([bit]) + _text(title, 7) + _text(off, 4) + _text(on, 4)


def draw_sites(spec, ext):
    draw = spec["draw_glyph16"]
    yield draw, 0, 79, "ffb5100181b01018"
    yield draw - 80, 0, 79, "f0b5844610011718"
    yield ext["bold_gr_fn"], 72, 7, "f0b58e4684460023"
    yield draw - 436, 79, 21, "f0b5844650011718"
    yield draw - 356, 100, 21, "f0b5844650011718"


def create(spec, rom, dm, ext, mask, rx, bl):
    raw = lambda va, n: rom[va - BASE : va - BASE + n]
    draw = spec["draw_glyph16"]
    font = word(rom, draw + 96)
    start = (font + 3) & ~3
    data, dict_off = pack_font(raw(font, FONT_LENGTH))
    if hashlib.sha256(blob.CODE).hexdigest() != blob.SHA256:
        raise ValueError("Speedlight menu digest mismatch")
    code = bytearray(blob.CODE)
    loc = {name: start + v for name, v in blob.OFFSETS.items()}
    packed = start + len(code)
    if packed + len(data) > font + FONT_LENGTH:
        raise ValueError("Menu and column data do not fit")
    refs = {
        draw - 8: 0,
        draw + 96: 0,
        draw - 364: 79 * 17,
        draw - 284: 79 * 17 + 21 * 33,
        ext["bold_gr_fn"] + 72: 72 * 17,
    }
    if any(word(rom, a) != font + b for a, b in refs.items()):
        raise ValueError("Unexpected glyph pointers")
    if any(
        font <= w < font + FONT_LENGTH and BASE + n * 4 not in refs
        for n, (w,) in enumerate(struct.iter_unpack("<I", rom[: len(rom) & ~3]))
    ):
        raise ValueError("Unexpected external reference to compressed glyphs")

    controls = tuple(rows(mask))
    flags = spec["settings_base"] + FLAG
    tx = ext["rf_tx_a9"]
    first = ext["opt_idx"] + 2
    policy = {
        "screen": dm["fb_addr"],
        "fb": dm["fb_addr"],
        "font": packed,
        "dict": packed + dict_off,
        "draw": draw | 1,
        "index": spec["cfn_idx_ram"],
        "edit": spec["val_edit_ram"],
        "maxima": spec["cfn_max_table_addr"],
        "first": first,
        "count": len(controls),
        "flags": flags,
        "live": flags,
        "telemetry": 0x200000FA,
        "delta": 14 - ext["opt_idx"],
        "fifo": word(rom, tx + 28),
        "rx": rx | 1,
        "latch": 0x200000FC,
        "features": mask,
        "visible": mask,
    }
    st = ext["tx_diff_st_site"] - 2
    if raw(st + 1, 1) != b"\x48" or raw(st + 3, 1) != b"\x30":
        raise ValueError("Unexpected TX cache pointer")
    cache = word(rom, ((st + 4) & ~3) + 4 * raw(st, 1)[0]) + ext["tx_cache_off"]
    policy.update(
        status_modes=ext["sa_gmode"],
        status_values=ext["sa_gpwr"],
        cache=cache,
        slots=4 if ext["is_canon"] else 3,
        out=0x200000FC,
        role=spec["cfn_idx_ram"] + 1,
        user=flags,
        adjust=dm["step_start"] | 1,
        modes=ext["sa_gmode"],
        values=ext["sa_gpwr"],
        all=ext["step_all"] | 1,
    )
    for name, value in policy.items():
        struct.pack_into("<I", code, blob.OFFSETS["cfg_" + name], value)
    off = blob.OFFSETS["cfg_rows"]
    code[off : off + len(controls) * 16] = b"".join(controls)
    inc, dec = ext["inc_wrap"] - 34, ext["dec_wrap"] - 32
    if raw(inc, 2) not in (b"\x0a\x78", b"\x11\x78") or raw(inc + 3, 1) != b"\x4d":
        raise ValueError("Unexpected increment lookup")
    if (
        word(rom, ((inc + 6) & ~3) + 4 * raw(inc + 2, 1)[0])
        != spec["cfn_max_table_addr"]
    ):
        raise ValueError("Unexpected C.Fn maxima")
    if raw(dec, 4).hex() not in ("1178435c", "10780b5c", "1078395c", "0a78835c"):
        raise ValueError("Unexpected decrement lookup")
    for name, at in (("inc_idx", inc), ("dec_idx", dec), ("dec_value", dec + 2)):
        index = blob.OFFSETS["op_" + name]
        code[index : index + 2] = raw(at, 2)
    if (
        raw(tx, 6) != bytes.fromhex("10b5a924054b")
        or raw(ext["hdr_end"] + 1, 3) != b"\x48\x61\x24"
    ):
        raise ValueError("Unexpected TX or menu site")
    if raw(ext["cfn_entry"] + 4, 2) != b"\x8b\xb0":
        raise ValueError("Unexpected menu frame")
    patches = []

    def put(addr, bs, description):
        patches.append((addr, raw(addr, len(bs)), bytes(bs), description))

    put(
        start,
        code + data,
        "C.Fn protocol and range settings with lossless column dictionary",
    )
    for addr, index, count, sig in draw_sites(spec, ext):
        if raw(addr, 8).hex() != sig:
            raise ValueError(f"Unexpected draw entry at {addr:#x}")
        thunk = bytearray(b"\x10\xb5")
        if addr != draw:
            thunk += b"\x00\x23"
        if index:
            thunk += bytes([index, 0x32])
        thunk += bl(addr + len(thunk), loc["render"]) + b"\x10\xbd"
        put(addr, thunk, "Draw native two-page columns")
    for addr, name in [
        (inc, "inc"),
        (dec, "dec"),
        (ext["hdr_end"], "menu"),
        (tx + 2, "send"),
    ]:
        put(addr, bl(addr, loc[name]), "C.Fn " + name)
    if mask & (LOW | OD):
        from .cm0_speedlite import _dec_bl

        total = auxiliary = 0
        for i in range(0, len(rom) - 4, 2):
            if rom[i + 1] & 0xF8 != 0xF0 or rom[i + 3] & 0xF8 != 0xF8:
                continue
            addr = BASE + i
            if ext["step_all"] <= addr < ext["sa_lit0"]:
                continue
            target = _dec_bl(rom, addr)
            if target in (dm["step_start"], ext["step_all"]):
                if (
                    target == dm["step_start"]
                    and b"\x03\x22\x21\x78" in rom[i - 6 : i]
                    and rom[i + 4 : i + 6] == b"\x20\x70"
                ):
                    # V1 Pro has two direct writes to its separate local
                    # fill-head value. They do not index the TX table.
                    auxiliary += 1
                    continue
                label = "step" if target == dm["step_start"] else "together"
                put(addr, bl(addr, loc[label]), "Respect TX range on " + label)
                total += 1
        if total != 13 or auxiliary != (2 if ext["fs0f_kind"] == "pro" else 0):
            raise ValueError(f"Unexpected number of remote adjusters: {total}")
    return patches, loc, first + len(controls) - 1
