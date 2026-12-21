"""Lux Master V1.02 native LVGL, preference and addressed receiver tests."""

import unittest
from functools import lru_cache
from itertools import product
from math import hypot

from families import cm4_v100 as cm
from families import lux_receiver as rx
from verify_panel_ui import R, _image, _Panel

from devices import luxmaster as m

EXT = m.SPEC.ext_lm
UI = R + 0x39C
RAM = EXT.ext_sram
PREF = RAM + rx.PREF
KEY = RAM + 0x10
AR = RAM + cm.AR_OFF_FLAG
ENERGY = R + 0x1CF
PROFILE = R + 0x16D
BLOCK = R + 0xC24
BEEP = R + 0xCB4


@lru_cache(None)
def build(ar, low=True, od=True, ui=True):
    return _image(
        "luxmaster", anti_replay=ar, unlock_1024=low, overdrive_11=od, ui_redesign=ui
    )


class Lux(_Panel):
    def __init__(self, ar=True, low=True, od=True, ui=True):
        super().__init__("luxmaster", build(ar, low, od, ui))

    def read(self, addr):
        return self.uc.mem_read(addr, 1)[0]

    def settings(self):
        self.call(0x8188, end=0x825A)
        for routine in (0x2A150, 0x307D8, 0x30818):
            self.call(routine)
        self.display(self.call(0x23214))
        self.set(R + 0x88, 1)
        self.set(R + 0x164, 2)
        self.call(0x352A4, end=0x352F6)
        self.call(0x39BBC)
        self.call(0x2331C, self.word(UI + 0xA4))
        self.render()
        self.call(0x2FC68, self.word(self.word(UI + 0x190) + 4), 480, 0)
        self.render()

    def click(self, slot):
        self.call(0x27B88, self.word(RAM + slot), 4, 0)
        self.render()

    def receive(self, op, value, group=0):
        self.call(0xDC34, group, op, value)


