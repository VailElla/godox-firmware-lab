"""Execute the real TT350/V350 menu, dial, settings and A9 paths without hardware."""

from __future__ import annotations

import hashlib
import struct
import sys
import unittest
from functools import lru_cache
from itertools import product
from pathlib import Path
from unittest.mock import patch

import cm0_dfuse_native_ttl as native
import common
from families import cm0_dfuse as family
from families import segment_panel as panel
from verify_panel_ui import END, R0, R1, R4, SP, _original, _Panel

from devices import load

MODELS = tuple(
    name + mount
    for name in ("tt350", "v350")
    for mount in ("cnsof" + ("p" if name == "tt350" else ""))
)
KEY = 0x5261
OD = 0x20000FF0
TEMP = 0x20001400


@lru_cache(maxsize=48)
def build(did, value):
    m = load(did)
    data = _original(did)
    out = m.apply(data, KEY, options=panel.detect(value))[0]
    common.validate_patch_output(m.DEVICE, data, out)
    return out


class Bench(_Panel):
    def __init__(self, did, value=63):
        self.m = load(did)
        self.d = did
        self.panel = self.m._PANEL
        self.image = self.panel.payload(build(did, value))
        self.ops = self.panel.sites(value)
        self.p = self.panel.p
        self.c = did.endswith("c")
        self.e = e = self.panel.controls
        self.start = panel.BASE + len(self.image) - panel.SIZE
        self.tx = native._MODEL_SPECS[did]["send_prop"]
        self.rx = native._MODEL_SPECS[did]["rx"]
        self.first = 8 if did[-1] in "of" else 7
        self.index = 0x2000014C if self.p else e.cfn_idx_addr
        self.mp = e._UI_MP_ADDR if self.p else e.ui_mp
        self.base = e._UI_BASE_ADDR if self.p else e.ui_base
        super().__init__(did, self.image)

    def byte(self, where):
        return self.uc.mem_read(where, 1)[0]

    def field(self, name):
        return self.word(self.start + panel.asm.OFFSETS["cfg_" + name])

    def site(self, name, *args):
        a = self.ops[name]
        return self.call(a, *args, end=a + 4)

    def edit(self, row, direction):
        self.set(self.index, row)
        self.uc.reg_write(R4, self.index - 24)
        self.uc.mem_write(self.stack + 20, struct.pack("<I", END | 1))
        self.call(self.ops[direction])
        if self.uc.reg_read(SP) != self.stack + 24:
            raise AssertionError("menu stack imbalance")

    def dial(self, g, ui, flags, up=False, local=False):
        st = TEMP
        self.set(st + 26, 0 if local else 3)
        self.set(panel.RAM, flags)
        self.set(self.mp + g, ui)
        self.set(
            self.base + g, 42 if ui == 255 else family._tt350_base_from_ui(self.c, ui)
        )
        self.uc.mem_write(OD, bytes([0, 0, 0, 0, 30, 0] if self.p else [0, 30]))
        name = "k" + ("u" if up else "d") + "_"

        def addr(suffix):
            label = name + suffix
            return getattr(self.e, "_" + label.upper() if self.p else label)

        for i, v in ((4, st), (7, self.mp), (5, self.mp), (6, g)):
            self.uc.reg_write(R0 + i, v)
        self.call(addr("l" if local else "m"), g, g, end=addr("exit"))
        return self.byte(self.mp + g), self.byte(OD + (g if self.p else 0))

    def store(self, st, flags, second=False):
        self.set(panel.RAM, flags)
        if self.p:
            self.set(self.m.SPEC.settings_base, st)
            self.site("save_p2" if second else "save_p", TEMP)
            return self.byte(TEMP + 46)
        self.set(TEMP, st)
        self.uc.reg_write(R0 + 6, TEMP)
        self.uc.reg_write(R4, 19)
        self.site("ee_store", 0)
        return self.uc.reg_read(R1)

    def read(self, record):
        self.uc.mem_write(panel.RAM, b"\xff\xff")
        if self.p:
            addr = self.m.SPEC.settings_base
            self.set(addr, record)
            self.site("load_p")
            st = self.byte(addr)
        else:
            self.set(TEMP + 8, 1)
            self.uc.reg_write(R0 + 5 if self.c else R4, TEMP)
            self.uc.reg_write(R0 + 6, TEMP + 8)
            self.site("ee_load", record)
            st = self.byte(TEMP)
        return st, self.byte(panel.RAM), self.byte(panel.RAM + 1)


