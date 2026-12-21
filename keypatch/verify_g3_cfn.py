"""两款 G3 主板的菜单与功率回归。有原版镜像时额外执行整机代码，不写出固件。"""
import struct
from pathlib import Path
import unittest

import common
from devices import ad600bm_g3 as ad, v860iin_g3 as v
from families import cm0_flash as cm
from unicorn.arm_const import (
    UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_SP,
)

KEY = 0x6B21


class G3MenuTests(unittest.TestCase):
    def test_menu_private_table_and_version(self):
        spec = v.SPEC
        for ar in (True, False):
            image = bytearray(spec.image_size)
            for addr, _, new, _ in v._menu_limits(b"", ar):
                start = addr - spec.base
                image[start:start+len(new)] = new
            image = bytes(image)
            for pool in (0x08005510, 0x0800C0D0, 0x0800EC60):
                target = struct.unpack_from("<I", image, pool - spec.base)[0] - spec.base
                self.assertEqual(image[target:target+10], v._STOCK_LIMITS + bytes([2 if ar else 1]))

            calls = []

            def draw(mu):
                calls.append(tuple(mu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)))
                self.assertEqual(mu.reg_read(UC_ARM_REG_SP) % 8, 0)

            mu = cm.run_uc_call(image, v._VER, stop_addr=v._VER + 60,
                                regs={UC_ARM_REG_R4: 123, UC_ARM_REG_R5: 234}, stubs={v._DRAW_CHAR_FN: draw})
            self.assertEqual(calls, [(11, 38, 31), (11, 30, 9), (11, 23, 64),
                                     (11, 20, 1), (11, 13, 64), (11, 10, 2)])
            self.assertEqual(mu.reg_read(UC_ARM_REG_PC), v._VER + 60)
            self.assertEqual(mu.reg_read(UC_ARM_REG_SP), cm.UC_STACK)
            self.assertEqual((mu.reg_read(UC_ARM_REG_R4), mu.reg_read(UC_ARM_REG_R5)), (123, 234))

    def test_menu_edits_are_local(self):
        # 即便 CI 没有原版文件，也要阻止菜单扩容再次覆盖共享功率常量和绘字出口。
        for module, protected, wrap, store, reg, index in (
            (v, ((0x08005130, 2), (0x080043AA, 4)), 0x08005196, 0x08005192, UC_ARM_REG_R3, 10),
            (ad, ((0x08004860, 2),), 0x080048BA, 0x080048A6, UC_ARM_REG_R1, 11),
        ):
            src = bytes(module.SPEC.image_size)
            for ar in (True, False):
                opts = common.normalize_options(module.DEVICE, {"anti_replay": ar})
                patches = [*module.SPEC.extra_patches, *module.SPEC.options_builder(b"", opts)]
                image = bytearray(src)
                for addr, _, new, _ in patches:
                    for site, size in protected:
                        self.assertFalse(addr < site + size and addr + len(new) > site)
                    start = addr - module.SPEC.base
                    image[start:start + len(new)] = new
                if module is v:
                    self.assertIn(0x0800438E, {addr for addr, *_ in patches})
                # 独立执行新增的两条 Thumb 指令，应回到该机型自己的菜单索引写入点。
                mu = cm.run_uc_call(bytes(image), wrap, stop_addr=store, max_insns=3)
                self.assertEqual(mu.reg_read(UC_ARM_REG_PC), store)
                self.assertEqual(mu.reg_read(reg), index)

    def _sweep_power(self, module, codes, initial, power, snapshot, size):
        """调用原版旋钮入口，逐档比较当前组功率、整档缓存及相关状态，包含端点。"""
        path = Path(cm.resolve_image(module.SPEC))
        if not path.is_file():
            self.skipTest(f"缺少 {path.name}，未验证 M 档旋钮")
        src = path.read_bytes()
        h = module.SPEC.cfn_handlers
        stubs = {st: (lambda uc: None) for st in h.stubs}
        options = {"unlock_1024": False} if module is v else {}
        variants = [(module.apply(src, KEY, {"anti_replay": ar, **options})[0], mode)
                    for ar in (False, True) for mode in range(3 if ar else 2)]

        def turn(image, mode, entry, before):
            ram = {**initial, power: bytes([before]), module._KEY_FLAG_ADDR: bytes([mode])}
            mu = cm.run_uc_call(image, entry, ram_init=ram, stubs=stubs)
            self.assertEqual(mu.reg_read(UC_ARM_REG_PC), cm.UC_SENTINEL)
            self.assertEqual(mu.mem_read(module._KEY_FLAG_ADDR, 1)[0], mode)
            return bytes(mu.mem_read(snapshot, size))

        for entry, steps in ((h.dec_entry, codes), (h.inc_entry, codes[::-1])):
            for before, after in zip(steps, steps[1:] + steps[-1:]):
                with self.subTest(device=module.DEVICE["id"], entry=hex(entry), before=before):
                    ref = turn(src, 0, entry, before)
                    self.assertEqual(ref[power - snapshot], after)
                    for image, mode in variants:
                        self.assertEqual(turn(image, mode, entry, before), ref)

    def test_nikon_m_power_when_available(self):
        # 普通 M，旋钮选中功率。旧版本会在 6 -> 8 时错误写入 9。
        self._sweep_power(v, list(range(0, 43, 2)), {0x20000402: b"\x01", 0x2000041C: b"\x02"},
                          0x2000040D, 0x20000400, 0x80)

    def test_ad600bm_m_power_when_available(self):
        # 旧版本使 8 -> 10 变成 8 -> 11，并改动 0x20000142 的计时下限。
        codes = [0, 2, 5, 8, 10, 13, 16, 18, 21, 24, 26, 29, 32, 34, 37, 40,
                 42, 45, 48, 50, 53, 56, 58, 61, 64]
        self._sweep_power(ad, codes, {0x20000129: b"\x01\x02"}, 0x2000014C, 0x2000011C, 0x40)

    def test_ad600bm_original_pages_when_available(self):
        path = Path(cm.resolve_image(ad.SPEC))
        if not path.is_file():
            self.skipTest("缺少 AD600BM 原版固件，未验证设置页")
        src = path.read_bytes()
        image = ad.apply(src, KEY)[0]
        for idx in range(9):
            for edit in (0, 1):
                def render(data):
                    mu = cm.run_uc_call(data, 0x08003B5C, ram_init={
                        ad._CFN_IDX_ADDR: bytes([idx]), 0x2000012E: bytes([edit]), ad._KEY_FLAG_ADDR: b"\x02"})
                    self.assertEqual(mu.reg_read(UC_ARM_REG_PC), cm.UC_SENTINEL)
                    return bytes(mu.mem_read(0x20000378, 128 * 6))  # 去掉版本标题
                expected = render(src)
                self.assertTrue(any(expected))
                self.assertEqual(render(image), expected)

    def test_switchable_oem_builds_when_available(self):
        path = Path(cm.resolve_image(v.SPEC))
        if not path.is_file():
            self.skipTest("缺少 V860N2_V2.0.bin，未验证机内 KEY 完整构建")
        src = path.read_bytes()
        for ar in (False, True):
            for slot in (range(4) if ar else [0]):
                with self.subTest(anti_replay=ar, tx_id=slot):
                    opts = {"anti_replay": ar, "tx_id": str(slot)}
                    image, _ = v.apply(src, KEY, opts)
                    checks = v.verify(image, KEY, opts)
                    self.assertTrue(checks)
                    self.assertFalse([msg for ok, msg in checks if not ok])
                    # 除专用引用外，包含上限表、相邻常量与频率表的整段尾部必须原样保留。
                    start = v._CFN_MAX - v.SPEC.base
                    self.assertEqual(image[start:len(src)], src[start:])
                    self.assertEqual(len(image) - len(src), v.g3_panel.SIZE)
                    code = v.g3_panel.asm.CODE
                    self.assertEqual(image[len(src):len(src)+len(code)], code)

    def test_key_row_never_overlays_sv_led_value(self):
        image = bytearray(v.SPEC.image_size)
        off = v._DELAY_CAVE_A - v.SPEC.base
        image[off:off+96] = v._P2_KEY_HOOK_BLOB
        for idx in (8, 9):
            for mode, values in ((0, [(61, 24), (54, 15), (47, 15)]),
                                 (1, [(57, 24), (50, 23)]), (2, [(57, 10), (50, 27)]),
                                 (255, [(61, 24), (54, 15), (47, 15)])):
                calls = []

                def draw(mu):
                    calls.append(tuple(mu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)))
                    self.assertEqual(mu.reg_read(UC_ARM_REG_SP) % 8, 0)

                mu = cm.run_uc_call(
                    bytes(image), v._DELAY_CAVE_A,
                    regs={UC_ARM_REG_R0: 9, UC_ARM_REG_R1: 80, UC_ARM_REG_R2: 12,
                          UC_ARM_REG_R4: 123, UC_ARM_REG_R5: 234},
                    ram_init={v._CFN_IDX_ADDR: bytes([idx]), v._KEY_FLAG_ADDR: bytes([mode])},
                    stubs={v._DRAW_CHAR_FN: draw},
                )
                want = [(9, 80, 12), (7, 138, 20), (7, 131, 14), (7, 124, 34)]
                want.extend((7, x, glyph) for x, glyph in values)
                self.assertEqual(calls, want)
                self.assertEqual(mu.reg_read(UC_ARM_REG_PC), cm.UC_SENTINEL)
                self.assertEqual(mu.reg_read(UC_ARM_REG_SP), cm.UC_STACK)
                self.assertEqual((mu.reg_read(UC_ARM_REG_R4), mu.reg_read(UC_ARM_REG_R5)), (123, 234))


if __name__ == "__main__":
    unittest.main()
