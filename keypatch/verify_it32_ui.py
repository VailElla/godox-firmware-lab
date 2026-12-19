"""iT32 V1.18 settings. Test both font formats without device images.

With local images, execute the actual settings constructor, input handler
and LVGL renderer. Only the touch sample and LCD transfer are simulated.
"""
from __future__ import annotations

import struct
import unittest
from pathlib import Path

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

import common
from devices import load
from families import cm4_proii as cm


class MenuFontTest(unittest.TestCase):
    def test_menu_records(self):
        base = 0x08080000
        for name in ("it32", "it32_wz", "it30pros"):
            with self.subTest(model=name):
                ext = load(name).SPEC.ext
                data = cm._build_lvgl_fallback_font_28(base, ext)
                large = name in ("it32", "it32_wz")
                stride = 16 if large else 8
                self.assertEqual(len(data), 512 if large else 448)
                if ext.aux_cave_va:
                    self.assertLessEqual(len(data), ext.aux_cave_size)
                bitmap, records, cmap = struct.unpack_from("<III", data, 28)
                start, _, first, points = struct.unpack_from("<IHHI", data, cmap - base)
                self.assertEqual(first, 1)
                self.assertEqual(points - records, 8 * stride)
                self.assertEqual(data[records - base:records - base + stride], bytes(stride))
                offset = 0
                for i, (cp, advance, w, h, x, y, pixels) in enumerate(cm._IT_FB_GLYPHS):
                    code = struct.unpack_from("<H", data, points - base + 2 * i)[0]
                    self.assertEqual(start + code, cp)
                    record = records - base + (first + i) * stride
                    if large:
                        got = struct.unpack_from("<IIHHhh", data, record)
                    else:
                        word, *box = struct.unpack_from("<IBBbb", data, record)
                        got = (word & 0xFFFFF, word >> 20, *box)
                    self.assertEqual(got, (offset, advance, w, h, x, y))
                    pos = bitmap - base + offset
                    self.assertEqual(data[pos:pos + len(pixels)], pixels)
                    offset += len(pixels)


class _Settings:
    """N shoe, 11 native settings. Both builds use a 320 x 172 RGB565 panel."""

    def __init__(self, image, spec, language):
        self.ext = ext = spec.ext
        wz = spec.device_id == "it32_wz"
        self.uc, _, _ = cm._make_uc(image[:spec.payload_size])
        self.uc.mem_map(0x10000000, 0x10000)
        self.sp = self.word(cm.BASE)
        self.delta = 0x1C4 if wz else 0  # LVGL code moves together in the WZ image.
        self.display = 0x2000103C if wz else 0x20001030
        self.call(self.word(ext.reset_main_lit_va), end=0x0800C26C)  # scatter load
        for fn in (0x08049CD8, 0x08050320, 0x08050374):  # LVGL, screen, inputs
            self.lv(fn)
        self.uc.mem_write(0x20000118, b"\1")  # acknowledge flush, skip physical display
        self.uc.mem_write(self.display + 1, b"\0")
        self.uc.mem_write(0x200000BC, b"\2")
        self.uc.mem_write(0x20000BE4 if wz else 0x20000BE3, b"\3")  # Settings scene
        order = (0xD0, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xDD, 0xD8, 0xD9, 0xDA)
        for i, slot in enumerate(order):
            self.uc.mem_write(0x20000000 + slot, bytes([i]))
        self.uc.mem_write(ext.car_cnt_ram, bytes([len(order)]))
        self.uc.mem_write(ext.cur_setting_ram, bytes([len(order)]))
        self.uc.mem_write(ext.car_title_settings_ram + order.index(0xD8), bytes([language]))
        # Run theme setup, stopping before the boot screen. Standard includes
        # the TTL tile added by the baseline after the native constructor.
        self.call(0x080576A0 if wz else 0x080574AC, end=0x080576F2 if wz else 0x080574FE)
        self.call(0x0805D560 if wz else 0x08096000)
        self.screen = self.word(0x20000C30)
        self.lv(0x0804305C, self.screen)
        self.lv(0x0805005C, self.screen)
        self.animation = self.word(self.display + 0xE0)
        driver = self.word(self.word(self.display + 0x1C))
        self.timer = self.word(driver + 0x14)
        read = self.word(driver + 4) & ~1
        self.uc.hook_add(UC_HOOK_CODE, self.touch, begin=read, end=read)

    def word(self, addr):
        return int.from_bytes(self.uc.mem_read(addr, 4), "little")

    def call(self, addr, *args, end=0x080FF000):
        uc = self.uc
        uc.reg_write(UC_ARM_REG_SP, self.sp)
        uc.reg_write(UC_ARM_REG_LR, 0x080FF001)
        for i in range(4):
            uc.reg_write(UC_ARM_REG_R0 + i, args[i] if i < len(args) else 0)
        uc.emu_start(addr | 1, end, count=10_000_000)
        if uc.reg_read(UC_ARM_REG_PC) != end:
            raise AssertionError(f"UI call at {addr:#x} did not return")
        return uc.reg_read(UC_ARM_REG_R0)

    def lv(self, addr, *args):
        return self.call(addr + self.delta, *args)

    def touch(self, uc, *_):
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), self.sample)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def tap(self, x):
        for pressed, ms in ((0, 20), (1, 40), (1, 40), (0, 40), (0, 80), (0, 180), (0, 180)):
            self.sample = struct.pack("<hh10xBB", x, 72, pressed, 0)
            self.lv(0x08053410, ms)
            self.lv(0x08049588, self.timer)
            self.lv(0x08034A08, self.animation)
            self.lv(0x0805005C, self.screen)

    def frame(self):
        display = self.lv(0x08042F54)
        self.lv(0x08032234, self.word(display + 4))
        area = struct.unpack("<4h", self.uc.mem_read(self.display + 12, 8))
        if area != (0, 0, 319, 171):
            raise AssertionError(f"incomplete LCD refresh {area}")
        data = self.uc.mem_read(self.word(self.display + 4), 320 * 172 * 2)
        return memoryview(data).cast("H")


