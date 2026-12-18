# -*- coding: utf-8 -*-
"""原厂固件读取、多格式容器自动剥离与内存补丁镜像 LRU 缓存。

彻底消除固定设备白名单：动态遍历 `keypatch.devices.list_devices()` 全部已注册设备
（支持 14 台既有设备及后续 100+ 台官网新增 ARM/DfuSe/G3/FRI 设备零配置接入）。
"""
from __future__ import annotations

import hashlib
import importlib
import inspect
import os
import sys
import threading
from collections import OrderedDict
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
STUDIO_DIR = os.path.dirname(HERE)
REPO_ROOT = os.path.dirname(STUDIO_DIR)
KEYPATCH_DIR = os.path.join(REPO_ROOT, "keypatch")

if KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, KEYPATCH_DIR)

import common as kp_common  # noqa: E402
import devices as kp_devices  # noqa: E402
from . import family_bridge  # noqa: E402

try:
    import container as kp_container  # noqa: E402
except Exception:  # noqa: BLE001
    kp_container = None

try:
    import dfuse as kp_dfuse  # noqa: E402
except Exception:  # noqa: BLE001
    kp_dfuse = None

try:
    import fri as kp_fri  # noqa: E402
except Exception:  # noqa: BLE001
    kp_fri = None


# Tier-1 全机模拟器设备集合
TIER1_DEVICES: frozenset[str] = frozenset(("ad100", "ad200", "x3c", "x3s"))

# 既有 10 台专属 Tier-2 设备集合（保持 exec_mode="unicorn_func" 向后兼容；
# 其余任意新设备若具备 Unicorn 能力则走通用适配器并标注 exec_mode="core_uc"）
LEGACY_TIER2_DEVICES: frozenset[str] = frozenset((
    "ad300",
    "v1c",
    "v1s",
    "v860iiic",
    "v860iiis",
    "x3pro",
    "x3pros",
    "x2tc",
    "x2ts",
    "ad200proii_mask",
))

