#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""studio/fw_fetcher.py — 神牛官方固件自动拉取与 SHA-256 校验安装引擎。

纯 Python 3.11 标准库实现（零外部 pip 依赖）：
  - 读取 studio/official_sources.json 中的 122 台设备官方下载源；
  - 单设备粒度互斥锁，避免并发请求重复下载同一设备固件；
  - 支持直接二进制（.bin/.dfu/.fri）、.zip（含嵌套 zip 与 CP437/GB18030 文件名解码）、
    .rar（自动探测系统 tar.exe / 7z / UnRAR / WinRAR）以及官网实时页面抓取兜底；
  - 严格校验 SHA-256 与路径安全后，通过临时文件原子替换落盘到 devices/<id>/firmware/。
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
_FROZEN = bool(getattr(sys, "frozen", False))
_BUNDLE_ROOT = getattr(sys, "_MEIPASS", None) or os.path.dirname(HERE)
REPO = os.environ.get("GODOX_DATA_DIR") or (os.path.dirname(sys.executable) if _FROZEN else os.path.dirname(HERE))
KEYPATCH_DIR = os.path.join(_BUNDLE_ROOT, "keypatch")
SOURCES_PATH = os.path.join(_BUNDLE_ROOT, "studio", "official_sources.json") if getattr(sys, "frozen", False) else os.path.join(HERE, "official_sources.json")

if KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, KEYPATCH_DIR)

import common  # noqa: E402
import devices as dev_registry  # noqa: E402

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
HTTP_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
}

MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_NESTED_DEPTH = 4
_CRAWL_CACHE_TTL = 120.0
_CRAWL_MAX_PAGES = 12
_CRAWL_MAX_CANDIDATES = 6

_FALLBACK_META = {
    "ad100": {"kind": "flash", "model": "AD100 Pro", "firmware_version": "V9.1.2"},
    "ad200": {"kind": "flash", "model": "AD200 Pro", "firmware_version": "V9.1.2"},
    "x3c": {"kind": "trigger", "model": "X3-C", "firmware_version": "V9.1.2"},
    "x3pros": {"kind": "trigger", "model": "X3 Pro S", "firmware_version": "V9.1.2"},
    "x2ts": {"kind": "trigger", "model": "X2T-S", "firmware_version": "V9.1.2"},
}

_SAFE_DEVICE_ID = set("0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_-")
_ARCHIVE_EXTS = (".zip", ".rar")
_FIRMWARE_EXTS = (".bin", ".dfu", ".fri", ".hex", ".s19", ".fw")

_sources_lock = threading.Lock()
_sources_cache: tuple[tuple[int, ...] | None, dict[str, dict]] = (None, {})

_locks_guard = threading.Lock()
_device_locks: dict[str, threading.Lock] = {}

_crawl_lock = threading.Lock()
_crawl_cache: dict[str, tuple[float, list[dict], str | None]] = {}


def _get_device_lock(device_id: str) -> threading.Lock:
    with _locks_guard:
        lock = _device_locks.get(device_id)
        if lock is None:
            lock = threading.Lock()
            _device_locks[device_id] = lock
        return lock


