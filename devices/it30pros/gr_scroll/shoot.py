"""Run complete Sony MI packets and the legacy input interrupt in Unicorn.

Only external clock, physical firing primitives and SPI/radio I/O are
replaced. This is a protocol test. It does not characterize output or lag.
"""

import struct

from controls import CCT, PLUS, VALUE, command
from lvgl import GROUPS, STATE, check
from menu import FLAGS, LAMP, PIN, SHOOT, Menu
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_PRIMASK,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)

RADIO = 0x200003D8
SLOT = 0x200005C1
TTL_VALUE = 0x200005D1
BRAND = 0x20000609
MODE = 0x20000580
SHOE = 0x200004B0
SHOT = 0x200005D0
READY = 0x200005CA
RX_STATE = 0x2001FF90
ALL, CONTACT, FLASH, STANDARD, OEM_ONLY = (1, 2, 4, 8, 16)
SPI = 0x0801CE34
RX_ENTRY = 0x0801B70C
CONTACT_IRQ = 0x0800FACC
LOCAL_M = 0x08016134


def linear(value):
    """V100 S: nearest 8-unit EV code, saturated, with no unsigned wrap."""
    delta = 4 * (value - 17)
    rounded = (abs(delta) + 2) // 5
    return min(255, max(0, 112 + (rounded if delta >= 0 else -rounded)))


class Camera(Menu):
    def __init__(self, image):
        super().__init__(image)
        self.local = []
        self.u.mem_map(0x40013000, 0x1000)
        self.u.mem_write(0x40013C14, struct.pack("<I", 1 << 10))
        self.u.mem_write(0x40020010, bytes(4))
        self.byte(READY, 1)
        for addr in (
            0x0804DF90,
            0x0804DF94,
            0x08011E40,
            LOCAL_M,
            0x0800F968,
            0x08017654,
            0x0800DA80,
            0x0800D914,
        ):
            self.u.hook_add(UC_HOOK_CODE, self.hardware, begin=addr, end=addr)
        self.drain()

    def hardware(self, u, pc, _size, _ctx):
        if pc == 0x0804DF94:
            u.reg_write(UC_ARM_REG_R0, 1)  # simulated hardware ready
        elif pc not in (0x0804DF90, 0x08011E40):
            self.local.append(pc)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def result(self):
        check(
            self.u.reg_read(UC_ARM_REG_SP) == 0x2001F478
            and not self.u.reg_read(UC_ARM_REG_PRIMASK),
            "Unbalanced input path",
        )
        frames = self.frames[:]
        self.frames.clear()
        return frames

    def packet(self, body, *, good=True):
        check(not self.frames, "RF traffic outside the shot")
        for value in [*body, (sum(body) + int(good)) & 255]:
            self.call(SPI, value)
        check(self.byte(SHOE + 0x19) == 0, "Incomplete MI packet")
        return self.result()

    def prepare(self, hss=0, *, gains=(48, 64, 80, 96), good=True, third=0):
        return self.packet([0xB6, hss, third, *gains, 0], good=good)

    def edge(self):
        self.local.clear()
        self.call(CONTACT_IRQ)
        return self.result(), self.local[:]

    def arm(self):
        for idx in range(3):
            self.byte(0x20000E66 + 6 * idx, 0x80)


def verify_contact(image):
    d = Camera(image)
    d.switch(3)
    d.goto(SHOOT)
    d.click()
    d.goto(PIN)
    d.click()
    check(d.byte(FLAGS) == CONTACT, "Single contact did not suppress All-Shoot")
    d.switch(1)
    d.drain()
    d.detail("A")
    for mode in ("OFF", "M", "OFF", "M"):
        d.key(VALUE)
        check(d.mode() == mode, "TTL available in single-contact mode")
    d.back()
    d.drain()
    # Both contact states of an attached dedicated adapter. The legacy
    # choice is local; it must not overwrite the camera's actual state.
    for signal in (0, 1):
        d.byte(SHOE + 6, signal)
        d.byte(0x2000056B, 1)
        check(not d.packet([0xB2, 0x50, 64]) and not d.prepare(1), "Digital flash while Legacy")
        check(d.byte(SHOT) == 0, "A digital packet armed legacy HSS")
        check(d.edge() == ([b"\xd5\x09"], [LOCAL_M]), "More or fewer than one M/trigger dispatch")
        check(d.byte(SHOE + 6) == signal, "Legacy overwrote shoe type")
    guards = (
        (READY, 0),
        (READY, 2),
        (0x200005F8, 1),
        (0x200005F2, 1),
        (MODE, 2),
        (MODE + 2, 0),
        (SHOT, 0x1A),
        (0x20000079, 0x80),
        (0x20000078, 0),
        (0x40020011, 4),
    )
    for addr, value in guards:
        before = d.byte(addr)
        d.byte(addr, value)
        check(d.edge() == ([], []), f"Spurious single-pin event at {addr:#x}")
        d.byte(addr, before)
    d.byte(RADIO, 0)
    check(d.edge() == ([], [LOCAL_M]), "On-camera single pin transmitted RF")
    d.byte(MODE, 0)
    check(d.edge() == ([], []), "On-camera TTL forced a manual pulse")
    d.byte(MODE, 1)
    d.byte(RADIO, 3)
    d.byte(SHOE + 6, 0)
    d.byte(FLAGS, 0)
    d.byte(0x2000056B, 1)
    check(d.edge() == ([], [0x0800DA80]), "Digital contact route failed to resume")
    return {"digital_ignored": True, "edge_cases": len(guards) + 5, "original_route": True}


