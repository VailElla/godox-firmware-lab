# -*- coding: utf-8 -*-
"""BaseSimNode 公共基类与 Tier-3 精确协议数学模型（平滑降级）。

支持全部 14 台既有设备及 100+ 台官网新增设备：
- 当设备缺原版固件、无 Unicorn 或模块未提供 Unicorn 执行钩子时，ProtocolModelNode
  自动按 DEVICE["kind"] / DEVICE["usage"] / DEVICE["options"] 与同步字公式接管，
  并在快照中显式标注 tier = 3, exec_mode = "protocol_model"。
"""
from __future__ import annotations

import os
from copy import copy, deepcopy
import re
import struct
import sys
import threading
import time
import zlib
from typing import Any

from . import protocol
from .firmware_store import FirmwareStore, REPO_ROOT

_KEYPATCH_DIR = os.path.join(REPO_ROOT, "keypatch")
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)
import common
import exposure
import feature_config
from . import shooting
import feature_catalog as catalog
import antireplay  # noqa: E402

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


TRIGGER_GROUPS: tuple[str, ...] = protocol.GROUP_NAMES
DEFAULT_ACTIVE_GROUPS: tuple[str, ...] = ("A", "B", "C", "D", "E")
GROUP_MODES: tuple[str, ...] = ("M", "TTL", "MULTI", "OFF")
SYNC_MODES: tuple[str, ...] = ("FRONT", "REAR", "HSS")
ZOOM_OPTIONS: tuple[int, ...] = (0, 24, 28, 35, 50, 70, 85, 105, 135, 200)

RADIO_MODES: tuple[str, ...] = ("rx", "on_camera", "tx", "opt_tx", "opt_rx")
WIRELESS_MODES_ALL: tuple[str, ...] = ("ONCAM", "OPT_TX", "OPT_RX", "TX", "RX")
WIRELESS_MODES_NO_OPT: tuple[str, ...] = ("ONCAM", "TX", "RX")
_RADIO_TO_WIRELESS: dict[str, str] = {
    "on_camera": "ONCAM",
    "opt_tx": "OPT_TX",
    "opt_rx": "OPT_RX",
    "tx": "TX",
    "rx": "RX",
}
_WIRELESS_TO_RADIO: dict[str, str] = {v: k for k, v in _RADIO_TO_WIRELESS.items()}
WIRELESS_MODE_LABELS: dict[str, str] = {
    "ONCAM": "机顶正常",
    "OPT_TX": "光控 TX",
    "OPT_RX": "光控 RX",
    "TX": "无线 TX",
    "RX": "无线 RX",
}


def normalize_speedlite_wireless_mode(raw: Any, *, hide_optical: bool = False) -> str:
    """将热靴闪光灯同步/无线模式规范化为 ONCAM / OPT_TX / OPT_RX / TX / RX。"""
    s = str(raw or "RX").strip().lower()
    if s in ("on_camera", "oncam", "normal", "local", "off"):
        wm = "ONCAM"
    elif s in ("opt_tx", "optical_tx", "opttx"):
        wm = "OPT_TX"
    elif s in ("opt_rx", "optical_rx", "optrx"):
        wm = "OPT_RX"
    elif s in ("tx", "radio_tx", "wireless_tx"):
        wm = "TX"
    else:
        wm = "RX"
    if hide_optical:
        if wm == "OPT_TX":
            wm = "TX"
        elif wm == "OPT_RX":
            wm = "RX"
    return wm


def is_speedlite(device_id: str, kind: str = "flash") -> bool:
    """判断是否为机顶闪光灯（支持机顶正常 / 无线 RX 接收引闪双模式切换）。"""
    if str(kind or "").strip().lower() != "flash":
        return False
    return device_id in catalog.DUAL | {"luxmaster"}


def infer_patched_fw_version(
    device_id: str,
    panel_style: str = "",
    info: dict[str, Any] | None = None,
) -> str:
    """返回设备运行补丁固件时的统一版本号（全系 122 款均为 'V9.1.2'）。"""
    if isinstance(info, dict):
        explicit = info.get("patched_fw_version") or info.get("patched_firmware_version")
        if isinstance(explicit, str) and explicit.strip():
            return explicit.strip()
    return "V9.1.2"


_STOCK_VER_RE = re.compile(r"[Vv](\d+(?:[._]\d+)*)")


def infer_stock_fw_version(info: dict[str, Any] | None, fallback: str = "") -> str:
    """从原版固件文件名推断原版基础版本号（供 original 模式区分展示）。"""
    if isinstance(info, dict):
        base = info.get("base_firmware_version")
        if isinstance(base, str) and base.strip():
            return base.strip()
        fw = info.get("firmware") if isinstance(info.get("firmware"), dict) else {}
        for cand in (info.get("image"), fw.get("path"), info.get("out_name")):
            if isinstance(cand, str) and cand:
                m = _STOCK_VER_RE.search(os.path.basename(cand))
                if m:
                    return "V" + m.group(1).replace("_", ".")
    if fallback and fallback != "V9.1.2":
        return fallback
    return "Original"


def normalize_node_group(group: Any, *, is_trigger: bool = False) -> str:
    """将分组规范化为Godox 16 分组 A..F / 0..9 或（引闪器）ALL。"""
    default_g = "ALL" if is_trigger else "A"
    g = str(group if group is not None else default_g).strip().upper()
    if g == "*":
        g = "ALL"
    if g in TRIGGER_GROUPS:
        return g
    if g == "ALL" and is_trigger:
        return "ALL"
    return default_g


def get_group_color(group: str | None) -> str:
    """返回Godox 16 分组统一识别色值。"""
    g = str(group or "A").strip().upper()
    return GROUP_COLORS.get(g, "#94A3B8")


def _clamp_in_bounds(tenths: int, lo: int = protocol.MIN_POWER_TENTHS, hi: int = protocol.MAX_POWER_TENTHS) -> int:
    lo_c = protocol.clamp_power_tenths(lo)
    hi_c = protocol.clamp_power_tenths(hi)
    if lo_c > hi_c:
        lo_c, hi_c = hi_c, lo_c
    return max(lo_c, min(hi_c, protocol.clamp_power_tenths(tenths)))


def _step_power_tenths(
    cur_tenths: int,
    delta: int,
    lo: int = protocol.MIN_POWER_TENTHS,
    hi: int = protocol.MAX_POWER_TENTHS,
) -> int:
    """按步进调整功率刻度，严格在 [lo, hi] 量程内，并经过 90 ('1/1') 再进出 91 ('1.1/1')，绝不跳档。"""
    lo_c = protocol.clamp_power_tenths(lo)
    hi_c = protocol.clamp_power_tenths(hi)
    if lo_c > hi_c:
        lo_c, hi_c = hi_c, lo_c
    cur = max(lo_c, min(hi_c, protocol.clamp_power_tenths(cur_tenths)))
    d = int(delta)
    if d > 0:
        if cur < 90 <= hi_c:
            nxt = 90 if (cur + d) >= 90 else (cur + d)
        else:
            nxt = cur + d
        return max(lo_c, min(hi_c, protocol.clamp_power_tenths(nxt)))
    if d < 0:
        if cur >= protocol.MAX_POWER_TENTHS and lo_c <= 90:
            nxt = 90
        else:
            nxt = cur + d
        return max(lo_c, min(hi_c, protocol.clamp_power_tenths(nxt)))
    return cur


def encode_rgb_png(w: int, h: int, rgb_bytes: bytes, compress_level: int = 4) -> bytes:
    """纯 stdlib 把紧致 RGB24 字节编码成合法 PNG。"""
    stride = w * 3
    raw = bytearray((stride + 1) * h)
    pos = 0
    for y in range(h):
        raw[pos] = 0
        pos += 1
        row_start = y * stride
        raw[pos:pos + stride] = rgb_bytes[row_start:row_start + stride]
        pos += stride

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw), compress_level))
        + chunk(b"IEND", b"")
    )


