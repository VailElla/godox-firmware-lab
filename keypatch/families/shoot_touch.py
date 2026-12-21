"""B6 snapshot for iT30 Pro, iT32 WZ, V480 and V1 mid N.

There is no new path to the flash ISR. The Gr overlay has its own dispatcher
and existing menu, so only the non-overlay images link this helper.
"""

from __future__ import annotations

from dataclasses import dataclass

from .it30pro_gr_hooks import HOOKS


@dataclass(frozen=True)
class Layout:
    send: int
    full: int
    camera: int  # adjacent to zoom
    enabled: int
    fec: int = 0
    fifo: int = 0
    buffer: int = 0


# These are distinct arrays. In particular M+6 is not the Multi enable
# vector, and M+12 is one common Multi level, not a vector of TTL powers.
_LAYOUTS = {
    "it30pros": Layout(0x08018748, 0x08010EFC, 0x200004BA, 0x200005C2, 0x200005AC),
    "it30proc": Layout(0x08018918, 0x08011150, 0x200004BA, 0x200005C0, 0x200005AA),
    "it30pron": Layout(0x08018360, 0x08010B78, 0x20000476, 0x2000057A, 0x20000565),
    "it30prof": Layout(0x08018C04, 0x080114D0, 0x2000046E, 0x20000572, 0x2000055D),
    "it30proo": Layout(0x08018914, 0x08010F04, 0x200004BA, 0x200005B8, 0x200005A3),
    "it30prol": Layout(0x08018774, 0x08010E34, 0x200004BE, 0x200005C4, 0x200005AF),
    "it32_wz": Layout(0x08022E44, 0x08018E70, 0x200009F6, 0x20000B3C, 0x20000B26),
    "v480c": Layout(
        0x08014318, 0x0800EE50, 0x20000486, 0x200005B0, fifo=0x0802015C, buffer=0x200003D7
    ),
    "v480s": Layout(
        0x08014BC4, 0x0800F678, 0x20000482, 0x200005AE, fifo=0x0802015C, buffer=0x200003D3
    ),
    "v480n": Layout(
        0x08014360, 0x0800EC3C, 0x20000442, 0x2000056C, fifo=0x0801F5A0, buffer=0x20000393
    ),
    "v480f": Layout(
        0x08014EA4, 0x0800F7C4, 0x20000432, 0x2000055C, fifo=0x0801FE84, buffer=0x20000383
    ),
    "v480o": Layout(
        0x080143F0, 0x0800ED04, 0x20000482, 0x200005A6, fifo=0x0801F314, buffer=0x200003D3
    ),
    "v1midn": Layout(
        0x0801417C, 0x0800EC00, 0x20000442, 0x2000056C, fifo=0x0801F294, buffer=0x20000393
    ),
}


# The three V-series row pointers use the same scratch range as the
# optional V100 menu, on mutually exclusive boards. No charge timer or
# anti-replay word shares these addresses.
ROW, TITLE, VALUE, FLAG = 0x34, 0x38, 0x3C, 0xC3
_MODES = {"it30pros": 0x08020A34, "it32_wz": 0x0802DC28, "v480s": 0x0801D9A8}
_V_HOOKS = {
    "v480c": (
        (0x08019C10, "20780328", "arm"),
        (0x08019BFA, "f5f729f9", "force"),
        (0x08019D86, "faf7c7fa", "level"),
    ),
    "v480s": (
        (0x08019CF2, "9af80000", "arm"),
        (0x08019CDA, "f5f7cdfc", "force"),
        (0x08019DB6, "faf705ff", "level"),
        (0x08019C5C, "03f0a4fe", "modes"),
    ),
    "v480n": (
        (0x08018EEA, "9af80000", "arm"),
        (0x08018EAA, "f5f7c7fe", "force"),
        (0x08018FAA, "fbf7d9f9", "level"),
    ),
    "v480f": (
        (0x08019B28, "98f80000", "arm"),
        (0x08019AEA, "f5f76bfe", "force"),
        (0x08019C12, "fbf747f9", "level"),
        (0x08019B7A, "fbf793f9", "level"),
        (0x08019BC4, "fbf76ef9", "level"),
    ),
    "v480o": (
        (0x08018FDC, "98f80000", "arm"),
        (0x08018F9E, "f5f7b1fe", "force"),
        (0x080190B2, "fbf79df9", "level"),
        (0x0801902A, "fbf7e1f9", "level"),
        (0x0801906C, "fbf7c0f9", "level"),
    ),
    "v1midn": (
        (0x08018C4A, "9af80000", "arm"),
        (0x08018C0A, "f5f7f9ff", "force"),
        (0x08018D0A, "fbf737fa", "level"),
    ),
}