# 精选元数据覆盖表（仅为特化设备补充精确细节；不在表中的 100+ 新设备全部自动推断！）
KNOWN_PROFILES: dict[str, dict[str, Any]] = {
    "ad100": {
        "nominal_tier": 1,
        "arch": "Cortex-M0",
        "switch_label": "C.Fn 第7项 KEY (RAM 0x20000486)",
        "dual_send": False,
        "screen_type": "oled_128x64_1bpp",
        "panel_style": "oled_128x64",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "flash",
    },
    "ad200": {
        "nominal_tier": 1,
        "arch": "Cortex-M0",
        "switch_label": "C.Fn F8 (RAM 0x2000041F)",
        "dual_send": False,
        "screen_type": "segment_16b",
        "panel_style": "seg_lcd_ad200",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "flash",
    },
    "x3c": {
        "nominal_tier": 1,
        "arch": "Cortex-M4",
        "switch_label": "触屏 设置→KEY模式→KEY ON/OFF (RAM 0x20000056 掉电记忆，同步支持长按拨轮)",
        "dual_send": True,
        "screen_type": "lcd_368x448_rgb565",
        "panel_style": "amoled_touch",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "trigger",
    },
    "x3s": {
        "nominal_tier": 1,
        "arch": "Cortex-M4",
        "switch_label": "触屏 设置→KEY模式→KEY ON/OFF (RAM 0x20000056 掉电记忆，同步支持长按拨轮)",
        "dual_send": True,
        "screen_type": "oled_touch_summary",
        "panel_style": "amoled_touch",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "trigger",
    },
    "ad300": {
        "nominal_tier": 2,
        "arch": "Cortex-M0",
        "switch_label": "C.Fn F8 (RAM 0x20000493)",
        "dual_send": False,
        "screen_type": "lcd_status",
        "panel_style": "dot_matrix_flash",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "flash",
    },
    "v1c": {
        "nominal_tier": 2,
        "arch": "Cortex-M0",
        "switch_label": "C.Fn 独立 KEY 项 OFF/ON/AR",
        "dual_send": False,
        "screen_type": "lcd_status",
        "panel_style": "dot_matrix_flash",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "flash",
    },
    "v1s": {
        "nominal_tier": 2,
        "arch": "Cortex-M0",
        "switch_label": "C.Fn 独立 KEY 项 OFF/ON/AR",
        "dual_send": False,
        "screen_type": "lcd_status",
        "panel_style": "dot_matrix_flash",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "flash",
    },
    "v860iiic": {
        "nominal_tier": 2,
        "arch": "Cortex-M0",
        "switch_label": "C.Fn 独立 KEY 项 OFF/ON/AR",
        "dual_send": False,
        "screen_type": "lcd_status",
        "panel_style": "dot_matrix_flash",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "flash",
    },
    "v860iiis": {
        "nominal_tier": 2,
        "arch": "Cortex-M0",
        "switch_label": "C.Fn 独立 KEY 项 OFF/ON/AR",
        "dual_send": False,
        "screen_type": "lcd_status",
        "panel_style": "dot_matrix_flash",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "flash",
    },
    "x3pro": {
        "nominal_tier": 2,
        "arch": "Cortex-M4",
        "switch_label": "触屏 设置→KEY模式→OFF/ON/抗重放 (SETTINGS[2] 掉电记忆，同步支持长按 PA6)",
        "dual_send": True,
        "screen_type": "oled_touch_summary",
        "panel_style": "amoled_touch",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "trigger",
    },
    "x3pros": {
        "nominal_tier": 2,
        "arch": "Cortex-M4",
        "switch_label": "触屏 设置→KEY模式→OFF/ON/抗重放 (SETTINGS[2] 掉电记忆，支持长按 PA6 / mode=id99)",
        "dual_send": True,
        "screen_type": "oled_touch_summary",
        "panel_style": "amoled_touch",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "trigger",
    },
    "x2tc": {
        "nominal_tier": 2,
        "arch": "Cortex-M0",
        "switch_label": "C.Fn 第 18 项独立 KEY=OFF/ON/AR (RAM 0x200009C9，内置G3容器)",
        "dual_send": False,
        "screen_type": "lcd_status",
        "panel_style": "dot_matrix_trigger",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "trigger",
    },
    "x2ts": {
        "nominal_tier": 2,
        "arch": "Cortex-M4",
        "switch_label": "C.Fn 第 18 项独立 KEY=OFF/ON/AR (RAM 0x200203F1)",
        "dual_send": False,
        "screen_type": "lcd_status",
        "panel_style": "dot_matrix_trigger",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "trigger",
    },
    "ad200proii_mask": {
        "nominal_tier": 2,
        "arch": "Cortex-M4",
        "switch_label": "主菜单第 16 项独立 KEY=OFF/ON/AR (settings+0x0E)",
        "dual_send": False,
        "screen_type": "lcd_status",
        "panel_style": "color_lcd",
        "key_flag_on": 1,
        "key_flag_off": 0,
        "default_kind": "flash",
    },
}

# 向后兼容别名
DEVICE_PROFILES = KNOWN_PROFILES

# 硬件能力标签前缀表（用于自动推导 has_bluetooth / is_touch / supports_1024 / supports_led_ctrl）
_BT_FLASH_PREFIXES: tuple[str, ...] = (
    "v100",
    "v480",
    "ad300proii",
    "ad400proii",
    "ad600proii",
    "ad600bmii",
    "ad200proii",
    "it30pro",
    "it32",
    "luxmaster",
    "v1midn",
    "v1pro",
)
_BT_TRIGGER_PREFIXES: tuple[str, ...] = ("x3", "xpro2", "x2t")
_TOUCH_PREFIXES: tuple[str, ...] = ("x3", "v100", "v480", "it30pro", "it32")


def infer_capabilities(device_id: str, kind: str = "flash") -> dict[str, bool]:
    """根据设备 ID 与类型推导硬件能力标签。"""
    did = str(device_id or "").strip().lower()
    k = str(kind or "flash").strip().lower()
    bt_flash = did.startswith(_BT_FLASH_PREFIXES)
    has_bluetooth = bt_flash or did.startswith(_BT_TRIGGER_PREFIXES)
    is_touch = did.startswith(_TOUCH_PREFIXES)
    supports_1024 = (k == "flash")
    supports_led_ctrl = bt_flash or did.startswith("x3")
    return {
        "has_bluetooth": has_bluetooth,
        "is_touch": is_touch,
        "supports_1024": supports_1024,
        "supports_led_ctrl": supports_led_ctrl,
    }


