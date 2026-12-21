"""Check every master and replay X3, V100 and iT32 shooting menus with local ROMs.

The speedlight, X1T and compact button/menu checks live next to their
builders and also run with selftest --test-options. See verify_shoot_trigger
for the X2T, XPro and XPro II shutter matrix.
"""

from __future__ import annotations

import itertools
import struct
import unittest
from pathlib import Path
from types import SimpleNamespace

import verify_hss as h
import x3_brand_ttl as brand
import x3c_canon_ttl as canon
from families import (
    shoot_avr,
    shoot_compact,
    shoot_speedlite,
    shoot_touch,
    shoot_v100,
    shoot_x3,
)
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_SP,
)
from verify_direct_ev import _SENDERS
from verify_shoot_trigger import _PHASES

from devices import load

F = 0x08000000
R = 0x20000000
# Pro model setting dispatcher, field 16. Smaller X3: LVGL selection
# handler, selected-button getter and SPI main-frame lengths.
_PRO_SET = {
    "x3pro": 0x80AD8,
    "x3pros": 0x7E4B0,
    "x3pron": 0x7E670,
    "x3prof": 0x7E390,
    "x3proo": 0x7E3F4,
}
_LV_SET = {
    "x3s": (0x1A0B0, 0x2EC7A, 22),
    "x3c": (0x1A1C8, 0x2ED92, 25),
    "x3n": (0x1A0B0, 0x2EC7A, 20),
    "x3f": (0x1A0B0, 0x2EC7A, 22),
    "x3o": (0x1A06C, 0x2EC36, 20),
    "x3l": (0x1A104, 0x2ECDA, 21),
}
_X1T = {"x1t" + s for s in "csnfo"}
_V100 = {"v100" + s for s in "csnfo"}


class Menus(unittest.TestCase):
    def test_all_masters_switchable(self):
        # Keep the inventory explicit. A new transmitter must either have
        # its own switch or be called out here and in the exception table.
        families = [
            set(shoot_avr._C) | set(shoot_avr._REFRESH),
            set(shoot_compact._PREP),
            set(shoot_speedlite._C) | set(shoot_speedlite._NORMAL),
            set(shoot_touch._LAYOUTS),
            {"v860iin_g3"},
            set(shoot_v100.SITES),
            {"it32", "it32r"},
            _X1T,
            set(_PHASES),
            set(shoot_x3.SITES),
        ]
        self.assertEqual(set(shoot_v100.SITES), _V100)
        self.assertEqual(set(shoot_x3.SITES), set(_PRO_SET) | set(_LV_SET))
        self.assertEqual(sum(map(len, families)), len(_SENDERS))
        self.assertEqual(set().union(*families), _SENDERS)


