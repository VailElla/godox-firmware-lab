#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""studio/ble_usbc_bridge.py — 多品牌蓝牙常亮灯连接管理 & Type-C 手机直连引闪桥接引擎。

纯 Python 3.11 标准库实现（可选探测 ``bleak`` / ``pyserial``，缺失时无缝运行真实协议编码仿真模式，绝不崩溃）：
- 直接复用仓库内 ``ble_bridge/protocols/`` 已验证协议编码器：
  * ``godox_24g``    : 神牛 2.4G 原生常亮灯 (``[0xA9, grp, 0xD3/D6/D1/D8]``，16 分组 A..F/0..9/ALL)
  * ``godox_mesh``   : 神牛 BLE Mesh (GATT Proxy ``0x1828/0x2ADD`` + ADV ``0x2A`` + V3 ``0xF7`` 硬件单次闪光)
  * ``zhiyun_zybl``  : 智云 ZYBL (GATT ``0xFEE9``, PL103/X100/M20C/G60, 19B ``0x1001`` 脉冲闪光)
  * ``sidande_sis``  : 斯丹德 SIS (GATT ``0xA002/C304/C305``, ``55 AA`` + CRC-16/MODBUS LE)
  * ``sidande_nor``  : 斯丹德 Nor_Photo (GATT ``6E400001/6E400002``, 6B XOR 帧)
