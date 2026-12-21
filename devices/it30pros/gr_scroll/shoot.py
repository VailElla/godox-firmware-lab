"""Run complete camera packets and the legacy input interrupt in Unicorn.

Only external clock, physical firing primitives and SPI/radio I/O are
replaced. This is a protocol test. It does not characterize output or lag.
"""

import struct

from controls import CCT, PLUS, VALUE, command
from lvgl import GROUPS, STATE, check
from menu import FLAGS, LAMP, PIN, SHOOT, TX, Menu
from speedlite_cm4_native_ttl import SPEEDLITE_NATIVE_TTL_SPECS, expected_eff_b0
from targets import hw
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_PRIMASK,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)

TTL_SPEC = SPEEDLITE_NATIVE_TTL_SPECS[hw.device]
RADIO = hw.role
SLOT = hw.rx_slot
TTL_VALUE = hw.ttl
BRAND = hw.brand
MODE = hw.shoe_mode
SHOE = hw.shoe
SHOT = hw.shot
READY = hw.ready
RX_STATE = 0x2001FF90
ALL, CONTACT, FLASH, LINEAR, OEM_ONLY, LOW, OD = (1, 2, 4, 8, 16, 32, 64)
SPI = hw.spi
RX_ENTRY = hw.receive
CONTACT_IRQ = hw.interrupt
LOCAL_M = hw.local_m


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
            hw.write_byte,
            hw.spi_ready,
            hw.io,
            LOCAL_M,
            hw.trigger,
            hw.pulse,
            hw.digital,
        ):
            if addr is not None:
                self.u.hook_add(UC_HOOK_CODE, self.hardware, begin=addr, end=addr)
        self.drain()

    def hardware(self, u, pc, _size, _ctx):
        if pc == hw.spi_ready:
            u.reg_write(UC_ARM_REG_R0, 1)  # simulated hardware ready
        elif pc not in (hw.write_byte, hw.io):
            self.local.append(pc)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def result(self):
        check(
            self.u.reg_read(UC_ARM_REG_SP) == hw.stack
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
        check(self.byte(SHOE + 0x19) == 0, "Incomplete hot-shoe packet")
        return self.result()

    def prepare(self, hss=0, *, gains=(48, 64, 80, 96), good=True, third=0):
        return self.packet([0xB6, hss, third, *gains, 0], good=good)

    def edge(self):
        self.local.clear()
        self.call(CONTACT_IRQ)
        return self.result(), self.local[:]

    def preflash(self, sample):
        # N addresses three separate slots. C, F, O and L use B1, with
        # O carrying an extra byte. S uses B2 with a broadcast address.
        if hw.device == "it30pron":
            return [frame for j in (1, 2, 3) for frame in self.packet([0xB2, j, sample])]
        if hw.device == "it30pros":
            return self.packet([0xB2, 0x50, sample])
        if hw.device == "it30proo":
            return self.packet([0xB1, sample, 48])
        return self.packet([0xB1, sample if hw.first else 0x50])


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
    if not hw.first:
        # C's own head is linked to A only when Sender Flash is enabled.
        d.byte(0x200005B3, 0)
        check(d.edge() == ([b"\xd5\x09"], []), "C ignored Sender Flash OFF")
        d.byte(0x200005B3, 1)
    # Both contact states of an attached dedicated adapter. The legacy
    # choice is local; it must not overwrite the camera's actual state.
    for signal in (0, 1):
        d.byte(SHOE + 6, signal)
        d.byte(hw.sync_type, 1)
        check(not d.preflash(64) and not d.prepare(1), "Digital flash while Legacy")
        check(d.byte(SHOT) == 0, "A digital packet armed legacy HSS")
        check(d.edge() == ([b"\xd5\x09"], [LOCAL_M]), "More or fewer than one M/trigger dispatch")
        check(d.byte(SHOE + 6) == signal, "Legacy overwrote shoe type")
    guards = (
        (READY, 0),
        (READY, 2),
        (hw.blocking, 1),
        (hw.busy, 1),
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
    d.byte(hw.sync_type, 1)
    check(d.edge() == ([], [hw.digital] if hw.first else []), "Digital contact route failed to resume")
    if not hw.first:
        d.byte(FLAGS, CONTACT | LOW)
        d.select("BCD")
        d.drain()
        check(d.edge() == ([b"\xd5\x09"], []), "B fired the built-in head")
        d.select("A")
        d.drain()
        d.detail("A")
        d.manual()
        d.drag(150, 30, 60, 30, 4)
        d.back()
        d.drain()
        check(d.edge() == ([b"\xd5\x09"], []), "Remote proxy fired the built-in head")
    return {"digital_ignored": True, "edge_cases": len(guards) + 5, "original_route": True}


def verify_sender_flash(image):
    """C uses two local dispatchers. The contact path is covered above.
    Run the dedicated dispatch from its prologue up to the pulse routines.
    """
    d = Camera(image)
    d.byte(FLAGS, LOW)
    manual, mute = 0x0800D8A8, 0x0800DC58
    for addr in (manual, mute, 0x0800D664, 0x0800DA88):
        d.u.hook_add(UC_HOOK_CODE, d.hardware, begin=addr, end=addr)

    def check_route(armed):
        for switch in (0, 1):
            d.byte(0x200005B3, switch)
            d.byte(READY, 1)
            d.byte(SHOT, 0)
            d.local.clear()
            d.call(0x0800DB1C)
            check(not d.result(), "Local dispatch changed the radio queue")
            check(d.local == [manual if armed and switch else mute], "Wrong C local flash route")
            check(d.byte(0x200005B3) == switch, "Sender Flash setting changed")

    check_route(True)
    d.select("BCD")
    d.drain()
    check_route(False)
    d.select("A")
    d.drain()
    d.detail("A")
    d.manual()
    d.drag(150, 30, 60, 30, 4)
    d.back()
    check(command("A", 0xBC, 130) in d.drain(), "A did not receive 1/8192")
    check_route(False)
    d.detail("A")
    d.drag(60, 30, 150, 30, 4)
    d.back()
    d.drain()
    check_route(True)
    return {"dispatches": 8}


def verify_tcm(image):
    """A real B6 and contact edge, then a TTL -> M tap on a remapped group."""
    d = Camera(image)
    # Let native delay loops observe SysTick COUNTFLAG without a real clock.
    d.u.mem_map(0xE000E000, 0x1000)

    def tick(u, access, addr, size, value, data):
        u.mem_write(addr, struct.pack("<I", 0x10001))

    d.u.hook_add(UC_HOOK_MEM_READ, tick, begin=0xE000E010, end=0xE000E010)
    last = hw.default_groups[-1]
    d.select("A" + last)
    d.drain()

    def enable(name):
        d.detail(name)
        if d.mode() == "M":
            d.key(VALUE)
        if d.mode() == "OFF":
            d.key(VALUE)
        check(d.mode() == "TTL", f"Cannot meter {name}")
        d.back()
        d.drain()

    def convert(name, expected, *, on_list=False):
        if on_list:
            slot, y = d.named(name)
            check(d.byte(STATE + 0x60 + slot) == 0, f"Lost TTL row for {name}")
            d.press(160, y, True)
            check(d.byte(STATE + 0x60 + slot) == 1, f"Lost M row for {name}")
        else:
            d.detail(name)
            check(d.mode() == "TTL", f"Lost TTL before conversion of {name}")
            d.manual()
            d.back()
        frames = d.drain()
        want = command(name, 0xBC, expected)
        sent = [p for p in frames if p[:3] == want[:3]]
        check(sent and all(p == want for p in sent), f"TCM {name} expected {expected}, got {frames}")

    for name in "A" + last:
        enable(name)
    d.byte(hw.other_setting, 1)
    d.byte(hw.thirds, 0)
    # Binding a newly selected TTL group must set up its
    # own records, even if a different logical group used this slot before.
    for direct, hs, group in ((True, 0, last), (True, 1, "A"), (False, 1, last), (False, 0, "A")):
        d.byte(FLAGS, LOW | (LINEAR if direct else 0))
        d.preflash(32)
        d.edge()
        values = (160, 144, 128, 120) if not hw.first else (48, 64, 80, 96)
        frames = d.prepare(hs, gains=values)
        wire = command(group, 0, 0)[1]
        b9, = [p[3] for p in frames if p[1:3] == bytes((wire, 0xB9))]
        if direct:
            eff, = [p[3] for p in frames if p[1:3] == bytes((wire, 0xE5))]
            level = ((192 - eff) * 10 + 4) // 8
        else:
            check(not any(p[2] == 0xE5 for p in frames), "Extended frame in standard mode")
            if hw.camera == 1:
                level = ((192 - b9) * 10 + 4) // 8
            elif hw.camera == 2:
                delta = ((b9 + 128) % 256 - 75) if hs else b9 - 59
                level = (1200 - delta * 10 + 6) // 12
            else:
                base = {3: (17, 17), 4: (10, 9), 5: (11, 2), 7: (10, 5)}[hw.camera][hs]
                level = 100 + base - b9
        d.edge()
        d.byte(SHOT, 0)
        convert(group, max(0, min(130, level)), on_list=bool(hs))
        enable(group)

    # Verify cancellation *after* the main edge committed actual data.
    # Switching either context must lose the old A measurement.
    for change in ("protocol", "sync"):
        previous = d.byte(hw.power + hw.first)
        d.byte(FLAGS, LINEAR | LOW)
        d.prepare(gains=(128, 40, 24, 14))
        d.edge()
        d.byte(SHOT, 0)
        check(d.byte(STATE + 53), "No sample before " + change)
        if change == "protocol":
            d.switch(3)
            d.goto(TX)
            d.menu_press()
            d.switch(1)
            d.drain()
            check(d.byte(FLAGS) == LOW, "Protocol toggle missed")
        else:
            d.byte(hw.hss, 1)
        convert("A", previous)
        check(not d.byte(STATE + 53), "Stale meter after " + change)
        enable("A")
    # An unfinished preparation, a corrupt meter packet, and preflash
    # data must not replace the old M value when no main edge followed.
    old = d.byte(hw.power + hw.first)
    d.byte(FLAGS, LINEAR | LOW)
    d.preflash(64)
    d.prepare(gains=(128, 40, 24, 14))
    d.byte(SHOT, 0)
    d.prepare(good=False)
    d.byte(SHOT, 0)
    convert("A", old)
    enable("A")
    for guard, rejected in ((READY, 0), (hw.signal, 1)):
        d.prepare(gains=(128, 40, 24, 14))
        before = d.byte(guard)
        d.byte(guard, rejected)
        d.edge()
        d.byte(guard, before)
        d.byte(SHOT, 0)
        convert("A", old)
        enable("A")
    d.byte(hw.other_setting, 0)
    d.prepare(gains=(128, 40, 24, 14))
    d.edge()
    d.byte(SHOT, 0)
    convert("A", old)
    # Save two different groups, retire A, then convert the last group after it has
    # moved to the first native slot. Exercise the one-third-stop grid.
    enable("A")
    d.byte(hw.other_setting, 1)
    d.byte(hw.thirds, 1)
    frames = d.prepare(gains=values)
    eff, = [p[3] for p in frames if p[1:3] == command(last, 0xE5, 0)[1:3]]
    d.edge()
    d.byte(SHOT, 0)
    d.select(last)
    d.drain()
    level = max(0, min(130, ((192 - eff) * 10 + 4) // 8))
    snapped = (0, 0, 3, 3, 3, 7, 7, 7, 7, 10)[level % 10]
    convert(last, 10 * (level // 10) + snapped)
    return {"converted": 5, "context_changes": 2, "cancelled": True, "disabled": True, "rebound": True}


def verify_shoot(image):
    d = Camera(image)
    off = b"\xa9\x50\xb4\x02"
    d.byte(SHOE + 5, 0)
    d.u.mem_write(hw.power + hw.first, bytes((32, 50, 70, 48)[:hw.slots]))
    check(not d.prepare(good=False), "Invalid camera checksum")
    brand = bytes((0xA9, 0x50, 0xC0, hw.camera))
    prefix = [] if hw.device == "it30pros" else [brand]
    if hw.camera in (1, 2):
        prefix.append(b"\xa9\x50\xb6\x00")
    check(d.prepare() == [*prefix, b"\xa9\x50\xb3\x00", off], "One-Shoot resent M settings")
    d.byte(SHOT, 0)
    d.switch(3)
    d.goto(SHOOT)
    d.click()
    d.switch(1)
    d.drain()
    repeated = []
    for _ in range(2):
        packets = d.prepare()
        for name in hw.default_groups:
            check(
                command(name, 0xB1, 1) in packets
                and command(name, 0xBC, d.byte(hw.power + hw.first + hw.default_groups.index(name))) in packets,
                "Incomplete All-Shoot snapshot",
            )
        check(packets[-1] == off, "Shot before sync")
        repeated.append(packets)
        d.byte(SHOT, 0)
    check(repeated[0] == repeated[1], "All-Shoot reused previous photographer's cached parameters")
    d.select(GROUPS)
    d.drain()
    metered = hw.default_groups
    for name in metered:
        d.detail(name)
        if d.mode() == "M":
            d.key(VALUE)
        d.key(VALUE)
        check(d.mode() == "TTL", "Missing metered group")
        d.back()
    d.byte(FLAGS, ALL | LOW)
    for name in "F3":
        d.detail(name)
        d.manual()
        d.drag(155, 30, 66, 30, 5)
        d.back()
    d.drain()
    mask = sum(1 << GROUPS.index(name) for name in metered)
    check(d.rd(STATE + 0x5C, 2) == mask, "Metered groups lack native slots")
    shots = 0
    for tx in (ALL | LOW, ALL | LOW | LINEAR):
        for rx in (0, OEM_ONLY):
            d.byte(FLAGS, tx | rx)
            for hss in (0, 1):
                for sample in (0, 16, 48, 127, 224, 255):
                    prep = d.preflash(sample)
                    check(not any(f[2] == 0xE5 for f in prep), "Broadcast E5 would be a mask")
                    if hw.device == "it30pron":
                        check(prep == [command(m, 0xB4, 1) for m in metered], "N preflash routing")
                    else:
                        check([f[1] for f in prep if f[2:] == b"\xb1\0"]
                              == [command(m, 0, 0)[1] for m in metered], "Preflash groups")
                    direct = hw.camera not in (1, 2) and (hw.camera != 3 or sample < 128)
                    check(sum(f[2] == 0xE0 for f in prep) == int(direct and bool(tx & LINEAR)),
                          "Wrong preflash header")
                    frames = d.prepare(hss, gains=(48, sample, 80, 96), third=12)
                    check(frames[-1] == off, "Mixed exposure missing sync")
                    check(frames.count(brand) == 1, "Camera brand count")
                    for name in metered:
                        group = command(name, 0, 0)[1]
                        subset = [f[2:] for f in frames if f[1] == group]
                        keys = [f[0] for f in subset]
                        check(
                            keys == ([0xB1, 0xB9] if not tx & LINEAR else [0xB1, 0xB9, 0xE5]),
                            f"Wrong TTL keys: {name} {subset}",
                        )
                        check(subset[0] == b"\xb1\x00", "TTL set to manual")
                        if tx & LINEAR:
                            check(subset[-1][1] == expected_eff_b0(TTL_SPEC.brand, subset[1][1], hss), "Linear TTL rounding")
                    for name in (set(GROUPS) - set(metered)):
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
                        == ([] if not tx & LINEAR else [TTL_SPEC.proto_hi + hss] * hw.slots),
                        "Protocol header count or HSS bit",
                    )
                    check(not d.local, "Preparation fired the local head")
                    d.byte(SHOT, 0)
                    shots += 1
    d.byte(MODE, 2)
    d.u.mem_write(hw.enabled + hw.first, bytes((1, 0, 1, 1)[:hw.slots]))
    d.u.mem_write(hw.timing, b"\x14\x18" if hw.first else b"\x14\x00\x18")
    d.byte(hw.multi, 40)
    d.byte(FLAGS, ALL)
    frames = d.prepare()
    multi = ["a950b102", "a950be14", "a950bf18", "a90abd28", "a90bbdff", "a90cbd28"]
    if not hw.first:
        multi.append("a90dbd28")
    for item in multi:
        check(frames.count(bytes.fromhex(item)) == 1, "Multi group replay: " + item)
    d.byte(SHOT, 0)
    d.byte(FLAGS, 0)
    check(not any(f[2] in (0xB1, 0xBD, 0xBE, 0xBF) for f in d.prepare()), "One-Shoot Multi")
    d.byte(RADIO, 4)
    d.byte(FLAGS, ALL)
    check(not d.prepare(), "RX sent TX group data")
    return {
        "mixed_shots": shots,
        "independent_ttl": metered,
        "repeats": 2,
        "manual": "BCF3" if hw.first else "CF3",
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
        slot = wire - 10 + hw.first if 10 <= wire <= 13 else hw.first
        d.byte(SLOT, slot)
        for auto in (False, True):
            for standard_tx in (False, True):
                d.byte(FLAGS, (0 if auto else OEM_ONLY) | (0 if standard_tx else LINEAR))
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
    report = {
        "shoot": verify_shoot(image),
        "tcm": verify_tcm(image),
        "pin": verify_contact(image),
        "rx": verify_rx(image),
        "flash_cct": verify_flash_cct(image),
    }
    if not hw.first:
        report["sender_flash"] = verify_sender_flash(image)
    return report
