"""Exercise complete group loops on pinned speedlights. No radio I/O.

The source probes start at the camera input stores. They distinguish a
shared value from separately addressable input bytes. They cannot measure
what an actual body reports for a specific scene.
"""

from __future__ import annotations

import unittest
from itertools import product

import fri
import speedlite_cm0_native_ttl as engine
from dfuse import unpack_dfu
from families import avr_direct, g1_fri, legacy_direct
from families import cm0_speedlite as family
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP
from verify_hss import _original

from devices import load

F, R = 0x08000000, 0x20000000

# Start/end of the normal and HSS loops. Camera input store. The C
# routines have one additional delay at the bottom of each iteration.
LOOPS = {
    "v860iiic": (0x11B48, 0x11B88, 0x11C78, 0x11CB2, 0x1311C, 0x1544C),
    "v860iiis": (0x10E86, 0x10F36, 0x10FAE, 0x10FF6, 0x12E3C, 0),
    "v860iiin": (0x107AA, 0x10862, 0x108BA, 0x10902, 0x12F04, 0),
    "v860iiif": (0x10F06, 0x10FB8, 0x11012, 0x1105A, 0x12F4A, 0),
    "v860iiio": (0x100DE, 0x10190, 0x101EA, 0x10232, 0x12730, 0),
    "v1c": (0x11A1C, 0x11A5C, 0x11B4C, 0x11B86, 0x12FD8, 0x1532C),
    "v1s": (0x10BAA, 0x10C5A, 0x10CD2, 0x10D1A, 0x12B70, 0),
    "v1n": (0x104A2, 0x1055A, 0x105B2, 0x105FA, 0x12C04, 0),
    "v1f": (0x10B4E, 0x10C00, 0x10C5A, 0x10CA2, 0x12B66, 0),
    "v1o": (0xFD82, 0xFE34, 0xFE8E, 0xFED6, 0x123C8, 0),
    "v1proc": (0x12148, 0x12188, 0x12278, 0x122B2, 0x13720, 0x15AEC),
    "v1pros": (0x114A2, 0x11552, 0x115CA, 0x11612, 0x134F0, 0),
    "v1pron": (0x10DB6, 0x10E6E, 0x10EC6, 0x10F0E, 0x13594, 0),
    "v1prof": (0x114E2, 0x11594, 0x115EE, 0x11636, 0x135AA, 0),
    "v1proo": (0x10722, 0x107D4, 0x1082E, 0x10876, 0x12E1C, 0),
    "v1p": (0x1068E, 0x10740, 0x1079A, 0x107E2, 0x12AF8, 0),
}
SAMPLES = {"c": 128, "s": 16, "n": 88, "f": 46, "o": 40, "p": 45}


