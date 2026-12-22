"""Exercise the stock display, touch, wheel and TX timer through the final radio buffer."""

from __future__ import annotations

import hashlib
import itertools
import struct
import unittest
from pathlib import Path

import common
import feature_catalog
from families import (
    cm4_v100,
    compact_lamps_code,
    compact_panel,
    compact_panel_code,
    compact_preferences,
    shoot_touch,
)
from verify_panel_ui import _Compact, _image, _original, _Panel

from devices import load

POLL = {
    "v480s": 0x08018210,
    "v480c": 0x080186A8,
    "v480n": 0x08017AD4,
    "v480f": 0x08018668,
    "v480o": 0x08017B58,
    "v1midn": 0x08017868,
}
STATE = compact_preferences.PANEL_STATE


class Bench(_Compact):
    def __init__(self, did, **options):
        self.spec = load(did).SPEC
        self.board = compact_panel.BOARDS[did]
        self.poll = POLL[did]
        self.slot = self.spec.ext_sl.grp_cur_base
        self.buffer = shoot_touch._LAYOUTS[did].buffer
        self.frames = []
        super().__init__(did, 3, image=_image(did, **options), manual=True)
        self.hook(self.ext.rf_tx_send_va, self.radio)
        self.mode = self.ext.mode_byte_ram + self.slot + 1
        self.power = self.ext.m_arr_ram + self.slot
        self.fec = self.board.fec + self.slot
        self.flags = self.ext.ext_sram + compact_preferences.LOW
        self.idle(2)

    def radio(self, u, *_):
        self.frames.append(tuple(u.mem_read(self.buffer, 4)))
        self.skip(u)

    def idle(self, n=1):
        self.frames.clear()
        for _ in range(n):
            self.call(self.poll)
        return self.frames.copy()

    def byte(self, a):
        return self.uc.mem_read(a, 1)[0]

    def button(self, i):
        return self.word(STATE + 16 + 4 * i)

    def caption(self, i):
        return self.text(self.button(i))

    def touch(self, x, y, down, ms=50):
        self.sample = struct.pack("<hh10xBB", x, y, down, 0)
        self.advance(1, ms)

    def tap_at(self, x, y):
        for pressed in (0, 1, 1, 0):
            self.touch(x, y, pressed)
        self.advance(2)

    def open_group(self):
        self.tap_at(24, 150 if self.slot else 63)
        if not self.word(STATE + 12):
            raise AssertionError("native group button did not open detail")
        if self.byte(STATE + 121) != self.slot:
            raise AssertionError("wrong remote selected")

    def turn(self, delta=0, down=False):
        driver = self.word(self.word(self.board.rows - 0xBD4))
        self.uc.mem_write(0x20000028, struct.pack("<i", delta))
        self.uc.mem_write(0x40020810, struct.pack("<I", 0 if down else 32))
        data = 0x20060100
        self.call(self.word(driver + 4), driver, data)
        return bytes(self.uc.mem_read(data + 12, 3))


