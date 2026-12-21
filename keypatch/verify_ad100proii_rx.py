"""Run the AD100Pro II V1.07 menu, settings block and both RX functions."""

import unittest
from functools import lru_cache
from itertools import product
from struct import pack, unpack

import common
from unicorn.arm_const import UC_ARM_REG_R12 as IP
from verify_panel_ui import PC, R0, R1, R2, SP, F, R, _original

from devices import ad100proii as m

RADIOS = (F + 0x149A0, F + 0x16024)
KEY = 0x5261
PAGE = R + 0x3E8
PROFILE = R + 0x21
ENERGY = R + 0x60
INDEX = R + 0x91


@lru_cache(None)
def image(key=True, power="1024", od=True):
    raw = _original("ad100proii")
    opts = {"key_menu14": key, "min_power": power, "overdrive_11": od}
    data = m.apply(raw, KEY, options=opts)[0]
    common.validate_patch_output(m.DEVICE, raw, data)
    return data


class Panel:
    def __init__(self, key=True):
        self.u, self.trap, self.calls, _, self.stop, self.call = m._make_menu_uc(
            image(key)
        )
        self.row = 13 + int(key)
        self.set(m.RAM_CUR_PAGE, 2)
        self.set(m.RAM_SEL_ROW, self.row)
        self.u.mem_write(PAGE + 0xF0, pack("<II", 0x5410, 0x6500))
        self.stop(self.trap)
        self.stop(F + 0x12FC4)
        self.call(m.P2_BUILD_TAIL_BL, r4=PAGE)
        self.handles = unpack("<4I", self.u.mem_read(m._RX_POOL, 16))
        self.stop(F + 0x169EE)

    def read(self, ptr):
        return self.u.mem_read(ptr, 1)[0]

    def set(self, ptr, value):
        self.u.mem_write(ptr, bytes([value]))

    def click(self):
        self.call(m.CLICK_DISPATCH_INNER, r4=1)

    def values(self, fn, ptr):
        return [s for f, obj, s, _ in self.calls if f == fn and obj == ptr]

    def receive(self, radio, opcode, value, address=10):
        self.u.reg_write(R1, opcode)
        self.u.reg_write(R2, value)
        self.call(radio, address)
        if self.u.reg_read(PC) != self.trap or self.u.reg_read(SP) != m._UC_SP:
            raise AssertionError("radio did not return with balanced stack")


