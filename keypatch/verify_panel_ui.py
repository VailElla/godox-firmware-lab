"""Check generated menu paths without device images.

With local, hash-pinned images also execute complete display routines. Never
replace LVGL object management or layout with mocks. Only the hardware input,
display transfer and delays are supplied by the test.
"""

from __future__ import annotations

import struct
import unittest

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR as LR,
    UC_ARM_REG_PC as PC,
    UC_ARM_REG_R0 as R0,
    UC_ARM_REG_R1 as R1,
    UC_ARM_REG_R2 as R2,
    UC_ARM_REG_R3 as R3,
    UC_ARM_REG_R4 as R4,
    UC_ARM_REG_R5 as R5,
    UC_ARM_REG_SP as SP,
)

import dfuse
import trigger_usb_hid as usb
from devices import load
from families import cm4_proii, cm4_v100, compact_preferences, proii_fonts, step_display, v100_menu
from verify_hss import _original

F, R, END = 0x08000000, 0x20000000, 0x080FF000


def _image(device, **options):
    return load(device).apply(_original(device), 0x5261, options=options or None)[0]


class _Panel:
    """Native Cortex-M panel. Addresses in the startup tables are flash offsets."""

    def __init__(self, device, image):
        self.uc = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        for addr, size in ((F, 0x100000), (R, 0x80000), (0x10000000, 0x20000),
                           (0x40000000, 0x30000), (0xE000E000, 0x2000)):
            u.mem_map(addr, size)
        base = load(device).DEVICE["base"]
        u.mem_write(base, image)
        self.stack = self.word(base)
        self.areas = []

    def word(self, addr):
        return int.from_bytes(self.uc.mem_read(addr, 4), "little")

    def set(self, addr, value):
        self.uc.mem_write(addr, bytes([value]))

    def call(self, addr, *args, end=END):
        u = self.uc
        u.reg_write(SP, self.stack)
        u.reg_write(LR, END | 1)
        for i in range(4):
            u.reg_write(R0 + i, (args[i] if i < len(args) else 0) & 0xFFFFFFFF)
        u.emu_start(F | addr | 1, F | end, count=24_000_000)
        if u.reg_read(PC) != F | end:
            raise AssertionError(f"call {addr:#x} stalled at {u.reg_read(PC):#x}")
        return u.reg_read(R0)

    def hook(self, addr, cb):
        site = (F | addr) & ~1
        self.uc.hook_add(UC_HOOK_CODE, cb, begin=site, end=site)

    @staticmethod
    def skip(u, *_):
        u.reg_write(PC, u.reg_read(LR))

    def rect(self, obj):
        return struct.unpack(self.coords, self.uc.mem_read(obj + 20, struct.calcsize(self.coords)))

    def text(self, obj):
        address = self.word(obj + (44 if self.coords == "<4i" else 36))
        return bytes(self.uc.mem_read(address, 64)).split(b"\0", 1)[0].decode()

    def display(self, display, wide=False):
        self.coords = "<4i" if wide else "<4h"
        self.refresh = self.word(display + 4)
        self.timer = self.word(self.refresh + 8)

        def flush(u, *_):
            area = struct.unpack(self.coords, u.mem_read(u.reg_read(R1), struct.calcsize(self.coords)))
            self.areas.append(area)
            pixels = (area[2] - area[0] + 1) * (area[3] - area[1] + 1)
            self.lit |= any(u.mem_read(u.reg_read(R2), 2 * pixels))
            self.set(self.word(u.reg_read(R0) + (24 if wide else 12)) + 16, 0)
            self.skip(u)

        self.lit = False
        self.hook(self.word(self.word(display) + (32 if wide else 20)), flush)

    def render(self):
        self.areas.clear()
        self.lit = False
        self.call(self.timer, self.refresh)
        if not self.areas or not self.lit:
            raise AssertionError("no visible LCD update")


