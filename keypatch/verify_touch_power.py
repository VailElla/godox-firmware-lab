"""Exercise the real LVGL manual-power callbacks, release and next redraw.

Local images only. Provide the touch event and LVGL object storage. The
slider/bar getters and setters run unmodified. Stop at repaint, highlight
and animation services, which expect a running display driver.
"""

from __future__ import annotations

import struct
import unittest
from pathlib import Path

from families.hss_touch import _IT
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP
from verify_hss import _original

from devices import load

# Refresh entry, touch state, rows, view, invalidate, animation removal
# and the remaining graphics services (offsets from flash or SRAM).
_LAYOUT = {
    "it30proc": (
        0x490DA,
        0x7E0,
        0x1360,
        0x65B,
        0x3F1DC,
        0x31A3C,
        0x339BC,
        0x40C08,
        0x3EB44,
        0x3CF3E,
    ),
    "it30pros": (0x4901E, 0x7E4, 0x1364, 0x65F, 0x3F128, 0x31988, 0x33908, 0x40B54),
    "it30pron": (0x48662, 0x7A0, 0x1320, 0x61B, 0x3E764, 0x30FC4, 0x32F44, 0x40190),
    "it30prof": (0x48EC6, 0x794, 0x1314, 0x60F, 0x3EF94, 0x317F4, 0x33774, 0x409C0),
    "it30proo": (0x48C16, 0x7DC, 0x135C, 0x657, 0x3ED34, 0x31594, 0x33514, 0x40760),
    "it30prol": (0x48C1E, 0x7E4, 0x1364, 0x65F, 0x3EB5C, 0x31398, 0x3333C, 0x40588),
    "it32": (
        0x5929A,
        0xDA4,
        0x19E8,
        0xBE3,
        0x4E398,
        0x40AF0,
        0x42AA0,
        0x4FDC8,
        0x4DD00,
        0x4C0BE,
        0x2C684,
        0x20010,
    ),
    "it32r": (
        0x5921E,
        0xDA0,
        0x1A2C,
        0xBE7,
        0x4E320,
        0x40A78,
        0x42A28,
        0xA89CC,
        0x4DC88,
        0x4C046,
        0x2C670,
        0x20030,
    ),
    "it32_wz": (
        0x5948E,
        0xDA8,
        0x19F4,
        0xBE4,
        0x4E55C,
        0x40CB4,
        0x42C64,
        0x4FF8C,
        0x4DEC4,
        0x4C282,
        0x2C7F0,
        0x20044,
    ),
}
F = 0x8000000
R = 0x20000000
EVENT, SL, BAR, END, STACK = 0x20030000, 0x20031000, 0x20032000, 0x2003FF00, 0x2003F000


def _return(cpu, pc, size, data):
    cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)


