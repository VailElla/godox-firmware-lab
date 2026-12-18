# -*- coding: utf-8 -*-
"""Godox G3（STM32 / AT32 USB HID IAP）刷写协议实现。

严格对齐 G3 USB HID 65 字节命令帧格式与传输状态机（实机 USB 通信互操作规范）：
- VID 0x0483 / PID 0x572B（100% 免驱 USB HID）
- 65 字节输出报告：[0x00, 0xAA, 0x55, cmd, payload..., 0x00..., BE32(sum(frame[1:61]))]
- 握手探测：发送 cmd=0xA0（空 payload）两次；收到 cmd=0xA1 即 V2.0 设备并解析前 32B device_id
- 刷写序列：
    1) 发送 1 包 65B 全 0 预同步报告 + 延时 20ms
    2) 发送 cmd=0x00（准备/擦除）-> 等 ACK
    3) 发送 cmd=0x02（启动传输）-> 等 ACK
    4) 按 1024B 分块（尾部不足填 0xFF，累加和含 0xFF 填充）：
       - Legacy: cmd = 0x04 if total_blocks <= 0xFF else (0x04 | ((idx >> 4) & 0xF0))
                 payload = bytes([idx & 0xFF]) + BE32(blk_sum)
       - V2.0:   cmd = 0x08
                 payload = BE32(idx) + BE32(blk_sum)
       - 紧跟 16 包 65B 数据报告：[0x00] + block_1024[k*64 : (k+1)*64]
       - 等待设备 ACK 响应帧（校验 AA 55 头与 60B 累加和）
"""
from __future__ import annotations

import struct
import time
from typing import Callable

from flasher import usb_transport
from flasher.firmware_probe import FirmwareInfo, g3_device_id_matches_firmware
from flasher.usb_transport import HidTransport, TransportError

G3_REPORT_SIZE = 65      # 1B ReportID (0x00) + 64B HID payload
G3_BLOCK_SIZE = 1024     # 每块 1024 字节 = 16 × 64 字节 HID 数据包
G3_CMD_PREPARE = 0x00
G3_CMD_START = 0x02
G3_CMD_BLOCK_LEGACY = 0x04
G3_CMD_BLOCK_V2 = 0x08
G3_CMD_PROBE = 0xA0
G3_RESP_PROBE_V2 = 0xA1


class G3ProtocolError(RuntimeError):
    """Godox G3 USB HID IAP 协议错误。"""


def build_g3_frame(cmd: int, payload: bytes = b"") -> bytes:
    """构造 65 字节 G3 HID 命令报告。"""
    if len(payload) > 57:
        raise ValueError(f"G3 命令 payload 长度不得超过 57 字节，实际 {len(payload)}")
    buf = bytearray(G3_REPORT_SIZE)
    buf[0] = 0x00
    buf[1] = 0xAA
    buf[2] = 0x55
    buf[3] = cmd & 0xFF
    if payload:
        buf[4 : 4 + len(payload)] = payload
    csum = sum(buf[1:61]) & 0xFFFFFFFF
    struct.pack_into(">I", buf, 61, csum)
    return bytes(buf)


def parse_g3_response(raw: bytes) -> tuple[int, bytes] | None:
    """解析并校验设备返回的 G3 HID 响应帧（兼容 64B 裸帧与 65B 带 0x00 ReportID 帧）。

    校验通过返回 ``(resp_cmd, payload_57b)``；无效包或校验和不符返回 None。
    """
    if not raw:
        return None
    if len(raw) >= 65 and raw[0] == 0x00 and raw[1] == 0xAA and raw[2] == 0x55:
        body = raw[1:65]
    elif len(raw) >= 64 and raw[0] == 0xAA and raw[1] == 0x55:
        body = raw[:64]
    else:
        return None

    expected = sum(body[0:60]) & 0xFFFFFFFF
    actual = struct.unpack_from(">I", body, 60)[0]
    if actual != expected:
        return None
    return body[2], bytes(body[3:60])


def build_g3_block_header(
    block_idx: int,
    total_blocks: int,
    block_1024: bytes,
    *,
    v2_mode: bool,
) -> bytes:
    """构造单块 1024B 对应的块头 65B 报告。"""
    if len(block_1024) != G3_BLOCK_SIZE:
        raise ValueError(f"block_1024 必须恰好 1024 字节，实际 {len(block_1024)}")
    blk_sum = sum(block_1024) & 0xFFFFFFFF
    if v2_mode:
        cmd = G3_CMD_BLOCK_V2
        payload = struct.pack(">II", block_idx & 0xFFFFFFFF, blk_sum)
    else:
        if total_blocks > 0xFF:
            cmd = G3_CMD_BLOCK_LEGACY | ((block_idx >> 4) & 0xF0)
        else:
            cmd = G3_CMD_BLOCK_LEGACY
        payload = bytes([block_idx & 0xFF]) + struct.pack(">I", blk_sum)
    return build_g3_frame(cmd, payload)


