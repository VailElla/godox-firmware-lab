"""Replay X3 group properties and iT30 Pro S exposures through receiver code.

The registry test works without firmware. The radio matrix requires local
input images, pinned exactly as for the full selftest. It executes A9
dispatchers and output selectors, without physical hardware.
"""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

import cm0_dfuse_native_ttl as compact
import dfuse
import fri
import speedlite_cm0_native_ttl as matrix
import speedlite_cm4_native_ttl as dual
import trigger_native_ttl
import verify_hss
from families import (
    avr_direct,
    cm0_speedlite,
    cm4_proii,
    cm4_v100,
    compact_direct,
    g1_fri,
    legacy_direct,
    proii_direct,
    speedlite_direct,
    studio_direct,
)
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_SP,
)

from devices import DEVICE_IDS, load

# Fixed A9 dispatchers: entry, current TTL byte, profile, initial RAM for
# group A. Offsets are relative to flash and SRAM; no firmware is bundled.
_STUDIO = {
    "ad100": (0xAFC4, 0x1BE, 0x185, {0x17D: 1, 0x17C: 1, 0x487: 1}),
    "ad200": (0xB170, 0x1AC, 0x16E, {0x166: 1, 0x165: 1, 0x421: 1}),
    "ad200a": (0xB044, 0x90, 0x52, {0x49: 1, 0x4A: 1, 0x370: 1}),
    "ad200_v1": (0xA7FC, 0x88, 0x51, {0x49: 1, 0x7C: 1, 0x335: 1}),
    "ad300": (0xADE8, 0x1F0, 0x1B1, {0x1A9: 1, 0x1E3: 1, 0x495: 1}),
    "ad400": (0xC134, 0x169, 0x143, {0x123: 10}),
    "ad600pro": (0xC104, 0x179, 0x150, {0x12F: 10, 0x148: 1}),
    "ad1200": (0xC178, 0x1C9, 0x17B, {}),
}
_MANUAL = {"ad600m", "ad600bm_g3", "ad600bmii", "p2400"}
_MATRIX = {"v1" + m for m in "csnfop"} | {
    prefix + m for prefix in ("v1pro", "v860iii") for m in "csnfo"
}
_IT32 = {"it32", "it32r", "it32_wz"}
_POCKET = {"ad100proii", "ad200proii_mask"}
_COMPACT = {k for k, v in compact._MODEL_SPECS.items() if v["rx"]}
_RECEIVERS = (
    set(avr_direct.RX)
    | set(legacy_direct.RECEIVERS)
    | _COMPACT
    | _MATRIX
    | set(_STUDIO)
    | _POCKET
    | set(cm4_proii.PROII_NTTL_SPECS)
    | set(cm4_proii.IT_NTTL_SPECS)
    | set(cm4_v100.NATIVE_TTL_RX_SPECS)
    | _IT32
) - _MANUAL
_SENDERS = (
    set(avr_direct.TX)
    | set(legacy_direct.MASTERS)
    | set(verify_hss.MODELS)
    | set(trigger_native_ttl.SUPPORTED_DEVICE_IDS)
    | set(compact_direct.SUPPORTED_MODELS)
    | _MATRIX
    | set(dual.SPEEDLITE_NATIVE_TTL_SPECS)
    | _IT32
)


def _arm(model, original, *, stock=False):
    """Return (entry points, energy byte, optional profile byte, RAM setup)."""
    ram = 0x20000000
    device = load(model)
    if model in _STUDIO:
        fn, value, profile, init = _STUDIO[model]
        return [0x08000000 + fn], ram + value, ram + profile, {ram + a: v for a, v in init.items()}
    if model == "ad100proii":
        return [0x080149A0, 0x08016024], ram + 0x60, ram + 0x21, {device.RAM_SETTINGS + 16: 0}
    if model == "ad200proii_mask":
        return (
            [device.RF1_RX_FN, device.RF2_RX_FN],
            device.RAM_TTL_PWR,
            device.RAM_BRAND,
            {device.RAM_RF_GROUP: 10},
        )
    if model in _MATRIX:
        sites = cm0_speedlite._discover_dotmatrix_sites(original)
        ext = cm0_speedlite._discover_extended_sites(original, device.SPEC, sites)
        if stock:
            # The original address filter reads its own group before
            # selecting the meter slot. The 16-group overlay replaces it.
            entry = ext["rx_a9"]
            off = entry - device.DEVICE["base"]
            insn = original[off + 6:off + 12]
            if insn[1:4] != b"\x4b\x1b\x78" or insn[5] != 0x33 or insn[4] not in (9, 10):
                raise AssertionError(f"{model} stock group filter changed")
            literal = ((entry + 10) & ~3) + insn[0] * 4
            group = struct.unpack_from("<I", original, literal - device.DEVICE["base"])[0]
            slot = 10 - insn[4]
            # Four single-meter builds store B9 without the group offset.
            scalar = model in ("v1s", "v1pros", "v860iiif", "v860iiis")
            value = ext["nttl_ttl_ram"] + (0 if scalar else slot)
            return [entry], value, ext["nttl_brand_ram"], {group: slot, ext["nttl_cur_g"]: slot}
        return (
            [ext["rx_a9"]],
            ext["nttl_ttl_ram"],
            ext["nttl_brand_ram"],
            {ext["nttl_cur_g"]: 0, cm0_speedlite._NTTL_BASE_ADDR + 3: 0},
        )
    if model in _COMPACT:
        rx = compact._MODEL_SPECS[model]["rx"]
        index = 0 if model.endswith("c") else 1
        return [rx["a9_entry"]], rx["ttl_ram"] + index, None, {rx["sgrp_addr"]: index}
    if model in legacy_direct.RECEIVERS:
        rx = legacy_direct.RECEIVERS[model]
        index = int(model == "v860iin_g3")
        return [rx.handler], ram + rx.energy + index, ram + rx.profile, {ram + rx.group: index}
    if model in cm4_proii.PROII_NTTL_SPECS:
        p = cm4_proii.PROII_NTTL_SPECS[model]
        return [p["p1_fn"], p["p2_fn"]], p["ttl"], p["brand"], {p["grp_s"] + p["grp_off"]: 0}
    if model == "it32r":
        return [0x08026900], 0x1000FF49, 0x20000B89, {0x20000828: 4, 0x2000082A: 10, 0x20000B3D: 1}
    p = (cm4_v100.NATIVE_TTL_RX_SPECS | cm4_proii.IT_NTTL_SPECS)[model]
    init = {p["rx_s"]: 4, p["rx_s"] + 2: 10, p["cur_g"]: 1}
    energy = p.get("ttl_arr", p.get("ttl")) + 1
    if not stock and model.startswith("v100"):
        init[0x1000FE88] = 3
    if model == "it32":
        # The 16-group build moves the original A slot into CCM RAM.
        if stock:
            energy = 0x20000B4C
        else:
            init[0x1000FA4C] = 1
    return [p["fn"]], energy, p["brand"], init


