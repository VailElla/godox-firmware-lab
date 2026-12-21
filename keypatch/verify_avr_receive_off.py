"""G1 receiver regression for the OFF sentinel and six-tick display rounding."""

from __future__ import annotations

import unittest
from itertools import product

import fri
from families.g1_fri import AvrEmu
from verify_hss import _original

from devices import load

MODELS = (
    "ad360iin",
    *(model + mount for model in ("v860ii", "tt685") for mount in "nsfo"),
)


def stop(_):
    return "stop"


def build(d, low=True, od=True):
    m = load(d)
    cfg = {"unlock_1024": low, "overdrive_11": od}
    data = m.apply(_original(d), 0x5261, options=cfg)[0]
    return fri.unpack_fri(data)["payload"], m.SPEC["flash_ext"], m.SPEC["power_spec"]


class ReceiveOff(unittest.TestCase):
    def test_round_every_byte(self):
        for d in MODELS:
            with self.subTest(device=d):
                rom, fe, ps = build(d)
                ri = fe["rf_disp_round"]
                cpu = AvrEmu(rom, {ri["exit"]: stop})
                for x in range(256):
                    cpu.regs[24] = x
                    cpu._set16(ri["idx_reg"], 1)
                    cpu.sram[ps["disp_arr"] + 1] = 0x55
                    self.assertTrue(
                        cpu.run(ri["addr"], max_insns=80), (d, x, cpu.stop_reason)
                    )
                    result = 6 * ((x + 5) // 6) if x <= 60 else 255
                    self.assertEqual(cpu.sram[ps["disp_arr"] + 1], result, (d, x))
                    self.assertEqual(cpu.pc, ri["exit"])

    def test_off_and_next_setting(self):
        for d, low, od in product(MODELS, (False, True), (False, True)):
            with self.subTest(device=d, minimum=low, od=od):
                rom, fe, ps = build(d, low, od)
                cpu = AvrEmu(rom)
                cpu.load_data_section(ps["df"])
                cpu.sram[fe["wireless_ram"]] = 4
                cpu.sram[fe["gr_ram"]] = 1
                start = fe["rf_entry"] - 4
                power = ps["pwr_arr"] + 1
                display = ps["disp_arr"] + 1
                initial = cpu.sp
                for slot in range(16):
                    group = (slot + 10) & 15
                    cpu.sram[fe["ext_gr_ram"]] = slot
                    for dest, val, want in (
                        (group, 20, 12),
                        ((group + 1) & 15, 255, 12),
                        (group, 255, 255),
                        (group, 20, 12),
                        (80, 255, 255),
                        (group, 10, 6),
                    ):
                        cpu.regs[24], cpu.regs[22], cpu.regs[20] = dest, 188, val
                        self.assertTrue(
                            cpu.run(start, max_insns=600),
                            (d, slot, dest, val, cpu.stop_reason),
                        )
                        self.assertEqual(cpu.sp, initial)
                        self.assertEqual(
                            (cpu.sram[power], cpu.sram[display]), (want, want)
                        )


if __name__ == "__main__":
    unittest.main()
