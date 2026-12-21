# -*- coding: utf-8 -*-
"""Godox iT30Pro L V1.01 —— 私有密钥（CC2500 16 位硬件同步字）补丁模块。

复用设置菜单 **Trigger Dist（引闪距离）**：
* ``0-30m``（值 ``1``）-> CC2500 同步字 = 私有 ``KEY``（Master 发射与 Receiver 接收双模式生效）；
* ``1-100m``（值 ``0``，出厂默认）-> 原版公式 ``50024 // (ID + 1)``。

不占用 CH 与 ID，双同步字函数（S1 无线同步 + S2 常规设置）均跳转至空闲 ``0xFF`` 代码洞
``0x080B0800`` 保留全部原版 SCAL/延时尾段；主循环 TX/RX 轮询 hook 实现切档
毫秒级即时生效；旁路 PA 衰减分支保持满功率射频输出。
原版固件为 G3 V2.0 容器（内嵌名 ``iT30ProL_V1.01.bin``），``apply()`` 自动拆封、重算 MD5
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
    "id": 'it30prol',
    "name": 'Godox iT30Pro L',
    "kind": "flash",
    "model": 'iT30Pro L',
    "firmware_version": 'V9.1.2',
    "image": "devices/it30prol/firmware/iT30ProL_V1.01.bin",
    "base": BASE,
    "sha256": 'c2ff69653a063d888b77bea478fd56461832b020e82600b18c6c935224d06820',
    "out_name": 'iT30ProL_V9.1.2_key{key:04X}.bin',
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
    device_id='it30prol',
    model='iT30Pro L',
    version='V1.01',
    file_size=688172,
    payload_size=688128,
    file_sha256='c2ff69653a063d888b77bea478fd56461832b020e82600b18c6c935224d06820',
    payload_sha256='0bee5d651fb6e6a3b1c6c03a3bf4a7f441d7fe83ee969b9f58dd0aaad2aa4efc',
    embedded_name='iT30ProL_V1.01.bin',
    s1=SyncSite10(
        fn=0x08018820,
        movw=0x08018830,
        resume=0x0801883A,
        orig10=ORIG_S1_10,
        pre_bl=0x08018AF8,
    ),
    s2=SyncSite10(
        fn=0x08020CE0,
        movw=0x08020CE2,
        resume=0x08020CEC,
        orig10=ORIG_S2_10,
    ),
    write_reg=0x0802EFB8,
    delay_us=0x080279FC,
    cs_wait=0x0802F104,
    strobe=0x0802F078,
    post_fn=0x0802E3F6,
    settings_addr=0x20000F18,
    dist_idx_addr=None,
    pa_setter_fn=0x0801B750,
    pa_cbz_va=0x0801B776,
    pa_cbz_target=0x0801B7A4,
    poll_tx_va=0x0801C098,
    poll_rx_va=0x0801C0D0,
    poll_orig_4b=bytes.fromhex('b17af078'),
    poll_base_reg=6,
    poll_cache_off=0x0A,
    poll_mode_off=0x15,
    rf_state_addr=0x200003D8,
    cave_addr=0x080B0800,
    power_note='原版 Manual 表底端 5 项及 TTL 101 项表底端 25 项均锁平在 IGBT 硬件最小脉宽 25，物理上限已达 1/128。',
    pogo_id_va=None,
    pogo_id_orig=None,
    id_ram_addr=None,
    x5_subs=(),
    ext=ITExtSpec(
        reset_main_lit_va=0x0800C2A4,
        ext_cave_va=0x080B08C0,
        ext_cave_size=14144,
        step_m_va=0x0802073C,
        step_m_orig4=bytes.fromhex('40b1ff29'),
        mpwr_ram=0x20000590,
        mode_ram=0x20000584,
        hss_ram=0x20000570,
        cl46_sites=(0x08014C10,),
        slider_sync_46_va=0x08048C48,
        mp_sites=(
            (0x08015BE0, bytes.fromhex('3cf81410'), 12, 1, 4),
        ),
        vcap_clamp_va=0x08015BFE,
        vcap_clamp_orig14=bytes.fromhex('41f27c5188422cbf41f27c5181b2'),
        vcap_clamp_dst_reg=1,
        scale_igbt_fn_va=0,
        low20_pulses=(16, 16, 17, 17, 18, 18, 19, 19, 20, 20, 21, 21, 22, 22, 22, 23, 23, 23, 24, 24),
        mtx_hook_va=0x08016D04,
        mtx_orig6=bytes.fromhex('c0f15a0080b2'),
        mtx_done_va=0x08016E3E,
        rx_hook_va=0x08017942,
        rx_orig6=bytes.fromhex('c0f15a0080b2'),
        rx_done_va=0x08017A5C,
        dec_flag_off=12,
        sbar_va=0x08045E4C,
        sbar_callers=(0x0804AC16, 0x0804C866, 0x0804CB52),
        lv_label_create_va=0x0803A638,
        lv_label_set_text_va=0x0803B3AC,
        lv_label_set_text_fmt_va=0x0803B422,
        lv_set_text_font_va=0x080406C4,
        lv_set_text_color_va=0x080406AC,
        lv_color_hex_va=0x08033318,
        lv_obj_align_va=0x0803C0CE,
        lv_obj_add_flag_va=0x0803BF96,
        lv_obj_add_event_cb_va=0x0803BEF8,
        lv_event_get_code_va=0x080380CC,
        font17_va=0x08052CA0,
        ver_en_va=0x0804A77C,
        ver_cn_va=0x0804A7CC,
        lv_get_glyph_dsc_va=0x0803824A,
        lv_get_glyph_dsc_fmt_va=0x080382FC,
        lv_get_bitmap_fmt_va=0x08038210,
        lv_obj_clear_flag_va=0x0803C8BE,
        lv_obj_get_child_va=0x0803D3C0,
        lv_obj_scroll_to_view_va=0x0803FF70,
        lv_set_bg_color_va=0x08040588,
        font_33_va=0x08066AA0,
        font_grp20_va=0x08054D50,
        font_menu24_va=0x0805D0AC,
        mtx_cl46_va=0x08016CB8,
        mtx_dec_font_va=0x080614FC,
        rx_cl46_va=0x08017904,
        rx_dec_font_va=0x080981FC,
        car_n_items=11,
        car_cnt_ram=0x00000000,
        cur_setting_ram=0x200005B6,
        car_page_reg=4,
        car_cont_off=0xD0,
        car_spacer_off=0xC8,
        car_tile_lbl_off=0xCC,
        car_before_spacer_va=0x0804C3F2,
        car_create_tile_va=0x08046B30,
        car_hook_after_create_va=0x0804C50C,
        car_scroll_restore_va=0x0804C524,
        car_focus_restore_va=0x00000000,
        car_restore_clamp_va=0x00000000,
        car_snap_clamp_va=0x0801EBAA,
        car_click_miss_va=0x0801EADC,
        car_click_match_va=0x0801EAE4,
        car_click_same_va=0x0801EAF0,
        car_click_done_va=0x0801EB18,
        car_title_fn_va=0x0804E798,
        car_title_settings_ram=0x20000F18,
        car_title_ui_ram=0x2000159C,
        lang_off=8,
        photocell_car_idx=1,
        photocell_idx_ram=0x00000000,
        photocell_ram=0x20000607,
        eep_pack_tail_va=0x0800DFC2,
        eep_pack_tail_orig6=bytes.fromhex('80f84e107047'),
        eep_slot_nibble=False,
        eep_unpack_va=0x080312E8,
        eep_unpack_orig4=bytes.fromhex('90f84e00'),
        eep_load_pop_va=0x08019158,
        eep_load_pop_orig4=bytes.fromhex('bde8f09f'),
        fac_rst_pop_va=0x0800E822,
        fac_rst_pop_orig4=bytes.fromhex('bde8f08f'),
        eep_ctrl_ram=0x200003CC,
        eep_dirty_off=3,
        eep_load_wire_va=0x08019334,
        eep_load_wire_orig10=bytes.fromhex('2d4b093119708af81610'),
        mode_apply_wire_va=0x0800DD70,
        san_46_vas=(0x08016B42, 0x08016B68, 0x08016B74, 0x080208CC, 0x080208D6),
        san_mov46_va=0x00000000,
        eep_san_46_vas=(),
        eep_tail_46_vas=(0x0801937E,),
        tcm_46_vas=(0x08021BC6,),
        a9_rx_entry_va=0x0801BC1A,
        send_a9_vas=(0x08018774,),
        rx_grp_ram=0x200005C3,
        rx_grp_base=1,
        brand_off_ram=0x00000000,
        grp_upd_chk_va=0x0801F790,
        grp_crt_chk_va=0x08045D1A,
        grp_font_lit_va=0x08045E44,
        grp_font_orig_va=0x08064B24,
        grp_dial_dec_va=0x0800E53C,
        grp_dial_dec_ret_va=0x0800E556,
        grp_dial_inc_va=0x08014FB4,
        grp_dial_inc_ret_va=0x08014FD2,
        set_ch_va=0x08020C60,
        ftbl_f2=0x08050288,
        ftbl_f1=0x080502A8,
        ftbl_f0=0x080502C8,
        rx_1a_va=0x080188C8,
        rx_read_va=0x080188CE,
        spi_rx_va=0x0802EFEC,
        tx4_ldbuf_va=0x08022AFA,
        tx_buf_ram=0x2000040B,
        tx4_dly_va=0x08022B38,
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