def file_cache_signature(st: os.stat_result) -> tuple[int, ...]:
    """同时检查文件身份与时间，识别保留原始修改时间的同长度替换。"""
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _load_sources() -> dict[str, dict]:
    with _sources_lock:
        global _sources_cache
        if not os.path.isfile(SOURCES_PATH):
            _sources_cache = (None, {})
            return {}
        try:
            sig = file_cache_signature(os.stat(SOURCES_PATH))
        except OSError:
            return {}
        if _sources_cache[0] == sig:
            return _sources_cache[1]
        with open(SOURCES_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise ValueError("official_sources.json 根节点必须是 JSON 对象")
        cleaned: dict[str, dict] = {}
        for k, v in data.items():
            if isinstance(k, str) and isinstance(v, dict):
                cleaned[k] = v
        _sources_cache = (sig, cleaned)
        return cleaned


def get_sources() -> dict[str, dict]:
    """返回 official_sources.json 中的官方下载源映射副本。"""
    src = _load_sources()
    return {
        k: {
            "urls": list(v.get("urls") or []),
            "page_url": v.get("page_url", ""),
            "expected_filename": v.get("expected_filename", ""),
            "sha256": v.get("sha256", ""),
            "version": v.get("version", ""),
            "title": v.get("title", ""),
        }
        for k, v in src.items()
    }


def _device_ids() -> list[str]:
    ids = getattr(dev_registry, "DEVICE_IDS", None)
    if ids is None:
        ids = [d for d in dir(dev_registry) if not d.startswith("_")]
    return list(ids)


def _load_device(device_id: str):
    if not device_id or any(ch not in _SAFE_DEVICE_ID for ch in device_id):
        return None
    load = getattr(dev_registry, "get", None)
    if load is not None:
        return load(device_id)
    return dev_registry.load(device_id)


def _rel_path(path: str) -> str:
    try:
        return os.path.relpath(path, REPO).replace(os.sep, "/")
    except ValueError:
        return path


def _safe_target_path(image_path: str, expected_filename: str = "") -> str:
    """将设备声明的 image 路径解析并严格限制在仓库 devices/ 目录内。"""
    if not image_path or ".." in image_path.replace("\\", "/").split("/"):
        raise ValueError("非法的固件路径: %r" % image_path)
    joined = image_path if os.path.isabs(image_path) else os.path.join(REPO, image_path)
    # 读取会跟随最后一层链接，原子替换则写入链接本身所在的目录。两处都要检查。
    dst = os.path.join(os.path.realpath(os.path.dirname(joined)), os.path.basename(joined))
    abs_repo = os.path.realpath(REPO)
    abs_devices = os.path.realpath(os.path.join(REPO, "devices"))
    for path in (dst, os.path.realpath(dst)):
        if os.path.commonpath([abs_repo, path]) != abs_repo:
            raise ValueError("固件目标路径越界仓库目录: %s" % image_path)
        if os.path.commonpath([abs_devices, path]) != abs_devices:
            raise ValueError("固件目标路径必须位于 devices/ 下: %s" % image_path)
    if expected_filename and os.path.basename(dst) != expected_filename:
        raise ValueError("固件文件名与预期不一致: %s != %s" % (os.path.basename(dst), expected_filename))
    return dst


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def _device_meta(device_id: str, mod) -> dict:
    info = dict(getattr(mod, "DEVICE", {}) or {})
    fb = _FALLBACK_META.get(device_id, {})
    return {
        "id": device_id,
        "name": info.get("name", device_id),
        "kind": info.get("kind") or fb.get("kind", "flash"),
        "model": info.get("model") or fb.get("model", info.get("name", device_id)),
        "version": info.get("firmware_version") or fb.get("firmware_version", ""),
        "image": info.get("image", ""),
        "sha256": (info.get("sha256") or "").lower(),
    }


def _build_device_status(device_id: str, mod, src_entry: dict | None) -> dict:
    meta = _device_meta(device_id, mod)
    image = meta["image"]
    expected_fn = (src_entry or {}).get("expected_filename") or (os.path.basename(image) if image else "")
    abs_path = ""
    if image:
        try:
            abs_path = _safe_target_path(image, expected_fn)
        except ValueError:
            abs_path = ""
    present = bool(abs_path) and os.path.isfile(abs_path)
    actual_sha = None
    size = None
    if present:
        try:
            raw = common.read_file(abs_path)
            actual_sha = _sha256_hex(raw)
            size = len(raw)
        except OSError:
            present = False
    expected_sha = meta["sha256"] or ((src_entry or {}).get("sha256") or "").lower()
    matches = bool(present and expected_sha and actual_sha == expected_sha)

    urls = [u for u in ((src_entry or {}).get("urls") or []) if isinstance(u, str) and u.strip()]
    page_url = (src_entry or {}).get("page_url") or ""
    fetchable = bool(expected_sha and len(expected_sha) == 64 and abs_path and (urls or page_url))
    version = meta["version"] or (src_entry or {}).get("version", "")

    return {
        "id": device_id,
        "name": meta["name"],
        "kind": meta["kind"],
        "model": meta["model"],
        "version": version,
        "expected_filename": expected_fn,
        "path": _rel_path(abs_path) if abs_path else image,
        "expected_sha256": expected_sha or None,
        "sha256": actual_sha,
        "size": size,
        "present": present,
        "matches": matches,
        "fetchable": fetchable,
        "official_url": urls[0] if urls else None,
        "alt_urls": urls[1:] if len(urls) > 1 else [],
        "page_url": page_url or None,
        "title": (src_entry or {}).get("title") or meta["name"],
    }


def get_firmware_status() -> dict:
    """返回全部设备的本地就绪状态、官方源信息及总体统计。"""
    sources = _load_sources()
    items = []
    for device_id in _device_ids():
        try:
            mod = _load_device(device_id)
        except Exception:  # noqa: BLE001
            mod = None
        if mod is None:
            continue
        items.append(_build_device_status(device_id, mod, sources.get(device_id)))

    total = len(items)
    ready = sum(1 for it in items if it["matches"])
    missing = total - ready
    fetchable = sum(1 for it in items if it["fetchable"])
    return {
        "ok": True,
        "total": total,
        "ready": ready,
        "missing": missing,
        "fetchable": fetchable,
        "devices": items,
    }


def get_source_info(device_id: str) -> dict:
    """快速查询单台设备的 fetchable 与 official_url 元信息。"""
    sources = _load_sources()
    entry = sources.get(device_id)
    if not entry:
        return {"fetchable": False, "official_url": None}
    urls = [u for u in (entry.get("urls") or []) if isinstance(u, str) and u.strip()]
    sha = (entry.get("sha256") or "").lower()
    page_url = entry.get("page_url") or ""
    fetchable = bool(len(sha) == 64 and (urls or page_url))
    return {
        "fetchable": fetchable,
        "official_url": urls[0] if urls else None,
    }


# --------------------------------------------------------------------------- #
# HTTP 下载与解压
# --------------------------------------------------------------------------- #
def _encode_url(url: str) -> str:
    sp = urllib.parse.urlsplit(url.strip())
    if sp.scheme.lower() not in ("http", "https") or not sp.netloc:
        raise ValueError("不支持的下载 URL: %r" % url)
    return urllib.parse.urlunsplit((
        sp.scheme.lower(),
        sp.netloc,
        urllib.parse.quote(sp.path, safe="/%"),
        sp.query,
        "",
    ))


def _looks_like_html(head: bytes) -> bool:
    stripped = head.lstrip().lower()
    return stripped.startswith((b"<!doctype", b"<html", b"<head", b"<body", b"<?xml"))


def _download_to_temp(url: str, tmp_dir: str, timeout: float = 30.0) -> tuple[str, str]:
    encoded = _encode_url(url)
    req = urllib.request.Request(encoded, headers=HTTP_HEADERS)
    sp = urllib.parse.urlsplit(encoded)
    fname = os.path.basename(urllib.parse.unquote(sp.path)) or "download.bin"
    fname = re.sub(r"[^A-Za-z0-9._-]+", "_", fname) or "download.bin"
    fd, dst_path = tempfile.mkstemp(prefix="dl-", suffix="-" + fname[-40:], dir=tmp_dir)
    total = 0
    first_chunk = b""
    try:
        with os.fdopen(fd, "wb") as out_fh:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                final_url = resp.geturl() or encoded
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    if not first_chunk:
                        first_chunk = chunk[:128]
                        if _looks_like_html(first_chunk):
                            raise ValueError("远端返回 HTML 页面而非固件/压缩包")
                    total += len(chunk)
                    if total > MAX_ARCHIVE_BYTES:
                        raise ValueError("下载文件超过上限（%d MB）" % (MAX_ARCHIVE_BYTES // 1024 // 1024))
                    out_fh.write(chunk)
    except Exception:
        try:
            os.remove(dst_path)
        except OSError:
            pass
        raise
    if total == 0:
        try:
            os.remove(dst_path)
        except OSError:
            pass
        raise ValueError("下载内容为空")
    return dst_path, final_url


def _decode_zip_name(name: str, flag_bits: int) -> str:
    if not (flag_bits & 0x800):
        try:
            raw = name.encode("cp437")
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                return raw.decode("gb18030", "replace")
        except Exception:  # noqa: BLE001
            pass
    return name


def _safe_member_basename(name: str) -> str:
    parts = [p for p in re.split(r"[/\\]+", name) if p and p not in (".", "..")]
    return parts[-1] if parts else ""


def _is_zip_head(head: bytes, name: str = "") -> bool:
    return head.startswith((b"PK\x03\x04", b"PK\x05\x06")) or name.lower().endswith(".zip")


def _is_rar_head(head: bytes, name: str = "") -> bool:
    return head.startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")) or name.lower().endswith(".rar")


def _detect_rar_extractors() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    tar_exe = shutil.which("tar")
    if tar_exe:
        found.append(("tar", tar_exe))

    cand_7z = [
        shutil.which("7z"),
        shutil.which("7za"),
        r"C:\Program Files\7-Zip\7z.exe",
        r"C:\Program Files (x86)\7-Zip\7z.exe",
    ]
    for p in cand_7z:
        if p and os.path.isfile(p):
            found.append(("7z", p))
            break

    cand_rar = [
        shutil.which("unrar"),
        r"C:\Program Files\WinRAR\UnRAR.exe",
        r"C:\Program Files (x86)\WinRAR\UnRAR.exe",
        shutil.which("WinRAR"),
        r"C:\Program Files\WinRAR\WinRAR.exe",
        r"C:\Program Files (x86)\WinRAR\WinRAR.exe",
    ]
    for p in cand_rar:
        if p and os.path.isfile(p):
            found.append(("rar", p))
            break

    # --- 以下为 macOS 追加候选（仅补充在列表末尾；上面的 Windows 候选与顺序保持不变）---
    # macOS 默认没有 rar 解压器：unar（brew install unar）最稳，unrar 次之，
    # bsdtar（libarchive，系统自带）只能解部分 RAR。缺固件源里 73/243 是 .rar。
    cand_macos = [
        ("unar", shutil.which("unar")),
        ("rar", shutil.which("unrar")),
        ("unar", "/opt/homebrew/bin/unar"),
        ("rar", "/usr/local/bin/unrar"),
        ("tar", shutil.which("bsdtar")),
    ]
    known = {exe for _, exe in found}
    for kind, p in cand_macos:
        if p and p not in known and os.path.isfile(p):
            found.append((kind, p))
            known.add(p)

    # macOS 的 /usr/bin/tar 就是 bsdtar：对个别 RAR 可能 rc=0 但只解出部分成员，
    # 而 _extract_with_external 遇到第一个 rc==0 就 return，后面的 unar/unrar 永远轮不到。
    # 所以只在 darwin 上把「真正支持 RAR」的解压器提到 bsdtar 之前
    # （Windows / Linux 的候选集合与顺序保持完全不变）。
    #
    # 兜底确认（已有，不需要新增）：_extract_matching_payload 解压后调用
    # _scan_dir_for_sha256，逐文件比对期望 sha256；解不全时找不到目标文件会抛
    # 「压缩包内未找到 sha256=...」，不会把残缺固件写进 devices/*/firmware/
    # （再由 atomic_write_firmware 二次校验）。即「解出文件不全」= 明确失败，不会被误判成功。
    if sys.platform == "darwin":
        priority = {"unar": 0, "7z": 1, "rar": 2}
        head = sorted((x for x in found if x[0] in priority), key=lambda x: priority[x[0]])
        tail = [x for x in found if x[0] not in priority]
        found = head + tail
    return found


def _extract_with_external(arc_path: str, dest_dir: str, timeout: float = 60.0) -> str:
    extractors = _detect_rar_extractors()
    if not extractors:
        raise ValueError(
            "系统未找到可用的 RAR/压缩包解压器（tar/7z/WinRAR）"
            "；macOS 请执行: brew install unar"
        )

    errors: list[str] = []
    for kind, exe in extractors:
        for existing in os.listdir(dest_dir):
            ep = os.path.join(dest_dir, existing)
            if os.path.isdir(ep) and not os.path.islink(ep):
                shutil.rmtree(ep, ignore_errors=True)
            else:
                try:
                    os.unlink(ep)
                except OSError:
                    pass

        if kind == "tar":
            cmd = [exe, "-xf", arc_path, "-C", dest_dir]
        elif kind == "7z":
            cmd = [exe, "x", "-y", f"-o{dest_dir}", arc_path]
        elif kind == "unar":
            # macOS: unar -o <dir> <archive>（unrar 的 x -o+ 语法不适用）
            cmd = [exe, "-f", "-o", dest_dir, arc_path]
        else:
            cmd = [exe, "x", "-y", "-o+", arc_path, dest_dir + os.sep]

        try:
            cp = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            if cp.returncode == 0:
                return kind
            detail = (cp.stderr or cp.stdout or "").strip()[:180]
            errors.append(f"{kind} rc={cp.returncode}: {detail}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{kind}: {exc}")
    raise ValueError("解压失败（%s）" % "; ".join(errors))


def _read_zip_member_bounded(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    if info.file_size > MAX_ARCHIVE_BYTES:
        raise ValueError("压缩包成员过大: %s" % info.filename)
    with zf.open(info, "r") as src:
        chunks = []
        total = 0
        while True:
            blk = src.read(65536)
            if not blk:
                break
            total += len(blk)
            if total > MAX_ARCHIVE_BYTES:
                raise ValueError("解压后成员大小超过上限: %s" % info.filename)
            chunks.append(blk)
    return b"".join(chunks)


def _match_from_zip_obj(
    zf: zipfile.ZipFile,
    expected_sha256: str,
    expected_filename: str,
    tmp_dir: str,
    depth: int,
) -> tuple[bytes, str] | None:
    entries: list[tuple[int, zipfile.ZipInfo, str]] = []
    exp_lower = (expected_filename or "").lower()

    for info in zf.infolist():
        if info.is_dir():
            continue
        decoded = _decode_zip_name(info.filename, info.flag_bits)
        base = _safe_member_basename(decoded)
        if not base:
            continue
        ext = os.path.splitext(base)[1].lower()
        # 优先级：0=精确匹配任意成员 sha256 时优先检查预期文件名（快速命中），
        # 1=其他固件/常规文件，2=嵌套压缩包
        if ext in _ARCHIVE_EXTS:
            prio = 2
        elif exp_lower and base.lower() == exp_lower:
            prio = 0
        elif ext in _FIRMWARE_EXTS:
            prio = 1
        else:
            prio = 1
        entries.append((prio, info, decoded))

    entries.sort(key=lambda item: item[0])

    # 第一轮：按 sha256 精确匹配所有非嵌套压缩包成员
    nested_candidates: list[tuple[zipfile.ZipInfo, str, bytes]] = []
    for prio, info, decoded in entries:
        data = _read_zip_member_bounded(zf, info)
        if _sha256_hex(data) == expected_sha256:
            return data, decoded
        head = data[:16]
        if prio == 2 or _is_zip_head(head, decoded) or _is_rar_head(head, decoded):
            nested_candidates.append((info, decoded, data))

    # 第二轮：递归嵌套压缩包
    if depth < MAX_NESTED_DEPTH:
        for _info, decoded, data in nested_candidates:
            head = data[:16]
            if _is_zip_head(head, decoded):
                try:
                    with zipfile.ZipFile(io.BytesIO(data), "r") as sub_zf:
                        hit = _match_from_zip_obj(sub_zf, expected_sha256, expected_filename, tmp_dir, depth + 1)
                        if hit is not None:
                            return hit
                except (zipfile.BadZipFile, NotImplementedError, RuntimeError):
                    pass
            if _is_rar_head(head, decoded) or _is_zip_head(head, decoded):
                suffix = ".rar" if _is_rar_head(head, decoded) else ".zip"
                fd, nested_path = tempfile.mkstemp(prefix="nested-", suffix=suffix, dir=tmp_dir)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                hit = _extract_matching_payload(
                    nested_path,
                    decoded,
                    expected_sha256,
                    expected_filename,
                    tmp_dir,
                    depth=depth + 1,
                    raise_on_miss=False,
                )
                if hit is not None:
                    return hit
    return None


def _scan_dir_for_sha256(
    root_dir: str,
    expected_sha256: str,
    expected_filename: str,
    tmp_dir: str,
    depth: int,
) -> tuple[bytes, str] | None:
    real_root = os.path.realpath(root_dir)
    exp_lower = (expected_filename or "").lower()
    candidates: list[tuple[int, str, str]] = []

    for dirpath, _dirnames, filenames in os.walk(real_root):
        real_dir = os.path.realpath(dirpath)
        if os.path.commonpath([real_root, real_dir]) != real_root:
            continue
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            if os.path.islink(full):
                continue
            real_file = os.path.realpath(full)
            if os.path.commonpath([real_root, real_file]) != real_root:
                continue
            if not os.path.isfile(real_file):
                continue
            rel = os.path.relpath(real_file, real_root).replace(os.sep, "/")
            ext = os.path.splitext(fn)[1].lower()
            if ext in _ARCHIVE_EXTS:
                prio = 2
            elif exp_lower and fn.lower() == exp_lower:
                prio = 0
            elif ext in _FIRMWARE_EXTS:
                prio = 1
            else:
                prio = 1
            candidates.append((prio, real_file, rel))

    candidates.sort(key=lambda item: item[0])
    nested: list[tuple[str, str]] = []
    for prio, full_path, rel in candidates:
        try:
            size = os.path.getsize(full_path)
            if size > MAX_ARCHIVE_BYTES:
                continue
            with open(full_path, "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        if _sha256_hex(data) == expected_sha256:
            return data, rel
        head = data[:16]
        if prio == 2 or _is_zip_head(head, rel) or _is_rar_head(head, rel):
            nested.append((full_path, rel))

    if depth < MAX_NESTED_DEPTH:
        for full_path, rel in nested:
            hit = _extract_matching_payload(
                full_path,
                rel,
                expected_sha256,
                expected_filename,
                tmp_dir,
                depth=depth + 1,
                raise_on_miss=False,
            )
            if hit is not None:
                return hit
    return None


def _extract_matching_payload(
    file_path: str,
    orig_name: str,
    expected_sha256: str,
    expected_filename: str,
    tmp_dir: str,
    depth: int = 0,
    raise_on_miss: bool = True,
) -> tuple[bytes, str] | None:
    if depth > MAX_NESTED_DEPTH:
        if raise_on_miss:
            raise ValueError("压缩包嵌套层级超过限制")
        return None

    with open(file_path, "rb") as fh:
        head = fh.read(16)

    is_zip = _is_zip_head(head, orig_name)
    is_rar = _is_rar_head(head, orig_name)

    if not is_zip and not is_rar:
        with open(file_path, "rb") as fh:
            data = fh.read()
        if _sha256_hex(data) == expected_sha256:
            return data, os.path.basename(orig_name) or expected_filename
        if raise_on_miss:
            raise ValueError("直链固件 sha256 不匹配（got=%s, expected=%s）" % (
                _sha256_hex(data)[:12], expected_sha256[:12]))
        return None

    if is_zip:
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                hit = _match_from_zip_obj(zf, expected_sha256, expected_filename, tmp_dir, depth)
                if hit is not None:
                    return hit
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError):
            # 某些非标 zip 交由系统 bsdtar/7z 兜底尝试
            ext_dir = tempfile.mkdtemp(prefix="ext-", dir=tmp_dir)
            _extract_with_external(file_path, ext_dir)
            hit = _scan_dir_for_sha256(ext_dir, expected_sha256, expected_filename, tmp_dir, depth + 1)
            if hit is not None:
                return hit

    if is_rar:
        ext_dir = tempfile.mkdtemp(prefix="ext-", dir=tmp_dir)
        _extract_with_external(file_path, ext_dir)
        hit = _scan_dir_for_sha256(ext_dir, expected_sha256, expected_filename, tmp_dir, depth + 1)
        if hit is not None:
            return hit

    if raise_on_miss:
        raise ValueError("压缩包内未找到 sha256=%s 的原厂固件" % expected_sha256[:12])
    return None


# --------------------------------------------------------------------------- #
# 官网页面实时抓取兜底（crawl_fallback）
# --------------------------------------------------------------------------- #
def _strip_tags(raw: str) -> str:
    raw = re.sub(r"<br\s*/?>", "\n", raw, flags=re.I)
    raw = re.sub(r"</p>", "\n", raw, flags=re.I)
    raw = re.sub(r"<[^>]+>", "", raw)
    raw = html.unescape(raw)
    lines = [re.sub(r"[ \t\r]+", " ", ln).strip() for ln in raw.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _parse_listing_page(body: str, page_url: str) -> tuple[list[dict], str | None]:
    sp = urllib.parse.urlsplit(page_url)
    base_url = f"{sp.scheme}://{sp.netloc}"
    m_fw = re.search(r'<div class="Firmware\b.*?<div class=["\']Pages["\']', body, re.S)
    section = m_fw.group(0) if m_fw else body

    items: list[dict] = []
    for blk in re.split(r'<div\s+class=["\']item["\']\s*>', section)[1:]:
        m_tit = re.search(r'<div\s+class=["\']tit["\']\s*>(.*?)</div>', blk, re.S | re.I)
        if not m_tit:
            continue
        tit_html = m_tit.group(1)

        m_href = re.search(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*class=["\'][^"\']*download', tit_html, re.I)
        if not m_href:
            m_href = re.search(r'<a[^>]+class=["\'][^"\']*download[^"\']*["\'][^>]+href=["\']([^"\']+)["\']', tit_html, re.I)
        if not m_href:
            m_href = re.search(r'<a[^>]+href=["\']([^"\']+)["\']', tit_html, re.I)
        dl_href = html.unescape(m_href.group(1).strip()) if m_href else ""
        if not dl_href or dl_href.lower().startswith("javascript:"):
            continue
        dl_url = urllib.parse.urljoin(base_url, dl_href)

        m_span = re.search(r"<span>(.*?)</span>", tit_html, re.S | re.I)
        span_ver = _strip_tags(m_span.group(1)) if m_span else ""
        tit_no_a = re.sub(r"<a\b.*?</a>", "", tit_html, flags=re.S | re.I)
        full_title = _strip_tags(tit_no_a)

        version = span_ver
        if not version:
            mv = re.search(r"\b(V\d+(?:\.\d+)+[a-zA-Z0-9_-]*)", full_title, re.I)
            if mv:
                version = mv.group(1)
        items.append({
            "full_title": full_title,
            "version": version,
            "download_url": dl_url,
            "page_url": page_url,
        })

    m_next = re.search(r'<a\s+href=["\']([^"\']+)["\']\s+class=["\']a_next["\']', body, re.I)
    if not m_next:
        m_next = re.search(r'<a\s+class=["\']a_next["\']\s+href=["\']([^"\']+)["\']', body, re.I)
    next_url = None
    if m_next:
        nh = m_next.group(1).strip()
        if nh and not nh.lower().startswith("javascript:"):
            cand = urllib.parse.urljoin(base_url, nh)
            if cand != page_url:
                next_url = cand
    return items, next_url


def _fetch_listing_cached(page_url: str, timeout: float = 20.0) -> tuple[list[dict], str | None]:
    now = time.monotonic()
    with _crawl_lock:
        cached = _crawl_cache.get(page_url)
        if cached and (now - cached[0]) < _CRAWL_CACHE_TTL:
            return cached[1], cached[2]

    req = urllib.request.Request(_encode_url(page_url), headers=HTTP_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html_text = resp.read().decode("utf-8", "replace")
    items, next_url = _parse_listing_page(html_text, page_url)

    with _crawl_lock:
        _crawl_cache[page_url] = (time.monotonic(), items, next_url)
    return items, next_url


def _normalize_model_key(text: str) -> tuple[str, str]:
    """返回 (紧凑型号键, 硬件变体后缀)。"""
    t = text or ""
    variant = ""
    if re.search(r"无\s*version\s*a", t, re.I):
        variant = ""
    elif re.search(r"(?:for|有|\()\s*version\s*a", t, re.I) or re.search(r"\bVerA\b", t, re.I):
        variant = "_VERA"
    elif re.search(r"z02", t, re.I):
        variant = "_Z02"
    elif re.search(r"无\s*z01", t, re.I):
        variant = ""
    elif re.search(r"有\s*z01|z01\s*version|（Z01|\(Z01", t, re.I):
        variant = "_Z01"
    elif "王者荣耀" in t or "_WZ" in t.upper():
        variant = "_WZ"

    m = re.sub(r"^Godox\s+", "", t, flags=re.I).strip()
    m = re.sub(r"\s*(?:Firmware|固件).*$", "", m, flags=re.I).strip()
    m = re.sub(r"[（(].*?[）)]", "", m).strip()
    m = re.sub(r"\s+V\d+(?:\.\d+)*.*$", "", m, flags=re.I).strip()
    base = re.sub(r"[\s\-_/]+", "", m).upper()
    return base, variant


def _candidate_listing_pages(kind: str, page_url: str) -> list[str]:
    if kind == "trigger":
        defaults = [
            "https://www.godox.com/firmware-control-system/",
            "https://www.godox.com/firmware-trigger/",
            "https://www.godox.com.cn/firmware-G3/",
            "https://www.godox.com.cn/firmware-G2/",
            "https://www.godox.com.cn/firmware-G1/",
            "https://www.godox.com.cn/firmware/",
        ]
    else:
        defaults = [
            "https://www.godox.com/firmware-flash/",
            "https://www.godox.com.cn/firmware-G3/",
            "https://www.godox.com.cn/firmware-G2/",
            "https://www.godox.com.cn/firmware-G1/",
            "https://www.godox.com/firmware-control-system/",
            "https://www.godox.com.cn/firmware/",
        ]
    ordered = []
    for u in ([page_url] if page_url else []) + defaults:
        if u and u not in ordered:
            ordered.append(u)
    return ordered


def _crawl_fallback_urls(
    device_id: str,
    meta: dict,
    src_entry: dict | None,
    tried_urls: set[str],
    timeout: float = 20.0,
) -> list[str]:
    """当预置直链失效时，实时抓取神牛官网固件列表页解析匹配下载链接。"""
    target_keys: set[tuple[str, str]] = set()
    target_bases: set[str] = set()
    for label in (
        meta.get("model", ""),
        meta.get("name", ""),
        (src_entry or {}).get("title", ""),
    ):
        if label:
            b, v = _normalize_model_key(label)
            if b:
                target_keys.add((b, v))
                target_bases.add(b)

    if device_id == "ad200a":
        target_keys.add(("AD200PRO", "_VERA"))
        target_bases.add("AD200PRO")

    want_ver = re.sub(r"[^0-9.]", "", meta.get("version") or (src_entry or {}).get("version", ""))
    page_url = (src_entry or {}).get("page_url") or ""
    listing_roots = _candidate_listing_pages(meta.get("kind", "flash"), page_url)

    scored: list[tuple[int, str]] = []
    seen_urls = set(tried_urls)
    visited_pages: set[str] = set()

    for root in listing_roots:
        cur = root
        depth = 0
        while cur and cur not in visited_pages and depth < _CRAWL_MAX_PAGES:
            visited_pages.add(cur)
            depth += 1
            try:
                items, next_url = _fetch_listing_cached(cur, timeout=min(timeout, 20.0))
            except Exception:  # noqa: BLE001
                break
            for it in items:
                dl = it.get("download_url") or ""
                if not dl or dl in seen_urls:
                    continue
                b, v = _normalize_model_key(it.get("full_title", ""))
                if "_WZ" in dl.upper() and not v:
                    v = "_WZ"
                if (b, v) in target_keys:
                    score = 100
                elif b in target_bases:
                    score = 50
                else:
                    continue
                it_ver = re.sub(r"[^0-9.]", "", it.get("version", ""))
                if want_ver and it_ver and it_ver.rstrip("0").rstrip(".") == want_ver.rstrip("0").rstrip("."):
                    score += 30
                seen_urls.add(dl)
                scored.append((score, dl))
            if any(sc >= 130 for sc, _ in scored):
                break
            cur = next_url
        if any(sc >= 130 for sc, _ in scored):
            break

    scored.sort(key=lambda x: x[0], reverse=True)
    return [u for _, u in scored[:_CRAWL_MAX_CANDIDATES]]


# --------------------------------------------------------------------------- #
# 原子安装与拉取主流程
# --------------------------------------------------------------------------- #
def atomic_write_firmware(dst_path: str, data: bytes, expected_sha256: str) -> None:
    actual = _sha256_hex(data)
    if actual != expected_sha256:
        raise ValueError("拒绝写入未通过校验的固件（got=%s, expected=%s）" % (actual[:12], expected_sha256[:12]))
    dst_dir = os.path.dirname(dst_path)
    os.makedirs(dst_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=dst_dir, prefix=".firmware-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        try:
            os.replace(tmp_path, dst_path)
        except PermissionError:
            # 仅 Windows 的只读文件需要临时清除只读属性。POSIX 替换不需要
            # 修改旧文件权限，直接 chmod 还会跟随符号链接修改原件。
            if os.name != "nt":
                raise
            mode = os.lstat(dst_path).st_mode
            if not stat.S_ISREG(mode) or mode & stat.S_IWRITE:
                raise
            os.chmod(dst_path, mode | stat.S_IWRITE)
            try:
                os.replace(tmp_path, dst_path)
            except OSError:
                os.chmod(dst_path, mode)
                raise
    finally:
        try:
            os.remove(tmp_path)
        except FileNotFoundError:
            pass


def fetch_one(
    device_id: str,
    *,
    force: bool = False,
    crawl_fallback: bool = True,
    timeout: float = 30.0,
) -> dict:
    """单设备官方固件拉取：校验本地 -> 尝试官方直链 -> 实时页面抓取兜底 -> SHA-256 原子落盘。"""
    mod = _load_device(device_id)
    if mod is None:
        raise ValueError("未知设备: %s" % device_id)

    sources = _load_sources()
    src_entry = sources.get(device_id)
    meta = _device_meta(device_id, mod)
    expected_sha = meta["sha256"] or ((src_entry or {}).get("sha256") or "").lower()
    expected_fn = (src_entry or {}).get("expected_filename") or (
        os.path.basename(meta["image"]) if meta["image"] else ""
    )

    if not meta["image"]:
        return {"ok": False, "device": device_id, "status": "failed", "error": "设备模块未声明 image 路径"}
    if not expected_sha or len(expected_sha) != 64:
        return {"ok": False, "device": device_id, "status": "failed", "error": "设备缺少有效的预期 sha256"}

    try:
        dst_path = _safe_target_path(meta["image"], expected_fn)
    except ValueError as exc:
        return {"ok": False, "device": device_id, "status": "failed", "error": str(exc)}

    rel_dst = _rel_path(dst_path)

    with _get_device_lock(device_id):
        if not force and os.path.isfile(dst_path):
            try:
                existing = common.read_file(dst_path)
                if _sha256_hex(existing) == expected_sha:
                    return {
                        "ok": True,
                        "device": device_id,
                        "status": "already_ready",
                        "source": "local",
                        "path": rel_dst,
                        "sha256": expected_sha,
                        "size": len(existing),
                    }
            except OSError:
                pass

        urls = [u for u in ((src_entry or {}).get("urls") or []) if isinstance(u, str) and u.strip()]
        tried_urls: set[str] = set()
        errors: list[str] = []

        with tempfile.TemporaryDirectory(prefix=f"godox-fw-{device_id}-") as tmp_dir:
            # 1) 优先尝试 official_sources.json 预置直链
            for url in urls:
                tried_urls.add(url)
                try:
                    dl_path, final_url = _download_to_temp(url, tmp_dir, timeout=timeout)
                    orig_name = os.path.basename(urllib.parse.unquote(urllib.parse.urlsplit(final_url).path)) or url
                    payload, member = _extract_matching_payload(
                        dl_path, orig_name, expected_sha, expected_fn, tmp_dir, depth=0
                    )
                    atomic_write_firmware(dst_path, payload, expected_sha)
                    return {
                        "ok": True,
                        "device": device_id,
                        "status": "downloaded",
                        "source": "official_url",
                        "url": final_url,
                        "path": rel_dst,
                        "sha256": expected_sha,
                        "size": len(payload),
                        "archive_member": member,
                    }
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{url}: {exc}")

            # 2) 预置直链全部失效时，若开启 crawl_fallback 则实时抓取官网列表页兜底
            if crawl_fallback:
                try:
                    fb_urls = _crawl_fallback_urls(device_id, meta, src_entry, tried_urls, timeout=timeout)
                except Exception as exc:  # noqa: BLE001
                    fb_urls = []
                    errors.append(f"crawl_fallback: {exc}")

                for url in fb_urls:
                    tried_urls.add(url)
                    try:
                        dl_path, final_url = _download_to_temp(url, tmp_dir, timeout=timeout)
                        orig_name = os.path.basename(urllib.parse.unquote(urllib.parse.urlsplit(final_url).path)) or url
                        payload, member = _extract_matching_payload(
                            dl_path, orig_name, expected_sha, expected_fn, tmp_dir, depth=0
                        )
                        atomic_write_firmware(dst_path, payload, expected_sha)
                        return {
                            "ok": True,
                            "device": device_id,
                            "status": "downloaded",
                            "source": "crawl_fallback",
                            "url": final_url,
                            "path": rel_dst,
                            "sha256": expected_sha,
                            "size": len(payload),
                            "archive_member": member,
                        }
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"{url}: {exc}")

        err_msg = "; ".join(errors[-3:]) if errors else "未配置官方下载源且抓取未找到匹配固件"
        return {
            "ok": False,
            "device": device_id,
            "status": "failed",
            "error": err_msg,
        }


def fetch_devices(
    device_ids,
    *,
    force: bool = False,
    crawl_fallback: bool = True,
    max_workers: int = 6,
    timeout: float = 30.0,
) -> dict:
    """并发批量拉取多台设备的官方固件（支持 'missing' / 'all' / 设备 ID 列表）。"""
    all_ids = _device_ids()
    known_set = set(all_ids)

    if device_ids == "all":
        targets = list(all_ids)
    elif device_ids == "missing":
        status = get_firmware_status()
        targets = [row["id"] for row in status["devices"] if not row["matches"]]
    elif isinstance(device_ids, (list, tuple, set)):
        targets = []
        for d in device_ids:
            if not isinstance(d, str) or d not in known_set:
                raise ValueError("未知设备: %s" % d)
            if d not in targets:
                targets.append(d)
    else:
        raise ValueError("devices 参数必须是设备 ID 列表、'missing' 或 'all'")

    if not targets:
        return {
            "ok": True,
            "requested": 0,
            "ready": 0,
            "downloaded": 0,
            "already_ready": 0,
            "failed": 0,
            "results": {},
        }

    workers = max(1, min(int(max_workers or 6), len(targets)))
    raw_results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {
            pool.submit(
                fetch_one,
                did,
                force=force,
                crawl_fallback=crawl_fallback,
                timeout=timeout,
            ): did
            for did in targets
        }
        for fut in as_completed(futs):
            did = futs[fut]
            try:
                raw_results[did] = fut.result()
            except Exception as exc:  # noqa: BLE001
                raw_results[did] = {
                    "ok": False,
                    "device": did,
                    "status": "failed",
                    "error": str(exc),
                }

    ordered_results = {did: raw_results[did] for did in targets}
    downloaded = sum(1 for r in ordered_results.values() if r.get("ok") and r.get("status") == "downloaded")
    already_ready = sum(1 for r in ordered_results.values() if r.get("ok") and r.get("status") == "already_ready")
    ready = downloaded + already_ready
    failed = len(targets) - ready

    return {
        "ok": failed == 0,
        "requested": len(targets),
        "ready": ready,
        "downloaded": downloaded,
        "already_ready": already_ready,
        "failed": failed,
        "results": ordered_results,
    }
