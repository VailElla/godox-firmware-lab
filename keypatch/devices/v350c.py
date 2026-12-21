# -*- coding: utf-8 -*-
"""Godox V350C V1.1（闪光灯）—— 独立 C.Fn Cd (密钥/抗重放) + oP (光控开关) + 16 组 + 1/1024 + 1.1/1 补丁模块。

固件格式
--------
* 原版文件：``devices/v350c/firmware/V350C_V1.1.dfu``（52,713 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 52,404 B，加载基址 ``0x08003000``）。
* 保留 ST DfuSe v1.1a 格式，扩展 800 字节并更新长度和 CRC32。升级器兼容性待实机验证。

新增独立 C.Fn 菜单项（不劫持原版 BL 背光）
----------------------------------------
* 原版 ``C.Fn BL``（背光）100% 恢复原版功能；
* 新增 ``C.Fn Cd``（``settings[4] = RAM 0x20000336``，随原版 EEPROM 自动保存）：
  - ``OF``（0）：恢复原版同步字 ``50024 // (ID + 1)``；
  - ``On``（1）：私有同步字 ``KEY ^ (ID & 0x7F)``（支持 CH + ID 01..99 隔离）；
  - ``Ar``（2）：抗重放模式（12B SPECK-64/128 滚动码 + 32-bit MAC + CC2500 白化 + 8B 前导 + 密钥频偏）。
* 新增 ``C.Fn oP``（``settings[5] = RAM 0x20000337``，随原版 EEPROM 自动保存）：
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
    "id": "v350c",
    "name": "Godox V350C",
    "kind": "flash",
    "model": "V350C",
    "firmware_version": "V9.1.2",
    "image": "devices/v350c/firmware/V350C_V1.1.dfu",
    "base": 0x08003000,
    "sha256": "f0b9bb709e501d4f0048bd0f80e2abcd6f0804f164e7102bd11a5a0796ee318c",
    "out_name": "V350C_V1.1_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "notes": (
        "独立新增 C.Fn Cd 密钥/抗重放开关 (settings[4]=0x20000336: OF=原版 / On=KEY^ID / Ar=12B SPECK-64/128 抗重放) "
        "与 C.Fn oP 光控屏蔽开关 (settings[5]=0x20000337)，100% 恢复原版 BL 背光；"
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
    variant="VarA",
    orig_reset=0x080030D5,
    seg_buf=0x2000030C,
    seg_set=0x0800F298,
    digit_draw=0x08009484,
    ht_bl=0x08009830,
    ht_wr=0x08008AE4,
    mtbl=0x0800F54E,
    h22_start=0x080062D4,
    h22_end=0x080063A4,
    hw_mp=0x2000009B,
    fire_sites=(0x080065E4,),
    mode_addr=0x20000055,
    ui_mp=0x2000007F,
    ui_base=0x20000084,
    kd_m=0x08004C76, kd_l=0x08004DAC, kd_exit=0x080050EC,
    ku_m=0x08008CD0, ku_l=0x08008DC0, ku_exit=0x08008F8E,
    md_base_start=0x080056FC, md_base_end=0x080057A8,
    md_slash=0x080057C8, md_ev=0x0800582A, md_pop=0x08005736,
    ee_hook=0x0800AC84, ee_next=0x0800AD1A,
    rx_start=0x0800AFB4, tx_start=0x0800B064, tx_end=0x0800B130,
    opt_start=0x0800CB7A, opt_end=0x0800CBEA, opt_good=0x0800CC00,
    orig_h22=bytes.fromhex(
        "002232491d2847d01cdc0d2850d00cdc052853d004dc002854d0022828d14fe0"
        "082849d00a2823d144e015283ad004dc10283bd012281bd136e0182830d01a28"
        "16d12be02d281bd00cdc25281ed004dc20281fd022280bd11ae0282814d02a28"
        "06d10fe0302809d0322805d0352801d00a707047012026e0022024e0032022e0"
        "042020e005201ee006201ce007201ae0082018e0092016e00a2014e00b2012e0"
        "0c2010e00d200ee00e200ce00f200ae0102008e0112006e0122004e0132002e0"
        "142000e015200870704700009b000020"
    ),
    orig_fires=(bytes.fromhex("17482c38445a"),),
    orig_kd_m=bytes.fromhex("e0733e5c1d2e"),
    orig_kd_l=bytes.fromhex("e073c0b23b5c1d2b"),
    orig_ku_m=bytes.fromhex("e0733e5c1d2e"),
    orig_ku_l=bytes.fromhex("3e5c1d2ec0d0"),
    orig_md_base=bytes.fromhex("38221d284ad02cdc10270d2848d01adc0823052846d011dc"),
    orig_md_slash=bytes.fromhex("0321012009f064fd"),
    orig_md_ev=bytes.fromhex("295d305d8142"),
    orig_ee=bytes.fromhex(
        "b0541d2839d01edc0d2836d00edc052833d006dc002830d002282cd12de00a70"
        "e6e7082829d00a2825d126e0152824d004dc102821d012281dd11ee018281cd0"
        "1a2818d119e02d2817d00cdc"
    ),
    orig_rx_tx=bytes.fromhex(
        "ff2802d0462801d338207047432801d3352070473f2801d3322070473c2801d3"
        "30207047392801d32d207047352801d32a207047322801d3282070472f2801d3"
        "252070472b2801d322207047282801d320207047252801d31d207047212801d3"
        "1a2070471e2801d3182070471b2801d315207047172801d312207047142801d3"
        "10207047112801d30d2070470d2801d30a2070470a2801d308207047072801d3"
        "05207047032801d302207047002070471d284dd01cdc0d2856d00cdc052859d0"
        "04dc002831d002282ed155e008284fd00a2829d14ae0152840d004dc102841d0"
        "122821d13ce0182836d01a281cd131e02d2821d00cdc252824d004dc202825d0"
        "222811d120e028281ad02a280cd115e035280bd004dc30280cd0322804d107e0"
        "382801d0ff2800d046207047432070473f2070473c2070473920704735207047"
        "322070472f2070472b2070472820704725207047212070471e2070471b207047"
        "1720704714207047112070470d2070470a2070470720704703207047"
    ),
    orig_opt=bytes.fromhex("1d2940d01cdc0d293dd00cdc05293ad004dc0029"),
    orig_md_post_pop=bytes.fromhex(
        "082831d00a2828d12ce0182315282bd004dc102826d012281fd125e0182823d0"
        "1a281ad11ce030232d281dd00ddc2827252817d004dc202812d022280dd111e0"
        "28280fd02a2808d10ee030280cd0322804d0352802d0382800d032552a5507e0"
        "295505e02f5503e02b5501e000202855"
    ),
    ver_maj=0x0800961C,
    ver_min=0x08009624,
    orig_ver_maj=bytes.fromhex("0120"),
    orig_ver_min=bytes.fromhex("0120"),
    dec_wrap=0x08004C18,
    orig_dec_wrap=bytes.fromhex("6376f8bd"),
    inc_wrap=0x08008C6E,
    orig_inc_wrap=bytes.fromhex("0328"),
    cfn_disp_entry=0x08003FA0,
    cfn_lastcmp=0x08003FC8,
    orig_cfn_lastcmp=bytes.fromhex("03281dd1"),
    cfn_on_va=0x08004054,
    cfn_of_va=0x08004096,
    cfn_idx_addr=0x20000063,
    cfn_edit_addr=0x20000062,
    cfn_blink_addr=0x2000002E,
    ee_loop_addrs=(0x080052A6, 0x0800AEE0, 0x0800BD2E),
    orig_ee_loops=(bytes.fromhex("042c"), bytes.fromhex("042a"), bytes.fromhex("042c")),
    orig_tbl_ext=bytes.fromhex("010101"),
    wl_mode_addr=0x20000064,
    act_grp_addr=0x20000065,
    slave_grp_addr=0x200000A4,
    s1s2_addr=0x2000006E,
    s1s2_btn=0x0800C542,
    orig_s1s2_btn=bytes.fromhex("002a08d1054a203213795b1cdbb21371022b00d91171"),
    s1s2_off=4,
    m_off=0x11,
    gr_btn=0x0800686E,
    orig_gr_btn=bytes.fromhex("827e0021002a06d0c27e521cd2b2c276022a00d9c1764174"),
    orig_gr_tail=bytes.fromhex(""),
    a9_entry=0x0800B130,
    a9_hook_off=0x0A,
    a9_reg=3,
    orig_a9_hook=bytes.fromhex("33460a33"),
    gd_start=0x080097A2,
    gr_icon_va=0x0800981A,
    orig_gd1=bytes.fromhex(
        "52480078002808d0012810d0022823d003283fd0042853d02ee00121032005f0"
        "6afd0221084605f066fd02214de00121032005f060fd0221084605f05cfd0221"
        "002005f058fd0121002005f054fd022101202de001200de00121032005f04bfd"
        "0121002005f047fd0021084605f043fd0021022005f03ffd"
    ),
    orig_gd2=bytes.fromhex(
        "0121032005f02dfd0221084605f029fd0221002005f025fd0121002005f021fd"
        "0121022005f01dfd0121c9e70121032005f017fd0121002005f013fd00210846"
        "05f00ffd0021022005f00bfd0021012005f007fd0221b3e70000"
    ),
    send_a9=0x0800A884,
    orig_kdl_cave=bytes.fromhex(
        "b5d01fdc0d2bbed00fdc052bc1d007dc002bc3d0022b34d1bee781e06ce059e0"
        "082bb4d00a2b2cd1"
    ),
    default_handler=0x080030E7,
    font_p_va=0x00000000,
    font_r_va=0x0800F54C,
    ee_save_va=0x0800BBB0,
    ee_save_end=0x0800BE8A,
    ee_save_extra_bne=False,
    ee_rd_va=0x08005CF0,
    ee_wr_va=0x08005CFC,
    ee_save_entries=(
        (0x02, 0x055), (0x03, 0x056), (0x22, 0x057), (0x04, 0x07F), (0x05, 0x080), (0x06,
        0x081), (0x07, 0x082), (0x08, 0x084), (0x09, 0x085), (0x0A, 0x086), (0x0B, 0x087),
        (0x0C, 0x089), (0x0D, 0x08A), (0x0E, 0x08B), (0x0F, 0x08C), (0x10, 0x04A), (0x11,
        0x04B), (0x12, 0x05E), (0x13, 0x332), (0x14, 0x333), (0x15, 0x334), (0x16, 0x335),
        (0x17, 0x336), (0x18, 0x337), (0x19, 0x338), (0x1C, 0x064), (0x1D, 0x0A3), (0x1E,
        0x04C), (0x1F, 0x065), (0x31, 0x06E), (0x24, 0x06D), (0x2D, 0x093), (0x2E, 0x094),
        (0x2F, 0x095), (0x30, 0x096), (0x25, 0x07A), (0x26, 0x07B), (0x27, 0x07C), (0x28,
        0x07D), (0x29, 0x08E), (0x2A, 0x08F), (0x2B, 0x090), (0x2C, 0x091),
    ),
    orig_ee_save_head=bytes.fromhex(
        "7ed1002101700220faf79af8b4490978884202d00220faf799f80320faf790f8"
        "b0490978884202d00320faf78ff82220faf786f8ac490978884202d02220faf7"
        "85f80420faf77cf8a84c2178884202d00420faf77bf80520faf772f861788842"
        "02d00520faf772f80620faf769f8a178884202d00620faf769f80720faf760f8"
        "e178884202d00720faf760f80820faf757f8974c2178884202d00820faf756f8"
        "0920faf74df86178884202d00920faf74df80a20faf744f8a178884202d00a20"
        "faf744f80b20faf73bf8e178"
    ),
    orig_ee_save_tail28=bytes.fromhex("02d02b20f9f743ff2c20f9f73affe178884202d02c20f9f73aff70bd"),
)

AR_SPEC = fam.Cc2500ArSpec(
    role="trx",
    ar_ram=0x20000FA0,
    cc_init_va=0x0800EE4E,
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
    set_ch_va=0x0800C460,
    orig_set_ch=bytes.fromhex(
        "10b504460d48015d0d2002f00cfe0b482030015d0e2002f006fe08484030015d"
        "0f2002f000fe142002f0ccfc332002f059fe7d20c00002f0c5fc10bd"
    ),
    freq_tbl_va=0x0800FA22,
    spi_wr_va=0x0800F15C,
    spi_rd_va=0x0800F118,
    orig_write_reg=bytes.fromhex("13b5012201a900f066f81cbd"),
    cave2_va=0x0800BC7C,
    orig_cave2=bytes.fromhex(
        "884202d00b20faf73bf80c20faf732f8854c2178884202d00c20faf731f80d20"
        "faf728f86178884202d00d20faf728f80e2000e0eae0faf71df8a178884202d0"
        "0e20faf71df80f20faf714f8e178884202d00e20faf714f81020faf70bf87349"
        "0978884202d01020faf70af81120faf701f86f490978884202d01120faf700f8"
        "1220f9f7f7ff6b490978884202d01220f9f7f6ff684d00242246133290b2f9f7"
        "e9ff295d884202d090b2f9f7e9ff641ca4b2042cf0d31c20f9f7dcff5f490978"
        "884202d01c20f9f7dbff1d20f9f7d2ff5b490978884202d01d20f9f7d1ff1e20"
        "f9f7c8ff57490978884202d01e20f9f7c7ff1f20f9f7beff53490978884202d0"
        "1f20f9f7bdff3120f9f7b4ff4f490978884202d03120f9f7b3ff2420f9f7aaff"
        "4b490978884202d02420f9f7a9ff2d20f9f7a0ff474c2178884202d02d20f9f7"
        "9fff2e20f9f796ff6178884202d02e20f9f796ff2f20f9f78dffa178884202d0"
        "2f20f9f78dff3020f9f784ffe178884202d03020f9f784ff2520f9f77bff364c"
        "2178884202d02520f9f77aff2620f9f771ff6178884202d02620f9f771ff2720"
        "f9f768ffa178884202d02720f9f768ff2820f9f75fffe178884202d02820f9f7"
        "5fff2920f9f756ff244c2178884202d02920f9f755ff2a20f9f74cff61788842"
        "02d02a20f9f74cff2b20f9f743ffa1788842"
    ),
    rx_fifo_va=0x0800EFF4,
    tx_fifo_va=0x0800F078,
    arm_1a_va=0x00000000,
)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=52713,
    payload_size=52404,
    payload_sha256="cbb2450bd6a6f012dc115cde194b6b733a6dd4a9bf5e01858f7902da0681d77c",
    sync_fn=0x0800C4A0,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f6f722fe0446010a042002f0e8fde1b2052002f0e4fd1420"
        "02f0b0fc332002f03dfe7d20c00002f0a9fc10bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800F086,
    write_cmd=0x0800F144,
    delay_us=0x0800EE24,
    settings_base=0x20000332,
    id_idx=3,
    flag_idx=4,
    flag_on_value=1,
    flag_label="C.Fn Cd (独立密钥/抗重放)",
    refresh=fam.GateBloSpec(
        dec_addr=0x08004C00,
        dec_orig=bytes.fromhex("032a02d1"),
        dec_patched=bytes.fromhex("032a02d3"),
        dec_item_reg=2,
        dec_base_reg=0,
        inc_addr=0x08008C5A,
        inc_orig=bytes.fromhex("032802d1"),
        inc_patched=bytes.fromhex("032802d3"),
        inc_item_reg=0,
        inc_base_reg=1,
    ),
    reader_masks=(),
    cfn_max_table_addr=0x0800F99A,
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
