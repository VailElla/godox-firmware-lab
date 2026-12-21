# -*- coding: utf-8 -*-
"""Godox V350O V1.0（闪光灯）—— 独立 C.Fn Cd (密钥/抗重放) + oP (光控开关) + 16 组 + 1/1024 + 1.1/1 补丁模块。

固件格式
--------
* 原版文件：``devices/v350o/firmware/V350O_V1.0.dfu``（46,681 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 46,372 B，加载基址 ``0x08003000``）。
* 保留 ST DfuSe v1.1a 格式，扩展 800 字节并更新长度和 CRC32。升级器兼容性待实机验证。

新增独立 C.Fn 菜单项（不劫持原版 BL 背光）
----------------------------------------
* 原版 ``C.Fn BL``（背光）100% 恢复原版功能；
* 新增 ``C.Fn Cd``（``settings[5] = RAM 0x20000311``，随原版 EEPROM 自动保存）：
  - ``OF``（0）：恢复原版同步字 ``50024 // (ID + 1)``；
  - ``On``（1）：私有同步字 ``KEY ^ (ID & 0x7F)``（支持 CH + ID 01..99 隔离）；
  - ``Ar``（2）：抗重放模式（12B SPECK-64/128 滚动码 + 32-bit MAC + CC2500 白化 + 8B 前导 + 密钥频偏）。
* 新增 ``C.Fn oP``（``settings[6] = RAM 0x20000312``，随原版 EEPROM 自动保存）：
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
    "id": "v350o",
    "name": "Godox V350O",
    "kind": "flash",
    "model": "V350O",
    "firmware_version": "V9.1.2",
    "image": "devices/v350o/firmware/V350O_V1.0.dfu",
    "base": 0x08003000,
    "sha256": "a44e8836e4342a5da915be4fe215c24fb67f23aac42372b62626134af7c7d383",
    "out_name": "V350O_V1.0_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "notes": (
        "独立新增 C.Fn Cd 密钥/抗重放开关 (settings[5]=0x20000311: OF=原版 / On=KEY^ID / Ar=12B SPECK-64/128 抗重放) "
        "与 C.Fn oP 光控屏蔽开关 (settings[6]=0x20000312)，100% 恢复原版 BL 背光；"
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
    seg_buf=0x200002FC,
    seg_set=0x0800DDDC,
    digit_draw=0x080092A4,
    ht_bl=0x0800968C,
    ht_wr=0x08008954,
    mtbl=0x0800E048,
    h22_start=0x08005FC8,
    h22_end=0x08006060,
    hw_mp=0x2000007F,
    fire_sites=(0x08006236, 0x0800CD68),
    mode_addr=0x2000003E,
    ui_mp=0x20000068,
    ui_base=0x2000006C,
    kd_m=0x08004A30, kd_l=0x0800493A, kd_exit=0x08004D42,
    ku_m=0x08008C24, ku_l=0x08008B46, ku_exit=0x08008F34,
    md_base_start=0x080053D4, md_base_end=0x08005442,
    md_slash=0x08005468, md_ev=0x080054CA, md_pop=0x08005424,
    ee_hook=0x0800AA0A, ee_next=0x0800AA80,
    rx_start=0x0800ACF0, tx_start=0x0800ADA0, tx_end=0x0800AE50,
    opt_start=0x00000000, opt_end=0x00000000, opt_good=0x00000000,
    orig_h22=bytes.fromhex(
        "00b500222349030007f005fa293e413c413a41384136413441324130412e412c"
        "412a41284126412441224120411e411c411a411841164100012026e0022024e0"
        "032022e0042020e005201ee006201ce007201ae0082018e0092016e00a2014e0"
        "0b2012e00c2010e00d200ee00e200ce00f200ae0102008e0112006e0122004e0"
        "132002e0142000e01520087000bd0a7000bd00007f000020"
    ),
    orig_fires=(bytes.fromhex("17482c38445a"), bytes.fromhex("20784000345a")),
    orig_kd_m=bytes.fromhex("a173c9b27e5c162e"),
    orig_kd_l=bytes.fromhex("a1737e5c162e"),
    orig_ku_m=bytes.fromhex("a073a67baf5d162f"),
    orig_ku_l=bytes.fromhex("a673af5d162f"),
    orig_md_base=bytes.fromhex("122224213b0008f000f82b30392e392e392e392c392c392c392a392a392a3928"),
    orig_md_slash=bytes.fromhex("0321012008f0b6fc"),
    orig_md_ev=bytes.fromhex("295d305d8142"),
    orig_ee=bytes.fromhex(
        "7055030002f0e6fc2b1c191c191c191c191c191c191c191c191c191c191c191c"
        "191c191c191c191c"
    ),
    orig_rx_tx=bytes.fromhex(
        "ff2802d0462801d32a207047432801d3282070473f2801d3262070473c2801d3"
        "24207047392801d322207047352801d320207047322801d31e2070472f2801d3"
        "1c2070472b2801d31a207047282801d318207047252801d316207047212801d3"
        "142070471e2801d3122070471b2801d310207047172801d30e207047142801d3"
        "0c207047112801d30a2070470d2801d3082070470a2801d306207047072801d3"
        "04207047032801d3022070470020704700b516283cd00edc030002f018fb154f"
        "254d254b25492547254525432541253f253d253b250022281ed009dc18380300"
        "02f005fb092412221220121e121c120028280bd004dc24280cd0262804d107e0"
        "2a2801d0ff2800d0462000bd432000bd3f2000bd3c2000bd392000bd352000bd"
        "322000bd2f2000bd2b2000bd282000bd252000bd212000bd1e2000bd1b2000bd"
        "172000bd142000bd112000bd0d2000bd0a2000bd072000bd032000bd002000bd"
    ),
    orig_opt=bytes.fromhex(""),
    orig_md_post_pop=bytes.fromhex(
        "821c914205d103241321002008f072fc08e0821e914201d1032403e0001f8142"
        "11d107241521002008f064fc1121002008f060fc1121002003f0c0fe0f212046"
        "03f0"
    ),
    ver_maj=0x0800943C,
    ver_min=0x08009444,
    orig_ver_maj=bytes.fromhex("0120"),
    orig_ver_min=bytes.fromhex("0020"),
    dec_wrap=0x080048D8,
    orig_dec_wrap=bytes.fromhex("0420"),
    inc_wrap=0x08008AD8,
    orig_inc_wrap=bytes.fromhex("0429"),
    cfn_disp_entry=0x08003ED0,
    cfn_lastcmp=0x08003F00,
    orig_cfn_lastcmp=bytes.fromhex("04281fd1"),
    cfn_on_va=0x08003F90,
    cfn_of_va=0x08003FF2,
    cfn_idx_addr=0x2000004C,
    cfn_edit_addr=0x2000004B,
    cfn_blink_addr=0x20000018,
    ee_loop_addrs=(0x08004F02, 0x0800AC1C, 0x0800B5E8),
    orig_ee_loops=(bytes.fromhex("052c"), bytes.fromhex("052b"), bytes.fromhex("052c")),
    orig_tbl_ext=bytes.fromhex("030101"),
    wl_mode_addr=0x2000004D,
    act_grp_addr=0x2000004F,
    slave_grp_addr=0x2000008C,
    s1s2_addr=0x20000057,
    s1s2_btn=0x0800BCD6,
    orig_s1s2_btn=bytes.fromhex("002a08d1054a2032d3785b1cdbb2d370022b00d9d170"),
    s1s2_off=3,
    m_off=0x10,
    gr_btn=0x0800655A,
    orig_gr_btn=bytes.fromhex("427e0021002a08d0c37e5b1cdbb2c376032b02d9042a02d0c1760174"),
    orig_gr_tail=bytes.fromhex("0122c276fae7"),
    a9_entry=0x0800AE50,
    a9_hook_off=0x0A,
    a9_reg=3,
    orig_a9_hook=bytes.fromhex("33460933"),
    gd_start=0x080095A4,
    gr_icon_va=0x08009676,
    orig_gd1=bytes.fromhex(
        "51480078002806d001281bd0022833d003284ed05de00221084604f00dfc0221"
        "002004f009fc0021084604f005fc0021022004f001fc0021032004f0fdfb0221"
        "032044e00121032004f0f6fb0221084604f0f2fb0221002004f0eefb00210846"
        "04f0eafb0021022004f0e6fb0021012004f0e2fb02211ae00121032004f0dcfb"
        "0221084604f0d8fb0221002004f0d4fb0121002000e0"
    ),
    orig_gd2=bytes.fromhex(
        "04f0cefb0221012004f0cafb0121022004f0c6fb012101200de00121032004f0"
        "bffb0121002004f0bbfb0021084604f0b7fb0021022004f0b3fb"
    ),
    send_a9=0x0800A5E4,
    orig_kdl_cave=bytes.fromhex(
        "35d00edc330008f04afd1548b146b144b142b140b13eb13ab138b1b8b136b134"
        "b100222e17d009dc"
    ),
    default_handler=0x080030E7,
    font_p_va=0x00000000,
    font_r_va=0x0800E045,
    ee_save_va=0x0800B464,
    ee_save_end=0x0800B744,
    ee_save_extra_bne=True,
    ee_rd_va=0x0800594C,
    ee_wr_va=0x08005958,
    ee_save_entries=(
        (0x02, 0x03E), (0x03, 0x03F), (0x22, 0x040), (0x04, 0x068), (0x05, 0x069), (0x06,
        0x06A), (0x07, 0x06B), (0x08, 0x06C), (0x09, 0x06D), (0x0A, 0x06E), (0x0B, 0x06F),
        (0x0C, 0x070), (0x0D, 0x071), (0x0E, 0x072), (0x0F, 0x073), (0x10, 0x034), (0x11,
        0x035), (0x12, 0x047), (0x13, 0x30C), (0x14, 0x30D), (0x15, 0x30E), (0x16, 0x30F),
        (0x17, 0x310), (0x18, 0x311), (0x19, 0x312), (0x1A, 0x313), (0x1C, 0x04D), (0x1D,
        0x08B), (0x1E, 0x04E), (0x1F, 0x04F), (0x31, 0x057), (0x24, 0x056), (0x2D, 0x078),
        (0x2E, 0x079), (0x2F, 0x07A), (0x30, 0x07B), (0x25, 0x064), (0x26, 0x065), (0x27,
        0x066), (0x28, 0x067), (0x29, 0x074), (0x2A, 0x075), (0x2B, 0x076), (0x2C, 0x077),
    ),
    orig_ee_save_head=bytes.fromhex(
        "7ed1b849097800297ad101700220faf76bfab5490978884202d00220faf76afa"
        "0320faf761fab1490978884202d00320faf760fa2220faf757faad4909788842"
        "02d02220faf756fa0420faf74dfaa94c2178884202d00420faf74cfa0520faf7"
        "43fa6178884202d00520faf743fa0620faf73afaa178884202d00620faf73afa"
        "0720faf731fae178884202d00720faf731fa0820faf728fa974c2178884202d0"
        "0820faf727fa0920faf71efa6178884202d00920faf71efa0a20faf715faa178"
        "884202d00a20faf715fa0b20"
    ),
    orig_ee_save_tail28=bytes.fromhex("02d02b20faf714f92c20faf70bf9e178884202d02c20faf70bf970bd"),
)

AR_SPEC = fam.Cc2500ArSpec(
    role="trx",
    ar_ram=0x20000FA0,
    cc_init_va=0x0800D966,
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
    set_ch_va=0x0800BBF4,
    orig_set_ch=bytes.fromhex(
        "10b504460d48015d0d2001f0ceff0b482030015d0e2001f0c8ff08484030015d"
        "0f2001f0c2ff142001f08efe332002f01bf87d20c00001f087fe10bd"
    ),
    freq_tbl_va=0x0800E334,
    spi_wr_va=0x0800DC74,
    spi_rd_va=0x0800DC30,
    orig_write_reg=bytes.fromhex("13b5012201a900f066f81cbd"),
    cave2_va=0x0800B530,
    orig_cave2=bytes.fromhex(
        "faf70cfae178884202d00b20faf70cfa0c20faf703fa864c2178884202d00c20"
        "faf702fa0d20faf7f9f96178884204d00d2000e0ede0faf7f7f90e20faf7eef9"
        "a178884202d00e20faf7eef90f20faf7e5f9e178884202d00e20faf7e5f91020"
        "faf7dcf973490978884202d01020faf7dbf91120faf7d2f96f490978884202d0"
        "1120faf7d1f91220faf7c8f96b490978884202d01220faf7c7f9694d00242246"
        "133290b2faf7baf9295d884202d090b2faf7baf9641ca4b2052cf0d31c20faf7"
        "adf960490978884202d01c20faf7acf91d20faf7a3f95c490978884202d01d20"
        "faf7a2f91e20faf799f958490978884202d01e20faf798f91f20faf78ff95449"
        "0978884202d01f20faf78ef93120faf785f950490978884202d03120faf784f9"
        "2420faf77bf94c490978884202d02420faf77af92d20faf771f9484c21788842"
        "02d02d20faf770f92e20faf767f96178884202d02e20faf767f92f20faf75ef9"
        "a178884202d02f20faf75ef93020faf755f9e178884202d03020faf755f92520"
        "faf74cf9364c2178884202d02520faf74bf92620faf742f96178884202d02620"
        "faf742f92720faf739f9a178884202d02720faf739f92820faf730f9e1788842"
        "02d02820faf730f92920faf727f9254c2178884202d02920faf726f92a20faf7"
        "1df96178884202d02a20faf71df92b20faf714f9a1788842"
    ),
    rx_fifo_va=0x0800DB0C,
    tx_fifo_va=0x0800DB90,
    arm_1a_va=0x0800AF4A,
)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=46681,
    payload_size=46372,
    payload_sha256="58a48fdbe68e44128050b7243c75e74bb8ee83f3885f0f17246002c2eb4f4431",
    sync_fn=0x0800BC34,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f7f758fa0446010a042001f0aaffe1b2052001f0a6ff1420"
        "01f072fe332001f0ffff7d20c00001f06bfe10bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800DB9E,
    write_cmd=0x0800DC5C,
    delay_us=0x0800D93C,
    settings_base=0x2000030C,
    id_idx=4,
    flag_idx=5,
    flag_on_value=1,
    flag_label="C.Fn Cd (独立密钥/抗重放)",
    refresh=fam.GateBloSpec(
        dec_addr=0x080048B8,
        dec_orig=bytes.fromhex("042a02d1"),
        dec_patched=bytes.fromhex("042a02d3"),
        dec_item_reg=2,
        dec_base_reg=0,
        inc_addr=0x08008AC4,
        inc_orig=bytes.fromhex("042802d1"),
        inc_patched=bytes.fromhex("042802d3"),
        inc_item_reg=0,
        inc_base_reg=2,
    ),
    reader_masks=(),
    cfn_max_table_addr=0x0800E2AC,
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
