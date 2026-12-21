"""X3 Pro 全系列造型灯触摸回归。可单独运行，原版镜像缺失时仍测试换算指令。"""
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


# Keep native event vtables and call targets independent of the patch plan.
# detail view/presenter, main view/presenter, drag state, redraw, setGroup,
# Screen::handleClickEvent, Drawable::invalidate, setAlpha.
SCREENS = {
    "x3pro_s": (0x080B9030, 0x080B8E14, 0x080B9598, 0x080B92B8, 0x153DC, 0x0807DCF0, 0x0807E004, 0x0809CBDC, 0x0809C700, 0x080956D2),
    "x3pro_c": (0x080BBAF8, 0x080BBB3C, 0x080BC2F8, 0x080BC000, 0x1611C, 0x0807FF24, 0x08080644, 0x0809F348, 0x0809EE6C, 0x08097E3E),
    "x3pro_n": (0x080B9428, 0x080B9200, 0x080B99B0, 0x080B96BC, 0x153DC, 0x0807DEB0, 0x0807E1C4, 0x0809CF84, 0x0809CAA8, 0x08095A7A),
    "x3pro_f": (0x080B8EF0, 0x080B8CCC, 0x080B9468, 0x080B9180, 0x153CC, 0x0807DBD0, 0x0807DEE4, 0x0809CA94, 0x0809C5B8, 0x0809558A),
    "x3pro_o": (0x080B8F84, 0x080B8D68, 0x080B94EC, 0x080B920C, 0x153DC, 0x0807DC34, 0x0807DF48, 0x0809CB34, 0x0809C658, 0x0809562A),
}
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
        code, symbols = lp.build_engine_injection(lp.SPECS["x3pro_s"])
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

    def test_all_mounts(self):
        self.assertEqual(set(SCREENS), set(lp.SPECS))
        for spec in lp.SPECS.values():
            plan, syms = lp.build_patch_plan(spec)
            self.assertIn("cct_pixels", syms)
            self.assertEqual(len(lp.engine_code_ranges(syms)), 2)
            spans = sorted((va, va + len(after)) for va, _, after, _ in plan)
            self.assertTrue(all(b <= c for (_, b), (c, _) in zip(spans, spans[1:])))


class Screen:
    """执行原版 ClickEvent、DragEvent、Presenter 及 Model，桩代父类和显示驱动。"""
    view, event, presenter, model = 0x20003000, 0x20002040, 0x20002400, 0x20002700

    def __init__(self, image, inline, spec):
        self.spec = spec
        detail, dp, group, gp, state, refresh, setter, click, inv, alpha = SCREENS[spec.ver_id]
        self.cpu = cpu = make_uc(image)
        self.table = group if inline else detail
        self.state = self.view + (state if inline else 0x2990)
        self.inline = inline
        self.writes = []
        for addr, value in ((self.view, self.table), (self.view + 0x3C, self.presenter),
                            (self.presenter, gp if inline else dp),
                            (self.presenter + 8, self.model), (self.presenter + 12, self.view)):
            cpu.mem_write(addr, struct.pack("<I", value))
        for addr in (click, click + 0xA8, refresh, alpha + 0x20, alpha, inv):
            cpu.mem_write(addr, b"\x70\x47")

        def record(uc, _pc, _size, _data):
            self.writes.append(tuple(uc.reg_read(r) for r in (UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)))

        cpu.hook_add(UC_HOOK_CODE, record, begin=setter, end=setter)

    def press(self, x, y, temp, mode, group=0, card=0x16):
        self.group = self.spec.g_groups + group * 10
        self.writes.clear()
        self.cpu.mem_write(self.spec.g_ui_focus_grp, bytes([group + 1]))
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


class FirmwareDrag:
    @classmethod
    def setUpClass(cls):
        S = cls.spec
        path = Path(__file__).resolve().parents[1] / "devices" / S.device_dir / "firmware" / S.filename
        if not path.is_file():
            raise unittest.SkipTest(f"未放置 {S.filename}")
        from devices import load
        cls.image, _ = load(S.device_dir).apply(
            path.read_bytes(), 0x4321, options={"group_controls": False, "led_mgr": cls.lighting}
        )

    def test_full_swipes_and_release(self):
        for inline, mode, y in ROWS:
            screen = Screen(self.image, inline, self.spec)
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
            screen = Screen(self.image, inline, self.spec)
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
            screen = Screen(self.image, inline, self.spec)
            for x, expected in ((90, 41), (421, 43)):
                screen.press(x, y, 42, 0)
                screen.send(2, x + 2, y)
                self.assertEqual(screen.send(1, x + 2, y), expected)
        for inline, card, y, field, expected in ((False, 0x16, 350, 4, 0x80 | 52), (True, 0x1F, 450, 9, 61)):
            screen = Screen(self.image, inline, self.spec)
            screen.press(125, y, 42, 0, card=card)
            for x in (133, 150, 175):
                self.assertEqual(screen.send(2, x, y), 42)
            self.assertEqual(screen.writes, [(0, field, expected)])


for _vid in SCREENS:
    for _enabled in (False, True):
        _name = f"FirmwareDrag_{_vid}_{int(_enabled)}"
        globals()[_name] = type(_name, (FirmwareDrag, unittest.TestCase), {
            "spec": lp.SPECS[_vid], "lighting": _enabled,
        })


if __name__ == "__main__":
    unittest.main()
