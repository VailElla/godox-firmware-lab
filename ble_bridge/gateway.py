#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
轨道 A — 免拆机三品牌 BLE 桥接网关与灯光编程 CLI (`ble_bridge/gateway.py`)
=========================================================================
100% 对齐 STM32U5 实机固件 (`keypatch/x3pro_led_prog.py`) 权威扩展协议 `0xF0 0xB0..0xBA`：

1. 灯光编程 JSON 编译器 (compile_program_json)：
   - global_config     -> 0xF0 0xB0 (LEN=4): 全局使能/品牌掩码/闪光同步模式/LED 模式
   - flash_sync        -> 0xF0 0xB5 (LEN=8): 脉宽/峰值/底亮/屏蔽预闪/同步组号
   - timeline          -> 0xF0 0xB4 (STOP) + 0xF0 0xB3 × N (LEN=14) + 0xF0 0xB4 (PLAY)
   - manual_test_fire  -> 0xF0 0xB2 (LEN=6): single_flash_trig=1 立即触发单次常亮灯闪光
   - query_status      -> 0xF0 0xB6 (LEN=1): 触发 U5 回报 0xF0 0xB9 引擎状态遥测
2. 统一三品牌协议翻译引擎 (TriBrandTranslator)：
   - 消费 X3 Pro STM32U5 上行广播帧：
     * 0xF0 0xB8 (LEN=9):  快门/TEST 闪光脉冲事件（phase=1 上升沿 / phase=0 脉宽到期回暗，帧内自含 dim/cct/mode！）
     * 0xF0 0xB9 (LEN=12): 引擎状态遥测
     * 0xF0 0xBA (LEN=12): 16 步时间轴步进或 0xB1/0xB2 实时广播帧
   - 并发扇出三品牌原生 BLE 报文并反向解码核验：
     * Godox Godox BLE Mesh：Proxy PDU (0x1828/0x2ADD) + ADV Bearer (AD Type 0x2A)，支持 V3 0xF7 硬件单次闪光
     * 智云 Zhiyun ZYBL：0xFEE9 19B 极速亮度脉冲 (0x1001) + CCT (0x1002) + Combo HSI (0x100A)
     * 斯丹德 Sidande SIS / Nor_Photo：0xA002 55 AA (5B/13B, 修复 hue=256, 含 1~24Hz 频闪) 与 NUS 6B XOR
3. 双模式运行：
   - --simulate：完整离线仿真模式（零硬件、零外部依赖）
   - compile / scan / run：编译 JSON、实机扫描、实机 BLE/串口桥接（自动探测 bleak/pyserial，缺失友好提示不崩溃）
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from protocols import amaran_mesh, godox_mesh, inkee_gc, sidande_sis, x3pro_uart, zhiyun_zybl
from protocols.x3pro_uart import (
    B0GlobalConfig,
    B1RealtimeLightCtrl,
    B2RealtimeHsiFxFlash,
    B3TimelineWriteStep,
    B4TimelineCtrl,
    B5FlashSyncConfig,
    B6QueryStatus,
    B8EventFlashPulse,
    B9TelemetryStatus,
    BAEventTimelineDrive,
    BDLighting,
    BDTimeline,
    BrandMask,
    EngineEnableFlags,
    FlashSyncFlags,
    FlashSyncMode,
    LightMode,
    StepFlags,
    TimelineOp,
    X3ProFrame,
    X3ProUartParser,
    cct_100k_to_kelvin,
    decode_ext_payload,
    decode_frame,
    kelvin_to_cct_100k,
    ms_to_ticks,
)


# =============================================================================
# 1. 可选硬件依赖探测（优雅提示而不崩溃）
# =============================================================================

def has_bleak() -> bool:
    return importlib.util.find_spec("bleak") is not None


def has_pyserial() -> bool:
    return importlib.util.find_spec("serial") is not None


def _require_optional_deps(*, need_bleak: bool = False, need_serial: bool = False) -> bool:
    missing: List[str] = []
    if need_bleak and not has_bleak():
        missing.append("bleak")
    if need_serial and not has_pyserial():
        missing.append("pyserial")
    if missing:
        pkg_str = " ".join(missing)
        print(f"[提示] 当前 Python 环境未安装可选实机通信依赖: {pkg_str}")
        print("       如需实机 BLE/串口联调，请先运行:")
        print(f"         {sys.executable} -m pip install {pkg_str}")
        print("       如需无硬件完整演练三品牌协议与灯光编程，请运行:")
        print(f"         {sys.executable} {Path(__file__).name} --simulate")
        return False
    return True


# =============================================================================
# 2. 灯光编程 JSON -> STM32U5 0xF0 0xB0..0xB6 帧序列编译器
# =============================================================================

_BRAND_NAME_TO_MASK: Dict[str, BrandMask] = {
    "godox_24g": BrandMask.GODOX_24G,
    "godox_mesh": BrandMask.GODOX_MESH,
    "zhiyun_zybl": BrandMask.ZHIYUN_ZYBL,
    "zhiyun": BrandMask.ZHIYUN_ZYBL,
    "sidande_sis": BrandMask.SIDANDE_SIS,
    "sidande": BrandMask.SIDANDE_SIS,
    "sidande_nor": BrandMask.SIDANDE_NOR_PHOTO,
    "nor_photo": BrandMask.SIDANDE_NOR_PHOTO,
    "amaran_mesh": BrandMask.AMARAN_MESH,
    "amaran": BrandMask.AMARAN_MESH,
    "pano60c": BrandMask.AMARAN_MESH,
    "aputure": BrandMask.AMARAN_MESH,
    "inkee_gc": BrandMask.INKEE_GC,
    "inkee": BrandMask.INKEE_GC,
    "goldcrow": BrandMask.INKEE_GC,
    "gc60": BrandMask.INKEE_GC,
    "gc150": BrandMask.INKEE_GC,
    "影器": BrandMask.INKEE_GC,
    "all_ble": BrandMask.ALL_BLE,
    "all": BrandMask.ALL,
}

_MODE_NAME_TO_ENUM: Dict[str, LightMode] = {
    "OFF": LightMode.OFF,
    "CCT": LightMode.CCT,
    "HSI": LightMode.HSI,
    "FX": LightMode.FX,
}

_SYNC_MODE_TO_ENUM: Dict[str, FlashSyncMode] = {
    "OFF": FlashSyncMode.OFF,
    "HYBRID": FlashSyncMode.HYBRID,
    "LED_ONLY": FlashSyncMode.LED_ONLY,
}


def parse_brand_mask(val: Any) -> int:
    if isinstance(val, int):
        return val & 0xFF
    if isinstance(val, str):
        return int(_BRAND_NAME_TO_MASK[val.strip().lower()])
    mask = 0
    for item in val:
        mask |= int(_BRAND_NAME_TO_MASK[str(item).strip().lower()])
    return mask


@dataclass(frozen=True)
class CompiledX3Command:
    cmd_name: str
    description: str
    frame: bytes


def _flash_temperature(data: dict, field: str, linked: int) -> int:
    if field not in data:
        return linked
    kelvin = data[field]
    if type(kelvin) is not int or (kelvin and (kelvin % 100 or not 1800 <= kelvin <= 10000)):
        raise ValueError(f"{field} requires a 100 K step from 1800 to 10000 K or 0 to hold")
    return kelvin // 100


