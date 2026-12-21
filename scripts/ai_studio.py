#!/usr/bin/env python3
"""Manage local Studio builds and explicitly confirmed USB updates."""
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
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work" / "ai-studio"
ENV = WORK / "venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
HOST = "127.0.0.1"


sys.path.insert(0, str(ROOT))
from scripts import ai_update as updates
from scripts.ai_update import Halt


def emit(result):
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")), flush=True)


def install(usb=False):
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
    imports = "import capstone, unicorn, PIL"
    extras = []
    if usb and os.name != "nt":
        imports += ", hid, usb.core"
        extras = ["hidapi>=0.14", "pyusb>=1.2"]
    probe = [*cmd, "-c", imports]
    if stamp.is_file() and stamp.read_text().strip() == digest:
        if subprocess.run(probe, capture_output=True).returncode == 0:
            return
    # Keep index credentials, local paths and installer logs out of the JSON response.
    pip = [*cmd, "-m", "pip", "--disable-pip-version-check", "--no-input",
           "install", "-r", str(req), *extras]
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
    return re.sub(r"[\s_().‐‑–—－-]+", "", s.casefold())


def describe(row):
    fw = row["firmware"]
    label = updates.NAMES.get(row["id"], row["model"])
    return {"id": row["id"], "model": label, "source": Path(fw["path"]).name,
            "state": "ready" if fw["matches"] else "mismatch" if fw["present"] else "missing",
            "fetchable": fw["fetchable"]}


def family(query):
    name = compact(query)
    return "ad200pro" if name in ("ad200pro一代", "ad200pro1", "一代ad200pro") else name


def find(rows, query):
    q = family(query)
    if not q:
        raise Halt("empty_query")
    pair = updates.PAIRS.get(q)
    candidates = set(pair or ())
    if q == "x2tc":
        candidates.add("x2tc")
    matches = [d for d in map(describe, rows) if (
        d["id"] in candidates if pair else q in compact(d["model"]) or q in compact(d["id"]))]
    result = {"ok": True, "count": len(matches), "matches": matches}
    if len(matches) != 1:
        result.update(needs_confirmation=True,
                      message="核对型号和卡口。可用 probe 检查升级协议，identify 检查已有的基础文件。")
        if pair:
            result.update(trial_order=list(pair), trial_protocol="G3 Legacy")
    return result


def resolve(rows, selection, *, confirmed=None):
    # Exact registry IDs are valid. Free text must name one complete model,
    # not just a unique prefix. E.g. 'X2T-S' does not identify a board.
    if any(row["id"] == selection for row in rows):
        return selection
    if family(selection) in updates.PAIRS:
        found = find(rows, selection)
        if confirmed:
            if any(item["id"] == confirmed for item in found["matches"]):
                return confirmed
            raise Halt("profile_device_mismatch")
        raise Halt("unknown_device", **{k: v for k, v in found.items() if k != "ok"})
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
    with generated(server, args.devices, settings) as (bundle, files, digest):
        (bundle / "manifest.json").unlink()
        if args.command == "new-pair":
            updates.save(bundle / "pairing.json", settings)
        dest = Path(tempfile.mkdtemp(prefix="result-", dir=WORK)) / "files"
        bundle.rename(dest)
    result = {"ok": True, "completed": True, "devices": args.devices,
              "verified": True, "flashed": False,
              "zip": (dest / "all.zip").relative_to(ROOT).as_posix(), "sha256": digest,
              "message": "已生成并校验文件，没有写入设备。"}
    if args.command == "new-pair":
        result["pairing"] = (dest / "pairing.json").relative_to(ROOT).as_posix()
    return result


@contextlib.contextmanager
def generated(server, devices, settings):
    payload = dict(settings, devices=devices, auto_fetch=False, verify=True)
    # Studio's original directory and file names may include private pairing data.
    # Return only an opaque local path and a checksum. Never print the manifest.
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        try:
            result = server.api_generate(payload, tmp)
        except (server.ApiError, server.common.PatchError):
            raise Halt("build_rejected")
        bundle = Path(tmp) / result["id"]
        files = result["files"]
        if [f["device"] for f in files] != devices:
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
        yield bundle, files, digest


