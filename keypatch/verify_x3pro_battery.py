"""Run all five Device Info views, including native sample conversion and LCD drawing."""

from __future__ import annotations

import hashlib
import sys
import unittest
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

from families import x3pro_battery as battery
from families.x3pro_battery_code import SOURCE_SHA256
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
)

from devices import load

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "devices/x3pros/group_controls"))
from board import BOARDS, Board

F, R = 0x08000000, 0x20000000
# Native Device Info screen constructor, presenter, HAL delay and sample site.
VIEWS = {
    "x3pro": (0x8AE38, 0x8AD80, 0x2B5AC, 0x2B378),
    "x3pros": (0x886B4, 0x885FC, 0x2B648, 0x2B406),
    "x3pron": (0x889C4, 0x8890C, 0x2B57C, 0x2B33A),
    "x3prof": (0x8855C, 0x884A4, 0x2B624, 0x2B3E2),
    "x3proo": (0x88614, 0x8855C, 0x2B5CC, 0x2B38A),
}
ROW = (18, 201, 222, 54)
GAUGE = R + 0x88
ROW_TOP = 201 * 480 * 2
ROW_END = 255 * 480 * 2


@lru_cache(maxsize=10)
def build(d, on):
    device = load(d)
    path = ROOT / device.SPEC.image
    if not path.is_file():
        raise unittest.SkipTest("local X3 Pro images required")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != device.DEVICE["sha256"]:
        raise AssertionError("wrong input image")
    return device.apply(data, 0x5261, options={"devinfo_batt": on})[0]


def info(d, en=1, on=True):
    view, presenter, delay, _ = VIEWS[d]
    with patch.dict(
        BOARDS,
        {d: BOARDS[d]._replace(view_ctor=F + view, presenter_ctor=F + presenter)},
    ):
        q = Board(build(d, on), device=d, english=en)
    q.cpu.mem_write(F + delay, bytes.fromhex("7047"))

    def read(cpu, pc, n, ctx):
        # Two consistent register reads are required. The firmware fetches
        # a third on mismatch. The real code converts the resulting value.
        assert cpu.reg_read(UC_ARM_REG_R0) == 4
        assert cpu.reg_read(UC_ARM_REG_R2) == 2
        v = q.samples.pop(0)
        if v is not None:
            cpu.mem_write(cpu.reg_read(UC_ARM_REG_R1), v.to_bytes(2, "big"))
        cpu.reg_write(UC_ARM_REG_R0, int(v is None))
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    q.cpu.hook_add(UC_HOOK_CODE, read, begin=F + 0x2114C, end=F + 0x2114C)
    q.damage()
    return q


def sample(q, *values):
    q.samples = list(values)
    loc = F + VIEWS[q.spec.device_id][3]
    status = q.call(loc, GAUGE, end=loc + 4)
    assert not q.samples
    return status


def row_damage(q):
    # The native bottom button also repaints during its entrance animation.
    return [(x, y, w, h) for x, y, w, h in q.damage() if y < 255 and y + h > 201]


def row(q):
    return q.pixels()[ROW_TOP:ROW_END]