class GeneratedMenus(unittest.TestCase):
    def test_short_branches(self):
        # The interrupted menu routes must reach the same destinations in
        # two instructions, without executing a glyph or changing LR.
        count = 0
        for device, blocks in usb.XPRO2_CFN_CAVES.items():
            for name, start, end, _, calls, save in blocks:
                with self.subTest(device=device, page=name):
                    code, free, capacity, jumps = usb.build_xpro2_cfn_block_stub(
                        start, end, calls, F + 0x6000, set_sp4=save
                    )
                    self.assertEqual(free + capacity, end)
                    self.assertEqual(free, start + len(code))
                    if name == "LIGHT":
                        self.assertEqual([row for row, _, _ in calls[:7]], [17] * 7)
                    routes = usb._XPRO2_CFN_ROUTES.get(start, ())
                    self.assertEqual(len(jumps), len(routes))
                    for (src, old, dst), (site, before, after, _) in zip(routes, jumps):
                        self.assertEqual(site, src)
                        u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
                        u.mem_map(F, 0x10000)
                        u.mem_write(start, code)
                        u.mem_write(src, before)
                        u.emu_start(src | 1, old, count=1)
                        self.assertEqual(u.reg_read(PC), old)
                        u.mem_write(src, after)
                        u.ctl_remove_cache(src, src + 2)
                        u.reg_write(LR, END | 1)
                        u.emu_start(src | 1, dst, count=2)
                        self.assertEqual((u.reg_read(PC), u.reg_read(LR)), (dst, END | 1))
                        count += 1
        self.assertEqual(count, 7)

    def test_step_minimum(self):
        # Run the emitted instructions without any device ROM. Stop where
        # native code draws the EV step, before the shared highlight path.
        for d in (*step_display.X2T, *step_display.XPRO_II):
            spec = load(d).SPEC
            xp = d in step_display.XPRO_II
            draw = spec.xpro_cfn_chr_fn if xp else spec.x2t_draw_glyph
            for minimum in (256, 512, 1024, 2048, 4096, 8192):
                with self.subTest(device=d, limit=minimum):
                    b = _Panel(d, bytes(4))
                    b.stack = R + 0x10000
                    b.uc.mem_write(b.stack + 12, struct.pack("<I", 9))
                    b.uc.reg_write(R5, 3)
                    logs = []

                    def glyph(u, *_):
                        self.assertEqual(u.reg_read(R0), 9 if xp else 3)
                        logs.append((u.reg_read(R1), u.reg_read(R2)))
                        b.skip(u)

                    b.hook(draw, glyph)
                    sites = step_display.patches(spec, str(minimum))
                    for site, _, code, _ in sites:
                        b.uc.mem_write(site, code)
                    offsets = (-42, 62, 36) if xp else ((-32, -32, 34) if spec.x2t_is_9step else (58, 64, 34))
                    frac = [1, 0x44, *map(int, str(minimum))]
                    ev = 11 - minimum.bit_length()
                    dec = ([0x42] if ev < 0 else []) + [abs(ev), 0x40, 0]
                    for (site, _, _, _), offset, expected in zip(sites, offsets, (frac, frac, dec)):
                        logs.clear()
                        b.call(site, end=site + offset)
                        self.assertEqual(b.uc.reg_read(SP), b.stack)
                        self.assertEqual([v for _, v in logs], expected)
                        for (x, value), (y, following) in zip(logs, logs[1:]):
                            width = {1: 5, 0x40: 2, 0x44: 5}.get(value, 6)
                            self.assertLess(x + width, y + (following == 1))
                        suffix_x = (84 if xp else 95) if expected == dec else (100 if xp else 111)
                        self.assertLess(logs[-1][0] + 6, suffix_x)

    def test_compact_preference_word(self):
        for device in _COMPACT:
            with self.subTest(device=device):
                spec = load(device).SPEC
                asm = cm4_v100.T2Asm(F + 0x8400)
                compact_preferences.emit_storage(asm, spec)
                image = bytearray(b"\xff" * spec.payload_size)
                base = load(device).DEVICE["base"]
                code = asm.finalize()
                offset = F + 0x8400 - base
                image[offset:offset + len(code)] = code
                for addr, _, hook, _ in compact_preferences.patches(device, asm.labels, cm4_v100._t_bw):
                    image[addr - base:addr - base + 4] = hook
                boot = compact_preferences.LAYOUT[device][3] - base
                image[boot:boot + 4] = bytes.fromhex("01f01f01")
                image[boot+28:boot + 32] = bytes.fromhex("10f01f00")
                compact_preferences.verify_storage(spec, bytes(image), self.assertTrue)

    def test_shared_pixels(self):
        words = [b"12345", b"456", b"34", b"", b"12345"]
        tape, positions = proii_fonts.pack([(s,) for s in words], range(len(words)))
        self.assertEqual(tape, b"123456")
        self.assertEqual(positions, [0, 3, 2, 0, 0])
        with self.assertRaises(ValueError):
            proii_fonts.pack([(s,) for s in words], range(2))

    def test_panel_cleanup(self):
        for device in _COMPACT:
            with self.subTest(device=device):
                spec = load(device).SPEC
                ext = spec.ext_sl
                asm = cm4_v100.T2Asm(F + 0x8400)
                v100_menu.emit_cleanup(asm, ext, True, False, 0xC4, 0xC8, ct=device == "v480s")
                v100_menu.emit_transition(asm, spec)
                image = bytearray(b"\xff" * spec.payload_size)
                offset = F + 0x8400 - load(device).DEVICE["base"]
                code = asm.finalize()
                image[offset:offset + len(code)] = code
                for site, _, new, _ in v100_menu.patches(spec, asm.labels):
                    offset = site - load(device).DEVICE["base"]
                    image[offset:offset + len(new)] = new
                v100_menu.verify(spec, bytes(image), asm.labels, False, self.assertTrue)