class SettingsDisplayTest(unittest.TestCase):
    def assert_panel(self, ui, name, title):
        pixels = ui.frame()
        tile = [pixels[y * 320 + x] for y in range(40, 104) for x in range(128, 192)]
        self.assertGreater(tile.count({"KEY": 0xCC40, "OPT": 0x1BCB}[name]), 3000)
        self.assertGreater(tile.count(0xFFFF), 10)  # white text, not a blank colored button
        label = ui.word(ui.ext.car_title_ui_ram)
        self.assertEqual(cm._read_cstr(ui.uc, ui.word(label + 0x24)), title)
        left, top, right, bottom = struct.unpack("<4h", ui.uc.mem_read(label + 0x14, 8))
        self.assertTrue(0 < left < right < 319 and 104 < top < bottom < 172)
        self.assertGreater(sum(bool(c) for c in pixels[124 * 320:]), 150)

    def check_model(self, name):
        mod = load(name)
        path = Path(common.resolve_repo_path(mod.DEVICE["image"]))
        if not path.is_file():
            self.skipTest(f"{name} local image unavailable")
        image, _ = mod.apply(path.read_bytes(), 0x5261, options={"anti_replay": True})
        for lang in (0, 1):
            with self.subTest(language=lang):
                ui = _Settings(image, mod.SPEC, lang)
                self.assert_panel(ui, "KEY", "KEY: OFF" if lang else "KEY模式: 关")
                ui.tap(160)
                ui.tap(160)
                self.assert_panel(ui, "KEY", "KEY: AR-ON" if lang else "KEY模式: 抗重放")
                ui.tap(278)
                self.assert_panel(ui, "OPT", "Hide Opt: OFF" if lang else "隐藏光控: 关")
                ui.tap(160)
                self.assert_panel(ui, "OPT", "Hide Opt: ON" if lang else "隐藏光控: 开")
                ui.tap(42)
                self.assert_panel(ui, "KEY", "KEY: AR-ON" if lang else "KEY模式: 抗重放")

    def test_standard(self):
        self.check_model("it32")

    def test_wz(self):
        self.check_model("it32_wz")


if __name__ == "__main__":
    unittest.main()
