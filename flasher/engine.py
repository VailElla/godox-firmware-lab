# -*- coding: utf-8 -*-
"""Godox G1 / G2 / G3 统一刷写调度引擎与异步任务管理器。

同时供 CLI (`flasher/godox_flash.py`) 与 Aurora Studio Web API (`studio/server.py`) 复用。
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from flasher.firmware_probe import FirmwareInfo, check_compatibility, inspect_firmware
from flasher.proto_g1 import G1Flasher
from flasher.proto_g2 import G2Flasher
from flasher.proto_g3 import G3Flasher
from flasher.usb_transport import (
    DeviceInfo,
    DfuControlTransport,
    HidTransport,
    TransportError,
    open_device_transport,
    scan_devices,
)


@dataclass
class FlashProgress:
    """刷写进度快照。"""

    stage: str = "idle"          # "idle" | "init" | "erase" | "write" | "verify" | "reset" | "done" | "error" | "cancelled"
    done_bytes: int = 0
    total_bytes: int = 0
    percent: float = 0.0
    message: str = ""
    elapsed_sec: float = 0.0
    failed_stage: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "done_bytes": self.done_bytes,
            "total_bytes": self.total_bytes,
            "percent": round(self.percent, 1),
            "message": self.message,
            "elapsed_sec": round(self.elapsed_sec, 2),
            "failed_stage": self.failed_stage,
        }


def _compute_percent(stage: str, done: int, total: int) -> float:
    if stage == "done":
        return 100.0
    if stage == "reset":
        return 98.0
    if stage == "init":
        return 2.0
    if stage == "erase":
        if total > 0 and done > 0 and done <= total:
            return 3.0 + 12.0 * (done / total)
        return 8.0
    if stage == "write":
        ratio = (done / total) if total > 0 else 0.0
        return 15.0 + 75.0 * min(1.0, max(0.0, ratio))
    if stage == "verify":
        ratio = (done / total) if total > 0 else 0.0
        return 90.0 + 8.0 * min(1.0, max(0.0, ratio))
    return 0.0


def flash_firmware(
    fw: FirmwareInfo,
    dev: DeviceInfo,
    *,
    verify: bool = False,
    force: bool = False,
    dry_run: bool = False,
    expected_g3_v2: bool | None = None,
    transport: HidTransport | DfuControlTransport | None = None,
    progress_cb: Callable[[FlashProgress], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """统一刷写入口：自动执行兼容性预检并按协议分派给 G1 / G2 / G3 引擎。"""
    t0 = time.monotonic()
    last = FlashProgress(stage="open", total_bytes=fw.payload_size, message="打开 USB 设备")

    def emit_log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    def emit_progress(stage: str, done: int, total: int, msg: str) -> None:
        nonlocal last
        last = FlashProgress(
            stage=stage, done_bytes=done, total_bytes=total,
            percent=_compute_percent(stage, done, total), message=msg,
            elapsed_sec=time.monotonic() - t0,
        )
        if progress_cb:
            progress_cb(last)
        if stage in ("init", "erase", "reset", "done", "error", "cancelled"):
            emit_log(msg)

    # 1. 安全预检
    compat = check_compatibility(fw, dev, force=force, expected_g3_v2=expected_g3_v2)
    for w in compat["warnings"]:
        emit_log(f"[注意] {w}")
    if not compat["compatible"]:
        err_text = "；".join(compat["reasons"])
        emit_progress("error", 0, fw.payload_size, err_text)
        raise RuntimeError(err_text)

    # 2. Dry-Run 演练模式（不触碰真实 Flash，完整走通校验与分块统计）
    if dry_run:
        emit_log(
            f"[演练模式] 协议={fw.protocol}, 格式={fw.format_id}, "
            f"目标设备={dev.description} (0x{dev.vid:04X}:0x{dev.pid:04X})"
        )
        emit_progress("init", 0, fw.payload_size, "[演练] 预检通过，模拟擦除与写入...")
        emit_progress("erase", 1, 1, "[演练] 模拟擦除完成")
        emit_progress("write", fw.payload_size, fw.payload_size, f"[演练] 模拟写入 {fw.payload_size} 字节")
        if verify:
            emit_progress("verify", fw.payload_size, fw.payload_size, "[演练] 模拟回读校验一致")
        emit_progress("done", fw.payload_size, fw.payload_size, "[演练] 预演完成（未向硬件写入任何数据）")
        return {
            "dry_run": True,
            "protocol": fw.protocol,
            "bytes_written": fw.payload_size,
            "elapsed_sec": round(time.monotonic() - t0, 2),
        }

    # 3. 打开底层传输（若外部已传入 Mock 传输则直接复用且不代为关闭）
    owned_tx = transport is None
    tx = transport
    try:
        if tx is None:
            tx = open_device_transport(dev)
        if fw.protocol == "G1":
            if not isinstance(tx, DfuControlTransport):
                raise TransportError("G1 协议需要 USB DFU Control 传输通道")
            stats = G1Flasher(tx).flash(
                fw,
                verify=verify,
                progress_cb=emit_progress,
                cancel_check=cancel_check,
            )
        elif fw.protocol == "G2":
            if not isinstance(tx, DfuControlTransport):
                raise TransportError("G2 协议需要 USB DFU Control 传输通道")
            stats = G2Flasher(tx).flash(
                fw,
                verify=verify,
                progress_cb=emit_progress,
                cancel_check=cancel_check,
            )
        elif fw.protocol == "G3":
            if not isinstance(tx, HidTransport):
                raise TransportError("G3 协议需要 USB HID 传输通道")
            stats = G3Flasher(tx).flash(
                fw,
                v2_mode=dev.g3_v2,
                device_id=dev.g3_device_id,
                force=force,
                progress_cb=emit_progress,
                cancel_check=cancel_check,
            )
        else:
            raise RuntimeError(f"未知协议类型: {fw.protocol}")
        return {
            "dry_run": False,
            "protocol": fw.protocol,
            **stats,
            "elapsed_sec": round(time.monotonic() - t0, 2),
        }
    except Exception as exc:
        # 只统计已确认的数据。擦除阶段的计数是扇区数，不能当成已写字节。
        elapsed = time.monotonic() - t0
        done = last.done_bytes if last.stage in ("write", "verify", "reset") else 0
        stage_name = {"open": "打开设备", "init": "初始化", "erase": "擦除",
                      "write": "写入", "verify": "回读", "reset": "复位"}.get(last.stage, last.stage)
        message = f"{fw.protocol} {stage_name}阶段（累计 {elapsed:.2f}s）：{exc}"
        if last.stage in ("write", "verify"):
            message += f"；本阶段已确认 {done}/{fw.payload_size} 字节"
        if progress_cb:
            progress_cb(FlashProgress(
                stage="error", failed_stage=last.stage, done_bytes=done, total_bytes=fw.payload_size,
                percent=last.percent, message=message, elapsed_sec=elapsed,
            ))
        emit_log(message)
        raise
    finally:
        if owned_tx and tx is not None:
            tx.close()


@dataclass
class FlashJob:
    """后台异步刷写任务状态（供 Web UI 轮询）。"""

    job_id: str
    firmware: dict[str, Any]
    device: dict[str, Any]
    status: str = "queued"      # "queued" | "running" | "done" | "error" | "cancelled"
    progress: FlashProgress = field(default_factory=FlashProgress)
    logs: list[str] = field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str = ""
    created_at: float = field(default_factory=time.time)
    _cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "firmware": self.firmware,
            "device": self.device,
            "progress": self.progress.to_dict(),
            "logs": list(self.logs[-80:]),
            "result": self.result,
            "error": self.error,
        }


class FlasherManager:
    """线程安全的刷写任务管理器（防并发写同一 USB 设备）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, FlashJob] = {}
        self._active_job_id: str | None = None
        self._last_scan: list[DeviceInfo] = []
        self.scan_warnings: list[str] = []

    def list_devices(self, *, probe_g3: bool = True, force_probe: bool = False,
                     allow_cached: bool = True) -> list[DeviceInfo]:
        # 扫描和任务启动共用锁，防止另一个浏览器标签页在传输中抢读 HID 应答。
        with self._lock:
            if self._active_job_id:
                if not allow_cached:
                    raise RuntimeError("正在刷写，请等待当前任务结束后再启动新任务")
                return list(self._last_scan)
            warnings: list[str] = []
            devices = scan_devices(probe_g3=probe_g3, force_probe=force_probe, diagnostics=warnings)
            self._last_scan = list(devices)
            self.scan_warnings = warnings
            return devices

    def inspect_bytes(self, data: bytes, filename: str) -> FirmwareInfo:
        return inspect_firmware(data, filename=filename)

    def start_job(
        self,
        fw: FirmwareInfo,
        dev: DeviceInfo,
        *,
        verify: bool = False,
        force: bool = False,
        dry_run: bool = False,
        expected_g3_v2: bool | None = None,
        transport: HidTransport | DfuControlTransport | None = None,
    ) -> FlashJob:
        with self._lock:
            if self._active_job_id:
                active = self._jobs.get(self._active_job_id)
                if active and active.status in ("queued", "running"):
                    raise RuntimeError("当前已有刷写任务正在执行，请等待完成后再启动新任务")

            # 先做同步预检，不兼容直接拒绝，不创建无效后台线程
            compat = check_compatibility(fw, dev, force=force, expected_g3_v2=expected_g3_v2)
            if not compat["compatible"]:
                raise ValueError("；".join(compat["reasons"]))

            job_id = uuid.uuid4().hex[:12]
            job = FlashJob(
                job_id=job_id,
                firmware=fw.to_dict(),
                device=dev.to_dict(),
                status="running",
                progress=FlashProgress(stage="init", total_bytes=fw.payload_size, message="准备启动刷写任务..."),
            )
            self._jobs[job_id] = job
            self._active_job_id = job_id

            # 清理超过 30 个的旧历史记录
            if len(self._jobs) > 30:
                oldest = sorted(self._jobs.values(), key=lambda j: j.created_at)[:-30]
                for old in oldest:
                    if old.job_id != self._active_job_id:
                        self._jobs.pop(old.job_id, None)

        def _worker() -> None:
            def on_progress(p: FlashProgress) -> None:
                with self._lock:
                    job.progress = p

            def on_log(line: str) -> None:
                ts = time.strftime("%H:%M:%S")
                with self._lock:
                    job.logs.append(f"[{ts}] {line}")

            try:
                res = flash_firmware(
                    fw,
                    dev,
                    verify=verify,
                    force=force,
                    dry_run=dry_run,
                    expected_g3_v2=expected_g3_v2,
                    transport=transport,
                    progress_cb=on_progress,
                    log_cb=on_log,
                    cancel_check=job._cancel_event.is_set,
                )
                with self._lock:
                    job.result = res
                    job.status = "done"
            except Exception as exc:
                with self._lock:
                    job.error = job.progress.message if job.progress.stage == "error" else str(exc)
                    job.status = "cancelled" if job._cancel_event.is_set() else "error"
                    if job.progress.stage != "error":
                        job.logs.append(f"[{time.strftime('%H:%M:%S')}] [错误] {exc}")
            finally:
                with self._lock:
                    if self._active_job_id == job.job_id:
                        self._active_job_id = None

        th = threading.Thread(target=_worker, name=f"godox-flash-{job_id}", daemon=True)
        th.start()
        return job

    def get_job(self, job_id: str) -> FlashJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def cancel_job(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.status not in ("queued", "running"):
                return False
            job._cancel_event.set()
            job.logs.append(f"[{time.strftime('%H:%M:%S')}] 已请求取消刷写...")
            return True
