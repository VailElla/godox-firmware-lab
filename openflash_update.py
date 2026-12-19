# -*- coding: utf-8 -*-
"""OpenFlash Studio 更新客户端（桌面 EXE / Android / 源码运行共用）。

功能：
- 从 studio.zero-ai.cloud 更新中心获取 manifest / 公告 / 内容包 / Core 安装包信息；
- 校验内容包与 Core 清单的 RSA-2048 PKCS#1 v1.5 (SHA-256) 签名与 SHA-256；
- 原子安装固件内容包（keypatch/devices、families 等纯 Python 内容），下次启动生效；
- 支持下载 Core 更新包（EXE 安装器 / APK），校验后交给调用方安装。

仅使用 Python 标准库；不依赖 cryptography / requests，方便打包进 EXE 与 APK。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

UPDATE_BASE = os.environ.get("OPENFLASH_UPDATE_BASE", "https://studio.zero-ai.cloud/openflash").rstrip("/")
CHANNEL = os.environ.get("OPENFLASH_CHANNEL", "stable")
PLATFORM_WINDOWS = "windows"
PLATFORM_ANDROID = "android"
CORE_VERSION_WINDOWS = "9.1.2-r7"
CORE_VERSION_ANDROID = "4.4.0"

# 与服务器 /opt/zero-studio/shared/openflash/signing/private.pem 对应的 RSA-2048 公钥
PUBLIC_N_B64 = (
    "06ggtTDhRss8Hs3ZwadINLG4p3ckiUnbphs/46jlx9mYV9AOq5Kqb0VyUV5Aznfhs7NROMEd53qQaSwSiUPqzpH4kvtmprU2dkF3SlQ679kIMbTE0dmn419/4QFdqqGDy5lXvS/tDeazI29A8VNmiGbw4SKGHK0tewUICHBzKEj5hwE1Tap56ous7r1LgdRjvsgHFxFokxpVrB47Gc7I7Sek9W76gBVNRkBKlw33CufJ6W7QNJTrS7gULMh2itjqW680k/AY0ybnuWRwdZX4bIIbvVUmwGR1blPFi6oRKr3e5kTt+xveb3bPxr5AJWpukT/61n9pMfZdFnjmzitg3Q=="
)
PUBLIC_E = 65537
_SHA256_DIGESTINFO_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
_MAX_MANIFEST_BYTES = 4 * 1024 * 1024
_MAX_PACK_BYTES = 128 * 1024 * 1024
_UA = "OpenFlashStudio-Updater/1.0"


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _b64e(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def _version_key(version: str) -> tuple:
    """把 '9.1.2-r6' / '4.4.0' 转成可比较 tuple；非法值返回 ()。"""
    v = (version or "").strip().lower().lstrip("v")
    main, _, rev = v.partition("-r")
    nums = []
    for part in main.replace("_", ".").split("."):
        try:
            nums.append(int(part))
        except ValueError:
            return ()
    while len(nums) < 3:
        nums.append(0)
    try:
        rev_num = int(rev) if rev else 0
    except ValueError:
        rev_num = 0
    return (nums[0], nums[1], nums[2], rev_num)


def version_ge(current: str, required: str) -> bool:
    if not required:
        return True
    c, r = _version_key(current), _version_key(required)
    if not c or not r:
        return True
    return c >= r


def verify_signature(data: bytes, signature_b64: str) -> bool:
    """RSA-2048 PKCS#1 v1.5 + SHA-256 验签（纯 Python）。"""
    try:
        n = int.from_bytes(_b64d(PUBLIC_N_B64), "big")
        k = (n.bit_length() + 7) // 8
        sig = _b64d(signature_b64)
        if len(sig) != k:
            return False
        em = pow(int.from_bytes(sig, "big"), PUBLIC_E, n).to_bytes(k, "big")
        digest = hashlib.sha256(data).digest()
        tail = _SHA256_DIGESTINFO_PREFIX + digest
        expect_len = k - 3 - len(tail)
        if expect_len < 8:
            return False
        expected = b"\x00\x01" + b"\xff" * expect_len + b"\x00" + tail
        return em == expected
    except Exception:
        return False


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# --------------------------------------------------------------------------- #
# 数据目录 / 内容包加载
# --------------------------------------------------------------------------- #
def default_data_dir() -> str:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "OpenFlashStudio")
    return os.path.join(os.path.expanduser("~"), ".local", "share", "OpenFlashStudio")


