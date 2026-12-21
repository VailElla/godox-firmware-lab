"""AD200 V2.6, both Pro V1.60 boards, and AD300 Pro V1.30 receive tests."""

from __future__ import annotations

import hashlib
import sys
import unittest
from functools import lru_cache
from itertools import product
from pathlib import Path
from unittest.mock import patch

import common
from families import strobe_segment as panel
from families import studio_direct
from unicorn.arm_const import UC_ARM_REG_R0 as R0
from unicorn.arm_const import UC_ARM_REG_R1 as R1
from unicorn.arm_const import UC_ARM_REG_SP as SP
from verify_panel_ui import R, _original, _Panel

from devices import load

KEY = 0x5261
# Render, decrement, increment, timer/refresh stubs, KEY, extended
# address, local slot, M slot 1 and OD for that slot.
TARGETS = {
    "ad200": (
        0x3FD0,
        0x45AC,
        0x8504,
        (0x38F0, 0xBA40, 0xB810),
        0x420,
        0x421,
        0x166,
        0x185,
        0x423,
    ),
    "ad200a": (
        0x4040,
        0x4530,
        0x8390,
        (0x3960, 0xBA38, 0xB6E0),
        0x34B,
        0x370,
        0x4A,
        0x69,
        0x361,
    ),
    "ad300": (
        0x3FB4,
        0x45E8,
        0x8388,
        (0x3920, 0xB5E0, 0xB37C),
        0x494,
        0x495,
        0x1A9,
        0x1CD,
        0x497,
    ),
    "ad200_v1": (
        0x3DD8,
        0x4290,
        0x7C60,
        (0x36A8, 0xB200, 0xAEA8),
        0x333,
        0x335,
        0x49,
        0x61,
        0x334,
    ),
}


@lru_cache(maxsize=64)
def build(did, mask):
    m = load(did)
    data = _original(did)
    out, _ = m.apply(data, KEY, options=panel.detect(did, mask))
    common.validate_patch_output(m.DEVICE, data, out)
    return out


class Bench(_Panel):
    def __init__(self, did, mask=None, legacy=False):
        self.m = m = load(did)
        self.d = did
        self.b = b = panel.BOARDS[did]
        if mask is None:
            mask = panel.pack(common.normalize_options(m.DEVICE, None))
        self.image = build(did, mask)
        data = m._PANEL.restore(self.image)[0] if legacy else self.image
        super().__init__(did, m._PANEL.split(data))
        (
            self.screen,
            self.dec,
            self.inc,
            stubs,
            self.key,
            self.slot,
            self.local,
            self.power,
            self.od,
        ) = TARGETS[did]
        self.receiver = b.receive - (12 if did == "ad300" else 6)
        self.index = R + b.index
        self.pref = R + b.state
        self.digits = []
        self.eeprom = {}
        self.writes = []
        for fn in stubs:
            self.hook(fn, self.skip)
        self.hook(b.value, self.log_digit)
        if b.eeprom:
            self.hook(b.eeprom, self.read)
            self.hook(b.eeprom + 12, self.write)
        self.set(R + self.local, 1)
        self.set(R + self.slot, 1)
        self.set(
            R + {"ad200": 0x165, "ad200a": 0x49, "ad200_v1": 0x7C, "ad300": 0x1E3}[did],
            1,
        )

    def byte(self, a):
        return self.uc.mem_read(a, 1)[0]

    def read(self, u, *_):
        u.reg_write(R0, self.eeprom.get(u.reg_read(R0), 255))
        self.skip(u)

    def write(self, u, *_):
        k = u.reg_read(R0)
        self.eeprom[k] = u.reg_read(R1)
        self.writes.append(k)
        self.skip(u)

    def log_digit(self, u, *_):
        self.digits.append((u.reg_read(R0), u.reg_read(R1)))

    def invoke(self, fn, *args, **kw):
        self.call(fn, *args, **kw)
        if self.uc.reg_read(SP) != self.stack:
            raise AssertionError(f"Unbalanced stack {fn:#x}")

    def dial(self, idx, edit=True, up=True):
        self.uc.mem_write(self.index - 2, bytes([1, edit, idx]))
        self.invoke(self.inc if up else self.dec)
        return self.byte(self.index), self.byte(self.pref)

    def render(self, idx, edit=0, blink=1):
        self.digits.clear()
        self.uc.mem_write(self.index - 1, bytes([edit, idx]))
        self.set(R + self.b.blink, blink)
        self.invoke(self.screen)
        return (
            self.digits[-2:]
            if self.d != "ad200_v1"
            else [x for x in self.digits if x[1] < 16]
        )

    def rf(self, g, k, v):
        self.invoke(self.receiver, g, k, v)
        return self.byte(R + self.b.energy), self.byte(R + self.b.profile)

    def ee(self, name):
        site = getattr(self.b, name)
        self.writes.clear()
        self.invoke(site, 0x20 if name == "reset" else 0x2A, 0, end=site + 4)
        return self.byte(self.pref)

    def record(self):
        fn, addr = (0x43E4, 0x464) if self.d == "ad200" else (0x4410, 0x440)
        self.invoke(fn, R + addr)
        return bytes(self.uc.mem_read(R + addr, 32))

    def load_record(self, data):
        if self.d == "ad200":
            self.uc.mem_write(R + 0x464, bytes(data))
            self.invoke(0xCCC8)
        else:
            self.uc.mem_write(R + 0x440, bytes(data))
            self.invoke(0xABA8, end=0xABAC)
        return self.byte(self.pref)


