"""Run the appended AVR instructions and their incoming branches on C/N/S."""

from __future__ import annotations

import unittest
from functools import lru_cache
from itertools import product

import common
import fri
from families import avr_direct, panel_fri
from families import g1_fri as avr
from families import x1t_avr as panel
from verify_hss import _original

from devices import load

KEY = 0x6631
RADIO = {"x1tc": 0xA6CA, "x1tn": 0xB4F2, "x1ts": 0x7D00}


@lru_cache(maxsize=6)
def build(did, ar):
    device = load(did)
    source = _original(did)
    raw = device.apply(source, KEY, options={"anti_replay": ar})[0]
    common.validate_patch_output(device.DEVICE, source, raw)
    return raw


def stop(_):
    return "stop"


class Bench:
    def __init__(self, did, ar=True):
        self.d = did
        self.m = load(did)
        self.s = self.m.SPEC
        self.e = self.s["x1t_ext"]
        self.p = self.e["pwr_ext"]
        self.state = panel.STATE[did]
        self.first = panel.menu(self.s)
        self.data = build(did, ar)
        self.image = fri.unpack_fri(self.data)["payload"]
        self.frames = []
        self.mem = {}
        self.writes = []
        self.tx = avr_direct.TX[did]
        self.unit = 8 if did == "x1tc" else 6
        self.u = self.new()

    def new(self):
        u = avr.AvrEmu(
            self.image,
            {
                RADIO[self.d]: self.capture,
                self.e["ee_rd_fn"]: self.read,
                self.e["ee_wr_fn"]: self.write,
            },
        )
        u.load_data_section(self.e["df"])
        return u

    def read(self, u):
        u.regs[24] = self.mem.get((u.regs[24], u.regs[22]), 255)

    def write(self, u):
        key = (u.regs[24], u.regs[22])
        self.mem[key] = u.regs[20]
        self.writes.append((key, u.regs[20]))

    def capture(self, u):
        self.frames.append(tuple(u.sram[self.tx.buf : self.tx.buf + 4]))

    def run(self, addr, *ends):
        u = self.u
        for end in ends:
            u.stubs[end] = stop
        try:
            if not u.run(addr, max_insns=15000) or (ends and u.pc not in ends):
                raise AssertionError((self.d, hex(addr), hex(u.pc), u.stop_reason))
            return u.pc
        finally:
            for end in ends:
                u.stubs.pop(end)

    def transfer(self, kind):
        site = self.e[f"ee_{kind}_end"]
        self.writes.clear()
        self.u._push8(0x46)
        self.u._push8(0x61)
        self.run(site, site + 4)
        if self.u.regs[28:30] != [0x46, 0x61]:
            raise AssertionError("save stack not restored")
        return self.u.sram[self.state]

    def tx_send(self, key, value, group=0):
        self.frames.clear()
        self.u.regs[20], self.u.regs[22], self.u.regs[24] = value, key, group
        before = self.u.sp
        self.run(self.e["send_a9_fn"])
        if self.u.sp != before:
            raise AssertionError("radio stack not restored")
        return self.frames.copy()

    def edit(self, idx, dn=False):
        self.u.sram[self.e["cfn_sel_ram"]] = idx
        name = "cfn_val_dn" if dn else "cfn_val_up"
        self.run(self.e[name], self.e[name + "_exit"])
        return self.u.sram[self.state]

    def display(self, idx, v):
        a = self.e["lcd_buf"]
        self.u.sram[a : a + 20] = bytes(20)
        self.u.regs[30] = idx
        name = "cfn_disp_" + v
        self.run(self.e[name], self.e[name + ("_draw" if v == "v1" else "_done")])
        if v == "v1":
            return tuple(self.u.regs[28:30])
        return bytes(self.u.sram[a : a + 20])

    def dial(self, current, down=False, group=False):
        if group:
            self.u.sram[0x2801] = current
            self.u._set16(22, 0x2800)
            self.u._set16(20, 0x2810)
            self.u.regs[24] = 1
            self.run(self.p["all_dn" if down else "all_up"]["start"])
            return self.u.sram[0x2801]
        values = []
        for target in self.p["dial_dns" if down else "dial_ups"]:
            self.u.regs[30] = current
            self.run(target["addr"], target["exit"])
            values.append(self.u.sram[self.p["cur_pwr"]])
        if len(set(values)) != 1:
            raise AssertionError(values)
        return values[0]