def data_dir() -> str:
    d = (
        os.environ.get("OPENFLASH_DATA_DIR")
        or os.environ.get("GODOX_DATA_DIR")
        or default_data_dir()
    )
    return os.path.abspath(d)


def set_data_dir(path: str | os.PathLike[str]) -> str:
    d = os.path.abspath(str(path))
    os.environ["OPENFLASH_DATA_DIR"] = d
    os.makedirs(os.path.join(d, "openflash", "content"), exist_ok=True)
    os.makedirs(os.path.join(d, "openflash", "updates"), exist_ok=True)
    return d


def openflash_root(root: str | None = None) -> str:
    return os.path.join(root or data_dir(), "openflash")


def content_root(root: str | None = None) -> str:
    return os.path.join(openflash_root(root), "content")


def _read_json(path: str, default: Any = None) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def _write_json_atomic(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def current_pointer(root: str | None = None) -> dict[str, Any]:
    return _read_json(os.path.join(content_root(root), "current.json"), {}) or {}


def active_content_version(root: str | None = None) -> str:
    return str(current_pointer(root).get("version") or "")


def active_content_dir(root: str | None = None) -> str:
    ptr = current_pointer(root)
    version = str(ptr.get("version") or "")
    if not version:
        return ""
    d = os.path.join(content_root(root), version)
    return d if os.path.isdir(os.path.join(d, "keypatch")) else ""


def activate_content(root: str | None = None) -> str:
    """把已安装内容包的 keypatch 目录放到 sys.path 最前，必须在 import keypatch 之前调用。"""
    if root:
        set_data_dir(root)
    active = active_content_dir(root)
    if not active:
        return ""
    kp = os.path.join(active, "keypatch")
    os.environ["OPENFLASH_ACTIVE_CONTENT"] = active
    # 同时支持 "import devices" 与 "import keypatch.xxx"（后者需要内容包的父目录）
    parent = active
    for p in (parent, kp):
        while p in sys.path:
            sys.path.remove(p)
    sys.path.insert(0, parent)
    sys.path.insert(0, kp)
    return active_content_version(root)


# --------------------------------------------------------------------------- #
# HTTP / Manifest
# --------------------------------------------------------------------------- #
def _request_json(url: str, timeout: float = 10.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(_MAX_MANIFEST_BYTES)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("manifest is not an object")
    return data


def _download_to(url: str, dest: str, *, max_bytes: int = _MAX_PACK_BYTES, timeout: float = 30.0,
                 progress: Any = None) -> str:
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".part.%d" % os.getpid()
    total = 0
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as out:
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError("download too large: %d > %d" % (total, max_bytes))
            out.write(chunk)
            if callable(progress):
                try:
                    progress(total)
                except Exception:
                    pass
    os.replace(tmp, dest)
    return dest


def manifest_url(platform: str, core_version: str, channel: str = CHANNEL) -> str:
    qs = urllib.parse.urlencode({"platform": platform, "core": core_version, "channel": channel})
    return f"{UPDATE_BASE}/api/v1/manifest?{qs}"


def fetch_manifest(platform: str, core_version: str, channel: str = CHANNEL, timeout: float = 10.0) -> dict[str, Any]:
    return _request_json(manifest_url(platform, core_version, channel), timeout=timeout)


def announcements_url(platform: str = "", core_version: str = "", channel: str = CHANNEL) -> str:
    qs = urllib.parse.urlencode({"platform": platform, "core": core_version, "channel": channel})
    return f"{UPDATE_BASE}/api/v1/announcements?{qs}"


def check_updates(platform: str, core_version: str, channel: str = CHANNEL, timeout: float = 10.0,
                  root: str | None = None) -> dict[str, Any]:
    try:
        manifest = fetch_manifest(platform, core_version, channel, timeout=timeout)
    except Exception as exc:  # network / HTTP errors are non-fatal
        return {"ok": False, "error": str(exc), "platform": platform, "core_version": core_version}
    cur_content = active_content_version(root)
    content = manifest.get("content") or None
    content_update = None
    if content and str(content.get("version") or "") and str(content.get("version")) != cur_content:
        content_update = {
            "version": content.get("version"),
            "notes": content.get("notes", ""),
            "published_at": content.get("published_at", ""),
            "size": content.get("size"),
            "commit": content.get("commit", ""),
        }
    core = (manifest.get("core") or {}).get(platform) or None
    core_update = None
    if core and str(core.get("version") or "") and _version_key(str(core.get("version"))) > _version_key(core_version):
        core_update = {
            "version": core.get("version"),
            "notes": core.get("notes", ""),
            "size": core.get("size"),
            "url": core.get("url"),
            "filename": core.get("filename"),
            "version_code": core.get("version_code"),
        }
    return {
        "ok": True,
        "platform": platform,
        "core_version": core_version,
        "channel": channel,
        "checked_at": _now_iso(),
        "current_content": cur_content,
        "content_update": content_update,
        "core_update": core_update,
        "announcements": manifest.get("announcements") or [],
        "manifest": manifest,
    }


# --------------------------------------------------------------------------- #
# 内容包安装
# --------------------------------------------------------------------------- #
def _safe_zip_extract(zf: zipfile.ZipFile, dest: str) -> None:
    dest_abs = os.path.abspath(dest)
    for info in zf.infolist():
        name = info.filename
        if not name or name.endswith("/"):
            continue
        target = os.path.abspath(os.path.join(dest_abs, name))
        if not (target == dest_abs or target.startswith(dest_abs + os.sep)):
            raise ValueError("unsafe zip path: %s" % name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with zf.open(info) as src, open(target, "wb") as out:
            shutil.copyfileobj(src, out)


def verify_content_pack(pack_json_bytes: bytes, signature_b64: str) -> dict[str, Any]:
    if not verify_signature(pack_json_bytes, signature_b64):
        raise ValueError("content pack signature invalid")
    pack = json.loads(pack_json_bytes.decode("utf-8"))
    if not isinstance(pack, dict) or int(pack.get("schema", 0)) != 1:
        raise ValueError("unsupported content pack schema")
    if pack.get("kind") != "content":
        raise ValueError("not a content pack")
    return pack


def install_content_pack(manifest: dict[str, Any], platform: str, core_version: str,
                         root: str | None = None) -> dict[str, Any]:
    """下载、验签、校验并原子安装 manifest 中指定的内容包；下次启动生效。"""
    info = manifest.get("content") or {}
    version = str(info.get("version") or "")
    url = str(info.get("url") or "")
    sha = str(info.get("sha256") or "").lower()
    if not version or not url or not sha:
        raise ValueError("manifest has no content pack")
    base = content_root(root)
    os.makedirs(base, exist_ok=True)
    current = current_pointer(root)
    if current.get("version") == version and active_content_dir(root):
        return {"version": version, "changed": False, "activated": False}
    packs_dir = os.path.join(openflash_root(root), "tmp")
    os.makedirs(packs_dir, exist_ok=True)
    tmp_zip = os.path.join(packs_dir, f"content-{version}-{os.getpid()}.zip")
    _download_to(url, tmp_zip, max_bytes=_MAX_PACK_BYTES)
    if _sha256_file(tmp_zip) != sha:
        try:
            os.remove(tmp_zip)
        except OSError:
            pass
        raise ValueError("content pack sha256 mismatch")
    staging = os.path.join(packs_dir, f"staging-{version}-{os.getpid()}")
    if os.path.isdir(staging):
        shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging, exist_ok=True)
    try:
        with zipfile.ZipFile(tmp_zip) as zf:
            _safe_zip_extract(zf, staging)
        pack_path = os.path.join(staging, "openflash-pack.json")
        sig_path = os.path.join(staging, "openflash-pack.sig")
        if not os.path.isfile(pack_path) or not os.path.isfile(sig_path):
            raise ValueError("content pack missing openflash-pack.json / .sig")
        pack_bytes = Path(pack_path).read_bytes()
        signature = Path(sig_path).read_text(encoding="utf-8").strip()
        pack = verify_content_pack(pack_bytes, signature)
        if str(pack.get("version") or "") != version:
            raise ValueError("content pack version mismatch")
        min_core = pack.get("min_core") or {}
        required = min_core.get(platform) if isinstance(min_core, dict) else str(min_core or "")
        if required and not version_ge(core_version, str(required)):
            raise ValueError(f"content pack requires core >= {required}, current {core_version}")
        files = pack.get("files") or {}
        if not isinstance(files, dict) or not files:
            raise ValueError("content pack files map missing")
        for rel, expect in files.items():
            target = os.path.join(staging, rel.replace("/", os.sep))
            if not os.path.isfile(target):
                raise ValueError("content pack missing file: %s" % rel)
            if _sha256_file(target) != str(expect).lower():
                raise ValueError("content pack file hash mismatch: %s" % rel)
        if not os.path.isfile(os.path.join(staging, "keypatch", "common.py")):
            raise ValueError("content pack missing keypatch/common.py")
        dest = os.path.join(base, version)
        if os.path.isdir(dest):
            shutil.rmtree(dest, ignore_errors=True)
        os.replace(staging, dest)
        previous = current.get("version") if current else ""
        pointer = {
            "version": version,
            "sha256": sha,
            "pack_sha256": _sha256_bytes(pack_bytes),
            "installed_at": _now_iso(),
            "commit": pack.get("commit", ""),
            "previous": previous,
        }
        _write_json_atomic(os.path.join(base, "current.json"), pointer)
        # 保留最近 3 个内容包目录
        try:
            dirs = [d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))]
            dirs.sort(key=lambda d: os.path.getmtime(os.path.join(base, d)), reverse=True)
            for old in dirs[3:]:
                if old != version:
                    shutil.rmtree(os.path.join(base, old), ignore_errors=True)
        except Exception:
            pass
        return {
            "version": version,
            "changed": True,
            "activated": False,
            "requires_restart": True,
            "notes": pack.get("notes", ""),
            "commit": pack.get("commit", ""),
            "previous": previous,
        }
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        try:
            os.remove(tmp_zip)
        except OSError:
            pass