@dataclass(frozen=True)
class Slots:
    role: int
    mode: int
    power: int
    multi: int
    first: int
    end: int


def _slots(spec):
    if spec.device_id in _V_HOOKS:
        e = spec.ext_sl
        return Slots(
            spec.rf_cfg_base,
            e.mode_byte_ram,
            e.m_arr_ram,
            e.multi_arr_ram,
            int(spec.device_id != "v480c"),
            5,
        )
    e = spec.ext
    return Slots(spec.rf_state_addr, e.mode_ram, e.mpwr_ram, e.mpwr_ram + 12, e.rx_grp_base, 4)


def emit_v(a, spec):
    from .cm4_proii import _ThumbAsm

    a.flush_pool()
    a.align(4)
    radio = _ThumbAsm(a.pc, a.pc + 0x400)
    emit(radio, spec, spec.ext_sl.ext_sram + FLAG, False)
    blob, syms = radio.build()
    a.emit(blob)
    a.labels.update(syms)


def page_slots(spec):
    s = _LAYOUTS[spec.device_id]
    return (
        (spec.ext.mode_ram + 1, 0x10),
        (spec.ext.mpwr_ram, 0x20),
        (s.enabled, 0x30),
        (s.fec, 0x40),
    )


def _hooks(device):
    # The common role check after gain copy runs even when the shoe
    # dispatch bypasses the earlier force-sync branch. Keep that branch
    # in ONE, and avoid the legacy TTL->BC/FF sequence in ALL.
    if device in _V_HOOKS:
        yield from _V_HOOKS[device]
        return
    if device == "it32_wz":
        yield 0x08029A86, "43480078", "arm"
        yield 0x080299D6, "eff74bfa", "force"
        yield 0x0802993A, "04f075f9", "modes"
        yield 0x08029D02, "f9f79ff8", "level"
        yield 0x08029B1C, "f9f792f9", "level"
        yield 0x08029B46, "f9f77df9", "level"
        return
    if device == "it30pros":
        yield 0x0801D616, "9af80000", "arm"
        yield 0x0801D5FE, "f3f77dfc", "force"
    names = {
        "gr_shot_start": "arm",
        "gr_forced": "force",
        "gr_shot_modes": "modes",
        "gr_shot_power": "level",
        "gr_shot_multi": "level",
    }
    for va, expected, name, _ in HOOKS[device]:
        if name in names:
            yield va, expected, names[name]


def patches(device, syms, base, bl):
    for va, expected, name in _hooks(device):
        yield va - base, bytes.fromhex(expected), bl(va, syms["sht_" + name]), "SHT B6 " + name


