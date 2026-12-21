# -*- coding: utf-8 -*-
"""Godox iT32 (王者荣耀版) V1.18 —— 私有密钥（CC2500 16 位硬件同步字）补丁模块。

复用设置菜单 **Trigger Dist（引闪距离）**：
* ``0-30m``（值 ``1``）-> CC2500 同步字 = 私有 ``KEY``（Master 发射与 Receiver 接收双模式生效）；
* ``1-80m``（值 ``0``，出厂默认）-> 原版公式 ``50024 // (ID + 1)``。

不占用 CH 与 ID，双同步字函数（S1 无线同步 + S2 常规设置）均跳转至空闲 ``0xFF`` 代码洞
``0x0809DA00`` 保留全部原版 SCAL/延时尾段；主循环 TX/RX 轮询 hook 实现切档
毫秒级即时生效；旁路 PA 衰减分支保持满功率射频输出。同步通过磁吸 pogo-pin（ID 字节 bit7）联动全部 7 份内嵌 X5 无线热靴子固件，主控与离机链路 100% 一致。
原版固件为 G3 V2.0 容器（内嵌名 ``iT32_V1.18_王者荣耀.bin``），``apply()`` 自动拆封、重算 MD5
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

from families import it32_wz_panel  # noqa: E402
from families.cm4_proii import (  # noqa: E402
    BASE,
    IT_OPTIONS,
    _resolve_original,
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
    "id": 'it32_wz',
    "name": 'Godox iT32 (王者荣耀版)',
    "kind": "flash",
    "model": 'iT32 王者荣耀版',
    "firmware_version": 'V9.1.2',
    "image": "devices/it32_wz/firmware/iT32_V1.18_WZ.bin",
    "base": BASE,
    "sha256": '7b8aad5e5b997dddbe1d8e50d4d76f2351cedbacb483a1ac6f78f8535d8143ea',
    "out_name": 'iT32_V1.18_WZ_key{key:04X}.bin',
    "container_builtin": True,
    "notes": (
        "Settings 轮播新增独立 KEY 磁贴（关 / 开 / 抗重放）与 隐藏光控 开关（完全保留原版 Trigger Dist 引闪距离，零占用）："
        "关(0) -> 原版 50024/(ID+1)；开(1) -> SYNC=KEY^(ID&0x7F)；抗重放(2) -> 12B SPECK-64/128 滚动码 + 白化 + 24位频偏 + ATK 告警。"
        "版本号显示 V9.1.2；全路径(本地 M / 主控 TX / 接收 RX / RF 0xA9)支持 1/1024 动态 FONT_33 防越界显示与 1.1/1 安全满放(RF 0xFE)；"
        "RX 解锁全 16 分组(0..9, A..F)；原版 G3 V2.0 容器等长重算 MD5 封回；磁吸热靴 pogo-pin 同步 bit7 及全部 7 份 X5 子固件同步字。"
    ),
    "options": IT_OPTIONS,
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
    device_id='it32_wz',
    model='iT32 王者荣耀版',
    version='V1.18',
    file_size=921653,
    payload_size=921600,
    file_sha256='7b8aad5e5b997dddbe1d8e50d4d76f2351cedbacb483a1ac6f78f8535d8143ea',
    payload_sha256='5031743fb1581c4942e52f600a9f1de3d10ce075c11992a1b270f352c39cccf9',
    embedded_name='iT32_V1.18_王者荣耀.bin',
    s1=SyncSite10(
        fn=0x08022EC4,
        movw=0x08022ED4,
        resume=0x08022EDE,
        orig10=ORIG_S1_10,
        pre_bl=0x080231B0,
    ),
    s2=SyncSite10(
        fn=0x0802EC8C,
        movw=0x0802EC8E,
        resume=0x0802EC98,
        orig10=ORIG_S2_10,
    ),
    write_reg=0x0803E588,
    delay_us=0x08036DEC,
    cs_wait=0x0803E6CC,
    strobe=0x0803E648,
    post_fn=0x0803DB46,
    settings_addr=0x20001538,
    dist_idx_addr=0x200000D0,
    pa_setter_fn=0x08026924,
    pa_cbz_va=0x0802694A,
    pa_cbz_target=0x08026978,
    poll_tx_va=0x080275BA,
    poll_rx_va=0x080275FA,
    poll_orig_4b=bytes.fromhex('f97af878'),
    poll_base_reg=7,
    poll_cache_off=0x0B,
    poll_mode_off=0x17,
    rf_state_addr=0x20000828,
    cave_addr=0x0809DA00,
    power_note='原版 Manual 下限脉宽 23，TTL 101 项脉宽表底端 12 项锁平在硬件下限 19（差值 <0.25 档），无 1/512 有效硬件余量。',
    pogo_id_va=0x0802875E,
    pogo_id_orig=bytes.fromhex('ae480078'),
    id_ram_addr=0x2000082B,
    x5_subs=(
        X5SubSpec('Sub#0', 0x0A0000, 0x8000, 0x08006740, 0x080022D8, 0x080089B2, 0x08008758, '0c4a10b5411c1046fbf7c6fd0446010a042002f02ef9e1b2052002f02af9142001f0faff332002f083f97d20c00001f0f3ff10bd68c30000', 0x08005EEA),
        X5SubSpec('Sub#1', 0x0A8000, 0x8000, 0x08006B90, 0x080022D8, 0x08008E42, 0x08008BE6, '0c4a10b5411c1046fbf79efb0446010a042002f04ef9e1b2052002f04af9142002f019f8332002f0a3f97d20c00002f012f810bd68c30000', 0x08005FC6),
        X5SubSpec('Sub#2', 0x0B0000, 0x8000, 0x0800617C, 0x080022F4, 0x080084F6, 0x0800829A, '0c4a10b5411c1046fcf7b6f80446010a042002f0b2f9e1b2052002f0aef9142002f07df8332002f007fa7d20c00002f076f810bd68c30000', 0x08005F1E),
        X5SubSpec('Sub#3', 0x0B8000, 0x9000, 0x080071BC, 0x080022F4, 0x0800A246, 0x08009FEA, '0c4a10b5411c1046fbf796f80446010a042003f03af8e1b2052003f036f8142002f005ff332003f08ff87d20c00002f0fefe10bd68c30000', 0x080065D2),
        X5SubSpec('Sub#4', 0x0C1000, 0xA000, 0x08007D74, 0x080022D8, 0x0800B3BE, 0x0800B154, '0c4a10b5411c1046faf7acfa0446010a042003f01afbe1b2052003f016fb142003f0def9332003f077fb7d20c00003f0d7f910bd68c30000', 0x08006ADA),
        X5SubSpec('Sub#5', 0x0CB000, 0x8000, 0x08006B80, 0x080022D8, 0x08008A2A, 0x080087D0, '0c4a10b5411c1046fbf7a6fb0446010a042001f04affe1b2052001f046ff142001f016fe332001f09fff7d20c00001f00ffe10bd68c30000', 0x0800621A),
        X5SubSpec('Sub#6', 0x0D3000, 0x9800, 0x080072E0, 0x080022F4, 0x0800A71E, 0x0800A4C2, '0c4a10b5411c1046fbf704f80446010a042003f014fae1b2052003f010fa142003f0dff8332003f069fa7d20c00003f0d8f810bd68c30000', 0x080066F6),
    ),
    ext=ITExtSpec(
        reset_main_lit_va=0x0800C2AC,
        ext_cave_va=0x0809DAC0,
        ext_cave_size=58688,
        step_m_va=0x0802E6C8,
        step_m_orig4=bytes.fromhex('40b1ff29'),
        mpwr_ram=0x20000B05,
        mode_ram=0x20000AF9,
        hss_ram=0x20000A23,
        cl46_sites=(0x0801D9C8, 0x0801D9FA),
        cl46_loop_sites=(
            (0x0801FDBA, "4ff0460e", "4ff0640e"),
            (0x0801FE1C, "bcf1460f", "bcf1640f"),
            (0x0801FE30, "bcf1460f", "bcf1640f"),
            (0x0801FE92, "bcf1460f", "bcf1640f"),
        ),
        slider_sync_46_va=0x080594BA,
        mp_sites=(
            (0x0800DCE0, bytes.fromhex('30f81100'), 0, 0, 1),
            (0x080177FC, bytes.fromhex('32f81500'), 2, 0, 5),
            (0x0801EB3E, bytes.fromhex('32f81400'), 2, 0, 4),
            (0x0802154C, bytes.fromhex('30f81100'), 0, 0, 1),
            (0x08021F7A, bytes.fromhex('32f81400'), 2, 0, 4),
            (0x08027ABE, bytes.fromhex('32f81300'), 2, 0, 3),
        ),
        vcap_clamp_va=0x080244D4,
        vcap_clamp_orig14=bytes.fromhex('41f27c5188422cbf41f27c5080b2'),
        vcap_clamp_dst_reg=0,
        scale_igbt_fn_va=0x080244C4,
        low20_pulses=(15, 15, 16, 16, 16, 17, 17, 17, 18, 18, 19, 19, 20, 20, 20, 21, 21, 21, 22, 22),
        mtx_hook_va=0x080200A8,
        mtx_orig6=bytes.fromhex('c0f15a0080b2'),
        mtx_done_va=0x080201E2,
        rx_hook_va=0x080212CE,
        rx_orig6=bytes.fromhex('c0f15a0080b2'),
        rx_done_va=0x080213E8,
        dec_flag_off=25,
        sbar_va=0x080561D0,
        sbar_callers=(0x0805BD84, 0x0805E1FA, 0x0805E4EA),
        lv_label_create_va=0x08049FC8,
        lv_label_set_text_va=0x0804AD50,
        lv_label_set_text_fmt_va=0x0804ADCE,
        lv_set_text_font_va=0x080500C8,
        lv_set_text_color_va=0x080500B0,
        lv_color_hex_va=0x08042C40,  # Same RGB565 converter as the adjacent native tiles.
        large_glyphs=True,
        lv_obj_align_va=0x0804BA8E,
        lv_obj_add_flag_va=0x0804B956,
        lv_obj_add_event_cb_va=0x0804B8B4,
        lv_event_get_code_va=0x08047A18,
        font17_va=0x080655D4,
        ver_en_va=0x0805B6F0,
        ver_cn_va=0x0805B748,
        lv_get_glyph_dsc_va=0x08047B9C,
        lv_get_glyph_dsc_fmt_va=0x08047C58,
        lv_get_bitmap_fmt_va=0x08047B5C,
        lv_obj_clear_flag_va=0x0804C282,
        lv_obj_get_child_va=0x0804CD84,
        lv_obj_scroll_to_view_va=0x0804F974,
        lv_set_bg_color_va=0x0804FF8C,
        font_33_va=0x0807AB10,
        font_grp20_va=0x08067E18,
        font_menu24_va=0x080703F8,
        mtx_cl46_va=0x0802005C,
        mtx_dec_font_va=0x08075490,
        rx_cl46_va=0x08021290,
        rx_dec_font_va=0x08090F18,
        car_n_items=-1,
        car_cnt_ram=0x200000DB,
        cur_setting_ram=0x20000B2E,
        car_page_reg=5,
        car_cont_off=0x100,
        car_spacer_off=0xF8,
        car_tile_lbl_off=0xFC,
        car_before_spacer_va=0x0805D940,
        car_create_tile_va=0x08057268,
        car_hook_after_create_va=0x0805DA9E,
        car_scroll_restore_va=0x0805DAC0,
        car_focus_restore_va=0x0805DAB4,
        car_restore_clamp_va=0x0805DAAC,
        car_snap_clamp_va=0x0802BD62,
        car_click_miss_va=0x0802BC70,
        car_click_match_va=0x0802BC2C,
        car_click_same_va=0x0802BC74,
        car_click_done_va=0x0802BC90,
        car_title_fn_va=0x080605B8,
        car_title_settings_ram=0x20001538,
        car_title_ui_ram=0x20001C30,
        lang_idx_ram=0x200000D8,
        photocell_car_idx=-1,
        photocell_idx_ram=0x200000D2,
        photocell_ram=0x20000B83,
        eep_pack_tail_va=0x0801487A,
        eep_pack_tail_orig6=bytes.fromhex('80f84f107047'),
        eep_slot_nibble=True,
        eep_unpack_va=0x08040BDC,
        eep_unpack_orig4=bytes.fromhex('94f84f10'),
        eep_load_pop_va=0x08023842,
        eep_load_pop_orig4=bytes.fromhex('bde8f09f'),
        fac_rst_pop_va=0x0801534C,
        fac_rst_pop_orig4=bytes.fromhex('bde8f08f'),
        eep_ctrl_ram=0x2000081C,
        eep_dirty_off=4,
        eep_load_wire_va=0x00000000,
        eep_load_wire_orig10=bytes.fromhex(''),
        mode_apply_wire_va=0x0801458E,
        san_46_vas=(0x0802E858, 0x0802E87A),
        san_mov46_va=0x00000000,
        eep_san_46_vas=(),
        eep_tail_46_vas=(),
        tcm_46_vas=(0x0802FC86,),
        a9_rx_entry_va=0x08026E36,
        send_a9_vas=(0x08022E44, 0x08022E84),
        rx_grp_ram=0x20000B3B,
        rx_grp_base=-1,
        brand_off_ram=0x200000C9,
        grp_upd_chk_va=0x0802CDB4,
        grp_crt_chk_va=0x0805605C,
        grp_font_lit_va=0x080561C8,
        grp_font_orig_va=0x08078AA4,
        grp_dial_dec_va=0x08014EF0,
        grp_dial_dec_ret_va=0x08014F18,
        grp_dial_inc_va=0x0801DE66,
        grp_dial_inc_ret_va=0x0801DE8A,
        set_ch_va=0x0802EC0C,
        ftbl_f2=0x080624CA,
        ftbl_f1=0x080624EA,
        ftbl_f0=0x0806250A,
        rx_1a_va=0x08022F6C,
        rx_read_va=0x08022F72,
        spi_rx_va=0x0803E5BC,
        tx4_ldbuf_va=0x08030D12,
        tx_buf_ram=0x20000863,
        tx4_dly_va=0x08030D52,
        tx4_v2_ldbuf_va=0x08030D8C,
        tx4_v2_dly_va=0x08030DCC,
        aux_cave_va=0x00000000,
        aux_cave_size=0,
        od11_loop_sites=(
            (0x0801FE22, 'bcf1ff0f01d0', 'bcf1fe0f01d2'),
            (0x0801FE36, 'bcf1ff0f18bf', 'bcf1fe0f38bf'),
            (0x0801FE60, 'bcf1ff0fe2d0', 'bcf1fe0fe2d2'),
            (0x0801FE7E, 'bcf1ff0fd3d0', 'bcf1fe0fd3d2'),
            (0x0801FE98, 'bcf1ff0fc6d0', 'bcf1fe0fc6d2'),
            (0x0801FEAA, 'bcf1ff0f18bf', 'bcf1fe0f38bf'),
        ),
        sony_guard=ITSonyGuardSpec(
            tx_d1_va=0x08028888,
            n_groups=4,
            brand_ram=0x200000BC,
            multi_ram=0x20000B11,
            rx_multi_va=0x0801CE96,
            rx_multi_orig=bytes.fromhex('987a5a2888bf5a2004d8f073142838bf142000d2f073'),
            rx_multi_buf_reg=3,
            rx_multi_st_reg=6,
            rx_m_b5_va=0x0801CF3C,
            rx_m_b3_oncam_va=0x0801CF86,
            rx_m_b3_grpa_va=0x0801CFD2,
            rx_grp_raw_va=0x0801D05A,
            rx_oncam_raw_va=0x0801D0C0,
        ),
    ),
)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    image, log = apply_spec(SPEC, DEVICE, data, key, options=options)
    result, controls = it32_wz_panel.transform(SPEC, DEVICE, image, options)
    return result, log + controls


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    image, checks = it32_wz_panel.restore(SPEC, DEVICE, patched, options)
    if not all(ok for ok, _ in checks):
        return checks
    # Check reconstructed destinations against the exact baseline before
    # the older verifier follows any restored calls in its CPU harness.
    source = _resolve_original(DEVICE)
    if source is None:
        return checks + [(False, "Missing WZ reference image")]
    reference, _ = apply_spec(SPEC, DEVICE, source, key, options=options)
    if image != reference:
        return checks + [(False, "WZ reference differs after removing controls")]
    return checks + verify_spec(SPEC, DEVICE, image, key, options=options)
