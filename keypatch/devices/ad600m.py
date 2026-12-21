# -*- coding: utf-8 -*-
"""Godox AD600M/AD600BM V1.9（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能增强补丁模块。

100% 保留原版 C.Fn `LIGHT`，C.Fn 菜单由 11 项扩展至 12 项，新增独立 `KEY` 项（SRAM `0x338C`，`OFF`/`ON`/`AR` 抗重放三态，
EEPROM Page 1[0] 持久化），集成三层纵深抗重放（AVR SPECK-64/128 12B 滚动码验签 + 32-bit MAC + 4096 滑动窗 + KeeLoq
双帧重同步 + CC2500 白化/8B前导/密钥频偏/PKTLEN=12 锁 + [AR]/[ATK] 徽标）、16 组扩展（A..F/0..9，EEPROM Page 1[1]）、
版本显示 `Ver 9.1.2`、`SLAVE`->`RX`、全发火路径 1/1024 + 途径 A 1.1/1。
输入与输出均为原版 Godox G1 `.fri` 容器格式（`container_builtin=True`，原位同长度，自动重算
Intel HEX 行校验和与头部 MD5）。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import ad600_receive as _rx  # noqa: E402
from families import g1_fri as _fam  # noqa: E402

SPEC = {
    "id": 'ad600m',
    "name": 'Godox AD600M/AD600BM',
    "kind": 'flash',
    "model": 'AD600M/AD600BM',
    "firmware_version": 'V9.1.2',
    "filename": 'AD600M_V1.9.fri',
    "fri_size": 0x1F26C,
    "fri_sha256": '1676a2008487bd7260e7eb728087982a698911c6f2a806c7249d984fd0c2daba',
    "fri_model": 'AD600M',
    "arch_flag": 1,
    "payload_size": 0xB124,
    "mode": 'cfn',
    "sync_fn": 0x91E4,
    "sync_end": 0x9216,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ece4d7c62f672f84e05bde6c2f85e058de84e190e05bdd83e314de88ee93e0'
        '56ddcf910895'
    ),
    "div_fn": 0xA1BC,
    "write_reg_fn": 0x8EB2,
    "delay_fn": 0x8CBE,
    "write_cmd_fn": 0x8E34,
    "settings_base": 0x3304,
    "id_idx": 9,
    "id_addr": 0x330D,
    "flag_idx": 11,
    "flag_addr": 0x338C,
    "flag_max": 2,
    "key_on_val": 1,
    "mask_val": 0,
    "switch_label": 'C.Fn KEY=ON/AR',
    "gates": [],
    "masks": [],
    "power_spec": {
        "is_8ev": True,
        "is_ad600": True,
        "is_ad360": False,
        "df": 0xA2C0,
        "oem_max_pwr": 64,
        "oem_max_idx": 24,
        "od11_flag": 0x338A,
        "last_pwr_ram": 0x338B,
        "p2i_addr": 0x486C,
        "p2i_end": 0x494C,
        "p2i_orig_hex": (
            'e82ff0e0e134f10508f067c0e85ffe4f0c94425110922b33089581e080932b33089582e080932b33089583e0'
            '80932b33089584e080932b33089585e080932b33089586e080932b33089587e080932b33089588e080932b33'
            '089589e080932b3308958ae080932b3308958be080932b3308958ce080932b3308958de080932b3308958ee0'
            '80932b3308958fe080932b33089580e180932b33089581e180932b33089582e180932b33089583e180932b33'
            '089584e180932b33089585e180932b33089586e180932b33089587e180932b33089588e180932b3308951092'
            '2b330895'
        ),
        "idx_ram": 0x332B,
        "pwr_arr": 0x331B,
        "disp_arr": 0x3339,
        "vcap_addr": 0x3313,
        "tbl2_ram": None,
        "full_us": 0x15E0,
        "low_us": [94, 86, 81, 77, 72, 68],
        "low_us2": None,
        "pulse_out_lo": 0x2ED5,
        "normal_m_entry": 0x53EA,
        "bss_cpi": {"addr": 0x0F16, "orig_hex": 'aa38'},
        "normal_m_p2i_sites": [
            {"addr": 0x4DCE, "orig_hex": '4edd'},
            {"addr": 0x4EE6, "orig_hex": 'c2dc'},
            {"addr": 0x4FFE, "orig_hex": '36dc'},
            {"addr": 0x5116, "orig_hex": 'aadb'},
            {"addr": 0x522E, "orig_hex": '1edb'},
            {"addr": 0x53FE, "orig_hex": '36da'},
            {"addr": 0x5416, "orig_hex": '2ada'},
            {"addr": 0x541E, "orig_hex": '26da'},
        ],
        "vcap_load": {"addr": 0x5432, "orig_hex": 'e0911333f0911433'},
        "clamp": {"addr": 0x5468, "orig_hex": '2e3a85e138074105510508f4e901'},
        "extra_vcap_clamps": [
            {"vcap": 0x4DE2, "clamp": 0x4E18, "entry": 0x4DC6},
            {"vcap": 0x4EFA, "clamp": 0x4F30, "entry": 0x4EDE},
            {"vcap": 0x5012, "clamp": 0x5048, "entry": 0x4FF6},
            {"vcap": 0x512A, "clamp": 0x5160, "entry": 0x510E},
            {"vcap": 0x5242, "clamp": 0x5278, "entry": 0x5226},
        ],
        "t01_hook": {
            "p2i_call_addr": 0x26CC,
            "p2i_call_orig": '0e943624',
            "tbl_read_addr": 0x26DE,
            "tbl_read_orig": '20813181',
        },
        "dial_up": {
            "start": 0x716A,
            "end": 0x730E,
            "exit": 0x7568,
            "gr_ram": 0x332E,
            "orig_hex": (
                '80912e3390e0fc01e55efc4ce081f0e0e134f10508f0bcc0e75bfe4f0c944251fc01e55efc4c2de32083e9c1'
                'fc01e55efc4c2ae32083e3c1fc01e55efc4c28e32083fc01e75cfc4c2083d9c1fc01e55efc4c25e32083d3c1'
                'fc01e55efc4c22e32083cdc1fc01e55efc4c20e32083fc01e75cfc4c2083c3c1fc01e55efc4c2de22083bdc1'
                'fc01e55efc4c2ae22083b7c1fc01e55efc4c28e22083fc01e75cfc4c2083adc1fc01e55efc4c25e22083a7c1'
                'fc01e55efc4c22e22083a1c1fc01e55efc4c20e22083fc01e75cfc4c208397c1fc01e55efc4c2de1208391c1'
                'fc01e55efc4c2ae120838bc1fc01e55efc4c28e12083fc01e75cfc4c208381c1fc01e55efc4c25e120837bc1'
                'fc01e55efc4c22e1208375c1fc01e55efc4c20e12083fc01e75cfc4c20836bc1fc01e55efc4c2de0208365c1'
                'fc01e55efc4c2ae020835fc1fc01e55efc4c28e02083fc01e75cfc4c208355c1fc01e55efc4c25e020834fc1'
                'fc01e55efc4c22e0208349c1fc01e55efc4c1082fc01e75cfc4c108240c1fc01e55efc4c1082fc01e75cfc4c'
                '108237c1fc01e55efc4c28e32083fc01e75cfc4c20832dc1'
            ),
        },
        "dial_dn": {
            "start": 0x7756,
            "end": 0x78FE,
            "exit": 0x7B48,
            "gr_ram": 0x332E,
            "orig_hex": (
                '80912e3390e0fc01e55efc4ce081f0e0e134f10508f0bec0e657fe4f0c944251fc01e55efc4c20e42083fc01'
                'e75cfc4c2083dfc1fc01e55efc4c20e42083fc01e75cfc4c2083d5c1fc01e55efc4c2de32083cfc1fc01e55e'
                'fc4c2ae32083c9c1fc01e55efc4c28e32083fc01e75cfc4c2083bfc1fc01e55efc4c25e32083b9c1fc01e55e'
                'fc4c22e32083b3c1fc01e55efc4c20e32083fc01e75cfc4c2083a9c1fc01e55efc4c2de22083a3c1fc01e55e'
                'fc4c2ae220839dc1fc01e55efc4c28e22083fc01e75cfc4c208393c1fc01e55efc4c25e220838dc1fc01e55e'
                'fc4c22e2208387c1fc01e55efc4c20e22083fc01e75cfc4c20837dc1fc01e55efc4c2de1208377c1fc01e55e'
                'fc4c2ae1208371c1fc01e55efc4c28e12083fc01e75cfc4c208367c1fc01e55efc4c25e1208361c1fc01e55e'
                'fc4c22e120835bc1fc01e55efc4c20e12083fc01e75cfc4c208351c1fc01e55efc4c2de020834bc1fc01e55e'
                'fc4c2ae0208345c1fc01e55efc4c28e02083fc01e75cfc4c20833bc1fc01e55efc4c25e0208335c1fc01e55e'
                'fc4c22e020832fc1fc01e55efc4c20e42083fc01e75cfc4c208325c1'
            ),
        },
        "enc_eep": None,
        "dec_eep": {
            "start": 0x9030,
            "end": 0x90FC,
            "orig_hex": (
                '8f3f91f1803590f58d3490f5893490f5863490f5833490f58f3390f58c3390f5893390f5853390f5823390f5'
                '8f3290f58b3290f5883290f5853290f5813290f58e3190f58b3190f5873190f5843190f5813190f58d3090f5'
                '8a3090f5873090f5833090f182e008958fef089580e408958de308958ae3089588e3089585e3089582e30895'
                '80e308958de208958ae2089588e2089585e2089582e2089580e208958de108958ae1089588e1089585e10895'
                '82e1089580e108958de008958ae0089588e0089585e0089580e00895'
            ),
        },
        "m_disp_fn": 0x284C,
        "disp_page": 5,
        "big_digit_fn": 0x222C,
        "slash_fn": 0x222C,
        "after_dig": 0x291E,
        "multi_ram": 0x2EDD,
        "fb_addr": 0x2EEB,
        "disp_def": {"addr": 0x28E8, "orig_hex": 'fe01e75c'},
        "case_0": {"addr": 0x2A40, "orig_hex": '00e0ff24'},
        "ui_hook": {"addr": 0x3B9C, "orig_hex": '80e0bfcf', "resume_pc": 0x3B1E, "sub_ram": None},
    },
    "flash_ext": {
        "kind": 'ad600',
        "cfn_count_orig": 11,
        "cfn_sel_ram": 0x2EB2,
        "key_ram": 0x338C,
        "ext_gr_ram": 0x338D,
        "wireless_ram": 0x3324,
        "ee_rd_fn": 0x0F90,
        "ee_wr_fn": 0x100E,
        "ee_load_end": 0x44D4,
        "ee_save_end": 0x46DA,
        "ee_reset_end": 0x418C,
        "draw_char_fn": 0x1E44,
        "draw_char2_fn": 0x1C64,
        "small_digit_fn": 0x1ED0,
        "sel_box_fn": 0x2D26,
        "draw_mid_fn": 0x1F5C,
        "draw_gr_let_fn": 0x21AC,
        "draw_gr_fn": 0x25DA,
        "ver_addr": 0x2DD8,
        "ver_orig": '4fe168e287e032d848e262e287e02ed845e36de187e02ad841e064e187e06cd84fe36ee087e022d849e06ce087e064d8',
        "slave_txt_addr": 0x2ED2,
        "slave_txt_orig": (
            '4ce165e783e00e94220f45e16fe683e00e94220f4ae06ae683e00e94220f4fe164e683e00e94220f4ee06ee5'
            '83e00e94220f'
        ),
        "cfn_disp_entry": 0x2DCC,
        "cfn_disp_mode": 'p3_row2',
        "cfn_disp_hook": 0x3646,
        "cfn_disp_hook_orig": '8091b22e8a30',
        "cfn_disp_p3_reset": 0x3650,
        "cfn_disp_done": 0x37A8,
        "cfn_sb_hook": 0x3738,
        "cfn_sb_orig": '2091b22e30e0',
        "cfn_up_wrap": 0x7088,
        "cfn_dn_wrap": 0x766C,
        "cfn_val_up": 0x709E,
        "cfn_val_up_orig": '2091b22e822f',
        "cfn_val_up_exit": 0x763A,
        "cfn_val_dn": 0x7682,
        "cfn_val_dn_orig": '2091b22e2730',
        "cfn_val_dn_exit": 0x7C00,
        "id_gate_start": 0x710C,
        "id_gate_ret": 0x763A,
        "gr_btn_addr": 0x6A70,
        "gr_btn_orig": '80912433882391f090912e339f5f90932e33823031f4943048f081e080932e330895963018f081e080932e330895',
        "draw_gr_sw": 0x25E8,
        "draw_gr_sw_orig": (
            '413019f440e0dedd16c0423019f441e0d9dd11c0433019f442e0d4dd0cc0443019f443e0cfdd07c0453019f4'
            '44e0cadd02c045e0c7dd'
        ),
        "draw_gr_after": 0x261E,
        "main_gr_lds": 0x3A7E,
        "main_gr_lds_orig": '40912e33',
        "rf_entry": 0x9300,
        "rf_match": 0x9308,
        "rf_match_orig": '20912e3330e0275f3f4f',
        "rf_ok": 0x931A,
        "rf_rej": 0x9558,
        "sw_cave": {
            "start": 0x0210,
            "end": 0x03C2,
            "orig_hex": (
                '9f24a3249b24a324a3249724a324a3249324a3248f24a324a3248b24a324a3248724a3248324a324a3247f24'
                'a324a3247b24a3247724a324a3247324a324a3246f24a3246b24a324a3246724a324a3246324a3245f24a324'
                'a3245b24a324a3245724a3245324a324a3244f24a324a3244b24a3244724a324a3244324a324a32440247439'
                '7d396b397d397d3965397d397d395f397d3955397d397d394f397d397d3949397d393f397d397d3939397d39'
                '7d3933397d3929397d397d3923397d397d391d397d3913397d397d390d397d397d3907397d39fd387d397d39'
                'f7387d397d39f1387d39e7387d397d39e1387d397d39db387d39d1387d397d39cb387d397d39c5386f3c753c'
                '693c753c753c5f3c753c753c593c753c533c753c753c493c753c753c433c753c3d3c753c753c333c753c753c'
                '2d3c753c273c753c753c1d3c753c753c173c753c113c753c753c073c753c753c013c753cfb3b753c753cf13b'
                '753c753ceb3b753ce53b753c753cdb3b753c753cd53b753ccf3b753c753cc53b753c753cbb3bd245d645da45'
                'de45e245e645ea45ee45f245f645fa45fe45024606460a460e46124616461a461e4622462646'
            ),
        },
        "multi_up_cave": {
            "start": 0x7322,
            "end": 0x73A4,
            "exit": 0x7568,
            "orig_hex": (
                '283209f138f4283151f1203211f1203191f52bc0283359f0203419f0203359f50cc0fc01ec54f14d28e32083'
                '0cc1fc01ec54f14d20e3208306c1fc01ec54f14d28e2208300c1fc01ec54f14d20e22083fac0fc01ec54f14d'
                '28e12083f4c0fc01ec54f14d20e12083eec0fc01ec54f14d20e12083e8c0fc01ec54f14d28e32083e2c0'
            ),
        },
        "multi_dn_cave": {
            "start": 0x7912,
            "end": 0x7994,
            "exit": 0x7B48,
            "orig_hex": (
                '283209f138f4283151f1203211f1203191f52bc0283359f0203419f0203359f50cc0fc01ec54f14d20e42083'
                '04c1fc01ec54f14d20e42083fec0fc01ec54f14d28e32083f8c0fc01ec54f14d20e32083f2c0fc01ec54f14d'
                '28e22083ecc0fc01ec54f14d20e22083e6c0fc01ec54f14d28e12083e0c0fc01ec54f14d20e42083dac0'
            ),
        },
        "fec_ram_up_cave": {
            "start": 0x7410,
            "end": 0x7534,
            "exit": 0x7568,
            "ram": 0x2ED7,
            "orig_hex": (
                '883109f441c000f58b3009f451c078f4833009f459c020f4882309f458c07fc0853009f44dc0883009f079c0'
                '45c08031b9f120f48d3009f072c036c0833161f1853109f06cc024c0833f09f454c078f48b3e09f45cc020f4'
                '883e09f060c05bc08d3e09f450c0803f09f059c048c0883fd1f120f4853f09f052c039c08b3f79f18d3f09f0'
                '4cc027c085e18093d72e64c083e18093d72e60c080e18093d72e5cc08de08093d72e58c08be08093d72e54c0'
                '88e08093d72e50c085e08093d72e4cc083e08093d72e48c01092d72e45c08def8093d72e41c08bef8093d72e'
                '3dc088ef8093d72e39c085ef8093d72e35c083ef8093d72e31c080ef8093d72e2dc08dee8093d72e29c08bee'
                '8093d72e25c088ee8093d72e21c088ee8093d72e1dc01092d72e1ac0'
            ),
        },
        "fec_ram_dn_cave": {
            "start": 0x79F8,
            "end": 0x7B1A,
            "exit": 0x7B48,
            "ram": 0x2ED7,
            "orig_hex": (
                '883109f487c010f58b3009f46fc078f4833009f45fc020f4882309f457c07ec0853009f45bc0883009f078c0'
                '5bc0803109f464c020f48d3009f070c05bc0833109f460c0853109f069c060c0833f59f168f48b3ee1f020f4'
                '883e09f05fc013c08d3ec9f0803f09f059c019c0883f19f120f4853f09f052c01ac08b3f01f18d3f09f04cc0'
                '20c08bee8093d72e61c08dee8093d72e5dc080ef8093d72e59c083ef8093d72e55c085ef8093d72e51c088ef'
                '8093d72e4dc08bef8093d72e49c08def8093d72e45c01092d72e42c083e08093d72e3ec085e08093d72e3ac0'
                '88e08093d72e36c08be08093d72e32c08de08093d72e2ec080e18093d72e2ac083e18093d72e26c085e18093'
                'd72e22c088e18093d72e1ec088e18093d72e1ac01092d72e17c0'
            ),
        },
        "cc_init_cave": {
            "start": 0x8EDE,
            "end": 0x8FF8,
            "vals_hex": '292e0601c368040000000007005ccec41d3b7322f8000730081d1cc700b2876bf8b610ea0a00114100597f3f88310b',
            "orig_hex": (
                '69e280e0e7df6ee281e0e4df66e082e0e1df61e083e0dedf63ec84e0dbdf68e685e0d8df64e086e0d5df60e0'
                '87e0d2df60e088e0cfdf60e089e0ccdf60e08ae0c9df67e08be0c6df60e08ce0c3df6ce58de0c0df6eec8ee0'
                'bddf64ec8fe0badf6de180e1b7df6be381e1b4df63e782e1b1df62e283e1aedf68ef84e1abdf60e085e1a8df'
                '67e086e1a5df60e387e1a2df68e088e19fdf6de189e19cdf6ce18ae199df67ec8be196df60e08ce193df62eb'
                '8de190df67e88fe18ddf6be68ee18adf68ef80e287df66eb81e284df60e182e281df6aee83e27edf6ae084e2'
                '7bdf60e085e278df61e186e275df61e487e272df60e088e26fdf69e589e26cdf6fe78ae269df6fe38be266df'
                '68e88ce263df61e38de260df6be08ee25ddf'
            ),
        },
        "idx2pwr_cave": {
            "start": 0x8B9C,
            "end": 0x8C52,
            "exit": 0x8C70,
            "ram": 0x331B,
            "orig_hex": (
                'e553fe4f0c94425188e380931b3362c085e380931b335ec082e380931b335ac080e380931b3356c08de28093'
                '1b3352c08ae280931b334ec088e280931b334ac085e280931b3346c082e280931b3342c080e280931b333ec0'
                '8de180931b333ac08ae180931b3336c088e180931b3332c085e180931b332ec082e180931b332ac080e18093'
                '1b3326c08de080931b3322c08ae080931b331ec088e080931b331ac085e080931b3316c082e080931b3312c0'
                '10921b330fc0'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x338E,
        "bss_total_ext": 53,
        "ch_ram": 0x2EA9,
        "set_ch_addr": 0x91A4,
        "set_ch_body_start": 0x91AC,
        "set_ch_body_end": 0x91CE,
        "set_ch_body_orig": 'fe01ee5cf14d60818de07ddefe01ee5ef14d60818ee077dece50d24d68818fe072de',
        "f2_tbl": 0x2E32,
        "f1_tbl": 0x2E12,
        "f0_tbl": 0x2DF2,
        "rx_fifo_addr": 0x9028,
        "rx_fifo_orig": '462fbc018fefcdce',
        "read_burst_fn": 0x8DCA,
        "wreg_hdr_orig": 'cf93df93',
    },
}

DEVICE = _fam.make_device_info(SPEC)
DEVICE["out_size"] = SPEC["fri_size"] + _rx.container.extra_length(_rx.SIZES[SPEC["id"]])
DEVICE["notes"] += " 手动接收版不提供 TTL 菜单。有效手动功率在灯端限幅，保留关闭帧。G1 升级及回退须实测。"
DEVICE["usage"]["tip"] += " 手动接收版不提供 TTL 菜单。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    """解包 G1 `.fri` -> 构建基础版本并追加接收控制 -> 无损重打包 `.fri`。"""
    return _rx.apply(SPEC, DEVICE, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    """校验 `.fri` 容器完整性、静态字节/差异范围与 ATxmega AVR 真机码全链路执行。"""
    return _rx.verify(SPEC, DEVICE, patched, key, options)