class NativeMenus(unittest.TestCase):
    def test_xpro_ii_usb(self):
        # Exercise the actual overview and every submenu including the
        # incoming routes that isolated glyph tests cannot reach.
        for d in usb.XPRO2_CFN_CAVES:
            s = load(d).SPEC
            images = [_image(d, usb_trigger=enabled, native_ttl=True) for enabled in (False, True)]
            for page in (0, 1):
                for selection in range(s.xpro_key_cur + 1):
                    with self.subTest(device=d, submenu=page, item=selection):
                        frames = []
                        for image in images:
                            b = _Panel(d, image)
                            b.set(s.xpro_cfn_cur_addr - 1, page)
                            b.set(s.xpro_cfn_cur_addr, selection)
                            b.set(s.flag_addr, 2)
                            b.call(s.xpro_ver_addr - 0x7C)
                            frames.append(bytes(b.uc.mem_read(s.xpro_fb_addr, 144 * 18)))
                        self.assertTrue(any(frames[0]))
                        self.assertTrue(frames[0] == frames[1], "USB changed the C.Fn display")

    def test_first_xpro_step(self):
        # Six native settings renderers. P has a raw image and a different
        # STEP handler. The other five keep their DfuSe containers.
        for device, entry in (("xproc", 0x3B58), ("xpron", 0x36D8), ("xproo", 0x3C48),
                              ("xprof", 0x3804), ("xpros", 0x396C), ("xprop", 0x36DC)):
            mod = load(device)
            if device == "xprop":
                image = _image(device)
                s = mod.SPEC
                cursor, settings, draw = s.xpro_cfn_cur_addr, s.xpro_settings_base, s.xpro_cfn_chr_fn
            else:
                image = dfuse.unpack_dfu(_image(device, unlock_1024=True))["payload"]
                cursor = mod.XPRO_SPEC.cur_item_addr
                settings = mod.SPEC.settings_base
                draw = mod.XPRO_SPEC.draw_char_va
            for slot, step in ((1, 3), (3, 1)):
                with self.subTest(device=device, step=slot):
                    b = _Panel(device, image)
                    b.set(cursor, 2)
                    b.set(settings + 2, slot)
                    calls = []

                    def record(u, *_):
                        calls.append((u.reg_read(R1), u.reg_read(R2)))

                    b.hook(draw, record)
                    b.call(entry)
                    row = [(77, 1), (83, 0x44), (89, 2), (96, 5), (103, 6), (111, 0x48), (116, 0)]
                    row.extend(((123, 0x40), (126, step)))
                    self.assertTrue(any(calls[i:i + len(row)] == row for i in range(len(calls))), calls)

    def test_it32r_selector(self):
        d = "it32r"
        image = _image(d)
        for lang in (0, 1):
            with self.subTest(language=lang):
                b = _Panel(d, image)
                b.call(0xC188, end=0xC26C)
                for fn in (0x49C60, 0x502A8, 0x502FC):
                    b.call(fn)
                display, ui, settings = R + 0x102C, R + 0xBE0, R + 0x1570
                b.set(R + 0x118, 1)
                b.set(display + 1, 0)
                b.set(R + 0xBC, 2)
                b.set(ui + 7, 3)
                order = (0xD0, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xDD, 0xD8, 0xD9, 0xDA)
                for i, slot in enumerate(order):
                    b.set(R + slot, i)
                b.set(R + 0xDB, len(order))
                b.set(R + 0xB30, 0)
                b.set(settings + order.index(0xD8), lang)
                b.call(0x57430, end=0x57482)
                b.call(0xA5982)
                b.call(0x42FE4, b.word(ui + 0x50))
                b.call(0x4FFE4, b.word(ui + 0x50))
                driver = b.word(b.word(display + 0x1C))
                timer = b.word(driver + 0x14)
                animation = b.word(display + 0xE0)

                def touch(u, *_):
                    u.mem_write(u.reg_read(R1), sample)
                    b.skip(u)

                def pixels():
                    b.call(0x321F4, b.word(b.call(0x42EDC) + 4))
                    return bytes(b.uc.mem_read(b.word(display + 4), 320 * 172 * 2))

                b.hook(b.word(driver + 4), touch)
                self.assertTrue(any(pixels()))
                frames = []
                for y, value in ((72, 0), (64, 1), (124, 0)):
                    for down, ms in ((0, 20), (1, 40), (1, 40), (0, 40), (0, 80), (0, 180), (0, 180)):
                        sample = struct.pack("<hh10xBB", 160, y, down, 0)
                        b.call(0x53398, ms)
                        b.call(0x49510, timer)
                        b.call(0x349C8, animation)
                        b.call(0x4FFE4, b.word(b.call(0x42EDC) + 16))
                    if y == 72:
                        for offset in (0x94, 0x90):  # consume the two screen transition timers
                            handle = b.word(ui + offset)
                            b.call(b.word(handle + 8), handle)
                    frames.append(pixels())
                    self.assertEqual(b.uc.mem_read(settings, 1)[0], value)
                self.assertTrue(frames[0] != frames[1] and frames[0] == frames[2])

    def test_ad1200_refresh(self):
        d = "ad1200"
        for limit in (80, 90, 100):
            image = _image(d, unlock_1024=limit == 100, unlock_512=limit == 90)
            b = _Panel(d, image)
            for bank in (0, 3):
                for mode in (1, 17):
                    for value in (60, 61, 70, limit, limit + 1, 255):
                        with self.subTest(limit=limit, bank=bank, mode=mode, value=value):
                            b.set(R + 0x1FE, bank)
                            b.set(R + 0x16C, mode)
                            b.set(R + 0x15B, 2)
                            b.uc.mem_write(R + 0x1A0, bytes([30, 40, value, 50]))
                            b.call(0x68E4, 6, 58)
                            expected = 255 if value == 255 else min(value, limit)
                            self.assertEqual(b.uc.mem_read(R + 0x1A0, 4), bytes([30, 40, expected, 50]))