def emit(a, spec, flag, paged):
    device = spec.device_id
    s = _LAYOUTS[device]
    wz = device == "it32_wz"
    modes = _MODES.get(device)
    slots = _slots(spec)

    def load(reg, addr):
        a.ldr_lit(reg, addr)
        a.ldrb_i(reg, reg, 0)

    def send(key, delay=200, broadcast=False):
        if broadcast:
            a.movs(0, 0x50)
        else:
            a.mov_r(0, 4)
        a.movs(1, key)
        a.bl(s.send)
        a.movs(0, delay)
        a.bl(spec.delay_us)

    for name, target in (("force", s.full), ("modes", modes), ("level", s.send)):
        if target is None:
            continue
        a.label("sht_" + name)
        # Never drop metering or Multi rate/count. Only BC and BD were
        # already emitted in the group snapshot.
        if name == "level":
            a.cmp_i(1, 0xBC)
            a.bcc16("eq", "sht_level_test")
            a.cmp_i(1, 0xBD)
            a.bcc("ne", target)
            a.label("sht_level_test")
        load(3, flag)
        a.cmp_i(3, 1)
        a.bcc("ne", target)
        a.bx_lr()

    a.label("sht_arm")
    a.push([0, 1, 2, 3, 4, 5, 6, 7, 12], lr=True)
    load(0, slots.role)
    a.cmp_i(0, 3)
    a.bcc("ne", "sht_done")
    load(0, flag)
    a.cmp_i(0, 1)
    a.bcc("ne", "sht_done")
    if wz:
        load(4, 0x200000C9)
        load(5, 0x200000CF)
        a.cmp_i(4, 1)
        a.bcc("hi", "sht_done")
        a.cmp_i(5, 0)
        a.bcc("eq", "sht_done")
        a.adds_r(5, 5, 4)
        a.cmp_i(5, 5)
        a.bcc("hi", "sht_done")
    else:
        a.movs(4, slots.first)
        a.movs(5, slots.end)

    if modes:
        # Camera 3 obtains its C0 from the modes helper replaced above.
        # Other camera types already have a C0 ahead of B3.
        load(2, s.camera)
        a.cmp_i(2, 3)
        a.bcc16("ne", "sht_ready")
        send(0xC0, 20, True)
        a.label("sht_ready")
    load(6, slots.mode)
    a.and_i(6, 6, 3)
    a.cmp_i(6, 2)
    a.bcc16("ne", "sht_loop")
    a.movs(2, 2)
    send(0xB1, 20, True)

    a.label("sht_loop")
    a.cmp_i(6, 2)
    a.bcc16("ne", "sht_normal")
    a.ldr_lit(1, s.enabled)
    a.ldrb_idx(2, 1, 4)
    a.cmp_i(2, 1)
    a.bcc16("ne", "sht_inactive")
    load(2, slots.multi)
    a.b16("sht_multi")
    a.label("sht_inactive")
    a.movs(2, 0xFF)
    a.label("sht_multi")
    send(0xBD)
    a.b16("sht_next")

    a.label("sht_normal")
    a.ldr_lit(1, slots.mode + 1)
    a.ldrb_idx(7, 1, 4)
    a.movs(2, 0)
    a.cmp_i(7, 0)
    a.bcc16("eq", "sht_mode")
    a.movs(2, 1)
    a.label("sht_mode")
    send(0xB1)
    a.cmp_i(7, 0)
    a.bcc16("eq", "sht_next")  # B9/E5 belong to the metering path.
    a.cmp_i(7, 1)
    a.bcc16("ne", "sht_off")
    a.ldr_lit(1, slots.power)
    a.ldrb_idx(2, 1, 4)
    a.b16("sht_m")
    a.label("sht_off")
    a.movs(2, 0xFF)
    a.label("sht_m")
    send(0xBC)

    a.label("sht_next")
    a.adds_i(4, 1)
    a.cmp_r(4, 5)
    a.bcc16("lo", "sht_loop")
    if paged:
        # Multi emits broadcast B1=2, which already synchronizes other pages.
        a.cmp_i(6, 2)
        a.bcc16("eq", "sht_zoom")
        a.bl("tx16_sync_offpage")
        a.label("sht_zoom")
    load(2, s.camera + 1)
    send(0xB2, 200, True)
    a.label("sht_done")
    a.pop([0, 1, 2, 3, 4, 5, 6, 7, 12], lr=True)
    load(0, slots.role)
    if device in ("it30proc", "it30prol", "v480c"):
        a.cmp_i(0, 3)
    a.bx_lr()


