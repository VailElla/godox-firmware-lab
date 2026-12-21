"""Exercise the small X3 S and N group inputs before the SPI receive loop."""
from __future__ import annotations

import itertools
import struct
import unittest

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R6, UC_ARM_REG_SP,
)

import x3_brand_ttl as brand
from verify_panel_ui import _image
from verify_shoot import _GATE, _Radio

F, R, END = 0x08000000, 0x20000000, 0x20003800


class Pair:
    def __init__(self, device, image, direct):
        self.device = device
        self.radio = _Radio(device, image, direct)
        self.spec = spec = brand.X3_BRAND_SPECS[device]
        hs = spec["hs"]
        self.spi = []
        self.shoe = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        for addr, size in ((F, 0x10000), (R, 0x4000), (0x48000000, 0x10000), (0x40000000, 0x30000)):
            u.mem_map(addr, size)
        u.mem_write(brand.HS_MCU_BASE, image[brand.HS_MAIN_VA_BASE - self.radio.s.base:])

        def stub(cpu, addr, size, ctx):
            if addr == hs["spi1"]:
                self.spi.append(cpu.reg_read(UC_ARM_REG_R0) & 255)
                cpu.reg_write(UC_ARM_REG_R0, self.spi[0] if self.spi[-1] == 255 else 0)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

        gates = [F + a for a in _GATE[device]] + [hs["dly1"], hs["spi1"]]
        if device == "x3s":
            gates.append(F + 0x3f84)  # GPIO cleanup after the exposure transfer
        for entry in gates:
            u.hook_add(UC_HOOK_CODE, stub, begin=entry, end=entry)

    def run_shoe(self, entry):
        u = self.shoe
        u.reg_write(UC_ARM_REG_SP, END + 0x200)
        u.reg_write(UC_ARM_REG_LR, END | 1)
        u.emu_start(entry | 1, END, count=150000)
        if u.reg_read(UC_ARM_REG_PC) != END or u.reg_read(UC_ARM_REG_SP) != END + 0x200:
            raise AssertionError(f"shoe did not return from {entry:#x}")

    def selector(self, restricted):
        radio = self.radio
        u = radio.u
        event = R + 0x29000
        u.mem_write(R + 0xab, bytes([restricted]))
        modes = []
        for i in range(6):
            addr = radio.s.grp_ram + 6 * i
            u.mem_write(addr, bytes([0, 55, 30, 192, 138, 0]))
            # Actual card toggle. Use distinct object handles for each row.
            obj = 0x123456 + i
            u.mem_write(R + 0x41bb8 + 116 * i, struct.pack("<I", obj))
            u.mem_write(event, struct.pack("<4I", 0, 0, 4, obj))
            radio.call(radio.s.hotshoe_fire + 0x2700, event)
            modes.append(u.mem_read(addr, 1)[0])
        return modes

    def prepare(self, groups, direct, fec):
        radio = self.radio
        u = radio.u
        u.mem_write(self.spec["main"]["proto_ram"], bytes([direct]))
        for i, mode in enumerate(groups):
            u.mem_write(radio.s.grp_ram + 6 * i, bytes([int(mode == "T"), 54, fec[i],
                                                       192 if mode != "-" else 0, 138, 0]))
        # D0 has been checksummed and has not yet reached the peripheral.
        u.reg_write(UC_ARM_REG_SP, R + 0x3f000)
        u.emu_start(F + 0x12a75, F + 0x12c1a, count=50000)
        if u.reg_read(UC_ARM_REG_PC) != F + 0x12c1a:
            raise AssertionError("D0 preparation failed")
        payload = bytes(u.mem_read(u.reg_read(UC_ARM_REG_R6), 24))
        if payload[23] != (0xd1 + sum(payload[:23])) & 255:
            raise AssertionError("D0 checksum")
        buf, parser = (0xac, 0x5658) if self.device == "x3s" else (0x2e2, 0x7030)
        self.shoe.mem_write(R + buf, b"\xd0" + payload)
        self.run_shoe(F + parser)
        return payload

    def receive(self, high, raw=70):
        self.spi.clear()
        u = self.shoe
        if self.device == "x3s":
            # Drive the MI parser. Injecting five unrelated bytes directly
            # into the B6/BA builder would fabricate independent inputs.
            u.mem_write(R + 0x55, bytes(range(1, 6)))
            u.mem_write(R + 0x8e, bytes([0, 0, 0, 0, 0, 4, 0, 128, 0, 0x33, 0 if high else 128, 0, 0, 0]))
            self.run_shoe(F + 0x4d7c)
            if u.mem_read(R + 0x55, 5) != b"\x13" * 5:
                raise AssertionError("unexpected MI source")
        else:
            u.mem_write(R + 0x9f, bytes([26 if high else 10, raw, 112, 138]))
            u.mem_write(R + 0xad, b"\x1e")
            u.mem_write(R + 0xb2, b"\0")
            u.mem_write(R + 0xe3, bytes([high]))
            self.run_shoe(self.spec["hs"]["b6_fn"])
        if self.spi[-1] != 255:
            raise AssertionError("Missing acknowledge")
        return self.radio.feed(bytes(self.spi[:-1]))