def _thumb(model, original, image, *, stock=False):
    d = load(model).DEVICE
    if d["image"].lower().endswith(".dfu"):
        image = dfuse.unpack_dfu(image)["payload"]
    entries, value, profile, memory = _arm(model, original, stock=stock)
    end, stack = 0x2003FF00, 0x2003FE00
    cpu = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    for start, length in [(0x08000000, 0x200000), (0x20000000, 0x60000), (0x10000000, 0x10000)]:
        cpu.mem_map(start, length)
    cpu.mem_write(d["base"], image)
    for addr, v in memory.items():
        cpu.mem_write(addr, bytes([v]))

    def receive(g, k, v):
        for reg, arg in (
            (UC_ARM_REG_R0, g),
            (UC_ARM_REG_R1, k),
            (UC_ARM_REG_R2, v),
            (UC_ARM_REG_LR, end | 1),
            (UC_ARM_REG_SP, stack),
        ):
            cpu.reg_write(reg, arg)
        cpu.emu_start(entry | 1, end, count=3000)
        if cpu.reg_read(UC_ARM_REG_PC) != end or cpu.reg_read(UC_ARM_REG_SP) != stack:
            raise AssertionError(f"{model} dispatcher {entry:#x} did not return for {k:#x}")
        return cpu.mem_read(value, 1)[0], cpu.mem_read(profile, 1)[0] if profile else None

    for entry in entries:
        yield receive


def _avr(model, image, *, stock=False):
    spec = load(model).SPEC
    profile, value = avr_direct.RX[model]
    layout = spec.get("flash_ext") or spec["x1r_ext"]
    addr = layout.get("ext_gr_ram", layout.get("gr_addr"))
    entry = layout["rf_entry"] - {"x1rc_g1": 16, "x1rn_g1": 20, "x1rs_g1": 18}.get(model, 4)
    cpu = g1_fri.AvrEmu(fri.unpack_fri(image)["payload"])
    if spec.get("power_spec"):
        cpu.load_data_section(spec["power_spec"]["df"])
    if stock and spec.get("flash_ext"):
        # The native group A slot is zero on C speedlights and one on
        # the remaining AVR lights. The overlay has its own group byte.
        group = layout["gr_ram"] if "gr_ram" in layout else spec["power_spec"]["dial_up"]["gr_ram"]
        slot = int(not model.endswith("c"))
        cpu.sram[group] = slot
        value += slot
    else:
        cpu.sram[addr] = int(model == "ad600")
    sp = cpu.sp

    def receive(g, k, v):
        cpu.regs[24], cpu.regs[22], cpu.regs[20] = g, k, v
        if not cpu.run(entry, max_insns=2000) or cpu.sp != sp:
            raise AssertionError(f"{model} dispatcher {entry:#x} failed for {k:#x}")
        return cpu.sram[value], cpu.sram[profile]

    yield receive


class _ShoeS:
    """Run the S hot-shoe MCU's two packet builders. Stub SPI and delays."""

    def __init__(self, tx):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        u.mem_map(0x08000000, 0x10000)
        u.mem_map(0x20000000, 0x4000)
        u.mem_write(0x08002000, tx[0xA0000:0xA8000])
        for pc in (0x080063E0, 0x08006508, 0x08006AE4, 0x08006B24):
            u.hook_add(UC_HOOK_CODE, self.spi, begin=pc, end=pc)

    def spi(self, cpu, pc, _size, _ctx):
        if pc == 0x080063E0:
            self.sent.append(cpu.reg_read(UC_ARM_REG_R0) & 255)
            # The final FF clocks back the command acknowledgement.
            cpu.reg_write(UC_ARM_REG_R0, self.sent[0] if len(self.sent) == self.n else 0)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def packet(self, raw, hs, third, alternate, *, pre=False):
        self.sent = bytearray()
        self.n = 5 if pre else 10
        u, end, sp = self.u, 0x20003F00, 0x20003700
        for off, value in ((0x13E, raw), (0x14B, third), (0x171, 32 if alternate else 0),
                           (0x115, 8 if pre else 26 if hs else 10), (0x160, hs)):
            verify_hss._put(u, 0x20000000 + off, value)
        u.reg_write(UC_ARM_REG_SP, sp)
        u.reg_write(UC_ARM_REG_LR, end | 1)
        u.reg_write(UC_ARM_REG_R0, 80)
        u.reg_write(UC_ARM_REG_R1, raw)
        u.emu_start(0x08006A69 if pre else 0x0800669D, end, count=5000)
        if (u.reg_read(UC_ARM_REG_PC) != end or u.reg_read(UC_ARM_REG_SP) != sp
                or u.reg_read(UC_ARM_REG_R0) != 0 or len(self.sent) != self.n
                or self.sent[-1] != 255 or self.sent[-2] != (sum(self.sent[:-2]) + 1) & 255):
            raise AssertionError(f"invalid shoe transfer {self.sent.hex()}")
        # Camera.packet appends the same checksum when driving the SPI ISR.
        return bytes(self.sent[:-2])