class Receiver(unittest.TestCase):
    def test_native_menu(self):
        for key in (False, True):
            p = Panel(key)
            row, _icon, title, value = p.handles
            self.assertEqual(len(set(p.handles)), 4)
            self.assertEqual(p.values(m.LVG_STYLE_DEF, value), [m._RX_TEXT + 8] * 2)
            self.assertIn((m.LVG_LABEL, title, m.STYLE_TXT, m._RX_TEXT), p.calls)
            self.assertIn((m.LVG_SET_POS, row, 5, 47 * p.row), p.calls)
            self.assertEqual(p.values(F + 0x2A332, row), [1])
            self.assertEqual(p.values(m.LVG_ATTR6EE, row), [255])
            self.assertEqual(p.u.mem_read(PAGE + 0xF0, 8), pack("<II", 0x5410, 0x6500))
            p.set(m.RAM_SEL_ROW, 12)
            p.call(m.P3_REFRESH_ENTRY, PAGE)
            self.assertEqual(p.values(F + 0x2A332, 0x5410), [1])
            self.assertEqual(p.values(m.LVG_ATTR6EE, row)[-1], 0)
            p.stop(F + 0x16A68)
            p.click()
            self.assertEqual(p.u.reg_read(PC), F + 0x16A68)
            self.assertEqual(p.read(m._RX_PREF), 0)

    def test_wheel_bounds(self):
        for key in (False, True):
            p = Panel(key)
            p.stop(F + 0xDC1C)
            from unicorn.arm_const import UC_ARM_REG_R3 as R3
            from unicorn.arm_const import UC_ARM_REG_R5 as R5

            for i in (12, 13, p.row):
                p.set(m.RAM_SEL_ROW, i)
                p.u.reg_write(R3, m.RAM_SEL_ROW)
                p.u.reg_write(R5, i)
                p.call(m.P1_DOWN_CLAMP)
                self.assertEqual(p.read(m.RAM_SEL_ROW), min(p.row, i + 1))

    def test_click_persist_key_and_reset(self):
        for key, mode in product((False, True), (1, 2, 0x11, 0x1A)):
            p = Panel(key)
            p.set(m.RAM_MODE34, mode)
            p.set(m.KEY_PERSIST_ADDR, 6)
            p.set(m.RAM_VAL_MODE, 1)
            p.click()
            self.assertEqual(p.u.reg_read(PC), F + 0x169EE)
            self.assertEqual(p.read(m.RAM_VAL_MODE), 0)
            self.assertEqual(p.read(m.RAM_REDRAW), 1)
            self.assertEqual(
                p.values(m.LVG_STYLE_DEF, p.handles[3])[-1], m._RX_TEXT + 12
            )
            self.assertEqual(p.read(m.KEY_PERSIST_ADDR), 6)
            self.assertEqual(p.read(m.SHADOW_BASE + 26), mode | 0xA0)
            self.assertEqual(p.read(m.SHADOW_BASE - 32 + 26), mode | 0xA0)
            self.assertEqual(sum(a == m.COMMIT_FN for a, *_ in p.calls), 1)
            q = Panel(key)
            q.u.mem_write(m.SHADOW_BASE, bytes(p.u.mem_read(m.SHADOW_BASE - 32, 32)))
            q.u.reg_write(IP, m.SHADOW_BASE)
            q.stop(F + 0x15C40)
            q.call(F + 0x15C20)
            self.assertEqual(q.read(m._RX_PREF), 1)
            self.assertEqual(q.read(m.RAM_MODE34), mode)
            self.assertEqual(q.read(m.STATE_BYTE), 2 if key else 0)
            self.assertEqual(q.read(m.OD11_FLAG), int(key))
            if key:
                q.set(m.RAM_SEL_ROW, 13)
                q.call(m.P3_REFRESH_ENTRY, PAGE)
                h = unpack("<I", q.u.mem_read(m.POOL_ROW14, 4))[0]
                self.assertEqual(q.values(F + 0x2A332, h), [1])
                q.click()
                self.assertEqual(q.read(m.STATE_BYTE), 0)
                self.assertEqual(q.read(m._RX_PREF), 1)
                self.assertEqual(q.read(m.SHADOW_BASE + 26), mode | 0xA0)
            q.call(F + 0xDF3C)
            q.call(m.PACK_FILL_FN)
            self.assertEqual(q.read(m._RX_PREF), 0)
            self.assertEqual(q.read(m.SHADOW_BASE + 26), 1)
            p.click()
            self.assertEqual(p.read(m.SHADOW_BASE + 26), mode)

    def test_legacy_and_invalid(self):
        for key in (False, True):
            p = Panel(key)
            p.stop(m.K2_RESUME)
            p.u.reg_write(IP, m.SHADOW_BASE)
            for value in range(256):
                p.set(m._RX_PREF, 1)
                p.set(m.SHADOW_BASE + 26, value)
                p.call(F + 0x15C20)
                self.assertEqual(p.u.reg_read(R0), value)
                self.assertEqual(
                    p.read(m._RX_PREF), int((value & 224) == 160 and value & 3 != 3)
                )

    def test_std_both_radios(self):
        for key in (False, True):
            p = Panel(key)
            p.click()
            p.set(PROFILE, 3)
            p.set(ENERGY, 0x81)
            for radio, group, op in product(RADIOS, range(16), range(0xE0, 0xE7)):
                p.set(m.RAM_SETTINGS + 16, group)
                p.receive(radio, op, 0x99, (group + 10) % 16)
                self.assertEqual(p.read(ENERGY), 0x81)
                self.assertEqual(p.read(PROFILE), 3)
                self.assertEqual(p.read(m.TTL_PROFILE), 0)
            for radio in RADIOS:
                p.receive(radio, 0xB9, 0x91, 9)
                self.assertEqual(p.read(ENERGY), 0x91)
                p.receive(radio, 0xB9, 0x81, 9)
                self.assertEqual(p.read(ENERGY), 0x81)

    def test_group_broadcast_and_multiple_energy_slots(self):
        for a, b in (RADIOS, RADIOS[::-1]):
            p = Panel()
            p.set(PROFILE, 3)
            old = bytes(range(0x81, 0x89))
            p.u.mem_write(ENERGY, old)
            for wrong in (0x50, 11):
                p.receive(a, 0xE5, 0xFF, wrong)
                self.assertEqual(p.read(m.TTL_PROFILE), 0)
            for slot in (6, 7, 255):
                p.set(INDEX, slot)
                p.receive(a, 0xE5, 0x97)
                self.assertEqual(p.read(m.TTL_PROFILE), 0)
            for slot in (0, 4, 5, 0, 4):
                p.set(INDEX, slot)
                p.receive(a, 0xE5, 0x97)
                p.receive(b, 0xE5, 0xAB)
                self.assertEqual(p.read(ENERGY + slot), 0xAB)
                self.assertEqual(p.read(PROFILE), 1)
            p.set(ENERGY + 3, 0x71)
            p.click()
            self.assertEqual(p.read(PROFILE), 3)
            self.assertEqual(p.u.mem_read(ENERGY, 8), old[:3] + b"\x71" + old[4:])
            self.assertEqual(p.u.mem_read(m._RX_BACKUP, 16), bytes(16))
            p.click()
            p.receive(a, 0xE5, 0x99)
            p.receive(b, 0xC0, 1)
            self.assertEqual(p.read(m.TTL_PROFILE), 1)
            p.receive(a, 0xC0, 0)
            self.assertEqual(p.read(m.TTL_PROFILE), 0)
            self.assertEqual(p.read(ENERGY + 4), old[4])
            p.receive(a, 0xE5, 0x99)
            p.receive(b, 0xB9, 0x66)
            self.assertEqual(p.read(ENERGY + 4), 0x66)
            self.assertEqual(p.read(m.TTL_PROFILE), 0)

    def test_bc_domain_and_independent_od(self):
        for power, od in product(("256", "512", "1024"), (False, True)):
            u, trap, run = m._make_power_uc(image(True, power, od))
            u.mem_write(m.RAM_MODE34, b"\x11")
            for radio, std, hss in product(RADIOS, (0, 1), (0, 1)):
                u.mem_write(m._RX_PREF, bytes([std]))
                u.mem_write(m.RAM_SETTINGS + 3, bytes([hss]))
                for code in range(256):
                    u.mem_write(m.RAM_VAL116, b"\x25")
                    run(radio, regs=((R0, 10), (R1, 0xBC), (R2, code)), stops=(trap,))
                    limit = {"256": 80, "512": 90, "1024": 100}[power]
                    expect = (
                        min(code, limit) if code <= 130 else (0 if code == 254 else 255)
                    )
                    self.assertEqual(
                        u.mem_read(m.RAM_VAL116, 1)[0],
                        expect,
                        (power, radio, hss, code),
                    )
                    self.assertEqual(
                        u.mem_read(m.OD11_FLAG, 1)[0],
                        int(od and not hss and code == 254),
                    )

    def test_reject_edit(self):
        for key in (False, True):
            opts = common.normalize_options(m.DEVICE, {"key_menu14": key})
            data = image(key)
            for site, old, new in m._rx_edits(opts):
                changed = bytearray(data)
                changed[m._off(site) + len(new) - 1] ^= 1
                self.assertFalse(m.verify(bytes(changed), KEY, False, opts)[0][0])


if __name__ == "__main__":
    unittest.main()