def pad_g3_block(chunk: bytes) -> bytes:
    """将不足 1024B 的末尾数据块以 0xFF 补齐（与原厂 G3 EOF 填充规则完全一致）。"""
    if len(chunk) == G3_BLOCK_SIZE:
        return chunk
    if len(chunk) > G3_BLOCK_SIZE:
        raise ValueError(f"块长度超过 1024B: {len(chunk)}")
    return chunk + b"\xFF" * (G3_BLOCK_SIZE - len(chunk))


def _send_report(transport: HidTransport, data: bytes, label: str) -> None:
    with usb_transport.usb_step(label):
        sent = transport.write_report(data)
        if sent != len(data):
            raise usb_transport.TransportError(f"HID 短写（实际 {sent}/{len(data)} 字节），已停止传输")


def probe_g3_device(
    transport: HidTransport,
    *,
    timeout_ms: int = 420,
    retries: int = 2,
) -> tuple[bool, str]:
    """向已打开的 G3 HID 设备发送 `AA 55 A0` 探测帧，可靠判定 Legacy vs V2.0。

    先排空残留 HID 输入包，再执行最多 ``retries`` 轮握手（首轮连发 2 次 0xA0，与原厂
    握手阶段连发 2 次 0xA0 探针；若首轮未响应再补发 1 轮，杜绝新插设备因枚举延迟被误判降级为 Legacy）。
    返回 ``(is_v2, device_id)``。
    """
    # 首轮连发两次 A0，上一轮往往还剩一个 A1。只有本轮发送探针后的回复能证明设备身份。
    for _ in range(16):
        if not transport.read_report(timeout_ms=5):
            break
    else:
        raise TransportError("G3 探测前无法排空旧报告，请重新连接设备")

    frame = build_g3_frame(G3_CMD_PROBE)
    rounds = max(1, int(retries))
    per_round_ms = max(80, int(timeout_ms) // rounds)
    for rnd in range(rounds):
        # 首轮连续发送 2 次 A0 探针；重试轮补发 1 次
        send_n = 2 if rnd == 0 else 1
        for _ in range(send_n):
            _send_report(transport, frame, "G3 探测 A0")

        deadline = time.monotonic() + (per_round_ms / 1000.0)
        while time.monotonic() < deadline:
            rem_ms = max(10, int((deadline - time.monotonic()) * 1000))
            raw = transport.read_report(timeout_ms=min(rem_ms, 80))
            if not raw:
                continue
            parsed = parse_g3_response(raw)
            if parsed is None:
                continue
            cmd, payload = parsed
            if cmd == G3_RESP_PROBE_V2:
                raw_id = payload[:32].split(b"\x00", 1)[0]
                # 无效的 A1 仍表明是 V2。不能把坏字节替换后再归一化成合法型号。
                try:
                    dev_id = raw_id.decode("utf-8")
                except UnicodeDecodeError:
                    return True, ""
                if not dev_id.isprintable() or sum(c.isascii() and c.isalnum() for c in dev_id) < 2:
                    return True, ""
                dev_id = dev_id.strip()
                return True, dev_id
    return False, ""


class G3Flasher:
    """Godox G3 (USB HID IAP) 刷写状态机。"""

    def __init__(self, transport: HidTransport):
        self.tx = transport

    def _drain_rx(self) -> None:
        """清空开刷前 HID 缓冲中可能残留的旧帧。"""
        for _ in range(8):
            raw = self.tx.read_report(timeout_ms=5)
            if not raw:
                break

    def _wait_ack(
        self,
        step_name: str,
        *,
        timeout_sec: float = 10.0,
        poll_ms: int = 400,
        cancel_check: Callable[[], bool] | None = None,
        heartbeat_cb: Callable[[float], None] | None = None,
    ) -> tuple[int, bytes]:
        """等待并验证设备返回的 G3 ACK 帧（自动跳过残留的 0xA1 探针回包）。"""
        t0 = time.monotonic()
        deadline = t0 + timeout_sec
        last_hb = t0
        last_unparsed: bytes = b""
        while time.monotonic() < deadline:
            if cancel_check and cancel_check():
                raise G3ProtocolError(f"用户中止了 G3 刷写（阶段：{step_name}）")
            now = time.monotonic()
            if heartbeat_cb and (now - last_hb) >= 2.0:
                last_hb = now
                heartbeat_cb(now - t0)
            rem_ms = max(10, int((deadline - now) * 1000))
            try:
                raw = self.tx.read_report(timeout_ms=min(rem_ms, max(50, int(poll_ms))))
            except (usb_transport.TransportError, OSError) as exc:
                raise G3ProtocolError(
                    f"G3 {step_name} 等待 ACK 时通信中断（已等待 {time.monotonic() - t0:.3f}s）：{exc}"
                ) from exc
            if not raw:
                continue
            parsed = parse_g3_response(raw)
            if parsed is None:
                if any(raw):
                    last_unparsed = bytes(raw[:16])
                continue
            resp_cmd, payload = parsed
            if resp_cmd == G3_RESP_PROBE_V2:
                # 忽略残留握手包
                continue
            return resp_cmd, payload
        hint = f"（末次非标准回包前缀: {last_unparsed.hex()}）" if last_unparsed else ""
        raise G3ProtocolError(f"G3 {step_name} 等待设备 ACK 超时（{timeout_sec:.1f}s）{hint}")

    def flash(
        self,
        fw: FirmwareInfo,
        *,
        v2_mode: bool | None = None,
        device_id: str = "",
        force: bool = False,
        progress_cb: Callable[[str, int, int, str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> dict[str, int | bool | str]:
        """执行完整的 Godox G3 HID 刷写流程。"""
        payload = fw.payload
        total_bytes = len(payload)
        if total_bytes <= 0:
            raise G3ProtocolError("G3 固件有效 payload 为空")

        def report(stage: str, done: int, tot: int, msg: str) -> None:
            if progress_cb:
                progress_cb(stage, done, tot, msg)

        # 1. 开刷前永远对真实打开的 HID 句柄执行实时 A0 握手复核（防缓存陈旧/插错设备/误降级）
        expected_v2 = v2_mode
        expected_id = (device_id or "").strip()
        report("init", 0, total_bytes, "正在开刷前实时复核 G3 硬件协议与型号 ID (A0 握手)...")
        live_v2, live_id = probe_g3_device(self.tx, timeout_ms=420, retries=2)
        live_id = (live_id or "").strip()

        if expected_v2 is False and live_v2:
            raise G3ProtocolError(
                f"硬件实时复核冲突：此前状态为 G3 Legacy，但当前实际接入的是 G3 V2.0 设备 ('{live_id or '未知'}')！"
                "已中止擦除写入以防降级变砖，请重新扫描设备。"
            )
        if expected_v2 is True and not live_v2:
            raise G3ProtocolError(
                f"硬件实时复核失败：预期为 G3 V2.0 设备 ('{expected_id or '未知'}')，"
                "但开刷前 A0 握手未收到 V2.0 响应。已拒绝降级按 Legacy 写入以防变砖，请重新插拔数据线！"
            )
        if live_v2 and not live_id:
            raise G3ProtocolError("G3 V2.0 实时握手未返回有效型号 ID，已中止刷写，请重新扫描设备。")
        if live_v2 and expected_id and live_id.lower() != expected_id.lower():
            raise G3ProtocolError(
                f"硬件实时复核发现设备已更换：预期 '{expected_id}'，实测 '{live_id}'，已中止刷写防变砖！"
            )

        v2_mode = live_v2
        device_id = live_id

        # 2. 再次安全复核 V2.0 设备与容器/文件名严格主干匹配（防绕过预检直接调用）
        if v2_mode and not force:
            if not device_id or not g3_device_id_matches_firmware(device_id, fw):
                if fw.g3_is_v2_container:
                    raise G3ProtocolError(
                        f"G3 V2.0 设备 ID '{device_id or '未知'}' 与固件容器内嵌名 "
                        f"'{fw.g3_container_name}'（文件 '{fw.filename}'）不匹配，已阻止写入！"
                    )
                raise G3ProtocolError(
                    f"G3 V2.0 设备 '{device_id or '未知'}' 需要匹配的 V2.0 容器固件"
                    f"（当前裸文件 '{fw.filename}' 主干不匹配，已阻止写入）"
                )
        elif (not v2_mode) and fw.g3_is_v2_container and not force:
            raise G3ProtocolError(
                f"固件 '{fw.filename}' 为 G3 V2.0 容器（内嵌名 '{fw.g3_container_name}'），"
                "但实测设备未响应 V2.0 握手（表现为 G3 Legacy）。已拒绝降级擦写以防变砖！"
            )

        total_blocks = (total_bytes + G3_BLOCK_SIZE - 1) // G3_BLOCK_SIZE
        if not v2_mode and total_blocks > 4096:
            raise G3ProtocolError(
                f"G3 Legacy 协议块号上限 4096 块 (4 MiB)，当前文件需 {total_blocks} 块"
            )

        proto_label = f"G3 V2.0 ({device_id or 'A1'})" if v2_mode else "G3 Legacy"
        report(
            "init",
            0,
            total_bytes,
            f"已锁定 {proto_label}，有效固件 {total_bytes} 字节（共 {total_blocks} 块）",
        )

        if cancel_check and cancel_check():
            raise G3ProtocolError("刷写已在开始前取消")

        self._drain_rx()

        # 3. 预同步 65B 全 0 报告 + 50ms 延时（对应原厂 state 2 + state 3，兼容慢速大容量 V2.0 Bootloader）
        _send_report(self.tx, bytes(G3_REPORT_SIZE), "G3 预同步")
        time.sleep(0.05)

        # 4. cmd=0x00 准备/擦除（state 4 & 5；iT30Pro / iT32 / V100 / X3Pro 等 672~1900 块大容量 Flash 擦除可达 15~40s）
        erase_timeout = max(45.0, 25.0 + total_blocks * 0.03)
        report("erase", 0, total_bytes, f"发送准备/擦除指令 (cmd=0x00，最长等待 {erase_timeout:.0f}s)...")
        if cancel_check and cancel_check():
            raise G3ProtocolError("已在擦除前取消")
        _send_report(self.tx, build_g3_frame(G3_CMD_PREPARE), "G3 准备/擦除")
        self._wait_ack(
            "准备/擦除 (cmd=0x00)",
            timeout_sec=erase_timeout,
            poll_ms=500,
            cancel_check=cancel_check,
            heartbeat_cb=lambda sec: report(
                "erase", 0, total_bytes, f"设备正在擦除 Flash，请勿断开 USB（已等待 {sec:.0f}s）..."
            ),
        )

        # 5. cmd=0x02 开始写入（state 6 & 7）
        report("erase", 0, total_bytes, "设备擦除完成，发送开始传输指令 (cmd=0x02)...")
        _send_report(self.tx, build_g3_frame(G3_CMD_START), "G3 启动传输")
        self._wait_ack("启动传输 (cmd=0x02)", timeout_sec=12.0, cancel_check=cancel_check)

        # 6. 逐 1024B 块发送（state 8 & 9）
        report("write", 0, total_bytes, f"开始发送 {total_blocks} 块数据")
        sent_bytes = 0
        for blk_idx in range(total_blocks):
            if cancel_check and cancel_check():
                raise G3ProtocolError("用户中止了 G3 刷写（注意：芯片已擦除，请重新完整刷入）")

            raw_chunk = payload[blk_idx * G3_BLOCK_SIZE : (blk_idx + 1) * G3_BLOCK_SIZE]
            block_1024 = pad_g3_block(raw_chunk)
            hdr_frame = build_g3_block_header(blk_idx, total_blocks, block_1024, v2_mode=v2_mode)

            # 发块头
            block_label = f"G3 第 {blk_idx + 1}/{total_blocks} 块"
            _send_report(self.tx, hdr_frame, f"{block_label} 块头")
            # 连发 16 包 65B 数据报告
            for sub in range(16):
                pkt = b"\x00" + block_1024[sub * 64 : (sub + 1) * 64]
                _send_report(self.tx, pkt, f"{block_label} 分片 {sub + 1}/16")

            # 等该块 ACK
            self._wait_ack(
                f"第 {blk_idx + 1}/{total_blocks} 块",
                timeout_sec=10.0,
                cancel_check=cancel_check,
            )
            sent_bytes = min(total_bytes, (blk_idx + 1) * G3_BLOCK_SIZE)
            report(
                "write",
                sent_bytes,
                total_bytes,
                f"正在写入 {proto_label} ({blk_idx + 1}/{total_blocks} 块 · {sent_bytes}/{total_bytes} 字节)",
            )

        report("done", total_bytes, total_bytes, f"{proto_label} 刷写成功")
        return {
            "bytes_written": total_bytes,
            "blocks": total_blocks,
            "v2_mode": v2_mode,
            "device_id": device_id,
        }
