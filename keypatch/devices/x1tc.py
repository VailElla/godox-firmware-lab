# -*- coding: utf-8 -*-
"""Godox X1T-C V27（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能增强补丁模块。

保留已有 BEEP，C.Fn 共 16 项，末三项为精准线性发射、低档和 OD。
新增独立 `C.Fn-11`（KEY：`--`/`On`/`Ar` 抗重放三态，EEPROM Page 1[0]，即时刷新 SYNC 与 CC2500 物理层）
与 `C.Fn-12`（GR 16 组偏移 `-A..-F, -0..-9`，EEPROM Page 1[1]）；
集成三层纵深抗重放 TX 引擎（AVR SPECK-64/128 12B 滚动码加密打包 + 32-bit MAC + 4 机位 tx_id + CC2500 白化/8B前导/密钥频偏/PKTLEN=12 锁/SFTX +600µs PA保护）、
版本显示 `9.1` 与 1/1024..1/1..1.1/1(0xFE) 全功率解锁。
输入与输出均为原版 Godox G1 `.fri` 容器格式（`container_builtin=True`，载荷增加 896 字节，自动重算 Intel HEX 行校验和与头部 MD5）。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import g1_fri as _fam  # noqa: E402
from families import x1t_avr  # noqa: E402

SPEC = {
    "id": 'x1tc',
    "name": 'Godox X1T-C',
    "kind": 'trigger',
    "model": 'X1T-C',
    "firmware_version": 'V9.1.2',
    "filename": 'X1T-C_V27.fri',
    "fri_size": 0x2C3CF,
    "fri_sha256": 'a7cc725f0348a013b4255d6e89c6732076720f747b468e93a01958361547c21b',
    "fri_model": 'X1T-C',
    "arch_flag": 1,
    "payload_size": 0xFB98,
    "mode": 'cfn',
    "sync_fn": 0xB6B2,
    "sync_end": 0xB6F0,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e94387cc62f672f84e00e9480516c2f85e00e94805184e190e00e948650'
        '83e30e94415188ee93e00e948650cf910895'
    ),
    "div_fn": 0xF870,
    "write_reg_fn": 0xA300,
    "delay_fn": 0xA10C,
    "write_cmd_fn": 0xA282,
    "settings_base": 0x239E,
    "id_idx": 10,
    "id_addr": 0x23A8,
    "flag_idx": 11,
    "flag_addr": 0x242F,
    "flag_max": 2,
    "key_on_val": 1,
    "mask_val": 0,
    "switch_label": 'C.Fn-11 KEY=On/Ar',
    "gates": [],
    "masks": [],
    "x1t_ext": {
        "kind": 'x1tc',
        "df": 0xF8CE,
        "lcd_buf": 0x240C,
        "cfn_count_orig": 11,
        "cfn_sel_ram": 0x232D,
        "key_ram": 0x242F,
        "gr_ram": 0x2430,
        "bss_cpi_addr": 0x0EFE,
        "bss_cpi_orig": 'af32',
        "bss_end_lo": 47,
        "v2_flag_ram": 0x23D8,
        "scroll_ram": 0x231C,
        "ee_rd_fn": 0x0F78,
        "ee_wr_fn": 0x0FF6,
        "draw7_v1_fn": 0x1E8E,
        "draw7_v2_fn": 0x1E08,
        "set_seg_fn": 0x1AC2,
        "ver_v1_addr": 0x4D66,
        "ver_v1_orig": '67e184e10e94470f66e180e00e94610d64e182e00e94470f62e187e00e94470f',
        "ver_v2_addr": 0x4D88,
        "ver_v2_orig": '64e184e10e94040f67e182e00e94610d6be180e00e94610d6be181e00e94610d6be182e00e94610d6ce187e00e94040f',
        "cfn_up_wrap": 0x7522,
        "cfn_dn_wrap": 0x83AC,
        "cfn_val_up": 0x7538,
        "cfn_val_up_orig": '80912d2390e0',
        "cfn_val_up_exit": 0x835A,
        "cfn_val_dn": 0x83C2,
        "cfn_val_dn_orig": '80912d2390e0',
        "cfn_val_dn_exit": 0x905A,
        "val_uses_r18": False,
        "cfn_disp_v1": 0x49D0,
        "cfn_disp_v1_orig": 'f0e0e256fc4d',
        "cfn_disp_v1_bool": 0x49D8,
        "cfn_disp_v1_draw": 0x4A0A,
        "cfn_disp_v2": 0x4BEE,
        "cfn_disp_v2_orig": 'f0e0e256fc4d',
        "cfn_disp_v2_bool": 0x4BF6,
        "cfn_disp_v2_done": 0x4C1C,
        "ee_load_end": 0x5CC0,
        "ee_save_end": 0x5FF4,
        "ee_reset_end": 0x5700,
        "send_a9_fn": 0xA858,
        "send_a9_gr": 0xA85E,
        "send_a9_gr_orig": '803509f0865f',
        "send_a9_buf": 0x2428,
        "send_a9_tx": 0xA6CA,
        "cave1_addr": 0x2E20,
        "cave1_exit": 0x3124,
        "cave1_orig": (
            '9091d82391114cc08130a9f480911c23811104c08ae00e949c0e74c1813021f48ae00e949c0e6ec1823009f0'
            '6bc18ae00e949c0e67c18230c1f480911c23811105c061e08be00e94220e5cc1813029f461e08be00e94220e'
            '55c1823009f052c161e08be00e94220e4dc1833009f04ac180911c23811105c060e08ce00e94220e41c18130'
            '29f460e08ce00e94220e3ac1823009f037c160e08ce00e94220e32c18130c1f480911c23811105c060e08ae0'
            '0e94ba0d27c1813029f460e08ae00e94ba0d20c1823009f01dc160e08ae00e94ba0d18c18230c1f480911c23'
            '811105c060e08be00e94ee0d0dc1813029f460e08be00e94ee0d06c1823009f003c160e08be00e94ee0dfec0'
            '833009f0fbc080911c23811105c063e08ce00e94ee0df2c0813029f463e08ce00e94ee0debc0823009f0e8c0'
            '63e08ce00e94ee0de3c0'
        ),
        "cave2_addr": 0x2D62,
        "cave2_exit": 0x2DF6,
        "cave2_orig": (
            '8130b9f480911c23811105c060e08ce00e94ba0d3fc0813029f460e08ae00e94ba0d38c08230b1f560e08be0'
            '0e94ba0d31c08230b9f480911c23811105c060e08ae00e94ee0d26c0813029f460e08be00e94ee0d1fc08230'
            'e9f460e08ce00e94ee0d18c08330b1f480911c23811105c063e08be00e94ee0d0dc0813029f463e08ce00e94'
            'ee0d06c0823021f463e08ae00e94ee0d'
        ),
        "v1_r1_fn": 0x1D38,
        "v1_r23_fn": 0x1C44,
        "v2_r1_fn": 0x1B74,
        "v2_r23_fn": 0x1BDC,
        "id_gate_start": 0xA0FE,
        "id_gate_ret": 0xA10A,
        "pwr_ext": {
            "is_8ev": True,
            "cur_pwr": 0x23BE,
            "cur_disp": 0x23DB,
            "enc_pwr": {
                "start": 0xA494,
                "end": 0xA50C,
                "orig_hex": (
                    'e82ff0e0ee52fb4f0c945f7c8fef08958de4089589e4089586e4089583e408958fe308958ce3089589e30895'
                    '85e3089582e308958fe208958be2089588e2089585e2089581e208958ee108958be1089587e1089584e10895'
                    '81e108958de008958ae0089587e0089583e0089580e0089586e4089580e50895'
                ),
            },
            "enc_sw_cave": {
                "start": 0x09A4,
                "end": 0x0BA4,
                "orig_hex": (
                    '805282527e52825282527c52825282527a528252785282528252765282528252745282527252825282527052'
                    '825282526e5282526c52825282526a5282528252685282526652825282526452825282526252825260528252'
                    '82525e52825282525c5282525a52825282525852825282525652825254528252825252528252825284528252'
                    '8252825282528252825282528252825282528252825282528252825282528252825282528252825282528252'
                    '8252825282528252825282528252825282528252825282528252825282528252825282528252825282528252'
                    '8252825282528252825282528252825282528252825282528252825282528252825282528252825282528252'
                    '8252825282528252825282528252825282528252825282528252825282528252825282528252825282528252'
                    '8252825282528252825282528252825282528252825282528252825282528252825282528252825282528252'
                    '8252825282528252825282528252825282528252825282528252825282528252825282528252825282528252'
                    '8252825282528252825282528252825282528252825282528252825282528252825282528252825282528252'
                    '8252825282528252825282528252825282528252825282528252825282528252825282528252825282528252'
                    '82528252825282528252825282528252825282528252825282525052'
                ),
            },
            "all_up": {"start": 0x6F08, "end": 0x6F0C, "orig_hex": '0f931f93'},
            "all_dn": {"start": 0x70DA, "end": 0x70DE, "orig_hex": '90e0db01'},
            "dial_ups": [
                {"addr": 0x78FE, "len": 16, "exit": 0x7AAE, "orig_hex": 'e134f10508f0cfc0e35afc4f0c945f7c'},
                {"addr": 0x7BAE, "len": 16, "exit": 0x7D5E, "orig_hex": 'e134f10508f0cfc0e256fc4f0c945f7c'},
            ],
            "dial_dns": [
                {"addr": 0x870E, "len": 16, "exit": 0x8902, "orig_hex": 'e134f10508f0f1c0e152fc4f0c945f7c'},
                {"addr": 0x8A02, "len": 16, "exit": 0x8BF6, "orig_hex": 'e134f10508f0f1c0e05efb4f0c945f7c'},
            ],
            "disp_hooks": [
                {
                    "addr": 0x3CE4,
                    "len": 8,
                    "def": 0x3E0E,
                    "merge": 0x3E22,
                    "rd1": 17,
                    "rd2": 16,
                    "rfr": 15,
                    "orig_hex": 'e134f10508f091c0',
                },
                {
                    "addr": 0x3FBE,
                    "len": 8,
                    "def": 0x4152,
                    "merge": 0x4172,
                    "rd1": 16,
                    "rd2": 15,
                    "rfr": 14,
                    "orig_hex": 'e134f10508f0c6c0',
                },
            ],
            "ee_pwrs": [
                {
                    "addr": 0x588E,
                    "len": 14,
                    "ok": 0x589C,
                    "bad": 0x58A0,
                    "orig_hex": 'e134f10530f4e55afd4f0c945f7c',
                },
                {
                    "addr": 0x5A02,
                    "len": 14,
                    "ok": 0x5A10,
                    "bad": 0x5A16,
                    "orig_hex": 'e134f10538f4e456fd4f0c945f7c',
                },
            ],
            "ee_disps": [
                {
                    "addr": 0x58F4,
                    "len": 40,
                    "ok": 0x5922,
                    "bad": 0x591C,
                    "orig_hex": '8831a9f038f4883091f0803181f0882371f00ac0883259f018f4803229f407c0803329f0883319f0',
                },
                {
                    "addr": 0x5A48,
                    "len": 40,
                    "ok": 0x5A74,
                    "bad": 0x5A70,
                    "orig_hex": '8831a1f038f4883089f0803179f0882369f00ac0883251f018f4803229f406c0803321f0883311f0',
                },
            ],
        },
        "seg_r_flash_addr": 0xF9E0,
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x2431,
        "bss_total_ext": 51,
        "ch_ram": 0x234F,
        "set_ch_addr": 0xA7AE,
        "set_ch_body_start": 0xA7BA,
        "set_ch_body_end": 0xA7DC,
        "set_ch_body_orig": 'fe01e956fd4d60818de09dddfe01e958fd4d60818ee097ddc95add4d68818fe092dd',
        "f2_tbl": 0x2297,
        "f1_tbl": 0x2277,
        "f0_tbl": 0x2257,
        "tx_fifo_addr": 0xA48C,
        "tx_fifo_orig": '462fbc018fe797ce',
        "write_burst_fn": 0xA1C2,
        "wreg_hdr_orig": 'cf93df93',
        "wcmd_hdr_orig": 'f5cf0895',
        "caves": [
            {
                "start": 0x06BA,
                "end": 0x08C2,
                "orig_hex": (
                    '4d3d523d483d523d523d443d523d523d403d523d3a3d523d523d363d523d523d273d523d213d523d523d1d3d'
                    '523d523d0d3d523d073d523d523d033d523d523df33c523ded3c523d523de93c523d523dd93c523dd33c523d'
                    '523dcf3c523d523dbf3c523db93c523d523db53c523d523da53c523d9f3c523d523d983c523d523d873ca53e'
                    'aa3ea03eaa3eaa3e9c3eaa3eaa3e983eaa3e923eaa3eaa3e8e3eaa3eaa3e7f3eaa3e793eaa3eaa3e753eaa3e'
                    'aa3e653eaa3e5f3eaa3eaa3e5b3eaa3eaa3e4b3eaa3e453eaa3eaa3e413eaa3eaa3e313eaa3e2b3eaa3eaa3e'
                    '273eaa3eaa3e173eaa3e113eaa3eaa3e0d3eaa3eaa3efd3daa3ef73daa3eaa3ef03daa3eaa3edf3d75447c44'
                    '6e447c447c4468447c447c4461447c445a447c447c4454447c447c4444447c443d447c447c4437447c447c44'
                    '26447c441f447c447c4419447c447c4408447c4401447c447c44fb437c447c44ea437c44e3437c447c44dd43'
                    '7c447c44cc437c44c5437c447c44bf437c447c44a4437c449d437c447c4496437c447c448f43ef45f645e845'
                    'f645f645e245f645f645db45f645d445f645f645ce45f645f645be45f645b745f645f645b145f645f645a045'
                    'f6459945f645f6459345f645f6458245f6457b45f645f6457545f645f6456445f6455d45f645f6455745f645'
                    'f6454645f6453f45f645f6453945f645f6451e45f6451745f645f6451045f645f6450945'
                ),
            },
            {
                "start": 0x790E,
                "end": 0x7AA4,
                "orig_hex": (
                    '8de38093be2388e38093db238091e323823009f0c5c02111c3c088e38093be23bfc08ae38093be2388e38093'
                    'db23b8c088e38093be238093db23b2c085e38093be238091e323823009f0aac02111a8c080e38093be238093'
                    'db23a2c082e38093be239ec080e38093be238093db2398c08de28093be238091e323823009f090c021118ec0'
                    '88e28093be238093db2388c08ae28093be2384c088e28093be238093db237ec085e28093be238091e3238230'
                    '09f076c0211174c080e28093be238093db236ec082e28093be236ac080e28093be238093db2364c08de18093'
                    'be238091e323823009f05cc021115ac088e18093be238093db2354c08ae18093be2350c088e18093be238093'
                    'db234ac085e18093be238091e323823009f042c0211140c080e18093be238093db233ac082e18093be2336c0'
                    '80e18093be238093db2330c08de08093be238091e323823049f5211127c080e18093be238093db2321c08ae0'
                    '8093be231dc088e08093be238093db2317c085e08093be2313c082e08093be230fc01092be231092db230ac0'
                    '1092be231092db2305c0'
                ),
            },
            {
                "start": 0x7BBE,
                "end": 0x7D54,
                "orig_hex": (
                    '8de38093be2388e38093db238091e323823009f0c5c02111c3c088e38093be23bfc08ae38093be2388e38093'
                    'db23b8c088e38093be238093db23b2c085e38093be238091e323823009f0aac02111a8c080e38093be238093'
                    'db23a2c082e38093be239ec080e38093be238093db2398c08de28093be238091e323823009f090c021118ec0'
                    '88e28093be238093db2388c08ae28093be2384c088e28093be238093db237ec085e28093be238091e3238230'
                    '09f076c0211174c080e28093be238093db236ec082e28093be236ac080e28093be238093db2364c08de18093'
                    'be238091e323823009f05cc021115ac088e18093be238093db2354c08ae18093be2350c088e18093be238093'
                    'db234ac085e18093be238091e323823009f042c0211140c080e18093be238093db233ac082e18093be2336c0'
                    '80e18093be238093db2330c08de08093be238091e323823049f5211127c080e18093be238093db2321c08ae0'
                    '8093be231dc088e08093be238093db2317c085e08093be2313c082e08093be230fc01092be231092db230ac0'
                    '1092be231092db2305c0'
                ),
            },
            {
                "start": 0x871E,
                "end": 0x88F8,
                "orig_hex": (
                    '80e48093be2388e38093db23ebc080e48093be2388e38093db23e4c08de38093be2388e38093db23ddc08091'
                    'a323813089f48ae38093be238091e323823009f0d1c02111cfc080e48093be2388e38093db23c8c088e38093'
                    'be238093db23c2c088e38093be238093db23bcc085e38093be2388e38093db23b5c082e38093be2388e38093'
                    'db238091e323823009f0aac02111a8c088e38093be23a4c080e38093be238093db239ec08de28093be2380e3'
                    '8093db2397c08ae28093be2380e38093db238091e323823009f08cc021118ac080e38093be2386c088e28093'
                    'be238093db2380c085e28093be2388e28093db2379c082e28093be2388e28093db238091e323823009f06ec0'
                    '21116cc088e28093be2368c080e28093be238093db2362c08de18093be2380e28093db235bc08ae18093be23'
                    '80e28093db238091e323823009f050c021114ec080e28093be234ac088e18093be238093db2344c085e18093'
                    'be2388e18093db233dc082e18093be2388e18093db238091e323823099f5211131c088e18093be232dc080e1'
                    '8093be238093db2327c08de08093be2380e18093db2320c08ae08093be2380e18093db2319c088e08093be23'
                    '8093db2313c085e08093be2388e08093db230cc082e08093be2388e08093db2305c0'
                ),
            },
        ],
    },
}

DEVICE = _fam.make_device_info(SPEC)
DEVICE["out_size"] = SPEC["fri_size"] + x1t_avr.image.extra_length(x1t_avr.SIZE)
DEVICE["notes"] += " GR 之后三项为精准线性发射、低档扩展和 OD，默认均关。保留原组偏移。G1 载荷增加 896 字节，升级器与回刷待实测。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    """处理固定版本 G1 镜像，在同一应用地址窗口内添加 C.Fn 设置。"""
    return x1t_avr.apply(SPEC, DEVICE, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    """校验 `.fri` 容器完整性、静态字节/差异范围与 ATxmega AVR 真机码全链路执行。"""
    return x1t_avr.verify(SPEC, DEVICE, patched, key, options)