# --------------------------------------------------------------------------- #
# Core 更新下载
# --------------------------------------------------------------------------- #
def download_core_update(platform: str, core_version: str, channel: str = CHANNEL,
                         root: str | None = None, progress: Any = None) -> dict[str, Any]:
    info = check_updates(platform, core_version, channel=channel, root=root)
    if not info.get("ok"):
        raise RuntimeError(info.get("error") or "update check failed")
    upd = info.get("core_update")
    if not upd:
        return {"available": False}
    manifest = info["manifest"]
    core = (manifest.get("core") or {}).get(platform) or {}
    core_json_url = core.get("manifest_url") or ""
    if not core_json_url:
        raise ValueError("core manifest_url missing")
    cj = _request_json(core_json_url, timeout=15)
    sig = str(cj.get("signature") or "")
    core_meta = cj.get("core") or {}
    if sig:
        # 签名覆盖去掉 signature 字段后的规范化 JSON
        unsigned = dict(cj)
        unsigned.pop("signature", None)
        canonical = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if not verify_signature(canonical, sig):
            raise ValueError("core manifest signature invalid")
    url = str(core_meta.get("url") or "")
    sha = str(core_meta.get("sha256") or "").lower()
    filename = os.path.basename(str(core_meta.get("filename") or "OpenFlashStudio-update.bin"))
    if not url or not sha:
        raise ValueError("core metadata incomplete")
    updates = os.path.join(openflash_root(root), "updates")
    os.makedirs(updates, exist_ok=True)
    dest = os.path.join(updates, filename)
    _download_to(url, dest, max_bytes=256 * 1024 * 1024, progress=progress)
    if _sha256_file(dest) != sha:
        try:
            os.remove(dest)
        except OSError:
            pass
        raise ValueError("core file sha256 mismatch")
    return {"available": True, "version": core_meta.get("version"), "path": dest, "filename": filename,
            "sha256": sha, "version_code": core_meta.get("version_code")}


