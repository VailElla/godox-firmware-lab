"""Execute X3 settings, LCD and radio callbacks with local, pinned input images."""

from __future__ import annotations

import struct
import unittest

from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R9, UC_ARM_REG_SP,
)

import x3_preset
from devices import load
from families import x3_controls
from verify_panel_ui import END, _Panel, _image

DEVICES = ("x3s", "x3c", "x3o", "x3n", "x3f", "x3l")
DELTA = {"x3c": 0x118, "x3o": -0x44, "x3l": 0x60}
CARD = {"x3c": 0x20041B1C, "x3o": 0x20041B14}
VISIBLE = (0, 1, 2, 3, 4, 5, 7, 8, 9)
SWITCHES = 0x2005FD90


def profile(device):
    module = load(device)
    return module.UI_SPEC if device in ("x3s", "x3c") else module.SPEC


class X3(_Panel):
    def __init__(self, device, **options):
        self.image = _image(device, **options)
        super().__init__(device, self.image)
        self.device = device
        self.spec = s = profile(device)
        self.delta = delta = DELTA.get(device, 0)
        self.cards = CARD.get(device, 0x20041B18)
        self.encoder = 0x2000046C if device == "x3o" else 0x20000470
        self.pack = 0x6C90 if device in ("x3c", "x3o") else 0x6C94
        self.call(0x4A0C, end=0x4AD8)  # startup scatter loader
        self.call(0x2C80C + delta)
        display = self.call(0x31920 + delta)
        self.display(display, wide=True)
        self.screen = self.word(display + 16)
        self.call(s.lv_obj_set_bg_color, self.screen, 0, 0)
        self.call(s.reset_settings)
        self.set(s.brand_mode_ram, (3, 1, 5, 2, 4, 7)[DEVICES.index(device)])

    def byte(self, address):
        return self.uc.mem_read(address, 1)[0]

    def event(self, obj, code=7):
        return self.call(0x2AC5C + self.delta, obj, code, 0)

    def open(self):
        self.call(0x5264, self.screen)
        self.render()

    def selector(self, i):
        return self.word(self.cards + 4 * i)

    def ring(self, count):
        group = self.call(0x2B4F0 + self.delta)
        self.uc.mem_write(self.encoder, struct.pack("<I", group))
        self.uc.reg_write(UC_ARM_REG_R9, self.encoder - 20)
        loop = 0x22A12 + self.delta - (12 if self.device == "x3l" else 0)
        self.call(loop - 28, end=loop + 20)
        result = []
        for _ in range(count):
            result.append(self.call(0x2B63C + self.delta, group))
            self.call(0x2B52C + self.delta, group)
        return result

    def wire(self, group, value, key=0xBC):
        # Stop at the real underlying sender, before any radio I/O.
        self.call(self.spec.send_prop, group, key, value, end=self.word(0x080F2874))
        return self.uc.reg_read(UC_ARM_REG_R2)


