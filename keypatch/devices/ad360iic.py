# -*- coding: utf-8 -*-
"""Godox AD360II-C V2.8（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能扩展补丁模块。

100% 保留原版 C.Fn `LIGHT` 不劫持；扩展 C.Fn 菜单新增独立 `KEY` 项（SRAM `0x39EB`，`OFF`/`ON`/`AR` 抗重放三态，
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
    "id": 'ad360iic',
    "name": 'Godox AD360II-C',
    "kind": 'flash',
    "model": 'AD360II-C',
    "firmware_version": 'V9.1.2',
    "filename": 'AD360IIC_V2.8.fri',
    "fri_size": 0x3ABBF,
    "fri_sha256": 'a40b992962207b1e6d80ede3b38e2e6df62ed6e88b148400f45c4c219893763a',
    "fri_model": 'AD360II-C',
    "arch_flag": 0,
    "payload_size": 0x14E0A,
    "mode": 'cfn',
    "sync_fn": 0xDF56,
    "sync_end": 0xDF8A,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e94ed9dc62f672f84e09edd6c2f85e09bdd84e190e09edc83e357dd88ee'
        '93e099dccf910895'
    ),
    "div_fn": 0x13BDA,
    "write_reg_fn": 0xDAAC,
    "delay_fn": 0xD8B8,
    "write_cmd_fn": 0xDA2E,
    "settings_base": 0x3960,
    "id_idx": 7,
    "id_addr": 0x3967,
    "flag_idx": 9,
    "flag_addr": 0x39EB,
    "flag_max": 2,
    "key_on_val": 1,
    "mask_val": 0,
    "switch_label": 'C.Fn KEY=ON/AR',
    "gates": [],
    "masks": [],
    "power_spec": {
        "is_8ev": True,
        "is_ad600": False,
        "is_ad360": True,
        "df": 0x13CDE,
        "oem_max_pwr": 56,
        "oem_max_idx": 21,
        "od11_flag": 0x39E9,
        "last_pwr_ram": 0x39EA,
        "p2i_addr": 0x7050,
        "p2i_end": 0x7118,
        "p2i_orig_hex": (
            'e82ff0e0e933f10508f05bc0ef5bfd4f0c94519e10928839089581e080938839089582e080938839089583e0'
            '80938839089584e080938839089585e080938839089586e080938839089587e080938839089588e080938839'
            '089589e08093883908958ae08093883908958be08093883908958ce08093883908958de08093883908958ee0'
            '8093883908958fe080938839089580e180938839089581e180938839089582e180938839089583e180938839'
            '089584e180938839089585e1809388390895109288390895'
        ),
        "idx_ram": 0x3988,
        "pwr_arr": 0x3978,
        "disp_arr": 0x399C,
        "vcap_addr": 0x396E,
        "tbl2_ram": None,
        "full_us": 0x159A,
        "low_us": [87, 80, 74, 69, 64, 60, 55, 50, 48],
        "low_us2": None,
        "pulse_out_lo": 0x31AD,
        "normal_m_entry": 0x7B02,
        "bss_cpi": {"addr": 0x18AE, "orig_hex": 'a93e'},
        "normal_m_p2i_sites": [
            {"addr": 0x75CC, "orig_hex": '41dd'},
            {"addr": 0x76EA, "orig_hex": 'b2dc'},
            {"addr": 0x7802, "orig_hex": '26dc'},
            {"addr": 0x791A, "orig_hex": '9adb'},
            {"addr": 0x7B16, "orig_hex": '9cda'},
            {"addr": 0x7B2E, "orig_hex": '90da'},
            {"addr": 0x7B36, "orig_hex": '8cda'},
        ],
        "vcap_load": {"addr": 0x7B4A, "orig_hex": 'e0916e39f0916f39'},
        "clamp": {"addr": 0x7B80, "orig_hex": '2e3a85e138074105510508f4e901'},
        "t01_hook": {
            "p2i_call_addr": 0x3A12,
            "p2i_call_orig": '0e942838',
            "tbl_read_addr": 0x3A24,
            "tbl_read_orig": '20813181',
        },
        "dial_up": {
            "start": 0xAC80,
            "end": 0xAE8C,
            "exit": 0xB4D6,
            "gr_ram": 0x315F,
            "orig_hex": (
                '2d3109f49fc040f52d3009f4c7c090f4253009f4d9c038f4222309f4e4c0223009f0eac0d7c0283009f4c8c0'
                '2a3009f0e3c0bac0253109f49bc038f4203109f4a7c0223109f0d8c099c0283109f48ac02a3109f0d1c07cc0'
                '2d3209f447c090f4253209f459c038f4203209f465c0223209f0c2c057c0283209f448c02a3209f0bbc03ac0'
                '2533e1f030f4203349f1223309f0b2c01bc0283369f02f3f09f0acc0fc01e858f64c28e32083fc01e456f64c'
                '2083d1c3fc01e858f64c25e32083cbc3fc01e858f64c22e32083c5c3fc01e858f64c20e32083fc01e456f64c'
                '2083bbc3fc01e858f64c2de22083b5c3fc01e858f64c2ae22083afc3fc01e858f64c28e22083fc01e456f64c'
                '2083a5c3fc01e858f64c25e220839fc3fc01e858f64c22e2208399c3fc01e858f64c20e22083fc01e456f64c'
                '20838fc3fc01e858f64c2de1208389c3fc01e858f64c2ae1208383c3fc01e858f64c28e12083fc01e456f64c'
                '208379c3fc01e858f64c25e1208373c3fc01e858f64c22e120836dc3fc01e858f64c20e12083fc01e456f64c'
                '208363c3fc01e858f64c2de020835dc3fc01e858f64c2ae0208357c3fc01e858f64c28e02083fc01e456f64c'
                '20834dc3fc01e858f64c25e0208347c3fc01e858f64c22e0208341c3fc01e858f64c1082fc01e456f64c1082'
                '38c3fc01e858f64c1082fc01e456f64c10822fc3fc01e858f64c28e32083fc01e456f64c208325c3'
            ),
        },
        "dial_dn": {
            "start": 0xB9BA,
            "end": 0xBBD0,
            "exit": 0xC1F8,
            "gr_ram": 0x315F,
            "orig_hex": (
                '3d3109f4a6c040f53d3009f4cec090f4353009f4e0c038f4332309f4ecc0323009f0efc0e2c0383009f4cfc0'
                '3a3009f0e8c0c5c0353109f4a2c038f4303109f4aec0323109f0ddc0a4c0383109f491c03a3109f0d6c087c0'
                '3d3209f44ec090f4353209f460c038f4303209f46cc0323209f0c7c062c0383209f44fc03a3209f0c0c045c0'
                '353319f130f4303381f1323309f0b7c026c0383369f03f3f09f0b1c0fc01e858f64c2fef2083fc01e456f64c'
                '2083c5c3233009f0c2c3fc01e858f64c2fef2083fc01e456f64c2083b8c3fc01e858f64c28e32083fc01e456'
                'f64c2083aec3fc01e858f64c25e32083a8c3fc01e858f64c22e32083a2c3fc01e858f64c20e32083fc01e456'
                'f64c208398c3fc01e858f64c2de2208392c3fc01e858f64c2ae220838cc3fc01e858f64c28e22083fc01e456'
                'f64c208382c3fc01e858f64c25e220837cc3fc01e858f64c22e2208376c3fc01e858f64c20e22083fc01e456'
                'f64c20836cc3fc01e858f64c2de1208366c3fc01e858f64c2ae1208360c3fc01e858f64c28e12083fc01e456'
                'f64c208356c3fc01e858f64c25e1208350c3fc01e858f64c22e120834ac3fc01e858f64c20e12083fc01e456'
                'f64c208340c3fc01e858f64c2de020833ac3fc01e858f64c2ae0208334c3fc01e858f64c28e02083fc01e456'
                'f64c20832ac3fc01e858f64c25e0208324c3fc01e858f64c22e020831ec3fc01e858f64c28e32083fc01e456'
                'f64c208314c3'
            ),
        },
        "enc_eep": {
            "start": 0xDC2A,
            "end": 0xDD0C,
            "inv_ret": 70,
            "orig_hex": (
                '8a3109f456c020f58a3009f45ec078f4823009f460c020f4882309f45ec05fc0853009f456c0883009f059c0'
                '50c0823109f445c038f48d3009f445c0803109f04ec03fc08531c9f1883109f048c033c08a3219f168f48232'
                '31f128f48d3139f18032e9f522c08532e1f08832c1f517c0823369f028f48d3271f0803381f509c0853319f0'
                '8f3f59f5089583e408958fe308958ce3089589e3089585e3089582e308958fe208958be2089588e2089585e2'
                '089581e208958ee108958be1089587e1089584e1089581e108958de008958ae0089587e0089583e0089580e0'
                '089586e40895'
            ),
        },
        "dec_eep": {
            "start": 0xDD0C,
            "end": 0xDDC0,
            "orig_hex": (
                '8f3f61f1863460f5833460f58f3360f58c3360f5893360f5853360f5823360f58f3260f58b3260f5883260f5'
                '853260f5813260f58e3160f58b3160f5873160f5843160f5813160f58d3060f58a3060f5873060f5833060f1'
                '82e008958fef089588e3089585e3089582e3089580e308958de208958ae2089588e2089585e2089582e20895'
                '80e208958de108958ae1089588e1089585e1089582e1089580e108958de008958ae0089588e0089585e00895'
                '80e00895'
            ),
        },
        "m_disp_fn": 0x4136,
        "disp_page": 6,
        "big_digit_fn": 0x3360,
        "slash_fn": 0x2C3C,
        "after_dig": 0x41EC,
        "multi_ram": 0x31B4,
        "fb_addr": 0x31C0,
        "disp_def": {"addr": 0x41C6, "orig_hex": 'fe01e456'},
        "case_0": {"addr": 0x42FA, "orig_hex": '40e011e0'},
        "ui_hook": {"addr": 0x6244, "orig_hex": '0e943265', "resume_pc": 0xCA64, "sub_ram": 0x399A, "cfn_open_ram": 0x31A5},
        "bss_hi": {"addr": 0x18A4, "reg": 18, "orig_val": 57, "orig_hex": '29e3'},
        "extra_vcap_clamps": [
            {"entry": 0x75C0, "vcap": 0x75E6, "clamp": 0x761C},
            {"entry": 0x76DE, "vcap": 0x76FE, "clamp": 0x7734},
            {"entry": 0x77F6, "vcap": 0x7816, "clamp": 0x784C},
            {"entry": 0x790E, "vcap": 0x792E, "clamp": 0x7964},
        ],
    },
    "flash_ext": {
        "kind": 'famb',
        "cfn_count_orig": 9,
        "cfn_sel_ram": 0x3181,
        "key_ram": 0x39EB,
        "ext_gr_ram": 0x39EC,
        "opt_ram": 0x39ED,
        "wireless_ram": 0x3981,
        "gr_ram": 0x398F,
        "gr_1based": False,
        "sw_cave": {
            "start": 0x0482,
            "end": 0x04F4,
            "orig_hex": (
                '853889388138893889387d3889388938793889387538893889387138893889386d3889386938893889386538'
                '89388938613889385d3889388938593889388938553889385138893889384d38893889384938893845388938'
                '89384138893889383d3889383938893889383538893889383238'
            ),
        },
        "extra_caves": [
            {
                "start": 0xAA3A,
                "end": 0xAC44,
                "orig_hex": (
                    '09f49fc040f52d3009f4c7c090f4253009f4d9c038f4222309f4e4c0223009f0eac0d7c0283009f4c8c02a30'
                    '09f0e3c0bac0253109f49bc038f4203109f4a7c0223109f0d8c099c0283109f48ac02a3109f0d1c07cc02d32'
                    '09f447c090f4253209f459c038f4203209f465c0223209f0c2c057c0283209f448c02a3209f0bbc03ac02533'
                    'e1f030f4203349f1223309f0b2c01bc0283369f02f3f09f0acc0fc01e858f64c28e32083fc01e456f64c2083'
                    'f5c4fc01e858f64c25e32083efc4fc01e858f64c22e32083e9c4fc01e858f64c20e32083fc01e456f64c2083'
                    'dfc4fc01e858f64c2de22083d9c4fc01e858f64c2ae22083d3c4fc01e858f64c28e22083fc01e456f64c2083'
                    'c9c4fc01e858f64c25e22083c3c4fc01e858f64c22e22083bdc4fc01e858f64c20e22083fc01e456f64c2083'
                    'b3c4fc01e858f64c2de12083adc4fc01e858f64c2ae12083a7c4fc01e858f64c28e12083fc01e456f64c2083'
                    '9dc4fc01e858f64c25e1208397c4fc01e858f64c22e1208391c4fc01e858f64c20e12083fc01e456f64c2083'
                    '87c4fc01e858f64c2de0208381c4fc01e858f64c2ae020837bc4fc01e858f64c28e02083fc01e456f64c2083'
                    '71c4fc01e858f64c25e020836bc4fc01e858f64c22e0208365c4fc01e858f64c1082fc01e456f64c10825cc4'
                    'fc01e858f64c1082fc01e456f64c108253c4fc01e858f64c28e32083fc01e456f64c208349c4'
                ),
            },
            {
                "start": 0xB76A,
                "end": 0xB97E,
                "orig_hex": (
                    '09f4a6c040f53d3009f4cec090f4353009f4e0c038f4332309f4ecc0323009f0efc0e2c0383009f4cfc03a30'
                    '09f0e8c0c5c0353109f4a2c038f4303109f4aec0323109f0ddc0a4c0383109f491c03a3109f0d6c087c03d32'
                    '09f44ec090f4353209f460c038f4303209f46cc0323209f0c7c062c0383209f44fc03a3209f0c0c045c03533'
                    '19f130f4303381f1323309f0b7c026c0383369f03f3f09f0b1c0fc01e858f64c2fef2083fc01e456f64c2083'
                    'eec4233009f0ebc4fc01e858f64c2fef2083fc01e456f64c2083e1c4fc01e858f64c28e32083fc01e456f64c'
                    '2083d7c4fc01e858f64c25e32083d1c4fc01e858f64c22e32083cbc4fc01e858f64c20e32083fc01e456f64c'
                    '2083c1c4fc01e858f64c2de22083bbc4fc01e858f64c2ae22083b5c4fc01e858f64c28e22083fc01e456f64c'
                    '2083abc4fc01e858f64c25e22083a5c4fc01e858f64c22e220839fc4fc01e858f64c20e22083fc01e456f64c'
                    '208395c4fc01e858f64c2de120838fc4fc01e858f64c2ae1208389c4fc01e858f64c28e12083fc01e456f64c'
                    '20837fc4fc01e858f64c25e1208379c4fc01e858f64c22e1208373c4fc01e858f64c20e12083fc01e456f64c'
                    '208369c4fc01e858f64c2de0208363c4fc01e858f64c2ae020835dc4fc01e858f64c28e02083fc01e456f64c'
                    '208353c4fc01e858f64c25e020834dc4fc01e858f64c22e0208347c4fc01e858f64c28e32083fc01e456f64c'
                    '20833dc4'
                ),
            },
        ],
        "master_dial_up": {"addr": 0xAA38, "orig_hex": '2d31'},
        "master_dial_dn": {"addr": 0xB768, "orig_hex": '3d31'},
        "draw_char_fn": 0x2512,
        "draw_sym_fn": 0x21EA,
        "draw_sm_fn": 0x223E,
        "draw_mid_fn": 0x238E,
        "draw_big_gr_fn": 0x291A,
        "ver_addr": 0x57D6,
        "ver_orig": (
            '4fe168e28be00e94891248e261e28be00e94891245e36ae18be00e94891242e061e18be00e94891240e46ae0'
            '8be00e94891248e067e08be00e948912'
        ),
        "master_tx_sites": [
            {
                "addr": 0x3500,
                "end": 0x353C,
                "page": 6,
                "xs": [100, 92, 86, 80, 74, 69],
                "fn": 0x21EA,
                "orig_hex": (
                    '46e164e686e00e94f5104ae06ce586e00e94f5104ce166e586e00e94f5104de160e586e00e94f5104ee06ae4'
                    '86e00e94f5104be165e486e00e94f510'
                ),
            },
            {
                "addr": 0x355E,
                "end": 0x359A,
                "page": 8,
                "xs": [95, 87, 81, 75, 69, 64],
                "fn": 0x21EA,
                "orig_hex": (
                    '46e16fe588e00e94f5104ae067e588e00e94f5104ce161e588e00e94f5104de16be488e00e94f5104ee065e4'
                    '88e00e94f5104be160e488e00e94f510'
                ),
            },
        ],
        "slave_rx_sites": [
            {
                "addr": 0x35BC,
                "end": 0x35EE,
                "page": 6,
                "xs": [95, 89, 84, 78, 72],
                "fn": 0x21EA,
                "orig_hex": (
                    '4ce16fe586e00e94f51045e169e586e00e94f5104ae064e586e00e94f5104fe16ee486e00e94f5104ee068e4'
                    '86e00e94f510'
                ),
            },
        ],
        "cfn_disp_entry": 0x57C2,
        "cfn_page_reg": 25,
        "cfn_hl": 0x5DE4,
        "cfn_sb_lds": 0x5D64,
        "cfn_sb_reg": 20,
        "cfn_sb_orig": '40918131',
        "cfn_up_wrap": 0xA8D8,
        "cfn_dn_wrap": 0xB5FA,
        "cfn_val_up": 0xA8EE,
        "cfn_val_up_orig": '80918131',
        "cfn_val_up_exit": 0xB5B2,
        "cfn_val_dn": 0xB610,
        "cfn_val_dn_orig": '80918131',
        "cfn_val_dn_exit": 0xC2C0,
        "id_gate_start": 0xA940,
        "id_gate_ret": 0xB5B2,
        "opt_btn": {
            "addr": 0x9EAC,
            "kind": 'cn',
            "orig_hex": '809181398f5f853018f48093813902c010928139',
        },
        "ee_rd_fn": 0x192A,
        "ee_wr_fn": 0x19A8,
        "ee_reset_end": 0x6528,
        "ee_reset_orig": 'df91cf91',
        "ee_load_end": 0x6A30,
        "ee_load_orig": 'df91cf91',
        "ee_save_end": 0x6D78,
        "ee_save_orig": 'df91cf91',
        "gr_btn": {
            "addr": 0x9AD6,
            "end": 0x9AEC,
            "ret": True,
            "orig_hex": '80918f398f5f853018f480938f39089510928f390895',
        },
        "draw_gr_fn": 0x361C,
        "draw_gr_sw": 0x36D0,
        "draw_gr_sw_end": 0x36FC,
        "draw_gr_sw_orig": '411102c022d912c0413011f41ed90ec0423011f41ad90ac0433011f416d906c0443011f412d902c045e00fd9',
        "slave_gr_lds": [
            {"addr": 0x3FE4, "orig_hex": '40918f39'},
            {"addr": 0x4660, "orig_hex": '40918f39'},
            {"addr": 0x556E, "orig_hex": '40918f39'},
        ],
        "rf_entry": 0xE09A,
        "rf_match": 0xE0A2,
        "rf_reg": 18,
        "rf_match_orig": '20918f3930e0265f3f4f',
        "rf_ok": 0xE0B4,
        "rf_rej": 0xE470,
        "spd_fn": 0x3788,
        "spd_body_start": 0x379A,
        "spd_done": 0x39EA,
        "spd_body_orig": (
            'e42ff0e0e633f10508f09cc0ed5dfe4f0c94519ef12cd12c6894ee24e2f806e0f0c00f2ef3e0ff2ef02dd12c'
            '6894ee24e2f806e0e6c00f2ef7e0ff2ef02dd12c6894ee24e2f806e0dcc0f12cd12c6894ee24e1f803e0d5c0'
            '0f2ef3e0ff2ef02dd12c6894ee24e1f803e0cbc00f2ef7e0ff2ef02dd12c6894ee24e1f803e0c1c0f12cd12c'
            '0f2ef6e0ef2ef02d01e0b9c00f2ef3e0ff2ef02dd12c0f2ef6e0ef2ef02d01e0aec00f2ef7e0ff2ef02dd12c'
            '0f2ef6e0ef2ef02d01e0a3c0f12cd12ce12c08e09ec00f2ef3e0ff2ef02dd12ce12c08e096c00f2ef7e0ff2e'
            'f02dd12ce12c08e08ec0f12cd12ce12c04e089c00f2ef3e0ff2ef02dd12ce12c04e081c00f2ef7e0ff2ef02d'
            'd12ce12c04e079c0f12cd12ce12c02e074c00f2ef3e0ff2ef02dd12ce12c02e06cc00f2ef7e0ff2ef02dd12c'
            'e12c02e064c0f12cd12ce12c01e05fc04f3f09f06dc06c2f6a5048e1812f0e94c7116c2f61514fe0812f0e94'
            'c7116c2f68514fe0812f0e94c71170c06c2f6a50402f812f0e94c711ee2031f06c2f61514e2d812f0e94c711'
            'dd2031f06c2f68514d2d812f0e94c711ff2009f457c06c2f605241e48d2f0e94f5106c2f665240e08d2f0e94'
            '1f116c2f6c524fe38d2f0e94f5106c2f6e524f2d8d2f0e941f113ec00f2ef3e0ff2ef02d6894dd24d3f86894'
            'ee24e1f801e00bc00f2ef7e0ff2ef02d6894dd24d3f86894ee24e1f801e0d12fd15041e06c2f8d2f0e941f11'
            '6c2f65504ee38d2f0e94f510002309f4adcfa6cfd12fd15041e06c2f8d2f0e941f116c2f65504ee38d2f0e94'
            'f510f12c6894dd24d3f86894ee24e1f801e090cf'
        ),
        "rf_disp_round": None,
        "cfn_hl_orig": '8c2f90e0',
        "fec_up_cave": {
            "start": 0xAFC4,
            "end": 0xB13E,
            "exit": 0xB4D6,
            "orig_hex": (
                '283109f444c008f52b3009f45ec078f4233009f46cc020f4222309f46dc0a8c0253009f45ec0283009f0a2c0'
                '54c0203109f43fc020f42d3009f09ac040c0233191f1253109f094c028c0233f09f472c078f42b3e09f480c0'
                '20f4283e09f088c081c02d3e09f472c0203f09f081c068c0283f09f453c020f4253f09f079c054c02b3f09f4'
                '45c02d3f09f072c03bc0fc01ef5bf64c25e120833cc2fc01ef5bf64c23e1208336c2fc01ef5bf64c20e12083'
                '30c2fc01ef5bf64c2de020832ac2fc01ef5bf64c2be0208324c2fc01ef5bf64c28e020831ec2fc01ef5bf64c'
                '25e0208318c2fc01ef5bf64c23e0208312c2fc01ef5bf64c10820dc2fc01ef5bf64c2def208307c2fc01ef5b'
                'f64c2bef208301c2fc01ef5bf64c28ef2083fbc1fc01ef5bf64c25ef2083f5c1fc01ef5bf64c23ef2083efc1'
                'fc01ef5bf64c20ef2083e9c1fc01ef5bf64c2dee2083e3c1fc01ef5bf64c2bee2083ddc1fc01ef5bf64c28ee'
                '2083d7c1fc01ef5bf64c28ee2083d1c1fc01ef5bf64c1082ccc1'
            ),
        },
        "fec_dn_cave": {
            "start": 0xBD10,
            "end": 0xBE82,
            "exit": 0xC1F8,
            "orig_hex": (
                '283109f4abc010f52b3009f489c078f4233009f473c020f4222309f469c0a4c0253009f471c0283009f09ec0'
                '73c0203109f482c020f42d3009f096c077c0233109f480c0253109f08fc082c0233f99f168f42b3ef1f020f4'
                '283e09f085c013c02d3ee9f0203f09f07fc01fc0283f79f120f4253f09f078c024c02b3f71f12d3f09f072c0'
                '30c0fc01ef5bf64c2bee20832bc2fc01ef5bf64c2dee208325c2fc01ef5bf64c20ef20831fc2fc01ef5bf64c'
                '23ef208319c2fc01ef5bf64c25ef208313c2fc01ef5bf64c28ef20830dc2fc01ef5bf64c2bef208307c2fc01'
                'ef5bf64c2def208301c2fc01ef5bf64c1082fcc1fc01ef5bf64c23e02083f6c1fc01ef5bf64c25e02083f0c1'
                'fc01ef5bf64c28e02083eac1fc01ef5bf64c2be02083e4c1fc01ef5bf64c2de02083dec1fc01ef5bf64c20e1'
                '2083d8c1fc01ef5bf64c23e12083d2c1fc01ef5bf64c25e12083ccc1fc01ef5bf64c28e12083c6c1fc01ef5b'
                'f64c28e12083c0c1fc01ef5bf64c1082bbc1'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x39EE,
        "bss_total_ext": 54,
        "ch_ram": 0x317B,
        "set_ch_addr": 0xDF16,
        "set_ch_body_start": 0xDF1E,
        "set_ch_body_end": 0xDF40,
        "set_ch_body_orig": 'fe01ec53f04d60818de0c1ddfe01ec55f04d60818ee0bbddcc57d04d68818fe0b6dd',
        "f2_tbl": 0x2FC4,
        "f1_tbl": 0x2FA4,
        "f0_tbl": 0x2F84,
        "tx_fifo_addr": 0xDC1A,
        "tx_fifo_orig": '462fbc018fe7a6ce',
        "write_burst_fn": 0xD96E,
        "rx_fifo_addr": 0xDC22,
        "rx_fifo_orig": '462fbc018fefcdce',
        "read_burst_fn": 0xD9C4,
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