def unicorn_available() -> bool:
    try:
        import unicorn  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def infer_panel_style(device_id: str, info: dict[str, Any] | None = None) -> str:
    """为任意设备推断前端屏幕外观 panel_style。

    可选值：
    - oled_128x64        : AD100 Pro 128×64 1bpp 单色 OLED
    - seg_lcd_ad200      : AD200 Pro 16B 段码 LCD
    - amoled_touch       : X3 / X3 Pro / V100 / V480 / iT30 / iT32 等触屏 AMOLED
    - color_lcd          : AD200ProII / AD400ProII / AD600ProII / AD1200Pro / V1Pro / QTII 等彩屏
    - mini_receiver      : X1R / XTR16 / XT16 / XR 等微型接收器
    - dot_matrix_trigger : X2T / XPro / XProII / X1T / XT32 等点阵引闪器
    - dot_matrix_flash   : AD300 / V1 / V860 / TT685 / TT350 / V350 / SK / MS 等点阵闪光灯
    """
    meta = info or {}
    explicit = meta.get("panel_style")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()

    did = str(device_id or "").lower()
    if did in KNOWN_PROFILES and "panel_style" in KNOWN_PROFILES[did]:
        return KNOWN_PROFILES[did]["panel_style"]

    model = str(meta.get("model") or meta.get("name") or did).lower()
    kind = str(meta.get("kind") or "flash").lower()

    if did == "ad100" or "ad100" in did:
        return "oled_128x64"
    if did == "ad200":
        return "seg_lcd_ad200"

    # 微型接收器
    if (
        kind == "receiver"
        or did.startswith(("x1r", "xtr", "xr", "xt16"))
        or "receiver" in model
        or "接收器" in model
    ):
        return "mini_receiver"

    # 点阵引闪器家族（优先于 proii/pro2 判断，避免 XProII 被误判为彩屏灯）
    if did.startswith(("xpro", "x2t", "x1t", "xt32", "xt16")) and not did.startswith("x3"):
        return "dot_matrix_trigger"

    # AMOLED 触屏家族：X3 全系 / X3 Pro 全系 / V100 / V480 / iT30 / iT32
    if (
        did.startswith(("x3", "v100", "v480", "it30", "it32"))
        or "amoled" in model
        or "touch" in model
        or "触屏" in model
    ):
        return "amoled_touch"

    # 彩色大屏家族：Pro II 闪光灯 / AD1200 / V1Pro / P2400
    if (
        (kind != "trigger" and ("proii" in did or "pro2" in did or "pro ii" in model or "pro_ii" in did))
        or did.startswith(("ad1200", "ad600proii", "ad400proii", "ad200proii", "v1pro", "p2400"))
        or "彩屏" in model
        or "color" in model
    ):
        return "color_lcd"

    if kind == "trigger":
        return "dot_matrix_trigger"
    return "dot_matrix_flash"


def detect_uc_capability(mod) -> str | None:
    """自动检测设备模块是否具备真机 Unicorn 执行能力，返回适配器标识或 None。"""
    if mod is None:
        return None
    if callable(getattr(mod, "sim_eval_sync", None)):
        return "sim_eval_sync"
    if callable(getattr(mod, "_uc_run", None)) and hasattr(mod, "TX4") and hasattr(mod, "SYNC_FN"):
        return "uc_x3pro"
    if callable(getattr(mod, "_uc_core_run", None)) and hasattr(mod, "SEND_SHORT"):
        return "uc_x3core"
    if callable(getattr(mod, "_uc_run", None)) and hasattr(mod, "SEND_SHORT"):
        return "uc_x3c_style"
    if callable(getattr(mod, "_uc_run_sync_fn", None)):
        return "uc_run_sync_fn"
    if callable(getattr(mod, "_uc_run_sync", None)):
        return "uc_run_sync"
    if callable(getattr(mod, "_run_sync", None)):
        return "run_sync"
    # 通用地址级 Unicorn Harness：只要声明了 SYNC_FN/SYNC_FUNC + KEY_FLAG_ADDR/SETTINGS_BASE + WRITE_REG
    has_sync = isinstance(getattr(mod, "SYNC_FN", getattr(mod, "SYNC_FUNC", None)), int)
    has_flag = isinstance(getattr(mod, "KEY_FLAG_ADDR", None), int)
    has_wreg = isinstance(getattr(mod, "WRITE_REG", getattr(mod, "HELPER_REG_WRITE", None)), int)
    if has_sync and has_flag and has_wreg:
        return "generic_sync_fn"
    # 9 大共用家族引擎（107 台官网新增 ARM / ATxmega AVR 设备零配置接入真实机器码执行）
    fname, _spec = family_bridge.detect_family(mod)
    if fname is not None:
        return "family:" + fname
    return None