def verify_shoot(image):
    d = Camera(image)
    off = b"\xa9\x50\xb4\x02"
    d.byte(SHOE + 5, 0)
    d.u.mem_write(0x2000058D, b"\x20\x32\x46")
    check(not d.prepare(good=False), "Invalid camera checksum")
    check(d.prepare() == [b"\xa9\x50\xb3\x00", off], "One-Shoot resent M settings")
    d.byte(SHOT, 0)
    d.switch(3)
    d.goto(SHOOT)
    d.click()
    d.switch(1)
    d.drain()
    repeated = []
    for _ in range(2):
        packets = d.prepare()
        for name in "ABC":
            check(
                command(name, 0xB1, 1) in packets
                and command(name, 0xBC, d.byte(0x2000058D + "ABC".index(name))) in packets,
                "Incomplete All-Shoot snapshot",
            )
        check(packets[-1] == off, "Shot before sync")
        repeated.append(packets)
        d.byte(SHOT, 0)
    check(repeated[0] == repeated[1], "All-Shoot reused previous photographer's cached parameters")
    d.select(GROUPS)
    d.drain()
    for name in "ADE":
        d.detail(name)
        if d.mode() == "M":
            d.key(VALUE)
        d.key(VALUE)
        check(d.mode() == "TTL", "Missing metered group")
        d.back()
    for name in "F3":
        d.detail(name)
        d.manual()
        d.drag(155, 30, 66, 30, 5)
        d.back()
    d.drain()
    d.arm()
    check(d.rd(STATE + 0x5C, 2) == 0x19, "A/D/E must own three independent slots")
    shots = 0
    for tx in (ALL, ALL | STANDARD):
        for rx in (0, OEM_ONLY):
            d.byte(FLAGS, tx | rx)
            for hss in (0, 1):
                for sample in (0, 16, 48, 127, 224, 255):
                    prep = d.packet([0xB2, 0x50, sample])
                    check(not any(f[2] == 0xE5 for f in prep), "Broadcast E5 would be a mask")
                    check(
                        sum(f[2] == 0xE0 for f in prep)
                        == int(not (tx & STANDARD) and sample < 128),
                        "Wrong preflash header",
                    )
                    frames = d.prepare(hss, gains=(48, sample, 80, 96), third=12)
                    check(frames[-1] == off, "Mixed exposure missing sync")
                    check(frames.count(b"\xa9\x50\xc0\x03") == 1, "Camera brand count")
                    for name in "ADE":
                        group = command(name, 0, 0)[1]
                        subset = [f[2:] for f in frames if f[1] == group]
                        keys = [f[0] for f in subset]
                        check(
                            keys == ([0xB1, 0xB9] if tx & STANDARD else [0xB1, 0xB9, 0xE5]),
                            f"Wrong TTL keys: {name} {subset}",
                        )
                        check(subset[0] == b"\xb1\x00", "TTL set to manual")
                        if not tx & STANDARD:
                            check(subset[-1][1] == linear(subset[1][1]), "Linear TTL rounding")
                    for name in "BCF123":
                        idx = command(name, 0, 0)[1]
                        packets = [f[2:] for f in frames if f[1] == idx]
                        check(
                            len(packets) == 2
                            and packets[0] == b"\xb1\x01"
                            and packets[1][0] == 0xBC,
                            "Unexpected manual/disabled commands",
                        )
                        if name in "F123":
                            check(
                                packets[1][1] == (130 if name in "F3" else 255),
                                "M floor or OFF lost",
                            )
                    check(
                        [f[3] for f in frames if f[2] == 0xE0]
                        == ([] if tx & STANDARD else [0x20 + hss] * 3),
                        "Protocol header count or HSS bit",
                    )
                    check(not d.local, "Preparation fired the local head")
                    d.byte(SHOT, 0)
                    shots += 1
    d.byte(MODE, 2)
    d.u.mem_write(0x200005C3, b"\1\0\1")
    d.u.mem_write(0x20000568, b"\x14\x18")
    d.byte(0x20000598, 40)
    d.byte(FLAGS, ALL)
    frames = d.prepare()
    for item in ("a950b102", "a950be14", "a950bf18", "a90abd28", "a90bbdff", "a90cbd28"):
        check(frames.count(bytes.fromhex(item)) == 1, "Multi group replay: " + item)
    d.byte(SHOT, 0)
    d.byte(FLAGS, 0)
    check(not any(f[2] in (0xB1, 0xBD, 0xBE, 0xBF) for f in d.prepare()), "One-Shoot Multi")
    d.byte(RADIO, 4)
    d.byte(FLAGS, ALL)
    check(not d.prepare(), "RX sent TX group data")
    return {
        "mixed_shots": shots,
        "independent_ttl": "ADE",
        "repeats": 2,
        "manual": "BCF3",
        "muted": "12",
        "multi": True,
        "standard": True,
        "checksum": True,
    }