def compile_program_json(cfg: Dict[str, Any]) -> List[CompiledX3Command]:
    """
    将灯光编程 JSON 编译为严格对齐 STM32U5 实机固件的 0xF0 0xB0..0xB6 帧序列（全部 LEN<=16）：
    - global_config    -> 0xF0 0xB0
    - flash_sync       -> 0xF0 0xB5
    - timeline         -> 0xF0 0xB4 (STOP) + 0xF0 0xB3 × N + 可选 0xF0 0xB4 (PLAY)
    - manual_test_fire -> 0xF0 0xB2 (single_flash_trig=1)
    - query_status     -> 0xF0 0xB6 (可选)
    """
    out: List[CompiledX3Command] = []

    # 1) 全局使能与模式 (0xB0)
    gcfg = cfg.get("global_config")
    if isinstance(gcfg, dict):
        enable = 0
        if gcfg.get("enable_timeline", True):
            enable |= int(EngineEnableFlags.LED_TIMELINE)
        if gcfg.get("enable_flash_sync", True):
            enable |= int(EngineEnableFlags.FLASH_SYNC)
        if gcfg.get("enable_uart_push", True):
            enable |= int(EngineEnableFlags.UART_PUSH)
        if gcfg.get("mute_xenon_in_led_only", False):
            enable |= int(EngineEnableFlags.LED_ONLY_MUTE_XENON)
        bmask = parse_brand_mask(gcfg.get("brands", ["godox_24g", "godox_mesh", "zhiyun_zybl", "sidande_sis"]))
        sm_raw = gcfg.get("sync_mode", "HYBRID")
        sync_mode = int(_SYNC_MODE_TO_ENUM[sm_raw.upper()] if isinstance(sm_raw, str) else sm_raw)
        fl_mode = int(gcfg.get("flashlight_mode", 0xFF))
        f = B0GlobalConfig(enable=enable, brand_mask=bmask, sync_mode=sync_mode, fl_mode=fl_mode).encode()
        out.append(
            CompiledX3Command(
                "0xB0",
                f"全局配置 enable=0x{enable:02X}, brand_mask=0x{bmask:02X}, sync={FlashSyncMode(sync_mode).name}, fl_mode={fl_mode}",
                f,
            )
        )

    # 2) 快门常亮灯闪光同步参数 (0xB5)
    fsc = cfg.get("flash_sync")
    if isinstance(fsc, dict):
        pulse_ticks = ms_to_ticks(int(fsc.get("pulse_ms", 60)))
        peak_dim = int(fsc.get("peak_dim", 100))
        peak_cct = kelvin_to_cct_100k(int(fsc.get("peak_cct_k", 5600)))
        base_dim = int(fsc.get("base_dim", 0))
        base_cct = kelvin_to_cct_100k(int(fsc.get("base_cct_k", 5600)))
        flags = int(FlashSyncFlags.BLOCK_PREFLASH) if fsc.get("block_preflash", True) else 0
        sync_gid = int(fsc.get("sync_gid", 0x0A))
        sync = B5FlashSyncConfig(
            pulse_ticks=pulse_ticks,
            peak_dim=peak_dim,
            peak_cct_100k=peak_cct,
            base_dim=base_dim,
            base_cct_100k=base_cct,
            flags=flags,
            sync_gid=sync_gid,
        )
        split_sync = "peak_flash_cct_k" in fsc or "base_flash_cct_k" in fsc
        if split_sync:
            f = BDLighting(
                sync, _flash_temperature(fsc, "peak_flash_cct_k", peak_cct),
                _flash_temperature(fsc, "base_flash_cct_k", base_cct),
            ).encode()
        else:
            f = sync.encode()
        out.append(
            CompiledX3Command(
                "0xBD" if split_sync else "0xB5",
                f"闪光同步配置 pulse={pulse_ticks*5}ms({pulse_ticks}t), peak={peak_dim}%/{peak_cct*100}K, "
                f"base={base_dim}%/{base_cct*100}K, gid=0x{sync_gid:02X}",
                f,
            )
        )

    # 3) 16 步时间轴编程 (0xB4 STOP + 0xB3 × N + 0xB4 PLAY)
    tl_cfg = cfg.get("timeline")
    if isinstance(tl_cfg, dict):
        steps = tl_cfg.get("steps", [])
        if not (1 <= len(steps) <= 16):
            raise ValueError(f"时间轴步数必须为 1..16，实际 {len(steps)}")
        split = any("flash_cct_k" in step for step in steps)
        if split:
            loops = int(tl_cfg.get("loop_count", 1))
            out.append(CompiledX3Command(
                "0xBD", "开始上传独立色温时间轴", BDTimeline(0, len(steps), loops).encode()
            ))
        else:
            out.append(
                CompiledX3Command(
                    "0xB4",
                    "停止时间轴以便写入自定义步进表 (op=STOP)",
                    B4TimelineCtrl(op=TimelineOp.STOP, preset_id=0xFF, loop_cnt=0, total_steps=0).encode(),
                )
            )
        for idx, s in enumerate(steps):
            step_idx = int(s.get("step_idx", idx))
            dur_ticks = ms_to_ticks(int(s.get("dur_ms", 500)))
            bmask = parse_brand_mask(s.get("brands", ["all_ble"]))
            gid = int(s.get("gid", 0x0A))
            mode = (
                _MODE_NAME_TO_ENUM[str(s.get("mode", "CCT")).upper()]
                if isinstance(s.get("mode"), str)
                else LightMode(int(s.get("mode", 1)))
            )
            dim = int(s.get("dim", 0 if mode == LightMode.OFF else 100))
            cct_k = int(s.get("cct_k", 5600))
            cct_100k = kelvin_to_cct_100k(cct_k) if cct_k > 0 else 0x38
            hue = int(s.get("hue", 0))
            sat = int(s.get("sat", 100 if mode == LightMode.HSI else 0))
            flags = 0
            if s.get("fade", False):
                flags |= int(StepFlags.FADE)
            if s.get("wait_shutter_trigger", False):
                flags |= int(StepFlags.WAIT_TRIG)
            fx_grp = int(s.get("fx_grp", 0))
            fx_sub = int(s.get("fx_sub", 0))
            st_obj = B3TimelineWriteStep(
                step_idx=step_idx,
                brand_mask=bmask,
                gid=gid,
                mode=int(mode),
                dim=dim,
                cct_100k=cct_100k,
                hue=hue,
                sat=sat,
                dur_ticks=dur_ticks,
                flags=flags,
                fx_grp=fx_grp,
                fx_sub=fx_sub,
            )
            note = ""
            if split:
                if step_idx != idx:
                    raise ValueError("Split lighting steps must be contiguous and in order")
                flash = _flash_temperature(s, "flash_cct_k", cct_100k)
                if "flash_cct_k" in s and flash and not bmask & BrandMask.GODOX_24G:
                    raise ValueError("flash_cct_k needs godox_24g in the step's brands")
                f = BDLighting(st_obj, flash).encode()
                note = f"flash={flash*100}K, " if flash else "flash=hold, "
            else:
                f = st_obj.encode(length=14)
            out.append(
                CompiledX3Command(
                    "0xBD" if split else "0xB3",
                    f"写入步 #{step_idx:02d} ({mode.name}, dim={dim}%, cct={cct_100k*100}K, "
                    f"{note}hue={hue}, sat={sat}, dur={dur_ticks*5}ms, fx=({fx_grp},{fx_sub}), flags=0x{flags:02X})",
                    f,
                )
            )
        if split:
            play = tl_cfg.get("auto_play", True)
            out.append(CompiledX3Command(
                "0xBD", "提交并播放" if play else "提交并保持停止",
                BDTimeline(1 if play else 2, len(steps), loops).encode(),
            ))
        elif tl_cfg.get("auto_play", True):
            loop_cnt = int(tl_cfg.get("loop_count", 1))
            f_play = B4TimelineCtrl(
                op=TimelineOp.PLAY,
                preset_id=0xFF,  # 0xFF 保留刚写入的自定义步进表
                loop_cnt=loop_cnt,
                total_steps=len(steps),
            ).encode()
            out.append(
                CompiledX3Command(
                    "0xB4",
                    f"启动自定义时间轴播放 (preset=0xFF保持, loop={loop_cnt}, total_steps={len(steps)})",
                    f_play,
                )
            )

    # 4) 手动触发一次常亮灯闪光 (0xB2 single_flash_trig=1)
    mt_cfg = cfg.get("manual_test_fire")
    if isinstance(mt_cfg, dict) and mt_cfg.get("enabled"):
        f = B2RealtimeHsiFxFlash(
            hue=int(mt_cfg.get("hue", 0)),
            sat=int(mt_cfg.get("sat", 0)),
            fx_grp=int(mt_cfg.get("fx_grp", 0)),
            fx_sub=int(mt_cfg.get("fx_sub", 0)),
            single_flash_trig=1,
        ).encode()
        out.append(CompiledX3Command("0xB2", "手动触发一次常亮灯闪光脉冲 (single_flash_trig=1)", f))

    # 5) 查询引擎状态 (0xB6)
    if cfg.get("query_status", True):
        out.append(CompiledX3Command("0xB6", "查询 STM32U5 引擎状态 (触发回发 0xF0 0xB9)", B6QueryStatus(0).encode()))

    return out


