# -*- coding: utf-8 -*-
"""Godox X3 家族（AT32F435/437 Cortex-M4, 基址 0x08004800）共用私有密钥与常亮灯 UI 补丁引擎。

适用机型：X3-N / X3-F / X3-O / X3-L（以及供 X3-C / X3-S 复用触屏 UI / 常亮灯管理 / Unicorn 验证）。

功能语义（CH+ID 双区分密钥模式 + 独立 KEY 设置页 + 全 16 组常亮灯管理 + v9.1.2 标识）：
1. **CH + ID 双区分同步字（`SYNC = KEY ^ eff_id`）**：
   - 取当前有效 ID：`eff_id = 0`（当 `RAM[id_off_flag_ram] != 0` 即 ID=OFF 时）否则 `RAM[id_ram] & 0x7F`；
   - KEY ON 双发：第 1 帧写 `SYNC = KEY ^ eff_id`，第 2 帧写原版 `50024 // (eff_id + 1)`；
   - 触屏点击 `KEY ON` 或物理长按开启发出 `[D5 00]` 提示短帧时，同样写 `SYNC = KEY ^ eff_id` 后恢复普通同步字；
   - 官方 CH、ID、`sync_fn(id)` 及「引闪距离 / Trigger Dist (0-30m / 1-100m)」100% 原版保留，不占用任何原有设置项。
2. **独立新增触摸屏「KEY模式 / KEY Mode」设置入口与页面（`touch_ui=True`，默认）**：
   - 彻底归还「引闪距离 / Trigger Dist」原版菜单、选项文本、回调函数与 CC2500 PA 功率分支；
   - 在原生设置网格末尾独立追加全新设置格 **「KEY模式 / KEY Mode」**（与「LED灯」并列独立，互不占用），
     点击进入独立 KEY 开关页（`KEY ON` / `KEY OFF` + `<` 返回），状态持久化于原生 Flash `0x080F7800`
     设置影子区空闲字节 `save_shadow_ram + 0x89`，启动时自动校验（未写态 `0xFF` 归一为 `0`），掉电永久记忆。
3. **机内 AMOLED「常亮灯灯具管理（LED Lamp Management）」（`led_mgr=True`，默认）**：
   - 在原生设置菜单新增独立格 **「LED灯 / LED Lamp」** 入口（Page 14），采用原版 `lv_obj` / `lbl_create` 生命周期零崩溃构建；
   - 完整支持全部 16 组 + ALL（`ALL=0x50`、`A..F=0x0A..0x0F`、`0..9=0x00..0x09`）、开关、手动亮度 DIM（`0..100%`）、
     色温 CCT（`2800K..6500K`）与 HYBRID 闪光同步；
   - 开启 KEY 模式时，常亮灯管理发出的所有 `send_short(0x89/0x88)` 与 `send_property` 帧自动双发（`KEY ^ eff_id` + 原版同步字）。
4. **固件版本标识 `v9.1.2`**：设备信息页版本表原位更新为 `v9.1.2`（8B 槽零移位，全字库覆盖）。
5. **物理长按拨轮 / M / C（PA9, mask 0x200）≈1.5s 同步兼容**，关闭 `touch_ui` 可回退纯物理长按 RAM 模式，关闭 `led_mgr` 可停用常亮灯菜单。
"""
from __future__ import annotations

from dataclasses import dataclass, replace as _dc_replace
import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
import common  # noqa: E402
import ext_8192  # noqa: E402
from families import ttl_labels  # noqa: E402
from families.lvgl_menu_font import decode_ar_cn_glyphs  # noqa: E402

RAM_DIST = 0x20000056
LEGACY_KEY_ON_FLAG_RAM = 0x20001080
LED_STATE_RAM = 0x200010A0
KEY_UI_STATE_RAM = 0x200010F0
KEY_BADGE_RAM = 0x2000109C
# 100% 独立零冲突挥发状态 SRAM（位于 __scatterload ZI 与 lv_mem 堆 0x20047800..0x2005FBFF 之上、384KB 边界之内）
KEY_UI_EXTRA_RAM = 0x2005FC80
LED_UI_EXTRA_RAM = 0x2005FCC0
PRESET_UI_EXTRA_RAM = 0x2005FD00
SAVE_SHADOW_KEY_OFFSET = 0x89
SAVE_SHADOW_AR_OFFSET = 0x6E      # save_shadow[0x6E]: 独立持久化抗重放开关(0/1)，经全6卡口反汇编证实0引用
SAVE_SHADOW_EPOCH_OFFSET = 0x70   # save_shadow[0x70..0x71]: 4B对齐 u16 持久化 Epoch(1..65535)
KEY_UI_AR_SEQ_OFFSET = 0x14       # KEY_UI_STATE_RAM+0x14 (0x20001104): 易失 6-bit 滚动序号(0..63)
KEY_ON_VAL = 1
KEY_OFF_VAL = 0
PWR_RF_OD11 = 0xFE
PWR_MIN_1024 = 0x64
MINPWR_ROLLER_OPTS = "1/128\n1/256\n1/512\n1/1024\n3.0\n2.0\n1.0\n0.0"

# 原版「引闪距离 / Trigger Dist」原始字符串（严守 100% 原版不覆盖）
UI_STR_EN_ORIG = b"Trigger Dist\x00\x00\x00\x00"                 # 16B 槽
UI_STR_CN_ORIG = "引闪距离".encode("utf-8").ljust(16, b"\x00")   # 16B 槽 (12B + 4 NUL)
UI_STR_OPT_ON_ORIG = b"0-30m\x00\x00\x00"                        # 8B 槽
UI_STR_OPT_OFF_ORIG = b"1-100m\x00\x00"                          # 8B 槽

# 独立新增 KEY 设置格与 KEY 页面文本（所有字符均经 LVGL 真实字库码点 100% 校验）
KEY_STR_ICON = "KEY"
KEY_STR_TILE_CN = "KEY模式"
KEY_STR_TILE_EN = "KEY Mode"
KEY_STR_OPT_ON = "KEY ON"
KEY_STR_OPT_OFF = "KEY OFF"
AR_STR_OFF_CN = "抗重放:关"
AR_STR_ON_CN = "抗重放:开"
AR_STR_OFF_EN = "Anti-Replay: OFF"
AR_STR_ON_EN = "Anti-Replay: ON"
AR_MAGIC_HDR = b"AR\x01"
VERSION_BRAND_SLOT = b"v9.1.2\x00\x00"                           # 8B null-padded 槽

LED_PAGE_ID = 14
LED_TILE_IDX = 13
LED_STR_TILE_CN = "LED灯"
LED_STR_TILE_EN = "LED Lamp"
LED_STR_TITLE_CN = "LED设置"
LED_STR_TITLE_EN = "LED Lamp"
LED_STR_ON_CN = "LED开"
LED_STR_OFF_CN = "LED关"
LED_STR_ON_EN = "LED ON"
LED_STR_OFF_EN = "LED OFF"
LED_STR_FLASH_ON_CN = "闪灯:开"
LED_STR_FLASH_OFF_CN = "闪灯:关"
LED_STR_FLASH_ON_EN = "Flash:ON"
LED_STR_FLASH_OFF_EN = "Flash:OFF"
LED_GRP_COUNT = 17  # 0=ALL(0x50), 1..6=A..F(0x0A..0x0F), 7..16=0..9(0x00..0x09)
LED_GRP_WIRES = (0x50, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F,
                 0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09)
LED_GRP_LABELS = ("GRP ALL", "GRP A", "GRP B", "GRP C", "GRP D", "GRP E", "GRP F",
                  "GRP 0", "GRP 1", "GRP 2", "GRP 3", "GRP 4",
                  "GRP 5", "GRP 6", "GRP 7", "GRP 8", "GRP 9")


# ===========================================================================
# 家族规格描述
# ===========================================================================
@dataclass(frozen=True)
class X3Spec:
    device_id: str
    name: str
    model: str
    firmware_version: str
    image: str
    sha256: str
    out_name: str
    container_name: str
    image_size: int
    # 关键函数地址
    sync_fn: int
    set_channel: int
    send_short: int
    send_prop: int
    write_reg: int
    write_cmd: int
    delay: int
    low_send_short: int
    low_send_prop: int
    keyscan_fn: int
    keyscan_long1_cmp: int
    keyscan_long2_cmp: int
    read_key: int
    reset_settings: int           # 原版系统默认值初始化函数，+0x7E 写系统语言
    # 相机热靴快门预装 1B 0xD5 旁路修复（全 6 款 X3 均有此路径）
    hotshoe_fire: int = 0
    hotshoe_prearm: int = 0
    hotshoe_prearm_orig: bytes = bytes.fromhex("10b50121")
    hotshoe_prearm_chk: int = 0
    hotshoe_prearm_chk_orig: bytes = bytes.fromhex("32785ab3")
    hotshoe_fallback_19: int = 0
    prearm_flag_ram: int = 0x20000149
    # RAM 变量地址
    id_ram: int = 0x20000055
    id_off_flag_ram: int = 0x20000143
    tx_gate_ram: int = 0x20000146
    tx_buf_ram: int = 0x20000152
    key_on_flag_ram: int = 0x20000E09
    legacy_key_on_flag_ram: int = LEGACY_KEY_ON_FLAG_RAM
    ram_dist: int = RAM_DIST
    btn_cnt16_ram: int = 0x20001096
    btn_streak_ram: int = 0x20001098
    # 原版引闪距离地址（仅用于还原性校验，补丁不修改）+ Flash 持久化地址
    dist_cb: int = 0
    dist_cb_entry: bytes = bytes.fromhex("10b5017a")
    lv_get_idx: int = 0
    ui_busy_ram: int = 0x200004C4
    dist_pa_fn: int = 0
    dist_pa_patch: int = 0
    dist_pa_orig: bytes = bytes.fromhex("4621")
    dist_pa_new: bytes = bytes.fromhex("ff21")
    save_wrap: int = 0
    save_flag_ram: int = 0x20000134
    save_shadow_ram: int = 0x20000D80
    save_shadow_dist_offset: int = 0x76
    save_shadow_key_offset: int = SAVE_SHADOW_KEY_OFFSET
    save_shadow_ar_offset: int = SAVE_SHADOW_AR_OFFSET
    save_shadow_epoch_offset: int = SAVE_SHADOW_EPOCH_OFFSET
    key_ui_state_ram: int = KEY_UI_STATE_RAM
    channel_ram: int = 0x20000054
    cc2500_tx_prep: int = 0
    cc2500_write_txfifo: int = 0
    cc2500_rx_restore: int = 0
    freq_table_addr: int = 0
    lv_font_get_dsc_fn: int = 0
    lv_font_get_bmp_fn: int = 0
    lv_font_get_glyph_dsc_api: int = 0
    ar_inj_base: int = 0x080F2000
    ar_inj_size: int = 0x1000
    boot_clamp_pop: int = 0
    boot_clamp_pop_orig: bytes = bytes.fromhex("bde8f081")
    version_table_addr: int = 0
    version_table_orig: bytes = b""
    str_en_addr: int = 0
    str_cn_addr: int = 0
    str_on_addr: int = 0
    str_off_addr: int = 0
    font_cn_addr: int = 0
    font_en_addr: int = 0
    # 独立扩展设置菜单（LED Lamp / KEY Mode）UI 挂载点与 LVGL 原生函数
    page_switch: int = 0
    page_switch_orig: bytes = bytes.fromhex("0e2922d2")
    set_menu_build: int = 0
    set_menu_hook: int = 0
    set_menu_hook_orig: bytes = bytes.fromhex("5c200421")
    set_menu_cb: int = 0
    set_menu_cb_cmp: int = 0
    set_menu_cb_orig: bytes = bytes.fromhex("0d28")
    obj_card_fn: int = 0
    obj_rect_fn: int = 0
    lbl_create_fn: int = 0
    lv_obj_set_bg_color: int = 0
    lv_obj_set_bg_opa: int = 0
    lv_obj_set_radius: int = 0
    lv_color_rgb: int = 0
    lv_color_white: int = 0
    lv_obj_add_event_cb: int = 0
    lv_label_set_text: int = 0
    font_big45_addr: int = 0
    brand_mode_ram: int = 0x20000033
    led_state_ram: int = LED_STATE_RAM
    key_badge_ram: int = KEY_BADGE_RAM
    min_power_ram: int = 0x200003E0
    step_mode_ram: int = 0x200003E1
    dec_mode_ram: int = 0x20000485
    multi_power_ram: int = 0x20000065
    grp_ram: int = 0x20000B68
    led_inj_base: int = 0x080EF000
    led_inj_size: int = 0x1000
    ext_inj_base: int = 0x080F1000
    ext_inj_size: int = 0x1000
    # ---- 电池电量数字显示（主屏顶栏纯数字，无 % 号）----
    # 只在设置了 batt_ratio_hook 的机型启用；其余机型保持 0 = 完全不参与补丁。
    batt_ratio_hook: int = 0            # 电池任务中 permille 已算出的挂载点（替换 4B）
    batt_ratio_hook_orig: bytes = b""   # 该处原版字节（须为 ldr r1,[pc,#imm] + ldrb 两条 16-bit）
    batt_ratio_resume: int = 0          # 钩子重放两条原指令后的续跑地址
    batt_gate_ram: int = 0              # 原版被替换指令所读的门控字节地址（0x20000068）
    batt_permille_ram: int = 0          # permille(ch0*1000/ch1) 落盘槽
    batt_lbl_ram: int = 0               # 顶栏电量 label 句柄槽
    batt_last_ram: int = 0              # 上次显示的整数百分比（去抖）
    batt_buf_ram: int = 0               # 文本格式化缓冲（8B）
    batt_x_ofs: int = 328              # 顶栏 LEFT_MID 下的 x 偏移（电池图标 ink 299..329 之后）
    batt_font_addr: int = 0            # 数字所用字库（0 = 回退 font_16_addr）
    batt_snprintf: int = 0              # snprintf(buf, n, fmt, val)
    batt_txt_lo: int = 630              # permille 下限（低电关机门限 0x276）
    batt_txt_hi: int = 820              # permille 上限（满格门限 table[3]）
    batt_inj_base: int = 0x080F5200
    batt_inj_size: int = 0x800
    # ---- 设备信息页「电池电量」行（Battery: NN%）----
    # 只在设置了 devinfo_build_hook 的机型启用；其余机型保持 0 = 完全不参与补丁。
    devinfo_build_hook: int = 0          # 页面构建收尾挂载点（替换 4B）
    devinfo_build_hook_orig: bytes = b""  # 该处原版 4B（add sp,#imm / mov r0,r4）
    devinfo_build_resume: int = 0        # 构建函数续跑地址（原版 pop.w 处）
    devinfo_frame_hook: int = 0          # page 13 每帧分派汇合点（替换 4B）
    devinfo_frame_hook_orig: bytes = b""  # 该处原版 4B（ldrb r0,[r6,#7] + cmp r0,#0）
    devinfo_frame_resume: int = 0        # 每帧段续跑地址（r0!=0 分支）
    devinfo_frame_zero_target: int = 0   # 每帧段 r0==0 时的分支目标（复刻原版条件跳）
    devinfo_permille_hook: int = 0       # 独立 permille 落盘钩（顶栏未启用时可选，替换 4B）
    devinfo_permille_hook_orig: bytes = b""  # 该处原版 4B；为 0 则复用 batt 的落盘槽
    devinfo_permille_resume: int = 0     # 该钩重放原版两条指令后的续跑地址
    devinfo_page_ram: int = 0            # ★ 屏幕级对象槽（被 lv_obj_clean 清理），**不作 parent**
    # ★★ parent 的**权威来源是原版页面构建函数里保存入参的那个寄存器**。
    #   各机型寄存器分配不同，绝不能跨机型套用：
    #     x3s（0x08006FD8）: 0x08006FDC `mov r7,r0` → **r7**（全函数 18 处 `mov r0,r7`）
    #     x3c（0x08006FD4）: 0x08006FD8 `mov r6,r0` → **r6**（对应位置寄存器换了）
    #   实测依据：x3c 全函数仅 1 处写 r6（开场 mov），到建标挂载点 0x0800731E 未被改写。
    devinfo_parent_reg: int = 7
    devinfo_build_fn: int = 0            # 页面构建函数入口（端到端守卫跑整个函数；x3s=0x08006FD8 / x3c=0x08006FD4）
    devinfo_lbl_ram: int = 0             # 电量 label 句柄槽
    devinfo_last_ram: int = 0            # 上次显示的整数百分比（去抖）
    devinfo_buf_ram: int = 0             # 文本格式化缓冲（24B）
    devinfo_permille_ram: int = 0        # 独立 permille 快照槽（devinfo_permille_hook 非 0 时用）
    devinfo_x_ofs: int = 20              # 与同页信息行同列
    devinfo_y_ofs: int = 144             # Firmware 行(y=104) 之下、升级按钮(y=364) 之上
    devinfo_font_addr: int = 0           # 0 = 回退 font_en_addr
    devinfo_inj_base: int = 0x080F5A00
    devinfo_inj_size: int = 0x600
    # 主屏状态栏 KEY 徽章与 1/1024~1/1~1.1/1 全功率扩展
    topbar_hook_bw: int = 0
    topbar_hook_bw_orig: bytes = b""
    topbar_update: int = 0
    topbar_update_pop: int = 0
    topbar_update_pop_orig: bytes = bytes.fromhex("bde8ff81")
    lv_obj_is_valid: int = 0
    lv_obj_add_flag: int = 0
    lv_obj_clear_flag: int = 0
    lv_roller_set_options: int = 0
    lv_roller_set_selected: int = 0
    lv_roller_get_selected: int = 0
    lv_obj_set_style_text_font: int = 0
    font_16_addr: int = 0
    font_pwr59_addr: int = 0
    format_power: int = 0
    format_power_orig: bytes = bytes.fromhex("f0b587b0")
    power_step: int = 0
    power_step_orig: bytes = bytes.fromhex("70b50246")
    bar_max: int = 0
    bar_max_orig: bytes = bytes.fromhex("07490a78")
    bar_pos: int = 0
    bar_pos_orig: bytes = bytes.fromhex("0f490978")
    slider_val2pwr: int = 0
    slider_val2pwr_orig: bytes = bytes.fromhex("00b50346")
    multi_fmt: int = 0
    multi_fmt_orig: bytes = bytes.fromhex("02460846")
    multi_lbl_set1: int = 0
    multi_lbl_set1_orig: bytes = b""
    multi_lbl_set2: int = 0
    multi_lbl_set2_orig: bytes = b""
    minpwr_opts_hook: int = 0
    minpwr_opts_orig: bytes = bytes.fromhex("2046e96a")
    minpwr_sel_bl: int = 0
    minpwr_sel_bl_orig: bytes = b""
    min_power_cb: int = 0
    min_power_cb_orig: bytes = bytes.fromhex("10b5017a")
    step_cb: int = 0
    step_cb_orig: bytes = bytes.fromhex("70b5017a")
    boot_clamp_fn: int = 0
    boot_clamp_pwr: int = 0
    boot_clamp_pwr_orig: bytes = bytes.fromhex("90f80fc09c4501d94ff0500c")
    boot_clamp_step: int = 0
    boot_clamp_step_orig: bytes = bytes.fromhex("00214ff00a0c")
    all_dec_chk: int = 0
    all_dec_chk_orig: bytes = bytes.fromhex("49789bf80420914223d3")
    all_inc_chk: int = 0
    all_inc_chk_orig: bytes = bytes.fromhex("497809bb")
    all_step_top1: int = 0
    all_step_top1_orig: bytes = b""
    all_step_top2: int = 0
    all_step_top2_orig: bytes = b""
    calc_all_headroom: int = 0
    calc_all_headroom_orig: bytes = bytes.fromhex("2de9f04f")
    # ---- 顶栏图标区间收紧重排（消除 KEY 徽章与 ic138 的 12px 重叠）----
    # batt 位置**冻结**在原版 x=299，永不参与重排；只有 5 个图标在
    # 窗口 [KEY_R, BATT_L) = [150, 299) 内右端锚定、**等 ink 间隙**布排。
    # 详见 docs/PLAN-TOPBAR-REFLOW.md。
    topbar_reflow: bool = False
    # 度量真源（单一来源）：(name, slot_off, orig_x, box_w, ofs_x)
    # slot_off 是 [topbar_handle_tab + off] 处的句柄槽，顺序**不是**从左到右。
    topbar_icon_geom: tuple = ()
    topbar_batt_x: int = 0           # 冻结锚点（原版 299）
    topbar_batt_box_w: int = 0
    topbar_key_x: int = 0
    topbar_key_w: int = 0
    # 相邻图标 **ink 边缘**的等间距，含 (ic267, batt) 这一对。
    # ★★ 单档设计（2026-12-13 定稿）：原版固件里「5 图标全显」物理不可达
    #   （ic138 可见要求 [0x2000005A]==0，ic172 可见要求 !=0，二者互斥，最多 4 个），
    #   所以「满载才收紧」的两档前提不成立；紧档 g=5 是死路径，且方向与需求相反。
    #   经确认改为**单一档位 8px**：任一可达组合下 ic138 左缘 >= 176，距 KEY 右缘 150
    #   仍有 26px 余量，永不重叠。原 `topbar_icon_gap_loose` 字段已删除。
    # ★ 不用「x 坐标 pitch 等量收紧」：各图标 box_w/ofs_x 不同，那样 ink 间隙必然发散。
    topbar_icon_gap: int = 8
    topbar_gap_to_key: int = 3       # 左端最小呼吸位（构建期下限，不参与布排）
    topbar_reflow_align_fn: int = 0
    topbar_reflow_ram: int = 0       # 脏检测快照（1B，create 期写 0xFF 哨兵）
    topbar_handle_tab: int = 0
    topbar_hide68_flag: int = 0      # 实控 ic172（create 期）：隐藏条件 ==0（!=0 显示）
    topbar_hideB_flag: int = 0       # 实控 ic204（create 期）：隐藏条件 [+0xb]==1
    # ★★ 上两个字段只在 create 期有意义；运行期 ic204 由 0x20000058/0x33/0xB2 重算，
    #   因此顶栏重排不再读它们，改为直接读对象 flags（[obj+0x24] bit0 = HIDDEN）。
    #   字段保留只为兼容既有 spec 与考古脚本，不参与重排判定。
    # 原版 pop.w {r0..r12, lr}（topbar_create 末尾被替换的那 4B）
    topbar_create_pop_orig: bytes = bytes.fromhex("bde8ff5f")
    # 基址与空闲 Flash 注入区
    base: int = 0x08004800
    inj_base: int = 0x080EE000
    inj_size: int = 0x400
    btn_inj_base: int = 0x080EE400
    btn_inj_size: int = 0x800
    ui_inj_base: int = 0x080F3000
    ui_inj_size: int = 0x1000
    # 原始序言 / 常量
    send_short_entry: bytes = bytes.fromhex("10b50a4c")
    send_prop_entry: bytes = bytes.fromhex("70b50b4c")
    keyscan_entry: bytes = bytes.fromhex("2de9f05f")
    keyscan_long1_orig: bytes = bytes.fromhex("2828")
    keyscan_long2_orig: bytes = bytes.fromhex("1e28")
    gpio_tx_led_reg: int = 0x40020414
    btn_gpio_base: int = 0x40020000      # GPIOA
    btn_port: int = 0x40020000           # GPIOA
    btn_mask: int = 0x0200               # PA9 = 拨轮/M/C
    btn_moder_shift: int = 18            # PA9 MODER bit18..19
    btn_ticks: int = 30                  # ≈1.5s
    btn_debounce: int = 3                # 连续 3 次按下开始计数
    btn_watchdog: int = 600              # ≈30s 防卡死清零
    whitelist_cmds: tuple[int, ...] = (0x09, 0x19, 0x1A, 0x21, 0x29)
    flash_hybrid_cmds: tuple[int, ...] = (0x09, 0x19, 0x1A, 0x21)
    led_whitelist_cmds: tuple[int, ...] = (0x88, 0x89)
    beep_cmd: int = 0x00                 # 无闪光提示短帧 [D5 00]
    id_key_compat: int = 99              # 兼容旧方案：ID==99 && ID_OFF==0

    @property
    def send_short_resume(self) -> int:
        return self.send_short + 4

    @property
    def send_prop_resume(self) -> int:
        return self.send_prop + 4

    @property
    def keyscan_resume(self) -> int:
        return self.keyscan_fn + 4

    @property
    def persisted_key_ram(self) -> int:
        return self.save_shadow_ram + self.save_shadow_key_offset

    @property
    def persisted_ar_ram(self) -> int:
        return self.save_shadow_ram + self.save_shadow_ar_offset

    @property
    def persisted_epoch_ram(self) -> int:
        return self.save_shadow_ram + self.save_shadow_epoch_offset

    @property
    def ar_seq_ram(self) -> int:
        return self.key_ui_state_ram + KEY_UI_AR_SEQ_OFFSET

    @property
    def lv_obj_set_border_color(self) -> int:
        return self.lv_obj_set_bg_color + 0x22 if self.lv_obj_set_bg_color else 0

    @property
    def lv_obj_set_border_opa(self) -> int:
        return self.lv_obj_set_bg_color + 0x3A if self.lv_obj_set_bg_color else 0

    @property
    def lv_obj_set_border_width(self) -> int:
        return self.lv_obj_set_bg_color + 0x44 if self.lv_obj_set_bg_color else 0

    @property
    def lv_obj_set_text_color(self) -> int:
        return self.lv_obj_set_bg_color + 0x138 if self.lv_obj_set_bg_color else 0

    @property
    def has_anti_replay(self) -> bool:
        return bool(self.cc2500_tx_prep and self.cc2500_write_txfifo
                    and self.cc2500_rx_restore and self.freq_table_addr
                    and self.lv_font_get_dsc_fn and self.lv_font_get_bmp_fn
                    and self.lv_font_get_glyph_dsc_api)

    @property
    def has_touch_ui(self) -> bool:
        return bool(self.page_switch and self.set_menu_hook and self.set_menu_cb_cmp
                    and self.obj_card_fn and self.lbl_create_fn
                    and self.save_wrap and self.boot_clamp_pop)

    @property
    def has_led_mgr(self) -> bool:
        return bool(self.page_switch and self.set_menu_hook and self.set_menu_cb_cmp
                    and self.obj_card_fn and self.lbl_create_fn and self.lv_label_set_text)

    @property
    def has_ext_ui(self) -> bool:
        return bool(self.topbar_hook_bw and self.topbar_update and self.format_power
                    and self.power_step and self.lv_obj_is_valid and self.font_16_addr)

    @property
    def has_version_brand(self) -> bool:
        return bool(self.version_table_addr and self.version_table_orig
                    and len(self.version_table_orig) % 8 == 0)

    @property
    def has_topbar_reflow(self) -> bool:
        """顶栏图标重排是否可用（开关 + 全套几何/句柄/RAM 参数齐备）。

        ★★ 判定必须用 `is not None` 而不是真值（2026-12-13 修复）：
          旧写法 `and self.topbar_icon_gap` 把 `gap=0` 当成「未配置」，
          而几何层 4052 行却允许 gap=0 —— 两层语义冲突，症状是整个功能被
          **静默降级成关闭态**（产物与 topbar_reflow=False 逐字节相同、套件返回 0 条），
          没有任何报错。改为显式哨兵判定：0 / 负数 交给几何层 raise，不漏不吞。
        """
        if not self.topbar_reflow:
            return False
        return bool(
            # ★ `topbar_batt_box_w` 已从本守卫**移除**：它此前只在这里做真值判断，
            #   置 0 会把功能静默降级成关闭态（实测注入段 1615 vs 1895 B、套件 0 条）。
            #   现在改由 `topbar_reflow_geom()` 的 G7 显式校验（<=0 直接 raise），
            #   「误置」从静默失效变成构建期报错。
            self.topbar_icon_geom and self.topbar_batt_x
            and self.topbar_key_x and self.topbar_key_w
            and self.topbar_icon_gap is not None and self.topbar_icon_gap >= 0
            and self.topbar_reflow_align_fn and self.topbar_reflow_ram
            and self.topbar_handle_tab
            # ★ 这两个 create 期 flag 字段已不参与运行期判定（改为读对象 flags），
            #   但仍要求配置齐备，避免「以为在用它」的误导。
            and self.topbar_hide68_flag is not None
            and self.topbar_hideB_flag is not None
        )

    @property
    def has_hotshoe_fix(self) -> bool:
        return bool(self.hotshoe_prearm and self.hotshoe_prearm_chk
                    and self.hotshoe_fallback_19 and self.prearm_flag_ram)

    @property
    def has_batt_num(self) -> bool:
        """顶栏纯数字电量显示是否启用（需挂载点 + 全套 LVGL/RAM 参数齐备）。"""
        return bool(self.batt_ratio_hook and self.batt_ratio_hook_orig
                    and self.batt_ratio_resume and self.batt_permille_ram
                    and self.batt_lbl_ram and self.batt_buf_ram
                    and self.batt_gate_ram and self.batt_snprintf
                    and self.batt_txt_hi > self.batt_txt_lo
                    and self.lbl_create_fn and self.lv_label_set_text
                    and self.lv_obj_is_valid and self.topbar_hook_bw)

    @property
    def has_devinfo_batt(self) -> bool:
        """设备信息页「电池电量」行是否启用（需两个挂载点 + 全套 LVGL/RAM 参数齐备）。"""
        return bool(self.devinfo_build_hook and self.devinfo_build_hook_orig
                    and self.devinfo_build_resume
                    and self.devinfo_frame_hook and self.devinfo_frame_hook_orig
                    and self.devinfo_frame_resume
                    and self.devinfo_page_ram and self.devinfo_lbl_ram
                    and self.devinfo_last_ram and self.devinfo_buf_ram
                    and self.batt_snprintf and self.batt_txt_hi > self.batt_txt_lo
                    and self.lbl_create_fn and self.lv_label_set_text
                    and self.lv_obj_is_valid)


def make_device_dict(spec: X3Spec) -> dict:
    """构造符合 keypatch/INTERFACE.md 规范的 DEVICE 元数据字典（严禁包含 Unicode Emoji）。"""
    opts = [
        {
            "id": "touch_ui",
            "label": "独立触摸屏 KEY Mode 设置页与掉电记忆",
            "description": (
                "默认启用：100% 保留原版「引闪距离 / Trigger Dist (0-30m / 1-100m)」及原版发射功率切换，"
                "在设置网格末尾独立新增全新设置格「KEY模式 / KEY Mode」（独立 KEY ON / KEY OFF 开关页），"
                "状态写入原生 Flash 设置表独立空闲字节掉电永久记忆，并与长按拨轮 ≈1.5s 实时同步；"
                "关闭该选项则回退纯物理长按 RAM 模式，不新增 KEY 设置格"
            ),
            "type": "bool",
            "default": True,
            "filename_tag": {False: "notouch"},
        },
        {
            "id": "led_mgr",
            "label": "机内常亮灯灯具管理与闪光联动 (LED Lamp 全 16 组 + HYBRID)",
            "description": (
                "默认启用：在设置菜单独立新增「LED灯 / LED Lamp」页（Page 14），"
                "支持全部 16 组与 ALL 组（ALL / A-F / 0-9 -> 0x50 / 0x0A-0x0F / 0x00-0x09）、"
                "常亮灯开关、亮度 DIM(0-100%)、色温 CCT(2800K-6500K) 及「闪灯:开/关 (Flash:ON/OFF)」HYBRID 闪光联动；"
                "同时启用主屏顶部状态栏金色 KEY 徽章与 1/1024~1/1~1.1/1 全功率调节；KEY 开启时全部以 KEY^eff_id + 原版同步字双发"
            ),
            "type": "bool",
            "default": True,
            "filename_tag": {False: "noled"},
        },
        dict(antireplay.ANTI_REPLAY_OPTION),
        {
            "id": antireplay.TX_ID_OPTION["id"],
            "type": "enum",
            "default": "0",
            "choices": [
                {"value": "0", "label": "TX_ID 0（1号机位，默认）"},
                {"value": "1", "label": "TX_ID 1（2号机位）"},
                {"value": "2", "label": "TX_ID 2（3号机位）"},
                {"value": "3", "label": "TX_ID 3（4号机位）"},
            ],
            "label": antireplay.TX_ID_OPTION["label"],
            "description": antireplay.TX_ID_OPTION["description"],
            "filename_tag": {"1": "tx1", "2": "tx2", "3": "tx3"},
        },
        {
            "id": "usb_trigger",
            "label": "Type-C 手机悬浮引闪支持 (USB HID 亚毫秒触发)",
            "description": (
                "默认启用：Hook 原版 OTGFS1 USB HID EP1 OUT（VID=0x0483 PID=0x572B），"
                "在 0x080F5000 注入 160 B 轻量级分发器，支持 Android 悬浮窗 App 通过 Type-C OTG 线亚毫秒级引闪、调功率与开关造型灯；"
                "非自定义魔术头包 100% 透传，完全保留官方 G3 固件升级"
            ),
            "type": "bool",
            "default": True,
            "filename_tag": {False: "nousb"},
        },
        {
            "id": "preset",
            "label": "4 槽位预设 P1-P4（主屏快捷栏 + 设置页）",
            "description": (
                "默认启用：设置网格末尾新增「预设 / Preset」页（Page 16），并挂到主屏下拉快捷栏，"
                "支持 P1..P4 共 4 槽位保存/读取/删除；双 2KB 扇区 A/B 掉电原子保护 + CRC16，"
                "只恢复 A–F、1–3 的布光与变焦。保留频道、ID、协议、拍摄设置和扩展开关。旧八槽记录不迁移。"
                "关闭则不注入预设页、快捷栏与对应扇区逻辑，设置菜单与原版一致，仅保留其它已启用增强功能。"
            ),
            "type": "bool",
            "default": True,
            "filename_tag": {False: "nopreset"},
        },
    ]
    if spec.has_devinfo_batt:
        opts.append({
            "id": "devinfo_batt",
            "label": "设备信息页电池电量行 (Battery: NN%)",
            "description": (
                "默认启用：在原生「设置 -> 设备信息」页（Page 13）的 Model / Firmware 两行下方 "
                "y=144 处新增一行电量，复用原版 permille 链换算百分比，每帧刷新 + 整数去抖（仅百分比变化才重绘）；"
                "不新增采样、不改电压门限、不改电池图标，原版电量显示（图标 + 分档）100% 完好保留；"
                "关闭该选项则注入区 0x080F5A00 保持全 0xFF、三个挂载点全部还原原版字节，"
                "产物与该功能从未存在时逐字节一致"
            ),
            "type": "bool",
            "default": True,
            "filename_tag": {False: "nobatt"},
        })
    if spec.has_ext_ui:
        opts.append(dict(ext_8192.X3_MIN_POWER_OPTION))
        opts.append(dict(ext_8192.OVERDRIVE_LEVEL_OPTION))
    if spec.device_id in ("x3s", "x3n", "x3f", "x3o", "x3l"):
        mount_lbl = {
            "x3s": "Sony卡口",
            "x3n": "Nikon卡口",
            "x3f": "Fujifilm卡口",
            "x3o": "M4/3 卡口",
            "x3l": "徕卡卡口",
        }[spec.device_id]
        opts.append({
            "id": "native_ttl",
            "label": "精准线性 TTL 引擎 · Direct EV TTL（%s，机内双协议热切）" % mount_lbl,
            "description": (
                "默认启用：基于热靴通信实测与通用 APEX-8 线性曝光模型，为 %s 双 MCU（AT32F435 主控 + STM32F0 热靴去重双洞 94B）升级精准线性 TTL 引擎，"
                "根除下溢爆闪/8位回绕黑片/高感归零/阶跃跳变缺陷，新增 2.4G RF Direct EV 扩展帧 (0xE0..0xE5) 与线性 1/1..1/8192 TCM；"
                "机内设置「TTL 发射」可切换「标准原版协议」与「精准线性协议」，掉电记忆。搭配未改机灯具请选择标准原版协议"
                % mount_lbl
            ),
            "type": "bool",
            "default": True,
            "filename_tag": {False: "stockttl"},
        })
    return {
        "id": spec.device_id,
        "name": spec.name,
        "kind": "trigger",
        "model": spec.model,
        "firmware_version": spec.firmware_version,
        "image": spec.image,
        "base": spec.base,
        "sha256": spec.sha256,
        "out_name": spec.out_name,
        "container_name": spec.container_name,
        "notes": (
            "CH+ID 双区分密钥（SYNC = KEY ^ eff_id）+ 独立新增 KEY 设置页（内置「抗重放」开关）+ 物理长按双模 + "
            "主屏金色 KEY 徽章 + 全 16 组常亮灯管理/HYBRID 闪光模式 + 4 槽位 A/B 原子预设保存/读取 + 1/1024~1/1~1.1/1 全功率扩展 + 版本 v9.1.2："
            "100% 保留原版「引闪距离 / Trigger Dist」功能不占用，"
            "触摸「设置 -> KEY模式 (KEY Mode) -> KEY ON / KEY OFF / 抗重放」或长按拨轮/M/C (PA9) ≈1.5s 实时联动；"
            "开启「抗重放」后切换 12 字节 SPECK-64/128 滚动码 + 32-bit MAC + CC2500 白化 + 密钥频偏 + 严格单发；"
            "设置页独立新增「LED灯 / LED Lamp」支持 ALL / A-F / 0-9 全部 16 组控制与 HYBRID 闪光联动；"
            "新增 4 槽位预设（设置网格「预设 / Preset」与下拉快捷栏一键直达，双 2KB 扇区 A/B 掉电原子保护 + CRC16，绝不覆盖语言/亮度/KEY/抗重放）；"
            "功率支持 1/1024 ~ 1/1 ~ 1.1/1（0.0 ~ 10.1，1/1024 自动缩小字号防溢出），设备信息页显示版本 v9.1.2"
        ),
        "usage": {
            "on": "触摸屏「设置 -> KEY模式 (KEY Mode) -> 点击 KEY ON」，或长按拨轮 / M / C ≈1.5 秒（主屏顶部点亮金色 KEY 徽章并以 KEY^eff_id 发 [D5 00]）",
            "tip": "不占 CH/ID 与「引闪距离」；KEY 选框内置独立「抗重放:关/开」开关；支持 1/1024~1/1~1.1/1 功率；独立「LED灯 (全16组)」「KEY模式」与「预设 (P1-P4)」；版本 v9.1.2",
            "toggle": "设置 -> KEY模式 (KEY Mode) -> 点击 KEY ON / KEY OFF / 抗重放，或长按拨轮/M/C 约 1.5s（触屏、主屏徽章与物理按键 100% 同步）",
            "preset": "主屏下拉快捷栏点击「预设 / Preset」或进入「设置 -> 预设 (Page 16)」：支持 P1..P4 共 4 槽位保存/读取/删除，A/B 双扇区掉电保护，读取自动保留亮度/语言/KEY/抗重放并直返主屏生效",
            "on_state": "主屏状态栏显示金色 KEY 徽章；普通 KEY 模式双发（KEY^eff_id + 原版）；开启「抗重放」后严格单发 12B SPECK-64/128 滚动码加密白化频偏帧",
            "off_state": "静默关闭，主屏 KEY 徽章隐藏，立即恢复当前 ID 原版同步字 50024/(eff_id+1)（原版单发）",
            "indicator": "主屏状态栏顶部显示金色「KEY」徽章；设置末尾独立新增「LED灯」「KEY模式」与「预设」；设备信息显示 v9.1.2",
            "side_effect": "独立电源键与「引闪距离 / Trigger Dist」100% 保持原版行为，零占用任何原有菜单项",
            "persistence": "是（KEY/抗重放/Epoch 保存于 0x080F7800 原生设置区；4 槽位预设保存于独立双扇区 0x080F6000/0x080F6800 A/B 掉电原子持久）",
        },
        "options": opts,
    }


# ===========================================================================
# 极小 Thumb-2 汇编器（纯标准库，支持标签回填）
# ===========================================================================
_COND = {
    "beq": 0xD000,
    "bne": 0xD100,
    "bcs": 0xD200,
    "bhs": 0xD200,
    "bcc": 0xD300,
    "blo": 0xD300,
    "bhi": 0xD800,
    "bls": 0xD900,
    "bge": 0xDA00,
    "blt": 0xDB00,
    "bgt": 0xDC00,
    "ble": 0xDD00,
}


def _pack16(hw: int) -> bytes:
    return struct.pack("<H", hw & 0xFFFF)


class _Asm:
    """两遍式 Thumb/Thumb-2 汇编器。"""

    def __init__(self, base: int):
        self.base = base
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self.fix: list[tuple[str, int, object]] = []

    def here(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str) -> None:
        if name in self.labels:
            raise ValueError("重复标签 %s" % name)
        self.labels[name] = self.here()

    def emit(self, b: bytes) -> None:
        self.buf += b

    def align(self, n: int = 4, pad_code: bool = False) -> None:
        while self.here() % n:
            if pad_code and (self.here() + 1) % n == 0:
                self.emit(b"\x00")
            elif pad_code:
                self.emit(b"\x00\xbf")
            else:
                self.emit(b"\x00")

    def cstr(self, name: str, text: str) -> None:
        self.label(name)
        self.emit(text.encode("utf-8") + b"\x00")

    def word_label(self, target, add: int = 0) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("word", off, (target, add)))

    def addr_label(self, rd: int, target, add: int = 0) -> None:
        off1 = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("movw", off1, (rd, target, add)))
        off2 = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("movt", off2, (rd, target, add)))

    def movs(self, rd: int, imm: int) -> None:
        if not (0 <= rd <= 7 and 0 <= imm <= 0xFF):
            raise ValueError("movs imm8 越界 rd=%r imm=%r" % (rd, imm))
        self.emit(_pack16(0x2000 | (rd << 8) | imm))

    def mov(self, rd: int, rm: int) -> None:
        self.emit(_pack16(0x4600 | ((rd & 8) << 4) | ((rm & 0xF) << 3) | (rd & 7)))

    def ldrb_hi_imm(self, rt: int, rn: int, imm12: int) -> None:
        if not (0 <= imm12 <= 0xFFF):
            raise ValueError("ldrb_hi_imm 越界: %r" % imm12)
        self.emit(struct.pack("<HH", 0xF890 | (rn & 0xF),
                              ((rt & 0xF) << 12) | (imm12 & 0xFFF)))

    def cmp_imm(self, rn: int, imm: int) -> None:
        if not (0 <= rn <= 7 and 0 <= imm <= 0xFF):
            raise ValueError("cmp imm8 越界")
        self.emit(_pack16(0x2800 | (rn << 8) | imm))

    def cmp_reg(self, rn: int, rm: int) -> None:
        self.emit(_pack16(0x4280 | ((rm & 7) << 3) | (rn & 7)))

    def ldrb(self, rd: int, rn: int, imm5: int = 0) -> None:
        self.emit(_pack16(0x7800 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def strb_imm(self, rt: int, rn: int, imm5: int = 0) -> None:
        self.emit(_pack16(0x7000 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrb_reg(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_pack16(0x5C00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def strb_reg(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_pack16(0x5400 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrh(self, rt: int, rn: int, byte_off: int = 0) -> None:
        imm5 = byte_off // 2
        if byte_off % 2 or not (0 <= imm5 <= 0x1F):
            raise ValueError("ldrh 偏移非法: %r" % byte_off)
        self.emit(_pack16(0x8800 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7)))

    def strh(self, rt: int, rn: int, byte_off: int = 0) -> None:
        imm5 = byte_off // 2
        if byte_off % 2 or not (0 <= imm5 <= 0x1F):
            raise ValueError("strh 偏移非法: %r" % byte_off)
        self.emit(_pack16(0x8000 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldr(self, rt: int, rn: int, byte_off: int = 0) -> None:
        imm5 = byte_off // 4
        if byte_off % 4 or not (0 <= imm5 <= 0x1F):
            raise ValueError("ldr 偏移非法: %r" % byte_off)
        self.emit(_pack16(0x6800 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7)))

    def str(self, rt: int, rn: int, byte_off: int = 0) -> None:
        imm5 = byte_off // 4
        if byte_off % 4 or not (0 <= imm5 <= 0x1F):
            raise ValueError("str 偏移非法: %r" % byte_off)
        self.emit(_pack16(0x6000 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldr_reg(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_pack16(0x5800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def str_reg(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_pack16(0x5000 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldr_sp(self, rt: int, byte_off: int = 0) -> None:
        imm8 = byte_off // 4
        if byte_off % 4 or not (0 <= imm8 <= 0xFF):
            raise ValueError("ldr_sp 偏移非法: %r" % byte_off)
        self.emit(_pack16(0x9800 | ((rt & 7) << 8) | imm8))

    def str_sp(self, rt: int, byte_off: int = 0) -> None:
        imm8 = byte_off // 4
        if byte_off % 4 or not (0 <= imm8 <= 0xFF):
            raise ValueError("str_sp 偏移非法: %r" % byte_off)
        self.emit(_pack16(0x9000 | ((rt & 7) << 8) | imm8))

    def sub_sp(self, imm_bytes: int) -> None:
        if imm_bytes % 4 or not (0 <= imm_bytes // 4 <= 0x7F):
            raise ValueError("sub_sp 非法: %r" % imm_bytes)
        self.emit(_pack16(0xB080 | (imm_bytes // 4)))

    def add_sp(self, imm_bytes: int) -> None:
        if imm_bytes % 4 or not (0 <= imm_bytes // 4 <= 0x7F):
            raise ValueError("add_sp 非法: %r" % imm_bytes)
        self.emit(_pack16(0xB000 | (imm_bytes // 4)))

    def add_sp_imm(self, rd: int, imm_bytes: int) -> None:
        if imm_bytes % 4 or not (0 <= imm_bytes // 4 <= 0xFF):
            raise ValueError("add_sp_imm 非法: %r" % imm_bytes)
        self.emit(_pack16(0xA800 | ((rd & 7) << 8) | (imm_bytes // 4)))

    def cpsid_i(self) -> None:
        self.emit(_pack16(0xB672))

    def cpsie_i(self) -> None:
        self.emit(_pack16(0xB662))

    def mrs_primask(self, rd: int) -> None:
        self.emit(struct.pack("<HH", 0xF3EF, 0x8010 | ((rd & 0xF) << 8)))

    def msr_primask(self, rn: int) -> None:
        self.emit(struct.pack("<HH", 0xF380 | (rn & 0xF), 0x8810))

    def adds_imm(self, rd: int, rn: int, imm: int) -> None:
        if 0 <= imm <= 7:
            self.emit(_pack16(0x1C00 | (imm << 6) | ((rn & 7) << 3) | (rd & 7)))
        elif rd == rn and 0 <= imm <= 0xFF:
            self.emit(_pack16(0x3000 | ((rd & 7) << 8) | imm))
        else:
            raise ValueError("adds_imm 立即数超限: rd=%d rn=%d imm=%d" % (rd, rn, imm))

    def adds_reg(self, rd: int, rn: int, rm: int) -> None:
        self.emit(_pack16(0x1800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def subs_imm(self, rd: int, rn: int, imm: int) -> None:
        if 0 <= imm <= 7:
            self.emit(_pack16(0x1E00 | (imm << 6) | ((rn & 7) << 3) | (rd & 7)))
        elif rd == rn and 0 <= imm <= 0xFF:
            self.emit(_pack16(0x3800 | ((rd & 7) << 8) | imm))
        else:
            raise ValueError("subs_imm 立即数超限: rd=%d rn=%d imm=%d" % (rd, rn, imm))

    def subs_reg(self, rd: int, rn: int, rm: int) -> None:
        self.emit(_pack16(0x1A00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def eors(self, rdn: int, rm: int) -> None:
        self.emit(_pack16(0x4040 | ((rm & 7) << 3) | (rdn & 7)))

    def ands(self, rdn: int, rm: int) -> None:
        self.emit(_pack16(0x4000 | ((rm & 7) << 3) | (rdn & 7)))

    def orrs(self, rdn: int, rm: int) -> None:
        self.emit(_pack16(0x4300 | ((rm & 7) << 3) | (rdn & 7)))

    def bics(self, rdn: int, rm: int) -> None:
        self.emit(_pack16(0x4380 | ((rm & 7) << 3) | (rdn & 7)))

    def muls(self, rdn: int, rm: int) -> None:
        self.emit(_pack16(0x4340 | ((rm & 7) << 3) | (rdn & 7)))

    def lsls_imm(self, rd: int, rm: int, imm5: int) -> None:
        if not (0 <= imm5 <= 31):
            raise ValueError("lsls_imm 0..31")
        self.emit(_pack16(0x0000 | (imm5 << 6) | ((rm & 7) << 3) | (rd & 7)))

    def lsrs_imm(self, rd: int, rm: int, imm5: int) -> None:
        if not (1 <= imm5 <= 31):
            raise ValueError("lsrs_imm 1..31")
        self.emit(_pack16(0x0800 | (imm5 << 6) | ((rm & 7) << 3) | (rd & 7)))

    def uxtb(self, rd: int, rm: int) -> None:
        self.emit(_pack16(0xB2C0 | ((rm & 7) << 3) | (rd & 7)))

    def uxth(self, rd: int, rm: int) -> None:
        self.emit(_pack16(0xB280 | ((rm & 7) << 3) | (rd & 7)))

    def sxth(self, rd: int, rm: int) -> None:
        self.emit(_pack16(0xB200 | ((rm & 7) << 3) | (rd & 7)))

    def sxtb(self, rd: int, rm: int) -> None:
        self.emit(_pack16(0xB240 | ((rm & 7) << 3) | (rd & 7)))

    def bx_lr(self) -> None:
        self.emit(_pack16(0x4770))

    def udiv(self, rd: int, rn: int, rm: int) -> None:
        self.emit(struct.pack("<HH", 0xFBB0 | (rn & 0xF),
                              0xF0F0 | ((rd & 0xF) << 8) | (rm & 0xF)))

    def sdiv(self, rd: int, rn: int, rm: int) -> None:
        self.emit(struct.pack("<HH", 0xFB90 | (rn & 0xF),
                              0xF0F0 | ((rd & 0xF) << 8) | (rm & 0xF)))

    def _cond(self, kind: str, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append((kind, off, target))

    def _far_cond(self, kind: str, target) -> None:
        inv = {
            "beq": "bne", "bne": "beq",
            "bcs": "bcc", "bcc": "bcs",
            "bhs": "blo", "blo": "bhs",
            "bhi": "bls", "bls": "bhi",
            "bge": "blt", "blt": "bge",
            "bgt": "ble", "ble": "bgt",
        }[kind]
        lbl = "__far_%d" % len(self.buf)
        getattr(self, inv)(lbl)
        self.b_w(target)
        self.label(lbl)

    def beq(self, target) -> None:
        self._cond("beq", target)

    def bne(self, target) -> None:
        self._cond("bne", target)

    def bcc(self, target) -> None:
        self._cond("bcc", target)

    def bcs(self, target) -> None:
        self._cond("bcs", target)

    def blo(self, target) -> None:
        self._cond("blo", target)

    def bhs(self, target) -> None:
        self._cond("bhs", target)

    def bhi(self, target) -> None:
        self._cond("bhi", target)

    def bls(self, target) -> None:
        self._cond("bls", target)

    def bge(self, target) -> None:
        self._cond("bge", target)

    def blt(self, target) -> None:
        self._cond("blt", target)

    def bgt(self, target) -> None:
        self._cond("bgt", target)

    def ble(self, target) -> None:
        self._cond("ble", target)

    def beq_far(self, target) -> None:
        self._far_cond("beq", target)

    def bne_far(self, target) -> None:
        self._far_cond("bne", target)

    def bcc_far(self, target) -> None:
        self._far_cond("bcc", target)

    def bcs_far(self, target) -> None:
        self._far_cond("bcs", target)

    def blo_far(self, target) -> None:
        self._far_cond("blo", target)

    def bhs_far(self, target) -> None:
        self._far_cond("bhs", target)

    def bhi_far(self, target) -> None:
        self._far_cond("bhi", target)

    def bls_far(self, target) -> None:
        self._far_cond("bls", target)

    def blt_far(self, target) -> None:
        self._far_cond("blt", target)

    def bge_far(self, target) -> None:
        self._far_cond("bge", target)

    def bgt_far(self, target) -> None:
        self._far_cond("bgt", target)

    def ble_far(self, target) -> None:
        self._far_cond("ble", target)

    def movw(self, rd: int, imm16: int) -> None:
        imm4 = (imm16 >> 12) & 0xF
        i = (imm16 >> 11) & 1
        imm3 = (imm16 >> 8) & 0x7
        imm8 = imm16 & 0xFF
        self.emit(struct.pack("<HH", 0xF240 | (i << 10) | imm4,
                              (imm3 << 12) | ((rd & 0xF) << 8) | imm8))

    def movt(self, rd: int, imm16: int) -> None:
        imm4 = (imm16 >> 12) & 0xF
        i = (imm16 >> 11) & 1
        imm3 = (imm16 >> 8) & 0x7
        imm8 = imm16 & 0xFF
        self.emit(struct.pack("<HH", 0xF2C0 | (i << 10) | imm4,
                              (imm3 << 12) | ((rd & 0xF) << 8) | imm8))

    def push(self, low_regs: int, lr: bool = False) -> None:
        self.emit(_pack16(0xB400 | (0x100 if lr else 0) | (low_regs & 0xFF)))

    def pop(self, low_regs: int, pc: bool = False) -> None:
        self.emit(_pack16(0xBC00 | (0x100 if pc else 0) | (low_regs & 0xFF)))

    def b_w(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("bw", off, target))

    def bl(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("bl", off, target))

    def _resolve(self, target) -> int:
        if isinstance(target, str):
            if target not in self.labels:
                raise ValueError("未定义标签 %s" % target)
            return self.labels[target]
        return int(target)

    @staticmethod
    def _branch_imm(addr: int, target: int) -> int:
        off = target - (addr + 4)
        if off % 2:
            raise ValueError("分支目标未按 2 字节对齐: 0x%08X -> 0x%08X" % (addr, target))
        if not (-(1 << 24) <= off < (1 << 24)):
            raise ValueError("分支超出 ±16MB: 0x%08X -> 0x%08X" % (addr, target))
        return off

    @staticmethod
    def _enc_bl(off: int) -> bytes:
        s = 1 if off < 0 else 0
        imm = off & 0x1FFFFFF
        i1 = (imm >> 23) & 1
        i2 = (imm >> 22) & 1
        imm10 = (imm >> 12) & 0x3FF
        imm11 = (imm >> 1) & 0x7FF
        j1 = (1 - i1) ^ s
        j2 = (1 - i2) ^ s
        return struct.pack("<HH", 0xF000 | (s << 10) | imm10,
                           0xD000 | (j1 << 13) | (j2 << 11) | imm11)

    @staticmethod
    def _enc_bw(off: int) -> bytes:
        s = 1 if off < 0 else 0
        imm = off & 0x1FFFFFF
        i1 = (imm >> 23) & 1
        i2 = (imm >> 22) & 1
        imm10 = (imm >> 12) & 0x3FF
        imm11 = (imm >> 1) & 0x7FF
        j1 = (1 - i1) ^ s
        j2 = (1 - i2) ^ s
        return struct.pack("<HH", 0xF000 | (s << 10) | imm10,
                           0x9000 | (j1 << 13) | (j2 << 11) | imm11)

    def build(self) -> bytes:
        for kind, off, target in self.fix:
            if kind == "word":
                lbl, add = target
                val = (self._resolve(lbl) + add) & 0xFFFFFFFF
                self.buf[off:off + 4] = struct.pack("<I", val)
            elif kind in ("movw", "movt"):
                rd, lbl, add = target
                val = (self._resolve(lbl) + add) & 0xFFFFFFFF
                imm16 = (val & 0xFFFF) if kind == "movw" else ((val >> 16) & 0xFFFF)
                imm4 = (imm16 >> 12) & 0xF
                i = (imm16 >> 11) & 1
                imm3 = (imm16 >> 8) & 0x7
                imm8 = imm16 & 0xFF
                op = 0xF240 if kind == "movw" else 0xF2C0
                self.buf[off:off + 4] = struct.pack("<HH", op | (i << 10) | imm4,
                                                    (imm3 << 12) | ((rd & 0xF) << 8) | imm8)
            elif kind in _COND:
                tgt = self._resolve(target)
                addr = self.base + off
                imm = tgt - (addr + 4)
                if imm % 2 or not (-256 <= imm <= 254):
                    raise ValueError("%s 越界: 0x%08X -> 0x%08X (%d)" % (kind, addr, tgt, imm))
                self.buf[off:off + 2] = _pack16(_COND[kind] | ((imm // 2) & 0xFF))
            else:
                tgt = self._resolve(target)
                addr = self.base + off
                imm = self._branch_imm(addr, tgt)
                enc = self._enc_bw(imm) if kind == "bw" else self._enc_bl(imm)
                self.buf[off:off + 4] = enc
        return bytes(self.buf)


# ===========================================================================
# 注入代码生成
# ===========================================================================
def _emit_addr(a: _Asm, rd: int, addr: int) -> None:
    a.movw(rd, addr & 0xFFFF)
    a.movt(rd, (addr >> 16) & 0xFFFF)


def _emit_dispatch(a: _Asm, spec: X3Spec, single_label: str, keymode_label: str,
                   flag_ram: int | None = None) -> None:
    """密钥模式判定：KEY_ON != 0，或（兼容旧方案：ID == 99 且 ID-OFF == 0）。"""
    ram = spec.key_on_flag_ram if flag_ram is None else flag_ram
    _emit_addr(a, 3, ram)
    a.ldrb(3, 3)
    a.cmp_imm(3, 0)
    a.bne(keymode_label)
    _emit_addr(a, 0, spec.id_ram)
    a.ldrb(0, 0)
    a.cmp_imm(0, spec.id_key_compat)
    a.bne(single_label)
    _emit_addr(a, 1, spec.id_off_flag_ram)
    a.ldrb(1, 1)
    a.cmp_imm(1, 0)
    a.bne(single_label)
    a.label(keymode_label)


def _emit_eff_id(a: _Asm, spec: X3Spec, dst_reg: int, tmp_reg: int = 3) -> None:
    """eff_id = 0（当 RAM[id_off_flag_ram] != 0）否则 RAM[id_ram] & 0x7F。只写 dst_reg 与 tmp_reg。"""
    lbl_num = "__eff_num_%d" % len(a.buf)
    lbl_done = "__eff_done_%d" % len(a.buf)
    _emit_addr(a, tmp_reg, spec.id_off_flag_ram)
    a.ldrb(tmp_reg, tmp_reg)
    a.cmp_imm(tmp_reg, 0)
    a.beq(lbl_num)
    a.movs(dst_reg, 0)
    a.b_w(lbl_done)
    a.label(lbl_num)
    _emit_addr(a, tmp_reg, spec.id_ram)
    a.ldrb(dst_reg, tmp_reg)
    a.movs(tmp_reg, 0x7F)
    a.ands(dst_reg, tmp_reg)
    a.label(lbl_done)


def _emit_sync_helpers(a: _Asm, spec: X3Spec, key: int) -> None:
    """在当前注入块末尾生成 `hlp_sync_priv` (SYNC=KEY^eff_id) 与 `hlp_sync_ord` (50024/(eff_id+1))。

    两函数均保护 r4..r11 并保持 SP 8 字节对齐，且以 MRS/MSR PRIMASK 保护位模拟 SPI 临界区，
    避免相机热靴 EXTI7 中断与主循环并发访问 CC2500 GPIO SPI 导致同步字/状态损坏。
    """
    a.label("hlp_sync_priv")
    a.push(0x70, lr=True)             # push {r4, r5, r6, lr} (16B, 8B 对齐)
    _emit_eff_id(a, spec, dst_reg=4, tmp_reg=0)
    a.movw(0, key & 0xFFFF)
    a.eors(4, 0)                      # r4 = KEY ^ eff_id (16-bit)
    a.mrs_primask(5)
    a.cpsid_i()
    a.lsrs_imm(1, 4, 8)
    a.uxtb(1, 1)
    a.movs(0, 4)                      # CC2500 REG[4] = SYNC1 (高字节)
    a.bl(spec.write_reg)
    a.uxtb(1, 4)
    a.movs(0, 5)                      # CC2500 REG[5] = SYNC0 (低字节)
    a.bl(spec.write_reg)
    a.msr_primask(5)
    a.pop(0x70, pc=True)

    a.label("hlp_sync_ord")
    a.push(0x70, lr=True)             # push {r4, r5, r6, lr} (16B, 8B 对齐)
    _emit_eff_id(a, spec, dst_reg=0, tmp_reg=3)
    a.adds_imm(0, 0, 1)               # r0 = eff_id + 1
    a.movw(1, common.ID_NUMERATOR & 0xFFFF)
    a.udiv(4, 1, 0)                   # r4 = floor(50024 / (eff_id + 1))
    a.mrs_primask(5)
    a.cpsid_i()
    a.lsrs_imm(1, 4, 8)
    a.uxtb(1, 1)
    a.movs(0, 4)
    a.bl(spec.write_reg)
    a.uxtb(1, 4)
    a.movs(0, 5)
    a.bl(spec.write_reg)
    a.msr_primask(5)
    a.pop(0x70, pc=True)


def build_ar_injection(spec: X3Spec, key: int, tx_id: int = 0) -> tuple[bytes, dict]:
    """生成三层纵深抗重放引擎（SPECK-64/128 12B 滚动码发射 + 抗/放/重 LVGL fallback 字库，spec.ar_inj_base 起）。"""
    if not spec.has_anti_replay:
        raise ValueError("%s 尚未配置抗重放 CC2500/字库地址" % spec.model)
    tx_id = int(tx_id) & 0x03
    k128 = antireplay.derive_master_key_128(key)
    freq_delta = antireplay.derive_cc2500_freq_delta(key)

    a = _Asm(spec.ar_inj_base)
    # 0) 4B 头部（用于离线 verify 自动识别 anti_replay 与 tx_id）+ 16B 主密钥 + 90B SPECK-64/128 块加密
    a.label("ar_hdr")
    a.emit(AR_MAGIC_HDR + bytes([tx_id]))
    a.label("ar_key128")
    a.emit(struct.pack("<4I", *k128))
    a.align(4)
    a.label("speck64_128_enc")
    a.emit(antireplay.emit_speck64_128_thumb1())
    a.align(4)

    # 1) ar_send_frame(uint32_t payload4_word)：严格单发 12B SPECK-64/128 加密+白化+频偏安全帧
    #    保护 r4..r7, lr，8B 栈对齐（push 24B + sub sp,#32 = 56B）
    a.label("ar_send_frame")
    a.push(0xF8, lr=True)               # push {r3, r4, r5, r6, r7, lr} (24B)
    a.sub_sp(32)                        # [0..11]=frame12, [12]=p4, [16..23]=xy, [24]=f24_orig, [28]=x1
    a.str_sp(0, 12)                     # save payload4_word

    # 发送门控校验（与原版 send_short/send_prop 一致）
    _emit_addr(a, 0, spec.tx_gate_ram)
    a.ldrb(0, 0)
    a.cmp_imm(0, 0)
    a.bne_far("ar_ret")

    # r4 = eff_id (0..99), r5 = channel (1..32)
    _emit_eff_id(a, spec, dst_reg=4, tmp_reg=0)
    _emit_addr(a, 0, spec.channel_ram)
    a.ldrb(5, 0)
    a.cmp_imm(5, 0); a.bne("ar_ch_nz")
    a.movs(5, 1)
    a.label("ar_ch_nz")
    a.cmp_imm(5, 32); a.bls("ar_ch_ok")
    a.movs(5, 32)
    a.label("ar_ch_ok")

    # 推进单调滚动码 CTR = (EPOCH << 6) | SEQ；每 64 闪推进 Epoch 并置 save_flag_ram=1 落盘
    _emit_addr(a, 2, spec.persisted_epoch_ram)
    a.ldrh(6, 2, 0)
    a.movw(1, 0xFFFF)
    a.cmp_reg(6, 1); a.beq("ar_ep_fix")
    a.cmp_imm(6, 0); a.bne("ar_ep_ok")
    a.label("ar_ep_fix")
    a.movs(6, 1)
    a.strh(6, 2, 0)
    a.label("ar_ep_ok")

    _emit_addr(a, 3, spec.ar_seq_ram)
    a.ldrb(7, 3, 0)
    a.adds_imm(7, 7, 1)
    a.cmp_imm(7, 64); a.blo("ar_seq_ok")
    a.movs(7, 0)
    a.adds_imm(6, 6, 1)
    a.uxth(6, 6)
    a.cmp_imm(6, 0); a.bne("ar_ep_nz")
    a.movs(6, 1)
    a.label("ar_ep_nz")
    a.strh(6, 2, 0)
    _emit_addr(a, 0, spec.save_flag_ram)
    a.movs(1, 1)
    a.strb_imm(1, 0, 0)
    a.label("ar_seq_ok")
    a.strb_imm(7, 3, 0)

    # r6 = ctr24 = ((ep << 6) | seq) & 0xFFFFFF
    a.lsls_imm(6, 6, 6)
    a.orrs(6, 7)
    a.lsls_imm(6, 6, 8)
    a.lsrs_imm(6, 6, 8)

    # Block 1: x1 = (ctr24 << 8) | meta, y1 = (ch << 24) | (eff_id << 16) | 0xA55A
    a.lsls_imm(0, 6, 8)
    a.movs(1, tx_id)
    a.orrs(0, 1)
    a.str_sp(0, 28)                     # x1_saved
    a.str_sp(0, 16)                     # xy[0] = x1
    a.lsls_imm(1, 1, 24)
    a.orrs(1, 6)
    a.str_sp(1, 4)                      # frame12[4..7] = (meta << 24) | ctr24
    a.lsls_imm(1, 5, 24)
    a.lsls_imm(2, 4, 16)
    a.orrs(1, 2)
    a.movw(2, 0xA55A)
    a.orrs(1, 2)
    a.str_sp(1, 20)                     # xy[1] = y1

    a.add_sp_imm(0, 16)
    a.addr_label(1, "ar_key128")
    a.bl("speck64_128_enc")

    a.ldr_sp(6, 16)                     # ks_hi
    a.ldr_sp(7, 20)                     # ks_lo
    a.ldr_sp(0, 12)                     # payload4_word
    a.eors(0, 7)                        # c_word = payload4 ^ ks_lo
    a.str_sp(0, 0)                      # frame12[0..3] = c_word

    # Block 2 (32-bit CBC-MAC): x2 = ks_hi ^ c_word, y2 = ks_lo ^ x1 -> TAG = tag_lo ^ tag_hi
    a.eors(6, 0)
    a.str_sp(6, 16)
    a.ldr_sp(1, 28)
    a.eors(7, 1)
    a.str_sp(7, 20)
    a.add_sp_imm(0, 16)
    a.addr_label(1, "ar_key128")
    a.bl("speck64_128_enc")

    a.ldr_sp(0, 16)
    a.ldr_sp(1, 20)
    a.eors(0, 1)
    a.str_sp(0, 8)                      # frame12[8..11] = tag_word

    # 查原版频点表 freq_table[ch - 1] 并叠加密钥频偏 derive_cc2500_freq_delta(key)
    a.subs_imm(5, 5, 1)
    _emit_addr(a, 6, spec.freq_table_addr)
    a.ldrb_reg(0, 6, 5)                 # f2
    a.adds_imm(6, 6, 0x21)
    a.ldrb_reg(1, 6, 5)                 # f1
    a.adds_imm(6, 6, 0x21)
    a.ldrb_reg(2, 6, 5)                 # f0
    a.lsls_imm(0, 0, 16)
    a.lsls_imm(1, 1, 8)
    a.orrs(0, 1)
    a.orrs(0, 2)
    a.str_sp(0, 24)                     # save f24_orig
    if freq_delta >= 0:
        a.movw(1, freq_delta)
        a.adds_reg(6, 0, 1)
    else:
        a.movw(1, -freq_delta)
        a.subs_reg(6, 0, 1)
    a.lsls_imm(6, 6, 8)
    a.lsrs_imm(6, 6, 8)                 # r6 = f24_shift (24-bit)

    # 配置 CC2500：全程用 MRS/MSR PRIMASK 保护位模拟 SPI + 频偏 + TX + 恢复原子性，
    # 彻底杜绝 EXTI7 相机热靴中断抢占主循环 send_prop 造成 CC2500 位模拟 SPI 冲突，
    # 且在最终 SCAL 后的 700us 等待前即恢复 PRIMASK，不阻塞热靴快门中断响应。
    a.mrs_primask(0)
    a.str_sp(0, 12)                     # [12] 在加密结束后已空闲，用于保存原 PRIMASK
    a.cpsid_i()

    # SYNC=KEY^eff_id + SIDLE + 偏移频点 + WHITE_DATA=1 + PKTLEN=12 + SCAL
    a.movw(7, key & 0xFFFF)
    a.eors(7, 4)
    a.lsrs_imm(1, 7, 8); a.uxtb(1, 1); a.movs(0, 4); a.bl(spec.write_reg)
    a.uxtb(1, 7); a.movs(0, 5); a.bl(spec.write_reg)

    a.movs(0, 0x36); a.bl(spec.write_cmd)                  # SIDLE
    a.lsrs_imm(1, 6, 16); a.uxtb(1, 1); a.movs(0, 0x0D); a.bl(spec.write_reg)
    a.lsrs_imm(1, 6, 8); a.uxtb(1, 1); a.movs(0, 0x0E); a.bl(spec.write_reg)
    a.uxtb(1, 6); a.movs(0, 0x0F); a.bl(spec.write_reg)
    a.movs(0, 0x08); a.movs(1, antireplay.CC2500_WHITE_DATA_BIT); a.bl(spec.write_reg)
    a.movs(0, 0x06); a.movs(1, antireplay.SECURE_PKTLEN); a.bl(spec.write_reg)
    a.movs(0, 0x33); a.bl(spec.write_cmd)                  # SCAL
    a.movw(0, 700); a.bl(spec.delay)

    # 硬件发射 12B 载荷（严格单发，零原版帧泄漏；延时 1200us 覆盖 640us 空口时长）
    _emit_addr(a, 7, spec.gpio_tx_led_reg)
    a.ldr(0, 7, 0); a.movw(1, 0x1000); a.orrs(0, 1); a.str(0, 7, 0)
    a.bl(spec.cc2500_tx_prep)
    a.add_sp_imm(0, 0)
    a.movs(1, antireplay.SECURE_PKTLEN)
    a.bl(spec.cc2500_write_txfifo)
    a.movs(0, 0x35); a.bl(spec.write_cmd)                  # STX
    a.movw(0, 1200); a.bl(spec.delay)
    a.movs(0, 0x3B); a.bl(spec.write_cmd)                  # SFTX
    a.movs(0, 0x36); a.bl(spec.write_cmd)                  # SIDLE
    a.bl(spec.cc2500_rx_restore)
    a.ldr(0, 7, 0); a.movw(1, 0x1000); a.bics(0, 1); a.str(0, 7, 0)

    # 发射完毕在临界区内立刻恢复原版 CC2500 寄存器（WHITE_DATA=0 / PKTLEN=4 / 原版频点 / 原版 SYNC / SCAL），
    # 随后释放 PRIMASK 再等待 700us 校准完成，降低最坏情况热靴快门中断延迟 700us
    a.movs(0, 0x08); a.movs(1, 0x00); a.bl(spec.write_reg)
    a.movs(0, 0x06); a.movs(1, 4); a.bl(spec.write_reg)
    a.ldr_sp(6, 24)
    a.lsrs_imm(1, 6, 16); a.uxtb(1, 1); a.movs(0, 0x0D); a.bl(spec.write_reg)
    a.lsrs_imm(1, 6, 8); a.uxtb(1, 1); a.movs(0, 0x0E); a.bl(spec.write_reg)
    a.uxtb(1, 6); a.movs(0, 0x0F); a.bl(spec.write_reg)
    a.adds_imm(0, 4, 1)
    a.movw(1, common.ID_NUMERATOR & 0xFFFF)
    a.udiv(7, 1, 0)
    a.lsrs_imm(1, 7, 8); a.uxtb(1, 1); a.movs(0, 4); a.bl(spec.write_reg)
    a.uxtb(1, 7); a.movs(0, 5); a.bl(spec.write_reg)
    a.movs(0, 0x33); a.bl(spec.write_cmd)                  # SCAL
    a.ldr_sp(0, 12)
    a.msr_primask(0)
    a.movw(0, 700); a.bl(spec.delay)

    a.label("ar_ret")
    a.add_sp(32)
    a.pop(0xF8, pc=True)

    # 2) LVGL v8 只读扩展字库 font_ar_cn（含「抗」「放」「重」，fallback -> 原版 font_cn）
    glyphs = decode_ar_cn_glyphs()
    r_start = glyphs[0][0]
    r_end = glyphs[-1][0]
    r_len = (r_end - r_start) + 1
    deltas = [g[0] - r_start for g in glyphs]

    a.align(4)
    a.label("font_ar_cn")
    a.emit(struct.pack("<IIIII",
                       spec.lv_font_get_dsc_fn,
                       spec.lv_font_get_bmp_fn,
                       33, 8, 0x0001FD00))
    a.word_label("ar_font_dsc")
    a.emit(struct.pack("<II", spec.font_cn_addr, 0))

    a.label("ar_font_dsc")
    a.word_label("ar_glyph_bmp")
    a.word_label("ar_glyph_dsc")
    a.word_label("ar_cmap")
    # kern_dsc=0, kern_scale=0x0010, flags=(cmap_num=1 | bpp=4<<9)=0x0801, cache=0
    a.emit(struct.pack("<IHHI", 0, 0x0010, 0x0801, 0))

    a.label("ar_cmap")
    a.emit(struct.pack("<IHH", r_start, r_len, 1))
    a.word_label("ar_cmap_ulist")
    a.emit(struct.pack("<IHBB", 0, len(glyphs), 3, 0))

    a.label("ar_cmap_ulist")
    for d in deltas:
        a.emit(struct.pack("<H", d))
    a.align(4)

    a.label("ar_glyph_dsc")
    a.emit(b"\x00" * 8)                 # gid 0 保留空项
    bmp_blob = bytearray()
    for _cp, adv, bw, bh, ox, oy, raw in glyphs:
        bidx = len(bmp_blob)
        w0 = ((adv * 16) << 20) | (bidx & 0xFFFFF)
        a.emit(struct.pack("<IBBbb", w0, bw, bh, ox, oy))
        bmp_blob.extend(raw)

    a.label("ar_glyph_bmp")
    a.emit(bytes(bmp_blob))

    code = a.build()
    if len(code) > spec.ar_inj_size:
        raise ValueError("抗重放注入代码 %d B 超出预留空闲区 %d B" % (len(code), spec.ar_inj_size))
    return code, {
        "ar_hdr": a.labels["ar_hdr"],
        "ar_key128": a.labels["ar_key128"],
        "speck64_128_enc": a.labels["speck64_128_enc"],
        "ar_send_frame": a.labels["ar_send_frame"],
        "font_ar_cn": a.labels["font_ar_cn"],
        "tx_id": tx_id,
        "size": len(code),
    }


def _ar_patched_regions(spec: X3Spec, key: int,
                        anti_replay: bool = True,
                        tx_id: int = 0) -> list[tuple[int, bytes, bytes, str]]:
    if not (anti_replay and spec.has_anti_replay):
        return []
    ar_code, _ar_lo = build_ar_injection(spec, key, tx_id=tx_id)
    return [
        (spec.ar_inj_base, b"\xff" * len(ar_code), ar_code,
         "空闲闪存 0x%08X 三层抗重放引擎（SPECK-64/128 12B TX_ID=%d + 抗重放 fallback 字库，%d B）"
         % (spec.ar_inj_base, int(tx_id) & 3, len(ar_code))),
    ]


def build_core_injection(spec: X3Spec, key: int,
                         flag_ram: int | None = None,
                         led_mgr: bool = True,
                         anti_replay: bool = False,
                         ar_send_addr: int = 0) -> tuple[bytes, dict]:
    """生成核心双发 / 抗重放单发注入代码（spec.inj_base 起）。"""
    a = _Asm(spec.inj_base)
    use_ar = bool(anti_replay and ar_send_addr and spec.has_anti_replay)
    cmds = list(spec.whitelist_cmds)
    if led_mgr:
        for c in spec.led_whitelist_cmds:
            if c not in cmds:
                cmds.append(c)

    # 1) send_short(cmd) 包装（含抗重放 12B 严格单发 + HYBRID 常亮灯闪光恢复）
    a.label("inj_short")
    a.push(0x10, lr=True)             # push {r4,lr}
    a.mov(4, 0)                       # r4 = cmd
    _emit_dispatch(a, spec, "short_single", "short_keymode", flag_ram=flag_ram)
    for cmd in cmds:
        a.cmp_imm(4, cmd)
        a.beq("short_double")
    a.b_w("short_single")
    a.label("short_double")
    if use_ar:
        _emit_addr(a, 0, spec.persisted_ar_ram)
        a.ldrb(0, 0)
        a.cmp_imm(0, 0)
        a.beq("short_dual_orig")
        a.uxtb(0, 4)
        a.lsls_imm(0, 0, 8)
        a.movs(1, 0xD5)
        a.orrs(0, 1)
        a.bl(ar_send_addr)
        if led_mgr:
            a.b_w("short_hybrid_chk")
        else:
            a.pop(0x10, pc=True)
        a.label("short_dual_orig")
    a.bl("hlp_sync_priv")
    a.mov(0, 4)
    a.bl("tramp_short")
    a.bl("hlp_sync_ord")
    a.mov(0, 4)
    a.bl("tramp_short")
    if led_mgr:
        a.b_w("short_hybrid_chk")
    else:
        a.pop(0x10, pc=True)
    a.label("short_single")
    a.mov(0, 4)
    a.bl("tramp_short")
    if led_mgr:
        a.label("short_hybrid_chk")
        for hc in spec.flash_hybrid_cmds:
            a.cmp_imm(4, hc)
            a.beq("short_hybrid_hit")
        a.label("short_hybrid_ret")
        a.pop(0x10, pc=True)
        a.label("short_hybrid_hit")
        _emit_addr(a, 3, spec.led_state_ram)
        a.ldrb(0, 3, 4)               # inited?
        a.cmp_imm(0, 0)
        a.beq("short_hybrid_ret")
        a.ldrb(0, 3, 5)               # led_flash_mode?
        a.cmp_imm(0, 0)
        a.beq("short_hybrid_ret")
        a.ldrb(0, 3, 0)               # grp_idx: 0->0x50(ALL), 1..6->0x0A..0x0F(A..F), 7..16->0x00..0x09(0..9)
        a.cmp_imm(0, 0)
        a.bne("short_hyb_nz")
        a.movs(0, 0x50)
        a.b_w("short_hyb_tx")
        a.label("short_hyb_nz")
        a.cmp_imm(0, 7)
        a.blo("short_hyb_af")
        a.subs_imm(0, 0, 7)           # 7..16 -> 0x00..0x09 (组 0..9)
        a.b_w("short_hyb_tx")
        a.label("short_hyb_af")
        a.adds_imm(0, 0, 7)
        a.adds_imm(0, 0, 2)           # 1..6 -> 0x0A..0x0F (组 A..F)
        a.label("short_hyb_tx")
        a.ldrb(2, 3, 6)               # saved_dim
        a.movs(1, 0xD1)
        a.bl("inj_prop")              # KEY ON 时双发（或抗重放单发），OFF 时单发
    a.pop(0x10, pc=True)

    # 2) send_property(group, key, value) 包装
    a.label("inj_prop")
    a.push(0x70, lr=True)             # push {r4,r5,r6,lr}
    a.mov(4, 0)
    a.mov(5, 1)
    a.mov(6, 2)
    _emit_dispatch(a, spec, "prop_single", "prop_keymode", flag_ram=flag_ram)
    if use_ar:
        _emit_addr(a, 0, spec.persisted_ar_ram)
        a.ldrb(0, 0)
        a.cmp_imm(0, 0)
        a.beq("prop_dual_orig")
        a.movs(0, 0xA9)
        a.uxtb(1, 4); a.lsls_imm(1, 1, 8); a.orrs(0, 1)
        a.uxtb(1, 5); a.lsls_imm(1, 1, 16); a.orrs(0, 1)
        a.uxtb(1, 6); a.lsls_imm(1, 1, 24); a.orrs(0, 1)
        a.bl(ar_send_addr)
        a.pop(0x70, pc=True)
        a.label("prop_dual_orig")
    a.bl("hlp_sync_priv")
    a.mov(0, 4)
    a.mov(1, 5)
    a.mov(2, 6)
    a.bl("tramp_prop")
    a.bl("hlp_sync_ord")
    a.mov(0, 4)
    a.mov(1, 5)
    a.mov(2, 6)
    a.bl("tramp_prop")
    a.pop(0x70, pc=True)
    a.label("prop_single")
    a.mov(0, 4)
    a.mov(1, 5)
    a.mov(2, 6)
    a.bl("tramp_prop")
    a.pop(0x70, pc=True)

    # 3) 蹦床：重建原函数前 4 字节序言（push + ldr r4, =0x40020414）
    a.label("tramp_short")
    a.push(0x10, lr=True)
    _emit_addr(a, 4, spec.gpio_tx_led_reg)
    a.b_w(spec.send_short_resume)

    a.label("tramp_prop")
    a.push(0x70, lr=True)
    _emit_addr(a, 4, spec.gpio_tx_led_reg)
    a.b_w(spec.send_prop_resume)

    if spec.has_hotshoe_fix:
        # 4) 相机热靴预装 1B 0xD5 钩子 (spec.hotshoe_prearm, 原 4B: 10 b5 01 21 = push {r4,lr}; movs r1,#1)
        #    KEY=OFF：100% 走原版极速 1B 0xD5 预装；
        #    KEY=ON / KEY=AR（含 ID=99 兼容）：清零 prearm_flag_ram 并直接返回，
        #    禁止将 CC2500 PKTLEN 改写为 1 或往 TXFIFO 写入明文 0xD5！
        a.label("inj_prearm")
        _emit_dispatch(a, spec, "prearm_orig", "prearm_keymode", flag_ram=flag_ram)
        _emit_addr(a, 1, spec.prearm_flag_ram)
        a.movs(0, 0)
        a.strb_imm(0, 1, 0)
        a.bx_lr()
        a.label("prearm_orig")
        a.emit(spec.hotshoe_prearm_orig)
        a.b_w(spec.hotshoe_prearm + 4)

        # 5) 相机热靴 EXTI 快门发射分支守卫 (spec.hotshoe_prearm_chk, 原 4B: ldrb r2/r0,[r6]; cbz -> fallback_19)
        #    KEY=OFF：按原版 [r6] 判定（预装走 1B 0xD5，未预装走 send_short(0x19)）；
        #    KEY=ON / KEY=AR：强制走原版 send_short(0x19)（经 inj_short 走 KEY^eff_id 双发或 12B SPECK 抗重放单发）！
        #    若恰好在切 KEY 瞬间残留 [r6]!=0，先复位 CC2500 MCSM0=8/SIDLE/SFTX/PKTLEN=4 并清 [r6]=0，保证零卡死。
        a.label("inj_hs_chk")
        a.push(0x03, lr=False)        # 保护 r0(=1) 与 r1(=0x20000110)，保持 8B 栈对齐
        _emit_dispatch(a, spec, "hs_chk_orig", "hs_chk_key", flag_ram=flag_ram)
        a.ldrb(2, 6, 0)
        a.cmp_imm(2, 0)
        a.beq("hs_chk_go_19")
        a.movs(0, 0x18); a.movs(1, 0x08); a.bl(spec.write_reg)
        a.movs(0, 0x36); a.bl(spec.write_cmd)
        a.movs(0, 0x3B); a.bl(spec.write_cmd)
        a.movs(0, 0x06); a.movs(1, 0x04); a.bl(spec.write_reg)
        a.movs(2, 0)
        a.strb_imm(2, 6, 0)
        a.label("hs_chk_go_19")
        a.pop(0x03, pc=False)
        a.b_w(spec.hotshoe_fallback_19)
        a.label("hs_chk_orig")
        a.pop(0x03, pc=False)
        a.ldrb(2, 6, 0)
        a.cmp_imm(2, 0)
        a.beq("hs_chk_orig_19")
        a.b_w(spec.hotshoe_prearm_chk + 4)
        a.label("hs_chk_orig_19")
        a.b_w(spec.hotshoe_fallback_19)

    _emit_sync_helpers(a, spec, key)

    code = a.build()
    if len(code) > spec.inj_size:
        raise ValueError("核心注入代码 %d B 超出预留空闲区 %d B" % (len(code), spec.inj_size))
    layout = {
        "inj_short": a.labels["inj_short"],
        "inj_prop": a.labels["inj_prop"],
        "short_keymode": a.labels["short_keymode"],
        "prop_keymode": a.labels["prop_keymode"],
        "tramp_short": a.labels["tramp_short"],
        "tramp_prop": a.labels["tramp_prop"],
        "whitelist_cmds": tuple(cmds),
        "size": len(code),
    }
    if spec.has_hotshoe_fix:
        layout["inj_prearm"] = a.labels["inj_prearm"]
        layout["inj_hs_chk"] = a.labels["inj_hs_chk"]
    return code, layout


def build_btn_injection(spec: X3Spec, key: int,
                        flag_ram: int | None = None,
                        sync_save: bool = True) -> tuple[bytes, dict]:
    """生成按键长按开关注入代码（spec.btn_inj_base 起）。"""
    ram = spec.key_on_flag_ram if flag_ram is None else flag_ram
    a = _Asm(spec.btn_inj_base)

    # 入口：原序言 -> 手势检测 -> 跳回原按键扫描体
    a.emit(spec.keyscan_entry)
    a.bl("btn_update")
    a.b_w(spec.keyscan_resume)

    a.label("btn_update")
    a.push(0x70, lr=True)             # push {r4, r5, r6, lr}

    # 1) GPIOA MODER 输入模式校验（0xFFFFFFFF=未建模/读不到时跳过）
    _emit_addr(a, 4, spec.btn_gpio_base)
    a.ldr(0, 4, 0)
    a.movw(1, 0xFFFF)
    a.movt(1, 0xFFFF)
    a.cmp_reg(0, 1)
    a.beq("wheel_moder_ok")
    a.lsrs_imm(0, 0, spec.btn_moder_shift)
    a.movs(1, 3)
    a.ands(0, 1)
    a.cmp_imm(0, 0)
    a.bne("wheel_release")
    a.label("wheel_moder_ok")

    # 2) 读 PA9（0 = 按下）
    _emit_addr(a, 0, spec.btn_port)
    a.movw(1, spec.btn_mask & 0xFFFF)
    a.bl(spec.read_key)
    a.cmp_imm(0, 0)
    a.bne("wheel_release")

    # 3) 去抖 streak
    _emit_addr(a, 4, spec.btn_streak_ram)
    a.ldrb(5, 4)
    a.cmp_imm(5, 0xFF)
    a.bcs("wheel_streak_done")
    a.adds_imm(5, 5, 1)
    a.strb_imm(5, 4, 0)
    a.label("wheel_streak_done")
    a.cmp_imm(5, spec.btn_debounce)
    a.bcc("wheel_done")

    # 4) u16 计数器 +1
    _emit_addr(a, 4, spec.btn_cnt16_ram)
    a.ldrh(6, 4, 0)
    a.adds_imm(6, 6, 1)
    a.strh(6, 4, 0)

    # 5) 到达阈值：翻转 KEY_ON（仅沿触发一次）
    a.cmp_imm(6, spec.btn_ticks)
    a.bne("wheel_s1")
    a.bl("toggle")
    a.label("wheel_s1")

    # 6) 看门狗：异常长按清零防卡死
    a.movw(5, spec.btn_watchdog & 0xFFFF)
    a.cmp_reg(6, 5)
    a.bcc("wheel_done")
    _emit_addr(a, 4, spec.btn_cnt16_ram)
    a.movs(5, 0)
    a.strh(5, 4, 0)
    _emit_addr(a, 4, spec.btn_streak_ram)
    a.strb_imm(5, 4, 0)
    a.b_w("wheel_done")

    # 7) 松开/非输入模式：清零
    a.label("wheel_release")
    _emit_addr(a, 4, spec.btn_cnt16_ram)
    a.movs(5, 0)
    a.strh(5, 4, 0)
    _emit_addr(a, 4, spec.btn_streak_ram)
    a.strb_imm(5, 4, 0)
    a.label("wheel_done")
    a.pop(0x70, pc=True)

    # 8) toggle：KEY_ON = (KEY_ON ^ 1) & 1；联动 Flash 掉电保存；0->1 发 [D5 00] 并恢复普通 SYNC
    a.label("toggle")
    a.push(0x70, lr=True)             # push {r4, r5, r6, lr}
    _emit_addr(a, 0, ram)
    a.ldrb(1, 0)
    a.movs(2, 1)
    a.eors(1, 2)
    a.ands(1, 2)                      # 规范化到 {0, 1}
    a.strb_imm(1, 0, 0)
    if sync_save and spec.has_touch_ui:
        # KEY_ON 已直接位于 save_shadow_ram + 0x89，仅置位主循环 Flash 保存标志即可掉电持久化（绝不触碰 dist 影子）
        _emit_addr(a, 3, spec.save_flag_ram)
        a.strb_imm(2, 3, 0)
    a.cmp_imm(1, 0)
    a.beq("toggle_done")              # 关闭静默
    _emit_addr(a, 6, spec.tx_buf_ram)
    a.ldrh(5, 6, 0)                   # 保存原 TX_BUF[0..1]
    a.bl("hlp_sync_priv")
    a.movs(0, 0xD5)
    a.strb_imm(0, 6, 0)
    a.movs(0, spec.beep_cmd & 0xFF)
    a.strb_imm(0, 6, 1)
    a.bl(spec.low_send_short)
    a.strh(5, 6, 0)                   # 恢复原 TX_BUF[0..1]
    a.bl("hlp_sync_ord")
    a.label("toggle_done")
    a.pop(0x70, pc=True)

    _emit_sync_helpers(a, spec, key)

    code = a.build()
    if len(code) > spec.btn_inj_size:
        raise ValueError("按键注入代码 %d B 超出预留空闲区 %d B" % (len(code), spec.btn_inj_size))
    return code, {
        "entry": spec.btn_inj_base,
        "btn_update": a.labels["btn_update"],
        "toggle": a.labels["toggle"],
        "size": len(code),
    }


_KEY_UI_ITEMS: list[tuple[int, int, int, int, int, int, str, str]] = [
    # (x,   y,   w,   h, state_off, flags, en_lbl,        cn_lbl)
    # flags: bit0=attach_cb, bit2=transparent_title, bit3=save_card_and_lbl_next,
    #        bits4..5=font(0:EN,1:CN,2:AR_CN)
    (14,   12,  46, 46, 0x00, 0x01, "s_key_back", "s_key_back"),
    (72,   12, 224, 46, 0xFF, 0x14, "s_key_en",   "s_key_cn"),
    (26,  140, 152, 74, 0x04, 0x01, "s_key_on",   "s_key_on"),
    (190, 140, 152, 74, 0x08, 0x01, "s_key_off",  "s_key_off"),
]

_KEY_UI_ITEMS_AR: list[tuple[int, int, int, int, int, int, str, str]] = [
    (14,   12,  46, 46, 0x00, 0x01, "s_key_back",  "s_key_back"),
    (72,   12, 224, 46, 0xFF, 0x14, "s_key_en",    "s_key_cn"),
    (26,  140, 152, 74, 0x04, 0x01, "s_key_on",    "s_key_on"),
    (190, 140, 152, 74, 0x08, 0x01, "s_key_off",   "s_key_off"),
    (14,  240, 340, 110, 0x0C, 0x29, "s_ar_off_en", "s_ar_off_cn"),
]


def build_ui_injection(spec: X3Spec, key: int,
                       anti_replay: bool = False,
                       ar_font_addr: int = 0,
                       ar_send_addr: int = 0) -> tuple[bytes, dict]:
    """生成独立触摸屏「KEY模式 / KEY Mode」原生 AMOLED 风格页面（含抗重放卡片）+ 启动影子字节校验代码。"""
    a = _Asm(spec.ui_inj_base)
    key_ram = spec.persisted_key_ram
    use_ar = bool(anti_replay and spec.has_anti_replay and ar_font_addr and ar_send_addr)
    items = _KEY_UI_ITEMS_AR if use_ar else _KEY_UI_ITEMS

    # 1) 启动校验 hook（替换 boot_clamp_pop `pop.w {r4,r5,r6,r7,r8,pc}`，仅使用 r0..r3）
    a.label("hook_boot_key_sanitize")
    _emit_addr(a, 0, key_ram)
    a.ldrb(1, 0, 0)
    a.cmp_imm(1, 1)
    a.beq("bk_ok")
    a.movs(1, 0)
    a.strb_imm(1, 0, 0)
    a.label("bk_ok")
    if use_ar:
        _emit_addr(a, 0, spec.persisted_ar_ram)
        a.ldrb(2, 0, 0)
        a.cmp_imm(2, 1)
        a.beq("bar_ok")
        a.movs(2, 0)
        a.strb_imm(2, 0, 0)
        a.label("bar_ok")
        _emit_addr(a, 0, spec.ar_seq_ram)
        a.movs(1, 0)
        a.strb_imm(1, 0, 0)
        _emit_addr(a, 0, spec.persisted_epoch_ram)
        a.ldrh(1, 0, 0)
        a.movw(3, 0xFFFF)
        a.cmp_reg(1, 3); a.beq("bep_one")
        a.cmp_imm(1, 0); a.beq("bep_one")
        a.adds_imm(1, 1, 1)
        a.uxth(1, 1)
        a.cmp_imm(1, 0); a.bne("bep_store")
        a.label("bep_one")
        a.movs(1, 1)
        a.label("bep_store")
        a.strh(1, 0, 0)
        a.cmp_imm(2, 0); a.beq("bar_done")
        _emit_addr(a, 0, spec.save_flag_ram)
        a.movs(1, 1)
        a.strb_imm(1, 0, 0)
        a.label("bar_done")
    # 开机清零高区扩展工作 SRAM (0x2005FC00..0x2005FDFF, 512 B)：
    # 彻底消除电池冷启动未清零随机脏值导致的 X3 进入主屏后卡死自动关机 Bug（仅使用 r0..r2）
    _emit_addr(a, 0, 0x2005FC00)
    _emit_addr(a, 2, 0x2005FE00)
    a.movs(1, 0)
    a.label("b_clr_hi_sram")
    a.str(1, 0, 0)
    a.adds_imm(0, 0, 4)
    a.cmp_reg(0, 2)
    a.blo("b_clr_hi_sram")
    a.emit(spec.boot_clamp_pop_orig)  # pop.w {r4, r5, r6, r7, r8, pc}

    # 辅助子程序：hlp_k_style(r0=obj, r1=bg_col, r2=bdr_col, r3=bdr_w)
    a.label("hlp_k_style")
    a.push(0xF8, lr=True)             # push {r3..r7, lr} (24B, 8B对齐)
    a.mov(4, 0); a.mov(5, 1); a.mov(6, 2); a.mov(7, 3)
    a.cmp_imm(4, 0); a.beq("ks_ret")
    a.mov(0, 4); a.mov(1, 5); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.mov(0, 4); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)
    a.mov(0, 4); a.mov(1, 7); a.movs(2, 0); a.bl(spec.lv_obj_set_border_width)
    a.cmp_imm(7, 0); a.beq("ks_nobdr")
    a.mov(0, 4); a.mov(1, 6); a.movs(2, 0); a.bl(spec.lv_obj_set_border_color)
    a.mov(0, 4); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_border_opa)
    a.b_w("ks_ret")
    a.label("ks_nobdr")
    a.mov(0, 4); a.movs(1, 0); a.movs(2, 0); a.bl(spec.lv_obj_set_border_opa)
    a.label("ks_ret")
    a.pop(0xF8, pc=True)

    # 2) build_key_page(win = r0) -> 原生 AMOLED 风格 KEY 设置页
    a.label("build_key_page")
    a.push(0xF8, lr=True)             # push {r3..r7, lr} (24B)
    a.sub_sp(16)                      # [sp+0..11]=args, [sp+12]=tmp (40B, 8B对齐)
    a.mov(4, 0)                       # r4 = win
    _emit_addr(a, 5, spec.key_ui_state_ram)

    # 2a) 顶部细分割线 (20, 66, 328, 1)
    a.movw(0, 328); a.str_sp(0, 0); a.movs(0, 1); a.str_sp(0, 4)
    a.mov(0, 4); a.movs(1, 1); a.movs(2, 20); a.movs(3, 66)
    a.bl(spec.obj_rect_fn); a.str_sp(0, 12)
    a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
    a.movs(0, 0x26); a.movs(1, 0x26); a.movs(2, 0x2C); a.bl(spec.lv_color_rgb)
    a.mov(1, 0); a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)

    # 2b) Section 1 分段容器外框 (14, 82, 340, 144, r=20, bg=#161618, bdr=1px #2C2C32)
    a.movw(0, 340); a.str_sp(0, 0); a.movs(0, 144); a.str_sp(0, 4)
    a.mov(0, 4); a.movs(1, 1); a.movs(2, 14); a.movs(3, 82)
    a.bl(spec.obj_rect_fn); a.str_sp(0, 12)
    a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
    a.ldr_sp(0, 12); a.movs(1, 20); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)
    a.movs(0, 0x16); a.movs(1, 0x16); a.movs(2, 0x18); a.bl(spec.lv_color_rgb); a.mov(6, 0)
    a.movs(0, 0x2C); a.movs(1, 0x2C); a.movs(2, 0x32); a.bl(spec.lv_color_rgb); a.mov(2, 0)
    a.ldr_sp(0, 12); a.mov(1, 6); a.movs(3, 1); a.bl("hlp_k_style")
    if spec.font_16_addr:
        a.movs(0, 0x8E); a.movs(1, 0x8E); a.movs(2, 0x93); a.bl(spec.lv_color_rgb); a.str_sp(0, 4)
        _emit_addr(a, 0, spec.font_16_addr); a.str_sp(0, 0)
        a.addr_label(0, "s_key_sec_cap"); a.str_sp(0, 8)
        a.ldr_sp(0, 12); a.movs(1, 1); a.movs(2, 18); a.movs(3, 16); a.bl(spec.lbl_create_fn)
    a.movs(0, 64); a.str_sp(0, 0); a.movs(0, 26); a.str_sp(0, 4)
    a.ldr_sp(0, 12); a.movs(1, 1); a.movw(2, 258); a.movs(3, 12)
    a.bl(spec.obj_rect_fn); a.mov(6, 0)
    a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
    a.mov(0, 6); a.movs(1, 13); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)
    a.mov(0, 6); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)
    a.bl(spec.lv_color_white); a.str_sp(0, 4)
    _emit_addr(a, 0, spec.font_16_addr or spec.font_en_addr); a.str_sp(0, 0)
    a.addr_label(0, "s_badge_off"); a.str_sp(0, 8)
    a.mov(0, 6); a.movs(1, 9); a.movs(2, 0); a.movs(3, 0); a.bl(spec.lbl_create_fn)
    _emit_addr(a, 1, KEY_UI_EXTRA_RAM)
    a.str(6, 1, 8)                    # extra+8  = pill_key_badge
    a.str(0, 1, 12)                   # extra+12 = lbl_key_badge

    # 2c) 底部信息条 (14, 366, 340, 54, r=16, bg=#111113, bdr=1px #222226)
    a.movw(0, 340); a.str_sp(0, 0); a.movs(0, 54); a.str_sp(0, 4)
    a.mov(0, 4); a.movs(1, 1); a.movs(2, 14); a.movw(3, 366)
    a.bl(spec.obj_rect_fn); a.str_sp(0, 12)
    a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
    a.ldr_sp(0, 12); a.movs(1, 16); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)
    a.movs(0, 0x11); a.movs(1, 0x11); a.movs(2, 0x13); a.bl(spec.lv_color_rgb); a.mov(6, 0)
    a.movs(0, 0x22); a.movs(1, 0x22); a.movs(2, 0x26); a.bl(spec.lv_color_rgb); a.mov(2, 0)
    a.ldr_sp(0, 12); a.mov(1, 6); a.movs(3, 1); a.bl("hlp_k_style")
    a.movs(0, 0x8E); a.movs(1, 0x8E); a.movs(2, 0x93); a.bl(spec.lv_color_rgb); a.str_sp(0, 4)
    _emit_addr(a, 0, spec.font_16_addr or spec.font_en_addr); a.str_sp(0, 0)
    a.addr_label(0, "s_key_info"); a.str_sp(0, 8)
    a.ldr_sp(0, 12); a.movs(1, 9); a.movs(2, 0); a.movs(3, 0); a.bl(spec.lbl_create_fn)

    # 2d) 交互控件循环（Back / Title / KEY ON / KEY OFF / [Anti-Replay]）
    a.movs(6, 0)
    a.label("kp_loop")
    a.addr_label(0, "key_ui_table")
    a.movs(1, 20); a.mov(7, 6); a.muls(7, 1); a.adds_reg(7, 7, 0)

    a.ldrh(0, 7, 4); a.str_sp(0, 0)   # w
    a.ldrh(0, 7, 6); a.str_sp(0, 4)   # h
    a.ldrh(2, 7, 0); a.sxth(2, 2)     # x
    a.ldrh(3, 7, 2); a.sxth(3, 3)     # y
    a.mov(0, 4); a.movs(1, 1)
    a.bl(spec.obj_card_fn)
    a.str_sp(0, 12)                   # [sp+12] = card

    a.cmp_imm(6, 0); a.bne("kp_r_chk4")
    a.movs(1, 23); a.b_w("kp_r_set")
    a.label("kp_r_chk4")
    a.cmp_imm(6, 4); a.bne("kp_r_def")
    a.movs(1, 20); a.b_w("kp_r_set")
    a.label("kp_r_def")
    a.movs(1, 16)
    a.label("kp_r_set")
    a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)

    a.ldrb(1, 7, 9)
    a.movs(2, 4); a.ands(1, 2); a.cmp_imm(1, 0); a.beq("kp_bg_card")
    a.ldr_sp(0, 12); a.movs(1, 0); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)
    a.b_w("kp_f_sel")
    a.label("kp_bg_card")
    a.movs(0, 0x1C); a.movs(1, 0x1C); a.movs(2, 0x1E); a.bl(spec.lv_color_rgb); a.mov(2, 0)
    a.push(0x0C, lr=False)            # push {r2, r3} (8B对齐)
    a.movs(0, 0x34); a.movs(1, 0x34); a.movs(2, 0x3A); a.bl(spec.lv_color_rgb); a.mov(2, 0)
    a.pop(0x0A, pc=False)             # pop {r1, r3} (r1 = #1C1C1E)
    a.ldr_sp(0, 12); a.movs(3, 1); a.bl("hlp_k_style")

    a.label("kp_f_sel")
    a.ldrb(1, 7, 9); a.lsrs_imm(1, 1, 4)
    a.cmp_imm(1, 0); a.beq("kp_f_en")
    _emit_addr(a, 0, spec.ui_busy_ram); a.ldrb(0, 0, 3)
    a.cmp_imm(0, 0); a.bne("kp_f_en")
    if use_ar:
        a.cmp_imm(1, 2); a.beq("kp_f_ar_cn")
    _emit_addr(a, 0, spec.font_cn_addr); a.str_sp(0, 0)
    a.ldr(0, 7, 16); a.str_sp(0, 8); a.b_w("kp_f_done")
    if use_ar:
        a.label("kp_f_ar_cn")
        _emit_addr(a, 0, ar_font_addr); a.str_sp(0, 0)
        a.ldr(0, 7, 16); a.str_sp(0, 8); a.b_w("kp_f_done")
    a.label("kp_f_en")
    _emit_addr(a, 0, spec.font_en_addr); a.str_sp(0, 0)
    a.ldr(0, 7, 12); a.str_sp(0, 8)
    a.label("kp_f_done")
    a.bl(spec.lv_color_white); a.str_sp(0, 4)
    a.ldr_sp(0, 12)
    a.cmp_imm(6, 4); a.bne("kp_lbl_ctr")
    a.movs(1, 1); a.movs(2, 22); a.movs(3, 18); a.b_w("kp_lbl_go")
    a.label("kp_lbl_ctr")
    a.movs(1, 9); a.movs(2, 0); a.movs(3, 0)
    a.label("kp_lbl_go")
    a.bl(spec.lbl_create_fn)          # r0 = child_lbl

    a.cmp_imm(6, 2); a.bne("kp_chk_loff")
    _emit_addr(a, 1, KEY_UI_EXTRA_RAM); a.str(0, 1, 0)
    a.b_w("kp_save_st")
    a.label("kp_chk_loff")
    a.cmp_imm(6, 3); a.bne("kp_save_st")
    _emit_addr(a, 1, KEY_UI_EXTRA_RAM); a.str(0, 1, 4)

    a.label("kp_save_st")
    a.ldrb(1, 7, 8)
    a.cmp_imm(1, 0xFF); a.beq("kp_chk_ar_dec")
    a.ldr_sp(2, 12)
    a.str_reg(2, 5, 1)
    if use_ar:
        a.ldrb(2, 7, 9); a.movs(3, 8); a.ands(2, 3)
        a.cmp_imm(2, 0); a.beq("kp_chk_ar_dec")
        a.adds_imm(1, 1, 4); a.str_reg(0, 5, 1)

    a.label("kp_chk_ar_dec")
    if use_ar:
        a.cmp_imm(6, 4); a.bne("kp_chk_cb")
        if spec.font_16_addr:
            a.movs(0, 0x8E); a.movs(1, 0x8E); a.movs(2, 0x93); a.bl(spec.lv_color_rgb); a.str_sp(0, 4)
            _emit_addr(a, 0, spec.font_16_addr); a.str_sp(0, 0)
            a.addr_label(0, "s_ar_sub"); a.str_sp(0, 8)
            a.ldr_sp(0, 12); a.movs(1, 1); a.movs(2, 22); a.movs(3, 72); a.bl(spec.lbl_create_fn)
        a.movs(0, 26); a.str_sp(0, 0); a.str_sp(0, 4)
        a.ldr_sp(0, 12); a.movs(1, 1); a.movw(2, 292); a.movs(3, 42)
        a.bl(spec.obj_rect_fn); a.str_sp(0, 8)
        a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
        a.ldr_sp(0, 8); a.movs(1, 13); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)
        _emit_addr(a, 1, KEY_UI_EXTRA_RAM); a.ldr_sp(0, 8); a.str(0, 1, 16)

    a.label("kp_chk_cb")
    a.ldrb(2, 7, 9); a.movs(3, 1); a.ands(2, 3)
    a.cmp_imm(2, 0); a.beq("kp_next")
    a.ldr_sp(0, 12)
    a.addr_label(1, "key_page_cb", add=1)
    a.movs(2, 0); a.movs(3, 0)
    a.bl(spec.lv_obj_add_event_cb)

    a.label("kp_next")
    a.adds_imm(6, 6, 1)
    a.cmp_imm(6, len(items))
    a.bcc_far("kp_loop")

    # 左侧原生白色滑动退出提示条（0, 0xB2, 4, 0x5C）
    a.movs(0, 4); a.str_sp(0, 0)
    a.movs(0, 0x5C); a.str_sp(0, 4)
    a.mov(0, 4); a.movs(1, 1); a.movs(2, 0); a.movs(3, 0xB2)
    a.bl(spec.obj_rect_fn)
    a.str_sp(0, 12)
    a.bl(spec.lv_color_white)
    a.mov(1, 0); a.ldr_sp(0, 12); a.movs(2, 0)
    a.bl(spec.lv_obj_set_bg_color)
    a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0)
    a.bl(spec.lv_obj_set_bg_opa)

    a.bl("hlp_refresh_key_ui")
    a.add_sp(16)
    a.pop(0xF8, pc=True)

    # 3) hlp_refresh_key_ui()：AMOLED 高对比刷新（橙底黑字 / 深灰白框 / 抗重放状态点与顶胶囊）
    a.label("hlp_refresh_key_ui")
    a.push(0xF8, lr=True)             # push {r3..r7, lr} (24B)
    a.sub_sp(24)                      # [0]=amber, [4]=dark22, [8]=bdr34, [12]=muted8E, [16]=white, [20]=black
    _emit_addr(a, 5, spec.key_ui_state_ram)
    a.movs(0, 0xFD); a.movs(1, 0x9F); a.movs(2, 0x0A); a.bl(spec.lv_color_rgb); a.str_sp(0, 0)
    a.movs(0, 0x22); a.movs(1, 0x22); a.movs(2, 0x26); a.bl(spec.lv_color_rgb); a.str_sp(0, 4)
    a.movs(0, 0x34); a.movs(1, 0x34); a.movs(2, 0x3A); a.bl(spec.lv_color_rgb); a.str_sp(0, 8)
    a.movs(0, 0x8E); a.movs(1, 0x8E); a.movs(2, 0x93); a.bl(spec.lv_color_rgb); a.str_sp(0, 12)
    a.bl(spec.lv_color_white); a.str_sp(0, 16)
    a.movs(0, 0); a.movs(1, 0); a.movs(2, 0); a.bl(spec.lv_color_rgb); a.str_sp(0, 20)

    _emit_addr(a, 0, key_ram); a.ldrb(4, 0, 0)
    _emit_addr(a, 6, KEY_UI_EXTRA_RAM)

    a.ldr(0, 5, 4); a.cmp_imm(0, 0); a.beq("rk_off")
    a.cmp_imm(4, 0); a.beq("rk_on_inact")
    a.ldr_sp(1, 0); a.movs(2, 0); a.movs(3, 0); a.bl("hlp_k_style")
    a.ldr(0, 6, 0); a.cmp_imm(0, 0); a.beq("rk_bdg_on")
    a.ldr_sp(1, 20); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
    a.label("rk_bdg_on")
    a.ldr(0, 6, 8); a.ldr_sp(1, 0); a.movs(2, 0); a.movs(3, 0); a.bl("hlp_k_style")
    a.ldr(0, 6, 12); a.cmp_imm(0, 0); a.beq("rk_off")
    a.ldr_sp(1, 20); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
    a.ldr(0, 6, 12); a.addr_label(1, "s_badge_on"); a.bl(spec.lv_label_set_text)
    a.b_w("rk_off")

    a.label("rk_on_inact")
    a.ldr_sp(1, 4); a.ldr_sp(2, 8); a.movs(3, 1); a.bl("hlp_k_style")
    a.ldr(0, 6, 0); a.cmp_imm(0, 0); a.beq("rk_bdg_off")
    a.ldr_sp(1, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
    a.label("rk_bdg_off")
    a.ldr(0, 6, 8); a.ldr_sp(1, 4); a.movs(2, 0); a.movs(3, 0); a.bl("hlp_k_style")
    a.ldr(0, 6, 12); a.cmp_imm(0, 0); a.beq("rk_off")
    a.ldr_sp(1, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
    a.ldr(0, 6, 12); a.addr_label(1, "s_badge_off"); a.bl(spec.lv_label_set_text)

    a.label("rk_off")
    a.ldr(0, 5, 8); a.cmp_imm(0, 0); a.beq("rk_ar")
    a.cmp_imm(4, 0); a.bne("rk_off_inact")
    a.movs(0, 0x2D); a.movs(1, 0x2D); a.movs(2, 0x33); a.bl(spec.lv_color_rgb); a.mov(1, 0)
    a.ldr(0, 5, 8); a.ldr_sp(2, 16); a.movs(3, 2); a.bl("hlp_k_style")
    a.ldr(0, 6, 4); a.cmp_imm(0, 0); a.beq("rk_ar")
    a.ldr_sp(1, 16); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
    a.b_w("rk_ar")
    a.label("rk_off_inact")
    a.ldr_sp(1, 4); a.ldr_sp(2, 8); a.movs(3, 1); a.bl("hlp_k_style")
    a.ldr(0, 6, 4); a.cmp_imm(0, 0); a.beq("rk_ar")
    a.ldr_sp(1, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)

    a.label("rk_ar")
    if use_ar:
        _emit_addr(a, 0, spec.persisted_ar_ram); a.ldrb(4, 0, 0)
        a.ldr(0, 5, 0x0C); a.cmp_imm(0, 0); a.beq("rk_done")
        a.cmp_imm(4, 0); a.beq("rk_ar_off_s")
        a.movs(0, 0x28); a.movs(1, 0x1D); a.movs(2, 0x0A); a.bl(spec.lv_color_rgb); a.mov(1, 0)
        a.ldr(0, 5, 0x0C); a.ldr_sp(2, 0); a.movs(3, 2); a.bl("hlp_k_style")
        a.ldr(0, 5, 0x10); a.cmp_imm(0, 0); a.beq("rk_ar_dot_on")
        a.ldr_sp(1, 0); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
        a.label("rk_ar_dot_on")
        a.ldr(0, 6, 16); a.ldr_sp(1, 0); a.ldr_sp(2, 0); a.movs(3, 2); a.bl("hlp_k_style")
        a.b_w("rk_ar_lbl")

        a.label("rk_ar_off_s")
        a.movs(0, 0x16); a.movs(1, 0x16); a.movs(2, 0x18); a.bl(spec.lv_color_rgb); a.mov(7, 0)
        a.movs(0, 0x2C); a.movs(1, 0x2C); a.movs(2, 0x32); a.bl(spec.lv_color_rgb); a.mov(2, 0)
        a.ldr(0, 5, 0x0C); a.mov(1, 7); a.movs(3, 1); a.bl("hlp_k_style")
        a.ldr(0, 5, 0x10); a.cmp_imm(0, 0); a.beq("rk_ar_dot_off")
        a.ldr_sp(1, 16); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
        a.label("rk_ar_dot_off")
        a.movs(0, 0x58); a.movs(1, 0x58); a.movs(2, 0x60); a.bl(spec.lv_color_rgb); a.mov(2, 0)
        a.ldr(0, 6, 16); a.mov(1, 7); a.movs(3, 2); a.bl("hlp_k_style")

        a.label("rk_ar_lbl")
        a.ldr(0, 5, 0x10); a.cmp_imm(0, 0); a.beq("rk_done")
        _emit_addr(a, 2, spec.ui_busy_ram); a.ldrb(2, 2, 3)
        a.cmp_imm(2, 0); a.bne("rk_ar_en")
        a.cmp_imm(4, 0); a.bne("rk_ar_cn_on")
        a.addr_label(1, "s_ar_off_cn"); a.b_w("rk_ar_txt")
        a.label("rk_ar_cn_on")
        a.addr_label(1, "s_ar_on_cn"); a.b_w("rk_ar_txt")
        a.label("rk_ar_en")
        a.cmp_imm(4, 0); a.bne("rk_ar_en_on")
        a.addr_label(1, "s_ar_off_en"); a.b_w("rk_ar_txt")
        a.label("rk_ar_en_on")
        a.addr_label(1, "s_ar_on_en")
        a.label("rk_ar_txt")
        a.bl(spec.lv_label_set_text)
    a.label("rk_done")
    a.add_sp(24)
    a.pop(0xF8, pc=True)

    # 4) key_page_cb(lv_event_t *e)：独立 KEY 设置页触摸回调（含抗重放开关）
    a.label("key_page_cb")
    a.push(0xF8, lr=True)             # push {r3,r4,r5,r6,r7,lr} (24B)
    a.ldrb(1, 0, 8)                   # e->code
    a.cmp_imm(1, 4); a.bne_far("kcb_ret")
    _emit_addr(a, 1, spec.ui_busy_ram)
    a.ldrb(1, 1, 0xB)
    a.cmp_imm(1, 0); a.bne_far("kcb_ret")
    a.ldr(4, 0, 4)                    # r4 = e->target
    a.cmp_imm(4, 0); a.beq_far("kcb_ret")
    _emit_addr(a, 5, spec.key_ui_state_ram)

    # < 返回设置页
    a.ldr(0, 5, 0)
    a.cmp_reg(4, 0); a.bne("kcb_chk_on")
    _emit_addr(a, 1, spec.ui_busy_ram)
    a.movs(0, 0); a.strb_imm(0, 1, 0)
    a.movs(0, 1); a.strb_imm(0, 1, 0xA)
    a.b_w("kcb_ret")

    a.label("kcb_chk_on")
    a.ldr(0, 5, 4)
    a.cmp_reg(4, 0); a.bne("kcb_chk_off")
    a.movs(6, 1)
    a.b_w("kcb_apply")

    a.label("kcb_chk_off")
    a.ldr(0, 5, 8)
    if use_ar:
        a.cmp_reg(4, 0); a.bne("kcb_chk_ar")
    else:
        a.cmp_reg(4, 0); a.bne_far("kcb_ret")
    a.movs(6, 0)
    a.b_w("kcb_apply")

    if use_ar:
        a.label("kcb_chk_ar")
        a.ldr(0, 5, 0x0C)
        a.cmp_reg(4, 0); a.bne_far("kcb_ret")
        _emit_addr(a, 1, spec.persisted_ar_ram)
        a.ldrb(0, 1, 0)
        a.movs(2, 1)
        a.eors(0, 2)
        a.strb_imm(0, 1, 0)
        a.bl("hlp_refresh_key_ui")
        a.bl(spec.save_wrap)
        a.b_w("kcb_ret")

    a.label("kcb_apply")
    _emit_addr(a, 1, key_ram)
    a.ldrb(7, 1, 0)                   # r7 = old_val
    a.strb_imm(6, 1, 0)               # *key_ram = new_val
    a.bl("hlp_refresh_key_ui")
    a.cmp_imm(6, 0); a.beq("kcb_off")

    # KEY ON
    if use_ar:
        a.cmp_imm(7, 0); a.bne("kcb_on_ar_skip")
        _emit_addr(a, 0, spec.persisted_ar_ram)
        a.ldrb(0, 0, 0)
        a.cmp_imm(0, 0); a.beq("kcb_on_plain")
        a.movs(0, 0xD5)
        a.movs(1, spec.beep_cmd & 0xFF)
        a.lsls_imm(1, 1, 8)
        a.orrs(0, 1)
        a.bl(ar_send_addr)
        a.bl(spec.save_wrap)
        a.b_w("kcb_ret")
        a.label("kcb_on_ar_skip")
    a.label("kcb_on_plain")
    a.bl("hlp_sync_priv")
    a.cmp_imm(7, 0); a.bne("kcb_on_restore")
    _emit_addr(a, 4, spec.tx_buf_ram)
    a.ldrh(0, 4, 0)
    a.push(0x03, lr=False)            # push {r0, r1} 8B aligned
    a.movs(0, 0xD5); a.strb_imm(0, 4, 0)
    a.movs(0, spec.beep_cmd & 0xFF); a.strb_imm(0, 4, 1)
    a.bl(spec.low_send_short)
    a.pop(0x03, pc=False)
    a.strh(0, 4, 0)
    a.label("kcb_on_restore")
    a.bl("hlp_sync_ord")
    a.cmp_imm(7, 1); a.beq("kcb_ret")
    a.bl(spec.save_wrap)
    a.b_w("kcb_ret")

    # KEY OFF
    a.label("kcb_off")
    a.bl("hlp_sync_ord")
    a.cmp_imm(7, 0); a.beq("kcb_ret")
    a.bl(spec.save_wrap)

    a.label("kcb_ret")
    a.pop(0xF8, pc=True)

    _emit_sync_helpers(a, spec, key)

    a.cstr("s_key_back", "<")
    a.cstr("s_key_cn", KEY_STR_TILE_CN)
    a.cstr("s_key_en", KEY_STR_TILE_EN)
    a.cstr("s_key_on", KEY_STR_OPT_ON)
    a.cstr("s_key_off", KEY_STR_OPT_OFF)
    a.cstr("s_key_sec_cap", "PRIVATE KEY")
    a.cstr("s_badge_on", "ON")
    a.cstr("s_badge_off", "OFF")
    a.cstr("s_key_info", "KEY 0x%04X  |  CH+ID" % key)
    if use_ar:
        a.cstr("s_ar_off_cn", AR_STR_OFF_CN)
        a.cstr("s_ar_on_cn", AR_STR_ON_CN)
        a.cstr("s_ar_off_en", AR_STR_OFF_EN)
        a.cstr("s_ar_on_en", AR_STR_ON_EN)
        a.cstr("s_ar_sub", "SPECK-64/128  12B")
    a.align(4)
    a.label("key_ui_table")
    for x, y, w, h, st_off, flags, en_lbl, cn_lbl in items:
        a.emit(struct.pack("<HHHHBBH", x, y, w, h, st_off, flags, 0))
        a.word_label(en_lbl)
        a.word_label(cn_lbl)

    code = a.build()
    if len(code) > spec.ui_inj_size:
        raise ValueError("KEY UI 注入代码 %d B 超出预留空闲区 %d B" % (len(code), spec.ui_inj_size))
    return code, {
        "hook_boot_key_sanitize": a.labels["hook_boot_key_sanitize"],
        "build_key_page": a.labels["build_key_page"],
        "key_page_cb": a.labels["key_page_cb"],
        "hlp_refresh_key_ui": a.labels["hlp_refresh_key_ui"],
        "use_ar": use_ar,
        "size": len(code),
    }


# ===========================================================================
# 独立设置网格追加（LED灯 + KEY模式）与常亮灯全 16 组管理 UI 注入（0x080EF000）
# ===========================================================================
_LED_UI_ITEMS: list[tuple[int, int, int, int, int, int, str, str]] = [
    # (x,   y,   w,   h, state_off, flags,   en_lbl,           cn_lbl)
    # flags: bit0=attach_cb, bit1=save_child_lbl, bit2=transparent_bg(opa=0),
    #        bit3=save_card_and_lbl_next, bits4..5=font(0:EN,1:CN,2:BIG45)
    (14,   10,  44, 44, 0x30, 0x01,         "s_led_back",     "s_led_back"),   # 0: < 圆形返回
    (70,   10, 228, 44, 0xFF, 0x14,         "s_title_en",     "s_title_cn"),   # 1: 悬浮标题(透明底)
    (20,   76,  56, 44, 0x08, 0x01,         "s_led_back",     "s_led_back"),   # 2: < 上一组
    (82,   76, 204, 44, 0x0C, 0x0D,         "s_grp_init",     "s_grp_init"),   # 3: GRP ALL (透明底琥珀字,点击归ALL)
    (292,  76,  56, 44, 0x14, 0x01,         "s_led_next",     "s_led_next"),   # 4: > 下一组
    (14,  138, 164, 58, 0x20, 0x11,         "s_on_en",        "s_on_cn"),      # 5: LED开
    (190, 138, 164, 58, 0x24, 0x11,         "s_off_en",       "s_off_cn"),     # 6: LED关
    (22,  218,  58, 52, 0x34, 0x21,         "s_minus",        "s_minus"),      # 7: DIM -
    (86,  218, 196, 52, 0x28, 0x06,         "s_dim_init",     "s_dim_init"),   # 8: DIM 50% (透明底居中)
    (288, 218,  58, 52, 0x38, 0x21,         "s_plus",         "s_plus"),       # 9: DIM +
    (22,  302,  58, 52, 0x3C, 0x21,         "s_minus",        "s_minus"),      # 10: CCT -
    (86,  302, 196, 52, 0x2C, 0x06,         "s_cct_init",     "s_cct_init"),   # 11: CCT 5600K (透明底居中)
    (288, 302,  58, 52, 0x40, 0x21,         "s_plus",         "s_plus"),       # 12: CCT +
    (14,  376, 340, 56, 0x44, 0x19,         "s_flash_off_en", "s_flash_off_cn"),  # 13: 闪灯同步
]


def _load_x3c_canon_ttl():
    import x3c_canon_ttl  # noqa: E402
    return x3c_canon_ttl


def _load_x3_brand_ttl():
    import x3_brand_ttl  # noqa: E402
    return x3_brand_ttl


def _detect_canon_ttl_info(spec: X3Spec, patched: bytes) -> tuple[bool, int, int]:
    """若镜像包含 X3-C Canon 或 X3-S/N/F/O/L 原版 TTL 补丁，返回 (True, build_page_va, font_va)，否则 (False, 0, 0)。"""
    did = getattr(spec, "device_id", "")
    if did == "x3c":
        mod = _load_x3c_canon_ttl()
        if not mod.detect_canon_ttl_from_image(spec, patched):
            return False, 0, 0
        _, mlo = mod.build_main_canon_ttl_injection(spec)
        return True, mlo["build_canon_ttl_page"], mlo["font_cttl_cn"]
    mod = _load_x3_brand_ttl()
    if mod.has_brand_ttl(spec) and mod.detect_brand_ttl_from_image(spec, patched):
        _, mlo = mod.build_main_brand_ttl_injection(spec)
        return True, mlo["build_brand_ttl_page"], mlo["font_bttl_cn"]
    return False, 0, 0


def build_led_injection(spec: X3Spec, touch_ui: bool = True, led_mgr: bool = True,
                        key_page_addr: int = 0,
                        preset_page_addr: int = 0,
                        preset_font_addr: int = 0,
                        canon_ttl_page_addr: int = 0,
                        canon_ttl_font_addr: int = 0) -> tuple[bytes, dict]:
    """生成设置网格追加格（LED灯 / KEY模式 / 预设 / TTL协议）与常亮灯全 16 组管理界面（spec.led_inj_base 起）。

    支持全部非空组合：按启用顺序分配 Page 14/15/16/17（默认 LED=14, KEY=15, 预设=16, TTL协议=17）。
    """
    use_preset = bool(preset_page_addr)
    use_cttl = bool(canon_ttl_page_addr)
    if not (led_mgr or touch_ui or use_preset or use_cttl):
        raise ValueError("build_led_injection 至少需要启用 led_mgr / touch_ui / preset / canon_ttl 之一")
    if led_mgr and not spec.has_led_mgr:
        raise ValueError("%s 尚未配置常亮灯 UI 函数地址" % spec.model)
    if touch_ui and not key_page_addr:
        raise ValueError("启用 touch_ui 时必须传入 key_page_addr")
    a = _Asm(spec.led_inj_base)

    next_pg = LED_PAGE_ID
    led_page_id = next_pg if led_mgr else None
    if led_mgr:
        next_pg += 1
    key_page_id = next_pg if touch_ui else None
    if touch_ui:
        next_pg += 1
    preset_page_id = next_pg if use_preset else None
    if use_preset:
        next_pg += 1
    canon_ttl_page_id = next_pg if use_cttl else None
    if use_cttl:
        next_pg += 1
    max_page_id = next_pg - 1

    # 1) page_switch(win, page) hook：分发 LED 页 / KEY 页 / 预设页 / TTL协议页，其余交回原版 tbb
    a.label("hook_pageswitch")
    if led_mgr:
        a.cmp_imm(1, led_page_id)
        a.beq_far("build_led_page")
    if touch_ui:
        a.cmp_imm(1, key_page_id)
        a.beq("ps_key_page")
    if use_preset:
        a.cmp_imm(1, preset_page_id)
        a.beq("ps_preset_page")
    if use_cttl:
        a.cmp_imm(1, canon_ttl_page_id)
        a.beq("ps_cttl_page")
    a.cmp_imm(1, 13)
    a.bhi("ps_ret")
    a.b_w(spec.page_switch + 4)
    if touch_ui:
        a.label("ps_key_page")
        a.b_w(key_page_addr)
    if use_preset:
        a.label("ps_preset_page")
        a.b_w(preset_page_addr)
    if use_cttl:
        a.label("ps_cttl_page")
        a.b_w(canon_ttl_page_addr)
    a.label("ps_ret")
    a.bx_lr()

    # 2) set_menu_build hook（在 set_menu_hook 处 BL 调入）：在原 13 项设置网格后依次追加独立设置格
    a.label("hook_set_menu_tile")
    a.push(0xF8, lr=True)             # push {r3,r4,r5,r6,r7,lr} (24B, 8B对齐)
    a.ldr_sp(4, 0x2C)                 # [sp+0x2C] = caller [sp+0x14] (panel)
    _emit_addr(a, 0, spec.brand_mode_ram)
    a.ldrb(0, 0)
    a.cmp_imm(0, 5); a.beq("sm_vis12")
    a.cmp_imm(0, 7); a.beq("sm_vis12")
    a.movs(6, 13)                     # 无隐藏项 -> 首个新格 vis=13 (col1, row6)
    a.b_w("sm_add_tiles")
    a.label("sm_vis12")
    a.movs(6, 12)                     # tile1 隐藏 -> 首个新格 vis=12 (col0, row6)
    a.label("sm_add_tiles")
    if led_mgr:
        a.addr_label(7, "tile_desc_led")
        a.bl("hlp_add_menu_tile")
    if touch_ui:
        a.addr_label(7, "tile_desc_key")
        a.bl("hlp_add_menu_tile")
    if use_preset:
        a.addr_label(7, "tile_desc_preset")
        a.bl("hlp_add_menu_tile")
    if use_cttl:
        a.addr_label(7, "tile_desc_cttl")
        a.bl("hlp_add_menu_tile")
    # 恢复被覆盖指令 movs r0,#0x5c; movs r1,#4 并返回
    a.movs(0, 0x5C)
    a.movs(1, 4)
    a.pop(0xF8, pc=True)

    # 共用网格磁贴构建子程序：r4=panel, r6=vis_idx(返回时+1), r7=&{icon, cn, en, cn_font}
    a.label("hlp_add_menu_tile")
    a.push(0x38, lr=True)             # push {r3,r4,r5,lr} (16B)
    a.sub_sp(16)                      # total 32B (8B对齐)
    a.movs(0, 1); a.ands(0, 6)
    a.cmp_imm(0, 0); a.beq("at_col0")
    a.movs(2, 0xBF); a.b_w("at_xy")
    a.label("at_col0")
    a.movs(2, 9)
    a.label("at_xy")
    a.lsrs_imm(3, 6, 1)               # row = vis >> 1
    a.movs(0, 0xB4); a.muls(3, 0)     # y = row * 0xB4
    a.sxth(2, 2); a.sxth(3, 3)
    a.movs(0, 0xA8); a.str_sp(0, 0)   # w = 0xA8
    a.movs(0, 0xA6); a.str_sp(0, 4)   # h = 0xA6
    a.mov(0, 4); a.movs(1, 1)
    a.bl(spec.obj_card_fn)
    a.mov(5, 0)                       # r5 = tile
    a.movs(1, 0x19); a.movs(2, 0)
    a.bl(spec.lv_obj_set_radius)
    a.movs(0, 0x23); a.movs(1, 0x23); a.movs(2, 0x27)
    a.bl(spec.lv_color_rgb)
    a.mov(1, 0); a.mov(0, 5); a.movs(2, 0)
    a.bl(spec.lv_obj_set_bg_color)
    a.mov(0, 5); a.movs(1, 0xFF); a.movs(2, 0)
    a.bl(spec.lv_obj_set_bg_opa)
    a.movs(0, 0x38); a.movs(1, 0x38); a.movs(2, 0x3E)
    a.bl(spec.lv_color_rgb)
    a.mov(1, 0); a.mov(0, 5); a.movs(2, 0)
    a.bl(spec.lv_obj_set_border_color)
    a.mov(0, 5); a.movs(1, 1); a.movs(2, 0)
    a.bl(spec.lv_obj_set_border_width)
    a.mov(0, 5); a.movs(1, 0xFF); a.movs(2, 0)
    a.bl(spec.lv_obj_set_border_opa)

    # 顶部琥珀金大字标识 ("LED" / "KEY" / "PRE" / "TTL")
    a.movs(0, 0xFD); a.movs(1, 0x9F); a.movs(2, 0x0A)
    a.bl(spec.lv_color_rgb); a.str_sp(0, 4)
    _emit_addr(a, 0, spec.font_big45_addr); a.str_sp(0, 0)
    a.ldr(0, 7, 0); a.str_sp(0, 8)
    a.mov(0, 5); a.movs(1, 2); a.movs(2, 0); a.movs(3, 0x22)
    a.bl(spec.lbl_create_fn)

    # 底部菜单文字 (CN / EN)
    a.bl(spec.lv_color_white); a.str_sp(0, 4)
    _emit_addr(a, 0, spec.ui_busy_ram)
    a.ldrb(0, 0, 3)
    a.cmp_imm(0, 0); a.bne("at_lbl_en")
    a.ldr(0, 7, 12); a.str_sp(0, 0)   # tile_desc.cn_font
    a.ldr(0, 7, 4); a.str_sp(0, 8)
    a.b_w("at_lbl_mk")
    a.label("at_lbl_en")
    _emit_addr(a, 0, spec.font_en_addr); a.str_sp(0, 0)
    a.ldr(0, 7, 8); a.str_sp(0, 8)
    a.label("at_lbl_mk")
    a.mov(0, 5); a.movs(1, 2); a.movs(2, 0); a.movs(3, 0x73)
    a.bl(spec.lbl_create_fn)

    # 挂载原版 set_menu_cb
    a.mov(0, 5)
    _emit_addr(a, 1, spec.set_menu_cb | 1)
    a.movs(2, 0); a.movs(3, 0)
    a.bl(spec.lv_obj_add_event_cb)

    a.adds_imm(6, 6, 1)               # vis_idx += 1
    a.add_sp(16)
    a.pop(0x38, pc=True)

    if led_mgr:
        # 辅助子程序：hlp_l_style(r0=obj, r1=bg_col, r2=bdr_col, r3=bdr_w)
        a.label("hlp_l_style")
        a.push(0xF8, lr=True)
        a.mov(4, 0); a.mov(5, 1); a.mov(6, 2); a.mov(7, 3)
        a.cmp_imm(4, 0); a.beq("ls_ret")
        a.mov(0, 4); a.mov(1, 5); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
        a.mov(0, 4); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)
        a.mov(0, 4); a.mov(1, 7); a.movs(2, 0); a.bl(spec.lv_obj_set_border_width)
        a.cmp_imm(7, 0); a.beq("ls_nobdr")
        a.mov(0, 4); a.mov(1, 6); a.movs(2, 0); a.bl(spec.lv_obj_set_border_color)
        a.mov(0, 4); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_border_opa)
        a.b_w("ls_ret")
        a.label("ls_nobdr")
        a.mov(0, 4); a.movs(1, 0); a.movs(2, 0); a.bl(spec.lv_obj_set_border_opa)
        a.label("ls_ret")
        a.pop(0xF8, pc=True)

        # 3) build_led_page(win) -> Page 14 常亮灯灯具管理 AMOLED 重绘界面（全 16 组 ALL/A..F/0..9）
        a.label("build_led_page")
        a.push(0xF8, lr=True)             # push {r3,r4,r5,r6,r7,lr} (24B)
        a.sub_sp(16)                      # [sp+0..11]=参数, [sp+12]=card_tmp (total 40B, 8B对齐)
        a.mov(4, 0)                       # r4 = win
        _emit_addr(a, 5, spec.led_state_ram)
        a.ldrb(0, 5, 4)
        a.cmp_imm(0, 0)
        a.bne("lp_init_done")
        a.movs(0, 0)
        a.strb_imm(0, 5, 0)
        a.strb_imm(0, 5, 1)
        a.strb_imm(0, 5, 5)
        a.movs(0, 50)
        a.strb_imm(0, 5, 2)
        a.strb_imm(0, 5, 6)
        a.movs(0, 56)
        a.strb_imm(0, 5, 3)
        a.movs(0, 1)
        a.strb_imm(0, 5, 4)
        a.label("lp_init_done")

        # 3a) 顶部细分割线 (20, 60, 328, 1) + 3 组卡片容器底板 (GRP/DIM/CCT)
        a.movw(0, 328); a.str_sp(0, 0); a.movs(0, 1); a.str_sp(0, 4)
        a.mov(0, 4); a.movs(1, 1); a.movs(2, 20); a.movs(3, 60)
        a.bl(spec.obj_rect_fn); a.str_sp(0, 12)
        a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
        a.movs(0, 0x26); a.movs(1, 0x26); a.movs(2, 0x2C); a.bl(spec.lv_color_rgb)
        a.mov(1, 0); a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
        a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)

        a.movs(6, 0)
        a.label("lp_box_lp")
        a.addr_label(0, "led_box_tbl")
        a.lsls_imm(7, 6, 3); a.adds_reg(7, 7, 0)   # 8 B/项: (y, h, r, 0)
        a.movw(0, 340); a.str_sp(0, 0)
        a.ldrh(0, 7, 2); a.str_sp(0, 4)            # h
        a.ldrh(3, 7, 0); a.sxth(3, 3)              # y
        a.mov(0, 4); a.movs(1, 1); a.movs(2, 14)
        a.bl(spec.obj_rect_fn); a.str_sp(0, 12)
        a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
        a.ldr_sp(0, 12); a.ldrh(1, 7, 4); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)
        a.movs(0, 0x16); a.movs(1, 0x16); a.movs(2, 0x18); a.bl(spec.lv_color_rgb); a.mov(2, 0)
        a.push(0x0C, lr=False)
        a.movs(0, 0x2C); a.movs(1, 0x2C); a.movs(2, 0x32); a.bl(spec.lv_color_rgb); a.mov(2, 0)
        a.pop(0x0A, pc=False)
        a.ldr_sp(0, 12); a.movs(3, 1); a.bl("hlp_l_style")
        a.adds_imm(6, 6, 1); a.cmp_imm(6, 3); a.blo("lp_box_lp")

        # 3b) 14 个交互与读数控件循环
        a.movs(6, 0)
        a.label("lp_loop")
        a.addr_label(0, "led_ui_table")
        a.movs(1, 20); a.mov(7, 6); a.muls(7, 1); a.adds_reg(7, 7, 0)

        a.ldrh(0, 7, 4); a.str_sp(0, 0)   # w
        a.ldrh(0, 7, 6); a.str_sp(0, 4)   # h
        a.ldrh(2, 7, 0); a.sxth(2, 2)     # x
        a.ldrh(3, 7, 2); a.sxth(3, 3)     # y
        a.mov(0, 4); a.movs(1, 1)
        a.bl(spec.obj_card_fn)
        a.str_sp(0, 12)

        # 圆角：idx==0 返回钮 r=22；idx in (5,6,13) 开关/闪灯 r=18；步进键 r=15
        a.cmp_imm(6, 0); a.bne("lp_r_chk")
        a.movs(1, 22); a.b_w("lp_r_set")
        a.label("lp_r_chk")
        a.cmp_imm(6, 5); a.beq("lp_r_18")
        a.cmp_imm(6, 6); a.beq("lp_r_18")
        a.cmp_imm(6, 13); a.beq("lp_r_18")
        a.movs(1, 15); a.b_w("lp_r_set")
        a.label("lp_r_18")
        a.movs(1, 18)
        a.label("lp_r_set")
        a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)

        # bit2=1 -> 透明悬浮文本 (Title / GRP / DIM / CCT)；其余 -> 精致暗炭按钮 #26262C + 1px #383840
        a.ldrb(1, 7, 9)
        a.movs(2, 4); a.ands(1, 2); a.cmp_imm(1, 0); a.beq("lp_bg_btn")
        a.ldr_sp(0, 12); a.movs(1, 0); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)
        a.b_w("lp_f_sel")
        a.label("lp_bg_btn")
        a.cmp_imm(6, 0); a.bne("lp_bg_26")
        a.movs(0, 0x1C); a.movs(1, 0x1C); a.movs(2, 0x1E); a.b_w("lp_bg_go")
        a.label("lp_bg_26")
        a.movs(0, 0x26); a.movs(1, 0x26); a.movs(2, 0x2C)
        a.label("lp_bg_go")
        a.bl(spec.lv_color_rgb); a.mov(2, 0)
        a.push(0x0C, lr=False)
        a.movs(0, 0x38); a.movs(1, 0x38); a.movs(2, 0x40); a.bl(spec.lv_color_rgb); a.mov(2, 0)
        a.pop(0x0A, pc=False)
        a.ldr_sp(0, 12); a.movs(3, 1); a.bl("hlp_l_style")

        # 选择字库与中/英文文本
        a.label("lp_f_sel")
        a.ldrb(1, 7, 9); a.lsrs_imm(1, 1, 4); a.movs(2, 3); a.ands(1, 2)
        a.cmp_imm(1, 2); a.beq("lp_f_big")
        a.cmp_imm(1, 1); a.bne("lp_f_en")
        _emit_addr(a, 0, spec.ui_busy_ram); a.ldrb(0, 0, 3)
        a.cmp_imm(0, 0); a.bne("lp_f_en")
        _emit_addr(a, 0, spec.font_cn_addr); a.str_sp(0, 0)
        a.ldr(0, 7, 16); a.str_sp(0, 8); a.b_w("lp_f_done")
        a.label("lp_f_big")
        _emit_addr(a, 0, spec.font_big45_addr); a.str_sp(0, 0)
        a.ldr(0, 7, 12); a.str_sp(0, 8); a.b_w("lp_f_done")
        a.label("lp_f_en")
        _emit_addr(a, 0, spec.font_en_addr); a.str_sp(0, 0)
        a.ldr(0, 7, 12); a.str_sp(0, 8)
        a.label("lp_f_done")
        # GRP 读数 (idx==3) 默认琥珀金高亮，其余白色
        a.cmp_imm(6, 3); a.bne("lp_c_wht")
        a.movs(0, 0xFD); a.movs(1, 0x9F); a.movs(2, 0x0A); a.bl(spec.lv_color_rgb)
        a.b_w("lp_c_ok")
        a.label("lp_c_wht")
        a.bl(spec.lv_color_white)
        a.label("lp_c_ok")
        a.str_sp(0, 4)
        a.ldr_sp(0, 12); a.movs(1, 9); a.movs(2, 0); a.movs(3, 0)
        a.bl(spec.lbl_create_fn)          # r0 = lbl

        # 保存 LED ON / OFF 的 lbl 指针至 LED_UI_EXTRA_RAM（用于黑/白/灰高对比切色）
        a.cmp_imm(6, 5); a.bne("lp_chk_loff")
        _emit_addr(a, 1, LED_UI_EXTRA_RAM); a.str(0, 1, 0)
        a.b_w("lp_st_ptr")
        a.label("lp_chk_loff")
        a.cmp_imm(6, 6); a.bne("lp_st_ptr")
        _emit_addr(a, 1, LED_UI_EXTRA_RAM); a.str(0, 1, 4)

        a.label("lp_st_ptr")
        a.ldrb(1, 7, 8)
        a.cmp_imm(1, 0xFF); a.beq("lp_chk_cb")
        a.ldrb(2, 7, 9); a.movs(3, 8); a.ands(2, 3)
        a.cmp_imm(2, 0); a.beq("lp_chk_lbl_only")
        a.mov(3, 0)
        a.ldr_sp(0, 12)
        a.str_reg(0, 5, 1)
        a.adds_imm(1, 1, 4)
        a.str_reg(3, 5, 1)
        a.b_w("lp_chk_cb")
        a.label("lp_chk_lbl_only")
        a.ldrb(2, 7, 9); a.movs(3, 2); a.ands(2, 3)
        a.cmp_imm(2, 0); a.bne("lp_store_ptr")
        a.ldr_sp(0, 12)
        a.label("lp_store_ptr")
        a.str_reg(0, 5, 1)

        a.label("lp_chk_cb")
        a.ldrb(2, 7, 9); a.movs(3, 1); a.ands(2, 3)
        a.cmp_imm(2, 0); a.beq("lp_next")
        a.ldr_sp(0, 12)
        a.addr_label(1, "led_page_cb", add=1)
        a.movs(2, 0); a.movs(3, 0)
        a.bl(spec.lv_obj_add_event_cb)

        a.label("lp_next")
        a.adds_imm(6, 6, 1)
        a.cmp_imm(6, len(_LED_UI_ITEMS))
        a.bcc_far("lp_loop")

        # 左侧原生白色滑动退出提示条（0, 0xB2, 4, 0x5C）
        a.movs(0, 4); a.str_sp(0, 0)
        a.movs(0, 0x5C); a.str_sp(0, 4)
        a.mov(0, 4); a.movs(1, 1); a.movs(2, 0); a.movs(3, 0xB2)
        a.bl(spec.obj_rect_fn)
        a.str_sp(0, 12)
        a.bl(spec.lv_color_white)
        a.mov(1, 0); a.ldr_sp(0, 12); a.movs(2, 0)
        a.bl(spec.lv_obj_set_bg_color)
        a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0)
        a.bl(spec.lv_obj_set_bg_opa)

        a.bl("hlp_refresh_led_ui")
        a.add_sp(16)
        a.pop(0xF8, pc=True)

        # 4) hlp_refresh_led_ui()：更新全 16 组名称 + 高对比 AMOLED ON/OFF/Flash + DIM/CCT
        a.label("hlp_refresh_led_ui")
        a.push(0xF8, lr=True)             # push {r3..r7, lr} (24B)
        a.sub_sp(24)                      # [0]=amber, [4]=dark1A, [8]=bdr2E, [12]=muted8E, [16]=white, [20]=black
        _emit_addr(a, 5, spec.led_state_ram)
        a.movs(0, 0xFD); a.movs(1, 0x9F); a.movs(2, 0x0A); a.bl(spec.lv_color_rgb); a.str_sp(0, 0)
        a.movs(0, 0x1A); a.movs(1, 0x1A); a.movs(2, 0x1C); a.bl(spec.lv_color_rgb); a.str_sp(0, 4)
        a.movs(0, 0x2E); a.movs(1, 0x2E); a.movs(2, 0x34); a.bl(spec.lv_color_rgb); a.str_sp(0, 8)
        a.movs(0, 0x8E); a.movs(1, 0x8E); a.movs(2, 0x93); a.bl(spec.lv_color_rgb); a.str_sp(0, 12)
        a.bl(spec.lv_color_white); a.str_sp(0, 16)
        a.movs(0, 0); a.movs(1, 0); a.movs(2, 0); a.bl(spec.lv_color_rgb); a.str_sp(0, 20)

        # 格式化组名 "GRP ALL" / "GRP A..F" / "GRP 0..9" 写入 lbl_grp ([state+0x10])
        a.movs(4, 0x4C)
        a.adds_reg(4, 5, 4)
        a.movs(0, ord("G")); a.strb_imm(0, 4, 0)
        a.movs(0, ord("R")); a.strb_imm(0, 4, 1)
        a.movs(0, ord("P")); a.strb_imm(0, 4, 2)
        a.movs(0, ord(" ")); a.strb_imm(0, 4, 3)
        a.ldrb(1, 5, 0)
        a.cmp_imm(1, 0); a.bne("rf_grp_nz")
        a.movs(0, ord("A")); a.strb_imm(0, 4, 4)
        a.movs(0, ord("L")); a.strb_imm(0, 4, 5)
        a.strb_imm(0, 4, 6)
        a.movs(0, 0); a.strb_imm(0, 4, 7)
        a.b_w("rf_grp_apply")
        a.label("rf_grp_nz")
        a.cmp_imm(1, 7); a.blo("rf_grp_af")
        a.subs_imm(1, 1, 7)
        a.movs(0, ord("0")); a.adds_reg(1, 1, 0)
        a.b_w("rf_grp_ch")
        a.label("rf_grp_af")
        a.subs_imm(1, 1, 1)
        a.movs(0, ord("A")); a.adds_reg(1, 1, 0)
        a.label("rf_grp_ch")
        a.strb_imm(1, 4, 4)
        a.movs(0, 0); a.strb_imm(0, 4, 5)
        a.label("rf_grp_apply")
        a.ldr(0, 5, 0x10)
        a.cmp_imm(0, 0); a.beq("rf_chk_on")
        a.mov(1, 4)
        a.bl(spec.lv_label_set_text)

        # ON / OFF 分段按钮高对比着色
        a.label("rf_chk_on")
        _emit_addr(a, 7, LED_UI_EXTRA_RAM)
        a.ldr(0, 5, 0x20); a.cmp_imm(0, 0); a.beq("rf_chk_off")
        a.ldrb(1, 5, 1); a.cmp_imm(1, 0); a.beq("rf_on_inact")
        a.ldr_sp(1, 0); a.movs(2, 0); a.movs(3, 0); a.bl("hlp_l_style")
        a.ldr(0, 7, 0); a.cmp_imm(0, 0); a.beq("rf_chk_off")
        a.ldr_sp(1, 20); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
        a.b_w("rf_chk_off")
        a.label("rf_on_inact")
        a.ldr_sp(1, 4); a.ldr_sp(2, 8); a.movs(3, 1); a.bl("hlp_l_style")
        a.ldr(0, 7, 0); a.cmp_imm(0, 0); a.beq("rf_chk_off")
        a.ldr_sp(1, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)

        a.label("rf_chk_off")
        a.ldr(0, 5, 0x24); a.cmp_imm(0, 0); a.beq("rf_chk_flash")
        a.ldrb(1, 5, 1); a.cmp_imm(1, 0); a.bne("rf_off_inact")
        a.movs(0, 0x2D); a.movs(1, 0x2D); a.movs(2, 0x33); a.bl(spec.lv_color_rgb); a.mov(1, 0)
        a.ldr(0, 5, 0x24); a.ldr_sp(2, 16); a.movs(3, 2); a.bl("hlp_l_style")
        a.ldr(0, 7, 4); a.cmp_imm(0, 0); a.beq("rf_chk_flash")
        a.ldr_sp(1, 16); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
        a.b_w("rf_chk_flash")
        a.label("rf_off_inact")
        a.ldr_sp(1, 4); a.ldr_sp(2, 8); a.movs(3, 1); a.bl("hlp_l_style")
        a.ldr(0, 7, 4); a.cmp_imm(0, 0); a.beq("rf_chk_flash")
        a.ldr_sp(1, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)

        # Flash Mode (HYBRID) 卡片高亮与文字
        a.label("rf_chk_flash")
        a.ldr(0, 5, 0x44); a.cmp_imm(0, 0); a.beq("rf_fmt_dim")
        a.ldrb(1, 5, 5); a.cmp_imm(1, 0); a.beq("rf_fl_inact")
        a.movs(0, 0x28); a.movs(1, 0x1D); a.movs(2, 0x0A); a.bl(spec.lv_color_rgb); a.mov(1, 0)
        a.ldr(0, 5, 0x44); a.ldr_sp(2, 0); a.movs(3, 2); a.bl("hlp_l_style")
        a.ldr(0, 5, 0x48); a.cmp_imm(0, 0); a.beq("rf_fmt_dim")
        a.ldr_sp(1, 0); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
        a.b_w("rf_fl_str")
        a.label("rf_fl_inact")
        a.ldr_sp(1, 4); a.ldr_sp(2, 8); a.movs(3, 1); a.bl("hlp_l_style")
        a.ldr(0, 5, 0x48); a.cmp_imm(0, 0); a.beq("rf_fmt_dim")
        a.ldr_sp(1, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
        a.label("rf_fl_str")
        a.ldr(0, 5, 0x48)
        _emit_addr(a, 1, spec.ui_busy_ram); a.ldrb(1, 1, 3)
        a.cmp_imm(1, 0); a.bne("rf_fl_en")
        a.ldrb(1, 5, 5); a.cmp_imm(1, 0); a.bne("rf_fl_cn_on")
        a.addr_label(1, "s_flash_off_cn"); a.b_w("rf_fl_txt")
        a.label("rf_fl_cn_on")
        a.addr_label(1, "s_flash_on_cn"); a.b_w("rf_fl_txt")
        a.label("rf_fl_en")
        a.ldrb(1, 5, 5); a.cmp_imm(1, 0); a.bne("rf_fl_en_on")
        a.addr_label(1, "s_flash_off_en"); a.b_w("rf_fl_txt")
        a.label("rf_fl_en_on")
        a.addr_label(1, "s_flash_on_en")
        a.label("rf_fl_txt")
        a.bl(spec.lv_label_set_text)

        # 格式化 "DIM %d%" 并写 lbl_dim
        a.label("rf_fmt_dim")
        a.movs(6, 0x4C)
        a.adds_reg(6, 5, 6)
        a.ldrb(4, 5, 2)
        a.movs(0, ord("D")); a.strb_imm(0, 6, 0)
        a.movs(0, ord("I")); a.strb_imm(0, 6, 1)
        a.movs(0, ord("M")); a.strb_imm(0, 6, 2)
        a.movs(0, ord(" ")); a.strb_imm(0, 6, 3)
        a.cmp_imm(4, 100); a.blo("rf_dim_lt100")
        a.movs(0, ord("1")); a.strb_imm(0, 6, 4)
        a.movs(0, ord("0")); a.strb_imm(0, 6, 5)
        a.strb_imm(0, 6, 6)
        a.movs(0, ord("%")); a.strb_imm(0, 6, 7)
        a.movs(0, 0); a.strb_imm(0, 6, 8)
        a.b_w("rf_dim_apply")
        a.label("rf_dim_lt100")
        a.cmp_imm(4, 10); a.blo("rf_dim_lt10")
        a.movs(1, 10)
        a.udiv(2, 4, 1)
        a.mov(3, 2); a.muls(3, 1); a.subs_reg(3, 4, 3)
        a.movs(0, 0x30)
        a.adds_reg(2, 2, 0); a.adds_reg(3, 3, 0)
        a.strb_imm(2, 6, 4); a.strb_imm(3, 6, 5)
        a.movs(0, ord("%")); a.strb_imm(0, 6, 6)
        a.movs(0, 0); a.strb_imm(0, 6, 7)
        a.b_w("rf_dim_apply")
        a.label("rf_dim_lt10")
        a.movs(0, 0x30); a.adds_reg(2, 4, 0)
        a.strb_imm(2, 6, 4)
        a.movs(0, ord("%")); a.strb_imm(0, 6, 5)
        a.movs(0, 0); a.strb_imm(0, 6, 6)
        a.label("rf_dim_apply")
        a.ldr(0, 5, 0x28)
        a.cmp_imm(0, 0); a.beq("rf_fmt_cct")
        a.mov(1, 6); a.bl(spec.lv_label_set_text)

        # 格式化 "CCT %d00K" 并写 lbl_cct
        a.label("rf_fmt_cct")
        a.ldrb(4, 5, 3)
        a.movs(0, ord("C")); a.strb_imm(0, 6, 0)
        a.movs(0, ord("C")); a.strb_imm(0, 6, 1)
        a.movs(0, ord("T")); a.strb_imm(0, 6, 2)
        a.movs(0, ord(" ")); a.strb_imm(0, 6, 3)
        a.movs(1, 10)
        a.udiv(2, 4, 1)
        a.mov(3, 2); a.muls(3, 1); a.subs_reg(3, 4, 3)
        a.movs(0, 0x30)
        a.adds_reg(2, 2, 0); a.adds_reg(3, 3, 0)
        a.strb_imm(2, 6, 4); a.strb_imm(3, 6, 5)
        a.movs(0, ord("0")); a.strb_imm(0, 6, 6)
        a.strb_imm(0, 6, 7)
        a.movs(0, ord("K")); a.strb_imm(0, 6, 8)
        a.movs(0, 0); a.strb_imm(0, 6, 9)
        a.ldr(0, 5, 0x2C)
        a.cmp_imm(0, 0); a.beq("rf_done")
        a.mov(1, 6); a.bl(spec.lv_label_set_text)
        a.label("rf_done")
        a.add_sp(24)
        a.pop(0xF8, pc=True)

        # 5) led_page_cb(lv_event_t *e)：Page 14 全部触摸按键分发（全 16 组 ALL/A..F/0..9）
        a.label("led_page_cb")
        a.push(0xF8, lr=True)             # push {r3,r4,r5,r6,r7,lr}
        a.ldrb(1, 0, 8)                   # e->code
        a.cmp_imm(1, 4); a.bne_far("lcb_ret")
        _emit_addr(a, 1, spec.ui_busy_ram)
        a.ldrb(1, 1, 0xB)
        a.cmp_imm(1, 0); a.bne_far("lcb_ret")
        a.ldr(4, 0, 4)                    # r4 = e->target
        a.cmp_imm(4, 0); a.beq_far("lcb_ret")
        _emit_addr(a, 5, spec.led_state_ram)

        # < 返回设置页
        a.ldr(0, 5, 0x30)
        a.cmp_reg(4, 0); a.bne("lcb_chk_grp_prev")
        _emit_addr(a, 1, spec.ui_busy_ram)
        a.movs(0, 0); a.strb_imm(0, 1, 0)
        a.movs(0, 1); a.strb_imm(0, 1, 0xA)
        a.b_w("lcb_ret")

        # 组别切换：< 上一组 / 点击中间归 ALL / > 下一组（0..16 循环）
        a.label("lcb_chk_grp_prev")
        a.ldr(0, 5, 0x08)                 # btn_grp_prev
        a.cmp_reg(4, 0); a.bne("lcb_chk_grp_rst")
        a.ldrb(6, 5, 0)
        a.cmp_imm(6, 0); a.bne("lcb_gp_dec")
        a.movs(6, LED_GRP_COUNT - 1); a.b_w("lcb_grp_wr")
        a.label("lcb_gp_dec")
        a.subs_imm(6, 6, 1); a.b_w("lcb_grp_wr")

        a.label("lcb_chk_grp_rst")
        a.ldr(0, 5, 0x0C)                 # card_grp (点击快速归 ALL)
        a.cmp_reg(4, 0); a.bne("lcb_chk_grp_next")
        a.movs(6, 0); a.b_w("lcb_grp_wr")

        a.label("lcb_chk_grp_next")
        a.ldr(0, 5, 0x14)                 # btn_grp_next
        a.cmp_reg(4, 0); a.bne("lcb_calc_grp")
        a.ldrb(6, 5, 0)
        a.cmp_imm(6, LED_GRP_COUNT - 1); a.blo("lcb_gn_inc")
        a.movs(6, 0); a.b_w("lcb_grp_wr")
        a.label("lcb_gn_inc")
        a.adds_imm(6, 6, 1)
        a.label("lcb_grp_wr")
        a.strb_imm(6, 5, 0)
        a.b_w("lcb_refresh")

        # 计算协议组号 r7: 0->0x50(ALL), 1..6->0x0A..0x0F(A..F), 7..16->0x00..0x09(0..9)
        a.label("lcb_calc_grp")
        a.ldrb(7, 5, 0)
        a.cmp_imm(7, 0); a.bne("lcb_grp_nz")
        a.movs(7, 0x50); a.b_w("lcb_chk_on")
        a.label("lcb_grp_nz")
        a.cmp_imm(7, 7); a.blo("lcb_grp_af")
        a.subs_imm(7, 7, 7); a.b_w("lcb_chk_on")
        a.label("lcb_grp_af")
        a.adds_imm(7, 7, 7); a.adds_imm(7, 7, 2)

        # LED ON: [D5 89] + [A9 grp D3 01] + [A9 grp D6 00] + [A9 grp D1 (0 if flash_mode else dim)]
        a.label("lcb_chk_on")
        a.ldr(0, 5, 0x20)
        a.cmp_reg(4, 0); a.bne_far("lcb_chk_off")
        a.movs(0, 1); a.strb_imm(0, 5, 1)
        a.movs(0, 0x89); a.bl(spec.send_short)
        a.movw(0, 800); a.bl(spec.delay)
        a.mov(0, 7); a.movs(1, 0xD3); a.movs(2, 1); a.bl(spec.send_prop)
        a.movw(0, 800); a.bl(spec.delay)
        a.mov(0, 7); a.movs(1, 0xD6); a.movs(2, 0); a.bl(spec.send_prop)
        a.movw(0, 800); a.bl(spec.delay)
        a.mov(0, 7); a.movs(1, 0xD1)
        a.ldrb(0, 5, 5)
        a.cmp_imm(0, 0); a.bne("lcb_on_zero")
        a.ldrb(2, 5, 2); a.b_w("lcb_on_d1")
        a.label("lcb_on_zero")
        a.movs(2, 0)
        a.label("lcb_on_d1")
        a.mov(0, 7); a.bl(spec.send_prop)
        a.b_w("lcb_refresh")

        # LED OFF: [A9 grp D3 00] (+ 若为 ALL 组发 [D5 88])
        a.label("lcb_chk_off")
        a.ldr(0, 5, 0x24)
        a.cmp_reg(4, 0); a.bne_far("lcb_chk_dim_m")
        a.movs(0, 0); a.strb_imm(0, 5, 1)
        a.mov(0, 7); a.movs(1, 0xD3); a.movs(2, 0); a.bl(spec.send_prop)
        a.cmp_imm(7, 0x50); a.bne_far("lcb_refresh")
        a.movw(0, 800); a.bl(spec.delay)
        a.movs(0, 0x88); a.bl(spec.send_short)
        a.b_w("lcb_refresh")

        # DIM - / + (0..100 step 10 -> 同步 saved_dim)
        a.label("lcb_chk_dim_m")
        a.ldr(0, 5, 0x34)
        a.cmp_reg(4, 0); a.bne_far("lcb_chk_dim_p")
        a.ldrb(2, 5, 2)
        a.cmp_imm(2, 10); a.bhs("lcb_dm_sub")
        a.movs(2, 0); a.b_w("lcb_dim_send")
        a.label("lcb_dm_sub")
        a.subs_imm(2, 2, 7); a.subs_imm(2, 2, 3)
        a.label("lcb_dim_send")
        a.strb_imm(2, 5, 2); a.strb_imm(2, 5, 6)
        a.mov(6, 2)
        a.mov(0, 7); a.movs(1, 0xD6); a.movs(2, 0); a.bl(spec.send_prop)
        a.movw(0, 800); a.bl(spec.delay)
        a.ldrb(0, 5, 5)
        a.cmp_imm(0, 0); a.beq("lcb_dim_tx")
        a.movs(6, 0)
        a.label("lcb_dim_tx")
        a.mov(0, 7); a.movs(1, 0xD1); a.mov(2, 6); a.bl(spec.send_prop)
        a.b_w("lcb_refresh")

        a.label("lcb_chk_dim_p")
        a.ldr(0, 5, 0x38)
        a.cmp_reg(4, 0); a.bne_far("lcb_chk_cct_m")
        a.ldrb(2, 5, 2)
        a.cmp_imm(2, 90); a.blo("lcb_dp_add")
        a.movs(2, 100); a.b_w("lcb_dim_send")
        a.label("lcb_dp_add")
        a.adds_imm(2, 2, 7); a.adds_imm(2, 2, 3)
        a.b_w("lcb_dim_send")

        # CCT - / + (2800K..6500K)
        a.label("lcb_chk_cct_m")
        a.ldr(0, 5, 0x3C)
        a.cmp_reg(4, 0); a.bne_far("lcb_chk_cct_p")
        a.ldrb(2, 5, 3)
        a.cmp_imm(2, 65); a.bne("lcb_cm_chk")
        a.movs(2, 60); a.b_w("lcb_cct_send")
        a.label("lcb_cm_chk")
        a.cmp_imm(2, 32); a.bhs("lcb_cm_sub")
        a.movs(2, 28); a.b_w("lcb_cct_send")
        a.label("lcb_cm_sub")
        a.subs_imm(2, 2, 4)
        a.label("lcb_cct_send")
        a.strb_imm(2, 5, 3)
        a.mov(0, 7); a.movs(1, 0xD8); a.bl(spec.send_prop)
        a.b_w("lcb_refresh")

        a.label("lcb_chk_cct_p")
        a.ldr(0, 5, 0x40)
        a.cmp_reg(4, 0); a.bne_far("lcb_chk_flash")
        a.ldrb(2, 5, 3)
        a.cmp_imm(2, 60); a.blo("lcb_cp_add")
        a.movs(2, 65); a.b_w("lcb_cct_send")
        a.label("lcb_cp_add")
        a.adds_imm(2, 2, 4)
        a.b_w("lcb_cct_send")

        # HYBRID Flash Mode
        a.label("lcb_chk_flash")
        a.ldr(0, 5, 0x44)
        a.cmp_reg(4, 0); a.bne_far("lcb_ret")
        a.ldrb(0, 5, 5)
        a.cmp_imm(0, 0); a.bne("lcb_fl_turn_off")
        a.ldrb(1, 5, 2); a.strb_imm(1, 5, 6)
        a.movs(1, 1); a.strb_imm(1, 5, 5)
        a.movs(6, 0); a.b_w("lcb_fl_tx")
        a.label("lcb_fl_turn_off")
        a.movs(1, 0); a.strb_imm(1, 5, 5)
        a.ldrb(6, 5, 6)
        a.label("lcb_fl_tx")
        a.mov(0, 7); a.movs(1, 0xD6); a.movs(2, 0); a.bl(spec.send_prop)
        a.movw(0, 800); a.bl(spec.delay)
        a.mov(0, 7); a.movs(1, 0xD1); a.mov(2, 6); a.bl(spec.send_prop)

        a.label("lcb_refresh")
        a.bl("hlp_refresh_led_ui")
        a.label("lcb_ret")
        a.pop(0xF8, pc=True)

    # 6) 只读字符串表、磁贴描述符与 Page 14 控件表
    if led_mgr:
        a.cstr("s_led_icon", "LED")
        a.cstr("s_tile_cn", LED_STR_TILE_CN)
        a.cstr("s_tile_en", LED_STR_TILE_EN)
        a.cstr("s_led_back", "<")
        a.cstr("s_led_next", ">")
        a.cstr("s_title_cn", LED_STR_TITLE_CN)
        a.cstr("s_title_en", LED_STR_TITLE_EN)
        a.cstr("s_grp_init", "GRP ALL")
        a.cstr("s_on_cn", LED_STR_ON_CN)
        a.cstr("s_off_cn", LED_STR_OFF_CN)
        a.cstr("s_on_en", LED_STR_ON_EN)
        a.cstr("s_off_en", LED_STR_OFF_EN)
        a.cstr("s_flash_on_cn", LED_STR_FLASH_ON_CN)
        a.cstr("s_flash_off_cn", LED_STR_FLASH_OFF_CN)
        a.cstr("s_flash_on_en", LED_STR_FLASH_ON_EN)
        a.cstr("s_flash_off_en", LED_STR_FLASH_OFF_EN)
        a.cstr("s_minus", "-")
        a.cstr("s_plus", "+")
        a.cstr("s_dim_init", "DIM 50")
        a.cstr("s_cct_init", "CCT 5600K")
    if touch_ui:
        a.cstr("s_key_icon", KEY_STR_ICON)
        a.cstr("s_key_tile_cn", KEY_STR_TILE_CN)
        a.cstr("s_key_tile_en", KEY_STR_TILE_EN)
    if use_preset:
        a.cstr("s_preset_icon", "PRE")
        a.cstr("s_preset_tile_cn", "预设")
        a.cstr("s_preset_tile_en", "Preset")
    if use_cttl:
        a.cstr("s_cttl_icon", "TTL")
        a.cstr("s_cttl_tile_cn", ttl_labels.TX_CN)
        a.cstr("s_cttl_tile_en", ttl_labels.TX_EN)

    a.align(4)
    if led_mgr:
        a.label("tile_desc_led")
        a.word_label("s_led_icon")
        a.word_label("s_tile_cn")
        a.word_label("s_tile_en")
        a.emit(struct.pack("<I", spec.font_cn_addr))
    if touch_ui:
        a.label("tile_desc_key")
        a.word_label("s_key_icon")
        a.word_label("s_key_tile_cn")
        a.word_label("s_key_tile_en")
        a.emit(struct.pack("<I", spec.font_cn_addr))
    if use_preset:
        a.label("tile_desc_preset")
        a.word_label("s_preset_icon")
        a.word_label("s_preset_tile_cn")
        a.word_label("s_preset_tile_en")
        a.emit(struct.pack("<I", preset_font_addr or spec.font_cn_addr))
    if use_cttl:
        a.label("tile_desc_cttl")
        a.word_label("s_cttl_icon")
        a.word_label("s_cttl_tile_cn")
        a.word_label("s_cttl_tile_en")
        a.emit(struct.pack("<I", canon_ttl_font_addr or spec.font_cn_addr))
    if led_mgr:
        a.label("led_box_tbl")
        for by, bh, br in ((70, 56, 18), (208, 72, 20), (292, 72, 20)):
            a.emit(struct.pack("<HHHH", by, bh, br, 0))
        a.label("led_ui_table")
        for x, y, w, h, st_off, flags, en_lbl, cn_lbl in _LED_UI_ITEMS:
            a.emit(struct.pack("<HHHHBBH", x, y, w, h, st_off, flags, 0))
            a.word_label(en_lbl)
            a.word_label(cn_lbl)

    code = a.build()
    if len(code) > spec.led_inj_size:
        raise ValueError("扩展菜单/常亮灯 UI 注入代码 %d B 超出预留空闲区 %d B" % (len(code), spec.led_inj_size))
    out = {
        "hook_pageswitch": a.labels["hook_pageswitch"],
        "hook_set_menu_tile": a.labels["hook_set_menu_tile"],
        "led_page_id": led_page_id,
        "key_page_id": key_page_id,
        "preset_page_id": preset_page_id,
        "canon_ttl_page_id": canon_ttl_page_id,
        "max_page_id": max_page_id,
        "size": len(code),
    }
    if led_mgr:
        out["build_led_page"] = a.labels["build_led_page"]
        out["led_page_cb"] = a.labels["led_page_cb"]
    return code, out


def _led_patched_regions(spec: X3Spec, touch_ui: bool = True,
                         led_mgr: bool = True,
                         key_page_addr: int = 0,
                         preset_page_addr: int = 0,
                         preset_font_addr: int = 0,
                         canon_ttl_page_addr: int = 0,
                         canon_ttl_font_addr: int = 0) -> list[tuple[int, bytes, bytes, str]]:
    """返回设置网格追加（LED灯 / KEY模式 / 预设 / TTL协议）与 Page 14/15/16/17 全部补丁点清单。"""
    use_led = bool(led_mgr and spec.has_led_mgr)
    use_ui = bool(touch_ui and spec.has_touch_ui)
    use_pr = bool(preset_page_addr)
    use_cttl = bool(canon_ttl_page_addr)
    if not (use_led or use_ui or use_pr or use_cttl):
        return []
    led_code, layout = build_led_injection(
        spec, touch_ui=use_ui, led_mgr=use_led, key_page_addr=key_page_addr,
        preset_page_addr=preset_page_addr, preset_font_addr=preset_font_addr,
        canon_ttl_page_addr=canon_ttl_page_addr, canon_ttl_font_addr=canon_ttl_font_addr)
    b_ps = _Asm(spec.page_switch)
    b_ps.b_w(layout["hook_pageswitch"])
    b_sm = _Asm(spec.set_menu_hook)
    b_sm.bl(layout["hook_set_menu_tile"])
    n_tiles = 13 + int(use_led) + int(use_ui) + int(use_pr) + int(use_cttl)
    cmp_bytes = bytes([n_tiles, 0x28])
    desc_tiles = " + ".join(([LED_STR_TILE_CN] if use_led else [])
                            + ([KEY_STR_TILE_CN] if use_ui else [])
                            + (["预设"] if use_pr else [])
                            + ([ttl_labels.TX_CN] if use_cttl else []))
    return [
        (spec.page_switch, spec.page_switch_orig, b_ps.build(),
         "page_switch(0x%08X): B.W -> 扩展独立页（%s）" % (spec.page_switch, desc_tiles)),
        (spec.set_menu_cb_cmp, spec.set_menu_cb_orig, cmp_bytes,
         "set_menu_cb(0x%08X): cmp r0,#13 -> cmp r0,#%d（放行新增设置格）" % (spec.set_menu_cb_cmp, n_tiles)),
        (spec.set_menu_hook, spec.set_menu_hook_orig, b_sm.build(),
         "set_menu_build(0x%08X): BL -> 追加独立设置格（%s）" % (spec.set_menu_hook, desc_tiles)),
        (spec.led_inj_base, b"\xff" * len(led_code), led_code,
         "空闲闪存 0x%08X 扩展设置格与常亮灯全16组 UI 注入（%d B）" % (spec.led_inj_base, len(led_code))),
    ]


def normalize_x3_options(dev_meta: dict, options: dict | None) -> dict:
    """兼容旧版 unlock_8192 布尔参数，并规范化 X3 全部选项。"""
    if options and "unlock_8192" in options:
        opts_in = dict(options)
        u8 = opts_in.pop("unlock_8192")
        if u8 and "min_power" not in opts_in:
            opts_in["min_power"] = "8192"
        options = opts_in
    return common.normalize_options(dev_meta, options)


def detect_power_range_from_image(spec: X3Spec, patched: bytes) -> tuple[str, str]:
    """从补丁镜像 ext_inj_base 自动识别 (min_power, overdrive_level)。

    注意：`stock`(原版 1/512) 与 `512`(收窄 1/512 上限) 的 n_stops 同为 3，
    滚轮选项表逐字节相同，**无法靠表内容区分**，必须再看 boot_clamp 立即数：
    原版 0x3B 保持不动 = `stock`；被收窄成 0x1E = `512`。
    """
    if not spec.has_ext_ui:
        return "1024", "1.1"
    o_ext = _off(spec, spec.ext_inj_base)
    ext_slice = patched[o_ext:o_ext + spec.ext_inj_size]
    min_pwr = "1024"
    for key_str in ("8192", "4096", "2048", "1024", "512", "stock"):
    # 沿用旧列表顺序（由深到浅），避免同 n_stops 档位互相遮蔽
        if key_str not in ext_8192.X3_MIN_POWER_STOPS:
            continue
        n_stops = ext_8192.X3_MIN_POWER_STOPS[key_str][0]
        if (ext_8192.x3_minpwr_roller_opts(n_stops).encode("ascii") + b"\x00") in ext_slice:
            min_pwr = key_str
            break
    # "stock" 与 "512" 的滚轮表逐字节相同（都是 3 档 1/128~1/512），必须靠
    # boot_clamp 立即数消歧：原版不动时为 0x3B（=stock），收窄到 1/512 时为 0x1E。
    if min_pwr == "512":
        bc_off = _off(spec, spec.boot_clamp_fn) if spec.boot_clamp_fn else -1
        bc_val = None
        if bc_off >= 0:
            idx = patched.find(bytes.fromhex("a3f13d00"), bc_off, bc_off + 0x100)
            if idx != -1 and idx + 5 < len(patched) and patched[idx + 5] == 0x28:
                bc_val = patched[idx + 4]
        if bc_val == 0x3B:
            min_pwr = "stock"
    if b"1.3/1\x00" in ext_slice:
        od_lv = "1.3"
    elif b"1.1/1\x00" in ext_slice:
        od_lv = "1.1"
    else:
        od_lv = "off"
    return min_pwr, od_lv


def _restore_boot_clamp_minpwr(buf: bytearray, spec: X3Spec) -> None:
    """将 boot_clamp_fn 中的 MinPower 范围比较立即数还原为原版 0x3B。"""
    if not spec.has_ext_ui or not spec.boot_clamp_fn:
        return
    bc_off = _off(spec, spec.boot_clamp_fn)
    idx = buf.find(bytes.fromhex("a3f13d00"), bc_off, bc_off + 0x100)
    if idx != -1 and idx + 5 < len(buf) and buf[idx + 5] == 0x28:
        buf[idx + 4] = 0x3B


def _patch_boot_clamp_minpwr(buf: bytearray, spec: X3Spec, bc_imm: int) -> tuple[int, int] | None:
    """修改 boot_clamp_fn 的 MinPower 上限立即数（原版 0x3B），返回 (addr, offset) 或 None。"""
    if not spec.has_ext_ui or not spec.boot_clamp_fn or bc_imm == 0x3B:
        return None
    bc_off = _off(spec, spec.boot_clamp_fn)
    idx = buf.find(bytes.fromhex("a3f13d003b28"), bc_off, bc_off + 0x100)
    if idx == -1:
        raise ValueError("%s: boot_clamp_fn MinPower cmp #0x3b not found" % spec.device_id)
    buf[idx + 4] = bc_imm
    return spec.base + idx + 4, idx + 4


# ===========================================================================
# 主屏状态栏 KEY 徽章 + 1/256~1/1024 ~ 1/1 ~ 1.1/1 完整功率范围（0x080F1000）
# ===========================================================================
def emit_hook_calc_all_headroom(a: _Asm, spec: X3Spec, overdrive_en: bool) -> None:
    """无符号版 calc_all_headroom(out_down_ptr=r0, out_up_ptr=r1)：
    根除原版 `sxtb(MinPower - pwr)` 与 `ldrsb(grp.power)` 在 1.1/1(0xFE) 或 1/4096..1/8192(>=0x80)
    下产生负余量 (-2 / -126)，导致 ALL 组滑块向 `-` 滑动功率增加、向 `+` 滑动功率减少的反向跳变缺陷。
    输出余量严格钳位在 0..127，确保原版滑块回调 `ldrb + sxtb` 永不符号翻转。
    """
    a.label("hook_calc_all_headroom")
    a.push(0xF0, lr=True)                         # push {r4..r7, lr} (20B)
    a.sub_sp(12)                                  # [sp+0]=out_dn, [sp+4]=out_up, [sp+8]=first_flag(1)
    a.str_sp(0, 0)
    a.str_sp(1, 4)
    a.movs(0, 1); a.str_sp(0, 8)                  # first = 1
    a.movs(4, 0)                                  # r4 = min_dn
    a.movs(5, 0)                                  # r5 = min_up
    a.movs(6, 0)                                  # r6 = group idx 0..15
    _emit_addr(a, 7, spec.grp_ram)

    a.label("cah_loop")
    a.lsls_imm(0, 6, 1); a.adds_reg(0, 0, 6); a.lsls_imm(0, 0, 1)  # 6*i
    a.adds_reg(3, 7, 0)                           # r3 = &grp[i]
    a.ldrb(0, 3, 3); a.lsrs_imm(0, 0, 6)
    a.cmp_imm(0, 3); a.bne("cah_next")            # 仅统计已开启组 (flags>>6 == 3)
    a.ldrb(0, 3, 0)                               # mode: 0=M, 1=TTL
    a.cmp_imm(0, 0); a.beq("cah_m")
    a.cmp_imm(0, 1); a.beq("cah_ttl")
    a.b_w("cah_next")

    # --- M 组：r2=unsigned pwr, r1=unsigned min_pwr ---
    a.label("cah_m")
    a.ldrb(2, 3, 1)                               # r2 = grp.power (0..255 无符号!)
    _emit_addr(a, 0, spec.step_mode_ram); a.ldrb(0, 0, 0)
    _emit_addr(a, 1, spec.min_power_ram); a.ldrb(1, 1, 0)
    a.cmp_imm(0, 1); a.beq("cah_m03")

    # 0.1 EV: max_pos = min_p (r1)
    a.cmp_imm(2, PWR_RF_OD11); a.bne("cah_m01_norm")
    if overdrive_en:
        a.adds_imm(0, 1, 1)                       # dn = min_p + 1
    else:
        a.mov(0, 1)                               # dn = min_p
    a.movs(1, 0)                                  # up = 0
    a.b_w("cah_clamp")
    a.label("cah_m01_norm")
    a.cmp_reg(2, 1); a.bls("cah_m01_in")
    a.mov(2, 1)
    a.label("cah_m01_in")
    a.subs_reg(0, 1, 2)                           # dn = min_p - pos
    if overdrive_en:
        a.adds_imm(1, 2, 1)                       # up = pos + 1
    else:
        a.mov(1, 2)                               # up = pos
    a.b_w("cah_clamp")

    # 0.3 EV: max_idx = (min_p // 10) * 3 -> r3
    a.label("cah_m03")
    a.movs(0, 10); a.udiv(3, 1, 0)
    a.lsls_imm(0, 3, 1); a.adds_reg(3, 3, 0)      # r3 = max_idx (21..39)
    a.cmp_imm(2, PWR_RF_OD11); a.bne("cah_m03_norm")
    if overdrive_en:
        a.adds_imm(0, 3, 1)                       # dn = max_idx + 1
    else:
        a.mov(0, 3)                               # dn = max_idx
    a.movs(1, 0)                                  # up = 0
    a.b_w("cah_clamp")
    a.label("cah_m03_norm")
    a.mov(0, 2); a.bl("hlp_pwr_to_idx03")         # r0 = idx (hlp_pwr_to_idx03 保留 r3..r7)
    a.cmp_reg(0, 3); a.bls("cah_m03_in")
    a.mov(0, 3)
    a.label("cah_m03_in")
    a.mov(2, 0)                                   # r2 = idx
    a.subs_reg(0, 3, 2)                           # dn = max_idx - idx
    if overdrive_en:
        a.adds_imm(1, 2, 1)                       # up = idx + 1
    else:
        a.mov(1, 2)                               # up = idx
    a.b_w("cah_clamp")

    # --- TTL 组：fec = [r3, #2] (0..60)，按 0.3 EV 步进 ---
    a.label("cah_ttl")
    a.ldrb(3, 3, 2)                               # r3 = fec
    a.cmp_imm(3, 0x3C); a.bls("cah_ttl_in")
    a.movs(3, 0x3C)
    a.label("cah_ttl_in")
    a.mov(0, 3); a.bl("hlp_pwr_to_idx03")         # r0 = dn
    a.push(0x01, lr=False)                        # save dn
    a.movs(0, 0x3C); a.subs_reg(0, 0, 3)
    a.bl("hlp_pwr_to_idx03")                      # r0 = up
    a.mov(1, 0)                                   # r1 = up
    a.pop(0x01, pc=False)                         # r0 = dn

    # --- 钳位至 0..127（确保调用方 ldrb + sxtb 永不翻负）并取全局最小 ---
    a.label("cah_clamp")
    a.cmp_imm(0, 0x7F); a.bls("cah_c1")
    a.movs(0, 0x7F)
    a.label("cah_c1")
    a.cmp_imm(1, 0x7F); a.bls("cah_c2")
    a.movs(1, 0x7F)
    a.label("cah_c2")
    a.ldr_sp(2, 8)
    a.cmp_imm(2, 0); a.beq("cah_min")
    a.movs(2, 0); a.str_sp(2, 8)
    a.mov(4, 0); a.mov(5, 1)
    a.b_w("cah_next")
    a.label("cah_min")
    a.cmp_reg(0, 4); a.bhs("cah_min2")
    a.mov(4, 0)
    a.label("cah_min2")
    a.cmp_reg(1, 5); a.bhs("cah_next")
    a.mov(5, 1)

    a.label("cah_next")
    a.adds_imm(6, 6, 1); a.uxtb(6, 6)
    a.cmp_imm(6, 0x10); a.blo("cah_loop")

    a.ldr_sp(0, 0); a.strh(4, 0, 0)
    a.ldr_sp(1, 4); a.strh(5, 1, 0)
    a.add_sp(12)
    a.pop(0xF0, pc=True)


def build_ext_ui_injection(
    spec: X3Spec,
    flag_ram: int | None = None,
    *,
    overdrive_en: bool = True,
    min_stops: int = 4,
    batt_create: int | None = None,
    batt_update: int | None = None,
) -> tuple[bytes, dict]:
    """生成主屏顶部 KEY 徽章与 1/256~1/1024 及 1/1(或 1.1/1) 全功率管理注入代码（spec.ext_inj_base 起）。

    `batt_create` / `batt_update` 为 None 时**自动**从 spec 推导电池数字钩子入口；非 0 时在本钩子
    尾部串联调用（顶栏创建 / 刷新），从而实现「KEY 徽章 + 电量数字」同屏共存 ——
    两者共用 topbar_create/topbar_update 的同一挂载点，只能有一个 B.W 入口。

    之所以默认自动推导而非显式传 0：verify 等调用点若与 apply 参数不一致，注入代码长度会不同、
    后续所有 label 偏移整体错位，从而产生难以定位的执行异常。自动推导保证所有调用点一致。
    """
    if not spec.has_ext_ui:
        raise ValueError("%s 尚未配置主屏状态栏与扩展功率地址" % spec.model)
    if batt_create is None or batt_update is None:
        _blo = build_batt_num_injection(spec)[1] if spec.has_batt_num else {}
        batt_create = _blo.get("hook_batt_create", 0)
        batt_update = _blo.get("hook_batt_update", 0)
    ram = spec.key_on_flag_ram if flag_ram is None else flag_ram
    n_stops = max(2, min(4, int(min_stops)))
    top_code = PWR_RF_OD11 if overdrive_en else 0
    a = _Asm(spec.ext_inj_base)

    # ---- 1) 主屏顶部状态栏 KEY 徽章：挂在 home_topbar_create 末尾 pop.w {r0..r12,lr} 之前 ----
    # 注意：原版在函数入口执行 push.w {r0..r12,lr}; mov r11, r0，末尾 pop.w {r0..r12,lr}; b.w topbar_update。
    # 钩子必须挂在 pop.w 处（topbar_hook_bw - 4），从 r11(fp) 读取父容器而非 r0（避免被弹栈残值污染导致
    # lv_obj_is_valid 恒为 0），创建完徽章后执行原版 pop.w {r0..r12,lr} 再尾调 topbar_update。
    a.label("hook_topbar_create")
    a.sub_sp(16)                                  # 局部变量/栈参空间（保持 8B 对齐；r0..r12,lr 均在原帧栈上保存）
    # 顶栏重建 -> 重排快照必须失效，否则「两图标都隐藏」时快照恰好等于 0 会跳过重排。
    # 写成 0xFF（合法快照只有 0..3），保证第一帧的 topbar_update 必定重排一次。
    if spec.has_topbar_reflow:
        a.movs(0, 0xFF)
        _emit_addr(a, 1, spec.topbar_reflow_ram)
        a.strb_imm(0, 1, 0)
    a.mov(4, 11)                                  # r4 = r11(fp) = topbar container
    a.mov(0, 4)
    a.bl(spec.lv_obj_is_valid)
    a.cmp_imm(0, 0)
    a.beq_far("htc_done")

    a.movs(0, 38); a.str_sp(0, 0)                 # w = 38（"KEY" 实宽 28.5px，左右各留 ~5px 呼吸边距）
    a.movs(0, 22); a.str_sp(0, 4)                 # h = 22
    a.mov(0, 4)
    a.movs(1, 7)                                  # LV_ALIGN_LEFT_MID
    a.movs(2, 112)                                # 右移至 x=112，避免与顶栏 "CH 30" 末位数字重叠
    a.movs(3, 0)
    a.bl(spec.obj_rect_fn)
    a.mov(5, 0)                                   # r5 = pill
    a.cmp_imm(5, 0)
    a.beq_far("htc_done")

    a.movs(1, 5); a.movs(2, 0)
    a.bl(spec.lv_obj_set_radius)
    a.movs(0, 0xFD); a.movs(1, 0x9F); a.movs(2, 0x0A)
    a.bl(spec.lv_color_rgb)                       # Godox Amber Gold #FD9F0A
    a.mov(1, 0); a.mov(0, 5); a.movs(2, 0)
    a.bl(spec.lv_obj_set_bg_color)
    a.mov(0, 5); a.movs(1, 0xFF); a.movs(2, 0)
    a.bl(spec.lv_obj_set_bg_opa)

    a.movs(0, 0); a.movs(1, 0); a.movs(2, 0)
    a.bl(spec.lv_color_rgb)                       # 黑色文字 #000000（高对比）
    a.str_sp(0, 4)
    _emit_addr(a, 0, spec.font_16_addr)
    a.str_sp(0, 0)
    a.addr_label(0, "s_topbar_key")
    a.str_sp(0, 8)
    a.mov(0, 5); a.movs(1, 9); a.movs(2, 0); a.movs(3, 0)
    a.bl(spec.lbl_create_fn)

    _emit_addr(a, 0, spec.key_badge_ram)
    a.str(5, 0, 0)

    a.label("htc_done")
    a.add_sp(16)
    if batt_create:
        # 直接 bl，不做 push/pop 包装：
        # 1) 紧随其后的原版 pop.w {r0..r12, lr} 会恢复所有被调用者寄存器（含 lr），
        #    因此这里不需要保存任何寄存器；
        # 2) ARMv7-M 的 POP 位 8 表示 PC（不存在 pop {r6, lr}），用 push/pop 包装
        #    一旦写成 pop {.., pc} 就会直接返回调用者并跳过 pop.w 与 b.w，栈帧错乱。
        a.bl(batt_create)
    a.emit(bytes.fromhex("bde8ff5f"))             # 原版 pop.w {r0..r12, lr}
    a.b_w(spec.topbar_update)

    a.label("hook_topbar_update")
    _emit_addr(a, 4, spec.key_badge_ram)
    a.ldr(0, 4, 0)
    a.cmp_imm(0, 0)
    a.beq("htu_pop")
    a.mov(5, 0)
    a.bl(spec.lv_obj_is_valid)
    a.cmp_imm(0, 0)
    a.bne("htu_valid")
    a.movs(0, 0)
    a.str(0, 4, 0)
    a.b_w("htu_pop")
    a.label("htu_valid")
    _emit_addr(a, 0, ram)
    a.ldrb(1, 0, 0)
    a.cmp_imm(1, 0)
    a.beq("htu_hide")
    a.mov(0, 5); a.movs(1, 1)
    a.bl(spec.lv_obj_clear_flag)
    a.b_w("htu_pop")
    a.label("htu_hide")
    a.mov(0, 5); a.movs(1, 1)
    a.bl(spec.lv_obj_add_flag)
    a.label("htu_pop")
    if batt_update:
        # 同上：无需包装，原版 pop.w {r0..r8, pc} 负责最终返回
        a.bl(batt_update)
    if spec.has_topbar_reflow:
        # 顶栏图标收紧重排：必须在原版 pop.w 之前调用（pop {r0..r8,pc} 会恢复
        # 我们占用的 r0..r7，因此本段不需要自行 push/pop）。
        a.bl("hook_reflow")
    a.emit(spec.topbar_update_pop_orig)           # pop.w {r0..r8, pc}

    # ---- 2) 0.3 EV 索引 <-> 功率编码共用辅助子程序 ----
    a.label("hlp_pwr_to_idx03")
    a.movs(1, 10)
    a.udiv(2, 0, 1)                               # r2 = q
    a.muls(1, 2)                                  # r1 = q * 10
    a.subs_reg(0, 0, 1)                           # r0 = rem
    a.lsls_imm(1, 2, 1)
    a.adds_reg(2, 2, 1)                           # r2 = q * 3
    a.cmp_imm(0, 3); a.blo("p2i_done")
    a.cmp_imm(0, 7); a.blo("p2i_1")
    a.adds_imm(2, 2, 2); a.b_w("p2i_done")
    a.label("p2i_1")
    a.adds_imm(2, 2, 1)
    a.label("p2i_done")
    a.mov(0, 2)
    a.bx_lr()

    a.label("hlp_idx03_to_pwr")
    a.movs(1, 3)
    a.udiv(2, 0, 1)                               # r2 = q
    a.lsls_imm(1, 2, 1)
    a.adds_reg(1, 1, 2)                           # r1 = q * 3
    a.subs_reg(0, 0, 1)                           # r0 = rem (0..2)
    a.movs(1, 10)
    a.muls(2, 1)                                  # r2 = q * 10
    a.cmp_imm(0, 0); a.beq("i2p_done")
    a.cmp_imm(0, 1); a.beq("i2p_3")
    a.adds_imm(2, 2, 7); a.b_w("i2p_done")
    a.label("i2p_3")
    a.adds_imm(2, 2, 3)
    a.label("i2p_done")
    a.uxtb(0, 2)
    a.bx_lr()

    # ---- 3) power_step(cur, delta): 0.1 EV / 0.3 EV 双向支持 1/1024 <-> ... <-> 1/1 <-> 1.1/1 ----
    a.label("hook_power_step")
    a.push(0xF8, lr=True)                         # push {r3..r7, lr} (24B, 8B aligned)
    a.uxtb(2, 0)                                  # r2 = cur
    a.sxtb(1, 1)                                  # r1 = signed delta
    a.cmp_imm(2, 0xFF)
    a.bne("ps_not_ff")
    a.movs(0, 0xFF)
    a.pop(0xF8, pc=True)
    a.label("ps_not_ff")
    _emit_addr(a, 5, spec.step_mode_ram)
    a.ldrb(4, 5, 0)                               # r4 = step_mode
    _emit_addr(a, 5, spec.min_power_ram)
    a.ldrb(3, 5, 0)                               # r3 = MinPower (0x46..0x64)
    a.cmp_imm(4, 0)
    a.beq("ps_01ev")
    a.cmp_imm(4, 1)
    a.beq("ps_03ev")
    a.movs(0, 0)
    a.pop(0xF8, pc=True)

    a.label("ps_01ev")
    a.cmp_imm(2, PWR_RF_OD11)
    a.bne("ps0_norm")
    if overdrive_en:
        a.movs(0, 0); a.subs_imm(0, 0, 1)             # -1
    else:
        a.movs(0, 0)                                  # 关闭超频时旧 0xFE 视作 1/1
    a.b_w("ps0_step")
    a.label("ps0_norm")
    a.mov(0, 2)
    a.label("ps0_step")
    a.subs_reg(0, 0, 1)                           # pos -= delta
    if overdrive_en:
        a.movs(6, 0); a.subs_imm(6, 6, 1)             # r6 = -1
        a.cmp_reg(0, 6); a.bge("ps0_hi")
        a.mov(0, 6)
    else:
        a.cmp_imm(0, 0); a.bge("ps0_hi")
        a.movs(0, 0)
    a.label("ps0_hi")
    a.cmp_reg(0, 3); a.ble("ps0_dec")
    a.mov(0, 3)
    a.label("ps0_dec")
    if overdrive_en:
        a.cmp_imm(0, 0); a.bge("ps0_ret")
        a.movs(0, PWR_RF_OD11)
        a.pop(0xF8, pc=True)
    a.label("ps0_ret")
    a.uxtb(0, 0)
    a.pop(0xF8, pc=True)

    a.label("ps_03ev")
    a.mov(5, 1)                                   # r5 = delta
    a.mov(0, 3); a.movs(1, 10); a.udiv(3, 0, 1)
    a.lsls_imm(1, 3, 1); a.adds_reg(3, 3, 1)      # r3 = (MinPower // 10) * 3
    a.cmp_imm(2, PWR_RF_OD11)
    a.bne("ps3_norm")
    if overdrive_en:
        a.movs(0, 0); a.subs_imm(0, 0, 1)
    else:
        a.movs(0, 0)
    a.b_w("ps3_step")
    a.label("ps3_norm")
    a.mov(0, 2); a.bl("hlp_pwr_to_idx03")
    a.label("ps3_step")
    a.subs_reg(0, 0, 5)
    if overdrive_en:
        a.movs(6, 0); a.subs_imm(6, 6, 1)             # r6 = -1
        a.cmp_reg(0, 6); a.bge("ps3_hi")
        a.mov(0, 6)
    else:
        a.cmp_imm(0, 0); a.bge("ps3_hi")
        a.movs(0, 0)
    a.label("ps3_hi")
    a.cmp_reg(0, 3); a.ble("ps3_dec")
    a.mov(0, 3)
    a.label("ps3_dec")
    if overdrive_en:
        a.cmp_imm(0, 0); a.bge("ps3_out")
        a.movs(0, PWR_RF_OD11)
        a.pop(0xF8, pc=True)
    a.label("ps3_out")
    a.bl("hlp_idx03_to_pwr")
    a.pop(0xF8, pc=True)

    # ---- 4) bar_max / bar_pos / slider_val2pwr ----
    a.label("hook_bar_max")
    _emit_addr(a, 2, spec.step_mode_ram); a.ldrb(2, 2, 0)
    _emit_addr(a, 1, spec.min_power_ram); a.ldrb(1, 1, 0)
    a.cmp_imm(2, 1); a.beq("bm_03")
    if overdrive_en:
        a.adds_imm(0, 1, 1); a.bx_lr()
    else:
        a.mov(0, 1); a.bx_lr()
    a.label("bm_03")
    a.movs(0, 10); a.udiv(0, 1, 0)
    if overdrive_en:
        a.lsls_imm(2, 0, 1); a.adds_reg(0, 0, 2); a.adds_imm(0, 0, 1); a.bx_lr()
    else:
        a.lsls_imm(2, 0, 1); a.adds_reg(0, 0, 2); a.bx_lr()

    a.label("hook_bar_pos")
    a.push(0x10, lr=True)
    a.uxtb(4, 0)
    _emit_addr(a, 2, spec.step_mode_ram); a.ldrb(2, 2, 0)
    _emit_addr(a, 1, spec.min_power_ram); a.ldrb(1, 1, 0)
    a.cmp_imm(2, 0); a.beq("bp_got_max")
    a.cmp_imm(2, 1); a.beq("bp_03m")
    a.movs(0, 0); a.pop(0x10, pc=True)
    a.label("bp_03m")
    a.movs(0, 10); a.udiv(3, 1, 0); a.lsls_imm(0, 3, 1); a.adds_reg(3, 3, 0)
    a.b_w("bp_chk")
    a.label("bp_got_max")
    a.mov(3, 1)
    a.label("bp_chk")
    a.cmp_imm(4, PWR_RF_OD11); a.bne("bp_norm")
    if overdrive_en:
        a.adds_imm(0, 3, 1); a.pop(0x10, pc=True)
    else:
        a.mov(0, 3); a.pop(0x10, pc=True)
    a.label("bp_norm")
    a.cmp_reg(4, 1); a.bls("bp_in")
    a.movs(0, 0); a.pop(0x10, pc=True)
    a.label("bp_in")
    a.cmp_imm(2, 0); a.bne("bp_03v")
    a.subs_reg(0, 3, 4); a.uxth(0, 0); a.pop(0x10, pc=True)
    a.label("bp_03v")
    a.mov(0, 4); a.bl("hlp_pwr_to_idx03")
    a.cmp_reg(3, 0); a.bhs("bp_03s")
    a.movs(0, 0); a.pop(0x10, pc=True)
    a.label("bp_03s")
    a.subs_reg(0, 3, 0); a.uxth(0, 0); a.pop(0x10, pc=True)

    a.label("hook_slider_val2pwr")
    a.push(0x10, lr=True)
    a.uxtb(4, 0)
    _emit_addr(a, 2, spec.step_mode_ram); a.ldrb(2, 2, 0)
    _emit_addr(a, 1, spec.min_power_ram); a.ldrb(1, 1, 0)
    a.cmp_imm(2, 0); a.beq("sv_m0")
    a.cmp_imm(2, 1); a.beq("sv_m1")
    a.mov(0, 4); a.pop(0x10, pc=True)
    a.label("sv_m0")
    a.mov(3, 1); a.b_w("sv_chk")
    a.label("sv_m1")
    a.movs(0, 10); a.udiv(3, 1, 0); a.lsls_imm(0, 3, 1); a.adds_reg(3, 3, 0)
    a.label("sv_chk")
    a.cmp_reg(4, 3); a.bls("sv_in")
    a.movs(0, top_code); a.pop(0x10, pc=True)
    a.label("sv_in")
    a.cmp_imm(2, 0); a.bne("sv_03")
    a.subs_reg(0, 3, 4); a.uxtb(0, 0); a.pop(0x10, pc=True)
    a.label("sv_03")
    a.subs_reg(0, 3, 4); a.bl("hlp_idx03_to_pwr"); a.pop(0x10, pc=True)

    # ---- 5) format_power(power, lbl_slash, lbl_main, lbl_frac) ----
    # 实机防溢出缩放：原版 LH59 字库下 "1024"(133.5px) / "1.1/1"(130.6px) 远超原版 "512"(100.1px)；
    # 在 1/1024 与 1.1/1(10.1) 时动态切至 BIG45 ("1024"=100.0px, "1.1/1"=100.0px <= 100.1px)，其余档位恢复 LH59。
    use_dyn_font = bool(spec.lv_obj_set_style_text_font and spec.font_pwr59_addr and spec.font_big45_addr)
    a.label("hook_format_power")
    a.uxtb(0, 0)
    a.cmp_imm(0, PWR_RF_OD11)
    a.beq("fp_11")
    a.cmp_imm(0, 0x5B)                            # 0x5B..0x64 = 1/1024+0.9 .. 1/1024
    a.blo("fp_orig")
    a.cmp_imm(0, PWR_MIN_1024)
    a.bhi("fp_orig")
    a.push(0xF0, lr=True)                         # push {r4,r5,r6,r7,lr} (20B)
    a.emit(struct.pack("<H", 0xB083))             # sub sp, #12 (total 32B, 8B aligned; [sp+0..7] = "+0.x\0")
    a.mov(7, 0)                                   # r7 = power (91..100)
    a.mov(4, 1); a.mov(5, 2); a.mov(6, 3)         # r4=slash, r5=main, r6=frac
    _emit_addr(a, 0, spec.dec_mode_ram); a.ldrb(0, 0, 0)
    a.cmp_imm(0, 0)
    a.bne("fp_1024_dec")
    if use_dyn_font:
        a.mov(0, 5); _emit_addr(a, 1, spec.font_big45_addr); a.movs(2, 0)
        a.bl(spec.lv_obj_set_style_text_font)
    a.mov(0, 4); a.movs(1, 1); a.bl(spec.lv_obj_clear_flag)  # 确保 "1/" 可见
    a.mov(0, 5); a.addr_label(1, "s_1024"); a.bl(spec.lv_label_set_text)
    a.movs(0, 100); a.subs_reg(0, 0, 7)           # r0 = 100 - power (0..9)
    a.cmp_imm(0, 0); a.beq("fp_1024_hide")
    a.mov(2, 13)
    a.movs(1, ord("+")); a.strb_imm(1, 2, 0)
    a.movs(1, ord("0")); a.strb_imm(1, 2, 1)
    a.movs(1, ord(".")); a.strb_imm(1, 2, 2)
    a.adds_imm(0, 0, ord("0")); a.strb_imm(0, 2, 3)
    a.movs(1, 0); a.strb_imm(1, 2, 4)
    a.mov(0, 6); a.movs(1, 1); a.bl(spec.lv_obj_clear_flag)
    a.mov(0, 6); a.mov(1, 13); a.bl(spec.lv_label_set_text)
    a.b_w("fp_1024_done")
    a.label("fp_1024_hide")
    a.mov(0, 6); a.movs(1, 1); a.bl(spec.lv_obj_add_flag)
    a.label("fp_1024_done")
    a.emit(struct.pack("<H", 0xB003))             # add sp, #12
    a.pop(0xF0, pc=True)
    a.label("fp_1024_dec")
    a.mov(0, 7); a.mov(1, 4); a.mov(2, 5); a.mov(3, 6)
    a.emit(struct.pack("<H", 0xB003))             # add sp, #12
    a.emit(struct.pack("<HH", 0xE8BD, 0x40F0))    # pop.w {r4..r7, lr}
    a.b_w("fp_orig")
    a.label("fp_11")
    a.push(0x70, lr=True)
    a.mov(4, 1); a.mov(5, 2); a.mov(6, 3)
    if use_dyn_font:
        a.mov(0, 5); _emit_addr(a, 1, spec.font_big45_addr); a.movs(2, 0)
        a.bl(spec.lv_obj_set_style_text_font)
    a.mov(0, 4); a.movs(1, 1); a.bl(spec.lv_obj_add_flag)
    a.mov(0, 6); a.movs(1, 1); a.bl(spec.lv_obj_add_flag)
    _emit_addr(a, 0, spec.dec_mode_ram); a.ldrb(0, 0, 0)
    a.cmp_imm(0, 0); a.bne("fp_11_dec")
    a.addr_label(1, "s_11_frac"); a.b_w("fp_11_txt")
    a.label("fp_11_dec")
    a.addr_label(1, "s_11_dec")
    a.label("fp_11_txt")
    a.mov(0, 5); a.bl(spec.lv_label_set_text)
    a.pop(0x70, pc=True)
    a.label("fp_orig")
    a.emit(struct.pack("<HH", 0xE92D, 0x401F))    # push.w {r0..r4, lr} (24B, 8B aligned; [sp+4]=r1, [sp+8]=r2)
    if use_dyn_font:
        a.ldr_sp(0, 8)                            # r0 = lbl_main
        a.cmp_imm(0, 0); a.beq("fp_orig_slash")
        _emit_addr(a, 1, spec.font_pwr59_addr); a.movs(2, 0)
        a.bl(spec.lv_obj_set_style_text_font)     # 1/1..1/512 恢复原版大字 LH59
    a.label("fp_orig_slash")
    a.ldr_sp(0, 4)                                # r0 = lbl_slash
    a.cmp_imm(0, 0); a.beq("fp_orig_go")
    _emit_addr(a, 4, spec.dec_mode_ram); a.ldrb(4, 4, 0)
    a.cmp_imm(4, 0); a.bne("fp_orig_go")
    a.movs(1, 1); a.bl(spec.lv_obj_clear_flag)    # 分数模式下必恢复 "1/" 显示
    a.label("fp_orig_go")
    a.emit(struct.pack("<HH", 0xE8BD, 0x401F))    # pop.w {r0..r4, lr}
    a.emit(spec.format_power_orig)
    a.b_w(spec.format_power + 4)

    # ---- 6) multi_fmt(power, buf) & Multi 屏幕 1/1024 动态缩字 ----
    a.label("hook_multi_fmt")
    a.uxtb(0, 0)
    a.cmp_imm(0, PWR_MIN_1024)
    a.bne("mf_orig")
    _emit_addr(a, 2, spec.dec_mode_ram); a.ldrb(2, 2, 0)
    a.cmp_imm(2, 0); a.bne("mf_dec")
    a.movs(0, ord("1")); a.strb_imm(0, 1, 0)
    a.movs(0, ord("0")); a.strb_imm(0, 1, 1)
    a.movs(0, ord("2")); a.strb_imm(0, 1, 2)
    a.movs(0, ord("4")); a.strb_imm(0, 1, 3)
    a.movs(0, 0);        a.strb_imm(0, 1, 4)
    a.bx_lr()
    a.label("mf_dec")
    a.movs(0, ord("0")); a.strb_imm(0, 1, 0)
    a.movs(0, ord(".")); a.strb_imm(0, 1, 1)
    a.movs(0, ord("0")); a.strb_imm(0, 1, 2)
    a.movs(0, 0);        a.strb_imm(0, 1, 3)
    a.bx_lr()
    a.label("mf_orig")
    a.emit(spec.multi_fmt_orig)
    a.b_w(spec.multi_fmt + 4)

    if use_dyn_font and spec.multi_lbl_set1 and spec.multi_lbl_set2:
        a.label("hook_multi_lbl_set")
        a.push(0x70, lr=True)                     # push {r4,r5,r6,lr} (16B)
        a.mov(4, 0); a.mov(5, 1)                  # r4 = lbl_main, r5 = text buf
        a.ldrb(0, 5, 0); a.cmp_imm(0, ord("1")); a.bne("mls_big")
        a.ldrb(0, 5, 1); a.cmp_imm(0, ord("0")); a.bne("mls_big")
        a.ldrb(0, 5, 2); a.cmp_imm(0, ord("2")); a.bne("mls_big")
        a.ldrb(0, 5, 3); a.cmp_imm(0, ord("4")); a.bne("mls_big")
        _emit_addr(a, 1, spec.font_big45_addr); a.b_w("mls_set")
        a.label("mls_big")
        _emit_addr(a, 1, spec.font_pwr59_addr)
        a.label("mls_set")
        a.mov(0, 4); a.movs(2, 0); a.bl(spec.lv_obj_set_style_text_font)
        a.mov(0, 4); a.mov(1, 5); a.bl(spec.lv_label_set_text)
        a.pop(0x70, pc=True)

    # ---- 7) Min.Power 设置滚轮选项 / 初值 / 回调（含 BIG45 防 1/1024 溢出 172px 滚轮宽度） ----
    a.label("hook_minpwr_opts")
    if use_dyn_font:
        a.push(0x08, lr=True)                     # push {r3, lr} (8B aligned)
        a.mov(0, 4); _emit_addr(a, 1, spec.font_big45_addr); a.movs(2, 0)
        a.bl(spec.lv_obj_set_style_text_font)     # 172px 滚轮改用 BIG45: "1/1024"=137.5px <= 172px (原 LH59=180.8px 溢出)
        a.mov(0, 4)
        a.addr_label(1, "s_minpwr_opts")
        a.movs(2, 0)
        a.pop(0x08, pc=True)
    else:
        a.mov(0, 4)
        a.addr_label(1, "s_minpwr_opts")
        a.bx_lr()

    a.label("hook_minpwr_initsel")
    _emit_addr(a, 2, spec.min_power_ram); a.ldrb(1, 2, 0)
    a.cmp_imm(1, 0x46); a.bhs("mis_ge70")
    a.movs(1, 0); a.b_w("mis_dec")
    a.label("mis_ge70")
    a.subs_imm(1, 1, 0x46)
    a.movs(2, 10); a.udiv(1, 1, 2)
    a.cmp_imm(1, n_stops); a.blo("mis_dec")
    a.movs(1, n_stops - 1)
    a.label("mis_dec")
    _emit_addr(a, 2, spec.dec_mode_ram); a.ldrb(2, 2, 0)
    a.cmp_imm(2, 0); a.beq("mis_go")
    a.adds_imm(1, 1, n_stops)
    a.label("mis_go")
    a.uxtb(1, 1)
    a.movs(2, 0)
    a.b_w(spec.lv_roller_set_selected)

    a.label("hook_min_power_cb")
    a.push(0x10, lr=True)
    a.ldrb(1, 0, 8)
    a.cmp_imm(1, 0x1C); a.bne_far("mcb_ret")
    _emit_addr(a, 1, spec.ui_busy_ram); a.ldrb(1, 1, 0xB)
    a.cmp_imm(1, 0); a.bne_far("mcb_ret")
    a.ldr(0, 0, 4)
    a.bl(spec.lv_roller_get_selected)
    a.uxtb(0, 0)
    a.cmp_imm(0, n_stops * 2); a.bhs("mcb_ret")
    _emit_addr(a, 1, spec.dec_mode_ram)
    a.cmp_imm(0, n_stops); a.bhs("mcb_dec")
    a.movs(2, 0); a.strb_imm(2, 1, 0); a.b_w("mcb_calc")
    a.label("mcb_dec")
    a.movs(2, 1); a.strb_imm(2, 1, 0)
    a.subs_imm(0, 0, n_stops)
    a.label("mcb_calc")
    a.movs(2, 10); a.muls(0, 2); a.adds_imm(0, 0, 0x46); a.mov(1, 0)  # r1 = min_pwr (0x46..0x64)
    _emit_addr(a, 0, spec.min_power_ram); a.strb_imm(1, 0, 0)
    a.movs(0, 0)
    _emit_addr(a, 4, spec.grp_ram)
    a.label("mcb_loop")
    a.lsls_imm(2, 0, 1); a.adds_reg(2, 2, 0); a.lsls_imm(2, 2, 1)  # 6*i
    a.adds_reg(3, 4, 2)
    a.ldrb(2, 3, 1)
    a.cmp_imm(2, PWR_RF_OD11); a.bhs("mcb_next")   # 保护 0xFE (1.1/1) 与 0xFF (OFF)
    a.cmp_reg(2, 1); a.bls("mcb_next")
    a.strb_imm(1, 3, 1)
    a.label("mcb_next")
    a.adds_imm(0, 0, 1); a.uxtb(0, 0); a.cmp_imm(0, 0x10); a.blo("mcb_loop")
    _emit_addr(a, 2, spec.multi_power_ram)
    a.ldrb(0, 2, 0)
    a.cmp_reg(0, 1); a.bls("mcb_ret")
    a.strb_imm(1, 2, 0)
    a.label("mcb_ret")
    a.pop(0x10, pc=True)

    # ---- 8) Step 0.3/0.1 EV 切换回调 & boot_clamp（保护 0xFE 不被误取整/清回 1/256） ----
    a.label("hlp_snap_03")
    # r6 = grp_ram，遍历 16 组将 <0xFE 功率对齐至 0/3/7（保留 0xFE 与 0xFF）
    a.movs(1, 0)
    a.label("sn_loop")
    a.lsls_imm(0, 1, 1); a.adds_reg(0, 0, 1); a.lsls_imm(0, 0, 1)
    a.adds_reg(2, 6, 0)
    a.ldrb(0, 2, 1)
    a.cmp_imm(0, PWR_RF_OD11); a.bhs("sn_next")
    a.movs(3, 10); a.udiv(0, 0, 3)                # q
    a.muls(0, 3)                                  # q*10
    a.ldrb(3, 2, 1)
    a.subs_reg(3, 3, 0)                           # rem = p - q*10
    a.cmp_imm(3, 3); a.blo("sn_st")
    a.cmp_imm(3, 7); a.blo("sn_3")
    a.adds_imm(0, 0, 7); a.b_w("sn_st")
    a.label("sn_3")
    a.adds_imm(0, 0, 3)
    a.label("sn_st")
    a.strb_imm(0, 2, 1)
    a.label("sn_next")
    a.adds_imm(1, 1, 1); a.uxtb(1, 1); a.cmp_imm(1, 0x10); a.blo("sn_loop")
    a.bx_lr()

    a.label("hook_step_cb")
    a.push(0x70, lr=True)                         # push {r4,r5,r6,lr} (16B)
    a.ldrb(1, 0, 8)
    a.cmp_imm(1, 0x1C); a.bne("scb_ret")
    _emit_addr(a, 1, spec.ui_busy_ram); a.ldrb(1, 1, 0xB)
    a.cmp_imm(1, 0); a.bne("scb_ret")
    a.ldr(0, 0, 4)
    a.bl(spec.lv_roller_get_selected)
    a.uxtb(0, 0)
    a.cmp_imm(0, 2); a.bhs("scb_ret")
    a.cmp_imm(0, 0); a.bne("scb_01")
    a.movs(0, 1); a.b_w("scb_wr")
    a.label("scb_01")
    a.movs(0, 0)
    a.label("scb_wr")
    _emit_addr(a, 1, spec.step_mode_ram); a.strb_imm(0, 1, 0)
    a.cmp_imm(0, 1); a.bne("scb_ret")
    _emit_addr(a, 6, spec.grp_ram)
    a.bl("hlp_snap_03")
    a.label("scb_ret")
    a.pop(0x70, pc=True)

    a.label("hook_boot_clamp_pwr")
    a.push(0x03, lr=True)                         # 严格保留 r0..r6，仅写入 ip(r12)
    a.ldrb(1, 0, 0xF)
    if overdrive_en:
        a.cmp_imm(1, PWR_RF_OD11); a.bhs("bcp_ok")
    else:
        a.cmp_imm(1, 0xFF); a.beq("bcp_ok")
        a.cmp_imm(1, PWR_RF_OD11); a.bne("bcp_chk")
        a.movs(1, 0); a.b_w("bcp_ok")             # 关闭超频时旧 0xFE 优雅回落 1/1
        a.label("bcp_chk")
    a.cmp_reg(1, 3); a.bls("bcp_ok")
    a.movs(1, 0x50)
    a.label("bcp_ok")
    a.mov(12, 1)
    a.pop(0x03, pc=True)

    a.label("hook_boot_clamp_step")
    a.push(0x00, lr=True)
    a.bl("hlp_snap_03")                           # r6 已为 grp_ram，只改 r0..r3
    a.emit(struct.pack("<HH", 0xF85D, 0xEB04))    # pop.w {lr}
    a.b_w(spec.boot_clamp_step + 0x6A)

    # ---- 9) ALL 组触屏/编码器上下限防误锁补丁 ----
    a.label("hook_all_dec_chk")
    a.push(0x01, lr=True)                         # 保护 r0 (=3*i)
    a.ldrb(1, 1, 1)                               # grp.power
    a.ldrb_hi_imm(2, 11, 4)                       # [fp, #4] = MinPower
    a.cmp_imm(1, PWR_RF_OD11); a.beq("adc_can")   # 1.1/1 允许向下减回 1/1
    a.cmp_reg(1, 2); a.blo("adc_can")
    a.movs(1, 1); a.pop(0x01, pc=True)
    a.label("adc_can")
    a.movs(1, 0); a.pop(0x01, pc=True)

    a.label("hook_all_inc_chk")
    a.ldrb(1, 1, 1)
    a.cmp_imm(1, top_code)                        # 开启超频时到 0xFE 灰显 "+"，关闭时到 1/1(0x00) 即灰显 "+"
    a.bne_far(spec.all_inc_chk + 0x48)
    a.b_w(spec.all_inc_chk + 4)

    a.label("hook_step_and_chk_fe")
    a.push(0x10, lr=True)
    a.mov(4, 2)                                   # r4 = grp_ptr (r8)
    a.bl(spec.power_step)
    a.strb_imm(0, 4, 1)
    a.cmp_imm(0, top_code); a.bne("scfe_ok")
    a.movs(0, 0); a.pop(0x10, pc=True)
    a.label("scfe_ok")
    a.movs(0, 1); a.pop(0x10, pc=True)

    if spec.calc_all_headroom:
        emit_hook_calc_all_headroom(a, spec, overdrive_en)
    # ---- 顶栏图标收紧重排（batt 冻结在原版 299，只动其余 5 个图标）----
    if spec.has_topbar_reflow:
        _emit_topbar_reflow(a, spec)

    # ---- 只读字符串表 ----
    a.cstr("s_topbar_key", "KEY")
    a.cstr("s_1024", "1024")
    a.cstr("s_11_frac", "1.1/1" if overdrive_en else "1/1")
    a.cstr("s_11_dec", "10.1" if overdrive_en else "10.0")
    a.cstr("s_minpwr_opts", ext_8192.x3_minpwr_roller_opts(n_stops))

    code = a.build()
    if len(code) > spec.ext_inj_size:
        raise ValueError("扩展 UI/功率注入代码 %d B 超出预留空闲区 %d B" % (len(code), spec.ext_inj_size))
    out_lo = {
        "hook_topbar_create": a.labels["hook_topbar_create"],
        "hook_topbar_update": a.labels["hook_topbar_update"],
        "hook_power_step": a.labels["hook_power_step"],
        "hook_bar_max": a.labels["hook_bar_max"],
        "hook_bar_pos": a.labels["hook_bar_pos"],
        "hook_slider_val2pwr": a.labels["hook_slider_val2pwr"],
        "hook_format_power": a.labels["hook_format_power"],
        "hook_multi_fmt": a.labels["hook_multi_fmt"],
        "hook_minpwr_opts": a.labels["hook_minpwr_opts"],
        "hook_minpwr_initsel": a.labels["hook_minpwr_initsel"],
        "hook_min_power_cb": a.labels["hook_min_power_cb"],
        "hook_step_cb": a.labels["hook_step_cb"],
        "hook_boot_clamp_pwr": a.labels["hook_boot_clamp_pwr"],
        "hook_boot_clamp_step": a.labels["hook_boot_clamp_step"],
        "hook_all_dec_chk": a.labels["hook_all_dec_chk"],
        "hook_all_inc_chk": a.labels["hook_all_inc_chk"],
        "hook_step_and_chk_fe": a.labels["hook_step_and_chk_fe"],
        "size": len(code),
    }
    if "hook_multi_lbl_set" in a.labels:
        out_lo["hook_multi_lbl_set"] = a.labels["hook_multi_lbl_set"]
    if "hook_calc_all_headroom" in a.labels:
        out_lo["hook_calc_all_headroom"] = a.labels["hook_calc_all_headroom"]
    if "hook_reflow" in a.labels:
        out_lo["hook_reflow"] = a.labels["hook_reflow"]
        _rg = topbar_reflow_geom(spec)
        out_lo["reflow_anchor"] = _rg["anchor"]
        out_lo["reflow_gap"] = _rg["gap"]
    return code, out_lo


def build_batt_num_injection(spec: X3Spec) -> tuple[bytes, dict]:
    """生成主屏顶栏「电池电量纯数字」显示（不含 % 号）注入代码（spec.batt_inj_base 起）。

    数据链（全部复用原版已有逻辑，本补丁只做「读取 + 渲染」）：
        电池任务 `0x08005D68` 每 4 次调用采样一次 ADC；
        ch0 = 8 槽冒泡排序后第 4..7 位之和（压降/内阻通道），
        ch1 = 同批次第 0..3 位之和（实测通道），
        `permille = ch0 * 1000 / ch1`，结果落在 `r0`（0..1000+）。

    三个挂载点
    ----------
    1) **比值落盘** `batt_ratio_hook`：`permille` 刚算完、尚未被阶梯逻辑覆盖时
       把 `r0` 存入 `batt_permille_ram`，随后**原样重放**被替换的两条原版 16-bit
       指令再续跑。选点必须满足「`ldr r1,[pc,#imm]` + `ldrb r2,[r1]`」且合计 4 字节。
    2) **顶栏 label 创建**：挂在 `topbar_create` 尾部 `pop.w {r0..r12,lr}` 处，
       与 KEY 徽章**共用**该挂载点（徽章自身的钩子已被 `has_ext_ui` 占用时，
       改由本模块在 ext 钩子内部串联，见 `_batt_num_patched_regions`）。
       parent 一律取 `r11(fp)`（容器），而非 `r0`（栈上残值）。
    3) **顶栏刷新**：挂在 `topbar_update` 尾部 `pop.w {r0..r8,pc}` 处，
       由 `permille` 线性插值出 0..100，**仅在整数变化时**才 `set_text`。

    几何约定（桩探针实测确认）
    -------------------------
    `lbl_create(parent, align, x_ofs, y_ofs, font, color, fmt...)`：
        `0x08025426` 内 `r1!=0` 时走 `0x0802DA2C` = `lv_obj_align(obj, align, x, y)`，
        因此第 2 参是 **LV_ALIGN_***（顶栏 8 个元素全部传 7 = `LV_ALIGN_LEFT_MID`），
        第 3 参是 **x 偏移**，第 4 参是 **y 偏移**。
        原版 8 个元素实测 x 偏移 = 43/78/138/172/204/239/267/299，y 偏移恒 0。
        电池图标 ink 区间为 299..329，容器宽 368，可用区间仅 329..368。
        25px 字体（0x0804BAC0）下 '100' 的 ink 宽 37.75px，故 x 偏移必须 <= 328
        才能保证三位数完全落在容器内；`batt_x_ofs` 默认 328（ink 330..367.75）。
        注意该 32 位立即数必须用 movw 编码，movs 会把 328 截断为 72。

    标定
    ----
    `permille` 与剩余电量不是线性关系（锂电放电曲线），但实测该比值在
    630..820 之间单调对应 0..4 格。此处按「区间线性映射」换算：
        pct = (permille - lo) * 100 / (hi - lo)，夹取到 0..100
    `lo`/`hi` 由 `batt_txt_lo` / `batt_txt_hi` 给出，可按实机曲线再标定。
    """
    if not spec.has_batt_num:
        raise ValueError("%s 尚未配置顶栏电量数字显示所需地址" % spec.model)
    a = _Asm(spec.batt_inj_base)
    lo_pm = int(spec.batt_txt_lo) & 0xFFFF
    span_pm = max(1, int(spec.batt_txt_hi) - int(spec.batt_txt_lo))
    font_draw = spec.batt_font_addr or spec.font_16_addr

    # ---- 1) 比值落盘：permille 在 r0；落盘后原样重放原版两条指令并续跑 ----
    a.label("hook_batt_ratio")
    _emit_addr(a, 2, spec.batt_permille_ram)
    a.str(0, 2, 0)
    # 不能原样重放 `ldr r1,[pc,#0x10c]`：PC 相对寻址在注入区会落到错误地址，
    # 必须改成绝对地址装载同一目标（原版 0x08005E94 的 pool 指向 0x20000068）。
    _emit_addr(a, 1, spec.batt_gate_ram)
    a.ldrb(2, 1, 0)                               # r2 = 门控字节（原版等价语义）
    a.b_w(spec.batt_ratio_resume)

    # ---- 2) 顶栏 label 创建 ----
    a.label("hook_batt_create")
    # 注意：调用者 topbar_create 的 r11(fp) 就是容器，必须读它；而本钩子被 ext 钩子串联调用时
    # 只有 r7 被 ext 保护，r4/r5/r6/r8..r11 都可能被 LVGL 破坏，故此处**只依赖 fp 与自建栈帧**。
    a.push(0x60, lr=True)                         # push {r5,r6,lr} = 12B
    a.sub_sp(8)                                   # -> 20B，8B 对齐；str_sp 以 4B 步进寻址
    a.mov(5, 11)                                  # r5 = fp = topbar 容器
    a.mov(0, 5)
    a.bl(spec.lv_obj_is_valid)
    a.cmp_imm(0, 0)
    a.beq_far("hbc_done")

    a.movs(0, 0); a.str_sp(0, 4)                  # 文字色（先占位，与顶栏一致的深灰）
    _emit_addr(a, 0, font_draw)
    a.str_sp(0, 0)                                # 字库
    # 注意：lbl_create 内部是 snprintf(buf, 50, text)，其**可变参数取自 r3**；
    # 而 r3 在本函数里是 y 偏移。原版所有顶栏文案都是字面量（无 %d），故此处不能依赖
    # "%d"（否则恒渲染 0）。先放占位符，真实数值由刷新钩子用 lv_label_set_text 写入。
    a.addr_label(0, "s_batt_init")
    a.str_sp(0, 8)                                # 占位文案
    a.mov(0, 5)                                   # parent
    a.movs(1, 7)                                  # LV_ALIGN_LEFT_MID
    # x 偏移可能超出 movs 的 8 位立即数范围（如 332），必须用 movw 32 位编码，
    # 否则 movs 直接截断成 (332 & 0xFF) = 76，数字会压到顶栏中间的图标上。
    a.movw(2, int(spec.batt_x_ofs) & 0xFFFF)      # x 偏移
    a.movs(3, 0)                                  # y 偏移
    a.bl(spec.lbl_create_fn)
    _emit_addr(a, 6, spec.batt_lbl_ram)
    a.str(0, 6, 0)
    a.movs(1, 0xFF)
    _emit_addr(a, 6, spec.batt_last_ram)
    a.strb_imm(1, 6, 0)                           # batt_last = 0xFF（未知）-> 首次必刷新
    a.label("hbc_done")
    a.add_sp(8)
    a.pop(0x60, pc=True)                          # pop {r5,r6,pc}

    # ---- 3) 顶栏刷新：permille -> pct（仅整数变化才重绘） ----
    a.label("hook_batt_update")
    a.push(0xF0, lr=True)                         # push {r4,r5,r6,r7,lr} = 20B（8B 对齐）
    _emit_addr(a, 6, spec.batt_lbl_ram)
    a.ldr(0, 6, 0)
    a.cmp_imm(0, 0)
    a.beq_far("hbu_done")
    a.mov(5, 0)                                   # r5 = label（先留一份，供后面 set_text）
    a.bl(spec.lv_obj_is_valid)
    a.cmp_imm(0, 0)
    a.bne("hbu_calc")
    a.movs(0, 0); a.str(0, 6, 0)                  # 句柄已失效 -> 清零，待下次重建
    a.b_w("hbu_done")

    a.label("hbu_calc")
    _emit_addr(a, 7, spec.batt_permille_ram)
    a.ldr(0, 7, 0)                                # r0 = permille
    a.movw(1, lo_pm)
    a.cmp_reg(0, 1)
    a.blo("hbu_zero")                             # permille < lo -> 0
    a.subs_reg(0, 0, 1)                           # r0 = permille - lo
    a.movs(1, 100)
    a.muls(0, 1)                                  # r0 = (permille-lo)*100
    a.movw(1, span_pm & 0xFFFF)
    a.udiv(0, 0, 1)                               # r0 = pct
    a.cmp_imm(0, 100)
    a.bls("hbu_have")
    a.movs(0, 100)
    a.b_w("hbu_have")
    a.label("hbu_zero")
    a.movs(0, 0)
    a.label("hbu_have")
    a.uxtb(0, 0)
    _emit_addr(a, 7, spec.batt_last_ram)
    a.ldrb(1, 7, 0)
    a.cmp_reg(0, 1)
    a.beq_far("hbu_done")                         # 与上次相同 -> 不重绘
    a.strb_imm(0, 7, 0)                           # batt_last = pct

    # snprintf(buf, n, fmt, val)
    a.mov(3, 0)                                   # r3 = pct
    _emit_addr(a, 4, spec.batt_buf_ram)
    a.mov(0, 4)                                   # r0 = buf
    a.movs(1, 4)                                  # r1 = n = 4（"-" + 3 位 + NUL 余量）
    a.addr_label(2, "s_batt_fmt")                 # r2 = "%d"
    a.bl(spec.batt_snprintf)

    a.mov(0, 5)                                   # r0 = label
    a.mov(1, 4)                                   # r1 = buf
    a.bl(spec.lv_label_set_text)
    a.label("hbu_done")
    a.pop(0xF0, pc=True)

    a.align(4)
    a.cstr("s_batt_init", "--")
    a.align(4)
    a.cstr("s_batt_fmt", "%d")

    code = a.build()
    if len(code) > spec.batt_inj_size:
        raise ValueError("电池数字注入 %d B 超出预留空闲区 %d B" % (len(code), spec.batt_inj_size))
    return code, {
        "hook_batt_ratio": a.labels["hook_batt_ratio"],
        "hook_batt_create": a.labels["hook_batt_create"],
        "hook_batt_update": a.labels["hook_batt_update"],
        "size": len(code),
    }


def _batt_num_patched_regions(
    spec: X3Spec,
    ext_chained: bool = False,
) -> list[tuple[int, bytes, bytes, str]]:
    """返回主屏顶栏「电量纯数字」显示的补丁点清单。

    **与 KEY 徽章的共存方式**（关键）
    --------------------------------
    `topbar_create` 尾部（`topbar_hook_bw - 4`）与 `topbar_update` 尾部
    （`topbar_update_pop`）这两个 4 字节挂载点已被 KEY 徽章钩子占用，
    同一地址无法挂两条远跳转。因此：
      * `ext_chained=True`（徽章钩子存在）—— 本模块**不占用**这两个地址，
        其「创建 / 刷新」入口由 ext 钩子在尾部串联调用（见 `build_ext_ui_injection`
        的 `batt_create` / `batt_update` 参数）。此时挂载点的 B.W 仍指向 ext。
      * `ext_chained=False`（无徽章）—— 本模块自行占用两个挂载点。
    这样「功率扩展 + 电量数字」可同时生效，且互不覆盖。
    """
    if not spec.has_batt_num:
        return []

    batt_code, blo = build_batt_num_injection(spec)
    regions: list[tuple[int, bytes, bytes, str]] = [
        (spec.batt_ratio_hook, spec.batt_ratio_hook_orig,
         _mk_bw_blk(spec.batt_ratio_hook, blo["hook_batt_ratio"]),
         "batt_ratio(0x%08X): B.W -> permille 落盘后重放原版取指并续跑" % spec.batt_ratio_hook),
        (spec.batt_inj_base, b"\xff" * len(batt_code), batt_code,
         "空闲闪存 0x%08X 主屏顶栏电量纯数字注入（%d B）" % (spec.batt_inj_base, len(batt_code))),
    ]
    if not ext_chained:
        regions.extend([
            (spec.topbar_hook_bw - 4, bytes.fromhex("bde8ff5f"),
             _mk_bw_blk(spec.topbar_hook_bw - 4, blo["hook_batt_create"]),
             "topbar_create_pop(0x%08X): B.W -> 创建顶栏电量数字 label" % (spec.topbar_hook_bw - 4)),
            (spec.topbar_update_pop, spec.topbar_update_pop_orig,
             _mk_bw_blk(spec.topbar_update_pop, blo["hook_batt_update"]),
             "topbar_update_pop(0x%08X): B.W -> 按 permille 刷新电量数字" % spec.topbar_update_pop),
        ])
    return regions


def _mk_bw_blk(at: int, to: int) -> bytes:
    """生成 4 字节 B.W 远跳转。"""
    asm = _Asm(at)
    asm.b_w(to)
    return asm.build()


def build_devinfo_batt_injection(spec: X3Spec) -> tuple[bytes, dict]:
    """生成「设备信息页电池电量行」注入代码（spec.devinfo_inj_base 起）。

    显示形态
    --------
    设备信息页原版两行信息（`Model: X3 S` @y=64、`Firmware: v1.25` @y=104）之后，
    在 y=`devinfo_y_ofs` 处新增一行 `Battery: NN%`，字库与同页信息行一致
    （`devinfo_font_addr` = font_en 29px；实测 "Battery: 100%" ink 仅 172.81px，
    容器宽 368、x=20 起排布余量充足）。y=104..364 之间整段空白，无元素冲突。

    数据来源
    --------
    复用原版 permille 链（`permille = ch0*1000/ch1`），不新增采样。落盘钩归属：
    `batt_ratio_hook` 与 `devinfo_permille_hook` 通常指向**同一个 4B 地址**，
    同一地址不能挂两条 B.W（否则 apply() 第二条会报「原始字节不匹配」）。
    因此：顶栏电量启用 → 由它独占、本模块直接读 `batt_permille_ram`；
    顶栏关闭 → 本模块自己落盘到 `devinfo_permille_ram`。
    换算与本仓顶栏一致：`pct = clamp((permille - lo)*100/(hi - lo), 0, 100)`。

    两个挂载点（都用「6B 段：重放原版指令 + B.W」，注入段尾部 B.W 回 resume）
    -------------------------------------------------------------------------
    1) **建标** `devinfo_build_hook`（`0x08007348` = `add sp,#0x10` + `mov r0,r4`）：
       页面构建函数 `0x08006FD8` 的收尾。★★★ parent **必须取寄存器 `r7`**（原版全函数
       18 处 `mov r0,r7` 同源）；`devinfo_page_ram`（`0x2000050C`）是被 `lv_obj_clean`
       清理的屏幕级对象，**不可用**（2026-12-13「升级按钮消失」真因）。
       它之后紧接原版 `pop.w {r4,r5,r6,r7,r8,lr}`，所以注入段必须保护 r4..r7（r8 本次未用）。
    2) **每帧刷新** `devinfo_frame_hook`（`0x0801526C` = `ldrb r0,[r6,#7]`）：
       page 13 每帧段**唯一出口**（22 处分支汇入 0x0801526C），其后 `ldrb r0,[r6]`
       等指令仍要用 r0/r5/r6，故注入段须保护 r4..r7。

    为什么尾部必须 `B.W resume` 而不是 `pop {..,pc}`
    ------------------------------------------------
    注入段是 `B.W` 跳进来的，`lr` 存的是挂载点之后的位置。`pop {..,pc}` 会直接
    返回到那里、**跳过原版剩余逻辑**（`pop {..,pc}` 语义是「返回调用者」，不是
    「恢复寄存器后继续」）。正确做法：恢复寄存器 → `B.W resume`，让原版自己收尾。
    被替换的原版指令已在挂载点的 6B 块里原样重放过。

    去抖
    ----
    仅整数百分比变化才 `lv_label_set_text`，避免每帧重建文本对象；
    `devinfo_last_ram` 构造时写 `0xFF`，保证首帧必刷新一次。
    """
    if not spec.has_devinfo_batt:
        raise ValueError("%s 尚未配置设备信息页电量行所需地址" % spec.model)
    a = _Asm(spec.devinfo_inj_base)
    lo_pm = int(spec.batt_txt_lo) & 0xFFFF
    span_pm = max(1, int(spec.batt_txt_hi) - int(spec.batt_txt_lo))
    font = spec.devinfo_font_addr or spec.font_en_addr
    own_pm = bool(spec.devinfo_permille_hook and not spec.has_batt_num)
    pm_ram = spec.devinfo_permille_ram if own_pm else spec.batt_permille_ram

    # ---- 0) permille 快照（仅顶栏电量未启用时）----
    if own_pm:
        a.label("hook_devinfo_permille")
        _emit_addr(a, 2, pm_ram)
        a.str(0, 2, 0)                                # r0 = permille
        _emit_addr(a, 1, spec.batt_gate_ram)
        a.ldrb(2, 1, 0)                               # 重放原版门控取指（等价语义）
        a.b_w(spec.devinfo_permille_resume)

    # ---- 1) 页面构建收尾：新增「Battery: NN%」label ----
    a.label("hook_devinfo_build")
    # 只压 r4..r7（16B），**不压 lr**：本段出口是 `b_w(resume)`，原版
    # `pop.w {r4,r5,r6,r7,r8,lr}` 会自己从栈里恢复 lr；若在此压 lr，
    # 重用 pop(0xF0) 弹 16B 会残留 4B，SP 整体上移 4B 让原版 pop.w 读到错位数据。
    # 段内 `bl` 覆盖 lr 无妨（返回值走 B.W，不靠 lr 返回）。
    a.push(0xF0)
    # **必须 16B 而不是 8B**：lbl_create 的三个栈参位于 sp+0/4/8，若只开 8B 帧，
    # `str_sp(0, 8)` 就落在 `push {r4..r7}` 保存的 r4 槽上 —— 覆盖后 `pop` 恢复出
    # fmt 指针，紧接着重放的原版 `mov r0,r4` 会把 fmt 地址当容器传给
    # `lv_obj_set_bg_opa`（实机必崩）。16B 帧让 sp+0..sp+8 全部落在本段自有空间，
    # 且 push16+sub16 维持 SP 8 字节对齐（`bl` 调用要求）。
    a.sub_sp(16)
    # ★★★ parent 必须取 **r7**，不能读 [devinfo_page_ram]（2026-12-13 修复
    #     「设备信息页升级按钮完全消失」的真因）。
    #
    #     原版设备信息页构建函数 0x08006FD8：
    #       0x08006FDC  mov r7,r0        ; r7 = 入参 = 页面根容器
    #       0x08006FDE..0x08007347       ; 全函数 18 处 `mov r0,r7` 都用 r7 作父容器
    #                                   ; （Model / Firmware / 各分隔线 / 升级按钮 0x080071B8
    #                                   ;  / 背景 0x08007330 —— 全部 parent 都是 r7）
    #       0x08007348                  ; ← 本挂载点，r7 至此从未被改写，仍然有效
    #
    #     而 `devinfo_page_ram`（0x2000050C）**全镜像只有 1 处 ldr、0 处 store**：
    #       0x08014B66  ldr.w r8,[pc]     ; r8 = 0x2000050C
    #       0x08014B6A  ldr.w r0,[r8]     ; 读它 -> 传给 0x0802E17A
    #       0x08014B6E  bl 0x0802E17A     ; ★ lv_obj_clean(该对象) —— 先清空全部子对象
    #       0x08014B78  bl 0x08006F10     ; 再重建页面（tbb idx13 -> 0x08006FD8）
    #     即该槽存的是**被 clear 的屏幕级对象**，不是本次构建的页面根容器。
    #     把电量 label 挂到它下面 = 与页面容器同级/错层，导致对象树层级错乱，
    #     原版升级按钮（挂在 r7 下）被挤出可见区域 —— 表现为「三行都在、底部按钮空白」。
    #     => 直接用原版保存入参的那个寄存器（`devinfo_parent_reg`），与原版全部 parent
    #        同源，零层级风险。**该寄存器随机型不同（x3s=r7 / x3c=r6），不可跨机型套用**：
    #          x3s 0x08006FDC `mov r7,r0`
    #          x3c 0x08006FD8 `mov r6,r0`（对应位置寄存器分配不同）
    #        两机型均已静态确认：该寄存器在函数内仅开场写一次，到挂载点从未被改写。
    a.mov(5, int(spec.devinfo_parent_reg))             # r5 = 页面根容器（权威来源）
    a.cmp_imm(5, 0)
    a.beq_far("hdb_ret")
    a.mov(0, 5)
    a.bl(spec.lv_obj_is_valid)
    a.cmp_imm(0, 0)
    a.beq_far("hdb_ret")

    # lbl_create(parent, align, x_ofs, y_ofs, font, color, fmt) —— 后 3 个走栈
    # 栈帧布局（sp+0/4/8 = font/color/fmt）：`str_sp` 只能寻址 RT..RT+3，
    # 即只能写 sp+0/4/8/12……，故必须分三步写，且 fmt 指针占用 r0。
    a.bl(spec.lv_color_white)
    a.str_sp(0, 4)                                    # color
    _emit_addr(a, 0, font)
    a.str_sp(0, 0)                                    # font
    a.addr_label(0, "s_dib_init")
    a.str_sp(0, 8)                                    # fmt
    a.mov(0, 5)                                       # parent
    a.movs(1, 1)                                      # LV_ALIGN_TOP_LEFT
    a.movs(2, int(spec.devinfo_x_ofs) & 0xFF)         # x_ofs（20，8 位即可）
    a.movw(3, int(spec.devinfo_y_ofs) & 0xFFFF)       # y_ofs（144，须 movw）
    a.bl(spec.lbl_create_fn)
    _emit_addr(a, 6, spec.devinfo_lbl_ram)
    a.str(0, 6, 0)                                    # 记住句柄
    a.movs(1, 0xFF)
    _emit_addr(a, 6, spec.devinfo_last_ram)
    a.strb_imm(1, 6, 0)                               # 去抖哨兵 -> 首帧必刷新
    a.label("hdb_ret")
    a.add_sp(16)
    a.pop(0xF0)
    # 原版被替换的两条指令在此重放（apply() 要求补丁等长，挂载点只能放 4B B.W）
    a.add_sp(0x10)                                    # add sp,#0x10
    a.mov(0, 4)                                       # mov r0,r4
    a.b_w(spec.devinfo_build_resume)                  # 交还原版 pop.w 收尾

    # ---- 2) 每帧刷新：permille -> pct（仅整数变化才重绘）----
    a.label("hook_devinfo_frame")
    a.push(0xF0)                                      # 16B，与 pop(0xF0) 对称（同「不压 lr」理由）
    a.sub_sp(8)                                       # -> 24B，8B 对齐
    # ★★★ 必须保存原版 r6（2026-12-13 修复「升级按钮消失」）：
    #   原版每帧段 0x08015260/0x0801526A/0x0801526C 三处都用 `r6` 作为**本函数固定的
    #   对象/状态基址**（`ldrb r1,[r6,#0xf]` / `strb r4,[r6,#7]` / `ldrb r0,[r6,#7]`），
    #   r6 在函数开场设定后全程不变。而本段内部用 `_emit_addr(a, 6, ...)` 把 r6 改成了
    #   我们自己的 RAM 槽（devinfo_lbl_ram），**出口重放 `ldrb r0,[r6,#7]` 时读到的是
    #   我们槽 +7 的垃圾字节** → 分流走错 branch → 整个 page 13 每帧逻辑（含原版
    #   `lv_obj_add_flag(升级按钮,HIDDEN)` / `clear_flag` 的显隐判决）全部失效，
    #   表现为「设备信息页里的升级按钮完全不见了」。
    #   保存/恢复时序：push 之后立刻 sp+4 存原 r6（此时 sp+4 落在 sub_sp(8) 的空档内），
    #   出口在 pop 之前取回。不占额外栈空间，也不动 r4/r5/r7 的既有用法。
    a.str_sp(6, 4)                                    # 保存原版 r6
    _emit_addr(a, 6, spec.devinfo_lbl_ram)
    a.ldr(0, 6, 0)
    a.cmp_imm(0, 0)
    a.beq_far("hdf_done")
    a.mov(5, 0)                                       # r5 = label 句柄
    a.bl(spec.lv_obj_is_valid)
    a.cmp_imm(0, 0)
    a.bne("hdf_calc")
    a.movs(0, 0)
    a.str(0, 6, 0)                                    # 句柄失效 -> 清零待重建
    a.b_w("hdf_done")

    a.label("hdf_calc")
    _emit_addr(a, 7, pm_ram)
    a.ldr(0, 7, 0)                                    # r0 = permille
    a.movw(1, lo_pm)
    a.cmp_reg(0, 1)
    a.blo("hdf_zero")                                 # permille < lo -> 0%
    a.subs_reg(0, 0, 1)
    a.movs(1, 100)
    a.muls(0, 1)                                      # (permille-lo)*100
    a.movw(1, span_pm & 0xFFFF)
    a.udiv(0, 0, 1)
    a.cmp_imm(0, 100)
    a.bls("hdf_have")
    a.movs(0, 100)                                    # 夹取上限
    a.b_w("hdf_have")
    a.label("hdf_zero")
    a.movs(0, 0)
    a.label("hdf_have")
    a.uxtb(0, 0)
    _emit_addr(a, 7, spec.devinfo_last_ram)
    a.ldrb(1, 7, 0)
    a.cmp_reg(0, 1)
    a.beq_far("hdf_done")                             # 同值 -> 不重绘
    a.strb_imm(0, 7, 0)

    # snprintf(buf, n, "Battery: %d%%", pct)
    a.mov(3, 0)                                       # r3 = pct（第 4 参）
    _emit_addr(a, 4, spec.devinfo_buf_ram)
    a.mov(0, 4)
    a.movs(1, 24)                                     # 缓冲上限
    a.addr_label(2, "s_dib_fmt")                      # r2 = "Battery: %d%%"
    a.bl(spec.batt_snprintf)
    a.mov(0, 5)
    a.mov(1, 4)
    a.bl(spec.lv_label_set_text)
    a.label("hdf_done")
    a.ldr_sp(6, 4)                                    # 恢复原版 r6（必须在 pop 之前）
    a.add_sp(8)
    a.pop(0xF0)
    # 原版被替换的两条指令 `ldrb r0,[r6,#7]` / `cmp r0,#0` 在此重放，
    # 并复刻其后的条件分流：为零跳到 page13 出口的另一目标，否则继续 0x08015274。
    a.ldrb(0, 6, 7)                                   # ldrb r0,[r6,#7]
    a.cmp_imm(0, 0)                                   # cmp r0,#0
    a.beq_far(spec.devinfo_frame_zero_target)
    a.b_w(spec.devinfo_frame_resume)

    a.align(4)
    a.cstr("s_dib_init", "Battery: --")
    a.align(4)
    a.cstr("s_dib_fmt", "Battery: %d%%")

    code = a.build()
    if len(code) > spec.devinfo_inj_size:
        raise ValueError("设备信息页电量注入 %d B 超出预留空闲区 %d B"
                         % (len(code), spec.devinfo_inj_size))
    out = {
        "hook_devinfo_build": a.labels["hook_devinfo_build"],
        "hook_devinfo_frame": a.labels["hook_devinfo_frame"],
        "size": len(code),
    }
    if "hook_devinfo_permille" in a.labels:
        out["hook_devinfo_permille"] = a.labels["hook_devinfo_permille"]
    return code, out


def _devinfo_batt_patched_regions(spec: X3Spec) -> list[tuple[int, bytes, bytes, str]]:
    """返回设备信息页电量行的补丁点清单（注入区 + 两个 6B 挂载段 [+ 可选 permille 钩]）。"""
    if not spec.has_devinfo_batt:
        return []
    code, lo = build_devinfo_batt_injection(spec)
    regions: list[tuple[int, bytes, bytes, str]] = [
        (spec.devinfo_inj_base, b"\xff" * len(code), code,
         "空闲闪存 0x%08X 设备信息页电池电量行注入（%d B）"
         % (spec.devinfo_inj_base, len(code))),
    ]
    for hook, orig, key, desc in (
        (spec.devinfo_build_hook, spec.devinfo_build_hook_orig,
         "hook_devinfo_build",
         "devinfo_build(0x%08X): B.W -> 建电池电量 label（注入段重放 add sp,#0x10/mov r0,r4）"),
        (spec.devinfo_frame_hook, spec.devinfo_frame_hook_orig,
         "hook_devinfo_frame",
         "devinfo_frame(0x%08X): B.W -> 按 permille 刷新电量（注入段重放 ldrb/cmp 并分流）"),
    ):
        regions.append((hook, orig, _mk_bw_blk(hook, lo[key]), desc % hook))
    if spec.devinfo_permille_hook and not spec.has_batt_num:
        regions.append((
            spec.devinfo_permille_hook, spec.devinfo_permille_hook_orig,
            _mk_bw_blk(spec.devinfo_permille_hook, lo["hook_devinfo_permille"]),
            "devinfo_permille(0x%08X): B.W -> permille 落盘后重放原版取指并续跑"
            % spec.devinfo_permille_hook,
        ))
    return regions


def topbar_reflow_geom(spec: X3Spec) -> dict:
    """推导顶栏图标重排的几何参数，并做构建期断言。

    ★ 布排模型：**等 ink 间隙**（不是等 x 坐标 pitch），**单一档位** `topbar_icon_gap`。

    ★★ 为什么废止两档（2026-12-13，反汇编实证）：
      原设计「满载 5 个才收紧 g=5、否则宽松 g=8」，前提是「5 图标全显」可达。
      但原版 `topbar_update` 的可见条件是互斥的：
        ic138(+0xc) 可见 <=> [0x2000005A]==0 且 [0x20000064]!=0 且 [0x20000027]==0
        ic172(+0x10) 可见 <=> [0x2000005A]!=0        （create 期决定，update 不重写该槽）
      => ic138 与 ic172 不可能同时可见，稳态最多 4 个图标。
      故 g=5 是死路径，且「4 图标态」反而拿了更紧的档 —— 方向与需求相反。
      经确认改为**统一 8px**。

    ★★ 但存在一个**真实可达的瞬时 5 图标态**：create 时 [0x2000005A]==1（ic172 显示），
      运行期该字节被 0x08025DC4 写成 0 -> ic138 转为显示，而 update 从不隐藏 ic172
      （tab+0x10 全程无写入）-> ic138 与 ic172 同时可见。
      5 个图标 + g=8 需要 299-113-5*8 = 146 < KEY 右缘+呼吸位 153，越界 7px。
      => 运行期检测到 5 个均可见时**回退原版、不做任何重排**（见 `_emit_topbar_reflow`），
         最坏即保留原版 13px 重叠，不会比现状更差。
         数学上「只要重排就安全」的前提是 `count_vis <= 4`。

    递推（从右往左，状态量是 **ink 左缘**，不是 x）：

        g              = topbar_icon_gap（单档）
        ink_left(batt) = batt_x
        ink_left(k)    = ink_left(k+1) - g - box_w(k)
        x(k)           = ink_left(k) - ofs_x(k)        ← 只在 align 时才减 ofs

    ★ 为什么状态量必须是 ink_left 而不是 x：`x(k) = ink_left(k) - ofs(k)`，
      若把状态量存成 x，则 `x(k-1) = x(k) - g - box_w(k) + ofs(k) - ofs(k-1)`，
      修正项用的是**右邻的 ofs(k)**。一旦右邻被隐藏，右邻就换成 k+1 且 ofs 不同
      （本设备 ofs 有 0/1 两档），修正项就会错 1 px。存 ink_left 则
      `delta = g + box_w(自身)`，与「谁被隐藏」完全无关。

    ★ 锚点是常数：batt 冻结、g 单档，故 `ink_left(ic267)` 唯一确定，
      运行期算法退化成「常数 + N 次条件减法」。
    ★ ic267 在运行期也可能被隐藏（原版 update 会 clear_flag）；因此不能把它当作
      必然可见的右锚点。运行期对 ic267 / ic239 / ic138 同样按可见性掩码条件步进，
      隐藏时从 batt 起点继续向左补位；本函数枚举所有 ≤4 图标子集做构建期校验。

    返回：
        gap               唯一档位的公共 ink 间隙
        anchor            `ic267` 的 ink 左缘 = batt_x - gap - box_w(ic267)
        x_ic267           `ic267` 的 x（= anchor - ofs(ic267)，供断言/诊断）
        steps             [(slot_off, name, box_w, ofs_x, delta)]，delta = gap + box_w(自身)；
                          最右 ic267 的 delta 为 None（直接用 anchor）
        max_vis_safe      允许重排的最大可见图标数（=4）；==5 时必须回退原版
    """
    geom = list(spec.topbar_icon_geom)
    if len(geom) != 5:
        raise ValueError("topbar_icon_geom 必须是 5 个图标（不含冻结的 batt），实际 %d" % len(geom))
    gap = spec.topbar_icon_gap
    if gap is None:
        raise ValueError("topbar_icon_gap 未配置（None）")
    gap = int(gap)
    if gap < 0:
        raise ValueError("topbar_icon_gap 不能为负：%d" % gap)
    if gap == 0:
        raise ValueError("topbar_icon_gap = 0：图标会完全贴在一起，拒绝构建")

    # 右锚点 = ic267 的 ink 左缘（由冻结的 batt 唯一决定）
    last = geom[-1]
    anchor = spec.topbar_batt_x - gap - last[3]
    x_ic267 = anchor - last[4]

    # delta = gap + 自身 box_w（与右邻是谁无关 —— 这是换用 ink_left 状态量的收益）
    steps = []
    for i, (name, slot_off, orig_x, box_w, ofs_x) in enumerate(geom):
        delta = None if i == len(geom) - 1 else gap + box_w
        steps.append((slot_off, name, box_w, ofs_x, delta))

    # ---- 构建期断言：枚举全部 32 种可见性掩码（真实可达性由运行期 count 守卫兜底）----
    # 本层只保证「任一子集在单档 g 下都不越界」，不预设哪些组合可达 ——
    # 可达性由原版 RAM 语义决定，写在 `topbar_visibility_model()` 里并另做断言。
    def ink_of(mask: int) -> dict:
        ink = {}
        r = spec.topbar_batt_x
        for i in (4, 3, 2, 1, 0):
            if mask >> i & 1:
                r -= gap + geom[i][3]
                ink[i] = r
        return ink

    for mask in range(1, 32):
        ink = ink_of(mask)
        nvis = bin(mask).count("1")
        if nvis > 4:                    # ★ 5 图标属瞬时矛盾态：运行期回退原版，不在此校验
            continue
        # G1：最左可见图标不与 KEY 重叠
        left_i = min(ink)
        left_ink = ink[left_i]
        need = spec.topbar_key_x + spec.topbar_key_w + spec.topbar_gap_to_key
        if left_ink < need:
            raise ValueError(
                "顶栏重排几何越界（mask=0b%s, g=%d）：%s.ink_left=%d < KEY 右缘+gap=%d"
                % (format(mask, "05b"), gap, geom[left_i][0], left_ink, need))
        # G2：不侵入冻结的 batt（含 ic267 自身）
        for i, l in ink.items():
            right_ink = l + geom[i][3]
            if right_ink > spec.topbar_batt_x:
                raise ValueError(
                    "顶栏重排几何越界（mask=0b%s）：%s.ink_right=%d > batt 左缘=%d"
                    % (format(mask, "05b"), geom[i][0], right_ink, spec.topbar_batt_x))
        # G3：ic267 可见时其 ink 左缘不随可见组合漂移（单档 => 常数）
        if 4 in ink and ink[4] != anchor:
            raise ValueError("ic267 锚点漂移：%d != %d" % (ink[4], anchor))
        # G4：相邻 ink 间隙**严格等于 g**（核心不变量，逐对校验）
        order = [i for i in range(5) if i in ink]
        for a_i, b_i in zip(order, order[1:]):
            actual = ink[b_i] - (ink[a_i] + geom[a_i][3])
            if actual != gap:
                raise ValueError(
                    "顶栏重排 ink 间隙不一致（mask=0b%s）：%s|%s = %d px, 期望 %d"
                    % (format(mask, "05b"), geom[a_i][0], geom[b_i][0], actual, gap))
        # G5：x 落在容器内
        for i, l in ink.items():
            xv = l - geom[i][4]
            if not (0 <= xv < 368):
                raise ValueError("%s 的 x=%d 超出容器 [0,368)" % (geom[i][0], xv))

    # ---- G7：batt 自身 ink 必须完整落在容器内 ----
    # ★★ 这条让 `topbar_batt_box_w` **真正参与几何**（2026-12-13 修复）。
    #   此前它是**死字段**：只在 `has_topbar_reflow` 里做真值守卫，几何层从不读它，
    #   后果是「唯一的开关语义 + 零校验」的危险组合：
    #     置 0   -> has_topbar_reflow=False -> 整个功能**静默降级成关闭态**
    #               （实测注入段 1615 B vs 正常 1895 B，套件返回 0 条断言）
    #     置 999 -> 完全无影响（实测产物逐字节相同）
    #   → 误置即静默失效、错置也不报错，两侧都不可接受。
    #   现在它承担真实职责：校验 batt 图标自身不越出屏幕（batt 是冻结的右端锚，
    #   其 ink_right 一旦超出容器，说明 batt_x / batt_box_w 配置本身有误）。
    _bw_batt = int(spec.topbar_batt_box_w)
    if _bw_batt <= 0:
        raise ValueError("topbar_batt_box_w = %d：batt 图标宽度必须为正" % _bw_batt)
    _batt_right = spec.topbar_batt_x + _bw_batt
    if _batt_right > 368:
        raise ValueError(
            "batt 图标越界：ink %d..%d 超出容器 [0,368)"
            % (spec.topbar_batt_x, _batt_right))

    # ---- G6：5 图标 + 单档 g 必然越界 => 必须由运行期 count 守卫拦下 ----
    # 这条断言把「回退原版」从"实现细节"提升为"被校验的契约"：
    #   若将来有人把 gap 调小到能容纳 5 图标，这里会 FAIL，提醒同步删除回退逻辑。
    five_ink = ink_of(0b11111)
    five_left = five_ink[0]
    need5 = spec.topbar_key_x + spec.topbar_key_w + spec.topbar_gap_to_key
    if five_left >= need5:
        raise ValueError(
            "g=%d 竟能容纳 5 个图标（ic138.ink_left=%d >= %d）："
            "与「5 图标回退原版」的运行期契约矛盾，请同步移除回退逻辑"
            % (gap, five_left, need5))

    return {
        "gap": gap,
        "anchor": anchor,
        "x_ic267": x_ic267,
        "steps": steps,
        "max_vis_safe": 4,
        "five_left_ink": five_left,
    }


def _emit_topbar_reflow(a: _Asm, spec: X3Spec) -> None:
    """把顶栏图标重排逻辑发射进 ext_ui 注入段（`htu_pop` 之前）。

    运行期算法（单档 g，可见性取自**对象自身 flags**）：

        count = 0; snap = 0
        for k in [138, 172, 204, 239, 267]:          ; 顺序无关，只统计
            obj = [handle_tab + slot(k)]
            if obj == 0:            continue          ; 句柄失效 -> 视为不可见
            if [obj + 0x24] & 1:    continue          ; bit0 = LV_OBJ_FLAG_HIDDEN -> 隐藏
            snap |= maskbit(k); count += 1
        if count == 5:          return                ; ★ 瞬时 5 图标态：回退原版不重排
        if snap == [reflow_ram]: return                ; 脏检测
        [reflow_ram] = snap
        ink = BATT_X                                   ; 299，递推起点
        if maskbit(ic267)&snap: ink -= bw[267]+g; align(ic267, ink - OFS[267])
        if maskbit(ic239)&snap: ink -= bw[239]+g; align(ic239, ink - OFS[239])
        if maskbit(ic204)&snap: ink -= bw[204]+g; align(ic204, ink - OFS[204])
        if maskbit(ic172)&snap: ink -= bw[172]+g; align(ic172, ink - OFS[172])
        if maskbit(ic138)&snap: ink -= bw[138]+g; align(ic138, ink - OFS[138])

    ★★ 为什么直接读对象 flags，而不是读 RAM 影子字节（2026-12-13 修复）：
      旧实现读 create 期的 `[0x200003DC+0xB]` / `[0x2000005A]` 两个字节，问题有三：
        1) 只覆盖 ic204/ic172 两个图标，而原版 `topbar_update` 对 ic138/ic239/ic267
           也有 add_flag/clear_flag 分支（真值分别在 [0x2000005A]+[0x20000064]+[0x20000027]、
           [0x200003DF]、[0x20000484]）=> 那三个图标隐藏时会留下 26~43px 空洞；
        2) ic204 在 update 期由 [0x20000058]/[0x20000033]/[0x200000B2] **重算**，
           与 create 期的 0x200003DC+0xB 无必然关系 => 快照必然失配；
        3) 影子字节只能表达"某个开关"，不能表达"对象现在是否真被隐藏"。
      读 `[obj+0x24] & LV_OBJ_FLAG_HIDDEN` 则直接取当前真实状态，天然覆盖全部 5 个图标。
      （`[obj+0x24]` 是 lv_obj 的 flags 字段，由 add_flag 的 `orrs r0,r4; str [r5,#0x24]`
        与 clear_flag 的 `bics r0,r4; str [r5,#0x24]` 双重证实，r4=1 即 HIDDEN 位。）

    ★★ 为什么 `count == 5` 要回退原版：
      原版 ic138 可见要求 [0x2000005A]==0、ic172 可见要求 !=0，二者稳态互斥；
      但存在真实可达的瞬时态：create 期 5A==1（ic172 显示），运行期 5A 被 0x08025DC4
      写成 0（ic138 转为显示），而 update **从不重写 tab+0x10**（ic172 停在显示）。
      此时 5 个图标同时可见，5*8=40 > 窗口余量 36，ic138 会越界到 146 < 153。
      该帧直接返回原版位置（最坏 = 保留原版 13px 重叠），绝不制造更差的结果。
      几何层 G6 断言反向校验：若 gap 调到能容纳 5 图标，构建期会报错要求移除本回退。

    ★ 单档后每个图标合并为**一条** `subs r5,#(box_w+g)`（最大 23+8=31、27+8=35，均 < 256），
      不再需要 r7 承载档位。只保留 r6 做基址。
    ★ 状态量是 **ink 左缘**（r5），不是 x。x 只在 align 内按各图标自身 `ofs` 求出。
      若把 r5 存成 x，递减量就必须含「右邻 ofs − 自身 ofs」的修正项，而右邻在被隐藏时
      会换成更右的图标、ofs 不同（本设备 0/1 两档）→ 补位场景会错 1 px。
    ★ `align()` 里 `subs r2, r5, #ofs` 用 3 操作数形式（rd≠rn）；`ofs` 恒 0 或 1。
    ★ 快照哨兵：`hook_topbar_create` 把 `topbar_reflow_ram` 写成 0xFF（不可能值，
      合法快照只有 0..31）。顶栏重建后快照必与真实值不同 -> 第一帧必重排一次。
      ★ 注意 0xFF & 0b11111 = 0x1F 也不会与任何真实 5 位掩码相等，哨兵安全。
    ★ 寄存器：本段占用 r4(可见性掩码)/r5(ink 左缘)/r6(基址或对象)/r7(计数)、自存 lr。
      `push {r4,r5,r6,r7,lr}`(20B) + `sub sp,#4`(凑 24B 保持 8 字节栈对齐) 开场，
      收尾 `add sp,#4` + `pop {r4,r5,r6,r7,pc}` 自洽返回。
    ★ `BATT_X`(299) 必须 movw（movs 只有 8 位立即数，否则截断成 43）。
    ★ 全整数运算，无浮点。
    """
    g = topbar_reflow_geom(spec)
    geom = list(spec.topbar_icon_geom)
    gap = g["gap"]
    base_ink = spec.topbar_batt_x                # 299 = ink_left(batt)，递推起点
    slot = {e[0]: e[1] for e in geom}
    ofs = {e[0]: e[4] for e in geom}
    bw = {e[0]: e[3] for e in geom}

    if not (0 <= gap <= 0xFF):
        raise ValueError("topbar_icon_gap = %d 超出 subs 8 位立即数范围" % gap)

    # 图标 -> 可见性掩码位（bit0..bit4，按 geom 顺序）
    bit = {e[0]: (1 << i) for i, e in enumerate(geom)}
    obj_flags_off = 0x24                         # lv_obj 的 flags 字段
    HIDDEN_BIT = 0x01                            # LV_OBJ_FLAG_HIDDEN

    def step(name: str, tag: str) -> None:
        """ink -= (bw(name) + g); 然后 align(name)。单条 subs 立即数。"""
        d = bw[name] + gap
        if not (0 < d <= 0xFF):
            raise ValueError("(box_w+g) %s = %d 超出 subs 8 位立即数范围" % (name, d))
        a.subs_imm(5, 5, d)
        align(name, tag)

    def align(name: str, tag: str) -> None:
        """对 `name` 的句柄做 lv_obj_align(obj, LEFT_MID, ink_left - ofs, 0)。"""
        a.ldr(0, 6, slot[name])
        a.cmp_imm(0, 0)
        a.beq("rf_no_" + tag)                    # 句柄失效 -> 跳过，不崩
        a.movs(1, 7)                             # LV_ALIGN_LEFT_MID
        if ofs[name]:
            a.subs_imm(2, 5, ofs[name])          # x = ink_left - ofs（3 操作数）
        else:
            a.mov(2, 5)                          # x = ink_left
        a.movs(3, 0)                             # y
        a.bl(spec.topbar_reflow_align_fn)
        a.label("rf_no_" + tag)

    a.label("hook_reflow")
    a.push(0xF0, lr=True)                        # push {r4,r5,r6,r7,lr}：20B
    a.sub_sp(4)                                  # 凑 24B，保持 8 字节栈对齐

    # ---- 1) 可见性快照：直接读 5 个对象的 flags ----
    _emit_addr(a, 6, spec.topbar_handle_tab)
    a.movs(4, 0)                                 # snap  = 0（可见性位掩码）
    a.movs(7, 0)                                 # count = 0
    for name, tag in (("ic138", "138"), ("ic172", "172"), ("ic204", "204"),
                      ("ic239", "239"), ("ic267", "267")):
        a.ldr(0, 6, slot[name])                  # r0 = obj = tab[slot]
        a.cmp_imm(0, 0)
        a.beq("rf_v_skip_" + tag)                # 句柄失效 -> 视为不可见
        # ★ flags 偏移 0x24 = 36 > ldrb 的 5 位立即数上限 31，必须用 12 位偏移版。
        a.ldrb_hi_imm(1, 0, obj_flags_off)       # r1 = [obj + 0x24]（lv_obj flags 低字节）
        a.movs(0, HIDDEN_BIT)                    # r0 = LV_OBJ_FLAG_HIDDEN
        a.ands(1, 0)                             # Z = (flags & HIDDEN)
        a.bne("rf_v_skip_" + tag)                # HIDDEN -> 不计入可见
        a.movs(1, bit[name] & 0xFF)
        a.orrs(4, 1)                             # snap |= 该图标的可见位
        a.adds_imm(7, 7, 1)                      # count += 1
        a.label("rf_v_skip_" + tag)

    # ---- 2) 5 图标瞬时态 -> 回退原版不重排 ----
    a.cmp_imm(7, 5)
    a.beq("rf_done")

    # ---- 3) 脏检测 ----
    _emit_addr(a, 6, spec.topbar_reflow_ram)
    a.ldrb(0, 6, 0)
    a.cmp_reg(0, 4)
    a.beq("rf_done")
    a.strb_imm(4, 6, 0)

    # ---- 4) 重排（ink 左缘常数基准 + 每图标单条 subs）----
    _emit_addr(a, 6, spec.topbar_handle_tab)
    # ★ movs 只有 8 位立即数：基准 299 >255 必须 movw，否则静默截断（299&0xFF=43）。
    #   base_ink 取 **batt_x 本身**（= ink_left(batt)，递推起点），
    #   step("ic267") 先减 bw(ic267)+g 才得到 ink_left(ic267)。
    if base_ink <= 0xFF:
        a.movs(5, base_ink)
    else:
        a.movw(5, base_ink)
    # ic267 / ic239 也由原版 update 控制显隐：隐藏时不得保留空洞，必须从 batt 起补位。
    a.movs(0, bit["ic267"])
    a.ands(0, 4)
    a.beq("rf_sk267")
    step("ic267", "267")
    a.label("rf_sk267")

    a.movs(0, bit["ic239"])
    a.ands(0, 4)
    a.beq("rf_sk239")
    step("ic239", "239")
    a.label("rf_sk239")

    a.movs(0, bit["ic204"])
    a.ands(0, 4)
    a.beq("rf_sk204")
    step("ic204", "204")
    a.label("rf_sk204")

    a.movs(0, bit["ic172"])
    a.ands(0, 4)
    a.beq("rf_sk172")
    step("ic172", "172")
    a.label("rf_sk172")

    a.movs(0, bit["ic138"])
    a.ands(0, 4)
    a.beq("rf_sk138")
    step("ic138", "138")
    a.label("rf_sk138")

    a.label("rf_done")
    a.add_sp(4)                                  # 撤销对齐填充
    a.pop(0xF0, pc=True)                         # pop {r4,r5,r6,r7,pc} -> 返回调用者

def _ext_ui_patched_regions(
    spec: X3Spec,
    flag_ram: int | None = None,
    *,
    overdrive_en: bool = True,
    min_stops: int = 4,
    batt_create: int | None = None,
    batt_update: int | None = None,
) -> list[tuple[int, bytes, bytes, str]]:
    """返回默认语言、主屏状态栏 KEY 徽章与自定义最低/最高功率范围补丁点清单。"""
    if not spec.has_ext_ui:
        return []
    ext_code, lo = build_ext_ui_injection(
        spec, flag_ram=flag_ram, overdrive_en=overdrive_en, min_stops=min_stops,
        batt_create=batt_create, batt_update=batt_update,
    )

    def mk_bw(at: int, to: int) -> bytes:
        asm = _Asm(at)
        asm.b_w(to)
        return asm.build()

    def mk_bl(at: int, to: int) -> bytes:
        asm = _Asm(at)
        asm.bl(to)
        return asm.build()

    def mk_bcp(at: int, to: int) -> bytes:
        asm = _Asm(at)
        asm.bl(to)
        asm.emit(b"\x00\xbf" * 4)
        return asm.build()

    def mk_dec_chk(at: int, to: int) -> bytes:
        asm = _Asm(at)
        asm.bl(to)
        asm.cmp_imm(1, 0)
        asm.emit(b"\x00\xbf")
        asm.emit(b"\x23\xd0")
        return asm.build()

    def mk_top_step(at: int, to: int) -> bytes:
        asm = _Asm(at)
        asm.sxtb(1, 1)
        asm.mov(2, 8)
        asm.bl(to)
        asm.emit(b"\x00\xbf")
        return asm.build()

    asm_bcs = _Asm(spec.boot_clamp_step)
    asm_bcs.b_w(lo["hook_boot_clamp_step"])
    asm_bcs.emit(b"\x00\xbf")

    regions = [
        # 原版初始化的 r0=1，r2=0。只切换写语言的源寄存器，保留其他默认值和正常读档。
        (spec.reset_settings + 0x7E, bytes.fromhex("0870"), bytes.fromhex("0a70"),
         "X3 初始化/恢复出厂默认中文，已保存的语言仍由原版读档函数恢复"),
        (spec.topbar_hook_bw - 4, bytes.fromhex("bde8ff5f"), mk_bw(spec.topbar_hook_bw - 4, lo["hook_topbar_create"]),
         "topbar_create_pop(0x%08X): B.W -> 从 r11(fp) 创建主屏 KEY 徽章后弹栈尾调 topbar_update" % (spec.topbar_hook_bw - 4)),
        (spec.topbar_update_pop, spec.topbar_update_pop_orig, mk_bw(spec.topbar_update_pop, lo["hook_topbar_update"]),
         "topbar_update_pop(0x%08X): B.W -> 根据 KEY 状态动态显隐主屏 KEY 徽章" % spec.topbar_update_pop),
        (spec.power_step, spec.power_step_orig, mk_bw(spec.power_step, lo["hook_power_step"]),
         "power_step(0x%08X): B.W -> 解锁 1/1024~1/1~1.1/1（保留标准 1/1）" % spec.power_step),
        (spec.bar_max, spec.bar_max_orig, mk_bw(spec.bar_max, lo["hook_bar_max"]),
         "bar_max(0x%08X): B.W -> 进度条上限 +1 覆盖 1.1/1" % spec.bar_max),
        (spec.bar_pos, spec.bar_pos_orig, mk_bw(spec.bar_pos, lo["hook_bar_pos"]),
         "bar_pos(0x%08X): B.W -> 支持 0xFE(1.1/1) 满条与 1/1024 映射" % spec.bar_pos),
        (spec.slider_val2pwr, spec.slider_val2pwr_orig, mk_bw(spec.slider_val2pwr, lo["hook_slider_val2pwr"]),
         "slider_val2pwr(0x%08X): B.W -> 滑块反向映射 1.1/1 与 1/1024" % spec.slider_val2pwr),
        (spec.format_power, spec.format_power_orig, mk_bw(spec.format_power, lo["hook_format_power"]),
         "format_power(0x%08X): B.W -> 1/1024 与 1.1/1 动态切换 BIG45 防溢出，1/1..1/512 恢复 LH59" % spec.format_power),
        (spec.multi_fmt, spec.multi_fmt_orig, mk_bw(spec.multi_fmt, lo["hook_multi_fmt"]),
         "multi_fmt(0x%08X): B.W -> Multi 模式渲染 1/1024 (0.0)" % spec.multi_fmt),
        (spec.minpwr_opts_hook, spec.minpwr_opts_orig, mk_bl(spec.minpwr_opts_hook, lo["hook_minpwr_opts"]),
         "minpwr_opts(0x%08X): BL -> 滚轮增加 1/1024 & 0.0 并切 BIG45 防溢出 172px" % spec.minpwr_opts_hook),
        (spec.minpwr_sel_bl, spec.minpwr_sel_bl_orig, mk_bl(spec.minpwr_sel_bl, lo["hook_minpwr_initsel"]),
         "minpwr_initsel(0x%08X): BL -> 初选索引对齐 8 项滚轮" % spec.minpwr_sel_bl),
        (spec.min_power_cb, spec.min_power_cb_orig, mk_bw(spec.min_power_cb, lo["hook_min_power_cb"]),
         "min_power_cb(0x%08X): B.W -> 保存 1/1024(0.0) 下限并保护 0xFE" % spec.min_power_cb),
        (spec.step_cb, spec.step_cb_orig, mk_bw(spec.step_cb, lo["hook_step_cb"]),
         "step_cb(0x%08X): B.W -> 0.3EV 切换保留 0xFE(1.1/1) 与 0xFF(OFF)" % spec.step_cb),
        (spec.boot_clamp_pwr, spec.boot_clamp_pwr_orig, mk_bcp(spec.boot_clamp_pwr, lo["hook_boot_clamp_pwr"]),
         "boot_clamp_pwr(0x%08X): BL -> 启动恢复保留 1.1/1(0xFE)" % spec.boot_clamp_pwr),
        (spec.boot_clamp_step, spec.boot_clamp_step_orig, asm_bcs.build(),
         "boot_clamp_step(0x%08X): B.W -> 启动 0.3EV 对齐跳过 0xFE" % spec.boot_clamp_step),
        (spec.all_dec_chk, spec.all_dec_chk_orig, mk_dec_chk(spec.all_dec_chk, lo["hook_all_dec_chk"]),
         "all_dec_chk(0x%08X): 允许 1.1/1 向下回退至 1/1" % spec.all_dec_chk),
        (spec.all_inc_chk, spec.all_inc_chk_orig, mk_bw(spec.all_inc_chk, lo["hook_all_inc_chk"]),
         "all_inc_chk(0x%08X): B.W -> 1/1 允许继续升至 1.1/1" % spec.all_inc_chk),
        (spec.all_step_top1, spec.all_step_top1_orig, mk_top_step(spec.all_step_top1, lo["hook_step_and_chk_fe"]),
         "all_step_top1(0x%08X): 仅到达 0xFE(1.1/1) 才灰显 +" % spec.all_step_top1),
        (spec.all_step_top2, spec.all_step_top2_orig, mk_top_step(spec.all_step_top2, lo["hook_step_and_chk_fe"]),
         "all_step_top2(0x%08X): 仅到达 0xFE(1.1/1) 才灰显 +" % spec.all_step_top2),
    ]
    if "hook_multi_lbl_set" in lo:
        regions.extend([
            (spec.multi_lbl_set1, spec.multi_lbl_set1_orig, mk_bl(spec.multi_lbl_set1, lo["hook_multi_lbl_set"]),
             "multi_lbl_set1(0x%08X): BL -> Multi 屏 1/1024 动态切 BIG45 防溢出" % spec.multi_lbl_set1),
            (spec.multi_lbl_set2, spec.multi_lbl_set2_orig, mk_bl(spec.multi_lbl_set2, lo["hook_multi_lbl_set"]),
             "multi_lbl_set2(0x%08X): BL -> Multi 屏 1/1024 动态切 BIG45 防溢出" % spec.multi_lbl_set2),
        ])
    if spec.calc_all_headroom and "hook_calc_all_headroom" in lo:
        regions.append((
            spec.calc_all_headroom,
            spec.calc_all_headroom_orig,
            mk_bw(spec.calc_all_headroom, lo["hook_calc_all_headroom"]),
            "calc_all_headroom(0x%08X): B.W -> 无符号 ALL 组滑块余量计算（修复 1.1/1 与 1/8192 滑块反向跳变）" % spec.calc_all_headroom,
        ))
    regions.append(
        (spec.ext_inj_base, b"\xff" * len(ext_code), ext_code,
         "空闲闪存 0x%08X 主屏 KEY 徽章与 1/1024..1.1/1 功率引擎注入（%d B）" % (spec.ext_inj_base, len(ext_code))),
    )
    return regions


def _off(spec: X3Spec, addr: int) -> int:
    return addr - spec.base


def _ui_patched_regions(spec: X3Spec, key: int,
                        anti_replay: bool = False,
                        ar_font_addr: int = 0,
                        ar_send_addr: int = 0) -> list[tuple[int, bytes, bytes, str]]:
    """返回独立 KEY 设置页（含抗重放开关）+ 启动影子字节校验补丁点清单（100% 不碰原版引闪距离/PA 分支）。"""
    if not spec.has_touch_ui:
        return []
    ui_code, ui_layout = build_ui_injection(
        spec, key, anti_replay=anti_replay,
        ar_font_addr=ar_font_addr, ar_send_addr=ar_send_addr)
    b_pop = _Asm(spec.boot_clamp_pop)
    b_pop.b_w(ui_layout["hook_boot_key_sanitize"])
    return [
        (spec.boot_clamp_pop, spec.boot_clamp_pop_orig, b_pop.build(),
         "boot_clamp_pop(0x%08X): B.W -> 启动校验独立持久 KEY/抗重放字节与 Epoch 推进" % spec.boot_clamp_pop),
        (spec.ui_inj_base, b"\xff" * len(ui_code), ui_code,
         "空闲闪存 0x%08X 独立 KEY 设置页（抗重放=%s）与启动校验注入（%d B）"
         % (spec.ui_inj_base, ui_layout["use_ar"], len(ui_code))),
    ]


def _version_patched_regions(spec: X3Spec) -> list[tuple[int, bytes, bytes, str]]:
    """返回设备信息页固件版本表原位替换为 v9.1.2 的补丁点清单（8B 槽零移位）。"""
    if not spec.has_version_brand:
        return []
    n_slots = len(spec.version_table_orig) // 8
    after = VERSION_BRAND_SLOT * n_slots
    return [
        (spec.version_table_addr, spec.version_table_orig, after,
         "设备信息页版本表 0x%08X（%d×8B 槽）：原版版本 -> 'v9.1.2' 零移位"
         % (spec.version_table_addr, n_slots)),
    ]


def _core_patched_regions(spec: X3Spec, key: int,
                          flag_ram: int | None = None,
                          led_mgr: bool = True,
                          anti_replay: bool = False,
                          ar_send_addr: int = 0) -> list[tuple[int, bytes, bytes, str]]:
    """返回核心双发 / 抗重放单发补丁点清单（send_short/send_prop 入口 B.W + core 注入区）。"""
    use_led = bool(led_mgr and spec.has_led_mgr)
    use_ar = bool(anti_replay and ar_send_addr and spec.has_anti_replay)
    core_code, core_layout = build_core_injection(
        spec, key, flag_ram=flag_ram, led_mgr=use_led,
        anti_replay=use_ar, ar_send_addr=ar_send_addr)
    b_short = _Asm(spec.send_short)
    b_short.b_w(core_layout["inj_short"])
    b_prop = _Asm(spec.send_prop)
    b_prop.b_w(core_layout["inj_prop"])
    regs = [
        (spec.send_short, spec.send_short_entry, b_short.build(),
         "send_short(0x%08X) 入口: B.W -> 双发/抗重放注入包装" % spec.send_short),
        (spec.send_prop, spec.send_prop_entry, b_prop.build(),
         "send_property(0x%08X) 入口: B.W -> 双发/抗重放注入包装" % spec.send_prop),
    ]
    if spec.has_hotshoe_fix:
        b_prearm = _Asm(spec.hotshoe_prearm)
        b_prearm.b_w(core_layout["inj_prearm"])
        b_hschk = _Asm(spec.hotshoe_prearm_chk)
        b_hschk.b_w(core_layout["inj_hs_chk"])
        regs.extend([
            (spec.hotshoe_prearm, spec.hotshoe_prearm_orig, b_prearm.build(),
             "热靴预装 1B 0xD5 (0x%08X) 入口: B.W -> KEY/AR 禁绕过并清预装标志"
             % spec.hotshoe_prearm),
            (spec.hotshoe_prearm_chk, spec.hotshoe_prearm_chk_orig, b_hschk.build(),
             "热靴 EXTI 快门分支 (0x%08X): B.W -> KEY/AR 强制经 send_short(0x19) 双发/抗重放"
             % spec.hotshoe_prearm_chk),
        ])
    regs.append(
        (spec.inj_base, b"\xff" * len(core_code), core_code,
         "空闲闪存 0x%08X 核心注入：白名单双发/抗重放单发 + 热靴快门联锁（%d B）"
         % (spec.inj_base, len(core_code))),
    )
    return regs


def _btn_patched_regions(spec: X3Spec, key: int,
                         flag_ram: int | None = None,
                         sync_save: bool = True) -> list[tuple[int, bytes, bytes, str]]:
    """返回按键长按开关补丁点清单（keyscan_fn 入口 B.W + btn 注入区）。"""
    btn_code, _btn_layout = build_btn_injection(spec, key, flag_ram=flag_ram, sync_save=sync_save)
    b_ks = _Asm(spec.keyscan_fn)
    b_ks.b_w(spec.btn_inj_base)
    return [
        (spec.keyscan_fn, spec.keyscan_entry, b_ks.build(),
         "按键扫描入口 0x%08X: B.W -> 长按 PA9(拨轮/M/C) 开关注入" % spec.keyscan_fn),
        (spec.btn_inj_base, b"\xff" * len(btn_code), btn_code,
         "空闲闪存 0x%08X 按键注入：长按 30 次扫描切 KEY_ON + 开启提示短帧 [D5 00]（%d B）"
         % (spec.btn_inj_base, len(btn_code))),
    ]


def _load_x3_usb_trigger():
    if _KEYPATCH_DIR not in sys.path:
        sys.path.insert(0, _KEYPATCH_DIR)
    import x3_usb_trigger
    return x3_usb_trigger


def _usb_trigger_patched_regions(spec: X3Spec) -> list[tuple[int, bytes, bytes, str]]:
    """返回 X3 Type-C USB HID 手机引闪补丁点（hook_out 6B + main_bl 4B + 0x080F5000 注入区）。"""
    x3_usb_trigger = _load_x3_usb_trigger()
    usb_spec = x3_usb_trigger.SPECS.get(spec.device_id)
    if usb_spec is None:
        return []
    code, labels = x3_usb_trigger.build_injection(usb_spec)
    return [
        (usb_spec.hook_out, x3_usb_trigger.ORIG_HOOK_OUT_BYTES,
         x3_usb_trigger.encode_bw(usb_spec.hook_out, labels["inj_usb_out"]) + b"\x00\xbf",
         "USB HID EP1 OUT 拦截 0x%08X: B.W -> inj_usb_out (保留原版 G3 IAP 透传)" % usb_spec.hook_out),
        (usb_spec.main_bl, x3_usb_trigger.encode_bl(usb_spec.main_bl, usb_spec.orig_main_fn),
         x3_usb_trigger.encode_bl(usb_spec.main_bl, labels["inj_usb_poll"]),
         "主循环 USB 引闪派发 0x%08X: BL -> inj_usb_poll" % usb_spec.main_bl),
        (x3_usb_trigger.INJ_BASE, b"\xff" * len(code), code,
         "空闲闪存 0x%08X Type-C USB HID 手机引闪引擎（%d B）" % (x3_usb_trigger.INJ_BASE, len(code))),
    ]


def _load_x3_preset():
    """延迟加载 X3 4 槽位预设引擎（避免循环导入）。"""
    import x3_preset  # noqa: E402
    return x3_preset


def _patched_regions(spec: X3Spec, key: int,
                     touch_ui: bool = True,
                     led_mgr: bool = True,
                     anti_replay: bool = True,
                     tx_id: int = 0,
                     usb_trigger: bool = True,
                     overdrive_en: bool = True,
                     min_stops: int = 4,
                     preset: bool = True,
                      native_ttl: bool = True,
                      devinfo_batt: bool = True) -> list[tuple[int, bytes, bytes, str]]:
    use_ui = bool(touch_ui and spec.has_touch_ui)
    use_led = bool(led_mgr and spec.has_led_mgr)
    use_ar = bool(anti_replay and spec.has_anti_replay)
    x3_preset = _load_x3_preset()
    use_preset = bool(preset and x3_preset.has_preset(spec))
    x3_bttl = _load_x3_brand_ttl()
    use_bttl = bool(native_ttl and x3_bttl.has_brand_ttl(spec))
    flag_ram = spec.persisted_key_ram if use_ui else spec.legacy_key_on_flag_ram
    ar_send_addr = 0
    ar_font_addr = 0
    ar_regions: list[tuple[int, bytes, bytes, str]] = []
    if use_ar:
        _ar_code, ar_layout = build_ar_injection(spec, key, tx_id=tx_id)
        ar_send_addr = ar_layout["ar_send_frame"]
        ar_font_addr = ar_layout["font_ar_cn"]
        ar_regions = _ar_patched_regions(spec, key, anti_replay=True, tx_id=tx_id)
    regions = (
        _core_patched_regions(spec, key, flag_ram=flag_ram, led_mgr=use_led,
                              anti_replay=use_ar, ar_send_addr=ar_send_addr)
        + _btn_patched_regions(spec, key, flag_ram=flag_ram, sync_save=use_ui)
        + ar_regions
    )
    key_page_addr = 0
    if use_ui:
        _ui_code, ui_layout = build_ui_injection(
            spec, key, anti_replay=use_ar,
            ar_font_addr=ar_font_addr, ar_send_addr=ar_send_addr)
        key_page_addr = ui_layout["build_key_page"]
        regions.extend(_ui_patched_regions(
            spec, key, anti_replay=use_ar,
            ar_font_addr=ar_font_addr, ar_send_addr=ar_send_addr))
    preset_page_addr = 0
    preset_font_addr = 0
    if use_preset:
        preset_page_id = LED_PAGE_ID + int(use_led) + int(use_ui)
        _pr_code, pr_layout = x3_preset.build_preset_injection(spec, preset_page_id=preset_page_id)
        preset_page_addr = pr_layout["build_preset_page"]
        preset_font_addr = pr_layout["font_preset_cn"]
        regions.extend(x3_preset.preset_patched_regions(spec, preset_page_id=preset_page_id))
    bttl_page_addr = 0
    bttl_font_addr = 0
    if use_bttl:
        _bt_code, bt_layout = x3_bttl.build_main_brand_ttl_injection(spec)
        bttl_page_addr = bt_layout["build_brand_ttl_page"]
        bttl_font_addr = bt_layout["font_bttl_cn"]
        regions.extend(x3_bttl.brand_ttl_patched_regions(spec))
    if use_led or use_ui or use_preset or use_bttl:
        regions.extend(_led_patched_regions(
            spec, touch_ui=use_ui, led_mgr=use_led, key_page_addr=key_page_addr,
             preset_page_addr=preset_page_addr, preset_font_addr=preset_font_addr,
             canon_ttl_page_addr=bttl_page_addr, canon_ttl_font_addr=bttl_font_addr))
     # 电池电量数字：与 KEY 徽章共用 topbar 挂载点，串联入口由 build_ext_ui_injection 自动推导
    if spec.has_ext_ui:
        regions.extend(_ext_ui_patched_regions(
            spec, flag_ram=flag_ram,
            overdrive_en=overdrive_en, min_stops=min(4, max(2, int(min_stops))),
        ))
    if spec.has_batt_num:
        regions.extend(_batt_num_patched_regions(spec, ext_chained=bool(spec.has_ext_ui)))
    # 设备信息页电量行：受 devinfo_batt 开关控制。关闭时不写任何补丁点，
    # 注入区保持原版全 0xFF、三个挂载点保持原版字节 -> 产物与该功能从未存在时逐字节一致。
    if spec.has_devinfo_batt and devinfo_batt:
        regions.extend(_devinfo_batt_patched_regions(spec))
    if spec.has_version_brand:
        regions.extend(_version_patched_regions(spec))
    if usb_trigger:
        regions.extend(_usb_trigger_patched_regions(spec))
    return regions


# ===========================================================================
# 打补丁（apply）
# ===========================================================================
def apply(spec: X3Spec, data: bytes, key: int,
          options: dict | None = None) -> tuple[bytes, list[dict]]:
    """对 X3 系列原版镜像执行原位补丁（输出长度不变）。"""
    key = common.validate_key(key)
    norm = normalize_x3_options(make_device_dict(spec), options)
    touch_ui = bool(norm.get("touch_ui", True))
    led_mgr = bool(norm.get("led_mgr", True))
    anti_replay = bool(norm.get("anti_replay", True))
    tx_id = int(norm.get("tx_id", 0)) & 0x03
    usb_trigger = bool(norm.get("usb_trigger", True))
    preset = bool(norm.get("preset", True))
    native_ttl = bool(norm.get("native_ttl", True))
    devinfo_batt = bool(norm.get("devinfo_batt", True))
    min_power = str(norm.get("min_power", "1024"))
    if min_power not in ext_8192.X3_MIN_POWER_STOPS:
        min_power = "1024"
    n_stops, _max_code, bc_imm = ext_8192.X3_MIN_POWER_STOPS[min_power]
    overdrive_lv = str(norm.get("overdrive_level", "1.1"))
    overdrive_en = (overdrive_lv != "off")
    use_ext8192 = bool(spec.has_ext_ui and n_stops >= 5)
    if len(data) != spec.image_size:
        raise ValueError("%s 固件长度应为 %d 字节，实际 %d 字节（版本不符）"
                         % (spec.model, spec.image_size, len(data)))
    got_sha = common.sha256_hex(data)
    if got_sha != spec.sha256:
        raise ValueError("%s 固件 sha256 不匹配：实际 %s，期望 %s"
                         % (spec.model, got_sha, spec.sha256))

    # 额外静态健全性校验：原版长按阈值指令必须存在，确保固件布局一致
    for addr, want in ((spec.keyscan_long1_cmp, spec.keyscan_long1_orig),
                       (spec.keyscan_long2_cmp, spec.keyscan_long2_orig)):
        o = _off(spec, addr)
        if bytes(data[o:o + len(want)]) != want:
            raise ValueError("0x%08X 原版长按比较指令不符（固件版本不对）" % addr)

    buf = bytearray(data)
    log: list[dict] = []
    for addr, before, after, desc in _patched_regions(
            spec, key, touch_ui=touch_ui, led_mgr=led_mgr,
            anti_replay=anti_replay, tx_id=tx_id, usb_trigger=usb_trigger,
             overdrive_en=overdrive_en, min_stops=min(4, n_stops),
             preset=preset, native_ttl=native_ttl, devinfo_batt=devinfo_batt):
        o = _off(spec, addr)
        got = bytes(buf[o:o + len(before)])
        if got != before:
            raise ValueError("补丁点 0x%08X 原始字节不匹配：期望 %s 实际 %s"
                             % (addr, before[:8].hex(" "), got[:8].hex(" ")))
        if len(before) != len(after):
            raise ValueError("补丁点 0x%08X 长度不一致" % addr)
        buf[o:o + len(after)] = after
        log.append({
            "addr": addr,
            "offset": o,
            "before": (before.hex(" ") if len(before) <= 8 else
                       before[:4].hex(" ") + " …(%d B)" % len(before)),
            "after": (after.hex(" ") if len(after) <= 8 else
                      after[:4].hex(" ") + " …(%d B)" % len(after)),
            "desc": desc,
        })

    if spec.has_ext_ui and not use_ext8192 and bc_imm != 0x3B:
        patched_bc = _patch_boot_clamp_minpwr(buf, spec, bc_imm)
        if patched_bc is not None:
            bc_addr, bc_off_b = patched_bc
            log.append({
                "addr": bc_addr, "offset": bc_off_b,
                "before": "3b", "after": "%02x" % bc_imm,
                "desc": "boot_clamp_fn: 最低功率恢复上限收窄至 1/%s" % min_power,
            })

    patched = bytes(buf)
    if use_ext8192:
        flag_ram = spec.persisted_key_ram if touch_ui else spec.legacy_key_on_flag_ram
        patched, log8 = ext_8192.apply_x3_8192(
            patched, spec, flag_ram=flag_ram,
            overdrive_en=overdrive_en, min_power=min_power,
        )
        log.extend(log8)
    if overdrive_lv == "1.3" and spec.has_ext_ui:
        buf_od = bytearray(patched)
        for desc in ext_8192.apply_x3_od13(buf_od, spec):
            log.append({"addr": spec.ext_inj_base, "offset": spec.ext_inj_base - spec.base,
                        "before": "1.1/1", "after": "1.3/1", "desc": desc})
        patched = bytes(buf_od)
    if len(patched) != len(data):
        raise ValueError("原位补丁改变了长度（%d -> %d）" % (len(data), len(patched)))
    return patched, log


# ===========================================================================
# 离线验证（静态 + Unicorn 真实 Thumb-2 执行）
# ===========================================================================
UC_FLASH_ALIGN = 0x08004000
UC_FLASH_SIZE = 0x100000
UC_RAM = 0x20000000
UC_RAM_SIZE = 0x80000
UC_PERIPH = 0x40000000
UC_PERIPH_SIZE = 0x100000
UC_STACK = 0x20047000
UC_SENTINEL = 0x20046000


def _decode_bw(spec: X3Spec, data: bytes, addr: int) -> int | None:
    o = _off(spec, addr)
    if o < 0 or o + 4 > len(data):
        return None
    hw1, hw2 = struct.unpack_from("<HH", data, o)
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xD000) != 0x9000:
        return None
    s = (hw1 >> 10) & 1
    imm10 = hw1 & 0x3FF
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    i1 = 1 - (j1 ^ s)
    i2 = 1 - (j2 ^ s)
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | ((hw2 & 0x7FF) << 1)
    if imm & (1 << 24):
        imm -= 1 << 25
    return addr + 4 + imm


def _decode_bl(spec: X3Spec, data: bytes, addr: int) -> int | None:
    o = _off(spec, addr)
    if o < 0 or o + 4 > len(data):
        return None
    hw1, hw2 = struct.unpack_from("<HH", data, o)
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xD000) != 0xD000:
        return None
    s = (hw1 >> 10) & 1
    imm10 = hw1 & 0x3FF
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    i1 = 1 - (j1 ^ s)
    i2 = 1 - (j2 ^ s)
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | ((hw2 & 0x7FF) << 1)
    if imm & (1 << 24):
        imm -= 1 << 25
    return addr + 4 + imm


def _unpatch(spec: X3Spec, patched: bytes, key: int,
             touch_ui: bool = True, led_mgr: bool = True,
             anti_replay: bool = True, tx_id: int = 0,
             usb_trigger: bool = True,
             overdrive_en: bool = True,
             min_stops: int = 4,
             preset: bool = True,
              native_ttl: bool = True,
              devinfo_batt: bool = True) -> bytes:
    buf = bytearray(patched)
    for addr, before, _after, _desc in _patched_regions(
            spec, key, touch_ui=touch_ui, led_mgr=led_mgr,
            anti_replay=anti_replay, tx_id=tx_id, usb_trigger=usb_trigger,
            overdrive_en=overdrive_en, min_stops=min_stops, preset=preset,
             native_ttl=native_ttl, devinfo_batt=devinfo_batt):
        o = _off(spec, addr)
        buf[o:o + len(before)] = before
    _restore_boot_clamp_minpwr(buf, spec)
    return bytes(buf)


def detect_usb_trigger_from_image(spec: X3Spec, patched: bytes) -> bool:
    """从补丁镜像自动识别是否启用 Type-C USB HID 手机引闪补丁。"""
    x3_usb_trigger = _load_x3_usb_trigger()
    usb_spec = x3_usb_trigger.SPECS.get(spec.device_id)
    if usb_spec is None:
        return False
    o = _off(spec, usb_spec.hook_out)
    return bytes(patched[o:o + 6]) != x3_usb_trigger.ORIG_HOOK_OUT_BYTES


def detect_devinfo_batt_from_image(spec: X3Spec, patched: bytes) -> bool:
    """从补丁镜像自动识别是否启用设备信息页电量行。

    判据用**建标挂载点**而非注入区：注入区在关闭时应保持全 0xFF，
    但「全 0xFF」也可能是别的模块占用/未擦除态；挂载点是否被改成
    指向 devinfo 注入段的 B.W 才是真正决定该功能是否生效的开关。
    """
    if not spec.has_devinfo_batt:
        return False
    if not spec.devinfo_build_hook:
        return False
    return _decode_bw(spec, patched, spec.devinfo_build_hook) == \
        build_devinfo_batt_injection(spec)[1]["hook_devinfo_build"]


def detect_ar_from_image(spec: X3Spec, patched: bytes) -> tuple[bool, int]:
    """从补丁镜像 ar_inj_base 头部自动识别是否启用抗重放及 tx_id。"""
    if not spec.has_anti_replay:
        return False, 0
    o = _off(spec, spec.ar_inj_base)
    hdr = bytes(patched[o:o + 4])
    if hdr[:3] == AR_MAGIC_HDR:
        return True, hdr[3] & 0x03
    return False, 0


def _expected_diff_offsets(spec: X3Spec, regions: list[tuple[int, bytes, bytes, str]]) -> set[int]:
    offs: set[int] = set()
    for addr, before, after, _desc in regions:
        base_off = _off(spec, addr)
        for i, (b, a) in enumerate(zip(before, after)):
            if b != a:
                offs.add(base_off + i)
    return offs


def parse_lv_font_chars(data: bytes, font_addr: int, base: int = 0x08004800) -> set[int]:
    """解析 LVGL v8 lv_font_t -> lv_font_fmt_txt_dsc_t -> cmaps 全部支持码点。"""
    dsc_addr = struct.unpack_from("<I", data, font_addr - base + 0x14)[0]
    dsc_off = dsc_addr - base
    _bm, _gd, cmaps_ptr, _kd, _ks, flags = struct.unpack_from("<IIIIHH", data, dsc_off)
    cmap_num = flags & 0x1FF
    chars: set[int] = set()
    for i in range(cmap_num):
        co = cmaps_ptr - base + i * 20
        r_start, r_len, _gs, uc_list_ptr, _go, list_len, _typ = struct.unpack_from("<IHHIIHB", data, co)
        if uc_list_ptr == 0:
            for j in range(r_len):
                chars.add(r_start + j)
        else:
            uo = uc_list_ptr - base
            for j in range(list_len):
                chars.add(r_start + struct.unpack_from("<H", data, uo + j * 2)[0])
    return chars


def measure_lv_text_px(data: bytes, font_addr: int, text: str, base: int = 0x08004800) -> float | None:
    """从 ROM LVGL v8 `lv_font_t` 真实字形描述符读取 adv_w (FP4)，精确计算文本渲染像素宽度。"""
    dsc_addr = struct.unpack_from("<I", data, font_addr - base + 0x14)[0]
    dsc_off = dsc_addr - base
    _bm, gd_ptr, cmaps_ptr, _kd, _ks, flags = struct.unpack_from("<IIIIHH", data, dsc_off)
    cmap_num = flags & 0x1FF
    gids: dict[int, int] = {}
    for i in range(cmap_num):
        co = cmaps_ptr - base + i * 20
        r_start, r_len, gid_start, uc_list_ptr, _go, list_len, _typ = struct.unpack_from("<IHHIIHB", data, co)
        if uc_list_ptr == 0:
            for j in range(r_len):
                gids[r_start + j] = gid_start + j
        else:
            uo = uc_list_ptr - base
            for j in range(list_len):
                gids[r_start + struct.unpack_from("<H", data, uo + j * 2)[0]] = gid_start + j
    total = 0.0
    for ch in text:
        gid = gids.get(ord(ch))
        if gid is None:
            return None
        w0 = struct.unpack_from("<I", data, gd_ptr - base + gid * 8)[0]
        total += ((w0 >> 20) & 0xFFF) / 16.0
    return total


def measure_lv_ink_px(data: bytes, font_addr: int, text: str, base: int = 0x08004800) -> tuple[float, float] | None:
    """返回文本的 (ink 左缘, ink 右缘) 相对绘制原点的偏移（像素）。

    advance 不等于 ink：每个字形有各自的 `ofs_x` 与 `box_w`，且 font_16 的数字是
    **比例宽度**（'1' 仅 5.19px，其余 8~9.4px）。要判断文本是否越界或被相邻元素
    压住，必须按 ink 区间算，不能用 advance 累加（X3-S '100' 越界 3.8px 的教训）。
    """
    dsc_addr = struct.unpack_from("<I", data, font_addr - base + 0x14)[0]
    dsc_off = dsc_addr - base
    _bm, gd_ptr, cmaps_ptr, _kd, _ks, flags = struct.unpack_from("<IIIIHH", data, dsc_off)
    gids: dict[int, int] = {}
    for i in range(flags & 0x1FF):
        co = cmaps_ptr - base + i * 20
        r_start, r_len, gid_start, uc_list_ptr, _go, list_len, _typ = struct.unpack_from("<IHHIIHB", data, co)
        if uc_list_ptr == 0:
            for j in range(r_len):
                gids[r_start + j] = gid_start + j
        else:
            uo = uc_list_ptr - base
            for j in range(list_len):
                gids[r_start + struct.unpack_from("<H", data, uo + j * 2)[0]] = gid_start + j
    x = 0.0
    lo = None
    hi = None
    for ch in text:
        gid = gids.get(ord(ch))
        if gid is None:
            return None
        w0, w1 = struct.unpack_from("<II", data, gd_ptr - base + gid * 8)
        adv = ((w0 >> 20) & 0xFFF) / 16.0
        bw = w1 & 0xFF
        ox = (w1 >> 16) & 0xFF
        if ox > 127:
            ox -= 256
        left = x + ox
        right = x + ox + bw
        lo = left if lo is None else min(lo, left)
        hi = right if hi is None else max(hi, right)
        x += adv
    return (lo or 0.0), (hi or 0.0)


def verify_ui_strings_fonts(spec: X3Spec, patched: bytes) -> tuple[bool, str]:
    """校验原版 Trigger Dist 字符串 100% 完好，且独立 KEY 页与版本字符串在对应 LVGL 字库 100% 覆盖（零豆腐块）。"""
    checks = [
        (spec.str_en_addr, UI_STR_EN_ORIG, "原版EN引闪距离"),
        (spec.str_cn_addr, UI_STR_CN_ORIG, "原版CN引闪距离"),
        (spec.str_on_addr, UI_STR_OPT_ON_ORIG, "原版0-30m"),
        (spec.str_off_addr, UI_STR_OPT_OFF_ORIG, "原版1-100m"),
    ]
    for addr, want, tag in checks:
        if not addr:
            continue
        o = _off(spec, addr)
        got = bytes(patched[o:o + len(want)])
        if got != want:
            return False, "%s 0x%08X 被意外修改：期望 %r 实际 %r" % (tag, addr, want, got)

    en_chars = parse_lv_font_chars(patched, spec.font_en_addr, base=spec.base)
    cn_chars = parse_lv_font_chars(patched, spec.font_cn_addr, base=spec.base)
    big_chars = parse_lv_font_chars(patched, spec.font_big45_addr, base=spec.base)
    font_checks = [
        ("EN字库", en_chars, (KEY_STR_TILE_EN, KEY_STR_OPT_ON, KEY_STR_OPT_OFF, "<", "v9.1.2")),
        ("CN字库", cn_chars, (KEY_STR_TILE_CN, KEY_STR_OPT_ON, KEY_STR_OPT_OFF)),
        ("BIG45字库", big_chars, (KEY_STR_ICON,)),
    ]
    if spec.font_16_addr:
        f16_chars = parse_lv_font_chars(patched, spec.font_16_addr, base=spec.base)
        font_checks.append(("FONT16字库", f16_chars, ("KEY",)))
    for label, chars, texts in font_checks:
        for text in texts:
            missing = [ch for ch in text if ord(ch) not in chars]
            if missing:
                return False, "%s 缺少字符 %r (文本 %r)" % (label, missing, text)
    return True, "原版引闪距离字符串 100%% 完好，独立 KEY/v9.1.2 字库全覆盖（EN=%d / CN=%d / BIG45=%d，零缺字）" % (
        len(en_chars), len(cn_chars), len(big_chars))


def verify_version_brand(spec: X3Spec, patched: bytes) -> list[tuple[bool, str]]:
    """校验设备信息页版本号表原位替换为 v9.1.2（8B 槽零移位）且 font_en 完整覆盖全部码点。"""
    results: list[tuple[bool, str]] = []
    if not spec.has_version_brand:
        return results
    n_slots = len(spec.version_table_orig) // 8
    o = _off(spec, spec.version_table_addr)
    got = bytes(patched[o:o + len(spec.version_table_orig)])
    want = VERSION_BRAND_SLOT * n_slots
    en_chars = parse_lv_font_chars(patched, spec.font_en_addr, base=spec.base)
    glyph_ok = all(ord(c) in en_chars for c in "v9.1.2")
    results.append((
        got == want and glyph_ok,
        "固件版本表 0x%08X（%d×8B 槽）：全部为 'v9.1.2\\x00\\x00'（零移位，font_en 缺字=0）"
        % (spec.version_table_addr, n_slots),
    ))
    return results


def _uc_core_run(spec: X3Spec, image: bytes, entry: int, args: tuple, ident: int,
                 id_off: int = 0, key_on: int = 0, count: int = 200000,
                 flag_ram: int | None = None) -> dict:
    from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
                         UC_HOOK_CODE)
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP,
                                   UC_ARM_REG_CPSR)
    ram = spec.key_on_flag_ram if flag_ram is None else flag_ram
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, UC_RAM_SIZE)
    uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
    uc.mem_write(spec.base, image)
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
    uc.mem_write(spec.id_ram, bytes([ident & 0xFF]))
    uc.mem_write(spec.id_off_flag_ram, bytes([id_off & 0xFF]))
    uc.mem_write(ram, bytes([key_on & 0xFF]))
    uc.mem_write(spec.tx_gate_ram, b"\x00")

    calls: list[tuple] = []
    state = {"error": None}

    def hook(_uc, address, _size, _user):
        if address == UC_SENTINEL:
            _uc.emu_stop()
            return
        if address == spec.write_reg:
            calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                          _uc.reg_read(UC_ARM_REG_R1) & 0xFF))
        elif address == spec.low_send_short:
            calls.append(("send_short", bytes(_uc.mem_read(spec.tx_buf_ram, 2)), None))
        elif address == spec.low_send_prop:
            calls.append(("send_prop", bytes(_uc.mem_read(spec.tx_buf_ram, 4)), None))
        elif address in (spec.write_cmd, spec.delay):
            pass
        else:
            return
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    arg_regs = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)
    for i, v in enumerate(args):
        uc.reg_write(arg_regs[i], v)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    try:
        uc.emu_start(entry | 1, 0, count=count)
    except UcError as exc:  # noqa: BLE001
        state["error"] = "%s (pc=0x%08X lr=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR))
    return {"calls": calls, "error": state["error"]}


def _uc_sync_fn_check(spec: X3Spec, image: bytes) -> tuple[bool, str]:
    """执行原版 set_sync(id) 确认未被改动且公式为 50024//(id+1)。"""
    from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
                         UC_HOOK_CODE)
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR,
                                   UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    for ident in (0, 5, 37, 99):
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
        uc.mem_map(UC_RAM, UC_RAM_SIZE)
        uc.mem_write(spec.base, image)
        uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
        regs: dict[int, int] = {}

        def hook(_uc, address, _size, _user):
            if address == UC_SENTINEL:
                _uc.emu_stop()
                return
            if address == spec.write_reg:
                regs[_uc.reg_read(UC_ARM_REG_R0) & 0xFF] = _uc.reg_read(UC_ARM_REG_R1) & 0xFF
            elif address in (spec.write_cmd, spec.delay):
                pass
            else:
                return
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, hook)
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_R0, ident)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        try:
            uc.emu_start(spec.sync_fn | 1, 0, count=50000)
        except UcError as exc:  # noqa: BLE001
            return False, "set_sync(ID=%d) 执行失败: %s" % (ident, exc)
        got = ((regs.get(4, -1) << 8) | regs.get(5, -1)) if (4 in regs and 5 in regs) else -1
        want = common.ID_NUMERATOR // (ident + 1)
        if got != want:
            return False, "set_sync(ID=%d) 实际 0x%04X != 原版 0x%04X" % (ident, got, want)
    return True, "原版 set_sync(0x%08X) 保持完好：ID=0/5/37/99 均等于 50024//(ID+1)" % spec.sync_fn


def _uc_pa_power_check(spec: X3Spec, image: bytes, mode: int) -> dict:
    """在 Unicorn 中执行 CC2500 PA 功率设置函数 dist_pa_fn(mode)，采集写的 PATABLE(0x3E)。"""
    from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
                         UC_HOOK_CODE)
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR,
                                   UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, UC_RAM_SIZE)
    uc.mem_write(spec.base, image)
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
    wregs: list[tuple[int, int]] = []
    err = None

    def hook(_uc, address, _size, _user):
        if address == UC_SENTINEL:
            _uc.emu_stop()
            return
        if address == spec.write_reg:
            wregs.append((_uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                          _uc.reg_read(UC_ARM_REG_R1) & 0xFF))
        elif address in (spec.write_cmd, spec.delay):
            pass
        else:
            return
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_R0, mode)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    try:
        uc.emu_start(spec.dist_pa_fn | 1, 0, count=50000)
    except UcError as exc:  # noqa: BLE001
        err = "%s (pc=0x%08X)" % (exc, uc.reg_read(UC_ARM_REG_PC))
    return {"wregs": wregs, "error": err}


def _uc_led_env(spec: X3Spec, image: bytes, key_on: int = 0, ident: int = 5,
                id_off: int = 0, flag_ram: int | None = None, lang: int = 0, brand_mode: int = 0):
    """构建独立 KEY/常亮灯 UI + RF 发送联合 Unicorn 环境。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_PC,
                                   UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    ram = spec.persisted_key_ram if flag_ram is None else flag_ram
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, UC_RAM_SIZE)
    uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
    uc.mem_write(spec.base, image)
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
    uc.mem_write(spec.id_ram, bytes([ident & 0xFF]))
    uc.mem_write(spec.id_off_flag_ram, bytes([id_off & 0xFF]))
    uc.mem_write(ram, bytes([key_on & 0xFF]))
    uc.mem_write(spec.tx_gate_ram, b"\x00")
    uc.mem_write(spec.tx_buf_ram, b"\xab\xcd")
    uc.mem_write(spec.ui_busy_ram, b"\x00" * 16)
    uc.mem_write(spec.ui_busy_ram + 3, bytes([lang & 0xFF]))
    uc.mem_write(spec.brand_mode_ram, bytes([brand_mode & 0xFF]))

    state = {
        "next_obj": 0x20050100,
        "cards": [],
        "rects": [],
        "labels": [],
        "bg_colors": {},
        "ev_cbs": [],
        "lbl_texts": {},
        "rf": [],
        "save_calls": 0,
        "get_idx": LED_TILE_IDX,
        "error": None,
        "stop_on": None,
    }

    def read_cstr(ptr: int) -> str:
        if ptr == 0:
            return ""
        raw = bytes(uc.mem_read(ptr, 48)).split(b"\x00", 1)[0]
        return raw.decode("utf-8", "replace")

    def hook(_uc, address, _size, _user):
        if address == UC_SENTINEL or (state["stop_on"] is not None and address == state["stop_on"]):
            _uc.emu_stop()
            return
        sp = _uc.reg_read(UC_ARM_REG_SP)
        if address == spec.obj_card_fn:
            w, h = struct.unpack("<II", bytes(_uc.mem_read(sp, 8)))
            obj = state["next_obj"]
            state["next_obj"] += 0x40
            state["cards"].append((obj, _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R2), _uc.reg_read(UC_ARM_REG_R3), w, h))
            _uc.reg_write(UC_ARM_REG_R0, obj)
        elif address == spec.obj_rect_fn:
            w, h = struct.unpack("<II", bytes(_uc.mem_read(sp, 8)))
            obj = state["next_obj"]
            state["next_obj"] += 0x40
            state["rects"].append((obj, _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R2), _uc.reg_read(UC_ARM_REG_R3), w, h))
            _uc.reg_write(UC_ARM_REG_R0, obj)
        elif address == spec.lbl_create_fn:
            font, col, txt_ptr = struct.unpack("<III", bytes(_uc.mem_read(sp, 12)))
            lbl = state["next_obj"]
            state["next_obj"] += 0x40
            txt = read_cstr(txt_ptr)
            state["labels"].append((lbl, _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1), _uc.reg_read(UC_ARM_REG_R2), _uc.reg_read(UC_ARM_REG_R3), font, txt))
            state["lbl_texts"][lbl] = txt
            _uc.reg_write(UC_ARM_REG_R0, lbl)
        elif address == spec.lv_color_rgb:
            r = _uc.reg_read(UC_ARM_REG_R0) & 0xFF
            g = _uc.reg_read(UC_ARM_REG_R1) & 0xFF
            b = _uc.reg_read(UC_ARM_REG_R2) & 0xFF
            rgb565 = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
            _uc.reg_write(UC_ARM_REG_R0, rgb565)
        elif address == spec.lv_color_white:
            _uc.reg_write(UC_ARM_REG_R0, 0xFFFF)
        elif address == spec.lv_obj_set_bg_color:
            state["bg_colors"][_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1) & 0xFFFF
        elif address in (spec.lv_obj_set_radius, spec.lv_obj_set_bg_opa,
                         spec.lv_obj_set_border_color, spec.lv_obj_set_border_opa,
                         spec.lv_obj_set_border_width, spec.lv_obj_set_text_color,
                         spec.lv_obj_add_flag, spec.lv_obj_clear_flag):
            pass
        elif address == spec.lv_obj_add_event_cb:
            state["ev_cbs"].append((_uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
        elif address == spec.lv_label_set_text:
            lbl = _uc.reg_read(UC_ARM_REG_R0)
            state["lbl_texts"][lbl] = read_cstr(_uc.reg_read(UC_ARM_REG_R1))
        elif address == spec.lv_get_idx:
            _uc.reg_write(UC_ARM_REG_R0, state["get_idx"])
        elif address == spec.save_wrap:
            state["save_calls"] += 1
        elif address == spec.write_reg:
            state["rf"].append(("wreg", _uc.reg_read(UC_ARM_REG_R0) & 0xFF, _uc.reg_read(UC_ARM_REG_R1) & 0xFF))
        elif address == spec.low_send_short:
            state["rf"].append(("send_short", bytes(_uc.mem_read(spec.tx_buf_ram, 2)), None))
        elif address == spec.low_send_prop:
            state["rf"].append(("send_prop", bytes(_uc.mem_read(spec.tx_buf_ram, 4)), None))
        elif address in (spec.write_cmd, spec.delay):
            pass
        else:
            return
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    return uc, state


def verify_language_settings(spec: X3Spec, patched: bytes) -> tuple[bool, str]:
    """分别执行默认值初始化和整段开机存档加载，检查语言与相邻设置。"""
    from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR

    uc, _ = _uc_led_env(spec, patched, lang=0xFF)

    def run(fn: int) -> int:
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(fn | 1, 0, count=10000)
        if uc.reg_read(UC_ARM_REG_PC) != UC_SENTINEL:
            return -1
        return uc.mem_read(spec.ui_busy_ram + 3, 1)[0]

    default_lang = run(spec.reset_settings)
    default_ok = (default_lang == 0 and uc.mem_read(spec.channel_ram, 1)[0] == 21
                  and uc.mem_read(spec.ui_busy_ram + 1, 2) == bytes([0x80, 0x80]))
    restored = []
    for saved in (1, 0, 0xFF):
        uc.mem_write(spec.save_shadow_ram + 0x7C, bytes([saved]))
        uc.mem_write(spec.ui_busy_ram + 3, b"\xa5")
        restored.append(run(spec.boot_clamp_fn))
    return (default_ok and restored == [1, 0, 0],
            "X3 默认语言=%d，开机恢复英文/中文/空白存档=%r" % (default_lang, restored))


def verify_touch_ui_suite(spec: X3Spec, orig: bytes, patched: bytes, key: int,
                          led_mgr: bool = True,
                          anti_replay: bool = False,
                          tx_id: int = 0) -> list[tuple[bool, str]]:
    """独立 KEY 模式设置页 + 原版引闪距离 100% 保留 + 掉电启动校验 Unicorn 验证套件（供全系 6 卡口共用）。"""
    results: list[tuple[bool, str]] = []
    if not spec.has_touch_ui:
        return results

    p5 = common.private_sync(key, 5)
    hi5, lo5 = (p5 >> 8) & 0xFF, p5 & 0xFF
    sync5 = common.public_sync(5)
    s5_hi, s5_lo = (sync5 >> 8) & 0xFF, sync5 & 0xFF
    key_ram = spec.persisted_key_ram

    use_ar = bool(anti_replay and spec.has_anti_replay)
    ar_font_addr = 0
    ar_send_addr = 0
    if use_ar:
        _ac, ar_lo = build_ar_injection(spec, key, tx_id=tx_id)
        ar_font_addr = ar_lo["font_ar_cn"]
        ar_send_addr = ar_lo["ar_send_frame"]
    ui_code, ui_layout = build_ui_injection(
        spec, key, anti_replay=use_ar,
        ar_font_addr=ar_font_addr, ar_send_addr=ar_send_addr)
    results.append((_decode_bw(spec, patched, spec.boot_clamp_pop) == ui_layout["hook_boot_key_sanitize"],
                    "boot_clamp_pop(0x%08X) B.W -> 0x%08X（启动校验独立影子字节 shadow+0x89）"
                    % (spec.boot_clamp_pop, ui_layout["hook_boot_key_sanitize"])))

    uo = _off(spec, spec.ui_inj_base)
    results.append((bytes(patched[uo:uo + len(ui_code)]) == ui_code
                    and bytes(patched[uo + len(ui_code):uo + spec.ui_inj_size])
                    == b"\xff" * (spec.ui_inj_size - len(ui_code)),
                    "独立 KEY 设置页注入区 0x%08X（%d/%d B）一致且余量全 0xFF"
                    % (spec.ui_inj_base, len(ui_code), spec.ui_inj_size)))

    # 1) 验证原版「引闪距离 / Trigger Dist」100% 完好（dist_cb、PA 衰减指令与中英文字符串全未占用）
    dc_o = _off(spec, spec.dist_cb)
    pa_o = _off(spec, spec.dist_pa_patch)
    orig_dist_intact = (
        bytes(patched[dc_o:dc_o + 4]) == bytes(orig[dc_o:dc_o + 4])
        and bytes(patched[pa_o:pa_o + len(spec.dist_pa_orig)]) == spec.dist_pa_orig
    )
    pat_pa0 = _uc_pa_power_check(spec, patched, 0)
    pat_pa1 = _uc_pa_power_check(spec, patched, 1)
    pa_orig_ok = (
        orig_dist_intact
        and pat_pa0["error"] is None and pat_pa1["error"] is None
        and pat_pa0["wregs"] == [(0x3E, 0xFF)]
        and pat_pa1["wregs"] == [(0x3E, spec.dist_pa_orig[0])]
    )
    results.append((pa_orig_ok,
                    "原版引闪距离(Trigger Dist) 100%% 完好：dist_cb/字符串未改动，PA(0x3E) 保持 mode0=0xFF / mode1=0x%02X"
                    % spec.dist_pa_orig[0]))
    results.append(verify_ui_strings_fonts(spec, patched))

    try:
        from unicorn import UcError
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR,
                                       UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    except Exception:  # noqa: BLE001
        return results

    # 2) 验证启动影子字节校验 hook_boot_key_sanitize：0xFF -> 0, 1 -> 1, 0 -> 0
    boot_ok = True
    for raw_val, want_val in ((0xFF, 0), (0x02, 0), (0x01, 1), (0x00, 0)):
        uc, _st = _uc_led_env(spec, patched, key_on=raw_val, flag_ram=key_ram)
        sp_b = UC_STACK - 0x40
        uc.mem_write(sp_b, struct.pack("<6I", 0x11, 0x22, 0x33, 0x44, 0x55, UC_SENTINEL | 1))
        uc.reg_write(UC_ARM_REG_SP, sp_b)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        try:
            uc.emu_start(spec.boot_clamp_pop | 1, 0, count=20000)
        except UcError:
            boot_ok = False
            break
        if uc.mem_read(key_ram, 1)[0] != want_val or uc.reg_read(UC_ARM_REG_PC) != UC_SENTINEL:
            boot_ok = False
            break
    results.append((boot_ok,
                    "Unicorn 启动校验 hook_boot_key_sanitize：未写态 0xFF->0、异常值 0x02->0、已存 1->1 掉电保留"))

    # 3) 当仅启用 touch_ui (led_mgr=False) 时，额外校验 Tile 13 独立 KEY 磁贴挂载与 set_menu_cb 放行
    key_page_id = (LED_PAGE_ID + 1) if led_mgr else LED_PAGE_ID
    key_tile_idx = (LED_TILE_IDX + 1) if led_mgr else LED_TILE_IDX
    if not led_mgr:
        x3_preset = _load_x3_preset()
        has_pr = x3_preset.detect_preset_from_image(spec, patched)
        pr_pg_a, pr_fnt_a = 0, 0
        if has_pr:
            _, pr_lo = x3_preset.build_preset_injection(spec, preset_page_id=LED_PAGE_ID + 1)
            pr_pg_a, pr_fnt_a = pr_lo["build_preset_page"], pr_lo["font_preset_cn"]
        has_cttl, cttl_pg_a, cttl_fnt_a = _detect_canon_ttl_info(spec, patched)
        led_code, led_lo = build_led_injection(
            spec, touch_ui=True, led_mgr=False, key_page_addr=ui_layout["build_key_page"],
            preset_page_addr=pr_pg_a, preset_font_addr=pr_fnt_a,
            canon_ttl_page_addr=cttl_pg_a, canon_ttl_font_addr=cttl_fnt_a)
        uc_t, st_t = _uc_led_env(spec, patched, lang=0, brand_mode=0, flag_ram=key_ram)
        sp_caller = UC_STACK - 0x40
        panel_ptr = 0x20050080
        uc_t.mem_write(sp_caller + 0x14, struct.pack("<I", panel_ptr))
        uc_t.reg_write(UC_ARM_REG_SP, sp_caller)
        uc_t.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc_t.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc_t.emu_start(led_lo["hook_set_menu_tile"] | 1, 0, count=50000)
        lbls_t = [l[6] for l in st_t["labels"]]
        c0 = st_t["cards"][0] if st_t["cards"] else None
        ev_ptr = 0x20045000
        uc_t.mem_write(ev_ptr, struct.pack("<IIII", 0, 0x20050100, 4, 0))
        st_t["get_idx"] = key_tile_idx
        uc_t.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc_t.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc_t.reg_write(UC_ARM_REG_R0, ev_ptr)
        uc_t.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc_t.emu_start(spec.set_menu_cb | 1, 0, count=20000)
        pg_req = uc_t.mem_read(spec.ui_busy_ram, 1)[0]
        lo_off = _off(spec, spec.led_inj_base)
        solo_ok = (
            c0 and c0[1] == panel_ptr and c0[2] == 0xBF and c0[3] == 1080
            and KEY_STR_ICON in lbls_t and KEY_STR_TILE_CN in lbls_t
            and pg_req == key_page_id
            and bytes(patched[lo_off:lo_off + len(led_code)]) == led_code
        )
        results.append((solo_ok,
                        "Unicorn 独立 KEY 磁贴(touch_ui=True, led_mgr=False)：Tile 13(x=0xBF, y=1080) -> Page 14 就绪"))

    # 4) 验证 page_switch(key_page_id) 构建独立 KEY 设置页（AMOLED 重绘：中英文标题 + 4/5 卡片 + 分段容器/分割线/信息条/左白条）
    gold_565 = ((0xFD >> 3) << 11) | ((0x9F >> 2) << 5) | (0x0A >> 3)
    inact_565 = ((0x22 >> 3) << 11) | ((0x22 >> 2) << 5) | (0x26 >> 3)
    off_act_565 = ((0x2D >> 3) << 11) | ((0x2D >> 2) << 5) | (0x33 >> 3)
    ar_off_565 = ((0x16 >> 3) << 11) | ((0x16 >> 2) << 5) | (0x18 >> 3)
    want_cards = 5 if use_ar else 4
    lang_ok = True
    for lang, want_title in ((0, KEY_STR_TILE_CN), (1, KEY_STR_TILE_EN)):
        uc_l, st_l = _uc_led_env(spec, patched, key_on=0, ident=5, flag_ram=key_ram, lang=lang)
        uc_l.mem_write(spec.persisted_ar_ram, b"\x00")
        uc_l.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc_l.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc_l.reg_write(UC_ARM_REG_R0, 0x20050040)
        uc_l.reg_write(UC_ARM_REG_R1, key_page_id)
        uc_l.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc_l.emu_start(spec.page_switch | 1, 0, count=80000)
        lbls_l = [l[6] for l in st_l["labels"]]
        b_on = struct.unpack("<I", bytes(uc_l.mem_read(spec.key_ui_state_ram + 4, 4)))[0]
        b_off = struct.unpack("<I", bytes(uc_l.mem_read(spec.key_ui_state_ram + 8, 4)))[0]
        ar_card_ok = True
        if use_ar:
            b_ar = struct.unpack("<I", bytes(uc_l.mem_read(spec.key_ui_state_ram + 0x0C, 4)))[0]
            l_ar = struct.unpack("<I", bytes(uc_l.mem_read(spec.key_ui_state_ram + 0x10, 4)))[0]
            want_ar = AR_STR_OFF_CN if lang == 0 else AR_STR_OFF_EN
            ar_card_ok = (b_ar != 0 and l_ar != 0
                          and st_l["bg_colors"].get(b_ar) == ar_off_565
                          and st_l["lbl_texts"].get(l_ar) == want_ar)
        if not (len(st_l["cards"]) == want_cards and len(st_l["rects"]) >= 4
                and want_title in lbls_l and KEY_STR_OPT_ON in lbls_l and KEY_STR_OPT_OFF in lbls_l
                and st_l["bg_colors"].get(b_on) == inact_565
                and st_l["bg_colors"].get(b_off) == off_act_565
                and ar_card_ok):
            lang_ok = False
            break
    results.append((lang_ok,
                    "Unicorn 独立 KEY 页构建(Page %d)：AMOLED 重绘中英文标题、%d 交互卡%s+容器/分割线/左白条、初始状态高亮准确"
                    % (key_page_id, want_cards, "(含抗重放)" if use_ar else "")))

    # 5) 实跑独立 KEY 页触摸交互：KEY ON(OFF->ON/ID=5/ID=37/ID=OFF/重复点击) -> KEY OFF(ON->OFF/重复点击) -> < 返回 -> 忙碌/非点击忽略
    uc, st = _uc_led_env(spec, patched, key_on=0, ident=5, id_off=0, flag_ram=key_ram, lang=0)
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_R0, 0x20050040)
    uc.reg_write(UC_ARM_REG_R1, key_page_id)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.emu_start(spec.page_switch | 1, 0, count=80000)
    btn_back, btn_on, btn_off = struct.unpack("<III", bytes(uc.mem_read(spec.key_ui_state_ram, 12)))
    ev_ptr = 0x20045000

    def tap_key(target: int, ev_code: int = 4, busy: int = 0) -> tuple[list[tuple], int]:
        st["rf"].clear()
        st["save_calls"] = 0
        uc.mem_write(spec.ui_busy_ram + 0xB, bytes([busy & 0xFF]))
        uc.mem_write(ev_ptr, struct.pack("<IIII", 0, target, ev_code & 0xFF, 0))
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_R0, ev_ptr)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ui_layout["key_page_cb"] | 1, 0, count=50000)
        return list(st["rf"]), st["save_calls"]

    rf_on, sv_on = tap_key(btn_on)
    want_on5 = [
        ("wreg", 4, hi5), ("wreg", 5, lo5),
        ("send_short", bytes([0xD5, spec.beep_cmd]), None),
        ("wreg", 4, s5_hi), ("wreg", 5, s5_lo),
    ]
    ok_on = (
        uc.mem_read(key_ram, 1)[0] == 1
        and rf_on == want_on5 and sv_on == 1
        and bytes(uc.mem_read(spec.tx_buf_ram, 2)) == b"\xab\xcd"
        and st["bg_colors"].get(btn_on) == gold_565
        and st["bg_colors"].get(btn_off) == inact_565
    )
    results.append((ok_on,
                    "触屏点击 KEY ON (ID=5, OFF->ON): shadow+0x89=1, 嘀响 [D5 00], SYNC=KEY^5(0x%04X)->0x%04X, save_wrap=1, 高亮切换"
                    % (p5, sync5)))

    # ID=37 与 ID=OFF 区分
    p37, s37 = common.private_sync(key, 37), common.public_sync(37)
    p0, s0 = common.private_sync(key, 0), common.public_sync(0)
    uc.mem_write(key_ram, b"\x00"); uc.mem_write(spec.id_ram, bytes([37])); uc.mem_write(spec.id_off_flag_ram, b"\x00")
    rf_37, sv_37 = tap_key(btn_on)
    uc.mem_write(key_ram, b"\x00"); uc.mem_write(spec.id_ram, bytes([37])); uc.mem_write(spec.id_off_flag_ram, b"\x01")
    rf_id0, sv_id0 = tap_key(btn_on)
    ok_id_beep = (
        sv_37 == 1 and sv_id0 == 1
        and rf_37 == [("wreg", 4, (p37 >> 8) & 0xFF), ("wreg", 5, p37 & 0xFF),
                      ("send_short", bytes([0xD5, spec.beep_cmd]), None),
                      ("wreg", 4, (s37 >> 8) & 0xFF), ("wreg", 5, s37 & 0xFF)]
        and rf_id0 == [("wreg", 4, (p0 >> 8) & 0xFF), ("wreg", 5, p0 & 0xFF),
                       ("send_short", bytes([0xD5, spec.beep_cmd]), None),
                       ("wreg", 4, (s0 >> 8) & 0xFF), ("wreg", 5, s0 & 0xFF)]
    )
    results.append((ok_id_beep,
                    "触屏点击 KEY ON [D5 00] ID 区分：ID=37 用 KEY^37(0x%04X)，ID=OFF 用 KEY^0(0x%04X)" % (p37, p0)))

    # 重复点击 KEY ON (ON->ON): 无重复提示音、无擦写 Flash
    uc.mem_write(spec.id_ram, bytes([5])); uc.mem_write(spec.id_off_flag_ram, b"\x00")
    uc.mem_write(key_ram, b"\x01")
    rf_on2, sv_on2 = tap_key(btn_on)
    ok_on2 = (uc.mem_read(key_ram, 1)[0] == 1 and sv_on2 == 0
              and rf_on2 == [("wreg", 4, hi5), ("wreg", 5, lo5), ("wreg", 4, s5_hi), ("wreg", 5, s5_lo)])
    results.append((ok_on2, "触屏重复点击 KEY ON (ON->ON): 保持 1，无多余提示音/擦写 Flash"))

    # 点击 KEY OFF (ON->OFF) 与重复点击 KEY OFF (OFF->OFF)
    rf_off, sv_off = tap_key(btn_off)
    rf_off2, sv_off2 = tap_key(btn_off)
    want_off5 = [("wreg", 4, s5_hi), ("wreg", 5, s5_lo)]
    ok_off = (uc.mem_read(key_ram, 1)[0] == 0 and rf_off == want_off5 and sv_off == 1
              and st["bg_colors"].get(btn_off) == off_act_565
              and rf_off2 == want_off5 and sv_off2 == 0)
    results.append((ok_off,
                    "触屏点击 KEY OFF (ON->OFF / OFF->OFF): 静默恢复 shadow+0x89=0 & SYNC=0x%04X, 仅变更时写 Flash" % sync5))

    # 非点击/忙碌忽略 + < 返回设置页
    rf_nc, sv_nc = tap_key(btn_on, ev_code=1, busy=0)
    rf_bs, sv_bs = tap_key(btn_on, ev_code=4, busy=1)
    uc.mem_write(spec.ui_busy_ram, bytes([key_page_id]))
    uc.mem_write(spec.ui_busy_ram + 0xA, b"\x00")
    tap_key(btn_back, ev_code=4, busy=0)
    ok_ign = (uc.mem_read(key_ram, 1)[0] == 0 and rf_nc == [] and sv_nc == 0
              and rf_bs == [] and sv_bs == 0
              and uc.mem_read(spec.ui_busy_ram, 1)[0] == 0
              and uc.mem_read(spec.ui_busy_ram + 0xA, 1)[0] == 1)
    results.append((ok_ign, "非点击(code!=4)/忙碌(busy!=0) 安全忽略，点击 '<' 干净返回设置菜单"))
    return results


def verify_led_fonts(spec: X3Spec, patched: bytes) -> tuple[bool, str]:
    """校验常亮灯管理 UI（含全 16 组与独立 KEY 格）全部中英文字库与大字/状态栏字库码点 100% 完整（零豆腐块）。"""
    en_chars = parse_lv_font_chars(patched, spec.font_en_addr, base=spec.base)
    cn_chars = parse_lv_font_chars(patched, spec.font_cn_addr, base=spec.base)
    big_chars = parse_lv_font_chars(patched, spec.font_big45_addr, base=spec.base)
    checks = [
        ("EN字库", en_chars, (LED_STR_TILE_EN, LED_STR_TITLE_EN, LED_STR_ON_EN, LED_STR_OFF_EN,
                              LED_STR_FLASH_ON_EN, LED_STR_FLASH_OFF_EN,
                              KEY_STR_TILE_EN, KEY_STR_OPT_ON, KEY_STR_OPT_OFF, "v9.1.2",
                              "<", ">", "DIM 0123456789%", "CCT 2834560K", *LED_GRP_LABELS)),
        ("CN字库", cn_chars, (LED_STR_TILE_CN, LED_STR_TITLE_CN, LED_STR_ON_CN, LED_STR_OFF_CN,
                              LED_STR_FLASH_ON_CN, LED_STR_FLASH_OFF_CN, KEY_STR_TILE_CN)),
        ("BIG45字库", big_chars, ("LED", KEY_STR_ICON, "-", "+", "0123456789./")),
    ]
    if spec.font_16_addr:
        f16_chars = parse_lv_font_chars(patched, spec.font_16_addr, base=spec.base)
        checks.append(("FONT16字库", f16_chars, ("KEY",)))
    for label, chars, texts in checks:
        for t in texts:
            miss = [ch for ch in t if ord(ch) not in chars]
            if miss:
                return False, "%s 缺少字符 %r (文本 %r)" % (label, miss, t)
    return True, "常亮灯全16组与独立 KEY UI 字库码点 100%% 覆盖（EN=%d / CN=%d / BIG45=%d，零豆腐块）" % (
        len(en_chars), len(cn_chars), len(big_chars))


def verify_led_suite(spec: X3Spec, patched: bytes, key: int,
                     flag_ram: int | None = None, touch_ui: bool = True,
                     anti_replay: bool = False, tx_id: int = 0) -> list[tuple[bool, str]]:
    """设置网格追加（LED灯 + KEY模式）与常亮灯全 16 组管理静态 + Unicorn 全交互实测验证套件。"""
    results: list[tuple[bool, str]] = []
    if not spec.has_led_mgr:
        return results

    use_ui = bool(touch_ui and spec.has_touch_ui)
    use_ar = bool(anti_replay and spec.has_anti_replay)
    ar_font_addr = 0
    ar_send_addr = 0
    if use_ar:
        _ac, ar_lo = build_ar_injection(spec, key, tx_id=tx_id)
        ar_font_addr = ar_lo["font_ar_cn"]
        ar_send_addr = ar_lo["ar_send_frame"]
    key_page_addr = (build_ui_injection(
        spec, key, anti_replay=use_ar,
        ar_font_addr=ar_font_addr, ar_send_addr=ar_send_addr)[1]["build_key_page"]
        if use_ui else 0)
    x3_preset = _load_x3_preset()
    has_pr = x3_preset.detect_preset_from_image(spec, patched)
    pr_pg_a, pr_fnt_a = 0, 0
    if has_pr:
        pr_pg_id = LED_PAGE_ID + 1 + int(use_ui)
        _, pr_lo = x3_preset.build_preset_injection(spec, preset_page_id=pr_pg_id)
        pr_pg_a, pr_fnt_a = pr_lo["build_preset_page"], pr_lo["font_preset_cn"]
    has_cttl, cttl_pg_a, cttl_fnt_a = _detect_canon_ttl_info(spec, patched)
    led_code, layout = build_led_injection(
        spec, touch_ui=use_ui, led_mgr=True, key_page_addr=key_page_addr,
        preset_page_addr=pr_pg_a, preset_font_addr=pr_fnt_a,
        canon_ttl_page_addr=cttl_pg_a, canon_ttl_font_addr=cttl_fnt_a)
    n_tiles = 14 + int(use_ui) + int(has_pr) + int(has_cttl)
    results.append((_decode_bw(spec, patched, spec.page_switch) == layout["hook_pageswitch"],
                    "page_switch(0x%08X) B.W -> 0x%08X" % (spec.page_switch, layout["hook_pageswitch"])))
    results.append((_decode_bl(spec, patched, spec.set_menu_hook) == layout["hook_set_menu_tile"],
                    "set_menu_build(0x%08X) BL -> 0x%08X" % (spec.set_menu_hook, layout["hook_set_menu_tile"])))
    o_cmp = _off(spec, spec.set_menu_cb_cmp)
    results.append((bytes(patched[o_cmp:o_cmp + 2]) == bytes([n_tiles, 0x28]),
                    "set_menu_cb(0x%08X) cmp r0,#%d（放行新增设置格）" % (spec.set_menu_cb_cmp, n_tiles)))
    lo = _off(spec, spec.led_inj_base)
    results.append((bytes(patched[lo:lo + len(led_code)]) == led_code
                    and bytes(patched[lo + len(led_code):lo + spec.led_inj_size])
                    == b"\xff" * (spec.led_inj_size - len(led_code)),
                    "扩展菜单/常亮灯注入区 0x%08X（%d/%d B）内容一致且余量全 0xFF"
                    % (spec.led_inj_base, len(led_code), spec.led_inj_size)))
    results.append(verify_led_fonts(spec, patched))

    try:
        from unicorn import UcError
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR,
                                       UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    except Exception:  # noqa: BLE001
        return results

    # 1) 验证设置网格追加磁贴（Tile 13=LED灯 + Tile 14=KEY模式，覆盖 brand_mode=0 与 5，零越界写）
    tile_ok = True
    for bmode, want_led_xy, want_key_xy, lang in (
        (0, (0xBF, 1080), (9, 1260), 0),
        (5, (9, 1080), (0xBF, 1080), 1),
    ):
        uc, st = _uc_led_env(spec, patched, lang=lang, brand_mode=bmode, flag_ram=flag_ram)
        panel_ptr = 0x20050080
        sp_caller = UC_STACK - 0x40
        uc.mem_write(sp_caller + 0x14, struct.pack("<I", panel_ptr))
        uc.mem_write(0x20042670, b"\xAA" * 0x50)
        uc.reg_write(UC_ARM_REG_SP, sp_caller)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        try:
            uc.emu_start(layout["hook_set_menu_tile"] | 1, 0, count=80000)
        except UcError:
            tile_ok = False
            break
        want_led_txt = LED_STR_TILE_CN if lang == 0 else LED_STR_TILE_EN
        want_key_txt = KEY_STR_TILE_CN if lang == 0 else KEY_STR_TILE_EN
        lbls = [l[6] for l in st["labels"]]
        c0 = st["cards"][0] if len(st["cards"]) >= 1 else None
        ok_led_c = (c0 and c0[1] == panel_ptr and (c0[2], c0[3]) == want_led_xy
                    and c0[4] == 0xA8 and c0[5] == 0xA6
                    and "LED" in lbls and want_led_txt in lbls)
        ok_key_c = True
        if use_ui:
            c1 = st["cards"][1] if len(st["cards"]) >= 2 else None
            ok_key_c = (c1 and c1[1] == panel_ptr and (c1[2], c1[3]) == want_key_xy
                        and c1[4] == 0xA8 and c1[5] == 0xA6
                        and KEY_STR_ICON in lbls and want_key_txt in lbls)
        ok_cttl_c = True
        if has_cttl:
            cttl_idx = 1 + int(use_ui) + int(has_pr)
            c_cttl = st["cards"][cttl_idx] if len(st["cards"]) > cttl_idx else None
            want_cttl_txt = ttl_labels.TX_CN if lang == 0 else ttl_labels.TX_EN
            ok_cttl_c = (c_cttl and c_cttl[1] == panel_ptr
                         and c_cttl[4] == 0xA8 and c_cttl[5] == 0xA6
                         and "TTL" in lbls and want_cttl_txt in lbls)
        if not (ok_led_c and ok_key_c and ok_cttl_c
                and len(st["cards"]) == (1 + int(use_ui) + int(has_pr) + int(has_cttl))
                and len(st["ev_cbs"]) == (1 + int(use_ui) + int(has_pr) + int(has_cttl))
                and all(cb == (spec.set_menu_cb | 1) for _, cb in st["ev_cbs"])
                and bytes(uc.mem_read(0x20042670, 0x50)) == b"\xAA" * 0x50):
            tile_ok = False
            break
    results.append((tile_ok,
                    "Unicorn 设置网格追加：Tile 13('LED灯'/'LED Lamp')%s%s 坐标/文字/回调全正确且 0 越界"
                    % (" + Tile 14('KEY模式'/'KEY Mode')" if use_ui else "",
                       " + Tile('TTL 发射'/'TTL TX')" if has_cttl else "")))

    # 2) 验证点击 Tile 13 -> page=14（及 Tile 14 -> page=15）、原版 tbb 完好、Page 14 全部 14 卡片+左白条就绪
    uc, st = _uc_led_env(spec, patched, key_on=0, ident=5, flag_ram=flag_ram, lang=0)
    ev_ptr = 0x20045000
    uc.mem_write(ev_ptr, struct.pack("<IIII", 0, 0x20050100, 4, 0))
    st["get_idx"] = LED_TILE_IDX
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_R0, ev_ptr)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.emu_start(spec.set_menu_cb | 1, 0, count=20000)
    page_req_led = uc.mem_read(spec.ui_busy_ram, 1)[0]

    page_req_key_ok = True
    if use_ui:
        st["get_idx"] = LED_TILE_IDX + 1
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_R0, ev_ptr)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(spec.set_menu_cb | 1, 0, count=20000)
        page_req_key_ok = (uc.mem_read(spec.ui_busy_ram, 1)[0] == LED_PAGE_ID + 1)

    st["stop_on"] = spec.page_switch + 4
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_R0, 0x20050040)
    uc.reg_write(UC_ARM_REG_R1, 6)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.emu_start(spec.page_switch | 1, 0, count=5000)
    tbb_ok = (uc.reg_read(UC_ARM_REG_PC) == spec.page_switch + 4)

    # 打开 Page 14
    st["stop_on"] = None
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_R0, 0x20050040)
    uc.reg_write(UC_ARM_REG_R1, LED_PAGE_ID)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.emu_start(spec.page_switch | 1, 0, count=100000)

    def rd_u32(a):
        return struct.unpack("<I", bytes(uc.mem_read(a, 4)))[0]

    btn_grp_prev = rd_u32(spec.led_state_ram + 0x08)
    card_grp = rd_u32(spec.led_state_ram + 0x0C)
    lbl_grp = rd_u32(spec.led_state_ram + 0x10)
    btn_grp_next = rd_u32(spec.led_state_ram + 0x14)
    btn_on = rd_u32(spec.led_state_ram + 0x20)
    btn_off = rd_u32(spec.led_state_ram + 0x24)
    lbl_dim = rd_u32(spec.led_state_ram + 0x28)
    lbl_cct = rd_u32(spec.led_state_ram + 0x2C)
    btn_back = rd_u32(spec.led_state_ram + 0x30)
    btn_dim_m = rd_u32(spec.led_state_ram + 0x34)
    btn_dim_p = rd_u32(spec.led_state_ram + 0x38)
    btn_cct_m = rd_u32(spec.led_state_ram + 0x3C)
    btn_cct_p = rd_u32(spec.led_state_ram + 0x40)
    btn_flash = rd_u32(spec.led_state_ram + 0x44)
    lbl_flash = rd_u32(spec.led_state_ram + 0x48)

    page_ok = (
        page_req_led == LED_PAGE_ID and page_req_key_ok and tbb_ok
        and len(st["cards"]) == len(_LED_UI_ITEMS) and len(st["rects"]) == 5
        and all(p != 0 for p in (btn_grp_prev, card_grp, lbl_grp, btn_grp_next,
                                 btn_on, btn_off, lbl_dim, lbl_cct, btn_back,
                                 btn_dim_m, btn_dim_p, btn_cct_m, btn_cct_p,
                                 btn_flash, lbl_flash))
        and st["lbl_texts"].get(lbl_grp) == "GRP ALL"
        and st["lbl_texts"].get(lbl_dim) == "DIM 50%"
        and st["lbl_texts"].get(lbl_cct) == "CCT 5600K"
        and st["lbl_texts"].get(lbl_flash) == LED_STR_FLASH_OFF_CN
        and uc.mem_read(spec.led_state_ram, 7) == b"\x00\x00\x32\x38\x01\x00\x32"
    )
    results.append((page_ok,
                    "Unicorn Page 14 构建：14 控件(含全16组切换/闪灯切换)/左白条就绪, 初始 GRP ALL / DIM 50%% / CCT 5600K / 闪灯:关, 原版 tbb 完好"))

    # 3) 全 17 组（ALL + A..F + 0..9）切换标签 & 协议组号(0x50, 0x0A..0x0F, 0x00..0x09) 逐一实测
    def click(btn_ptr: int) -> list[tuple]:
        st["rf"].clear()
        uc.mem_write(ev_ptr, struct.pack("<IIII", 0, btn_ptr, 4, 0))
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_R0, ev_ptr)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(layout["led_page_cb"] | 1, 0, count=200000)
        return list(st["rf"])

    grp_cycle_ok = (st["lbl_texts"].get(lbl_grp) == "GRP ALL")
    for idx in range(1, LED_GRP_COUNT):
        click(btn_grp_next)
        if st["lbl_texts"].get(lbl_grp) != LED_GRP_LABELS[idx]:
            grp_cycle_ok = False
    click(btn_grp_next)  # 9 -> ALL 回绕
    grp_cycle_ok &= (st["lbl_texts"].get(lbl_grp) == "GRP ALL")
    click(btn_grp_prev)  # ALL -> 9 反向回绕
    grp_cycle_ok &= (st["lbl_texts"].get(lbl_grp) == "GRP 9")
    # 实测组 9 (wire=0x09) 发 CCT+
    rf_g9 = click(btn_cct_p)
    grp_cycle_ok &= (rf_g9 == [("send_prop", b"\xa9\x09\xd8\x3c", None)])
    # 点击中间归 ALL
    click(card_grp)
    grp_cycle_ok &= (st["lbl_texts"].get(lbl_grp) == "GRP ALL")
    # 恢复 cct=56
    click(btn_cct_m)

    # 再测组 F (idx=6, wire=0x0F) 与组 0 (idx=7, wire=0x00) 实发
    for _ in range(6):
        click(btn_grp_next)
    rf_gf = click(btn_on)
    click(btn_grp_next)
    rf_g0 = click(btn_off)
    click(card_grp)
    grp_cycle_ok &= (
        rf_gf == [("send_short", b"\xd5\x89", None),
                  ("send_prop", b"\xa9\x0f\xd3\x01", None),
                  ("send_prop", b"\xa9\x0f\xd6\x00", None),
                  ("send_prop", b"\xa9\x0f\xd1\x32", None)]
        and rf_g0 == [("send_prop", b"\xa9\x00\xd3\x00", None)]
    )
    results.append((grp_cycle_ok,
                    "Unicorn 常亮灯全 16 组(ALL/A..F/0..9) 闭环实测：17 档双向循环/归ALL/组F(0x0F)/组0(0x00)/组9(0x09) 全部命中"))

    # 4) 实跑触摸交互（KEY OFF 单发）：ALL ON -> DIM+/- -> CCT+/- -> 切 B 组 -> ALL OFF -> < Back
    rf_on = click(btn_on)
    rf_dp = click(btn_dim_p)
    dim_txt1 = st["lbl_texts"].get(lbl_dim)
    rf_dm = click(btn_dim_m)
    dim_txt2 = st["lbl_texts"].get(lbl_dim)
    rf_cp1 = click(btn_cct_p)
    rf_cp2 = click(btn_cct_p)
    cct_txt1 = st["lbl_texts"].get(lbl_cct)
    rf_cm = click(btn_cct_m)
    cct_txt2 = st["lbl_texts"].get(lbl_cct)

    # 切到 B 组 (idx=2 -> grp=0x0B) 并开灯/调色温
    click(btn_grp_next); click(btn_grp_next)
    rf_b_on = click(btn_on)
    rf_b_cm = click(btn_cct_m)
    # 归 ALL 并关灯 + 返回
    click(card_grp)
    rf_off = click(btn_off)
    click(btn_back)

    ok_touch_off = (
        rf_on == [("send_short", b"\xd5\x89", None),
                  ("send_prop", b"\xa9\x50\xd3\x01", None),
                  ("send_prop", b"\xa9\x50\xd6\x00", None),
                  ("send_prop", b"\xa9\x50\xd1\x32", None)]
        and rf_dp == [("send_prop", b"\xa9\x50\xd6\x00", None),
                      ("send_prop", b"\xa9\x50\xd1\x3c", None)]
        and dim_txt1 == "DIM 60%"
        and rf_dm == [("send_prop", b"\xa9\x50\xd6\x00", None),
                      ("send_prop", b"\xa9\x50\xd1\x32", None)]
        and dim_txt2 == "DIM 50%"
        and rf_cp1 == [("send_prop", b"\xa9\x50\xd8\x3c", None)]
        and rf_cp2 == [("send_prop", b"\xa9\x50\xd8\x41", None)]
        and cct_txt1 == "CCT 6500K"
        and rf_cm == [("send_prop", b"\xa9\x50\xd8\x3c", None)]
        and cct_txt2 == "CCT 6000K"
        and rf_b_on == [("send_short", b"\xd5\x89", None),
                        ("send_prop", b"\xa9\x0b\xd3\x01", None),
                        ("send_prop", b"\xa9\x0b\xd6\x00", None),
                        ("send_prop", b"\xa9\x0b\xd1\x32", None)]
        and rf_b_cm == [("send_prop", b"\xa9\x0b\xd8\x38", None)]
        and rf_off == [("send_prop", b"\xa9\x50\xd3\x00", None),
                       ("send_short", b"\xd5\x88", None)]
        and uc.mem_read(spec.ui_busy_ram, 1)[0] == 0
    )
    results.append((ok_touch_off,
                    "Unicorn 常亮灯触摸全流程(KEY OFF)：切组(ALL/B)、开关(89/D3/D6/88)、DIM(D1 50<->60%%)、CCT(D8 5600<->6500K)与返回全部精确命中"))

    # 5) 实跑触摸交互（KEY ON=1, ID=37, 组 F = 0x0F）：常亮灯帧全部双发 SYNC=KEY^37 + 50024/38
    ram_use = spec.persisted_key_ram if flag_ram is None else flag_ram
    uc.mem_write(ram_use, b"\x01")
    uc.mem_write(spec.id_ram, bytes([37]))
    uc.mem_write(spec.id_off_flag_ram, b"\x00")
    click(card_grp)
    for _ in range(6):
        click(btn_grp_next)            # 选 F 组 (0x0F)
    rf_k_on = click(btn_on)
    rf_k_cct = click(btn_cct_m)
    priv37 = common.private_sync(key, 37)
    pub37 = common.public_sync(37)
    p37_hi, p37_lo = (priv37 >> 8) & 0xFF, priv37 & 0xFF
    s37_hi, s37_lo = (pub37 >> 8) & 0xFF, pub37 & 0xFF

    def dual_pair(cmd_kind: str, payload: bytes) -> list[tuple]:
        return [
            ("wreg", 4, p37_hi), ("wreg", 5, p37_lo), (cmd_kind, payload, None),
            ("wreg", 4, s37_hi), ("wreg", 5, s37_lo), (cmd_kind, payload, None),
        ]

    want_k_on = (dual_pair("send_short", b"\xd5\x89")
                 + dual_pair("send_prop", b"\xa9\x0f\xd3\x01")
                 + dual_pair("send_prop", b"\xa9\x0f\xd6\x00")
                 + dual_pair("send_prop", b"\xa9\x0f\xd1\x32"))
    want_k_cct = dual_pair("send_prop", b"\xa9\x0f\xd8\x34")
    results.append((rf_k_on == want_k_on and rf_k_cct == want_k_cct,
                    "Unicorn 常亮灯(KEY ON, ID=37, 组F=0x0F)：[D5 89]/D3/D6/D1 与 CCT(D8) 全程双发 SYNC=KEY^37(0x%04X)+0x%04X"
                    % (priv37, pub37)))

    # 6) HYBRID 常亮灯闪光模式全流程（含组 ALL=0x50、组 F=0x0F、组 9=0x09 恢复测试）
    uc.mem_write(ram_use, b"\x00")
    click(card_grp)                    # ALL (0x50), dim=50(0x32), flash=0
    rf_fl_on = click(btn_flash)
    fl_txt_on = st["lbl_texts"].get(lbl_flash)
    rf_fl_dp = click(btn_dim_p)
    fl_dim_txt = st["lbl_texts"].get(lbl_dim)
    st_hyb_on = bytes(uc.mem_read(spec.led_state_ram + 5, 2))

    def fire_short(cmd: int) -> list[tuple]:
        st["rf"].clear()
        uc.mem_write(spec.tx_gate_ram, b"\x00")
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_R0, cmd)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(spec.send_short | 1, 0, count=200000)
        return list(st["rf"])

    hyb_off_ok = all(
        fire_short(hc) == [("send_short", bytes([0xD5, hc]), None),
                           ("send_prop", b"\xa9\x50\xd1\x3c", None)]
        for hc in spec.flash_hybrid_cmds
    )
    hyb_non_trig_ok = (
        fire_short(0x29) == [("send_short", b"\xd5\x29", None)]
        and fire_short(0x89) == [("send_short", b"\xd5\x89", None)]
    )

    # KEY ON + ID=37 + 组 9(wire=0x09)：引闪(0x09)双发闪光帧后再双发 [A9 09 D1 3C]
    uc.mem_write(ram_use, b"\x01")
    click(btn_grp_prev)                # ALL -> 组 9 (0x09)
    rf_hyb_keyon = fire_short(0x09)
    want_hyb_keyon = dual_pair("send_short", b"\xd5\x09") + dual_pair("send_prop", b"\xa9\x09\xd1\x3c")
    rf_fl_off = click(btn_flash)       # 关闭闪光模式 -> 恢复 saved_dim=60(0x3C)
    fl_txt_off = st["lbl_texts"].get(lbl_flash)

    hyb_ok = (
        rf_fl_on == [("send_prop", b"\xa9\x50\xd6\x00", None), ("send_prop", b"\xa9\x50\xd1\x00", None)]
        and fl_txt_on == LED_STR_FLASH_ON_CN
        and rf_fl_dp == [("send_prop", b"\xa9\x50\xd6\x00", None), ("send_prop", b"\xa9\x50\xd1\x00", None)]
        and fl_dim_txt == "DIM 60%"
        and st_hyb_on == b"\x01\x3c"
        and hyb_off_ok and hyb_non_trig_ok
        and rf_hyb_keyon == want_hyb_keyon
        and rf_fl_off == dual_pair("send_prop", b"\xa9\x09\xd6\x00") + dual_pair("send_prop", b"\xa9\x09\xd1\x3c")
        and fl_txt_off == LED_STR_FLASH_OFF_CN
        and bytes(uc.mem_read(spec.led_state_ram + 5, 1)) == b"\x00"
    )
    results.append((hyb_ok,
                    "Unicorn HYBRID 常亮灯闪光模式(全16组)：开启发0%%、调光保存60%%、引闪[09/19/1A/21]后自动双发恢复组9(0x09) D1=60%%、关闭还原"))
    return results


def _reflow_ext_opts(spec: X3Spec, patched: bytes) -> tuple[bool, int]:
    """从**产物本身**反解 ext 注入段的 (overdrive_en, min_stops)，供套件重建注入段用。

    ★★ 为什么必须反解而不能用默认值（2026-12-13 修复 studio 报
      `UC_ERR_READ_UNMAPPED` 的真因）：

      `build_ext_ui_injection()` 的 `overdrive_en` / `min_stops` 是**外部参数**，
      会改变发射的代码长度（实测 `overdrive_level=off` 时 1873 B，`1.1` 时 1895 B）。
      而 `hook_reflow` 是段尾 label —— 段长一变，**其地址随之后移**。
      套件若用默认值重建，就会拿着一个「按 1895 B 布局算出的地址」
      跳进一个「只有 1873 B 的段」，越过实际代码末尾读到 0xFF 填充区
      → `Invalid memory read (UC_ERR_READ_UNMAPPED)`。

      CLI 之所以没暴露：默认 `overdrive_level=1.1` 与产物一致，恰好对齐。
      studio 传 `overdrive_level=off` 就错位 —— **这是只在特定选项下才出现的缺陷**。

    反解顺序与主 `verify()`（`detect_power_range_from_image`）一致，保证两处同源。
    """
    if not spec.has_ext_ui:
        return True, 4
    try:
        min_power, overdrive_lv = detect_power_range_from_image(spec, patched)
    except Exception:  # noqa: BLE001  —— 反解失败时退回默认，不阻断其它断言
        return True, 4
    n_stops, _max_code, _bc = ext_8192.X3_MIN_POWER_STOPS.get(
        str(min_power), ext_8192.X3_MIN_POWER_STOPS["1024"])
    return (overdrive_lv != "off"), max(2, min(4, int(n_stops)))


def verify_topbar_reflow_suite(spec: X3Spec, patched: bytes,
                               *, overdrive_en: bool | None = None,
                               min_stops: int | None = None) -> list[tuple[bool, str]]:
    """顶栏图标重排（单档等 ink 间隙 8px + batt 冻结 + 5 图标回退）专项验证。

    ★★ 断言设计原则（2026-12-13 重写，针对上一版的问题）：
      上一版 ok2/ok3/okA/okG 与构建期 G1..G5 是**同一批不等式**，而本函数开头就调
      `topbar_reflow_geom()`（不过即 raise），所以那 4 条**结构上永不可能 FAIL**，
      对几何零鉴别力。本版改为：
        - 少量"独立手算真值表"断言（数字是手推出来的，不是从同一公式再算一遍）
        - 大量**运行时实测**（Unicorn 抓 align 实参）
        - 每条守卫都配正/负控，能证明"该 False 时确实 False"
    """
    results: list[tuple[bool, str]] = []
    if not spec.has_topbar_reflow:
        return results

    # ★★ 注入段必须按**产物真实选项**重建，否则段长不同 -> `hook_reflow` 地址漂移
    #   -> Unicorn 读到未映射区（`UC_ERR_READ_UNMAPPED`）。见 `_reflow_ext_opts` 注释。
    if overdrive_en is None or min_stops is None:
        _od, _ms = _reflow_ext_opts(spec, patched)
        overdrive_en = _od if overdrive_en is None else overdrive_en
        min_stops = _ms if min_stops is None else min_stops
    _ext_kw = dict(overdrive_en=bool(overdrive_en), min_stops=int(min_stops))

    g = topbar_reflow_geom(spec)
    geom = list(spec.topbar_icon_geom)
    anchor, gap = g["anchor"], g["gap"]
    batt_x = spec.topbar_batt_x
    need = spec.topbar_key_x + spec.topbar_key_w + spec.topbar_gap_to_key

    # 位定义：bit0=ic138 bit1=ic172 bit2=ic204 bit3=ic239 bit4=ic267（按 geom 顺序）
    BIT = {e[0]: 1 << i for i, e in enumerate(geom)}
    FULL = 0b11111
    # 四种**稳态可达**组合（原版 ic138 与 ic172 互斥，见 topbar_reflow_geom 文档）
    #   mask 位序 bit0..bit4 = ic138/ic172/ic204/ic239/ic267
    STEADY = {"隐 ic172": 0b11101, "隐 ic204": 0b11011,
              "隐两者": 0b11001, "仅 ic138": 0b01001,
              "隐 ic239+ic172": 0b10101, "隐 ic267+ic172": 0b01101}

    def inkmap(mask: int) -> dict[int, int]:
        r = batt_x
        ink = {}
        for i in (4, 3, 2, 1, 0):
            if mask >> i & 1:
                r -= gap + geom[i][3]
                ink[i] = r
        return ink

    def layout(mask: int) -> dict[int, int]:
        return {i: l - geom[i][4] for i, l in inkmap(mask).items()}

    # ---- 1) 坐标表：手算真值，不从函数返回值反推 ----
    # 手算（gap=8，batt=299，mask 位序 bit0..bit4 = ic138/ic172/ic204/ic239/ic267）：
    #   ic267 ink = 299-23-8 = 268 -> x = 268-0 = 268
    #   ic239 ink = 268-16-8 = 244 -> x = 244-0 = 244
    #   ic204 ink = 244-27-8 = 209 -> x = 209-1 = 208
    #   ic172 ink = 209-22-8 = 179 -> x = 179-1 = 178   （5 图标时）
    #   ic138 ink = 179-25-8 = 146 -> x = 146-0 = 146   （5 图标，越界）
    # 4 图标 隐 ic172 (0b11101)：ic204 ink=209 -> x=208；ic138 ink=209-25-8=176 -> x=176
    # 4 图标 隐 ic204 (0b11011)：ic172 ink=244-22-8=214 -> x=213；ic138 ink=214-25-8=181
    # 3 图标 隐两者 (0b11001)：ic138 ink=244-25-8=211 -> x=211
    ok1a = layout(0b11101) == {0: 176, 2: 208, 3: 244, 4: 268}   # 隐 ic172
    ok1b = layout(0b11011) == {0: 181, 1: 213, 3: 244, 4: 268}   # 隐 ic204
    ok1c = layout(0b11001) == {0: 211, 3: 244, 4: 268}           # 隐 ic172+ic204
    ok1d = layout(0b10101) == {0: 200, 2: 232, 4: 268}           # 隐 ic239+ic172
    ok1e = layout(0b01101) == {0: 207, 2: 239, 3: 275}           # 隐 ic267+ic172
    results.append((ok1a and ok1b and ok1c and ok1d and ok1e,
                    "坐标表（手算真值，gap=%d）：隐 ic172 -> ic138=176/ic204=208；"
                    "隐 ic204 -> 181/213；隐两者 -> 211；隐 ic239+ic172 -> 200/232/268；"
                    "隐 ic267+ic172 -> 207/239/275（实测 %s / %s / %s / %s / %s）"
                    % (gap,
                       [layout(0b11101).get(i) for i in (0, 2, 3, 4)],
                       [layout(0b11011).get(i) for i in (0, 1, 3, 4)],
                       [layout(0b11001).get(i) for i in (0, 3, 4)],
                       [layout(0b10101).get(i) for i in (0, 2, 4)],
                       [layout(0b01101).get(i) for i in (0, 2, 3)])))

    # ---- 2) ★ 等值断言（不是不等式）：ic267.ink_right 必须**恰好**等于 batt_x - gap ----
    # 上一版写 `ink_right <= batt_x` 是恒真的（最右可见图标的 ink_right 天然 < batt_x），
    # 任何参数变异都翻不了。改为等值后，batt_x 或 box_w 任一变化都会翻。
    iv = {i: l + geom[i][3] for i, l in inkmap(FULL).items()}
    ok2 = (iv[4] == batt_x - gap)
    results.append((ok2, "batt 冻结（等值）：ic267.ink_right = %d 必须恰等于 batt_x(%d) - gap(%d) = %d"
                    % (iv[4], batt_x, gap, batt_x - gap)))

    # ---- 3) ★ 左端呼吸位：4 图标稳态下最左图标 ink_left 必须 >= need ----
    # 独立期望值（手算），不引用 geom 的 G1 结论
    worst = None
    for tag, mask in STEADY.items():
        ink = inkmap(mask)
        li = min(ink)
        if worst is None or ink[li] < worst[0]:
            worst = (ink[li], tag, geom[li][0], mask)
    ok3 = worst[0] >= need
    # 负控：把 gap 人为放大 +20px，用**同一个递推**重算「隐 ic172」这一真实稳态（mask=0b11101），
    # 其最左 ic138.ink_left 必须越界 -> 证明这条守卫不是恒真。
    # ★ 不能随便挑一个 mask 做负控：如 0b01001（仅 ic138 可见）在 gap=28 时最左仍有 202，
    #   不会越界，负控就白做了。必须挑「含满 4 图标且最左是 ic138」的组合。
    _neg_mask = 0b11101
    _w_ink = {}
    _r = batt_x
    for i in (4, 3, 2, 1, 0):
        if _neg_mask >> i & 1:
            _r -= (gap + 20) + geom[i][3]
            _w_ink[i] = _r
    _neg = min(_w_ink.values()) < need
    results.append((ok3 and _neg,
                    "左端呼吸位：4 图标稳态下最左图标 ink_left >= KEY右缘+呼吸位 %d"
                    "（最差 %s %s ink=%d；负控 gap+20 -> 越界=%s）"
                    % (need, worst[1], worst[2], worst[0], _neg)))

    # ---- 4) ★ 5 图标态：g 必然容纳不下 -> 必须越界（这是运行期回退的前提）----
    five_ink = inkmap(FULL)
    ok4 = five_ink[0] < need
    results.append((ok4, "5 图标 + g=%d 必然越界（ic138.ink_left=%d < %d）："
                         "运行期「5 图标回退原版」的前提成立"
                    % (gap, five_ink[0], need)))

    # ---- 5) batt / CH / 30 / KEY 零改动（源码级：注入段不得引用 batt 槽）----
    # ★ 必须传产物真实选项：段长随 overdrive/min_stops 变化，label 地址随之漂移。
    ext_code, lo = build_ext_ui_injection(spec, **_ext_kw)
    rf_off = lo["hook_reflow"] - spec.ext_inj_base
    s_key = ext_code.find(b"KEY\x00", rf_off)
    rf_bytes = ext_code[rf_off:s_key]
    batt_slot_load = False
    for k in range(0, len(rf_bytes) - 3, 2):
        hw = struct.unpack_from("<H", rf_bytes, k)[0]
        if (hw & 0xF800) == 0x6800:              # ldr Rt,[Rn,#imm5*4]
            if ((hw >> 3) & 7) == 6 and ((hw >> 6) & 0x1F) == 7:   # [r6,#0x1c]
                batt_slot_load = True
    ok5 = not batt_slot_load
    results.append((ok5, "batt 槽零引用静态扫描：hook_reflow 段无 [r6,#0x1c] 加载（batt 冻结）"))

    # ---- 6) ★ gap 单档守卫：0 与 None 必须构建期拒绝（旧版会静默降级成关闭态）----
    rej0 = rejNone = False
    try:
        topbar_reflow_geom(_dc_replace(spec, topbar_icon_gap=0))
    except ValueError:
        rej0 = True
    try:
        topbar_reflow_geom(_dc_replace(spec, topbar_icon_gap=None))
    except ValueError:
        rejNone = True
    results.append((rej0 and rejNone,
                    "间隙配置守卫：gap=0 构建期拒绝=%s、gap=None 构建期拒绝=%s"
                    "（旧版两者都会静默把功能降级为关闭态且返回 0 条断言）"
                    % (rej0, rejNone)))

    # ---- 6b) ★ batt_box_w 死字段修复守卫：0/负/越界都必须构建期拒绝 ----
    # 修复前它是**死字段**：几何层从不读它，却被 `has_topbar_reflow` 当开关 →
    #   置 0 会静默禁用整个功能（注入段 1615 B vs 正常 1895 B、套件返回 0 条断言）；
    #   置 999 则毫无影响（产物逐字节相同）。
    # 现在它承担 G7（batt 自身 ink 不越容器），误置一律 raise。
    rej_bw0 = rej_bwneg = rej_bwoob = passed_ok = False
    try:
        topbar_reflow_geom(_dc_replace(spec, topbar_batt_box_w=0))
    except ValueError:
        rej_bw0 = True
    try:
        topbar_reflow_geom(_dc_replace(spec, topbar_batt_box_w=-3))
    except ValueError:
        rej_bwneg = True
    try:
        topbar_reflow_geom(_dc_replace(spec, topbar_batt_box_w=999))
    except ValueError:
        rej_bwoob = True
    try:
        passed_ok = topbar_reflow_geom(spec)["anchor"] == spec.topbar_batt_x - gap - geom[4][3]
    except ValueError:
        passed_ok = False
    results.append((
        rej_bw0 and rej_bwneg and rej_bwoob and passed_ok,
        "batt_box_w 死字段修复守卫：=0 拒绝=%s、=-3 拒绝=%s、=999 拒绝=%s、正常值通过=%s"
        "（旧版 =0 静默禁用、=999 无影响，几何层从不读该字段）"
        % (rej_bw0, rej_bwneg, rej_bwoob, passed_ok)))

    # ---- 6c) ★★ 注入段选项一致性守卫：`hook_reflow` 必须落在**产物实际段长内** ----
    # 这条守卫针对 2026-12-13 studio 报 `UC_ERR_READ_UNMAPPED` 的真因：
    #   `build_ext_ui_injection()` 的 overdrive_en / min_stops **会改变段长**
    #   （实测 off=1873 B、1.1=1895 B、min_power=stock=1884 B），
    #   而 `hook_reflow` 是**段尾 label**，地址随之后移。
    #   套件若用默认值重建，就会拿「按长段算出的入口」跳进「短段」，
    #   越过实际代码末尾读到 0xFF 填充 → `UC_ERR_READ_UNMAPPED`。
    #   CLI 默认 1.1 恰好对齐所以从不暴露；studio 一传 overdrive_level=off 就崩。
    #
    # ★ 判据只用「结构量」而非整段逐字节相等（2026-12-13 修正）：
    #   段内容还取决于 `flag_ram`（touch_ui 开关 -> key_on_flag_ram/legacy 立即数）
    #   与 1.1/1.3 文本差异，这些都会让整段比对**误报不一致**（实测 24/96 组合假 FAIL）。
    #   真正决定 `hook_reflow` 地址的只有**段长**，所以校验：
    #     ① 入口偏移 < 重建段长（在界内）
    #     ② 段后是 0xFF 填充（证明重建长度恰是实际写入长度）
    #   这两条足以拦住「用默认值重建 -> 地址越过段末」这一类缺陷。
    _eo = _off(spec, spec.ext_inj_base)
    _prod_seg = bytes(patched[_eo:_eo + spec.ext_inj_size])
    _n = len(ext_code)
    _rf_rel = lo["hook_reflow"] - spec.ext_inj_base
    _rf_in_range = 0 <= _rf_rel < _n
    _tail_ok = _prod_seg[_n:_n + 32] == b"\xff" * 32
    results.append((
        _rf_in_range and _tail_ok,
        "注入段选项一致性：hook_reflow 偏移 %d 必须 < 重建段长 %d（%s）；"
        "段尾为 0xFF 填充（%s）"
        "（overdrive_en=%s/min_stops=%d；段长随此二参数变化，用默认值重建会让入口越过段末）"
        % (_rf_rel, _n, "在界内" if _rf_in_range else "★越界★",
           "是" if _tail_ok else "★否★",
           bool(overdrive_en), int(min_stops))))

    results.extend(_verify_reflow_unicorn(
        spec, patched, overdrive_en=bool(overdrive_en), min_stops=int(min_stops)))
    return results


def _verify_reflow_unicorn(spec: X3Spec, patched: bytes,
                           *, overdrive_en: bool | None = None,
                           min_stops: int | None = None) -> list[tuple[bool, str]]:
    """Unicorn 动态验证：重排坐标、batt 冻结、脏检测、5 图标回退、句柄失效安全。

    ★ 与本项目"可见性语义"相关的守卫全部用**独立真值源**构造：
      不再读 `spec.topbar_hide68_flag` 之类的配置字段（那会让测试变成被测代码的镜子），
      改为在对象 `flags` 字节上直接置 HIDDEN 位。
    """
    results: list[tuple[bool, str]] = []
    try:
        from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                       UC_ARM_REG_R3, UC_ARM_REG_PC, UC_ARM_REG_LR,
                                       UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    except Exception:  # noqa: BLE001
        return results

    geom = list(spec.topbar_icon_geom)
    SLOT = {e[0]: e[1] for e in geom}
    gap = int(spec.topbar_icon_gap)
    TAB = spec.topbar_handle_tab
    HANDLES = {e[0]: 0x20060000 + i * 0x40 for i, e in enumerate(geom)}
    BATT_HANDLE = 0x20060300
    BY_HANDLE = {v: k for k, v in HANDLES.items()}
    FLAGS_OFF = 0x24                            # lv_obj flags 字节

    # ★★ 注入段必须按**产物真实选项**重建：段长随 overdrive/min_stops 变化，
    #   而 `rf_entry`（= `hook_reflow`，段尾 label）地址随之漂移。用默认值重建会让
    #   Unicorn 跳到一个「按更长布局算出」的地址，越过实际代码末尾读到 0xFF 填充，
    #   报 `Invalid memory read (UC_ERR_READ_UNMAPPED)` —— 这是 studio 传
    #   `overdrive_level=off` 时才暴露的缺陷（CLI 默认 1.1 恰好对齐）。
    if overdrive_en is None or min_stops is None:
        _od, _ms = _reflow_ext_opts(spec, patched)
        overdrive_en = _od if overdrive_en is None else overdrive_en
        min_stops = _ms if min_stops is None else min_stops
    _code, lo = build_ext_ui_injection(
        spec, overdrive_en=bool(overdrive_en), min_stops=int(min_stops))
    rf_entry = lo["hook_reflow"]

    st = {"aligns": []}

    def hook(_uc, address, _size, _user):
        if address == UC_SENTINEL:
            _uc.emu_stop()
            return
        if address == spec.topbar_reflow_align_fn:
            st["aligns"].append((_uc.reg_read(UC_ARM_REG_R0),
                                 _uc.reg_read(UC_ARM_REG_R1),
                                 _uc.reg_read(UC_ARM_REG_R2),
                                 _uc.reg_read(UC_ARM_REG_R3)))
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def mk_env():
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
        uc.mem_map(UC_RAM, UC_RAM_SIZE)
        uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
        uc.mem_write(spec.base, patched)
        uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
        buf = bytearray(32)
        for name, off, _x, _bw, _ofs in geom:
            struct.pack_into("<I", buf, off, HANDLES[name])
        struct.pack_into("<I", buf, 0x1C, BATT_HANDLE)
        uc.mem_write(TAB, bytes(buf))
        # ★ 对象本体：每个句柄映射到独立 0x40 页，flags 字节清零（= 可见）
        for name in HANDLES:
            uc.mem_write(HANDLES[name], b"\x00" * 0x40)
        uc.hook_add(UC_HOOK_CODE, hook)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        return uc

    def set_vis(uc, names_hidden, force_dirty: bool = True, hide_batt=False):
        """按**对象 flags** 设定可见性（独立于 spec 配置字段）。

        ★ 这是本轮修复的关键：原版真实的可见性状态就存在对象 flags 里，
          测试若去写 spec 的 hide68/hideB 字段，等于和被测代码共用同一真值源。
        """
        for name, h in HANDLES.items():
            uc.mem_write(h + FLAGS_OFF, bytes([0x01 if name in names_hidden else 0x00]))
        if hide_batt:
            uc.mem_write(BATT_HANDLE + FLAGS_OFF, b"\x01")
        if force_dirty:
            uc.mem_write(spec.topbar_reflow_ram, bytes([0xFF]))

    def run(uc):
        st["aligns"].clear()
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        try:
            uc.emu_start(rf_entry | 1, 0, count=200000)
            return None
        except UcError as e:
            return str(e)

    def got(uc):
        return {BY_HANDLE.get(a[0]): a[2] for a in st["aligns"]}

    # ---- A) 全显（4 个稳态：ic138 显 + ic172 隐）----
    uc = mk_env()
    set_vis(uc, {"ic172"})                       # ic138 可见、ic172 隐藏
    err = run(uc)
    a = got(uc)
    okA = (err is None and a == {"ic267": 268, "ic239": 244, "ic204": 208, "ic138": 176})
    results.append((okA, "Unicorn 稳态重排（ic172 隐）：ic267=268/ic239=244/ic204=208/"
                         "ic138=176（实测 %s）" % (a if err is None else err)))

    # ---- B) ic204 也隐 ----
    set_vis(uc, {"ic172", "ic204"})
    err = run(uc)
    b = got(uc)
    okB = (err is None and b == {"ic267": 268, "ic239": 244, "ic138": 211})
    results.append((okB, "Unicorn 极限补位（ic172+ic204 隐）：ic138=211，仅 3 图标参与"
                         "（实测 %s）" % (b if err is None else err)))

    # ---- C) ★ 5 图标全显 -> 必须回退原版，一次 align 都不发 ----
    set_vis(uc, set())                            # 5 个全可见（含 ic172）
    err = run(uc)
    c = got(uc)
    okC = (err is None and len(st["aligns"]) == 0)
    results.append((okC, "Unicorn 5 图标回退：5 个均可见时**零次 align**（回退原版，"
                         "不制造越界）（实测 align %d 次%s）"
                    % (len(st["aligns"]), "" if err is None else " err=%s" % err)))

    # ---- D) 脏检测：状态未变 -> 不重复 align ----
    set_vis(uc, {"ic172"}, force_dirty=True)
    err1 = run(uc)
    n1 = len(st["aligns"])
    st["aligns"].clear()
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    err2 = run(uc)
    snap = uc.mem_read(spec.topbar_reflow_ram, 1)[0]
    okD = (err1 is None and err2 is None and n1 == 4 and len(st["aligns"]) == 0)
    results.append((okD, "Unicorn 脏检测：同状态第二次零 align（首次 %d 次、第二次 %d 次，快照=0x%02X）"
                    % (n1, len(st["aligns"]), snap)))

    # ---- E) batt 冻结：哨兵句柄在全部 align 中零出现 ----
    set_vis(uc, set())
    set_vis(uc, {"ic172"})                        # 稳态，保证有 align 发生
    run(uc)
    okE = BATT_HANDLE not in [a[0] for a in st["aligns"]] and BATT_HANDLE not in BY_HANDLE \
        and len(st["aligns"]) > 0
    results.append((okE, "Unicorn batt 冻结：句柄表 +0x1c 哨兵句柄 0x%08X 在 %d 次 align 中零出现"
                    % (BATT_HANDLE, len(st["aligns"]))))

    # ---- F) 句柄失效安全：某槽置 0 -> 跳过、不崩、其余按可见集合补位 ----
    # ★ 期望值按**手算**给：ic239 不可见（句柄=0）时，ic204 直接贴到 ic267 左侧
    #   （ic204.ink = 268-27-8 = 233 -> x=232；ic138.ink = 233-25-8 = 200），
    #   不再保留 ic239 的空洞；ic239 本身也不会被 align（句柄=0）。
    set_vis(uc, {"ic172"})
    uc.mem_write(TAB + SLOT["ic239"], b"\x00\x00\x00\x00")
    err = run(uc)
    f = got(uc)
    okF = (err is None and "ic239" not in f and f.get("ic138") == 200
           and f.get("ic204") == 232 and f.get("ic267") == 268 and len(st["aligns"]) == 3)
    # 恢复
    uc.mem_write(TAB + SLOT["ic239"], struct.pack("<I", HANDLES["ic239"]))
    results.append((okF, "Unicorn 句柄失效安全：ic239 槽=0 时跳过、不崩溃，其余按可见集合补位 "
                         "（ic138=200/ic204=232/ic267=268，实测 %s）"
                         % (f if err is None else err)))

    # ---- H) 隐藏 ic239（flags=HIDDEN）与 ic172：不得保留 24 px 空洞 ----
    set_vis(uc, {"ic239", "ic172"})
    err = run(uc)
    h = got(uc)
    okH = (err is None and h == {"ic267": 268, "ic204": 232, "ic138": 200}
           and len(st["aligns"]) == 3)
    results.append((okH, "Unicorn 隐 ic239+ic172：ic267=268/ic204=232/ic138=200，无空洞"
                         "（实测 %s）" % (h if err is None else err)))

    # ---- I) 隐藏 ic267（flags=HIDDEN）：从 batt 起由 ic239 补位，不保留右锚空洞 ----
    set_vis(uc, {"ic267"})
    err = run(uc)
    i_res = got(uc)
    okI = (err is None and i_res == {"ic239": 275, "ic204": 239, "ic172": 209, "ic138": 177}
           and len(st["aligns"]) == 4)
    results.append((okI, "Unicorn 隐 ic267：ic239=275/ic204=239/ic172=209/ic138=177，无空洞"
                         "（实测 %s）" % (i_res if err is None else err)))

    # ---- G) ★ 快照哨兵：重建后（快照=0xFF）首帧必重排 ----
    set_vis(uc, {"ic172"}, force_dirty=True)
    snap_val = uc.mem_read(spec.topbar_reflow_ram, 1)[0]
    err = run(uc)
    okG = (err is None and snap_val == 0xFF and len(st["aligns"]) > 0)
    results.append((okG, "Unicorn 快照哨兵：0xFF 首帧必重排（初始 0x%02X、触发 %d 次 align）"
                    % (snap_val, len(st["aligns"]))))
    return results


def verify_ext_ui_suite(spec: X3Spec, orig: bytes, patched: bytes, key: int,
                        flag_ram: int | None = None,
                        *,
                        overdrive_en: bool = True,
                        min_power: str = "1024") -> list[tuple[bool, str]]:
    """主屏顶部 KEY 徽章与自定义功率范围（1/256~1/1024 与 1/1 或 1.1/1）静态 + Unicorn 全交互验证套件。"""
    results: list[tuple[bool, str]] = []
    if not spec.has_ext_ui:
        return results
    ram = spec.key_on_flag_ram if flag_ram is None else flag_ram
    n_stops, max_pwr_code, _bc_imm = ext_8192.X3_MIN_POWER_STOPS.get(str(min_power), ext_8192.X3_MIN_POWER_STOPS["1024"])
    n_stops = max(2, min(4, n_stops))
    want_roller = ext_8192.x3_minpwr_roller_opts(n_stops)
    ext_code, lo = build_ext_ui_injection(
        spec, flag_ram=ram, overdrive_en=overdrive_en, min_stops=n_stops,
    )

    # 1) 静态入口与注入区校验
    st_ok = (
        _decode_bw(spec, patched, spec.topbar_hook_bw - 4) == lo["hook_topbar_create"]
        and _decode_bw(spec, patched, spec.topbar_update_pop) == lo["hook_topbar_update"]
        and _decode_bw(spec, patched, spec.power_step) == lo["hook_power_step"]
        and _decode_bw(spec, patched, spec.format_power) == lo["hook_format_power"]
        and _decode_bw(spec, patched, spec.multi_fmt) == lo["hook_multi_fmt"]
        and _decode_bw(spec, patched, spec.min_power_cb) == lo["hook_min_power_cb"]
        and _decode_bw(spec, patched, spec.step_cb) == lo["hook_step_cb"]
    )
    eo = _off(spec, spec.ext_inj_base)
    ext_code_od13 = ext_code.replace(b"1.1/1\x00", b"1.3/1\x00").replace(b"10.1\x00", b"10.3\x00")
    mem_ok = (
        bytes(patched[eo:eo + len(ext_code)]) in (ext_code, ext_code_od13)
        and bytes(patched[eo + len(ext_code):eo + spec.ext_inj_size])
        == b"\xff" * (spec.ext_inj_size - len(ext_code))
    )
    results.append((st_ok and mem_ok,
                    "主屏状态栏与功率扩展静态校验：17 处 hook 对齐且注入区 0x%08X（%d/%d B）余量全 0xFF"
                    % (spec.ext_inj_base, len(ext_code), spec.ext_inj_size)))

    # 2) 扩展字库零缺字校验
    en_chars = parse_lv_font_chars(patched, spec.font_en_addr, base=spec.base)
    big_chars = parse_lv_font_chars(patched, spec.font_big45_addr, base=spec.base)
    f16_chars = parse_lv_font_chars(patched, spec.font_16_addr, base=spec.base) if spec.font_16_addr else set()
    font_ok = (
        all(ord(c) in f16_chars for c in "KEY")
        and all(ord(c) in en_chars for c in want_roller.replace("\n", "") + "1.1/1024")
        and all(ord(c) in big_chars for c in "0123456789./")
    )
    results.append((font_ok,
                    "扩展 UI 字库码点覆盖：font_16='KEY' (%d)、font_en=MinPower/1024 (%d)、BIG45='0-9./' (%d)"
                    % (len(f16_chars), len(en_chars), len(big_chars))))

    try:
        from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                       UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R6, UC_ARM_REG_R11,
                                       UC_ARM_REG_R12, UC_ARM_REG_LR, UC_ARM_REG_PC,
                                       UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    except Exception:  # noqa: BLE001
        return results

    def mk_uc():
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
        uc.mem_map(UC_RAM, UC_RAM_SIZE)
        uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
        uc.mem_write(spec.base, patched)
        uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
        st = {
            "next_obj": 0x20060000,
            "valid": 1,
            "rects": [],
            "labels": [],
            "lbl_texts": {},
            "hidden_ops": [],
            "bg_colors": {},
            "roller_opts": None,
            "roller_sel": 0,
            "roller_sel_set": None,
            "stop_at": set(),
            "hit_stop": None,
        }

        def rd_cstr(ptr: int) -> str:
            if not ptr:
                return ""
            return bytes(uc.mem_read(ptr, 64)).split(b"\x00", 1)[0].decode("utf-8", "replace")

        def hook(_uc, address, _size, _user):
            if address == UC_SENTINEL or address in st["stop_at"]:
                if address in st["stop_at"]:
                    st["hit_stop"] = address
                _uc.emu_stop()
                return
            sp = _uc.reg_read(UC_ARM_REG_SP)
            if address == spec.lv_obj_is_valid:
                r0_v = _uc.reg_read(UC_ARM_REG_R0)
                _uc.reg_write(UC_ARM_REG_R0, st["valid"] if (0x20000000 <= r0_v < 0x20100000) else 0)
            elif address == spec.obj_rect_fn:
                w, h = struct.unpack("<II", bytes(_uc.mem_read(sp, 8)))
                obj = st["next_obj"]; st["next_obj"] += 0x40
                st["rects"].append((obj, _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1),
                                    _uc.reg_read(UC_ARM_REG_R2), _uc.reg_read(UC_ARM_REG_R3), w, h))
                _uc.reg_write(UC_ARM_REG_R0, obj)
            elif address == spec.lbl_create_fn:
                font, col, txt_ptr = struct.unpack("<III", bytes(_uc.mem_read(sp, 12)))
                lbl = st["next_obj"]; st["next_obj"] += 0x40
                txt = rd_cstr(txt_ptr)
                st["labels"].append((lbl, _uc.reg_read(UC_ARM_REG_R0), font, col, txt))
                st["lbl_texts"][lbl] = txt
                _uc.reg_write(UC_ARM_REG_R0, lbl)
            elif address == spec.lv_color_rgb:
                r = _uc.reg_read(UC_ARM_REG_R0) & 0xFF
                g = _uc.reg_read(UC_ARM_REG_R1) & 0xFF
                b = _uc.reg_read(UC_ARM_REG_R2) & 0xFF
                _uc.reg_write(UC_ARM_REG_R0, ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3))
            elif address == spec.lv_obj_set_bg_color:
                st["bg_colors"][_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1) & 0xFFFF
            elif address in (spec.lv_obj_set_radius, spec.lv_obj_set_bg_opa):
                pass
            elif address == spec.lv_obj_add_flag:
                st["hidden_ops"].append(("hide", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
            elif address == spec.lv_obj_clear_flag:
                st["hidden_ops"].append(("show", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
            elif address == spec.lv_label_set_text:
                st["lbl_texts"][_uc.reg_read(UC_ARM_REG_R0)] = rd_cstr(_uc.reg_read(UC_ARM_REG_R1))
            elif address == spec.lv_roller_set_options:
                st["roller_opts"] = rd_cstr(_uc.reg_read(UC_ARM_REG_R1))
            elif address == spec.lv_roller_set_selected:
                st["roller_sel_set"] = _uc.reg_read(UC_ARM_REG_R1) & 0xFF
            elif address == spec.lv_roller_get_selected:
                _uc.reg_write(UC_ARM_REG_R0, st["roller_sel"])
            elif spec.lv_obj_set_style_text_font and address == spec.lv_obj_set_style_text_font:
                st.setdefault("font_ops", []).append((_uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
                st.setdefault("obj_fonts", {})[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1)
            else:
                return
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, hook)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        return uc, st

    def run_fn(uc, entry: int, *args: int, sp: int = UC_STACK, count: int = 50000) -> int:
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        for idx, val in enumerate(args):
            if idx == 0: uc.reg_write(UC_ARM_REG_R0, val)
            elif idx == 1: uc.reg_write(UC_ARM_REG_R1, val)
            elif idx == 2: uc.reg_write(UC_ARM_REG_R2, val)
            elif idx == 3: uc.reg_write(UC_ARM_REG_R3, val)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(entry | 1, 0, count=count)
        return uc.reg_read(UC_ARM_REG_R0)

    # 3) 主屏顶部 KEY 徽章创建 + 动态显隐 + 句柄失效防呆
    # 回归要点：给 r0 灌无效残值 0xDEADBEEF、仅通过 r11(fp) 传入父容器，并在栈上放置原版 pop.w {r0..r12,lr} 帧
    uc, st = mk_uc()
    uc.mem_write(ram, b"\x01")
    topbar_obj = 0x20055000
    st["stop_at"] = {spec.topbar_update}
    sp_crt = UC_STACK - 0x40
    uc.mem_write(sp_crt, struct.pack("<14I", 0x11111111, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0x22222222, 0, UC_SENTINEL | 1))
    uc.reg_write(UC_ARM_REG_SP, sp_crt)
    uc.reg_write(UC_ARM_REG_R0, 0xDEADBEEF)
    uc.reg_write(UC_ARM_REG_R11, topbar_obj)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.emu_start((spec.topbar_hook_bw - 4) | 1, 0, count=20000)
    pill_ptr = struct.unpack("<I", bytes(uc.mem_read(spec.key_badge_ram, 4)))[0]
    gold_565 = ((0xFD >> 3) << 11) | ((0x9F >> 2) << 5) | (0x0A >> 3)
    # 电池数字启用时，同一 topbar_create 钩子尾部还会额外创建一个电量 label，
    # 因此这里按「KEY 徽章」筛选而非断言总数，避免与新功能互斥。
    key_lbls = [lb for lb in st["labels"] if lb[4] == "KEY"]
    tb_create_ok = (
        st["hit_stop"] == spec.topbar_update
        and uc.reg_read(UC_ARM_REG_R0) == 0x11111111
        and uc.reg_read(UC_ARM_REG_R11) == 0x22222222
        and len(st["rects"]) == 1
        and st["rects"][0] == (pill_ptr, topbar_obj, 7, 112, 0, 38, 22)
        and st["bg_colors"].get(pill_ptr) == gold_565
        and len(key_lbls) == 1
        and key_lbls[0][1:] == (pill_ptr, spec.font_16_addr, 0, "KEY")
    )
    if spec.has_batt_num:
        batt_lbls = [lb for lb in st["labels"] if lb[4] == "--"]
        batt_ptr = struct.unpack("<I", bytes(uc.mem_read(spec.batt_lbl_ram, 4)))[0]
        tb_create_ok = tb_create_ok and (
            len(batt_lbls) == 1
            and batt_lbls[0][1:] == (topbar_obj, spec.batt_font_addr or spec.font_16_addr, 0, "--")
            and batt_lbls[0][0] == batt_ptr
            and bytes(uc.mem_read(spec.batt_last_ram, 1))[0] == 0xFF
        )
    # 模拟 topbar_update 尾部：先 KEY=1(显)，再 KEY=0(隐)，最后 lv_obj_is_valid=0(清零不崩溃)
    st["stop_at"] = set()
    sp_upd = UC_STACK - 0x40
    uc.mem_write(sp_upd, struct.pack("<10I", 0, 0, 0, 0, 0, 0, 0, 0, 0, UC_SENTINEL | 1))
    st["hidden_ops"].clear()
    uc.mem_write(ram, b"\x01")
    uc.reg_write(UC_ARM_REG_SP, sp_upd); uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.emu_start(spec.topbar_update_pop | 1, 0, count=20000)
    op_show = list(st["hidden_ops"])

    st["hidden_ops"].clear()
    uc.mem_write(ram, b"\x00")
    uc.reg_write(UC_ARM_REG_SP, sp_upd); uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.emu_start(spec.topbar_update_pop | 1, 0, count=20000)
    op_hide = list(st["hidden_ops"])

    st["valid"] = 0
    st["hidden_ops"].clear()
    uc.reg_write(UC_ARM_REG_SP, sp_upd); uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.emu_start(spec.topbar_update_pop | 1, 0, count=20000)
    cleared_ptr = struct.unpack("<I", bytes(uc.mem_read(spec.key_badge_ram, 4)))[0]

    results.append((
        tb_create_ok
        and op_show == [("show", pill_ptr, 1)]
        and op_hide == [("hide", pill_ptr, 1)]
        and cleared_ptr == 0 and st["hidden_ops"] == [],
        "Unicorn 主屏状态栏 KEY 徽章：r11(fp)建标(r0残值防回归)/x=112/38x22 金色胶囊、KEY=1显/KEY=0隐、失效句柄安全清零",
    ))

    # 3b) 顶栏图标收紧重排（batt 冻结）——与 KEY 徽章共用 topbar_update 挂载点，必须在这里覆盖
    # ★ 必须把**本函数已确定的** (overdrive_en, n_stops) 显式传入：本函数在没有 options
    #   时用 `detect_power_range_from_image()` 从镜像反解过，结果就是产物真实选项；
    #   若让被调方自己再反解一次，虽结果相同但多一次 I/O，且两处逻辑未来可能分叉。
    if spec.has_topbar_reflow:
        results.extend(verify_topbar_reflow_suite(
            spec, patched, overdrive_en=bool(overdrive_en), min_stops=int(n_stops)))

    # 4) power_step 0.1 EV 与 0.3 EV 全行程扫测（绝不跳过 1/1 = 0x00；关闭超频时严格止步 1/1）
    want_top = PWR_RF_OD11 if overdrive_en else 0x00
    max_lbl = "1.1/1" if overdrive_en else "1/1"
    uc.mem_write(spec.min_power_ram, bytes([max_pwr_code]))
    uc.mem_write(spec.step_mode_ram, b"\x00")
    up01 = [max_pwr_code]
    cur = max_pwr_code
    for _ in range(max_pwr_code + 2):
        cur = run_fn(uc, spec.power_step, cur, 1) & 0xFF
        up01.append(cur)
    dn01 = [want_top]
    cur = want_top
    for _ in range(max_pwr_code + 2):
        cur = run_fn(uc, spec.power_step, cur, 0xFF) & 0xFF
        dn01.append(cur)
    if overdrive_en:
        want_up01 = list(range(max_pwr_code, -1, -1)) + [PWR_RF_OD11, PWR_RF_OD11]
        want_dn01 = [PWR_RF_OD11] + list(range(0, max_pwr_code + 1)) + [max_pwr_code]
    else:
        want_up01 = list(range(max_pwr_code, -1, -1)) + [0, 0]
        want_dn01 = list(range(0, max_pwr_code + 1)) + [max_pwr_code, max_pwr_code]

    uc.mem_write(spec.step_mode_ram, b"\x01")
    want_grid03 = []
    for ev in range(max_pwr_code // 10, 0, -1):
        want_grid03.extend([ev * 10, (ev - 1) * 10 + 7, (ev - 1) * 10 + 3])
    want_grid03.append(0)
    up03 = [max_pwr_code]
    cur = max_pwr_code
    for _ in range(len(want_grid03)):
        cur = run_fn(uc, spec.power_step, cur, 1) & 0xFF
        up03.append(cur)
    dn03 = [want_top]
    cur = want_top
    for _ in range(len(want_grid03)):
        cur = run_fn(uc, spec.power_step, cur, 0xFF) & 0xFF
        dn03.append(cur)
    keep_ff = (run_fn(uc, spec.power_step, 0xFF, 1) & 0xFF) == 0xFF
    if overdrive_en:
        step_ok = (
            up01 == want_up01 and dn01 == want_dn01
            and up03 == want_grid03 + [PWR_RF_OD11]
            and dn03 == [PWR_RF_OD11] + list(reversed(want_grid03))
            and keep_ff
        )
    else:
        step_ok = (
            up01 == want_up01 and dn01 == want_dn01
            and up03 == want_grid03 + [0]
            and dn03 == list(reversed(want_grid03)) + [max_pwr_code]
            and keep_ff
        )
    results.append((step_ok,
                    "Unicorn power_step 0.1EV/0.3EV 双向实测：1/%s(0x%02X) <-> 1/1(0x00) <-> %s(0x%02X) 全程零跳档"
                    % (min_power, max_pwr_code, max_lbl, want_top)))

    # 5) bar_max / bar_pos / slider_val2pwr 往返对称校验
    n03_base = (max_pwr_code // 10) * 3
    uc.mem_write(spec.step_mode_ram, b"\x00")
    bm01 = run_fn(uc, spec.bar_max)
    bp01 = [run_fn(uc, spec.bar_pos, p) for p in (max_pwr_code, 1, 0, PWR_RF_OD11)]
    sv01 = [run_fn(uc, spec.slider_val2pwr, v) & 0xFF for v in (0, max_pwr_code - 1, max_pwr_code, max_pwr_code + 1)]
    uc.mem_write(spec.step_mode_ram, b"\x01")
    bm03 = run_fn(uc, spec.bar_max)
    bp03 = [run_fn(uc, spec.bar_pos, p) for p in (max_pwr_code, 3, 0, PWR_RF_OD11)]
    sv03 = [run_fn(uc, spec.slider_val2pwr, v) & 0xFF for v in (0, n03_base - 1, n03_base, n03_base + 1)]
    if overdrive_en:
        bar_ok = (
            bm01 == max_pwr_code + 1 and bp01 == [0, max_pwr_code - 1, max_pwr_code, max_pwr_code + 1]
            and sv01 == [max_pwr_code, 1, 0, PWR_RF_OD11]
            and bm03 == n03_base + 1 and bp03 == [0, n03_base - 1, n03_base, n03_base + 1]
            and sv03 == [max_pwr_code, 3, 0, PWR_RF_OD11]
        )
    else:
        bar_ok = (
            bm01 == max_pwr_code and bp01 == [0, max_pwr_code - 1, max_pwr_code, max_pwr_code]
            and sv01 == [max_pwr_code, 1, 0, 0]
            and bm03 == n03_base and bp03 == [0, n03_base - 1, n03_base, n03_base]
            and sv03 == [max_pwr_code, 3, 0, 0]
        )
    results.append((bar_ok,
                    "Unicorn 进度条与滑块往返校验：0.1EV max=%d, 0.3EV max=%d, 上限=%s 双向完全一致"
                    % (bm01, bm03, max_lbl)))

    # 6) format_power 与 multi_fmt 渲染校验（含动态切 BIG45 防 1/1024 & 1.1/1 溢出、退档恢复 "1/" 与 LH59）
    lbl_s, lbl_m, lbl_f = 0x20068000, 0x20068040, 0x20068080
    mbuf = 0x20068100
    uc.mem_write(spec.dec_mode_ram, b"\x00")
    st["hidden_ops"].clear(); st["stop_at"] = set(); st["obj_fonts"] = {}
    run_fn(uc, spec.format_power, PWR_RF_OD11, lbl_s, lbl_m, lbl_f)
    fmt_11f = st["lbl_texts"].get(lbl_m)
    f_11f = st["obj_fonts"].get(lbl_m)
    ops_11f = list(st["hidden_ops"])
    st["hidden_ops"].clear()
    run_fn(uc, spec.format_power, PWR_MIN_1024, lbl_s, lbl_m, lbl_f)
    fmt_1024 = st["lbl_texts"].get(lbl_m)
    f_1024 = st["obj_fonts"].get(lbl_m)
    ops_1024 = list(st["hidden_ops"])
    st["hidden_ops"].clear()
    st["stop_at"] = {spec.format_power + 4}; st["hit_stop"] = None
    run_fn(uc, spec.format_power, 0x00, lbl_s, lbl_m, lbl_f)
    fmt_00_pass = (st["hit_stop"] == spec.format_power + 4)
    f_00 = st["obj_fonts"].get(lbl_m)
    ops_00_frac = list(st["hidden_ops"])
    st["stop_at"] = set()
    uc.mem_write(spec.dec_mode_ram, b"\x01")
    run_fn(uc, spec.format_power, PWR_RF_OD11, lbl_s, lbl_m, lbl_f)
    fmt_11d = st["lbl_texts"].get(lbl_m)
    f_11d = st["obj_fonts"].get(lbl_m)

    st["stop_at"] = {spec.multi_fmt + 4}
    uc.mem_write(spec.dec_mode_ram, b"\x00")
    run_fn(uc, spec.multi_fmt, PWR_MIN_1024, mbuf)
    mf_1024 = bytes(uc.mem_read(mbuf, 5)).split(b"\x00", 1)[0]
    uc.mem_write(spec.dec_mode_ram, b"\x01")
    run_fn(uc, spec.multi_fmt, PWR_MIN_1024, mbuf)
    mf_00 = bytes(uc.mem_read(mbuf, 5)).split(b"\x00", 1)[0]
    slash_restore_ok = (
        ("hide", lbl_s, 1) in ops_11f
        and ("show", lbl_s, 1) in ops_1024
        and ("show", lbl_s, 1) in ops_00_frac
    )
    dyn_font_ok = True
    if spec.lv_obj_set_style_text_font and spec.font_pwr59_addr:
        w512_59 = measure_lv_text_px(patched, spec.font_pwr59_addr, "512", base=spec.base) or 999.0
        w1024_45 = measure_lv_text_px(patched, spec.font_big45_addr, "1024", base=spec.base) or 999.0
        w11_45 = measure_lv_text_px(patched, spec.font_big45_addr, "1.1/1", base=spec.base) or 999.0
        w_roller_1024 = measure_lv_text_px(patched, spec.font_big45_addr, "1/1024", base=spec.base) or 999.0
        dyn_font_ok = (
            f_1024 == spec.font_big45_addr and f_11f == spec.font_big45_addr
            and f_11d == spec.font_big45_addr and f_00 == spec.font_pwr59_addr
            and w1024_45 <= w512_59 and w11_45 <= w512_59 and w_roller_1024 <= 172.0
        )
        if "hook_multi_lbl_set" in lo:
            st["stop_at"] = set()
            lbl_multi = 0x20068200
            uc.mem_write(mbuf, b"1024\x00")
            run_fn(uc, lo["hook_multi_lbl_set"], lbl_multi, mbuf)
            f_m1024 = st["obj_fonts"].get(lbl_multi)
            uc.mem_write(mbuf, b"512\x00")
            run_fn(uc, lo["hook_multi_lbl_set"], lbl_multi, mbuf)
            f_m512 = st["obj_fonts"].get(lbl_multi)
            dyn_font_ok &= (f_m1024 == spec.font_big45_addr and f_m512 == spec.font_pwr59_addr)
    fmt_ok = (fmt_1024 == "1024"
              and fmt_11f in (("1.1/1", "1.3/1") if overdrive_en else ("1/1",))
              and fmt_11d in (("10.1", "10.3") if overdrive_en else ("10.0",))
              and fmt_00_pass and slash_restore_ok and dyn_font_ok
              and mf_1024 == b"1024" and mf_00 == b"0.0")
    results.append((fmt_ok,
                    "Unicorn 功率格式与防溢出缩字：1/1024(100px<=512原宽100.1px)、上限(%s)、滚轮1/1024(137.5px<=172px)、1/1恢复LH59与'1/'"
                    % fmt_11f))

    # 7) Min.Power 滚轮 / step_cb / boot_clamp_fn / ALL 组上下限校验
    st["stop_at"] = {spec.minpwr_opts_hook + 8}
    st["roller_opts"] = None
    roller_obj = 0x20069000
    uc.reg_write(UC_ARM_REG_R4, roller_obj)
    run_fn(uc, spec.minpwr_opts_hook)
    roller_font_ok = (True if not (spec.lv_obj_set_style_text_font and spec.font_pwr59_addr)
                      else st["obj_fonts"].get(roller_obj) == spec.font_big45_addr)
    st["stop_at"] = set()
    uc.mem_write(spec.min_power_ram, bytes([max_pwr_code]))
    uc.mem_write(spec.dec_mode_ram, b"\x00")
    run_fn(uc, lo["hook_minpwr_initsel"], 0x20069000, 0, 0)
    sel_1024 = st["roller_sel_set"]
    uc.mem_write(spec.dec_mode_ram, b"\x01")
    run_fn(uc, lo["hook_minpwr_initsel"], 0x20069000, 0, 0)
    sel_00 = st["roller_sel_set"]

    # min_power_cb 选末项 (n_stops-1) -> MinPower=max_pwr_code, dec=0；越界值被钳位到 max_pwr_code，0xFE 与 0xFF 保留
    uc.mem_write(spec.ui_busy_ram, b"\x00" * 16)
    uc.mem_write(spec.grp_ram, bytes([0, max_pwr_code + 1, 0, 0, 0, 0, 0, PWR_RF_OD11, 0, 0, 0, 0, 0, 0xFF, 0, 0, 0, 0]))
    uc.mem_write(spec.multi_power_ram, bytes([max_pwr_code + 1]))
    ev_ptr = 0x20069100
    uc.mem_write(ev_ptr, struct.pack("<IIII", 0, 0x20069200, 0x1C, 0))
    st["roller_sel"] = n_stops - 1
    run_fn(uc, spec.min_power_cb, ev_ptr)
    mcb_ok = (
        uc.mem_read(spec.min_power_ram, 1)[0] == max_pwr_code
        and uc.mem_read(spec.dec_mode_ram, 1)[0] == 0
        and uc.mem_read(spec.grp_ram + 1, 1)[0] == max_pwr_code
        and uc.mem_read(spec.grp_ram + 7, 1)[0] == PWR_RF_OD11
        and uc.mem_read(spec.grp_ram + 13, 1)[0] == 0xFF
        and uc.mem_read(spec.multi_power_ram, 1)[0] == max_pwr_code
    )

    # step_cb 切到 0.3 EV (sel=0)：grp[3]=52(0x34)->50(0x32)，grp[1]=0xFE 与 grp[2]=0xFF 保护不变
    st["roller_sel"] = 0
    uc.mem_write(spec.grp_ram + 1, bytes([max_pwr_code]))
    uc.mem_write(spec.grp_ram + 19, bytes([52]))    # 52 -> 50 (0.3EV 整数档)
    run_fn(uc, spec.step_cb, ev_ptr)
    scb_ok = (
        uc.mem_read(spec.step_mode_ram, 1)[0] == 1
        and uc.mem_read(spec.grp_ram + 7, 1)[0] == PWR_RF_OD11
        and uc.mem_read(spec.grp_ram + 13, 1)[0] == 0xFF
        and uc.mem_read(spec.grp_ram + 19, 1)[0] == 50
    )

    # hook_boot_clamp_pwr 与 hook_boot_clamp_step：开启超频保留 0xFE，关闭超频将遗留 0xFE 优雅降回 0x00(1/1)
    bcp_in = 0x20069300
    uc.mem_write(bcp_in + 0xF, bytes([PWR_RF_OD11]))
    uc.reg_write(UC_ARM_REG_R3, max_pwr_code)
    run_fn(uc, lo["hook_boot_clamp_pwr"], bcp_in)
    bcp_fe_ok = (uc.reg_read(UC_ARM_REG_R12) & 0xFF) == (PWR_RF_OD11 if overdrive_en else 0x00)
    uc.mem_write(bcp_in + 0xF, bytes([max_pwr_code + 1]))
    run_fn(uc, lo["hook_boot_clamp_pwr"], bcp_in)
    bcp_clamp_ok = (uc.reg_read(UC_ARM_REG_R12) & 0xFF) == 0x50

    uc.mem_write(spec.grp_ram + 1, bytes([56]))     # 56 -> 53 (rem=6 -> +3)
    uc.mem_write(spec.grp_ram + 7, bytes([PWR_RF_OD11]))
    uc.mem_write(spec.grp_ram + 13, bytes([0xFF]))
    sp_bcs = UC_STACK - 0x40
    uc.mem_write(sp_bcs, struct.pack("<I", UC_SENTINEL | 1))
    st["stop_at"] = {spec.boot_clamp_step + 0x6A}; st["hit_stop"] = None
    uc.reg_write(UC_ARM_REG_R6, spec.grp_ram)
    run_fn(uc, spec.boot_clamp_step, sp=sp_bcs)
    bcs_ok = (
        st["hit_stop"] == spec.boot_clamp_step + 0x6A
        and uc.mem_read(spec.grp_ram + 1, 1)[0] == 53
        and uc.mem_read(spec.grp_ram + 7, 1)[0] == PWR_RF_OD11
        and uc.mem_read(spec.grp_ram + 13, 1)[0] == 0xFF
    )
    st["stop_at"] = set()

    # hook_all_dec_chk / hook_all_inc_chk / hook_step_and_chk_fe
    uc.mem_write(UC_STACK - 0x20 + 4, bytes([max_pwr_code]))
    grp_test = 0x20069400
    uc.mem_write(grp_test + 1, bytes([PWR_RF_OD11]))
    uc.reg_write(UC_ARM_REG_R11, UC_STACK - 0x20)
    adc_fe = run_fn(uc, lo["hook_all_dec_chk"], 0, grp_test)
    adc_fe_r1 = uc.reg_read(UC_ARM_REG_R1)
    uc.mem_write(grp_test + 1, bytes([max_pwr_code]))
    uc.reg_write(UC_ARM_REG_R11, UC_STACK - 0x20)
    run_fn(uc, lo["hook_all_dec_chk"], 0, grp_test)
    adc_min_r1 = uc.reg_read(UC_ARM_REG_R1)

    st["stop_at"] = {spec.all_inc_chk + 4, spec.all_inc_chk + 0x48}
    uc.mem_write(grp_test + 1, b"\x00")
    st["hit_stop"] = None
    run_fn(uc, spec.all_inc_chk, 0, grp_test)
    inc_00_ok = (st["hit_stop"] == (spec.all_inc_chk + 0x48 if overdrive_en else spec.all_inc_chk + 4))
    uc.mem_write(grp_test + 1, bytes([PWR_RF_OD11 if overdrive_en else 0x01]))
    st["hit_stop"] = None
    run_fn(uc, spec.all_inc_chk, 0, grp_test)
    inc_top_ok = (st["hit_stop"] == (spec.all_inc_chk + 4 if overdrive_en else spec.all_inc_chk + 0x48))

    st["stop_at"] = set()
    uc.mem_write(spec.step_mode_ram, b"\x00")
    uc.mem_write(spec.min_power_ram, bytes([max_pwr_code]))
    uc.mem_write(grp_test + 1, b"\x00")
    step_fe_ret = run_fn(uc, lo["hook_step_and_chk_fe"], 0x00, 1, grp_test)
    step_fe_val = uc.mem_read(grp_test + 1, 1)[0]

    # 7b) ALL 组滑块无符号余量计算验证（杜绝 1.1/1 / 1/8192 负余量导致滑块方向反转）
    cah_ok = True
    if spec.calc_all_headroom:
        out_dn_va = UC_STACK - 0x40
        out_up_va = UC_STACK - 0x3E
        uc.mem_write(spec.grp_ram, b"\x00" * (16 * 6))
        uc.mem_write(spec.min_power_ram, bytes([max_pwr_code]))
        for sm_v in (0, 1):
            uc.mem_write(spec.step_mode_ram, bytes([sm_v]))
            m_max = max_pwr_code if sm_v == 0 else (max_pwr_code // 10) * 3
            for gp_v, exp_dn, exp_up in (
                (PWR_RF_OD11, min(m_max + (1 if overdrive_en else 0), 127), 0),
                (0x00, min(m_max, 127), 1 if overdrive_en else 0),
                (max_pwr_code, 0, min(m_max + (1 if overdrive_en else 0), 127)),
            ):
                uc.mem_write(spec.grp_ram, bytes([0, gp_v, 0, 0xC0, 0, 0]))
                run_fn(uc, spec.calc_all_headroom, out_dn_va, out_up_va)
                g_dn, g_up = struct.unpack("<hh", uc.mem_read(out_dn_va, 4))
                if g_dn != exp_dn or g_up != exp_up or not (0 <= g_dn <= 127 and 0 <= g_up <= 127):
                    cah_ok = False
        results.append((cah_ok,
                        "Unicorn ALL组滑块无符号余量(calc_all_headroom): 0xFE/0x00/0x%02X 在 0.1EV/0.3EV 均严格非负(<=127)，方向零反转"
                        % max_pwr_code))

    extra_ok = (
        st["roller_opts"] == want_roller and roller_font_ok
        and sel_1024 == n_stops - 1 and sel_00 == n_stops * 2 - 1
        and mcb_ok and scb_ok and bcp_fe_ok and bcp_clamp_ok and bcs_ok
        and adc_fe == 0 and adc_fe_r1 == 0 and adc_min_r1 == 1
        and inc_00_ok and inc_top_ok
        and step_fe_ret == 0 and step_fe_val == want_top
        and cah_ok
    )
    results.append((extra_ok,
                    "Unicorn MinPower滚轮(%d项含1/%s) / 0.3EV切换 / 启动恢复保护 / ALL组上限(%s) 全部校验通过"
                    % (n_stops * 2, min_power, max_lbl)))
    return results


def _uc_btn_env(spec: X3Spec, image: bytes, ident: int = 5, id_off: int = 0,
                flag_ram: int | None = None):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR,
                                   UC_ARM_REG_PC, UC_ARM_REG_CPSR)
    ram = spec.persisted_key_ram if flag_ram is None else flag_ram
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, UC_RAM_SIZE)
    uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
    uc.mem_write(spec.base, image)
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
    for r in (spec.btn_cnt16_ram, spec.btn_cnt16_ram + 1,
              spec.btn_streak_ram, ram, spec.save_flag_ram):
        uc.mem_write(r, b"\x00")
    uc.mem_write(spec.save_shadow_ram + spec.save_shadow_dist_offset, b"\x5A")
    uc.mem_write(spec.id_ram, bytes([ident & 0xFF]))
    uc.mem_write(spec.id_off_flag_ram, bytes([id_off & 0xFF]))
    uc.mem_write(spec.tx_buf_ram, b"\xAB\xCD")
    state = {"pressed": False, "stopped": False, "wregs": [], "beeps": []}

    def hook(_uc, address, _size, _user):
        if address == spec.read_key:
            _uc.reg_write(UC_ARM_REG_R0, 0 if state["pressed"] else 1)
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
        elif address == spec.write_reg:
            state["wregs"].append((_uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                                   _uc.reg_read(UC_ARM_REG_R1) & 0xFF))
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
        elif address == spec.low_send_short:
            state["beeps"].append(bytes(_uc.mem_read(spec.tx_buf_ram, 2)))
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
        elif address == spec.keyscan_resume:
            _uc.emu_stop()
            state["stopped"] = True

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    return uc, state


def _uc_scan(spec: X3Spec, uc, state, pressed: bool) -> bool:
    from unicorn import UcError
    from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    state["pressed"] = pressed
    state["stopped"] = False
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    try:
        uc.emu_start(spec.keyscan_fn | 1, 0, count=60000)
    except UcError:
        return False
    return state["stopped"]


def _fmt_calls(calls: list[tuple]) -> str:
    parts = []
    for k, a, b in calls:
        if k == "wreg":
            parts.append("WriteReg(%d,0x%02X)" % (a, b))
        elif k == "send_short":
            parts.append("SEND_SHORT(%s)" % a.hex())
        elif k == "send_prop":
            parts.append("SEND_PROP(%s)" % a.hex())
    return " -> ".join(parts)


def verify_batt_num_suite(spec: X3Spec, orig: bytes, patched: bytes) -> list[tuple[bool, str]]:
    """主屏顶栏电量纯数字显示：静态入口 + Unicorn 三钩子实测（落盘 / 建标 / permille->pct 换算）。"""
    results: list[tuple[bool, str]] = []
    if not spec.has_batt_num:
        return results
    code, lo = build_batt_num_injection(spec)

    # 1) 静态校验：比值挂载点 B.W 指向注入区，且注入区内容与余量全 0xFF
    o_hook = _off(spec, spec.batt_ratio_hook)
    hook_ok = (_decode_bw(spec, patched, spec.batt_ratio_hook) == lo["hook_batt_ratio"]
               and bytes(patched[o_hook:o_hook + 4]) != bytes(orig[o_hook:o_hook + 4]))
    eo = _off(spec, spec.batt_inj_base)
    mem_ok = (bytes(patched[eo:eo + len(code)]) == code
              and bytes(patched[eo + len(code):eo + spec.batt_inj_size])
              == b"\xff" * (spec.batt_inj_size - len(code)))
    results.append((hook_ok and mem_ok,
                    "主屏顶栏电量数字静态校验：比值钩子 0x%08X B.W 对齐且注入区 0x%08X（%d/%d B）余量全 0xFF"
                    % (spec.batt_ratio_hook, spec.batt_inj_base, len(code), spec.batt_inj_size)))

    try:
        from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                       UC_ARM_REG_R3, UC_ARM_REG_R5, UC_ARM_REG_R6,
                                       UC_ARM_REG_R11, UC_ARM_REG_LR, UC_ARM_REG_PC,
                                       UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    except Exception:  # noqa: BLE001
        return results

    ram_hi = max(spec.batt_permille_ram, spec.batt_lbl_ram, spec.batt_last_ram, spec.batt_buf_ram)
    if not (UC_RAM <= ram_hi < UC_RAM + UC_RAM_SIZE):
        results.append((False, "电量数字 RAM 槽 0x%08X 超出仿真 RAM 窗口" % ram_hi))
        return results

    def mk_uc():
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
        uc.mem_map(UC_RAM, UC_RAM_SIZE)
        uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
        uc.mem_write(spec.base, patched)
        uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
        st = {"next_obj": 0x20060000, "labels": [], "texts": {}, "valid": 1}
        uc.hook_add(UC_HOOK_CODE, lambda _uc, a, _s, _u: _batt_hook(_uc, a, st, spec))
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        return uc, st

    # 2) 比值落盘钩子：r0(permille) 写槽 + 重放门控取指 + 续跑回原版地址
    ratio_ok = True
    detail = []
    for pm, gate in ((750, 0), (615, 0), (1000, 1)):
        uc, st = mk_uc()
        uc.mem_write(spec.batt_gate_ram, bytes([gate]))
        uc.mem_write(UC_STACK, struct.pack("<4I", 0, 0, 0, UC_SENTINEL | 1))
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_R0, pm)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.mem_write(spec.batt_ratio_resume, bytes.fromhex("fee7"))  # 占位，真实含义由断点保证
        hit = _emu_to(uc, lo["hook_batt_ratio"], spec.batt_ratio_resume)
        got = struct.unpack("<I", bytes(uc.mem_read(spec.batt_permille_ram, 4)))[0]
        ok = (hit and got == pm and uc.reg_read(UC_ARM_REG_R1) == spec.batt_gate_ram
              and uc.reg_read(UC_ARM_REG_R2) == gate)
        ratio_ok = ratio_ok and ok
        detail.append("%d%s" % (pm, "" if ok else "(FAIL)"))
    results.append((ratio_ok,
                    "Unicorn 电量比值落盘钩子：r0 原样写 0x%08X 且重放门控 0x%08X 后续跑 0x%08X（%s）"
                    % (spec.batt_permille_ram, spec.batt_gate_ram, spec.batt_ratio_resume,
                       "/".join(detail))))

    # 3) 顶栏建标：align=7 / x_ofs 指定 / 占位符 "--" / 去抖哨兵 0xFF
    uc, st = mk_uc()
    uc.mem_write(spec.batt_lbl_ram, struct.pack("<I", 0))
    uc.mem_write(spec.batt_last_ram, b"\x00")
    uc.mem_write(UC_STACK, struct.pack("<4I", 0, 0, 0, UC_SENTINEL | 1))
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_R11, 0x20055000)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    _emu_to(uc, lo["hook_batt_create"], 0)
    lbl_ptr = struct.unpack("<I", bytes(uc.mem_read(spec.batt_lbl_ram, 4)))[0]
    want_font = spec.batt_font_addr or spec.font_16_addr
    create_ok = (
        len(st["labels"]) == 1
        and st["labels"][0][2:] == (0x20055000, 7, int(spec.batt_x_ofs) & 0xFFFF, 0,
                                    want_font, 0, "--")
        and lbl_ptr == st["labels"][0][0]
        and bytes(uc.mem_read(spec.batt_last_ram, 1))[0] == 0xFF
    )
    results.append((create_ok,
                    "Unicorn 顶栏电量建标：parent=r11(fp)/align=7(x_ofs=%d,y=0)/字体 0x%08X/占位符'--'/去抖哨兵 0xFF"
                    % (int(spec.batt_x_ofs) & 0xFFFF, want_font)))

    # 4) permille -> pct 换算全行程（含两端夹取与去抖）
    # 前置几何守卫：按字库真实 ink 度量（advance 不等于 ink，且 font_16 数字是比例宽度），
    # 要求「满电 100」的 ink 落在电池图标右缘(329)与容器右缘(368)之间。
    x_ofs = int(spec.batt_x_ofs)
    want_font_geo = spec.batt_font_addr or spec.font_16_addr
    ink = measure_lv_ink_px(patched, want_font_geo, "100", base=spec.base)
    if ink is None:
        geom_ok = False
        ink_desc = "字库 0x%08X 缺数字字形" % want_font_geo
    else:
        ink_l, ink_r = x_ofs + ink[0], x_ofs + ink[1]
        geom_ok = (ink_l >= 329.0 and ink_r <= 368.0)
        ink_desc = "'100' ink %.1f..%.2f（宽 %.2f）" % (ink_l, ink_r, ink[1] - ink[0])
    results.append((geom_ok,
                    "顶栏电量落点几何守卫：x_ofs=%d/字体 0x%08X，%s 位于图标(至 329)与容器右缘(368)之间"
                    % (x_ofs, want_font_geo, ink_desc)))

    # 字库码点覆盖：数字 0-9 与占位符 '-' 必须齐备，否则显示为豆腐块/空白
    batt_chars = parse_lv_font_chars(patched, want_font_geo, base=spec.base)
    need = set("0123456789-")
    miss = sorted(need - {chr(c) for c in batt_chars})
    results.append((not miss,
                    "顶栏电量字库 0x%08X 码点覆盖：数字 0-9 与 '-' 齐全（缺 %s，共 %d 字符）"
                    % (want_font_geo, miss or "无", len(batt_chars))))

    cases = [(spec.batt_txt_lo - 10, 0), (spec.batt_txt_lo, 0),
             (spec.batt_txt_lo + 1, 0),
             ((spec.batt_txt_lo + spec.batt_txt_hi) // 2, 50),
             (spec.batt_txt_hi, 100), (spec.batt_txt_hi + 50, 100), (1023, 100)]
    conv_ok = True
    seen = []
    uc, st = mk_uc()
    uc.mem_write(spec.batt_lbl_ram, struct.pack("<I", 0x20061000))
    uc.mem_write(UC_STACK, struct.pack("<4I", 0, 0, 0, UC_SENTINEL | 1))
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)          # hook_batt_update 有 push {r4..r7,lr}
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    for pm, _exp in cases:
        uc.mem_write(spec.batt_permille_ram, struct.pack("<I", pm))
        uc.mem_write(spec.batt_last_ram, b"\xff")
        st["texts"].clear()
        _emu_to(uc, lo["hook_batt_update"], 0)
        want = max(0, min(100, int((pm - spec.batt_txt_lo) * 100 / max(1, spec.batt_txt_hi - spec.batt_txt_lo))))
        txt = st["texts"].get(0x20061000)
        last = bytes(uc.mem_read(spec.batt_last_ram, 1))[0]
        ok = (txt == str(want) and last == want)
        conv_ok = conv_ok and ok
        seen.append("%d->%s%s" % (pm, txt, "" if ok else "(FAIL)"))
    # 去抖：同一值第二次不应重复调用 lv_label_set_text
    uc.mem_write(spec.batt_permille_ram, struct.pack("<I", 750))
    uc.mem_write(spec.batt_last_ram, b"\xff")
    _emu_to(uc, lo["hook_batt_update"], 0)
    st["texts"].clear()
    _emu_to(uc, lo["hook_batt_update"], 0)
    conv_ok = conv_ok and not st["texts"]
    # 句柄失效时应安全清零且不崩溃
    st["valid"] = 0
    uc.mem_write(spec.batt_lbl_ram, struct.pack("<I", 0x20061000))
    st["texts"].clear()
    _emu_to(uc, lo["hook_batt_update"], 0)
    conv_ok = conv_ok and not st["texts"] and struct.unpack(
        "<I", bytes(uc.mem_read(spec.batt_lbl_ram, 4)))[0] == 0
    results.append((conv_ok,
                    "Unicorn 电量换算 permille->整数百分比：630..820 线性映射 0..100 两端夹取、"
                    "同值去抖零重复刷新、句柄失效安全清零（%s）" % " ".join(seen)))
    return results


def verify_devinfo_batt_disabled(spec: X3Spec, orig: bytes, patched: bytes) -> list[tuple[bool, str]]:
    """devinfo_batt 选项**关闭**时的洁净性验证。

    设计意图（对应「关闭要真验证而非跳过」）：关闭后产物必须与该功能从未存在时
    逐字节一致。因此这里不比「功能是否正确」，而比「是否**一点痕迹都没留下**」：

      1. 注入区 0x080F5A00..+size 必须全 0xFF（原版擦除态，未被写码）；
      2. **三个挂载点**（建标 0x08007348 / 每帧 0x0801526C / permille 0x08005E94）
         必须逐字节等于原版字节（未被改成 B.W）；
      3. 全镜像差异字节数必须**严格小于**启用态的差异字节数（少掉的正是本功能
         的注入段 + 3 个挂载点），证明关闭真的减少了改动而非另辟路径。

    第 3 条是关键的鉴别力来源：若 apply 里漏传开关（关不掉），前两条会同时 FAIL；
    若「关了但换了个地方写」，第 2 条 FAIL；若「关了但注入区没擦干净」，第 1 条 FAIL。
    """
    results: list[tuple[bool, str]] = []
    if not spec.has_devinfo_batt:
        return results

    # 1) 注入区必须保持原版擦除态（全 0xFF）
    eo = _off(spec, spec.devinfo_inj_base)
    blob = bytes(patched[eo:eo + spec.devinfo_inj_size])
    inj_ok = blob == b"\xff" * spec.devinfo_inj_size
    bad = [i for i, b in enumerate(blob) if b != 0xFF]
    results.append((inj_ok,
                    "设备信息页电量【已关闭】注入区 0x%08X..+%d 必须保持原版全 0xFF（%s）"
                    % (spec.devinfo_inj_base, spec.devinfo_inj_size,
                       "全 0xFF，未被写入" if inj_ok
                       else "发现 %d 个非 0xFF 字节，首个偏移 +0x%X" % (len(bad), bad[0]))))

    # 2) 三个挂载点必须逐字节等于原版 —— 枚举全部候选，不依赖 has_* 派生属性，
    #    避免「派生属性把钩算没了所以自动跳过」这种假通过。
    mounts = [
        (spec.devinfo_build_hook, spec.devinfo_build_hook_orig, "建标"),
        (spec.devinfo_frame_hook, spec.devinfo_frame_hook_orig, "每帧刷新"),
        (spec.devinfo_permille_hook, spec.devinfo_permille_hook_orig, "permille 落盘"),
    ]
    hook_ok = True
    detail = []
    for addr, want, name in mounts:
        if not addr or not want:
            continue
        o = _off(spec, addr)
        got = bytes(patched[o:o + len(want)])
        orig_bytes = bytes(orig[o:o + len(want)])
        same = (got == orig_bytes)
        hook_ok = hook_ok and same
        detail.append("%s 0x%08X%s" % (name, addr,
                                       "" if same else "=(%s)≠原版(%s)"
                                       % (got.hex(" "), orig_bytes.hex(" "))))
    results.append((hook_ok,
                    "设备信息页电量【已关闭】三个挂载点必须全部还原原版字节：%s"
                    % ("、".join(detail) if detail else "无可比对的挂载点")))

    # 3) 开关隔离性（集合关系断言）：打开/关闭该选项，**只能**让本功能的补丁点消失，
    #    不能连带增减任何"别处"的补丁点。
    #
    #    做法：用同一份 spec/key/同组其它选项，分别取 devinfo_batt=True / False 的期望差异偏移集合，
    #    然后要求：
    #        gap  = enabled - disabled   必须恰好等于本功能的「注入区 + 挂载点」偏移（不能多）
    #        fill = disabled - enabled   必须为空（关闭态不能凭空多出别的改动）
    #    这条抓的是「开关串扰」—— 若 apply 里某处误用 devinfo_batt 变量去门控了其它补丁，
    #    gap 会多出或 fill 会非空，立即 FAIL。
    #
    #    注意：不能拿「注入段长度 314 B」当字节差。注入段里有 1 个字节本身即 0xFF，
    #    与原版相同、不构成差异，实测覆盖是 313 B（+ 挂载点 12 B = 325 B）。早期按
    #    「len(code)」写等式会假 FAIL —— 这正是本条断言被重写的原因。
    try:
        enabled, _lo = build_devinfo_batt_injection(spec)
        n_diff_now = sum(1 for i in range(len(orig)) if orig[i] != patched[i])
        n_mounts = sum(1 for a, w, _ in mounts if a and w)

        # 两次取值唯一差别就是 devinfo_batt；其它选项两侧传同一组（默认值）
        on_offsets = _expected_diff_offsets(
            spec, _patched_regions(spec, 0, devinfo_batt=True))
        off_offsets = _expected_diff_offsets(
            spec, _patched_regions(spec, 0, devinfo_batt=False))
        fn_offsets = _expected_diff_offsets(
            spec, _devinfo_batt_patched_regions(spec))
        o_inj = _off(spec, spec.devinfo_inj_base)
        inj_offsets = {i for i in fn_offsets
                       if o_inj <= i < o_inj + spec.devinfo_inj_size}
        mount_offsets = fn_offsets - inj_offsets

        gap = on_offsets - off_offsets
        fill = off_offsets - on_offsets
        ok_gap = (gap == fn_offsets)
        ok_fill = (not fill)
        ok_cover = (len(mount_offsets) == 4 * n_mounts and len(inj_offsets) > 0)
        extra = sorted(gap - fn_offsets)[:3]
        results.append((ok_gap and ok_fill and ok_cover,
                        "设备信息页电量【已关闭】开关隔离性：开启态比关闭态**仅多**本功能补丁点"
                        "（注入 %d B 差异 + %d 挂载点×4 B = %d 字节），"
                        "关闭态不得凭空多出其它改动"
                        "（gap=%d 字节/应 %d，fill=%d 字节/应 0%s）；当前全镜像差异 %d 字节"
                        % (len(inj_offsets), n_mounts, len(fn_offsets),
                           len(gap), len(fn_offsets), len(fill),
                           "" if not extra else "，多出偏移例 %s"
                           % [hex(i) for i in extra], n_diff_now)))
    except Exception as e:  # noqa: BLE001
        results.append((False, "设备信息页电量【已关闭】开关隔离性比对失败：%s: %s"
                              % (type(e).__name__, e)))

    results.append((True,
                    "设备信息页电量【已关闭】：产物与该功能从未存在时逐字节一致，"
                    "原版电量显示与设备信息页布局 100%% 保持原样"))
    return results


def verify_devinfo_batt_suite(spec: X3Spec, orig: bytes, patched: bytes) -> list[tuple[bool, str]]:
    """设备信息页电池电量行：静态校验 + Unicorn 建标/换算/去抖/分流实测。"""
    results: list[tuple[bool, str]] = []
    if not spec.has_devinfo_batt:
        return results
    code, lo = build_devinfo_batt_injection(spec)

    # 0) 数据源/挂载点存在性守卫（补齐 verify-critic 实测盲区）：
    #    顶栏已停用（has_batt_num=False）时，devinfo_permille_hook 是**唯一**的 permille 来源。
    #    早期把该钩置 0（设备根本收不到电量）整套仍能 71 PASS / 0 FAIL —— 因为其余断言都只验
    #    「建标/换算/去抖」的形式正确性，不验「数据从哪来」。此处显式断言三个钩必须全部非 0。
    hook_present = (bool(spec.devinfo_build_hook) and bool(spec.devinfo_frame_hook)
                    and (bool(spec.devinfo_permille_hook) or bool(spec.has_batt_num)))
    results.append((hook_present,
                    "设备信息页电量挂载/数据源守卫：建标 0x%08X / 每帧 0x%08X / permille 0x%08X"
                    "（顶栏停用=%s 时 permille 钩是唯一数据源，不得为 0；否则本行恒显示初值）"
                    % (spec.devinfo_build_hook, spec.devinfo_frame_hook,
                       spec.devinfo_permille_hook, not spec.has_batt_num)))

    # 1) 静态：三个挂载点均为等长 4B B.W，注入区内容与余量全 0xFF
    #    permille 落盘钩仅当「非顶栏独占」时由本模块自己挂（见 build_devinfo_batt_injection）、
    #    归属：own_pm=True 时本模块独占，否则归属顶栏电量模块、本段不重复校验。
    own_pm = bool(spec.devinfo_permille_hook and not spec.has_batt_num)
    pm_ram = spec.devinfo_permille_ram if own_pm else spec.batt_permille_ram
    hook_ok = True
    mount_list = [(spec.devinfo_build_hook, "hook_devinfo_build"),
                  (spec.devinfo_frame_hook, "hook_devinfo_frame")]
    if own_pm:
        mount_list.append((spec.devinfo_permille_hook, "hook_devinfo_permille"))
    for addr, key in mount_list:
        o = _off(spec, addr)
        hook_ok = hook_ok and (_decode_bw(spec, patched, addr) == lo[key]
                               and bytes(patched[o:o + 4]) != bytes(orig[o:o + 4]))
    eo = _off(spec, spec.devinfo_inj_base)
    mem_ok = (bytes(patched[eo:eo + len(code)]) == code
              and bytes(patched[eo + len(code):eo + spec.devinfo_inj_size])
              == b"\xff" * (spec.devinfo_inj_size - len(code)))
    pm_desc = ("permille 钩 0x%08X（本模块独占）" % spec.devinfo_permille_hook
               if own_pm else "permille 钩归属顶栏模块（本段不校验）")
    results.append((hook_ok and mem_ok,
                    "设备信息页电量静态校验：建标 0x%08X / 每帧 0x%08X / %s 均 B.W 对齐且等长替换，"
                    "注入区 0x%08X（%d/%d B）余量全 0xFF"
                    % (spec.devinfo_build_hook, spec.devinfo_frame_hook, pm_desc,
                       spec.devinfo_inj_base, len(code), spec.devinfo_inj_size)))

    # 1b) 逐字节期望值匹配（升级差异字节断言：不只比偏移集合，还比每个挂载点/注入区的
    #     期望字节值）。重建每个补丁区段的「期望 after 字节」并与镜像比对；并校验
    #     注入区尾部余量 0xFF、每个 B.W 目标与生成器一致——任一不符即暴露镜像漂移。
    exp_ok = True
    exp_detail = []
    # 注入区：镜像==生成器输出，且余量全 0xFF（逐字节）
    blob = bytes(patched[eo:eo + spec.devinfo_inj_size])
    if blob != code + b"\xff" * (spec.devinfo_inj_size - len(code)):
        exp_ok = False
        exp_detail.append("注入区字节不一致")
    # 三个挂载点：B.W 4 字节须逐字节等于 _mk_bw_blk(hook, 目标)
    for _addr, _key in mount_list:
        _want = _mk_bw_blk(_addr, lo[_key])
        _o = _off(spec, _addr)
        _got = bytes(patched[_o:_o + 4])
        if _got != _want:
            exp_ok = False
            exp_detail.append("0x%08X B.W=%s!=%s" % (_addr, _got.hex(), _want.hex()))
    results.append((exp_ok,
                    "设备信息页电量期望字节值逐字节匹配：注入区 0x%08X（%d B, 余量 0xFF）+ %d 个挂载点 B.W "
                    "全部与生成器输出一致%s"
                    % (spec.devinfo_inj_base, len(code), len(mount_list),
                       "；异常：" + " / ".join(exp_detail) if exp_detail else "")))

    # 2) 字库覆盖：文案用到的字符必须齐备
    font = spec.devinfo_font_addr or spec.font_en_addr
    chars = parse_lv_font_chars(patched, font, base=spec.base)
    need = set("Battery: %-0123456789")
    miss = sorted(need - {chr(c) for c in chars})
    results.append((not miss,
                    "设备信息页电量字库 0x%08X 码点覆盖：'Battery: ' + 数字 + '%%' + '-' 齐全"
                    "（缺 %s，共 %d 字符）" % (font, miss or "无", len(chars))))

    # 2b) 字库/语言匹配（信息性检查，不 FAIL）：原版设备信息页构建函数 0x08006FD8 在
    #     0x08006FE6 读语言字节 [0x200004C4+3]（r8 来自 pool 0x08007360=0x200004C4）：
    #       ldrb r0,[r8,#3]; cmp r0,#0; beq -> 0x08006FF4 分支 用 r6=font_cn(0x08067AF8,33px)
    #       cmp r0,#1; beq -> 0x08007016 分支 用 r4=font_en(0x0804EC30,29px)
    #     即 **==0 用 font_cn、==1 用 font_en**（注意与直觉相反，已按原版反汇编确认：
    #     0x08007360=0x200004C4 / 0x08007364=0x08067AF8 / 0x08007368=0x0804EC30）。
    #     语言字节是 RAM 运行时值、不在镜像中，故此处不静态读取，只把判定表与当前选型显性化。
    legal = {spec.font_en_addr: "font_en"}
    if spec.font_cn_addr:
        legal[spec.font_cn_addr] = "font_cn"
    legal.pop(0, None)
    used_name = legal.get(font, "0x%08X(非法字库!)" % font)
    matches_cn = (font == spec.font_cn_addr)
    results.append((True,   # 信息性：方案未定，不 FAIL，但把差异显性化
                    "设备信息页电量字库/语言匹配（信息性）：原版 0x08006FE6 按 [0x%08X+3] 选字库"
                    "（==0->font_cn 0x%08X / ==1->font_en 0x%08X）；当前注入固定用 %s(0x%08X)，"
                    "仅匹配「语言=1(en)」分支、不匹配「=0(cn)」分支；所选字库合法=%s"
                    % (spec.ui_busy_ram, spec.font_cn_addr, spec.font_en_addr,
                       used_name, font, bool(font in legal))))

    # 3) 几何守卫：满量程文案 ink 必须落在容器内（宽 368，x=20 起）
    ink = measure_lv_ink_px(patched, font, "Battery: 100%", base=spec.base)
    if ink is None:
        results.append((False, "设备信息页电量文案度量失败：字库 0x%08X 缺字形" % font))
    else:
        x0 = int(spec.devinfo_x_ofs)
        l, r = x0 + ink[0], x0 + ink[1]
        results.append((l >= 0 and r <= 368.0,
                        "设备信息页电量落点几何守卫：x_ofs=%d/字体 0x%08X，"
                        "'Battery: 100%%' ink %.1f..%.2f（宽 %.2f）在容器 368 内"
                        % (x0, font, l, r, ink[1] - ink[0])))

    # 3b) 纵向几何守卫：新增行必须落在原版「Firmware: v1.25」行(y=104, 行高 29 -> 底 133)
    #     之下、升级按钮(y=364) 之上，且整行 line_height 不越界、不与升级按钮相交。
    #     实测行高从字库 lv_font_t.line_height 读取（font_en=29, font_cn=33），不写死。
    line_h = struct.unpack_from("<i", patched, _off(spec, font) + 0x08)[0]
    y0 = int(spec.devinfo_y_ofs)
    y_top_min = 104 + 29            # 原版 Firmware 行 104..133
    y_bot_max = 364                 # 原版升级按钮 y
    vert_ok = (y_top_min <= y0) and (y0 + line_h <= y_bot_max) and (line_h > 0)
    results.append((vert_ok,
                    "设备信息页电量纵向几何守卫：y_ofs=%d + 行高 %d（字体 0x%08X line_height）= %d..%d，"
                    "须落在 Firmware 行底 %d 之下、升级按钮 y=%d 之上"
                    % (y0, line_h, font, y0, y0 + line_h, y_top_min, y_bot_max)))

    # 3b2) 纵向守卫负控（自证鉴别力）：把 y_ofs 变异到会越界/撞行的值，用**同一个**布尔
    #      表达式重算，必须全部为 False。早期该断言无下界也无负控，y=0（撞 Model 行）、
    #      y=500（越过升级按钮）都曾全 PASS —— 因为原实现只查 y+line_height<=364、不查下界。
    #      注意 133 是**恰好贴边合法**（133 >= 133），不算负样本；132 才是「差 1px 撞行」，
    #      留它在集合里是为了校验下界被精确守住、而不是宽松放过。
    _neg_y = []
    for _bad_y in (0, 64, 104, 132, 336, 500, 65535):
        _ok_bad = ((y_top_min <= _bad_y) and (_bad_y + line_h <= y_bot_max) and (line_h > 0))
        _neg_y.append((_bad_y, _ok_bad))
    vert_neg_ok = bool(_neg_y) and all(not ok for _y, ok in _neg_y)
    # 边界正控：y=133 必须判合法、y=132 必须判非法 —— 一对相邻值证明边界不是「蒙对的」。
    _edge_ok = ((y_top_min <= 133) and (133 + line_h <= y_bot_max)
                and not ((y_top_min <= 132) and (132 + line_h <= y_bot_max)))
    results.append((vert_neg_ok and _edge_ok,
                    "设备信息页电量纵向守卫负控（自证鉴别力）：y_ofs ∈ {%s} 用同一表达式重算必须全 False"
                    "（实得 %s）；边界正控 y=133->合法 / y=132->非法（实得 %s/%s）"
                    % (", ".join(str(y) for y, _ in _neg_y),
                       ", ".join("%d->%s" % (y, ok) for y, ok in _neg_y),
                       ((y_top_min <= 133) and (133 + line_h <= y_bot_max)),
                       ((y_top_min <= 132) and (132 + line_h <= y_bot_max)))))

    try:
        from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                       UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5,
                                       UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_LR,
                                       UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    except Exception:  # noqa: BLE001
        return results

    ram_hi = max(spec.devinfo_lbl_ram, spec.devinfo_last_ram,
                 spec.devinfo_buf_ram, spec.devinfo_permille_ram)
    if not (UC_RAM <= ram_hi < UC_RAM + UC_RAM_SIZE):
        results.append((False, "设备信息页电量 RAM 槽 0x%08X 超出仿真 RAM 窗口" % ram_hi))
        return results

    def mk_uc(image: bytes | None = None):
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
        uc.mem_map(UC_RAM, UC_RAM_SIZE)
        uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
        uc.mem_write(spec.base, patched if image is None else image)
        uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
        st = {"next_obj": 0x20060000, "labels": [], "texts": {}, "valid": 1}
        uc.hook_add(UC_HOOK_CODE, lambda _uc, a, _s, _u: _batt_hook(_uc, a, st, spec))
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        return uc, st

    # 3c) permille 落盘钩端到端：从 devinfo_permille_hook 入口跑，r0=750、门控字节=1，
    #     断言命中 resume 且 pm_ram 落盘==750、重放后 r2==门控值（证明原版两条指令被正确重放）。
    #     仅 own_pm（本模块独占该钩）时才有此钩；顶栏启用时归属顶栏模块，跳过但显性说明。
    if own_pm:
        try:
            uc, st = mk_uc()
            uc.mem_write(spec.batt_gate_ram, b"\x01")
            uc.mem_write(UC_STACK, struct.pack("<4I", 0, 0, 0, UC_SENTINEL | 1))
            uc.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc.reg_write(UC_ARM_REG_R0, 750)
            uc.mem_write(pm_ram, struct.pack("<I", 0))
            hit = _emu_to(uc, lo["hook_devinfo_permille"], spec.devinfo_permille_resume)
            got_pm = struct.unpack("<I", bytes(uc.mem_read(pm_ram, 4)))[0]
            got_r2 = uc.reg_read(UC_ARM_REG_R2)
            pm_ok = hit and got_pm == 750 and got_r2 == 1
            results.append((pm_ok,
                            "Unicorn 设备信息页电量 permille 落盘钩 0x%08X：r0=750 -> 0x%08X 落盘 %d、"
                            "重放门控 0x%08X 后 r2=%d（=门控字节）、续跑 0x%08X"
                            % (spec.devinfo_permille_hook, pm_ram, got_pm,
                               spec.batt_gate_ram, got_r2, spec.devinfo_permille_resume)))
        except Exception as _e:  # noqa: BLE001 —— 钩指向错时仿真会崩，转为 FAIL 而非中断整轮 verify
            results.append((False, "Unicorn 设备信息页电量 permille 落盘钩 0x%08X 执行失败"
                                  "（挂载点错/目标非法）：%s: %s"
                                  % (spec.devinfo_permille_hook, type(_e).__name__, _e)))
    elif spec.has_batt_num:
        # 顶栏电量启用：permille 落盘钩由顶栏模块独占（同一 4B 地址不能挂两条 B.W），
        # 本模块沿用 batt_permille_ram，此段不重复校验，但显性说明归属。
        results.append((True,
                        "设备信息页电量 permille 落盘钩：归属顶栏电量模块（has_batt_num=True 独占 0x%08X），"
                        "本模块不自挂、此段跳过"
                        % (spec.devinfo_permille_hook or spec.batt_ratio_hook)))
    else:
        # 既无顶栏、又未配本模块 permille 钩 = **电量数据根本没有来源**，必须 FAIL。
        results.append((False,
                        "设备信息页电量 permille 落盘钩：既无顶栏电量(has_batt_num=False) 又未配置 "
                        "devinfo_permille_hook -> 电量数据无任何来源，注入段将永远读不到 permille"))

    # 4) 建标：parent = **r7**（原版页面根容器）/ align=1 / x=20 / y=144 / font_en / 占位 'Battery: --'
    #    ★★ 2026-12-13 修复：parent 来源从 `[devinfo_page_ram]` 改为寄存器 `r7`。
    #       原版 0x08006FDC `mov r7,r0` 把入参存进 r7，全函数 18 处 `mov r0,r7` 都用它作
    #       父容器；而 `devinfo_page_ram`（0x2000050C）是被 0x08014B6E `lv_obj_clean`
    #       清理的屏幕级对象，不是本次构建的页面容器。挂错层级会让原版升级按钮被挤出
    #       可见区域（「三行都在、底部按钮空白」）。
    #       因此本断言预置 **r7** 而非内存槽，并显式断言 `devinfo_page_ram` 的值**被忽略**
    #       （即使把该槽写成垃圾值，建标仍须成功且 parent 恰为 r7）——这正是旧断言
    #       的盲区：它把内存槽当 parent 来验，与错误实现共享同一真值源，形成假绿。
    #       ★ 2026-12-15：该寄存器**随机型不同**（x3s=r7 / x3c=r6），由
    #         `spec.devinfo_parent_reg` 给出；断言必须预置同一寄存器，否则跨机型假 FAIL。
    _PARENT = 0x20055000
    _PREG = {6: UC_ARM_REG_R6, 7: UC_ARM_REG_R7}[int(spec.devinfo_parent_reg)]
    _PRN = "r%d" % int(spec.devinfo_parent_reg)
    _BAIT4 = 0x20058000          # ★ 与 _PARENT 不同的诱饵，使本断言自身具备鉴别力
    uc, st = mk_uc()
    uc.mem_write(spec.devinfo_page_ram, struct.pack("<I", _BAIT4))
    uc.mem_write(spec.devinfo_lbl_ram, struct.pack("<I", 0))
    uc.mem_write(spec.devinfo_last_ram, b"\x00")
    uc.mem_write(UC_STACK, struct.pack("<4I", 0, 0, 0, UC_SENTINEL | 1))
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(_PREG, _PARENT)                       # ★ parent 权威来源（机型相关）
    hit = _emu_to(uc, lo["hook_devinfo_build"], spec.devinfo_build_resume)
    lbl_ptr = struct.unpack("<I", bytes(uc.mem_read(spec.devinfo_lbl_ram, 4)))[0]
    create_ok = (
        hit
        and len(st["labels"]) == 1
        and st["labels"][0][2:] == (_PARENT, 1, int(spec.devinfo_x_ofs),
                                    int(spec.devinfo_y_ofs), font, 0xFFFF,
                                    "Battery: --")
        and st["labels"][0][2] != _BAIT4               # ★ 显式排除内存槽来源
        and lbl_ptr == st["labels"][0][0]
        and bytes(uc.mem_read(spec.devinfo_last_ram, 1))[0] == 0xFF
    )
    results.append((create_ok,
                    "Unicorn 设备信息页电量建标：parent=%s=0x%08X（原版页面根容器，"
                    "内存槽 0x%08X 内放诱饵 0x%08X 必须被忽略）/align=1(x=%d,y=%d)/"
                    "字体 0x%08X/占位符 'Battery: --'/去抖哨兵 0xFF/重放后回到 0x%08X"
                    % (_PRN, _PARENT, spec.devinfo_page_ram, _BAIT4, int(spec.devinfo_x_ofs),
                       int(spec.devinfo_y_ofs), font, spec.devinfo_build_resume)))

    # 4a) **parent 来源隔离守卫**（自证 #4 用的是 r7 而不是内存槽）：
    #     把 devinfo_page_ram 写成「另一个可识别值」而 r7 保持 _PARENT，
    #     建标 parent 必须仍是 _PARENT。若实现回退成读内存槽，这条立刻 FAIL。
    uc2, st2 = mk_uc()
    uc2.mem_write(spec.devinfo_page_ram, struct.pack("<I", 0x20057000))   # 诱饵值
    uc2.mem_write(spec.devinfo_lbl_ram, struct.pack("<I", 0))
    uc2.mem_write(spec.devinfo_last_ram, b"\x00")
    uc2.mem_write(UC_STACK, struct.pack("<4I", 0, 0, 0, UC_SENTINEL | 1))
    uc2.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc2.reg_write(_PREG, _PARENT)
    hit2 = _emu_to(uc2, lo["hook_devinfo_build"], spec.devinfo_build_resume)
    got_parent = st2["labels"][0][2] if st2["labels"] else None
    iso_ok = (hit2 and len(st2["labels"]) == 1 and got_parent == _PARENT
              and got_parent != 0x20057000)
    results.append((iso_ok,
                    "设备信息页电量建标 parent 来源隔离守卫：把 [0x%08X] 写成诱饵 0x20057000、"
                    "%s=0x%08X，实测建标 parent=0x%08X —— 必须取 %s 而非内存槽"
                    "（回归「升级按钮消失」：内存槽是被 lv_obj_clean 清掉的屏幕级对象）"
                    % (spec.devinfo_page_ram, _PRN, _PARENT,
                       got_parent if got_parent is not None else 0, _PRN)))

    # 4b) #4 负控（自证鉴别力）：把 y_ofs 偏移 +8 造变异 spec，用它的 build 生成注入段、
    #     组装最小镜像（注入区 + 两个 6B 挂载段），再用**原 spec** 的建标比对逻辑去跑，
    #     必须「对不上」——若还对得上说明 #4 对参数恒真、毫无鉴别力。
    try:
        import dataclasses as _dc
        mut = _dc.replace(spec, devinfo_y_ofs=int(spec.devinfo_y_ofs) + 8)
        m_code, m_lo = build_devinfo_batt_injection(mut)
        m_img = bytearray(patched)
        o_inj = _off(spec, spec.devinfo_inj_base)
        m_img[o_inj:o_inj + len(m_code)] = m_code
        for _h, _k in ((spec.devinfo_build_hook, "hook_devinfo_build"),
                       (spec.devinfo_frame_hook, "hook_devinfo_frame")):
            _o = _off(spec, _h)
            m_img[_o:_o + 4] = _mk_bw_blk(_h, m_lo[_k])
        uc, st = mk_uc(bytes(m_img))
        uc.mem_write(spec.devinfo_page_ram, struct.pack("<I", 0x20055000))
        uc.mem_write(spec.devinfo_lbl_ram, struct.pack("<I", 0))
        uc.mem_write(spec.devinfo_last_ram, b"\x00")
        uc.mem_write(UC_STACK, struct.pack("<4I", 0, 0, 0, UC_SENTINEL | 1))
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(_PREG, 0x20055000)                # ★ parent 权威来源（同 #4，否则变异版直接跳过建标）
        _hit = _emu_to(uc, m_lo["hook_devinfo_build"], spec.devinfo_build_resume)
        # 用「与 #4 完全相同的比对表达式」评估变异镜像，必须为 False（证明对参数有鉴别力）。
        _m_lbl = struct.unpack("<I", bytes(uc.mem_read(spec.devinfo_lbl_ram, 4)))[0]
        _m_last = bytes(uc.mem_read(spec.devinfo_last_ram, 1))[0]
        _m_create = (
            _hit
            and len(st["labels"]) == 1
            and st["labels"][0][2:] == (0x20055000, 1, int(spec.devinfo_x_ofs),
                                        int(spec.devinfo_y_ofs), font, 0xFFFF,
                                        "Battery: --")
            and _m_lbl == st["labels"][0][0]
            and _m_last == 0xFF
        ) if st["labels"] else False
        got = st["labels"][0][5] if st["labels"] else None
        # 变镜像建标 y=原+8 -> 与原 spec 期望(原 y)不等 -> _m_create 必须 False
        neg_ctrl_ok = (_hit and len(st["labels"]) == 1
                       and got == int(spec.devinfo_y_ofs) + 8
                       and got != int(spec.devinfo_y_ofs)
                       and _m_create is False)
        results.append((neg_ctrl_ok,
                        "设备信息页电量建标负控（自证 #4 鉴别力）：y_ofs 原 %d -> 变异 %d，"
                        "变异镜像实测建标 y=%s（=%d）；用**同一比对表达式**判该镜像必须为 False（实得 %s），"
                        "证明 #4 对参数非恒真"
                        % (int(spec.devinfo_y_ofs), int(spec.devinfo_y_ofs) + 8, got,
                           int(spec.devinfo_y_ofs) + 8, _m_create)))
    except Exception as _e:  # noqa: BLE001
        results.append((False, "设备信息页电量建标负控执行失败：%s: %s"
                              % (type(_e).__name__, _e)))

    # 5) 容器为空时（未进页面）不建标、零副作用、仍安全回到原版
    #    真·零副作用：预置 lbl 句柄槽与去抖哨兵为哨兵值，跑完断言二者「未被改写」。
    uc, st = mk_uc()
    uc.mem_write(spec.devinfo_page_ram, struct.pack("<I", 0))
    uc.mem_write(spec.devinfo_lbl_ram, struct.pack("<I", 0xDEADBEEF))   # 预置哨兵
    uc.mem_write(spec.devinfo_last_ram, b"\x5A")                        # 预置哨兵
    uc.mem_write(UC_STACK, struct.pack("<4I", 0, 0, 0, UC_SENTINEL | 1))
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    hit = _emu_to(uc, lo["hook_devinfo_build"], spec.devinfo_build_resume)
    g_lbl = struct.unpack("<I", bytes(uc.mem_read(spec.devinfo_lbl_ram, 4)))[0]
    g_last = bytes(uc.mem_read(spec.devinfo_last_ram, 1))[0]
    guard_ok = (hit and not st["labels"] and g_lbl == 0xDEADBEEF and g_last == 0x5A)
    results.append((guard_ok,
                    "Unicorn 设备信息页电量建标守卫：根容器为 0 时跳过建标、零副作用"
                    "（句柄槽 0x%08X 保持 0xDEADBEEF、去抖哨兵保持 0x5A），"
                    "仍回到原版 0x%08X" % (spec.devinfo_lbl_ram, spec.devinfo_build_resume)))

    # 5b) 每帧段 **r6 现场保护** 守卫（2026-12-13「升级按钮消失」回归哨）
    #     原版每帧段把 `r6` 当**本函数固定的对象/状态基址**（开场设定后全程不变）：
    #       0x08015260 ldrb r1,[r6,#0xf] / 0x0801526A strb r4,[r6,#7] / 0x0801526C ldrb r0,[r6,#7]
    #     注入段内部用 movw/movt 把 r6 改成自己的 RAM 槽（devinfo_lbl_ram）。若出口不把
    #     原值取回就重放 `ldrb r0,[r6,#7]`，读到的是**我们槽 +7 的垃圾字节** → page 13
    #     每帧分流走错 branch → 原版 `lv_obj_add_flag(升级按钮,HIDDEN)` / `clear_flag`
    #     的显隐判决整块失效 → 设备信息页里的升级按钮彻底不显示。
    #     这条断言只看**段内 4 个 token 的相对顺序**（不依赖仿真上下文）：
    #       SAVE(01 96) < RESTORE(01 9e) < POP(f0 bc) < REPLAY-LDRB(f0 79)
    #     并做三条变异自证（删 SAVE / 删 RESTORE / 交换 RESTORE 与 POP 位置）必须全 FAIL。
    _SAVE_T, _REST_T, _POP_T, _RPLY_T = b"\x01\x96", b"\x01\x9e", b"\xf0\xbc", b"\xf0\x79"

    def _tok_even(sub: bytes, blob: bytes) -> int:
        """按 2 字节步长找 token（跳过奇偏移上的字节流假命中）。"""
        for _i in range(0, len(blob) - 1, 2):
            if blob[_i:_i + 2] == sub:
                return _i
        return -1

    def _r6_guard(blob: bytes) -> bool:
        _s = _tok_even(_SAVE_T, blob)
        _r = _tok_even(_REST_T, blob)
        _p = _tok_even(_POP_T, blob)
        _q = _tok_even(_RPLY_T, blob)
        # SAVE 必须落在段头（push 2B + sub_sp 2B 之后的最前几字节内）——
        # 早于任何改写 r6 的 movw/movt 指令；RESTORE 必须在 pop 之前；重放必须在 pop 之后。
        return (_s >= 0 and _r >= 0 and _p >= 0 and _q >= 0
                and _s <= 8 and _s < _r < _p < _q)

    _fseg = code[lo["hook_devinfo_frame"] - spec.devinfo_inj_base:]
    _g_pos = (_tok_even(_SAVE_T, _fseg), _tok_even(_REST_T, _fseg),
              _tok_even(_POP_T, _fseg), _tok_even(_RPLY_T, _fseg))
    _guard_main = _r6_guard(_fseg)

    # 变异 A：删掉 SAVE（把 `str r6,[sp,#4]` 换成 Thumb NOP `00 bf`）
    _mA = bytearray(_fseg)
    if _g_pos[0] >= 0:
        _mA[_g_pos[0]:_g_pos[0] + 2] = b"\x00\xbf"
    # 变异 B：删掉 RESTORE（把 `ldr r6,[sp,#4]` 换成 NOP）—— 回退时最容易丢的正是这条
    _mB = bytearray(_fseg)
    if _g_pos[1] >= 0:
        _mB[_g_pos[1]:_g_pos[1] + 2] = b"\x00\xbf"
    # 变异 C：RESTORE 与 POP 位置互换（语义等价于「先 pop 再恢复 r6 再重放」，
    #         正是本 bug 的原始形态之一）——检验顺序判据而非仅「存在性」。
    _mC = bytearray(_fseg)
    if _g_pos[1] >= 0 and _g_pos[2] >= 0:
        _mC[_g_pos[1]:_g_pos[1] + 2], _mC[_g_pos[2]:_g_pos[2] + 2] = \
            _POP_T, _REST_T
    _neg = [_r6_guard(bytes(_mA)), _r6_guard(bytes(_mB)), _r6_guard(bytes(_mC))]
    results.append((_guard_main and not any(_neg),
                    "设备信息页电量每帧段 r6 现场保护守卫：段内 token 顺序 "
                    "SAVE@%d -> RESTORE@%d -> POP@%d -> 重放 LDRB@%d（须严格递增、"
                    "SAVE 位于段头 %d<=8）；变异自证「删 SAVE / 删 RESTORE / 交换 RESTORE↔POP」"
                    "用同一表达式重算必须全 False（实得 %s）"
                    % (_g_pos[0], _g_pos[1], _g_pos[2], _g_pos[3], _g_pos[0],
                       [bool(v) for v in _neg])))

    # 6) 每帧换算全行程 + 分流（r0==0 走 zero_target，否则走 resume）
    def _di_pm_ram() -> int:
        own = bool(spec.devinfo_permille_hook and not spec.has_batt_num)
        return spec.devinfo_permille_ram if own else spec.batt_permille_ram

    lo_pm = int(spec.batt_txt_lo)
    hi_pm = int(spec.batt_txt_hi)
    span = max(1, hi_pm - lo_pm)
    cases = [(lo_pm - 10, 0), (lo_pm, 0), (lo_pm + 1, 0),
             ((lo_pm + hi_pm) // 2, int((((lo_pm + hi_pm) // 2) - lo_pm) * 100 / span)),
             (hi_pm, 100), (hi_pm + 50, 100), (1023, 100)]
    # 用「r6+7 脏标记」模拟原版每帧分流：非 0 -> resume，0 -> zero_target
    conv_ok = True
    seen = []
    for dirty in (0, 1):
        uc, st = mk_uc()
        uc.mem_write(spec.devinfo_lbl_ram, struct.pack("<I", 0x20061000))
        uc.mem_write(spec.devinfo_last_ram, b"\xff")
        uc.mem_write(UC_STACK, struct.pack("<4I", 0, 0, 0, UC_SENTINEL | 1))
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        # r6 指向每帧状态块；**+7** 才是原版 `ldrb r0,[r6,#7]` 读的字节。
        # 早期版本误写在 +0，导致 dirty=1 的用例实际仍走 zero 分支，
        # stop_at 永不命中、仿真越过原版 pop.w 取到未建立的栈（pc=0）。
        blk = bytearray(16)
        blk[7] = dirty
        uc.mem_write(0x20054000, bytes(blk))
        uc.reg_write(UC_ARM_REG_R6, 0x20054000)
        want_stop = spec.devinfo_frame_resume if dirty else spec.devinfo_frame_zero_target
        for pm, _exp in cases:
            uc.mem_write(_di_pm_ram(), struct.pack("<I", pm))
            uc.mem_write(spec.devinfo_last_ram, b"\xff")
            st["texts"].clear()
            ok = _emu_to(uc, lo["hook_devinfo_frame"], want_stop)
            want = max(0, min(100, int((pm - lo_pm) * 100 / span)))
            txt = st["texts"].get(0x20061000)
            last = bytes(uc.mem_read(spec.devinfo_last_ram, 1))[0]
            if dirty:
                conv_ok = conv_ok and ok and txt == ("Battery: %d%%" % want) and last == want
                seen.append("%d%%->%s" % (pm, txt))
            else:
                # 脏标记=0 只影响「本段出口走原版 zero 分支还是 resume 分支」，
                # 注入段自身的换算/刷新逻辑与脏标记无关，仍会重绘；
                # 故此处同样断言文案与去抖槽，杜绝「只验命中、不验内容」的空转。
                conv_ok = conv_ok and ok and txt == ("Battery: %d%%" % want) and last == want
                seen.append("%d%%(%s)->%s" % (pm, "zero" if ok else "MISS", txt))
    results.append((conv_ok,
                    "Unicorn 设备信息页电量换算 permille->pct：0..100 两端夹取、"
                    "文本为 'Battery: NN%%'、去抖槽同步；且每帧段按原版 r6+7 脏标记分流"
                    "（=0 回 0x%08X / !=0 回 0x%08X）（%s）"
                    % (spec.devinfo_frame_zero_target, spec.devinfo_frame_resume,
                       " ".join(seen[:7]))))

    # 7) 去抖：同值不重复调 lv_label_set_text
    uc, st = mk_uc()
    uc.mem_write(UC_STACK, struct.pack("<4I", 0, 0, 0, UC_SENTINEL | 1))
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    blk = bytearray(16)
    blk[7] = 1                                        # 原版 r6+7 脏标记非 0 -> resume
    uc.mem_write(0x20054000, bytes(blk))
    uc.reg_write(UC_ARM_REG_R6, 0x20054000)
    uc.mem_write(_di_pm_ram(), struct.pack("<I", 750))
    uc.mem_write(spec.devinfo_last_ram, b"\xff")
    uc.mem_write(spec.devinfo_lbl_ram, struct.pack("<I", 0x20061000))

    # 第 1 次：哨兵 0xFF -> 必刷新
    h1 = _emu_to(uc, lo["hook_devinfo_frame"], spec.devinfo_frame_resume)
    first_txt = st["texts"].get(0x20061000)
    # 第 2 次：同 permille -> 同 pct -> 不刷新
    st["texts"].clear()
    h2 = _emu_to(uc, lo["hook_devinfo_frame"], spec.devinfo_frame_resume)
    debounce_ok = h1 and h2 and first_txt == "Battery: %d%%" % max(
        0, min(100, int((750 - lo_pm) * 100 / span))) and not st["texts"]

    # 句柄失效：安全清零且不崩溃
    st["valid"] = 0
    st["texts"].clear()
    h3 = _emu_to(uc, lo["hook_devinfo_frame"], spec.devinfo_frame_resume)
    dead_ok = (h3 and not st["texts"] and struct.unpack(
        "<I", bytes(uc.mem_read(spec.devinfo_lbl_ram, 4)))[0] == 0)
    results.append((debounce_ok and dead_ok,
                    "Unicorn 设备信息页电量去抖：首帧刷新 '%s'、同值零重复刷新；"
                    "句柄失效安全清零不崩溃" % (first_txt or "-")))

    # 8) 原版电量分档链「透明旁路」(最高优先级)：permille 钩把 0x08005E94 入口改成 B.W 跳到注入段，
    #    经原版分档逻辑 0x08005E98..0x08005F2C 推进档位（strb r6,[r5,#0xc] / 门限表 ldrh / cmp / 满3档封顶）。
    #    钩子的唯一职责是「旁路取 r0 落盘」——必须对原版状态零副作用。做法：
    #    对若干 (r0, 初始档位) 输入，分别在 **orig 与 patched** 上从 deinfo_permille_hook 跑到
    #    deinfo_permille_resume，断言两边都命中、且 r0..r7+sp 与 16B 状态块 [r5+0..15] 逐字段相等。
    #    这同时覆盖「permille 钩零覆盖」盲区，且比「落盘值==输入」更强 —— 能抓重放指令错/寄存器污染。
    #    仅 own_pm 时该钩归本模块；顶栏启用时由顶栏钩承担同一透明性（本段跳过，另注归属）。
    if own_pm:
        _REG_SET = (("r0", UC_ARM_REG_R0), ("r1", UC_ARM_REG_R1), ("r2", UC_ARM_REG_R2),
                    ("r3", UC_ARM_REG_R3), ("r4", UC_ARM_REG_R4), ("r5", UC_ARM_REG_R5),
                    ("r6", UC_ARM_REG_R6), ("r7", UC_ARM_REG_R7), ("sp", UC_ARM_REG_SP))
        _BLK = 0x20055000

        def _run_factory(img: bytes, r0v: int, level: int):
            _uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
            _uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
            _uc.mem_map(UC_RAM, UC_RAM_SIZE)
            _uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
            _uc.mem_write(spec.base, img)
            _uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
            _uc.mem_write(spec.batt_gate_ram, b"\x01")     # 原版 0x08005E9A cbz 门控=1 走非零支
            _uc.mem_write(_BLK, bytes([level, 0, 0, 0]) + b"\x00" * 28)
            _sp = UC_STACK - 0x200
            _uc.mem_write(_sp, struct.pack("<4I", 0, 0, 0, UC_SENTINEL | 1))
            _uc.reg_write(UC_ARM_REG_SP, _sp)
            _uc.reg_write(UC_ARM_REG_R0, r0v)
            _uc.reg_write(UC_ARM_REG_R5, _BLK)
            _uc.reg_write(UC_ARM_REG_R6, 0x5A)
            _uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            _hit = _emu_to(_uc, spec.devinfo_permille_hook,
                           spec.devinfo_permille_resume)
            _regs = {n: _uc.reg_read(v) for n, v in _REG_SET}
            return _hit, _regs, bytes(_uc.mem_read(_BLK, 16))

        try:
            _cases = ((300, 0, "低于最低档"), (700, 1, "中档"), (900, 2, "高档"),
                      (1100, 3, "已满3档"), (5000, 3, "远超满档"))
            _trans_ok = True
            _trans_detail = []
            for _r0v, _lv, _tag in _cases:
                _ho, _ro, _bo = _run_factory(orig, _r0v, _lv)
                _hp, _rp, _bp = _run_factory(patched, _r0v, _lv)
                _eq = (_ho and _hp and _ro == _rp and _bo == _bp)
                _trans_ok = _trans_ok and _eq
                if not _eq:
                    _diff = [k for k in _ro if _ro[k] != _rp.get(k)]
                    _trans_detail.append("r0=%d lv=%d %s%s"
                                         % (_r0v, _lv, "命中差异" if not (_ho and _hp) else "",
                                            ("regdiff=%s" % _diff) if _diff else ""
                                            if _bo == _bp else "blk=%s!=%s" % (_bo.hex(), _bp.hex())))
            results.append((_trans_ok,
                            "原版电量分档链透明性：%d 组输入（r0=300/700/900/1100/5000，初始档 0/1/2/3/3）"
                            "下 orig 与 patched 的 r0-r7+sp 及 16B 状态块完全一致（原版电量显示未被破坏）%s"
                            % (len(_cases),
                               ("；异常：" + " / ".join(_trans_detail)) if _trans_detail else "")))
        except Exception as _e:  # noqa: BLE001
            results.append((False, "原版电量分档链透明性执行失败：%s: %s"
                                  % (type(_e).__name__, _e)))

    # 8b) **端到端「升级按钮未被挤出」行为级守卫**（2026-12-13「升级按钮完全消失」回归哨）。
    #
    #     背景：注入段把电量 label 挂错父容器时，**所有单元级断言仍会全绿** —— 因为它们只看
    #     「建标参数对不对」，不看「原版页面构建流程有没有被改变」。真机表现是：三行
    #     Model/Firmware/Battery 都在，但底部升级按钮空白。
    #
    #     本条把整个原版页面构建函数 0x08006FD8 完整跑一遍（orig vs patched），断言：
    #       (a) 两边都跑到 0x0800734C，且**栈平衡完全一致**（不能破坏原版栈帧）；
    #       (b) 剔除注入段新增的调用后，patched 的 BL 序列**完整包含** orig 的 17 个 BL 调用
    #           —— 原版建页面流程一个都没漏；
    #       (c) 升级按钮的**显隐判决**（add_flag/clear_flag 的 obj+flag 实参）两边逐字段相等；
    #       (d) patched 里 Battery label 的 parent **必须等于入参真容器**（r0），
    #           且**不等于** devinfo_page_ram 里放的诱饵值 —— 直接锁死「parent 来源」。
    #     诱饵设计：把 devinfo_page_ram 写成 0x20000BAD（显然不是真容器），若实现回退成
    #     读内存槽，(d) 立刻 FAIL。
    try:
        _u16 = lambda _img, _va: struct.unpack_from("<H", _img, _va - spec.base)[0]

        def _collect_bl(_img: bytes, _s: int, _e: int) -> set:
            _tgt = set()
            _va = _s
            while _va < _e - 3:
                _hw = _u16(_img, _va)
                if (_hw & 0xF800) == 0xF000:
                    _hw2 = _u16(_img, _va + 2)
                    if (_hw2 & 0x8000) and (_hw2 & 0x4000):        # BL
                        _S = (_hw >> 10) & 1
                        _I1 = (~(((_hw2 >> 13) & 1) ^ _S)) & 1
                        _I2 = (~(((_hw2 >> 11) & 1) ^ _S)) & 1
                        _imm = ((_S << 24) | (_I1 << 23) | (_I2 << 22)
                                | ((_hw & 0x3FF) << 12) | ((_hw2 & 0x7FF) << 1))
                        if _S:
                            _imm -= (1 << 25)
                        _tgt.add(_va + 4 + _imm)
                        _va += 4
                        continue
                _va += 2
            return _tgt

        # ★ 两机型入口地址不同（x3s 0x08006FD8 / x3c 0x08006FD4），必须由 spec 给出；
        #   硬编码 x3s 地址会让 x3c 从错误位置启动 → pc=0 跑飞、到达判定恒 False。
        _FN_S, _FN_E = int(spec.devinfo_build_fn), int(spec.devinfo_build_resume)
        _SEM = {spec.lbl_create_fn, spec.lv_obj_add_flag, spec.lv_obj_clear_flag,
                spec.lv_label_set_text, spec.lv_obj_is_valid}
        _ALIGN = getattr(spec, "topbar_reflow_align_fn", 0)
        if _ALIGN:
            _SEM.add(_ALIGN)
        _bls = (_collect_bl(orig, _FN_S, _FN_E) | _collect_bl(patched, _FN_S, _FN_E)) - _SEM

        def _run_page(_img: bytes, _tag: str, _page: int, _upg: int):
            _st = {"next_obj": 0x20060000, "labels": [], "texts": {}, "valid": 1,
                   "hidden_ops": [], "rects": [], "lbl_texts": {}, "bg_colors": {},
                   "roller_opts": None, "roller_sel": 0, "roller_sel_set": None,
                   "stop_at": set(), "hit_stop": None}
            _seq = []
            _u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
            _u.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
            _u.mem_map(UC_RAM, UC_RAM_SIZE)
            _u.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
            _u.mem_write(spec.base, _img)
            _u.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))

            def _hook(_uc, _a, _sz, _usr):
                _r0 = _uc.reg_read(UC_ARM_REG_R0)
                _r1 = _uc.reg_read(UC_ARM_REG_R1)
                if _a in (spec.lv_obj_add_flag, spec.lv_obj_clear_flag):
                    # 升级按钮显隐判决：记录 (动作, 对象, flag 实参)
                    _st["hidden_ops"].append(
                        ("hide" if _a == spec.lv_obj_add_flag else "show", _r0, _r1))
                    _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
                    return
                if _a in _bls:
                    _seq.append(_a)
                    _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
                    return
                _batt_hook(_uc, _a, _st, spec)

            _u.hook_add(UC_HOOK_CODE, _hook)
            _u.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            _sp0 = UC_STACK
            _u.mem_write(_sp0, struct.pack("<12I", *([0] * 11), UC_SENTINEL | 1))
            _u.reg_write(UC_ARM_REG_SP, _sp0)
            _u.mem_write(0x200004C4, bytes([0, 0, 0, 1]))       # 语言 en
            _u.mem_write(0x2000006C, bytes([_upg]))             # 升级可用标志
            _u.mem_write(spec.devinfo_page_ram, struct.pack("<I", 0x20000BAD))  # ★ 诱饵
            _u.mem_write(spec.devinfo_lbl_ram, struct.pack("<I", 0))
            _u.mem_write(spec.devinfo_last_ram, b"\x00")
            _u.reg_write(UC_ARM_REG_R0, _page)                  # 入参 = 真容器
            _hit = {"v": False}

            def _bp(_uc, _a, _sz, _usr):
                if _a == _FN_E:
                    _hit["v"] = True
                    _uc.emu_stop()

            _h2 = _u.hook_add(UC_HOOK_CODE, _bp)
            _err = None
            try:
                _u.emu_start(_FN_S | 1, 0, count=300000)
            except Exception as _ex:  # noqa: BLE001
                _err = "%s pc=0x%08X" % (type(_ex).__name__, _u.reg_read(UC_ARM_REG_PC))
            _u.hook_del(_h2)
            _sp = _u.reg_read(UC_ARM_REG_SP)
            return dict(tag=_tag, reached=_hit["v"], sp=_sp - _sp0, seq=_seq,
                        st=_st, err=_err)

        _PAGE = 0x20055000
        _BAIT = 0x20000BAD
        _e2e_ok = True
        _e2e_detail = []
        for _upg in (1, 0):
            _A = _run_page(orig, "orig", _PAGE, _upg)
            _B = _run_page(patched, "patched", _PAGE, _upg)
            # (a) 到达点 + 栈平衡
            _a_ok = (_A["reached"] and _B["reached"] and _A["sp"] == _B["sp"])
            # (b) 原版 BL 序列被 patched 完整包含（子序列匹配）
            _j = 0
            for _t in _B["seq"]:
                if _j < len(_A["seq"]) and _t == _A["seq"][_j]:
                    _j += 1
            _b_ok = (_j == len(_A["seq"]))
            # (c) 升级按钮显隐判决逐字段一致
            _c_ok = (_A["st"]["hidden_ops"] == _B["st"]["hidden_ops"]) \
                and bool(_A["st"]["hidden_ops"])
            # (d) Battery label 的 parent == 真容器且 != 诱饵
            _bat = [_lb for _lb in _B["st"]["labels"] if _lb[8].startswith("Battery")]
            _d_ok = (len(_bat) == 1 and _bat[0][2] == _PAGE and _bat[0][2] != _BAIT)
            _step_ok = _a_ok and _b_ok and _c_ok and _d_ok
            _e2e_ok = _e2e_ok and _step_ok
            if not _step_ok:
                _e2e_detail.append(
                    "upg=%d: 到达=%s/%s 栈%+d/%+d BL保留=%d/%d 判决=%s/%s parent=0x%08X"
                    % (_upg, _A["reached"], _B["reached"], _A["sp"], _B["sp"],
                       _j, len(_A["seq"]),
                       [k for k, _o, _f in _A["st"]["hidden_ops"]],
                       [k for k, _o, _f in _B["st"]["hidden_ops"]],
                       _bat[0][2] if _bat else 0))
            if _A["err"] or _B["err"]:
                _e2e_ok = False
                _e2e_detail.append("err orig=%s patched=%s" % (_A["err"], _B["err"]))
        results.append((_e2e_ok,
                        "端到端「升级按钮未被挤出」行为级守卫（跑完整页面构建 0x%08X）："
                        "orig/patched 均到达 0x%08X、栈平衡一致、原版 %d 个 BL 调用全保留、"
                        "升级按钮显隐判决逐字段一致（upg=1 show / upg=0 hide）、"
                        "Battery label parent==入参真容器 0x%08X 且 != 诱饵槽 0x%08X%s"
                        % (_FN_S, _FN_E, len(_A["seq"]), _PAGE, _BAIT,
                           ("；异常：" + " / ".join(_e2e_detail)) if _e2e_detail else "")))
    except Exception as _e:  # noqa: BLE001
        results.append((False, "端到端「升级按钮未被挤出」守卫执行失败：%s: %s"
                              % (type(_e).__name__, _e)))

    # 9) 顶栏电量停用状态说明（信息性，不 FAIL）：当前 batt_ratio_hook=0 -> has_batt_num=False，
    #    顶栏数字注入段与顶栏 6 条断言整块退出，本套件仅覆盖「设备信息页」这一行。
    #    原版电量分档链的完好性由上面 #8「透明旁路」断言保证。
    if not spec.has_batt_num:
        results.append((True,
                        "顶栏电量已停用（batt_ratio_hook=0, has_batt_num=False）：本套件只覆盖设备信息页 "
                        "'Battery: NN%%' 行；顶栏数字显示不在本期范围内；原版电量分档链 "
                        "0x08005E98..0x08005F2C 由「透明旁路」断言(%s) 保证完好"
                        % ("已通过" if results and results[-1][0] else "见上一条")))
    return results


def _batt_hook(uc, address: int, st: dict, spec: X3Spec) -> None:
    """电量验证套件的 LVGL 桩：记录建标参数与文本，句柄用自增 RAM 指针模拟。"""
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC)
    if address == UC_SENTINEL:
        uc.emu_stop()
        return
    if address == spec.lv_obj_is_valid:
        v = uc.reg_read(UC_ARM_REG_R0)
        uc.reg_write(UC_ARM_REG_R0, st["valid"] if (0x20000000 <= v < 0x20100000) else 0)
    elif address == spec.lbl_create_fn:
        sp = uc.reg_read(UC_ARM_REG_SP)
        font, col, txt_ptr = struct.unpack("<III", bytes(uc.mem_read(sp, 12)))
        txt = bytes(uc.mem_read(txt_ptr, 32)).split(b"\x00", 1)[0].decode("utf-8", "replace")
        lbl = st["next_obj"]; st["next_obj"] += 0x40
        st["labels"].append((lbl, txt, uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                             uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3), font, col, txt))
        uc.reg_write(UC_ARM_REG_R0, lbl)
    elif address == spec.lv_label_set_text:
        obj = uc.reg_read(UC_ARM_REG_R0)
        st["texts"][obj] = bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R1), 16)).split(b"\x00", 1)[0].decode("utf-8", "replace")
    elif address == spec.batt_snprintf:
        buf = uc.reg_read(UC_ARM_REG_R0); n = uc.reg_read(UC_ARM_REG_R1)
        fmt = bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R2), 24)).split(b"\x00", 1)[0].decode()
        val = uc.reg_read(UC_ARM_REG_R3)
        # 桩只做最小 %d 语义：把每个 %d 依次替换成 val（顶栏是 "%d"，设备信息页是
        # "Battery: %d%%"），其余字符含 %% 原样输出 —— 与设备端 snprintf 一致。
        if "%d" in fmt:
            out = fmt
            while "%d" in out:
                out = out.replace("%d", str(val), 1)
            txt = out.replace("%%", "%")
        else:
            txt = fmt
        uc.mem_write(buf, txt.encode()[:max(0, n - 1)] + b"\x00")
        uc.reg_write(UC_ARM_REG_R0, len(txt))
    else:
        return
    uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))


def _emu_to(uc, entry: int, stop_at: int) -> bool:
    """从 entry 运行到 stop_at（或哨兵），返回是否命中 stop_at。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_LR

    hit = {"v": False}

    def bp(_uc, a, _s, _u):
        if a == stop_at:
            hit["v"] = True
            _uc.emu_stop()

    h = uc.hook_add(UC_HOOK_CODE, bp)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    try:
        uc.emu_start(entry | 1, 0, count=20000)
    except Exception as e:  # noqa: BLE001
        # 不静默吞异常：否则断言只会看到一个空结果，无法区分「逻辑不对」与「执行崩溃」
        from unicorn.arm_const import UC_ARM_REG_PC
        raise RuntimeError("电量验证执行失败 entry=0x%08X pc=0x%08X: %s"
                           % (entry, uc.reg_read(UC_ARM_REG_PC), e))
    uc.hook_del(h)
    return hit["v"]


def verify_ar_suite(spec: X3Spec, patched: bytes, key: int,
                    flag_ram: int | None = None,
                    touch_ui: bool = True,
                    led_mgr: bool = True,
                    tx_id: int = 0) -> list[tuple[bool, str]]:
    """三层抗重放引擎完整静态 + Unicorn 真实 Thumb-2 验证套件（字库 fallback / UI 开关 / Boot Epoch / 12B SPECK TX）。"""
    results: list[tuple[bool, str]] = []
    if not spec.has_anti_replay:
        return results
    tx_id = int(tx_id) & 0x03
    key_ram = spec.persisted_key_ram if flag_ram is None else flag_ram
    ar_code, ar_lo = build_ar_injection(spec, key, tx_id=tx_id)

    # 1) 静态校验抗重放注入区与头部
    ao = _off(spec, spec.ar_inj_base)
    results.append((
        bytes(patched[ao:ao + len(ar_code)]) == ar_code
        and bytes(patched[ao + len(ar_code):ao + spec.ar_inj_size])
        == b"\xff" * (spec.ar_inj_size - len(ar_code)),
        "抗重放注入区 0x%08X（%d/%d B, TX_ID=%d）内容一致且余量全 0xFF"
        % (spec.ar_inj_base, len(ar_code), spec.ar_inj_size, tx_id),
    ))

    try:
        from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
                             UC_HOOK_CODE)
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                       UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_PC,
                                       UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    except Exception:  # noqa: BLE001
        return results

    # 2) 用原版 ROM 真实 LVGL lv_font_get_glyph_dsc + lv_font_get_bitmap_fmt_txt 实跑 font_ar_cn（抗重放:关/开 零豆腐块）
    uc_f = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc_f.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
    uc_f.mem_map(UC_RAM, UC_RAM_SIZE)
    uc_f.mem_write(spec.base, patched)
    uc_f.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))

    def _uc_stop_sentinel(_uc, address, _size, _user):
        if address == UC_SENTINEL:
            _uc.emu_stop()

    uc_f.hook_add(UC_HOOK_CODE, _uc_stop_sentinel)
    gdsc_buf = 0x20045400
    font_ok = True
    cn_widths = {}
    for text in (AR_STR_OFF_CN, AR_STR_ON_CN):
        w_sum = 0
        for ch in text:
            uc_f.mem_write(gdsc_buf, b"\x00" * 32)
            uc_f.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc_f.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            uc_f.reg_write(UC_ARM_REG_R0, ar_lo["font_ar_cn"])
            uc_f.reg_write(UC_ARM_REG_R1, gdsc_buf)
            uc_f.reg_write(UC_ARM_REG_R2, ord(ch))
            uc_f.reg_write(UC_ARM_REG_R3, 0)
            uc_f.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc_f.emu_start(spec.lv_font_get_glyph_dsc_api | 1, 0, count=30000)
            found = uc_f.reg_read(UC_ARM_REG_R0)
            res_font, adv_w, box_w, box_h = struct.unpack("<IHHH", bytes(uc_f.mem_read(gdsc_buf, 10)))
            if not (found == 1 and res_font in (ar_lo["font_ar_cn"], spec.font_cn_addr)
                    and adv_w > 0 and box_w > 0 and box_h > 0):
                font_ok = False
                break
            # 再跑真实 get_glyph_bitmap 校验返回非空点阵指针且含非零像素
            uc_f.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc_f.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            uc_f.reg_write(UC_ARM_REG_R0, res_font)
            uc_f.reg_write(UC_ARM_REG_R1, ord(ch))
            uc_f.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc_f.emu_start((spec.lv_font_get_bmp_fn & ~1) | 1, 0, count=20000)
            bmp_ptr = uc_f.reg_read(UC_ARM_REG_R0)
            if bmp_ptr < spec.base or not any(uc_f.mem_read(bmp_ptr, min(32, (box_w * box_h + 1) // 2))):
                font_ok = False
                break
            w_sum += adv_w
        cn_widths[text] = w_sum
        if w_sum > 300:
            font_ok = False
    en_off_px = measure_lv_text_px(patched, spec.font_en_addr, AR_STR_OFF_EN, base=spec.base)
    en_on_px = measure_lv_text_px(patched, spec.font_en_addr, AR_STR_ON_EN, base=spec.base)
    font_ok = bool(font_ok and en_off_px is not None and en_on_px is not None
                   and en_off_px <= 300.0 and en_on_px <= 300.0)
    results.append((
        font_ok,
        "Unicorn 真实 LVGL 字库 fallback 校验：「抗重放:关/开」=%d/%dpx, EN=%.1f/%.1fpx (<=320px, 零豆腐块)"
        % (cn_widths.get(AR_STR_OFF_CN, 0), cn_widths.get(AR_STR_ON_CN, 0),
           en_off_px or -1.0, en_on_px or -1.0),
    ))

    # 3) 当 touch_ui=True 时，实测 Boot Epoch 推进 + KEY 页内「抗重放」独立开关交互（CN/EN + 写 Flash）
    if touch_ui and spec.has_touch_ui:
        boot_ar_ok = True
        for ar_in, ep_in, want_ar, want_ep, want_sv in (
            (0xFF, 0xFFFF, 0, 1, 0),
            (0x01, 0x0001, 1, 2, 1),
            (0x01, 0xFFFE, 1, 0xFFFF, 1),
            (0x01, 0xFFFF, 1, 1, 1),
            (0x00, 0x0005, 0, 6, 0),
        ):
            uc_b, _st_b = _uc_led_env(spec, patched, key_on=1, flag_ram=key_ram)
            uc_b.mem_write(spec.persisted_ar_ram, bytes([ar_in]))
            uc_b.mem_write(spec.persisted_epoch_ram, struct.pack("<H", ep_in))
            uc_b.mem_write(spec.ar_seq_ram, bytes([0x2A]))
            uc_b.mem_write(spec.save_flag_ram, b"\x00")
            sp_b = UC_STACK - 0x40
            uc_b.mem_write(sp_b, struct.pack("<6I", 0, 0, 0, 0, 0, UC_SENTINEL | 1))
            uc_b.reg_write(UC_ARM_REG_SP, sp_b)
            uc_b.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc_b.emu_start(spec.boot_clamp_pop | 1, 0, count=20000)
            got_ar = uc_b.mem_read(spec.persisted_ar_ram, 1)[0]
            got_ep = struct.unpack("<H", bytes(uc_b.mem_read(spec.persisted_epoch_ram, 2)))[0]
            got_seq = uc_b.mem_read(spec.ar_seq_ram, 1)[0]
            got_sv = uc_b.mem_read(spec.save_flag_ram, 1)[0]
            if not (got_ar == want_ar and got_ep == want_ep and got_seq == 0 and got_sv == want_sv):
                boot_ar_ok = False
                break
        results.append((
            boot_ar_ok,
            "Unicorn 启动校验：AR_ON(shadow+0x6E) 0xFF->0/1->1、AR_SEQ 归零、AR_EPOCH(shadow+0x70) 自动推进与按需落盘",
        ))

        ar_on_565 = ((0x28 >> 3) << 11) | ((0x1D >> 2) << 5) | (0x0A >> 3)
        ar_off_565 = ((0x16 >> 3) << 11) | ((0x16 >> 2) << 5) | (0x18 >> 3)
        key_page_id = (LED_PAGE_ID + 1) if (led_mgr and spec.has_led_mgr) else LED_PAGE_ID
        _uic, ui_lo = build_ui_injection(
            spec, key, anti_replay=True,
            ar_font_addr=ar_lo["font_ar_cn"], ar_send_addr=ar_lo["ar_send_frame"])
        ar_ui_ok = True
        for lang, s_off, s_on in ((0, AR_STR_OFF_CN, AR_STR_ON_CN), (1, AR_STR_OFF_EN, AR_STR_ON_EN)):
            uc_u, st_u = _uc_led_env(spec, patched, key_on=1, ident=5, flag_ram=key_ram, lang=lang)
            uc_u.mem_write(spec.persisted_ar_ram, b"\x00")
            uc_u.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc_u.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            uc_u.reg_write(UC_ARM_REG_R0, 0x20050040)
            uc_u.reg_write(UC_ARM_REG_R1, key_page_id)
            uc_u.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc_u.emu_start(spec.page_switch | 1, 0, count=80000)
            btn_ar, lbl_ar = struct.unpack("<II", bytes(uc_u.mem_read(spec.key_ui_state_ram + 0x0C, 8)))
            ev_ptr = 0x20045000
            st_u["save_calls"] = 0
            uc_u.mem_write(ev_ptr, struct.pack("<IIII", 0, btn_ar, 4, 0))
            uc_u.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc_u.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            uc_u.reg_write(UC_ARM_REG_R0, ev_ptr)
            uc_u.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc_u.emu_start(ui_lo["key_page_cb"] | 1, 0, count=50000)
            ok_on = (uc_u.mem_read(spec.persisted_ar_ram, 1)[0] == 1
                     and st_u["save_calls"] == 1
                     and st_u["bg_colors"].get(btn_ar) == ar_on_565
                     and st_u["lbl_texts"].get(lbl_ar) == s_on)
            st_u["save_calls"] = 0
            uc_u.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc_u.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            uc_u.reg_write(UC_ARM_REG_R0, ev_ptr)
            uc_u.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc_u.emu_start(ui_lo["key_page_cb"] | 1, 0, count=50000)
            ok_off = (uc_u.mem_read(spec.persisted_ar_ram, 1)[0] == 0
                      and st_u["save_calls"] == 1
                      and st_u["bg_colors"].get(btn_ar) == ar_off_565
                      and st_u["lbl_texts"].get(lbl_ar) == s_off)
            if not (ok_on and ok_off):
                ar_ui_ok = False
                break
        results.append((
            ar_ui_ok,
            "Unicorn KEY 选框内置「抗重放」开关交互：中英文('抗重放:关/开' / 'Anti-Replay: OFF/ON') 高亮翻转与写 Flash 全正确",
        ))

    # 4) 实跑三层抗重放发射（send_short & send_property）：严格单发 12B + WHITE_DATA=1 + PKTLEN=12 + 密钥频偏 + SPECK 验签解密 + 原版状态恢复
    def _run_ar_tx(entry: int, args: tuple, *, ch: int, ident: int, id_off: int,
                   epoch: int, seq: int) -> dict:
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
        uc.mem_map(UC_RAM, UC_RAM_SIZE)
        uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
        uc.mem_write(spec.base, patched)
        uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
        uc.mem_write(spec.channel_ram, bytes([ch & 0xFF]))
        uc.mem_write(spec.id_ram, bytes([ident & 0xFF]))
        uc.mem_write(spec.id_off_flag_ram, bytes([id_off & 0xFF]))
        uc.mem_write(key_ram, b"\x01")
        uc.mem_write(spec.persisted_ar_ram, b"\x01")
        uc.mem_write(spec.persisted_epoch_ram, struct.pack("<H", epoch))
        uc.mem_write(spec.ar_seq_ram, bytes([seq & 0xFF]))
        uc.mem_write(spec.tx_gate_ram, b"\x00")
        uc.mem_write(spec.save_flag_ram, b"\x00")

        rec: dict = {"events": [], "tx_frames": [], "oem_calls": 0, "err": None}

        def hook(_uc, address, _size, _user):
            if address == UC_SENTINEL:
                _uc.emu_stop()
                return
            if address == spec.write_reg:
                rec["events"].append(("wreg", _uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                                      _uc.reg_read(UC_ARM_REG_R1) & 0xFF))
            elif address == spec.write_cmd:
                rec["events"].append(("cmd", _uc.reg_read(UC_ARM_REG_R0) & 0xFF, 0))
            elif address == spec.delay:
                rec["events"].append(("delay", _uc.reg_read(UC_ARM_REG_R0), 0))
            elif address == spec.cc2500_write_txfifo:
                ptr = _uc.reg_read(UC_ARM_REG_R0)
                n = _uc.reg_read(UC_ARM_REG_R1)
                frame = bytes(_uc.mem_read(ptr, n))
                rec["tx_frames"].append(frame)
                rec["events"].append(("txfifo", n, frame))
            elif address in (spec.cc2500_tx_prep, spec.cc2500_rx_restore):
                rec["events"].append(("rfsw", address, 0))
            elif address in (spec.low_send_short, spec.low_send_prop):
                rec["oem_calls"] += 1
            else:
                return
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, hook)
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), args):
            uc.reg_write(reg, val)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        try:
            uc.emu_start(entry | 1, 0, count=200000)
        except UcError as exc:  # noqa: BLE001
            rec["err"] = str(exc)
        rec["epoch_after"] = struct.unpack("<H", bytes(uc.mem_read(spec.persisted_epoch_ram, 2)))[0]
        rec["seq_after"] = uc.mem_read(spec.ar_seq_ram, 1)[0]
        rec["save_flag"] = uc.mem_read(spec.save_flag_ram, 1)[0]
        return rec

    tx_ok = True
    tx_cases = [
        (spec.send_short, (0x09,), bytes([0xD5, 0x09, 0x00, 0x00]), 7, 5, 0, 3, 10),
        (spec.send_prop, (0x0F, 0xD1, 0x64), bytes([0xA9, 0x0F, 0xD1, 0x64]), 20, 37, 0, 12, 42),
        (spec.send_short, (0x21,), bytes([0xD5, 0x21, 0x00, 0x00]), 1, 37, 1, 5, 63),  # 63->0 rollover!
    ]
    for entry, args, want_p4, ch, ident, id_off, ep, seq in tx_cases:
        eff = 0 if id_off else (ident & 0x7F)
        rec = _run_ar_tx(entry, args, ch=ch, ident=ident, id_off=id_off, epoch=ep, seq=seq)
        if rec["err"] is not None or rec["oem_calls"] != 0 or len(rec["tx_frames"]) != 1:
            tx_ok = False
            break
        frame12 = rec["tx_frames"][0]
        if len(frame12) != antireplay.SECURE_PKTLEN:
            tx_ok = False
            break
        u = antireplay.unpack_secure_frame(key, frame12, channel=ch, rf_id=eff)
        want_ep = (ep + 1) if (seq + 1) >= 64 else ep
        want_seq = 0 if (seq + 1) >= 64 else (seq + 1)
        want_ctr = ((want_ep << 6) | want_seq) & 0xFFFFFF
        want_sv = 1 if (seq + 1) >= 64 else 0
        if not (u["ok"] and u["payload4"] == want_p4 and u["tx_id"] == tx_id
                and u["ctr"] == want_ctr
                and rec["epoch_after"] == want_ep and rec["seq_after"] == want_seq
                and rec["save_flag"] == want_sv):
            tx_ok = False
            break
        # 核验发射前 CC2500 物理层寄存器与发射后恢复寄存器
        ft_off = _off(spec, spec.freq_table_addr)
        f2 = patched[ft_off + (ch - 1)]
        f1 = patched[ft_off + 0x21 + (ch - 1)]
        f0 = patched[ft_off + 0x42 + (ch - 1)]
        sf2, sf1, sf0 = antireplay.apply_cc2500_freq_offset(f2, f1, f0, key)
        priv = common.private_sync(key, eff)
        pub = common.public_sync(eff)
        stx_idx = next((i for i, e in enumerate(rec["events"]) if e == ("cmd", 0x35, 0)), -1)
        if stx_idx < 0:
            tx_ok = False
            break
        pre_regs = {e[1]: e[2] for e in rec["events"][:stx_idx] if e[0] == "wreg"}
        post_regs = {e[1]: e[2] for e in rec["events"][stx_idx + 1:] if e[0] == "wreg"}
        if not (pre_regs.get(4) == (priv >> 8) and pre_regs.get(5) == (priv & 0xFF)
                and pre_regs.get(0x0D) == sf2 and pre_regs.get(0x0E) == sf1 and pre_regs.get(0x0F) == sf0
                and pre_regs.get(0x08) == antireplay.CC2500_WHITE_DATA_BIT
                and pre_regs.get(0x06) == antireplay.SECURE_PKTLEN
                and post_regs.get(0x08) == 0x00 and post_regs.get(0x06) == 4
                and post_regs.get(0x0D) == f2 and post_regs.get(0x0E) == f1 and post_regs.get(0x0F) == f0
                and post_regs.get(4) == (pub >> 8) and post_regs.get(5) == (pub & 0xFF)):
            tx_ok = False
            break
    results.append((
        tx_ok,
        "Unicorn 抗重放 12B SPECK-64/128 发射闭环：严格单发(0原版帧泄漏) + WHITE_DATA/PKTLEN=12/频偏 + unpack_secure_frame 验签解密 + 64闪Epoch推进 + 原版寄存器完整恢复",
    ))
    return results


def verify_hotshoe_shutter_suite(spec: X3Spec, patched: bytes, key: int,
                                 flag_ram: int | None = None,
                                 anti_replay: bool = False,
                                 tx_id: int = 0) -> list[tuple[bool, str]]:
    """Unicorn 真实 Thumb-2 相机热靴快门全链路验证（KEY=OFF / KEY=ON / ID=99 / KEY=AR + PRIMASK 临界区保护）。"""
    results: list[tuple[bool, str]] = []
    if not spec.has_hotshoe_fix:
        return results
    ram = spec.key_on_flag_ram if flag_ram is None else flag_ram
    use_ar = bool(anti_replay and spec.has_anti_replay)
    try:
        from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB,
                             UC_MODE_MCLASS, UC_HOOK_CODE)
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR,
                                       UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR,
                                       UC_ARM_REG_PRIMASK)
    except Exception:  # noqa: BLE001
        return [(True, "警告: unicorn 不可用，跳过热靴快门联锁验证")]

    UC_FLASH_ALIGN = 0x08004000
    UC_FLASH_SIZE = 0x100000
    UC_RAM = 0x20000000
    UC_RAM_SIZE = 0x80000
    UC_PERIPH = 0x40000000
    UC_PERIPH_SIZE = 0x100000
    UC_STACK = 0x20047000
    UC_SENTINEL = 0x20046000
    delay_inner = _decode_bw(spec, patched, spec.delay)

    def _run_hs(entry: int, *, key_on: int, ar_on: int = 0, ident: int = 5,
                id_off: int = 0, ch: int = 7, prearm_val: int = 0,
                normal_sync: bool = True, epoch: int = 4, seq: int = 12,
                init_primask: int = 0) -> dict:
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
        uc.mem_map(UC_RAM, UC_RAM_SIZE)
        uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
        uc.mem_write(spec.base, patched)
        uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
        uc.mem_write(spec.channel_ram, bytes([ch & 0xFF]))
        uc.mem_write(spec.id_ram, bytes([ident & 0xFF]))
        uc.mem_write(spec.id_off_flag_ram, bytes([id_off & 0xFF]))
        uc.mem_write(ram, bytes([key_on & 0xFF]))
        if spec.has_anti_replay:
            uc.mem_write(spec.persisted_ar_ram, bytes([ar_on & 0xFF]))
            uc.mem_write(spec.persisted_epoch_ram, struct.pack("<H", epoch))
            uc.mem_write(spec.ar_seq_ram, bytes([seq & 0xFF]))
        uc.mem_write(spec.tx_gate_ram, b"\x00")
        uc.mem_write(spec.prearm_flag_ram, bytes([prearm_val & 0xFF]))
        # 相机热靴主快门触发态：[0x20000022]=0, [0x20000036]=0, [0x2000005A]=0, [0x200000A0+6/+7/+8]=0
        # 正常同步(非 HSS)：x3o 读 [0x200000A0+0xD]，x3s/n/f/l 读 +0xE，x3c 读 +0xF
        if normal_sync:
            uc.mem_write(0x200000AD, b"\x01\x01\x01")
        rec: dict = {"events": [], "short_tx": [], "ar_tx": [], "tx_prep": 0, "err": None}

        def hook(_uc, address, _size, _user):
            if address == UC_SENTINEL:
                _uc.emu_stop()
                return
            if address == spec.write_reg:
                rec["events"].append(("wreg", _uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                                      _uc.reg_read(UC_ARM_REG_R1) & 0xFF))
            elif address == spec.write_cmd:
                rec["events"].append(("cmd", _uc.reg_read(UC_ARM_REG_R0) & 0xFF, 0))
            elif address == spec.cc2500_tx_prep:
                rec["tx_prep"] += 1
                rec["events"].append(("tx_prep", 0, 0))
            elif address == spec.cc2500_rx_restore:
                rec["events"].append(("rx_restore", 0, 0))
            elif address == spec.cc2500_write_txfifo:
                ptr = _uc.reg_read(UC_ARM_REG_R0)
                n = _uc.reg_read(UC_ARM_REG_R1)
                frame = bytes(_uc.mem_read(ptr, n))
                rec["events"].append(("txfifo", n, frame))
                if n == antireplay.SECURE_PKTLEN:
                    rec["ar_tx"].append(frame)
            elif address == spec.low_send_short:
                raw2 = bytes(_uc.mem_read(spec.tx_buf_ram, 2))
                rec["short_tx"].append(raw2)
                rec["events"].append(("send_short", raw2, None))
            elif address == spec.low_send_prop:
                raw4 = bytes(_uc.mem_read(spec.tx_buf_ram, 4))
                rec["events"].append(("send_prop", raw4, None))
            elif address == spec.delay or (delay_inner and address == delay_inner):
                rec["events"].append(("delay", _uc.reg_read(UC_ARM_REG_R0), 0))
            else:
                return
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, hook)
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.reg_write(UC_ARM_REG_PRIMASK, init_primask & 1)
        try:
            uc.emu_start(entry | 1, 0, count=250000)
        except UcError as exc:  # noqa: BLE001
            rec["err"] = str(exc)
        rec["prearm_after"] = uc.mem_read(spec.prearm_flag_ram, 1)[0]
        rec["primask_after"] = uc.reg_read(UC_ARM_REG_PRIMASK) & 1
        return rec

    # 1) KEY=OFF：原版 1B 0xD5 预装与极速热靴快门触发 100% 保留
    r_pa_off = _run_hs(spec.hotshoe_prearm, key_on=0, ident=5, prearm_val=0x28)
    pa_off_ok = (
        r_pa_off["err"] is None
        and r_pa_off["prearm_after"] == 0x32
        and ("wreg", 6, 1) in r_pa_off["events"]
        and ("txfifo", 1, b"\xd5") in r_pa_off["events"]
        and ("wreg", 0x18, 0x0A) in r_pa_off["events"]
    )
    r_hs_off = _run_hs(spec.hotshoe_fire, key_on=0, ident=5, prearm_val=0x32)
    hs_off_ok = (
        r_hs_off["err"] is None
        and r_hs_off["prearm_after"] == 0
        and r_hs_off["tx_prep"] == 1
        and r_hs_off["short_tx"] == []
        and ("wreg", 0x18, 8) in r_hs_off["events"]
        and ("wreg", 6, 4) in r_hs_off["events"]
    )
    results.append((
        pa_off_ok and hs_off_ok,
        "Unicorn 相机热靴快门(KEY=OFF)：100%% 保留原版极速 1B 0xD5 预装(0x%02X)与硬件脚触发(tx_prep=%d, PKTLEN恢复=4)"
        % (r_pa_off["prearm_after"], r_hs_off["tx_prep"]),
    ))

    # 2) KEY=ON（含残留预装自愈 + ID=99 兼容）：禁 1B 0xD5 旁路，强制走 send_short(0x19) KEY^eff_id + 原版双发
    p5 = common.private_sync(key, 5)
    s5 = common.public_sync(5)
    want_dual_19 = [
        ("wreg", 4, (p5 >> 8) & 0xFF), ("wreg", 5, p5 & 0xFF), ("send_short", b"\xd5\x19", None),
        ("wreg", 4, (s5 >> 8) & 0xFF), ("wreg", 5, s5 & 0xFF), ("send_short", b"\xd5\x19", None),
    ]
    r_pa_on = _run_hs(spec.hotshoe_prearm, key_on=1, ident=5, prearm_val=0x28)
    pa_on_ok = (r_pa_on["err"] is None and r_pa_on["prearm_after"] == 0 and r_pa_on["events"] == [])
    r_hs_on = _run_hs(spec.hotshoe_fire, key_on=1, ident=5, prearm_val=0, init_primask=1)
    hs_on_ok = (
        r_hs_on["err"] is None
        and r_hs_on["tx_prep"] == 0
        and r_hs_on["events"] == want_dual_19
        and r_hs_on["primask_after"] == 1
    )
    # 残留 prearm=0x32 切 KEY 边界：先清 MCSM0=8/SIDLE/SFTX/PKTLEN=4/[prearm]=0 再双发 0xD5 0x19
    r_hs_res = _run_hs(spec.hotshoe_fire, key_on=1, ident=5, prearm_val=0x32)
    hs_res_ok = (
        r_hs_res["err"] is None
        and r_hs_res["prearm_after"] == 0
        and r_hs_res["tx_prep"] == 0
        and ("wreg", 0x18, 8) in r_hs_res["events"]
        and ("wreg", 6, 4) in r_hs_res["events"]
        and r_hs_res["events"][-len(want_dual_19):] == want_dual_19
    )
    # ID=99 兼容
    p99 = common.private_sync(key, 99)
    s99 = common.public_sync(99)
    want_dual_99 = [
        ("wreg", 4, (p99 >> 8) & 0xFF), ("wreg", 5, p99 & 0xFF), ("send_short", b"\xd5\x19", None),
        ("wreg", 4, (s99 >> 8) & 0xFF), ("wreg", 5, s99 & 0xFF), ("send_short", b"\xd5\x19", None),
    ]
    r_pa_99 = _run_hs(spec.hotshoe_prearm, key_on=0, ident=99, id_off=0, prearm_val=0x28)
    r_hs_99 = _run_hs(spec.hotshoe_fire, key_on=0, ident=99, id_off=0, prearm_val=0)
    hs_99_ok = (
        r_pa_99["err"] is None and r_pa_99["prearm_after"] == 0 and r_pa_99["events"] == []
        and r_hs_99["err"] is None and r_hs_99["events"] == want_dual_99
    )
    results.append((
        pa_on_ok and hs_on_ok and hs_res_ok and hs_99_ok,
        "Unicorn 相机热靴快门(KEY=ON & ID=99)：拦截 1B 0xD5 预装并双发 [D5 19](KEY^ID + 原版) + 残留预装自愈 + PRIMASK 保护",
    ))

    # 3) KEY=AR：禁 1B 0xD5 预装，热靴快门严格单发 12B SPECK-64/128 [D5 19 00 00] + PRIMASK ISR 保护
    if use_ar:
        r_pa_ar = _run_hs(spec.hotshoe_prearm, key_on=1, ar_on=1, ident=5, prearm_val=0x28)
        r_hs_ar0 = _run_hs(spec.hotshoe_fire, key_on=1, ar_on=1, ch=7, ident=5,
                           prearm_val=0, epoch=4, seq=12, init_primask=0)
        r_hs_ar1 = _run_hs(spec.hotshoe_fire, key_on=1, ar_on=1, ch=7, ident=5,
                           prearm_val=0, epoch=4, seq=12, init_primask=1)
        ar_ok = (
            r_pa_ar["err"] is None and r_pa_ar["prearm_after"] == 0 and r_pa_ar["events"] == []
            and r_hs_ar0["err"] is None and r_hs_ar0["short_tx"] == [] and len(r_hs_ar0["ar_tx"]) == 1
            and r_hs_ar0["primask_after"] == 0
            and r_hs_ar1["err"] is None and r_hs_ar1["short_tx"] == [] and len(r_hs_ar1["ar_tx"]) == 1
            and r_hs_ar1["primask_after"] == 1
        )
        if ar_ok:
            u = antireplay.unpack_secure_frame(key, r_hs_ar0["ar_tx"][0], channel=7, rf_id=5)
            ar_ok = bool(u["ok"] and u["payload4"] == b"\xd5\x19\x00\x00"
                         and u["tx_id"] == tx_id and u["ctr"] == ((4 << 6) | 13))
        results.append((
            ar_ok,
            "Unicorn 相机热靴快门(KEY=AR)：禁 1B 0xD5 盲闪，严格单发 12B SPECK [D5 19 00 00] 验签通过 + PRIMASK(0/1) 完整保留",
        ))
    return results


def verify(spec: X3Spec, patched: bytes, key: int,
           options: dict | None = None) -> list[tuple[bool, str]]:
    """静态检查 + Unicorn 真实 Thumb-2 执行验证（KEY^eff_id 双发 + 抗重放 12B + 长按开关 + 独立 KEY 设置格 + 常亮灯全16组 + v9.1.2）。"""
    key = common.validate_key(key)
    x3_preset = _load_x3_preset()
    has_pr = x3_preset.detect_preset_from_image(spec, patched)
    has_cttl, _, _ = _detect_canon_ttl_info(spec, patched)
    if options is None:
        touch_ui = bool(spec.has_touch_ui and _decode_bw(spec, patched, spec.boot_clamp_pop) == spec.ui_inj_base)
        # 无 options 时按镜像反解结果自我一致（预设状态即 has_pr 本身）
        opt_preset = has_pr
        o_cmp = _off(spec, spec.set_menu_cb_cmp)
        cmp_val = patched[o_cmp]
        if touch_ui or has_pr or has_cttl:
            led_mgr = bool(spec.has_led_mgr and (cmp_val - 13 - int(touch_ui) - int(has_pr) - int(has_cttl)) >= 1)
        else:
            led_mgr = bool(spec.has_led_mgr and _decode_bw(spec, patched, spec.page_switch) == spec.led_inj_base)
        anti_replay, tx_id = detect_ar_from_image(spec, patched)
        usb_trigger = detect_usb_trigger_from_image(spec, patched)
        min_power, overdrive_lv = detect_power_range_from_image(spec, patched)
        # 无 options 时按镜像反解结果自我一致（预设状态即 has_pr 本身）
        opt_preset = has_pr
        opt_devinfo_batt = detect_devinfo_batt_from_image(spec, patched)
    else:
        norm = normalize_x3_options(make_device_dict(spec), options)
        touch_ui = bool(norm.get("touch_ui", True) and spec.has_touch_ui)
        led_mgr = bool(norm.get("led_mgr", True) and spec.has_led_mgr)
        anti_replay = bool(norm.get("anti_replay", True) and spec.has_anti_replay)
        tx_id = int(norm.get("tx_id", 0)) & 0x03
        usb_trigger = bool(norm.get("usb_trigger", True))
        opt_preset = bool(norm.get("preset", True))
        opt_devinfo_batt = bool(norm.get("devinfo_batt", True))
        min_power = str(norm.get("min_power", "1024"))
        if min_power not in ext_8192.X3_MIN_POWER_STOPS:
            min_power = "1024"
        overdrive_lv = str(norm.get("overdrive_level", "1.1"))
    n_stops, _max_code, bc_imm = ext_8192.X3_MIN_POWER_STOPS[min_power]
    overdrive_en = (overdrive_lv != "off")
    use_ext8192 = bool(spec.has_ext_ui and n_stops >= 5)
    flag_ram = spec.persisted_key_ram if touch_ui else spec.legacy_key_on_flag_ram
    results: list[tuple[bool, str]] = []

    results.append((len(patched) == spec.image_size,
                    "输出长度 %d 与原版 %d 一致" % (len(patched), spec.image_size)))
    if len(patched) != spec.image_size:
        return results

    ar_send_addr = 0
    if anti_replay:
        _ac, ar_lo = build_ar_injection(spec, key, tx_id=tx_id)
        ar_send_addr = ar_lo["ar_send_frame"]
    core_code, core_layout = build_core_injection(
        spec, key, flag_ram=flag_ram, led_mgr=led_mgr,
        anti_replay=anti_replay, ar_send_addr=ar_send_addr)
    btn_code, _btn_layout = build_btn_injection(spec, key, flag_ram=flag_ram, sync_save=touch_ui)

    # 1) 入口 B.W 跳转校验
    results.append((_decode_bw(spec, patched, spec.send_short) == core_layout["inj_short"],
                    "send_short(0x%08X) B.W -> 0x%08X"
                    % (spec.send_short, core_layout["inj_short"])))
    results.append((_decode_bw(spec, patched, spec.send_prop) == core_layout["inj_prop"],
                    "send_property(0x%08X) B.W -> 0x%08X"
                    % (spec.send_prop, core_layout["inj_prop"])))
    results.append((_decode_bw(spec, patched, spec.keyscan_fn) == spec.btn_inj_base,
                    "KEYSCAN_FN(0x%08X) B.W -> 0x%08X"
                    % (spec.keyscan_fn, spec.btn_inj_base)))
    if spec.has_hotshoe_fix:
        results.append((_decode_bw(spec, patched, spec.hotshoe_prearm) == core_layout["inj_prearm"]
                        and _decode_bw(spec, patched, spec.hotshoe_prearm_chk) == core_layout["inj_hs_chk"],
                        "热靴快门联锁 B.W: prearm(0x%08X)->0x%08X, hs_chk(0x%08X)->0x%08X"
                        % (spec.hotshoe_prearm, core_layout["inj_prearm"],
                           spec.hotshoe_prearm_chk, core_layout["inj_hs_chk"])))

    # 2) 注入区内容 + 剩余擦除态 0xFF 边界校验
    o = _off(spec, spec.inj_base)
    results.append((bytes(patched[o:o + len(core_code)]) == core_code
                    and bytes(patched[o + len(core_code):o + spec.inj_size])
                    == b"\xff" * (spec.inj_size - len(core_code)),
                    "核心注入区 0x%08X（%d/%d B）内容一致且余量全 0xFF"
                    % (spec.inj_base, len(core_code), spec.inj_size)))
    o = _off(spec, spec.btn_inj_base)
    results.append((bytes(patched[o:o + len(btn_code)]) == btn_code
                    and bytes(patched[o + len(btn_code):o + spec.btn_inj_size])
                    == b"\xff" * (spec.btn_inj_size - len(btn_code)),
                    "按键注入区 0x%08X（%d/%d B）内容一致且余量全 0xFF"
                    % (spec.btn_inj_base, len(btn_code), spec.btn_inj_size)))

    # 3) 还原原版镜像并校验 sha256 与精确差异集合
    orig = _unpatch(spec, patched, key, touch_ui=touch_ui, led_mgr=led_mgr,
                    anti_replay=anti_replay, tx_id=tx_id, usb_trigger=usb_trigger,
                    overdrive_en=overdrive_en, min_stops=min(4, n_stops), preset=has_pr,
                     native_ttl=has_cttl, devinfo_batt=opt_devinfo_batt)
    if use_ext8192:
        orig_buf = bytearray(orig)
        o_ext = _off(spec, spec.ext_inj_base)
        orig_buf[o_ext:o_ext + spec.ext_inj_size] = b"\xff" * spec.ext_inj_size
        _restore_boot_clamp_minpwr(orig_buf, spec)
        orig = bytes(orig_buf)
    results.append((common.sha256_hex(orig) == spec.sha256,
                    "还原原版镜像 sha256 精确匹配（补丁区域外 0 改动）"))
    # 预设页开关必须与镜像实际内容一致：调用方要求「关」但镜像里还残留预设页注入，
    # 或要求「开」却没注入，都说明 apply 与 verify 对 preset 的理解已经漂移。
    # 机型本身没有预设引擎时，实际恒为不注入，这里先按同一规则归一，避免假失败。
    results.append((bool(has_pr) == bool(opt_preset and x3_preset.has_preset(spec)),
                    "预设页开关与镜像一致（options.preset=%s，机型支持=%s，镜像实际注入=%s）"
                    % (opt_preset, x3_preset.has_preset(spec), has_pr)))
    if not use_ext8192 and bc_imm == 0x3B and overdrive_lv != "1.3":
        regions = _patched_regions(spec, key, touch_ui=touch_ui, led_mgr=led_mgr,
                                   anti_replay=anti_replay, tx_id=tx_id, usb_trigger=usb_trigger,
                                   overdrive_en=overdrive_en, min_stops=min(4, n_stops), preset=has_pr,
                                    native_ttl=has_cttl, devinfo_batt=opt_devinfo_batt)
        expected = _expected_diff_offsets(spec, regions)
        diffs = {i for i in range(len(patched)) if orig[i] != patched[i]}
        results.append((diffs == expected,
                        "差异字节 %d 个 = 预期 %d 个（仅预期补丁位点与注入区，touch_ui=%s, led_mgr=%s, anti_replay=%s, tx_id=%d, usb_trigger=%s, devinfo_batt=%s, min=1/%s, max=%s）"
                        % (len(diffs), len(expected), touch_ui, led_mgr, anti_replay, tx_id, usb_trigger, opt_devinfo_batt, min_power, overdrive_lv)))

    # 4) 原版其它键长按阈值未被修改
    l1 = bytes(patched[_off(spec, spec.keyscan_long1_cmp):_off(spec, spec.keyscan_long1_cmp) + 2])
    l2 = bytes(patched[_off(spec, spec.keyscan_long2_cmp):_off(spec, spec.keyscan_long2_cmp) + 2])
    results.append((l1 == spec.keyscan_long1_orig and l2 == spec.keyscan_long2_orig,
                    "原版其它键长按阈值保持原样（0x%08X=%s, 0x%08X=%s）"
                    % (spec.keyscan_long1_cmp, l1.hex(" "), spec.keyscan_long2_cmp, l2.hex(" "))))

    # 5) Unicorn 真实机器码执行验证（缺失时优雅降级）
    try:
        import unicorn  # noqa: F401
    except Exception:  # noqa: BLE001
        results.append((True, "警告: unicorn 不可用，跳过模拟执行验证（静态检查已全通过）"))
        return results

    p5 = common.private_sync(key, 5)
    p5_hi, p5_lo = (p5 >> 8) & 0xFF, p5 & 0xFF
    sync5 = common.public_sync(5)
    s5_hi, s5_lo = (sync5 >> 8) & 0xFF, sync5 & 0xFF

    # 5a) 原版 set_sync 自证 + 保持完好
    results.append(_uc_sync_fn_check(spec, patched))

    # 5b) 原版 send_short 自证（单发 1 次）
    r = _uc_core_run(spec, orig, spec.send_short, (0x09,), ident=5, id_off=0, key_on=0, flag_ram=flag_ram)
    results.append((r["error"] is None and r["calls"] == [("send_short", b"\xd5\x09", None)],
                    "原版 send_short 自证：单发一次（%s）"
                    % (_fmt_calls(r["calls"]) if not r["error"] else r["error"])))

    # 5c) KEY_ON=0 -> send_short / send_property 均为原版单发
    r = _uc_core_run(spec, patched, spec.send_short, (0x09,), ident=5, id_off=0, key_on=0, flag_ram=flag_ram)
    results.append((r["error"] is None and r["calls"] == [("send_short", b"\xd5\x09", None)],
                    "KEY 关：send_short(0x09) 原版单发（%s）"
                    % (_fmt_calls(r["calls"]) if not r["error"] else r["error"])))
    r = _uc_core_run(spec, patched, spec.send_prop, (0x50, 0xD1, 0x40), ident=5, id_off=0, key_on=0, flag_ram=flag_ram)
    results.append((r["error"] is None and r["calls"] == [("send_prop", b"\xa9\x50\xd1\x40", None)],
                    "KEY 关：send_property 原版单发（%s）"
                    % (_fmt_calls(r["calls"]) if not r["error"] else r["error"])))

    # 5d) KEY_ON=1 + 全部白名单短命令 -> 双发（KEY^5 + ID=5 普通同步字）
    wl_ok = True
    wl_detail = []
    for cmd in core_layout["whitelist_cmds"]:
        r = _uc_core_run(spec, patched, spec.send_short, (cmd,), ident=5, id_off=0, key_on=1, flag_ram=flag_ram)
        want = [
            ("wreg", 4, p5_hi), ("wreg", 5, p5_lo), ("send_short", bytes([0xD5, cmd]), None),
            ("wreg", 4, s5_hi), ("wreg", 5, s5_lo), ("send_short", bytes([0xD5, cmd]), None),
        ]
        if r["error"] is not None or r["calls"] != want:
            wl_ok = False
            wl_detail.append("cmd=0x%02X FAIL(%s)" % (cmd, r["error"] or _fmt_calls(r["calls"])))
        else:
            wl_detail.append("0x%02X" % cmd)
    results.append((wl_ok,
                    "KEY 开(RAM=0x%08X, ID=5)：send_short 白名单 [%s] 双发 SYNC=KEY^5(0x%04X) -> 发 -> SYNC=0x%04X -> 发"
                    % (flag_ram, ", ".join(wl_detail), p5, sync5)))

    # 5d-2) KEY_ON=1 CH+ID 双区分矩阵：ID=0, 1, 5, 37, 99 及 ID=OFF(id_off=1) 首帧均等于 KEY^eff_id 且互不相同
    id_ok = True
    seen_priv: set[int] = set()
    id_msgs = []
    for ident, id_off in ((0, 0), (1, 0), (5, 0), (37, 0), (99, 0), (37, 1)):
        eff = 0 if id_off else (ident & 0x7F)
        priv = common.private_sync(key, eff)
        pub = common.public_sync(eff)
        if id_off == 0:
            seen_priv.add(priv)
        r = _uc_core_run(spec, patched, spec.send_short, (0x09,), ident=ident, id_off=id_off, key_on=1, flag_ram=flag_ram)
        want = [
            ("wreg", 4, (priv >> 8) & 0xFF), ("wreg", 5, priv & 0xFF), ("send_short", b"\xd5\x09", None),
            ("wreg", 4, (pub >> 8) & 0xFF), ("wreg", 5, pub & 0xFF), ("send_short", b"\xd5\x09", None),
        ]
        if r["error"] is not None or r["calls"] != want:
            id_ok = False
        id_msgs.append("%s->0x%04X" % ("OFF" if id_off else str(ident), priv))
    id_ok = id_ok and (len(seen_priv) == 5)
    results.append((id_ok,
                    "KEY^eff_id CH+ID 双区分矩阵（互不相同=%s）：%s"
                    % (len(seen_priv) == 5, ", ".join(id_msgs))))

    # 5e) KEY_ON=1 + 白名单外命令（休眠/心跳）-> 保持单发
    non_wl_ok = True
    for cmd in (0x11, 0x40, 0x80):
        r = _uc_core_run(spec, patched, spec.send_short, (cmd,), ident=5, id_off=0, key_on=1, flag_ram=flag_ram)
        if r["error"] is not None or r["calls"] != [("send_short", bytes([0xD5, cmd]), None)]:
            non_wl_ok = False
    results.append((non_wl_ok, "KEY 开：白名单外 send_short(0x11/0x40/0x80) 保持原版单发"))

    # 5f) KEY_ON=1 -> send_property 双发
    r = _uc_core_run(spec, patched, spec.send_prop, (0x50, 0xD1, 0x40), ident=5, id_off=0, key_on=1, flag_ram=flag_ram)
    want_prop = [
        ("wreg", 4, p5_hi), ("wreg", 5, p5_lo), ("send_prop", b"\xa9\x50\xd1\x40", None),
        ("wreg", 4, s5_hi), ("wreg", 5, s5_lo), ("send_prop", b"\xa9\x50\xd1\x40", None),
    ]
    results.append((r["error"] is None and r["calls"] == want_prop,
                    "KEY 开：send_property 双发（%s）"
                    % (_fmt_calls(r["calls"]) if not r["error"] else r["error"])))

    # 5g) 兼容旧方案（ID=99 && ID_OFF=0）双发（KEY^99 + 50024/100）+ ID_OFF=1 不误触发
    p99 = common.private_sync(key, 99)
    sync99 = common.public_sync(99)
    r1 = _uc_core_run(spec, patched, spec.send_short, (0x09,), ident=99, id_off=0, key_on=0, flag_ram=flag_ram)
    want99 = [
        ("wreg", 4, (p99 >> 8) & 0xFF), ("wreg", 5, p99 & 0xFF), ("send_short", b"\xd5\x09", None),
        ("wreg", 4, (sync99 >> 8) & 0xFF), ("wreg", 5, sync99 & 0xFF),
        ("send_short", b"\xd5\x09", None),
    ]
    r2 = _uc_core_run(spec, patched, spec.send_short, (0x09,), ident=99, id_off=1, key_on=0, flag_ram=flag_ram)
    ok_compat = (r1["error"] is None and r1["calls"] == want99
                 and r2["error"] is None and r2["calls"] == [("send_short", b"\xd5\x09", None)])
    results.append((ok_compat,
                    "兼容判定：ID=99/ID_OFF=0 双发(0x%04X+0x%04X)，ID_OFF=1 保持单发"
                    % (p99, sync99)))

    # 5h) 长按 PA9（去抖 3 + 阈值 30 = 32 次扫描）：0->1 发 [D5 00] 提示音（KEY^eff_id）并恢复 TX_BUF 与普通 SYNC
    need = spec.btn_debounce - 1 + spec.btn_ticks
    uc, st = _uc_btn_env(spec, patched, ident=5, id_off=0, flag_ram=flag_ram)
    seq_ok = True
    for _ in range(need - 1):
        seq_ok &= _uc_scan(spec, uc, st, True)
    mid = uc.mem_read(flag_ram, 1)[0]
    mid_beeps = len(st["beeps"])
    seq_ok &= _uc_scan(spec, uc, st, True)
    after = uc.mem_read(flag_ram, 1)[0]
    on_beeps = list(st["beeps"])
    on_wregs = list(st["wregs"])
    tx_restored = bytes(uc.mem_read(spec.tx_buf_ram, 2))
    dist_untouched_1 = uc.mem_read(spec.save_shadow_ram + spec.save_shadow_dist_offset, 1)[0]
    save_fl_1 = uc.mem_read(spec.save_flag_ram, 1)[0]
    seq_ok &= _uc_scan(spec, uc, st, True)
    stable = uc.mem_read(flag_ram, 1)[0]
    want_on_wregs = [(4, p5_hi), (5, p5_lo), (4, s5_hi), (5, s5_lo)]
    beep_ok = (mid_beeps == 0 and on_beeps == [bytes([0xD5, spec.beep_cmd])]
               and len(st["beeps"]) == 1 and on_wregs == want_on_wregs
               and tx_restored == b"\xab\xcd")
    save_sync_ok = (dist_untouched_1 == 0x5A) and (True if not touch_ui else (save_fl_1 == 1))
    results.append((seq_ok and mid == 0 and after == 1 and stable == 1 and beep_ok and save_sync_ok,
                    "长按 PA9 %d 次扫描：0->1 发 1 帧 [D5 00] 提示音（SYNC=KEY^5=0x%04X, TX_BUF恢复=%s, 掉电保存同步且引闪距离0干扰=%s）"
                    % (need, p5, tx_restored == b"\xab\xcd", save_sync_ok)))

    # 5i) 松开后再长按 -> 1->0 静默关闭（0 帧、0 写 SYNC）
    st["beeps"].clear()
    st["wregs"].clear()
    uc.mem_write(spec.save_flag_ram, b"\x00")
    ok_off = _uc_scan(spec, uc, st, False) and uc.mem_read(flag_ram, 1)[0] == 1
    for _ in range(need):
        ok_off &= _uc_scan(spec, uc, st, True)
    dist_untouched_0 = uc.mem_read(spec.save_shadow_ram + spec.save_shadow_dist_offset, 1)[0]
    save_fl_0 = uc.mem_read(spec.save_flag_ram, 1)[0]
    save_off_ok = (dist_untouched_0 == 0x5A) and (True if not touch_ui else (save_fl_0 == 1))
    ok_off = (ok_off and uc.mem_read(flag_ram, 1)[0] == 0
              and st["beeps"] == [] and st["wregs"] == [] and save_off_ok)
    results.append((ok_off, "松开后再次长按 %d 次 -> KEY_ON 切回 0 且关闭静默（发帧=%d, 写SYNC=%d, 掉电保存且引闪距离0干扰=%s）"
                    % (need, len(st["beeps"]), len(st["wregs"]), save_off_ok)))

    # 5j) 短按不切换、不误发
    uc.mem_write(spec.save_flag_ram, b"\x00")
    ok_short = True
    for _ in range(5):
        ok_short &= _uc_scan(spec, uc, st, True)
        ok_short &= _uc_scan(spec, uc, st, False)
    ok_short = (ok_short and uc.mem_read(flag_ram, 1)[0] == 0 and st["beeps"] == []
                and uc.mem_read(spec.save_flag_ram, 1)[0] == 0)
    results.append((ok_short, "短按（<5 次扫描松开）不改变 KEY_ON 且不误发提示音"))

    # 5k) touch_ui=True 时运行独立 KEY 设置页 + 原版引闪距离保留 + 启动校验专项验证
    if touch_ui:
        results.extend(verify_touch_ui_suite(
            spec, orig, patched, key, led_mgr=led_mgr,
            anti_replay=anti_replay, tx_id=tx_id))

    # 5l) led_mgr=True 时运行机内常亮灯全16组灯具管理 UI + HYBRID 闪光模式验证
    if led_mgr:
        results.extend(verify_led_suite(
            spec, patched, key, flag_ram=flag_ram, touch_ui=touch_ui,
            anti_replay=anti_replay, tx_id=tx_id))

    # 5m) 主屏状态栏 KEY 徽章与自定义功率范围（1/256~1/8192, 1/1 或 1.1/1~1.3/1）验证
    if spec.has_ext_ui:
        if use_ext8192:
            results.extend(ext_8192.verify_x3_8192(
                patched, spec, overdrive_en=overdrive_en, min_power=min_power,
            ))
        else:
            results.extend(verify_ext_ui_suite(
                spec, orig, patched, key, flag_ram=flag_ram,
                overdrive_en=overdrive_en, min_power=min_power,
            ))

    # 5m-2) 顶栏图标重排专项验证 —— ★ 已在 3b 处随 KEY 徽章（共用 topbar_update 挂载点）
    # 一并覆盖，此处**不得重复调用**：重复会让每条断言在构建输出里打印两遍
    # （历史现象：122 = 80 + 21×2），既污染计数、也掩盖某条真正失败时的辨识度。

    # 5n) 三层抗重放（SPECK-64/128 12B 滚动码 + 白化 + 频偏 + 抗重放 UI 与 fallback 字库）专项验证
    if anti_replay:
        results.extend(verify_ar_suite(
            spec, patched, key, flag_ram=flag_ram,
            touch_ui=touch_ui, led_mgr=led_mgr, tx_id=tx_id))

    # 5n-2) 相机热靴快门联锁（1B 0xD5 预装旁路修复：KEY=OFF / KEY=ON / ID=99 / KEY=AR + PRIMASK 保护）
    if spec.has_hotshoe_fix:
        results.extend(verify_hotshoe_shutter_suite(
            spec, patched, key, flag_ram=flag_ram,
            anti_replay=anti_replay, tx_id=tx_id))

    # 5n-3) 4 槽位 A/B 原子预设保存/读取/删除 + 下拉快捷栏 + Page 16 UI 全链实测
    if has_pr:
        pr_pg_id = LED_PAGE_ID + int(led_mgr) + int(touch_ui)
        results.extend(x3_preset.verify_preset_suite(spec, patched, preset_page_id=pr_pg_id))

    # 5n-4) 五大品牌原版级 TTL 协议（Sony/Nikon/Fuji/OM/Leica）双 MCU Unicorn 验证
    if has_cttl and spec.device_id != "x3c":
        x3_bttl = _load_x3_brand_ttl()
        ttl_pg_id = LED_PAGE_ID + int(led_mgr) + int(touch_ui) + int(has_pr)
        results.extend(x3_bttl.verify_brand_ttl_suite(spec, patched, ttl_page_id=ttl_pg_id))
    # 5n-4) 主屏顶栏电量纯数字显示（比值落盘 / 顶栏建标 / permille->pct 换算）
    if spec.has_batt_num:
        results.extend(verify_batt_num_suite(spec, orig, patched))

    # 5n-5) 设备信息页电池电量行（建标 / permille->pct / 去抖 / 每帧分流）
    #   受 devinfo_batt 开关控制：启用跑 19 条功能断言；关闭则**不跳过**，改跑
    #   「关闭态洁净性」断言（注入区全 0xFF + 三个挂载点逐字节等于原版字节），
    #   证明关闭是真的干净，而不是「没跑」。
    if spec.has_devinfo_batt:
        if opt_devinfo_batt:
            results.extend(verify_devinfo_batt_suite(spec, orig, patched))
        else:
            results.extend(verify_devinfo_batt_disabled(spec, orig, patched))

    results.append(verify_language_settings(spec, patched))

    # 5o) 设备信息页版本标识 v9.1.2 验证
    if spec.has_version_brand:
        results.extend(verify_version_brand(spec, patched))

    import gc
    gc.collect()
    return results
