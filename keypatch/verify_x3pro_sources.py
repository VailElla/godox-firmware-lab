"""Replay the X3 Pro group selectors and both processors upstream of radio I/O.

In particular, never synthesise five distinct S readings inside the shoe
to conclude that five measurements exist. Feed the camera packet parser
and observe who writes the five fields. No images are bundled.
"""

from __future__ import annotations

import hashlib
import itertools
import sys
import unittest
from pathlib import Path

import x3pro_native_ttl as ttl
from unicorn import (
    UC_ARCH_ARM,
    UC_HOOK_CODE,
    UC_HOOK_MEM_WRITE,
    UC_MODE_MCLASS,
    UC_MODE_THUMB,
    Uc,
)
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)
from verify_hss import _original

from devices import load

ROOT = Path(__file__).resolve().parents[1]
F, R = 0x08000000, 0x20000000
FEC_ZERO = (30,) * 5


class Core:
    def __init__(self, regions, end):
        self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        for start, length in regions:
            self.u.mem_map(start, length)
        self.end = end

    def hook(self, address, callback):
        self.u.hook_add(UC_HOOK_CODE, callback, begin=address, end=address)

    def call(self, address, arg=0):
        u = self.u
        u.reg_write(UC_ARM_REG_SP, self.end + 0x200)
        u.reg_write(UC_ARM_REG_LR, self.end | 1)
        u.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        for i in range(8):
            u.reg_write(UC_ARM_REG_R0 + i, arg if i == 0 else 0)
        u.emu_start(address | 1, self.end, count=200000)
        if (
            u.reg_read(UC_ARM_REG_PC) != self.end
            or u.reg_read(UC_ARM_REG_SP) != self.end + 0x200
        ):
            raise AssertionError(f"Unfinished call to {address:#x}")

    def put(self, addr, values):
        self.u.mem_write(
            addr, bytes([values]) if isinstance(values, int) else bytes(values)
        )

    def read(self, addr, length):
        return bytes(self.u.mem_read(addr, length))

    @staticmethod
    def ret(u, addr, size, ctx):
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)


