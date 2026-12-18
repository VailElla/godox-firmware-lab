"""X3 Pro S 造型灯触摸回归。可单独运行，原厂镜像缺失时仍测试换算指令。"""
from pathlib import Path
import struct
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

import x3pro_led_prog as lp
from verify_x3pro_led_prog import UC_SENTINEL, UC_STACK_TOP, make_uc


S = lp.SPECS["x3pro_s"]
ROWS = ((False, 0, 500), (False, 1, 350), (True, 0, 450), (True, 1, 450))


def run(cpu, entry, r0, r1):
    cpu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
    cpu.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    cpu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    cpu.reg_write(UC_ARM_REG_R0, r0)
    cpu.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
    cpu.emu_start(entry | 1, UC_SENTINEL, count=4096)
    if cpu.reg_read(UC_ARM_REG_PC) != UC_SENTINEL or cpu.reg_read(UC_ARM_REG_SP) != UC_STACK_TOP:
        raise AssertionError("事件未正常返回或栈失衡")


class DragMath(unittest.TestCase):
    def test_pixel_mapping_without_firmware(self):
        code, symbols = lp.build_engine_injection(S)
        cpu = make_uc(b"")
        cpu.mem_write(lp.INJ_BASE, code)
        for old in (18, 28, 42, 60, 100):
            origin = (old - 18) * 396 // 82
            for pixel in range(-10, 407):
                run(cpu, symbols["cct_pixels"], old, pixel - origin)
                k = cpu.reg_read(UC_ARM_REG_R3)
                self.assertTrue(18 <= k <= 100)
                offset = (k - 18) * 396 // 82 - min(396, max(0, pixel))
                self.assertLessEqual(abs(offset), 2)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R2), offset & 0xFFFFFFFF)
                self.assertEqual((cpu.reg_read(UC_ARM_REG_CPSR) >> 30) & 1, int(k == old))

    def test_scoped_to_sony(self):
        for spec in lp.SPECS.values():
            plan, syms = lp.build_patch_plan(spec)
            self.assertEqual("cct_pixels" in syms, spec == S)
            self.assertEqual(len(lp.engine_code_ranges(syms)), 2 if spec == S else 1)
            spans = sorted((va, va + len(after)) for va, _, after, _ in plan)
            self.assertTrue(all(b <= c for (_, b), (c, _) in zip(spans, spans[1:])))


class Screen:
    """执行原厂 ClickEvent、DragEvent、Presenter 及 Model，桩代父类和显示驱动。"""
    view, event, presenter, model = 0x20003000, 0x20002040, 0x20002400, 0x20002700

    def __init__(self, image, inline):
        self.cpu = cpu = make_uc(image)
        self.table = 0x080B9598 if inline else 0x080B9030
        self.state = self.view + (0x153DC if inline else 0x2990)
        self.inline = inline
        self.writes = []
        for addr, value in ((self.view, self.table), (self.view + 0x3C, self.presenter),
                            (self.presenter, 0x080B92B8 if inline else 0x080B8E14),
                            (self.presenter + 8, self.model), (self.presenter + 12, self.view)):
            cpu.mem_write(addr, struct.pack("<I", value))
        for addr in (0x0809CBDC, 0x0809CC84, 0x0807DCF0, 0x080956F2, 0x080956D2, 0x0809C700):
            cpu.mem_write(addr, b"\x70\x47")

        def record(uc, _pc, _size, _data):
            self.writes.append(tuple(uc.reg_read(r) for r in (UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)))

        cpu.hook_add(UC_HOOK_CODE, record, begin=0x0807E004, end=0x0807E004)

    def press(self, x, y, temp, mode, group=0, card=0x16):
        self.group = S.g_groups + group * 10
        self.writes.clear()
        self.cpu.mem_write(S.g_ui_focus_grp, bytes([group + 1]))
        self.cpu.mem_write(self.group, bytes([0, 30, 0, 0xC0, 0x80 | 40, mode, 0, 0, temp, 56]))
        if self.inline:
            self.cpu.mem_write(self.state - 1, bytes([card]))  # 父类分派的卡片编号
        self.send(0, x, y)

    def send(self, kind, x, y):
        self.cpu.mem_write(self.event + 4, struct.pack("<Bxhhhh", kind, x, y, x, y))
        offset = 0x1C if kind == 2 else 0x18
        entry = int.from_bytes(self.cpu.mem_read(self.table + offset, 4), "little")
        run(self.cpu, entry, self.view, self.event)
        return self.cpu.mem_read(self.group + 8, 1)[0]


class FirmwareDrag(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "devices" / S.device_dir / "firmware" / S.filename
        if not path.is_file():
            raise unittest.SkipTest("未放置 X3 Pro S V1.11 原厂镜像")
        cls.image, _ = lp.apply_led_prog(path.read_bytes(), S.ver_id)

    def test_full_swipes_and_release(self):
        for inline, mode, y in ROWS:
            screen = Screen(self.image, inline)
            for step in (1, 7, 22, 396):
                for direction in (1, -1):
                    start, end = (18, 100) if direction == 1 else (100, 18)
                    x = 46 if direction == 1 else 442
                    screen.press(x, y, start, mode, group=15)
                    for dx in [*range(step, 396, step), 396]:
                        k = screen.send(2, x + direction * dx, y)
                        if dx < 4:
                            self.assertEqual(k, start)
                        else:
                            self.assertLessEqual(abs(abs(k - start) * 396 // 82 - dx), 3)
                    self.assertEqual(screen.send(1, x + direction * 396, y), end)
                    self.assertTrue(all(g == 15 and field == 8 for g, field, _ in screen.writes))
                    self.assertEqual(len(screen.writes), len(set(screen.writes)))

    def test_reverse_edges_jitter_and_vertical(self):
        for inline, mode, y in ROWS:
            screen = Screen(self.image, inline)
            screen.press(125, y, 42, mode)
            for dx, expected in ((3, 42), (4, 43), (4, 43), (0, 42), (290, 100), (300, 100), (295, 99)):
                self.assertEqual(screen.send(2, 125 + dx, y), expected)
            self.assertEqual(screen.send(1, 420, y), 99)
            self.assertEqual([k for _, _, k in screen.writes], [43, 42, 100, 99])
            screen.press(125, y, 42, mode)
            self.assertEqual(screen.send(2, 135, y - 32), 42)
            self.assertEqual(screen.cpu.mem_read(screen.state, 1), b"\x02")
            self.assertEqual(screen.writes, [])

    def test_click_brightness_and_other_card(self):
        for inline, y in ((False, 500), (True, 450)):
            screen = Screen(self.image, inline)
            for x, expected in ((90, 41), (421, 43)):
                screen.press(x, y, 42, 0)
                screen.send(2, x + 2, y)
                self.assertEqual(screen.send(1, x + 2, y), expected)
        for inline, card, y, field, expected in ((False, 0x16, 350, 4, 0x80 | 52), (True, 0x1F, 450, 9, 61)):
            screen = Screen(self.image, inline)
            screen.press(125, y, 42, 0, card=card)
            for x in (133, 150, 175):
                self.assertEqual(screen.send(2, x, y), 42)
            self.assertEqual(screen.writes, [(0, field, expected)])


if __name__ == "__main__":
    unittest.main()
