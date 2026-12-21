"""End-to-end menu, packet and persistence tests for twelve G1 speedlights."""

from __future__ import annotations

import unittest
from functools import lru_cache
from itertools import product

import common
import fri
from families import avr_controls as panel
from families import avr_direct as ev
from families import g1_fri as avr
from families import shoot_avr
from verify_hss import _original

from devices import load

KEY = 0x6517
NAMES = (
    "ad360iic",
    "ad360iin",
    *(line + mount for line in ("v860ii", "tt685") for mount in "cnsfo"),
)


def stop(_):
    return "stop"


@lru_cache(maxsize=64)
def build(d, mask):
    m = load(d)
    data = _original(d)
    result = m.apply(data, KEY, options=panel.detect(mask))[0]
    common.validate_patch_output(m.DEVICE, data, result)
    return result


class Bench:
    def __init__(self, d, mask=63):
        m = self.m = load(d)
        self.d = d
        self.mask = mask
        self.s = m.SPEC
        self.e = self.s["flash_ext"]
        self.p = self.s["power_spec"]
        self.state = panel.settings(self.s)
        self.first = panel.first(self.s)
        self.options = panel.rows(mask)
        self.off = int(self.e["gr_1based"])
        self.count = 3 if self.off else 5
        self.data = build(d, mask)
        self.image = fri.unpack_fri(self.data)["payload"]
        self.tx = ev.TX[d]
        self.journal = {}
        self.writes = []
        self.events = []
        site = self.tx.entry + (26 if d[-1] in "sfo" else 24)
        word = int.from_bytes(self.image[site : site + 2], "little")
        if word >> 12 not in (12, 13):
            raise AssertionError("radio handoff changed")
        self.radio = site + 2 + 2 * (((word & 4095) ^ 2048) - 2048)
        self.boot()

    def boot(self):
        self.u = u = avr.AvrEmu(
            self.image,
            {
                self.radio: self.record,
                self.e["ee_rd_fn"]: self.read,
                self.e["ee_wr_fn"]: self.write,
            },
        )
        u.load_data_section(self.p["df"])
        self.r = u.sram

    def read(self, u):
        u.regs[24] = self.journal.get((u.regs[24], u.regs[22]), 255)

    def write(self, u):
        k = (u.regs[24], u.regs[22])
        self.journal[k] = u.regs[20]
        self.writes.append(k)

    def record(self, u):
        self.events.append(tuple(u.sram[self.tx.buf : self.tx.buf + 4]))
        for n in range(18, 28):
            u.regs[n] = 0xAD

    def run(self, site, end=None, budget=3000):
        if end is not None:
            self.u.stubs[end] = stop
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
        self.u._push8(0x11)
        self.u._push8(0x22)
        self.run(site, site + 4)
        return self.r[self.state]

    def send(self, g, k, v):
        self.events.clear()
        sp = self.u.sp
        self.u.regs[24], self.u.regs[22], self.u.regs[20] = g, k, v
        self.run(self.tx.entry)
        if self.u.sp != sp:
            raise AssertionError("radio stack not restored")
        return self.events.copy()

    def receive(self, g, k, v):
        sp = self.u.sp
        self.u.regs[24], self.u.regs[22], self.u.regs[20] = g, k, v
        self.run(self.e["rf_entry"] - 4, budget=800)
        if self.u.sp != sp:
            raise AssertionError("RX stack not restored")

    def dial(self, group, up, external=True):
        name = "up" if up else "dn"
        info = self.p["dial_" + name]
        self.r[info["gr_ram"]] = group
        entry = self.e["master_dial_" + name]["addr"] if external else info["start"]
        self.run(entry, info["exit"])
        return self.r[self.p["pwr_arr"] + group]

    def edit(self, ix, down=False):
        site = "cfn_val_dn" if down else "cfn_val_up"
        self.r[self.e["cfn_sel_ram"]] = ix
        self.run(self.e[site], self.e[site + "_exit"])
        return self.r[self.state]

    def page(self, idx):
        start = self.p["fb_addr"]
        self.r[start : start + 1920] = bytes(1920)
        self.r[self.e["cfn_sel_ram"]] = idx
        self.run(self.e["cfn_disp_entry"], budget=130000)
        return bytes(self.r[start : start + 1920])

    def small(self, group, overdrive, local):
        start = self.p["fb_addr"]
        self.r[start : start + 1920] = bytes(1920)
        self.r[self.p["od11_flag"]] = local
        self.r[self.p["multi_ram"]] = 1
        self.r[self.p["pwr_arr"] + group] = 0
        self.r[self.e["wireless_ram"]] = 3
        self.r[self.state + 2 + group] = overdrive
        site = panel.DISPLAY[self.d][-1]
        self.u._set16(30, group)
        self.u._set16(28, group)
        self.run(site - 10, site - 4)
        self.u.regs[24], self.u.regs[22] = 5, 143
        self.run(self.e["spd_fn"], budget=20000)
        if self.r[self.p["od11_flag"]] != local or self.r[self.state + 11]:
            raise AssertionError("OD state escaped the LCD invocation")
        return bytes(self.r[start : start + 1920])