class Transmitter:
    def __init__(self, device, controls=False, stock=False):
        mod = load(device)
        self.spec = sp = ttl.get_spec(device)
        hs = sp.hs_spec
        raw = _original(device)
        base = mod.SPEC.base
        off = hs.hs_main_va_base - base
        if hashlib.sha256(raw[off : off + hs.hs_img_size]).hexdigest() != hs.hs_sha256:
            raise AssertionError("Wrong hotshoe image")
        opts = {"group_controls": controls, "native_ttl": True}
        image = raw if stock else mod.apply(raw, 0x2610, options=opts)[0]
        self.main = main = Core(
            (
                (F, 0x200000),
                (R, 0x40000),
                (0x20180000, 0x10000),
                (0x42020000, 0x2000),
                (0x46002000, 0x1000),
            ),
            R + 0x3E000,
        )
        self.shoe = shoe = Core(
            (
                (F, 0x10000),
                (R, 0x4000),
                (0x48000000, 0x10000),
                (0x40000000, 0x30000),
                (0xE000E000, 0x2000),
            ),
            R + 0x3800,
        )
        main.put(base, image)
        shoe.put(hs.hs_flash_base, image[off : off + hs.hs_img_size])
        self.props, self.tx, self.acks, self.writes = [], [], [], []

        def radio(u, a, n, ctx):
            self.props.append(
                tuple(u.reg_read(UC_ARM_REG_R0 + i) & 255 for i in range(3))
            )
            main.ret(u, a, n, ctx)

        def spi(u, a, n, ctx):
            self.tx.append(u.reg_read(UC_ARM_REG_R0) & 255)
            u.reg_write(UC_ARM_REG_R0, self.tx[0] if self.tx[-1] == 255 else 0)
            shoe.ret(u, a, n, ctx)

        def capture(u, access, a, size, value, ctx):
            self.writes.append((u.reg_read(UC_ARM_REG_PC) - F, a - R, size, value))

        def ack(u, a, n, ctx):
            self.acks.append(
                main.read(
                    u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R0 + 1) & 255
                )
            )
            main.ret(u, a, n, ctx)

        for fn in (*hs.b6_noop_stubs, hs.dly1_va, hs.dly0_va):
            shoe.hook(fn, shoe.ret)
        for fn in (hs.spi0_va, hs.spi1_va):
            shoe.hook(fn, spi)
        if device == "x3pros":
            shoe.hook(F + 0x3F84, shoe.ret)  # peripheral cleanup after B6/BA
            shoe.u.hook_add(UC_HOOK_MEM_WRITE, capture, begin=R + 0x57, end=R + 0x5B)
        for fn in (sp.delay_us_tim_fn, sp.hs_master_tx_fn, sp.hotshoe_prearm_fn):
            main.hook(fn, main.ret)
        main.hook(sp.send_prop_fn, radio)
        main.hook(sp.spi_slave_tx_fn, ack)

    def configure(self, pattern, proto, fec=FEC_ZERO):
        """Build D0 on the main, then consume the resulting frame on the shoe."""
        m, s, sp = self.main, self.shoe, self.spec
        m.put(sp.g_groups, bytes(160))
        for i, mode in enumerate(pattern):
            flags = 0 if mode == "-" else 0xC0
            m.put(sp.g_groups + i * 10, [int(mode == "T"), 32, fec[i], flags] + [0] * 6)
        m.put(ttl.TTL_PROTO_RAM, proto)
        m.put(sp.d0_buf_ram, bytes(24))
        m.call(sp.d0_build_fn)
        frame = m.read(sp.d0_buf_ram, 24)
        if frame[23] != (0xD1 + sum(frame[:23])) & 255:
            raise AssertionError("Incorrect D0 checksum")
        address, parser = {"x3pros": (0xB0, 0x5684), "x3pron": (0x2E2, 0x7128)}[
            sp.device_id
        ]
        s.put(R + address, b"\xd0" + frame)
        s.call(F + parser)
        if s.read(sp.hs_spec.mode_ram, 1) != bytes([proto]):
            raise AssertionError("Wrong protocol on shoe")
        return frame

    def receive(self):
        """Replay SPI one byte at a time up to the actual radio sender."""
        m, sp = self.main, self.spec
        if not self.tx or self.tx[-1] != 255:
            raise AssertionError("Incomplete SPI transfer")
        frame = bytes(self.tx[:-1])
        self.props.clear()
        self.acks.clear()
        m.put(sp.rx_idx_ram, 0)
        m.put(sp.rx_buf_ram, bytes(26))
        m.put(sp.rx_flag1_ram, 0)
        m.put(sp.rx_flag2_ram, 0)
        m.put(R + 0x85, 1)
        m.put(sp.g_sys_cfg + 7, 0)
        for b in frame:
            m.call(sp.spi_rx_fn, b)
        if self.acks != [frame[:1]]:
            raise AssertionError((frame, self.acks))
        return frame

    def camera_s(self, mi9, hss):
        s = self.shoe
        self.writes.clear()
        self.tx.clear()
        s.put(R + 0x57, [1, 2, 3, 4, 5])  # distinct canaries
        s.put(R + 0x92, [0, 0, 0, 0, 0, 4, 0, 128, 0, mi9, 0 if hss else 128, 0, 0, 0])
        s.call(F + 0x4D7C)
        return self.receive()

    def camera_n(self, raw, hss):
        # Enter at the three-value boundary, before B6/BA generation.
        s = self.shoe
        self.tx.clear()
        s.put(R + 0x9F, [0x1A if hss else 0x0A, *raw])
        s.put(R + 0xAD, 30)
        s.put(R + 0xB2, 0)
        s.put(R + 0xE3, int(hss))
        s.call(self.spec.hs_spec.b6_fn_va)
        return self.receive()

    def values(self, proto):
        return [
            (group, value)
            for group, key, value in self.props
            if key == (0xE5 if proto else 0xB9)
        ]


