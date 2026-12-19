"""Direct EV adapters for receivers with a stock A9 group dispatcher."""

from __future__ import annotations

from dataclasses import dataclass

from native_ttl_rx import t16_bl
from trigger_native_ttl import _T1Asm


@dataclass(frozen=True)
class Receiver:
    call: int
    handler: int
    duplicate: int
    keep: int
    users: tuple[int, ...]
    # RAM offsets for group selection, current TTL slot and radio profile.
    group: int
    energy: int
    profile: int
    tail_calls: tuple[int, ...] = ()


# The last delay copy is reclaimed only after all callers, including tail
# branches, have been redirected to a byte-identical routine. Each firmware
# is pinned by SHA-256 and the old instructions are checked during apply.
RECEIVERS = {
    "x1rc": Receiver(
        0x08006576, 0x08006CF8, 0x0800852C, 0x080084EC, (0x0800638C,), 0x116, 0x123, 0x134
    ),
    "x1rn": Receiver(
        0x08006904, 0x08006D94, 0x080087C8, 0x08008788, (0x080065A6,), 0x119, 0x128, 0x133
    ),
    "x1rs": Receiver(
        0x08006766, 0x08006BD4, 0x08008124, 0x08008104, (0x08006570,), 0x11B, 0x132, 0x136
    ),
    "xr": Receiver(
        0x080098F2,
        0x0800A1FC,
        0x0800E038,
        0x0800E058,
        (
            0x080095AA,
            0x080095CA,
            0x0800977A,
            0x080097F8,
            0x0800C884,
            0x0800C8E4,
            0x0800C91E,
            0x0800CB78,
        ),
        0xC5,
        0x99,
        0xAA,
    ),
    "xrs": Receiver(
        0x08008E8C,
        0x08009328,
        0x08009B84,
        0x0800BEAC,
        (
            0x08009ABC,
            0x08009AD8,
            0x08009B5C,
            0x08009B6A,
            0x08009C22,
            0x08009D1E,
            0x08009D4C,
            0x08009E94,
            0x08009FC0,
            0x0800A046,
            0x0800A050,
            0x0800A0EC,
            0x0800A1F2,
        ),
        0xBA,
        0x8F,
        0xA0,
        (0x0800A05A,),
    ),
    "v860iin_g3": Receiver(
        0x0800E6AC, 0x0800F35C, 0x08013E54, 0x08013DA0, (0x08008326,), 0x434, 0x456, 0x4A0
    ),
}

DELAY32 = bytes.fromhex("401e80b2" + "00bf" * 11 + "0028f0d17047")
DELAY48 = bytes.fromhex("401e80b20021" + "00bf" * 14 + "491c89b20229edd30028e8d17047")


def _rx_adapter(rx):
    """A9(group, E5, energy) -> C0=1 then B9 through the same group filter."""
    a = _T1Asm(rx.duplicate)
    a.push(0x108)  # preserve LR and keep SP aligned
    a.cmp_imm(1, 0xE5)
    a.bcc("bne", "dispatch")
    a.cmp_imm(0, 0x50)
    a.bcc("beq", "done")  # broadcast mask, never energy
    a.push(0x05)
    a.movs(1, 0xC0)
    a.movs(2, 1)
    a.bl(rx.handler)
    a.pop(0x05)
    a.movs(1, 0xB9)
    a.label("dispatch")
    a.bl(rx.handler)
    a.label("done")
    a.pop(0x108)
    return a.finish()[0]


def _tail(src, dst):
    # B.W T4 differs from BL in bit 14 of the second halfword.
    encoded = bytearray(t16_bl(src, dst))
    encoded[3] &= 0xBF
    return bytes(encoded)


