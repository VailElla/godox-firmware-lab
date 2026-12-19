# -*- coding: utf-8 -*-
"""Godox V860III-O V1.1（Olympus / Panasonic 卡口）—— 私有密钥、光控屏蔽、16 分组与全模式 1/1024..1.1/1 补丁模块。

基于 `families.cm0_speedlite` 通用 Cortex-M0 点阵屏机顶闪光灯引擎：
- 完整保留 C.Fn #8 原版 `LIGHT`（12sec / OFF / ON）全部背光控制，绝不占用；
- 独立新增 C.Fn 项 #10 `KEY`（第 3 页第 3 行，RAM `0x200010ED`，0=OFF / 1=ON / 2=ON+AR 抗重放）；
- 独立新增 C.Fn 项 #11 `NO-OPT`（第 3 页第 4 行，RAM `0x200010EE`，0=OFF / 1=ON 屏蔽 S1/S2 光控）；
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
    "id": "v860iiio",
    "model": "V860III-O",
    "mount": "Olympus / Panasonic",
    "firmware_version": "V9.1.2",
    "fw_filename": "V860IIIO_V1.1.bin",
    "image_size": 76080,
    "sha256": "ee0fc201ef0b22a106ad6ecc86d36abc91743932beaa64a6fa672a9e45afafed",
    "sync_fn": 0x080107D0,
    "orig_func": (
        "0c4a10b5411c1046f2f78afc0446010a042002f0e0fae1b2052002f0"
        "dcfa142002f092f9332002f037fb7d20c00002f08bf910bd68c30000"
    ),
    "div_fn": 0x080030F0,
    "write_reg": 0x08012DA6,
    "write_cmd": 0x08012E68,
    "delay_us": 0x08012B18,
    "settings_base": 0x200010E3,
    "cfn_max_table_addr": 0x08015426,
    "cfn_item_count": 10,
    "dec_fn": 0x08005658,
    "inc_fn": 0x0800C0D4,
    "cfn_open_ram": 0x2000051A,
    "val_edit_ram": 0x2000051B,
    "cfn_idx_ram": 0x2000051C,
    "busy_ram": 0x2000057C,
    "mode_ram": 0x2000059F,
    "tx_copy_ram": None,
    "handler_stubs": (0x080039FC, 0x0800EAE8, 0x0800FC48, 0x08010930, 0x080121AC),
    "draw_glyph16": 0x08006634,
    "instant_patches": (
        (0x080056E8, "02d1", "00bf", "C.Fn 递减 handler 0x08005658：cmp #6 后 bne 跳过 sync -> nop（非 LCD 项改值立即调用 SYNC_FN）"),
        (0x0800C16A, "f5d1", "00bf", "C.Fn 递增 handler 0x0800C0D4：cmp #6 后 bne 跳过 sync -> nop（同上）"),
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
