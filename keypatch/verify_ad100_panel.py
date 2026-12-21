"""AD100 Pro V1.2 OLED, address, settings and receive boundaries."""

from __future__ import annotations

import hashlib
import sys
import unittest
from functools import lru_cache
from itertools import product
from pathlib import Path
from unittest.mock import patch

import common
from families import ad100_panel as panel
from verify_panel_ui import SP, R, _original, _Panel

from devices import ad100 as m

KEY = 0x5261
D = "ad100"
PREF = panel.PREF
FB = R + 0x4CC
ITEM = R + 0x17B
ENERGY = R + 0x1BE
PROFILE = R + 0x185
MARK = R + 0x434
PACK = R + 0x454


@lru_cache(maxsize=16)
def build(mask):
    raw = _original(D)
    data = m.apply(raw, KEY, options=panel.detect(mask))[0]
    common.validate_patch_output(m.DEVICE, raw, data)
    return data


class OLED(_Panel):
    def __init__(self, mask=95, legacy=False):
        self.data = build(mask)
        super().__init__(D, m._PANEL.restore(self.data)[0] if legacy else self.data)
        for addr in (0x38AC, 0xB7F0, 0xB578):
            self.hook(addr, self.skip)
        self.set(R + 0x17D, 1)
        self.set(R + 0x17C, 1)
        self.set(m.EXT_GRP_ADDR, 1)

    def get(self, addr):
        return self.uc.mem_read(addr, 1)[0]

    def invoke(self, addr, *args, **kwargs):
        self.call(addr, *args, **kwargs)
        if self.uc.reg_read(SP) != self.stack:
            raise AssertionError(f"Unbalanced frame at {addr:#x}")

    def dial(self, idx, up=True, edit=True):
        self.uc.mem_write(ITEM - 2, bytes([1, edit, idx]))
        self.invoke(0x4880 if up else 0x8A5C)
        return self.get(ITEM), self.get(PREF)

    def render(self, idx, edit=False):
        self.uc.mem_write(FB, bytes(1024))
        self.uc.mem_write(ITEM - 2, bytes([1, edit, idx]))
        self.invoke(0x3F0C)
        return bytes(self.uc.mem_read(FB, 1024))

    def receive(self, g, k, v):
        self.invoke(0xAFC4, g, k, v)
        return self.get(ENERGY), self.get(PROFILE)

    def save(self, pc):
        self.invoke(pc, PACK, end=pc + 4)
        return bytes(self.uc.mem_read(PACK, 32))

    def load(self, data):
        self.uc.mem_write(MARK, bytes(data))
        self.invoke(0xAD80, end=0xAD9C)
        return self.get(PREF)


