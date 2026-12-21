# -*- coding: utf-8 -*-
"""Godox iT30Pro O V1.01 —— 私有密钥（CC2500 16 位硬件同步字）补丁模块。

复用设置菜单 **Trigger Dist（引闪距离）**：
* ``0-30m``（值 ``1``）-> CC2500 同步字 = 私有 ``KEY``（Master 发射与 Receiver 接收双模式生效）；
* ``1-100m``（值 ``0``，出厂默认）-> 原版公式 ``50024 // (ID + 1)``。

不占用 CH 与 ID，双同步字函数（S1 无线同步 + S2 常规设置）均跳转至空闲 ``0xFF`` 代码洞
``0x080B0300`` 保留全部原版 SCAL/延时尾段；主循环 TX/RX 轮询 hook 实现切档
毫秒级即时生效；旁路 PA 衰减分支保持满功率射频输出。
原版固件为 G3 V2.0 容器（内嵌名 ``iT30ProO_V1.01.bin``），``apply()`` 自动拆封、重算 MD5
并等长封回（``container_builtin=True``）。

共用引擎：``keypatch/families/cm4_proii.py``（Cortex-M4 真实基址 ``0x0800C000``）。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import lighting  # noqa: E402
from families.it30pros_gr import OPTION as TX_GR_SCROLL  # noqa: E402
from families.cm4_proii import (  # noqa: E402
    BASE,
    IT_OPTIONS,
    IT30ProSpec,
    ITExtSpec,
    ORIG_S1_10,
    ORIG_S2_10,
    SyncSite10,
    X5SubSpec,
    apply_spec,
    verify_spec,
)

DEVICE = {
    "id": 'it30proo',
    "name": 'Godox iT30Pro O',
    "kind": "flash",
    "model": 'iT30Pro O',
    "firmware_version": 'V9.1.2',
    "image": "devices/it30proo/firmware/iT30ProO_V1.01.bin",
    "base": BASE,
    "sha256": 'e79a76931020e9ac15b10fe73706ff32571db577d284ad2bc08e2ca25347e8d1',
    "out_name": 'iT30ProO_V9.1.2_key{key:04X}.bin',
    "container_builtin": True,
    "notes": (
        "Settings 轮播新增独立 KEY 磁贴（关 / 开 / 抗重放）与 隐藏光控 开关（完全保留原版 Trigger Dist 引闪距离，零占用）："
        "关(0) -> 原版 50024/(ID+1)；开(1) -> SYNC=KEY^(ID&0x7F)；抗重放(2) -> 12B SPECK-64/128 滚动码 + 白化 + 24位频偏 + ATK 告警。"
        "版本号显示 V9.1.2；全路径(本地 M / 主控 TX / 接收 RX / RF 0xA9)支持 1/1024 动态 FONT_33 防越界显示与 1.1/1 安全满放(RF 0xFE)；"
        "RX 解锁全 16 分组(0..9, A..F)；原版 G3 V2.0 容器等长重算 MD5 封回。"
    ),
    "options": [*IT_OPTIONS, TX_GR_SCROLL, lighting.option("control", "dual")],
    "usage": {
        "on": "Settings 轮播滑至独立 KEY 磁贴居中点击循环 关 -> 开 -> 抗重放；或直接点击主屏状态栏 STD/KEY/AR 胶囊",
        "tip": "完全保留原版 Trigger Dist 引闪距离，不占 CH/ID；Settings 另有独立 OPT 磁贴一键隐藏并关闭光控 S1/S2",
        "toggle": "独立 KEY 磁贴或主屏状态栏胶囊循环 关 / 开 / 抗重放（毫秒级即时重配 CC2500，同时清除 ATK 告警）",
        "on_state": "开: SYNC=KEY^(ID&0x7F)；抗重放: TX/RX 全链路 12B SPECK-64/128 滚动码 + 白化 + 私钥频偏 + 禁 0x1A 盲闪",
        "off_state": "恢复原版 50024/(ID+1) 同步字与标准 4B 帧",
        "indicator": "主屏状态栏零豆腐块 金色 KEY / 青色 AR / 红色 ATK 告警徽标；版本显示 V9.1.2；1/1024 动态缩字不越界",
        "side_effect": "无（原版 Trigger Dist 引闪距离与 PA 功率控制 100% 原版保留）",
        "persistence": "是（独立持久化至 Flash EEPROM 0x4F 槽，恢复出厂复位为 关/显示光控）",
    },
}

SPEC = IT30ProSpec(
    device_id='it30proo',
    model='iT30Pro O',
    version='V1.01',
    file_size=688172,
    payload_size=688128,
    file_sha256='e79a76931020e9ac15b10fe73706ff32571db577d284ad2bc08e2ca25347e8d1',
    payload_sha256='d8c9498810024fad2ab94d2daf561b0db43c66cd8cd415fd54c89ac62618a31e',
    embedded_name='iT30ProO_V1.01.bin',
    s1=SyncSite10(
        fn=0x080189C0,
        movw=0x080189D0,
        resume=0x080189DA,
        orig10=ORIG_S1_10,
        pre_bl=0x08018CA0,
    ),
    s2=SyncSite10(
        fn=0x08020F60,
        movw=0x08020F62,
        resume=0x08020F6C,
        orig10=ORIG_S2_10,
    ),
    write_reg=0x0802F1AC,
    delay_us=0x08027C38,
    cs_wait=0x0802F2F8,
    strobe=0x0802F26C,
    post_fn=0x0802E5EA,
    settings_addr=0x20000F10,
    dist_idx_addr=None,
    pa_setter_fn=0x0801B8C0,
    pa_cbz_va=0x0801B8E6,
    pa_cbz_target=0x0801B914,
    poll_tx_va=0x0801C1FC,
    poll_rx_va=0x0801C234,
    poll_orig_4b=bytes.fromhex('b17af078'),
    poll_base_reg=6,
    poll_cache_off=0x0A,
    poll_mode_off=0x15,
    rf_state_addr=0x200003D8,
    cave_addr=0x080B0300,
    power_note='原版 Manual 表底端 5 项及 TTL 101 项表底端 25 项均锁平在 IGBT 硬件最小脉宽 25，物理上限已达 1/128。',
    pogo_id_va=None,
    pogo_id_orig=None,
    id_ram_addr=None,
    x5_subs=(),
    ext=ITExtSpec(
        reset_main_lit_va=0x0800C2A4,
        ext_cave_va=0x080B03C0,
        ext_cave_size=15424,
        step_m_va=0x080209BC,
        step_m_orig4=bytes.fromhex('40b1ff29'),
        mpwr_ram=0x20000584,
        mode_ram=0x20000578,
        hss_ram=0x20000564,
        cl46_sites=(0x08014D28,),
        slider_sync_46_va=0x08048C40,
        mp_sites=(
            (0x08017E3C, bytes.fromhex('3cf81410'), 12, 1, 4),
        ),
        vcap_clamp_va=0x08017E5A,
        vcap_clamp_orig14=bytes.fromhex('41f27c5188422cbf41f27c5181b2'),
        vcap_clamp_dst_reg=1,
        scale_igbt_fn_va=0,
        low20_pulses=(16, 16, 17, 17, 18, 18, 19, 19, 20, 20, 21, 21, 22, 22, 22, 23, 23, 23, 24, 24),
        mtx_hook_va=0x0801696C,
        mtx_orig6=bytes.fromhex('c0f15a0080b2'),
        mtx_done_va=0x08016AA6,
        rx_hook_va=0x0801759E,
        rx_orig6=bytes.fromhex('c0f15a0080b2'),
        rx_done_va=0x080176B8,
        dec_flag_off=12,
        sbar_va=0x08045E54,
        sbar_callers=(0x0804AC0E, 0x0804C85E, 0x0804CB4A),
        lv_label_create_va=0x0803A810,
        lv_label_set_text_va=0x0803B584,
        lv_label_set_text_fmt_va=0x0803B5FA,
        lv_set_text_font_va=0x0804089C,
        lv_set_text_color_va=0x08040884,
        lv_color_hex_va=0x080334F0,
        lv_obj_align_va=0x0803C2A6,
        lv_obj_add_flag_va=0x0803C16E,
        lv_obj_add_event_cb_va=0x0803C0D0,
        lv_event_get_code_va=0x080382A4,
        font17_va=0x08052C9C,
        ver_en_va=0x0804A774,
        ver_cn_va=0x0804A7C4,
        lv_get_glyph_dsc_va=0x08038422,
        lv_get_glyph_dsc_fmt_va=0x080384D4,
        lv_get_bitmap_fmt_va=0x080383E8,
        lv_obj_clear_flag_va=0x0803CA96,
        lv_obj_get_child_va=0x0803D598,
        lv_obj_scroll_to_view_va=0x08040148,
        lv_set_bg_color_va=0x08040760,
        font_33_va=0x08066A9C,
        font_grp20_va=0x08054D4C,
        font_menu24_va=0x0805D0A8,
        mtx_cl46_va=0x08016920,
        mtx_dec_font_va=0x080614F8,
        rx_cl46_va=0x08017560,
        rx_dec_font_va=0x080981F8,
        car_n_items=11,
        car_cnt_ram=0x00000000,
        cur_setting_ram=0x200005AA,
        car_page_reg=4,
        car_cont_off=0xD0,
        car_spacer_off=0xC8,
        car_tile_lbl_off=0xCC,
        car_before_spacer_va=0x0804C3EA,
        car_create_tile_va=0x08046B38,
        car_hook_after_create_va=0x0804C504,
        car_scroll_restore_va=0x0804C51C,
        car_focus_restore_va=0x00000000,
        car_restore_clamp_va=0x00000000,
        car_snap_clamp_va=0x0801EC6A,
        car_click_miss_va=0x0801EB9C,
        car_click_match_va=0x0801EBA4,
        car_click_same_va=0x0801EBB0,
        car_click_done_va=0x0801EBD8,
        car_title_fn_va=0x0804E790,
        car_title_settings_ram=0x20000F10,
        car_title_ui_ram=0x20001594,
        lang_off=8,
        photocell_car_idx=1,
        photocell_idx_ram=0x00000000,
        photocell_ram=0x200005FD,
        eep_pack_tail_va=0x0800E122,
        eep_pack_tail_orig6=bytes.fromhex('80f84e107047'),
        eep_slot_nibble=False,
        eep_unpack_va=0x080314E4,
        eep_unpack_orig4=bytes.fromhex('90f84e00'),
        eep_load_pop_va=0x08019304,
        eep_load_pop_orig4=bytes.fromhex('bde8f09f'),
        fac_rst_pop_va=0x0800E982,
        fac_rst_pop_orig4=bytes.fromhex('bde8f08f'),
        eep_ctrl_ram=0x200003CC,
        eep_dirty_off=3,
        eep_load_wire_va=0x080194E0,
        eep_load_wire_orig10=bytes.fromhex('2d4b093018708af81600'),
        mode_apply_wire_va=0x0800DEC6,
        san_46_vas=(0x080167AA, 0x080167D0, 0x080167DC, 0x08020B4C, 0x08020B56),
        san_mov46_va=0x00000000,
        eep_san_46_vas=(),
        eep_tail_46_vas=(0x0801952A,),
        tcm_46_vas=(0x08021E42,),
        a9_rx_entry_va=0x0801BDAA,
        send_a9_vas=(0x08018914,),
        rx_grp_ram=0x200005B7,
        rx_grp_base=1,
        brand_off_ram=0x00000000,
        grp_upd_chk_va=0x0801F850,
        grp_crt_chk_va=0x08045D22,
        grp_font_lit_va=0x08045E4C,
        grp_font_orig_va=0x08064B20,
        grp_dial_dec_va=0x0800E69C,
        grp_dial_dec_ret_va=0x0800E6B6,
        grp_dial_inc_va=0x080150CC,
        grp_dial_inc_ret_va=0x080150EA,
        set_ch_va=0x08020EE0,
        ftbl_f2=0x0805026C,
        ftbl_f1=0x0805028C,
        ftbl_f0=0x080502AC,
        rx_1a_va=0x08018A68,
        rx_read_va=0x08018A6E,
        spi_rx_va=0x0802F1E0,
        tx4_ldbuf_va=0x08022D6E,
        tx_buf_ram=0x2000040B,
        tx4_dly_va=0x08022DAC,
        tx4_v2_ldbuf_va=0x00000000,
        tx4_v2_dly_va=0x00000000,
        aux_cave_va=0x00000000,
        aux_cave_size=0,
    ),
)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return apply_spec(SPEC, DEVICE, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return verify_spec(SPEC, DEVICE, patched, key, options=options)
