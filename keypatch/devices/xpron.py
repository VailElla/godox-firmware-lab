# -*- coding: utf-8 -*-
"""Godox XPro-N V1.7（引闪器）—— 独立 C.Fn KEY (OFF/ON/AR 抗重放) + Ver 9.1.2 + 1/1024 + 1.1/1 补丁模块。

固件格式
--------
* 原版文件：``devices/xpron/firmware/Xpro-N V1.7.dfu``（47,669 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 47,360 B，加载基址 ``0x08003000``）。
* 输出保持 ST DfuSe v1.1a 容器格式与总长度并重算 USB DFU CRC32，可直接用官方 Godox G2 刷入。

核心功能
--------
* 100% 恢复原版 C.Fn LIGHT 背光功能（移除旧版读者屏蔽）。
* 新增独立 C.Fn KEY 菜单项（第 12 项（Page 2 末行，EEPROM[0x60] 持久化，原版 C.Fn LIGHT 背光 100% 保留））：
  ``OFF`` (0) 原版 50024/(ID+1)；``ON`` (1) 私有同步字 KEY^(ID&0x7F)；
  ``AR`` (2) CC2500 SPECK-64/128 三层抗重放（白化 + 8B 前导 + 密钥频偏 + 12B 滚动码 MAC）。
* 机内版本显示改写为 ``Ver 9.1.2``。
* 解锁全范围功率步进、点阵渲染与 2.4G 0xA9 发射：``1/1024 (0x64) <-> 1/512 (0x5A) <-> ... <-> 1/1 (0x00) <-> 1.1/1 (0xFE)``（绝不跳过 1/1）。
* 原版 16 组 (A..F, 0..9, ALL) 与 Wireless ID (OFF, 01..99) 全量保留。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import cm0_dfuse as fam  # noqa: E402

DEVICE = {
    "id": "xpron",
    "name": "Godox XPro-N",
    "kind": "trigger",
    "model": "XPro-N",
    "firmware_version": "V9.1.2",
    "image": "devices/xpron/firmware/Xpro-N V1.7.dfu",
    "base": 0x08003000,
    "sha256": "f5e163b2abe5ed33eb8faeb3e2e99d44ff492111bec7f8c2a13ba4b5a324737c",
    "out_name": "Xpro-N_V1.7_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "options": fam.XPRO_OPTIONS,
    "notes": (
        "独立新增 C.Fn KEY 菜单项 (settings[11]=0x20000DE3 / EEPROM[0x60])：OFF(0) 原版 50024/(ID+1)，ON(1) 私有密钥 KEY^(ID&0x7F)，"
        "AR(2) CC2500 SPECK-64/128 抗重放（白化 + 8B 前导 + 密钥频偏 + 12B 滚动码 + 1000us 发送守护）。"
        "原版 C.Fn LIGHT 背光 100% 保留；机内版本号 Ver 9.1.2；"
        "解锁 1/1024 (0x64) 至 1.1/1 (0xFE) 全范围单组/ALL/Multi 步进、点阵显示与 2.4G 0xA9 发射（绝不跳过 1/1）；"
        "完整保留原版 16 组 (A..F, 0..9) 与 Wireless ID (OFF, 01..99)。"
    ),
    "usage": {
        "on": "进入 C.Fn 翻至末尾独立 KEY 项：选 ON 开启私有密钥模式，选 AR 开启 SPECK-64/128 抗重放模式，选 OFF 恢复原版",
        "tip": "改值即时刷新 SYNC 与 CC2500 物理层并自动保存至 EEPROM；原版 C.Fn LIGHT 背光、16 组与 ID 01..99 全部完好",
        "toggle": "C.Fn -> KEY：OFF (原版) / ON (私有密钥) / AR (抗重放)",
        "on_state": "ON: SYNC = KEY ^ (ID & 0x7F)；AR: 启用 12B SPECK-64/128 滚动码加密 + 白化 + 8B 前导 + 密钥频偏",
        "off_state": "恢复原版 50024/(ID+1) 标准协议，兼容未改固件设备",
        "indicator": "C.Fn 顶栏显示 Ver 9.1.2；C.Fn 末尾显示独立 KEY 项 (OFF/ON/AR)",
        "side_effect": "无（原版 LIGHT 背光及全部菜单项均完整保留）",
        "persistence": "是（自动持久化至独立 EEPROM 槽位，C.Fn RESET 与恢复出厂同步清零）",
    },
}

AR_SPEC = fam.Cc2500ArSpec(
    role="tx",
    ar_ram=fam.XPRO_AR_RAM,
    cc_init_va=0x0800CF22,
    orig_cc_init=bytes.fromhex(
        "2921002000f010f92e21012000f00cf90621022000f008f901210320"
        "00f004f9c321042000f000f96821052000f0fcf80421062000f0f8f8"
        "0021072000f0f4f80021082000f0f0f80021092000f0ecf800210a20"
        "00f0e8f807210b2000f0e4f800210c2000f0e0f85c210d2000f0dcf8"
        "ce210e2000f0d8f8c4210f2000f0d4f81d21102000f0d0f83b211120"
        "00f0ccf87321122000f0c8f82221132000f0c4f8f821142000f0c0f8"
        "0021152000f0bcf80721162000f0b8f83021172000f0b4f808211820"
        "00f0b0f81d21192000f0acf81c211a2000f0a8f8c7211b2000f0a4f8"
        "00211c2000f0a0f8b2211d2000f09cf887211f2000f098f86b211e20"
        "00f094f8f821202000f090f8b621212000f08cf81021222000f088f8"
        "ea21232000f084f80a21242000f080f80021252000f07cf811212620"
        "00f078f84121272000f074f80021282000f070f85921292000f06cf8"
        "7f212a2000f068f83f212b2000f064f888212c2000f060f831212d20"
        "00f05cf80b212e2000f058f8"
    ),
    set_ch_va=0x0800B9F8,
    orig_set_ch=bytes.fromhex(
        "10b504460d48015d0d2001f0a2fb0b482030015d0e2001f09cfb0848"
        "4030015d0f2001f096fb142001f06afa332001f0edfb7d20c00001f0"
        "63fa10bd"
    ),
    freq_tbl_va=0x0800E6E6,
    spi_wr_va=0x0800D21C,
    spi_rd_va=0x0800D1D8,
    orig_write_reg=bytes.fromhex("13b5012201a900f064f81cbd"),
    cave2_va=0x0800B898,
    orig_cave2=bytes.fromhex(
        "432978d046294bd177e04d2979d0502946d178e0282961d01edc1429"
        "52d00edc0a2946d006dc00293dd003293dd0072936d13ce00d293ed0"
        "112931d140e01e2946d004dc17293fd01b2929d13ee0212940d02529"
        "24d13fe03f294ed012dc352945d00adc2b293cd02f293cd0322917d1"
        "3be016e02ee01ee017e0392939d03c290ed138e049293ed006dc4329"
        "37d0462906d136e004e017e04d2936d0502900d00021084670470321"
        "fbe70721f9e70a21f7e70d21f5e71121f3e71ae013e00de01421eee7"
        "1721ece7"
    ),
    tx_fifo_va=0x0800D13C,
)

XPRO_SPEC = fam.XproSpec(
    has_af_item=False,
    kd_wrap_va=0x08004660,
    kd_wrap_orig=bytes.fromhex("2574f8bd"),
    ku_wrap_va=0x080096E0,
    ku_wrap_orig=bytes.fromhex("0a28"),
    ee_load_loop_va=0x0800AB00,
    ee_save_loop_va=0x0800B33A,
    fr_loop_va=0x08004A58,
    cfn_rst_tail_va=0x08009BFE,
    cfn_rst_tail_orig=bytes.fromhex("02f077fd"),
    ee_rd_va=0x08007170,
    ee_wr_va=0x0800717C,
    ver_va=0x080036DC,
    draw_char_va=0x08005B10,
    edit_inv_va=0x08004258,
    cur_item_addr=0x2000002A,
    fb_addr=0x20000378,
    page2_merge_va=0x080040B2,
    sb_ldr_va=0x0800418A,
    sb_ldr_orig=bytes.fromhex("09780c250322"),
    sb_reg=1,
    step_disp_va=0x080038F6,
    step_disp_row_reg=5,
    step_disp_v20_va=0x080039D8,
    step_exit_bne_va=0x08004568,
    step_pwr_va=0x0800B808,
    kd_all_va=0x080048A0,
    ku_all_cmp0_va=0x0800993A,
    ku_all_cmp0_orig=bytes.fromhex("002a"),
    ee_mp_patches=((0x0800A9EE, bytes.fromhex("502800d9ae54"), "r6", 5), (0x0800AA00, bytes.fromhex("502800d9be54"), "r6", 7)),
    ee_multi_va=0,
    ee_multi_orig=bytes.fromhex(""),
    mkd_va=0x08004806,
    mkd_orig=bytes.fromhex("322916d006dc14290cd01e290cd0282906d10ce03c2903d046290cd050290ad08272c1e71e2100e028218172bce73221fbe73c21f9e75021f7e7"),
    mkd_reg=1,
    mkd_exit_va=0x080047AE,
    mku_va=0x080098A4,
    mku_orig=bytes.fromhex("322912d006dc14290ad01e2908d0282904d107e03c290ad046290ad08272f8bd142100e01e218172f8bd2821fbe73221f9e73c21f7e7"),
    small_pwr_va=0x080051DC,
    sp_med_norm_va=0x08005AC0,
    sp_med_inv_va=0x08005B6C,
    sp_sm1_norm_va=0x080059E8,
    sp_sm1_inv_va=0x08005A20,
    sp_slash_norm_va=0x080059B0,
    sp_slash_inv_va=0x08005A70,
    big_pwr_va=0x08006784,
    bp_big_va=0x08005954,
    bp_sub_va=0x080058A0,
    mp_sw_va=0x08006CC2,
    mp_sw_orig=bytes.fromhex("282945d008dc00294bd00a2947d0142943d01e2908d13ee0322910d03c290bd0462901d0502903d001270224082609e002270524062605e00627042401e0032702240026"),
    mp_dig_va=0x080058F0,
    mp_draw_va=0x08006D06,
    mp_done_va=0x08006D46,
    rf4_dly_va=0x0800C564,
    rf4_dly_orig=bytes.fromhex("4b20"),
    rf2_dly_va=0x0800C608,
)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=47669,
    payload_size=47360,
    payload_sha256="6de8d7194fd353e49855988ea29291ba0bb040ee2d4d19af038408dd2a48c564",
    sync_fn=0x0800BA38,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f7f756fb0446010a042001f07efbe1b2052001f0"
        "7afb142001f04efa332001f0d1fb7d20c00001f047fa10bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800D14A,
    write_cmd=0x0800D204,
    delay_us=0x0800CEF8,
    settings_base=0x20000DD8,
    id_idx=9,
    flag_idx=11,
    flag_on_value=1,
    flag_label="C.Fn KEY",
    refresh=fam.VecHookSpec(
        dec_addr=0x0800467A,
        dec_orig=bytes.fromhex("092b17d0"),
        dec_item_reg=3,
        dec_base_reg=1,
        inc_addr=0x08009700,
        inc_orig=bytes.fromhex("092818d0"),
        inc_item_reg=0,
        inc_base_reg=1,
    ),
    reader_masks=(),
    cfn_max_table_addr=0x0800E6C0,
    cfn_max_table=bytes.fromhex("0101050201010602016303"),
    ar_spec=AR_SPEC,
    extra_patches_fn=lambda spec, opts: fam.build_xpro_patches(spec, XPRO_SPEC, opts),
    extra_verify_fn=lambda spec, p, o, k, opts: fam.verify_xpro_model(spec, XPRO_SPEC, p, o, k, opts),
)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return fam.apply_model(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return fam.verify_model(SPEC, patched, key, options=options)
