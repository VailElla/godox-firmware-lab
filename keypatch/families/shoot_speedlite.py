"""C.Fn SHOOT on the V1, V1 Pro and V860 III.

Share the original parameter layout and the existing A9 encoder. Two
unrolled byte-copy sequences leave room for the additional row and the
preparation hooks. Every original field and call site is checked before
reuse. No additional flash page, record, ISR or RF packet type.
"""

from __future__ import annotations

import hashlib
import struct

from . import cm0_flash as m

F = 0x08000000


def _fields(rom, site, writing, pro):
    # Six arrays of five bytes followed by fourteen C.Fn bytes in the
    # record at +0x10..0x3b. The two adjacent halfwords are not padding.
    size = 234 if writing else 230
    start = site - m.BASE
    body = bytearray(rom[start : start + size])
    fields = []
    for delta in (0, 0x1A, 0x34, 0x4E, 0x6C, 0x86, 0xA0):
        pool = ((site + delta + 4) & ~3) + body[delta] * 4
        fields.append(struct.unpack_from("<I", rom, pool - m.BASE)[0])
        body[delta] = 0
    digest = ("88bd61d4461bf8b5" if pro else "b34fd0d0dc3a2795") if writing else "bfc81aeec308ab6a"
    if hashlib.sha256(body).hexdigest()[:16] != digest:
        raise ValueError(f"unexpected C.Fn persistence layout at {site:#x}")
    return fields, site + size


def _copy(a, fields, writing, packed, end):
    # No word accesses to the settings arrays. Several are unaligned.
    a.emit(m.t_push(0xFB))  # r0,r1,r3-r7
    a.emit(m.t_mov(4, 0 if writing else 1))
    a.emit(m.t_adds_imm8(4, 16))
    a.adr_pc(5, "fields")
    a.emit(m.t_movs_imm(6, 6))
    a.emit(m.t_movs_imm(7, 5))
    a.label("array")
    a.emit(m.t_ldr_imm(2, 5))
    a.emit(m.t_movs_imm(3, 0))
    a.label("byte")
    a.emit(m.t_ldrb_reg(0, 2 if writing else 4, 3))
    a.emit(m.t_strb_reg(0, 4 if writing else 2, 3))
    a.emit(m.t_adds_imm8(3, 1))
    a.emit(m.t_cmp_reg(3, 7))
    a.branch("blo", "byte")
    a.emit(m.t_adds_reg(4, 4, 7))
    a.emit(m.t_adds_imm8(5, 4))
    a.emit(m.t_subs_imm8(6, 1))
    a.branch("bhi", "array")
    a.branch("bmi", "done")
    a.emit(m.t_movs_imm(7, 14))
    a.branch("b", "array")
    a.label("done")
    if packed:
        # On C the last two bytes already contain KEY and NO-OPT. Encode
        # ALL as a tagged pair A4/A5, and map every legacy value to ONE.
        if writing:
            a.emit(m.t_ldrb_imm(1, 2, 14))
            a.emit(m.t_cmp_imm(1, 1))
            a.branch("bne", "old")
            a.emit(m.t_adds_imm8(0, 0xA4))
            a.emit(m.t_subs_imm8(4, 1))
            a.emit(m.t_strb_imm(0, 4))
        else:
            a.emit(m.t_movs_imm(1, 0))
            a.emit(m.t_strb_imm(1, 2, 14))
            a.emit(m.t_subs_imm8(0, 0xA4))
            a.emit(m.t_cmp_imm(0, 1))
            a.branch("bhi", "old")
            a.emit(m.t_strb_imm(0, 2, 13))
            a.emit(m.t_movs_imm(1, 1))
            a.emit(m.t_strb_imm(1, 2, 14))
        a.label("old")
    a.emit(m.t_pop(0xFB))
    a.branch("b", end)
    a.align4()
    a.label("fields")
    for addr in fields:
        a.word(addr)