class Master:
    def __init__(self, name, image, info, ext, high):
        self.name = name
        self.mount = name[-1]
        self.high = high
        layout = LOOPS[name]
        self.start, self.end = layout[2 * high : 2 * high + 2]
        self.store = layout[4]
        self.frames = []
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(F, 0x20000)
        u.mem_map(R, 0x10000)
        u.mem_write(load(name).DEVICE["base"], image)
        self.raw = ext["nttl_ttl_ram"]
        self.mode = ext["sa_gmode"]
        self.fec = info.get("canon_oncam_fec_ram", self.mode + 44)
        u.mem_write(self.raw - 1, bytes([26 if high else 10]))
        if "nikon_iso_ram" in info:
            u.mem_write(info["nikon_iso_ram"], b"\x1e")
        if "om_hp_ram" in info:
            u.mem_write(info["om_hp_ram"], b"\x15")
        self.mask = R + 0x2600
        u.mem_write(self.mask, b"\1" * 8)

        def bus(cpu, addr, size, ctx):
            if addr == info["rf_tx_4b"]:
                self.frames.append(tuple(cpu.mem_read(info["tx_buf_ram"], 4)))
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

        stubs = [info["rf_tx_4b"]]
        if layout[-1]:
            stubs += [info["keep_dly"], F + layout[-1]]
        for target in stubs:
            u.hook_add(UC_HOOK_CODE, bus, begin=target, end=target)

    def step(self, start, stop, regs):
        u = self.u
        for i in range(8):
            u.reg_write(UC_ARM_REG_R0 + i, regs.get(i, 0))
        u.reg_write(UC_ARM_REG_LR, R + 0x3301)
        u.reg_write(UC_ARM_REG_SP, R + 0x3800)
        u.emu_start((F + start) | 1, F + stop, count=60000)
        if (
            u.reg_read(UC_ARM_REG_PC) != F + stop
            or u.reg_read(UC_ARM_REG_SP) != R + 0x3800
        ):
            raise AssertionError(f"{self.name} loop {start:#x} did not finish")

    def inputs(self, value):
        a = self.store
        u = self.u
        u.mem_write(self.raw, bytes([1, 2, 3, 4]))
        if self.mount == "c":
            # Distinct addressed stores, rather than assuming a single
            # observation per byte in the downstream output loop.
            for i, offset in enumerate((-84, -58, -30, 0)):
                self.step(a + offset, a + offset + 4, {1: value + i})
        elif self.mount == "s":
            pro = self.name == "v1pros"
            self.step(a, a + 28, {3 if pro else 4: value | 32, 2 if pro else 3: 3})
        elif self.mount == "n":
            buf = R + 0x2700
            u.mem_write(buf + 2, bytes(range(value, value + 4)))
            self.step(a - 2, a + 18, {4: buf})
        elif self.mount == "f":
            self.step(a, a + 6, {1: 1})
            self.step(a + 12, a + 20, {0: self.raw, 1: value})
        elif self.mount == "o":
            self.step(a, a + 14, {1: value})
        elif self.mount == "p":
            self.step(a, a + 10, {0: value})
        return list(u.mem_read(self.raw, 4))

    def run(self, raw, fec, skip=None):
        self.frames.clear()
        u = self.u
        code = self.mount
        first = int(code != "c")
        u.mem_write(self.raw, bytes(raw))
        u.mem_write(self.fec, bytes(fec))
        u.mem_write(self.mode, bytes(5))
        if skip is not None:
            u.mem_write(self.mode + first + skip, b"\2")
        if code == "c":
            regs = (self.mode, self.raw, self.fec)
        elif self.high:
            regs = (self.mode, self.mask, 0)
        elif code == "s":
            regs = (self.mask, self.raw - 1, self.mode)
        else:
            regs = (self.mask, self.mode, 0)
        self.step(self.start, self.end, dict(enumerate(regs, 5)))
        return list(self.frames)


class SpeedlightGroups(unittest.TestCase):
    def test_normal_hss_and_fec(self):
        for name in LOOPS:
            with self.subTest(device=name):
                original = _original(name)
                mod = load(name)
                dm = family._discover_dotmatrix_sites(original)
                ext = family._discover_extended_sites(original, mod.SPEC, dm)
                info = engine.discover_native_ttl_sites(original, mod.SPEC, dm, ext)
                # Builds with a runtime selector must also prove that the
                # standard default is clean when linear support is present.
                flags = getattr(family, "PROTOCOL_FLAGS_OFFSET", None)
                protocols = [(False, False), (True, True)]
                if flags is not None:
                    protocols.append((True, False))
                for (compiled, direct), high in product(protocols, (False, True)):
                    image = mod.apply(
                        original, 0x6210, options={"native_ttl": compiled}
                    )[0]
                    q = Master(name, image, info, ext, high)
                    if flags is not None:
                        q.u.mem_write(
                            mod.SPEC["settings_base"] + flags, bytes([int(direct)])
                        )
                    v = SAMPLES[q.mount]
                    shared = q.mount in "sfop"
                    source = q.inputs(v)
                    self.assertEqual(
                        source, [v] * 4 if shared else list(range(v, v + 4))
                    )
                    rows = 4 if q.mount == "c" and not high else 3
                    groups = list(range(10, 10 + rows))
                    first = int(q.mount != "c")
                    raw, fec = [v] * 5, [0] * 5

                    def levels(
                        values, offsets, expected, skip=None, q=q, direct=direct
                    ):
                        wire = q.run(values, offsets, skip)
                        b9 = [(g, n) for a, g, k, n in wire if a == 0xA9 and k == 0xB9]
                        e5 = [(g, n) for a, g, k, n in wire if a == 0xA9 and k == 0xE5]
                        self.assertEqual([g for g, n in b9], expected)
                        self.assertEqual([g for g, n in e5], expected if direct else [])
                        return dict(e5 if direct else b9)

                    base = levels(raw, fec, groups)
                    for j in range(rows):
                        remain = [g for g in groups if g != j + 10]
                        self.assertEqual(
                            levels(raw, fec, remain, j), {g: base[g] for g in remain}
                        )
                        offsets = fec.copy()
                        offsets[j + first] = 8 if not first else 6
                        changed = levels(raw, offsets, groups)
                        self.assertEqual(
                            [g for g in groups if base[g] != changed[g]], [10 + j]
                        )
                        values = raw.copy()
                        values[first + j] += 4
                        changed = levels(values, fec, groups)
                        expected = (
                            (groups if j == 0 else [])
                            if high and not first
                            else [10 + j]
                        )
                        self.assertEqual(
                            [g for g in groups if base[g] != changed[g]], expected
                        )


