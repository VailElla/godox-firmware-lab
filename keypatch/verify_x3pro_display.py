"""X3 Pro power UI checks. The instruction tests need no device files.

With local images, also render the list, group card and minimum-power
wheel using the firmware's own widgets, fonts and LCD code.
"""
from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

from unicorn.arm_const import (
    UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R6, UC_ARM_REG_R10, UC_ARM_REG_SP,
)

from devices import load
from families import x3pro_family as family
from families.x3pro_layout import LAYOUTS
from verify_x3pro_led_prog import make_uc, UC_SENTINEL, UC_STACK_TOP

ROOT = Path(__file__).resolve().parents[1]
# Independent addresses of the list vtable and the subtraction in each build.
LIST = {
    "x3pro":  (0x080BC2F8, 0x08084FE2),
    "x3pros": (0x080B9598, 0x08082886),
    "x3pron": (0x080B99B0, 0x08082B56),
    "x3prof": (0x080B9468, 0x08082812),
    "x3proo": (0x080B94EC, 0x080827D2),
}


def fixture(device):
    spec = load(device).SPEC
    table, site = LIST[device]
    image = bytearray(spec.image_size)
    struct.pack_into("<I", image, table + 0x70 - spec.base, (site - 0xA2) | 1)
    pos = site - spec.base
    image[pos-8:pos+12] = bytes.fromhex("4ff4b9725ffa8afaaaeb060602fb06f696fbfaf1")
    return spec, image


class Instructions(unittest.TestCase):
    def test_list_and_recycled_rows(self):
        for name, (_, site) in LIST.items():
            with self.subTest(device=name):
                spec, image = fixture(name)
                ex = spec.extras
                args = (ex, image, spec.base, spec.tgfx_get_text)
                blob, info = family.build_extras_blob(*args, 0, spec.inj_base, touch_ui=False, min_power="8192")
                regions = family.build_extras_regions(*args, info, touch_ui=False, min_power="8192")
                cpu = make_uc(bytes(image))
                cpu.mem_write(spec.inj_base, blob)
                for va, before, after, _ in regions:
                    if va == site:
                        self.assertEqual(cpu.mem_read(va, 4), before)
                        cpu.mem_write(va, after)
                for limit in range(70, 131, 10):
                    for level in (*range(131), 0xFE):
                        cpu.reg_write(UC_ARM_REG_R6, level)
                        cpu.reg_write(UC_ARM_REG_R10, limit)
                        cpu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
                        cpu.emu_start((site - 8) | 1, site + 12, count=32)
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), site + 12)
                        delta = limit if level == 0xFE else max(0, limit - level)
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_R1), 370 * delta // limit, (limit, level))
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_R10), limit)
                # Bypass formatting only in this coordinate test. Reuse the
                # same item across both boundaries, including decimal rows.
                cpu.mem_write(ex.snprintf_fn, b"\x70\x47")
                item = 0x20004000
                cpu.mem_write(item + 0x30, struct.pack("<4h", 11, 5, 160, 47))
                cpu.mem_write(item + 0x7C, struct.pack("<4h", 52, 13, 29, 36))
                for i in (*range(14), *reversed(range(14))):
                    for reg, value in ((UC_ARM_REG_R0, item), (UC_ARM_REG_R1, i), (UC_ARM_REG_R2, 0),
                                       (UC_ARM_REG_SP, UC_STACK_TOP), (UC_ARM_REG_LR, UC_SENTINEL | 1)):
                        cpu.reg_write(reg, value)
                    cpu.emu_start(info["inj_step_item_upd"] | 1, UC_SENTINEL, count=128)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), UC_SENTINEL)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), UC_STACK_TOP)
                    x = 35 if 3 <= i < 7 else 52
                    self.assertEqual(cpu.mem_read(item + 0x7C, 8), struct.pack("<4h", x, 13, 29, 36))
                    self.assertEqual(cpu.mem_read(item + 0x30, 8), struct.pack("<4h", 11, 5, 160, 47))

    def test_ttl_entry_restores_font_and_preserves_fec(self):
        for name, layout in LAYOUTS.items():
            spec, image = fixture(name)
            ex = spec.extras
            args = (ex, image, spec.base, spec.tgfx_get_text)
            blob, info = family.build_extras_blob(*args, 0, spec.inj_base, touch_ui=False)
            site = ex.gc_fn + 0xD8
            cpu = make_uc(bytes(image))
            cpu.mem_write(spec.inj_base, blob)
            patches = family.build_extras_regions(*args, info, touch_ui=False)
            cpu.mem_write(site, next(new for pc, _, new, _ in patches if pc == site))
            card = 0x20004000
            tid = card + 0x22C + ex.gc_shift
            for old in (layout.small_tid, layout.large_tid):
                for fec in (0, 29, 30, 60):
                    with self.subTest(model=name, old=old, fec=fec):
                        cpu.mem_write(tid, struct.pack("<H", old))
                        cpu.mem_write(card + 0x305 + ex.gc_shift, b"\0")
                        cpu.reg_write(UC_ARM_REG_R1, 1)
                        cpu.reg_write(UC_ARM_REG_R3, fec)
                        cpu.reg_write(UC_ARM_REG_R4, card)
                        flags = (0x2 if fec > 29 else 0x6 if fec == 29 else 0x8) << 28
                        cpu.reg_write(UC_ARM_REG_CPSR, 0x01000000 | flags)
                        cpu.emu_start(site | 1, site + 4, count=12)
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), site + 4)
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_CPSR) & 0xF0000000, flags)
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_R3), fec)
                        self.assertEqual(cpu.mem_read(card + 0x305 + ex.gc_shift, 1), b"\x01")
                        self.assertEqual(cpu.mem_read(tid, 2), struct.pack("<H", ex.gc_orig_tid))

    def test_unknown_list_layout_is_rejected(self):
        spec, image = fixture("x3pros")
        image[LIST["x3pros"][1] - spec.base + 4] ^= 1
        with self.assertRaisesRegex(ValueError, "list power bar"):
            family._list_bar_site(spec.extras, image, spec.base)


