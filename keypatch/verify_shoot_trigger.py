"""Exercise SHOOT on all X2T, XPro, XPro II builds.

Glyph equivalence runs from the instruction guards without a firmware
file. With a pinned image, run the dial and camera paths up to the real
A9 driver, stopping at the first main fire command before hardware I/O.
"""

from __future__ import annotations

import struct
import unittest
from pathlib import Path

import cm0_dfuse_native_ttl as compact
from dfuse import unpack_dfu
from families import shoot_trigger as shoot
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP
from verify_hss import _original

from devices import load

F, R = 0x08000000, 0x20000000
_SP, _END = R + 0x1D000, R + 0x1E000
# C0 preparation (or caller segment for N), standard and HSS photo.
_PHASES = {
    "xpro2n": ((0x1341A, 0x13436), 0x10AB8, 0x10AB8),
    "xpro2s": (0x1100C, 0x10DB8, 0x10F5C),
    "xpro2f": (0x111AC, 0x10FF4, 0x11114),
    "xpro2o": (0x10120, 0xFF2C, 0x10074),
    "xpro2l": (0x10D48, 0x10A9C, 0x10C5C),
    "xpro2c": (0x0, 0x110E8, 0x110E8),
    "xproc": (0x0, 0xBDF8, 0xBDF8),
    "xpron": (0xB69C, 0xB4A8, 0xB5E4),
    "xpros": (0xB758, 0xB53C, 0xB6A4),
    "xprof": (0xB788, 0xB5B4, 0xB6D0),
    "xproo": (0xB544, 0xB374, 0xB490),
    "xprop": (0xBAB8, 0xB8DC, 0xB9FC),
    "x2tc": (0x0, 0x11080, 0x11080),
    "x2tc_z01": (0x0, 0xCB60, 0xCB60),
    "x2tc_v1": (0x0, 0xDEC0, 0xDEC0),
    "x2ts": (0xC43C, 0xC23C, 0xC3AC),
    "x2ts_v1": (0xD7D4, 0xD5E0, 0xD744),
    "x2tf": (0xDB00, 0xD99C, 0xDA8C),
    "x2to": (0xC8BC, 0xC760, 0xC840),
    "x2tp": (0xD058, 0xCEE0, 0xCFCC),
    "x2tn": ((0x10A96, 0x10AB2), 0xD278, 0xD278),
    "x2tn_z01": ((0xFAC4, 0xFC52), 0xBF30, 0xBF30),
}
# Runtime sync field, or the separate HSS/shot state flag.
_SYNC = {"xproc": 0x79, "xpro2c": 0x230, "x2tc": 0x10F, "x2tc_v1": 0x20F, "x2tc_z01": 0x200F1}
_N = {"x2tn": (0x220, 0x24E), "x2tn_z01": (0x20108, 0x20134), "xpro2n": (0x21B, 0x24D)}
_HSS = {
    "xpron": 0xC5,
    "xpros": 0x86,
    "xprof": 0x83,
    "xproo": 0x78,
    "xprop": 0x175,
    "xpro2f": 0x245,
    "x2tf": 0x21B,
    "x2ts": 0x2010A,
    "x2ts_v1": 0x216,
    "x2tp": 0x20A,
}
_SHOT = {"xpros": 0x69, "xpro2s": 0x21E, "xpro2l": 0x24C, "x2ts": 0x200E2, "x2ts_v1": 0x1EE}
_WIDE_STACK = {"x2tn_z01", "x2tc_z01", "x2ts"}


def _layout(d):
    m = load(d)
    s = m.SPEC
    if d.startswith("x2t"):
        return s.id_addr - 6, 9, s.x2t_a9_fn, s.x2t_draw_glyph
    if d.startswith("xpro2") or d == "xprop":
        return s.xpro_settings_base, 7 if d == "xprop" else 5, s.xpro_rf_a9_fn, s.xpro_cfn_chr_fn
    return s.settings_base, 7, compact._MODEL_SPECS[d]["send_prop"], m.XPRO_SPEC.draw_char_va


