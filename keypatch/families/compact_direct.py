"""Direct EV for XPro, TT350 and V350 (Thumb-1).

Reuse the pinned ROM profiles, original TTL fixes and delay relocations.
The older speedlights have no C0=1 profile selector. Their B9 slot feeds
a mount-specific lookup, so storing the E5 byte verbatim is incorrect.
"""

from __future__ import annotations

import cm0_dfuse_native_ttl as compact
from native_ttl_rx import t16_b, t16_bl
from trigger_native_ttl import _T1Asm

from families.legacy_direct import Master, _master_code

SUPPORTED_MODELS = compact.SUPPORTED_MODELS
NATIVE_TTL_OPTION = {
    **compact.NATIVE_TTL_OPTION,
    "label": "精准线性协议与测光修正",
    "description": (
        "主控保留标准 B9，随后发送每 EV 8 级的 E5。TT350/V350 从灯按本机功率表换算。"
        "此选项在生成固件时生效，关闭后使用标准原版协议。机内没有切换入口。"
    ),
}
_BASE = compact.BASE
_DIV = 0x080030F0
# RF codes at the two ends of each normal / HSS metering path.
_OFFSETS = {"s": (23, 5), "f": (10, 0), "o": (7, 3), "p": (17, 6), "n": (58, 68)}
# Existing slave tables have 110 normal and 100 HSS intervals. F and P
# add an extra receiver-local offset immediately before the table read.
_RX_BIAS = {"s": (0, 0), "o": (0, 0), "f": (0, 14), "p": (10, 27)}


