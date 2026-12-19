# -*- coding: utf-8 -*-
"""OpenFlashStudio.exe — 神牛 G1/G2/G3 免导出全系一键刷固件独立桌面入口。

双击直接运行（无黑框、零 Python/驱动配置依赖）：
1. 自动探测可写数据目录（优先 .exe 所在目录；若位于只读位置则退至 %LOCALAPPDATA%\\OpenFlashStudio）；
2. 在本机 127.0.0.1 动态监听空闲端口启动 Aurora Studio + G1/G2/G3 刷机引擎；
3. 优先以 Windows 系统自带 Edge / Chrome 独立 App 窗口（无地址栏）直达「G1-G3 一键直刷」页面，
   无 Chromium 浏览器时自动退回系统默认浏览器；
4. 自动监听页面心跳：关闭桌面窗口后自动优雅退出（若正在刷写芯片则严格保护，绝不中途终止）；
5. 也支持直接命令行用法：`OpenFlashStudio.exe --cli scan|inspect|flash|pack-v2 ...`
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import webbrowser


def _ensure_std_streams() -> None:
    """PyInstaller --noconsole (GUI 子系统) 下 sys.stdout/stderr 为 None，重定向防崩溃。"""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _choose_data_dir() -> str:
    """确定可写数据根目录（存放 devices/ 原厂固件缓存与 builds/）。"""
    env_dir = os.environ.get("GODOX_DATA_DIR")
    if env_dir:
        os.makedirs(env_dir, exist_ok=True)
        return env_dir

    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        # macOS .app 包内路径为 Foo.app/Contents/MacOS/Foo，切忌把用户数据写进 .app 内部
        if sys.platform == "darwin":
            app_parent = os.path.dirname(os.path.dirname(os.path.dirname(exe_dir)))
            for cand in (app_parent, os.path.dirname(app_parent)):
                if os.path.isdir(os.path.join(cand, "devices")) and os.access(cand, os.W_OK):
                    return cand
            mac_dir = os.path.expanduser("~/Library/Application Support/OpenFlashStudio")
            os.makedirs(mac_dir, exist_ok=True)
            return mac_dir

        # Windows / Linux：如果 exe 放在仓库根目录或 dist/ 下，优先复用旁边的 devices/
        if os.path.isfile(os.path.join(exe_dir, "installed.flag")):
            # Inno Setup 安装版：程序目录只读/可升级替换，用户数据与内容包统一放 LOCALAPPDATA
            appdata = os.path.join(
                os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                "OpenFlashStudio",
            )
            os.makedirs(appdata, exist_ok=True)
            return appdata
        for cand in (exe_dir, os.path.dirname(exe_dir)):
            if os.path.isdir(os.path.join(cand, "devices")) and os.access(cand, os.W_OK):
                return cand
        # 否则测试 exe 所在目录是否可写
        try:
            probe = os.path.join(exe_dir, ".godox_write_test")
            with open(probe, "wb") as fh:
                fh.write(b"1")
            os.remove(probe)
            return exe_dir
        except OSError:
            pass
        fallback = os.path.join(
            os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share") or tempfile.gettempdir(),
            "OpenFlashStudio",
        )
        os.makedirs(fallback, exist_ok=True)
        return fallback

    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _find_chromium_app_browser() -> str | None:
    """查找系统自带 Edge 或 Chrome，用于以独立桌面应用窗口打开（无地址栏/标签栏）。"""
    if sys.platform == "darwin":
        mac_cands = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            os.path.expanduser("~/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
        ]
        for path in mac_cands:
            if os.path.isfile(path):
                return path
        return None
    if sys.platform != "win32":
        return shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("microsoft-edge")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return shutil.which("msedge") or shutil.which("chrome")


def _open_desktop_window(url: str, data_dir: str) -> bool:
    """尝试以独立桌面 App 窗口打开；失败时退回默认浏览器。"""
    browser = _find_chromium_app_browser()
    if browser:
        profile_dir = os.path.join(tempfile.gettempdir(), "OpenFlashStudio_EdgeProfile")
        cmd = [
            browser,
            f"--app={url}",
            "--window-size=1280,860",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        try:
            creationflags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
            subprocess.Popen(cmd, creationflags=creationflags)
            return True
        except OSError:
            pass
    webbrowser.open(url)
    return False


def main(argv: list[str] | None = None) -> int:
    _ensure_std_streams()
    args = list(sys.argv[1:] if argv is None else argv)

    # 配置环境与路径（必须在导入 studio / keypatch 之前执行）
    data_dir = _choose_data_dir()
    os.environ["GODOX_DATA_DIR"] = data_dir

    bundle_root = getattr(sys, "_MEIPASS", None) or os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))
    )
    for p in (bundle_root, os.path.join(bundle_root, "keypatch"), os.path.join(bundle_root, "studio")):
        if p not in sys.path:
            sys.path.insert(0, p)

    # 启用已安装的固件内容包（必须在导入 keypatch / server 之前）
    try:
        import openflash_update as _ofs_updater
        _ofs_updater.activate_content()
    except Exception:  # noqa: BLE001
        pass

    # 支持命令行直调模式（OpenFlashStudio.exe --cli scan / flash ...）
    if args and args[0] == "--cli":
        from flasher.godox_flash import main as cli_main
        return cli_main(args[1:])

    # 支持无头测试模式（--port 0 --no-open）用于自动化验收
    port = 0
    open_ui = True
    default_view = "flasher"
    i = 0
    while i < len(args):
        if args[i] == "--port" and i + 1 < len(args):
            port = int(args[i + 1])
            i += 2
        elif args[i] == "--no-open":
            open_ui = False
            i += 1
        elif args[i] == "--view" and i + 1 < len(args):
            default_view = args[i + 1]
            i += 2
        else:
            i += 1

    if not open_ui:
        os.environ["OPENFLASH_HEADLESS"] = "1"

    import server as studio_server  # noqa: E402

    builds_dir = os.path.join(data_dir, "builds")
    httpd = studio_server.make_server("127.0.0.1", port, builds_dir=builds_dir)
    actual_port = httpd.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/?view={default_view}&desktop=1"

    # 仅在打开了桌面窗口时启用空闲自动退出看门狗（窗口关闭后 ~5 秒优雅退出；刷写中绝不退出）
    stop_event = threading.Event()

    def _watchdog() -> None:
        while not stop_event.wait(1.0):
            # 如果有正在执行的刷写任务，绝对禁止退出
            fm = getattr(httpd, "_flasher_manager", None)
            if fm is not None:
                active_id = getattr(fm, "_active_job_id", None)
                if active_id:
                    job = fm.get_job(active_id)
                    if job and job.status in ("queued", "running"):
                        continue

            now = time.monotonic()
            last_ping = getattr(httpd, "_last_client_ping", 0.0)
            bye_at = getattr(httpd, "_client_bye_at", 0.0)
            started = getattr(httpd, "_desktop_started_at", now)

            if bye_at > 0 and (now - bye_at) >= 3.5 and last_ping < bye_at:
                httpd.shutdown()
                return
            # 兼容 Chromium/Edge 最小化或后台标签 60s 定时器节流：空闲心跳超时设为 180 秒，避免误杀仍在打开的窗口
            if last_ping > 0 and (now - last_ping) >= 180.0:
                httpd.shutdown()
                return
            # 兜底：若窗口一直未能连上，3 分钟后自动退出防滞留
            if last_ping == 0 and (now - started) >= 180.0:
                httpd.shutdown()
                return

    if open_ui:
        threading.Thread(target=_watchdog, daemon=True).start()
        threading.Timer(0.25, lambda: _open_desktop_window(url, data_dir)).start()
    else:
        print(f"READY {url}", flush=True)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        err_log = os.path.join(tempfile.gettempdir(), "OpenFlashStudio_error.log")
        try:
            with open(err_log, "w", encoding="utf-8") as fh:
                fh.write(traceback.format_exc())
        except OSError:
            pass
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"OpenFlashStudio 启动异常，日志已保存至:\n{err_log}",
                    "OpenFlashStudio 错误",
                    0x10,
                )
            except Exception:
                pass
        raise SystemExit(1)
