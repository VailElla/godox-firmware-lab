"""AD200 Pro II 造型灯调温回归。无原版镜像时仍可执行两路 D8 分发测试。"""
from pathlib import Path
import unittest

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_PC, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R6, UC_ARM_REG_R11, UC_ARM_REG_SP,
)

from devices import ad200proii_mask as ad200

KEY = 0x6B21


class AD200ProIIModelingTests(unittest.TestCase):
    def test_d8_without_factory_image(self):
        """在没有原版镜像的 CI 中，从两处真实跳转执行到共享尾部。"""
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        mu.mem_map(0x08016000, 0x2000)
        mu.mem_map(0x20000000, 0x1000)
        for site, code, _ in ad200._modeling_cct_patches():
            mu.mem_write(site, code)
        mu.emu_start(ad200.RF2_MOD_SWITCH | 1, ad200.RF1_MOD_SWITCH, count=2)
        self.assertEqual(mu.reg_read(UC_ARM_REG_PC), ad200.RF1_MOD_SWITCH)
        mu.reg_write(UC_ARM_REG_R6, 1)
        mu.reg_write(UC_ARM_REG_R11, 0x20000004)
        for site in ad200.RF_DEFAULT_SITES:
            for sub in (1, 5, 6, 7, 8):
                for value in range(256):
                    state = bytearray([0x55] * 0x150)
                    state[0x95] = sub
                    mu.mem_write(0x20000000, bytes(state))
                    mu.reg_write(UC_ARM_REG_R1, 0xD8 - 0xB0)
                    mu.reg_write(UC_ARM_REG_R2, value)
                    mu.emu_start(site | 1, ad200.RF2_RX_TAIL, count=32)
                    self.assertEqual(mu.reg_read(UC_ARM_REG_PC), ad200.RF2_RX_TAIL)
                    if sub in (6, 7) and 18 <= value <= 100:
                        state[9] = min(60, max(28, value)) - 28
                    self.assertEqual(mu.mem_read(0x20000000, len(state)), state, (site, sub, value))
            for cmd in (0xC3, 0xD9, 0xFF):
                mu.mem_write(ad200.RAM_RF_UNKNOWN, b"\x00")
                mu.reg_write(UC_ARM_REG_R1, cmd - 0xB0)
                mu.emu_start(site | 1, ad200.RF2_RX_TAIL, count=32)
                self.assertEqual(mu.mem_read(ad200.RAM_RF_UNKNOWN, 1), b"\x01")

    def test_receiver_with_factory_image(self):
        path = Path(ad200._resolve_image())
        if not path.is_file():
            self.skipTest("未放置 AD200 Pro II V1.05 原版固件")
        for opts in ({"led_flash_mode": False, "anti_replay": False}, {"led_flash_mode": True, "anti_replay": True}):
            with self.subTest(options=opts):
                image, _ = ad200.apply(path.read_bytes(), KEY, options=opts)
                ad200._verify_modeling_cct(image, self.assertTrue)


# Native D8 incremental sender, prior group state, and the two dial handlers.
TX = {
    "x3pros": (0x0802CD80, 0x200018C0, 0x08028D98, 0x08029700),
    "x3pro":  (0x0802CD00, 0x200018C0, 0x08028D10, 0x08029688),
    "x3pron": (0x0802CCB8, 0x200018C0, 0x080283B6, 0x08028BEC),
    "x3prof": (0x0802CD1C, 0x200018BC, 0x08028C46, 0x080296DC),
    "x3proo": (0x0802CCC4, 0x200018C4, 0x08028D50, 0x080296B8),
}