def read_input(path, limit):
    if not path.is_file():
        raise Halt("input_missing")
    with path.open("rb") as source:
        data = source.read(limit + 1)
    if not data or len(data) > limit:
        raise Halt("input_rejected")
    return data


def identify(rows, data):
    digest = updates.sha(data)
    ids = [r["id"] for r in rows if r.get("original_sha256") == digest]
    if not ids:
        raise Halt("input_rejected")
    return ids


def targets(rows, selection, trial):
    if not selection:
        raise Halt("device_required")
    if not trial:
        return [resolve(rows, selection)]
    if family(selection) in updates.PAIRS and not any(r["id"] == selection for r in rows):
        return list(updates.PAIRS[family(selection)])
    first = resolve(rows, selection)
    pair = updates.pair_for(first)
    if not pair:
        raise Halt("not_trial_pair")
    return [first, next(d for d in pair if d != first)]


def desktop_data():
    """Read the standard desktop data location without launching the app."""
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/OpenFlashStudio"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "OpenFlashStudio"
    return Path.home() / ".local/share/OpenFlashStudio"


def studio_builds():
    """Index Studio manifests without returning key-bearing paths to an assistant."""
    for root in dict.fromkeys((ROOT / "studio", ROOT, desktop_data())):
        yield from manifests(root / "builds")


def manifests(root):
    if not root.is_dir() or root.is_symlink() or root.parent.is_symlink():
        return
    for path in root.glob("*/manifest.json"):
        if path.is_symlink() or path.parent.is_symlink():
            continue
        try:
            data = read_input(path, 8 * 1024 * 1024)
            item = json.loads(data, object_pairs_hook=unique_keys)
            ids = sorted({f["device"] for f in item["files"]})
            if not ids or not all(re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", d) for d in ids):
                continue
            security = item.get("ar_security") or {}
            needs_profile = security.get("level") != "legacy16" or bool(security.get("fingerprint"))
            yield {"saved": updates.sha(data)[:12], "devices": ids,
                   "needs_profile": needs_profile, "modified": int(path.stat().st_mtime)}, path
        except (Halt, OSError, ValueError, TypeError, AttributeError, KeyError):
            continue


def saved_settings(server, rows, ref, devices):
    """Read private data here. Return no credentials to the terminal or to a model."""
    if ref["kind"] == "preset":
        presets = server.api_list_key_presets(server.DEFAULT_BUILDS_DIR)["presets"]
        for root in dict.fromkeys((ROOT, desktop_data())):
            path = root / "key_presets.json"
            if root != Path(server.DEFAULT_BUILDS_DIR).parent and path.is_file() and not (
                    root.is_symlink() or path.is_symlink()):
                presets += server.api_list_key_presets(str(root / "builds"))["presets"]
        chosen = [p for p in presets if ref["value"] in (p["id"], p["name"])]
        if len(chosen) != 1:
            raise Halt("preset_not_unique")
        raw = {k: chosen[0][k] for k in ("key", "ar_secret")}
    else:
        if ref["kind"] == "saved":
            path = next((p for entry, p in studio_builds() if entry["saved"] == ref["value"]), None)
            if not path:
                raise Halt("profile_required")
        else:
            path = Path(ref["value"])
        if not path.is_file():
            raise Halt("profile_required")
        if path.stat().st_size > 8 * 1024 * 1024:
            raise Halt("invalid_profile")
        data = read_input(path, 8 * 1024 * 1024)
        if ref["kind"] == "saved" and updates.sha(data)[:12] != ref["value"]:
            raise Halt("profile_changed")
        raw = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_keys)
    if not isinstance(raw, dict):
        raise Halt("invalid_profile")
    key = raw.get("key")
    if isinstance(key, dict) and isinstance(raw.get("files"), list):
        # Studio build manifests deliberately omit independent AR material.
        if not any(isinstance(item, dict) and item.get("device") in devices for item in raw["files"]):
            raise Halt("profile_device_mismatch")
        security = raw.get("ar_security")
        if not isinstance(security, dict) or security.get("level") != "legacy16" or security.get("fingerprint"):
            raise Halt("ar_profile_required", message="这份清单没有完整的抗重放配置。请改用原配对配置或预设。")
        key = key.get("hex")
        if isinstance(key, str):
            key = key.removeprefix("0x")
    elif set(raw) - {"key", "ar_secret", "options"}:
        raise Halt("invalid_profile")
    options = raw.get("options", {})
    if (not isinstance(key, str) or not re.fullmatch("[0-9a-fA-F]{4}", key)
            or not isinstance(raw.get("ar_secret", ""), str)
            or not isinstance(options, dict) or set(options) - {r["id"] for r in rows}
            or not all(isinstance(v, dict) for v in options.values())):
        raise Halt("invalid_profile")
    server.common.validate_key(int(key, 16))
    return {"key": key.upper(), "ar_secret": raw.get("ar_secret", ""), "options": options}


