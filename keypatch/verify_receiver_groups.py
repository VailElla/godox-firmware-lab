"""Replay directed B9 and E5 at every supported receive address.

Only the receiver address is changed. Keep the local power slot at a
known valid value. Never index the shorter native arrays by a wire ID.
"""

from __future__ import annotations

import unittest

import verify_direct_ev as ev
from verify_hss import _original, _put

R = 0x20000000
# Per-board EXT_GROUP. The first five layouts start at 1.
EXT = {
    "ad100": 0x487,
    "ad200": 0x421,
    "ad200_v1": 0x335,
    "ad200a": 0x370,
    "ad300": 0x495,
    "ad1200": 0x1440,
}


def selector(name, memory):
    if name in EXT:
        return R + EXT[name], int(name != "ad1200")
    if name in ev._MATRIX:
        return ev.cm0_speedlite._GR16_RAM_ADDR, 0
    if name == "tt350p":
        return ev.load(name)._EXT_GRP_ADDR, 0
    if name in ev._COMPACT:
        spec = ev.load(name).SPEC
        return spec.settings_base + len(spec.cfn_max_table) + 3, 0
    if (
        name in ev.legacy_direct.RECEIVERS
        or name in ev.cm4_proii.PROII_NTTL_SPECS
        or name == "ad100proii"
    ):
        return next(iter(memory.items()))
    (address,) = (a for a, value in memory.items() if value == 10)
    return address, 10


def thumb(name, original, image):
    dev = ev.load(name).DEVICE
    if dev["image"].lower().endswith(".dfu"):
        image = ev.dfuse.unpack_dfu(image)["payload"]
    handlers, energy, profile, memory = ev._arm(name, original)
    address, base = selector(name, memory)
    for handler in handlers:
        cpu = ev._selector_cpu(image, dev["base"], memory)

        # G3's dial wraps 1..3 (0x0800c806). Native D/E array cells
        # are not selectable. Do not feed them to the dispatcher.
        for index in range(3 if name == "v860iin_g3" else 16):
            _put(cpu, address, (base + index) % 16 if base == 10 else base + index)
            slot = energy + (index if name == "v860iin_g3" else 0)

            def receive(group, key, value, cpu=cpu, handler=handler, slot=slot):
                ev._prop(cpu, handler, group, key, value)
                return (
                    cpu.mem_read(slot, 1)[0],
                    cpu.mem_read(profile, 1)[0] if profile else None,
                )

            if name.startswith("v100"):
                manual = {
                    "v100s": 0x521,
                    "v100n": 0x4E1,
                    "v100o": 0x51B,
                    "v100f": 0x4D1,
                    "v100c": 0x51F,
                }[name]
                group = (index + 10) % 16
                for value in (53, 76):
                    receive(group, 0xBC, value)
                    receive((group + 1) % 16, 0xBC, 65)
                    if cpu.mem_read(R + manual, 1)[0] != value:
                        raise AssertionError(f"{name} BC group {group} mismatch")
                if index >= 5:
                    before = receive(80, 0xC0, 3)
                    for key in (0xB9, 0xE5):
                        if receive(group, key, 106) != before:
                            raise AssertionError(
                                f"{name} TTL changed on manual group {group}"
                            )
                    continue
            yield handler, index, receive


def avr(name, image):
    spec = ev.load(name).SPEC
    profile, value = ev.avr_direct.RX[name]
    layout = spec.get("flash_ext") or spec["x1r_ext"]
    addr = layout.get("ext_gr_ram", layout.get("gr_addr"))
    entry = layout["rf_entry"] - {"x1rc_g1": 16, "x1rn_g1": 20, "x1rs_g1": 18}.get(
        name, 4
    )
    cpu = ev.g1_fri.AvrEmu(ev.fri.unpack_fri(image)["payload"])
    if spec.get("power_spec"):
        cpu.load_data_section(spec["power_spec"]["df"])
    sp = cpu.sp

    def receive(group, key, power):
        cpu.regs[24], cpu.regs[22], cpu.regs[20] = group, key, power
        if not cpu.run(entry, max_insns=2000) or cpu.sp != sp:
            raise AssertionError(f"{name} {group}/{key:#x} failed to return")
        return cpu.sram[value], cpu.sram[profile]

    for index in range(16):
        cpu.sram[addr] = index + int(name == "ad600")
        yield entry, index, receive


class ReceiveGroups(unittest.TestCase):
    def test_it30_gr_filter(self):
        for name in sorted(n for n in ev._RECEIVERS if n.startswith("it30pro")):
            with self.subTest(name=name):
                original = _original(name)
                image = ev.load(name).apply(
                    original, 0x5261, options={"tx_gr_scroll": True}
                )[0]
                for entry, index, rx in thumb(name, original, image):
                    group = (index + 10) % 16
                    with self.subTest(entry=hex(entry), group=group):
                        start = rx(80, 0xC0, 3)
                        standard = rx(group, 0xB9, 100 + index)
                        direct = rx(group, 0xE5, 140 + index)
                        self.assertEqual(
                            standard, (100 + index, 3) if index < 5 else start
                        )
                        self.assertEqual(
                            direct, (140 + index, 1) if index < 5 else start
                        )

    def test_address_isolation(self):
        self.assertEqual(len(ev._RECEIVERS), 83)
        for name in sorted(ev._RECEIVERS):
            with self.subTest(name=name):
                original = _original(name)
                opts = {"tx_gr_scroll": False} if name.startswith("it30pro") else {}
                image = ev.load(name).apply(original, 0x5261, options=opts)[0]
                cases = (
                    avr(name, image)
                    if name in ev.avr_direct.RX
                    else thumb(name, original, image)
                )
                for entry, index, rx in cases:
                    group = (10 + index) % 16
                    with self.subTest(entry=hex(entry), group=group):
                        rx(80, 0xC0, 3)
                        first = rx(group, 0xB9, 72)
                        second = rx(group, 0xB9, 121)
                        self.assertNotEqual(first, second)
                        if name not in ev._COMPACT:
                            self.assertEqual(second, (121, 3))
                        for other in range(16):
                            if other != group:
                                self.assertEqual(rx(other, 0xB9, 110), second, other)
                                self.assertEqual(rx(other, 0xE5, 140), second, other)
                        direct = rx(group, 0xE5, 160)
                        if name in ev._COMPACT:
                            self.assertEqual(
                                direct,
                                (ev.compact_direct._slot(name[-1], False, 160), None),
                            )
                        else:
                            self.assertEqual(direct, (160, 1))
                        self.assertEqual(rx(group, 0xB9, 121), second)


if __name__ == "__main__":
    unittest.main()