def ink(image, bounds, threshold=120):
    return image.crop(bounds).convert("L").point(lambda p: 255 if p > threshold else 0)


def runs(image):
    # Components along x, ignoring holes inside a glyph.
    result = []
    for x, value in enumerate(image.getprojection()[0]):
        if value:
            if not result or result[-1][1] != x:
                result.append((x, x + 1))
            else:
                result[-1] = (result[-1][0], x + 1)
    return result


class LCD(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not any((ROOT / load(name).SPEC.image).is_file() for name in LIST):
            raise unittest.SkipTest("Local X3 Pro images unavailable")
        previous = sys.path[:]
        sys.path.insert(0, str(ROOT / "devices/x3pros/group_controls"))
        try:
            from board import Board
        finally:
            sys.path[:] = previous
        cls.board = Board

    def test_manual_to_ttl(self):
        # The sign, digits and meter are separate widgets. Compare against
        # a clean TTL card, not just the text buffer (a missing dot draws '?').
        for name, layout in LAYOUTS.items():
            mod = load(name)
            path = ROOT / mod.SPEC.image
            if not path.is_file():
                continue
            for controls in (False, True):
                with self.subTest(device=name, controls=controls):
                    opts = {"min_power": "8192", "group_controls": controls}
                    q = self.board(mod.apply(path.read_bytes(), 0x5261, opts)[0], device=name)
                    q.tick(16)
                    ex = q.spec.extras

                    def render(panel, mode, power, fec):
                        group = bytes([mode, power, fec]) + q.group(1)[3:]
                        q.set_group(1, group)
                        q.view_call(0x80, panel, 1)
                        self.assertEqual(q.group(1), group)
                        if mode == 1:
                            tid = q.VIEW + layout.power[panel] + 0x22C + ex.gc_shift
                            self.assertEqual(q.read(tid, 2), ex.gc_orig_tid)

                    for decimal, power, fec in ((0, 100, 30), (0, 127, 33), (1, 130, 27)):
                        q.write(ex.g_sys_cfg, decimal, 1)
                        render(0, 0, 90, fec)
                        render(0, 1, 90, fec)
                        expected = q.frame().crop((0, 50, 480, 210)).tobytes()
                        for panel in (1, 0):
                            render(panel, 0, power, fec)
                            render(panel, 1, power, fec)
                        self.assertTrue(q.frame().crop((0, 50, 480, 210)).tobytes() == expected,
                                        f"TTL pixels changed after M={power}, FEC={fec}")

    def test_firmware(self):
        available = {name: ROOT / load(name).SPEC.image for name in LIST}

        class Screen(self.board):
            def __init__(self, image, device, *, page="list", level=0xFE, decimal=False, focus=0):
                self.page, self.level, self.decimal = page, level, decimal
                super().__init__(image, device=device, focus=focus, power=130)
                self.tick(16)

            def call(self, entry, *args, **kwargs):
                ex = self.spec.extras
                if entry == self.hw.model_ctor:
                    self.write(ex.g_sys_cfg, int(self.decimal), 1)
                    for i, power in enumerate((self.level, 0, 129, 130)):
                        self.set_group(i, (0, power, 30, 0xC0, 40, 0, 50, 1, 42, 56))
                elif self.page == "menu" and entry == self.hw.view_ctor:
                    entry = ex.sv_ctor_tail - 0x28  # SetView
                elif self.page == "menu" and entry == self.hw.presenter_ctor:
                    entry = ex.sv_ctor_tail - 0x208
                elif self.page == "step" and entry == self.hw.view_ctor:
                    entry = ex.step_5a + 0x12E  # SetView_Step
                elif self.page == "step" and entry == self.hw.presenter_ctor:
                    entry = ex.step_5a - 0x5E
                return super().call(entry, *args, **kwargs)

        for name, path in available.items():
            if not path.is_file():
                continue
            mod, raw = load(name), path.read_bytes()
            images = {od: mod.apply(raw, 0x5261, {"min_power": "8192", "overdrive_level": od})[0]
                      for od in ("1.1", "1.3")}
            for od, image in images.items():
                with self.subTest(device=name, screen="list", od=od):
                    q = Screen(image, name)
                    frame = q.frame()
                    parts = runs(ink(frame, (135, 75, 360, 146)))
                    self.assertEqual(len(parts), 5)  # number, dot, number, slash, one
                    self.assertGreaterEqual(parts[3][0] - parts[2][1], 4)
                    widths = [ink(frame, (65, y, 465, y + 1), 44).getbbox()[2]
                              for y in (160, 275, 390, 505)]
                    self.assertEqual(widths[0], widths[1])
                    self.assertGreater(widths[1], 380)
                    self.assertTrue(0 < widths[3] < widths[2] < 30)
                    self.assertEqual([q.group(i)[1] for i in range(4)], [0xFE, 0, 129, 130])
            image = images["1.1"]
            with self.subTest(device=name, screen="menu"):
                q = Screen(image, name, page="menu")
                # An unregistered bitmap decoder leaves the previous frame
                # visible under an opaque icon. Test a second page as well.
                for scroll in (False, True):
                    if scroll:
                        q.swipe(110, 538, 0, -430, ticks=True)
                        q.tick(60)
                    q.cpu.mem_write(q.FB, b"\x1f\xf8" * (480 * 640))
                    q.draw()
                    self.assertNotIn(0xF81F, memoryview(q.pixels()).cast("H"))
            with self.subTest(device=name, screen="step"):
                q = Screen(image, name, page="step")
                for dy, level in ((0, 130), (228, 100), (57, 90), (-57, 100),
                                  (-57, 110), (-57, 120), (-57, 130), (-57, 70), (57, 130)):
                    if dy:
                        q.swipe(110, 320, 0, dy, ticks=True)
                        q.tick(48)
                    frame = q.frame()
                    self.assertEqual(q.read(q.spec.extras.g_sys_cfg + 1), level)
                    row = runs(ink(frame, (20, 308, 220, 364)))
                    if level == 70:  # decimal row after 1/8192
                        self.assertEqual(len(row), 3)
                    else:
                        self.assertEqual(len(row), 5 if level == 90 else 6)
                        self.assertGreaterEqual(row[2][0] - row[1][1], 2)
                    # No undimmed sliver outside the gradient on adjacent rows.
                    for top in (200, 380):
                        self.assertIsNone(ink(frame, (24, top, 225, top + 95)).getbbox())
            with self.subTest(device=name, screen="fraction"):
                card = Screen(image, name, level=93, focus=1).frame()
                bottoms = [ink(card, (x, 50, end, 189)).getbbox()[3]
                           for x, end in ((0, 130), (130, 272), (303, 480))]
                self.assertLessEqual(max(bottoms) - min(bottoms), 4)
            with self.subTest(device=name, screen="decimal"):
                card = Screen(image, name, level=130, focus=1, decimal=True).frame()
                left, top, right, bottom = ink(card, (0, 50, 480, 189)).getbbox()
                self.assertLessEqual(abs((left + right) / 2 - 235), 6)
                self.assertLessEqual(abs((top + bottom) / 2 - 91), 4)


if __name__ == "__main__":
    unittest.main()