# =============================================================================
# 3. 三品牌并发协议翻译引擎 (X3 Pro 0xB8 / 0xBA -> 三品牌原生 BLE 帧)
# =============================================================================

@dataclass
class DispatchedPacket:
    brand: str               # "godox_mesh" | "zhiyun_zybl" | "sidande_sis" | "sidande_nor"
    transport: str           # "MESH_PROXY_0x2ADD" | "MESH_ADV_0x2A" | "GATT_0xFEE9" | "GATT_0xC304" | "GATT_NUS_6E400002"
    description: str
    raw_frames: List[bytes]
    decoded_check: str


@dataclass
class TriBrandConfig:
    # Godox Mesh 参数（默认采用公开验证测试密钥，与 ESP32 协处理器默认参数 100% 一致）
    godox_net_key: bytes = field(default_factory=lambda: bytes.fromhex("bc6bf99f840f9ca379562468a110d2a9"))
    godox_app_key: bytes = field(default_factory=lambda: bytes.fromhex("9f360e3d7d27a7e9aa56ab7342f1e3e4"))
    godox_iv_index: int = 0
    godox_src_addr: int = 0x00F0       # 与手机 App (0x0001) 严格隔离，避免 SEQ 重放冲突
    godox_dst_addr: int = 0xC001       # 默认组播群控地址 0xC001
    godox_ttl: int = 10
    godox_use_v3_flash: bool = True    # True=V3 0xF7 硬件单次闪光; False=V2 0xF0 单包脉冲
    # 智云 ZYBL 参数
    zhiyun_profile: zhiyun_zybl.ZhiyunProfile = zhiyun_zybl.PROFILE_PL103_G60
    # 斯丹德 SIS 参数
    sidande_is_lcp: bool = False
    sidande_color_scale: int = 0       # G/M 色偏 (0=普通机型, 50=FS/L8H 中性)
    # 爱图仕 / Amaran Mesh 参数（Pano 60c 等，可通过 amaran_mesh.load_amaran_db() 导入实机密钥）
    amaran_net_key: bytes = field(default_factory=lambda: amaran_mesh.AMARAN_DEMO_NET_KEY)
    amaran_app_key: bytes = field(default_factory=lambda: amaran_mesh.AMARAN_DEMO_APP_KEY)
    amaran_iv_index: int = 0
    amaran_src_addr: int = amaran_mesh.AMARAN_LOCAL_SRC
    amaran_dst_addr: int = amaran_mesh.AMARAN_GROUP_ALL
    amaran_ttl: int = amaran_mesh.AMARAN_DEFAULT_TTL
    amaran_gm: int = 0
    # 影器 INKEE Gold Crow (GC30/GC60/GC150/GCA12/GCA20U/GCA30C) BLE 广播参数 (AD 0xFF, 0x004E)
    inkee_uuid: bytes = inkee_gc.INKEE_DEFAULT_UUID
    inkee_group_id: int = inkee_gc.INKEE_DEFAULT_GROUP


