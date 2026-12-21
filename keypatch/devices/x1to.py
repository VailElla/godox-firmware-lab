# -*- coding: utf-8 -*-
"""Godox X1T-O V06（引闪器）—— 独立 C.Fn-11 KEY (OFF/ON/Ar) + 抗重放 + 1/1024 + 1.1/1 + 9.1 全功能模块。

固件格式
--------
* 原版文件：``devices/x1to/firmware/X1T-O_V06.dfu``（41,105 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 40,796 B，加载基址 ``0x08003000``）。
* 保留 ST DfuSe v1.1a 格式，增长 848 字节并更新长度和 CRC。设备升级待实测。

核心改造
--------
* 恢复原版 ``C.Fn-07 (BEEP)`` 无线蜂鸣遥控，菜单项由 11 项扩至 12 项，末尾新增独立 ``C.Fn-11``（KEY，
  RAM ``0x200003A3`` / EEPROM ``0x35``）：``--``(OFF) / ``on``(ON) / ``Ar``(抗重放)，改值即时刷新 SYNC 与 PHY；
* SPECK-64/128 抗重放（KEY=Ar）：12B 滚动码 + 32-bit MAC + CC2500 白化 + 8B 前导 + 密钥频偏 + 1000us TX 等待 + 单发防重；
* 功率全程解锁 ``1/1024 (0x64) <-> 1/512 (0x5A) <-> ... <-> 1/1 (0x00) <-> 1.1/1 (0xFE)``（单组/ALL/Multi，永不跳过 1/1）；
* ``C.Fn-06`` 组银行扩展 ``03 (A..C) / 05 (A..E) / bF (B..F, 无线 0x0B..0x0F)`` + ALL(``0x50``) 全组；
* 固件版本号显示改为 ``U- 9.1``。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import cm0_dfuse as fam  # noqa: E402
from families import x1t_panel  # noqa: E402

DEVICE = {
    "id": "x1to",
    "name": "Godox X1T-O",
    "kind": "trigger",
    "model": "X1T-O",
    "firmware_version": "V9.1.2",
    "image": "devices/x1to/firmware/X1T-O_V06.dfu",
    "base": 0x08003000,
    "sha256": "c435539eca682f2ebfcc59cea08c34be07724fad0933604f2a86913167dbc0e1",
    "out_name": "X1T-O_V06_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "options": fam.X1T_OPTIONS,
    "notes": (
        "独立 C.Fn-11 (KEY) 项 (RAM 0x200003A3 / EEPROM 0x35)：--(OFF) / on(ON) / Ar(SPECK-64/128 抗重放)，"
        "原版 C.Fn-07 (BEEP) 100% 恢复；版本号改为 U- 9.1；"
        "解锁 1/1024(0x64, 屏显 1/102) 与 1/512(0x5A, 屏显 1/51) 及 1.1/1(0xFE, 屏显 1.1 去 1/) 单组/ALL/Multi 全步进与 0xA9 发射；"
        "C.Fn-06 组银行扩展 03(A..C)/05(A..E)/bF(B..F, 无线 0x0B..0x0F)+ALL(0x50)"
        "（说明：X1T-O 实体定制星型段码玻璃的左右侧为整体不可拆电极，硬件物理无法绘制数字 2/4/5/6/7/9，仅原生支持 A..F 字母与 ALL 全组）；"
        "完整保留原版 Wireless ID (00..99)。ST DfuSe .dfu 扩展重封 + CRC32 重算。"
    ),
    "usage": {
        "on": "进入 C.Fn 翻至末尾独立 C.Fn-11 项：-- (原版) / on (私有密钥) / Ar (SPECK-64/128 抗重放)",
        "tip": "改值即时刷新 SYNC 与 CC2500 物理层并自动保存至 EEPROM；原版 C.Fn-07 (BEEP) 与 ID 01..99 全部完好；C.Fn-06 可选 03/05/bF 切换 B..F 组",
        "toggle": "C.Fn-11 (KEY)：-- (OFF) / on (ON) / Ar (抗重放)",
        "on_state": "on: SYNC = KEY ^ (ID & 0x7F)；Ar: 启用 12B SPECK-64/128 滚动码加密 + 白化 + 8B 前导 + 密钥频偏 + 单发防重",
        "off_state": "恢复原版 50024/(ID+1) 标准协议，兼容未改固件设备",
        "indicator": "开机版本号显示 U- 9.1；C.Fn-11 显示 -- / on / Ar",
        "side_effect": "无（原版 C.Fn-07 蜂鸣器与全部菜单项均完整保留）",
        "persistence": "是（独立 EEPROM 0x35 槽位，恢复出厂同步清零）",
    },
}

AR_SPEC = fam.Cc2500ArSpec(
    role="tx",
    ar_ram=0x20000F00,
    cc_init_va=0x0800C6A2,
    orig_cc_init=bytes.fromhex(
        "2921002000f024f92e21012000f020f90621022000f01cf901210320"
        "00f018f9c321042000f014f96821052000f010f90421062000f00cf9"
        "0021072000f008f90021082000f004f90021092000f000f900210a20"
        "00f0fcf807210b2000f0f8f800210c2000f0f4f8544c52482178415c"
        "0d2000f0edf84f4821782030415c0e2000f0e6f84c4821784030415c"
        "0f2000f0dff81d21102000f0dbf83b21112000f0d7f87321122000f0"
        "d3f82221132000f0cff8f821142000f0cbf80021152000f0c7f80721"
        "162000f0c3f83021172000f0bff80821182000f0bbf81d21192000f0"
        "b7f81c211a2000f0b3f8c7211b2000f0aff800211c2000f0abf8b221"
        "1d2000f0a7f8f1211f2000f0a3f801211e2000f09ff87821202000f0"
        "9bf8b621212000f097f81021222000f093f8ea21232000f08ff80a21"
        "242000f08bf80021252000f087f81121262000f083f84121272000f0"
        "7ff80021282000f07bf85921292000f077f87f212a2000f073f83f21"
        "2b2000f06ff888212c2000f06bf831212d2000f067f80b212e2000f0"
        "63f8"
    ),
    set_ch_va=0x0800B068,
    orig_set_ch=bytes.fromhex(
        "10b50446362001f0b1fc0e48015d0d2001f03bfc0b482030015d0e20"
        "01f035fc08484030015d0f2001f02ffc142001f0effa332001f09afc"
        "7d20c00001f0e8fa10bd0000"
    ),
    freq_tbl_va=0x200000FE,
    spi_wr_va=0x0800C9EC,
    spi_rd_va=0x0800C9A8,
    orig_write_reg=bytes.fromhex("13b5012201a900f078f81cbd"),
    cave2_va=0x080094A8,
    orig_cave2=bytes.fromhex(
        "1e263b0002f097fe315a225822542250224e224c2248224622442240"
        "223e223c2238223622342230222e222c222a22282222221e221c221a"
        "221a2200302308e02e2306e0204b5b79012b01d00c5401e02c230b54"
        "1454f0bd2823fae72623f8e70d5403e0222300e020230b541554f0bd"
        "0e5403e01c2300e01a230b541654f0bd182316e0162300e014230b54"
        "182118e012230ee0102300e00e230b54122110e00c2306e00a2300e0"
        "08230b540c2108e006230b541354f0bd042300e002230b5406211154"
        "f0bd000098030020"
    ),
    tx_fifo_va=0x0800C8E4,
    freq_tbl_data=fam.X1T_FREQ_TBL_DATA,
    set_ch_sidle=True,
    cc_init_ch_va=0x20000031,
    single_send_patches=(
        (0x0800B874, bytes.fromhex("4b20c000"), bytes.fromhex("7d20c000"),
         "抗重放 RF_Send_4B TX 等待 600us -> 1000us (保障 12B SPECK 完整发完)"),
        (0x0800B8A0, bytes.fromhex("4b20c000"), bytes.fromhex("7d20c000"),
         "抗重放 RF_Send_2B TX 等待 600us -> 1000us (保障 12B SPECK 完整发完)"),
        (0x0800ADA8, bytes.fromhex("1920fff713fa"), bytes.fromhex("00bf00bf00bf"),
         "抗重放 Fire 单发守护：屏蔽重复引闪二发"),
    ),
)

X1T_SPEC = fam.X1tSpec(
    model_name="X1T-O",
    grp_cfn_idx=6,
    cfn_count_orig=11,
    lcd_set_seg=0x0800CC00,
    lcd_draw_char=0x0800914C,
    lcd_draw_prefix=0x08009124,
    lcd_fb_addr=0x20000388,
    lcd_seg_map_va=0x0800CD2E,
    font_r_va=0x0800CD6C,
    grp_font_va=0x0800CD6E,
    kd_wrap_va=0x08004004,
    ku_wrap_va=0x080084EA,
    ku_max_va=0x080084C4,
    ee_load_max_va=0x0800A99A,
    ee_load_max_tbl_reg=7,
    ee_load_lim_va=0x0800A9AA,
    ee_save_lim_va=0x0800AD06,
    fr_lim_va=0x08004832,
    cfn_disp_va=0x08003C08,
    cfn_disp_def_va=0x08003C62,
    cfn_disp_grp_va=0x08003D3A,
    cfn_disp_05_va=0x08003CB0,
    ver_entry_va=0x0800928E,
    ver_patch_va=0x0800929E,
    ver_exit_va=0x08009424,
    send_a9_va=0x0800A0BC,
    a9_grp_va=0x0800A0C6,
    grp1_va=0x08009048,
    grp1_hk_va=0x0800904E,
    grp2_va=0x080090B8,
    grp2_hk_va=0x080090BE,
    enc_pwr_va=0x0800AA5C,
    step_dn_va=0x080094A0,
    step_up_va=0x08009574,
    row1_va=0x08009ECC,
    row2_va=0x08009F64,
    row3_va=0x0800A004,
    row3_end_va=0x0800A09C,
    draw_m_va=0x08005174,
    draw_m_sw_va=0x080051DC,
    draw_m_mid_va=0x08005238,
    draw_m_sw_end_va=0x080052B0,
    draw_me_va=0x080052F8,
    draw_me_sw_va=0x08005362,
    draw_me_sw_end_va=0x0800543A,
    draw_me_mode_lit_va=0x08005508,
    draw_me_t1_va=0x0800543A,
    draw_me_t2_va=0x08005444,
    draw_me_t3_va=0x0800544C,
    kd_single_sw_va=0x08004354,
    kd_single_sw_end_va=0x0800438E,
    kd_single_cont_va=0x08004424,
    ku_single_sw_va=0x080087F8,
    ku_single_sw_end_va=0x08008832,
    ku_single_cont_va=0x080088C8,
    all_dn_vas=(0x0800448C, 0x080044A4, 0x080045C8, 0x080045D6),
    all_up_vas=(0x08008912, 0x08008A5A),
    kd_cfn5_jmp_va=0x0800401A,
    ee_cfn5_jmp_va=0x0800A9B8,
    multi_maxfl_va=0x08009CD8,
    ee_m_val_va=0x0800A7B0,
    ee_m_inv_va=0x0800A7EA,
    ee_m_ok_va=0x0800A7EE,
    ee_b_val_va=0x0800A802,
    ee_b_inv_va=0x0800A82A,
    ee_b_ok_va=0x0800A832,
    ee_mp_val_va=0x0800A89C,
    ee_mp_inv_va=0x0800A8C6,
    ee_mp_ok_va=0x0800A8CC,
    rf4_wait_va=0x0800B874,
    rf2_wait_va=0x0800B8A0,
    cfn_cur_item_va=0x2000002E,
    cfn_edit_flag_va=0x2000002D,
)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=41105,
    payload_size=40796,
    payload_sha256="b3740b804babc2d627389c8b353bf04b559a8e1a10d835de94086ff9cdd2f8d2",
    sync_fn=0x0800B0B0,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f8f71af80446010a042001f016fce1b2052001f0"
        "12fc142001f0d2fa332001f07dfc7d20c00001f0cbfa10bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800C8F2,
    write_cmd=0x0800C9D4,
    delay_us=0x0800C678,
    settings_base=0x20000398,
    id_idx=10,
    flag_idx=11,
    flag_on_value=1,
    flag_label="C.Fn-11 (KEY)",
    refresh=fam.VecHookSpec(
        dec_addr=0x08003FEC,
        dec_orig=bytes.fromhex("0a2b02d1807a07f05df8"),
        dec_item_reg=3,
        dec_base_reg=0,
        inc_addr=0x080084D8,
        inc_orig=bytes.fromhex("0a2b4fd0"),
        inc_item_reg=3,
        inc_base_reg=1,
        dec_tail_patch=bytes.fromhex("f8bd00bf00bf"),
    ),
    reader_masks=(),
    cfn_max_table_addr=None,
    cfn_max_table=None,
    ar_spec=AR_SPEC,
    extra_patches_fn=lambda sp, o: fam.build_x1t_patches(sp, X1T_SPEC, o),
    extra_verify_fn=lambda sp, pat, orig, k, o: fam.verify_x1t_model(sp, X1T_SPEC, pat, orig, k, o),
)


_PANEL = x1t_panel.Panel(SPEC, X1T_SPEC)
DEVICE["out_size"] = SPEC.dfu_size + x1t_panel.SIZE
DEVICE["notes"] += " C.Fn tL 默认标准，Lo 和 od 默认关闭，保留 C.Fn-05。增加 848 字节，升级兼容性待实机确认。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _PANEL.apply(data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _PANEL.verify(patched, key, options)
