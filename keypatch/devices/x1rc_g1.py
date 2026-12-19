# -*- coding: utf-8 -*-
"""Godox X1R-C (G1) V18（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥补丁模块。

利用重复 EEPROM 复位函数去重腾出的 78 B 原位代码洞，新增运行期 `CH + GR` 组合键密钥开关（SRAM `0x2360` + `EEPROM[6]` 持久化），绝不占用 CH/GR/ID。
输入与输出均为原版 Godox G1 `.fri` 容器格式（`container_builtin=True`，原位同长度，自动重算
Intel HEX 行校验和与头部 MD5）。详细逆向证据见 `devices/x1rc_g1/README.md`。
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
    "id": 'x1rc_g1',
    "name": 'Godox X1R-C (G1)',
    "kind": 'trigger',
    "model": 'X1R-C (G1)',
    "firmware_version": 'V9.1.2',
    "filename": 'X1R-C_V18.fri',
    "fri_size": 39564,
    "fri_sha256": '3ee7b9e7d5468dfe3f3622e86d688012f5d4df963250508172306502829179a6',
    "fri_model": 'X1R-C',
    "arch_flag": 1,
    "payload_size": 14046,
    "mode": 'x1r_combo',
    "sync_fn": 0x02E78,
    "sync_end": 0x02EAA,
    "orig_sync_hex": 'cf93682f70e06f5f7f4f88e693ece5d2c62f672f84e051da6c2f85e04eda84e190e051d983e30ada88ee93e04cd9cf910895',
    "div_fn": 0x03452,
    "write_reg_fn": 0x02332,
    "delay_fn": 0x0213E,
    "write_cmd_fn": 0x022B4,
    "id_addr": 0x229E,
    "flag_addr": 0x2360,
    "flag_max": 2,
    "key_on_val": 1,
    "eep_slot": 6,
    "eep_read_fn": 0x001F2,
    "eep_write_fn": 0x00270,
    "bl_on_fn": 0x01FD4,
    "bl_flag_addr": 0x22F5,
    "orig_reset": 0x01758,
    "dup_reset": 0x017A6,
    "dup_reset_len": 78,
    "dup_reset_orig_hex": '4ce360e080e00e9438014de561e080e00e9438011092962240e062e080e00e94380181e08093a82241e063e080e00e9438011092d42240e064e080e00e94380110929e2240e065e080e00c943801',
    "eep_load_ret1": 0x01750,
    "eep_load_ret2": 0x01756,
    "btn_disp": 0x01C04,
    "btn_rjmp_addr": 0x01C10,
    "btn_rjmp_orig_hex": 'a7c0',
    "btn_exit": 0x01D60,
    "bss_cpi_addr": 0x00178,
    "bss_cpi_orig_hex": 'a036',
    "bss_cpi_new_hex": 'a136',
    "x1r_ext": {
        "df": 0x034A4,
        "lcd_buf": 0x233F,
        "gr_addr": 0x22D4,
        "mode_addr": 0x22B0,
        "ver_flag": 0x22F4,
        "ver_entry": 0x01580,
        "ver_tens": 0x0158E,
        "ver_tens_orig": '81e0',
        "ver_ones": 0x01594,
        "ver_ones_orig": '88e0',
        "draw14_fn": 0x01256,
        "draw7_fn": 0x01326,
        "draw_gr_fn": 0x014C8,
        "draw_gr_addr": 0x014CC,
        "draw_gr_end": 0x014F4,
        "draw_gr_orig_hex": '811102c08ae0c1ce813011f48be0bdce823011f48ce0b9ce833011f48de0b5ce843011f48ee0b1ce',
        "eep_gr_cpi": 0x01738,
        "gr_up_entry": 0x019FE,
        "gr_up_cpi": 0x01A08,
        "gr_dn_entry": 0x01A7C,
        "gr_dn_ldi": 0x01A88,
        "id_up_entry": 0x01A18,
        "id_dn_entry": 0x01A98,
        "id_disp_fn": 0x0147E,
        "rf_entry": 0x02720,
        "rf_sbci": 0x02730,
        "rf_ok": 0x0273A,
        "rf_rej": 0x02A38,
        "test_entry": 0x018E0,
        "test_id_rjmp": 0x018E8,
        "test_id_orig_hex": '7cc0',
    },
    "ar_ext": {
        "tier": "phy_only",
        "ch_ram": 0x2296,
        "set_ch_addr": 0x02666,
        "set_ch_body_start": 0x02672,
        "set_ch_body_end": 0x02694,
        "set_ch_body_orig": "fe01e85ffd4d60818de05adefe01e851fe4d60818ee054dec853de4d68818fe04fde",
        "f2_tbl": 0x2208,
        "f1_tbl": 0x21E8,
        "f0_tbl": 0x21C8,
        "cc_init_cave": {
            "start": 0x0235E,
            "end": 0x02478,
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
