#!/usr/bin/env python3
"""Set up Studio locally, inspect sources or generate verified files without flashing devices."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import signal
import shutil
import subprocess
import sys
import tempfile
import threading
import venv
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work" / "ai-studio"
ENV = WORK / "venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
HOST = "127.0.0.1"


class Halt(Exception):
    def __init__(self, code, **details):
        self.result = {"ok": False, "error": code, **details}
        hints = {
            "profile_required": "请先问用户本机配置文件的路径，不要猜路径或新建配对。",
            "invalid_profile": "请用户在本机检查配置格式，不要索取配置内容。",
            "input_rejected": "文件内容与该设备不符，已拒绝。核对型号、硬件版本及文件。",
            "mismatch": "现有文件与对应型号不符，已停止。请先核对版本。",
            "setup_required": "先运行 setup，再重试原命令。",
            "missing": "缺少该设备的输入文件。请核对型号和文件来源。",
            "busy": "有任务进行中，请等待任务结束。",
        }
        if code in hints:
            self.result["message"] = hints[code]


def emit(result):
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")), flush=True)


def install():
    """Only install in a private environment. Reuse a working setup offline."""
    if not PYTHON.is_file():
        created = False
        try:
            if not ENV.exists():
                ENV.mkdir(parents=True, mode=0o700)
                created = True
            # Match python -m venv: copying a relocatable Unix interpreter can
            # lose its standard library when the launcher itself is a symlink.
            venv.create(ENV, with_pip=True, symlinks=os.name != "nt")
        except (OSError, subprocess.SubprocessError):
            if created:
                shutil.rmtree(ENV, ignore_errors=True)
            raise Halt("venv_failed")
    req = ROOT / "requirements.txt"
    stamp = ENV / "requirements.sha256"
    digest = hashlib.sha256(req.read_bytes()).hexdigest()
    cmd = [str(PYTHON), "-I", "-B"]
    probe = [*cmd, "-c", "import capstone, unicorn, PIL"]
    if stamp.is_file() and stamp.read_text().strip() == digest:
        if subprocess.run(probe, capture_output=True).returncode == 0:
            return
    # Keep index credentials, local paths and installer logs out of the JSON response.
    pip = [*cmd, "-m", "pip", "--disable-pip-version-check", "--no-input",
           "install", "-r", str(req)]
    if subprocess.run(pip, capture_output=True).returncode:
        raise Halt("install_failed")
    if subprocess.run(probe, capture_output=True).returncode:
        raise Halt("import_failed")
    stamp.write_text(digest, encoding="ascii")


def health(port):
    if not 1 <= port <= 65535:
        raise Halt("invalid_port")
    conn = http.client.HTTPConnection(HOST, port, timeout=20)
    try:
        conn.request("GET", "/api/health")
        r = conn.getresponse()
        data = json.loads(r.read(4096))
        if (r.status != 200 or not isinstance(data, dict) or data.get("ok") is not True
                or type(data.get("devices")) is not int or data["devices"] < 1
                or not isinstance(data.get("version"), str) or not data["version"]):
            raise Halt("health_failed")
    except (OSError, ValueError, http.client.HTTPException):
        raise Halt("health_failed")
    finally:
        conn.close()
    return {"ok": True, "url": f"http://{HOST}:{port}/", "port": port,
            "version": data["version"], "devices": data["devices"]}


def serve(server, port):
    if not 0 <= port <= 65535:
        raise Halt("invalid_port")
    try:
        httpd = server.make_server(HOST, port)
    except OSError:
        raise Halt("listen_failed")

    class QuietHandler(httpd.RequestHandlerClass):
        # HTTP request paths may include private export names.
        def log_message(self, fmt, *args):
            pass

    httpd.RequestHandlerClass = QuietHandler
    with httpd:
        # A terminal runner may inherit an ignored SIGINT. Handle it in the owner.
        stopping = threading.Event()
        saved = {}
        for sig in (signal.SIGINT, signal.SIGTERM):
            saved[sig] = signal.signal(sig, lambda *_: stopping.set())
        worker = threading.Thread(target=httpd.serve_forever, args=(0.2,), daemon=True)
        worker.start()
        try:
            result = health(httpd.server_port)
            if result["devices"] != len(server._device_ids()):
                raise Halt("registry_incomplete")
            emit(result)
            while worker.is_alive():
                if stopping.wait(0.3):
                    stopping.clear()
                    jobs = getattr(httpd, "_flasher_manager", None)
                    if getattr(jobs, "_active_job_id", None) or server._gen_lock.locked():
                        emit({"ok": False, "error": "busy"})
                        continue
                    return
            raise Halt("server_stopped")
        finally:
            httpd.shutdown()
            for sig, handler in saved.items():
                signal.signal(sig, handler)


def compact(s):
    return re.sub(r"[\s_()\-]+", "", s.casefold())


def describe(row):
    fw = row["firmware"]
    label = {"it32": "iT32 普通版", "x2ts_v1": "X2T-S 标准版", "ad600m": "AD600M/AD600BM (G1)",
             "v860iin": "V860II-N (G1)"}.get(row["id"], row["model"])
    return {"id": row["id"], "model": label, "source": Path(fw["path"]).name,
            "state": "ready" if fw["matches"] else "mismatch" if fw["present"] else "missing",
            "fetchable": fw["fetchable"]}


def find(rows, query):
    q = compact(query)
    if not q:
        raise Halt("empty_query")
    matches = [d for d in map(describe, rows) if q in compact(d["model"]) or q in compact(d["id"])]
    if len(matches) != 1:
        # Names are enough to ask a follow-up. Do not offer a guessed machine ID.
        return {"ok": True, "count": len(matches), "matches": [{"model": d["model"]} for d in matches],
                "needs_confirmation": True,
                "message": "请核对完整型号、卡口和硬件版本。版本不明时不要选、不要下载、不要试刷。"}
    return {"ok": True, "count": 1, "matches": matches}


def resolve(rows, selection):
    # Exact registry IDs are valid. Free text must name one complete model,
    # not just a unique prefix. E.g. 'X2T-S' does not identify a board.
    if any(row["id"] == selection for row in rows):
        return selection
    exact = [item["id"] for item in map(describe, rows) if compact(item["model"]) == compact(selection)]
    if len(exact) != 1:
        raise Halt("unknown_device", message="请先用 find 核对完整型号和版本，不要猜 ID。")
    return exact[0]


def pick(rows, device, *, allow_missing=False):
    found = next((r for r in rows if r["id"] == device), None)
    if not found:
        raise Halt("unknown_device")
    item = describe(found)
    if item["state"] == "mismatch" or (not allow_missing and item["state"] == "missing"):
        raise Halt(item["state"], device=device)
    return item


def get_image(server, rows, args):
    args.device = resolve(rows, args.device)
    item = pick(rows, args.device, allow_missing=True)
    if args.command == "import-file":
        if not args.file.is_file():
            raise Halt("input_missing")
        with args.file.open("rb") as source:
            data = source.read(server.MAX_UPLOAD + 1)
        expected = next(r["original_sha256"] for r in rows if r["id"] == args.device)
        if len(data) > server.MAX_UPLOAD or hashlib.sha256(data).hexdigest() != expected:
            raise Halt("input_rejected")
        if item["state"] == "missing":
            server.api_upload(args.device, data)
    elif item["state"] == "missing":
        if not item["fetchable"] or not server.fw_fetcher.fetch_one(args.device)["ok"]:
            raise Halt("fetch_failed")
    return {"ok": True, **pick(server._device_rows(), args.device)}


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Halt("invalid_profile")
    return obj


def profile(server, args):
    if args.command == "new-pair":
        return {"key": f"{server.common.random_key():04X}"}
    try:
        if not args.profile or not args.profile.is_file():
            raise Halt("profile_required")
        if args.profile.stat().st_size > 256 * 1024:
            raise Halt("invalid_profile")
        data = json.loads(args.profile.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
        if (not isinstance(data, dict) or set(data) - {"key", "ar_secret", "options"}
                or not isinstance(data.get("key"), str)
                or not re.fullmatch(r"[0-9a-fA-F]{4}", data["key"])
                or not isinstance(data.get("ar_secret", ""), str)):
            raise Halt("invalid_profile")
        server.common.validate_key(int(data["key"], 16))
        opts = data.get("options", {})
        if (not isinstance(opts, dict) or set(opts) - set(args.devices)
                or not all(isinstance(value, dict) for value in opts.values())):
            raise Halt("invalid_profile")
        return data
    except (ValueError, OSError, server.common.PatchError):
        raise Halt("invalid_profile")


def build(server, rows, args):
    args.devices = [resolve(rows, item) for item in args.devices]
    if len(set(args.devices)) != len(args.devices):
        raise Halt("duplicate_device")
    for device in args.devices:
        pick(rows, device)
    settings = profile(server, args)
    payload = dict(settings, devices=args.devices, auto_fetch=False, verify=True)
    # Studio's original directory and file names may include private pairing data.
    # Return only an opaque local path and a checksum. Never print the manifest.
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        try:
            result = server.api_generate(payload, tmp)
        except (server.ApiError, server.common.PatchError):
            raise Halt("build_rejected")
        bundle = Path(tmp) / result["id"]
        files = result["files"]
        if [f["device"] for f in files] != args.devices:
            raise Halt("incomplete_output")
        with zipfile.ZipFile(bundle / "all.zip") as archive:
            if sorted(archive.namelist()) != sorted(f["filename"] for f in files):
                raise Halt("incomplete_output")
            for item in files:
                checks = item["verify_results"]
                data = archive.read(item["filename"])
                if (not checks or not all(c["ok"] is True for c in checks)
                        or hashlib.sha256(data).hexdigest() != item["sha256"]
                        or data != (bundle / item["filename"]).read_bytes()):
                    raise Halt("verification_failed")
        digest = hashlib.sha256((bundle / "all.zip").read_bytes()).hexdigest()
        (bundle / "manifest.json").unlink()
        if args.command == "new-pair":
            (bundle / "pairing.json").write_text(json.dumps(settings), encoding="utf-8")
        dest = Path(tempfile.mkdtemp(prefix="result-", dir=WORK)) / "files"
        bundle.rename(dest)
    return {"ok": True, "completed": True, "devices": args.devices,
            "verified": True, "flashed": False,
            "zip": (dest / "all.zip").relative_to(ROOT).as_posix(), "sha256": digest,
            "message": "全部文件已生成并验证。任务结束，请报告 zip 路径。没有刷机。"}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        if self.prog.endswith(" build") and "profile" in message:
            raise Halt("profile_required")
        raise Halt("invalid_arguments")


def parser():
    p = Parser(description=__doc__, allow_abbrev=False)
    cmds = p.add_subparsers(dest="command", required=True)
    cmds.add_parser("setup")
    cmds.add_parser("deploy").add_argument("--port", type=int, default=0)
    cmds.add_parser("status").add_argument("port", type=int)
    cmds.add_parser("find").add_argument("query")
    cmds.add_parser("fetch").add_argument("device")
    load = cmds.add_parser("import-file")
    load.add_argument("device")
    load.add_argument("file", type=Path)
    b = cmds.add_parser("build", allow_abbrev=False)
    b.add_argument("devices", nargs="+")
    b.add_argument("profile", type=Path, help="Local JSON profile, kept out of the command output")
    cmds.add_parser("new-pair", allow_abbrev=False).add_argument("devices", nargs="+")
    return p


def relaunch(interpreter):
    child = [str(interpreter), "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), *sys.argv[1:]]
    if os.name != "nt":
        os.execv(child[0], child)
    raise SystemExit(subprocess.call(child))


def execute(args):
    if args.command == "status":
        return health(args.port)
    if (ROOT / "work").is_symlink() or WORK.is_symlink() or ENV.is_symlink():
        raise Halt("unsafe_workspace")
    if sys.version_info < (3, 10):
        # Some Macs ship an older python3 alongside a supported interpreter.
        for name in ("python3.12", "python3.13", "python3.11", "python3.10", "python3.14"):
            candidate = shutil.which(name)
            if candidate and subprocess.run(
                [candidate, "-I", "-c", "import sys; sys.exit(sys.version_info < (3, 10))"],
                capture_output=True,
            ).returncode == 0:
                relaunch(Path(candidate).resolve())
        raise Halt("python_too_old")
    if Path(sys.prefix).resolve() != ENV.resolve():
        if args.command in ("setup", "deploy"):
            install()
        if not PYTHON.is_file() or not (ENV / "requirements.sha256").is_file():
            raise Halt("setup_required")
        relaunch(PYTHON)
    # Keep imports, downloads and generated files in this checkout.
    os.environ["GODOX_DATA_DIR"] = str(ROOT)
    os.environ["OPENFLASH_DATA_DIR"] = str(ROOT)
    sys.path.insert(0, str(ROOT))
    from studio import server
    if args.command == "deploy":
        serve(server, args.port)
        return None
    rows = server._device_rows()
    if not rows or len(rows) != len(server._device_ids()):
        raise Halt("registry_incomplete")
    if args.command == "setup":
        return {"ok": True, "version": server.VERSION, "devices": len(rows)}
    if args.command == "find":
        return find(rows, args.query)
    if args.command in ("fetch", "import-file"):
        return get_image(server, rows, args)
    return build(server, rows, args)


def main():
    os.umask(0o077)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        args = parser().parse_args()
        if args.command != "deploy":
            with contextlib.redirect_stdout(None):
                result = execute(args)
        else:
            result = execute(args)
    except Halt as exc:
        result = exc.result
    except Exception as exc:
        # Exceptions from a device module can contain a key or the full input path.
        result = {"ok": False, "error": "operation_failed", "kind": type(exc).__name__}
    if result is not None:
        emit(result)
        return 0 if result["ok"] else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
