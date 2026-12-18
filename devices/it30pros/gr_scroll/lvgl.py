"""Exercise the iT30Pro S Gr selector in the firmware's actual LVGL runtime.

Touch input, encoder GPIO and external RF operations are simulated. All
widget, event, allocator and input dispatch code runs from the image.
"""

from __future__ import annotations

import struct

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_SP,
)

BASE, STOP = 0x0800C000, 0x080FF000
STATE = 0x2001FEA0
ENTRY, MASK, DRAFT, POPUP = (STATE + i for i in (4, 8, 12, 0x50))
RADIO_GROUPS = "ABCDEF0123456789"
GROUPS = "ABCDEF123"
GROUP_MASK = sum(1 << RADIO_GROUPS.index(c) for c in GROUPS)
CANCEL, PALETTE, APPLY = 9, 10, 11
TX_SCREEN, TX_UI = 0x200006C0, 0x20001364
FOCUS, DIAL = 0x20000A64, 0x200005A1
SEARCH = 0x0803AA5C
POINT = 0x2001F500  # beyond MSP, below the Gr extension


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)


class Display:
    def __init__(self, image, record=None):
        if len(image) not in (688128, 688182) or image[:8] != bytes.fromhex("78f4012079c20008"):
            raise ValueError("Expected iT30Pro S V1.07-derived payload or G3 container")
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(0x08000000, 0x100000)
        u.mem_map(0x20000000, 0x20000)
        u.mem_map(0x10000000, 0x10000)
        u.mem_map(0x40020000, 0x1000)  # encoder GPIO only
        u.mem_write(BASE, bytes(image[:688128]))
        for addr in (0x080231DC, 0x08028048):  # radio FIFO and physical delay
            u.hook_add(UC_HOOK_CODE, self.skip_io, begin=addr, end=addr)
        self.top_hit = self.bl(0x08030438)
        check(self.top_hit == self.bl(0x08030464), "Initial and repeated hit tests differ")
        # Respect the actual reset vector's application handoff and scatter loading.
        self.call(self.rd(0x0800C2A4), end=0x0800C25A)
        for addr in (0x0803AADC, 0x080410AC, 0x08041100):
            self.call(addr)  # LVGL, screen driver, input devices
        u.mem_write(0x20000075, b"\0")
        u.mem_write(0x20000086, b"\0")
        u.mem_write(0x20000095, b"\1")
        u.mem_write(0x200003D8, b"\3")  # radio TX
        u.mem_write(0x20000580, b"\1" * 5)  # non-MULTI manual
        u.mem_write(0x200003D9, b"\x14")  # illustrative channel 21
        u.mem_write(0x20000F2C, b"\x03")  # mirror radio role for the status bar
        if record is not None:
            u.mem_map(0x40023000, 0x1000)
            u.mem_write(0x0800B800, b"\xff" * 2048)
            u.mem_write(0x0800B800, record)
            self.call(0x08019048)
            u.mem_write(0x20000095, b"\x01")  # logo already dismissed
            u.mem_write(0x20000F2C, b"\x03")
        self.call(0x08047364)  # theme, TX screen, cards, native pull-down drawer
        self.screen = self.rd(TX_SCREEN)
        self.top = self.call(0x08033E1A, 0)
        self.system = self.call(0x08033E08, 0)
        check(self.screen and self.screen == self.call(0x08033E40, 0), "TX screen is not active")
        self.layout()
        drv = self.rd(self.rd(0x20000A58))
        self.timer = self.rd(drv + 0x14)
        self.long_ms = self.rd(drv + 0x1C, 2)
        read = self.rd(drv + 4) & ~1
        check(read == 0x0804FD40, "Unexpected touch driver")
        u.hook_add(UC_HOOK_CODE, self.touch_driver, begin=read, end=read)
        self.taps = self.checks = self.swipes = self.samples = 0
        self.update()
        self.min_free, self.min_largest = self.heap()

    @staticmethod
    def skip_io(cpu, _addr, _size, _data):
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def rd(self, addr, size=4):
        return int.from_bytes(self.u.mem_read(addr, size), "little")

    def bl(self, addr):
        hi, lo = struct.unpack("<HH", self.u.mem_read(addr, 4))
        check(hi & 0xF800 == 0xF000 and lo & 0xD000 == 0xD000, f"Expected BL at {addr:#x}")
        s = (hi >> 10) & 1
        i1 = 1 ^ s ^ ((lo >> 13) & 1)
        i2 = 1 ^ s ^ ((lo >> 11) & 1)
        return (
            addr
            + 4
            - (s << 24)
            + (i1 << 23)
            + (i2 << 22)
            + ((hi & 1023) << 12)
            + ((lo & 2047) << 1)
        )

    def call(self, addr, *args, end=STOP):
        u = self.u
        u.reg_write(UC_ARM_REG_SP, 0x2001F478)
        u.reg_write(UC_ARM_REG_LR, STOP | 1)
        for i, value in enumerate(args):
            u.reg_write(UC_ARM_REG_R0 + i, value)
        u.emu_start(addr | 1, end, count=60_000_000)
        pc = u.reg_read(UC_ARM_REG_PC)
        check(pc == end, f"Firmware function {addr:#x} stopped at {pc:#x}")
        return u.reg_read(UC_ARM_REG_R0)

    def layout(self):
        for elem in (self.screen, self.top, self.system):
            self.call(0x08040DE8, elem)

    def heap(self):
        # Walk TLSF's physical blocks. LVGL's requested-byte count omits reallocs.
        p = 0x1000053C
        free = []
        while p < 0x1000FFFC:
            raw = self.rd(p)
            size = raw & ~3
            check(size >= 12, f"Invalid TLSF block at {p:#x}")
            if raw & 1:
                free.append(size)
            p += size + 4
        check(p == 0x1000FFFC and self.rd(p) & ~3 == 0, "TLSF end marker corrupted")
        return sum(free), max(free, default=0)

    def rect(self, obj):
        return struct.unpack("<hhhh", self.u.mem_read(obj + 0x14, 8))

    def text(self, obj):
        check(self.rd(obj) == 0x0809B3C0, f"Not an LVGL label {obj:#x}")
        return bytes(self.u.mem_read(self.rd(obj + 0x24), 48)).split(b"\0")[0].decode()

    def buttons(self):
        root = self.rd(POPUP)
        check(root and self.call(0x0803F244, root), "Selector not mounted")
        check(self.call(0x0803D9B2, root) == 13, "Expected 12 selector items and a focus outline")
        return [self.call(0x0803D98C, root, i) for i in range(12)]

    def hit(self, x, y):
        self.checks += 1
        self.u.mem_write(POINT, struct.pack("<hh", x, y))
        # Same display order as 0x08030420. The top layer normally catches y < 24.
        return (
            self.call(SEARCH, self.system, POINT)
            or self.call(self.top_hit, self.top, POINT)
            or self.call(SEARCH, self.call(0x08033E40, 0), POINT)
        )

    def center(self, obj):
        x0, y0, x1, y1 = self.rect(obj)
        check(0 <= x0 <= x1 < 320 and 0 <= y0 <= y1 < 172, f"Off-screen at {self.rect(obj)}")
        x, y = (x0 + x1) // 2, (y0 + y1) // 2
        got = self.hit(x, y)
        check(got == obj, f"Hit ({x},{y}) gave {got:#x}, expected {obj:#x} {self.text(obj)!r}")
        return x, y

    def touch_driver(self, cpu, _addr, _size, _data):
        cpu.mem_write(cpu.reg_read(UC_ARM_REG_R1), self.sample)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def tap(self, obj, *, long=False):
        x, y = self.center(obj)
        sequence = [(20, 1)]
        if long:
            sequence.append((self.long_ms + 20, 1))
        sequence.append((40, 0))
        for dt, pressed in sequence:
            self.sample = struct.pack("<hh10xBB", x, y, pressed, 0)
            self.call(0x08044180, dt)
            self.call(0x0803A38C, self.timer)  # real LVGL read, press, focus and release
        self.update()
        self.taps += 1

    def check_encoder(self):
        # Spinning the physical knob can navigate the popup only.
        snap = self.live(), self.rd(MASK, 2), self.rd(DRAFT, 2)
        for handler, delta in ((0x08014E60, 1), (0x0800E274, -1)):
            self.call(handler)
            self.dial(delta)
            check(
                self.rd(DIAL, 1) == 0xFF and self.call(0x803936C, self.rd(FOCUS)) in self.buttons(),
                "Encoder escaped the picker",
            )
            check(
                snap == (self.live(), self.rd(MASK, 2), self.rd(DRAFT, 2)),
                "Dial changed a lamp under picker",
            )

    def check_routing(self):
        # A native dialog and non-TX screens must still own their own input.
        self.u.mem_write(POINT, struct.pack("<hh", 42, 12))
        drawer = self.call(SEARCH, self.top, POINT)
        check(drawer and self.hit(42, 12) == drawer, "Native drawer is blocked")
        other = self.call(0x0803CFAC, 0)
        self.call(0x08033EB8, other)
        check(self.hit(241, 12) == drawer, "Selector intercepted an inactive screen")
        self.call(0x08033EB8, self.screen)
        self.call(0x0803CFC4, other)
        modal = self.call(0x0803CFAC, self.top)
        self.call(0x0804086C, modal, 320, 172)
        self.call(0x0803C69A, modal, 1, 0, 0)
        self.layout()
        check(self.hit(241, 12) == modal, "Selector intercepted a native modal")
        self.call(0x0803CFC4, modal)
        self.layout()

    def open(self):
        self.scroll_bottom()
        self.tap(self.rd(ENTRY))
        buttons = self.buttons()
        labels = [self.text(obj) for obj in buttons]
        check(labels[: len(GROUPS)] == list(GROUPS), f"Unexpected group selector {labels}")
        for obj in buttons:
            self.center(obj)
        free, largest = self.heap()
        self.min_free = min(self.min_free, free)
        self.min_largest = min(self.min_largest, largest)
        check(self.rd(DIAL, 1) == 0xFF, "Underlying dial was not suspended")
        check(self.call(0x0803936C, self.rd(FOCUS)) in buttons, "Focus not in picker")
        return buttons

    def close(self, buttons, *, save):
        self.tap(buttons[APPLY if save else CANCEL])
        check(not self.rd(POPUP), "Popup pointer still live after close")
        check(self.rd(DIAL, 1) == 0, "Dial not restored")
        check(self.call(0x0803936C, self.rd(FOCUS)), "TX focus was not restored")

    def select(self, names):
        buttons = self.open()
        target = sum(1 << RADIO_GROUPS.index(c) for c in names)
        for i, c in enumerate(GROUPS):
            if (self.rd(DRAFT, 2) ^ target) & (1 << RADIO_GROUPS.index(c)):
                self.tap(buttons[i])
        self.close(buttons, save=True)
        check(self.rd(MASK, 2) == target, f"Choice {names!r} not committed")

    def settle(self):
        # Complete focus and scroll animations without running unrelated MCU timers.
        timer = self.rd(0x20000B1C)
        check(self.rd(timer + 8) == 0x08026119, "Unexpected LVGL animation timer")
        for dt in (40, 180, 400):
            self.call(0x08044180, dt)
            self.call(0x08026118, timer)
        self.layout()

    def save_png(self, path=None):
        """Run the native LVGL refresh timer and export its RGB565 LCD buffer."""
        from PIL import Image

        disp = self.call(0x08033DB0)
        self.u.mem_write(0x200000A2, b"\1")  # signal flush ready
        self.u.mem_write(0x20000A3D, b"\0")  # disable physical LCD transfer
        self.call(0x08023F5C, self.rd(disp + 4))
        rect = struct.unpack("<4h", self.u.mem_read(0x20000A48, 8))
        check(rect == (0, 0, 319, 171), f"Incomplete LCD frame: {rect}")
        data = self.u.mem_read(self.rd(0x20000A40), 320 * 172 * 2)
        frame = Image.new("RGB", (320, 172))
        frame.putdata(
            [
                ((p >> 11) * 255 // 31, ((p >> 5) & 63) * 255 // 63, (p & 31) * 255 // 31)
                for (p,) in struct.iter_unpack("<H", data)
            ]
        )
        if path:
            frame.save(path)
        return frame

    def cards(self):
        return [self.text(self.rd(TX_UI + 0x34 + i * 4)) for i in range(1, 4)]

    def update(self):
        self.call(0x08044AF0)  # full native UI service, including differential refresh
        self.layout()

    def scroll(self, y):
        # A programmatic scroll stop creates two native 80 ms transitions.
        # Advance the actual LVGL animation timer at display cadence.
        self.call(0x08044180, 25)
        self.call(0x08026118, self.rd(0x20000B1C))
        self.call(0x080405D0, self.rd(TX_UI), y, 0)
        self.update()

    def scroll_bottom(self):
        self.scroll(self.rd(MASK, 2).bit_count() * 71)

    def offset(self):
        return self.call(0x0803DF28, self.rd(TX_UI)) & 0xFFFF

    def input(self, x, y, pressed, ms=25, update=True):
        self.sample = struct.pack("<hh10xBB", x, y, int(pressed), 0)
        self.call(0x08044180, ms)
        self.call(0x0803A38C, self.timer)
        self.call(0x08026118, self.rd(0x20000B1C))
        if update:
            self.update()
        self.samples += 1

    def drag(self, x0, y0, x1, y1, steps=6, rest=0, observe=None):
        for i in range(steps + 1):
            self.input(round(x0 + (x1 - x0) * i / steps), round(y0 + (y1 - y0) * i / steps), 1)
            if observe:
                observe(self)
        for _ in range(rest):
            self.input(x1, y1, 1)
        self.input(x1, y1, 0)
        for i in range(16):
            self.input(x1, y1, 0, 22)
            if observe:
                observe(self)
        self.snap()
        self.swipes += 1

    def snap(self):
        self.settle()
        # Firmware timer 0x0801a6d4 is one-shot; run only when actually scheduled.
        if self.rd(0x200007E5, 1):
            one_shot = self.rd(0x20000858)
            check(
                self.rd(one_shot + 8) == 0x0801A6D5 and self.rd(one_shot + 16) == 1,
                "Expected OEM scroll snap timer",
            )
            self.call(0x0801A6D4, one_shot)
            self.call(
                0x080441D4, one_shot
            )  # lv_timer_del, as lv_timer_handler does after one execution
            self.settle()
        self.update()

    def press(self, x, y, long=False, repeat=False):
        self.input(x, y, 1)
        if long:
            self.input(x, y, 1, self.long_ms + 20)
            self.input(x, y, 1, 460)
            if repeat:
                self.input(x, y, 1, 500)
        self.input(x, y, 0, 35)
        self.taps += 1

    def show(self, rank):
        n = self.rd(MASK, 2).bit_count()
        self.scroll(min(n, rank) * 71)
        slot = rank - self.rd(STATE, 1)
        row = self.rd(TX_UI + 4 + slot * 4)
        y = self.rect(row)[1] + 34
        check(0 <= slot <= 3 and 30 <= y < 172, f"Missing row {rank}, {slot=} {y=}")
        return slot, y

    def live(self):
        return (
            self.rd(STATE + 0x5C, 2),
            bytes(self.u.mem_read(0x20000581, 4)),
            bytes(self.u.mem_read(0x2000058C, 4)),
            bytes(self.u.mem_read(0x200005AC, 4)),
            bytes(self.u.mem_read(0x200005C2, 4)),
            self.rd(0x200004BE, 1),
            bytes(self.u.mem_read(STATE + 0x10, 64)),
            self.rd(STATE + 0x58, 1),
        )

    def dial(self, delta=0, down=False, ms=30):
        drv = self.rd(self.rd(0x20000A5C))
        self.u.mem_write(0x20000068, struct.pack("<i", delta))
        self.u.mem_write(0x40020810, struct.pack("<I", 0 if down else 0x4000))
        self.call(0x08044180, ms)
        self.call(0x0803A38C, self.rd(drv + 0x14))
        self.update()

    def turn(self, delta):
        self.dial(delta)
        self.snap()

    def click(self, hold=False):
        self.dial(0, True)
        if hold:
            self.dial(0, True, self.long_ms + 20)
            self.dial(0, True, 490)
        self.dial(0, False)
        self.snap()

    def rows(self):
        """Check every visible pixel row against the intended continuous list."""
        y = 30 - self.rect(self.rd(TX_UI + 4))[1]
        selected = "".join(c for i, c in enumerate(RADIO_GROUPS) if self.rd(MASK, 2) & (1 << i))
        names = "M" + selected
        found = {}
        for j in range(4):
            row = self.rd(TX_UI + 4 + j * 4)
            hidden = bool(self.call(0x803EA90, row, 1))
            if hidden:
                continue
            label = self.text(self.rd(TX_UI + 0x34 + 4 * j))
            pos = self.rect(row)
            r = (pos[1] + y - 30) // 71
            check(
                0 <= r < len(names) and names[r] == label,
                f"wrong row at {r=}, {pos=}, {label=}, {names=}",
            )
            check(pos == (0, 30 + 71 * r - y, 319, 98 + 71 * r - y), f"Card moved {pos}")
            check(r not in found, "Duplicate card")
            if j:
                i = RADIO_GROUPS.index(label)
                for src, dest in ((0x10, 0x60), (0x20, 0x65), (0x40, 0x6A)):
                    check(
                        self.rd(STATE + src + i, 1) == self.rd(STATE + dest + j, 1),
                        f"Wrong {label} data in view",
                    )
            if pos[1] <= 171 and pos[3] >= 30:
                found[r] = label
        want = {
            r: c for r, c in enumerate(names) if 30 + r * 71 - y <= 171 and 98 + r * 71 - y >= 30
        }
        check(found == want, f"Scroll gap at offset {y} in {names}: {found} != {want}")
        foot = self.rect(self.rd(ENTRY))
        check(
            foot == (0, 30 + 71 * len(names) - y, 157, 30 + 71 * len(names) - y + 70),
            f"Footer moved {foot}",
        )
        return "".join(found.values())


def verify_dial(image):
    d = Display(image)
    d.dial()

    def focus():
        return d.call(0x803936C, d.rd(FOCUS))

    # An idle TX screen may consume the first detent to show focus.
    for _ in range(6):
        d.turn(1)
        if focus() == d.rd(ENTRY):
            break
    check(focus() == d.rd(ENTRY), "SET cannot reach footer from boot")
    d.click()
    b = d.buttons()
    check(focus() == b[0], "Initial picker focus")
    for k in range(1, 6):
        d.turn(1)
        check(focus() == b[k], f"Dial skipped group {GROUPS[k]}")
        if k >= 3:
            d.click()
    check(d.rd(DRAFT, 2) == 63 and d.rd(MASK, 2) == 7, "SET did not edit the draft")
    for _ in range(6):
        d.turn(-1)
    check(focus() == b[APPLY], "Reverse from A did not reach OK")
    d.click()
    check(not d.rd(POPUP) and d.rd(MASK, 2) == 63, "Encoder commit failed")
    d.scroll(0)
    d.call(0x803924C, d.rd(TX_UI + 4))
    d.snap()

    def name():
        if focus() == d.rd(ENTRY):
            return "*"
        for j in range(4):
            if focus() == d.rd(TX_UI + 4 + j * 4):
                return d.text(d.rd(TX_UI + 0x34 + j * 4))
        raise AssertionError("No active dial row")

    forward = name()
    for c in "ABCDEF*":
        d.turn(1)
        forward += name()
        check(name() == c, f"Down skipped {c}, {forward=}")
        if c == "D":
            d.click(True)
            d.click(True)
            check(d.rd(STATE + 0x13, 1) == 1, "SET long-press did not enable D in M")
            d.click()
            check(d.rd(DIAL, 1) == 17, "SET did not enable edit")
            for handler, want in ((0x08014E60, 69), (0x08014E60, 68), (0x0800E274, 69)):
                d.call(handler)
                d.update()
                check(d.rd(STATE + 0x23, 1) == want, "Edited wrong dial value")
                check(d.rd(0x2000058E, 1) == 0, "Dial also edited B")
            d.click()
            check(d.rd(DIAL, 1) == 0, "SET did not finish edit")
    back = name()
    for c in "FEDCBAM":
        d.turn(-1)
        back += name()
        check(name() == c, f"Up skipped {c}, {back=}")
    d.turn(-1)
    check(name() == "M", "List wrapped unexpectedly")
    return dict(
        down=forward, up=back, selector=True, power_both_directions=True, mask=d.rd(MASK, 2)
    )


def verify_ui(image):
    d = Display(image)
    initial = d.heap()[0]
    check(d.cards() == list("ABC") and d.rows() == "MA", "Boot group list")
    d.check_routing()
    drawer = d.hit(236, 12)
    for x in [12, 80, 204, 245, 280, 311]:
        check(d.hit(x, 12) == drawer, "Top edge unexpectedly captured")
    d.drag(161, 140, 161, 45)
    check(d.rows() == "C" and d.offset() == 213, "Natural scroll to footer failed")
    entry = d.rd(ENTRY)
    box = d.rect(entry)
    preset = d.hit(224, 135)
    check(d.rect(preset) == (162, 101, 319, 171), "Preset button position")
    for x in (4, 19, 100, 132, 154, 166, 178, 242, 301, 315):
        for y in (104, 116, 135, 146, 167):
            check(
                d.hit(x, y) == (entry if x < 158 else preset), f"Unreachable footer pixel {x},{y}"
            )
    d.drag(150, 145, 150, 42)
    check(not d.rd(POPUP), "Dragging footer opened it")
    after = []
    for i in range(6):
        b = d.open()
        if i == 0:
            d.check_encoder()
            for j, obj in enumerate(b):
                x0, y0, x1, y1 = d.rect(obj)
                for x in (x0 + 6, (x0 + x1) // 2, x1 - 6):
                    for y in (y0 + 5, (y0 + y1) // 2, y1 - 5):
                        check(d.hit(x, y) == obj, f"Unreachable picker key {j} at {x},{y}")
        d.tap(b[3 + i])
        check(
            d.rd(DRAFT, 2) == 7 | (1 << RADIO_GROUPS.index(GROUPS[3 + i]))
            and d.text(b[PALETTE]) == "4/9",
            "Draft count",
        )
        d.close(b, save=False)
        d.snap()
        check(d.rd(MASK, 2) == 7 and d.rows() == "C" and d.offset() == 213, "Cancel drift")
        after.append(d.heap()[0])
    check(max(after[1:]) - min(after[1:]) <= 80, f"Popup leak {after}")
    b = d.open()
    for i in (3, 4, 5):
        d.tap(b[i])
    check(d.text(b[PALETTE]) == "6/9" and d.rd(DRAFT, 2) == 63, "A to F selection")
    d.tap(b[3])
    check(d.text(b[PALETTE]) == "5/9" and d.rd(DRAFT, 2) == 55, "Removing D from draft")
    d.tap(b[3])
    d.close(b, save=True)
    d.snap()
    check(d.rows() == "EF" and d.rd(MASK, 2) == 63, "Expected newest two rows")
    d.scroll(0)
    original = d.live()
    pairs = [d.rows()]
    for x in (160, 23, 294, 70, 182, 120):
        d.drag(x, 143, x, 43, 8, 6, Display.rows)
        pairs.append(d.rows())
        check(original == d.live(), "Vertical swipe changed radio data")
    check(pairs == ["MA", "AB", "BC", "CD", "DE", "EF", "F"], f"Wrong continuous list: {pairs}")
    for x in (166, 24, 294, 70):
        d.drag(x, 48, x, 152, 5, 0, Display.rows)
        check(original == d.live(), "Reverse flick changed radio data")
    check(d.offset() == 0 and d.rows() == "MA", "Flick did not reach top")
    layouts = ["ADF", "AF", "DEF", "AD3", "", "F", "DF", GROUPS, "ABC"]
    sampled = 0
    for names in layouts:
        d.select(names)
        d.snap()
        d.scroll(0)
        offsets = {0, 71 * len(names)}
        for rank in range(len(names)):
            offsets.update(71 * rank + dy for dy in (0, 1, 15, 35, 58, 69, 70))
        stable = d.live()
        for y in sorted(offsets):
            d.scroll(y)
            d.rows()
            sampled += 1
            check(d.offset() == y and d.live() == stable, "Swiping changed output")
        check(
            d.rect(entry) == box and d.hit(154, 130) == entry and d.hit(164, 130) == preset,
            "Lost footer in " + names,
        )
        if names == GROUPS:
            d.drag(160, 48, 160, 150, 3, 0, Display.rows)
            check(
                d.offset() < len(names) * 71 and d.live() == stable, "9-group reverse flick failed"
            )
    d.scroll(0)
    d.snap()
    final = d.heap()[0]
    check(final >= initial - 560, f"Retained heap after operations: {initial - final}")
    return dict(
        footer=list(box),
        preset=list(d.rect(preset)),
        hit_checks=d.checks,
        taps=d.taps,
        swipes=d.swipes,
        input_samples=d.samples,
        offsets=sampled,
        paired_rows=pairs,
        layouts=layouts,
        initial_free=initial,
        min_picker_free=d.min_free,
        min_largest=d.min_largest,
        after_cancel=after,
        final_free=final,
        encoder=verify_dial(image),
    )
