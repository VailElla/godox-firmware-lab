"""HSS timer curves shared by M and TTL on the older hotshoe lights."""

from __future__ import annotations

import struct


def ramp(word, count):
    """Keep the period, interpolate compare over the flat low end only."""
    compare = word & 255
    if not 10 <= compare <= 100:
        raise ValueError(f"unexpected low HSS compare {compare}")
    # Preserve the first calibrated point. Allow ~20% less compare per
    # extra stop. Command spacing is experimental, not photometric EV.
    return [word - (compare * (count - i) + 25) // 50 for i in range(count)]


def dotmatrix(rom, base, sites):
    for bank in range(1 + int(sites["is_dual"])):
        va = sites["t101b"] + bank * 202
        words = struct.unpack_from("<101H", rom, va - base)
        # V860III has a flat range through 1/128. V1 and V1 Pro have
        # separate 1/256 values. Only the lower 20/30 entries change.
        count = 30 if words[0] == words[30] else 20
        if len(set(words[: count + 1])) != 1 or words[0] not in (0x3220, 0x5036, 0x5028, 0x2821):
            raise ValueError("unrecognised HSS bank")
        data = struct.pack(f"<{count}H", *ramp(words[0], count))
        yield va, rom[va - base : va - base + len(data)], data, "HSS low compare, unchanged period"


def verify_dotmatrix(patched, original, base, sites, make_uc):
    """Execute the indexed HSS lookup, including the V1-C bank selector."""
    from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

    dual = sites["is_dual"]
    if dual:
        entry, stop, result = 0x0800A7D2, 0x0800A7F4, UC_ARM_REG_R1
    else:
        seq = bytes.fromhex("0a49094809786422405c0949101ac0b2087008494000085a")
        if patched.count(seq) != 1:
            return False, "HSS lookup sequence changed"
        entry = base + patched.index(seq)
        stop, result = entry + len(seq), UC_ARM_REG_R0

    def literal(a):
        pointer = ((a + 4) & ~3) + 4 * patched[a - base]
        return struct.unpack_from("<I", patched, pointer - base)[0]

    u = make_uc(patched)
    ok = True
    for bank in range(1 + int(dual)):
        if dual:
            u.mem_write(literal(entry + 18), bytes([bank]))
        va = sites["t101b"] + bank * 202
        native = struct.unpack_from("<101H", original, va - base)
        count = 30 if native[0] == native[30] else 20
        got = []
        for i in range(101):
            u.mem_write(literal(entry), b"\x01")
            u.mem_write(literal(entry + 2) + 1, bytes([100 - i]))
            u.emu_start(entry | 1, stop, count=50)
            ok &= u.reg_read(UC_ARM_REG_PC) == stop
            got.append(u.reg_read(result))
        ok &= got[count:] == list(native[count:])
        ok &= got[0] < got[10] < got[20]
        ok &= all(got[i] <= got[i + 1] and got[i] >> 8 == native[i] >> 8 for i in range(count))
    return ok, "HSS M: 101 timer commands per bank and unchanged upper curve"


# (first instruction after the call to Helper22, HW_MP and T101 literal
# displacements).  C/N share the last LDRH with the TTL path.  All other
# models have two paths (local and group), each with an inline bounds check.
_COMPACT = {
    "tt350c": ((0x6746, 0x26, 0x17),),
    "v350c": ((0x67BA, 0x26, 0x17),),
    "tt350n": ((0x5BB0, 0x1D, 0x1B),),
    "v350n": ((0x5C14, 0x1D, 0x1B),),
    "tt350s": ((0x63E4, 0x25, 0x19), (0xC76E, 0x19, 0x12)),
    "v350s": ((0x6480, 0x25, 0x19), (0xC956, 0x19, 0x12)),
    "tt350f": ((0x6264, 0x27, 0x1D), (0xC6F4, 0x18, 0x12)),
    "v350f": ((0x629C, 0x27, 0x1D), (0xC8A0, 0x18, 0x12)),
    "tt350o": ((0x645A, 0x29, 0x1E), (0xCC58, 0x18, 0x12)),
    "v350o": ((0x649A, 0x29, 0x1E), (0xCE2C, 0x18, 0x12)),
    "tt350p": ((0x6250, 0x23, 0x1A), (0xCF1C, 0x19, 0x13)),
}


def compact_display(model, entry):
    # During a local/RX redraw, HSS (bit 4) writes 1/16 into BOTH the
    # editable power and its display base. Leave the normal bounds checks.
    if model.endswith("c"):
        offset, old = 28, "31552955"
    else:
        offset, old = 30 if model.endswith("n") else 34, "30552855"
    return (
        entry + offset,
        bytes.fromhex(old),
        bytes.fromhex("00bf00bf"),
        "HSS: retain M power across redraw",
    )


def compact(model, patches, ee_save=0):
    """Extend only the flat low end. Leave the thermal index at 0..21."""
    from families.cm0_dfuse import t_bl, t_ldr_lit, t_ldrb_imm

    sites = _COMPACT[model]
    # Helper22 returns the clamped M22 index in r0, and the extended
    # 0..30 index at [r2 + offset]. The lowest ten M22 entries are 0x2814.
    # Keep period 40, use compare 11..19 below index 18 (HW minimum 10).
    lookup = bytes.fromhex("2c39 085a")  # T101 - 44 = M22
    adjust = t_ldrb_imm(1, 2, 4 if model == "tt350p" else 1)
    adjust += bytes.fromhex("4908 0939 00d2 4018")  # delta = (full >> 1) - 9; add if negative
    short = len(sites) == 1
    if short:
        helper = lookup + adjust + bytes.fromhex("7047")
        i = next(i for i, p in enumerate(patches) if p[0] == ee_save)
        va, old, new, label = patches[i]
        if not new.endswith(b"\x00\xbf" * (len(helper) // 2)):
            raise ValueError("missing EE_Save padding for HSS")
        target = va + len(new) - len(helper)
        patches[i] = va, old, new[: -len(helper)] + helper, label + " + HSS lookup"

    for offset, hw, t101 in sites:
        va = 0x08000000 + offset
        if short:
            old = bytes.fromhex(f"{hw:02x}48 {t101:02x}49 0078 4000 2c39 085a")
        else:
            old = bytes.fromhex(
                f"{hw:02x}48 0178 1529 01d9 1521 0170 0806 {t101:02x}49 c00d 2c39 085a"
            )
        lit = ((va + (2 if short else 14) + 4) & ~3) + 4 * t101
        code = bytes.fromhex("4000") + t_ldr_lit(1, va + 2, lit)
        code += t_bl(va + 4, target) if short else lookup + adjust
        code += bytes.fromhex("00e0 085a")  # bypass shared LDRH for M only
        patches.append((va, old, code, "HSS M: extended compare, stock period and thermal index"))


def verify_compact(model, patched, base, make_uc, hw, unlocked, *, stock=None):
    from unicorn.arm_const import (
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_R1,
        UC_ARM_REG_R3,
    )

    sites = _COMPACT[model]
    short = len(sites) == 1
    ok = True
    mu = make_uc(patched)
    reference = make_uc(stock) if stock is not None else None
    for offset, _, t101 in sites:
        va = 0x08000000 + offset
        end = va + (12 if short else 22)
        lit = ((va + (2 if short else 14) + 4) & ~3) + 4 * t101
        table = struct.unpack_from("<I", patched, lit - base)[0] - 44
        pairs = struct.unpack_from("<22H", patched, table - base)
        ok &= pairs[:10] == (0x2814,) * 10
        for down in range(31 if unlocked else 22):
            ui = (down * 8) // 3 if model.endswith("c") else down * 2
            mu.reg_write(UC_ARM_REG_R3, 0x200000A8)
            mu.reg_write(UC_ARM_REG_R0, ui)
            mu.emu_start((va - 4) | 1, end, count=70)
            idx = max(0, 21 - down)
            want = pairs[idx]
            if unlocked and down > 12:
                want = 0x2814 - (down - 11) // 2
            if reference is not None:
                # When neither power extension was compiled, this is still
                # the stock converter, including its rounding and scratch registers.
                reference.reg_write(UC_ARM_REG_R3, 0x200000A8)
                reference.reg_write(UC_ARM_REG_R0, ui)
                reference.emu_start((va - 4) | 1, end, count=70)
                ok &= reference.reg_read(UC_ARM_REG_PC) == mu.reg_read(UC_ARM_REG_PC) == end
                ok &= reference.reg_read(UC_ARM_REG_R0) == mu.reg_read(UC_ARM_REG_R0)
                ok &= reference.mem_read(hw, 1) == mu.mem_read(hw, 1)
                continue
            ok &= mu.reg_read(UC_ARM_REG_PC) == end and mu.reg_read(UC_ARM_REG_R0) == want
            ok &= mu.mem_read(hw, 1)[0] == idx and mu.reg_read(UC_ARM_REG_R3) == 0x200000A8
        mu.reg_write(UC_ARM_REG_R0, 0xFF)
        mu.emu_start((va - 4) | 1, end, count=70)
        if reference is None:
            ok &= mu.mem_read(hw, 1)[0] == 10 and mu.mem_read(0x20000FF1, 1)[0] == 19
            ok &= mu.reg_read(UC_ARM_REG_R0) == pairs[10]
        else:
            reference.reg_write(UC_ARM_REG_R0, 0xFF)
            reference.emu_start((va - 4) | 1, end, count=70)
            ok &= reference.reg_read(UC_ARM_REG_PC) == mu.reg_read(UC_ARM_REG_PC) == end
            ok &= reference.reg_read(UC_ARM_REG_R0) == mu.reg_read(UC_ARM_REG_R0)
            ok &= reference.mem_read(hw, 1) == mu.mem_read(hw, 1)
            ok &= mu.mem_read(0x20000FF1, 1)[0] == 0
        if short:
            mu.reg_write(UC_ARM_REG_R0, 4)
            mu.reg_write(UC_ARM_REG_R1, table)
            mu.emu_start((end - 2) | 1, end, count=2)
            ok &= mu.reg_read(UC_ARM_REG_R0) == pairs[2]
    return ok, "HSS M: local/group compare, thermal index and shared TTL lookup"
