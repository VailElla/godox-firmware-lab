"""Run registered A9 receivers and their downstream color conversions offline."""
from pathlib import Path
import unittest

import common
import devices
from verify_direct_ev import _arm, _prop, _selector_cpu
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC

# Independent native field addresses and PWM argument loaders, pinned by image.
# Initial AD300: level (0..9), enable, temperature byte; other three store
# temperature one byte after the enable. AD600BM II is a different driver.
BOARDS = {
    "ad300":      (0x195, 0x196, 0x197, 0x08009A48, 0x08009A50),
    "ad300proii": (0x081, 0x07C, 0x07D, 0x080161C2, 0x080161CA),
    "ad400proii": (0x00E, 0x009, 0x00A, 0x0801769E, 0x080176A6),
    "ad600proii": (0x085, 0x080, 0x081, 0x0801709E, 0x080170A6),
}
RAM = 0x20000000


def expected(did, hundred, prior):
    if not 18 <= hundred <= 100:
        return prior
    steps = range(30, 61, 5) if did == "ad300" else range(28, 61)
    return min(steps, key=lambda value: abs(value - hundred))


class ModelingTemperature(unittest.TestCase):
    def test_ad300_uses_local_steps(self):
        self.assertEqual([expected("ad300", i, 45) for i in (0, 18, 30, 32, 33, 47, 48, 59, 100, 255)],
                         [45, 30, 30, 30, 35, 45, 50, 60, 60, 45])
        self.assertEqual(expected("ad400proii", 47, 30), 47)
        self.assertEqual(expected("ad600proii", 22, 50), 28)

    def check_receiver(self, did, module, original, options):
        dim, on, ct, start, stop = BOARDS[did]
        image, _ = module.apply(original, 0x6B21, options=options)
        handlers, energy, _, memory = _arm(did, original)
        self.assertEqual(len(handlers), 1 if did == "ad300" else 2)
        for handler in handlers:
            cpu = _selector_cpu(image, module.DEVICE["base"], memory)
            for group in range(16):
                index = (group + 6) % 16
                if did == "ad300":
                    cpu.mem_write(module.EXT_GRP_ADDR, bytes([index + 1]))
                    cpu.mem_write(RAM + 0x1A9, bytes([min(index + 1, 5)]))
                else:
                    cpu.mem_write(next(iter(memory)), bytes([index]))
                cpu.mem_write(RAM + dim, b"\x03")
                _prop(cpu, handler, group, 0xD1, 45)
                self.assertEqual(cpu.mem_read(RAM + dim, 1)[0], 4 if did == "ad300" else 45)
                for v in range(256):
                    old = 35 if v > 45 else 55
                    cpu.mem_write(RAM + ct, bytes([old]))
                    cpu.mem_write(RAM + on, bytes([v % 2]))
                    cpu.mem_write(energy, b"\x77")
                    before = cpu.mem_read(RAM, 0xA00)
                    _prop(cpu, handler, (group + 1) % 16, 0xD8, v)
                    self.assertEqual(cpu.mem_read(RAM, len(before)), before)
                    _prop(cpu, handler, group, 0xD8, v)
                    color = expected(did, v, old)
                    before[ct] = color
                    self.assertEqual(cpu.mem_read(RAM, len(before)), before, (did, handler, group, v))
                    # Execute the native load through the argument of its own
                    # PWM path; first generation then divides by 5 in ROM.
                    cpu.emu_start(start | 1, stop, count=10)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
                    if did == "ad300":
                        self.assertEqual((cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)),
                                         (color - 30, 5))
                    else:
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_R1), color - 28)
                _prop(cpu, handler, 0x50, 0xD8, 40)
                self.assertEqual(cpu.mem_read(RAM + ct, 1)[0], 40)

    def test_local_receivers(self):
        tested = 0
        for did in BOARDS:
            module = devices.load(did)
            path = Path(common.resolve_repo_path(module.DEVICE["image"]))
            if not path.is_file():
                continue
            original = path.read_bytes()
            self.assertEqual(common.sha256_hex(original), module.DEVICE["sha256"])
            for opts in ({}, {o["id"]: False for o in module.DEVICE["options"] if o.get("type", "bool") == "bool"}):
                with self.subTest(did=did, options=opts):
                    self.check_receiver(did, module, original, opts)
            tested += 1
        if not tested:
            self.skipTest("Local images required for both receiver entries")


if __name__ == "__main__":
    unittest.main()
