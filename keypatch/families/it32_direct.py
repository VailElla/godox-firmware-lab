"""Transmit Direct EV on the iT32 WZ controller and its seven X5 images.

The main unit selects the mount at runtime. Each X5 slot can also operate
detached, with its own flash base, call sites, delay and soft divide.
"""

from __future__ import annotations

from native_ttl_rx import t16_bl
from speedlite_cm4_native_ttl import t32_sdiv
from trigger_native_ttl import _T1Asm

_FLASH = 0x08000000
_X5_BASE = _FLASH + 0x2000
_MAIN = (0x080A6000, 0x08022E44, 0x08036DEC)
_CALLS = (0x08029388, 0x08029496, 0x080296B2, 0x08029CB2)
# mount index, existing B9 normal / HSS (C: per-group / shared), sender,
# and start of an unused, erased area. All are X5-local addresses.
_SLOTS = (
    (2, 0x660A, 0x667E, 0x5C24, 0x9300),
    (5, 0x6A58, 0x6ACE, 0x5D00, 0x9800),
    (4, 0x6044, 0x60BE, 0x5C58, 0x8F00),
    (1, 0x6F34, 0x70A2, 0x630C, 0xAC00),
    (3, 0x7C52, 0x7CCA, 0x6808, 0xBE00),
    (7, 0x6A40, 0x6AC4, 0x5F54, 0x9400),
    (1, 0x7058, 0x71C6, 0x6430, 0xB100),
)
# Same radio offsets as the iT30/iT32 metering paths, indexed by the
# runtime shoe type, not by the position of the embedded image.
_PROFILES = (
    (0, 0, 0),
    (0x10, 0, 0),
    (0x30, 59, 75),
    (0x20, 17, 17),
    (0x50, 10, 9),
    (0x40, 11, 2),
    (0, 0, 0),
    (0x60, 10, 5),
)


