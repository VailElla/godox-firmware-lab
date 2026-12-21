#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""studio/server.py — Godox 密钥工坊（Godox Key Studio）本地服务。

浏览器里勾选设备、自定义 16 位私有密钥，一键生成并导出可刷入的固件。
纯标准库实现（生成/验证会复用 keypatch 与设备模块，验证步骤依赖 unicorn 时自动降级）。

启动：
    python studio/server.py --port 18780 --open

API 契约见同目录 API.md。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
import webbrowser
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

MAX_BODY = 32 * 1024 * 1024      # 32 MB 请求体上限
MAX_UPLOAD = 16 * 1024 * 1024    # 16 MB 固件上传上限

HERE = os.path.dirname(os.path.abspath(__file__))
_FROZEN = bool(getattr(sys, "frozen", False))
_BUNDLE_ROOT = getattr(sys, "_MEIPASS", None) or os.path.dirname(HERE)
REPO = os.environ.get("GODOX_DATA_DIR") or (os.path.dirname(sys.executable) if _FROZEN else os.path.dirname(HERE))
os.environ.setdefault("GODOX_DATA_DIR", REPO)
KEYPATCH_DIR = os.path.join(_BUNDLE_ROOT, "keypatch")
STATIC_DIR = os.path.join(_BUNDLE_ROOT, "studio", "static") if _FROZEN else os.path.join(HERE, "static")
DEFAULT_BUILDS_DIR = os.path.join(REPO, "builds") if _FROZEN else os.path.join(HERE, "builds")

if _BUNDLE_ROOT not in sys.path:
    sys.path.insert(0, _BUNDLE_ROOT)
if REPO not in sys.path:
    sys.path.insert(0, REPO)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, KEYPATCH_DIR)

# 固件内容包：在导入 keypatch 之前启用已安装的内容包（优先于内置版本）
try:
    import openflash_update as ofs_updater  # noqa: E402
    ofs_updater.activate_content(REPO)
except Exception:  # noqa: BLE001
    ofs_updater = None

import antireplay  # noqa: E402  (keypatch/antireplay.py)
import common  # noqa: E402  (keypatch/common.py)
import devices as dev_registry  # noqa: E402  (keypatch/devices/__init__.py)
import fw_fetcher  # noqa: E402  (studio/fw_fetcher.py)

# 核心版本以 EXE/APK 本体为准：内容包里的 keypatch/common.py 不得把核心版本“降级”成内容包版本
VERSION = getattr(ofs_updater, "CORE_VERSION_WINDOWS", "") if ofs_updater is not None else ""
if not VERSION:
    VERSION = common.TOOL_VERSION
try:
    common.TOOL_VERSION = VERSION
except Exception:  # noqa: BLE001
    pass

try:  # container.py 由 keypatch 提供；缺失时容器功能自动隐藏
    import container as g3_container  # noqa: E402
except Exception:  # noqa: BLE001
    g3_container = None


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
class ApiError(Exception):
    """带 HTTP 状态码的 API 错误。"""

    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.status = status
        self.extra = extra


def _resolve(path: str) -> str:
    if not path:
        return ""
    return path if os.path.isabs(path) else os.path.normpath(os.path.join(REPO, path))


def _rel(path: str) -> str:
    try:
        return os.path.relpath(path, REPO).replace(os.sep, "/")
    except ValueError:
        return path


def _sha256(data: bytes) -> str:
    return common.sha256_hex(data)


def _key_obj(key: int) -> dict:
    return {
        "hex": "0x%04X" % key,
        "decimal": key,
        "sync1": "0x%02X" % (key >> 8),
        "sync0": "0x%02X" % (key & 0xFF),
    }


def _suggest_key(bad: int | None) -> int:
    if isinstance(bad, int) and 0 <= bad <= 0xFFFF:
        for delta in range(1, 8192):
            cand = (bad + delta) & 0xFFFF
            try:
                return common.validate_key(cand)
            except common.PatchError:
                continue
    return common.random_key()


# --------------------------------------------------------------------------- #
# 设备注册表
# --------------------------------------------------------------------------- #
# 兜底元数据：仅在 keypatch/devices/<id>.py 的 DEVICE 缺少 kind/model/firmware_version 时使用。
# 正常情况下设备元数据优先来自设备模块（devices.list_devices()），这里只是老模块的补齐表。
_FALLBACK_META = {
    "ad100": {"kind": "flash", "model": "AD100 Pro", "firmware_version": "V9.1.2"},
    "ad200": {"kind": "flash", "model": "AD200 Pro", "firmware_version": "V9.1.2"},
    "x3c": {"kind": "trigger", "model": "X3-C", "firmware_version": "V9.1.2"},
    "x3pros": {"kind": "trigger", "model": "X3 Pro S", "firmware_version": "V9.1.2"},
    "x2ts": {"kind": "trigger", "model": "X2T-S", "firmware_version": "V9.1.2"},
}


def _device_ids() -> list[str]:
    ids = getattr(dev_registry, "DEVICE_IDS", None)
    if ids is None:
        ids = [d for d in dir(dev_registry) if not d.startswith("_")]  # 兜底
    return list(ids)


def _load_device(device_id: str):
    load = getattr(dev_registry, "get", None)
    if load is not None:
        return load(device_id)
    return dev_registry.load(device_id)


_SHA256_CACHE: dict[str, tuple[tuple[int, ...], str]] = {}
_SHA256_CACHE_LOCK = threading.Lock()


def _cached_file_sha256(abs_path: str) -> tuple[bool, int | None, str | None]:
    """按文件身份与修改时间缓存，避免每次 /api/devices 重复读取和哈希固件。"""
    if not abs_path:
        return False, None, None
    try:
        st = os.stat(abs_path)
    except OSError:
        return False, None, None
    if not stat.S_ISREG(st.st_mode):
        return False, None, None
    signature = fw_fetcher.file_cache_signature(st)
    size = st.st_size
    with _SHA256_CACHE_LOCK:
        hit = _SHA256_CACHE.get(abs_path)
        if hit and hit[0] == signature:
            return True, size, hit[1]
    try:
        raw = common.read_file(abs_path)
        digest = _sha256(raw)
    except OSError:
        return False, None, None
    with _SHA256_CACHE_LOCK:
        _SHA256_CACHE[abs_path] = (signature, digest)
    return True, size, digest


# Studio may run with an older content pack. Keep display names aligned with
# families/ttl_labels.py without importing or replacing the active patch engine.
_TTL_TX = "TTL 发射"
_TTL_RX = "TTL 接收"
_TTL_MIXED = (
    "混用未修改固件的灯时，用普通无线模式（KEY OFF，关闭抗重放），选「标准原版协议」。"
    "所有接收灯都支持线性指令时，可选「精准线性协议」。"
)
_TTL_RECEIVE = "「自动」接收标准和线性指令。「仅标准」只接收标准指令。此设置不改变发射协议。"
_TTL_BUILD_LABEL = "精准线性协议与测光修正"
_TTL_BUILD = "生成固件时决定是否启用精准线性协议。关闭后使用标准原版协议。此机型没有机内切换入口。"


def _ttl_menu_help(device_id: str, opt_ids: set[str]) -> tuple[str, str]:
    """Return only the on-device controls this build can expose."""
    if device_id.startswith("v100"):
        return "在设置中选择，无需开启 Gr 选组。" + _TTL_MIXED, _TTL_RECEIVE
    if device_id.startswith("it30pro") and "tx_gr_scroll" in opt_ids:
        rx = "开启「主控 Gr 滑动选组」后可设置。" + _TTL_RECEIVE
        tx = "生成时同时开启「TTL 发射」和「主控 Gr 滑动选组」后，可在设置中切换。"
        return (tx + _TTL_MIXED if "native_ttl" in opt_ids else ""), rx
    if device_id.startswith("x3") and opt_ids & {"canon_ttl", "native_ttl"}:
        requirement = "和触摸屏入口" if device_id.startswith("x3pro") else ""
        return f"生成时开启「TTL 发射」{requirement}后，可在设置中切换发射协议，关机后保留选择。" + _TTL_MIXED, ""
    return "", ""


def _studio_ttl_info(device_id: str, info: dict) -> dict:
    """Adapt display copy only. Never mutate DEVICE or change build options."""
    opts = info.get("options") or []
    opt_ids = {o.get("id") for o in opts if isinstance(o, dict)}
    tx, rx = _ttl_menu_help(device_id, opt_ids)
    if not (tx or rx or "native_ttl" in opt_ids):
        return info

    def display_text(value):
        if not isinstance(value, str):
            return value
        gr_controls = "、TTL 发射和 TTL 接收" if tx else "和 TTL 接收"
        return (value.replace("TTL协议 / TTL Protocol", "TTL 发射 / TTL TX")
                     .replace("TTL协议 / TTL Proto", "TTL 发射 / TTL TX")
                     .replace("和独立 TTL 收发选择", gr_controls))

    updated = dict(info)
    if "notes" in info:
        updated["notes"] = display_text(info["notes"])
    if isinstance(info.get("usage"), dict):
        updated["usage"] = {k: display_text(v) for k, v in info["usage"].items()}
    updated["options"] = []
    for opt in opts:
        if isinstance(opt, dict) and opt.get("id") in ("canon_ttl", "native_ttl"):
            opt = dict(opt, label=_TTL_TX if tx else _TTL_BUILD_LABEL)
            for field in ("description", "desc"):
                if field in opt:
                    opt[field] = tx or _TTL_BUILD
        elif isinstance(opt, dict) and opt.get("id") == "tx_gr_scroll" and rx:
            opt = {k: display_text(v) if k in ("desc", "description") else v for k, v in opt.items()}
        updated["options"].append(opt)
    return updated