class Sources(unittest.TestCase):
    def test_s_camera_packet(self):
        """All 27 A/B/C states with D and E active, plus each D/E alone."""
        states = ["".join(abc) + "TT" for abc in itertools.product("TM-", repeat=3)]
        states.extend(["---T-", "----T"])
        for stock, controls in ((True, False), (False, False), (False, True)):
            q = Transmitter("x3pros", controls, stock)
            for proto in (0,) if stock else (0, 1):
                for hss, mi9 in itertools.product((False, True), (0x33, 0x34)):
                    base = {
                        (0, False): (37, 40),
                        (0, True): (60, 63),
                        (1, False): (128, 130),
                        (1, True): (159, 161),
                    }[proto, hss][mi9 - 0x33]
                    step = 8 if proto else 10
                    for modes in states:
                        with self.subTest(
                            stock=stock,
                            detail=controls,
                            proto=proto,
                            hss=hss,
                            mi=mi9,
                            groups=modes,
                        ):
                            q.configure(modes, proto, (30, 30, 30, 40, 20))
                            frame = q.camera_s(mi9, hss)
                            pcs = [0x4E84, 0x4E88, 0x4E8A, 0x4E8C, 0x4E8E]
                            self.assertEqual(
                                q.writes,
                                [
                                    (pc, 0x57 + i, 1, mi9 & 31)
                                    for i, pc in enumerate(pcs)
                                ],
                            )
                            self.assertEqual(frame[0], 0xBA if proto else 0xB6)
                            if proto:
                                self.assertEqual(frame[12:17], bytes([mi9 & 31]) * 5)
                            expected = [base] * 3 + [base + step, base - step]
                            self.assertEqual(
                                q.values(proto),
                                [
                                    (10 + i, expected[i])
                                    for i, m in enumerate(modes)
                                    if m == "T"
                                ],
                            )

    def test_s_compensation_is_per_group(self):
        for proto, hss in itertools.product((0, 1), repeat=2):
            q = Transmitter("x3pros")
            q.configure("TTTTT", proto)
            q.camera_s(0x33, hss)
            unmodified = dict(q.values(proto))
            self.assertEqual(len(unmodified), 5)
            self.assertEqual(len(set(unmodified.values())), 1)
            for group in range(5):
                fec = list(FEC_ZERO)
                fec[group] = 40
                q.configure("TTTTT", proto, fec)
                q.camera_s(0x33, hss)
                want = dict(unmodified)
                want[group + 10] += 8 if proto else 10
                self.assertEqual(dict(q.values(proto)), want)

    def test_n_three_inputs_and_extended_calculation(self):
        # Forced D/E configuration probes a calculation branch, not an
        # assertion that a user can reach D/E through either selector.
        for proto, hss in itertools.product((0, 1), repeat=2):
            q = Transmitter("x3pron")
            d0 = q.configure("TTTTT", proto, (30, 30, 30, 40, 20))
            self.assertEqual(d0[19:23], b"\x00\xfa\x00\x06")
            self.assertEqual(q.shoe.read(R + 0x7C, 5), bytes([0, 0, 0, 1, 1]))
            self.assertEqual(q.shoe.read(R + 0x8F, 2), bytes(2))
            original = [70, 112, 138]
            q.camera_n(original, hss)
            before = dict(q.values(proto))
            for j in range(3):
                raw = original.copy()
                raw[j] += 12
                q.camera_n(raw, hss)
                after = dict(q.values(proto))
                changed = {g for g in before if before[g] != after[g]}
                self.assertEqual(
                    changed, {10 + j} | ({13, 14} if proto and j == 0 else set())
                )
            if proto:
                self.assertEqual([before[13], before[14]], [before[10]] * 2)
            else:
                self.assertEqual([before[13], before[14]], [0, 0])

    def test_touch_selector(self):
        old = sys.path[:]
        sys.path.insert(0, str(ROOT / "devices/x3pros/group_controls"))
        try:
            from board import Board
        finally:
            sys.path[:] = old
        for device in ("x3pro", "x3pros", "x3pron", "x3prof", "x3proo"):
            raw = _original(device)
            for controls in (False, True):
                opts = {"group_controls": controls, "native_ttl": True}
                image = load(device).apply(raw, 0x2610, options=opts)[0]
                for proto in (0, 1):
                    with self.subTest(device=device, detail=controls, proto=proto):
                        modes = []
                        for focus in range(1, 7):
                            q = Board(image, device=device, focus=focus)
                            q.write(ttl.TTL_PROTO_RAM, proto, 1)
                            q.tick(16)
                            q.tap(50, 380)
                            q.tick(3)
                            modes.append(q.group()[0])
                        self.assertEqual(
                            modes,
                            [1, 1, 1, 0, 0, 0]
                            if device == "x3pron"
                            else [1, 1, 1, 1, 1, 0],
                        )


if __name__ == "__main__":
    unittest.main()
