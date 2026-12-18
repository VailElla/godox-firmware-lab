# -*- coding: utf-8 -*-
"""Godox G1（Atmel XMEGA USB DFU / FLIP v2）刷写协议实现。

所有协议常量、帧格式、头/尾布局均基于 Atmel XMEGA USB DFU 协议规范与实机通信抓包实证：
静态解包反汇编实证：
- VID 0x03EB / PID 0x2FEA (atxmega128b1, .fri arch_flag==1)
- VID 0x03EB / PID 0x2FED (atxmega128a1u, .fri arch_flag!=1)
- 选 Memory Unit 0 (Flash): DFU_DNLOAD([0x06, 0x03, 0x00, 0x00])
- 全片擦除 (atmel_erase):   DFU_DNLOAD([0x04, 0x00, 0xFF]) -> 轮询 GETSTATUS 至 OK
- 切 64KB 页 (XMEGA 5B):    DFU_DNLOAD([0x06, 0x03, 0x01, page_hi, page_lo])
- 写块 (≤1024B, 不跨 64KB):
    header_len = 0x40 + (start_16 & 0x3F)
    header     = [0x01, 0x00, start_hi, start_lo, end_hi, end_lo] + 0x00*(header_len-6)
    footer     = 00 00 00 00 10 'D' 'F' 'U' 01 10 FF FF FF FF FF FF (16B)
    DFU_DNLOAD(header + chunk + footer) -> GETSTATUS
- 回读校验 (可选):
    DFU_DNLOAD([0x03, 0x00, start_hi, start_lo, end_hi, end_lo]) -> DFU_UPLOAD(len)
- 启动应用 (atmel_start_app):
    DFU_DNLOAD([0x04, 0x03, 0x01, 0x00, 0x00]) -> DFU_DNLOAD(b"")
"""
from __future__ import annotations

import time
from typing import Callable

from flasher.firmware_probe import FirmwareInfo
from flasher.usb_transport import DfuControlTransport, TransportError, usb_step

# 标准 USB DFU 1.1 请求码
DFU_DETACH = 0x00
DFU_DNLOAD = 0x01
DFU_UPLOAD = 0x02
DFU_GETSTATUS = 0x03
DFU_CLRSTATUS = 0x04
DFU_GETSTATE = 0x05
DFU_ABORT = 0x06

# DFU 状态码
STATE_DFU_IDLE = 2
STATE_DFU_DNLOAD_SYNC = 3
STATE_DFU_DNBUSY = 4
STATE_DFU_DNLOAD_IDLE = 5
STATE_DFU_ERROR = 10

# XMEGA DFU 16 字节尾部校验结构（实测帧格式）
ATMEL_XMEGA_FOOTER = bytes([
    0x00, 0x00, 0x00, 0x00,
    0x10, 0x44, 0x46, 0x55,  # 0x10, 'D', 'F', 'U'
    0x01, 0x10,
    0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
])

MAX_BLOCK_SIZE = 0x400  # XMEGA DFU 单块上限 1024 B


class G1ProtocolError(RuntimeError):
    """Godox G1 Atmel XMEGA DFU 协议错误。"""


def build_xmega_flash_packet(start_addr_16: int, chunk: bytes) -> bytes:
    """构造单次 Atmel XMEGA DFU 编程数据包。"""
    if not (1 <= len(chunk) <= MAX_BLOCK_SIZE):
        raise ValueError(f"G1 写块长度必须在 1..{MAX_BLOCK_SIZE} 之间，实际 {len(chunk)}")
    end_addr_16 = start_addr_16 + len(chunk) - 1
    if end_addr_16 > 0xFFFF:
        raise ValueError(
            f"G1 写块不得跨 64KB 页边界（start=0x{start_addr_16:04X}, len={len(chunk)}）"
        )

    header_len = 0x40 + (start_addr_16 & 0x3F)
    header = bytearray(header_len)
    header[0] = 0x01  # CMD_PROGRAM
    header[1] = 0x00  # XMEGA 强制 0x00
    header[2] = (start_addr_16 >> 8) & 0xFF
    header[3] = start_addr_16 & 0xFF
    header[4] = (end_addr_16 >> 8) & 0xFF
    header[5] = end_addr_16 & 0xFF
    return bytes(header) + chunk + ATMEL_XMEGA_FOOTER


def build_xmega_select_page(page: int) -> bytes:
    """构造 XMEGA 5 字节切页命令。"""
    return bytes([0x06, 0x03, 0x01, (page >> 8) & 0xFF, page & 0xFF])


def build_xmega_select_memory_unit(unit: int = 0) -> bytes:
    """构造 XMEGA 4 字节选择存储单元命令（unit=0 为 Flash）。"""
    return bytes([0x06, 0x03, 0x00, unit & 0xFF])


def build_xmega_erase_chip() -> bytes:
    """构造 XMEGA 全片擦除命令。"""
    return bytes([0x04, 0x00, 0xFF])