class _Radio:
    def __init__(self, d, image, direct):
        self.d = d
        self.direct = direct
        self.image = image
        self.tx = None
        self.queue = []
        m = load(d)
        self.s = s = m.UI_SPEC if d in ("x3c", "x3s") else m.SPEC
        if d in h.PRO:
            self.tx = h._Transmitter(d, image, direct, ttl=1)
            self.u = self.tx.u
            # Groups in this fixture extend down to 1/1024.
            h._put(self.u, self.tx.native.g_sys_cfg + 1, 100)
            self.tx.allow_low()
            return
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(F, 0x100000)
        u.mem_map(R, 0x60000)
        u.mem_map(0x40000000, 0x100000)
        self.raw = []
        self.prepared = 0
        u.mem_write(s.base, image)
        self.call(s.reset_settings, 0)
        if d == "x3c":
            self.rx = F + 0x12D8C
            cam, protocol = 1, canon.CTTL_PROTO_RAM
            stubs = {
                canon.MAIN_DELAY_US_FN,
                F + 0x381D6,
                F + 0x38400,
                F + 0x38128,
                F + 0x382C8,
                F + 0x38224,
                F + 0x38216,
                F + 0x380C4,
                F + 0x35C78,
                F + 0x138DC,
                F + 0x13688,
            }
        else:
            profile = brand.X3_BRAND_SPECS[d]
            mc = profile["main"]
            self.rx = mc["spi_rx_fn"]
            cam, protocol = profile["brand_id_ram_val"], mc["proto_ram"]
            stubs = {mc["spi_send_byte"], *mc["spi_skip_stubs"]}
        h._put(u, protocol, direct)
        h._put(u, R + 0x33, cam)
        getter = F + _LV_SET[d][1]

        def stub(cpu, pc, sz, context):
            if pc in (s.low_send_short, s.low_send_prop):
                n = 2 if pc == s.low_send_short else 4
                p = bytes(cpu.mem_read(s.tx_buf_ram, n))
                self.raw.append(p)
                if n == 4 and p[0] == 0xA9:
                    self.queue.append(tuple(p[1:]))
            elif pc == s.cc2500_write_txfifo:
                src, n, _ = h._args(cpu)
                self.raw.append(bytes(cpu.mem_read(src, n)))
            elif pc == s.cc2500_tx_prep:
                self.prepared += 1
            if pc == getter:
                cpu.reg_write(UC_ARM_REG_R0, self.selected)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

        for pc in {
            getter,
            s.low_send_prop,
            s.low_send_short,
            s.cc2500_write_txfifo,
            s.cc2500_tx_prep,
            s.cc2500_rx_restore,
            s.write_reg,
            s.write_cmd,
            s.delay,
            *stubs,
        }:
            if pc != shoot_x3.SITES[d][0] + F:
                u.hook_add(UC_HOOK_CODE, stub, begin=pc, end=pc)

    def call(self, entry, r0):
        u = self.u
        sentinel = R + 0x38000
        u.reg_write(UC_ARM_REG_SP, R + 0x3F000)
        u.reg_write(UC_ARM_REG_LR, sentinel | 1)
        u.reg_write(UC_ARM_REG_R0, r0)
        u.emu_start(entry | 1, sentinel, count=250000)
        if u.reg_read(UC_ARM_REG_PC) != sentinel or u.reg_read(UC_ARM_REG_SP) != R + 0x3F000:
            raise AssertionError(f"{self.d}: unbalanced return {entry:#x}")

    def choose(self, value):
        obj = R + 0x21000
        if self.tx:
            self.u.reg_write(UC_ARM_REG_R1, 16)
            self.u.reg_write(UC_ARM_REG_R2, value)
            self.tx.call(F + _PRO_SET[self.d], obj)
        else:
            self.selected = value
            h._put(self.u, obj + 8, 4)
            self.call(F + _LV_SET[self.d][0], obj)
        return h._byte(self.u, shoot_x3._config(self.s)[1])

    def feed(self, frame):
        if self.tx:
            self.tx.fifo.clear()
            self.tx.feed(frame)
            return [tuple(packet[1:4]) for packet in self.tx.fifo if packet[0] == 0xA9]
        self.queue.clear()
        self.raw.clear()
        for value in frame:
            self.call(self.rx, value)
        return list(self.queue)

    def photo(self, hss):
        if self.tx:
            return h._shoe(self.d, self.image, self.direct, int(hss), 1)
        if self.direct:
            frame = bytearray(_LV_SET[self.d][2])
            frame[0] = 0xBA
            frame[13 if self.d == "x3c" else 1] = 26 if hss else 10
        else:
            frame = bytearray([0xB6, hss, 0, 0x33, 0x33, 0x33, 0x33, 0x33, 0])
        if self.d == "x3n":
            frame[2] = hss
        frame[-1] = (sum(frame) + 1) & 255
        return bytes(frame)

    def groups(self):
        base = shoot_x3._config(self.s)[3]
        want = []
        if not self.tx:
            # Explicit low-power choice for the 1/512..1/1024 test entries.
            h._put(self.u, self.s.save_shadow_ram + 0x37, 0xB4)
            h._put(self.u, self.s.min_power_ram, 100)
        for i in range(16):
            flags = 0x80 if i in (2, 6) else 0xC0
            if i == 7:
                flags = 0  # hidden
            self.u.mem_write(
                base + i * (10 if self.tx else 6), bytes([int(i == 0), 85 + i, 30, flags])
            )
            if i not in (0, 7) and (self.tx or i in (1, 2, 3, 4, 5, 8, 9)):
                want.append(((i + 10) % 16, 255 if flags == 0x80 else 85 + i))
        return sorted(want)