def _emit(base, sender, delay, mount=None, divide=None):
    a = _T1Asm(base)
    if mount is not None:
        a.label("second")
        a.movs(3, 1)
        a.b("start")
        a.label("first")
        a.movs(3, 0)
    a.label("start")
    a.push(0x1F8)
    a.mov(4, 0)
    a.mov(5, 2)
    a.cmp_imm(1, 0xB9)
    a.bcc("bne", "pass")
    a.cmp_imm(4, 0x50)
    a.bcc("beq", "profile")
    a.cmp_imm(4, 15)
    a.bcc("bls", "profile")
    a.label("pass")
    a.mov(0, 4)
    a.mov(2, 5)
    a.bl(sender)
    a.pop(0x1F8)

    a.label("profile")
    if mount is None:
        a.ldr_lit(0, 0x200009F6)
        a.ldrb_imm(0, 0)
        a.cmp_imm(0, 7)
        a.bcc("bhi", "pass")
        a.lsls(2, 0, 1)
        a.adds_reg(0, 0, 2)
        a.adr(2, "profiles")
        a.adds_reg(2, 2, 0)
        a.ldrb_imm(6, 2)
        a.cmp_imm(6, 0)
        a.bcc("beq", "pass")
        a.ldr_lit(0, 0x20000B4A)
        a.ldrb_imm(0, 0)
        a.cmp_imm(0, 0x1A)
        a.bcc("bne", "normal")
        a.adds_imm8(6, 1)
        a.adds_imm8(2, 1)
        a.label("normal")
        a.ldrb_imm(2, 2, 1)
    else:
        proto, normal, high = _PROFILES[mount]
        a.movs(6, proto)
        a.movs(2, normal)
        if mount == 1:
            a.ldr_lit(0, 0x20000154)
            a.ldrb_imm(0, 0)
            a.cmp_imm(0, 0x1A)
            a.bcc("bne", "normal")
        else:
            a.cmp_imm(3, 0)
            if mount == 3:
                a.bcc("bne", "high")
                a.ldr_lit(0, 0x200003FB)
                a.ldrb_imm(0, 0)
                a.cmp_imm(0, 0x3C)
            a.bcc("beq", "normal")
        a.label("high")
        a.adds_imm8(6, 1)
        a.movs(2, high)
        a.label("normal")
    a.cmp_imm(4, 0x50)
    a.bcc("beq", "send")
    if mount in (None, 1):
        a.cmp_imm(6, 0x11)
        a.bcc("bhi", "other")
        if mount is None:
            a.ldr_lit(0, 0x20000B4B)
            a.ldrb_reg(0, 0, 4)
            a.ldr_lit(1, 0x20000AC5)
            a.ldrb_imm(1, 1)
            a.cmp_imm(1, 0)
            a.bcc("bne", "clip")
            a.ldr_lit(1, 0x20000828)
            a.ldrb_imm(1, 1)
            a.cmp_imm(1, 3)
            a.bcc("bne", "clip")
            a.ldr_lit(1, 0x20000B26)
        else:
            a.ldr_lit(0, 0x20000188)
            a.cmp_imm(3, 0)
            a.bcc("bne", "shared")
            a.adds_reg(0, 0, 4)
            a.label("shared")
            a.ldrb_imm(0, 0)
            a.ldr_lit(1, 0x2000017C)
        a.ldrb_reg(1, 1, 4)
        a.sxtb(1, 1)
        a.subs_reg(0, 0, 1)
        a.bcc("bpl", "clip")
        a.movs(0, 0)
        a.b("clip")
        a.label("other")
    if mount != 1:
        # Fold 112 into the numerator, keeping division nonnegative even
        # when the signed metering delta is below zero.
        a.uxtb(0, 5)
        a.cmp_imm(6, 0x31)
        a.bcc("bne", "check_n")
        a.adds_imm8(0, 128)
        a.uxtb(0, 0)
        a.b("twelve")
        a.label("check_n")
        a.cmp_imm(6, 0x30)
        a.bcc("bne", "ten")
        a.label("twelve")
        a.adds_imm8(0, 168)
        a.subs_reg(0, 0, 2)
        a.lsls(0, 0, 1)
        a.adds_imm8(0, 1)
        a.movs(1, 3)
        a.b("scale")
        a.label("ten")
        a.adds_imm8(0, 140)
        a.subs_reg(0, 0, 2)
        a.lsls(0, 0, 2)
        a.adds_imm8(0, 2)
        a.movs(1, 5)
        a.label("scale")
        if divide is None:
            a.raw(t32_sdiv(0, 0, 1))
        else:
            a.bl(divide)
    a.label("clip")
    a.mov(7, 0)
    a.cmp_imm(7, 255)
    a.bcc("bls", "send")
    a.movs(7, 255)
    a.label("send")
    a.movs(0, 0x50)
    a.movs(1, 0xE0)
    a.mov(2, 6)
    a.bl(sender)
    a.movs(0, 20)
    a.bl(delay)
    a.mov(0, 4)
    a.movs(1, 0xB9)
    a.mov(2, 5)
    a.bl(sender)
    a.cmp_imm(4, 0x50)
    a.bcc("beq", "done")
    a.movs(0, 20)
    a.bl(delay)
    a.mov(0, 4)
    a.movs(1, 0xE5)
    a.mov(2, 7)
    a.bl(sender)
    a.label("done")
    a.pop(0x1F8)
    if mount is None:
        a.data_bytes("profiles", bytes(x for row in _PROFILES for x in row))
    return a.finish()


def patches(spec, base):
    if spec.device_id != "it32_wz" or len(spec.x5_subs) != len(_SLOTS):
        raise ValueError("unexpected iT32/X5 layout")
    code, _ = _emit(*_MAIN)
    start, sender, _ = _MAIN
    yield start - base, b"\xff" * len(code), code, "iT32 WZ multi-mount Direct EV"
    for site in _CALLS:
        yield site - base, t16_bl(site, sender), t16_bl(site, start), "iT32 WZ E0 + B9 + E5"
    for slot, (mount, first, second, send, cave) in zip(spec.x5_subs, _SLOTS):
        start = _FLASH + cave
        code, labels = _emit(start, _FLASH + send, slot.delay_va, mount, slot.div_va)
        rel = start - _X5_BASE
        if rel < 0 or rel + len(code) > slot.sub_len:
            raise ValueError(f"{slot.name} Direct EV overflow")
        yield slot.file_off + rel, b"\xff" * len(code), code, f"{slot.name} Direct EV"
        for site, tag in ((first, "first"), (second, "second")):
            va = _FLASH + site
            yield (
                slot.file_off + va - _X5_BASE,
                t16_bl(va, _FLASH + send),
                t16_bl(va, labels[tag]),
                f"{slot.name} {tag} E0 + B9 + E5",
            )


# Verification also runs the existing iT32 and iT32R implementations in
# their respective linear mode. Only radio transport and delay are stubbed.
_MAIN_TEST = {
    "it32": (0x080292F4, 0x08029C1E, 0x08022DBC, 0x08036C28, 0x1000FA56, 0x20000AC5),
    "it32r": (0x080292AC, 0x08029BD6, 0x08022E80, 0x08036BE0, 0x1000FC00, 0x20000AC7),
    "it32_wz": (_CALLS[0], _CALLS[-1], _MAIN[1], _MAIN[2], 0, 0x20000AC5),
}
_X5_ENABLE = (0x575, 0x541, 0x491, 0x3F1, 0x6A5, 0x4DD, 0x479)
_BRANDS = ("", "canon", "nikon", "sony", "om", "fuji", "", "leica")


