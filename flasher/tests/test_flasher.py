# -*- coding: utf-8 -*-
"""Godox G1 / G2 / G3 统一刷固件工具全协议仿真与端到端测试套件。

使用严格逐字节核对的虚拟 Bootloader 硬件仿真器（MockG1XmegaDevice /
MockG2Stm32DfuSeDevice / MockG3HidDevice）对真实原厂固件执行完整刷写 +
回读校验 + 安全防误刷拦截 + CLI + Studio HTTP API 集成测试。
"""
from __future__ import annotations

import io
import json
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from flasher.auto_match import infer_catalog_g3_is_v2  # noqa: E402
from flasher.engine import FlasherManager, flash_firmware  # noqa: E402
from flasher.firmware_probe import (  # noqa: E402
    G3_CONTAINER_MAGIC,
    check_compatibility,
    inspect_firmware,
    pack_g3_v2_container,
    unpack_g3_v2_container,
)
from flasher.godox_flash import main as cli_main  # noqa: E402
from flasher.proto_g1 import ATMEL_XMEGA_FOOTER, build_xmega_flash_packet  # noqa: E402
from flasher.proto_g2 import parse_dfuse_memory_layout  # noqa: E402
from flasher.proto_g3 import (  # noqa: E402
    G3_BLOCK_SIZE,
    G3_CMD_BLOCK_LEGACY,
    G3_CMD_BLOCK_V2,
    G3_CMD_PREPARE,
    G3_CMD_PROBE,
    G3_CMD_START,
    G3_RESP_PROBE_V2,
    build_g3_frame,
    parse_g3_response,
    probe_g3_device,
)
from flasher.usb_transport import (  # noqa: E402
    DeviceInfo,
    DfuControlTransport,
    HidTransport,
    TransportError,
)


# =========================================================================== #
# 1. 硬件级 Mock Bootloader 仿真器（逐字节验证协议帧）
# =========================================================================== #


class MockG1XmegaDevice(DfuControlTransport):
    """严格仿真 ATxmega128B1 / ATxmega128A1U USB DFU Bootloader（FLIP v2）。"""

    def __init__(self, flash_size: int = 0x20000):
        self.flash = bytearray(b"\xAA" * flash_size)
        self.erased = False
        self.selected_unit: int | None = None
        self.current_page = 0
        self.state = 2  # dfuIDLE
        self.status = 0
        self.erase_busy_polls = 0
        self.read_range: tuple[int, int] | None = None
        self.app_started = False
        self.zero_dnload_after_start = False

    def control_out(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        data: bytes = b"", *, timeout_ms: int = 5000,
    ) -> int:
        assert bm_request_type == 0x21
        if b_request == 4:  # CLRSTATUS
            self.status = 0
            self.state = 2
            return 0
        if b_request == 6:  # ABORT
            self.state = 2
            return 0
        assert b_request == 1, f"未预期 OUT 请求: {b_request}"

        if len(data) == 0:
            if self.app_started:
                self.zero_dnload_after_start = True
                # 模拟真实芯片复位断开 USB
                raise TransportError("device reset after start_app")
            return 0

        cmd = data[0]
        if cmd == 0x06 and len(data) == 4 and data[1] == 0x03 and data[2] == 0x00:
            # SELECT_MEMORY_UNIT
            self.selected_unit = data[3]
            self.state = 5
            return len(data)

        if cmd == 0x06 and len(data) == 5 and data[1] == 0x03 and data[2] == 0x01:
            # XMEGA 5B SELECT_PAGE
            self.current_page = (data[3] << 8) | data[4]
            self.state = 5
            return len(data)

        if cmd == 0x04 and data == bytes([0x04, 0x00, 0xFF]):
            # CHIP ERASE
            self.flash[:] = b"\xFF" * len(self.flash)
            self.erased = True
            self.erase_busy_polls = 2  # 模拟 2 次擦除忙 (status=9, state=4)
            self.state = 4
            self.status = 9
            return len(data)

        if cmd == 0x04 and data == bytes([0x04, 0x03, 0x01, 0x00, 0x00]):
            # START_APP
            self.app_started = True
            self.state = 5
            return len(data)

        if cmd == 0x01:
            # PROGRAM: 严格检验 XMEGA 动态对齐 header + payload + 16B Footer
            assert self.erased, "擦除前尝试写入 G1 Flash"
            assert self.selected_unit == 0, "未先选 Flash unit 0"
            assert data[1] == 0x00, f"XMEGA header[1] 必须为 0x00，实际 {data[1]:#x}"
            start_16 = (data[2] << 8) | data[3]
            end_16 = (data[4] << 8) | data[5]
            assert end_16 >= start_16
            chunk_len = end_16 - start_16 + 1
            hdr_len = 0x40 + (start_16 & 0x3F)
            assert len(data) == hdr_len + chunk_len + 16, (
                f"写包总长不符: {len(data)} != {hdr_len}+{chunk_len}+16"
            )
            assert data[6:hdr_len] == b"\x00" * (hdr_len - 6), "header 填充必须全 0"
            assert data[-16:] == ATMEL_XMEGA_FOOTER, f"Footer 不匹配: {data[-16:].hex()}"
            payload = data[hdr_len : hdr_len + chunk_len]
            abs_addr = (self.current_page << 16) + start_16
            self.flash[abs_addr : abs_addr + chunk_len] = payload
            self.state = 5
            self.status = 0
            return len(data)

        if cmd == 0x03 and len(data) == 6 and data[1] == 0x00:
            # READ_MEMORY
            start_16 = (data[2] << 8) | data[3]
            end_16 = (data[4] << 8) | data[5]
            self.read_range = ((self.current_page << 16) + start_16, end_16 - start_16 + 1)
            self.state = 5
            return len(data)

        raise AssertionError(f"未识别 G1 命令包: {data[:16].hex()}")

    def control_in(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        length: int, *, timeout_ms: int = 5000,
    ) -> bytes:
        assert bm_request_type == 0xA1
        if b_request == 3:  # GETSTATUS
            if self.erase_busy_polls > 0:
                self.erase_busy_polls -= 1
                if self.erase_busy_polls == 0:
                    self.status = 0
                    self.state = 2
                    return bytes([0, 1, 0, 0, 2, 0])
                return bytes([9, 1, 0, 0, 4, 0])
            return bytes([self.status, 1, 0, 0, self.state, 0])
        if b_request == 2:  # UPLOAD
            assert self.read_range is not None
            addr, rlen = self.read_range
            assert rlen == length
            return bytes(self.flash[addr : addr + length])
        raise AssertionError(f"未预期 IN 请求: {b_request}")

    def close(self) -> None:
        pass


class MockG2Stm32DfuSeDevice(DfuControlTransport):
    """严格仿真 STM32 ROM Bootloader (ST DfuSe v1.1a)。"""

    def __init__(
        self,
        layout: str = "@Internal Flash  /0x08000000/64*002Kg",
        transfer_size: int = 2048,
    ):
        self.layout_str = layout
        self.sectors = parse_dfuse_memory_layout(layout)
        self.transfer_size = transfer_size
        self.flash_base = self.sectors[0].start
        self.flash_end = self.sectors[-1].end
        self.flash = bytearray(b"\x55" * (self.flash_end - self.flash_base))
        self.erased_sectors: set[int] = set()
        self.addr_ptr = self.flash_base
        self.state = 2  # dfuIDLE
        self.status = 0
        self.busy_once = False
        self.left_dfu = False
        self.leave_addr: int | None = None

    def get_string_descriptor(self, index: int, lang_id: int = 0x0409) -> str:
        return self.layout_str if index == 4 else ""

    def get_dfu_transfer_size(self) -> int:
        return self.transfer_size

    def control_out(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        data: bytes = b"", *, timeout_ms: int = 5000,
    ) -> int:
        assert bm_request_type == 0x21
        if b_request == 4:  # CLRSTATUS
            self.status = 0
            self.state = 2
            return 0
        if b_request == 6:  # ABORT
            self.state = 2
            return 0
        assert b_request == 1, f"未预期 G2 OUT: {b_request}"

        if w_value == 0:
            if len(data) == 0:
                # Leave DFU
                self.left_dfu = True
                self.leave_addr = self.addr_ptr
                self.state = 7  # dfuMANIFEST
                return 0
            cmd = data[0]
            if cmd == 0x21 and len(data) == 5:
                self.addr_ptr = struct.unpack_from("<I", data, 1)[0]
                self.busy_once = True
                return len(data)
            if cmd == 0x41 and len(data) == 5:
                sec_addr = struct.unpack_from("<I", data, 1)[0]
                sec = next((s for s in self.sectors if s.start == sec_addr), None)
                assert sec is not None, f"擦除地址 0x{sec_addr:08X} 非合法扇区起点"
                off = sec.start - self.flash_base
                self.flash[off : off + sec.size] = b"\xFF" * sec.size
                self.erased_sectors.add(sec.start)
                self.busy_once = True
                return len(data)
            raise AssertionError(f"未识别 DfuSe 特殊命令: {data.hex()}")

        assert w_value >= 2, f"数据块 wValue 必须 >= 2，实际 {w_value}"
        write_addr = self.addr_ptr + (w_value - 2) * self.transfer_size
        # 验证所写区间覆盖的每个扇区都已先擦除
        for s in self.sectors:
            if s.start < write_addr + len(data) and s.end > write_addr:
                assert s.start in self.erased_sectors, f"写入前未擦除扇区 0x{s.start:08X}"
        off = write_addr - self.flash_base
        self.flash[off : off + len(data)] = data
        self.busy_once = True
        return len(data)

    def control_in(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        length: int, *, timeout_ms: int = 5000,
    ) -> bytes:
        # 仿真标准 USB GET_DESCRIPTOR (Configuration + Interface iInterface=4 + DFU Functional wTransferSize)
        if bm_request_type == 0x80 and b_request == 0x06 and (w_value >> 8) == 0x02:
            cfg = (
                bytes([9, 0x02, 27, 0, 1, 1, 0, 0x80, 50])
                + bytes([9, 0x04, 0, 0, 0, 0xFE, 0x01, 0x02, 4])
                + struct.pack("<BBBH H H".replace(" ", ""), 9, 0x21, 0x0B, 255, self.transfer_size, 0x011A)
            )
            return cfg[:length]
        assert bm_request_type == 0xA1
        if b_request == 3:  # GETSTATUS
            if self.left_dfu:
                raise TransportError("STM32 jumped to application")
            if self.busy_once:
                self.busy_once = False
                self.state = 5  # 下一次查询进入 dfuDNLOAD_IDLE
                return bytes([0, 1, 0, 0, 4, 0])  # dfuDNBUSY, poll=1ms
            return bytes([self.status, 1, 0, 0, self.state, 0])
        if b_request == 2:  # UPLOAD
            assert w_value >= 2
            read_addr = self.addr_ptr + (w_value - 2) * self.transfer_size
            off = read_addr - self.flash_base
            return bytes(self.flash[off : off + length])
        raise AssertionError(f"未预期 G2 IN: {b_request}")

    def close(self) -> None:
        pass