# --------------------------------------------------------------------------- #
# CLI（便于服务器/本地自测）
# --------------------------------------------------------------------------- #
def _main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="OpenFlash Studio updater")
    ap.add_argument("--platform", default="windows", choices=["windows", "android"])
    ap.add_argument("--core", default=os.environ.get("OPENFLASH_CORE_VERSION", "9.1.2-r6"))
    ap.add_argument("--root", default="")
    ap.add_argument("--channel", default=CHANNEL)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--install-content", action="store_true")
    ap.add_argument("--download-core", action="store_true")
    ap.add_argument("--activate", action="store_true")
    ap.add_argument("--sign", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    root = args.root or None
    if args.activate:
        print(activate_content(root))
        return 0
    if args.check or args.install_content or args.download_core:
        res = check_updates(args.platform, args.core, args.channel, root=root)
        if not res.get("ok"):
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 2
        if args.install_content and res.get("content_update"):
            print(json.dumps(install_content_pack(res["manifest"], args.platform, args.core, root=root), ensure_ascii=False, indent=2))
        if args.download_core:
            print(json.dumps(download_core_update(args.platform, args.core, args.channel, root=root), ensure_ascii=False, indent=2))
        if not args.install_content and not args.download_core:
            out = {k: v for k, v in res.items() if k != "manifest"}
            print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(_main())
