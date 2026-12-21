# -*- coding: utf-8 -*-
"""Godox V350F V1.0（闪光灯）—— 独立 C.Fn Cd (密钥/抗重放) + oP (光控开关) + 16 组 + 1/1024 + 1.1/1 补丁模块。

固件格式
--------
* 原版文件：``devices/v350f/firmware/V350F_V1.0.dfu``（47,877 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 47,568 B，加载基址 ``0x08003000``）。
* 保留 ST DfuSe v1.1a 格式，扩展 800 字节并更新长度和 CRC32。升级器兼容性待实机验证。

新增独立 C.Fn 菜单项（不劫持原版 BL 背光）
----------------------------------------
* 原版 ``C.Fn BL``（背光）100% 恢复原版功能；
* 新增 ``C.Fn Cd``（``settings[5] = RAM 0x2000046C``，随原版 EEPROM 自动保存）：
  - ``OF``（0）：恢复原版同步字 ``50024 // (ID + 1)``；
  - ``On``（1）：私有同步字 ``KEY ^ (ID & 0x7F)``（支持 CH + ID 01..99 隔离）；
  - ``Ar``（2）：抗重放模式（12B SPECK-64/128 滚动码 + 32-bit MAC + CC2500 白化 + 8B 前导 + 密钥频偏）。
* 新增 ``C.Fn oP``（``settings[6] = RAM 0x2000046D``，随原版 EEPROM 自动保存）：
  - ``OF``（0）：保留原版光控 S1/S2；
  - ``On``（1）：屏蔽并清零光控 S1/S2，模式切换仅在机顶 / 2.4G TX / 2.4G RX 间循环。
* 固件版本号显示更新为 ``U - 9.1``；无线从属扩展至 16 组（``A..F, 0..9``）；全模式支持 ``1/1024 .. 1/1 .. 1.1``（双向 ``0xFE``）。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import segment_panel  # noqa: E402
from families import cm0_dfuse as fam  # noqa: E402

DEVICE = {
    "id": "v350f",
    "name": "Godox V350F",
    "kind": "flash",
    "model": "V350F",
    "firmware_version": "V9.1.2",
    "image": "devices/v350f/firmware/V350F_V1.0.dfu",
    "base": 0x08003000,
    "sha256": "4849573fa9d7386cb2706ad2b606c771e1ce87bdab1268a12b362b53e2ccb97a",
    "out_name": "V350F_V1.0_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "notes": (
        "独立新增 C.Fn Cd 密钥/抗重放开关 (settings[5]=0x2000046C: OF=原版 / On=KEY^ID / Ar=12B SPECK-64/128 抗重放) "
        "与 C.Fn oP 光控屏蔽开关 (settings[6]=0x2000046D)，100% 恢复原版 BL 背光；"
        "版本号显示 U - 9.1；无线从属扩展至 16 组 (A..F, 0..9)；机顶 M / 2.4G 从属 RX / 主控 TX / 光引闪全模式支持 "
        "1/1024..1/1..1.1 (0xFE 双向对齐，零升压)；ST DfuSe .dfu 扩展 800 字节 + CRC32 重算。"
    ),
    "usage": {
        "on": "C.Fn Cd -> On(1) 开启私有密钥，Ar(2) 开启 12B SPECK 抗重放；切回 OF(0) 恢复原版",
        "tip": "C.Fn BL 背光保持 100% 原版功能；C.Fn oP -> On 可一键隐藏/关闭光控 S1/S2；改值即时生效并自动保存至 EEPROM",
        "toggle": "C.Fn Cd (OF / On / Ar) 切换密钥与抗重放；C.Fn oP (OF / On) 切换光控屏蔽",
        "on_state": "On: SYNC = KEY ^ (ID & 0x7F)；Ar: 额外启用 12B SPECK-64/128 滚动码 + 32-bit MAC + 硬件白化 + 8B 前导 + 密钥频偏",
        "off_state": "恢复原版公式 50024/(ID+1) 及 4B 原版空口帧",
        "indicator": "C.Fn Cd=On/Ar（开启 ui_redesign 时主屏点亮空闲 C.Fn 图标）；开机/菜单版本显示 U - 9.1",
        "side_effect": "无（原版 BL 背光、ID 01..99、TTL/HSS 全部完整保留）",
        "persistence": "是（独立扩展 EEPROM 槽自动保存 Cd / oP / 16 组）",
    },
    "options": fam.TT350_OPTIONS,
}

TT350_SPEC = fam.Tt350Spec(
    variant="VarB",
    orig_reset=0x080030D5,
    seg_buf=0x20000418,
    seg_set=0x0800E230,
    digit_draw=0x08008F64,
    ht_bl=0x0800934C,
    ht_wr=0x08008620,
    mtbl=0x0800E47C,
    h22_start=0x08005D58,
    h22_end=0x08005DF0,
    hw_mp=0x20000188,
    fire_sites=(0x08006016, 0x0800C7D4),
    mode_addr=0x20000148,
    ui_mp=0x20000172,
    ui_base=0x20000176,
    kd_m=0x080047DE, kd_l=0x080046E8, kd_exit=0x08004AF0,
    ku_m=0x080088EA, ku_l=0x0800880C, ku_exit=0x08008BF8,
    md_base_start=0x0800519C, md_base_end=0x0800520A,
    md_slash=0x08005230, md_ev=0x08005292, md_pop=0x080051EC,
    ee_hook=0x0800A6C2, ee_next=0x0800A738,
    rx_start=0x0800A9D0, tx_start=0x0800AA80, tx_end=0x0800AB30,
    opt_start=0x00000000, opt_end=0x00000000, opt_good=0x00000000,
    orig_h22=bytes.fromhex(
        "00b500222349030007f029f8293e413c413a41384136413441324130412e412c"
        "412a41284126412441224120411e411c411a411841164100012026e0022024e0"
        "032022e0042020e005201ee006201ce007201ae0082018e0092016e00a2014e0"
        "0b2012e00c2010e00d200ee00e200ce00f200ae0102008e0112006e0122004e0"
        "132002e0142000e01520087000bd0a7000bd000088010020"
    ),
    orig_fires=(bytes.fromhex("17481630445a"), bytes.fromhex("20784000345a")),
    orig_kd_m=bytes.fromhex("a173c9b27e5c162e"),
    orig_kd_l=bytes.fromhex("a1737e5c162e"),
    orig_ku_m=bytes.fromhex("a073a67baf5d162f"),
    orig_ku_l=bytes.fromhex("a673af5d162f"),
    orig_md_base=bytes.fromhex("122224213b0007f008fe2b30392e392e392e392c392c392c392a392a392a3928"),
    orig_md_slash=bytes.fromhex("0321012008f0fcff"),
    orig_md_ev=bytes.fromhex("295d305d8142"),
    orig_ee=bytes.fromhex(
        "7055030002f076fb2b1c191c191c191c191c191c191c191c191c191c191c191c"
        "191c191c191c191c"
    ),
    orig_rx_tx=bytes.fromhex(
        "ff2802d0462801d32a207047432801d3282070473f2801d3262070473c2801d3"
        "24207047392801d322207047352801d320207047322801d31e2070472f2801d3"
        "1c2070472b2801d31a207047282801d318207047252801d316207047212801d3"
        "142070471e2801d3122070471b2801d310207047172801d30e207047142801d3"
        "0c207047112801d30a2070470d2801d3082070470a2801d306207047072801d3"
        "04207047032801d3022070470020704700b516283cd00edc030002f094f9154f"
        "254d254b25492547254525432541253f253d253b250022281ed009dc18380300"
        "02f081f9092412221220121e121c120028280bd004dc24280cd0262804d107e0"
        "2a2801d0ff2800d0462000bd432000bd3f2000bd3c2000bd392000bd352000bd"
        "322000bd2f2000bd2b2000bd282000bd252000bd212000bd1e2000bd1b2000bd"
        "172000bd142000bd112000bd0d2000bd0a2000bd072000bd032000bd002000bd"
    ),
    orig_opt=bytes.fromhex(""),
    orig_md_post_pop=bytes.fromhex(
        "821c914205d103241321002008f0b8ff08e0821e914201d1032403e0001f8142"
        "11d107241521002008f0aaff1121002008f0a6ff1121002003f03cfe0f212046"
        "03f0"
    ),
    ver_maj=0x080090FC,
    ver_min=0x08009104,
    orig_ver_maj=bytes.fromhex("0120"),
    orig_ver_min=bytes.fromhex("0020"),
    dec_wrap=0x08004688,
    orig_dec_wrap=bytes.fromhex("0420"),
    inc_wrap=0x080087A6,
    orig_inc_wrap=bytes.fromhex("0429"),
    cfn_disp_entry=0x08003C10,
    cfn_lastcmp=0x08003C3C,
    orig_cfn_lastcmp=bytes.fromhex("04281dd1"),
    cfn_on_va=0x08003CC8,
    cfn_of_va=0x08003D2A,
    cfn_idx_addr=0x20000156,
    cfn_edit_addr=0x20000155,
    cfn_blink_addr=0x20000010,
    ee_loop_addrs=(0x08004CAE, 0x0800A8D4, 0x0800B822),
    orig_ee_loops=(bytes.fromhex("052c"), bytes.fromhex("052b"), bytes.fromhex("052c")),
    orig_tbl_ext=bytes.fromhex("030101"),
    wl_mode_addr=0x20000157,
    act_grp_addr=0x20000159,
    slave_grp_addr=0x20000195,
    s1s2_addr=0x20000162,
    s1s2_btn=0x0800BF26,
    orig_s1s2_btn=bytes.fromhex("002a08d1054a203213795b1cdbb21371022b00d91171"),
    s1s2_off=4,
    m_off=0x10,
    gr_btn=0x08006356,
    orig_gr_btn=bytes.fromhex("427e0021002a08d0c37e5b1cdbb2c376032b02d9042a02d0c1760174"),
    orig_gr_tail=bytes.fromhex("0122c276fae7"),
    a9_entry=0x0800AB30,
    a9_hook_off=0x0A,
    a9_reg=3,
    orig_a9_hook=bytes.fromhex("33460933"),
    gd_start=0x08009264,
    gr_icon_va=0x08009336,
    orig_gd1=bytes.fromhex(
        "51480078002806d001281bd0022833d003284ed05de00221084604f0d7ff0221"
        "002004f0d3ff0021084604f0cfff0021022004f0cbff0021032004f0c7ff0221"
        "032044e00121032004f0c0ff0221084604f0bcff0221002004f0b8ff00210846"
        "04f0b4ff0021022004f0b0ff0021012004f0acff02211ae00121032004f0a6ff"
        "0221084604f0a2ff0221002004f09eff0121002000e0"
    ),
    orig_gd2=bytes.fromhex(
        "04f098ff0221012004f094ff0121022004f090ff012101200de00121032004f0"
        "89ff0121002004f085ff0021084604f081ff0021022004f07dff"
    ),
    send_a9=0x0800A2A0,
    orig_kdl_cave=bytes.fromhex(
        "35d00edc330008f05ffb1548b146b144b142b140b13eb13ab138b1b8b136b134"
        "b100222e17d009dc"
    ),
    default_handler=0x080030E7,
    font_p_va=0x00000000,
    font_r_va=0x0800E464,
    ee_save_va=0x0800B6A4,
    ee_save_end=0x0800B97E,
    ee_save_extra_bne=False,
    ee_rd_va=0x080056F8,
    ee_wr_va=0x08005704,
    ee_save_entries=(
        (0x02, 0x148), (0x03, 0x149), (0x22, 0x14A), (0x04, 0x172), (0x05, 0x173), (0x06,
        0x174), (0x07, 0x175), (0x08, 0x176), (0x09, 0x177), (0x0A, 0x178), (0x0B, 0x179),
        (0x0C, 0x17A), (0x0D, 0x17B), (0x0E, 0x17C), (0x0F, 0x17D), (0x10, 0x13E), (0x11,
        0x13F), (0x12, 0x151), (0x13, 0x467), (0x14, 0x468), (0x15, 0x469), (0x16, 0x46A),
        (0x17, 0x46B), (0x18, 0x46C), (0x19, 0x46D), (0x1A, 0x46E), (0x1C, 0x157), (0x1D,
        0x194), (0x1E, 0x158), (0x1F, 0x159), (0x31, 0x162), (0x24, 0x161), (0x2D, 0x182),
        (0x2E, 0x183), (0x2F, 0x184), (0x30, 0x185), (0x25, 0x16E), (0x26, 0x16F), (0x27,
        0x170), (0x28, 0x171), (0x29, 0x17E), (0x2A, 0x17F), (0x2B, 0x180), (0x2C, 0x181),
    ),
    orig_ee_save_head=bytes.fromhex(
        "7ed1002101700220faf724f8b4490978884202d00220faf723f80320faf71af8"
        "b0490978884202d00320faf719f82220faf710f8ac490978884202d02220faf7"
        "0ff80420faf706f8a84c2178884202d00420faf705f80520f9f7fcff61788842"
        "02d00520f9f7fcff0620f9f7f3ffa178884202d00620f9f7f3ff0720f9f7eaff"
        "e178884202d00720f9f7eaff0820f9f7e1ff974c2178884202d00820f9f7e0ff"
        "0920f9f7d7ff6178884202d00920f9f7d7ff0a20f9f7ceffa178884202d00a20"
        "f9f7ceff0b20f9f7c5ffe178"
    ),
    orig_ee_save_tail28=bytes.fromhex("02d02b20f9f7cdfe2c20f9f7c4fee178884202d02c20f9f7c4fe70bd"),
)

AR_SPEC = fam.Cc2500ArSpec(
    role="trx",
    ar_ram=0x20000FA0,
    cc_init_va=0x0800DDE6,
    orig_cc_init=bytes.fromhex(
        "2921002000f018f92e21012000f014f90621022000f010f90121032000f00cf9"
        "c321042000f008f96821052000f004f90421062000f000f90021072000f0fcf8"
        "0021082000f0f8f80021092000f0f4f800210a2000f0f0f807210b2000f0ecf8"
        "00210c2000f0e8f85c210d2000f0e4f8ce210e2000f0e0f8c4210f2000f0dcf8"
        "1d21102000f0d8f83b21112000f0d4f87321122000f0d0f82221132000f0ccf8"
        "f821142000f0c8f80021152000f0c4f80721162000f0c0f83021172000f0bcf8"
        "0821182000f0b8f81d21192000f0b4f81c211a2000f0b0f8c7211b2000f0acf8"
        "00211c2000f0a8f8b2211d2000f0a4f887211f2000f0a0f86b211e2000f09cf8"
        "f821202000f098f8b621212000f094f81021222000f090f8ea21232000f08cf8"
        "0a21242000f088f80021252000f084f81121262000f080f84121272000f07cf8"
        "0021282000f078f85921292000f074f87f212a2000f070f83f212b2000f06cf8"
        "88212c2000f068f831212d2000f064f80b212e2000f060f8"
    ),
    set_ch_va=0x0800BE44,
    orig_set_ch=bytes.fromhex(
        "10b504460d48015d0d2002f0e6f80b482030015d0e2002f0e0f808484030015d"
        "0f2002f0daf8142001f0a6ff332002f033f97d20c00001f09fff10bd"
    ),
    freq_tbl_va=0x0800E75C,
    spi_wr_va=0x0800E0F4,
    spi_rd_va=0x0800E0B0,
    orig_write_reg=bytes.fromhex("13b5012201a900f066f81cbd"),
    cave2_va=0x0800B770,
    orig_cave2=bytes.fromhex(
        "884202d00b20f9f7c5ff0c20f9f7bcff854c2178884202d00c20f9f7bbff0d20"
        "f9f7b2ff6178884202d00d20f9f7b2ff0e2000e0eae0f9f7a7ffa178884202d0"
        "0e20f9f7a7ff0f20f9f79effe178884202d00e20f9f79eff1020f9f795ff7349"
        "0978884202d01020f9f794ff1120f9f78bff6f490978884202d01120f9f78aff"
        "1220f9f781ff6b490978884202d01220f9f780ff684d00242246133290b2f9f7"
        "73ff295d884202d090b2f9f773ff641ca4b2052cf0d31c20f9f766ff5f490978"
        "884202d01c20f9f765ff1d20f9f75cff5b490978884202d01d20f9f75bff1e20"
        "f9f752ff57490978884202d01e20f9f751ff1f20f9f748ff53490978884202d0"
        "1f20f9f747ff3120f9f73eff4f490978884202d03120f9f73dff2420f9f734ff"
        "4b490978884202d02420f9f733ff2d20f9f72aff474c2178884202d02d20f9f7"
        "29ff2e20f9f720ff6178884202d02e20f9f720ff2f20f9f717ffa178884202d0"
        "2f20f9f717ff3020f9f70effe178884202d03020f9f70eff2520f9f705ff364c"
        "2178884202d02520f9f704ff2620f9f7fbfe6178884202d02620f9f7fbfe2720"
        "f9f7f2fea178884202d02720f9f7f2fe2820f9f7e9fee178884202d02820f9f7"
        "e9fe2920f9f7e0fe244c2178884202d02920f9f7dffe2a20f9f7d6fe61788842"
        "02d02a20f9f7d6fe2b20f9f7cdfea1788842"
    ),
    rx_fifo_va=0x0800DF8C,
    tx_fifo_va=0x0800E010,
    arm_1a_va=0x0800AC2A,
)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=47877,
    payload_size=47568,
    payload_sha256="9d8831a8d37feb36e461c75dd70e53f617b534112a04bf77ddb3bb26264b70f4",
    sync_fn=0x0800BE84,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f7f730f90446010a042002f0c2f8e1b2052002f0bef81420"
        "01f08aff332002f017f97d20c00001f083ff10bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800E01E,
    write_cmd=0x0800E0DC,
    delay_us=0x0800DDBC,
    settings_base=0x20000467,
    id_idx=4,
    flag_idx=5,
    flag_on_value=1,
    flag_label="C.Fn Cd (独立密钥/抗重放)",
    refresh=fam.GateBloSpec(
        dec_addr=0x08004670,
        dec_orig=bytes.fromhex("042a02d1"),
        dec_patched=bytes.fromhex("042a02d3"),
        dec_item_reg=2,
        dec_base_reg=1,
        inc_addr=0x08008792,
        inc_orig=bytes.fromhex("042802d1"),
        inc_patched=bytes.fromhex("042802d3"),
        inc_item_reg=0,
        inc_base_reg=1,
    ),
    reader_masks=(),
    cfn_max_table_addr=0x0800E6D4,
    cfn_max_table=bytes.fromhex("0101020163"),
    ar_spec=AR_SPEC,
    extra_patches_fn=lambda sp, opts: fam.tt350_extra_patches(TT350_SPEC, sp, opts),
    extra_verify_fn=lambda sp, p, o, k, opts: fam.tt350_extra_verify(TT350_SPEC, sp, p, o, k, opts),
)


def _base_apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return fam.apply_model(SPEC, data, key, options=options)


def _base_verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return fam.verify_model(SPEC, patched, key, options=options)


_PANEL = segment_panel.Panel(SPEC, TT350_SPEC)
DEVICE["out_size"] = _PANEL.size + segment_panel.SIZE
DEVICE["notes"] += " C.Fn 主控 tL 默认标准，接收 rL 默认自动，外灯 Lo / od 默认关。长度增加 800 字节，待实机验证。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _PANEL.apply(_base_apply, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _PANEL.verify(_base_verify, patched, key, options)
