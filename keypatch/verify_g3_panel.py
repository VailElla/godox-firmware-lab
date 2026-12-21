"""Native G3 V2.0 panel, record, control packets and slot handoff."""

from __future__ import annotations

import hashlib
import sys
import unittest
from functools import lru_cache
from itertools import product
from pathlib import Path
from unittest.mock import patch

import common
from families import g3_panel as panel
from families import hss_g3
from verify_panel_ui import R4, R5, SP, R, _original, _Panel

from devices import v860iin_g3 as m

D = "v860iin_g3"
KEY = 0x5261
PREF = panel.RAM
POWER = hss_g3.POWER
FRAME = R + 0x501
GROUP = R + 0x434
ENERGY = R + 0x456
PROFILE = R + 0x4A0
LCD = R + 0x7E4
RECORD = R + 0xF64
SCRATCH = R + 0xFAC
ITEM = R + 0x430
H = m.SPEC.cfn_handlers


@lru_cache(maxsize=8)
def build(low=True, ar=True):
    return m.apply(_original(D), KEY, options={"unlock_1024": low, "anti_replay": ar})[
        0
    ]


class Bench(_Panel):
    def __init__(self, low=True, ar=True):
        super().__init__(D, build(low, ar))
        for fn in (*H.stubs, m.SPEC.write_reg, m.SPEC.write_cmd, m.SPEC.delay_us):
            self.hook(fn, self.skip)
        self.frames = []
        self.hook(0x121A4, self.frame)

    def frame(self, u, *_):
        self.frames.append(tuple(u.mem_read(FRAME, 4)))
        self.skip(u)

    def byte(self, addr):
        return self.uc.mem_read(addr, 1)[0]

    def invoke(self, addr, *args):
        self.call(addr, *args)
        if self.uc.reg_read(SP) != self.stack:
            raise AssertionError(f"{addr:#x} unbalanced stack")

    def menu(self, idx, edit=1, inc=True):
        self.uc.mem_write(ITEM - 2, bytes((1, edit, idx)))
        self.invoke(H.inc_entry if inc else H.dec_entry)
        return self.byte(ITEM)

    def save(self):
        self.invoke(0x4D90, SCRATCH)
        return bytes(self.uc.mem_read(SCRATCH, 64))

    def load(self, data):
        self.uc.mem_write(RECORD, bytes(data))
        self.call(0xE910, end=0xE914)
        return self.byte(PREF)

    def page(self, idx):
        self.uc.mem_write(LCD, bytes(1920))
        self.uc.mem_write(ITEM - 2, bytes((1, 0, idx)))
        self.invoke(0x3FF0)
        return bytes(self.uc.mem_read(LCD, 1920))

    def send(self, g, k, v):
        self.frames.clear()
        self.invoke(0xE5B0, g, k, v)
        return self.frames.copy()

    def receive(self, g, k, v):
        self.invoke(0xF35C, g, k, v)
        return (self.byte(ENERGY + self.byte(GROUP)), self.byte(PROFILE))


