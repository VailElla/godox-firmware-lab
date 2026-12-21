"""Test the three external speedlight groups independently of the local row."""

from __future__ import annotations

import unittest

import verify_direct_ev as ev
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP
from verify_hss import _original

F, R = 0x08000000, 0x20000000
# Compensation base, camera store, a non-saturating input for this image.
INPUT = {
    "tt350s": (0x72, 0xCF34, 16),
    "v350s": (0x6C, 0xD104, 16),
    "tt350n": (0x72, 0xCB2E, 88),
    "v350n": (0x74, 0xCCEE, 88),
    "tt350f": (0x84, 0xCF00, 42),
    "v350f": (0x17E, 0xD09C, 42),
    "tt350o": (0x74, 0xD3F4, 40),
    "v350o": (0x74, 0xD5B8, 40),
    "tt350p": (0x174, 0xD6B8, 96),
    "tt350c": (0x72, 0xD25A, 148),
    "v350c": (0x8E, 0xD3CA, 148),
}
WAITS = {"tt350c": (0xEC90, 0xEBBA), "v350c": (0xEE24, 0xED4E)}


# Call target and packet buffer at final radio handoff. Neither depends on
# whether the menu extension is present.
RADIO = {
    "tt350c": (0xE650, 0xEF),
    "tt350n": (0xC3D8, 0xF3),
    "tt350s": (0xC5B8, 0xFF),
    "tt350f": (0xC534, 0x10D),
    "tt350o": (0xC2BC, 0xF9),
    "tt350p": (0xC7A4, 0x1F3),
    "v350c": (0xE7AC, 0x111),
    "v350n": (0xC544, 0x215),
    "v350s": (0xC72C, 0xFF),
    "v350f": (0xC664, 0x205),
    "v350o": (0xC41C, 0xFD),
}


class CompactGroups(unittest.TestCase):
    def test_independent_compensation(self):
        self.assertEqual(set(INPUT), ev._COMPACT)
        for name in INPUT:
            for direct in (False, True):
                with self.subTest(model=name, direct=direct):
                    device = ev.load(name)
                    image = device.apply(
                        _original(name), 0x5261, {"native_ttl": direct}
                    )[0]
                    if image.startswith(b"DfuSe"):
                        image = ev.dfuse.unpack_dfu(image)["payload"]
                    if direct and hasattr(device, "segment_panel"):
                        self.check_groups(name, image, False)
                    self.check_groups(name, image, direct)

    def check_groups(self, name, image, direct):
        s = ev.compact._MODEL_SPECS[name]
        cpu = ev._selector_cpu(image, ev.load(name).DEVICE["base"], {})
        sites = [site for site, mode in s["b9_bls"]]
        raw = s["rx"]["ttl_ram"]
        sent = []
        driver, buffer = RADIO[name]
        if hasattr(ev.load(name), "segment_panel"):
            cpu.mem_write(ev.load(name).segment_panel.RAM, bytes([int(direct)]))

        def radio(u, pc, size, ctx):
            if pc == F + driver:
                header, g, k, v = u.mem_read(R + buffer, 4)
                self.assertEqual(header, 0xA9)
                if k == 0xE0:
                    self.assertTrue(direct)
                    self.assertEqual(g, 80)
                else:
                    sent.append((g, k, v))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        for call in (F + driver, *(F + delay for delay in WAITS.get(name, ()))):
            cpu.hook_add(UC_HOOK_CODE, radio, begin=call, end=call)

        def step(start, end, regs):
            for i, v in regs.items():
                cpu.reg_write(UC_ARM_REG_R0 + i, v)
            cpu.reg_write(UC_ARM_REG_SP, R + 0x4000)
            cpu.emu_start(start | 1, end, count=40000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), end)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), R + 0x4000)

        fec, address, value = INPUT[name]
        fec += R
        a = F + address
        mount = name[-1]
        c = mount == "c"
        cpu.mem_write(fec + 4, bytes([1] * 4))

        def inputs():
            cpu.mem_write(raw, bytes(3 if c else 4))
            if c:
                for i, offset in enumerate((0, 28, 48)):
                    step(a + offset, a + offset + 4, {0: value + 4 * i})
            elif mount == "n":
                buf = R + 0x2100
                cpu.mem_write(buf + 3, bytes([value, value + 1, value + 2]))
                if name == "v350n":
                    cpu.mem_write(buf + 2, bytes([value - 1]))
                    step(a, a + 18, {1: buf, 6: buf})
                else:
                    step(a, a + 16, {0: buf, 2: value - 1})
            elif mount == "s":
                step(a, a + 28, {3: value | 32, 4: 3})
            elif mount == "f":
                step(a, a + 6, {1: 1})
                step(a + 12, a + 20, {0: raw, 1: value})
            elif mount == "o":
                step(a, a + 14, {3: value})
            else:
                step(a, a + 10, {0: value})
            expect = (
                (value, value + 4, value + 8)
                if c
                else (
                    (value - 1, value, value + 1, value + 2)
                    if mount == "n"
                    else (value,) * 4
                )
            )
            self.assertEqual(tuple(cpu.mem_read(raw, len(expect))), expect)

        for high in (False, True):
            if c:
                start = sites[1] - 44 if high else sites[0] - 68
                end = sites[-1] + 4 if high else sites[0] + 18
            else:
                start = (
                    sites[3] - 58
                    if high
                    else sites[0]
                    - {"tt350s": 184, "v350s": 184, "tt350n": 200, "v350n": 196}.get(
                        name, 190
                    )
                )
                end = sites[-1 if high else 2] + 4
            cpu.mem_write(raw - 1, bytes([26 if high else 10]))

            def run(changed=-1, start=start, end=end):
                inputs()
                step_value = 6 if c else 250
                cpu.mem_write(
                    fec + int(not c),
                    bytes(step_value if i == changed else 0 for i in range(3)),
                )
                sent.clear()
                step(start, end, {6: raw - 1})
                # External A-C only. Check the address after conversion.
                self.assertEqual(
                    [(g, k) for g, k, v in sent],
                    [
                        (10 + i, k)
                        for i in range(3)
                        for k in ((185, 229) if direct else (185,))
                    ],
                )
                return [v for g, k, v in sent]

            before = run()
            width = 1 + int(direct)
            if c and high:
                self.assertEqual(len(set(before[::width])), 1)
            for i in range(3):
                after = run(i)
                self.assertEqual(
                    [
                        j // width
                        for j, (x, y) in enumerate(zip(before, after))
                        if x != y
                    ],
                    [i] * width,
                    (high, i, before, after),
                )


if __name__ == "__main__":
    unittest.main()