def _pad(blob, capacity):
    if len(blob) > capacity or (capacity - len(blob)) & 1:
        raise ValueError(f"Direct EV layout: {len(blob)} / {capacity} bytes")
    return blob + compact._t_nop() * ((capacity - len(blob)) // 2)


def _rx(spec):
    rx, brand = spec["rx"], spec["brand"]
    a = _T1Asm(spec["cave_va"])
    # The stock group check is still the only entrance. N keeps the local
    # group in r0 and the wire group in r3, the other ROMs use r6 and r0.
    if brand != "n":
        a.mov(3, 0)
    a.ldr_lit(4 if brand == "n" else 0, rx["mode_addr"])
    a.subs_imm8(1, 0xE0)
    a.cmp_imm(1, 5)
    a.bcc("bhi", "stock")
    a.bcc("blo", "record")
    a.cmp_imm(3, 0x50)
    a.bcc("bne", "eff")
    a.movs(1, 6)
    a.label("record")
    a.ldr_lit(3, compact.NTTL_RAM_ADDR)
    a.raw(compact._t_strb_reg(2, 3, 1))
    a.movs(1, 0x20)  # default switch case
    a.bx_lr()
    a.label("stock")
    a.adds_imm8(1, 0x30)  # restore original key - 0xB0
    a.bx_lr()
    a.label("eff")
    a.ldr_lit(3, compact.NTTL_RAM_ADDR)
    a.strb_imm(2, 3, 5)
    a.ldrb_imm(3, 3)
    a.cmp_imm(2, 192)
    a.bcc("bls", "bounded")
    a.movs(2, 192)
    a.label("bounded")
    if brand == "c":
        # Stock normal subtracts one, HSS adds 0x26 before the zoom LUT.
        a.adds_imm8(2, 1)
        a.lsls(3, 3, 31)
        a.bcc("beq", "dispatch")
        a.subs_imm8(2, 39)
    elif brand == "n":
        # Preserve the local optical-head correction. The two RX selectors
        # subtract 0x3a and 0x40, respectively, in 12 units per stop.
        a.subs_imm8(2, 112)
        a.bcc("bhs", "nonnegative")
        a.movs(2, 0)
        a.label("nonnegative")
        a.lsrs(1, 2, 1)
        a.adds_reg(2, 2, 1)
        a.adds_imm8(2, 58)
        a.lsls(3, 3, 31)
        a.bcc("beq", "dispatch")
        a.adds_imm8(2, 134)
        a.uxtb(2, 2)
        a.b("dispatch")
    else:
        n, h = _RX_BIAS[brand]
        # 1/1 maps to index 110 (normal) or 100 (HSS). Round to 0.1 EV
        # and saturate at zero *before* writing the 8-bit radio slot.
        a.lsls(1, 2, 2)
        a.adds_reg(2, 1, 2)
        a.adds_imm8(2, 2)
        a.lsrs(2, 2, 2)
        a.lsls(3, 3, 31)
        a.bcc("beq", "normal")
        a.subs_imm8(2, 10 + h - n)
        a.bcc("blo", "zero")
        a.label("normal")
        a.subs_imm8(2, 130 + n)
    a.bcc("bhs", "dispatch")
    a.label("zero")
    a.movs(2, 0)
    a.label("dispatch")
    a.movs(1, 9)  # B9 through the existing switch
    a.bx_lr()
    return a.finish()[0]


def _xpro(spec):
    """Replace only the two dedicated B9 calls. r4=group, r7 (P: r5)=B9.

    Keep the raw byte live for the stock TCM code. The two additional
    arguments replace existing MOVs in the caller. All subcalls keep the
    incoming stack alignment, including the small divided-code fragments.
    """
    brand, base, send = spec["brand"], spec["cave_va"], spec["send_prop"]
    raw, temp = (5, 6) if brand == "p" else (7, 5)
    patches = []
    for site, hss in spec["b9_bls"]:
        b = _T1Asm(site - 6)
        b.movs(1, 0xE0)
        b.movs(2, spec["proto_norm"] | hss)
        b.movs(3, hss if brand == "n" else 140 - _OFFSETS[brand][hss])
        b.bl(base)
        before = compact._t_mov(2, raw) + b"\xb9\x21\x20\x46" + t16_bl(site, send)
        patches.append((site - 6, before, bytes(b.buf), "XPro TTL group, profile and scale"))

    a = _T1Asm(base)
    a.push(0x100 | 1 << temp)
    a.mov(temp, 3)
    a.movs(0, 0x50)
    a.bl(send)
    a.mov(0, 4)
    a.movs(1, 0xB9)
    a.mov(2, raw)
    a.bl(send)
    if brand == "n":
        a.mov(0, raw)
        a.cmp_imm(temp, 0)
        a.bcc("beq", "normal")
        a.adds_imm8(0, 128)
        a.uxtb(0, 0)
        a.subs_imm8(0, 10)
        a.label("normal")
        a.adds_imm8(0, 110)
        a.lsls(0, 0, 1)
        a.adds_imm8(0, 1)
        a.movs(1, 3)
        a.bl(_DIV)
        a.mov(2, 0)
        a.mov(0, 4)
        a.movs(1, 0xE5)
        a.bl(send)
    else:
        v, size, old = spec["vec_caves"][0]
        # M0 reserved vector slots 12/13, or P's existing second slot.
        tail, cap, was = spec["vec_caves"][1] if brand == "p" else (_BASE + 48, 8, "00" * 8)
        a.adds_reg(0, raw, temp)
        b = _T1Asm(v)
        b.push(0x108)
        calc = b if brand == "p" else a
        calc.lsls(0, 0, 2)
        calc.adds_imm8(0, 2)
        a.bl(v)
        b.movs(1, 5)
        b.bl(_DIV)
        b.cmp_imm(0, 255)
        b.bcc("bls", "ready")
        b.movs(0, 255)
        b.label("ready")
        c = _T1Asm(tail)
        select = c if brand == "p" else b
        select.mov(2, 0)
        select.movs(1, 0xE5)
        b.raw(t16_b(b.pc(), tail))
        c.mov(0, 4)
        c.bl(send)
        c.pop(0x108)
        for va, lim, orig, code in ((v, size, old, b), (tail, cap, was, c)):
            patches.append((va, bytes.fromhex(orig), _pad(code.finish()[0], lim), "XPro E5 scale"))
    a.pop(0x100 | 1 << temp)
    return a.finish()[0], patches


# HSS metering and manual encoding, verified at each of the three old
# calls. Group A/B/C use the same five literals and differ only by index.
_HSS = {
    "tt350s": (0x0800380C, 0x0800AAFC),
    "v350s": (0x080038B4, 0x0800ACB8),
    "tt350n": (0x080036E0, 0x0800A588),
    "v350n": (0x08003734, 0x0800A710),
    "tt350f": (0x080037C8, 0x0800A930),
    "v350f": (0x0800381C, 0x0800AA80),
    "tt350o": (0x08003ACC, 0x0800AC24),
    "v350o": (0x08003B1C, 0x0800ADA0),
    "tt350p": (0x080036F4, 0x0800ACF4),
}


def _group_site(spec):
    start = spec["b9_bls"][3][0] - 58
    index = {"s": 57, "n": 48, "f": 48, "o": 47, "p": 47}[spec["brand"]]
    return start, start + 4 + index * 4


def _original_groups(device, spec):
    """Generate the full expected stock sequence for checking and undo."""
    meter, manual = _HSS[device]
    start, table = _group_site(spec)
    a = _T1Asm(start)
    for group in range(3):
        i = group + 1
        a.raw(compact._t_ldr_lit(0, a.pc(), table))
        if not group:
            a.raw(compact._t_ldr_lit(5, a.pc(), table + 4))
        a.ldrb_imm(0, 0, i)
        if not group:
            for reg, offset in ((6, 8), (7, 12), (4, 16)):
                a.raw(compact._t_ldr_lit(reg, a.pc(), table + offset))
        a.cmp_imm(0, 0)
        a.emit16(0xD005)
        a.ldrb_imm(0, 4, i)
        a.cmp_imm(0, 0)
        a.emit16(0xD004)
        a.cmp_imm(0, 1)
        a.emit16(0xD009)
        a.emit16(0xE010)
        a.movs(2, 0xFF)
        a.emit16(0xE004)
        a.ldrb_imm(1, 5, i)
        a.ldrb_imm(0, 6, i)
        a.bl(meter)
        a.uxtb(2, 0)
        a.movs(1, 0xB9)
        a.emit16(0xE004)
        a.ldrb_imm(0, 7, i)
        a.bl(manual)
        a.mov(2, 0)
        a.movs(1, 0xBC)
        a.movs(0, group)
        if a.pc() != spec["b9_bls"][group + 3][0]:
            raise ValueError("unexpected HSS group sequence")
        a.bl(spec["send_prop"])
    return bytes(a.buf)


def _speedlite(device, spec):
    meter, manual = _HSS[device]
    start, table = _group_site(spec)
    old = _original_groups(device, spec)
    # Keep the table in place. Reduce the three copies to one loop with
    # group in r4, mode base in r5, B9 in r6, enabled base in r7.
    a = _T1Asm(start)
    a.movs(4, 1)
    for reg, off in ((5, 16), (6, 8), (7, 0)):
        a.raw(compact._t_ldr_lit(reg, a.pc(), table + off))
    a.label("loop")
    a.ldrb_reg(0, 7, 4)
    a.cmp_imm(0, 0)
    a.bcc("beq", "disabled")
    a.ldrb_reg(0, 5, 4)
    a.cmp_imm(0, 0)
    a.bcc("beq", "meter")
    a.cmp_imm(0, 1)
    a.bcc("bne", "next")
    a.raw(compact._t_ldr_lit(0, a.pc(), table + 12))
    a.ldrb_reg(0, 0, 4)
    a.bl(manual)
    a.mov(2, 0)
    a.movs(1, 0xBC)
    a.b("pass")
    a.label("disabled")
    a.movs(1, 0xB9)
    a.movs(2, 0xFF)
    a.label("pass")
    a.subs_imm3(0, 4, 1)
    a.bl(spec["send_prop"])
    a.b("next")
    a.label("meter")
    a.raw(compact._t_ldr_lit(1, a.pc(), table + 4))
    a.ldrb_reg(1, 1, 4)
    a.ldrb_reg(0, 6, 4)
    a.bl(meter)
    a.uxtb(2, 0)
    a.movs(1, 0xB9)
    a.subs_imm3(0, 4, 1)
    a.bl("tx")
    a.label("next")
    a.adds_imm8(4, 1)
    a.cmp_imm(4, 4)
    a.bcc("blo", "loop")
    a.raw(t16_b(a.pc(), start + len(old)))
    a.label("tx")
    m = Master(spec["send_prop"], spec["proto_norm"], (), _OFFSETS[spec["brand"]])
    tx, labels = _master_code(a.pc(), m, _DIV)
    a.raw(tx)
    yield start, old, _pad(a.finish()[0], len(old)), "HSS A/B/C TTL + BC + inactive"
    for va, hss in spec["b9_bls"]:
        if not hss:
            yield va, t16_bl(va, m.sender), t16_bl(va, labels["normal"]), "Normal TTL group"


def _canon(spec, rx):
    # C already uses 8 units/EV. Preserve its dynamic HSS bit, mode check
    # and saturating subtracts, changing just the two property selectors.
    layout = compact._assemble_model_layout("xproc")
    base = spec["cave_va"]
    tx = base + len(rx)
    code = bytearray(compact._emit_tx_canon(tx, spec["send_prop"], spec["canon"]["mode_ram"]))
    if code[32:34] != b"\xe5\x21" or code[42:44] != b"\xb9\x21":
        raise ValueError("C TTL property selector mismatch")
    code[32], code[42] = code[42], code[32]
    code[0], code[50] = 0x70, 0x70  # also preserve r6 for aligned BLs
    out = rx + code
    patches = []
    if rx:
        sat = base + len(out)
        out += compact._emit_sat_sub(sat, 0, 1)
        for _, va, old in spec["canon"]["sat_sites"]:
            patches.append((va, bytes.fromhex(old), t16_bl(va, sat), "C group saturation"))
    else:
        if base + len(out) != layout["sat_vas"]["r1_r0"]:
            raise ValueError("XPro-C subtract helper moved")
        out += compact._emit_sat_sub(base + len(out), 1, 0)
    for va, _ in spec["b9_bls"]:
        patches.append((va, t16_bl(va, spec["send_prop"]), t16_bl(va, tx), "C TTL B9 before E5"))
    return out, patches


def build_native_ttl_patches(model_id, norm_opts=None):
    if model_id not in SUPPORTED_MODELS or not (norm_opts or {}).get("native_ttl", True):
        return []
    s = compact._MODEL_SPECS[model_id]
    skip = {va for va, _ in s["b9_bls"]} | {s["cave_va"]}
    rx = _rx(s) if s["rx"] else b""
    if s["brand"] == "c":
        if rx:
            skip.update(va for _, va, _ in s["canon"]["sat_sites"])
        code, extra = _canon(s, rx)
    else:
        skip.update(va for va, _, _ in s["vec_caves"])
        if rx:
            code, extra = rx, list(_speedlite(model_id, s))
        else:
            code, extra = _xpro(s)
    base = [p for p in compact.build_native_ttl_patches(model_id) if p[0] not in skip]
    original = bytes.fromhex(s["dly_orig_hex"]) * len(s["dly_dups"])
    base.append((s["cave_va"], original, _pad(code, s["cave_sz"]), "TTL linear radio adapter"))
    return base + extra


def detect_native_ttl(model_id, payload):
    regions = build_native_ttl_patches(model_id)
    return bool(regions) and all(
        payload[va - _BASE : va - _BASE + len(after)] == after for va, _, after, _ in regions
    )


def _wire(brand, hss, b9):
    if brand == "c":
        return b9
    if brand == "n":
        x = (b9 ^ 128) - 68 if hss else b9 - 58
        return 112 + (2 * x + 1) // 3
    return min(255, 112 + ((b9 - _OFFSETS[brand][hss]) * 4 + 2) // 5)


def _slot(brand, hss, eff):
    eff = min(192, eff)
    if brand == "c":
        return max(0, eff - 38) if hss else eff + 1
    if brand == "n":
        index = max(0, eff - 112) * 3 // 2
        return (index + 64) ^ 128 if hss else index + 58
    index = 100 if hss else 110
    return max(0, index - ((192 - eff) * 5 + 1) // 4 - _RX_BIAS[brand][hss])


def _verify_radio(device, payload):
    import struct

    from unicorn.arm_const import UC_ARM_REG_PC as PC
    from unicorn.arm_const import UC_ARM_REG_R0 as R0
    from unicorn.arm_const import UC_ARM_REG_R1 as R1
    from unicorn.arm_const import UC_ARM_REG_R2 as R2
    from unicorn.arm_const import UC_ARM_REG_R4 as R4
    from unicorn.arm_const import UC_ARM_REG_R5 as R5
    from unicorn.arm_const import UC_ARM_REG_R7 as R7
    from unicorn.arm_const import UC_ARM_REG_SP as SP

    s = compact._MODEL_SPECS[device]
    brand, rx = s["brand"], s["rx"]
    tx_ok = True
    sent = []

    def capture(u):
        sent.append(tuple(u.reg_read(r) & 255 for r in (R0, R1, R2)))

    def frames(g, value, hss):
        return [
            (80, 0xE0, s["proto_norm"] | hss),
            (g, 0xB9, value),
            (g, 0xE5, _wire(brand, hss, value)),
        ]

    def run(start, end, regs, memory, expected, stubs=None):
        sent.clear()
        u = compact._uc_call(
            payload, start, regs, memory, end, {s["send_prop"]: capture, **(stubs or {})}
        )
        return (
            u.reg_read(PC) == end
            and u.reg_read(SP) == 0x20000F00
            and sent == expected
            and all(u.reg_read(r) == v for r, v in regs.items() if r in (R4, R5, R7))
        )

    for site, kind in s["b9_bls"]:
        if rx and kind == 1:
            continue  # covered by the full group loop below
        for hss in (0, 1) if kind == -1 else (kind,):
            memory = {s["canon"]["mode_ram"]: bytes([10 | hss << 4])} if s["canon"] else {}
            g = 1 if rx else 0x0C
            for raw in (0, 0x62, 0x88, 0xC1, 0xF8):
                if rx or brand == "c":
                    tx_ok &= run(
                        site, site + 4, {R0: g, R1: 0xB9, R2: raw}, memory, frames(g, raw, hss)
                    )
                else:
                    tx_ok &= run(
                        site - 6,
                        site + 4,
                        {R4: g, R5 if brand == "p" else R7: raw},
                        memory,
                        frames(g, raw, hss),
                    )
            if rx or brand == "c":
                tx_ok &= run(site, site + 4, {R0: g, R1: 0xBC, R2: 33}, memory, [(g, 0xBC, 33)])
    if device in _HSS:
        start, table = _group_site(s)
        enabled, fec, raw, manual, mode = struct.unpack_from("<5I", payload, table - _BASE)
        calc, encode = _HSS[device]
        memory = {
            enabled: bytes([0, 1, 1, 0]),
            mode: bytes([0, 0, 1, 0]),
            fec: bytes([0, 2, 3, 4]),
            raw: bytes([0, 84, 85, 86]),
            manual: bytes([0, 24, 30, 33]),
        }
        stubs = {
            calc: lambda u: u.reg_write(R0, u.reg_read(R0) + u.reg_read(R1)),
            encode: lambda u: None,
        }
        end = s["b9_bls"][-1][0] + 4
        tx_ok &= run(
            start, end, {}, memory, frames(0, 86, 1) + [(1, 0xBC, 30), (2, 0xB9, 255)], stubs
        )
        memory.update({enabled: bytes([0, 1, 1, 1]), mode: bytes([0, 0, 0, 0])})
        tx_ok &= run(
            start,
            end,
            {},
            memory,
            [pkt for i in range(3) for pkt in frames(i, 86 + 2 * i, 1)],
            stubs,
        )

    call = next(iter(s["dly_dups"].values()))[0]
    u = compact._uc_call(payload, call, {R0: 2}, stop_va=call + 4)
    yield tx_ok and u.reg_read(R0) == 0, "TTL E0 + B9 + E5, mixed HSS groups, delay relocation"
    if not rx:
        return
    ok = True
    group = 0 if brand == "c" else 1
    slot = rx["ttl_ram"] + group
    for hss in (0, 1):
        u, end = compact._uc_make_cm0(payload, {rx["sgrp_addr"]: bytes([group]), slot: b"\x33"})

        def receive(g, key, value, u=u, end=end):
            from unicorn.arm_const import UC_ARM_REG_LR

            for reg, val in ((R0, g), (R1, key), (R2, value), (UC_ARM_REG_LR, end | 1)):
                u.reg_write(reg, val)
            u.emu_start(rx["a9_entry"] | 1, end, count=3000)
            return u.reg_read(PC) == end and u.reg_read(SP) == 0x20000F00

        ok &= receive(80, 0xE0, 0x20 | hss)
        for key in range(0xE1, 0xE6):
            ok &= receive(80 if key in (0xE1, 0xE5) else 10, key, key - 0xE0)
        ok &= receive(11, 0xE5, 0xA1)
        ok &= u.mem_read(slot, 1)[0] == 0x33
        ok &= u.mem_read(compact.NTTL_RAM_ADDR, 7) == bytes([0x20 | hss, 1, 2, 3, 4, 0, 5])
        for eff in (0, 0x58, 0x70, 0x88, 0xA0, 0xB7, 0xC0, 0xFF):
            ok &= receive(10, 0xB9, 0x39)
            ok &= u.mem_read(slot, 1)[0] == 0x39
            ok &= receive(10, 0xE5, eff)
            ok &= u.mem_read(slot, 1)[0] == _slot(brand, hss, eff)
            ok &= u.mem_read(compact.NTTL_RAM_ADDR + 5, 1)[0] == eff
    yield ok, "TTL RX normal/HSS table scale, preflash mask, other group and stock fallback"


def verify_native_ttl(model_id, patched_pay, orig_pay, norm_opts=None):
    enabled = (norm_opts or {}).get("native_ttl", True)
    regions = build_native_ttl_patches(model_id)
    good = all(
        patched_pay[va - _BASE : va - _BASE + len(old)] == (new if enabled else old)
        for va, old, new, _ in regions
    )
    checks = [(good, f"TTL radio regions ({len(regions)}), enabled={enabled}")]
    if enabled and good:
        try:
            import unicorn  # noqa: F401
        except ImportError:
            return checks + [(True, "Unicorn unavailable, skipped radio execution")]
        checks.extend(compact._verify_brand_ab(model_id, patched_pay, orig_pay))
        checks.extend(_verify_radio(model_id, patched_pay))
    return checks