class Layout(unittest.TestCase):
    def test_generated_controls(self):
        for dev in DEVICES:
            spec = profile(dev)
            for end in (90, 100, 110, 120, 130):
                for od in (0, 1):
                    code, _ = x3_controls._glue(spec, end, od, 0x080EE0D4)
                    self.assertLessEqual(len(code), 0x800)
            code, _ = x3_preset.build_preset_injection(spec)
            self.assertLessEqual(len(code), 0x1000)
            self.assertEqual(code[:4], b"PR\x03\x04")
        self.assertEqual(x3_controls.GROUPS, VISIBLE)
        self.assertEqual([(v + 10) % 16 for v in VISIBLE], [10, 11, 12, 13, 14, 15, 1, 2, 3])

    def test_grid_and_controls(self):
        for dev in DEVICES:
            with self.subTest(dev=dev):
                b = X3(dev, min_power="8192", overdrive_level="1.1")
                s = b.spec
                b.open()
                palette = b.word(b.encoder + 12)
                low, od = b.word(SWITCHES), b.word(SWITCHES + 4)
                grid = [b.selector(i) for i in VISIBLE]
                self.assertEqual(b.ring(13), grid + [palette, low, od, grid[0]])
                for k, card in enumerate(grid):
                    x = 4 + 123 * (k % 3)
                    y = 48 + 111 * (k // 3)
                    self.assertEqual(b.rect(card), (x, y, x + 113, y + 102))
                    index = VISIBLE[k]
                    name = b.word(b.cards - 128 + index * 4)
                    self.assertEqual(b.text(name), "ABCDEF123"[k])
                    prior = bytes(b.uc.mem_read(s.grp_ram, 96))
                    b.event(card, 4)
                    updated = bytearray(prior)
                    updated[index * 6 + 3] ^= 0xC0
                    self.assertEqual(b.uc.mem_read(s.grp_ram, 96), updated)
                    b.event(card, 4)
                    self.assertEqual(b.uc.mem_read(s.grp_ram, 96), prior)
                for k, card in enumerate((palette, low, od)):
                    self.assertEqual(b.rect(card), (4 + 123*k, 382, 117 + 123*k, 435))
                icon = b.call(0x2EAB0 + b.delta, palette, 0)
                self.assertEqual(b.word(icon + 0x4C) & 0xFFFF, 132)
                # The palette also paints the list under the overlay.
                # Supply its native LVGL stripe and label containers.
                for i in range(16):
                    for item in (4, 8):
                        obj = b.call(0x2E2F4 + b.delta, b.screen)
                        dest = b.cards + 0x800 + 48*i + item
                        b.uc.mem_write(dest, struct.pack("<I", obj))
                b.event(palette, 4)
                self.assertEqual(b.byte(0x2000006F), 0)
                b.event(palette, 4)
                self.assertEqual(b.byte(0x2000006F), 1)
                self.assertEqual(b.word(icon + 0x4C) & 0xFFFF, 132)
                b.event(low, 4)
                self.assertEqual(b.byte(s.min_power_ram), 80)
                b.event(low)
                self.assertEqual(b.byte(s.min_power_ram), 130)
                self.assertEqual(b.call(s.power_step, 0, 1), 0)
                b.event(od)
                self.assertEqual(b.call(s.power_step, 0, 1), 254)
                b.render()

    def test_switches_and_legacy_records(self):
        for dev in DEVICES:
            for low, od in ((False, False), (False, True), (True, False), (True, True)):
                with self.subTest(dev=dev, low=low, od=od):
                    b = X3(dev, min_power="8192", overdrive_level="1.3")
                    b.open()
                    s = b.spec
                    flags = s.save_shadow_ram
                    hidden = bytes((0, 63, 30, 0xC0, 0xA0, 1))
                    for i in (6, 10, 11, 12, 13, 14, 15):
                        b.uc.mem_write(flags + 14 + i*6, hidden)
                    b.set(s.id_ram, 17)
                    b.set(s.channel_ram, 23)
                    if low:
                        b.event(b.word(SWITCHES))
                    if od:
                        b.event(b.word(SWITCHES + 4))
                    b.set(s.grp_ram + 1, 130)
                    b.set(s.grp_ram + 6 + 1, 254)
                    b.set(s.grp_ram + 6 + 3, 0xC0)
                    b.call(b.pack)
                    # Both the delayed settings comparison and full save
                    # must skip the two markers and the old hidden groups.
                    b.call(b.pack - 0x39C)
                    for i in (6, 10, 11, 12, 13, 14, 15):
                        stored = bytearray(b.uc.mem_read(flags + 14 + i*6, 6))
                        stored[5] &= 1
                        self.assertEqual(stored, hidden)
                    b.uc.mem_write(s.grp_ram, bytes(96))
                    b.call(s.boot_clamp_fn)
                    self.assertEqual([b.byte(s.channel_ram), b.byte(s.id_ram)], [23, 17])
                    self.assertEqual(b.byte(flags + 0x37), 0xB5 if low else 1)
                    self.assertEqual(b.byte(flags + 0x4F), 0xB5 if od else 1)
                    self.assertEqual(b.byte(s.min_power_ram), 130 if low else 80)
                    for i in (6, 10, 11, 12, 13, 14, 15):
                        self.assertFalse(b.byte(s.grp_ram + i*6 + 3) & 0xC0)
                    self.assertEqual(b.byte(s.grp_ram + 3) & 0x40, 64 * low)
                    self.assertEqual(b.byte(s.grp_ram + 9) & 0x40, 64 * od)
                    self.assertEqual(b.wire(10, 130), 130 if low else 255)
                    self.assertEqual(b.wire(11, 254), 254 if od else 255)
                    for key in (0xB9, 0xE5, 0xC3, 0xD8):
                        self.assertEqual(b.wire(10, 137, key), 137)
                    for group in range(16):
                        valid = group in (1, 2, 3, 10, 11, 12, 13, 14, 15)
                        self.assertEqual(b.wire(group, 0), 0 if valid else 255)
                        for value in (255, 131, 251, 253):
                            self.assertEqual(b.wire(group, value), 255)
                    b.call(s.reset_settings)
                    self.assertEqual(b.call(s.power_step, 0, 1), 0)
                    self.assertEqual(b.byte(s.min_power_ram), 80)
                    self.assertEqual(b.wire(10, 130), 255)

    def test_settings_cuts_and_damage(self):
        # Replay the native 14-record selector. Only use the byte offsets
        # from the independent, pinned image, never a generated comparator.
        for d in DEVICES:
            with self.subTest(dev=d):
                b = X3(d, min_power="8192")
                s = b.spec
                base = s.save_shadow_ram
                heads = {"x3c": 0x11312, "x3o": 0x1126E, "x3l": 0x112F6}
                entry = heads.get(d, 0x112AE)
                cfg = x3_preset._X3_PRESET_MODELS[d]
                for fn in ("flash_unlock", "flash_lock"):
                    b.hook(cfg[fn], b.skip)
                b.set(s.channel_ram, 27)
                b.call(b.pack)
                records = []
                for i in range(4):
                    data = bytearray(b.uc.mem_read(base, 138))
                    data[0x37] = 0xB5 if i & 1 else 1
                    data[0x4F] = 0xB4 if i & 2 else 0
                    data[0x7A] = 130 if i & 1 else 80
                    data[5] = 40 + i
                    self.assertEqual(data[135], 0x5A)
                    records.append(bytes(data))
                # The last two bytes follow the native valid-record
                # marker. All policy fields have already committed.
                b.uc.mem_write(0x080F7800, b"\xff" * 2048)
                for old in records:
                    b.uc.mem_write(0x080F7800 + 12 * 138, old)
                    for new in records:
                        for n in range(139):
                            b.uc.mem_write(0x080F7800 + 13 * 138, new[:n] + b"\xff" * (138-n))
                            b.uc.reg_write(UC_ARM_REG_R5, s.save_flag_ram)
                            b.uc.reg_write(UC_ARM_REG_R6, 1)
                            b.call(entry, end=entry + 36)
                            want = new if n >= 136 else old
                            self.assertEqual(b.uc.mem_read(base, 136), want[:136])
                for i, record in enumerate(records):
                    for address in (0x37, 0x4F):
                        for bit in range(1, 8):
                            damaged = bytearray(record)
                            damaged[address] ^= 1 << bit
                            b.uc.mem_write(base, bytes(damaged))
                            b.call(s.boot_clamp_fn)
                            self.assertEqual(b.byte(s.channel_ram), 27)
                            self.assertEqual(b.byte(s.id_ram), 40 + i)
                            self.assertEqual(b.call(s.power_step, 0, 1),
                                             254 if i & 2 and address != 0x4F else 0)
                            self.assertEqual(b.wire(10, 130),
                                             130 if i & 1 and address != 0x37 else 255)

    def test_range_steps_and_build_gates(self):
        for dev in DEVICES:
            for profile, limit, od in (("stock", 90, False), ("1024", 100, True), ("8192", 130, True)):
                with self.subTest(dev=dev, limit=limit):
                    b = X3(dev, min_power=profile, overdrive_level="1.1" if od else "off")
                    b.open()
                    s = b.spec
                    self.assertEqual(bool(b.word(SWITCHES)), limit > 90)
                    self.assertEqual(bool(b.word(SWITCHES + 4)), od)
                    if od:
                        b.event(b.word(SWITCHES + 4))
                    if limit > 90:
                        b.event(b.word(SWITCHES))
                    else:
                        b.set(s.min_power_ram, 90)
                    for step in (0, 1):
                        b.set(s.step_mode_ram, step)
                        rail = list(range(limit, -1, -1))
                        if step:
                            rail = [n for n in rail if n % 10 in (0, 3, 7)]
                        if od:
                            rail.append(254)
                        self.assertEqual(b.call(s.bar_max), len(rail) - 1)
                        for i, p in enumerate(rail):
                            self.assertEqual(b.call(s.slider_val2pwr, i), p)
                            self.assertEqual(b.call(s.bar_pos, p), i)
                            self.assertEqual(b.call(s.power_step, p, 1), rail[min(i+1, len(rail)-1)])
                            self.assertEqual(b.call(s.power_step, p, -1), rail[max(i-1, 0)])
                        self.assertEqual(b.call(s.power_step, 255, 1), 255)
                    if od:
                        b.set(s.grp_ram + 1, limit)
                        b.event(b.word(SWITCHES))
                        self.assertEqual(b.byte(s.grp_ram + 1), limit)
                        self.assertEqual(b.byte(s.grp_ram + 3) & 0xC0, 0x80)
                        b.event(b.word(SWITCHES))
                        self.assertEqual(b.byte(s.grp_ram + 3) & 0xC0, 0x80)

    def test_three_visible_rows(self):
        for d in DEVICES:
            with self.subTest(dev=d):
                b = X3(d)
                s, u = b.spec, b.uc
                b.call(0x3196C + b.delta)
                b.set(0x200003B0 if d == "x3o" else 0x200003B4, 1)
                group = b.call(0x2B4F0 + b.delta)
                u.mem_write(b.encoder, struct.pack("<I", group))
                for i in VISIBLE:
                    b.set(s.grp_ram + 6*i + 3, 0xC0)
                    b.set(s.grp_ram + 6*i + 1, 7 * (i+1))
                before = bytes(u.mem_read(s.grp_ram, 96))
                u.reg_write(UC_ARM_REG_R0, 0)
                u.reg_write(UC_ARM_REG_LR, END | 1)
                u.reg_write(UC_ARM_REG_SP, b.stack)
                entry = x3_preset._X3_PRESET_MODELS[d]["ret_main"]
                u.emu_start(entry | 1, END, count=120_000_000)
                self.assertEqual(u.reg_read(UC_ARM_REG_PC), END)
                self.assertEqual(u.reg_read(UC_ARM_REG_SP), b.stack)
                b.render()
                rows = [b.word(b.cards + 0x800 + 48*i) for i in VISIBLE]
                parent = b.word(rows[0] + 4)
                self.assertEqual(b.rect(parent), (0, 39, 367, 350))
                for first in (3, 6, 3, 0):
                    b.call(0x31104 + b.delta, parent, 104*first, 0)
                    b.render()
                    for j in range(3):
                        self.assertEqual(b.rect(rows[first+j]), (4, 39 + j*104, 363, 138 + j*104))
                    self.assertEqual(bytes(u.mem_read(s.grp_ram, 96)), before)

    def test_detail_drag_and_queue(self):
        from itertools import product
        for d, led in product(DEVICES, (False, True)):
            with self.subTest(dev=d, led_mgr=led):
                b = X3(d, led_mgr=led)
                s, u = b.spec, b.uc
                offset = -4 if d == "x3o" else 0
                cfg = x3_preset._X3_PRESET_MODELS[d]
                b.call(0x3196C + b.delta)
                b.set(0x200003B4 + offset, 1)
                pointer = b.word(0x200003CC + offset)
                group = b.call(0x2B4F0 + b.delta)
                u.mem_write(b.encoder, struct.pack("<I", group))
                idx, wire = 7, 1  # first numeric group
                address = 0x2005FDD0
                b.set(s.grp_ram + idx*6 + 3, 0xC0)
                before = bytes(u.mem_read(s.grp_ram, 96))
                entry = 0xD4A4 + {"x3o": -52, "x3c": 96, "x3l": 72}.get(d, 0)
                b.call(entry, b.screen, idx)
                b.set(0x200003E4 + offset, idx+1)
                b.render()
                zoom, cct = b.word(address + 24), b.word(address + 28)
                self.assertEqual(b.rect(zoom), (14, 352, 179 if led else 353, 401))
                if led:
                    self.assertEqual(b.rect(cct), (188, 352, 353, 401))
                else:
                    self.assertEqual(cct, 0)
                u.mem_write(0x20000290 + offset, struct.pack("<I", pointer))

                def touch(obj, code, x, y=370):
                    u.mem_write(pointer + 8, struct.pack("<ii", x, y))
                    b.event(obj, code)

                for cancel in (3, 5, 9, 12, 15):
                    touch(zoom, 1, 18)
                    touch(zoom, 2, 172)
                    touch(zoom, cancel, 175)
                    touch(zoom, 8, 175)
                    self.assertEqual(b.word(address + 20), 0)
                touch(zoom, 1, 18)
                touch(zoom, 2, 172, 405)
                touch(zoom, 8, 172)
                self.assertEqual(b.word(address + 20), 0)
                touch(zoom, 1, 18)
                touch(zoom, 2, 181)
                if led:
                    touch(cct, 2, 325)
                touch(zoom, 8, 181)
                self.assertEqual(b.byte(address + idx), 200)
                self.assertEqual(b.byte(address + idx + 10), 0)
                if led:
                    touch(cct, 1, 340)
                    touch(cct, 2, 194)
                    touch(cct, 8, 194)
                    self.assertEqual(b.byte(address + idx + 10), 28)
                    self.assertEqual(b.word(address + 20), 0x00800080)
                else:
                    self.assertEqual(b.word(address + 20), 0x80)
                    # A job left by a previous session must not trigger a D8 packet.
                    b.set(address + 22, 0x80)
                    b.set(address + idx + 10, 56)
                self.assertEqual(bytes(u.mem_read(s.grp_ram, 96)), before)
                self.assertEqual(b.byte(0x20000062), 24)
                u.mem_write(0x20000290 + offset, bytes(4))
                packets = []

                def frame(cpu, *_):
                    packets.append(tuple(cpu.reg_read(r) for r in (
                        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)))
                    b.skip(cpu)

                b.hook(b.word(0x080F2874), frame)
                tick = 0x20000310 + offset

                def poll(t):
                    u.mem_write(tick, struct.pack("<I", t))
                    b.call(cfg["rf_diff_sync"])

                b.set(s.prearm_flag_ram, 1)
                poll(500)
                self.assertFalse(packets)
                b.set(s.prearm_flag_ram, 0)
                poll(505)
                poll(506)
                self.assertEqual(packets, [(wire, 0xB2, 200)])
                poll(510)
                self.assertEqual(packets, [(wire, 0xB2, 200)] + [(wire, 0xD8, 28)] * led)
                self.assertEqual(b.word(address + 20), 0 if led else 0x800000)
                self.assertEqual(bytes(u.mem_read(s.grp_ram, 96)), before)
                b.render()

    def test_completed_group_meter(self):
        from verify_shoot import _Radio

        # Known inputs to the native B9 conversion at TCM head setting 1.
        standard = {"x3s": 70, "x3n": 80, "x3c": 80, "x3f": 62, "x3l": 63, "x3o": 65}
        for d in DEVICES:
            image = _image(d, min_power="8192")
            for direct in (0, 1):
                for hs in (0, 1):
                    for change in ("none", "cancel", "blocked", "sync", "protocol", "fec", "late"):
                        with self.subTest(dev=d, linear=direct, hss=hs, change=change):
                            radio = _Radio(d, image, direct)
                            u, s = radio.u, radio.s
                            radio.choose(0)
                            u.mem_write(s.grp_ram, bytes([1, 53, 30, 192, 178, 0]) * 2)
                            u.mem_write(0x2000006B, b"\1")
                            u.mem_write(s.min_power_ram, b"\x82")
                            u.mem_write(s.step_mode_ram, b"\0")
                            u.mem_write(s.save_shadow_ram + 0x37, b"\xb4")
                            frames = radio.feed(radio.photo(hs))
                            key = 0xE5 if direct else 0xB9
                            values = {g: v for g, k, v in frames if k == key}
                            self.assertIn(10, values)
                            self.assertIn(11, values)
                            if change == "late":
                                clock = 0x2000030C if d == "x3o" else 0x20000310
                                u.mem_write(clock, struct.pack("<I", 251))
                            if change == "blocked":
                                u.mem_write(0x20000022, b"\1")
                            if change != "cancel":
                                radio.call(s.hotshoe_fire, 0)
                            if change == "sync":
                                pos = {"x3o": 13, "x3c": 15}.get(d, 14)
                                u.mem_write(0x200000A0 + pos, bytes([hs ^ 1]))
                            if change == "protocol":
                                u.mem_write(s.save_shadow_ram + 0x6F, bytes([direct ^ 1]))
                            if change == "fec":
                                u.mem_write(s.grp_ram + 2, bytes([21]))
                            event = 0x20029000
                            table = CARD.get(d, 0x20041B18) + 0xA0
                            for i in (0, 1):
                                u.mem_write(table + i*116, struct.pack("<I", 0x123456 + i))
                                u.mem_write(event, struct.pack("<IIII", 0, 0, 4, 0x123456 + i))
                                radio.call(s.hotshoe_fire + 0x2700, event)
                                entry = bytes(u.mem_read(s.grp_ram + 6*i, 2))
                                want = 53
                                if change == "none" or (change == "fec" and i):
                                    if direct:
                                        want = max(0, min(130, ((192 - values[10+i]) * 10 + 4) // 8))
                                    else:
                                        self.assertEqual(values[10+i], 51)
                                        want = standard[d]
                                self.assertEqual(entry, bytes([0, want]))

    def test_preset_writes(self):
        for dev in DEVICES:
            for led in (False, True):
                with self.subTest(dev=dev, lighting=led):
                    from families import x3_detail_code, x3_zoom_code, x3_scene_code, x3_plain_scene_code
                    b = X3(dev, preset=True, led_mgr=led)
                    for module in (x3_detail_code, x3_scene_code):
                        self.assertEqual(module.CODE in b.image, led)
                    for module in (x3_zoom_code, x3_plain_scene_code):
                        self.assertEqual(module.CODE in b.image, not led)
                    checks = x3_preset.verify_preset_suite(
                        b.spec, b.image, 15 + int(led), led_mgr=led, exhaustive=True)
                    self.assertFalse([msg for ok, msg in checks if not ok])


if __name__ == "__main__":
    unittest.main()