# GPIO, clock and bus helpers on the six smaller shoe MCUs. Execute
# the firmware from the original function entry, not just its new BA tail.
_GATE = {
    "x3s": (0x26C8, 0x2D3C, 0x50D8, 0x2C88),
    "x3c": (0x26EE, 0x26AC, 0x2FCA, 0x2F0C),
    "x3n": (0x24AC, 0x2B9C, 0x2C9A),
    "x3f": (0x2424, 0x2AC4, 0x5C92, 0x29FC),
    "x3o": (0x242C, 0x2AF4, 0x4E86, 0x2A40),
    "x3l": (0x24E8, 0x2C10, 0x2B5C),
}


def _shoe(d, image, spec, direct, hs, ttl):
    sync = 10 + hs * 16
    groups = [1 - ttl, 6, 6, 6, 6]
    if d == "x3c":
        s = {
            "b6_fn": F + 0x4BC0,
            "mode_ram": canon.HS_MODE_RAM,
            "spi1": canon.HS_SPI_TX_FN,
            "dly1": canon.HS_DELAY_FN,
            "raw_base": canon.HS_RAW_BASE_RAM,
            "offs": canon.HS_RAW_OFFSETS,
        }
        values = [0, 16 * hs + 1 - ttl, *groups, *([0] * 5), sync, *([0x90] * 5), *([0x98] * 5)]
    else:
        s = brand.X3_BRAND_SPECS[d]["hs"]
        values = {
            "x3s": [sync, *groups, *([0] * 5), 0x16, 0, 0, 0, 0, hs, 1, 0, 0x33],
            "x3n": [sync, hs, 0x1E, 0, *groups, *([0] * 5), 0x90, 0, 0, 0],
            "x3f": [sync, 1, 0, 0, 0, *groups, *([0] * 5), 0x30, 0, 0, 0, 0],
            "x3o": [sync, 0x26, sync, *groups, *([0] * 5), 0x30, 0, 0, 0, 0],
            "x3l": [sync, 5, 0x40, 5, *groups, *([0] * 5), 0xC0, 0, 0, 0, 0],
        }[d]
    ram = {s["raw_base"] + x: v for x, v in zip(s["offs"], values, strict=True)}
    if d == "x3c":
        ram[R + 0x16F] = 9
    sub = SimpleNamespace(
        hs_flash_base=brand.HS_MCU_BASE,
        b6_noop_stubs=tuple(F + p for p in _GATE[d]),
        spi1_va=s["spi1"],
        dly1_va=s["dly1"],
        mode_ram=s["mode_ram"],
        b6_fn_va=s["b6_fn"],
    )
    ok, tx = h.native._emu_hs_dual_cave_b6_full(
        image[brand.HS_MAIN_VA_BASE - spec.base :], sub, direct, ram
    )
    assert ok and tx[-1] == 0xFF, (ok, tx)
    return tx[:-1]


