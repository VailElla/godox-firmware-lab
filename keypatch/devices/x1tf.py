# -*- coding: utf-8 -*-
"""Godox X1T-F V07（引闪器）—— 独立 C.Fn-13 KEY (OFF/ON/Ar) + 抗重放 + 1/1024 + 1.1/1 + 9.1 全功能模块。

固件格式
--------
* 原版文件：``devices/x1tf/firmware/X1T-F_V07.dfu``（42,437 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 42,128 B，加载基址 ``0x08003000``）。
* 保留 ST DfuSe v1.1a 格式，增长 848 字节并更新长度和 CRC。设备升级待实测。

核心改造
--------
* 恢复原版 ``C.Fn-08 (BEEP)`` 无线蜂鸣遥控，菜单项由 13 项扩至 14 项，末尾新增独立 ``C.Fn-13``（KEY，
  RAM ``0x20000469`` / EEPROM ``0x37``）：``--``(OFF) / ``on``(ON) / ``Ar``(抗重放)，改值即时刷新 SYNC 与 PHY；
* SPECK-64/128 抗重放（KEY=Ar）：12B 滚动码 + 32-bit MAC + CC2500 白化 + 8B 前导 + 密钥频偏 + 1000us TX 等待 + 单发防重；
* 功率全程解锁 ``1/1024 (0x64) <-> 1/512 (0x5A) <-> ... <-> 1/1 (0x00) <-> 1.1/1 (0xFE)``（单组/ALL/Multi，永不跳过 1/1）；
* ``C.Fn-07`` 组银行扩展 ``03 (A..C) / 05 (A..E) / bF (B..F, 无线 0x0B..0x0F)`` + ALL(``0x50``) 全组；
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
    "id": "x1tf",
    "name": "Godox X1T-F",
    "kind": "trigger",
    "model": "X1T-F",
    "firmware_version": "V9.1.2",
    "image": "devices/x1tf/firmware/X1T-F_V07.dfu",
    "base": 0x08003000,
    "sha256": "d86a43c563d9601d274018973dc958f720ea63f52bfcdb20fe794b49a8fde8b7",
    "out_name": "X1T-F_V07_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "options": fam.X1T_OPTIONS,
    "notes": (
        "独立 C.Fn-13 (KEY) 项 (RAM 0x20000469 / EEPROM 0x37)：--(OFF) / on(ON) / Ar(SPECK-64/128 抗重放)，"
        "原版 C.Fn-08 (BEEP) 100% 恢复；版本号改为 U- 9.1；"
        "解锁 1/1024(0x64, 屏显 1/102) 与 1/512(0x5A, 屏显 1/51) 及 1.1/1(0xFE, 屏显 1.1 去 1/) 单组/ALL/Multi 全步进与 0xA9 发射；"
        "C.Fn-07 组银行扩展 03(A..C)/05(A..E)/bF(B..F, 无线 0x0B..0x0F)+ALL(0x50)"
        "（说明：X1T-F 实体定制星型段码玻璃的左右侧为整体不可拆电极，硬件物理无法绘制数字 2/4/5/6/7/9，仅原生支持 A..F 字母与 ALL 全组）；"
        "完整保留原版 Wireless ID (00..99)。ST DfuSe .dfu 扩展重封 + CRC32 重算。"
    ),
    "usage": {
        "on": "进入 C.Fn 翻至末尾独立 C.Fn-13 项：-- (原版) / on (私有密钥) / Ar (SPECK-64/128 抗重放)",
        "tip": "改值即时刷新 SYNC 与 CC2500 物理层并自动保存至 EEPROM；原版 C.Fn-08 (BEEP) 与 ID 01..99 全部完好；C.Fn-07 可选 03/05/bF 切换 B..F 组",
        "toggle": "C.Fn-13 (KEY)：-- (OFF) / on (ON) / Ar (抗重放)",
        "on_state": "on: SYNC = KEY ^ (ID & 0x7F)；Ar: 启用 12B SPECK-64/128 滚动码加密 + 白化 + 8B 前导 + 密钥频偏 + 单发防重",
        "off_state": "恢复原版 50024/(ID+1) 标准协议，兼容未改固件设备",
        "indicator": "开机版本号显示 U- 9.1；C.Fn-13 显示 -- / on / Ar",
        "side_effect": "无（原版 C.Fn-08 蜂鸣器与全部菜单项均完整保留）",
        "persistence": "是（独立 EEPROM 0x37 槽位，恢复出厂同步清零）",
    },
}

AR_SPEC = fam.Cc2500ArSpec(
    role="tx",
    ar_ram=0x20000F00,
    cc_init_va=0x0800CB36,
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
    set_ch_va=0x0800B304,
    orig_set_ch=bytes.fromhex(
        "10b50446362001f0adfd0e48015d0d2001f037fd0b482030015d0e20"
        "01f031fd08484030015d0f2001f02bfd142001f0ebfb332001f096fd"
        "7d20c00001f0e4fb10bd0000"
    ),
    freq_tbl_va=0x20000107,
    spi_wr_va=0x0800CE80,
    spi_rd_va=0x0800CE3C,
    orig_write_reg=bytes.fromhex("13b5012201a900f078f81cbd"),
    cave2_va=0x08008FD4,
    orig_cave2=bytes.fromhex(
        "1e263b0002f03afe315a225822542250224e224c2248224622442240"
        "223e223c2238223622342230222e222c222a22282222221e221c221a"
        "221a2200302308e02e2306e0204b5b79012b01d00c5401e02c230b54"
        "1454f0bd2823fae72623f8e70d5403e0222300e020230b541554f0bd"
        "0e5403e01c2300e01a230b541654f0bd182316e0162300e014230b54"
        "182118e012230ee0102300e00e230b54122110e00c2306e00a2300e0"
        "08230b540c2108e006230b541354f0bd042300e002230b5406211154"
        "f0bd00005c040020"
    ),
    tx_fifo_va=0x0800CD78,
    freq_tbl_data=fam.X1T_FREQ_TBL_DATA,
    set_ch_sidle=True,
    cc_init_ch_va=0x20000038,
    single_send_patches=(
        (0x0800BB1C, bytes.fromhex("ff20f530"), bytes.fromhex("7d20c000"),
         "抗重放 RF_Send_4B TX 等待 500us -> 1000us (保障 12B SPECK 完整发完)"),
        (0x0800BBB4, bytes.fromhex("ff209130"), bytes.fromhex("7d20c000"),
         "抗重放 RF_Send_2B TX 等待 400us -> 1000us (保障 12B SPECK 完整发完)"),
        (0x0800AFFC, bytes.fromhex("02d0"), bytes.fromhex("02e0"),
         "抗重放 Fire 封堵 160us 1B 盲闪旁路 -> 强制走 12B SPECK 完整加密发射"),
        (0x0800B00A, bytes.fromhex("1920fef7d6fe"), bytes.fromhex("00bf00bf00bf"),
         "抗重放 Fire 单发守护：屏蔽重复引闪二发"),
        (0x0800B040, bytes.fromhex("0920fef7bbfe"), bytes.fromhex("00bf00bf00bf"),
         "抗重放 Sync 单发守护：屏蔽重复测试二发"),
    ),
)

X1T_SPEC = fam.X1tSpec(
    model_name="X1T-F",
    grp_cfn_idx=7,
    cfn_count_orig=13,
    lcd_set_seg=0x0800D094,
    lcd_draw_char=0x08008C78,
    lcd_draw_prefix=0x08008C50,
    lcd_fb_addr=0x2000044C,
    lcd_seg_map_va=0x0800D1E0,
    font_r_va=0x0800D21E,
    grp_font_va=0x0800D220,
    kd_wrap_va=0x08003BC8,
    ku_wrap_va=0x08008022,
    ku_max_va=0x08007FFC,
    ee_load_max_va=0x0800A5DC,
    ee_load_max_tbl_reg=1,
    ee_load_lim_va=0x0800A5F0,
    ee_save_lim_va=0x0800AF4C,
    fr_lim_va=0x080043F6,
    cfn_disp_va=0x080037D4,
    cfn_disp_def_va=0x08003832,
    cfn_disp_grp_va=0x080038FA,
    cfn_disp_05_va=0x08003880,
    ver_entry_va=0x08008DBA,
    ver_patch_va=0x08008DCA,
    ver_exit_va=0x08008F50,
    send_a9_va=0x08009CA4,
    a9_grp_va=0x08009CAE,
    grp1_va=0x08008B74,
    grp1_hk_va=0x08008B7A,
    grp2_va=0x08008BE4,
    grp2_hk_va=0x08008BEA,
    enc_pwr_va=0x0800A6A8,
    step_dn_va=0x08008FCC,
    step_up_va=0x080090A0,
    row1_va=0x08009AB4,
    row2_va=0x08009B4C,
    row3_va=0x08009BEC,
    row3_end_va=0x08009C84,
    draw_m_va=0x08004D20,
    draw_m_sw_va=0x08004D78,
    draw_m_mid_va=0x08004DD4,
    draw_m_sw_end_va=0x08004E4C,
    draw_me_va=0x08004E94,
    draw_me_sw_va=0x08004EEE,
    draw_me_sw_end_va=0x08004FC6,
    draw_me_mode_lit_va=0x08005094,
    draw_me_t1_va=0x08004FC6,
    draw_me_t2_va=0x08004FD0,
    draw_me_t3_va=0x08004FD8,
    kd_single_sw_va=0x08003F14,
    kd_single_sw_end_va=0x08003F4E,
    kd_single_cont_va=0x08003FE4,
    ku_single_sw_va=0x08008328,
    ku_single_sw_end_va=0x08008362,
    ku_single_cont_va=0x080083F8,
    all_dn_vas=(0x0800404C, 0x08004064, 0x08004188, 0x08004196),
    all_up_vas=(0x08008442, 0x0800858A),
    kd_cfn5_jmp_va=0x08003BDC,
    ee_cfn5_jmp_va=0x0800A5FE,
    multi_maxfl_va=0x0800984E,
    ee_m_val_va=0x0800A3C0,
    ee_m_inv_va=0x0800A3FA,
    ee_m_ok_va=0x0800A3FE,
    ee_b_val_va=0x0800A412,
    ee_b_inv_va=0x0800A43A,
    ee_b_ok_va=0x0800A442,
    ee_mp_val_va=0x0800A4AC,
    ee_mp_inv_va=0x0800A4F0,
    ee_mp_ok_va=0x0800A4F6,
    rf4_wait_va=0x0800BB1C,
    rf2_wait_va=0x0800BBB4,
    cfn_cur_item_va=0x20000034,
    cfn_edit_flag_va=0x20000033,
)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=42437,
    payload_size=42128,
    payload_sha256="1acc02c97b47030c6fcd86ef97f2f86a6c36f71775a1bac7385b126d8cca22f7",
    sync_fn=0x0800B34C,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f7f7ccfe0446010a042001f012fde1b2052001f0"
        "0efd142001f0cefb332001f079fd7d20c00001f0c7fb10bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800CD86,
    write_cmd=0x0800CE68,
    delay_us=0x0800CB0C,
    settings_base=0x2000045C,
    id_idx=12,
    flag_idx=13,
    flag_on_value=1,
    flag_label="C.Fn-13 (KEY)",
    refresh=fam.VecHookSpec(
        dec_addr=0x08003BB0,
        dec_orig=bytes.fromhex("0c2b02d1007b07f0c9fb"),
        dec_item_reg=3,
        dec_base_reg=0,
        inc_addr=0x08008010,
        inc_orig=bytes.fromhex("0c2b4bd0"),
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
