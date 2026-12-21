"""Cross-check iT30Pro TTL with V100 S RC9 in both directions.
Only the transport is stubbed. No physical radio or USB is opened.
"""

from lvgl import check
from menu import FLAGS
from shoot import TTL_SPEC, expected_eff_b0, linear
from targets import hw
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP


class Target:
    def __init__(self, image, v100):
        self.v100 = v100
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        u.mem_map(0x08000000, 0x200000)
        u.mem_map(0x10000000, 0x10000)
        u.mem_map(0x20000000, 0xC0000)
        base = 0x08008000 if v100 else 0x0800C000
        u.mem_write(base, image if v100 else image[:688128])
        self.stack = int.from_bytes(u.mem_read(base, 4), "little")
        self.frames = []
        if v100:
            self.fifo, self.buf, self.delay = 0x08014C72, 0x200003BB, 0x08025114
            self.flags, self.role, self.routine, self.receive = (
                0x1000FE88,
                0x2000038C,
                0x080BCC08,
                0x08017880,
            )
            self.hss, self.brand, self.slot = 0x20000564, 0x2000059C, 0x20000555
            check(
                image[0xB4C04:0xB4C0C] == bytes.fromhex("00f03bb800f06db8"),
                "V100 RC9 entry changed",
            )
        else:
            self.fifo, self.buf, self.delay = hw.fifo, hw.buf, hw.delay
            self.flags, self.role, self.routine, self.receive = (
                FLAGS,
                hw.role,
                TTL_SPEC.cave_va,
                hw.receive,
            )
            self.hss, self.brand, self.slot = hw.shot, hw.brand, hw.rx_slot
        for addr in (self.fifo, self.delay):
            u.hook_add(UC_HOOK_CODE, self.capture, begin=addr, end=addr)

    def capture(self, u, pc, _size, _data):
        if pc == self.fifo:
            self.frames.append(bytes(u.mem_read(self.buf, 4)))
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def call(self, address, *args):
        u = self.u
        u.reg_write(UC_ARM_REG_SP, self.stack)
        u.reg_write(UC_ARM_REG_LR, 0x081FF001)
        for i, num in enumerate(args):
            u.reg_write(UC_ARM_REG_R0 + i, num)
        u.emu_start(address | 1, 0x081FF000, count=3000)
        check(
            u.reg_read(UC_ARM_REG_SP) == self.stack and u.reg_read(UC_ARM_REG_PC) == 0x081FF000,
            "Unbalanced TTL path",
        )

    def byte(self, addr, n=None):
        if n is None:
            return self.u.mem_read(addr, 1)[0]
        self.u.mem_write(addr, bytes([n]))

    def tx(self, direct, hss, wire, value):
        self.frames.clear()
        self.byte(self.flags, (3 if direct else 1) if self.v100 else (8 if direct else 0))
        if not self.v100 and TTL_SPEC.hss_mode == "nz":
            self.byte(TTL_SPEC.hss_ram, int(hss))
        else:
            self.byte(self.hss, 0x1A if hss else 0x0A)
        self.byte(self.role, 3)
        # Use the iT overlay's explicit destinations for D/E. Exercise
        # real slot mapping in shoot.py via complete camera packets.
        slot = wire - 9 if self.v100 else wire - 10 + hw.first
        if not self.v100 and slot > 3:
            slot = wire | 0x80
        if wire == 0x50:
            slot = wire
        self.call(self.routine, slot, 0xB9, value)
        return self.frames[:]

    def rx(self, auto, wire, frames):
        first = 1 if self.v100 else hw.first
        slot = wire - 10 + first if 10 <= wire <= 13 else first
        self.byte(self.role, 4)
        self.byte(self.role + 2, wire)
        self.byte(self.slot, slot)
        self.byte(self.flags, int(auto) if self.v100 else 0 if auto else 16)
        self.byte(self.flags + 1, 0)
        self.byte(self.brand, 3)
        self.byte(self.hss + 1 + slot, 0x77)
        result = []
        for frame in frames:
            self.call(self.receive, *frame[1:])
            result.append((self.byte(self.hss + 1 + slot), self.byte(self.brand)))
        return result


def compare(image, ref):
    it, v = Target(image, False), Target(ref, True)
    tx_cases = rx_cases = 0
    for direct in (False, True):
        for hss in (False, True):
            for wire in (10, 11, 12, 13, 14, 0x50):
                for value in range(256):
                    sent = it.tx(direct, hss, wire, value)
                    other = v.tx(direct, hss, wire, value)
                    expected = [bytes([0xA9, wire, 0xB9, value])]
                    if direct:
                        expected.insert(0, bytes([0xA9, 0x50, 0xE0, 0x20 + int(hss)]))
                        if wire != 0x50:
                            expected.append(bytes([0xA9, wire, 0xE5, linear(value)]))
                    check(other == expected, f"V100 S TX mismatch {wire} {value} {other}")
                    if direct:
                        expected[0] = bytes((0xA9, 0x50, 0xE0, TTL_SPEC.proto_hi + int(hss)))
                        if wire != 0x50:
                            eff = expected_eff_b0(TTL_SPEC.brand, value, int(hss))
                            expected[-1] = bytes((0xA9, wire, 0xE5, eff))
                    if wire != 0x50 and wire >= hw.slots + 10:
                        # Direct encoder invocation may have emitted its global
                        # header. No group-specific exposure may leave.
                        expected = expected[:1] if direct else []
                    check(sent == expected, f"iT30Pro TX mismatch {wire} {value} {sent}")
                    tx_cases += 1
                    if value not in (0, 1, 16, 17, 34, 90, 100, 127, 254, 255):
                        continue
                    for auto in (False, True):
                        address = wire if wire != 0x50 else 13
                        tail = [bytes([0xA9, address, 0xB9, 0x41])]
                        for frames in (other, sent):
                            actual = it.rx(auto, address, frames + tail)
                            reference = v.rx(auto, address, frames + tail)
                            check(
                                actual == reference and actual[-1] == (0x41, 3),
                                f"TTL RX mismatch {wire} {value} {auto} {actual} {reference}",
                            )
                            rx_cases += 1
    return {
        "tx_sequences": tx_cases,
        "cross_rx_sequences": rx_cases,
        "ttl_tx": hw.default_groups,
        "ttl_rx": "ABCDE",
        "broadcast": True,
        "hss": True,
        "standard_fallback": True,
    }
