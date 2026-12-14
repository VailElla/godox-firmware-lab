#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
三品牌蓝牙协议 SDK + X3 Pro 扩展串口 + BLE 网关 + ESP32 C99 协处理器 端到端全量测试套件
========================================================================================
运行方式：
    e:\\01-项目库\\神牛\\tools\\python\\python.exe e:\\01-项目库\\神牛\\ble_bridge\\tests\\test_e2e.py -v
"""

from __future__ import annotations

import ctypes
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

BRIDGE_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BRIDGE_ROOT.parent
if str(BRIDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(BRIDGE_ROOT))

from protocols import amaran_mesh, crc_utils, godox_mesh, inkee_gc, sidande_sis, x3pro_uart, zhiyun_zybl
import gateway


# =============================================================================
# 公共辅助：C99 结构体定义与 MSVC / GCC 宿主机 DLL 编译
# =============================================================================

def _find_msvc_vcvars64() -> Optional[Path]:
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"),
        Path(r"C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"),
        Path(r"C:\Program Files\Microsoft Visual Studio\2022\Professional\VC\Auxiliary\Build\vcvars64.bat"),
        Path(r"C:\Program Files\Microsoft Visual Studio\2022\Enterprise\VC\Auxiliary\Build\vcvars64.bat"),
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def _find_esp_cross_gcc(prefix: str) -> Optional[Path]:
    base = Path.home() / ".espressif" / "tools"
    if not base.is_dir():
        return None
    for p in base.rglob(f"{prefix}-gcc.exe"):
        return p
    return None


class _X3PFrameC(ctypes.Structure):
    _fields_ = [
        ("cmd", ctypes.c_uint8),
        ("len", ctypes.c_uint8),
        ("is_ack", ctypes.c_uint8),
        ("crc", ctypes.c_uint8),
        ("payload", ctypes.c_uint8 * 32),
    ]


class _X3PParserC(ctypes.Structure):
    _fields_ = [
        ("role", ctypes.c_uint8),
        ("state", ctypes.c_uint8),
        ("cmd", ctypes.c_uint8),
        ("expected_len", ctypes.c_uint8),
        ("pos", ctypes.c_uint8),
        ("raw_buf", ctypes.c_uint8 * 36),
        ("crc_errors", ctypes.c_uint32),
        ("invalid_bytes", ctypes.c_uint32),
    ]


class _X3PEvtFlashPulseC(ctypes.Structure):
    _fields_ = [
        ("fire_cmd", ctypes.c_uint8),
        ("phase", ctypes.c_uint8),
        ("brand_mask", ctypes.c_uint8),
        ("gid", ctypes.c_uint8),
        ("dim", ctypes.c_uint8),
        ("cct_100k", ctypes.c_uint8),
        ("pulse_ticks", ctypes.c_uint16),
        ("mode", ctypes.c_uint8),
    ]


class _X3PTelemetryC(ctypes.Structure):
    _fields_ = [
        ("ver_code", ctypes.c_uint8),
        ("enable", ctypes.c_uint8),
        ("brand_mask", ctypes.c_uint8),
        ("sync_mode", ctypes.c_uint8),
        ("tl_state", ctypes.c_uint8),
        ("preset_id", ctypes.c_uint8),
        ("cur_step", ctypes.c_uint8),
        ("total_steps", ctypes.c_uint8),
        ("fl_mode", ctypes.c_uint8),
        ("focus_grp", ctypes.c_uint8),
        ("fire_count", ctypes.c_uint8),
        ("tx_seq", ctypes.c_uint8),
    ]


class _X3PEvtTimelineDriveC(ctypes.Structure):
    _fields_ = [
        ("step_idx", ctypes.c_uint8),
        ("brand_mask", ctypes.c_uint8),
        ("gid", ctypes.c_uint8),
        ("mode", ctypes.c_uint8),
        ("dim", ctypes.c_uint8),
        ("cct_100k", ctypes.c_uint8),
        ("hue", ctypes.c_uint16),
        ("sat", ctypes.c_uint8),
        ("fx_grp", ctypes.c_uint8),
        ("fx_sub", ctypes.c_uint8),
        ("flags", ctypes.c_uint8),
    ]


class _X3PCmdB0GlobalC(ctypes.Structure):
    _fields_ = [
        ("enable", ctypes.c_uint8),
        ("brand_mask", ctypes.c_uint8),
        ("sync_mode", ctypes.c_uint8),
        ("fl_mode", ctypes.c_uint8),
    ]


class _X3PCmdB1RealtimeC(ctypes.Structure):
    _fields_ = [
        ("brand_mask", ctypes.c_uint8),
        ("ch_grp", ctypes.c_uint8),
        ("power_on", ctypes.c_uint8),
        ("dim", ctypes.c_uint8),
        ("cct_100k", ctypes.c_uint8),
        ("mode", ctypes.c_uint8),
    ]


class _X3PCmdB2HsiFxC(ctypes.Structure):
    _fields_ = [
        ("hue", ctypes.c_uint16),
        ("sat", ctypes.c_uint8),
        ("fx_grp", ctypes.c_uint8),
        ("fx_sub", ctypes.c_uint8),
        ("single_flash_trig", ctypes.c_uint8),
    ]


class _X3PCmdB3StepC(ctypes.Structure):
    _fields_ = [
        ("step_idx", ctypes.c_uint8),
        ("brand_mask", ctypes.c_uint8),
        ("gid", ctypes.c_uint8),
        ("mode", ctypes.c_uint8),
        ("dim", ctypes.c_uint8),
        ("cct_100k", ctypes.c_uint8),
        ("hue", ctypes.c_uint16),
        ("sat", ctypes.c_uint8),
        ("dur_ticks", ctypes.c_uint16),
        ("flags", ctypes.c_uint8),
        ("fx_grp", ctypes.c_uint8),
        ("fx_sub", ctypes.c_uint8),
    ]


class _X3PCmdB5SyncCfgC(ctypes.Structure):
    _fields_ = [
        ("pulse_ticks", ctypes.c_uint16),
        ("peak_dim", ctypes.c_uint8),
        ("peak_cct_100k", ctypes.c_uint8),
        ("base_dim", ctypes.c_uint8),
        ("base_cct_100k", ctypes.c_uint8),
        ("flags", ctypes.c_uint8),
        ("sync_gid", ctypes.c_uint8),
    ]


class _GodoxMeshCtxC(ctypes.Structure):
    _fields_ = [
        ("net_key", ctypes.c_uint8 * 16),
        ("app_key", ctypes.c_uint8 * 16),
        ("nid", ctypes.c_uint8),
        ("aid", ctypes.c_uint8),
        ("enc_key", ctypes.c_uint8 * 16),
        ("priv_key", ctypes.c_uint8 * 16),
        ("iv_index", ctypes.c_uint32),
        ("src_addr", ctypes.c_uint16),
        ("dst_addr", ctypes.c_uint16),
        ("ttl", ctypes.c_uint8),
    ]


_PduArray4 = (ctypes.c_uint8 * 30) * 4
_LenArray4 = ctypes.c_uint8 * 4


def _compile_and_load_c99_dll(td_path: Path) -> Tuple[ctypes.CDLL, Callable[[], None]]:
    """编译 esp32_coprocessor/main/x3pro_bridge_proto.c + brand_ble_encoders.c 为宿主机 DLL 并绑定全部符号签名。"""
    c_dir = BRIDGE_ROOT / "esp32_coprocessor" / "main"
    proto_c = c_dir / "x3pro_bridge_proto.c"
    enc_c = c_dir / "brand_ble_encoders.c"
    if not (proto_c.is_file() and enc_c.is_file()):
        raise FileNotFoundError(f"缺少 ESP32 C99 源码: {c_dir}")

    vcvars = _find_msvc_vcvars64()
    gcc_host = shutil.which("gcc") or shutil.which("clang")
    if vcvars is None and gcc_host is None:
        raise RuntimeError("NO_HOST_C_COMPILER")

    dll_path = td_path / "x3pro_bridge_test.dll"
    if vcvars is not None:
        # 复制源码到 ASCII 临时目录，避免中文仓库路径下 cmd.exe / MSVC C1083 编码冲突
        for fn in ("x3pro_bridge_proto.h", "x3pro_bridge_proto.c", "brand_ble_encoders.h", "brand_ble_encoders.c"):
            shutil.copy2(c_dir / fn, td_path / fn)
        bat_path = td_path / "build_dll.bat"
        bat_path.write_text(
            "@echo off\r\n"
            f'call "{vcvars}" >nul\r\n'
            f'cd /d "{td_path}"\r\n'
            f'cl /nologo /W4 /DX3P_BUILD_DLL /LD x3pro_bridge_proto.c brand_ble_encoders.c '
            f'/I. /Fe:"{dll_path}"\r\n',
            encoding="utf-8",
        )
        proc = subprocess.run(
            ["cmd.exe", "/c", str(bat_path)],
            capture_output=True, text=True, encoding="mbcs", errors="replace",
        )
        if proc.returncode != 0:
            raise AssertionError(f"MSVC 编译失败:\n{proc.stdout}\n{proc.stderr}")
    else:
        pic_flag = ["-fPIC"] if os.name != "nt" else []
        proc = subprocess.run(
            [str(gcc_host), "-std=c99", "-Wall", "-Wextra", "-Werror", *pic_flag, "-DX3P_BUILD_DLL", "-shared",
             f"-I{c_dir}", str(proto_c), str(enc_c), "-o", str(dll_path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0:
            raise AssertionError(f"GCC/Clang 编译失败:\n{proc.stdout}\n{proc.stderr}")

    lib = ctypes.CDLL(str(dll_path))

    # 校验算法
    lib.x3p_crc8_maxim.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_crc8_maxim.restype = ctypes.c_uint8
    lib.x3p_crc16_xmodem.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_crc16_xmodem.restype = ctypes.c_uint16
    lib.x3p_crc16_modbus.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_crc16_modbus.restype = ctypes.c_uint16
    lib.x3p_xor8.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_xor8.restype = ctypes.c_uint8

    # 0xF0 编解码与状态机
    lib.x3p_uart_encode_frame.argtypes = [ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_uart_encode_frame.restype = ctypes.c_size_t
    lib.x3p_uart_encode_ack.argtypes = [ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_uart_encode_ack.restype = ctypes.c_size_t
    lib.x3p_uart_encode_c1_name.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_uart_encode_c1_name.restype = ctypes.c_size_t
    lib.x3p_uart_parser_init.argtypes = [ctypes.POINTER(_X3PParserC), ctypes.c_int]
    lib.x3p_uart_parser_feed_byte.argtypes = [ctypes.POINTER(_X3PParserC), ctypes.c_uint8, ctypes.POINTER(_X3PFrameC)]
    lib.x3p_uart_parser_feed_byte.restype = ctypes.c_bool

    lib.x3p_decode_b8_flash_pulse.argtypes = [ctypes.c_char_p, ctypes.c_uint8, ctypes.POINTER(_X3PEvtFlashPulseC)]
    lib.x3p_decode_b8_flash_pulse.restype = ctypes.c_bool
    lib.x3p_decode_b9_telemetry.argtypes = [ctypes.c_char_p, ctypes.c_uint8, ctypes.POINTER(_X3PTelemetryC)]
    lib.x3p_decode_b9_telemetry.restype = ctypes.c_bool
    lib.x3p_decode_ba_timeline_drive.argtypes = [ctypes.c_char_p, ctypes.c_uint8, ctypes.POINTER(_X3PEvtTimelineDriveC)]
    lib.x3p_decode_ba_timeline_drive.restype = ctypes.c_bool

    lib.x3p_encode_b0_global.argtypes = [ctypes.POINTER(_X3PCmdB0GlobalC), ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_encode_b0_global.restype = ctypes.c_size_t
    lib.x3p_encode_b1_realtime.argtypes = [ctypes.POINTER(_X3PCmdB1RealtimeC), ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_encode_b1_realtime.restype = ctypes.c_size_t
    lib.x3p_encode_b2_hsi_fx.argtypes = [ctypes.POINTER(_X3PCmdB2HsiFxC), ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_encode_b2_hsi_fx.restype = ctypes.c_size_t
    lib.x3p_encode_b3_step.argtypes = [ctypes.POINTER(_X3PCmdB3StepC), ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_encode_b3_step.restype = ctypes.c_size_t
    lib.x3p_encode_b4_ctrl.argtypes = [ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_encode_b4_ctrl.restype = ctypes.c_size_t
    lib.x3p_encode_b5_sync_cfg.argtypes = [ctypes.POINTER(_X3PCmdB5SyncCfgC), ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_encode_b5_sync_cfg.restype = ctypes.c_size_t
    lib.x3p_encode_b6_query.argtypes = [ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.x3p_encode_b6_query.restype = ctypes.c_size_t

    # 神牛 Mesh
    lib.godox_encode_power.argtypes = [ctypes.c_bool, ctypes.c_char_p, ctypes.c_size_t]
    lib.godox_encode_power.restype = ctypes.c_size_t
    lib.godox_encode_cct.argtypes = [ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint16, ctypes.c_int8, ctypes.c_bool, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.godox_encode_cct.restype = ctypes.c_size_t
    lib.godox_encode_hsi.argtypes = [ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint16, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.godox_encode_hsi.restype = ctypes.c_size_t
    lib.godox_encode_fx_v3_flash.argtypes = [ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint16, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.godox_encode_fx_v3_flash.restype = ctypes.c_size_t
    lib.godox_encode_smoothness.argtypes = [ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.godox_encode_smoothness.restype = ctypes.c_size_t
    lib.godox_mesh_ctx_init.argtypes = [
        ctypes.POINTER(_GodoxMeshCtxC), ctypes.c_char_p, ctypes.c_char_p,
        ctypes.c_uint32, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint8,
    ]
    lib.godox_mesh_pack_proxy_pdus.argtypes = [
        ctypes.POINTER(_GodoxMeshCtxC), ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_uint32, _PduArray4, _LenArray4, ctypes.c_size_t,
    ]
    lib.godox_mesh_pack_proxy_pdus.restype = ctypes.c_size_t
    lib.godox_mesh_proxy_to_adv_bearer.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
    lib.godox_mesh_proxy_to_adv_bearer.restype = ctypes.c_size_t

    # 智云 ZYBL
    lib.zybl_encode_frame.argtypes = [ctypes.c_uint16, ctypes.c_uint16, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
    lib.zybl_encode_frame.restype = ctypes.c_size_t
    lib.zybl_encode_brightness.argtypes = [ctypes.c_float, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.zybl_encode_brightness.restype = ctypes.c_size_t
    lib.zybl_encode_cct.argtypes = [ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.zybl_encode_cct.restype = ctypes.c_size_t
    lib.zybl_encode_hsi.argtypes = [ctypes.c_float, ctypes.c_float, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.zybl_encode_hsi.restype = ctypes.c_size_t

    # 斯丹德 SIS & Nor_Photo
    lib.sis_encode_cct.argtypes = [ctypes.c_uint8, ctypes.c_uint16, ctypes.c_uint8, ctypes.c_bool, ctypes.c_char_p, ctypes.c_size_t]
    lib.sis_encode_cct.restype = ctypes.c_size_t
    lib.sis_encode_hsi.argtypes = [ctypes.c_uint8, ctypes.c_uint16, ctypes.c_uint8, ctypes.c_bool, ctypes.c_char_p, ctypes.c_size_t]
    lib.sis_encode_hsi.restype = ctypes.c_size_t
    lib.sis_encode_fx.argtypes = [ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_bool, ctypes.c_char_p, ctypes.c_size_t]
    lib.sis_encode_fx.restype = ctypes.c_size_t
    lib.sis_encode_custom_rainbow.argtypes = [ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.sis_encode_custom_rainbow.restype = ctypes.c_size_t
    lib.sis_encode_custom_flow.argtypes = [ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.sis_encode_custom_flow.restype = ctypes.c_size_t
    lib.nor_encode_frame.argtypes = [ctypes.c_uint8, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t]
    lib.nor_encode_frame.restype = ctypes.c_size_t

    # 爱图仕 / Amaran Telink Mesh (Pano 60c 等)
    lib.amaran_encode_status_req.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    lib.amaran_encode_status_req.restype = ctypes.c_size_t
    lib.amaran_encode_power.argtypes = [ctypes.c_bool, ctypes.c_char_p, ctypes.c_size_t]
    lib.amaran_encode_power.restype = ctypes.c_size_t
    lib.amaran_encode_brightness.argtypes = [ctypes.c_uint16, ctypes.c_char_p, ctypes.c_size_t]
    lib.amaran_encode_brightness.restype = ctypes.c_size_t
    lib.amaran_encode_cct.argtypes = [ctypes.c_uint16, ctypes.c_uint16, ctypes.c_int8, ctypes.c_char_p, ctypes.c_size_t]
    lib.amaran_encode_cct.restype = ctypes.c_size_t
    lib.amaran_encode_hsi.argtypes = [ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.amaran_encode_hsi.restype = ctypes.c_size_t
    lib.amaran_mesh_pack_proxy_pdu.argtypes = [
        ctypes.POINTER(_GodoxMeshCtxC), ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.amaran_mesh_pack_proxy_pdu.restype = ctypes.c_size_t
    lib.amaran_mesh_pack_proxy_config_pdu.argtypes = [
        ctypes.POINTER(_GodoxMeshCtxC), ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.amaran_mesh_pack_proxy_config_pdu.restype = ctypes.c_size_t

    # 影器 / INKEE Gold Crow 无连接 BLE 广播 (AD 0xFF, 0x004E)
    lib.inkee_encode_pair.argtypes = [ctypes.c_char_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.inkee_encode_pair.restype = ctypes.c_size_t
    lib.inkee_encode_unpair.argtypes = [ctypes.c_char_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.inkee_encode_unpair.restype = ctypes.c_size_t
    lib.inkee_encode_power.argtypes = [ctypes.c_bool, ctypes.c_char_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.inkee_encode_power.restype = ctypes.c_size_t
    lib.inkee_encode_brightness.argtypes = [ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.inkee_encode_brightness.restype = ctypes.c_size_t
    lib.inkee_encode_cct.argtypes = [ctypes.c_uint16, ctypes.c_char_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.inkee_encode_cct.restype = ctypes.c_size_t
    lib.inkee_encode_hsi.argtypes = [ctypes.c_uint16, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.inkee_encode_hsi.restype = ctypes.c_size_t
    lib.inkee_encode_fx.argtypes = [ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.inkee_encode_fx.restype = ctypes.c_size_t
    lib.inkee_encode_turbo.argtypes = [ctypes.c_bool, ctypes.c_char_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
    lib.inkee_encode_turbo.restype = ctypes.c_size_t

    def cleanup() -> None:
        if os.name == "nt":
            ctypes.windll.kernel32.FreeLibrary.argtypes = [ctypes.c_void_p]
            ctypes.windll.kernel32.FreeLibrary(ctypes.c_void_p(lib._handle))

    return lib, cleanup


# =============================================================================
# 1. 校验算法测试（含原厂 STM32U5 Flash CRC8 查找表逐字节复核）
# =============================================================================

class Test01CrcUtils(unittest.TestCase):
    def test_crc8_maxim_table_vs_bitwise_and_vectors(self) -> None:
        samples = [
            b"",
            b"123456789",
            bytes.fromhex("F0E10105"),
            bytes.fromhex("F0E10106"),
            bytes.fromhex("F0E0020000"),
            bytes.fromhex("F0E0020100"),
            bytes.fromhex("FE00FFFFFFFFFF"),
            bytes.fromhex("FE01FFFFFFFFFF"),
            bytes.fromhex("F0643832000000"),
        ]
        for s in samples:
            self.assertEqual(crc_utils.crc8_maxim(s), crc_utils.crc8_maxim_bitwise(s))

        self.assertEqual(crc_utils.crc8_maxim(b"123456789"), 0xA1)
        self.assertEqual(crc_utils.crc8_maxim(bytes.fromhex("F0E10105")), 0xE6)
        self.assertEqual(crc_utils.crc8_maxim(bytes.fromhex("F0E10106")), 0x04)
        self.assertEqual(crc_utils.crc8_maxim(bytes.fromhex("F0E0020000")), 0xA0)
        self.assertEqual(crc_utils.crc8_maxim(bytes.fromhex("F0E0020100")), 0x64)
        self.assertEqual(crc_utils.crc8_maxim(bytes.fromhex("FE00FFFFFFFFFF")), 0x7F)
        self.assertEqual(crc_utils.crc8_maxim(bytes.fromhex("FE01FFFFFFFFFF")), 0x48)

    def test_crc8_matches_original_x3pro_firmware_table_if_present(self) -> None:
        fw_path = PROJECT_ROOT / "devices" / "x3pro" / "firmware" / "X3pro_C_v1.22_app.bin"
        if not fw_path.is_file():
            return
        data = fw_path.read_bytes()
        off = 0x080B2074 - 0x08020000
        fw_table = tuple(data[off : off + 256])
        self.assertEqual(fw_table, crc_utils.CRC8_MAXIM_TABLE)

    def test_crc16_xmodem_modbus_and_xor(self) -> None:
        self.assertEqual(crc_utils.crc16_xmodem(b"123456789"), 0x31C3)
        self.assertEqual(crc_utils.crc16_xmodem_bitwise(b"123456789"), 0x31C3)
        self.assertEqual(crc_utils.crc16_modbus(b"123456789"), 0x4B37)
        self.assertEqual(crc_utils.xor_checksum(bytes.fromhex("0550000000")), 0x55)
        self.assertEqual(crc_utils.xor_checksum(bytes.fromhex("03E0150000")), 0xF6)


# =============================================================================
# 2. X3 Pro USART2 权威协议全量测试 (原厂 + 0xB0..0xBA + 红雷 #4 + 流式解析)
# =============================================================================

class Test02X3ProUartProtocol(unittest.TestCase):
    def test_original_factory_frames(self) -> None:
        self.assertEqual(x3pro_uart.build_reset_ble_binding(), x3pro_uart.RAW_CMD_RESET_BLE)
        self.assertEqual(x3pro_uart.build_query_ble_name(), x3pro_uart.RAW_CMD_QUERY_NAME)
        self.assertEqual(x3pro_uart.encode_ack(x3pro_uart.X3ProCmd.MODULE_CTRL), x3pro_uart.RAW_ACK_RESET_BLE)

        c1 = x3pro_uart.build_device_name_c1("GDBH-E32C")
        f_c1 = x3pro_uart.decode_frame(c1)
        self.assertEqual(f_c1.cmd, x3pro_uart.X3ProCmd.DEVICE_NAME)
        self.assertEqual(f_c1.payload, b"GDBH-E32C")

        a0_ext = x3pro_uart.build_original_a0(beep=1, multi_enabled=1, flashlight_mode=1, multi_led_cct_100k=0x38)
        self.assertEqual(len(a0_ext), 16)
        self.assertEqual(x3pro_uart.decode_frame(a0_ext).payload[10:12], bytes([1, 0x38]))

        a1_ext = x3pro_uart.build_original_a1(raw_group=0x0A, mode=1, power_wire=20, mod_cct_100k=0x12, led_cct_100k=0x64)
        self.assertEqual(len(a1_ext), 14)
        self.assertEqual(x3pro_uart.decode_frame(a1_ext).payload[8:10], bytes([0x12, 0x64]))

    def test_all_authoritative_ext_commands_b0_to_ba_roundtrip_and_len_guard(self) -> None:
        cases = [
            # 0xB0: LEN=2, 3, 4 变长变体
            x3pro_uart.B0GlobalConfig(enable=0x07, brand_mask=0x0F, sync_mode=None, fl_mode=None),
            x3pro_uart.B0GlobalConfig(enable=0x07, brand_mask=0x0F, sync_mode=1, fl_mode=None),
            x3pro_uart.B0GlobalConfig(enable=0x0F, brand_mask=0x1F, sync_mode=2, fl_mode=1),
            # 0xB1: LEN=6
            x3pro_uart.B1RealtimeLightCtrl(brand_mask=0x0F, ch_grp=0x0B, power_on=1, dim=80, cct_100k=0x41, mode=1),
            # 0xB2: LEN=6 (含 hue=256 与单闪触发)
            x3pro_uart.B2RealtimeHsiFxFlash(hue=256, sat=95, fx_grp=2, fx_sub=5, single_flash_trig=0),
            x3pro_uart.B2RealtimeHsiFxFlash(hue=180, sat=100, fx_grp=3, fx_sub=4, single_flash_trig=1),
            # 0xB3: LEN=12, 13, 14 变长变体
            x3pro_uart.B3TimelineWriteStep(step_idx=0, brand_mask=0x0F, gid=0x0A, mode=1, dim=90, cct_100k=0x38, hue=0, sat=0, dur_ticks=40, flags=0, fx_grp=0, fx_sub=0),
            x3pro_uart.B3TimelineWriteStep(step_idx=15, brand_mask=0x1F, gid=0x0B, mode=3, dim=100, cct_100k=0x38, hue=256, sat=100, dur_ticks=600, flags=3, fx_grp=4, fx_sub=6),
            # 0xB4: LEN=1..4
            x3pro_uart.B4TimelineCtrl(op=x3pro_uart.TimelineOp.STOP),
            x3pro_uart.B4TimelineCtrl(op=x3pro_uart.TimelineOp.LOAD_PRESET_PLAY, preset_id=2),
            x3pro_uart.B4TimelineCtrl(op=x3pro_uart.TimelineOp.PLAY, preset_id=0xFF, loop_cnt=0xFF, total_steps=16),
            # 0xB5: LEN=7 & LEN=8
            x3pro_uart.B5FlashSyncConfig(pulse_ticks=6, peak_dim=100, peak_cct_100k=0x38, base_dim=15, base_cct_100k=0x20, flags=1, sync_gid=None),
            x3pro_uart.B5FlashSyncConfig(pulse_ticks=20, peak_dim=100, peak_cct_100k=0x38, base_dim=0, base_cct_100k=0x38, flags=1, sync_gid=0x0A),
            # 0xB6: LEN=0 & LEN=1
            x3pro_uart.B6QueryStatus(query_type=None),
            x3pro_uart.B6QueryStatus(query_type=0),
            # 0xB8: LEN=9
            x3pro_uart.B8EventFlashPulse(fire_cmd=0x09, phase=1, brand_mask=0x0F, gid=0x0A, dim=100, cct_100k=0x38, pulse_ticks=6, mode=1),
            x3pro_uart.B8EventFlashPulse(fire_cmd=0x09, phase=0, brand_mask=0x0F, gid=0x0A, dim=15, cct_100k=0x20, pulse_ticks=6, mode=1),
            # 0xB9: LEN=12
            x3pro_uart.B9TelemetryStatus(ver_code=1, enable=0x07, brand_mask=0x0F, sync_mode=1, tl_state=1, preset_id=0, cur_step=3, total_steps=16, fl_mode=1, focus_grp=0, fire_count=2, tx_seq=9),
            # 0xBA: LEN=12
            x3pro_uart.BAEventTimelineDrive(step_idx=0xFF, brand_mask=0x0F, gid=0x0B, mode=2, dim=85, cct_100k=0x38, hue=256, sat=100, fx_grp=2, fx_sub=5, flags=1),
        ]

        for obj in cases:
            raw = obj.encode()
            self.assertLessEqual(len(raw), x3pro_uart.X3PRO_EXT_MAX_FRAME_LEN)
            self.assertLessEqual(raw[2], x3pro_uart.X3PRO_EXT_MAX_PAYLOAD_LEN)
            frame = x3pro_uart.decode_frame(raw)
            decoded = x3pro_uart.decode_ext_payload(frame)
            self.assertEqual(decoded, obj)

        # 验证 B3 变长编码长度 (12B / 13B / 14B)
        b3_12 = x3pro_uart.B3TimelineWriteStep(0, 0x0F, 0x0A, 1, 50, 0x38, 0, 0, 10, 0).encode(length=12)
        self.assertEqual(b3_12[2], 12)
        self.assertEqual(x3pro_uart.decode_ext_payload(x3pro_uart.decode_frame(b3_12)).fx_grp, 0)
        b3_13 = x3pro_uart.B3TimelineWriteStep(0, 0x0F, 0x0A, 3, 50, 0x38, 0, 0, 10, 0, fx_grp=2, fx_sub=0).encode(length=13)
        self.assertEqual(b3_13[2], 13)
        self.assertEqual(x3pro_uart.decode_ext_payload(x3pro_uart.decode_frame(b3_13)).fx_grp, 2)

        # 红雷 #4 安全边界：禁止构造 LEN > 16 的扩展命令帧
        with self.assertRaises(ValueError):
            x3pro_uart.encode_frame(x3pro_uart.X3ProCmd.TIMELINE_WRITE_STEP, bytes(17))
        with self.assertRaises(ValueError):
            x3pro_uart.kelvin_to_cct_100k(1700)
        with self.assertRaises(ValueError):
            x3pro_uart.kelvin_to_cct_100k(10100)

    def test_stream_parser_sticky_split_bad_crc_and_2b_ack(self) -> None:
        # 1) MCU 侧流式解析器（接收 0xB0, 坏CRC帧, 2B复位ACK F0 E1, 越界LEN帧, 0xB3 18B完整帧）
        f_b0 = x3pro_uart.B0GlobalConfig(0x07, 0x0F, 1, 1).encode()
        f_bad = bytearray(f_b0)
        f_bad[-1] ^= 0xFF
        f_overlen = bytes([0xF0, 0xB3, 18]) + bytes(19)  # 非法 LEN=18 (>16)
        f_b3 = x3pro_uart.B3TimelineWriteStep(0, 0x0F, 0x0A, 1, 50, 0x38, 0, 0, 10, 0, 0, 0).encode()

        stream_to_mcu = b"\x00\xAA\x55" + f_b0 + bytes(f_bad) + x3pro_uart.RAW_ACK_RESET_BLE + f_overlen + f_b3
        p_mcu = x3pro_uart.X3ProUartParser(role="mcu")
        got_mcu: List[x3pro_uart.X3ProFrame] = []
        for i in range(0, len(stream_to_mcu), 3):
            got_mcu.extend(p_mcu.feed(stream_to_mcu[i : i + 3]))

        self.assertEqual(len(got_mcu), 3)
        self.assertEqual(got_mcu[0].cmd, x3pro_uart.X3ProCmd.GLOBAL_ENABLE_MODE)
        self.assertTrue(got_mcu[1].is_ack and got_mcu[1].cmd == x3pro_uart.X3ProCmd.MODULE_CTRL)
        self.assertEqual(got_mcu[2].cmd, x3pro_uart.X3ProCmd.TIMELINE_WRITE_STEP)
        self.assertEqual(p_mcu.crc_error_count, 1)

        # 2) Host/协处理器侧流式解析器（接收 2B ACK + 0xB8 + 0xB9 + 0xE1查名 + 0xBA）
        ack_b0 = x3pro_uart.encode_ack(x3pro_uart.X3ProCmd.GLOBAL_ENABLE_MODE)
        ack_b3 = x3pro_uart.encode_ack(x3pro_uart.X3ProCmd.TIMELINE_WRITE_STEP)
        f_b8 = x3pro_uart.B8EventFlashPulse(0x09, 1, 0x0F, 0x0A, 100, 0x38, 6, 1).encode()
        f_b9 = x3pro_uart.B9TelemetryStatus(1, 7, 0x0F, 1, 0, 0, 0, 4, 1, 0, 1, 2).encode()
        f_ba = x3pro_uart.BAEventTimelineDrive(0, 0x0F, 0x0A, 2, 80, 0x38, 256, 100, 0, 0, 0).encode()
        stream_to_host = ack_b0 + f_b8 + ack_b3 + f_b9 + x3pro_uart.RAW_CMD_QUERY_NAME + f_ba
        p_host = x3pro_uart.X3ProUartParser(role="host")
        got_host: List[x3pro_uart.X3ProFrame] = []
        for b in stream_to_host:
            got_host.extend(p_host.feed(bytes([b])))

        self.assertEqual(len(got_host), 6)
        self.assertTrue(got_host[0].is_ack and got_host[0].cmd == x3pro_uart.X3ProCmd.GLOBAL_ENABLE_MODE)
        self.assertEqual(got_host[1].cmd, x3pro_uart.X3ProCmd.EVENT_FLASH_PULSE)
        self.assertTrue(got_host[2].is_ack and got_host[2].cmd == x3pro_uart.X3ProCmd.TIMELINE_WRITE_STEP)
        self.assertEqual(got_host[3].cmd, x3pro_uart.X3ProCmd.TELEMETRY_STATUS)
        self.assertEqual(got_host[4].cmd, x3pro_uart.X3ProCmd.MODULE_CTRL)
        self.assertEqual(got_host[4].payload, b"\x06")
        self.assertEqual(got_host[5].cmd, x3pro_uart.X3ProCmd.EVENT_TIMELINE_DRIVE)

        # 3) auto 模式尾部 flush_pending_ack
        p_auto = x3pro_uart.X3ProUartParser(role="auto")
        self.assertEqual(p_auto.feed(ack_b0 + f_b8 + ack_b3)[0].is_ack, True)
        flushed = p_auto.flush_pending_ack()
        self.assertIsNotNone(flushed)
        assert flushed is not None
        self.assertTrue(flushed.is_ack and flushed.cmd == x3pro_uart.X3ProCmd.TIMELINE_WRITE_STEP)

    def test_group_prop_mirror_bb_and_bind_sync_bc_and_power_codec(self) -> None:
        # 1) 0xBB (GROUP_PROP_MIRROR) 与 0xBC (GROUP_BIND_SYNC) 编解码 + 流式解析
        bb_cases = [
            x3pro_uart.BBGroupPropMirror(gid=0x0A, prop_key=0xB1, prop_val=1, flags=0),
            x3pro_uart.BBGroupPropMirror(gid=0x0B, prop_key=0xBC, prop_val=0x14, flags=0),
            x3pro_uart.BBGroupPropMirror(gid=0x0C, prop_key=0xD8, prop_val=0x38, flags=0),
            x3pro_uart.BBGroupPropMirror(gid=0x50, prop_key=0x89, prop_val=0, flags=1),
            x3pro_uart.BBGroupPropMirror(gid=0x50, prop_key=0x88, prop_val=0, flags=1),
        ]
        bc_cases = [
            x3pro_uart.BCGroupBindSync(op=x3pro_uart.GroupBindOp.QUERY, gid=0x0A, slot_idx=0, sync_policy=2),
            x3pro_uart.BCGroupBindSync(op=x3pro_uart.GroupBindOp.SET, gid=0x0B, slot_idx=1, sync_policy=1, brand_mask=0x08, mesh_dst=0xC001, flags=0x03),
            x3pro_uart.BCGroupBindSync(op=x3pro_uart.GroupBindOp.UNBIND, gid=0xFF, slot_idx=2, sync_policy=0),
        ]
        stream = b""
        for obj in bb_cases + bc_cases:
            raw = obj.encode()
            self.assertLessEqual(len(raw), x3pro_uart.X3PRO_EXT_MAX_FRAME_LEN)
            fr = x3pro_uart.decode_frame(raw)
            self.assertEqual(x3pro_uart.decode_ext_payload(fr), obj)
            stream += raw

        for role in ("host", "mcu", "auto"):
            parser = x3pro_uart.X3ProUartParser(role=role)
            got = parser.feed(stream)
            self.assertEqual(len(got), len(bb_cases) + len(bc_cases))
            self.assertEqual(parser.crc_error_count, 0)

        # 2) 神牛 0xBC 功率码精准解码验证（对齐 keypatch/ext_8192.py & x3_family.py）
        expected_labels = {
            0x00: ("1/1", 100),
            0x03: ("1/2+0.7", 90),
            0x07: ("1/2+0.3", 78),
            0x0A: ("1/2", 71),
            0x14: ("1/4", 50),
            0x1E: ("1/8", 35),
            0x28: ("1/16", 25),
            0x32: ("1/32", 18),
            0x3C: ("1/64", 12),
            0x46: ("1/128", 9),
            0x50: ("1/256", 6),
            0x64: ("1/1024", 3),
            0x82: ("1/8192", 1),
            0xFE: ("1.1/1", 100),
            0xFF: ("OFF", 0),
        }
        for raw_p, (lbl, dim) in expected_labels.items():
            self.assertEqual(x3pro_uart.format_godox_power(raw_p), lbl)
            self.assertEqual(x3pro_uart.godox_power_to_dim(raw_p), dim)
        self.assertEqual(x3pro_uart.dim_to_godox_power(100), 0x00)
        self.assertEqual(x3pro_uart.dim_to_godox_power(50), 0x14)
        self.assertEqual(x3pro_uart.dim_to_godox_power(0), 0xFF)

        # 3) Python 与 C99 DLL 逐字节对拍 0xBC 功率码与 0xBB/0xBC 帧编码
        with tempfile.TemporaryDirectory() as td:
            try:
                lib, cleanup = _compile_and_load_c99_dll(Path(td))
            except RuntimeError as exc:
                if "NO_HOST_C_COMPILER" in str(exc):
                    return
                raise
            try:
                lib.x3p_godox_power_to_dim.argtypes = [ctypes.c_uint8]
                lib.x3p_godox_power_to_dim.restype = ctypes.c_uint8
                lib.x3p_dim_to_godox_power.argtypes = [ctypes.c_uint8]
                lib.x3p_dim_to_godox_power.restype = ctypes.c_uint8
                lib.x3p_format_godox_power.argtypes = [ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
                lib.x3p_format_godox_power.restype = ctypes.c_size_t

                buf = ctypes.create_string_buffer(24)
                for p in list(range(0, 0x83)) + [0xFE, 0xFF]:
                    self.assertEqual(lib.x3p_godox_power_to_dim(p), x3pro_uart.godox_power_to_dim(p))
                    n = lib.x3p_format_godox_power(p, buf, 24)
                    self.assertEqual(buf.value[:n].decode("ascii"), x3pro_uart.format_godox_power(p))
                for d in range(0, 101):
                    self.assertEqual(lib.x3p_dim_to_godox_power(d), x3pro_uart.dim_to_godox_power(d))
            finally:
                cleanup()


# =============================================================================
# 3. 神牛 BLE Mesh 黄金向量全量复核（含 7/7 真实抓包加密 PDU + 0x0E/0F/10）
# =============================================================================

class Test03GodoxMeshGoldenVectors(unittest.TestCase):
    def test_v2_v3_commands_and_fx_programming(self) -> None:
        self.assertEqual(godox_mesh.godox_cmd_power(True).hex(), "fe00ffffffffff7f")
        self.assertEqual(godox_mesh.godox_cmd_power(False).hex(), "fe01ffffffffff48")
        self.assertEqual(godox_mesh.godox_cmd_cct(0, 2700).hex(), "f0001b3200000007")
        self.assertEqual(godox_mesh.godox_cmd_cct(50, 5600).hex(), "f032383200000032")
        self.assertEqual(godox_mesh.godox_cmd_cct(75, 5600, gm=-20, supports_gm=True).hex(), "f04b381e00ec0066")
        self.assertEqual(godox_mesh.godox_cmd_cct(100, 5600).hex(), "f0643832000000ae")
        self.assertEqual(godox_mesh.godox_cmd_hsi(100, 240, 100).hex(), "f164f000640000fb")
        self.assertEqual(godox_mesh.godox_cmd_rgbw(100, 255, 0, 0).hex(), "f264ff00000000e8")
        self.assertEqual(godox_mesh.godox_cmd_rgb_wide(100, 1000, 0, 0).hex(), "f91264000003e80000000000000000000080")
        self.assertEqual(godox_mesh.godox_cmd_xy(100, 0.3127, 0.3290).hex(), "fa0964000c370cda8a")
        self.assertEqual(godox_mesh.godox_cmd_fx_v2(80, 4, 0).hex(), "f3500400ffffff54")
        self.assertEqual(godox_mesh.godox_cmd_gel(80, brand=1, number=7, version=0).hex(), "f4500107141400d6")
        self.assertEqual(godox_mesh.godox_cmd_gel(80, brand=1, number=7, version=1).hex(), "f80b500001000007000071")
        self.assertEqual(godox_mesh.godox_cmd_fan(2).hex(), "f502ffffffffffa7")
        self.assertEqual(godox_mesh.godox_cmd_status_query(0xA6).hex(), "fd01ffffffffa648")
        self.assertEqual(godox_mesh.godox_cmd_version_query(mcu=False).hex(), "fd02ffffffffff56")
        self.assertEqual(godox_mesh.godox_cmd_smoothness(2).hex(), "fc08030401010273")

        fx_armed = godox_mesh.godox_cmd_fx_v3_flash(100, speed=100, trigger=godox_mesh.GodoxFxTriggerMode.MANUAL_ARMED, mode=1, option=0, option_value=56)
        fx_fire = godox_mesh.godox_cmd_fx_v3_flash(100, speed=100, trigger=godox_mesh.GodoxFxTriggerMode.MANUAL_FIRE_ONCE, mode=1, option=0, option_value=56)
        self.assertEqual(fx_armed.hex(), "f70d6400006401010038ff325f")
        self.assertEqual(fx_fire.hex(), "f70d6400006402010038ff3206")

        flow_empty = godox_mesh.godox_cmd_fx_v3_color_flow(80, [], speed=50, direction=0, color_length=4)
        self.assertEqual(godox_mesh.godox_parse_v3(flow_empty)[1].hex(), "50000f320004ffffffffffff00")
        chase_empty = godox_mesh.godox_cmd_fx_v3_color_chase(80, [], speed=50, direction=0, color_length=4, mode=0)
        self.assertEqual(godox_mesh.godox_parse_v3(chase_empty)[1].hex(), "50001032000400ffffffffff00")
        fade_1blk = godox_mesh.godox_cmd_fx_v3_color_fade_in(80, [godox_mesh.GodoxColorBlock(1, 120, 100)])
        self.assertEqual(godox_mesh.godox_parse_v3(fade_1blk)[1][2], 0x0E)
        self.assertEqual(len(godox_mesh.godox_parse_v3(fade_1blk)[1]), 13 + 4 + 4)

    def test_7_of_7_encrypted_mesh_pdu_captures_and_adv_bearer(self) -> None:
        nist_key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
        self.assertEqual(
            godox_mesh.aes128_ecb_encrypt_block(nist_key, bytes.fromhex("3243f6a8885a308d313198a2e0370734")).hex(),
            "3925841d02dc09fbdc118597196a0b32",
        )
        self.assertEqual(godox_mesh.aes_cmac(nist_key, b"").hex(), "bb1d6929e95937287fa37d129b756746")
        self.assertEqual(godox_mesh.mesh_k2(bytes.fromhex("98b2e7ef8211c6deca2401adbe52e715"))[0], 8)
        self.assertEqual(godox_mesh.mesh_k3(bytes.fromhex("98b2e7ef8211c6deca2401adbe52e715")).hex(), "76d34c230a1a7b01")
        self.assertEqual(godox_mesh.mesh_k4(bytes.fromhex("fa0a2c615756eca3f896ce061ed4d890")), 49)

        ref_net = bytes.fromhex("125b33087af5d8f300114c2d4891378b")
        ref_app = bytes.fromhex("414bf26e7af1eb6a0f642628470ebf8d")
        ref_acc = godox_mesh.godox_wrap_access_payload(godox_mesh.godox_cmd_power(True))
        ref_pdus = godox_mesh.mesh_pack_proxy_pdus(ref_acc, ref_net, ref_app, 0, 1, 0x0001, 0x0002, ttl=4)
        self.assertEqual(ref_pdus[0].hex(), "0059fae7a733edeba1147d3681a347d41b2abd108c9908ecaef4725c886b")
        self.assertEqual(godox_mesh.mesh_decrypt_proxy_pdu(ref_pdus[0], ref_net, ref_app, 0).access_payload, ref_acc)

        adv_list = godox_mesh.mesh_pack_adv_bearer_pdus(ref_acc, ref_net, ref_app, 0, 1, 0x0001, 0x0002, ttl=4)
        self.assertEqual(adv_list[0].hex(), "1e2a59fae7a733edeba1147d3681a347d41b2abd108c9908ecaef4725c886b")
        self.assertEqual(godox_mesh.mesh_reassemble_and_decrypt_adv_pdus(adv_list, ref_net, ref_app, 0).access_payload, ref_acc)

        cap_net = bytes.fromhex("bc6bf99f840f9ca379562468a110d2a9")
        cap_app = bytes.fromhex("9f360e3d7d27a7e9aa56ab7342f1e3e4")
        captures = [
            (281, "f01102f03237320000005d", "004cc042109f0daa08624df8f6a62b653f5f86892663cfb98c3f4e702f56"),
            (282, "f01102f0322b3200000000", "004cb3256cda1b767d413600acde806bb60955f61eca03e1680627becc25"),
            (283, "f01102f032203200000070", "004cad7a74be22fbdbf0c1884b7854557cd9394437408da50052c4cbd782"),
            (284, "f01102f0322b3200000000", "004c9585e7129b001dbe8d562f32531ddcbcbf174b0cea7dee14705c0101"),
            (285, "f01102f0324132000000ac", "004c582a07ae90433ab45ea9dd069d9a2df6a6ec35a3b4e3307a0c5e6dea"),
            (286, "f01102f001413200000018", "004c5b2faec6f75608b5b98fdd005af5fb54160c34dba6668239430b8aaf"),
        ]
        for seq_i, acc_hex, pdu_hex in captures:
            packed = godox_mesh.mesh_pack_proxy_pdus(bytes.fromhex(acc_hex), cap_net, cap_app, 0, seq_i, 0x0001, 0x0002, ttl=10)
            self.assertEqual(packed[0].hex(), pdu_hex)
            self.assertEqual(godox_mesh.mesh_decrypt_proxy_pdu(packed[0], cap_net, cap_app, 0).access_payload.hex(), acc_hex)

        f7_acc = godox_mesh.godox_wrap_access_payload(
            godox_mesh.godox_cmd_fx_v3_flash(100, speed=100, trigger=godox_mesh.GodoxFxTriggerMode.MANUAL_FIRE_ONCE, mode=1, option=0, option_value=56)
        )
        segs = godox_mesh.mesh_pack_proxy_pdus(f7_acc, cap_net, cap_app, 0, 300, 0x00F0, 0xC001, ttl=10)
        self.assertEqual(len(segs), 2)
        reass = godox_mesh.mesh_reassemble_and_decrypt_proxy_pdus(segs, cap_net, cap_app, 0)
        self.assertEqual((reass.access_payload, reass.src, reass.dst, reass.seq), (f7_acc, 0x00F0, 0xC001, 300))


# =============================================================================
# 4. 智云 ZYBL 黄金向量全量复核（8/8 实机 MOLUS G60 帧 + 3 套 Profile + 流式）
# =============================================================================

class Test04ZhiyunZyblGoldenVectors(unittest.TestCase):
    def test_8_of_8_real_g60_captures_and_profiles(self) -> None:
        self.assertEqual(zhiyun_zybl.zhiyun_cmd_global_query(zhiyun_zybl.ZhiyunCmd.DEVICE_INFO, seq=1).hex(), "243c0600000101000320d4ad")
        rx1 = zhiyun_zybl.ZhiyunFrame.decode(bytes.fromhex("243c22000100010003203038613430396530633131303031313300706c3130330000000000004f58"))
        self.assertEqual([p.decode("ascii") for p in rx1.payload.split(b"\x00") if p], ["08a409e0c1100113", "pl103"])

        self.assertEqual(zhiyun_zybl.zhiyun_cmd_global_query(zhiyun_zybl.ZhiyunCmd.DEVICE_ID, seq=2).hex(), "243c0600000102000520ae9c")
        rx2 = zhiyun_zybl.ZhiyunFrame.decode(bytes.fromhex("243c0800010002000520000010f6"))
        self.assertEqual(struct.unpack("<H", rx2.payload)[0], 0)

        self.assertEqual(zhiyun_zybl.zhiyun_cmd_brightness(None, seq=3, profile=zhiyun_zybl.PROFILE_PL103_G60).hex(), "243c0d000001030001100000000000000018ad")
        rx3 = zhiyun_zybl.ZhiyunFrame.decode(bytes.fromhex("243c0d000100030001100000000000a040b4be"))
        self.assertEqual(struct.unpack_from("<f", rx3.payload, 3)[0], 5.0)

        self.assertEqual(zhiyun_zybl.zhiyun_cmd_cct(None, seq=4, profile=zhiyun_zybl.PROFILE_PL103_G60).hex(), "243c0b000001040002100000000000cd89")
        rx4 = zhiyun_zybl.ZhiyunFrame.decode(bytes.fromhex("243c0b000100040002100000008813a28e"))
        self.assertEqual(struct.unpack_from("<H", rx4.payload, 3)[0], 5000)

        self.assertEqual(zhiyun_zybl.zhiyun_cmd_brightness(50.0, seq=1, profile=zhiyun_zybl.PROFILE_PL103_G60).hex(), "243c0d0000010100011000000100004842194b")
        self.assertEqual(zhiyun_zybl.zhiyun_cmd_brightness(50.0, seq=1, profile=zhiyun_zybl.PROFILE_X100).hex(), "243c0d0000010100011003800100004842bb47")
        self.assertEqual(zhiyun_zybl.zhiyun_cmd_brightness(50.0, seq=1, profile=zhiyun_zybl.PROFILE_MESH_SDK).hex(), "243c0d000001010001100100330000484215bb")
        self.assertEqual(zhiyun_zybl.zhiyun_cmd_cct(2700, seq=1, profile=zhiyun_zybl.PROFILE_PL103_G60).hex(), "243c0b000001010002100000018c0a8e36")
        self.assertEqual(zhiyun_zybl.zhiyun_cmd_cct(5600, seq=1, profile=zhiyun_zybl.PROFILE_PL103_G60).hex(), "243c0b00000101000210000001e015179b")
        self.assertEqual(zhiyun_zybl.zhiyun_cmd_sleep_power(1, seq=10, profile=zhiyun_zybl.PROFILE_M20C).hex(), "243c0a0000010a000810008001010d6b")
        self.assertEqual(zhiyun_zybl.zhiyun_cmd_hue(240.0, seq=10, profile=zhiyun_zybl.PROFILE_M20C).hex(), "243c0d0000010a000410008001000070439cae")
        self.assertEqual(zhiyun_zybl.zhiyun_cmd_hsi(240.0, 100.0, 80, seq=11, profile=zhiyun_zybl.PROFILE_PL103_G60).hex(), "243c130000010b000a10000001000070430000c842500052cc")
        self.assertEqual(zhiyun_zybl.zhiyun_cmd_native_fx_mode(0, seq=13).hex(), "243c070000010d00010a0021bc")

    def test_stream_parser_and_flash_pulse_seq(self) -> None:
        seq = zhiyun_zybl.build_zhiyun_flash_pulse_sequence(cct_kelvin=5600, baseline_brightness=0.0, peak_brightness=100.0, pulse_ms=100)
        self.assertEqual(len(seq), 4)
        self.assertEqual(len(seq[2].frame), 19)

        bad = bytearray(seq[0].frame)
        bad[-1] ^= 0xFF
        raw_stream = b"\xFF$" + bytes(bad) + b"".join(s.frame for s in seq)
        p = zhiyun_zybl.ZhiyunStreamParser()
        got: List[zhiyun_zybl.ZhiyunFrame] = []
        for i in range(0, len(raw_stream), 7):
            got.extend(p.feed(raw_stream[i : i + 7]))
        self.assertEqual(len(got), 4)
        self.assertEqual(p.invalid_count, 1)


# =============================================================================
# 5. 斯丹德 SIS & Nor_Photo 全 9 组黄金向量复核（含 hue=256 修复）
# =============================================================================

class Test05SidandeGoldenVectors(unittest.TestCase):
    def test_all_9_golden_groups(self) -> None:
        self.assertEqual(sidande_sis.sis_cmd_query(sidande_sis.CMD_QUERY_DEVICE_INFO).hex().upper(), "55AA0321000101AA6C")
        self.assertEqual(sidande_sis.sis_cmd_cct(80, 5600, 0).hex().upper(), "55AA03010005015015E000AB5D")
        self.assertEqual(sidande_sis.sis_cmd_cct(80, 5600, 50).hex().upper(), "55AA03010005015015E0322A88")
        self.assertEqual(len(sidande_sis.sis_unpack_frame(sidande_sis.sis_cmd_cct(100, 9900, 0, is_lcp=True)).payload), 13)
        f_256 = sidande_sis.sis_cmd_hsi(75, 256, 100)
        self.assertEqual(f_256.hex().upper(), "55AA03010005024B010064E196")
        self.assertEqual(sidande_sis.decode_light_state_payload(sidande_sis.sis_unpack_frame(f_256).payload)["color_hue"], 256)
        self.assertEqual(sidande_sis.sis_cmd_fx(100, 1, 1).hex().upper(), "55AA030100050364010100D4F9")
        self.assertEqual(sidande_sis.sis_cmd_custom_rainbow(100, speed=1, direction=1, strobe_freq=10).hex().upper(), "55AA0301000D036408040001010A00000000008342")
        self.assertEqual(sidande_sis.sis_cmd_custom_flow(100, [0, 2], flow_mode=3, strobe_freq=6).hex().upper(), "55AA0301000D036409040002000200000306002583")
        self.assertEqual(sidande_sis.sis_unpack_frame(sidande_sis.sis_cmd_my_mode_save(1, 1, 85, 5600, 50)).payload.hex().upper(), "01015515E032")
        self.assertEqual(sidande_sis.sis_unpack_frame(sidande_sis.sis_cmd_my_mode_recall(85, 1)).payload.hex().upper(), "0455010000")
        self.assertEqual(sidande_sis.sis_unpack_frame(sidande_sis.sis_cmd_my_mode_delete(1)).payload, b"\x01")
        hb = bytearray(10)
        hb[0], hb[1], hb[4], hb[7], hb[9] = 1, 80, 50, 120, 0x38
        struct.pack_into(">H", hb, 2, 5600)
        st_hb = sidande_sis.decode_light_state_payload(bytes(hb), product_series="FS", product_type="L8H", is_heartbeat=True, is_support_max_brightness=True)
        self.assertEqual(st_hb["max_support_brightness"], 120)
        self.assertTrue(st_hb["is_knob_unlock"] and st_hb["is_studio_mode"] and st_hb["is_disabled_fx_mode"])
        adv = sidande_sis.parse_advertisement("SISFS_LCP_01", bytes([0x00, 0x1C, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF]))
        assert adv is not None
        self.assertTrue(adv.is_lcp and adv.bluetooth_mac == "AA:BB:CC:DD:EE:FF")
        self.assertEqual(sidande_sis.parse_nfc_text_record(sidande_sis.build_nfc_text_record("FS", "LCP", "aa:bb:cc:dd:ee:ff"))["bluetooth_mac"], "AA:BB:CC:DD:EE:FF")
        self.assertEqual(sidande_sis.nor_pack_frame(sidande_sis.NOR_CMD_BRIGHTNESS, 80).hex().upper(), "055000000055")
        self.assertEqual([b.hex().upper() for b in sidande_sis.nor_set_cct(5600)], ["020100000003", "03E0150000F6"])
        self.assertEqual(sidande_sis.nor_set_hue(300)[1].hex().upper(), "032C0100002E")
        bad = bytearray(f_256)
        bad[-1] ^= 0xFF
        with self.assertRaises(ValueError):
            sidande_sis.sis_unpack_frame(bytes(bad))
        sp = sidande_sis.SisStreamParser()
        got = sp.feed(b"\x99\x55" + bytes(bad) + f_256 + sidande_sis.sis_cmd_cct(80, 5600))
        self.assertEqual(len(got), 2)


# =============================================================================
# 6. 端到端离线仿真与 CLI 编译验证
# =============================================================================

class Test06EndToEndGatewaySimulation(unittest.TestCase):
    def test_full_simulation_pipeline(self) -> None:
        stats = gateway.run_simulation(verbose=False)
        # 0xB0 + 0xB5 + 0xB4(STOP) + 16x0xB3 + 0xB4(PLAY) + 0xB2(单闪) + 0xB6(查询) = 22 帧
        self.assertEqual(stats["compiled_count"], 22)
        self.assertEqual(stats["timeline_step_count"], 16)
        self.assertGreaterEqual(stats["pulse_dispatch_count"], 10)
        self.assertGreaterEqual(stats["timeline_dispatch_count"], 50)

    def test_compile_cli_and_graceful_missing_bleak(self) -> None:
        sample = BRIDGE_ROOT / "examples" / "sample_timeline_16step.json"
        with tempfile.TemporaryDirectory() as td:
            out_hex = Path(td) / "compiled.hex"
            rc = gateway.main(["compile", str(sample), "--out", str(out_hex)])
            self.assertEqual(rc, 0)
            lines = [ln.strip() for ln in out_hex.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(lines), 22)
            for ln in lines:
                raw = bytes.fromhex(ln)
                self.assertLessEqual(len(raw), 20)
                self.assertLessEqual(raw[2], 16)
                x3pro_uart.decode_frame(raw)

        if not gateway.has_bleak():
            self.assertEqual(gateway.main(["scan", "--timeout", "1"]), 0)


# =============================================================================
# 7. ESP32 协处理器 C99 源码编译 + ctypes 黄金向量逐字节对拍
# =============================================================================

class Test07Esp32C99CrossVerification(unittest.TestCase):
    def test_host_dll_compile_and_ctypes_byte_for_byte_match(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            try:
                lib, cleanup = _compile_and_load_c99_dll(Path(td))
            except RuntimeError as exc:
                if "NO_HOST_C_COMPILER" in str(exc):
                    self.skipTest("主机未检测到 MSVC/gcc/clang，跳过宿主 DLL ctypes 交叉验证")
                raise
            try:
                out = ctypes.create_string_buffer(64)

                # 1) 校验算法逐字节对拍
                self.assertEqual(lib.x3p_crc8_maxim(b"123456789", 9), 0xA1)
                self.assertEqual(lib.x3p_crc8_maxim(bytes.fromhex("F0E10105"), 4), 0xE6)
                self.assertEqual(lib.x3p_crc16_xmodem(b"123456789", 9), 0x31C3)
                self.assertEqual(lib.x3p_crc16_modbus(b"123456789", 9), 0x4B37)
                self.assertEqual(lib.x3p_xor8(bytes.fromhex("03E0150000"), 5), 0xF6)

                # 2) X3 Pro 权威 0xB0..0xBA 编解码 + 红雷 #4 硬限 + 流式解析器
                self.assertEqual(lib.x3p_uart_encode_frame(0xB3, bytes(17), 17, out, 64), 0)
                n_c1 = lib.x3p_uart_encode_c1_name(b"GDBH-E32C", out, 64)
                self.assertEqual(out.raw[:n_c1], x3pro_uart.build_device_name_c1("GDBH-E32C"))

                # 下行 0xB0..0xB6 C99 vs Python 逐字节对拍
                c_b0 = _X3PCmdB0GlobalC(0x07, 0x0F, 1, 1)
                n = lib.x3p_encode_b0_global(ctypes.byref(c_b0), out, 64)
                self.assertEqual(out.raw[:n], x3pro_uart.B0GlobalConfig(0x07, 0x0F, 1, 1).encode())

                c_b1 = _X3PCmdB1RealtimeC(0x0F, 0x0B, 1, 80, 0x41, 1)
                n = lib.x3p_encode_b1_realtime(ctypes.byref(c_b1), out, 64)
                self.assertEqual(out.raw[:n], x3pro_uart.B1RealtimeLightCtrl(0x0F, 0x0B, 1, 80, 0x41, 1).encode())

                c_b2 = _X3PCmdB2HsiFxC(256, 95, 2, 5, 0)
                n = lib.x3p_encode_b2_hsi_fx(ctypes.byref(c_b2), out, 64)
                self.assertEqual(out.raw[:n], x3pro_uart.B2RealtimeHsiFxFlash(256, 95, 2, 5, 0).encode())

                c_b3 = _X3PCmdB3StepC(7, 0x0F, 0x0A, 2, 85, 0x38, 256, 100, 120, 1, 4, 6)
                n = lib.x3p_encode_b3_step(ctypes.byref(c_b3), out, 64)
                self.assertEqual(
                    out.raw[:n],
                    x3pro_uart.B3TimelineWriteStep(7, 0x0F, 0x0A, 2, 85, 0x38, 256, 100, 120, 1, 4, 6).encode(),
                )

                n = lib.x3p_encode_b4_ctrl(1, 0xFF, 0xFF, 16, out, 64)
                self.assertEqual(out.raw[:n], x3pro_uart.B4TimelineCtrl(1, 0xFF, 0xFF, 16).encode())

                c_b5 = _X3PCmdB5SyncCfgC(6, 100, 0x38, 15, 0x20, 1, 0x0A)
                n = lib.x3p_encode_b5_sync_cfg(ctypes.byref(c_b5), out, 64)
                self.assertEqual(out.raw[:n], x3pro_uart.B5FlashSyncConfig(6, 100, 0x38, 15, 0x20, 1, 0x0A).encode())

                n = lib.x3p_encode_b6_query(0, out, 64)
                self.assertEqual(out.raw[:n], x3pro_uart.B6QueryStatus(0).encode())

                # 上行流式解析 2B ACK + 0xB8 + 坏CRC + 0xB9 + 0xBA
                f_b8 = x3pro_uart.B8EventFlashPulse(0x09, 1, 0x0F, 0x0A, 100, 0x38, 6, 1).encode()
                f_bad = bytearray(f_b8)
                f_bad[-1] ^= 0xFF
                f_b9 = x3pro_uart.B9TelemetryStatus(1, 7, 0x0F, 1, 1, 0, 2, 16, 1, 0, 3, 5).encode()
                f_ba = x3pro_uart.BAEventTimelineDrive(3, 0x0F, 0x0A, 2, 90, 0x38, 256, 100, 1, 2, 1).encode()
                stream = x3pro_uart.encode_ack(0xB0) + f_b8 + bytes(f_bad) + f_b9 + f_ba
                parser_c = _X3PParserC()
                lib.x3p_uart_parser_init(ctypes.byref(parser_c), 0)  # X3P_ROLE_COPROCESSOR
                parsed_cmds = []
                for b in stream:
                    fr = _X3PFrameC()
                    if lib.x3p_uart_parser_feed_byte(ctypes.byref(parser_c), b, ctypes.byref(fr)):
                        parsed_cmds.append((fr.cmd, fr.is_ack, fr.len, bytes(fr.payload[: fr.len])))
                self.assertEqual(len(parsed_cmds), 4)
                self.assertEqual(parsed_cmds[0][:2], (0xB0, 1))
                self.assertEqual(parsed_cmds[1][:3], (0xB8, 0, 9))
                self.assertEqual(parsed_cmds[2][:3], (0xB9, 0, 12))
                self.assertEqual(parsed_cmds[3][:3], (0xBA, 0, 12))
                self.assertEqual(parser_c.crc_errors, 1)

                evt_b8 = _X3PEvtFlashPulseC()
                self.assertTrue(lib.x3p_decode_b8_flash_pulse(parsed_cmds[1][3], 9, ctypes.byref(evt_b8)))
                self.assertEqual((evt_b8.fire_cmd, evt_b8.phase, evt_b8.dim, evt_b8.cct_100k, evt_b8.pulse_ticks, evt_b8.mode),
                                 (0x09, 1, 100, 0x38, 6, 1))
                st_b9 = _X3PTelemetryC()
                self.assertTrue(lib.x3p_decode_b9_telemetry(parsed_cmds[2][3], 12, ctypes.byref(st_b9)))
                self.assertEqual((st_b9.ver_code, st_b9.enable, st_b9.total_steps, st_b9.fire_count, st_b9.tx_seq),
                                 (1, 7, 16, 3, 5))
                evt_ba = _X3PEvtTimelineDriveC()
                self.assertTrue(lib.x3p_decode_ba_timeline_drive(parsed_cmds[3][3], 12, ctypes.byref(evt_ba)))
                self.assertEqual((evt_ba.step_idx, evt_ba.mode, evt_ba.dim, evt_ba.hue, evt_ba.sat, evt_ba.fx_grp, evt_ba.fx_sub),
                                 (3, 2, 90, 256, 100, 1, 2))

                # 3) 神牛 V2/V3 编码 + 纯 C99 AES-CCM SIG Mesh 7/7 真实抓包逐字节对拍
                n = lib.godox_encode_power(True, out, 64)
                self.assertEqual(out.raw[:n], godox_mesh.godox_cmd_power(True))
                n = lib.godox_encode_cct(75, 0, 5600, -20, True, 0, out, 64)
                self.assertEqual(out.raw[:n], godox_mesh.godox_cmd_cct(75, 5600, gm=-20, supports_gm=True))
                n = lib.godox_encode_hsi(100, 0, 240, 100, 0, out, 64)
                self.assertEqual(out.raw[:n], godox_mesh.godox_cmd_hsi(100, 240, 100))
                n = lib.godox_encode_fx_v3_flash(100, 0, 100, 2, 1, 0, 56, 50, out, 64)
                c_f7_fire = out.raw[:n]
                self.assertEqual(c_f7_fire, godox_mesh.godox_cmd_fx_v3_flash(100, speed=100, trigger=2, mode=1, option=0, option_value=56))
                n = lib.godox_encode_smoothness(2, out, 64)
                self.assertEqual(out.raw[:n], godox_mesh.godox_cmd_smoothness(2))

                ctx = _GodoxMeshCtxC()
                lib.godox_mesh_ctx_init(
                    ctypes.byref(ctx),
                    bytes.fromhex("125b33087af5d8f300114c2d4891378b"),
                    bytes.fromhex("414bf26e7af1eb6a0f642628470ebf8d"),
                    0, 0x0001, 0x0002, 4,
                )
                pdus = _PduArray4()
                lens = _LenArray4()
                cnt = lib.godox_mesh_pack_proxy_pdus(ctypes.byref(ctx), godox_mesh.godox_cmd_power(True), 8, 1, pdus, lens, 4)
                self.assertEqual(cnt, 1)
                c_pdu0 = bytes(pdus[0][: lens[0]])
                self.assertEqual(c_pdu0.hex(), "0059fae7a733edeba1147d3681a347d41b2abd108c9908ecaef4725c886b")
                adv_len = lib.godox_mesh_proxy_to_adv_bearer(c_pdu0, len(c_pdu0), out, 64)
                self.assertEqual(out.raw[:adv_len].hex(), "1e2a59fae7a733edeba1147d3681a347d41b2abd108c9908ecaef4725c886b")

                lib.godox_mesh_ctx_init(
                    ctypes.byref(ctx),
                    bytes.fromhex("bc6bf99f840f9ca379562468a110d2a9"),
                    bytes.fromhex("9f360e3d7d27a7e9aa56ab7342f1e3e4"),
                    0, 0x0001, 0x0002, 10,
                )
                captures_c = [
                    (281, "f03237320000005d", "004cc042109f0daa08624df8f6a62b653f5f86892663cfb98c3f4e702f56"),
                    (282, "f0322b3200000000", "004cb3256cda1b767d413600acde806bb60955f61eca03e1680627becc25"),
                    (283, "f032203200000070", "004cad7a74be22fbdbf0c1884b7854557cd9394437408da50052c4cbd782"),
                    (284, "f0322b3200000000", "004c9585e7129b001dbe8d562f32531ddcbcbf174b0cea7dee14705c0101"),
                    (285, "f0324132000000ac", "004c582a07ae90433ab45ea9dd069d9a2df6a6ec35a3b4e3307a0c5e6dea"),
                    (286, "f001413200000018", "004c5b2faec6f75608b5b98fdd005af5fb54160c34dba6668239430b8aaf"),
                ]
                for seq_i, app_hex, exp_pdu in captures_c:
                    cnt = lib.godox_mesh_pack_proxy_pdus(ctypes.byref(ctx), bytes.fromhex(app_hex), 8, seq_i, pdus, lens, 4)
                    self.assertEqual(cnt, 1)
                    self.assertEqual(bytes(pdus[0][: lens[0]]).hex(), exp_pdu)

                lib.godox_mesh_ctx_init(
                    ctypes.byref(ctx),
                    bytes.fromhex("bc6bf99f840f9ca379562468a110d2a9"),
                    bytes.fromhex("9f360e3d7d27a7e9aa56ab7342f1e3e4"),
                    0, 0x00F0, 0xC001, 10,
                )
                cnt = lib.godox_mesh_pack_proxy_pdus(ctypes.byref(ctx), c_f7_fire, len(c_f7_fire), 300, pdus, lens, 4)
                self.assertEqual(cnt, 2)
                py_segs = godox_mesh.mesh_pack_proxy_pdus(
                    godox_mesh.godox_wrap_access_payload(c_f7_fire),
                    bytes.fromhex("bc6bf99f840f9ca379562468a110d2a9"),
                    bytes.fromhex("9f360e3d7d27a7e9aa56ab7342f1e3e4"),
                    0, 300, 0x00F0, 0xC001, ttl=10,
                )
                self.assertEqual([bytes(pdus[i][: lens[i]]) for i in range(2)], py_segs)

                # 4) 智云 ZYBL C vs Python 逐字节对拍
                n = lib.zybl_encode_brightness(50.0, 1, 0x0000, 0x01, out, 64)
                self.assertEqual(out.raw[:n], zhiyun_zybl.zhiyun_cmd_brightness(50.0, seq=1, profile=zhiyun_zybl.PROFILE_PL103_G60))
                n = lib.zybl_encode_brightness(50.0, 1, 0x8003, 0x01, out, 64)
                self.assertEqual(out.raw[:n], zhiyun_zybl.zhiyun_cmd_brightness(50.0, seq=1, profile=zhiyun_zybl.PROFILE_X100))
                n = lib.zybl_encode_brightness(50.0, 1, 0x0001, 0x33, out, 64)
                self.assertEqual(out.raw[:n], zhiyun_zybl.zhiyun_cmd_brightness(50.0, seq=1, profile=zhiyun_zybl.PROFILE_MESH_SDK))
                n = lib.zybl_encode_cct(5600, 1, 0x0000, 0x01, out, 64)
                self.assertEqual(out.raw[:n], zhiyun_zybl.zhiyun_cmd_cct(5600, seq=1, profile=zhiyun_zybl.PROFILE_PL103_G60))
                n = lib.zybl_encode_hsi(240.0, 100.0, 80, 11, 0x0000, 0x01, out, 64)
                self.assertEqual(out.raw[:n], zhiyun_zybl.zhiyun_cmd_hsi(240.0, 100.0, 80, seq=11, profile=zhiyun_zybl.PROFILE_PL103_G60))

                # 5) 斯丹德 SIS (5B/13B/hue=256/FX/彩虹/流光) & Nor_Photo C vs Python 逐字节对拍
                n = lib.sis_encode_cct(80, 5600, 50, False, out, 64)
                self.assertEqual(out.raw[:n], sidande_sis.sis_cmd_cct(80, 5600, 50))
                n = lib.sis_encode_hsi(75, 256, 100, False, out, 64)
                self.assertEqual(out.raw[:n], sidande_sis.sis_cmd_hsi(75, 256, 100))
                n = lib.sis_encode_fx(100, 1, 2, False, out, 64)
                self.assertEqual(out.raw[:n], sidande_sis.sis_cmd_fx(100, 1, 2))
                n = lib.sis_encode_custom_rainbow(100, 1, 1, 10, out, 64)
                self.assertEqual(out.raw[:n], sidande_sis.sis_cmd_custom_rainbow(100, speed=1, direction=1, strobe_freq=10))
                n = lib.sis_encode_custom_flow(100, bytes([0, 2]), 2, 3, 6, 0, out, 64)
                self.assertEqual(out.raw[:n], sidande_sis.sis_cmd_custom_flow(100, [0, 2], flow_mode=3, strobe_freq=6))
                n = lib.nor_encode_frame(0x03, 5600, out, 64)
                self.assertEqual(out.raw[:n], sidande_sis.nor_set_cct(5600)[1])
            finally:
                cleanup()

    def test_esp32_cross_compilers_strict_c99_if_installed(self) -> None:
        c_dir = BRIDGE_ROOT / "esp32_coprocessor" / "main"
        for prefix in ("riscv32-esp-elf", "xtensa-esp32s3-elf"):
            cc = _find_esp_cross_gcc(prefix)
            if cc is None:
                continue
            with tempfile.TemporaryDirectory() as td:
                for src in ("x3pro_bridge_proto.c", "brand_ble_encoders.c"):
                    obj = Path(td) / f"{src}.o"
                    proc = subprocess.run(
                        [str(cc), "-std=c99", "-Os", "-Wall", "-Wextra", "-Werror", "-c", str(c_dir / src), "-o", str(obj)],
                        capture_output=True, text=True, encoding="utf-8", errors="replace",
                    )
                    self.assertEqual(proc.returncode, 0, f"{prefix} 编译 {src} 失败:\n{proc.stderr}")

    def test_app_main_c_syntax_check_with_esp_nimble_stubs(self) -> None:
        """使用真实 ESP32-C3 与 ESP32-S3 GCC 对 app_main.c 进行严格 C99 语法与类型检查。"""
        compilers = [
            (prefix, _find_esp_cross_gcc(prefix), macro)
            for prefix, macro in (
                ("riscv32-esp-elf", "-DCONFIG_IDF_TARGET_ESP32C3=1"),
                ("xtensa-esp32s3-elf", "-DCONFIG_IDF_TARGET_ESP32S3=1"),
            )
        ]
        compilers = [(p, cc, m) for p, cc, m in compilers if cc is not None]
        if not compilers:
            self.skipTest("未检测到 ESP 交叉编译器，跳过 app_main.c 语法校验")

        c_dir = BRIDGE_ROOT / "esp32_coprocessor" / "main"
        with tempfile.TemporaryDirectory() as td:
            inc = Path(td) / "stubs"
            for sub in ("driver", "freertos", "host", "host/util", "nimble", "services/gap", "services/gatt"):
                (inc / sub).mkdir(parents=True, exist_ok=True)
            (inc / "esp_err.h").write_text(
                "typedef int esp_err_t;\n#define ESP_OK 0\n#define ESP_ERROR_CHECK(x) do { (void)(x); } while (0)\n",
                encoding="utf-8",
            )
            (inc / "esp_log.h").write_text(
                "#define ESP_LOGI(t, ...) do { (void)(t); } while (0)\n"
                "#define ESP_LOGW(t, ...) do { (void)(t); } while (0)\n"
                "#define ESP_LOGD(t, ...) do { (void)(t); } while (0)\n",
                encoding="utf-8",
            )
            (inc / "esp_rom_sys.h").write_text("void esp_rom_delay_us(uint32_t us);\n", encoding="utf-8")
            (inc / "esp_timer.h").write_text("int64_t esp_timer_get_time(void);\n", encoding="utf-8")
            (inc / "nvs_flash.h").write_text(
                '#include "esp_err.h"\n#define ESP_ERR_NVS_NO_FREE_PAGES 1\n#define ESP_ERR_NVS_NEW_VERSION_FOUND 2\n'
                "esp_err_t nvs_flash_init(void); esp_err_t nvs_flash_erase(void);\n",
                encoding="utf-8",
            )
            (inc / "driver/gpio.h").write_text(
                '#include "esp_err.h"\n#include <stdint.h>\n'
                "typedef int gpio_num_t;\n"
                "#define GPIO_NUM_4 4\n#define GPIO_NUM_5 5\n#define GPIO_NUM_6 6\n#define GPIO_NUM_7 7\n"
                "#define GPIO_NUM_17 17\n#define GPIO_NUM_18 18\n#define GPIO_NUM_19 19\n#define GPIO_NUM_20 20\n"
                "#define GPIO_MODE_OUTPUT 1\n#define GPIO_MODE_INPUT 2\n"
                "#define GPIO_PULLUP_DISABLE 0\n#define GPIO_PULLDOWN_ENABLE 1\n#define GPIO_INTR_DISABLE 0\n"
                "typedef struct { uint64_t pin_bit_mask; int mode; int pull_up_en; int pull_down_en; int intr_type; } gpio_config_t;\n"
                "esp_err_t gpio_config(const gpio_config_t *cfg); esp_err_t gpio_set_level(gpio_num_t n, uint32_t lvl);\n",
                encoding="utf-8",
            )
            (inc / "driver/uart.h").write_text(
                '#include "esp_err.h"\n#include <stdint.h>\n#include <stddef.h>\n'
                "typedef int uart_port_t;\n#define UART_NUM_1 1\n#define UART_DATA_8_BITS 3\n"
                "#define UART_PARITY_DISABLE 0\n#define UART_STOP_BITS_1 1\n#define UART_HW_FLOWCTRL_DISABLE 0\n"
                "#define UART_SCLK_DEFAULT 0\n#define UART_PIN_NO_CHANGE (-1)\n"
                "typedef struct { int baud_rate; int data_bits; int parity; int stop_bits; int flow_ctrl; int source_clk; } uart_config_t;\n"
                "esp_err_t uart_driver_install(uart_port_t p, int rx, int tx, int qs, void *q, int fl);\n"
                "esp_err_t uart_param_config(uart_port_t p, const uart_config_t *c);\n"
                "esp_err_t uart_set_pin(uart_port_t p, int tx, int rx, int rts, int cts);\n"
                "int uart_write_bytes(uart_port_t p, const void *src, size_t size);\n"
                "int uart_read_bytes(uart_port_t p, void *buf, uint32_t len, uint32_t ticks);\n",
                encoding="utf-8",
            )
            (inc / "freertos/FreeRTOS.h").write_text(
                "#include <stdint.h>\ntypedef uint32_t TickType_t; typedef int BaseType_t;\n"
                "#define pdTRUE 1\n#define portMAX_DELAY 0xFFFFFFFFU\n#define pdMS_TO_TICKS(ms) ((TickType_t)(ms))\n",
                encoding="utf-8",
            )
            (inc / "freertos/queue.h").write_text(
                '#include "freertos/FreeRTOS.h"\ntypedef void *QueueHandle_t;\n'
                "QueueHandle_t xQueueCreate(uint32_t len, uint32_t item_sz);\n"
                "BaseType_t xQueueSend(QueueHandle_t q, const void *it, TickType_t t);\n"
                "BaseType_t xQueueReceive(QueueHandle_t q, void *it, TickType_t t);\n",
                encoding="utf-8",
            )
            (inc / "freertos/task.h").write_text(
                '#include "freertos/FreeRTOS.h"\n'
                "void vTaskDelay(TickType_t t);\n"
                "BaseType_t xTaskCreate(void (*fn)(void*), const char *nm, uint32_t stk, void *arg, uint32_t prio, void *hdl);\n",
                encoding="utf-8",
            )
            (inc / "host/ble_hs.h").write_text(
                "#include <stdint.h>\n#include <stddef.h>\n"
                "#define BLE_OWN_ADDR_PUBLIC 0\n#define BLE_HS_CONN_HANDLE_NONE 0xFFFFU\n#define BLE_HS_FOREVER (-1)\n"
                "#define BLE_HS_EDONE 14\n#define BLE_ERR_REM_USER_CONN_TERM 0x13\n"
                "#define BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN 0x0D\n"
                "#define BLE_GATT_ACCESS_OP_WRITE_CHR 1\n#define BLE_GATT_SVC_TYPE_PRIMARY 1\n"
                "#define BLE_GATT_CHR_F_WRITE 0x08\n#define BLE_GATT_CHR_F_WRITE_NO_RSP 0x04\n"
                "#define BLE_GATT_CHR_F_NOTIFY 0x10\n#define BLE_GATT_CHR_F_INDICATE 0x20\n"
                "#define BLE_GAP_CONN_MODE_NON 0\n#define BLE_GAP_CONN_MODE_UND 2\n"
                "#define BLE_GAP_DISC_MODE_NON 0\n#define BLE_GAP_DISC_MODE_GEN 2\n"
                "#define BLE_GAP_ADV_FAST_INTERVAL1_MIN 0x0020\n#define BLE_HS_ADV_F_DISC_GEN 0x02\n#define BLE_HS_ADV_F_BREDR_UNSUP 0x04\n"
                "#define BLE_GAP_EVENT_CONNECT 0\n#define BLE_GAP_EVENT_DISCONNECT 1\n"
                "#define BLE_GAP_EVENT_DISC 3\n#define BLE_GAP_EVENT_SUBSCRIBE 12\n"
                "typedef struct { uint8_t type; } ble_uuid_t;\n"
                "typedef struct { ble_uuid_t u; uint16_t value; } ble_uuid16_t;\n"
                "typedef struct { ble_uuid_t u; uint8_t value[16]; } ble_uuid128_t;\n"
                "typedef union { ble_uuid_t u; ble_uuid16_t u16; ble_uuid128_t u128; } ble_uuid_any_t;\n"
                "#define BLE_UUID16_INIT(v) { .u = { .type = 16 }, .value = (v) }\n"
                "#define BLE_UUID128_INIT(...) { .u = { .type = 128 }, .value = { __VA_ARGS__ } }\n"
                "typedef struct { uint8_t type; uint8_t val[6]; } ble_addr_t;\n"
                "struct os_mbuf { uint8_t dummy; };\n"
                "struct ble_gatt_chr_def;\n"
                "struct ble_gatt_access_ctxt { uint8_t op; struct os_mbuf *om; const struct ble_gatt_chr_def *chr; };\n"
                "typedef int (*ble_gatt_access_fn)(uint16_t, uint16_t, struct ble_gatt_access_ctxt *, void *);\n"
                "struct ble_gatt_chr_def { const ble_uuid_t *uuid; ble_gatt_access_fn access_cb; uint16_t *val_handle; uint16_t flags; };\n"
                "struct ble_gatt_svc_def { uint8_t type; const ble_uuid_t *uuid; const struct ble_gatt_chr_def *characteristics; };\n"
                "struct ble_gatt_error { uint16_t status; };\n"
                "struct ble_gatt_chr { uint16_t val_handle; ble_uuid_any_t uuid; };\n"
                "struct ble_gatt_svc { uint16_t start_handle; uint16_t end_handle; };\n"
                "struct ble_gap_disc_desc { ble_addr_t addr; const uint8_t *data; uint8_t length_data; };\n"
                "struct ble_hs_adv_fields { uint8_t flags; const uint8_t *name; uint8_t name_len; unsigned name_is_complete:1; "
                "const ble_uuid16_t *uuids16; uint8_t num_uuids16; unsigned uuids16_is_complete:1; };\n"
                "struct ble_gap_adv_params { uint8_t conn_mode; uint8_t disc_mode; uint16_t itvl_min; uint16_t itvl_max; };\n"
                "struct ble_gap_disc_params { uint16_t itvl; uint16_t window; unsigned filter_duplicates:1; unsigned passive:1; };\n"
                "struct ble_gap_event { uint8_t type; union { struct ble_gap_disc_desc disc; "
                "struct { int status; uint16_t conn_handle; } connect; "
                "struct { struct { uint16_t conn_handle; } conn; } disconnect; "
                "struct { uint16_t attr_handle; uint8_t cur_notify; uint8_t cur_indicate; } subscribe; }; };\n"
                "typedef int (*ble_gap_event_fn)(struct ble_gap_event *, void *);\n"
                "struct ble_hs_cfg_s { void (*sync_cb)(void); }; extern struct ble_hs_cfg_s ble_hs_cfg;\n"
                "int ble_uuid_cmp(const ble_uuid_t *a, const ble_uuid_t *b);\n"
                "struct os_mbuf *ble_hs_mbuf_from_flat(const void *buf, uint16_t len);\n"
                "int ble_hs_mbuf_to_flat(const struct os_mbuf *om, void *dst, uint16_t max_len, uint16_t *len);\n"
                "int ble_gatts_notify_custom(uint16_t conn_handle, uint16_t attr_handle, struct os_mbuf *om);\n"
                "int ble_gatts_count_cfg(const struct ble_gatt_svc_def *defs);\n"
                "int ble_gatts_add_svcs(const struct ble_gatt_svc_def *defs);\n"
                "int ble_gattc_write_no_rsp_flat(uint16_t ch, uint16_t ah, const void *d, uint16_t l);\n"
                "int ble_gattc_write_flat(uint16_t ch, uint16_t ah, const void *d, uint16_t l, void *cb, void *arg);\n"
                "int ble_gattc_disc_svc_by_uuid(uint16_t ch, const ble_uuid_t *u, int (*cb)(uint16_t, const struct ble_gatt_error*, const struct ble_gatt_svc*, void*), void *arg);\n"
                "int ble_gattc_disc_all_chrs(uint16_t ch, uint16_t sh, uint16_t eh, int (*cb)(uint16_t, const struct ble_gatt_error*, const struct ble_gatt_chr*, void*), void *arg);\n"
                "int ble_hs_adv_parse_fields(struct ble_hs_adv_fields *f, const uint8_t *d, uint8_t l);\n"
                "int ble_gap_adv_set_data(const uint8_t *d, int l); int ble_gap_adv_set_fields(const struct ble_hs_adv_fields *f);\n"
                "int ble_gap_adv_start(uint8_t oat, const ble_addr_t *da, int32_t dur, const struct ble_gap_adv_params *p, ble_gap_event_fn cb, void *arg);\n"
                "int ble_gap_adv_stop(void); int ble_gap_disc_cancel(void);\n"
                "int ble_gap_disc(uint8_t oat, int32_t dur, const struct ble_gap_disc_params *p, ble_gap_event_fn cb, void *arg);\n"
                "int ble_gap_connect(uint8_t oat, const ble_addr_t *pa, int32_t dur, void *p, ble_gap_event_fn cb, void *arg);\n"
                "int ble_gap_terminate(uint16_t ch, uint8_t rsn);\n"
                "int ble_hs_id_infer_auto(int priv, uint8_t *out_type);\n"
                "int ble_hs_id_copy_addr(uint8_t type, uint8_t *out_val, int *is_nrpa);\n",
                encoding="utf-8",
            )
            (inc / "host/util/util.h").write_text("\n", encoding="utf-8")
            (inc / "nimble/nimble_port.h").write_text('#include "esp_err.h"\nesp_err_t nimble_port_init(void); void nimble_port_run(void);\n', encoding="utf-8")
            (inc / "nimble/nimble_port_freertos.h").write_text("void nimble_port_freertos_init(void (*fn)(void*)); void nimble_port_freertos_deinit(void);\n", encoding="utf-8")
            (inc / "services/gap/ble_svc_gap.h").write_text("void ble_svc_gap_init(void); int ble_svc_gap_device_name_set(const char *name);\n", encoding="utf-8")
            (inc / "services/gatt/ble_svc_gatt.h").write_text("void ble_svc_gatt_init(void);\n", encoding="utf-8")

            for prefix, cc, target_macro in compilers:
                proc = subprocess.run(
                    [str(cc), "-std=gnu99", "-Wall", "-Wextra", "-Werror", target_macro,
                     f"-I{inc}", f"-I{c_dir}", "-fsyntax-only", str(c_dir / "app_main.c")],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                )
                self.assertEqual(proc.returncode, 0, f"{prefix} app_main.c ({target_macro}) 语法检查失败:\n{proc.stderr}")


# =============================================================================
# 8. 终极三端真字节流闭环联调测试：
#    STM32U5 真实机器码 (Unicorn) <-> Python ble_bridge.gateway <-> ESP32 C99 DLL
# =============================================================================

class Test08UnicornTriEndLoopback(unittest.TestCase):
    def test_unicorn_stm32_to_gateway_and_c99_loopback(self) -> None:
        fw_path = PROJECT_ROOT / "keypatch" / "out" / "led_prog" / "X3pro_C_v1.22_app_ledprog.bin"
        keypatch_dir = PROJECT_ROOT / "keypatch"
        if not fw_path.is_file():
            self.skipTest(f"未找到已注入补丁固件: {fw_path}")

        try:
            from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
            from unicorn.arm_const import (
                UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                UC_ARM_REG_R6, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
            )
        except ImportError:
            self.skipTest("未安装 unicorn，跳过 STM32U5 机器码三端闭环联调")

        if str(keypatch_dir) not in sys.path:
            sys.path.insert(0, str(keypatch_dir))
        import x3pro_led_prog as lp  # type: ignore

        spec = lp.SPECS["x3pro_c"]
        _, syms = lp.build_patch_plan(spec)
        patched = fw_path.read_bytes()
        self.assertEqual(len(patched), spec.image_size)

        # 1) 初始化 STM32U5 Unicorn 真机环境（完整 Flash + SRAM0/1 + GPIO + 桩区）
        UC_FLASH_BASE = 0x08020000
        UC_FLASH_SIZE = 0x001E0000
        UC_SRAM0_BASE = 0x20000000
        UC_SRAM0_SIZE = 0x00020000
        UC_SRAM1_BASE = 0x20180000
        UC_SRAM1_SIZE = 0x00010000
        UC_GPIO_BASE = 0x42020000
        UC_GPIO_SIZE = 0x00001000
        UC_STUB_BASE = 0x09000000
        UC_STUB_SIZE = 0x00004000
        UC_SENTINEL = 0x09000000
        UC_STACK_TOP = 0x2001F000
        BLE_CTX = 0x200005B4

        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        mu.mem_map(UC_FLASH_BASE, UC_FLASH_SIZE)
        mu.mem_map(UC_SRAM0_BASE, UC_SRAM0_SIZE)
        mu.mem_map(UC_SRAM1_BASE, UC_SRAM1_SIZE)
        mu.mem_map(UC_GPIO_BASE, UC_GPIO_SIZE)
        mu.mem_map(UC_STUB_BASE, UC_STUB_SIZE)
        mu.mem_write(UC_FLASH_BASE, patched)
        mu.mem_write(UC_SENTINEL, b"\xfe\xe7")
        mu.mem_write(lp.GPIOB_IDR, struct.pack("<I", 0xFFFF))
        mu.mem_write(lp.GPIOC_IDR, struct.pack("<I", 0xFFFF))

        uart_tx_log: List[bytes] = []
        rf_queue_log: List[Tuple[int, int, int, int]] = []
        tx2_hw_log: List[bytes] = []

        def engine_hook(uc: Any, addr: int, sz: int, ud: Any) -> None:
            if addr == spec.rf_tx_scheduler:
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            elif addr == spec.hal_uart_transmit:
                assert uc.reg_read(UC_ARM_REG_R0) == spec.huart2
                buf_p = uc.reg_read(UC_ARM_REG_R1)
                ln = uc.reg_read(UC_ARM_REG_R2)
                uart_tx_log.append(bytes(uc.mem_read(buf_p, ln)))
                uc.reg_write(UC_ARM_REG_R0, 0)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            elif addr == spec.rf_queue_frame:
                rf_queue_log.append((
                    uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                    uc.reg_read(UC_ARM_REG_R1) & 0xFF,
                    uc.reg_read(UC_ARM_REG_R2) & 0xFF,
                    uc.reg_read(UC_ARM_REG_R3) & 0xFF,
                ))
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            elif addr == spec.rf_tx2b_hw:
                tx2_hw_log.append(bytes(uc.mem_read(spec.g_rf_txbuf, 2)))
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        mu.hook_add(UC_HOOK_CODE, engine_hook)

        def run_5ms_tick(n: int = 1) -> None:
            for _ in range(n):
                mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
                mu.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
                mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
                mu.emu_start(syms["Hook_Main5msTick"] | 1, UC_SENTINEL, count=20000)

        def inject_raw_x3pro_uart_frame(raw_frame: bytes) -> None:
            """将 ble_bridge.protocols.x3pro_uart 编码出的原始 0xF0 字节帧原样灌入 STM32U5 BLE_Task。"""
            self.assertEqual(raw_frame[0], 0xF0)
            self.assertLessEqual(len(raw_frame), 20)
            cmd = raw_frame[1]
            plen = raw_frame[2]
            self.assertEqual(len(raw_frame), plen + 4)
            ctx = bytearray(0x20)
            ctx[0] = 4
            ctx[1] = cmd
            ctx[3] = plen + 3
            ctx[4] = plen + 3
            ctx[5 : 5 + len(raw_frame)] = raw_frame
            mu.mem_write(BLE_CTX, bytes(ctx))
            mu.reg_write(UC_ARM_REG_R3, cmd)
            mu.reg_write(UC_ARM_REG_R6, BLE_CTX)
            mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
            mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            mu.emu_start(spec.hook_ble_disp | 1, spec.ble_cleanup, count=2000)
            self.assertEqual(mu.reg_read(UC_ARM_REG_PC), spec.ble_cleanup)

        def fire_rf_send2b(cmd: int) -> None:
            mu.mem_write(spec.g_rf_busy, b"\x00")
            mu.reg_write(UC_ARM_REG_R0, cmd)
            mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
            mu.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            mu.emu_start(spec.rf_send2b | 1, UC_SENTINEL, count=2000)

        # 冷启动 1 tick 初始化 EXT_RAM ("X3LP")
        run_5ms_tick(1)
        self.assertEqual(struct.unpack("<I", mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_MAGIC, 4))[0], lp.EXT_RAM_MAGIC)

        # ---------------------------------------------------------------------
        # (a) ble_bridge.protocols.x3pro_uart 生成 0xB0/B1/B2/B3/B4/B5/B6 真字节流
        #     -> 灌入 STM32U5 BLE_Task -> 跑 Hook_Main5msTick -> 截获真实 0xB9 & 0xBA
        # ---------------------------------------------------------------------
        captured_all_tx: List[bytes] = []

        # 批次 1: 0xB0 + 0xB1 (HSI准备) + 0xB2 (hue=256!) + 0xB5 (闪光同步配置) + 0xB6 (状态查询)
        downlink_batch1 = [
            x3pro_uart.B0GlobalConfig(enable=0x07, brand_mask=0x0F, sync_mode=1, fl_mode=1).encode(),
            x3pro_uart.B1RealtimeLightCtrl(brand_mask=0x0F, ch_grp=0x0B, power_on=1, dim=80, cct_100k=0x41, mode=2).encode(),
            x3pro_uart.B2RealtimeHsiFxFlash(hue=256, sat=95, fx_grp=1, fx_sub=2, single_flash_trig=0).encode(),
            x3pro_uart.B5FlashSyncConfig(pulse_ticks=6, peak_dim=100, peak_cct_100k=0x38, base_dim=15, base_cct_100k=0x20, flags=1, sync_gid=0x0A).encode(),
            x3pro_uart.B6QueryStatus(query_type=0).encode(),
        ]
        uart_tx_log.clear()
        for raw in downlink_batch1:
            inject_raw_x3pro_uart_frame(raw)
        run_5ms_tick(1)
        # 期望收到: 2 条 0xBA (B1 + B2) + 1 条 0xB9 (B6)
        self.assertEqual([fr[1] for fr in uart_tx_log], [0xBA, 0xBA, 0xB9])
        captured_all_tx.extend(uart_tx_log)

        # 批次 2: 0xB3 写入 3 步自定义灯光编程 (CCT / HSI hue=256 / FX 1,2) + 0xB4 PLAY
        downlink_batch2 = [
            x3pro_uart.B3TimelineWriteStep(0, 0x0F, 0x0A, 1, 90, 0x1B, 0, 0, 2, 0, 0, 0).encode(),       # Step0: CCT 90% 2700K
            x3pro_uart.B3TimelineWriteStep(1, 0x0F, 0x0A, 2, 85, 0x38, 256, 100, 2, 0, 0, 0).encode(),    # Step1: HSI 85% hue=256 sat=100
            x3pro_uart.B3TimelineWriteStep(2, 0x0F, 0x0A, 3, 100, 0x38, 0, 0, 2, 0, 1, 2).encode(),       # Step2: FX 100% grp=1 sub=2
            x3pro_uart.B4TimelineCtrl(op=x3pro_uart.TimelineOp.PLAY, preset_id=0xFF, loop_cnt=1, total_steps=3).encode(),
        ]
        uart_tx_log.clear()
        for raw in downlink_batch2:
            inject_raw_x3pro_uart_frame(raw)
        run_5ms_tick(8)
        tl_ba_frames = [fr for fr in uart_tx_log if len(fr) >= 4 and fr[0] == 0xF0 and fr[1] == 0xBA]
        self.assertEqual(len(tl_ba_frames), 3, f"期望 3 条 0xBA 步进帧，实得 {len(tl_ba_frames)}")
        self.assertEqual([fr[3] for fr in tl_ba_frames], [0, 1, 2])  # step_idx 0, 1, 2
        captured_all_tx.extend(tl_ba_frames)

        # ---------------------------------------------------------------------
        # (b) 在 Unicorn 调用 STM32U5 RF_Send2B(0x09) 触发快门 -> 截获真实 0xB8
        #     上升沿 (phase=1, 100%@5600K) 与脉宽到期回暗 (phase=0, 15%@3200K)
        # ---------------------------------------------------------------------
        uart_tx_log.clear()
        tx2_hw_log.clear()
        fire_rf_send2b(0x09)
        self.assertEqual(tx2_hw_log, [b"\xd5\x09"])
        run_5ms_tick(1)   # 吐出 0xB8 phase=1
        run_5ms_tick(6)   # 脉宽 6 ticks 到期，吐出 0xB8 phase=0
        self.assertEqual([fr[1] for fr in uart_tx_log], [0xB8, 0xB8])
        self.assertEqual(uart_tx_log[0][4], 1)  # phase=1
        self.assertEqual(uart_tx_log[1][4], 0)  # phase=0
        captured_all_tx.extend(uart_tx_log)

        # 汇总 STM32U5 机器码真实吐出的全部连续串口原始字节流 (8 帧: BA, BA, B9, BA*3, B8*2)
        stm32_raw_wire_stream = b"".join(captured_all_tx)
        self.assertEqual(len(captured_all_tx), 8)

        # ---------------------------------------------------------------------
        # (c) 将 STM32U5 实际吐出的原始字节流原封不动同时喂给:
        #     [消费端 1] Python ble_bridge.gateway (TriBrandTranslator)
        #     [消费端 2] MSVC 编译的 ESP32 C99 DLL (x3pro_bridge_proto.c + brand_ble_encoders.c)
        #     断言三品牌每一条输出帧全部解码通过且 Python 与 C99 逐字节 100% 一致!
        # ---------------------------------------------------------------------
        py_parser = x3pro_uart.X3ProUartParser(role="host")
        py_frames = py_parser.feed(stm32_raw_wire_stream)
        self.assertEqual(len(py_frames), 8)
        self.assertEqual(py_parser.crc_error_count, 0)

        py_translator = gateway.TriBrandTranslator()  # 默认配置与 ESP32 app_main.c 100% 一致

        with tempfile.TemporaryDirectory() as td:
            try:
                lib, cleanup = _compile_and_load_c99_dll(Path(td))
            except RuntimeError as exc:
                if "NO_HOST_C_COMPILER" in str(exc):
                    self.skipTest("主机未检测到 C 编译器，跳过 C99 DLL 三端对拍")
                raise
            try:
                # 初始化 C99 流式解析器与神牛 Mesh 上下文（完全复制 app_main.c 默认参数）
                c_parser = _X3PParserC()
                lib.x3p_uart_parser_init(ctypes.byref(c_parser), 0)  # X3P_ROLE_COPROCESSOR
                c_frames: List[Tuple[int, int, bytes]] = []
                for b in stm32_raw_wire_stream:
                    fr = _X3PFrameC()
                    if lib.x3p_uart_parser_feed_byte(ctypes.byref(c_parser), b, ctypes.byref(fr)):
                        self.assertEqual(fr.is_ack, 0)
                        c_frames.append((fr.cmd, fr.len, bytes(fr.payload[: fr.len])))

                self.assertEqual(len(c_frames), 8)
                self.assertEqual(c_parser.crc_errors, 0)

                c_mesh = _GodoxMeshCtxC()
                lib.godox_mesh_ctx_init(
                    ctypes.byref(c_mesh),
                    py_translator.cfg.godox_net_key,
                    py_translator.cfg.godox_app_key,
                    py_translator.cfg.godox_iv_index,
                    py_translator.cfg.godox_src_addr,
                    py_translator.cfg.godox_dst_addr,
                    py_translator.cfg.godox_ttl,
                )
                c_godox_seq = py_translator.godox_seq
                c_zhiyun_seq = py_translator.zhiyun_seq
                c_zhiyun_last_cct: Optional[int] = None

                out_buf = ctypes.create_string_buffer(64)
                pdus_c = _PduArray4()
                lens_c = _LenArray4()

                def c_pack_godox_proxy_and_adv(app_frame: bytes) -> Tuple[List[bytes], List[bytes]]:
                    nonlocal c_godox_seq
                    cnt = lib.godox_mesh_pack_proxy_pdus(
                        ctypes.byref(c_mesh), app_frame, len(app_frame), c_godox_seq, pdus_c, lens_c, 4
                    )
                    self.assertGreater(cnt, 0)
                    c_godox_seq = (c_godox_seq + cnt) & 0xFFFFFF
                    proxy_list = [bytes(pdus_c[i][: lens_c[i]]) for i in range(cnt)]
                    adv_list = []
                    for pdu in proxy_list:
                        al = lib.godox_mesh_proxy_to_adv_bearer(pdu, len(pdu), out_buf, 64)
                        self.assertGreater(al, 0)
                        adv_list.append(out_buf.raw[:al])
                    return proxy_list, adv_list

                verified_b8 = 0
                verified_b9 = 0
                verified_ba = 0
                verified_hue256_sis = 0

                for py_fr, (c_cmd, c_len, c_pay) in zip(py_frames, c_frames):
                    self.assertEqual(py_fr.cmd, c_cmd)
                    self.assertEqual(py_fr.payload, c_pay)
                    py_obj = x3pro_uart.decode_ext_payload(py_fr)

                    if c_cmd == 0xB9:
                        verified_b9 += 1
                        assert isinstance(py_obj, x3pro_uart.B9TelemetryStatus)
                        c_st = _X3PTelemetryC()
                        self.assertTrue(lib.x3p_decode_b9_telemetry(c_pay, c_len, ctypes.byref(c_st)))
                        self.assertEqual(
                            (c_st.ver_code, c_st.enable, c_st.brand_mask, c_st.sync_mode, c_st.tl_state,
                             c_st.preset_id, c_st.cur_step, c_st.total_steps, c_st.fl_mode, c_st.focus_grp,
                             c_st.fire_count, c_st.tx_seq),
                            (py_obj.ver_code, py_obj.enable, py_obj.brand_mask, py_obj.sync_mode, py_obj.tl_state,
                             py_obj.preset_id, py_obj.cur_step, py_obj.total_steps, py_obj.fl_mode, py_obj.focus_grp,
                             py_obj.fire_count, py_obj.tx_seq),
                        )
                        self.assertEqual(c_st.ver_code, int(x3pro_uart.X3ProVerCode.X3PRO_C))
                        self.assertEqual(c_st.fl_mode, 1)

                    elif c_cmd == 0xB8:
                        verified_b8 += 1
                        assert isinstance(py_obj, x3pro_uart.B8EventFlashPulse)
                        c_evt = _X3PEvtFlashPulseC()
                        self.assertTrue(lib.x3p_decode_b8_flash_pulse(c_pay, c_len, ctypes.byref(c_evt)))
                        self.assertEqual(
                            (c_evt.fire_cmd, c_evt.phase, c_evt.brand_mask, c_evt.gid, c_evt.dim,
                             c_evt.cct_100k, c_evt.pulse_ticks, c_evt.mode),
                            (py_obj.fire_cmd, py_obj.phase, py_obj.brand_mask, py_obj.gid, py_obj.dim,
                             py_obj.cct_100k, py_obj.pulse_ticks, py_obj.mode),
                        )

                        py_pkts = py_translator.translate_flash_pulse(py_obj)
                        py_by_key = {(p.brand, p.transport): p.raw_frames for p in py_pkts}

                        kelvin = c_evt.cct_100k * 100 if c_evt.cct_100k >= 0x12 else 5600
                        rising = c_evt.phase == 1

                        # 1) 神牛 BLE Mesh (Proxy + ADV 0x2A)
                        if rising:
                            n = lib.godox_encode_fx_v3_flash(c_evt.dim, 0, 100, 2, 1, 0, kelvin // 100, 50, out_buf, 64)
                        else:
                            n = lib.godox_encode_cct(c_evt.dim, 0, kelvin, 0, False, 0, out_buf, 64)
                        c_g_app = out_buf.raw[:n]
                        c_proxy, c_adv = c_pack_godox_proxy_and_adv(c_g_app)
                        self.assertEqual(c_proxy, py_by_key[("godox_mesh", "MESH_PROXY_0x2ADD")])
                        self.assertEqual(c_adv, py_by_key[("godox_mesh", "MESH_ADV_0x2A")])
                        # 反向解密 ADV Bearer 核验应用层载荷
                        dec_adv = godox_mesh.mesh_reassemble_and_decrypt_adv_pdus(
                            c_adv, py_translator.cfg.godox_net_key, py_translator.cfg.godox_app_key, 0
                        )
                        self.assertEqual(dec_adv.access_payload, godox_mesh.godox_wrap_access_payload(c_g_app))

                        # 2) 智云 ZYBL (0xFEE9)
                        c_zy_frames: List[bytes] = []
                        zk = max(2500, min(10000, kelvin))
                        if (rising or c_evt.dim > 0) and c_zhiyun_last_cct != zk:
                            n = lib.zybl_encode_cct(zk, c_zhiyun_seq, 0x0000, 0x01, out_buf, 64)
                            c_zhiyun_seq = (c_zhiyun_seq + 1) & 0xFFFF
                            c_zy_frames.append(out_buf.raw[:n])
                            c_zhiyun_last_cct = zk
                        n = lib.zybl_encode_brightness(float(c_evt.dim), c_zhiyun_seq, 0x0000, 0x01, out_buf, 64)
                        c_zhiyun_seq = (c_zhiyun_seq + 1) & 0xFFFF
                        c_zy_frames.append(out_buf.raw[:n])
                        self.assertEqual(c_zy_frames, py_by_key[("zhiyun_zybl", "GATT_0xFEE9")])
                        for zf in c_zy_frames:
                            zhiyun_zybl.ZhiyunFrame.decode(zf)

                        # 3) 斯丹德 SIS (0xA002 / 0xC304)
                        sk = max(2500, min(9900, kelvin))
                        n = lib.sis_encode_cct(c_evt.dim, sk, 0, False, out_buf, 64)
                        c_sis_frame = out_buf.raw[:n]
                        self.assertEqual([c_sis_frame], py_by_key[("sidande_sis", "GATT_0xC304")])
                        u_sis = sidande_sis.sis_unpack_frame(c_sis_frame)
                        st_sis = sidande_sis.decode_light_state_payload(u_sis.payload)
                        self.assertEqual(st_sis["brightness"], c_evt.dim)
                        self.assertEqual(st_sis["color_temperature"], sk)

                    elif c_cmd == 0xBA:
                        verified_ba += 1
                        assert isinstance(py_obj, x3pro_uart.BAEventTimelineDrive)
                        c_evt = _X3PEvtTimelineDriveC()
                        self.assertTrue(lib.x3p_decode_ba_timeline_drive(c_pay, c_len, ctypes.byref(c_evt)))
                        self.assertEqual(
                            (c_evt.step_idx, c_evt.brand_mask, c_evt.gid, c_evt.mode, c_evt.dim,
                             c_evt.cct_100k, c_evt.hue, c_evt.sat, c_evt.fx_grp, c_evt.fx_sub, c_evt.flags),
                            (py_obj.step_idx, py_obj.brand_mask, py_obj.gid, py_obj.mode, py_obj.dim,
                             py_obj.cct_100k, py_obj.hue, py_obj.sat, py_obj.fx_grp, py_obj.fx_sub, py_obj.flags),
                        )

                        py_pkts = py_translator.translate_drive_event(py_obj)
                        py_by_key = {(p.brand, p.transport): p.raw_frames for p in py_pkts}

                        kelvin = c_evt.cct_100k * 100 if c_evt.cct_100k >= 0x12 else 5600

                        # 1) 神牛 BLE Mesh
                        if c_evt.mode == 0 or c_evt.dim == 0:
                            n = lib.godox_encode_power(False, out_buf, 64)
                        elif c_evt.mode == 1:
                            n = lib.godox_encode_cct(c_evt.dim, 0, kelvin, 0, False, 0, out_buf, 64)
                        elif c_evt.mode == 2:
                            n = lib.godox_encode_hsi(c_evt.dim, 0, c_evt.hue, c_evt.sat, 0, out_buf, 64)
                        else:
                            spd = min(100, max(1, c_evt.fx_sub * 10 if c_evt.fx_sub else 50))
                            n = lib.godox_encode_fx_v3_flash(c_evt.dim, 0, spd, 0, 1, 0, kelvin // 100, 50, out_buf, 64)
                        c_g_app = out_buf.raw[:n]
                        c_proxy, c_adv = c_pack_godox_proxy_and_adv(c_g_app)
                        self.assertEqual(c_proxy, py_by_key[("godox_mesh", "MESH_PROXY_0x2ADD")])
                        self.assertEqual(c_adv, py_by_key[("godox_mesh", "MESH_ADV_0x2A")])
                        dec_adv = godox_mesh.mesh_reassemble_and_decrypt_adv_pdus(
                            c_adv, py_translator.cfg.godox_net_key, py_translator.cfg.godox_app_key, 0
                        )
                        self.assertEqual(dec_adv.access_payload, godox_mesh.godox_wrap_access_payload(c_g_app))

                        # 2) 智云 ZYBL
                        c_zy_frames = []
                        if c_evt.mode == 0 or c_evt.dim == 0:
                            n = lib.zybl_encode_brightness(0.0, c_zhiyun_seq, 0x0000, 0x01, out_buf, 64)
                            c_zhiyun_seq = (c_zhiyun_seq + 1) & 0xFFFF
                            c_zy_frames.append(out_buf.raw[:n])
                        elif c_evt.mode == 1:
                            zk = max(2500, min(10000, kelvin))
                            n = lib.zybl_encode_cct(zk, c_zhiyun_seq, 0x0000, 0x01, out_buf, 64)
                            c_zhiyun_seq = (c_zhiyun_seq + 1) & 0xFFFF
                            c_zy_frames.append(out_buf.raw[:n])
                            n = lib.zybl_encode_brightness(float(c_evt.dim), c_zhiyun_seq, 0x0000, 0x01, out_buf, 64)
                            c_zhiyun_seq = (c_zhiyun_seq + 1) & 0xFFFF
                            c_zy_frames.append(out_buf.raw[:n])
                            c_zhiyun_last_cct = zk
                        elif c_evt.mode == 2:
                            n = lib.zybl_encode_hsi(float(c_evt.hue), float(c_evt.sat), c_evt.dim, c_zhiyun_seq, 0x0000, 0x01, out_buf, 64)
                            c_zhiyun_seq = (c_zhiyun_seq + 1) & 0xFFFF
                            c_zy_frames.append(out_buf.raw[:n])
                        else:
                            n = lib.zybl_encode_frame(0x0A01, c_zhiyun_seq, b"\x00", 1, out_buf, 64)
                            c_zhiyun_seq = (c_zhiyun_seq + 1) & 0xFFFF
                            c_zy_frames.append(out_buf.raw[:n])
                        self.assertEqual(c_zy_frames, py_by_key[("zhiyun_zybl", "GATT_0xFEE9")])
                        for zf in c_zy_frames:
                            zhiyun_zybl.ZhiyunFrame.decode(zf)

                        # 3) 斯丹德 SIS
                        sk = max(2500, min(9900, kelvin))
                        if c_evt.mode == 0 or c_evt.dim == 0:
                            n = lib.sis_encode_cct(0, sk, 0, False, out_buf, 64)
                        elif c_evt.mode == 1:
                            n = lib.sis_encode_cct(c_evt.dim, sk, 0, False, out_buf, 64)
                        elif c_evt.mode == 2:
                            n = lib.sis_encode_hsi(c_evt.dim, c_evt.hue, c_evt.sat, False, out_buf, 64)
                        else:
                            grp = max(1, min(9, c_evt.fx_grp or 1))
                            sub = max(1, min(4, c_evt.fx_sub or 1))
                            n = lib.sis_encode_fx(c_evt.dim, grp, sub, False, out_buf, 64)
                        c_sis_frame = out_buf.raw[:n]
                        self.assertEqual([c_sis_frame], py_by_key[("sidande_sis", "GATT_0xC304")])
                        u_sis = sidande_sis.sis_unpack_frame(c_sis_frame)
                        st_sis = sidande_sis.decode_light_state_payload(u_sis.payload)
                        if c_evt.mode == 2 and c_evt.hue == 256:
                            self.assertEqual(st_sis["color_hue"], 256)
                            verified_hue256_sis += 1

                self.assertEqual((verified_b8, verified_b9, verified_ba), (2, 1, 5))
                self.assertEqual(verified_hue256_sis, 2)  # B2 实时 HSI + Step1 时间轴 HSI 两次 hue=256 修复全覆盖！
            finally:
                cleanup()


# =============================================================================
# 9. 爱图仕 / Amaran Pano 60c Telink BLE SIG Mesh 协议、amaran.db 导入与 C99 对拍
# =============================================================================

class Test09AmaranMeshPano60cAndC99CrossCheck(unittest.TestCase):
    def test_telink_0x26_commands_and_decode_roundtrip(self) -> None:
        # 1) 状态查询 & 开关
        st_req = amaran_mesh.amaran_cmd_status_request()
        self.assertEqual(len(st_req), 10)
        self.assertEqual(st_req.hex(), "0e00000000000000000e")

        pwr_on = amaran_mesh.amaran_cmd_power(True)
        pwr_off = amaran_mesh.amaran_cmd_power(False)
        self.assertEqual(pwr_on.hex(), "8d00000000000000018c")
        self.assertEqual(pwr_off.hex(), "8c00000000000000008c")
        self.assertTrue(amaran_mesh.amaran_decode_status(pwr_on).on)
        self.assertFalse(amaran_mesh.amaran_decode_status(pwr_off).on)

        # 2) 纯亮度 0..1000 (0.1% 精度)
        for pct, raw_v in [(0.0, 0), (33.3, 333), (50.0, 500), (100.0, 1000)]:
            p = amaran_mesh.amaran_cmd_brightness(pct)
            self.assertEqual(len(p), 10)
            self.assertEqual(p[0], amaran_mesh.amaran_checksum(p))
            dec = amaran_mesh.amaran_decode_status(p)
            self.assertIsNotNone(dec)
            assert dec is not None
            self.assertEqual(dec.intensity, raw_v)
            self.assertEqual(dec.command_type, 0x0F)

        # 3) CCT + G/M 覆盖 Pano 60c 原生 2300K..10000K 及高位扩展 >10000K (12000K/20000K)
        cct_cases = [
            (0.0, 2300, 0),
            (50.0, 3200, -10),
            (75.5, 5600, 0),
            (100.0, 10000, 10),
            (80.0, 12000, -5),
            (60.0, 20000, 5),
        ]
        for pct, kelvin, gm in cct_cases:
            p = amaran_mesh.amaran_cmd_cct(pct, kelvin, gm=gm)
            self.assertEqual(len(p), 10)
            self.assertEqual(p[0], amaran_mesh.amaran_checksum(p))
            dec = amaran_mesh.amaran_decode_status(p)
            self.assertIsNotNone(dec)
            assert dec is not None
            self.assertFalse(dec.is_hsi)
            self.assertEqual(dec.intensity, amaran_mesh.amaran_pct_to_intensity(pct))
            self.assertEqual(dec.cct_kelvin, kelvin)
            self.assertEqual(dec.gm, gm)

        # 4) HSI 全彩（含 hue=240 / 256 / 360 边界）
        hsi_cases = [
            (0.0, 0, 0),
            (80.0, 240, 100),
            (25.5, 256, 75),
            (100.0, 360, 100),
        ]
        for pct, hue, sat in hsi_cases:
            p = amaran_mesh.amaran_cmd_hsi(pct, hue, sat)
            self.assertEqual(len(p), 10)
            self.assertEqual(p[0], amaran_mesh.amaran_checksum(p))
            dec = amaran_mesh.amaran_decode_status(p)
            self.assertIsNotNone(dec)
            assert dec is not None
            self.assertTrue(dec.is_hsi)
            self.assertEqual(dec.intensity, amaran_mesh.amaran_pct_to_intensity(pct))
            self.assertEqual(dec.hue, hue)
            self.assertEqual(dec.sat, sat)

    def test_proxy_pdu_adv_bearer_4b_mic_handshake_and_beacon_iv(self) -> None:
        net_key = amaran_mesh.AMARAN_DEMO_NET_KEY
        app_key = amaran_mesh.AMARAN_DEMO_APP_KEY
        iv_index = 0x0000002A

        for seq, payload in [
            (1, amaran_mesh.amaran_cmd_cct(80.0, 5600, gm=2)),
            (2, amaran_mesh.amaran_cmd_hsi(65.0, 240, 95)),
            (3, amaran_mesh.amaran_cmd_brightness(100.0)),
            (4, amaran_mesh.amaran_cmd_power(False)),
        ]:
            proxy = amaran_mesh.amaran_pack_proxy_pdu(payload, net_key, app_key, iv_index, seq, dst=0xC000)
            adv = amaran_mesh.amaran_pack_adv_bearer_pdu(payload, net_key, app_key, iv_index, seq, dst=0xC000)
            self.assertEqual(len(proxy), 30)
            self.assertEqual(len(adv), 31)
            self.assertEqual(adv[0], 30)
            self.assertEqual(adv[1], 0x2A)
            self.assertEqual(adv[2:], proxy[1:])

            dec, inner = amaran_mesh.amaran_decrypt_proxy_pdu(proxy, net_key, app_key, iv_index)
            self.assertEqual(inner, payload)
            self.assertEqual(dec.src, amaran_mesh.AMARAN_LOCAL_SRC)
            self.assertEqual(dec.dst, 0xC000)
            self.assertEqual(dec.seq, seq)

        # Telink 4-byte MIC Proxy Config 握手 (Set Filter Whitelist + Add Addresses [0x0001])
        hs = amaran_mesh.amaran_build_proxy_handshake_pdus(net_key, iv_index, seq_start=10)
        self.assertEqual(len(hs), 2)
        self.assertEqual(hs[0][0], 0x02)
        self.assertEqual(len(hs[0]), 16)  # 1(ProxyHdr)+7(NetHdr)+4(Plain)+4(MIC)
        self.assertEqual(hs[1][0], 0x02)
        self.assertEqual(len(hs[1]), 17)  # 1(ProxyHdr)+7(NetHdr)+5(Plain)+4(MIC)

        # Secure Network Beacon IV Index 解析
        beacon = bytearray(23)
        beacon[0] = 0x01  # Proxy Type = Mesh Beacon
        beacon[1] = 0x01  # Secure Network Beacon
        beacon[11:15] = iv_index.to_bytes(4, "big")
        self.assertEqual(amaran_mesh.amaran_parse_iv_index_from_proxy(bytes(beacon)), iv_index)
        self.assertIsNone(amaran_mesh.amaran_parse_iv_index_from_proxy(b"\x00" * 23))
        self.assertIsNone(amaran_mesh.amaran_parse_iv_index_from_proxy(bytes(beacon[:22])))

        # BLE 广播名识别
        for yes_name in ("amaran Pano 60c", "Pano 120c", "amaran 150c", "Aputure MC Pro", "SLCK-9A2B"):
            self.assertTrue(amaran_mesh.is_amaran_adv_name(yes_name))
        for no_name in ("", "Godox UL60Bi", "GD_LED_001", "PL103", "SIS-RGB", "Nor_Photo"):
            self.assertFalse(amaran_mesh.is_amaran_adv_name(no_name))

    def test_amaran_db_sqlite_importer(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "amaran.db"
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("CREATE TABLE mesh (net_key TEXT, app_key TEXT)")
                conn.execute("CREATE TABLE fixtures (mac_address TEXT, node_address INTEGER, name TEXT)")
                conn.execute(
                    "INSERT INTO mesh VALUES (?, ?)",
                    (amaran_mesh.AMARAN_DEMO_NET_KEY.hex(), amaran_mesh.AMARAN_DEMO_APP_KEY.hex()),
                )
                conn.execute("INSERT INTO fixtures VALUES (?, ?, ?)", ("AA:BB:CC:DD:EE:01", 1, "Controller"))
                conn.execute("INSERT INTO fixtures VALUES (?, ?, ?)", ("AA:BB:CC:DD:EE:60", 2, "amaran Pano 60c"))
                conn.execute("INSERT INTO fixtures VALUES (?, ?, ?)", ("AA:BB:CC:DD:EE:61", 5, "amaran 150c"))
                conn.commit()
            finally:
                conn.close()

            loaded = amaran_mesh.load_amaran_db(db_path)
            self.assertEqual(loaded["net_key"].lower(), amaran_mesh.AMARAN_DEMO_NET_KEY.hex())
            self.assertEqual(loaded["app_key"].lower(), amaran_mesh.AMARAN_DEMO_APP_KEY.hex())
            self.assertEqual(len(loaded["lights"]), 2)
            self.assertEqual(loaded["lights"][0]["name"], "amaran Pano 60c")
            self.assertEqual(loaded["lights"][0]["mesh_addr"], 2)
            self.assertEqual(loaded["lights"][0]["mesh_addr_hex"], "0x0002")
            self.assertEqual(loaded["lights"][1]["mesh_addr"], 5)

    def test_gateway_translator_amaran_mesh_fanout(self) -> None:
        tr = gateway.TriBrandTranslator(gateway.TriBrandConfig())
        # 1) 快门脉冲 (0xB8) 触发 Pano 60c（同时输出 Proxy 0x2ADD 与 ADV 0x2A 两条通道）
        b8_fire = x3pro_uart.B8EventFlashPulse(0x09, 1, int(x3pro_uart.BrandMask.AMARAN_MESH), 0x0A, 100, 0x38, 12, 1)
        pkts = tr.translate_flash_pulse(b8_fire)
        self.assertEqual(len(pkts), 2)
        by_tr = {p.transport: p for p in pkts}
        self.assertEqual(set(by_tr.keys()), {"MESH_PROXY_0x2ADD", "MESH_ADV_0x2A"})
        self.assertEqual(by_tr["MESH_PROXY_0x2ADD"].brand, "amaran_mesh")
        dec, inner = amaran_mesh.amaran_decrypt_proxy_pdu(
            by_tr["MESH_PROXY_0x2ADD"].raw_frames[0], tr.cfg.amaran_net_key, tr.cfg.amaran_app_key, tr.cfg.amaran_iv_index
        )
        st = amaran_mesh.amaran_decode_status(inner)
        self.assertIsNotNone(st)
        assert st is not None
        self.assertEqual(st.intensity, 1000)

        # 2) 时间轴 / 实时控制 (0xBA): CCT / HSI / OFF
        for mode, dim, cct_100k, hue, sat, expect_cmd in [
            (1, 70, 0x38, 0, 0, 0x02),
            (2, 85, 0x38, 240, 100, 0x01),
            (0, 0, 0x38, 0, 0, 0x0C),
        ]:
            ba = x3pro_uart.BAEventTimelineDrive(0, int(x3pro_uart.BrandMask.AMARAN_MESH), 0x0A, mode, dim, cct_100k, hue, sat, 0, 0, 0)
            dpkts = tr.translate_drive_event(ba)
            self.assertEqual(len(dpkts), 2)
            proxy_pkt = next(p for p in dpkts if p.transport == "MESH_PROXY_0x2ADD")
            _, inner_ba = amaran_mesh.amaran_decrypt_proxy_pdu(
                proxy_pkt.raw_frames[0], tr.cfg.amaran_net_key, tr.cfg.amaran_app_key, tr.cfg.amaran_iv_index
            )
            st_ba = amaran_mesh.amaran_decode_status(inner_ba)
            self.assertIsNotNone(st_ba)
            assert st_ba is not None
            self.assertEqual(st_ba.command_type, expect_cmd)

    def test_python_vs_c99_dll_byte_exact_match_and_dual_esp32_sync(self) -> None:
        # 先验证 core_esp32c3_dongle 与 esp32_coprocessor 共享协议编码源码 100% 字节一致
        for fname in ("x3pro_bridge_proto.h", "brand_ble_encoders.h", "brand_ble_encoders.c"):
            p1 = BRIDGE_ROOT / "core_esp32c3_dongle" / "main" / fname
            p2 = BRIDGE_ROOT / "esp32_coprocessor" / "main" / fname
            self.assertEqual(p1.read_bytes(), p2.read_bytes(), f"{fname} 两端未同步")

        with tempfile.TemporaryDirectory() as td:
            try:
                lib, cleanup = _compile_and_load_c99_dll(Path(td))
            except RuntimeError as exc:
                if "NO_HOST_C_COMPILER" in str(exc):
                    self.skipTest("主机未检测到 C 编译器，跳过 Amaran C99 对拍")
                raise
            try:
                buf = ctypes.create_string_buffer(64)

                # 1) 10B Telink 载荷全量逐字节对拍
                n = lib.amaran_encode_status_req(buf, 64)
                self.assertEqual(buf.raw[:n], amaran_mesh.amaran_cmd_status_request())

                for on in (True, False):
                    n = lib.amaran_encode_power(on, buf, 64)
                    self.assertEqual(buf.raw[:n], amaran_mesh.amaran_cmd_power(on))

                for raw_v in (0, 1, 333, 500, 1000):
                    n = lib.amaran_encode_brightness(raw_v, buf, 64)
                    self.assertEqual(buf.raw[:n], amaran_mesh.amaran_cmd_brightness(0.0, raw_intensity=raw_v))

                for raw_v, kelvin, gm in [
                    (0, 2300, 0),
                    (500, 3200, -10),
                    (755, 5600, 0),
                    (1000, 10000, 10),
                    (800, 12000, -5),
                    (600, 20000, 5),
                ]:
                    n = lib.amaran_encode_cct(raw_v, kelvin, gm, buf, 64)
                    self.assertEqual(buf.raw[:n], amaran_mesh.amaran_cmd_cct(0.0, kelvin, gm=gm, raw_intensity=raw_v))

                for raw_v, hue, sat in [(0, 0, 0), (800, 240, 100), (255, 256, 75), (1000, 360, 100)]:
                    n = lib.amaran_encode_hsi(raw_v, hue, sat, buf, 64)
                    self.assertEqual(buf.raw[:n], amaran_mesh.amaran_cmd_hsi(0.0, hue, sat, raw_intensity=raw_v))

                # 2) AES-CCM 加密 SIG Mesh Proxy PDU + ADV Bearer + Telink 4B-MIC Proxy Config 对拍
                c_mesh = _GodoxMeshCtxC()
                net_key = amaran_mesh.AMARAN_DEMO_NET_KEY
                app_key = amaran_mesh.AMARAN_DEMO_APP_KEY
                iv_index = 0x0000002A
                lib.godox_mesh_ctx_init(
                    ctypes.byref(c_mesh), net_key, app_key, iv_index,
                    amaran_mesh.AMARAN_LOCAL_SRC, amaran_mesh.AMARAN_GROUP_ALL, amaran_mesh.AMARAN_DEFAULT_TTL,
                )

                for seq, telink10 in [
                    (1, amaran_mesh.amaran_cmd_cct(80.0, 5600, gm=3)),
                    (2, amaran_mesh.amaran_cmd_hsi(65.0, 240, 95)),
                    (3, amaran_mesh.amaran_cmd_brightness(100.0)),
                ]:
                    n = lib.amaran_mesh_pack_proxy_pdu(ctypes.byref(c_mesh), telink10, seq, buf, 64)
                    c_proxy = buf.raw[:n]
                    py_proxy = amaran_mesh.amaran_pack_proxy_pdu(telink10, net_key, app_key, iv_index, seq)
                    self.assertEqual(c_proxy, py_proxy)

                    adv_buf = ctypes.create_string_buffer(64)
                    an = lib.godox_mesh_proxy_to_adv_bearer(c_proxy, len(c_proxy), adv_buf, 64)
                    self.assertEqual(adv_buf.raw[:an], amaran_mesh.amaran_pack_adv_bearer_pdu(telink10, net_key, app_key, iv_index, seq))

                # Telink 4B-MIC Proxy Config Handshake 逐字节对拍
                py_hs = amaran_mesh.amaran_build_proxy_handshake_pdus(net_key, iv_index, seq_start=10)
                n1 = lib.amaran_mesh_pack_proxy_config_pdu(ctypes.byref(c_mesh), 0x00, b"\x00", 1, 10, buf, 64)
                self.assertEqual(buf.raw[:n1], py_hs[0])
                n2 = lib.amaran_mesh_pack_proxy_config_pdu(ctypes.byref(c_mesh), 0x01, b"\x00\x01", 2, 11, buf, 64)
                self.assertEqual(buf.raw[:n2], py_hs[1])
            finally:
                cleanup()


# =============================================================================
# 10. 影器 INKEE Gold Crow (GC30/GC60/GC150/GCA) BLE 广播协议与 C99 逐字节对拍
# =============================================================================

class TestInkeeGoldCrowProtocol(unittest.TestCase):
    def test_inkee_commands_roundtrip_and_gcsync_byte_vectors(self) -> None:
        u3 = b"\x12\x34\x56"
        # Pair 0x10 (uuid=FF FF FF, group=0xFE, data=[u0,u1,u2,gid,0])
        pair_mfr = inkee_gc.encode_pair(u3, group_id=3, seq=7)
        self.assertEqual(pair_mfr, bytes.fromhex("7F6D3F65 07 05 FFFFFF FE 10 123456 03 00"))
        pair_ad = inkee_gc.pack_ble_adv_pdu(pair_mfr)
        self.assertEqual(len(pair_ad), 20)
        self.assertEqual(pair_ad[:4], b"\x13\xFF\x4E\x00")
        dec_p = inkee_gc.decode_frame(pair_ad)
        self.assertEqual(dec_p.cmd, inkee_gc.CMD_PAIR)
        self.assertEqual(dec_p.group_id, 0xFE)
        self.assertEqual(dec_p.data, b"\x12\x34\x56\x03\x00")

        # Unpair 0x11
        unpair_ad = inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_unpair(u3, group_id=3, seq=8))
        self.assertEqual(inkee_gc.decode_frame(unpair_ad).cmd, inkee_gc.CMD_UNPAIR)

        # Power ON 0x41 / OFF 0x42
        on_ad = inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_power(True, uuid=u3, group_id=1, seq=1))
        off_ad = inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_power(False, uuid=u3, group_id=1, seq=2))
        self.assertEqual(on_ad, bytes.fromhex("13FF4E00 7F6D3F65 01 05 123456 01 41 0001010000"))
        self.assertEqual(off_ad, bytes.fromhex("13FF4E00 7F6D3F65 02 05 123456 01 42 0001010000"))

        # Brightness 0x43 (0..100 & 150% turbo)
        for bri in (0, 50, 100, 150):
            ad = inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_brightness(bri, uuid=u3, group_id=2, seq=10))
            d = inkee_gc.decode_frame(ad)
            self.assertEqual(d.cmd, inkee_gc.CMD_BRIGHTNESS)
            self.assertEqual(d.brightness, bri)
            self.assertEqual(d.data, bytes([0x00, 0x01, 0x00, bri, 0x00]))

        # CCT 0x46: exact GCSync ARM64 formula (kelvin - 2700) // 38
        for k, exp_step in [(2700, 0), (4600, 50), (5600, 76), (6500, 100)]:
            ad = inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_cct(k, uuid=u3, group_id=1, seq=11))
            d = inkee_gc.decode_frame(ad)
            self.assertEqual(d.cmd, inkee_gc.CMD_CCT)
            self.assertEqual(d.cct_step, exp_step)
            self.assertEqual(d.data, bytes([0x00, 0x01, exp_step, 0x00, 0x00]))

        # HSI 0x4A: hue > 255 split into d0=(hue>>8), d1=0x01, d2=(hue&0xFF)
        hsi_ad = inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_hsi(300, 85, 90, uuid=u3, group_id=1, seq=12))
        d_hsi = inkee_gc.decode_frame(hsi_ad)
        self.assertEqual(d_hsi.cmd, inkee_gc.CMD_HSI)
        self.assertEqual(d_hsi.hsi, (300, 85, 90))
        self.assertEqual(d_hsi.data, bytes([0x01, 0x01, 0x2C, 85, 90]))

        # FX 0xA0 (id<=12) / 0xB0 (id>12)
        fx_lo = inkee_gc.decode_frame(inkee_gc.encode_fx(5, 60, 80, seq=13))
        fx_hi = inkee_gc.decode_frame(inkee_gc.encode_fx(15, 40, 70, param=0x234, seq=14))
        self.assertEqual(fx_lo.cmd, inkee_gc.CMD_FX_LOW)
        self.assertEqual(fx_lo.data, bytes([0x00, 0x03, 5, 60, 80]))
        self.assertEqual(fx_hi.cmd, inkee_gc.CMD_FX_HIGH)
        self.assertEqual(fx_hi.data, bytes([0x34, 0x24, 15, 40, 70]))

        # Turbo 0xA1 & Adv name recognition
        self.assertEqual(inkee_gc.decode_frame(inkee_gc.encode_turbo(True, seq=15)).data[2], 1)
        for yes_n in ("INKEE GC60", "Gold Crow GC150", "GCA30C", "CC700"):
            self.assertTrue(inkee_gc.is_inkee_adv_name(yes_n))
        self.assertFalse(inkee_gc.is_inkee_adv_name("Godox UL60Bi"))

    def test_gateway_translator_inkee_gc_fanout(self) -> None:
        tr = gateway.TriBrandTranslator(gateway.TriBrandConfig())
        ev_fire = x3pro_uart.B8EventFlashPulse(
            0x52, 1, int(x3pro_uart.BrandMask.INKEE_GC),
            0x0A, 100, 56, 20, 1,
        )
        pkts = tr.translate_flash_pulse(ev_fire)
        self.assertEqual(len(pkts), 1)
        self.assertEqual(pkts[0].brand, "inkee_gc")
        self.assertEqual(pkts[0].transport, "BLE_ADV_0xFF_004E")
        self.assertEqual(len(pkts[0].raw_frames), 2)
        self.assertEqual(inkee_gc.decode_frame(pkts[0].raw_frames[0]).cmd, inkee_gc.CMD_CCT)
        self.assertEqual(inkee_gc.decode_frame(pkts[0].raw_frames[1]).brightness, 100)

        ev_ba = x3pro_uart.BAEventTimelineDrive(
            0, int(x3pro_uart.BrandMask.INKEE_GC), 0x0A, int(x3pro_uart.LightMode.HSI),
            80, 56, 300, 90, 0, 0, 1,
        )
        pkts_ba = tr.translate_drive_event(ev_ba)
        self.assertEqual(len(pkts_ba), 1)
        self.assertEqual(inkee_gc.decode_frame(pkts_ba[0].raw_frames[-1]).hsi, (300, 90, 80))

    def test_python_vs_c99_inkee_byte_exact_match(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lib, cleanup = _compile_and_load_c99_dll(Path(td))
            try:
                buf = ctypes.create_string_buffer(64)
                u3 = b"\xAB\xCD\xEF"

                n = lib.inkee_encode_pair(u3, 2, 5, buf, 64)
                self.assertEqual(buf.raw[:n], inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_pair(u3, 2, seq=5)))

                n = lib.inkee_encode_unpair(u3, 2, 6, buf, 64)
                self.assertEqual(buf.raw[:n], inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_unpair(u3, 2, seq=6)))

                for on in (True, False):
                    n = lib.inkee_encode_power(on, u3, 1, 7, buf, 64)
                    self.assertEqual(buf.raw[:n], inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_power(on, uuid=u3, group_id=1, seq=7)))

                for bri in (0, 50, 100, 150, 200):
                    n = lib.inkee_encode_brightness(bri, u3, 1, 8, buf, 64)
                    self.assertEqual(buf.raw[:n], inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_brightness(bri, uuid=u3, group_id=1, seq=8)))

                for kelvin in (2000, 2700, 4600, 5600, 6500, 8000):
                    n = lib.inkee_encode_cct(kelvin, u3, 1, 9, buf, 64)
                    self.assertEqual(buf.raw[:n], inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_cct(kelvin, uuid=u3, group_id=1, seq=9)))

                for hue, sat, val in [(0, 0, 0), (240, 100, 80), (300, 85, 90), (360, 100, 100)]:
                    n = lib.inkee_encode_hsi(hue, sat, val, u3, 1, 10, buf, 64)
                    self.assertEqual(buf.raw[:n], inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_hsi(hue, sat, val, uuid=u3, group_id=1, seq=10)))

                for fid in (1, 12, 13, 20):
                    n = lib.inkee_encode_fx(fid, 60, 80, u3, 1, 11, buf, 64)
                    self.assertEqual(buf.raw[:n], inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_fx(fid, 60, 80, uuid=u3, group_id=1, seq=11)))

                n = lib.inkee_encode_turbo(True, u3, 1, 12, buf, 64)
                self.assertEqual(buf.raw[:n], inkee_gc.pack_ble_adv_pdu(inkee_gc.encode_turbo(True, uuid=u3, group_id=1, seq=12)))
            finally:
                cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