def emit_pages(a, spec, ram, flag):
    """Sync only non-live slots, using the normal bank-aware encoder."""
    s = _LAYOUTS[spec.device_id]
    slots = _slots(spec)
    first = slots.first

    def value(table):
        a.ldr_lit(2, ram + table)
        a.ldrb_idx(2, 2, 6)

    def send(key):
        a.mov_r(0, 6)
        a.adds_i(0, 10)
        a.and_i(0, 0, 15)
        a.orr_i(0, 0, 0x80)
        a.movs(1, key)
        a.bl(s.send)
        a.movs(0, 200)
        a.bl(spec.delay_us)

    a.label("tx16_sync_offpage")
    a.push([0, 1, 2, 4, 5, 6, 7], lr=True)
    a.ldr_lit(4, ram)
    a.ldrb_i(0, 4, 1)
    a.cmp_i(0, 1)
    a.bcc("ne", "txso_done")
    a.ldrb_i(0, 4, 2)
    a.cmp_i(0, 0)
    a.bcc("ne", "txso_done")
    a.movs(0, 1)
    a.strb_i(0, 4, 2)
    a.ldrb_i(5, 4, 0)
    a.movs(0, 4 - first)
    a.muls(5, 0)
    a.movs(6, 0)

    a.label("txso_lp")
    a.subs_r(0, 6, 5)
    a.and_i(0, 0, 15)
    a.cmp_i(0, 4 - first)
    a.bcc16("lo", "txso_next")
    a.ldr_lit(0, slots.mode)
    a.ldrb_i(0, 0, 0)
    a.and_i(0, 0, 3)
    a.cmp_i(0, 2)
    a.bcc16("ne", "txso_normal")
    value(0x30)
    a.cmp_i(2, 1)
    a.bcc16("ne", "txso_multi_off")
    a.ldr_lit(2, slots.multi)
    a.ldrb_i(2, 2, 0)
    a.b16("txso_multi")
    a.label("txso_multi_off")
    value(0x50)
    a.cmp_i(2, 1)
    a.bcc16("ne", "txso_next")
    a.movs(2, 255)
    a.label("txso_multi")
    send(0xBD)
    a.b16("txso_next")

    a.label("txso_normal")
    value(0x10)
    a.mov_r(7, 2)
    a.cmp_i(7, 2)
    a.bcc16("lo", "txso_used")
    # In ALL, explicitly retire OFF groups that have been on screen.
    # Never take over an untouched page belonging to a different shooter.
    a.ldr_lit(0, flag)
    a.ldrb_i(0, 0, 0)
    a.cmp_i(0, 1)
    a.bcc16("ne", "txso_next")
    value(0x50)
    a.cmp_i(2, 1)
    a.bcc16("ne", "txso_next")
    a.label("txso_used")
    # The camera only meters live slots. Match the Gr overlay's off-page
    # policy: a compensation byte is not a metered level or Direct EV.
    a.movs(2, 1)
    send(0xB1)
    a.cmp_i(7, 1)
    a.bcc16("ne", "txso_mute")
    value(0x20)
    a.b16("txso_power")
    a.label("txso_mute")
    a.movs(2, 255)
    a.label("txso_power")
    send(0xBC)
    a.label("txso_next")
    a.adds_i(6, 1)
    a.cmp_i(6, 16)
    a.bcc16("lo", "txso_lp")
    a.movs(0, 0)
    a.strb_i(0, 4, 2)
    a.label("txso_done")
    a.pop([0, 1, 2, 4, 5, 6, 7], pc=True)


