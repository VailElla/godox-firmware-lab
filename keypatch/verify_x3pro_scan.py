"""X3 Pro 频道扫描回归。放好五份原厂应用后运行 python keypatch/verify_x3pro_scan.py。"""
from __future__ import annotations

import struct
import unittest
from pathlib import Path
from typing import NamedTuple

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP,
)

from devices import x3pro, x3prof, x3pron, x3proo, x3pros


class Scan(NamedTuple):
    entry: int
    tick: int
    service: int
    spi_command: int
    spi_read: int
    active: int
    state: int
    result: int
    scores: int


# 仅用于离线模拟硬件。每版从实际扫描入口执行，不预设 R7 或跳过排序。
SCANS = {
    x3pro:  Scan(0x0802F178, 0x08022CD0, 0x0802C4B4, 0x0802DC24, 0x0802E258, 0x20001D0B, 0x20001998, 0x2000196C, 0x200019A0),
    x3pros: Scan(0x0802F1F8, 0x08022C50, 0x0802C520, 0x0802DCA4, 0x0802E2D8, 0x20001D0B, 0x20001998, 0x2000196C, 0x200019A0),
    x3pron: Scan(0x0802F154, 0x08022C30, 0x0802C454, 0x0802DBF8, 0x0802E22C, 0x20001D0B, 0x20001998, 0x2000196C, 0x200019A0),
    x3prof: Scan(0x0802F194, 0x08022C48, 0x0802C4FC, 0x0802DC40, 0x0802E274, 0x20001D03, 0x20001990, 0x20001968, 0x20001998),
    x3proo: Scan(0x0802F13C, 0x08022C48, 0x0802C4A8, 0x0802DBE8, 0x0802E21C, 0x20001D0B, 0x20001998, 0x20001970, 0x200019A0),
}


def samples(reverse: bool) -> bytes:
    """CH4 每轮仅对调首尾，去掉两端各 4 项后的均值应恒为 95。"""
    raw = bytearray()
    for level in [98, 97, 96, 95] + [90] * 28:
        scores = [level] * 32
        if level == 95:
            scores[0], scores[-1] = (96, 94) if reverse else (94, 96)
        raw.extend(bytes((2 * (75 - score)) & 0xFF for score in scores) * 100)
    return bytes(raw)


def run_scan(device, image: bytes, reverse: bool) -> tuple[list[int], tuple[int, ...]]:
    spec, scan = device.SPEC, SCANS[device]
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(spec.base, 0x200000)
    uc.mem_write(spec.base, image)
    uc.mem_map(0x20000000, 0x60000)
    uc.reg_write(UC_ARM_REG_SP, 0x2005FF00)
    uc.reg_write(UC_ARM_REG_C1_C0_2, 0xF << 20)
    uc.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    uc.mem_write(scan.active - 1, b"\x01\x01")  # 上次状态、扫描使能
    uc.mem_write(scan.state, b"\x01")
    for addr in (scan.tick, scan.service, spec.strobe, spec.write_reg, spec.extras.set_ch_fn,
                 spec.gpio_write, spec.delay_us, scan.spi_command, spec.sync_fn):
        uc.mem_write(addr, bytes.fromhex("7047"))  # bx lr
    uc.mem_write(spec.gpio_read, bytes.fromhex("0020 7047"))

    # SPI 读桩逐字节消费模拟 RSSI，避免每次采样都回调 Python。
    cursor, data, stop = 0x20010000, 0x20020000, 0x20050000
    raw = samples(reverse)
    uc.mem_write(data, raw)
    uc.mem_write(cursor, struct.pack("<I", data))
    # ldr r1,=cursor / ldr r2,[r1] / ldrb r0,[r2] / adds r2,#1 / str r2,[r1] / bx lr
    uc.mem_write(scan.spi_read, bytes.fromhex("0249 0a68 1078 0132 0a60 7047") + struct.pack("<I", cursor))
    for _ in range(32 * 100):
        uc.reg_write(UC_ARM_REG_LR, stop | 1)
        uc.emu_start(scan.entry | 1, stop, count=40000)
        if uc.reg_read(UC_ARM_REG_PC) != stop:
            raise RuntimeError("扫描任务未正常返回")
    if int.from_bytes(uc.mem_read(cursor, 4), "little") != data + len(raw):
        raise RuntimeError("扫描采样总数不符")
    channels = [idx + 1 for idx in uc.mem_read(scan.result, 8)]
    return channels, struct.unpack("<32H", uc.mem_read(scan.scores, 64))


class ScanTest(unittest.TestCase):
    def test_order_independence(self):
        for device in SCANS:
            with self.subTest(model=device.SPEC.model):
                stock = (Path(__file__).resolve().parents[1] / device.SPEC.image).read_bytes()
                patched, _ = device.apply(stock, 0xD798)
                expected = run_scan(device, stock, False)
                self.assertEqual(expected[0][:3], [1, 2, 3])
                self.assertEqual(expected[1], (90,) * 28 + (95, 96, 97, 98))
                wrong_channels, wrong_scores = run_scan(device, stock, True)
                self.assertEqual(wrong_channels[:3], [4, 1, 2])
                self.assertEqual(wrong_scores[-4:], (96, 97, 98, 98))
                for reverse in (False, True):
                    self.assertEqual(run_scan(device, patched, reverse), expected)
                if device is x3pros:
                    legacy, _ = device.apply(stock, 0xD798, options={"mode": "id99"})
                    self.assertEqual(run_scan(device, legacy, True), expected)


if __name__ == "__main__":
    unittest.main()