class _Slider:
    def __init__(self, d, region, hss, step, src, scroll):
        self.d = d
        self.region = region
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(F, 0x200000)
        u.mem_map(R, 0x40000)
        u.mem_map(0x10000000, 0x10000)
        u.mem_write(load(d).DEVICE["base"], src)
        s = load(d).SPEC
        ext = s.ext
        w = d.startswith("it32")
        self.sel = slot = int(region == "R")
        self.sync, t, y, view, *graphics = _LAYOUT[d]
        x = _IT[d]
        self.cb = (
            F + {"T": x[0] - (0x198 if w else 0x206), "R": x[1] - 0x10E, "M": x[2] - 0x10E}[region]
        )
        self.hflag = R + (0x10B if w else 0x9A if d == "it30prof" else 0x96)
        self.thirds = self.hflag + (10 if w else 8)
        self.mode = ext.mode_ram if ext else R + 0xAFB
        self.pow = 0x1000FF20 if d in ("it32", "it32r") else ext.mpwr_ram
        self.ui = R + t
        self.prev = (
            R
            + (
                {
                    "T": t + (0x7C if w else 0x78) + slot,
                    "M": t + (0x15 if w else 0x12),
                    "R": t + (0x17 if w else 0x14),
                }[region]
            )
        )
        self.row = R + y
        self.ptr = {
            "M": R + y - (0x80 if w else 0x7C) + 0x14,
            "R": R + y + (0x1C0 if w else 0x1BC) + 0x14,
            "T": R + y + 28 * slot + 0x64,
        }[region]
        self.group = ext.rx_grp_ram if ext else R + 0xB3D
        for at, v in {
            self.mode: b"\1" * 5,
            self.hflag: hss,
            self.thirds: step,
            self.group: slot,
            s.rf_state_addr: {"M": 0, "R": 4, "T": 3}[region],
            R + view: {"M": 0, "R": 2, "T": 1}[region],
            R + 0xBC: 1,
            self.mode + 0x29: 1 if not w else 0,
            self.mode + 0x37: 1 if w else 0,
            self.mode - 0x12: 1,
            self.mode - 0xE: slot,
            self.ui + 0x16: 0,
        }.items():
            self.set(at, v)
        self.remote = False
        if scroll and region == "T":
            # Gr uses private view arrays. On C the first row is remote A.
            self.remote = d == "it30proc"
            self.set(0x2001FF00, bytes([1] * 5))
            self.pow = 0x2001FF05
            self.set(0x2001FEA1, 1)
            self.set(0x2001FEA0 + 0x5B, 1)
            self.set(0x2001FEA8, 1)
            self.set(0x2001FEA0 + 0x5C, 1)
        if w:
            self.set(R + 0xBD, {"M": 0, "R": 4, "T": 3}[region])
            self.set32(R + t + (0x2BC if d == "it32_wz" else 0x2B4), SL)
        if d == "it30proc":
            self.set(R + 0x5B3, 1)
        self.set32(SL + 0x48, 0xFFFFFFFF)
        for k in range(4):
            self.set32(self.row + 28 * k + 0x64, SL + 0x100 * k)
            self.set32(self.row + 28 * k + 0x68, BAR + 0x100 * k)
        self.set32(self.ptr, SL)
        self.set32(self.ptr + 4, BAR)
        self.set32(BAR + 0x2C, 101)
        u.mem_write(EVENT, struct.pack("<IIB", SL, SL, 28))
        if d in ("it32", "it32r"):
            self.set(0x1000FDA2, 100)
        for address in graphics:
            u.hook_add(UC_HOOK_CODE, _return, begin=F + address, end=F + address)

    def set(self, a, v):
        self.u.mem_write(a, bytes([v]) if isinstance(v, int) else v)

    def set32(self, a, v):
        self.u.mem_write(a, v.to_bytes(4, "little"))

    def get32(self, a):
        return int.from_bytes(self.u.mem_read(a, 4), "little")

    def run(self, entry):
        u = self.u
        for k, v in {UC_ARM_REG_R0: EVENT, UC_ARM_REG_SP: STACK, UC_ARM_REG_LR: END | 1}.items():
            u.reg_write(k, v)
        u.emu_start(entry | 1, END, count=30000)
        if u.reg_read(UC_ARM_REG_PC) != END or u.reg_read(UC_ARM_REG_SP) != STACK:
            raise ValueError(
                (
                    "bad return",
                    self.d,
                    self.region,
                    hex(u.reg_read(UC_ARM_REG_PC)),
                    hex(u.reg_read(UC_ARM_REG_SP)),
                )
            )

    def refresh(self):
        self.run(self.sync + F)
        return (
            self.get32(SL + 0x2C),
            self.get32(BAR + 0x2C),
            self.get32(BAR + 0x24),
            self.u.mem_read(self.prev, 1)[0],
        )

    def event(self, new, code=28):
        self.set(EVENT + 8, code)
        self.set32(SL + 0x24, new)
        self.run(self.cb)
        return (
            self.u.mem_read(self.pow + self.sel, 1)[0],
            self.get32(BAR + 0x24),
            self.u.mem_read(self.prev, 1)[0],
        )