def _cpu():
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(F, 0x20000)
    u.mem_map(R, 0x30000)
    return u


def _reg(u, idx, value=None):
    if value is None:
        return u.reg_read(UC_ARM_REG_R0 + idx)
    u.reg_write(UC_ARM_REG_R0 + idx, value)


def _run(u, start, end=_END):
    u.reg_write(UC_ARM_REG_SP, _SP)
    u.reg_write(UC_ARM_REG_LR, end | 1)
    u.emu_start(start | 1, end, count=30000)
    return u.reg_read(UC_ARM_REG_PC)


def _dial(u, d, settings, idx):
    s = load(d).SPEC
    u.mem_write(_SP + (36 if d in _WIDE_STACK else 20), struct.pack("<I", _END + 1))
    for n in range(8):
        _reg(u, n, 0)
    if d.startswith("x2t"):
        # The vendor startup initializes a RAM max-value table. Set the
        # SHOOT maximum to APP and execute the actual increment/wrap.
        u.mem_write(s.x2t_cfn_max_tbl + idx, b"\x02")
        for n in (1, 2, 3):
            _reg(u, n, settings)
        _reg(u, s.x2t_inc_item_r, idx)
        site = s.x2t_inc_cmp_addr - 8
    elif d.startswith("xpro2"):
        max_table = R + (0x1C8 if d == "xpro2l" else 0x1C0)
        _reg(u, 3, max_table)
        u.mem_write(max_table + idx, b"\2")
        _reg(u, 0, settings)
        _reg(u, s.xpro_cfn_cw_cur_reg, idx)
        site = s.xpro_cfn_cw_hook_addr - 4
    else:
        site = (s.xpro_cfn_cw_max_addr if d == "xprop" else load(d).XPRO_SPEC.ku_wrap_va) - 32
        _reg(u, 0, idx)
        _reg(u, 1, settings)
    return _run(u, site)


def _glyphs(va, draw, code, end):
    u = _cpu()
    u.mem_write(va, code)
    u.mem_write(_SP, struct.pack("<4I", 80, 11, 9, 7))
    for n in range(4, 8):
        _reg(u, n, n * 9)
    calls = []

    def log(c, pc, size, data):
        calls.append(tuple(_reg(c, n) for n in range(4)))
        for n in range(4):
            _reg(c, n, 0x1234 + n)
        c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

    u.hook_add(UC_HOOK_CODE, log, begin=draw, end=draw)
    pc = _run(u, va, end)
    return pc, u.reg_read(UC_ARM_REG_SP), [_reg(u, n) for n in range(4, 8)], calls


def _shoot(u, d, cfg, hss, groups):
    def set_byte(addr, x):
        u.mem_write(R + addr, bytes([x]))

    if d.startswith("x2t"):
        u.mem_write(cfg + 12, bytes([{3: 1, 5: 0, 16: 2}[groups]]))
    elif d.startswith("xpro2"):
        set_byte(0x1C7 if d == "xpro2l" else 0x1BF, int(groups == 16))
    else:
        u.mem_write(cfg + 5, bytes([int(groups == 16)]))
    if d in _SYNC:
        set_byte(_SYNC[d], 26 if hss else 10)
    if d in _N:
        mode, flag = _N[d]
        set_byte(mode, 26 if hss else 10)
        set_byte(flag, hss)
    if d in _HSS:
        set_byte(_HSS[d], hss)
    if d in _SHOT:
        set_byte(_SHOT[d], 10)
    if d == "x2tn_z01":
        _reg(u, 10, cfg - 64)
    if d in _N:
        # Timer wait in the ONE/APP branch of the N prep caller.
        timer = {"x2tn_z01": 0xFDBE, "x2tn": 0x10D90, "xpro2n": 0x13794}[d]
        u.mem_write(F + timer, b"\x70\x47")
    prep, normal, high = _PHASES[d]
    if prep:
        start, end = (F + prep[0], F + prep[1]) if isinstance(prep, tuple) else (F + prep, _END)
        pc = _run(u, start, end)
        if pc != end:
            raise AssertionError(f"prep stopped at {pc:#x}")
    _run(u, F + (high if hss else normal))