def recipe(server, rows, args, temp):
    previous = updates.Session(WORK, args.reuse) if args.reuse else None
    if previous:
        if previous.state["stage"] != "working":
            raise Halt("previous_not_confirmed")
        if args.device and resolve(rows, args.device, confirmed=previous.device) != previous.device:
            raise Halt("profile_device_mismatch")
        args.device = previous.device
    devices = targets(rows, args.device, args.trial)
    if previous:
        ref = previous.plan["profile"]
        if ref["kind"] == "local":
            ref = {"kind": "file", "value": str(previous.path / "pairing.json")}
    elif args.profile:
        ref = {"kind": "file", "value": str(args.profile.absolute())}
    elif args.saved:
        ref = {"kind": "saved", "value": args.saved}
    elif args.preset:
        ref = {"kind": "preset", "value": args.preset}
    elif args.new_pair:
        updates.save(temp / "pairing.json", {"key": f"{server.common.random_key():04X}"})
        ref = {"kind": "file", "value": str(temp / "pairing.json")}
    else:
        raise Halt("profile_required")
    # A known result from an earlier, external trial can use the same local
    # recipe with the explicitly selected sibling, even in a single-image job.
    allowed_devices = list(updates.pair_for(devices[0])) or devices
    try:
        settings = saved_settings(server, rows, ref, allowed_devices)
    except (OSError, ValueError, server.common.PatchError):
        raise Halt("invalid_profile")
    if previous and updates.sha(updates.encode(settings)) != previous.plan["profile_hash"]:
        raise Halt("profile_changed", message="上次使用的配置已变。请用 --profile 或 --preset 明确选择当前配置。")
    profile_hash = updates.sha(updates.encode(settings))
    if args.new_pair:
        ref = {"kind": "local"}
    supplied = {}
    for field in args.changes:
        name, sep, value = field.partition("=")
        if not sep or not name or not value or name in supplied:
            raise Halt("invalid_option")
        supplied[name] = value
    opts = settings["options"]
    if opts and not any(d in opts for d in allowed_devices) and not previous:
        raise Halt("profile_device_mismatch")
    # If just one of a trial pair has custom options, use them for both boards.
    shared = next((opts[d] for d in allowed_devices if d in opts), {})
    normalized = {}
    for device in devices:
        base = previous.record["options"] if previous else opts.get(device, shared)
        try:
            normalized[device] = server.common.normalize_options(
                server._load_device(device).DEVICE, {**base, **supplied})
        except (server.common.PatchError, TypeError, ValueError):
            raise Halt("invalid_option", device=device, message="用 options 查看支持的功能和取值。")
    settings["options"] = normalized
    return devices, settings, ref, profile_hash, previous.state.get("serial") if previous else None