# TX, RX, local callback, refresh, LVGL value getter, touch state.
_V = {
    "v480c": (0x16478, 0x16D24, 0x1AF00, 0x4873C, 0x30EA0, 0x7E8, 0x15858, 0x523F8),
    "v480s": (0x16CF0, 0x175AC, 0x1AF48, 0x48740, 0x30E5C, 0x7EC, 0x160B4, 0x523CC),
    "v480n": (0x165B4, 0x16E70, 0x1A12C, 0x47CB8, 0x303DC, 0x7AC, 0x15978, 0x5180C),
    "v480f": (0x17158, 0x17A04, 0x1AD68, 0x4856C, 0x30C58, 0x79C, 0x1651C, 0x522C8),
    "v480o": (0x16648, 0x16EF4, 0x1A1F8, 0x47968, 0x3008C, 0x7E4, 0x15A0C, 0x5167C),
    "v1midn": (0x163B4, 0x16C70, 0x19E8C, 0x47988, 0x300D0, 0x7AC, 0x15778, 0x51350),
}


class _VSlider(_Slider):
    def __init__(self, d, region, hss, step, src, slot=0, multi=False):
        self.d = d
        self.region = region
        self.remote = False
        s = load(d).SPEC
        e = s.ext_sl
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(F, 0x200000)
        u.mem_map(R, 0x80000)
        u.mem_write(load(d).DEVICE["base"], src)
        t, r, m, self.sync, getter, touch, multi_cb, activity = _V[d]
        self.cb = F + {"T": t, "R": r, "M": m}[region]
        self.ui = R + touch
        self.sel = slot = 1 if region == "R" else slot
        self.mode = e.mode_byte_ram
        self.pow = e.multi_arr_ram if multi else e.m_arr_ram
        self.hflag = s.settings_base + (14 if d == "v1midn" else 15)
        self.prev = self.ui + {"M": 0x17, "R": 0x19, "T": 0x8C + slot}[region]
        self.row = self.ui + 0xE90
        self.ptr = {
            "M": self.row - 0x10C + 0x14,
            "R": self.row + 0x230 + 0x14,
            "T": self.row + 28 * slot + 0x78,
        }[region]
        if multi and region == "T":
            self.cb = F + multi_cb
            self.prev = self.ui + 0x20
            self.ptr = self.row + 0x15C
        for at, val in {
            self.mode: bytes([2 if multi else 1 + 16 * hss]) + bytes([1, 1, 1, 1, 1]),
            self.hflag: hss,
            R + 0x5E: step,
            e.cur_grp_ram: slot,
            s.rf_cfg_base: {"M": 0, "R": 4, "T": 3}[region],
            self.ui - 0x1A1: {"M": 0, "R": 2, "T": 1}[region],
        }.items():
            self.set(at, val)
        for k in range(5):
            self.set32(self.row + 28 * k + 0x78, SL + 0x100 * (k + 1))
            self.set32(self.row + 28 * k + 0x7C, BAR + 0x100 * (k + 1))
        self.set32(self.ptr, SL)
        self.set32(self.ptr + 4, BAR)
        self.set32(SL + 0x48, 0xFFFFFFFF)
        self.set32(BAR + 0x2C, 101)
        u.mem_write(EVENT, struct.pack("<IIB", SL, SL, 28))
        # Display invalidation, animation deletion, color and highlight helpers.
        for off in (-0xE54, 0xCBD8, 0xE61E, 0xA012, 0xA93A, 0xC540, activity - getter):
            u.hook_add(UC_HOOK_CODE, _return, begin=F + getter + off, end=F + getter + off)


