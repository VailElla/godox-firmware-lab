"""Unicorn checks for XPro II. Uses pinned images, never accesses hardware."""

from __future__ import annotations

import hashlib
import struct
import unittest
from pathlib import Path

from families import xpro2_panel as panel
from families.xpro2_panel import METER, PAGES, SHUTTER, SITES, STATE
from families.xpro2_panel_code import CODE, ENTRIES, SHA256, SOURCE_SHA256
from trigger_usb_hid import USB_HID_SPECS
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP
from verify_hss import _original
from verify_shoot_trigger import F, R, _cpu, _reg, _shoot

from devices import load

HEALTH = dict(
    zip(
        ("xpro2c", "xpro2f", "xpro2l", "xpro2n", "xpro2o", "xpro2s"),
        (0x241, 0x230, 0x252, 0x223, 0x222, 0x227),
        strict=True,
    )
)
END = R + 0x1E000
SCRATCH = R + 0x2400
LEGACY = F + 0x1E800

# CW, CCW, MODE, serialization after A9.
INPUTS = {
    "xpro2c": (0xDBB0, 0x6214, 0xF594, 0x13EF8),
    "xpro2f": (0xD824, 0x5F78, 0xF04C, 0x1208C),
    "xpro2l": (0xD76C, 0x6060, 0xEF68, 0x11DC0),
    "xpro2n": (0xD960, 0x6060, 0xF114, 0x121D0),
    "xpro2o": (0xD39C, 0x5F04, 0xEB9C, 0x10FD0),
    "xpro2s": (0xDAD8, 0x636C, 0xF2F0, 0x12028),
}


