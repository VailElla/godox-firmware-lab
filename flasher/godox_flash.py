# -*- coding: utf-8 -*-
"""Godox G1 / G2 / G3 统一命令行刷固件工具。

用法示例::

    python -m flasher scan
    python -m flasher inspect firmware.bin
    python -m flasher flash X3ProN_V1.08.bin
    python -m flasher flash TT685C_V3.4.fri --verify
    python -m flasher flash AD600Pro_V1.5.dfu --dry-run
    python -m flasher pack-v2 patched.bin out_v2.bin --name "iT32_V1.18.bin"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 允许直接作为脚本运行（python flasher/godox_flash.py）
_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from flasher.engine import FlashProgress, flash_firmware  # noqa: E402
from flasher.firmware_probe import (  # noqa: E402
    check_compatibility,
    inspect_firmware,
    pack_g3_v2_container,
)
from flasher.usb_transport import DeviceInfo, scan_devices  # noqa: E402


def _cmd_scan(args: argparse.Namespace) -> int:
    devices = scan_devices(probe_g3=not args.no_probe)
    if args.json:
        print(json.dumps([d.to_dict() for d in devices], ensure_ascii=False, indent=2))
        return 0
    if not devices:
        print("未检测到任何处于升级模式的 Godox G1 / G2 / G3 设备。")
        print("提示：请确认设备已按说明书进入升级模式并通过数据线直连电脑。")
        return 1
    print(f"检测到 {len(devices)} 台神牛刷机设备：")
    for d in devices:
        status = "就绪" if d.driver_status == "ready" else f"不可用({d.driver_status})"
        extra = f" | V2.0 ID='{d.g3_device_id}'" if d.g3_v2 else ""
        print(
            f"  [{d.id}] {d.protocol} | 0x{d.vid:04X}:0x{d.pid:04X} | {d.description}{extra}"
        )
        print(f"        后端={d.backend} | 状态={status} | {d.driver_message}")
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    fw = inspect_firmware(args.file)
    if args.json:
        print(json.dumps(fw.to_dict(), ensure_ascii=False, indent=2))
        return 0 if fw.valid else 1
    print(f"文件      : {fw.filename}" + (f" (来自 ZIP: {fw.zip_member})" if fw.from_zip else ""))
    print(f"协议 / 格式: {fw.protocol} / {fw.format_id}")
    print(f"校验状态  : {'通过' if fw.valid else '失败'}")
    print(f"文件 / 净长: {fw.file_size:,} B / {fw.payload_size:,} B")
    if fw.model_hint:
        print(f"型号线索  : {fw.model_hint}")
    if fw.target_mcu:
        print(f"目标芯片  : {fw.target_mcu}")
    if fw.expected_vid is not None and fw.expected_pid is not None:
        print(f"期望 USB  : 0x{fw.expected_vid:04X}:0x{fw.expected_pid:04X}")
    if fw.base_addr is not None:
        print(f"起始地址  : 0x{fw.base_addr:08X}")
    if fw.g3_is_v2_container:
        print(f"V2.0 嵌入名: {fw.g3_container_name}")
    print(f"SHA-256   : {fw.sha256}")
    for w in fw.warnings:
        print(f"[注意] {w}")
    for e in fw.errors:
        print(f"[错误] {e}")
    return 0 if fw.valid else 1


def _pick_device(devices: list[DeviceInfo], selector: str | None, protocol: str) -> DeviceInfo:
    if selector:
        for d in devices:
            if d.id == selector or d.path == selector:
                return d
        raise RuntimeError(f"未找到指定设备 '{selector}'，请先运行 scan 查看设备 ID")
    matched = [d for d in devices if d.protocol == protocol]
    if len(matched) == 1:
        return matched[0]
    if len(matched) == 0:
        if devices:
            found_desc = ", ".join(f"{d.protocol}({d.id})" for d in devices)
            raise RuntimeError(
                f"未找到 {protocol} 协议设备（当前连接的是: {found_desc}）"
            )
        raise RuntimeError(f"未检测到任何已连接的 {protocol} 设备")
    ids = ", ".join(d.id for d in matched)
    raise RuntimeError(f"同时连接了多台 {protocol} 设备（{ids}），请使用 --device 指定目标")


def _cmd_flash(args: argparse.Namespace) -> int:
    fw = inspect_firmware(args.file)
    if not fw.valid:
        print("固件校验失败：")
        for e in fw.errors:
            print(f"  - {e}")
        return 1

    print(f"[固件] {fw.filename} | 协议={fw.protocol} ({fw.format_id}) | 净负载={fw.payload_size:,} B")

    if args.dry_run and not args.device:
        devices = scan_devices(probe_g3=True, force_probe=True)
        if any(d.protocol == fw.protocol for d in devices):
            dev = _pick_device(devices, None, fw.protocol)
        else:
            # 演练模式在未插硬件时也可自动构造虚拟目标完成流程验证
            dev = DeviceInfo(
                id="dry-run:0",
                protocol=fw.protocol,
                vid=fw.expected_vid or 0x0483,
                pid=fw.expected_pid or 0x572B,
                backend="dry_run",
                path="dry-run://virtual",
                description=f"虚拟 {fw.protocol} 演练设备",
                driver_status="ready",
                g3_v2=fw.g3_is_v2_container,
                g3_device_id=fw.model_hint if fw.g3_is_v2_container else "",
            )
    else:
        devices = scan_devices(probe_g3=True, force_probe=True)
        try:
            dev = _pick_device(devices, args.device, fw.protocol)
        except RuntimeError as exc:
            print(f"[错误] {exc}")
            return 1

    print(
        f"[硬件] {dev.description} | {dev.protocol} | 0x{dev.vid:04X}:0x{dev.pid:04X}"
        + (f" | V2.0 ID='{dev.g3_device_id}'" if dev.g3_v2 else " | 底层不上报型号(请务必核对机身型号与卡口)")
    )

    compat = check_compatibility(fw, dev, force=args.force)
    for w in compat["warnings"]:
        print(f"[注意] {w}")
    if not compat["compatible"]:
        for r in compat["reasons"]:
            print(f"[阻止] {r}")
        return 2

    last_stage = ""

    def on_progress(p: FlashProgress) -> None:
        nonlocal last_stage
        bar_len = 28
        filled = int(bar_len * p.percent / 100.0)
        bar = "#" * filled + "-" * (bar_len - filled)
        sys.stdout.write(f"\r[{bar}] {p.percent:5.1f}% | {p.message:<50s}")
        sys.stdout.flush()
        if p.stage in ("done", "error", "cancelled") or (p.stage != last_stage and p.stage == "erase"):
            sys.stdout.write("\n")
        last_stage = p.stage

    try:
        res = flash_firmware(
            fw,
            dev,
            verify=args.verify,
            force=args.force,
            dry_run=args.dry_run,
            progress_cb=on_progress,
        )
    except Exception as exc:
        print(f"\n[失败] {exc}")
        return 1

    verb = "演练完成，模拟写入" if res["dry_run"] else "已刷入"
    print(f"[完成] {verb} {res['bytes_written']:,} 字节，耗时 {res['elapsed_sec']:.2f}s")
    return 0


def _cmd_pack_v2(args: argparse.Namespace) -> int:
    fw = inspect_firmware(args.input)
    if not fw.valid:
        print("[错误] 固件校验失败：" + "；".join(fw.errors))
        return 1
    if fw.protocol != "G3":
        print(f"[错误] 仅 G3 固件支持封装 V2.0 容器，当前文件协议为 {fw.protocol}")
        return 1
    embed_name = args.name or fw.g3_container_name or fw.filename
    out_bytes = pack_g3_v2_container(fw.payload, embed_name)
    out_path = Path(args.output)
    out_path.write_bytes(out_bytes)
    print(f"已生成 G3 V2.0 容器: {out_path}（净负载 {len(fw.payload):,} B，总长 {len(out_bytes):,} B，内嵌名 '{embed_name}'）")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="godox-flash",
        description="Godox G1 / G2 / G3 全系列统一固件刷写工具（零第三方驱动依赖）",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="扫描当前连接的全部 G1 / G2 / G3 升级模式设备")
    p_scan.add_argument("--no-probe", action="store_true", help="跳过 G3 A0 协议探测")
    p_scan.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_scan.set_defaults(func=_cmd_scan)

    p_ins = sub.add_parser("inspect", help="解析并校验 .fri / .dfu / .bin / .zip 固件")
    p_ins.add_argument("file", help="固件文件路径")
    p_ins.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_ins.set_defaults(func=_cmd_inspect)

    p_fl = sub.add_parser("flash", help="自动匹配 G1/G2/G3 协议并刷写固件到设备")
    p_fl.add_argument("file", help="待刷写的 .fri / .dfu / .bin / .zip 文件")
    p_fl.add_argument("--device", "-d", help="指定目标设备 ID（多台设备同时插入时使用）")
    p_fl.add_argument("--verify", "-v", action="store_true", help="刷写后回读校验（G1 / G2 支持）")
    p_fl.add_argument("--dry-run", action="store_true", help="仅预演检查，不向硬件 Flash 写入")
    p_fl.add_argument("--force", "-f", action="store_true", help="跳过同代型号/容器名称不一致警告（严禁跨代）")
    p_fl.set_defaults(func=_cmd_flash)

    p_pk = sub.add_parser("pack-v2", help="将裸 G3 .bin 封装为标准 G3 V2.0 容器")
    p_pk.add_argument("input", help="输入裸 .bin（或已有 V2.0 容器）")
    p_pk.add_argument("output", help="输出容器 .bin 路径")
    p_pk.add_argument("--name", "-n", help="容器内嵌文件名（必须包含目标设备 ID，默认取输入文件名）")
    p_pk.set_defaults(func=_cmd_pack_v2)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (OSError, ValueError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
