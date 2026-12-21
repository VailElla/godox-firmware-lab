# -*- coding: utf-8 -*-
"""Godox AD600/AD600B V2.6（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能增强补丁模块。

100% 保留原版 C.Fn `LIGHT`，C.Fn 菜单由 12 项扩展至 13 项，新增独立 `KEY` 项（SRAM `0x340B`，`OFF`/`ON`/`AR` 抗重放三态，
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
    "id": 'ad600',
    "name": 'Godox AD600/AD600B',
    "kind": 'flash',
    "model": 'AD600/AD600B',
    "firmware_version": 'V9.1.2',
    "filename": 'AD600_V2.6.fri',
    "fri_size": 0x2525A,
    "fri_sha256": '2fc705b51231f3d3305272c7c5c4defefe2eebcf111c4a1afb015dd776571f47',
    "fri_model": 'AD600',
    "arch_flag": 1,
    "payload_size": 0xD33E,
    "mode": 'cfn',
    "sync_fn": 0x9A18,
    "sync_end": 0x9A4C,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e949561c62f672f84e05ade6c2f85e057de84e190e05add83e313de88ee'
        '93e055ddcf910895'
    ),
    "div_fn": 0xC32A,
    "write_reg_fn": 0x96E6,
    "delay_fn": 0x94F2,
    "write_cmd_fn": 0x9668,
    "settings_base": 0x3374,
    "id_idx": 10,
    "id_addr": 0x337E,
    "flag_idx": 12,
    "flag_addr": 0x340B,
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
        "df": 0xC46A,
        "oem_max_pwr": 64,
        "oem_max_idx": 24,
        "od11_flag": 0x3409,
        "last_pwr_ram": 0x340A,
        "p2i_addr": 0x4C04,
        "p2i_end": 0x4CE4,
        "p2i_orig_hex": (
            'e82ff0e0e134f10508f067c0e85ffe4f0c94f96110929a33089581e080939a33089582e080939a33089583e0'
            '80939a33089584e080939a33089585e080939a33089586e080939a33089587e080939a33089588e080939a33'
            '089589e080939a3308958ae080939a3308958be080939a3308958ce080939a3308958de080939a3308958ee0'
            '80939a3308958fe080939a33089580e180939a33089581e180939a33089582e180939a33089583e180939a33'
            '089584e180939a33089585e180939a33089586e180939a33089587e180939a33089588e180939a3308951092'
            '9a330895'
        ),
        "idx_ram": 0x339A,
        "pwr_arr": 0x338A,
        "disp_arr": 0x33A8,
        "vcap_addr": 0x3382,
        "tbl2_ram": None,
        "full_us": 0x15E0,
        "low_us": [94, 86, 81, 77, 72, 68],
        "low_us2": None,
        "pulse_out_lo": 0x2F45,
        "normal_m_entry": 0x579A,
        "bss_cpi": {"addr": 0x109E, "orig_hex": 'a930'},
        "normal_m_p2i_sites": [
            {"addr": 0x517C, "orig_hex": '43dd'},
            {"addr": 0x5294, "orig_hex": 'b7dc'},
            {"addr": 0x53AC, "orig_hex": '2bdc'},
            {"addr": 0x54C4, "orig_hex": '9fdb'},
            {"addr": 0x55DC, "orig_hex": '13db'},
            {"addr": 0x57AE, "orig_hex": '2ada'},
            {"addr": 0x57C2, "orig_hex": '20da'},
            {"addr": 0x57CA, "orig_hex": '1cda'},
        ],
        "vcap_load": {"addr": 0x57DE, "orig_hex": 'e0918233f0918333'},
        "clamp": {"addr": 0x5814, "orig_hex": '2e3a85e138074105510508f4e901'},
        "extra_vcap_clamps": [
            {"vcap": 0x5190, "clamp": 0x51C6, "entry": 0x5174},
            {"vcap": 0x52A8, "clamp": 0x52DE, "entry": 0x528C},
            {"vcap": 0x53C0, "clamp": 0x53F6, "entry": 0x53A4},
            {"vcap": 0x54D8, "clamp": 0x550E, "entry": 0x54BC},
            {"vcap": 0x55F0, "clamp": 0x5626, "entry": 0x55D4},
        ],
        "t01_hook": {
            "p2i_call_addr": 0x28E0,
            "p2i_call_orig": '0e940226',
            "tbl_read_addr": 0x28F2,
            "tbl_read_orig": '20813181',
        },
        "dial_up": {
            "start": 0x7966,
            "end": 0x7B0A,
            "exit": 0x7D64,
            "gr_ram": 0x339D,
            "orig_hex": (
                '80919d3390e0fc01e657fc4ce081f0e0e134f10508f0bcc0e75bfe4f0c94f961fc01e657fc4c2de32083e9c1'
                'fc01e657fc4c2ae32083e3c1fc01e657fc4c28e32083fc01e855fc4c2083d9c1fc01e657fc4c25e32083d3c1'
                'fc01e657fc4c22e32083cdc1fc01e657fc4c20e32083fc01e855fc4c2083c3c1fc01e657fc4c2de22083bdc1'
                'fc01e657fc4c2ae22083b7c1fc01e657fc4c28e22083fc01e855fc4c2083adc1fc01e657fc4c25e22083a7c1'
                'fc01e657fc4c22e22083a1c1fc01e657fc4c20e22083fc01e855fc4c208397c1fc01e657fc4c2de1208391c1'
                'fc01e657fc4c2ae120838bc1fc01e657fc4c28e12083fc01e855fc4c208381c1fc01e657fc4c25e120837bc1'
                'fc01e657fc4c22e1208375c1fc01e657fc4c20e12083fc01e855fc4c20836bc1fc01e657fc4c2de0208365c1'
                'fc01e657fc4c2ae020835fc1fc01e657fc4c28e02083fc01e855fc4c208355c1fc01e657fc4c25e020834fc1'
                'fc01e657fc4c22e0208349c1fc01e657fc4c1082fc01e855fc4c108240c1fc01e657fc4c1082fc01e855fc4c'
                '108237c1fc01e657fc4c28e32083fc01e855fc4c20832dc1'
            ),
        },
        "dial_dn": {
            "start": 0x7F52,
            "end": 0x80FA,
            "exit": 0x8344,
            "gr_ram": 0x339D,
            "orig_hex": (
                '80919d3390e0fc01e657fc4ce081f0e0e134f10508f0bec0e657fe4f0c94f961fc01e657fc4c20e42083fc01'
                'e855fc4c2083dfc1fc01e657fc4c20e42083fc01e855fc4c2083d5c1fc01e657fc4c2de32083cfc1fc01e657'
                'fc4c2ae32083c9c1fc01e657fc4c28e32083fc01e855fc4c2083bfc1fc01e657fc4c25e32083b9c1fc01e657'
                'fc4c22e32083b3c1fc01e657fc4c20e32083fc01e855fc4c2083a9c1fc01e657fc4c2de22083a3c1fc01e657'
                'fc4c2ae220839dc1fc01e657fc4c28e22083fc01e855fc4c208393c1fc01e657fc4c25e220838dc1fc01e657'
                'fc4c22e2208387c1fc01e657fc4c20e22083fc01e855fc4c20837dc1fc01e657fc4c2de1208377c1fc01e657'
                'fc4c2ae1208371c1fc01e657fc4c28e12083fc01e855fc4c208367c1fc01e657fc4c25e1208361c1fc01e657'
                'fc4c22e120835bc1fc01e657fc4c20e12083fc01e855fc4c208351c1fc01e657fc4c2de020834bc1fc01e657'
                'fc4c2ae0208345c1fc01e657fc4c28e02083fc01e855fc4c20833bc1fc01e657fc4c25e0208335c1fc01e657'
                'fc4c22e020832fc1fc01e657fc4c20e42083fc01e855fc4c208325c1'
            ),
        },
        "enc_eep": None,
        "dec_eep": {
            "start": 0x9864,
            "end": 0x9930,
            "orig_hex": (
                '8f3f91f1803590f58d3490f5893490f5863490f5833490f58f3390f58c3390f5893390f5853390f5823390f5'
                '8f3290f58b3290f5883290f5853290f5813290f58e3190f58b3190f5873190f5843190f5813190f58d3090f5'
                '8a3090f5873090f5833090f182e008958fef089580e408958de308958ae3089588e3089585e3089582e30895'
                '80e308958de208958ae2089588e2089585e2089582e2089580e208958de108958ae1089588e1089585e10895'
                '82e1089580e108958de008958ae0089588e0089585e0089580e00895'
            ),
        },
        "m_disp_fn": 0x2A60,
        "disp_page": 5,
        "big_digit_fn": 0x2440,
        "slash_fn": 0x2440,
        "after_dig": 0x2B32,
        "multi_ram": 0x2F4D,
        "fb_addr": 0x2F5B,
        "disp_def": {"addr": 0x2AFC, "orig_hex": 'fe01e855'},
        "case_0": {"addr": 0x2C54, "orig_hex": '00e0ff24'},
        "ui_hook": {"addr": 0x3F2A, "orig_hex": '80e0bfcf', "resume_pc": 0x3EAC, "sub_ram": None},
    },
    "flash_ext": {
        "kind": 'ad600',
        "cfn_count_orig": 12,
        "cfn_sel_ram": 0x2F22,
        "key_ram": 0x340B,
        "ext_gr_ram": 0x340C,
        "wireless_ram": 0x3393,
        "ee_rd_fn": 0x111A,
        "ee_wr_fn": 0x1198,
        "ee_load_end": 0x486C,
        "ee_save_end": 0x4A72,
        "ee_reset_end": 0x4526,
        "draw_char_fn": 0x202E,
        "draw_char2_fn": 0x1E4E,
        "small_digit_fn": 0x20BA,
        "sel_box_fn": 0x2F3C,
        "draw_mid_fn": 0x2146,
        "draw_gr_let_fn": 0x23C0,
        "draw_gr_fn": 0x27EE,
        "ver_addr": 0x2FEE,
        "ver_orig": '4fe168e287e01cd848e262e287e018d845e36de187e014d842e064e187e056d84fe36ee087e00cd846e06ce087e04ed8',
        "slave_txt_addr": 0x30EC,
        "slave_txt_orig": (
            '4ce165e783e00e94171045e16fe683e00e9417104ae06ae683e00e9417104fe164e683e00e9417104ee06ee5'
            '83e00e941710'
        ),
        "cfn_disp_entry": 0x2FE2,
        "cfn_disp_mode": 'page4',
        "cfn_disp_hook": 0x3798,
        "cfn_disp_hook_orig": '933009f07ec1',
        "cfn_disp_p3": 0x379E,
        "cfn_disp_done": 0x3A9A,
        "cfn_sb_hook": 0x3A2A,
        "cfn_sb_orig": '2091222f30e0',
        "cfn_up_wrap": 0x7884,
        "cfn_dn_wrap": 0x7E68,
        "cfn_val_up": 0x789A,
        "cfn_val_up_orig": '2091222f822f',
        "cfn_val_up_exit": 0x7E36,
        "cfn_val_dn": 0x7E7E,
        "cfn_val_dn_orig": '2091222f2730',
        "cfn_val_dn_exit": 0x83FC,
        "id_gate_start": 0x7908,
        "id_gate_ret": 0x7E36,
        "gr_btn_addr": 0x7254,
        "gr_btn_orig": '80919333882391f090919d339f5f90939d33823031f4943048f081e080939d330895963018f081e080939d330895',
        "draw_gr_sw": 0x27FC,
        "draw_gr_sw_orig": (
            '413019f440e0dedd16c0423019f441e0d9dd11c0433019f442e0d4dd0cc0443019f443e0cfdd07c0453019f4'
            '44e0cadd02c045e0c7dd'
        ),
        "draw_gr_after": 0x2832,
        "main_gr_lds": 0x3D70,
        "main_gr_lds_orig": '40919d33',
        "rf_entry": 0x9B36,
        "rf_match": 0x9B3E,
        "rf_match_orig": '20919d3330e0275f3f4f',
        "rf_ok": 0x9B50,
        "rf_rej": 0x9F8C,
        "sw_cave": {
            "start": 0x0210,
            "end": 0x03C2,
            "orig_hex": (
                '6b266f2667266f266f2663266f266f265f266f265b266f266f2657266f266f2653266f264f266f266f264b26'
                '6f266f2647266f2643266f266f263f266f266f263b266f2637266f266f2633266f266f262f266f262b266f26'
                '6f2627266f266f2623266f261f266f266f261b266f266f2617266f2613266f266f260f266f266f260c26723d'
                '7b3d693d7b3d7b3d633d7b3d7b3d5d3d7b3d533d7b3d7b3d4d3d7b3d7b3d473d7b3d3d3d7b3d7b3d373d7b3d'
                '7b3d313d7b3d273d7b3d7b3d213d7b3d7b3d1b3d7b3d113d7b3d7b3d0b3d7b3d7b3d053d7b3dfb3c7b3d7b3d'
                'f53c7b3d7b3def3c7b3de53c7b3d7b3ddf3c7b3d7b3dd93c7b3dcf3c7b3d7b3dc93c7b3d7b3dc33c6d407340'
                '6740734073405d407340734057407340514073407340474073407340414073403b4073407340314073407340'
                '2b4073402540734073401b4073407340154073400f4073407340054073407340ff3f7340f93f73407340ef3f'
                '73407340e93f7340e33f73407340d93f73407340d33f7340cd3f73407340c33f73407340b93fec49f049f449'
                'f849fc49004a044a084a0c4a104a144a184a1c4a204a244a284a2c4a304a344a384a3c4a404a'
            ),
        },
        "multi_up_cave": {
            "start": 0x7B1E,
            "end": 0x7BA0,
            "exit": 0x7D64,
            "orig_hex": (
                '283209f138f4283151f1203211f1203191f52bc0283359f0203419f0203359f50cc0fc01ec5df04d28e32083'
                '0cc1fc01ec5df04d20e3208306c1fc01ec5df04d28e2208300c1fc01ec5df04d20e22083fac0fc01ec5df04d'
                '28e12083f4c0fc01ec5df04d20e12083eec0fc01ec5df04d20e12083e8c0fc01ec5df04d28e32083e2c0'
            ),
        },
        "multi_dn_cave": {
            "start": 0x810E,
            "end": 0x8190,
            "exit": 0x8344,
            "orig_hex": (
                '283209f138f4283151f1203211f1203191f52bc0283359f0203419f0203359f50cc0fc01ec5df04d20e42083'
                '04c1fc01ec5df04d20e42083fec0fc01ec5df04d28e32083f8c0fc01ec5df04d20e32083f2c0fc01ec5df04d'
                '28e22083ecc0fc01ec5df04d20e22083e6c0fc01ec5df04d28e12083e0c0fc01ec5df04d20e42083dac0'
            ),
        },
        "fec_ram_up_cave": {
            "start": 0x7C0C,
            "end": 0x7D30,
            "exit": 0x7D64,
            "ram": 0x2F47,
            "orig_hex": (
                '883109f441c000f58b3009f451c078f4833009f459c020f4882309f458c07fc0853009f44dc0883009f079c0'
                '45c08031b9f120f48d3009f072c036c0833161f1853109f06cc024c0833f09f454c078f48b3e09f45cc020f4'
                '883e09f060c05bc08d3e09f450c0803f09f059c048c0883fd1f120f4853f09f052c039c08b3f79f18d3f09f0'
                '4cc027c085e18093472f64c083e18093472f60c080e18093472f5cc08de08093472f58c08be08093472f54c0'
                '88e08093472f50c085e08093472f4cc083e08093472f48c01092472f45c08def8093472f41c08bef8093472f'
                '3dc088ef8093472f39c085ef8093472f35c083ef8093472f31c080ef8093472f2dc08dee8093472f29c08bee'
                '8093472f25c088ee8093472f21c088ee8093472f1dc01092472f1ac0'
            ),
        },
        "fec_ram_dn_cave": {
            "start": 0x81F4,
            "end": 0x8316,
            "exit": 0x8344,
            "ram": 0x2F47,
            "orig_hex": (
                '883109f487c010f58b3009f46fc078f4833009f45fc020f4882309f457c07ec0853009f45bc0883009f078c0'
                '5bc0803109f464c020f48d3009f070c05bc0833109f460c0853109f069c060c0833f59f168f48b3ee1f020f4'
                '883e09f05fc013c08d3ec9f0803f09f059c019c0883f19f120f4853f09f052c01ac08b3f01f18d3f09f04cc0'
                '20c08bee8093472f61c08dee8093472f5dc080ef8093472f59c083ef8093472f55c085ef8093472f51c088ef'
                '8093472f4dc08bef8093472f49c08def8093472f45c01092472f42c083e08093472f3ec085e08093472f3ac0'
                '88e08093472f36c08be08093472f32c08de08093472f2ec080e18093472f2ac083e18093472f26c085e18093'
                '472f22c088e18093472f1ec088e18093472f1ac01092472f17c0'
            ),
        },
        "cc_init_cave": {
            "start": 0x9712,
            "end": 0x982C,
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
            "start": 0x93D0,
            "end": 0x9486,
            "exit": 0x94A4,
            "ram": 0x338A,
            "orig_hex": (
                'e553fe4f0c94f96188e380938a3362c085e380938a335ec082e380938a335ac080e380938a3356c08de28093'
                '8a3352c08ae280938a334ec088e280938a334ac085e280938a3346c082e280938a3342c080e280938a333ec0'
                '8de180938a333ac08ae180938a3336c088e180938a3332c085e180938a332ec082e180938a332ac080e18093'
                '8a3326c08de080938a3322c08ae080938a331ec088e080938a331ac085e080938a3316c082e080938a3312c0'
                '10928a330fc0'
            ),
        },
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x340D,
        "bss_total_ext": 53,
        "ch_ram": 0x2F19,
        "set_ch_addr": 0x99D8,
        "set_ch_body_start": 0x99E0,
        "set_ch_body_end": 0x9A02,
        "set_ch_body_orig": 'fe01e85af14d60818de07ddefe01e85cf14d60818ee077dec85ed14d68818fe072de',
        "f2_tbl": 0x2E58,
        "f1_tbl": 0x2E38,
        "f0_tbl": 0x2E18,
        "rx_fifo_addr": 0x985C,
        "rx_fifo_orig": '462fbc018fefcdce',
        "read_burst_fn": 0x95FE,
        "wreg_hdr_orig": 'cf93df93',
    },
}

DEVICE = _fam.make_device_info(SPEC)
DEVICE["out_size"] = SPEC["fri_size"] + _rx.container.extra_length(_rx.SIZES[SPEC["id"]])
DEVICE["notes"] += " C.Fn 第 4 页 TTL 可选 AUT（自动接收）或 STD（仅标准），首次和复位为 AUT。有效手动功率在灯端限幅，保留关闭帧。G1 升级及回退须实测。"
DEVICE["usage"]["tip"] += " C.Fn 第 4 页 TTL 可选 AUT（自动接收）或 STD（仅标准），首次和复位为 AUT。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    """解包 G1 `.fri` -> 构建基础版本并追加接收控制 -> 无损重打包 `.fri`。"""
    return _rx.apply(SPEC, DEVICE, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    """校验 `.fri` 容器完整性、静态字节/差异范围与 ATxmega AVR 真机码全链路执行。"""
    return _rx.verify(SPEC, DEVICE, patched, key, options)
