"""Run X2T UI, reboot and scene paths in the pinned ARM payloads.

Only the nonvolatile read/program/erase operations are substituted. No
cable, firmware upload, key file, connected light or real transmission.
"""
from __future__ import annotations

import hashlib
import struct
import unittest
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R6, UC_ARM_REG_SP

import trigger_native_ttl as native
from devices import load
from families import trigger_cm0_m4 as triggers
from families import x2t_panel as panel
from families.x2t_panel_code import CODE, ENTRIES, SHA256, SOURCE_SHA256
from verify_hss import _original

FLASH, RAM, END = 0x08000000, 0x20000000, 0x0803ffe0
# CCW, CW, SET, MENU, refresh edit stage, read NV; physical buttons A..E.
_KEYS = {
    "x2tc": (0x7a38, 0xdbc4, 0x116dc, 0xf13c, 0x1144c, 0xac64, 0xe08c, 0xe0d4, 0xe11c, 0xe164, 0xe1b8),
    "x2tc_v1": (0x5830, 0xadb0, 0xe4a8, 0xc1a4, 0xe274, 0x882c, 0xb258, 0xb2a0, 0xb2e8, 0xb330, 0xb384),
    "x2tf": (0x5614, 0xac64, 0xde80, 0xbcc8, 0xdc4c, 0x853c, 0xb108, 0xb150, 0xb198, 0xb1e0, 0xb234),
    "x2tn": (0x55c8, 0xab80, 0xd728, 0xbc7c, 0xd4f4, 0x83cc, 0xb024, 0xb06c, 0xb0b4, 0xb0fc, 0xb150),
    "x2to": (0x5514, 0xa6cc, 0xcc20, 0xb74c, 0xc9ec, 0x8464, 0xab78, 0xabc0, 0xac08, 0xac50, 0xaca4),
    "x2tp": (0x555c, 0xa95c, 0xd3d0, 0xb9b4, 0xd19c, 0x837c, 0xae08, 0xae50, 0xae98, 0xaee0, 0xaf34),
    "x2ts_v1": (0x59ac, 0xae54, 0xdb3c, 0xbe8c, 0xd908, 0x8860, 0xb2b8, 0xb300, 0xb348, 0xb390, 0xb3e4),
    "x2tc_z01": (0x59b0, 0x934c, 0xd15c, 0xa8e4, 0xcf34, 0x8ce0, 0x9814, 0x9860, 0x98ac, 0x98f8, 0x9950),
    "x2tn_z01": (0x5768, 0x8fe0, 0xc3d8, 0xa400, 0xc1ac, 0x8758, 0x94b4, 0x9504, 0x9558, 0x95ac, 0x9608),
    "x2ts": (0x5bf4, 0x9198, 0xc790, 0xa47c, 0xc568, 0x8b20, 0x9660, 0x96ac, 0x96f8, 0x9744, 0x979c),
}


