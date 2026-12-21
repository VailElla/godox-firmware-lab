# -*- coding: utf-8 -*-
"""Godox TT685O V1.2（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能扩展补丁模块。

100% 保留原版 C.Fn `LIGHT` 不劫持；扩展 C.Fn 菜单新增独立 `KEY` 项（SRAM `0x3674`，`OFF`/`ON`/`AR` 抗重放三态，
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
    "id": 'tt685o',
    "name": 'Godox TT685O',
    "kind": 'flash',
    "model": 'TT685O',
    "firmware_version": 'V9.1.2',
    "filename": 'TT685O_V1.2.fri',
    "fri_size": 0x31C1A,
    "fri_sha256": '693cb81108f0c695c2255c25922f5d1f937e9ca39e011f03f02ac2b7c427622a',
    "fri_model": 'TT685O',
    "arch_flag": 0,
    "payload_size": 0x11AF6,
    "mode": 'cfn',
    "sync_fn": 0xEE64,
    "sync_end": 0xEE98,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e94ce86c62f672f84e0e4dd6c2f85e0e1dd84e190e0f8dc83e39ddd88ee'
        '93e0f3dccf910895'
    ),
    "div_fn": 0x10D9C,
    "write_reg_fn": 0xEA46,
    "delay_fn": 0xE87A,
    "write_cmd_fn": 0xE9C8,
    "settings_base": 0x354C,
    "id_idx": 7,
    "id_addr": 0x3553,
    "flag_idx": 9,
    "flag_addr": 0x3674,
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
        "df": 0x10EAE,
        "oem_max_pwr": 42,
        "oem_max_idx": 21,
        "od11_flag": 0x3672,
        "last_pwr_ram": 0x3673,
        "p2i_addr": 0x6B4C,
        "p2i_end": 0x6C18,
        "p2i_orig_hex": (
            '90e08b32910508f05ec0fc018827ec53fc4f8f4f0c94338710929d35089581e080939d35089582e080939d35'
            '089583e080939d35089584e080939d35089585e080939d35089586e080939d35089587e080939d35089588e0'
            '80939d35089589e080939d3508958ae080939d3508958be080939d3508958ce080939d3508958de080939d35'
            '08958ee080939d3508958fe080939d35089580e180939d35089581e180939d35089582e180939d35089583e1'
            '80939d35089584e180939d35089585e180939d35089510929d350895'
        ),
        "idx_ram": 0x359D,
        "pwr_arr": 0x3587,
        "disp_arr": 0x35B1,
        "vcap_addr": 0x357A,
        "tbl2_ram": None,
        "full_us": 0x159A,
        "low_us": [51, 48, 45, 42, 39, 37, 34, 32, 30],
        "low_us2": None,
        "pulse_out_lo": 0x2D70,
        "normal_m_entry": 0x7874,
        "bss_cpi": {"addr": 0x1728, "orig_hex": 'a237'},
        "normal_m_p2i_sites": [
            {"addr": 0x710E, "orig_hex": '1edd'},
            {"addr": 0x7126, "orig_hex": '12dd'},
            {"addr": 0x712E, "orig_hex": '0edd'},
            {"addr": 0x7362, "orig_hex": 'f4db'},
            {"addr": 0x737A, "orig_hex": 'e8db'},
            {"addr": 0x7382, "orig_hex": 'e4db'},
            {"addr": 0x7518, "orig_hex": '19db'},
            {"addr": 0x7530, "orig_hex": '0ddb'},
            {"addr": 0x7538, "orig_hex": '09db'},
            {"addr": 0x7674, "orig_hex": '6bda'},
            {"addr": 0x7880, "orig_hex": '65d9'},
        ],
        "vcap_load": {"addr": 0x7894, "orig_hex": 'e0917a35f0917b35'},
        "clamp": {"addr": 0x78CA, "orig_hex": '2e3a85e138074105510508f4e901'},
        "t01_hook": None,
        "dial_up": {
            "start": 0xADCA,
            "end": 0xAFA2,
            "exit": 0xB5C0,
            "gr_ram": 0x2CD8,
            "orig_hex": (
                '863109f492c040f58a3009f4b4c090f4843009f4c3c038f4882309f4ccc0823009f4c1c0d0c0863009f4b3c0'
                '883009f4a7c0c9c0803109f48bc038f48c3009f495c08e3009f489c0bec0823109f47bc0843109f46fc0b7c0'
                '823209f440c088f48c3109f44fc038f4883109f459c08a3109f44dc0a8c08e3109f43fc08032a1f1a2c08832'
                'c9f028f4843221f18632c9f09ac08a3261f08f3f09f095c0df01a957ba4c8ae28c93ef54fa4c8083a4c3e957'
                'fa4c88e280839fc3e957fa4c86e280839ac3df01a957ba4c84e28c93ef54fa4c808391c3e957fa4c82e28083'
                '8cc3e957fa4c80e2808387c3df01a957ba4c8ee18c93ef54fa4c80837ec3e957fa4c8ce1808379c3e957fa4c'
                '8ae1808374c3df01a957ba4c88e18c93ef54fa4c80836bc3e957fa4c86e1808366c3e957fa4c84e1808361c3'
                'df01a957ba4c82e18c93ef54fa4c808358c3e957fa4c80e1808353c3e957fa4c8ee080834ec3df01a957ba4c'
                '8ce08c93ef54fa4c808345c3e957fa4c8ae0808340c3e957fa4c88e080833bc3df01a957ba4c86e08c93ef54'
                'fa4c808332c3e957fa4c84e080832dc3e957fa4c82e0808328c3df01a957ba4c1c92ef54fa4c108220c3df01'
                'a957ba4c1c92ef54fa4c108218c3df01a957ba4c8ae28c93ef54fa4c80830fc3'
            ),
        },
        "dial_dn": {
            "start": 0xBA48,
            "end": 0xBC28,
            "exit": 0xC278,
            "gr_ram": 0x2CD8,
            "orig_hex": (
                '863109f498c040f58a3009f4bac090f4843009f4c9c038f4882309f4d3c0823009f4cbc0d4c0863009f4b9c0'
                '883009f4b1c0cdc0803109f491c038f48c3009f49bc08e3009f493c0c2c0823109f481c0843109f479c0bbc0'
                '823209f446c088f48c3109f455c038f4883109f45fc08a3109f457c0acc08e3109f445c08032f1f1a6c08832'
                'f9f028f4843251f1863219f19ec08a3259f08f3f09f099c0df01a957ba4c8c93ef54fa4c8083c2c3333009f0'
                'bfc3df01a957ba4c8fef8c93ef54fa4c8083b6c3df01a957ba4c8ae28c93ef54fa4c8083adc3e957fa4c88e2'
                '8083a8c3e957fa4c86e28083a3c3df01a957ba4c84e28c93ef54fa4c80839ac3e957fa4c82e2808395c3e957'
                'fa4c80e2808390c3df01a957ba4c8ee18c93ef54fa4c808387c3e957fa4c8ce1808382c3e957fa4c8ae18083'
                '7dc3df01a957ba4c88e18c93ef54fa4c808374c3e957fa4c86e180836fc3e957fa4c84e180836ac3df01a957'
                'ba4c82e18c93ef54fa4c808361c3e957fa4c80e180835cc3e957fa4c8ee0808357c3df01a957ba4c8ce08c93'
                'ef54fa4c80834ec3e957fa4c8ae0808349c3e957fa4c88e0808344c3df01a957ba4c86e08c93ef54fa4c8083'
                '3bc3e957fa4c84e0808336c3e957fa4c82e0808331c3df01a957ba4c8ae28c93ef54fa4c808328c3'
            ),
        },
        "enc_eep": {
            "start": 0xEBC8,
            "end": 0xECAA,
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
            "start": 0xECAA,
            "end": 0xED06,
            "orig_hex": (
                '8f3f61f1863460f5833460f58f3360f58c3360f5893360f5853360f5823360f58f3260f58b3260f5883260f5'
                '853260f5813260f58e3160f58b3160f5873160f5843160f5813160f58d3060f58a3060f5873060f5833060f5'
                '80e00895'
            ),
        },
        "m_disp_fn": 0x41D8,
        "disp_page": 7,
        "big_digit_fn": 0x3030,
        "slash_fn": 0x3030,
        "after_dig": 0x434A,
        "multi_ram": 0x2D97,
        "fb_addr": 0x2DAA,
        "disp_def": {"addr": 0x4268, "orig_hex": '8ae2fe01'},
        "case_0": {"addr": 0x4338, "orig_hex": '40e001e0'},
        "ui_hook": {"addr": 0x5D00, "orig_hex": '0e944c65', "resume_pc": 0xCA98, "sub_ram": 0x35AA, "cfn_open_ram": 0x2D67},
        "bss_hi": {"addr": 0x171E, "reg": 18, "orig_val": 54, "orig_hex": '26e3'},
        "extra_vcap_clamps": [
            {"entry": 0x7102, "vcap": 0x7156, "clamp": 0x718C},
            {"entry": 0x7356, "vcap": 0x73A4, "clamp": 0x73DA},
            {"entry": 0x750C, "vcap": 0x755A, "clamp": 0x7590},
            {"entry": 0x7668, "vcap": 0x768E, "clamp": 0x76C4},
        ],
    },
    "flash_ext": {
        "kind": 'famb',
        "cfn_count_orig": 9,
        "cfn_sel_ram": 0x2D3D,
        "key_ram": 0x3674,
        "ext_gr_ram": 0x3675,
        "opt_ram": None,
        "wireless_ram": 0x3592,
        "gr_ram": 0x35A0,
        "gr_1based": True,
        "sw_cave": {
            "start": 0x0788,
            "end": 0x07DE,
            "orig_hex": (
                '0536093601360936fd350936f9350936f5350936f1350936ed350936e9350936e5350936e1350936dd350936'
                'd9350936d5350936d1350936cd350936c9350936c5350936c1350936bd350936b9350936b5350936b235'
            ),
        },
        "extra_caves": [
            {
                "start": 0xAB94,
                "end": 0xAD9A,
                "orig_hex": (
                    '09f49dc040f52a3009f4c5c090f4243009f4d7c038f4222309f4e2c0223009f4d6c0e7c0263009f4c6c02830'
                    '09f4b9c0e0c0203109f499c038f42c3009f4a5c02e3009f498c0d5c0223109f488c0243109f47bc0cec02232'
                    '09f445c088f42c3109f457c038f4283109f463c02a3109f456c0bfc02e3109f446c02032d1f1b9c02832d9f0'
                    '28f4243241f12632e1f0b1c02a3269f02f3f09f0acc0fc01e957fa4c2ae22083fc01ef54fa4c2083bfc4fc01'
                    'e957fa4c28e22083b9c4fc01e957fa4c26e22083b3c4fc01e957fa4c24e22083fc01ef54fa4c2083a9c4fc01'
                    'e957fa4c22e22083a3c4fc01e957fa4c20e220839dc4fc01e957fa4c2ee12083fc01ef54fa4c208393c4fc01'
                    'e957fa4c2ce120838dc4fc01e957fa4c2ae1208387c4fc01e957fa4c28e12083fc01ef54fa4c20837dc4fc01'
                    'e957fa4c26e1208377c4fc01e957fa4c24e1208371c4fc01e957fa4c22e12083fc01ef54fa4c208367c4fc01'
                    'e957fa4c20e1208361c4fc01e957fa4c2ee020835bc4fc01e957fa4c2ce02083fc01ef54fa4c208351c4fc01'
                    'e957fa4c2ae020834bc4fc01e957fa4c28e0208345c4fc01e957fa4c26e02083fc01ef54fa4c20833bc4fc01'
                    'e957fa4c24e0208335c4fc01e957fa4c22e020832fc4fc01e957fa4c1082fc01ef54fa4c108226c4fc01e957'
                    'fa4c1082fc01ef54fa4c10821dc4fc01e957fa4c2ae22083fc01ef54fa4c208313c4'
                ),
            },
            {
                "start": 0xB808,
                "end": 0xBA18,
                "orig_hex": (
                    '09f4a4c040f52a3009f4ccc090f4243009f4dec038f4222309f4eac0223009f4e1c0ecc0263009f4cdc02830'
                    '09f4c4c0e5c0203109f4a0c038f42c3009f4acc02e3009f4a3c0dac0223109f48fc0243109f486c0d3c02232'
                    '09f44cc090f42c3109f45ec038f4283109f46ac02a3109f461c0c4c02e3109f44dc0203209f444c0bdc02832'
                    '09f128f4243271f1263231f1b5c02a3261f02f3f09f0b0c0fc01e957fa4c2083fc01ef54fa4c2083e1c43330'
                    '09f0dec4fc01e957fa4c2fef2083fc01ef54fa4c2083d4c4fc01e957fa4c2ae22083fc01ef54fa4c2083cac4'
                    'fc01e957fa4c28e22083c4c4fc01e957fa4c26e22083bec4fc01e957fa4c24e22083fc01ef54fa4c2083b4c4'
                    'fc01e957fa4c22e22083aec4fc01e957fa4c20e22083a8c4fc01e957fa4c2ee12083fc01ef54fa4c20839ec4'
                    'fc01e957fa4c2ce1208398c4fc01e957fa4c2ae1208392c4fc01e957fa4c28e12083fc01ef54fa4c208388c4'
                    'fc01e957fa4c26e1208382c4fc01e957fa4c24e120837cc4fc01e957fa4c22e12083fc01ef54fa4c208372c4'
                    'fc01e957fa4c20e120836cc4fc01e957fa4c2ee0208366c4fc01e957fa4c2ce02083fc01ef54fa4c20835cc4'
                    'fc01e957fa4c2ae0208356c4fc01e957fa4c28e0208350c4fc01e957fa4c26e02083fc01ef54fa4c208346c4'
                    'fc01e957fa4c24e0208340c4fc01e957fa4c22e020833ac4fc01e957fa4c2ae22083fc01ef54fa4c208330c4'
                ),
            },
        ],
        "master_dial_up": {"addr": 0xAB92, "orig_hex": '2631'},
        "master_dial_dn": {"addr": 0xB806, "orig_hex": '2631'},
        "draw_char_fn": 0x2C08,
        "draw_sym_fn": 0x2726,
        "draw_sm_fn": 0x28C6,
        "draw_mid_fn": 0x29A6,
        "draw_big_gr_fn": 0x2FC2,
        "ver_addr": 0x4938,
        "ver_orig": (
            '4fe168e28be00e94041648e261e28be00e94041645e36ae18be00e94041641e061e18be00e94041640e46ae0'
            '8be00e94041642e067e08be00e940416'
        ),
        "master_tx_sites": [],
        "slave_rx_sites": [
            {
                "addr": 0x3BE4,
                "end": 0x3C16,
                "page": 6,
                "xs": [95, 89, 84, 78, 72],
                "fn": 0x2726,
                "orig_hex": (
                    '4ce16fe586e00e94931345e169e586e00e9493134ae064e586e00e9493134fe16ee486e00e9493134ee068e4'
                    '86e00e949313'
                ),
            },
        ],
        "cfn_disp_entry": 0x4924,
        "cfn_page_reg": 24,
        "cfn_hl": 0x4F14,
        "cfn_sb_lds": 0x4E96,
        "cfn_sb_reg": 22,
        "cfn_sb_orig": '60913d2d',
        "cfn_up_wrap": 0xAA88,
        "cfn_dn_wrap": 0xB6EC,
        "cfn_val_up": 0xAA9E,
        "cfn_val_up_orig": '80913d2d',
        "cfn_val_up_exit": 0xB69C,
        "cfn_val_dn": 0xB702,
        "cfn_val_dn_orig": '80913d2d',
        "cfn_val_dn_exit": 0xC340,
        "id_gate_start": 0xAAD2,
        "id_gate_ret": 0xB69C,
        "opt_btn": None,
        "ee_rd_fn": 0x17A6,
        "ee_wr_fn": 0x1820,
        "ee_reset_end": 0x6010,
        "ee_reset_orig": 'df91cf91',
        "ee_load_end": 0x656A,
        "ee_load_orig": 'df91cf91',
        "ee_save_end": 0x6976,
        "ee_save_orig": 'cf911f91',
        "gr_btns": [
            {'addr': 0x0A022, 'end': 0x0A032, 'ret': True, 'orig_hex': '8091a0358f5f8093a035843008f065cf'},
            {'addr': 0x0A058, 'end': 0x0A068, 'ret': True, 'orig_hex': '8091a0358f5f8093a035843008f071cf'},
            {'addr': 0x09FB0, 'end': 0x09FC6, 'ret': False, 'orig_hex': '8091a0358f5f843018f48093a03503c081e08093a035'},
        ],
        "draw_gr_fn": 0x3C38,
        "draw_gr_sw": 0x3C44,
        "draw_gr_sw_end": 0x3C84,
        "draw_gr_sw_orig": (
            '411103c048e0bbd91bc0413019f440e0b6d916c0423019f441e0b1d911c0433019f442e0acd90cc0443019f4'
            '43e0a7d907c0453019f444e0a2d902c045e09fd9'
        ),
        "slave_gr_lds": [
            {"addr": 0x550C, "orig_hex": '4091a035'},
            {"addr": 0x58B0, "orig_hex": '4091a035'},
            {"addr": 0x58EA, "orig_hex": '4091a035'},
        ],
        "rf_entry": 0xEF98,
        "rf_match": 0xEF9E,
        "rf_reg": 18,
        "rf_match_orig": '2091a03530e0275f3f4f',
        "rf_ok": 0xEFB0,
        "rf_rej": 0xF406,
        "spd_fn": 0x3D5E,
        "spd_body_start": 0x3D70,
        "spd_done": 0x3FC6,
        "spd_body_orig": (
            '842f90e08932910508f0a4c0fc018827e75bfd4f8f4f0c9433870f2ef7e0ff2ef02d6894dd24d3f86894ee24'
            'e1f801e0ebc00f2ef3e0ff2ef02dd12c6894ee24e2f806e0e1c00f2ef7e0ff2ef02dd12c6894ee24e2f806e0'
            'd7c0f12cd12c6894ee24e1f803e0d0c00f2ef3e0ff2ef02dd12c6894ee24e1f803e0c6c00f2ef7e0ff2ef02d'
            'd12c6894ee24e1f803e0bcc0f12cd12c0f2ef6e0ef2ef02d01e0b4c00f2ef3e0ff2ef02dd12c0f2ef6e0ef2e'
            'f02d01e0a9c00f2ef7e0ff2ef02dd12c0f2ef6e0ef2ef02d01e09ec0f12cd12ce12c08e099c00f2ef3e0ff2e'
            'f02dd12ce12c08e091c00f2ef7e0ff2ef02dd12ce12c08e089c0f12cd12ce12c04e084c00f2ef3e0ff2ef02d'
            'd12ce12c04e07cc00f2ef7e0ff2ef02dd12ce12c04e074c0f12cd12ce12c02e06fc00f2ef3e0ff2ef02dd12c'
            'e12c02e067c00f2ef7e0ff2ef02dd12ce12c02e05fc0f12cd12ce12c01e05ac04f3f09f068c066ef6c0f48e1'
            '812f0e94d3146fee6c0f4fe0812f0e94d31468ee6c0f4fe0812f0e94d3146bc0402f66ef6c0f812f0e94d314'
            'ee2031f04e2d6fee6c0f812f0e94d314dd2031f04d2d68ee6c0f812f0e94d314ff2009f452c060ee6c0f41e4'
            '8d2f0e9493136aed6c0f40e08d2f0e94631464ed6c0f4fe38d2f0e94931362ed6c0f4f2d8d2f0e94631439c0'
            '0f2ef3e0ff2ef02d6894dd24d3f86894ee24e1f801e006c0f12cd12c6894ee24e2f806e0dfefd10f41e06c2f'
            '8d2f0e9463144ee36bef6c0f8d2f0e949313002309f4b2cfabcfdfefd10f41e06c2f8d2f0e9463144ee36bef'
            '6c0f8d2f0e949313f12c6894dd24d3f86894ee24e1f801e095cf'
        ),
        "rf_disp_round": {
            "addr": 0xF37C,
            "end": 0xF39A,
            "orig_hex": '982f987f877029f4f801ef54fa4c90832fc0f801ef54fa4c985f908329c0',
            "exit": 0xF3EC,
            "use_y": False,
            "idx_reg": 16,
        },
        "cfn_hl_orig": '2d2f30e0',
        "fec_up_cave": {
            "start": 0xB0C8,
            "end": 0xB23C,
            "exit": 0xB5C0,
            "orig_hex": (
                '223109f441c0f8f4283009f45bc078f4223009f469c020f4222309f46ac0a5c0243009f45bc0263009f452c0'
                '9ec02c30e9f120f42a3009f43fc097c02e3081f1203141f192c0263f09f471c078f4203f09f47fc020f42e3e'
                '09f481c086c0223f09f471c0243f09f468c07fc02a3f09f452c020f4283f09f454c077c02c3f09f444c02e3f'
                'e1f171c0fc01e05ef24d20e1208332c2fc01e05ef24d2ee020832cc2fc01e05ef24d2ce0208326c2fc01e05e'
                'f24d2ae0208320c2fc01e05ef24d28e020831ac2fc01e05ef24d26e0208314c2fc01e05ef24d24e020830ec2'
                'fc01e05ef24d22e0208308c2fc01e05ef24d108203c2fc01e05ef24d2eef2083fdc1fc01e05ef24d2cef2083'
                'f7c1fc01e05ef24d2aef2083f1c1fc01e05ef24d28ef2083ebc1fc01e05ef24d26ef2083e5c1fc01e05ef24d'
                '24ef2083dfc1fc01e05ef24d22ef2083d9c1fc01e05ef24d20ef2083d3c1fc01e05ef24d2eee2083cdc1fc01'
                'e05ef24d2eee2083c7c1fc01e05ef24d1082c2c1'
            ),
        },
        "fec_dn_cave": {
            "start": 0xBD9C,
            "end": 0xBF06,
            "exit": 0xC278,
            "orig_hex": (
                '223109f4a7c010f5283009f485c078f4223009f46fc020f4222309f465c0a0c0243009f46dc0263009f470c0'
                '99c02c3009f47ec020f42a3009f474c091c02e3009f47cc0203109f47fc08ac0263f79f158f4203fd1f018f4'
                '2e3e89f081c0223fd1f0243ff1f07cc02a3f69f118f4283f21f176c02c3f69f12e3f89f171c0fc01e05ef24d'
                '20ef208329c2fc01e05ef24d22ef208323c2fc01e05ef24d24ef20831dc2fc01e05ef24d26ef208317c2fc01'
                'e05ef24d28ef208311c2fc01e05ef24d2aef20830bc2fc01e05ef24d2cef208305c2fc01e05ef24d2eef2083'
                'ffc1fc01e05ef24d1082fac1fc01e05ef24d22e02083f4c1fc01e05ef24d24e02083eec1fc01e05ef24d26e0'
                '2083e8c1fc01e05ef24d28e02083e2c1fc01e05ef24d2ae02083dcc1fc01e05ef24d2ce02083d6c1fc01e05e'
                'f24d2ee02083d0c1fc01e05ef24d20e12083cac1fc01e05ef24d22e12083c4c1fc01e05ef24d22e12083bec1'
                'fc01e05ef24d1082b9c1'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x3677,
        "bss_total_ext": 54,
        "ch_ram": 0x2D2E,
        "set_ch_addr": 0xEE24,
        "set_ch_body_start": 0xEE2C,
        "set_ch_body_end": 0xEE4E,
        "set_ch_body_orig": 'fe01ea5ef34d60818de007defe01ea50f44d60818ee001deca52d44d68818fe0fcdd',
        "f2_tbl": 0x2C16,
        "f1_tbl": 0x2BF6,
        "f0_tbl": 0x2BD6,
        "tx_fifo_addr": 0xEBB4,
        "tx_fifo_orig": '462fbc018fe7bace',
        "write_burst_fn": 0xE930,
        "rx_fifo_addr": 0xEBBE,
        "rx_fifo_orig": '462fbc018fefd6ce',
        "read_burst_fn": 0xE972,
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
