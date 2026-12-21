# -*- coding: utf-8 -*-
"""Godox TT350N V1.4（闪光灯）—— 独立 C.Fn Cd (密钥/抗重放) + oP (光控开关) + 16 组 + 1/1024 + 1.1/1 补丁模块。

固件格式
--------
* 原版文件：``devices/tt350n/firmware/TT350N V1.4.dfu``（44,497 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 44,188 B，加载基址 ``0x08003000``）。
* 保留 ST DfuSe v1.1a 格式，扩展 800 字节并更新长度和 CRC32。升级器兼容性待实机验证。

新增独立 C.Fn 菜单项（不劫持原版 BL 背光）
----------------------------------------
* 原版 ``C.Fn BL``（背光）100% 恢复原版功能；
* 新增 ``C.Fn Cd``（``settings[4] = RAM 0x2000042C``，随原版 EEPROM 自动保存）：
  - ``OF``（0）：恢复原版同步字 ``50024 // (ID + 1)``；
  - ``On``（1）：私有同步字 ``KEY ^ (ID & 0x7F)``（支持 CH + ID 01..99 隔离）；
  - ``Ar``（2）：抗重放模式（12B SPECK-64/128 滚动码 + 32-bit MAC + CC2500 白化 + 8B 前导 + 密钥频偏）。
* 新增 ``C.Fn oP``（``settings[5] = RAM 0x2000042D``，随原版 EEPROM 自动保存）：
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
    "id": "tt350n",
    "name": "Godox TT350N",
    "kind": "flash",
    "model": "TT350N",
    "firmware_version": "V9.1.2",
    "image": "devices/tt350n/firmware/TT350N V1.4.dfu",
    "base": 0x08003000,
    "sha256": "c76f630eb92b39329cf0a3c279ffe1779a541488de968a2385ad8c1286b1ff8f",
    "out_name": "TT350N_V1.4_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "notes": (
        "独立新增 C.Fn Cd 密钥/抗重放开关 (settings[4]=0x2000042C: OF=原版 / On=KEY^ID / Ar=12B SPECK-64/128 抗重放) "
        "与 C.Fn oP 光控屏蔽开关 (settings[5]=0x2000042D)，100% 恢复原版 BL 背光；"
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
    seg_set=0x0800D4C0,
    digit_draw=0x08008914,
    ht_bl=0x08008CC8,
    ht_wr=0x08008008,
    mtbl=0x0800D71C,
    h22_start=0x08005844,
    h22_end=0x080058DC,
    hw_mp=0x2000007C,
    fire_sites=(0x080059B0,),
    mode_addr=0x2000003C,
    ui_mp=0x20000066,
    ui_base=0x2000006A,
    kd_m=0x080043DE, kd_l=0x080042E8, kd_exit=0x080046EA,
    ku_m=0x080082DE, ku_l=0x080081F2, ku_exit=0x080085E4,
    md_base_start=0x08004D14, md_base_end=0x08004D82,
    md_slash=0x08004DA4, md_ev=0x08004E06, md_pop=0x08004D64,
    ee_hook=0x0800A00A, ee_next=0x0800A080,
    rx_start=0x0800A4D8, tx_start=0x0800A588, tx_end=0x0800A638,
    opt_start=0x00000000, opt_end=0x00000000, opt_good=0x00000000,
    orig_h22=bytes.fromhex(
        "00b500222349030006f0b9ff293e413c413a41384136413441324130412e412c"
        "412a41284126412441224120411e411c411a411841164100012026e0022024e0"
        "032022e0042020e005201ee006201ce007201ae0082018e0092016e00a2014e0"
        "0b2012e00c2010e00d200ee00e200ce00f200ae0102008e0112006e0122004e0"
        "132002e0142000e01520087000bd0a7000bd00007c000020"
    ),
    orig_fires=(bytes.fromhex("207840002c5a"),),
    orig_kd_m=bytes.fromhex("a173c9b27e5c162e"),
    orig_kd_l=bytes.fromhex("a1737e5c162e"),
    orig_ku_m=bytes.fromhex("a073a67baf5d162f"),
    orig_ku_l=bytes.fromhex("a673af5d162f"),
    orig_md_base=bytes.fromhex("122224213b0007f052fd2b303c2e3c2e3c2e3c2c3c2c3c2c3c2a3c2a3c2a3c28"),
    orig_md_slash=bytes.fromhex("0321012008f08afb"),
    orig_md_ev=bytes.fromhex("295d305d8142"),
    orig_ee=bytes.fromhex(
        "7055030002f0d8fb2b1c191c191c191c191c191c191c191c191c191c191c191c"
        "191c191c191c191c"
    ),
    orig_rx_tx=bytes.fromhex(
        "ff2802d0462801d32a207047432801d3282070473f2801d3262070473c2801d3"
        "24207047392801d322207047352801d320207047322801d31e2070472f2801d3"
        "1c2070472b2801d31a207047282801d318207047252801d316207047212801d3"
        "142070471e2801d3122070471b2801d310207047172801d30e207047142801d3"
        "0c207047112801d30a2070470d2801d3082070470a2801d306207047072801d3"
        "04207047032801d3022070470020704700b516283cd00edc030002f016f9154f"
        "254d254b25492547254525432541253f253d253b250022281ed009dc18380300"
        "02f003f9092412221220121e121c120028280bd004dc24280cd0262804d107e0"
        "2a2801d0ff2800d0462000bd432000bd3f2000bd3c2000bd392000bd352000bd"
        "322000bd2f2000bd2b2000bd282000bd252000bd212000bd1e2000bd1b2000bd"
        "172000bd142000bd112000bd0d2000bd0a2000bd072000bd032000bd002000bd"
    ),
    orig_opt=bytes.fromhex(""),
    orig_md_post_pop=bytes.fromhex(
        "821c914205d103241321002008f046fb08e0821e914201d1032403e0001f8142"
        "11d107241521002008f038fb1121002008f034fb1121002003f05afd0f212046"
        "03f0"
    ),
    ver_maj=0x08008AAC,
    ver_min=0x08008AB4,
    orig_ver_maj=bytes.fromhex("0120"),
    orig_ver_min=bytes.fromhex("0420"),
    dec_wrap=0x08004286,
    orig_dec_wrap=bytes.fromhex("2276f8bd"),
    inc_wrap=0x0800818C,
    orig_inc_wrap=bytes.fromhex("0329"),
    cfn_disp_entry=0x080039C8,
    cfn_lastcmp=0x080039F0,
    orig_cfn_lastcmp=bytes.fromhex("03281dd1"),
    cfn_on_va=0x08003A7C,
    cfn_of_va=0x08003ABE,
    cfn_idx_addr=0x2000004A,
    cfn_edit_addr=0x20000049,
    cfn_blink_addr=0x20000009,
    ee_loop_addrs=(0x080048AA, 0x0800A21C, 0x0800AF9A),
    orig_ee_loops=(bytes.fromhex("042c"), bytes.fromhex("042b"), bytes.fromhex("042c")),
    orig_tbl_ext=bytes.fromhex("010101"),
    wl_mode_addr=0x2000004B,
    act_grp_addr=0x2000004D,
    slave_grp_addr=0x20000083,
    s1s2_addr=0x20000055,
    s1s2_btn=0x0800B86E,
    orig_s1s2_btn=bytes.fromhex("002a08d1054a2032d3785b1cdbb2d370022b00d9d170"),
    s1s2_off=3,
    m_off=0x10,
    gr_btn=0x08005C3E,
    orig_gr_btn=bytes.fromhex("427e0021002a08d0c37e5b1cdbb2c376032b02d9042a02d0c1760174"),
    orig_gr_tail=bytes.fromhex("0122c276fae7"),
    a9_entry=0x0800A638,
    a9_hook_off=0x0C,
    a9_reg=4,
    orig_a9_hook=bytes.fromhex("04460934"),
    gd_start=0x08008BE0,
    gr_icon_va=0x08008CB2,
    orig_gd1=bytes.fromhex(
        "50480078002806d001281bd0022833d003284ed05de00221084604f061fc0221"
        "002004f05dfc0021084604f059fc0021022004f055fc0021032004f051fc0221"
        "032044e00121032004f04afc0221084604f046fc0221002004f042fc00210846"
        "04f03efc0021022004f03afc0021012004f036fc02211ae00121032004f030fc"
        "0221084604f02cfc0221002004f028fc0121002000e0"
    ),
    orig_gd2=bytes.fromhex(
        "04f022fc0221012004f01efc0121022004f01afc012101200de00121032004f0"
        "13fc0121002004f00ffc0021084604f00bfc0021022004f007fc"
    ),
    send_a9=0x08009B7C,
    orig_kdl_cave=bytes.fromhex(
        "35d00edc330008f065fa1548b146b144b142b140b13cb13ab138b1b8b136b134"
        "b100222e17d009dc"
    ),
    default_handler=0x080030E7,
    font_p_va=0x00000000,
    font_r_va=0x0800D719,
    ee_save_va=0x0800AE1C,
    ee_save_end=0x0800B0F6,
    ee_save_extra_bne=False,
    ee_rd_va=0x08005268,
    ee_wr_va=0x08005274,
    ee_save_entries=(
        (0x02, 0x03C), (0x03, 0x03D), (0x22, 0x03E), (0x04, 0x066), (0x05, 0x067), (0x06,
        0x068), (0x07, 0x069), (0x08, 0x06A), (0x09, 0x06B), (0x0A, 0x06C), (0x0B, 0x06D),
        (0x0C, 0x06E), (0x0D, 0x06F), (0x0E, 0x070), (0x0F, 0x071), (0x10, 0x032), (0x11,
        0x033), (0x12, 0x045), (0x13, 0x428), (0x14, 0x429), (0x15, 0x42A), (0x16, 0x42B),
        (0x17, 0x42C), (0x18, 0x42D), (0x19, 0x42E), (0x1C, 0x04B), (0x1D, 0x082), (0x1E,
        0x04C), (0x1F, 0x04D), (0x31, 0x055), (0x24, 0x054), (0x2D, 0x076), (0x2E, 0x077),
        (0x2F, 0x078), (0x30, 0x079), (0x25, 0x062), (0x26, 0x063), (0x27, 0x064), (0x28,
        0x065), (0x29, 0x072), (0x2A, 0x073), (0x2B, 0x074), (0x2C, 0x075),
    ),
    orig_ee_save_head=bytes.fromhex(
        "7ed1002101700220faf720fab4490978884202d00220faf71ffa0320faf716fa"
        "b0490978884202d00320faf715fa2220faf70cfaac490978884202d02220faf7"
        "0bfa0420faf702faa84c2178884202d00420faf701fa0520faf7f8f961788842"
        "02d00520faf7f8f90620faf7eff9a178884202d00620faf7eff90720faf7e6f9"
        "e178884202d00720faf7e6f90820faf7ddf9974c2178884202d00820faf7dcf9"
        "0920faf7d3f96178884202d00920faf7d3f90a20faf7caf9a178884202d00a20"
        "faf7caf90b20faf7c1f9e178"
    ),
    orig_ee_save_tail28=bytes.fromhex("02d02b20faf7c9f82c20faf7c0f8e178884202d02c20faf7c0f870bd"),
)

AR_SPEC = fam.Cc2500ArSpec(
    role="trx",
    ar_ram=0x20000FA0,
    cc_init_va=0x0800D076,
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
    set_ch_va=0x0800B6AC,
    orig_set_ch=bytes.fromhex(
        "10b504460d48015d0d2001f0fefd0b482030015d0e2001f0f8fd08484030015d"
        "0f2001f0f2fd142001f0bafc332001f045fe7d20c00001f0b3fc10bd"
    ),
    freq_tbl_va=0x0800DA38,
    spi_wr_va=0x0800D380,
    spi_rd_va=0x0800D33C,
    orig_write_reg=bytes.fromhex("13b5012201a900f060f81cbd"),
    cave2_va=0x0800AEE8,
    orig_cave2=bytes.fromhex(
        "884202d00b20faf7c1f90c20faf7b8f9854c2178884202d00c20faf7b7f90d20"
        "faf7aef96178884202d00d20faf7aef90e2000e0eae0faf7a3f9a178884202d0"
        "0e20faf7a3f90f20faf79af9e178884202d00e20faf79af91020faf791f97349"
        "0978884202d01020faf790f91120faf787f96f490978884202d01120faf786f9"
        "1220faf77df96b490978884202d01220faf77cf9684d00242246133290b2faf7"
        "6ff9295d884202d090b2faf76ff9641ca4b2042cf0d31c20faf762f95f490978"
        "884202d01c20faf761f91d20faf758f95b490978884202d01d20faf757f91e20"
        "faf74ef957490978884202d01e20faf74df91f20faf744f953490978884202d0"
        "1f20faf743f93120faf73af94f490978884202d03120faf739f92420faf730f9"
        "4b490978884202d02420faf72ff92d20faf726f9474c2178884202d02d20faf7"
        "25f92e20faf71cf96178884202d02e20faf71cf92f20faf713f9a178884202d0"
        "2f20faf713f93020faf70af9e178884202d03020faf70af92520faf701f9364c"
        "2178884202d02520faf700f92620faf7f7f86178884202d02620faf7f7f82720"
        "faf7eef8a178884202d02720faf7eef82820faf7e5f8e178884202d02820faf7"
        "e5f82920faf7dcf8244c2178884202d02920faf7dbf82a20faf7d2f861788842"
        "02d02a20faf7d2f82b20faf7c9f8a1788842"
    ),
    rx_fifo_va=0x0800D21C,
    tx_fifo_va=0x0800D2A8,
    arm_1a_va=0x0800A74A,
)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=44497,
    payload_size=44188,
    payload_sha256="4df5931e278b0100ba4ac42426a91eddb474c5b718aebda672b3abb8af1a3c53",
    sync_fn=0x0800B6EC,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f7f7fcfc0446010a042001f0dafde1b2052001f0d6fd1420"
        "01f09efc332001f029fe7d20c00001f097fc10bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800D2B6,
    write_cmd=0x0800D368,
    delay_us=0x0800D04C,
    settings_base=0x20000428,
    id_idx=3,
    flag_idx=4,
    flag_on_value=1,
    flag_label="C.Fn Cd (独立密钥/抗重放)",
    refresh=fam.GateBloSpec(
        dec_addr=0x0800426E,
        dec_orig=bytes.fromhex("032b02d1"),
        dec_patched=bytes.fromhex("032b02d3"),
        dec_item_reg=3,
        dec_base_reg=2,
        inc_addr=0x08008178,
        inc_orig=bytes.fromhex("032802d1"),
        inc_patched=bytes.fromhex("032802d3"),
        inc_item_reg=0,
        inc_base_reg=1,
    ),
    reader_masks=(),
    cfn_max_table_addr=0x0800D9B0,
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