class X3(unittest.TestCase):
    def test_small_shoe_to_ad200(self):
        lamp = "ad200proii_mask"
        light = load(lamp).apply(h._original(lamp), 0x5261)[0]
        for d in _LV_SET:
            with self.subTest(model=d):
                image = load(d).apply(h._original(d), 0x5261)[0]
                brand_id = 1 if d == "x3c" else brand.X3_BRAND_SPECS[d]["brand_id_ram_val"]
                for direct, ttl, hs, mode, all_shoot in itertools.product(
                    range(2), range(2), range(2), range(3), range(2)
                ):
                    with self.subTest(
                        direct=direct, ttl=ttl, hss=hs, mode=mode, all_shoot=all_shoot
                    ):
                        a = _Radio(d, image, direct)
                        u = a.u
                        s = a.s
                        base = shoot_x3._config(s)[3]
                        self.assertEqual(a.choose(all_shoot), all_shoot)
                        for i in range(5):
                            u.mem_write(
                                base + 6 * i, bytes([ttl if i == 0 else 0, 64 + i, 30, 0xC0])
                            )
                        # Channel 7 is 1-based on these senders, 0-based on the receiver.
                        for adr, val in (
                            (s.channel_ram, 7),
                            (s.id_ram, 5),
                            (s.key_on_flag_ram, int(mode != 0)),
                            (s.persisted_ar_ram, int(mode == 2)),
                        ):
                            h._put(u, adr, val)
                        frame = _shoe(d, image, s, direct, hs, ttl)
                        self.assertEqual(frame[0], 0xBA if direct else 0xB6)
                        a.feed(frame)
                        fast = not direct and hs and frame[2] == 1 and not mode
                        self.assertEqual(a.raw[-1] == b"\xd5", bool(fast))
                        before = len(a.raw) - int(fast)
                        a.prepared = 0
                        a.call(s.hotshoe_fire, 0)
                        shots = a.raw[before:]
                        self.assertTrue(shots)
                        if fast:
                            self.assertEqual(a.prepared, 1)
                        if mode == 2:
                            self.assertTrue(all(len(p) == 12 for p in a.raw))
                        else:
                            self.assertTrue(
                                all(p == (b"\xd5" if fast else b"\xd5\x19") for p in shots)
                            )
                        rx = h._Receiver(light, ttl, mode, brand_id)
                        for packet in a.raw[: before : 2 if mode == 1 else 1]:
                            self.assertIsNone(rx.feed(packet))
                        if direct and hs:
                            self.assertNotEqual(rx.length, 1)
                        if fast:
                            self.assertEqual(rx.length, 1)
                        self.assertEqual(rx.feed(shots[0][: rx.length]), "HSS" if hs else "REG")
                        self.assertEqual(len(rx.calls), 1)
                        self.assertEqual(h._byte(rx.u, h.ad.RAM_ATK_ALARM), 0)
                        if all_shoot and not ttl:
                            self.assertEqual(h._byte(rx.u, h.ad.RAM_M_POWER), 64)

    def test_pro_repeated_shots(self):
        """Alternate sync modes without resetting either end of the radio."""
        lamp = "ad200proii_mask"
        light = load(lamp).apply(h._original(lamp), 0x5261)[0]
        for d, (brand_id, _) in h.PRO.items():
            with self.subTest(model=d):
                image = load(d).apply(h._original(d), 0x5261, {"group_controls": True})[0]
                for direct, ttl, mode, all_shoot in itertools.product(
                    range(2), range(2), range(3), range(2)
                ):
                    with self.subTest(direct=direct, ttl=ttl, mode=mode, all_shoot=all_shoot):
                        tx = h._Transmitter(d, image, direct, ttl, mode)
                        rx = h._Receiver(light, ttl, mode, brand_id)
                        tx.u.reg_write(UC_ARM_REG_R1, 16)
                        tx.u.reg_write(UC_ARM_REG_R2, all_shoot)
                        tx.call(F + _PRO_SET[d], R + 0x21000)
                        for i in range(5):
                            tx.u.mem_write(
                                tx.native.g_groups + i * 10,
                                bytes([ttl if i == 0 else 0, 66 + i, 30, 0xC0]),
                            )
                        for n, hs in enumerate((0, 1, 1, 0, 1, 0), 1):
                            tx.fifo.clear()
                            tx.feed(h._shoe(d, image, direct, hs, ttl))
                            before = len(tx.fifo)
                            tx.fire()
                            # Count one reception per KEY pair. The radio
                            # receives only the currently armed packet size.
                            for packet in tx.fifo[: before : 2 if mode == 1 else 1]:
                                self.assertIsNone(rx.feed(packet))
                            shot = tx.fifo[before][: rx.length]
                            self.assertEqual(rx.feed(shot), "HSS" if hs else "REG")
                            self.assertEqual(len(rx.calls), n)
                            self.assertEqual(rx.length, 12 if mode == 2 else 4)
                            self.assertEqual(h._byte(rx.u, 0x20000042), 0)
                            self.assertEqual(h._byte(rx.u, h.ad.RAM_ATK_ALARM), 0)
                            if all_shoot and not ttl:
                                self.assertEqual(h._byte(rx.u, h.ad.RAM_M_POWER), 66)

    def test_camera_shoot(self):
        root = Path(__file__).resolve().parents[1]
        if not any((root / load(d).DEVICE["image"]).is_file() for d in h.MODELS):
            self.skipTest("no local X3 images")
        for d in h.MODELS:
            with self.subTest(model=d):
                image = load(d).apply(h._original(d), 0x5261)[0]
                for direct in (0, 1):
                    with self.subTest(direct=direct):
                        self._check(_Radio(d, image, direct))

    def _check(self, radio):
        def levels(packets):
            return sorted((g, v) for g, k, v in packets if k == 0xBC and g != 10)

        clock = shoot_x3._clock(radio.d)

        def tick(v):
            radio.u.mem_write(clock, struct.pack("<I", v))

        expect = radio.groups()
        for hss in (0, 1):
            shutter = radio.photo(hss)
            for mode in (0, 1, 0, 1):
                self.assertEqual(radio.choose(mode), mode)
                for _ in range(2):
                    packets = radio.feed(shutter)
                    self.assertIn((80, 0xB3, hss), packets)
                    self.assertIn((80, 0xB4, 2), packets)
                    self.assertIn(
                        10, [g for g, k, v in packets if k == (0xE5 if radio.direct else 0xB9)]
                    )
                    self.assertEqual(levels(packets), expect if mode else [])
            # A B8 early request or N B3 may have sent the snapshot.
            early = bytes([0xB3, 0, 0xB4] if radio.d in ("x3n", "x3pron") else [0xB8, 0, 0xB9])
            tick(0xFFFFFFF0)
            self.assertEqual(levels(radio.feed(early)), expect)
            tick(20)
            self.assertEqual(levels(radio.feed(shutter)), [])
            self.assertEqual(levels(radio.feed(shutter)), expect)
            radio.feed(early)
            tick(300)  # canceled shutter, no stale suppression
            self.assertEqual(levels(radio.feed(shutter)), expect)
            radio.feed(early)
            self.assertEqual(radio.choose(0), 0)
            self.assertEqual(levels(radio.feed(shutter)), [])
            self.assertEqual(radio.choose(1), 1)
            self.assertEqual(levels(radio.feed(shutter)), expect)


