# -*- coding: utf-8 -*-
"""Godox V1Pro-C V1.2（Canon 卡口）—— 私有密钥、光控屏蔽、16 分组与全模式 1/1024..1.1/1 补丁模块。

基于 `families.cm0_speedlite` 通用 Cortex-M0 点阵屏机顶闪光灯引擎：
- 完整保留 C.Fn #8 原版 `LIGHT`（12sec / OFF / ON）全部背光控制，绝不占用；
- 独立新增 C.Fn 项 #12 `KEY`（第 4 页第 1 行，RAM `0x2000112A`，0=OFF / 1=ON / 2=ON+AR 抗重放）；
- 独立新增 C.Fn 项 #13 `NO-OPT`（第 4 页第 2 行，RAM `0x2000112B`，0=OFF / 1=ON 屏蔽 S1/S2 光控）；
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
    "id": "v1proc",
    "model": "V1Pro-C",
    "mount": "Canon",
    "firmware_version": "V9.1.2",
    "fw_filename": "V1Cpro_V1.2.bin",
    "image_size": 89932,
    "sha256": "613ab0834694c34cd0802a12e11c9885be0d69df4b96006a5a9487f8e02c110c",
    "sync_fn": 0x080128F4,
    "orig_func": (
        "0c4a10b5411c1046f0f7f8fb0446010a042003f04cfbe1b2052003f0"
        "48fb142003f0fef9332003f0a3fb7d20c00003f0f7f910bd68c30000"
    ),
    "div_fn": 0x080030F0,
    "write_reg": 0x08015FA2,
    "write_cmd": 0x08016064,
    "delay_us": 0x08015D14,
    "settings_base": 0x2000111E,
    "cfn_max_table_addr": 0x08018ADC,
    "cfn_item_count": 12,
    "dec_fn": 0x08006340,
    "inc_fn": 0x0800DA44,
    "cfn_open_ram": 0x20000504,
    "val_edit_ram": 0x20000505,
    "cfn_idx_ram": 0x20000506,
    "busy_ram": 0x20000564,
    "mode_ram": 0x20000579,
    "tx_copy_ram": 0x20000509,
    "handler_stubs": (0x080037CC, 0x08010284, 0x08011B90, 0x08012A68, 0x080156AC),
    "draw_glyph16": 0x0800729C,
    "instant_patches": (
        (0x080063D6, "02d1", "06d1", "C.Fn 递减 handler 0x08006340：item!=0xB 的 bne pop -> bne sync(0x080063E6)（零代码洞，保留 LCD/TX）"),
        (0x0800DAE0, "f3d1", "06d1", "C.Fn 递增 handler 0x0800DA44：item!=0xB 的 bne pop -> bne sync(0x0800DAF0)（零代码洞，保留 LCD/TX）"),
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