class AVRPanel(unittest.TestCase):
    def test_radio_slot_independence(self):
        for did in RADIO:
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

    def test_pinned_fri_roundtrip(self):
        for d in RADIO:
            with self.subTest(d=d):
                b = Bench(d)
                self.assertEqual(len(b.image), b.s["payload_size"] + panel.SIZE)
                self.assertLessEqual(len(b.image), panel.LIMIT)
                self.assertEqual(panel_fri.data_end(b.image), b.s["payload_size"])
                self.assertEqual(b.u.sram[b.state : b.state + 2], bytes(2))
                self.assertTrue(all(ok for ok, _ in b.m.verify(b.data, KEY)))
                base, mask = panel_fri.restore(b.data, panel.SIZE)
                self.assertEqual(mask, 1)
                self.assertEqual(
                    base, avr.apply_spec(b.s, b.m.DEVICE, _original(d), KEY)[0]
                )
                for i in (b.tx.entry, -panel.SIZE, -18, -2):
                    bad = bytearray(b.image)
                    bad[i] ^= 1
                    corrupt = fri.repack_fri(b.data, bad)
                    self.assertFalse(all(ok for ok, _ in b.m.verify(corrupt, KEY)))
                with self.assertRaises(ValueError):
                    panel_fri.extend(base, bytes(panel.SIZE), len(b.image) - 1)

    def test_menu_and_existing_offsets(self):
        for d, ar in product(RADIO, (False, True)):
            with self.subTest(d=d, ar=ar):
                b = Bench(d, ar)
                for v in ("v1", "v2") if d != "x1ts" else ("v2",):
                    for i in range(3):
                        idx = b.first + i
                        off = b.display(idx, v)
                        self.assertEqual(b.edit(idx), 1 << i)
                        on = b.display(idx, v)
                        self.assertNotEqual(on, off)
                        self.assertEqual(b.edit(idx, True), 0)
                        self.assertEqual(b.display(idx, v), off)
                        b.u.sram[b.state + 1] = 1 << i
                        self.assertNotIn(b.display(idx, v), (off, on))
                        b.u.sram[b.state + 1] = 0
                gr = b.e["gr_ram"]
                patterns = set()
                for index in range(16):
                    self.assertEqual(b.u.sram[gr], index)
                    patterns.add(b.display(b.first - 1, "v2"))
                    b.edit(b.first - 1)
                self.assertEqual((b.u.sram[gr], len(patterns)), (0, 16))

    def test_eeprom_previous_corrupt_and_torn(self):
        for d in RADIO:
            with self.subTest(d=d):
                b = Bench(d)
                self.assertEqual(b.transfer("load"), 0)
                b.mem = {(1, 0): 1, (1, 1): 13}
                self.assertEqual(b.transfer("load"), 0)
                e = b.e
                self.assertEqual(b.u.sram[e["gr_ram"]], 13)
                records = {}
                for mask in range(8):
                    b.u.sram[b.state] = mask
                    b.transfer("save")
                    self.assertTrue(all(k in ((1, 2), (1, 3)) for k, _ in b.writes))
                    b.transfer("save")
                    self.assertEqual(b.writes, [])
                    records[mask] = dict(b.mem)
                    b.u = b.new()
                    self.assertEqual(b.transfer("load"), mask)
                    for j in range(16):
                        b.mem = dict(records[mask])
                        b.mem[1, 2 + j // 8] ^= 1 << (j % 8)
                        self.assertEqual(b.transfer("load"), 0)
                    b.mem = dict(records[mask])
                for old, new in product(range(8), repeat=2):
                    b.mem = dict(records[old])
                    b.mem[1, 2] = records[new][1, 2]
                    self.assertEqual(b.transfer("load"), new if old == new else 0)
                    self.assertEqual(b.u.sram[e["gr_ram"]], 13)
                b.transfer("reset")
                self.assertEqual(b.transfer("load"), 0)
                self.assertEqual(b.u.sram[e["gr_ram"]], 0)

    def test_single_and_group_dial(self):
        for d, ar, group in product(RADIO, (False, True), (False, True)):
            b = Bench(d, ar)
            for native, mask in product((0, 1), range(8)):
                with self.subTest(d=d, ar=ar, group=group, native=native, mask=mask):
                    b.u.sram[b.state] = mask
                    b.u.sram[b.s["settings_base"] + 5] = native
                    lim = 10 if mask & 2 else (8 if native else 7)
                    self.assertEqual(b.dial(2, False, group), 0)
                    self.assertEqual(b.dial(0, False, group), 254 if mask & 4 else 0)
                    self.assertEqual(b.dial(254, True, group), 0)
                    self.assertEqual(b.dial(255, False, group), 255)
                    self.assertEqual(b.dial(119, True, group), 255)
                    self.assertEqual(b.dial(lim * b.unit, True, group), lim * b.unit)
                    self.assertEqual(
                        b.dial((lim * 3 - 1) * b.unit // 3, True, group), lim * b.unit
                    )

    def test_all_manual_encoder_inputs(self):
        for d in RADIO:
            b = Bench(d)
            valid = {(i * b.unit) // 3: (i * 10 + 1) // 3 for i in range(31)}
            valid[254] = 254
            for code in range(256):
                b.u.regs[24] = code
                b.run(b.p["enc_pwr"]["start"])
                self.assertEqual(b.u.regs[24], valid.get(code, 255), (d, code))

    def test_native_all_preflight(self):
        for d in RADIO:
            b = Bench(d)
            c = d == "x1tc"
            up, alt, down, limit, reg = {
                "x1tc": (0x804A, 0x8254, 0, 0x8F1C, 20),
                "x1tn": (0x8904, 0x8B5E, 0x9602, 0x9836, 26),
                "x1ts": (0x5F4C, 0x6152, 0x6B24, 0x6D38, 26),
            }[d]
            for mask, native in product(range(8), range(2)):
                with self.subTest(d=d, mask=mask, native=native):
                    u = b.u
                    u.sram[b.state] = mask
                    u.sram[b.s["settings_base"] + 5] = native
                    minimum = b.unit * (10 if mask & 2 else 7 + native)
                    for value in (0, 2, 254):
                        blocked = value == 254 or (not mask & 4 and value == 0)
                        u._set16(26, 0x2800)
                        u.sram[0x2800] = value
                        b.run(up, up + 4)
                        self.assertEqual(bool(u.z), blocked)
                        ptr, loaded = {
                            "x1tc": (26, 18),
                            "x1tn": (30, 25),
                            "x1ts": (30, 24),
                        }[d]
                        borrow = 0xDB if c else (0xD8 if d == "x1tn" else 0xDD)
                        u._set16(ptr, ((0x28 + borrow) & 255) << 8)
                        u.c = 0
                        b.run(alt, alt + 4)
                        self.assertEqual(u.regs[loaded] == 0, blocked)
                    b.run(limit, limit + 14)
                    self.assertEqual(u.regs[reg], minimum)
                    if c:
                        for site in (0x7F78, 0x8146):
                            u.sram[0x2305:0x2308] = bytes(
                                [4, 254 if mask & 4 else 0, 4]
                            )
                            self.assertEqual(b.run(site, site + 30, 0x835A), 0x835A)
                        for site, offset in ((0x8E08, 0x2305), (0x8E70, 0x23F2)):
                            u.sram[offset : offset + 3] = bytes([4, minimum, 4])
                            self.assertEqual(b.run(site, site + 44, 0x905A), 0x905A)
                    else:
                        addr = down + 8 * native
                        for v in (42, 48, 60):
                            u._set16(26, 0x2800)
                            u.sram[0x2800] = v
                            b.run(addr, addr + 4)
                            self.assertEqual(bool(u.z), v == minimum)

    def test_offset_protocol_and_manual(self):
        for d, ar in product(RADIO, (False, True)):
            b = Bench(d, ar)
            mem = b.u.sram
            for offset, mask in product(range(16), range(8)):
                mem[b.e["gr_ram"]] = offset
                mem[b.state] = mask
                mem[b.s["settings_base"] + 1] = 0
                group = (10 + offset) & 15
                frames = b.tx_send(185, 66)
                self.assertEqual(
                    [k for _, _, k, _ in frames], [224, 185, 229] if mask & 1 else [185]
                )
                self.assertIn((169, group, 185, 66), frames)
                mem[b.s["settings_base"] + 1] = 1
                self.assertEqual(b.tx_send(185, 66), [])
                for native in (0, 1):
                    mem[b.s["settings_base"] + 5] = native
                    limit = 100 if mask & 2 else (80 if native else 70)
                    for v in (0, 70, 71, 80, 90, 100, 101, 253, 254, 255):
                        for cmd in (188, 189):
                            valid = v <= limit or (v == 254 and mask & 4 and cmd == 188)
                            g = 0 if cmd == 188 else 80
                            self.assertEqual(
                                b.tx_send(cmd, v, g),
                                [
                                    (
                                        169,
                                        group if g == 0 else 80,
                                        cmd,
                                        v if valid else 255,
                                    )
                                ],
                            )


if __name__ == "__main__":
    unittest.main()