def _build_feature_summary(device_id: str, kind: str, info: dict) -> dict:
    """从 DEVICE 元数据提炼结构化的「新增功能 / 作用 / 原始功能影响」供界面与文档统一展示。"""
    notes = str(info.get("notes") or "")
    usage = info.get("usage") if isinstance(info.get("usage"), dict) else {}
    opts = info.get("options") if isinstance(info.get("options"), list) else []
    opt_ids = {str(o.get("id") or "") for o in opts if isinstance(o, dict)}
    text = notes + " " + " ".join(str(v) for v in usage.values())
    low = text.lower()

    features: list[dict[str, str]] = [
        {
            "name": "独立 KEY 私有同步字 (KEY^ID)",
            "effect": "防漫展/活动现场陌生引闪器误触，并保留原版 CH+ID(00-99) 双维度隔离，随时一键切回原版公式。",
        }
    ]

    if "anti_replay" in opt_ids or "抗重放" in text or "speck" in low:
        if "物理层" in text and "speck" not in low:
            features.append({
                "name": "物理层抗重放 (白化+8B前导+频偏)",
                "effect": "开启 CC2500 硬件白化、8 字节前导(>403.2us 击穿 ESP32-S3 发射缓冲)与密钥频偏，抵御常规扫描与录制重放。",
            })
        else:
            features.append({
                "name": "三层纵深抗重放 (AR 独立开关)",
                "effect": "12B SPECK-64/128 滚动码 + 32-bit MAC + CC2500 硬件白化 + 密钥频偏(>403.2us 物理阻断 ESP32-S3 重放)，支持 W=4096 滑动窗与 KeeLoq 重同步。",
            })

    if "unlock_1024" in opt_ids or "min_power_level" in opt_ids or "1/8192" in text or "1/1024" in text or "1/512" in text:
        features.append({
            "name": "超低功率解锁 (至 1/8192)",
            "effect": (
                "解锁 1/1024 及自定义 1/2048..1/8192 超微弱功率档位，避免高感/大光圈过曝；"
                "原版下限随机型不同（X3 系 / X3 Pro 为 1/512，X2T / XProII 为 1/256，"
                "部分灯体为 1/1024），补丁只允许在各自原版下限之下继续下探，不改动原版档语义。"
            ),
        })

    if "overdrive_11" in opt_ids or "overdrive_level" in opt_ids or "1.3/1" in text or "1.1/1" in text:
        features.append({
            "name": "1.1/1..1.3/1 安全超频满放 (途径 A)",
            "effect": "不改动高压电容目标电压（零过压风险），仅安全延长 IGBT 放动脉宽，在 1/1 之上多出 1.1/1..1.3/1 强力输出且绝不跳过 1/1。",
        })

    if "预设" in text or "preset" in low:
        features.append({
            "name": "多槽位预设保存/读取 (Flash 掉电持久)",
            "effect": "支持保存并一键恢复多组完整布光预设（分组模式、功率、缩放与频道），切换预设时自动保护 KEY 与抗重放状态。",
        })

    if "16 组" in text or "16组" in text or "0..9" in text or "0-9" in text:
        features.append({
            "name": "16 分组全互通 (A-F / 0-9)",
            "effect": "遵循 AD200ProII 线协议 (0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50)，多灯多组布光无缝互联。",
        })

    if "关闭光控" in text or "隐藏光控" in text or "no-opt" in low or "op=" in low or "光控开关" in text:
        features.append({
            "name": "独立光控屏蔽开关 (NO-OPT)",
            "effect": "热靴机顶闪模式切换时可一键跳过/隐藏 S1/S2 光敏与光学主从，防止现场他人闪光误触发。",
        })

    if "tx" in low and "rx" in low and ("master" in low or "slave" in low or "术语" in text):
        features.append({
            "name": "无线术语现代化 (TX / RX)",
            "effect": "将旧版 MASTER / SLAVE 显示统一更新为更直观的 TX / RX，与新一代 Godox 界面一致。",
        })

    if "led_flash_mode" in opt_ids:
        features.append({
            "name": "闪光灯内置造型灯增强",
            "effect": "默认开启，支持按设备能力进行造型灯闪光联动。独立常亮灯管理不会关闭此功能。",
        })
    if "led_mgr" in opt_ids:
        features.append({
            "name": "独立常亮灯管理",
            "effect": "默认关闭。开启后随设备能力提供独立灯具管理、调色或编程功能。",
        })

    if "usb_trigger" in opt_ids:
        features.append({
            "name": "Type-C 手机悬浮引闪支持 (USB HID 亚毫秒触发)",
            "effect": "支持 Android 悬浮窗 App 通过 Type-C OTG 线亚毫秒级引闪、调功率与开关造型灯；非自定义魔术头包 100% 透传，完全保留官方 G3 固件升级。",
        })

    if "devinfo_batt" in opt_ids:
        features.append({
            "name": "设备信息页电池电量行 (Battery: NN%)",
            "effect": "在原生「设置 -> 设备信息」页 Model / Firmware 两行下方新增一行实时电量，复用原版 permille 链路换算百分比，整数去抖（仅百分比变化才重绘）；不新增采样、不改电压门限、不改电池图标，原版电量显示（图标 + 分档）100% 完好保留。",
        })

    tx, rx = _ttl_menu_help(device_id, opt_ids)
    if tx:
        features.append({"name": _TTL_TX, "effect": tx})
    elif "native_ttl" in opt_ids:
        features.append({"name": _TTL_BUILD_LABEL, "effect": _TTL_BUILD})
    if rx:
        features.append({"name": _TTL_RX, "effect": rx})
    elif kind == "flash" and not tx and "native_ttl" not in opt_ids and ("0xe0..0xe5" in low or "native ttl" in low):
        features.append({
            "name": "TTL 指令兼容",
            "effect": "可接收标准原版协议的 B9 和精准线性协议的 E5 指令。",
        })

    if "tx_gr_scroll" in opt_ids:
        gr_opt = next((o for o in opts if isinstance(o, dict) and o.get("id") == "tx_gr_scroll"), {})
        features.append({
            "name": str(gr_opt.get("label") or "主控 Gr 滑动选组（实验）").strip(),
            "effect": str(gr_opt.get("desc") or gr_opt.get("description") or "在 TX → Gr 列表中滑动选组、调用外灯预设并进入单组调节；默认关闭。").strip(),
        })

    if "group_controls" in opt_ids:
        gc_opt = next((o for o in opts if isinstance(o, dict) and o.get("id") == "group_controls"), {})
        features.append({
            "name": str(gc_opt.get("label") or "单组同屏调节（实验）").strip(),
            "effect": str(gc_opt.get("desc") or gc_opt.get("description") or "单组页直接调节焦距、造型灯亮度与色温；默认关闭。").strip(),
        })

    if "ui_redesign" in opt_ids or "touch_ui" in opt_ids:
        features.append({
            "name": "界面与字库优化 (V9.1.2)",
            "effect": "新增独立 KEY/AR 状态徽标与防溢屏动态字号（1/1024..1/8192、1.1/1..1.3/1 完整显示零豆腐块），固件版本统一升级为 V9.1.2。",
        })

    side_effect = str(usage.get("side_effect") or "").strip()
    if not side_effect:
        side_effect = "无（采用独立新增菜单槽位，原版全部功能 100% 保留）"

    zero_impact = (
        side_effect.startswith("无")
        or ("100% 保留" in side_effect and "禁用" not in side_effect and "限制" not in side_effect and "无法" not in side_effect)
        or ("零占用" in side_effect and "禁用" not in side_effect and "限制" not in side_effect)
    )
    return {
        "added_features": features,
        "original_impact": side_effect,
        "zero_impact": zero_impact,
        "toggle": str(usage.get("toggle") or ""),
        "persistence": str(usage.get("persistence") or ""),
    }


def _device_rows() -> list[dict]:
    sources = fw_fetcher.get_sources()
    rows = []
    for device_id in _device_ids():
        try:
            mod = _load_device(device_id)
        except Exception:  # noqa: BLE001
            mod = None
        if mod is None:
            continue
        info = _studio_ttl_info(device_id, getattr(mod, "DEVICE", {}) or {})
        fb = _FALLBACK_META.get(device_id, {})
        image = info.get("image", "")
        abs_path = _resolve(image)
        present, size, actual = _cached_file_sha256(abs_path)
        expected = info.get("sha256")
        matches = bool(present and expected and actual == expected)
        src_entry = sources.get(device_id) or {}
        src_urls = [u for u in (src_entry.get("urls") or []) if isinstance(u, str) and u.strip()]
        src_page = src_entry.get("page_url") or ""
        fetchable = bool(expected and len(str(expected)) == 64 and abs_path and (src_urls or src_page))
        official_url = src_urls[0] if src_urls else None
        base = info.get("base")
        container_builtin = bool(info.get("container_builtin"))
        kind = info.get("kind") or fb.get("kind", "flash")
        row = {
            "id": device_id,
            "name": info.get("name", device_id),
            "kind": kind,
            "model": info.get("model") or fb.get("model", info.get("name", device_id)),
            "firmware_version": info.get("firmware_version") or fb.get("firmware_version", ""),
            "contributor": str(info.get("contributor") or "").strip(),
            "notes": info.get("notes", ""),
            "base": ("0x%08X" % base) if isinstance(base, int) else str(base or ""),
            "out_name": info.get("out_name", "%s_key{key:04X}.bin" % device_id),
            "out_size": info.get("out_size"),
            "original_sha256": expected,
            "firmware": {
                "present": present,
                "path": _rel(abs_path),
                "size": size,
                "sha256": actual,
                "matches": matches,
                "fetchable": fetchable,
                "official_url": official_url,
            },
            # 原版文件即 G3 V2.0 容器（如 X2T-C）：输出已内嵌容器，不再二次打包
            "container_builtin": container_builtin,
            "features": {
                "verify": hasattr(mod, "verify"),
                "container": (g3_container is not None) and (not container_builtin),
            },
            "feature_summary": _build_feature_summary(device_id, kind, info),
        }
        if "options" in info:
            row["options"] = info["options"]
        if "usage" in info:
            row["usage"] = info["usage"]
        if "danger_warning" in info:
            row["danger_warning"] = info["danger_warning"]
        rows.append(row)
    return rows


def _key_rules() -> dict:
    public = sorted(common.public_sync_values())
    return {
        "width": 4,
        "forbidden": ["0x%04X" % v for v in sorted(common.EXTRA_FORBIDDEN)],
        "public_sync_values": ["0x%04X" % v for v in public],
        "note": "密钥必须是 16 位值（0x0001-0xFFFE），且不能等于原版 ID 能产生的 100 个同步字或保留值。",
    }


# --------------------------------------------------------------------------- #
# 密钥解析
# --------------------------------------------------------------------------- #
def _parse_key(text, strict: bool = False) -> int:
    raw = (text or "").strip() if isinstance(text, str) else text
    if raw is None or raw == "":
        raise ApiError("密钥不能为空")
    if isinstance(raw, int):
        try:
            return common.validate_key(raw)
        except common.PatchError as exc:
            raise ApiError(str(exc), suggest="0x%04X" % _suggest_key(raw))
    text = str(raw).strip()
    try:
        if text.lower().startswith("0x"):
            value = int(text, 16)
        elif len(text) <= 4 and all(c in "0123456789abcdefABCDEF" for c in text):
            value = int(text, 16)
        elif text.isdigit():
            value = int(text, 10)
        else:
            if strict:
                raise ApiError("密钥必须是 1-4 位十六进制或十进制数字")
            return common.derive_key(text)
    except ValueError:
        raise ApiError("无法解析密钥 %r" % text)
    try:
        return common.validate_key(value)
    except common.PatchError as exc:
        raise ApiError(str(exc), suggest="0x%04X" % _suggest_key(value))


# --------------------------------------------------------------------------- #
# 本地固件密钥预设（本机持久化，支持多套自己/朋友密钥 + AR 加密密钥一键切换）
# --------------------------------------------------------------------------- #
_KEY_PRESETS_LOCK = threading.Lock()
MAX_KEY_PRESETS = 32


def _key_presets_path(builds_dir: str) -> str:
    base_dir = os.path.dirname(os.path.abspath(builds_dir))
    return os.path.join(base_dir, "key_presets.json")


