"""Replay the WZ-specific settings, TTL and power paths in the V1.18 image."""

from __future__ import annotations

import hashlib
import struct
import unittest
from functools import lru_cache
from pathlib import Path

from families import cm4_proii as cm
from families import it32_wz_panel as panel
from families.it32_wz_code import CODE, ENTRIES, SHA256, SOURCE_SHA256
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

from devices import load

ROOT = Path(__file__).resolve().parents[1]
B = cm.BASE
R = 0x20000000
F = 0x08000000


def put(u, addr, n, size=1):
    u.mem_write(addr, n.to_bytes(size, "little"))


def get(u, addr, size=1):
    return int.from_bytes(u.mem_read(addr, size), "little")


@lru_cache(maxsize=16)
def pair(**opts):
    d = "it32_wz"
    m = load(d)
    data = cm._resolve_original(m.DEVICE)
    if data is None:
        raise unittest.SkipTest(f"Local {d} image required")
    after = m.apply(data, 0x5261, options=opts)[0]
    before, checks = panel.restore(m.SPEC, m.DEVICE, after, opts)
    if not checks or not all(ok for ok, _ in checks):
        raise AssertionError(checks)
    return before, after


class Board:
    def __init__(self, image=None):
        d = "it32_wz"
        if image is None:
            image = pair()[1]
        self.d = d
        self.s = load(d).SPEC
        self.u, self.end, self.sp = cm._make_uc(image[: self.s.payload_size])
        self.u.mem_map(0x10000000, 0x10000)
        self.u.mem_map(0x40000000, 0x30000)

    def call(self, pc, *args, count=1_000_000):
        u = self.u
        u.reg_write(UC_ARM_REG_SP, self.sp)
        u.reg_write(UC_ARM_REG_LR, self.end | 1)
        for i, v in enumerate(args):
            if i < 4:
                u.reg_write(UC_ARM_REG_R0 + i, v & 0xFFFFFFFF)
            else:
                put(u, self.sp + 4 * (i - 4), v & 0xFFFFFFFF, 4)
        u.emu_start(pc | 1, self.end, count=count)
        if (
            u.reg_read(UC_ARM_REG_PC) != self.end
            or u.reg_read(UC_ARM_REG_SP) != self.sp
        ):
            raise AssertionError((hex(pc), hex(u.reg_read(UC_ARM_REG_PC))))
        return u.reg_read(UC_ARM_REG_R0)

    def stub(self, pc, handler):
        def call(cpu, addr, size, ctx):
            result = handler(*(cpu.reg_read(UC_ARM_REG_R0 + i) for i in range(4)))
            if result is not None:
                cpu.reg_write(UC_ARM_REG_R0, result)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

        return self.u.hook_add(UC_HOOK_CODE, call, begin=pc, end=pc)


def cold(q, sector=b"\xff" * 0x4000, mount=1):
    u = q.u
    u.mem_write(F + 0x8000, sector)
    u.mem_map(0x40030000, 0x10000)
    q.ops = []
    q.fail = False

    def program(a, b, c, d):
        if q.fail:
            return 1
        assert a == 2 and 0x800B800 <= b <= 0x800BFCF and not b % 4, (
            hex(a),
            hex(b),
            hex(c),
        )
        assert get(u, b, 4) & c == c
        put(u, b, c, 4)
        q.ops.append(b)
        return 0

    def erase(a, b, c, d):
        assert get(u, a, 4) == 0 and get(u, a + 8, 4) == 2
        u.mem_write(F + 0x8000, b"\xff" * 0x4000)
        q.ops.append(0)
        return 0

    for k, fn in [
        (0x19DA8, program),
        (0x19C90, erase),
        (0x19E6C, lambda *_: 0),
        (0x19D94, lambda *_: 0),
    ]:
        q.stub(F + k, fn)
    u.reg_write(UC_ARM_REG_SP, get(u, B, 4))
    u.emu_start(get(u, F + 0xC2AC, 4) | 1, B + 0x262, count=4000000)
    assert u.reg_read(UC_ARM_REG_PC) == B + 0x262
    put(u, R + 0xBC, mount)
    q.call(F + 0x23A38, count=3000000)
    return q


def sector(q):
    return bytes(q.u.mem_read(F + 0x8000, 0x4000))


def air(q):
    f = []
    for addr in [q.s.delay_us, q.s.cs_wait, q.s.post_fn]:
        q.stub(addr, lambda *_: 0)
    q.stub(q.s.strobe, lambda v, *_: f.append(v & 255) or 0)
    return f


