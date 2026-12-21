# -*- coding: utf-8 -*-
"""Godox V350S V1.0（闪光灯）—— 独立 C.Fn Cd (密钥/抗重放) + oP (光控开关) + 16 组 + 1/1024 + 1.1/1 补丁模块。

固件格式
--------
* 原版文件：``devices/v350s/firmware/V350S_V1.0.dfu``（46,397 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 46,088 B，加载基址 ``0x08003000``）。
* 保留 ST DfuSe v1.1a 格式，扩展 800 字节并更新长度和 CRC32。升级器兼容性待实机验证。

新增独立 C.Fn 菜单项（不劫持原版 BL 背光）
----------------------------------------
* 原版 ``C.Fn BL``（背光）100% 恢复原版功能；
* 新增 ``C.Fn Cd``（``settings[4] = RAM 0x2000032C``，随原版 EEPROM 自动保存）：
  - ``OF``（0）：恢复原版同步字 ``50024 // (ID + 1)``；
  - ``On``（1）：私有同步字 ``KEY ^ (ID & 0x7F)``（支持 CH + ID 01..99 隔离）；
  - ``Ar``（2）：抗重放模式（12B SPECK-64/128 滚动码 + 32-bit MAC + CC2500 白化 + 8B 前导 + 密钥频偏）。
* 新增 ``C.Fn oP``（``settings[5] = RAM 0x2000032D``，随原版 EEPROM 自动保存）：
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
    "id": "v350s",
    "name": "Godox V350S",
    "kind": "flash",
    "model": "V350S",
    "firmware_version": "V9.1.2",
    "image": "devices/v350s/firmware/V350S_V1.0.dfu",
    "base": 0x08003000,
    "sha256": "a5675da2bc429e725ea012b0ad8ffafbecd4b6fee6859f93e35df64541ca6d0b",
    "out_name": "V350S_V1.0_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "notes": (
        "独立新增 C.Fn Cd 密钥/抗重放开关 (settings[4]=0x2000032C: OF=原版 / On=KEY^ID / Ar=12B SPECK-64/128 抗重放) "
        "与 C.Fn oP 光控屏蔽开关 (settings[5]=0x2000032D)，100% 恢复原版 BL 背光；"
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
    seg_buf=0x20000318,
    seg_set=0x0800DD04,
    digit_draw=0x08009174,
    ht_bl=0x0800955C,
    ht_wr=0x08008830,
    mtbl=0x0800DF3E,
    h22_start=0x08005F98,
    h22_end=0x08006030,
    hw_mp=0x20000076,
    fire_sites=(0x08006234, 0x0800C874),
    mode_addr=0x20000036,
    ui_mp=0x20000060,
    ui_base=0x20000064,
    kd_m=0x08004B36, kd_l=0x08004A40, kd_exit=0x08004E42,
    ku_m=0x08008AF8, ku_l=0x08008A1A, ku_exit=0x08008E08,
    md_base_start=0x08005480, md_base_end=0x080054EE,
    md_slash=0x08005514, md_ev=0x08005576, md_pop=0x080054D0,
    ee_hook=0x0800A89E, ee_next=0x0800A914,
    rx_start=0x0800AC08, tx_start=0x0800ACB8, tx_end=0x0800AD68,
    opt_start=0x00000000, opt_end=0x00000000, opt_good=0x00000000,
    orig_h22=bytes.fromhex(
        "00b500222349030006f0ebff293e413c413a41384136413441324130412e412c"
        "412a41284126412441224120411e411c411a411841164100012026e0022024e0"
        "032022e0042020e005201ee006201ce007201ae0082018e0092016e00a2014e0"
        "0b2012e00c2010e00d200ee00e200ce00f200ae0102008e0112006e0122004e0"
        "132002e0142000e01520087000bd0a7000bd000076000020"
    ),
    orig_fires=(bytes.fromhex("18482c38445a"), bytes.fromhex("20784000345a")),
    orig_kd_m=bytes.fromhex("a173c9b27e5c162e"),
    orig_kd_l=bytes.fromhex("a1737e5c162e"),
    orig_ku_m=bytes.fromhex("a073a67baf5d162f"),
    orig_ku_l=bytes.fromhex("a673af5d162f"),
    orig_md_base=bytes.fromhex("122224213b0007f078fd2b30392e392e392e392c392c392c392a392a392a3928"),
    orig_md_slash=bytes.fromhex("0321012008f0f4fb"),
    orig_md_ev=bytes.fromhex("295d305d8142"),
    orig_ee=bytes.fromhex(
        "7055030002f06afb2b1c191c191c191c191c191c191c191c191c191c191c191c"
        "191c191c191c191c"
    ),
    orig_rx_tx=bytes.fromhex(
        "ff2802d0462801d32a207047432801d3282070473f2801d3262070473c2801d3"
        "24207047392801d322207047352801d320207047322801d31e2070472f2801d3"
        "1c2070472b2801d31a207047282801d318207047252801d316207047212801d3"
        "142070471e2801d3122070471b2801d310207047172801d30e207047142801d3"
        "0c207047112801d30a2070470d2801d3082070470a2801d306207047072801d3"
        "04207047032801d3022070470020704700b516283cd00edc030002f05af9154f"
        "254d254b25492547254525432541253f253d253b250022281ed009dc18380300"
        "02f047f9092412221220121e121c120028280bd004dc24280cd0262804d107e0"
        "2a2801d0ff2800d0462000bd432000bd3f2000bd3c2000bd392000bd352000bd"
        "322000bd2f2000bd2b2000bd282000bd252000bd212000bd1e2000bd1b2000bd"
        "172000bd142000bd112000bd0d2000bd0a2000bd072000bd032000bd002000bd"
    ),
    orig_opt=bytes.fromhex(""),
    orig_md_post_pop=bytes.fromhex(
        "821c914205d103241321002008f0b0fb08e0821e914201d1032403e0001f8142"
        "11d107241521002008f0a2fb1121002008f09efb1121002003f0d2fd0f212046"
        "03f0"
    ),
    ver_maj=0x0800930C,
    ver_min=0x08009314,
    orig_ver_maj=bytes.fromhex("0120"),
    orig_ver_min=bytes.fromhex("0020"),
    dec_wrap=0x080049E2,
    orig_dec_wrap=bytes.fromhex("2276f8bd"),
    inc_wrap=0x080089B4,
    orig_inc_wrap=bytes.fromhex("0329"),
    cfn_disp_entry=0x08003DB0,
    cfn_lastcmp=0x08003DD8,
    orig_cfn_lastcmp=bytes.fromhex("03281dd1"),
    cfn_on_va=0x08003E64,
    cfn_of_va=0x08003EA6,
    cfn_idx_addr=0x20000044,
    cfn_edit_addr=0x20000043,
    cfn_blink_addr=0x20000010,
    ee_loop_addrs=(0x08005002, 0x0800AAB0, 0x0800B7CA),
    orig_ee_loops=(bytes.fromhex("042c"), bytes.fromhex("042b"), bytes.fromhex("042c")),
    orig_tbl_ext=bytes.fromhex("010301"),
    wl_mode_addr=0x20000045,
    act_grp_addr=0x20000047,
    slave_grp_addr=0x20000083,
    s1s2_addr=0x2000004F,
    s1s2_btn=0x0800C016,
    orig_s1s2_btn=bytes.fromhex("002a08d1054a2032d3785b1cdbb2d370022b00d9d170"),
    s1s2_off=3,
    m_off=0x10,
    gr_btn=0x08006532,
    orig_gr_btn=bytes.fromhex("427e0021002a08d0c37e5b1cdbb2c376032b02d9042a02d0c1760174"),
    orig_gr_tail=bytes.fromhex("0122c276fae7"),
    a9_entry=0x0800AD68,
    a9_hook_off=0x0A,
    a9_reg=3,
    orig_a9_hook=bytes.fromhex("33460933"),
    gd_start=0x08009474,
    gr_icon_va=0x08009546,
    orig_gd1=bytes.fromhex(
        "51480078002806d001281bd0022833d003284ed05de00221084604f039fc0221"
        "002004f035fc0021084604f031fc0021022004f02dfc0021032004f029fc0221"
        "032044e00121032004f022fc0221084604f01efc0221002004f01afc00210846"
        "04f016fc0021022004f012fc0021012004f00efc02211ae00121032004f008fc"
        "0221084604f004fc0221002004f000fc0121002000e0"
    ),
    orig_gd2=bytes.fromhex(
        "04f0fafb0221012004f0f6fb0121022004f0f2fb012101200de00121032004f0"
        "ebfb0121002004f0e7fb0021084604f0e3fb0021022004f0dffb"
    ),
    send_a9=0x0800A4B8,
    orig_kdl_cave=bytes.fromhex(
        "35d00edc330008f095fa1548b146b144b142b140b13cb13ab138b1b8b136b134"
        "b100222e17d009dc"
    ),
    default_handler=0x080030E7,
    font_p_va=0x0800DF3B,
    font_r_va=0x0800DF3C,
    ee_save_va=0x0800B64C,
    ee_save_end=0x0800B926,
    ee_save_extra_bne=False,
    ee_rd_va=0x080059EC,
    ee_wr_va=0x080059F8,
    ee_save_entries=(
        (0x02, 0x036), (0x03, 0x037), (0x22, 0x038), (0x04, 0x060), (0x05, 0x061), (0x06,
        0x062), (0x07, 0x063), (0x08, 0x064), (0x09, 0x065), (0x0A, 0x066), (0x0B, 0x067),
        (0x0C, 0x068), (0x0D, 0x069), (0x0E, 0x06A), (0x0F, 0x06B), (0x10, 0x02C), (0x11,
        0x02D), (0x12, 0x03F), (0x13, 0x328), (0x14, 0x329), (0x15, 0x32A), (0x16, 0x32B),
        (0x17, 0x32C), (0x18, 0x32D), (0x19, 0x32E), (0x1C, 0x045), (0x1D, 0x082), (0x1E,
        0x046), (0x1F, 0x047), (0x31, 0x04F), (0x24, 0x04E), (0x2D, 0x070), (0x2E, 0x071),
        (0x2F, 0x072), (0x30, 0x073), (0x25, 0x05C), (0x26, 0x05D), (0x27, 0x05E), (0x28,
        0x05F), (0x29, 0x06C), (0x2A, 0x06D), (0x2B, 0x06E), (0x2C, 0x06F),
    ),
    orig_ee_save_head=bytes.fromhex(
        "7ed1002101700220faf7caf9b4490978884202d00220faf7c9f90320faf7c0f9"
        "b0490978884202d00320faf7bff92220faf7b6f9ac490978884202d02220faf7"
        "b5f90420faf7acf9a84c2178884202d00420faf7abf90520faf7a2f961788842"
        "02d00520faf7a2f90620faf799f9a178884202d00620faf799f90720faf790f9"
        "e178884202d00720faf790f90820faf787f9974c2178884202d00820faf786f9"
        "0920faf77df96178884202d00920faf77df90a20faf774f9a178884202d00a20"
        "faf774f90b20faf76bf9e178"
    ),
    orig_ee_save_tail28=bytes.fromhex("02d02b20faf773f82c20faf76af8e178884202d02c20faf76af870bd"),
)

AR_SPEC = fam.Cc2500ArSpec(
    role="trx",
    ar_ram=0x20000FA0,
    cc_init_va=0x0800D8BA,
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
    set_ch_va=0x0800BED4,
    orig_set_ch=bytes.fromhex(
        "10b504460d48015d0d2001f008fe0b482030015d0e2001f002fe08484030015d"
        "0f2001f0fcfd142001f0c8fc332001f055fe7d20c00001f0c1fc10bd"
    ),
    freq_tbl_va=0x0800E22A,
    spi_wr_va=0x0800DBC8,
    spi_rd_va=0x0800DB84,
    orig_write_reg=bytes.fromhex("13b5012201a900f066f81cbd"),
    cave2_va=0x0800B718,
    orig_cave2=bytes.fromhex(
        "884202d00b20faf76bf90c20faf762f9854c2178884202d00c20faf761f90d20"
        "faf758f96178884202d00d20faf758f90e2000e0eae0faf74df9a178884202d0"
        "0e20faf74df90f20faf744f9e178884202d00e20faf744f91020faf73bf97349"
        "0978884202d01020faf73af91120faf731f96f490978884202d01120faf730f9"
        "1220faf727f96b490978884202d01220faf726f9684d00242246133290b2faf7"
        "19f9295d884202d090b2faf719f9641ca4b2042cf0d31c20faf70cf95f490978"
        "884202d01c20faf70bf91d20faf702f95b490978884202d01d20faf701f91e20"
        "faf7f8f857490978884202d01e20faf7f7f81f20faf7eef853490978884202d0"
        "1f20faf7edf83120faf7e4f84f490978884202d03120faf7e3f82420faf7daf8"
        "4b490978884202d02420faf7d9f82d20faf7d0f8474c2178884202d02d20faf7"
        "cff82e20faf7c6f86178884202d02e20faf7c6f82f20faf7bdf8a178884202d0"
        "2f20faf7bdf83020faf7b4f8e178884202d03020faf7b4f82520faf7abf8364c"
        "2178884202d02520faf7aaf82620faf7a1f86178884202d02620faf7a1f82720"
        "faf798f8a178884202d02720faf798f82820faf78ff8e178884202d02820faf7"
        "8ff82920faf786f8244c2178884202d02920faf785f82a20faf77cf861788842"
        "02d02a20faf77cf82b20faf773f8a1788842"
    ),
    rx_fifo_va=0x0800DA60,
    tx_fifo_va=0x0800DAE4,
    arm_1a_va=0x00000000,
)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=46397,
    payload_size=46088,
    payload_sha256="a59986a0536bd46241e9c7fcbcb72eda53110b8105f3fd864a3acb4c7c019144",
    sync_fn=0x0800BF14,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f7f7e8f80446010a042001f0e4fde1b2052001f0e0fd1420"
        "01f0acfc332001f039fe7d20c00001f0a5fc10bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800DAF2,
    write_cmd=0x0800DBB0,
    delay_us=0x0800D890,
    settings_base=0x20000328,
    id_idx=3,
    flag_idx=4,
    flag_on_value=1,
    flag_label="C.Fn Cd (独立密钥/抗重放)",
    refresh=fam.GateBloSpec(
        dec_addr=0x080049CA,
        dec_orig=bytes.fromhex("032a02d1"),
        dec_patched=bytes.fromhex("032a02d3"),
        dec_item_reg=2,
        dec_base_reg=1,
        inc_addr=0x080089A0,
        inc_orig=bytes.fromhex("032802d1"),
        inc_patched=bytes.fromhex("032802d3"),
        inc_item_reg=0,
        inc_base_reg=1,
    ),
    reader_masks=(),
    cfn_max_table_addr=0x0800E1A2,
    cfn_max_table=bytes.fromhex("01010263"),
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