class Battery(unittest.TestCase):
    def test_sources(self):
        src = ROOT / "devices/x3pros/battery/battery.c"
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(battery.CODE).hexdigest(), battery.SHA256)
        self.assertLessEqual(battery.START + len(battery.CODE), battery.END)

    def test_switch_and_restore(self):
        for d in VIEWS:
            with self.subTest(device=d):
                spec = load(d).SPEC
                on, off = build(d, True), build(d, False)
                self.assertNotEqual(on, off)
                self.assertEqual(battery.restore(spec, on, None)[0], off)
                self.assertEqual(battery.install(spec, off, []), on)
                self.assertFalse(
                    all(ok for ok, _ in battery.restore(spec, on, False)[1])
                )
                self.assertFalse(
                    all(ok for ok, _ in battery.restore(spec, off, True)[1])
                )
                for va, _, _, _ in battery._parts(spec):
                    broken = bytearray(on)
                    broken[va - spec.base] ^= 1
                    self.assertFalse(
                        all(
                            ok
                            for ok, _ in battery.restore(spec, bytes(broken), None)[1]
                        )
                    )
                self.assertEqual(
                    on[0x081EC000 - spec.base :], off[0x081EC000 - spec.base :]
                )

    def test_native_read_and_error_paths(self):
        for d in VIEWS:
            with self.subTest(device=d):
                a, b = info(d), info(d, on=False)
                self.assertEqual(a.read(GAUGE, 4), 100)
                # No fresh result yet. The initial value must not appear as 100%.
                a.tick()
                self.assertEqual(a.read(battery.STATE + 11), 255)
                for samples in [
                    (0, 0),
                    (1, 1),
                    (1234, 1234),
                    (12288, 12288),
                    (15000, 15400, 16000),
                    (24576, 24576),
                    (65535, 65535),
                    (None,),
                    (12, None),
                    (12, 13, None),
                ]:
                    status = sample(a, *samples)
                    self.assertEqual(status, sample(b, *samples))
                    self.assertEqual(a.read(GAUGE, 4), b.read(GAUGE, 4))
                    self.assertEqual(a.read(battery.STATE + 10), int(not status))
                    a.tick()
                    self.assertEqual(
                        a.read(battery.STATE + 11), 255 if status else b.read(GAUGE, 4)
                    )

    def test_language_redraw_and_clipping(self):
        for d in VIEWS:
            for en in (0, 1):
                with self.subTest(device=d, english=en):
                    q, old = info(d, en), info(d, en, False)
                    q.draw()
                    old.draw()
                    self.assertEqual(q.pixels()[:ROW_TOP], old.pixels()[:ROW_TOP])
                    self.assertEqual(q.pixels()[ROW_END:], old.pixels()[ROW_END:])
                    initial = row(q)
                    self.assertNotEqual(initial, row(old))
                    q.tick()
                    q.damage()
                    rendered = {}
                    for val, level in [
                        (0, 0),
                        (1234, 5),
                        (12288, 50),
                        (24576, 100),
                        (None, 255),
                    ]:
                        sample(q, *([val] if val is None else [val, val]))
                        q.tick()
                        self.assertEqual(row_damage(q), [ROW])
                        self.assertEqual(q.read(battery.STATE + 11), level)
                        # Repaint three partial rectangles across icon and text.
                        for pos, width in [(18, 47), (65, 86), (151, 89)]:
                            q.draw((pos, 201, width, 54))
                        rendered[level] = row(q)
                        q.draw()
                        self.assertEqual(rendered[level], row(q))
                        q.tick(3)
                        self.assertEqual(row_damage(q), [])
                    self.assertEqual(len(set(rendered.values())), 5)
                    self.assertEqual(rendered[255], initial)
                    # Alternate status widgets suppress the entire new row.
                    for screen in (q, old):
                        screen.write(screen.VIEW + 0x5F1, 1, 1)
                        screen.draw()
                    self.assertEqual(row(q), row(old))

    def test_disconnect_staleness_and_resume(self):
        for d in VIEWS:
            with self.subTest(device=d):
                q = info(d)
                tick = R + (0x2064 if d == "x3prof" else 0x206C)
                plug = R + (0x1091 if d == "x3proo" else 0x1089)

                def shown(q=q):
                    q.tick()
                    return q.read(battery.STATE + 11)

                q.write(tick, 0xFFFFFF00)
                sample(q, 12288, 12288)
                q.write(tick, 0x100)
                self.assertEqual(shown(), 50)
                q.write(plug, 1, 1)
                self.assertEqual(shown(), 255)
                sample(q, 24576, 24576)
                self.assertEqual(shown(), 100)
                q.write(plug, 0, 1)
                self.assertEqual(shown(), 255)
                q.write(plug, 1, 1)
                self.assertEqual(shown(), 255)
                sample(q, 1234, 1234)
                self.assertEqual(shown(), 5)
                q.write(tick, 0x100 + 5001)
                self.assertEqual(shown(), 255)
                sample(q, 12288, 12288)
                self.assertEqual(shown(), 50)
                q.write(GAUGE, 255)
                self.assertEqual(shown(), 255)
                q.cpu.mem_write(battery.STATE, b"X" * 12)
                q.call(q.hw.model_ctor, q.MODEL)
                self.assertEqual(q.cpu.mem_read(battery.STATE, 12), bytes(12))


if __name__ == "__main__":
    unittest.main()