def ensure_inputs(server, rows, devices, args):
    sources = {}
    for file in args.source:
        data = read_input(file, server.MAX_UPLOAD)
        matches = set(identify(rows, data)).intersection(devices)
        if len(matches) != 1:
            raise Halt("input_rejected")
        device = matches.pop()
        if device in sources:
            raise Halt("duplicate_source")
        sources[device] = data
    for device in devices:
        item = pick(rows, device, allow_missing=True)
        if item["state"] == "missing":
            row = next(r for r in rows if r["id"] == device)
            app = desktop_data()
            cached = app / row["firmware"]["path"]
            if (device not in sources and not app.is_symlink() and cached.is_file()
                    and cached.resolve().is_relative_to((app / "devices").resolve())):
                data = read_input(cached, server.MAX_UPLOAD)
                if updates.sha(data) == row["original_sha256"]:
                    sources[device] = data
            if device in sources:
                server.api_upload(device, sources[device])
            elif args.offline or not item["fetchable"]:
                raise Halt("missing", device=device)
            elif not server.fw_fetcher.fetch_one(device).get("ok"):
                raise Halt("fetch_failed", device=device, message="可以用 --source 提供对应的基础文件。")
    rows = server._device_rows()
    for device in devices:
        pick(rows, device)
    return {r["id"]: r for r in rows if r["id"] in devices}


def prepare(server, rows, args, content):
    from flasher.firmware_probe import inspect_firmware

    with tempfile.TemporaryDirectory(dir=WORK) as temp:
        stage = Path(temp) / "plan"
        stage.mkdir(mode=0o700)
        devices, settings, ref, profile_hash, serial = recipe(server, rows, args, stage)
        by_id = ensure_inputs(server, rows, devices, args)
        records = []
        with generated(server, devices, settings) as (bundle, files, digest):
            with zipfile.ZipFile(bundle / "all.zip") as archive:
                members = archive.namelist()
            for device, item in zip(devices, files):
                row = by_id[device]
                src = ROOT / row["firmware"]["path"]
                stock = read_input(src, server.MAX_UPLOAD)
                if updates.sha(stock) != row["original_sha256"]:
                    raise Halt("mismatch", device=device)
                original = inspect_firmware(stock, filename=src.name)
                fw = inspect_firmware(bundle / item["filename"])
                if not (original.valid and fw.valid and original.protocol == fw.protocol):
                    raise Halt("verification_failed")
                if args.trial and (fw.protocol != "G3" or original.g3_is_v2_container or fw.g3_is_v2_container):
                    raise Halt("not_trial_pair")
                recovery = device + "-stock" + src.suffix
                (stage / recovery).write_bytes(stock)
                records.append({"id": device, "model": describe(row)["model"],
                                "stock": row["original_sha256"], "recovery": recovery,
                                "member": members.index(item["filename"]), "sha256": item["sha256"],
                                "options": settings["options"][device]})
            (bundle / "all.zip").rename(stage / "all.zip")
        session = updates.Session.create(WORK, stage, {
            "devices": devices, "variants": records, "profile": ref, "profile_hash": profile_hash,
            "zip": digest, "content": content, "serial": serial, "offline": args.offline,
        })
    path = session.path.relative_to(ROOT)
    result = dict(session.summary(), verified=True, zip=(path / "all.zip").as_posix(),
                  sha256=digest, options=settings["options"],
                  recovery=[(path / r["recovery"]).as_posix() for r in records])
    if args.new_pair:
        result["pairing"] = (path / "pairing.json").as_posix()
    return result


def local_action(args):
    if args.command == "history":
        jobs = []
        for folder in WORK.glob("*"):
            if not re.fullmatch("[0-9a-f]{64}", folder.name):
                continue
            try:
                session = updates.Session(WORK, folder.name[:10])
            except Halt:
                continue
            jobs.append({"job": session.job, "device": session.device,
                         "stage": session.state["stage"], "created": session.plan["created"]})
        builds = sorted((entry for entry, _ in studio_builds()), key=lambda x: x["modified"], reverse=True)
        return {"ok": True, "jobs": sorted(jobs, key=lambda x: x["created"], reverse=True),
                "builds": builds, "flashed": False,
                "message": "列出本项目的更新任务及本地工坊的生成记录。列表为空不能排除其他程序正在刷写。"}
    if args.command == "progress":
        return updates.Session(WORK, args.job).summary()
    with updates.exclusive(WORK):
        return updates.Session(WORK, args.job).feedback(args.outcome)


