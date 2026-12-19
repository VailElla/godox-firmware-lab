# -*- coding: utf-8 -*-
"""Godox X3-F（Fujifilm 热靴）引闪器 V1.21 —— 私有密钥补丁模块（独立 KEY 触屏磁贴 + 物理长按双模 + v9.1.2）。

基于 `keypatch/families/x3_family.py`：
- 主固件区（0x08004800..0x080F7FFF）与 X3-S V1.25 逐字节一致，仅 0x080F8000 起热靴子固件为 Fuji 版；
- 100% 保留原版「设置 → 引闪距离 (Trigger Dist: 0-30m / 1-100m)」及其原生 CC2500 PA 衰减行为；
- 默认启用 `touch_ui=True` + `led_mgr=True`：在设置网格独立新增「LED灯 / LED Lamp」（全 16 组 ALL/A..F/0..9）
  与「KEY模式 / KEY Mode（KEY ON / KEY OFF）」磁贴，独立持久化至影子区 `0x20000E09` (`save_shadow+0x89`)；
- 长按拨轮/M/C（PA9, mask 0x200）≈1.5s 与独立触屏页、主屏顶部金色 KEY 徽章 100% 实时联动；
- 机内设备信息页固件版本表原位更新为 `v9.1.2`（8B 槽零移位）。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import x3_family, x3_shutter  # noqa: E402

RAM_DIST = x3_family.RAM_DIST
LEGACY_KEY_ON_FLAG_RAM = x3_family.LEGACY_KEY_ON_FLAG_RAM
KEY_ON_FLAG_RAM = 0x20000E09
KEY_ON_VAL = x3_family.KEY_ON_VAL
KEY_OFF_VAL = x3_family.KEY_OFF_VAL

SPEC = x3_family.X3Spec(
    device_id="x3f",
    name="Godox X3-F (X3 F trigger)",
    model="X3-F",
    firmware_version="V9.1.2",
    image="devices/x3f/firmware/X3_F_v1.21_app.bin",
    sha256="b6ae2e80a1ac053414f27eb77965661f8fdf8781b01922260e19c2dbe28c8889",
    out_name="X3_F_v1.21_app_key{key:04X}.bin",
    container_name="X3F_v1.21_app_key{key:04X}_container.bin",
    image_size=1_016_340,
    sync_fn=0x0801474C,
    set_channel=0x080146FC,
    send_short=0x0801184C,
    send_prop=0x080117E8,
    write_reg=0x08023428,
    write_cmd=0x08023408,
    delay=0x0802319E,
    low_send_short=0x08017014,
    low_send_prop=0x08016F74,
    keyscan_fn=0x0800CBD0,
    keyscan_long1_cmp=0x0800CCB4,
    keyscan_long2_cmp=0x0800CD16,
    read_key=0x08022D9C,
    hotshoe_fire=0x0800926C,
    hotshoe_prearm=0x08016FC0,
    hotshoe_prearm_chk=0x080092F2,
    hotshoe_fallback_19=0x0800934E,
    prearm_flag_ram=0x20000149,
    id_ram=0x20000055,
    id_off_flag_ram=0x20000143,
    tx_gate_ram=0x20000146,
    tx_buf_ram=0x20000152,
    key_on_flag_ram=KEY_ON_FLAG_RAM,
    legacy_key_on_flag_ram=LEGACY_KEY_ON_FLAG_RAM,
    ram_dist=RAM_DIST,
    btn_cnt16_ram=0x20001096,
    btn_streak_ram=0x20001098,
    dist_cb=0x080117B4,
    lv_get_idx=0x0802EC7A,
    ui_busy_ram=0x200004C4,
    dist_pa_fn=0x0801286C,
    dist_pa_patch=0x080128A0,
    dist_pa_orig=bytes.fromhex("4621"),
    save_wrap=0x08013A68,
    save_flag_ram=0x20000134,
    save_shadow_ram=0x20000D80,
    cc2500_tx_prep=0x08010B08,
    cc2500_write_txfifo=0x0802341E,
    cc2500_rx_restore=0x08010AC0,
    freq_table_addr=0x08045270,
    lv_font_get_dsc_fn=0x0802AE01,
    lv_font_get_bmp_fn=0x0802AD19,
    lv_font_get_glyph_dsc_api=0x0802AD52,
    boot_clamp_pop=0x08026532,
    version_table_addr=0x080073D0,
    version_table_orig=b"v0.98\x00\x00\x00v1.37\x00\x00\x00v1.25\x00\x00\x00v1.27\x00\x00\x00v1.21\x00\x00\x00v1.11\x00\x00\x00",
    str_en_addr=0x080ECB14,
    str_cn_addr=0x080ECBF4,
    str_on_addr=0x080114F4,
    str_off_addr=0x0801150C,
    font_cn_addr=0x08067AF8,
    font_en_addr=0x0804EC30,
    page_switch=0x08006F10,
    set_menu_build=0x08014790,
    set_menu_hook=0x08014980,
    set_menu_cb=0x08015958,
    set_menu_cb_cmp=0x08015974,
    obj_card_fn=0x08006224,
    obj_rect_fn=0x08010A68,
    lbl_create_fn=0x08025426,
    lv_obj_set_bg_color=0x08031464,
    lv_obj_set_bg_opa=0x0803147C,
    lv_obj_set_radius=0x0803157E,
    lv_color_rgb=0x08027C20,
    lv_color_white=0x08027EA0,
    lv_obj_add_event_cb=0x0802D862,
    lv_label_set_text=0x0802D224,
    font_big45_addr=0x0805C8D4,
    led_inj_base=0x080EF000,
    inj_base=0x080EE000,
    btn_inj_base=0x080EE400,
    ui_inj_base=0x080F3000,
    ui_inj_size=0x1000,
    topbar_hook_bw=0x0800E27A,
    topbar_hook_bw_orig=bytes.fromhex("2af037b8"),
    topbar_update=0x080382EC,
    topbar_update_pop=0x08038488,
    # ---- 顶栏图标等间隙重排（2026-12-15 移植）----
    # ★ 实测：顶栏创建函数 0x0800DF00..0x0800E27A 与 X3-S **逐字节相同**（890 B 零差异），
    #   句柄表 0x200422F8、坐标立即数（43/78/204/172/138/239/267/299）、
    #   6 个图标资源描述符（0x0806E280 等）全部同址 => 几何参数原样复用。
    topbar_reflow=True,
    topbar_icon_geom=(
        ("ic138", 0x0C, 138, 25, 0),
        ("ic172", 0x10, 172, 22, 1),
        ("ic204", 0x08, 204, 27, 1),
        ("ic239", 0x14, 239, 16, 0),
        ("ic267", 0x18, 267, 23, 0),
    ),
    topbar_batt_x=299,
    topbar_batt_box_w=30,
    topbar_key_x=112,
    topbar_key_w=38,
    topbar_icon_gap=8,
    topbar_gap_to_key=3,
    topbar_reflow_align_fn=0x0802DA2C,
    topbar_reflow_ram=0x20012B40,
    topbar_handle_tab=0x200422F8,
    topbar_hide68_flag=0x2000005A,
    topbar_hideB_flag=0x200003DC,
    # ---- 设备信息页「Battery: NN%」行（2026-12-15 移植）----
    # ★★ parent 取 **r7**：构建函数 0x08006FDC `mov r7,r0`，全函数 18 处 `mov r0,r7`；
    #    绝不读 [0x2000050C]（该对象在 0x08014B6E 被 lv_obj_clean 清空）。
    devinfo_build_fn=0x08006FD8,
    devinfo_build_hook=0x08007348,
    devinfo_build_hook_orig=bytes.fromhex("04b02046"),
    devinfo_build_resume=0x0800734C,
    devinfo_frame_hook=0x0801526C,
    devinfo_frame_hook_orig=bytes.fromhex("f0790028"),
    devinfo_frame_resume=0x08015274,
    devinfo_frame_zero_target=0x08014B0A,
    devinfo_page_ram=0x2000050C,
    devinfo_lbl_ram=0x20012B00,
    devinfo_last_ram=0x20012B04,
    devinfo_buf_ram=0x20012B08,
    devinfo_permille_ram=0x20012B20,
    devinfo_permille_hook=0x08005E94,
    devinfo_permille_hook_orig=bytes.fromhex("43490a78"),
    devinfo_permille_resume=0x08005E98,
    devinfo_x_ofs=20,
    devinfo_y_ofs=144,
    devinfo_font_addr=0x0804EC30,
    devinfo_inj_base=0x080F5A00,
    devinfo_inj_size=0x600,
    devinfo_parent_reg=7,
    # ★ batt_snprintf 必须保留：设备信息页电量行共用原版 snprintf。
    #   实测 0x08004C48 起 16 B 与 X3-S / X3-C / X3-L / X3-N / X3-O **逐字节相同**。
    batt_snprintf=0x08004C48,
    batt_gate_ram=0x20000068,                    # 原版 permille 钩重放所读门控字节（literal@0x08005FA4）
    batt_ratio_hook=0,                           # 顶栏电量数字停用（沿用 X3-S 决策）
    batt_ratio_hook_orig=bytes.fromhex("43490a78"),
    lv_obj_is_valid=0x080302A0,
    lv_obj_add_flag=0x0802D90A,
    lv_obj_clear_flag=0x0802E1BA,
    lv_roller_set_options=0x08031DC8,
    lv_roller_set_selected=0x08031EA2,
    lv_roller_get_selected=0x08031D30,
    lv_obj_set_style_text_font=0x080315B4,
    font_16_addr=0x08048880,
    font_pwr59_addr=0x080DFC50,
    format_power=0x0800779C,
    power_step=0x0801A274,
    bar_max=0x0800AE58,
    bar_max_orig=bytes.fromhex("07490a78"),
    bar_pos=0x0800AE80,
    bar_pos_orig=bytes.fromhex("0f490978"),
    slider_val2pwr=0x0800AD30,
    multi_fmt=0x0800FF18,
    multi_lbl_set1=0x0800FB28,
    multi_lbl_set1_orig=bytes.fromhex("1df07cfb"),
    multi_lbl_set2=0x0801084C,
    multi_lbl_set2_orig=bytes.fromhex("1cf0eafc"),
    minpwr_opts_hook=0x08015C58,
    minpwr_sel_bl=0x08015EA6,
    minpwr_sel_bl_orig=bytes.fromhex("1bf0fcff"),
    min_power_cb=0x08015F1C,
    step_cb=0x08015FA0,
    reset_settings=0x08007420,
    boot_clamp_fn=0x08026278,
    boot_clamp_pwr=0x08026318,
    boot_clamp_step=0x08026424,
    all_dec_chk=0x0801B5B6,
    all_inc_chk=0x0801B67E,
    all_step_top1=0x0800A52E,
    all_step_top1_orig=bytes.fromhex("49b20ff0a0fe88f80100"),
    all_step_top2=0x0800A766,
    calc_all_headroom=0x080095B0,
    all_step_top2_orig=bytes.fromhex("49b20ff084fd88f80100"),
)

DEVICE = x3_family.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return x3_shutter.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return x3_shutter.verify(SPEC, patched, key, options=options)
