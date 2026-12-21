"""Replay all 32 channels at the six X3 scanner entries on local firmware."""

from __future__ import annotations

import hashlib
import struct
import unittest
from pathlib import Path

from families.x3_scan import SITES
from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_C1_C0_2,
    UC_ARM_REG_FPEXC,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R4,
    UC_ARM_REG_SP,
)

from devices import load

ROOT = Path(__file__).resolve().parents[1]
F, R = 0x08000000, 0x20000000
BOARDS = {
    "x3c": (0x115A0, 0x23480, 0x13E, 0xED6),
    "x3s": (0x1153C, 0x23368, 0x13E, 0xED2),
    "x3n": (0x1153C, 0x23368, 0x13E, 0xED2),
    "x3f": (0x1153C, 0x23368, 0x13E, 0xED2),
    "x3o": (0x114FC, 0x23324, 0x13A, 0xECE),
    "x3l": (0x11584, 0x233C8, 0x13E, 0xED2),
}


def spec_for(d):
    device = load(d)
    return device.UI_SPEC if hasattr(device, "UI_SPEC") else device.SPEC


def vector(reverse=False):
    raw = bytearray()
    for ch in range(32):
        level = {
            0: 98,
            1: 97,
            2: 96,
            3: 95,
            16: 93,
            17: 92,
            18: 91,
            19: 90,
            20: 89,
            21: 88,
        }.get(ch, 85)
        vals = [level] * 64
        if ch in (3, 21):
            vals[0 if reverse else -1] = 130
        raw.extend(bytes(2 * (75 - s) & 255 for s in vals) * 81)
    return bytes(raw)


def scan(d, image, raw, seed=0):
    spec = spec_for(d)
    entry, spi, state, scores = BOARDS[d]
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(F, 0x200000)
    u.mem_write(spec.base, image)
    u.mem_map(R, 0x60000)
    u.reg_write(UC_ARM_REG_SP, R + 0x5FF00)
    u.reg_write(UC_ARM_REG_C1_C0_2, 15 << 20)
    u.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    u.mem_write(spec.channel_ram, bytes([12]))
    u.mem_write(spec.id_ram, bytes([43]))
    u.mem_write(R + state + 6, b"\1\0\1")
    for loc in (
        spec.write_cmd,
        spec.write_reg,
        spec.set_channel,
        spec.delay,
        spec.sync_fn,
        spec.cc2500_rx_restore,
        spec.cc2500_rx_restore + 0x24,
    ):
        u.mem_write(loc, bytes.fromhex("7047"))
    cursor, data, stop = R + 0x10000, R + 0x20000, R + 0x50000
    if len(raw) != 32 * 81 * 64:
        raise ValueError("expected a full X3 sweep")
    u.mem_write(data, raw)
    u.mem_write(cursor, struct.pack("<I", data))
    u.mem_write(
        F + spi,
        bytes.fromhex("0249 0a68 1078 0132 0a60 7047") + struct.pack("<I", cursor),
    )
    # Vary the caller register across runs. All scanner passes, sorting,
    # percent calculations and recommendation selection run on the CPU.
    u.reg_write(UC_ARM_REG_R4, seed)
    try:
        for _ in range(32 * 81 * 2):
            u.reg_write(UC_ARM_REG_LR, stop | 1)
            u.emu_start(F + entry + 1, stop)
            if u.reg_read(UC_ARM_REG_PC) != stop:
                raise RuntimeError("bad return")
    except Exception as e:
        raise RuntimeError(
            (d, hex(u.reg_read(UC_ARM_REG_PC)), hex(u.reg_read(UC_ARM_REG_LR)))
        ) from e
    if int.from_bytes(u.mem_read(cursor, 4), "little") != data + len(raw):
        raise RuntimeError(
            (
                "count",
                hex(int.from_bytes(u.mem_read(cursor, 4), "little")),
                u.mem_read(R + state, 24).hex(),
            )
        )
    if u.mem_read(R + state + 8, 2) != bytes([0, 100]) or any(
        u.mem_read(R + state + 16, 2)
    ):
        raise RuntimeError("incomplete sweep")
    if (
        u.mem_read(R + state + 2, 2) != bytes([12, 43])
        or u.reg_read(UC_ARM_REG_R4) != seed
    ):
        raise RuntimeError("scan did not restore channel, ID or caller state")
    return tuple(u.mem_read(R + state + 26, 8)), struct.unpack(
        "<32H", u.mem_read(R + scores, 64)
    )