# Normal and HSS input pairs, before the control and exposure conversions.
# C uses the same five-group loop after the two synchronisation paths.
LEGACY = {
    "ad360iic": (
        0x3176,
        0x3941,
        0x398A,
        (
            0xE6E6,
            0xE6DC,
            0xD8B8,
        ),
    ),
    "ad360iin": (
        0x3029,
        0x3021,
        0x307A,
        (
            0xCABE,
            0xCAD2,
            0xCAF6,
            0xCB0A,
            0xCB2E,
            0xCB42,
            0xCB84,
            0xCB98,
            0xCBBC,
            0xCBD0,
            0xCBF4,
            0xCC08,
        ),
    ),
    "v860iic": (
        0x3326,
        0x3AF1,
        0x3B42,
        (
            0x1073C,
            0x10732,
            0xF816,
        ),
    ),
    "v860iin": (
        0x3089,
        0x3081,
        0x30DC,
        (
            0xEABE,
            0xEAD2,
            0xEAF6,
            0xEB0A,
            0xEB2E,
            0xEB42,
            0xEB84,
            0xEB98,
            0xEBBC,
            0xEBD0,
            0xEBF4,
            0xEC08,
        ),
    ),
    "v860iis": (
        0x2F2E,
        0x2F25,
        0x2F81,
        (
            0xF5C8,
            0xF5DC,
            0xF61E,
            0xF632,
            0xF674,
            0xF688,
            0xF780,
            0xF794,
            0xF7C2,
            0xF7D6,
            0xF804,
            0xF818,
        ),
    ),
    "v860iif": (
        0x2FDF,
        0x2FC6,
        0x3056,
        (
            0x1199A,
            0x119AC,
            0x119F0,
            0x11A02,
            0x11A44,
            0x11A56,
            0x11C7E,
            0x11C90,
            0x11CC0,
            0x11CD2,
            0x11D02,
            0x11D14,
        ),
    ),
    "v860iio": (
        0x2F2A,
        0x2F21,
        0x2F7D,
        (
            0x104DC,
            0x104EE,
            0x10532,
            0x10544,
            0x10586,
            0x10598,
            0x10866,
            0x10878,
            0x108A8,
            0x108BA,
            0x108EA,
            0x108FC,
        ),
    ),
    "tt685c": (
        0x3327,
        0x3AF2,
        0x3B43,
        (
            0x10762,
            0x10758,
            0xF83C,
        ),
    ),
    "tt685n": (
        0x308A,
        0x3082,
        0x30DD,
        (
            0xEADC,
            0xEAF0,
            0xEB14,
            0xEB28,
            0xEB4C,
            0xEB60,
            0xEBA2,
            0xEBB6,
            0xEBDA,
            0xEBEE,
            0xEC12,
            0xEC26,
        ),
    ),
    "tt685s": (
        0x2D2E,
        0x2D25,
        0x2D7F,
        (
            0xF106,
            0xF11A,
            0xF15C,
            0xF170,
            0xF1B2,
            0xF1C6,
            0xF2BE,
            0xF2D2,
            0xF300,
            0xF314,
            0xF342,
            0xF356,
        ),
    ),
    "tt685f": (
        0x2DDF,
        0x2DC6,
        0x2E54,
        (
            0x114C8,
            0x114DA,
            0x1151E,
            0x11530,
            0x11572,
            0x11584,
            0x117AC,
            0x117BE,
            0x117EE,
            0x11800,
            0x11830,
            0x11842,
        ),
    ),
    "tt685o": (
        0x2D2A,
        0x2D21,
        0x2D7B,
        (
            0xFFE0,
            0xFFF2,
            0x10036,
            0x10048,
            0x1008A,
            0x1009C,
            0x1036A,
            0x1037C,
            0x103AC,
            0x103BE,
            0x103EE,
            0x10400,
        ),
    ),
}