def _row(a, idx, draw, off):
    # Called for added entries only. The native list page is idx // 4.
    # r4 returns the chosen ONE/ALL or ordinary OFF/ON string table.
    a.label("row")
    a.emit(m.t_push(1 << 3, lr=True))
    a.emit(m.t_cmp_imm(7, idx & ~3))
    a.branch("blo", "other")
    a.adr_pc(4, "title")
    a.emit(m.t_movs_imm(5, 2 + 2 * (idx % 4)))
    a.emit(m.t_movs_imm(6, 2))
    a.bl(draw)
    a.emit(m.t_cmp_imm(7, idx))
    a.branch("bne", "other")
    a.adr_pc(4, "states")
    a.emit(m.t_pop(1 << 3, pc=True))
    a.label("other")
    a.ldr_pc(4, "off")
    a.emit(m.t_pop(1 << 3, pc=True))
    a.align4()
    a.label("off")
    a.word(off)

    def line(x, chars):
        for c in chars:
            a.emit(bytes([x, ord(c) - 55]))
            x += 7
        a.emit(b"\xff")

    a.label("title")
    line(14, "SHOOT")
    a.align4()
    a.label("states")
    line(90, "ONE")
    line(90, "ALL")


def build(rom, spec, ext, header):
    pro = ext["fs0f_kind"] == "pro"
    save = ext["fs0f_hook_site"] + (8 if pro else 6)
    load = ext["fl_entry"] + 0x74
    fields, end_save = _fields(rom, save, True, pro)
    restored, end_load = _fields(rom, load, False, pro)
    if (
        fields != restored
        or fields[0] != ext["sa_gpwr"]
        or fields[3] != ext["sa_gmode"]
        or fields[-1] != spec["settings_base"]
    ):
        raise ValueError("unexpected parameter block pointers")
    idx = ext["opt_idx"] + 1
    cap = spec["cfn_max_table_addr"] - m.BASE + idx
    if idx > 14 or rom[cap] != 1:
        raise ValueError("missing spare binary C.Fn entry")
    out = []
    write, read = m.Asm(save), m.Asm(load)
    for asm, end in ((write, end_save), (read, end_load)):
        _copy(asm, fields, asm is write, idx == 14, end)
    _row(write, idx, header["draw_str_r"], header["tbl_ext_off"])
    ext["shoot_row"] = write.labels["row"]
    ext["shoot_storage"] = (save, end_save, load, end_load, fields)
    if ext["is_canon"]:
        calls = _canon(read, spec["id"], fields, ext)
    else:
        calls = _normal(read, rom, spec["id"], fields, ext)
    for va, label in calls:
        out.append(
            (va, m.t_bl(va, ext["rf_tx_a9"]), m.t_bl(va, read.labels[label]), "SHOOT: " + label)
        )
    for asm, end in ((write, end_save), (read, end_load)):
        if asm.here() > end:
            raise ValueError(f"C.Fn SHOOT code overflow {asm.here() - end}")
        code = asm.finish()
        pos = asm.base - m.BASE
        out.append((asm.base, rom[pos : pos + len(code)], code, "C.Fn SHOOT storage and menu"))
    return out


# Offsets from the flash base. On the five non-C mounts, mode refresh
# and ordinary M power are separate routines. HSS uses a third routine.
_NORMAL = {
    "v1f": (0x10CD0, 0x10BF4),
    "v1n": (0x10628, 0x1054E),
    "v1o": (0xFF00, 0xFE28),
    "v1p": (0x1080C, 0x10734),
    "v1s": (0x10D44, 0x10C4E),
    "v1prof": (0x11664, 0x11588),
    "v1pron": (0x10F3C, 0x10E62),
    "v1proo": (0x108A0, 0x107C8),
    "v1pros": (0x1163C, 0x11546),
    "v860iiif": (0x11088, 0x10FAC),
    "v860iiin": (0x10930, 0x10856),
    "v860iiio": (0x1025C, 0x10184),
    "v860iiis": (0x11020, 0x10F2A),
}
_C = {"v1c": 0x13A84, "v1proc": 0x141CC, "v860iiic": 0x13BC8}
_C_DELTAS = (0, 0x36, 0x58, 0x18C, 0x1A4, 0x1FE)