class G1Controls(unittest.TestCase):
    def test_radio_slot_independence(self):
        for did in NAMES:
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

    def test_panel_mask(self):
        self.assertEqual(set(NAMES), set(panel.DISPLAY))
        for mask in range(3, 256, 4):
            self.assertEqual(
                panel.options_byte(panel.detect(mask)), mask if mask & 16 else mask & 63
            )
            self.assertEqual(
                [r[0] for r in panel.rows(mask)],
                [bit for bit in (1, 2, 4, 8) if bit & mask],
            )

    def test_overlay_and_restore(self):
        for d in NAMES:
            with self.subTest(device=d):
                b = Bench(d)
                original = _original(d)
                base, mask = panel.container.restore(b.data, panel.SIZE)
                self.assertEqual(
                    base, avr.apply_spec(b.s, b.m.DEVICE, original, KEY)[0]
                )
                self.assertEqual(mask, b.mask)
                self.assertTrue(all(ok for ok, _ in b.m.verify(b.data, KEY)))
                self.assertLessEqual(len(b.image), panel.LIMIT)
                self.assertEqual(panel.container.data_end(b.image), b.s["payload_size"])
                self.assertEqual(b.r[b.state : b.state + 12], bytes(12))
                for k in (b.tx.entry, -panel.SIZE, -1):
                    wrong = bytearray(b.image)
                    wrong[k] ^= 1
                    bad = fri.repack_fri(b.data, wrong)
                    self.assertFalse(all(ok for ok, _ in b.m.verify(bad, KEY)))

    def test_lcd_edit_and_visible_rows(self):
        for d, mask in product(NAMES, (3, 7, 11, 63)):
            with self.subTest(device=d, mask=mask):
                b = Bench(d, mask)
                count = b.first + len(b.options)
                for key, op, v in (
                    ("cfn_up_wrap", avr._avr_cpi, count),
                    ("cfn_dn_wrap", avr._avr_ldi, count - 1),
                ):
                    site = b.e[key]
                    self.assertEqual(b.image[site : site + 2], op(24, v))
                for idx, (bit, *_) in enumerate(b.options, b.first):
                    before = b.page(idx)
                    self.assertEqual(b.edit(idx), bit)
                    after = b.page(idx)
                    delta = [i for i, (x, y) in enumerate(zip(before, after)) if x != y]
                    line = 9 - 2 * (idx % 4)
                    self.assertTrue(delta)
                    self.assertTrue(
                        all(
                            i // 160 in (line - 1, line) and 32 <= i % 160 <= 62
                            for i in delta
                        )
                    )
                    self.assertEqual(b.edit(idx, True), 0)
                    self.assertEqual(b.page(idx), before)
                    if bit in (4, 8):
                        b.r[b.state + 1] = bit
                        self.assertNotIn(b.page(idx), (before, after))
                        b.r[b.state + 1] = 0
                # Previously last native extension is SHT.
                shot = shoot_avr.flag(b.s, bool(mask & 16))
                b.edit(b.first - 1)
                self.assertEqual(b.r[shot], 1)
                self.assertEqual(b.r[b.state], 0)

    def test_storage_and_reset(self):
        for d in NAMES:
            with self.subTest(device=d):
                b = Bench(d)
                b.journal = {(1, 0): 1, (1, 1): 13, (1, 3): 1}
                self.assertEqual(b.storage("load"), 0)
                for mask in range(16):
                    b.r[b.state] = mask
                    b.storage("save")
                    valid = dict(b.journal)
                    b.storage("save")
                    self.assertNotIn((1, 4), b.writes)
                    self.assertNotIn((1, 5), b.writes)
                    b.boot()
                    self.assertEqual(b.storage("load"), mask)
                    self.assertEqual(b.r[b.e["ext_gr_ram"]], 13)
                    self.assertEqual(b.r[shoot_avr.flag(b.s, True)], 1)
                    for i in range(16):
                        b.journal = dict(valid)
                        b.journal[1, 4 + i // 8] ^= 1 << (i % 8)
                        self.assertEqual(b.storage("load"), 0)
                    b.journal = valid
                b.r[b.state + 1 : b.state + 12] = b"\x01" * 11
                b.storage("reset")
                self.assertEqual(b.r[b.state : b.state + 12], bytes(12))
                self.assertEqual(b.storage("load"), 0)

    def test_manual_and_independent_groups(self):
        for d in NAMES:
            with self.subTest(device=d):
                b = Bench(d)
                b.r[b.e["wireless_ram"]] = 3
                first = b.off
                power = b.p["pwr_arr"]
                gate = b.p["od11_flag"]
                b.r[gate] = 1
                for ix in range(first, first + b.count):
                    b.r[power + ix] = 0
                    self.assertEqual(b.dial(ix, True), 0)
                    self.assertEqual(b.r[b.state + 2 + ix], 0)
                b.r[b.state] = 8
                for ix in range(first, first + b.count):
                    self.assertEqual(b.dial(ix, True), 0)
                    self.assertEqual(b.r[b.state + 2 + ix], 1)
                    for j in range(b.count):
                        # Both a direct full-power request and a local OD
                        # marker must respect only the addressed group.
                        expected = 254 if j + first == ix else 0
                        for request in (0, 254):
                            self.assertEqual(
                                b.send(j, 188, request), [(169, 10 + j, 188, expected)]
                            )
                    self.assertEqual(b.r[gate], 1)
                    b.r[b.state] = 0
                    self.assertEqual(b.send(ix - first, 188, 0)[0][3], 255)
                    self.assertEqual(b.r[b.state + 1], 8)
                    b.r[b.state] = 8
                    self.assertEqual(b.dial(ix, False), 0)
                    self.assertEqual(b.r[b.state + 1], 0)
                    self.assertEqual(b.r[b.state + 2 + ix], 0)
                b.r[b.state] = 0
                if first:
                    b.r[power] = 0
                    b.r[gate] = 0
                    self.assertEqual(b.dial(0, True), 0)
                    self.assertEqual(b.r[gate], 1)
                # Native local M still has its own full-power step.
                b.r[b.e["wireless_ram"]] = 0
                b.r[power] = 0
                b.r[gate] = 0
                self.assertEqual(b.dial(0, True, False), 0)
                self.assertEqual(b.r[gate], 1)

    def test_lcd_od_isolation(self):
        for d in NAMES:
            with self.subTest(device=d):
                b = Bench(d)
                normal = b.small(b.off, 0, 0)
                elevated = b.small(b.off, 1, 0)
                self.assertNotEqual(normal, elevated)
                self.assertEqual(b.small(b.off + 1, 0, 1), normal)
                self.assertEqual(b.small(b.off + 1, 1, 1), elevated)
                self.assertEqual(b.small(b.off, 0, 1), normal)

    def test_minimum_and_wire(self):
        for d, options in product(NAMES, (3, 7, 11, 63)):
            with self.subTest(device=d, options=options):
                b = Bench(d, options)
                b.r[b.e["wireless_ram"]] = 3
                u = 8 if b.p["is_8ev"] else 6
                for selected in (0, 4, 8, 12):
                    b.r[b.state : b.state + 2] = bytes([selected, 0])
                    low = bool(selected & options & 4)
                    od = bool(selected & options & 8)
                    addr = b.p["pwr_arr"] + b.off
                    b.r[addr] = 7 * u
                    self.assertEqual(b.dial(b.off, False), 7 * u + (2 if low else 0))
                    b.r[addr] = 255
                    self.assertEqual(b.dial(b.off, True), 255)
                    for value in (0, 70, 71, 80, 90, 100, 101, 250, 254, 255):
                        ok = (
                            value <= 70
                            or (value <= 100 and low)
                            or (value == 254 and od)
                        )
                        self.assertEqual(
                            b.send(0, 188, value),
                            [(169, 10, 188, value if ok else 255)],
                        )
                        self.assertEqual(
                            b.send(80, 189, value),
                            [(169, 80, 189, value if ok and value != 254 else 255)],
                        )
                    self.assertEqual(b.r[b.state + 1], 12 & ~(options & selected))
                b.r[b.p["od11_flag"]] = 0
                valid = {
                    i * u // 3: (i * 10 + 1) // 3
                    for i in range(31 if options & 4 else 22)
                }
                for raw in range(256):
                    b.u.regs[24] = raw
                    b.run(b.p["enc_eep"]["start"])
                    self.assertEqual(
                        b.u.regs[24], valid.get(raw, 255), (d, options, raw)
                    )

    def test_ttl_handoff_and_restore(self):
        for d in NAMES:
            with self.subTest(device=d):
                b = Bench(d)
                b.r[b.e["wireless_ram"]] = 4
                b.r[b.e["gr_ram"]] = b.off
                profile, base = ev.RX[d]
                energy = base + b.off
                for slot in range(16):
                    group = (10 + slot) & 15
                    b.r[b.e["ext_gr_ram"]] = slot
                    b.r[b.state] = 0
                    for tx in (0, 1):
                        b.r[b.state] = tx
                        b.receive(80, 192, 3)
                        b.receive(group, 185, 46)
                        b.receive((group + 1) & 15, 229, 142)
                        b.receive(80, 229, 87)
                        self.assertEqual((b.r[profile], b.r[energy]), (3, 46))
                        b.receive(group, 229, 128)
                        b.receive(group, 229, 155)
                        self.assertEqual((b.r[profile], b.r[energy]), (1, 155))
                        self.assertEqual(b.edit(b.first + 1), tx | 2)
                        self.assertEqual((b.r[profile], b.r[energy]), (3, 46))
                        b.receive(group, 229, 88)
                        self.assertEqual((b.r[profile], b.r[energy]), (3, 46))
                        b.receive(group, 185, 67)
                        self.assertEqual(b.r[energy], 67)
                        b.edit(b.first + 1, True)
                        b.receive(group, 229, 93)
                        b.receive(group, 185, 45)
                        self.assertEqual((b.r[profile], b.r[energy]), (3, 45))
                    for pref in (0, 2, 3, 12, 15):
                        b.r[b.state] = pref
                        frames = b.send(0, 185, 67)
                        self.assertEqual(
                            [k for _, _, k, _ in frames],
                            [224, 185, 229] if pref & 1 else [185],
                        )
                        self.assertIn((169, 10, 185, 67), frames)
                        self.assertEqual(b.send(80, 185, 255), [(169, 80, 185, 255)])

    def test_s_hss_profile_tail(self):
        for d in NAMES:
            for mask in (3, 63):
                with self.subTest(device=d, mask=mask):
                    b = Bench(d, mask)
                    b.r[b.e["wireless_ram"]] = 4
                    b.r[b.e["gr_ram"]] = b.off
                    b.r[b.e["ext_gr_ram"]] = 0
                    profile, base = ev.RX[d]
                    energy = base + b.off
                    for frame in (
                        (80, 0xC0, 3),
                        (10, 0xB9, 119),
                        (80, 0xE0, 33),
                        (80, 0xE1, 37),
                        (80, 0xB3, 1),
                        (10, 0xE2, 0),
                        (10, 0xE3, 0),
                        (10, 0xE4, 0),
                        (10, 0xE5, 108),
                        (14, 0xE5, 95),
                        (80, 0xC0, 1),
                    ):
                        b.receive(*frame)
                    self.assertEqual((b.r[energy], b.r[profile]), (108, 1))
                    b.edit(b.first + 1)
                    self.assertEqual((b.r[energy], b.r[profile]), (119, 1))
                    b.receive(10, 0xE5, 102)
                    self.assertEqual(b.r[energy], 119)
                    b.receive(80, 0xC0, 3)
                    b.receive(10, 0xB9, 90)
                    self.assertEqual((b.r[energy], b.r[profile]), (90, 3))

    def test_restore_original_slot_after_group_change(self):
        for d in NAMES:
            with self.subTest(device=d):
                b = Bench(d)
                b.r[b.e["wireless_ram"]] = 4
                profile, base = ev.RX[d]
                for slot in range(b.off, b.off + b.count):
                    b.r[b.e["gr_ram"]] = slot
                    b.r[base : base + b.off + b.count] = bytes(
                        range(40, 40 + b.off + b.count)
                    )
                    b.receive(80, 192, 3)
                    b.receive(10, 185, 62)
                    before = b.r[base : base + b.off + b.count]
                    b.receive(10, 229, 142)
                    self.assertEqual(b.r[base + slot], 142)
                    b.r[b.e["gr_ram"]] = b.off + (slot - b.off + 1) % b.count
                    b.edit(b.first + 1)
                    self.assertEqual(b.r[base : base + b.off + b.count], before)
                    self.assertEqual(b.r[profile], 3)
                    b.edit(b.first + 1)

    def test_rx_range_does_not_depend_on_tx(self):
        for d, options in product(NAMES, (3, 63)):
            with self.subTest(device=d, options=options):
                b = Bench(d, options)
                b.r[b.e["wireless_ram"]] = 4
                b.r[b.e["gr_ram"]] = b.off
                u = 8 if b.p["is_8ev"] else 6
                for group in (10, 80):
                    for flags in (0, 3, 12, 15):
                        b.r[b.state] = flags
                        for val in (
                            0,
                            20,
                            70,
                            80,
                            100,
                            101,
                            120,
                            129,
                            130,
                            131,
                            253,
                            254,
                            255,
                        ):
                            b.receive(group, 188, val)
                            if val <= 130:
                                want = u * min(val, 100 if options & 4 else 70) // 10
                            else:
                                want = 0 if val == 254 else 255
                            self.assertEqual(
                                b.r[b.p["pwr_arr"] + b.off], want, (flags, group, val)
                            )
                            self.assertEqual(
                                b.r[b.p["od11_flag"]],
                                int(bool(val == 254 and options & 8)),
                            )


if __name__ == "__main__":
    unittest.main()
