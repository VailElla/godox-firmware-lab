"""Bounded manual HSS lookup for the small single-MCU AD family.

Retain the native timer period, protection checks after the lookup and
all entries through 1/128. Below it the stock compare values are flat.
The extension is a command ramp, not a measured light output curve.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from itertools import pairwise

from trigger_native_ttl import _T1Asm


@dataclass(frozen=True)
class Profile:
    entry: int
    power: int
    group: int
    diag: int
    head: int
    table: int
    compare: int
    period: int


_PROFILES = {
    "ad100": Profile(0x08006730, 0x19C, 0x17D, 0x1AA, 0, 0x0800D424, 0x1D8, 0x1C8),
    "ad200": Profile(0x080061F8, 0x184, 0x166, 0x196, 0x1D0, 0x0800DC4A, 0x1C6, 0x1B6),
    "ad200a": Profile(0x080060E0, 0x68, 0x4A, 0x7A, 0x0A, 0x0800D9B2, 0xAA, 0x9A),
}
_RAM = 0x20000000


def _before(p):
    first = (
        bytes.fromhex(
            "1649154809785022415c1548511a017014481249037810480978134a405c5021081a0006c10d"
            "1148022b0bd0032b09d0042b0bd0515a0e4a89b2cbb20380080a1080704789188031498cf4e7"
            "8918ff3141318988efe70000"
        )
        if p.head
        else bytes.fromhex(
            "0a49094809785022405c0949101ac0b2087008494000085a074a83059b0d07491380800a08807047"
        )
    )
    literals = [_RAM + off for off in (p.power, p.group, p.diag)]
    if p.head:
        literals.append(_RAM + p.head)
    literals.extend([p.table, _RAM + p.compare, _RAM + p.period])
    return first + b"".join(struct.pack("<I", value) for value in literals)


def manual(device, limit):
    """Replace the leaf function plus its private pool, without an extra BL."""
    if limit not in (80, 90, 100, 130):
        raise ValueError("unsupported manual HSS tier")
    p = _PROFILES[device]
    a = _T1Asm(p.entry)
    a.ldr_lit(0, _RAM + p.group)
    a.ldrb_imm(0, 0)
    a.ldr_lit(1, _RAM + p.power)
    a.ldrb_reg(0, 1, 0)
    a.cmp_imm(0, limit)
    a.bcc("bhi", "return")  # includes the disabled group (0xFF)
    if p.head:
        a.ldr_lit(2, _RAM + p.head)
        a.ldrb_imm(2, 2)
        a.cmp_imm(2, 4)
        a.bcc("bne", "common")
        a.cmp_imm(0, 50)
        a.bcc("bls", "stock")
        a.movs(0, 50)  # the separate head-4 table and LCD limit
        a.b("stock")
        a.label("common")
    a.cmp_imm(0, 70)
    a.bcc("bhi", "low")
    a.label("stock")
    a.movs(3, 80)
    a.subs_reg(3, 3, 0)
    a.lsls(0, 3, 1)
    if p.head:
        a.cmp_imm(2, 4)
        a.bcc("bne", "first")
        a.adds_imm8(0, 162)
        a.label("first")
        a.cmp_imm(2, 2)
        a.bcc("blo", "load")
        a.cmp_imm(2, 4)
        a.bcc("bhi", "load")
        a.adds_imm8(0, 162)
    a.label("load")
    a.ldr_lit(2, p.table)
    a.emit16(0x5A10)  # ldrh r0,[r2,r0]
    a.uxtb(0, 0)  # all used entries have 8-bit compare and fixed period
    a.b("write")
    a.label("low")
    a.movs(3, 0)
    if p.head:
        # 16 -> 12. A small number of timer ticks is available before
        # the hardware floor, so neighbouring dial positions can coincide.
        a.subs_imm8(0, 62)
        a.lsrs(0, 0, 4)
        a.movs(2, 16)
    else:
        a.subs_imm8(0, 68)
        a.lsrs(0, 0, 2)
        a.movs(2, 30)
    a.subs_reg(0, 2, 0)
    a.label("write")
    a.strb_imm(3, 1, p.diag - p.power)
    a.adds_imm8(1, p.period - p.power)
    a.emit16(0x8208)  # strh r0,[r1,#16] (compare)
    a.movs(0, 40 if p.head else 30)
    a.emit16(0x8008)  # strh r0,[r1] (period)
    a.label("return")
    a.bx_lr()
    code = a.finish()[0]
    old = _before(p)
    if len(code) > len(old):
        raise ValueError(f"HSS {device} overflow: {len(code)} > {len(old)}")
    new = code + b"\x00\xbf" * ((len(old) - len(code)) // 2)
    return p.entry, old, new, f"HSS M 1/{2 ** (limit // 10)}, bounded lookup"


def verify(device, payload, limit):
    from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP

    p = _PROFILES[device]
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(0x08000000, 0x20000)
    u.mem_map(_RAM, 0x4000)
    u.mem_write(0x08003000, payload)
    stop = 0x0801FFFE
    u.mem_write(_RAM + p.group, b"\x01")

    def run(value):
        u.mem_write(_RAM + p.power + 1, bytes([value]))
        for addr in (p.diag, p.compare, p.period):
            u.mem_write(_RAM + addr, b"\x00\x00")
        u.reg_write(UC_ARM_REG_LR, stop | 1)
        u.reg_write(UC_ARM_REG_SP, _RAM + 0x1000)
        u.emu_start(p.entry | 1, stop, count=100)
        if u.reg_read(UC_ARM_REG_PC) != stop:
            raise ValueError("HSS lookup did not return")
        return (
            u.mem_read(_RAM + p.diag, 1)[0],
            int.from_bytes(u.mem_read(_RAM + p.compare, 2), "little"),
            int.from_bytes(u.mem_read(_RAM + p.period, 2), "little"),
        )

    ok = True
    for head in (0, 1, 2, 3, 4) if p.head else (0,):
        if p.head:
            u.mem_write(_RAM + p.head, bytes([head]))
        table = p.table + (0 if head < 2 else 162 if head < 4 else 324)
        previous = 1024
        for value in range(limit + 1):
            diag, compare, period = run(value)
            if value <= 70 or head == 4:
                idx = 80 - (min(50, value) if head == 4 else value)
                packed = int.from_bytes(u.mem_read(table + 2 * idx, 2), "little")
                mask = 255 if p.head else 1023
                ok &= diag == idx and compare == packed & mask and period == packed // (mask + 1)
            else:
                ok &= diag == 0 and 12 <= compare <= previous and period == (40 if p.head else 30)
            previous = compare
        if head != 4:
            ok &= previous < run(70)[1]
        ok &= all(run(x) == (0, 0, 0) for x in (limit + 1, 254, 255))
    return ok, f"{device}: HSS M table, low compare, period, invalid/OFF (0..{limit})"


# Original AD200 uses 1/8 EV codes with a 22-entry table per head.
# The eighth caller of the same old index function is thermal accounting.
# Keep that caller on the bounded 22-entry index.
_AD200_V1 = (
    (0x08003C7A, 0x08003C2C, 5),
    (0x0800545E, 0x08005420, 5),
    (0x08008402, 0x080083C4, 5),
    (0x080095D0, 0x08009560, 6),
    (0x08009936, 0x080098F8, 5),
    (0x08009C52, 0x08009C14, 5),
    (0x0800ADAE, 0x0800AD70, 5),
)


def first_gen(read, bounded):
    """Share the seven manual paths, using space freed by the first two."""
    from native_ttl_rx import t16_b, t16_ldr_pc

    entry = _AD200_V1[0][0] + 8
    low = _AD200_V1[1][0] + 8
    a = _T1Asm(entry)
    a.push(0x104)
    # The bounded index helper only uses r0/r1 and leaves r2/r3 intact.
    a.cmp_imm(0, 56)
    a.bcc("bls", "stock")
    a.cmp_imm(2, 4)
    a.bcc("beq", "stock")
    a.bl(low)
    a.pop(0x104)
    a.label("stock")
    a.bl(bounded)
    a.cmp_imm(2, 4)
    a.bcc("bne", "first")
    a.adds_imm8(0, 22)
    a.label("first")
    a.cmp_imm(2, 2)
    a.bcc("blo", "read")
    a.adds_imm8(0, 22)
    a.label("read")
    a.lsls(0, 0, 1)
    a.raw(t16_ldr_pc(1, a.pc(), 0x08003CE0))  # existing TTL table literal
    a.subs_imm8(1, 132)
    a.emit16(0x5A08)  # ldrh r0,[r1,r0]
    a.pop(0x104)
    b = _T1Asm(low)
    b.cmp_imm(0, 104)
    b.bcc("bls", "valid")
    b.movs(0, 104)
    b.label("valid")
    b.subs_imm8(0, 49)
    b.movs(1, 21)
    b.muls(0, 1)
    b.lsrs(0, 0, 8)
    b.ldr_lit(1, 0x20000072)
    b.movs(2, 0)
    b.strb_imm(2, 1)
    b.movs(1, 40)
    b.lsls(1, 1, 8)
    b.adds_imm8(1, 16)
    b.subs_reg(0, 1, 0)
    b.bx_lr()
    length = len(a.buf)
    bodies = {entry: a.finish()[0][:length], low: b.finish()[0]}
    for site, dest, head_reg in _AD200_V1:
        c = _T1Asm(site)
        c.ldrb_imm(2, head_reg)
        c.bl(entry)
        c.raw(t16_b(c.pc(), dest))
        c.raw(bodies.get(c.pc(), b""))
        blob = bytes(c.buf)
        if len(blob) > 52:
            raise ValueError(f"AD200 HSS layout: {len(blob)}")
        yield site, read(site, len(blob)), blob, "HSS M low drive, preserve per-head table"


def verify_first_gen(payload, limit):
    from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
    from unicorn.arm_const import (
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_R3,
        UC_ARM_REG_R5,
        UC_ARM_REG_R6,
        UC_ARM_REG_SP,
    )

    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(0x08000000, 0x20000)
    u.mem_map(_RAM, 0x4000)
    u.mem_write(0x08003000, payload)
    ok = True
    for site, end, head_reg in _AD200_V1:
        for head in (0, 1, 2, 3, 4):
            u.mem_write(_RAM + 0x40, bytes([head]))
            for power in (0, 29, 53, 56, 64, 72, limit, 255):
                u.reg_write(UC_ARM_REG_R5, _RAM + 0x40 if head_reg == 5 else 0)
                u.reg_write(UC_ARM_REG_R6, _RAM + 0x40 if head_reg == 6 else 0)
                u.reg_write(UC_ARM_REG_R3, _RAM + 0x90)
                u.reg_write(UC_ARM_REG_R0, power)
                u.reg_write(UC_ARM_REG_SP, _RAM + 0x1000)
                u.emu_start(site | 1, end, count=100)
                ok &= u.reg_read(UC_ARM_REG_PC) == end and u.reg_read(UC_ARM_REG_R3) == _RAM + 0x90
                idx = max(0, ((56 - power) * 3 + 1) // 8)
                ok &= u.mem_read(_RAM + 0x72, 1)[0] == idx
                if power <= 56 or head == 4:
                    offset = (0 if head < 2 else 22 if head < 4 else 44) + idx
                    want = int.from_bytes(u.mem_read(0x0800C960 + offset * 2, 2), "little")
                else:
                    want = 40 * 256 + 16 - ((min(power, 104) - 49) * 21 >> 8)
                ok &= u.reg_read(UC_ARM_REG_R0) == want
    return ok, "AD200 HSS M lookup through all 7 callers, stock 22-entry protection index"


# M and TTL share these 101-entry banks after the power extension. Several
# revisions use the exact same pair for all inputs below 1/256 (AD1200
# bank 2 also through 1/128). Keep one flat point as the upper anchor.
# (address, period, compare, last index to retain as anchor)
_STUDIO = {
    "ad300": ((0xD468, 50, 20, 20), (0xD884, 50, 20, 20)),
    "ad400": ((0x141B4, 50, 18, 17), (0x145D0, 50, 16, 20), (0x149EC, 50, 17, 20)),
    "ad600pro": ((0x12EF8, 50, 18, 17), (0x13314, 50, 15, 20), (0x13730, 50, 15, 20)),
    "ad1200": ((0x13E3E, 50, 16, 20), (0x1425A, 45, 29, 30)),
}


def studio_banks(device):
    for offset, period, compare, anchor in _STUDIO[device]:
        room = min(compare - 12, (compare * min(anchor, 20) + 25) // 50)
        before = bytes([compare, period]) * anchor
        after = bytearray(before)
        for i in range(anchor):
            after[2 * i] -= (room * (anchor - i) + anchor // 2) // anchor
        yield (
            0x08000000 + offset,
            before,
            bytes(after),
            "HSS low levels: keep period and compare >= 12",
        )


def verify_studio(device, patched, base):
    ok = True
    for offset, period, compare, anchor in _STUDIO[device]:
        start = 0x08000000 + offset - base
        values = patched[start : start + 2 * (anchor + 1) : 2]
        ok &= values[-1] == compare and 12 <= values[0] < values[10] < values[-1]
        ok &= all(a <= b for a, b in pairwise(values))
        ok &= patched[start + 1 : start + 2 * (anchor + 1) : 2] == bytes([period]) * (anchor + 1)
    return ok, "HSS M/TTL: all low banks, timer bounds, monotonicity and native anchor"
