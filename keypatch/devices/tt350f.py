# -*- coding: utf-8 -*-
"""Godox TT350F V1.2（闪光灯）—— 独立 C.Fn Cd (密钥/抗重放) + oP (光控开关) + 16 组 + 1/1024 + 1.1/1 补丁模块。

固件格式
--------
* 原版文件：``devices/tt350f/firmware/TT350F_V1.2.dfu``（47,457 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 47,148 B，加载基址 ``0x08003000``）。
* 保留 ST DfuSe v1.1a 格式，扩展 800 字节并更新长度和 CRC32。升级器兼容性待实机验证。

新增独立 C.Fn 菜单项（不劫持原版 BL 背光）
----------------------------------------
* 原版 ``C.Fn BL``（背光）100% 恢复原版功能；
* 新增 ``C.Fn Cd``（``settings[5] = RAM 0x20000449``，随原版 EEPROM 自动保存）：
  - ``OF``（0）：恢复原版同步字 ``50024 // (ID + 1)``；
  - ``On``（1）：私有同步字 ``KEY ^ (ID & 0x7F)``（支持 CH + ID 01..99 隔离）；
  - ``Ar``（2）：抗重放模式（12B SPECK-64/128 滚动码 + 32-bit MAC + CC2500 白化 + 8B 前导 + 密钥频偏）。
* 新增 ``C.Fn oP``（``settings[6] = RAM 0x2000044A``，随原版 EEPROM 自动保存）：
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
    "id": "tt350f",
    "name": "Godox TT350F",
    "kind": "flash",
    "model": "TT350F",
    "firmware_version": "V9.1.2",
    "image": "devices/tt350f/firmware/TT350F_V1.2.dfu",
    "base": 0x08003000,
    "sha256": "aeaf546b52d34f0b0396be267da9327e9e170a2b1885dddf046d79e4b8123f8d",
    "out_name": "TT350F_V1.2_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "notes": (
        "独立新增 C.Fn Cd 密钥/抗重放开关 (settings[5]=0x20000449: OF=原版 / On=KEY^ID / Ar=12B SPECK-64/128 抗重放) "
        "与 C.Fn oP 光控屏蔽开关 (settings[6]=0x2000044A)，100% 恢复原版 BL 背光；"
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
    seg_buf=0x20000468,
    seg_set=0x0800E094,
    digit_draw=0x08008ED4,
    ht_bl=0x08009288,
    ht_wr=0x080085CC,
    mtbl=0x0800E2B8,
    h22_start=0x08005D20,
    h22_end=0x08005DB8,
    hw_mp=0x2000008E,
    fire_sites=(0x08005FDE, 0x0800C628),
    mode_addr=0x2000004C,
    ui_mp=0x20000078,
    ui_base=0x2000007C,
    kd_m=0x0800476E, kd_l=0x08004678, kd_exit=0x08004A80,
    ku_m=0x08008896, ku_l=0x080087B8, ku_exit=0x08008BA4,
    md_base_start=0x08005138, md_base_end=0x080051A6,
    md_slash=0x080051CC, md_ev=0x0800522E, md_pop=0x08005188,
    ee_hook=0x0800A576, ee_next=0x0800A5EC,
    rx_start=0x0800A880, tx_start=0x0800A930, tx_end=0x0800A9E0,
    opt_start=0x00000000, opt_end=0x00000000, opt_good=0x00000000,
    orig_h22=bytes.fromhex(
        "00b500222349030006f077ff293e413c413a41384136413441324130412e412c"
        "412a41284126412441224120411e411c411a411841164100012026e0022024e0"
        "032022e0042020e005201ee006201ce007201ae0082018e0092016e00a2014e0"
        "0b2012e00c2010e00d200ee00e200ce00f200ae0102008e0112006e0122004e0"
        "132002e0142000e01520087000bd0a7000bd00008e000020"
    ),
    orig_fires=(bytes.fromhex("17481630445a"), bytes.fromhex("20784000345a")),
    orig_kd_m=bytes.fromhex("a173c9b27e5c162e"),
    orig_kd_l=bytes.fromhex("a1737e5c162e"),
    orig_ku_m=bytes.fromhex("a073a67baf5d162f"),
    orig_ku_l=bytes.fromhex("a673af5d162f"),
    orig_md_base=bytes.fromhex("122224213b0007f06cfd2b30392e392e392e392c392c392c392a392a392a3928"),
    orig_md_slash=bytes.fromhex("0321012008f060ff"),
    orig_md_ev=bytes.fromhex("295d305d8142"),
    orig_ee=bytes.fromhex(
        "7055030002f04efb2b1c191c191c191c191c191c191c191c191c191c191c191c"
        "191c191c191c191c"
    ),
    orig_rx_tx=bytes.fromhex(
        "ff2802d0462801d32a207047432801d3282070473f2801d3262070473c2801d3"
        "24207047392801d322207047352801d320207047322801d31e2070472f2801d3"
        "1c2070472b2801d31a207047282801d318207047252801d316207047212801d3"
        "142070471e2801d3122070471b2801d310207047172801d30e207047142801d3"
        "0c207047112801d30a2070470d2801d3082070470a2801d306207047072801d3"
        "04207047032801d3022070470020704700b516283cd00edc030002f06ef9154f"
        "254d254b25492547254525432541253f253d253b250022281ed009dc18380300"
        "02f05bf9092412221220121e121c120028280bd004dc24280cd0262804d107e0"
        "2a2801d0ff2800d0462000bd432000bd3f2000bd3c2000bd392000bd352000bd"
        "322000bd2f2000bd2b2000bd282000bd252000bd212000bd1e2000bd1b2000bd"
        "172000bd142000bd112000bd0d2000bd0a2000bd072000bd032000bd002000bd"
    ),
    orig_opt=bytes.fromhex(""),
    orig_md_post_pop=bytes.fromhex(
        "821c914205d103241321002008f01cff08e0821e914201d1032403e0001f8142"
        "11d107241521002008f00eff1121002008f00aff1121002003f026fe0f212046"
        "03f0"
    ),
    ver_maj=0x0800906C,
    ver_min=0x08009074,
    orig_ver_maj=bytes.fromhex("0120"),
    orig_ver_min=bytes.fromhex("0220"),
    dec_wrap=0x08004618,
    orig_dec_wrap=bytes.fromhex("0420"),
    inc_wrap=0x08008752,
    orig_inc_wrap=bytes.fromhex("0429"),
    cfn_disp_entry=0x08003B84,
    cfn_lastcmp=0x08003BB0,
    orig_cfn_lastcmp=bytes.fromhex("04281dd1"),
    cfn_on_va=0x08003C3C,
    cfn_of_va=0x08003C9E,
    cfn_idx_addr=0x2000005A,
    cfn_edit_addr=0x20000059,
    cfn_blink_addr=0x200000E3,
    ee_loop_addrs=(0x08004C48, 0x0800A788, 0x0800B6D6),
    orig_ee_loops=(bytes.fromhex("052c"), bytes.fromhex("052b"), bytes.fromhex("052c")),
    orig_tbl_ext=bytes.fromhex("030101"),
    wl_mode_addr=0x2000005B,
    act_grp_addr=0x2000005D,
    slave_grp_addr=0x2000009B,
    s1s2_addr=0x20000066,
    s1s2_btn=0x0800BDDA,
    orig_s1s2_btn=bytes.fromhex("002a08d1054a203213795b1cdbb21371022b00d91171"),
    s1s2_off=4,
    m_off=0x10,
    gr_btn=0x0800631E,
    orig_gr_btn=bytes.fromhex("427e0021002a08d0c37e5b1cdbb2c376032b02d9042a02d0c1760174"),
    orig_gr_tail=bytes.fromhex("0122c276fae7"),
    a9_entry=0x0800A9E0,
    a9_hook_off=0x0A,
    a9_reg=3,
    orig_a9_hook=bytes.fromhex("33460933"),
    gd_start=0x080091A0,
    gr_icon_va=0x08009272,
    orig_gd1=bytes.fromhex(
        "50480078002806d001281bd0022833d003284ed05de00221084604f06bff0221"
        "002004f067ff0021084604f063ff0021022004f05fff0021032004f05bff0221"
        "032044e00121032004f054ff0221084604f050ff0221002004f04cff00210846"
        "04f048ff0021022004f044ff0021012004f040ff02211ae00121032004f03aff"
        "0221084604f036ff0221002004f032ff0121002000e0"
    ),
    orig_gd2=bytes.fromhex(
        "04f02cff0221012004f028ff0121022004f024ff012101200de00121032004f0"
        "1dff0121002004f019ff0021084604f015ff0021022004f011ff"
    ),
    send_a9=0x0800A0F0,
    orig_kdl_cave=bytes.fromhex(
        "35d00edc330008f0c9fa1548b146b144b142b140b13eb13ab138b1b8b136b134"
        "b100222e17d009dc"
    ),
    default_handler=0x080030E7,
    font_p_va=0x00000000,
    font_r_va=0x0800E5A4,
    ee_save_va=0x0800B558,
    ee_save_end=0x0800B832,
    ee_save_extra_bne=False,
    ee_rd_va=0x080056A4,
    ee_wr_va=0x080056B0,
    ee_save_entries=(
        (0x02, 0x04C), (0x03, 0x04D), (0x22, 0x04E), (0x04, 0x078), (0x05, 0x079), (0x06,
        0x07A), (0x07, 0x07B), (0x08, 0x07C), (0x09, 0x07D), (0x0A, 0x07E), (0x0B, 0x07F),
        (0x0C, 0x080), (0x0D, 0x081), (0x0E, 0x082), (0x0F, 0x083), (0x10, 0x042), (0x11,
        0x043), (0x12, 0x055), (0x13, 0x444), (0x14, 0x445), (0x15, 0x446), (0x16, 0x447),
        (0x17, 0x448), (0x18, 0x449), (0x19, 0x44A), (0x1A, 0x44B), (0x1C, 0x05B), (0x1D,
        0x09A), (0x1E, 0x05C), (0x1F, 0x05D), (0x31, 0x066), (0x24, 0x065), (0x2D, 0x088),
        (0x2E, 0x089), (0x2F, 0x08A), (0x30, 0x08B), (0x25, 0x074), (0x26, 0x075), (0x27,
        0x076), (0x28, 0x077), (0x29, 0x084), (0x2A, 0x085), (0x2B, 0x086), (0x2C, 0x087),
    ),
    orig_ee_save_head=bytes.fromhex(
        "7ed1002101700220faf7a0f8b4490978884202d00220faf79ff80320faf796f8"
        "b0490978884202d00320faf795f82220faf78cf8ac490978884202d02220faf7"
        "8bf80420faf782f8a84c2178884202d00420faf781f80520faf778f861788842"
        "02d00520faf778f80620faf76ff8a178884202d00620faf76ff80720faf766f8"
        "e178884202d00720faf766f80820faf75df8974c2178884202d00820faf75cf8"
        "0920faf753f86178884202d00920faf753f80a20faf74af8a178884202d00a20"
        "faf74af80b20faf741f8e178"
    ),
    orig_ee_save_tail28=bytes.fromhex("02d02b20f9f749ff2c20f9f740ffe178884202d02c20f9f740ff70bd"),
)

AR_SPEC = fam.Cc2500ArSpec(
    role="trx",
    ar_ram=0x20000FA0,
    cc_init_va=0x0800DC4A,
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
    set_ch_va=0x0800BCF8,
    orig_set_ch=bytes.fromhex(
        "10b504460d48015d0d2002f0c2f80b482030015d0e2002f0bcf808484030015d"
        "0f2002f0b6f8142001f07eff332002f009f97d20c00001f077ff10bd"
    ),
    freq_tbl_va=0x0800E5B8,
    spi_wr_va=0x0800DF54,
    spi_rd_va=0x0800DF10,
    orig_write_reg=bytes.fromhex("13b5012201a900f060f81cbd"),
    cave2_va=0x0800B624,
    orig_cave2=bytes.fromhex(
        "884202d00b20faf741f80c20faf738f8854c2178884202d00c20faf737f80d20"
        "faf72ef86178884202d00d20faf72ef80e2000e0eae0faf723f8a178884202d0"
        "0e20faf723f80f20faf71af8e178884202d00e20faf71af81020faf711f87349"
        "0978884202d01020faf710f81120faf707f86f490978884202d01120faf706f8"
        "1220f9f7fdff6b490978884202d01220f9f7fcff684d00242246133290b2f9f7"
        "efff295d884202d090b2f9f7efff641ca4b2052cf0d31c20f9f7e2ff5f490978"
        "884202d01c20f9f7e1ff1d20f9f7d8ff5b490978884202d01d20f9f7d7ff1e20"
        "f9f7ceff57490978884202d01e20f9f7cdff1f20f9f7c4ff53490978884202d0"
        "1f20f9f7c3ff3120f9f7baff4f490978884202d03120f9f7b9ff2420f9f7b0ff"
        "4b490978884202d02420f9f7afff2d20f9f7a6ff474c2178884202d02d20f9f7"
        "a5ff2e20f9f79cff6178884202d02e20f9f79cff2f20f9f793ffa178884202d0"
        "2f20f9f793ff3020f9f78affe178884202d03020f9f78aff2520f9f781ff364c"
        "2178884202d02520f9f780ff2620f9f777ff6178884202d02620f9f777ff2720"
        "f9f76effa178884202d02720f9f76eff2820f9f765ffe178884202d02820f9f7"
        "65ff2920f9f75cff244c2178884202d02920f9f75bff2a20f9f752ff61788842"
        "02d02a20f9f752ff2b20f9f749ffa1788842"
    ),
    rx_fifo_va=0x0800DDF0,
    tx_fifo_va=0x0800DE7C,
    arm_1a_va=0x0800AADA,
)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=47457,
    payload_size=47148,
    payload_sha256="06f126adf8dab4c8237ab1d296379f3e7b9393e2ea64af466d3f511ec6f488e9",
    sync_fn=0x0800BD38,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f7f7d6f90446010a042002f09ef8e1b2052002f09af81420"
        "01f062ff332002f0edf87d20c00001f05bff10bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800DE8A,
    write_cmd=0x0800DF3C,
    delay_us=0x0800DC20,
    settings_base=0x20000444,
    id_idx=4,
    flag_idx=5,
    flag_on_value=1,
    flag_label="C.Fn Cd (独立密钥/抗重放)",
    refresh=fam.GateBloSpec(
        dec_addr=0x08004600,
        dec_orig=bytes.fromhex("042a02d1"),
        dec_patched=bytes.fromhex("042a02d3"),
        dec_item_reg=2,
        dec_base_reg=1,
        inc_addr=0x0800873E,
        inc_orig=bytes.fromhex("042802d1"),
        inc_patched=bytes.fromhex("042802d3"),
        inc_item_reg=0,
        inc_base_reg=1,
    ),
    reader_masks=(),
    cfn_max_table_addr=0x0800E540,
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
