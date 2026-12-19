"""Offline X3 Pro TouchGFX view, presenter, model, dial and LCD."""

from __future__ import annotations

import struct
import sys
from pathlib import Path
from typing import NamedTuple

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

from devices import load


class Hardware(NamedTuple):
    # Native entry points of the original image, including static initialization.
    data: int
    gui: int
    hal: int
    lcd_init: int
    draw_line: int
    ctor: int
    view_ctor: int
    model_ctor: int
    presenter_ctor: int
    app_tick: int
    app_table: int
    event: int
    encoder: tuple[int, int, int]  # previous, press, next
    radio: int
    shadow: int

    @property
    def app(self):
        return self.gui - 0x16C


BOARDS = {
    "x3pros": Hardware(0x1A8F44, 0x20019488, 0x20002A28, 0x080933C4, 0x080930F0, 0x080AEA90,
                       0x080837BC, 0x0807DE74, 0x08082564, 0x080761A0, 0x080B6BD4, 0x080BCF34,
                       (0x0802913C, 0x080271E0, 0x08028784), 0x0802CB80, 0x200018C0),
    "x3pro": Hardware(0x1905FC, 0x2001A1F8, 0x20002A5C, 0x08095B28, 0x0809585C, 0x080B11FC,
                      0x08085EA8, 0x080804B4, 0x08084CC0, 0x080780AC, 0x080B95DC, 0x080BFD84,
                      (0x080290B4, 0x08027168, 0x080286E0), 0x0802CB00, 0x200018C0),
    "x3pron": Hardware(0x18D5B0, 0x200194F0, 0x20002A90, 0x0809376C, 0x08093498, 0x080AEE38,
                       0x08083B30, 0x0807E034, 0x08082834, 0x0807632C, 0x080B6FB8, 0x080BD440,
                       (0x08028740, 0x08026DCC, 0x08027DC8), 0x0802CAB8, 0x200018C0),
    "x3prof": Hardware(0x1A502C, 0x20019470, 0x20002A20, 0x0809327C, 0x08092FA8, 0x080AE948,
                       0x080836F4, 0x0807DD54, 0x080824F0, 0x08076088, 0x080B6A8C, 0x080BCE9C,
                       (0x08029108, 0x08027194, 0x08028738), 0x0802CB1C, 0x200018BC),
    "x3proo": Hardware(0x1A6E74, 0x20019488, 0x20002A28, 0x0809331C, 0x08093048, 0x080AE9E8,
                       0x08083708, 0x0807DDB8, 0x080824B0, 0x080760C0, 0x080B6B2C, 0x080BCE88,
                       (0x080290F4, 0x08027198, 0x0802873C), 0x0802CAC4, 0x200018C4),
}

PAGE = 0x20000087
LCD = (0, 0, 480, 640)
RGB_SIZE = 480 * 640 * 2


class Board:
    """Run the device's GUI code, with a deterministic panel and no USB or RF."""

    VIEW = 0x20020000
    PRESENTER = 0x20038000
    MODEL = 0x20038800
    EVENT = 0x20039000
    STACK = 0x2026E000

    def __init__(self, image, *, device="x3pros", focus=2, extra=False, master=True, english=False, power=130):
        self.hw = hw = BOARDS[device]
        self.spec = spec = load(device).SPEC
        if len(image) != spec.image_size:
            raise ValueError(f"Wrong image size for {device}")
        self.APP, self.HAL, self.FB = hw.app, hw.hal, hw.gui + 0x20D40
        self.GROUPS = spec.extras.g_groups
        self.FOCUS = spec.extras.enc_sub_ram
        self.MASTER = self.FOCUS + 0x12A
        self.cpu = cpu = make_uc(image)
        cpu.mem_map(0x20020000, 0x160000)
        cpu.mem_map(0x20190000, 0xE0000)
        cpu.mem_map(0x40016000, 0x1000)  # panel controller
        cpu.mem_map(0x4002B000, 0x1000)  # DMA2D
        cpu.mem_write(0x20000000, image[hw.data:hw.data + 0x234])  # startup .data
        self.call(hw.ctor)  # static constructors
        self.call(hw.lcd_init, end=hw.lcd_init + 0x32)  # bitmap database, text and fonts
        # Startup registers three sets of bitmap decoders on the LCD.
        # Registering just one leaves stale pixels in opaque menu icons.
        lcd = self.read(self.HAL + 8, 4)
        for offset in (0x8E32, 0x8D44, 0x8D2C):
            self.call(hw.ctor - offset, lcd)
        self.write(hw.gui - 2, 1, 1)  # double buffered
        self.write(self.HAL + 60, self.FB)
        self.write(self.HAL + 64, self.FB + RGB_SIZE)
        self.write(0x400168AC, self.FB + RGB_SIZE)
        self.write(self.HAL + 0x7A, 0, 1)  # use the LCD software rasterizer
        self.write(hw.gui + 0x54, self.APP)
        self.write(self.APP, hw.app_table)
        self.write(self.APP + 0x158, self.MODEL)
        self.write(hw.gui + 0x44, self.VIEW)
        cpu.hook_add(UC_HOOK_CODE, self._dma_line, begin=hw.draw_line, end=hw.draw_line)
        for addr, val in (
            (spec.settings, 22), (0x20000088, 100), (spec.extras.g_sys_cfg + 1, power),
            (spec.extras.g_sys_cfg + 4, 1), (spec.extras.g_sys_cfg + 9, english), (spec.extras.g_sys_cfg + 11, extra),
            (self.MASTER, master), (self.FOCUS, focus),
        ):
            self.write(addr, int(val), 1)
        for n in range(16):
            self.set_group(n, (0, 90, 30, 0xC0 if n < 5 or n + 1 == focus else 0x40,
                               40, 0, 50, 1, 42, 56))
        self.call(hw.model_ctor, self.MODEL)
        self.call(hw.view_ctor, self.VIEW)
        self.call(hw.presenter_ctor, self.PRESENTER, self.VIEW)
        self.write(self.PRESENTER + 8, self.MODEL)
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
            index = self.read(self.FOCUS) - 1
        assert 0 <= index < 16
        return bytes(self.cpu.mem_read(self.GROUPS + 10 * index, 10))

    def set_group(self, index, data):
        assert 0 <= index < 16 and len(data) == 10
        self.cpu.mem_write(self.GROUPS + 10 * index, bytes(data))

    def tick(self, n=1):
        for _ in range(n):
            self.call(self.hw.app_tick, self.APP)  # model, animation timers, view

    def click(self, x, y, kind):
        self.point = (x, y)
        self.cpu.mem_write(self.EVENT, struct.pack("<IBxhhh", self.hw.event, kind, x, y, 0))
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
        data = struct.pack("<IBxhhhh", self.hw.event, 0, *self.point, x, y)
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
        self.call(self.hw.encoder[direction + 1])

    def damage(self):
        """Consume the native application's invalidated LCD rectangles."""
        n = self.read(self.APP + 0xEC, 2)
        assert n <= 8
        self.write(self.APP + 0xEC, 0, 2)
        return [struct.unpack("<4h", self.cpu.mem_read(self.APP + 0xAC + k*8, 8)) for k in range(n)]

    def draw(self, rect=LCD):
        self.cpu.mem_write(self.EVENT, struct.pack("<4h", *rect))
        self.view_call(8, self.EVENT, count=40_000_000)
        assert self.read(self.HAL - 4, 4) == 0, "unreleased HAL framebuffer"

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