def _normal(a, rom, model, fields, ext):
    entry, manual = _NORMAL[model]
    entry += F
    manual += F
    tx = ext["rf_tx_a9"]
    # Only the unchanged M value is optional in ONE. The change poller
    # writes this exact slot after a successful send. Never filter a
    # metering result, a forced change, OD, B3, B4 or the HSS routine.
    site = ext["tx_diff_cmp_site"] - 4
    source = rom[site - m.BASE : site - m.BASE + 4]
    if source[1:] != bytes((0x48, ext["tx_cache_off"], 0x30)):
        raise ValueError("M cache pointer mismatch")
    pool = ((site + 4) & ~3) + source[0] * 4
    cache = struct.unpack_from("<I", rom, pool - m.BASE)[0] + source[2]
    a.label("mode")
    a.emit(m.t_push(0x70, lr=True))
    a.emit(m.t_mov(4, 0))
    a.emit(m.t_mov(5, 2))
    a.bl(tx)
    a.ldr_pc(6, "flag")
    a.emit(m.t_ldrb_imm(6, 6))
    a.emit(m.t_cmp_imm(6, 1))
    a.branch("bne", "return")
    a.emit(m.t_cmp_imm(5, 1))
    a.branch("bne", "return")
    a.ldr_pc(6, "enabled")
    a.emit(m.t_ldrb_reg(6, 6, 4))
    a.emit(m.t_movs_imm(2, 255))
    a.emit(m.t_cmp_imm(6, 1))
    a.branch("bne", "power")
    a.ldr_pc(6, "powers")
    a.emit(m.t_ldrb_reg(2, 6, 4))
    a.label("power")
    a.emit(m.t_mov(0, 4))
    a.emit(m.t_movs_imm(1, 0xBC))
    a.bl(tx)
    a.label("return")
    a.emit(m.t_pop(0x70, pc=True))

    a.label("manual")
    a.ldr_pc(3, "flag")
    a.emit(m.t_ldrb_imm(3, 3))
    a.emit(m.t_cmp_imm(3, 1))
    # N and O can prepare modes separately from the main exposure.
    a.branch("beq", "send" if model.endswith(("n", "o")) else "skip")
    a.emit(m.t_cmp_imm(2, 0))
    a.branch("beq", "send")
    a.ldr_pc(3, "cache")
    a.emit(m.t_ldrb_reg(3, 3, 0))
    a.emit(m.t_cmp_reg(3, 2))
    a.branch("beq", "skip")
    a.label("send")
    a.emit(m.t_push(1 << 4, lr=True))
    a.bl(tx)
    a.emit(m.t_pop(1 << 4, pc=True))
    a.label("skip")
    a.emit(m.t_bx_lr())
    a.align4()
    for name, v in (
        ("flag", ext["opt_flag_addr"] + 1),
        ("powers", fields[0]),
        ("enabled", fields[5]),
        ("cache", cache - 1),
    ):
        a.label(name)
        a.word(v)
    return [(entry + 0x36, "mode"), (manual, "manual")]


