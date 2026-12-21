"""Exercise the X1T F/O native menu, EEPROM, dial and final driver boundary."""

from __future__ import annotations

import hashlib
import struct
import unittest
from functools import lru_cache
from itertools import product
from pathlib import Path

import common
from dfuse import unpack_dfu
from families import cm0_dfuse as thumb
from families import legacy_direct
from families import x1t_panel as panel
from verify_panel_ui import END, R0, R1, R4, R5, SP, F, R, _original, _Panel

from devices import load

KEY = 0x6610
# Radio FIFO, buffer, native manual array, normal/HSS loops, group count,
# per-slot compensation, shared input and sync flag.
PROFILES = {
    "x1tf": (F + 0xBB08, 0xEF, 0x64, 0xB078, 0xB18C, 0x37, 0x5E, 0x96, 0xB6),
    "x1to": (F + 0xB860, 0xE6, 0x5E, 0xADFA, 0xAF14, 0x30, 0x58, 0x8C, 0xAA),
}
TEMP = R + 0x1240


@lru_cache(maxsize=12)
def build(did, mask):
    m = load(did)
    source = _original(did)
    opts = panel.detect(mask)
    out = m.apply(source, KEY, options=opts)[0]
    common.validate_patch_output(m.DEVICE, source, out)
    return out


class Controller(_Panel):
    def __init__(self, did, mask=15):
        self.m = m = load(did)
        self.d = did
        self.p = m._PANEL
        self.e = m.X1T_SPEC
        self.ops = self.p.hooks()
        self.settings = m.SPEC.settings_base
        self.first = self.e.cfn_count_orig + 1
        self.image = unpack_dfu(build(did, mask))["payload"]
        super().__init__(did, self.image)
        self.start = panel.BASE + len(self.image) - panel.SIZE
        self.tx = self.e.send_a9_va
        self.buffer = R + PROFILES[did][1]
        self.power = R + PROFILES[did][2]
        self.frames = []
        self.hook(PROFILES[did][0], self.capture)

    def capture(self, u, *_):
        self.frames.append(tuple(u.mem_read(self.buffer, 4)))
        self.skip(u)

    def field(self, name):
        return self.word(self.start + panel.asm.OFFSETS["cfg_" + name])

    def byte(self, address):
        return self.uc.mem_read(address, 1)[0]

    def site(self, name, *args):
        a = self.ops[name]
        return self.call(a, *args, end=a + 4)

    def render(self, item, edit=0, blink=1):
        b = self.e.lcd_fb_addr
        self.uc.mem_write(b, bytes(16))
        self.set(self.e.cfn_cur_item_va, item)
        self.set(self.e.cfn_edit_flag_va, edit)
        self.set(self.field("blink"), blink)
        self.call(self.e.cfn_disp_va)
        return bytes(self.uc.mem_read(b, 16))

    def edit(self, item, direction):
        self.set(self.e.cfn_cur_item_va, item)
        self.uc.reg_write(R5, self.e.cfn_cur_item_va - 22)
        self.uc.mem_write(self.stack + 20, struct.pack("<I", END | 1))
        self.call(self.ops[direction], self.settings, self.settings, 0, item)
        if self.uc.reg_read(SP) != self.stack + 24:
            raise AssertionError("edit return stack")

    def store(self, contact, mask):
        self.set(self.settings + 1, contact)
        self.set(panel.RAM, mask)
        self.uc.reg_write(R5, self.settings)
        self.uc.reg_write(R4, 1)
        self.site("save", 255, 0, 43)
        return self.uc.reg_read(R1)

    def read(self, value):
        self.set(self.settings + 1, value)
        self.uc.mem_write(panel.RAM, b"\xff\xff")
        self.uc.reg_write(R0 + 6, self.settings)
        self.uc.reg_write(R0 + 7, TEMP)
        self.uc.reg_write(R4, 17)
        self.set(TEMP + 1, 1)
        self.site("load", value, TEMP, 0, 1)
        if self.uc.reg_read(R4) != 17:
            raise AssertionError("load clobbered caller state")
        return (
            self.byte(self.settings + 1),
            self.byte(panel.RAM),
            self.byte(panel.RAM + 1),
        )

    def dial(self, cur, up=False, multi=0):
        self.set(self.settings + 4, multi)
        self.set(TEMP + 13, cur)
        self.uc.reg_write(R5, TEMP)
        a, b = (
            (self.e.ku_single_sw_va, self.e.ku_single_cont_va)
            if up
            else (self.e.kd_single_sw_va, self.e.kd_single_cont_va)
        )
        self.call(a, self.settings, self.settings, end=b)
        return self.byte(TEMP + 13)

    def all_dial(self, values, up):
        p = self.power
        self.uc.mem_write(p - 12, b"\x01" * 6)
        self.uc.mem_write(p, bytes(values))
        a = self.e.all_up_vas[0] if up else self.e.all_dn_vas[0]
        start = a - 12 if up else a - 22
        stop = a + (42 if up else 50)
        self.uc.reg_write(R0 + 6, p - 12)
        self.uc.reg_write(R5, TEMP)
        self.uc.mem_write(self.stack + 20, struct.pack("<I", END | 1))
        # A stopped preflight pops the key handler's frame. A completed
        # pass proceeds to refresh the display. Stop at that boundary.
        from unicorn import UC_HOOK_CODE

        h = self.uc.hook_add(UC_HOOK_CODE, self.skip_to_end, begin=stop, end=stop)
        try:
            self.call(start, self.settings)
        finally:
            self.uc.hook_del(h)
        return list(self.uc.mem_read(p, 6))

    @staticmethod
    def skip_to_end(u, *_):
        from unicorn.arm_const import UC_ARM_REG_PC

        u.reg_write(UC_ARM_REG_PC, END | 1)

    def group_loop(self, bank, hss, mask, contact, changed=None):
        normal, high, width, fec, shared, sync = PROFILES[self.d][3:]
        for addr, v in (
            (R + width, 3 if bank == 0 else 5),
            (R + sync, 26 if hss else 10),
            (self.settings + 1, contact),
            (self.settings + self.e.grp_cfn_idx, bank),
            (panel.RAM, mask),
        ):
            self.set(addr, v)
        self.uc.mem_write(R + shared, b"\x2a" * 6)
        self.uc.mem_write(
            R + fec + 1, bytes(250 if j == changed else 0 for j in range(5))
        )
        self.frames.clear()
        end = legacy_direct.MASTERS[self.d].sites[hss][-1] + 4
        self.call(F + (high if hss else normal), end=end)
        return self.frames.copy()