class Board:
    def __init__(self, did, *, stock=False, **options):
        self.device = did
        mod = load(did)
        s = self.s = mod.SPEC
        raw = _original(did)
        if not stock:
            raw = mod.apply(raw, 0x4321, options={"min_power": "8192", **options})[0]
            self.check(len(raw) == panel.size(s))
        if s.container_builtin:
            raw = triggers.split_container(raw)["payload"]
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        for addr, length in ((FLASH, 0x40000), (RAM, 0x30000), (0x40000000, 0x40000),
                             (0x48000000, 0x20000), (0xe000e000, 0x2000)):
            u.mem_map(addr, length)
        u.mem_write(s.base, raw)
        self.sp = struct.unpack_from("<I", raw)[0]
        self.cfg = s.id_addr - 6
        self.mode, self.power, self.lamp = self.cfg - 64, self.cfg - 48, self.cfg - 128
        self.ext = panel.state(s)
        self.sel = s.x2t_state_base + 4
        self.cur = s.x2t_cursor_addr
        self.stage = self.cur - 5
        self.key = s.x2t_cfn_orig_count
        self.layout = triggers._X2T_PRESET_TABLE[did]
        self.base = self.layout[10]
        self.write(self.base, b"\xff" * 10240)
        self.ccw, self.cw, self.set, self.menu, self.refresh, self.read, *self.keys = (
            FLASH + pos for pos in _KEYS[did]
        )
        self.write(self.sel, [10, 255, 10])
        self.write(self.mode, [1] * 16 + list(range(16, 80, 4)) + [0] * 16)
        self.write(self.lamp + 32, [20] * 16)
        self.write(self.cfg, bytes(20))
        self.write(self.cfg + 11, 3)
        self.write(self.ext, [61, 0])

    def check(self, ok):
        if not ok:
            raise AssertionError(self.device)

    def write(self, addr, value):
        self.u.mem_write(addr, bytes([value]) if isinstance(value, int) else bytes(value))

    def data(self, addr, length):
        return bytes(self.u.mem_read(addr, length))

    def get(self, addr):
        return self.u.mem_read(addr, 1)[0]

    def run(self, addr, *args, end=END):
        u = self.u
        u.reg_write(UC_ARM_REG_SP, self.sp)
        u.reg_write(UC_ARM_REG_LR, END | 1)
        for i in range(8):
            u.reg_write(UC_ARM_REG_R0 + i, args[i] if i < len(args) else 0)
        u.emu_start(addr | 1, end, count=1500000)
        self.check(u.reg_read(UC_ARM_REG_PC) == end and u.reg_read(UC_ARM_REG_SP) == self.sp)
        return u.reg_read(UC_ARM_REG_R0)

    def press(self, addr):
        self.run(addr)
        self.run(self.refresh)

    def draw(self):
        self.write(self.s.x2t_fb_addr, bytes(1280))
        self.run(ENTRIES["panel_main"])
        return self.data(self.s.x2t_fb_addr, 1280)

    def record(self):
        self.run(self.s.pack_fn, self.layout[4])
        return self.data(self.layout[4], sum(seg[2] for seg in self.s.x2t_pack_segs))

    def reboot(self, record):
        # Slot 7 is empty. Slot 6 contains the previous complete write.
        def reader(u, addr, size, data):
            self.write(self.layout[3], record if u.reg_read(UC_ARM_REG_R6) else b"\xff" * len(record))
        self.write(self.read, b"\x70\x47")
        h = self.u.hook_add(UC_HOOK_CODE, reader, begin=self.read, end=self.read)
        self.write(self.ext, bytes(512))
        self.run(self.s.x2t_bv_fn)
        self.u.hook_del(h)

    def flash(self):
        chip, unlock, erase, program, lock, base = self.layout[5:11]
        self.unlocked = False
        self.writes = []

        def write(u, addr, size, data):
            a, b, c, d = (u.reg_read(UC_ARM_REG_R0 + i) for i in range(4))
            if addr in (unlock, lock):
                self.unlocked = addr == unlock
                return
            self.check(self.unlocked or (addr == erase and chip == "g0"))
            if addr == erase:
                page = (FLASH + (a << 11) if chip == "g0" else a if chip == "m4"
                        else int.from_bytes(self.data(a + 4, 4), "little"))
                self.check(base <= page < base + 10240 and page % 2048 == 0)
                self.write(page, b"\xff" * 2048)
            else:
                dest = a if chip == "m4" else b
                word = (struct.pack("<II", c, d) if chip == "g0" else
                        struct.pack("<I", b if chip == "m4" else c))
                self.check(base <= dest and dest + len(word) <= base + 10240)
                self.check(self.data(dest, len(word)) == b"\xff" * len(word))
                self.write(dest, word)
                self.writes.append((dest, word))
            u.reg_write(UC_ARM_REG_R0, 0)
        for fn in (unlock, erase, program, lock):
            self.write(fn, b"\x70\x47")
            self.u.hook_add(UC_HOOK_CODE, write, begin=fn, end=fn)