class ShootTrigger(unittest.TestCase):
    def test_display_and_space(self):
        for d, (disp, _, _) in shoot._LAYOUT.items():
            with self.subTest(model=d):
                s = load(d).SPEC
                settings, _, sender, draw = _layout(d)
                if not disp:
                    entry = s.x2t_dpm_end - 80
                    self.assertLessEqual(len(shoot._extra(d, entry, settings, sender)[0]), 80)
                    continue
                va = F + disp
                orig, ui = shoot._display(d, va, draw)
                sub = s.x2t_ver_start + 6 if d == "x2tp" else 0
                body = shoot._extra(d, va + len(ui), settings, sender, sub)[0]
                self.assertLessEqual(len(ui) + len(body), len(orig))
                end = va + len(orig)
                baseline = _glyphs(va, draw, orig, end)
                self.assertEqual(baseline[0:2], (end, _SP))
                self.assertEqual(len(baseline[-1]), len(orig) // 12)
                self.assertEqual(baseline, _glyphs(va, draw, ui + body, end))

    def test_shutter(self):
        root = Path(__file__).resolve().parents[1]
        if not any((root / load(d).DEVICE["image"]).is_file() for d in _PHASES):
            self.skipTest("no local trigger images")
        for d in _PHASES:
            with self.subTest(device=d):
                m = load(d)
                raw = _original(d)
                variants = [{}, {"anti_replay": False, "native_ttl": False}]
                if d.startswith(("xpro2", "x2t")):
                    variants.append(
                        {"min_power": "8192", "overdrive_level": "1.3", "usb_trigger": True}
                    )
                for options in variants:
                    data = m.apply(raw, 0x5261, options=options)[0]
                    if data.startswith(b"DfuSe"):
                        data = unpack_dfu(data)["payload"]
                    for groups in (3, 5, 16) if d.startswith("x2t") else (5, 16):
                        with self.subTest(groups=groups, options=options):
                            self._check(
                                d,
                                m.DEVICE["base"],
                                data,
                                groups,
                                130 if "min_power" in options else 100,
                            )

    def _check(self, d, base, image, groups, floor):
        cfg, idx, send, _ = _layout(d)
        u = _cpu()
        u.mem_write(base, image)
        packets = []

        def radio(c, pc, size, data):
            item = tuple(_reg(c, n) & 255 for n in range(3))
            packets.append(item)
            if item == (0x50, 0xB4, 2):
                c.emu_stop()
            else:
                c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

        u.hook_add(UC_HOOK_CODE, radio, begin=send, end=send)
        # Meter on A, M and disabled groups mixed on every page, group
        # F at the minimum. Use distinct codes to catch wrong indexes.
        modes = bytes([2, 1] * 5 + [0, 1, 2, 1, 2, 1])
        values = bytes(range(floor - 15, floor + 1))
        u.mem_write(cfg - 64, modes + values)
        visible = range(16) if groups == 16 else range(10, 10 + groups)
        manual = [g for g in visible if modes[g]]
        want = [(g, values[g] if modes[g] == 1 else 255) for g in manual]
        for state in (1, 2, 0):
            self.assertEqual(_dial(u, d, cfg, idx), _END)
            self.assertEqual(u.mem_read(cfg + idx, 1)[0], state)
            for hss in (0, 1):
                for _ in range(2):
                    packets.clear()
                    _shoot(u, d, cfg, hss, groups)
                    self.assertEqual(packets[-1], (0x50, 0xB4, 2))
                    self.assertIn((0x50, 0xB3, hss), packets)
                    self.assertIn(10, [g for g, k, v in packets if k == 0xB9])
                    self.assertEqual(
                        sorted((g, v) for g, k, v in packets if k == 0xBC),
                        want if state == 1 else [],
                    )
                    self.assertEqual(
                        sorted(g for g, k, v in packets if k == 0xB1 and v == 1),
                        manual if state == 1 else [],
                    )


if __name__ == "__main__":
    unittest.main()
