"""Replay the iT32 Test3 and iT32R Test5 control paths on the two full images."""

from __future__ import annotations

import hashlib
import struct
import unittest
from functools import lru_cache
from pathlib import Path

from families import cm4_proii as cm
from families import it32_panel as panel
from families.it32_panel_code import MODULES, SOURCE_SHA256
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


@lru_cache(maxsize=2)
def pair(d):
    m = load(d)
    data = cm._resolve_original(m.DEVICE)
    if data is None:
        raise unittest.SkipTest(f"Local {d} image required")
    after = m.apply(data, 0x5261, options={})[0]
    before, checks = panel.restore(m.SPEC, after)
    if not checks or not all(ok for ok, _ in checks):
        raise AssertionError(checks)
    return before, after


class Board:
    def __init__(self, d, image):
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
    r = q.d == "it32r"
    u.mem_write(F + 0x8000, sector)
    u.mem_map(0x40030000, 0x10000)
    q.ops = []
    q.fail = False

    def program(a, b, c, d):
        if q.fail:
            return 1
        assert a == 2 and 0x800B000 <= b <= 0x800BFCF and not b % 4, (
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
        (0x19D04, program),
        (0x19BEC, erase),
        (0x19DC8, lambda *_: 0),
        (0x19CF0, lambda *_: 0),
    ]:
        q.stub(F + k + (0 if r else 0xB8), fn)
    u.reg_write(UC_ARM_REG_SP, get(u, B, 4))
    u.emu_start(get(u, F + 0xC2AC, 4) | 1, B + 0x262, count=4000000)
    assert u.reg_read(UC_ARM_REG_PC) == B + 0x262
    put(u, R + 0xBC, mount)
    q.call(F + (0x239C4 if r else 0x239B0), count=3000000)
    q.call(F + (0xA8BE0 if r else 0xA8332))
    if not r:
        q.call(F + 0x9415A)
    q.stub(F + (0xAA314 if r else 0x4E398), lambda *_: None)
    return q


def pref(q):
    return (
        get(q.u, 0x1000FC00) ^ 1
        if q.d == "it32r"
        else get(q.u, 0x1000FA4C) + 2 * get(q.u, 0x1000FA56)
    )


def sector(q):
    return bytes(q.u.mem_read(F + 0x8000, 0x4000))


def stage(q, mount=0, v=130):
    r = q.d == "it32r"
    u = q.u
    for addr, n in (
        (0x828, 3),
        (0xC9, mount),
        (0xBC, 1 + mount),
        (0xBE7 if r else 0xBE3, 1),
    ):
        put(u, R + addr, n)
    u.mem_write(R + 0xAFA + 2 * r, b"\x01" * 5)
    u.mem_write(0x1000FF20, bytes([70] * 5))
    u.mem_write(0x1000FFA0, bytes([1, 70]) * 12)
    u.mem_write(0x2001FD80, b"\x96\x4a")
    put(u, 0x1000FDA2, 100)
    put(u, 0x1000FF20 + mount, v)
    put(u, 0x1000FF21 + mount, 254)
    put(u, 0x1000FFA1, 125)
    put(u, 0x1000FFB7, 254)


def save(q, i=0, mask=3):
    return q.call(F + (0xA7F9C if q.d == "it32r" else 0x94004), i, mask)


def loadslot(q, i=0):
    return q.call(F + (0xA93BA if q.d == "it32r" else 0x94008), i)


def air(q):
    f = []
    for addr in [q.s.delay_us, q.s.cs_wait, q.s.post_fn]:
        q.stub(addr, lambda *_: 0)
    q.stub(q.s.strobe, lambda v, *_: f.append(v & 255) or 0)
    return f


def send_compensation(q, lin=1):
    u = q.u
    d = q.d
    r = d == "it32r"
    stage(q, 1)
    f = air(q)
    for x in (0x224E0, 0x224BC) if r else (0x22454, 0x22430):
        q.stub(F + x, lambda *_: 0)
    put(u, 0x1000FC00 if r else 0x1000FA56, lin * (1 + r))
    u.mem_write(R + 0xAFA + 2 * r, bytes(5))
    u.mem_write(R + 0xB26 + 2 * r, bytes(5))
    for k in [
        0x9D,
        0xA4,
        0xA5,
        0xAF9 + 2 * r,
        0xB70 + 2 * r,
        0xB86 + 2 * r,
        0xAB7 + 2 * r,
    ]:
        put(u, R + k, 0)
    for i in range(5):
        put(u, 0x1000FFC0 + i * 6, 0)
    put(u, 0x1000FF90, 0, 2)
    call = F + (0xA39D2 if r else 0x93DD0)
    for t in [200, 201, 235, 255, 330, 340]:
        put(u, R + 0x1104 - 4 * r, t, 4)
        if t == 201:
            put(u, R + 0xB27 + 2 * r, 238)
        q.call(call)
    return bytes(f)