def build_xmega_read_cmd(start_addr_16: int, length: int) -> bytes:
    """构造 XMEGA Flash 回读准备命令。"""
    end_addr_16 = start_addr_16 + length - 1
    return bytes([
        0x03,
        0x00,
        (start_addr_16 >> 8) & 0xFF,
        start_addr_16 & 0xFF,
        (end_addr_16 >> 8) & 0xFF,
        end_addr_16 & 0xFF,
    ])


def build_xmega_start_app() -> bytes:
    """构造 XMEGA 启动应用命令。"""
    return bytes([0x04, 0x03, 0x01, 0x00, 0x00])


class G1Flasher:
    """Godox G1 (ATxmega USB DFU) 刷写状态机。"""

    def __init__(self, transport: DfuControlTransport, *, interface: int = 0):
        self.tx = transport
        self.interface = interface
        self._transaction = 0

    def _next_tx(self) -> int:
        val = self._transaction & 0xFFFF
        self._transaction = (self._transaction + 1) & 0xFFFF
        return val

    def dnload(self, data: bytes, *, timeout_ms: int = 5000) -> int:
        return self.tx.checked_dnload(DFU_DNLOAD, self._next_tx(), self.interface, data, timeout_ms)

    def upload(self, length: int, *, timeout_ms: int = 5000) -> bytes:
        return self.tx.control_in(
            0xA1, DFU_UPLOAD, self._next_tx(), self.interface, length, timeout_ms=timeout_ms
        )

    def get_status(self, *, timeout_ms: int = 5000) -> tuple[int, int, int]:
        """返回 (bStatus, bwPollTimeout_ms, bState)。"""
        raw = self.tx.control_in(0xA1, DFU_GETSTATUS, 0, self.interface, 6, timeout_ms=timeout_ms)
        if len(raw) < 6:
            raise G1ProtocolError(f"DFU_GETSTATUS 返回长度不足: {len(raw)}B")
        b_status = raw[0]
        poll_ms = raw[1] | (raw[2] << 8) | (raw[3] << 16)
        b_state = raw[4]
        return b_status, poll_ms, b_state

    def clr_status(self) -> None:
        self.tx.control_out(0x21, DFU_CLRSTATUS, 0, self.interface, b"", timeout_ms=2000)

    def abort(self) -> None:
        self.tx.control_out(0x21, DFU_ABORT, 0, self.interface, b"", timeout_ms=2000)

    def make_idle(self) -> None:
        """确保 Bootloader 处于 dfuIDLE 状态（对齐 dfu_make_idle）。"""
        for _ in range(5):
            status, _poll, state = self.get_status()
            if state == STATE_DFU_IDLE and status == 0:
                return
            if state == STATE_DFU_ERROR or status != 0:
                self.clr_status()
            else:
                self.abort()
        status, _poll, state = self.get_status()
        if state != STATE_DFU_IDLE or status != 0:
            raise G1ProtocolError(f"无法使 G1 设备进入 dfuIDLE（state={state}, status={status}）")

    def select_memory_unit(self, unit: int = 0) -> None:
        self.dnload(build_xmega_select_memory_unit(unit))
        status, _poll, state = self.get_status()
        if status != 0:
            if state == STATE_DFU_ERROR:
                self.clr_status()
            raise G1ProtocolError(f"选择 Flash 存储单元失败（status={status}, state={state}）")

    def select_page(self, page: int) -> None:
        self.dnload(build_xmega_select_page(page))
        status, _poll, state = self.get_status()
        if status != 0:
            if state == STATE_DFU_ERROR:
                self.clr_status()
            raise G1ProtocolError(f"切换 64KB 页 {page} 失败（status={status}, state={state}）")

    def _wait_write_done(self, addr: int, timeout_sec: float = 15.0) -> None:
        # 部分设备会连续返回 BUSY，不能将 status=0 当作已写入。
        deadline = time.monotonic() + timeout_sec
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise G1ProtocolError(f"G1 写入 0x{addr:05X} 等待就绪超时")
            status, poll_ms, state = self.get_status(timeout_ms=max(1, min(5000, int(remaining * 1000))))
            if status == 0 and state in (STATE_DFU_IDLE, STATE_DFU_DNLOAD_IDLE):
                return
            if status == 0 and state == STATE_DFU_DNBUSY:
                time.sleep(min(max(0.005, poll_ms / 1000), max(0, deadline - time.monotonic())))
                continue
            if state == STATE_DFU_ERROR:
                self.clr_status()
            raise G1ProtocolError(f"写入地址 0x{addr:05X} 失败（bStatus={status}, bState={state}）")

    def erase_chip(self, *, timeout_sec: float = 20.0, poll_sleep: float = 0.1) -> None:
        """执行全片擦除并轮询至完成。"""
        self.dnload(build_xmega_erase_chip(), timeout_ms=5000)
        deadline = time.monotonic() + timeout_sec
        err_retries = 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise G1ProtocolError("G1 全片擦除轮询超时")
            try:
                status, poll_ms, state = self.get_status(timeout_ms=max(1, min(5000, int(remaining * 1000))))
            except TransportError as exc:
                err_retries += 1
                if err_retries > 10 or time.monotonic() > deadline:
                    raise G1ProtocolError(f"G1 全片擦除轮询超时：{exc}") from exc
                time.sleep(poll_sleep)
                continue

            if status == 0 and state in (STATE_DFU_IDLE, STATE_DFU_DNLOAD_IDLE):
                return
            # 擦除进行中：bStatus==9 (errUNKNOWN) & bState==4 (dfuDNBUSY) 需继续等待
            if state == STATE_DFU_DNBUSY and status in (0, 9):
                time.sleep(min(max(poll_sleep, poll_ms / 1000), max(0, deadline - time.monotonic())))
                continue
            if state == STATE_DFU_ERROR:
                self.clr_status()
            raise G1ProtocolError(f"G1 全片擦除失败（bStatus={status}, bState={state}）")

    def start_app(self) -> None:
        """发送启动应用命令并触发复位。"""
        self.dnload(build_xmega_start_app())
        try:
            # 紧跟 0 字节 DNLOAD 触发设备复位，期间 USB 可能立即断开，属正常现象
            self.dnload(b"", timeout_ms=2000)
        except TransportError:
            pass

    def flash(
        self,
        fw: FirmwareInfo,
        *,
        verify: bool = False,
        progress_cb: Callable[[str, int, int, str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> dict[str, int]:
        """执行完整的 G1 刷写流程。"""
        payload = fw.payload
        base = fw.base_addr or 0
        total = len(payload)
        if total == 0:
            raise G1ProtocolError("G1 固件镜像为空")

        def report(stage: str, done: int, tot: int, msg: str) -> None:
            if progress_cb:
                progress_cb(stage, done, tot, msg)

        report("init", 0, total, "初始化 G1 Atmel XMEGA DFU 状态机")
        self.make_idle()
        self.select_memory_unit(0)

        if cancel_check and cancel_check():
            raise G1ProtocolError("刷写已在擦除前取消")

        report("erase", 0, total, "正在全片擦除 ATxmega Flash...")
        with usb_step("G1 全片擦除"):
            self.erase_chip()
        report("erase", 0, total, "Flash 擦除完成")

        report("write", 0, total, "开始写入 G1 Flash")
        # 分块写入：每块 ≤ 1024B 且不跨 64KB 页边界
        cur_page = -1
        written = 0
        block_count = 0
        while written < total:
            if cancel_check and cancel_check():
                raise G1ProtocolError("用户中止了 G1 刷写（注意：芯片已擦除，请重新完整刷入）")

            abs_addr = base + written
            page = abs_addr >> 16
            offset_16 = abs_addr & 0xFFFF
            if page != cur_page:
                self.select_page(page)
                cur_page = page

            # 限制单块不超过 1024B 且不跨 64KB 页
            room_in_page = 0x10000 - offset_16
            chunk_len = min(MAX_BLOCK_SIZE, total - written, room_in_page)
            chunk = payload[written : written + chunk_len]

            pkt = build_xmega_flash_packet(offset_16, chunk)
            with usb_step(f"G1 写入第 {block_count + 1} 块，地址 0x{abs_addr:05X}"):
                self.dnload(pkt)
                self._wait_write_done(abs_addr)

            written += chunk_len
            block_count += 1
            report(
                "write",
                written,
                total,
                f"正在写入 G1 Flash ({written}/{total} 字节)",
            )

        # 可选回读校验
        verified = 0
        if verify:
            report("verify", 0, total, "开始回读 G1 Flash")
            cur_page = -1
            while verified < total:
                abs_addr = base + verified
                page = abs_addr >> 16
                offset_16 = abs_addr & 0xFFFF
                if page != cur_page:
                    self.select_page(page)
                    cur_page = page

                room_in_page = 0x10000 - offset_16
                chunk_len = min(MAX_BLOCK_SIZE, total - verified, room_in_page)
                with usb_step(f"G1 回读 0x{abs_addr:05X}"):
                    self.dnload(build_xmega_read_cmd(offset_16, chunk_len))
                    read_back = self.upload(chunk_len)
                expected = payload[verified : verified + chunk_len]
                if read_back != expected:
                    raise G1ProtocolError(
                        f"G1 回读校验失败（地址 0x{abs_addr:05X}，读回 {len(read_back)}B 与预期不符）"
                    )
                verified += chunk_len
                report("verify", verified, total, f"正在回读校验 ({verified}/{total} 字节)")

        report("reset", total, total, "刷写完成，正在重启设备进入应用固件")
        self.start_app()
        report("done", total, total, "G1 刷写成功")
        return {"bytes_written": written, "blocks": block_count, "verified": verified}
