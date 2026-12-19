# -*- coding: utf-8 -*-
"""Godox X3-O（Olympus / Panasonic 热靴）引闪器 V1.09 —— 私有密钥补丁模块（独立 KEY 触屏磁贴 + 物理长按双模 + v9.1.2）。

基于 `keypatch/families/x3_family.py`：
- 本版（V1.09）部分 RAM 变量相对 X3-S/N/F 平移 -4 字节：`SAVE_SHADOW_RAM=0x20000D7C`，独立持久化 KEY 字节为 `0x20000E05`；
- 100% 保留原版「设置 → 引闪距离 (Trigger Dist: 0-30m / 1-100m)」及其原生 PA(0x3E) 衰减（`0x8D`）；
- 默认启用 `touch_ui=True` + `led_mgr=True`：在设置网格独立新增「LED灯 / LED Lamp」（全 16 组 ALL/A..F/0..9）
  与「KEY模式 / KEY Mode（KEY ON / KEY OFF）」磁贴；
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
KEY_ON_FLAG_RAM = 0x20000E05
KEY_ON_VAL = x3_family.KEY_ON_VAL
KEY_OFF_VAL = x3_family.KEY_OFF_VAL

SPEC = x3_family.X3Spec(
    device_id="x3o",
    name="Godox X3-O (X3 O trigger)",
    model="X3-O",
    firmware_version="V9.1.2",
    image="devices/x3o/firmware/X3_O_v1.09_APP.bin",
    sha256="bf75182a1525695797ef405c35efa1a492af156d4a87e6a9f87773599e938396",
    out_name="X3_O_v1.09_APP_key{key:04X}.bin",
    container_name="X3O_v1.09_APP_key{key:04X}_container.bin",
    image_size=1_011_672,
    sync_fn=0x08014714,
    set_channel=0x080146C4,
    send_short=0x0801180C,
    send_prop=0x080117A8,
    write_reg=0x080233E4,
    write_cmd=0x080233C4,
    delay=0x0802315A,
    low_send_short=0x08016FD0,
    low_send_prop=0x08016F30,
    keyscan_fn=0x0800CB9C,
    keyscan_long1_cmp=0x0800CC80,
    keyscan_long2_cmp=0x0800CCE2,
    read_key=0x08022D58,
    hotshoe_fire=0x0800923C,
    hotshoe_prearm=0x08016F7C,
    hotshoe_prearm_chk=0x080092BE,
    hotshoe_prearm_chk_orig=bytes.fromhex("307850b3"),
    hotshoe_fallback_19=0x08009318,
    prearm_flag_ram=0x20000145,
    id_ram=0x20000055,
    id_off_flag_ram=0x2000013F,
    tx_gate_ram=0x20000142,
    tx_buf_ram=0x2000014E,
    key_on_flag_ram=KEY_ON_FLAG_RAM,
    legacy_key_on_flag_ram=LEGACY_KEY_ON_FLAG_RAM,
    ram_dist=RAM_DIST,
    btn_cnt16_ram=0x20001096,
    btn_streak_ram=0x20001098,
    dist_cb=0x08011774,
    lv_get_idx=0x0802EC36,
    ui_busy_ram=0x200004C0,
    dist_pa_fn=0x0801282C,
    dist_pa_patch=0x08012860,
    dist_pa_orig=bytes.fromhex("8d21"),
    save_wrap=0x08013A30,
    save_flag_ram=0x20000130,
    save_shadow_ram=0x20000D7C,
    cc2500_tx_prep=0x08010AC8,
    cc2500_write_txfifo=0x080233DA,
    cc2500_rx_restore=0x08010A80,
    freq_table_addr=0x0804522C,
    lv_font_get_dsc_fn=0x0802ADBD,
    lv_font_get_bmp_fn=0x0802ACD5,
    lv_font_get_glyph_dsc_api=0x0802AD0E,
    boot_clamp_pop=0x080264EE,
    version_table_addr=0x080073A8,
    version_table_orig=b"v0.97\x00\x00\x00v1.35\x00\x00\x00v1.22\x00\x00\x00v1.19\x00\x00\x00v1.09\x00\x00\x00",
    str_en_addr=0x080ECAD0,
    str_cn_addr=0x080ECBB0,
    str_on_addr=0x080114B4,
    str_off_addr=0x080114CC,
    font_cn_addr=0x08067AB4,
    font_en_addr=0x0804EBEC,
    page_switch=0x08006F0C,
    set_menu_build=0x08014758,
    set_menu_hook=0x08014948,
    set_menu_cb=0x08015920,
    set_menu_cb_cmp=0x0801593C,
    obj_card_fn=0x08006220,
    obj_rect_fn=0x08010A28,
    lbl_create_fn=0x080253E2,
    lv_obj_set_bg_color=0x08031420,
    lv_obj_set_bg_opa=0x08031438,
    lv_obj_set_radius=0x0803153A,
    lv_color_rgb=0x08027BDC,
    lv_color_white=0x08027E5C,
    lv_obj_add_event_cb=0x0802D81E,
    lv_label_set_text=0x0802D1E0,
    font_big45_addr=0x0805C890,
    led_inj_base=0x080EF000,
    inj_base=0x080EE000,
    btn_inj_base=0x080EE400,
    ui_inj_base=0x080F3000,
    ui_inj_size=0x1000,
    min_power_ram=0x200003DC,
    step_mode_ram=0x200003DD,
    dec_mode_ram=0x20000481,
    grp_ram=0x20000B64,
    topbar_hook_bw=0x0800E246,
    topbar_hook_bw_orig=bytes.fromhex("2af02fb8"),
    topbar_update=0x080382A8,
    topbar_update_pop=0x08038444,
    # ---- 顶栏图标等间隙重排（2026-12-15 移植）----
    # ★ x3o 顶栏函数 0x0800E0D4..0x0800E246（比 x3s 短，仅段内指令密度不同）：
    #   8 条坐标立即数（43/78/204/172/138/239/267/299）**逐条一致**；
    #   句柄表 **0x200422F4**（比 x3s 小 4）；align 0x0802D9E8；图标资源整体 -0x44。
    # ★★ 可见性模型与 x3s/x3c 不同：ic138 **无条件创建**（无 flag 分支），
    #   仅 ic172(0x2000005A, ==0 显示) 与 ic204(0x200003DC[+0xb]==1 隐藏) 受控。
    #   => 存在「5 个可移动图标全可见」的真实可达态（ic138+ic172+ic204+ic239+ic267），
    #      由实现的 count==5 回退原厂契约覆盖（读对象自身 flags，与可见性来源无关）。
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
    topbar_reflow_align_fn=0x0802D9E8,
    topbar_reflow_ram=0x20012B40,
    topbar_handle_tab=0x200422F4,                # ★ 比 x3s/x3c/x3f/x3l/x3n 小 4
    topbar_hide68_flag=0x2000005A,
    topbar_hideB_flag=0x200003DC,
    # ---- 设备信息页「Battery: NN%」行（2026-12-15 移植）----
    # ★★★ parent 取 **r6**（不是 r7！）：构建函数 0x08006FD8 `mov r6,r0`，
    #    与 X3-C 同一套函数体；若套用 x3s 的 r7 模板，parent 会取到无关值
    #    → 重演「三行都在、升级按钮整块空白」。
    devinfo_build_fn=0x08006FD4,
    devinfo_build_hook=0x0800731E,
    devinfo_build_hook_orig=bytes.fromhex("04b02046"),
    devinfo_build_resume=0x08007322,
    # ★ 每帧段 0x08015234（比 x3s 早 0x38），r0==0 分支目标 0x08014AD2。
    devinfo_frame_hook=0x08015234,
    devinfo_frame_hook_orig=bytes.fromhex("f0790028"),
    devinfo_frame_resume=0x0801523C,
    devinfo_frame_zero_target=0x08014AD2,
    devinfo_page_ram=0x2000050C,
    devinfo_lbl_ram=0x20012B00,
    devinfo_last_ram=0x20012B04,
    devinfo_buf_ram=0x20012B08,
    devinfo_permille_ram=0x20012B20,
    devinfo_permille_hook=0x08005E90,
    devinfo_permille_hook_orig=bytes.fromhex("43490a78"),
    devinfo_permille_resume=0x08005E94,
    devinfo_x_ofs=20,
    devinfo_y_ofs=144,
    devinfo_font_addr=0x0804EBEC,                # font_en（ink 实测 'Battery: 100%'=172.81px 同全系）
    devinfo_inj_base=0x080F5A00,
    devinfo_inj_size=0x600,
    devinfo_parent_reg=6,                        # ★★ 与 X3-C 同：页面根容器在 r6
    # ★ batt_snprintf 16 B 与全系逐字节同；门控 literal 同 0x20000068。
    batt_snprintf=0x08004C48,
    batt_gate_ram=0x20000068,
    batt_ratio_hook=0,
    batt_ratio_hook_orig=bytes.fromhex("43490a78"),
    lv_obj_is_valid=0x0803025C,
    lv_obj_add_flag=0x0802D8C6,
    lv_obj_clear_flag=0x0802E176,
    lv_roller_set_options=0x08031D84,
    lv_roller_set_selected=0x08031E5E,
    lv_roller_get_selected=0x08031CEC,
    lv_obj_set_style_text_font=0x08031570,
    font_16_addr=0x0804883C,
    font_pwr59_addr=0x080DFC0C,
    format_power=0x0800776C,
    power_step=0x0801A230,
    bar_max=0x0800AE28,
    bar_max_orig=bytes.fromhex("07490a78"),
    bar_pos=0x0800AE50,
    bar_pos_orig=bytes.fromhex("0f490978"),
    slider_val2pwr=0x0800AD00,
    multi_fmt=0x0800FEE8,
    multi_lbl_set1=0x0800FAF8,
    multi_lbl_set1_orig=bytes.fromhex("1df072fb"),
    multi_lbl_set2=0x0801080C,
    multi_lbl_set2_orig=bytes.fromhex("1cf0e8fc"),
    minpwr_opts_hook=0x08015C20,
    minpwr_sel_bl=0x08015E6E,
    minpwr_sel_bl_orig=bytes.fromhex("1bf0f6ff"),
    min_power_cb=0x08015EE4,
    step_cb=0x08015F68,
    reset_settings=0x080073F0,
    boot_clamp_fn=0x08026234,
    boot_clamp_pwr=0x080262D4,
    boot_clamp_step=0x080263E0,
    all_dec_chk=0x0801B572,
    all_inc_chk=0x0801B63A,
    all_step_top1=0x0800A4FE,
    all_step_top1_orig=bytes.fromhex("49b20ff096fe88f80100"),
    all_step_top2=0x0800A736,
    calc_all_headroom=0x08009580,
    all_step_top2_orig=bytes.fromhex("49b20ff07afd88f80100"),
)

DEVICE = x3_family.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return x3_shutter.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return x3_shutter.verify(SPEC, patched, key, options=options)
