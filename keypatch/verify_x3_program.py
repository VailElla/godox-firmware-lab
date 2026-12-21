"""Replay X3 LED editing, the scheduler and actual RF packing on all six variants."""

from __future__ import annotations

import hashlib
import struct
import unittest
from functools import lru_cache
from pathlib import Path

from families import x3_program as seq
from verify_panel_ui import R, _image, _Panel

from devices import load

ROOT = Path(__file__).resolve().parents[1]
P = seq.STATE
BRAND = {"x3c": 1, "x3s": 3, "x3n": 2, "x3f": 4, "x3o": 5, "x3l": 7}
DELTA = {"x3c": 0x118, "x3o": -0x44, "x3l": 0x60}


@lru_cache(maxsize=24)
def image(d, led=True, usb=True):
    return _image(d, led_mgr=led, usb_trigger=usb)


class Page(_Panel):
    def __init__(self, d, usb=True):
        super().__init__(d, image(d, usb=usb))
        self.device = d
        self.s = s = load(d).UI_SPEC if d in ("x3s", "x3c") else load(d).SPEC
        self.delta = z = DELTA.get(d, 0)
        self.sites = hw = seq.SITES[d]
        self.call(0x4A0C, end=0x4AD8)
        self.uc.mem_write(P, b"X" * 256)
        self.call(hw.init, end=hw.init + 4)
        assert not any(self.uc.mem_read(P, 256))
        display = self.call(0x31920 + z)
        self.display(display, wide=True)
        self.screen = self.word(display + 16)
        self.call(s.lv_obj_set_bg_color, self.screen, 0, 0)
        self.call(s.reset_settings)
        self.set(s.brand_mode_ram, BRAND[d])
        self.set(s.ui_busy_ram, 14)
        self.set(R + (0x3D9 if d == "x3o" else 0x3DD), 1)
        self.group = self.call(0x2B4F0 + z)
        self.uc.mem_write(
            seq.x3_preset._X3_PRESET_MODELS[d]["enc_grp_ptr"],
            struct.pack("<I", self.group),
        )
        self.call(s.page_switch, self.screen, 14)
        self.encoder()
        self.frames = []
        self.shots = []
        self.main = 0
        self.hook(s.delay, self.skip)

        def radio(cpu, *_):
            self.frames.append(tuple(cpu.mem_read(s.tx_buf_ram, 4)))
            self.skip(cpu)

        def short(cpu, *_):
            self.shots.append(tuple(cpu.mem_read(s.tx_buf_ram, 2)))
            self.skip(cpu)

        def poll(cpu, *_):
            self.main += 1
            self.skip(cpu)

        self.hook(s.low_send_prop, radio)
        self.hook(s.low_send_short, short)
        self.hook(hw.previous, poll)
        self.now = 0
        self.clock = R + (0x30C if d == "x3o" else 0x310)
        self.time(0)

    def encoder(self):
        site = seq.DIAL[self.device][0]
        self.call(site, 14, end=site + 4)

    def focus(self, n):
        rows = []
        for _ in range(n):
            rows.append(self.call(0x2B63C + self.delta, self.group))
            self.call(0x2B52C + self.delta, self.group)
        return rows

    def time(self, t):
        self.now = t & 0xFFFFFFFF
        self.uc.mem_write(self.clock, struct.pack("<I", self.now))

    def step(self, dt=5):
        self.time(self.now + dt)
        before = self.main
        n = len(self.frames)
        self.call(self.sites.poll, end=self.sites.poll + 4)
        assert self.main == before + 1 and len(self.frames) - n <= 1

    def trigger(self, high=False, command=None):
        site = self.s.hotshoe_fire + (
            0x44 if not high else 0xE4 if self.device == "x3o" else 0xE6
        )
        self.call(
            site, command if command is not None else 25 if high else 9, end=site + 4
        )

    def card(self, i):
        return self.word(P + 20 + 4 * i)

    def caption(self, i):
        return self.text(self.call(0x2EAB0 + self.delta, self.card(i), 0))

    def event(self, i, code=4):
        self.call(0x2AC5C + self.delta, self.card(i), code, 0)

    def click(self, i):
        self.event(i, 1)
        self.event(i, 4)
        self.event(i, 7)
        self.event(i, 8)

    def byte(self, i):
        return self.uc.mem_read(P + i, 1)[0]

    def record(self, i):
        return tuple(self.uc.mem_read(P + 108 + i * 4, 4))