class Strobe(unittest.TestCase):
    def test_source(self):
        path = Path(__file__).resolve().parents[1] / "devices/ad200/controls/panel.S"
        self.assertEqual(
            hashlib.sha256(path.read_bytes()).hexdigest(), panel.asm.SOURCE_SHA256
        )
        self.assertEqual(hashlib.sha256(panel.asm.CODE).hexdigest(), panel.asm.SHA256)
        for d in TARGETS:
            for mask in range(16 if d == "ad300" else 192):
                self.assertEqual(panel.pack(panel.detect(d, mask)), mask)

    def test_offline_packages(self):
        from container import build as container

        with patch.object(
            sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]
        ):
            from flasher.firmware_probe import inspect_firmware
        for d in TARGETS:
            with self.subTest(d=d):
                b = Bench(d)
                m = b.m
                src = _original(d)
                original, mask = m._PANEL.restore(b.image)
                self.assertEqual(original, m._apply_base(src, KEY)[0])
                self.assertEqual(
                    mask, panel.pack(common.normalize_options(m.DEVICE, None))
                )
                self.assertTrue(all(ok for ok, _ in m.verify(b.image, KEY)))
                for i in (-1, -panel.SIZE + 2, 0x523):
                    damaged = bytearray(b.image)
                    damaged[i] ^= 1
                    self.assertFalse(all(ok for ok, _ in m.verify(bytes(damaged), KEY)))
                fn, outer = common.format_output_names(m.DEVICE, KEY)
                result = inspect_firmware(
                    container(b.image, fn) if outer else b.image, filename=outer or fn
                )
                self.assertTrue(result.valid, result.errors)
                self.assertEqual(
                    result.format_id, "G2_DFU" if d == "ad200_v1" else "G3_CONTAINER"
                )
                self.assertLessEqual(
                    panel.BASE + ((result.payload_size + 2047) & ~2047), m._PANEL.end
                )
                if d in ("ad200", "ad300"):
                    self.assertEqual(
                        m.apply(src, KEY, full=False)[0],
                        m._apply_base(src, KEY, full=False)[0],
                    )

    def test_render_and_navigation(self):
        for d, mask in product(TARGETS, (0, None)):
            with self.subTest(d=d, mask=mask):
                b = Bench(d, mask)
                old = Bench(d, mask, True)
                ix = b.b.last
                for i in range(ix):
                    self.assertEqual(b.render(i), old.render(i))
                self.assertEqual(b.dial(ix, False), (0, 0))
                self.assertEqual(b.dial(0, False, False), (ix, 0))
                saved = bytes(b.uc.mem_read(R + b.b.settings, 12))
                col = 7 if d == "ad200_v1" else 3
                for value, chars in enumerate(((10, 19), (5, 21))):
                    digits = [(chars[0], col), (chars[1], col + 2)]
                    self.assertEqual(b.render(ix), digits)
                    self.assertEqual(b.render(ix, 1, 0), [])
                    self.assertEqual(b.render(ix, 1, 1), digits)
                    self.assertEqual(b.dial(ix, True, value == 0), (ix, 1 - value))
                self.assertEqual(bytes(b.uc.mem_read(R + b.b.settings, 12)), saved)

    def test_eeprom(self):
        for d in ("ad200a", "ad200_v1"):
            with self.subTest(d=d):
                b = Bench(d)
                b.eeprom = {0x26: 39, 0x27: 2, 0x2C: 13, 0x2A: 1}
                self.assertEqual(b.ee("load"), 0)
                b.dial(b.b.last)
                b.ee("save")
                self.assertEqual(b.writes, [40, 41])
                self.assertEqual(
                    b.eeprom, {0x26: 39, 0x27: 2, 0x2C: 13, 0x2A: 1, 40: 166, 41: 89}
                )
                b.ee("save")
                self.assertFalse(b.writes)
                good = b.eeprom.copy()
                for i in range(16):
                    b.eeprom = good.copy()
                    b.eeprom[40 + i // 8] ^= 1 << (i % 8)
                    self.assertEqual(b.ee("load"), 0)
                b.eeprom = good
                self.assertEqual(b.ee("load"), 1)
                self.assertEqual(b.ee("reset"), 0)
                self.assertEqual(b.ee("load"), 0)
                self.assertEqual(b.eeprom[0x27], 2)

    def test_flash(self):
        for d in ("ad200", "ad300"):
            b = Bench(d)
            old = Bench(d, legacy=True)
            offset = 15 if d == "ad200" else 1
            for key, slot in product(range(3), range(1, 17)):
                for bench in (old, b):
                    bench.uc.mem_write(
                        R + b.b.settings, bytes([1, 0, 1, 0, 0, 0, 37, 1, key, slot])
                    )
                    if d == "ad300":
                        bench.uc.mem_write(R + 0x195, bytes((7, 1, 45)))
                        bench.set(R + 0x1A1, 17)
                legacy = old.record()
                self.assertEqual(b.record(), legacy)
                self.assertEqual(b.load_record(legacy), 0)
                b.dial(b.b.last)
                data = b.record()
                self.assertEqual(
                    [i for i in range(32) if legacy[i] != data[i]], [offset]
                )
                self.assertEqual(b.load_record(data), 1)
                old.load_record(data)
                for board in (old, b):
                    self.assertEqual(
                        bytes(board.uc.mem_read(R + b.key - 2, 4)),
                        bytes([37, 1, key, slot]),
                    )
                    if d == "ad300":
                        self.assertEqual(
                            bytes(board.uc.mem_read(R + 0x195, 3)), bytes((7, 1, 45))
                        )
                        self.assertEqual(board.byte(R + 0x1A1) & 31, 17)
                for bit in range(0 if d == "ad200" else 5, 8):
                    wrong = bytearray(data)
                    wrong[offset] ^= 1 << bit
                    self.assertEqual(b.load_record(wrong), 0)
                b.load_record(data)
                b.invoke(b.b.reset, 0, R + b.b.settings, 1, 1, end=b.b.reset + 4)
                self.assertEqual(b.byte(b.pref), 0)

    def test_handoff_and_group_match(self):
        for d in TARGETS:
            b = Bench(d)
            for i in range(16):
                g = (10 + i) & 15
                b.set(R + b.slot, i + 1)
                b.rf(80, 192, 3)
                self.assertEqual(b.rf(g, 185, 42), (42, 3))
                self.assertEqual(b.rf(80, 229, 31), (42, 3))
                self.assertEqual(b.rf((g + 1) & 15, 229, 88), (42, 3))
                self.assertEqual(b.rf(g, 229, 89), (89, 1))
                self.assertEqual(b.rf(g, 229, 108), (108, 1))
                b.dial(b.b.last)
                self.assertEqual(b.rf(g, 229, 95), (42, 3))
                for k in range(224, 231):
                    self.assertEqual(b.rf(80, k, 55), (42, 3))
                self.assertEqual(bytes(b.uc.mem_read(R + b.b.telemetry, 4)), bytes(4))
                b.dial(b.b.last)
                self.assertEqual(b.rf(g, 229, 119), (119, 1))
                self.assertEqual(b.rf(80, 192, 1), (119, 1))
                self.assertEqual(b.rf(g, 185, 93), (93, 1))

    def test_modeling_light_independent(self):
        b = Bench("ad300")
        for pref in (0, 1):
            b.set(b.pref, pref)
            b.uc.mem_write(R + 0x195, bytes([7, 1, 55]))
            b.rf(11, 216, 45)
            self.assertEqual(bytes(b.uc.mem_read(R + 0x195, 3)), bytes([7, 1, 55]))
            if hasattr(studio_direct, "_AD300_CCT"):
                b.rf(10, 216, 45)
                self.assertEqual(bytes(b.uc.mem_read(R + 0x195, 3)), bytes([7, 1, 45]))

    def test_remote_limits(self):
        for d in TARGETS:
            for mask in (0, 15) if d == "ad300" else (0, 16, 4, 76, 108):
                b = Bench(d, mask)
                cap = panel.floor(d, mask)
                for pref in (0, 1):
                    b.set(b.pref, pref)
                    for v in range(256):
                        b.rf(10, 188, v)
                        val = min(v, cap) if v <= 130 else 0 if v == 254 else 255
                        if d == "ad200_v1" and val != 255:
                            val = ((3 * val + 1) // 10) * 8 // 3
                        self.assertEqual(b.byte(R + b.power), val, (d, mask, v))
                        self.assertEqual(
                            b.byte(R + b.od),
                            int(v == 254 and bool(mask & 8)),
                            (d, mask, v),
                        )


if __name__ == "__main__":
    unittest.main()