class MockG3HidDevice(HidTransport):
    """严格仿真 Godox G3 Legacy 与 G3 V2.0 USB HID IAP Bootloader。"""

    def __init__(self, *, v2_mode: bool = False, device_id: str = ""):
        self.v2_mode = v2_mode
        self.device_id = device_id
        self._rx_queue: list[bytes] = []
        self.probe_count = 0
        self.saw_presync_zero = False
        self.prepared = False
        self.started = False
        self.blocks: dict[int, bytes] = {}
        self._pending_block_idx: int | None = None
        self._pending_block_sum: int | None = None
        self._pending_buf = bytearray()

    def _enqueue_resp(self, cmd: int, payload: bytes = b"") -> None:
        # 设备返回 64B 帧（或 65B 带 0x00 ReportID，两种交替覆盖测试兼容性）
        frame65 = build_g3_frame(cmd, payload)
        self._rx_queue.append(frame65[1:] if (len(self.blocks) % 2 == 0) else frame65)

    def write_report(self, data: bytes) -> int:
        assert len(data) == 65, f"G3 输出报告必须恰好 65B，实际 {len(data)}"
        assert data[0] == 0x00, "ReportID 必须为 0x00"

        # 接收块内 16×64B 数据分片
        if self._pending_block_idx is not None:
            self._pending_buf.extend(data[1:65])
            if len(self._pending_buf) == G3_BLOCK_SIZE:
                actual_sum = sum(self._pending_buf) & 0xFFFFFFFF
                assert actual_sum == self._pending_block_sum, (
                    f"第 {self._pending_block_idx} 块校验和不符: "
                    f"头=0x{self._pending_block_sum:08X}, 实算=0x{actual_sum:08X}"
                )
                self.blocks[self._pending_block_idx] = bytes(self._pending_buf)
                self._pending_block_idx = None
                self._pending_block_sum = None
                self._pending_buf.clear()
                self._enqueue_resp(0x09 if self.v2_mode else 0x05)
            return 65

        # 全 0 预同步报告
        if data == bytes(65):
            self.saw_presync_zero = True
            return 65

        parsed = parse_g3_response(data)
        assert parsed is not None, f"收到无效 G3 命令帧: {data[:16].hex()}"
        cmd, payload = parsed

        if cmd == G3_CMD_PROBE:
            self.probe_count += 1
            if self.v2_mode:
                id_bytes = self.device_id.encode("utf-8")[:31] + b"\x00"
                self._enqueue_resp(G3_RESP_PROBE_V2, id_bytes)
            return 65

        if cmd == G3_CMD_PREPARE:
            assert self.saw_presync_zero, "发送 cmd=0x00 前缺少 65B 全 0 预同步包"
            self.prepared = True
            self._enqueue_resp(0x01)
            return 65

        if cmd == G3_CMD_START:
            assert self.prepared, "发送 cmd=0x02 前未执行 cmd=0x00"
            self.started = True
            self._enqueue_resp(0x03)
            return 65

        assert self.started, "发送数据块前未执行 cmd=0x02"
        if self.v2_mode:
            assert cmd == G3_CMD_BLOCK_V2, f"V2.0 块头 cmd 应为 0x08，实际 0x{cmd:02X}"
            blk_idx, blk_sum = struct.unpack_from(">II", payload, 0)
        else:
            assert (cmd & 0x0F) == G3_CMD_BLOCK_LEGACY, f"Legacy 块头低 4 位应为 4，实际 0x{cmd:02X}"
            hi = (cmd & 0xF0) << 4
            blk_idx = hi | payload[0]
            blk_sum = struct.unpack_from(">I", payload, 1)[0]

        self._pending_block_idx = blk_idx
        self._pending_block_sum = blk_sum
        self._pending_buf.clear()
        return 65

    def read_report(self, timeout_ms: int = 1000) -> bytes:
        if self._rx_queue:
            return self._rx_queue.pop(0)
        return b""

    def reconstructed_flash(self, payload_len: int) -> bytes:
        nblocks = (payload_len + G3_BLOCK_SIZE - 1) // G3_BLOCK_SIZE
        buf = bytearray()
        for i in range(nblocks):
            buf.extend(self.blocks[i])
        # 核对尾部 EOF 填充字节全为 0xFF
        tail = buf[payload_len:]
        assert tail == b"\xFF" * len(tail), "最后一块超出 payload 的填充必须全 0xFF"
        return bytes(buf[:payload_len])

    def close(self) -> None:
        pass


# =========================================================================== #
# 2. 单元测试用例
# =========================================================================== #


def _find_sample(pattern: str) -> Path:
    for root in (REPO / "devices", REPO / "work" / "godox_official_fw" / "extracted"):
        if not root.exists():
            continue
        hits = sorted(root.rglob(pattern))
        if hits:
            return hits[0]
    raise unittest.SkipTest(f"原厂固件样本未就位（CI 仓库不含厂商固件），跳过: {pattern}")


