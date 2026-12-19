"""M-only HSS drive on the compact M4 lights.

A 0x50 reverse subtract is also used by voltage, temperature, colour and
recycle-time calculations. Only the HSS timer loads listed here may use
the low-output branch. Do not extend other 81-entry tables by association.
"""

from __future__ import annotations

from dataclasses import dataclass

from speedlite_cm4_native_ttl import t32_bw
from trigger_native_ttl import _T1Asm

_ROM = 0x08000000


@dataclass(frozen=True)
class Drive:
    table: int
    # RSB address, followed by the original LDR literal displacement
    loads: tuple[tuple[int, int], ...]
    start: int = 80
    minimum: int = 27
    slope: int = 34  # compare ticks per 64 tenths of a stop
    period: int = 20
    space: int = 0x080A4000


def _it30(table, *sites):
    return Drive(table, sites, 70, 62, 51, space=0x080A7FC0)


_DRIVES = {
    "v480c": Drive(0x53136, ((0x091F8, 34), (0x0ED74, 7))),
    "v480n": Drive(0x52304, ((0x0EB60, 7), (0x12EC8, 36))),
    "v480s": Drive(0x52EC4, ((0x0F59C, 7), (0x1892C, 33))),
    "v480f": Drive(0x52DD6, ((0x0EA92, 38), (0x0F6E8, 7))),
    "v480o": Drive(0x5218C, ((0x0EC28, 7), (0x132C6, 37))),
    "v1midn": Drive(0x51E34, ((0x0EB24, 7), (0x12CE4, 36))),
    "luxmaster": Drive(0x40702, ((0x0B0C8, 7),), 70, 87, 72, 40, 0x080B0400),
    "it30proc": _it30(0x51256, (0x0D1C2, 33), (0x1104C, 7)),
    "it30pron": _it30(0x50468, (0x10A74, 7), (0x176C6, 37)),
    "it30pros": _it30(0x50F2C, (0x10DF8, 7), (0x1C63E, 34)),
    "it30prof": _it30(0x50D76, (0x107AE, 39), (0x113CC, 7)),
    "it30proo": _it30(0x50A30, (0x10E00, 7), (0x180BC, 40)),
    "it30prol": _it30(0x50A34, (0x10D30, 7), (0x15E08, 35)),
    "it32_wz": Drive(
        0x62FC0,
        (
            (0x0DFBC, 36),
            (0x17A82, 37),
            (0x18D6C, 7),
            (0x1ED4C, 34),
            (0x217CA, 36),
            (0x221D2, 37),
            (0x27D72, 37),
        ),
        70,
        43,
        36,
    ),
    "it32r": Drive(
        0x62922,
        (
            (0x0DFC6, 36),
            (0x1794E, 37),
            (0x18D20, 7),
            (0x1ED4C, 34),
            (0x217CE, 36),
            (0x221D6, 37),
            (0x27C9E, 37),
        ),
        70,
        51,
        42,
        20,
        0x0809C538,
    ),
}
# iT32R Test5 already branches to a saturating RSB stub at each load.
_ROUND = ("8ef0fbb8", "84f03dbc", "83f05aba", "7df04aba", "7af00fbd", "7af011b8", "74f0b3ba")


def sites(device):
    return {_ROM + site for site, _ in _DRIVES[device].loads} if device in _DRIVES else set()


def _lookup(d):
    a = _T1Asm(d.space)
    a.adds_imm8(4, 1)  # Thumb return to the aligned NOPs after the B.W
    a.cmp_imm(0, 100)
    a.bcc("bls", "bounded")
    a.movs(0, 100)
    a.label("bounded")
    a.cmp_imm(0, d.start)
    a.bcc("bhi", "low")
    a.movs(3, 80)
    a.subs_reg(0, 3, 0)
    a.strb_imm(0, 1)
    a.ldr_lit(1, _ROM + d.table)
    a.lsls(0, 0, 1)
    a.emit16(0x5A08)  # ldrh r0,[r1,r0]
    a.emit16(0x4720)  # bx r4
    a.label("low")
    # Experimental interpolation. Use the period from the corresponding
    # bank. Neither the TTL bank nor the downstream timer guards change.
    a.movs(3, 0)
    a.strb_imm(3, 1)
    a.subs_imm8(0, d.start)
    a.movs(3, d.slope)
    a.muls(0, 3)
    a.adds_imm8(0, 32)
    a.lsrs(0, 0, 6)
    a.ldr_lit(1, (d.period << 10) + d.minimum)
    a.subs_reg(0, 1, 0)
    a.emit16(0x4720)  # bx r4
    return a.finish()[0]


