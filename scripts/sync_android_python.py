#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同步纯 Python keypatch / flasher 核心与 official_sources.json 到 Android Chaquopy 目录。"""
from __future__ import annotations

import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DST = REPO / "android_trigger" / "app" / "src" / "main" / "python"


def sync() -> None:
    kp_dst = DST / "keypatch"
    fl_dst = DST / "flasher"
    if kp_dst.exists():
        shutil.rmtree(kp_dst)
    if fl_dst.exists():
        shutil.rmtree(fl_dst)
    kp_dst.mkdir(parents=True, exist_ok=True)
    fl_dst.mkdir(parents=True, exist_ok=True)

    # 1. keypatch/*.py (排除测试/验证脚本)
    for pyf in (REPO / "keypatch").glob("*.py"):
        if pyf.name.startswith("verify_") or pyf.name in ("selftest.py", "call_harness.py"):
            continue
        shutil.copy2(pyf, kp_dst / pyf.name)

    for sub in ("devices", "families"):
        shutil.copytree(
            REPO / "keypatch" / sub,
            kp_dst / sub,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.bak"),
        )

    # 2. flasher 纯标准库模块（供统一功率范围映射与容器识别复用）
    (fl_dst / "__init__.py").write_text("# mobile flasher subset\n", encoding="utf-8")
    (fl_dst / "usb_transport.py").write_text(
        "class TransportError(RuntimeError): pass\n"
        "class DfuControlTransport: pass\n"
        "class HidTransport: pass\n"
        # proto_g2 也在导入时引用 usb_step。手机端 Python 只做匹配和生成，不能操作 USB。
        "def usb_step(label):\n"
        "    raise TransportError(f'Android Python 不支持 USB 传输（{label}）')\n",
        encoding="utf-8",
    )
    for fname in ("firmware_probe.py", "proto_g2.py", "auto_match.py"):
        src = REPO / "flasher" / fname
        if src.is_file():
            shutil.copy2(src, fl_dst / fname)

    # 3. studio/official_sources.json
    shutil.copy2(REPO / "studio" / "official_sources.json", DST / "official_sources.json")
    # 4. 桌面/Android 共用更新客户端
    shutil.copy2(REPO / "openflash_update.py", DST / "openflash_update.py")

    total_files = sum(1 for _ in DST.rglob("*.py"))
    total_kb = sum(p.stat().st_size for p in DST.rglob("*") if p.is_file()) / 1024.0
    print(f"Synced {total_files} Python files ({total_kb:.1f} KB) -> {DST}")


if __name__ == "__main__":
    sync()
