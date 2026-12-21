# -*- coding: utf-8 -*-
"""Godox TT350S V1.8（闪光灯）—— 独立 C.Fn Cd (密钥/抗重放) + oP (光控开关) + 16 组 + 1/1024 + 1.1/1 补丁模块。

固件格式
--------
* 原版文件：``devices/tt350s/firmware/TT350S_V1.8.dfu``（46,181 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 45,872 B，加载基址 ``0x08003000``）。
* 保留 ST DfuSe v1.1a 格式，扩展 800 字节并更新长度和 CRC32。升级器兼容性待实机验证。

新增独立 C.Fn 菜单项（不劫持原版 BL 背光）
----------------------------------------
* 原版 ``C.Fn BL``（背光）100% 恢复原版功能；
* 新增 ``C.Fn Cd``（``settings[4] = RAM 0x20000320``，随原版 EEPROM 自动保存）：
  - ``OF``（0）：恢复原版同步字 ``50024 // (ID + 1)``；
  - ``On``（1）：私有同步字 ``KEY ^ (ID & 0x7F)``（支持 CH + ID 01..99 隔离）；
  - ``Ar``（2）：抗重放模式（12B SPECK-64/128 滚动码 + 32-bit MAC + CC2500 白化 + 8B 前导 + 密钥频偏）。
* 新增 ``C.Fn oP``（``settings[5] = RAM 0x20000321``，随原版 EEPROM 自动保存）：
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
    "id": "tt350s",
    "name": "Godox TT350S",
    "kind": "flash",
    "model": "TT350S",
    "firmware_version": "V9.1.2",
    "image": "devices/tt350s/firmware/TT350S_V1.8.dfu",
    "base": 0x08003000,
    "sha256": "961bb38e6231d5ec9d38ea9bc30af29b4432f07b15fd4c9046a4fffe03d44316",
    "out_name": "TT350S_V1.8_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "notes": (
        "独立新增 C.Fn Cd 密钥/抗重放开关 (settings[4]=0x20000320: OF=原版 / On=KEY^ID / Ar=12B SPECK-64/128 抗重放) "
        "与 C.Fn oP 光控屏蔽开关 (settings[5]=0x20000321)，100% 恢复原版 BL 背光；"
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
    seg_buf=0x2000030C,
    seg_set=0x0800DB34,
    digit_draw=0x08009080,
    ht_bl=0x08009434,
    ht_wr=0x08008778,
    mtbl=0x0800DD84,
    h22_start=0x08005EFC,
    h22_end=0x08005F94,
    hw_mp=0x2000007C,
    fire_sites=(0x08006198, 0x0800C68C),
    mode_addr=0x2000003C,
    ui_mp=0x20000066,
    ui_base=0x2000006A,
    kd_m=0x08004A7E, kd_l=0x08004988, kd_exit=0x08004D8A,
    ku_m=0x08008A40, ku_l=0x08008962, ku_exit=0x08008D50,
    md_base_start=0x080053C8, md_base_end=0x08005436,
    md_slash=0x0800545C, md_ev=0x080054BE, md_pop=0x08005418,
    ee_hook=0x0800A6DA, ee_next=0x0800A750,
    rx_start=0x0800AA4C, tx_start=0x0800AAFC, tx_end=0x0800ABAC,
    opt_start=0x00000000, opt_end=0x00000000, opt_good=0x00000000,
    orig_h22=bytes.fromhex(
        "00b500222349030006f051ff293e413c413a41384136413441324130412e412c"
        "412a41284126412441224120411e411c411a411841164100012026e0022024e0"
        "032022e0042020e005201ee006201ce007201ae0082018e0092016e00a2014e0"
        "0b2012e00c2010e00d200ee00e200ce00f200ae0102008e0112006e0122004e0"
        "132002e0142000e01520087000bd0a7000bd00007c000020"
    ),
    orig_fires=(bytes.fromhex("18482c38445a"), bytes.fromhex("20784000345a")),
    orig_kd_m=bytes.fromhex("a173c9b27e5c162e"),
    orig_kd_l=bytes.fromhex("a1737e5c162e"),
    orig_ku_m=bytes.fromhex("a073a67baf5d162f"),
    orig_ku_l=bytes.fromhex("a673af5d162f"),
    orig_md_base=bytes.fromhex("122224213b0007f0ecfc2b30392e392e392e392c392c392c392a392a392a3928"),
    orig_md_slash=bytes.fromhex("0321012008f068fb"),
    orig_md_ev=bytes.fromhex("295d305d8142"),
    orig_ee=bytes.fromhex(
        "7055030002f064fb2b1c191c191c191c191c191c191c191c191c191c191c191c"
        "191c191c191c191c"
    ),
    orig_rx_tx=bytes.fromhex(
        "ff2802d0462801d32a207047432801d3282070473f2801d3262070473c2801d3"
        "24207047392801d322207047352801d320207047322801d31e2070472f2801d3"
        "1c2070472b2801d31a207047282801d318207047252801d316207047212801d3"
        "142070471e2801d3122070471b2801d310207047172801d30e207047142801d3"
        "0c207047112801d30a2070470d2801d3082070470a2801d306207047072801d3"
        "04207047032801d3022070470020704700b516283cd00edc030002f050f9154f"
        "254d254b25492547254525432541253f253d253b250022281ed009dc18380300"
        "02f03df9092412221220121e121c120028280bd004dc24280cd0262804d107e0"
        "2a2801d0ff2800d0462000bd432000bd3f2000bd3c2000bd392000bd352000bd"
        "322000bd2f2000bd2b2000bd282000bd252000bd212000bd1e2000bd1b2000bd"
        "172000bd142000bd112000bd0d2000bd0a2000bd072000bd032000bd002000bd"
    ),
    orig_opt=bytes.fromhex(""),
    orig_md_post_pop=bytes.fromhex(
        "821c914205d103241321002008f024fb08e0821e914201d1032403e0001f8142"
        "11d107241521002008f016fb1121002008f012fb1121002003f0b4fd0f212046"
        "03f0"
    ),
    ver_maj=0x08009218,
    ver_min=0x08009220,
    orig_ver_maj=bytes.fromhex("0120"),
    orig_ver_min=bytes.fromhex("0820"),
    dec_wrap=0x0800492A,
    orig_dec_wrap=bytes.fromhex("2276f8bd"),
    inc_wrap=0x080088FC,
    orig_inc_wrap=bytes.fromhex("0329"),
    cfn_disp_entry=0x08003CD0,
    cfn_lastcmp=0x08003CF8,
    orig_cfn_lastcmp=bytes.fromhex("03281dd1"),
    cfn_on_va=0x08003D84,
    cfn_of_va=0x08003DC6,
    cfn_idx_addr=0x2000004A,
    cfn_edit_addr=0x20000049,
    cfn_blink_addr=0x20000009,
    ee_loop_addrs=(0x08004F4A, 0x0800A8EC, 0x0800B612),
    orig_ee_loops=(bytes.fromhex("042c"), bytes.fromhex("042b"), bytes.fromhex("042c")),
    orig_tbl_ext=bytes.fromhex("010301"),
    wl_mode_addr=0x2000004B,
    act_grp_addr=0x2000004D,
    slave_grp_addr=0x20000089,
    s1s2_addr=0x20000055,
    s1s2_btn=0x0800BE5E,
    orig_s1s2_btn=bytes.fromhex("002a08d1054a2032d3785b1cdbb2d370022b00d9d170"),
    s1s2_off=3,
    m_off=0x10,
    gr_btn=0x08006496,
    orig_gr_btn=bytes.fromhex("427e0021002a08d0c37e5b1cdbb2c376032b02d9042a02d0c1760174"),
    orig_gr_tail=bytes.fromhex("0122c276fae7"),
    a9_entry=0x0800ABAC,
    a9_hook_off=0x0A,
    a9_reg=3,
    orig_a9_hook=bytes.fromhex("33460933"),
    gd_start=0x0800934C,
    gr_icon_va=0x0800941E,
    orig_gd1=bytes.fromhex(
        "50480078002806d001281bd0022833d003284ed05de00221084604f0e5fb0221"
        "002004f0e1fb0021084604f0ddfb0021022004f0d9fb0021032004f0d5fb0221"
        "032044e00121032004f0cefb0221084604f0cafb0221002004f0c6fb00210846"
        "04f0c2fb0021022004f0befb0021012004f0bafb02211ae00121032004f0b4fb"
        "0221084604f0b0fb0221002004f0acfb0121002000e0"
    ),
    orig_gd2=bytes.fromhex(
        "04f0a6fb0221012004f0a2fb0121022004f09efb012101200de00121032004f0"
        "97fb0121002004f093fb0021084604f08ffb0021022004f08bfb"
    ),
    send_a9=0x0800A290,
    orig_kdl_cave=bytes.fromhex(
        "35d00edc330008f009fa1548b146b144b142b140b13cb13ab138b1b8b136b134"
        "b100222e17d009dc"
    ),
    default_handler=0x080030E7,
    font_p_va=0x0800DD80,
    font_r_va=0x0800DD81,
    ee_save_va=0x0800B494,
    ee_save_end=0x0800B76E,
    ee_save_extra_bne=False,
    ee_rd_va=0x08005944,
    ee_wr_va=0x08005950,
    ee_save_entries=(
        (0x02, 0x03C), (0x03, 0x03D), (0x22, 0x03E), (0x04, 0x066), (0x05, 0x067), (0x06,
        0x068), (0x07, 0x069), (0x08, 0x06A), (0x09, 0x06B), (0x0A, 0x06C), (0x0B, 0x06D),
        (0x0C, 0x06E), (0x0D, 0x06F), (0x0E, 0x070), (0x0F, 0x071), (0x10, 0x032), (0x11,
        0x033), (0x12, 0x045), (0x13, 0x31C), (0x14, 0x31D), (0x15, 0x31E), (0x16, 0x31F),
        (0x17, 0x320), (0x18, 0x321), (0x19, 0x322), (0x1C, 0x04B), (0x1D, 0x088), (0x1E,
        0x04C), (0x1F, 0x04D), (0x31, 0x055), (0x24, 0x054), (0x2D, 0x076), (0x2E, 0x077),
        (0x2F, 0x078), (0x30, 0x079), (0x25, 0x062), (0x26, 0x063), (0x27, 0x064), (0x28,
        0x065), (0x29, 0x072), (0x2A, 0x073), (0x2B, 0x074), (0x2C, 0x075),
    ),
    orig_ee_save_head=bytes.fromhex(
        "7ed1002101700220faf752fab4490978884202d00220faf751fa0320faf748fa"
        "b0490978884202d00320faf747fa2220faf73efaac490978884202d02220faf7"
        "3dfa0420faf734faa84c2178884202d00420faf733fa0520faf72afa61788842"
        "02d00520faf72afa0620faf721faa178884202d00620faf721fa0720faf718fa"
        "e178884202d00720faf718fa0820faf70ffa974c2178884202d00820faf70efa"
        "0920faf705fa6178884202d00920faf705fa0a20faf7fcf9a178884202d00a20"
        "faf7fcf90b20faf7f3f9e178"
    ),
    orig_ee_save_tail28=bytes.fromhex("02d02b20faf7fbf82c20faf7f2f8e178884202d02c20faf7f2f870bd"),
)

AR_SPEC = fam.Cc2500ArSpec(
    role="trx",
    ar_ram=0x20000FA0,
    cc_init_va=0x0800D6EA,
    orig_cc_init=bytes.fromhex(
        "2921002000f01cf92e21012000f018f90621022000f014f90121032000f010f9"
        "c321042000f00cf96821052000f008f90421062000f004f90021072000f000f9"
        "0021082000f0fcf80021092000f0f8f800210a2000f0f4f807210b2000f0f0f8"
        "00210c2000f0ecf85c210d2000f0e8f8ce210e2000f0e4f8c4210f2000f0e0f8"
        "1d21102000f0dcf83b21112000f0d8f87321122000f0d4f82221132000f0d0f8"
        "f821142000f0ccf80021152000f0c8f80721162000f0c4f83021172000f0c0f8"
        "0821182000f0bcf81d21192000f0b8f81c211a2000f0b4f8c7211b2000f0b0f8"
        "00211c2000f0acf8b2211d2000f0a8f887211f2000f0a4f86b211e2000f0a0f8"
        "f821202000f09cf8b621212000f098f81021222000f094f8ea21232000f090f8"
        "0a21242000f08cf80021252000f088f81121262000f084f84121272000f080f8"
        "0021282000f07cf85921292000f078f87f212a2000f074f83f212b2000f070f8"
        "88212c2000f06cf831212d2000f068f80b212e2000f064f8"
    ),
    set_ch_va=0x0800BD1C,
    orig_set_ch=bytes.fromhex(
        "10b504460d48015d0d2001f000fe0b482030015d0e2001f0fafd08484030015d"
        "0f2001f0f4fd142001f0bcfc332001f047fe7d20c00001f0b5fc10bd"
    ),
    freq_tbl_va=0x0800E070,
    spi_wr_va=0x0800D9F4,
    spi_rd_va=0x0800D9B0,
    orig_write_reg=bytes.fromhex("13b5012201a900f060f81cbd"),
    cave2_va=0x0800B560,
    orig_cave2=bytes.fromhex(
        "884202d00b20faf7f3f90c20faf7eaf9854c2178884202d00c20faf7e9f90d20"
        "faf7e0f96178884202d00d20faf7e0f90e2000e0eae0faf7d5f9a178884202d0"
        "0e20faf7d5f90f20faf7ccf9e178884202d00e20faf7ccf91020faf7c3f97349"
        "0978884202d01020faf7c2f91120faf7b9f96f490978884202d01120faf7b8f9"
        "1220faf7aff96b490978884202d01220faf7aef9684d00242246133290b2faf7"
        "a1f9295d884202d090b2faf7a1f9641ca4b2042cf0d31c20faf794f95f490978"
        "884202d01c20faf793f91d20faf78af95b490978884202d01d20faf789f91e20"
        "faf780f957490978884202d01e20faf77ff91f20faf776f953490978884202d0"
        "1f20faf775f93120faf76cf94f490978884202d03120faf76bf92420faf762f9"
        "4b490978884202d02420faf761f92d20faf758f9474c2178884202d02d20faf7"
        "57f92e20faf74ef96178884202d02e20faf74ef92f20faf745f9a178884202d0"
        "2f20faf745f93020faf73cf9e178884202d03020faf73cf92520faf733f9364c"
        "2178884202d02520faf732f92620faf729f96178884202d02620faf729f92720"
        "faf720f9a178884202d02720faf720f92820faf717f9e178884202d02820faf7"
        "17f92920faf70ef9244c2178884202d02920faf70df92a20faf704f961788842"
        "02d02a20faf704f92b20faf7fbf8a1788842"
    ),
    rx_fifo_va=0x0800D890,
    tx_fifo_va=0x0800D91C,
    arm_1a_va=0x00000000,
)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=46181,
    payload_size=45872,
    payload_sha256="d0b106193c6ccab28c8bf55754c780c8255561b8fd3f59e82b3d2b1dfda01713",
    sync_fn=0x0800BD5C,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f7f7c4f90446010a042001f0dcfde1b2052001f0d8fd1420"
        "01f0a0fc332001f02bfe7d20c00001f099fc10bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800D92A,
    write_cmd=0x0800D9DC,
    delay_us=0x0800D6C0,
    settings_base=0x2000031C,
    id_idx=3,
    flag_idx=4,
    flag_on_value=1,
    flag_label="C.Fn Cd (独立密钥/抗重放)",
    refresh=fam.GateBloSpec(
        dec_addr=0x08004912,
        dec_orig=bytes.fromhex("032a02d1"),
        dec_patched=bytes.fromhex("032a02d3"),
        dec_item_reg=2,
        dec_base_reg=1,
        inc_addr=0x080088E8,
        inc_orig=bytes.fromhex("032802d1"),
        inc_patched=bytes.fromhex("032802d3"),
        inc_item_reg=0,
        inc_base_reg=1,
    ),
    reader_masks=(),
    cfn_max_table_addr=0x0800DFE8,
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