def patches(device):
    if device not in _DRIVES:
        return
    d = _DRIVES[device]
    blob = _lookup(d)
    if len(blob) > 60:
        raise ValueError("M4 HSS code space exhausted")
    yield d.space, b"\xff" * len(blob), blob, "M HSS extended low compare"
    for i, (va, disp) in enumerate(d.loads):
        addr = _ROM + va
        head = _ROUND[i] if device == "it32r" else "c0f15000"
        # RSB, UXTB, STRB, LDR table, LDRH.w. The original return address
        # can still be live in LR. Keep r2, r3, IP and the stack intact.
        old = bytes.fromhex(head + "c0b20870") + bytes([disp, 0x49]) + bytes.fromhex("31f81000")
        # PUSH {r3,r4}, ADR r4, .+4, B.W lookup. ADR resolves to +8 or
        # +10 according to alignment. Both paths reach POP {r3,r4} at +12.
        new = bytes.fromhex("18b401a4") + t32_bw(addr + 4, d.space) + bytes.fromhex("00bf00bf18bc")
        yield addr, old, new, "M HSS timer lookup, bounded index and original period"


def verify(device, payload, base, check):
    if device not in _DRIVES:
        return
    from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
    from unicorn.arm_const import (
        UC_ARM_REG_LR,
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_R1,
        UC_ARM_REG_R3,
        UC_ARM_REG_SP,
    )

    d = _DRIVES[device]
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(_ROM, 0x200000)
    u.mem_map(0x20000000, 0x4000)
    u.mem_write(base, payload)
    table = _ROM + d.table
    ok = True
    for off, displacement in d.loads:
        start = _ROM + off
        ptr = ((start + 12) & ~3) + 4 * displacement
        ok &= int.from_bytes(u.mem_read(ptr, 4), "little") == table
        previous = 1024
        for power in (*range(101), 0xFE, 0xFF):
            for reg, value in (
                (UC_ARM_REG_R0, power),
                (UC_ARM_REG_R1, 0x20000200),
                (UC_ARM_REG_R3, 0x1234),
                (UC_ARM_REG_SP, 0x20003000),
                (UC_ARM_REG_LR, 0x08000001),
            ):
                u.reg_write(reg, value)
            u.mem_write(0x20000200, b"\xfe")
            u.emu_start(start | 1, start + 14, count=50)
            packed = u.reg_read(UC_ARM_REG_R0)
            compare = packed & 1023
            ok &= (
                u.reg_read(UC_ARM_REG_PC) == start + 14
                and u.reg_read(UC_ARM_REG_LR) == 0x08000001
                and u.reg_read(UC_ARM_REG_SP) == 0x20003000
                and u.reg_read(UC_ARM_REG_R3) == 0x1234
            )
            if power <= d.start:
                i = 80 - power
                ok &= packed == int.from_bytes(u.mem_read(table + i * 2, 2), "little")
                ok &= u.mem_read(0x20000200, 1)[0] == i
            else:
                ok &= u.mem_read(0x20000200, 1)[0] == 0 and 5 <= compare <= previous
            ok &= packed >> 10 == d.period
            previous = compare
        ok &= previous < d.minimum
    check(ok, f"HSS M normal and low timer commands through {len(d.loads)} paths, 1/1..1/1024")