class Board:
    def __init__(self, device, **opts):
        self.d = device
        m = load(device)
        self.s = s = m.SPEC
        data = m.apply(
            _original(device), 0x4321, options={"min_power": "8192", **opts}
        )[0]
        self.check(len(data) == panel.size(s))
        self.u = u = _cpu()
        u.mem_write(s.base, data)
        for address, length in (
            (0x40000000, 0x40000),
            (0x48000000, 0x20000),
            (0xE000E000, 0x2000),
        ):
            u.mem_map(address, length)
        self.write(R + HEALTH[device], 123)  # healthy peripheral status at screen entry
        if device == "xpro2o":
            self.stub(F + 0x115BA, self.wait_uart)
        self.sp = int.from_bytes(data[:4], "little")
        (
            self.loads,
            self.saves,
            self.reset,
            self.packs,
            (self.boot, self.menu),
            self.steps,
            self.flash,
            (tail, _),
        ) = SITES[device]
        self.cw, self.ccw, self.mode_key, self.a9 = (F + o for o in INPUTS[device])
        self.set = F + self.loads[0] - 96
        self.refresh = F + tail - 38
        self.cur = s.xpro_cfn_cur_addr
        self.menu_state = self.cur - 2
        self.key = s.xpro_key_cur
        self.cfg = s.xpro_settings_base
        self.mode, self.power, self.fec = self.cfg - 64, self.cfg - 48, self.cfg - 32
        self.wide = s.xpro_ch_addr + 4
        self.zoom = s.xpro_unpack_dsts[1]
        self.fb = s.xpro_fb_addr
        self.tick = R + METER[device][0]
        self.dial = s.xpro_dial_addr
        self.write(PAGES, b"\xff" * 6144)
        self.write(self.mode, [1] * 16 + list(range(40, 56)) + [0] * 16)
        self.write(self.cfg - 112, [1] * 16 + [0] * 16 + list(range(20, 36)))
        self.write(self.zoom, [24] * 16)
        self.write(self.cfg, bytes(20))
        self.write(self.cfg + 4, [3, 0, 1])
        self.write(self.dial + 4, [10, 10, 10])
        self.write(STATE, [0x73, 0])
        self.writes = []
        self.radio = []
        self.fail = -1
        self.stop = False
        # Run both the erase wrapper and HAL word program unmodified.
        # Model peripheral side effects only. A status error can be
        # injected immediately before any word operation.
        self.write(0x40022010, 128)
        u.hook_add(UC_HOOK_MEM_WRITE, self.peripheral, begin=0x40022000, end=0x40022020)
        u.hook_add(UC_HOOK_MEM_WRITE, self.halfword, begin=PAGES, end=LEGACY + 2047)
        self.stub(F + self.flash[2], self.program)
        if device == "xpro2n":
            self.stub(F + 0x137B4, self.noop)
        self.stub(self.a9, self.send)
        self.stub(F + SHUTTER[self.d][0], self.noop)
        for pc in (
            s.xpro_cc_init_fn,
            s.xpro_rf_ch_fn,
            s.write_reg,
            s.sync_fn,
            s.delay_us,
            s.strobe,
            s.xpro_wt_fifo_fn,
            s.xpro_wb_fn,
        ):
            if pc:
                self.stub(pc, self.noop)

    def check(self, condition):
        if not condition:
            raise AssertionError(f"{self.d} at {self.u.reg_read(UC_ARM_REG_PC):#x}")

    def stub(self, addr, fn):
        self.u.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)

    @staticmethod
    def noop(c, *_):
        c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

    def wait_uart(self, c, *_):
        _reg(c, 0, 0)
        self.noop(c)

    def send(self, c, *_):
        item = tuple(_reg(c, i) & 255 for i in range(3))
        self.radio.append(item)
        self.noop(c)
        if self.stop and item == (80, 0xB4, 2):
            c.emu_stop()

    def peripheral(self, c, access, address, size, value, data):
        if address == 0x40022004 and value == 0xCDEF89AB:
            self.write(0x40022010, bytes(4))
        if address == 0x40022010 and value & 0x42 == 0x42:
            pos = int.from_bytes(self.data(0x40022014, 4), "little")
            self.check(pos in (PAGES, PAGES + 2048) and not value & 0x80)
            self.write(pos, b"\xff" * 2048)
            self.writes.append((pos, 2048))

    def halfword(self, c, access, address, size, value, data):
        self.check(
            size == 2 and address < LEGACY and self.data(address, 2) == b"\xff\xff"
        )
        self.check(self.get(0x40022010) & 0x81 == 1)
        if address % 4:
            low = int.from_bytes(self.data(address - 2, 2), "little")
            self.writes.append((address - 2, low | (value << 16)))

    def program(self, c, *_):
        if self.fail == len(self.writes):
            _reg(c, 0, 1)
            self.noop(c)

    def write(self, addr, value):
        self.u.mem_write(
            addr, bytes([value]) if isinstance(value, int) else bytes(value)
        )

    def data(self, addr, n):
        return bytes(self.u.mem_read(addr, n))

    def get(self, addr):
        return self.u.mem_read(addr, 1)[0]

    def run(self, addr, *args, end=END):
        u = self.u
        u.reg_write(UC_ARM_REG_SP, self.sp)
        u.reg_write(UC_ARM_REG_LR, end | 1)
        for i in range(8):
            _reg(u, i, args[i] if i < len(args) else 0)
        # A previous full key-handler run may have translated the BL's
        # return address with a different stop PC.
        if end != END:
            u.ctl_remove_cache(end, end + 4)
        u.emu_start(addr | 1, end, count=1500000)
        self.check(
            u.reg_read(UC_ARM_REG_PC) == end and u.reg_read(UC_ARM_REG_SP) == self.sp
        )
        return _reg(u, 0)

    def call(self, offset, *args):
        return self.run(F + offset, *args, end=F + offset + 4)

    def draw(self):
        self.write(self.fb, bytes(2592))
        self.run(self.refresh)
        return self.data(self.fb, 2592)

    def scene(self, slot, save, alternate=False):
        self.call((self.saves if save else self.loads)[alternate], slot)
        return self.get(STATE + 2)

    def prepare(self, hss):
        self.radio.clear()
        self.stop = True
        _shoot(self.u, self.d, self.cfg, hss, 5)
        self.stop = False
        self.check(self.radio[-1] == (80, 0xB4, 2))

    def fire(self, index=1):
        pos = SHUTTER[self.d][index]
        self.check(self.data(F + pos - 2, 2) in (b"\x09\x20", b"\x19\x20"))
        self.run(F + pos - 2, end=F + pos + 4)


