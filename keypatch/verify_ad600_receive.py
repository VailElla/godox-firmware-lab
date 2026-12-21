"""G1 AD600 and AD600M receivers. The radio match, display and decoder run natively."""

from __future__ import annotations

import sys
import unittest
from functools import lru_cache
from itertools import product
from pathlib import Path
from unittest.mock import patch

import common
import fri
from families import ad600_receive as panel
from families import avr_direct as ev
from families import g1_fri as avr
from verify_hss import _original

from devices import load

KEY = 0x5261
NAMES = tuple(panel.SIZES)


@lru_cache(maxsize=32)
def build(did, mask):
    m = load(did)
    raw = _original(did)
    result = m.apply(raw, KEY, options=panel.detect(mask))[0]
    common.validate_patch_output(m.DEVICE, raw, result)
    return result


class Bench:
    def __init__(self, did="ad600", mask=60):
        self.d = did
        self.m = load(did)
        self.s = self.m.SPEC
        self.e = self.s["flash_ext"]
        self.p = self.s["power_spec"]
        self.gr = self.p["dial_up"]["gr_ram"]
        self.slot = self.e["ext_gr_ram"]
        self.state = panel.STATE
        self.data = build(did, mask)
        self.image = fri.unpack_fri(self.data)["payload"]
        self.eeprom = {}
        self.writes = []
        self.boot()

    def boot(self):
        self.u = avr.AvrEmu(
            self.image, {self.e["ee_rd_fn"]: self.read, self.e["ee_wr_fn"]: self.write}
        )
        self.u.load_data_section(self.p["df"])
        self.r = self.u.sram

    def read(self, u):
        u.regs[24] = self.eeprom.get((u.regs[24], u.regs[22]), 255)

    def write(self, u):
        offset = (u.regs[24], u.regs[22])
        self.eeprom[offset] = u.regs[20]
        self.writes.append(offset)

    def run(self, site, end=None, budget=3000):
        if end is not None:
            self.u.stubs[end] = lambda _: "stop"
        try:
            if not self.u.run(site, max_insns=budget) or (
                end is not None and self.u.pc != end
            ):
                raise AssertionError(
                    (self.d, hex(site), hex(self.u.pc), self.u.stop_reason)
                )
        finally:
            if end is not None:
                self.u.stubs.pop(end)

    def storage(self, op):
        site = self.e["ee_" + op + "_end"]
        self.writes.clear()
        sp = self.u.sp
        self.u._push8(0x11)
        self.u._push8(0x22)
        self.run(site, site + 4)
        if self.u.sp != sp:
            raise AssertionError("EEPROM stack not restored")
        return self.r[self.state]

    def edit(self, down=False):
        key = "cfn_val_dn" if down else "cfn_val_up"
        self.r[self.e["cfn_sel_ram"]] = panel.ITEM
        self.run(self.e[key], self.e[key + "_exit"])
        return self.r[self.state]

    def receive(self, g, k, v):
        sp = self.u.sp
        self.u.regs[24], self.u.regs[22], self.u.regs[20] = g, k, v
        self.run(self.e["rf_entry"] - 4)
        if self.u.sp != sp:
            raise AssertionError("Unbalanced receive stack")

    def page(self, idx):
        start = self.p["fb_addr"]
        self.r[start : start + 1024] = bytes(1024)
        self.r[self.e["cfn_sel_ram"]] = idx
        self.run(self.e["cfn_disp_entry"], budget=130000)
        return bytes(self.r[start : start + 1024])