def sync_rules(updater):
    """Update signed data only. Client executables are not part of this workflow."""
    # The source CLI uses the desktop updater's content compatibility version
    # on all hosts. It never downloads or runs the platform's core installer.
    core = updater.CORE_VERSION_WINDOWS
    try:
        result = updater.check_updates("windows", core, root=str(ROOT), timeout=25)
        if not result.get("ok"):
            raise Halt("update_check_failed")
        meta = result["manifest"]["content"]
        url = urlsplit(meta["url"])
        if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}", meta["version"])
                or url.scheme != "https" or url.netloc != "studio.zero-ai.cloud"
                or not url.path.startswith("/openflash/files/content/")):
            raise Halt("invalid_update")
        return updater.install_content_pack(result["manifest"], "windows", core, str(ROOT))
    except Halt:
        raise
    except Exception:
        raise Halt("update_failed", message="检查联网、内容包签名和核心版本。尚未写入设备。")


def activate_rules(updater):
    """Verify cached content too, including the same-version fast path."""
    try:
        version = updater.active_content_version(str(ROOT))
        if not version:
            if (ROOT / "openflash/content/current.json").exists():
                raise Halt("invalid_update")
            return ""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}", version):
            raise Halt("invalid_update")
        active = Path(updater.active_content_dir(str(ROOT)))
        if active.resolve() != ROOT / "openflash" / "content" / version:
            raise Halt("invalid_update")
        meta = updater.verify_content_pack((active / "openflash-pack.json").read_bytes(),
                                           (active / "openflash-pack.sig").read_text().strip())
        files = meta["files"]
        minimum = meta.get("min_core") or {}
        required = minimum.get("windows") if isinstance(minimum, dict) else minimum
        if required and not updater.version_ge(updater.CORE_VERSION_WINDOWS, required):
            raise Halt("invalid_update")
        if (meta["version"] != version or "keypatch/common.py" not in files
                or any(p.is_symlink() for p in active.rglob("*"))
                or {p.relative_to(active).as_posix() for p in active.rglob("*.py")} != set(files)
                or any(updates.sha((active / name).read_bytes()) != checksum
                       for name, checksum in files.items())):
            raise Halt("invalid_update")
        # On older source trees Studio prepends the built-in path unless present.
        sys.path.insert(0, str(ROOT / "keypatch"))
        if updater.activate_content(str(ROOT)) != version:
            raise Halt("invalid_update")
        return version
    except Exception:
        raise Halt("invalid_update")


def update_action(args):
    import openflash_update as updater
    if args.command == "refresh" or getattr(args, "latest", False):
        installed = sync_rules(updater)
    content = activate_rules(updater)
    if args.command == "refresh":
        return {"ok": True, "content": content, "changed": installed["changed"], "flashed": False}
    from studio import server
    if content and not Path(server.common.__file__).resolve().is_relative_to(
            ROOT / "openflash" / "content" / content):
        raise Halt("invalid_update")
    rows = server._device_rows()
    if not rows or len(rows) != len(server._device_ids()):
        raise Halt("registry_incomplete")
    if args.command == "probe":
        return updates.probe(updates.connect(), rows, ROOT)
    if args.command in ("flash", "restore"):
        return updates.Session(WORK, args.job).transfer(
            rows, ROOT, restore=args.command == "restore", confirm=args.confirm)
    return prepare(server, rows, args, content or "source")


def unquote_values(argv):
    """Shells can leave typographic quotes in argv and split a quoted name."""
    if not argv or argv[0] not in ("find", "options", "identify", "fetch", "import-file",
                                  "build", "new-pair", "update"):
        return argv
    pairs = {"“": "”", "‘": "’", "「": "」", "『": "』"}
    values = iter(argv)
    result = []
    for value in values:
        end = pairs.get(value[:1])
        if end:
            while not value.endswith(end):
                part = next(values, None)
                if not part or part.startswith("-") or end in value:
                    raise Halt("invalid_arguments", message="请核对型号或文件路径两端的引号。")
                value += " " + part
            value = value[1:-1]
            if not value.strip() or value.startswith("-"):
                raise Halt("invalid_arguments")
        result.append(value)
    return result