def _normalize_preset_entry(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()[:40]
    key_raw = str(raw.get("key") or "").strip().upper()
    if key_raw.startswith("0X"):
        key_raw = key_raw[2:]
    if not name or not key_raw or len(key_raw) > 4:
        return None
    try:
        key_int = _parse_key(key_raw, strict=True)
    except ApiError:
        return None
    ar_secret = antireplay.normalize_ar_secret(raw.get("ar_secret"))
    pid = str(raw.get("id") or "").strip()[:48]
    if not pid:
        pid = "kp_%x" % int(time.time() * 1000)
    updated_at = str(raw.get("updated_at") or datetime.now().isoformat(timespec="seconds"))
    return {
        "id": pid,
        "name": name,
        "key": "%04X" % key_int,
        "hex": "0x%04X" % key_int,
        "ar_secret": ar_secret,
        "ar_security": antireplay.classify_ar_secret(ar_secret),
        "updated_at": updated_at,
    }


def _load_key_presets_unlocked(builds_dir: str) -> list[dict]:
    path = _key_presets_path(builds_dir)
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return []
    items = raw.get("presets", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    out: list[dict] = []
    seen_ids: set[str] = set()
    for entry in items:
        norm = _normalize_preset_entry(entry)
        if norm and norm["id"] not in seen_ids:
            seen_ids.add(norm["id"])
            out.append(norm)
            if len(out) >= MAX_KEY_PRESETS:
                break
    return out


def _save_key_presets_unlocked(builds_dir: str, presets: list[dict]) -> None:
    path = _key_presets_path(builds_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = {
        "version": 1,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "presets": [
            {
                "id": p["id"],
                "name": p["name"],
                "key": p["key"],
                "ar_secret": p.get("ar_secret", ""),
                "updated_at": p.get("updated_at", ""),
            }
            for p in presets[:MAX_KEY_PRESETS]
        ],
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def api_list_key_presets(builds_dir: str) -> dict:
    with _KEY_PRESETS_LOCK:
        items = _load_key_presets_unlocked(builds_dir)
    return {"ok": True, "presets": items}


def api_save_key_preset(body: dict, builds_dir: str) -> dict:
    import uuid as _uuid

    name = str(body.get("name") or "").strip()
    if not name:
        raise ApiError("请填写预设名称（如「我的主力」或「朋友A」）")
    if len(name) > 40:
        raise ApiError("预设名称不能超过 40 个字符")
    key_int = _parse_key(body.get("key"), strict=True)
    ar_secret = antireplay.normalize_ar_secret(body.get("ar_secret"))
    req_id = str(body.get("id") or "").strip()[:48]
    now_iso = datetime.now().isoformat(timespec="seconds")

    with _KEY_PRESETS_LOCK:
        items = _load_key_presets_unlocked(builds_dir)
        target_idx = -1
        if req_id:
            for idx, item in enumerate(items):
                if item["id"] == req_id:
                    target_idx = idx
                    break
        if target_idx < 0:
            low = name.lower()
            for idx, item in enumerate(items):
                if item["name"].lower() == low:
                    target_idx = idx
                    break
        if target_idx >= 0:
            pid = items[target_idx]["id"]
            items.pop(target_idx)
        else:
            pid = req_id or ("kp_" + _uuid.uuid4().hex[:10])
        entry = {
            "id": pid,
            "name": name,
            "key": "%04X" % key_int,
            "hex": "0x%04X" % key_int,
            "ar_secret": ar_secret,
            "ar_security": antireplay.classify_ar_secret(ar_secret),
            "updated_at": now_iso,
        }
        items.insert(0, entry)
        items = items[:MAX_KEY_PRESETS]
        _save_key_presets_unlocked(builds_dir, items)
    return {"ok": True, "preset": entry, "presets": items}


def api_delete_key_preset(preset_id: str, builds_dir: str) -> dict:
    pid = str(preset_id or "").strip()
    if not pid:
        raise ApiError("缺少预设 ID")
    with _KEY_PRESETS_LOCK:
        items = _load_key_presets_unlocked(builds_dir)
        new_items = [p for p in items if p["id"] != pid]
        deleted = len(new_items) != len(items)
        if deleted:
            _save_key_presets_unlocked(builds_dir, new_items)
    return {"ok": True, "deleted": deleted, "presets": new_items}


# --------------------------------------------------------------------------- #
# 生成
# --------------------------------------------------------------------------- #
_gen_lock = threading.Lock()


def _new_build_id(key: int, builds_dir: str) -> str:
    stem = "%s_%04X" % (time.strftime("%Y%m%d-%H%M%S"), key)
    candidate = stem
    n = 2
    while os.path.isdir(os.path.join(builds_dir, candidate)):
        candidate = "%s-%d" % (stem, n)
        n += 1
    return candidate


def _normalize_verify(results) -> list[dict]:
    out = []
    for item in results or []:
        if isinstance(item, dict):
            out.append({"ok": bool(item.get("ok")), "msg": str(item.get("msg", ""))})
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            out.append({"ok": bool(item[0]), "msg": str(item[1])})
        else:
            out.append({"ok": bool(item), "msg": ""})
    return out


def _normalize_patch_log(log) -> list[dict]:
    out = []
    for entry in log or []:
        if not isinstance(entry, dict):
            continue
        addr = entry.get("addr")
        out.append({
            "addr": ("0x%08X" % addr) if isinstance(addr, int) else str(addr or ""),
            "offset": entry.get("offset"),
            "before": str(entry.get("before", "")),
            "after": str(entry.get("after", "")),
            "desc": str(entry.get("desc", "")),
        })
    return out


def _build_zip(build_dir: str, build_id: str) -> str:
    """把生成目录里的固件打包成 all.zip（不含 manifest.json）。"""
    zip_path = os.path.join(build_dir, "all.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(os.listdir(build_dir)):
            full = os.path.join(build_dir, name)
            if not os.path.isfile(full):
                continue
            if name in ("manifest.json", "all.zip"):
                continue
            zf.write(full, arcname=name)
    return zip_path


def _apply_patch(mod, src: bytes, key: int, options: dict | None, ar_secret: str):
    """批量导出与内存直刷共用同一次选项校验，不以默认值重试失败的构建。"""
    info = mod.DEVICE
    try:
        norm = common.normalize_options(info, options)
        with antireplay.ar_secret_context(ar_secret):
            patched, log = common.call_with_options(mod.apply, src, key, options=norm or None)
        common.validate_patch_output(info, src, patched)
    except (common.PatchError, ValueError) as exc:
        raise ApiError(str(exc)) from exc
    return patched, log, norm


def _select_flash_target(devices, usb_id: str, protocol: str):
    """仅在未指定目标且无同协议设备时允许上层构造虚拟设备。"""
    if usb_id:
        target = next((d for d in devices if d.id == usb_id), None)
        if target is None:
            raise ApiError("未检测到指定的 USB 设备，请重新扫描并选择目标设备")
        return target
    matched = [d for d in devices if d.protocol == protocol]
    if len(matched) > 1:
        raise ApiError(f"当前同时连接了 {len(matched)} 台 {protocol} USB 设备，请明确选定目标设备", status=409)
    return matched[0] if matched else None


def _validate_flash_flags(body: dict) -> None:
    # 字符串 "false" 在 Python 中为真，不能把它当作用户已确认型号或已开启强制刷写。
    for name in ("force", "user_confirmed_model", "verify", "dry_run"):
        if name in body and not isinstance(body[name], bool):
            raise ApiError(f"{name} 必须是 JSON 布尔值")


def _validate_unified_config(cfg: dict) -> None:
    for name in ("power_ext", "anti_replay", "touch_ui", "led_suite", "usb_trigger"):
        if name in cfg and not isinstance(cfg[name], bool):
            raise ApiError(f"unified_config.{name} 必须是 JSON 布尔值")
    for name, allowed in (
        ("min_power", ("stock", "512", "1024", "2048", "4096", "8192")),
        ("max_power", ("stock", "1.1", "1.3")),
        ("tx_id", ("0", "1", "2", "3")),
    ):
        if name in cfg and str(cfg[name]).strip().lower() not in allowed:
            raise ApiError(f"unified_config.{name} 取值非法，可选值为 {', '.join(allowed)}")


def api_generate(payload: dict, builds_dir: str) -> dict:
    key = _parse_key(payload.get("key"))
    ar_secret = antireplay.normalize_ar_secret(payload.get("ar_secret"))
    ar_security = antireplay.classify_ar_secret(ar_secret)
    device_ids = payload.get("devices") or []
    if not isinstance(device_ids, list) or not device_ids:
        raise ApiError("请至少选择一台设备")
    if any(not isinstance(d, str) for d in device_ids):
        raise ApiError("devices 必须是设备 ID 字符串列表")
    do_verify = bool(payload.get("verify", True))
    want_container = bool(payload.get("container", False))
    raw_auto_fetch = payload.get("auto_fetch", True)
    auto_fetch = True if raw_auto_fetch is None else bool(raw_auto_fetch)
    options_map = payload.get("options")
    if options_map is not None and not isinstance(options_map, dict):
        raise ApiError("options 必须是 JSON 对象（按 device_id 分组）")
    for device_id, opts in (options_map or {}).items():
        if not isinstance(opts, dict) or device_id not in device_ids:
            raise ApiError("options 中的 %s 必须对应所选设备并使用 JSON 对象" % device_id)
    if want_container and g3_container is None:
        raise ApiError("容器模块不可用（keypatch/container.py 缺失）")

    known = {row["id"]: row for row in _device_rows()}
    unknown = [d for d in device_ids if d not in known]
    if unknown:
        raise ApiError("未知设备: %s" % ", ".join(map(str, unknown)))

    ordered = []
    for d in device_ids:
        if d not in ordered:
            ordered.append(d)

    fetched: list[str] = []
    missing = [d for d in ordered if not known[d]["firmware"]["matches"]]
    if missing and auto_fetch:
        fetchable_missing = [d for d in missing if known[d]["firmware"].get("fetchable")]
        if fetchable_missing:
            fetch_res = fw_fetcher.fetch_devices(fetchable_missing)
            results = fetch_res.get("results") or {}
            fetched = [
                d for d in fetchable_missing
                if (results.get(d) or {}).get("ok")
                and (results.get(d) or {}).get("status") == "downloaded"
            ]
            known = {row["id"]: row for row in _device_rows()}
            missing = [d for d in ordered if not known[d]["firmware"]["matches"]]
            if missing:
                parts = []
                for d in missing:
                    r = results.get(d) or {}
                    if r.get("error"):
                        parts.append("%s(自动拉取失败: %s)" % (d, r["error"]))
                    elif not known[d]["firmware"]["present"]:
                        parts.append("%s(缺失)" % d)
                    else:
                        parts.append("%s(sha256 不匹配)" % d)
                raise ApiError("原版固件未就绪: %s —— 请先放入/上传原版固件" % ", ".join(parts), devices=missing)

    if missing:
        detail = ", ".join(
            "%s(%s)" % (d, "缺失" if not known[d]["firmware"]["present"] else "sha256 不匹配")
            for d in missing)
        raise ApiError("原版固件未就绪: %s —— 请先放入/上传原版固件" % detail, devices=missing)

    with _gen_lock:
        build_id = _new_build_id(key, builds_dir)
        build_dir = os.path.join(builds_dir, build_id)
        os.makedirs(build_dir, exist_ok=True)
        files: list[dict] = []
        try:
            for device_id in ordered:
                mod = _load_device(device_id)
                info = dict(getattr(mod, "DEVICE", {}) or {})
                src_path = _resolve(info.get("image", ""))
                src = common.read_file(src_path)
                expected = info.get("sha256")
                if expected and _sha256(src) != expected:
                    raise ApiError("%s 的原版固件 sha256 不匹配，拒绝打补丁" % device_id)
                patched, patch_log, norm_opts = _apply_patch(
                    mod, src, key, (options_map or {}).get(device_id), ar_secret
                )
                fname, cname = common.format_output_names(info, key, norm_opts, ar_security["fingerprint"])
                extra_files = []
                verify_results = []
                warnings = []
                if do_verify:
                    verifier = getattr(mod, "verify", None)
                    if verifier is None:
                        raise ApiError("%s 未提供 verify()，已中止导出" % device_id)
                    try:
                        with antireplay.ar_secret_context(ar_secret):
                            verify_results = _normalize_verify(
                                common.call_with_options(verifier, patched, key, options=norm_opts or None)
                            )
                    except Exception as exc:  # noqa: BLE001
                        verify_results = [{"ok": False, "msg": "验证执行失败: %s" % exc}]
                    if not verify_results or not all(v["ok"] for v in verify_results):
                        first_bad = next((v.get("msg") for v in verify_results if not v.get("ok") and v.get("msg")), "")
                        err_msg = (
                            "%s 离线验证失败，已中止导出（%s）" % (device_id, first_bad)
                            if first_bad else
                            "%s 离线验证失败，已中止导出" % device_id
                        )
                        raise ApiError(err_msg, device=device_id, verify=verify_results)

                common.write_file(os.path.join(build_dir, fname), patched)
                if want_container and cname is None:
                    warnings.append("仅 G3 裸 .bin 固件需要备用容器，已保留原格式")
                elif want_container:
                    cdata = g3_container.build(patched, cname)
                    common.write_file(os.path.join(build_dir, cname), cdata)
                    extra_files.append(cname)

                files.append({
                    "device": device_id,
                    "name": info.get("name", device_id),
                    "filename": fname,
                    "size": len(patched),
                    "sha256": _sha256(patched),
                    "original_sha256": expected,
                    "patch_count": len(patch_log or []),
                    "patch_log": _normalize_patch_log(patch_log),
                    "verify_results": verify_results,
                    "warnings": warnings,
                    "extra_files": extra_files,
                    "download": "/api/builds/%s/%s" % (quote(build_id), quote(fname)),
                })
        except Exception:
            shutil.rmtree(build_dir, ignore_errors=True)
            raise

        created = datetime.now().astimezone().isoformat(timespec="seconds")
        manifest = {
            "id": build_id,
            "studio_version": VERSION,
            "created": created,
            "key": _key_obj(key),
            "ar_security": ar_security,
            "verify": do_verify,
            "container": want_container,
            "fetched": fetched,
            "files": files,
            "zip": "/api/builds/%s/all.zip" % quote(build_id),
        }
        if options_map:
            manifest["options"] = options_map
        common.write_file(os.path.join(build_dir, "manifest.json"),
                          json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        _build_zip(build_dir, build_id)
        manifest["zip"] = "/api/builds/%s/all.zip" % quote(build_id)
        return manifest


# --------------------------------------------------------------------------- #
# 历史与下载
# --------------------------------------------------------------------------- #
def api_builds(builds_dir: str, limit: int = 20) -> list[dict]:
    entries = []
    try:
        names = os.listdir(builds_dir)
    except OSError:
        return []
    for name in names:
        manifest_path = os.path.join(builds_dir, name, "manifest.json")
        if not os.path.isfile(manifest_path):
            continue
        try:
            with open(manifest_path, "r", encoding="utf-8") as fh:
                manifest = json.load(fh)
        except (OSError, ValueError):
            continue
        entries.append({
            "id": manifest.get("id", name),
            "created": manifest.get("created"),
            "key": (manifest.get("key") or {}).get("hex"),
            "verify": manifest.get("verify"),
            "container": manifest.get("container"),
            "files": [
                {"device": f.get("device"), "name": f.get("name"),
                 "filename": f.get("filename"), "size": f.get("size"),
                 "sha256": f.get("sha256"),
                 "download": f.get("download")}
                for f in manifest.get("files", [])
            ],
            "zip": manifest.get("zip"),
        })
        entries[-1]["_mtime"] = os.path.getmtime(manifest_path)
    entries.sort(key=lambda e: e.get("_mtime", 0), reverse=True)
    for entry in entries:
        entry.pop("_mtime", None)
    return entries[:limit]


_SAFE_ID = set("0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_.-")


def _safe_build(builds_dir: str, build_id: str) -> str:
    if not build_id or any(ch not in _SAFE_ID for ch in build_id) or ".." in build_id:
        raise ApiError("非法的 build id", status=404)
    build_dir = os.path.join(builds_dir, build_id)
    if not os.path.isdir(build_dir):
        raise ApiError("build 不存在: %s" % build_id, status=404)
    return build_dir


def api_build_file(builds_dir: str, build_id: str, filename: str) -> tuple[str, str]:
    build_dir = _safe_build(builds_dir, build_id)
    filename = os.path.basename(filename)
    if filename in ("all.zip",):
        zip_path = os.path.join(build_dir, "all.zip")
        if not os.path.isfile(zip_path):
            _build_zip(build_dir, build_id)
        return zip_path, "%s.zip" % build_id
    full = os.path.join(build_dir, filename)
    if not os.path.isfile(full) or os.path.dirname(os.path.normpath(full)) != os.path.normpath(build_dir):
        raise ApiError("文件不存在", status=404)
    return full, filename


# --------------------------------------------------------------------------- #
# 固件上传
# --------------------------------------------------------------------------- #
def api_upload(device_id: str, body: bytes, filename: str = "") -> dict:
    if not device_id:
        raise ApiError("缺少 device 参数")
    if not body:
        raise ApiError("上传内容为空")
    if len(body) > MAX_UPLOAD:
        raise ApiError("文件过大（上限 %d MB）" % (MAX_UPLOAD // 1024 // 1024))
    try:
        mod = _load_device(device_id)
    except Exception:  # noqa: BLE001
        mod = None
    if mod is None:
        raise ApiError("未知设备: %s" % device_id)
    info = dict(getattr(mod, "DEVICE", {}) or {})
    expected = info.get("sha256")
    actual = _sha256(body)
    if expected and actual != expected:
        raise ApiError("固件 sha256 与原版不匹配，已拒绝保存",
                       expected=expected, actual=actual, status=400)
    dst = _resolve(info.get("image", ""))
    if not dst:
        raise ApiError("设备模块未声明 image 路径")
    try:
        fw_fetcher.atomic_write_firmware(dst, body, expected or actual)
    except OSError as exc:
        raise ApiError("写入固件失败: %s" % exc, status=500)
    return {
        "ok": True,
        "device": device_id,
        "path": _rel(dst),
        "size": len(body),
        "sha256": actual,
        "matches": True,
        "filename": filename or os.path.basename(dst),
    }


def api_health() -> dict:
    try:
        count = len(_device_rows())
    except Exception:  # noqa: BLE001
        count = 0
    return {"ok": True, "version": VERSION, "python": sys.version.split()[0], "devices": count}



# --------------------------------------------------------------------------- #
# README 页面数据（自动拉取更新中心；失败回退内置 README）
# --------------------------------------------------------------------------- #
_README_CACHE = {"ts": 0.0, "data": None}


def _read_bundled_readme() -> str:
    candidates: list[str] = []
    base = getattr(sys, "_MEIPASS", "") or ""
    if base:
        candidates.append(os.path.join(base, "README.md"))
    if _FROZEN:
        candidates.append(os.path.join(os.path.dirname(sys.executable), "README.md"))
    candidates.extend([
        os.path.join(REPO, "README.md"),
        os.path.join(os.path.dirname(HERE), "README.md"),
    ])
    for path in candidates:
        try:
            if path and os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as fh:
                    return fh.read()
        except OSError:
            continue
    return ""


def api_readme(force: bool = False) -> dict:
    now = time.time()
    if not force and _README_CACHE["data"] is not None and now - _README_CACHE["ts"] < 300:
        return _README_CACHE["data"]
    err = ""
    data: dict = {}
    base = getattr(ofs_updater, "UPDATE_BASE", "") if ofs_updater is not None else ""
    if base:
        try:
            url = base.rstrip("/") + "/api/v1/readme" + ("?force=1" if force else "")
            req = urllib.request.Request(url, headers={"User-Agent": "OpenFlashStudio/%s" % VERSION})
            with urllib.request.urlopen(req, timeout=15) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if payload.get("ok") and payload.get("markdown"):
                data = {
                    "ok": True, "source": "update-center", "upstream_source": payload.get("source", ""),
                    "commit": payload.get("commit", ""), "fetched_at": payload.get("fetched_at", ""),
                    "size": payload.get("size", len(payload["markdown"].encode("utf-8"))),
                    "markdown": payload["markdown"], "fallback": False,
                }
            else:
                err = payload.get("error", "更新中心未返回 README")
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
    if not data:
        md = _read_bundled_readme()
        if md:
            data = {
                "ok": True, "source": "bundled", "upstream_source": "", "commit": "",
                "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "size": len(md.encode("utf-8")), "markdown": md, "fallback": True, "error": err,
            }
        else:
            data = {"ok": False, "error": err or "无法获取 README", "fallback": True}
    data["core_version"] = VERSION
    _README_CACHE.update({"ts": now, "data": data})
    return data


# --------------------------------------------------------------------------- #
# 自动更新 / 更新公告（OpenFlash Update Center）
# --------------------------------------------------------------------------- #
_UPDATE_CACHE = {"ts": 0.0, "data": None}


def api_update_check(force: bool = False) -> dict:
    if ofs_updater is None:
        return {"ok": False, "error": "更新模块不可用"}
    now = time.time()
    if not force and _UPDATE_CACHE["data"] is not None and now - _UPDATE_CACHE["ts"] < 20:
        return _UPDATE_CACHE["data"]
    res = ofs_updater.check_updates("windows", VERSION, root=REPO)
    if res.get("ok"):
        res = {k: v for k, v in res.items() if k != "manifest"}
    _UPDATE_CACHE.update({"ts": now, "data": res})
    return res


def api_update_install_content() -> dict:
    if ofs_updater is None:
        raise ApiError("更新模块不可用", status=503)
    res = ofs_updater.check_updates("windows", VERSION, root=REPO)
    if not res.get("ok"):
        raise ApiError("检查更新失败: %s" % res.get("error", ""), status=502)
    cur = res.get("current_content") or ""
    upd = res.get("content_update")
    if not upd:
        return {"ok": True, "updated": False, "current_content": cur}
    try:
        out = ofs_updater.install_content_pack(res["manifest"], "windows", VERSION, root=REPO)
    except Exception as exc:  # noqa: BLE001
        raise ApiError("安装内容包失败: %s" % exc, status=500)
    _UPDATE_CACHE["data"] = None
    return {"ok": True, "updated": bool(out.get("changed")), **out}


def _clean_spawn_env() -> dict:
    """清理从当前 PyInstaller onefile 进程继承的临时目录环境，避免新实例复用旧 _MEI。"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI") and not k.startswith("_MEI")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _restart_args() -> list[str]:
    args = ["--port", "0"]
    if os.environ.get("OPENFLASH_HEADLESS") == "1":
        args.append("--no-open")
    return args


def _detached_flags() -> int:
    if sys.platform == "win32":
        return getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return 0


def _exit_after(delay: float = 1.5) -> None:
    def _go() -> None:
        time.sleep(delay)
        os._exit(0)
    threading.Thread(target=_go, daemon=True).start()


def _relaunch_after(delay: float = 3.0, args: list[str] | None = None) -> None:
    def _go() -> None:
        time.sleep(delay)
        try:
            cmd = [sys.executable] + list(args or _restart_args())
            subprocess.Popen(cmd, close_fds=True, creationflags=_detached_flags(), env=_clean_spawn_env())
        except Exception:
            pass
        os._exit(0)
    threading.Thread(target=_go, daemon=True).start()


def api_update_install_core() -> dict:
    if ofs_updater is None:
        raise ApiError("更新模块不可用", status=503)
    try:
        out = ofs_updater.download_core_update("windows", VERSION, root=REPO)
    except Exception as exc:  # noqa: BLE001
        raise ApiError("下载 Core 更新失败: %s" % exc, status=500)
    if not out.get("available"):
        return {"ok": True, "updated": False}
    path = out.get("path") or ""
    if not getattr(sys, "frozen", False):
        return {"ok": True, "downloaded": True, "path": path, "restart": False,
                "note": "源码模式仅下载安装包，请手动运行安装器。"}
    if sys.platform == "win32" and path.lower().endswith(".exe"):
        # 由脱离当前进程的 cmd 脚本等待本应用退出后再静默安装并重启，
        # 避免安装器与仍占用 EXE 的旧进程相互等待。
        upd_dir = os.path.join(REPO, "openflash", "updates")
        os.makedirs(upd_dir, exist_ok=True)
        cmd_path = os.path.join(upd_dir, "apply-core-%d.cmd" % os.getpid())
        CRLF = chr(13) + chr(10)
        relaunch_args = _restart_args()
        lines = [
            "@echo off",
            "timeout /t 2 /nobreak >nul",
            'set "PYINSTALLER_RESET_ENVIRONMENT=1"',
            'set "_PYI_APPLICATION_HOME_DIR="',
            'set "_PYI_ARCHIVE_FILE="',
            'set "_PYI_PARENT_PROCESS_LEVEL="',
            'set "_MEIPASS2="',
            '"%s" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS' % path,
            'start "" "%s" %s' % (sys.executable, " ".join(relaunch_args)),
        ]
        with open(cmd_path, "w", encoding="ascii", errors="replace", newline="") as fh:
            fh.write(CRLF.join(lines) + CRLF)
        subprocess.Popen(["cmd.exe", "/c", cmd_path], close_fds=True, creationflags=_detached_flags(), env=_clean_spawn_env())
        _exit_after(1.5)
        return {"ok": True, "started": True, "version": out.get("version"), "path": path}
    return {"ok": True, "downloaded": True, "path": path, "restart": False}


def api_update_restart() -> dict:
    if not getattr(sys, "frozen", False):
        return {"ok": False, "error": "源码模式请手动重启服务；安装版支持一键重启。"}
    _relaunch_after(0.5, _restart_args())
    return {"ok": True, "restarting": True}


# --------------------------------------------------------------------------- #
# HTTP 安全防线（防 DNS Rebinding 窃取密钥 + 防恶意网页跨站 CSRF 静默刷机）
# --------------------------------------------------------------------------- #
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _extract_host_name(raw_host: str) -> str:
    h = (raw_host or "").strip().lower()
    if not h:
        return ""
    if h.startswith("["):
        end = h.find("]")
        return h[1:end] if end != -1 else h
    return h.split(":", 1)[0]


def _is_loopback_origin(raw_url: str) -> bool:
    u = (raw_url or "").strip()
    if not u or u.lower() == "null":
        return False
    try:
        parsed = urlparse(u)
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower()
    return host in _LOOPBACK_HOSTS


_X3_USB_BUILD_LOCK = threading.Lock()


def _read_x3_usb_cache(model: str, path: str) -> bytes | None:
    import x3_usb_trigger

    try:
        data = common.read_file(path)
    except FileNotFoundError:
        return None
    expected = _load_device(model).DEVICE.get("sha256")
    return data if x3_usb_trigger.valid_usb_image(data, model, expected) else None


def _x3_usb_image(model: str, src_path: str, dst_path: str) -> bytes:
    """已有成品可独立下载。首次生成时校验实际读入的原版字节，完整写入后才发布。"""
    import x3_usb_trigger

    with _X3_USB_BUILD_LOCK:
        cached = _read_x3_usb_cache(model, dst_path)
        if cached is not None:
            return cached
        if not os.path.isfile(src_path):
            raise ApiError(f"缺少 {model} 原版固件，请先在首页拉取", status=404)
        src = common.read_file(src_path)
        if _sha256(src) != _load_device(model).DEVICE.get("sha256"):
            raise ApiError(f"{model} 原版固件 SHA-256 不匹配，请重新拉取")
        patched, _ = x3_usb_trigger.apply_patch(src, model)
        out_dir = os.path.dirname(dst_path)
        os.makedirs(out_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out_dir) as tmp:
            staged = os.path.join(tmp, os.path.basename(dst_path))
            common.write_file(staged, patched)
            os.replace(staged, dst_path)
        return patched


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    server_version = "GodoxKeyStudio/" + VERSION
    protocol_version = "HTTP/1.1"

    def _enforce_local_security(self, is_mutation: bool = False) -> None:
        raw_host = self.headers.get("Host") or ""
        if raw_host and _extract_host_name(raw_host) not in _LOOPBACK_HOSTS:
            raise ApiError("拒绝非本机 Host 访问（防 DNS Rebinding 保护）", status=403)
        if is_mutation:
            origin = self.headers.get("Origin")
            if origin is not None:
                if not _is_loopback_origin(origin):
                    raise ApiError("拒绝跨站 Origin 写入请求（防 CSRF 保护）", status=403)
            else:
                referer = self.headers.get("Referer")
                if referer is not None and not _is_loopback_origin(referer):
                    raise ApiError("拒绝跨站 Referer 写入请求（防 CSRF 保护）", status=403)

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")

    # ---- 输出辅助 ----
    def log_message(self, fmt, *args):  # noqa: D401
        sys.stdout.write("[studio] %s\n" % (fmt % args))
        sys.stdout.flush()

    def _send_json(self, obj, status: int = 200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(data)

    def _send_error_json(self, exc: ApiError):
        payload = {"ok": False, "error": str(exc)}
        payload.update(exc.extra)
        self._send_json(payload, exc.status)

    def _send_bytes(self, data: bytes, ctype: str, status: int = 200,
                    filename: str | None = None):
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self._send_security_headers()
        if filename:
            from urllib.parse import quote as _quote
            self.send_header("Content-Disposition",
                             'attachment; filename="%s"; filename*=UTF-8\'\'%s'
                             % (filename, _quote(filename)))
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path: str, filename: str | None = None):
        ctype, _ = mimetypes_guess(path)
        with open(path, "rb") as fh:
            data = fh.read()
        self._send_bytes(data, ctype, 200, filename)

    # ---- 请求体 ----
    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError("Content-Length 非法")
        if length > MAX_BODY:
            raise ApiError("请求体过大", status=413)
        return self.rfile.read(length) if length else b""

    def _read_json(self) -> dict:
        raw = self._read_body()
        if not raw:
            return {}
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError("请求体不是合法 JSON")
        if not isinstance(obj, dict):
            raise ApiError("请求体必须是 JSON 对象")
        return obj

    # ---- 路由 ----
    def _touch_activity(self) -> None:
        if not (self.path or "").startswith("/api/app/bye"):
            touch = getattr(self.server, "touch_client_ping", None)
            if callable(touch):
                touch()

    def do_GET(self):  # noqa: N802
        try:
            self._touch_activity()
            self._enforce_local_security(is_mutation=False)
            self._route_get()
        except ApiError as exc:
            self._send_error_json(exc)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_json({"ok": False, "error": "服务器内部错误: %s" % exc}, 500)

    def do_POST(self):  # noqa: N802
        try:
            self._touch_activity()
            self._enforce_local_security(is_mutation=True)
            self._route_post()
        except ApiError as exc:
            self._send_error_json(exc)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_json({"ok": False, "error": "服务器内部错误: %s" % exc}, 500)

    def do_DELETE(self):  # noqa: N802
        try:
            self._touch_activity()
            self._enforce_local_security(is_mutation=True)
            self._route_delete()
        except ApiError as exc:
            self._send_error_json(exc)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_json({"ok": False, "error": "服务器内部错误: %s" % exc}, 500)

    def do_HEAD(self):  # noqa: N802
        try:
            self._enforce_local_security(is_mutation=False)
            self._route_get(head=True)
        except ApiError as exc:
            self.send_response(exc.status)
            self._send_security_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()
        except Exception:  # noqa: BLE001
            pass

    def _dispatch_sim(self, method: str, path: str, query: dict, body: dict | None = None):
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        from sim.manager import SimError  # noqa: E402
        from sim.router import handle_sim_request  # noqa: E402

        manager = self.server.get_sim_manager()  # type: ignore[attr-defined]
        try:
            status, payload, ctype = handle_sim_request(manager, method, path, query, body)
        except SimError as exc:
            raise ApiError(str(exc), status=exc.status, **exc.extra)
        if ctype == "application/json":
            self._send_json(payload, status)
        else:
            self._send_bytes(payload, ctype, status)

    def _dispatch_ble(self, method: str, path: str, body: dict | None = None):
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        from ble_usbc_bridge import BridgeError, handle_ble_request  # noqa: E402

        manager = self.server.get_ble_manager()  # type: ignore[attr-defined]
        try:
            status, payload = handle_ble_request(manager, method, path, body)
        except BridgeError as exc:
            raise ApiError(str(exc), status=exc.status, **exc.extra)
        self._send_json(payload, status)

    def _dispatch_usbc(self, method: str, path: str, body: dict | None = None):
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        from ble_usbc_bridge import BridgeError, handle_usbc_request  # noqa: E402

        usbc_mgr = self.server.get_usbc_manager()  # type: ignore[attr-defined]
        is_trigger = method.upper() == "POST" and path.rstrip("/") == "/api/usbc/trigger"
        ble_mgr = (
            self.server.get_ble_manager()  # type: ignore[attr-defined]
            if is_trigger
            else self.server.ble_manager  # type: ignore[attr-defined]
        )
        # 仅读取已初始化的 sim_manager，绝不触发惰性启动
        sim_mgr = self.server.sim_manager  # type: ignore[attr-defined]
        try:
            status, payload = handle_usbc_request(
                usbc_mgr, method, path, body, ble_mgr=ble_mgr, sim_manager=sim_mgr,
            )
        except BridgeError as exc:
            raise ApiError(str(exc), status=exc.status, **exc.extra)
        self._send_json(payload, status)

    def _dispatch_flasher(self, method: str, path: str, query: dict):
        """统一 G1 / G2 / G3 固件刷写 API 分发。"""
        from flasher.firmware_probe import (
            check_compatibility,
            inspect_firmware,
            pack_g3_v2_container,
        )
        from flasher.usb_transport import DeviceInfo

        mgr = self.server.get_flasher_manager()  # type: ignore[attr-defined]
        builds_dir = self.server.builds_dir  # type: ignore[attr-defined]

        if method == "GET" and path == "/api/flasher/drivers":
            from flasher import g1_driver
            self._send_json(g1_driver.driver_status())
            return

        if method == "POST" and path == "/api/flasher/drivers/install":
            from flasher import g1_driver
            tmp_dir = os.path.join(REPO, "openflash", "drivers", "g1_libusb")
            result_path = os.path.join(REPO, "openflash", "drivers", "install-result.json")
            res = g1_driver.install_driver(tmp_dir, result_path=result_path)
            try:
                res["driver"] = g1_driver.driver_status()
            except Exception:  # noqa: BLE001
                pass
            self._send_json(res)
            return

        if method == "POST" and path == "/api/flasher/drivers/zadig":
            from flasher import g1_driver
            res = g1_driver.open_zadig(os.path.join(REPO, "openflash", "drivers", "zadig"))
            self._send_json(res)
            return

        def scan_for_flash():
            try:
                return mgr.list_devices(probe_g3=True, force_probe=True, allow_cached=False)
            except RuntimeError as exc:
                raise ApiError(str(exc), status=409) from exc

        if method == "GET" and path == "/api/flasher/devices":
            probe_q = (query.get("probe") or ["1"])[0]
            probe_g3 = probe_q not in ("0", "false", "False")
            devs = mgr.list_devices(probe_g3=probe_g3)
            self.server.remember_flasher_devices(devs)  # type: ignore[attr-defined]
            self._send_json({
                "ok": True,
                "devices": [d.to_dict() for d in devs],
                "scan_warnings": mgr.scan_warnings,
            })
            return

        if method == "POST" and path == "/api/flasher/scan-match":
            from flasher.auto_match import match_connected_device
            body = self._read_json()
            probe_g3 = bool(body.get("probe", True))
            force_probe = bool(body.get("force_probe", False))
            queue_ids = [str(x) for x in (body.get("queue") or []) if x]
            done_ids = [str(x) for x in (body.get("done") or []) if x]

            # 若当前已有刷写任务正在运行，直接返回缓存避免并发争抢 USB 句柄
            active_id = getattr(mgr, "_active_job_id", None)
            active_job = mgr.get_job(active_id) if active_id else None
            busy = bool(active_job and active_job.status in ("queued", "running"))
            if busy:
                devs = self.server.get_remembered_flasher_devices()  # type: ignore[attr-defined]
            else:
                devs = mgr.list_devices(probe_g3=probe_g3, force_probe=force_probe)
                self.server.remember_flasher_devices(devs)  # type: ignore[attr-defined]

            catalog = _device_rows()
            enriched = []
            for d in devs:
                dd = d.to_dict()
                dd["match"] = match_connected_device(
                    dd,
                    catalog,
                    queue_ids=queue_ids,
                    done_ids=done_ids,
                    repo_root=REPO,
                )
                enriched.append(dd)
            driver_info = None
            try:
                from flasher import g1_driver
                driver_info = g1_driver.driver_status(devices=devs)
            except Exception:  # noqa: BLE001
                driver_info = None
            self._send_json({
                "ok": True,
                "busy": busy,
                "devices": enriched,
                "scan_warnings": mgr.scan_warnings,
                "driver": driver_info,
            })
            return

        if method == "GET" and path.startswith("/api/flasher/status/"):
            job_id = path[len("/api/flasher/status/"):].strip()
            job = mgr.get_job(job_id)
            if job is None:
                raise ApiError(f"未找到刷写任务: {job_id}", status=404)
            self._send_json({"ok": True, "job": job.to_dict()})
            return

        if method == "POST" and path.startswith("/api/flasher/cancel/"):
            self._read_body()
            job_id = path[len("/api/flasher/cancel/"):].strip()
            cancelled = mgr.cancel_job(job_id)
            self._send_json({"ok": True, "cancelled": cancelled})
            return

        if method == "POST" and path == "/api/flasher/inspect":
            ctype = (self.headers.get("Content-Type") or "").lower()
            if "application/json" in ctype:
                body = self._read_json()
                build_id = (body.get("build_id") or "").strip()
                filename = (body.get("filename") or "").strip()
                stock_dev = (body.get("device_id") or "").strip()
                if build_id and filename:
                    full, fname = api_build_file(builds_dir, build_id, filename)
                    with open(full, "rb") as fh:
                        raw = fh.read()
                    source_label = f"build:{build_id}/{fname}"
                elif stock_dev:
                    mod = _load_device(stock_dev)
                    info = dict(getattr(mod, "DEVICE", {}) or {})
                    src_path = _resolve(info.get("image", ""))
                    if not os.path.isfile(src_path):
                        raise ApiError(f"{stock_dev} 原版固件尚未就绪", status=404)
                    with open(src_path, "rb") as fh:
                        raw = fh.read()
                    fname = os.path.basename(src_path)
                    source_label = f"stock:{stock_dev}"
                else:
                    raise ApiError("请提供 build_id + filename、device_id，或直接上传固件字节流")
            else:
                raw = self._read_body()
                if not raw:
                    raise ApiError("上传固件内容为空")
                if len(raw) > MAX_UPLOAD:
                    raise ApiError("固件体积超出上限（最大 16 MB）", status=413)
                fname = unquote(self.headers.get("X-Filename", "") or "firmware.bin")
                fname = os.path.basename(fname) or "firmware.bin"
                source_label = f"upload:{fname}"

            try:
                fw = inspect_firmware(raw, filename=fname)
            except Exception as exc:  # noqa: BLE001
                raise ApiError(f"固件解析失败: {exc}", status=400)

            token = self.server.store_flasher_firmware(fw, source_label)  # type: ignore[attr-defined]
            # 顺便评估与当前缓存 USB 设备的兼容性
            compat_map = {}
            for d in self.server.get_remembered_flasher_devices():  # type: ignore[attr-defined]
                compat_map[d.id] = check_compatibility(fw, d, force=False)
            self._send_json({
                "ok": True,
                "token": token,
                "source": source_label,
                "firmware": fw.to_dict(),
                "compatibility": compat_map,
            })
            return

        if method == "POST" and path == "/api/flasher/pack-v2":
            body = self._read_json()
            token = (body.get("token") or "").strip()
            fw = self.server.get_flasher_firmware(token)  # type: ignore[attr-defined]
            if fw is None:
                raise ApiError("固件缓存已过期，请重新载入固件", status=404)
            if fw.protocol != "G3":
                raise ApiError(f"仅 G3 固件支持封装 V2.0 容器（当前为 {fw.protocol}）")
            if not fw.valid:
                raise ApiError("固件校验失败：" + "；".join(fw.errors))
            embed_name = (body.get("embed_name") or fw.g3_container_name or fw.filename or "firmware.bin").strip()
            if not embed_name:
                raise ApiError("容器内嵌文件名不能为空")
            try:
                packed = pack_g3_v2_container(fw.payload, embed_name)
            except ValueError as exc:
                raise ApiError(str(exc)) from exc
            dl_name = os.path.splitext(os.path.basename(embed_name))[0] + "_v2_container.bin"
            self._send_bytes(packed, "application/octet-stream", 200, dl_name)
            return

        if method == "POST" and path == "/api/flasher/start":
            body = self._read_json()
            token = (body.get("token") or "").strip()
            build_id = (body.get("build_id") or "").strip()
            filename = (body.get("filename") or "").strip()
            if token:
                fw = self.server.get_flasher_firmware(token)  # type: ignore[attr-defined]
                if fw is None:
                    raise ApiError("固件缓存已过期，请重新载入固件", status=404)
            elif build_id and filename:
                full, fname = api_build_file(builds_dir, build_id, filename)
                try:
                    fw = inspect_firmware(full, filename=fname)
                except ValueError as exc:
                    raise ApiError(f"固件解析失败: {exc}") from exc
            else:
                raise ApiError("缺少固件标识（token 或 build_id + filename）")

            _validate_flash_flags(body)
            verify = body.get("verify", False)
            force = body.get("force", False)
            dry_run = body.get("dry_run", False)
            usb_dev_id = (body.get("usb_device_id") or "").strip()
            expected_hw_key = (body.get("expected_hardware_key") or "").strip()
            user_confirmed = body.get("user_confirmed_model", False)

            if dry_run:
                devs = self.server.get_remembered_flasher_devices()  # type: ignore[attr-defined]
            else:
                # 实机刷写前强制实时重新探测 USB（禁用陈旧缓存，杜绝换线错刷与 V2.0 误降级）
                devs = scan_for_flash()
                self.server.remember_flasher_devices(devs)  # type: ignore[attr-defined]

            target_dev = _select_flash_target(devs, usb_dev_id, fw.protocol)
            if target_dev is None:
                if dry_run:
                    target_dev = DeviceInfo(
                        id="dry-run:0",
                        protocol=fw.protocol,
                        vid=fw.expected_vid or 0x0483,
                        pid=fw.expected_pid or 0x572B,
                        backend="dry_run",
                        path="dry-run://virtual",
                        description=f"虚拟 {fw.protocol} 演练设备",
                        driver_status="ready",
                        driver_message="模拟演练模式（不触碰真实硬件）",
                        g3_v2=fw.g3_is_v2_container,
                        g3_device_id=fw.model_hint if fw.g3_is_v2_container else "",
                    )
                else:
                    raise ApiError(
                        f"未检测到匹配的 {fw.protocol} USB 设备，请确认设备已进入升级模式并点击「扫描」",
                        status=400,
                    )

            live_hw_key = target_dev.to_dict().get("hardware_key", "")
            if expected_hw_key and live_hw_key and expected_hw_key != live_hw_key:
                raise ApiError(
                    "检测到当前连接的 USB 设备已发生变更或重新插拔，已中止刷写防误刷！请重新扫描并核对机身型号。",
                    status=409,
                )

            hw_verified = bool(
                target_dev.protocol == "G3"
                and target_dev.g3_v2
                and (target_dev.g3_device_id or "").strip()
            )
            if not dry_run and not hw_verified and not user_confirmed:
                raise ApiError(
                    f"当前 {target_dev.protocol} 设备底层协议不上报具体机型与卡口，必须人工核对机身型号一致并确认后才允许写入！",
                    status=409,
                    confirmation_required=True,
                    usb_device=target_dev.to_dict(),
                )

            try:
                job = mgr.start_job(fw, target_dev, verify=verify, force=force, dry_run=dry_run)
            except (ValueError, RuntimeError) as exc:
                raise ApiError(str(exc), status=400)
            self._send_json({"ok": True, "job": job.to_dict()})
            return

        if method == "POST" and path == "/api/flasher/direct-flash":
            # 免导出内存中一键直刷：支持统一配置自动翻译选项 + 防变砖实时硬件核验与人工确认闸门
            from flasher.auto_match import map_unified_options, match_connected_device

            body = self._read_json()
            device_id = (body.get("device_id") or "").strip()
            mode = (body.get("mode") or "patch").strip().lower()
            if mode not in ("patch", "stock"):
                raise ApiError("mode 必须为 patch 或 stock")

            _validate_flash_flags(body)
            verify = body.get("verify", False)
            force = body.get("force", False)
            dry_run = body.get("dry_run", False)
            auto_fetch = True if body.get("auto_fetch", True) is None else bool(body.get("auto_fetch", True))
            usb_dev_id = (body.get("usb_device_id") or "").strip()
            expected_hw_key = (body.get("expected_hardware_key") or "").strip()
            user_confirmed = body.get("user_confirmed_model", False)
            explicit_opts = body.get("options")
            unified_cfg = body.get("unified_config")
            for name, value in (("options", explicit_opts), ("unified_config", unified_cfg)):
                if value is not None and not isinstance(value, dict):
                    raise ApiError(f"{name} 必须是 JSON 对象")
            if unified_cfg:
                _validate_unified_config(unified_cfg)
            queue_ids = [str(x) for x in (body.get("queue") or []) if x]
            done_ids = [str(x) for x in (body.get("done") or []) if x]

            catalog_rows = _device_rows()
            known = {row["id"]: row for row in catalog_rows}

            # 实机刷写前永远实时重扫 USB（force_probe=True），绝不复用陈旧缓存；演练模式允许用已注入缓存
            if dry_run:
                devs_now = self.server.get_remembered_flasher_devices()  # type: ignore[attr-defined]
            else:
                devs_now = scan_for_flash()
                self.server.remember_flasher_devices(devs_now)  # type: ignore[attr-defined]

            # 若未显式指定 device_id：仅允许硬件自报唯一核验 (hardware_exact) 或已显式人工确认的 queue_exact
            if not device_id:
                pick_usb = next((d for d in devs_now if d.id == usb_dev_id), None) if usb_dev_id else (devs_now[0] if len(devs_now) == 1 else None)
                if pick_usb is None:
                    raise ApiError("未指定目标机型，且当前未检测到唯一已连接的 USB 设备")
                mres = match_connected_device(
                    pick_usb.to_dict(), catalog_rows, queue_ids=queue_ids, done_ids=done_ids, repo_root=REPO
                )
                can_resolve = bool(
                    mres.get("matched_device_id")
                    and (
                        mres.get("auto_flash_safe")
                        or (mres.get("confidence") == "queue_exact" and user_confirmed)
                    )
                )
                if not can_resolve:
                    raise ApiError(
                        mres.get("reason") or "无法唯一确认设备型号，请人工核对机身型号确认防误刷",
                        status=409,
                        confirmation_required=bool(mres.get("matched_device_id") and mres.get("requires_manual_confirm")),
                        match=mres,
                    )
                device_id = str(mres["matched_device_id"])
                usb_dev_id = pick_usb.id

            if device_id not in known:
                raise ApiError(f"未知设备型号: {device_id}", status=404)

            fetched: list[str] = []
            if not known[device_id]["firmware"]["matches"]:
                if auto_fetch and known[device_id]["firmware"].get("fetchable"):
                    fetch_res = fw_fetcher.fetch_devices([device_id])
                    r = (fetch_res.get("results") or {}).get(device_id) or {}
                    if r.get("ok") and r.get("status") == "downloaded":
                        fetched.append(device_id)
                        self._clear_sim_cache()
                    catalog_rows = _device_rows()
                    known = {row["id"]: row for row in catalog_rows}
                if not known[device_id]["firmware"]["matches"]:
                    raise ApiError(
                        f"{known[device_id]['name']} 原版固件未就绪（请联网自动拉取或在界面上传原版固件）",
                        status=400,
                    )

            mod = _load_device(device_id)
            info = dict(getattr(mod, "DEVICE", {}) or {})
            # 合并统一配置（统一配置作为基底，显式 options 覆盖）
            dev_opts: dict | None = None
            if unified_cfg:
                dev_opts = map_unified_options(info, unified_cfg)
            if explicit_opts:
                dev_opts = {**(dev_opts or {}), **explicit_opts}
            src_path = _resolve(info.get("image", ""))
            src = common.read_file(src_path)
            expected = info.get("sha256")
            if expected and _sha256(src) != expected:
                raise ApiError(f"{device_id} 原版固件 SHA-256 不匹配，已中止刷写")

            src_probe = inspect_firmware(src, filename=os.path.basename(src_path))
            expected_g3_v2: bool | None = (
                bool(src_probe.g3_is_v2_container) if src_probe.protocol == "G3" else None
            )

            if mode == "stock":
                out_bytes = src
                fname = os.path.basename(src_path)
                key_meta = None
                ar_security = None
            else:
                key_val = _parse_key(body.get("key"))
                raw_ar_sec = body.get("ar_secret")
                if not raw_ar_sec and isinstance(unified_cfg, dict):
                    raw_ar_sec = unified_cfg.get("ar_secret")
                ar_secret = antireplay.normalize_ar_secret(raw_ar_sec)
                ar_security = antireplay.classify_ar_secret(ar_secret)
                out_bytes, _, norm_opts = _apply_patch(mod, src, key_val, dev_opts, ar_secret)
                fname, _ = common.format_output_names(info, key_val, norm_opts, ar_security["fingerprint"])
                key_meta = _key_obj(key_val)

            fw = inspect_firmware(out_bytes, filename=fname)
            if not fw.valid:
                raise ApiError("内存中生成的固件校验未通过: " + "；".join(fw.errors))

            # 同步缓存一份 token 以便用户刷完需要打包 V2.0 容器或复刷
            token = self.server.store_flasher_firmware(fw, f"direct:{device_id}:{mode}")  # type: ignore[attr-defined]

            target_dev = _select_flash_target(devs_now, usb_dev_id, fw.protocol)
            if target_dev is None:
                if dry_run:
                    target_dev = DeviceInfo(
                        id="dry-run:0",
                        protocol=fw.protocol,
                        vid=fw.expected_vid or 0x0483,
                        pid=fw.expected_pid or 0x572B,
                        backend="dry_run",
                        path="dry-run://virtual",
                        description=f"虚拟 {fw.protocol} 演练设备 ({known[device_id]['model']})",
                        driver_status="ready",
                        driver_message="模拟演练模式（不触碰真实硬件）",
                        g3_v2=bool(expected_g3_v2) if expected_g3_v2 is not None else fw.g3_is_v2_container,
                        g3_device_id=fw.model_hint if fw.g3_is_v2_container else "",
                    )
                else:
                    raise ApiError(
                        f"已生成 {known[device_id]['model']} ({fw.protocol}) 内存固件，但未检测到已连接的 {fw.protocol} USB 设备。"
                        "请将设备进入升级模式接入电脑后再点一键直刷。",
                        status=400,
                    )

            live_hw_key = target_dev.to_dict().get("hardware_key", "")
            if expected_hw_key and live_hw_key and expected_hw_key != live_hw_key:
                raise ApiError(
                    "检测到当前连接的 USB 设备已变更或重新插拔（硬件指纹不一致），已中止刷写防误刷！请重新核对设备。",
                    status=409,
                )

            # 无论是否显式传入 device_id，始终对照实时硬件自报身份执行防变砖互锁
            live_match = match_connected_device(
                target_dev.to_dict(),
                catalog_rows,
                queue_ids=[device_id],
                done_ids=[],
                repo_root=REPO,
            )
            if not force and target_dev.backend != "dry_run":
                if live_match.get("confidence") == "hardware_mismatch":
                    raise ApiError(
                        live_match.get("reason") or "硬件自报型号与所选目标不匹配，已阻止刷写防变砖！",
                        status=409,
                        match=live_match,
                    )
                if live_match.get("confidence") == "hardware_exact" and live_match.get("matched_device_id") != device_id:
                    raise ApiError(
                        f"型号严重冲突！实际接入的硬件直报为「{live_match.get('matched_model')}」({live_match.get('matched_device_id')})，"
                        f"而你准备刷入的是「{known[device_id]['model']}」({device_id})。已强制拦截防变砖！",
                        status=409,
                        match=live_match,
                    )
                if live_match.get("confidence") == "hardware_ambiguous" and device_id not in (live_match.get("candidates") or []):
                    raise ApiError(
                        f"型号冲突！硬件直报型号不属于所选目标「{known[device_id]['model']}」，已强制拦截防变砖！",
                        status=409,
                        match=live_match,
                    )

            hw_exact_ok = bool(
                live_match.get("hardware_verified")
                and (
                    live_match.get("matched_device_id") == device_id
                    or device_id in (live_match.get("candidates") or [])
                )
            )
            if not dry_run and not hw_exact_ok and not user_confirmed:
                raise ApiError(
                    f"目标「{known[device_id]['model']}」({target_dev.protocol}) 底层协议不上报具体机型与卡口，"
                    "必须人工核对机身型号与卡口完全一致并确认后才允许写入！",
                    status=409,
                    confirmation_required=True,
                    match=live_match,
                    usb_device=target_dev.to_dict(),
                )

            try:
                job = mgr.start_job(
                    fw,
                    target_dev,
                    verify=verify,
                    force=force,
                    dry_run=dry_run,
                    expected_g3_v2=expected_g3_v2,
                )
            except (ValueError, RuntimeError) as exc:
                raise ApiError(str(exc), status=400)
            self._send_json({
                "ok": True,
                "device_id": device_id,
                "usb_hardware_key": live_hw_key,
                "hardware_verified": hw_exact_ok,
                "applied_options": dev_opts or {},
                "token": token,
                "mode": mode,
                "key": key_meta,
                "ar_security": ar_security,
                "fetched": fetched,
                "firmware": fw.to_dict(),
                "job": job.to_dict(),
            })
            return

        raise ApiError("未知刷机接口: %s" % path, status=404)

    def _clear_sim_cache(self):
        mgr = getattr(self.server, "sim_manager", None)
        if mgr is not None:
            mgr.store.clear_cache()

    def _route_delete(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        builds_dir = self.server.builds_dir  # type: ignore[attr-defined]
        if path.startswith("/api/sim/"):
            self._dispatch_sim("DELETE", path, query, None)
            return
        if path.startswith("/api/ble/"):
            self._dispatch_ble("DELETE", path, None)
            return
        if path.startswith("/api/key/presets/"):
            pid = path[len("/api/key/presets/"):].strip()
            self._send_json(api_delete_key_preset(pid, builds_dir))
            return
        raise ApiError("未知接口: %s" % path, status=404)

    def _route_get(self, head: bool = False):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        builds_dir = self.server.builds_dir  # type: ignore[attr-defined]

        if path.startswith("/api/sim/"):
            self._dispatch_sim("GET", path, query, None)
            return
        if path.startswith("/api/ble/"):
            self._dispatch_ble("GET", path, None)
            return
        if path.startswith("/api/usbc/"):
            self._dispatch_usbc("GET", path, None)
            return
        if path.startswith("/api/flasher/"):
            self._dispatch_flasher("GET", path, query)
            return

        if path in ("/readme", "/readme/"):
            self._send_static("readme.html")
            return
        if path in ("/", "/index.html"):
            self._send_static("index.html")
            return
        if path == "/favicon.svg":
            self._send_static("favicon.svg", optional=True)
            return
        if path.startswith("/static/"):
            self._send_static(path[len("/static/"):])
            return
        if path == "/api/readme":
            self._send_json(api_readme((query.get("force") or ["0"])[0] in ("1", "true", "True")))
            return
        if path == "/api/health":
            self._send_json(api_health())
            return
        if path == "/api/update/check":
            self._send_json(api_update_check((query.get("force") or ["0"])[0] in ("1", "true", "True")))
            return
        if path == "/api/app/ping":
            self.server.touch_client_ping()  # type: ignore[attr-defined]
            self._send_json({"ok": True})
            return
        if path == "/api/devices":
            self._send_json({
                "ok": True,
                "devices": _device_rows(),
                "key_rules": _key_rules(),
            })
            return
        if path == "/api/key/presets":
            self._send_json(api_list_key_presets(builds_dir))
            return
        if path == "/api/firmware/status":
            self._send_json(fw_fetcher.get_firmware_status())
            return
        if path == "/api/android-trigger/info":
            import hashlib as _hashlib
            import re as _re
            apk_path = os.path.join(
                REPO, "android_trigger", "out", "GodoxX3FloatingTrigger-debug.apk"
            )
            gradle_path = os.path.join(REPO, "android_trigger", "app", "build.gradle.kts")
            app_version = "3.0.0"
            if os.path.isfile(gradle_path):
                try:
                    with open(gradle_path, "r", encoding="utf-8") as _gfh:
                        gtxt = _gfh.read()
                    m = _re.search(r'versionName\s*=\s*"([^"]+)"', gtxt)
                    if m:
                        app_version = m.group(1)
                except OSError:
                    pass
            exists = os.path.isfile(apk_path)
            size = os.path.getsize(apk_path) if exists else 0
            sha = ""
            if exists:
                h = _hashlib.sha256()
                with open(apk_path, "rb") as fh:
                    h.update(fh.read())
                sha = h.hexdigest()
            self._send_json({
                "ok": True,
                "available": exists,
                "version": app_version,
                "filename": "GodoxX3FloatingTrigger-debug.apk",
                "size": size,
                "sha256": sha,
                "download": "/api/android-trigger/apk",
                "supports": [
                    "X3 / X2T / XProII 全系共 22 款 (Type-C USB HID 亚毫秒直连手机引闪)",
                    "X3 Pro 全系 (BLE 蓝牙直连引闪)",
                    "Godox BLE Mesh / 智云 ZYBL / 斯丹德 SIS & Nor_Photo / 爱图仕 Amaran Mesh / 影器 INKEE 金乌",
                    "Group A-F 绑定 + 闪光同步 + 16 步编程",
                ],
            })
            return
        if path == "/api/android-trigger/apk":
            apk_path = os.path.join(
                REPO, "android_trigger", "out", "GodoxX3FloatingTrigger-debug.apk"
            )
            if not os.path.isfile(apk_path):
                raise ApiError("未找到编译好的 Android 悬浮引闪 APK", status=404)
            with open(apk_path, "rb") as fh:
                data = fh.read()
            self._send_bytes(
                data,
                "application/vnd.android.package-archive",
                200,
                "GodoxX3FloatingTrigger-debug.apk",
            )
            return
        if path == "/api/x3-usb/list":
            import x3_usb_trigger as _x3usb  # noqa: E402
            out_dir = os.path.join(KEYPATCH_DIR, "out", "usb_trigger")
            items = []
            for m, spec in _x3usb.SPECS.items():
                stem = os.path.splitext(os.path.basename(spec.fw_relpath))[0]
                fname = f"{stem}_usb_trigger.bin"
                fpath = os.path.join(out_dir, fname)
                cached = _read_x3_usb_cache(m, fpath)
                items.append({
                    "model": m,
                    "label": m.upper().replace("X3", "X3-"),
                    "filename": fname,
                    "available": cached is not None,
                    "size": len(cached) if cached else 0,
                    "sha256": _sha256(cached) if cached else "",
                    "download": f"/api/x3-usb/download/{quote(m)}",
                })
            self._send_json({
                "ok": True,
                "proto_version": getattr(_x3usb, "USB_PROTO_VER", 1),
                "items": items,
            })
            return
        if path.startswith("/api/x3-usb/download/"):
            import x3_usb_trigger as _x3usb  # noqa: E402
            model = path[len("/api/x3-usb/download/"):].strip().lower()
            spec = _x3usb.SPECS.get(model)
            if spec is None:
                raise ApiError(f"不支持的 X3 型号: {model}", status=404)
            out_dir = os.path.join(KEYPATCH_DIR, "out", "usb_trigger")
            stem = os.path.splitext(os.path.basename(spec.fw_relpath))[0]
            fname = f"{stem}_usb_trigger.bin"
            fpath = os.path.join(out_dir, fname)
            data = _x3_usb_image(model, _resolve(spec.fw_relpath), fpath)
            self._send_bytes(data, "application/octet-stream", 200, fname)
            return
        if path == "/api/builds":
            self._send_json({"ok": True, "builds": api_builds(builds_dir)})
            return
        if path.startswith("/api/builds/"):
            rest = path[len("/api/builds/"):]
            if not rest:
                raise ApiError("缺少 build id", status=404)
            parts = rest.split("/")
            build_id = parts[0]
            if len(parts) == 1:
                build_dir = _safe_build(builds_dir, build_id)
                with open(os.path.join(build_dir, "manifest.json"), "r", encoding="utf-8") as fh:
                    self._send_json(json.load(fh))
                return
            filename = parts[1]
            full, fname = api_build_file(builds_dir, build_id, filename)
            ctype, _ = mimetypes_guess(full)
            with open(full, "rb") as fh:
                data = fh.read()
            self._send_bytes(data, ctype, 200, fname)
            return
        raise ApiError("未知接口: %s" % path, status=404)

    def _route_post(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        builds_dir = self.server.builds_dir  # type: ignore[attr-defined]
        dev = (query.get("device") or [""])[0]

        if path.startswith("/api/sim/"):
            body = self._read_json()
            self._dispatch_sim("POST", path, query, body)
            return
        if path.startswith("/api/ble/"):
            body = self._read_json()
            self._dispatch_ble("POST", path, body)
            return
        if path.startswith("/api/usbc/"):
            body = self._read_json()
            self._dispatch_usbc("POST", path, body)
            return
        if path.startswith("/api/flasher/"):
            self._dispatch_flasher("POST", path, query)
            return

        if path == "/api/update/install-content":
            self._read_body()
            self._send_json(api_update_install_content())
            return
        if path == "/api/update/install-core":
            self._read_body()
            self._send_json(api_update_install_core())
            return
        if path == "/api/update/restart":
            self._read_body()
            self._send_json(api_update_restart())
            return
        if path == "/api/app/bye":
            self._read_body()
            self.server.mark_client_bye()  # type: ignore[attr-defined]
            self._send_json({"ok": True})
            return
        if path == "/api/key/validate":
            body = self._read_json()
            key = _parse_key(body.get("text"), strict=True)
            self._send_json({"ok": True, "key": _key_obj(key)})
            return
        if path == "/api/key/random":
            self._read_body()
            key = common.random_key()
            ar_sec = antireplay.generate_ar_secret()
            self._send_json({
                "ok": True,
                "key": _key_obj(key),
                "ar_secret": ar_sec,
                "ar_security": antireplay.classify_ar_secret(ar_sec),
            })
            return
        if path == "/api/key/random-ar":
            self._read_body()
            ar_sec = antireplay.generate_ar_secret()
            self._send_json({
                "ok": True,
                "ar_secret": ar_sec,
                "ar_security": antireplay.classify_ar_secret(ar_sec),
            })
            return
        if path == "/api/key/derive":
            body = self._read_json()
            passphrase = (body.get("passphrase") or "").strip()
            if not passphrase:
                raise ApiError("口令不能为空")
            key = common.derive_key(passphrase)
            payload = {"ok": True, "key": _key_obj(key)}
            self._send_json(payload)
            return
        if path == "/api/key/presets":
            body = self._read_json()
            self._send_json(api_save_key_preset(body, builds_dir))
            return
        if path == "/api/firmware/fetch":
            body = self._read_json()
            targets = body.get("devices", "missing")
            if targets is None:
                targets = "missing"
            if targets not in ("missing", "all"):
                if not isinstance(targets, list) or not targets:
                    raise ApiError("devices 必须是设备 ID 列表、\"missing\" 或 \"all\"", status=400)
            force = bool(body.get("force", False))
            raw_cf = body.get("crawl_fallback", True)
            crawl_fallback = True if raw_cf is None else bool(raw_cf)
            try:
                result = fw_fetcher.fetch_devices(
                    targets,
                    force=force,
                    crawl_fallback=crawl_fallback,
                )
            except ValueError as exc:
                raise ApiError(str(exc), status=400)
            if result.get("downloaded", 0) > 0:
                self._clear_sim_cache()
            self._send_json(result)
            return
        if path == "/api/firmware/upload":
            body = self._read_body()
            filename = self.headers.get("X-Filename", "")
            res = api_upload(dev, body, filename)
            self._clear_sim_cache()
            self._send_json(res)
            return
        if path == "/api/generate":
            body = self._read_json()
            build = api_generate(body, builds_dir)
            fetched = build.get("fetched") or []
            if fetched:
                self._clear_sim_cache()
            self._send_json({"ok": True, "build": build, "fetched": fetched})
            return
        raise ApiError("未知接口: %s" % path, status=404)

    def _send_static(self, relpath: str, optional: bool = False):
        relpath = relpath.lstrip("/")
        full = os.path.normpath(os.path.join(STATIC_DIR, relpath))
        if not full.startswith(os.path.normpath(STATIC_DIR) + os.sep) and full != os.path.normpath(STATIC_DIR):
            raise ApiError("非法路径", status=404)
        if not os.path.isfile(full):
            if optional:
                self._send_bytes(b"", "image/svg+xml", 204)
                return
            raise ApiError("资源不存在: %s" % relpath, status=404)
        ctype, _ = mimetypes_guess(full)
        with open(full, "rb") as fh:
            data = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)


def mimetypes_guess(path: str) -> tuple[str, str]:
    import mimetypes
    ctype, enc = mimetypes.guess_type(path)
    if ctype is None:
        ext = os.path.splitext(path)[1].lower()
        ctype = {
            ".bin": "application/octet-stream",
            ".zip": "application/zip",
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml",
            ".html": "text/html; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".png": "image/png",
            ".ico": "image/x-icon",
        }.get(ext, "application/octet-stream")
    return ctype, enc or ""


class StudioHTTPServer(ThreadingHTTPServer):
    """带惰性初始化 sim_manager / ble_manager / usbc_manager 的本地服务实例。"""

    def __init__(self, server_address, handler_cls, builds_dir: str):
        self.builds_dir = builds_dir
        self._sim_lock = threading.Lock()
        self._sim_manager = None
        self._bridge_lock = threading.Lock()
        self._ble_manager = None
        self._usbc_manager = None
        self._flasher_lock = threading.Lock()
        self._flasher_manager = None
        self._flasher_fw_cache = {}
        self._flasher_devices_cache = []
        self._desktop_started_at = time.monotonic()
        self._last_client_ping = 0.0
        self._client_bye_at = 0.0
        super().__init__(server_address, handler_cls)

    def touch_client_ping(self) -> None:
        self._last_client_ping = time.monotonic()
        self._client_bye_at = 0.0

    def mark_client_bye(self) -> None:
        self._client_bye_at = time.monotonic()

    @property
    def sim_manager(self):
        return self._sim_manager

    @property
    def ble_manager(self):
        return self._ble_manager

    @property
    def usbc_manager(self):
        return self._usbc_manager

    def get_sim_manager(self):
        if self._sim_manager is None:
            with self._sim_lock:
                if self._sim_manager is None:
                    if HERE not in sys.path:
                        sys.path.insert(0, HERE)
                    from sim.manager import StudioSimManager  # noqa: E402
                    self._sim_manager = StudioSimManager()
        return self._sim_manager

    def get_ble_manager(self):
        if self._ble_manager is None:
            with self._bridge_lock:
                if self._ble_manager is None:
                    if HERE not in sys.path:
                        sys.path.insert(0, HERE)
                    from ble_usbc_bridge import BleLightManager  # noqa: E402
                    self._ble_manager = BleLightManager()
        return self._ble_manager

    def get_usbc_manager(self):
        if self._usbc_manager is None:
            with self._bridge_lock:
                if self._usbc_manager is None:
                    if HERE not in sys.path:
                        sys.path.insert(0, HERE)
                    from ble_usbc_bridge import UsbCTriggerManager  # noqa: E402
                    self._usbc_manager = UsbCTriggerManager()
        return self._usbc_manager

    def get_flasher_manager(self):
        if self._flasher_manager is None:
            with self._flasher_lock:
                if self._flasher_manager is None:
                    if REPO not in sys.path:
                        sys.path.insert(0, REPO)
                    from flasher.engine import FlasherManager  # noqa: E402
                    self._flasher_manager = FlasherManager()
        return self._flasher_manager

    def store_flasher_firmware(self, fw, source_label: str) -> str:
        import uuid as _uuid
        token = _uuid.uuid4().hex[:14]
        with self._flasher_lock:
            self._flasher_fw_cache[token] = (time.time(), source_label, fw)
            if len(self._flasher_fw_cache) > 8:
                oldest = sorted(self._flasher_fw_cache.items(), key=lambda kv: kv[1][0])[:-8]
                for k, _ in oldest:
                    self._flasher_fw_cache.pop(k, None)
        return token

    def get_flasher_firmware(self, token: str):
        with self._flasher_lock:
            hit = self._flasher_fw_cache.get(token)
            return hit[2] if hit else None

    def remember_flasher_devices(self, devices: list) -> None:
        with self._flasher_lock:
            self._flasher_devices_cache = list(devices)

    def get_remembered_flasher_devices(self) -> list:
        with self._flasher_lock:
            return list(self._flasher_devices_cache)

    def server_close(self):
        usbc = self._usbc_manager
        self._usbc_manager = None
        if usbc is not None:
            try:
                usbc.close()
            except Exception:  # noqa: BLE001
                pass
        ble = self._ble_manager
        self._ble_manager = None
        if ble is not None:
            try:
                ble.close()
            except Exception:  # noqa: BLE001
                pass
        mgr = self._sim_manager
        self._sim_manager = None
        if mgr is not None:
            try:
                mgr.close()
            except Exception:  # noqa: BLE001
                pass
        super().server_close()


def make_server(host: str = "127.0.0.1", port: int = 18780,
                builds_dir: str | None = None) -> ThreadingHTTPServer:
    builds_dir = os.path.abspath(builds_dir or DEFAULT_BUILDS_DIR)
    os.makedirs(builds_dir, exist_ok=True)
    httpd = StudioHTTPServer((host, port), Handler, builds_dir)
    httpd.daemon_threads = True
    return httpd


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Godox 密钥工坊本地服务")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认仅本机）")
    parser.add_argument("--port", type=int, default=18780, help="监听端口")
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    parser.add_argument("--builds-dir", default=DEFAULT_BUILDS_DIR, help="生成物目录")
    args = parser.parse_args(argv)

    try:
        httpd = make_server(args.host, args.port, args.builds_dir)
    except OSError as exc:
        print("[studio] 无法监听 %s:%s —— %s" % (args.host, args.port, exc), file=sys.stderr)
        print("[studio] 端口可能被占用，换一个：--port 18781", file=sys.stderr)
        return 1

    host, port = httpd.server_address[0], httpd.server_address[1]
    url = "http://%s:%d/" % (host, port)
    devices = _device_rows()
    ready = sum(1 for d in devices if d["firmware"]["matches"])
    print("=" * 62)
    print("  密钥工坊 / Godox Key Studio  v" + VERSION)
    print("=" * 62)
    print("  地址     : %s" % url)
    print("  设备     : %d 台（原版固件就绪 %d 台）" % (len(devices), ready))
    print("  生成目录 : %s" % httpd.builds_dir)
    print("  停止     : Ctrl+C")
    missing = [r for r in devices if not r["firmware"]["matches"]]
    if missing:
        print("-" * 62)
        print("  待补齐固件 (%d 台，可在网页一键拉取官方固件):" % len(missing))
        for row in missing[:10]:
            state = "缺失" if not row["firmware"]["present"] else "sha256 不匹配"
            print("  - %-12s %-26s %s" % (row["id"], row["name"], state))
        if len(missing) > 10:
            print("  ... 其余 %d 台请在网页端查看" % (len(missing) - 10))
    print("=" * 62)

    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[studio] 正在停止 ...")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