class TestFirmwareProbeAndSafety(unittest.TestCase):
    """测试四类固件识别、ZIP 解包、V2.0 容器往返及跨代防误刷拦截。"""

    def test_inspect_all_four_real_formats(self) -> None:
        fri_fw = inspect_firmware(_find_sample("AD360IIC*.fri"))
        self.assertTrue(fri_fw.valid)
        self.assertEqual(fri_fw.protocol, "G1")
        self.assertEqual(fri_fw.format_id, "G1_FRI")
        self.assertIn(fri_fw.expected_pid, (0x2FEA, 0x2FED))

        dfu_fw = inspect_firmware(_find_sample("AD200*.dfu"))
        self.assertTrue(dfu_fw.valid)
        self.assertEqual(dfu_fw.protocol, "G2")
        self.assertEqual(dfu_fw.format_id, "G2_DFU")
        self.assertEqual(dfu_fw.expected_vid, 0x0483)
        self.assertEqual(dfu_fw.expected_pid, 0xDF11)

        raw_fw = inspect_firmware(_find_sample("AD100pro*.bin"))
        self.assertTrue(raw_fw.valid)
        self.assertEqual(raw_fw.protocol, "G3")
        self.assertEqual(raw_fw.format_id, "G3_RAW_BIN")
        self.assertTrue(raw_fw.arm_vector_ok)

        v2_fw = inspect_firmware(_find_sample("iT30ProC*.bin"))
        self.assertTrue(v2_fw.valid)
        self.assertEqual(v2_fw.protocol, "G3")
        self.assertEqual(v2_fw.format_id, "G3_CONTAINER")
        self.assertTrue(v2_fw.g3_is_v2_container)
        self.assertIn("iT30ProC", v2_fw.g3_container_name)

    def test_zip_auto_extract_and_v2_roundtrip(self) -> None:
        raw_fw = inspect_firmware(_find_sample("AD100pro*.bin"))
        packed = pack_g3_v2_container(raw_fw.payload, "AD100Pro_V1.2.bin")
        unpacked = unpack_g3_v2_container(packed)
        assert unpacked is not None
        self.assertEqual(unpacked["payload"], raw_fw.payload)
        self.assertEqual(unpacked["name"], "AD100Pro_V1.2.bin")

        # 装进 ZIP 测自动提取
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("readme.txt", "test")
            zf.writestr("sub/AD100Pro_V1.2_v2.bin", packed)
        fw_from_zip = inspect_firmware(zbuf.getvalue(), filename="AD100Pro_V1.2.zip")
        self.assertTrue(fw_from_zip.valid)
        self.assertTrue(fw_from_zip.from_zip)
        self.assertEqual(fw_from_zip.format_id, "G3_CONTAINER")
        self.assertEqual(fw_from_zip.payload, raw_fw.payload)

    def test_sony_model_hints_and_it30pro_s_dry_run(self) -> None:
        payload = b"\x00\x00\x02\x20\x01\x01\x00\x08" + bytes(56)
        for filename, expected in (
            ("V100S_V1.06.bin", "V100S"),
            ("V860IIIS_V1.1_key6B21.bin", "V860IIIS"),
            ("X3pro_S_v1.11_app.bin", "X3pro_S"),
            ("X2T-S_Z01_V1.4_key6B21.bin", "X2T-S_Z01"),
        ):
            with self.subTest(filename=filename):
                self.assertEqual(inspect_firmware(payload, filename=filename).model_hint, expected)

        embedded = "iT30ProSiT30SV480S_V1.07.bin"
        packed = pack_g3_v2_container(payload, embedded)
        fw = inspect_firmware(packed, filename="iT30ProS_V9.1.2_key6B21.bin")
        self.assertEqual(fw.g3_container_name, embedded)
        self.assertEqual(fw.model_hint, "iT30ProS")
        for device_id in ("iT30ProS", "iT30ProC", "V480S"):
            dev = DeviceInfo("mock", "G3", 0x0483, 0x572B, "mock", "mock://g3", "G3 V2",
                             g3_v2=True, g3_device_id=device_id)
            self.assertEqual(check_compatibility(fw, dev)["compatible"], device_id == "iT30ProS")
        with tempfile.TemporaryDirectory() as tmp, patch("flasher.godox_flash.scan_devices", return_value=[]):
            path = Path(tmp) / fw.filename
            path.write_bytes(packed)
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli_main(["flash", str(path), "--dry-run"]), 0)
            self.assertNotIn("已刷入", output.getvalue())

    def test_g3_tagged_rf_version_keeps_the_exact_model(self):
        name = "AD100ProII_RF433V1_07_key6B21_s123abc78_container.bin"
        fw = inspect_firmware(pack_g3_v2_container(bytes(64), name), filename=name)
        self.assertEqual(fw.model_hint, "AD100ProII")
        for model in ("AD100ProII", "AD100Pro", "AD100"):
            dev = DeviceInfo("mock", "G3", 0x0483, 0x572B, "mock", "p", "G3",
                             g3_v2=True, g3_device_id=model)
            self.assertEqual(check_compatibility(fw, dev)["compatible"], model == "AD100ProII")

    def test_dry_run_requires_target_when_multiple_g3_devices_are_attached(self) -> None:
        devices = [
            DeviceInfo(name, "G3", 0x0483, 0x572B, "mock", "mock://" + name, name)
            for name in ("x3pros", "x2ts")
        ]
        with tempfile.TemporaryDirectory() as tmp, patch("flasher.godox_flash.scan_devices", return_value=devices):
            path = Path(tmp) / "X2T-S_Z01_V1.4.bin"
            path.write_bytes(struct.pack("<II", 0x20020000, 0x08000101) + bytes(512))
            args = ["flash", str(path), "--dry-run"]
            with redirect_stdout(io.StringIO()) as output, patch("flasher.godox_flash.flash_firmware") as flash:
                self.assertEqual(cli_main(args), 1)
                self.assertIn("--device", output.getvalue())
                flash.assert_not_called()
                flash.return_value = {"dry_run": True, "bytes_written": 520, "elapsed_sec": 0.1}
                self.assertEqual(cli_main([*args, "--device", "x2ts"]), 0)
                self.assertIs(flash.call_args.args[1], devices[1])
                self.assertTrue(flash.call_args.kwargs["dry_run"])

    def test_catalog_rechecks_replaced_g3_image_even_with_preserved_time_and_size(self) -> None:
        payload = struct.pack("<II", 0x20020000, 0x08000101) + bytes(512)
        packed = pack_g3_v2_container(payload, "iT30ProS_V1.07.bin")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "iT30ProS_V1.07.bin"
            row = {"firmware": {"path_abs": str(path)}}
            path.write_bytes(payload.ljust(len(packed), b"\x00"))
            stamp = path.stat().st_mtime_ns
            self.assertIs(infer_catalog_g3_is_v2(row), False)
            replacement = path.with_suffix(".tmp")
            replacement.write_bytes(packed)
            os.utime(replacement, ns=(stamp, stamp))
            os.replace(replacement, path)
            self.assertIs(infer_catalog_g3_is_v2(row), True)

    def test_x3pro_vector_layout_and_application_base(self) -> None:
        payload = struct.pack("<IIII", 0x20270000, 0x0803139D, 0x0803022D, 0x08030231)
        payload = payload.ljust(0x12000, b"\x00")
        for data in (payload, pack_g3_v2_container(payload, "X3ProS_V1.11.bin")):
            info = inspect_firmware(data)
            self.assertTrue(info.arm_vector_ok)
            self.assertEqual(info.base_addr, 0x08020000)
        # 相同的 SP 不能单独作为判据。
        self.assertFalse(inspect_firmware(payload[:128]).arm_vector_ok)
        self.assertFalse(inspect_firmware(payload[:8] + b"\x00" * 8 + payload[16:]).arm_vector_ok)

    def test_bad_g3_container_cannot_be_repacked(self) -> None:
        import container

        name = "iT30ProS_V1.07.bin"
        with self.assertRaises(ValueError):
            pack_g3_v2_container(b"", name)
        with self.assertRaises(ValueError):
            container.build(b"", name)
        packed = pack_g3_v2_container(b"firmware", name)
        bad = b"\xff" + packed[1:]
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            src = Path(tmp) / name
            dst = Path(tmp) / "output.bin"
            for data in (b"", bad, packed[-8:]):
                src.write_bytes(data)
                self.assertFalse(inspect_firmware(src).valid)
                self.assertNotEqual(cli_main(["pack-v2", str(src), str(dst)]), 0)
                self.assertFalse(dst.exists())
            renamed = Path(tmp) / "renamed.bin"
            renamed.write_bytes(packed)
            self.assertEqual(cli_main(["pack-v2", str(renamed), str(dst)]), 0)
            self.assertEqual(dst.read_bytes(), packed)

    def test_zip_requires_one_unambiguous_firmware(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name in ("__MACOSX/._X2T-S_V1.4.bin", "sub/._X2T-S_V1.4.bin"):
                zf.writestr(name, bytes(256))
            zf.writestr("Z01/X2T-S_V1.4.bin", bytes(64))
        fw = inspect_firmware(buf.getvalue(), filename="single.zip")
        self.assertEqual(fw.zip_member, "Z01/X2T-S_V1.4.bin")
        with zipfile.ZipFile(buf, "a") as zf:
            zf.writestr("standard/X2T-S_V1.4.bin", bytes(128))
        with self.assertRaisesRegex(ValueError, "2 .*固件"):
            inspect_firmware(buf.getvalue(), filename="all.zip")
        with self.assertRaises(ValueError):
            inspect_firmware(b"invalid archive", filename="broken.zip")
        with tempfile.TemporaryDirectory() as tmp, patch("flasher.godox_flash.scan_devices") as scan:
            path = Path(tmp) / "all.zip"
            path.write_bytes(buf.getvalue())
            with redirect_stderr(io.StringIO()) as error:
                self.assertNotEqual(cli_main(["flash", str(path), "--dry-run"]), 0)
            self.assertIn("解压", error.getvalue())
            scan.assert_not_called()

    def test_corrupted_containers_rejected(self) -> None:
        # 破坏 G3 V2.0 容器 MD5
        v2_raw = bytearray(_find_sample("iT30ProC*.bin").read_bytes())
        v2_raw[100] ^= 0xFF
        bad_v2 = inspect_firmware(bytes(v2_raw), filename="bad_v2.bin")
        self.assertFalse(bad_v2.valid)
        self.assertTrue(any("MD5" in e for e in bad_v2.errors))

        # 破坏 G2 DFU CRC32
        dfu_raw = bytearray(_find_sample("AD200*.dfu").read_bytes())
        dfu_raw[300] ^= 0xFF
        bad_dfu = inspect_firmware(bytes(dfu_raw), filename="bad.dfu")
        self.assertFalse(bad_dfu.valid)

        # 破坏 G1 FRI MD5
        fri_raw = bytearray(_find_sample("AD360IIC*.fri").read_bytes())
        fri_raw[100] ^= 0xFF
        bad_fri = inspect_firmware(bytes(fri_raw), filename="bad.fri")
        self.assertFalse(bad_fri.valid)

    def test_cross_generation_always_blocked_even_with_force(self) -> None:
        fri_fw = inspect_firmware(_find_sample("AD360IIC*.fri"))
        dfu_fw = inspect_firmware(_find_sample("AD200*.dfu"))
        g3_fw = inspect_firmware(_find_sample("AD100pro*.bin"))

        g1_dev = DeviceInfo("g1:0", "G1", 0x03EB, 0x2FEA, "libusb0", "p", "G1")
        g2_dev = DeviceInfo("g2:0", "G2", 0x0483, 0xDF11, "sttub30", "p", "G2")
        g3_dev = DeviceInfo("g3:0", "G3", 0x0483, 0x572B, "win_hid", "p", "G3")

        for fw, dev in ((fri_fw, g2_dev), (fri_fw, g3_dev), (dfu_fw, g1_dev), (dfu_fw, g3_dev), (g3_fw, g1_dev), (g3_fw, g2_dev)):
            c = check_compatibility(fw, dev, force=True)
            self.assertFalse(c["compatible"], f"跨代 {fw.protocol}->{dev.protocol} 必须被强制拦截")

    def test_g3_v2_device_id_mismatch_blocked_unless_forced(self) -> None:
        v2_fw = inspect_firmware(_find_sample("iT30ProC*.bin"))
        wrong_dev = DeviceInfo("g3:0", "G3", 0x0483, 0x572B, "win_hid", "p", "V2", g3_v2=True, g3_device_id="V480C")
        self.assertFalse(check_compatibility(v2_fw, wrong_dev, force=False)["compatible"])
        self.assertTrue(check_compatibility(v2_fw, wrong_dev, force=True)["compatible"])


class TestFullProtocolHardwareSimulation(unittest.TestCase):
    """用真实原厂固件在硬件级 Mock Bootloader 上执行端到端刷写与逐字节验证。"""

    def test_g1_real_fri_flash_and_verify_both_arch(self) -> None:
        # 挑一个 >64KB (跨页!) 的真实 G1 固件和一个 <=64KB 的真实 G1 固件
        all_fris = sorted((REPO / "devices").rglob("*.fri"))
        if not all_fris:
            self.skipTest("原厂 G1 .fri 固件未就位（CI 仓库不含厂商固件），跳过真实样本仿真")
        arch0 = None
        arch1 = None
        for p in all_fris:
            fw = inspect_firmware(p)
            if fw.g1_arch_flag == 0 and fw.payload_size > 65536 and arch0 is None:
                arch0 = fw
            if fw.g1_arch_flag == 1 and arch1 is None:
                arch1 = fw
            if arch0 and arch1:
                break
        self.assertIsNotNone(arch0, "缺少跨 64KB 页的 G1 arch_flag=0 样本")
        self.assertIsNotNone(arch1, "缺少 G1 arch_flag=1 样本")

        for fw in (arch0, arch1):
            assert fw is not None
            mock_hw = MockG1XmegaDevice(flash_size=0x20000)
            dev = DeviceInfo(
                "g1:0", "G1", fw.expected_vid or 0x03EB, fw.expected_pid or 0x2FED,
                "mock", "mock://g1", fw.target_mcu,
            )
            res = flash_firmware(fw, dev, verify=True, transport=mock_hw)
            self.assertEqual(res["bytes_written"], fw.payload_size)
            self.assertEqual(res["verified"], fw.payload_size)
            self.assertTrue(mock_hw.erased)
            self.assertTrue(mock_hw.app_started)
            self.assertTrue(mock_hw.zero_dnload_after_start)
            base = fw.base_addr or 0
            self.assertEqual(bytes(mock_hw.flash[base : base + fw.payload_size]), fw.payload)

    def test_g2_real_dfu_flash_and_verify(self) -> None:
        dfu_fw = inspect_firmware(_find_sample("AD200*.dfu"))
        mock_hw = MockG2Stm32DfuSeDevice(
            layout="@Internal Flash  /0x08000000/64*002Kg",
            transfer_size=2048,
        )
        dev = DeviceInfo("g2:0", "G2", 0x0483, 0xDF11, "mock", "mock://g2", "STM32 DFU")
        res = flash_firmware(dfu_fw, dev, verify=True, transport=mock_hw)
        self.assertEqual(res["bytes_written"], dfu_fw.payload_size)
        self.assertEqual(res["verified"], dfu_fw.payload_size)
        self.assertTrue(mock_hw.left_dfu)
        self.assertEqual(mock_hw.leave_addr, dfu_fw.base_addr)
        el = dfu_fw.g2_targets[0]["elements"][0]
        off = el["address"] - mock_hw.flash_base
        self.assertEqual(bytes(mock_hw.flash[off : off + el["size"]]), el["data"])

    def test_g2_f4_mixed_sector_layout_parser(self) -> None:
        secs = parse_dfuse_memory_layout("@Internal Flash  /0x08000000/04*016Kg,01*064Kg,07*128Kg")
        self.assertEqual(len(secs), 12)
        self.assertEqual(secs[0].start, 0x08000000)
        self.assertEqual(secs[0].size, 16 * 1024)
        self.assertEqual(secs[4].start, 0x08010000)
        self.assertEqual(secs[4].size, 64 * 1024)
        self.assertEqual(secs[5].start, 0x08020000)
        self.assertEqual(secs[5].size, 128 * 1024)

    def test_g3_legacy_small_and_large_over_255_blocks(self) -> None:
        # 1) 小镜像（<=255 块）：AD100Pro (~50KB, 50 blocks)
        small_fw = inspect_firmware(_find_sample("AD100pro*.bin"))
        mock_small = MockG3HidDevice(v2_mode=False)
        dev_legacy = DeviceInfo("g3:0", "G3", 0x0483, 0x572B, "mock", "mock://g3", "G3 Legacy", g3_v2=False)
        res1 = flash_firmware(small_fw, dev_legacy, transport=mock_small)
        self.assertEqual(res1["bytes_written"], small_fw.payload_size)
        self.assertEqual(mock_small.reconstructed_flash(small_fw.payload_size), small_fw.payload)

        # 2) 大镜像（>255 块，测试高 4 位块号编码 `0x04 | ((idx>>4)&0xF0)`）：X3 (~1MB, ~1000 blocks)
        big_fw = inspect_firmware(_find_sample("X3*app*.bin"))
        self.assertGreater(big_fw.payload_size, 256 * 1024)
        mock_big = MockG3HidDevice(v2_mode=False)
        res2 = flash_firmware(big_fw, dev_legacy, transport=mock_big)
        self.assertEqual(res2["bytes_written"], big_fw.payload_size)
        self.assertEqual(mock_big.reconstructed_flash(big_fw.payload_size), big_fw.payload)

    def test_g3_v2_probe_and_container_flash(self) -> None:
        v2_fw = inspect_firmware(_find_sample("iT30ProC*.bin"))
        mock_v2 = MockG3HidDevice(v2_mode=True, device_id="iT30ProC")

        # 测试 A0 握手自动识别 V2.0 与 device_id
        is_v2, dev_id = probe_g3_device(mock_v2, timeout_ms=100)
        self.assertTrue(is_v2)
        self.assertEqual(dev_id, "iT30ProC")
        self.assertEqual(mock_v2.probe_count, 2)

        dev_v2 = DeviceInfo(
            "g3:0", "G3", 0x0483, 0x572B, "mock", "mock://g3v2", "G3 V2",
            g3_v2=True, g3_device_id="iT30ProC",
        )
        res = flash_firmware(v2_fw, dev_v2, transport=mock_v2)
        self.assertEqual(res["bytes_written"], v2_fw.payload_size)
        # 确认只写了净 payload，尾部容器魔数与 MD5 未写入 Flash
        flashed = mock_v2.reconstructed_flash(v2_fw.payload_size)
        self.assertEqual(flashed, v2_fw.payload)
        self.assertFalse(flashed.endswith(G3_CONTAINER_MAGIC))

    def test_g3_v2_slow_erase_ack_and_cancel_and_unparsed_hint(self) -> None:
        from flasher.proto_g3 import G3Flasher, G3ProtocolError

        class _SlowEraseTransport(HidTransport):
            def __init__(self, *, mode: str):
                self.mode = mode
                self.reads = 0
                self.rx_queue: list[bytes] = []

            def write_report(self, data: bytes) -> int:
                if any(data) and data[1] == 0xAA and data[2] == 0x55:
                    cmd = data[3]
                    if cmd == G3_CMD_PROBE:
                        self.rx_queue.append(build_g3_frame(G3_RESP_PROBE_V2, b"iT30ProS".ljust(32, b"\x00")))
                    elif cmd == G3_CMD_PREPARE and self.mode == "slow_ok":
                        # 模拟 3 次空读 + 1 个残留 A1 + 最终有效 ACK
                        self.rx_queue.extend([
                            b"", b"", b"",
                            build_g3_frame(G3_RESP_PROBE_V2, b"iT30ProS".ljust(32, b"\x00")),
                            build_g3_frame(G3_CMD_PREPARE, b"\x01"),
                        ])
                    elif cmd == G3_CMD_PREPARE and self.mode == "unparsed":
                        self.rx_queue.append(b"\x00\xDE\xAD\xBE\xEF" + b"\x00" * 60)
                return len(data)

            def read_report(self, timeout_ms: int = 1000) -> bytes:
                self.reads += 1
                if self.rx_queue:
                    return self.rx_queue.pop(0)
                time.sleep(0.01)
                return b""

            def close(self) -> None:
                pass

        # 1) 多次空读 + 残留 A1 后到达 ACK 必须成功
        t_ok = _SlowEraseTransport(mode="slow_ok")
        fl_ok = G3Flasher(t_ok)
        t_ok.write_report(build_g3_frame(G3_CMD_PREPARE))
        rcmd, rpay = fl_ok._wait_ack("准备/擦除 (cmd=0x00)", timeout_sec=1.0, poll_ms=50)
        self.assertEqual(rcmd, G3_CMD_PREPARE)
        self.assertEqual(rpay[0], 1)

        # 2) 非标准回包超时必须输出十六进制前缀诊断提示
        t_bad = _SlowEraseTransport(mode="unparsed")
        fl_bad = G3Flasher(t_bad)
        t_bad.write_report(build_g3_frame(G3_CMD_PREPARE))
        with self.assertRaises(G3ProtocolError) as ctx:
            fl_bad._wait_ack("准备/擦除 (cmd=0x00)", timeout_sec=0.06, poll_ms=20)
        self.assertIn("00deadbeef", str(ctx.exception))

        # 3) 擦除等待期间取消应立即中止
        t_cancel = _SlowEraseTransport(mode="cancel")
        fl_cancel = G3Flasher(t_cancel)
        with self.assertRaises(G3ProtocolError) as ctx2:
            fl_cancel._wait_ack("准备/擦除 (cmd=0x00)", timeout_sec=5.0, cancel_check=lambda: True)
        self.assertIn("用户中止", str(ctx2.exception))

    def test_win_sttub30_cntrpipe_struct_layout(self) -> None:
        if sys.platform != "win32":
            return
        from flasher.usb_transport import WinStTub30Transport, _parse_vid_pid
        # 核对 ST 官方 IoCode.h 全部 IOCTL 编码（避免回归 0x222030 错配与无超时挂起）
        self.assertEqual(WinStTub30Transport.IOCTL_GET_CONFIG_DESC, 0x00222004)
        self.assertEqual(WinStTub30Transport.IOCTL_GET_DEVICE_DESC, 0x00222008)
        self.assertEqual(WinStTub30Transport.IOCTL_GET_STRING_DESC, 0x0022200C)
        self.assertEqual(WinStTub30Transport.IOCTL_SELECT_INTERFACE, 0x00222010)
        self.assertEqual(WinStTub30Transport.IOCTL_CONTROL_PIPE_RQ, 0x00222014)
        self.assertEqual(WinStTub30Transport.IOCTL_SET_TIMEOUT, 0x0022201C)

        # 核对 XPro-C / STM32F0 1KB 页 + 只读 Bootloader 区 (0x08000000..0x08002FFF=a) 安全擦除筛选
        from flasher.proto_g2 import G2ProtocolError, select_sectors_for_range
        xpro_sectors = parse_dfuse_memory_layout("@Internal Flash  /0x08000000/12*001Ka,52*001Kg")
        self.assertEqual(len(xpro_sectors), 64)
        self.assertFalse(xpro_sectors[0].erasable)
        self.assertTrue(xpro_sectors[12].erasable)
        self.assertEqual(xpro_sectors[12].start, 0x08003000)
        hits = select_sectors_for_range(xpro_sectors, 0x08003000, 53236)
        self.assertEqual(hits[0], 0x08003000)
        self.assertEqual(len(hits), 52)
        with self.assertRaises(G2ProtocolError):
            select_sectors_for_range(xpro_sectors, 0x08000000, 4096)

        # 核对反汇编 STDFU.dll @ 0x100015DE (STDFU_Upload):
        # +0x00 wFunction=0x001B, +0x04 Dir=1, +0x08 Req=2, +0x0A wValue=wVal, +0x0C wIndex=0, +0x10 Len=length
        raw = WinStTub30Transport._pack_cntrpipe_rq(WinStTub30Transport, 0xA1, 1, 2, 0x0003, 0, 2048)
        self.assertEqual(len(raw), 20)
        w_func, pad0, direction, req, pad1, val, idx, pad2, length = struct.unpack("<HHIBBHHHI", raw)
        self.assertEqual((w_func, direction, req, val, idx, length), (0x001B, 1, 2, 3, 0, 2048))
        # 回归测试：Windows SetupAPI 返回全小写接口路径（如 \\?\hid#vid_0483&pid_572b#...）必须可正确解析
        self.assertEqual(
            _parse_vid_pid(r"\\?\hid#vid_0483&pid_572b#6&9883de&0&0000#{4d1e55b2-f16f-11cf-88cb-001111000030}"),
            (0x0483, 0x572B),
        )
        self.assertEqual(_parse_vid_pid(r"USB\VID_0483&PID_DF11\123456"), (0x0483, 0xDF11))
        self.assertEqual(_parse_vid_pid(r"\\?\usb#vid_03eb&pid_2fea#..."), (0x03EB, 0x2FEA))


class TestCliAndStudioApi(unittest.TestCase):
    """测试 CLI 命令与 Studio /api/flasher/* 完整 HTTP 接口。"""

    def test_cli_inspect_and_dry_run_and_pack_v2(self) -> None:
        sample_bin = _find_sample("AD100pro*.bin")
        self.assertEqual(cli_main(["inspect", str(sample_bin), "--json"]), 0)
        self.assertEqual(cli_main(["flash", str(sample_bin), "--dry-run"]), 0)
        with tempfile.TemporaryDirectory() as td:
            out_v2 = Path(td) / "ad100_v2.bin"
            self.assertEqual(
                cli_main(["pack-v2", str(sample_bin), str(out_v2), "--name", "AD100Pro_V1.2.bin"]),
                0,
            )
            fw = inspect_firmware(out_v2)
            self.assertTrue(fw.valid and fw.g3_is_v2_container)
            self.assertEqual(fw.g3_container_name, "AD100Pro_V1.2.bin")

    def test_studio_flasher_http_endpoints(self) -> None:
        if str(REPO / "studio") not in sys.path:
            sys.path.insert(0, str(REPO / "studio"))
        import studio.server as studio_server

        with tempfile.TemporaryDirectory() as td:
            srv = studio_server.make_server("127.0.0.1", 0, builds_dir=td)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. GET /api/flasher/devices
                with urllib.request.urlopen(f"{base}/api/flasher/devices?probe=0", timeout=5) as resp:
                    d_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(d_res["ok"])
                self.assertIsInstance(d_res["devices"], list)

                # 2. POST /api/flasher/inspect (上传真实 G1 .fri 字节流)
                fri_path = _find_sample("AD360IIC*.fri")
                req = urllib.request.Request(
                    f"{base}/api/flasher/inspect",
                    data=fri_path.read_bytes(),
                    headers={
                        "Content-Type": "application/octet-stream",
                        "X-Filename": fri_path.name,
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    ins_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(ins_res["ok"])
                self.assertEqual(ins_res["firmware"]["protocol"], "G1")
                token = ins_res["token"]

                # 3. POST /api/flasher/start (dry-run 演练)
                start_req = urllib.request.Request(
                    f"{base}/api/flasher/start",
                    data=json.dumps({"token": token, "dry_run": True, "verify": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(start_req, timeout=5) as resp:
                    st_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(st_res["ok"])
                job_id = st_res["job"]["job_id"]

                # 4. 轮询 GET /api/flasher/status/<job_id> 至 done
                final_job = None
                for _ in range(40):
                    with urllib.request.urlopen(f"{base}/api/flasher/status/{job_id}", timeout=5) as resp:
                        poll = json.loads(resp.read().decode("utf-8"))
                    final_job = poll["job"]
                    if final_job["status"] in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.05)
                assert final_job is not None
                self.assertEqual(final_job["status"], "done")
                self.assertTrue(final_job["result"]["dry_run"])

                # 5. 上传 G3 裸 .bin 并测 POST /api/flasher/pack-v2
                g3_path = _find_sample("AD100pro*.bin")
                req2 = urllib.request.Request(
                    f"{base}/api/flasher/inspect",
                    data=g3_path.read_bytes(),
                    headers={"Content-Type": "application/octet-stream", "X-Filename": g3_path.name},
                    method="POST",
                )
                with urllib.request.urlopen(req2, timeout=5) as resp:
                    tok2 = json.loads(resp.read().decode("utf-8"))["token"]
                pk_req = urllib.request.Request(
                    f"{base}/api/flasher/pack-v2",
                    data=json.dumps({"token": tok2, "embed_name": "AD100Pro_V1.2.bin"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(pk_req, timeout=5) as resp:
                    packed = resp.read()
                self.assertTrue(packed.endswith(G3_CONTAINER_MAGIC))

                # 6. 测试 POST /api/flasher/scan-match
                sm_req = urllib.request.Request(
                    f"{base}/api/flasher/scan-match",
                    data=json.dumps({"probe": False, "queue": ["x3pro", "ad200_v1"], "done": []}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(sm_req, timeout=5) as resp:
                    sm_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(sm_res["ok"])
                self.assertIsInstance(sm_res["devices"], list)

                # 7. 测试 POST /api/flasher/direct-flash（免导出内存中实时打补丁直刷 x3pro + unified_config）
                df_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "device_id": "x3pro",
                        "mode": "patch",
                        "key": "D798",
                        "unified_config": {
                            "anti_replay": True,
                            "touch_ui": True,
                            "led_suite": False,
                            "power_ext": True,
                            "tx_id": "2",
                        },
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(df_req, timeout=10) as resp:
                    df_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(df_res["ok"])
                self.assertEqual(df_res["device_id"], "x3pro")
                self.assertEqual(df_res["firmware"]["protocol"], "G3")
                self.assertEqual(df_res["applied_options"].get("tx_id"), "2")
                self.assertIs(df_res["applied_options"].get("anti_replay"), True)
                df_jid = df_res["job"]["job_id"]
                df_final = None
                for _ in range(40):
                    with urllib.request.urlopen(f"{base}/api/flasher/status/{df_jid}", timeout=5) as resp:
                        df_final = json.loads(resp.read().decode("utf-8"))["job"]
                    if df_final["status"] in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.05)
                assert df_final is not None
                self.assertEqual(df_final["status"], "done")

                # 8. 后端防误刷自动匹配校验：注入模拟 G3 Legacy 设备
                fake_g3 = DeviceInfo(
                    "g3:sim0", "G3", 0x0483, 0x572B, "win_hid", "hid://sim0", "Godox_IAP",
                    driver_status="ready", g3_v2=False, product_string="Godox_IAP",
                )
                srv.remember_flasher_devices([fake_g3])
                # 8a. 队列含两台同代 G3 且不指定 device_id -> 必须 409 拦截防误刷
                amb_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "mode": "patch",
                        "key": "D798",
                        "usb_device_id": "g3:sim0",
                        "queue": ["x3pro", "ad100"],
                        "done": [],
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_409:
                    urllib.request.urlopen(amb_req, timeout=5)
                self.assertEqual(ctx_409.exception.code, 409)

                # 8b. 队列中标记 ad100 已完成，仅剩 x3pro 唯一待刷：
                #     因 G3 Legacy 底层不上报型号，未携带 user_confirmed_model 必须 409 拦截防误刷！
                unconfirmed_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "mode": "patch",
                        "key": "D798",
                        "usb_device_id": "g3:sim0",
                        "queue": ["x3pro", "ad100"],
                        "done": ["ad100"],
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_unconf:
                    urllib.request.urlopen(unconfirmed_req, timeout=5)
                self.assertEqual(ctx_unconf.exception.code, 409)

                # 8c. 用户显式核对型号后传 user_confirmed_model=True -> 允许演练通过
                auto_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "mode": "patch",
                        "key": "D798",
                        "usb_device_id": "g3:sim0",
                        "queue": ["x3pro", "ad100"],
                        "done": ["ad100"],
                        "user_confirmed_model": True,
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(auto_req, timeout=10) as resp:
                    auto_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(auto_res["ok"])
                self.assertEqual(auto_res["device_id"], "x3pro")
                self.assertFalse(auto_res.get("hardware_verified"))
                self.assertTrue(bool(auto_res.get("usb_hardware_key")))
                for _ in range(40):
                    with urllib.request.urlopen(f"{base}/api/flasher/status/{auto_res['job']['job_id']}", timeout=5) as resp:
                        st = json.loads(resp.read().decode("utf-8"))["job"]
                    if st["status"] in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.05)
                self.assertEqual(st["status"], "done")

                # 8d. 硬件指纹变更（拔线换机）必须 409 拦截
                swap_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "device_id": "x3pro",
                        "mode": "patch",
                        "key": "D798",
                        "usb_device_id": "g3:sim0",
                        "expected_hardware_key": "G3:0483:572B:DIFFERENT_HW",
                        "user_confirmed_model": True,
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_swap:
                    urllib.request.urlopen(swap_req, timeout=5)
                self.assertEqual(ctx_swap.exception.code, 409)

                # 8e. 注入 G3 V2.0 硬件 (V480S)，即便显式指定 device_id='x3pro' 也必须 409 强拦截防变砖！
                fake_v480s = DeviceInfo(
                    "g3:simv2", "G3", 0x0483, 0x572B, "win_hid", "hid://simv2", "Godox G3 V2.0 (V480S)",
                    driver_status="ready", g3_v2=True, g3_device_id="V480S",
                    hardware_key="G3:0483:572B:v2=1:V480S::0000:hid://simv2",
                )
                srv.remember_flasher_devices([fake_v480s])
                wrong_model_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "device_id": "x3pro",
                        "mode": "patch",
                        "key": "D798",
                        "usb_device_id": "g3:simv2",
                        "user_confirmed_model": True,
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_wrong:
                    urllib.request.urlopen(wrong_model_req, timeout=5)
                self.assertEqual(ctx_wrong.exception.code, 409)
                # 清空模拟硬件缓存，避免后续 dry_run 演练仍被 V480S 防变砖规则拦截
                srv.remember_flasher_devices([])

                # 9. 验证 T.hiery iT32 贡献署名 + /api/key/random-ar + 独立 128-bit ar_secret 直刷差异
                with urllib.request.urlopen(f"{base}/api/devices", timeout=5) as resp:
                    devs_res = json.loads(resp.read().decode("utf-8"))
                for tid in ("it32", "it32r", "v100c", "v100n", "v100s", "v100f", "v100o"):
                    t_row = next((r for r in devs_res["devices"] if r["id"] == tid), None)
                    self.assertIsNotNone(t_row, tid)
                    assert t_row is not None
                    self.assertEqual(t_row.get("contributor"), "T.hiery", tid)

                rar_req = urllib.request.Request(
                    f"{base}/api/key/random-ar",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(rar_req, timeout=5) as resp:
                    rar_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(rar_res["ok"])
                ar_sec = rar_res["ar_secret"]
                self.assertEqual(len(ar_sec), 32)
                self.assertEqual(rar_res["ar_security"]["level"], "hex128")

                # 同一台 iT32 分别用兼容模式和独立 128-bit AR 密钥直刷演练，必须产出不同镜像且带指纹后缀
                it_legacy_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "device_id": "it32", "mode": "patch", "key": "D798", "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(it_legacy_req, timeout=10) as resp:
                    it_leg = json.loads(resp.read().decode("utf-8"))
                for _ in range(40):
                    with urllib.request.urlopen(f"{base}/api/flasher/status/{it_leg['job']['job_id']}", timeout=5) as resp:
                        if json.loads(resp.read().decode("utf-8"))["job"]["status"] in ("done", "error", "cancelled"):
                            break
                    time.sleep(0.05)

                it_sec_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "device_id": "it32", "mode": "patch", "key": "D798",
                        "ar_secret": ar_sec, "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(it_sec_req, timeout=10) as resp:
                    it_sec = json.loads(resp.read().decode("utf-8"))
                for _ in range(40):
                    with urllib.request.urlopen(f"{base}/api/flasher/status/{it_sec['job']['job_id']}", timeout=5) as resp:
                        st_it = json.loads(resp.read().decode("utf-8"))["job"]
                    if st_it["status"] in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.05)
                self.assertEqual(st_it["status"], "done")
                self.assertEqual(it_sec["ar_security"]["level"], "hex128")
                self.assertIn("_s" + rar_res["ar_security"]["fingerprint"], it_sec["firmware"]["filename"])
                self.assertNotEqual(it_leg["firmware"]["sha256"], it_sec["firmware"]["sha256"])

                # 10. 防 DNS Rebinding (非本机 Host) 与 防跨站 CSRF (外部 Origin / null Origin) 强制 403 拦截
                reb_req = urllib.request.Request(
                    f"{base}/api/health",
                    headers={"Host": "evil.attacker.example:18780"},
                    method="GET",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_reb:
                    urllib.request.urlopen(reb_req, timeout=5)
                self.assertEqual(ctx_reb.exception.code, 403)

                for bad_origin in ("https://evil.example", "null"):
                    csrf_req = urllib.request.Request(
                        f"{base}/api/flasher/direct-flash",
                        data=json.dumps({"device_id": "it32", "mode": "stock", "dry_run": True}).encode("utf-8"),
                        headers={"Content-Type": "application/json", "Origin": bad_origin},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx_csrf:
                        urllib.request.urlopen(csrf_req, timeout=5)
                    self.assertEqual(ctx_csrf.exception.code, 403)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_studio_security_and_ar_secret_endpoints(self) -> None:
        """零原厂固件依赖测试（CI 每次必跑）：防 DNS Rebinding、防 CSRF、128-bit AR 随机密钥与 T.hiery 署名。"""
        sys.path.insert(0, str(REPO / "studio"))
        import server as studio_server  # type: ignore

        with tempfile.TemporaryDirectory() as td:
            srv = studio_server.make_server("127.0.0.1", 0, td)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base}/api/flasher/devices?probe=0", timeout=5) as resp:
                    d_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(d_res["ok"])

                sm_req = urllib.request.Request(
                    f"{base}/api/flasher/scan-match",
                    data=json.dumps({"probe": False, "queue": ["x3pro", "ad200_v1"], "done": []}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(sm_req, timeout=5) as resp:
                    self.assertTrue(json.loads(resp.read().decode("utf-8"))["ok"])

                with urllib.request.urlopen(f"{base}/api/devices", timeout=5) as resp:
                    devs_res = json.loads(resp.read().decode("utf-8"))
                for tid in ("it32", "it32r", "v100c", "v100n", "v100s", "v100f", "v100o"):
                    t_row = next((r for r in devs_res["devices"] if r["id"] == tid), None)
                    self.assertIsNotNone(t_row, tid)
                    assert t_row is not None
                    self.assertEqual(t_row.get("contributor"), "T.hiery", tid)

                rar_req = urllib.request.Request(
                    f"{base}/api/key/random-ar",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(rar_req, timeout=5) as resp:
                    rar_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(rar_res["ok"])
                self.assertEqual(len(rar_res["ar_secret"]), 32)
                self.assertEqual(rar_res["ar_security"]["level"], "hex128")

                # 防 DNS Rebinding (非本机 Host)
                reb_req = urllib.request.Request(
                    f"{base}/api/health",
                    headers={"Host": "evil.attacker.example:18780"},
                    method="GET",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_reb:
                    urllib.request.urlopen(reb_req, timeout=5)
                self.assertEqual(ctx_reb.exception.code, 403)

                # 防跨站 CSRF (外部 Origin / null Origin)
                for bad_origin in ("https://evil.example", "null"):
                    csrf_req = urllib.request.Request(
                        f"{base}/api/flasher/direct-flash",
                        data=json.dumps({"device_id": "it32", "mode": "stock", "dry_run": True}).encode("utf-8"),
                        headers={"Content-Type": "application/json", "Origin": bad_origin},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx_csrf:
                        urllib.request.urlopen(csrf_req, timeout=5)
                    self.assertEqual(ctx_csrf.exception.code, 403)
            finally:
                srv.shutdown()
                srv.server_close()


class TestAutoMatchAndUnifiedConfig(unittest.TestCase):
    """测试统一配置跨机型选项映射与分级硬件自动匹配防误刷逻辑。"""

    def test_map_unified_options_filters_unsupported_keys(self) -> None:
        from flasher.auto_match import map_unified_options

        x3pro_meta = {
            "id": "x3pro",
            "options": [
                {"id": "anti_replay", "type": "bool", "default": True},
                {"id": "touch_ui", "type": "bool", "default": True},
                {"id": "led_mgr", "type": "bool", "default": True},
                {"id": "unlock_1024", "type": "bool", "default": True},
                {
                    "id": "tx_id",
                    "type": "enum",
                    "default": "0",
                    "choices": [{"value": "0"}, {"value": "1"}, {"value": "2"}, {"value": "3"}],
                },
            ],
        }
        res_x3 = map_unified_options(
            x3pro_meta,
            {"anti_replay": False, "touch_ui": True, "led_suite": False, "power_ext": True, "tx_id": "3"},
        )
        self.assertEqual(
            res_x3,
            {"anti_replay": False, "touch_ui": True, "led_mgr": False, "unlock_1024": True, "tx_id": "3"},
        )

        # 不含任何扩展选项的纯密钥机型必须过滤无关项
        simple_meta = {"id": "tt685c", "options": [{"id": "anti_replay", "type": "bool", "default": True}]}
        res_simple = map_unified_options(
            simple_meta,
            {"anti_replay": True, "touch_ui": True, "led_suite": True, "tx_id": "2"},
        )
        self.assertEqual(res_simple, {"anti_replay": True})

        # 最低/最高功率精细自选 + 兼容 type 缺省的布尔选项（如 AD200ProII / X3-S）
        power_meta = {
            "id": "x3s",
            "options": [
                {"id": "unlock_1024", "default": True},  # 缺省 type
                {"id": "unlock_8192", "type": "bool", "default": False},
                {"id": "overdrive_11", "default": True},
                {"id": "overdrive_level", "type": "enum", "default": "1.1", "choices": [{"value": "off"}, {"value": "1.1"}, {"value": "1.3"}]},
                {"id": "led_flash_mode", "default": True},
                {"id": "usb_trigger", "type": "bool", "default": True},
            ],
        }
        self.assertEqual(
            map_unified_options(power_meta, {"min_power": "8192", "max_power": "1.3", "led_suite": False, "usb_trigger": False}),
            {"unlock_1024": True, "unlock_8192": True, "overdrive_11": True, "overdrive_level": "1.3", "led_flash_mode": False, "usb_trigger": False},
        )
        self.assertEqual(
            map_unified_options(power_meta, {"min_power": "stock", "max_power": "stock", "led_suite": True, "usb_trigger": True}),
            {"unlock_1024": False, "unlock_8192": False, "overdrive_11": False, "overdrive_level": "off", "led_flash_mode": True, "usb_trigger": True},
        )
        x3_meta = {
            "id": "x3c",
            "options": [
                {"id": "min_power", "type": "enum", "default": "1024", "choices": [
                    {"value": "stock"}, {"value": "1024"},
                    {"value": "2048"}, {"value": "4096"}, {"value": "8192"},
                ]},
                {"id": "overdrive_level", "type": "enum", "default": "1.1", "choices": [
                    {"value": "off"}, {"value": "1.1"}, {"value": "1.3"},
                ]},
            ],
        }
        self.assertEqual(
            map_unified_options(x3_meta, {"min_power": "stock", "max_power": "stock"}),
            {"min_power": "stock", "overdrive_level": "off"},
        )
        # 灯体机型（原厂范围含 1/256，choices 无 "stock"）仍须映射为 256
        ad100_meta = {
            "id": "ad100proii",
            "options": [
                {"id": "min_power", "type": "enum", "default": "1024", "choices": [
                    {"value": "256"}, {"value": "512"}, {"value": "1024"},
                ]},
            ],
        }
        self.assertEqual(
            map_unified_options(ad100_meta, {"min_power": "stock"}),
            {"min_power": "256"},
        )
        self.assertEqual(
            map_unified_options(x3_meta, {"min_power": "2048", "max_power": "1.1"}),
            {"min_power": "2048", "overdrive_level": "1.1"},
        )

        # min_power="512" 映射：独立 unlock_512 机型走真 1/512，原生 1/512 机型不强开 1024，其余仅 unlock_1024 机型自动含 1/512
        ad200_v1_meta = {
            "id": "ad200_v1",
            "options": [
                {"id": "unlock_1024", "type": "bool", "default": True},
                {"id": "unlock_512", "type": "bool", "default": True},
                {"id": "unlock_8192", "type": "bool", "default": False},
            ],
        }
        self.assertEqual(
            map_unified_options(ad200_v1_meta, {"min_power": "512", "max_power": "1.1"}),
            {"unlock_1024": False, "unlock_512": True, "unlock_8192": False},
        )
        ad200proii_meta = {
            "id": "ad200proii_mask",
            "options": [
                {"id": "unlock_1024", "type": "bool", "default": True},
                {"id": "unlock_8192", "type": "bool", "default": False},
            ],
        }
        for minimum in ("stock", "512", "1024", "2048", "4096", "8192"):
            self.assertEqual(
                map_unified_options(ad200proii_meta, {"min_power": minimum}),
                {"unlock_1024": minimum not in ("stock", "512"),
                 "unlock_8192": minimum in ("2048", "4096", "8192")},
            )
        v860iiis_meta = {
            "id": "v860iiis",
            "options": [{"id": "unlock_1024", "type": "bool", "default": True}],
        }
        self.assertEqual(
            map_unified_options(v860iiis_meta, {"min_power": "512", "max_power": "1.1"}),
            {"unlock_1024": True},
        )
        # devinfo_batt（X3-S 设备信息页电量行）**不由统一配置映射**：
        # 统一刷入时不写该键 → 走设备选项默认值；开关只在「单独设备设置」里提供。
        batt_meta = {
            "id": "x3s",
            "options": [
                {"id": "anti_replay", "type": "bool", "default": True},
                {"id": "devinfo_batt", "type": "bool", "default": True},
            ],
        }
        self.assertEqual(
            map_unified_options(batt_meta, {"anti_replay": True}),
            {"anti_replay": True},
        )
        # 即使旧存档/旧脚本仍带 battery_pct，统一路径也必须忽略它
        self.assertEqual(
            map_unified_options(batt_meta, {"anti_replay": True, "battery_pct": False}),
            {"anti_replay": True},
        )

    def test_match_connected_device_hierarchy_and_safety(self) -> None:
        from flasher.auto_match import match_connected_device

        catalog = [
            {"id": "it30proc", "model": "iT30 Pro C", "name": "Godox iT30 Pro C", "firmware": {"path": "devices/it30proc/firmware/iT30ProC_V1.02.bin"}},
            {"id": "x3pro", "model": "X3 Pro C", "name": "Godox X3 Pro C", "firmware": {"path": "devices/x3pro/firmware/X3pro_C_v1.11_app.bin"}},
            {"id": "ad100", "model": "AD100 Pro", "name": "Godox AD100 Pro", "firmware": {"path": "devices/ad100pro/firmware/AD100pro_V1.2.bin"}},
            {"id": "ad200_v1", "model": "AD200", "name": "Godox AD200", "firmware": {"path": "devices/ad200/firmware/AD200_V2.5.dfu"}},
        ]

        # 1) G3 V2.0 硬件自报 device_id -> 无需在队列内也可 hardware_exact 自动安全直刷
        usb_v2 = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": True, "g3_device_id": "iT30ProC", "driver_status": "ready",
        }
        m_v2 = match_connected_device(usb_v2, catalog, queue_ids=[], done_ids=[])
        self.assertEqual(m_v2["confidence"], "hardware_exact")
        self.assertTrue(m_v2["auto_flash_safe"])
        self.assertTrue(m_v2["hardware_verified"])
        self.assertFalse(m_v2["requires_manual_confirm"])
        self.assertEqual(m_v2["matched_device_id"], "it30proc")

        # 2) 跨代队列 [x3pro(G3), ad200_v1(G2)] 接入 G2 -> queue_exact，但防变砖铁律禁止自动刷写！
        usb_g2 = {"protocol": "G2", "vid_int": 0x0483, "pid_int": 0xDF11, "driver_status": "ready"}
        m_g2 = match_connected_device(usb_g2, catalog, queue_ids=["x3pro", "ad200_v1"], done_ids=[])
        self.assertEqual(m_g2["confidence"], "queue_exact")
        self.assertFalse(m_g2["auto_flash_safe"])
        self.assertFalse(m_g2["hardware_verified"])
        self.assertTrue(m_g2["requires_manual_confirm"])
        self.assertEqual(m_g2["matched_device_id"], "ad200_v1")

        # 3) 同代双设备 [x3pro(G3), ad100(G3)] 接入 G3 Legacy -> 严禁瞎猜，必须 queue_ambiguous
        usb_g3 = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": False, "product_string": "Godox_IAP", "driver_status": "ready",
        }
        m_amb = match_connected_device(usb_g3, catalog, queue_ids=["x3pro", "ad100"], done_ids=[])
        self.assertEqual(m_amb["confidence"], "queue_ambiguous")
        self.assertFalse(m_amb["auto_flash_safe"])
        self.assertIsNone(m_amb["matched_device_id"])
        self.assertEqual(m_amb["candidates"], ["x3pro", "ad100"])

        # 4) 其中一台标为 done 后，剩下 1 台同代 -> queue_exact，但 G3 Legacy 仍严禁 auto_flash_safe
        m_next = match_connected_device(usb_g3, catalog, queue_ids=["x3pro", "ad100"], done_ids=["x3pro"])
        self.assertEqual(m_next["confidence"], "queue_exact")
        self.assertFalse(m_next["auto_flash_safe"])
        self.assertTrue(m_next["requires_manual_confirm"])
        self.assertEqual(m_next["matched_device_id"], "ad100")

        # 5) 驱动未就绪时即使唯一识别也不允许 auto_flash_safe
        usb_nodrv = dict(usb_v2, driver_status="missing_driver")
        m_nodrv = match_connected_device(usb_nodrv, catalog)
        self.assertEqual(m_nodrv["confidence"], "hardware_exact")
        self.assertFalse(m_nodrv["auto_flash_safe"])


class TestAntiBrickSafetyInterlocks(unittest.TestCase):
    """零原厂固件依赖（CI 必跑）的全面防变砖识别与底层互锁回归测试套件。"""

    def test_strict_g3_device_id_blocks_substring_collisions(self) -> None:
        from flasher.firmware_probe import g3_device_id_matches_text

        # 所有高危子串撞车场景必须严格返回 False
        must_reject = [
            ("XR", "XRS_V1.04.bin"),
            ("XRS", "XR_V1.04.bin"),
            ("X3Pro", "X3pro_S_v1.11_app.bin"),
            ("X3Pro", "X3pro_C_v1.22_app.bin"),
            ("X3", "X3_S_v1.25_app.bin"),
            ("X3", "X3pro_S_v1.11_app.bin"),
            ("AD200", "AD200ProII_V1.05.bin"),
            ("AD200", "AD200pro_V1.60.bin"),
            ("V1", "V100C_V1.11.bin"),
            ("V1", "V1C_V2.0.bin"),
            ("V1", "V1midN_V1.01.bin"),
            ("V480S", "iT30ProSiT30SV480S_V1.07.bin"),
            ("V480S", "iT30ProS_V1.07.bin"),
            ("X2TC_Z01", "X2TC_Z02_V1.01.bin"),
        ]
        for hw_id, tgt in must_reject:
            self.assertFalse(
                g3_device_id_matches_text(hw_id, tgt),
                f"防子串误匹配失败: 硬件 '{hw_id}' 绝不能匹配 '{tgt}'",
            )

        # 所有合法官方命名变体必须精确通过
        must_accept = [
            ("iT30ProC", "iT30ProC_V1.02.bin"),
            ("iT30ProS", "iT30ProSiT30SV480S_V1.07.bin"),
            ("iT30ProS", "iT30ProS_V1.07.bin"),
            ("V480S", "V480S_V1.03.bin"),
            ("iT32", "iT32_V1.18.bin"),
            ("iT32", "iT32_V1.18_王者荣耀.bin"),
            ("X3ProS", "X3pro_S_v1.11_app.bin"),
            ("X2TC_Z02", "X2TC_Z02_V1.01.bin"),
            ("X2TC", "X2TC_Z02_V1.01.bin"),
            ("XR", "XR_V1.04.bin"),
            ("XRS", "XRS_V1.04.bin"),
            ("AD100Pro", "AD100Pro_V1.2.bin"),
        ]
        for hw_id, tgt in must_accept:
            self.assertTrue(
                g3_device_id_matches_text(hw_id, tgt),
                f"合法型号匹配被误拒: 硬件 '{hw_id}' 应匹配 '{tgt}'",
            )

    def test_hardware_reported_id_never_falls_through_to_queue(self) -> None:
        from flasher.auto_match import match_connected_device

        catalog = [
            {"id": "x3pro", "model": "X3 Pro-C", "name": "Godox X3 Pro-C", "container_builtin": False, "firmware": {"path": "devices/x3pro/firmware/X3pro_C_v1.22_app.bin"}},
            {"id": "x3pros", "model": "X3 Pro S", "name": "Godox X3 Pro S", "container_builtin": False, "firmware": {"path": "devices/x3pros/firmware/X3pro_S_v1.11_app.bin"}},
            {"id": "it32", "model": "iT32", "name": "Godox iT32", "container_builtin": True, "firmware": {"path": "devices/it32/firmware/iT32_V1.18.bin"}},
            {"id": "it32_wz", "model": "iT32 王者荣耀版", "name": "Godox iT32 王者荣耀版", "container_builtin": True, "firmware": {"path": "devices/it32/firmware/iT32_V1.18_WZ.bin"}},
            {"id": "v480s", "model": "V480 S", "name": "Godox V480 S", "container_builtin": True, "firmware": {"path": "devices/v480s/firmware/V480S_V1.03.bin"}},
            {"id": "it30pros", "model": "iT30Pro S", "name": "Godox iT30Pro S", "container_builtin": True, "firmware": {"path": "devices/it30pros/firmware/iT30ProS_V1.07.bin"}},
        ]

        # 1) 未知新型号 V2.0 设备插入，尽管队列里只有 1 台 x3pro，也绝不允许跌落成 queue_exact！
        usb_unknown = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": True, "g3_device_id": "FutureModel999", "driver_status": "ready",
        }
        m_unk = match_connected_device(usb_unknown, catalog, queue_ids=["x3pro"])
        self.assertEqual(m_unk["confidence"], "hardware_mismatch")
        self.assertFalse(m_unk["auto_flash_safe"])
        self.assertTrue(m_unk["blocked"])
        self.assertIsNone(m_unk["matched_device_id"])

        # 2) iT32 硬件接入：未在队列区分标准/王者版 -> hardware_ambiguous（绝不瞎猜）
        usb_it32 = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": True, "g3_device_id": "iT32", "driver_status": "ready",
        }
        m_it32_amb = match_connected_device(usb_it32, catalog, queue_ids=[])
        self.assertEqual(m_it32_amb["confidence"], "hardware_ambiguous")
        self.assertFalse(m_it32_amb["auto_flash_safe"])
        self.assertEqual(set(m_it32_amb["candidates"]), {"it32", "it32_wz"})

        # 3) 队列明确只选了 it32_wz -> 收敛为 hardware_exact
        m_it32_wz = match_connected_device(usb_it32, catalog, queue_ids=["it32_wz"])
        self.assertEqual(m_it32_wz["confidence"], "hardware_exact")
        self.assertTrue(m_it32_wz["auto_flash_safe"])
        self.assertEqual(m_it32_wz["matched_device_id"], "it32_wz")

        # 4) V480S 硬件绝不撞到 iT30ProS
        usb_v480s = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": True, "g3_device_id": "V480S", "driver_status": "ready",
        }
        m_v480 = match_connected_device(usb_v480s, catalog, queue_ids=["it30pros"])
        self.assertEqual(m_v480["confidence"], "hardware_exact")
        self.assertEqual(m_v480["matched_device_id"], "v480s")

        # 5) G3 Legacy 硬件接入，但队列只有原生 V2.0 机型 it32 -> 严禁降级匹配，必须阻断！
        usb_legacy = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": False, "product_string": "Godox_IAP", "driver_status": "ready",
        }
        m_leg_v2 = match_connected_device(usb_legacy, catalog, queue_ids=["it32"])
        self.assertTrue(m_leg_v2["blocked"])
        self.assertFalse(m_leg_v2["auto_flash_safe"])
        self.assertIsNone(m_leg_v2["matched_device_id"])

        # 6) V860III-S 等 G3 Legacy 设备 USB ProductString 为 'st' / 'USB 输入设备' 等芯片或系统通用描述：
        #    绝不能误判为硬件直报型号触发 hardware_mismatch 锁死，必须进入人工核对 queue_exact！
        cat_v860 = catalog + [
            {
                "id": "v860iiis",
                "model": "V860III-S",
                "name": "Godox V860III-S",
                "container_builtin": False,
                "firmware": {"path": "devices/v860iiis/firmware/V860IIIS_V1.1.bin"},
            },
        ]
        for legacy_prod in ("st", "STM32 Custom HID", "USB 输入设备", "HID"):
            usb_v860 = {
                "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
                "g3_v2": False, "g3_device_id": "", "product_string": legacy_prod,
                "driver_status": "ready",
            }
            m_v860 = match_connected_device(usb_v860, cat_v860, queue_ids=["v860iiis"])
            self.assertEqual(m_v860["confidence"], "queue_exact", f"prod={legacy_prod!r}")
            self.assertEqual(m_v860["matched_device_id"], "v860iiis")
            self.assertFalse(m_v860["blocked"])
            self.assertFalse(m_v860["auto_flash_safe"])
            self.assertTrue(m_v860["requires_manual_confirm"])

    def test_frozen_data_dir_resolve_and_v860iiis_verify(self) -> None:
        """模拟 PyInstaller 打包运行环境（_KEYPATCH_DIR 指向无固件的只读 _MEIPASS，原厂固件在 GODOX_DATA_DIR）：
        确保 common.resolve_repo_path 与 cm0_speedlite.verify_spec (v860iiis) 离线验证 100% 通过。
        """
        import shutil
        sys.path.insert(0, str(REPO / "keypatch"))
        import common  # type: ignore
        from families import cm0_speedlite  # type: ignore
        from devices import v860iiis  # type: ignore

        with tempfile.TemporaryDirectory() as td:
            fake_data = Path(td) / "user_data"
            fake_meipass = Path(td) / "_MEI_empty" / "keypatch"
            fake_meipass.mkdir(parents=True, exist_ok=True)
            rel_img = v860iiis.DEVICE["image"]
            dst_img = fake_data / rel_img
            dst_img.parent.mkdir(parents=True, exist_ok=True)
            real_src = REPO / rel_img
            old_env = os.environ.get("GODOX_DATA_DIR")
            old_kp_dir = cm0_speedlite._KEYPATCH_DIR
            try:
                os.environ["GODOX_DATA_DIR"] = str(fake_data)
                cm0_speedlite._KEYPATCH_DIR = str(fake_meipass)
                if real_src.is_file():
                    shutil.copy2(real_src, dst_img)
                    self.assertEqual(
                        Path(common.resolve_repo_path(rel_img, fallback_root=str(fake_meipass.parent))).resolve(),
                        dst_img.resolve(),
                    )
                    raw = dst_img.read_bytes()
                    patched, _ = v860iiis.apply(raw, 0x5A3C)
                    ver = v860iiis.verify(patched, 0x5A3C)
                    fails = [m for ok, m in ver if not ok]
                    self.assertEqual(fails, [], f"模拟打包环境 v860iiis 离线验证失败: {fails}")
                else:
                    dst_img.write_bytes(b"dummy")
                    self.assertEqual(
                        Path(common.resolve_repo_path(rel_img, fallback_root=str(fake_meipass.parent))).resolve(),
                        dst_img.resolve(),
                    )
            finally:
                cm0_speedlite._KEYPATCH_DIR = old_kp_dir
                if old_env is None:
                    os.environ.pop("GODOX_DATA_DIR", None)
                else:
                    os.environ["GODOX_DATA_DIR"] = old_env

    def test_g3_live_reprobe_blocks_downgrade_and_swap_before_erase(self) -> None:
        from flasher.proto_g3 import G3Flasher, G3ProtocolError

        raw_payload = b"\x00\x00\x02\x20\x01\x01\x00\x08" + b"\xAB" * 2040
        v2_container = pack_g3_v2_container(raw_payload, "iT30ProC_V1.02.bin")
        fw_raw = inspect_firmware(raw_payload, filename="X3pro_S_v1.11_app.bin")
        fw_v2 = inspect_firmware(v2_container, filename="iT30ProC_V1.02.bin")

        # 场景 A：上层以为是 G3 Legacy (v2_mode=False)，实际连着 G3 V2.0 (V480S) -> 必须在擦除前中止！
        mock_v2 = MockG3HidDevice(v2_mode=True, device_id="V480S")
        with self.assertRaises(G3ProtocolError):
            G3Flasher(mock_v2).flash(fw_raw, v2_mode=False)
        self.assertFalse(mock_v2.prepared, "检测到 V2.0/Legacy 冲突时绝不能发送 cmd=0x00 擦除指令！")

        # 场景 B：上层以为是 V2.0 (iT30ProC)，实际实时握手变成 Legacy -> 绝不降级擦除！
        mock_leg = MockG3HidDevice(v2_mode=False)
        with self.assertRaises(G3ProtocolError):
            G3Flasher(mock_leg).flash(fw_v2, v2_mode=True, device_id="iT30ProC")
        self.assertFalse(mock_leg.prepared, "V2.0 握手丢失时绝不能降级擦除！")

        # 场景 C：上层预期 iT30ProC，实际插成了 V480C -> 必须在擦除前中止！
        mock_swap = MockG3HidDevice(v2_mode=True, device_id="V480C")
        with self.assertRaises(G3ProtocolError):
            G3Flasher(mock_swap).flash(fw_v2, v2_mode=True, device_id="iT30ProC")
        self.assertFalse(mock_swap.prepared, "检测到换机冲突时绝不能发送擦除指令！")

    def test_missing_g3_id_is_only_cached_briefly(self):
        from types import SimpleNamespace
        from flasher import usb_transport as usb

        hid = SimpleNamespace(enumerate=lambda *_: [{"path": b"test-hid"}])
        modules = {"hid": hid, "usb": None, "usb.core": None}
        with patch.dict(sys.modules, modules), patch.object(usb, "_G3_PROBE_CACHE", {}), \
                patch.object(usb, "HidApiTransport"), patch.object(usb.time, "monotonic", return_value=0) as now, \
                patch("flasher.proto_g3.probe_g3_device", side_effect=[(True, ""), (True, "iT30ProS")]) as probe:
            self.assertEqual(usb._scan_posix_devices()[0].g3_device_id, "")
            self.assertEqual(usb._scan_posix_devices()[0].g3_device_id, "")
            now.return_value = usb._G3_NEG_CACHE_TTL + 1
            self.assertEqual(usb._scan_posix_devices()[0].g3_device_id, "iT30ProS")
            now.return_value *= 2
            self.assertEqual(usb._scan_posix_devices()[0].g3_device_id, "iT30ProS")
            self.assertEqual(probe.call_count, 2)

    def test_invalid_g3_id_is_not_normalized_into_a_match(self):
        from flasher.proto_g3 import G3Flasher, G3ProtocolError

        name = "iT30ProS_V1.07.bin"
        fw = inspect_firmware(pack_g3_v2_container(bytes(64), name), filename=name)
        for invalid in (b"iT30ProS\xff", b"iT30\x01ProS", b"---"):
            with self.subTest(invalid=invalid):
                tx = MockG3HidDevice(v2_mode=True)
                reply = build_g3_frame(G3_RESP_PROBE_V2, invalid)
                with patch.object(tx, "read_report", side_effect=[b"", reply]):
                    self.assertEqual(probe_g3_device(tx), (True, ""))
                with patch.object(tx, "read_report", side_effect=[b"", reply]):
                    with self.assertRaisesRegex(G3ProtocolError, "型号 ID"):
                        G3Flasher(tx).flash(fw, v2_mode=True, force=True)
                self.assertFalse(tx.prepared)

    def test_g3_reprobe_must_get_a_fresh_device_id_before_erase(self) -> None:
        from flasher.proto_g3 import G3Flasher, G3ProtocolError

        embedded = "iT30ProSiT30SV480S_V1.07.bin"
        fw = inspect_firmware(pack_g3_v2_container(bytes(64), embedded), filename="iT30ProS_V1.07.bin")
        unnamed = DeviceInfo("mock", "G3", 0x0483, 0x572B, "mock", "mock://g3", "G3 V2", g3_v2=True)
        for force in (False, True):
            self.assertFalse(check_compatibility(fw, unnamed, force=force)["compatible"])
            tx = MockG3HidDevice(v2_mode=True, device_id="")
            with self.assertRaisesRegex(G3ProtocolError, "型号 ID"):
                G3Flasher(tx).flash(fw, v2_mode=True, force=force)
            self.assertFalse(tx.prepared)
        # 上一次扫描遗留了正确的 A1，但新连接的设备型号不同，或新的 A1 没有型号。
        for actual, stale in (("V480S", True), ("", False)):
            with self.subTest(actual=actual, stale=stale):
                tx = MockG3HidDevice(v2_mode=True, device_id=actual)
                if stale:
                    tx._enqueue_resp(G3_RESP_PROBE_V2, b"iT30ProS\x00")
                with self.assertRaises(G3ProtocolError):
                    G3Flasher(tx).flash(fw, v2_mode=True, device_id="iT30ProS")
                self.assertGreaterEqual(tx.probe_count, 2)
                self.assertFalse(tx.prepared)

        # 同一台设备连续两次探测，第二次不能把第一轮多出来的回包当成新结果。
        tx = MockG3HidDevice(v2_mode=True, device_id="iT30ProS")
        self.assertEqual(probe_g3_device(tx), (True, "iT30ProS"))
        self.assertEqual(probe_g3_device(tx), (True, "iT30ProS"))
        self.assertEqual(tx.probe_count, 4)

        with patch.object(tx, "read_report", return_value=build_g3_frame(G3_RESP_PROBE_V2, b"iT30ProS")):
            with self.assertRaises(TransportError):
                probe_g3_device(tx)
        self.assertEqual(tx.probe_count, 4)

    def test_g2_flash_layout_overflow_and_partial_bootloader_overlap_blocked(self) -> None:
        from flasher.proto_g2 import G2ProtocolError, validate_g2_range_against_sectors

        xpro_sectors = parse_dfuse_memory_layout("@Internal Flash  /0x08000000/12*001Ka,52*001Kg")
        # 1) 合法区间 0x08003000..0x0800FFFF (52KB) -> 通过
        hits = validate_g2_range_against_sectors(xpro_sectors, 0x08003000, 52 * 1024)
        self.assertEqual(len(hits), 52)
        # 2) 越界溢出（如 68KB AD600Pro 试图刷入 64KB XPro-C）-> 必须硬阻断！
        with self.assertRaises(G2ProtocolError):
            validate_g2_range_against_sectors(xpro_sectors, 0x08003000, 68100)
        # 3) 部分跨过只读 Bootloader 区 (0x08002800..0x08004000) -> 必须硬阻断！
        with self.assertRaises(G2ProtocolError):
            validate_g2_range_against_sectors(xpro_sectors, 0x08002800, 6144)


class TestUsbReliability(unittest.TestCase):
    """使用合成数据注入故障，CI 无需原版固件或 USB 设备。"""

    @staticmethod
    def target(proto):
        from flasher.firmware_probe import FirmwareInfo

        data = bytes(range(256)) * 16
        if proto == "G3":
            name = "iT30ProC_V1.02.bin"
            fw = inspect_firmware(pack_g3_v2_container(data, name), filename=name)
            return fw, DeviceInfo("g3:0", "G3", 0x0483, 0x572B, "mock", "p", "G3",
                                  g3_v2=True, g3_device_id="iT30ProC")
        fmt, vid, pid = ("G1_FRI", 0x03EB, 0x2FEA) if proto == "G1" else ("G2_DFU", 0x0483, 0xDF11)
        fw = FirmwareInfo(proto, fmt, "test", len(data), len(data), "", "", payload=data)
        if proto == "G2":
            element = {"address": 0x08004000, "size": len(data), "data": data}
            fw.g2_targets = [{"alt_setting": 0, "elements": [element]}]
        return fw, DeviceInfo(f"{proto}:0", proto, vid, pid, "mock", "p", proto)

    def test_complete_with_synthetic_payload(self):
        for proto, tx in (("G1", MockG1XmegaDevice()), ("G2", MockG2Stm32DfuSeDevice()),
                          ("G3", MockG3HidDevice(v2_mode=True, device_id="iT30ProC"))):
            with self.subTest(proto=proto):
                fw, dev = self.target(proto)
                result = flash_firmware(fw, dev, transport=tx, verify=True)
                self.assertEqual(result["bytes_written"], fw.payload_size)

    def test_scan_id_survives_reordering_but_not_replacement(self):
        from types import SimpleNamespace
        from flasher import usb_transport as usb
        from flasher.godox_flash import _pick_device

        a = SimpleNamespace(bus=1, address=2, serial_number="a")
        b = SimpleNamespace(bus=1, address=3, serial_number="b")
        devices = [a, b]
        core = mock.Mock()
        core.find.side_effect = lambda **kw: devices if kw["idProduct"] == usb.G2_PID else []
        modules = {"hid": None, "usb": SimpleNamespace(core=core), "usb.core": core}
        with mock.patch.dict(sys.modules, modules), mock.patch.object(usb, "_get_pyusb_backend", return_value=None):
            selected = usb._scan_posix_devices()[1].id
            devices.reverse()
            self.assertEqual(_pick_device(usb._scan_posix_devices(), selected, "G2").serial_number, "b")
            b.serial_number = "replacement"
            with self.assertRaises(RuntimeError):
                _pick_device(usb._scan_posix_devices(), selected, "G2")

    def test_pyusb_reopens_selected_device_only(self):
        from types import SimpleNamespace
        from flasher import usb_transport as usb

        first = mock.Mock(bus=2, address=3, serial_number="a")
        second = mock.Mock(bus=2, address=4, serial_number="b")
        second.is_kernel_driver_active.return_value = False
        core, util = mock.Mock(), mock.Mock()
        modules = {"usb": SimpleNamespace(core=core, util=util), "usb.core": core, "usb.util": util}
        dev = DeviceInfo("g2:1", "G2", 0x0483, 0xDF11, "pyusb", "bus2:addr4", "G2", serial_number="b")
        with mock.patch.dict(sys.modules, modules), mock.patch.object(usb, "_get_pyusb_backend", return_value=None):
            core.find.return_value = [first, second]
            with usb.open_device_transport(dev):
                util.claim_interface.assert_called_once_with(second, 0)
            util.release_interface.assert_called_once_with(second, 0)
            for candidates in ([first], [mock.Mock(bus=2, address=4, serial_number="c")], [second, second]):
                core.find.return_value = candidates
                with self.assertRaises(TransportError):
                    usb.open_device_transport(dev)
            self.assertEqual(util.claim_interface.call_count, 1)
            core.find.return_value = [second]
            util.claim_interface.side_effect = OSError("busy")
            second.is_kernel_driver_active.return_value = True
            with self.assertRaisesRegex(TransportError, "busy"):
                usb.open_device_transport(dev)
            second.attach_kernel_driver.assert_called_once_with(0)

    def test_missing_posix_drivers_reported_separately(self):
        from flasher.usb_transport import _scan_posix_devices

        warnings = []
        with mock.patch.dict(sys.modules, {"hid": None, "usb": None, "usb.core": None}):
            self.assertEqual(_scan_posix_devices(diagnostics=warnings), [])
        self.assertIn("hidapi", warnings[0])
        self.assertIn("libusb", warnings[1])

    def test_open_error_reports_zero_bytes(self):
        history = []
        with mock.patch("flasher.engine.open_device_transport", side_effect=TransportError("busy")):
            with self.assertRaisesRegex(TransportError, "busy"):
                flash_firmware(*self.target("G1"), progress_cb=history.append)
        self.assertEqual(history[-1].failed_stage, "open")
        self.assertEqual(history[-1].done_bytes, 0)

    def test_g1_waits_for_idle_and_bounds_busy(self):
        from flasher.proto_g1 import G1Flasher, G1ProtocolError

        flasher = G1Flasher(MockG1XmegaDevice())
        with mock.patch.object(flasher, "get_status", side_effect=[(0, 0, 4), (0, 1, 4), (0, 0, 5)]) as status:
            flasher._wait_dnload_done("写入")
            self.assertEqual(status.call_count, 3)
        # 过渡态 dfuDNLOAD-SYNC(3) 必须继续等待而不是误报失败
        with mock.patch.object(flasher, "get_status", side_effect=[(0, 0, 3), (0, 0, 5)]) as status:
            flasher._wait_dnload_done("写入")
            self.assertEqual(status.call_count, 2)
        with mock.patch.object(flasher, "get_status", return_value=(0, 60000, 4)):
            with self.assertRaisesRegex(G1ProtocolError, "超时"):
                flasher._wait_dnload_done("写入", timeout_sec=0.02)
            with self.assertRaisesRegex(G1ProtocolError, "超时"):
                flasher.erase_chip(timeout_sec=0.02)

    def test_g1_waits_for_memory_and_page_selection(self):
        from flasher.proto_g1 import G1Flasher

        flasher = G1Flasher(MockG1XmegaDevice())
        for select in (flasher.select_memory_unit, flasher.select_page):
            with mock.patch.object(flasher, "get_status", side_effect=[(0, 1, 4), (0, 0, 5)]) as status:
                select(0)
                self.assertEqual(status.call_count, 2)

    def test_g2_busy_does_not_hide_error_or_outlast_deadline(self):
        from flasher.proto_g2 import G2Flasher, G2ProtocolError

        flasher = G2Flasher(MockG2Stm32DfuSeDevice())
        with mock.patch.object(flasher, "get_status", side_effect=[(3, 1, 4), (0, 0, 5)]):
            with self.assertRaisesRegex(G2ProtocolError, "bStatus=3"):
                flasher._wait_dnload_done("test")
        # 使用伪时钟：真实 sleep 在 Windows 上可能提前返回，导致循环在 deadline 内
        # 拿到第二次 (0, 0, 5) 而误判为成功（曾造成 7 次全量运行 3 次随机失败）。
        now = [100.0]

        def fake_sleep(sec: float) -> None:
            now[0] += max(0.02, sec)

        with mock.patch("flasher.proto_g2.time.monotonic", side_effect=lambda: now[0]), \
                mock.patch("flasher.proto_g2.time.sleep", side_effect=fake_sleep):
            with mock.patch.object(flasher, "get_status", side_effect=[(0, 50, 4), (0, 0, 5)]) as status:
                with self.assertRaisesRegex(G2ProtocolError, "超时"):
                    flasher._wait_dnload_done("test", timeout_sec=0.01)
                status.assert_called_once()

    def test_g2_lost_erase_ack_does_not_repeat_command(self):
        from flasher.proto_g2 import G2Flasher, G2ProtocolError

        flasher = G2Flasher(MockG2Stm32DfuSeDevice())
        with mock.patch.object(flasher, "dnload", wraps=flasher.dnload) as send, \
                mock.patch.object(flasher, "_wait_dnload_done", side_effect=G2ProtocolError("timeout")):
            with self.assertRaisesRegex(G2ProtocolError, "timeout"):
                flasher.erase_sector(0x08004000)
            send.assert_called_once()

    def test_dfu_short_write_stops_before_next_block(self):
        for proto, tx in (("G1", MockG1XmegaDevice()), ("G2", MockG2Stm32DfuSeDevice())):
            with self.subTest(proto=proto):
                history, writes = [], []
                original = tx.control_out

                def partial(bm, req, value, index, data, **kwargs):
                    if (proto == "G1" and data[:1] == b"\x01") or (proto == "G2" and value >= 2):
                        writes.append(data)
                        return len(data) - 1
                    return original(bm, req, value, index, data, **kwargs)

                with mock.patch.object(tx, "control_out", side_effect=partial):
                    with self.assertRaisesRegex(TransportError, "第 1 块.*短写"):
                        flash_firmware(*self.target(proto), transport=tx, progress_cb=history.append)
                self.assertEqual(len(writes), 1)
                self.assertEqual(history[-1].failed_stage, "write")
                self.assertEqual(history[-1].done_bytes, 0)

    def test_g3_short_fragment_reports_exact_location(self):
        class Partial(MockG3HidDevice):
            def write_report(self, data):
                if self._pending_block_idx == 1 and len(self._pending_buf) == 128:
                    return 64
                return super().write_report(data)

        tx = Partial(v2_mode=True, device_id="iT30ProC")
        history = []
        with self.assertRaisesRegex(TransportError, "第 2/4 块 分片 3/16.*64/65"):
            flash_firmware(*self.target("G3"), transport=tx, progress_cb=history.append)
        self.assertEqual(history[-1].done_bytes, 1024)
        self.assertEqual(history[-1].percent, history[-2].percent)
        self.assertEqual(len(tx.blocks), 1)

    def test_g3_cancel_after_sync_never_erases(self):
        tx = MockG3HidDevice(v2_mode=True, device_id="iT30ProC")
        with self.assertRaisesRegex(RuntimeError, "取消"):
            flash_firmware(*self.target("G3"), transport=tx, cancel_check=lambda: tx.saw_presync_zero)
        self.assertFalse(tx.prepared)

    def test_g3_lost_last_ack_keeps_confirmed_progress_and_blocks_rescan(self):
        waiting, resume = threading.Event(), threading.Event()

        class Disconnected(MockG3HidDevice):
            def read_report(self, timeout_ms=1000):
                if len(self.blocks) == 4:
                    waiting.set()
                    resume.wait(3)
                    raise OSError("disconnected")
                return super().read_report(timeout_ms)

        tx = Disconnected(v2_mode=True, device_id="iT30ProC")
        manager = FlasherManager()
        fw, dev = self.target("G3")
        with mock.patch("flasher.engine.scan_devices", return_value=[dev]) as scan:
            manager.list_devices()
            job = manager.start_job(fw, dev, transport=tx)
            try:
                self.assertTrue(waiting.wait(3))
                self.assertEqual(manager.list_devices(force_probe=True), [dev])
                with self.assertRaisesRegex(RuntimeError, "正在刷写"):
                    manager.list_devices(force_probe=True, allow_cached=False)
                scan.assert_called_once()
                progress = job.progress.percent
            finally:
                resume.set()
            deadline = time.monotonic() + 3
            while job.status == "running" and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(job.status, "error")
        self.assertEqual(job.progress.to_dict()["failed_stage"], "write")
        self.assertEqual(job.progress.done_bytes, 3072)
        self.assertEqual(job.progress.percent, progress)
        self.assertIn("第 4/4 块", job.error)
        self.assertIn("disconnected", job.error)
        self.assertEqual(sum("disconnected" in msg for msg in job.logs), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