class Panel(unittest.TestCase):
    def test_source_and_combinations(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "devices/ad100/controls/panel.S").read_bytes() + (
            root / "keypatch/families/studio_receiver.inc"
        ).read_bytes()
        self.assertEqual(hashlib.sha256(source).hexdigest(), panel.asm.SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(panel.asm.CODE).hexdigest(), panel.asm.SHA256)
        for i in range(192):
            self.assertEqual(i, panel.pack(panel.detect(i)))

    def test_g3_package(self):
        from container import build as wrap

        with patch.object(
            sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]
        ):
            from flasher.firmware_probe import inspect_firmware
        for mask in (0, 95, 191):
            data = build(mask)
            base, flags = m._PANEL.restore(data)
            self.assertEqual(flags, mask)
            self.assertEqual(
                base, m._apply_base(_original(D), KEY, options=panel.detect(mask))[0]
            )
            self.assertTrue(all(ok for ok, _ in m.verify(data, KEY)))
            name, outer = common.format_output_names(m.DEVICE, KEY)
            info = inspect_firmware(wrap(data, name), filename=outer)
            self.assertTrue(info.valid, info.errors)
            self.assertEqual(info.format_id, "G3_CONTAINER")
            self.assertEqual(info.payload_size, len(data))
            self.assertLessEqual(panel.BASE + ((len(data) + 1023) & ~1023), panel.LIMIT)
            for i in (0x43D2 - 0x3000, -panel.SIZE + 3, -1):
                damaged = bytearray(data)
                damaged[i] ^= 1
                self.assertFalse(all(ok for ok, _ in m.verify(bytes(damaged), KEY)))

    def test_pages_and_focus(self):
        for mask in (0, 1, 2, 95, 191):
            with self.subTest(mask=mask):
                b = OLED(mask)
                old = OLED(mask, True)
                for i in range(6):
                    self.assertEqual(b.render(i), old.render(i))
                for key in range(2 + int(bool(mask & 1))):
                    b.set(m.KEY_FLAG_ADDR, key)
                    old.set(m.KEY_FLAG_ADDR, key)
                    diff = [
                        i
                        for i, (x, y) in enumerate(zip(b.render(6), old.render(6)))
                        if x != y
                    ]
                    self.assertGreater(len(diff), 10)
                    self.assertTrue(
                        all(i // 128 in (4, 5) and 10 <= i % 128 <= 34 for i in diff)
                    )
                auto = b.render(7)
                edit = b.render(7, True)
                changed = [i for i, (x, y) in enumerate(zip(auto, edit)) if x != y]
                self.assertEqual(
                    changed, [row * 128 + i for row in (4, 5) for i in range(66, 98)]
                )
                self.assertEqual(b.dial(7), (7, 1))
                std = b.render(7)
                diff = [i for i, (x, y) in enumerate(zip(auto, std)) if x != y]
                self.assertGreater(len(diff), 12)
                self.assertTrue(
                    all(i // 128 in (4, 5) and 74 <= i % 128 <= 96 for i in diff)
                )
                self.assertEqual(b.dial(7, False), (7, 0))
                self.assertEqual(b.render(7), auto)

    def test_group_byte_is_not_menu_storage(self):
        for slot in range(1, 17):
            b = OLED()
            b.set(m.EXT_GRP_ADDR, slot)
            b.set(m.KEY_FLAG_ADDR, 2)
            self.assertEqual(b.dial(7, True, False), (0, 0))
            self.assertEqual(b.dial(0, False, False), (7, 0))
            self.assertEqual(b.dial(7), (7, 1))
            self.assertEqual(b.dial(7, False), (7, 0))
            self.assertEqual((b.get(m.EXT_GRP_ADDR), b.get(m.KEY_FLAG_ADDR)), (slot, 2))

    def test_old_new_records_and_clear(self):
        b = OLED()
        old = OLED(legacy=True)
        for entry, mode, key in product(
            (0x980C, 0xB58E), (0, 1, 2, 16, 17, 18), range(3)
        ):
            values = bytes([1, 0, 2, 0, 1, 37, key, 13])
            for bench in (b, old):
                bench.uc.mem_write(m.SETTINGS_BASE, values)
                bench.set(R + 0x175, mode)
            before = old.save(entry)
            self.assertEqual(b.save(entry), before)
            self.assertEqual(b.load(before), 0)
            b.dial(7)
            tagged = b.save(entry)
            self.assertEqual([i for i in range(32) if tagged[i] != before[i]], [1])
            self.assertEqual(b.load(tagged), 1)
            old.load(tagged)
            for bench in (b, old):
                self.assertEqual(bench.get(R + 0x175), mode)
                self.assertEqual(bytes(bench.uc.mem_read(m.SETTINGS_BASE, 8)), values)
            for bit in (32, 64, 128):
                bad = bytearray(tagged)
                bad[1] ^= bit
                self.assertEqual(b.load(bad), 0)
            b.load(tagged)
            b.invoke(0x4B74)
            old.invoke(0x4B74)
            self.assertEqual(b.get(PREF), 0)

    def test_native_handoff(self):
        b = OLED()
        for row in range(16):
            b.set(m.EXT_GRP_ADDR, row + 1)
            g = (row + 10) & 15
            b.receive(80, 192, 3)
            self.assertEqual(b.receive(g, 185, 75), (75, 3))
            self.assertEqual(b.receive((g + 1) & 15, 229, 110), (75, 3))
            self.assertEqual(b.receive(80, 229, 31), (75, 3))
            self.assertEqual(b.receive(g, 229, 100), (100, 1))
            self.assertEqual(b.receive(g, 229, 114), (114, 1))
            b.dial(7)
            self.assertEqual(b.receive(g, 229, 65), (75, 3))
            self.assertEqual(bytes(b.uc.mem_read(m.NTTL_STATE_RAM, 4)), bytes(4))
            b.dial(7)
            self.assertEqual(b.receive(g, 229, 108), (108, 1))
            self.assertEqual(b.receive(80, 192, 1), (108, 1))
            self.assertEqual(b.receive(g, 185, 77), (77, 1))

    def test_manual_and_multi(self):
        for mask in (0, 4, 8, 95, 127):
            b = OLED(mask)
            for pref in (0, 1):
                b.set(PREF, pref)
                for v in range(256):
                    b.receive(10, 188, v)
                    expected = (
                        min(panel.floor(mask), v)
                        if v <= 130
                        else 0
                        if v == 254
                        else 255
                    )
                    self.assertEqual(b.get(R + 0x19D), expected, (mask, v))
                    self.assertEqual(
                        b.get(m.OD11_FLAG_ADDR), int(v == 254 and bool(mask & 16))
                    )
                    b.receive(10, 189, v)
                    self.assertEqual(b.get(R + 0x1A3), min(v, 80) if v <= 130 else 255)


if __name__ == "__main__":
    unittest.main()
