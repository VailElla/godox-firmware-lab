"""TT350/V350 two-digit SH menu and preparation-time group settings."""

from __future__ import annotations

import struct

from . import cm0_flash as m


def storage(t, s, clear_opt):
    """Preserve the EEPROM slot of the group letter across upgrades.

    SH follows oP in RAM. The group byte is still hidden from the cursor.
    In EEPROM those last two bytes are reversed: SH occupies the unused
    slot after the group. Keep all of the existing change-only writes.
    """
    n = len(s.cfn_max_table)
    slot = 0x13 + n + 2
    setting = s.settings_base - 0x20000000 + n + 2
    mapping = dict(t.ee_save_entries)
    if mapping[slot] != setting or slot + 1 in mapping or slot + 1 >= 0x1C:
        raise ValueError("unexpected EEPROM layout")
    mapping[slot] = setting + 1
    mapping[slot + 1] = setting
    runs = []
    for address, value in sorted(mapping.items()):
        if runs and runs[-1][0] + runs[-1][1] == address and runs[-1][2] + runs[-1][1] == value:
            runs[-1][1] += 1
        else:
            runs.append([address, 1, value])

    a = m.Asm(t.ee_save_va)
    a.branch("bne", "exit")
    if t.ee_save_extra_bne:
        a.emit(t.orig_ee_save_head[2:8])
        a.branch("bne", "exit")
        a.emit(t.orig_ee_save_head[10:12])
    else:
        a.emit(t.orig_ee_save_head[2:6])
    a.adr_pc(5, "table")
    a.label("run")
    a.emit(m.t_ldrb_imm(4, 5))
    a.emit(m.t_cmp_imm(4, 0))
    a.branch("beq", "done")
    a.emit(m.t_ldrh_imm(6, 5, 2))
    a.emit(m.t_movs_imm(0, 0x20))
    a.emit(m.t_lsls_imm(0, 0, 24))
    a.emit(m.t_adds_reg(6, 6, 0))
    a.label("byte")
    a.emit(m.t_mov(0, 4))
    a.bl(t.ee_rd_va)
    a.emit(m.t_ldrb_imm(1, 6))
    a.emit(m.t_cmp_reg(0, 1))
    a.branch("beq", "next")
    a.emit(m.t_mov(0, 4))
    a.bl(t.ee_wr_va)
    a.label("next")
    a.emit(m.t_adds_imm8(4, 1))
    a.emit(m.t_adds_imm8(6, 1))
    a.emit(m.t_ldrb_imm(0, 5, 1))
    a.emit(m.t_cmp_reg(4, 0))
    a.branch("blo", "byte")
    a.emit(m.t_adds_imm8(5, 4))
    a.branch("b", "run")
    a.label("done")
    a.label("exit")
    a.emit(m.t_pop(0x70, pc=True))
    a.align4()
    a.label("table")
    for run in runs:
        a.emit(struct.pack("<BBH", run[0], run[0] + run[1], run[2]))
    a.emit(b"\x00\x00")

    a.label("load")
    a.emit(m.t_cmp_imm(0, slot))
    a.branch("blo", "read")
    a.emit(m.t_movs_imm(1, slot * 2 + 1))
    a.emit(m.t_subs_reg(0, 1, 0))
    a.label("read")
    a.emit(m.t_push(0x10, lr=True))
    a.bl(t.ee_rd_va)
    a.emit(m.t_pop(0x10, pc=True))

    a.label("label")
    a.emit(m.t_cmp_imm(0, n + 2))
    a.branch("bne", "op")
    a.emit(m.t_movs_imm(0, 0x14))  # S
    a.emit(m.t_movs_imm(2, 0x1C))  # H
    a.emit(m.t_bx_lr())
    a.label("op")
    a.emit(m.t_push(0x10, lr=True))
    a.bl(clear_opt)
    a.emit(m.t_pop(0x10, pc=True))

    _prep(a, s.device["id"], t.ee_save_va + (0x30C if t.ee_save_extra_bne else 0x304), n + 2)
    blob = a.finish()
    cap = len(t.orig_ee_save_head)
    if len(blob) > cap:
        raise ValueError(f"SH storage overflow: {len(blob)} > {cap}")
    return blob + m.t_nop() * ((cap - len(blob)) // 2), a.labels


def p_storage(rom):
    # P has a 52-byte record. The group field is 1..16, so 33..48 can
    # represent the same groups with SH=On. Reject erased/invalid records.
    import hashlib

    start = 0x08004442
    end = 0x08004504
    original = rom[start - m.BASE : end - m.BASE]
    if hashlib.sha256(original).hexdigest()[:16] != "e920166b64a71ac2":
        raise ValueError("unexpected TT350P save routine")
    a = m.Asm(start)
    a.emit(m.t_push(0xF0))
    a.ldr_pc(1, "group")
    a.emit(m.t_ldrb_imm(1, 1))
    a.emit(m.t_adds_imm8(1, 1))
    a.ldr_pc(2, "shot")
    a.emit(m.t_ldrb_imm(2, 2))
    a.emit(m.t_cmp_imm(2, 1))
    a.branch("bne", "single")
    a.emit(m.t_adds_imm8(1, 32))
    a.label("single")
    a.emit(m.t_strb_imm(1, 0, 15))
    a.emit(m.t_adds_imm8(0, 16))
    a.adr_pc(4, "fields")
    a.emit(m.t_movs_imm(5, 6))
    a.emit(m.t_movs_imm(6, 5))
    a.label("field")
    a.emit(m.t_ldr_imm(1, 4))
    a.emit(m.t_movs_imm(2, 0))
    a.label("copy")
    a.emit(m.t_ldrb_reg(3, 1, 2))
    a.emit(m.t_strb_reg(3, 0, 2))
    a.emit(m.t_adds_imm8(2, 1))
    a.emit(m.t_cmp_reg(2, 6))
    a.branch("blo", "copy")
    a.emit(m.t_adds_reg(0, 0, 6))
    a.emit(m.t_adds_imm8(4, 4))
    a.emit(m.t_subs_imm8(5, 1))
    a.branch("bhi", "field")
    a.branch("bmi", "exit")
    a.emit(m.t_movs_imm(6, 6))
    a.branch("b", "field")
    a.label("exit")
    a.emit(m.t_subs_imm8(0, 52))
    a.emit(m.t_pop(0xF0))
    a.emit(m.t_bx_lr())

    a.label("restore")
    a.emit(m.t_ldrb_imm(0, 1))
    a.emit(m.t_movs_imm(3, 0))
    a.emit(m.t_subs_imm8(0, 33))
    a.emit(m.t_cmp_imm(0, 16))
    a.branch("bhs", "legacy")
    a.emit(m.t_movs_imm(3, 1))
    a.branch("b", "store")
    a.label("legacy")
    a.emit(m.t_adds_imm8(0, 32))
    a.label("store")
    a.ldr_pc(1, "shot")
    a.emit(m.t_strb_imm(3, 1))
    a.emit(m.t_bx_lr())

    _prep(a, "tt350p", "shot", 0)
    a.align4()
    a.label("fields")
    for offset in (0x168, 0x16C, 0x170, 0x164, 0x174, 0x178, 0x49C):
        a.word(0x20000000 + offset)
    a.label("group")
    a.word(0x20000FF5)
    a.label("shot")
    a.word(0x200004A2)
    if a.here() > end:
        raise ValueError("TT350P save overflow")
    return (
        start,
        original,
        a.finish().ljust(len(original), b"\0"),
        "SH: save group and shooting mode",
    ), a.labels


# The C versions call the A9 sender directly to establish the profile.
# Other versions have a dedicated mode refresh subroutine. In ALL use
# the existing complete refresh, never the test pulse or the fire ISR.
# Full refresh, original mode refresh (0 for direct), profile, call sites.
_PREP = {
    "tt350c": (0xB3DC, 0, 1, (0xDD22, 0xDD5A, 0xDD7C, 0xDEB0, 0xDF0A, 0xDF22)),
    "v350c": (0xB54C, 0, 1, (0xDE92, 0xDECA, 0xDEEC, 0xE020, 0xE07A, 0xE092)),
    "tt350f": (0xAC10, 0xBB10, 5, (0x57D2, 0xCF72, 0xCF98)),
    "v350f": (0xAD5C, 0xBC5C, 5, (0x5822, 0xD10E, 0xD134)),
    "tt350n": (0xA900, 0xB3F4, 2, (0xCBD4,)),
    "v350n": (0xAA90, 0xB580, 2, (0xCD96,)),
    "tt350o": (0xAF04, 0xB8A8, 4, (0x5A5E, 0xD38E, 0xD448, 0xD498)),
    "v350o": (0xB07C, 0xBA20, 4, (0x5AAA, 0xD552, 0xD60C, 0xD65C)),
    "tt350p": (0xAFCC, 0xBC3C, 6, (0x3F8A, 0xC9DA, 0xD6F2)),
    "tt350s": (0xADD4, 0xBAFC, 3, (0x3C8E, 0xCFD4)),
    "v350s": (0xAF8C, 0xBCB4, 3, (0x3D6E, 0xD1A4)),
}
F = 0x08000000


def _prep(a, device, literal, index):
    from cm0_dfuse_native_ttl import _MODEL_SPECS

    full, original, profile, _ = _PREP[device]
    tx = _MODEL_SPECS[device]["send_prop"]
    a.label("prep")
    a.emit(m.t_push(0x10, lr=True))
    if not original:
        a.bl(tx)
    a.ldr_pc(0, literal)
    a.emit(m.t_ldrb_imm(0, 0, index))
    a.emit(m.t_cmp_imm(0, 1))
    a.branch("bne", "one")
    if original:
        a.emit(m.t_movs_imm(0, 80))
        a.emit(m.t_movs_imm(1, 0xC0))
        a.emit(m.t_movs_imm(2, profile))
        a.bl(tx)
    a.bl(F + full)
    if original:
        a.emit(m.t_pop(0x10, pc=True))
    a.label("one")
    if original:
        a.bl(F + original)
    a.emit(m.t_pop(0x10, pc=True))


def calls(device, helper):
    from cm0_dfuse_native_ttl import _MODEL_SPECS

    _, original, _, sites = _PREP[device]
    target = F + original if original else _MODEL_SPECS[device]["send_prop"]
    for off in sites:
        yield (
            F + off,
            m.t_bl(F + off, target),
            m.t_bl(F + off, helper),
            "SH: refresh groups during preparation",
        )


def verify(device, image, settings, index):
    from cm0_dfuse_native_ttl import _MODEL_SPECS
    from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
    from unicorn.arm_const import UC_ARM_REG_LR as lr
    from unicorn.arm_const import UC_ARM_REG_PC as pc
    from unicorn.arm_const import UC_ARM_REG_R0 as r0
    from unicorn.arm_const import UC_ARM_REG_R1 as r1
    from unicorn.arm_const import UC_ARM_REG_R2 as r2
    from unicorn.arm_const import UC_ARM_REG_SP as sp

    from .cm0_dfuse import _xpro_decode_bl

    full, mode, brand, entries = _PREP[device]
    profile = _MODEL_SPECS[device]
    tx = profile["send_prop"]
    driver = _xpro_decode_bl(image[tx + 20 - m.BASE : tx + 24 - m.BASE], tx + 20)
    buf = struct.unpack_from("<I", image, tx + 28 - m.BASE)[0]

    def ptr(delta):
        loc = F + full + delta
        reg = image[loc - m.BASE + 1]
        if not 0x48 <= reg <= 0x4F:
            raise ValueError("full refresh literal moved")
        lit = ((loc + 4) & ~3) + 4 * image[loc - m.BASE]
        return struct.unpack_from("<I", image, lit - m.BASE)[0]

    if mode:
        modes, power, enabled = ptr(0x16), ptr(0xCE), ptr(0x10)
    else:
        modes, power, enabled = ptr(0x10), ptr(0x5A), ptr(0x6A)
    u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    u.mem_map(F, 0x20000)
    u.mem_map(0x20000000, 0x4000)
    u.mem_write(m.BASE, image)
    frames = []

    def capture(cpu, address, size, data):
        if address == driver:
            frames.append(bytes(cpu.mem_read(buf, 4)))
        cpu.reg_write(pc, cpu.reg_read(lr))

    for fn in (profile["canon_dly"], driver):
        u.hook_add(UC_HOOK_CODE, capture, begin=fn, end=fn)
    u.mem_write(ptr(2), b"\3")
    u.mem_write(ptr(10), b"\1")
    u.mem_write(modes, bytes((1, 0, 1, 1) if mode else (0, 1, 2)))
    u.mem_write(power, bytes([42 if mode else 56] * 4))
    u.mem_write(enabled, bytes([1, 1, 1, 0]))
    ok = True
    for flag in (0, 1, 1, 0):
        u.mem_write(settings + index, bytes([flag]))
        for entry in entries:
            frames.clear()
            for r, val in ((r0, 80), (r1, 192), (r2, brand), (lr, 1), (sp, 0x20003F00)):
                u.reg_write(r, val)
            u.emu_start(F + entry + 1, F + entry + 4, count=10000)
            ok &= u.reg_read(pc) == F + entry + 4 and u.reg_read(sp) == 0x20003F00
            ok &= frames[:1] == [bytes((169, 80, 192, brand))]
            ok &= not any(frame[2] == 0xB4 for frame in frames)
            if flag:
                ok &= frames[1:] == [
                    bytes((169, g, k, v))
                    for g, k, v in (
                        (10, 177, 0),
                        (11, 177, 1),
                        (12, 177, 1),
                        (11, 188, 70),
                        (12, 188, 255),
                    )
                ]
            else:
                ok &= not any(frame[2] == 0xBC for frame in frames)
    return ok, "SH preparation through the A9 driver: One, All, repeated All, One; TTL/M/OFF"
