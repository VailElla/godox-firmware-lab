# -*- coding: utf-8 -*-
"""Android Chaquopy 端完整神牛固件定制引擎（与桌面端 studio/server.py 100% 共用同一份 keypatch 源码）。"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import pkgutil
import sys
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
_KP_DIR = _HERE / "keypatch"
for _p in (str(_HERE), str(_KP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import openflash_update  # noqa: E402

openflash_update.activate_content()

import antireplay  # noqa: E402
import common  # noqa: E402
import container as g3_container  # noqa: E402
from flasher.auto_match import map_unified_options  # noqa: E402

_OFFICIAL_CACHE: dict[str, Any] | None = None
_MOD_CACHE: dict[str, Any] = {}


def _load_official_sources() -> dict[str, Any]:
    global _OFFICIAL_CACHE
    if _OFFICIAL_CACHE is None:
        p = _HERE / "official_sources.json"
        _OFFICIAL_CACHE = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    return _OFFICIAL_CACHE


def _load_device(device_id: str):
    if device_id in _MOD_CACHE:
        return _MOD_CACHE[device_id]
    mod = importlib.import_module(f"devices.{device_id}")
    _MOD_CACHE[device_id] = mod
    return mod


def _infer_protocol(info: dict[str, Any], ext: str) -> str:
    if ext == ".dfu":
        return "G2"
    if ext == ".fri":
        return "G1"
    return "G3"


def _serialize_option(opt: dict[str, Any]) -> dict[str, Any]:
    out = {
        "id": str(opt.get("id", "")),
        "type": str(opt.get("type", "bool")),
        "default": opt.get("default"),
        "label": str(opt.get("label", opt.get("id", ""))),
        "description": str(opt.get("description", "")),
        "risk": str(opt.get("risk", "")),
    }
    if "choices" in opt and opt["choices"]:
        choices = []
        for ch in opt["choices"]:
            if isinstance(ch, dict):
                choices.append({"value": str(ch.get("value", "")), "label": str(ch.get("label", ch.get("value", "")))})
            elif isinstance(ch, (list, tuple)) and len(ch) >= 2:
                choices.append({"value": str(ch[0]), "label": str(ch[1])})
            else:
                choices.append({"value": str(ch), "label": str(ch)})
        out["choices"] = choices
    if "min" in opt:
        out["min"] = int(opt["min"])
    if "max" in opt:
        out["max"] = int(opt["max"])
    return out


def list_devices_json() -> str:
    """返回全部 125 款设备的完整元数据与全部增强选项 schema（与桌面版 /api/devices 一致）。"""
    official = _load_official_sources()
    dev_pkg = importlib.import_module("devices")
    ids = sorted(m.name for m in pkgutil.iter_modules(dev_pkg.__path__) if not m.name.startswith("_"))

    rows: list[dict[str, Any]] = []
    for did in ids:
        try:
            mod = _load_device(did)
            info = dict(getattr(mod, "DEVICE", {}) or {})
        except Exception:
            continue
        img = str(info.get("image", ""))
        if not img:
            continue
        ext = os.path.splitext(img)[1].lower() or ".bin"
        src = official.get(did) or {}
        raw_opts = list(info.get("options") or [])
        opts = [_serialize_option(o) for o in raw_opts if isinstance(o, dict) and o.get("id")]
        rows.append({
            "id": did,
            "name": str(info.get("name", info.get("model", did))),
            "model": str(info.get("model", info.get("name", did))),
            "role": str(info.get("role", "flash")),
            "protocol": _infer_protocol(info, ext),
            "ext": ext,
            "version": str(src.get("version") or info.get("firmware_version") or ""),
            "stock_sha256": str(info.get("sha256") or src.get("sha256") or ""),
            "expected_filename": str(src.get("expected_filename") or os.path.basename(img) or f"{did}{ext}"),
            "urls": list(src.get("urls") or []),
            "container_builtin": bool(info.get("container_builtin", False)),
            "options": opts,
        })
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


def map_unified_power_json(device_id: str, min_power: str, max_power: str) -> str:
    """将统一功率范围 (min_power / max_power) 映射为指定机型的实际 options 字段（与桌面版 100% 一致）。"""
    mod = _load_device(device_id)
    info = dict(getattr(mod, "DEVICE", {}) or {})
    raw_opts = list(info.get("options") or [])
    row = {"id": device_id, "options": raw_opts}
    mapped = map_unified_options(
        row,
        {"min_power": str(min_power or "1024"), "max_power": str(max_power or "1.1")},
    )
    return json.dumps(mapped, ensure_ascii=False, separators=(",", ":"))


def validate_key_json(text: str) -> str:
    try:
        key = common.parse_key(text)
        common.validate_key(key)
        return json.dumps({
            "ok": True,
            "hex": f"0x{key:04X}",
            "raw": f"{key:04X}",
            "decimal": key,
            "sync1": f"0x{(key >> 8) & 0xFF:02X}",
            "sync0": f"0x{key & 0xFF:02X}",
        }, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)


def random_key_json() -> str:
    k = common.random_key()
    ar = antireplay.generate_ar_secret()
    return json.dumps({
        "ok": True,
        "raw": f"{k:04X}",
        "hex": f"0x{k:04X}",
        "ar_secret": ar,
    }, ensure_ascii=False)


def derive_key_json(passphrase: str) -> str:
    try:
        k = common.derive_key(passphrase)
        return json.dumps({"ok": True, "raw": f"{k:04X}", "hex": f"0x{k:04X}"}, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)


def generate_firmware(
    device_id: str,
    stock_bytes: bytes,
    key16: int,
    ar_secret: str = "",
    options_json: str = "{}",
    make_container: bool = False,
) -> dict[str, Any]:
    """使用真实 keypatch 引擎按任意自定义选项组合生成固件，100% 逐字节对齐桌面版。"""
    src = bytes(stock_bytes)
    mod = _load_device(device_id)
    info = dict(getattr(mod, "DEVICE", {}) or {})

    expected_sha = str(info.get("sha256") or "").strip().lower()
    actual_sha = hashlib.sha256(src).hexdigest().lower()
    if expected_sha and actual_sha != expected_sha:
        return {
            "ok": False,
            "error": f"{device_id} 原厂固件 SHA-256 不匹配（期望 {expected_sha[:12]}，实际 {actual_sha[:12]}）",
        }

    try:
        dev_opts = json.loads(options_json) if options_json else {}
        if not isinstance(dev_opts, dict):
            return {"ok": False, "error": "options 必须是 JSON 对象"}
        norm = common.normalize_options(info, dev_opts)
        ar_norm = antireplay.normalize_ar_secret(ar_secret)
        key = common.validate_key(int(key16))
        with antireplay.ar_secret_context(ar_norm):
            patched, patch_log = common.call_with_options(mod.apply, src, key, options=norm or None)
        common.validate_patch_output(info, src, patched)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    fp = antireplay.classify_ar_secret(ar_norm)["fingerprint"]
    fname, cname = common.format_output_names(info, key, norm, fp)
    out_bytes = bytes(patched)
    out_fname = fname
    warning = ""
    if make_container:
        if cname is None:
            warning = "仅 G3 裸 .bin 固件需要备用容器，已保留原格式"
        else:
            out_bytes = g3_container.build(out_bytes, cname)
            out_fname = cname

    return {
        "ok": True,
        "device_id": device_id,
        "model": str(info.get("model", info.get("name", device_id))),
        "filename": out_fname,
        "bytes": out_bytes,
        "sha256": hashlib.sha256(out_bytes).hexdigest(),
        "size": len(out_bytes),
        "warning": warning,
        "log_lines": list(patch_log) if isinstance(patch_log, (list, tuple)) else [],
    }


# --------------------------------------------------------------------------- #
# OpenFlash Update Center（Android 启动公告 / 内容包 / APK 自更新）
# --------------------------------------------------------------------------- #
def _update_module():
    import openflash_update
    return openflash_update


def update_bootstrap_json(data_dir: str = "") -> str:
    """Kotlin Application 启动时调用：设定数据目录并启用已安装内容包。"""
    try:
        u = _update_module()
        if data_dir:
            u.set_data_dir(data_dir)
        u.activate_content()
        return json.dumps({"ok": True, "content_version": u.active_content_version(), "core_version": u.CORE_VERSION_ANDROID}, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)


def update_check_json(data_dir: str, core_version: str, channel: str = "stable") -> str:
    """检查更新：自动下载/验签/安装内容包；返回公告、内容包结果与 APK 更新信息。"""
    try:
        u = _update_module()
        if data_dir:
            u.set_data_dir(data_dir)
        res = u.check_updates("android", core_version or u.CORE_VERSION_ANDROID, channel=channel)
        out: dict[str, Any] = {
            "ok": bool(res.get("ok")),
            "core_version": core_version or u.CORE_VERSION_ANDROID,
            "current_content": res.get("current_content", ""),
            "announcements": res.get("announcements", []),
        }
        if not res.get("ok"):
            out["error"] = res.get("error", "检查更新失败")
            return json.dumps(out, ensure_ascii=False)
        out["content_update"] = res.get("content_update")
        out["core_update"] = res.get("core_update")
        if res.get("content_update"):
            try:
                out["content_install"] = u.install_content_pack(res["manifest"], "android", core_version or u.CORE_VERSION_ANDROID)
            except Exception as exc:
                out["content_install_error"] = str(exc)
        return json.dumps(out, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)


def update_download_core_json(data_dir: str, core_version: str, channel: str = "stable") -> str:
    """下载 Android APK 更新包（校验 SHA-256 + Core 清单签名），返回本地路径。"""
    try:
        u = _update_module()
        if data_dir:
            u.set_data_dir(data_dir)
        out = u.download_core_update("android", core_version or u.CORE_VERSION_ANDROID, channel=channel)
        out["ok"] = True
        return json.dumps(out, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
