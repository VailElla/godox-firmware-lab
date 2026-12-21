"""V100 LCD, touch and encoder emulation for the opt-in TX Gr controls.

Run the firmware's own scatter loader, LVGL and TX task, with no USB or
physical flash. Board I/O is replaced at the LCD, touch, delay and radio
boundaries. The input image is supplied by verify.py, never by a device.
"""

import struct

from targets import hw

from PIL import Image
from unicorn import (
    UC_ARCH_ARM,
    UC_HOOK_CODE,
    UC_HOOK_MEM_INVALID,
    UC_MODE_MCLASS,
    UC_MODE_THUMB,
    Uc,
)
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_SP,
)

BASE = 0x08008000
S = 0x1000FD18
STOP = 0x081FF000


class Board:
    def __init__(self, img, *, start_ui=True, role=3, mode=1, language=1, record=None):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        for p, n in [
            (0x08000000, 0x200000),
            (0x20000000, 0xC0000),
            (0x10000000, 0x10000),
            (0x1FFF7000, 0x1000),
            (0x40020000, 0x4000),
            (0x40000000, 0x18000),
            (0xE000E000, 0x2000),  # NVIC configuration read by the RX task
        ]:
            u.mem_map(p, n)
        u.mem_write(BASE, img)
        u.mem_write(0x8000000, b"\xff" * 0x8000)
        u.mem_write(0x81FF800, b"\xff" * 2048)
        self.sp = self.rd(BASE)
        self.frames = []
        self.rf = []
        u.hook_add(UC_HOOK_MEM_INVALID, self.bad)
        for a in [hw.lcd, hw.sample, hw.fifo, hw.delay]:
            u.hook_add(UC_HOOK_CODE, self.stub, begin=a, end=a)
        self.call(0x80081AC, end=0x800827E)
        if not start_ui:
            return
        if record is not None:
            self.wr(0x081FF800 + 24 * 80, record)
            self.call(hw.load_record)
        # Start the native display, input devices, and demo TX Gr screen.
        for x in [hw.lv_init, hw.driver_init, hw.input_init]:
            self.call(x)
        for p, n in {
            0x20000042: 0,
            0x20000050: 1,
            hw.role: role,
            hw.channel: 10,
            hw.blocked: 0,
            hw.configured: 1,
            0x20000035: 0,
            0x20000036: 0,
            0x20000049: 0,
            hw.language: language,
            0x2000005A: 1,
        }.items():
            self.wr(p, n)
        self.wr(hw.local_mode, bytes([mode]) + b"\1" * 6)
        self.wr(hw.power_first, bytes([30, 40, 50, 60, 70, 80][1 - hw.first_row:]))
        self.wr(hw.flag_first, b"\1" * 5)
        self.call(hw.scene_init)
        self.screen = self.call(hw.get_screen, 0)
        self.top = self.call(hw.get_top, 0)
        self.system = self.call(hw.get_system, 0)
        self.layout()
        self.disp = self.call(hw.display)
        self.timer = self.rd(self.rd(self.rd(hw.touch)) + 0x14)
        self.long = self.rd(self.rd(self.rd(hw.touch)) + 0x1C, 2)
        self.refresh = self.rd(self.disp + 4)
        self.redraw = self.rd(self.refresh + 8) & ~1
        self.anim = list(self.search(hw.anim | 1))
        assert len(self.anim) == 1
        self.poll()

    def wr(self, addr, value, n=1):
        self.u.mem_write(
            addr, bytes(value) if not isinstance(value, int) else value.to_bytes(n, "little")
        )

    def rd(self, a, n=4):
        return int.from_bytes(self.u.mem_read(a, n), "little")

    def search(self, val):
        for lo, n in ((0x10000000, 0x10000), (0x20000000, 0x1CD0)):
            data = self.u.mem_read(lo, n)
            needle = val.to_bytes(4, "little")
            for j in range(0, len(data), 4):
                if data[j : j + 4] == needle:
                    yield lo + j

    def bad(self, u, access, a, n, v, data):
        print("BAD", access, hex(a), n, hex(v), self.regs())
        return False

    def regs(self):
        return f"PC={self.u.reg_read(UC_ARM_REG_PC):#x} LR={self.u.reg_read(UC_ARM_REG_LR):#x} SP={self.u.reg_read(UC_ARM_REG_SP):#x}"

    def stub(self, u, addr, n, data):
        # LCD flush, touch sample, CC2500 FIFO and board delay.
        if addr == hw.lcd:
            rect = struct.unpack("<hhhh", u.mem_read(u.reg_read(UC_ARM_REG_R1), 8))
            self.frames.append((rect, u.reg_read(UC_ARM_REG_R2)))
            ptr = self.rd(u.reg_read(UC_ARM_REG_R0) + 12)
            self.wr(ptr + 16, 0, 2)
        elif addr == hw.sample:
            self.wr(u.reg_read(UC_ARM_REG_R1), self.sample)
        elif addr == hw.fifo:
            self.rf.append(bytes(u.mem_read(hw.buffer, 4)).hex())
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def call(self, a, *args, end=STOP, count=30000000):
        u = self.u
        u.reg_write(UC_ARM_REG_SP, self.sp)
        u.reg_write(UC_ARM_REG_LR, STOP | 1)
        for k, v in enumerate(args):
            u.reg_write(UC_ARM_REG_R0 + k, v & 0xFFFFFFFF)
        try:
            u.emu_start(a | 1, end, count=count)
            assert u.reg_read(UC_ARM_REG_PC) == end, hex(a)
        except Exception:
            print("in", hex(a), "failed", self.regs())
            raise
        return u.reg_read(UC_ARM_REG_R0)

    def layout(self):
        for s in (self.screen, self.top, self.system):
            self.call(hw.layout, s)

    def rect(self, o):
        return struct.unpack("<4h", self.u.mem_read(o + 20, 8))

    def child(self, o, i):
        return self.call(hw.child, o, i)

    def children(self, o):
        return [self.child(o, i) for i in range(self.call(hw.count, o))]

    def render(self, name=None):
        self.frames.clear()
        self.layout()
        self.call(hw.invalidate, self.screen)
        self.call(self.redraw, self.refresh)
        rect, p = self.frames[-1]
        assert rect == (0, 0, 479, 359), rect
        frame = Image.new("RGB", (480, 360))
        frame.putdata(
            [
                ((v >> 11) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31)
                for (v,) in struct.iter_unpack("<H", self.u.mem_read(p, 480 * 360 * 2))
            ]
        )
        if name:
            frame.save(name)
        return frame

    def poll(self):
        self.call(hw.poll)
        self.layout()

    def settle(self, cycles=10, dt=100):
        """Run the native timer handler through a screen transition."""
        self.sample = struct.pack("<hh10xBB", 240, 175, 0, 0)
        self.wr(0x40020010, 0x2000, 4)
        for _ in range(cycles):
            self.call(hw.tick, dt)
            self.call(hw.timer)
            self.screen = self.call(hw.get_screen, 0)
            self.poll()

    def input(self, x, y, down, dt=25, poll=True):
        self.sample = struct.pack("<hh10xBB", x, y, down, 0)
        self.call(hw.tick, dt)
        self.call(hw.task, self.timer)
        self.call(hw.anim, self.anim[0] - 8)
        if poll:
            self.poll()

    def tap(self, x, y, hold=0, poll=True):
        self.input(x, y, 1, poll=poll)
        if hold:
            self.input(x, y, 1, hold, poll=poll)
        self.input(x, y, 0, 40, poll=poll)

    def scroll(self, y):
        self.call(hw.scroll, self.rd(hw.list_view), y, 0)
        self.layout()

    def wheel(self, delta=0, down=False):
        self.wr(0x20000028, delta & 0xFFFFFFFF, 4)
        self.wr(0x40020010, 0 if down else 0x2000, 4)
        self.call(hw.tick, 30)
        self.call(hw.task, self.rd(self.rd(self.rd(hw.encoding)) + 0x14))
        self.poll()

    def drag(self, x, y, x2, y2, n=8, dt=27):
        self.input(x, y, 1, dt)
        for j in range(1, n + 1):
            self.input(x + (x2 - x) * j // n, y + (y2 - y) * j // n, 1, dt)
        self.input(x2, y2, 0, dt)

    def sync(self, cycles=1):
        self.rf.clear()
        for j in range(cycles):
            self.call(hw.tick, 25)
            self.call(hw.sync)
        return list(self.rf)

    def bottom(self):
        self.scroll(1600)
        self.y = self.rect(self.rd(S + 12))[1] + 40
        assert 42 <= self.y < 296, (self.y, self.rect(self.rd(S + 12)))

    def options(self):
        self.bottom()
        self.tap(404, self.y)
        assert self.rd(S + 7, 1) == 3

    def enable_low(self):
        self.options()
        self.tap(72, 92)
        self.tap(407, 261)
        self.scroll(0)
        assert self.rd(S + 154, 1) & 1

    def pick(self):
        self.bottom()
        self.tap(245, self.y)
        assert self.rd(S + 7, 1) == 1

    def row(self, i):
        return self.child(self.rd(hw.list_view), i + hw.first_row)

    def open(self, i):
        row = self.row(i)
        self.scroll(0)
        self.scroll(max(0, self.rect(row)[1] - 128))
        self.tap(245, self.rect(row)[1] + 40)
        assert self.rd(S + 7, 1) == 2 and self.rd(S + 24, 1) == i
