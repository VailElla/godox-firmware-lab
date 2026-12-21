# -*- coding: utf-8 -*-
"""Godox V860IIO V1.4（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能扩展补丁模块。

100% 保留原版 C.Fn `LIGHT` 不劫持；扩展 C.Fn 菜单新增独立 `KEY` 项（SRAM `0x3876`，`OFF`/`ON`/`AR` 抗重放三态，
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
    "id": 'v860iio',
    "name": 'Godox V860IIO',
    "kind": 'flash',
    "model": 'V860IIO',
    "firmware_version": 'V9.1.2',
    "filename": 'V860IIO_V1.4.fri',
    "fri_size": 0x32FB6,
    "fri_sha256": 'bacbbb78674d3a697032bdca11fa5be3e0c68eaea0bfdedcd98772c86e91f385',
    "fri_model": 'V860IIO',
    "arch_flag": 0,
    "payload_size": 0x121EC,
    "mode": 'cfn',
    "sync_fn": 0xF306,
    "sync_end": 0xF33A,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e944989c62f672f84e0e4dd6c2f85e0e1dd84e190e0f8dc83e39ddd88ee'
        '93e0f3dccf910895'
    ),
    "div_fn": 0x11292,
    "write_reg_fn": 0xEEE8,
    "delay_fn": 0xED1C,
    "write_cmd_fn": 0xEE6A,
    "settings_base": 0x374E,
    "id_idx": 7,
    "id_addr": 0x3755,
    "flag_idx": 9,
    "flag_addr": 0x3876,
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
        "df": 0x113A4,
        "oem_max_pwr": 42,
        "oem_max_idx": 21,
        "od11_flag": 0x3874,
        "last_pwr_ram": 0x3875,
        "p2i_addr": 0x6C00,
        "p2i_end": 0x6CCC,
        "p2i_orig_hex": (
            '90e08b32910508f05ec0fc018827ec53fc4f8f4f0c94ae8910929f37089581e080939f37089582e080939f37'
            '089583e080939f37089584e080939f37089585e080939f37089586e080939f37089587e080939f37089588e0'
            '80939f37089589e080939f3708958ae080939f3708958be080939f3708958ce080939f3708958de080939f37'
            '08958ee080939f3708958fe080939f37089580e180939f37089581e180939f37089582e180939f37089583e1'
            '80939f37089584e180939f37089585e180939f37089510929f370895'
        ),
        "idx_ram": 0x379F,
        "pwr_arr": 0x3789,
        "disp_arr": 0x37B3,
        "vcap_addr": 0x377C,
        "tbl2_ram": None,
        "full_us": 0x159A,
        "low_us": [51, 48, 45, 42, 39, 37, 34, 32, 30],
        "low_us2": None,
        "pulse_out_lo": 0x2F72,
        "normal_m_entry": 0x7A6A,
        "bss_cpi": {"addr": 0x1728, "orig_hex": 'a437'},
        "normal_m_p2i_sites": [
            {"addr": 0x71C2, "orig_hex": '1edd'},
            {"addr": 0x71DE, "orig_hex": '10dd'},
            {"addr": 0x71E6, "orig_hex": '0cdd'},
            {"addr": 0x741A, "orig_hex": 'f2db'},
            {"addr": 0x7432, "orig_hex": 'e6db'},
            {"addr": 0x743A, "orig_hex": 'e2db'},
            {"addr": 0x756A, "orig_hex": '4adb'},
            {"addr": 0x770E, "orig_hex": '78da'},
            {"addr": 0x7726, "orig_hex": '6cda'},
            {"addr": 0x772E, "orig_hex": '68da'},
            {"addr": 0x786A, "orig_hex": 'cad9'},
            {"addr": 0x7A76, "orig_hex": 'c4d8'},
        ],
        "vcap_load": {"addr": 0x7A8A, "orig_hex": 'e0917c37f0917d37'},
        "clamp": {"addr": 0x7AC0, "orig_hex": '2e3a85e138074105510508f4e901'},
        "t01_hook": None,
        "dial_up": {
            "start": 0xB236,
            "end": 0xB40E,
            "exit": 0xBA2C,
            "gr_ram": 0x2ED7,
            "orig_hex": (
                '863109f492c040f58a3009f4b4c090f4843009f4c3c038f4882309f4ccc0823009f4c1c0d0c0863009f4b3c0'
                '883009f4a7c0c9c0803109f48bc038f48c3009f495c08e3009f489c0bec0823109f47bc0843109f46fc0b7c0'
                '823209f440c088f48c3109f44fc038f4883109f459c08a3109f44dc0a8c08e3109f43fc08032a1f1a2c08832'
                'c9f028f4843221f18632c9f09ac08a3261f08f3f09f095c0df01a757b84c8ae28c93ed54f84c8083a4c3e757'
                'f84c88e280839fc3e757f84c86e280839ac3df01a757b84c84e28c93ed54f84c808391c3e757f84c82e28083'
                '8cc3e757f84c80e2808387c3df01a757b84c8ee18c93ed54f84c80837ec3e757f84c8ce1808379c3e757f84c'
                '8ae1808374c3df01a757b84c88e18c93ed54f84c80836bc3e757f84c86e1808366c3e757f84c84e1808361c3'
                'df01a757b84c82e18c93ed54f84c808358c3e757f84c80e1808353c3e757f84c8ee080834ec3df01a757b84c'
                '8ce08c93ed54f84c808345c3e757f84c8ae0808340c3e757f84c88e080833bc3df01a757b84c86e08c93ed54'
                'f84c808332c3e757f84c84e080832dc3e757f84c82e0808328c3df01a757b84c1c92ed54f84c108220c3df01'
                'a757b84c1c92ed54f84c108218c3df01a757b84c8ae28c93ed54f84c80830fc3'
            ),
        },
        "dial_dn": {
            "start": 0xBEB4,
            "end": 0xC094,
            "exit": 0xC6E4,
            "gr_ram": 0x2ED7,
            "orig_hex": (
                '863109f498c040f58a3009f4bac090f4843009f4c9c038f4882309f4d3c0823009f4cbc0d4c0863009f4b9c0'
                '883009f4b1c0cdc0803109f491c038f48c3009f49bc08e3009f493c0c2c0823109f481c0843109f479c0bbc0'
                '823209f446c088f48c3109f455c038f4883109f45fc08a3109f457c0acc08e3109f445c08032f1f1a6c08832'
                'f9f028f4843251f1863219f19ec08a3259f08f3f09f099c0df01a757b84c8c93ed54f84c8083c2c3333009f0'
                'bfc3df01a757b84c8fef8c93ed54f84c8083b6c3df01a757b84c8ae28c93ed54f84c8083adc3e757f84c88e2'
                '8083a8c3e757f84c86e28083a3c3df01a757b84c84e28c93ed54f84c80839ac3e757f84c82e2808395c3e757'
                'f84c80e2808390c3df01a757b84c8ee18c93ed54f84c808387c3e757f84c8ce1808382c3e757f84c8ae18083'
                '7dc3df01a757b84c88e18c93ed54f84c808374c3e757f84c86e180836fc3e757f84c84e180836ac3df01a757'
                'b84c82e18c93ed54f84c808361c3e757f84c80e180835cc3e757f84c8ee0808357c3df01a757b84c8ce08c93'
                'ed54f84c80834ec3e757f84c8ae0808349c3e757f84c88e0808344c3df01a757b84c86e08c93ed54f84c8083'
                '3bc3e757f84c84e0808336c3e757f84c82e0808331c3df01a757b84c8ae28c93ed54f84c808328c3'
            ),
        },
        "enc_eep": {
            "start": 0xF06A,
            "end": 0xF14C,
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
            "start": 0xF14C,
            "end": 0xF1A8,
            "orig_hex": (
                '8f3f61f1863460f5833460f58f3360f58c3360f5893360f5853360f5823360f58f3260f58b3260f5883260f5'
                '853260f5813260f58e3160f58b3160f5873160f5843160f5813160f58d3060f58a3060f5873060f5833060f5'
                '80e00895'
            ),
        },
        "m_disp_fn": 0x428C,
        "disp_page": 7,
        "big_digit_fn": 0x30E2,
        "slash_fn": 0x30E2,
        "after_dig": 0x43FE,
        "multi_ram": 0x2F99,
        "fb_addr": 0x2FAC,
        "disp_def": {"addr": 0x431C, "orig_hex": '8ae2fe01'},
        "case_0": {"addr": 0x43EC, "orig_hex": '40e001e0'},
        "ui_hook": {"addr": 0x5DC2, "orig_hex": '0e948267', "resume_pc": 0xCF04, "sub_ram": 0x37AC, "cfn_open_ram": 0x2F68},
        "bss_hi": {"addr": 0x171E, "reg": 18, "orig_val": 56, "orig_hex": '28e3'},
        "extra_vcap_clamps": [
            {"entry": 0x71B6, "vcap": 0x720E, "clamp": 0x7244},
            {"entry": 0x740E, "vcap": 0x745C, "clamp": 0x7492},
            {"entry": 0x755E, "vcap": 0x759A, "clamp": 0x75D0},
            {"entry": 0x7702, "vcap": 0x7750, "clamp": 0x7786},
            {"entry": 0x785E, "vcap": 0x7884, "clamp": 0x78BA},
        ],
    },
    "flash_ext": {
        "kind": 'famb',
        "cfn_count_orig": 9,
        "cfn_sel_ram": 0x2F3D,
        "key_ram": 0x3876,
        "ext_gr_ram": 0x3877,
        "opt_ram": None,
        "wireless_ram": 0x3794,
        "gr_ram": 0x37A2,
        "gr_1based": True,
        "sw_cave": {
            "start": 0x0788,
            "end": 0x07DE,
            "orig_hex": (
                '5f3663365b36633657366336533663364f3663364b36633647366336433663363f3663363b36633637366336'
                '333663362f3663362b36633627366336233663361f3663361b36633617366336133663360f3663360c36'
            ),
        },
        "extra_caves": [
            {
                "start": 0xB000,
                "end": 0xB206,
                "orig_hex": (
                    '09f49dc040f52a3009f4c5c090f4243009f4d7c038f4222309f4e2c0223009f4d6c0e7c0263009f4c6c02830'
                    '09f4b9c0e0c0203109f499c038f42c3009f4a5c02e3009f498c0d5c0223109f488c0243109f47bc0cec02232'
                    '09f445c088f42c3109f457c038f4283109f463c02a3109f456c0bfc02e3109f446c02032d1f1b9c02832d9f0'
                    '28f4243241f12632e1f0b1c02a3269f02f3f09f0acc0fc01e757f84c2ae22083fc01ed54f84c2083bfc4fc01'
                    'e757f84c28e22083b9c4fc01e757f84c26e22083b3c4fc01e757f84c24e22083fc01ed54f84c2083a9c4fc01'
                    'e757f84c22e22083a3c4fc01e757f84c20e220839dc4fc01e757f84c2ee12083fc01ed54f84c208393c4fc01'
                    'e757f84c2ce120838dc4fc01e757f84c2ae1208387c4fc01e757f84c28e12083fc01ed54f84c20837dc4fc01'
                    'e757f84c26e1208377c4fc01e757f84c24e1208371c4fc01e757f84c22e12083fc01ed54f84c208367c4fc01'
                    'e757f84c20e1208361c4fc01e757f84c2ee020835bc4fc01e757f84c2ce02083fc01ed54f84c208351c4fc01'
                    'e757f84c2ae020834bc4fc01e757f84c28e0208345c4fc01e757f84c26e02083fc01ed54f84c20833bc4fc01'
                    'e757f84c24e0208335c4fc01e757f84c22e020832fc4fc01e757f84c1082fc01ed54f84c108226c4fc01e757'
                    'f84c1082fc01ed54f84c10821dc4fc01e757f84c2ae22083fc01ed54f84c208313c4'
                ),
            },
            {
                "start": 0xBC74,
                "end": 0xBE84,
                "orig_hex": (
                    '09f4a4c040f52a3009f4ccc090f4243009f4dec038f4222309f4eac0223009f4e1c0ecc0263009f4cdc02830'
                    '09f4c4c0e5c0203109f4a0c038f42c3009f4acc02e3009f4a3c0dac0223109f48fc0243109f486c0d3c02232'
                    '09f44cc090f42c3109f45ec038f4283109f46ac02a3109f461c0c4c02e3109f44dc0203209f444c0bdc02832'
                    '09f128f4243271f1263231f1b5c02a3261f02f3f09f0b0c0fc01e757f84c2083fc01ed54f84c2083e1c43330'
                    '09f0dec4fc01e757f84c2fef2083fc01ed54f84c2083d4c4fc01e757f84c2ae22083fc01ed54f84c2083cac4'
                    'fc01e757f84c28e22083c4c4fc01e757f84c26e22083bec4fc01e757f84c24e22083fc01ed54f84c2083b4c4'
                    'fc01e757f84c22e22083aec4fc01e757f84c20e22083a8c4fc01e757f84c2ee12083fc01ed54f84c20839ec4'
                    'fc01e757f84c2ce1208398c4fc01e757f84c2ae1208392c4fc01e757f84c28e12083fc01ed54f84c208388c4'
                    'fc01e757f84c26e1208382c4fc01e757f84c24e120837cc4fc01e757f84c22e12083fc01ed54f84c208372c4'
                    'fc01e757f84c20e120836cc4fc01e757f84c2ee0208366c4fc01e757f84c2ce02083fc01ed54f84c20835cc4'
                    'fc01e757f84c2ae0208356c4fc01e757f84c28e0208350c4fc01e757f84c26e02083fc01ed54f84c208346c4'
                    'fc01e757f84c24e0208340c4fc01e757f84c22e020833ac4fc01e757f84c2ae22083fc01ed54f84c208330c4'
                ),
            },
        ],
        "master_dial_up": {"addr": 0xAFFE, "orig_hex": '2631'},
        "master_dial_dn": {"addr": 0xBC72, "orig_hex": '2631'},
        "draw_char_fn": 0x2C84,
        "draw_sym_fn": 0x27A2,
        "draw_sm_fn": 0x2942,
        "draw_mid_fn": 0x2A22,
        "draw_big_gr_fn": 0x3074,
        "ver_addr": 0x49EC,
        "ver_orig": (
            '4fe168e28be00e94421648e261e28be00e94421645e36ae18be00e94421641e061e18be00e94421640e46ae0'
            '8be00e94421644e067e08be00e944216'
        ),
        "master_tx_sites": [],
        "slave_rx_sites": [
            {
                "addr": 0x3C98,
                "end": 0x3CCA,
                "page": 6,
                "xs": [95, 89, 84, 78, 72],
                "fn": 0x27A2,
                "orig_hex": (
                    '4ce16fe586e00e94d11345e169e586e00e94d1134ae064e586e00e94d1134fe16ee486e00e94d1134ee068e4'
                    '86e00e94d113'
                ),
            },
        ],
        "cfn_disp_entry": 0x49D8,
        "cfn_page_reg": 24,
        "cfn_hl": 0x4FC8,
        "cfn_sb_lds": 0x4F4A,
        "cfn_sb_reg": 22,
        "cfn_sb_orig": '60913d2f',
        "cfn_up_wrap": 0xAEF4,
        "cfn_dn_wrap": 0xBB58,
        "cfn_val_up": 0xAF0A,
        "cfn_val_up_orig": '80913d2f',
        "cfn_val_up_exit": 0xBB08,
        "cfn_val_dn": 0xBB6E,
        "cfn_val_dn_orig": '80913d2f',
        "cfn_val_dn_exit": 0xC7AC,
        "id_gate_start": 0xAF3E,
        "id_gate_ret": 0xBB08,
        "opt_btn": None,
        "ee_rd_fn": 0x17A6,
        "ee_wr_fn": 0x1820,
        "ee_reset_end": 0x60C4,
        "ee_reset_orig": 'df91cf91',
        "ee_load_end": 0x661E,
        "ee_load_orig": 'df91cf91',
        "ee_save_end": 0x6A2A,
        "ee_save_orig": 'cf911f91',
        "gr_btns": [
            {'addr': 0x0A48E, 'end': 0x0A49E, 'ret': True, 'orig_hex': '8091a2378f5f8093a237843008f065cf'},
            {'addr': 0x0A4C4, 'end': 0x0A4D4, 'ret': True, 'orig_hex': '8091a2378f5f8093a237843008f071cf'},
            {'addr': 0x0A41C, 'end': 0x0A432, 'ret': False, 'orig_hex': '8091a2378f5f843018f48093a23703c081e08093a237'},
        ],
        "draw_gr_fn": 0x3CEC,
        "draw_gr_sw": 0x3CF8,
        "draw_gr_sw_end": 0x3D38,
        "draw_gr_sw_orig": (
            '411103c048e0bad91bc0413019f440e0b5d916c0423019f441e0b0d911c0433019f442e0abd90cc0443019f4'
            '43e0a6d907c0453019f444e0a1d902c045e09ed9'
        ),
        "slave_gr_lds": [
            {"addr": 0x55C0, "orig_hex": '4091a237'},
            {"addr": 0x5964, "orig_hex": '4091a237'},
            {"addr": 0x599E, "orig_hex": '4091a237'},
        ],
        "rf_entry": 0xF43A,
        "rf_match": 0xF440,
        "rf_reg": 18,
        "rf_match_orig": '2091a23730e0275f3f4f',
        "rf_ok": 0xF452,
        "rf_rej": 0xF902,
        "spd_fn": 0x3E12,
        "spd_body_start": 0x3E24,
        "spd_done": 0x407A,
        "spd_body_orig": (
            '842f90e08932910508f0a4c0fc018827e75bfd4f8f4f0c94ae890f2ef7e0ff2ef02d6894dd24d3f86894ee24'
            'e1f801e0ebc00f2ef3e0ff2ef02dd12c6894ee24e2f806e0e1c00f2ef7e0ff2ef02dd12c6894ee24e2f806e0'
            'd7c0f12cd12c6894ee24e1f803e0d0c00f2ef3e0ff2ef02dd12c6894ee24e1f803e0c6c00f2ef7e0ff2ef02d'
            'd12c6894ee24e1f803e0bcc0f12cd12c0f2ef6e0ef2ef02d01e0b4c00f2ef3e0ff2ef02dd12c0f2ef6e0ef2e'
            'f02d01e0a9c00f2ef7e0ff2ef02dd12c0f2ef6e0ef2ef02d01e09ec0f12cd12ce12c08e099c00f2ef3e0ff2e'
            'f02dd12ce12c08e091c00f2ef7e0ff2ef02dd12ce12c08e089c0f12cd12ce12c04e084c00f2ef3e0ff2ef02d'
            'd12ce12c04e07cc00f2ef7e0ff2ef02dd12ce12c04e074c0f12cd12ce12c02e06fc00f2ef3e0ff2ef02dd12c'
            'e12c02e067c00f2ef7e0ff2ef02dd12ce12c02e05fc0f12cd12ce12c01e05ac04f3f09f068c066ef6c0f48e1'
            '812f0e9411156fee6c0f4fe0812f0e94111568ee6c0f4fe0812f0e9411156bc0402f66ef6c0f812f0e941115'
            'ee2031f04e2d6fee6c0f812f0e941115dd2031f04d2d68ee6c0f812f0e941115ff2009f452c060ee6c0f41e4'
            '8d2f0e94d1136aed6c0f40e08d2f0e94a11464ed6c0f4fe38d2f0e94d11362ed6c0f4f2d8d2f0e94a11439c0'
            '0f2ef3e0ff2ef02d6894dd24d3f86894ee24e1f801e006c0f12cd12c6894ee24e2f806e0dfefd10f41e06c2f'
            '8d2f0e94a1144ee36bef6c0f8d2f0e94d113002309f4b2cfabcfdfefd10f41e06c2f8d2f0e94a1144ee36bef'
            '6c0f8d2f0e94d113f12c6894dd24d3f86894ee24e1f801e095cf'
        ),
        "rf_disp_round": {
            "addr": 0xF878,
            "end": 0xF896,
            "orig_hex": '982f987f877029f4f801ed54f84c90832fc0f801ed54f84c985f908329c0',
            "exit": 0xF8E8,
            "use_y": False,
            "idx_reg": 16,
        },
        "cfn_hl_orig": '2d2f30e0',
        "fec_up_cave": {
            "start": 0xB534,
            "end": 0xB6A8,
            "exit": 0xBA2C,
            "orig_hex": (
                '223109f441c0f8f4283009f45bc078f4223009f469c020f4222309f46ac0a5c0243009f45bc0263009f452c0'
                '9ec02c30e9f120f42a3009f43fc097c02e3081f1203141f192c0263f09f471c078f4203f09f47fc020f42e3e'
                '09f481c086c0223f09f471c0243f09f468c07fc02a3f09f452c020f4283f09f454c077c02c3f09f444c02e3f'
                'e1f171c0fc01e05ef04d20e1208332c2fc01e05ef04d2ee020832cc2fc01e05ef04d2ce0208326c2fc01e05e'
                'f04d2ae0208320c2fc01e05ef04d28e020831ac2fc01e05ef04d26e0208314c2fc01e05ef04d24e020830ec2'
                'fc01e05ef04d22e0208308c2fc01e05ef04d108203c2fc01e05ef04d2eef2083fdc1fc01e05ef04d2cef2083'
                'f7c1fc01e05ef04d2aef2083f1c1fc01e05ef04d28ef2083ebc1fc01e05ef04d26ef2083e5c1fc01e05ef04d'
                '24ef2083dfc1fc01e05ef04d22ef2083d9c1fc01e05ef04d20ef2083d3c1fc01e05ef04d2eee2083cdc1fc01'
                'e05ef04d2eee2083c7c1fc01e05ef04d1082c2c1'
            ),
        },
        "fec_dn_cave": {
            "start": 0xC208,
            "end": 0xC372,
            "exit": 0xC6E4,
            "orig_hex": (
                '223109f4a7c010f5283009f485c078f4223009f46fc020f4222309f465c0a0c0243009f46dc0263009f470c0'
                '99c02c3009f47ec020f42a3009f474c091c02e3009f47cc0203109f47fc08ac0263f79f158f4203fd1f018f4'
                '2e3e89f081c0223fd1f0243ff1f07cc02a3f69f118f4283f21f176c02c3f69f12e3f89f171c0fc01e05ef04d'
                '20ef208329c2fc01e05ef04d22ef208323c2fc01e05ef04d24ef20831dc2fc01e05ef04d26ef208317c2fc01'
                'e05ef04d28ef208311c2fc01e05ef04d2aef20830bc2fc01e05ef04d2cef208305c2fc01e05ef04d2eef2083'
                'ffc1fc01e05ef04d1082fac1fc01e05ef04d22e02083f4c1fc01e05ef04d24e02083eec1fc01e05ef04d26e0'
                '2083e8c1fc01e05ef04d28e02083e2c1fc01e05ef04d2ae02083dcc1fc01e05ef04d2ce02083d6c1fc01e05e'
                'f04d2ee02083d0c1fc01e05ef04d20e12083cac1fc01e05ef04d22e12083c4c1fc01e05ef04d22e12083bec1'
                'fc01e05ef04d1082b9c1'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x3879,
        "bss_total_ext": 54,
        "ch_ram": 0x2F2E,
        "set_ch_addr": 0xF2C6,
        "set_ch_body_start": 0xF2CE,
        "set_ch_body_end": 0xF2F0,
        "set_ch_body_orig": 'fe01ea5ef14d60818de007defe01ea50f24d60818ee001deca52d24d68818fe0fcdd',
        "f2_tbl": 0x2E16,
        "f1_tbl": 0x2DF6,
        "f0_tbl": 0x2DD6,
        "tx_fifo_addr": 0xF056,
        "tx_fifo_orig": '462fbc018fe7bace',
        "write_burst_fn": 0xEDD2,
        "rx_fifo_addr": 0xF060,
        "rx_fifo_orig": '462fbc018fefd6ce',
        "read_burst_fn": 0xEE14,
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