class _Touch:
    """Run a real menu click and capture A9 after the group mapper.

    Intercept only display, persistence, delay, the 4-byte RF writer and
    the output side of the D5 short-frame dispatcher.
    """

    def __init__(self, d, image, mount):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(F, 0x200000)
        u.mem_map(R, 0xC0000)
        u.mem_map(0x10000000, 0x10000)
        u.mem_write(load(d).DEVICE["base"], image)
        self.frames = []
        self.titles = []
        self.event = R + 0x12000
        tile = self.event + 0x400
        self.word(self.event + 4, tile)
        h._put(u, self.event + 8, 4)
        self.word(self.event + 12, tile + 0x100)
        if d in _V100:
            spec = load(d).SPEC
            g = spec.ext_sl
            adj = 0x44 if d == "v100c" else 0
            self.test = F + 0xBFB58 - adj
            self.click = F + 0xBFD52 - adj
            stubs = {F + 0xBF61E - adj, F + 0xBF874 - adj, spec.delay_us, self.test + 0xA2}
            text = (
                F
                + {
                    "v100s": 0x39590,
                    "v100c": 0x39444,
                    "v100n": 0x38C70,
                    "v100o": 0x38A24,
                    "v100f": 0x39520,
                }[d]
            )
            send = g.rf_tx_send_va
            packet = g.rf_rx_grp_ram + (0x31 if adj else 0x2D)
            h._put(u, g.rf_rx_grp_ram - 2, 3)
            self.word(0x1000FF80, 0x56463032)
            self.modes = g.mode_byte_ram + 1 + g.grp_cur_base
            u.mem_write(self.modes, bytes([0, 1, 2, 1, 1]))
            u.mem_write(g.m_arr_ram + g.grp_cur_base, bytes(range(85, 90)))
            u.mem_write(0x1000FF88, bytes([1] * 11))
            u.mem_write(0x1000FF98, bytes(range(90, 101)))
        else:
            std = d == "it32"
            self.click = F + 0xA08DC
            self.b6 = F + (0x2991C if std else 0x298D4)
            stubs = {
                F + 0xA05E4,
                F + 0x9FCA4,
                F + 0x94018,
                F + (0x253B4 if std else 0x253B8),
                F + (0x36C28 if std else 0x36BE0),
            }
            text = F + (0x4AC72 if std else 0x4AB14)
            send = F + (0x22DEA if std else 0x22EAE)
            packet = R + 0x863
            first = int(mount != 1)
            h._put(u, R + 0xBC, mount)
            h._put(u, R + 0xC9, first)
            h._put(u, R + (0xBE3 if std else 0xBE7), 1)
            h._put(u, R + 0x828, 3)
            h._put(u, R + (0xDB4 if std else 0xDB0), 1)
            self.word(0x1000FF88, tile)
            u.mem_write(R + (0xAFA if std else 0xAFC) + first, bytes([0, 1, 2, 1]))
            u.mem_write(0x1000FF20 + first, bytes(range(85, 89)))
            u.mem_write(0x1000FFA0, b"".join(bytes([1, v]) for v in range(89, 101)))

        def stub(cpu, pc, size, ctx):
            if pc == send:
                frame = bytes(cpu.mem_read(packet, 4))
                self.frames.append(tuple(frame[1:]))
                if frame[2:] == b"\xb4\x02":
                    cpu.emu_stop()
                    return
            if pc == text:
                addr = cpu.reg_read(UC_ARM_REG_R1)
                self.titles.append(bytes(cpu.mem_read(addr, 24)).split(b"\0")[0])
            cpu.reg_write(UC_ARM_REG_R0, 0)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

        self.send = send
        for addr in stubs | {send, text}:
            u.hook_add(UC_HOOK_CODE, stub, begin=addr, end=addr)

    def word(self, addr, value):
        self.u.mem_write(addr, struct.pack("<I", value))

    def run(self, site, arg=0, stop=None, fire=False):
        end = R + 0x1C000
        u = self.u
        u.reg_write(UC_ARM_REG_LR, end | 1)
        u.reg_write(UC_ARM_REG_SP, end - 0x100)
        u.reg_write(UC_ARM_REG_R0, arg)
        self.frames.clear()
        u.emu_start(site | 1, stop or end, count=25000)
        pc = u.reg_read(UC_ARM_REG_PC)
        if pc != (self.send if fire else (stop or end)):
            raise AssertionError(f"unexpected stop at {pc:#x} from {site:#x}")
        return self.frames.copy()

    def shutter(self, d, mount):
        g = load(d).SPEC.ext_sl
        role = g.rf_rx_grp_ram - 2
        frame, shoe, mirror = R + 0x2600, R + 0x2800, R + 0x3100
        u = self.u
        u.mem_write(mirror, b"\xc0" * 100)
        u.mem_write(frame, bytes([0xB6, 1, 1, 48, 48, 48, 48, 48, 0]))
        u.mem_write(shoe + 9, bytes([mount, mount]))
        for i in range(5):
            for origin in (0x126F + 9, 0x122F + 9, 0x126B + 3):
                h._put(u, R + origin + 6 * i, 0xC0)
        regs = {
            "v100s": {4: R + 0x565, 8: frame, 9: shoe, 10: role, 11: mirror},
            "v100c": {8: shoe, 9: frame, 10: g.mode_byte_ram + 1, 11: role},
            "v100n": {6: shoe, 7: frame, 9: frame, 10: role},
            "v100o": {6: shoe, 7: g.mode_byte_ram, 8: role, 9: frame, 11: frame},
            "v100f": {5: frame, 6: shoe, 7: g.mode_byte_ram, 8: role, 10: frame},
        }[d]
        for i, addr in regs.items():
            u.reg_write(UC_ARM_REG_R0 + i, addr)
        return self.run(shoot_v100.SITES[d].arm, fire=True)


