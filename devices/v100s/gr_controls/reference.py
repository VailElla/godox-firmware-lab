"""Optional reference check against an unmodified X3 Pro S V1.11 app image."""

import hashlib
import struct

from targets import hw
from lvgl import Board
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_SP,
)
from verify_x3pro_led_prog import UC_SENTINEL, UC_STACK_TOP, make_uc

from devices import x3pros

SPEC = x3pros.SPEC


class Reference:
    def __init__(self, image):
        if hashlib.sha256(image).hexdigest() != x3pros.DEVICE["sha256"]:
            raise ValueError("Expected X3 Pro S V1.11 app")
        self.u = make_uc(image)

    def run(self, begin, end, regs):
        u = self.u
        u.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
        u.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        u.reg_write(UC_ARM_REG_CPSR, 0x1000000)
        for index, value in regs.items():
            u.reg_write(UC_ARM_REG_R0 + index, value)
        u.emu_start(begin | 1, end, count=64000)
        assert u.reg_read(UC_ARM_REG_PC) == end

    def selection(self, mask, colorful):
        """Capture the bar and label arguments to the native tile renderer."""
        view, vtable, model, tiles = 0x20003000, 0x20002000, 0x20002700, 0x20010000
        u = self.u

        def word(addr, n):
            u.mem_write(addr, struct.pack("<I", n))

        word(view, 0x080B8DBC)
        word(view + 60, model)
        word(model, 0x080B8B80)
        word(model + 8, 0x20002500)
        observed = [{} for _ in range(16)]

        def paint(cpu, pc, size, method):
            idx = (cpu.reg_read(UC_ARM_REG_R0) - tiles) // 0x300
            observed[idx][method] = cpu.reg_read(UC_ARM_REG_R1)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        hooks = []
        for method in (0x98, 0x9C, 0xA0):
            a = 0x080AFF00 + method
            word(vtable + method, a | 1)
            hooks.append(u.hook_add(UC_HOOK_CODE, paint, method, begin=a, end=a))
        for i in range(16):
            tile = tiles + i * 0x300
            word(view + 0x610C + i * 4, tile)
            word(tile, vtable)
            u.mem_write(SPEC.extras.g_groups + i * 10 + 3, bytes([0xC0 if mask & (1 << i) else 0x40]))
        try:
            self.run(0x0807D6A4, 0x0807D72E, {4: 0, 5: view + 0x6100, 6: view, 8: int(colorful)})
        finally:
            for hook in hooks:
                u.hook_del(hook)
        assert all(record[0xA0] == i for i, record in enumerate(observed))
        return [(record[0x9C], record[0x98]) for record in observed]

    def commands(self, i):
        """Run the X3's group encoder with 1/8192, 105 mm, 35% and 4200 K."""
        u = self.u
        u.mem_write(SPEC.rf_head_ram - 3, bytes(6))
        u.mem_write(SPEC.rf_dual_ram, bytes(1))
        slot = SPEC.extras.g_groups + 10 * i
        u.mem_write(slot, bytes([0, 130, 0, 0xC0, 35 | 0x80, 0, 105, 0, 42, 56]))
        self.run(0x0802D6B6, 0x0802D6AA, {10: i, 11: slot})
        self.run(0x0802D804, 0x0802D7F8, {6: i, 10: slot})
        length = u.mem_read(SPEC.rf_head_ram, 1)[0]
        assert length == 7
        return {u.mem_read(SPEC.rf_fifo + 4 * n, 4).hex() for n in range(length)}


def lcd_color(argb):
    """Convert ARGB8888 to the same RGB565 quantization as the V100S LCD."""
    return ((argb >> 19 & 31) * 255 // 31, (argb >> 10 & 63) * 255 // 63, (argb >> 3 & 31) * 255 // 31)


def compare(x3_image, image, tiles):
    ref = Reference(x3_image)
    q = Board(image)
    q.enable_low()
    q.pick()
    all_groups = sum(1 << i for i in tiles)
    for mask, colorful in ((63, True), (all_groups, True), (all_groups, False), (0, False)):
        expected = ref.selection(mask, colorful)
        frame = q.render()
        for k, i in enumerate(tiles):
            x, y = 60 + 120 * (k % 3), 60 + 120 * (k // 3)
            fg, bar = expected[i]
            glyph = frame.crop((x - 38, y - 31, x + 38, y + 23))
            assert lcd_color(fg) in set(glyph.getdata()), (i, fg)
            assert frame.getpixel((x, y + 30)) == lcd_color(bar), (i, bar)
        if mask == 63:
            for col in range(3):
                q.tap(60 + col * 120, 300)
        elif colorful:
            q.tap(420, 180)
        else:
            if mask == 0:
                # Commit the empty selection, so that every re-added group
                # starts OFF and must transmit a mode change as well.
                q.tap(420, 300)
                q.tap(420, 300)
                q.sync(20)
                q.pick()
            for k in range(9):
                q.tap(60 + 120 * (k % 3), 60 + 120 * (k // 3))
    q.tap(420, 300)
    q.sync(12)
    for i in tiles:
        q.open(i)
        q.tap(72, 142)  # OFF to TTL or M
        if i < hw.native_count:
            q.tap(72, 142)  # TTL to M
        q.drag(265, 45, 158, 45)
        q.drag(340, 220, 179, 220)
        q.tap(440, 311)
        for _ in range(7):
            q.tap(438, 145)
        expected = ref.commands(i)
        transmitted = set(q.sync(4))
        assert transmitted == expected, (i, expected ^ transmitted)
        q.tap(16, 50)
    print("X3 Pro S reference matched RGB565 glyphs and bars in 4 layouts and 7 RF commands per group")