class AD200ProII(unittest.TestCase):
    def test_linear_selector_without_images(self):
        ad = verify_hss.ad
        cpu = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        cpu.mem_map(ad.BASE, 0x60000)
        cpu.mem_map(0x20000000, 0x20000)
        cpu.mem_map(0x10000000, 0x10000)
        patches, _ = ad._direct_ev_patches()
        for site, code, _ in patches:
            cpu.mem_write(site, code)
        for site, lookup in ((0x0800CFCC, 0x0800D00C), (0x0800D0A8, 0x0800D0EE)):
            for active in (False, True):
                verify_hss._put(cpu, ad.RAM_NTTL_STATE + proii_direct.DIRECT_ACTIVE, int(active))
                stop = lookup if active else site + 4
                for energy in range(256):
                    verify_hss._put(cpu, ad.RAM_TTL_PWR, energy)
                    actual = ad._call(cpu, stop, site)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), 0x1000E000)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_LR), stop)
                    expected = min(100, max(0, (5 * (energy - 112) + 1) // 4))
                    self.assertEqual(actual, expected if active else energy)

    def test_it30pros_shutter_to_timer(self):
        tx = load("it30pros").apply(verify_hss._original("it30pros"), 0x5261,
                                   options={"tx_gr_scroll": True})[0]
        light = verify_hss.ad.apply(verify_hss._original("ad200proii_mask"), 0x5261,
                                    options={"unlock_8192": True})[0]
        self.check_it30pros_pair(tx, light)

    def _camera(self, tx, *, stock=False):
        path = Path(__file__).resolve().parents[1] / "devices/it30pros/gr_scroll"
        sys.path.insert(0, str(path))
        try:
            from shoot import Camera, VALUE, hw
        finally:
            sys.path.pop(0)

        class Digital(Camera):
            # Run the actual digital trigger to the D5 FIFO. Replace only
            # its SysTick delay in addition to the board's peripheral stubs.
            def hardware(self, cpu, pc, size, data):
                if pc != hw.digital:
                    super().hardware(cpu, pc, size, data)

        d = Digital(tx)
        d.u.hook_add(UC_HOOK_CODE, d.skip_io, begin=0x08027EC0, end=0x08027EC0)
        if stock:
            # The stock S profile stores A as the first visible meter
            # record. The Gr extension binds it to a slot via the UI.
            d.byte(hw.metered, 0x80)
            d.byte(hw.active_mask, 2)
            d.u.mem_write(hw.enabled + 1, bytes((1, 0, 0, 0)))
            d.u.mem_write(hw.mode + 1, bytes((0, 2, 2, 2)))
            d.u.mem_write(hw.fec + 1, bytes(4))
        else:
            d.select("A")
            d.drain()
            d.detail("A")
            d.manual()
            d.key(VALUE)  # OFF
            d.key(VALUE)  # TTL
            self.assertEqual(d.mode(), "TTL")
            d.back()
            d.drain()
        d.byte(hw.enabled, 0)
        d.byte(hw.mode, 2)  # no local flash
        d.byte(hw.other_setting, 1)  # TCM on
        d.byte(hw.thirds, 0)
        return d

    def test_it30pros_standard_to_stock(self):
        original = verify_hss._original("it30pros")
        light = verify_hss._original("ad200proii_mask")
        tx = load("it30pros").apply(original, 0x5261, options={"tx_gr_scroll": True})[0]
        self.check_it30pros_standard(original, tx, light)

    def check_it30pros_standard(self, original, tx, light):
        control = self._camera(original, stock=True)
        d = self._camera(tx)
        from menu import TX
        from shoot import FLAGS, LINEAR, hw

        d.switch(3)
        d.goto(TX)
        self.assertEqual(d.byte(FLAGS), 0)
        d.menu_press()
        self.assertEqual(d.byte(FLAGS), LINEAR)
        d.menu_press()
        self.assertEqual(d.byte(FLAGS), 0)
        d.switch(1)
        d.drain()
        cameras = (control, _ShoeS(original)), (d, _ShoeS(tx))
        for hs in (0, 1):
            for raw in (5, 10, 20, 30, 35, 47):
                for ev in (0, -3, -9, 3, 9):
                    with self.subTest(hss=hs, raw=raw, thirds=ev):
                        commands, outputs = [], []
                        for camera, shoe in cameras:
                            camera.byte(hw.shot, 0)
                            camera.byte(hw.fec + 1, -2 * ev & 255)
                            pre = camera.packet(shoe.packet(24, hs, 0, 0, pre=True)) + camera.edge()[0]
                            main = camera.packet(shoe.packet(raw, hs, 0, 0))
                            self.assertFalse(any(0xE0 <= p[2] <= 0xE5 for p in pre + main))
                            frame, = camera.edge()[0]
                            self.assertEqual(frame, b"\xd5\x19")
                            # The unmodified UI refreshes other manual groups.
                            commands.append([f for f in pre + main if f[1] in (10, 80)])
                            value, = [p[3] for p in main if p[1:3] == b"\x0a\xb9"]
                            rx = verify_hss._Receiver(light, ttl=1, trace_hss=True)
                            for f in pre + main:
                                self.assertIsNone(rx.feed(f))
                            self.assertEqual(verify_hss._byte(rx.u, verify_hss.ad.RAM_TTL_PWR), value)
                            if not hs:
                                verify_hss.ad._call(rx.u, rx.end, 0x0800FD80)
                            self.assertEqual(rx.feed(frame), "HSS" if hs else "REG")
                            outputs.append((rx.periods, rx.compares, rx.enabled) if hs
                                           else bytes(rx.u.mem_read(0x2000004E, 2)))
                        expected, current = commands
                        if hs and (raw, ev) in ((5, -3), (5, -9), (10, -9)):
                            # Negative FEC below the S floor stays clamped.
                            expected = [f[:3] + b"\0" if f[1:3] == b"\x0a\xb9" else f for f in expected]
                        self.assertEqual(current, expected)
                        self.assertEqual(outputs[0], outputs[1])

    def check_it30pros_pair(self, tx, light):
        d = self._camera(tx)
        from shoot import FLAGS, LINEAR, LOW, VALUE, hw

        ad = verify_hss.ad
        for direct in (False, True):
            d.byte(FLAGS, LOW | (LINEAR if direct else 0))
            for hs in (0, 1):
                for n, gain in enumerate((32, 64, 80)):
                    with self.subTest(direct=direct, hss=hs, gain=gain):
                        rx = verify_hss._Receiver(light, ttl=1, trace_hss=True)
                        pre = d.preflash(0x80 if hs else 32) + d.edge()[0]
                        self.assertEqual(pre[-1], b"\xa9\x50\xb4\x01")
                        for frame in pre:
                            self.assertIsNone(rx.feed(frame))
                        rx.u.mem_write(0x2000004E, struct.pack("<H", 5300))  # prior full flash
                        main = d.prepare(hs, gains=(48, gain, 80, 96))
                        self.assertIn(bytes((0xA9, 10, 0xB9, gain if hs else gain + 10)), main)
                        for frame in main:
                            self.assertIsNone(rx.feed(frame))
                        fired, _ = d.edge()
                        self.assertEqual(fired, [b"\xd5\x19"])
                        self.assertEqual(rx.feed(fired[0]), "HSS" if hs else "REG")
                        # V1.05 H200 II bank, gain 32/64/80. Check the
                        # timer commands, including the 64 -> 134 tick regression.
                        if hs:
                            ticks = (39, 50, 64) if direct else (42, 45, 74)
                            self.assertEqual(rx.compares, [max(42, ticks[n])] + [ticks[n]] * 100)
                            self.assertEqual(rx.periods, [840] * 101)
                            self.assertEqual(rx.enabled, [1, 0])
                        else:
                            widths = (69, 175, 337) if direct else (82, 234, 505)
                            width = int.from_bytes(rx.u.mem_read(0x2000004E, 2), "little")
                            self.assertEqual(width, widths[n])

                        if direct:
                            # Convert the same group via LVGL and take another
                            # shot on the same receiver after simulated recharge.
                            d.byte(hw.shot, 0)
                            verify_hss._put(rx.u, 0x20000048, 1)
                            d.detail("A")
                            d.manual()
                            d.back()
                            frames = d.drain()
                            code = (85, 53, 38)[n] if hs else (75, 43, 28)[n]
                            self.assertIn(bytes((0xA9, 10, 0xBC, code)), frames)
                            for frame in frames + d.prepare(hs):
                                self.assertIsNone(rx.feed(frame))
                            self.assertEqual(verify_hss._byte(rx.u, ad.RAM_M_POWER), code)
                            ad._call(rx.u, rx.end, 0x0800FD80)
                            fired, _ = d.edge()
                            self.assertEqual(fired, [b"\xd5\x19"])
                            self.assertEqual(rx.feed(fired[0]), "HSS" if hs else "REG")
                            if hs:
                                self.assertEqual(rx.compares[101:], rx.compares[:101])
                                self.assertEqual(rx.periods[101:], rx.periods[:101])
                                self.assertEqual(rx.enabled, [1, 0, 1, 0])
                            else:
                                self.assertEqual(int.from_bytes(rx.u.mem_read(0x2000004E, 2), "little"), width)
                            d.byte(hw.shot, 0)
                            d.detail("A")
                            d.key(VALUE)
                            d.key(VALUE)
                            self.assertEqual(d.mode(), "TTL")
                            d.back()
                            d.drain()

        self.check_shoe_to_tcm(tx, light, d, hw, FLAGS, VALUE)

    def check_shoe_to_tcm(self, tx, light, d, hw, flags, value_key):
        """Exercise the real hot shoe, two edges, then replay TCM on the same RX."""
        from controls import PLUS, MINUS

        shoe = _ShoeS(tx)
        from shoot import LINEAR, LOW
        d.byte(flags, LOW | LINEAR)
        d.byte(hw.shot, 0)
        d.detail("A")
        last = 0
        # Compensation in thirds, HSS, camera code, sync subtype, alternate
        # scale, expected gain, B9, E5, manual level, width or sustained CCR.
        cases = (
            (0, 0, 8, 0, 0, 2, 12, 108, 105, 38),
            (0, 1, 5, 0, 0, 10, 10, 106, 108, 36),
            (0, 1, 20, 0, 0, 60, 60, 146, 58, 47),
            (-9, 0, 5, 0, 0, 0, 10, 82, 130, 22),
            (-9, 1, 5, 0, 0, 10, 0, 82, 130, 32),
            (-9, 1, 8, 2, 0, 20, 7, 96, 120, 34),
            (-4, 0, 10, 0, 0, 7, 10, 102, 113, 33),
            (-4, 1, 9, 0, 0, 23, 10, 106, 108, 36),
            (0, 1, 90, 2, 1, 56, 63, 149, 54, 50),
            (0, 0, 90, 2, 1, 26, 36, 127, 81, 60),
            (6, 0, 30, 0, 0, 57, 87, 168, 30, 295),
            (9, 1, 32, 0, 0, 100, 130, 202, 0, 315),
        )
        for ev, hs, raw, third, alt, gain, b9, e5, level, ticks in cases:
            with self.subTest(thirds=ev, hs=hs, raw=raw, sync=third, alternate=alt):
                for _ in range(abs(ev - last)):
                    d.key(PLUS if ev > last else MINUS)
                last = ev
                d.back()
                d.drain()
                rx = verify_hss._Receiver(light, ttl=1, trace_hss=True)
                writes = []

                def gpio(_cpu, _kind, addr, _size, val, _ctx):
                    writes.append((addr, val))

                rx.u.hook_add(UC_HOOK_MEM_WRITE, gpio, begin=0x40020000, end=0x40020840)
                pre = d.packet(shoe.packet(24, hs, third, alt, pre=True))
                for frame in pre + d.edge()[0]:
                    self.assertIsNone(rx.feed(frame))
                self.assertEqual(writes, [(0x40020818, 8), (0x40020018, 128), (0x40020018, 1 << 23)])
                main = shoe.packet(raw, hs, third, alt)
                self.assertEqual(main, bytes([0xB6, hs, third] + [gain] * 5))
                frames = d.packet(main)
                self.assertEqual([f[2:] for f in frames if f[1] == 10 and f[2] in (0xB9, 0xE5)],
                                 [bytes([0xB9, b9]), bytes([0xE5, e5])])
                for frame in frames:
                    self.assertIsNone(rx.feed(frame))
                # Do not run a background task between B4 and the TTL edge.
                for manual in (False, True):
                    if manual:
                        d.byte(hw.shot, 0)
                        verify_hss._put(rx.u, 0x20000048, 1)  # simulated recharge
                        d.detail("A")
                        d.manual()
                        d.back()
                        frames = d.drain()
                        self.assertIn(bytes((0xA9, 10, 0xBC, level)), frames)
                        for frame in frames + d.prepare(hs):
                            self.assertIsNone(rx.feed(frame))
                        verify_hss.ad._call(rx.u, rx.end, 0x0800FD80)
                    fired, _ = d.edge()
                    self.assertEqual(fired, [b"\xd5\x19"])
                    self.assertEqual(rx.feed(fired[0]), "HSS" if hs else "REG")
                    if hs:
                        self.assertEqual(rx.compares[-101:], [max(42, ticks)] + [ticks] * 100)
                        self.assertEqual(rx.periods[-101:], [840] * 101)
                        self.assertEqual(rx.enabled[-2:], [1, 0])
                    else:
                        self.assertEqual(int.from_bytes(rx.u.mem_read(0x2000004E, 2), "little"), ticks)
                d.byte(hw.shot, 0)
                d.detail("A")
                d.key(value_key)
                d.key(value_key)
                self.assertEqual(d.mode(), "TTL")

    def test_x3_high_speed_tail(self):
        ad = verify_hss.ad
        light = ad.apply(verify_hss._original("ad200proii_mask"), 0x5261,
                         options={"unlock_8192": True})[0]
        for tx in verify_hss.MODELS:
            with self.subTest(tx=tx):
                frames = verify_hss._ba(tx, 26)[0]
                self.assertEqual(frames[-2:], [(80, 0xC0, 1), (80, 0xB4, 2)])
                eff = next(v for g, k, v in frames if g == 10 and k == 0xE5)
                code = min(130, max(0, ((192 - eff) * 10 + 4) // 8))
                rx = verify_hss._Receiver(light, ttl=1, trace_hss=True)
                manual = verify_hss._Receiver(light, power=code, trace_hss=True)
                for prop in frames:
                    self.assertIsNone(rx.feed(bytes((0xA9, *prop))))
                self.assertEqual(verify_hss._byte(rx.u, ad.RAM_NTTL_STATE + proii_direct.DIRECT_ACTIVE), 1)
                for prop in ((80, 0xB3, 1), (80, 0xB4, 2)):
                    self.assertIsNone(manual.feed(bytes((0xA9, *prop))))
                for r in (rx, manual):
                    self.assertEqual(r.feed(b"\xd5\x19"), "HSS")
                self.assertEqual(rx.compares, manual.compares)
                self.assertEqual(rx.periods, manual.periods)
                rx.feed(b"\xa9\x0a\xb9\x60")
                self.assertEqual(verify_hss._byte(rx.u, ad.RAM_BRAND), 1)
                self.assertEqual(verify_hss._byte(rx.u, ad.RAM_NTTL_STATE + proii_direct.DIRECT_ACTIVE), 0)

    def test_no_stale_width_without_reading(self):
        ad = verify_hss.ad
        for extended in (False, True):
            light = ad.apply(verify_hss._original("ad200proii_mask"), 0x5261,
                             options={"unlock_1024": extended})[0]
            rx = verify_hss._Receiver(light, ttl=1)
            rx.u.mem_write(0x20000046, bytes(2))
            rx.u.mem_write(0x2000004E, b"\x55\x55")
            rx.feed(bytes((0xA9, 10, 0xE5, 0xB0)))
            rx.feed(bytes((0xA9, 80, 0xB4, 2)))
            self.assertEqual(rx.u.mem_read(0x2000004E, 2), bytes(2))
            self.assertIsNone(rx.feed(b"\xd5\x19"))
            self.assertEqual(rx.branches, [])
            self.assertEqual(verify_hss._byte(rx.u, 0x20000042), 0)
            rx.u.mem_write(0x20000046, struct.pack("<H", 0x1EF))
            rx.feed(bytes((0xA9, 10, 0xE5, 0xA0)))
            rx.feed(bytes((0xA9, 80, 0xB4, 2)))
            self.assertEqual(rx.feed(b"\xd5\x19"), "REG")
            self.assertEqual(int.from_bytes(rx.u.mem_read(0x2000004E, 2), "little"), 193)

    def test_standard_after_direct_matches_stock(self):
        """A sender may resume B9 without repeating C0 after the last E5."""
        ad = verify_hss.ad
        stock = verify_hss._original("ad200proii_mask")
        light = ad.apply(stock, 0x5261)[0]

        def output(rx, entry, brand, hs, value, borrow):
            def prop(group, key, val):
                ad._call(rx.u, rx.end, entry, {0: group, 1: key, 2: val})
                self.assertEqual(rx.u.reg_read(UC_ARM_REG_PC), rx.end)

            prop(80, 0xC0, brand)
            prop(80, 0xB3, hs)
            if borrow:
                prop(10, 0xE5, 0x78)
            prop(10, 0xB9, value)
            prop(80, 0xB4, 2)
            if hs or not borrow:  # the patched normal path may see D5 before its next poll
                ad._call(rx.u, rx.end, 0x0800FDE0 if hs else 0x0800FD80)
            read = rx.u.mem_read
            return (read(ad.RAM_BRAND, 1), read(ad.RAM_TTL_PWR, 1), read(0x2000015C, 1),
                    read(ad.HSS_COMPARE if hs else 0x2000004E, 2), read(ad.HSS_PERIOD, 2))

        for entry in (ad.RF1_RX_FN, ad.RF2_RX_FN):
            for brand in range(1, 8):
                for hs in (0, 1):
                    a, b = (verify_hss._Receiver(im, ttl=1) for im in (stock, light))
                    for value in range(256):
                        self.assertEqual(output(a, entry, brand, hs, value, False),
                                         output(b, entry, brand, hs, value, True),
                                         (hex(entry), brand, hs, value))

    def test_group_energy_at_output(self):
        # E5 is already compensated. Test the chosen table entry all the
        # way through voltage scaling and timer setup, not just the RX byte.
        ad = verify_hss.ad
        stock = verify_hss._original("ad200proii_mask")
        light = ad.apply(stock, 0x5261, options={"unlock_8192": True})[0]
        for entry in (ad.RF1_RX_FN, ad.RF2_RX_FN):
            for head, sub, bank in ((1, 6, 0), (2, 2, 1), (3, 7, 1), (4, 0x44, 2), (1, 5, 0)):
                rx = verify_hss._Receiver(light, ttl=1, head=head, sub=sub)
                u = rx.u

                def prop(group, key, value):
                    ad._call(u, rx.end, entry, {0: group, 1: key, 2: value})
                    self.assertEqual(u.reg_read(UC_ARM_REG_PC), rx.end)

                def word(addr):
                    return int.from_bytes(u.mem_read(addr, 2), "little")

                def table(addr, n, idx):
                    return struct.unpack_from("<H", stock, addr - ad.BASE + 202 * n + 2 * idx)[0]

                for hs in (0, 1):
                    prop(80, 0xC0, 3)
                    prop(80, 0xB3, hs)
                    prop(10, 0xB9, 64)
                    prop(80, 0xE0, 0x20 | hs)
                    for eff in range(256):
                        prop(10, 0xE5, eff)
                        prop(11, 0xE5, 0xC0)
                        prop(80, 0xE5, 7)
                        # Check the written heat index and the actual pulse
                        # separately. Neither may wrap at the low end.
                        idx = min(100, max(0, (5 * (eff - 112) + 1) // 4))
                        code = min(130, max(0, ((192 - eff) * 10 + 4) // 8))
                        extended = head != 4 and sub != 5
                        u.mem_write(0x2000004E, b"\x55\x55")
                        prop(80, 0xB4, 2)
                        if hs:
                            ad._call(u, rx.end, 0x0800FDE0)
                            actual = word(ad.HSS_PERIOD) << 10 | word(ad.HSS_COMPARE)
                            if not extended:
                                expected = table(ad.HSS_TTL_TABLE, bank, idx)
                            elif code <= 70:
                                off = ad.HSS_TABLE - ad.BASE + bank * ad.HSS_STRIDE + 2 * (80 - code)
                                expected = struct.unpack_from("<H", stock, off)[0]
                            else:
                                expected = (40 << 10) | (42 - (code - 67) // 6)
                        else:
                            actual = word(0x2000004E)
                            expected = table(ad.TTL101_TABLE_ADDR, 3 if head == 4 else bank, idx)
                            if extended and code > 100:
                                expected = (expected * (164 - code) + 32) // 64
                        self.assertEqual(actual, expected, (hex(entry), head, hs, eff))
                        self.assertEqual(verify_hss._byte(u, 0x2000015C), idx)
                        self.assertEqual(verify_hss._byte(u, ad.RAM_M_POWER), 30)
                        self.assertEqual(verify_hss._byte(u, 0x2000003A), 0)
                    # A fresh B9 must restore the actual profile even if
                    # the sender doesn't repeat C0 between exposures.
                    prop(11, 0xB9, 9)
                    self.assertEqual(verify_hss._byte(u, ad.RAM_BRAND), 1)
                    prop(10, 0xB9, 64)
                    self.assertEqual(verify_hss._byte(u, ad.RAM_BRAND), 3)
                    self.assertEqual(verify_hss._byte(u, ad.RAM_TTL_PWR), 64)
                    prop(10, 0xE5, 0xC0)
                    prop(80, 0xC0, 1)
                    prop(10, 0xB9, 0x80)
                    self.assertEqual(verify_hss._byte(u, ad.RAM_BRAND), 1)
                    self.assertEqual(verify_hss._byte(u, ad.RAM_NTTL_STATE + proii_direct.DIRECT_ACTIVE), 0)


def _selector_cpu(image, base, memory):
    u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    u.mem_map(0x08000000, 0x200000)
    u.mem_map(0x20000000, 0x100000)
    u.mem_map(0x10000000, 0x10000)
    u.mem_write(base, image)
    for addr, value in memory.items():
        verify_hss._put(u, addr, value)
    return u


def _prop(u, handler, group, key, value):
    end = 0x20004000
    for reg, arg in ((UC_ARM_REG_R0, group), (UC_ARM_REG_R1, key),
                     (UC_ARM_REG_R2, value), (UC_ARM_REG_SP, end),
                     (UC_ARM_REG_LR, end | 1)):
        u.reg_write(reg, arg)
    u.emu_start(handler | 1, end, count=500)
    if u.reg_read(UC_ARM_REG_PC) != end or u.reg_read(UC_ARM_REG_SP) != end:
        raise AssertionError(f"incomplete A9 at {handler:#x}, {key:#x}")


class DirectEV(unittest.TestCase):
    def test_group_compensation(self):
        # Enter at the gain/FEC call. The two arms converge on the same
        # sender, whose original (slot, command, byte) ABI is checked here.
        cameras = {"it30pros": 0x20000617, "v480s": 0x20000602, "v100s": 0x200005AA}
        # Normal and HSS group loop entries from the individual images.
        loops = {
            "it30proo": (0x1D24C, 0x1D234), "v480o": (0x190A0, 0x19088), "v100o": (0x18E9A, 0x18E82),
            "it30prof": (0x1D5E6, 0x1D5CC), "v480f": (0x19BFE, 0x19BE4), "v100f": (0x199E0, 0x199C6),
            "it30prol": (0x1D168, 0x1D14E),
        }
        for name in (*cameras, *loops):
            builds = [(False, True)]
            if not name.startswith("v480"):
                builds.append((True, True))
            if name.startswith("it30pro"):
                builds.append((True, False))
            for gr, linear in builds:
                with self.subTest(model=name, groups=gr, linear=linear):
                    source = verify_hss._original(name)
                    opts = {"tx_gr_scroll": gr} if name.startswith(("it30pro", "v100")) else None
                    image = load(name).apply(source, 0x5261, options=opts)[0]
                    spec = dual.SPEEDLITE_NATIVE_TTL_SPECS[name]
                    u = _selector_cpu(image, spec.base, {})
                    if gr and name.startswith("it30pro"):
                        verify_hss._put(u, 0x2001FF94, int(linear) << 3)
                    frames = []

                    def send(cpu, pc, _size, _ctx):
                        if pc == spec.send_prop_va:
                            frames.append(verify_hss._args(cpu))
                        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

                    for addr in (spec.send_prop_va, spec.delay_us_va):
                        u.hook_add(UC_HOOK_CODE, send, begin=addr, end=addr)
                    tx = spec.b9_sites[1][0]
                    rc9 = name.startswith("v100")
                    compact_tx = {"v480s": 0x2005D328, "v480f": 0x2005D2B0,
                                  "v480o": 0x2005D2F8}.get(name)
                    modes = [(0, 0, 0), (1, 0, 0)]
                    if name in cameras:
                        modes.extend(((0, 2, 2), (1, 1, 0), (1, 2, 0)))
                    for hs, third, cam in modes:
                        start = tx - 12 if name in cameras else 0x08000000 + loops[name][hs]
                        rx = (cm4_proii.IT_NTTL_SPECS | cm4_v100.NATIVE_TTL_RX_SPECS)[name]
                        shot = rx.get("ttl_arr", rx.get("ttl")) - 1
                        verify_hss._put(u, shot, 26 if hs else 10)
                        if spec.hss_mode == "nz":
                            verify_hss._put(u, spec.hss_ram, hs)
                        if name in cameras:
                            verify_hss._put(u, spec.sony_post_mode_ram, third)
                            verify_hss._put(u, cameras[name], cam)
                        offset = {"s": (17, 17), "o": (10, 9), "f": (11, 2), "l": (10, 5)}[name[-1]][hs]
                        for direct in ((False, True) if rc9 or compact_tx else (True,)):
                            if compact_tx:
                                verify_hss._put(u, compact_tx, int(direct))
                            if rc9:
                                verify_hss._put(u, 0x1000FE88, 2 * int(direct))
                            for gain in (*range(32), 42, 64, 80, 90, 120, 127, 215, 216, 225, 226, 240, 255):
                                if name in cameras:
                                    bias = (7 if third == 2 else 0) if hs else 10
                                    neutral = gain + bias
                                else:
                                    # Let the native F/O curve select the zero-FEC
                                    # gain independently of the new wrapper.
                                    _prop(u, spec.helper1_va if hs else spec.helper0_va, gain, 0, 0)
                                    neutral = u.reg_read(UC_ARM_REG_R0)
                                    bias = 0
                                for ev in range(-9, 10):
                                    frames.clear()
                                    u.reg_write(UC_ARM_REG_R0, gain)
                                    u.reg_write(UC_ARM_REG_R1, (-ev * 2) & 255)
                                    for i in range(4, 12):
                                        u.reg_write(UC_ARM_REG_R0 + i, 0)  # first remote group
                                    u.reg_write(UC_ARM_REG_SP, 0x20004000)
                                    u.emu_start(start | 1, tx + 4, count=600)
                                    self.assertEqual(u.reg_read(UC_ARM_REG_PC), tx + 4)
                                    self.assertEqual(u.reg_read(UC_ARM_REG_SP), 0x20004000)
                                    adjusted = neutral + (0 if cam == 2 else round(ev * 10 / 3))
                                    legacy = max(bias, adjusted)
                                    b9 = min(255, legacy)
                                    eff = min(255, 112 + round((adjusted - offset) * 4 / 5))
                                    want = [(1, 0xB9, b9)]
                                    if direct and linear:
                                        want.append((1, 0xE5, eff))
                                    sent = [f for f in frames if f[1] in (0xB9, 0xE5)]
                                    self.assertEqual(sent, want, (hs, third, cam, gain, ev))

    def test_proii_normal_arm(self):
        # Exercise both A9 handlers without a background pass before D5.
        # The reference B9 path runs the stock poll, E5 uses the ROM bank.
        for name, table in (("ad300proii", 0x0803AB3C), ("ad400proii", None),
                            ("ad600proii", 0x0803ACD8)):
            with self.subTest(model=name):
                source = verify_hss._original(name)
                m = load(name)
                image = m.apply(source, 0x5261)[0]
                handlers, _, _, memory = _arm(name, source)
                mode, adc, width, poll, _ = proii_direct.PREPARE[name]
                adc, width = 0x20000000 + adc, 0x20000000 + width
                for rev in range(1 if table else 2):
                    for fn in handlers:
                        stock, rx = (_selector_cpu(b, m.DEVICE["base"], memory) for b in (source, image))
                        bank = table or (0x0803BF78, 0x0803C5F4)[rev]
                        for u in (stock, rx):
                            if not table:
                                verify_hss._put(u, 0x20000104, rev)
                                _prop(u, 0x0802A238, 0, 0, 0)  # actual table initialization
                                self.assertEqual(u.mem_read(0x20000180, 4), struct.pack("<I", bank))
                            u.mem_write(adc, struct.pack("<H", 500))
                            _prop(u, fn, 10, 0xB1, 0)
                        for profile in range(1, 8):
                            for value in (0, 20, 40, 65, 85, 100, 111, 112, 113, 137, 148, 169, 187, 192, 255):
                                for u in (stock, rx):
                                    _prop(u, fn, 80, 0xC0, profile)
                                    _prop(u, fn, 80, 0xB3, 0)
                                    _prop(u, fn, 10, 0xB9, value)
                                    u.mem_write(width, b"\x55\x55")
                                    _prop(u, fn, 80, 0xB4, 2)
                                _prop(stock, poll, 0, 0, 0)
                                self.assertEqual(rx.mem_read(width, 2), stock.mem_read(width, 2))
                                _prop(rx, fn, 10, 0xE5, value)
                                rx.mem_write(width, b"\x55\x55")
                                _prop(rx, fn, 80, 0xB4, 2)
                                idx = min(100, max(0, (5 * (value - 112) + 1) // 4))
                                self.assertEqual(rx.mem_read(width, 2), stock.mem_read(bank + 2 * idx, 2))
                        rx.mem_write(adc, bytes(2))
                        _prop(rx, fn, 80, 0xB4, 2)
                        self.assertEqual(rx.mem_read(width, 2), bytes(2))
                        # Neither M nor Multi uses the TTL refresh hook.
                        for other in (1, 2):
                            verify_hss._put(rx, 0x20000000 + mode, other)
                            rx.mem_write(width, b"\x34\x12")
                            _prop(rx, fn, 80, 0xB4, 2)
                            self.assertEqual(rx.mem_read(width, 2), b"\x34\x12")

    def test_m4_output(self):
        for name, sites in speedlite_direct.SITES.items():
            for gr in ((False, True) if name.startswith(("it30pro", "v100")) else (False,)):
                with self.subTest(model=name, gr=gr):
                    m = load(name)
                    source = verify_hss._original(name)
                    opts = {"tx_gr_scroll": gr} if name.startswith(("it30pro", "v100")) else None
                    image = m.apply(source, 0x5261, options=opts)[0]
                    handlers, energy, _, memory = _arm(name, source)
                    base = m.DEVICE["base"]
                    stock, rx = (_selector_cpu(b, base, memory) for b in (source, image))
                    for hs, (start, scale) in enumerate(sites):
                        start += 0x08000000
                        shared = name in ("ad100proii", "luxmaster")
                        stop = 0x08000000 + scale + (18 if shared else 20)
                        index_in_r0 = source[start - base] == 0

                        def lookup(cpu):
                            # The loads at the hook read the group number
                            # and fetch the actual A9 byte from that slot.
                            ptr = 0x20001FF0
                            verify_hss._put(cpu, ptr, 1)
                            cpu.reg_write(UC_ARM_REG_R0, ptr if index_in_r0 else energy - 1)
                            cpu.reg_write(UC_ARM_REG_R1, energy - 1 if index_in_r0 else ptr)
                            cpu.reg_write(UC_ARM_REG_R2, energy - 1)
                            cpu.reg_write(UC_ARM_REG_R3, 0x20002000)
                            cpu.reg_write(UC_ARM_REG_R4, 0x20002000)
                            cpu.reg_write(UC_ARM_REG_SP, 0x20004000)
                            cpu.emu_start(start | 1, stop, count=300)
                            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
                            self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), 0x20004000)
                            return cpu.reg_read(UC_ARM_REG_R0)

                        for cpu in (stock, rx):
                            _prop(cpu, handlers[0], 80, 0xC0, 3)
                            _prop(cpu, handlers[0], 80, 0xB3, hs)
                        for value in range(256):
                            _prop(rx, handlers[0], 10, 0xE5, value)
                            if hs:
                                for cpu in (stock, rx):
                                    _prop(cpu, handlers[0], 80, 0xC0, 1)
                            expected = min(100, max(0, (5 * (value - 112) + 1) // 4))
                            self.assertEqual(lookup(rx), expected, (hs, value))
                            for cpu in (stock, rx):
                                _prop(cpu, handlers[0], 10, 0xB9, value)
                            self.assertEqual(verify_hss._byte(rx, energy), value)
                            # The X5 overlay moves the iT32 group array.
                            # Compare the same input to the stock selector.
                            verify_hss._put(stock, energy, value)
                            self.assertEqual(lookup(rx), lookup(stock), (hs, value))

    def test_small_studio_output(self):
        for name in sorted(_STUDIO):
            with self.subTest(model=name):
                m = load(name)
                source = verify_hss._original(name)
                image = m.apply(source, 0x5261)[0]
                if m.DEVICE["image"].lower().endswith(".dfu"):
                    source, image = (dfuse.unpack_dfu(buf)["payload"] for buf in (source, image))
                base = m.DEVICE["base"]
                handlers, _, _, memory = _arm(name, source)
                board = studio_direct._BOARDS[name]
                if board.duplicate:
                    # Check BOTH display routines including all relative
                    # calls and literals. A different table would be unsafe.
                    tables = []
                    for entry in (board.duplicate, board.keep):
                        address = 0x08000000 + entry
                        code = studio_direct._display(name, address)
                        offset = address - base
                        self.assertEqual(source[offset:offset + len(code)], code)
                        targets = []
                        for i in range(0, len(code), 2):
                            if code[i + 1] & 0xF8 == 0x48:  # Thumb LDR literal
                                literal = ((address + i + 4) & ~3) + 4 * code[i]
                                targets.append(struct.unpack_from("<I", source, literal - base)[0])
                        tables.append(targets)
                    self.assertTrue(tables[0])
                    self.assertEqual(*tables)
                stock, rx = (_selector_cpu(b, base, memory) for b in (source, image))
                for hs, (site, _, scale) in enumerate(studio_direct._SELECTORS[name]):
                    reg = UC_ARM_REG_R2 if hs and name in studio_direct._SPLIT else UC_ARM_REG_R0
                    stop = 0x08000000 + scale + (18 if name == "ad200_v1" else 22)
                    for u in (stock, rx):
                        # AD300, AD400 and AD600 load a board-specific bias
                        # from the selected calibration structure.
                        ptr = 0x20002000 + (48 if hs else 44)
                        u.mem_write(ptr, struct.pack("<I", 0x20003000))
                        verify_hss._put(u, 0x20003002, 29 if hs else 7)

                    def run(cpu, value):
                        cpu.reg_write(UC_ARM_REG_R1, 0x20002000)
                        cpu.reg_write(UC_ARM_REG_R3, 0x20002000)
                        cpu.reg_write(reg, value)
                        cpu.reg_write(UC_ARM_REG_SP, 0x20004000)
                        cpu.emu_start(0x08000001 + site, stop, count=100)
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), 0x20004000)
                        return cpu.reg_read(reg)

                    _prop(rx, handlers[0], 80, 0xC0, 1)
                    for value in range(256):
                        _prop(rx, handlers[0], 10, 0xE5, value)
                        if hs:
                            _prop(rx, handlers[0], 80, 0xC0, 1)
                        expected = min(100, max(0, (value - 112) * 10 // 8))
                        self.assertEqual(run(rx, value), expected, (hs, value))
                        _prop(rx, handlers[0], 10, 0xB9, value)
                        self.assertEqual(run(rx, value), run(stock, value), (hs, value))

    def test_matrix_output(self):
        # Execute each selector up to the store of the actual timer index.
        # V1 C interchanges the address and value registers on HSS.
        for model in sorted(_MATRIX):
            with self.subTest(model=model):
                original = verify_hss._original(model)
                handlers, _, _, memory = _arm(model, original)
                high = matrix.BASE + original.index(matrix._SCALE)
                normal = matrix.BASE + original.rindex(matrix._SCALE)
                pro = model.startswith("v1pro")
                for enabled in (False, True):
                    image = load(model).apply(original, 0x5261, options={"native_ttl": enabled})[0]
                    u = _selector_cpu(image, matrix.BASE, memory)
                    for hs, end in ((True, high), (False, normal)):
                        begin = end - (26 if hs else 30 if pro else 22)
                        index = UC_ARM_REG_R1 if hs and model == "v1c" else UC_ARM_REG_R0
                        _prop(u, handlers[0], 80, 0xC0, 1)
                        for value in range(256):
                            for direct in (True, False):
                                _prop(u, handlers[0], 10, 0xE5 if direct else 0xB9, value)
                                if hs and direct:
                                    _prop(u, handlers[0], 80, 0xC0, 1)
                                u.reg_write(UC_ARM_REG_R0, value)
                                u.emu_start(begin | 1, end + 18, count=64)
                                self.assertEqual(u.reg_read(UC_ARM_REG_PC), end + 18)
                                raw = value
                                if not direct:
                                    if hs and value <= 192:
                                        raw += 27
                                    elif not hs and pro:
                                        raw -= 2
                                expected = max(0, min(100, (5 * (raw - 112) + int(direct)) // 4))
                                self.assertEqual(u.reg_read(index), expected, (enabled, hs, direct, value))

    def test_roles(self):
        # A newly registered product needs an explicit radio-role decision.
        lights = {d for d in DEVICE_IDS if load(d).DEVICE["kind"] == "flash"}
        triggers = set(DEVICE_IDS) - lights
        self.assertEqual(lights - _MANUAL, lights & _RECEIVERS)
        self.assertEqual(triggers, (triggers & _RECEIVERS) | (triggers & _SENDERS))
        self.assertFalse(triggers & _RECEIVERS & _SENDERS)
        self.assertFalse(_MANUAL & (_RECEIVERS | _SENDERS))
        self.assertEqual(_RECEIVERS | _SENDERS | _MANUAL, set(DEVICE_IDS))
        self.assertEqual(
            lights & _SENDERS,
            lights
            - _MANUAL
            - set(_STUDIO)
            - _POCKET
            - set(cm4_proii.PROII_NTTL_SPECS)
            - {"ad600", "luxmaster"},
        )

    def check_handoff(self, model, receive):
        # A standard transmitter may send B9 alone for the next shot.
        # It must get the same scale as before the first directed E5.
        for profile in (3, 2, 1, 7):
            receive(80, 0xC0, profile)
            before = receive(10, 0xB9, 73)
            receive(80, 0xE0, 0x21)
            last = receive(10, 0xE5, 149)
            for frame in ((11, 0xB9, 192), (11, 0xC0, 1), (80, 0xE5, 7)):
                self.assertEqual(receive(*frame), last, frame)
            receive(10, 0xE5, 150)
            self.assertEqual(receive(10, 0xB9, 73), before)
            if model in _COMPACT:
                # A compact board converts each frame to its native
                # slot immediately and has no shared profile byte.
                continue
            self.assertEqual(before, (73, profile))
            receive(10, 0xE5, 128)
            self.assertEqual(receive(80, 0xB9, 73), before)
            for explicit in (1, 3):
                receive(10, 0xE5, 155)
                receive(80, 0xC0, explicit)
                self.assertEqual(receive(10, 0xB9, 73), (73, explicit))

    def test_standard_group_receivers(self):
        """Feed standard X3 Pro metering frames to unmodified A9 handlers."""
        shots = []
        for model in verify_hss.PRO:
            source = verify_hss._original(model)
            image = load(model).apply(source, 0x5261)[0]
            for hs in (0, 1):
                tx = verify_hss._Transmitter(model, image, proto=0, ttl=1, mode=0)
                tx.feed(verify_hss._shoe(model, image, 0, hs, 1))
                # B4 starts a board-specific firing sequence. The full ISR
                # and timer checks live in verify_hss and AD200ProII.
                props = [f[1:] for f in tx.fifo if f[2] in (0xC0, 0xB3, 0xB9)]
                power, = [val for g, k, val in props if g == 10 and k == 0xB9]
                shots.append((model, hs, props, power))
        for model in sorted(_RECEIVERS):
            with self.subTest(receiver=model):
                source = verify_hss._original(model)
                handlers = (_avr(model, source, stock=True) if model in avr_direct.RX else
                            _thumb(model, source, source, stock=True))
                for receive in handlers:
                    for sender, hs, props, power in shots:
                        for prop in props:
                            result = receive(*prop)
                        self.assertEqual(result[0], power, (sender, hs))
                        self.assertEqual(receive(11, 0xB9, power ^ 255), result, (sender, hs))

    def test_cross_mount_energy(self):
        root = Path(__file__).resolve().parents[1]
        if not any((root / load(d).DEVICE["image"]).is_file() for d in _RECEIVERS):
            self.skipTest("no local radio firmware")
        frames = [
            (mode, verify_hss._ba(model, mode)[0])
            for model in verify_hss.MODELS
            for mode in (10, 26)
        ]
        for d in sorted(_RECEIVERS):
            with self.subTest(device=d):
                original = verify_hss._original(d)
                image = load(d).apply(original, 0x5261)[0]
                if d in legacy_direct.RECEIVERS:
                    rx = legacy_direct.RECEIVERS[d]
                    base = load(d).DEVICE["base"]
                    for addr in (rx.duplicate, rx.keep):
                        tail = legacy_direct._shared_tail(d, addr)
                        self.assertEqual(original[addr - base:addr - base + len(tail)], tail)
                handlers = _avr(d, image) if d in avr_direct.RX else _thumb(d, original, image)
                for receive in handlers:
                    self.check_handoff(d, receive)
                    for sync, props in frames:
                        hss = sync == 26
                        receive(80, 0xC0, 3)
                        self.assertEqual(receive(10, 0xB9, 0x77)[0], 0x77)
                        self.assertEqual(receive(80, 0xE5, 3)[0], 0x77)
                        eff = next(v for g, k, v in props if g == 10 and k == 0xE5)
                        for g, k, v in props:
                            if k == 0xB4:
                                continue
                            energy, profile = receive(g, k, v)
                        if d in _COMPACT:
                            self.assertEqual(energy, compact_direct._slot(d[-1], hss, eff))
                        else:
                            self.assertEqual((energy, profile), (eff, 1))
                        self.assertEqual(receive(11, 0xE5, 0xD3)[0], energy)


if __name__ == "__main__":
    unittest.main()
