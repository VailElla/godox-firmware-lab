# -*- coding: utf-8 -*-
"""Godox V860IIS V1.7（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能扩展补丁模块。

100% 保留原版 C.Fn `LIGHT` 不劫持；扩展 C.Fn 菜单新增独立 `KEY` 项（SRAM `0x3809`，`OFF`/`ON`/`AR` 抗重放三态，
EEPROM Page 1 持久化） + 独立 C.Fn OPT 光控跳过开关，集成三层纵深抗重放（AVR SPECK-64/128 12B 滚动码 + 32-bit MAC + 4096 窗口 + KeeLoq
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
    "id": 'v860iis',
    "name": 'Godox V860IIS',
    "kind": 'flash',
    "model": 'V860IIS',
    "firmware_version": 'V9.1.2',
    "filename": 'V860IIS_V1.7.fri',
    "fri_size": 0x36CFA,
    "fri_sha256": '4d09e5ec63d3e9789b2bbb26ba250bafd4fffe9018d11dcfd92f4293d14c598c',
    "fri_model": 'V860IIS',
    "arch_flag": 0,
    "payload_size": 0x137B8,
    "mode": 'cfn',
    "sync_fn": 0xED90,
    "sync_end": 0xEDC4,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e942e94c62f672f84e0e4dd6c2f85e0e1dd84e190e0f8dc83e39ddd88ee'
        '93e0f3dccf910895'
    ),
    "div_fn": 0x1285C,
    "write_reg_fn": 0xE972,
    "delay_fn": 0xE7A6,
    "write_cmd_fn": 0xE8F4,
    "settings_base": 0x3742,
    "id_idx": 7,
    "id_addr": 0x3749,
    "flag_idx": 9,
    "flag_addr": 0x3809,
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
        "df": 0x1296E,
        "oem_max_pwr": 42,
        "oem_max_idx": 21,
        "od11_flag": 0x3807,
        "last_pwr_ram": 0x3808,
        "p2i_addr": 0x6C78,
        "p2i_end": 0x6D44,
        "p2i_orig_hex": (
            '90e08b32910508f05ec0fc018827ed53fc4f8f4f0c94939410929337089581e080939337089582e080939337'
            '089583e080939337089584e080939337089585e080939337089586e080939337089587e080939337089588e0'
            '80939337089589e08093933708958ae08093933708958be08093933708958ce08093933708958de080939337'
            '08958ee08093933708958fe080939337089580e180939337089581e180939337089582e180939337089583e1'
            '80939337089584e180939337089585e1809393370895109293370895'
        ),
        "idx_ram": 0x3793,
        "pwr_arr": 0x377D,
        "disp_arr": 0x37A7,
        "vcap_addr": 0x3770,
        "tbl2_ram": None,
        "full_us": 0x159A,
        "low_us": [51, 48, 45, 42, 39, 37, 34, 32, 30],
        "low_us2": None,
        "pulse_out_lo": 0x2F76,
        "normal_m_entry": 0x7B78,
        "bss_cpi": {"addr": 0x1778, "orig_hex": 'a730'},
        "normal_m_p2i_sites": [
            {"addr": 0x7248, "orig_hex": '17dd'},
            {"addr": 0x7264, "orig_hex": '09dd'},
            {"addr": 0x726C, "orig_hex": '05dd'},
            {"addr": 0x7528, "orig_hex": 'a7db'},
            {"addr": 0x7540, "orig_hex": '9bdb'},
            {"addr": 0x7548, "orig_hex": '97db'},
            {"addr": 0x7678, "orig_hex": 'ffda'},
            {"addr": 0x781C, "orig_hex": '2dda'},
            {"addr": 0x7834, "orig_hex": '21da'},
            {"addr": 0x783C, "orig_hex": '1dda'},
            {"addr": 0x7978, "orig_hex": '7fd9'},
            {"addr": 0x7B84, "orig_hex": '79d8'},
        ],
        "vcap_load": {"addr": 0x7B98, "orig_hex": 'e0917037f0917137'},
        "clamp": {"addr": 0x7BCE, "orig_hex": '2e3a85e138074105510508f4e901'},
        "t01_hook": None,
        "dial_up": {
            "start": 0xB696,
            "end": 0xB86E,
            "exit": 0xBE74,
            "gr_ram": 0x2EDB,
            "orig_hex": (
                '863109f492c040f58a3009f4b4c090f4843009f4c3c038f4882309f4ccc0823009f4c1c0d0c0863009f4b3c0'
                '883009f4a7c0c9c0803109f48bc038f48c3009f495c08e3009f489c0bec0823109f47bc0843109f46fc0b7c0'
                '823209f440c088f48c3109f44fc038f4883109f459c08a3109f44dc0a8c08e3109f43fc08032a1f1a2c08832'
                'c9f028f4843221f18632c9f09ac08a3261f08f3f09f095c0df01a358b84c8ae28c93e955f84c808398c3e358'
                'f84c88e2808393c3e358f84c86e280838ec3df01a358b84c84e28c93e955f84c808385c3e358f84c82e28083'
                '80c3e358f84c80e280837bc3df01a358b84c8ee18c93e955f84c808372c3e358f84c8ce180836dc3e358f84c'
                '8ae1808368c3df01a358b84c88e18c93e955f84c80835fc3e358f84c86e180835ac3e358f84c84e1808355c3'
                'df01a358b84c82e18c93e955f84c80834cc3e358f84c80e1808347c3e358f84c8ee0808342c3df01a358b84c'
                '8ce08c93e955f84c808339c3e358f84c8ae0808334c3e358f84c88e080832fc3df01a358b84c86e08c93e955'
                'f84c808326c3e358f84c84e0808321c3e358f84c82e080831cc3df01a358b84c1c92e955f84c108214c3df01'
                'a358b84c1c92e955f84c10820cc3df01a358b84c8ae28c93e955f84c808303c3'
            ),
        },
        "dial_dn": {
            "start": 0xC2FA,
            "end": 0xC4DA,
            "exit": 0xCB12,
            "gr_ram": 0x2EDB,
            "orig_hex": (
                '863109f498c040f58a3009f4bac090f4843009f4c9c038f4882309f4d3c0823009f4cbc0d4c0863009f4b9c0'
                '883009f4b1c0cdc0803109f491c038f48c3009f49bc08e3009f493c0c2c0823109f481c0843109f479c0bbc0'
                '823209f446c088f48c3109f455c038f4883109f45fc08a3109f457c0acc08e3109f445c08032f1f1a6c08832'
                'f9f028f4843251f1863219f19ec08a3259f08f3f09f099c0df01a358b84c8c93e955f84c8083b6c3333009f0'
                'b3c3df01a358b84c8fef8c93e955f84c8083aac3df01a358b84c8ae28c93e955f84c8083a1c3e358f84c88e2'
                '80839cc3e358f84c86e2808397c3df01a358b84c84e28c93e955f84c80838ec3e358f84c82e2808389c3e358'
                'f84c80e2808384c3df01a358b84c8ee18c93e955f84c80837bc3e358f84c8ce1808376c3e358f84c8ae18083'
                '71c3df01a358b84c88e18c93e955f84c808368c3e358f84c86e1808363c3e358f84c84e180835ec3df01a358'
                'b84c82e18c93e955f84c808355c3e358f84c80e1808350c3e358f84c8ee080834bc3df01a358b84c8ce08c93'
                'e955f84c808342c3e358f84c8ae080833dc3e358f84c88e0808338c3df01a358b84c86e08c93e955f84c8083'
                '2fc3e358f84c84e080832ac3e358f84c82e0808325c3df01a358b84c8ae28c93e955f84c80831cc3'
            ),
        },
        "enc_eep": {
            "start": 0xEAF4,
            "end": 0xEBD6,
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
            "start": 0xEBD6,
            "end": 0xEC32,
            "orig_hex": (
                '8f3f61f1863460f5833460f58f3360f58c3360f5893360f5853360f5823360f58f3260f58b3260f5883260f5'
                '853260f5813260f58e3160f58b3160f5873160f5843160f5813160f58d3060f58a3060f5873060f5833060f5'
                '80e00895'
            ),
        },
        "m_disp_fn": 0x4218,
        "disp_page": 7,
        "big_digit_fn": 0x3124,
        "slash_fn": 0x3124,
        "after_dig": 0x438A,
        "multi_ram": 0x2F8D,
        "fb_addr": 0x2FA0,
        "disp_def": {"addr": 0x42A8, "orig_hex": '8ae2fe01'},
        "case_0": {"addr": 0x4378, "orig_hex": '40e001e0'},
        "ui_hook": {"addr": 0x5E52, "orig_hex": '0e947569', "resume_pc": 0xD2EA, "sub_ram": 0x37A0, "cfn_open_ram": 0x2F6C},
        "bss_hi": {"addr": 0x176E, "reg": 18, "orig_val": 56, "orig_hex": '28e3'},
        "extra_vcap_clamps": [
            {"entry": 0x723C, "vcap": 0x7294, "clamp": 0x72CA},
            {"entry": 0x751C, "vcap": 0x756A, "clamp": 0x75A0},
            {"entry": 0x766C, "vcap": 0x76A8, "clamp": 0x76DE},
            {"entry": 0x7810, "vcap": 0x785E, "clamp": 0x7894},
            {"entry": 0x796C, "vcap": 0x7992, "clamp": 0x79C8},
        ],
    },
    "flash_ext": {
        "kind": 'famb',
        "cfn_count_orig": 9,
        "cfn_sel_ram": 0x2F41,
        "key_ram": 0x3809,
        "ext_gr_ram": 0x380A,
        "opt_ram": 0x380B,
        "wireless_ram": 0x3788,
        "gr_ram": 0x3796,
        "gr_1based": True,
        "sw_cave": {
            "start": 0x0786,
            "end": 0x07DC,
            "orig_hex": (
                '9b369f3697369f3693369f368f369f368b369f3687369f3683369f367f369f367b369f3677369f3673369f36'
                '6f369f366b369f3667369f3663369f365f369f365b369f3657369f3653369f364f369f364b369f364836'
            ),
        },
        "extra_caves": [
            {
                "start": 0xB460,
                "end": 0xB666,
                "orig_hex": (
                    '09f49dc040f52a3009f4c5c090f4243009f4d7c038f4222309f4e2c0223009f4d6c0e7c0263009f4c6c02830'
                    '09f4b9c0e0c0203109f499c038f42c3009f4a5c02e3009f498c0d5c0223109f488c0243109f47bc0cec02232'
                    '09f445c088f42c3109f457c038f4283109f463c02a3109f456c0bfc02e3109f446c02032d1f1b9c02832d9f0'
                    '28f4243241f12632e1f0b1c02a3269f02f3f09f0acc0fc01e358f84c2ae22083fc01e955f84c2083b3c4fc01'
                    'e358f84c28e22083adc4fc01e358f84c26e22083a7c4fc01e358f84c24e22083fc01e955f84c20839dc4fc01'
                    'e358f84c22e2208397c4fc01e358f84c20e2208391c4fc01e358f84c2ee12083fc01e955f84c208387c4fc01'
                    'e358f84c2ce1208381c4fc01e358f84c2ae120837bc4fc01e358f84c28e12083fc01e955f84c208371c4fc01'
                    'e358f84c26e120836bc4fc01e358f84c24e1208365c4fc01e358f84c22e12083fc01e955f84c20835bc4fc01'
                    'e358f84c20e1208355c4fc01e358f84c2ee020834fc4fc01e358f84c2ce02083fc01e955f84c208345c4fc01'
                    'e358f84c2ae020833fc4fc01e358f84c28e0208339c4fc01e358f84c26e02083fc01e955f84c20832fc4fc01'
                    'e358f84c24e0208329c4fc01e358f84c22e0208323c4fc01e358f84c1082fc01e955f84c10821ac4fc01e358'
                    'f84c1082fc01e955f84c108211c4fc01e358f84c2ae22083fc01e955f84c208307c4'
                ),
            },
            {
                "start": 0xC0BA,
                "end": 0xC2CA,
                "orig_hex": (
                    '09f4a4c040f52a3009f4ccc090f4243009f4dec038f4222309f4eac0223009f4e1c0ecc0263009f4cdc02830'
                    '09f4c4c0e5c0203109f4a0c038f42c3009f4acc02e3009f4a3c0dac0223109f48fc0243109f486c0d3c02232'
                    '09f44cc090f42c3109f45ec038f4283109f46ac02a3109f461c0c4c02e3109f44dc0203209f444c0bdc02832'
                    '09f128f4243271f1263231f1b5c02a3261f02f3f09f0b0c0fc01e358f84c2083fc01e955f84c2083d5c43330'
                    '09f0d2c4fc01e358f84c2fef2083fc01e955f84c2083c8c4fc01e358f84c2ae22083fc01e955f84c2083bec4'
                    'fc01e358f84c28e22083b8c4fc01e358f84c26e22083b2c4fc01e358f84c24e22083fc01e955f84c2083a8c4'
                    'fc01e358f84c22e22083a2c4fc01e358f84c20e220839cc4fc01e358f84c2ee12083fc01e955f84c208392c4'
                    'fc01e358f84c2ce120838cc4fc01e358f84c2ae1208386c4fc01e358f84c28e12083fc01e955f84c20837cc4'
                    'fc01e358f84c26e1208376c4fc01e358f84c24e1208370c4fc01e358f84c22e12083fc01e955f84c208366c4'
                    'fc01e358f84c20e1208360c4fc01e358f84c2ee020835ac4fc01e358f84c2ce02083fc01e955f84c208350c4'
                    'fc01e358f84c2ae020834ac4fc01e358f84c28e0208344c4fc01e358f84c26e02083fc01e955f84c20833ac4'
                    'fc01e358f84c24e0208334c4fc01e358f84c22e020832ec4fc01e358f84c2ae22083fc01e955f84c208324c4'
                ),
            },
        ],
        "master_dial_up": {"addr": 0xB45E, "orig_hex": '2631'},
        "master_dial_dn": {"addr": 0xC0B8, "orig_hex": '2631'},
        "draw_char_fn": 0x2CC6,
        "draw_sym_fn": 0x27E4,
        "draw_sm_fn": 0x2984,
        "draw_mid_fn": 0x2A64,
        "draw_big_gr_fn": 0x30B6,
        "ver_addr": 0x4978,
        "ver_orig": (
            '4fe168e28be00e94631648e261e28be00e94631645e36ae18be00e94631641e061e18be00e94631640e46ae0'
            '8be00e94631647e067e08be00e946316'
        ),
        "master_tx_sites": [],
        "slave_rx_sites": [
            {
                "addr": 0x3C26,
                "end": 0x3C58,
                "page": 6,
                "xs": [95, 89, 84, 78, 72],
                "fn": 0x27E4,
                "orig_hex": (
                    '4ce16fe586e00e94f21345e169e586e00e94f2134ae064e586e00e94f2134fe16ee486e00e94f2134ee068e4'
                    '86e00e94f213'
                ),
            },
        ],
        "cfn_disp_entry": 0x4964,
        "cfn_page_reg": 24,
        "cfn_hl": 0x4F36,
        "cfn_sb_lds": 0x4EB8,
        "cfn_sb_reg": 22,
        "cfn_sb_orig": '6091412f',
        "cfn_up_wrap": 0xB354,
        "cfn_dn_wrap": 0xBFA0,
        "cfn_val_up": 0xB36A,
        "cfn_val_up_orig": '8091412f',
        "cfn_val_up_exit": 0xBF50,
        "cfn_val_dn": 0xBFB6,
        "cfn_val_dn_orig": '8091412f',
        "cfn_val_dn_exit": 0xCBDA,
        "id_gate_start": 0xB39E,
        "id_gate_ret": 0xBF50,
        "opt_btn": {"addr": 0xAABE, "kind": 'sony', "orig_hex": '809188378f5f80938837'},
        "ee_rd_fn": 0x17F6,
        "ee_wr_fn": 0x1870,
        "ee_reset_end": 0x6154,
        "ee_reset_orig": 'df91cf91',
        "ee_load_end": 0x6696,
        "ee_load_orig": 'df91cf91',
        "ee_save_end": 0x6AA2,
        "ee_save_orig": 'cf911f91',
        "gr_btns": [
            {'addr': 0x0A8EE, 'end': 0x0A8FE, 'ret': True, 'orig_hex': '809196378f5f80939637843008f065cf'},
            {'addr': 0x0A924, 'end': 0x0A934, 'ret': True, 'orig_hex': '809196378f5f80939637843008f071cf'},
            {'addr': 0x0A87C, 'end': 0x0A892, 'ret': False, 'orig_hex': '809196378f5f843018f48093963703c081e080939637'},
        ],
        "draw_gr_fn": 0x3C7A,
        "draw_gr_sw": 0x3C86,
        "draw_gr_sw_end": 0x3CC6,
        "draw_gr_sw_orig": (
            '411103c048e014da1bc0413019f440e00fda16c0423019f441e00ada11c0433019f442e005da0cc0443019f4'
            '43e000da07c0453019f444e0fbd902c045e0f8d9'
        ),
        "slave_gr_lds": [
            {"addr": 0x5640, "orig_hex": '40919637'},
            {"addr": 0x59EA, "orig_hex": '40919637'},
            {"addr": 0x5A24, "orig_hex": '40919637'},
        ],
        "rf_entry": 0xEEC4,
        "rf_match": 0xEECA,
        "rf_reg": 18,
        "rf_match_orig": '2091963730e0275f3f4f',
        "rf_ok": 0xEEDC,
        "rf_rej": 0xF332,
        "spd_fn": 0x3DA0,
        "spd_body_start": 0x3DB2,
        "spd_done": 0x4008,
        "spd_body_orig": (
            '842f90e08932910508f0a4c0fc018827e75bfd4f8f4f0c9493940f2ef7e0ff2ef02d6894dd24d3f86894ee24'
            'e1f801e0ebc00f2ef3e0ff2ef02dd12c6894ee24e2f806e0e1c00f2ef7e0ff2ef02dd12c6894ee24e2f806e0'
            'd7c0f12cd12c6894ee24e1f803e0d0c00f2ef3e0ff2ef02dd12c6894ee24e1f803e0c6c00f2ef7e0ff2ef02d'
            'd12c6894ee24e1f803e0bcc0f12cd12c0f2ef6e0ef2ef02d01e0b4c00f2ef3e0ff2ef02dd12c0f2ef6e0ef2e'
            'f02d01e0a9c00f2ef7e0ff2ef02dd12c0f2ef6e0ef2ef02d01e09ec0f12cd12ce12c08e099c00f2ef3e0ff2e'
            'f02dd12ce12c08e091c00f2ef7e0ff2ef02dd12ce12c08e089c0f12cd12ce12c04e084c00f2ef3e0ff2ef02d'
            'd12ce12c04e07cc00f2ef7e0ff2ef02dd12ce12c04e074c0f12cd12ce12c02e06fc00f2ef3e0ff2ef02dd12c'
            'e12c02e067c00f2ef7e0ff2ef02dd12ce12c02e05fc0f12cd12ce12c01e05ac04f3f09f068c066ef6c0f48e1'
            '812f0e9432156fee6c0f4fe0812f0e94321568ee6c0f4fe0812f0e9432156bc0402f66ef6c0f812f0e943215'
            'ee2031f04e2d6fee6c0f812f0e943215dd2031f04d2d68ee6c0f812f0e943215ff2009f452c060ee6c0f41e4'
            '8d2f0e94f2136aed6c0f40e08d2f0e94c21464ed6c0f4fe38d2f0e94f21362ed6c0f4f2d8d2f0e94c21439c0'
            '0f2ef3e0ff2ef02d6894dd24d3f86894ee24e1f801e006c0f12cd12c6894ee24e2f806e0dfefd10f41e06c2f'
            '8d2f0e94c2144ee36bef6c0f8d2f0e94f213002309f4b2cfabcfdfefd10f41e06c2f8d2f0e94c2144ee36bef'
            '6c0f8d2f0e94f213f12c6894dd24d3f86894ee24e1f801e095cf'
        ),
        "rf_disp_round": {
            "addr": 0xF2A8,
            "end": 0xF2C6,
            "orig_hex": '982f987f877029f4f801e955f84c90832fc0f801e955f84c985f908329c0',
            "exit": 0xF318,
            "use_y": False,
            "idx_reg": 16,
        },
        "cfn_hl_orig": '2d2f30e0',
        "fec_up_cave": {
            "start": 0xB97C,
            "end": 0xBAF0,
            "exit": 0xBE74,
            "orig_hex": (
                '223109f441c0f8f4283009f45bc078f4223009f469c020f4222309f46ac0a5c0243009f45bc0263009f452c0'
                '9ec02c30e9f120f42a3009f43fc097c02e3081f1203141f192c0263f09f471c078f4203f09f47fc020f42e3e'
                '09f481c086c0223f09f471c0243f09f468c07fc02a3f09f452c020f4283f09f454c077c02c3f09f444c02e3f'
                'e1f171c0fc01ec5df04d20e1208332c2fc01ec5df04d2ee020832cc2fc01ec5df04d2ce0208326c2fc01ec5d'
                'f04d2ae0208320c2fc01ec5df04d28e020831ac2fc01ec5df04d26e0208314c2fc01ec5df04d24e020830ec2'
                'fc01ec5df04d22e0208308c2fc01ec5df04d108203c2fc01ec5df04d2eef2083fdc1fc01ec5df04d2cef2083'
                'f7c1fc01ec5df04d2aef2083f1c1fc01ec5df04d28ef2083ebc1fc01ec5df04d26ef2083e5c1fc01ec5df04d'
                '24ef2083dfc1fc01ec5df04d22ef2083d9c1fc01ec5df04d20ef2083d3c1fc01ec5df04d2eee2083cdc1fc01'
                'ec5df04d2eee2083c7c1fc01ec5df04d1082c2c1'
            ),
        },
        "fec_dn_cave": {
            "start": 0xC636,
            "end": 0xC7A0,
            "exit": 0xCB12,
            "orig_hex": (
                '223109f4a7c010f5283009f485c078f4223009f46fc020f4222309f465c0a0c0243009f46dc0263009f470c0'
                '99c02c3009f47ec020f42a3009f474c091c02e3009f47cc0203109f47fc08ac0263f79f158f4203fd1f018f4'
                '2e3e89f081c0223fd1f0243ff1f07cc02a3f69f118f4283f21f176c02c3f69f12e3f89f171c0fc01ec5df04d'
                '20ef208329c2fc01ec5df04d22ef208323c2fc01ec5df04d24ef20831dc2fc01ec5df04d26ef208317c2fc01'
                'ec5df04d28ef208311c2fc01ec5df04d2aef20830bc2fc01ec5df04d2cef208305c2fc01ec5df04d2eef2083'
                'ffc1fc01ec5df04d1082fac1fc01ec5df04d22e02083f4c1fc01ec5df04d24e02083eec1fc01ec5df04d26e0'
                '2083e8c1fc01ec5df04d28e02083e2c1fc01ec5df04d2ae02083dcc1fc01ec5df04d2ce02083d6c1fc01ec5d'
                'f04d2ee02083d0c1fc01ec5df04d20e12083cac1fc01ec5df04d22e12083c4c1fc01ec5df04d22e12083bec1'
                'fc01ec5df04d1082b9c1'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x380C,
        "bss_total_ext": 54,
        "ch_ram": 0x2F32,
        "set_ch_addr": 0xED50,
        "set_ch_body_start": 0xED58,
        "set_ch_body_end": 0xED7A,
        "set_ch_body_orig": 'fe01ee50f24d60818de007defe01ee52f24d60818ee001dece54d24d68818fe0fcdd',
        "f2_tbl": 0x2DF2,
        "f1_tbl": 0x2DD2,
        "f0_tbl": 0x2DB2,
        "tx_fifo_addr": 0xEAE0,
        "tx_fifo_orig": '462fbc018fe7bace',
        "write_burst_fn": 0xE85C,
        "rx_fifo_addr": 0xEAEA,
        "rx_fifo_orig": '462fbc018fefd6ce',
        "read_burst_fn": 0xE89E,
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