class TouchPower(unittest.TestCase):
    def check_motion(self, slider, limit, step, hss, full):
        values = (
            list(range(limit + 1))
            if not step
            else [i for i in range(limit + 1) if i % 10 in (0, 3, 7)]
        )
        end = len(values) - 1
        jumps = [(values.index(40), end), (end, 0), (0, end)]
        if full:
            jumps.extend((j, j + 1) for j in range(end))
            jumps.extend((j, j - 1) for j in range(end, 0, -1))

        def gauge(p):
            return 1 + ((130 - p) * 100 + 65) // 130 if slider.remote else limit + 1 - p

        for i, j in jumps:
            p, want = values[i], values[j]
            old, new = end - i, end - j
            slider.set(slider.pow + slider.sel, p)
            slider.set(slider.prev, old)
            self.assertEqual(slider.refresh(), (end, limit + 1, gauge(p), old))
            expect = (want, gauge(want), new)
            self.assertEqual(slider.event(new), expect, (p, want))
            self.assertEqual(slider.event(new, 8), expect)
            self.assertEqual(slider.refresh(), (end, limit + 1, gauge(want), new))
            self.assertEqual(slider.u.mem_read(slider.pow + slider.sel, 1)[0], want)
            self.assertEqual(slider.u.mem_read(slider.hflag, 1)[0], hss)

    def test_remote_native_floor(self):
        # The physical touch track stays at 100/30 ticks. Without opt-in
        # the remote gauge and output both stop at the native 1/128.
        name = "it30proc"
        if not (Path(__file__).resolve().parents[1] / load(name).DEVICE["image"]).is_file():
            self.skipTest("no local C image")
        source = _original(name)
        self.assertEqual(source[0x08049582 - load(name).DEVICE["base"]], 71)
        image = load(name).apply(source, 0x5261, options={"tx_gr_scroll": True})[0]
        for thirds in (0, 1):
            for hss in (0, 1):
                s = _Slider(name, "T", hss, thirds, image, True)
                end, start = (30, 18) if thirds else (100, 60)
                s.set(s.pow, 40)
                s.set(s.prev, start)
                self.assertEqual(s.refresh(), (end, 101, 44, start))
                self.assertEqual(s.event(0), (70, 1, 0))
                self.assertEqual(s.event(0, 8), (70, 1, 0))
                self.assertEqual(s.refresh(), (end, 101, 1, 0))
                self.assertEqual(s.event(end), (0, 101, end))

    def test_v_ranges(self):
        root = Path(__file__).resolve().parents[1]
        if not any((root / load(d).DEVICE["image"]).is_file() for d in _V):
            self.skipTest("no local V-series touch firmware")
        for d in _V:
            orig = _original(d)
            for enabled, limit in ((True, 100), (False, 80)):
                image = load(d).apply(orig, 0x5261, options={"unlock_1024": enabled})[0]
                for region, slot in (("M", 0), ("R", 1), ("T", 0), ("T", 4)):
                    for step in (0, 1):
                        for hss in (1, 0):
                            with self.subTest(
                                device=d, role=region, slot=slot, thirds=step, hss=hss, limit=limit
                            ):
                                slider = _VSlider(d, region, hss, step, image, slot)
                                self.check_motion(slider, limit, step, hss, enabled and hss)
                    if region == "T" and slot:
                        continue
                    with self.subTest(device=d, role=region, limit=limit, multi=True):
                        slider = _VSlider(d, region, 0, 0, image, slot, multi=True)
                        end = (limit - 20) // 10
                        slider.set(slider.pow + slider.sel, 20)
                        slider.set(slider.prev, end)
                        span = 1 + 13 * end
                        self.assertEqual(slider.refresh(), (end, span, span, end))
                        for index in (0, end, *range(end, -1, -1), *range(end + 1)):
                            target = limit - 10 * index
                            bar = 1 + 13 * index
                            self.assertEqual(slider.event(index), (target, bar, index))
                            self.assertEqual(slider.event(index, 8), (target, bar, index))
                            self.assertEqual(slider.refresh(), (end, span, bar, index))

    def test_ranges(self):
        root = Path(__file__).resolve().parents[1]
        if not any((root / load(d).DEVICE["image"]).is_file() for d in _IT):
            self.skipTest("no local touch firmware")
        for d in _IT:
            with self.subTest(device=d):
                orig = _original(d)
                variants = [({}, 100)]
                if d not in ("it32", "it32r"):
                    variants.append(({"unlock_1024": False}, 70))
                if d.startswith("it30"):
                    variants = [({**o, "tx_gr_scroll": False}, n) for o, n in variants]
                    variants.append(({"tx_gr_scroll": True}, 100))
                for opts, limit in variants:
                    image = load(d).apply(orig, 0x5261, options=opts)[0]
                    for region in "MRT":
                        for step in (0, 1):
                            for hss in (1, 0):
                                with self.subTest(opts=opts, role=region, thirds=step, hss=hss):
                                    slider = _Slider(
                                        d, region, hss, step, image, opts.get("tx_gr_scroll")
                                    )
                                    if slider.remote:
                                        slider.set(0x2001FF94, 32)
                                    cap = 70 if d.startswith("it32") and region == "T" else limit
                                    self.check_motion(slider, cap, step, hss, hss and not opts)


if __name__ == "__main__":
    unittest.main()
