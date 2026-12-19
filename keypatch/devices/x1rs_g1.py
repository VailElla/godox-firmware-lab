# -*- coding: utf-8 -*-
"""Godox X1R-S (G1) V05（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥补丁模块。

利用重复 EEPROM 复位函数去重腾出的 66 B 原位代码洞，新增运行期 `CH + GR` 组合键密钥开关（SRAM `0x2324` + `EEPROM[6]` 持久化），绝不占用 CH/GR/ID。
输入与输出均为原版 Godox G1 `.fri` 容器格式（`container_builtin=True`，原位同长度，自动重算
Intel HEX 行校验和与头部 MD5）。详细逆向证据见 `devices/x1rs_g1/README.md`。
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
    "id": 'x1rs_g1',
    "name": 'Godox X1R-S (G1)',
    "kind": 'trigger',
    "model": 'X1R-S (G1)',
    "firmware_version": 'V9.1.2',
    "filename": 'X1R_S_V05.fri',
    "fri_size": 38639,
    "fri_sha256": '140da97b37c5c18380bddf50510c6fab235fa191a95cbb7b6b818d83383b76d0',
    "fri_model": 'X1R-S',
    "arch_flag": 1,
    "payload_size": 13720,
    "mode": 'x1r_combo',
    "sync_fn": 0x02D3C,
    "sync_end": 0x02D6E,
    "orig_sync_hex": 'cf93682f70e06f5f7f4f88e693ec02d3c62f672f84e034da6c2f85e031da84e190e034d983e3edd988ee93e02fd9cf910895',
    "div_fn": 0x03350,
    "write_reg_fn": 0x021BC,
    "delay_fn": 0x01FC8,
    "write_cmd_fn": 0x0213E,
    "id_addr": 0x2290,
    "flag_addr": 0x2324,
    "flag_max": 2,
    "key_on_val": 1,
    "eep_slot": 6,
    "eep_read_fn": 0x00336,
    "eep_write_fn": 0x003B4,
    "bl_on_fn": 0x01B5C,
    "bl_flag_addr": 0x22CA,
    "orig_reset": 0x012C6,
    "dup_reset": 0x01308,
    "dup_reset_len": 66,
    "dup_reset_orig_hex": '4ce360e080e052d84de561e080e04ed81092892240e062e080e048d881e08093962241e063e080e041d81092b42240e064e080e03bd81092902240e065e080e035c8',
    "eep_load_ret1": 0x012BE,
    "eep_load_ret2": 0x012C4,
    "btn_disp": 0x016E8,
    "btn_rjmp_addr": 0x016F4,
    "btn_rjmp_orig_hex": 'a7c0',
    "btn_exit": 0x01844,
    "bss_cpi_addr": 0x002BC,
    "bss_cpi_orig_hex": 'a432',
    "bss_cpi_new_hex": 'a532',
    "x1r_ext": {
        "df": 0x033AE,
        "lcd_buf": 0x2303,
        "gr_addr": 0x22B4,
        "mode_addr": 0x229F,
        "ver_flag": 0x22C8,
        "ver_entry": 0x01108,
        "ver_tens": 0x01116,
        "ver_tens_orig": '80e0',
        "ver_ones": 0x0111C,
        "ver_ones_orig": '85e0',
        "draw14_fn": 0x00E22,
        "draw7_fn": 0x00EF2,
        "draw_gr_fn": 0x01054,
        "draw_gr_addr": 0x01058,
        "draw_gr_end": 0x01080,
        "draw_gr_orig_hex": '811102c08ae0e1ce813011f48be0ddce823011f48ce0d9ce833011f48de0d5ce843011f48ee0d1ce',
        "eep_gr_cpi": 0x012A8,
        "gr_up_entry": 0x014E8,
        "gr_up_cpi": 0x014F2,
        "gr_dn_entry": 0x01560,
        "gr_dn_ldi": 0x0156C,
        "id_up_entry": 0x01502,
        "id_dn_entry": 0x0157C,
        "id_disp_fn": 0x0101A,
        "rf_entry": 0x025A4,
        "rf_sbci": 0x025B4,
        "rf_ok": 0x025BE,
        "rf_rej": 0x029A8,
        "test_entry": 0x01424,
        "test_id_rjmp": 0x0142C,
        "test_id_orig_hex": '4fc0',
    },
    "ar_ext": {
        "tier": "phy_only",
        "ch_ram": 0x2289,
        "set_ch_addr": 0x024E8,
        "set_ch_body_start": 0x024F4,
        "set_ch_body_end": 0x02516,
        "set_ch_body_orig": "fe01e954fe4d60818de05edefe01e956fe4d60818ee058dec958de4d68818fe053de",
        "f2_tbl": 0x21B7,
        "f1_tbl": 0x2197,
        "f0_tbl": 0x2177,
        "cc_init_cave": {
            "start": 0x021E8,
            "end": 0x02302,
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