# (theme / scene initialization, scene switch). LVGL moves as a unit.
_COMPACT = {
    "v480s": (0x46714, 0x1D614),
    "v480c": (0x466F8, 0x1D5B0),
    "v480n": (0x45C70, 0x1C730),
    "v480f": (0x46508, 0x1D3EC),
    "v480o": (0x4593C, 0x1C87C),
    "v1midn": (0x45940, 0x1C400),
}


class _Compact(_Panel):
    def __init__(self, d, role, *, image=None, manual=False):
        if image is None:
            image = _image(d, anti_replay=True, touch_ui=True, ui_redesign=True)
        super().__init__(d, image)
        spec = load(d).SPEC
        self.ext = ext = spec.ext_sl
        self.ram = ext.ext_sram
        self.delta = ext.lv_text_font - 0x0803F5F0
        init, self.select = _COMPACT[d]
        self.call(0x81AC, end=0x827E)
        for routine in (0x39418, 0x3FA0C, 0x3FA60):
            self.lv(routine)
        self.display(self.lv(0x323E4))
        self.hook(spec.delay_us, self.skip)
        driver = self.word(self.word(self.word(F + init + 0xC4)))
        self.sample = bytes(16)
        self.hook(self.word(driver + 4), self.read_touch)
        self.uc.mem_write(0x40020010, struct.pack("<I", 0x2000))
        self.set(self.word(F + init + 0xB0), 0)
        self.set(self.word(F + init + 0xB4), 1)
        self.set(spec.settings_base + ext.lang_off, 0)
        self.set(spec.rf_cfg_base, role)
        self.set(spec.rf_cfg_base + 1, 10)
        self.uc.mem_write(ext.mode_byte_ram, bytes([2 if role == 3 and not manual else 1] + [1] * 5))
        self.uc.mem_write(ext.m_arr_ram, bytes([100, 100, 90, 80, 10, 0]))
        if manual:
            self.uc.mem_write(0x40020810, struct.pack("<I", 0x20))
            self.uc.mem_write(ext.m_arr_ram, bytes([50] * 5))
        self.call(init)
        self.advance()

    def lv(self, addr, *args):
        return self.call(addr + self.delta, *args)

    def read_touch(self, u, *_):
        u.mem_write(u.reg_read(R1), self.sample)
        self.skip(u)

    def layout(self):
        self.screen = self.lv(0x32474, 0)
        for obj in (self.screen, self.lv(0x3244E, 0), self.lv(0x3243C, 0)):
            self.lv(0x3F748, obj)

    def advance(self, steps=8, ms=75):
        for _ in range(steps):
            self.lv(0x42AE0, ms)
            self.lv(0x42B58)
            self.lv(0x43444)
            self.layout()

    def open_menu(self):
        for scene in (5, 3):  # quick controls, settings
            self.call(self.select, scene, 1)
            self.advance()
        scroll = self.word(self.ext.menu_ui_struct + self.ext.menu_cont_off)
        self.lv(0x3EEDC, scroll, 0, 0)
        self.layout()
        self.lv(0x3EEDC, scroll, self.rect(self.word(self.ram + 0x14))[1] - 4, 0)
        self.layout()

    def reveal(self, offset):
        scroll = self.word(self.ext.menu_ui_struct + self.ext.menu_cont_off)
        self.lv(0x3EEDC, scroll, 0, 0)
        self.layout()
        self.lv(0x3EEDC, scroll, self.rect(self.word(self.ram + offset))[1] - 4, 0)
        self.layout()

    def tap(self, offset):
        y = self.rect(self.word(self.ram + offset))[1] + 24
        for pressed in (0, 1, 1, 0):
            self.sample = struct.pack("<hh10xBB", 120, y, pressed, 0)
            self.advance(1, 40)
        self.advance(3, 100)