class Renderer(Board):
    def __init__(self, d, image):
        super().__init__(d, image)
        self.shift = 120 if d == "it32" else 0
        self.temp = R + 0x18000
        self.out = R + 0x18800
        self.request = R + 0x18C00
        self.palette = R + 0x19000
        self.alpha = R + 0x19400
        self.user = R + 0x19500
        self.stub(F + 0x4B194 + self.shift, self.allocate)
        self.stub(F + 0x4B2A0 + self.shift, self.release)
        self.allocations = 0

    def allocate(self, n, *_):
        assert n == self.img.width
        self.allocations += 1
        return self.temp

    def release(self, addr, *_):
        assert addr == self.temp
        self.allocations -= 1

    def select(self, img):
        self.img = img
        u = self.u
        desc = F + img.descriptor
        put(u, self.request + 4, desc, 4)
        put(u, self.request + 20, get(u, desc, 4), 4)
        put(u, self.request + 36, self.user, 4)
        put(u, self.user + 12, self.palette, 4)
        put(u, self.user + 16, self.alpha, 4)
        # Distinct colours and alpha values identify every index.
        u.mem_write(
            self.palette, b"".join(struct.pack("<H", i * 253) for i in range(256))
        )
        u.mem_write(self.alpha, bytes(range(256)))

    def read(self, x, y, n):
        self.u.mem_write(self.out - 2, b"\x5a" * (3 * n + 4))
        self.u.mem_write(self.temp - 2, b"\xa5" * (self.img.width + 4))
        result = self.call(F + 0x48AA4 + self.shift, 0, self.request, x, y, n, self.out)
        assert result == 1 and self.allocations == 0
        assert (
            self.u.mem_read(self.out - 2, 2)
            == self.u.mem_read(self.out + 3 * n, 2)
            == b"\x5a" * 2
        )
        assert (
            self.u.mem_read(self.temp - 2, 2)
            == self.u.mem_read(self.temp + self.img.width, 2)
            == b"\xa5" * 2
        )
        return bytes(self.u.mem_read(self.out, 3 * n))