# Radio B9 and BC have distinct handlers. The original BC handler writes
# the received value, then caps it a second time when the HSS flag is set.
# Include the dial, TTL conversion (TCM) and periodic group validation.
_IT_LIMITS = {
    # BC, dial, TCM, sanitizer fallback, three sanitizer comparisons
    "it30proc": (0x1BDCE, 0x20F94, 0x222BE, 0x16BD8, 0x16BFA, 0x16C10, 0x16C28),
    "it30pron": (0x1B810, 0x204A4, 0x2179E, 0x163B8, 0x163DA, 0x163F6, 0x16402),
    "it30pros": (0x1BB9C, 0x20FC4, 0x222C2, 0x16A3C, 0x16A5E, 0x16A7A, 0x16A86),
    "it30prof": (0x1C0E4, 0x20D36, 0x22044, 0x16F2A, 0x16F8A, 0x16FA6, 0x16FB2),
    "it30proo": (0x1BDBC, 0x20B40, 0x21E3A, 0x16778, 0x1679A, 0x167B6, 0x167C2),
    "it30prol": (0x1BC2C, 0x208C0, 0x21BBE, 0x16B10, 0x16B32, 0x16B4E, 0x16B5A),
    "it32_wz": (0x26E48, 0x2E86E, 0x2FC90),
    "it32": (0x26DB4, 0x2E6AA, 0x2FACC),
    "it32r": (0x26DB8, 0x2E68A, 0x2FA3C),
}


def it_limits(device, limit):
    bc, dial, tcm, *san = _IT_LIMITS[device]
    changes = [
        (bc, 0x2A),
        (bc + 8, 0x22),
        (dial, 0x29),
        (dial + 8, 0x21),
        (tcm, 0x28),
        (tcm + 4, 0x20),
    ]
    if san:
        target = {"it30proc": 5, "it30prof": 6}.get(device, 4)
        changes.append((san[0], 0x20 + target))
        changes.extend((addr, 0x29) for addr in san[1:])
    for addr, op in changes:
        yield (
            _ROM + addr,
            bytes([40, op]),
            bytes([limit, op]),
            "HSS M range: RF, dial, TCM and refresh",
        )


def verify_it(spec, payload, base, nttl, limit, check):
    from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
    from unicorn.arm_const import (
        UC_ARM_REG_LR,
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_R1,
        UC_ARM_REG_R2,
        UC_ARM_REG_SP,
    )

    device = spec.device_id
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(_ROM, 0x100000)
    u.mem_map(0x10000000, 0x10000)
    u.mem_map(0x20000000, 0x20000)
    u.mem_write(base, payload)
    end = 0x2001E000
    if device == "it32r":
        nttl = {
            "fn": 0x08026900,
            "rx_s": 0x20000828,
            "cur_g": 0x20000B3D,
            "ttl": 0x1000FF48,
            "brand": 0x20000B89,
        }
    if device == "it32":
        u.mem_write(0x1000FA4C, b"\x01")  # existing receiver Direct EV setting
    arr = 0x1000FF20 if device in ("it32", "it32r") else spec.ext.mpwr_ram
    u.mem_write(nttl["rx_s"], b"\x04\x00\x0a")
    u.mem_write(nttl["cur_g"], b"\x01")

    def prop(group, key, value):
        for reg, val in (
            (UC_ARM_REG_R0, group),
            (UC_ARM_REG_R1, key),
            (UC_ARM_REG_R2, value),
            (UC_ARM_REG_LR, end | 1),
            (UC_ARM_REG_SP, end - 0x100),
        ):
            u.reg_write(reg, val)
        u.emu_start(nttl["fn"] | 1, end, count=2000)
        return u.reg_read(UC_ARM_REG_PC) == end and u.reg_read(UC_ARM_REG_SP) == end - 0x100

    ok = True
    for hss in (1, 0, 1):
        ok &= prop(10, 0xB1, 1) and prop(80, 0xB3, hss)
        for value in (0, 40, 50, 70, limit, 255):
            ok &= prop(10, 0xBC, value)
            ok &= u.mem_read(arr + 1, 1)[0] == value
        ok &= prop(10, 0xB1, 0) and prop(80, 0xB3, hss)
        ok &= prop(10, 0xB9, 0x77) and prop(80, 0xE5, 3) and prop(11, 0xE5, 0xA1)
        ok &= u.mem_read(nttl["ttl"] + 1, 1)[0] == 0x77
        ok &= prop(10, 0xE5, 0xA2)
        ok &= u.mem_read(nttl["ttl"] + 1, 1)[0] == 0xA2 and u.mem_read(nttl["brand"], 1)[0] == 1
    check(ok, "iT receiver: final BC after HSS switch, group mask and B9/E5 order")
