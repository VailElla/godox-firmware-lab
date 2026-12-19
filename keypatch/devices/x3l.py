# -*- coding: utf-8 -*-
"""Godox X3-L（Leica 热靴）引闪器 V1.12 —— 私有密钥补丁模块（独立 KEY 触屏磁贴 + 物理长按双模 + v9.1.2）。

基于 `keypatch/families/x3_family.py`：
- 所有关键函数/UI/字库/保存链地址均经全镜像反汇编独立测定；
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
    device_id="x3l",
    name="Godox X3-L (X3 L trigger)",
    model="X3-L",
    firmware_version="V9.1.2",
    image="devices/x3l/firmware/X3_L_v1.12_app.bin",
    sha256="c8b248f5ff5495c8c522908ebcea4d57fef8ac473e2b9989fdf41bde86ddfc2a",
    out_name="X3_L_v1.12_app_key{key:04X}.bin",
    container_name="X3L_v1.12_app_key{key:04X}_container.bin",
    image_size=1_013_468,
    sync_fn=0x080147A0,
    set_channel=0x08014750,
    send_short=0x08011894,
    send_prop=0x08011830,
    write_reg=0x08023488,
    write_cmd=0x08023468,
    delay=0x080231FE,
    low_send_short=0x08017068,
    low_send_prop=0x08016FC8,
    keyscan_fn=0x0800CC18,
    keyscan_long1_cmp=0x0800CCFC,
    keyscan_long2_cmp=0x0800CD5E,
    read_key=0x08022DFC,
    hotshoe_fire=0x080092B4,
    hotshoe_prearm=0x08017014,
    hotshoe_prearm_chk=0x0800933A,
    hotshoe_fallback_19=0x08009396,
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
    dist_cb=0x080117FC,
    lv_get_idx=0x0802ECDA,
    ui_busy_ram=0x200004C4,
    dist_pa_fn=0x080128C0,
    dist_pa_patch=0x080128F4,
    dist_pa_orig=bytes.fromhex("4621"),
    save_wrap=0x08013ABC,
    save_flag_ram=0x20000134,
    save_shadow_ram=0x20000D80,
    cc2500_tx_prep=0x08010B50,
    cc2500_write_txfifo=0x0802347E,
    cc2500_rx_restore=0x08010B08,
    freq_table_addr=0x080452D0,
    lv_font_get_dsc_fn=0x0802AE61,
    lv_font_get_bmp_fn=0x0802AD79,
    lv_font_get_glyph_dsc_api=0x0802ADB2,
    boot_clamp_pop=0x08026592,
    version_table_addr=0x080073D0,
    version_table_orig=b"v0.98\x00\x00\x00v1.37\x00\x00\x00v1.26\x00\x00\x00v1.29\x00\x00\x00v1.22\x00\x00\x00v1.12\x00\x00\x00",
    str_en_addr=0x080ECB74,
    str_cn_addr=0x080ECC54,
    str_on_addr=0x0801153C,
    str_off_addr=0x08011554,
    font_cn_addr=0x08067B58,
    font_en_addr=0x0804EC90,
    page_switch=0x08006F10,
    set_menu_build=0x080147E4,
    set_menu_hook=0x080149D4,
    set_menu_cb=0x080159AC,
    set_menu_cb_cmp=0x080159C8,
    obj_card_fn=0x08006224,
    obj_rect_fn=0x08010AB0,
    lbl_create_fn=0x08025486,
    lv_obj_set_bg_color=0x080314C4,
    lv_obj_set_bg_opa=0x080314DC,
    lv_obj_set_radius=0x080315DE,
    lv_color_rgb=0x08027C80,
    lv_color_white=0x08027F00,
    lv_obj_add_event_cb=0x0802D8C2,
    lv_label_set_text=0x0802D284,
    font_big45_addr=0x0805C934,
    led_inj_base=0x080EF000,
    inj_base=0x080EE000,
    btn_inj_base=0x080EE400,
    ui_inj_base=0x080F3000,
    ui_inj_size=0x1000,
    topbar_hook_bw=0x0800E2C2,
    topbar_hook_bw_orig=bytes.fromhex("2af043b8"),
    topbar_update=0x0803834C,
    topbar_update_pop=0x080384E8,
    lv_obj_is_valid=0x08030300,
    lv_obj_add_flag=0x0802D96A,
    lv_obj_clear_flag=0x0802E21A,
    lv_roller_set_options=0x08031E28,
    lv_roller_set_selected=0x08031F02,
    lv_roller_get_selected=0x08031D90,
    lv_obj_set_style_text_font=0x08031614,
    font_16_addr=0x080488E0,
    font_pwr59_addr=0x080DFCB0,
    format_power=0x0800779C,
    power_step=0x0801A2C8,
    bar_max=0x0800AEA0,
    bar_max_orig=bytes.fromhex("07490a78"),
    bar_pos=0x0800AEC8,
    bar_pos_orig=bytes.fromhex("0f490978"),
    slider_val2pwr=0x0800AD78,
    multi_fmt=0x0800FF60,
    multi_lbl_set1=0x0800FB70,
    multi_lbl_set1_orig=bytes.fromhex("1df088fb"),
    multi_lbl_set2=0x08010894,
    multi_lbl_set2_orig=bytes.fromhex("1cf0f6fc"),
    minpwr_opts_hook=0x08015CAC,
    minpwr_sel_bl=0x08015EFA,
    minpwr_sel_bl_orig=bytes.fromhex("1cf002f8"),
    min_power_cb=0x08015F70,
    step_cb=0x08015FF4,
    reset_settings=0x08007420,
    boot_clamp_fn=0x080262D8,
    boot_clamp_pwr=0x08026378,
    boot_clamp_step=0x08026484,
    all_dec_chk=0x0801B60A,
    all_inc_chk=0x0801B6D2,
    all_step_top1=0x0800A576,
    all_step_top1_orig=bytes.fromhex("49b20ff0a6fe88f80100"),
    all_step_top2=0x0800A7AE,
    calc_all_headroom=0x080095F8,
    all_step_top2_orig=bytes.fromhex("49b20ff08afd88f80100"),
)

DEVICE = x3_family.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return x3_shutter.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return x3_shutter.verify(SPEC, patched, key, options=options)