class Receive(unittest.TestCase):
    def test_complete_builds(self):
        with patch.object(
            sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]
        ):
            from flasher.firmware_probe import inspect_firmware
        for d, mask in product(NAMES, range(0, 64, 4)):
            with self.subTest(d=d, mask=mask):
                b = Bench(d, mask)
                old = _original(d)
                opts = panel.detect(mask)
                base, flags = panel.container.restore(b.data, panel.SIZES[d])
                self.assertEqual(flags, mask)
                self.assertEqual(
                    base, avr.apply_spec(b.s, b.m.DEVICE, old, KEY, options=opts)[0]
                )
                self.assertLessEqual(len(b.image), panel.LIMIT)
                self.assertEqual(panel.container.data_end(b.image), b.s["payload_size"])
                for data in (old, b.data):
                    info = inspect_firmware(data, filename=b.s["filename"])
                    self.assertTrue(info.valid, info.errors)
                    self.assertEqual(info.format_id, "G1_FRI")
                    self.assertFalse(info.warnings)
                    self.assertEqual(info.base_addr, 0)
                    self.assertEqual(
                        info.payload_size, len(fri.unpack_fri(data)["payload"])
                    )
                self.assertTrue(all(ok for ok, _ in b.m.verify(b.data, KEY)))
                self.assertFalse(
                    all(
                        ok
                        for ok, _ in b.m.verify(
                            b.data, KEY, options=panel.detect(mask ^ 4)
                        )
                    )
                )
                self.assertFalse(all(ok for ok, _ in b.m.verify(b.data[:-1], KEY)))

    def test_native_menu(self):
        for mask in (0, 60):
            b = Bench(mask=mask)
            first = b.e["cfn_sel_ram"]
            b.u.regs[24] = 14
            b.run(b.e["cfn_up_wrap"])
            self.assertEqual(b.r[first], 0)
            b.run(b.e["cfn_dn_wrap"])
            self.assertEqual(b.r[first], panel.ITEM)
            baseline, _ = panel.container.restore(b.data, panel.SIZES[b.d])
            stock = Bench(mask=mask)
            stock.image = fri.unpack_fri(baseline)["payload"]
            stock.boot()
            for idx in range(12):
                self.assertEqual(b.page(idx), stock.page(idx))
            b.r[b.e["key_ram"]] = 1
            b.r[b.slot] = 15
            before = b.page(13)
            self.assertNotEqual(before, b.page(12))
            self.assertEqual(b.edit(), 2)
            after = b.page(13)
            diff = [i for i, (a, c) in enumerate(zip(before, after)) if a != c]
            self.assertGreater(len(diff), 6)
            self.assertTrue(all(i % 128 < 76 for i in diff))
            self.assertEqual(b.edit(True), 0)
            self.assertEqual(before, b.page(13))
            self.assertEqual((b.r[b.e["key_ram"]], b.r[b.slot]), (1, 15))
        b = Bench("ad600m")
        base, _ = panel.container.restore(b.data, panel.SIZES[b.d])
        pristine = fri.unpack_fri(base)["payload"]
        self.assertEqual(b.image[: b.e["rf_entry"]], pristine[: b.e["rf_entry"]])

    def test_storage_compatibility_and_reset(self):
        b = Bench()
        key = b.e["key_ram"]
        for pref in (0, 2):
            b.r[b.state] = pref
            b.r[key] = 2
            b.r[b.slot] = 14
            b.storage("save")
            self.assertEqual(
                b.eeprom, {(1, 0): 2, (1, 1): 14, (1, 2): 160 + pref, (1, 3): 95 - pref}
            )
            b.storage("save")
            self.assertFalse(b.writes)
            good = b.eeprom.copy()
            for bit in (*range(16), None):
                b.boot()
                b.eeprom = good.copy()
                if bit is not None:
                    b.eeprom[1, 2 + bit // 8] ^= 1 << (bit % 8)
                self.assertEqual(b.storage("load"), pref if bit is None else 0)
                self.assertEqual((b.r[key], b.r[b.slot], b.r[b.gr]), (2, 14, 1))
            for old in (0, 255):
                b.eeprom[1, 2] = b.eeprom[1, 3] = old
                self.assertEqual(b.storage("load"), 0)
            b.r[b.state] = pref
            self.assertEqual(b.storage("reset"), 0)
            b.boot()
            self.assertEqual(b.storage("load"), 0)
            self.assertEqual((b.r[key], b.r[b.slot]), (0, 1))

    def test_exposure_handoff(self):
        profile, levels = ev.RX["ad600"]
        for mask in (0, 60):
            b = Bench(mask=mask)
            for row in range(1, 17):
                g = (9 + row) & 15
                slot = row if row <= 5 else 1
                b.r[b.slot] = row
                b.r[b.gr] = slot
                b.receive(80, 192, 3)
                b.receive(g, 185, 119)
                b.receive((g + 1) & 15, 229, 62)
                b.receive(80, 229, 3)
                self.assertEqual((b.r[levels + slot], b.r[profile]), (119, 3))
                b.receive(g, 229, 145)
                b.receive(g, 229, 108)
                self.assertEqual((b.r[levels + slot], b.r[profile]), (108, 1))
                b.r[b.gr] = slot % 5 + 1
                self.assertEqual(b.edit(), 2)
                self.assertEqual((b.r[levels + slot], b.r[profile]), (119, 3))
                b.r[b.gr] = slot
                b.receive(g, 229, 76)
                self.assertEqual((b.r[levels + slot], b.r[profile]), (119, 3))
                self.assertEqual(b.edit(True), 0)
                b.receive(g, 229, 108)
                b.receive(80, 192, 1)
                self.assertEqual((b.r[levels + slot], b.r[profile]), (108, 1))
                b.receive(g, 185, 84)
                self.assertEqual((b.r[levels + slot], b.r[profile]), (84, 1))

    def test_address_and_power(self):
        for d, mask in product(NAMES, (0, 4, 8, 60)):
            b = Bench(d, mask)
            od = b.p["od11_flag"]
            for row in range(1, 17):
                g = (row + 9) & 15
                b.r[b.slot] = row
                slot = row if row <= 5 else 1
                b.r[b.gr] = slot
                level = b.p["pwr_arr"] + slot
                for addr in (g, 80):
                    b.receive(addr, 188, 130)
                    self.assertEqual(b.r[level], 80 if mask & 4 else 64)
                    b.receive((g + 1) & 15, 188, 0)
                    self.assertEqual(b.r[level], 80 if mask & 4 else 64)
                    b.receive(addr, 188, 254)
                    self.assertEqual((b.r[level], b.r[od]), (0, int(bool(mask & 8))))
                    b.receive(addr, 188, 255)
                    self.assertEqual((b.r[level], b.r[od]), (255, 0))

    def test_every_power_byte(self):
        for d, mask in product(NAMES, (0, 4, 8, 60)):
            b = Bench(d, mask)
            b.r[b.slot] = b.r[b.gr] = 1
            for cmd in (188, 189):
                target = (
                    b.p["pwr_arr"]
                    if cmd == 188
                    else (0x2F24 if d == "ad600" else 0x2EB4)
                ) + 1
                for val in range(256):
                    b.receive(10, cmd, val)
                    cap = 100 if cmd == 188 and mask & 4 else 80
                    expected = (
                        ((min(val, cap) * 3 + 1) // 10) * 8 // 3
                        if val <= 130
                        else 0
                        if cmd == 188 and val == 254
                        else 255
                    )
                    self.assertEqual(b.r[target], expected, (d, mask, cmd, val))
                    self.assertEqual(
                        b.r[b.p["od11_flag"]],
                        int(cmd == 188 and val == 254 and bool(mask & 8)),
                    )


if __name__ == "__main__":
    unittest.main()