class X3ProToAD200ProII:
    """从真实的触摸或拨轮事件运行到发送队列，再将帧交给两路 A9 接收入口。"""

    @classmethod
    def setUpClass(cls):
        from devices import load
        import x3pro_led_prog as lp

        device = load(cls.model)
        cls.spec = device.SPEC
        cls.ui = lp.SPECS[cls.spec.extras.ver_id]
        cls.send, cls.shadow, cls.lower, cls.higher = TX[cls.model]
        tx_path = Path(__file__).resolve().parents[1] / cls.spec.image
        rx_path = Path(ad200._resolve_image())
        if not (tx_path.is_file() and rx_path.is_file()):
            raise unittest.SkipTest(f"需要 {cls.model} 和 AD200 Pro II V1.05 原版固件")
        cls.tx_image, _ = device.apply(tx_path.read_bytes(), KEY)
        cls.rx_image, _ = ad200.apply(rx_path.read_bytes(), KEY)

    def setUp(self):
        self.rx, self.sent = ad200._make_uc(self.rx_image)
        self.rx.mem_write(ad200.RAM_HEAD_SUB, b"\x06")
        self.rx.mem_write(ad200.RAM_MOD_MODE, b"\x01")
        self.rx.mem_write(ad200.RAM_MOD_PCT, b"\x28")
        self.rx.mem_write(ad200.RAM_RF_GROUP, b"\x0a")

    def check_update(self, tx, expected):
        tx.mem_write(self.spec.rf_head_ram - 3, bytes(6))
        tx.emu_start(self.send | 1, self.send + 0xE4, count=5000)
        self.assertEqual(tx.reg_read(UC_ARM_REG_PC), self.send + 0xE4)
        if expected is None:
            self.assertEqual(tx.mem_read(self.spec.rf_head_ram, 1), b"\x00")
            return
        self.assertEqual(tx.mem_read(self.spec.rf_head_ram, 1), b"\x02")
        frames = tx.mem_read(self.spec.rf_fifo, 8)
        self.assertEqual(frames, bytes([0xA9, 0x0A, 0xD8, expected]) * 2)
        target = min(60, max(28, expected)) - 28
        for entry in (ad200.RF1_RX_FN, ad200.RF2_RX_FN):
            self.rx.mem_write(ad200.RAM_MOD_CCT, bytes([(target + 1) % 33]))
            ad200._call(self.rx, self.sent, entry, dict(enumerate(frames[1:4])))
            self.assertEqual(self.rx.reg_read(UC_ARM_REG_PC), self.sent)
            self.assertEqual(self.rx.mem_read(ad200.RAM_MOD_CCT, 1)[0], target)
            self.assertEqual(self.rx.mem_read(ad200.RAM_MOD_PCT, 1)[0], 40)

    def test_dial_to_receiver(self):
        from verify_x3pro_led_prog import make_uc, UC_STACK_TOP

        tx = make_uc(self.tx_image)
        tx.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
        tx.mem_write(self.spec.extras.enc_sub_ram, b"\x01")  # 选中 A 组
        for start, old, new in ((self.lower, 29, 28), (self.higher, 41, 42), (self.higher, 59, 60)):
            end = start + (0x1C if self.model == "x3pron" else 0x22)
            # 造型灯 FREE 40%，常亮灯字段保持 5600 K。
            group = bytes([0, 30, 0, 0xC0, 0x80 | 40, 0, 0, 0, old, 56])
            tx.mem_write(self.spec.extras.g_groups, group)
            tx.mem_write(self.shadow, group)  # 上一次已发送的参数
            tx.emu_start(start | 1, end, count=32)
            self.assertEqual(tx.reg_read(UC_ARM_REG_PC), end)
            self.check_update(tx, new)

    def test_drag_to_receiver(self):
        from verify_x3pro_cct import Screen, ROWS

        for inline, mode, y in ROWS:
            with self.subTest(inline=inline, mode=mode):
                screen = Screen(self.tx_image, inline, self.ui)
                screen.press(46, y, 18, mode)
                tx = screen.cpu
                tx.mem_write(self.shadow, bytes(tx.mem_read(screen.group, 10)))
                for dx, value in ((3, None), (4, 19), (4, None), (116, 42), (396, 100), (0, 18)):
                    screen.send(2, 46 + dx, y)
                    self.check_update(tx, value)
                screen.send(1, 46, y)
                self.check_update(tx, None)


for _model in TX:
    _name = "X3Pro" + (_model[5:] or "c").upper() + "ToAD200ProII"
    globals()[_name] = type(_name, (X3ProToAD200ProII, unittest.TestCase), {"model": _model})


if __name__ == "__main__":
    unittest.main()
