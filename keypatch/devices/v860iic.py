# -*- coding: utf-8 -*-
"""Godox V860IIC V1.8（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能扩展补丁模块。

100% 保留原版 C.Fn `LIGHT` 不劫持；扩展 C.Fn 菜单新增独立 `KEY` 项（SRAM `0x3BAB`，`OFF`/`ON`/`AR` 抗重放三态，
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
    "id": 'v860iic',
    "name": 'Godox V860IIC',
    "kind": 'flash',
    "model": 'V860IIC',
    "firmware_version": 'V9.1.2',
    "filename": 'V860IIC_V1.8.fri',
    "fri_size": 0x41415,
    "fri_sha256": '9fcf897f1ccf924438ad17d79d6f636bc07e05c1243e1c69d5c444c9d36c96df',
    "fri_model": 'V860IIC',
    "arch_flag": 0,
    "payload_size": 0x17320,
    "mode": 'cfn',
    "sync_fn": 0xFEB4,
    "sync_end": 0xFEE8,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e94a7afc62f672f84e09edd6c2f85e09bdd84e190e09edc83e357dd88ee'
        '93e099dccf910895'
    ),
    "div_fn": 0x15F4E,
    "write_reg_fn": 0xFA0A,
    "delay_fn": 0xF816,
    "write_cmd_fn": 0xF98C,
    "settings_base": 0x3B18,
    "id_idx": 9,
    "id_addr": 0x3B21,
    "flag_idx": 11,
    "flag_addr": 0x3BAB,
    "flag_max": 2,
    "key_on_val": 1,
    "mask_val": 0,
    "switch_label": 'C.Fn KEY=ON/AR',
    "gates": [],
    "masks": [],
    "power_spec": {
        "is_8ev": True,
        "is_ad600": False,
        "is_ad360": False,
        "df": 0x16052,
        "oem_max_pwr": 56,
        "oem_max_idx": 21,
        "od11_flag": 0x3BA9,
        "last_pwr_ram": 0x3BAA,
        "p2i_addr": 0x7D0E,
        "p2i_end": 0x7DD6,
        "p2i_orig_hex": (
            'e82ff0e0e933f10508f05bc0e958fd4f0c940bb010923f3b089581e080933f3b089582e080933f3b089583e0'
            '80933f3b089584e080933f3b089585e080933f3b089586e080933f3b089587e080933f3b089588e080933f3b'
            '089589e080933f3b08958ae080933f3b08958be080933f3b08958ce080933f3b08958de080933f3b08958ee0'
            '80933f3b08958fe080933f3b089580e180933f3b089581e180933f3b089582e180933f3b089583e180933f3b'
            '089584e180933f3b089585e180933f3b089510923f3b0895'
        ),
        "idx_ram": 0x3B3F,
        "pwr_arr": 0x3B2F,
        "disp_arr": 0x3B53,
        "vcap_addr": 0x3B26,
        "tbl2_ram": 0x332F,
        "full_us": 0x159A,
        "low_us": [51, 48, 45, 42, 39, 37, 34, 32, 30],
        "low_us2": [57, 54, 51, 48, 46, 43, 41, 39, 37],
        "pulse_out_lo": 0x335D,
        "normal_m_entry": 0x88B4,
        "bss_cpi": {"addr": 0x1914, "orig_hex": 'a93a'},
        "normal_m_p2i_sites": [
            {"addr": 0x81C0, "orig_hex": 'a6dd'},
            {"addr": 0x81D8, "orig_hex": '9add'},
            {"addr": 0x81E0, "orig_hex": '96dd'},
            {"addr": 0x845E, "orig_hex": '57dc'},
            {"addr": 0x85C4, "orig_hex": 'a4db'},
            {"addr": 0x872A, "orig_hex": 'f1da'},
            {"addr": 0x88C0, "orig_hex": '26da'},
        ],
        "vcap_load": {"addr": 0x88F0, "orig_hex": 'e091263bf091273b'},
        "clamp": {"addr": 0x8926, "orig_hex": '2e3a85e138074105510508f4e901'},
        "t01_hook": None,
        "dial_up": {
            "start": 0xC654,
            "end": 0xC860,
            "exit": 0xCEAA,
            "gr_ram": 0x330F,
            "orig_hex": (
                '2d3109f49fc040f52d3009f4c7c090f4253009f4d9c038f4222309f4e4c0223009f0eac0d7c0283009f4c8c0'
                '2a3009f0e3c0bac0253109f49bc038f4203109f4a7c0223109f0d8c099c0283109f48ac02a3109f0d1c07cc0'
                '2d3209f447c090f4253209f459c038f4203209f465c0223209f0c2c057c0283209f448c02a3209f0bbc03ac0'
                '2533e1f030f4203349f1223309f0b2c01bc0283369f02f3f09f0acc0fc01e15df44c28e32083fc01ed5af44c'
                '2083d1c3fc01e15df44c25e32083cbc3fc01e15df44c22e32083c5c3fc01e15df44c20e32083fc01ed5af44c'
                '2083bbc3fc01e15df44c2de22083b5c3fc01e15df44c2ae22083afc3fc01e15df44c28e22083fc01ed5af44c'
                '2083a5c3fc01e15df44c25e220839fc3fc01e15df44c22e2208399c3fc01e15df44c20e22083fc01ed5af44c'
                '20838fc3fc01e15df44c2de1208389c3fc01e15df44c2ae1208383c3fc01e15df44c28e12083fc01ed5af44c'
                '208379c3fc01e15df44c25e1208373c3fc01e15df44c22e120836dc3fc01e15df44c20e12083fc01ed5af44c'
                '208363c3fc01e15df44c2de020835dc3fc01e15df44c2ae0208357c3fc01e15df44c28e02083fc01ed5af44c'
                '20834dc3fc01e15df44c25e0208347c3fc01e15df44c22e0208341c3fc01e15df44c1082fc01ed5af44c1082'
                '38c3fc01e15df44c1082fc01ed5af44c10822fc3fc01e15df44c28e32083fc01ed5af44c208325c3'
            ),
        },
        "dial_dn": {
            "start": 0xD38E,
            "end": 0xD5A4,
            "exit": 0xDBCC,
            "gr_ram": 0x330F,
            "orig_hex": (
                '3d3109f4a6c040f53d3009f4cec090f4353009f4e0c038f4332309f4ecc0323009f0efc0e2c0383009f4cfc0'
                '3a3009f0e8c0c5c0353109f4a2c038f4303109f4aec0323109f0ddc0a4c0383109f491c03a3109f0d6c087c0'
                '3d3209f44ec090f4353209f460c038f4303209f46cc0323209f0c7c062c0383209f44fc03a3209f0c0c045c0'
                '353319f130f4303381f1323309f0b7c026c0383369f03f3f09f0b1c0fc01e15df44c2fef2083fc01ed5af44c'
                '2083c5c3233009f0c2c3fc01e15df44c2fef2083fc01ed5af44c2083b8c3fc01e15df44c28e32083fc01ed5a'
                'f44c2083aec3fc01e15df44c25e32083a8c3fc01e15df44c22e32083a2c3fc01e15df44c20e32083fc01ed5a'
                'f44c208398c3fc01e15df44c2de2208392c3fc01e15df44c2ae220838cc3fc01e15df44c28e22083fc01ed5a'
                'f44c208382c3fc01e15df44c25e220837cc3fc01e15df44c22e2208376c3fc01e15df44c20e22083fc01ed5a'
                'f44c20836cc3fc01e15df44c2de1208366c3fc01e15df44c2ae1208360c3fc01e15df44c28e12083fc01ed5a'
                'f44c208356c3fc01e15df44c25e1208350c3fc01e15df44c22e120834ac3fc01e15df44c20e12083fc01ed5a'
                'f44c208340c3fc01e15df44c2de020833ac3fc01e15df44c2ae0208334c3fc01e15df44c28e02083fc01ed5a'
                'f44c20832ac3fc01e15df44c25e0208324c3fc01e15df44c22e020831ec3fc01e15df44c28e32083fc01ed5a'
                'f44c208314c3'
            ),
        },
        "enc_eep": {
            "start": 0xFB88,
            "end": 0xFC6A,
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
            "start": 0xFC6A,
            "end": 0xFD1E,
            "orig_hex": (
                '8f3f61f1863460f5833460f58f3360f58c3360f5893360f5853360f5823360f58f3260f58b3260f5883260f5'
                '853260f5813260f58e3160f58b3160f5873160f5843160f5813160f58d3060f58a3060f5873060f5833060f1'
                '82e008958fef089588e3089585e3089582e3089580e308958de208958ae2089588e2089585e2089582e20895'
                '80e208958de108958ae1089588e1089585e1089582e1089580e108958de008958ae0089588e0089585e00895'
                '80e00895'
            ),
        },
        "m_disp_fn": 0x4CC8,
        "disp_page": 7,
        "big_digit_fn": 0x35E2,
        "slash_fn": 0x35E2,
        "after_dig": 0x4D82,
        "multi_ram": 0x3364,
        "fb_addr": 0x3370,
        "disp_def": {"addr": 0x4D58, "orig_hex": 'fe01ed5a'},
        "case_0": {"addr": 0x4E94, "orig_hex": '40e011e0'},
        "ui_hook": {"addr": 0x6EB6, "orig_hex": '0e942772', "resume_pc": 0xE44E, "sub_ram": 0x3B51, "cfn_open_ram": 0x3354},
        "bss_hi": {"addr": 0x190A, "reg": 18, "orig_val": 59, "orig_hex": '2be3'},
        "extra_vcap_clamps": [
            {"entry": 0x81B4, "vcap": 0x8216, "clamp": 0x824C},
            {"entry": 0x8452, "vcap": 0x848E, "clamp": 0x84C4},
            {"entry": 0x85B8, "vcap": 0x85F4, "clamp": 0x862A},
            {"entry": 0x871E, "vcap": 0x875A, "clamp": 0x8790},
        ],
    },
    "flash_ext": {
        "kind": 'famb',
        "cfn_count_orig": 11,
        "cfn_sel_ram": 0x3331,
        "key_ram": 0x3BAB,
        "ext_gr_ram": 0x3BAC,
        "opt_ram": 0x3BAD,
        "wireless_ram": 0x3B38,
        "gr_ram": 0x3B47,
        "gr_1based": False,
        "sw_cave": {
            "start": 0x04EE,
            "end": 0x0560,
            "orig_hex": (
                'e43ee83ee03ee83ee83edc3ee83ee83ed83ee83ed43ee83ee83ed03ee83ee83ecc3ee83ec83ee83ee83ec43e'
                'e83ee83ec03ee83ebc3ee83ee83eb83ee83ee83eb43ee83eb03ee83ee83eac3ee83ee83ea83ee83ea43ee83e'
                'e83ea03ee83ee83e9c3ee83e983ee83ee83e943ee83ee83e913e'
            ),
        },
        "extra_caves": [
            {
                "start": 0xC40E,
                "end": 0xC618,
                "orig_hex": (
                    '09f49fc040f52d3009f4c7c090f4253009f4d9c038f4222309f4e4c0223009f0eac0d7c0283009f4c8c02a30'
                    '09f0e3c0bac0253109f49bc038f4203109f4a7c0223109f0d8c099c0283109f48ac02a3109f0d1c07cc02d32'
                    '09f447c090f4253209f459c038f4203209f465c0223209f0c2c057c0283209f448c02a3209f0bbc03ac02533'
                    'e1f030f4203349f1223309f0b2c01bc0283369f02f3f09f0acc0fc01e15df44c28e32083fc01ed5af44c2083'
                    'f5c4fc01e15df44c25e32083efc4fc01e15df44c22e32083e9c4fc01e15df44c20e32083fc01ed5af44c2083'
                    'dfc4fc01e15df44c2de22083d9c4fc01e15df44c2ae22083d3c4fc01e15df44c28e22083fc01ed5af44c2083'
                    'c9c4fc01e15df44c25e22083c3c4fc01e15df44c22e22083bdc4fc01e15df44c20e22083fc01ed5af44c2083'
                    'b3c4fc01e15df44c2de12083adc4fc01e15df44c2ae12083a7c4fc01e15df44c28e12083fc01ed5af44c2083'
                    '9dc4fc01e15df44c25e1208397c4fc01e15df44c22e1208391c4fc01e15df44c20e12083fc01ed5af44c2083'
                    '87c4fc01e15df44c2de0208381c4fc01e15df44c2ae020837bc4fc01e15df44c28e02083fc01ed5af44c2083'
                    '71c4fc01e15df44c25e020836bc4fc01e15df44c22e0208365c4fc01e15df44c1082fc01ed5af44c10825cc4'
                    'fc01e15df44c1082fc01ed5af44c108253c4fc01e15df44c28e32083fc01ed5af44c208349c4'
                ),
            },
            {
                "start": 0xD13E,
                "end": 0xD352,
                "orig_hex": (
                    '09f4a6c040f53d3009f4cec090f4353009f4e0c038f4332309f4ecc0323009f0efc0e2c0383009f4cfc03a30'
                    '09f0e8c0c5c0353109f4a2c038f4303109f4aec0323109f0ddc0a4c0383109f491c03a3109f0d6c087c03d32'
                    '09f44ec090f4353209f460c038f4303209f46cc0323209f0c7c062c0383209f44fc03a3209f0c0c045c03533'
                    '19f130f4303381f1323309f0b7c026c0383369f03f3f09f0b1c0fc01e15df44c2fef2083fc01ed5af44c2083'
                    'eec4233009f0ebc4fc01e15df44c2fef2083fc01ed5af44c2083e1c4fc01e15df44c28e32083fc01ed5af44c'
                    '2083d7c4fc01e15df44c25e32083d1c4fc01e15df44c22e32083cbc4fc01e15df44c20e32083fc01ed5af44c'
                    '2083c1c4fc01e15df44c2de22083bbc4fc01e15df44c2ae22083b5c4fc01e15df44c28e22083fc01ed5af44c'
                    '2083abc4fc01e15df44c25e22083a5c4fc01e15df44c22e220839fc4fc01e15df44c20e22083fc01ed5af44c'
                    '208395c4fc01e15df44c2de120838fc4fc01e15df44c2ae1208389c4fc01e15df44c28e12083fc01ed5af44c'
                    '20837fc4fc01e15df44c25e1208379c4fc01e15df44c22e1208373c4fc01e15df44c20e12083fc01ed5af44c'
                    '208369c4fc01e15df44c2de0208363c4fc01e15df44c2ae020835dc4fc01e15df44c28e02083fc01ed5af44c'
                    '208353c4fc01e15df44c25e020834dc4fc01e15df44c22e0208347c4fc01e15df44c28e32083fc01ed5af44c'
                    '20833dc4'
                ),
            },
        ],
        "master_dial_up": {"addr": 0xC40C, "orig_hex": '2d31'},
        "master_dial_dn": {"addr": 0xD13C, "orig_hex": '3d31'},
        "draw_char_fn": 0x2F3C,
        "draw_sym_fn": 0x2AA8,
        "draw_sm_fn": 0x2C40,
        "draw_mid_fn": 0x2D90,
        "draw_big_gr_fn": 0x32C0,
        "ver_addr": 0x6366,
        "ver_orig": (
            '4fe168e28be00e949e1748e261e28be00e949e1745e36ae18be00e949e1741e061e18be00e949e1740e46ae0'
            '8be00e949e1748e067e08be00e949e17'
        ),
        "master_tx_sites": [
            {
                "addr": 0x4220,
                "end": 0x425C,
                "page": 6,
                "xs": [100, 92, 86, 80, 74, 69],
                "fn": 0x2AA8,
                "orig_hex": (
                    '46e164e686e00e9454154ae06ce586e00e9454154ce166e586e00e9454154de160e586e00e9454154ee06ae4'
                    '86e00e9454154be165e486e00e945415'
                ),
            },
            {
                "addr": 0x427E,
                "end": 0x42BA,
                "page": 8,
                "xs": [95, 87, 81, 75, 69, 64],
                "fn": 0x2AA8,
                "orig_hex": (
                    '46e16fe588e00e9454154ae067e588e00e9454154ce161e588e00e9454154de16be488e00e9454154ee065e4'
                    '88e00e9454154be160e488e00e945415'
                ),
            },
        ],
        "slave_rx_sites": [
            {
                "addr": 0x42DC,
                "end": 0x430E,
                "page": 6,
                "xs": [95, 89, 84, 78, 72],
                "fn": 0x2AA8,
                "orig_hex": (
                    '4ce16fe586e00e94541545e169e586e00e9454154ae064e586e00e9454154fe16ee486e00e9454154ee068e4'
                    '86e00e945415'
                ),
            },
        ],
        "cfn_disp_entry": 0x6352,
        "cfn_page_reg": 25,
        "cfn_p2_target": 0x677A,
        "cfn_hl": 0x6A50,
        "cfn_sb_lds": 0x69D0,
        "cfn_sb_reg": 20,
        "cfn_sb_orig": '40913133',
        "cfn_up_wrap": 0xC2AC,
        "cfn_dn_wrap": 0xCFCE,
        "cfn_val_up": 0xC2C2,
        "cfn_val_up_orig": '80913133',
        "cfn_val_up_exit": 0xCF86,
        "cfn_val_dn": 0xCFE4,
        "cfn_val_dn_orig": '80913133',
        "cfn_val_dn_exit": 0xDC94,
        "id_gate_start": 0xC314,
        "id_gate_ret": 0xCF86,
        "opt_btn": {
            "addr": 0xB898,
            "kind": 'cn',
            "orig_hex": '8091383b8f5f853018f48093383b02c01092383b',
        },
        "ee_rd_fn": 0x1990,
        "ee_wr_fn": 0x1A0E,
        "ee_reset_end": 0x718E,
        "ee_reset_orig": 'df91cf91',
        "ee_load_end": 0x768A,
        "ee_load_orig": 'df91cf91',
        "ee_save_end": 0x79D2,
        "ee_save_orig": 'df91cf91',
        "gr_btns": [
            {'addr': 0x0B4E8, 'end': 0x0B4FE, 'ret': True, 'orig_hex': '8091473b8f5f853018f48093473b08951092473b0895'},
            {'addr': 0x0B5E8, 'end': 0x0B5FE, 'ret': True, 'orig_hex': '8091473b8f5f853018f48093473b08951092473b0895'},
            {'addr': 0x0B6E4, 'end': 0x0B6FA, 'ret': True, 'orig_hex': '8091473b8f5f853018f48093473b08951092473b0895'},
        ],
        "draw_gr_fn": 0x433C,
        "draw_gr_sw": 0x43F6,
        "draw_gr_sw_end": 0x442E,
        "draw_gr_sw_orig": (
            '411103c00e94601917c0413019f40e94601912c0423019f40e9460190dc0433019f40e94601908c0443019f4'
            '0e94601903c045e00e946019'
        ),
        "slave_gr_lds": [
            {"addr": 0x4B4C, "orig_hex": '4091473b'},
            {"addr": 0x51BA, "orig_hex": '4091473b'},
            {"addr": 0x60BE, "orig_hex": '4091473b'},
        ],
        "rf_entry": 0xFFFA,
        "rf_match": 0x10002,
        "rf_reg": 18,
        "rf_match_orig": '2091473b30e0265f3f4f',
        "rf_ok": 0x10014,
        "rf_rej": 0x104C6,
        "spd_fn": 0x44BA,
        "spd_body_start": 0x44CC,
        "spd_done": 0x471C,
        "spd_body_orig": (
            'e42ff0e0e633f10508f09cc0e75afe4f0c940bb0f12cd12c6894ee24e2f806e0f0c00f2ef3e0ff2ef02dd12c'
            '6894ee24e2f806e0e6c00f2ef7e0ff2ef02dd12c6894ee24e2f806e0dcc0f12cd12c6894ee24e1f803e0d5c0'
            '0f2ef3e0ff2ef02dd12c6894ee24e1f803e0cbc00f2ef7e0ff2ef02dd12c6894ee24e1f803e0c1c0f12cd12c'
            '0f2ef6e0ef2ef02d01e0b9c00f2ef3e0ff2ef02dd12c0f2ef6e0ef2ef02d01e0aec00f2ef7e0ff2ef02dd12c'
            '0f2ef6e0ef2ef02d01e0a3c0f12cd12ce12c08e09ec00f2ef3e0ff2ef02dd12ce12c08e096c00f2ef7e0ff2e'
            'f02dd12ce12c08e08ec0f12cd12ce12c04e089c00f2ef3e0ff2ef02dd12ce12c04e081c00f2ef7e0ff2ef02d'
            'd12ce12c04e079c0f12cd12ce12c02e074c00f2ef3e0ff2ef02dd12ce12c02e06cc00f2ef7e0ff2ef02dd12c'
            'e12c02e064c0f12cd12ce12c01e05fc04f3f09f06dc06c2f6a5048e1812f0e94c8166c2f61514fe0812f0e94'
            'c8166c2f68514fe0812f0e94c81670c06c2f6a50402f812f0e94c816ee2031f06c2f61514e2d812f0e94c816'
            'dd2031f06c2f68514d2d812f0e94c816ff2009f457c06c2f605241e48d2f0e9454156c2f665240e08d2f0e94'
            '20166c2f6c524fe38d2f0e9454156c2f6e524f2d8d2f0e9420163ec00f2ef3e0ff2ef02d6894dd24d3f86894'
            'ee24e1f801e00bc00f2ef7e0ff2ef02d6894dd24d3f86894ee24e1f801e0d12fd15041e06c2f8d2f0e942016'
            '6c2f65504ee38d2f0e945415002309f4adcfa6cfd12fd15041e06c2f8d2f0e9420166c2f65504ee38d2f0e94'
            '5415f12c6894dd24d3f86894ee24e1f801e090cf'
        ),
        "rf_disp_round": None,
        "cfn_hl_orig": '8c2f90e0',
        "cfn_p1_chk": 0x658C,
        "cfn_p1_orig": '913009f0f4c0',
        "fec_up_cave": {
            "start": 0xC998,
            "end": 0xCB12,
            "exit": 0xCEAA,
            "orig_hex": (
                '283109f444c008f52b3009f45ec078f4233009f46cc020f4222309f46dc0a8c0253009f45ec0283009f0a2c0'
                '54c0203109f43fc020f42d3009f09ac040c0233191f1253109f094c028c0233f09f472c078f42b3e09f480c0'
                '20f4283e09f088c081c02d3e09f472c0203f09f081c068c0283f09f453c020f4253f09f079c054c02b3f09f4'
                '45c02d3f09f072c03bc0fc01ef50f54c25e120833cc2fc01ef50f54c23e1208336c2fc01ef50f54c20e12083'
                '30c2fc01ef50f54c2de020832ac2fc01ef50f54c2be0208324c2fc01ef50f54c28e020831ec2fc01ef50f54c'
                '25e0208318c2fc01ef50f54c23e0208312c2fc01ef50f54c10820dc2fc01ef50f54c2def208307c2fc01ef50'
                'f54c2bef208301c2fc01ef50f54c28ef2083fbc1fc01ef50f54c25ef2083f5c1fc01ef50f54c23ef2083efc1'
                'fc01ef50f54c20ef2083e9c1fc01ef50f54c2dee2083e3c1fc01ef50f54c2bee2083ddc1fc01ef50f54c28ee'
                '2083d7c1fc01ef50f54c28ee2083d1c1fc01ef50f54c1082ccc1'
            ),
        },
        "fec_dn_cave": {
            "start": 0xD6E4,
            "end": 0xD856,
            "exit": 0xDBCC,
            "orig_hex": (
                '283109f4abc010f52b3009f489c078f4233009f473c020f4222309f469c0a4c0253009f471c0283009f09ec0'
                '73c0203109f482c020f42d3009f096c077c0233109f480c0253109f08fc082c0233f99f168f42b3ef1f020f4'
                '283e09f085c013c02d3ee9f0203f09f07fc01fc0283f79f120f4253f09f078c024c02b3f71f12d3f09f072c0'
                '30c0fc01ef50f54c2bee20832bc2fc01ef50f54c2dee208325c2fc01ef50f54c20ef20831fc2fc01ef50f54c'
                '23ef208319c2fc01ef50f54c25ef208313c2fc01ef50f54c28ef20830dc2fc01ef50f54c2bef208307c2fc01'
                'ef50f54c2def208301c2fc01ef50f54c1082fcc1fc01ef50f54c23e02083f6c1fc01ef50f54c25e02083f0c1'
                'fc01ef50f54c28e02083eac1fc01ef50f54c2be02083e4c1fc01ef50f54c2de02083dec1fc01ef50f54c20e1'
                '2083d8c1fc01ef50f54c23e12083d2c1fc01ef50f54c25e12083ccc1fc01ef50f54c28e12083c6c1fc01ef50'
                'f54c28e12083c0c1fc01ef50f54c1082bbc1'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x3BAE,
        "bss_total_ext": 54,
        "ch_ram": 0x332B,
        "set_ch_addr": 0xFE74,
        "set_ch_body_start": 0xFE7C,
        "set_ch_body_end": 0xFE9E,
        "set_ch_body_orig": 'fe01ea59fe4c60818de0c1ddfe01ea5bfe4c60818ee0bbddca5dde4c68818fe0b6dd',
        "f2_tbl": 0x3166,
        "f1_tbl": 0x3146,
        "f0_tbl": 0x3126,
        "tx_fifo_addr": 0xFB78,
        "tx_fifo_orig": '462fbc018fe7a6ce',
        "write_burst_fn": 0xF8CC,
        "rx_fifo_addr": 0xFB80,
        "rx_fifo_orig": '462fbc018fefcdce',
        "read_burst_fn": 0xF922,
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