def reference(raw):
    """Use the X3's two truncation steps and 3+5 recommendation quotas."""
    scores = []
    stride = 81 * 64
    for lo in range(0, len(raw), stride):
        total = 0
        for burst in range(lo, lo + stride, 64):
            sample = sorted(
                75 - x // 2 if x < 128 else 75 + (256 - x) // 2
                for x in raw[burst : burst + 64]
            )
            total += sum(sample[8:56]) // 48
        scores.append(total // 81)
    ids = list(range(32))
    for i in range(32):
        for j in range(i + 1, 32):
            if scores[i] > scores[j]:
                scores[i], scores[j] = scores[j], scores[i]
                ids[i], ids[j] = ids[j], ids[i]
    quota = [3, 5]
    result = []
    for channel in reversed(ids):
        bank = channel // 16
        if quota[bank]:
            result.append(channel + 1)
            quota[bank] -= 1
    return tuple(result), tuple(scores)


def images(d):
    device = load(d)
    path = ROOT / device.DEVICE["image"]
    if not path.is_file():
        raise unittest.SkipTest("local X3 images required")
    original = path.read_bytes()
    if hashlib.sha256(original).hexdigest() != device.DEVICE["sha256"]:
        raise AssertionError("unexpected scan input")
    output, _ = device.apply(original, 0x5261)
    return original, output


class ChannelScan(unittest.TestCase):
    def test_position_of_outlier(self):
        normal, reverse = vector(False), vector(True)
        ideal = reference(normal)
        self.assertEqual(ideal, reference(reverse))
        self.assertEqual(ideal[0], (1, 2, 3, 17, 18, 19, 20, 21))
        for d in BOARDS:
            with self.subTest(device=d):
                stock, after = images(d)
                self.assertEqual(scan(d, stock, normal), ideal)
                wrong = scan(d, stock, reverse)
                self.assertEqual(wrong[0][:3], (1, 4, 2))
                self.assertEqual(wrong[1][-4:], (96, 97, 97, 98))
                for samples in (normal, reverse):
                    self.assertEqual(scan(d, after, samples, 0x2000013E), ideal)

    def test_ties_silent_and_two_tails(self):
        # No variation, plus both extremes of the raw byte range. This
        # deliberately tests ties within and across both channel banks.
        empty = bytes(32 * 81 * 64)
        quiet = reference(empty)
        self.assertEqual(quiet, ((32, 31, 30, 29, 28, 16, 15, 14), (75,) * 32))
        raw = bytearray()
        for i in range(32):
            for j in range(81):
                center = (i % 8) * 12
                row = (
                    [127] * 8 + [(center + j + n) % 128 for n in range(48)] + [128] * 8
                )
                raw.extend(row)
        asc = bytes(raw)
        rev = b"".join(asc[i : i + 64][::-1] for i in range(0, len(asc), 64))
        expected = reference(asc)
        self.assertEqual(reference(rev), expected)
        for d in BOARDS:
            with self.subTest(device=d):
                _, after = images(d)
                self.assertEqual(scan(d, after, empty, 0xFFFFFFFF), quiet)
                self.assertEqual(scan(d, after, asc), expected)
                self.assertEqual(scan(d, after, rev, 77), expected)

    def test_instruction_guard(self):
        for d in BOARDS:
            with self.subTest(device=d):
                before, after = images(d)
                off = SITES[d] - spec_for(d).base
                self.assertEqual(after[off : off + 4], bytes.fromhex("4ff00004"))
                self.assertEqual(before[off : off + 4], bytes.fromhex("0cf0ff0c"))
                self.assertTrue(all(ok for ok, _ in load(d).verify(after, 0x5261)))
                restored = bytearray(after)
                restored[off : off + 4] = before[off : off + 4]
                self.assertTrue(
                    any(not ok for ok, _ in load(d).verify(bytes(restored), 0x5261))
                )


if __name__ == "__main__":
    unittest.main()