def verify(spec, payload, syms, check):
    """Run the actual B6 call sites up to the RF driver, not menu strings."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_LR,
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_R1,
        UC_ARM_REG_R2,
        UC_ARM_REG_SP,
    )

    from .cm4_proii import EXT_RAM_SHOOT, TX16_RAM_BASE, _make_uc

    device = spec.device_id
    wz = device == "it32_wz"
    s = _LAYOUTS[device]
    slots = _slots(spec)
    if device in _V_HOOKS:
        from .cm4_v100 import UC_STACK, _uc_create

        fifo, buf = s.fifo, s.buffer
        cpu, stack = _uc_create(spec, payload), UC_STACK
        flag = spec.ext_sl.ext_sram + FLAG
    else:
        fifo = spec.ext.tx4_ldbuf_va - (6 if wz else 26)
        buf = spec.ext.tx_buf_ram
        cpu, _, stack = _make_uc(payload)
        flag = EXT_RAM_SHOOT
    frames = []
    native = []

    def log(u, addr, size, data):
        if addr == fifo:
            frames.append(tuple(u.mem_read(buf, 4)))
        elif addr != spec.delay_us:
            native.append(addr)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for fn in (
        fifo,
        spec.delay_us,
        s.full,
        _MODES.get(device),
    ):
        if fn:
            cpu.hook_add(UC_HOOK_CODE, log, begin=fn, end=fn)

    sites = {name: va for va, _, name in _hooks(device)}

    def put(va, *values):
        cpu.mem_write(va, bytes(values))

    def run(name, arg=0, key=0, value=0):
        frames.clear()
        native.clear()
        site = sites[name]
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), (arg, key, value)):
            cpu.reg_write(reg, val)
        cpu.emu_start(site | 1, site + 4, count=5000)
        return cpu.reg_read(UC_ARM_REG_PC) == site + 4 and cpu.reg_read(UC_ARM_REG_SP) == stack

    ok = True
    put(s.camera, 3, 85)
    put(slots.role, 3)
    put(flag, 0)
    ok &= run("arm") and not frames
    ok &= run("force") and native == [s.full]
    if "modes" in sites:
        ok &= run("modes") and bool(native)
    put(flag, 1)
    ok &= run("force") and not native
    if "modes" in sites:
        ok &= run("modes") and not native
    for role in (0, 1, 2, 4):
        put(slots.role, role)
        ok &= run("arm") and not frames and cpu.reg_read(UC_ARM_REG_R0) == role
    check(ok, "SHT ONE preserves forced updates, ALL is TX-only")

    ok = True
    put(slots.role, 3)
    for first in (0, 1) if wz else (slots.first,):
        count = slots.end - first
        if wz:
            put(0x200000C9, first)
            put(0x200000CF, count)
        put(slots.mode, 1)
        put(slots.mode + 1 + first, *(0, 1, 2, 1, 1)[:count])
        limit = 80 if device in _V_HOOKS else 100
        put(slots.power + first, *(12, limit, 27, 63, 52)[:count])
        put(s.enabled + first, *(1, 0, 1, 0, 1)[:count])
        put(slots.multi, 57)
        prefix = [(80, 0xC0, 3)] if "modes" in sites else []
        expected = prefix + [
            (10, 0xB1, 0),
            (11, 0xB1, 1),
            (11, 0xBC, limit),
            (12, 0xB1, 1),
            (12, 0xBC, 255),
        ]
        if count >= 4:
            expected += [(13, 0xB1, 1), (13, 0xBC, 63)]
        if count == 5:
            expected += [(14, 0xB1, 1), (14, 0xBC, 52)]
        for _ in range(2):
            ok &= run("arm") and frames == [(0xA9, *p) for p in expected + [(80, 0xB2, 85)]]
        for key in (0xBC, 0xBD):
            ok &= run("level", first, key, 20) and not frames
        for key in (0xBE, 0xBF, 0xB9):
            ok &= run("level", first, key, 20) and frames == [(0xA9, 10, key, 20)]
        put(slots.mode, 2)
        multi = (
            prefix
            + [(80, 0xB1, 2)]
            + [(10 + i, 0xBD, 57 if i % 2 == 0 else 255) for i in range(count)]
        )
        ok &= run("arm") and frames == [(0xA9, *p) for p in multi + [(80, 0xB2, 85)]]
    check(ok, "SHT ALL consecutive TX: live TTL, M, OFF, Multi, B2, no fire")
    if "tx16_sync_offpage" in syms:
        put(slots.mode, 1)
        put(TX16_RAM_BASE, 1, 1, 0)
        put(TX16_RAM_BASE + 0x10, *([2] * 16))
        put(TX16_RAM_BASE + 0x10, 1, 0, 2)
        put(TX16_RAM_BASE + 0x20, 100)
        put(TX16_RAM_BASE + 0x50, 1, 1, 1)
        put(TX16_RAM_BASE + 0x41, 23)
        ok = run("arm") and frames[-7:] == [
            (0xA9, *p)
            for p in [
                (10, 0xB1, 1),
                (10, 0xBC, 100),
                (11, 0xB1, 1),
                (11, 0xBC, 255),
                (12, 0xB1, 1),
                (12, 0xBC, 255),
                (80, 0xB2, 85),
            ]
        ]
        put(slots.mode, 2)
        put(TX16_RAM_BASE + 0x30, 0, 1, 0)
        ok &= run("arm") and frames[1 + len(prefix) : 4 + len(prefix)] == [
            (0xA9, 10, 0xBD, 255),
            (0xA9, 11, 0xBD, 57),
            (0xA9, 12, 0xBD, 255),
        ]
        check(ok, "SHT ALL changed page: M, muted stale TTL, OFF and Multi")
    put(flag, 0)
    if "tx16_sync_offpage" in syms:
        put(TX16_RAM_BASE, 0, 0, 0)
    check(run("level", first, 0xBC, 61) and frames == [(0xA9, 10, 0xBC, 61)], "SHT back to ONE: BC")