def _freeze_options(options: dict | None) -> tuple:
    if not options or not isinstance(options, dict):
        return ()
    return tuple(sorted((str(k), repr(v)) for k, v in options.items()))


def _call_apply_with_options(mod, raw: bytes, key: int, options: dict | None = None):
    """兼容调用 mod.apply(raw, key[, options=...])：若模块支持 options 或关键字参数则透传。"""
    apply_fn = mod.apply
    if not options:
        return apply_fn(raw, key)
    params = inspect.signature(apply_fn).parameters
    if "options" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return apply_fn(raw, key, options=options)
    # 旧模块直接声明 mode、full 等形参。非法组合和补丁异常必须原样传回。
    return apply_fn(raw, key, **options)


def _load_optional_keypatch_mod(name: str):
    """按需尝试导入 keypatch 下的可选解析库（如 dfuse / fri / container）。"""
    try:
        return importlib.import_module(name)
    except Exception:  # noqa: BLE001
        return None


def unpack_firmware_container(image: bytes, mod=None) -> tuple[bytes, dict[str, Any]]:
    """自动识别并剥离任意内置容器（模块钩子 / ST DfuSe .dfu / G1 .fri / G3 V2.0）。

    返回 (payload_bytes, extra_meta)。若是裸固件则原样返回。
    """
    extra: dict[str, Any] = {}
    if not image:
        return image, extra

    # 1. 设备模块自带解包函数（如 x2tc.split_container / unpack / extract_payload）
    if mod is not None:
        for fn_name in ("split_container", "unpack_container", "extract_payload", "unpack"):
            fn = getattr(mod, fn_name, None)
            if callable(fn):
                try:
                    res = fn(image)
                    if isinstance(res, dict) and isinstance(res.get("payload"), (bytes, bytearray)):
                        extra["container_stripped"] = True
                        extra["container_type"] = res.get("type") or fn_name
                        if isinstance(res.get("base_addr"), int):
                            extra["base_addr"] = res["base_addr"]
                        return bytes(res["payload"]), extra
                    if isinstance(res, tuple) and res and isinstance(res[0], (bytes, bytearray)):
                        extra["container_stripped"] = True
                        extra["container_type"] = fn_name
                        return bytes(res[0]), extra
                    if isinstance(res, (bytes, bytearray)):
                        extra["container_stripped"] = True
                        extra["container_type"] = fn_name
                        return bytes(res), extra
                except Exception:  # noqa: BLE001
                    pass

    # 2. ST DfuSe v1.1a (.dfu) 容器
    dfu_mod = kp_dfuse or _load_optional_keypatch_mod("dfuse")
    if dfu_mod is not None and callable(getattr(dfu_mod, "is_dfuse", None)):
        try:
            if dfu_mod.is_dfuse(image, check_crc=False):
                parsed = dfu_mod.unpack_dfu(image, verify_crc=False)
                payload = bytes(parsed.get("payload") or b"")
                if payload:
                    extra["container_stripped"] = True
                    extra["container_type"] = "dfuse"
                    if isinstance(parsed.get("base_addr"), int):
                        extra["base_addr"] = parsed["base_addr"]
                    extra["payload_size"] = len(payload)
                    return payload, extra
        except Exception:  # noqa: BLE001
            pass

    # 3. Godox G1 .fri 容器（若 keypatch/fri.py 已接入）
    fri_mod = kp_fri or _load_optional_keypatch_mod("fri")
    if fri_mod is not None:
        is_fri = getattr(fri_mod, "is_fri", None)
        unpack_fri = (
            getattr(fri_mod, "unpack_fri", None)
            or getattr(fri_mod, "unpack", None)
            or getattr(fri_mod, "decrypt_fri", None)
        )
        if callable(unpack_fri):
            try:
                should = is_fri(image) if callable(is_fri) else False
                if should:
                    res = unpack_fri(image)
                    if isinstance(res, dict) and isinstance(res.get("payload"), (bytes, bytearray)):
                        extra["container_stripped"] = True
                        extra["container_type"] = "fri"
                        if isinstance(res.get("base_addr"), int):
                            extra["base_addr"] = res["base_addr"]
                        return bytes(res["payload"]), extra
                    if isinstance(res, (bytes, bytearray)):
                        extra["container_stripped"] = True
                        extra["container_type"] = "fri"
                        return bytes(res), extra
            except Exception:  # noqa: BLE001
                pass

    # 4. Godox G3 V2.0 容器（末尾 8B 魔数 aa55669977882233）
    g3_mod = kp_container or _load_optional_keypatch_mod("container")
    if g3_mod is not None and callable(getattr(g3_mod, "verify", None)):
        try:
            magic = getattr(g3_mod, "MAGIC", b"\xaa\x55\x66\x99\x77\x88\x22\x33")
            if len(image) > 32 and image.endswith(magic):
                v = g3_mod.verify(image)
                if v.get("payload", 0) > 0:
                    plen = int(v["payload"])
                    extra["container_stripped"] = True
                    extra["container_type"] = "g3_v2"
                    extra["payload_size"] = plen
                    return image[:plen], extra
        except Exception:  # noqa: BLE001
            pass

    return image, extra