class SegmentPanel(unittest.TestCase):
    def test_radio_slot_independence(self):
        for did in MODELS:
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

    def test_source_and_table(self):
        source = Path(__file__).resolve().parents[1] / "devices/tt350s/controls/panel.S"
        self.assertEqual(
            hashlib.sha256(source.read_bytes()).hexdigest(), panel.asm.SOURCE_SHA256
        )
        self.assertEqual(hashlib.sha256(panel.asm.CODE).hexdigest(), panel.asm.SHA256)
        self.assertLessEqual(len(panel.asm.CODE) + panel.TRAILER, panel.SIZE)
        for v in range(256):
            if v & 3 in (0, 3):
                self.assertEqual(panel.flags(panel.detect(v)), v if v & 16 else v & 63)
                self.assertEqual(
                    list(panel.rows(v, False)[::8]), [i for i in (1, 2, 4, 8) if i & v]
                )

    def test_offline_flasher_range(self):
        from container import build as wrap

        with patch.object(
            sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]
        ):
            from flasher.firmware_probe import inspect_firmware
            from flasher.proto_g2 import (
                G2ProtocolError,
                parse_dfuse_memory_layout,
                validate_g2_range_against_sectors,
            )
        layout = parse_dfuse_memory_layout(
            "@Internal Flash /0x08000000/06*002Ka,26*002Kg"
        )
        for did in MODELS:
            with self.subTest(device=did):
                b = Bench(did)
                name, outer = common.format_output_names(b.m.DEVICE, KEY)
                raw = build(did, 63)
                info = inspect_firmware(
                    wrap(raw, name) if outer else raw, filename=outer or name
                )
                self.assertTrue(info.valid, info.errors)
                self.assertEqual(info.payload_size, len(b.image))
                if b.p:
                    self.assertEqual(info.format_id, "G3_CONTAINER")
                    continue
                self.assertEqual(info.format_id, "G2_DFU")
                self.assertEqual(info.base_addr, panel.BASE)
                pages = validate_g2_range_against_sectors(
                    layout, info.base_addr, info.payload_size
                )
                self.assertGreaterEqual(min(pages), panel.BASE)
                self.assertLessEqual(max(pages) + 2048, panel.LIMIT)
        with self.assertRaises(G2ProtocolError):
            validate_g2_range_against_sectors(
                layout, panel.BASE, panel.LIMIT - panel.BASE + 1
            )

    def test_images_and_verifier(self):
        for did in MODELS:
            with self.subTest(device=did):
                b = Bench(did)
                self.assertLessEqual(b.start + panel.SIZE, panel.LIMIT)
                self.assertLess(b.stack, panel.RAM)
                out = build(did, 63)
                self.assertTrue(all(ok for ok, _ in b.m.verify(out, KEY)))
                self.assertFalse(
                    all(ok for ok, _ in b.m.verify(out, KEY, {"native_ttl": False}))
                )
                undo, mask = b.panel.restore(out)
                self.assertEqual(mask, 63)
                self.assertEqual(undo, b.m._base_apply(_original(did), KEY)[0])
                for pos in (
                    b.ops["wire"] - panel.BASE,
                    -panel.SIZE + 12,
                    -panel.TRAILER,
                    -2,
                ):
                    image = bytearray(b.image)
                    image[pos] ^= 1
                    damaged = b.panel.emit(out, image)
                    self.assertFalse(all(ok for ok, _ in b.m.verify(damaged, KEY)))

    def test_rows_blink_and_edit(self):
        for did in MODELS:
            for value in (0, 7, 8, 63):
                with self.subTest(device=did, build=value):
                    b = Bench(did, value)
                    digits = []

                    def draw(u, *_, digits=digits):
                        digits.append((u.reg_read(R0), u.reg_read(R1)))

                    b.hook(b.e._DIGIT_DRAW_ADDR if b.p else b.e.digit_draw, draw)

                    def render(edit=0, blink=1, b=b, digits=digits):
                        digits.clear()
                        b.set(b.index - 1, edit)
                        b.set(b.field("blink") + 1, blink)
                        b.call(b.ops["render"] - 14)
                        self.assertEqual(
                            [p for _, p in digits], [17, 15, 13, 11][: len(digits)]
                        )
                        return tuple(v for v, _ in digits)

                    expected = [
                        (1, 21, 27, 5, 21, 27, 1),
                        (2, 31 if b.p else 30, 27, 10, 0, 5, 21),
                        (4, 27, 25, 0, 15, 0, 26),
                        (8, 25, 13, 0, 15, 0, 26),
                    ]
                    selected = [row for row in expected if row[0] & value]
                    for name in ("dec_wrap", "inc_wrap"):
                        self.assertEqual(
                            b.byte(b.ops[name]), b.first + len(selected) - 1
                        )
                    for ix, (bit, x, y, a, k, v, w) in enumerate(selected, b.first):
                        b.set(b.index, ix)
                        self.assertEqual(render(), (x, y, a, k))
                        self.assertEqual(render(1, 0), (x, y))
                        b.uc.mem_write(native.NTTL_RAM_ADDR, b"\x55" * 7)
                        cache = b.field("buffer") - 6
                        b.uc.mem_write(cache - 1, b"\x11" * 5)
                        b.edit(ix, "inc")
                        self.assertEqual(
                            b.uc.mem_read(cache - 1, 5),
                            b"\x11" + (b"\xfd" if bit >= 4 else b"\x11") * 3 + b"\x11",
                        )
                        self.assertEqual(b.byte(panel.RAM), bit)
                        self.assertEqual(
                            b.byte(native.NTTL_RAM_ADDR), 0 if bit == 2 else 0x55
                        )
                        self.assertEqual(render(1, 1), (x, y, v, w))
                        b.edit(ix, "dec")
                        self.assertEqual(b.byte(panel.RAM), 0)
                        if bit in (4, 8):
                            b.set(panel.RAM + 1, bit)
                            self.assertEqual(render(), (x, y, 28, 27))
                            b.set(panel.RAM + 1, 0)

    def test_storage_faults_and_reset(self):
        for did in MODELS:
            with self.subTest(device=did):
                b = Bench(did)
                for st, mask in product(range(2), range(16)):
                    record = b.store(st, mask)
                    self.assertEqual(b.read(record), (st, mask, 0))
                    if b.p:
                        self.assertEqual(b.store(st, mask, True), record)
                    if mask == 0:
                        self.assertEqual(record, st)
                    else:
                        self.assertEqual(record.bit_count() % 2, 0)
                    for i in range(8):
                        self.assertEqual(b.read(record ^ (1 << i))[1:], (0, 0))
                self.assertEqual(b.read(255)[1:], (0, 0))
                b.uc.mem_write(panel.RAM, b"\x0f\x0c")
                b.hook(b.field("reset"), b.skip)
                b.site("reset", 19, 0)
                self.assertEqual(b.uc.mem_read(panel.RAM, 2), bytes(2))
                if not b.p:
                    b.set(TEMP, 31)
                    b.uc.reg_write(R0 + 6, TEMP)
                    b.uc.reg_write(R4, 20)
                    b.set(panel.RAM, 15)
                    b.site("ee_store", 31)
                    self.assertEqual(b.uc.reg_read(R1), 31)

    def test_master_dial_and_local_row(self):
        for did in MODELS:
            with self.subTest(device=did):
                b = Bench(did)
                minimum = 56 if b.c else 42
                for g in range(0 if b.c else 1, 3 if b.c else 4):
                    self.assertEqual(
                        b.dial(g, minimum, 0), (255 if b.c else minimum, 0)
                    )
                    self.assertEqual(b.dial(g, minimum, 4), (minimum + 2, 0))
                    self.assertEqual(b.dial(g, 255, 0, True), (minimum, 0))
                    self.assertEqual(b.dial(g, 255, 4, True), (80 if b.c else 60, 0))
                    self.assertEqual(b.dial(g, 0, 0, True), (0, 0))
                    self.assertEqual(b.dial(g, 0, 8, True), (0, 1 if b.p else 1 << g))
                    self.assertEqual(b.dial(g, 2, 8, True), (0, 0))
                if not b.c:
                    self.assertEqual(b.dial(0, 0, 0, True), (0, 1))
                self.assertEqual(b.dial(0, minimum, 0, local=True), (minimum + 2, 0))
                self.assertEqual(b.dial(0, 0, 0, True, True), (0, 1))

    def test_fifo_after_converter(self):
        for did in MODELS:
            with self.subTest(device=did):
                b = Bench(did)
                sent = []

                def capture(u, *_, b=b, sent=sent):
                    sent.append(bytes(u.mem_read(b.field("buffer"), 4)))
                    b.skip(u)

                b.hook(b.field("radio"), capture)
                for mask in (0, 1, 2, 4, 8, 15):
                    b.uc.mem_write(panel.RAM, bytes([mask, 0]))
                    sent.clear()
                    for g, k, v in ((80, 224, 32), (1, 185, 42), (1, 229, 84)):
                        b.call(b.tx, g, k, v)
                    expected = [b"\xa9\x0b\xb9\x2a"]
                    if mask & 1:
                        expected = [b"\xa9\x50\xe0\x20", *expected, b"\xa9\x0b\xe5\x54"]
                    self.assertEqual(sent, expected)
                    for val in (0, 70, 71, 100, 101, 253, 254, 255):
                        b.call(b.tx, 0, 188, val)
                        ok = (
                            val <= 70
                            or (val <= 100 and mask & 4)
                            or (val == 254 and mask & 8)
                        )
                        self.assertEqual(
                            sent[-1], bytes([169, 10, 188, val if ok else 255])
                        )
                    self.assertEqual(b.byte(panel.RAM + 1), 12 & ~mask)
                g = 0 if b.c else 1
                b.set(OD + 1 if b.p else OD, 1 if b.p else 1 << g)
                for mask in (0, 8):
                    b.set(panel.RAM, mask)
                    b.call(b.tx, 0, 188, 0)
                    self.assertEqual(sent[-1][-1], 254 if mask else 255)

    def test_receiver_preferences_and_invalid_manual(self):
        for did in MODELS:
            for value in (0, 63):
                with self.subTest(device=did, build=value):
                    b = Bench(did, value)
                    g = 0 if b.c else 1
                    rx = b.rx
                    b.set(rx["sgrp_addr"], g)
                    b.set(rx["mode_addr"], 1)
                    for mask in (0, 1, 2, 3, 12):
                        b.set(panel.RAM, mask)
                        b.uc.mem_write(native.NTTL_RAM_ADDR, bytes(7))
                        b.call(rx["a9_entry"], 80, 224, 32)
                        b.call(rx["a9_entry"], 10, 185, 57)
                        slot = rx["ttl_ram"] + g
                        stock = b.byte(slot)
                        b.call(rx["a9_entry"], 10, 229, 112)
                        active = bool(value & 1 and not (mask & 2))
                        self.assertEqual(
                            b.byte(native.NTTL_RAM_ADDR), 32 if active else 0
                        )
                        self.assertEqual(
                            b.byte(native.NTTL_RAM_ADDR + 5), 112 if active else 0
                        )
                        self.assertEqual(b.byte(slot) != stock, active)
                        for val in (
                            0,
                            50,
                            70,
                            80,
                            100,
                            101,
                            120,
                            129,
                            130,
                            131,
                            190,
                            253,
                            254,
                            255,
                        ):
                            b.call(rx["a9_entry"], 10, 188, val)
                            if val <= 130:
                                expected = (
                                    min(val, 100 if value & 4 else 70)
                                    * (8 if b.c else 6)
                                    // 10
                                )
                            else:
                                expected = 0 if val == 254 else 255
                            self.assertEqual(b.byte(b.mp + g), expected)


if __name__ == "__main__":
    unittest.main()
