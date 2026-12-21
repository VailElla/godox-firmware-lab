"""Run native AD400, AD600 Pro and AD1200 menus, storage and A9 handlers."""

from __future__ import annotations

import hashlib
import sys
import unittest
from functools import lru_cache
from itertools import product
from pathlib import Path
from unittest.mock import patch

import common
from families import studio_panel as panel
from unicorn.arm_const import UC_ARM_REG_SP as SP
from verify_panel_ui import R, _original, _Panel

from devices import load

KEY = 0x5261
CACHE = R + 0x34
PREF = CACHE + 2
# Render, framebuffer, native pack, first flash decode loop, commit,
# M, Multi, OD flag, actual group selection.
TARGETS = {
    "ad400": (0x41B0, 0x4E8, 0xC8A8, 0xC01C, 0x7318, 0x133, 0x134, 0x1400, 0x123),
    "ad600pro": (0x4194, 0x394, 0xC874, 0xBD10, 0x7130, 0x13F, 0x140, 0x1834, 0x12F),
    "ad1200": (0x4184, 0x3F4, 0xC908, 0xC078, 0x7664, 0x1A0, 0x1AC, 0x1430, 0x1440),
}


@lru_cache(maxsize=36)
def build(did, mask):
    m = load(did)
    raw = _original(did)
    image = m.apply(raw, KEY, options=panel.detect(mask))[0]
    common.validate_patch_output(m.DEVICE, raw, image)
    return image


class Bench(_Panel):
    def __init__(self, did, mask=29, legacy=False):
        self.m = m = load(did)
        self.d = did
        self.b = b = panel.BOARDS[did]
        self.image = build(did, mask)
        body = m._PANEL.restore(self.image)[0] if legacy else self.image
        super().__init__(did, m._PANEL.split(body))
        (
            self.screen,
            self.fb,
            self.pack,
            self.read,
            self.commit,
            self.power,
            self.multi,
            self.od,
            self.group,
        ) = TARGETS[did]
        self.key = m._KEY_FLAG_ADDR
        self.idx = R + b.index
        if did == "ad600pro":
            self.handlers = (0x4F00, 0x99A0)
            stubs = (0x3990, 0xCB64, 0xDCC8)
        else:
            h = m.SPEC.cfn_handlers
            self.handlers = (h.dec_entry, h.inc_entry)
            stubs = h.stubs
        for fn in stubs:
            self.hook(fn, self.skip)
        for fn in (m.SPEC.write_reg, m.SPEC.write_cmd, m.SPEC.delay_us):
            self.hook(fn, self.skip)
        self.rx = b.receive - (6 if did == "ad1200" else 2)
        self.addr = R + b.record
        self.g(10)

    def g(self, g):
        self.set(R + self.group, (g - 10) & 15 if self.d == "ad1200" else g)

    def byte(self, addr):
        return self.uc.mem_read(addr, 1)[0]

    def rf(self, g, k, v):
        self.call(self.rx, g, k, v)
        if self.uc.reg_read(SP) != self.stack:
            raise AssertionError("RX stack changed")
        return self.byte(R + self.b.energy), self.byte(R + self.b.profile)

    def dial(self, item, up=True, edit=True):
        self.uc.mem_write(self.idx - 2, bytes([1, edit, item]))
        self.call(self.handlers[up])
        if self.uc.reg_read(SP) != self.stack:
            raise AssertionError("C.Fn stack changed")
        return self.byte(self.idx)

    def page(self, item, edit=0):
        self.uc.mem_write(R + self.fb, bytes(3840))
        self.uc.mem_write(self.idx - 1, bytes([edit, item]))
        self.call(self.screen)
        return bytes(self.uc.mem_read(R + self.fb, 3840))

    def save(self):
        self.call(self.pack, end=self.commit)
        return bytes(self.uc.mem_read(self.addr, 0xC0))

    def restore(self, data):
        self.uc.mem_write(self.addr, bytes(data))
        self.call(self.read, 0, self.addr, 0, 0, end=self.b.load + 4)
        return self.byte(PREF)


