# -*- coding: utf-8 -*-
"""Godox X1T-S V19（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能增强补丁模块。

保留已有 BEEP，C.Fn 共 17 项，末三项为精准线性发射、低档和 OD。
新增独立 `C.Fn-12`（KEY：`--`/`On`/`Ar` 抗重放三态，EEPROM Page 1[0]，即时刷新 SYNC 与 CC2500 物理层）
与 `C.Fn-13`（GR 16 组偏移 `-A..-F, -0..-9`，EEPROM Page 1[1]）；
集成三层纵深抗重放 TX 引擎（AVR SPECK-64/128 12B 滚动码加密打包 + 32-bit MAC + 4 机位 tx_id + CC2500 白化/8B前导/密钥频偏/PKTLEN=12 锁/SFTX +600µs PA保护）、
版本显示 `9.1` 与 1/1024..1/1..1.1/1(0xFE) 全功率解锁。
输入与输出均为原版 Godox G1 `.fri` 容器格式（`container_builtin=True`，载荷增加 896 字节，自动重算 Intel HEX 行校验和与头部 MD5）。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import g1_fri as _fam  # noqa: E402
from families import x1t_avr  # noqa: E402

SPEC = {
    "id": 'x1ts',
    "name": 'Godox X1T-S',
    "kind": 'trigger',
    "model": 'X1T-S',
    "firmware_version": 'V9.1.2',
    "filename": 'X1T-S_V19.fri',
    "fri_size": 0x1BF6E,
    "fri_sha256": '133ae9603a415bfd85f312c22636fd513c5b689a5406618921795edfd733d0de',
    "fri_model": 'X1T-S',
    "arch_flag": 1,
    "payload_size": 0x9F02,
    "mode": 'cfn',
    "sync_fn": 0x8CCC,
    "sync_end": 0x8D0A,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e94b44ec62f672f84e00e94973c6c2f85e00e94973c84e190e00e94993b'
        '83e30e94583c88ee93e00e94993bcf910895'
    ),
    "div_fn": 0x9D68,
    "write_reg_fn": 0x792E,
    "delay_fn": 0x7732,
    "write_cmd_fn": 0x78B0,
    "settings_base": 0x21E9,
    "id_idx": 11,
    "id_addr": 0x21F4,
    "flag_idx": 12,
    "flag_addr": 0x2279,
    "flag_max": 2,
    "key_on_val": 1,
    "mask_val": 0,
    "switch_label": 'C.Fn-12 KEY=On/Ar',
    "gates": [],
    "masks": [],
    "x1t_ext": {
        "kind": 'x1ts',
        "df": 0x9DDE,
        "lcd_buf": 0x2252,
        "cfn_count_orig": 12,
        "cfn_sel_ram": 0x2195,
        "key_ram": 0x2279,
        "gr_ram": 0x227A,
        "bss_cpi_addr": 0x0A4A,
        "bss_cpi_orig": 'a937',
        "bss_end_lo": 121,
        "gr_cnt_ram": 0x21B6,
        "scroll_ram": 0x21C4,
        "ee_rd_fn": 0x0AC4,
        "ee_wr_fn": 0x0B42,
        "draw7_v2_fn": 0x100C,
        "set_seg_fn": 0x0E8A,
        "ver_v2_addr": 0x312E,
        "ver_v2_orig": '64e184e10e94060867e182e00e9445076be180e00e9445076be183e00e9445076ce189e00e940608',
        "cfn_up_wrap": 0x570C,
        "cfn_dn_wrap": 0x629E,
        "cfn_val_up": 0x5722,
        "cfn_val_up_orig": '20919521822f',
        "cfn_val_up_exit": 0x624C,
        "cfn_val_dn": 0x62B4,
        "cfn_val_dn_orig": '20919521822f',
        "cfn_val_dn_exit": 0x6E62,
        "val_uses_r18": True,
        "cfn_disp_v2": 0x2FFA,
        "cfn_disp_v2_orig": 'f0e0e751fe4d',
        "cfn_disp_v2_bool": 0x3002,
        "cfn_disp_v2_done": 0x3028,
        "ee_load_end": 0x4396,
        "ee_save_end": 0x4622,
        "ee_reset_end": 0x3F4E,
        "send_a9_fn": 0x7DF2,
        "send_a9_gr": 0x7DFA,
        "send_a9_gr_orig": '803509f0865f',
        "send_a9_buf": 0x2274,
        "send_a9_tx": 0x7D00,
        "cave1_addr": 0x1944,
        "cave1_exit": 0x224A,
        "cave1_orig": (
            '9091b621953009f07cc0813039f58091c4219091c521009719f460e08ee0ecca8130910519f460e080e1e6ca'
            '8230910519f460e08ae0e0ca8330910519f460e08be0daca8430910519f460e08ce0d4ca059709f058c460e0'
            '8de0ceca823039f58091c4219091c521009719f460e080e1f7ca8130910519f460e08ae0f1ca8230910519f4'
            '60e08be0ebca8330910519f460e08ce0e5ca8430910519f460e08de0dfca059709f02fc460e08ee0d9ca8330'
            '09f029c48091c4219091c521009719f463e08ae0cdca8130910519f463e08be0c7ca8230910519f463e08ce0'
            'c1ca8330910519f463e08de0bbca8430910519f463e08ee0b5ca059709f005c463e080e1afca8130d9f48091'
            'c4219091c521009719f460e08ce070ca8130910519f460e080e16aca8230910519f460e08ae064ca039709f0'
            'e8c360e08be05eca8230d9f48091c4219091c521009719f460e080e187ca8130910519f460e08ae081ca8230'
            '910519f460e08be07bca039709f0cbc360e08ce075ca833009f0c5c38091c4219091c521009719f463e08ae0'
            '69ca8130910519f463e08be063ca8230910519f463e08ce05dca039709f0adc363e080e157ca'
        ),
        "v2_r1_fn": 0x0F3C,
        "v2_r23_fn": 0x0FA4,
        "id_gate_start": 0x582C,
        "id_gate_ret": 0x624C,
        "pwr_ext": {
            "is_8ev": False,
            "cur_pwr": 0x2216,
            "cur_disp": 0x222D,
            "enc_pwr": {
                "start": 0x7AC2,
                "end": 0x7B3A,
                "orig_hex": (
                    'e82ff0e0e55ffb4f0c94db4e8fef08958de4089589e4089586e4089583e408958fe308958ce3089589e30895'
                    '85e3089582e308958fe208958be2089588e2089585e2089581e208958ee108958be1089587e1089584e10895'
                    '81e108958de008958ae0089587e0089583e0089580e0089586e4089580e50895'
                ),
            },
            "enc_sw_cave": {
                "start": 0x0816,
                "end": 0x0A16,
                "orig_hex": (
                    '973d993d953d993d933d993d913d993d8f3d993d8d3d993d8b3d993d893d993d873d993d853d993d833d993d'
                    '813d993d7f3d993d7d3d993d7b3d993d793d993d773d993d753d993d733d993d713d993d6f3d993d6d3d993d'
                    '6b3d993d693d993d9b3d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d'
                    '993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d'
                    '993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d'
                    '993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d'
                    '993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d'
                    '993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d'
                    '993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d'
                    '993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d'
                    '993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d993d'
                    '993d993d993d993d993d993d993d993d993d993d993d993d993d673d'
                ),
            },
            "all_up": {"start": 0x52AC, "end": 0x52B0, "orig_hex": '0f931f93'},
            "all_dn": {"start": 0x53B2, "end": 0x53B6, "orig_hex": '90e0db01'},
            "dial_ups": [
                {"addr": 0x5B7A, "len": 16, "exit": 0x5CF0, "orig_hex": 'e133f10508f0b2c0ea5efc4f0c94db4e'},
                {"addr": 0x5D5E, "len": 16, "exit": 0x5EE8, "orig_hex": 'e133f10508f0bcc0e95bfc4f0c94db4e'},
            ],
            "dial_dns": [
                {"addr": 0x6736, "len": 16, "exit": 0x68C0, "orig_hex": 'e133f10508f0bcc0e858fc4f0c94db4e'},
                {"addr": 0x692E, "len": 16, "exit": 0x6AB8, "orig_hex": 'e133f10508f0bcc0e755fc4f0c94db4e'},
            ],
            "disp_hooks": [
                {
                    "addr": 0x24AA,
                    "len": 8,
                    "def": 0x257A,
                    "merge": 0x2588,
                    "rd1": 29,
                    "rd2": 16,
                    "rfr": 17,
                    "orig_hex": 'e133f10508f064c0',
                },
                {
                    "addr": 0x27FE,
                    "len": 8,
                    "def": 0x28CE,
                    "merge": 0x28DC,
                    "rd1": 28,
                    "rd2": 29,
                    "rfr": 17,
                    "orig_hex": 'e133f10508f064c0',
                },
            ],
            "ee_pwrs": [
                {
                    "addr": 0x402A,
                    "len": 14,
                    "ok": 0x4038,
                    "bad": 0x403E,
                    "orig_hex": 'eb32f10538f4e45cfd4f0c94db4e',
                },
            ],
            "ee_disps": [
                {
                    "addr": 0x407E,
                    "len": 40,
                    "ok": 0x40AC,
                    "bad": 0x40A6,
                    "orig_hex": '8231a9f038f4863091f08c3081f0882371f00ac08e3159f018f4883129f407c0843229f08a3219f0',
                },
            ],
        },
        "seg_r_flash_addr": 0x9E26,
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x227B,
        "bss_total_ext": 51,
        "ch_ram": 0x21B0,
        "set_ch_addr": 0x7D38,
        "set_ch_body_start": 0x7D44,
        "set_ch_body_end": 0x7D66,
        "set_ch_body_orig": 'fe01ef50ff4d60818de0efddfe01ef52ff4d60818ee0e9ddcf54df4d68818fe0e4dd',
        "f2_tbl": 0x20F1,
        "f1_tbl": 0x20D1,
        "f0_tbl": 0x20B1,
        "tx_fifo_addr": 0x7ABA,
        "tx_fifo_orig": '462fbc018fe793ce',
        "write_burst_fn": 0x77E8,
        "wreg_hdr_orig": 'cf93df93',
        "wcmd_hdr_orig": 'f5cf0895',
        "caves": [
            {
                "start": 0x062C,
                "end": 0x07B4,
                "orig_hex": (
                    '6e2e732e692e732e652e732e612e732e5b2e732e572e732e4a2e732e442e732e402e732e332e732e2d2e732e'
                    '292e732e1b2e732e152e732e112e732e032e732efd2d732ef92d732eeb2d732ee52d732ee12d732ed32d732e'
                    'cd2d732ec92d732ec52d6a2f6f2f652f6f2f612f6f2f5d2f6f2f572f6f2f532f6f2f462f6f2f402f6f2f3c2f'
                    '6f2f2f2f6f2f292f6f2f252f6f2f172f6f2f112f6f2f0d2f6f2fff2e6f2ff92e6f2ff52e6f2fe72e6f2fe12e'
                    '6f2fdd2e6f2fcf2e6f2fc92e6f2fc52e6f2fb72e57345b3453345b344d345b3449345b3445345b343f345b34'
                    '32345b342e345b3428345b341b345b3417345b3411345b3403345b34ff335b34f9335b34eb335b34e7335b34'
                    'e1335b34d3335b34cf335b34c9335b34b3335b34af335b34a9335b34a333533557354f355735493557354535'
                    '5735413557353b3557352e3557352a3557352435573517355735133557350d355735ff345735fb345735f534'
                    '5735e7345735e3345735dd345735cf345735cb345735c5345735af345735ab345735a53457359f34'
                ),
            },
            {
                "start": 0x5B8A,
                "end": 0x5CE6,
                "orig_hex": (
                    '8ee280931622afc08ce280931622abc08ae28093162280932d22a5c088e2809316228091ed21813009f09dc0'
                    '84e28093162280932d2297c086e28093162293c084e28093162280932d228dc082e2809316228091ed218130'
                    '09f085c08ee18093162280932d227fc080e2809316227bc08ee18093162280932d2275c08ce1809316228091'
                    'ed21813009f06dc088e18093162280932d2267c08ae18093162263c088e18093162280932d225dc086e18093'
                    '16228091ed21813009f055c082e18093162280932d224fc084e1809316224bc082e18093162280932d2245c0'
                    '80e1809316228091ed218130f1f58ce08093162280932d2238c08ee08093162234c08ce08093162280932d22'
                    '2ec08ae0809316228091ed21813039f58ce08093162280932d2221c088e0809316221dc086e0809316228093'
                    '2d2217c084e08093162213c082e0809316220fc01092162210922d220ac01092162210922d2205c0'
                ),
            },
            {
                "start": 0x5D6E,
                "end": 0x5EDE,
                "orig_hex": (
                    '8ee2809316228091ed21813009f0b5c08ae28093162280932d22afc08ce280931622abc08ae2809316228093'
                    '2d22a5c088e2809316228091ed21813009f09dc084e28093162280932d2297c086e28093162293c084e28093'
                    '162280932d228dc082e2809316228091ed21813009f085c08ee18093162280932d227fc080e2809316227bc0'
                    '8ee18093162280932d2275c08ce1809316228091ed21813009f06dc088e18093162280932d2267c08ae18093'
                    '162263c088e18093162280932d225dc086e1809316228091ed21813009f055c082e18093162280932d224fc0'
                    '84e1809316224bc082e18093162280932d2245c080e1809316228091ed218130f1f58ce08093162280932d22'
                    '38c08ee08093162234c08ce08093162280932d222ec08ae0809316228091ed21813039f58ce0809316228093'
                    '2d2221c088e0809316221dc086e08093162280932d2217c084e08093162213c082e0809316220fc010921622'
                    '10922d220ac01092162210922d2205c0'
                ),
            },
            {
                "start": 0x6746,
                "end": 0x68B6,
                "orig_hex": (
                    '80e38093162280932d22b7c080e38093162280932d22b1c08ee280931622adc08091ee21813071f48ce28093'
                    '16228091ed21813009f0a1c080e38093162280932d229bc08ae28093162297c08ae28093162280932d2291c0'
                    '88e2809316228dc086e2809316228091ed21813009f085c08ae28093162280932d227fc084e2809316228093'
                    '2d2279c082e28093162275c080e2809316228091ed21813009f06dc084e28093162280932d2267c08ee18093'
                    '162280932d2261c08ce1809316225dc08ae1809316228091ed21813009f055c08ee18093162280932d224fc0'
                    '88e18093162280932d2249c086e18093162245c084e1809316228091ed218130f1f588e18093162280932d22'
                    '38c082e18093162280932d2232c080e1809316222ec08ee0809316228091ed21813039f582e1809316228093'
                    '2d2221c08ce08093162280932d221bc08ae08093162217c088e08093162213c086e08093162280932d220dc0'
                    '84e08093162209c082e08093162205c0'
                ),
            },
        ],
    },
}

DEVICE = _fam.make_device_info(SPEC)
DEVICE["out_size"] = SPEC["fri_size"] + x1t_avr.image.extra_length(x1t_avr.SIZE)
DEVICE["notes"] += " GR 之后三项为精准线性发射、低档扩展和 OD，默认均关。保留原组偏移。G1 载荷增加 896 字节，升级器与回刷待实测。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    """处理固定版本 G1 镜像，在同一应用地址窗口内添加 C.Fn 设置。"""
    return x1t_avr.apply(SPEC, DEVICE, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    """校验 `.fri` 容器完整性、静态字节/差异范围与 ATxmega AVR 真机码全链路执行。"""
    return x1t_avr.verify(SPEC, DEVICE, patched, key, options)
