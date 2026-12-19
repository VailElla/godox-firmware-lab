# -*- coding: utf-8 -*-
"""Godox X1R-N (G1) V22（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥补丁模块。

利用重复 EEPROM 复位函数去重腾出的 78 B 原位代码洞，新增运行期 `CH + GR` 组合键密钥开关（SRAM `0x2237` + `EEPROM[6]` 持久化），绝不占用 CH/GR/ID。
输入与输出均为原版 Godox G1 `.fri` 容器格式（`container_builtin=True`，原位同长度，自动重算
Intel HEX 行校验和与头部 MD5）。详细逆向证据见 `devices/x1rn_g1/README.md`。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import g1_fri as _fam  # noqa: E402

SPEC = {
    "id": 'x1rn_g1',
    "name": 'Godox X1R-N (G1)',
    "kind": 'trigger',
    "model": 'X1R-N (G1)',
    "firmware_version": 'V9.1.2',
    "filename": 'X1R_Nikon_V22.fri',
    "fri_size": 42963,
    "fri_sha256": 'd57b9ac277fd1767edbbfa59ac1455c4ec4804eddc9b7bbe5b33915cc1bc86ec',
    "fri_model": 'X1R-N',
    "arch_flag": 1,
    "payload_size": 15258,
    "mode": 'x1r_combo',
    "sync_fn": 0x03338,
    "sync_end": 0x0336A,
    "orig_sync_hex": 'cf93682f70e06f5f7f4f88e693ec92d3c62f672f84e0c1d96c2f85e0bed984e190e0c1d883e37ad988ee93e0bcd8cf910895',
    "div_fn": 0x03A6C,
    "write_reg_fn": 0x026D2,
    "delay_fn": 0x024DE,
    "write_cmd_fn": 0x02654,
    "id_addr": 0x2173,
    "flag_addr": 0x2237,
    "flag_max": 2,
    "key_on_val": 1,
    "eep_slot": 6,
    "eep_read_fn": 0x002B6,
    "eep_write_fn": 0x00334,
    "bl_on_fn": 0x02124,
    "bl_flag_addr": 0x21CB,
    "orig_reset": 0x01596,
    "dup_reset": 0x015E4,
    "dup_reset_len": 78,
    "dup_reset_orig_hex": '4ce360e080e00e949a014de561e080e00e949a0110926c2140e062e080e00e949a0181e080937b2141e063e080e00e949a011092b42140e064e080e00e949a011092732140e065e080e00c949a01',
    "eep_load_ret1": 0x0158E,
    "eep_load_ret2": 0x01594,
    "btn_disp": 0x01A10,
    "btn_rjmp_addr": 0x01A1C,
    "btn_rjmp_orig_hex": 'a7c0',
    "btn_exit": 0x01B6C,
    "bss_cpi_addr": 0x0023C,
    "bss_cpi_orig_hex": 'a733',
    "bss_cpi_new_hex": 'a833',
    "x1r_ext": {
        "df": 0x03ACA,
        "lcd_buf": 0x2216,
        "gr_addr": 0x21B4,
        "mode_addr": 0x2183,
        "ver_flag": 0x21C9,
        "ver_entry": 0x013BE,
        "ver_tens": 0x013CC,
        "ver_tens_orig": '82e0',
        "ver_ones": 0x013D2,
        "ver_ones_orig": '82e0',
        "draw14_fn": 0x010D8,
        "draw7_fn": 0x011A8,
        "draw_gr_fn": 0x0130A,
        "draw_gr_addr": 0x0130E,
        "draw_gr_end": 0x01336,
        "draw_gr_orig_hex": '811102c08ae0e1ce813011f48be0ddce823011f48ce0d9ce833011f48de0d5ce843011f48ee0d1ce',
        "eep_gr_cpi": 0x01576,
        "gr_up_entry": 0x01806,
        "gr_up_cpi": 0x01810,
        "gr_dn_entry": 0x01888,
        "gr_dn_ldi": 0x01894,
        "id_up_entry": 0x01820,
        "id_dn_entry": 0x018A4,
        "id_disp_fn": 0x012D0,
        "rf_entry": 0x02AC2,
        "rf_sbci": 0x02AD2,
        "rf_ok": 0x02ADC,
        "rf_rej": 0x02E8A,
        "test_entry": 0x0170E,
        "test_id_rjmp": 0x01716,
        "test_id_orig_hex": '69c0',
    },
    "ar_ext": {
        "tier": "phy_only",
        "ch_ram": 0x216C,
        "set_ch_addr": 0x029FE,
        "set_ch_body_start": 0x02A0A,
        "set_ch_body_end": 0x02A2C,
        "set_ch_body_orig": "fe01e256ff4d60818de05edefe01e258ff4d60818ee058dec25adf4d68818fe053de",
        "f2_tbl": 0x209E,
        "f1_tbl": 0x207E,
        "f0_tbl": 0x205E,
        "cc_init_cave": {
            "start": 0x026FE,
            "end": 0x02818,
            "vals_hex": "292e0601c368040000000007005ccec41d3b7322f8000730081d1cc700b2780671b610ea0a00114100597f3f88310b",
            "orig_hex": "69e280e0e7df6ee281e0e4df66e082e0e1df61e083e0dedf63ec84e0dbdf68e685e0d8df64e086e0d5df60e087e0d2df60e088e0cfdf60e089e0ccdf60e08ae0c9df67e08be0c6df60e08ce0c3df6ce58de0c0df6eec8ee0bddf64ec8fe0badf6de180e1b7df6be381e1b4df63e782e1b1df62e283e1aedf68ef84e1abdf60e085e1a8df67e086e1a5df60e387e1a2df68e088e19fdf6de189e19cdf6ce18ae199df67ec8be196df60e08ce193df62eb8de190df68e78fe18ddf66e08ee18adf61e780e287df66eb81e284df60e182e281df6aee83e27edf6ae084e27bdf60e085e278df61e186e275df61e487e272df60e088e26fdf69e589e26cdf6fe78ae269df6fe38be266df68e88ce263df61e38de260df6be08ee25ddf",
        },
    },
}

DEVICE = _fam.make_device_info(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    """解包 G1 `.fri` -> 原位打上私有密钥补丁 -> 无损重打包 `.fri`。"""
    return _fam.apply_spec(SPEC, DEVICE, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    """校验 `.fri` 容器完整性、静态字节/差异范围与 ATxmega AVR 真机码全链路执行。"""
    return _fam.verify_spec(SPEC, DEVICE, patched, key, options=options)