class G3(unittest.TestCase):
    def test_authored_image(self):
        path = Path(__file__).resolve().parents[1] / "devices" / D / "controls/panel.S"
        self.assertEqual(
            hashlib.sha256(path.read_bytes()).hexdigest(), panel.asm.SOURCE_SHA256
        )
        self.assertEqual(hashlib.sha256(panel.asm.CODE).hexdigest(), panel.asm.SHA256)
        self.assertEqual(panel.SIZE + 80736, m.DEVICE["out_size"])
        self.assertLessEqual(m.DEVICE["base"] + m.DEVICE["out_size"], panel.LIMIT)

    def test_offline_g3_container(self):
        from container import build as wrap

        with patch.object(
            sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]
        ):
            from flasher.firmware_probe import inspect_firmware
            from flasher.proto_g3 import G3_BLOCK_SIZE, pad_g3_block
        name, outer = common.format_output_names(m.DEVICE, KEY)
        for data in (_original(D), build(False), build()):
            manifest = inspect_firmware(wrap(data, name), filename=outer)
            self.assertTrue(manifest.valid, manifest.errors)
            self.assertEqual(manifest.format_id, "G3_CONTAINER")
            self.assertEqual(manifest.payload_size, len(data))
            packed = b"".join(
                pad_g3_block(data[i : i + G3_BLOCK_SIZE])
                for i in range(0, len(data), G3_BLOCK_SIZE)
            )
            self.assertEqual(packed[: len(data)], data)
            self.assertEqual(packed[len(data) :], b"\xff" * (len(packed) - len(data)))
            self.assertLessEqual(m.DEVICE["base"] + len(packed), panel.LIMIT)
            self.assertEqual(
                len(packed) // G3_BLOCK_SIZE, 79 if len(data) == 80736 else 80
            )

    def test_build_roundtrip(self):
        source = _original(D)
        for low, ar in product((False, True), repeat=2):
            with self.subTest(low=low, ar=ar):
                results = set()
                for tx in range(4):
                    opts = {"unlock_1024": low, "anti_replay": ar, "tx_id": str(tx)}
                    image = m.apply(source, KEY, options=opts)[0]
                    common.validate_patch_output(m.DEVICE, source, image)
                    results.add(image)
                    for options in (opts, None):
                        faults = [
                            why
                            for ok, why in m.verify(image, KEY, options=options)
                            if not ok
                        ]
                        self.assertFalse(faults, faults[:2])
                self.assertEqual(len(results), 4 if ar else 1)
                self.assertFalse(
                    all(
                        ok
                        for ok, _ in m.verify(
                            image, KEY, options=opts | {"unlock_1024": not low}
                        )
                    )
                )
                for i in (0x43AE - 0x3000, 0xF36E - 0x3000, -panel.SIZE, -1):
                    damaged = bytearray(image)
                    damaged[i] ^= 1
                    self.assertFalse(all(ok for ok, _ in m.verify(bytes(damaged), KEY)))
                self.assertFalse(all(ok for ok, _ in m.verify(image[:-1], KEY)))

    def test_menu_and_pixels(self):
        for low, ar in product((False, True), repeat=2):
            b = Bench(low, ar)
            last = 12 + low
            self.assertEqual(b.menu(last, 0), 0)
            self.assertEqual(b.menu(0, 0, False), last)
            b.set(R + 0x1039, 1)
            b.set(R + 0xFC, 1)
            b.set(R + 0x103A, 79)
            for idx in range(11, last + 1):
                before = b.page(idx)
                self.assertEqual(b.menu(idx), idx)
                self.assertEqual(b.byte(PREF), 1 << (idx - 11))
                after = b.page(idx)
                self.assertEqual(b.menu(idx, 1, False), idx)
                self.assertEqual(b.byte(PREF), 0)
                self.assertEqual(before, b.page(idx))
                diff = [i for i, (a, c) in enumerate(zip(before, after)) if a != c]
                self.assertGreater(len(diff), 8)
                p = 9 - 2 * (idx % 4)
                self.assertTrue(
                    all(i // 160 in (p, p - 1) and 35 <= i % 160 <= 61 for i in diff)
                )
                self.assertGreater(
                    sum(bool(v) for v in before[160 * p + 120 : 160 * p + 139]), 4
                )
            self.assertEqual(bytes(b.uc.mem_read(R + 0x1039, 2)), b"\x01O")
            self.assertEqual(b.byte(R + 0xFC), 1)
            b.menu(10)
            self.assertEqual(b.byte(R + 0xFC), 0)
            b.menu(9)
            self.assertEqual(b.byte(R + 0x1039), 2 if ar else 0)
            b.set(POWER + 2, 60)
            held = b.page(12)
            b.set(POWER + 2, 42)
            normal = b.page(12)
            self.assertEqual(held != normal, low)
            self.assertTrue(
                all(
                    i // 160 in (6, 7) and 10 <= i % 160 <= 34
                    for i, (a, c) in enumerate(zip(held, normal))
                    if a != c
                )
            )

    def test_native_records_and_reset(self):
        b = Bench()
        for pref, sht in product(range(8), range(2)):
            b.set(PREF, pref)
            b.set(R + 0xFC, sht)
            b.set(R + 0x1039, 2)
            record = b.save()
            self.assertEqual(record[55:60], bytes((2, 0xA7, pref, pref ^ 255, sht)))
            b.set(PREF, 0xFF)
            self.assertEqual(b.load(record), pref)
            self.assertEqual((b.byte(R + 0x1039), b.byte(R + 0xFC)), (2, sht))
            self.assertEqual(Bench(False).load(record), pref & 3)
            for bit in range(24):
                damaged = bytearray(record)
                damaged[56 + bit // 8] ^= 1 << (bit % 8)
                self.assertEqual(b.load(damaged), 0)
            for old in (b"\0" * 3, b"\xff" * 3, b"\xa7\x08\xf7"):
                self.assertEqual(b.load(record[:56] + old + record[59:]), 0)
            b.load(record)
            b.invoke(0x3010)
            self.assertEqual(
                (b.byte(PREF), b.byte(R + 0xFC), b.byte(R + 0x1039)), (0, 0, 0)
            )
            b.load(record)
            b.uc.reg_write(R4, R + 0x1030)
            b.uc.reg_write(R5, 0)
            b.call(0xCBDA, end=0xCBDE)
            self.assertEqual(
                (b.byte(PREF), b.byte(R + 0xFC), b.byte(R + 0x1039)), (0, 0, 0)
            )

    def test_final_driver(self):
        b = Bench()
        for pref in range(8):
            b.set(PREF, pref)
            for g in (0, 1, 2, 80):
                addr = g if g == 80 else 10 + g
                for k in (185, 192, 212, *range(224, 231)):
                    expected = [(169, addr, k, 98)] if k < 224 or pref & 1 else []
                    self.assertEqual(b.send(g, k, 98), expected)
                for k, v in product((188, 189), (0, 68, 70, 73, 100, 101, 254, 255)):
                    out = v
                    if v > 100 or (k == 188 and v > 70 and not pref & 4):
                        out = 255
                    elif k == 189:
                        out = min(v, 70)
                    self.assertEqual(b.send(g, k, v), [(169, addr, k, out)])

    def test_dial_limits(self):
        for pref in range(8):
            b = Bench()
            b.set(PREF, pref)
            b.set(R + 0x402, 1)
            b.set(R + 0x41C, 2)
            b.set(R + 0x431, 3)
            for i in range(4):
                b.set(R + 0x43B, i)
                low = i == 0 or bool(pref & 4)
                for fn, start, end in (
                    (H.dec_entry, 42, 44 if low else 255),
                    (H.inc_entry, 255, 60 if low else 42),
                    (H.inc_entry, 42, 40),
                    (H.dec_entry, 60, 255),
                ):
                    b.set(POWER + i, start)
                    b.set(POWER + 4 + i, 42)
                    b.invoke(fn)
                    self.assertEqual(b.byte(POWER + i), end, (i, pref, start, fn))
                    self.assertEqual(b.byte(PREF), pref)

    def test_receive_limits_and_multi(self):
        for low in (True, False):
            b = Bench(low)
            b.set(GROUP, 1)
            for pref in range(4):
                b.set(PREF, pref)
                for k in (188, 189):
                    offset = 1 if k == 188 else 9
                    limit = 60 if low and k == 188 else 42
                    for val in range(256):
                        b.receive(10, k, val)
                        expect = (
                            255
                            if val > 130
                            else min(
                                limit,
                                2
                                * max(i for i, x in enumerate(hss_g3.WIRE) if x <= val),
                            )
                        )
                        if val == 254 and k == 188:
                            expect = 0
                        self.assertEqual(
                            b.byte(POWER + offset), expect, (low, pref, k, val)
                        )

    def test_direct_handoff(self):
        b = Bench()
        for i, tx, profile in product(range(1, 4), range(2), (1, 3)):
            b.set(PREF, tx)
            b.set(GROUP, i)
            g = i + 9
            b.receive(80, 192, profile)
            self.assertEqual(b.receive(g, 185, 119), (119, profile))
            self.assertEqual(b.receive(80, 229, 15), (119, profile))
            self.assertEqual(b.receive(g + 1, 229, 18), (119, profile))
            self.assertEqual(b.receive(g, 229, 89), (89, 1))
            self.assertEqual(b.receive(g, 229, 108), (108, 1))
            b.set(GROUP, i % 3 + 1)
            b.menu(12)
            self.assertEqual(b.byte(PREF), tx | 2)
            self.assertEqual((b.byte(ENERGY + i), b.byte(PROFILE)), (119, profile))
            b.set(GROUP, i)
            self.assertEqual(b.receive(g, 229, 55), (119, profile))
            b.menu(12)
            for addr, k, v in (
                (80, 224, 33),
                (80, 225, 37),
                (80, 179, 1),
                (g, 226, 0),
                (g, 227, 0),
                (g, 228, 0),
                (g, 229, 108),
                (80, 192, 1),
            ):
                result = b.receive(addr, k, v)
            self.assertEqual(result, (108, 1))
            self.assertEqual(b.receive(g, 185, 47), (47, 1))
            b.receive(g, 229, 92)
            b.receive(80, 192, 3)
            self.assertEqual(b.receive(g, 185, 77), (77, 3))


if __name__ == "__main__":
    unittest.main()