def _probe(image, base, send, delay):
    from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
    from unicorn.arm_const import (
        UC_ARM_REG_LR,
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_R1,
        UC_ARM_REG_R2,
        UC_ARM_REG_SP,
    )

    u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    u.mem_map(_FLASH, 0x100000)
    u.mem_map(0x10000000, 0x10000)
    u.mem_map(0x20000000, 0x20000)
    u.mem_write(base, image)
    args = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)
    sent = []

    def capture(mu, addr, size, _):
        if addr in (send, delay):
            vals = tuple(mu.reg_read(reg) & 255 for reg in args)
            sent.append(vals if addr == send else vals[0])
            mu.reg_write(UC_ARM_REG_PC, mu.reg_read(UC_ARM_REG_LR))

    for target in (send, delay):
        u.hook_add(UC_HOOK_CODE, capture, begin=target, end=target)

    def run(site, group, value, memory, key=0xB9):
        sent.clear()
        for reg, val in zip(args, (group, key, value)):
            u.reg_write(reg, val)
        for addr, val in memory.items():
            u.mem_write(addr, bytes([val]))
        u.reg_write(UC_ARM_REG_SP, 0x20000E00)
        u.emu_start(site | 1, site + 4, count=800)
        if u.reg_read(UC_ARM_REG_PC) != site + 4 or u.reg_read(UC_ARM_REG_SP) != 0x20000E00:
            raise ValueError(f"X5 TX did not return at {site:#x}")
        return list(sent)

    return run


def verify(spec, payload, base, check):
    from speedlite_cm4_native_ttl import expected_eff_b0

    def expect(g, brand, hss, value, c_eff):
        eff = c_eff if brand == 1 else expected_eff_b0(_BRANDS[brand], value, hss)
        frames = [(80, 0xE0, _PROFILES[brand][0] | hss), 20, (g, 0xB9, value)]
        return frames + ([20, (g, 0xE5, eff)] if g != 80 else [])

    all_site, group_site, send, delay, enabled, flags = _MAIN_TEST[spec.device_id]
    raw = 0x1000FF48 if enabled else 0x20000B4B
    call = _probe(payload, base, send, delay)
    ok = True
    for brand in (1, 2, 3, 4, 5, 7):
        for hss in (0, 1):
            ram = {
                0x200009F6: brand,
                flags + 0x85: 10 | (hss << 4),
                flags: 0,
                0x20000828: 3,
                raw + 2: 0x90,
                flags + 0x63: 0xF8,
            }
            if enabled:
                ram[enabled] = 2 if spec.device_id == "it32r" else 1
            for b9 in (0, 0x19, 0x88, 0xA6, 0xF0):
                ok &= call(group_site, 2, b9, ram) == expect(2, brand, hss, b9, 0x98)
            ok &= call(all_site, 80, 0x99, ram) == expect(80, brand, hss, 0x99, 0)
            if enabled:
                ok &= call(group_site, 2, 0x88, {enabled: 0}) == [(2, 0xB9, 0x88)]
    check(ok, "iT32 master normal/HSS, 6 mount profiles, signed FEC, broadcast and fallback")

    for i, (slot, (brand, first, second, sender, _)) in enumerate(zip(spec.x5_subs, _SLOTS)):
        image = payload[slot.file_off : slot.file_off + slot.sub_len]
        call = _probe(image, _X5_BASE, _FLASH + sender, slot.delay_va)
        ok = True
        for hss, site in enumerate((first, second)):
            ram = {
                0x20000000 + _X5_ENABLE[i]: 0xA5,
                0x20000154: 10 | hss << 4,
                0x20000188: 0x80,
                0x20000189: 0xA0,
                0x2000017D: 0xF8,
                0x200003FB: 0x3C,
            }
            for b9 in (0, 0x39, 0x86, 0xB1, 0xED):
                ok &= call(_FLASH + site, 1, b9, ram) == expect(
                    1, brand, hss, b9, 0x88 if hss else 0xA8
                )
            ok &= call(_FLASH + site, 80, 100, ram) == expect(80, brand, hss, 100, 0)
            ok &= call(_FLASH + site, 1, 64, ram, 0xBC) == [(1, 0xBC, 64)]
        check(ok, f"X5 {slot.name} normal/HSS, E0 + B9 + E5, preserve manual and ALL")