class CompactControls(unittest.TestCase):
    def test_payloads_and_default(self):
        self.assertEqual(set(POLL), set(compact_panel.BOARDS))
        self.assertEqual(set(POLL), set(compact_preferences.LAYOUT))
        source = Path(__file__).resolve().parents[1] / "devices/v480s/controls/panel.c"
        for obj in (compact_panel_code, compact_lamps_code):
            self.assertEqual(
                hashlib.sha256(source.read_bytes()).hexdigest(), obj.SOURCE_SHA256
            )
            self.assertEqual(hashlib.sha256(obj.CODE).hexdigest(), obj.SHA256)
        self.assertNotIn(b"FLASH  ", compact_panel_code.CODE)
        self.assertIn(b"FLASH  ", compact_lamps_code.CODE)
        for did in POLL:
            options = common.normalize_options(load(did).DEVICE)
            self.assertFalse(options["led_mgr"])
            self.assertTrue(options["led_flash_mode"])

    def test_all_preferences_through_native_image(self):
        for did in POLL:
            image = _image(did)
            ram, pack, unpack, _ = compact_preferences.LAYOUT[did]
            mode = load(did).SPEC.ext_sl.mode_byte_ram
            for flags in itertools.product((0, 1), repeat=4):
                with self.subTest(device=did, settings=flags):
                    src = _Panel(did, image)
                    pg = src.word(
                        ((unpack - 8) & ~3) + 4 * src.uc.mem_read(unpack - 12, 1)[0]
                    )
                    src.set(ram + 0x13, 0x5A)
                    src.set(mode, 1)
                    src.set(mode + 7, 0x17)
                    src.uc.mem_write(ram + compact_preferences.TX, bytes(flags))
                    src.call(pack - 10, pg)
                    data = bytes(src.uc.mem_read(pg, 80))
                    self.assertEqual(
                        (data[0], data[1] & 31, data[2] & 31), (0x5A, 1, 0x17)
                    )
                    dst = _Panel(did, image)
                    dst.uc.mem_write(pg, data)
                    dst.call(unpack - 16)
                    self.assertEqual(
                        dst.uc.mem_read(ram + compact_preferences.TX, 4), bytes(flags)
                    )
                    self.assertEqual(dst.uc.mem_read(ram + 0x13, 1)[0], 0x5A)
                    self.assertEqual(dst.uc.mem_read(mode, 1)[0], 1)
                    self.assertEqual(dst.uc.mem_read(mode + 7, 1)[0], 0x17)

    def test_native_sites_and_display(self):
        for did in POLL:
            with self.subTest(device=did):
                raw = _original(did)
                info = load(did).DEVICE
                b = compact_panel.BOARDS[did]
                self.assertLess(int.from_bytes(raw[:4], "little"), STATE)
                self.assertEqual(
                    struct.unpack_from("<I", raw, b.reader - 1 - info["base"] + 0xA4)[
                        0
                    ],
                    b.lock,
                )
                p = Bench(did)
                if p.slot:
                    p.tap_at(24, 66)
                    self.assertFalse(p.word(STATE + 12))
                p.set(p.board.lock, 1)
                p.tap_at(24, 150 if p.slot else 63)
                self.assertFalse(p.word(STATE + 12))
                p.set(p.board.lock, 0)
                p.open_group()
                self.assertEqual(p.caption(5), "1/32")
                self.assertEqual(p.caption(1), "A  M")
                rects = [p.rect(p.button(i)) for i in range(16)]
                for i, (x, y, r, b) in enumerate(rects):
                    self.assertTrue(0 <= x < r < 320 and 0 <= y < b < 240)
                    for l, t, right, bottom in rects[:i]:
                        self.assertTrue(r < l or x > right or b < t or y > bottom)
                p.tap_at(292, 66)
                self.assertEqual(p.idle(), [(169, 10, 188, 49)])
                p.tap_at(100, 15)
                self.assertEqual(p.byte(p.mode), 0)
                p.set(p.fec, 0)
                for thirds, code in enumerate((3, 5, 8) if not p.slot else (2, 4, 6)):
                    p.tap_at(290, 66)
                    self.assertEqual(p.byte(p.fec), 256 - code)
                    self.assertEqual(
                        p.caption(5), "TTL +" + ("0.3", "0.7", "1.0")[thirds]
                    )
                p.tap_at(24, 15)
                self.assertFalse(p.word(STATE + 12))
                p.open_group()
                self.assertEqual(p.caption(5), "TTL +1.0")
                p.tap_at(100, 15)
                self.assertEqual(p.caption(5), "OFF")
                self.assertIn((169, 10, 188, 255), p.idle())
                p.tap_at(290, 66)
                self.assertEqual(p.byte(p.mode), 2)
                p.tap_at(100, 15)
                self.assertEqual(p.byte(p.mode), 1)

    def test_gestures_and_wheel(self):
        for did in POLL:
            with self.subTest(device=did):
                p = Bench(did)
                p.open_group()
                for x, y, pressed in [
                    (120, 64, 1),
                    (136, 64, 1),
                    (160, 64, 1),
                    (160, 64, 0),
                ]:
                    p.touch(x, y, pressed)
                self.assertEqual(p.byte(p.power), 30)
                for x, y, pressed in [
                    (120, 64, 1),
                    (146, 96, 1),
                    (150, 130, 1),
                    (150, 130, 0),
                ]:
                    p.touch(x, y, pressed)
                self.assertEqual(p.byte(p.power), 30)
                self.assertEqual(p.byte(p.mode), 1)
                p.touch(120, 64, 1)
                p.advance(10, 100)
                p.touch(120, 64, 0)
                self.assertEqual(p.byte(p.mode), 1)
                self.assertEqual(p.turn(down=True), bytes(3))
                self.assertEqual(p.turn(), bytes(3))
                self.assertEqual(p.turn(1), bytes(3))
                self.assertEqual(p.byte(p.power), 29)
                p.set(p.board.lock, 1)
                p.turn(-1)
                self.assertEqual(p.byte(p.power), 29)
                p.set(p.board.lock, 0)
                p.turn(-1)
                self.assertEqual(p.byte(p.power), 30)
                p.turn(down=True)
                p.turn()
                p.turn(1)
                self.assertEqual(p.byte(STATE + 120), 3)
                p.turn(down=True)
                p.turn()
                p.turn(1)
                self.assertIn((169, 10, 178, 24), p.idle())
                self.assertEqual(p.byte(p.power), 30)

    def test_lighting_and_queue_scope(self):
        for did in POLL:
            for standalone in (False, True):
                with self.subTest(device=did, standalone=standalone):
                    p = Bench(
                        did,
                        led_mgr=standalone,
                        native_ttl=not standalone,
                        touch_ui=not standalone,
                    )
                    p.open_group()
                    p.frames.clear()
                    p.tap_at(290, 165)
                    self.assertEqual(p.frames, [])
                    self.assertEqual(p.idle(), [(169, 10, 211, 1)])
                    self.assertEqual(p.idle(), [(169, 10, 214, 0)])
                    self.assertEqual(p.idle(), [(169, 10, 209, 51)])
                    p.touch(140, 163, 1)
                    p.advance(10, 100)
                    p.touch(140, 163, 0)
                    self.assertEqual(p.caption(11), "LED  PROP")
                    self.assertEqual(p.idle(3), [(169, 10, 211, 1), (169, 10, 214, 1)])
                    p.tap_at(290, 210)
                    self.assertEqual(p.idle(), [(169, 10, 216, 42)])
                    p.tap_at(130, 210)
                    p.tap_at(290, 210)
                    self.assertEqual(
                        p.idle(),
                        [(169, 10, 195, 56) if standalone else (169, 10, 216, 43)],
                    )
                    self.assertEqual(
                        p.caption(14), "FLASH  5600 K" if standalone else "CCT  4300 K"
                    )
                    p.tap_at(290, 112)
                    p.set(0x20000039, p.byte(0x20000039) | 128)
                    self.assertFalse(p.idle())
                    p.set(0x20000039, p.byte(0x20000039) & 127)
                    self.assertEqual(p.idle(), [(169, 10, 178, 24)])
                    p.tap_at(290, 165)
                    p.set(p.spec.rf_cfg_base + 1, 11)
                    self.assertFalse([f for f in p.idle(5) if f[2] in (209, 211, 214)])
                    self.assertEqual(p.byte(p.power), 50)

    def test_manual_receive_state(self):
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R2

        for did in sorted(feature_catalog.V480 | feature_catalog.V100):
            spec = load(did).SPEC
            ext = spec.ext_sl
            for od in ((False,) if did in feature_catalog.V100 else (False, True)):
                with self.subTest(device=did, od=od):
                    opts = {} if did in feature_catalog.V100 else {"overdrive_11": od}
                    u = cm4_v100._uc_create(spec, _image(did, **opts)[:spec.payload_size])
                    u.mem_write(ext.ext_sram, bytes([0, 0, 0, cm4_v100.EXT_INIT_MAGIC]))
                    u.mem_write(ext.cur_grp_ram, b"\x01")
                    u.mem_write(ext.m_arr_ram, b"\x20" * 6)
                    u.mem_write(ext.mode_byte_ram + 1, b"\x01")
                    for code, value, flag in ((0, 0, 0), (254, 0 if od else 255, od),
                                              (255, 255, 0), (254, 0 if od else 255, od),
                                              (17, 17, 0), (130, 255, 0), (131, 255, 0)):
                        u.reg_write(UC_ARM_REG_R2, code)
                        u.emu_start(ext.rf_rx_m_va | 1, ext.rf_rx_m_done_va, count=2000)
                        self.assertEqual(u.reg_read(UC_ARM_REG_PC), ext.rf_rx_m_done_va)
                        self.assertEqual(u.mem_read(ext.m_arr_ram + 1, 1)[0], value)
                        self.assertEqual(u.mem_read(ext.ext_sram, 1)[0], flag)
                        self.assertEqual(u.mem_read(ext.mode_byte_ram + 1, 1)[0], 1)
                        if od and value == 0:
                            u.reg_write(UC_ARM_REG_LR, cm4_v100.UC_SENTINEL | 1)
                            u.emu_start(ext.m_lookup_va | 1, cm4_v100.UC_SENTINEL, count=3000)
                            self.assertEqual(u.reg_read(UC_ARM_REG_PC), cm4_v100.UC_SENTINEL)
                            self.assertEqual(u.reg_read(UC_ARM_REG_R0), cm4_v100.OD11_PULSE_SL if flag else 4500)

    def test_output_policy(self):
        for did in POLL:
            with self.subTest(device=did):
                p = Bench(did)
                p.open_group()
                self.assertEqual(p.word(p.flags) & 0xFFFF, 0)
                p.set(p.power, 80)
                p.tap_at(24, 66)
                self.assertEqual(p.byte(p.power), 80)
                self.assertEqual(p.call(p.ext.step_pwr_va, 1, 77, 10), 80)
                p.tap_at(191, 18)
                p.tap_at(24, 66)
                self.assertEqual(p.idle(2), [(169, 10, 188, 81)])
                self.assertEqual(p.call(p.ext.step_pwr_va, 1, 77, 10), 87)
                p.set(p.power, 100)
                self.assertEqual(p.idle(), [(169, 10, 188, 100)])
                p.tap_at(279, 18)
                self.assertEqual(p.word(p.flags) & 0xFFFF, 257)
                p.tap_at(192, 18)
                self.assertEqual(p.word(p.flags) & 0xFFFF, 256)
                self.assertEqual(p.caption(5), "HOLD")
                self.assertIn((169, 10, 188, 255), p.idle(2))
                self.assertEqual(p.byte(p.power), 100)
                p.tap_at(291, 66)
                self.assertIn((169, 10, 188, 80), p.idle())
                p.set(p.power, 1)
                p.tap_at(292, 66)
                self.assertEqual(p.idle(), [(169, 10, 188, 0)])
                p.tap_at(292, 66)
                self.assertEqual(p.idle(2), [(169, 10, 188, 254)])
                p.tap_at(279, 18)
                self.assertEqual(p.word(p.flags) & 0xFFFF, 0)
                self.assertEqual(p.caption(5), "HOLD")
                self.assertIn((169, 10, 188, 255), p.idle(2))
                p.tap_at(27, 66)
                self.assertEqual(
                    [f for f in p.idle(2) if f[2] == 188], [(169, 10, 188, 0)]
                )
                p.tap_at(292, 66)
                self.assertFalse(p.idle(2))
                p.set(p.power, 90)
                self.assertIn((169, 10, 188, 255), p.idle())
                self.assertEqual(p.byte(p.mode), 2)

    def test_omitted_controls_and_legacy_modes(self):
        for did in POLL:
            with self.subTest(device=did):
                p = Bench(
                    did,
                    unlock_1024=False,
                    overdrive_11=False,
                    ui_redesign=False,
                    led_flash_mode=False,
                )
                p.open_group()
                self.assertFalse(p.button(2) or p.button(3))
                p.tap_at(295, 165)
                self.assertIn((169, 10, 209, 51), p.idle(4))
                p.tap_at(24, 15)
                p.set(p.ext.mode_byte_ram, 2)
                p.tap_at(24, 150 if p.slot else 63)
                self.assertFalse(p.word(STATE + 12))


if __name__ == "__main__":
    unittest.main()
