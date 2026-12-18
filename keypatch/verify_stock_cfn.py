"""两款 G3 主板的菜单与功率回归。有原厂镜像时额外执行整机代码，不写出固件。"""
import hashlib
import struct
from pathlib import Path
import unittest
from dataclasses import replace
from unittest.mock import patch

import common
from devices import ad600bm_g3 as ad, v860iin_g3 as v
from families import cm0_flash as cm
from unicorn.arm_const import (
    UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_SP,
)

KEY = 0x6B21


def fixture(module):
    """用模块已声明的原指令搭建测试桩。其余区域填入哨兵，便于发现越界写。"""
    spec = module.SPEC
    buf = bytearray(b"\xa5" * spec.image_size)

    def put(addr, blob):
        start = addr - spec.base
        buf[start:start + len(blob)] = blob

    opts = common.normalize_options(module.DEVICE, {"stock_cfn": False})
    if module is v:
        put(v._CFN_MAX, bytes.fromhex("01010101010209630101"))
    for addr, old, _, _ in cm._collect_all_patches(spec, bytes(buf), KEY, opts):
        put(addr, old)

    # 模拟原厂发包调用者，实际运行生成的 TX/RX 钩子和延时设置。
    ar = spec.anti_replay
    if ar.write_fifo_fn:
        for size in (2, 4):
            entry = getattr(ar, f"tx_send{size}_entry")
            call = getattr(ar, f"tx_send{size}_bl_addr")
            delay = getattr(ar, f"tx_send{size}_delay_addr")
            a = cm.Asm(entry)
            a.emit(cm.t_push(1 << 4, lr=True))
            a.ldr_pc(0, "buf")
            a.emit(cm.t_movs_imm(1, size))
            while a.here() < call:
                a.emit(cm.t_nop())
            a.bl(ar.write_fifo_fn)
            while a.here() < delay + 4:
                a.emit(cm.t_nop())
            a.bl(spec.delay_us)
            a.emit(cm.t_pop(1 << 4, pc=True))
            a.align4()
            a.label("buf")
            a.word(ar.tx_buf_addr)
            put(entry, a.finish())
    return bytes(buf)


