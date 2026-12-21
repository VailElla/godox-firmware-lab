# -*- coding: utf-8 -*-
"""Godox TT685F V1.1（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能扩展补丁模块。

100% 保留原版 C.Fn `LIGHT` 不劫持；扩展 C.Fn 菜单新增独立 `KEY` 项（SRAM `0x3726`，`OFF`/`ON`/`AR` 抗重放三态，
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
    "id": 'tt685f',
    "name": 'Godox TT685F',
    "kind": 'flash',
    "model": 'TT685F',
    "firmware_version": 'V9.1.2',
    "filename": 'TT685F_V1.1.fri',
    "fri_size": 0x35639,
    "fri_sha256": '1d996d7ad35ae6ae90211f1c7c46cb763a1812fd0d72594e5a718e692d9c3a2f',
    "fri_model": 'TT685F',
    "arch_flag": 0,
    "payload_size": 0x12F9E,
    "mode": 'cfn',
    "sync_fn": 0x10568,
    "sync_end": 0x1059C,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e94dc90c62f672f84e0c0dd6c2f85e0bddd84e190e0d4dc83e379dd88ee'
        '93e0cfdccf910895'
    ),
    "div_fn": 0x121B8,
    "write_reg_fn": 0x10102,
    "delay_fn": 0xFF36,
    "write_cmd_fn": 0x10084,
    "settings_base": 0x3622,
    "id_idx": 8,
    "id_addr": 0x362A,
    "flag_idx": 10,
    "flag_addr": 0x3726,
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
        "df": 0x122CA,
        "oem_max_pwr": 42,
        "oem_max_idx": 21,
        "od11_flag": 0x3724,
        "last_pwr_ram": 0x3725,
        "p2i_addr": 0x6E2E,
        "p2i_end": 0x6EFA,
        "p2i_orig_hex": (
            '90e08b32910508f05ec0fc018827ec53fc4f8f4f0c94419110928b36089581e080938b36089582e080938b36'
            '089583e080938b36089584e080938b36089585e080938b36089586e080938b36089587e080938b36089588e0'
            '80938b36089589e080938b3608958ae080938b3608958be080938b3608958ce080938b3608958de080938b36'
            '08958ee080938b3608958fe080938b36089580e180938b36089581e180938b36089582e180938b36089583e1'
            '80938b36089584e180938b36089585e180938b36089510928b360895'
        ),
        "idx_ram": 0x368B,
        "pwr_arr": 0x3675,
        "disp_arr": 0x36A0,
        "vcap_addr": 0x365A,
        "tbl2_ram": None,
        "full_us": 0x159A,
        "low_us": [51, 48, 45, 42, 39, 37, 34, 32, 30],
        "low_us2": None,
        "pulse_out_lo": 0x2E47,
        "normal_m_entry": 0x7B56,
        "bss_cpi": {"addr": 0x1868, "orig_hex": 'a432'},
        "normal_m_p2i_sites": [
            {"addr": 0x7470, "orig_hex": 'dedc'},
            {"addr": 0x7488, "orig_hex": 'd2dc'},
            {"addr": 0x7490, "orig_hex": 'cedc'},
            {"addr": 0x7644, "orig_hex": 'f4db'},
            {"addr": 0x765C, "orig_hex": 'e8db'},
            {"addr": 0x7664, "orig_hex": 'e4db'},
            {"addr": 0x77FA, "orig_hex": '19db'},
            {"addr": 0x7812, "orig_hex": '0ddb'},
            {"addr": 0x781A, "orig_hex": '09db'},
            {"addr": 0x7956, "orig_hex": '6bda'},
            {"addr": 0x7B62, "orig_hex": '65d9'},
        ],
        "vcap_load": {"addr": 0x7B76, "orig_hex": 'e0915a36f0915b36'},
        "clamp": {"addr": 0x7BAC, "orig_hex": '2e3a85e138074105510508f4e901'},
        "t01_hook": None,
        "dial_up": {
            "start": 0xCE5E,
            "end": 0xD036,
            "exit": 0xD654,
            "gr_ram": 0x2D64,
            "orig_hex": (
                '863109f492c040f58a3009f4b4c090f4843009f4c3c038f4882309f4ccc0823009f4c1c0d0c0863009f4b3c0'
                '883009f4a7c0c9c0803109f48bc038f48c3009f495c08e3009f489c0bec0823109f47bc0843109f46fc0b7c0'
                '823209f440c088f48c3109f44fc038f4883109f459c08a3109f44dc0a8c08e3109f43fc08032a1f1a2c08832'
                'c9f028f4843221f18632c9f09ac08a3261f08f3f09f095c0df01ab58b94c8ae28c93e056f94c8083a4c3eb58'
                'f94c88e280839fc3eb58f94c86e280839ac3df01ab58b94c84e28c93e056f94c808391c3eb58f94c82e28083'
                '8cc3eb58f94c80e2808387c3df01ab58b94c8ee18c93e056f94c80837ec3eb58f94c8ce1808379c3eb58f94c'
                '8ae1808374c3df01ab58b94c88e18c93e056f94c80836bc3eb58f94c86e1808366c3eb58f94c84e1808361c3'
                'df01ab58b94c82e18c93e056f94c808358c3eb58f94c80e1808353c3eb58f94c8ee080834ec3df01ab58b94c'
                '8ce08c93e056f94c808345c3eb58f94c8ae0808340c3eb58f94c88e080833bc3df01ab58b94c86e08c93e056'
                'f94c808332c3eb58f94c84e080832dc3eb58f94c82e0808328c3df01ab58b94c1c92e056f94c108220c3df01'
                'ab58b94c1c92e056f94c108218c3df01ab58b94c8ae28c93e056f94c80830fc3'
            ),
        },
        "dial_dn": {
            "start": 0xDADC,
            "end": 0xDCBC,
            "exit": 0xE30C,
            "gr_ram": 0x2D64,
            "orig_hex": (
                '863109f498c040f58a3009f4bac090f4843009f4c9c038f4882309f4d3c0823009f4cbc0d4c0863009f4b9c0'
                '883009f4b1c0cdc0803109f491c038f48c3009f49bc08e3009f493c0c2c0823109f481c0843109f479c0bbc0'
                '823209f446c088f48c3109f455c038f4883109f45fc08a3109f457c0acc08e3109f445c08032f1f1a6c08832'
                'f9f028f4843251f1863219f19ec08a3259f08f3f09f099c0df01ab58b94c8c93e056f94c8083c2c3333009f0'
                'bfc3df01ab58b94c8fef8c93e056f94c8083b6c3df01ab58b94c8ae28c93e056f94c8083adc3eb58f94c88e2'
                '8083a8c3eb58f94c86e28083a3c3df01ab58b94c84e28c93e056f94c80839ac3eb58f94c82e2808395c3eb58'
                'f94c80e2808390c3df01ab58b94c8ee18c93e056f94c808387c3eb58f94c8ce1808382c3eb58f94c8ae18083'
                '7dc3df01ab58b94c88e18c93e056f94c808374c3eb58f94c86e180836fc3eb58f94c84e180836ac3df01ab58'
                'b94c82e18c93e056f94c808361c3eb58f94c80e180835cc3eb58f94c8ee0808357c3df01ab58b94c8ce08c93'
                'e056f94c80834ec3eb58f94c8ae0808349c3eb58f94c88e0808344c3df01ab58b94c86e08c93e056f94c8083'
                '3bc3eb58f94c84e0808336c3eb58f94c82e0808331c3df01ab58b94c8ae28c93e056f94c808328c3'
            ),
        },
        "enc_eep": {
            "start": 0x10284,
            "end": 0x10366,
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
            "start": 0x10366,
            "end": 0x103C2,
            "orig_hex": (
                '8f3f61f1863460f5833460f58f3360f58c3360f5893360f5853360f5823360f58f3260f58b3260f5883260f5'
                '853260f5813260f58e3160f58b3160f5873160f5843160f5813160f58d3060f58a3060f5873060f5833060f5'
                '80e00895'
            ),
        },
        "m_disp_fn": 0x446E,
        "disp_page": 7,
        "big_digit_fn": 0x3262,
        "slash_fn": 0x3262,
        "after_dig": 0x45E0,
        "multi_ram": 0x2E60,
        "fb_addr": 0x2E78,
        "disp_def": {"addr": 0x44FE, "orig_hex": '8ae2fe01'},
        "case_0": {"addr": 0x45CE, "orig_hex": '40e001e0'},
        "ui_hook": {"addr": 0x5FE4, "orig_hex": '0e949775', "resume_pc": 0xEB2E, "sub_ram": 0x3699, "cfn_open_ram": 0x2E3D},
        "bss_hi": {"addr": 0x185E, "reg": 18, "orig_val": 55, "orig_hex": '27e3'},
        "extra_vcap_clamps": [
            {"entry": 0x7464, "vcap": 0x74B8, "clamp": 0x74EE},
            {"entry": 0x7638, "vcap": 0x7686, "clamp": 0x76BC},
            {"entry": 0x77EE, "vcap": 0x783C, "clamp": 0x7872},
            {"entry": 0x794A, "vcap": 0x7970, "clamp": 0x79A6},
        ],
    },
    "flash_ext": {
        "kind": 'famb',
        "cfn_count_orig": 10,
        "cfn_sel_ram": 0x2DFC,
        "key_ram": 0x3726,
        "ext_gr_ram": 0x3727,
        "opt_ram": None,
        "wireless_ram": 0x3680,
        "gr_ram": 0x368F,
        "gr_1based": True,
        "sw_cave": {
            "start": 0x0788,
            "end": 0x07DE,
            "orig_hex": (
                '76377a3772377a376e377a376a377a3766377a3762377a375e377a375a377a3756377a3752377a374e377a37'
                '4a377a3746377a3742377a373e377a373a377a3736377a3732377a372e377a372a377a3726377a372337'
            ),
        },
        "extra_caves": [
            {
                "start": 0xCC28,
                "end": 0xCE2E,
                "orig_hex": (
                    '09f49dc040f52a3009f4c5c090f4243009f4d7c038f4222309f4e2c0223009f4d6c0e7c0263009f4c6c02830'
                    '09f4b9c0e0c0203109f499c038f42c3009f4a5c02e3009f498c0d5c0223109f488c0243109f47bc0cec02232'
                    '09f445c088f42c3109f457c038f4283109f463c02a3109f456c0bfc02e3109f446c02032d1f1b9c02832d9f0'
                    '28f4243241f12632e1f0b1c02a3269f02f3f09f0acc0fc01eb58f94c2ae22083fc01e056f94c2083bfc4fc01'
                    'eb58f94c28e22083b9c4fc01eb58f94c26e22083b3c4fc01eb58f94c24e22083fc01e056f94c2083a9c4fc01'
                    'eb58f94c22e22083a3c4fc01eb58f94c20e220839dc4fc01eb58f94c2ee12083fc01e056f94c208393c4fc01'
                    'eb58f94c2ce120838dc4fc01eb58f94c2ae1208387c4fc01eb58f94c28e12083fc01e056f94c20837dc4fc01'
                    'eb58f94c26e1208377c4fc01eb58f94c24e1208371c4fc01eb58f94c22e12083fc01e056f94c208367c4fc01'
                    'eb58f94c20e1208361c4fc01eb58f94c2ee020835bc4fc01eb58f94c2ce02083fc01e056f94c208351c4fc01'
                    'eb58f94c2ae020834bc4fc01eb58f94c28e0208345c4fc01eb58f94c26e02083fc01e056f94c20833bc4fc01'
                    'eb58f94c24e0208335c4fc01eb58f94c22e020832fc4fc01eb58f94c1082fc01e056f94c108226c4fc01eb58'
                    'f94c1082fc01e056f94c10821dc4fc01eb58f94c2ae22083fc01e056f94c208313c4'
                ),
            },
            {
                "start": 0xD89C,
                "end": 0xDAAC,
                "orig_hex": (
                    '09f4a4c040f52a3009f4ccc090f4243009f4dec038f4222309f4eac0223009f4e1c0ecc0263009f4cdc02830'
                    '09f4c4c0e5c0203109f4a0c038f42c3009f4acc02e3009f4a3c0dac0223109f48fc0243109f486c0d3c02232'
                    '09f44cc090f42c3109f45ec038f4283109f46ac02a3109f461c0c4c02e3109f44dc0203209f444c0bdc02832'
                    '09f128f4243271f1263231f1b5c02a3261f02f3f09f0b0c0fc01eb58f94c2083fc01e056f94c2083e1c43330'
                    '09f0dec4fc01eb58f94c2fef2083fc01e056f94c2083d4c4fc01eb58f94c2ae22083fc01e056f94c2083cac4'
                    'fc01eb58f94c28e22083c4c4fc01eb58f94c26e22083bec4fc01eb58f94c24e22083fc01e056f94c2083b4c4'
                    'fc01eb58f94c22e22083aec4fc01eb58f94c20e22083a8c4fc01eb58f94c2ee12083fc01e056f94c20839ec4'
                    'fc01eb58f94c2ce1208398c4fc01eb58f94c2ae1208392c4fc01eb58f94c28e12083fc01e056f94c208388c4'
                    'fc01eb58f94c26e1208382c4fc01eb58f94c24e120837cc4fc01eb58f94c22e12083fc01e056f94c208372c4'
                    'fc01eb58f94c20e120836cc4fc01eb58f94c2ee0208366c4fc01eb58f94c2ce02083fc01e056f94c20835cc4'
                    'fc01eb58f94c2ae0208356c4fc01eb58f94c28e0208350c4fc01eb58f94c26e02083fc01e056f94c208346c4'
                    'fc01eb58f94c24e0208340c4fc01eb58f94c22e020833ac4fc01eb58f94c2ae22083fc01e056f94c208330c4'
                ),
            },
        ],
        "master_dial_up": {"addr": 0xCC26, "orig_hex": '2631'},
        "master_dial_dn": {"addr": 0xD89A, "orig_hex": '2631'},
        "draw_char_fn": 0x2E3A,
        "draw_sym_fn": 0x293E,
        "draw_sm_fn": 0x2ADE,
        "draw_mid_fn": 0x2BBE,
        "draw_big_gr_fn": 0x31F4,
        "ver_addr": 0x4BCC,
        "ver_orig": (
            '4fe168e28be00e941d1748e261e28be00e941d1745e36ae18be00e941d1741e061e18be00e941d1740e46ae0'
            '8be00e941d1741e067e08be00e941d17'
        ),
        "master_tx_sites": [],
        "slave_rx_sites": [
            {
                "addr": 0x3E7C,
                "end": 0x3EAE,
                "page": 6,
                "xs": [95, 89, 84, 78, 72],
                "fn": 0x293E,
                "orig_hex": (
                    '4ce16fe586e00e949f1445e169e586e00e949f144ae064e586e00e949f144fe16ee486e00e949f144ee068e4'
                    '86e00e949f14'
                ),
            },
        ],
        "cfn_disp_entry": 0x4BB8,
        "cfn_page_reg": 24,
        "cfn_hl": 0x51F8,
        "cfn_sb_lds": 0x517A,
        "cfn_sb_reg": 22,
        "cfn_sb_orig": '6091fc2d',
        "cfn_up_wrap": 0xCB1C,
        "cfn_dn_wrap": 0xD780,
        "cfn_val_up": 0xCB32,
        "cfn_val_up_orig": '8091fc2d',
        "cfn_val_up_exit": 0xD730,
        "cfn_val_dn": 0xD796,
        "cfn_val_dn_orig": '8091fc2d',
        "cfn_val_dn_exit": 0xE3D4,
        "id_gate_start": 0xCB66,
        "id_gate_ret": 0xD730,
        "opt_btn": None,
        "ee_rd_fn": 0x18E6,
        "ee_wr_fn": 0x1960,
        "ee_reset_end": 0x62F2,
        "ee_reset_orig": 'df91cf91',
        "ee_load_end": 0x684C,
        "ee_load_orig": 'df91cf91',
        "ee_save_end": 0x6C58,
        "ee_save_orig": 'cf911f91',
        "gr_btns": [
            {'addr': 0x0C1EE, 'end': 0x0C1FE, 'ret': True, 'orig_hex': '80918f368f5f80938f36843008f065cf'},
            {'addr': 0x0C224, 'end': 0x0C234, 'ret': True, 'orig_hex': '80918f368f5f80938f36843008f071cf'},
            {'addr': 0x0C17C, 'end': 0x0C192, 'ret': False, 'orig_hex': '80918f368f5f843018f480938f3603c081e080938f36'},
        ],
        "draw_gr_fn": 0x3ED0,
        "draw_gr_sw": 0x3EDC,
        "draw_gr_sw_end": 0x3F1C,
        "draw_gr_sw_orig": (
            '411103c048e088d91bc0413019f440e083d916c0423019f441e07ed911c0433019f442e079d90cc0443019f4'
            '43e074d907c0453019f444e06fd902c045e06cd9'
        ),
        "slave_gr_lds": [
            {"addr": 0x57F0, "orig_hex": '40918f36'},
            {"addr": 0x5B94, "orig_hex": '40918f36'},
            {"addr": 0x5BCE, "orig_hex": '40918f36'},
        ],
        "rf_entry": 0x1069E,
        "rf_match": 0x106A4,
        "rf_reg": 18,
        "rf_match_orig": '20918f3630e0275f3f4f',
        "rf_ok": 0x106B6,
        "rf_rej": 0x10B0C,
        "spd_fn": 0x3FF6,
        "spd_body_start": 0x4008,
        "spd_done": 0x425E,
        "spd_body_orig": (
            '842f90e08932910508f0a4c0fc018827e75bfd4f8f4f0c9441910f2ef7e0ff2ef02d6894dd24d3f86894ee24'
            'e1f801e0ebc00f2ef3e0ff2ef02dd12c6894ee24e2f806e0e1c00f2ef7e0ff2ef02dd12c6894ee24e2f806e0'
            'd7c0f12cd12c6894ee24e1f803e0d0c00f2ef3e0ff2ef02dd12c6894ee24e1f803e0c6c00f2ef7e0ff2ef02d'
            'd12c6894ee24e1f803e0bcc0f12cd12c0f2ef6e0ef2ef02d01e0b4c00f2ef3e0ff2ef02dd12c0f2ef6e0ef2e'
            'f02d01e0a9c00f2ef7e0ff2ef02dd12c0f2ef6e0ef2ef02d01e09ec0f12cd12ce12c08e099c00f2ef3e0ff2e'
            'f02dd12ce12c08e091c00f2ef7e0ff2ef02dd12ce12c08e089c0f12cd12ce12c04e084c00f2ef3e0ff2ef02d'
            'd12ce12c04e07cc00f2ef7e0ff2ef02dd12ce12c04e074c0f12cd12ce12c02e06fc00f2ef3e0ff2ef02dd12c'
            'e12c02e067c00f2ef7e0ff2ef02dd12ce12c02e05fc0f12cd12ce12c01e05ac04f3f09f068c066ef6c0f48e1'
            '812f0e94df156fee6c0f4fe0812f0e94df1568ee6c0f4fe0812f0e94df156bc0402f66ef6c0f812f0e94df15'
            'ee2031f04e2d6fee6c0f812f0e94df15dd2031f04d2d68ee6c0f812f0e94df15ff2009f452c060ee6c0f41e4'
            '8d2f0e949f146aed6c0f40e08d2f0e946f1564ed6c0f4fe38d2f0e949f1462ed6c0f4f2d8d2f0e946f1539c0'
            '0f2ef3e0ff2ef02d6894dd24d3f86894ee24e1f801e006c0f12cd12c6894ee24e2f806e0dfefd10f41e06c2f'
            '8d2f0e946f154ee36bef6c0f8d2f0e949f14002309f4b2cfabcfdfefd10f41e06c2f8d2f0e946f154ee36bef'
            '6c0f8d2f0e949f14f12c6894dd24d3f86894ee24e1f801e095cf'
        ),
        "rf_disp_round": {
            "addr": 0x10A82,
            "end": 0x10AA0,
            "orig_hex": '982f987f877029f4f801e056f94c90832fc0f801e056f94c985f908329c0',
            "exit": 0x10AF2,
            "use_y": False,
            "idx_reg": 16,
        },
        "cfn_hl_orig": '2d2f30e0',
        "fec_up_cave": {
            "start": 0xD15C,
            "end": 0xD2D0,
            "exit": 0xD654,
            "orig_hex": (
                '223109f441c0f8f4283009f45bc078f4223009f469c020f4222309f46ac0a5c0243009f45bc0263009f452c0'
                '9ec02c30e9f120f42a3009f43fc097c02e3081f1203141f192c0263f09f471c078f4203f09f47fc020f42e3e'
                '09f481c086c0223f09f471c0243f09f468c07fc02a3f09f452c020f4283f09f454c077c02c3f09f444c02e3f'
                'e1f171c0fc01eb53f24d20e1208332c2fc01eb53f24d2ee020832cc2fc01eb53f24d2ce0208326c2fc01eb53'
                'f24d2ae0208320c2fc01eb53f24d28e020831ac2fc01eb53f24d26e0208314c2fc01eb53f24d24e020830ec2'
                'fc01eb53f24d22e0208308c2fc01eb53f24d108203c2fc01eb53f24d2eef2083fdc1fc01eb53f24d2cef2083'
                'f7c1fc01eb53f24d2aef2083f1c1fc01eb53f24d28ef2083ebc1fc01eb53f24d26ef2083e5c1fc01eb53f24d'
                '24ef2083dfc1fc01eb53f24d22ef2083d9c1fc01eb53f24d20ef2083d3c1fc01eb53f24d2eee2083cdc1fc01'
                'eb53f24d2eee2083c7c1fc01eb53f24d1082c2c1'
            ),
        },
        "fec_dn_cave": {
            "start": 0xDE30,
            "end": 0xDF9A,
            "exit": 0xE30C,
            "orig_hex": (
                '223109f4a7c010f5283009f485c078f4223009f46fc020f4222309f465c0a0c0243009f46dc0263009f470c0'
                '99c02c3009f47ec020f42a3009f474c091c02e3009f47cc0203109f47fc08ac0263f79f158f4203fd1f018f4'
                '2e3e89f081c0223fd1f0243ff1f07cc02a3f69f118f4283f21f176c02c3f69f12e3f89f171c0fc01eb53f24d'
                '20ef208329c2fc01eb53f24d22ef208323c2fc01eb53f24d24ef20831dc2fc01eb53f24d26ef208317c2fc01'
                'eb53f24d28ef208311c2fc01eb53f24d2aef20830bc2fc01eb53f24d2cef208305c2fc01eb53f24d2eef2083'
                'ffc1fc01eb53f24d1082fac1fc01eb53f24d22e02083f4c1fc01eb53f24d24e02083eec1fc01eb53f24d26e0'
                '2083e8c1fc01eb53f24d28e02083e2c1fc01eb53f24d2ae02083dcc1fc01eb53f24d2ce02083d6c1fc01eb53'
                'f24d2ee02083d0c1fc01eb53f24d20e12083cac1fc01eb53f24d22e12083c4c1fc01eb53f24d22e12083bec1'
                'fc01eb53f24d1082b9c1'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x3729,
        "bss_total_ext": 54,
        "ch_ram": 0x2DE3,
        "set_ch_addr": 0x10528,
        "set_ch_body_start": 0x10530,
        "set_ch_body_end": 0x10552,
        "set_ch_body_orig": 'fe01e957f34d60818de0e3ddfe01e959f34d60818ee0ddddc95bd34d68818fe0d8dd',
        "f2_tbl": 0x2C87,
        "f1_tbl": 0x2C67,
        "f0_tbl": 0x2C47,
        "tx_fifo_addr": 0x10270,
        "tx_fifo_orig": '462fbc018fe7bace',
        "write_burst_fn": 0xFFEC,
        "rx_fifo_addr": 0x1027A,
        "rx_fifo_orig": '462fbc018fefd6ce',
        "read_burst_fn": 0x1002E,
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