class Addresses(unittest.TestCase):
    def test_touch(self):
        for name in ("x3s", "x3n"):
            for linear in (False, True):
                image = _image(name, native_ttl=linear)
                for direct in range(2 if linear else 1):
                    q = Pair(name, image, direct)
                    expected = [1, 1, 1, 0, 0, 0] if name == "x3n" and not direct else [1, 1, 1, 1, 1, 0]
                    self.assertEqual(q.selector(0), expected)
                    self.assertEqual(q.selector(1), [1, 1, 1, 0, 0, 0])

    def test_s_source_and_five_compensations(self):
        image = _image("x3s", native_ttl=True)
        for direct, high in itertools.product((0, 1), repeat=2):
            q = Pair("x3s", image, direct)
            base = ((37, 60), (128, 159))[direct][high]
            step = 8 if direct else 10
            for pattern in ("TTTTT", "T-MTT", "---TT"):
                for i in range(5):
                    fec = [30] * 5
                    fec[i] = 40
                    q.prepare(pattern, direct, fec)
                    frames = q.receive(high)
                    value = 0xe5 if direct else 0xb9
                    self.assertEqual([(g, v) for g, k, v in frames if k == value],
                                     [(10 + j, base + (i == j) * step) for j in range(5) if pattern[j] == "T"])

    def test_n_sources_and_switch_back(self):
        image = _image("x3n", native_ttl=True)
        for high, groups in itertools.product((0, 1), ("TTTTT", "TM-TT", "---TT")):
            q = Pair("x3n", image, 1)
            for raw in (70, 82):
                for offset in (-10, 0, 10):
                    data = q.prepare(groups, 1, [30, 30, 30, 30 + offset, 30 - offset])
                    self.assertEqual(data[19], 0)
                    self.assertEqual(data[21], 0)
                    self.assertEqual(q.shoe.mem_read(R + 0x7f, 2), b"\x01\x01")
                    self.assertEqual(q.shoe.mem_read(R + 0x8f, 2), b"\0\0")
                    frames = q.receive(high, raw)
                    levels = {g: v for g, k, v in frames if k == 0xe5}
                    base = (119 if high else 139) + (raw - 70) * 2 // 3
                    self.assertEqual((levels[13], levels[14]),
                                     (base + offset * 8 // 10, base - offset * 8 // 10))
            # Retain intentionally stale TTL bytes to exercise the last
            # sender boundary during a transition, before redraw.
            q.prepare(groups, 0, [30] * 5)
            frames = q.receive(high)
            tail = [(g, k, v) for g, k, v in frames if g in (13, 14)]
            self.assertEqual(tail, [(13, 0xbc, 255), (14, 0xbc, 255)])


if __name__ == "__main__":
    unittest.main()