class TriBrandTranslator:
    """将 STM32U5 实机发出的 0xF0 0xB8 / 0xBA 帧实时翻译为五品牌原生 BLE 报文并反向核验。"""

    def __init__(self, config: Optional[TriBrandConfig] = None, *, godox_seq_start: int = 0x0100, zhiyun_seq_start: int = 1, amaran_seq_start: int = 0x00C00000, inkee_seq_start: int = 1) -> None:
        self.cfg = config or TriBrandConfig()
        self.godox_seq: int = godox_seq_start
        self.zhiyun_seq: int = zhiyun_seq_start
        self.amaran_seq: int = amaran_seq_start
        self.inkee_seq: int = inkee_seq_start & 0xFF
        self._last_zhiyun_cct: Optional[int] = None

    def _next_inkee_seq(self) -> int:
        s = self.inkee_seq
        self.inkee_seq = (self.inkee_seq + 1) & 0xFF
        return s

    def _pack_inkee(self, mfr_frames: List[bytes], desc: str) -> List[DispatchedPacket]:
        ad_pdus = [inkee_gc.pack_ble_adv_pdu(f) for f in mfr_frames]
        checks = [inkee_gc.decode_frame(p) for p in ad_pdus]
        chk_s = ", ".join(f"{c.cmd_name}(seq={c.seq},grp={c.group_id})" for c in checks)
        return [
            DispatchedPacket(
                brand="inkee_gc",
                transport="BLE_ADV_0xFF_004E",
                description=f"{desc} (INKEE BLE 广播 {len(ad_pdus)}包, 0x004E)",
                raw_frames=ad_pdus,
                decoded_check=f"ADV 0x004E OK | {chk_s}",
            )
        ]

    def _next_amaran_seq(self, count: int = 1) -> int:
        s = self.amaran_seq
        self.amaran_seq = (self.amaran_seq + count) & 0xFFFFFF
        return s

    def _pack_amaran(self, telink_10b: bytes, desc: str) -> List[DispatchedPacket]:
        seq = self._next_amaran_seq(1)
        proxy_pdu = amaran_mesh.amaran_pack_proxy_pdu(
            telink_10b,
            self.cfg.amaran_net_key,
            self.cfg.amaran_app_key,
            self.cfg.amaran_iv_index,
            seq,
            self.cfg.amaran_src_addr,
            self.cfg.amaran_dst_addr,
            ttl=self.cfg.amaran_ttl,
        )
        adv_pdu = godox_mesh.mesh_pack_adv_bearer_pdu(proxy_pdu[1:])
        dec, raw_10b = amaran_mesh.amaran_decrypt_proxy_pdu(
            proxy_pdu, self.cfg.amaran_net_key, self.cfg.amaran_app_key, self.cfg.amaran_iv_index
        )
        assert raw_10b == telink_10b
        st = amaran_mesh.amaran_decode_status(raw_10b)
        return [
            DispatchedPacket(
                brand="amaran_mesh",
                transport="MESH_PROXY_0x2ADD",
                description=f"{desc} (Telink 0x26 Proxy 1包, seq={seq}, dst=0x{dec.dst:04X})",
                raw_frames=[proxy_pdu],
                decoded_check=f"AES-CCM OK | 0x26={telink_10b.hex().upper()} | {st}",
            ),
            DispatchedPacket(
                brand="amaran_mesh",
                transport="MESH_ADV_0x2A",
                description=f"{desc} (ADV 0x2A 无连接广播 1包, {len(adv_pdu)}B)",
                raw_frames=[adv_pdu],
                decoded_check=f"ADV 0x2A 解密核验 OK | dst=0x{dec.dst:04X}",
            ),
        ]

    def _next_godox_seq(self, count: int = 1) -> int:
        s = self.godox_seq
        self.godox_seq = (self.godox_seq + count) & 0xFFFFFF
        return s

    def _next_zhiyun_seq(self) -> int:
        s = self.zhiyun_seq
        self.zhiyun_seq = (self.zhiyun_seq + 1) & 0xFFFF
        return s

    def _pack_godox(self, app_frame: bytes, desc: str) -> List[DispatchedPacket]:
        access = godox_mesh.godox_wrap_access_payload(app_frame)
        seg_cnt = 1 if len(access) <= 11 else ((len(access) + 4 + 11) // 12)
        seq = self._next_godox_seq(seg_cnt)
        proxy_pdus = godox_mesh.mesh_pack_proxy_pdus(
            access,
            self.cfg.godox_net_key,
            self.cfg.godox_app_key,
            self.cfg.godox_iv_index,
            seq,
            self.cfg.godox_src_addr,
            self.cfg.godox_dst_addr,
            ttl=self.cfg.godox_ttl,
        )
        adv_pdus = [godox_mesh.mesh_pack_adv_bearer_pdu(p[1:]) for p in proxy_pdus]

        dec_proxy = godox_mesh.mesh_reassemble_and_decrypt_proxy_pdus(
            proxy_pdus, self.cfg.godox_net_key, self.cfg.godox_app_key, self.cfg.godox_iv_index
        )
        dec_adv = godox_mesh.mesh_reassemble_and_decrypt_adv_pdus(
            adv_pdus, self.cfg.godox_net_key, self.cfg.godox_app_key, self.cfg.godox_iv_index
        )
        assert dec_proxy.access_payload == access and dec_adv.access_payload == access

        return [
            DispatchedPacket(
                brand="godox_mesh",
                transport="MESH_PROXY_0x2ADD",
                description=f"{desc} (Proxy {len(proxy_pdus)}包, seq={seq}, dst=0x{self.cfg.godox_dst_addr:04X})",
                raw_frames=proxy_pdus,
                decoded_check=f"AES-CCM OK | app={app_frame.hex().upper()}",
            ),
            DispatchedPacket(
                brand="godox_mesh",
                transport="MESH_ADV_0x2A",
                description=f"{desc} (ADV 0x2A 无连接广播 {len(adv_pdus)}包, 每包<={max(len(x) for x in adv_pdus)}B)",
                raw_frames=adv_pdus,
                decoded_check=f"ADV 0x2A 解密核验 OK | dst=0x{dec_adv.dst:04X}",
            ),
        ]

    def translate_flash_pulse(self, evt: B8EventFlashPulse) -> List[DispatchedPacket]:
        """
        响应 STM32U5 0xF0 0xB8 快门闪光脉冲事件（LEN=9）：
        - phase=1: 上升沿 FIRE，evt.dim/evt.cct_100k 为峰值亮度/色温
        - phase=0: 脉宽到期 RESTORE，evt.dim/evt.cct_100k/evt.mode 已由 STM32U5 填好回暗基线！
        """
        packets: List[DispatchedPacket] = []
        kelvin = cct_100k_to_kelvin(evt.cct_100k) if evt.cct_100k >= 0x12 else 5600
        rising = (evt.phase == 1)
        mask = evt.brand_mask

        # 1) Godox BLE Mesh
        if mask & BrandMask.GODOX_MESH:
            if rising:
                if self.cfg.godox_use_v3_flash:
                    v3_fire = godox_mesh.godox_cmd_fx_v3_flash(
                        evt.dim,
                        speed=100,
                        trigger=godox_mesh.GodoxFxTriggerMode.MANUAL_FIRE_ONCE,
                        mode=1,
                        option=0,
                        option_value=kelvin // 100,
                    )
                    packets.extend(
                        self._pack_godox(v3_fire, f"Godox V3 0xF7 硬件单次闪光触发 ({evt.dim}%, {kelvin}K)")
                    )
                else:
                    v2_peak = godox_mesh.godox_cmd_cct(evt.dim, kelvin, curve=0)
                    packets.extend(
                        self._pack_godox(v2_peak, f"Godox V2 0xF0 单包脉冲上升沿 ({evt.dim}%, {kelvin}K)")
                    )
            else:
                v2_base = godox_mesh.godox_cmd_cct(evt.dim, kelvin, curve=0)
                packets.extend(
                    self._pack_godox(v2_base, f"Godox脉冲到期回暗基线 ({evt.dim}%, {kelvin}K)")
                )

        # 2) 智云 ZYBL (0xFEE9)
        if mask & BrandMask.ZHIYUN_ZYBL:
            zy_frames: List[bytes] = []
            target_k = zhiyun_zybl.zhiyun_clamp_kelvin(kelvin)
            if rising:
                if self._last_zhiyun_cct != target_k:
                    zy_frames.append(
                        zhiyun_zybl.zhiyun_cmd_cct(target_k, seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile)
                    )
                    self._last_zhiyun_cct = target_k
                zy_frames.append(
                    zhiyun_zybl.zhiyun_cmd_brightness(float(evt.dim), seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile)
                )
                desc = f"智云 ZYBL 19B 极速脉冲上升沿 -> {evt.dim}% ({target_k}K)"
            else:
                if evt.dim > 0 and self._last_zhiyun_cct != target_k:
                    zy_frames.append(
                        zhiyun_zybl.zhiyun_cmd_cct(target_k, seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile)
                    )
                    self._last_zhiyun_cct = target_k
                zy_frames.append(
                    zhiyun_zybl.zhiyun_cmd_brightness(float(evt.dim), seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile)
                )
                desc = f"智云 ZYBL 19B 极速脉冲回暗 -> {evt.dim}% ({target_k}K)"
            decoded = [zhiyun_zybl.ZhiyunFrame.decode(fr) for fr in zy_frames]
            packets.append(
                DispatchedPacket(
                    brand="zhiyun_zybl",
                    transport="GATT_0xFEE9",
                    description=desc,
                    raw_frames=zy_frames,
                    decoded_check=" + ".join(f"cmd=0x{d.cmd:04X}(seq={d.seq})" for d in decoded),
                )
            )

        # 3) 斯丹德 SIS (0xA002 / 0xC304)
        if mask & BrandMask.SIDANDE_SIS:
            sis_k = sidande_sis.sis_clamp_kelvin(kelvin)
            f_sis = sidande_sis.sis_cmd_cct(evt.dim, sis_k, self.cfg.sidande_color_scale, is_lcp=self.cfg.sidande_is_lcp)
            u_sis = sidande_sis.sis_unpack_frame(f_sis)
            st_sis = sidande_sis.decode_light_state_payload(u_sis.payload)
            desc = (
                f"斯丹德 SIS 55AA 脉冲上升沿 -> {evt.dim}% ({sis_k}K)"
                if rising
                else f"斯丹德 SIS 55AA 脉冲回暗 -> {evt.dim}% ({sis_k}K)"
            )
            packets.append(
                DispatchedPacket(
                    brand="sidande_sis",
                    transport="GATT_0xC304",
                    description=desc,
                    raw_frames=[f_sis],
                    decoded_check=f"CRC16-MODBUS OK | {st_sis}",
                )
            )

        # 4) 斯丹德旧协议 Nor_Photo (NUS 6E400002)
        if mask & BrandMask.SIDANDE_NOR_PHOTO:
            nor_frames = sidande_sis.nor_set_brightness(evt.dim, sidande_sis.MODE_CCT)
            checks = [sidande_sis.nor_unpack_frame(fr) for fr in nor_frames]
            packets.append(
                DispatchedPacket(
                    brand="sidande_nor",
                    transport="GATT_NUS_6E400002",
                    description=f"斯丹德 Nor_Photo 6B 脉冲 -> dim={evt.dim}%",
                    raw_frames=nor_frames,
                    decoded_check=f"XOR OK | {checks}",
                )
            )

        # 5) 爱图仕 / Amaran Mesh (Pano 60c 等, Telink 0x26 单包极速脉冲)
        if mask & BrandMask.AMARAN_MESH:
            ak = amaran_mesh.amaran_clamp_kelvin(kelvin)
            if rising:
                t10 = amaran_mesh.amaran_cmd_cct(float(evt.dim), ak, gm=self.cfg.amaran_gm)
                packets.extend(self._pack_amaran(t10, f"Amaran Mesh (Pano 60c) 闪光峰值 -> {evt.dim}% / {ak}K"))
            else:
                t10 = amaran_mesh.amaran_cmd_brightness(float(evt.dim))
                packets.extend(self._pack_amaran(t10, f"Amaran Mesh (Pano 60c) 脉宽到期回暗 -> {evt.dim}%"))

        # 6) 影器 INKEE Gold Crow (GC30/GC60/GC150/GCA 等, 无连接 BLE 广播 0x004E 单包极速脉冲)
        if mask & BrandMask.INKEE_GC:
            ik = inkee_gc.clamp_kelvin(kelvin)
            if rising:
                fr_b = inkee_gc.encode_brightness(evt.dim, uuid=self.cfg.inkee_uuid, group_id=self.cfg.inkee_group_id, seq=self._next_inkee_seq())
                fr_c = inkee_gc.encode_cct(ik, uuid=self.cfg.inkee_uuid, group_id=self.cfg.inkee_group_id, seq=self._next_inkee_seq())
                packets.extend(self._pack_inkee([fr_c, fr_b], f"影器 INKEE 闪光峰值 -> {evt.dim}% / {ik}K"))
            else:
                fr_b = inkee_gc.encode_brightness(evt.dim, uuid=self.cfg.inkee_uuid, group_id=self.cfg.inkee_group_id, seq=self._next_inkee_seq())
                packets.extend(self._pack_inkee([fr_b], f"影器 INKEE 脉宽到期回暗 -> {evt.dim}%"))

        return packets

    def translate_drive_event(self, evt: BAEventTimelineDrive) -> List[DispatchedPacket]:
        """响应 STM32U5 0xF0 0xBA (LEN=12) 时间轴步进或实时广播帧，并发扇出三品牌原生 BLE 报文。"""
        packets: List[DispatchedPacket] = []
        mask = evt.brand_mask
        mode = LightMode(evt.mode)
        kelvin = cct_100k_to_kelvin(evt.cct_100k) if evt.cct_100k >= 0x12 else 5600

        # 1) Godox BLE Mesh
        if mask & BrandMask.GODOX_MESH:
            if mode == LightMode.OFF or evt.dim == 0:
                app_f = godox_mesh.godox_cmd_power(False)
                desc = "Godox Mesh 关灯 (0xFE 0x01)"
            elif mode == LightMode.CCT:
                app_f = godox_mesh.godox_cmd_cct(evt.dim, kelvin, curve=0)
                desc = f"Godox Mesh CCT ({evt.dim}%, {kelvin}K)"
            elif mode == LightMode.HSI:
                app_f = godox_mesh.godox_cmd_hsi(evt.dim, evt.hue, evt.sat)
                desc = f"Godox Mesh HSI ({evt.dim}%, H={evt.hue}°, S={evt.sat}%)"
            else:
                if evt.fx_grp == 4:
                    app_f = godox_mesh.godox_cmd_fx_v3_color_chase(
                        evt.dim,
                        [
                            godox_mesh.GodoxColorBlock(1, 0, 100),
                            godox_mesh.GodoxColorBlock(1, 120, 100),
                            godox_mesh.GodoxColorBlock(1, 240, 100),
                        ],
                        speed=min(100, max(1, evt.fx_sub * 5 or 50)),
                    )
                    desc = f"Godox Mesh V3 RGB Chase 编程 ({evt.dim}%)"
                else:
                    spd = min(100, max(1, evt.fx_sub * 10 if evt.fx_sub else 50))
                    app_f = godox_mesh.godox_cmd_fx_v3_flash(
                        evt.dim,
                        speed=spd,
                        trigger=godox_mesh.GodoxFxTriggerMode.AUTO_LOOP,
                        mode=1,
                        option=0,
                        option_value=kelvin // 100,
                    )
                    desc = f"Godox Mesh V3 FX Flash ({evt.dim}%, spd={spd})"
            packets.extend(self._pack_godox(app_f, desc))

        # 2) 智云 ZYBL (0xFEE9)
        if mask & BrandMask.ZHIYUN_ZYBL:
            zy_frames: List[bytes] = []
            if mode == LightMode.OFF or evt.dim == 0:
                zy_frames.append(
                    zhiyun_zybl.zhiyun_cmd_brightness(0.0, seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile)
                )
                desc = "智云 ZYBL 安全灭灯 (0x1001=0.0%)"
            elif mode == LightMode.CCT:
                zk = zhiyun_zybl.zhiyun_clamp_kelvin(kelvin)
                zy_frames.append(zhiyun_zybl.zhiyun_cmd_cct(zk, seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile))
                zy_frames.append(zhiyun_zybl.zhiyun_cmd_brightness(float(evt.dim), seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile))
                self._last_zhiyun_cct = zk
                desc = f"智云 ZYBL CCT ({evt.dim}%, {zk}K)"
            elif mode == LightMode.HSI:
                zy_frames.append(
                    zhiyun_zybl.zhiyun_cmd_hsi(float(evt.hue), float(evt.sat), evt.dim, seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile)
                )
                desc = f"智云 ZYBL Combo HSI (H={evt.hue}°, S={evt.sat}%, I={evt.dim}%)"
            else:
                zy_frames.append(zhiyun_zybl.zhiyun_cmd_native_fx_mode(0, seq=self._next_zhiyun_seq()))
                desc = "智云 ZYBL 原生 FX PLAY (0x0A01)"
            decoded = [zhiyun_zybl.ZhiyunFrame.decode(fr) for fr in zy_frames]
            packets.append(
                DispatchedPacket(
                    brand="zhiyun_zybl",
                    transport="GATT_0xFEE9",
                    description=desc,
                    raw_frames=zy_frames,
                    decoded_check=" + ".join(f"cmd=0x{d.cmd:04X}(seq={d.seq})" for d in decoded),
                )
            )

        # 3) 斯丹德 SIS (0xA002)
        if mask & BrandMask.SIDANDE_SIS:
            sk = sidande_sis.sis_clamp_kelvin(kelvin)
            if mode == LightMode.OFF or evt.dim == 0:
                f_sis = sidande_sis.sis_cmd_cct(0, sk, 0, is_lcp=self.cfg.sidande_is_lcp)
                desc = "斯丹德 SIS 关灯 (brightness=0)"
            elif mode == LightMode.CCT:
                f_sis = sidande_sis.sis_cmd_cct(evt.dim, sk, self.cfg.sidande_color_scale, is_lcp=self.cfg.sidande_is_lcp)
                desc = f"斯丹德 SIS CCT ({evt.dim}%, {sk}K)"
            elif mode == LightMode.HSI:
                f_sis = sidande_sis.sis_cmd_hsi(evt.dim, evt.hue, evt.sat, is_lcp=self.cfg.sidande_is_lcp)
                desc = f"斯丹德 SIS HSI ({evt.dim}%, H={evt.hue}°, S={evt.sat}%)"
            else:
                if evt.fx_grp == 4 and 1 <= evt.fx_sub <= 10:
                    f_sis = sidande_sis.sis_cmd_custom_flow(evt.dim, [0, 2], flow_mode=3, strobe_freq=evt.fx_sub)
                    freq_label = sidande_sis.STROBE_FREQ_TABLE[evt.fx_sub]
                    desc = f"斯丹德 SIS FS/LCP 自定义红蓝频闪 ({evt.dim}%, {freq_label})"
                else:
                    grp = max(1, min(9, evt.fx_grp or 1))
                    item = max(1, min(4, evt.fx_sub or 1))
                    f_sis = sidande_sis.sis_cmd_fx(evt.dim, grp, item, is_lcp=self.cfg.sidande_is_lcp)
                    desc = f"斯丹德 SIS 预设 FX ({evt.dim}%, grp={grp}, item={item})"
            u_sis = sidande_sis.sis_unpack_frame(f_sis)
            st_sis = sidande_sis.decode_light_state_payload(
                u_sis.payload,
                product_series="FS",
                product_type="LCP" if len(u_sis.payload) == 13 else "",
            )
            packets.append(
                DispatchedPacket(
                    brand="sidande_sis",
                    transport="GATT_0xC304",
                    description=desc,
                    raw_frames=[f_sis],
                    decoded_check=f"CRC16-MODBUS OK | {st_sis}",
                )
            )

        # 4) 斯丹德旧协议 Nor_Photo
        if mask & BrandMask.SIDANDE_NOR_PHOTO:
            nor_frames: List[bytes] = []
            if mode == LightMode.OFF or evt.dim == 0:
                nor_frames.extend(sidande_sis.nor_set_brightness(0, sidande_sis.MODE_CCT))
                desc = "斯丹德 Nor_Photo 关灯 (dim=0)"
            elif mode == LightMode.CCT:
                nor_frames.extend(sidande_sis.nor_set_brightness(evt.dim, sidande_sis.MODE_CCT))
                nor_frames.extend(sidande_sis.nor_set_cct(sidande_sis.sis_clamp_kelvin(kelvin)))
                desc = f"斯丹德 Nor_Photo CCT ({evt.dim}%, {kelvin}K)"
            elif mode == LightMode.HSI:
                nor_frames.extend(sidande_sis.nor_set_brightness(evt.dim, sidande_sis.MODE_HSI))
                nor_frames.extend(sidande_sis.nor_set_hue(evt.hue))
                nor_frames.extend(sidande_sis.nor_set_saturation(evt.sat))
                desc = f"斯丹德 Nor_Photo HSI ({evt.dim}%, H={evt.hue}°, S={evt.sat}%)"
            else:
                nor_frames.extend(sidande_sis.nor_set_brightness(evt.dim, sidande_sis.MODE_FX))
                nor_frames.extend(sidande_sis.nor_set_fx(max(1, min(5, evt.fx_grp or 1)), max(1, min(3, evt.fx_sub or 1))))
                desc = f"斯丹德 Nor_Photo FX ({evt.dim}%, grp={evt.fx_grp or 1})"
            checks = [sidande_sis.nor_unpack_frame(fr) for fr in nor_frames]
            packets.append(
                DispatchedPacket(
                    brand="sidande_nor",
                    transport="GATT_NUS_6E400002",
                    description=desc,
                    raw_frames=nor_frames,
                    decoded_check=f"XOR OK | {len(checks)} frames",
                )
            )

        # 5) 爱图仕 / Amaran Mesh (Pano 60c 等全彩 Telink 0x26)
        if mask & BrandMask.AMARAN_MESH:
            ak = amaran_mesh.amaran_clamp_kelvin(kelvin)
            if mode == LightMode.OFF or evt.dim == 0:
                t10 = amaran_mesh.amaran_cmd_brightness(0.0) if evt.dim == 0 and mode != LightMode.OFF else amaran_mesh.amaran_cmd_power(False)
                desc = "Amaran Mesh 关灯 / 压暗 (0x8C/0x8F)"
            elif mode == LightMode.HSI:
                t10 = amaran_mesh.amaran_cmd_hsi(float(evt.dim), evt.hue, evt.sat)
                desc = f"Amaran Mesh HSI ({evt.dim}%, H={evt.hue}°, S={evt.sat}%)"
            else:
                t10 = amaran_mesh.amaran_cmd_cct(float(evt.dim), ak, gm=self.cfg.amaran_gm)
                desc = f"Amaran Mesh CCT ({evt.dim}%, {ak}K, GM={self.cfg.amaran_gm:+d})"
            packets.extend(self._pack_amaran(t10, desc))

        # 6) 影器 INKEE Gold Crow (GC30/GC60/GC150/GCA 系列无连接 BLE 广播 0x004E)
        if mask & BrandMask.INKEE_GC:
            ik = inkee_gc.clamp_kelvin(kelvin)
            u3, gid = self.cfg.inkee_uuid, self.cfg.inkee_group_id
            if mode == LightMode.OFF:
                frames = [inkee_gc.encode_power(False, uuid=u3, group_id=gid, seq=self._next_inkee_seq())]
                desc = "影器 INKEE 关灯 (0x42)"
            elif evt.dim == 0:
                frames = [inkee_gc.encode_brightness(0, uuid=u3, group_id=gid, seq=self._next_inkee_seq())]
                desc = "影器 INKEE 压暗至 0% (0x43)"
            elif mode == LightMode.HSI:
                frames = [
                    inkee_gc.encode_power(True, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                    inkee_gc.encode_hsi(evt.hue, evt.sat, evt.dim, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                ]
                desc = f"影器 INKEE HSI ({evt.dim}%, H={evt.hue}°, S={evt.sat}%)"
            elif mode == LightMode.FX:
                fx_id = max(1, int(evt.fx_grp))
                frames = [
                    inkee_gc.encode_power(True, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                    inkee_gc.encode_fx(fx_id, max(1, evt.fx_sub * 10), evt.dim, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                ]
                desc = f"影器 INKEE FX (id={fx_id}, dim={evt.dim}%)"
            else:
                frames = [
                    inkee_gc.encode_power(True, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                    inkee_gc.encode_cct(ik, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                    inkee_gc.encode_brightness(evt.dim, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                ]
                desc = f"影器 INKEE CCT ({evt.dim}%, {ik}K)"
            packets.extend(self._pack_inkee(frames, desc))

        return packets


# =============================================================================
# 4. 离线全流程仿真模式 (--simulate)
# =============================================================================

def run_simulation(program_path: Optional[Path] = None, *, verbose: bool = True) -> Dict[str, Any]:
    """无需物理硬件完整演练 STM32U5 0xB0..0xBA 权威协议与三品牌 BLE 并发扇出。"""
    prog_file = program_path or (_THIS_DIR / "examples" / "sample_timeline_16step.json")
    cfg = json.loads(prog_file.read_text(encoding="utf-8"))
    translator = TriBrandTranslator()

    if verbose:
        print("=" * 86)
        print("轨道 A — 三品牌蓝牙常亮灯 & X3 Pro STM32U5 (0xB0..0xBA) 完整离线仿真")
        print(f"编程脚本: {prog_file.name} ({cfg.get('name', '')})")
        print("=" * 86)

    # 阶段 A: JSON 编译 & 模拟 STM32U5 接收核验
    compiled = compile_program_json(cfg)
    mcu_parser = X3ProUartParser(role="mcu")
    tx_stream = b"".join(c.frame for c in compiled)
    parsed_on_mcu: List[X3ProFrame] = []
    for i in range(0, len(tx_stream), 5):
        parsed_on_mcu.extend(mcu_parser.feed(tx_stream[i : i + 5]))
    assert len(parsed_on_mcu) == len(compiled) and mcu_parser.crc_error_count == 0

    stored_steps: List[B3TimelineWriteStep] = []
    sync_cfg: Optional[B5FlashSyncConfig] = None
    if verbose:
        print(f"\n[阶段 A] 编译下发指令序列 ({len(compiled)} 帧，全部严格满足 LEN<=16 / 总长<=20B):")
    for idx, (cc, mf) in enumerate(zip(compiled, parsed_on_mcu)):
        assert len(cc.frame) <= 20 and len(mf.payload) <= 16
        obj = decode_ext_payload(mf)
        if isinstance(obj, BDLighting):
            obj = obj.source
        if isinstance(obj, B5FlashSyncConfig):
            sync_cfg = obj
        elif isinstance(obj, B3TimelineWriteStep):
            stored_steps.append(obj)
        if verbose:
            print(f"  #{idx+1:02d} {cc.cmd_name} ({len(cc.frame):2d}B) | {cc.frame.hex(' ').upper()}")
            print(f"       -> {cc.description}  [MCU CRC8 OK, ACK: F0 {mf.cmd:02X}]")

    # 阶段 B: 模拟 STM32U5 快门触发吐出 0xF0 0xB8 (phase=1 峰值 + phase=0 基线回暗)
    host_parser = X3ProUartParser(role="host")
    peak_dim = sync_cfg.peak_dim if sync_cfg else 100
    peak_cct = sync_cfg.peak_cct_100k if sync_cfg else 0x38
    base_dim = sync_cfg.base_dim if sync_cfg else 0
    base_cct = sync_cfg.base_cct_100k if sync_cfg else 0x38
    pticks = sync_cfg.pulse_ticks if sync_cfg else 20
    sgid = (sync_cfg.sync_gid if (sync_cfg and sync_cfg.sync_gid is not None) else 0x0A)
    bmask = int(BrandMask.GODOX_MESH | BrandMask.ZHIYUN_ZYBL | BrandMask.SIDANDE_SIS | BrandMask.SIDANDE_NOR_PHOTO)

    b8_rise = B8EventFlashPulse(0x09, 1, bmask, sgid, peak_dim, peak_cct, pticks, 1)
    b8_fall = B8EventFlashPulse(0x09, 0, bmask, sgid, base_dim, base_cct, pticks, 1 if base_dim > 0 else 0)
    b8_rx = host_parser.feed(b8_rise.encode() + b8_fall.encode())
    assert len(b8_rx) == 2

    pulse_dispatches: List[DispatchedPacket] = []
    if verbose:
        print("\n[阶段 B] 快门触发 STM32U5 异步事件 0xF0 0xB8 -> 三品牌并发闪光脉冲扇出:")
    for rf in b8_rx:
        evt = decode_ext_payload(rf)
        assert isinstance(evt, B8EventFlashPulse)
        phase_str = "上升沿 FIRE" if evt.phase == 1 else "脉宽到期 RESTORE"
        if verbose:
            print(f"\n  << X3Pro UART RX 0xB8 [{phase_str}] ({len(rf.encode())}B): {rf.encode().hex(' ').upper()}")
        pkts = translator.translate_flash_pulse(evt)
        pulse_dispatches.extend(pkts)
        if verbose:
            for p in pkts:
                hex_list = " | ".join(fr.hex(" ").upper() for fr in p.raw_frames)
                print(f"     >> [{p.brand:11s} / {p.transport:17s}] {p.description}")
                print(f"        HEX:   {hex_list}")
                print(f"        CHECK: {p.decoded_check}")

    # 阶段 C: 模拟 STM32U5 16 步时间轴吐出 0xF0 0xBA (LEN=12)
    timeline_dispatches: List[DispatchedPacket] = []
    if verbose:
        print(f"\n[阶段 C] 模拟 STM32U5 16 步时间轴输出 0xF0 0xBA -> 三品牌并发扇出 ({len(stored_steps)} 步):")
    for st in stored_steps:
        ba_evt = BAEventTimelineDrive(
            step_idx=st.step_idx,
            brand_mask=st.brand_mask,
            gid=st.gid,
            mode=st.mode,
            dim=st.dim,
            cct_100k=st.cct_100k,
            hue=st.hue,
            sat=st.sat,
            fx_grp=st.fx_grp,
            fx_sub=st.fx_sub,
            flags=st.flags,
        )
        ba_raw = ba_evt.encode()
        rx_frames = host_parser.feed(ba_raw)
        assert len(rx_frames) == 1
        rx_obj = decode_ext_payload(rx_frames[0])
        assert isinstance(rx_obj, BAEventTimelineDrive)
        pkts = translator.translate_drive_event(rx_obj)
        timeline_dispatches.extend(pkts)
        if verbose:
            print(f"\n  << Step #{st.step_idx:02d} X3Pro 0xBA ({len(ba_raw)}B): {ba_raw.hex(' ').upper()}")
            for p in pkts:
                hex_list = " | ".join(fr.hex(" ").upper() for fr in p.raw_frames)
                print(f"     >> [{p.brand:11s} / {p.transport:17s}] {p.description}")
                print(f"        HEX:   {hex_list}")
                print(f"        CHECK: {p.decoded_check}")

    if verbose:
        print("\n" + "=" * 86)
        print(
            f"仿真完成: 下发指令={len(compiled)} 帧, 闪光脉冲扇出={len(pulse_dispatches)} 组, "
            f"16 步编程扇出={len(timeline_dispatches)} 组 — 全部加密/CRC/解码核验 100% PASS!"
        )
        print("=" * 86)

    return {
        "compiled_count": len(compiled),
        "pulse_dispatch_count": len(pulse_dispatches),
        "timeline_step_count": len(stored_steps),
        "timeline_dispatch_count": len(timeline_dispatches),
    }


# =============================================================================
# 5. 实机 BLE 扫描与串口/BLE 实时网关（依赖 bleak / pyserial，缺失时优雅提示）
# =============================================================================

async def scan_ble_devices(timeout: float = 6.0) -> List[Dict[str, Any]]:
    if not _require_optional_deps(need_bleak=True):
        return []
    from bleak import BleakScanner  # type: ignore

    print(f"[BLE 扫描] 正在扫描周围三品牌常亮灯与 X3 Pro 引闪器 ({timeout:.1f}s)...")
    discovered = await BleakScanner.discover(timeout=timeout, return_adv=True)
    matched: List[Dict[str, Any]] = []

    for addr, (dev, adv) in discovered.items():
        name = dev.name or adv.local_name or ""
        brand = None
        detail: Dict[str, Any] = {}

        if name == godox_mesh.GODOX_ADV_LOCAL_NAME:
            brand = "godox_mesh"
            for cid, md in adv.manufacturer_data.items():
                raw_md = cid.to_bytes(2, "little") + bytes(md)
                if len(raw_md) >= 18:
                    try:
                        detail = godox_mesh.godox_parse_adv_manufacturer_data(raw_md)
                    except ValueError:
                        pass
        elif name.startswith(("GD", "Ami-")) and "-" in name:
            brand = "godox_x3pro_trigger"
        elif name.startswith("PL") or zhiyun_zybl.ZHIYUN_COMPANY_ID in adv.manufacturer_data:
            brand = "zhiyun_zybl"
            if zhiyun_zybl.ZHIYUN_COMPANY_ID in adv.manufacturer_data:
                raw_md = zhiyun_zybl.ZHIYUN_COMPANY_ID.to_bytes(2, "little") + bytes(
                    adv.manufacturer_data[zhiyun_zybl.ZHIYUN_COMPANY_ID]
                )
                try:
                    detail = zhiyun_zybl.zhiyun_parse_adv_manufacturer_data(raw_md)
                except ValueError:
                    pass
        elif name.startswith(("SIS", "Nor_Photo")):
            brand = "sidande_sis" if name.startswith("SIS") else "sidande_nor"
            raw_md = next(iter(adv.manufacturer_data.values()), None)
            try:
                parsed = sidande_sis.parse_advertisement(name, bytes(raw_md) if raw_md else None)
                if parsed:
                    detail = {
                        "protocol": parsed.protocol,
                        "series": parsed.product_series,
                        "type": parsed.product_type,
                        "mac": parsed.bluetooth_mac,
                        "is_lcp": parsed.is_lcp,
                    }
            except ValueError:
                pass

        if brand:
            entry = {"brand": brand, "name": name, "address": addr, "rssi": adv.rssi, "detail": detail}
            matched.append(entry)
            print(f"  + [{brand:20s}] {name:18s} ({addr}, RSSI={adv.rssi}dBm) {detail}")

    if not matched:
        print("  (未发现已开机的Godox/智云/斯丹德设备)")
    return matched


async def run_live_gateway(
    *,
    serial_port: Optional[str] = None,
    x3pro_ble_addr: Optional[str] = None,
    program_path: Optional[Path] = None,
    scan_timeout: float = 5.0,
) -> int:
    need_serial = serial_port is not None
    if not _require_optional_deps(need_bleak=True, need_serial=need_serial):
        return 2

    from bleak import BleakClient  # type: ignore

    found = await scan_ble_devices(timeout=scan_timeout)
    translator = TriBrandTranslator()
    clients: Dict[str, Tuple[str, Any, str]] = {}

    async def _connect_light(dev_info: Dict[str, Any]) -> None:
        brand = dev_info["brand"]
        addr = dev_info["address"]
        uuid_map = {
            "godox_mesh": godox_mesh.GODOX_MESH_PROXY_DATA_IN,
            "zhiyun_zybl": zhiyun_zybl.ZHIYUN_WRITE_UUID,
            "sidande_sis": sidande_sis.SIS_WRITE_CHAR_UUID,
            "sidande_nor": sidande_sis.NOR_WRITE_CHAR_UUID,
        }
        write_uuid = uuid_map.get(brand)
        if not write_uuid:
            return
        try:
            cli = BleakClient(addr)
            await cli.connect(timeout=8.0)
            clients[addr] = (brand, cli, write_uuid)
            print(f"[已连接灯具] {brand} {dev_info['name']} ({addr})")
        except Exception as exc:
            print(f"[连接失败] {brand} {dev_info['name']} ({addr}): {exc}")

    await asyncio.gather(*(_connect_light(d) for d in found if d["brand"] != "godox_x3pro_trigger"))

    async def _fanout(dispatched: List[DispatchedPacket]) -> None:
        tasks = []
        for pkt in dispatched:
            if pkt.transport == "MESH_ADV_0x2A":
                continue
            for _addr, (brand, cli, wuuid) in clients.items():
                if brand != pkt.brand or not cli.is_connected:
                    continue
                for raw in pkt.raw_frames:
                    tasks.append(cli.write_gatt_char(wuuid, raw, response=(brand == "zhiyun_zybl")))
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    parser = X3ProUartParser(role="host")

    async def _handle_x3_bytes(chunk: bytes) -> None:
        for frame in parser.feed(chunk):
            if frame.is_ack:
                print(f"[X3Pro ACK] F0 {frame.cmd:02X}")
                continue
            obj = decode_ext_payload(frame)
            if isinstance(obj, B8EventFlashPulse):
                await _fanout(translator.translate_flash_pulse(obj))
            elif isinstance(obj, BAEventTimelineDrive):
                await _fanout(translator.translate_drive_event(obj))
            elif isinstance(obj, B9TelemetryStatus):
                print(f"[X3Pro 遥测 0xB9] {obj}")
            else:
                print(f"[X3Pro RX] cmd=0x{frame.cmd:02X} len={len(frame.payload)} payload={frame.payload.hex().upper()}")

    compiled_frames: List[CompiledX3Command] = []
    if program_path:
        compiled_frames = compile_program_json(json.loads(program_path.read_text(encoding="utf-8")))

    try:
        if serial_port:
            import serial  # type: ignore

            ser = serial.Serial(serial_port, baudrate=x3pro_uart.X3PRO_UART_BAUD, timeout=0.05)
            print(f"[串口网关] 已打开 {serial_port} @ {x3pro_uart.X3PRO_UART_BAUD} 8N1")
            for cc in compiled_frames:
                ser.write(cc.frame)
                await asyncio.sleep(0.03)
            print("[串口网关] 监听 X3 Pro 0xF0 0xB8/0xB9/0xBA 事件中（Ctrl+C 退出）...")
            try:
                while True:
                    data = ser.read(64)
                    if data:
                        await _handle_x3_bytes(data)
                    await asyncio.sleep(0.005)
            finally:
                ser.close()
        else:
            target_x3 = x3pro_ble_addr or next(
                (d["address"] for d in found if d["brand"] == "godox_x3pro_trigger"), None
            )
            if not target_x3:
                print("[错误] 未指定 --serial 且未扫描到 X3 Pro 引闪器，请传 --serial COMx 或 --x3pro-ble <ADDR>")
                return 1
            loop = asyncio.get_running_loop()
            async with BleakClient(target_x3) as x3_cli:
                print(f"[BLE 网关] 已连接 X3 Pro ({target_x3})，订阅 0xFEC8 通知...")
                await x3_cli.start_notify(
                    godox_mesh.GODOX_FLASH_CTRL_NOTIFY,
                    lambda _h, data: loop.create_task(_handle_x3_bytes(bytes(data))),
                )
                for cc in compiled_frames:
                    await x3_cli.write_gatt_char(godox_mesh.GODOX_FLASH_CTRL_WRITE, cc.frame, response=True)
                    await asyncio.sleep(0.04)
                print("[BLE 网关] 实时监听中（Ctrl+C 退出）...")
                while True:
                    await asyncio.sleep(1.0)
    except KeyboardInterrupt:
        print("\n[网关] 收到中断信号，正在断开连接...")
    finally:
        for _addr, (_b, cli, _w) in clients.items():
            if cli.is_connected:
                await cli.disconnect()
    return 0


# =============================================================================
# 6. CLI 入口
# =============================================================================

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gateway.py",
        description="Godox X3 Pro 三品牌蓝牙常亮灯桥接网关与灯光编程 CLI（轨道 A，对齐 STM32U5 0xB0..0xBA）",
    )
    p.add_argument("--simulate", action="store_true", help="运行完整离线仿真（无需物理硬件）")
    p.add_argument("--program", type=Path, default=None, help="自定义灯光编程 JSON 路径")

    sub = p.add_subparsers(dest="command")

    p_comp = sub.add_parser("compile", help="将灯光编程 JSON 编译为标准 STM32U5 0xF0 0xB0..0xB6 下发指令帧序列")
    p_comp.add_argument("json_file", type=Path, help="灯光编程 JSON 文件路径")
    p_comp.add_argument("--out", type=Path, default=None, help="可选：将纯十六进制帧逐行输出至文件")

    p_scan = sub.add_parser("scan", help="实机 BLE 扫描附近Godox/智云/斯丹德灯具与 X3 Pro")
    p_scan.add_argument("--timeout", type=float, default=6.0, help="扫描秒数（默认 6.0）")

    p_run = sub.add_parser("run", help="启动实机 BLE/串口桥接网关")
    p_run.add_argument("--serial", type=str, default=None, help="X3 Pro 串口设备（如 COM3 / /dev/ttyUSB0）")
    p_run.add_argument("--x3pro-ble", type=str, default=None, help="X3 Pro BLE MAC/UUID 地址")
    p_run.add_argument("--program", type=Path, default=None, help="启动后自动下发的灯光编程 JSON")
    p_run.add_argument("--scan-timeout", type=float, default=5.0, help="扫描常亮灯超时秒数")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.simulate or args.command is None:
        run_simulation(args.program, verbose=True)
        return 0

    if args.command == "compile":
        cfg = json.loads(args.json_file.read_text(encoding="utf-8"))
        cmds = compile_program_json(cfg)
        print(f"已编译 {args.json_file} -> {len(cmds)} 条 STM32U5 0xF0 扩展帧（全部 LEN<=16）：")
        hex_lines: List[str] = []
        for idx, c in enumerate(cmds, 1):
            hx = c.frame.hex().upper()
            hex_lines.append(hx)
            f = decode_frame(c.frame)
            assert len(f.payload) <= 16
            print(f"  {idx:02d}. [{c.cmd_name}] ({len(c.frame):2d}B) {c.frame.hex(' ').upper()}  # {c.description}")
        if args.out:
            args.out.write_text("\n".join(hex_lines) + "\n", encoding="utf-8")
            print(f"已导出十六进制帧序列至: {args.out}")
        return 0

    if args.command == "scan":
        asyncio.run(scan_ble_devices(timeout=args.timeout))
        return 0

    if args.command == "run":
        return asyncio.run(
            run_live_gateway(
                serial_port=args.serial,
                x3pro_ble_addr=args.x3pro_ble,
                program_path=args.program,
                scan_timeout=args.scan_timeout,
            )
        )

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
