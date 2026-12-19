# -*- coding: utf-8 -*-
"""一键打包独立可双击运行的桌面程序（支持 Windows `.exe` 与 macOS `.app` / `.dmg`）。

用法::

    # Windows:
    "C:\\Program Files\\Python312\\python.exe" scripts\\build_flasher_exe.py

    # macOS:
    python3 scripts/build_flasher_exe.py
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DIST_DIR = REPO / "dist"
BUILD_TMP = REPO / "build_exe_tmp"
EXE_NAME = "OpenFlashStudio"


def _draw_icon_image(sz: int):
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = max(1, sz // 16)
    rad = max(3, sz // 5)
    d.rounded_rectangle(
        [pad, pad, sz - pad - 1, sz - pad - 1],
        radius=rad,
        fill=(15, 20, 29, 255),
        outline=(111, 168, 165, 255),
        width=max(1, sz // 28),
    )
    pts = [
        (sz * 0.56, sz * 0.16),
        (sz * 0.27, sz * 0.54),
        (sz * 0.49, sz * 0.54),
        (sz * 0.43, sz * 0.84),
        (sz * 0.73, sz * 0.45),
        (sz * 0.51, sz * 0.45),
    ]
    d.polygon(pts, fill=(125, 211, 207, 255))
    return img


def _make_app_icon(out_dir: Path) -> Path | None:
    """用 Pillow 生成 Aurora 极光风格图标（Windows 生成 .ico，macOS 生成 .icns）。"""
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        return None

    out_dir.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        iconset = out_dir / "aurora_godox.iconset"
        iconset.mkdir(parents=True, exist_ok=True)
        for sz in (16, 32, 128, 256, 512):
            _draw_icon_image(sz).save(iconset / f"icon_{sz}x{sz}.png")
            _draw_icon_image(sz * 2).save(iconset / f"icon_{sz}x{sz}@2x.png")
        icns = out_dir / "aurora_godox.icns"
        if shutil.which("iconutil"):
            rc = subprocess.call(["iconutil", "-c", "icns", str(iconset), "-o", str(icns)])
            if rc == 0 and icns.is_file():
                return icns
        return None

    sizes = [256, 128, 64, 48, 32, 16]
    imgs = [_draw_icon_image(sz) for sz in sizes]
    out_ico = out_dir / "aurora_godox.ico"
    imgs[0].save(out_ico, format="ICO", sizes=[(s, s) for s in sizes], append_images=imgs[1:])
    return out_ico


def _find_macos_usb_dylibs() -> list[Path]:
    """查找 macOS 上已安装的 libusb / libhidapi 动态库，一并打入 .app 供终端用户免配运行。"""
    found: list[Path] = []
    search_dirs = [
        Path("/opt/homebrew/lib"),
        Path("/usr/local/lib"),
        Path("/opt/local/lib"),
    ]
    names = ("libusb-1.0.dylib", "libusb-1.0.0.dylib", "libhidapi.dylib", "libhidapi.0.dylib")
    seen_real: set[str] = set()
    for d in search_dirs:
        if not d.is_dir():
            continue
        for name in names:
            cand = d / name
            if cand.is_file():
                real = str(cand.resolve())
                if real not in seen_real:
                    seen_real.add(real)
                    found.append(cand)
    return found


def main() -> int:
    is_mac = sys.platform == "darwin"
    if BUILD_TMP.exists():
        shutil.rmtree(BUILD_TMP, ignore_errors=True)
    BUILD_TMP.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    icon_path = _make_app_icon(BUILD_TMP)

    # 过滤 keypatch 里纯源码（排除 dev/out/__pycache__/tests 大型非运行文件，仅保留运行所需模块）
    kp_stage = BUILD_TMP / "stage" / "keypatch"
    kp_stage.mkdir(parents=True, exist_ok=True)
    for sub in ("devices", "families"):
        src_sub = REPO / "keypatch" / sub
        dst_sub = kp_stage / sub
        shutil.copytree(
            src_sub,
            dst_sub,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.bak"),
        )
    for pyf in (REPO / "keypatch").glob("*.py"):
        if pyf.name.startswith("verify_"):
            continue
        shutil.copy2(pyf, kp_stage / pyf.name)

    # 收集 studio 运行所需静态与后端资源
    st_stage = BUILD_TMP / "stage" / "studio"
    st_stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        REPO / "studio" / "static",
        st_stage / "static",
        ignore=shutil.ignore_patterns("__pycache__", "*.map"),
    )
    for extra_name in ("official_sources.json", "server.py", "fw_fetcher.py", "ble_usbc_bridge.py"):
        src = REPO / "studio" / extra_name
        if src.is_file():
            shutil.copy2(src, st_stage / extra_name)

    # 收集 ble_bridge 五品牌协议栈（神牛 / 智云 / 斯丹德 / 爱图仕 Amaran / 影器 INKEE）
    bb_stage = BUILD_TMP / "stage" / "ble_bridge"
    bb_stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        REPO / "ble_bridge" / "protocols",
        bb_stage / "protocols",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    if (REPO / "ble_bridge" / "gateway.py").is_file():
        shutil.copy2(REPO / "ble_bridge" / "gateway.py", bb_stage / "gateway.py")

    # 严格排除本机环境中体积庞大的无关第三方库，保持产物轻巧
    excludes = [
        "torch", "torchvision", "torchaudio", "ultralytics", "numpy", "scipy",
        "matplotlib", "PIL", "cv2", "pandas", "sympy", "sklearn", "tensorflow",
        "PyQt5", "PyQt6", "PySide2", "PySide6", "tkinter", "wx", "lxml",
        "cryptography", "unicorn", "capstone", "keystone", "pefile", "frida",
        "selenium", "aiohttp", "fastapi", "starlette", "uvicorn", "sqlalchemy",
        "bleak", "winsdk", "winrt", "win32com", "pythoncom", "pywintypes",
        "requests", "urllib3", "httpx", "certifi", "beautifulsoup4", "bs4",
        "yaml", "jinja2", "pydantic", "pytest", "unittest", "pydoc", "doctest",
    ]

    data_sep = os.pathsep  # Windows=';', macOS/Linux=':'
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir" if is_mac else "--onefile",
        "--windowed" if is_mac else "--noconsole",
        "--name", EXE_NAME,
        "--distpath", str(DIST_DIR),
        "--workpath", str(BUILD_TMP / "work"),
        "--specpath", str(BUILD_TMP),
        "--paths", str(REPO),
        "--paths", str(REPO / "studio"),
        "--paths", str(REPO / "keypatch"),
        "--paths", str(REPO / "ble_bridge"),
        "--add-data", f"{kp_stage}{data_sep}keypatch",
        "--add-data", f"{st_stage}{data_sep}studio",
        "--add-data", f"{bb_stage}{data_sep}ble_bridge",
        "--add-data", f"{REPO / 'flasher' / 'drivers'}{data_sep}flasher/drivers",
        "--hidden-import", "flasher",
        "--hidden-import", "flasher.auto_match",
        "--hidden-import", "flasher.engine",
        "--hidden-import", "flasher.g1_driver",
        "--hidden-import", "flasher.firmware_probe",
        "--hidden-import", "flasher.proto_g1",
        "--hidden-import", "flasher.proto_g2",
        "--hidden-import", "flasher.proto_g3",
        "--hidden-import", "flasher.usb_transport",
        "--hidden-import", "flasher.godox_flash",
        "--hidden-import", "server",
        "--hidden-import", "openflash_update",
        "--hidden-import", "fw_fetcher",
        "--hidden-import", "ble_usbc_bridge",
        "--hidden-import", "protocols",
        "--hidden-import", "protocols.crc_utils",
        "--hidden-import", "protocols.x3pro_uart",
        "--hidden-import", "protocols.godox_mesh",
        "--hidden-import", "protocols.amaran_mesh",
        "--hidden-import", "protocols.inkee_gc",
        "--hidden-import", "protocols.zhiyun_zybl",
        "--hidden-import", "protocols.sidande_sis",
        "--hidden-import", "sqlite3",
    ]
    if is_mac:
        cmd += ["--osx-bundle-identifier", "online.zezero.openflashstudio"]
        for opt_mod in ("hid", "usb", "usb.core", "usb.util", "usb.backend.libusb1"):
            try:
                __import__(opt_mod)
                cmd += ["--hidden-import", opt_mod]
            except ImportError:
                pass
        for dylib in _find_macos_usb_dylibs():
            cmd += ["--add-binary", f"{dylib}{data_sep}."]

    if icon_path and icon_path.is_file():
        cmd += ["--icon", str(icon_path)]
    for mod in excludes:
        cmd += ["--exclude-module", mod]
    cmd.append(str(REPO / "flasher" / "desktop_launcher.py"))

    print("Running PyInstaller:", " ".join(cmd[:14]), "...")
    rc = subprocess.call(cmd, cwd=str(REPO))
    if rc != 0:
        print(f"[ERROR] PyInstaller failed with exit code {rc}")
        return rc

    if is_mac:
        app_path = DIST_DIR / f"{EXE_NAME}.app"
        arch = platform.machine().lower()
        if app_path.is_dir():
            if shutil.which("codesign"):
                subprocess.call(["codesign", "--force", "--deep", "--sign", "-", str(app_path)])
            print(f"\n[OK] 已生成 macOS 应用包: {app_path}")
            # 顺手封装可分发的 .dmg 与 .zip（使用 ditto 保留符号链接与代码签名）
            dmg_path = DIST_DIR / f"{EXE_NAME}-macOS-{arch}.dmg"
            if dmg_path.exists():
                dmg_path.unlink()
            if shutil.which("hdiutil"):
                dmg_stage = BUILD_TMP / "dmg_root"
                dmg_stage.mkdir(parents=True, exist_ok=True)
                shutil.copytree(app_path, dmg_stage / app_path.name, symlinks=True)
                os.symlink("/Applications", dmg_stage / "Applications")
                drc = subprocess.call([
                    "hdiutil", "create", "-volname", EXE_NAME,
                    "-srcfolder", str(dmg_stage),
                    "-ov", "-format", "UDZO", str(dmg_path),
                ])
                if drc == 0 and dmg_path.is_file():
                    mb = dmg_path.stat().st_size / (1024 * 1024)
                    print(f"[OK] 已生成 macOS 镜像: {dmg_path} ({mb:.2f} MB)")
            zip_path = DIST_DIR / f"{EXE_NAME}-macOS-{arch}.zip"
            if zip_path.exists():
                zip_path.unlink()
            if shutil.which("ditto"):
                zrc = subprocess.call([
                    "ditto", "-c", "-k", "--sequesterRsrc", "--keepParent",
                    str(app_path), str(zip_path),
                ])
                if zrc == 0 and zip_path.is_file():
                    mb_z = zip_path.stat().st_size / (1024 * 1024)
                    print(f"[OK] 已生成 macOS 压缩包: {zip_path} ({mb_z:.2f} MB)")
            else:
                zip_base = DIST_DIR / f"{EXE_NAME}-macOS-{arch}"
                zip_out = shutil.make_archive(str(zip_base), "zip", root_dir=str(DIST_DIR), base_dir=app_path.name)
                mb_z = Path(zip_out).stat().st_size / (1024 * 1024)
                print(f"[OK] 已生成 macOS 压缩包: {zip_out} ({mb_z:.2f} MB)")
    else:
        exe_path = DIST_DIR / f"{EXE_NAME}.exe"
        if exe_path.is_file():
            mb = exe_path.stat().st_size / (1024 * 1024)
            print(f"\n[OK] 已生成独立可执行文件: {exe_path} ({mb:.2f} MB)")

    shutil.rmtree(BUILD_TMP, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