def tx(q, mount=1):
    u = q.u
    for a, v in [
        (0x828, 3),
        (0xBC, 1 + mount),
        (0xBD, 3),
        (0xC9, mount),
        (0xCF, 4 - mount),
        (0xBE4, 1),
        (0xAF9, 0),
    ]:
        put(u, R + a, v)
    u.mem_write(R + 0xAFA, bytes(4))
    u.mem_write(R + 0xB26, bytes(4))
    put(u, panel.STATE, 6)
    for addr in (0x224DC, 0x224B8):
        q.stub(F + addr, lambda *_: 0)
    return air(q)


class WZ(unittest.TestCase):
    def test_sources(self):
        src = ROOT / "devices/it32_wz/controls"
        digest = hashlib.sha256(
            b"".join(
                (src / f).read_bytes()
                for f in ("controls.c", "screen.h", "power.h", "echo.h")
            )
        ).hexdigest()
        self.assertEqual(digest, SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(CODE).hexdigest(), SHA256)
        self.assertLessEqual(panel.START + len(CODE), panel.END)

    def test_reversible_profiles(self):
        dev = load("it32_wz")
        for low in (False, True):
            for od in (False, True):
                for linear in (False, True):
                    options = {
                        "unlock_1024": low,
                        "overdrive_11": od,
                        "native_ttl": linear,
                    }
                    before, after = pair(**options)
                    self.assertEqual(
                        before[0xA0000 : dev.SPEC.payload_size],
                        after[0xA0000 : dev.SPEC.payload_size],
                    )
                    self.assertTrue(
                        all(ok for ok, _ in dev.verify(after, 0x5261, options=options))
                    )
                    for address in [
                        panel.PROFILE + 24,
                        panel.PROFILE + 28,
                        panel.PROFILE + 32,
                        panel.START,
                        0x0802005C,
                        0x08023BD6,
                        0x0802699E,
                    ]:
                        damaged = bytearray(after[: dev.SPEC.payload_size])
                        damaged[address - B] ^= 1
                        image = panel.container.build(
                            bytes(damaged), dev.SPEC.embedded_name
                        )
                        self.assertFalse(
                            all(
                                ok
                                for ok, _ in dev.verify(image, 0x5261, options=options)
                            )
                        )

    def test_profile_corruption_without_options(self):
        m = load("it32_wz")
        for i in range(13):
            damaged = bytearray(pair()[1][: m.SPEC.payload_size])
            damaged[panel.PROFILE - B + 4 * i] ^= 1 if 6 <= i < 9 else 2
            image = panel.container.build(bytes(damaged), m.SPEC.embedded_name)
            self.assertFalse(all(ok for ok, _ in m.verify(image, 0x5261)), i)

    def test_settings(self):
        addr = panel.STATE
        for tx_option in (6, 10):
            for rx_option in (6, 10):
                for low in (0x60, 0x90):
                    for od in (0xB0, 0x40):
                        q = Board()
                        u = q.u
                        u.mem_write(addr, b"\xff" * 128)
                        cold(q)
                        self.assertEqual(
                            u.mem_read(addr, 128), b"\x6a\xba" + bytes(126)
                        )
                        expected = bytes([low + tx_option, od + rx_option])
                        u.mem_write(addr, expected)
                        put(u, R + 0x820, 1)
                        q.call(F + 0x1FEF0)
                        self.assertEqual(
                            q.ops[-1],
                            F + (0xB84C if expected == bytes([0x6A, 0xBA]) else 0xB89C),
                        )
                        b = Board()
                        b.u.mem_write(addr, b"X" * 128)
                        cold(b, sector(q))
                        self.assertFalse(b.ops)
                        self.assertEqual(b.u.mem_read(addr, 128), expected + bytes(126))
                        b.call(F + 0x15130)
                        self.assertEqual(b.u.mem_read(addr, 2), b"\x6a\xba")

    def test_power_after_reset_and_hold(self):
        for low, od in ((0, 0), (1, 0), (0, 1), (1, 1)):
            q = cold(Board())
            tx(q, 0)
            u = q.u
            u.mem_write(
                panel.STATE, bytes([0x96 if low else 0x6A, 0x4A if od else 0xBA])
            )
            u.mem_write(R + 0xAFA, b"\1" * 4)
            values = bytes([130, 254, 111, 70])
            u.mem_write(R + 0xB05, values)
            put(u, R + 0x820, 1)
            q.call(F + 0x1FEF0)
            b = cold(Board(), sector(q))
            self.assertEqual(b.u.mem_read(R + 0xB05, 4), values)
            self.assertEqual(
                b.u.mem_read(R + 0xAFA, 4), bytes([2 - low, 2 - od, 2 - low, 1])
            )
            self.assertEqual(
                get(b.u, panel.STATE + 2), 0 if low and od else (2 if low else 1)
            )
        q = cold(Board())
        tx(q, 1)
        q.u.mem_write(R + 0xAFA, b"\1" * 4)
        q.u.mem_write(R + 0xB05, b"\x46\x82\xfe\x46")
        q.call(ENTRIES["wz_guard"])
        self.assertEqual(q.u.mem_read(R + 0xAFA, 4), b"\1\2\2\1")
        self.assertEqual(q.u.mem_read(R + 0xB05, 4), b"\x46\x82\xfe\x46")

    def test_settings_tile(self):
        from verify_it32_ui import _Settings

        class Menu(_Settings):
            def call(self, a, *args, **kw):
                if a == F + 0x5D560:
                    self.uc.mem_write(R + 0xB2E, bytes([14]))
                return super().call(a, *args, **kw)

        for language in [0, 1]:
            ui = Menu(pair()[1], load("it32_wz").SPEC, language)
            ui.lv(F + 0x5005C, ui.screen)

            def touch(x, y, ui=ui):
                for pressed, ms in (
                    (0, 20),
                    (1, 40),
                    (1, 40),
                    (0, 40),
                    (0, 80),
                    (0, 180),
                    (0, 180),
                ):
                    ui.sample = struct.pack("<hh10xBB", x, y, pressed, 0)
                    ui.lv(F + 0x53410, ms)
                    ui.lv(F + 0x49588, ui.timer)
                    ui.lv(F + 0x34A08, ui.animation)
                    ui.lv(F + 0x5005C, ui.screen)

            touch(160, 75)
            self.assertTrue(ui.word(panel.STATE + 8))
            u = ui.uc
            u.mem_map(0x40020000, 0x1000)
            u.mem_write(R + 0x18000, struct.pack("<I", R + 0x18030))
            u.mem_write(R + 0x18030, struct.pack("<II", 4, F + 0x3B835))
            for direction, press, focus in [
                (1, 0, 2),
                (-1, 0, 1),
                (1, 0, 2),
                (1, 0, 3),
                (0, 1, 3),
                (0, 0, 3),
            ]:
                u.mem_write(R + 0x94, struct.pack("<i", direction))
                u.mem_write(0x40020810, struct.pack("<I", 0 if press else 4096))
                ui.call(ENTRIES["wz_input"], R + 0x18000, R + 0x18050)
                self.assertEqual(get(u, panel.STATE + 3), focus)
                self.assertEqual(get(u, R + 0x18050 + 12, 3), 0)
            self.assertEqual(get(u, panel.STATE), 6)
            touch(230, 76)
            before = ui.frame()
            for x, y in ((230, 140), (85, 76), (165, 18), (270, 18)):
                touch(x, y)
            self.assertNotEqual(ui.frame(), before)
            self.assertEqual(ui.uc.mem_read(panel.STATE, 2), b"\x96\x46")
            for x, y in ((230, 76), (85, 140), (165, 18), (270, 18)):
                touch(x, y)
            self.assertEqual(ui.uc.mem_read(panel.STATE, 2), b"\x6a\xba")
            touch(32, 16)
            self.assertEqual(ui.word(panel.STATE + 8), 0)

    def test_standard_and_linear(self):
        for built in (False, True):
            for direct in (False, True):
                for auto in (False, True):
                    q = cold(Board(pair(native_ttl=built)[1]))
                    frames = tx(q)
                    u = q.u
                    put(u, panel.STATE, 6 if direct else 10)
                    put(u, panel.STATE + 1, 10 if auto else 6)
                    q.call(ENTRIES["wz_emit"], 1, 185, 42)
                    normal = bytes.fromhex("7fa90ab92a353b")
                    expanded = (
                        bytes.fromhex("7fa950e010353b")
                        + normal
                        + bytes.fromhex("7fa90ae500353b")
                    )
                    self.assertEqual(
                        bytes(frames), expanded if built and direct else normal
                    )
                    put(u, R + 0x828, 4)
                    put(u, R + 0x82A, 10)
                    put(u, R + 0xB87, 3)
                    for key, value in ((224, 16), (185, 42), (229, 18)):
                        q.call(F + 0x26990, 10, key, value)
                    self.assertEqual(get(u, R + 0xB87), 1 if built and auto else 3)
                    if built and auto:
                        q.call(F + 0x26990, 10, 185, 42)
                        self.assertEqual(get(u, R + 0xB87), 3)

    def test_slider_extremes_and_next_frame(self):
        from verify_touch_power import _Slider

        d = "it32_wz"
        for step in (0, 1):
            for high in (0, 1):
                for low, od in ((0, 0), (0, 1), (1, 0), (1, 1)):
                    slider = _Slider(d, "T", high, step, pair()[1], False)
                    slider.set(R + 0x1FD00, 0x96 if low else 0x68)
                    slider.set(R + 0x1FD01, 0x4A if od else 0xB4)
                    limit = 130 if low else 70
                    values = [
                        v
                        for v in reversed(range(limit + 1))
                        if not step or v % 10 in (0, 3, 7)
                    ]
                    if od:
                        values.append(254)
                    slider.set(slider.pow, 40)
                    end = len(values) - 1
                    width = limit + 1 + od
                    slider.refresh()
                    for i in (end, 0, *range(end + 1), *range(end, -1, -1)):
                        target = values[i]
                        mark = width if target == 254 else limit + 1 - target
                        self.assertEqual(
                            slider.event(i),
                            (target, mark, i),
                            (d, step, low, od, i),
                        )
                        self.assertEqual(slider.event(i, 8), (target, mark, i))
                        self.assertEqual(
                            slider.refresh(),
                            (end, width, mark, i),
                            (d, step, low, od, i),
                        )
                        self.assertEqual(get(slider.u, slider.pow), target)

    def test_compensation_receiver(self):
        q = cold(Board())
        u = q.u
        for a, v in (
            (0xAF9, 0),
            (0x828, 4),
            (0xB2C, 8),
            (0x82A, 10),
            (0x843, 1),
            (0xA4, 4),
            (0xB87, 2),
            (0xBE4, 2),
        ):
            put(u, R + a, v)
        display = panel.STATE + 40
        service = ENTRIES["wz_service"]
        handler = F + 0x26990
        for auto in (False, True):
            put(u, panel.STATE + 1, 10 if auto else 6)
            for group, value in ((11, 178), (10, 159), (10, 179), (80, 162)):
                q.call(handler, group, 230, value)
                q.call(service)
                self.assertEqual(get(u, display), 0)
            for v in range(19):
                q.call(handler, 10, 230, 160 + v)
                q.call(service)
                self.assertEqual(get(u, display), int(auto))
                if auto:
                    self.assertEqual(get(u, display + 1), (18 - 2 * v) & 255)
                self.assertEqual(get(u, R + 0xB2C), 8)
                self.assertEqual(get(u, R + 0xB87), 2)
        # The native numeric label and slider read the same display byte.
        u.emu_start(F + 0x3034F, F + 0x30382, count=25)
        self.assertEqual(u.reg_read(UC_ARM_REG_R0 + 5), display + 1)
        u.reg_write(UC_ARM_REG_R0 + 11, R + 0x8100)
        u.emu_start(F + 0x596E7, F + 0x596EE, count=25)
        self.assertEqual(u.reg_read(UC_ARM_REG_R0), 238)
        for key in (R + 0x829, R + 0x82A, R + 0x82B, R + 0xB2C):
            q.call(handler, 10, 230, 160)
            q.call(service)
            self.assertEqual(get(u, display), 1)
            old = get(u, key)
            put(u, key, old + 1)
            q.call(service)
            self.assertEqual(get(u, display), 0)
            put(u, key, old)
        q.call(handler, 10, 230, 160)
        q.call(service)
        put(u, panel.STATE + 1, 6)
        q.call(service)
        self.assertEqual(get(u, display), 0)

    def test_queued_compensation(self):
        for linear in (False, True):
            for mount in (0, 1):
                q = cold(Board())
                u = q.u
                frames = tx(q, mount)
                put(u, panel.STATE, 6 if linear else 10)
                for t in [200, 201, 230, 235, 255, 330, 340]:
                    put(u, R + 0x1110, t, 4)
                    if t == 201:
                        put(u, R + 0xB26 + mount, 238)
                    put(u, R + 0xB70, int(t == 230))
                    q.call(ENTRIES["wz_service"])
                    if t <= 230:
                        self.assertEqual(frames, [])
                expected = bytes.fromhex("7fa90ab100353b7fa90ae6b2353b")
                self.assertEqual(bytes(frames), expected * 2 if linear else b"")
                frames.clear()
                put(u, R + 0xB26 + mount, 2)
                q.call(ENTRIES["wz_service"])
                put(u, R + 0x1110, 430, 4)
                put(u, R + 0x829, 13)
                q.call(ENTRIES["wz_service"])
                self.assertEqual(frames, [])

    def test_wire(self):
        q = cold(Board())
        u = q.u
        frames = tx(q)
        put(u, R + 0x1FF40, 1)
        for low, od in ((0, 0), (1, 0), (0, 1), (1, 1)):
            u.mem_write(
                panel.STATE, bytes([0x96 if low else 0x6A, 0x4A if od else 0xBA])
            )
            for command, v in [
                (188, x) for x in (0, 10, 70, 71, 80, 100, 130, 131, 200, 254, 255)
            ] + [(185, 254), (229, 214), (230, 150)]:
                want = (
                    v
                    if command != 188
                    or v <= 70
                    or (low and v <= 130)
                    or (od and v == 254)
                    else 255
                )
                for pc in (0x22E44, 0x22E84):
                    frames.clear()
                    q.call(F + pc, 1, command, v)
                    self.assertIn(
                        bytes([127, 169, 10, command, want, 53, 59]), bytes(frames)
                    )

    def test_all_receiver_values(self):
        for low in (False, True):
            for od in (False, True):
                q = cold(Board(pair(unlock_1024=low, overdrive_11=od)[1]))
                u = q.u
                for k, v in ((0x828, 4), (0x82A, 10), (0xB3B, 1), (0xB05, 17)):
                    put(u, R + k, v)
                for hss in (0, 1):
                    put(u, R + 0xAF9, 1 + 16 * hss)
                    for i in range(256):
                        for a in (panel.STATE, panel.STATE + 1):
                            put(u, a, i)
                        q.call(F + 0x26990, 10, 188, i)
                        want = (
                            min(i, 100 if low else 70)
                            if i <= 130
                            else 0
                            if i == 254
                            else 255
                        )
                        self.assertEqual(get(u, R + 0xB06), want, (low, od, hss, i))
                        self.assertEqual(get(u, R + 0xB05), 17)
                        if od:
                            self.assertEqual(
                                get(u, R + 0x1FF40), int(i == 254 and not hss)
                            )
                    q.call(F + 0x26990, 11, 188, 5)
                    self.assertEqual(get(u, R + 0xB06), 255)

    def test_dial_and_labels(self):
        q = cold(Board())
        tx(q, 1)
        u = q.u

        def step(v, dim, unit=3, i=1):
            pc = F + (0x14A3A if dim else 0x1D964)
            put(u, R + 0xAEA, i)
            put(u, R + 0xB05 + i, v)
            for j, val in enumerate([dim, v, unit, R + 0xB05, R + 0xAEA]):
                u.reg_write(UC_ARM_REG_R0 + j, val)
            u.emu_start(pc | 1, pc + 8, count=900)
            self.assertEqual(u.reg_read(UC_ARM_REG_PC), pc + 8)
            return get(u, R + 0xB05 + i)

        for low, od in ((0, 0), (1, 0), (0, 1), (1, 1)):
            u.mem_write(
                panel.STATE, bytes([0x96 if low else 0x6A, 0x4A if od else 0xBA])
            )
            self.assertEqual(step(0, 0), 254 if od else 0)
            self.assertEqual(step(254, 1), 0)
            self.assertEqual(step(70, 1), 73 if low else 70)
            self.assertEqual(step(130, 0), 127 if low else 70)
            self.assertEqual(step(129, 1, 1), 130 if low else 129)
            self.assertEqual(step(255, 1), 255)
        self.assertEqual(step(100, 1, 1, 0), 100)
        labels = {}

        def paint(target, s, v, _):
            text = bytes(u.mem_read(s, 15)).split(b"\0")[0].decode()
            labels[target] = text % v if "%" in text else text

        for a in (0x4AD50, 0x4ADCE):
            q.stub(F + a, paint)
        for v, denom, ev in [
            (0, 1, 0),
            (70, 128, 0),
            (101, 2048, 9),
            (117, 4096, 3),
            (130, 8192, 0),
            (254, 1, 0),
        ]:
            put(u, R + 0xB06, v)
            for i, n in enumerate((v, 0, 0, 0, 1, 2, 3, 4, R + 0xB06)):
                u.reg_write(UC_ARM_REG_R0 + i, n)
            u.emu_start(F + 0x2005D, F + 0x2006A, count=100)
            self.assertEqual(get(u, R + 0xB06), v)
            u.emu_start(F + 0x200A9, F + 0x201E2, count=1000)
            self.assertEqual(u.reg_read(UC_ARM_REG_PC), F + 0x201E2)
            self.assertEqual(
                labels,
                {
                    1: str(denom),
                    2: "/",
                    3: f"+0.{ev}" if ev else "",
                    4: "1.1" if v == 254 else "1",
                },
            )


if __name__ == "__main__":
    unittest.main()
