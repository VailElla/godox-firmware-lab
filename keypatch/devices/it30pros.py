# -*- coding: utf-8 -*-
"""Godox iT30Pro S V1.07 —— 私有密钥（CC2500 16 位硬件同步字）补丁模块。

复用设置菜单 **Trigger Dist（引闪距离）**：
* ``0-30m``（值 ``1``）-> CC2500 同步字 = 私有 ``KEY``（Master 发射与 Receiver 接收双模式生效）；
* ``1-100m``（值 ``0``，出厂默认）-> 原版公式 ``50024 // (ID + 1)``。

不占用 CH 与 ID，双同步字函数（S1 无线同步 + S2 常规设置）均跳转至空闲 ``0xFF`` 代码洞
``0x080B3600`` 保留全部原版 SCAL/延时尾段；主循环 TX/RX 轮询 hook 实现切档
毫秒级即时生效；旁路 PA 衰减分支保持满功率射频输出。
原版固件为 G3 V2.0 容器（内嵌名 ``iT30ProSiT30SV480S_V1.07.bin``），``apply()`` 自动拆封、重算 MD5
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
    ITSonyGuardSpec,
    ORIG_S1_10,
    ORIG_S2_10,
    SyncSite10,
    X5SubSpec,
    apply_spec,
    verify_spec,
)

DEVICE = {
    "id": 'it30pros',
    "name": 'Godox iT30Pro S',
    "kind": "flash",
    "model": 'iT30Pro S',
    "firmware_version": 'V9.1.2',
    "image": "devices/it30pros/firmware/iT30ProS_V1.07.bin",
    "base": BASE,
    "sha256": 'f54deb64665cadb4927bfdf74553402cd33b6f392c3e74a5129bc2377fd16f55',
    "out_name": 'iT30ProS_V9.1.2_key{key:04X}.bin',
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
    device_id='it30pros',
    model='iT30Pro S',
    version='V1.07',
    file_size=688182,
    payload_size=688128,
    file_sha256='f54deb64665cadb4927bfdf74553402cd33b6f392c3e74a5129bc2377fd16f55',
    payload_sha256='fbe3e344da96be298c3f0eba72764e0abd3cb14ba36915800778ce1dd581e0bb',
    embedded_name='iT30ProSiT30SV480S_V1.07.bin',
    s1=SyncSite10(
        fn=0x080187F4,
        movw=0x08018804,
        resume=0x0801880E,
        orig10=ORIG_S1_10,
        pre_bl=0x08018AD4,
    ),
    s2=SyncSite10(
        fn=0x080213E4,
        movw=0x080213E6,
        resume=0x080213F0,
        orig10=ORIG_S2_10,
    ),
    write_reg=0x0802F5BC,
    delay_us=0x08028048,
    cs_wait=0x0802F708,
    strobe=0x0802F67C,
    post_fn=0x0802E9FA,
    settings_addr=0x20000F18,
    dist_idx_addr=None,
    pa_setter_fn=0x0801B6A0,
    pa_cbz_va=0x0801B6C6,
    pa_cbz_target=0x0801B6F4,
    poll_tx_va=0x0801C05E,
    poll_rx_va=0x0801C09A,
    poll_orig_4b=bytes.fromhex('b17af078'),
    poll_base_reg=6,
    poll_cache_off=0x0A,
    poll_mode_off=0x15,
    rf_state_addr=0x200003D8,
    cave_addr=0x080B3600,
    power_note='原版 Manual 表底端 5 项及 TTL 101 项表底端 25 项均锁平在 IGBT 硬件最小脉宽 25，物理上限已达 1/128。',
    pogo_id_va=None,
    pogo_id_orig=None,
    id_ram_addr=None,
    x5_subs=(),
    ext=ITExtSpec(
        reset_main_lit_va=0x0800C2A4,
        ext_cave_va=0x080A0000,
        # The single-group panel occupies part of the erased range below
        # 0x080A8000. This upper boundary is the native TTL routine.
        ext_cave_size=0x8000,
        step_m_va=0x08020E40,
        step_m_orig4=bytes.fromhex('40b1ff29'),
        mpwr_ram=0x2000058C,
        mode_ram=0x20000580,
        hss_ram=0x2000056B,
        cl46_sites=(0x08014FEC,),
        slider_sync_46_va=0x08049048,
        mp_sites=(
            (0x0801C424, bytes.fromhex('3cf81410'), 12, 1, 4),
        ),
        vcap_clamp_va=0x0801C442,
        vcap_clamp_orig14=bytes.fromhex('41f27c5188422cbf41f27c5181b2'),
        vcap_clamp_dst_reg=1,
        scale_igbt_fn_va=0,
        low20_pulses=(16, 16, 17, 17, 18, 18, 19, 19, 20, 20, 21, 21, 22, 22, 22, 23, 23, 23, 24, 24),
        mtx_hook_va=0x08016C30,
        mtx_orig6=bytes.fromhex('c0f15a0080b2'),
        mtx_done_va=0x08016D6A,
        rx_hook_va=0x08017916,
        rx_orig6=bytes.fromhex('c0f15a0080b2'),
        rx_done_va=0x08017A30,
        dec_flag_off=12,
        sbar_va=0x08046248,
        sbar_callers=(0x0804B01A, 0x0804CD42, 0x0804D02E),
        lv_label_create_va=0x0803AC04,
        lv_label_set_text_va=0x0803B978,
        lv_label_set_text_fmt_va=0x0803B9EE,
        lv_set_text_font_va=0x08040C90,
        lv_set_text_color_va=0x08040C78,
        lv_color_hex_va=0x080338E4,
        lv_obj_align_va=0x0803C69A,
        lv_obj_add_flag_va=0x0803C562,
        lv_obj_add_event_cb_va=0x0803C4C4,
        lv_event_get_code_va=0x08038698,
        font17_va=0x08053198,
        ver_en_va=0x0804AB80,
        ver_cn_va=0x0804ABD0,
        lv_get_glyph_dsc_va=0x08038816,
        lv_get_glyph_dsc_fmt_va=0x080388C8,
        lv_get_bitmap_fmt_va=0x080387DC,
        lv_obj_clear_flag_va=0x0803CE8A,
        lv_obj_get_child_va=0x0803D98C,
        lv_obj_scroll_to_view_va=0x0804053C,
        lv_set_bg_color_va=0x08040B54,
        font_33_va=0x08066F98,
        font_grp20_va=0x08055248,
        font_menu24_va=0x0805D5A4,
        mtx_cl46_va=0x08016BE4,
        mtx_dec_font_va=0x080619F4,
        rx_cl46_va=0x080178D8,
        rx_dec_font_va=0x080986F4,
        car_n_items=12,
        car_cnt_ram=0x00000000,
        cur_setting_ram=0x200005B3,
        car_page_reg=4,
        car_cont_off=0xD0,
        car_spacer_off=0xC8,
        car_tile_lbl_off=0xCC,
        car_before_spacer_va=0x0804C8C4,
        car_create_tile_va=0x08046F2C,
        car_hook_after_create_va=0x0804CA58,
        car_scroll_restore_va=0x0804CA70,
        car_focus_restore_va=0x00000000,
        car_restore_clamp_va=0x00000000,
        car_snap_clamp_va=0x0801F1F2,
        car_click_miss_va=0x0801F124,
        car_click_match_va=0x0801F12C,
        car_click_same_va=0x0801F138,
        car_click_done_va=0x0801F160,
        car_title_fn_va=0x0804EC74,
        car_title_settings_ram=0x20000F18,
        car_title_ui_ram=0x2000159C,
        lang_idx_ram=0x00000000,
        photocell_car_idx=1,
        photocell_idx_ram=0x00000000,
        photocell_ram=0x20000605,
        eep_pack_tail_va=0x0800E186,
        eep_pack_tail_orig6=bytes.fromhex('80f84f107047'),
        eep_slot_nibble=True,
        eep_unpack_va=0x080318D6,
        eep_unpack_orig4=bytes.fromhex('90f84f00'),
        eep_load_pop_va=0x08019144,
        eep_load_pop_orig4=bytes.fromhex('bde8f09f'),
        fac_rst_pop_va=0x0800EA04,
        fac_rst_pop_orig4=bytes.fromhex('bde8f08f'),
        eep_ctrl_ram=0x200003CC,
        eep_dirty_off=3,
        eep_load_wire_va=0x08019320,
        eep_load_wire_orig10=bytes.fromhex('2d4b093119708af81610'),
        mode_apply_wire_va=0x0800DF2C,
        san_46_vas=(0x08016A6E, 0x08016A94, 0x08016AA0, 0x08020FD0, 0x08020FDA),
        san_mov46_va=0x00000000,
        eep_san_46_vas=(),
        eep_tail_46_vas=(0x0801936A,),
        tcm_46_vas=(0x080222CA,),
        a9_rx_entry_va=0x0801BB8A,
        send_a9_vas=(0x08018748,),
        rx_grp_ram=0x200005C1,
        rx_grp_base=1,
        brand_off_ram=0x00000000,
        grp_upd_chk_va=0x0801FDEC,
        grp_crt_chk_va=0x08046116,
        grp_font_lit_va=0x08046240,
        grp_font_orig_va=0x0806501C,
        grp_dial_dec_va=0x0800E704,
        grp_dial_dec_ret_va=0x0800E71E,
        grp_dial_inc_va=0x08015390,
        grp_dial_inc_ret_va=0x080153AE,
        set_ch_va=0x08021364,
        ftbl_f2=0x08050780,
        ftbl_f1=0x080507A0,
        ftbl_f0=0x080507C0,
        rx_1a_va=0x0801889C,
        rx_read_va=0x080188A2,
        spi_rx_va=0x0802F5F0,
        tx4_ldbuf_va=0x080231F6,
        tx_buf_ram=0x2000040B,
        tx4_dly_va=0x08023234,
        tx4_v2_ldbuf_va=0x00000000,
        tx4_v2_dly_va=0x00000000,
        aux_cave_va=0x00000000,
        aux_cave_size=0,
        sony_guard=ITSonyGuardSpec(
            tx_d1_va=0x0801CCD6,
            n_groups=4,
            brand_ram=0,
            multi_ram=0x20000598,
            rx_multi_va=0x08014C36,
            rx_multi_orig=bytes.fromhex('b87a5a2888bf5a2004d8e873142838bf142000d2e873'),
            rx_multi_buf_reg=7,
            rx_multi_st_reg=5,
            rx_m_store_va=0x08014CBA,
            rx_m_store_orig4=bytes.fromhex('187081e0'),
            rx_m_done_va=0x08014DC2,
            rx_m_hi_va=0x08014DD4,
            rx_grp_va=0x08014D7A,
            rx_grp_orig=bytes.fromhex('5a2988bf5a2104eb40025170'),
        ),
    ),
)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return apply_spec(SPEC, DEVICE, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return verify_spec(SPEC, DEVICE, patched, key, options=options)
