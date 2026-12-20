"""Manual HSS on the AD Pro II studio boards with 32-bit timer words."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from native_ttl_rx import t16_bl
from trigger_native_ttl import _T1Asm

_FLASH = 0x08000000
_BASE = 0x0800C000


@dataclass(frozen=True)
class Board:
    banks: tuple[int, ...]
    reads: tuple[int, ...]
    sync: tuple[int, int]
    manual: tuple[int, int]
    colour: tuple[int, ...]
    voltage: int = 0
    bits: int = 16


_BOARDS = {
    "ad300proii": Board(
        (0x3AC08,),
        (0xD69E, 0xEFD0, 0x12F04, 0x167C4, 0x16E60, 0x170A0, 0x19354),
        (0x174B6, 0x18D42),
        (0x1766E, 0x18F26),
        (0xD5CA, 0x166F2, 0x192B2),
        0xF83A,
        10,
    ),
    "ad400proii": Board(
        (0x3C044, 0x3C6C0),
        (0xF452, 0x10D94, 0x150F8, 0x17CA8, 0x18324, 0x1858C, 0x1A800),
        (0x18950, 0x1A200),
        (0x18B14, 0x1A3E8),
        (0xF380, 0x17BDC, 0x1A764),
        0x116B0,
    ),
    "ad600proii": Board(
        (0x3ADA4,),
        (0xF2F2, 0x10C20, 0x14CBC, 0x176C8, 0x17D58, 0x17FD0, 0x1A27C),
        (0x183EC, 0x19C70),
        (0x185B2, 0x19E58),
        (0xF21A, 0x175F6, 0x1A1DA),
        0x11500,
    ),
    "ad600bmii": Board(
        (0x38580,),
        (0xEF66, 0x1600C, 0x16554, 0x16714, 0x185B8),
        (0x169FE, 0x1810A),
        (0x16AB0, 0x181B6),
        (0xEE94, 0x15F3C, 0x18518),
    ),
}


def _curve(word, bits):
    # Preserve the period in the upper field. Extend only the lower
    # compare, from 100% to 60% of the weakest calibrated command.
    drive = word & ((1 << bits) - 1)
    if not (18 <= drive <= 100 and 20 <= (word >> bits) <= 50):
        raise ValueError("unexpected studio timer word")
    return b"".join(
        struct.pack("<I", word - drive + max(18, (drive * (30 + i) + 25) // 50)) for i in range(20)
    )


def _program(board, limit):
    # M[0..80] equals TTL[20..100] on every supported revision. The
    # original 324-byte M bank can therefore hold 20 low commands and
    # this helper. Leave the 101-word TTL bank entirely untouched.
    bank = _FLASH + board.banks[0]
    rev = len(board.banks) == 2
    a = _T1Asm(bank + 80)
    a.label("lookup")
    a.cmp_imm(0, limit)
    a.bcc("bls", "valid")
    a.movs(0, limit)
    a.label("valid")
    a.cmp_imm(0, 80)
    a.bcc("bls", "normal")
    a.movs(3, 0)
    a.strb_imm(3, 5 if rev else 4)
    a.movs(3, 100)
    a.subs_reg(0, 3, 0)
    if rev:
        a.ldr_imm(4, 4, 11)  # runtime board's M bank
    else:
        a.ldr_lit(4, bank)
    a.bx_lr()
    a.label("normal")
    a.movs(3, 80)
    a.subs_reg(0, 3, 0)
    a.strb_imm(0, 5 if rev else 4)
    if rev:
        a.ldr_imm(4, 4, 12)  # runtime board's TTL bank
        a.adds_imm8(4, 80)
    else:
        a.ldr_lit(4, bank + 404)
    a.bx_lr()

    # A mode change can leave a 1/1024 value in RAM until the next
    # display refresh. Clamp at the actual colour/voltage reads, even
    # if the power has not been sanitized yet.
    cap = 80 if board.bits == 10 else 90
    for reg in (1, 2):
        a.label(f"ct_{reg}")
        a.cmp_imm(0, cap)
        a.bcc("bls", f"ct_read_{reg}")
        a.movs(0, 0)  # UXTB of a negative reverse index
        a.label(f"ct_read_{reg}")
        a.lsls(0, 0, 2)
        a.adds_reg(0, 0, reg)
        a.bx_lr()
    a.label("voltage")
    a.cmp_imm(0, cap)
    a.bcc("bls", "voltage_ok")
    a.movs(0, cap)
    a.label("voltage_ok")
    a.raw(bytes((0xC0, 0xF1, cap, 0)))
    a.bx_lr()
    return a.finish()


def direct_space(device, limit):
    """Unused, aligned tail of the first redirected M bank."""
    board = _BOARDS[device]
    code, _ = _program(board, limit)
    base = _FLASH + board.banks[0]
    return base + 80 + len(code), base + 324


def patches(device, original, limit):
    b = _BOARDS[device]
    code, labels = _program(b, limit)

    def read(addr, length):
        off = addr + _FLASH - _BASE
        return original[off : off + length]

    if len(code) + 80 > 324:
        raise ValueError("studio HSS lookup too large")
    for i, addr in enumerate(b.banks):
        if read(addr, 324) != read(addr + 404, 324):
            raise ValueError("studio M / TTL HSS table mismatch")
        words = _curve(int.from_bytes(read(addr, 4), "little"), b.bits)
        data = words + (b"" if i else code)
        yield (
            _FLASH + addr,
            read(addr, len(data)),
            data,
            "HSS M low commands and guarded table selection",
        )
    if device == "ad400proii":
        # The M91 redirect advances the first pointer by 0x2EC. Only
        # this first pointer moves. The other five are chained from it.
        for site in (0x0802A248, 0x0802A26A):
            yield (
                site,
                bytes.fromhex("01f5b671"),
                bytes.fromhex("a1f28011"),
                "Keep revision-specific table bases",
            )

    for addr in b.reads:
        before = read(addr, 10)
        if not before.startswith(bytes.fromhex("c0f15000c0b2")) or read(
            addr + 10, 4
        ) != bytes.fromhex("54f82000"):
            raise ValueError(f"unexpected studio table read {addr:#x}")
        # Leave the shared LDR and all downstream current limits in place.
        # Push and pop LR locally as some callers are leaf functions.
        blob = b"\x08\xb5" + t16_bl(_FLASH + addr + 2, labels["lookup"]) + bytes.fromhex("bde80840")
        yield _FLASH + addr, before, blob, "HSS M index and table"
    for addr in b.sync:
        for off, op in ((0, 0x28), (4, 0x20)):
            yield (
                _FLASH + addr + off,
                bytes([80, op]),
                bytes([limit, op]),
                "HSS sync transition range",
            )
    for i, addr in enumerate(b.manual):
        if device == "ad300proii":
            # Let HSS follow the existing M tier. Keep the following
            # colour-mode comparison and its separate 80 cap.
            yield (
                _FLASH + addr,
                bytes([7 if i else 11, 0xD4]),
                b"\x00\xbf",
                "HSS M with independent colour limit",
            )
        else:
            move = 6 if i and device != "ad600bmii" else 4
            for off, op in ((0, 0x2A), (move, 0x20)):
                yield (
                    _FLASH + addr + off,
                    bytes([80, op]),
                    bytes([limit, op]),
                    "HSS M RF input range",
                )
    for addr in b.colour:
        reg = 2 if device == "ad600bmii" and addr != 0xEE94 else 1
        old = bytes([reg, 0xEB, 0x80, 0])
        yield (
            _FLASH + addr,
            old,
            t16_bl(_FLASH + addr, labels[f"ct_{reg}"]),
            "Bound colour table after mode change",
        )
    if b.voltage:
        old = bytes([0xC0, 0xF1, 80 if b.bits == 10 else 90, 0])
        yield (
            _FLASH + b.voltage,
            old,
            t16_bl(_FLASH + b.voltage, labels["voltage"]),
            "Bound voltage table after mode change",
        )


def verify(spec, payload, receiver, limit, check):
    from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
    from unicorn.arm_const import UC_ARM_REG_LR as LR
    from unicorn.arm_const import UC_ARM_REG_PC as PC
    from unicorn.arm_const import UC_ARM_REG_R0 as R0
    from unicorn.arm_const import UC_ARM_REG_R1 as R1
    from unicorn.arm_const import UC_ARM_REG_R2 as R2
    from unicorn.arm_const import UC_ARM_REG_R3 as R3
    from unicorn.arm_const import UC_ARM_REG_R4 as R4
    from unicorn.arm_const import UC_ARM_REG_R5 as R5
    from unicorn.arm_const import UC_ARM_REG_SP as SP

    board = _BOARDS[spec.device_id]
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(_FLASH, 0x100000)
    u.mem_map(0x20000000, 0x20000)
    u.mem_write(_BASE, payload)
    stop = 0x2001E000

    def run(addr, regs, end=stop):
        for key, value in {SP: stop - 256, LR: stop | 1, **regs}.items():
            u.reg_write(key, value)
        u.emu_start(addr | 1, end, count=2000)
        return u.reg_read(PC) == end and u.reg_read(SP) == stop - 256

    def get(addr, size=1):
        return int.from_bytes(u.mem_read(addr, size), "little")

    def verify_linear(bank, normal):
        # Stop immediately after the original table loads. The pointer
        # in r4 is revision-specific on AD400, and r1 must survive both
        # normal (mode) and HSS (timer address) decoding.
        from .proii_direct import SITES

        if not receiver["brand"]:
            return
        ends = {
            "ad300proii": (0x0800D590, 0x0800D6AC),
            "ad400proii": (0x0800F366, 0x0800F460),
            "ad600proii": (0x0800F1E8, 0x0800F300),
        }
        for fn in (receiver["p1_fn"], receiver["p2_fn"]):
            u.mem_write(receiver["grp_s"] + receiver["grp_off"], b"\x00")
            passed = run(fn, {R0: 80, R1: 0xC0, R2: 3})
            for value in (0, 0x58, 0x70, 0x71, 0x80, 0x96, 0xB8, 0xC0, 255):
                passed &= run(fn, {R0: 10, R1: 0xE5, R2: value})
                if value == 0x96:
                    # X3 HSS sends a sync profile after the final group.
                    passed &= run(fn, {R0: 80, R1: 0xC0, R2: 1})
                index = min(100, max(0, (5 * (value - 112) + 1) // 4))
                for hs, (site, _) in enumerate(SITES[spec.device_id]):
                    regs = {R1: diag, R2: diag + 4, R4: 0x20000158}
                    passed &= run(site, regs, ends[spec.device_id][hs])
                    width, table = (4, bank + 324) if hs else (2, normal)
                    passed &= u.reg_read(R0) == get(table + width * index, width)
                    passed &= u.reg_read(R1) == diag and u.reg_read(LR) == stop | 1
                if value == 0x96:
                    passed &= run(fn, {R0: 10, R1: 0xB9, R2: 64}) and get(receiver["brand"]) == 1
                    passed &= run(fn, {R0: 80, R1: 0xC0, R2: 3})
            passed &= run(fn, {R0: 10, R1: 0xB9, R2: 64}) and get(receiver["brand"]) == 3
            check(passed, f"Direct EV {fn:#x}: normal/HSS TTL tables, bank {bank:#x}, B9 restore")

    ok = True
    diag = 0x20006000
    for revision, offset in enumerate(board.banks):
        bank = _FLASH + offset
        if len(board.banks) == 2:
            u.mem_write(0x20000104, bytes([revision]))
            ok &= run(0x0802A238, {})
            ptrs = struct.unpack("<6I", u.mem_read(0x20000174, 24))
            old = 0x0803BCA0 if revision == 0 else 0x0803C31C
            check(
                ptrs == (old + 748, old + 364, old + 182, old + 728, bank, bank + 324),
                f"AD400 II revision {revision}: M redirect and independent table pointers",
            )

        verify_linear(bank, ptrs[3] if len(board.banks) == 2 else spec.ext.ttl101_va)
        for read in board.reads:
            site = _FLASH + read
            previous = 1024
            for power in (*range(limit + 1), 0xFE, 0xFF):
                regs = {
                    R0: power,
                    R1: 0x20000010,
                    R2: 0x20000020,
                    R3: 0xAB,
                    R4: 0x20000158 if len(board.banks) == 2 else diag,
                    R5: diag,
                }
                u.mem_write(diag, b"\xff")
                ok &= run(site, regs, site + 14)
                ok &= (
                    u.reg_read(R3) == 0xAB
                    and u.reg_read(LR) == stop | 1
                    and u.reg_read(R1) == regs[R1]
                    and u.reg_read(R2) == regs[R2]
                )
                idx = max(0, 80 - power)
                ok &= get(diag) == idx
                word = u.reg_read(R0)
                mask = (1 << board.bits) - 1
                compare = word & mask
                if power <= 80:
                    ok &= word == get(bank + 404 + idx * 4, 4)
                else:
                    ok &= (word >> board.bits) == (get(bank + 404, 4) >> board.bits)
                    ok &= 18 <= compare <= previous
                previous = compare
            ok &= previous < get(bank + 404, 4) & mask
    check(ok, f"Studio HSS M: {len(board.reads)} timer paths, all revisions and 0..{limit}")

    cap = 80 if board.bits == 10 else 90
    ok = True
    for addr in board.colour:
        for idx in (0, 1, cap, cap + 1, 236, 255):
            ok &= run(_FLASH + addr, {R0: idx, R1: diag, R2: diag}, _FLASH + addr + 4)
            ok &= u.reg_read(R0) == diag + 4 * (idx if idx <= cap else 0)
    if board.voltage:
        for power in (0, 1, cap, cap + 1, 100, 255):
            ok &= run(_FLASH + board.voltage, {R0: power}, _FLASH + board.voltage + 4)
            ok &= u.reg_read(R0) == max(0, cap - power)
    check(ok, "Studio colour and voltage indices after leaving HSS")

    for fn in (receiver["p1_fn"], receiver["p2_fn"]):
        u.mem_write(receiver["grp_s"] + receiver["grp_off"], b"\x00")
        u.mem_write(spec.settings_addr + 1, b"\x00")
        ok = run(fn, {R0: 10, R1: 0xB1, R2: 1})
        for hss in (0, 1, 0, 1):
            ok &= run(fn, {R0: 80, R1: 0xB3, R2: hss})
            for power in (70, 80, 89, limit):
                ok &= run(fn, {R0: 10, R1: 0xBC, R2: power})
                ok &= get(spec.ext.mpwr_ram) == power
            ok &= run(fn, {R0: 11, R1: 0xBC, R2: 0}) and get(spec.ext.mpwr_ram) == limit
        check(ok, f"Studio receiver {fn:#x}: final M power after HSS, normal sync and wrong group")