class LuxReceiver(unittest.TestCase):
    def circle(self, b, offset, expected):
        button, label = (b.word(RAM + offset + i) for i in (0, 4))
        self.assertEqual(b.text(label), expected)
        l, t, r, bottom = b.rect(button)
        self.assertEqual(r - l, bottom - t)
        cx, cy, radius = (l + r) / 2, (t + bottom) / 2, (r - l + 1) / 2
        self.assertLessEqual(hypot(cx - 119.5, cy - 119.5) + radius, 120)
        l, t, r, bottom = b.rect(label)
        for x, y in product((l, r), (t, bottom)):
            self.assertLessEqual(hypot(x - cx, y - cy), radius, expected)
        return b.rect(button)

    def test_page_and_lifetime(self):
        for ar, ui in product((False, True), repeat=2):
            b = Lux(ar, ui=ui)
            b.settings()
            left = self.circle(b, 8, "KEY\nOFF")
            right = self.circle(b, rx.ROW, "TTL\nAUT")
            self.assertLess(left[2], right[0])
            if ar:
                middle = self.circle(b, cm.AR_OFF_ROW, "AR\nOFF")
                self.assertLess(left[2], middle[0])
                self.assertLess(middle[2], right[0])
                b.click(cm.AR_OFF_ROW)
                b.click(8)
                self.circle(b, cm.AR_OFF_ROW, "AR\nPAUSE")
            b.set(EXT.save_flag_addr, 0)
            b.click(rx.ROW)
            self.circle(b, rx.ROW, "TTL\nSTD")
            self.assertEqual(
                (b.read(PREF), b.read(KEY), b.read(EXT.save_flag_addr)), (1, 0, 1)
            )
            if ar:
                self.assertEqual(b.read(AR), 1)
            b.click(8)
            self.assertEqual(b.read(PREF), 1)
            b.click(rx.ROW)
            self.assertEqual(b.read(PREF), 0)
            old = b.word(UI + 0xA4)
            b.set(EXT.mode_byte_ram, 1)
            b.set(R + 0x164, 3)
            b.call(0x3A988)
            b.call(0x2331C, b.word(UI + 0x94))
            b.call(0x2C6A0, old)
            b.render()
            for offset in (8, 12, rx.ROW, rx.VALUE):
                self.assertEqual(b.word(RAM + offset), 0)

    def test_storage_and_reboot(self):
        for ar in (False, True):
            p, q = Lux(ar), Lux(ar)
            for beep, key, active, pref in product((0, 1), repeat=4):
                p.set(RAM + 0x13, cm.PERSIST_MAGIC)
                p.set(BEEP, beep)
                p.set(KEY, key)
                p.set(AR, active)
                p.set(PREF, pref)
                p.call(0x9A58, BLOCK)
                record = bytes(p.uc.mem_read(BLOCK, 40))
                self.assertEqual(
                    record[24],
                    beep | (key << 7) | (int(ar and active) << 6) | (pref << 5),
                )
                q.uc.mem_write(BLOCK, record)
                q.uc.mem_write(RAM, bytes(0x118))
                q.call(0x20BA8)
                q.receive(0xE5, 0x8B)
                self.assertEqual(q.read(PREF), pref)
                self.assertEqual(q.read(RAM + cm.NTTL_PROFILE), 1 - pref)
                self.assertEqual(q.read(KEY), key)
                self.assertEqual(q.read(BEEP), beep)
                self.assertEqual(q.read(AR), int(ar and active))

    def test_legacy_erased_and_reset(self):
        for ar in (False, True):
            p = Lux(ar)
            for value in (0, 1, 0x81, 0xC0, 0xC1, 255):
                p.set(PREF, 1)
                p.set(BLOCK + 24, value)
                p.call(0x20BA8)
                self.assertEqual(p.read(PREF), 0)
            p.set(PREF, 1)
            p.set(KEY, 1)
            p.call(EXT.freset_bl_va, end=EXT.freset_bl_va + 4)
            self.assertEqual((p.read(PREF), p.read(KEY)), (0, 0))

    def test_directed_slots_transition(self):
        p = Lux()
        p.settings()
        p.set(PROFILE, 3)
        p.set(EXT.rf_rx_grp_ram, 15)
        old = bytes(range(33, 39))
        p.uc.mem_write(ENERGY, old)
        p.receive(0xE5, 0xA2, 0x50)
        self.assertEqual(p.read(RAM + cm.NTTL_OFF_STATE + 2), 0xA2)
        p.receive(0xE5, 0x9C, 4)
        self.assertEqual(p.read(PROFILE), 3)
        for i in (0, 1, 3, 5, 3):
            p.set(EXT.cur_grp_ram, i)
            p.receive(0xE5, 0xA1, 15)
            p.receive(0xE5, 0x81, 15)
            self.assertEqual(p.read(ENERGY + i), 0x81)
        p.set(ENERGY + 2, 0x72)
        p.click(rx.ROW)
        self.assertEqual(p.read(PROFILE), 3)
        self.assertEqual(p.uc.mem_read(ENERGY, 6), old[:2] + b"\x72" + old[3:])
        self.assertEqual(p.uc.mem_read(RAM + cm.NTTL_OFF_STATE, 4), bytes(4))
        for group in range(16):
            p.set(EXT.rf_rx_grp_ram, group)
            p.set(EXT.cur_grp_ram, 1)
            p.receive(0xB9, group + 50, group)
            for op in range(0xE0, 0xE7):
                p.receive(op, 0x99, group)
                p.receive(op, 0x91, 0x50)
            self.assertEqual(p.read(PROFILE), 3)
            self.assertEqual(p.read(ENERGY + 1), group + 50)
            self.assertEqual(p.uc.mem_read(RAM + cm.NTTL_OFF_STATE, 4), bytes(4))
        p.click(rx.ROW)
        p.receive(0xE5, 0x95, 15)
        p.receive(0xC0, 1, 15)
        self.assertEqual(p.read(ENERGY + 1), 0x95)
        p.receive(0xB9, 0x71, 15)
        self.assertEqual(p.read(ENERGY + 1), 0x71)
        self.assertEqual(p.read(RAM + cm.NTTL_PROFILE), 0)

    def test_layout_detection_and_mismatch(self):
        for ar, low, od, ui in product((False, True), repeat=4):
            data = build(ar, low, od, ui)
            self.assertTrue(all(ok for ok, _ in m.verify(data, 0x5261)))
        data = bytearray(build(False, False, False, False))
        self.assertFalse(all(ok for ok, _ in m.verify(bytes(data), 0x5261, {})))
        data[EXT.setting_p3_hook_va - m.BASE] ^= 1
        self.assertFalse(all(ok for ok, _ in m.verify(bytes(data), 0x5261)))

    def test_bc_all_codes(self):
        for low, od, pref in product((False, True), repeat=3):
            b = Lux(False, low, od)
            b.set(RAM + 0x13, cm.PERSIST_MAGIC)
            b.set(PREF, int(pref))
            for code in range(256):
                b.set(EXT.m_arr_ram, 0x41)
                b.receive(0xBC, code)
                expect = (
                    min(100 if low else 80, code)
                    if code <= 130
                    else 0
                    if code == 254
                    else 255
                )
                self.assertEqual(b.read(EXT.m_arr_ram), expect, (code, low, od, pref))
                self.assertEqual(b.read(RAM), int(code == 254 and od))
                self.assertEqual(b.read(PREF), int(pref))


if __name__ == "__main__":
    unittest.main()