class Panel(unittest.TestCase):
    def test_sources(self):
        src = Path(__file__).resolve().parents[1] / "devices/x2tc/controls"
        text = "".join((src / f).read_text(encoding="utf-8") for f in ("panel.c", "scenes.h"))
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(CODE).hexdigest(), SHA256)
        self.assertEqual(set(_KEYS), set(panel.MODE_KEYS))
        self.assertEqual(set(_KEYS), set(triggers._X2T_PRESET_TABLE))

    def test_dial_and_keys(self):
        for did in _KEYS:
            with self.subTest(device=did):
                q = Board(did)
                before = bytearray(q.data(q.power, 16))
                for turn, dest in ((q.ccw, 15), (q.cw, 10), *((q.cw, i) for i in range(11, 16))):
                    q.press(turn)
                    frame = q.draw()
                    top = 10 if dest < 13 else 13
                    self.assertEqual(q.data(q.sel, 3), bytes([top, 255, dest]))
                    y = (dest - top) * 20 + 10
                    self.assertTrue(frame[(7 - y // 8) * 160 + 23] & (128 >> (y & 7)))
                    self.assertEqual(q.data(q.power, 16), before)
                q.press(q.set)
                self.assertEqual(q.get(q.sel + 1), 15)
                q.press(q.cw)
                before[15] -= 1
                self.assertEqual(q.data(q.power, 16), before)
                q.press(q.set)
                self.assertEqual(q.get(q.sel + 1), 255)
                for i, key in enumerate(q.keys, 10):
                    q.press(key)
                    q.draw()
                    self.assertEqual(q.data(q.sel + 1, 2), bytes([i, i]))
                q.press(q.cw)
                before[14] -= 1
                self.assertEqual(q.data(q.power, 16), before)
                q.press(q.set)
                q.write(q.mode + 10, [1, 2, 1, 0, 1, 1])
                q.write(q.stage, 25)
                before[10] = 79
                q.write(q.power, before)
                q.run(q.ccw)
                for i in (10, 12, 14, 15):
                    before[i] += 1
                self.assertEqual(q.data(q.power, 16), before)
                q.run(q.ccw)
                self.assertEqual(q.data(q.power, 16), before)

    def test_mode_menu_matches_each_input(self):
        for did in _KEYS:
            with self.subTest(device=did):
                observed = []
                for stock in (True, False):
                    q = Board(did, stock=stock)
                    first = []
                    for i in range(10, 16):
                        q.write(q.sel, [10 if i < 13 else 13, i, i])
                        q.write(q.mode + i, 2)
                        q.run(q.refresh)
                        sequence = []
                        for _ in range(3):
                            q.press(FLASH + panel.MODE_KEYS[did][1] if stock else ENTRIES["panel_mode"])
                            sequence.append(q.get(q.mode + i))
                        first.append(sequence)
                    observed.append(first)
                self.assertEqual(observed[0][:5], observed[1][:5])
                self.assertEqual(observed[1][5], [1, 2, 1])
                selectable = sum(row[0] == 0 for row in observed[0][:5])
                self.assertEqual(selectable, panel.LAYOUTS[did][-1])

    def test_tx_choice_on_same_image(self):
        # This exercises already-computed group values. It cannot count
        # the camera's independent preflash or measurement channels.
        for did in _KEYS:
            with self.subTest(device=did):
                q = Board(did)
                sp = native.TRIGGER_NATIVE_TTL_SPECS[did]
                packets = []

                def capture(u, addr, size, data):
                    packets.append(tuple(u.reg_read(UC_ARM_REG_R0 + i) & 255 for i in range(3)))
                    u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

                q.u.hook_add(UC_HOOK_CODE, capture, begin=sp.send_prop, end=sp.send_prop)
                for site, mode in sp.b9_hooks:
                    for hss in ((0, 1) if mode == "dyn" else (int(mode == "hss"),)):
                        if mode == "dyn":
                            q.write(sp.hss_ram, sp.hss_val if hss else 0)
                        for group in range(10, 10 + panel.LAYOUTS[did][-1]):
                            value = 52 + group
                            standard = [(group, 0xb9, value)]
                            linear = ([(0x50, 0xe0, sp.proto_hi | hss)] + standard +
                                      [(group, 0xe5, native._ref_eff_b0(sp, value, hss))])
                            for flags, expect in ((0, standard), (6, standard), (7, linear), (0, standard)):
                                q.write(q.ext + 1, flags)
                                packets.clear()
                                q.run(site, group, 0xb9, value, end=site + 4)
                                self.assertEqual(packets, expect)
                            packets.clear()
                            q.run(site, 15, 0xbc, 79, end=site + 4)
                            self.assertEqual(packets, [(15, 0xbc, 79)])

    def test_cfn_boot_factory(self):
        for did in _KEYS:
            with self.subTest(device=did):
                q = Board(did)
                q.write(q.cfg + q.key, [1, 0x4d, 0x13])
                protected = q.data(q.cfg, 20)
                q.run(q.menu)
                q.write(q.cur, q.key + 3)
                for row, flags in enumerate((1, 3, 7)):
                    if row:
                        q.run(ENTRIES["panel_menu"])
                    q.run(q.set)
                    q.run(q.cw)
                    q.run(ENTRIES["panel_menu"])
                    self.assertEqual(q.get(q.ext + 1), flags ^ (1 << row))
                    q.run(q.set)
                    self.assertEqual(q.get(q.ext + 1), flags)
                    self.assertEqual(q.data(q.cfg, 20), protected)
                    q.run(q.cw)
                q.run(q.menu)
                for mask in range(8):
                    q.write(q.ext + 1, mask)
                    record = q.record()
                    q.reboot(record)
                    self.assertEqual(q.data(q.ext, 2), bytes([61, mask]))
                    self.assertEqual(q.data(q.cfg + q.key, 3), protected[q.key:q.key + 3])
                    for value, expect in ((80, 80), (81, 81 if mask & 2 else 255),
                                          (254, 254 if mask & 4 else 255), (131, 255), (255, 255)):
                        self.assertEqual(q.run(ENTRIES["panel_value"], 10, 0xbc, value), expect)
                bad = bytearray(record)
                bad[171] ^= 1
                bad[36 + 10] = 255
                q.reboot(bad)
                self.assertEqual(q.get(q.ext + 1), 0)
                self.assertEqual(q.get(q.mode + 10), 2)
                self.assertEqual(q.get(q.mode + 15), 2)
                q.write(q.ext + 1, 7)
                q.run(ENTRIES["panel_factory"], q.layout[4])
                self.assertEqual(q.get(q.ext + 1), 0)
                self.assertEqual(q.get(q.layout[4] + 170), 0)

    def test_scene_isolation_and_interruption(self):
        for did in _KEYS:
            with self.subTest(device=did):
                q = Board(did)
                q.flash()
                q.run(q.menu)
                save = q.key + 1
                q.write(q.cur, save)
                q.write(q.lamp + 10, 1)
                q.write(q.lamp + 26, 1)
                q.write(q.lamp + 42, 35)
                q.run(q.set)
                q.run(q.set)
                self.assertEqual(q.get(q.ext + 6), 1)
                q.write(q.power + 15, 12)
                q.write(q.lamp + 42, 60)
                first = q.data(q.base, 10240)
                q.writes.clear()
                q.run(q.set)
                q.run(q.set)
                self.assertEqual(q.get(q.ext + 5), 1)
                self.assertFalse(q.writes)
                q.run(ENTRIES["panel_menu"])
                q.run(q.set)
                self.assertTrue(q.writes)
                self.assertFalse(q.unlocked)
                q.write(q.cfg + 5, [7, 43])
                q.write(q.ext + 1, 7)
                protected = q.data(q.cfg, 20)
                q.write(q.base, first)
                q.write(q.power + 2, 13)
                q.write(q.cur, save + 1)
                for j in range(len(q.writes) + 1):
                    if j:
                        q.write(*q.writes[j - 1])
                    q.run(ENTRIES["panel_apply"], save + 1)
                    newest = j == len(q.writes)
                    self.assertEqual(q.get(q.power + 15), 12 if newest else 76)
                    self.assertEqual(q.get(q.lamp + 42), 60 if newest else 35)
                    self.assertEqual(q.get(q.power + 2), 13)
                    self.assertEqual(q.get(q.ext + 1), 7)
                    self.assertEqual(q.data(q.cfg, 20), protected)
                # The last G0 double word starts with reserved zeroes.
                address, final_word = q.writes[-1]
                q.write(address + len(final_word) - 1, 0)
                q.run(ENTRIES["panel_apply"], save + 1)
                self.assertEqual(q.get(q.power + 15), 76)


    def test_rotation_and_unsupported_scene(self):
        for did in _KEYS:
            with self.subTest(device=did):
                q = Board(did)
                q.flash()
                save = q.key + 1
                q.write(q.base + 2048, b"USER")
                q.write(q.ext + 1, 6)
                for i in range(22):
                    q.write(q.ext + 2, i % 3)
                    q.write(q.power + 15, 100 + i)
                    q.run(ENTRIES["panel_apply"], save)
                    if i >= 3:
                        self.assertEqual(q.get(q.ext + 5), i % 3 + 1)
                        q.run(ENTRIES["panel_apply"], save)
                    self.assertEqual(q.get(q.ext + 6), 1)
                self.assertEqual(q.data(q.base + 2048, 4), b"USER")
                self.assertFalse(q.unlocked)
                q.write(q.ext, bytes(512))
                q.write(q.ext, [61, 0])
                q.write(q.power + 15, 21)
                q.run(ENTRIES["panel_apply"], save + 1)
                self.assertEqual(q.get(q.ext + 6), 3)
                self.assertEqual(q.get(q.power + 15), 21)
                q.write(q.ext + 1, 2)
                for slot, value in enumerate((121, 119, 120)):
                    q.write(q.ext + 2, slot)
                    q.run(ENTRIES["panel_apply"], save + 1)
                    self.assertEqual(q.get(q.power + 15), value)
                q.write(q.cfg + 12, 1)
                q.run(ENTRIES["panel_apply"], save + 1)
                self.assertEqual(q.get(q.ext + 6), 3)


if __name__ == "__main__":
    unittest.main()
