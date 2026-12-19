# -*- coding: utf-8 -*-
"""Godox V1Pro-N V1.2（Nikon 卡口）—— 私有密钥、光控屏蔽、16 分组与全模式 1/1024..1.1/1 补丁模块。

基于 `families.cm0_speedlite` 通用 Cortex-M0 点阵屏机顶闪光灯引擎：
- 完整保留 C.Fn #8 原版 `LIGHT`（12sec / OFF / ON）全部背光控制，绝不占用；
- 独立新增 C.Fn 项 #10 `KEY`（第 3 页第 3 行，RAM `0x2000121C`，0=OFF / 1=ON / 2=ON+AR 抗重放）；
- 独立新增 C.Fn 项 #11 `NO-OPT`（第 3 页第 4 行，RAM `0x2000121D`，0=OFF / 1=ON 屏蔽 S1/S2 光控）；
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
    "id": "v1pron",
    "model": "V1Pro-N",
    "mount": "Nikon",
    "firmware_version": "V9.1.2",
    "fw_filename": "V1Npro_V1.2.bin",
    "image_size": 80828,
    "sha256": "00cf8eb8e143bd594aed736428ba3bdc80d0488c5d2f04c08b86c714a9f8b024",
    "sync_fn": 0x0801159C,
    "orig_func": (
        "0c4a10b5411c1046f1f7a4fd0446010a042002f08afce1b2052002f0"
        "86fc142002f03cfb332002f0e1fc7d20c00002f035fb10bd68c30000"
    ),
    "div_fn": 0x080030F0,
    "write_reg": 0x08013EC6,
    "write_cmd": 0x08013F88,
    "delay_us": 0x08013C38,
    "settings_base": 0x20001212,
    "cfn_max_table_addr": 0x08016660,
    "cfn_item_count": 10,
    "dec_fn": 0x08005560,
    "inc_fn": 0x0800C674,
    "cfn_open_ram": 0x200005B6,
    "val_edit_ram": 0x200005B7,
    "cfn_idx_ram": 0x200005B8,
    "busy_ram": 0x20000618,
    "mode_ram": 0x2000063B,
    "tx_copy_ram": None,
    "handler_stubs": (0x080038C0, 0x0800F01C, 0x0801090C, 0x080117F0, 0x08012E14),
    "draw_glyph16": 0x080063D8,
    "instant_patches": (
        (0x080055F0, "02d1", "00bf", "C.Fn 递减 handler 0x08005560：cmp #6 后 bne 跳过 sync -> nop（非 LCD 项改值立即调用 SYNC_FN）"),
        (0x0800C70A, "f5d1", "00bf", "C.Fn 递增 handler 0x0800C674：cmp #6 后 bne 跳过 sync -> nop（同上）"),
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
