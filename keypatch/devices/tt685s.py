# -*- coding: utf-8 -*-
"""Godox TT685S V2.1（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能扩展补丁模块。

100% 保留原版 C.Fn `LIGHT` 不劫持；扩展 C.Fn 菜单新增独立 `KEY` 项（SRAM `0x3607`，`OFF`/`ON`/`AR` 抗重放三态，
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
    "id": 'tt685s',
    "name": 'Godox TT685S',
    "kind": 'flash',
    "model": 'TT685S',
    "firmware_version": 'V9.1.2',
    "filename": 'TT685S_V2.1.fri',
    "fri_size": 0x35A23,
    "fri_sha256": '95e51a6c4ab2a784ba249caceace20ad869b090a590047f84c28e7c890dcda89',
    "fri_model": 'TT685S',
    "arch_flag": 0,
    "payload_size": 0x13104,
    "mode": 'cfn',
    "sync_fn": 0xE928,
    "sync_end": 0xE95C,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e94d491c62f672f84e0e4dd6c2f85e0e1dd84e190e0f8dc83e39ddd88ee'
        '93e0f3dccf910895'
    ),
    "div_fn": 0x123A8,
    "write_reg_fn": 0xE50A,
    "delay_fn": 0xE33E,
    "write_cmd_fn": 0xE48C,
    "settings_base": 0x3540,
    "id_idx": 7,
    "id_addr": 0x3547,
    "flag_idx": 9,
    "flag_addr": 0x3607,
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
        "df": 0x124BA,
        "oem_max_pwr": 42,
        "oem_max_idx": 21,
        "od11_flag": 0x3605,
        "last_pwr_ram": 0x3606,
        "p2i_addr": 0x6BC6,
        "p2i_end": 0x6C92,
        "p2i_orig_hex": (
            '90e08b32910508f05ec0fc018827ed53fc4f8f4f0c94399210929135089581e080939135089582e080939135'
            '089583e080939135089584e080939135089585e080939135089586e080939135089587e080939135089588e0'
            '80939135089589e08093913508958ae08093913508958be08093913508958ce08093913508958de080939135'
            '08958ee08093913508958fe080939135089580e180939135089581e180939135089582e180939135089583e1'
            '80939135089584e180939135089585e1809391350895109291350895'
        ),
        "idx_ram": 0x3591,
        "pwr_arr": 0x357B,
        "disp_arr": 0x35A5,
        "vcap_addr": 0x356E,
        "tbl2_ram": None,
        "full_us": 0x159A,
        "low_us": [51, 48, 45, 42, 39, 37, 34, 32, 30],
        "low_us2": None,
        "pulse_out_lo": 0x2D74,
        "normal_m_entry": 0x7988,
        "bss_cpi": {"addr": 0x1778, "orig_hex": 'a530'},
        "normal_m_p2i_sites": [
            {"addr": 0x7196, "orig_hex": '17dd'},
            {"addr": 0x71B2, "orig_hex": '09dd'},
            {"addr": 0x71BA, "orig_hex": '05dd'},
            {"addr": 0x7476, "orig_hex": 'a7db'},
            {"addr": 0x748E, "orig_hex": '9bdb'},
            {"addr": 0x7496, "orig_hex": '97db'},
            {"addr": 0x762C, "orig_hex": 'ccda'},
            {"addr": 0x7644, "orig_hex": 'c0da'},
            {"addr": 0x764C, "orig_hex": 'bcda'},
            {"addr": 0x7788, "orig_hex": '1eda'},
            {"addr": 0x7994, "orig_hex": '18d9'},
        ],
        "vcap_load": {"addr": 0x79A8, "orig_hex": 'e0916e35f0916f35'},
        "clamp": {"addr": 0x79DE, "orig_hex": '2e3a85e138074105510508f4e901'},
        "t01_hook": None,
        "dial_up": {
            "start": 0xB22E,
            "end": 0xB406,
            "exit": 0xBA0C,
            "gr_ram": 0x2CDC,
            "orig_hex": (
                '863109f492c040f58a3009f4b4c090f4843009f4c3c038f4882309f4ccc0823009f4c1c0d0c0863009f4b3c0'
                '883009f4a7c0c9c0803109f48bc038f48c3009f495c08e3009f489c0bec0823109f47bc0843109f46fc0b7c0'
                '823209f440c088f48c3109f44fc038f4883109f459c08a3109f44dc0a8c08e3109f43fc08032a1f1a2c08832'
                'c9f028f4843221f18632c9f09ac08a3261f08f3f09f095c0df01a558ba4c8ae28c93eb55fa4c808398c3e558'
                'fa4c88e2808393c3e558fa4c86e280838ec3df01a558ba4c84e28c93eb55fa4c808385c3e558fa4c82e28083'
                '80c3e558fa4c80e280837bc3df01a558ba4c8ee18c93eb55fa4c808372c3e558fa4c8ce180836dc3e558fa4c'
                '8ae1808368c3df01a558ba4c88e18c93eb55fa4c80835fc3e558fa4c86e180835ac3e558fa4c84e1808355c3'
                'df01a558ba4c82e18c93eb55fa4c80834cc3e558fa4c80e1808347c3e558fa4c8ee0808342c3df01a558ba4c'
                '8ce08c93eb55fa4c808339c3e558fa4c8ae0808334c3e558fa4c88e080832fc3df01a558ba4c86e08c93eb55'
                'fa4c808326c3e558fa4c84e0808321c3e558fa4c82e080831cc3df01a558ba4c1c92eb55fa4c108214c3df01'
                'a558ba4c1c92eb55fa4c10820cc3df01a558ba4c8ae28c93eb55fa4c808303c3'
            ),
        },
        "dial_dn": {
            "start": 0xBE92,
            "end": 0xC072,
            "exit": 0xC6AA,
            "gr_ram": 0x2CDC,
            "orig_hex": (
                '863109f498c040f58a3009f4bac090f4843009f4c9c038f4882309f4d3c0823009f4cbc0d4c0863009f4b9c0'
                '883009f4b1c0cdc0803109f491c038f48c3009f49bc08e3009f493c0c2c0823109f481c0843109f479c0bbc0'
                '823209f446c088f48c3109f455c038f4883109f45fc08a3109f457c0acc08e3109f445c08032f1f1a6c08832'
                'f9f028f4843251f1863219f19ec08a3259f08f3f09f099c0df01a558ba4c8c93eb55fa4c8083b6c3333009f0'
                'b3c3df01a558ba4c8fef8c93eb55fa4c8083aac3df01a558ba4c8ae28c93eb55fa4c8083a1c3e558fa4c88e2'
                '80839cc3e558fa4c86e2808397c3df01a558ba4c84e28c93eb55fa4c80838ec3e558fa4c82e2808389c3e558'
                'fa4c80e2808384c3df01a558ba4c8ee18c93eb55fa4c80837bc3e558fa4c8ce1808376c3e558fa4c8ae18083'
                '71c3df01a558ba4c88e18c93eb55fa4c808368c3e558fa4c86e1808363c3e558fa4c84e180835ec3df01a558'
                'ba4c82e18c93eb55fa4c808355c3e558fa4c80e1808350c3e558fa4c8ee080834bc3df01a558ba4c8ce08c93'
                'eb55fa4c808342c3e558fa4c8ae080833dc3e558fa4c88e0808338c3df01a558ba4c86e08c93eb55fa4c8083'
                '2fc3e558fa4c84e080832ac3e558fa4c82e0808325c3df01a558ba4c8ae28c93eb55fa4c80831cc3'
            ),
        },
        "enc_eep": {
            "start": 0xE68C,
            "end": 0xE76E,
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
            "start": 0xE76E,
            "end": 0xE7CA,
            "orig_hex": (
                '8f3f61f1863460f5833460f58f3360f58c3360f5893360f5853360f5823360f58f3260f58b3260f5883260f5'
                '853260f5813260f58e3160f58b3160f5873160f5843160f5813160f58d3060f58a3060f5873060f5833060f5'
                '80e00895'
            ),
        },
        "m_disp_fn": 0x4166,
        "disp_page": 7,
        "big_digit_fn": 0x3072,
        "slash_fn": 0x3072,
        "after_dig": 0x42D8,
        "multi_ram": 0x2D8B,
        "fb_addr": 0x2D9E,
        "disp_def": {"addr": 0x41F6, "orig_hex": '8ae2fe01'},
        "case_0": {"addr": 0x42C6, "orig_hex": '40e001e0'},
        "ui_hook": {"addr": 0x5D92, "orig_hex": '0e944167', "resume_pc": 0xCE82, "sub_ram": 0x359E, "cfn_open_ram": 0x2D6B},
        "bss_hi": {"addr": 0x176E, "reg": 18, "orig_val": 54, "orig_hex": '26e3'},
        "extra_vcap_clamps": [
            {"entry": 0x718A, "vcap": 0x71E2, "clamp": 0x7218},
            {"entry": 0x746A, "vcap": 0x74B8, "clamp": 0x74EE},
            {"entry": 0x7620, "vcap": 0x766E, "clamp": 0x76A4},
            {"entry": 0x777C, "vcap": 0x77A2, "clamp": 0x77D8},
        ],
    },
    "flash_ext": {
        "kind": 'famb',
        "cfn_count_orig": 9,
        "cfn_sel_ram": 0x2D41,
        "key_ram": 0x3607,
        "ext_gr_ram": 0x3608,
        "opt_ram": 0x3609,
        "wireless_ram": 0x3586,
        "gr_ram": 0x3594,
        "gr_1based": True,
        "sw_cave": {
            "start": 0x0786,
            "end": 0x07DC,
            "orig_hex": (
                '423646363e3646363a36463636364636323646362e3646362a36463626364636223646361e3646361a364636'
                '16364636123646360e3646360a3646360636463602364636fe354636fa354636f6354636f2354636ef35'
            ),
        },
        "extra_caves": [
            {
                "start": 0xAFF8,
                "end": 0xB1FE,
                "orig_hex": (
                    '09f49dc040f52a3009f4c5c090f4243009f4d7c038f4222309f4e2c0223009f4d6c0e7c0263009f4c6c02830'
                    '09f4b9c0e0c0203109f499c038f42c3009f4a5c02e3009f498c0d5c0223109f488c0243109f47bc0cec02232'
                    '09f445c088f42c3109f457c038f4283109f463c02a3109f456c0bfc02e3109f446c02032d1f1b9c02832d9f0'
                    '28f4243241f12632e1f0b1c02a3269f02f3f09f0acc0fc01e558fa4c2ae22083fc01eb55fa4c2083b3c4fc01'
                    'e558fa4c28e22083adc4fc01e558fa4c26e22083a7c4fc01e558fa4c24e22083fc01eb55fa4c20839dc4fc01'
                    'e558fa4c22e2208397c4fc01e558fa4c20e2208391c4fc01e558fa4c2ee12083fc01eb55fa4c208387c4fc01'
                    'e558fa4c2ce1208381c4fc01e558fa4c2ae120837bc4fc01e558fa4c28e12083fc01eb55fa4c208371c4fc01'
                    'e558fa4c26e120836bc4fc01e558fa4c24e1208365c4fc01e558fa4c22e12083fc01eb55fa4c20835bc4fc01'
                    'e558fa4c20e1208355c4fc01e558fa4c2ee020834fc4fc01e558fa4c2ce02083fc01eb55fa4c208345c4fc01'
                    'e558fa4c2ae020833fc4fc01e558fa4c28e0208339c4fc01e558fa4c26e02083fc01eb55fa4c20832fc4fc01'
                    'e558fa4c24e0208329c4fc01e558fa4c22e0208323c4fc01e558fa4c1082fc01eb55fa4c10821ac4fc01e558'
                    'fa4c1082fc01eb55fa4c108211c4fc01e558fa4c2ae22083fc01eb55fa4c208307c4'
                ),
            },
            {
                "start": 0xBC52,
                "end": 0xBE62,
                "orig_hex": (
                    '09f4a4c040f52a3009f4ccc090f4243009f4dec038f4222309f4eac0223009f4e1c0ecc0263009f4cdc02830'
                    '09f4c4c0e5c0203109f4a0c038f42c3009f4acc02e3009f4a3c0dac0223109f48fc0243109f486c0d3c02232'
                    '09f44cc090f42c3109f45ec038f4283109f46ac02a3109f461c0c4c02e3109f44dc0203209f444c0bdc02832'
                    '09f128f4243271f1263231f1b5c02a3261f02f3f09f0b0c0fc01e558fa4c2083fc01eb55fa4c2083d5c43330'
                    '09f0d2c4fc01e558fa4c2fef2083fc01eb55fa4c2083c8c4fc01e558fa4c2ae22083fc01eb55fa4c2083bec4'
                    'fc01e558fa4c28e22083b8c4fc01e558fa4c26e22083b2c4fc01e558fa4c24e22083fc01eb55fa4c2083a8c4'
                    'fc01e558fa4c22e22083a2c4fc01e558fa4c20e220839cc4fc01e558fa4c2ee12083fc01eb55fa4c208392c4'
                    'fc01e558fa4c2ce120838cc4fc01e558fa4c2ae1208386c4fc01e558fa4c28e12083fc01eb55fa4c20837cc4'
                    'fc01e558fa4c26e1208376c4fc01e558fa4c24e1208370c4fc01e558fa4c22e12083fc01eb55fa4c208366c4'
                    'fc01e558fa4c20e1208360c4fc01e558fa4c2ee020835ac4fc01e558fa4c2ce02083fc01eb55fa4c208350c4'
                    'fc01e558fa4c2ae020834ac4fc01e558fa4c28e0208344c4fc01e558fa4c26e02083fc01eb55fa4c20833ac4'
                    'fc01e558fa4c24e0208334c4fc01e558fa4c22e020832ec4fc01e558fa4c2ae22083fc01eb55fa4c208324c4'
                ),
            },
        ],
        "master_dial_up": {"addr": 0xAFF6, "orig_hex": '2631'},
        "master_dial_dn": {"addr": 0xBC50, "orig_hex": '2631'},
        "draw_char_fn": 0x2C4A,
        "draw_sym_fn": 0x2768,
        "draw_sm_fn": 0x2908,
        "draw_mid_fn": 0x29E8,
        "draw_big_gr_fn": 0x3004,
        "ver_addr": 0x48C6,
        "ver_orig": (
            '4fe168e28be00e94251648e261e28be00e94251645e36ae18be00e94251642e061e18be00e94251640e46ae0'
            '8be00e94251641e067e08be00e942516'
        ),
        "master_tx_sites": [],
        "slave_rx_sites": [
            {
                "addr": 0x3B74,
                "end": 0x3BA6,
                "page": 6,
                "xs": [95, 89, 84, 78, 72],
                "fn": 0x2768,
                "orig_hex": (
                    '4ce16fe586e00e94b41345e169e586e00e94b4134ae064e586e00e94b4134fe16ee486e00e94b4134ee068e4'
                    '86e00e94b413'
                ),
            },
        ],
        "cfn_disp_entry": 0x48B2,
        "cfn_page_reg": 24,
        "cfn_hl": 0x4E84,
        "cfn_sb_lds": 0x4E06,
        "cfn_sb_reg": 22,
        "cfn_sb_orig": '6091412d',
        "cfn_up_wrap": 0xAEEC,
        "cfn_dn_wrap": 0xBB38,
        "cfn_val_up": 0xAF02,
        "cfn_val_up_orig": '8091412d',
        "cfn_val_up_exit": 0xBAE8,
        "cfn_val_dn": 0xBB4E,
        "cfn_val_dn_orig": '8091412d',
        "cfn_val_dn_exit": 0xC772,
        "id_gate_start": 0xAF36,
        "id_gate_ret": 0xBAE8,
        "opt_btn": {"addr": 0xA656, "kind": 'sony', "orig_hex": '809186358f5f80938635'},
        "ee_rd_fn": 0x17F6,
        "ee_wr_fn": 0x1870,
        "ee_reset_end": 0x60A2,
        "ee_reset_orig": 'df91cf91',
        "ee_load_end": 0x65E4,
        "ee_load_orig": 'df91cf91',
        "ee_save_end": 0x69F0,
        "ee_save_orig": 'cf911f91',
        "gr_btns": [
            {'addr': 0x0A486, 'end': 0x0A496, 'ret': True, 'orig_hex': '809194358f5f80939435843008f065cf'},
            {'addr': 0x0A4BC, 'end': 0x0A4CC, 'ret': True, 'orig_hex': '809194358f5f80939435843008f071cf'},
            {'addr': 0x0A414, 'end': 0x0A42A, 'ret': False, 'orig_hex': '809194358f5f843018f48093943503c081e080939435'},
        ],
        "draw_gr_fn": 0x3BC8,
        "draw_gr_sw": 0x3BD4,
        "draw_gr_sw_end": 0x3C14,
        "draw_gr_sw_orig": (
            '411103c048e014da1bc0413019f440e00fda16c0423019f441e00ada11c0433019f442e005da0cc0443019f4'
            '43e000da07c0453019f444e0fbd902c045e0f8d9'
        ),
        "slave_gr_lds": [
            {"addr": 0x558E, "orig_hex": '40919435'},
            {"addr": 0x5938, "orig_hex": '40919435'},
            {"addr": 0x5972, "orig_hex": '40919435'},
        ],
        "rf_entry": 0xEA5C,
        "rf_match": 0xEA62,
        "rf_reg": 18,
        "rf_match_orig": '2091943530e0275f3f4f',
        "rf_ok": 0xEA74,
        "rf_rej": 0xEE70,
        "spd_fn": 0x3CEE,
        "spd_body_start": 0x3D00,
        "spd_done": 0x3F56,
        "spd_body_orig": (
            '842f90e08932910508f0a4c0fc018827e75bfd4f8f4f0c9439920f2ef7e0ff2ef02d6894dd24d3f86894ee24'
            'e1f801e0ebc00f2ef3e0ff2ef02dd12c6894ee24e2f806e0e1c00f2ef7e0ff2ef02dd12c6894ee24e2f806e0'
            'd7c0f12cd12c6894ee24e1f803e0d0c00f2ef3e0ff2ef02dd12c6894ee24e1f803e0c6c00f2ef7e0ff2ef02d'
            'd12c6894ee24e1f803e0bcc0f12cd12c0f2ef6e0ef2ef02d01e0b4c00f2ef3e0ff2ef02dd12c0f2ef6e0ef2e'
            'f02d01e0a9c00f2ef7e0ff2ef02dd12c0f2ef6e0ef2ef02d01e09ec0f12cd12ce12c08e099c00f2ef3e0ff2e'
            'f02dd12ce12c08e091c00f2ef7e0ff2ef02dd12ce12c08e089c0f12cd12ce12c04e084c00f2ef3e0ff2ef02d'
            'd12ce12c04e07cc00f2ef7e0ff2ef02dd12ce12c04e074c0f12cd12ce12c02e06fc00f2ef3e0ff2ef02dd12c'
            'e12c02e067c00f2ef7e0ff2ef02dd12ce12c02e05fc0f12cd12ce12c01e05ac04f3f09f068c066ef6c0f48e1'
            '812f0e94f4146fee6c0f4fe0812f0e94f41468ee6c0f4fe0812f0e94f4146bc0402f66ef6c0f812f0e94f414'
            'ee2031f04e2d6fee6c0f812f0e94f414dd2031f04d2d68ee6c0f812f0e94f414ff2009f452c060ee6c0f41e4'
            '8d2f0e94b4136aed6c0f40e08d2f0e94841464ed6c0f4fe38d2f0e94b41362ed6c0f4f2d8d2f0e94841439c0'
            '0f2ef3e0ff2ef02d6894dd24d3f86894ee24e1f801e006c0f12cd12c6894ee24e2f806e0dfefd10f41e06c2f'
            '8d2f0e9484144ee36bef6c0f8d2f0e94b413002309f4b2cfabcfdfefd10f41e06c2f8d2f0e9484144ee36bef'
            '6c0f8d2f0e94b413f12c6894dd24d3f86894ee24e1f801e095cf'
        ),
        "rf_disp_round": {
            "addr": 0xEDE6,
            "end": 0xEE04,
            "orig_hex": '982f987f877029f4f801eb55fa4c90832fc0f801eb55fa4c985f908329c0',
            "exit": 0xEE56,
            "use_y": False,
            "idx_reg": 16,
        },
        "cfn_hl_orig": '2d2f30e0',
        "fec_up_cave": {
            "start": 0xB514,
            "end": 0xB688,
            "exit": 0xBA0C,
            "orig_hex": (
                '223109f441c0f8f4283009f45bc078f4223009f469c020f4222309f46ac0a5c0243009f45bc0263009f452c0'
                '9ec02c30e9f120f42a3009f43fc097c02e3081f1203141f192c0263f09f471c078f4203f09f47fc020f42e3e'
                '09f481c086c0223f09f471c0243f09f468c07fc02a3f09f452c020f4283f09f454c077c02c3f09f444c02e3f'
                'e1f171c0fc01ec5df24d20e1208332c2fc01ec5df24d2ee020832cc2fc01ec5df24d2ce0208326c2fc01ec5d'
                'f24d2ae0208320c2fc01ec5df24d28e020831ac2fc01ec5df24d26e0208314c2fc01ec5df24d24e020830ec2'
                'fc01ec5df24d22e0208308c2fc01ec5df24d108203c2fc01ec5df24d2eef2083fdc1fc01ec5df24d2cef2083'
                'f7c1fc01ec5df24d2aef2083f1c1fc01ec5df24d28ef2083ebc1fc01ec5df24d26ef2083e5c1fc01ec5df24d'
                '24ef2083dfc1fc01ec5df24d22ef2083d9c1fc01ec5df24d20ef2083d3c1fc01ec5df24d2eee2083cdc1fc01'
                'ec5df24d2eee2083c7c1fc01ec5df24d1082c2c1'
            ),
        },
        "fec_dn_cave": {
            "start": 0xC1CE,
            "end": 0xC338,
            "exit": 0xC6AA,
            "orig_hex": (
                '223109f4a7c010f5283009f485c078f4223009f46fc020f4222309f465c0a0c0243009f46dc0263009f470c0'
                '99c02c3009f47ec020f42a3009f474c091c02e3009f47cc0203109f47fc08ac0263f79f158f4203fd1f018f4'
                '2e3e89f081c0223fd1f0243ff1f07cc02a3f69f118f4283f21f176c02c3f69f12e3f89f171c0fc01ec5df24d'
                '20ef208329c2fc01ec5df24d22ef208323c2fc01ec5df24d24ef20831dc2fc01ec5df24d26ef208317c2fc01'
                'ec5df24d28ef208311c2fc01ec5df24d2aef20830bc2fc01ec5df24d2cef208305c2fc01ec5df24d2eef2083'
                'ffc1fc01ec5df24d1082fac1fc01ec5df24d22e02083f4c1fc01ec5df24d24e02083eec1fc01ec5df24d26e0'
                '2083e8c1fc01ec5df24d28e02083e2c1fc01ec5df24d2ae02083dcc1fc01ec5df24d2ce02083d6c1fc01ec5d'
                'f24d2ee02083d0c1fc01ec5df24d20e12083cac1fc01ec5df24d22e12083c4c1fc01ec5df24d22e12083bec1'
                'fc01ec5df24d1082b9c1'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x360A,
        "bss_total_ext": 54,
        "ch_ram": 0x2D32,
        "set_ch_addr": 0xE8E8,
        "set_ch_body_start": 0xE8F0,
        "set_ch_body_end": 0xE912,
        "set_ch_body_orig": 'fe01ee50f44d60818de007defe01ee52f44d60818ee001dece54d44d68818fe0fcdd',
        "f2_tbl": 0x2BF2,
        "f1_tbl": 0x2BD2,
        "f0_tbl": 0x2BB2,
        "tx_fifo_addr": 0xE678,
        "tx_fifo_orig": '462fbc018fe7bace',
        "write_burst_fn": 0xE3F4,
        "rx_fifo_addr": 0xE682,
        "rx_fifo_orig": '462fbc018fefd6ce',
        "read_burst_fn": 0xE436,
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
