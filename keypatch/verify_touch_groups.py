"""Replay each mount's actual group loop before the final A9 formatter.

Synthetic inputs are intentionally equal across all groups. Only a single
FEC byte changes between frames. The loop checks output isolation, not
the number of independent readings provided by any physical camera.
"""

from __future__ import annotations

import unittest
from importlib.util import find_spec

import verify_direct_ev as ev
from families import it32_direct as di
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R7,
    UC_ARM_REG_R10,
    UC_ARM_REG_SP,
)
from verify_hss import _original
from verify_shoot_x5 import _Shoe

F, R = 0x08000000, 0x20000000

# Group loop entry, exit, row flags, FEC table, camera type.
PROFILES = {
    "v480c": (0x19C4E, 0x19D9A, 0x12E3, 0x59A, 1),
    "v480s": (0x19D1E, 0x19DC8, 0x12E7, 0x598, 3),
    "v480f": (0x19B4C, 0x19C2A, 0x1297, 0x547, 5),
    "v480n": (0x18F06, 0x18FBC, 0x12A7, 0x557, 2),
    "v1midn": (0x18C66, 0x18D1C, 0x12A7, 0x557, 2),
    "v480o": (0x19002, 0x190C4, 0x12DF, 0x591, 4),
}


def mounted(d, image, hss, direct):
    s = ev.dual.SPEEDLITE_NATIVE_TTL_SPECS[d]
    m = ev.load(d)
    g = m.SPEC.ext_sl
    raw = ev.cm4_v100.NATIVE_TTL_RX_SPECS[d]["ttl_arr"]
    start, stop, ui, fec, mount = PROFILES[d]
    fec += R
    u = ev._selector_cpu(image, m.DEVICE["base"], {})
    if find_spec("families.compact_preferences"):
        from families import compact_preferences

        u.mem_write(g.ext_sram + compact_preferences.TX, bytes([int(direct)]))
    role = g.rf_rx_grp_ram - 2
    shot = R + 0x2200
    shoe = R + 0x2300
    for a, x in [
        (role, 3),
        (shoe + 10, mount),
        (shot + 1, hss),
        (s.hss_ram, hss),
        (raw - 1, 26 if hss else 10),
    ]:
        u.mem_write(a, bytes([x]))
    regs = {
        1: {4: role, 5: shot, 6: 0, 8: shoe, 10: R + 0x3500, 11: raw},
        2: {4: 0, 6: shoe, 7: raw, 8: fec, 9: shot},
        3: {5: 0, 8: shoe, 11: g.mode_byte_ram + 1},
        4: {5: 0, 7: fec, 9: shot, 10: R + ui, 11: raw},
        5: {5: shot, 6: shoe, 9: 0, 10: raw, 11: fec},
    }[mount]
    for i in range(5):
        u.mem_write(R + ui + 6 * i + 3, b"\xc0")
    frames = []

    def tx(cpu, a, n, ctx):
        if a == s.send_prop_va:
            frames.append(
                tuple(cpu.reg_read(UC_ARM_REG_R0 + j) & 255 for j in range(3))
            )
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for a in (s.send_prop_va, s.delay_us_va):
        u.hook_add(UC_HOOK_CODE, tx, begin=a, end=a)

    def run(idx=-1, bias=6):
        val = {1: 140, 2: 84, 3: 15, 4: 35, 5: 42}[mount]
        for k, b in regs.items():
            u.reg_write(UC_ARM_REG_R0 + k, b)
        u.mem_write(raw, bytes([val] * 5))
        u.mem_write(
            fec,
            bytes(
                bias if i == idx + g.grp_cur_base and idx >= 0 else 0 for i in range(5)
            ),
        )
        frames.clear()
        u.reg_write(UC_ARM_REG_SP, R + 0x10000)
        u.emu_start((F + start) | 1, F + stop, count=12000)
        if (
            u.reg_read(UC_ARM_REG_PC) != F + stop
            or u.reg_read(UC_ARM_REG_SP) != R + 0x10000
        ):
            raise AssertionError("incomplete radio loop")
        return [(grp, k, vv) for grp, k, vv in frames if k in (185, 229)]

    return run


def docked(d, image, brand, direct, high):
    _, site, sender, delay, en, flags = di._MAIN_TEST[d]
    u = ev._selector_cpu(image, ev.load(d).DEVICE["base"], {})
    base = int(brand != 1)
    fec = R + (0xB28 if d == "it32r" else 0xB26)
    raw = 0x1000FF48 if en else R + 0xB4B
    tags = 0x1000FFC0 if en else R + 0x145D
    z = R + 0x3100
    for addr, val in {
        R + 0x9F6: brand,
        R + 0xBC: brand,
        R + 0xC9: base,
        R + 0xCF: 4 - int(d == "it32_wz" and base),
        R + 0x828: 3,
        flags: 0,
        flags + 0x85: 26 if high else 10,
        z + 1: high,
    }.items():
        u.mem_write(addr, bytes([val]))
    if en:
        u.mem_write(en, bytes([direct * (2 if d == "it32r" else 1)]))
    elif d == "it32_wz":
        # Older builds select at build time. The WZ menu independently
        # selects a TX profile at runtime while retaining the X5 image.
        panel = getattr(ev.load(d), "it32_wz_panel", None)
        if panel is not None:
            u.mem_write(panel.STATE, bytes([6 if direct else 10]))
    for i in range(5):
        u.mem_write(tags + 6 * i + 3, b"\xc0")
    packets = []

    def tx(c, pc, n, ctx):
        if pc == sender:
            packets.append(tuple(u.reg_read(UC_ARM_REG_R0 + j) & 255 for j in range(3)))
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for f in (sender, delay):
        u.hook_add(UC_HOOK_CODE, tx, begin=f, end=f)

    def run(change=-1, value=40, offset=6):
        u.mem_write(
            fec,
            bytes(
                offset if j == change + base and change != -1 else 0 for j in range(5)
            ),
        )
        u.mem_write(raw, bytes([value] * 5))
        u.reg_write(UC_ARM_REG_R7, raw)
        u.reg_write(UC_ARM_REG_R10, z)
        u.reg_write(UC_ARM_REG_SP, R + 0x30000)
        packets.clear()
        u.emu_start((site - 0x1F0) | 1, site + 0x68, count=30000)
        if (
            u.reg_read(UC_ARM_REG_PC) != site + 0x68
            or u.reg_read(UC_ARM_REG_SP) != R + 0x30000
        ):
            raise AssertionError("incomplete host loop")
        return [(g, k, val) for g, k, val in packets if k in (185, 229)]

    return run