class Program(unittest.TestCase):
    def test_generated(self):
        src = ROOT / "devices/x3s/program/program.c"
        from families.x3_program_code import SOURCE_SHA256

        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), SOURCE_SHA256)
        for (a, digest, code), (lo, hi) in zip(seq.BLOCKS, seq.SPACE, strict=True):
            self.assertEqual(a, lo)
            self.assertLessEqual(a + len(code), hi)
            self.assertEqual(hashlib.sha256(code).hexdigest(), digest)
            self.assertLessEqual(hi, 0x080F6000)

    def test_gate_and_corruption(self):
        for d in BRAND:
            with self.subTest(device=d):
                off = image(d, False)
                self.assertEqual(_image(d), off)
                exposed = [
                    o for o in load(d).DEVICE["options"] if o["id"].startswith("led_")
                ]
                self.assertEqual(
                    [(o["id"], o["default"]) for o in exposed], [("led_mgr", False)]
                )
                self.assertEqual(exposed[0]["label"], "独立常亮灯管理")
                self.assertIn("program", exposed[0]["lighting_features"])
                for a, _, code in seq.BLOCKS:
                    pos = a - load(d).DEVICE["base"]
                    self.assertEqual(off[pos : pos + len(code)], b"\xff" * len(code))
                spec = load(d).UI_SPEC if d in ("x3s", "x3c") else load(d).SPEC
                self.assertEqual(seq.transform(spec, off), off)
                after = image(d)
                before = seq.transform(spec, after)
                self.assertEqual(seq.transform(spec, before, []), after)
                self.assertEqual(
                    before[0x080F6000 - spec.base :], after[0x080F6000 - spec.base :]
                )
                for address, _, _, _ in seq._regions(spec, after):
                    broken = bytearray(after)
                    broken[address - spec.base] ^= 2
                    with self.assertRaises(ValueError):
                        seq.transform(spec, bytes(broken))

    def test_modelling_packets_in_both_builds(self):
        for d in BRAND:
            spec = load(d).UI_SPEC if d in ("x3s", "x3c") else load(d).SPEC
            for led in (False, True):
                with self.subTest(device=d, standalone=led):
                    b = _Panel(d, image(d, led))
                    b.set(spec.brand_mode_ram, BRAND[d])
                    b.hook(spec.delay, b.skip)
                    frames = []

                    def radio(cpu, *_):
                        frames.append(tuple(cpu.mem_read(spec.tx_buf_ram, 4)))
                        b.skip(cpu)

                    b.hook(spec.low_send_prop, radio)
                    for command, n in ((0xD1, 43), (0xD8, 58)):
                        b.call(spec.send_prop, 10, command, n)
                    self.assertEqual(frames, [(0xA9, 10, 0xD1, 43), (0xA9, 10, 0xD8, 58)])

    def test_edit_and_rotary(self):
        for d in BRAND:
            with self.subTest(device=d):
                b = Page(d)
                b.render()
                self.assertEqual(b.caption(21), "SEQ")
                menu = b.focus(12)
                self.assertIn(b.card(21), menu)
                self.assertEqual(len(set(menu)), 12)
                b.click(21)
                b.render()
                self.assertEqual(b.focus(16), [b.card(i) for i in (*range(15), 0)])
                self.assertEqual(b.caption(15), "STEP 1/1")
                self.assertEqual(b.caption(17), "DIM 50%")
                self.assertEqual(b.caption(18), "CCT 5600K")
                self.assertEqual(b.caption(19), "T 1000 ms")
                for i in range(21):
                    left, top, right, bottom = b.rect(b.card(i))
                    self.assertTrue(
                        0 <= left < right < 368 and 0 <= top < bottom < 448,
                        (i, left, top, right, bottom),
                    )
                    label = b.call(0x2EAB0 + b.delta, b.card(i), 0)
                    x, y, x2, y2 = b.rect(label)
                    self.assertTrue(
                        left <= x < x2 <= right and top <= y < y2 <= bottom,
                        (i, x, y, x2, y2),
                    )
                for _ in range(2):
                    b.click(2)
                self.assertEqual(b.byte(172), 1)
                names = []
                for _ in range(10):
                    names.append(b.caption(16))
                    b.click(6)
                self.assertEqual(names, ["GRP " + i for i in [*"ABCDEF123", "ALL"]])
                for _ in range(16):
                    b.click(1)
                    b.click(6)
                self.assertEqual(b.caption(15), "STEP 16/16")
                self.assertEqual(b.record(0), (1, 50, 56, 6))
                b.click(3)
                b.event(8, 6)
                b.click(10)
                b.click(12)
                self.assertEqual(b.record(14), (5, 55, 57, 7))
                b.click(2)
                self.assertEqual(b.caption(15), "STEP 15/15")
                self.assertEqual(b.record(14), (7, 50, 56, 6))
                b.click(0)
                self.assertEqual(b.focus(12), menu)
                b.click(21)
                self.assertEqual(b.caption(15), "STEP 15/15")
                self.assertEqual((b.frames, b.shots), ([], []))

    def test_wire_timing_loop_and_release(self):
        for d in BRAND:
            with self.subTest(device=d):
                b = Page(d)
                b.click(21)
                b.click(1)
                b.click(6)
                for _ in range(10):
                    b.click(7)
                self.assertEqual(b.caption(17), "OFF")
                b.time(0xFFFFFFF0)
                b.click(14)
                self.assertEqual(b.caption(14), "STOP")
                for _ in range(4):
                    before = len(b.frames)
                    b.step(4)
                    self.assertEqual(len(b.frames), before)
                    b.step(1)
                self.assertEqual(
                    b.frames,
                    [
                        (169, 10, k, v)
                        for k, v in [(214, 0), (216, 56), (209, 50), (211, 1)]
                    ],
                )
                b.step(999)
                self.assertEqual(b.byte(173), 0)
                b.step(1)
                self.assertEqual(b.byte(173), 1)
                b.step()
                b.step()
                self.assertEqual(b.frames[-2:], [(169, 11, 211, 0), (169, 11, 209, 0)])
                b.step(1000)
                b.step()
                self.assertEqual(b.caption(14), "PLAY")
                b.click(13)
                b.click(14)
                for _ in range(4):
                    b.step()
                b.step(1000)
                b.step()
                b.step()
                b.step(1000)
                self.assertEqual(b.byte(173), 0)
                self.assertEqual(b.byte(179), 1)
                b.event(14, 1)
                n = len(b.frames)
                b.step(40)
                b.event(14, 4)
                b.event(14, 7)
                b.event(14, 8)
                b.step(100)
                self.assertEqual(b.byte(179), 0)
                self.assertEqual(len(b.frames), n)
                self.assertEqual(b.shots, [])

    def test_wait_only_after_completed_step(self):
        for d in BRAND:
            for high in (False, True):
                with self.subTest(device=d, hss=high):
                    b = Page(d)
                    b.click(21)
                    for _ in range(6):
                        b.click(11)
                    self.assertEqual(b.caption(19), "WAIT")
                    b.click(1)
                    b.click(6)
                    b.click(14)
                    b.trigger(high)
                    b.step(15)
                    for _ in range(3):
                        b.step()
                    self.assertEqual(b.byte(178), 4)
                    b.trigger(high, 0x1A)
                    for _ in range(3):
                        b.step(900)
                    self.assertEqual(b.byte(173), 0)
                    self.assertEqual(len(b.frames), 4)
                    b.trigger(high)
                    b.step(14)
                    self.assertEqual(b.byte(173), 0)
                    b.step(1)
                    self.assertEqual(b.byte(173), 1)
                    b.step()
                    self.assertEqual(b.frames[-1], (169, 11, 214, 0))
                    self.assertEqual(
                        b.shots,
                        [(213, 25 if high else 9), (213, 26), (213, 25 if high else 9)],
                    )

    def test_preemption_cancel_and_no_catch_up(self):
        for d in BRAND:
            with self.subTest(device=d):
                b = Page(d)
                s = b.s
                b.click(21)
                b.set(s.led_state_ram + 5, 1)
                b.click(14)
                self.assertEqual(b.caption(14), "FLASH ON")
                self.assertEqual(b.byte(179), 0)
                b.set(s.led_state_ram + 5, 0)
                b.click(14)
                for addr in (
                    s.prearm_flag_ram,
                    s.tx_gate_ram,
                    s.ui_busy_ram + 11,
                    R + 0x5FD88,
                    R + 0x34,
                ):
                    b.set(addr, 128 if addr == R + 0x34 else 1)
                    b.step(200)
                    b.set(addr, 0)
                    self.assertFalse(b.frames)
                b.step()
                self.assertEqual(len(b.frames), 1)
                b.click(0)
                b.step(20)
                self.assertEqual(len(b.frames), 1)
                b.click(21)
                for addr in (
                    s.channel_ram,
                    s.id_ram,
                    s.key_on_flag_ram,
                    s.led_state_ram + 5,
                ):
                    b.click(14)
                    old = b.uc.mem_read(addr, 1)[0]
                    b.set(addr, old ^ 1)
                    b.step(100)
                    b.set(addr, old)
                    self.assertEqual(b.byte(179), 0)
                b.click(14)
                b.step(1501)
                self.assertEqual(b.byte(179), 0)
                b.click(14)
                b.set(s.ui_busy_ram, 0)
                b.step()
                self.assertEqual(b.byte(179), 0)
                self.assertEqual(len(b.frames), 1)
                self.assertFalse(b.shots)
                # Do not depend on an unallocated USB command buffer.
                b = Page(d, usb=False)
                b.set(R + 0x5FD88, 255)
                b.click(21)
                b.click(14)
                b.step()
                self.assertEqual(b.frames, [(169, 10, 214, 0)])

    def test_sixteen_steps_and_group_order(self):
        b = Page("x3s")
        b.click(21)
        for _ in range(5):
            b.click(11)
        self.assertEqual(b.caption(19), "T 100 ms")
        for _ in range(15):
            b.click(1)
            b.click(6)
        b.click(14)
        for idx in range(16):
            for _ in range(4):
                b.step()
            b.step(100)
        b.step()
        self.assertEqual(len(b.frames), 64)
        self.assertEqual(
            [f[1] for f in b.frames[::4]],
            [10, 11, 12, 13, 14, 15, 1, 2, 3, 80, 10, 11, 12, 13, 14, 15],
        )
        self.assertEqual(b.byte(179), 0)
        self.assertFalse(b.shots)


if __name__ == "__main__":
    unittest.main()