def _canon(a, model, fields, ext):
    # The six C0 setup calls precede manual, metered and Multi exposures.
    # The single-group test and actual shutter are independent.
    tx = ext["rf_tx_a9"]
    a.label("prep")
    a.emit(m.t_push(0xF8, lr=True))
    a.bl(tx)
    a.ldr_pc(4, "flag")
    a.emit(m.t_ldrb_imm(4, 4))
    a.emit(m.t_cmp_imm(4, 1))
    a.branch("bne", "return")
    a.emit(m.t_movs_imm(4, 0))
    a.ldr_pc(5, "mode")
    a.emit(m.t_ldrb_imm(0, 5))
    a.emit(m.t_lsls_imm(0, 0, 30))
    a.emit(m.t_lsrs_imm(0, 0, 30))
    a.emit(m.t_cmp_imm(0, 2))
    a.branch("beq", "multi")
    a.emit(m.t_adds_imm8(5, 1))
    a.ldr_pc(6, "power")
    a.label("item")
    a.emit(m.t_ldrb_reg(7, 5, 4))
    a.emit(m.t_movs_imm(2, 0))
    a.emit(m.t_cmp_imm(7, 0))
    a.branch("beq", "mode_send")
    a.emit(m.t_movs_imm(2, 1))
    a.label("mode_send")
    a.emit(m.t_movs_imm(1, 0xB1))
    a.emit(m.t_mov(0, 4))
    a.bl(tx)
    a.emit(m.t_cmp_imm(7, 0))
    a.branch("beq", "next")
    a.emit(m.t_movs_imm(2, 255))
    a.emit(m.t_cmp_imm(7, 1))
    a.branch("bne", "power_send")
    a.emit(m.t_ldrb_reg(2, 6, 4))
    a.label("power_send")
    a.emit(m.t_movs_imm(1, 0xBC))
    a.emit(m.t_mov(0, 4))
    a.bl(tx)
    a.label("next")
    a.emit(m.t_adds_imm8(4, 1))
    a.emit(m.t_cmp_imm(4, 4))
    a.branch("blo", "item")
    a.label("return")
    a.emit(m.t_pop(0xF8, pc=True))
    a.label("multi")
    # The native sequence will issue BE, BF and the shutter. Only supply
    # the missing enabled / OFF powers after the mode command.
    a.emit(m.t_movs_imm(0, 80))
    a.emit(m.t_movs_imm(1, 0xB1))
    a.emit(m.t_movs_imm(2, 2))
    a.bl(tx)
    a.ldr_pc(5, "enable")
    a.ldr_pc(6, "level")
    a.label("slot")
    a.emit(m.t_ldrb_reg(0, 5, 4))
    a.emit(m.t_movs_imm(2, 255))
    a.emit(m.t_cmp_imm(0, 1))
    a.branch("bne", "multi_send")
    a.emit(m.t_ldrb_imm(2, 6))
    a.label("multi_send")
    a.emit(m.t_mov(0, 4))
    a.emit(m.t_movs_imm(1, 0xBD))
    a.bl(tx)
    a.emit(m.t_adds_imm8(4, 1))
    a.emit(m.t_cmp_imm(4, 4))
    a.branch("blo", "slot")
    a.branch("b", "return")
    a.align4()
    for key, v in (
        ("flag", ext["opt_flag_addr"] + 1),
        ("mode", fields[3] - 1),
        ("power", fields[0]),
        ("level", fields[2]),
        ("enable", fields[5]),
    ):
        a.label(key)
        a.word(v)
    return [(F + _C[model] + delta, "prep") for delta in _C_DELTAS]


