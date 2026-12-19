"""V860II-N G3, independent SHT row on the existing third C.Fn page."""

from __future__ import annotations

from . import cm0_flash as m

F = 0x08000000
# The RAM vector tail is already reserved by this board profile. Radio
# state occupies 0xc0..0xeb. settings[10] is a live peripheral variable.
FLAG = 0x200000FC
PREP = F + 0xF274
MENU = F + 0xF2C8
DRAW = F + 0x13DF4


def prep():
    a = m.Asm(PREP)
    a.emit(m.t_push(1 << 4, lr=True))
    a.ldr_pc(0, "flag")
    a.emit(m.t_ldrb_imm(0, 0))
    a.emit(m.t_cmp_imm(0, 1))
    a.branch("bne", "stock")
    a.ldr_pc(0, "role")
    a.emit(m.t_ldrb_imm(0, 0))
    a.emit(m.t_cmp_imm(0, 3))
    a.branch("bne", "stock")
    a.emit(m.t_movs_imm(2, 2))
    a.emit(m.t_movs_imm(1, 0xC0))
    a.emit(m.t_movs_imm(0, 80))
    a.bl(F + 0xE5B0)
    # Full parameter sync used by the test button, without the test fire.
    # Includes B1 for TTL, BC for M/OFF, and BD/BE/BF in Multi.
    a.bl(F + 0xF7C8)
    a.emit(m.t_pop(1 << 4, pc=True))
    a.label("stock")
    a.bl(F + 0x10E7C)
    a.emit(m.t_pop(1 << 4, pc=True))
    a.align4()
    a.label("flag")
    a.word(FLAG)
    a.label("role")
    a.word(0x20000431)
    return a


def menu():
    a = m.Asm(MENU)
    # Do not store the new setting in the byte after the existing table.
    # Both menu handlers save the same r3-r7,LR at entry.
    a.label("dec")
    a.emit(m.t_ldrb_imm(1, 0))
    a.emit(m.t_cmp_imm(1, 10))
    a.branch("beq", "toggle")
    a.emit(m.t_ldrb_reg(3, 2, 1))
    a.emit(m.t_bx_lr())
    a.label("inc")
    a.emit(m.t_cmp_imm(1, 10))
    a.branch("beq", "toggle")
    a.emit(m.t_ldrb_reg(3, 2, 1))
    a.emit(m.t_adds_ri(3, 3, 1))
    a.emit(m.t_bx_lr())
    a.label("toggle")
    a.ldr_pc(0, "flag")
    a.emit(m.t_ldrb_imm(2, 0))
    a.emit(m.t_movs_imm(3, 1))
    a.emit(m.t_eors(2, 3))
    a.emit(m.t_strb_imm(2, 0))
    a.emit(m.t_pop(0xF8, pc=True))

    # Pack into a reserved zero byte of the original 64-byte record.
    a.label("save")
    a.emit(m.t_strb_imm(2, 1, 2))
    a.ldr_pc(3, "flag")
    a.emit(m.t_ldrb_imm(3, 3))
    a.emit(m.t_strb_imm(3, 1, 3))
    a.emit(m.t_bx_lr())
    a.label("load")
    a.emit(m.t_push(1 << 4, lr=True))
    a.bl(F + 0x145D4)
    a.ldr_pc(1, "record")
    a.emit(m.t_ldrb_imm(1, 1))
    a.emit(m.t_cmp_imm(1, 1))
    a.branch("bls", "store")
    a.emit(m.t_movs_imm(1, 0))
    a.label("store")
    a.ldr_pc(2, "flag")
    a.emit(m.t_strb_imm(1, 2))
    a.emit(m.t_pop(1 << 4, pc=True))
    a.label("reset")
    a.ldr_pc(1, "flag")
    a.emit(m.t_movs_imm(0, 0))
    a.emit(m.t_strb_imm(0, 1))
    a.emit(m.t_push(1 << 4, lr=True))
    a.bl(F + 0x5824)
    a.emit(m.t_pop(1 << 4, pc=True))
    a.label("clear")
    a.ldr_pc(1, "flag")
    a.emit(m.t_strb_imm(5, 1))
    for off in (7, 8, 9):
        a.emit(m.t_strb_imm(5, 4, off))
    a.emit(m.t_bx_lr())
    a.label("row")
    a.emit(m.t_push(0x70, lr=True))
    a.bl(F + 0x13DD0)
    a.emit(m.t_movs_imm(6, 5))
    a.adr_pc(4, "glyphs")
    a.bl(DRAW)
    a.ldr_pc(0, "flag")
    a.emit(m.t_ldrb_imm(0, 0))
    a.emit(m.t_movs_imm(1, 1))
    a.emit(m.t_ands(0, 1))
    a.emit(m.t_lsls_imm(0, 0, 2))
    a.adr_pc(4, "one")
    a.emit(m.t_adds_reg(4, 4, 0))
    a.bl(DRAW)
    a.emit(m.t_pop(0x70, pc=True))
    a.align4()
    a.label("glyphs")
    a.emit(bytes((138, 28, 17, 29)))  # SHT
    a.label("one")
    a.emit(bytes((61, 24, 23, 14, 61, 10, 21, 21)))  # ONE / ALL
    a.label("flag")
    a.word(FLAG)
    a.label("record")
    a.word(0x20000F64 + 0x3B)
    return a


