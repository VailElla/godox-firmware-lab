# -*- coding: utf-8 -*-
"""Godox AD360II-N V2.7（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能扩展补丁模块。

100% 保留原版 C.Fn `LIGHT` 不劫持；扩展 C.Fn 菜单新增独立 `KEY` 项（SRAM `0x38EB`，`OFF`/`ON`/`AR` 抗重放三态，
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
    "id": 'ad360iin',
    "name": 'Godox AD360II-N',
    "kind": 'flash',
    "model": 'AD360II-N',
    "firmware_version": 'V9.1.2',
    "filename": 'AD360IIN_V2.7.fri',
    "fri_size": 0x30BE6,
    "fri_sha256": 'ae5c07cf2b49d259793d620ca7accfeb8a9703d906826a85347966b1e22e56ad',
    "fri_model": 'AD360II-N',
    "arch_flag": 0,
    "payload_size": 0x11532,
    "mode": 'cfn',
    "sync_fn": 0xC2C2,
    "sync_end": 0xC2F6,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e944082c62f672f84e0c8dd6c2f85e0c5dd84e190e0c8dc83e381dd88ee'
        '93e0c3dccf910895'
    ),
    "div_fn": 0x10480,
    "write_reg_fn": 0xBE6C,
    "delay_fn": 0xBC78,
    "write_cmd_fn": 0xBDEE,
    "settings_base": 0x3830,
    "id_idx": 5,
    "id_addr": 0x3835,
    "flag_idx": 7,
    "flag_addr": 0x38EB,
    "flag_max": 2,
    "key_on_val": 1,
    "mask_val": 0,
    "switch_label": 'C.Fn KEY=ON/AR',
    "gates": [],
    "masks": [],
    "power_spec": {
        "is_8ev": False,
        "is_ad600": False,
        "is_ad360": True,
        "df": 0x105C0,
        "oem_max_pwr": 42,
        "oem_max_idx": 21,
        "od11_flag": 0x38E9,
        "last_pwr_ram": 0x38EA,
        "p2i_addr": 0x5D00,
        "p2i_end": 0x5DC8,
        "p2i_orig_hex": (
            'e82ff0e0eb32f10508f05bc0ed5dfc4f0c94a48210927438089581e080937438089582e080937438089583e0'
            '80937438089584e080937438089585e080937438089586e080937438089587e080937438089588e080937438'
            '089589e08093743808958ae08093743808958be08093743808958ce08093743808958de08093743808958ee0'
            '8093743808958fe080937438089580e180937438089581e180937438089582e180937438089583e180937438'
            '089584e180937438089585e1809374380895109274380895'
        ),
        "idx_ram": 0x3874,
        "pwr_arr": 0x385E,
        "disp_arr": 0x3882,
        "vcap_addr": 0x3851,
        "tbl2_ram": None,
        "full_us": 0x159A,
        "low_us": [87, 80, 74, 69, 64, 60, 55, 50, 48],
        "low_us2": None,
        "pulse_out_lo": 0x3072,
        "normal_m_entry": 0x67C6,
        "bss_cpi": {"addr": 0x16C8, "orig_hex": 'a93e'},
        "normal_m_p2i_sites": [
            {"addr": 0x624C, "orig_hex": '59dd'},
            {"addr": 0x636A, "orig_hex": 'cadc'},
            {"addr": 0x6482, "orig_hex": '3edc'},
            {"addr": 0x659A, "orig_hex": 'b2db'},
            {"addr": 0x67A6, "orig_hex": 'acda'},
            {"addr": 0x67C2, "orig_hex": '9eda'},
            {"addr": 0x67CA, "orig_hex": '9ada'},
        ],
        "vcap_load": {"addr": 0x67DE, "orig_hex": 'e0915138f0915238'},
        "clamp": {"addr": 0x6814, "orig_hex": '2e3a85e138074105510508f4e901'},
        "t01_hook": {
            "p2i_call_addr": 0x30F6,
            "p2i_call_orig": '0e94802e',
            "tbl_read_addr": 0x3108,
            "tbl_read_orig": '20813181',
        },
        "dial_up": {
            "start": 0x8F76,
            "end": 0x9182,
            "exit": 0x97CA,
            "gr_ram": 0x2FF7,
            "orig_hex": (
                '263109f49fc040f52a3009f4c7c090f4243009f4d9c038f4222309f4e4c0223009f0eac0d7c0263009f4c8c0'
                '283009f0e3c0bac0203109f49bc038f42c3009f4a7c02e3009f0d8c099c0223109f48ac0243109f0d1c07cc0'
                '223209f447c090f42c3109f459c038f4283109f465c02a3109f0c2c057c02e3109f448c0203209f0bbc03ac0'
                '2832e1f030f4243249f1263209f0b2c01bc02a3269f02f3f09f0acc0fc01e25af74c2ae22083fc01ee57f74c'
                '2083d0c3fc01e25af74c28e22083cac3fc01e25af74c26e22083c4c3fc01e25af74c24e22083fc01ee57f74c'
                '2083bac3fc01e25af74c22e22083b4c3fc01e25af74c20e22083aec3fc01e25af74c2ee12083fc01ee57f74c'
                '2083a4c3fc01e25af74c2ce120839ec3fc01e25af74c2ae1208398c3fc01e25af74c28e12083fc01ee57f74c'
                '20838ec3fc01e25af74c26e1208388c3fc01e25af74c24e1208382c3fc01e25af74c22e12083fc01ee57f74c'
                '208378c3fc01e25af74c20e1208372c3fc01e25af74c2ee020836cc3fc01e25af74c2ce02083fc01ee57f74c'
                '208362c3fc01e25af74c2ae020835cc3fc01e25af74c28e0208356c3fc01e25af74c26e02083fc01ee57f74c'
                '20834cc3fc01e25af74c24e0208346c3fc01e25af74c22e0208340c3fc01e25af74c1082fc01ee57f74c1082'
                '37c3fc01e25af74c1082fc01ee57f74c10822ec3fc01e25af74c2ae22083fc01ee57f74c208324c3'
            ),
        },
        "dial_dn": {
            "start": 0x9CA8,
            "end": 0x9EA4,
            "exit": 0xA4C6,
            "gr_ram": 0x2FF7,
            "orig_hex": (
                '263109f499c040f52a3009f4c1c090f4243009f4d3c038f4222309f4dfc0223009f0e2c0d5c0263009f4c2c0'
                '283009f0dbc0b8c0203109f495c038f42c3009f4a1c02e3009f0d0c097c0223109f484c0243109f0c9c07ac0'
                '223209f441c090f42c3109f453c038f4283109f45fc02a3109f0bac055c02e3109f442c0203209f0b3c038c0'
                '2832b1f030f4243219f1263209f0aac019c02a3209f4c1c32f3f09f0a3c0fc01e25af74c2083fc01ee57f74c'
                '2083b5c3fc01e25af74c2ae22083fc01ee57f74c2083abc3fc01e25af74c28e22083a5c3fc01e25af74c26e2'
                '20839fc3fc01e25af74c24e22083fc01ee57f74c208395c3fc01e25af74c22e220838fc3fc01e25af74c20e2'
                '208389c3fc01e25af74c2ee12083fc01ee57f74c20837fc3fc01e25af74c2ce1208379c3fc01e25af74c2ae1'
                '208373c3fc01e25af74c28e12083fc01ee57f74c208369c3fc01e25af74c26e1208363c3fc01e25af74c24e1'
                '20835dc3fc01e25af74c22e12083fc01ee57f74c208353c3fc01e25af74c20e120834dc3fc01e25af74c2ee0'
                '208347c3fc01e25af74c2ce02083fc01ee57f74c20833dc3fc01e25af74c2ae0208337c3fc01e25af74c28e0'
                '208331c3fc01e25af74c26e02083fc01ee57f74c208327c3fc01e25af74c24e0208321c3fc01e25af74c22e0'
                '20831bc3fc01e25af74c2ae22083fc01ee57f74c208311c3'
            ),
        },
        "enc_eep": {
            "start": 0xBFEA,
            "end": 0xC0CC,
            "inv_ret": 70,
            "orig_hex": (
                '843109f456c020f5883009f45ec078f4823009f460c020f4882309f45ec05fc0843009f456c0863009f059c0'
                '50c08e3009f445c038f48a3009f445c08c3009f04ec03fc08031c9f1823109f048c033c0803219f168f48a31'
                '31f128f4863139f18831e9f522c08c31e1f08e31c1f517c0863269f028f4823271f0843281f509c0883219f0'
                '8f3f59f5089583e408958fe308958ce3089589e3089585e3089582e308958fe208958be2089588e2089585e2'
                '089581e208958ee108958be1089587e1089584e1089581e108958de008958ae0089587e0089583e0089580e0'
                '089586e40895'
            ),
        },
        "dec_eep": {
            "start": 0xC0CC,
            "end": 0xC180,
            "orig_hex": (
                '8f3f61f1863460f5833460f58f3360f58c3360f5893360f5853360f5823360f58f3260f58b3260f5883260f5'
                '853260f5813260f58e3160f58b3160f5873160f5843160f5813160f58d3060f58a3060f5873060f5833060f1'
                '82e008958fef08958ae2089588e2089586e2089584e2089582e2089580e208958ee108958ce108958ae10895'
                '88e1089586e1089584e1089582e1089580e108958ee008958ce008958ae0089588e0089586e0089584e00895'
                '80e00895'
            ),
        },
        "m_disp_fn": 0x3312,
        "disp_page": 6,
        "big_digit_fn": 0x2A74,
        "slash_fn": 0x262E,
        "after_dig": 0x33BE,
        "multi_ram": 0x3085,
        "fb_addr": 0x3095,
        "disp_def": {"addr": 0x3398, "orig_hex": 'fe01ee57'},
        "case_0": {"addr": 0x34C6, "orig_hex": '40e011e0'},
        "ui_hook": {"addr": 0x4D6E, "orig_hex": '0e94b456', "resume_pc": 0xAD68, "sub_ram": 0x3881, "cfn_open_ram": 0x3069},
        "bss_hi": {"addr": 0x16BE, "reg": 18, "orig_val": 56, "orig_hex": '28e3'},
        "extra_vcap_clamps": [
            {"entry": 0x6240, "vcap": 0x6266, "clamp": 0x629C},
            {"entry": 0x635E, "vcap": 0x637E, "clamp": 0x63B4},
            {"entry": 0x6476, "vcap": 0x6496, "clamp": 0x64CC},
            {"entry": 0x658E, "vcap": 0x65AE, "clamp": 0x65E4},
        ],
    },
    "flash_ext": {
        "kind": 'famb',
        "cfn_count_orig": 7,
        "cfn_sel_ram": 0x303B,
        "key_ram": 0x38EB,
        "ext_gr_ram": 0x38EC,
        "opt_ram": 0x38ED,
        "wireless_ram": 0x3869,
        "gr_ram": 0x3876,
        "gr_1based": True,
        "sw_cave": {
            "start": 0x0646,
            "end": 0x069C,
            "orig_hex": (
                'dd2ee12ed92ee12ed52ee12ed12ee12ecd2ee12ec92ee12ec52ee12ec12ee12ebd2ee12eb92ee12eb52ee12e'
                'b12ee12ead2ee12ea92ee12ea52ee12ea12ee12e9d2ee12e992ee12e952ee12e912ee12e8d2ee12e8a2e'
            ),
        },
        "extra_caves": [
            {
                "start": 0x8D40,
                "end": 0x8F4A,
                "orig_hex": (
                    '09f49fc040f52a3009f4c7c090f4243009f4d9c038f4222309f4e4c0223009f0eac0d7c0263009f4c8c02830'
                    '09f0e3c0bac0203109f49bc038f42c3009f4a7c02e3009f0d8c099c0223109f48ac0243109f0d1c07cc02232'
                    '09f447c090f42c3109f459c038f4283109f465c02a3109f0c2c057c02e3109f448c0203209f0bbc03ac02832'
                    'e1f030f4243249f1263209f0b2c01bc02a3269f02f3f09f0acc0fc01e25af74c2ae22083fc01ee57f74c2083'
                    'ecc4fc01e25af74c28e22083e6c4fc01e25af74c26e22083e0c4fc01e25af74c24e22083fc01ee57f74c2083'
                    'd6c4fc01e25af74c22e22083d0c4fc01e25af74c20e22083cac4fc01e25af74c2ee12083fc01ee57f74c2083'
                    'c0c4fc01e25af74c2ce12083bac4fc01e25af74c2ae12083b4c4fc01e25af74c28e12083fc01ee57f74c2083'
                    'aac4fc01e25af74c26e12083a4c4fc01e25af74c24e120839ec4fc01e25af74c22e12083fc01ee57f74c2083'
                    '94c4fc01e25af74c20e120838ec4fc01e25af74c2ee0208388c4fc01e25af74c2ce02083fc01ee57f74c2083'
                    '7ec4fc01e25af74c2ae0208378c4fc01e25af74c28e0208372c4fc01e25af74c26e02083fc01ee57f74c2083'
                    '68c4fc01e25af74c24e0208362c4fc01e25af74c22e020835cc4fc01e25af74c1082fc01ee57f74c108253c4'
                    'fc01e25af74c1082fc01ee57f74c10824ac4fc01e25af74c2ae22083fc01ee57f74c208340c4'
                ),
            },
            {
                "start": 0x9A68,
                "end": 0x9C7C,
                "orig_hex": (
                    '09f4a6c040f53a3009f4cec090f4343009f4e0c038f4332309f4ecc0323009f0efc0e2c0363009f4cfc03830'
                    '09f0e8c0c5c0303109f4a2c038f43c3009f4aec03e3009f0ddc0a4c0323109f491c0343109f0d6c087c03232'
                    '09f44ec090f43c3109f460c038f4383109f46cc03a3109f0c7c062c03e3109f44fc0303209f0c0c045c03832'
                    '19f130f4343281f1363209f0b7c026c03a3269f03f3f09f0b1c0fc01e25af74c2fef2083fc01ee57f74c2083'
                    'd6c4233009f0d3c4fc01e25af74c2fef2083fc01ee57f74c2083c9c4fc01e25af74c2ae22083fc01ee57f74c'
                    '2083bfc4fc01e25af74c28e22083b9c4fc01e25af74c26e22083b3c4fc01e25af74c24e22083fc01ee57f74c'
                    '2083a9c4fc01e25af74c22e22083a3c4fc01e25af74c20e220839dc4fc01e25af74c2ee12083fc01ee57f74c'
                    '208393c4fc01e25af74c2ce120838dc4fc01e25af74c2ae1208387c4fc01e25af74c28e12083fc01ee57f74c'
                    '20837dc4fc01e25af74c26e1208377c4fc01e25af74c24e1208371c4fc01e25af74c22e12083fc01ee57f74c'
                    '208367c4fc01e25af74c20e1208361c4fc01e25af74c2ee020835bc4fc01e25af74c2ce02083fc01ee57f74c'
                    '208351c4fc01e25af74c2ae020834bc4fc01e25af74c28e0208345c4fc01e25af74c26e02083fc01ee57f74c'
                    '20833bc4fc01e25af74c24e0208335c4fc01e25af74c22e020832fc4fc01e25af74c2ae22083fc01ee57f74c'
                    '208325c4'
                ),
            },
        ],
        "master_dial_up": {"addr": 0x8D3E, "orig_hex": '2631'},
        "master_dial_dn": {"addr": 0x9A66, "orig_hex": '3631'},
        "draw_char_fn": 0x21A0,
        "draw_sym_fn": 0x1E16,
        "draw_sm_fn": 0x1E6A,
        "draw_mid_fn": 0x1FBA,
        "draw_big_gr_fn": 0x25A8,
        "ver_addr": 0x3A96,
        "ver_orig": (
            '4fe168e28be00e94d01048e261e28be00e94d01045e36ae18be00e94d01042e061e18be00e94d01040e46ae0'
            '8be00e94d01047e067e08be00e94d010'
        ),
        "master_tx_sites": [],
        "slave_rx_sites": [
            {
                "addr": 0x2BB6,
                "end": 0x2BDE,
                "page": 6,
                "xs": [95, 89, 84, 78, 72],
                "fn": 0x1E16,
                "orig_hex": '4ce16fe586e02cd945e169e586e028d94ae064e586e024d94fe16ee486e020d94ee068e486e01cd9',
            },
        ],
        "cfn_disp_entry": 0x3A82,
        "cfn_page_reg": 25,
        "cfn_hl": 0x3F98,
        "cfn_sb_lds": 0x3F18,
        "cfn_sb_reg": 20,
        "cfn_sb_orig": '40913b30',
        "cfn_up_wrap": 0x8BEA,
        "cfn_dn_wrap": 0x98F6,
        "cfn_val_up": 0x8C00,
        "cfn_val_up_orig": '80913b30',
        "cfn_val_up_exit": 0x98A6,
        "cfn_val_dn": 0x990C,
        "cfn_val_dn_orig": '80913b30',
        "cfn_val_dn_exit": 0xA58E,
        "id_gate_start": 0x8C32,
        "id_gate_ret": 0x98A6,
        "opt_btn": {
            "addr": 0x84B0,
            "kind": 'cn',
            "orig_hex": '809169388f5f853018f48093693802c010926938',
        },
        "ee_rd_fn": 0x174C,
        "ee_wr_fn": 0x17CA,
        "ee_reset_end": 0x50BA,
        "ee_reset_orig": 'df91cf91',
        "ee_load_end": 0x5586,
        "ee_load_orig": 'df91cf91',
        "ee_save_end": 0x595E,
        "ee_save_orig": 'df91cf91',
        "gr_btn": {
            "addr": 0x82AA,
            "end": 0x82C2,
            "ret": True,
            "orig_hex": '809176388f5f843018f480937638089581e0809376380895',
        },
        "draw_gr_fn": 0x2C0A,
        "draw_gr_sw": 0x2C12,
        "draw_gr_sw_end": 0x2C52,
        "draw_gr_sw_orig": (
            '411103c048e0c7dc1bc0413019f440e0c2dc16c0423019f441e0bddc11c0433019f442e0b8dc0cc0443019f4'
            '43e0b3dc07c0453019f444e0aedc02c045e0abdc'
        ),
        "slave_gr_lds": [
            {"addr": 0x45FC, "orig_hex": '40917638'},
            {"addr": 0x46BE, "orig_hex": '40917638'},
            {"addr": 0x480E, "orig_hex": '40917638'},
        ],
        "rf_entry": 0xC406,
        "rf_match": 0xC40E,
        "rf_reg": 18,
        "rf_match_orig": '2091763830e0275f3f4f',
        "rf_ok": 0xC420,
        "rf_rej": 0xC774,
        "spd_fn": 0x2D1E,
        "spd_body_start": 0x2D30,
        "spd_done": 0x2F74,
        "spd_body_orig": (
            'e42ff0e0e932f10508f09cc0e05efd4f0c94a482f12cd12c6894ee24e2f806e0eac00f2ef3e0ff2ef02dd12c'
            '6894ee24e2f806e0e0c00f2ef7e0ff2ef02dd12c6894ee24e2f806e0d6c0f12cd12c6894ee24e1f803e0cfc0'
            '0f2ef3e0ff2ef02dd12c6894ee24e1f803e0c5c00f2ef7e0ff2ef02dd12c6894ee24e1f803e0bbc0f12cd12c'
            '0f2ef6e0ef2ef02d01e0b3c00f2ef3e0ff2ef02dd12c0f2ef6e0ef2ef02d01e0a8c00f2ef7e0ff2ef02dd12c'
            '0f2ef6e0ef2ef02d01e09dc0f12cd12ce12c08e098c00f2ef3e0ff2ef02dd12ce12c08e090c00f2ef7e0ff2e'
            'f02dd12ce12c08e088c0f12cd12ce12c04e083c00f2ef3e0ff2ef02dd12ce12c04e07bc00f2ef7e0ff2ef02d'
            'd12ce12c04e073c0f12cd12ce12c02e06ec00f2ef3e0ff2ef02dd12ce12c02e066c00f2ef7e0ff2ef02dd12c'
            'e12c02e05ec0f12cd12ce12c01e059c04f3f09f067c06c2f6a5048e1812f9bd86c2f61514fe0812f96d86c2f'
            '68514fe0812f91d86dc06c2f6a50402f812f8bd8ee2029f06c2f61514e2d812f84d8dd2029f06c2f68514d2d'
            '812f7dd8ff2009f457c06c2f605241e48d2f0e940b0f6c2f665240e08d2f0e94350f6c2f6c524fe38d2f0e94'
            '0b0f6c2f6e524f2d8d2f0e94350f3ec00f2ef3e0ff2ef02d6894dd24d3f86894ee24e1f801e00bc00f2ef7e0'
            'ff2ef02d6894dd24d3f86894ee24e1f801e0d12fd15041e06c2f8d2f0e94350f6c2f65504ee38d2f0e940b0f'
            '002309f4afcfa9cfd12fd15041e06c2f8d2f0e94350f6c2f65504ee38d2f0e940b0ff12c6894dd24d3f86894'
            'ee24e1f801e093cf'
        ),
        "rf_disp_round": {
            "addr": 0xC6EE,
            "end": 0xC708,
            "orig_hex": '982f987f877021f4ce57d74c98832ec0ce57d74c985f988329c0',
            "exit": 0xC75A,
            "use_y": True,
            "idx_reg": 28,
        },
        "cfn_hl_orig": '8c2f90e0',
        "fec_up_cave": {
            "start": 0x929A,
            "end": 0x9414,
            "exit": 0x97CA,
            "orig_hex": (
                '223109f444c008f5283009f45ec078f4223009f46cc020f4222309f46dc0a8c0243009f45ec0263009f0a2c0'
                '54c02c3009f43fc020f42a3009f09ac040c02e3091f1203109f094c028c0263f09f472c078f4203f09f480c0'
                '20f42e3e09f088c081c0223f09f472c0243f09f081c068c02a3f09f453c020f4283f09f079c054c02c3f09f4'
                '45c02e3f09f072c03bc0fc01ef5dff4c20e120834bc2fc01ef5dff4c2ee0208345c2fc01ef5dff4c2ce02083'
                '3fc2fc01ef5dff4c2ae0208339c2fc01ef5dff4c28e0208333c2fc01ef5dff4c26e020832dc2fc01ef5dff4c'
                '24e0208327c2fc01ef5dff4c22e0208321c2fc01ef5dff4c10821cc2fc01ef5dff4c2eef208316c2fc01ef5d'
                'ff4c2cef208310c2fc01ef5dff4c2aef20830ac2fc01ef5dff4c28ef208304c2fc01ef5dff4c26ef2083fec1'
                'fc01ef5dff4c24ef2083f8c1fc01ef5dff4c22ef2083f2c1fc01ef5dff4c20ef2083ecc1fc01ef5dff4c2eee'
                '2083e6c1fc01ef5dff4c2eee2083e0c1fc01ef5dff4c1082dbc1'
            ),
        },
        "fec_dn_cave": {
            "start": 0x9FBA,
            "end": 0xA12C,
            "exit": 0xA4C6,
            "orig_hex": (
                '223109f4abc010f5283009f489c078f4223009f473c020f4222309f469c0a4c0243009f471c0263009f09ec0'
                '73c02c3009f482c020f42a3009f096c077c02e3009f480c0203109f08fc082c0263f99f168f4203ff1f020f4'
                '2e3e09f085c013c0223fe9f0243f09f07fc01fc02a3f79f120f4283f09f078c024c02c3f71f12e3f09f072c0'
                '30c0fc01ef5dff4c20ef20833dc2fc01ef5dff4c22ef208337c2fc01ef5dff4c24ef208331c2fc01ef5dff4c'
                '26ef20832bc2fc01ef5dff4c28ef208325c2fc01ef5dff4c2aef20831fc2fc01ef5dff4c2cef208319c2fc01'
                'ef5dff4c2eef208313c2fc01ef5dff4c10820ec2fc01ef5dff4c22e0208308c2fc01ef5dff4c24e0208302c2'
                'fc01ef5dff4c26e02083fcc1fc01ef5dff4c28e02083f6c1fc01ef5dff4c2ae02083f0c1fc01ef5dff4c2ce0'
                '2083eac1fc01ef5dff4c2ee02083e4c1fc01ef5dff4c20e12083dec1fc01ef5dff4c22e12083d8c1fc01ef5d'
                'ff4c22e12083d2c1fc01ef5dff4c1082cdc1'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x38EE,
        "bss_total_ext": 54,
        "ch_ram": 0x302D,
        "set_ch_addr": 0xC282,
        "set_ch_body_start": 0xC28A,
        "set_ch_body_end": 0xC2AC,
        "set_ch_body_orig": 'fe01ea56f34d60818de0ebddfe01ea58f34d60818ee0e5ddca5ad34d68818fe0e0dd',
        "f2_tbl": 0x2C96,
        "f1_tbl": 0x2C76,
        "f0_tbl": 0x2C56,
        "tx_fifo_addr": 0xBFDA,
        "tx_fifo_orig": '462fbc018fe7a6ce',
        "write_burst_fn": 0xBD2E,
        "rx_fifo_addr": 0xBFE2,
        "rx_fifo_orig": '462fbc018fefcdce',
        "read_burst_fn": 0xBD84,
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
