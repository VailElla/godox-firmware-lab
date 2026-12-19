"""V860II-N G3: extend M in thirds without growing the image or the thermal index."""

from __future__ import annotations

import hashlib
import struct

from . import cm0_flash as m
from . import shoot_g3

F = 0x08000000
POWER = 0x2000040D
THERMAL = 0x2000041B
WIRE = bytes((10 * i + 1) // 3 for i in range(31))


def _drive():
    # M uses 6 units per stop, even numbers only. Original H22 remains
    # callable by Multi and by the heat accumulator. Never pass an extended
    # index to these callers, or put one in THERMAL.
    a = m.Asm(F + 0x8DE0)
    a.emit(m.t_movs_imm(1, 0))
    a.emit(m.t_cmp_imm(0, 42))
    a.branch("bhi", "safe")
    a.emit(m.t_lsrs_imm(1, 0, 1))
    a.branch("bcc", "valid")
    a.emit(m.t_movs_imm(1, 0))
    a.branch("b", "safe")
    a.label("valid")
    a.emit(m.t_movs_imm(2, 21))
    a.emit(m.t_subs_reg(1, 2, 1))
    a.label("safe")
    a.ldr_pc(2, "thermal")
    a.emit(m.t_strb_imm(1, 2))
    a.emit(m.t_lsls_imm(1, 1, 1))
    a.emit(m.t_bx_lr())

    for key in ("m", "hss"):
        a.label(key)
        a.emit(m.t_push(1 << 4, lr=True))
        a.bl(a.base)
        a.ldr_pc(2, key + "_bank")
        a.emit(m.t_cmp_imm(0, 44))
        a.branch("blo", "lookup")
        a.emit(m.t_cmp_imm(0, 60))
        a.branch("bhi", "lookup")
        a.emit(m.t_lsrs_imm(3, 0, 1))
        a.branch("bcs", "lookup")
        a.emit(m.t_subs_imm8(0, 44))
        a.emit(m.t_mov(1, 0))
        a.adr_pc(2, key + "_low")
        a.branch("b", "lookup")
    a.label("lookup")
    a.emit(m.t_ldrh_reg(0, 2, 1))
    a.emit(m.t_pop(1 << 4, pc=True))
    a.align4()
    for label, addr in (("thermal", THERMAL), ("m_bank", F + 0x160AA), ("hss_bank", F + 0x161A0)):
        a.label(label)
        a.word(addr)
    # Exact sample points 27,23,...,0 of the adjacent calibrated TTL101
    # table. HSS retains period 40 and reduces compare by the two-count
    # low-end step of H22. The last value (15) is above the hardware
    # floor (10). The existing downstream bounds are left in place.
    for key, low in (
        ("m", (52, 48, 45, 43, 41, 39, 37, 36, 34)),
        ("hss", range(0x281F, 0x280D, -2)),
    ):
        a.align4()
        a.label(key + "_low")
        a.emit(struct.pack("<9H", *low))
    return a


def _decode(extended=True):
    # Compact both RF switches. BC is in tenths and BD (Multi) keeps its
    # old cap. 0xff is the remote OFF sentinel in both directions.
    a = m.Asm(F + 0xF1FC)
    a.emit(m.t_movs_imm(1, 30 if extended else 21))
    a.branch("b", "decode")
    a.label("multi")
    a.emit(m.t_movs_imm(1, 21))
    a.label("decode")
    a.emit(m.t_cmp_imm(0, 255))
    a.branch("beq", "done")
    a.adr_pc(2, "wire")
    a.label("find")
    a.emit(m.t_ldrb_reg(3, 2, 1))
    a.emit(m.t_cmp_reg(0, 3))
    a.branch("bhs", "found")
    a.emit(m.t_subs_imm8(1, 1))
    a.branch("b", "find")
    a.label("found")
    a.emit(m.t_lsls_imm(0, 1, 1))
    a.label("done")
    a.emit(m.t_bx_lr())
    # Store the denominator in sixths, also when the A9 property is
    # received before the display refresh. The old round-to-eight left
    # invalid denominators which the renderer reset to 1/128.
    a.label("denominator")
    a.emit(m.t_movs_imm(2, 0))
    a.label("round")
    a.emit(m.t_cmp_reg(2, 0))
    a.branch("bhs", "store")
    a.emit(m.t_adds_imm8(2, 6))
    a.emit(m.t_cmp_imm(2, 42))
    a.branch("blo", "round")
    a.label("store")
    a.emit(m.t_strb_reg(2, 3, 1))
    a.emit(m.t_bx_lr())

    a.label("dim")
    a.emit(m.t_movs_imm(1, 42))
    a.emit(m.t_adds_ri(0, 7, 2))
    a.emit(m.t_cmp_imm(7, 60))
    a.branch("blo", "dim_store")
    a.emit(m.t_movs_imm(0, 60))
    a.emit(m.t_cmp_imm(3, 3))
    a.branch("beq", "off")
    a.emit(m.t_cmp_imm(7, 255))
    a.branch("bne", "dim_store")
    a.label("off")
    a.emit(m.t_movs_imm(0, 255))
    a.emit(m.t_movs_imm(1, 255))
    a.label("dim_store")
    a.emit(m.t_strb_reg(0, 5, 4))
    a.emit(m.t_strb_reg(1, 2, 4))
    a.emit(m.t_bx_lr())

    a.label("bright")
    a.emit(m.t_subs_ri(0, 7, 2))
    a.emit(m.t_cmp_imm(7, 60))
    a.branch("bls", "bright_store")
    a.emit(m.t_movs_imm(0, 60))
    a.label("bright_store")
    a.emit(m.t_movs_imm(1, 42))
    a.emit(m.t_strb_reg(0, 5, 6))
    a.emit(m.t_strb_reg(1, 2, 6))
    a.emit(m.t_bx_lr())
    a.align4()
    a.label("wire")
    a.emit(WIRE + b"\0")
    return a


def _encode(extended=True):
    a = m.Asm(F + 0xF2AC)
    a.emit(m.t_cmp_imm(0, 255))
    a.branch("beq", "done")
    a.emit(m.t_cmp_imm(0, 60 if extended else 42))
    a.branch("bhi", "invalid")
    a.emit(m.t_lsrs_imm(1, 0, 1))
    a.branch("bcs", "invalid")
    a.ldr_pc(2, "codes")
    a.emit(m.t_ldrb_reg(0, 2, 1))
    a.label("done")
    a.emit(m.t_bx_lr())
    a.label("invalid")
    a.emit(m.t_movs_imm(0, 70))
    a.emit(m.t_bx_lr())
    a.align4()
    a.label("codes")
    a.word(_decode().labels["wire"])
    return a


def _boot():
    # Keep validation of the independent base byte in the original loop
    # at E9A6. Only even extended values may bypass its legacy switch.
    a = m.Asm(F + 0xE95C)
    a.emit(m.t_ldrb_reg(7, 1, 5))
    a.emit(m.t_cmp_imm(7, 60))
    a.branch("bhi", F + 0xE9A2)
    a.emit(m.t_lsrs_imm(3, 7, 1))
    a.branch("bcs", F + 0xE9A2)
    a.emit(m.t_cmp_imm(7, 42))
    a.branch("bls", F + 0xE9A6)
    a.emit(m.t_strb_reg(0, 2, 5))
    a.branch("b", F + 0xE9D0)
    return a


def _mini():
    # Replace a 22-way switch with eight digit triples and 3 fractional
    # glyphs. Use the same signed decimal offset as the large readout.
    a = m.Asm(F + 0x60F2)
    a.emit(m.t_mov(0, 2))
    a.emit(m.t_cmp_imm(0, 60))
    a.branch("bhi", "invalid")
    a.emit(m.t_lsrs_imm(1, 0, 1))
    a.branch("bcc", "start")
    a.label("invalid")
    a.emit(m.t_movs_imm(0, 42))
    a.label("start")
    a.emit(m.t_movs_imm(1, 0))
    a.adr_pc(3, "den")
    a.label("round")
    a.emit(m.t_cmp_reg(1, 0))
    a.branch("bhs", "digits")
    a.emit(m.t_adds_imm8(3, 3))
    a.emit(m.t_adds_imm8(1, 6))
    a.emit(m.t_cmp_imm(1, 42))
    a.branch("blo", "round")
    a.label("digits")
    a.emit(m.t_ldrb_imm(7, 3))
    a.emit(m.t_ldrb_imm(6, 3, 1))
    a.emit(m.t_ldrb_imm(5, 3, 2))
    a.emit(m.t_movs_imm(4, 0))
    a.emit(m.t_subs_reg(1, 1, 0))
    a.branch("beq", "draw")
    a.emit(m.t_movs_imm(4, 1))
    a.label("draw")
    a.branch("b", F + 0x61B4)
    a.align4()
    a.label("den")
    for i in range(8):
        a.emit(bytes(map(int, f"{1 << i:03d}")))

    # r0 = requested, r1 = displayed base. Both are in sixths of a stop.
    a.label("difference")
    a.emit(m.t_movs_imm(2, 0x41))
    a.emit(m.t_subs_reg(1, 1, 0))
    a.branch("bcs", "magnitude")
    a.emit(m.t_movs_imm(2, 0x40))
    a.emit(m.t_movs_imm(0, 0))
    a.emit(m.t_subs_reg(1, 0, 1))
    a.label("magnitude")
    a.emit(m.t_movs_imm(5, 0))
    a.label("whole")
    a.emit(m.t_cmp_imm(1, 6))
    a.branch("blo", "part")
    a.emit(m.t_subs_imm8(1, 6))
    a.emit(m.t_adds_imm8(5, 1))
    a.branch("b", "whole")
    a.label("part")
    a.emit(m.t_movs_imm(4, 0))
    a.emit(m.t_cmp_imm(1, 0))
    a.branch("beq", "return")
    a.emit(m.t_movs_imm(4, 3))
    a.emit(m.t_cmp_imm(1, 2))
    a.branch("beq", "return")
    a.emit(m.t_movs_imm(4, 7))
    a.label("return")
    a.emit(m.t_bx_lr())

    a.label("small")
    a.emit(m.t_ldr_sp(0, 24))
    a.emit(m.t_uxtb(0, 0))
    a.emit(m.t_movs_imm(1, 0))
    a.label("base")
    a.emit(m.t_adds_imm8(1, 6))
    a.emit(m.t_cmp_reg(1, 0))
    a.branch("bhs", "base_done")
    a.emit(m.t_cmp_imm(1, 42))
    a.branch("blo", "base")
    a.label("base_done")
    a.emit(m.t_push(1 << 6, lr=True))
    a.bl("difference")
    a.emit(m.t_ldr_sp(0, 28))
    a.emit(m.t_pop(1 << 6, pc=True))
    return a


def patches(raw, extended=True):
    def patch(start, end, expected, code, desc):
        original = raw[start - 0x3000 : end - 0x3000] if raw else bytes(end - start)
        actual = hashlib.sha256(original).hexdigest()[:16] if len(original) > 16 else original.hex()
        if len(code) > len(original) or (raw and actual != expected):
            raise ValueError(f"unexpected G3 site {start:x}, length {len(code)}/{len(original)}")
        return F + start, original, code.ljust(end - start, b"\0"), "G3 M: " + desc

    drive = _drive()
    decode = _decode(extended)
    mini = _mini()
    for power, extra, end, digest, desc in (
        (decode, shoot_g3.prep(), 0xF2AC, "c12b4011362f8ee1", "receiver and shot preparation"),
        (_encode(extended), shoot_g3.menu(), 0xF35C, "0f009baa10798437", "sender and SHT menu"),
    ):
        if power.here() > extra.base:
            raise ValueError("G3 radio and shooting controls overlap")
        code = power.finish().ljust(extra.base - power.base, b"\0") + extra.finish()
        yield patch(power.base - F, end, digest, code, desc)
    if not extended:
        return
    for asm, end, digest, desc in (
        (drive, 0x8E74, "e37e316fc5f470d4", "M22 and HSS"),
        (_boot(), 0xE990, "459df8613e7319b8", "restore"),
        (mini, 0x61B4, "fd6be32a304d67a5", "group readout"),
    ):
        yield patch(asm.base - F, end, digest, asm.finish(), desc)
    for start, end, guard, fn, target in (
        (0x5272, 0x527A, "2a2f72d0ff2f24d1", decode.labels["dim"], 0x56FC),
        (0xBE32, 0xBE3A, "2a2f24d1282020e0", decode.labels["bright"], 0xC2C8),
        (0xF5F6, 0xF606, "c208d2005a54400723d008325a5420e0", decode.labels["denominator"], 0xF648),
        (0xF608, 0xF60C, "fff7f8fd", decode.labels["multi"], 0),
        (0xDC94, 0xDC9E, "fbf7a4f820784000285a", drive.labels["m"], 0xDC9E),
        (0x9392, 0x93A0, "fff725fd0548054900784000085a", drive.labels["m"], 0x93A0),
        (0xDE1A, 0xDE26, "faf7e1ff1d481d4900784000", drive.labels["hss"], 0xDE28),
        (0x620C, 0x6210, "05984122", mini.labels["small"], 0),
    ):
        code = m.t_bl(F + start, fn)
        if target:
            code += m.t_b(start + 4, target)
        yield patch(start, end, guard, code, f"call {fn:#x}")
    yield patch(
        0x930A,
        0x931A,
        "fff769fd084808490078084a4000085a",
        m.t_bl(F + 0x930A, drive.labels["hss"])
        + m.t_b(0x930E, 0x9314)
        + b"\0" * 4
        + bytes.fromhex("084a")
        + m.t_b(0x9316, 0x931A),
        "HSS group",
    )
    yield patch(
        0x75B0,
        0x75DE,
        "fabc507025ee2bbc",
        m.t_cmp_reg(1, 0)
        + m.t_b_cond(0, 0x75B2, 0x7530)
        + m.t_bl(F + 0x75B4, mini.labels["difference"])
        + m.t_b(0x75B8, 0x75DE),
        "signed offset",
    )
    for va in (0x621E, 0x75E8):
        yield patch(va, va + 2, "0022", m.t_mov(2, 5), "whole stops")


def verify(image, extended):
    """Run both local and radio paths. No timer or metering stubs."""
    from unicorn.arm_const import UC_ARM_REG_R0 as r0
    from unicorn.arm_const import UC_ARM_REG_R1 as r1
    from unicorn.arm_const import UC_ARM_REG_R2 as r2
    from unicorn.arm_const import UC_ARM_REG_R5 as r5

    def run(addr, regs=None, ram=None, stop=None, stubs=None):
        return m.run_uc_call(
            image,
            F + addr,
            regs=regs,
            ram_init=ram,
            stubs=stubs,
            stop_addr=F + stop if stop else m.UC_SENTINEL,
        )

    group = 0x20000434
    mode = 0x20000402
    limit = 60 if extended else 42
    ok = True
    for i, wire in enumerate(WIRE):
        ui = min(i * 2, limit)
        cpu = run(0xF35C, {r0: 10, r1: 0xBC, r2: wire}, {group: b"\1", mode: b"\1"})
        ok &= cpu.mem_read(POWER + 1, 1)[0] == ui
        ok &= run(0xF2AC, {r0: ui}).reg_read(r0) == WIRE[ui // 2]
        if extended:
            ok &= cpu.mem_read(POWER + 5, 1)[0] == min(42, ((ui + 4) // 6) * 6)
        cpu = run(0xF35C, {r0: 10, r1: 0xBD, r2: wire}, {group: b"\1", mode: b"\2"})
        ok &= cpu.mem_read(POWER + 9, 1)[0] == min(42, ui)
    ok &= all(run(fn, {r0: 255}).reg_read(r0) == 255 for fn in (0xF1FC, 0xF2AC))
    yield ok, "G3 BC, BD, M wire coding and OFF"
    if not extended:
        return

    ok = True
    for i, wire in enumerate(WIRE):
        ui = 2 * i
        base = min(42, ((ui + 4) // 6) * 6)
        ram = {POWER: bytes([ui]), POWER + 4: bytes([base]), mode: b"\1"}
        if i <= 21:
            normal, fast = (
                struct.unpack_from("<H", image, addr - 0x3000 + 42 - ui)[0]
                for addr in (0x160AA, 0x161A0)
            )
        else:
            normal = struct.unpack_from("<H", image, 0x160D6 - 0x3000 + 2 * (100 - wire))[0]
            fast = 0x2821 - (ui - 42)
        for entry, stop in ((0x9388, None), (0xDC78, 0xDC9E), (0x9300, None), (0xDD84, None)):
            cpu = run(entry, ram=ram, stop=stop)
            ok &= cpu.mem_read(THERMAL, 1)[0] == max(21 - i, 0)
            if entry in (0x9300, 0xDD84):
                ok &= (cpu.mem_read(0x20000482, 1)[0], cpu.mem_read(0x20000466, 1)[0]) == (
                    fast & 255,
                    fast >> 8,
                )
            else:
                ok &= cpu.reg_read(r0) == normal
        for entry, stop, after in (
            (0x50F8, 0x56FC, min(60, ui + 2)),
            (0xBCC4, 0xC2C8, max(0, ui - 2)),
        ):
            cpu = run(entry, ram={**ram, 0x2000041C: b"\2"}, stop=stop)
            ok &= cpu.mem_read(POWER, 1)[0] == after
        cpu = run(0xE956, {r5: 0}, ram, 0xE9E2)
        ok &= cpu.mem_read(POWER, 1)[0] == ui and cpu.mem_read(POWER + 4, 1)[0] == base
        if ui > 42:
            for fn in (0x74A4, 0x60DA):
                events = []
                stubs = {
                    F + at: lambda u, events=events: events.append(u.reg_read(r2))
                    for at in (0x636C, 0x640C, 0x6440, 0x6474)
                }
                cpu = run(fn, {r0: 4, r1: 111, r2: ui}, ram, stubs=stubs)
                ok &= events[5:9] == [0x40, (ui - 42) // 6, 0x3F, (0, 3, 7)[i % 3]]
                ok &= cpu.mem_read(POWER, 1)[0] == ui
    yield ok, "G3 M through 1/1024: dial, save validation, LCD, HSS, M and thermal index"
