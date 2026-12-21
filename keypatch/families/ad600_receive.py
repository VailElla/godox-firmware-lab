"""G1 AD600 V2.6 and AD600M V1.9. Only the TTL board has an RX selector."""

from __future__ import annotations

import struct

from common import normalize_options

from families import avr_rx_settings as rx
from families import g1_fri as v
from families import panel_fri as container

LIMIT = 0x10000
STATE = 0x3445
ITEM = 13
SIZES = {"ad600": 960, "ad600m": 224}
BITS = {"unlock_1024": 4, "overdrive_11": 8, "anti_replay": 16, "ui_redesign": 32}


def options_byte(opts):
    return sum(b for k, b in BITS.items() if opts[k])


def detect(mask):
    return {k: bool(mask & b) for k, b in BITS.items()}


def menu(a, ops, rom, fe):
    """Use the second row of page four, without extending the settings array."""
    out = a.emit
    for name, fn, old in (
        ("cfn_up_wrap", v._avr_cpi, ITEM),
        ("cfn_dn_wrap", v._avr_ldi, ITEM - 1),
    ):
        site = fe[name]
        if rom[site : site + 2] != fn(24, old):
            raise ValueError("Unexpected AD600 G1 menu length")
        ops[site] = fn(24, old + 1)
    for direction in ("up", "dn"):
        key = "cfn_val_" + direction
        site = fe[key] + 2
        target = rx.branch(rom, site)
        ops[site] = v._avr_jmp(a.pc)
        out(v._avr_lds(18, fe["cfn_sel_ram"]) + v._avr_cpi(18, ITEM))
        a.breq(direction)
        out(v._avr_jmp(target))
        a.label(direction)
        out(
            v._avr_lds(18, STATE)
            + v._avr_ldi(19, 2)
            + v._avr_eor(18, 19)
            + v._avr_sts(STATE, 18)
        )
        a.rcall("rx_restore")
        out(v._avr_jmp(fe[key + "_exit"]))

    def draw(page, x, text, alt=False):
        for ch in text:
            glyph = 81 if ch == "*" else ord(ch) - 55
            out(v._avr_ldi(20, glyph) + v._avr_ldi(22, x) + v._avr_ldi(24, page))
            out(v._avr_call(fe["draw_char2_fn" if alt else "draw_char_fn"]))
            x -= 6

    site = fe["cfn_disp_hook"]
    target = rx.branch(rom, site)
    ops[site] = v._avr_jmp(a.pc)
    out(v._avr_cpi(25, 4))
    a.breq("four")
    out(v._avr_jmp(target))
    a.label("four")
    draw(3, 114, "TTL")
    out(v._avr_lds(24, fe["cfn_sel_ram"]) + v._avr_cpi(24, ITEM))
    a.breq("choices")
    out(v._avr_ldi(25, 4) + v._avr_jmp(target))
    a.label("choices")
    draw(5, 114, "KEY")
    draw(2, 45, "STD", True)
    draw(1, 45, "AUT")
    out(v._avr_lds(24, STATE) + v._avr_and(24, 24))
    a.breq("auto")
    draw(2, 50, "*", True)
    out(v._avr_ldi(24, 1))
    a.rjmp("select")
    a.label("auto")
    draw(1, 50, "*")
    out(v._avr_ldi(24, 0))
    a.label("select")
    out(v._avr_call(fe["sel_box_fn"]) + v._avr_jmp(fe["cfn_disp_done"]))


def program(spec, rom, mask):
    ttl = spec["id"] == "ad600"
    fe = spec["flash_ext"]
    a = v._AvrAsm(len(rom))
    out = a.emit
    ops = {}
    if ttl:
        rx.persistence(a, ops, rom, fe, STATE, slot=2, allowed=2)
        menu(a, ops, rom, fe)
        rx.receiver(a, ops, rom, spec, mask, fe["rf_match"] + 8, STATE)
    else:
        # AD600M has no E5 path or TTL setting. Intercept manual frames
        # only after the stock address comparison, including ALL.
        site = fe["rf_ok"]
        if rom[site : site + 4] != bytes.fromhex("6d3b09f4"):
            raise ValueError("Unexpected AD600M property switch")
        ops[site] = v._avr_jmp(a.pc)
        rx.manual(a, spec, mask)
        out(v._avr_cpi(22, 0xBD))
        a.brne("not_multi")
        out(v._avr_jmp(site + 4))
        a.label("not_multi")
        out(v._avr_jmp(site + 6))
    # Do not let a Multi property latch the independent OD flag.
    site, old = (0x9EF0, "842fb8dc") if ttl else (0x94B8, "842fbadd")
    if rom[site : site + 4] != bytes.fromhex(old):
        raise ValueError("Unknown AD600 Multi decoder")
    ops[site] = v._avr_call(a.pc)
    out(v._avr_mov(24, 20) + v._avr_cpi(24, 131))
    a.brcs("limit")
    out(
        v._avr_sts(spec["power_spec"]["od11_flag"], 1)
        + v._avr_ldi(24, 255)
        + v._avr_ret()
    )
    a.label("limit")
    out(v._avr_cpi(24, 81))
    a.brcs("decode")
    out(v._avr_ldi(24, 80))
    a.label("decode")
    out(v._avr_jmp(spec["power_spec"]["dec_eep"]["start"]))
    return a.link(), ops


def apply(spec, device, data, key, options):
    opts = normalize_options(device, options)
    base, report = v.apply_spec(spec, device, data, key, options=opts)
    mask = options_byte(opts)
    out = container.install(
        base,
        SIZES[spec["id"]],
        LIMIT,
        mask,
        lambda rom: program(spec, rom, mask),
        report,
    )
    return out, report


def verify(spec, device, data, key, options):
    if len(data) == spec["fri_size"]:
        return v.verify_spec(spec, device, data, key, options=options)
    try:
        size = SIZES[spec["id"]]
        base, mask = container.restore(data, size)
        opts = normalize_options(device, detect(mask) | dict(options or {}))
        if (
            mask != options_byte(opts)
            or container.install(
                base, size, LIMIT, mask, lambda rom: program(spec, rom, mask)
            )
            != data
        ):
            raise ValueError("AD600 controls do not match the chosen build")
    except (ValueError, IndexError, AssertionError, struct.error) as exc:
        return [(False, str(exc))]
    return v.verify_spec(spec, device, base, key, options=opts) + [
        (True, "G1 receive control and range")
    ]