class TouchMenus(unittest.TestCase):
    def snapshot(self, frames, active, ttl=True, *, low=True):
        want = []
        if active:
            for i in range(16):
                group = (i + 10) % 16
                metered = ttl and i == 0
                want.append((group, 0xB1, int(not metered)))
                if not metered:
                    want.append((group, 0xBC, 255 if i == 2 or not low else 85 + i))
        self.assertCountEqual([p for p in frames if p[1] in (0xB1, 0xBC)], want)

    def test_it32(self):
        for d in ("it32", "it32r"):
            with self.subTest(model=d):
                image = load(d).apply(h._original(d), 0x5261)[0]
                for mount in (1, 2, 3, 4, 5, 7):
                    with self.subTest(mount=mount):
                        a = _Touch(d, image, mount)
                        for active in (True, False):
                            a.run(a.click, a.event)
                            self.assertEqual(
                                a.titles[-1], b"All-Shoot ON" if active else b"All-Shoot OFF"
                            )
                            for _ in range(2):
                                self.snapshot(a.run(a.b6, stop=a.b6 + 4), active)

    def test_v100(self):
        for d, mount in zip(("v100c", "v100n", "v100s", "v100o", "v100f"), range(1, 6)):
            for scroll in (False, True):
                with self.subTest(model=d, scroll=scroll):
                    opts = {"tx_gr_scroll": scroll}
                    image = load(d).apply(h._original(d), 0x5261, opts)[0]
                    a = _Touch(d, image, mount)
                    sites = shoot_v100.SITES[d]
                    for active in (True, False):
                        a.run(a.click, a.event)
                        self.assertEqual(a.titles[-1], b"ON" if active else b"OFF")
                        h._put(a.u, a.modes, 0)
                        if scroll:
                            # Values 85..100 in this fixture exceed the native 1/256.
                            # An unconfigured controller must suspend those rows.
                            h._put(a.u, 0x1000FD18 + 154, 0)
                            self.snapshot(a.run(a.test), active, low=False)
                            h._put(a.u, 0x1000FD18 + 154, 1)
                        self.snapshot(a.run(a.test), active)
                        if active and sites.force:
                            h._put(a.u, sites.zoom, 28)
                            self.assertEqual(
                                a.run(sites.force, stop=sites.force + 4), [(0x50, 0xB2, 28)]
                            )
                        for trigger in (0x09, 0x19):
                            frames = a.shutter(d, mount)
                            self.snapshot(frames, active)
                            self.assertEqual(frames[-1], (0x50, 0xB4, 2))
                            self.assertIn(10, [g for g, k, v in frames if k in (0xB9, 0xE5)])
                            self.snapshot(a.run(a.test + 2, trigger), False)
                            h._put(a.u, a.modes, 1)
                            self.snapshot(a.run(a.test + 2, trigger), active, ttl=False)
                            h._put(a.u, a.modes, 0)


if __name__ == "__main__":
    unittest.main()