class TouchGroups(unittest.TestCase):
    def isolated(self, run, first, count, direct):
        before = run()
        expected = [
            (i + first, k)
            for i in range(count)
            for k in ((0xB9, 0xE5) if direct else (0xB9,))
        ]
        self.assertEqual([(g, k) for g, k, v in before], expected)
        for i in range(count):
            after = run(i)
            self.assertEqual([(g, k) for g, k, v in after], expected)
            self.assertEqual(
                [a[0] for a, b in zip(before, after) if a != b],
                [i + first] * (2 if direct else 1),
            )

    def test_fixed_mounts(self):
        for d in PROFILES:
            for direct in [False, True]:
                image = ev.load(d).apply(
                    _original(d), 0x6210, options={"native_ttl": direct}
                )[0]
                for high in (0, 1):
                    with self.subTest(model=d, direct=direct, hss=high):
                        first = ev.load(d).SPEC.ext_sl.grp_cur_base
                        self.isolated(
                            mounted(d, image, high, direct), first, 5 - first, direct
                        )

    def test_detached(self):
        # Exercise *every* embedded X5 image. These are the real group
        # writers, not the five mode fields of the host configuration.
        for name in di._MAIN_TEST:
            dev = ev.load(name)
            images = [
                dev.apply(
                    _original(name),
                    0x6210,
                    options={"native_ttl": use} if name == "it32_wz" else {},
                )[0]
                for use in (False, True)
            ]
            self.assertEqual(len(dev.SPEC.x5_subs), 7)
            for index, slot in enumerate(dev.SPEC.x5_subs):
                brand, normal, high, _, _ = di._SLOTS[index]
                for use_direct, image in enumerate(images):
                    q = _Shoe(index, image, slot)
                    cpu = q.u

                    def delay(u, pc, size, ctx):
                        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

                    if brand == 1:
                        for entry in (
                            (0x9FEA, 0x9E1C) if index == 3 else (0xA4C2, 0xA2F4)
                        ):
                            cpu.hook_add(
                                UC_HOOK_CODE, delay, begin=F + entry, end=F + entry
                            )
                    cpu.mem_write(
                        R + di._X5_ENABLE[index], bytes([0xA5 if use_direct else 0])
                    )
                    for hs, site in enumerate((normal, high)):
                        with self.subTest(
                            name=name, slot=index, linear=use_direct, hss=hs
                        ):
                            cpu.mem_write(R + 0x154, bytes([26 if hs else 10]))
                            if brand == 1:
                                cpu.mem_write(R + 0x188, bytes([146, 148, 150, 152]))
                                cpu.mem_write(R + 0x17C, bytes([1, 2, 3, 4]))
                                start, stop = site - (46 if hs else 52), site + 20
                                count = 3 if hs else 4
                            else:
                                count = 1
                                start = 0x7C02 if index == 4 and not hs else site - 4
                                stop = site + 4
                                cpu.reg_write(UC_ARM_REG_R0 + 2, 55)
                                cpu.reg_write(UC_ARM_REG_R0 + 4, 55)
                            cpu.reg_write(UC_ARM_REG_SP, R + 0x3000)
                            q.frames.clear()
                            cpu.emu_start((F + start) | 1, F + stop, count=12000)
                            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), F + stop)
                            self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), R + 0x3000)
                            sent = [
                                (g, k)
                                for a, g, k, v in q.frames
                                if a == 0xA9 and k in (0xB9, 0xE5)
                            ]
                            self.assertEqual(
                                sent,
                                [
                                    (10 + i, k)
                                    for i in range(count)
                                    for k in ((0xB9, 0xE5) if use_direct else (0xB9,))
                                ],
                            )

    def test_docked(self):
        for d in di._MAIN_TEST:
            # WZ uses its build option, other hosts have a separate saved selector.
            for direct in (False, True):
                dev = ev.load(d)
                opts = {"native_ttl": direct} if d == "it32_wz" else {}
                image = dev.apply(_original(d), 0x6210, options=opts)[0]
                for mount in (1, 2, 3, 4, 5, 7):
                    for high in (0, 1):
                        with self.subTest(host=d, mount=mount, direct=direct, hss=high):
                            first = int(mount != 1)
                            value = {1: 160, 3: 15, 2: 90, 7: 82}.get(mount, 35)
                            replay = docked(d, image, mount, direct, high)
                            self.isolated(
                                lambda changed=-1, replay=replay, value=value: replay(
                                    changed, value
                                ),
                                first,
                                4 - first,
                                direct,
                            )


if __name__ == "__main__":
    unittest.main()
