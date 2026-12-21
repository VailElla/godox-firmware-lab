"""Touch, native settings, RF, camera SPI and TCM replay for the five X3 Pro builds."""

from __future__ import annotations

import hashlib
import struct
import sys
import unittest
from pathlib import Path

from families import x3pro_panel as panel
from families.shoot_x3 import _clock
from families.x3pro_family import FORCE_SAVE_RAM, SHADOW_RAM
from families.x3pro_panel_code import CODE, ENTRIES, SHA256, SOURCE_SHA256
from unicorn.arm_const import UC_ARM_REG_R0
from verify_hss import GROUP_SEND, _byte, _original, _put, _shoe, _Transmitter
from x3pro_native_ttl import TTL_PROTO_RAM

from devices import load

ROOT = Path(__file__).resolve().parents[1]
SAVED = panel.SAVED
STATE = panel.STATE
READY = 0x96, 0x4B
DISABLED = 0x69, 0xB4


def build(d, **opts):
    return load(d).apply(_original(d), 0x5261, options={"min_power": "8192", **opts})[0]


def call(tx, fn, *args):
    for i, num in enumerate(args):
        tx.u.reg_write(UC_ARM_REG_R0 + i, num & 0xFFFFFFFF)
    tx.call(fn, args[0] if args else 0)
    return tx.u.reg_read(UC_ARM_REG_R0)


def group(tx, i, v, enabled=0xC0, mode=0, fec=30):
    tx.u.mem_write(
        tx.native.g_groups + 10 * i,
        bytes([mode, v, fec, enabled, 40, 0, 50, 1, 42, 56]),
    )


def set_limits(tx, low, boost):
    _put(tx.u, tx.native.g_sys_cfg + 1, 130)
    _put(tx.u, tx.native.g_sys_cfg + 2, 1)
    tx.u.mem_write(SAVED, bytes(DISABLED))
    for button, yes in ((1, low), (2, boost)):
        if yes:
            tx.call(ENTRIES["panel_toggle"], button)


def prepare(tx, high):
    n = tx.native
    tx.u.mem_write(n.tcm_en_base_ram, bytes([0, 0, 0, 1]))
    _put(tx.u, n.g_sys_cfg + 1, 130)
    _put(tx.u, n.g_sys_cfg + 2, 1)
    tx.fifo.clear()
    tx.feed(_shoe(tx.id, tx.image, _byte(tx.u, TTL_PROTO_RAM), high, 1))