class Controls(unittest.TestCase):
    def test_code_and_layout(self):
        here = Path(__file__).resolve().parents[1] / "devices/xpro2c/controls"
        self.assertEqual(
            hashlib.sha256(
                (here / "panel.c").read_bytes() + (here / "scenes.h").read_bytes()
            ).hexdigest(),
            SOURCE_SHA256,
        )
        self.assertEqual(hashlib.sha256(CODE).hexdigest(), SHA256)
        self.assertLessEqual(panel.START + len(CODE), panel.HELPERS)
        self.assertLessEqual(STATE + 768, R + 0x3E00)
        self.assertLessEqual(panel.LIMIT, PAGES)
        self.assertEqual(PAGES + 4096, LEGACY)
        for d in SITES:
            self.assertLessEqual(
                load(d).SPEC.base + load(d).SPEC.image_size, panel.PROFILE
            )

    def test_native_menu_set_and_wrap(self):
        for d in SITES:
            for opts, items in (
                ({}, (1, 2, 4)),
                ({"native_ttl": False}, (2, 4)),
                ({"min_power": "256", "overdrive_level": "off"}, (1,)),
                (
                    {"native_ttl": False, "min_power": "512", "overdrive_level": "off"},
                    (),
                ),
            ):
                with self.subTest(device=d, opts=opts):
                    b = Board(d, **opts)
                    b.write(b.menu_state, [1, 0, b.key])
                    settings = b.data(b.cfg, 32)
                    end = 0
                    for n, bit in enumerate(items):
                        b.run(b.cw)
                        self.assertEqual(b.get(b.cur), b.key + 1 + n)
                        before = b.draw()
                        line = 12 - n * 4
                        self.assertEqual(
                            before[line * 144 : line * 144 + 5], bytes([255]) * 5
                        )
                        self.assertEqual(
                            before[(line + 1) * 144 : (line + 1) * 144 + 5],
                            bytes([255]) * 5,
                        )
                        b.run(b.set)
                        self.assertEqual(b.get(b.cur - 1), 1)
                        b.run(b.ccw)
                        self.assertEqual(b.get(STATE + 1), end | bit)
                        editing = b.draw()
                        self.assertNotEqual(editing, before)
                        b.run(b.cw)
                        self.assertEqual(b.get(STATE + 1), end)
                        b.run(b.cw)
                        end |= bit
                        b.run(b.set)
                        self.assertEqual(b.get(b.cur - 1), 0)
                        self.assertNotEqual(b.draw(), before)
                    b.run(b.cw)
                    self.assertEqual(b.get(b.cur), 0)
                    b.run(b.ccw)
                    self.assertEqual(b.get(b.cur), b.key + len(items))
                    self.assertEqual(b.data(b.cfg, 32), settings)
                    self.assertFalse(b.radio)

    def test_restart_and_reset(self):
        for d in SITES:
            with self.subTest(device=d):
                b = Board(d)
                for flags in range(8):
                    b.write(STATE + 1, flags)
                    b.write(b.cfg + 5, flags % 3)
                    b.write(b.wide, flags % 2)
                    b.write(b.cfg - 80, list(range(50, 66)))
                    b.write(b.cfg + 18, [42, 1])
                    b.call(b.packs[-1], SCRATCH, 85, 170)
                    stored = b.data(SCRATCH, 184)
                    self.assertEqual(stored[:2], b"\x55\xaa")
                    self.assertEqual((stored[145], stored[163]), (flags % 3, flags % 2))
                    b.write(STATE, bytes(768))
                    b.write(b.cfg - 80, bytes(16))
                    b.call(b.boot, SCRATCH)
                    self.assertEqual(b.data(STATE, 2), bytes([0x73, flags]))
                    self.assertEqual(b.data(b.cfg - 80, 16), bytes(range(50, 66)))
                    self.assertEqual(b.data(b.cfg + 18, 2), bytes([42, 1]))
                    for pos in (3, 138, 139):
                        for bit in range(8):
                            b.write(SCRATCH, stored)
                            b.write(SCRATCH + pos, stored[pos] ^ (1 << bit))
                            b.call(b.boot, SCRATCH)
                            self.assertEqual(b.get(STATE + 1), 0)
                b.write(STATE + 1, 7)
                b.write(b.menu_state, 1)
                b.call(b.reset[0])
                self.assertEqual(b.get(STATE + 1), 0)
                b.write(STATE + 1, 7)
                b.call(b.packs[0], SCRATCH, 85, 170)
                b.call(b.boot, SCRATCH)
                self.assertEqual(b.get(STATE + 1), 0)

    def test_steps_all_and_sender(self):
        for d in SITES:
            b = Board(d)
            for flags in (0, 2, 4, 6):
                with self.subTest(device=d, flags=flags):
                    b.write(STATE + 1, flags)
                    for step in range(6):
                        b.write(b.cfg + 4, step)
                        low = 130 if flags & 2 else 70 + 10 * (step % 3)
                        for k, site in enumerate(b.steps):
                            direction = int(k < 3)
                            b.write(b.dial + 24, 2 if direction else 4)
                            start = low if direction else 0
                            self.assertEqual(
                                b.call(site, direction, start),
                                low if direction else 254 if flags & 4 else 0,
                            )
                            self.assertEqual(
                                b.call(site, direction, 40),
                                40 + (1 if step >= 3 else 3) * (1 if direction else -1),
                            )
                    for value in (0, 70, 90, 91, 130, 131, 253, 254, 255):
                        b.run(b.s.xpro_rf_a9_fn, 10, 0xBC, value)
                        allowed = (
                            value <= 90
                            or (flags & 2 and value <= 130)
                            or (flags & 4 and value == 254)
                        )
                        self.assertEqual(
                            b.radio[-1], (10, 0xBC, value if allowed else 255)
                        )
                    b.write(b.cfg + 4, 0)
                    b.write(b.cur - 5, 25)  # ALL
                    for wide in (0, 1):
                        b.write(b.wide, wide)
                        for turn, value in (
                            (b.ccw, 130 if flags & 2 else 70),
                            (b.cw, 254 if flags & 4 else 0),
                        ):
                            b.write(b.power, [40] * 16)
                            b.write(b.power + (15 if wide else 14), value)
                            old = b.data(b.power, 16)
                            b.run(turn)
                            self.assertEqual(b.data(b.power, 16), old)
                        b.write(b.power, [40] * 16)
                        b.run(b.ccw)
                        self.assertEqual(
                            b.data(b.power, 16),
                            bytes([43] * 16 if wide else [40] * 10 + [43] * 5 + [40]),
                        )
                        b.run(b.cw)
                        self.assertEqual(b.data(b.power, 16), bytes([40] * 16))

    def test_suspended_groups(self):
        for d in SITES:
            with self.subTest(device=d):
                b = Board(d)
                b.write(STATE + 1, 6)
                b.write(b.power + 10, [130, 254, 0])
                b.write(b.power, 130)
                b.run(ENTRIES["panel_toggle"], b.key + 2)
                self.assertEqual(b.data(b.mode + 10, 3), bytes([2, 1, 1]))
                b.run(ENTRIES["panel_toggle"], b.key + 3)
                self.assertEqual(b.data(b.mode + 10, 3), bytes([2, 2, 1]))
                self.assertEqual(b.data(b.power + 10, 3), bytes([130, 254, 0]))
                self.assertEqual(b.get(b.mode), 1)
                b.draw()
                self.assertEqual(b.data(STATE + 4, 2), bytes([0, 12]))
                self.assertEqual(b.scene(0, True), 4)
                b.write(b.power + 10, [30, 0])
                b.draw()
                self.assertEqual(b.data(STATE + 4, 2), bytes(2))
                self.assertEqual(b.data(b.mode + 10, 3), bytes([2, 2, 1]))
                self.assertFalse(b.radio)

    def test_all_slots_legacy_and_settings(self):
        for d in SITES:
            with self.subTest(device=d):
                b = Board(d)
                b.write(b.cfg + 5, 2)  # APP is independent from 16-group display
                b.run(b.s.pack_fn, SCRATCH, 165, 90)
                old = b.data(SCRATCH, 184)
                b.write(LEGACY, old)
                b.write(b.cfg + 5, 1)
                b.write(b.power + 10, 15)
                b.write(b.s.xpro_ch_addr, [9, 18])
                b.write(b.cfg + 18, [77, 1])
                b.write(STATE + 1, 3)
                self.assertEqual(b.scene(0, False), 2)
                self.assertEqual(b.get(b.power + 10), 50)
                self.assertEqual(b.get(b.cfg + 5), 1)
                self.assertEqual(b.scene(4, False), 3)
                self.assertEqual(b.scene(5, True), 4)
                self.assertFalse(b.writes)
                for i in range(5):
                    b.write(b.wide, i % 2)
                    b.write(b.power, [i + 20] * 16)
                    b.write(b.zoom, [50] * 16)
                    b.write(b.cfg - 80, [i + 40] * 16)
                    b.write(b.menu_state, 1)
                    b.write(b.cur + 6, [0x30 + i, 1])  # confirm PRE SETTING > SAVE
                    b.run(b.set)
                    self.assertEqual(b.data(STATE + 2, 2), bytes([1, i]))
                    b.writes.clear()
                    self.assertEqual(b.scene(i, True, True), 1)
                    self.assertFalse(b.writes)
                for i in range(5):
                    b.write(b.wide, 1 - i % 2)
                    b.write(b.power, [60] * 16)
                    b.write(b.zoom, [70] * 16)
                    b.write(b.cfg - 80, [18] * 16)
                    self.assertEqual(b.scene(i, False), 4)
                    self.assertEqual(b.data(b.power, 16), bytes([60] * 16))
                    b.write(b.wide, i % 2)
                    b.write(b.cur + 6, [0x40 + i, 1])
                    b.run(b.set)
                    self.assertEqual(b.data(STATE + 2, 2), bytes([2, i]))
                    for j in range(16):
                        active = i % 2 or 10 <= j <= 14
                        self.assertEqual(b.get(b.power + j), 20 + i if active else 60)
                        self.assertEqual(b.get(b.zoom + j), 50 if active else 70)
                        self.assertEqual(
                            b.get(b.cfg - 80 + j), 40 + i if active else 18
                        )
                    self.assertEqual(b.scene(i, False, True), 2)
                    self.assertEqual(b.data(b.cfg + 18, 2), bytes((77, 1)))
                    self.assertEqual(b.get(STATE + 1), 3)
                    self.assertEqual(b.data(b.s.xpro_ch_addr, 2), bytes([9, 18]))
                self.assertEqual(b.data(LEGACY, len(old)), old)
                self.assertFalse(b.radio)

    def test_interrupted_rollover(self):
        b = Board("xpro2s")
        for i in range(4):
            b.write(b.power + 10, 20 + i)
            self.assertEqual(b.scene(i, True), 1)
        old = b.data(PAGES, 4096)
        for cut in range(1, 150):
            b.write(PAGES, old)
            b.writes.clear()
            b.fail = cut
            b.write(b.power + 10, 61)
            self.assertEqual(b.scene(0, True), 5)
            self.assertEqual(b.writes[0], (PAGES, 2048))
            b.write(STATE, bytes(768))
            b.write(STATE, 0x73)
            for slot in (0, 3):
                self.assertEqual(b.scene(slot, False), 2)
                self.assertEqual(b.get(b.power + 10), 20 + slot)
        b.fail = -1
        b.write(PAGES, old)
        b.write(b.power + 10, 61)
        self.assertEqual(b.scene(0, True), 1)
        self.assertEqual(b.get(0x40022010) & 0x83, 128)
        # Replay a cut between halfword writes as well, including a torn
        # final marker. Erasure only targets the non-current page.
        done = b.data(PAGES, 596)
        for cut in range(2, 596, 4):
            b.write(PAGES, done[:cut] + b"\xff" * (2048 - cut))
            self.assertEqual(b.scene(0, False), 2)
            self.assertEqual(b.get(b.power + 10), 20)
        b.write(PAGES, done)
        b.write(PAGES + 40, b.get(PAGES + 40) ^ 1)
        self.assertEqual(b.scene(0, False), 2)
        self.assertEqual(b.get(b.power + 10), 20)
        b.write(PAGES, b"!" * 4096)
        b.writes.clear()
        self.assertEqual(b.scene(0, True), 5)
        self.assertFalse(b.writes)
        self.assertEqual(b.data(PAGES, 4096), b"!" * 4096)

    def test_protocol_and_camera_main(self):
        from trigger_native_ttl import TRIGGER_NATIVE_TTL_SPECS as specs

        for d in SITES:
            ttl = 3 if d in ("xpro2s", "xpro2n", "xpro2l") else 5
            for linear in (0, 1):
                for hss in (0, 1):
                    with self.subTest(d=d, linear=linear, hss=hss):
                        b = Board(d)
                        b.write(b.mode + 10, [0] * ttl + [1] * (5 - ttl))
                        b.write(b.fec + 10, [0, 6, 250, 12, 244])
                        b.write(STATE + 1, 2 | linear)
                        b.prepare(hss)
                        self.assertIn((80, 0xB3, hss), b.radio)
                        self.assertEqual(b.get(STATE + 41), 0)
                        group = {(g, k): v for g, k, v in b.radio}
                        self.assertEqual(
                            any(0xE0 <= k <= 0xE5 for _, k, _ in b.radio), bool(linear)
                        )
                        b.fire(1 if not hss else 3 if d in ("xpro2s", "xpro2n") else 2)
                        self.assertEqual(b.get(STATE + 41), (1 << ttl) - 1)
                        for i in range(ttl):
                            g = 10 + i
                            val = group[g, 0xE5 if linear else 0xB9]
                            s = specs[d]
                            if linear or s.brand == "canon":
                                manual = ((192 - val) * 10 + 4) // 8
                            elif s.brand == "nikon":
                                delta = ((val + 128) % 256 - 68) if hss else val - 58
                                manual = (1200 - delta * 10 + 6) // 12
                            else:
                                manual = 100 + (s.hss_off if hss else s.norm_off) - val
                            self.assertEqual(b.get(STATE + 31 + i), val)
                            if i == 0:
                                b.write(b.dial + 5, g)
                                b.run(b.mode_key)
                                self.assertEqual(b.get(b.mode + g), 1)
                            else:
                                b.call(METER[d][1 + i % 2], g)
                            self.assertEqual(
                                b.get(b.power + g),
                                max(0, manual) if manual <= 130 else 40 + g,
                            )
                            b.write(b.power + g, 13)
                            b.write(b.mode + g, 0)
                            b.call(METER[d][1], g)
                            self.assertEqual(b.get(b.power + g), 13)
                        self.assertEqual(b.get(STATE + 41), 0)

    def test_each_camera_event_and_muted_serializer(self):
        for d in SITES:
            with self.subTest(device=d):
                b = Board(d)
                b.write(b.mode + 10, [0, 0, 0])
                for index in range(1, len(SHUTTER[d])):
                    b.prepare(1 if b.get(F + SHUTTER[d][index] - 2) == 25 else 0)
                    b.fire(index)
                    self.assertEqual(b.get(STATE + 41), 7)
                if d != "xpro2c":
                    b.prepare(0)
                    b.write(R + SITES[d][-1][1], 1)
                    b.fire()
                    self.assertEqual(b.get(STATE + 41), 0)

    def test_auto_detect_build_options(self):
        from families.trigger_cm0_m4 import _detect_options

        for d in SITES:
            for bound, boost in (("256", "off"), ("1024", "1.1"), ("8192", "1.3")):
                with self.subTest(d=d, boost=boost):
                    b = Board(d, min_power=bound, overdrive_level=boost)
                    data = b.data(b.s.base, panel.size(b.s))
                    detected = _detect_options(b.s, data, 0x4321)
                    self.assertEqual(detected["min_power"], bound)
                    self.assertEqual(detected["overdrive_level"], boost)

    def test_no_phantom_tcm(self):
        for d in SITES:
            b = Board(d)
            for scenario in (
                "cancel",
                "other",
                "sync",
                "fec",
                "protocol",
                "timeout",
                "wrong-source",
                "test",
                "mode",
                "off",
                "reset",
            ):
                with self.subTest(device=d, event=scenario):
                    b.write(STATE, bytes(768))
                    b.write(STATE, [0x73, 3])
                    b.write(b.mode + 10, [0, 1, 0])
                    b.write(b.cfg + 6, 1)
                    b.write(b.power + 10, [28, 29, 30])
                    b.write(b.fec + 10, 0)
                    b.write(b.tick, bytes(4))
                    b.prepare(0)
                    if scenario == "test":
                        b.run(USB_HID_SPECS[d].d5_fn, 9)
                    if scenario == "timeout":
                        b.write(b.tick, struct.pack("<I", 251))
                    if scenario == "wrong-source":
                        b.run(b.s.xpro_rf_a9_fn, 80, 0xB3, 0)
                        b.run(b.s.xpro_rf_a9_fn, 10, 0xE5, 184)
                        b.run(b.s.xpro_rf_a9_fn, 80, 0xB4, 2)
                    if scenario == "mode":
                        b.write(b.mode + 10, 1)
                    if scenario != "cancel":
                        b.fire()
                    if scenario == "sync":
                        b.write(
                            R + METER[d][-2], b.get(R + METER[d][-2]) ^ METER[d][-1]
                        )
                    if scenario == "fec":
                        b.write(b.fec + 10, 6)
                    if scenario == "off":
                        b.write(b.cfg + 6, 0)
                    if scenario == "protocol":
                        b.run(ENTRIES["panel_toggle"], b.key + 1)
                    if scenario == "reset":
                        b.write(b.menu_state, 1)
                        b.call(b.reset[0])
                        b.write(b.menu_state, 0)
                        b.write(b.cfg + 6, 1)
                        b.write(b.power + 10, 28)
                    g = 11 if scenario == "other" else 10
                    b.write(b.mode + g, 0)
                    b.call(METER[d][1], g)
                    self.assertEqual(b.get(b.power + g), g + 18)

    def test_corrupt_or_incompatible_scene(self):
        for d in SITES:
            with self.subTest(device=d):
                b = Board(d)
                b.write(STATE + 1, 6)
                b.write(b.power + 14, 254)
                self.assertEqual(b.scene(0, True), 1)
                b.write(b.power + 14, 40)
                b.write(b.power + 10, 20)
                b.write(STATE + 1, 2)
                before = b.data(b.mode, 64)
                self.assertEqual(b.scene(0, False), 4)
                self.assertEqual(b.data(b.mode, 64), before)
                b.write(STATE + 1, 6)
                b.write(b.mode + 14, 3)
                b.writes.clear()
                self.assertEqual(b.scene(0, True), 4)
                self.assertFalse(b.writes)
                b.write(b.mode + 14, 1)
                b.write(b.fec + 10, 99)
                self.assertEqual(b.scene(1, True), 4)
                self.assertFalse(b.writes)
                self.assertEqual(b.scene(0, False), 2)
                self.assertEqual(b.get(b.power + 14), 254)


if __name__ == "__main__":
    unittest.main()
