# -*- coding: utf-8 -*-
"""Godox V860III-C V1.3（Canon 卡口）—— 私有密钥、光控屏蔽、16 分组与全模式 1/1024..1.1/1 补丁模块。

基于 `families.cm0_speedlite` 通用 Cortex-M0 点阵屏机顶闪光灯引擎：
- 完整保留 C.Fn #8 原版 `LIGHT`（12sec / OFF / ON）全部背光与无线同步行为，绝不占用；
- 独立新增 C.Fn 项 #12 `KEY`（第 4 页第 1 行，RAM `0x20001096`，0=OFF / 1=ON / 2=ON+AR 抗重放）；
- 独立新增 C.Fn 项 #13 `NO-OPT`（第 4 页第 2 行，RAM `0x20001097`，0=OFF / 1=ON 屏蔽 S1/S2 光控）；
- C.Fn 顶栏版本号标识更新为 `Ver 9.1.2`；
- 从机 RX 扩展 16 分组（A..F = 0x0A..0x0F, 0..9 = 0x00..0x09, ALL = 0x50，Flash +0x0F 持久化）；
- 全模式（机顶 M / 2.4G 从机 RX / 光控 S1-S2 / 主控 TX / ALL / RPT）支持 `1/1024 .. 1/1 .. 1.1/1`。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import cm0_speedlite as _fam  # noqa: E402

SPEC = {
    "id": "v860iiic",
    "model": "V860III-C",
    "mount": "Canon",
    "firmware_version": "V9.1.2",
    "fw_filename": "V860IIIC_V1.3.bin",
    "image_size": 87612,
    "sha256": "8530a7e85ce1098d64d72d7ea4a28f3fdfb489e3d39da49be1ffa166f6ba270d",
    "sync_fn": 0x080122E8,
    "orig_func": (
        "0c4a10b5411c1046f0f7fefe0446010a042003f078fae1b2052003f0"
        "74fa142003f02af9332003f0cffa7d20c00003f023f910bd68c30000"
    ),
    "div_fn": 0x080030F0,
    "write_reg": 0x080157EE,
    "write_cmd": 0x080158B0,
    "delay_us": 0x08015560,
    "settings_base": 0x2000108A,
    "cfn_max_table_addr": 0x080181AA,
    "cfn_item_count": 12,
    "dec_fn": 0x0800627C,
    "inc_fn": 0x0800D4A8,
    "cfn_open_ram": 0x200004F2,
    "val_edit_ram": 0x200004F3,
    "cfn_idx_ram": 0x200004F4,
    "busy_ram": 0x20000552,
    "mode_ram": 0x20000567,
    "tx_copy_ram": 0x200004F7,
    "handler_stubs": (0x080037A0, 0x0800FC94, 0x08011590, 0x08012448, 0x08015018),
    "draw_glyph16": 0x08007340,
    "instant_patches": (
        (0x08006312, "02d1", "06d1", "C.Fn 递减 handler 0x0800627C：非 TX/LCD 项改值立即调用 SYNC_FN"),
        (0x0800D544, "f3d1", "05d1", "C.Fn 递增 handler 0x0800D4A8：非 TX/LCD 项改值立即调用 SYNC_FN"),
    ),
}

DEVICE = _fam.make_device_info(SPEC)

SYNC_FN = SPEC["sync_fn"]
WRITE_REG = SPEC["write_reg"]
WRITE_CMD = SPEC["write_cmd"]
DELAY_US = SPEC["delay_us"]
KEY_FLAG_ADDR = SPEC["settings_base"] + SPEC["cfn_item_count"]
KEY_FLAG_ON_VALUE = _fam.KEY_FLAG_ON_VALUE
KEY_FLAG_AR_VALUE = _fam.KEY_FLAG_AR_VALUE
OPT_FLAG_ADDR = SPEC["settings_base"] + SPEC["cfn_item_count"] + 1


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    """原位打上私有密钥、三态 KEY(OFF/ON/ON+AR 抗重放)、NO-OPT、16 分组、Ver 9.1.2 与全模式 1/1024..1.1/1 补丁。"""
    return _fam.apply_spec(SPEC, DEVICE, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    """静态字节/差异校验 + Unicorn 全链路执行校验。"""
    return _fam.verify_spec(SPEC, DEVICE, patched, key, options=options)


def sim_eval_sync(image: bytes, ident: int, key_on: bool) -> dict:
    """Studio Tier-2 通用同步字仿真入口。"""
    return _fam.sim_eval_sync(SPEC, image, ident, key_on)


def _uc_run_sync_fn(image: bytes, ident: int, flag: int) -> dict:
    """兼容外部 Unicorn Harness 的同步字执行入口。"""
    return _fam._uc_run_sync_fn(SPEC, image, ident, flag)
