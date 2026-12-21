# -*- coding: utf-8 -*-
"""Godox TT350C V1.7（闪光灯）—— 独立 C.Fn Cd (密钥/抗重放) + oP (光控开关) + 16 组 + 1/1024 + 1.1/1 补丁模块。

固件格式
--------
* 原版文件：``devices/tt350c/firmware/TT350C_V1.7.dfu``（52,293 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 51,984 B，加载基址 ``0x08003000``）。
* 保留 ST DfuSe v1.1a 格式，扩展 800 字节并更新长度和 CRC32。升级器兼容性待实机验证。

新增独立 C.Fn 菜单项（不劫持原版 BL 背光）
----------------------------------------
* 原版 ``C.Fn BL``（背光）100% 恢复原版功能；
* 新增 ``C.Fn Cd``（``settings[4] = RAM 0x2000032E``，随原版 EEPROM 自动保存）：
  - ``OF``（0）：恢复原版同步字 ``50024 // (ID + 1)``；
  - ``On``（1）：私有同步字 ``KEY ^ (ID & 0x7F)``（支持 CH + ID 01..99 隔离）；
  - ``Ar``（2）：抗重放模式（12B SPECK-64/128 滚动码 + 32-bit MAC + CC2500 白化 + 8B 前导 + 密钥频偏）。
* 新增 ``C.Fn oP``（``settings[5] = RAM 0x2000032F``，随原版 EEPROM 自动保存）：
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
    "id": "tt350c",
    "name": "Godox TT350C",
    "kind": "flash",
    "model": "TT350C",
    "firmware_version": "V9.1.2",
    "image": "devices/tt350c/firmware/TT350C_V1.7.dfu",
    "base": 0x08003000,
    "sha256": "ddc838dd34aecccd45c2717bc89196c03757fedfdfce29c3150b832703bc8d14",
    "out_name": "TT350C_V1.7_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "notes": (
        "独立新增 C.Fn Cd 密钥/抗重放开关 (settings[4]=0x2000032E: OF=原版 / On=KEY^ID / Ar=12B SPECK-64/128 抗重放) "
        "与 C.Fn oP 光控屏蔽开关 (settings[5]=0x2000032F)，100% 恢复原版 BL 背光；"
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
    seg_buf=0x20000304,
    seg_set=0x0800F104,
    digit_draw=0x080093C0,
    ht_bl=0x08009738,
    ht_wr=0x08008A54,
    mtbl=0x0800F3B2,
    h22_start=0x08006260,
    h22_end=0x08006330,
    hw_mp=0x2000007F,
    fire_sites=(0x08006570,),
    mode_addr=0x20000037,
    ui_mp=0x20000063,
    ui_base=0x20000068,
    kd_m=0x08004BEA, kd_l=0x08004D20, kd_exit=0x08005060,
    ku_m=0x08008C40, ku_l=0x08008D30, ku_exit=0x08008EFE,
    md_base_start=0x08005670, md_base_end=0x0800571C,
    md_slash=0x0800573C, md_ev=0x0800579E, md_pop=0x080056AA,
    ee_hook=0x0800AB10, ee_next=0x0800ABA6,
    rx_start=0x0800AE40, tx_start=0x0800AEF0, tx_end=0x0800AFBC,
    opt_start=0x0800CA0A, opt_end=0x0800CA7A, opt_good=0x0800CA90,
    orig_h22=bytes.fromhex(
        "002232491d2847d01cdc0d2850d00cdc052853d004dc002854d0022828d14fe0"
        "082849d00a2823d144e015283ad004dc10283bd012281bd136e0182830d01a28"
        "16d12be02d281bd00cdc25281ed004dc20281fd022280bd11ae0282814d02a28"
        "06d10fe0302809d0322805d0352801d00a707047012026e0022024e0032022e0"
        "042020e005201ee006201ce007201ae0082018e0092016e00a2014e00b2012e0"
        "0c2010e00d200ee00e200ce00f200ae0102008e0112006e0122004e0132002e0"
        "142000e015200870704700007f000020"
    ),
    orig_fires=(bytes.fromhex("17482c38445a"),),
    orig_kd_m=bytes.fromhex("e0733e5c1d2e"),
    orig_kd_l=bytes.fromhex("e073c0b23b5c1d2b"),
    orig_ku_m=bytes.fromhex("e0733e5c1d2e"),
    orig_ku_l=bytes.fromhex("3e5c1d2ec0d0"),
    orig_md_base=bytes.fromhex("38221d284ad02cdc10270d2848d01adc0823052846d011dc"),
    orig_md_slash=bytes.fromhex("0321012009f0e0fc"),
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
    ver_maj=0x08009558,
    ver_min=0x08009560,
    orig_ver_maj=bytes.fromhex("0120"),
    orig_ver_min=bytes.fromhex("0720"),
    dec_wrap=0x08004B8C,
    orig_dec_wrap=bytes.fromhex("6376f8bd"),
    inc_wrap=0x08008BDE,
    orig_inc_wrap=bytes.fromhex("0328"),
    cfn_disp_entry=0x08003F00,
    cfn_lastcmp=0x08003F28,
    orig_cfn_lastcmp=bytes.fromhex("03281dd1"),
    cfn_on_va=0x08003FB4,
    cfn_of_va=0x08003FF6,
    cfn_idx_addr=0x20000045,
    cfn_edit_addr=0x20000044,
    cfn_blink_addr=0x20000010,
    ee_loop_addrs=(0x0800521A, 0x0800AD6C, 0x0800BBBE),
    orig_ee_loops=(bytes.fromhex("042c"), bytes.fromhex("042a"), bytes.fromhex("042c")),
    orig_tbl_ext=bytes.fromhex("010101"),
    wl_mode_addr=0x20000046,
    act_grp_addr=0x20000047,
    slave_grp_addr=0x20000088,
    s1s2_addr=0x20000050,
    s1s2_btn=0x0800C3D2,
    orig_s1s2_btn=bytes.fromhex("002a08d1054a203213795b1cdbb21371022b00d91171"),
    s1s2_off=4,
    m_off=0x11,
    gr_btn=0x080067FA,
    orig_gr_btn=bytes.fromhex("827e0021002a06d0c27e521cd2b2c276022a00d9c1764174"),
    orig_gr_tail=bytes.fromhex(""),
    a9_entry=0x0800AFBC,
    a9_hook_off=0x0A,
    a9_reg=3,
    orig_a9_hook=bytes.fromhex("33460a33"),
    gd_start=0x080096AA,
    gr_icon_va=0x08009722,
    orig_gd1=bytes.fromhex(
        "51480078002808d0012810d0022823d003283fd0042853d02ee00121032005f0"
        "1cfd0221084605f018fd02214de00121032005f012fd0221084605f00efd0221"
        "002005f00afd0121002005f006fd022101202de001200de00121032005f0fdfc"
        "0121002005f0f9fc0021084605f0f5fc0021022005f0f1fc"
    ),
    orig_gd2=bytes.fromhex(
        "0121032005f0dffc0221084605f0dbfc0221002005f0d7fc0121002005f0d3fc"
        "0121022005f0cffc0121c9e70121032005f0c9fc0121002005f0c5fc00210846"
        "05f0c1fc0021022005f0bdfc0021012005f0b9fc0221b3e70000"
    ),
    send_a9=0x0800A6B0,
    orig_kdl_cave=bytes.fromhex(
        "b5d01fdc0d2bbed00fdc052bc1d007dc002bc3d0022b34d1bee781e06ce059e0"
        "082bb4d00a2b2cd1"
    ),
    default_handler=0x080030E7,
    font_p_va=0x00000000,
    font_r_va=0x0800F3B0,
    ee_save_va=0x0800BA40,
    ee_save_end=0x0800BD1A,
    ee_save_extra_bne=False,
    ee_rd_va=0x08005C70,
    ee_wr_va=0x08005C7C,
    ee_save_entries=(
        (0x02, 0x037), (0x03, 0x038), (0x22, 0x039), (0x04, 0x063), (0x05, 0x064), (0x06,
        0x065), (0x07, 0x066), (0x08, 0x068), (0x09, 0x069), (0x0A, 0x06A), (0x0B, 0x06B),
        (0x0C, 0x06D), (0x0D, 0x06E), (0x0E, 0x06F), (0x0F, 0x070), (0x10, 0x02C), (0x11,
        0x02D), (0x12, 0x040), (0x13, 0x32A), (0x14, 0x32B), (0x15, 0x32C), (0x16, 0x32D),
        (0x17, 0x32E), (0x18, 0x32F), (0x19, 0x330), (0x1C, 0x046), (0x1D, 0x087), (0x1E,
        0x02E), (0x1F, 0x047), (0x31, 0x050), (0x24, 0x04F), (0x2D, 0x077), (0x2E, 0x078),
        (0x2F, 0x079), (0x30, 0x07A), (0x25, 0x05E), (0x26, 0x05F), (0x27, 0x060), (0x28,
        0x061), (0x29, 0x072), (0x2A, 0x073), (0x2B, 0x074), (0x2C, 0x075),
    ),
    orig_ee_save_head=bytes.fromhex(
        "7ed1002101700220faf712f9b4490978884202d00220faf711f90320faf708f9"
        "b0490978884202d00320faf707f92220faf7fef8ac490978884202d02220faf7"
        "fdf80420faf7f4f8a84c2178884202d00420faf7f3f80520faf7eaf861788842"
        "02d00520faf7eaf80620faf7e1f8a178884202d00620faf7e1f80720faf7d8f8"
        "e178884202d00720faf7d8f80820faf7cff8974c2178884202d00820faf7cef8"
        "0920faf7c5f86178884202d00920faf7c5f80a20faf7bcf8a178884202d00a20"
        "faf7bcf80b20faf7b3f8e178"
    ),
    orig_ee_save_tail28=bytes.fromhex("02d02b20f9f7bbff2c20f9f7b2ffe178884202d02c20f9f7b2ff70bd"),
)

AR_SPEC = fam.Cc2500ArSpec(
    role="trx",
    ar_ram=0x20000FA0,
    cc_init_va=0x0800ECBA,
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
    set_ch_va=0x0800C2F0,
    orig_set_ch=bytes.fromhex(
        "10b504460d48015d0d2002f0fefd0b482030015d0e2002f0f8fd08484030015d"
        "0f2002f0f2fd142002f0bafc332002f045fe7d20c00002f0b3fc10bd"
    ),
    freq_tbl_va=0x0800F886,
    spi_wr_va=0x0800EFC4,
    spi_rd_va=0x0800EF80,
    orig_write_reg=bytes.fromhex("13b5012201a900f060f81cbd"),
    cave2_va=0x0800BB0C,
    orig_cave2=bytes.fromhex(
        "884202d00b20faf7b3f80c20faf7aaf8854c2178884202d00c20faf7a9f80d20"
        "faf7a0f86178884202d00d20faf7a0f80e2000e0eae0faf795f8a178884202d0"
        "0e20faf795f80f20faf78cf8e178884202d00e20faf78cf81020faf783f87349"
        "0978884202d01020faf782f81120faf779f86f490978884202d01120faf778f8"
        "1220faf76ff86b490978884202d01220faf76ef8684d00242246133290b2faf7"
        "61f8295d884202d090b2faf761f8641ca4b2042cf0d31c20faf754f85f490978"
        "884202d01c20faf753f81d20faf74af85b490978884202d01d20faf749f81e20"
        "faf740f857490978884202d01e20faf73ff81f20faf736f853490978884202d0"
        "1f20faf735f83120faf72cf84f490978884202d03120faf72bf82420faf722f8"
        "4b490978884202d02420faf721f82d20faf718f8474c2178884202d02d20faf7"
        "17f82e20faf70ef86178884202d02e20faf70ef82f20faf705f8a178884202d0"
        "2f20faf705f83020f9f7fcffe178884202d03020f9f7fcff2520f9f7f3ff364c"
        "2178884202d02520f9f7f2ff2620f9f7e9ff6178884202d02620f9f7e9ff2720"
        "f9f7e0ffa178884202d02720f9f7e0ff2820f9f7d7ffe178884202d02820f9f7"
        "d7ff2920f9f7ceff244c2178884202d02920f9f7cdff2a20f9f7c4ff61788842"
        "02d02a20f9f7c4ff2b20f9f7bbffa1788842"
    ),
    rx_fifo_va=0x0800EE60,
    tx_fifo_va=0x0800EEEC,
    arm_1a_va=0x00000000,
)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=52293,
    payload_size=51984,
    payload_sha256="14d51f80acb63deb958689836cc328bc7ac9128b8783ef3642e042803cae6f98",
    sync_fn=0x0800C330,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f6f7dafe0446010a042002f0dafde1b2052002f0d6fd1420"
        "02f09efc332002f029fe7d20c00002f097fc10bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800EEFA,
    write_cmd=0x0800EFAC,
    delay_us=0x0800EC90,
    settings_base=0x2000032A,
    id_idx=3,
    flag_idx=4,
    flag_on_value=1,
    flag_label="C.Fn Cd (独立密钥/抗重放)",
    refresh=fam.GateBloSpec(
        dec_addr=0x08004B74,
        dec_orig=bytes.fromhex("032a02d1"),
        dec_patched=bytes.fromhex("032a02d3"),
        dec_item_reg=2,
        dec_base_reg=0,
        inc_addr=0x08008BCA,
        inc_orig=bytes.fromhex("032802d1"),
        inc_patched=bytes.fromhex("032802d3"),
        inc_item_reg=0,
        inc_base_reg=1,
    ),
    reader_masks=(),
    cfn_max_table_addr=0x0800F7FE,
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