def verify(rom, patched, spec, ext):
    """Exercise settings records and the actual entry used on each exposure."""
    from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
    from unicorn.arm_const import UC_ARM_REG_LR as lr
    from unicorn.arm_const import UC_ARM_REG_PC as pc
    from unicorn.arm_const import UC_ARM_REG_R0 as r0
    from unicorn.arm_const import UC_ARM_REG_R1 as r1
    from unicorn.arm_const import UC_ARM_REG_R2 as r2
    from unicorn.arm_const import UC_ARM_REG_SP as sp

    model = spec["id"]
    pro = ext["fs0f_kind"] == "pro"
    save = ext["fs0f_hook_site"] + (8 if pro else 6)
    load = ext["fl_entry"] + 0x74
    fields, end_save = _fields(rom, save, True, pro)
    _, end_load = _fields(rom, load, False, pro)
    active = ext["opt_flag_addr"] + 1
    is_c = model in _C

    def persist(enabled, blocked):
        initial = {ptr: bytes(range(i * 10, i * 10 + 5)) for i, ptr in enumerate(fields[:6])}
        config = bytearray(range(15))
        config[ext["key_idx"] : ext["key_idx"] + 3] = bytes((2, blocked, enabled))
        initial[fields[-1]] = bytes(config)
        dest = 0x20003000

        def pack(image):
            cpu = m.run_uc_call(
                image, save, regs={r0: dest, r1: dest + 80}, ram_init=initial, stop_addr=end_save
            )
            return bytes(cpu.mem_read(dest, 64))

        stock = pack(rom)
        current = pack(patched)
        expected = bytearray(stock)
        if enabled and is_c:
            expected[59] = 0xA4 + blocked
        if current != expected:
            return False
        for record, shot in ((current, enabled), (stock, 0 if is_c else enabled)):
            cpu = m.run_uc_call(
                patched,
                load,
                regs={r0: dest + 80, r1: dest},
                ram_init={dest: record, active: b"\xff"},
                stop_addr=end_load,
            )
            for ptr in fields[:6]:
                if cpu.mem_read(ptr, 5) != initial[ptr]:
                    return False
            config[ext["opt_idx"] + 1] = shot
            size = 15 if is_c else 14
            if cpu.mem_read(fields[-1], size) != config[:size]:
                return False
        return True

    yield (
        all(persist(v, k) for v in (0, 1) for k in (0, 1)),
        "SHOOT legacy records, settings and six group arrays",
    )

    # Only intercept the radio driver. The group number conversion, A9
    # header and low-power / OD substitution execute in the real sender.
    from .cm0_speedlite import _dec_bl

    tx = ext["rf_tx_a9"]
    driver = _dec_bl(rom, tx + 20)
    buf = struct.unpack_from("<I", rom, ((tx + 8) & ~3) + rom[tx - m.BASE + 4] * 4 - m.BASE)[0]
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(F, 0x20000)
    u.mem_map(0x20000000, 0x4000)
    u.mem_write(m.BASE, patched)
    frames = []

    def radio(cpu, address, size, data):
        frames.append(bytes(cpu.mem_read(buf, 4)))
        cpu.reg_write(pc, cpu.reg_read(lr))

    u.hook_add(UC_HOOK_CODE, radio, begin=driver, end=driver)

    def run(start, end, params=()):
        frames.clear()
        for reg, v in zip((r0, r1, r2), params):
            u.reg_write(reg, v)
        u.reg_write(sp, 0x20003F00)
        u.reg_write(lr, end | 1)
        u.emu_start(start | 1, end, count=5000)
        if u.reg_read(pc) != end or u.reg_read(sp) != 0x20003F00:
            raise ValueError("SHOOT preparation did not return")
        return [tuple(f) for f in frames]

    u.mem_write(fields[3] - 1, b"\1")
    u.mem_write(fields[3], bytes((0, 1, 2, 1, 0) if is_c else (1, 0, 1, 1, 0)))
    u.mem_write(fields[0], bytes((50, 60, 70, 80, 90)))
    u.mem_write(fields[5], bytes((1, 1, 1, 0, 0)))
    ok = True
    for flag in (0, 1, 1, 0):
        u.mem_write(active, bytes([flag]))
        if is_c:
            starts = [F + _C[model] + offset for offset in _C_DELTAS]
            sequences = [run(a, a + 4, (80, 192, 1)) for a in starts]
            expected = [(11, 188, 60), (12, 188, 255), (13, 188, 80)] if flag else []
        else:
            a = F + _NORMAL[model][0]
            sequences = [run(a, F)]
            expected = [(11, 188, 70), (12, 188, 255)] if flag else []
        for seq in sequences:
            ok &= seq[0][:3] == (169, 80, 192) and all(f[0] == 169 for f in seq)
            ok &= [f[1:] for f in seq if f[2] == 188] == expected
            if flag:
                ok &= (169, 10, 177, 0) in seq
            ok &= all(f[2] != 180 for f in seq)
    yield ok, "SHOOT preparation, TTL, manual, disabled group, repeated shot and ONE restore"