class StockCfnTests(unittest.TestCase):
    def test_defaults_and_names(self):
        for module, default in ((v, False), (ad, False)):
            info = module.DEVICE
            self.assertIs(common.normalize_options(info)["stock_cfn"], default)
            names = {
                common.format_out_name(info["out_name"], KEY, info, {"stock_cfn": mode, "anti_replay": ar})
                for mode in (True, False) for ar in (True, False)
            }
            self.assertEqual(len(names), 4)
            with self.assertRaisesRegex(ValueError, "sha256"):
                module.apply(fixture(module), KEY)

    def test_radio_only(self):
        for module in (v, ad):
            src = fixture(module)
            spec = module.SPEC
            allowed = {spec.sync_fn, spec.base + 0x10}
            # 仅允许已有射频钩子，不能夹带扩展菜单共用的复位、显示或参数表补丁。
            ar_patches, _ = cm.build_antireplay_patches(spec, src, KEY, {})
            ar_sites = {addr for addr, *_ in ar_patches}
            if module is v:
                ar_sites.add(0x08010CA0)
            test_spec = replace(spec, device={**spec.device, "sha256": hashlib.sha256(src).hexdigest()})
            with patch.object(module, "SPEC", test_spec), patch.object(cm, "resolve_image", return_value=""):
                for ar in (False, True):
                    for slot in (range(4) if ar and module is v else [0]):
                        opts = {"stock_cfn": True, "anti_replay": ar}
                        if module is v:
                            opts["tx_id"] = str(slot)
                        with self.subTest(device=module.DEVICE["id"], options=opts):
                            image, log = module.apply(src, KEY, opts)
                            self.assertEqual({item["addr"] for item in log}, allowed | (ar_sites if ar else set()))
                            self.assertEqual(image[0x10], 2 if ar else 1)
                            for addr, old, _, _ in spec.extra_patches:
                                start = addr - spec.base
                                if start != 0x10:
                                    self.assertEqual(image[start:start+len(old)], old, hex(addr))
                            table = (0x08016667 if module is v else 0x0800F691) - spec.base
                            self.assertEqual(image[table-12:table+16], src[table-12:table+16])
                            checks = module.verify(image, KEY, opts)
                            self.assertFalse([msg for ok, msg in checks if not ok])
                            damaged = bytearray(image)
                            damaged[0x10] = 0
                            self.assertFalse(all(ok for ok, _ in module.verify(bytes(damaged), KEY, opts)[:3]))

    def test_menu_private_table_and_version(self):
        src = fixture(v)
        spec = replace(v.SPEC, device={**v.DEVICE, "sha256": hashlib.sha256(src).hexdigest()})
        off = v._CFN_MAX - spec.base
        for ar in (True, False):
            with patch.object(v, "SPEC", spec):
                image, _ = v.apply(src, KEY, {"stock_cfn": False, "anti_replay": ar})
            self.assertEqual(image[off:off+32], src[off:off+32])
            for pool in (0x08005510, 0x0800C0D0, 0x0800EC60):
                target = struct.unpack_from("<I", image, pool - spec.base)[0] - spec.base
                self.assertEqual(image[target:target+10], src[off:off+9] + bytes([2 if ar else 1]))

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
        # 即便 CI 没有原厂文件，也要阻止菜单扩容再次覆盖共享功率常量和绘字出口。
        for module, protected, wrap, store, reg, index in (
            (v, ((0x08005130, 2), (0x080043AA, 4)), 0x08005196, 0x08005192, UC_ARM_REG_R3, 9),
            (ad, ((0x08004860, 2),), 0x080048BA, 0x080048A6, UC_ARM_REG_R1, 11),
        ):
            src = fixture(module)
            for ar in (True, False):
                opts = common.normalize_options(module.DEVICE, {"anti_replay": ar})
                patches = cm._collect_all_patches(module.SPEC, src, KEY, opts)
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
        """调用原厂旋钮入口，逐档比较当前组功率、整档缓存及相关状态，包含端点。"""
        path = Path(cm.resolve_image(module.SPEC))
        if not path.is_file():
            self.skipTest(f"缺少 {path.name}，未验证 M 档旋钮")
        src = path.read_bytes()
        h = module.SPEC.cfn_handlers
        stubs = {st: (lambda uc: None) for st in h.stubs}
        variants = [(module.apply(src, KEY, {"anti_replay": ar})[0], mode)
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
            self.skipTest("缺少 AD600BM 原厂固件，未验证设置页")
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
                    opts = {"stock_cfn": False, "anti_replay": ar, "tx_id": str(slot)}
                    image, _ = v.apply(src, KEY, opts)
                    checks = v.verify(image, KEY, opts)
                    self.assertTrue(checks)
                    self.assertFalse([msg for ok, msg in checks if not ok])
                    # 除专用引用外，包含上限表、相邻常量与频率表的整段尾部必须原样保留。
                    start = v._CFN_MAX - v.SPEC.base
                    self.assertEqual(image[start:], src[start:])

    def test_oem_menu_frames_when_available(self):
        path = Path(cm.resolve_image(v.SPEC))
        if not path.is_file():
            self.skipTest("缺少 V860N2_V2.0.bin，未验证原厂整页画面")
        src = path.read_bytes()
        variants = [v.apply(src, KEY, {"stock_cfn": True, "anti_replay": ar})[0] for ar in (False, True)]

        def frame(image, item, edit):
            mu = cm.run_uc_call(
                image, 0x08003FF0,
                ram_init={v._CFN_IDX_ADDR: bytes([item]), 0x2000042F: bytes([edit]),
                          v._SETTINGS_BASE: bytes([1, 0, 1, 0, 1, 2, 5, 37, 1])},
                stubs={0x08006278: lambda uc: None, 0x08006984: lambda uc: None},
            )
            self.assertEqual(mu.reg_read(UC_ARM_REG_PC), cm.UC_SENTINEL)
            pixels = bytes(mu.mem_read(0x200007E4, 1920))
            self.assertTrue(any(pixels))
            return pixels

        for item in range(9):
            for edit in (0, 1):
                with self.subTest(item=item, edit=edit):
                    expected = frame(src, item, edit)
                    for image in variants:
                        self.assertEqual(frame(image, item, edit), expected)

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