X1 = {
    # raw, FEC, group mode, normal start/end, optional HSS variant
    "x1tc": (0x2375, 0x238E, 0x23CF, (0xAC16, 0xAD32)),
    "x1tn": (0x267B, 0x268C, 0x26D5, (0xB784, 0xB834)),
    "x1ts": (0x2191, 0x21D9, 0x2221, (0x84FC, 0x857C, 0x85FE, 0x867E)),
}


class Legacy:
    def __init__(self, name, image):
        self.name = name
        rom = fri.unpack_fri(image)["payload"]
        self.raw, self.fec, self.mode, self.pairs = (X1 if name in X1 else LEGACY)[name]
        self.count = 5 if name in X1 or len(self.pairs) == 3 else 3
        self.frames = []
        tx = self.tx = avr_direct.TX[name]

        def capture(cpu):
            self.frames.append(tuple(cpu.sram[tx.buf : tx.buf + 4]))

        pc = tx.entry + (26 if name not in X1 and name[-1] in "sfo" else 24)
        call = int.from_bytes(rom[pc : pc + 2], "little")
        if call >> 12 not in (12, 13):
            raise AssertionError(f"Unexpected AVR radio call in {name}")
        target = pc + 2 + 2 * (((call & 4095) ^ 2048) - 2048)
        stubs = {target: capture}
        if name == "x1tn":
            stubs[0xAF24] = lambda _: None  # delay
        elif name not in X1 and self.count == 5:
            stubs[self.pairs[2]] = lambda _: None  # delay
        self.cpu = g1_fri.AvrEmu(rom, stubs=stubs)
        if name not in X1:
            self.cpu.load_data_section(load(name).SPEC["power_spec"]["df"])

    def call(self, start, stop=0xFFFFFE):
        u = self.cpu
        before = u.sp
        if not u.run(start, sentinel=stop, max_insns=12000) or u.sp != before:
            raise AssertionError((self.name, start, u.stop_reason, u.pc))

    def x1(self, hss, changed=None):
        u = self.cpu
        u.sram[self.fec : self.fec + 5] = bytes(
            6 if j == changed else 0 for j in range(5)
        )
        u.sram[self.mode : self.mode + 5] = bytes(5)
        if self.name == "x1tn":
            u.sram[0x262F] = hss
            # The camera parser updates only A-C here. Seed two distinct
            # sentinels to ensure we do not count D/E as new measurements.
            u.sram[self.raw : self.raw + 5] = bytes([0, 0, 0, 80, 81])
            u.sram[0x25E0:0x25E3] = bytes([84, 85, 86])
            self.call(0xD03E, 0xD056)
            if list(u.sram[self.raw : self.raw + 5]) != [84, 85, 86, 80, 81]:
                raise AssertionError("N input slots changed")
        else:
            u.regs[24], u.regs[22], u.regs[20] = 80, 179, hss
            self.call(self.tx.entry)
            if self.name == "x1tc":
                u.sram[0x2367] = 26 if hss else 10
                u.sram[0x23FF:0x2404] = bytes([160] * 5)
                for i, site in enumerate((0xDEBC, 0xDEE4, 0xDF0C, 0xDF34, 0xDF48)):
                    u.regs[24] = 148 + i
                    self.call(site, site + 4)
            else:
                u.sram[0x21BC] = 26 if hss else 10
                u.sram[0x2206] = 28 | 32
                self.call(0x93D2, 0x93EE)
        self.frames.clear()
        start = 2 if hss and len(self.pairs) == 4 else 0
        self.call(*self.pairs[start : start + 2])
        return self.frames.copy()

    def run(self, hss, changed=None):
        u, n, mount = self.cpu, self.count, self.name[-1]
        level = {"c": 138, "s": 18, "n": 72, "o": 28, "f": 29}[mount]
        u.sram[self.raw : self.raw + n] = bytes([level] * n)
        u.sram[self.fec : self.fec + n] = bytes(n)
        u.sram[self.mode : self.mode + n] = bytes(n)
        if changed is not None:
            u.sram[self.fec + changed] = 8 if n == 5 else 6
        if mount in "sfo":
            u.sram[self.mode - 2] = 26 if hss else 10
        u.regs[24], u.regs[22], u.regs[20] = 80, 179, hss
        self.call(self.tx.entry)
        self.frames.clear()
        if n == 5:
            self.call(*self.pairs[:2])
        else:
            for j in range(6 * hss, 6 * hss + 6, 2):
                self.call(self.pairs[j], self.pairs[j + 1])
        return self.frames.copy()