class Panel(unittest.TestCase):
    def test_source(self):
        folder = ROOT / "devices/x3pros/controls"
        source = b"".join((folder / f).read_bytes() for f in ("panel.c", "screen.h"))
        self.assertEqual(hashlib.sha256(source).hexdigest(), SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(CODE).hexdigest(), SHA256)
        self.assertLessEqual(panel.START + len(CODE), panel.END)
        self.assertEqual(SAVED, SHADOW_RAM + 218)

    def test_touch_step_damage_and_gesture(self):
        sys.path.insert(0, str(ROOT / "devices/x3pros/group_controls"))
        from board import Board

        class Step(Board):
            def call(self, entry, *args, **kwargs):
                e = self.spec.extras
                if entry == self.hw.view_ctor:
                    entry = e.step_5a + 0x12E
                elif entry == self.hw.presenter_ctor:
                    entry = e.step_5a - 0x5E
                return super().call(entry, *args, **kwargs)

        for d in panel.SITES:
            with self.subTest(d=d):
                q = Step(build(d, group_controls=True), device=d, power=130)
                q.tick(16)
                q.damage()
                old = q.frame()
                q.tap(114, 560)
                self.assertEqual(
                    tuple(q.cpu.mem_read(SAVED, 2)), (READY[0], DISABLED[1])
                )
                self.assertEqual(q.read(FORCE_SAVE_RAM), 1)
                damage = q.damage()
                self.assertTrue(damage)
                for clip in damage:
                    q.draw(clip)
                quick = q.pixels()
                new = q.frame()
                self.assertEqual(quick, q.pixels())
                self.assertEqual(
                    old.crop((0, 0, 480, 512)).tobytes(),
                    new.crop((0, 0, 480, 512)).tobytes(),
                )
                self.assertNotEqual(
                    old.crop((12, 523, 234, 617)).tobytes(),
                    new.crop((12, 523, 234, 617)).tobytes(),
                )
                q.swipe(105, 555, 250, 0)
                self.assertEqual(
                    tuple(q.cpu.mem_read(SAVED, 2)), (READY[0], DISABLED[1])
                )
                q.tap(361, 566)
                self.assertEqual(tuple(q.cpu.mem_read(SAVED, 2)), READY)
                q.set_group(0, (0, 130, 30, 0xC0, 40, 0, 50, 1, 42, 56))
                q.swipe(110, 320, 0, 228, ticks=True)
                q.tick(48)
                self.assertEqual(q.read(q.spec.extras.g_sys_cfg + 1), 100)
                self.assertEqual(q.group(0)[1:4], bytes([130, 30, 0x80]))
                self.assertEqual(tuple(q.cpu.mem_read(SAVED, 2)), READY)
                q.set_group(1, (0, 254, 30, 0xC0, 40, 0, 50, 1, 42, 56))
                q.tap(362, 545)
                self.assertEqual(q.group(1)[1:4], bytes([254, 30, 0x80]))
                q.tap(362, 545)
                self.assertEqual(q.group(1)[3], 0x80)

    def test_settings_round_trip_and_corruption(self):
        for d in panel.SITES:
            with self.subTest(d=d):
                image = build(d)
                cfg = load(d).SPEC.extras
                for flags in range(8):
                    tx = _Transmitter(d, image)
                    tx.call(ENTRIES["panel_reset"])
                    self.assertEqual(tuple(tx.u.mem_read(SAVED, 2)), DISABLED)
                    set_limits(tx, flags & 1, flags & 2)
                    _put(tx.u, TTL_PROTO_RAM, int(bool(flags & 4)))
                    wanted = bytes(
                        READY[i] if flags & (1 << i) else DISABLED[i] for i in range(2)
                    )
                    group(tx, 0, 130)
                    group(tx, 1, 254)
                    tx.call(cfg.unpack_settings - 0x2E4)  # native pack
                    record = bytes(tx.u.mem_read(SHADOW_RAM, 224))
                    self.assertEqual(record[218:220], wanted)
                    self.assertEqual(record[216], 0x5A)
                    for damaged in (-1, 0, 1):
                        fresh = _Transmitter(d, image)
                        u = fresh.u
                        u.mem_write(SHADOW_RAM, record)
                        if damaged >= 0:
                            _put(u, SAVED + damaged, 255)
                        fresh.call(ENTRIES["panel_boot"])
                        actual = tuple(u.mem_read(SAVED, 2))
                        self.assertEqual(
                            actual,
                            tuple(
                                DISABLED[i] if i == damaged else wanted[i]
                                for i in (0, 1)
                            ),
                        )
                        self.assertEqual(_byte(u, TTL_PROTO_RAM), int(bool(flags & 4)))
                        for j, v in enumerate((130, 254)):
                            g = cfg.g_groups + 10 * j
                            self.assertEqual(_byte(u, g + 1), v)
                            self.assertEqual(
                                _byte(u, g + 3), 0xC0 if actual[j] == READY[j] else 0x80
                            )
                        fresh.call(ENTRIES["panel_reset"])
                        self.assertEqual(_byte(u, TTL_PROTO_RAM), 0)
                        self.assertEqual(tuple(u.mem_read(SAVED, 2)), DISABLED)

    def test_power_boundaries_and_radio(self):
        for d in panel.SITES:
            image = build(d)
            for flags in range(4):
                with self.subTest(d=d, flags=flags):
                    tx = _Transmitter(d, image)
                    u = tx.u
                    set_limits(tx, flags & 1, flags & 2)
                    g = tx.native.g_groups
                    floor = 130 if flags & 1 else 90
                    for v in (0, 70, 90, 91, 130, 131, 253, 254, 255):
                        group(tx, 0, v)
                        want = v if v <= floor or v == 254 and flags & 2 else 255
                        tx.fifo.clear()
                        tx.call(GROUP_SEND[d])
                        self.assertIn(bytes([0xA9, 10, 0xBC, want]), tx.fifo)
                        _put(u, tx.s.rf_head_ram, 0)
                        call(tx, tx.s.rf_enq, 0xA9, 10, 0xBC, v)
                        self.assertEqual(
                            u.mem_read(tx.s.rf_fifo, 4), bytes([0xA9, 10, 0xBC, want])
                        )
                    for v, delta, want in (
                        (0, 1, 254 if flags & 2 else 0),
                        (1, 1, 0),
                        (254, -1, 0),
                        (floor, -1, floor),
                        (floor - 1, -1, floor),
                    ):
                        group(tx, 0, v)
                        call(tx, ENTRIES["panel_adjust"], 0, delta)
                        self.assertEqual(_byte(u, g + 1), want)
                    for sign, edge in ((1, 254 if flags & 2 else 0), (-1, floor)):
                        group(tx, 0, 40)
                        group(tx, 15, edge)
                        call(tx, ENTRIES["panel_all"], sign)
                        self.assertEqual(_byte(u, g + 1), 40)
                        group(tx, 15, edge, 0x80)
                        call(tx, ENTRIES["panel_all"], sign)
                        self.assertEqual(_byte(u, g + 1), 40 - sign)
                    group(tx, 0, 28)
                    call(tx, tx.s.extras.sgp_cmp - 92, 0x20021000, 0, 1, 130)
                    self.assertEqual(_byte(u, g + 1), 130 if flags & 1 else 28)
                    call(tx, tx.s.extras.sgp_cmp - 92, 0x20021000, 0, 1, 254)
                    self.assertEqual(
                        _byte(u, g + 1), 254 if flags & 2 else 130 if flags & 1 else 28
                    )

    def test_tcm_uses_the_shot(self):
        for d in panel.SITES:
            image = build(d)
            for lin in (0, 1):
                for high in (0, 1):
                    with self.subTest(d=d, lin=lin, hss=high):
                        tx = _Transmitter(d, image, lin, 1)
                        tx.image = image
                        n, u = tx.native, tx.u
                        set_limits(tx, 1, 0)
                        count = 3 if d == "x3pron" else 5
                        for i in range(count):
                            group(tx, i, 29, mode=1, fec=26 + 2 * i)
                        u.mem_write(_clock(d), struct.pack("<I", 0xFFFFFFF1))
                        prepare(tx, high)
                        self.assertEqual(_byte(u, STATE + 47), 0)
                        samples = {
                            p[1] - 10: p[3]
                            for p in tx.fifo
                            if len(p) == 4
                            and p[2] == (0xE5 if lin else 0xB9)
                            and 10 <= p[1] < 10 + count
                        }
                        self.assertEqual(len(samples), count)
                        u.mem_write(_clock(d), struct.pack("<I", 2))
                        tx.fire()
                        self.assertEqual(_byte(u, STATE + 47), (1 << count) - 1)
                        for i, v in samples.items():
                            g = n.g_groups + 10 * i
                            _put(u, n.tcm_en_base_ram, high)
                            calibrated = call(tx, n.tcm_conv_fn, v, i)
                            if lin:
                                self.assertEqual(
                                    calibrated,
                                    min(130, max(0, ((192 - v) * 10 + 4) // 8)),
                                )
                            _put(u, n.tcm_en_base_ram, 0)
                            _put(u, g, 0)
                            # An unrelated change to the legacy scratch buffer
                            # must not replace the completed command.
                            u.mem_write(n.tcm_buf_ram + 2 * i, b"\x01\x00")
                            tx.call(n.tcm_caller_fn, i)
                            self.assertEqual(_byte(u, g + 1), calibrated)
                            self.assertEqual(_byte(u, n.tcm_en_base_ram), 0)
                            _put(u, g + 1, 19)
                            tx.call(n.tcm_caller_fn, i)
                            self.assertEqual(_byte(u, g + 1), 19)
                        self.assertEqual(_byte(u, STATE + 47), 0)

    def test_no_tcm_after_change_or_cancel(self):
        for d in panel.SITES:
            image = build(d)
            for event in (
                "cancel",
                "expired",
                "mute",
                "protocol",
                "fec",
                "other",
                "hss",
                "setting",
                "off",
                "radio",
                "reset",
            ):
                with self.subTest(d=d, event=event):
                    tx = _Transmitter(d, image, 1, 1)
                    tx.image = image
                    n, u = tx.native, tx.u
                    prepare(tx, 0)
                    if event == "expired":
                        u.mem_write(_clock(d), struct.pack("<I", 251))
                    if event == "mute":
                        _put(u, n.rf_mute_ram, 1)
                    if event == "radio":
                        tx.call(n.send_short_fn, 25)
                    elif event != "cancel":
                        tx.fire()
                    if event == "protocol":
                        _put(u, TTL_PROTO_RAM, 0)
                    if event == "fec":
                        _put(u, n.g_groups + 2, 40)
                    if event == "hss":
                        _put(u, n.rx_hss_ram, 1)
                    if event == "setting":
                        _put(u, n.tcm_en_base_ram, 1)
                    if event == "off":
                        _put(u, n.g_groups + 3, 0x80)
                    if event == "reset":
                        tx.call(ENTRIES["panel_reset"])
                    index = int(event == "other")
                    g = n.g_groups + index * 10
                    _put(u, g, 0)
                    _put(u, g + 1, 13)
                    tx.call(n.tcm_caller_fn, index)
                    self.assertEqual(_byte(u, g + 1), 13)

    def test_static_verifier(self):
        for d in panel.SITES:
            with self.subTest(d=d):
                m = load(d)
                for options in (
                    {},
                    {"group_controls": True, "native_ttl": False, "touch_ui": False},
                    {
                        "anti_replay": False,
                        "overdrive_level": "off",
                        "min_power": "stock",
                    },
                ):
                    data = m.apply(_original(d), 0x5261, options=options)[0]
                    checks = m.verify(data, 0x5261)
                    self.assertTrue(
                        all(ok for ok, _ in checks),
                        [msg for ok, msg in checks if not ok],
                    )
                for address in (
                    panel.START,
                    panel.PROFILE + 52,
                    m.SPEC.tx4,
                    m.SPEC.rf_enq,
                ):
                    changed = bytearray(data)
                    changed[address - m.SPEC.base] ^= 1
                    self.assertFalse(
                        all(ok for ok, _ in m.verify(bytes(changed), 0x5261))
                    )


if __name__ == "__main__":
    unittest.main()