# reset end, LVGL, display, home, get display, header refresh, ALT image offset
_STUDIO = {
    "ad300proii": (0xC190, 0x2F640, 0x34130, 0x3947C, 0x2B568, 0x37C0C, 0xB0),
    "ad400proii": (0xC260, 0x2FF54, 0x34A50, 0x39F5C, 0x2BD94, 0x38560, 0x88),
    "ad600proii": (0xC190, 0x2F6D8, 0x341D4, 0x39528, 0x2B518, 0x37D08, 0x88),
    "ad600bmii": (0xC260, 0x2D128, 0x31BE4, 0x36DD0, 0x28F68, 0x35684, 0x80),
}


class NativeDisplays(unittest.TestCase):
    def test_compact_ttl_rows(self):
        for device in _COMPACT:
            with self.subTest(device=device):
                b = _Compact(device, 3)
                b.open_menu()
                for slot, title, default, active, expected in (
                    (0x130, "TTL 发射", "标准", "线性", bytes([1, 0])),
                    (0x13C, "TTL 接收", "自动", "仅标准", bytes([1, 1])),
                ):
                    b.reveal(slot)
                    title_obj, value = b.word(b.ram + slot + 4), b.word(b.ram + slot + 8)
                    self.assertEqual((b.text(title_obj), b.text(value)), (title, default))
                    self.assertLess(b.rect(title_obj)[2], b.rect(value)[0])
                    self.assertTrue(0 <= b.rect(b.word(b.ram + slot))[1] + 24 < 320)
                    b.tap(slot)
                    self.assertEqual(b.text(value), active)
                    self.assertLess(b.rect(title_obj)[2], b.rect(value)[0])
                    self.assertEqual(b.uc.mem_read(b.ram + 0x118, 2), expected)
                b.lv(0x3DA34, b.screen)
                b.render()

    def test_return_to_master_and_receiver(self):
        for device in _COMPACT:
            for role, target in ((3, 1), (4, 2)):
                with self.subTest(device=device, role=role):
                    b = _Compact(device, role)
                    for _ in range(2):
                        b.open_menu()
                        for title, value, message in ((0x1C, 0x18, "无线密钥"), (0x30, 0xC8, "抗重放"),
                                                      (0x38, 0x3C, "拍摄模式")):
                            obj = b.word(b.ram + title)
                            self.assertEqual(b.text(obj), message)
                            self.assertLess(b.rect(obj)[2], b.rect(b.word(b.ram + value))[0])
                        b.tap(0xC4)  # enable protection
                        b.tap(0x14)  # turn KEY off, keep preference
                        self.assertEqual(b.text(b.word(b.ram + 0xC8)), "已暂停")
                        b.tap(0xC4)  # clear preference for the next iteration
                        b.lv(0x3DA34, b.screen)
                        b.render()
                        b.call(b.select, target, 1)
                        b.advance()
                        for slot in (0x14, 0x34, 0xC4, 0xC8, *compact_preferences.POINTERS):
                            self.assertEqual(b.word(b.ram + slot), 0)
                        b.lv(0x3DA34, b.screen)
                        b.render()

    def test_studio_receiver_rows(self):
        entries = {"ad300proii": (0x1DA84, 0xA5), "ad400proii": (0x1DF80, 0x32),
                   "ad600proii": (0x1D9B0, 0xAA)}
        for device, (menu, cursor) in entries.items():
            end, init, driver, _, display, _, _ = _STUDIO[device]
            spec = load(device).SPEC
            e = spec.ext
            image = _image(device)
            for lang, auto, standard in ((0, "自动", "标准"), (1, "Auto", "Std")):
                with self.subTest(device=device, language=lang):
                    b = _Panel(device, image)
                    b.call(b.word(e.reset_main_lit_va), end=end)
                    b.call(init)
                    b.call(driver)
                    b.display(b.call(display), wide=True)
                    b.set(spec.settings_addr + 12, lang)
                    b.set(spec.settings_addr + spec.mask_off, 1)
                    b.set(R + cursor, 16)
                    b.call(menu)
                    b.render()
                    row, title, value = struct.unpack("<III", b.uc.mem_read(0x2001FF50, 12))
                    previous = b.word(e.menu_sb + 0x44)
                    key = b.word(e.menu_sb + 0xC4)
                    self.assertEqual((b.text(title), b.text(value)), ("TTL RX", auto))
                    self.assertLess(b.rect(previous)[3], b.rect(row)[1])
                    self.assertTrue(0 < b.rect(row)[1] < b.rect(row)[3] < 240)
                    scrolls = []
                    b.hook(e.scroll_to_view_va, lambda u, *_: scrolls.append(u.reg_read(R0)))
                    # Run the task's own clear, highlight and scroll loop
                    # across both ends of the native widget arrays.
                    small = device == "ad300proii"
                    for target in (15, 16, 0, 16):
                        b.set(R + 0x1E00E, target)
                        b.uc.reg_write(R4, e.menu_sb)
                        b.uc.reg_write(R0 + 8, R + 0x1E000)
                        b.call(e.mtask_bclr_va - 20, end=e.mtask_bclr_va + (38 if small else 56))
                    self.assertEqual(scrolls, [previous, row, b.word(e.menu_sb + 8), row])
                    # The physical forward detent must stop at 16.
                    b.set(R + cursor, 15)
                    for _ in range(2):
                        if small:
                            b.uc.reg_write(R4, R + cursor - 0x31)
                        b.call(e.dial_max_va, b.uc.mem_read(R + cursor, 1)[0], R + cursor - 0x32,
                               end={"ad300proii": 0xE2A0, "ad400proii": 0x14276, "ad600proii": 0x13E02}[device])
                        self.assertEqual(b.uc.mem_read(R + cursor, 1)[0], 16)
                    for want, saved in ((standard, 0xA5), (auto, 0)):
                        b.call(e.set_d0_va, 16, end=e.set_done_va)
                        b.call(e.menu_refresh_va)
                        b.render()
                        self.assertEqual(b.text(value), want)
                        self.assertEqual(b.text(key), "On" if lang else "开")
                        self.assertLess(b.rect(title)[2], b.rect(value)[0])
                        self.assertEqual(b.uc.mem_read(0x2001FF95, 1)[0], saved)

    def test_studio_headers(self):
        for device, (end, init, driver, home, display, refresh, alt) in _STUDIO.items():
            with self.subTest(device=device):
                b = _Panel(device, _image(device, unlock_1024=True, ui_redesign=True, anti_replay=True))
                spec = load(device).SPEC
                e = spec.ext
                b.call(b.word(e.reset_main_lit_va), end=end)
                b.call(init)
                b.call(driver)
                b.display(b.call(display), wide=True)
                b.set(e.mpwr_ram, 97)
                b.set(e.mode_ram, 1)
                b.set(spec.settings_addr + 6, 1)
                b.set(spec.settings_addr + spec.mask_off, 1)
                b.hook(e.fmtp_fn_va, lambda u, *_: setattr(b, "power", (u.reg_read(R2), u.reg_read(R3))))
                b.hook(e.href_hook_va, lambda u, *_: setattr(b, "widgets", u.reg_read(R4)))
                b.call(home)
                b.render()
                den, ev = b.power
                self.assertEqual((b.text(den), b.text(ev)), ("1024", "0.3"))
                self.assertEqual(b.rect(ev)[0] - b.rect(den)[2] - 1, 8)
                self.assertLess(b.rect(ev)[2], 296 if device == "ad300proii" else 320)
                badge = b.word(cm4_proii.EXT_RAM_TKEY_LBL)
                self.assertLess(b.rect(badge)[2], b.rect(b.word(b.widgets + 0x10))[0])
                for index in (1, 2, 5, 10, 18, 19):
                    b.set(spec.settings_addr + index, 1)
                b.set(e.mod_on_ram, 1)
                for key, alarm, label in ((1, 0, "KEY"), (2, 0, "AR"), (2, 1, "ATK")):
                    b.set(spec.settings_addr + spec.mask_off, key)
                    b.set(cm4_proii.EXT_RAM_ATK_ALARM, alarm)
                    b.call(refresh)
                    b.render()
                    self.assertEqual(b.text(badge), label)
                    self.assertLess(b.rect(badge)[2], b.rect(b.word(b.widgets + alt))[0])
                    self.assertLess(b.rect(b.word(b.widgets + 0x1C))[2], b.rect(badge)[0])
                if device == "ad600bmii":
                    # First refresh used the absent slot. Now exercise both
                    # blink paths with an actual LVGL image in that slot.
                    self.assertEqual(b.word(b.widgets + 0x20), 0)
                    icon = b.word(b.widgets + 0x10)
                    b.uc.mem_write(b.widgets + 0x20, struct.pack("<I", icon))
                    for sync, tick, hidden in ((1, 0, 0), (1, 3, 1), (1, 8, 0), (0, 0, 1)):
                        b.set(spec.settings_addr + 1, sync)
                        b.set(R + 0x141, tick)
                        b.call(refresh)
                        self.assertEqual(b.word(icon + 36) & 1, hidden)

    def test_ad200_icons(self):
        d = "ad200proii_mask"
        board = load(d)

        def glyphs(image):
            u, end = board._make_uc(image)
            out = 0x2000D000
            result = []
            for code in range(0xE697, 0xE6A9):
                u.mem_write(out, bytes(32))
                ok = board._call(u, end, board.FN_LV_GET_GLYPH_DSC,
                                 {0: 0x0806A03C, 1: out, 2: code, 3: 0})
                self.assertTrue(ok)
                dsc = bytes(u.mem_read(out, 15))
                font, _, w, h = struct.unpack_from("<IHHH", dsc)
                bitmap = board._call(u, end, board.FN_LV_GET_BITMAP_FMT, {0: font, 1: code})
                self.assertTrue(bitmap)
                result.append((dsc, bytes(u.mem_read(bitmap, (w * h + 1) // 2))))
            return result

        self.assertEqual(glyphs(_original(d)), glyphs(_image(d, unlock_1024=True, unlock_8192=True)))

    def test_ad200_receiver_row(self):
        device = "ad200proii_mask"
        for lang, auto, standard in ((0, "自动", "标准"), (1, "Auto", "Std")):
            b = _Panel(device, _image(device))
            b.call(0xC188, end=0xC248)
            for routine in (0x2DDA8, 0x3373C, 0x3377C):
                b.call(routine)
            b.display(b.call(0x28F80))
            for offset, value in ((4, 1), (16, 70), (0x93, 1), (0x95, 6), (0x9C2, 1), (0x17, 16), (0x9C0, lang)):
                b.set(R + offset, value)
            b.call(0x38FA0, end=0x38FCE)
            b.call(0x3B6EC)
            b.call(0x29084, b.word(R + 0x344))
            b.render()
            row, title, value = struct.unpack("<III", b.uc.mem_read(R + 0x1D5D0, 12))
            self.assertEqual((b.text(title), b.text(value)), ("TTL RX", auto))
            self.assertTrue(0 <= b.rect(row)[1] < b.rect(row)[3] < 240)
            for want, state in ((standard, 0xA5), (auto, 0)):
                u = b.uc
                u.reg_write(SP, b.stack - 24)
                u.mem_write(b.stack - 24, struct.pack("<6I", 0, 0, 0, 0, 0, END | 1))
                for index, arg in ((0, 0), (4, row), (5, 0), (6, R + 0x30C), (7, R + 0x40C), (8, R + 0x95)):
                    u.reg_write(R0 + index, arg)
                u.emu_start(F + 0x1888B, END, count=1_200_000)
                self.assertEqual((u.reg_read(PC), u.reg_read(SP)), (END, b.stack))
                self.assertEqual(b.text(value), want)
                self.assertLess(b.rect(title)[2], b.rect(value)[0])
                self.assertEqual(b.uc.mem_read(R + 0x1D5CD, 1)[0], state)
                self.assertEqual(b.uc.mem_read(R + 0x1AC, 2), struct.pack("<H", 400))
                self.assertEqual(b.uc.mem_read(R + 0x9C2, 1)[0], 1)

    def test_ad200_pro_ii(self):
        d = "ad200proii_mask"
        b = _Panel(d, _image(d, unlock_1024=True, unlock_8192=True))
        b.call(0xC188, end=0xC248)
        for routine in (0x2DDA8, 0x3373C, 0x3377C):
            b.call(routine)
        b.display(b.call(0x28F80))
        for offset, value in ((4, 1), (16, 70), (0x93, 1), (0x95, 6), (0x9C2, 1)):
            b.set(R + offset, value)
        b.call(0x38FA0, end=0x38FCE)
        b.call(0x3B0E8)
        b.call(0x29084, b.word(R + 0x33C))
        b.render()
        for mode in (1, 17):
            for p in (91, 100, 107, 117, 127, 130, 87):
                with self.subTest(mode=mode, power=p):
                    b.set(R + 4, mode)
                    b.set(R + 16, p)
                    b.call(0x148AC)
                    b.render()
                    num, slash, den, ev = [b.word(R + i) for i in (0x38C, 0x390, 0x384, 0x388)]
                    self.assertEqual(b.text(den), str(1 << ((p + 9) // 10)))
                    self.assertEqual(b.rect(slash)[1], b.rect(den)[1])
                    self.assertLessEqual(abs(b.rect(num)[1] - b.rect(den)[1]), 1)
                    self.assertEqual(b.rect(ev)[0] - b.rect(den)[2] - 1, 8)
                    self.assertGreaterEqual(b.rect(num)[0], 0)
                    self.assertLess(b.rect(ev)[2], 240)

    def test_round_panel(self):
        d = "luxmaster"
        b = _Panel(d, _image(d, ui_redesign=True, anti_replay=True, unlock_1024=True))
        ext = load(d).SPEC.ext_lm
        ui, ram = R + 0x39C, ext.ext_sram
        b.call(0x8188, end=0x825A)
        for routine in (0x2A150, 0x307D8, 0x30818):
            b.call(routine)
        b.display(b.call(0x23214))
        b.set(ram + 0x13, cm4_v100.PERSIST_MAGIC)
        b.set(ram + 0x10, 1)
        b.set(ram + 0xC0, 1)
        b.set(R + 0x88, 1)
        b.set(R + 0x164, 2)
        b.set(ext.m_arr_ram, 97)
        b.set(ext.multi_arr_ram, 100)
        b.call(0x352A4, end=0x352F6)
        b.call(0x39690)
        home = b.word(ui + 0x90)
        b.call(0x2331C, home)
        b.render()
        left, top, right, bottom = b.rect(b.word(ram + 4))
        self.assertLess(bottom, 36)
        for x in (left, right):
            for y in (top, bottom):
                self.assertLess((x - 120) ** 2 + (y - 120) ** 2, 120 ** 2)
        for offset in (0x10C, 0x110):
            self.assertEqual(b.rect(b.word(ui + offset))[3], b.rect(b.word(ui + 0x108))[3] - 3)

        b.set(ram + 0xC1, 1)
        b.call(0x39BBC)
        settings = b.word(ui + 0xA4)
        b.call(0x2331C, settings)
        b.call(0x2C6A0, home)  # delete outgoing screen
        b.render()
        self.assertEqual(b.word(ram + 4), 0)
        b.call(0x2FC68, b.word(b.word(ui + 0x190) + 4), 480, 0)
        b.render()
        self.assertEqual(b.text(b.word(ram + 12)), "KEY\nATK")
        for button, key, status in ((8, "ON", "ON"), (8, "OFF", "PAUSE"),
                                    (0xC4, "OFF", "OFF"), (0xC4, "ON", "ON")):
            b.call(0x27B88, b.word(ram + button), 4, 0)  # LV_EVENT_SHORT_CLICKED
            b.render()
            self.assertEqual(b.text(b.word(ram + 12)), "KEY\n" + key)
            self.assertEqual(b.text(b.word(ram + 0xC8)), "AR\n" + status)
        b.set(ext.mode_byte_ram, 1)
        b.set(R + 0x164, 3)
        b.call(0x3A988)
        b.call(0x2331C, b.word(ui + 0x94))
        b.call(0x2C6A0, settings)
        b.render()
        for slot in (8, 12, 0xC4, 0xC8):
            self.assertEqual(b.word(ram + slot), 0)
        self.assertEqual(b.rect(b.word(ui + 0x138))[3], b.rect(b.word(ui + 0x134))[3] - 3)


if __name__ == "__main__":
    unittest.main()
