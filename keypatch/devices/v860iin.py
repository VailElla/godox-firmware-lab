# -*- coding: utf-8 -*-
"""Godox V860IIN V1.9（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能扩展补丁模块。

100% 保留原版 C.Fn `LIGHT` 不劫持；扩展 C.Fn 菜单新增独立 `KEY` 项（SRAM `0x395C`，`OFF`/`ON`/`AR` 抗重放三态，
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
    "id": 'v860iin',
    "name": 'Godox V860IIN',
    "kind": 'flash',
    "model": 'V860IIN',
    "firmware_version": 'V9.1.2',
    "filename": 'V860IIN V1.9.fri',
    "fri_size": 0x3784F,
    "fri_sha256": '3e96019c8292ad4be09d8532572899f617dc2eed2625f742b34b6d9d4077f643',
    "fri_model": 'V860IIN',
    "arch_flag": 0,
    "payload_size": 0x13BBC,
    "mode": 'cfn',
    "sync_fn": 0xE1C4,
    "sync_end": 0xE1F8,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e945b95c62f672f84e0c8dd6c2f85e0c5dd84e190e0c8dc83e381dd88ee'
        '93e0c3dccf910895'
    ),
    "div_fn": 0x12AB6,
    "write_reg_fn": 0xDD6E,
    "delay_fn": 0xDB7A,
    "write_cmd_fn": 0xDCF0,
    "settings_base": 0x389B,
    "id_idx": 7,
    "id_addr": 0x38A2,
    "flag_idx": 9,
    "flag_addr": 0x395C,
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
        "df": 0x12BF6,
        "oem_max_pwr": 42,
        "oem_max_idx": 21,
        "od11_flag": 0x395A,
        "last_pwr_ram": 0x395B,
        "p2i_addr": 0x6C22,
        "p2i_end": 0x6CEA,
        "p2i_orig_hex": (
            'e82ff0e0eb32f10508f05bc0e45bfc4f0c94bf951092dd38089581e08093dd38089582e08093dd38089583e0'
            '8093dd38089584e08093dd38089585e08093dd38089586e08093dd38089587e08093dd38089588e08093dd38'
            '089589e08093dd3808958ae08093dd3808958be08093dd3808958ce08093dd3808958de08093dd3808958ee0'
            '8093dd3808958fe08093dd38089580e18093dd38089581e18093dd38089582e18093dd38089583e18093dd38'
            '089584e18093dd38089585e18093dd3808951092dd380895'
        ),
        "idx_ram": 0x38DD,
        "pwr_arr": 0x38C7,
        "disp_arr": 0x38EB,
        "vcap_addr": 0x38BB,
        "tbl2_ram": 0x309A,
        "full_us": 0x159A,
        "low_us": [51, 48, 45, 42, 39, 37, 34, 32, 30],
        "low_us2": [57, 54, 51, 48, 46, 43, 41, 39, 37],
        "pulse_out_lo": 0x30D4,
        "normal_m_entry": 0x761E,
        "bss_cpi": {"addr": 0x16E8, "orig_hex": 'aa35'},
        "normal_m_p2i_sites": [
            {"addr": 0x70AC, "orig_hex": 'badd'},
            {"addr": 0x70C8, "orig_hex": 'acdd'},
            {"addr": 0x70D0, "orig_hex": 'a8dd'},
            {"addr": 0x7248, "orig_hex": 'ecdc'},
            {"addr": 0x737E, "orig_hex": '51dc'},
            {"addr": 0x74BC, "orig_hex": 'b2db'},
            {"addr": 0x762A, "orig_hex": 'fbda'},
        ],
        "vcap_load": {"addr": 0x765A, "orig_hex": 'e091bb38f091bc38'},
        "clamp": {"addr": 0x7690, "orig_hex": '2e3a85e138074105510508f4e901'},
        "t01_hook": None,
        "dial_up": {
            "start": 0xA94C,
            "end": 0xAB58,
            "exit": 0xB1A0,
            "gr_ram": 0x3057,
            "orig_hex": (
                '263109f49fc040f52a3009f4c7c090f4243009f4d9c038f4222309f4e4c0223009f0eac0d7c0263009f4c8c0'
                '283009f0e3c0bac0203109f49bc038f42c3009f4a7c02e3009f0d8c099c0223109f48ac0243109f0d1c07cc0'
                '223209f447c090f42c3109f459c038f4283109f465c02a3109f0c2c057c02e3109f448c0203209f0bbc03ac0'
                '2832e1f030f4243249f1263209f0b2c01bc02a3269f02f3f09f0acc0fc01e953f74c2ae22083fc01e551f74c'
                '2083d0c3fc01e953f74c28e22083cac3fc01e953f74c26e22083c4c3fc01e953f74c24e22083fc01e551f74c'
                '2083bac3fc01e953f74c22e22083b4c3fc01e953f74c20e22083aec3fc01e953f74c2ee12083fc01e551f74c'
                '2083a4c3fc01e953f74c2ce120839ec3fc01e953f74c2ae1208398c3fc01e953f74c28e12083fc01e551f74c'
                '20838ec3fc01e953f74c26e1208388c3fc01e953f74c24e1208382c3fc01e953f74c22e12083fc01e551f74c'
                '208378c3fc01e953f74c20e1208372c3fc01e953f74c2ee020836cc3fc01e953f74c2ce02083fc01e551f74c'
                '208362c3fc01e953f74c2ae020835cc3fc01e953f74c28e0208356c3fc01e953f74c26e02083fc01e551f74c'
                '20834cc3fc01e953f74c24e0208346c3fc01e953f74c22e0208340c3fc01e953f74c1082fc01e551f74c1082'
                '37c3fc01e953f74c1082fc01e551f74c10822ec3fc01e953f74c2ae22083fc01e551f74c208324c3'
            ),
        },
        "dial_dn": {
            "start": 0xB680,
            "end": 0xB87C,
            "exit": 0xBE9E,
            "gr_ram": 0x3057,
            "orig_hex": (
                '263109f499c040f52a3009f4c1c090f4243009f4d3c038f4222309f4dfc0223009f0e2c0d5c0263009f4c2c0'
                '283009f0dbc0b8c0203109f495c038f42c3009f4a1c02e3009f0d0c097c0223109f484c0243109f0c9c07ac0'
                '223209f441c090f42c3109f453c038f4283109f45fc02a3109f0bac055c02e3109f442c0203209f0b3c038c0'
                '2832b1f030f4243219f1263209f0aac019c02a3209f4c1c32f3f09f0a3c0fc01e953f74c2083fc01e551f74c'
                '2083b5c3fc01e953f74c2ae22083fc01e551f74c2083abc3fc01e953f74c28e22083a5c3fc01e953f74c26e2'
                '20839fc3fc01e953f74c24e22083fc01e551f74c208395c3fc01e953f74c22e220838fc3fc01e953f74c20e2'
                '208389c3fc01e953f74c2ee12083fc01e551f74c20837fc3fc01e953f74c2ce1208379c3fc01e953f74c2ae1'
                '208373c3fc01e953f74c28e12083fc01e551f74c208369c3fc01e953f74c26e1208363c3fc01e953f74c24e1'
                '20835dc3fc01e953f74c22e12083fc01e551f74c208353c3fc01e953f74c20e120834dc3fc01e953f74c2ee0'
                '208347c3fc01e953f74c2ce02083fc01e551f74c20833dc3fc01e953f74c2ae0208337c3fc01e953f74c28e0'
                '208331c3fc01e953f74c26e02083fc01e551f74c208327c3fc01e953f74c24e0208321c3fc01e953f74c22e0'
                '20831bc3fc01e953f74c2ae22083fc01e551f74c208311c3'
            ),
        },
        "enc_eep": {
            "start": 0xDEEC,
            "end": 0xDFCE,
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
            "start": 0xDFCE,
            "end": 0xE082,
            "orig_hex": (
                '8f3f61f1863460f5833460f58f3360f58c3360f5893360f5853360f5823360f58f3260f58b3260f5883260f5'
                '853260f5813260f58e3160f58b3160f5873160f5843160f5813160f58d3060f58a3060f5873060f5833060f1'
                '82e008958fef08958ae2089588e2089586e2089584e2089582e2089580e208958ee108958ce108958ae10895'
                '88e1089586e1089584e1089582e1089580e108958ee008958ce008958ae0089588e0089586e0089584e00895'
                '80e00895'
            ),
        },
        "m_disp_fn": 0x40B8,
        "disp_page": 7,
        "big_digit_fn": 0x3016,
        "slash_fn": 0x3016,
        "after_dig": 0x4172,
        "multi_ram": 0x30E7,
        "fb_addr": 0x30F7,
        "disp_def": {"addr": 0x4148, "orig_hex": 'fe01e551'},
        "case_0": {"addr": 0x4284, "orig_hex": '40e011e0'},
        "ui_hook": {"addr": 0x5BA0, "orig_hex": '0e94b063', "resume_pc": 0xC760, "sub_ram": 0x38EA, "cfn_open_ram": 0x30CA},
        "bss_hi": {"addr": 0x16DE, "reg": 18, "orig_val": 57, "orig_hex": '29e3'},
        "extra_vcap_clamps": [
            {"entry": 0x70A0, "vcap": 0x7100, "clamp": 0x7136},
            {"entry": 0x723C, "vcap": 0x727E, "clamp": 0x72B4},
            {"entry": 0x7372, "vcap": 0x73AE, "clamp": 0x73E4},
            {"entry": 0x74B0, "vcap": 0x74EC, "clamp": 0x7522},
        ],
    },
    "flash_ext": {
        "kind": 'famb',
        "cfn_count_orig": 9,
        "cfn_sel_ram": 0x309C,
        "key_ram": 0x395C,
        "ext_gr_ram": 0x395D,
        "opt_ram": 0x395E,
        "wireless_ram": 0x38D2,
        "gr_ram": 0x38E0,
        "gr_1based": True,
        "sw_cave": {
            "start": 0x0698,
            "end": 0x06EE,
            "orig_hex": (
                '6e3672366a36723666367236623672365e3672365a36723656367236523672364e3672364a36723646367236'
                '423672363e3672363a36723636367236323672362e3672362a36723626367236223672361e3672361b36'
            ),
        },
        "extra_caves": [
            {
                "start": 0xA716,
                "end": 0xA920,
                "orig_hex": (
                    '09f49fc040f52a3009f4c7c090f4243009f4d9c038f4222309f4e4c0223009f0eac0d7c0263009f4c8c02830'
                    '09f0e3c0bac0203109f49bc038f42c3009f4a7c02e3009f0d8c099c0223109f48ac0243109f0d1c07cc02232'
                    '09f447c090f42c3109f459c038f4283109f465c02a3109f0c2c057c02e3109f448c0203209f0bbc03ac02832'
                    'e1f030f4243249f1263209f0b2c01bc02a3269f02f3f09f0acc0fc01e953f74c2ae22083fc01e551f74c2083'
                    'ecc4fc01e953f74c28e22083e6c4fc01e953f74c26e22083e0c4fc01e953f74c24e22083fc01e551f74c2083'
                    'd6c4fc01e953f74c22e22083d0c4fc01e953f74c20e22083cac4fc01e953f74c2ee12083fc01e551f74c2083'
                    'c0c4fc01e953f74c2ce12083bac4fc01e953f74c2ae12083b4c4fc01e953f74c28e12083fc01e551f74c2083'
                    'aac4fc01e953f74c26e12083a4c4fc01e953f74c24e120839ec4fc01e953f74c22e12083fc01e551f74c2083'
                    '94c4fc01e953f74c20e120838ec4fc01e953f74c2ee0208388c4fc01e953f74c2ce02083fc01e551f74c2083'
                    '7ec4fc01e953f74c2ae0208378c4fc01e953f74c28e0208372c4fc01e953f74c26e02083fc01e551f74c2083'
                    '68c4fc01e953f74c24e0208362c4fc01e953f74c22e020835cc4fc01e953f74c1082fc01e551f74c108253c4'
                    'fc01e953f74c1082fc01e551f74c10824ac4fc01e953f74c2ae22083fc01e551f74c208340c4'
                ),
            },
            {
                "start": 0xB440,
                "end": 0xB654,
                "orig_hex": (
                    '09f4a6c040f53a3009f4cec090f4343009f4e0c038f4332309f4ecc0323009f0efc0e2c0363009f4cfc03830'
                    '09f0e8c0c5c0303109f4a2c038f43c3009f4aec03e3009f0ddc0a4c0323109f491c0343109f0d6c087c03232'
                    '09f44ec090f43c3109f460c038f4383109f46cc03a3109f0c7c062c03e3109f44fc0303209f0c0c045c03832'
                    '19f130f4343281f1363209f0b7c026c03a3269f03f3f09f0b1c0fc01e953f74c2fef2083fc01e551f74c2083'
                    'd6c4233009f0d3c4fc01e953f74c2fef2083fc01e551f74c2083c9c4fc01e953f74c2ae22083fc01e551f74c'
                    '2083bfc4fc01e953f74c28e22083b9c4fc01e953f74c26e22083b3c4fc01e953f74c24e22083fc01e551f74c'
                    '2083a9c4fc01e953f74c22e22083a3c4fc01e953f74c20e220839dc4fc01e953f74c2ee12083fc01e551f74c'
                    '208393c4fc01e953f74c2ce120838dc4fc01e953f74c2ae1208387c4fc01e953f74c28e12083fc01e551f74c'
                    '20837dc4fc01e953f74c26e1208377c4fc01e953f74c24e1208371c4fc01e953f74c22e12083fc01e551f74c'
                    '208367c4fc01e953f74c20e1208361c4fc01e953f74c2ee020835bc4fc01e953f74c2ce02083fc01e551f74c'
                    '208351c4fc01e953f74c2ae020834bc4fc01e953f74c28e0208345c4fc01e953f74c26e02083fc01e551f74c'
                    '20833bc4fc01e953f74c24e0208335c4fc01e953f74c22e020832fc4fc01e953f74c2ae22083fc01e551f74c'
                    '208325c4'
                ),
            },
        ],
        "master_dial_up": {"addr": 0xA714, "orig_hex": '2631'},
        "master_dial_dn": {"addr": 0xB43E, "orig_hex": '3631'},
        "draw_char_fn": 0x2C0C,
        "draw_sym_fn": 0x2716,
        "draw_sm_fn": 0x28AE,
        "draw_mid_fn": 0x29FE,
        "draw_big_gr_fn": 0x2F90,
        "ver_addr": 0x47C4,
        "ver_orig": (
            '4fe168e28be00e94061648e261e28be00e94061645e36ae18be00e94061641e061e18be00e94061640e46ae0'
            '8be00e94061649e067e08be00e940616'
        ),
        "master_tx_sites": [],
        "slave_rx_sites": [
            {
                "addr": 0x3AC2,
                "end": 0x3AF4,
                "page": 6,
                "xs": [95, 89, 84, 78, 72],
                "fn": 0x2716,
                "orig_hex": (
                    '4ce16fe586e00e948b1345e169e586e00e948b134ae064e586e00e948b134fe16ee486e00e948b134ee068e4'
                    '86e00e948b13'
                ),
            },
        ],
        "cfn_disp_entry": 0x47B0,
        "cfn_page_reg": 25,
        "cfn_hl": 0x4DAA,
        "cfn_sb_lds": 0x4D2A,
        "cfn_sb_reg": 20,
        "cfn_sb_orig": '40919c30',
        "cfn_up_wrap": 0xA5C0,
        "cfn_dn_wrap": 0xB2CC,
        "cfn_val_up": 0xA5D6,
        "cfn_val_up_orig": '80919c30',
        "cfn_val_up_exit": 0xB27C,
        "cfn_val_dn": 0xB2E2,
        "cfn_val_dn_orig": '80919c30',
        "cfn_val_dn_exit": 0xBF66,
        "id_gate_start": 0xA608,
        "id_gate_ret": 0xB27C,
        "opt_btn": {
            "addr": 0x9E98,
            "kind": 'cn',
            "orig_hex": '8091d2388f5f853018f48093d23802c01092d238',
        },
        "ee_rd_fn": 0x176C,
        "ee_wr_fn": 0x17EA,
        "ee_reset_end": 0x5F06,
        "ee_reset_orig": 'df91cf91',
        "ee_load_end": 0x63D2,
        "ee_load_orig": 'df91cf91',
        "ee_save_end": 0x67AA,
        "ee_save_orig": 'df91cf91',
        "gr_btns": [
            {'addr': 0x09CBC, 'end': 0x09CD4, 'ret': True, 'shared_opt': True, 'orig_hex': '8091e0388f5f843018f48093e038089581e08093e0380895'},
            {'addr': 0x09CFC, 'end': 0x09D14, 'ret': True, 'shared_opt': True, 'orig_hex': '8091e0388f5f843018f48093e038089581e08093e0380895'},
            {'addr': 0x09D58, 'end': 0x09D70, 'ret': True, 'orig_hex': '8091e0388f5f843018f48093e038089581e08093e0380895'},
        ],
        "draw_gr_fn": 0x3B20,
        "draw_gr_sw": 0x3B28,
        "draw_gr_sw_end": 0x3B68,
        "draw_gr_sw_orig": (
            '411103c048e030da1bc0413019f440e02bda16c0423019f441e026da11c0433019f442e021da0cc0443019f4'
            '43e01cda07c0453019f444e017da02c045e014da'
        ),
        "slave_gr_lds": [
            {"addr": 0x542E, "orig_hex": '4091e038'},
            {"addr": 0x54E4, "orig_hex": '4091e038'},
            {"addr": 0x563A, "orig_hex": '4091e038'},
        ],
        "rf_entry": 0xE30A,
        "rf_match": 0xE312,
        "rf_reg": 18,
        "rf_match_orig": '2091e03830e0275f3f4f',
        "rf_ok": 0xE324,
        "rf_rej": 0xE774,
        "spd_fn": 0x3C3E,
        "spd_body_start": 0x3C50,
        "spd_done": 0x3EA0,
        "spd_body_orig": (
            'e42ff0e0e932f10508f09cc0e75bfd4f0c94bf95f12cd12c6894ee24e2f806e0f0c00f2ef3e0ff2ef02dd12c'
            '6894ee24e2f806e0e6c00f2ef7e0ff2ef02dd12c6894ee24e2f806e0dcc0f12cd12c6894ee24e1f803e0d5c0'
            '0f2ef3e0ff2ef02dd12c6894ee24e1f803e0cbc00f2ef7e0ff2ef02dd12c6894ee24e1f803e0c1c0f12cd12c'
            '0f2ef6e0ef2ef02d01e0b9c00f2ef3e0ff2ef02dd12c0f2ef6e0ef2ef02d01e0aec00f2ef7e0ff2ef02dd12c'
            '0f2ef6e0ef2ef02d01e0a3c0f12cd12ce12c08e09ec00f2ef3e0ff2ef02dd12ce12c08e096c00f2ef7e0ff2e'
            'f02dd12ce12c08e08ec0f12cd12ce12c04e089c00f2ef3e0ff2ef02dd12ce12c04e081c00f2ef7e0ff2ef02d'
            'd12ce12c04e079c0f12cd12ce12c02e074c00f2ef3e0ff2ef02dd12ce12c02e06cc00f2ef7e0ff2ef02dd12c'
            'e12c02e064c0f12cd12ce12c01e05fc04f3f09f06dc06c2f6a5048e1812f0e94ff146c2f61514fe0812f0e94'
            'ff146c2f68514fe0812f0e94ff1470c06c2f6a50402f812f0e94ff14ee2031f06c2f61514e2d812f0e94ff14'
            'dd2031f06c2f68514d2d812f0e94ff14ff2009f457c06c2f605241e48d2f0e948b136c2f665240e08d2f0e94'
            '57146c2f6c524fe38d2f0e948b136c2f6e524f2d8d2f0e9457143ec00f2ef3e0ff2ef02d6894dd24d3f86894'
            'ee24e1f801e00bc00f2ef7e0ff2ef02d6894dd24d3f86894ee24e1f801e0d12fd15041e06c2f8d2f0e945714'
            '6c2f65504ee38d2f0e948b13002309f4adcfa6cfd12fd15041e06c2f8d2f0e9457146c2f65504ee38d2f0e94'
            '8b13f12c6894dd24d3f86894ee24e1f801e090cf'
        ),
        "rf_disp_round": {
            "addr": 0xE6EE,
            "end": 0xE708,
            "orig_hex": '982f987f877021f4c551d74c98832ec0c551d74c985f988329c0',
            "exit": 0xE75A,
            "use_y": True,
            "idx_reg": 28,
        },
        "cfn_hl_orig": '8c2f90e0',
        "fec_up_cave": {
            "start": 0xAC70,
            "end": 0xADEA,
            "exit": 0xB1A0,
            "orig_hex": (
                '223109f444c008f5283009f45ec078f4223009f46cc020f4222309f46dc0a8c0243009f45ec0263009f0a2c0'
                '54c02c3009f43fc020f42a3009f09ac040c02e3091f1203109f094c028c0263f09f472c078f4203f09f480c0'
                '20f42e3e09f088c081c0223f09f472c0243f09f081c068c02a3f09f453c020f4283f09f079c054c02c3f09f4'
                '45c02e3f09f072c03bc0fc01ef57ff4c20e120834bc2fc01ef57ff4c2ee0208345c2fc01ef57ff4c2ce02083'
                '3fc2fc01ef57ff4c2ae0208339c2fc01ef57ff4c28e0208333c2fc01ef57ff4c26e020832dc2fc01ef57ff4c'
                '24e0208327c2fc01ef57ff4c22e0208321c2fc01ef57ff4c10821cc2fc01ef57ff4c2eef208316c2fc01ef57'
                'ff4c2cef208310c2fc01ef57ff4c2aef20830ac2fc01ef57ff4c28ef208304c2fc01ef57ff4c26ef2083fec1'
                'fc01ef57ff4c24ef2083f8c1fc01ef57ff4c22ef2083f2c1fc01ef57ff4c20ef2083ecc1fc01ef57ff4c2eee'
                '2083e6c1fc01ef57ff4c2eee2083e0c1fc01ef57ff4c1082dbc1'
            ),
        },
        "fec_dn_cave": {
            "start": 0xB992,
            "end": 0xBB04,
            "exit": 0xBE9E,
            "orig_hex": (
                '223109f4abc010f5283009f489c078f4223009f473c020f4222309f469c0a4c0243009f471c0263009f09ec0'
                '73c02c3009f482c020f42a3009f096c077c02e3009f480c0203109f08fc082c0263f99f168f4203ff1f020f4'
                '2e3e09f085c013c0223fe9f0243f09f07fc01fc02a3f79f120f4283f09f078c024c02c3f71f12e3f09f072c0'
                '30c0fc01ef57ff4c20ef20833dc2fc01ef57ff4c22ef208337c2fc01ef57ff4c24ef208331c2fc01ef57ff4c'
                '26ef20832bc2fc01ef57ff4c28ef208325c2fc01ef57ff4c2aef20831fc2fc01ef57ff4c2cef208319c2fc01'
                'ef57ff4c2eef208313c2fc01ef57ff4c10820ec2fc01ef57ff4c22e0208308c2fc01ef57ff4c24e0208302c2'
                'fc01ef57ff4c26e02083fcc1fc01ef57ff4c28e02083f6c1fc01ef57ff4c2ae02083f0c1fc01ef57ff4c2ce0'
                '2083eac1fc01ef57ff4c2ee02083e4c1fc01ef57ff4c20e12083dec1fc01ef57ff4c22e12083d8c1fc01ef57'
                'ff4c22e12083d2c1fc01ef57ff4c1082cdc1'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x395F,
        "bss_total_ext": 54,
        "ch_ram": 0x308D,
        "set_ch_addr": 0xE184,
        "set_ch_body_start": 0xE18C,
        "set_ch_body_end": 0xE1AE,
        "set_ch_body_orig": 'fe01eb55f24d60818de0ebddfe01eb57f24d60818ee0e5ddcb59d24d68818fe0e0dd',
        "f2_tbl": 0x2DA5,
        "f1_tbl": 0x2D85,
        "f0_tbl": 0x2D65,
        "tx_fifo_addr": 0xDEDC,
        "tx_fifo_orig": '462fbc018fe7a6ce',
        "write_burst_fn": 0xDC30,
        "rx_fifo_addr": 0xDEE4,
        "rx_fifo_orig": '462fbc018fefcdce',
        "read_burst_fn": 0xDC86,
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
