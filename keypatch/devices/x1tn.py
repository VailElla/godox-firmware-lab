# -*- coding: utf-8 -*-
"""Godox X1T-N V25（Godox G1 `.fri` / ATxmega AVR）—— 私有密钥、抗重放与全功能增强补丁模块。

保留已有 BEEP，C.Fn 共 17 项，末三项为精准线性发射、低档和 OD。
新增独立 `C.Fn-12`（KEY：`--`/`On`/`Ar` 抗重放三态，EEPROM Page 1[0]，即时刷新 SYNC 与 CC2500 物理层）
与 `C.Fn-13`（GR 16 组偏移 `-A..-F, -0..-9`，EEPROM Page 1[1]）；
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
    "id": 'x1tn',
    "name": 'Godox X1T-N',
    "kind": 'trigger',
    "model": 'X1T-N',
    "firmware_version": 'V9.1.2',
    "filename": 'X1T-N_V25.fri',
    "fri_size": 0x28E57,
    "fri_sha256": 'e158589b9d21e832ba90ee9a6f83bcd17b5a8558f5cc04181295da9d4636aba8',
    "fri_model": 'X1T-N',
    "arch_flag": 1,
    "payload_size": 0xE894,
    "mode": 'cfn',
    "sync_fn": 0xBF8E,
    "sync_end": 0xBFC6,
    "orig_sync_hex": (
        'cf93682f70e06f5f7f4f88e693ec0e949771c62f672f84e0bcd86c2f85e0b9d884e190e00e94925783e374d8'
        '88ee93e00e949257cf910895'
    ),
    "div_fn": 0xE32E,
    "write_reg_fn": 0xB120,
    "delay_fn": 0xAF24,
    "write_cmd_fn": 0xB0A2,
    "settings_base": 0x269A,
    "id_idx": 11,
    "id_addr": 0x26A5,
    "flag_idx": 12,
    "flag_addr": 0x2740,
    "flag_max": 2,
    "key_on_val": 1,
    "mask_val": 0,
    "switch_label": 'C.Fn-12 KEY=On/Ar',
    "gates": [],
    "masks": [],
    "x1t_ext": {
        "kind": 'x1tn',
        "df": 0xE3A4,
        "lcd_buf": 0x271F,
        "cfn_count_orig": 12,
        "cfn_sel_ram": 0x2613,
        "key_ram": 0x2740,
        "gr_ram": 0x2741,
        "bss_cpi_addr": 0x0B02,
        "bss_cpi_orig": 'a034',
        "bss_end_lo": 64,
        "v2_flag_ram": 0x26DF,
        "scroll_ram": 0x2656,
        "ee_rd_fn": 0x0B7C,
        "ee_wr_fn": 0x0BFA,
        "draw7_v1_fn": 0x1B44,
        "draw7_v2_fn": 0x1C7E,
        "set_seg_fn": 0x18AC,
        "ver_v1_addr": 0x55A4,
        "ver_v1_orig": '67e184e10e94a20d66e180e00e94560c64e182e00e94a20d62e185e00e94a20d',
        "ver_v2_addr": 0x55C6,
        "ver_v2_orig": '64e184e10e943f0e67e182e00e94560c6be180e00e94560c6be181e00e94560c6be182e00e94560c6ce185e00e943f0e',
        "cfn_up_wrap": 0x808E,
        "cfn_dn_wrap": 0x8CB6,
        "cfn_val_up": 0x80A4,
        "cfn_val_up_orig": '20911326822f',
        "cfn_val_up_exit": 0x8C60,
        "cfn_val_dn": 0x8CCC,
        "cfn_val_dn_orig": '20911326822f',
        "cfn_val_dn_exit": 0x996A,
        "val_uses_r18": True,
        "cfn_disp_v1": 0x5200,
        "cfn_disp_v1_orig": 'f0e0e656f94d',
        "cfn_disp_v1_bool": 0x5208,
        "cfn_disp_v1_draw": 0x523A,
        "cfn_disp_v2": 0x53F6,
        "cfn_disp_v2_orig": 'f0e0e656f94d',
        "cfn_disp_v2_bool": 0x53FE,
        "cfn_disp_v2_done": 0x5424,
        "ee_load_end": 0x6962,
        "ee_save_end": 0x6BD2,
        "ee_reset_end": 0x653E,
        "send_a9_fn": 0xB5E4,
        "send_a9_gr": 0xB5EC,
        "send_a9_gr_orig": '803509f0865f',
        "send_a9_buf": 0x273B,
        "send_a9_tx": 0xB4F2,
        "cave1_addr": 0x2974,
        "cave1_exit": 0x313A,
        "cave1_oob": 0x3C58,
        "cave1_orig": (
            '9091df26911192c0813041f58091562690915726009719f48ee09bd8d4c38130910519f480e195d8cec38230'
            '910519f48ae08fd8c8c38330910519f48be089d8c2c38430910519f48ce083d8bcc3059711f00c942c1e8de0'
            '7cd8b5c3823071f58091562690915726009721f461e080e124d8a9c38130910521f461e08ae01dd8a2c38230'
            '910521f461e08be016d89bc38330910521f461e08ce00fd894c38430910521f461e08de008d88dc3059711f0'
            '0c942c1e61e08ee000d885c3833011f00c942c1e8091562690915726009729f460e08ae00e94170d76c38130'
            '910529f460e08be00e94170d6ec38230910529f460e08ce00e94170d66c38330910529f460e08de00e94170d'
            '5ec38430910529f460e08ee00e94170d56c3059711f00c942c1e60e080e10e94170d4dc3813099f580915626'
            '90915726009729f460e08ee00e94af0c40c38130910529f460e080e10e94af0c38c38230910529f460e08ae0'
            '0e94af0c30c38330910529f460e08be00e94af0c28c38430910529f460e08ce00e94af0c20c3059709f01dc3'
            '60e08de00e94af0c18c3823099f58091562690915726009729f460e080e10e94e30c0bc38130910529f460e0'
            '8ae00e94e30c03c38230910529f460e08be00e94e30cfbc28330910529f460e08ce00e94e30cf3c284309105'
            '29f460e08de00e94e30cebc2059709f0e8c260e08ee00e94e30ce3c2833009f0e0c280915626909157260097'
            '29f463e08ae00e94e30cd5c28130910529f463e08be00e94e30ccdc28230910529f463e08ce00e94e30cc5c2'
            '8330910529f463e08de00e94e30cbdc28430910529f463e08ee00e94e30cb5c2059709f0b2c263e080e10e94'
            'e30cadc2'
        ),
        "v1_r1_fn": 0x1AC6,
        "v1_r23_fn": 0x1A2E,
        "v2_r1_fn": 0x195E,
        "v2_r23_fn": 0x19C6,
        "id_gate_start": 0x8E28,
        "id_gate_ret": 0x996A,
        "pwr_ext": {
            "is_8ev": False,
            "cur_pwr": 0x26B9,
            "cur_disp": 0x26E3,
            "enc_pwr": {
                "start": 0xB2B4,
                "end": 0xB32C,
                "orig_hex": (
                    'e82ff0e0e959fb4f0c94be718fef08958de4089589e4089586e4089583e408958fe308958ce3089589e30895'
                    '85e3089582e308958fe208958be2089588e2089585e2089581e208958ee108958be1089587e1089584e10895'
                    '81e108958de008958ae0089587e0089583e0089580e0089586e4089580e50895'
                ),
            },
            "enc_sw_cave": {
                "start": 0x08CE,
                "end": 0x0ACE,
                "orig_hex": (
                    '905992598e5992598c5992598a59925988599259865992598459925982599259805992597e5992597c599259'
                    '7a59925978599259765992597459925972599259705992596e5992596c5992596a5992596859925966599259'
                    '6459925962599259945992599259925992599259925992599259925992599259925992599259925992599259'
                    '9259925992599259925992599259925992599259925992599259925992599259925992599259925992599259'
                    '9259925992599259925992599259925992599259925992599259925992599259925992599259925992599259'
                    '9259925992599259925992599259925992599259925992599259925992599259925992599259925992599259'
                    '9259925992599259925992599259925992599259925992599259925992599259925992599259925992599259'
                    '9259925992599259925992599259925992599259925992599259925992599259925992599259925992599259'
                    '9259925992599259925992599259925992599259925992599259925992599259925992599259925992599259'
                    '9259925992599259925992599259925992599259925992599259925992599259925992599259925992599259'
                    '9259925992599259925992599259925992599259925992599259925992599259925992599259925992599259'
                    '92599259925992599259925992599259925992599259925992596059'
                ),
            },
            "all_up": {"start": 0x7B72, "end": 0x7B76, "orig_hex": '0f931f93'},
            "all_dn": {"start": 0x7C8C, "end": 0x7C90, "orig_hex": '90e0db01'},
            "dial_ups": [
                {"addr": 0x84EE, "len": 16, "exit": 0x8680, "orig_hex": 'e133f10508f0c0c0ef5bfc4f0c94be71'},
                {"addr": 0x86FE, "len": 16, "exit": 0x8890, "orig_hex": 'e133f10508f0c0c0ee58fc4f0c94be71'},
            ],
            "dial_dns": [
                {"addr": 0x9158, "len": 16, "exit": 0x9330, "orig_hex": 'e133f10508f0e3c0ed55fc4f0c94be71'},
                {"addr": 0x93AE, "len": 16, "exit": 0x9586, "orig_hex": 'e133f10508f0e3c0ec52fc4f0c94be71'},
            ],
            "disp_hooks": [
                {
                    "addr": 0x42BE,
                    "len": 8,
                    "def": 0x438E,
                    "merge": 0x43CC,
                    "rd1": 24,
                    "rd2": 22,
                    "rfr": 16,
                    "orig_hex": 'e133f10508f064c0',
                },
                {
                    "addr": 0x451E,
                    "len": 8,
                    "def": 0x46B0,
                    "merge": 0x4724,
                    "rd1": 14,
                    "rd2": 16,
                    "rfr": 15,
                    "orig_hex": 'e133f10508f0c5c0',
                },
            ],
            "ee_pwrs": [
                {
                    "addr": 0x6642,
                    "len": 14,
                    "ok": 0x6650,
                    "bad": 0x6656,
                    "orig_hex": 'e133f10538f4e45cfd4f0c94be71',
                },
            ],
            "ee_disps": [
                {
                    "addr": 0x6696,
                    "len": 48,
                    "ok": 0x66CC,
                    "bad": 0x66C6,
                    "orig_hex": '8831c9f058f48630b1f018f4882399f00fc08c3081f0823159f40dc0843259f018f48e3129f407c08a3229f0803319f0',
                },
            ],
        },
        "seg_r_flash_addr": 0xE41F,
    },
    "ar_ext": {
        "tier": 'full_speck12',
        "sram_base": 0x2742,
        "bss_total_ext": 51,
        "ch_ram": 0x2637,
        "set_ch_addr": 0xB52A,
        "set_ch_body_start": 0xB536,
        "set_ch_body_end": 0xB558,
        "set_ch_body_orig": 'fe01ec53fe4d60818de0efddfe01ec55fe4d60818ee0e9ddcc57de4d68818fe0e4dd',
        "f2_tbl": 0x21C4,
        "f1_tbl": 0x21A4,
        "f0_tbl": 0x2184,
        "tx_fifo_addr": 0xB2AC,
        "tx_fifo_orig": '462fbc018fe793ce',
        "write_burst_fn": 0xAFDA,
        "wreg_hdr_orig": 'cf93df93',
        "wcmd_hdr_orig": 'f5cf0895',
        "caves": [
            {
                "start": 0x0682,
                "end": 0x080A,
                "orig_hex": (
                    '36433b4331433b432d433b4329433b4323433b431f433b4312433b430c433b4308433b43fb423b43f5423b43'
                    'f1423b43e3423b43dd423b43d9423b43cb423b43c5423b43c1423b43b3423b43ad423b43a9423b439b423b43'
                    '95423b438e423b437f423e4443443944434435444344314443442b444344274443441a444344144443441044'
                    '434403444344fd434344f9434344eb434344e5434344e1434344d3434344cd434344c9434344bb434344b543'
                    '4344b1434344a34343449d4343449643434487438c499349854993497f49934978499349714993496b499349'
                    '5d4993495649934950499349414993493a49934934499349254993491e499349184993490949934902499349'
                    'fc489349ed489349e6489349e0489349c9489349c2489349bb489349b448b74abe4ab04abe4aaa4abe4aa34a'
                    'be4a9c4abe4a964abe4a884abe4a814abe4a7b4abe4a6c4abe4a654abe4a5f4abe4a504abe4a494abe4a434a'
                    'be4a344abe4a2d4abe4a274abe4a184abe4a114abe4a0b4abe4af449be4aed49be4ae649be4adf49'
                ),
            },
            {
                "start": 0x84FE,
                "end": 0x8676,
                "orig_hex": (
                    '8ee28093b9268ae28093e32680919e26813009f0b6c08ae28093b926b2c08ce28093b9268ae28093e326abc0'
                    '8ae28093b9268093e326a5c088e28093b92680919e26813009f09dc084e28093b9268093e32697c086e28093'
                    'b92693c084e28093b9268093e3268dc082e28093b92680919e26813009f085c08ee18093b9268093e3267fc0'
                    '80e28093b9267bc08ee18093b9268093e32675c08ce18093b92680919e26813009f06dc088e18093b9268093'
                    'e32667c08ae18093b92663c088e18093b9268093e3265dc086e18093b92680919e26813009f055c082e18093'
                    'b9268093e3264fc084e18093b9264bc082e18093b9268093e32645c080e18093b92680919e268130f1f58ce0'
                    '8093b9268093e32638c08ee08093b92634c08ce08093b9268093e3262ec08ae08093b92680919e26813039f5'
                    '8ce08093b9268093e32621c088e08093b9261dc086e08093b9268093e32617c084e08093b92613c082e08093'
                    'b9260fc01092b9261092e3260ac01092b9261092e32605c0'
                ),
            },
            {
                "start": 0x870E,
                "end": 0x8886,
                "orig_hex": (
                    '8ee28093b9268ae28093e32680919e26813009f0b6c08ae28093b926b2c08ce28093b9268ae28093e326abc0'
                    '8ae28093b9268093e326a5c088e28093b92680919e26813009f09dc084e28093b9268093e32697c086e28093'
                    'b92693c084e28093b9268093e3268dc082e28093b92680919e26813009f085c08ee18093b9268093e3267fc0'
                    '80e28093b9267bc08ee18093b9268093e32675c08ce18093b92680919e26813009f06dc088e18093b9268093'
                    'e32667c08ae18093b92663c088e18093b9268093e3265dc086e18093b92680919e26813009f055c082e18093'
                    'b9268093e3264fc084e18093b9264bc082e18093b9268093e32645c080e18093b92680919e268130f1f58ce0'
                    '8093b9268093e32638c08ee08093b92634c08ce08093b9268093e3262ec08ae08093b92680919e26813039f5'
                    '8ce08093b9268093e32621c088e08093b9261dc086e08093b9268093e32617c084e08093b92613c082e08093'
                    'b9260fc01092b9261092e3260ac01092b9261092e32605c0'
                ),
            },
            {
                "start": 0x9168,
                "end": 0x9326,
                "orig_hex": (
                    '80e38093b9268ae28093e326ddc080e38093b9268ae28093e326d6c08ee28093b9268ae28093e326cfc08091'
                    '9f26813079f48ce28093b92680919e26813009f0c3c080e38093b9268ae28093e326bcc08ae28093b926b8c0'
                    '8ae28093b9268093e326b2c088e28093b9268ae28093e326abc086e28093b9268ae28093e32680919e268130'
                    '09f0a0c08ae28093b9269cc084e28093b9268093e32696c082e28093b92684e28093e3268fc080e28093b926'
                    '84e28093e32680919e26813009f084c084e28093b92680c08ee18093b9268093e3267ac08ce18093b9268ee1'
                    '8093e32673c08ae18093b9268ee18093e32680919e26813009f068c08ee18093b92664c088e18093b9268093'
                    'e3265ec086e18093b92688e18093e32657c084e18093b92688e18093e32680919e26813009f04cc088e18093'
                    'b92648c082e18093b9268093e32642c080e18093b92682e18093e3263bc08ee08093b92682e18093e3268091'
                    '9e26813089f582e18093b9262dc08ce08093b9268093e32627c08ae08093b9268ce08093e32620c088e08093'
                    'b9268ce08093e32619c086e08093b9268093e32613c084e08093b92686e08093e3260cc082e08093b92686e0'
                    '8093e32605c0'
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