class BaseSimNode:
    """全系（14 + 100+ 官网扩展）模拟设备的统一节点抽象。"""

    tier: int = 3
    exec_mode: str = "protocol_model"
    sync_source: str = "protocol_model"

    def __init__(
        self,
        node_id: str,
        device_id: str,
        store: FirmwareStore,
        *,
        label: str | None = None,
        firmware_mode: str = "patched",
        key: int = 0xD798,
        key_enabled: bool = True,
        channel: int = 1,
        rf_id: int = 5,
        group: str = "A",
        power: str | int = "1/16",
        mode: str = "M",
        radio_mode: str | None = None,
        wireless_mode: str | None = None,
        hide_optical: bool = False,
        anti_replay: bool = False,
        tx_id: int | None = None,
        beeper: bool = True,
        modeling_lamp: bool = False,
        muted: bool = False,
        options: dict | None = None,
        fallback_reason: str | None = None,
    ):
        self._lock = threading.RLock()
        self.node_id = str(node_id)
        self.device_id = str(device_id)
        self.store = store
        self.profile = store.get_profile(device_id)
        mod = store.get_module(device_id)
        info = dict(getattr(mod, "DEVICE", {}) or {}) if mod is not None else {}

        self._device_info = info
        self.name = info.get("name") or device_id
        self.model = info.get("model") or self.name
        raw_kind = info.get("kind") or self.profile.get("default_kind", "flash")
        self.panel_style = self.profile.get("panel_style", "dot_matrix_flash")
        self.kind = "receiver" if self.panel_style == "mini_receiver" else raw_kind
        self.is_speedlite = is_speedlite(self.device_id, self.kind)
        self.hide_optical = bool(hide_optical) if self.is_speedlite else False
        if self.kind == "trigger":
            self.wireless_mode = "TX"
            self.radio_mode = "tx"
        elif self.is_speedlite:
            init_wm = normalize_speedlite_wireless_mode(
                wireless_mode if wireless_mode is not None else (radio_mode or "RX"),
                hide_optical=self.hide_optical,
            )
            self.wireless_mode = init_wm
            self.radio_mode = _WIRELESS_TO_RADIO[init_wm]
        else:
            self.wireless_mode = "RX"
            self.radio_mode = "rx"
        self.firmware_version = info.get("firmware_version") or ""
        self.usage = info.get("usage")
        self.available_options = [dict(o) for o in (info.get("options") or []) if isinstance(o, dict)]

        self.label = label or self.model
        self.firmware_mode = "original" if str(firmware_mode).lower() == "original" else "patched"
        self.key = int(key) & 0xFFFF
        self.key_enabled = bool(key_enabled) if self.firmware_mode == "patched" else False
        self.anti_replay = bool(anti_replay) if self.firmware_mode == "patched" else False
        if self.device_id == "it32r" and self.anti_replay:
            raise ValueError("iT32R Test5 没有此设置")
        self.options = dict(options) if isinstance(options, dict) else {}
        try:
            self._build_settings(common.normalize_options(info, self.options))
        except common.PatchError as exc:
            raise ValueError(str(exc)) from exc
        self.tx_id = shooting.tx_slot(self, self.options.get("tx_id", 0) if tx_id is None else tx_id)
        self._ar_tx = antireplay.AntiReplayTransmitter(key16=self.key, tx_id=self.tx_id)
        self._ar_rx = antireplay.AntiReplayReceiver(key16=self.key)
        self.channel = protocol.clamp_channel(channel)
        self.rf_id = protocol.clamp_rf_id(rf_id)
        self.group = normalize_node_group(group, is_trigger=(self.kind == "trigger"))
        self.min_power_tenths = -40 if self.options.get("unlock_8192") else -10
        self.max_power_tenths: int = protocol.MAX_POWER_TENTHS  # 91 = 1.1/1 (OD)
        self.power_tenths = _clamp_in_bounds(protocol.parse_power(power), self.min_power_tenths, self.max_power_tenths)
        self.mode = str(mode or "M").upper()
        self.ttl_comp: float = 0.0
        self.sync_mode: str = "FRONT"
        self.zoom_mm: int = 0
        self.multi_times: int = 5
        self.multi_hz: int = 10
        self.meter = exposure.Meter()
        self.pending_manual = frozenset()
        self.ttl_receive = "auto"
        self.shoot_mode = "ONE"
        self.single_contact = False
        self.three_group_limit = False
        self.shifted_groups = False
        self.mount = None
        self.x5_sha256 = None
        self.selected_groups = list(shooting.PICKER if self.gr_enabled else TRIGGER_GROUPS)
        self.archived_groups = []
        self.group_draft = None
        self.ttl_protocol = "standard"
        self.flash_cct = 5600
        self.tcm_last: dict[str, Any] | None = None
        init_grp_mode = self.mode if self.mode in GROUP_MODES else "M"
        self.groups_state: dict[str, dict[str, Any]] = {
            g: {
                "group": g,
                "color": get_group_color(g),
                "mode": init_grp_mode if (g in DEFAULT_ACTIVE_GROUPS or g == self.group) else "OFF",
                "power_tenths": self.power_tenths,
                "power": protocol.format_power(self.power_tenths),
                "ttl_comp": 0.0,
                "zoom": self.zoom_mm,
                "modeling": bool(modeling_lamp),
            }
            for g in TRIGGER_GROUPS
        }
        self.beeper = bool(beeper)
        self.modeling_lamp = bool(modeling_lamp)
        self.led_dim = 80
        self.led_cct = 5600
        self.led_flash_mode: bool = False
        self.led_saved_dim: int = 80
        self.led_live_dim: int = 0
        self.led_pulse_count: int = 0
        self.led_pulse_ts: int = 0
        self.led_pulse_ms: int = 260
        self.led_last_restore_dim: int = 0
        self._sync_led_live_dim()
        self.muted = bool(muted)
        self.fallback_reason = fallback_reason

        self.sync_word = protocol.encode_public_sync(self.rf_id)
        self.flash_count = 0
        self.beep_count = 0
        self.tx_count = 0
        self.rx_count = 0
        self.last_event: dict[str, Any] | None = None
        self.last_uc_trace: list[str] = []
        self.created_at = round(time.time() * 1000)

        # 兼容 ID=99 开关模式（例如 x3pros 选择 options={"mode": "id99"} 时）
        self._saved_normal_id = self.rf_id if self.rf_id != 99 else 5
        if self._is_id99_mode():
            if self.firmware_mode == "patched" and self.key_enabled:
                self.rf_id = 99
            elif self.rf_id == 99 and self.firmware_mode == "patched":
                self.key_enabled = True

    def _is_id99_mode(self) -> bool:
        """当前节点是否处于 ID=99 密钥开关模式（如 x3pros 指定 mode='id99'）。"""
        opt_mode = str(self.options.get("mode") or "").strip().lower()
        if opt_mode == "id99":
            return True
        if opt_mode in ("keybtn", "keybtn5", "keybtn7", "fixed"):
            return False
        # 如果设备模块本身没有 KEYSCAN_FN/SPEC 但定义了 ID_KEY_MODE=99 且非 x3c/x3s/x3pro/x3pros
        mod = self.store.get_module(self.device_id)
        if (
            mod is not None
            and getattr(mod, "ID_KEY_MODE", None) == 99
            and not hasattr(mod, "KEYSCAN_FN")
            and not hasattr(mod, "SPEC")
        ):
            return True
        return False

    def is_anti_replay_active(self) -> bool:
        """当前节点是否处于 3 层 SPECK-64/128 抗重放激活态（需补丁固件 + KEY=ON + 抗重放=ON）。"""
        return bool(self.firmware_mode == "patched" and self.key_enabled and self.anti_replay)

    @property
    def ar_ctr(self) -> int:
        if self.kind == "trigger":
            return int(self._ar_tx.ctr)
        return int(max(self._ar_rx.last_ctr) if self._ar_rx.last_ctr else 0)

    @property
    def ar_epoch(self) -> int:
        if self.kind == "trigger":
            return int(self._ar_tx.epoch)
        return int(max(self._ar_rx.persisted_epoch) if self._ar_rx.persisted_epoch else 0)

    @property
    def atk_alarm(self) -> bool:
        return bool(self._ar_rx.atk_alarm)

    @property
    def atk_count(self) -> int:
        return int(self._ar_rx.atk_count)

    def freq_offset_khz(self) -> int:
        if not self.is_anti_replay_active():
            return 0
        return int(antireplay.derive_freq_offset_steps(self.key) * 200)

    def _reset_antireplay_key(self) -> None:
        self._ar_tx = antireplay.AntiReplayTransmitter(key16=self.key, tx_id=self.tx_id)
        self._ar_rx = antireplay.AntiReplayReceiver(key16=self.key)

    def pack_antireplay_frame(self, payload: bytes, channel: int) -> tuple[bytes, int, bytes]:
        """将 2..4 字节载荷封装为真实 12 字节 SPECK-64/128 抗重放滚动码帧。"""
        p4 = (bytes(payload) + b"\x00\x00\x00\x00")[:4]
        with self._lock:
            self._ar_tx.tx_id = self.tx_id & 0x03
            frame12, ctr = self._ar_tx.next_frame(p4, channel=channel, rf_id=self.rf_id)
        return frame12, ctr, p4

    def verify_antireplay_frame(self, frame12: bytes, channel: int) -> dict[str, Any]:
        """使用真实 AntiReplayReceiver 验签 + 解密 12B 安全帧并维护 4 槽滑动窗/重同步/ATK。"""
        with self._lock:
            return self._ar_rx.receive(bytes(frame12), channel=channel, rf_id=self.rf_id)

    def _filter_antireplay_burst(self, burst: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """开启抗重放后强制纯私有单发，剥离所有原版兼容帧以杜绝明文泄露。"""
        if not self.is_anti_replay_active() or not burst:
            return burst
        kept = [
            f for f in burst
            if str(f.get("burst_tag") or "") not in (
                "compat_public_frame", "led_compat_frame", "led_flash_pulse_compat"
            )
        ]
        if not kept:
            kept = [burst[0]]
        priv_sync = protocol.encode_private_sync(self.key, self.rf_id)
        first = dict(kept[0])
        first["sync"] = priv_sync
        first["burst_tag"] = "antireplay_frame"
        return [first]

    def _supports_long_press(self) -> bool:
        if self.kind != "trigger":
            return False
        if self._is_id99_mode():
            return False
        mod = self.store.get_module(self.device_id)
        if mod is not None and hasattr(mod, "KEYSCAN_FN"):
            return True
        if self.device_id in ("x3c", "x3s", "x3pro", "x3pros"):
            return True
        usage_toggle = self.usage.get("toggle", "") if isinstance(self.usage, dict) else str(self.usage or "")
        return "长按" in usage_toggle

    def _compute_led_live_dim(self) -> int:
        if not self.modeling_lamp:
            return 0
        if self.led_flash_mode:
            return 0
        return max(0, min(100, int(self.led_dim)))

    def _sync_led_live_dim(self) -> int:
        self.led_live_dim = self._compute_led_live_dim()
        return self.led_live_dim

    def _trigger_led_pulse(self) -> dict[str, Any]:
        """在常亮灯闪光模式下记录一次拍摄曝光恢复脉冲（0% -> led_saved_dim -> 0%）。"""
        now_ms = round(time.time() * 1000)
        restore_dim = max(1, min(100, int(self.led_saved_dim or self.led_dim or 80)))
        self.led_pulse_count += 1
        self.led_pulse_ts = now_ms
        self.led_last_restore_dim = restore_dim
        self._sync_led_live_dim()
        return {
            "led_pulse_count": self.led_pulse_count,
            "led_pulse_ts": self.led_pulse_ts,
            "led_pulse_ms": self.led_pulse_ms,
            "led_last_restore_dim": self.led_last_restore_dim,
        }

    def _build_tagged_tx_burst(
        self,
        payload: bytes,
        kind: str = "prop",
        primary_tag: str = "led_frame",
        compat_tag: str = "led_compat_frame",
    ) -> list[dict[str, Any]]:
        """复用各层子类的 build_tx_burst(payload, kind) 并安全打上帧类型标签。"""
        frames = self.build_tx_burst(payload, kind=kind)
        for idx, frame in enumerate(frames):
            frame["burst_tag"] = primary_tag if idx == 0 else compat_tag
        return frames

    def effective_fw_version(self) -> str:
        """当前运行固件版本号：补丁模式统一返回 V9.1.2，原版模式返回原版基础版本。"""
        if self.firmware_mode == "patched":
            return infer_patched_fw_version(self.device_id, self.panel_style, self._device_info)
        return infer_stock_fw_version(self._device_info, self.firmware_version)

    def _export_groups_state(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for g in TRIGGER_GROUPS:
            entry = self.groups_state.setdefault(
                g,
                {
                    "group": g,
                    "color": get_group_color(g),
                    "mode": "M" if g in DEFAULT_ACTIVE_GROUPS else "OFF",
                    "power_tenths": self.power_tenths,
                    "power": protocol.format_power(self.power_tenths),
                    "ttl_comp": 0.0,
                    "zoom": self.zoom_mm,
                    "modeling": bool(self.modeling_lamp),
                },
            )
            pt = protocol.clamp_power_tenths(entry.get("power_tenths", self.power_tenths))
            entry["color"] = get_group_color(g)
            entry["power_tenths"] = pt
            entry["power"] = protocol.format_power(pt)
            out[g] = dict(entry)
        return out

    def _apply_bounds(self):
        self.power_tenths = _clamp_in_bounds(self.power_tenths, self.min_power_tenths, self.max_power_tenths)
        if self.wireless_mode != "TX":
            return
        for g, entry in self.groups_state.items():
            if entry["mode"] not in ("M", "OFF"):
                continue
            value = _clamp_in_bounds(entry["power_tenths"], self.min_power_tenths, self.max_power_tenths)
            if entry["mode"] == "M" and value != entry["power_tenths"]:
                self.pending_manual |= {g}
            entry["power_tenths"] = value
            entry["power"] = protocol.format_power(value)
        if self.group in TRIGGER_GROUPS:
            self._sync_active_trigger_mirror()

    def _sync_active_trigger_mirror(self, active_grp: str | None = None) -> None:
        g = str(active_grp or self.group or "A").upper()
        ref = self.groups_state.get(g) or self.groups_state.get("A")
        if ref:
            self.power_tenths = protocol.clamp_power_tenths(ref.get("power_tenths", self.power_tenths))
            if ref.get("mode") in ("M", "TTL", "MULTI"):
                self.mode = str(ref["mode"])

    def _apply_led_flash_mode(self, want_fm: bool, target_grp: str) -> tuple[list[dict[str, Any]], list[str]]:
        """开启/关闭常亮灯闪光模式，并在引闪器侧生成对应空中帧。"""
        tx_burst: list[dict[str, Any]] = []
        emitted_hex: list[str] = []
        if want_fm:
            if self.led_dim > 0:
                self.led_saved_dim = max(1, min(100, int(self.led_dim)))
            self.led_flash_mode = True
            self.modeling_lamp = True
            self.led_dim = 0
            self._sync_led_live_dim()
            if self.kind == "trigger":
                p_zero = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_DIM, 0)
                tx_burst.extend(self._build_tagged_tx_burst(p_zero, kind="prop"))
                emitted_hex.append(p_zero.hex().upper())
                p_mode = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_MODE, 2)
                tx_burst.extend(self._build_tagged_tx_burst(p_mode, kind="prop"))
                emitted_hex.append(p_mode.hex().upper())
        else:
            self.led_flash_mode = False
            restore_dim = max(1, min(100, int(self.led_saved_dim or self.led_dim or 80)))
            self.led_dim = restore_dim
            self._sync_led_live_dim()
            if self.kind == "trigger":
                p_mode = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_MODE, 0)
                tx_burst.extend(self._build_tagged_tx_burst(p_mode, kind="prop"))
                emitted_hex.append(p_mode.hex().upper())
                p_dim = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_DIM, restore_dim)
                tx_burst.extend(self._build_tagged_tx_burst(p_dim, kind="prop"))
                emitted_hex.append(p_dim.hex().upper())
        return tx_burst, emitted_hex

    # ---- 子类可覆写 ----
    def refresh_sync(self) -> int:
        """重新计算/从硬件读取当前 16 位 CC2500 SYNC 字。"""
        if self.firmware_mode == "patched" and self.key_enabled:
            self.sync_word = protocol.encode_private_sync(self.key, self.rf_id)
        else:
            self.sync_word = protocol.encode_public_sync(self.rf_id)
        self.last_uc_trace = [
            "ModelSync(fw=%s, key_on=%d, id=%d) -> 0x%04X"
            % (self.firmware_mode, int(self.key_enabled), self.rf_id, self.sync_word)
        ]
        return self.sync_word

    def wireless_mode_choices(self) -> tuple[str, ...]:
        """返回当前设备允许切换的无线/光控同步模式列表（遵循 C.Fn 屏蔽光控开关）。"""
        if self.kind == "trigger":
            return ("TX",)
        if self.is_speedlite:
            return WIRELESS_MODES_NO_OPT if self.hide_optical else WIRELESS_MODES_ALL
        return ("RX",)

    def _set_speedlite_wireless_mode(self, raw_mode: Any) -> str:
        """设置热靴闪光灯无线/光控模式，并同步 radio_mode。"""
        if self.kind == "trigger":
            self.wireless_mode = "TX"
            self.radio_mode = "tx"
            return self.wireless_mode
        if not self.is_speedlite:
            self.wireless_mode = "RX"
            self.radio_mode = "rx"
            return self.wireless_mode
        wm = normalize_speedlite_wireless_mode(raw_mode, hide_optical=self.hide_optical)
        if self.wireless_mode != wm:
            self.meter.clear()
            self.pending_manual = frozenset()
            self.tcm_last = None
            self.group_draft = None
        self.wireless_mode = wm
        self.radio_mode = _WIRELESS_TO_RADIO[wm]
        return wm

    def supported_actions(self) -> list[str]:
        if self.kind == "trigger":
            acts = [
                "test_fire",
                "shutter_fire", "prepare_exposure", "cancel_exposure",
                "hss_fire",
                "preflash",
                "multi_fire",
                "set_power",
                "set_power_bounds",
                "power_up",
                "power_down",
                "set_group_mode",
                "set_group_power",
                "set_group_ev",
                "all_power_step",
                "tcm_convert",
                "set_sync_mode",
                "set_zoom",
                "set_multi_params",
                "sync_all_groups",
                "toggle_modeling",
                "toggle_beeper",
                "toggle_key",
                "toggle_anti_replay",
                "set_anti_replay",
                "set_tx_id",
                "reboot_node",
                "advance_ar_counter",
                "send_raw",
                "reset",
            ]
            if "B02" not in self.build_caps["controls"]:
                acts.remove("set_tx_id")
            if self._supports_long_press():
                acts.insert(0, "long_press_wheel")
            if self.profile.get("supports_led_ctrl") or self.device_id in catalog.X3 | catalog.X3_PRO:
                acts.insert(0, "toggle_led_flash_mode")
                acts.insert(0, "led_control")
            if self.device_id in catalog.X3 | catalog.X3_PRO and not self._is_id99_mode():
                acts.insert(0, "touch_key_mode")
            return acts
        acts = [
            "toggle_key",
            "toggle_anti_replay",
            "set_anti_replay",
            "clear_atk_alarm",
            "reboot_node",
            "power_up",
            "power_down",
            "set_power",
            "test_flash",
            "toggle_beeper",
            "toggle_modeling",
            "reset",
        ]
        if self.device_id == "it32r":
            acts.remove("toggle_anti_replay")
            acts.remove("set_anti_replay")
        if self.wireless_mode == "RX" and self.device_id in catalog.RX:
            acts.append("receive_preparation")
        if self.profile.get("is_touch"):
            acts.insert(0, "touch_cycle_mode")
            acts.insert(0, "touch_key_mode")
        if self.is_speedlite:
            if self.wireless_mode == "TX":
                acts.extend(("test_fire", "shutter_fire", "hss_fire", "preflash", "multi_fire",
                             "prepare_exposure", "cancel_exposure", "tcm_convert"))
                if (self.device_id in catalog.IT30 | catalog.V100 and self.gr_enabled
                        and self.firmware_mode == "patched"):
                    acts.extend(("preview_groups", "confirm_groups", "cancel_groups"))
            acts.insert(0, "set_hide_optical")
            acts.insert(0, "toggle_hide_optical")
            acts.insert(0, "cycle_sync_mode")
            acts.insert(0, "cycle_wireless_mode")
            acts.insert(0, "set_radio_mode")
            acts.insert(0, "toggle_radio_mode")
        if self.profile.get("supports_led_ctrl"):
            acts.insert(0, "toggle_led_flash_mode")
            acts.insert(0, "led_control")
        return acts

    def _build_settings(self, normalized):
        self.build_caps = catalog.capabilities(self.device_id, normalized)
        self.gr_enabled = bool(normalized.get("tx_gr_scroll"))
        self.receiver_od = bool(normalized.get("overdrive_11"))
        self.receiver_floor = 100 if normalized.get("unlock_1024") or self.device_id in catalog.V100 else 80

    def configure(self, cfg: dict[str, Any]) -> bool:
        """更新节点配置；返回 True 表示固件镜像/关键参数变更需要重建底层机。"""
        with self._lock:
            # Validate the complete edit before changing a live radio, image or
            # history. Only the editable containers are detached from the node.
            draft = copy(self)
            draft.groups_state = {g: dict(row) for g, row in self.groups_state.items()}
            draft.meter = deepcopy(self.meter)
            try:
                rebuild_needed = draft._edit_config(cfg)
            except (TypeError, OverflowError, common.PatchError) as exc:
                raise ValueError(str(exc)) from exc
            key_changed = draft.key != self.key
            # The lock, CPU, callbacks and radio remain shared. Publish only
            # attributes assigned on the validated draft.
            for field, value in vars(draft).items():
                if value is not getattr(self, field):
                    setattr(self, field, value)
            if key_changed:
                self._reset_antireplay_key()
            self._ar_tx.tx_id = self.tx_id
            if cfg.get("atk_alarm") is False:
                self._ar_rx.clear_alarm()
            self._on_config_applied(rebuild_needed)
            return rebuild_needed

    def _edit_config(self, cfg):
        rebuild_needed = False
        with self._lock:
            before = shooting.context(self)
            destination = shooting.destination(self)
            original = {k: (v["mode"], v["ttl_comp"]) for k, v in self.groups_state.items()}
            if "label" in cfg and cfg["label"]:
                self.label = str(cfg["label"])
            if "firmware_mode" in cfg and cfg["firmware_mode"] is not None:
                new_mode = "original" if str(cfg["firmware_mode"]).lower() == "original" else "patched"
                if new_mode != self.firmware_mode:
                    self.firmware_mode = new_mode
                    rebuild_needed = True
                if self.firmware_mode == "original":
                    self.key_enabled = False
                    self.anti_replay = False
            if "key" in cfg and cfg["key"] is not None:
                new_key = int(cfg["key"]) & 0xFFFF
                if new_key != self.key:
                    self.key = new_key
                    rebuild_needed = True
            if "anti_replay" in cfg and cfg["anti_replay"] is not None:
                self.anti_replay = bool(cfg["anti_replay"]) if self.firmware_mode == "patched" else False
            tx_id = cfg.get("tx_id")
            if tx_id is None and isinstance(cfg.get("options"), dict):
                tx_id = cfg["options"].get("tx_id")
            if tx_id is not None:
                self.tx_id = shooting.tx_slot(self, tx_id)
            if "options" in cfg:
                change = feature_config.edit_options(self._device_info, self.options, cfg["options"])
                self.options = change["saved"]
                self._build_settings(change["after"])
                if change["changed"]:
                    rebuild_needed = True
            if "channel" in cfg and cfg["channel"] is not None:
                self.channel = protocol.clamp_channel(cfg["channel"])
            if "rf_id" in cfg and cfg["rf_id"] is not None:
                self.rf_id = protocol.clamp_rf_id(cfg["rf_id"])
                if self.rf_id != 99:
                    self._saved_normal_id = self.rf_id
                if self._is_id99_mode() and self.firmware_mode == "patched":
                    self.key_enabled = (self.rf_id == 99)
            if "key_enabled" in cfg and cfg["key_enabled"] is not None:
                want_on = bool(cfg["key_enabled"])
                if self.firmware_mode == "original":
                    self.key_enabled = False
                else:
                    self.key_enabled = want_on
                    if self._is_id99_mode():
                        if want_on:
                            if self.rf_id != 99:
                                self._saved_normal_id = self.rf_id
                            self.rf_id = 99
                        elif self.rf_id == 99:
                            self.rf_id = self._saved_normal_id
            elif self._is_id99_mode() and self.firmware_mode == "patched" and rebuild_needed:
                # 刚切换到 id99 模式时同步 key_enabled <-> rf_id=99
                if self.key_enabled:
                    if self.rf_id != 99:
                        self._saved_normal_id = self.rf_id
                    self.rf_id = 99
                else:
                    self.key_enabled = (self.rf_id == 99)
            if "ttl_receive" in cfg:
                if cfg["ttl_receive"] not in ("auto", "standard"):
                    raise ValueError("请选择自动接收或仅标准")
                if cfg["ttl_receive"] != self.ttl_receive and not shooting.can_select(self, "rx"):
                    raise ValueError("当前构建没有接收偏好入口")
                self.ttl_receive = cfg["ttl_receive"]
            if "shoot_mode" in cfg:
                if cfg["shoot_mode"] not in ("ONE", "ALL"):
                    raise ValueError("请选择单拍或群拍")
                self.shoot_mode = cfg["shoot_mode"]
            for flag in ("single_contact", "three_group_limit", "shifted_groups"):
                if flag in cfg:
                    if type(cfg[flag]) is not bool:
                        raise ValueError("开关必须为布尔值")
                    setattr(self, flag, cfg[flag])
            if cfg.get("single_contact") and "shoot_mode" not in cfg:
                self.shoot_mode = "ONE"
            if "mount" in cfg or "x5_sha256" in cfg:
                self.mount = cfg.get("mount")
                self.x5_sha256 = cfg.get("x5_sha256")
                if self.device_id not in catalog.X5:
                    raise ValueError("当前机型不支持 X5 联动")
            if "selected_groups" in cfg:
                # Restoring the exact saved mask is different from editing a
                # nine-tile picker. Inactive rows cannot retain a live mode.
                self.selected_groups, self.archived_groups = shooting.restore(self, cfg["selected_groups"])
                self.group_draft = None
                for g, entry in self.groups_state.items():
                    if g not in self.selected_groups:
                        entry["mode"] = "OFF"
            if "ttl_protocol" in cfg:
                if cfg["ttl_protocol"] not in ("standard", "linear"):
                    raise ValueError("Unknown TTL protocol")
                if cfg["ttl_protocol"] != self.ttl_protocol and not shooting.can_select(self, "tx"):
                    raise ValueError("当前构建没有发射协议入口")
                self.ttl_protocol = cfg["ttl_protocol"]
            if "group" in cfg and cfg["group"] is not None:
                self.group = normalize_node_group(cfg["group"], is_trigger=(self.kind == "trigger"))
            bounds_changed = False
            if "min_power" in cfg and cfg["min_power"] is not None:
                self.min_power_tenths = protocol.parse_power(cfg["min_power"])
                bounds_changed = True
            elif "min_power_tenths" in cfg and cfg["min_power_tenths"] is not None:
                self.min_power_tenths = protocol.clamp_power_tenths(cfg["min_power_tenths"])
                bounds_changed = True
            if "max_power" in cfg and cfg["max_power"] is not None:
                self.max_power_tenths = protocol.parse_power(cfg["max_power"])
                bounds_changed = True
            elif "max_power_tenths" in cfg and cfg["max_power_tenths"] is not None:
                self.max_power_tenths = protocol.clamp_power_tenths(cfg["max_power_tenths"])
                bounds_changed = True
            if self.min_power_tenths > self.max_power_tenths:
                raise ValueError("最低功率不能大于最高功率")
            if self.min_power_tenths > 90:
                raise ValueError("最低功率不能设为超频")
            if bounds_changed:
                self._apply_bounds()
            if "power" in cfg and cfg["power"] is not None:
                self.power_tenths = _clamp_in_bounds(protocol.parse_power(cfg["power"]), self.min_power_tenths, self.max_power_tenths)
                if self.kind == "trigger":
                    if self.group in TRIGGER_GROUPS:
                        self.groups_state[self.group]["power_tenths"] = self.power_tenths
                        self.groups_state[self.group]["power"] = protocol.format_power(self.power_tenths)
                    elif self.group == "ALL":
                        for gk in TRIGGER_GROUPS:
                            if self.groups_state[gk]["mode"] != "OFF":
                                self.groups_state[gk]["power_tenths"] = self.power_tenths
                                self.groups_state[gk]["power"] = protocol.format_power(self.power_tenths)
            if "power_tenths" in cfg and cfg["power_tenths"] is not None:
                self.power_tenths = _clamp_in_bounds(cfg["power_tenths"], self.min_power_tenths, self.max_power_tenths)
                if self.kind == "trigger":
                    if self.group in TRIGGER_GROUPS:
                        self.groups_state[self.group]["power_tenths"] = self.power_tenths
                        self.groups_state[self.group]["power"] = protocol.format_power(self.power_tenths)
                    elif self.group == "ALL":
                        for gk in TRIGGER_GROUPS:
                            if self.groups_state[gk]["mode"] != "OFF":
                                self.groups_state[gk]["power_tenths"] = self.power_tenths
                                self.groups_state[gk]["power"] = protocol.format_power(self.power_tenths)
            if "mode" in cfg and cfg["mode"] is not None:
                m = str(cfg["mode"]).strip().upper()
                if m not in GROUP_MODES:
                    raise ValueError("无效组模式")
                self.mode = m
                if self.kind == "trigger" and self.group in TRIGGER_GROUPS:
                    self.groups_state[self.group]["mode"] = m
            if "hide_optical" in cfg and cfg["hide_optical"] is not None and self.is_speedlite:
                self.hide_optical = bool(cfg["hide_optical"])
                self._set_speedlite_wireless_mode(self.wireless_mode)
            if "wireless_mode" in cfg and cfg["wireless_mode"] is not None and self.kind != "trigger":
                self._set_speedlite_wireless_mode(cfg["wireless_mode"])
            elif "radio_mode" in cfg and cfg["radio_mode"] is not None and self.kind != "trigger":
                self._set_speedlite_wireless_mode(cfg["radio_mode"])
            if "sync_mode" in cfg and cfg["sync_mode"] is not None:
                sm = str(cfg["sync_mode"]).strip().upper()
                if sm not in SYNC_MODES:
                    raise ValueError("无效同步方式")
                self.sync_mode = sm
            if "zoom_mm" in cfg and cfg["zoom_mm"] is not None:
                zv = int(cfg["zoom_mm"])
                self.zoom_mm = 0 if zv <= 0 else min(ZOOM_OPTIONS[1:], key=lambda z: abs(z - zv))
            if "multi_times" in cfg and cfg["multi_times"] is not None:
                self.multi_times = max(1, min(40, int(cfg["multi_times"])))
            if "multi_hz" in cfg and cfg["multi_hz"] is not None:
                self.multi_hz = max(1, min(100, int(cfg["multi_hz"])))
            if "groups_state" in cfg:
                if not isinstance(cfg["groups_state"], dict):
                    raise ValueError("分组数据格式无效")
                for g_key, g_val in cfg["groups_state"].items():
                    gk = str(g_key).upper()
                    if gk not in TRIGGER_GROUPS or not isinstance(g_val, dict):
                        raise ValueError("无效分组或设置")
                    if "mode" in g_val and g_val["mode"] not in GROUP_MODES:
                        raise ValueError("无效组模式")
                    if g_val:
                        cur_e = self.groups_state[gk]
                        if g_val.get("mode") in GROUP_MODES:
                            cur_e["mode"] = str(g_val["mode"]).upper()
                        if g_val.get("power") is not None:
                            cur_e["power_tenths"] = protocol.parse_power(g_val["power"])
                        elif g_val.get("power_tenths") is not None:
                            cur_e["power_tenths"] = protocol.clamp_power_tenths(g_val["power_tenths"])
                        if (cur_e["mode"] == "M" and
                                not self.min_power_tenths <= cur_e["power_tenths"] <= self.max_power_tenths):
                            raise ValueError("手动功率超过当前可选范围")
                        cur_e["power"] = protocol.format_power(cur_e["power_tenths"])
                        if g_val.get("ttl_comp") is not None:
                            cur_e["ttl_comp"] = shooting.compensation(g_val["ttl_comp"])
                        if g_val.get("zoom") is not None:
                            cur_e["zoom"] = int(g_val["zoom"])
            if "beeper" in cfg and cfg["beeper"] is not None:
                self.beeper = bool(cfg["beeper"])
            if "modeling_lamp" in cfg and cfg["modeling_lamp"] is not None:
                self.modeling_lamp = bool(cfg["modeling_lamp"])
            if "led_dim" in cfg and cfg["led_dim"] is not None:
                self.led_dim = max(0, min(100, int(cfg["led_dim"])))
                if not self.led_flash_mode and self.led_dim > 0:
                    self.led_saved_dim = self.led_dim
            if "led_saved_dim" in cfg and cfg["led_saved_dim"] is not None:
                self.led_saved_dim = max(0, min(100, int(cfg["led_saved_dim"])))
            if "led_cct" in cfg and cfg["led_cct"] is not None:
                self.led_cct = max(2800, min(6500, int(cfg["led_cct"])))
            if "led_flash_mode" in cfg and cfg["led_flash_mode"] is not None:
                want_fm = bool(cfg["led_flash_mode"])
                if want_fm and not self.led_flash_mode and self.led_dim > 0:
                    self.led_saved_dim = self.led_dim
                self.led_flash_mode = want_fm
                if self.led_flash_mode:
                    self.modeling_lamp = True
            if "muted" in cfg and cfg["muted"] is not None:
                self.muted = bool(cfg["muted"])

            changed = {g for g, row in self.groups_state.items()
                       if (row["mode"], row["ttl_comp"]) != original[g]}
            shooting.validate(self, changed)
            if rebuild_needed or shooting.context(self) != before:
                # Do not carry an unsent request to another controller/channel.
                if rebuild_needed or shooting.destination(self) != destination:
                    self.pending_manual = frozenset()
                self.group_draft = None
                self.meter.clear()
                self.tcm_last = None
            else:
                for g in changed:
                    self.meter.clear(g)
            self._sync_led_live_dim()
            return rebuild_needed

    def _on_config_applied(self, rebuild_needed: bool) -> None:
        self.refresh_sync()

    def build_tx_burst(self, payload: bytes, kind: str = "short") -> list[dict[str, Any]]:
        """构造引闪器待发送的空中帧列表（抗重放开启时强制纯私有单发，禁用双发泄露）。"""
        self.refresh_sync()
        pub_sync = protocol.encode_public_sync(self.rf_id)
        priv_sync = protocol.encode_private_sync(self.key, self.rf_id)
        if self.is_anti_replay_active():
            return [{
                "sync": priv_sync,
                "payload": payload,
                "burst_tag": "antireplay_frame",
                "uc_source": self.exec_mode,
                "trace": [
                    "AntiReplayTX(strict single): SYNC=0x%04X PKTLEN=12 WHITE=1 OFFSET=%+dkHz TX_ID=%d"
                    % (priv_sync, self.freq_offset_khz(), self.tx_id)
                ],
            }]
        dual = bool(self.profile.get("dual_send"))
        if self.firmware_mode == "patched" and self.key_enabled and dual:
            if kind == "short" and len(payload) >= 2 and payload[0] == 0xD5:
                cmd = payload[1]
                if cmd not in (0x09, 0x19, 0x1A, 0x21, 0x29):
                    return [{
                        "sync": pub_sync,
                        "payload": payload,
                        "burst_tag": "single",
                        "uc_source": self.exec_mode,
                        "trace": list(self.last_uc_trace),
                    }]
            return [
                {
                    "sync": priv_sync,
                    "payload": payload,
                    "burst_tag": "key_frame",
                    "uc_source": self.exec_mode,
                    "trace": ["ModelDualTX(1/2): SYNC=0x%04X (KEY^ID%02d)" % (priv_sync, self.rf_id)],
                },
                {
                    "sync": pub_sync,
                    "payload": payload,
                    "burst_tag": "compat_public_frame",
                    "uc_source": self.exec_mode,
                    "trace": ["ModelDualTX(2/2): SYNC=0x%04X" % pub_sync],
                },
            ]
        return [{
            "sync": self.sync_word,
            "payload": payload,
            "burst_tag": "key_frame" if (self.firmware_mode == "patched" and self.key_enabled) else "single",
            "uc_source": self.exec_mode,
            "trace": list(self.last_uc_trace),
        }]

    def _group_payloads(self, groups, sync=None):
        """Send this controller's own settings. OFF must not revive a previous M level."""
        frames = []
        rule = shooting.limits(self, sync)
        for g in groups:
            row = self.groups_state[g]
            mode = row["mode"]
            if mode == "TTL" and (not rule or g not in rule["effective"]):
                mode = "OFF"
            frames.append(protocol.encode_mode_frame(g, mode))
            if mode == "M":
                frames.append(protocol.encode_power_frame(g, row["power_tenths"]))
        return frames

    def _prepare(self, params, sync):
        if self.wireless_mode != "TX" or self.single_contact:
            raise ValueError("需要数字主控模式")
        targets = shooting.targets(self, params, sync)
        allowed = "BCDEF" if self.shifted_groups else "ABCDE"
        return self.meter.prepare(targets, sync, shooting.protocol(self), allowed=allowed)

    def _group_selection(self, action, params):
        if (self.device_id not in catalog.IT30 | catalog.V100 or self.wireless_mode != "TX"
                or not self.gr_enabled or self.firmware_mode != "patched"):
            raise ValueError("当前机型或模式没有此选组页")
        if action == "preview_groups":
            self.group_draft = shooting.selection(self, params.get("groups"), params.get("remove_hidden", False))
            return deepcopy(self.group_draft)
        if action == "confirm_groups":
            if self.group_draft is None:
                raise ValueError("请先预览组清单")
            selected = self.group_draft["selected"]
            for g in set(self.selected_groups).symmetric_difference(selected):
                self.groups_state[g]["mode"] = "OFF"
                self.meter.clear(g)
            self.selected_groups = selected
            self.pending_manual = self.pending_manual.intersection(selected)
        self.group_draft = None
        return {"selected": list(self.selected_groups)}

    def perform_action(self, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """执行设备动作，返回 {"result": {...}, "tx_burst": [...]}。"""
        act = str(action or "").strip().lower()
        p = dict(params or {})
        tx_burst: list[dict[str, Any]] = []
        result: dict[str, Any] = {"action": act}

        _FIRE_CMDS = {
            "test_fire": protocol.CMD_TEST_FIRE,
            "test": protocol.CMD_TEST_FIRE,
            "shutter_fire": protocol.CMD_SHUTTER_FIRE,
            "hss_fire": protocol.CMD_HSS_FIRE,
            "preflash": protocol.CMD_PREFLASH,
            "multi_fire": protocol.CMD_MULTI_FIRE,
        }

        with self._lock:
            if act in ("preview_groups", "confirm_groups", "cancel_groups"):
                result.update(self._group_selection(act, p))
            elif act == "receive_preparation":
                selected = shooting.receive(self, p.get("frames"))
                result["measurement"] = list(selected) if selected else None
            elif act == "prepare_exposure":
                result["sequence"] = self._prepare(p, self.sync_mode)
            elif act == "cancel_exposure":
                result["cancelled"] = self.meter.cancel(p.get("sequence"))
            elif act in _FIRE_CMDS:
                # 热靴灯只有 2.4G TX 模式可以引闪其他节点，test_flash 始终仅本机试闪。
                if self.wireless_mode != "TX":
                    if act not in ("test_fire", "test"):
                        raise ValueError("无线引闪需要 2.4G TX 模式")
                    self.flash_count += 1
                    result["flash_count"] = self.flash_count
                    if self.led_flash_mode:
                        result.update(self._trigger_led_pulse())
                else:
                    if self.single_contact and (act in ("hss_fire", "preflash", "multi_fire")
                                                or "sequence" in p):
                        raise ValueError("单触点仅支持手动触发")
                    cmd_code = _FIRE_CMDS[act]
                    arg0 = 0
                    arg1 = 0
                    if act == "shutter_fire" and self.sync_mode == "HSS":
                        cmd_code = protocol.CMD_HSS_FIRE
                    elif act == "multi_fire":
                        arg0 = max(1, min(40, int(p.get("times", self.multi_times))))
                        arg1 = max(1, min(100, int(p.get("hz", self.multi_hz))))
                        self.multi_times = arg0
                        self.multi_hz = arg1
                    sync = "HSS" if cmd_code == protocol.CMD_HSS_FIRE else self.sync_mode
                    shutter = act in ("shutter_fire", "hss_fire")
                    digital = shutter and not self.single_contact
                    resend = []
                    if shutter and (self.shoot_mode == "ALL" or self.pending_manual):
                        resend = [g for g in shooting.sync_groups(self) if self.shoot_mode == "ALL"
                                  or (g in self.pending_manual and self.groups_state[g]["mode"] == "M")]
                    if shutter and not digital and (p.get("ready", True) is not True or p.get("main", True) is not True):
                        return {"result": {"action": act, "ignored": "no_main"}, "tx_burst": []}
                    if digital:
                        fired = set(shooting.groups(p["fired"])) if "fired" in p else None
                        if "sequence" in p:
                            seq = p["sequence"]
                            if type(seq) is not int or self.meter.pending != seq:
                                return {"result": {"action": act, "ignored": "stale"}, "tx_burst": []}
                            if self.meter.pending_sync != sync:
                                self.meter.cancel(seq)
                                return {"result": {"action": act, "ignored": "sync"}, "tx_burst": []}
                        else:
                            seq = self._prepare(p, sync)
                        if p.get("ready", True) is not True or p.get("main", True) is not True:
                            self.meter.cancel(seq)
                            return {"result": {"action": act, "ignored": "no_main"}, "tx_burst": []}
                        if fired is None:
                            fired = set(self.meter.staged)
                    payload = protocol.encode_short_frame(cmd_code, arg0=arg0, arg1=arg1)
                    for frame in self._group_payloads(resend, sync):
                        tx_burst.extend(self.build_tx_burst(frame, kind="prop"))
                    tx_burst.extend(self.build_tx_burst(payload, kind="short"))
                    if shutter:
                        self.pending_manual = frozenset()
                    if digital:
                        result["sequence"] = seq
                        result["metered"] = sorted(self.meter.staged.keys() & fired)
                        self.meter.finish(seq, main=True, ready=True, fired=fired)
                    result["payload_hex"] = payload.hex().upper()
                    result["sync_mode"] = sync
                    if self.led_flash_mode:
                        pulse_info = self._trigger_led_pulse()
                        result.update(pulse_info)
                        target_grp = str(p.get("group") or "ALL").upper()
                        pulse_payload = protocol.encode_prop_frame(
                            target_grp, protocol.PROP_LED_DIM, pulse_info["led_last_restore_dim"]
                        )
                        tx_burst.extend(
                            self._build_tagged_tx_burst(
                                pulse_payload,
                                kind="prop",
                                primary_tag="led_flash_pulse",
                                compat_tag="led_flash_pulse_compat",
                            )
                        )
                        result["led_pulse_payload_hex"] = pulse_payload.hex().upper()
                    self.tx_count += len(tx_burst)
            elif act == "test_flash":
                self.flash_count += 1
                result["flash_count"] = self.flash_count
                if self.led_flash_mode:
                    result.update(self._trigger_led_pulse())
            elif act in ("toggle_key", "long_press_wheel", "touch_key_mode"):
                if self.firmware_mode == "original":
                    result["changed"] = False
                    result["note"] = "原版固件不含私有密钥开关"
                else:
                    want = (not self.key_enabled) if "enabled" not in p else bool(p["enabled"])
                    prev = self.key_enabled
                    self.configure({"key_enabled": want})
                    result["changed"] = (prev != self.key_enabled)
                    result["key_enabled"] = self.key_enabled
                    result["sync_hex"] = "0x%04X" % self.sync_word
                    # 若设备开启密钥时支持发提示音短帧 D5 00（如 X3-C / X3 Pro S keybtn / 标注 D5 00 的设备）
                    usage_on = self.usage.get("on_state", "") if isinstance(self.usage, dict) else ""
                    sends_beep = (
                        self.device_id == "x3c"
                        or (self.device_id == "x3pros" and not self._is_id99_mode())
                        or ("D5 00" in usage_on or "D500" in usage_on)
                    )
                    if sends_beep and not prev and self.key_enabled:
                        priv_sync = protocol.encode_private_sync(self.key, self.rf_id)
                        beep_payload = protocol.encode_short_frame(protocol.CMD_KEY_BEEP, length=2)
                        tx_burst = [{
                            "sync": priv_sync,
                            "payload": beep_payload,
                            "burst_tag": "key_beep_hint",
                            "uc_source": self.exec_mode,
                            "trace": ["ModelKeyOnBeep: SYNC=0x%04X -> [D5 00]" % priv_sync],
                        }]
                        self.tx_count += 1
                        result["beep_frame_sent"] = True
            elif act in ("toggle_anti_replay", "set_anti_replay"):
                if self.firmware_mode == "original":
                    result["changed"] = False
                    result["anti_replay"] = False
                    result["note"] = "原版固件不含 3 层抗重放保护"
                else:
                    if "enabled" in p:
                        want_ar = bool(p["enabled"])
                    elif "anti_replay" in p:
                        want_ar = bool(p["anti_replay"])
                    else:
                        want_ar = not self.anti_replay
                    prev_ar = self.anti_replay
                    self.configure({"anti_replay": want_ar})
                    result.update({
                        "changed": prev_ar != self.anti_replay,
                        "anti_replay": self.anti_replay,
                        "anti_replay_active": self.is_anti_replay_active(),
                        "tx_id": self.tx_id,
                        "freq_offset_khz": self.freq_offset_khz(),
                        "ar_ctr": self.ar_ctr,
                    })
            elif act == "set_tx_id":
                self.configure({"tx_id": p.get("tx_id", p.get("slot", (self.tx_id + 1) & 3))})
                result.update({"tx_id": self.tx_id, "ar_ctr": self.ar_ctr})
            elif act == "clear_atk_alarm":
                self._ar_rx.clear_alarm()
                result.update({"atk_alarm": self.atk_alarm, "atk_count": self.atk_count})
            elif act in ("reboot_node", "power_cycle"):
                self.meter.clear()
                self.pending_manual = frozenset()
                self.group_draft = None
                self.tcm_last = None
                if self.kind == "trigger":
                    self._ar_tx.reboot()
                else:
                    self._ar_rx.reboot()
                result.update({
                    "rebooted": True,
                    "ar_epoch": self.ar_epoch,
                    "ar_ctr": self.ar_ctr,
                    "ar_last_ctrs": list(self._ar_rx.last_ctr),
                    "atk_alarm": self.atk_alarm,
                })
            elif act == "advance_ar_counter":
                steps = max(1, min(100_000, int(p.get("steps", p.get("delta", 4200)))))
                for _ in range(steps):
                    self._ar_tx.seq += 1
                    if self._ar_tx.seq >= (1 << antireplay.EPOCH_SHIFT):
                        self._ar_tx.seq = 0
                        self._ar_tx.epoch = (self._ar_tx.epoch + 1) & 0x3FFFF
                        self._ar_tx.flash_writes += 1
                result.update({
                    "steps": steps,
                    "ar_epoch": self.ar_epoch,
                    "ar_ctr": self.ar_ctr,
                    "ar_flash_writes": self._ar_tx.flash_writes,
                })
            elif act in ("toggle_radio_mode", "set_radio_mode"):
                if self.kind == "trigger":
                    self.wireless_mode = "TX"
                    self.radio_mode = "tx"
                elif not self.is_speedlite:
                    self.wireless_mode = "RX"
                    self.radio_mode = "rx"
                else:
                    req_raw = p.get("wireless_mode") if p.get("wireless_mode") is not None else p.get("radio_mode")
                    if req_raw is not None and str(req_raw).strip() != "":
                        self._set_speedlite_wireless_mode(req_raw)
                    else:
                        self._set_speedlite_wireless_mode("ONCAM" if self.wireless_mode == "RX" else "RX")
                result.update({
                    "radio_mode": self.radio_mode,
                    "wireless_mode": self.wireless_mode,
                    "wireless_mode_label": WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode),
                    "wireless_mode_choices": list(self.wireless_mode_choices()),
                    "hide_optical": self.hide_optical,
                    "power": protocol.format_power(self.power_tenths),
                    "power_tenths": self.power_tenths,
                    "min_power": protocol.format_power(self.min_power_tenths),
                    "max_power": protocol.format_power(self.max_power_tenths),
                })
            elif act in ("cycle_wireless_mode", "cycle_sync_mode"):
                choices = self.wireless_mode_choices()
                if self.is_speedlite and choices:
                    req_raw = p.get("wireless_mode") if p.get("wireless_mode") is not None else p.get("mode")
                    if req_raw is not None and str(req_raw).strip() != "":
                        self._set_speedlite_wireless_mode(req_raw)
                    else:
                        cur_idx = choices.index(self.wireless_mode) if self.wireless_mode in choices else -1
                        self._set_speedlite_wireless_mode(choices[(cur_idx + 1) % len(choices)])
                result.update({
                    "radio_mode": self.radio_mode,
                    "wireless_mode": self.wireless_mode,
                    "wireless_mode_label": WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode),
                    "wireless_mode_choices": list(self.wireless_mode_choices()),
                    "hide_optical": self.hide_optical,
                    "power": protocol.format_power(self.power_tenths),
                    "power_tenths": self.power_tenths,
                })
            elif act in ("toggle_hide_optical", "set_hide_optical"):
                if self.is_speedlite:
                    if "enabled" in p:
                        self.hide_optical = bool(p["enabled"])
                    elif "hide_optical" in p:
                        self.hide_optical = bool(p["hide_optical"])
                    else:
                        self.hide_optical = not self.hide_optical
                    self._set_speedlite_wireless_mode(self.wireless_mode)
                result.update({
                    "hide_optical": self.hide_optical,
                    "radio_mode": self.radio_mode,
                    "wireless_mode": self.wireless_mode,
                    "wireless_mode_label": WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode),
                    "wireless_mode_choices": list(self.wireless_mode_choices()),
                })
            elif act == "touch_cycle_mode":
                if self.single_contact:
                    raise ValueError("单触点仅支持手动触发")
                modes = ("M", "TTL", "MULTI")
                req_mode = str(p.get("mode") or "").strip().upper()
                if req_mode in modes:
                    self.mode = req_mode
                else:
                    idx = modes.index(self.mode) if self.mode in modes else 0
                    self.mode = modes[(idx + 1) % len(modes)]
                result["mode"] = self.mode
                if self.kind == "trigger":
                    target_grp = str(p.get("group") or "ALL").upper()
                    payload = protocol.encode_mode_frame(target_grp, self.mode)
                    tx_burst = self.build_tx_burst(payload, kind="prop")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
            elif act == "toggle_led_flash_mode":
                target_grp = str(p.get("group") or ("ALL" if self.kind == "trigger" else self.group)).upper()
                want_fm = (not self.led_flash_mode) if "enabled" not in p else bool(p["enabled"])
                fm_burst, emitted_hex = self._apply_led_flash_mode(want_fm, target_grp)
                tx_burst.extend(fm_burst)
                if tx_burst:
                    self.tx_count += len(tx_burst)
                result.update({
                    "group": target_grp,
                    "modeling_lamp": self.modeling_lamp,
                    "led_dim": self.led_dim,
                    "led_cct": self.led_cct,
                    "led_flash_mode": self.led_flash_mode,
                    "led_saved_dim": self.led_saved_dim,
                    "led_live_dim": self.led_live_dim,
                    "led_pulse_count": self.led_pulse_count,
                    "led_pulse_ts": self.led_pulse_ts,
                    "led_pulse_ms": self.led_pulse_ms,
                    "payloads_hex": emitted_hex,
                    "frames_emitted": len(tx_burst),
                })
            elif act == "led_control":
                target_grp = str(p.get("group") or ("ALL" if self.kind == "trigger" else self.group)).upper()
                emitted_hex: list[str] = []
                any_cmd = False
                if "global_on" in p and p["global_on"] is not None:
                    any_cmd = True
                    self.modeling_lamp = bool(p["global_on"])
                    if self.kind == "trigger":
                        cmd = protocol.CMD_MODEL_ON if self.modeling_lamp else protocol.CMD_MODEL_OFF
                        payload = protocol.encode_short_frame(cmd)
                        tx_burst.extend(self._build_tagged_tx_burst(payload, kind="short"))
                        emitted_hex.append(payload.hex().upper())
                if "on" in p and p["on"] is not None:
                    any_cmd = True
                    self.modeling_lamp = bool(p["on"])
                    if self.kind == "trigger":
                        payload = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_SWITCH, 1 if self.modeling_lamp else 0)
                        tx_burst.extend(self._build_tagged_tx_burst(payload, kind="prop"))
                        emitted_hex.append(payload.hex().upper())
                if "dim" in p and p["dim"] is not None:
                    any_cmd = True
                    dim_val = max(0, min(100, int(p["dim"])))
                    if dim_val > 0:
                        self.led_saved_dim = dim_val
                    if self.led_flash_mode:
                        # 闪光模式下维持待机 0%，仅更新目标亮度 led_saved_dim
                        self.led_dim = 0
                    else:
                        self.led_dim = dim_val
                        if self.kind == "trigger":
                            p_mode = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_MODE, 0)
                            tx_burst.extend(self._build_tagged_tx_burst(p_mode, kind="prop"))
                            emitted_hex.append(p_mode.hex().upper())
                            p_dim = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_DIM, self.led_dim)
                            tx_burst.extend(self._build_tagged_tx_burst(p_dim, kind="prop"))
                            emitted_hex.append(p_dim.hex().upper())
                if "cct" in p and p["cct"] is not None:
                    any_cmd = True
                    self.led_cct = max(2800, min(6500, int(p["cct"])))
                    cct_code = round(self.led_cct / 100)
                    if self.kind == "trigger":
                        p_cct = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_CCT, cct_code)
                        tx_burst.extend(self._build_tagged_tx_burst(p_cct, kind="prop"))
                        emitted_hex.append(p_cct.hex().upper())
                if "flash_mode" in p and p["flash_mode"] is not None:
                    any_cmd = True
                    fm_burst, fm_hex = self._apply_led_flash_mode(bool(p["flash_mode"]), target_grp)
                    tx_burst.extend(fm_burst)
                    emitted_hex.extend(fm_hex)
                if not any_cmd:
                    self.modeling_lamp = not self.modeling_lamp
                    if self.kind == "trigger":
                        payload = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_SWITCH, 1 if self.modeling_lamp else 0)
                        tx_burst.extend(self._build_tagged_tx_burst(payload, kind="prop"))
                        emitted_hex.append(payload.hex().upper())
                self._sync_led_live_dim()
                if tx_burst:
                    self.tx_count += len(tx_burst)
                result.update({
                    "group": target_grp,
                    "modeling_lamp": self.modeling_lamp,
                    "led_dim": self.led_dim,
                    "led_cct": self.led_cct,
                    "led_flash_mode": self.led_flash_mode,
                    "led_saved_dim": self.led_saved_dim,
                    "led_live_dim": self.led_live_dim,
                    "led_pulse_count": self.led_pulse_count,
                    "led_pulse_ts": self.led_pulse_ts,
                    "led_pulse_ms": self.led_pulse_ms,
                    "payloads_hex": emitted_hex,
                    "frames_emitted": len(tx_burst),
                })
            elif act == "set_power":
                step_val = p.get("power", p.get("value", self.power_tenths))
                self.power_tenths = _clamp_in_bounds(protocol.parse_power(step_val), self.min_power_tenths, self.max_power_tenths)
                target_grp = str(p.get("group") or ("ALL" if self.kind == "trigger" else self.group)).strip().upper()
                if target_grp not in TRIGGER_GROUPS and target_grp != "ALL":
                    target_grp = "ALL" if self.kind == "trigger" else self.group
                result["power"] = protocol.format_power(self.power_tenths)
                result["power_tenths"] = self.power_tenths
                if self.kind == "trigger":
                    if target_grp in TRIGGER_GROUPS:
                        if self.groups_state[target_grp].get("mode") == "OFF":
                            self.groups_state[target_grp]["mode"] = "M"
                        self.groups_state[target_grp]["power_tenths"] = self.power_tenths
                        self.groups_state[target_grp]["power"] = result["power"]
                    elif target_grp == "ALL":
                        for gk in TRIGGER_GROUPS:
                            if self.groups_state[gk]["mode"] != "OFF":
                                self.groups_state[gk]["power_tenths"] = self.power_tenths
                                self.groups_state[gk]["power"] = result["power"]
                    payload = protocol.encode_power_frame(target_grp, self.power_tenths)
                    tx_burst = self.build_tx_burst(payload, kind="prop")
                    self.tx_count += len(tx_burst)
                    result["group"] = target_grp
                    result["payload_hex"] = payload.hex().upper()
                    result["groups_state"] = self._export_groups_state()
            elif act == "set_power_bounds":
                fields = ("min_power", "min_power_tenths", "max_power", "max_power_tenths")
                self.configure({k: p[k] for k in fields if k in p})
                result.update({
                    "min_power_tenths": self.min_power_tenths,
                    "min_power": protocol.format_power(self.min_power_tenths),
                    "max_power_tenths": self.max_power_tenths,
                    "max_power": protocol.format_power(self.max_power_tenths),
                    "power": protocol.format_power(self.power_tenths),
                    "power_tenths": self.power_tenths,
                    "groups_state": self._export_groups_state(),
                })
            elif act == "power_up":
                delta = abs(int(p.get("step", 1)))
                self.power_tenths = _step_power_tenths(self.power_tenths, delta, self.min_power_tenths, self.max_power_tenths)
                if self.kind == "trigger":
                    if self.group in TRIGGER_GROUPS:
                        self.groups_state[self.group]["power_tenths"] = self.power_tenths
                        self.groups_state[self.group]["power"] = protocol.format_power(self.power_tenths)
                    elif self.group == "ALL":
                        for gk in TRIGGER_GROUPS:
                            if self.groups_state[gk]["mode"] != "OFF":
                                self.groups_state[gk]["power_tenths"] = self.power_tenths
                                self.groups_state[gk]["power"] = protocol.format_power(self.power_tenths)
                result["power"] = protocol.format_power(self.power_tenths)
                result["power_tenths"] = self.power_tenths
            elif act == "power_down":
                delta = abs(int(p.get("step", 1)))
                self.power_tenths = _step_power_tenths(self.power_tenths, -delta, self.min_power_tenths, self.max_power_tenths)
                if self.kind == "trigger":
                    if self.group in TRIGGER_GROUPS:
                        self.groups_state[self.group]["power_tenths"] = self.power_tenths
                        self.groups_state[self.group]["power"] = protocol.format_power(self.power_tenths)
                    elif self.group == "ALL":
                        for gk in TRIGGER_GROUPS:
                            if self.groups_state[gk]["mode"] != "OFF":
                                self.groups_state[gk]["power_tenths"] = self.power_tenths
                                self.groups_state[gk]["power"] = protocol.format_power(self.power_tenths)
                result["power"] = protocol.format_power(self.power_tenths)
                result["power_tenths"] = self.power_tenths
            elif act == "set_group_mode":
                grp = str(p.get("group") or "A").strip().upper()
                if grp not in TRIGGER_GROUPS:
                    raise ValueError("无效组地址")
                entry = self.groups_state[grp]
                req_m = str(p.get("mode") or "").strip().upper()
                if req_m in GROUP_MODES:
                    next_m = req_m
                else:
                    cur_m = str(entry.get("mode") or "M").upper()
                    idx = GROUP_MODES.index(cur_m) if cur_m in GROUP_MODES else 0
                    next_m = GROUP_MODES[(idx + 1) % len(GROUP_MODES)]
                if next_m == "M" and not self.min_power_tenths <= entry["power_tenths"] <= self.max_power_tenths:
                    raise ValueError("请先选择范围内的手动功率")
                if grp not in self.selected_groups and next_m != "OFF":
                    raise ValueError("请先选择此组")
                if next_m == "TTL":
                    shooting.require_ttl(self, grp)
                if next_m == "MULTI" and self.single_contact:
                    raise ValueError("单触点模式不能使用频闪")
                if next_m != entry["mode"]:
                    self.meter.clear(grp)
                entry["mode"] = next_m
                if self.group == grp and next_m in ("M", "TTL", "MULTI"):
                    self.mode = next_m
                if self.kind == "trigger":
                    payload = protocol.encode_mode_frame(grp, next_m)
                    tx_burst = self.build_tx_burst(payload, kind="prop")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
                result.update({
                    "group": grp,
                    "mode": next_m,
                    "groups_state": self._export_groups_state(),
                })
            elif act == "set_group_power":
                grp = str(p.get("group") or (self.group if self.group in TRIGGER_GROUPS else "A")).strip().upper()
                if grp not in TRIGGER_GROUPS:
                    raise ValueError("无效组地址")
                if grp not in self.selected_groups:
                    raise ValueError("请先选择此组")
                entry = dict(self.groups_state[grp])
                cur_t = int(entry.get("power_tenths", self.power_tenths))
                has_ttl_delta = ("ttl_delta" in p and p["ttl_delta"] is not None)
                if has_ttl_delta:
                    shooting.require_ttl(self, grp)
                if p.get("power") is not None:
                    requested = protocol.parse_power(p["power"])
                    if not self.min_power_tenths <= requested <= self.max_power_tenths:
                        raise ValueError("手动功率超过当前可选范围")
                if entry.get("mode") == "OFF":
                    entry["mode"] = "TTL" if (has_ttl_delta and p.get("power") is None and p.get("delta") is None and p.get("step") is None) else "M"
                if has_ttl_delta:
                    comp = float(entry.get("ttl_comp", 0.0)) + float(p["ttl_delta"])
                    entry["ttl_comp"] = shooting.compensation(comp)
                if "power" in p and p["power"] is not None:
                    new_t = _clamp_in_bounds(protocol.parse_power(p["power"]), self.min_power_tenths, self.max_power_tenths)
                elif "delta" in p and p["delta"] is not None:
                    new_t = _step_power_tenths(cur_t, int(p["delta"]), self.min_power_tenths, self.max_power_tenths)
                elif "step" in p and p["step"] is not None:
                    new_t = _step_power_tenths(cur_t, int(p["step"]), self.min_power_tenths, self.max_power_tenths)
                else:
                    new_t = _clamp_in_bounds(cur_t, self.min_power_tenths, self.max_power_tenths)
                if entry != self.groups_state[grp] or new_t != cur_t:
                    self.meter.clear(grp)
                self.groups_state[grp] = entry
                entry["power_tenths"] = new_t
                entry["power"] = protocol.format_power(new_t)
                if self.group == grp or self.group == "ALL":
                    self.power_tenths = new_t
                if self.kind == "trigger":
                    if has_ttl_delta and entry.get("mode") == "TTL" and p.get("power") is None and p.get("delta") is None and p.get("step") is None:
                        ev_byte = max(0, min(60, int(round((entry["ttl_comp"] + 3.0) * 10))))
                        payload = protocol.encode_prop_frame(grp, protocol.PROP_TTL_COMP, ev_byte)
                    else:
                        payload = protocol.encode_power_frame(grp, new_t)
                    tx_burst = self.build_tx_burst(payload, kind="prop")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
                result.update({
                    "group": grp,
                    "mode": entry["mode"],
                    "power": entry["power"],
                    "power_tenths": new_t,
                    "ttl_comp": entry["ttl_comp"],
                    "groups_state": self._export_groups_state(),
                })
            elif act == "set_group_ev":
                grp = str(p.get("group") or (self.group if self.group in TRIGGER_GROUPS else "A")).strip().upper()
                if grp not in TRIGGER_GROUPS:
                    raise ValueError("无效组地址")
                shooting.require_ttl(self, grp)
                entry = self.groups_state[grp]
                if "ttl_comp" in p and p["ttl_comp"] is not None:
                    comp = float(p["ttl_comp"])
                elif "ev" in p and p["ev"] is not None:
                    comp = float(p["ev"])
                elif "value" in p and p["value"] is not None:
                    comp = float(p["value"])
                else:
                    d_ev = float(p.get("delta", p.get("ttl_delta", p.get("step", 0.3))))
                    comp = float(entry.get("ttl_comp", 0.0)) + d_ev
                new_comp = shooting.compensation(comp)
                if entry["mode"] == "OFF" or entry["ttl_comp"] != new_comp:
                    self.meter.clear(grp)
                if entry["mode"] == "OFF":
                    entry["mode"] = "TTL"
                entry["ttl_comp"] = new_comp
                if self.group == grp or self.group == "ALL":
                    self.ttl_comp = entry["ttl_comp"]
                if self.kind == "trigger":
                    ev_byte = max(0, min(60, int(round((entry["ttl_comp"] + 3.0) * 10))))
                    payload = protocol.encode_prop_frame(grp, protocol.PROP_TTL_COMP, ev_byte)
                    tx_burst = self.build_tx_burst(payload, kind="prop")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
                result.update({
                    "group": grp,
                    "mode": entry["mode"],
                    "ttl_comp": entry["ttl_comp"],
                    "groups_state": self._export_groups_state(),
                })
            elif act == "all_power_step":
                delta = int(p.get("delta", p.get("step", 3)))
                if delta == 0:
                    delta = 3
                emitted_hex: list[str] = []
                updated_groups: list[str] = []
                for gk in TRIGGER_GROUPS:
                    entry = self.groups_state[gk]
                    if entry.get("mode") == "OFF":
                        continue
                    if entry.get("mode") == "TTL":
                        self.meter.clear(gk)
                        comp = float(entry.get("ttl_comp", 0.0)) + delta / 10
                        entry["ttl_comp"] = max(-3.0, min(3.0, round(comp, 1)))
                        payload = protocol.encode_prop_frame(gk, protocol.PROP_TTL_COMP,
                                                             round((entry["ttl_comp"] + 3) * 10))
                    else:
                        new_t = _step_power_tenths(entry["power_tenths"], delta,
                                                   self.min_power_tenths, self.max_power_tenths)
                        entry["power_tenths"] = new_t
                        entry["power"] = protocol.format_power(new_t)
                        payload = protocol.encode_power_frame(gk, new_t)
                    updated_groups.append(gk)
                    if self.kind == "trigger":
                        tx_burst.extend(self.build_tx_burst(payload, kind="prop"))
                        emitted_hex.append(payload.hex().upper())
                if self.group in TRIGGER_GROUPS:
                    self.power_tenths = self.groups_state[self.group]["power_tenths"]
                elif updated_groups:
                    self.power_tenths = self.groups_state[updated_groups[0]]["power_tenths"]
                if tx_burst:
                    self.tx_count += len(tx_burst)
                result.update({
                    "delta": delta,
                    "updated_groups": updated_groups,
                    "power": protocol.format_power(self.power_tenths),
                    "power_tenths": self.power_tenths,
                    "payloads_hex": emitted_hex,
                    "groups_state": self._export_groups_state(),
                })
            elif act == "tcm_convert":
                req_grp = str(p.get("group") or "").strip().upper()
                if req_grp and req_grp not in (*TRIGGER_GROUPS, "ALL"):
                    raise ValueError("无效组地址")
                targets = [req_grp] if req_grp in TRIGGER_GROUPS else [
                    gk for gk in TRIGGER_GROUPS if self.groups_state[gk].get("mode") == "TTL"
                ]
                converted: list[dict[str, Any]] = []
                emitted_hex_tcm: list[str] = []
                for gk in targets:
                    entry = self.groups_state[gk]
                    shot = self.meter.lookup(gk, self.sync_mode, shooting.protocol(self))
                    if entry["mode"] != "TTL" or shot is None:
                        continue
                    m_tenths = 90 - shot.command.manual()
                    if not self.min_power_tenths <= m_tenths <= self.max_power_tenths:
                        continue
                    self.meter.clear(gk)
                    entry["mode"] = "M"
                    entry["power_tenths"] = m_tenths
                    entry["power"] = protocol.format_power(m_tenths)
                    entry["ttl_comp"] = 0.0
                    converted.append({"group": gk, "source": shot.command.source, "mode": "M", "power": entry["power"], "power_tenths": m_tenths})
                    if self.kind == "trigger":
                        p_m = protocol.encode_mode_frame(gk, "M")
                        p_p = protocol.encode_power_frame(gk, m_tenths)
                        tx_burst.extend(self.build_tx_burst(p_m, kind="prop"))
                        tx_burst.extend(self.build_tx_burst(p_p, kind="prop"))
                        emitted_hex_tcm.extend([p_m.hex().upper(), p_p.hex().upper()])
                if converted and (self.group in targets or self.group == "ALL"):
                    self._sync_active_trigger_mirror(converted[0]["group"])
                if tx_burst:
                    self.tx_count += len(tx_burst)
                self.tcm_last = {"ts": round(time.time() * 1000), "converted": converted} if converted else None
                if not converted:
                    result["reason"] = "需要该组在当前协议和同步方式下的有效主闪指令"
                result.update({
                    "converted": converted,
                    "tcm_last": self.tcm_last,
                    "payloads_hex": emitted_hex_tcm,
                    "groups_state": self._export_groups_state(),
                })
            elif act == "set_sync_mode":
                previous = self.sync_mode
                req_sm = str(p.get("sync_mode") or "").strip().upper()
                if req_sm in SYNC_MODES:
                    self.sync_mode = req_sm
                else:
                    idx_s = SYNC_MODES.index(self.sync_mode) if self.sync_mode in SYNC_MODES else 0
                    self.sync_mode = SYNC_MODES[(idx_s + 1) % len(SYNC_MODES)]
                if self.single_contact and self.sync_mode == "HSS":
                    self.sync_mode = previous
                    raise ValueError("单触点模式不能使用高速同步")
                if self.sync_mode != previous:
                    self.meter.clear()
                    self.tcm_last = None
                if self.kind == "trigger":
                    sm_code = SYNC_MODES.index(self.sync_mode)
                    payload = protocol.encode_prop_frame("ALL", 0xC2, sm_code)
                    tx_burst = self.build_tx_burst(payload, kind="prop")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
                result["sync_mode"] = self.sync_mode
            elif act == "set_zoom":
                req_z = p.get("zoom_mm")
                if req_z is not None:
                    zv = int(req_z)
                    self.zoom_mm = 0 if zv <= 0 else min(ZOOM_OPTIONS[1:], key=lambda z: abs(z - zv))
                else:
                    idx_z = ZOOM_OPTIONS.index(self.zoom_mm) if self.zoom_mm in ZOOM_OPTIONS else 0
                    self.zoom_mm = ZOOM_OPTIONS[(idx_z + 1) % len(ZOOM_OPTIONS)]
                z_grp = str(p.get("group") or "ALL").upper()
                for gk in TRIGGER_GROUPS:
                    if z_grp == "ALL" or z_grp == gk:
                        self.groups_state[gk]["zoom"] = self.zoom_mm
                if self.kind == "trigger":
                    z_code = 0 if self.zoom_mm == 0 else min(200, self.zoom_mm)
                    payload = protocol.encode_prop_frame(z_grp, 0xD4, z_code)
                    tx_burst = self.build_tx_burst(payload, kind="prop")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
                result.update({"zoom_mm": self.zoom_mm, "groups_state": self._export_groups_state()})
            elif act == "set_multi_params":
                if "times" in p and p["times"] is not None:
                    self.multi_times = max(1, min(40, int(p["times"])))
                if "hz" in p and p["hz"] is not None:
                    self.multi_hz = max(1, min(100, int(p["hz"])))
                result.update({"multi_times": self.multi_times, "multi_hz": self.multi_hz})
            elif act == "sync_all_groups":
                include_off = bool(p.get("include_off") or p.get("all_16"))
                synced = shooting.sync_groups(self, include_off=include_off)
                payloads = self._group_payloads(synced)
                for frame in payloads:
                    tx_burst.extend(self.build_tx_burst(frame, kind="prop"))
                if tx_burst:
                    self.tx_count += len(tx_burst)
                result.update({
                    "synced_groups": synced,
                    "payloads_hex": [frame.hex().upper() for frame in payloads],
                    "groups_state": self._export_groups_state(),
                })
            elif act == "toggle_modeling":
                self.modeling_lamp = not self.modeling_lamp if "enabled" not in p else bool(p["enabled"])
                self._sync_led_live_dim()
                result["modeling_lamp"] = self.modeling_lamp
                result["led_live_dim"] = self.led_live_dim
                if self.kind == "trigger":
                    cmd = protocol.CMD_MODEL_ON if self.modeling_lamp else protocol.CMD_MODEL_OFF
                    payload = protocol.encode_short_frame(cmd)
                    tx_burst = self.build_tx_burst(payload, kind="short")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
            elif act == "toggle_beeper":
                self.beeper = not self.beeper if "enabled" not in p else bool(p["enabled"])
                result["beeper"] = self.beeper
                if self.kind == "trigger":
                    cmd = protocol.CMD_BEEP_ON if self.beeper else protocol.CMD_BEEP_OFF
                    payload = protocol.encode_short_frame(cmd)
                    tx_burst = self.build_tx_burst(payload, kind="short")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
            elif act == "send_raw":
                raw_hex = str(p.get("hex") or p.get("payload") or "D5090000").replace(" ", "")
                payload = bytes.fromhex(raw_hex)
                kind = "prop" if (payload and payload[0] == 0xA9) else "short"
                tx_burst = self.build_tx_burst(payload, kind=kind)
                self.tx_count += len(tx_burst)
                result["payload_hex"] = payload.hex().upper()
            elif act == "reset":
                self.meter.clear()
                self.tcm_last = None
                self.ttl_protocol = "standard"
                self.ttl_receive = "auto"
                self.shoot_mode = "ONE"
                self.single_contact = False
                self.pending_manual = frozenset()
                self.group_draft = None
                self.flash_count = 0
                self.beep_count = 0
                self.tx_count = 0
                self.rx_count = 0
                self.led_pulse_count = 0
                self.led_pulse_ts = 0
                self.led_last_restore_dim = 0
                self._sync_led_live_dim()
                self.last_event = None
                self.refresh_sync()
                result["reset"] = True
            else:
                raise ValueError("不支持的动作: %s" % act)

            self.last_event = {
                "ts": round(time.time() * 1000),
                "kind": "action",
                "action": act,
                "result": result,
            }
            return {"result": result, "tx_burst": tx_burst}

    def _apply_rx_frame_state(self, frame: dict[str, Any]) -> dict[str, Any]:
        """按Godox协议语义把收到的帧应用到闪光灯/接收器状态，返回 {effect, reason, detail}。"""
        dec = frame["decoded"]
        btag = str(frame.get("burst_tag") or "")
        if self.is_speedlite and self.radio_mode != "rx":
            lbl = WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode)
            reason = "本机处于 %s 模式（非 2.4G RX），忽略无线帧" % lbl
            self.last_event = {
                "ts": round(time.time() * 1000),
                "kind": "rf_rx",
                "seq": frame["seq"],
                "tx_label": frame["tx_label"],
                "sync_hex": frame["sync_hex"],
                "payload_hex": frame["payload_hex"],
                "effect": "none",
                "reason": reason,
            }
            return {
                "effect": "none",
                "reason": reason,
                "detail": {"radio_mode": self.radio_mode, "wireless_mode": self.wireless_mode},
            }
        self.rx_count += 1
        effect = "none"
        reason = "已接收 %s" % dec.get("summary", frame["payload_hex"])
        detail: dict[str, Any] = {"cmd_name": dec.get("cmd_name")}

        if dec["kind"] == "short":
            cmd = dec.get("cmd_int")
            if cmd == protocol.CMD_KEY_BEEP:
                self.beep_count += 1
                effect = "beep"
                reason = "收到密钥开启提示短帧 [D5 00] → 嘀响一声！"
                detail["beep_count"] = self.beep_count
            elif cmd in (
                protocol.CMD_TEST_FIRE,
                protocol.CMD_SHUTTER_FIRE,
                protocol.CMD_HSS_FIRE,
                protocol.CMD_PREFLASH,
                protocol.CMD_MULTI_FIRE,
            ):
                if self.mode == "OFF":
                    effect = "none"
                    reason = "本机组处于 OFF 模式，已屏蔽本次 %s" % dec["cmd_name"]
                else:
                    self.flash_count += 1
                    effect = "flash"
                    suffix = ""
                    if cmd == protocol.CMD_HSS_FIRE:
                        suffix = " [HSS 高速同步]"
                    elif cmd == protocol.CMD_MULTI_FIRE and dec.get("arg0"):
                        suffix = " [频闪 %d次 @ %dHz]" % (int(dec.get("arg0") or 5), int(dec.get("arg1") or 10))
                    reason = "收到 %s%s → 触发闪光！(第 %d 次)" % (dec["cmd_name"], suffix, self.flash_count)
                    detail["flash_count"] = self.flash_count
                    detail["power"] = protocol.format_power(self.power_tenths)
                    if self.led_flash_mode:
                        detail["led_pulse"] = self._trigger_led_pulse()
            elif cmd == protocol.CMD_BEEP_ON:
                self.beeper = True
                self.beep_count += 1
                effect = "beep"
                reason = "远程开启蜂鸣器"
            elif cmd == protocol.CMD_BEEP_OFF:
                self.beeper = False
                effect = "none"
                reason = "远程关闭蜂鸣器"
            elif cmd == protocol.CMD_MODEL_ON:
                self.modeling_lamp = True
                self._sync_led_live_dim()
                effect = "model_lamp"
                reason = "远程开启造型灯"
            elif cmd == protocol.CMD_MODEL_OFF:
                self.modeling_lamp = False
                self._sync_led_live_dim()
                effect = "model_lamp"
                reason = "远程关闭造型灯"
        elif dec["kind"] == "prop":
            grp = dec.get("group", "ALL")
            if grp != "ALL" and grp != self.group:
                effect = "none"
                reason = "属性帧目标组 %s ≠ 本机灯组 %s，忽略" % (grp, self.group)
            else:
                pkey = dec.get("prop_key_int")
                pval = int(dec.get("prop_val") or 0)
                if pkey == protocol.PROP_POWER:
                    local = None
                    if pval == exposure.OFF or self.mode == "M":
                        local = shooting.manual_code(self, pval)
                    if local == exposure.OFF:
                        self.mode = "OFF"
                        effect, reason = "power_sync", "组关闭"
                    elif local is not None:
                        self.power_tenths = protocol.decode_power_byte(local)
                        effect = "power_sync"
                        detail["requested"] = protocol.format_power(protocol.decode_power_byte(pval))
                        detail["power"] = protocol.format_power(self.power_tenths)
                        reason = "手动功率 → " + detail["power"]
                elif pkey == protocol.PROP_LED_DIM and pval <= 100:
                    if btag in ("led_flash_pulse", "led_flash_pulse_compat"):
                        restore = max(1, min(100, pval))
                        self.led_flash_mode = True
                        self.modeling_lamp = True
                        self.led_saved_dim = restore
                        self.led_last_restore_dim = restore
                        self.led_dim = 0
                        self._sync_led_live_dim()
                        now_ms = round(time.time() * 1000)
                        if (now_ms - self.led_pulse_ts) > 80:
                            detail["led_pulse"] = self._trigger_led_pulse()
                        effect = "model_lamp"
                        reason = "常亮灯闪光恢复脉冲 → %d%% → 0%%" % restore
                        detail["led_flash_mode"] = True
                        detail["led_saved_dim"] = self.led_saved_dim
                    else:
                        dim_v = max(0, min(100, pval))
                        self.led_dim = dim_v
                        if dim_v > 0:
                            self.led_saved_dim = dim_v
                        self._sync_led_live_dim()
                        effect = "model_lamp"
                        reason = "常亮灯亮度同步 → %d%%" % self.led_dim
                        detail["led_dim"] = self.led_dim
                        detail["led_live_dim"] = self.led_live_dim
                elif pkey == protocol.PROP_LED_SWITCH:
                    self.modeling_lamp = bool(pval)
                    self._sync_led_live_dim()
                    effect = "model_lamp"
                    reason = "常亮灯开关 → %s" % ("ON" if self.modeling_lamp else "OFF")
                    detail["modeling_lamp"] = self.modeling_lamp
                elif pkey == protocol.PROP_LED_MODE:
                    if pval == 2:
                        if self.led_dim > 0:
                            self.led_saved_dim = self.led_dim
                        self.led_flash_mode = True
                        self.modeling_lamp = True
                        self.led_dim = 0
                        self._sync_led_live_dim()
                        reason = "常亮调光模式 → 闪光同步(待机 0%)"
                    else:
                        self.led_flash_mode = False
                        if self.led_dim == 0 and self.led_saved_dim > 0:
                            self.led_dim = self.led_saved_dim
                        self._sync_led_live_dim()
                        reason = "常亮调光模式 → %s" % ("比例 PROP" if pval else "手动 DIM")
                    effect = "model_lamp"
                    detail["led_flash_mode"] = self.led_flash_mode
                elif pkey == protocol.PROP_LED_CCT and 18 <= pval <= 100:
                    floor, ceiling = (2800, 6000) if self.device_id in catalog.PRO_II else (2800, 6500)
                    self.led_cct = max(floor, min(ceiling, pval * 100))
                    effect = "model_lamp"
                    reason = "常亮灯色温同步 → %dK" % self.led_cct
                    detail["led_cct"] = self.led_cct
                elif pkey == protocol.PROP_FLASH_CCT and 18 <= pval <= 100:
                    self.flash_cct = pval * 100
                    effect = "model_lamp"
                    reason = "闪光色温同步 → %dK" % self.flash_cct
                    detail["flash_cct"] = self.flash_cct
                elif pkey == protocol.PROP_TTL_COMP:
                    ev = max(-3.0, min(3.0, round((pval - 30) / 10.0, 1)))
                    self.ttl_comp = ev
                    effect = "power_sync"
                    sign = "+" if ev > 0 else ""
                    reason = "TTL 曝光补偿同步 → %s%.1f EV" % (sign, ev)
                    detail["ttl_comp"] = ev
                elif pkey == protocol.PROP_MODE:
                    self.mode = {0: "TTL", 1: "M", 2: "MULTI"}.get(pval, self.mode)
                    effect = "power_sync"
                    reason = "模式同步 → %s" % self.mode
                else:
                    effect = "none"

        self.last_event = {
            "ts": round(time.time() * 1000),
            "kind": "rf_rx",
            "seq": frame["seq"],
            "tx_label": frame["tx_label"],
            "sync_hex": frame["sync_hex"],
            "payload_hex": frame["payload_hex"],
            "effect": effect,
            "reason": reason,
        }
        return {"effect": effect, "reason": reason, "detail": detail}

    def on_rf_receive(self, frame: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            return self._apply_rx_frame_state(frame)

    def get_screen(self, fmt: str = "json", **kwargs) -> tuple[Any, str]:
        """返回 (data, content_type)。json 返回 dict；png 返回 bytes。"""
        with self._lock:
            info = {
                "type": self.profile.get("screen_type", "lcd_status"),
                "panel_style": self.panel_style,
                "device_id": self.device_id,
                "model": self.model,
                "exec_mode": self.exec_mode,
                "status_panel": {
                    "mode": self.mode,
                    "radio_mode": self.radio_mode,
                    "wireless_mode": self.wireless_mode,
                    "wireless_mode_label": WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode),
                    "wireless_mode_choices": list(self.wireless_mode_choices()),
                    "hide_optical": self.hide_optical,
                    "is_speedlite": self.is_speedlite,
                    "ttl_comp": self.ttl_comp,
                    "power": protocol.format_power(self.power_tenths),
                    "power_tenths": self.power_tenths,
                    "min_power": protocol.format_power(self.min_power_tenths),
                    "min_power_tenths": self.min_power_tenths,
                    "max_power": protocol.format_power(self.max_power_tenths),
                    "max_power_tenths": self.max_power_tenths,
                    "sync_mode": self.sync_mode,
                    "zoom_mm": self.zoom_mm,
                    "multi_times": self.multi_times,
                    "multi_hz": self.multi_hz,
                    "tcm_last": self.tcm_last,
                    "groups_state": self._export_groups_state(),
                    "supported_groups": list(TRIGGER_GROUPS),
                    "channel": self.channel,
                    "freq_mhz": protocol.channel_to_freq_mhz(self.channel),
                    "rf_id": self.rf_id,
                    "supports_wireless_id": True,
                    "group": self.group,
                    "group_color": get_group_color(self.group),
                    "key_enabled": self.key_enabled,
                    "anti_replay": self.anti_replay,
                    "anti_replay_active": self.is_anti_replay_active(),
                    "tx_id": self.tx_id,
                    "atk_alarm": self.atk_alarm,
                    "atk_count": self.atk_count,
                    "ar_ctr": self.ar_ctr,
                    "ar_epoch": self.ar_epoch,
                    "ar_resync_count": self._ar_rx.resync_count,
                    "freq_offset_khz": self.freq_offset_khz(),
                    "ar_pktlen": antireplay.SECURE_PKTLEN if self.is_anti_replay_active() else 4,
                    "ar_white_data": bool(self.is_anti_replay_active()),
                    "ar_airtime_us": antireplay.AIRTIME_250K_12B_4PRE_US if self.is_anti_replay_active() else 384.0,
                    "firmware_mode": self.firmware_mode,
                    "firmware_version": self.firmware_version,
                    "patched_fw_version": self.effective_fw_version(),
                    "sync_hex": "0x%04X" % self.sync_word,
                    "beeper": self.beeper,
                    "modeling_lamp": self.modeling_lamp,
                    "led_dim": self.led_dim,
                    "led_cct": self.led_cct,
                    "led_flash_mode": self.led_flash_mode,
                    "led_saved_dim": self.led_saved_dim,
                    "led_live_dim": self._compute_led_live_dim(),
                    "led_pulse_count": self.led_pulse_count,
                    "led_pulse_ts": self.led_pulse_ts,
                    "led_pulse_ms": self.led_pulse_ms,
                    "led_last_restore_dim": self.led_last_restore_dim,
                    "has_bluetooth": bool(self.profile.get("has_bluetooth")),
                    "is_touch": bool(self.profile.get("is_touch")),
                    "supports_1024": True if (self.firmware_mode == "patched" or self.kind == "trigger") else bool(self.profile.get("supports_1024")),
                    "supports_led_ctrl": bool(self.profile.get("supports_led_ctrl")),
                    "flash_count": self.flash_count,
                    "beep_count": self.beep_count,
                },
            }
        if fmt == "png":
            w, h = 160, 80
            bg = (16, 22, 32) if not self.key_enabled else (18, 34, 28)
            rgb = bytearray(bytes(bg) * (w * h))
            return encode_rgb_png(w, h, bytes(rgb)), "image/png"
        return info, "application/json"

    def mcu_command(self, cmd: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        c = str(cmd or "regs").strip().lower()
        with self._lock:
            if c == "call_sync":
                sync = self.refresh_sync()
                return {
                    "ok": True,
                    "cmd": c,
                    "exec_mode": self.exec_mode,
                    "sync_hex": "0x%04X" % sync,
                    "trace": list(self.last_uc_trace),
                }
            if c == "reset":
                self.refresh_sync()
                return {"ok": True, "cmd": c, "exec_mode": self.exec_mode, "mcu": self.mcu_summary()}
            return {
                "ok": True,
                "cmd": c,
                "exec_mode": self.exec_mode,
                "mcu": self.mcu_summary(),
                "note": "当前节点运行在 %s 模式" % self.exec_mode,
            }

    def mcu_summary(self) -> dict[str, Any]:
        return {
            "arch": self.profile.get("arch", "ARM"),
            "pc": None,
            "insn_count": 0,
            "ram_watch": {
                "rf_id": self.rf_id,
                "key_enabled": int(self.key_enabled),
                "anti_replay": int(self.anti_replay),
                "tx_id": self.tx_id,
                "ar_ctr": self.ar_ctr,
                "ar_epoch": self.ar_epoch,
                "atk_alarm": int(self.atk_alarm),
                "atk_count": self.atk_count,
            },
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            s1, s0 = protocol.sync_to_bytes(self.sync_word)
            sync_kind, sync_label = protocol.classify_sync(self.sync_word, self.key, rf_id=self.rf_id)
            ar_active = self.is_anti_replay_active()
            return {
                "node_id": self.node_id,
                "device_id": self.device_id,
                "name": self.name,
                "model": self.model,
                "kind": self.kind,
                "firmware_version": self.firmware_version,
                "patched_fw_version": self.effective_fw_version(),
                "label": self.label,
                "tier": self.tier,
                "exec_mode": self.exec_mode,
                "fallback_reason": self.fallback_reason,
                "firmware_mode": self.firmware_mode,
                "key_hex": "0x%04X" % self.key,
                "key_enabled": self.key_enabled,
                "anti_replay": self.anti_replay,
                "anti_replay_active": ar_active,
                "tx_id": self.tx_id,
                "atk_alarm": self.atk_alarm,
                "atk_count": self.atk_count,
                "ar_ctr": self.ar_ctr,
                "ar_epoch": self.ar_epoch,
                "ar_resync_count": self._ar_rx.resync_count,
                "ar_flash_writes": self._ar_tx.flash_writes if self.kind == "trigger" else self._ar_rx.flash_writes,
                "ar_last_ctrs": list(self._ar_rx.last_ctr),
                "freq_offset_khz": self.freq_offset_khz(),
                "ar_pktlen": antireplay.SECURE_PKTLEN if ar_active else 4,
                "ar_white_data": bool(ar_active),
                "ar_airtime_us": antireplay.AIRTIME_250K_12B_4PRE_US if ar_active else 384.0,
                "switch_label": self.profile.get("switch_label", ""),
                "dual_send": False if ar_active else bool(self.profile.get("dual_send")),
                "channel": self.channel,
                "freq_mhz": protocol.channel_to_freq_mhz(self.channel),
                "rf_id": self.rf_id,
                "supports_wireless_id": True,
                "group": self.group,
                "group_color": get_group_color(self.group),
                "supported_groups": list(TRIGGER_GROUPS),
                "power": protocol.format_power(self.power_tenths),
                "power_tenths": self.power_tenths,
                "min_power": protocol.format_power(self.min_power_tenths),
                "min_power_tenths": self.min_power_tenths,
                "max_power": protocol.format_power(self.max_power_tenths),
                "max_power_tenths": self.max_power_tenths,
                "mode": self.mode,
                "radio_mode": self.radio_mode,
                "wireless_mode": self.wireless_mode,
                "wireless_mode_label": WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode),
                "wireless_mode_choices": list(self.wireless_mode_choices()),
                "hide_optical": self.hide_optical,
                "is_speedlite": self.is_speedlite,
                "ttl_comp": self.ttl_comp,
                "sync_mode": self.sync_mode,
                "zoom_mm": self.zoom_mm,
                "multi_times": self.multi_times,
                "multi_hz": self.multi_hz,
                "tcm_last": self.tcm_last,
                "groups_state": self._export_groups_state(),
                "beeper": self.beeper,
                "modeling_lamp": self.modeling_lamp,
                "led_dim": self.led_dim,
                "led_cct": self.led_cct,
                "flash_cct": self.flash_cct,
                "ttl_protocol": self.ttl_protocol,
                "active_ttl_protocol": shooting.protocol(self),
                "ttl_receive": self.ttl_receive,
                "mount": self.mount,
                "x5_sha256": self.x5_sha256,
                "three_group_limit": self.three_group_limit,
                "shifted_groups": self.shifted_groups,
                "shoot_mode": self.shoot_mode,
                "single_contact": self.single_contact,
                "ttl_limits": shooting.limits(self),
                "selected_groups": list(self.selected_groups),
                "archived_groups": list(self.archived_groups),
                "saved_groups": shooting.groups(self.selected_groups + self.archived_groups),
                "pending_shot": self.meter.pending,
                "led_flash_mode": self.led_flash_mode,
                "led_saved_dim": self.led_saved_dim,
                "led_live_dim": self._compute_led_live_dim(),
                "led_pulse_count": self.led_pulse_count,
                "led_pulse_ts": self.led_pulse_ts,
                "led_pulse_ms": self.led_pulse_ms,
                "led_last_restore_dim": self.led_last_restore_dim,
                "has_bluetooth": bool(self.profile.get("has_bluetooth")),
                "is_touch": bool(self.profile.get("is_touch")),
                "supports_1024": True if (self.firmware_mode == "patched" or self.kind == "trigger") else bool(self.profile.get("supports_1024")),
                "supports_led_ctrl": bool(self.profile.get("supports_led_ctrl")),
                "muted": self.muted,
                "sync_word": self.sync_word,
                "sync_hex": "0x%04X" % self.sync_word,
                "sync1_hex": "0x%02X" % s1,
                "sync0_hex": "0x%02X" % s0,
                "sync_kind": sync_kind,
                "sync_label": sync_label,
                "sync_source": self.sync_source,
                "flash_count": self.flash_count,
                "beep_count": self.beep_count,
                "tx_count": self.tx_count,
                "rx_count": self.rx_count,
                "last_event": self.last_event,
                "last_uc_trace": list(self.last_uc_trace[-16:]),
                "screen_type": self.profile.get("screen_type", "lcd_status"),
                "panel_style": self.panel_style,
                "usage": self.usage,
                "available_options": self.available_options,
                "mcu": self.mcu_summary(),
                "supported_actions": self.supported_actions(),
                "options": dict(self.options),
            }

    def close(self) -> None:
        pass


class ProtocolModelNode(BaseSimNode):
    """Tier-3 精确协议数学模型（缺原版固件 / 无 Unicorn / 无 Unicorn 钩子时自动启用）。"""

    tier = 3
    exec_mode = "protocol_model"
    sync_source = "protocol_model"

    def __init__(self, *args, **kwargs):
        if not kwargs.get("fallback_reason"):
            kwargs["fallback_reason"] = "使用精确协议数学模型（缺原版固件或无 Unicorn 钩子）"
        super().__init__(*args, **kwargs)
        self.refresh_sync()