def verify_rx(image):
    d = Camera(image)
    d.byte(RADIO, 4)
    checks = 0

    def receive(group, key, value):
        d.call(RX_ENTRY, group, key, value)
        check(not d.result() and not d.local, "Setting caused a trigger")
        check(d.byte(RADIO + 7) == 0, "Unknown-command flag")

    for wire in range(16):
        eligible = 10 <= wire <= 14
        d.byte(RADIO + 2, wire)
        slot = wire - 9 if 10 <= wire <= 13 else 1
        d.byte(SLOT, slot)
        for auto in (False, True):
            for standard_tx in (False, True):
                d.byte(FLAGS, (0 if auto else OEM_ONLY) | (STANDARD if standard_tx else 0))
                d.byte(BRAND, 3)
                d.byte(TTL_VALUE + slot, 0x77)
                d.u.mem_write(RX_STATE, b"\0" * 4)
                receive(0x50, 0xE0, 0x21)
                receive(0x50, 0xE1, 0x25)
                receive(0x50, 0xE5, 0x1F)
                expect = b"\x21\x25\x1f\0" if auto else b"\0" * 4
                check(d.u.mem_read(RX_STATE, 4) == expect, "RX header, telemetry or mask")
                receive((wire + 1) % 16, 0xE5, 0x9C)
                check(
                    d.byte(TTL_VALUE + slot) == 0x77 and d.byte(BRAND) == 3,
                    "Foreign or broadcast TTL",
                )
                receive(wire, 0xB9, 0x5A)
                receive(wire, 0xE5, 0xAA)
                expected = (0xAA, 1) if auto and eligible else (0x5A, 3) if eligible else (0x77, 3)
                check(
                    (d.byte(TTL_VALUE + slot), d.byte(BRAND)) == expected,
                    "RX choice or eligibility",
                )
                receive(wire, 0xB9, 0x40)
                check(
                    (d.byte(TTL_VALUE + slot), d.byte(BRAND)) == ((0x40 if eligible else 0x77), 3),
                    "Previous E5 left 8-unit scale in B9",
                )
                receive(wire, 0xE5, 0x88)
                receive(0x50, 0xC0, 2)
                check(
                    d.byte(BRAND) == 2 and not d.byte(FLAGS + 1), "C0 did not release the override"
                )
                checks += 1
    return {
        "paths": checks,
        "addresses": 16,
        "ttl": "ABCDE",
        "brand_restored": True,
        "broadcast_mask": True,
    }


def verify_flash_cct(image):
    d = Menu(image)
    d.switch(3)
    d.goto(LAMP)
    d.click()
    d.switch(1)
    d.drain()
    d.detail("B")
    d.key(CCT)
    d.drag(142, 28, 61, 28, 4)
    for k in range(18, 101):
        if k != 18:
            d.key(PLUS)
        check(d.label(CCT) == d.label(VALUE) == f"{100 * k} K", "Flash temperature UI")
        check(d.drain() == [command("B", 0xC3, k)] * 2, "Unexpected LED or flash CCT frame")
    d.key(PLUS)
    check(d.label(VALUE) == "10000 K", "Flash temperature ceiling")
    d.drain()
    d.back()
    d.detail("C")
    check(d.label(CCT) == "-- K", "Flash temperature leaked to another group")
    return {"steps": 83, "group": "B", "distinct": True}


def verify_protocols(image):
    return {
        "shoot": verify_shoot(image),
        "pin": verify_contact(image),
        "rx": verify_rx(image),
        "flash_cct": verify_flash_cct(image),
    }