class LegacyGroups(unittest.TestCase):
    def check_fec(self, run, count, hss, direct, start=10):
        def read(index=None):
            events = run(hss, index)
            groups = [g for a, g, k, v in events if a == 0xA9 and k == 0xB9]
            self.assertEqual(groups, [(start + i) & 15 for i in range(count)])
            linear = [g for a, g, k, v in events if a == 0xA9 and k == 0xE5]
            self.assertEqual(linear, groups if direct else [])
            return [
                v
                for a, g, k, v in events
                if a == 0xA9 and k == (0xE5 if direct else 0xB9)
            ]

        before = read()
        for row in range(count):
            after = read(row)
            self.assertEqual([j for j in range(count) if before[j] != after[j]], [row])

    def test_avr(self):
        for name in LEGACY:
            with self.subTest(device=name):
                raw = _original(name)
                image = load(name).apply(raw, 0x6210)[0]
                for enhanced, other in enumerate((raw, image)):
                    q = Legacy(name, other)
                    m = load(name)
                    switch = enhanced and hasattr(m, "avr_controls")
                    for direct in (False, True) if switch else (bool(enhanced),):
                        if switch:
                            q.cpu.sram[m.avr_controls.settings(m.SPEC)] = int(direct)
                        for hss in range(2):
                            self.check_fec(q.run, q.count, hss, direct)

    def test_x1_avr(self):
        for name in X1:
            with self.subTest(device=name):
                raw = _original(name)
                m = load(name)
                for enhanced, image in enumerate((raw, m.apply(raw, 0x6210)[0])):
                    fixture = Legacy(name, image)
                    switch = enhanced and hasattr(m, "x1t_avr")
                    for direct in (False, True) if switch else (bool(enhanced),):
                        if switch:
                            fixture.cpu.sram[m.x1t_avr.STATE[name]] = int(direct)
                        for offset in range(16 if enhanced else 1):
                            if enhanced:
                                fixture.cpu.sram[m.SPEC["x1t_ext"]["gr_ram"]] = offset
                            for hss in range(2):
                                self.check_fec(fixture.x1, 5, hss, direct, 10 + offset)

    def test_x1_thumb(self):
        for name, (normal, high, width, fec, gain, sync) in {
            "x1tf": (0xB078, 0xB18C, 0x37, 0x5E, 0x96, 0xB6),
            "x1to": (0xADFA, 0xAF14, 0x30, 0x58, 0x8C, 0xAA),
        }.items():
            device = load(name)
            raw = _original(name)
            spec = legacy_direct.MASTERS[name]
            for enhanced, image in enumerate((raw, device.apply(raw, 0x6210)[0])):
                modes = (
                    (False, True)
                    if enhanced and hasattr(device, "x1t_panel")
                    else (bool(enhanced),)
                )
                for direct in modes:
                    self.check_x1(
                        name,
                        image,
                        enhanced,
                        direct,
                        spec,
                        normal,
                        high,
                        width,
                        fec,
                        gain,
                        sync,
                    )

    def check_x1(
        self, name, image, enhanced, direct, spec, normal, high, width, fec, gain, sync
    ):
        u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        u.mem_map(F, 0x20000)
        u.mem_map(R, 0x8000)
        u.mem_write(load(name).DEVICE["base"], unpack_dfu(image)["payload"])
        frames = []

        # Capture the actual radio driver after address translation, not
        # the sender's zero-based group parameter.
        radio, buffer, bank = {
            "x1tf": (0x0800BB08, R + 0xEF, R + 0x463),
            "x1to": (0x0800B860, R + 0xE6, R + 0x39E),
        }[name]

        def send(cpu, pc, size, ctx):
            frame = tuple(cpu.mem_read(buffer, 4))
            if frame[2] in (0xB9, 0xE5) and frame[3] != 0xFF:
                frames.append(frame)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        u.hook_add(UC_HOOK_CODE, send, begin=radio, end=radio)
        if enhanced and hasattr(load(name), "x1t_panel"):
            u.mem_write(load(name).x1t_panel.RAM, bytes([int(direct)]))

        def step(pc, stop):
            u.reg_write(UC_ARM_REG_SP, R + 0x4000)
            u.emu_start(pc | 1, stop, count=25000)
            self.assertEqual(u.reg_read(UC_ARM_REG_PC), stop)
            self.assertEqual(u.reg_read(UC_ARM_REG_SP), R + 0x4000)

        def run(hss, changed):
            u.mem_write(R + sync, bytes([26 if hss else 10]))
            u.mem_write(R + width, bytes([count]))
            u.mem_write(
                R + fec + 1, bytes(250 if j == changed else 0 for j in range(5))
            )
            if name == "x1tf":
                u.reg_write(UC_ARM_REG_R0 + 2, 42)
                step(F + 0xBF3E, F + 0xBF4C)
            else:
                u.reg_write(UC_ARM_REG_R0 + 2, R + 0x1000)
                u.mem_write(R + 0x1002, bytes([42]))
                step(F + 0xC348, F + 0xC360)
            self.assertEqual(bytes(u.mem_read(R + gain, 6)), bytes([42] * 6))
            frames.clear()
            step(F + (high if hss else normal), spec.sites[hss][-1] + 4)
            return frames.copy()

        banks = ((0, 3, 10), (1, 5, 10), (2, 5, 11))
        for selected, count, first in banks if enhanced else banks[:2]:
            u.mem_write(bank, bytes([selected]))
            for hss in range(2):
                with self.subTest(name=name, direct=direct, high=hss, bank=selected):
                    self.check_fec(run, count, hss, direct, first)

    def test_v860iin_g3(self):
        name = "v860iin_g3"
        raw = _original(name)
        m = load(name)
        self.check_g3(raw, False)
        image = m.apply(raw, 0x6210)[0]
        if hasattr(m, "g3_panel"):
            self.check_g3(image, False)
            self.check_g3(image, True, m.g3_panel.RAM)
        else:
            self.check_g3(image, True)

    def check_g3(self, image, direct, settings=None):
        u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(F, 0x20000)
        u.mem_map(R, 0x10000)
        u.mem_write(F + 0x3000, image)
        if settings is not None:
            u.mem_write(settings, bytes([1]))
        frames = []

        def capture(cpu, pc, size, ctx):
            frames.append(tuple(cpu.mem_read(R + 0x501, 4)))
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

        u.hook_add(UC_HOOK_CODE, capture, begin=F + 0x121A4, end=F + 0x121A4)

        def run(high, changed):
            frames.clear()
            u.mem_write(R + 0x402, bytes(4))
            u.mem_write(R + 0x446, bytes([1, 1, 1]))
            u.mem_write(R + 0x42A, bytes(6 if i == changed else 0 for i in range(3)))
            u.mem_write(R + 0x457, bytes([88, 88, 88]))
            u.mem_write(R + 0x45C, bytes([30]))
            u.reg_write(UC_ARM_REG_SP, R + 0x3800)
            u.reg_write(UC_ARM_REG_LR, R + 0x3301)
            start, end = (0x10BF8, 0x10C96) if high else (0x108C0, 0x109D8)
            u.emu_start(F + start + 1, F + end, count=50000)
            self.assertEqual(u.reg_read(UC_ARM_REG_PC), F + end)
            return frames.copy()

        for hss in range(2):
            self.check_fec(run, 3, hss, direct)


if __name__ == "__main__":
    unittest.main()
