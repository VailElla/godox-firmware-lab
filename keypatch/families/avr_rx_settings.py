"""Shared G1 Fn storage and receiver policy. No transmitter or screen layout here."""

from __future__ import annotations

import struct

from families import avr_direct as ev
from families import g1_fri as v

LOW = 4
OD = 8


def branch(rom, site, call=False):
    op, lo = struct.unpack_from("<HH", rom, site)
    if op != (0x940E if call else 0x940C):
        raise ValueError(f"Unexpected G1 branch at {site:#x}")
    return lo * 2


def position(pair, base, idx):
    lo, hi = v._avr_neg16(base)
    return (
        v._avr_mov(pair, idx)
        + v._avr_ldi(pair + 1, 0)
        + v._avr_subi(pair, lo)
        + v._avr_sbci(pair + 1, hi)
    )


def persistence(a, ops, rom, fe, state, slot=4, allowed=15):
    """Two tagged EEPROM bytes. Leave existing fields and their save cadence alone."""
    out = a.emit

    def read(index):
        out(v._avr_ldi(22, index) + v._avr_ldi(24, 1) + v._avr_call(fe["ee_rd_fn"]))

    for key in ("load", "save", "reset"):
        site = fe["ee_" + key + "_end"]
        target = branch(rom, site)
        ops[site] = v._avr_jmp(a.pc)
        if key != "save":
            for i in range(12):
                out(v._avr_sts(state + i, 1))
        out(v._avr_push(16))
        if key == "load":
            read(slot)
            out(v._avr_mov(16, 24) + v._avr_andi(24, 0xF0) + v._avr_cpi(24, 0xA0))
            a.brne("previous")
            read(slot + 1)
            out(v._avr_com(24) + v._avr_cp(24, 16))
            a.brne("previous")
            out(v._avr_andi(24, allowed) + v._avr_sts(state, 24))
            a.label("previous")
        else:
            a.rcall("store")
        out(v._avr_pop(16) + v._avr_jmp(target))

    a.label("store")
    out(v._avr_lds(16, state) + v._avr_andi(16, allowed) + v._avr_ori(16, 0xA0))
    for offset in (0, 1):
        read(slot + offset)
        out(v._avr_cp(24, 16))
        a.breq(f"same{offset}")
        out(
            v._avr_mov(20, 16)
            + v._avr_ldi(22, slot + offset)
            + v._avr_ldi(24, 1)
            + v._avr_call(fe["ee_wr_fn"])
        )
        a.label(f"same{offset}")
        if not offset:
            out(v._avr_com(16))
    out(v._avr_ret())


def receiver(a, ops, rom, spec, mask, site, state):
    """Intercept only frames that already passed the device's group selector."""
    profile, energy = ev.RX[spec["id"]]
    saved = ev.saved_profile(spec, bool(mask & 16))
    original = branch(rom, site, True)
    out = a.emit
    a.label("rx_restore")
    out(v._avr_lds(19, saved) + v._avr_and(19, 19))
    a.breq("restore_energy")
    out(v._avr_inc(19) + v._avr_sts(profile, 19) + v._avr_sts(saved, 1))
    a.label("restore_energy")
    out(v._avr_lds(19, state + 9) + v._avr_and(19, 19))
    a.breq("restored")
    # State + 9 stores slot + 1, not a boolean. A user may change groups
    # between the last directed E5 and returning to standard reception.
    out(v._avr_push(30) + v._avr_push(31) + position(30, energy - 1, 19))
    out(v._avr_lds(19, state + 8) + v._avr_st_z(19) + v._avr_sts(state + 9, 1))
    out(v._avr_pop(31) + v._avr_pop(30))
    a.label("restored")
    out(v._avr_ret())
    ops[site] = v._avr_call(a.pc)
    out(v._avr_cpi(22, 0xE5))
    a.brne("rx_main")
    out(v._avr_lds(19, state) + v._avr_sbrc(19, 1))
    out(v._avr_ret())
    out(v._avr_cpi(24, 80))
    a.brne("rx_direct")
    a.rjmp("rx_native")
    a.label("rx_direct")
    # GR in the receiver RAM selects the local meter slot. The 16 radio
    # addresses are matched before this code, independently of that slot.
    fe = spec["flash_ext"]
    if spec["id"] == "ad600":
        group, stop = spec["power_spec"]["dial_up"]["gr_ram"], 6
    else:
        group, stop = fe["gr_ram"], 4 if fe["gr_1based"] else 5
    out(v._avr_push(18) + v._avr_lds(18, group))
    out(v._avr_cpi(18, stop))
    a.brcs("rx_in_range")
    out(v._avr_pop(18) + v._avr_ret())
    a.label("rx_in_range")
    out(v._avr_inc(18) + v._avr_lds(19, state + 9) + v._avr_cp(18, 19))
    a.breq("rx_remembered")
    a.rcall("rx_restore")
    out(v._avr_sts(state + 9, 18) + v._avr_push(30) + v._avr_push(31))
    out(position(30, energy - 1, 18) + v._avr_ldd_z(19) + v._avr_sts(state + 8, 19))
    out(v._avr_pop(31) + v._avr_pop(30))
    a.label("rx_remembered")
    out(v._avr_pop(18))
    a.rjmp("rx_native")
    a.label("rx_main")
    out(v._avr_cpi(22, 0xB9))
    # X3 Pro S HSS sends broadcast C0=1 *after* the directed E5.
    # Let the existing handler switch the profile without restoring
    # the preceding B9 energy. Only another B9 or an explicit change of
    # receive mode ends the directed assignment.
    a.brne("rx_manual")
    a.rcall("rx_restore")
    a.rjmp("rx_native")
    a.label("rx_manual")
    manual(a, spec, mask)
    out(v._avr_jmp(original))


def manual(a, spec, mask):
    """Clamp a valid BC command to this build. Keep OFF and unsupported codes dark."""
    out = a.emit
    limit = 100 if mask & LOW else 80 if spec["power_spec"]["is_ad600"] else 70
    out(v._avr_cpi(22, 0xBC))
    a.brne("rx_native")
    out(v._avr_cpi(20, limit + 1))
    a.brcs("rx_native")
    out(v._avr_cpi(20, 131))
    a.brcc("rx_special")
    out(v._avr_ldi(20, limit))
    a.rjmp("rx_native")
    a.label("rx_special")
    out(v._avr_cpi(20, 254))
    if mask & OD:
        a.breq("rx_native")
    else:
        a.brne("rx_off")
        out(v._avr_ldi(20, 0))
        a.rjmp("rx_native")
    a.label("rx_off")
    out(v._avr_sts(spec["power_spec"]["od11_flag"], 1) + v._avr_ldi(20, 255))
    a.label("rx_native")