class FirmwareStore:
    """线程安全的全系固件读取 + 补丁镜像 LRU 缓存 + 动态设备档案推导。"""

    def __init__(self, max_cache: int = 64):
        self._lock = threading.RLock()
        self._max_cache = max(8, int(max_cache))
        self._orig_cache: dict[str, bytes] = {}
        self._patched_cache: OrderedDict[tuple, tuple[bytes, dict]] = OrderedDict()

    def device_ids(self) -> list[str]:
        """动态返回 keypatch/devices 当前全部已注册设备 ID（支持运行时新增）。"""
        return list(getattr(kp_devices, "DEVICE_IDS", []) or [])

    def get_module(self, device_id: str):
        return kp_devices.get(device_id)

    def get_profile(self, device_id: str, info_override: dict | None = None) -> dict[str, Any]:
        """动态生成任意设备的仿真档案：优先 KNOWN_PROFILES + DEVICE 元数据自动推断。"""
        mod = self.get_module(device_id)
        info = dict(getattr(mod, "DEVICE", {}) or {}) if mod is not None else {}
        if info_override:
            info.update(info_override)

        base_prof = dict(KNOWN_PROFILES.get(device_id) or {})
        fname, fspec = family_bridge.detect_family(mod)
        fmeta = family_bridge.get_family_metadata(fname, fspec) if fname is not None else {}
        kind = info.get("kind") or base_prof.get("default_kind") or "flash"
        panel_style = infer_panel_style(device_id, info)

        # switch_label：优先使用设备模块自己声明的 usage.toggle（对 100+ 新设备极准确）
        usage = info.get("usage")
        usage_toggle = usage.get("toggle") if isinstance(usage, dict) else None
        switch_label = base_prof.get("switch_label") or usage_toggle or "密钥开关"

        # dual_send：自动结合模块常量、家族元数据、notes、usage 判断
        notes_text = str(info.get("notes") or "")
        usage_text = str(usage or "")
        if "dual_send" in base_prof:
            dual_send = bool(base_prof["dual_send"])
        elif "dual_send" in fmeta:
            dual_send = bool(fmeta["dual_send"])
        elif mod is not None and bool(getattr(mod, "DUAL_SEND", False)):
            dual_send = True
        elif kind == "trigger" and ("双发" in notes_text or "双发" in usage_text):
            dual_send = True
        else:
            dual_send = False

        # arch 推断
        base_addr = info.get("base")
        arch = info.get("arch") or base_prof.get("arch") or fmeta.get("arch")
        if not arch:
            if (isinstance(base_addr, int) and base_addr >= 0x08020000) or panel_style in ("amoled_touch", "color_lcd"):
                arch = "Cortex-M4"
            else:
                arch = "Cortex-M0"

        # screen_type
        screen_type = base_prof.get("screen_type")
        if not screen_type:
            if panel_style == "oled_128x64":
                screen_type = "oled_128x64_1bpp"
            elif panel_style == "seg_lcd_ad200":
                screen_type = "segment_16b"
            elif panel_style == "amoled_touch":
                screen_type = "oled_touch_summary"
            else:
                screen_type = "lcd_status"

        # key_flag_on / off 推断
        if "key_flag_on" in base_prof:
            flag_on = int(base_prof["key_flag_on"])
        elif "key_flag_on" in fmeta:
            flag_on = int(fmeta["key_flag_on"])
        elif mod is not None and isinstance(getattr(mod, "KEY_FLAG_ON_VALUE", None), int):
            flag_on = int(getattr(mod, "KEY_FLAG_ON_VALUE"))
        elif mod is not None and isinstance(getattr(mod, "MODE_THRESHOLD", None), int):
            flag_on = int(getattr(mod, "MODE_THRESHOLD"))
        else:
            flag_on = 1
        if "key_flag_off" in base_prof:
            flag_off = int(base_prof["key_flag_off"])
        elif "key_flag_off" in fmeta:
            flag_off = int(fmeta["key_flag_off"])
        else:
            flag_off = 0

        # nominal_tier
        if device_id in TIER1_DEVICES:
            nom_tier = 1
        elif detect_uc_capability(mod) is not None:
            nom_tier = 2
        else:
            nom_tier = 3

        caps = infer_capabilities(device_id, kind)

        return {
            "tier": nom_tier,
            "nominal_tier": nom_tier,
            "arch": arch,
            "switch_label": switch_label,
            "dual_send": dual_send,
            "screen_type": screen_type,
            "panel_style": panel_style,
            "key_flag_on": flag_on,
            "key_flag_off": flag_off,
            "default_kind": kind,
            "uc_cap": detect_uc_capability(mod),
            **caps,
        }

    def resolve_image_path(self, device_id: str) -> str | None:
        mod = self.get_module(device_id)
        if mod is None:
            return None
        info = getattr(mod, "DEVICE", {}) or {}
        rel = info.get("image") or ""
        if not rel:
            return None
        return rel if os.path.isabs(rel) else os.path.normpath(os.path.join(REPO_ROOT, rel))

    def get_original(self, device_id: str) -> bytes | None:
        with self._lock:
            if device_id in self._orig_cache:
                return self._orig_cache[device_id]
            path = self.resolve_image_path(device_id)
            if not path or not os.path.isfile(path):
                return None
            with open(path, "rb") as fh:
                data = fh.read()
            self._orig_cache[device_id] = data
            return data

    def get_image(
        self,
        device_id: str,
        firmware_mode: str = "patched",
        key: int = 0xD798,
        options: dict | None = None,
    ) -> tuple[bytes | None, dict]:
        """返回 (image_bytes_or_None, meta_dict)。支持透传可选 options。"""
        mode = "original" if str(firmware_mode).lower() == "original" else "patched"
        orig = self.get_original(device_id)
        if orig is None:
            return None, {
                "available": False,
                "firmware_mode": mode,
                "reason": "原厂固件未就位",
            }
        if mode == "original":
            return orig, {
                "available": True,
                "firmware_mode": "original",
                "size": len(orig),
                "sha256": hashlib.sha256(orig).hexdigest(),
                "patch_count": 0,
                "key": key,
            }

        k_int = kp_common.validate_key(int(key))
        cache_key = (device_id, k_int, _freeze_options(options))
        with self._lock:
            cached = self._patched_cache.get(cache_key)
            if cached is not None:
                self._patched_cache.move_to_end(cache_key)
                return cached[0], dict(cached[1])

        mod = self.get_module(device_id)
        if mod is None:
            return None, {"available": False, "firmware_mode": mode, "reason": "未知设备模块"}
        patched, patch_log = _call_apply_with_options(mod, orig, k_int, options=options)
        meta = {
            "available": True,
            "firmware_mode": "patched",
            "size": len(patched),
            "sha256": hashlib.sha256(patched).hexdigest(),
            "patch_count": len(patch_log or []),
            "key": k_int,
            "options": dict(options) if isinstance(options, dict) else {},
        }
        with self._lock:
            self._patched_cache[cache_key] = (patched, meta)
            self._patched_cache.move_to_end(cache_key)
            while len(self._patched_cache) > self._max_cache:
                self._patched_cache.popitem(last=False)
        return patched, dict(meta)

    def get_flash_payload(
        self,
        device_id: str,
        firmware_mode: str = "patched",
        key: int = 0xD798,
        options: dict | None = None,
    ) -> tuple[bytes | None, dict]:
        """获取可直接映射进 Flash 的裸镜像（自动识别剥离 G3 V2.0 / DfuSe .dfu / FRI 容器）。"""
        image, meta = self.get_image(device_id, firmware_mode=firmware_mode, key=key, options=options)
        if image is None:
            return None, meta
        mod = self.get_module(device_id)
        payload, extra = unpack_firmware_container(image, mod=mod)
        if extra:
            meta = dict(meta)
            meta.update(extra)
        return payload, meta

    def classify_execution(self, device_id: str, fw_ready: bool, has_uc: bool, mod=None) -> tuple[int, str, str | None]:
        """返回 (tier, exec_mode, uc_cap)。

        - Tier-1 4 台（ad100/ad200/x3c/x3s）：(1, "unicorn_full", "tier1")
        - 既有 10 台专属 Tier-2：(2, "unicorn_func", cap)
        - 其余任意 100+ 新设备且模块具备真机 Unicorn 能力：(2, "core_uc", cap)
        - 缺固件 / 无 Unicorn / 无 Unicorn 钩子：(3, "protocol_model", None)
        """
        if mod is None:
            mod = self.get_module(device_id)
        if not fw_ready:
            return 3, "protocol_model", None
        cap = detect_uc_capability(mod)
        if cap == "family:families.g1_fri":
            return 2, "avr_emu", cap
        if not has_uc:
            return 3, "protocol_model", None
        if device_id in TIER1_DEVICES:
            return 1, "unicorn_full", "tier1"
        if cap is not None:
            if device_id in LEGACY_TIER2_DEVICES:
                return 2, "unicorn_func", cap
            return 2, "core_uc", cap
        return 3, "protocol_model", None

    def list_catalog(self) -> list[dict]:
        """动态遍历 keypatch.devices.list_devices() 返回全部已注册设备的模拟器能力目录。"""
        has_uc = unicorn_available()
        out: list[dict] = []
        for row in kp_devices.list_devices():
            dev_id = row["id"]
            mod = self.get_module(dev_id)
            info = dict(getattr(mod, "DEVICE", {}) or {}) if mod is not None else {}
            prof = self.get_profile(dev_id, info_override=row)
            fw = row.get("firmware") or {}
            fw_ready = bool(fw.get("present") and fw.get("matches") is not False)
            eff_tier, exec_mode, uc_cap = self.classify_execution(dev_id, fw_ready, has_uc, mod=mod)

            item: dict[str, Any] = {
                "id": dev_id,
                "name": row.get("name") or dev_id,
                "model": row.get("model") or row.get("name") or dev_id,
                "kind": row.get("kind") or prof.get("default_kind", "flash"),
                "firmware_version": row.get("firmware_version") or "",
                "notes": row.get("notes") or "",
                "tier": eff_tier,
                "nominal_tier": prof["nominal_tier"],
                "exec_mode": exec_mode,
                "uc_capability": uc_cap,
                "arch": prof["arch"],
                "switch_label": prof["switch_label"],
                "dual_send": bool(prof["dual_send"]),
                "screen_type": prof["screen_type"],
                "panel_style": prof["panel_style"],
                "has_bluetooth": bool(prof.get("has_bluetooth")),
                "is_touch": bool(prof.get("is_touch")),
                "supports_1024": bool(prof.get("supports_1024")),
                "supports_led_ctrl": bool(prof.get("supports_led_ctrl")),
                "container_builtin": bool(row.get("container_builtin")),
                "firmware_ready": fw_ready,
                "firmware_path": fw.get("path"),
                "firmware_size": fw.get("size"),
            }
            if "options" in info or row.get("options"):
                item["options"] = info.get("options") if "options" in info else row.get("options")
            if "usage" in info or row.get("usage"):
                item["usage"] = info.get("usage") if "usage" in info else row.get("usage")
            out.append(item)
        return out

    # 兼容既有调用名
    catalog = list_catalog

    def clear_cache(self) -> None:
        with self._lock:
            self._patched_cache.clear()
            self._orig_cache.clear()