class Parser(argparse.ArgumentParser):
    def parse_args(self, args=None, namespace=None):
        return super().parse_args(unquote_values(sys.argv[1:] if args is None else args), namespace)

    def error(self, message):
        if self.prog.endswith(" build") and "profile" in message:
            raise Halt("profile_required")
        if "--latest" in message and "--offline" in message:
            raise Halt("invalid_arguments", message="离线时只用 --offline，联网更新规则时只用 --latest。")
        raise Halt("invalid_arguments")


def parser():
    p = Parser(description=__doc__, allow_abbrev=False)
    cmds = p.add_subparsers(dest="command", required=True)
    cmds.add_parser("setup", allow_abbrev=False).add_argument("--usb", action="store_true")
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
    cmds.add_parser("probe")
    cmds.add_parser("refresh")
    cmds.add_parser("history")
    cmds.add_parser("identify").add_argument("file", type=Path)
    cmds.add_parser("options").add_argument("device")
    u = cmds.add_parser("update", allow_abbrev=False)
    u.add_argument("device", nargs="?")
    sources = u.add_mutually_exclusive_group()
    sources.add_argument("--profile", type=Path)
    sources.add_argument("--saved", metavar="BUILD")
    sources.add_argument("--preset")
    sources.add_argument("--new-pair", action="store_true")
    sources.add_argument("--reuse", metavar="JOB")
    network = u.add_mutually_exclusive_group()
    network.add_argument("--offline", action="store_true")
    network.add_argument("--latest", action="store_true")
    u.add_argument("--set", dest="changes", action="append", default=[], metavar="OPTION=VALUE")
    u.add_argument("--trial", action="store_true")
    u.add_argument("--source", type=Path, action="append", default=[])
    for name in ("flash", "restore"):
        transfer = cmds.add_parser(name, allow_abbrev=False)
        transfer.add_argument("job")
        transfer.add_argument("--confirm", metavar="DEVICE_ID")
    cmds.add_parser("progress").add_argument("job")
    result = cmds.add_parser("feedback")
    result.add_argument("job")
    result.add_argument("outcome", choices=("ok", "abnormal"))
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
    if args.command in ("history", "feedback", "progress"):
        if args.command == "feedback" and not WORK.is_dir():
            raise Halt("unknown_job")
        return local_action(args)
    if Path(sys.prefix).resolve() != ENV.resolve():
        offline = getattr(args, "offline", False)
        if args.command in ("flash", "restore"):
            offline = updates.Session(WORK, args.job).plan.get("offline", False)
        if args.command in ("setup", "deploy", "probe", "update", "flash", "restore", "refresh") and not offline:
            install(usb=getattr(args, "usb", False) or args.command in ("probe", "flash", "restore"))
        if not PYTHON.is_file() or not (ENV / "requirements.sha256").is_file():
            raise Halt("setup_required")
        relaunch(PYTHON)
    # Keep imports, downloads and generated files in this checkout.
    os.environ["GODOX_DATA_DIR"] = os.environ["OPENFLASH_DATA_DIR"] = str(ROOT)
    os.environ.pop("GODOX_AR_SECRET", None)
    os.environ.pop("OPENFLASH_ACTIVE_CONTENT", None)
    if args.command in ("refresh", "update", "flash", "restore", "probe"):
        with updates.exclusive(WORK):
            return update_action(args)
    import openflash_update as updater
    activate_rules(updater)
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
    if args.command == "identify":
        devices = identify(rows, read_input(args.file, server.MAX_UPLOAD))
        return {"ok": True, "devices": devices, "hardware_identified": False}
    if args.command == "options":
        device = resolve(rows, args.device)
        row = next(r for r in rows if r["id"] == device)
        fields = ("id", "type", "default", "min", "max", "implies", "requires", "conflicts")
        options = []
        for opt in row.get("options", []):
            spec = {k: opt[k] for k in fields if k in opt}
            if "choices" in opt:
                spec["choices"] = server.common._enum_choices(opt)
            options.append(spec)
        return {"ok": True, "device": device, "options": options,
                "capabilities": row["capabilities"], "power": row["power"]}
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