def patches():
    labels = menu().labels
    for site, old, fn in (
        (0x516C, "0178535c", labels["dec"]),
        (0xBD3E, "535c5b1c", labels["inc"]),
        (0x4ED0, "8a70ca70", labels["save"]),
        (0xE910, "05f060fe", labels["load"]),
        (0x13C64, "fdf70af9", PREP),
    ):
        yield F + site, bytes.fromhex(old), m.t_bl(F + site, fn), "SHT: ONE / ALL"


def verify(image, handlers):
    from unicorn.arm_const import UC_ARM_REG_PC
    from unicorn.arm_const import UC_ARM_REG_R0 as r0
    from unicorn.arm_const import UC_ARM_REG_R1 as r1
    from unicorn.arm_const import UC_ARM_REG_R2 as r2

    ok = True
    for active in (0, 1):
        ram = {
            FLAG: bytes([active]),
            0x20001039: b"\2\x4a",
            0x20000430: b"\x0a",
            handlers.ui_base + handlers.off_open: b"\1",
            handlers.ui_base + handlers.off_edit: b"\1",
        }
        for turn in (handlers.dec_entry, handlers.inc_entry):
            cpu = m.run_uc_call(
                image, turn, ram_init=ram, stubs={s: lambda u: None for s in handlers.stubs}
            )
            ok &= cpu.reg_read(UC_ARM_REG_PC) == m.UC_SENTINEL
            ok &= (
                cpu.mem_read(FLAG, 1)[0] == 1 - active and cpu.mem_read(0x20001039, 2) == b"\2\x4a"
            )
        cpu = m.run_uc_call(image, F + 0x4D90, regs={r0: 0x20000FAC}, ram_init=ram)
        buf = bytes(cpu.mem_read(0x20000FAC, 64))
        cpu = m.run_uc_call(
            image, F + 0xE910, ram_init={0x20000F64: buf, FLAG: b"\xff"}, stop_addr=F + 0xE914
        )
        ok &= cpu.mem_read(FLAG, 1)[0] == active and cpu.mem_read(0x20001039, 1)[0] == 2
        for mode in (1, 2):
            frames = []

            def record(cpu, frames=frames):
                frames.append(tuple(cpu.reg_read(r) & 255 for r in (r0, r1, r2)))

            stubs = {
                F + 0xE5B0: record,
                F + 0x141B8: lambda u: None,
                F + 0x10E7C: lambda u, frames=frames: frames.append("stock"),
            }
            ram.update(
                {
                    0x20000431: b"\3",
                    0x20000402: bytes([mode]),
                    0x20000403: b"\0\1\1",
                    0x20000446: b"\1\1\0",
                    0x2000040F: b"\x2a",
                }
            )
            cpu = m.run_uc_call(
                image, F + 0x13C64, ram_init=ram, stubs=stubs, stop_addr=F + 0x13C68
            )
            if not active:
                ok &= frames == ["stock"]
            elif mode == 1:
                ok &= frames == [
                    (80, 0xC0, 2),
                    (0, 0xB1, 0),
                    (1, 0xB1, 1),
                    (2, 0xB1, 1),
                    (1, 0xBC, 70),
                    (2, 0xBC, 255),
                ]
            else:
                ok &= frames == [
                    (80, 0xC0, 2),
                    (80, 0xB1, 2),
                    (0, 0xBD, 0),
                    (1, 0xBD, 0),
                    (2, 0xBD, 255),
                    (80, 0xBE, 0),
                    (80, 0xBF, 0),
                ]
    return ok, "G3 SHT: menu, storage, One and All preparation (TTL, M, Off, Multi)"
