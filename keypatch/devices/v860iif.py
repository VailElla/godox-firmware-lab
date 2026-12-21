# -*- coding: utf-8 -*-
"""Godox V860IIF V1.2（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能扩展补丁模块。

100% 保留原版 C.Fn `LIGHT` 不劫持；扩展 C.Fn 菜单新增独立 `KEY` 项（SRAM `0x3928`，`OFF`/`ON`/`AR` 抗重放三态，
EEPROM Page 1 持久化），集成三层纵深抗重放（AVR SPECK-64/128 12B 滚动码 + 32-bit MAC + 4096 窗口 + KeeLoq
双帧重同步 + CC2500 白化/8B前导/密钥频偏/PKTLEN=12 锁）、全发火路径 1/1024..1/1..1.1/1、16 组扩展、Ver 9.1.2 与 TX/RX。
输入与输出均为原版 Godox G1 `.fri` 容器格式（`container_builtin=True`，载荷增加 2304 字节，自动重算 Intel HEX 校验和与头部 MD5）。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import g1_fri as _fam  # noqa: E402
from families import avr_controls  # noqa: E402

SPEC = {
    "id": 'v860iif',
    "name": 'Godox V860IIF',
    "kind": 'flash',
    "model": 'V860IIF',
    "firmware_version": 'V9.1.2',
    "filename": 'V860IIF_V1.2.fri',
    "fri_size": 0x3697F,
    "fri_sha256": '7c3555a002d66e93f90d38a31f794dba2e41719ab5c9801aa1f2e95efe1d0ea4',
    "fri_model": 'V860IIF',
    "arch_flag": 0,
    "payload_size": 0x13676,
    "mode": 'cfn',
    "sync_fn": 0x109DE,
    "sync_end": 0x10A12,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e944893c62f672f84e0c0dd6c2f85e0bddd84e190e0d4dc83e379dd88ee'
        '93e0cfdccf910895'
    ),
    "div_fn": 0x12690,
    "write_reg_fn": 0x10578,
    "delay_fn": 0x103AC,
    "write_cmd_fn": 0x104FA,
    "settings_base": 0x3824,
    "id_idx": 8,
    "id_addr": 0x382C,
    "flag_idx": 10,
    "flag_addr": 0x3928,
    "flag_max": 2,
    "key_on_val": 1,
    "mask_val": 0,
    "switch_label": 'C.Fn KEY=ON/AR',
    "gates": [],
    "masks": [],
    "power_spec": {
        "is_8ev": False,
        "is_ad600": False,
        "is_ad360": False,
        "df": 0x127A2,
        "oem_max_pwr": 42,
        "oem_max_idx": 21,
        "od11_flag": 0x3926,
        "last_pwr_ram": 0x3927,
        "p2i_addr": 0x6EEE,
        "p2i_end": 0x6FBA,
        "p2i_orig_hex": (
            '90e08b32910508f05ec0fc018827ec53fc4f8f4f0c94ad9310928d38089581e080938d38089582e080938d38'
            '089583e080938d38089584e080938d38089585e080938d38089586e080938d38089587e080938d38089588e0'
            '80938d38089589e080938d3808958ae080938d3808958be080938d3808958ce080938d3808958de080938d38'
            '08958ee080938d3808958fe080938d38089580e180938d38089581e180938d38089582e180938d38089583e1'
            '80938d38089584e180938d38089585e180938d38089510928d380895'
        ),
        "idx_ram": 0x388D,
        "pwr_arr": 0x3877,
        "disp_arr": 0x38A2,
        "vcap_addr": 0x385C,
        "tbl2_ram": None,
        "full_us": 0x159A,
        "low_us": [51, 48, 45, 42, 39, 37, 34, 32, 30],
        "low_us2": None,
        "pulse_out_lo": 0x3049,
        "normal_m_entry": 0x7D58,
        "bss_cpi": {"addr": 0x1868, "orig_hex": 'a632'},
        "normal_m_p2i_sites": [
            {"addr": 0x7530, "orig_hex": 'dedc'},
            {"addr": 0x754C, "orig_hex": 'd0dc'},
            {"addr": 0x7554, "orig_hex": 'ccdc'},
            {"addr": 0x7708, "orig_hex": 'f2db'},
            {"addr": 0x7720, "orig_hex": 'e6db'},
            {"addr": 0x7728, "orig_hex": 'e2db'},
            {"addr": 0x7858, "orig_hex": '4adb'},
            {"addr": 0x79FC, "orig_hex": '78da'},
            {"addr": 0x7A14, "orig_hex": '6cda'},
            {"addr": 0x7A1C, "orig_hex": '68da'},
            {"addr": 0x7B58, "orig_hex": 'cad9'},
            {"addr": 0x7D64, "orig_hex": 'c4d8'},
        ],
        "vcap_load": {"addr": 0x7D78, "orig_hex": 'e0915c38f0915d38'},
        "clamp": {"addr": 0x7DAE, "orig_hex": '2e3a85e138074105510508f4e901'},
        "t01_hook": None,
        "dial_up": {
            "start": 0xD2D4,
            "end": 0xD4AC,
            "exit": 0xDACA,
            "gr_ram": 0x2F63,
            "orig_hex": (
                '863109f492c040f58a3009f4b4c090f4843009f4c3c038f4882309f4ccc0823009f4c1c0d0c0863009f4b3c0'
                '883009f4a7c0c9c0803109f48bc038f48c3009f495c08e3009f489c0bec0823109f47bc0843109f46fc0b7c0'
                '823209f440c088f48c3109f44fc038f4883109f459c08a3109f44dc0a8c08e3109f43fc08032a1f1a2c08832'
                'c9f028f4843221f18632c9f09ac08a3261f08f3f09f095c0df01a958b74c8ae28c93ee55f74c8083a4c3e958'
                'f74c88e280839fc3e958f74c86e280839ac3df01a958b74c84e28c93ee55f74c808391c3e958f74c82e28083'
                '8cc3e958f74c80e2808387c3df01a958b74c8ee18c93ee55f74c80837ec3e958f74c8ce1808379c3e958f74c'
                '8ae1808374c3df01a958b74c88e18c93ee55f74c80836bc3e958f74c86e1808366c3e958f74c84e1808361c3'
                'df01a958b74c82e18c93ee55f74c808358c3e958f74c80e1808353c3e958f74c8ee080834ec3df01a958b74c'
                '8ce08c93ee55f74c808345c3e958f74c8ae0808340c3e958f74c88e080833bc3df01a958b74c86e08c93ee55'
                'f74c808332c3e958f74c84e080832dc3e958f74c82e0808328c3df01a958b74c1c92ee55f74c108220c3df01'
                'a958b74c1c92ee55f74c108218c3df01a958b74c8ae28c93ee55f74c80830fc3'
            ),
        },
        "dial_dn": {
            "start": 0xDF52,
            "end": 0xE132,
            "exit": 0xE782,
            "gr_ram": 0x2F63,
            "orig_hex": (
                '863109f498c040f58a3009f4bac090f4843009f4c9c038f4882309f4d3c0823009f4cbc0d4c0863009f4b9c0'
                '883009f4b1c0cdc0803109f491c038f48c3009f49bc08e3009f493c0c2c0823109f481c0843109f479c0bbc0'
                '823209f446c088f48c3109f455c038f4883109f45fc08a3109f457c0acc08e3109f445c08032f1f1a6c08832'
                'f9f028f4843251f1863219f19ec08a3259f08f3f09f099c0df01a958b74c8c93ee55f74c8083c2c3333009f0'
                'bfc3df01a958b74c8fef8c93ee55f74c8083b6c3df01a958b74c8ae28c93ee55f74c8083adc3e958f74c88e2'
                '8083a8c3e958f74c86e28083a3c3df01a958b74c84e28c93ee55f74c80839ac3e958f74c82e2808395c3e958'
                'f74c80e2808390c3df01a958b74c8ee18c93ee55f74c808387c3e958f74c8ce1808382c3e958f74c8ae18083'
                '7dc3df01a958b74c88e18c93ee55f74c808374c3e958f74c86e180836fc3e958f74c84e180836ac3df01a958'
                'b74c82e18c93ee55f74c808361c3e958f74c80e180835cc3e958f74c8ee0808357c3df01a958b74c8ce08c93'
                'ee55f74c80834ec3e958f74c8ae0808349c3e958f74c88e0808344c3df01a958b74c86e08c93ee55f74c8083'
                '3bc3e958f74c84e0808336c3e958f74c82e0808331c3df01a958b74c8ae28c93ee55f74c808328c3'
            ),
        },
        "enc_eep": {
            "start": 0x106FA,
            "end": 0x107DC,
            "inv_ret": 70,
            "orig_hex": (
                '843109f456c018f5883009f45ec078f4823009f460c020f4882309f45ec033c0843009f456c0863009f451c0'
                '2cc08e3009f445c038f48a3009f445c08c3009f440c021c08031c9f18231a9f11cc0803221f168f48a3139f1'
                '28f4863141f1883121f111c08c31e9f08e31c9f00cc0863271f028f4823279f0843259f004c0883221f08f3f'
                '61f186e4089583e408958fe308958ce3089589e3089585e3089582e308958fe208958be2089588e2089585e2'
                '089581e208958ee108958be1089587e1089584e1089581e108958de008958ae0089587e0089583e0089580e0'
                '08958fef0895'
            ),
        },
        "dec_eep": {
            "start": 0x107DC,
            "end": 0x10838,
            "orig_hex": (
                '8f3f61f1863460f5833460f58f3360f58c3360f5893360f5853360f5823360f58f3260f58b3260f5883260f5'
                '853260f5813260f58e3160f58b3160f5873160f5843160f5813160f58d3060f58a3060f5873060f5833060f5'
                '80e00895'
            ),
        },
        "m_disp_fn": 0x4520,
        "disp_page": 7,
        "big_digit_fn": 0x3314,
        "slash_fn": 0x3314,
        "after_dig": 0x4692,
        "multi_ram": 0x3062,
        "fb_addr": 0x307A,
        "disp_def": {"addr": 0x45B0, "orig_hex": '8ae2fe01'},
        "case_0": {"addr": 0x4680, "orig_hex": '40e001e0'},
        "ui_hook": {"addr": 0x60A4, "orig_hex": '0e94d277', "resume_pc": 0xEFA4, "sub_ram": 0x389B, "cfn_open_ram": 0x303E},
        "bss_hi": {"addr": 0x185E, "reg": 18, "orig_val": 57, "orig_hex": '29e3'},
        "extra_vcap_clamps": [
            {"entry": 0x7524, "vcap": 0x757C, "clamp": 0x75B2},
            {"entry": 0x76FC, "vcap": 0x774A, "clamp": 0x7780},
            {"entry": 0x784C, "vcap": 0x7888, "clamp": 0x78BE},
            {"entry": 0x79F0, "vcap": 0x7A3E, "clamp": 0x7A74},
            {"entry": 0x7B4C, "vcap": 0x7B72, "clamp": 0x7BA8},
        ],
    },
    "flash_ext": {
        "kind": 'famb',
        "cfn_count_orig": 10,
        "cfn_sel_ram": 0x2FFC,
        "key_ram": 0x3928,
        "ext_gr_ram": 0x3929,
        "opt_ram": None,
        "wireless_ram": 0x3882,
        "gr_ram": 0x3891,
        "gr_1based": True,
        "sw_cave": {
            "start": 0x0788,
            "end": 0x07DE,
            "orig_hex": (
                'd637da37d237da37ce37da37ca37da37c637da37c237da37be37da37ba37da37b637da37b237da37ae37da37'
                'aa37da37a637da37a237da379e37da379a37da379637da379237da378e37da378a37da378637da378337'
            ),
        },
        "extra_caves": [
            {
                "start": 0xD09E,
                "end": 0xD2A4,
                "orig_hex": (
                    '09f49dc040f52a3009f4c5c090f4243009f4d7c038f4222309f4e2c0223009f4d6c0e7c0263009f4c6c02830'
                    '09f4b9c0e0c0203109f499c038f42c3009f4a5c02e3009f498c0d5c0223109f488c0243109f47bc0cec02232'
                    '09f445c088f42c3109f457c038f4283109f463c02a3109f456c0bfc02e3109f446c02032d1f1b9c02832d9f0'
                    '28f4243241f12632e1f0b1c02a3269f02f3f09f0acc0fc01e958f74c2ae22083fc01ee55f74c2083bfc4fc01'
                    'e958f74c28e22083b9c4fc01e958f74c26e22083b3c4fc01e958f74c24e22083fc01ee55f74c2083a9c4fc01'
                    'e958f74c22e22083a3c4fc01e958f74c20e220839dc4fc01e958f74c2ee12083fc01ee55f74c208393c4fc01'
                    'e958f74c2ce120838dc4fc01e958f74c2ae1208387c4fc01e958f74c28e12083fc01ee55f74c20837dc4fc01'
                    'e958f74c26e1208377c4fc01e958f74c24e1208371c4fc01e958f74c22e12083fc01ee55f74c208367c4fc01'
                    'e958f74c20e1208361c4fc01e958f74c2ee020835bc4fc01e958f74c2ce02083fc01ee55f74c208351c4fc01'
                    'e958f74c2ae020834bc4fc01e958f74c28e0208345c4fc01e958f74c26e02083fc01ee55f74c20833bc4fc01'
                    'e958f74c24e0208335c4fc01e958f74c22e020832fc4fc01e958f74c1082fc01ee55f74c108226c4fc01e958'
                    'f74c1082fc01ee55f74c10821dc4fc01e958f74c2ae22083fc01ee55f74c208313c4'
                ),
            },
            {
                "start": 0xDD12,
                "end": 0xDF22,
                "orig_hex": (
                    '09f4a4c040f52a3009f4ccc090f4243009f4dec038f4222309f4eac0223009f4e1c0ecc0263009f4cdc02830'
                    '09f4c4c0e5c0203109f4a0c038f42c3009f4acc02e3009f4a3c0dac0223109f48fc0243109f486c0d3c02232'
                    '09f44cc090f42c3109f45ec038f4283109f46ac02a3109f461c0c4c02e3109f44dc0203209f444c0bdc02832'
                    '09f128f4243271f1263231f1b5c02a3261f02f3f09f0b0c0fc01e958f74c2083fc01ee55f74c2083e1c43330'
                    '09f0dec4fc01e958f74c2fef2083fc01ee55f74c2083d4c4fc01e958f74c2ae22083fc01ee55f74c2083cac4'
                    'fc01e958f74c28e22083c4c4fc01e958f74c26e22083bec4fc01e958f74c24e22083fc01ee55f74c2083b4c4'
                    'fc01e958f74c22e22083aec4fc01e958f74c20e22083a8c4fc01e958f74c2ee12083fc01ee55f74c20839ec4'
                    'fc01e958f74c2ce1208398c4fc01e958f74c2ae1208392c4fc01e958f74c28e12083fc01ee55f74c208388c4'
                    'fc01e958f74c26e1208382c4fc01e958f74c24e120837cc4fc01e958f74c22e12083fc01ee55f74c208372c4'
                    'fc01e958f74c20e120836cc4fc01e958f74c2ee0208366c4fc01e958f74c2ce02083fc01ee55f74c20835cc4'
                    'fc01e958f74c2ae0208356c4fc01e958f74c28e0208350c4fc01e958f74c26e02083fc01ee55f74c208346c4'
                    'fc01e958f74c24e0208340c4fc01e958f74c22e020833ac4fc01e958f74c2ae22083fc01ee55f74c208330c4'
                ),
            },
        ],
        "master_dial_up": {"addr": 0xD09C, "orig_hex": '2631'},
        "master_dial_dn": {"addr": 0xDD10, "orig_hex": '2631'},
        "draw_char_fn": 0x2EB6,
        "draw_sym_fn": 0x29BA,
        "draw_sm_fn": 0x2B5A,
        "draw_mid_fn": 0x2C3A,
        "draw_big_gr_fn": 0x32A6,
        "ver_addr": 0x4C7E,
        "ver_orig": (
            '4fe168e28be00e945b1748e261e28be00e945b1745e36ae18be00e945b1741e061e18be00e945b1740e46ae0'
            '8be00e945b1742e067e08be00e945b17'
        ),
        "master_tx_sites": [],
        "slave_rx_sites": [
            {
                "addr": 0x3F2E,
                "end": 0x3F60,
                "page": 6,
                "xs": [95, 89, 84, 78, 72],
                "fn": 0x29BA,
                "orig_hex": (
                    '4ce16fe586e00e94dd1445e169e586e00e94dd144ae064e586e00e94dd144fe16ee486e00e94dd144ee068e4'
                    '86e00e94dd14'
                ),
            },
        ],
        "cfn_disp_entry": 0x4C6A,
        "cfn_page_reg": 24,
        "cfn_hl": 0x52AA,
        "cfn_sb_lds": 0x522C,
        "cfn_sb_reg": 22,
        "cfn_sb_orig": '6091fc2f',
        "cfn_up_wrap": 0xCF92,
        "cfn_dn_wrap": 0xDBF6,
        "cfn_val_up": 0xCFA8,
        "cfn_val_up_orig": '8091fc2f',
        "cfn_val_up_exit": 0xDBA6,
        "cfn_val_dn": 0xDC0C,
        "cfn_val_dn_orig": '8091fc2f',
        "cfn_val_dn_exit": 0xE84A,
        "id_gate_start": 0xCFDC,
        "id_gate_ret": 0xDBA6,
        "opt_btn": None,
        "ee_rd_fn": 0x18E6,
        "ee_wr_fn": 0x1960,
        "ee_reset_end": 0x63B2,
        "ee_reset_orig": 'df91cf91',
        "ee_load_end": 0x690C,
        "ee_load_orig": 'df91cf91',
        "ee_save_end": 0x6D18,
        "ee_save_orig": 'cf911f91',
        "gr_btns": [
            {'addr': 0x0C664, 'end': 0x0C674, 'ret': True, 'orig_hex': '809191388f5f80939138843008f065cf'},
            {'addr': 0x0C69A, 'end': 0x0C6AA, 'ret': True, 'orig_hex': '809191388f5f80939138843008f071cf'},
            {'addr': 0x0C5F2, 'end': 0x0C608, 'ret': False, 'orig_hex': '809191388f5f843018f48093913803c081e080939138'},
        ],
        "draw_gr_fn": 0x3F82,
        "draw_gr_sw": 0x3F8E,
        "draw_gr_sw_end": 0x3FCE,
        "draw_gr_sw_orig": (
            '411103c048e088d91bc0413019f440e083d916c0423019f441e07ed911c0433019f442e079d90cc0443019f4'
            '43e074d907c0453019f444e06fd902c045e06cd9'
        ),
        "slave_gr_lds": [
            {"addr": 0x58A2, "orig_hex": '40919138'},
            {"addr": 0x5C46, "orig_hex": '40919138'},
            {"addr": 0x5C80, "orig_hex": '40919138'},
        ],
        "rf_entry": 0x10B14,
        "rf_match": 0x10B1A,
        "rf_reg": 18,
        "rf_match_orig": '2091913830e0275f3f4f',
        "rf_ok": 0x10B2C,
        "rf_rej": 0x10FDC,
        "spd_fn": 0x40A8,
        "spd_body_start": 0x40BA,
        "spd_done": 0x4310,
        "spd_body_orig": (
            '842f90e08932910508f0a4c0fc018827e75bfd4f8f4f0c94ad930f2ef7e0ff2ef02d6894dd24d3f86894ee24'
            'e1f801e0ebc00f2ef3e0ff2ef02dd12c6894ee24e2f806e0e1c00f2ef7e0ff2ef02dd12c6894ee24e2f806e0'
            'd7c0f12cd12c6894ee24e1f803e0d0c00f2ef3e0ff2ef02dd12c6894ee24e1f803e0c6c00f2ef7e0ff2ef02d'
            'd12c6894ee24e1f803e0bcc0f12cd12c0f2ef6e0ef2ef02d01e0b4c00f2ef3e0ff2ef02dd12c0f2ef6e0ef2e'
            'f02d01e0a9c00f2ef7e0ff2ef02dd12c0f2ef6e0ef2ef02d01e09ec0f12cd12ce12c08e099c00f2ef3e0ff2e'
            'f02dd12ce12c08e091c00f2ef7e0ff2ef02dd12ce12c08e089c0f12cd12ce12c04e084c00f2ef3e0ff2ef02d'
            'd12ce12c04e07cc00f2ef7e0ff2ef02dd12ce12c04e074c0f12cd12ce12c02e06fc00f2ef3e0ff2ef02dd12c'
            'e12c02e067c00f2ef7e0ff2ef02dd12ce12c02e05fc0f12cd12ce12c01e05ac04f3f09f068c066ef6c0f48e1'
            '812f0e941d166fee6c0f4fe0812f0e941d1668ee6c0f4fe0812f0e941d166bc0402f66ef6c0f812f0e941d16'
            'ee2031f04e2d6fee6c0f812f0e941d16dd2031f04d2d68ee6c0f812f0e941d16ff2009f452c060ee6c0f41e4'
            '8d2f0e94dd146aed6c0f40e08d2f0e94ad1564ed6c0f4fe38d2f0e94dd1462ed6c0f4f2d8d2f0e94ad1539c0'
            '0f2ef3e0ff2ef02d6894dd24d3f86894ee24e1f801e006c0f12cd12c6894ee24e2f806e0dfefd10f41e06c2f'
            '8d2f0e94ad154ee36bef6c0f8d2f0e94dd14002309f4b2cfabcfdfefd10f41e06c2f8d2f0e94ad154ee36bef'
            '6c0f8d2f0e94dd14f12c6894dd24d3f86894ee24e1f801e095cf'
        ),
        "rf_disp_round": {
            "addr": 0x10F52,
            "end": 0x10F70,
            "orig_hex": '982f987f877029f4f801ee55f74c90832fc0f801ee55f74c985f908329c0',
            "exit": 0x10FC2,
            "use_y": False,
            "idx_reg": 16,
        },
        "cfn_hl_orig": '2d2f30e0',
        "fec_up_cave": {
            "start": 0xD5D2,
            "end": 0xD746,
            "exit": 0xDACA,
            "orig_hex": (
                '223109f441c0f8f4283009f45bc078f4223009f469c020f4222309f46ac0a5c0243009f45bc0263009f452c0'
                '9ec02c30e9f120f42a3009f43fc097c02e3081f1203141f192c0263f09f471c078f4203f09f47fc020f42e3e'
                '09f481c086c0223f09f471c0243f09f468c07fc02a3f09f452c020f4283f09f454c077c02c3f09f444c02e3f'
                'e1f171c0fc01eb53f04d20e1208332c2fc01eb53f04d2ee020832cc2fc01eb53f04d2ce0208326c2fc01eb53'
                'f04d2ae0208320c2fc01eb53f04d28e020831ac2fc01eb53f04d26e0208314c2fc01eb53f04d24e020830ec2'
                'fc01eb53f04d22e0208308c2fc01eb53f04d108203c2fc01eb53f04d2eef2083fdc1fc01eb53f04d2cef2083'
                'f7c1fc01eb53f04d2aef2083f1c1fc01eb53f04d28ef2083ebc1fc01eb53f04d26ef2083e5c1fc01eb53f04d'
                '24ef2083dfc1fc01eb53f04d22ef2083d9c1fc01eb53f04d20ef2083d3c1fc01eb53f04d2eee2083cdc1fc01'
                'eb53f04d2eee2083c7c1fc01eb53f04d1082c2c1'
            ),
        },
        "fec_dn_cave": {
            "start": 0xE2A6,
            "end": 0xE410,
            "exit": 0xE782,
            "orig_hex": (
                '223109f4a7c010f5283009f485c078f4223009f46fc020f4222309f465c0a0c0243009f46dc0263009f470c0'
                '99c02c3009f47ec020f42a3009f474c091c02e3009f47cc0203109f47fc08ac0263f79f158f4203fd1f018f4'
                '2e3e89f081c0223fd1f0243ff1f07cc02a3f69f118f4283f21f176c02c3f69f12e3f89f171c0fc01eb53f04d'
                '20ef208329c2fc01eb53f04d22ef208323c2fc01eb53f04d24ef20831dc2fc01eb53f04d26ef208317c2fc01'
                'eb53f04d28ef208311c2fc01eb53f04d2aef20830bc2fc01eb53f04d2cef208305c2fc01eb53f04d2eef2083'
                'ffc1fc01eb53f04d1082fac1fc01eb53f04d22e02083f4c1fc01eb53f04d24e02083eec1fc01eb53f04d26e0'
                '2083e8c1fc01eb53f04d28e02083e2c1fc01eb53f04d2ae02083dcc1fc01eb53f04d2ce02083d6c1fc01eb53'
                'f04d2ee02083d0c1fc01eb53f04d20e12083cac1fc01eb53f04d22e12083c4c1fc01eb53f04d22e12083bec1'
                'fc01eb53f04d1082b9c1'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x392B,
        "bss_total_ext": 54,
        "ch_ram": 0x2FE3,
        "set_ch_addr": 0x1099E,
        "set_ch_body_start": 0x109A6,
        "set_ch_body_end": 0x109C8,
        "set_ch_body_orig": 'fe01e957f14d60818de0e3ddfe01e959f14d60818ee0ddddc95bd14d68818fe0d8dd',
        "f2_tbl": 0x2E87,
        "f1_tbl": 0x2E67,
        "f0_tbl": 0x2E47,
        "tx_fifo_addr": 0x106E6,
        "tx_fifo_orig": '462fbc018fe7bace',
        "write_burst_fn": 0x10462,
        "rx_fifo_addr": 0x106F0,
        "rx_fifo_orig": '462fbc018fefd6ce',
        "read_burst_fn": 0x104A4,
        "wreg_hdr_orig": 'cf93df93',
    },
}

DEVICE = _fam.make_device_info(SPEC)
DEVICE["out_size"] = SPEC["fri_size"] + avr_controls.container.extra_length(avr_controls.SIZE)
DEVICE["notes"] += " SHT 后新增 TX / RX / LOW / OD。默认标准发射、自动接收，两项功率扩展默认关。G1 载荷增加 2304 字节，升级器与回刷待实测。"
DEVICE["usage"]["tip"] += " TX 与 RX 各自记忆。LOW 和 OD 只影响外灯，关闭后超范围请求暂停并提示 HLD。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    """解包 G1 `.fri` -> 生成基础镜像并追加机内设置 -> 无损重打包 `.fri`。"""
    return avr_controls.apply(SPEC, DEVICE, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    """校验 `.fri` 容器完整性、静态字节/差异范围与 ATxmega AVR 真机码全链路执行。"""
    return avr_controls.verify(SPEC, DEVICE, patched, key, options)