class Studio(unittest.TestCase):
    def test_source(self):
        path = Path(__file__).resolve().parents[1] / "devices/ad400/controls/panel.S"
        self.assertEqual(
            hashlib.sha256(
                path.read_bytes()
                + (
                    Path(__file__).resolve().parent / "families/studio_receiver.inc"
                ).read_bytes()
            ).hexdigest(),
            panel.asm.SOURCE_SHA256,
        )
        self.assertEqual(hashlib.sha256(panel.asm.CODE).hexdigest(), panel.asm.SHA256)
        self.assertEqual(set(TARGETS), set(panel.BOARDS))
        for i in range(32):
            self.assertEqual(panel.pack(panel.detect(i)), i)

    def test_output_and_old_verifier(self):
        from container import build as container

        with patch.object(
            sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]
        ):
            from flasher.firmware_probe import inspect_firmware
        for d, mask in product(TARGETS, (0, 29)):
            with self.subTest(d=d, mask=mask):
                b = Bench(d, mask)
                src = _original(d)
                upstream, flags = b.m._PANEL.restore(b.image)
                self.assertEqual(flags, mask)
                self.assertEqual(
                    upstream, b.m._apply_base(src, KEY, options=panel.detect(mask))[0]
                )
                self.assertTrue(all(ok for ok, _ in b.m.verify(b.image, KEY)))
                for i in (0x321, -panel.SIZE + 1, -1):
                    wrong = bytearray(b.image)
                    wrong[i] ^= 1
                    self.assertFalse(all(ok for ok, _ in b.m.verify(bytes(wrong), KEY)))
                name, wrapper = common.format_output_names(b.m.DEVICE, KEY)
                manifest = inspect_firmware(
                    container(b.image, name) if wrapper else b.image,
                    filename=wrapper or name,
                )
                self.assertTrue(manifest.valid, manifest.errors)
                self.assertEqual(
                    manifest.format_id, "G2_DFU" if d == "ad600pro" else "G3_CONTAINER"
                )
                self.assertLessEqual(
                    panel.BASE + ((manifest.payload_size + 2047) & ~2047), panel.LIMIT
                )

    def test_display_and_dial(self):
        for d, mask in product(TARGETS, (0, 29)):
            with self.subTest(d=d, mask=mask):
                b = Bench(d, mask)
                old = Bench(d, mask, True)
                last = b.b.last
                for idx in range(12):
                    self.assertEqual(b.page(idx), old.page(idx))
                self.assertEqual(b.dial(last, True, False), 0)
                self.assertEqual(b.dial(0, False, False), last)
                b.set(b.key, 1)
                old.set(b.key, 1)
                b.set(R + b.b.settings + 9, 29)
                for idx in range(12, last):
                    left, right = b.page(idx), old.page(idx)
                    changes = [i for i, (l, r) in enumerate(zip(left, right)) if l != r]
                    self.assertGreater(len(changes), 10)
                    self.assertTrue(all(28 <= i % 240 <= 70 for i in changes))
                off = b.page(last)
                previous = bytes(b.uc.mem_read(R + b.b.settings, 20))
                self.assertEqual(b.dial(last), last)
                self.assertEqual(b.byte(PREF), 1)
                on = b.page(last)
                self.assertNotEqual(on, off)
                self.assertNotEqual(on, b.page(last, 1))
                self.assertTrue(
                    all(
                        140 <= i % 240 <= 160
                        for i, (p, q) in enumerate(zip(on, off))
                        if p != q
                    )
                )
                b.dial(last, False)
                self.assertEqual(b.byte(PREF), 0)
                self.assertEqual(b.page(last), off)
                self.assertEqual(bytes(b.uc.mem_read(R + b.b.settings, 20)), previous)
                self.assertEqual(b.byte(b.key), 1)
                b.dial(last - 1, True)
                self.assertEqual(b.byte(b.key), 2 if mask & 1 else 0)
                self.assertEqual(b.byte(PREF), 0)

    def test_native_record_both_directions(self):
        for d in TARGETS:
            with self.subTest(d=d):
                b = Bench(d)
                old = Bench(d, legacy=True)
                for target in (old, b):
                    target.set(target.key, 2)
                    target.set(R + b.b.settings, 1)
                    target.set(R + b.b.settings + 9, 31)
                before = old.save()
                self.assertEqual(b.save(), before)
                self.assertEqual(b.restore(before), 0)
                b.dial(b.b.last)
                record = b.save()
                self.assertEqual(
                    [i for i, x in enumerate(record) if before[i] != x], [109, 110, 111]
                )
                self.assertEqual(b.restore(record), 1)
                old.restore(record)
                for target in (old, b):
                    self.assertEqual(target.byte(target.key), 2)
                    self.assertEqual(target.byte(R + b.b.settings), 1)
                    self.assertEqual(target.byte(R + b.b.settings + 9), 31)
                for bit in range(24):
                    wrong = bytearray(record)
                    wrong[109 + bit // 8] ^= 1 << (bit % 8)
                    self.assertEqual(b.restore(wrong), 0)
                    self.assertEqual(b.byte(b.key), 2)
                self.assertEqual(b.restore(record), 1)
                b.dial(b.b.last, False)
                self.assertEqual(b.save(), before)
                for pc in b.b.reset:
                    b.restore(record)
                    if d == "ad600pro":
                        b.call(0x527C)
                    else:
                        b.call(pc, 0, 20, 0, 0, end=pc + 4)
                    self.assertEqual(b.byte(PREF), 0)
                    self.assertEqual(b.byte(b.key), 0)

    def test_protocol_switch(self):
        for d in TARGETS:
            b = Bench(d)
            for g in range(16):
                with self.subTest(device=d, group=g):
                    b.g(g)
                    b.rf(80, 192, 3)
                    self.assertEqual(b.rf(g, 185, 71), (71, 3))
                    self.assertEqual(b.rf((g + 1) & 15, 229, 88), (71, 3))
                    self.assertEqual(b.rf(80, 229, 31), (71, 3))
                    self.assertEqual(b.rf(g, 229, 99), (99, 1))
                    self.assertEqual(b.rf(g, 229, 145), (145, 1))
                    b.dial(b.b.last)
                    self.assertEqual(b.byte(PREF), 1)
                    self.assertEqual(b.rf(g, 229, 0), (71, 3))
                    for k in range(224, 231):
                        self.assertEqual(b.rf(80, k, 49), (71, 3))
                    self.assertEqual(
                        bytes(b.uc.mem_read(R + b.b.telemetry, 4)), bytes(4)
                    )
                    b.dial(b.b.last)
                    self.assertEqual(b.rf(g, 229, 108), (108, 1))
                    self.assertEqual(b.rf(80, 192, 1), (108, 1))
                    self.assertEqual(b.rf(g, 185, 91), (91, 1))

    def test_local_limits(self):
        for d, mask in product(TARGETS, (0, 2, 4, 8, 10, 29)):
            b = Bench(d, mask)
            for pref in (0, 1):
                b.set(PREF, pref)
                b.g(4)
                for cmd in (188, 189):
                    addr = R + (b.power if cmd == 188 else b.multi)
                    b.set(addr, 65)
                    b.rf(5, cmd, 0)
                    self.assertEqual(b.byte(addr), 65)
                    cap = 100 if mask & 4 else 90 if mask & 2 else 80
                    if cmd == 189 and d != "ad600pro":
                        cap = 80
                    for v in range(256):
                        b.rf(4, cmd, v)
                        want = (
                            min(v, cap)
                            if v <= 130
                            else 0
                            if v == 254 and cmd == 188
                            else 255
                        )
                        self.assertEqual(b.byte(addr), want, (d, mask, pref, cmd, v))
                        if cmd == 188:
                            self.assertEqual(
                                b.byte(R + b.od), int(v == 254 and bool(mask & 8))
                            )


if __name__ == "__main__":
    unittest.main()
