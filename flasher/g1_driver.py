# -*- coding: utf-8 -*-
"""G1 (Atmel XMEGA DFU) 驱动检测与一键安装。

V860II 等 G1 设备在升级模式下枚举为 `VID_03EB&PID_2FED`（ATxmega128A1U）或
`03EB:2FEA`（ATxmega128B1）。Windows 默认驱动无法直连，需要 libusb0/WinUSB。
本模块内置 libwdi 生成的 libusb-win32 驱动包（覆盖 2FED，V860II 全系等 24 款
`.fri` 设备），通过 libwdi 的 installer helper 一键安装；2FEA 等其它 G1 设备
提供内置 Zadig 作为手动 WinUSB 兜底。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

G1_VID = 0x03EB
G1_PIDS = (0x2FEA, 0x2FED)
PACKAGE_PID = 0x2FED
PACKAGE_DEVICE_NAME = "DUF GODOX"


def _drivers_root() -> Path:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "flasher" / "drivers")
    candidates.append(Path(__file__).resolve().parent / "drivers")
    if getattr(sys, "frozen", False):
        candidates.append(Path(os.path.dirname(sys.executable)) / "flasher" / "drivers")
    for c in candidates:
        if (c / "g1_libusb").is_dir():
            return c
    return candidates[0]


def package_dir() -> Path:
    return _drivers_root() / "g1_libusb"


def zadig_exe() -> Path:
    return _drivers_root() / "zadig-2.9.exe"


def package_installed() -> bool:
    """检查系统 INF 中是否已安装 2FED 的 libusb 驱动（DUF GODOX / libusb0）。"""
    if sys.platform != "win32":
        return False
    windir = os.environ.get("WINDIR") or r"C:\Windows"
    inf_dir = Path(windir) / "INF"
    try:
        files = sorted(inf_dir.glob("oem*.inf"))
    except OSError:
        return False
    for p in files:
        try:
            raw = p.read_bytes()
            if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
                text = raw.decode("utf-16", errors="ignore")
            else:
                text = raw.decode("utf-8", errors="ignore")
                if "VID_03EB&PID_2FED" not in text.upper():
                    text = raw.decode("utf-16-le", errors="ignore")
            text = text.upper()
        except OSError:
            continue
        if "VID_03EB&PID_2FED" in text and ("LIBUSB" in text or PACKAGE_DEVICE_NAME in text):
            return True
    return False


def package_info() -> dict[str, Any]:
    pkg = package_dir()
    installer = pkg / ("installer_x64.exe" if sys.maxsize > 2**32 else "installer_x86.exe")
    inf = pkg / "DUF_GODOX.inf"
    cat = pkg / "DUF_GODOX.cat"
    available = installer.is_file() and inf.is_file() and cat.is_file()
    return {
        "available": available,
        "dir": str(pkg),
        "installer": str(installer),
        "inf": str(inf),
        "package_pid": PACKAGE_PID,
        "package_target": "G1 2FED（V860II 全系等 .fri 设备）",
        "installed": package_installed(),
        "zadig_available": zadig_exe().is_file(),
        "zadig_supported": [0x2FEA, 0x2FED],
    }


def _summarize_g1(devices: list[Any], pkg: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for d in devices:
        proto = getattr(d, "protocol", "")
        if proto != "G1":
            continue
        vid = int(getattr(d, "vid", 0) or 0)
        pid = int(getattr(d, "pid", 0) or 0)
        backend = str(getattr(d, "backend", "") or "none")
        status = str(getattr(d, "driver_status", "") or "missing_driver")
        ready = status == "ready" and backend in ("libusb0", "winusb", "pyusb")
        cover = pid == PACKAGE_PID and bool(pkg.get("available"))
        rows.append({
            "id": getattr(d, "id", ""),
            "vid": vid,
            "pid": pid,
            "pid_hex": f"0x{pid:04X}",
            "description": getattr(d, "description", ""),
            "mcu": getattr(d, "mcu_hint", ""),
            "driver_service": getattr(d, "driver_service", ""),
            "backend": backend,
            "driver_status": status,
            "driver_message": getattr(d, "driver_message", ""),
            "ready": ready,
            "needs_driver": not ready,
            "package_supported": cover,
            "can_install": cover,
        })
    return rows


def driver_status(devices: list[Any] | None = None) -> dict[str, Any]:
    """当前驱动状态：内置驱动包、G1 设备、是否可一键安装。"""
    pkg = package_info()
    diagnostics: list[str] = []
    if devices is None and sys.platform == "win32":
        try:
            from flasher.usb_transport import scan_devices
            devices = scan_devices(probe_g3=False, force_probe=True, diagnostics=diagnostics)
        except Exception as exc:  # noqa: BLE001
            devices = []
            diagnostics.append(f"USB 扫描失败: {exc}")
    g1 = _summarize_g1(list(devices or []), pkg)
    needs = any(g["needs_driver"] for g in g1)
    pending_2fed = any(g["needs_driver"] and g["pid"] == PACKAGE_PID for g in g1)
    pending_other = [g for g in g1 if g["needs_driver"] and g["pid"] != PACKAGE_PID]
    can_install = bool(pkg.get("available")) and (pending_2fed or (not pkg.get("installed") and not any(g["ready"] for g in g1)))
    can_preinstall = bool(pkg.get("available")) and not pkg.get("installed")
    guidance: list[str] = []
    if g1:
        for g in g1:
            if g["needs_driver"]:
                if g["pid"] == PACKAGE_PID:
                    guidance.append(
                        f"检测到 G1 设备 {g['pid_hex']}（当前驱动 {g['driver_service'] or '未安装'}）；"
                        "点击「一键安装 G1 驱动」安装 libusb-win32 驱动（需在 UAC 中允许）。"
                    )
                else:
                    guidance.append(
                        f"检测到 G1 设备 {g['pid_hex']}；内置一键驱动包仅覆盖 2FED（V860II 等），"
                        "该型号可用内置 Zadig 选择 WinUSB 安装驱动。"
                    )
            elif not g["ready"]:
                guidance.append(f"G1 设备 {g['pid_hex']} 驱动异常：{g['driver_message']}")
    elif not pkg.get("installed") and pkg.get("available"):
        guidance.append("尚未安装 G1 驱动；可先预装驱动（V860II 等 2FED 设备支持一键安装），无需连接设备。")
    elif pkg.get("installed"):
        guidance.append("G1 (2FED / V860II 等) 驱动已安装；将设备置于升级模式并连接后点击「立即扫描」。")
    if pkg.get("zadig_available"):
        guidance.append("其它 G1 型号（2FEA）可点「打开 Zadig」，选择设备后安装 WinUSB 驱动。")
    return {
        "ok": True,
        "package": pkg,
        "g1_devices": g1,
        "needs_driver": needs,
        "can_install": can_install,
        "can_preinstall": can_preinstall,
        "pending_2fed": pending_2fed,
        "pending_other": [g["pid_hex"] for g in pending_other],
        "zadig_available": bool(pkg.get("zadig_available")),
        "diagnostics": diagnostics,
        "guidance": guidance,
    }


def _ps_quote(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def _run_ps_file(ps1_path: Path, timeout: int = 180) -> dict[str, Any]:
    ps1_path.write_text(ps1_path.read_text(encoding="utf-8"), encoding="utf-8-sig")
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1_path)],
            capture_output=True, text=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {"returncode": r.returncode, "stdout": (r.stdout or "")[-2000:], "stderr": (r.stderr or "")[-2000:]}
    except subprocess.TimeoutExpired:
        return {"returncode": -9, "stdout": "", "stderr": "driver install timed out"}


def install_driver(work_dir: str, result_path: str | None = None, timeout: int = 180) -> dict[str, Any]:
    """一键安装 G1 (2FED) libusb-win32 驱动；会弹出 Windows UAC 管理员授权。"""
    pkg = package_info()
    if not pkg.get("available"):
        return {"ok": False, "error": "内置 G1 驱动包缺失", "package": pkg}
    if sys.platform != "win32":
        return {"ok": False, "error": "G1 驱动安装仅支持 Windows"}
    src = Path(pkg["dir"])
    dst = Path(work_dir)
    dst.mkdir(parents=True, exist_ok=True)
    try:
        for item in src.iterdir():
            target = dst / item.name
            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
            else:
                shutil.copy2(item, target)
    except OSError as exc:
        return {"ok": False, "error": f"复制驱动包失败: {exc}", "package": pkg}
    installer = dst / Path(pkg["installer"]).name
    inf = dst / "DUF_GODOX.inf"
    if not installer.is_file() or not inf.is_file():
        return {"ok": False, "error": "驱动包文件不完整", "package": pkg}
    result_file = Path(result_path) if result_path else (dst / "install-result.json")
    ps1 = dst / "install-g1-driver.ps1"
    ps1.write_text(
        "$ErrorActionPreference = 'Stop'\n"
        f"$result = {_ps_quote(str(result_file))}\n"
        "try {\n"
        f"  $p = Start-Process -FilePath {_ps_quote(str(installer))} -ArgumentList 'DUF_GODOX.inf' "
        f"-WorkingDirectory {_ps_quote(str(dst))} -Verb RunAs -PassThru -Wait\n"
        "  $code = $p.ExitCode\n"
        "  $obj = @{ ok = ($code -eq 0); exit_code = $code }\n"
        "} catch {\n"
        "  $obj = @{ ok = $false; exit_code = -1; error = $_.Exception.Message }\n"
        "}\n"
        "$obj | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $result -Encoding UTF8\n"
        "if (-not $obj.ok) { exit 1 }\n",
        encoding="utf-8",
    )
    run = _run_ps_file(ps1, timeout=timeout)
    helper: dict[str, Any] = {}
    try:
        helper = json.loads(result_file.read_text(encoding="utf-8-sig"))
    except Exception:
        helper = {}
    installed = package_installed()
    ok = bool(helper.get("ok")) or (helper.get("exit_code") == 0) or installed
    err = ""
    if not ok:
        err = helper.get("error") or run.get("stderr") or run.get("stdout") or "驱动安装未完成（可能取消了 UAC 授权）"
    return {
        "ok": ok,
        "exit_code": helper.get("exit_code", run.get("returncode")),
        "installed": installed,
        "error": err,
        "detail": (helper.get("error") or ""),
        "package": package_info(),
        "work_dir": str(dst),
    }


def open_zadig(work_dir: str) -> dict[str, Any]:
    """启动内置 Zadig（管理员），用于 2FEA 等其它 G1 设备手动安装 WinUSB。"""
    z = zadig_exe()
    if not z.is_file():
        return {"ok": False, "error": "内置 Zadig 不存在"}
    if sys.platform != "win32":
        return {"ok": False, "error": "Zadig 仅支持 Windows"}
    dst = Path(work_dir)
    dst.mkdir(parents=True, exist_ok=True)
    target = dst / z.name
    try:
        if not target.is_file() or target.stat().st_size != z.stat().st_size:
            shutil.copy2(z, target)
    except OSError as exc:
        return {"ok": False, "error": f"复制 Zadig 失败: {exc}"}
    ini = dst / "zadig.ini"
    if not ini.is_file():
        ini.write_text(
            "[general]\nadvanced_mode = true\nexit_on_success = false\nlog_level = 1\n"
            "[device]\nlist_all = true\ninclude_hubs = true\ntrim_whitespaces = true\n"
            "[driver]\ndefault_driver = 0\n",
            encoding="utf-8",
        )
    ps1 = dst / "open-zadig.ps1"
    ps1.write_text(
        f"Start-Process -FilePath {_ps_quote(str(target))} -WorkingDirectory {_ps_quote(str(dst))} -Verb RunAs\n",
        encoding="utf-8",
    )
    run = _run_ps_file(ps1, timeout=30)
    ok = run.get("returncode") == 0
    return {"ok": ok, "started": ok, "error": "" if ok else (run.get("stderr") or "Zadig 启动失败")}