class X1T(unittest.TestCase):
    def test_radio_slot_independence(self):
        for did in PROFILES:
            with self.subTest(device=did):
                device = load(did)
                source = _original(did)
                for enabled, count in ((False, 1), (True, 4)):
                    outputs = {
                        device.apply(
                            source,
                            KEY,
                            options={"anti_replay": enabled, "tx_id": str(slot)},
                        )[0]
                        for slot in range(4)
                    }
                    self.assertEqual(len(outputs), count)

    def test_source_and_settings_mask(self):
        path = Path(__file__).resolve().parents[1] / "devices/x1tf/controls/panel.S"
        self.assertEqual(
            hashlib.sha256(path.read_bytes()).hexdigest(), panel.asm.SOURCE_SHA256
        )
        self.assertEqual(hashlib.sha256(panel.asm.CODE).hexdigest(), panel.asm.SHA256)
        self.assertLessEqual(len(panel.asm.CODE) + panel.TRAILER, panel.SIZE)
        for mask in range(1, 64, 2):
            self.assertEqual(
                panel.flags(panel.detect(mask)), mask if mask & 8 else mask & 15
            )
            self.assertEqual(
                list(panel.rows(mask)[::8]), [v for v in (1, 2, 4) if mask & v]
            )

    def test_reversible_and_pinned(self):
        for d in PROFILES:
            with self.subTest(device=d):
                q = Controller(d)
                self.assertLess(q.stack, panel.RAM)
                self.assertLessEqual(q.start + panel.SIZE, panel.LIMIT)
                out = build(d, 15)
                source, value = q.p.restore(out)
                self.assertEqual(value, 15)
                self.assertEqual(
                    source, thumb.apply_model(q.m.SPEC, _original(d), KEY)[0]
                )
                self.assertTrue(all(ok for ok, _ in q.m.verify(out, KEY)))
                for addr in (
                    q.ops["wire"] - panel.BASE,
                    -panel.SIZE,
                    -panel.TRAILER,
                    -1,
                ):
                    image = bytearray(q.image)
                    image[addr] ^= 1
                    self.assertFalse(
                        all(ok for ok, _ in q.m.verify(panel.resize(out, image), KEY))
                    )

    def test_eeprom_single_contact_and_reset(self):
        for d in PROFILES:
            with self.subTest(device=d):
                q = Controller(d)
                for single, mask in product(range(2), range(8)):
                    record = q.store(single, mask)
                    self.assertEqual(q.read(record), (single, mask, 0))
                    if not mask:
                        self.assertEqual(record, single)
                    else:
                        self.assertEqual(record.bit_count() % 2, 0)
                    for n in range(8):
                        self.assertEqual(q.read(record ^ (1 << n))[1:], (0, 0))
                self.assertEqual(q.read(255)[1:], (0, 0))
                q.hook(q.field("reset"), q.skip)
                q.uc.mem_write(panel.RAM, b"\x07\x06")
                q.site("reset", 43, 0)
                self.assertEqual(q.uc.mem_read(panel.RAM, 2), bytes(2))
                q.set(q.settings + 3, 1)
                q.set(panel.RAM, 7)
                q.uc.reg_write(R4, 3)
                q.uc.reg_write(R5, q.settings)
                q.site("save")
                self.assertEqual(q.uc.reg_read(R1), 1)

    def test_edit_blink_and_original_rows(self):
        for d, mask in product(PROFILES, (1, 3, 5, 7, 15)):
            with self.subTest(device=d, build=mask):
                q = Controller(d, mask)
                active = [b for b in (1, 2, 4) if b & mask]
                for addr in (q.e.kd_wrap_va, q.e.ku_wrap_va):
                    self.assertEqual(q.byte(addr), q.first + len(active) - 1)
                group = q.settings + q.e.grp_cfn_idx
                displays = set()
                for bank in (0, 1, 2):
                    q.set(group, bank)
                    displays.add(q.render(q.e.grp_cfn_idx))
                self.assertEqual(len(displays), 3)
                for sub, expected in ((10, 2), (18, 5), (26, 6)):
                    self.assertEqual(q.byte(q.e.cfn_disp_05_va + sub), expected)
                names = set()
                for row, bit in enumerate(active, q.first):
                    off = q.render(row)
                    names.add(off[14:16])
                    blank = q.render(row, 1, 0)
                    self.assertEqual(blank[14:16], off[14:16])
                    self.assertEqual(blank[11:13], bytes(2))
                    q.uc.mem_write(q.buffer - 6, b"\x11" * 7)
                    q.edit(row, "inc")
                    self.assertEqual(q.byte(panel.RAM), bit)
                    self.assertNotEqual(q.render(row, 1, 1), off)
                    expected = (b"\x11" if bit == 1 else b"\xfd") * 5
                    self.assertEqual(
                        q.uc.mem_read(q.buffer - 6, 7), b"\x11" + expected + b"\x11"
                    )
                    q.edit(row, "dec")
                    self.assertEqual(q.byte(panel.RAM), 0)
                    self.assertEqual(q.render(row), off)
                    if bit > 1:
                        q.set(panel.RAM + 1, bit)
                        self.assertNotEqual(q.render(row), off)
                        q.set(panel.RAM + 1, 0)
                self.assertEqual(len(names), len(active))

    def test_dial_all_and_multi(self):
        for d in PROFILES:
            q = Controller(d)
            for native, mask in product(range(2), range(8)):
                with self.subTest(device=d, minimum=native, selected=mask):
                    q.set(panel.RAM, mask)
                    q.set(q.settings + 5, native)
                    limit = 60 if mask & 2 else (48 if native else 42)
                    q.set(panel.RAM + 1, 6)
                    self.assertEqual(q.dial(2, True), 0)
                    self.assertEqual(q.byte(panel.RAM + 1), 0)
                    self.assertEqual(q.dial(0, True), 254 if mask & 4 else 0)
                    self.assertEqual(q.dial(254), 0)
                    self.assertEqual(q.dial(255), 255)
                    self.assertEqual(q.dial(limit), limit)
                    self.assertEqual(q.dial(limit - 2), limit)
                    self.assertEqual(q.dial(limit - 6, multi=1), limit)
                    self.assertEqual(q.dial(limit, multi=1), limit)
                    self.assertEqual(q.dial(12, True, 1), 12)
                    for i in range(1, 6):
                        values = [4] * 6
                        values[i] = limit
                        self.assertEqual(q.all_dial(values, False), values)
                        values[i] = 254 if mask & 4 else 0
                        self.assertEqual(q.all_dial(values, True), values)
                    self.assertEqual(q.all_dial([2] * 6, True), [0] * 6)
                    self.assertEqual(q.all_dial([2] * 6, False), [4] * 6)

    def test_camera_group_loop_and_single_contact(self):
        for d in PROFILES:
            q = Controller(d)
            for bank, hss, mask, single in product(
                range(3), range(2), range(2), range(2)
            ):
                with self.subTest(
                    device=d, bank=bank, hss=hss, linear=mask, single=single
                ):
                    frames = q.group_loop(bank, hss, mask, single)
                    first = 11 if bank == 2 else 10
                    n = 3 if bank == 0 else 5
                    active = bool(mask and not single)
                    standard = [g for h, g, k, v in frames if k == 185 and v != 255]
                    self.assertEqual(
                        standard, [] if single else list(range(first, first + n))
                    )
                    self.assertEqual(
                        [g for h, g, k, v in frames if k == 229],
                        standard if active else [],
                    )
                    self.assertEqual(
                        sum(k == 224 for h, g, k, v in frames), n if active else 0
                    )
                    if single:
                        self.assertTrue(
                            all(v == 255 for h, g, k, v in frames if k == 185)
                        )
                    else:
                        for row in range(n):
                            changed = q.group_loop(bank, hss, mask, single, row)
                            for key in (185, 229) if active else (185,):
                                self.assertEqual(
                                    [
                                        a[1]
                                        for a, b in zip(frames, changed)
                                        if a != b and a[2] == key
                                    ],
                                    [first + row],
                                )

    def test_bc_bd_limits_and_group_addresses(self):
        for d in PROFILES:
            q = Controller(d)
            for native, mask, cmd in product((0, 1), range(8), (188, 189)):
                with self.subTest(device=d, minimum=native, selected=mask, kind=cmd):
                    q.set(q.settings + 5, native)
                    q.uc.mem_write(panel.RAM, bytes([mask, 0]))
                    q.set(q.settings + q.e.grp_cfn_idx, 2)
                    limit = 100 if mask & 2 else (80 if native else 70)
                    for v in (0, 70, 71, 80, 81, 100, 101, 128, 253, 254, 255):
                        q.call(q.tx, 80 if cmd == 189 else 4, cmd, v)
                        ok = v <= limit or (cmd == 188 and mask & 4 and v == 254)
                        self.assertEqual(
                            q.frames[-1],
                            (169, 80 if cmd == 189 else 15, cmd, v if ok else 255),
                        )
                    held = (0 if mask & 2 else 2) | (
                        4 if cmd == 188 and not mask & 4 else 0
                    )
                    self.assertEqual(q.byte(panel.RAM + 1), held)


if __name__ == "__main__":
    unittest.main()
