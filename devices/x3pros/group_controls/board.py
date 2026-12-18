"""Offline X3 Pro S V1.11 TouchGFX view, presenter, model, dial and LCD."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from PIL import Image
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "keypatch"))
from verify_x3pro_led_prog import UC_SENTINEL, make_uc

GROUPS = 0x20001644
FOCUS = 0x20000FAE
PAGE = 0x20000087
MASTER = 0x200010D8
DIAL = 0x20000FB8
LCD = (0, 0, 480, 640)
RGB_SIZE = 480 * 640 * 2


class Board:
    """Run the device's GUI code, with a deterministic panel and no USB or RF."""

    VIEW = 0x20020000
    PRESENTER = 0x20038000
    MODEL = 0x20038800
    EVENT = 0x20039000
    STACK = 0x2026E000
    APP = 0x2001931C
    HAL = 0x20002A28
    FB = 0x2003A1C8

    def __init__(self, image, *, focus=2, extra=False, master=True, english=False, power=130):
        self.cpu = cpu = make_uc(image)
        cpu.mem_map(0x20020000, 0x160000)
        cpu.mem_map(0x20190000, 0xE0000)
        cpu.mem_map(0x40016000, 0x1000)  # panel controller
        cpu.mem_map(0x4002B000, 0x1000)  # DMA2D
        cpu.mem_write(0x20000000, image[0x1A8F44:0x1A9178])  # startup .data
        self.call(0x080AEA90)  # static constructors
        self.call(0x080933C4, end=0x080933F6)  # bitmap database, text and fonts
        self.call(0x080A5CC4, 0x20002AA8)  # indexed, compressed bitmaps
        self.write(0x20019486, 1, 1)  # double buffered
        self.write(self.HAL + 60, self.FB)
        self.write(self.HAL + 64, self.FB + RGB_SIZE)
        self.write(0x400168AC, self.FB + RGB_SIZE)
        self.write(self.HAL + 0x7A, 0, 1)  # use the LCD software rasterizer
        self.write(0x200194DC, self.APP)
        self.write(self.APP, 0x080B6BD4)
        self.write(self.APP + 0x158, self.MODEL)
        self.write(0x200194CC, self.VIEW)
        cpu.hook_add(UC_HOOK_CODE, self._dma_line, begin=0x080930F0, end=0x080930F0)
        for addr, val in (
            (0x20001768, 22), (0x20000088, 100), (0x20001745, power),
            (0x20001748, 1), (0x2000174D, english), (0x2000174F, extra),
            (MASTER, master), (FOCUS, focus),
        ):
            self.write(addr, int(val), 1)
        for n in range(16):
            self.set_group(n, (0, 90, 30, 0xC0 if n < 5 or n + 1 == focus else 0x40,
                               40, 0, 50, 1, 42, 56))
        self.call(0x0807DE74, self.MODEL)
        self.call(0x080837BC, self.VIEW)
        self.write(self.PRESENTER, 0x080B92B8)
        self.write(self.PRESENTER + 4, 0x080B9390)
        self.write(self.PRESENTER + 8, self.MODEL)
        self.write(self.PRESENTER + 12, self.VIEW)
        self.write(self.MODEL, self.PRESENTER + 4)
        self.write(self.VIEW + 60, self.PRESENTER)
        self.view_call(0x0C)
        self.point = (0, 0)

    def read(self, addr, size=1):
        return int.from_bytes(self.cpu.mem_read(addr, size), "little")

    def write(self, addr, n, size=4):
        self.cpu.mem_write(addr, n.to_bytes(size, "little"))

    def call(self, entry, *args, end=UC_SENTINEL, count=2_000_000):
        cpu = self.cpu
        cpu.reg_write(UC_ARM_REG_SP, self.STACK)
        cpu.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        cpu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        for i, arg in enumerate(args):
            cpu.reg_write(UC_ARM_REG_R0 + i, arg & 0xFFFFFFFF)
        cpu.emu_start(entry | 1, end, count=count)
        if cpu.reg_read(UC_ARM_REG_PC) != end or (
            end == UC_SENTINEL and cpu.reg_read(UC_ARM_REG_SP) != self.STACK
        ):
            raise AssertionError(f"Invalid return or stack imbalance at {entry:#x}")
        return cpu.reg_read(UC_ARM_REG_R0)

    def view_call(self, slot, *args, **kwargs):
        return self.call(self.read(self.read(self.VIEW, 4) + slot, 4), self.VIEW, *args, **kwargs)

    def group(self, index=None):
        if index is None:
            index = self.read(FOCUS) - 1
        assert 0 <= index < 16
        return bytes(self.cpu.mem_read(GROUPS + 10 * index, 10))

    def set_group(self, index, data):
        assert 0 <= index < 16 and len(data) == 10
        self.cpu.mem_write(GROUPS + 10 * index, bytes(data))

    def tick(self, n=1):
        for _ in range(n):
            self.call(0x080761A0, self.APP)  # model, animation timers, view

    def click(self, x, y, kind):
        self.point = (x, y)
        self.cpu.mem_write(self.EVENT, struct.pack("<IBxhhh", 0x080BCF34, kind, x, y, 0))
        self.view_call(0x18, self.EVENT)

    def down(self, x, y):
        self.click(x, y, 0)

    def up(self):
        self.click(*self.point, 1)

    def tap(self, x, y, ticks=0):
        self.down(x, y)
        self.tick(ticks)
        self.up()

    def move(self, x, y):
        data = struct.pack("<IBxhhhh", 0x080BCF34, 0, *self.point, x, y)
        self.cpu.mem_write(self.EVENT, data)
        self.point = (x, y)
        self.view_call(0x1C, self.EVENT)

    def swipe(self, x, y, dx, dy=0, steps=10, ticks=False):
        self.down(x, y)
        for i in range(1, steps + 1):
            self.move(x + dx * i // steps, y + dy * i // steps)
            if ticks:
                self.tick()
        self.up()

    def wheel(self, direction):
        """+1 for the next item, -1 for the previous item, 0 to click."""
        self.call({1: 0x08028784, -1: 0x0802913C, 0: 0x080271E0}[direction])

    def damage(self):
        """Consume the native application's invalidated LCD rectangles."""
        n = self.read(self.APP + 0xEC, 2)
        assert n <= 8
        self.write(self.APP + 0xEC, 0, 2)
        return [struct.unpack("<4h", self.cpu.mem_read(self.APP + 0xAC + k*8, 8)) for k in range(n)]

    def draw(self, rect=LCD):
        self.cpu.mem_write(self.EVENT, struct.pack("<4h", *rect))
        self.view_call(8, self.EVENT, count=40_000_000)
        assert self.read(0x20002A24, 4) == 0, "unreleased HAL framebuffer"

    def pixels(self):
        return bytes(self.cpu.mem_read(self.FB, RGB_SIZE))

    def frame(self):
        self.draw()
        return Image.frombytes("RGB", (480, 640), self.pixels(), "raw", "BGR;16")

    def _dma_line(self, cpu, _pc, _size, _data):
        """Emulate just the DMA2D line operation used by existing vector widgets."""
        address, count, color, alpha = (
            cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        )
        assert self.FB <= address < address + count*2 <= self.FB + RGB_SIZE and count <= 480
        if alpha == 255:
            data = bytes(cpu.mem_read(cpu.reg_read(UC_ARM_REG_SP), 2)) * count
        else:
            red, green, blue = color >> 19 & 31, color >> 10 & 63, color >> 3 & 31

            def blend(a, b):
                return (alpha * a + (255 - alpha) * b + 127) // 255

            def pixel(v):
                return blend(red, v >> 11) << 11 | blend(green, v >> 5 & 63) << 5 | blend(blue, v & 31)

            fmt = f"<{count}H"
            pixels = struct.unpack(fmt, cpu.mem_read(address, count * 2))
            data = struct.pack(fmt, *map(pixel, pixels))
        cpu.mem_write(address, data)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
