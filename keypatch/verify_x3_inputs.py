"""Input stores and actual B6/BA transfers on the C, F, O and L versions."""

from __future__ import annotations

import struct
import unittest
from types import SimpleNamespace

from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0
from verify_shoot import _GATE, _Radio, brand, canon, h

from devices import load

F, R = 0x08000000, 0x20000000
MODELS = ("x3c", "x3f", "x3o", "x3l", "x3pro", "x3prof", "x3proo")


def build(name):
    key = "canon_ttl" if name == "x3c" else "native_ttl"
    return load(name).apply(h._original(name), 0x6210, options={key: True})[0]


def camera(name, shoe, high, direct):
    """Enter the actual store routine, recording all writes before B6 or BA."""
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(F, 0x10000)
    u.mem_map(R, 0x4000)
    u.mem_write(F + 0x2000, shoe)

    def step(start, length, reg, value):
        u.reg_write(UC_ARM_REG_R0 + reg, value)
        u.emu_start((F + start) | 1, F + start + length, count=80)
        if u.reg_read(UC_ARM_REG_PC) != F + start + length:
            raise AssertionError((name, hex(start)))

    buf = R + 0x2000
    if name in ("x3c", "x3pro"):
        raw = R + 0x15D
        for i, a in enumerate((0x6286, 0x62A2, 0x62BE, 0x62DA, 0x62E6)):
            step(a, 4, 0, 144 + i)
    elif name.endswith("f"):
        raw = R + 0x57
        u.mem_write(buf + 41, b"\x30")
        step(0x5478, 16, 2, buf)
    elif name.endswith("o"):
        raw = R + (0x49 if name == "x3o" else 0x4D)
        u.mem_write(buf + 2, b"\x30")
        step(0x4C24 if name == "x3o" else 0x4C9C, 20, 3, buf)
    else:
        raw = R + 0x71
        step(0x50E6, 14, 4, (135 if high else 96) if direct else 12)
    return list(u.mem_read(raw, 5))


class Link:
    def __init__(self, name, image, direct):
        self.radio = q = _Radio(name, image, direct)
        pro = name in h.PRO
        if pro:
            self.sub = h.native.get_spec(name).hs_spec
            start = self.sub.hs_main_va_base - q.s.base
            self.shoe = image[start : start + self.sub.hs_img_size]
            group = h.native.get_spec(name).g_groups
        else:
            self.shoe = image[brand.HS_MAIN_VA_BASE - q.s.base :]
            s = (
                brand.X3_BRAND_SPECS[name]["hs"]
                if name != "x3c"
                else {
                    "b6_fn": F + 0x4BC0,
                    "mode_ram": canon.HS_MODE_RAM,
                    "spi1": canon.HS_SPI_TX_FN,
                    "dly1": canon.HS_DELAY_FN,
                    "raw_base": canon.HS_RAW_BASE_RAM,
                    "offs": canon.HS_RAW_OFFSETS,
                }
            )
            self.sub = SimpleNamespace(
                hs_flash_base=brand.HS_MCU_BASE,
                b6_noop_stubs=tuple(F + p for p in _GATE[name]),
                spi1_va=s["spi1"],
                dly1_va=s["dly1"],
                mode_ram=s["mode_ram"],
                b6_fn_va=s["b6_fn"],
                offs=s["offs"],
                raw_base_ram=s["raw_base"],
            )
            group = q.s.grp_ram
        for i in range(5):
            q.u.mem_write(group + i * (10 if pro else 6), bytes([1, 31, 30, 192, 0, 0]))

    def send(self, high, values, changed=None):
        q = self.radio
        d, direct, sync = q.d, q.direct, 26 if high else 10
        fec = [6 if i == changed else 0 for i in range(5)]
        if d == "x3pro":
            ok, packet = h.native._emu_hs_m0_frame(
                self.shoe,
                direct,
                cam_id=0x27,
                cam_fec_applied=0,
                mode_sync=16 * high,
                b4_state=sync,
                stale_179=0,
                hs_grp_mode=[0] * 5,
                fec_canon=fec,
                raw_b0=values,
                pre_ref=[152] * 5,
            )
        else:
            header = {
                "f": [sync, 1, 0, 0, 0],
                "o": [sync, 0x26, sync],
                "l": [sync, 5, 0x40, 5],
                "c": [0, 16 * high],
            }[d[-1]]
            fields = header + [0] * 5 + fec
            fields += [sync] + values + [152] * 5 if d == "x3c" else values
            ram = {
                self.sub.raw_base_ram + i: v
                for i, v in zip(self.sub.offs, fields, strict=True)
            }
            if d == "x3c":
                ram[R + 0x16F] = 0x27
            ok, packet = h.native._emu_hs_dual_cave_b6_full(
                self.shoe, self.sub, direct, ram
            )
        if not ok or packet[-1] != 255 or packet[0] != (0xBA if direct else 0xB6):
            raise AssertionError(packet.hex())
        return [
            (g, v)
            for g, k, v, *_ in q.feed(packet[:-1])
            if k == (0xE5 if direct else 0xB9)
        ]


class X3Inputs(unittest.TestCase):
    def test_camera_writes_and_compensation(self):
        for d in MODELS:
            with self.subTest(device=d):
                image = build(d)
                for direct in (0, 1):
                    link = Link(d, image, direct)
                    for high in (0, 1):
                        samples = camera(d, link.shoe, high, direct)
                        self.assertEqual(
                            len(set(samples)), 5 if d in ("x3c", "x3pro") else 1
                        )
                        baseline = link.send(high, samples)
                        self.assertEqual([g for g, v in baseline], list(range(10, 15)))
                        for i in range(5):
                            after = link.send(high, samples, i)
                            self.assertEqual([g for g, v in after], list(range(10, 15)))
                            self.assertEqual(
                                [j for j in range(5) if after[j] != baseline[j]],
                                [i],
                                (d, direct, high, baseline, after),
                            )

    def test_restricted_and_unrestricted_view(self):
        for d in ("x3c", "x3s", "x3f", "x3o", "x3l"):
            with self.subTest(device=d):
                image = build(d)
                off = {"x3c": 1, "x3o": -1}.get(d, 0)
                for direct in (0, 1):
                    q = _Radio(d, image, direct)
                    for restricted in (0, 1):
                        q.u.mem_write(R + 0xAB + off, bytes([restricted]))
                        for i in range(6):
                            addr = q.s.grp_ram + 6 * i
                            q.u.mem_write(addr, bytes([0, 55, 30, 192, 138, 0]))
                            obj, event = 0x123456 + i, R + 0x29000
                            q.u.mem_write(
                                R + 0x41BB8 + 4 * off + 116 * i, struct.pack("<I", obj)
                            )
                            q.u.mem_write(event, struct.pack("<4I", 0, 0, 4, obj))
                            q.call(q.s.hotshoe_fire + 0x2700, event)
                            self.assertEqual(
                                q.u.mem_read(addr, 1)[0],
                                int(i < (3 if restricted else 5)),
                            )


if __name__ == "__main__":
    unittest.main()