def receiver_patches(device):
    rx = RECEIVERS[device]
    for callers, encode in ((rx.users, t16_bl), (rx.tail_calls, _tail)):
        for va in callers:
            yield va, encode(va, rx.duplicate), encode(va, rx.keep), "合并重复等待函数"
    blob = _rx_adapter(rx)
    space = DELAY48 if device == "v860iin_g3" else DELAY32
    if len(blob) > len(space):
        raise ValueError(f"{device} Direct EV adapter too large")
    yield (
        rx.duplicate,
        space,
        blob + b"\x00\xbf" * ((len(space) - len(blob)) // 2),
        "Direct EV 线性接收",
    )
    yield (
        rx.call,
        t16_bl(rx.call, rx.handler),
        t16_bl(rx.call, rx.duplicate),
        "E5 使用分组过滤后的 C0/B9，排除广播掩码",
    )
    if device == "xr":
        # The BL used for the 16-group map at A212 clobbers LR, which
        # previously held the packet group. Save it in r4 over the call
        # and restore LR before both the broadcast and group comparisons.
        yield 0x0800A202, bytes.fromhex("8646"), bytes.fromhex("0446"), "XR 保存 A9 分组"
        yield 0x0800A218, bytes.fromhex("bef1500f"), bytes.fromhex("a646502c"), "XR 恢复 A9 分组"


def verify_receiver(device, base, data):
    """Run the ISR's real BL and the complete C0/B9 handlers, including groups."""
    from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
    from unicorn.arm_const import (
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_R1,
        UC_ARM_REG_R2,
        UC_ARM_REG_SP,
    )

    rx = RECEIVERS[device]
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(0x08000000, 0x40000)
    u.mem_write(base, data)
    ram, sp = 0x20000000, 0x2000F000
    u.mem_map(ram, 0x10000)
    status = []

    def prop(g, k, v):
        for reg, val in (
            (UC_ARM_REG_R0, g),
            (UC_ARM_REG_R1, k),
            (UC_ARM_REG_R2, v),
            (UC_ARM_REG_SP, sp),
        ):
            u.reg_write(reg, val)
        u.emu_start(rx.call | 1, rx.call + 4, count=1000)
        status.append(u.reg_read(UC_ARM_REG_PC) == rx.call + 4 and u.reg_read(UC_ARM_REG_SP) == sp)

    bridge = device != "v860iin_g3"
    for index in range(16) if bridge else range(1, 6):
        g = (index + 10) % 16 if bridge else index + 9
        e = ram + rx.energy + (0 if bridge else index)
        u.mem_write(ram + rx.group, bytes([index]))
        prop(0x50, 0xC0, 3)
        prop(g, 0xB9, 0x99)
        for k in range(0xE0, 0xE6):
            prop(0x50, k, 0x1F)
        prop((g + 1) % 16, 0xE5, 0xC0)
        status.append(u.mem_read(e, 1)[0] == 0x99 and u.mem_read(ram + rx.profile, 1)[0] == 3)
        for value in (0, 0x58, 0x70, 0xA0, 0xC0, 0xFF):
            prop(g, 0xE5, value)
            status.append(u.mem_read(e, 1)[0] == value and u.mem_read(ram + rx.profile, 1)[0] == 1)
    return (all(status), f"{device} Direct EV 分组、预闪掩码、全字节能量和标准 C0/B9")


@dataclass(frozen=True)
class Master:
    sender: int
    proto: int
    sites: tuple[tuple[int, ...], tuple[int, ...]]
    offsets: tuple[int, int]


MASTERS = {
    "x1tf": Master(
        0x08009CA4,
        0x40,
        (
            (0x0800B096, 0x0800B0B2, 0x0800B0CE, 0x0800B0F8, 0x0800B14C),
            (0x0800B1B0, 0x0800B1D2, 0x0800B200, 0x0800B230, 0x0800B282),
        ),
        (10, 0),
    ),
    "x1to": Master(
        0x0800A0BC,
        0x50,
        (
            (0x0800AE18, 0x0800AE34, 0x0800AE50, 0x0800AE7A, 0x0800AEC6),
            (0x0800AF38, 0x0800AF5A, 0x0800AF88, 0x0800AFB8, 0x0800B02E),
        ),
        (7, 3),
    ),
    "v860iin_g3": Master(0x0800E5B0, 0x30, ((0x08010970, 0x080109A2, 0x080109D4), ()), (58, 68)),
}


def _master_code(base, master, divide):
    """Emit E0, original B9, then linear E5. Preserve shared manual and ALL calls."""
    a = _T1Asm(base)
    a.label("hss")
    a.movs(3, master.proto | 1)
    a.b("start")
    a.label("normal")
    a.movs(3, master.proto)
    a.label("start")
    a.push(0x170)
    a.cmp_imm(1, 0xB9)
    a.bcc("bne", "pass")
    a.cmp_imm(0, 0x50)
    a.bcc("beq", "pass")
    if master.proto != 0x30:
        a.cmp_imm(2, 0xFF)  # X1T disabled-group sentinel
        a.bcc("beq", "pass")
    a.mov(4, 0)
    a.mov(5, 2)
    a.mov(6, 3)
    a.movs(0, 0x50)
    a.movs(1, 0xE0)
    a.mov(2, 6)
    a.bl(master.sender)
    a.mov(0, 4)
    a.movs(1, 0xB9)
    a.mov(2, 5)
    a.bl(master.sender)

    # E5 = 112 + round((B9 - offset) * 8 / units_per_stop).
    # Fold the base into the numerator to keep division unsigned.
    a.cmp_imm(6, master.proto)
    a.bcc("beq", "normal_value")
    if master.proto == 0x30:
        a.adds_imm8(5, 128)
        a.uxtb(5, 5)
        a.subs_imm8(5, 10)
    else:
        a.adds_imm8(5, master.offsets[0] - master.offsets[1])
    a.label("normal_value")
    if master.proto == 0x30:
        a.adds_imm8(5, 110)
        a.lsls(0, 5, 1)
        a.movs(1, 3)
        a.adds_imm8(0, 1)
    else:
        a.adds_imm8(5, 140 - master.offsets[0])
        a.lsls(0, 5, 2)
        a.movs(1, 5)
        a.adds_imm8(0, 2)
    a.bl(divide)
    if master.proto != 0x30:
        a.cmp_imm(0, 255)
        a.bcc("bls", "ready")
        a.movs(0, 255)
    a.label("ready")
    a.mov(2, 0)
    a.mov(0, 4)
    a.movs(1, 0xE5)
    a.label("pass")
    a.bl(master.sender)
    a.pop(0x170)
    return a.finish()


def _redirect_tx(master, labels):
    for mode, sites in zip(("normal", "hss"), master.sites):
        for site in sites:
            yield (
                site,
                t16_bl(site, master.sender),
                t16_bl(site, labels[mode]),
                f"TTL {mode} B9 + E5",
            )


def extend_x1t(device, base, display, divide):
    """The compact edit-screen switch ends in an unconditional branch."""
    master = MASTERS[device]
    code, labels = _master_code(base + len(display), master, divide)
    display += code
    return list(_redirect_tx(master, labels))


_G3_START, _G3_END = 0x08010BF8, 0x08010C96


def _g3_loop(tx):
    """Fold the three identical A/B/C blocks, leaving room for both TX paths."""
    from native_ttl_rx import t16_b

    a = _T1Asm(_G3_START)
    a.movs(4, 0)
    a.ldr_lit(5, 0x20000403)  # mode, manual at +11
    a.ldr_lit(6, 0x2000042A)  # group compensation
    a.ldr_lit(7, 0x20000446)  # enabled, raw B0 at +17
    a.label("group")
    a.ldrb_imm(0, 7, 0)
    a.cmp_imm(0, 0)
    a.bcc("beq", "next")
    a.ldrb_imm(0, 5, 0)
    a.cmp_imm(0, 0)
    a.bcc("beq", "ttl")
    a.cmp_imm(0, 1)
    a.bcc("bne", "next")
    a.ldrb_imm(0, 5, 11)
    a.bl(0x0800F2AC)
    a.mov(2, 0)
    a.movs(1, 0xBC)
    a.b("send")
    a.label("ttl")
    a.ldrb_imm(1, 6, 0)
    a.ldrb_imm(0, 7, 17)
    a.bl(0x0800370C)
    a.uxtb(2, 0)
    a.movs(1, 0xB9)
    a.label("send")
    a.mov(0, 4)
    a.bl(tx)
    a.label("next")
    for r in (4, 5, 6, 7):
        a.adds_imm8(r, 1)
    a.cmp_imm(4, 3)
    a.bcc("blo", "group")
    a.raw(t16_b(a.pc(), _G3_END))
    return a.finish()[0]


def g3_master_patches(original):
    import hashlib

    master = MASTERS["v860iin_g3"]
    address = _G3_START + len(_g3_loop(master.sender))
    code, labels = _master_code(address, master, 0x080030F0)
    blob = _g3_loop(labels["hss"]) + code
    room = _G3_END - _G3_START
    if len(blob) > room:
        raise ValueError(f"V860II TX size {len(blob)} > {room}")
    # The static verifier can also run without a local vendor image.
    old = original[_G3_START - 0x08003000 : _G3_END - 0x08003000] if original else bytes(room)
    if (
        original
        and hashlib.sha256(old).hexdigest()
        != "35770407db9784ad90be95987ac895763d48f7926fdc317149443c1d1bd449c3"
    ):
        raise ValueError("V860II HSS group handler mismatch")
    yield _G3_START, old, blob + b"\x00\xbf" * ((room - len(blob)) // 2), "HSS A/B/C + Direct EV"
    yield from _redirect_tx(master, labels)
    # Same ISO and signed-underflow corrections as the other N masters.
    for site, before, after in (
        (0x080036D6, "10d8", "00bf"),
        (0x0800372E, "0ad8", "00bf"),
        (0x080036DC, "4906090e", "490000bf"),
        (0x08003734, "5206120e", "520000bf"),
        (0x0800373C, "03d3", "03db"),
    ):
        yield site, bytes.fromhex(before), bytes.fromhex(after), "N TTL 高感与有符号下限"


def verify_master(device, payload):
    """Run every combined B9/BC site, not just a stand-alone formula."""
    from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
    from unicorn.arm_const import (
        UC_ARM_REG_LR,
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_R1,
        UC_ARM_REG_R2,
        UC_ARM_REG_SP,
    )

    master = MASTERS[device]
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(0x08000000, 0x20000)
    u.mem_write(0x08003000, payload)
    u.mem_map(0x20000000, 0x10000)
    sp = 0x2000F000
    events = []

    def capture(cpu, pc, size, ctx):
        events.append(tuple(cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)))
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

    def run(start, stop, *args):
        u.reg_write(UC_ARM_REG_SP, sp)
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), args):
            u.reg_write(r, v)
        events.clear()
        u.emu_start(start | 1, stop, count=10000)
        return u.reg_read(UC_ARM_REG_PC) == stop and u.reg_read(UC_ARM_REG_SP) == sp

    def expected(g, b9, hss):
        if master.proto == 0x30:
            delta = ((b9 ^ 128) - 68) if hss else b9 - 58
            eff = 112 + (delta * 2 + 1) // 3
        else:
            eff = min(255, 112 + ((b9 - master.offsets[hss]) * 4 + 2) // 5)
        return [(80, 0xE0, master.proto | hss), (g, 0xB9, b9), (g, 0xE5, eff)]

    u.hook_add(UC_HOOK_CODE, capture, begin=master.sender, end=master.sender)
    ok = True
    for hss, sites in enumerate(master.sites):
        for grp, va in enumerate(sites):
            for g, k, v in ((80, 0xB9, 0x80), (grp, 0xBC, 0x64), (grp, 0xB1, 0xFF)):
                ok &= run(va, va + 4, g, k, v) and events == [(g, k, v)]
            for v in (0, 7, 10, 58, 80, 0x88, 0xB0, 0xC0, 0xFE, 0xFF):
                direct = master.proto == 0x30 or v != 255
                want = expected(grp, v, hss) if direct else [(grp, 0xB9, v)]
                ok &= run(va, va + 4, grp, 0xB9, v) and events == want
    if device == "v860iin_g3":
        # Exercise the real HSS conversion with active, manual and muted groups.
        u.mem_write(0x20000403, bytes([0, 1, 0]))
        u.mem_write(0x2000040E, bytes([0, 10, 0]))
        u.mem_write(0x2000042A, bytes([19] * 3))
        u.mem_write(0x20000446, bytes([1, 1, 1]))
        u.mem_write(0x2000045F, bytes([30]))
        u.mem_write(0x20000457, bytes([80, 90, 100]))
        for iso in (90, 96, 100):
            u.mem_write(0x2000045C, bytes([iso]))
            adjustment = 2 * (96 - iso)
            want = expected(0, (80 + adjustment + 254 - 56) & 255, 1)
            ok &= run(_G3_START, _G3_END) and events[:3] == want
            ok &= len(events) == 7 and events[3][:2] == (1, 0xBC)
            ok &= events[4:] == expected(2, (100 + adjustment + 254 - 56) & 255, 1)
        u.mem_write(0x20000446, bytes(3))
        ok &= run(_G3_START, _G3_END) and not events
    return (ok, f"{device} 主控 Direct EV，标准 B9、8 units/EV、手动组、广播和静音")