- 导出 ``BRAND_CATALOG``、``GROUP_COLORS``、``POSITIONS`` 元数据；
- 提供线程安全的 ``BleLightManager`` 与 ``UsbCTriggerManager``，以及 HTTP 路由处理函数。
"""
from __future__ import annotations

import asyncio
import importlib.util
import re
import sys
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
_MEIPASS = getattr(sys, "_MEIPASS", None)
_CANDIDATE_ROOTS = [Path(_MEIPASS)] if _MEIPASS else []
_CANDIDATE_ROOTS.extend([REPO_ROOT, HERE])
BLE_BRIDGE_DIR = next((r / "ble_bridge" for r in _CANDIDATE_ROOTS if (r / "ble_bridge").is_dir()), REPO_ROOT / "ble_bridge")
KEYPATCH_DIR = next((r / "keypatch" for r in _CANDIDATE_ROOTS if (r / "keypatch").is_dir()), REPO_ROOT / "keypatch")

for _p in (BLE_BRIDGE_DIR, KEYPATCH_DIR):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from protocols import amaran_mesh, godox_mesh, inkee_gc, sidande_sis, x3pro_uart, zhiyun_zybl  # noqa: E402
from protocols.x3pro_uart import (  # noqa: E402
    B0GlobalConfig,
    B2RealtimeHsiFxFlash,
    B5FlashSyncConfig,
    B8EventFlashPulse,
    BrandMask,
    EngineEnableFlags,
    FlashSyncFlags,
    FlashSyncMode,
    cct_100k_to_kelvin,
    decode_frame as x3pro_decode_frame,
    kelvin_to_cct_100k,
    ms_to_ticks,
)

# --------------------------------------------------------------------------- #
# 异常与基础校验
# --------------------------------------------------------------------------- #
_SAFE_ID_RE = re.compile(r"^[0-9A-Za-z_.:-]{1,64}$")


class BridgeError(Exception):
    """带 HTTP 状态码的 BLE / Type-C 桥接业务错误。"""

    def __init__(self, message: str, status: int = 400, **extra: Any) -> None:
        super().__init__(message)
        self.status = status
        self.extra = extra


def has_bleak() -> bool:
    """探测可选依赖 bleak 是否已安装。"""
    try:
        return importlib.util.find_spec("bleak") is not None
    except Exception:  # noqa: BLE001
        return False


def has_pyserial() -> bool:
    """探测可选依赖 pyserial 是否已安装。"""
    try:
        return importlib.util.find_spec("serial") is not None
    except Exception:  # noqa: BLE001
        return False


def _now_ms() -> int:
    return round(time.time() * 1000)


# --------------------------------------------------------------------------- #
# 公开元数据：BRAND_CATALOG / GROUP_COLORS / POSITIONS
# --------------------------------------------------------------------------- #
BRAND_CATALOG: dict[str, dict[str, Any]] = {
    "godox_24g": {
        "id": "godox_24g",
        "label": "神牛 2.4G 原生常亮灯",
        "short_label": "Godox 2.4G",
        "vendor": "Godox",
        "protocol": "GODOX_24G_A9",
        "transport": "RF_24G_0xA9",
        "default_transport": "x3pro_bridge",
        "brand_mask": int(BrandMask.GODOX_24G),
        "frame_format": "[0xA9, grp, 0xD3/D6/D1/D8, val]",
        "gatt_service": None,
        "gatt_write": None,
        "gatt_notify": None,
        "cct_min": 1800,
        "cct_max": 10000,
        "supports_hsi": False,
        "supports_fx": False,
        "supports_flash_pulse": True,
        "groups_supported": ["A", "B", "C", "D", "E", "F", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "ALL"],
        "models": ["SL60IIBi", "SL150IIBi", "VL150II", "UL150II", "LA150Bi"],
        "default_name": "Godox SL60IIBi (2.4G)",
        "description": "神牛 2.4G 原生常亮灯协议 ([0xA9, grp, 0xD3/D6/D1/D8])，支持 A..F / 0..9 / ALL 全 16 分组控制与闪光同步压暗。",
    },
    "godox_mesh": {
        "id": "godox_mesh",
        "label": "神牛 BLE Mesh 常亮灯",
        "short_label": "Godox Mesh",
        "vendor": "Godox",
        "protocol": "SIG_MESH_VENDOR_0211",
        "transport": "MESH_PROXY_0x2ADD",
        "default_transport": "gateway_ble",
        "brand_mask": int(BrandMask.GODOX_MESH),
        "frame_format": "Mesh Proxy 0x1828/0x2ADD + ADV 0x2A + V3 0xF7 (AES-CCM + CRC8)",
        "gatt_service": godox_mesh.GODOX_MESH_PROXY_SERVICE,
        "gatt_write": godox_mesh.GODOX_MESH_PROXY_DATA_IN,
        "gatt_notify": godox_mesh.GODOX_MESH_PROXY_DATA_OUT,
        "adv_local_name": godox_mesh.GODOX_ADV_LOCAL_NAME,
        "vendor_model": "0x0211:0x0000",
        "opcode_req": "0x0211F0",
        "cct_min": 1800,
        "cct_max": 10000,
        "supports_hsi": True,
        "supports_fx": True,
        "supports_flash_pulse": True,
        "models": ["UL60Bi", "TP2R", "TL60", "SZ150R", "LD150RS", "M600Bi"],
        "default_name": "Godox UL60Bi (Mesh)",
        "description": "神牛 SIG Mesh 常亮灯，GATT Proxy 0x1828/0x2ADD + ADV Bearer 0x2A 无连接广播，支持 V3 0xF7 硬件单次闪光。",
    },
    "zhiyun_zybl": {
        "id": "zhiyun_zybl",
        "label": "智云 Zhiyun ZYBL",
        "short_label": "Zhiyun ZYBL",
        "vendor": "Zhiyun",
        "protocol": "ZYBL_243C",
        "transport": "GATT_0xFEE9",
        "default_transport": "gateway_ble",
        "brand_mask": int(BrandMask.ZHIYUN_ZYBL),
        "frame_format": "[24 3C][len:u16le][msg][seq][cmd][payload][CRC16-XMODEM]",
        "gatt_service": zhiyun_zybl.ZHIYUN_SERVICE_UUID,
        "gatt_write": zhiyun_zybl.ZHIYUN_WRITE_UUID,
        "gatt_notify": zhiyun_zybl.ZHIYUN_NOTIFY_UUID,
        "profiles": ["PL103_G60", "X100", "M20C", "MESH_SDK"],
        "cct_min": 2500,
        "cct_max": 10000,
        "supports_hsi": True,
        "supports_fx": True,
        "supports_flash_pulse": True,
        "models": ["MOLUS G60 (PL103)", "MOLUS X100", "FIVERAY M20C", "MOLUS X60RGB"],
        "default_name": "Zhiyun MOLUS G60",
        "description": "智云 ZYBL 协议 (GATT 0xFEE9)，支持 PL103 / X100 / M20C / G60 Profile 与 19B 0x1001 极速亮度脉冲闪光。",
    },
    "sidande_sis": {
        "id": "sidande_sis",
        "label": "斯丹德 Sidande SIS",
        "short_label": "Sidande SIS",
        "vendor": "Sidande",
        "protocol": "SIDANDE_SIS_55AA",
        "transport": "GATT_0xC304",
        "default_transport": "gateway_ble",
        "brand_mask": int(BrandMask.SIDANDE_SIS),
        "frame_format": "[55 AA][03][cmd][len:u16be][payload][CRC16-MODBUS LE]",
        "gatt_service": sidande_sis.SIS_SERVICE_UUID,
        "gatt_write": sidande_sis.SIS_WRITE_CHAR_UUID,
        "gatt_notify": sidande_sis.SIS_NOTIFY_CHAR_UUID,
        "cct_min": 2500,
        "cct_max": 9900,
        "supports_hsi": True,
        "supports_fx": True,
        "supports_flash_pulse": True,
        "models": ["Sidande RGB-Pro (SIS)", "FS/LCP", "FS/L8H", "PHOTOOLEX RGB"],
        "default_name": "Sidande RGB-Pro (SIS)",
        "description": "斯丹德 SIS 新协议 (GATT 0xA002/C304/C305)，55 AA + Modbus-CRC16，支持瞬态亮度脉冲闪光与全彩/频闪。",
    },
    "sidande_nor": {
        "id": "sidande_nor",
        "label": "斯丹德 Nor_Photo",
        "short_label": "Sidande Nor",
        "vendor": "Sidande",
        "protocol": "NOR_PHOTO_6B_XOR",
        "transport": "GATT_NUS_6E400002",
        "default_transport": "gateway_ble",
        "brand_mask": int(BrandMask.SIDANDE_NOR_PHOTO),
        "frame_format": "[Cmd:1B][Value:u32le][XOR:1B]",
        "gatt_service": sidande_sis.NOR_SERVICE_UUID,
        "gatt_write": sidande_sis.NOR_WRITE_CHAR_UUID,
        "gatt_notify": sidande_sis.NOR_NOTIFY_CHAR_UUID,
        "cct_min": 2500,
        "cct_max": 9900,
        "supports_hsi": True,
        "supports_fx": True,
        "supports_flash_pulse": True,
        "models": ["Nor_Photo_COB", "Nor_Photo_CCT", "Nor_Photo_FULL"],
        "default_name": "Sidande Nor_Photo RGB",
        "description": "斯丹德 Nor_Photo 旧协议 (Nordic UART 6E400001/6E400002)，6 字节小端定长帧 + XOR 校验。",
    },
    "amaran_mesh": {
        "id": "amaran_mesh",
        "label": "爱图仕 / Amaran Mesh (Pano 60c)",
        "short_label": "Amaran Mesh",
        "vendor": "Amaran",
        "protocol": "TELINK_SIG_MESH_0x26",
        "transport": "MESH_PROXY_0x2ADD",
        "default_transport": "gateway_ble",
        "brand_mask": int(BrandMask.AMARAN_MESH),
        "frame_format": "Mesh Proxy 0x1828/0x2ADD + ADV 0x2A + Telink Opcode 0x26 (10B, AES-CCM)",
        "gatt_service": amaran_mesh.AMARAN_MESH_PROXY_SERVICE,
        "gatt_write": amaran_mesh.AMARAN_MESH_PROXY_DATA_IN,
        "gatt_notify": amaran_mesh.AMARAN_MESH_PROXY_DATA_OUT,
        "cct_min": amaran_mesh.PANO60C_CCT_MIN,
        "cct_max": amaran_mesh.PANO60C_CCT_MAX,
        "supports_hsi": True,
        "supports_fx": False,
        "supports_flash_pulse": True,
        "requires_mesh_keys": True,
        "models": ["amaran Pano 60c", "amaran Pano 120c", "amaran 150c / 300c", "amaran 60x / 200x", "amaran T2c / T4c", "amaran Ace 25c"],
        "default_name": "amaran Pano 60c",
        "description": "爱图仕 / Amaran Sidus Link Telink BLE SIG Mesh 协议（GATT Proxy 0x1828/0x2ADD，Telink Opcode 0x26 单包控 CCT 2300–10000K / G-M / HSI 全彩 / 闪光同步脉冲；支持从本机 Amaran Desktop amaran.db 一键读取 Mesh 密钥与节点地址）。",
    },
    "inkee_gc": {
        "id": "inkee_gc",
        "label": "影器 / INKEE 金乌系列 (BLE 广播)",
        "short_label": "INKEE 影器",
        "vendor": "INKEE",
        "protocol": "INKEE_GC_BLE_ADV_004E",
        "transport": "BLE_ADV_0xFF_004E",
        "default_transport": "x3pro_bridge",
        "brand_mask": int(BrandMask.INKEE_GC),
        "frame_format": "BLE ADV AD=0xFF CompanyID=0x004E + [7F 6D 3F 65][seq][05][uuid:3B][grp][cmd][d0..d4] (20B 无连接广播)",
        "gatt_service": None,
        "gatt_write": None,
        "gatt_notify": None,
        "manufacturer_id": inkee_gc.INKEE_MANUFACTURER_ID,
        "cct_min": inkee_gc.INKEE_CCT_MIN,
        "cct_max": inkee_gc.INKEE_CCT_MAX,
        "supports_hsi": True,
        "supports_fx": True,
        "supports_flash_pulse": True,
        "models": ["GC60", "GC60 Bi", "GC150", "GC30", "GCA30C", "GCA20U", "GCA12", "CC700"],
        "default_name": "INKEE Gold Crow GC60",
        "description": "影器 INKEE Gold Crow 金乌/充气棒灯无连接 BLE 广播协议（AD 0xFF, Company ID 0x004E, 16B 载荷：开机 10s 内 0x10 配对，支持开关 0x41/0x42、0–150% 超频亮度 0x43、2700–6500K 色温 0x46、HSI 0x4A、FX 0xA0/0xB0、Turbo 0xA1 与 HYBRID 闪光同步脉冲）。",
    },
}

_BRAND_ALIASES: dict[str, str] = {
    "godox_24g": "godox_24g",
    "godox_mesh": "godox_mesh",
    "zhiyun_zybl": "zhiyun_zybl",
    "zhiyun": "zhiyun_zybl",
    "sidande_sis": "sidande_sis",
    "sidande": "sidande_sis",
    "sidande_nor": "sidande_nor",
    "nor_photo": "sidande_nor",
    "sidande_nor_photo": "sidande_nor",
    "amaran_mesh": "amaran_mesh",
    "amaran": "amaran_mesh",
    "pano60c": "amaran_mesh",
    "pano 60c": "amaran_mesh",
    "aputure": "amaran_mesh",
    "sidus": "amaran_mesh",
    "inkee_gc": "inkee_gc",
    "inkee": "inkee_gc",
    "goldcrow": "inkee_gc",
    "gold crow": "inkee_gc",
    "gc60": "inkee_gc",
    "gc150": "inkee_gc",
    "gcsync": "inkee_gc",
    "影器": "inkee_gc",
}

# 标准神牛 16 分组识别色表（A..F / 0..9 / ALL）
GROUP_COLORS: dict[str, str] = {
    "A": "#EF4444",
    "B": "#22C55E",
    "C": "#3B82F6",
    "D": "#EAB308",
    "E": "#A855F7",
    "F": "#06B6D4",
    "0": "#F97316",
    "1": "#EC4899",
    "2": "#14B8A6",
    "3": "#84CC16",
    "4": "#6366F1",
    "5": "#F43F5E",
    "6": "#0EA5E9",
    "7": "#D946EF",
    "8": "#10B981",
    "9": "#F59E0B",
    "ALL": "#94A3B8",
}

POSITIONS: list[dict[str, str]] = [
    {"id": "key", "label": "主灯", "en": "Key Light", "short": "KEY"},
    {"id": "fill", "label": "辅灯", "en": "Fill Light", "short": "FILL"},
    {"id": "rim", "label": "轮廓灯", "en": "Rim Light", "short": "RIM"},
    {"id": "bg", "label": "背景灯", "en": "Background Light", "short": "BG"},
    {"id": "hair", "label": "发丝灯", "en": "Hair Light", "short": "HAIR"},
    {"id": "top", "label": "顶灯", "en": "Top Light", "short": "TOP"},
    {"id": "custom", "label": "自定义", "en": "Custom", "short": "CUSTOM"},
]

_POSITION_BY_ID: dict[str, dict[str, str]] = {p["id"]: p for p in POSITIONS}
_VALID_TRANSPORTS = ("web_ble", "gateway_ble", "x3pro_bridge", "sim")

# --------------------------------------------------------------------------- #
# 通用规范化与神牛 2.4G / X3Pro / 品牌编码器
# --------------------------------------------------------------------------- #
_FIRE_CMD_MAP: dict[str, tuple[int, str]] = {
    "test_fire": (0x09, "test_fire"),
    "test": (0x09, "test_fire"),
    "shutter_fire": (0x19, "shutter_fire"),
    "shutter": (0x19, "shutter_fire"),
    "hss_fire": (0x1A, "hss_fire"),
    "hss": (0x1A, "hss_fire"),
    "preflash": (0x21, "preflash"),
    "multi_fire": (0x29, "multi_fire"),
    "multi": (0x29, "multi_fire"),
}

_GODOX_DEFAULT_NET_KEY = bytes.fromhex("bc6bf99f840f9ca379562468a110d2a9")
_GODOX_DEFAULT_APP_KEY = bytes.fromhex("9f360e3d7d27a7e9aa56ab7342f1e3e4")
_GODOX_DEFAULT_IV_INDEX = 0
_GODOX_DEFAULT_SRC = 0x00F0
_GODOX_DEFAULT_DST = 0xC001

_ZHIYUN_PROFILES = {
    "PL103": zhiyun_zybl.PROFILE_PL103_G60,
    "PL103_G60": zhiyun_zybl.PROFILE_PL103_G60,
    "G60": zhiyun_zybl.PROFILE_PL103_G60,
    "X100": zhiyun_zybl.PROFILE_X100,
    "M20C": zhiyun_zybl.PROFILE_M20C,
    "MESH_SDK": zhiyun_zybl.PROFILE_MESH_SDK,
}


def normalize_brand(brand: Any) -> str:
    raw = str(brand or "").strip().lower()
    mapped = _BRAND_ALIASES.get(raw)
    if not mapped:
        raise BridgeError(
            f"不支持的常亮灯品牌: {brand!r}（可选: {', '.join(BRAND_CATALOG.keys())}）",
            status=400,
        )
    return mapped


def normalize_group(group: Any, default: str = "A") -> str:
    if group is None or str(group).strip() == "":
        return default
    g = str(group).strip().upper()
    if g == "*":
        g = "ALL"
    if g not in GROUP_COLORS:
        raise BridgeError(
            f"不支持的分组: {group!r}（支持 A..F / 0..9 / ALL）",
            status=400,
        )
    return g


def encode_24g_group_byte(group: str) -> int:
    """将 16 分组名编码为神牛 2.4G / X3 Pro 组号字节：0..9->0x00..0x09, A..F->0x0A..0x0F, ALL->0x50。"""
    g = normalize_group(group, default="ALL")
    if g == "ALL":
        return 0x50
    if g.isdigit():
        return int(g)
    return 0x0A + (ord(g) - ord("A"))


def normalize_position(position: Any, default: str = "key") -> tuple[str, str]:
    pos = str(position or default).strip().lower()
    if pos not in _POSITION_BY_ID:
        raise BridgeError(
            f"不支持的布光机位: {position!r}（可选: {', '.join(_POSITION_BY_ID.keys())}）",
            status=400,
        )
    return pos, _POSITION_BY_ID[pos]["label"]


def normalize_transport(transport: Any, brand: str) -> str:
    if transport is None or str(transport).strip() == "":
        return BRAND_CATALOG[brand]["default_transport"]
    t = str(transport).strip().lower()
    if t not in _VALID_TRANSPORTS:
        raise BridgeError(
            f"不支持的传输方式: {transport!r}（可选: {', '.join(_VALID_TRANSPORTS)}）",
            status=400,
        )
    return t


def resolve_fire_cmd(fire_cmd: Any) -> tuple[int, str]:
    if isinstance(fire_cmd, int) and not isinstance(fire_cmd, bool):
        code = fire_cmd & 0xFF
        return code, f"cmd_0x{code:02X}"
    key = str(fire_cmd or "shutter_fire").strip().lower()
    if key in _FIRE_CMD_MAP:
        return _FIRE_CMD_MAP[key]
    if key.startswith("0x"):
        try:
            code = int(key, 16) & 0xFF
            return code, f"cmd_0x{code:02X}"
        except ValueError:
            pass
    raise BridgeError(f"不支持的引闪命令: {fire_cmd!r}", status=400)


def _clamp_int(val: Any, lo: int, hi: int, name: str) -> int:
    try:
        iv = int(round(float(val)))
    except (TypeError, ValueError) as exc:
        raise BridgeError(f"{name} 必须是数字: {val!r}", status=400) from exc
    return max(lo, min(hi, iv))


def _resolve_zhiyun_profile(name: str, profile_hint: str | None) -> zhiyun_zybl.ZhiyunProfile:
    if profile_hint:
        key = str(profile_hint).strip().upper()
        if key in _ZHIYUN_PROFILES:
            return _ZHIYUN_PROFILES[key]
    upper_name = (name or "").upper()
    if "X100" in upper_name:
        return zhiyun_zybl.PROFILE_X100
    if "M20C" in upper_name or "PLM103" in upper_name:
        return zhiyun_zybl.PROFILE_M20C
    return zhiyun_zybl.PROFILE_PL103_G60


def _validate_safe_id(raw_id: Any, *, field_name: str = "id") -> str:
    sid = str(raw_id or "").strip()
    if not sid or ".." in sid or not _SAFE_ID_RE.match(sid):
        raise BridgeError(f"非法的 {field_name}: {raw_id!r}", status=400)
    return sid


def _encode_godox_24g_frame(group_byte: int, prop_key: int, prop_val: int) -> bytes:
    return bytes([0xA9, group_byte & 0xFF, prop_key & 0xFF, prop_val & 0xFF])


# --------------------------------------------------------------------------- #
# 灯具实体与多品牌编码
# --------------------------------------------------------------------------- #
@dataclass
class BleLightNode:
    id: str
    name: str
    address: str
    brand: str
    group: str = "A"
    position: str = "key"
    on: bool = True
    dim: int = 80
    saved_dim: int = 80
    cct: int = 5600
    flash_mode: bool = False
    pulse_ms: int = 180
    transport: str = "sim"
    connected: bool = True
    mode: str = "CCT"
    hue: int = 0
    sat: int = 100
    profile: str | None = None
    is_lcp: bool = False
    pulse_count: int = 0
    last_pulse_ts: int = 0
    last_frame_hex: str = ""
    godox_seq: int = 0x0100
    zhiyun_seq: int = 1
    amaran_seq: int = 0x00C00000
    inkee_seq: int = 1
    inkee_uuid: str = "123456"
    inkee_group_id: int = 1
    fx_id: int = 1
    fx_speed: int = 50
    gm: int = 0
    mesh_net_key: str = ""
    mesh_app_key: str = ""
    mesh_dst: int = amaran_mesh.AMARAN_GROUP_ALL
    mesh_iv_index: int = 0
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False, compare=False)

    def live_dim(self) -> int:
        if not self.on or self.flash_mode:
            return 0
        return max(0, min(100, int(self.dim)))

    def next_godox_seq(self, count: int = 1) -> int:
        s = self.godox_seq
        self.godox_seq = (self.godox_seq + max(1, count)) & 0xFFFFFF
        return s

    def next_zhiyun_seq(self) -> int:
        s = self.zhiyun_seq
        self.zhiyun_seq = (self.zhiyun_seq + 1) & 0xFFFF
        return s

    def next_amaran_seq(self, count: int = 1) -> int:
        s = self.amaran_seq
        self.amaran_seq = (self.amaran_seq + max(1, count)) & 0xFFFFFF
        return s

    def next_inkee_seq(self) -> int:
        s = self.inkee_seq
        self.inkee_seq = (self.inkee_seq + 1) & 0xFF
        return s

    def resolve_inkee_uuid(self) -> bytes:
        try:
            return inkee_gc.normalize_uuid(self.inkee_uuid)
        except ValueError:
            return inkee_gc.INKEE_DEFAULT_UUID

    def resolve_amaran_keys(self) -> tuple[bytes, bytes, bool]:
        """返回 (net_key_16b, app_key_16b, is_custom_keys)。"""
        try:
            nk = bytes.fromhex(self.mesh_net_key.strip()) if self.mesh_net_key else b""
            ak = bytes.fromhex(self.mesh_app_key.strip()) if self.mesh_app_key else b""
            if len(nk) == 16 and len(ak) == 16:
                return nk, ak, True
        except ValueError:
            pass
        return amaran_mesh.AMARAN_DEMO_NET_KEY, amaran_mesh.AMARAN_DEMO_APP_KEY, False

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            bmeta = BRAND_CATALOG[self.brand]
            _, pos_label = normalize_position(self.position)
            return {
                "id": self.id,
                "name": self.name,
                "address": self.address,
                "brand": self.brand,
                "brand_label": bmeta["label"],
                "group": self.group,
                "group_color": GROUP_COLORS[self.group],
                "position": self.position,
                "position_label": pos_label,
                "on": self.on,
                "dim": self.dim,
                "saved_dim": self.saved_dim,
                "live_dim": self.live_dim(),
                "cct": self.cct,
                "flash_mode": self.flash_mode,
                "pulse_ms": self.pulse_ms,
                "transport": self.transport,
                "connected": self.connected,
                "mode": self.mode,
                "hue": self.hue,
                "sat": self.sat,
                "gm": self.gm,
                "mesh_dst": f"0x{self.mesh_dst:04X}",
                "mesh_iv_index": self.mesh_iv_index,
                "mesh_keys_configured": self.resolve_amaran_keys()[2],
                "inkee_uuid": self.resolve_inkee_uuid().hex().upper(),
                "inkee_group_id": self.inkee_group_id,
                "fx_id": self.fx_id,
                "fx_speed": self.fx_speed,
                "profile": self.profile,
                "is_lcp": self.is_lcp,
                "pulse_count": self.pulse_count,
                "last_pulse_ts": self.last_pulse_ts,
                "last_frame_hex": self.last_frame_hex,
            }


def _pack_godox_mesh_packets(light: BleLightNode, app_frames: list[bytes], desc: str) -> list[dict[str, Any]]:
    proxy_all: list[bytes] = []
    adv_all: list[bytes] = []
    for app_f in app_frames:
        access = godox_mesh.godox_wrap_access_payload(app_f)
        seg_cnt = 1 if len(access) <= 11 else ((len(access) + 15) // 12)
        seq = light.next_godox_seq(seg_cnt)
        proxy_pdus = godox_mesh.mesh_pack_proxy_pdus(
            access,
            _GODOX_DEFAULT_NET_KEY,
            _GODOX_DEFAULT_APP_KEY,
            _GODOX_DEFAULT_IV_INDEX,
            seq,
            _GODOX_DEFAULT_SRC,
            _GODOX_DEFAULT_DST,
            ttl=10,
        )
        adv_pdus = [godox_mesh.mesh_pack_adv_bearer_pdu(p[1:]) for p in proxy_pdus]
        dec_proxy = godox_mesh.mesh_reassemble_and_decrypt_proxy_pdus(
            proxy_pdus, _GODOX_DEFAULT_NET_KEY, _GODOX_DEFAULT_APP_KEY, _GODOX_DEFAULT_IV_INDEX
        )
        dec_adv = godox_mesh.mesh_reassemble_and_decrypt_adv_pdus(
            adv_pdus, _GODOX_DEFAULT_NET_KEY, _GODOX_DEFAULT_APP_KEY, _GODOX_DEFAULT_IV_INDEX
        )
        if dec_proxy.access_payload != access or dec_adv.access_payload != access:
            raise BridgeError("神牛 Mesh AES-CCM 反向解密核验失败", status=500)
        proxy_all.extend(proxy_pdus)
        adv_all.extend(adv_pdus)

    return [
        {
            "brand": "godox_mesh",
            "transport": "MESH_PROXY_0x2ADD",
            "gatt_service": godox_mesh.GODOX_MESH_PROXY_SERVICE,
            "gatt_write": godox_mesh.GODOX_MESH_PROXY_DATA_IN,
            "description": f"{desc} (Proxy {len(proxy_all)}包, dst=0x{_GODOX_DEFAULT_DST:04X})",
            "frames_hex": [f.hex(" ").upper() for f in proxy_all],
            "raw_hex": "".join(f.hex().upper() for f in proxy_all),
            "decoded_check": f"AES-CCM OK | app={' | '.join(a.hex().upper() for a in app_frames)}",
        },
        {
            "brand": "godox_mesh",
            "transport": "MESH_ADV_0x2A",
            "gatt_service": None,
            "gatt_write": None,
            "description": f"{desc} (ADV 0x2A 无连接广播 {len(adv_all)}包)",
            "frames_hex": [f.hex(" ").upper() for f in adv_all],
            "raw_hex": "".join(f.hex().upper() for f in adv_all),
            "decoded_check": f"ADV 0x2A AES-CCM OK | dst=0x{_GODOX_DEFAULT_DST:04X}",
        },
    ]


def _pack_amaran_mesh_packets(light: BleLightNode, telink_frames: list[bytes], desc: str) -> list[dict[str, Any]]:
    net_key, app_key, custom = light.resolve_amaran_keys()
    iv_idx = int(light.mesh_iv_index) & 0xFFFFFFFF
    dst = int(light.mesh_dst) & 0xFFFF
    proxy_all: list[bytes] = []
    adv_all: list[bytes] = []
    for t10 in telink_frames:
        seq = light.next_amaran_seq(1)
        p_pdu = amaran_mesh.amaran_pack_proxy_pdu(
            t10, net_key, app_key, iv_idx, seq, amaran_mesh.AMARAN_LOCAL_SRC, dst,
            ttl=amaran_mesh.AMARAN_DEFAULT_TTL,
        )
        a_pdu = godox_mesh.mesh_pack_adv_bearer_pdu(p_pdu[1:])
        dec, raw_10b = amaran_mesh.amaran_decrypt_proxy_pdu(p_pdu, net_key, app_key, iv_idx)
        if raw_10b != t10 or dec.dst != dst:
            raise BridgeError("Amaran Mesh AES-CCM 反向解密核验失败", status=500)
        proxy_all.append(p_pdu)
        adv_all.append(a_pdu)

    key_tag = "实机Mesh密钥" if custom else "示例密钥(请导入amaran.db)"
    return [
        {
            "brand": "amaran_mesh",
            "transport": "MESH_PROXY_0x2ADD",
            "gatt_service": amaran_mesh.AMARAN_MESH_PROXY_SERVICE,
            "gatt_write": amaran_mesh.AMARAN_MESH_PROXY_DATA_IN,
            "description": f"{desc} (Telink 0x26 Proxy {len(proxy_all)}包, dst=0x{dst:04X}, {key_tag})",
            "frames_hex": [f.hex(" ").upper() for f in proxy_all],
            "raw_hex": "".join(f.hex().upper() for f in proxy_all),
            "decoded_check": f"AES-CCM OK | 0x26={' | '.join(t.hex().upper() for t in telink_frames)}",
        },
        {
            "brand": "amaran_mesh",
            "transport": "MESH_ADV_0x2A",
            "gatt_service": None,
            "gatt_write": None,
            "description": f"{desc} (ADV 0x2A 无连接广播 {len(adv_all)}包)",
            "frames_hex": [f.hex(" ").upper() for f in adv_all],
            "raw_hex": "".join(f.hex().upper() for f in adv_all),
            "decoded_check": f"ADV 0x2A AES-CCM OK | dst=0x{dst:04X}",
        },
    ]


def _pack_inkee_gc_packets(light: BleLightNode, mfr_frames: list[bytes], desc: str) -> list[dict[str, Any]]:
    ad_pdus = [inkee_gc.pack_ble_adv_pdu(fr) for fr in mfr_frames]
    checks = [inkee_gc.decode_frame(p) for p in ad_pdus]
    chk_txt = ", ".join(f"{c.cmd_name}(seq={c.seq},grp={c.group_id})" for c in checks)
    return [
        {
            "brand": "inkee_gc",
            "transport": "BLE_ADV_0xFF_004E",
            "gatt_service": None,
            "gatt_write": None,
            "manufacturer_id": inkee_gc.INKEE_MANUFACTURER_ID,
            "description": f"{desc} (BLE ADV 0x004E {len(ad_pdus)}包)",
            "frames_hex": [p.hex(" ").upper() for p in ad_pdus],
            "raw_hex": " | ".join(p.hex(" ").upper() for p in ad_pdus),
            "decoded_check": f"ADV 0x004E OK | {chk_txt}",
        }
    ]


def _encode_light_state(light: BleLightNode, *, reason: str = "state") -> list[dict[str, Any]]:
    """根据灯具当前状态（含 flash_mode=True 自动压暗至 0%），生成真实品牌协议帧并核验。"""
    brand = light.brand
    eff_dim = light.live_dim()
    cct = light.cct
    packets: list[dict[str, Any]] = []

    if brand == "godox_24g":
        grp_b = encode_24g_group_byte(light.group)
        cct_100k = max(18, min(100, int(round(cct / 100.0))))
        if not light.on:
            frames = [
                _encode_godox_24g_frame(grp_b, 0xD3, 0),
                _encode_godox_24g_frame(grp_b, 0xD1, 0),
            ]
            desc = f"神牛 2.4G 组 {light.group} 关灯 (0xD3=0, 0xD1=0)"
        elif light.flash_mode:
            frames = [
                _encode_godox_24g_frame(grp_b, 0xD3, 1),
                _encode_godox_24g_frame(grp_b, 0xD6, 2),
                _encode_godox_24g_frame(grp_b, 0xD1, 0),
                _encode_godox_24g_frame(grp_b, 0xD8, cct_100k),
            ]
            desc = f"神牛 2.4G 组 {light.group} 闪光同步待命压暗至 0% (0xD6=2, 0xD1=0, {cct_100k * 100}K)"
        else:
            frames = [
                _encode_godox_24g_frame(grp_b, 0xD3, 1),
                _encode_godox_24g_frame(grp_b, 0xD6, 0),
                _encode_godox_24g_frame(grp_b, 0xD1, eff_dim),
                _encode_godox_24g_frame(grp_b, 0xD8, cct_100k),
            ]
            desc = f"神牛 2.4G 组 {light.group} 调光 ({eff_dim}%, {cct_100k * 100}K)"
        packets.append({
            "brand": brand,
            "transport": "RF_24G_0xA9",
            "phase": reason,
            "description": desc,
            "frames_hex": [f.hex(" ").upper() for f in frames],
            "raw_hex": " | ".join(f.hex(" ").upper() for f in frames),
            "decoded_check": f"2.4G 0xA9 OK | grp=0x{grp_b:02X} ({light.group})",
        })

    elif brand == "godox_mesh":
        k = max(1800, min(10000, cct))
        if not light.on:
            app_frames = [godox_mesh.godox_cmd_power(False)]
            desc = "神牛 Mesh 关灯 (0xFE 0x01)"
        elif light.flash_mode:
            app_frames = [
                godox_mesh.godox_cmd_smoothness(2),
                godox_mesh.godox_cmd_cct(0.0, k, curve=0),
                godox_mesh.godox_cmd_fx_v3_flash(
                    float(max(1, light.saved_dim)),
                    speed=100,
                    trigger=godox_mesh.GodoxFxTriggerMode.MANUAL_ARMED,
                    mode=1,
                    option=0,
                    option_value=k // 100,
                ),
            ]
            desc = f"神牛 Mesh 闪光模式待命压暗至 0% + V3 0xF7 暗态预武装 (peak={light.saved_dim}%, {k}K)"
        elif light.mode.upper() == "HSI":
            app_frames = [
                godox_mesh.godox_cmd_power(True),
                godox_mesh.godox_cmd_hsi(float(eff_dim), light.hue, light.sat),
            ]
            desc = f"神牛 Mesh HSI ({eff_dim}%, H={light.hue}°, S={light.sat}%)"
        else:
            app_frames = [
                godox_mesh.godox_cmd_power(True),
                godox_mesh.godox_cmd_cct(float(eff_dim), k, curve=0),
            ]
            desc = f"神牛 Mesh CCT ({eff_dim}%, {k}K)"
        pkts = _pack_godox_mesh_packets(light, app_frames, desc)
        for p in pkts:
            p["phase"] = reason
        packets.extend(pkts)

    elif brand == "zhiyun_zybl":
        prof = _resolve_zhiyun_profile(light.name, light.profile)
        zk = zhiyun_zybl.zhiyun_clamp_kelvin(cct)
        if not light.on:
            frames = [
                zhiyun_zybl.zhiyun_cmd_brightness(0.0, seq=light.next_zhiyun_seq(), profile=prof),
            ]
            desc = f"智云 ZYBL ({prof.name}) 安全灭灯 19B (0x1001=0.0%)"
        elif light.flash_mode:
            frames = [
                zhiyun_zybl.zhiyun_cmd_cct(zk, seq=light.next_zhiyun_seq(), profile=prof),
                zhiyun_zybl.zhiyun_cmd_brightness(0.0, seq=light.next_zhiyun_seq(), profile=prof),
            ]
            desc = f"智云 ZYBL ({prof.name}) 暗态预置 {zk}K + 压暗至 0% 待命 (19B 0x1001)"
        elif light.mode.upper() == "HSI":
            frames = [
                zhiyun_zybl.zhiyun_cmd_hsi(
                    float(light.hue), float(light.sat), int(eff_dim),
                    seq=light.next_zhiyun_seq(), profile=prof,
                )
            ]
            desc = f"智云 ZYBL ({prof.name}) HSI (H={light.hue}°, S={light.sat}%, I={eff_dim}%)"
        else:
            frames = [
                zhiyun_zybl.zhiyun_cmd_cct(zk, seq=light.next_zhiyun_seq(), profile=prof),
                zhiyun_zybl.zhiyun_cmd_brightness(float(eff_dim), seq=light.next_zhiyun_seq(), profile=prof),
            ]
            desc = f"智云 ZYBL ({prof.name}) CCT ({eff_dim}%, {zk}K)"
        decoded = [zhiyun_zybl.ZhiyunFrame.decode(fr) for fr in frames]
        packets.append({
            "brand": brand,
            "transport": "GATT_0xFEE9",
            "gatt_service": zhiyun_zybl.ZHIYUN_SERVICE_UUID,
            "gatt_write": zhiyun_zybl.ZHIYUN_WRITE_UUID,
            "phase": reason,
            "description": desc,
            "frames_hex": [f.hex(" ").upper() for f in frames],
            "raw_hex": frames[-1].hex(" ").upper(),
            "decoded_check": " + ".join(f"CRC16-XMODEM OK cmd=0x{d.cmd:04X}(seq={d.seq})" for d in decoded),
        })

    elif brand == "sidande_sis":
        sk = sidande_sis.sis_clamp_kelvin(cct)
        if not light.on:
            f_sis = sidande_sis.sis_cmd_cct(0, sk, 0, is_lcp=light.is_lcp)
            desc = f"斯丹德 SIS 55AA 关灯 (brightness=0, {sk}K)"
        elif light.flash_mode:
            f_sis = sidande_sis.sis_cmd_cct(0, sk, 0, is_lcp=light.is_lcp)
            desc = f"斯丹德 SIS 55AA 闪光模式待命压暗至 0% ({sk}K)"
        elif light.mode.upper() == "HSI":
            f_sis = sidande_sis.sis_cmd_hsi(eff_dim, light.hue, light.sat, is_lcp=light.is_lcp)
            desc = f"斯丹德 SIS 55AA HSI ({eff_dim}%, H={light.hue}°, S={light.sat}%)"
        else:
            f_sis = sidande_sis.sis_cmd_cct(eff_dim, sk, 0, is_lcp=light.is_lcp)
            desc = f"斯丹德 SIS 55AA CCT ({eff_dim}%, {sk}K)"
        u_sis = sidande_sis.sis_unpack_frame(f_sis)
        st_sis = sidande_sis.decode_light_state_payload(u_sis.payload)
        packets.append({
            "brand": brand,
            "transport": "GATT_0xC304",
            "gatt_service": sidande_sis.SIS_SERVICE_UUID,
            "gatt_write": sidande_sis.SIS_WRITE_CHAR_UUID,
            "phase": reason,
            "description": desc,
            "frames_hex": [f_sis.hex(" ").upper()],
            "raw_hex": f_sis.hex(" ").upper(),
            "decoded_check": f"CRC16-MODBUS OK | {st_sis}",
        })

    elif brand == "sidande_nor":
        sk = sidande_sis.sis_clamp_kelvin(cct)
        if not light.on:
            frames = sidande_sis.nor_set_brightness(0, sidande_sis.MODE_CCT)
            desc = "斯丹德 Nor_Photo 6B 关灯 (dim=0)"
        elif light.flash_mode:
            frames = sidande_sis.nor_set_brightness(0, sidande_sis.MODE_CCT) + sidande_sis.nor_set_cct(sk)
            desc = f"斯丹德 Nor_Photo 6B 闪光模式待命压暗至 0% ({sk}K)"
        elif light.mode.upper() == "HSI":
            frames = (
                sidande_sis.nor_set_brightness(eff_dim, sidande_sis.MODE_HSI)
                + sidande_sis.nor_set_hue(light.hue)
                + sidande_sis.nor_set_saturation(light.sat)
            )
            desc = f"斯丹德 Nor_Photo 6B HSI ({eff_dim}%, H={light.hue}°, S={light.sat}%)"
        else:
            frames = sidande_sis.nor_set_brightness(eff_dim, sidande_sis.MODE_CCT) + sidande_sis.nor_set_cct(sk)
            desc = f"斯丹德 Nor_Photo 6B CCT ({eff_dim}%, {sk}K)"
        checks = [sidande_sis.nor_unpack_frame(fr) for fr in frames]
        packets.append({
            "brand": brand,
            "transport": "GATT_NUS_6E400002",
            "gatt_service": sidande_sis.NOR_SERVICE_UUID,
            "gatt_write": sidande_sis.NOR_WRITE_CHAR_UUID,
            "phase": reason,
            "description": desc,
            "frames_hex": [f.hex(" ").upper() for f in frames],
            "raw_hex": " | ".join(f.hex(" ").upper() for f in frames),
            "decoded_check": f"XOR OK | {checks}",
        })

    elif brand == "amaran_mesh":
        ak = amaran_mesh.amaran_clamp_kelvin(cct)
        if not light.on:
            t_frames = [amaran_mesh.amaran_cmd_power(False)]
            desc = "Amaran Mesh (Pano 60c) 关灯 (0x8C=0)"
        elif light.flash_mode:
            t_frames = [
                amaran_mesh.amaran_cmd_power(True),
                amaran_mesh.amaran_cmd_cct(0.0, ak, gm=light.gm),
            ]
            desc = f"Amaran Mesh (Pano 60c) 闪光模式待命压暗至 0% ({ak}K, GM={light.gm:+d})"
        elif light.mode.upper() == "HSI":
            t_frames = [
                amaran_mesh.amaran_cmd_power(True),
                amaran_mesh.amaran_cmd_hsi(float(eff_dim), light.hue, light.sat),
            ]
            desc = f"Amaran Mesh (Pano 60c) HSI ({eff_dim}%, H={light.hue}°, S={light.sat}%)"
        else:
            t_frames = [
                amaran_mesh.amaran_cmd_power(True),
                amaran_mesh.amaran_cmd_cct(float(eff_dim), ak, gm=light.gm),
            ]
            desc = f"Amaran Mesh (Pano 60c) CCT ({eff_dim}%, {ak}K, GM={light.gm:+d})"
        pkts = _pack_amaran_mesh_packets(light, t_frames, desc)
        for p in pkts:
            p["phase"] = reason
        packets.extend(pkts)

    elif brand == "inkee_gc":
        ik = inkee_gc.clamp_kelvin(cct)
        u3 = light.resolve_inkee_uuid()
        gid = max(0, min(255, int(light.inkee_group_id)))
        if reason == "pair":
            m_frames = [inkee_gc.encode_pair(u3, gid, seq=light.next_inkee_seq())]
            desc = f"影器 INKEE 配对广播 (0x10, uuid={u3.hex().upper()}, grp={gid})"
        elif reason == "unpair":
            m_frames = [inkee_gc.encode_unpair(u3, gid, seq=light.next_inkee_seq())]
            desc = f"影器 INKEE 清除配对 (0x11, uuid={u3.hex().upper()}, grp={gid})"
        elif not light.on:
            m_frames = [inkee_gc.encode_power(False, uuid=u3, group_id=gid, seq=light.next_inkee_seq())]
            desc = "影器 INKEE 关灯 (0x42)"
        elif light.flash_mode:
            m_frames = [
                inkee_gc.encode_power(True, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
                inkee_gc.encode_cct(ik, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
                inkee_gc.encode_brightness(0, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
            ]
            desc = f"影器 INKEE 闪光模式待命压暗至 0% ({ik}K)"
        elif light.mode.upper() == "HSI":
            m_frames = [
                inkee_gc.encode_power(True, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
                inkee_gc.encode_hsi(light.hue, light.sat, eff_dim, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
            ]
            desc = f"影器 INKEE HSI ({eff_dim}%, H={light.hue}°, S={light.sat}%)"
        elif light.mode.upper() == "FX":
            fx_id = max(1, int(light.fx_id))
            m_frames = [
                inkee_gc.encode_power(True, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
                inkee_gc.encode_fx(fx_id, max(0, min(100, int(light.fx_speed))), eff_dim, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
            ]
            desc = f"影器 INKEE FX (id={fx_id}, spd={light.fx_speed}, dim={eff_dim}%)"
        else:
            m_frames = [
                inkee_gc.encode_power(True, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
                inkee_gc.encode_cct(ik, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
                inkee_gc.encode_brightness(eff_dim, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
            ]
            desc = f"影器 INKEE CCT ({eff_dim}%, {ik}K)"
        pkts = _pack_inkee_gc_packets(light, m_frames, desc)
        for p in pkts:
            p["phase"] = reason
        packets.extend(pkts)

    if packets:
        last_list = packets[0]["frames_hex"]
        light.last_frame_hex = last_list[-1] if last_list else packets[0]["raw_hex"]
    return packets


def _encode_light_flash_pulse(light: BleLightNode) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """生成单灯「上升沿峰值恢复 + 下降沿回 0%」的真实品牌协议帧。"""
    brand = light.brand
    peak = max(1, min(100, int(light.saved_dim or light.dim or 80)))
    cct = light.cct
    rising: list[dict[str, Any]] = []
    falling: list[dict[str, Any]] = []

    if brand == "godox_24g":
        grp_b = encode_24g_group_byte(light.group)
        cct_100k = max(18, min(100, int(round(cct / 100.0))))
        r_frames = [
            _encode_godox_24g_frame(grp_b, 0xD8, cct_100k),
            _encode_godox_24g_frame(grp_b, 0xD1, peak),
        ]
        f_frames = [
            _encode_godox_24g_frame(grp_b, 0xD1, 0),
        ]
        rising.append({
            "brand": brand,
            "transport": "RF_24G_0xA9",
            "phase": "rising",
            "description": f"神牛 2.4G 组 {light.group} 上升沿恢复峰值 {peak}% ({cct_100k * 100}K)",
            "frames_hex": [f.hex(" ").upper() for f in r_frames],
            "raw_hex": r_frames[-1].hex(" ").upper(),
            "decoded_check": f"2.4G 0xA9 峰值帧 | grp=0x{grp_b:02X}, dim={peak}%",
        })
        falling.append({
            "brand": brand,
            "transport": "RF_24G_0xA9",
            "phase": "falling",
            "description": f"神牛 2.4G 组 {light.group} 下降沿回 0%",
            "frames_hex": [f.hex(" ").upper() for f in f_frames],
            "raw_hex": f_frames[-1].hex(" ").upper(),
            "decoded_check": f"2.4G 0xA9 回暗帧 | grp=0x{grp_b:02X}, dim=0%",
        })

    elif brand == "godox_mesh":
        k = max(1800, min(10000, cct))
        v3_fire = godox_mesh.godox_cmd_fx_v3_flash(
            float(peak),
            speed=100,
            trigger=godox_mesh.GodoxFxTriggerMode.MANUAL_FIRE_ONCE,
            mode=1,
            option=0,
            option_value=k // 100,
        )
        v2_zero = godox_mesh.godox_cmd_cct(0.0, k, curve=0)
        rising = _pack_godox_mesh_packets(light, [v3_fire], f"神牛 V3 0xF7 硬件单次闪光触发 ({peak}%, {k}K)")
        falling = _pack_godox_mesh_packets(light, [v2_zero], f"神牛 Mesh 脉宽到期回 0% ({k}K)")
        for p in rising:
            p["phase"] = "rising"
        for p in falling:
            p["phase"] = "falling"

    elif brand == "zhiyun_zybl":
        prof = _resolve_zhiyun_profile(light.name, light.profile)
        zk = zhiyun_zybl.zhiyun_clamp_kelvin(cct)
        r_frames = [
            zhiyun_zybl.zhiyun_cmd_cct(zk, seq=light.next_zhiyun_seq(), profile=prof),
            zhiyun_zybl.zhiyun_cmd_brightness(float(peak), seq=light.next_zhiyun_seq(), profile=prof),
        ]
        f_frames = [
            zhiyun_zybl.zhiyun_cmd_brightness(0.0, seq=light.next_zhiyun_seq(), profile=prof),
        ]
        r_dec = [zhiyun_zybl.ZhiyunFrame.decode(fr) for fr in r_frames]
        f_dec = [zhiyun_zybl.ZhiyunFrame.decode(fr) for fr in f_frames]
        rising.append({
            "brand": brand,
            "transport": "GATT_0xFEE9",
            "phase": "rising",
            "description": f"智云 ZYBL ({prof.name}) 19B 0x1001 上升沿峰值 -> {peak}% ({zk}K)",
            "frames_hex": [f.hex(" ").upper() for f in r_frames],
            "raw_hex": r_frames[-1].hex(" ").upper(),
            "decoded_check": " + ".join(f"CRC16-XMODEM OK cmd=0x{d.cmd:04X}(seq={d.seq})" for d in r_dec),
        })
        falling.append({
            "brand": brand,
            "transport": "GATT_0xFEE9",
            "phase": "falling",
            "description": f"智云 ZYBL ({prof.name}) 19B 0x1001 下降沿回 0%",
            "frames_hex": [f.hex(" ").upper() for f in f_frames],
            "raw_hex": f_frames[-1].hex(" ").upper(),
            "decoded_check": " + ".join(f"CRC16-XMODEM OK cmd=0x{d.cmd:04X}(seq={d.seq})" for d in f_dec),
        })

    elif brand == "sidande_sis":
        sk = sidande_sis.sis_clamp_kelvin(cct)
        r_sis = sidande_sis.sis_cmd_cct(peak, sk, 0, is_lcp=light.is_lcp)
        f_sis = sidande_sis.sis_cmd_cct(0, sk, 0, is_lcp=light.is_lcp)
        r_st = sidande_sis.decode_light_state_payload(sidande_sis.sis_unpack_frame(r_sis).payload)
        f_st = sidande_sis.decode_light_state_payload(sidande_sis.sis_unpack_frame(f_sis).payload)
        rising.append({
            "brand": brand,
            "transport": "GATT_0xC304",
            "phase": "rising",
            "description": f"斯丹德 SIS 55AA 上升沿峰值 -> {peak}% ({sk}K)",
            "frames_hex": [r_sis.hex(" ").upper()],
            "raw_hex": r_sis.hex(" ").upper(),
            "decoded_check": f"CRC16-MODBUS OK | {r_st}",
        })
        falling.append({
            "brand": brand,
            "transport": "GATT_0xC304",
            "phase": "falling",
            "description": f"斯丹德 SIS 55AA 下降沿回 0% ({sk}K)",
            "frames_hex": [f_sis.hex(" ").upper()],
            "raw_hex": f_sis.hex(" ").upper(),
            "decoded_check": f"CRC16-MODBUS OK | {f_st}",
        })

    elif brand == "sidande_nor":
        r_frames = sidande_sis.nor_set_brightness(peak, sidande_sis.MODE_CCT)
        f_frames = sidande_sis.nor_set_brightness(0, sidande_sis.MODE_CCT)
        r_chk = [sidande_sis.nor_unpack_frame(fr) for fr in r_frames]
        f_chk = [sidande_sis.nor_unpack_frame(fr) for fr in f_frames]
        rising.append({
            "brand": brand,
            "transport": "GATT_NUS_6E400002",
            "phase": "rising",
            "description": f"斯丹德 Nor_Photo 6B 上升沿峰值 -> {peak}%",
            "frames_hex": [f.hex(" ").upper() for f in r_frames],
            "raw_hex": r_frames[0].hex(" ").upper(),
            "decoded_check": f"XOR OK | {r_chk}",
        })
        falling.append({
            "brand": brand,
            "transport": "GATT_NUS_6E400002",
            "phase": "falling",
            "description": "斯丹德 Nor_Photo 6B 下降沿回 0%",
            "frames_hex": [f.hex(" ").upper() for f in f_frames],
            "raw_hex": f_frames[0].hex(" ").upper(),
            "decoded_check": f"XOR OK | {f_chk}",
        })

    elif brand == "amaran_mesh":
        ak = amaran_mesh.amaran_clamp_kelvin(cct)
        r_frame = (
            amaran_mesh.amaran_cmd_hsi(float(peak), light.hue, light.sat)
            if light.mode.upper() == "HSI"
            else amaran_mesh.amaran_cmd_cct(float(peak), ak, gm=light.gm)
        )
        f_frame = amaran_mesh.amaran_cmd_brightness(0.0)
        rising = _pack_amaran_mesh_packets(light, [r_frame], f"Amaran Mesh (Pano 60c) 上升沿峰值 -> {peak}% ({ak}K)")
        falling = _pack_amaran_mesh_packets(light, [f_frame], "Amaran Mesh (Pano 60c) 下降沿极速回 0% (0x8F)")
        for p in rising:
            p["phase"] = "rising"
        for p in falling:
            p["phase"] = "falling"

    elif brand == "inkee_gc":
        ik = inkee_gc.clamp_kelvin(cct)
        u3 = light.resolve_inkee_uuid()
        gid = max(0, min(255, int(light.inkee_group_id)))
        if light.mode.upper() == "HSI":
            r_frames = [inkee_gc.encode_hsi(light.hue, light.sat, peak, uuid=u3, group_id=gid, seq=light.next_inkee_seq())]
        else:
            r_frames = [
                inkee_gc.encode_cct(ik, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
                inkee_gc.encode_brightness(peak, uuid=u3, group_id=gid, seq=light.next_inkee_seq()),
            ]
        f_frames = [inkee_gc.encode_brightness(0, uuid=u3, group_id=gid, seq=light.next_inkee_seq())]
        rising = _pack_inkee_gc_packets(light, r_frames, f"影器 INKEE 上升沿峰值 -> {peak}% ({ik}K)")
        falling = _pack_inkee_gc_packets(light, f_frames, "影器 INKEE 下降沿极速回 0% (0x43)")
        for p in rising:
            p["phase"] = "rising"
        for p in falling:
            p["phase"] = "falling"

    if rising and rising[0]["frames_hex"]:
        light.last_frame_hex = rising[0]["frames_hex"][-1]
    return rising, falling


# --------------------------------------------------------------------------- #
# 1. BLE 常亮灯连接与混合闪光同步管理 (BleLightManager)
# --------------------------------------------------------------------------- #
_SIMULATED_SCAN_DEVICES: list[dict[str, Any]] = [
    {
        "name": "Godox UL60Bi (Mesh)",
        "address": "FA:11:22:33:44:01",
        "brand": "godox_mesh",
        "brand_label": BRAND_CATALOG["godox_mesh"]["label"],
        "rssi": -46,
        "service_uuids": [godox_mesh.GODOX_MESH_PROXY_SERVICE],
        "recommended_group": "A",
        "recommended_position": "key",
        "transport": "gateway_ble",
        "simulated": True,
    },
    {
        "name": "Zhiyun MOLUS G60",
        "address": "FA:11:22:33:44:02",
        "brand": "zhiyun_zybl",
        "brand_label": BRAND_CATALOG["zhiyun_zybl"]["label"],
        "rssi": -51,
        "service_uuids": [zhiyun_zybl.ZHIYUN_SERVICE_UUID],
        "recommended_group": "B",
        "recommended_position": "fill",
        "transport": "gateway_ble",
        "simulated": True,
    },
    {
        "name": "Sidande RGB-Pro (SIS)",
        "address": "FA:11:22:33:44:03",
        "brand": "sidande_sis",
        "brand_label": BRAND_CATALOG["sidande_sis"]["label"],
        "rssi": -56,
        "service_uuids": [sidande_sis.SIS_SERVICE_UUID],
        "recommended_group": "C",
        "recommended_position": "rim",
        "transport": "gateway_ble",
        "simulated": True,
    },
    {
        "name": "Godox SL60IIBi (2.4G)",
        "address": "24G-CH01-GRPD",
        "brand": "godox_24g",
        "brand_label": BRAND_CATALOG["godox_24g"]["label"],
        "rssi": -42,
        "service_uuids": [],
        "recommended_group": "D",
        "recommended_position": "bg",
        "transport": "x3pro_bridge",
        "simulated": True,
    },
    {
        "name": "amaran Pano 60c",
        "address": "A4:C1:38:60:C0:01",
        "brand": "amaran_mesh",
        "brand_label": BRAND_CATALOG["amaran_mesh"]["label"],
        "rssi": -49,
        "service_uuids": [amaran_mesh.AMARAN_MESH_PROXY_SERVICE],
        "recommended_group": "E",
        "recommended_position": "fill",
        "transport": "gateway_ble",
        "simulated": True,
    },
    {
        "name": "INKEE Gold Crow GC60",
        "address": "4E:00:12:34:56:01",
        "brand": "inkee_gc",
        "brand_label": BRAND_CATALOG["inkee_gc"]["label"],
        "rssi": -50,
        "service_uuids": [],
        "recommended_group": "F",
        "recommended_position": "rim",
        "transport": "x3pro_bridge",
        "simulated": True,
    },
]

_SIMULATED_NOR_DEVICE: dict[str, Any] = {
    "name": "Nor_Photo_RGB",
    "address": "FA:11:22:33:44:04",
    "brand": "sidande_nor",
    "brand_label": BRAND_CATALOG["sidande_nor"]["label"],
    "rssi": -59,
    "service_uuids": [sidande_sis.NOR_SERVICE_UUID],
    "recommended_group": "E",
    "recommended_position": "hair",
    "transport": "gateway_ble",
    "simulated": True,
}


def _classify_ble_advertisement(name: str, adv: Any) -> tuple[str | None, dict[str, Any]]:
    uuids = [str(u).lower() for u in (getattr(adv, "service_uuids", None) or [])]
    mdata = getattr(adv, "manufacturer_data", None) or {}

    # 优先区分显式 Godox 名称、Amaran (Pano 60c 等) 与通用 0x1828 Mesh Proxy，避免二者混淆
    low_name = (name or "").strip().lower()
    if name == godox_mesh.GODOX_ADV_LOCAL_NAME or low_name.startswith("gd_led") or low_name.startswith("godox"):
        return "godox_mesh", {"service_uuids": uuids}
    if amaran_mesh.is_amaran_adv_name(name):
        return "amaran_mesh", {"service_uuids": uuids}
    if godox_mesh.GODOX_MESH_PROXY_SERVICE in uuids:
        return "godox_mesh", {"service_uuids": uuids}
    if name.startswith("PL") or zhiyun_zybl.ZHIYUN_COMPANY_ID in mdata or zhiyun_zybl.ZHIYUN_SERVICE_UUID in uuids:
        return "zhiyun_zybl", {"service_uuids": uuids}
    if name.startswith("SIS") or sidande_sis.SIS_SERVICE_UUID.lower() in uuids:
        return "sidande_sis", {"service_uuids": uuids}
    if name.startswith("Nor_Photo") or sidande_sis.NOR_SERVICE_UUID.lower() in uuids:
        return "sidande_nor", {"service_uuids": uuids}
    if inkee_gc.is_inkee_adv_name(name) or inkee_gc.INKEE_MANUFACTURER_ID in mdata:
        return "inkee_gc", {"service_uuids": uuids, "manufacturer_id": inkee_gc.INKEE_MANUFACTURER_ID}
    return None, {}


async def _bleak_discover(timeout: float, brand_filter: str | None) -> list[dict[str, Any]]:
    from bleak import BleakScanner  # type: ignore

    discovered = await BleakScanner.discover(timeout=timeout, return_adv=True)
    results: list[dict[str, Any]] = []
    for addr, (dev, adv) in discovered.items():
        name = getattr(dev, "name", None) or getattr(adv, "local_name", None) or ""
        brand, detail = _classify_ble_advertisement(name, adv)
        if not brand:
            continue
        if brand_filter and brand != brand_filter:
            continue
        results.append({
            "name": name or BRAND_CATALOG[brand]["default_name"],
            "address": addr,
            "brand": brand,
            "brand_label": BRAND_CATALOG[brand]["label"],
            "rssi": getattr(adv, "rssi", -60),
            "service_uuids": detail.get("service_uuids", []),
            "recommended_group": "A",
            "recommended_position": "key",
            "transport": "gateway_ble",
            "simulated": False,
        })
    return results


class BleLightManager:
    """线程安全的多品牌 BLE / 2.4G 常亮灯连接与混合闪光同步管理器。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._lights: OrderedDict[str, BleLightNode] = OrderedDict()
        self._counters: dict[str, int] = {}

    def _next_id(self, brand: str) -> str:
        n = self._counters.get(brand, 0) + 1
        while f"{brand}-{n}" in self._lights:
            n += 1
        self._counters[brand] = n
        return f"{brand}-{n}"

    def list_lights(self) -> list[dict[str, Any]]:
        with self._lock:
            return [light.snapshot() for light in self._lights.values()]

    def get_status(self) -> dict[str, Any]:
        lights = self.list_lights()
        return {
            "ok": True,
            "bleak_available": has_bleak(),
            "pyserial_available": has_pyserial(),
            "brands": BRAND_CATALOG,
            "group_colors": GROUP_COLORS,
            "positions": POSITIONS,
            "lights": lights,
            "hybrid_mode": True,
        }

    def scan(self, timeout: float = 4.0, brand: str = "all") -> dict[str, Any]:
        try:
            t_sec = max(0.2, min(15.0, float(timeout)))
        except (TypeError, ValueError):
            t_sec = 4.0

        brand_raw = str(brand or "all").strip().lower()
        brand_filter: str | None = None
        if brand_raw and brand_raw != "all":
            brand_filter = normalize_brand(brand_raw)

        mode = "simulated"
        note = "当前未安装 bleak 或未检测到蓝牙适配器，已返回多品牌标准仿真灯具列表。"
        devices: list[dict[str, Any]] = []

        if has_bleak() and brand_filter != "godox_24g":
            try:
                devices = asyncio.run(_bleak_discover(t_sec, brand_filter))
                mode = "live"
                note = f"已完成真实 BLE 扫描（耗时 {t_sec:.1f}s，发现 {len(devices)} 台设备）。"
            except Exception as exc:  # noqa: BLE001
                mode = "simulated"
                note = f"真实 BLE 扫描不可用 ({exc})，已自动降级为多品牌仿真设备列表。"

        if mode == "simulated":
            pool = list(_SIMULATED_SCAN_DEVICES)
            if brand_filter == "sidande_nor":
                pool = [dict(_SIMULATED_NOR_DEVICE)]
            elif brand_filter:
                pool = [dict(d) for d in pool if d["brand"] == brand_filter]
            else:
                pool = [dict(d) for d in pool]
            devices = pool

        return {
            "ok": True,
            "mode": mode,
            "bleak_available": has_bleak(),
            "brand": brand_filter or "all",
            "timeout": t_sec,
            "devices": devices,
            "note": note,
        }

    def add_or_connect_light(self, spec: dict[str, Any] | None = None) -> dict[str, Any]:
        cfg = dict(spec or {})
        brand = normalize_brand(cfg.get("brand") or "godox_mesh")
        group = normalize_group(cfg.get("group"), default="A")
        pos, _ = normalize_position(cfg.get("position"), default="key")
        transport = normalize_transport(cfg.get("transport"), brand)

        on_val = bool(cfg.get("on", True))
        raw_dim = cfg.get("dim", 80)
        dim_val = _clamp_int(raw_dim, 0, 100, "dim")
        if "saved_dim" in cfg and cfg["saved_dim"] is not None:
            saved_dim = _clamp_int(cfg["saved_dim"], 1, 100, "saved_dim")
        else:
            saved_dim = dim_val if dim_val > 0 else 80
        flash_mode = bool(cfg.get("flash_mode", False))
        if flash_mode:
            dim_stored = 0
        else:
            dim_stored = dim_val
        cct = _clamp_int(cfg.get("cct", 5600), 1800, 10000, "cct")
        pulse_ms = _clamp_int(cfg.get("pulse_ms", 180), 10, 5000, "pulse_ms")
        mode_str = str(cfg.get("mode") or "CCT").strip().upper()
        if mode_str not in ("CCT", "HSI", "FX"):
            mode_str = "CCT"
        hue = _clamp_int(cfg.get("hue", 0), 0, 360, "hue")
        sat = _clamp_int(cfg.get("sat", 100), 0, 100, "sat")

        with self._lock:
            req_id = cfg.get("id")
            if req_id is not None and str(req_id).strip() != "":
                light_id = _validate_safe_id(req_id, field_name="id")
                existing = self._lights.get(light_id)
            else:
                light_id = self._next_id(brand)
                existing = None

            if existing is not None:
                with existing._lock:
                    existing.brand = brand
                    existing.name = str(cfg.get("name") or existing.name or BRAND_CATALOG[brand]["default_name"])
                    existing.address = str(cfg.get("address") or existing.address)
                    existing.group = group
                    existing.position = pos
                    existing.transport = transport
                    existing.on = on_val
                    existing.saved_dim = saved_dim
                    existing.dim = dim_stored
                    existing.cct = cct
                    existing.flash_mode = flash_mode
                    existing.pulse_ms = pulse_ms
                    existing.connected = bool(cfg.get("connected", True))
                    existing.mode = mode_str
                    existing.hue = hue
                    existing.sat = sat
                    if "profile" in cfg:
                        existing.profile = cfg["profile"]
                    if "is_lcp" in cfg:
                        existing.is_lcp = bool(cfg["is_lcp"])
                    if "gm" in cfg and cfg["gm"] is not None:
                        existing.gm = _clamp_int(cfg["gm"], -10, 10, "gm")
                    if cfg.get("mesh_net_key"):
                        existing.mesh_net_key = str(cfg["mesh_net_key"]).strip().upper()
                    if cfg.get("mesh_app_key"):
                        existing.mesh_app_key = str(cfg["mesh_app_key"]).strip().upper()
                    if cfg.get("mesh_dst") is not None:
                        existing.mesh_dst = int(str(cfg["mesh_dst"]), 0) & 0xFFFF
                    if cfg.get("mesh_iv_index") is not None:
                        existing.mesh_iv_index = int(cfg["mesh_iv_index"]) & 0xFFFFFFFF
                    if cfg.get("inkee_uuid"):
                        existing.inkee_uuid = inkee_gc.normalize_uuid(str(cfg["inkee_uuid"])).hex().upper()
                    if cfg.get("inkee_group_id") is not None:
                        existing.inkee_group_id = _clamp_int(cfg["inkee_group_id"], 0, 255, "inkee_group_id")
                    if cfg.get("fx_id") is not None:
                        existing.fx_id = _clamp_int(cfg["fx_id"], 1, 255, "fx_id")
                    if cfg.get("fx_speed") is not None:
                        existing.fx_speed = _clamp_int(cfg["fx_speed"], 0, 100, "fx_speed")
                    light = existing
            else:
                default_addr = (
                    f"24G-CH01-GRP{group}"
                    if brand == "godox_24g"
                    else f"FA:11:22:33:{len(self._lights) + 1:02X}:{(len(self._lights) + 10):02X}"
                )
                mesh_dst_val = amaran_mesh.AMARAN_GROUP_ALL
                if cfg.get("mesh_dst") is not None:
                    mesh_dst_val = int(str(cfg["mesh_dst"]), 0) & 0xFFFF
                inkee_uuid_val = inkee_gc.INKEE_DEFAULT_UUID.hex().upper()
                if cfg.get("inkee_uuid"):
                    inkee_uuid_val = inkee_gc.normalize_uuid(str(cfg["inkee_uuid"])).hex().upper()
                light = BleLightNode(
                    id=light_id,
                    name=str(cfg.get("name") or BRAND_CATALOG[brand]["default_name"]),
                    address=str(cfg.get("address") or default_addr),
                    brand=brand,
                    group=group,
                    position=pos,
                    on=on_val,
                    dim=dim_stored,
                    saved_dim=saved_dim,
                    cct=cct,
                    flash_mode=flash_mode,
                    pulse_ms=pulse_ms,
                    transport=transport,
                    connected=bool(cfg.get("connected", True)),
                    mode=mode_str,
                    hue=hue,
                    sat=sat,
                    gm=_clamp_int(cfg.get("gm", 0), -10, 10, "gm"),
                    mesh_net_key=str(cfg.get("mesh_net_key") or "").strip().upper(),
                    mesh_app_key=str(cfg.get("mesh_app_key") or "").strip().upper(),
                    mesh_dst=mesh_dst_val,
                    mesh_iv_index=int(cfg.get("mesh_iv_index") or 0) & 0xFFFFFFFF,
                    inkee_uuid=inkee_uuid_val,
                    inkee_group_id=_clamp_int(cfg.get("inkee_group_id", 1), 0, 255, "inkee_group_id"),
                    fx_id=_clamp_int(cfg.get("fx_id", 1), 1, 255, "fx_id"),
                    fx_speed=_clamp_int(cfg.get("fx_speed", 50), 0, 100, "fx_speed"),
                    profile=cfg.get("profile"),
                    is_lcp=bool(cfg.get("is_lcp", False)),
                )
                self._lights[light_id] = light

            encoded_frames = _encode_light_state(light, reason="standby_dim_zero" if light.flash_mode else "connect")
            snap = light.snapshot()

        return {
            "ok": True,
            "light": snap,
            "encoded_frames": encoded_frames,
        }

    def _get_light(self, light_id: str) -> BleLightNode:
        lid = _validate_safe_id(light_id, field_name="light_id")
        with self._lock:
            light = self._lights.get(lid)
        if light is None:
            raise BridgeError(f"常亮灯不存在: {lid}", status=404)
        return light

    def update_light(self, light_id: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        light = self._get_light(light_id)
        patch = dict(cfg or {})

        with light._lock:
            if "brand" in patch and patch["brand"] is not None:
                light.brand = normalize_brand(patch["brand"])
            if "name" in patch and patch["name"]:
                light.name = str(patch["name"])
            if "address" in patch and patch["address"]:
                light.address = str(patch["address"])
            if "group" in patch and patch["group"] is not None:
                light.group = normalize_group(patch["group"], default=light.group)
            if "position" in patch and patch["position"] is not None:
                pos, _ = normalize_position(patch["position"], default=light.position)
                light.position = pos
            if "transport" in patch and patch["transport"] is not None:
                light.transport = normalize_transport(patch["transport"], light.brand)
            if "connected" in patch and patch["connected"] is not None:
                light.connected = bool(patch["connected"])
            if "on" in patch and patch["on"] is not None:
                light.on = bool(patch["on"])
            if "mode" in patch and patch["mode"] is not None:
                m = str(patch["mode"]).strip().upper()
                if m in ("CCT", "HSI", "FX"):
                    light.mode = m
            if "hue" in patch and patch["hue"] is not None:
                light.hue = _clamp_int(patch["hue"], 0, 360, "hue")
            if "sat" in patch and patch["sat"] is not None:
                light.sat = _clamp_int(patch["sat"], 0, 100, "sat")
            if "cct" in patch and patch["cct"] is not None:
                light.cct = _clamp_int(patch["cct"], 1800, 10000, "cct")
            if "pulse_ms" in patch and patch["pulse_ms"] is not None:
                light.pulse_ms = _clamp_int(patch["pulse_ms"], 10, 5000, "pulse_ms")
            if "profile" in patch:
                light.profile = patch["profile"]
            if "is_lcp" in patch and patch["is_lcp"] is not None:
                light.is_lcp = bool(patch["is_lcp"])
            if "gm" in patch and patch["gm"] is not None:
                light.gm = _clamp_int(patch["gm"], -10, 10, "gm")
            if "mesh_net_key" in patch and patch["mesh_net_key"] is not None:
                light.mesh_net_key = str(patch["mesh_net_key"]).strip().upper()
            if "mesh_app_key" in patch and patch["mesh_app_key"] is not None:
                light.mesh_app_key = str(patch["mesh_app_key"]).strip().upper()
            if "mesh_dst" in patch and patch["mesh_dst"] is not None:
                light.mesh_dst = int(str(patch["mesh_dst"]), 0) & 0xFFFF
            if "mesh_iv_index" in patch and patch["mesh_iv_index"] is not None:
                light.mesh_iv_index = int(patch["mesh_iv_index"]) & 0xFFFFFFFF
            if "inkee_uuid" in patch and patch["inkee_uuid"]:
                light.inkee_uuid = inkee_gc.normalize_uuid(str(patch["inkee_uuid"])).hex().upper()
            if "inkee_group_id" in patch and patch["inkee_group_id"] is not None:
                light.inkee_group_id = _clamp_int(patch["inkee_group_id"], 0, 255, "inkee_group_id")
            if "fx_id" in patch and patch["fx_id"] is not None:
                light.fx_id = _clamp_int(patch["fx_id"], 1, 255, "fx_id")
            if "fx_speed" in patch and patch["fx_speed"] is not None:
                light.fx_speed = _clamp_int(patch["fx_speed"], 0, 100, "fx_speed")
            if "saved_dim" in patch and patch["saved_dim"] is not None:
                light.saved_dim = _clamp_int(patch["saved_dim"], 1, 100, "saved_dim")

            if "dim" in patch and patch["dim"] is not None:
                new_dim = _clamp_int(patch["dim"], 0, 100, "dim")
                if new_dim > 0 and "saved_dim" not in patch:
                    light.saved_dim = new_dim
                light.dim = 0 if light.flash_mode else new_dim

            entering_flash_mode = False
            if "flash_mode" in patch and patch["flash_mode"] is not None:
                want_fm = bool(patch["flash_mode"])
                if want_fm and not light.flash_mode:
                    entering_flash_mode = True
                    if light.dim > 0 and "saved_dim" not in patch:
                        light.saved_dim = max(1, min(100, light.dim))
                    light.flash_mode = True
                    light.on = True if "on" not in patch else light.on
                    light.dim = 0
                elif not want_fm and light.flash_mode:
                    light.flash_mode = False
                    if "dim" not in patch:
                        light.dim = max(1, min(100, light.saved_dim or 80))
                else:
                    light.flash_mode = want_fm
                    if want_fm:
                        light.dim = 0

            reason = "standby_dim_zero" if (entering_flash_mode or light.flash_mode) else "config"
            if patch.get("action") in ("pair", "unpair"):
                reason = str(patch["action"])
            encoded_frames = _encode_light_state(light, reason=reason)
            snap = light.snapshot()

        return {
            "ok": True,
            "light": snap,
            "encoded_frames": encoded_frames,
        }

    def remove_light(self, light_id: str) -> dict[str, Any]:
        lid = _validate_safe_id(light_id, field_name="light_id")
        with self._lock:
            removed = self._lights.pop(lid, None)
        if removed is None:
            raise BridgeError(f"常亮灯不存在: {lid}", status=404)
        return {"ok": True, "deleted": lid}

    def trigger_flash_pulse(self, group: str = "ALL", fire_cmd: str = "shutter_fire") -> dict[str, Any]:
        norm_group = normalize_group(group, default="ALL")
        fire_code, fire_name = resolve_fire_cmd(fire_cmd)
        now_ms = _now_ms()

        with self._lock:
            lights = list(self._lights.values())

        matched: list[BleLightNode] = []
        for light in lights:
            with light._lock:
                if not light.connected or not light.flash_mode:
                    continue
                if norm_group == "ALL" or light.group == "ALL" or light.group == norm_group:
                    matched.append(light)

        pulses: list[dict[str, Any]] = []
        agg_brand_mask = 0
        max_pulse_ms = 180
        ref_peak_dim = 100
        ref_cct = 5600

        if matched:
            max_pulse_ms = max(l.pulse_ms for l in matched)
            ref_peak_dim = max(1, min(100, matched[0].saved_dim or 80))
            ref_cct = matched[0].cct

        for light in matched:
            with light._lock:
                bmask = int(BRAND_CATALOG[light.brand]["brand_mask"])
                agg_brand_mask |= bmask
                peak = max(1, min(100, int(light.saved_dim or light.dim or 80)))
                cct_100k = max(18, min(100, int(round(light.cct / 100.0))))
                pticks = ms_to_ticks(light.pulse_ms)
                lgid = encode_24g_group_byte(light.group)

                b8_rise_one = B8EventFlashPulse(
                    fire_cmd=fire_code, phase=1, brand_mask=bmask, gid=lgid,
                    dim=peak, cct_100k=cct_100k, pulse_ticks=pticks, mode=1,
                ).encode()
                b8_fall_one = B8EventFlashPulse(
                    fire_cmd=fire_code, phase=0, brand_mask=bmask, gid=lgid,
                    dim=0, cct_100k=cct_100k, pulse_ticks=pticks, mode=0,
                ).encode()

                rising, falling = _encode_light_flash_pulse(light)
                light.pulse_count += 1
                light.last_pulse_ts = now_ms
                _, pos_label = normalize_position(light.position)

                pulses.append({
                    "light_id": light.id,
                    "name": light.name,
                    "brand": light.brand,
                    "brand_label": BRAND_CATALOG[light.brand]["label"],
                    "group": light.group,
                    "group_color": GROUP_COLORS[light.group],
                    "position": light.position,
                    "position_label": pos_label,
                    "peak_dim": peak,
                    "cct": light.cct,
                    "pulse_ms": light.pulse_ms,
                    "pulse_count": light.pulse_count,
                    "last_pulse_ts": light.last_pulse_ts,
                    "rising_frames": rising,
                    "falling_frames": falling,
                    "x3pro_b8_rising_hex": b8_rise_one.hex(" ").upper(),
                    "x3pro_b8_falling_hex": b8_fall_one.hex(" ").upper(),
                })

        if agg_brand_mask == 0:
            agg_brand_mask = int(BrandMask.DEFAULT_FOUR)
        gid_byte = encode_24g_group_byte(norm_group)
        agg_cct_100k = max(18, min(100, int(round(ref_cct / 100.0))))
        agg_ticks = ms_to_ticks(max_pulse_ms)
        b8_rise = B8EventFlashPulse(
            fire_cmd=fire_code, phase=1, brand_mask=agg_brand_mask, gid=gid_byte,
            dim=ref_peak_dim, cct_100k=agg_cct_100k, pulse_ticks=agg_ticks, mode=1,
        ).encode()
        b8_fall = B8EventFlashPulse(
            fire_cmd=fire_code, phase=0, brand_mask=agg_brand_mask, gid=gid_byte,
            dim=0, cct_100k=agg_cct_100k, pulse_ticks=agg_ticks, mode=0,
        ).encode()
        # 协议帧回环核验
        x3pro_decode_frame(b8_rise)
        x3pro_decode_frame(b8_fall)

        return {
            "ok": True,
            "group": norm_group,
            "fire_cmd": fire_name,
            "fire_cmd_hex": f"0x{fire_code:02X}",
            "triggered_count": len(pulses),
            "pulses": pulses,
            "x3pro_b8_frames": {
                "rising_hex": b8_rise.hex(" ").upper(),
                "falling_hex": b8_fall.hex(" ").upper(),
                "rising_compact": b8_rise.hex().upper(),
                "falling_compact": b8_fall.hex().upper(),
                "brand_mask": f"0x{agg_brand_mask:02X}",
                "gid": f"0x{gid_byte:02X}",
                "pulse_ticks": agg_ticks,
            },
            "lights": self.list_lights(),
        }

    def close(self) -> None:
        with self._lock:
            self._lights.clear()
            self._counters.clear()


# --------------------------------------------------------------------------- #
# 2. Type-C 手机直连引闪桥接管理 (UsbCTriggerManager)
# --------------------------------------------------------------------------- #
_USB_VID_MAP: dict[int, tuple[str, str]] = {
    0x0483: ("Godox X3 / X3 Pro (STM32 USB-CDC)", "godox_x3pro"),
    0x2E3C: ("Godox X3 / Artery AT32 USB-CDC", "godox_x3pro"),
    0x303A: ("ESP32-S3 / ESP32-C3 Type-C 协处理器", "esp32_s3"),
    0x1A86: ("CH340/CH343 USB-UART Type-C", "usb_uart_ch340"),
    0x10C4: ("CP210x USB-UART Type-C", "usb_uart_cp210x"),
    0x0403: ("FTDI USB-UART Type-C", "usb_uart_ftdi"),
}

_VALID_USBC_TRANSPORTS = ("webusb", "webserial", "backend_serial", "sim")


def _parse_key_hex(val: Any) -> str:
    if isinstance(val, int) and not isinstance(val, bool):
        kv = val & 0xFFFF
    else:
        s = str(val or "").strip()
        if not s:
            raise BridgeError("密钥不能为空", status=400)
        try:
            kv = int(s, 16) if (s.lower().startswith("0x") or any(c in "abcdefABCDEF" for c in s)) else int(s, 10)
        except ValueError as exc:
            raise BridgeError(f"无法解析密钥 {val!r}", status=400) from exc
    if not (0x0001 <= kv <= 0xFFFE):
        raise BridgeError(f"密钥超出有效范围 0x0001..0xFFFE: 0x{kv:04X}", status=400)
    return f"0x{kv:04X}"


def _encode_public_sync_hex(rf_id: int, key_hex: str, key_enabled: bool) -> str:
    if key_enabled:
        kv = int(key_hex, 16)
        sync_val = (kv ^ (rf_id & 0x7F)) & 0xFFFF
    else:
        sync_val = 50024 // (rf_id + 1)
    return f"0x{sync_val:04X}"


class UsbCTriggerManager:
    """线程安全的 Type-C 手机直连 / PC 串口引闪桥接管理器。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._connected: bool = False
        self._transport: str | None = None
        self._port: str | None = None
        self._device_name: str | None = None
        self._latency_ms: float = 0.0
        self._serial: Any = None
        self._trigger_count: int = 0
        self._last_trigger_ts: int = 0
        self._last_tx_frames: dict[str, Any] | None = None
        self._config: dict[str, Any] = {
            "channel": 1,
            "rf_id": 5,
            "key_hex": "0xD798",
            "key_enabled": True,
            "sync_delay_ms": 0,
            "hybrid_led_flash": True,
            "group": "ALL",
            "power": "1/16",
        }

    def list_ports(self) -> list[dict[str, Any]]:
        ports: list[dict[str, Any]] = []
        if has_pyserial():
            try:
                import serial.tools.list_ports  # type: ignore

                for p in serial.tools.list_ports.comports():
                    vid = getattr(p, "vid", None)
                    pid = getattr(p, "pid", None)
                    desc = str(getattr(p, "description", "") or "")
                    chip_label, recog = _USB_VID_MAP.get(vid or -1, (desc or "USB Serial Device", "generic_serial"))
                    if recog == "generic_serial" and ("godox" in desc.lower() or "x3" in desc.lower()):
                        recog = "godox_x3pro"
                    ports.append({
                        "port": str(p.device),
                        "device_name": chip_label,
                        "description": desc,
                        "manufacturer": str(getattr(p, "manufacturer", "") or ""),
                        "vid": f"0x{vid:04X}" if isinstance(vid, int) else None,
                        "pid": f"0x{pid:04X}" if isinstance(pid, int) else None,
                        "serial_number": str(getattr(p, "serial_number", "") or ""),
                        "recognized_as": recog,
                        "recommended_transport": "backend_serial",
                        "virtual": False,
                    })
            except Exception:  # noqa: BLE001
                pass

        ports.append({
            "port": "SIM-USBC-X3PRO",
            "device_name": "Godox X3 Pro (Type-C 虚拟直连引闪器)",
            "description": "Built-in Virtual Type-C USB-CDC / WebUSB Bridge (Zero-Hardware Demo)",
            "manufacturer": "Godox Studio Sim",
            "vid": "0x0483",
            "pid": "0x5740",
            "serial_number": "SIM-X3PRO-0001",
            "recognized_as": "godox_x3pro",
            "recommended_transport": "sim",
            "virtual": True,
        })
        return ports

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "pyserial_available": has_pyserial(),
                "connected": self._connected,
                "transport": self._transport,
                "port": self._port,
                "device_name": self._device_name,
                "latency_ms": self._latency_ms,
                "trigger_config": dict(self._config),
                "ports": self.list_ports(),
                "trigger_count": self._trigger_count,
                "last_trigger_ts": self._last_trigger_ts,
                "last_tx_frames": self._last_tx_frames,
            }

    def _close_serial_locked(self) -> None:
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:  # noqa: BLE001
                pass
            self._serial = None

    def connect(self, spec: dict[str, Any] | None = None) -> dict[str, Any]:
        cfg = dict(spec or {})
        raw_port = str(cfg.get("port") or "").strip()
        raw_transport = str(cfg.get("transport") or "").strip().lower()

        if not raw_transport:
            if not raw_port or raw_port == "SIM-USBC-X3PRO":
                transport = "sim"
            elif has_pyserial():
                transport = "backend_serial"
            else:
                transport = "sim"
        else:
            transport = raw_transport

        if transport not in _VALID_USBC_TRANSPORTS:
            raise BridgeError(
                f"不支持的 Type-C 连接方式: {transport!r}（可选: {', '.join(_VALID_USBC_TRANSPORTS)}）",
                status=400,
            )

        with self._lock:
            self._close_serial_locked()

            if transport == "backend_serial":
                if not raw_port or raw_port == "SIM-USBC-X3PRO":
                    raise BridgeError("backend_serial 模式必须指定有效物理串口 (如 COM3 / /dev/ttyACM0)", status=400)
                if not has_pyserial():
                    raise BridgeError("当前 Python 环境未安装 pyserial，请改用 sim / webusb / webserial 模式", status=400)
                import serial  # type: ignore

                baud = int(cfg.get("baudrate") or x3pro_uart.X3PRO_UART_BAUD)
                try:
                    ser = serial.Serial(raw_port, baudrate=baud, timeout=0.1)
                except Exception as exc:  # noqa: BLE001
                    raise BridgeError(f"打开 Type-C 串口 {raw_port} 失败: {exc}", status=400) from exc
                self._serial = ser
                self._port = raw_port
                self._device_name = str(cfg.get("device_name") or f"Type-C Serial ({raw_port})")
                self._latency_ms = float(cfg.get("latency_ms") or 2.4)

            elif transport == "webusb":
                self._port = raw_port or "WEBUSB-X3PRO"
                self._device_name = str(cfg.get("device_name") or "Godox X3 Pro (浏览器 WebUSB 直连)")
                self._latency_ms = float(cfg.get("latency_ms") or 1.6)

            elif transport == "webserial":
                self._port = raw_port or "WEBSERIAL-CDC"
                self._device_name = str(cfg.get("device_name") or "USB-CDC (浏览器 WebSerial 直连)")
                self._latency_ms = float(cfg.get("latency_ms") or 2.1)

            else:  # "sim"
                self._port = raw_port or "SIM-USBC-X3PRO"
                self._device_name = str(cfg.get("device_name") or "Godox X3 Pro (Type-C 虚拟直连引闪器)")
                self._latency_ms = float(cfg.get("latency_ms") or 0.8)

            self._transport = transport
            self._connected = True

        return self.get_status()

    def disconnect(self) -> dict[str, Any]:
        with self._lock:
            self._close_serial_locked()
            self._connected = False
            self._transport = None
            self._port = None
            self._device_name = None
            self._latency_ms = 0.0
        return self.get_status()

    def configure(self, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        patch = dict(cfg or {})
        with self._lock:
            if "channel" in patch and patch["channel"] is not None:
                self._config["channel"] = _clamp_int(patch["channel"], 1, 32, "channel")
            if "rf_id" in patch and patch["rf_id"] is not None:
                self._config["rf_id"] = _clamp_int(patch["rf_id"], 0, 99, "rf_id")
            elif "id" in patch and patch["id"] is not None:
                self._config["rf_id"] = _clamp_int(patch["id"], 0, 99, "rf_id")

            key_in = patch.get("key_hex") if patch.get("key_hex") is not None else patch.get("key")
            if key_in is not None and str(key_in).strip() != "":
                self._config["key_hex"] = _parse_key_hex(key_in)

            if "key_enabled" in patch and patch["key_enabled"] is not None:
                self._config["key_enabled"] = bool(patch["key_enabled"])
            if "sync_delay_ms" in patch and patch["sync_delay_ms"] is not None:
                self._config["sync_delay_ms"] = _clamp_int(patch["sync_delay_ms"], -100, 200, "sync_delay_ms")
            if "hybrid_led_flash" in patch and patch["hybrid_led_flash"] is not None:
                self._config["hybrid_led_flash"] = bool(patch["hybrid_led_flash"])
            if "group" in patch and patch["group"] is not None:
                self._config["group"] = normalize_group(patch["group"], default="ALL")
            if "power" in patch and patch["power"] is not None:
                self._config["power"] = str(patch["power"]).strip() or self._config["power"]

            # 若物理串口打开，可选同步下发 0xB0 + 0xB5 配置帧
            if self._connected and self._transport == "backend_serial" and self._serial is not None:
                try:
                    b0 = B0GlobalConfig(
                        enable=int(EngineEnableFlags.DEFAULT_ALL),
                        brand_mask=int(BrandMask.DEFAULT_FOUR),
                        sync_mode=int(FlashSyncMode.HYBRID if self._config["hybrid_led_flash"] else FlashSyncMode.OFF),
                    ).encode()
                    b5 = B5FlashSyncConfig(
                        pulse_ticks=ms_to_ticks(180),
                        peak_dim=100,
                        peak_cct_100k=kelvin_to_cct_100k(5600),
                        base_dim=0,
                        base_cct_100k=kelvin_to_cct_100k(5600),
                        flags=int(FlashSyncFlags.BLOCK_PREFLASH),
                        sync_gid=encode_24g_group_byte(self._config["group"]),
                    ).encode()
                    self._serial.write(b0 + b5)
                    self._serial.flush()
                except Exception:  # noqa: BLE001
                    pass

        return self.get_status()

    def trigger(
        self,
        spec: dict[str, Any] | None = None,
        *,
        ble_mgr: BleLightManager | None = None,
        sim_manager: Any = None,
    ) -> dict[str, Any]:
        req = dict(spec or {})
        fire_cmd_in = req.get("fire_cmd") or req.get("action") or "shutter_fire"
        cmd_code, fire_name = resolve_fire_cmd(fire_cmd_in)

        with self._lock:
            ch = _clamp_int(req.get("channel", self._config["channel"]), 1, 32, "channel")
            rf_id = _clamp_int(req.get("rf_id", self._config["rf_id"]), 0, 99, "rf_id")
            group = normalize_group(req.get("group"), default=self._config["group"])
            hybrid = bool(req.get("hybrid_led_flash", self._config["hybrid_led_flash"]))
            sync_delay_ms = _clamp_int(req.get("sync_delay_ms", self._config["sync_delay_ms"]), -100, 200, "sync_delay_ms")
            key_hex = self._config["key_hex"]
            key_enabled = bool(self._config["key_enabled"])
            hue = _clamp_int(req.get("hue", 0), 0, 360, "hue")
            sat = _clamp_int(req.get("sat", 100), 0, 100, "sat")
            fx_grp = _clamp_int(req.get("fx_grp", 0), 0, 255, "fx_grp")
            fx_sub = _clamp_int(req.get("fx_sub", 0), 0, 255, "fx_sub")

            # 1) 构造标准 X3 Pro 0xF0 0xB2 (CRC-8/MAXIM-DOW) + 4B 极速引闪帧 FA <cmd_code> <ch> <id>
            b2_frame = B2RealtimeHsiFxFlash(
                hue=hue,
                sat=sat,
                fx_grp=fx_grp,
                fx_sub=fx_sub,
                single_flash_trig=1,
            ).encode()
            x3pro_decode_frame(b2_frame)
            fast_4b_frame = bytes([0xFA, cmd_code & 0xFF, ch & 0xFF, rf_id & 0xFF])

            serial_written = False
            serial_error: str | None = None
            if self._connected and self._transport == "backend_serial" and self._serial is not None:
                try:
                    self._serial.write(b2_frame + fast_4b_frame)
                    self._serial.flush()
                    serial_written = True
                except Exception as exc:  # noqa: BLE001
                    serial_error = str(exc)

            self._trigger_count += 1
            now_ms = _now_ms()
            self._last_trigger_ts = now_ms
            usbc_frames = {
                "x3pro_b2_hex": b2_frame.hex(" ").upper(),
                "x3pro_b2_compact": b2_frame.hex().upper(),
                "x3pro_b2_bytes": list(b2_frame),
                "fast_4b_hex": fast_4b_frame.hex(" ").upper(),
                "fast_4b_compact": fast_4b_frame.hex().upper(),
                "fast_4b_bytes": list(fast_4b_frame),
                "serial_written": serial_written,
                "serial_error": serial_error,
            }
            self._last_tx_frames = usbc_frames
            transport_cur = self._transport or "sim"
            port_cur = self._port or "SIM-USBC-X3PRO"
            connected_cur = self._connected

        # 2) 若开启 hybrid_led_flash，立即在锁外联动 BleLightManager 触发所有开启 flash_mode 的常亮灯脉冲
        ble_res: dict[str, Any] | None = None
        if hybrid and ble_mgr is not None:
            ble_res = ble_mgr.trigger_flash_pulse(group=group, fire_cmd=fire_name)

        # 3) 若 sim_manager 已惰性初始化且存在引闪器节点，同步触发 2.4G 射频总线引闪
        rf_frames: list[dict[str, Any]] = []
        sim_triggered = False
        sim_trigger_node: str | None = None
        if sim_manager is not None:
            try:
                st = sim_manager.studio_state()
                nodes = st.get("nodes") or []
                trig_node = next((n for n in nodes if n.get("kind") == "trigger"), None)
                if trig_node is not None:
                    sim_trigger_node = str(trig_node["node_id"])
                    act_name = fire_name if fire_name in (
                        "test_fire", "shutter_fire", "hss_fire", "preflash", "multi_fire"
                    ) else "shutter_fire"
                    sim_out = sim_manager.node_action(sim_trigger_node, act_name, {"group": group})
                    rf_frames = list(sim_out.get("frames") or [])
                    sim_triggered = True
            except Exception as exc:  # noqa: BLE001
                rf_frames.append({"ok": False, "error": str(exc)})

        if not rf_frames:
            sync_hex = _encode_public_sync_hex(rf_id, key_hex, key_enabled)
            payload_24g = bytes([0xD5, cmd_code & 0xFF, 0x00, 0x00])
            rf_frames.append({
                "source": "usbc_preview",
                "channel": ch,
                "rf_id": rf_id,
                "sync_hex": sync_hex,
                "payload_hex": payload_24g.hex().upper(),
                "fire_cmd": fire_name,
                "group": group,
            })

        return {
            "ok": True,
            "connected": connected_cur,
            "transport": transport_cur,
            "port": port_cur,
            "fire_cmd": fire_name,
            "cmd_code_hex": f"0x{cmd_code:02X}",
            "channel": ch,
            "rf_id": rf_id,
            "group": group,
            "sync_delay_ms": sync_delay_ms,
            "hybrid_led_flash": hybrid,
            "trigger_count": self._trigger_count,
            "ts": now_ms,
            "usbc_frames": usbc_frames,
            "ble_pulse": ble_res,
            "rf_frames": rf_frames,
            "sim_triggered": sim_triggered,
            "sim_trigger_node": sim_trigger_node,
        }

    def close(self) -> None:
        self.disconnect()


# --------------------------------------------------------------------------- #
# HTTP 路由分发器（供 studio/server.py 调用）
# --------------------------------------------------------------------------- #
def handle_ble_request(
    manager: BleLightManager,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    m = method.upper()
    data = body if isinstance(body, dict) else {}
    rel = path[len("/api/ble/"):].strip("/") if path.startswith("/api/ble/") else ""
    parts = [p for p in rel.split("/") if p]

    if m == "GET":
        if rel == "status":
            return 200, manager.get_status()
        if rel == "amaran/import-db":
            try:
                info = amaran_mesh.load_amaran_db()
                return 200, {"ok": True, "available": True, **info}
            except FileNotFoundError as exc:
                return 200, {"ok": True, "available": False, "message": str(exc), "lights": []}
            except Exception as exc:  # noqa: BLE001
                raise BridgeError(f"读取 amaran.db 失败: {exc}", status=400) from exc
        raise BridgeError(f"未知 BLE GET 接口: {path}", status=404)

    if m == "POST":
        if rel == "scan":
            return 200, manager.scan(timeout=data.get("timeout", 4.0), brand=data.get("brand", "all"))
        if rel == "lights":
            return 200, manager.add_or_connect_light(data)
        if rel == "flash_pulse":
            return 200, manager.trigger_flash_pulse(
                group=data.get("group", "ALL"),
                fire_cmd=data.get("fire_cmd", "shutter_fire"),
            )
        if len(parts) == 3 and parts[0] == "lights":
            light_id, sub = parts[1], parts[2]
            if sub == "config":
                return 200, manager.update_light(light_id, data)
            if sub == "delete":
                return 200, manager.remove_light(light_id)
        raise BridgeError(f"未知 BLE POST 接口: {path}", status=404)

    if m == "DELETE":
        if len(parts) == 2 and parts[0] == "lights":
            return 200, manager.remove_light(parts[1])
        raise BridgeError(f"未知 BLE DELETE 接口: {path}", status=404)

    raise BridgeError(f"不支持的 HTTP 方法: {m}", status=405)


def handle_usbc_request(
    usbc_mgr: UsbCTriggerManager,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    *,
    ble_mgr: BleLightManager | None = None,
    sim_manager: Any = None,
) -> tuple[int, dict[str, Any]]:
    m = method.upper()
    data = body if isinstance(body, dict) else {}
    rel = path[len("/api/usbc/"):].strip("/") if path.startswith("/api/usbc/") else ""

    if m == "GET":
        if rel == "status":
            return 200, usbc_mgr.get_status()
        raise BridgeError(f"未知 Type-C GET 接口: {path}", status=404)

    if m == "POST":
        if rel == "connect":
            return 200, usbc_mgr.connect(data)
        if rel == "disconnect":
            return 200, usbc_mgr.disconnect()
        if rel == "config":
            return 200, usbc_mgr.configure(data)
        if rel == "trigger":
            return 200, usbc_mgr.trigger(data, ble_mgr=ble_mgr, sim_manager=sim_manager)
        raise BridgeError(f"未知 Type-C POST 接口: {path}", status=404)

    raise BridgeError(f"不支持的 HTTP 方法: {m}", status=405)


__all__ = [
    "BRAND_CATALOG",
    "GROUP_COLORS",
    "POSITIONS",
    "BridgeError",
    "BleLightNode",
    "BleLightManager",
    "UsbCTriggerManager",
    "has_bleak",
    "has_pyserial",
    "normalize_brand",
    "normalize_group",
    "encode_24g_group_byte",
    "normalize_position",
    "normalize_transport",
    "resolve_fire_cmd",
    "handle_ble_request",
    "handle_usbc_request",
]