class Panel(unittest.TestCase):
    def test_source(self):
        src = ROOT / "devices/it32/controls"
        files = ("rows.c", "control.c", "power.c", "radio.c", "controls.h")
        self.assertEqual(
            SOURCE_SHA256,
            hashlib.sha256(b"".join((src / f).read_bytes() for f in files)).hexdigest(),
        )
        for d, (_, blocks) in MODULES.items():
            for addr, digest, code in blocks:
                self.assertEqual(digest, hashlib.sha256(code).hexdigest())
                self.assertTrue(
                    any(
                        img.start <= addr and addr + len(code) <= img.end
                        for img in panel.IMAGES[d]
                    )
                )

    def test_rows(self):
        for d, images in panel.IMAGES.items():
            before, after = pair(d)
            a, b = Renderer(d, before), Renderer(d, after)
            for img in images:
                a.select(img)
                b.select(img)
                w = img.width
                for y in range(img.height):
                    for x, n in ((0, w), (w - 1, 1), (3, w - 8), (y % w, 1)):
                        prior = a.read(x, y, n)
                        self.assertEqual(prior, b.read(x, y, n), (d, img, y, x, n))
                        offset = img.start - B + y * w + x
                        self.assertEqual(prior[2::3], before[offset : offset + n])

    def test_slider_extremes_and_next_frame(self):
        from verify_touch_power import _Slider

        for d in panel.IMAGES:
            for step in (0, 1):
                for high in (0, 1):
                    for low, od in ((0, 0), (0, 1), (1, 0), (1, 1)):
                        slider = _Slider(d, "T", high, step, pair(d)[1], False)
                        slider.set(R + 0x1FD80, 0x96 if low else 0x68)
                        slider.set(R + 0x1FD81, 0x4A if od else 0xB4)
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

    def test_cold_settings(self):
        for d in panel.IMAGES:
            r = d == "it32r"
            save = F + (0x1FEDC if r else 0x1FEBC)
            choice = MODULES[d][0]["it_choose"]
            for bits in range(4):
                for low, od in (
                    (False, False),
                    (False, True),
                    (True, False),
                    (True, True),
                ):
                    with self.subTest(model=d, bits=bits, low=low, od=od):
                        image = pair(d)[1]
                        q = cold(Board(d, image))
                        self.assertEqual(pref(q), 1)
                        expected = bytes([0x96 if low else 0x68, 0x4A if od else 0xB4])
                        q.call(choice, bits & 1)
                        self.assertEqual(pref(q), bits & 1)
                        q.call(choice, 2 + (bits >> 1))
                        self.assertEqual(pref(q), bits)
                        if low:
                            q.call(choice, 5)
                        if od:
                            q.call(choice, 6)
                        u = q.u
                        self.assertEqual(pref(q), bits)
                        self.assertEqual(u.mem_read(R + 0x1FD80, 2), expected)
                        adjacent = [
                            q.s.settings_addr + get(u, R + slot)
                            for slot in (0xD3, 0xDC)
                        ]
                        for i, addr in enumerate(adjacent):
                            put(u, addr, (bits >> i) & 1)
                        put(u, R + 0x820, 1)
                        q.call(save)
                        q = cold(Board(d, image), sector(q))
                        self.assertEqual(pref(q), bits)
                        self.assertEqual(q.u.mem_read(R + 0x1FD80, 2), expected)
                        self.assertEqual(
                            [get(q.u, a) for a in adjacent], [bits & 1, bits >> 1]
                        )
                        q.call(F + 0xD32C, count=4000000)
                        self.assertEqual(pref(q), 1)
                        self.assertEqual(q.u.mem_read(R + 0x1FD80, 2), b"\x68\xb4")
                        q = cold(Board(d, image), sector(q))
                        self.assertEqual(pref(q), 1)
                        self.assertEqual(q.u.mem_read(R + 0x1FD80, 2), b"\x68\xb4")

    def test_native_touch_and_dial(self):
        for d in panel.IMAGES:
            q = cold(Board(d, pair(d)[1]))
            u = q.u
            r = d == "it32r"
            focus = 0x1000FB04 if r else 0x1000FA4D
            point = R + 0x9000
            if not r:
                put(u, 0x1000FA44, R + 0x8800, 4)

            def sample(x, y, pressed, r=r, q=q, u=u, point=point):
                if r:
                    q.call(F + 0xA6DB4, x, y, int(pressed))
                else:
                    u.mem_write(point, struct.pack("<hh", x, y))
                    put(u, point + 14, int(pressed))
                    q.call(F + 0x962EE, point)

            for x in (160, 260):
                sample(x, 15, 1)
                sample(x + 17, 15, 1)
                sample(x, 15, 0)
            self.assertEqual(u.mem_read(R + 0x1FD80, 2), b"\x68\xb4")
            for x in (160, 260):
                sample(x, 15, 1)
                sample(x, 15, 0)
            self.assertEqual(u.mem_read(R + 0x1FD80, 2), b"\x96\x4a")
            self.assertEqual(pref(q), 1)
            for x, y, val in ((80, 78, 0), (205, 135, 2), (80, 135, 3), (205, 78, 1)):
                sample(x, y, 1)
                sample(x, y, 0)
                self.assertEqual(pref(q), val)
            # Execute the native dial wraparound path, including the
            # conditional increment/decrement before the new modulo.
            put(u, 0x40020010, 0xFFFFFFFF, 4)  # released, no button chord
            put(u, 0x40020810, 0xFFFFFFFF, 4)
            for i in range(7):
                for direction in (-1, 1):
                    put(u, focus, i)
                    if r:
                        q.call(F + 0xA80FC, direction, 0)
                    else:
                        put(u, R + 0x94, direction & 0xFFFFFFFF, 4)
                        q.call(F + 0x9647E, 0, point)
                    self.assertEqual(
                        get(u, focus), (i + direction) % 7, (d, i, direction)
                    )

    def test_ttl_header(self):
        for d in panel.IMAGES:
            q = cold(Board(d, pair(d)[1]))
            u = q.u
            r = d == "it32r"
            ctx, event, page = R + 0x8100, R + 0x8200, R + 0x8300
            put(u, ctx + 16, F + 0x301, 4)
            put(u, event, page, 4)
            put(u, event + 4, page, 4)
            put(u, event + 8, 22)
            put(u, event + 16, ctx, 4)
            if not r:
                put(u, 0x1000FA44, page, 4)
            labels = []

            def text(c, style, rect, s, u=u, labels=labels):
                value = bytes(u.mem_read(s, 64)).split(b"\0")[0].decode()
                labels.append((struct.unpack("<4h", u.mem_read(rect, 8)), value))

            q.stub(F + 0x300, lambda *_: None)
            q.stub(F + (0x43524 if r else 0x4359C), text)
            for i in (0, 5, 6):
                if i:
                    q.call(MODULES[d][0]["it_choose"], i)
                labels.clear()
                q.call(F + (0x980F0 if r else 0x9658E), ctx if r else event)
                self.assertEqual(
                    [v for _, v in labels[1:4]],
                    [
                        "TTL",
                        "LOW ON" if i else "LOW OFF",
                        "OD ON" if i == 6 else "OD OFF",
                    ],
                )
                self.assertEqual(len(labels), 10)
                for i in range(3):
                    (a, _), (b, _) = labels[i : i + 2]
                    self.assertLess(a[2], b[0])

    def test_adjust_and_display(self):
        for d in panel.IMAGES:
            r = d == "it32r"
            _, after = pair(d)
            q = cold(Board(d, after))
            u = q.u
            stage(q)
            index = R + 0xAEA + 2 * r

            def step(v, dim, unit=3, group=0, u=u, r=r, index=index):
                site = F + (
                    (0x1499A if r else 0x14A2E) if dim else (0x1D902 if r else 0x1D96E)
                )
                put(u, index, group)
                put(u, 0x1000FF20 + group, v)
                for i, val in enumerate([int(dim), v, unit, 0x1000FF20, index]):
                    u.reg_write(UC_ARM_REG_R0 + i, val)
                u.emu_start(site | 1, site + 8, count=5000)
                self.assertEqual(u.reg_read(UC_ARM_REG_PC), site + 8)
                return get(u, 0x1000FF20 + group)

            for low in (False, True):
                for od in (False, True):
                    put(u, R + 0x1FD80, 0x96 if low else 0x68)
                    put(u, R + 0x1FD81, 0x4A if od else 0xB4)
                    self.assertEqual(step(0, 0), 254 if od else 0)
                    self.assertEqual(step(254, 1), 0)
                    self.assertEqual(step(70, 1), 73 if low else 70)
                    self.assertEqual(step(130, 1), 130)
                    self.assertEqual(step(130, 0), 127 if low else 70)
                    self.assertEqual(step(0, 1, 1), 1)
                    self.assertEqual(step(127, 1, 10), 130 if low else 127)
                    self.assertEqual(step(255, 1), 255)
            # When the mount has a separate local M, its ID is zero.
            put(u, R + 0xC9, 1)
            self.assertEqual(step(100, 1, 1, 0), 100)
            self.assertEqual(step(100, 1, 1, 1), 101)
            labels = {}

            def paint(target, s, v, _, u=u, labels=labels):
                value = bytes(u.mem_read(s, 15)).split(b"\0")[0].decode()
                labels[target] = value % v if "%" in value else value

            q.stub(F + (0x4AB14 if r else 0x4AB8C), paint)
            q.stub(F + (0x4AB92 if r else 0x4AC0A), paint)
            pc = F + 0x20028 + 32 * r
            for v, denom, extra in (
                (101, 2048, 9),
                (110, 2048, 0),
                (117, 4096, 3),
                (130, 8192, 0),
                (254, 1, 0),
            ):
                put(u, 0x1000FF21, v)
                for i, num in enumerate((v, 0, 0, 0, 1, 2, 3, 4, 0x1000FF21)):
                    u.reg_write(UC_ARM_REG_R0 + i, num)
                u.emu_start(pc | 1, pc + 14, count=20)
                self.assertEqual(get(u, 0x1000FF21), v)
                u.reg_write(UC_ARM_REG_R0, v)
                u.emu_start((pc + 0x4C) | 1, F + 0x201AE + 32 * r, count=1200)
                self.assertEqual(u.reg_read(UC_ARM_REG_PC), F + 0x201AE + 32 * r)
                self.assertEqual(
                    labels,
                    {
                        1: str(denom),
                        2: "/",
                        3: f"+0.{extra}" if extra else "",
                        4: "1.1" if v == 254 else "1",
                    },
                )

    def test_manual_radio_and_receiver(self):
        for d in panel.IMAGES:
            q = cold(Board(d, pair(d)[1]))
            u = q.u
            r = d == "it32r"
            f = air(q)
            stage(q)
            for low in (False, True):
                for od in (False, True):
                    put(u, R + 0x1FD80, 0x96 if low else 0x68)
                    put(u, R + 0x1FD81, 0x4A if od else 0xB4)
                    for command, v in [
                        (188, v) for v in (0, 70, 80, 83, 100, 130, 131, 171, 254, 255)
                    ] + [(185, 211), (229, 136), (230, 27)]:
                        limited = command == 188 and not (
                            v <= 70 or (low and v <= 130) or (od and v == 254)
                        )
                        for fn in (
                            0x30B40 if r else 0x30B48,
                            0x30BB0 if r else 0x30BBC,
                        ):
                            f.clear()
                            u.mem_write(R + 0x863, bytes([169, 10, command, v]))
                            q.call(F + fn)
                            self.assertIn(
                                bytes(
                                    [
                                        127,
                                        169,
                                        10,
                                        command,
                                        255 if limited else v,
                                        53,
                                        59,
                                    ]
                                ),
                                bytes(f),
                            )
            # BC, not the global TTL key, owns the manual cell.
            stage(q)
            put(u, R + 0x828, 4)
            put(u, R + 0x82A, 10)
            put(u, R + 0xB3B + 2 * r, 1)
            for low in (0x68, 0x96):
                put(u, R + 0x1FD80, low)
                for i in range(256):
                    put(u, 0x1000FF21, 71)
                    q.call(F + 0x268FC + 4 * r, 11, 188, i)
                    self.assertEqual(get(u, 0x1000FF21), 71)
                    q.call(F + 0x268FC + 4 * r, 10, 188, i)
                    self.assertEqual(
                        get(u, 0x1000FF21),
                        min(100, i) if i <= 130 else 0 if i == 254 else 255,
                    )

    def test_saved_groups_and_transmitted_bytes(self):
        for d in panel.IMAGES:
            r = d == "it32r"
            for mount in (0, 1):
                image = pair(d)[1]
                q = cold(Board(d, image), mount=mount + 1)
                stage(q, mount)
                masks = (1, 3, 1, 3, 3, 1, 3, 1)
                for i, mask in enumerate(masks):
                    put(q.u, 0x1000FF20 + mount, 130 - i)
                    self.assertEqual(save(q, i, mask), 0, (d, mount, i))
                put(q.u, R + 0x820, 1)
                q.call(F + (0x1FEDC if r else 0x1FEBC))
                q = cold(Board(d, image), sector(q), mount + 1)
                u = q.u
                self.assertEqual(get(u, 0x1000FFA1), 125)
                self.assertEqual(get(u, 0x1000FFB7), 254)
                self.assertEqual(get(u, 0x1000FF20 + mount), 123)
                f = air(q)
                stage(q, mount, 45)
                for i in range(8):
                    f.clear()
                    self.assertEqual(loadslot(q, i), 0, (d, mount, i))
                    self.assertEqual(get(u, 0x1000FF20 + mount), 130 - i)
                    self.assertEqual(get(u, 0x1000FF21 + mount), 254)
                    self.assertEqual(get(u, 0x1000FFB7), 254)
                    for g, v in ((10, 130 - i), (11, 254), (14, 125), (9, 254)):
                        self.assertIn(bytes([127, 169, g, 188, v, 53, 59]), bytes(f))
                for addr in [R + 0x1FD80, R + 0x1FD81]:
                    stage(q, mount, 45)
                    put(u, addr, 0)
                    f.clear()
                    self.assertNotEqual(loadslot(q, 0), 0)
                    self.assertEqual(get(u, 0x1000FF20 + mount), 45)
                    self.assertFalse(f)

    def test_every_field_selection(self):
        for d in panel.IMAGES:
            q = cold(Board(d, pair(d)[1]))
            stage(q)
            f = air(q)
            for mask in range(1, 8):
                put(q.u, 0x1000FF20, 130)
                self.assertEqual(save(q, mask - 1, mask), 0)
                put(q.u, 0x1000FF20, 40)
                f.clear()
                self.assertEqual(loadslot(q, mask - 1), 0)
                self.assertEqual(get(q.u, 0x1000FF20), 130 if mask & 1 else 40)
                self.assertEqual(
                    bytes.fromhex("7fa90abc82353b") in bytes(f), bool(mask & 1)
                )

    def test_static_verification(self):
        for d in panel.IMAGES:
            m = load(d)
            before, after = pair(d)
            self.assertEqual(
                before[0xA0000 : m.SPEC.payload_size],
                after[0xA0000 : m.SPEC.payload_size],
            )
            self.assertTrue(all(ok for ok, _ in m.verify(after, 0x5261)))
            for addr, old, new, _ in panel._parts(d, before[: m.SPEC.payload_size]):
                changed = bytearray(after[: m.SPEC.payload_size])
                changed[addr - B + len(old) - 1] ^= 1
                container = cm.container.build(bytes(changed), m.SPEC.embedded_name)
                self.assertFalse(
                    all(ok for ok, _ in panel.restore(m.SPEC, container)[1])
                )

    def test_compensation_sender(self):
        for d in panel.IMAGES:
            for linear in (0, 1):
                q = cold(Board(d, pair(d)[1]))
                raw = send_compensation(q, linear)
                base = bytes.fromhex("7f a9 0a b1 00 35 3b")
                ext = bytes.fromhex("7f a9 0a e6 b2 35 3b") if linear else b""
                self.assertEqual(raw, (base + ext) * 2)

    def test_compensation_receiver(self):
        for d in panel.IMAGES:
            r = d == "it32r"
            q = cold(Board(d, pair(d)[1]))
            u = q.u
            for a, v in (
                (0xAF9, 0),
                (0x828, 4),
                (0xB2C, 8),
                (0x82A, 10),
                (0x843, 1),
                (0xA4, 4),
                (0xB87, 2),
            ):
                put(u, R + a + (2 * r if a >= 0xAF9 else 0), v)
            put(u, R + (0xBE7 if r else 0xBE3), 2)
            put(u, 0x1000FF48, 117)
            display = 0x2001FD90 if r else 0x1000FA28
            service = MODULES[d][0].get("it_service", F + 0x8D8EC)
            if not r:
                q.stub(F + 0x533E0, lambda *_: 0)
            handler = F + (0x26900 if r else 0x268FC)
            for auto in (False, True):
                put(u, 0x1000FC00 if r else 0x1000FA4C, int(auto) ^ r)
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
                    self.assertEqual(get(u, R + 0xB2C + 2 * r), 8)
                    self.assertEqual(get(u, 0x1000FF48), 117)
                    self.assertEqual(get(u, R + 0xB87 + 2 * r), 2)
            if r:
                # The native numeric label and slider read the same display byte.
                u.emu_start(F + 0x300EB, F + 0x3011E, count=25)
                self.assertEqual(u.reg_read(UC_ARM_REG_R0 + 5), display + 1)
                u.reg_write(UC_ARM_REG_R0 + 11, R + 0x8100)
                u.emu_start(F + 0x59477, F + 0x5947E, count=25)
                self.assertEqual(u.reg_read(UC_ARM_REG_R0), 238)
            for key in (R + 0x829, R + 0x82A, R + 0x82B, R + 0xB2C + 2 * r):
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
            put(u, 0x1000FC00 if r else 0x1000FA4C, int(r))
            q.call(service)
            self.assertEqual(get(u, display), 0)

    def test_r_standby_policy_unchanged(self):
        for image in pair("it32r"):
            q = cold(Board("it32r", image))
            u = q.u
            for addr, v in ((0x828, 3), (0xD5, 5), (0x1575, 1), (0xD4, 4), (0x1574, 0)):
                put(u, R + addr, v)
            put(u, 0x40020810, 0xFFFF, 4)
            elapsed = 0x1000F90C
            for selector, usb, want in [
                (1, 0, 1),
                (1, 0, 2),
                (1, 1, 0),
                (1, 0, 1),
                (1, 0, 2),
                (2, 0, 1),
                (0, 0, 0),
                (1, 0, 1),
            ]:
                put(u, 0x40021C10, 1 - usb, 4)
                put(u, R + 0x1575, selector)
                q.call(F + 0xA43B0)
                self.assertEqual(get(u, elapsed, 4), want)
            put(u, elapsed, 89999, 4)
            self.assertEqual(q.call(F + 0xA9A3C), 0)
            q.call(F + 0xA43B0)
            self.assertEqual(q.call(F + 0xA9A3C), 1)
            self.assertEqual(get(u, elapsed, 4), 0)


if __name__ == "__main__":
    unittest.main()
