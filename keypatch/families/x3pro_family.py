# -*- coding: utf-8 -*-
"""Godox X3 Pro 家族（Cortex-M4F, 基址 0x08020000）共用私有密钥 + 常亮灯管理补丁引擎。

适用机型：X3 Pro-N / X3 Pro-F / X3 Pro-O（与 X3 Pro-C/S 同架构，地址与 RAM/TouchGFX 布局逐台精确测定）。

核心升级：
1. **CH + ID 双区分私有同步字（`SYNC = KEY ^ (ID & 0x7F)`，向后兼容 `ID = 0 -> KEY`）**：
   - `inj_sync(id)`：`KEY_ON != 0` 时写 `KEY ^ (ID & 0x7F)`；`KEY_ON == 0` 时保留原版 `50024 // (ID + 1)`；
   - `TX4` / `TX2` 与 **RF 发送队列 `RF_PUMP`**（`[D5 89/88]`、`[A9 grp D3/D6/D1/D8]`、`[D5 00]` 等全部命令）
     在 `KEY_ON != 0` 时均先以 `KEY ^ ID` 发第 1 帧，再以 `50024 // (ID + 1)` 发第 2 帧，发完恢复 `KEY ^ ID`；
   - 长按 PA6 与触摸点击 `KEY ON` 的 `[D5 00]` 提示音同样使用 `KEY ^ ID`。
2. **触摸屏 KEY 开关（默认 `touch_ui=True`，掉电记忆）与长按 PA6 ≈1.5s 实时同步**：
   - 将设置菜单「引闪距离 / Trigger Dist」改名为 **「锁频模式 / KEY Mode」**，列表页 `KEY ON / KEY OFF`；
   - 旁路 `PA_POWER_FN` 衰减分支，锁定 CC2500 `PATABLE = 0xFF`（1-100m 满发射功率）。
3. **常亮灯灯具管理优化（默认 `led_mgr=True`，`--opt led_mgr=false` 可关闭）**：
   - 重构易误导的「闪光灯模式 / FlashLight Mode」与「LED 闪光灯 / Xenon FlashLight」标签为
     **「常亮灯管理 / LED Lamp Mgr」** 及 **「LED常亮灯 / 闪光灯模式」/「LED Lamp / Flash Mode」**；
   - 在代码洞向 TouchGFX `Font[33]` 与 `Font[43]` 注入校准的 4bpp A4 缺失字形（常/亮/管/理），
     原生 `ConstFont::getGlyph` + `GeneratedFont::getPixelData` 100% 命中，零豆腐块；
   - 经 `SetView` 末项直接进入常亮灯模式切换与分灯管理（`0xD5 89/88`、`0xA9 grp D3/D6/D1/D8`），并支持密钥双发。
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
import struct
import sys
import zlib

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
_ROOT_DIR = os.path.dirname(_KEYPATCH_DIR)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
import common  # noqa: E402
import ext_8192  # noqa: E402
import x3pro_led_prog as _led_prog  # noqa: E402
import x3pro_native_ttl as _native_ttl  # noqa: E402

# ===========================================================================
# 5 卡口共用持久化/暂存 RAM 与版本常量（全 5 卡口 0x20000D38 224B 环形区一致）
# ===========================================================================
SHADOW_RAM = 0x20000D38          # 224 B (0xE0) Flash 环形区镜像（原版仅用到 +0xD8）
DEDICATED_KEY_ON_RAM = 0x20000E14  # shadow + 0xDC (1B): 独立 KEY 开关（0/1，掉电记忆）
AR_ON_FLAG_RAM = 0x20000E15        # shadow + 0xDD (1B): 抗重放开关（0/1，掉电记忆）
AR_EPOCH_RAM = 0x20000E16          # shadow + 0xDE (u16 LE): 抗重放 Epoch（1..65535，掉电记忆）
FORCE_SAVE_RAM = 0x2000067D        # 写 1 触发原版 save_shadow_to_flash（写全 224 B）

# 易失暂存 RAM（5 卡口实测 0 原版引用，且与 x3pro/x3pros 的 rf_dual_ram=0x2000109B 零重叠）
KEY_DIST_ENC_REQ_RAM = 0x200010A0   # 旋钮在 KEY Mode 子页确认请求（0=无, 1=KEY ON, 2=KEY OFF, 3=抗重放切换，由 GUI tick 消费）
KEY_PAGE_FLAG_RAM = 0x2000109C      # 0 = 原版引闪距离(Trigger Dist), 1 = 独立锁频模式(KEY Mode)
KEY_TICK_CACHE_RAM = 0x2000109D     # Screen1_1View::handleTickEvent 缓存上次 KEY_ON 状态
AR_SEQ_RAM = 0x2000109E             # 抗重放 6-bit 滚动序号（0..63）
KEY_UI_READY_RAM = 0x2000109F       # SetView_DistanceView 独立 KEY 控件初始化完成标志
PRESET_FROM_DRAWER_RAM = 0x200010A1 # 1=从下滑菜单进入 SetView_PresetView（退出直返主屏），0=从设置页进入（退出回设置页）
DRAWER_PRESET_REQ_RAM = 0x200010A2  # 1=旋钮在下滑菜单第 10 项「预设」按下确认，由 Screen1_1View::handleTickEvent 消费
AR_PHY_CACHE_RAM = 0x200010A4       # u32: 抗重放 CC2500 温缓存签名 ((ch<<16)|(id<<8)|0xA5)，0=原版 PHY；热路径零 SCAL 达成 1/250s 全速同步
PRESET_ITEM_RAM = 0x20182000        # 下滑菜单第 4 行原生 SetView_Item 对象（~0x3E4 B，0x20180000..0x20180FFF 为 led_prog，此区全 5 版 100% 空闲）
PAGE_ID_RAM = 0x20000087            # 全 5 版统一全局当前页 ID（0=主屏, 1=设置, 0x0D=预设）

TX_RF_SW_GPIO = 0x42020800         # CC2500 射频开关 GPIO（pin1=TX, pin2=RX）
FW_VER_BRAND = b"v9.1.2\x00\x00"   # 全家族统一固件版本号（8 B 原位槽）


# ===========================================================================
# 主屏 KEY 指示 + 功率范围扩展（1/1024 ~ 1/1 ~ 1.1/1）+ 独立 KEY UI + 抗重放共享规格
# ===========================================================================
@dataclass(frozen=True)
class X3ProExtras:
    """5 卡口通用的扩展地址表（全部经 Capstone 反汇编 + Unicorn 实证测定）。"""
    ver_id: str                  # "x3pro_c" / "x3pro_s" / "x3pro_n" / "x3pro_f" / "x3pro_o"
    scan_rssi_swap: int          # 频道扫描排序时误写截尾和累加器的 mov r7, r2
    # 核心功率 RAM & TouchGFX Unicode::snprintf
    g_groups: int                # 16 组 × 10 B（C/S/N/F=0x20001644, O=0x2000164C）
    g_sys_cfg: int               # 系统配置（[+1]=min_power, [+2]=step, [+3]=亮度, [+9]=language 0=CN/1=EN）
    default_lang_store: int      # 初始化 g_sys_cfg[8:10] 的 strh.w，不经过存档读取路径
    preset_apply: int            # 将 0..7 号预设复制到当前拍摄设置，r0=槽位
    snprintf_fn: int             # touchgfx::Unicode::snprintf
    # 主屏 TopBar KEY 锁定指示（Font[4] + unique 'CH' tid + vt[47] tail）
    font4_glist: int
    font4_glist_lit: int
    font4_gdata: int
    font4_gdata_lit: int
    font4_n_insn: int
    tid_ch: int                  # 主屏左上角唯一 'CH' tid（Font[4]）
    topbar_fn: int               # Screen1_1View::vt[47] TopBar 刷新入口
    topbar_inv_bw: int           # vt[47] 尾部 4B `b.w invalidate` 地址
    topbar_inv_tgt: int          # invalidate 目标地址
    ml_dist_slot: int            # 保留字段（不再劫持，原版 Trigger Dist 100% 保留）
    ml_dist_orig: int
    pres_tb: int                 # Screen1_1Presenter::onTopBarChanged 地址
    # 功率范围扩展 1/1024 (0x64) ~ 1/1 (0x00) ~ 1.1/1 (0xFE)
    pwr_adj: int                 # 核心 M 功率步进调节函数（0.1 / 0.3 EV）
    pwr_all_top: int             # ALL 组上调触顶 `cbz r1, at_top` 地址（前 2B 为 ldrb r1,[r3,#1]）
    pwr_all_top_tgt: int         # ALL 组触顶标记目标地址
    pwr_codec_cmp: int           # step/min_power codec `cmp r3,#0x46` 地址（+8 为 `cmp r3,#0x5a`）
    pwr_codec_5a01: int          # `movw r2, #0x5a01` 地址
    pwr_codec_5a00: int          # `mov.w r2, #0x5a00` 地址
    sgp_cmp: int                 # Model::setGroupParam `cmp r3, #0x5a; bhi rej` 地址
    sgp_rej: int                 # Model::setGroupParam 拒绝跳转目标
    minp_cmp: int                # Model::setSetting min_power `cmp r2, #0x5a; beq ok` 地址
    minp_ok: int                 # Model::setSetting min_power 接受跳转目标
    step_5a: int                 # SetView_Step `movs r2, #0x5a` 地址
    str_512: int                 # TouchGFX UTF-16LE `'     512\0'` 地址
    gc_fn: int                   # GroupCard::render 入口
    gc_shift: int                # GroupCard 相对 X3Pro-C 的字段偏移（C=0, S/N/F/O=0x58）
    pm_fn: int                   # Screen1_1View::vt[+0x60] 触摸 +/- 功率调整入口
    fmt_fn: int                  # Screen1_1View::vt[+0x5c] 功率数字格式化入口
    # 版本号原位槽与唯一版本字符串指针（保留 ver_addr 原串不覆写，避免 ARM 编译器尾合并共享 '2'/'4'/'8' 被破坏成 '.2'！）
    ver_addr: int = 0
    ver_orig: bytes = b""
    ver_ptr_addr: int = 0
    # 独立第 15 项设置入口（锁频模式 / KEY Mode）+ 双模 SetView_DistanceView + 持久化/主屏 tick 同步
    unpack_settings: int = 0
    unpack_orig: bytes = b""
    sv_ctor_tail: int = 0
    sv_setup_tail: int = 0
    sv_sw_va: int = 0
    sv_click2_va: int = 0        # 偶数地址（cid=5: SetView_DistanceView，page=7, key=0x34）
    sv_spacer_lit: int = 0       # 0x05860000 -> 0x05EA0000
    sv_item_ctor: int = 0
    sv_scroll_add: int = 0
    sv_item_set_icon: int = 0
    sv_item_set_cid: int = 0
    from_utf8_fn: int = 0
    inv_fn: int = 0
    cont_add_fn: int = 0
    dist_get_fn: int = 0
    dist_setup_tail: int = 0
    dist_setup_orig: bytes = b""
    dist_click_cmp1: int = 0
    dist_ref_fn: int = 0
    dist_ref_tail: int = 0
    dist_ta_proto: int = 0x718   # TextAreaWithOneWildcard 原型偏移（C=0x718, S/N/F/O=0x79C）
    di_ctor_fn: int = 0
    di_setid_fn: int = 0
    tick_slot: int = 0
    tick_orig: int = 0
    # 1/1024 动态缩放字体 tid（Font[44] H=128 <-> Font[16] H=65，零裁切）
    gc_orig_tid: int = 0
    gc_small_tid: int = 0
    fmt_orig_tid: int = 0
    fmt_small_tid: int = 0
    fmt_ta_delta: int = 0x621C
    # 抗重放 CC2500 32 信道表 + 抗重放行通配符 tid + 温缓存低延迟同步钩子
    freq_f2_tbl: int = 0
    freq_f1_tbl: int = 0
    freq_f0_tbl: int = 0
    set_ch_fn: int = 0           # CC2500 set_channel 入口 (10 b5 04 46)，切换信道时失效 AR_PHY_CACHE_RAM
    prearm_fn: int = 0           # hotshoe_prearm 入口 (30 b5 01 24)，AR=1 时阻断 1B 0xD5 盲闪预装
    delay_us_tim: int = 0        # 硬件定时器精确微秒延时（用于 AR 精确 900us 发包窗口）
    f43_wc_tid: int = 0
    fdist_wc_tid: int = 0
    font4_n: int = 3
    gl_pwr_fn: int = 0           # 主屏 4 行列表 GroupListItem 功率格式化函数（修复 0xFE 显示 1/LED?0.6 -> 1.1/1 | 10.1）
    # SetView 第 15 项 & SetView_DistanceView 双模完整旋钮支持（顺/逆时针滚动 + 高亮 + 按下确认）
    enc_state_ram: int = 0       # 旋钮状态结构体地址（[+0]=mode, [+1]=idx；C/S/N/F=0x20000FB8, O=0x20000FC0）
    enc_sub_ram: int = 0         # 子菜单聚焦标志地址（C/S/N/F=0x20000FAE, O=0x20000FB6）
    enc_inc_p1_cmp: int = 0      # Encoder_Inc page=1(SetView) `cmp r3,#0xd; it hi; movhi r3,#0xd` 地址
    enc_inc_p7_slot: int = 0     # Encoder_Inc 跳转表 page=7(DistanceView) 表项地址
    enc_inc_p7_orig: int = 0     # Encoder_Inc page=7 原表项（含 Thumb bit）
    enc_inc_ret: int = 0         # Encoder_Inc epilogue 地址（pop {r3,r4,r5,pc} 或 pop {r4,pc}）
    enc_clk_p1_slot: int = 0     # Encoder_Click 跳转表 page=1(SetView) 表项地址
    enc_clk_p1_orig: int = 0     # Encoder_Click page=1 原表项（含 Thumb bit）
    enc_clk_p1_tail: int = 0     # Encoder_Click page=1 公共退出尾（清旋钮索引并返回）
    enc_clk_p7_slot: int = 0     # Encoder_Click 跳转表 page=7(DistanceView) 表项地址
    enc_clk_p7_orig: int = 0     # Encoder_Click page=7 原表项（含 Thumb bit）
    enc_clk_ret: int = 0         # Encoder_Click 公共返回地址（pop.w {r4..r11, pc}）
    sv_hl_bl: int = 0            # SetView::vt+0x34 清除第 14 项高亮的 4B `bl sv_item_setsel` 地址
    sv_item_setsel: int = 0      # SetView_Item::setSelected 地址
    dist_tick_slot: int = 0      # SetView_DistanceView vtable+0x24 (handleTickEvent) 槽位地址
    dist_tick_orig: int = 0      # SetView_DistanceView vtable+0x24 原值（含 Thumb bit）
    dist_hl_bl2: int = 0         # SetView_DistanceView::vt+0x38 清除 Row 1 高亮的 4B `bl di_setsel_fn` 地址
    di_setsel_fn: int = 0        # DistanceItem::setSelected 地址
    sv_setup_r4_delta: int = 0   # SetView::setupScreen 到达 sv_setup_tail 前 r4 相对 this 的偏移（S=0x3000, C/N/F/O=0）
    # 下滑菜单快捷预设入口（全 5 版 C/S/N/F/O：紧缩原版 3x3 卡片至 h=152，底行新增原生 SetView_Item「预设 / Preset」，支持触屏+旋钮+直返主屏）
    pdm_ctor_tail: int = 0       # PullDownMenu::ctor 尾部 4B `mov r0, r4; pop {r4, pc}` (204610bd)
    pdm_leg_fn: int = 0          # PullDownMenu::setLegacyMode 入口
    pdm_leg_caller: int = 0      # Screen1_1View 调用 pdm_leg_fn 的 4B `bl`
    pdm_sng_fn: int = 0          # PullDownMenu::setSingleMode 入口
    pdm_sng_caller: int = 0      # Screen1_1View 调用 pdm_sng_fn 的 4B `bl`
    pdm_setlang_tail: int = 0    # PullDownMenu::setLang 共享尾部 `pop.w {r4, lr}; b.w inv_fn`（补丁点为 +4 处 4B）
    pdm_sethl_disp: int = 0      # PullDownMenu::setHighlight 分发 `ldr r3,[sp,#4]; subs r1,r3,#1` (019b591e)
    pdm_sethl_ret: int = 0       # PullDownMenu::setHighlight 返回地址
    pdm_click_hit: int = 0       # PullDownMenu::handleClickEvent 命中检查 `movw r3, #0x239` (40f23923)
    pdm_click_remap: int = 0     # PullDownMenu::handleClickEvent `ldrb r3, [r6, #4]` 重映射入口
    pdm_click_disp: int = 0      # PullDownMenu::handleClickEvent `sxtb r1, r1` 分发入口
    pdm_click_ign: int = 0       # PullDownMenu::handleClickEvent 忽略点击退出地址
    s1_pdm_cb: int = 0           # Screen1_1View::onPullDownItem(this, idx) 入口
    s1_pdm_cb_cmp: int = 0       # s1_pdm_cb 处 `cmp r5, #8; bhi ret` (082d16d8)
    s1_pdm_cb_ret: int = 0       # s1_pdm_cb 返回地址 (`pop {r4, r5, r6, pc}`)
    s1_tick_slot: int = 0        # Screen1_1View vtable+0x24 (handleTickEvent) 槽位地址
    s1_tick_orig: int = 0        # Screen1_1View vtable+0x24 原值（含 Thumb bit）
    app_get_inst: int = 0        # touchgfx::Application::getInstance
    goto_preset: int = 0         # FrontendApplicationBase::gotoSetView_PresetViewScreenCoverTransitionEast
    goto_s1_west: int = 0        # FrontendApplicationBase::gotoScreen1_1ScreenSlideTransitionWest
    goto_sv_west: int = 0        # FrontendApplicationBase::gotoSetViewScreenSlideTransitionWest
    preset_exit_bw: int = 0      # SetView_PresetView::handleKeyEvent(0x30) 尾部 4B `b.w goto_sv_west`
    enc12_inc_cmp: int = 0       # Encoder_Inc sub_page==0x12 `cmp r2, #8; bls.w ...; movs r2, #8` 地址
    enc12_clk_cmp: int = 0       # Encoder_Click sub_page==0x12 `cmp r4, #8; bhi exit` 地址
    enc12_clk_exit: int = 0      # Encoder_Click sub_page==0x12 公共退出地址
    # 可定制功率下限 (1/256..1/8192) & 上限 (1/1, 1.1/1, 1.3/1) + 滚轮动态项数 + 开机/预设持久化保护
    step_wheel_n_addr: int = 0   # SetView_StepBase::ctor `movs r1, #6` (06 21) -> 2 * n_stops
    step_item_upd: int = 0       # StepItem::updateItem (10 b5 04 46 32 b9 05 29)
    step_sel_fn: int = 0         # SetView_Step::onMinPowerSelect (10 b5 04 46 05 29 3c d8)
    step_sync_fn: int = 0        # SetView_Step::vt[0x3C] (38 b5 04 46 c0 6b 01 21)
    step_anim_fn: int = 0        # ScrollWheel::animateToItem (called at step_sync_fn+0x38)
    enc_step_cw_cmp: int = 0     # Encoder_CW Step 页 `cmp r0,#5; it hs; movhs r0,#5` (052828bf0520)
    unpack_grp_cmp: int = 0      # unpack_group `cmp r3,#0x5b; it hs; movhs r3,#0x46` (5b2b28bf4623)
    unpack_syscfg_cmp: int = 0   # unpack_syscfg `cmp r2,#0x14` (14 2a)
    unpack_multi_cmp: int = 0    # unpack_settings Multi `cmp.w lr/ip,#0x5b` (be/bc f1 5b 0f)
    preset_grp_cmp: int = 0      # preset unpack_group `cmp r3,#0x5b; it hs; movhs r3,#0x46`
    preset_multi_cmp: int = 0    # preset unpack_multi `cmp r3,#0x5b; it hs; movhs r3,#0x46`
    preset_syscfg_cmp: int = 0   # preset unpack_syscfg `cmp r2,#0x14` (14 2a)


# ===========================================================================
# 家族规格描述
# ===========================================================================
@dataclass(frozen=True)
class X3ProSpec:
    device_id: str
    name: str
    model: str
    firmware_version: str
    image: str
    sha256: str
    out_name: str
    container_name: str
    image_size: int
    # 同步字函数
    sync_fn: int
    sync_patch_addr: int
    sync_cont: int
    # 低层发送入口 TX4 / TX2
    tx4: int
    tx4_resume: int
    tx2: int
    tx2_resume: int
    # RF FIFO 队列发送状态机 RF_PUMP / RF_ENQ
    rf_pump: int
    rf_pump_c0: int
    rf_pump_c3: int
    rf_pump_epi: int
    rf_enq: int
    rf_fifo: int
    rf_head_ram: int
    rf_dual_ram: int
    # 按键扫描与两处 PA6 长按 compare
    keyscan_fn: int
    keyscan_resume: int
    keyscan_orig: bytes          # 4 字节 push.w（注意 X3ProN 为 2de9f04f，F/O 为 2de9f84f）
    long_cmp_addr: int
    long_cmp_addr2: int
    # 辅助函数
    write_reg: int
    strobe: int
    delay_us: int
    radio_wake: int
    gpio_read: int
    gpio_write: int
    # RAM 变量地址（逐台精确测定）
    settings: int
    busy_flag: int
    tx_buf: int
    key_on_flag_ram: int         # 默认 touch_ui=True 持久化地址（= settings + dist_off）
    pa6_key_on_flag_ram: int     # touch_ui=False 纯 RAM 回退槽（BSS 尾部安全槽）
    btn_cnt_ram: int
    btn_latch_ram: int
    # CC2500 PA 满功率旁路 + TouchGFX UI 地址（逐台精确测定）
    pa_power_fn: int
    pa_patch_addr: int
    tgfx_texts_base: int
    tgfx_indices_base: int
    tgfx_get_text: int
    tgfx_tid_off: int
    tgfx_idx_off_addr: int
    tgfx_idx_off_orig: bytes
    tgfx_tid_on: int
    tgfx_idx_on_addr: int
    tgfx_idx_on_orig: bytes
    menu_cn_addr: int
    menu_en_addr: int
    model_set_setting: int
    ui_dist_set_fn: int
    ui_dist_set_orig: bytes
    ui_dist_click_fn: int
    screen_click_fn: int
    ui_dist_presenter_vtbl: int
    # 常亮灯灯具管理 UI & TouchGFX 字体表地址（逐台精确测定）
    font33_glist: int
    font33_glist_lit: int
    font33_gdata: int
    font33_gdata_lit: int
    font33_n: int
    font33_n_insn: int
    font43_glist: int
    font43_glist_lit: int
    font43_gdata: int
    font43_gdata_lit: int
    font43_n: int
    font43_n_insn: int
    fm_menu_cn_addr: int
    fm_menu_en_addr: int
    fm_str_patches: tuple[tuple[int, str, str], ...]
    fm_tids: tuple[tuple[int, int, str], ...]
    # 常量 / 注入区（严格 <= 0x081D0000，为 x3pro_led_prog 让出 0x081D0000..0x081EBFFF）
    extras: X3ProExtras | None = None
    base: int = 0x08020000
    inj_base: int = 0x081C0000
    inj_size: int = 0x6000
    sync_orig_10: bytes = bytes.fromhex("4cf268341344b4fbf3f4")
    tx4_orig: bytes = bytes.fromhex("10b5fff7")
    tx2_orig: bytes = bytes.fromhex("10b5fff7")
    rf_pump_c0_orig: bytes = bytes.fromhex("72b60122")
    rf_pump_c3_orig: bytes = bytes.fromhex("942a9cbf0132d3b2")
    long_cmp_orig: bytes = bytes.fromhex("212b")
    long_cmp_after: bytes = bytes.fromhex("ff2b")
    pa_patch_orig: bytes = bytes.fromhex("acb1")
    pa_patch_after: bytes = bytes.fromhex("15e0")
    menu_cn_orig: bytes = bytes.fromhex("e5bc95e997aae8b79de7a6bb00")
    menu_cn_after: bytes = "锁频模式\x00".encode("utf-8")
    menu_en_orig: bytes = b"Trigger Dist\x00"
    menu_en_after: bytes = b"KEY Mode\x00\x00\x00\x00\x00"
    fm_menu_cn_orig: bytes = "闪光灯模式\x00".encode("utf-8")
    fm_menu_cn_after: bytes = "常亮灯管理\x00".encode("utf-8")
    fm_menu_en_orig: bytes = b"FlashLight Mode\x00"
    fm_menu_en_after: bytes = b"LED Lamp Mgr\x00\x00\x00\x00"
    fm_setting_id: int = 0x33
    id_off: int = 1
    dist_off: int = 2
    key_off_val: int = 0
    key_on_val: int = 1
    model_dist_off: int = 0xC7
    btn_gpio: int = 0x42020000
    btn_mask: int = 0x40
    btn_ticks: int = 34
    beep_cmd: int = 0x00
    dual_send: bool = True


def make_tx_id_option() -> dict:
    """多机位抗重放引闪器编号（enum 0..3，兼容 common.normalize_options）。"""
    return {
        "id": "tx_id",
        "type": "enum",
        "default": "0",
        "label": "多机位抗重放编号 TX_ID (0..3)",
        "desc": "多机位共用同一套灯开启抗重放时，给每台引闪器分配不同 TX_ID (0..3)，避免计数器互相抢占",
        "risk": "low",
        "filename_tag": {"1": "tx1", "2": "tx2", "3": "tx3"},
        "choices": [
            {"value": "0", "label": "TX_ID 0（默认主引闪器）"},
            {"value": "1", "label": "TX_ID 1（副机位 #1）"},
            {"value": "2", "label": "TX_ID 2（副机位 #2）"},
            {"value": "3", "label": "TX_ID 3（副机位 #3）"},
        ],
    }


def make_ar_option() -> dict:
    """抗重放保护开关选项（KEY 模式选框内独立开关，零 Unicode Emoji）。"""
    return {
        "id": "anti_replay",
        "type": "bool",
        "default": True,
        "label": "抗重放保护（KEY 选框内独立开关：12B SPECK-64/128 + 白化 + 频偏）",
        "desc": "开启（默认）：在独立「锁频模式 / KEY Mode」页面内增加「抗重放:关/开 (Anti-Replay: OFF/ON)」独立开关（默认关、掉电记忆）；"
                "开启抗重放后切换为 12 字节 SPECK-64/128 滚动码 + 32-bit MAC + CC2500 硬件白化 + 密钥频偏 + 严格纯单发（无原版帧泄露，640us 击穿 ESP32-S3 缓冲）；"
                "关闭：仅保留常规 KEY^ID 锁频与双发功能",
        "risk": "low",
        "filename_tag": {False: "noar"},
    }


def make_device_dict(spec: X3ProSpec) -> dict:
    """构造符合 keypatch/INTERFACE.md 规范的 DEVICE 元数据字典（严格 0 Unicode Emoji）。"""
    nttl_spec = _native_ttl.get_spec(spec.device_id)
    has_nttl = _native_ttl.is_enabled_device(spec.device_id)
    notes_extra = (
        "；完整启用双 MCU 精准线性 TTL 协议引擎（%s，主控 0x081E8000 + 内嵌热靴自动更新），"
        "设置页底部新增独立第 16 项「%s / %s」实时切换标准原版协议与精准线性协议（掉电记忆 + 异步 0xA0 热推）"
        % (nttl_spec.brand_proto_name, nttl_spec.menu_cn, nttl_spec.menu_en)
    ) if (has_nttl and nttl_spec is not None) else ""
    usage_tip_extra = (
        "；设置页第 16 项「%s / %s」可一键实时切换「%s / %s」（掉电保存并异步热推热靴）"
        % (nttl_spec.menu_cn, nttl_spec.menu_en, nttl_spec.stock_cn, nttl_spec.native_cn)
    ) if (has_nttl and nttl_spec is not None) else ""
    options = [
        {
            "id": "touch_ui",
            "type": "bool",
            "default": True,
            "label": "独立触摸屏 KEY Mode 入口 + 主屏金黄 KEY 徽标",
            "desc": "开启（默认）：在设置页新增独立第 15 项「锁频模式 / KEY Mode」（不占用引闪距离），内置 KEY ON / KEY OFF 与抗重放开关（Flash 掉电记忆），"
                    "主屏左上角实时显示金黄色 KEY 锁定徽标（Font[4] 补全 E/K/Y 零豆腐块），并与长按 PA6 实时同步；"
                    "关闭：纯物理长按 PA6 RAM 模式，不新增触摸屏入口与主屏徽标",
            "risk": "low",
            "filename_tag": {False: "notouch"},
        },
        make_ar_option(),
        make_tx_id_option(),
        {
            "id": "led_mgr",
            "type": "bool",
            "default": True,
            "label": "常亮灯灯具管理优化（菜单重构 + 字形补全）",
            "desc": "开启（默认）：将「闪光灯模式 / FlashLight Mode」与选项改名为直观的「常亮灯管理 / LED Lamp Mgr」及「LED常亮灯 / 闪光灯模式」，"
                    "并在代码洞向 Font[33/43] 零拷贝注入缺失字形（常/亮/管/理）确保零豆腐块；"
                    "关闭：保留原版「闪光灯模式」菜单文本与字体表（同时跳过 led_prog 叠加，RF 队列仍保持 KEY^ID / 抗重放）",
            "risk": "low",
            "filename_tag": {False: "noled"},
        },
        {
            "id": "led_prog",
            "type": "bool",
            "default": True,
            "label": "常亮灯编程+闪光同步四合一引擎（HYBRID/1800-10000K/16步/三品牌BLE）",
            "desc": "开启（默认，需同时开启 led_mgr）：在 0x081D0000 无冲突叠加 x3pro_led_prog 引擎，"
                    "获得 HYBRID 闪光+常亮灯闪光同步（空闲 0% <-> 拍摄恢复）、1800K-10000K 全色温、"
                    "16 步灯光编程、三品牌 0xF0 0xB0..0xBA 蓝牙协议与实体快捷键，且所有 2.4G 帧自动复用 KEY^ID / 抗重放；"
                    "关闭：仅保留常亮灯菜单重构与字形补全，不注入灯光编程引擎",
            "risk": "low",
            "filename_tag": {False: "nolp"},
        },
        dict(ext_8192.X3_MIN_POWER_OPTION),
        dict(ext_8192.OVERDRIVE_LEVEL_OPTION),
    ]
    if has_nttl:
        options.append(_native_ttl.make_native_ttl_option(spec.device_id))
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
            "全面支持 CH + ID 双区分私有同步字（SYNC = KEY ^ (ID & 0x7F)，ID=0 等同 KEY）与三层抗重放保护；"
            "设置页新增独立第 15 项「锁频模式 / KEY Mode」入口（100% 保留原版「引闪距离 / Trigger Dist」0-30m/1-100m 与 PA 功率控制，绝不占用），"
            "页面内提供 KEY ON / KEY OFF 与独立「抗重放:关/开 (Anti-Replay: OFF/ON)」开关（独立 Flash 持久化，与长按 PA6 约 1.5s 实时同步）；"
            "开启抗重放后发射 12B SPECK-64/128 滚动码 + 32-bit MAC + CC2500 硬件白化 + 密钥频偏 + 严格纯单发（640us 击穿 esp-sdr）；"
            "主屏左上角实时高亮金黄色 KEY 锁定徽标（KEY 1..32 <-> CH 1..32，零豆腐块），机内版本号升级为 v9.1.2；"
            "主屏下滑快捷菜单底部新增原生「预设 / Preset」直达入口（保留全部 9 格原版快捷卡片，支持触屏点选与旋钮选中确认，从下滑菜单进入预设后返回直达主屏）；"
            "支持 M 档最低功率自选 1/256 ~ 1/8192（默认 1/1024，Min.Power 滚轮与旋钮动态扩展至全档位，小数模式支持 0.0 ~ -3.0，开机与预设读取完整保留不回退）"
            "及最高功率自选 1/1 原版 / 1.1/1 / 1.3/1（保留标准 1/1 不跳档，4 位分数与负小数自动动态切换 Font[16] 彻底消除越界裁切与缺字）；"
            "默认启用「常亮灯管理 / LED Lamp Mgr」菜单重构 + Font[4/33/43] 零拷贝字形补全（含抗/放/开/:），"
            "并无冲突集成 x3pro_led_prog 四合一常亮灯引擎（HYBRID 闪光同步/1800-10000K/16步灯光编程/三品牌 BLE）"
            + notes_extra
        ),
        "usage": {
            "on": "触摸屏/旋钮：设置 -> 滑/旋至底部独立第 15 项「锁频模式 / KEY Mode」-> 点选或旋钮确认 KEY ON / KEY OFF 与「抗重放:关/开」；原版「引闪距离 / Trigger Dist」与开关键长按关机 100% 保留可用",
            "tip": (
                "不占用 CH、ID 或引闪距离，支持 CH+ID 双区分（KEY ^ ID）；开启抗重放后自动切纯单发 12B 滚动码防录包重放；主屏下滑快捷菜单底行可一键直达「预设 / Preset」（触屏/旋钮均支持，退出直返主屏）；支持自定义 1/256..1/8192 与 1/1..1.3/1（Min.Power 滚轮与旋钮实时可选全档位，开机与预设读取不回退）与 HYBRID 闪光同步常亮灯"
                + usage_tip_extra
            ),
            "toggle": "触摸屏或侧边旋钮进入独立「锁频模式 / KEY Mode」页切换 KEY ON / KEY OFF / 抗重放（若关闭 touch_ui 选项，则回退为长按 PA6 约 1.5s 切换）",
            "on_state": "主屏左上角实时切换为金黄色 KEY 1..32，发 1 帧无闪光提示短帧 [D5 00] 让密钥灯嘀响；抗重放关闭时双发（KEY^ID + 当前ID普通SYNC），抗重放开启时严格纯单发 12B SPECK-64/128 加密帧",
            "off_state": "静默关闭、主屏恢复白色 CH 1..32 并立即将 CC2500 切回当前 ID 普通同步字与出厂寄存器状态",
            "indicator": "主屏左上角金黄色 KEY + 频道号实时指示锁定状态；设置底端新增独立「锁频模式 / KEY Mode」；版本号显示 v9.1.2；最小功率滚轮支持至 1/8192 (小数 -3.0) 且完整居中无裁切",
            "side_effect": "完全不占用原版「引闪距离 / Trigger Dist」与电源键长按关机；仅重命名「闪光灯模式」为「常亮灯管理」、扩展 Min.Power 滚轮档位、版本号改为 v9.1.2",
            "persistence": "是（KEY_ON / 抗重放开关 / 滚动 Epoch 存于 0x20000E14..0x20000E17，TTL 协议存于 0x20000E11；1/1024..1/8192 与 1.1/1..1.3/1 均已放行开机解包与预设读取校验，掉电不回退）",
        },
        "options": options,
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


def _h(v: int) -> bytes:
    return struct.pack("<H", v & 0xFFFF)


class _Asm:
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

    def movs(self, rd: int, imm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= imm <= 0xFF
        self.emit(_h(0x2000 | (rd << 8) | imm))

    def mov(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4600 | ((rm & 0xF) << 3) | (rd & 7)))

    def cmp_imm(self, rn: int, imm: int) -> None:
        assert 0 <= rn <= 7 and 0 <= imm <= 0xFF
        self.emit(_h(0x2800 | (rn << 8) | imm))

    def cmp_reg(self, rn: int, rm: int) -> None:
        assert 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4280 | (rm << 3) | rn))

    def cmp_ip_0(self) -> None:
        # Thumb-2: cmp.w ip, #0
        self.emit(b"\xbc\xf1\x00\x0f")

    def ldrb(self, rd: int, rn: int, imm5: int = 0) -> None:
        assert 0 <= rn <= 7 and 0 <= imm5 <= 0x1F
        self.emit(_h(0x7800 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def strb(self, rt: int, rn: int, imm5: int = 0) -> None:
        assert 0 <= rn <= 7 and 0 <= imm5 <= 0x1F
        self.emit(_h(0x7000 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrh(self, rt: int, rn: int, byte_off: int = 0) -> None:
        imm5 = byte_off // 2
        assert byte_off % 2 == 0 and 0 <= imm5 <= 0x1F
        self.emit(_h(0x8800 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7)))

    def strh(self, rt: int, rn: int, byte_off: int = 0) -> None:
        imm5 = byte_off // 2
        assert byte_off % 2 == 0 and 0 <= imm5 <= 0x1F
        self.emit(_h(0x8000 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldr_imm(self, rt: int, rn: int, byte_off: int = 0) -> None:
        imm5 = byte_off // 4
        assert byte_off % 4 == 0 and 0 <= imm5 <= 0x1F and 0 <= rt <= 7 and 0 <= rn <= 7
        self.emit(_h(0x6800 | (imm5 << 6) | ((rn & 7) << 3) | rt))

    def str_imm(self, rt: int, rn: int, byte_off: int = 0) -> None:
        imm5 = byte_off // 4
        assert byte_off % 4 == 0 and 0 <= imm5 <= 0x1F and 0 <= rt <= 7 and 0 <= rn <= 7
        self.emit(_h(0x6000 | (imm5 << 6) | ((rn & 7) << 3) | rt))

    def str_w_imm12(self, rt: int, rn: int, imm12: int) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit(struct.pack("<HH", 0xF8C0 | rn, (rt << 12) | imm12))

    def strh_w_imm12(self, rt: int, rn: int, imm12: int) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit(struct.pack("<HH", 0xF8A0 | rn, (rt << 12) | imm12))

    def strb_w_imm12(self, rt: int, rn: int, imm12: int) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit(struct.pack("<HH", 0xF880 | rn, (rt << 12) | imm12))

    def ldr_w_imm12(self, rt: int, rn: int, imm12: int) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit(struct.pack("<HH", 0xF8D0 | rn, (rt << 12) | imm12))

    def ldrh_w_imm12(self, rt: int, rn: int, imm12: int) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit(struct.pack("<HH", 0xF8B0 | rn, (rt << 12) | imm12))

    def ldrsh_w_imm12(self, rt: int, rn: int, imm12: int) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit(struct.pack("<HH", 0xF9B0 | rn, (rt << 12) | imm12))

    def ldrb_w_imm12(self, rt: int, rn: int, imm12: int) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit(struct.pack("<HH", 0xF890 | rn, (rt << 12) | imm12))

    def ldr_sp(self, rt: int, byte_off: int = 0) -> None:
        assert 0 <= rt <= 7 and byte_off % 4 == 0 and 0 <= byte_off <= 0x3FC
        self.emit(_h(0x9800 | (rt << 8) | (byte_off // 4)))

    def str_sp(self, rt: int, byte_off: int = 0) -> None:
        assert 0 <= rt <= 7 and byte_off % 4 == 0 and 0 <= byte_off <= 0x3FC
        self.emit(_h(0x9000 | (rt << 8) | (byte_off // 4)))

    def add_sp_imm(self, rd: int, byte_off: int) -> None:
        assert 0 <= rd <= 7 and byte_off % 4 == 0 and 0 <= byte_off <= 0x3FC
        self.emit(_h(0xA800 | (rd << 8) | (byte_off // 4)))

    def ldr_reg(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x5800 | (rm << 6) | (rn << 3) | rt))

    def ldrb_reg(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x5C00 | (rm << 6) | (rn << 3) | rt))

    def str_reg(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x5000 | (rm << 6) | (rn << 3) | rt))

    def sub_reg(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x1A00 | (rm << 6) | (rn << 3) | rd))

    def subs_imm3(self, rd: int, rn: int, imm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm <= 7
        self.emit(_h(0x1E00 | (imm << 6) | (rn << 3) | rd))

    def subs_imm8(self, rdn: int, imm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= imm <= 0xFF
        self.emit(_h(0x3800 | (rdn << 8) | imm))

    def lsls_imm(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 0 <= imm5 <= 31
        self.emit(_h(0x0000 | (imm5 << 6) | (rm << 3) | rd))

    def orrs(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4300 | (rm << 3) | rdn))

    def blx(self, rm: int) -> None:
        assert 0 <= rm <= 12
        self.emit(_h(0x4780 | (rm << 3)))

    def push_w(self, reglist: int) -> None:
        self.emit(struct.pack("<HH", 0xE92D, reglist & 0xFFFF))

    def pop_w(self, reglist: int) -> None:
        self.emit(struct.pack("<HH", 0xE8BD, reglist & 0xFFFF))

    def bcs(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("bcs", off, target))

    def bcc(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("bcc", off, target))

    def bhi(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("bhi", off, target))

    def uxth(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit(_h(0xB280 | (rm << 3) | rd))

    def add_w_imm12(self, rd: int, rn: int, imm12: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        i = (imm12 >> 11) & 1
        imm3 = (imm12 >> 8) & 7
        imm8 = imm12 & 0xFF
        self.emit(struct.pack("<HH", 0xF200 | (i << 10) | rn, (imm3 << 12) | (rd << 8) | imm8))

    def add_reg(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x1800 | (rm << 6) | (rn << 3) | rd))

    def mul10(self, rd: int, rn: int) -> None:
        # rd = rn * 10  (add.w rd, rn, rn, lsl #2; lsls rd, rd, #1)
        assert 0 <= rd <= 7 and 0 <= rn <= 7
        self.emit(struct.pack("<HH", 0xEB00 | rn, 0x0080 | (rd << 8) | rn))
        self.emit(_h(0x0040 | (rd << 3) | rd))

    def uxtb(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit(_h(0xB2C0 | (rm << 3) | rd))

    def bx_lr(self) -> None:
        self.emit(b"\x70\x47")

    def adds_imm3(self, rd: int, rn: int, imm: int) -> None:
        assert 0 <= imm <= 7
        self.emit(_h(0x1C00 | (imm << 6) | ((rn & 7) << 3) | (rd & 7)))

    def adds_imm8(self, rdn: int, imm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= imm <= 0xFF
        self.emit(_h(0x3000 | (rdn << 8) | imm))

    def eors(self, rdn: int, rm: int) -> None:
        self.emit(_h(0x4040 | ((rm & 7) << 3) | (rdn & 7)))

    def and_imm(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= imm8 <= 0xFF
        self.emit(struct.pack("<HH", 0xF000 | (rn & 0xF),
                              ((rd & 0xF) << 8) | (imm8 & 0xFF)))

    def lsrs_imm(self, rd: int, rm: int, imm5: int) -> None:
        assert 1 <= imm5 <= 31
        self.emit(_h(0x0800 | (imm5 << 6) | ((rm & 7) << 3) | (rd & 7)))

    def sub_sp(self, imm: int) -> None:
        assert 0 <= imm <= 0x1FC and imm % 4 == 0
        self.emit(_h(0xB080 | ((imm >> 2) & 0x7F)))

    def add_sp(self, imm: int) -> None:
        assert 0 <= imm <= 0x1FC and imm % 4 == 0
        self.emit(_h(0xB000 | ((imm >> 2) & 0x7F)))

    def mov_sp(self, rd: int) -> None:
        assert 0 <= rd <= 7
        self.emit(_h(0x4600 | (13 << 3) | (rd & 7)))

    def push(self, low_regs: int, lr: bool = False) -> None:
        self.emit(_h(0xB400 | (0x100 if lr else 0) | (low_regs & 0xFF)))

    def pop(self, low_regs: int, pc: bool = False) -> None:
        self.emit(_h(0xBC00 | (0x100 if pc else 0) | (low_regs & 0xFF)))

    def nop(self) -> None:
        self.emit(b"\x00\xbf")

    def bne(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("bne", off, target))

    def beq(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("beq", off, target))

    def bls(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("bls", off, target))

    def bgt(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("bgt", off, target))

    def ble(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("ble", off, target))

    def blt(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("blt", off, target))

    def bge(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("bge", off, target))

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

    def udiv(self, rd: int, rn: int, rm: int) -> None:
        self.emit(struct.pack("<HH", 0xFBB0 | (rn & 0xF),
                              0xF0F0 | ((rd & 0xF) << 8) | (rm & 0xF)))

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
    def _branch_off(addr: int, target: int) -> int:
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
            tgt = self._resolve(target)
            addr = self.base + off
            if kind in _COND:
                imm = tgt - (addr + 4)
                if imm % 2 or not (-256 <= imm <= 254):
                    raise ValueError("%s 越界: 0x%08X -> 0x%08X (%d)" % (kind, addr, tgt, imm))
                self.buf[off:off + 2] = _h(_COND[kind] | ((imm // 2) & 0xFF))
            else:
                imm = self._branch_off(addr, tgt)
                enc = self._enc_bw(imm) if kind == "bw" else self._enc_bl(imm)
                self.buf[off:off + 4] = enc
        return bytes(self.buf)


# ===========================================================================
# TouchGFX 常亮灯管理预渲染 4bpp A4 缺失字形（Font[33]: 亮/常，Font[43]: 亮/常/理/管）
# ===========================================================================
LED_GLYPHS_ZLIB_B64 = (
    "eNq9WcmOpDgQ/RfOeQjvJn9l1AfADk1LLU0fehapVf8+NsZ4wZDOVFaFWoLO94Bw7Hb9Hhgb7n/8Hv4e7hQIp7fh3+HOyG34"
    "013gNvz666dD9G34YfHXcHfAZP5xkCP+/P7fcB8gEw7zBBciABHYFQMNjOUvk3vmTGZ8jBMgFwJdQhrfAFvithC0JW6xWid5"
    "Dv/c718Jv7Avxz6csJbtkUUcaDMWaI67l+0yYcJ39gGv3uZeFCOqiSswNa7HpJmLzKnGcQEd7kavJT/gFuQW90v65gjzek/X"
    "bBBkUmjd3R732nmLuHfN1HvNrPblc8sj2uEKJkNVuRarPOqe1mdepU5gjf7h4xaynxMKa/bTcc1+fwnZr66zf1LhTdO2Lq8T"
    "2fR1a7Tc5KiL1TnZwlBctYyocV4kUxbXC8eIMrduVXhuIt6++7NTrC15LBzyRjxCKbZrRUAJnlSuDTWtXF2fXXV0vq0yFWGv"
    "QgYk1rn3LrSlVUKDVj4Oz7WaYMHjm1OdXvC8irRQVCc+MD1oytb05vjrS6g+R6nP9KWFxu4TMq1G1YqO2LYGAcYo67HV8PHt"
    "NvBWoxahUbMtVX3HrlJVtho1uLy5btWx9bZLc9XS1cP2aYP5ctEXjSMWtx4OBXEpTMAT0i4O5dDSx2GWFcLZkVM3YQKvcb5O"
    "5+cHpVwI9nPEcuZRXCIHTmMYp17O3hIrvVpR3cPxbYprvorkkeM61ZKKpoTYELYxQJV3a9klqcwmhGdPsmKsSBy5R4ggbhZC"
    "aguO3nObjGDmbVCmuQ+ZcVMzoEwD9rx/NY4+0QZibc2zFWPdFCwLDHtZISSXTghvDyO+tD1T4SaI31qyoXdhKYpRz5tdE8NV"
    "Mct2K83BAgXDlRrMtyberv5LkbHQejgZoWSgtvuIuHN0/pUF6JIG9OssAdrDmPEshyYRGONp09YQGe2M5aj3/nDGKCsDG8vq"
    "grJm1AMr8s9gPNa0dy2GWWytJcly2Hr1MfCiSoYI72HMyDcx3O73qSq5kMaWHgy+gsEfMnxWhbpzZEQ/2cYwuuecWSuUPbe6"
    "Esr9A9Lnl70+jQrKCeziqKQ5gbHWQC7KPs1UH0doIZRIV8+RVMpFWvS1lbHwG4PyGuqlwd1bX8hpresVju+0Pp7j9Z0620yH"
    "Mxv2cARkviDvW3vL7zmnyERRz/bv5VhoT3LPcBgsSqzTgJRaIsox3IdDlG0S8VtT2daHwCjCXGJPOb6Pr5syk3rxgSP8vFMe"
    "qtQcQ+K8Y07qcN6Hejg+SloCLFYdRiQfi6oj4lREHlUdZHPdJw87MlxoVilVw9v1bs80tvWWljsMlI3ONBcxwEKdzjl+eqLS"
    "cKroKn7WoMwqysP/ve1R+/0fznFyQ77OKpaYYoaZvU4uItxD04ia+mdEssZqGbJ1o9HHmOBRgxgjHOIuQuttit4OuPKDuXp3"
    "cZwIHu19APs5bGInglPk1IfpmXbjMxw2nh3FBM5Z1YrHNXkWEVUdq81HTr1feJXTo89n6dzaF/Zwzv6Q8Syn1pkQQ2rOUR8D"
    "r3DepTPTdSwb9ow+w8e3j/8Bwej2ZA=="
)

_GLYPH_CACHE: dict[str, list[dict]] | None = None


def _get_led_glyphs() -> dict[str, list[dict]]:
    global _GLYPH_CACHE
    if _GLYPH_CACHE is None:
        raw = zlib.decompress(base64.b64decode(LED_GLYPHS_ZLIB_B64))
        _GLYPH_CACHE = json.loads(raw.decode("ascii"))
    return _GLYPH_CACHE


# Font[43]（抗重放独立开关中文标签 '抗重放:关/开'）预渲染校准 4bpp A4 缺失 4 字形：':'/'开'/'抗'/'放'
# 严格对齐 Font[43] 原版中文度量（adv=36, top=30, left=1；':' adv=12, top=22, left=3），零豆腐块。
AR_FONT43_GLYPHS_ZLIB_B64 = (
    "eNrtl0mu2zAMhu/idRaah1yl6EIT0QIF2kUnoHh3LynJsWQndtFuq0UiO58p0iR/Ke9+Ld+Wu3a35Qd+3ZYPy12w2/L18xec"
    "iNvyqcDX5S5vS8jflzvHO18+/lzuSxKhMAYRgFnI+OnB4qdUTBj2TwMtWLRcrXXLdZW24vJ2qx4LJclPdFqq6rVcvaZJ85p3"
    "r6VZvUa7aPHVKEDrXxPeeRzZA/jg+4AcoM22SAJDv/l6BV7APtb/RJ9rOB0argkv2/uvefHHvMhHZiL5wc48TaxcEJnlCwJY"
    "vCKkvyKsuSKSOCU0xRrPiCKQUK8JgR0Rpzt7oigAnl4TjgOkIfN7wjBsLOBhF9lAOIxCl0Ps0yrYefyMeCiHFtL/hXJQVSQY"
    "dUqlY92MBIgM5wTFxewZwfHd8HJGYC0abp4T9F73408I4OvcgNHmMGbilY4rlVUGpYR6rfb7WM4IXOoxxsw3gl8QTqZEhIMW"
    "A4SZoGfIDhi5rmdXgrOg25sy6TnRVi7Qdr+nBCpYjlssRyJJboZotyftMdp6HxvrgoisXBCFpZEIdffdCD1UaCMyCzAS9OZQ"
    "JAaiMD8RYDf9aAQdGjZCoQW5J4QGNMqLpGdJYbY+Aauh9XarQgcWLYSx8/puwXKpeRWlar7f5xv7U1oWgq3aYXYKZJQxXI3K"
    "4bmblIP/oXKQxo0KWYSOB63SUwTm2Fc1Bv0gAj8QqNXA84MoLB77CZyIa4eivSenNcW3HbtMuo1pmpUibTrQtOAJYWfCcmvB"
    "BbB9cAPF9ivAUpG2rWQm9WewxveoxoGgPazVtxre0UjQGVJtFS1XQneCKghc491wTsGH+nAlQeq1H4fdfyNYlj70XwoLw+nG"
    "1fggU6/Z3i+Td10NcAEkZI9yOiH1/kUbcevbrXs3NUAitL1Pgpkrxjc1wKcagb2Fm8tYdbHZW3uFKg6iHYlCv3AiHF1L1rK8"
    "/i57TU2ZCuMJY41fPqoPraWxv3PXjS2Xic87Deg2r7ZUtYVnlPqfwXWLmRchUD9UyyWVJg/Ex7q6r/5RVdQ7LHLSkVXJbWEc"
    "LGaSt+qVmc4opXuj6n8EXUBT1ujcaVA/ag0++g2bEzvRsrG/BNPTiSEpJpe3978BJ3VhrQ=="
)

_AR_GLYPH_CACHE: list[dict] | None = None


def _get_ar_font43_glyphs() -> list[dict]:
    global _AR_GLYPH_CACHE
    if _AR_GLYPH_CACHE is None:
        raw = zlib.decompress(base64.b64decode(AR_FONT43_GLYPHS_ZLIB_B64))
        _AR_GLYPH_CACHE = json.loads(raw.decode("ascii"))
    return _AR_GLYPH_CACHE


def _load_firmware_from_relpath(rel_path: str) -> bytes:
    path = common.resolve_repo_path(rel_path, fallback_root=_ROOT_DIR)
    with open(path, "rb") as fh:
        return fh.read()


def _pack_a4_rows(rows: list[str]) -> str:
    """将十六进制字符矩阵（'0'..'F' 对应 4bpp A4 透明度 0..15）编码为 TouchGFX 低位在左的 hex 字节串。"""
    h = len(rows)
    w = len(rows[0])
    out = bytearray()
    for r in rows:
        assert len(r) == w
        for x in range(0, w, 2):
            lo = int(r[x], 16)
            hi = int(r[x + 1], 16) if (x + 1) < w else 0
            out.append((hi << 4) | lo)
    return out.hex()


# Font[4]（主屏 TopBar 'CH'，原版仅 '?CH'，15px 实像素高、top=15、left=1、4bpp A4）缺失的 'E'/'K'/'Y' 字形：
# 笔划粗细（约 2.2px）与抗锯齿过渡严格对齐原版 'C'/'H'，总宽 "KEY" = 13+13+13 = 39px <= 40px 槽位。
_FONT4_KEY_GLYPHS: list[dict] | None = None


def get_font4_key_glyphs() -> list[dict]:
    global _FONT4_KEY_GLYPHS
    if _FONT4_KEY_GLYPHS is None:
        rows_e = [
            "3FFFFFFFFFF",
            "3FFF9999999",
            "3FF20000000",
            "3FF20000000",
            "3FF20000000",
            "3FF20000000",
            "3FFFFFFFFE2",
            "3FFF9999981",
            "3FF20000000",
            "3FF20000000",
            "3FF20000000",
            "3FF20000000",
            "3FF20000000",
            "3FFF9999999",
            "3FFFFFFFFFF",
        ]
        rows_k = [
            "3FF2000008F6",
            "3FF200008F90",
            "3FF20008FA00",
            "3FF2008FA000",
            "3FF208FA0000",
            "3FF28FA00000",
            "3FF9FA000000",
            "3FFFF6000000",
            "3FF9FF200000",
            "3FF26FF30000",
            "3FF205FF4000",
            "3FF2005FF500",
            "3FF20005FF60",
            "3FF200005FF8",
            "3FF2000005FF",
        ]
        rows_y = [
            "6F80000008F6",
            "1DF400004FD1",
            "04FF2002FF40",
            "005FF11FF500",
            "0006FF9F6000",
            "00007FF70000",
            "00002FF20000",
            "00002FF20000",
            "00002FF20000",
            "00002FF20000",
            "00002FF20000",
            "00002FF20000",
            "00002FF20000",
            "00002FF20000",
            "00002FF20000",
        ]
        _FONT4_KEY_GLYPHS = [
            {"u": ord("E"), "w": 11, "h": 15, "top": 15, "left": 1, "adv": 13, "pix": _pack_a4_rows(rows_e)},
            {"u": ord("K"), "w": 12, "h": 15, "top": 15, "left": 1, "adv": 13, "pix": _pack_a4_rows(rows_k)},
            {"u": ord("Y"), "w": 12, "h": 15, "top": 15, "left": 1, "adv": 13, "pix": _pack_a4_rows(rows_y)},
        ]
    return _FONT4_KEY_GLYPHS


def build_font_extension(orig_image: bytes, base: int, glist_va: int, gdata_va: int,
                         n_orig: int, new_glyphs: list[dict],
                         cave_va: int) -> tuple[bytes, int, int, int]:
    """零拷贝 32-bit dataOffset 扩展 TouchGFX GeneratedFont 数据块。

    经 5 卡口 Capstone 反汇编实证，`GeneratedFont::getPixelData` 执行：
        `return glyphData[glyph->unicode >> 11] + glyph->dataOffset;`（完整 32 位无符号加法）。
    因此无需向代码洞复制 30+ KiB 原版字库桶像素：原版非空桶保持原址，仅向代码洞追加新字形位图
    并计算 `dataOffset = (pix_va - orig_buckets[bi]) & 0xFFFFFFFF`，代码洞体积压缩近 90%，
    全 5 卡口严格控制在 0x081D0000 之前，与 `x3pro_led_prog` 100% 零字节重叠。
    """
    glist_off = glist_va - base
    gdata_off = gdata_va - base
    orig_recs: list[tuple[int, int, int, int, bytes]] = []
    seen_u: set[int] = set()
    for i in range(n_orig):
        entry = bytes(orig_image[glist_off + i * 14 : glist_off + (i + 1) * 14])
        doff, u, w, h = struct.unpack_from("<IHBB", entry, 0)
        orig_recs.append((doff, u, w, h, entry))
        seen_u.add(u)

    orig_buckets = list(struct.unpack_from("<32I", orig_image, gdata_off))
    new_buckets = list(orig_buckets)

    add_list = [g for g in new_glyphs if g["u"] not in seen_u]
    by_bucket: dict[int, list[dict]] = {}
    for g in add_list:
        by_bucket.setdefault(g["u"] >> 11, []).append(g)

    cave = bytearray()
    added_nodes: list[tuple[int, bytes]] = []

    for bi in sorted(by_bucket):
        orig_bptr = orig_buckets[bi]
        while len(cave) % 4:
            cave.append(0xFF)
        if not orig_bptr:
            # 原版该桶为空时，将桶基址指向本批新位图首地址（doff 从 0 起）
            orig_bptr = cave_va + len(cave)
            new_buckets[bi] = orig_bptr
        for g in sorted(by_bucket[bi], key=lambda item: item["u"]):
            pix = bytes.fromhex(g["pix"])
            pix_va = cave_va + len(cave)
            doff32 = (pix_va - orig_bptr) & 0xFFFFFFFF
            node = struct.pack(
                "<IHBBbbbbBB",
                doff32, g["u"], g["w"], g["h"],
                g["top"], g["left"], g["adv"],
                0, 0, 0,
            )
            added_nodes.append((g["u"], node))
            cave += pix

    while len(cave) % 4:
        cave.append(0xFF)
    new_glist_va = cave_va + len(cave)
    merged = [(u, entry) for (_doff, u, _w, _h, entry) in orig_recs] + added_nodes
    merged.sort(key=lambda item: item[0])
    for _u, node_bytes in merged:
        cave += node_bytes

    while len(cave) % 4:
        cave.append(0xFF)
    new_gdata_va = cave_va + len(cave)
    cave += struct.pack("<32I", *new_buckets)
    return bytes(cave), new_glist_va, new_gdata_va, len(merged)


# ===========================================================================
# 共享扩展代码/补丁生成：主屏 KEY 锁定徽标 + 可定制功率 1/256..1/8192 & 1/1..1.3/1 + 滚轮/持久化修复
# ===========================================================================
_X3PRO_MIN_POWER_MAP: dict[str, tuple[int, int]] = {
    # key -> (n_stops, max_pwr_code)
    # X3 Pro 无 boot_clamp 函数：原版「3 档」即 1/128~1/512，等价于 X3 系列的
    # "stock"（原版 1/512 下限）。因此不设独立 "stock" 键，由
    # _resolve_x3pro_power_opts 把 stock 归一化到 "512"，
    # 否则两个键 n_stops 同为 3 会撞坏 _X3PRO_NSTOPS_TO_MINP 反查表。
    "512":  (3, 0x5A),
    "1024": (4, 0x64),
    "2048": (5, 0x6E),
    "4096": (6, 0x78),
    "8192": (7, 0x82),
}
_X3PRO_NSTOPS_TO_MINP: dict[int, str] = {v[0]: k for k, v in _X3PRO_MIN_POWER_MAP.items()}


# 全 5 款 X3 Pro 的 SetView_Step::setupScreen Min.Power 滚轮初始化锚点（100% Capstone 实证）
# (cmp46_va, orig12_hex, add3_va):
#   原版写死 cmp r0,#0x46 -> 0; cmp r0,#0x50 -> 1; else -> 2 (1/512) 且小数偏移 addeq r5, #3，
#   导致设置 1/1024..1/8192 后再次进入或重启打开 Step 页时滚轮错位回弹至 1/512 / 1/128！
_STEP_SETUP_SPECS: dict[str, tuple[int, str, int]] = {
    "x3pro_c": (0x0808FDC8, "462858d0502814bf02250125", 0x0808FDE4),
    "x3pro_s": (0x0808D644, "46285ed0502814bf02250125", 0x0808D660),
    "x3pro_n": (0x0808D9C8, "46285bd0502814bf02250125", 0x0808D9E4),
    "x3pro_f": (0x0808D4F8, "46285ed0502814bf02250125", 0x0808D51A),
    "x3pro_o": (0x0808D5AE, "46285bd0502814bf02250125", 0x0808D5CA),
}


def _list_bar_site(ex: X3ProExtras, image: bytes, base: int) -> int:
    # Screen1_1View::vt[0x70] formats the list row, then computes
    # 10 + 370 * (limit - power) / limit. Check the surrounding math
    # on both stock and patched images. The region checks the SUB itself.
    slot = ex.s1_tick_slot - 0x24 + 0x70
    entry, = struct.unpack_from("<I", image, slot - base)
    site = (entry & ~1) + 0xA2
    i = site - base
    if ((entry & 1) == 0 or not 8 <= i <= len(image) - 12
            or image[i-8:i] != bytes.fromhex("4ff4b9725ffa8afa")
            or image[i+4:i+12] != bytes.fromhex("02fb06f696fbfaf1")):
        raise ValueError(f"{ex.ver_id}: unknown list power bar at {site:#x}")
    return site


def _resolve_x3pro_power_opts(min_power: str = "1024",
                              overdrive_level: str = "1.1") -> tuple[str, int, int, str, bool]:
    mp = str(min_power or "1024").strip()
    # 统一 min_power 枚举里的 "stock"（=原版 1/512）在 X3 Pro 上等价于 512 档
    if mp == "stock":
        mp = "512"
    if mp not in _X3PRO_MIN_POWER_MAP:
        mp = "1024"
    n_stops, max_pwr = _X3PRO_MIN_POWER_MAP[mp]
    od = str(overdrive_level or "1.1").strip().lower()
    if od not in ("off", "1.1", "1.3"):
        od = "1.1"
    return mp, n_stops, max_pwr, od, (od != "off")


def build_extras_blob(ex: X3ProExtras, orig_image: bytes, base: int,
                      tgfx_get_text: int, flag_ram: int, cave_va: int,
                      touch_ui: bool = True,
                      power_ext: bool = True,
                      min_power: str = "1024",
                      overdrive_level: str = "1.1") -> tuple[bytes, dict]:
    """在 `cave_va` 生成主屏 KEY 锁定指示 + 可定制功率扩展（1/256..1/8192 & 1/1..1.3/1）+ Font[4] 扩展数据块。

    独立汇编返回 `(blob_bytes, info_dict)`，供 x3pro_family / x3pro.py / x3pros.py 共用。
    """
    mp_str, n_stops, max_pwr, od_lv, overdrive_en = _resolve_x3pro_power_opts(min_power, overdrive_level)
    a = _Asm(cave_va)
    info: dict = {}

    def _emit_addr(reg: int, addr: int) -> None:
        a.movw(reg, addr & 0xFFFF)
        a.movt(reg, (addr >> 16) & 0xFFFF)

    def _pad_cstr(s: bytes, size: int) -> bytes:
        assert len(s) < size
        return s + b"\x00" * (size - len(s))

    # ---- 先放短常量字符串（4B 对齐，后续直接 movw/movt 零前向引用）----
    if ex.ver_ptr_addr:
        while len(a.buf) % 4:
            a.emit(b"\xff")
        info["str_fw_ver"] = a.here()
        a.emit(FW_VER_BRAND)                      # 8 B "v9.1.2\0\0"（独立副本，绝不覆写原版尾合并字符串）

    str_topbar_key = 0
    if touch_ui:
        while len(a.buf) % 4:
            a.emit(b"\xff")
        str_topbar_key = a.here()
        a.emit("KEY\x00".encode("utf-16le"))      # 8 B UTF-16LE
        info["str_topbar_key"] = str_topbar_key

    str_1slash = str_empty = str_fmt_0d = str_fmt_neg = 0
    str_od_main = str_div1 = str_od_dec = str_od_gl = 0
    tbl_den4 = tbl_step_frac = tbl_step_dec = 0
    if power_ext:
        while len(a.buf) % 4:
            a.emit(b"\xff")
        od_main_s = b"1.3" if od_lv == "1.3" else (b"1.1" if overdrive_en else b"1")
        od_dec_s = b"10.3" if od_lv == "1.3" else (b"10.1" if overdrive_en else b"10.0")
        od_gl_s = b"1.3/1" if od_lv == "1.3" else (b"1.1/1" if overdrive_en else b"1/1")

        str_1slash = a.here()
        a.emit(b"1/\x00\x00")                     # 4 B
        str_empty = a.here()
        a.emit(b"\x00\x00\x00\x00")               # 4 B
        str_fmt_0d = a.here()
        a.emit(b"0.%d\x00\x00\x00\x00")           # 8 B
        str_fmt_neg = a.here()
        a.emit(b"-%d.%d\x00\x00")                 # 8 B
        str_od_main = a.here()
        a.emit(_pad_cstr(od_main_s, 8))           # 8 B
        str_div1 = a.here()
        a.emit(b"/1\x00\x00")                     # 4 B
        str_od_dec = a.here()
        a.emit(_pad_cstr(od_dec_s, 8))            # 8 B
        str_od_gl = a.here()
        a.emit(_pad_cstr(od_gl_s, 8))             # 8 B
        tbl_den4 = a.here()
        for s_d in (b"1024", b"2048", b"4096", b"8192"):
            a.emit(_pad_cstr(s_d, 8))             # 4 * 8 = 32 B
        tbl_step_frac = a.here()
        for s_f in (b"     128", b"     256", b"     512", b"    1024", b"    2048", b"    4096", b"    8192"):
            a.emit(_pad_cstr(s_f, 12))            # 7 * 12 = 84 B
        tbl_step_dec = a.here()
        for s_v in (b"  3.0", b"  2.0", b"  1.0", b"  0.0", b" -1.0", b" -2.0", b" -3.0"):
            a.emit(_pad_cstr(s_v, 8))             # 7 * 8 = 56 B

    # ---- 模块 A：主屏左上角 KEY 锁定状态清晰指示（touch_ui=True 时生效）----
    if touch_ui:
        # A1) Texts::getText hook（原前 4B: ldr r2,[pc,#0x10]; ldr r3,[pc,#0x14]）
        ptr_idx_ram = struct.unpack_from("<I", orig_image, (tgfx_get_text + 0x14) - base)[0]
        ptr_txt_ram = struct.unpack_from("<I", orig_image, (tgfx_get_text + 0x18) - base)[0]
        a.label("inj_tg_get")
        a.movw(2, ex.tid_ch)
        a.cmp_reg(1, 2)
        a.bne("tg_get_orig")
        _emit_addr(2, flag_ram)
        a.ldrb(2, 2)
        a.cmp_imm(2, 0)
        a.beq("tg_get_orig")
        _emit_addr(0, str_topbar_key)
        a.bx_lr()
        a.label("tg_get_orig")
        _emit_addr(2, ptr_idx_ram)
        _emit_addr(3, ptr_txt_ram)
        a.b_w(tgfx_get_text + 4)

        # A2) Screen1_1View::vt[47] 尾跳 hook（r0 = TopBar*，r1/r2/r3 自由，尾跳原 invalidate）
        a.label("inj_topbar_key")
        _emit_addr(1, flag_ram)
        a.ldrb(1, 1)
        a.cmp_imm(1, 0)
        a.beq("tb_key_off")
        _emit_addr(2, 0x000F0002)
        a.str_w_imm12(2, 0, 0xA8)
        a.movs(2, 44)
        a.strh_w_imm12(2, 0, 0xAC)
        _emit_addr(2, 0xFFFFCC00)
        a.str_w_imm12(2, 0, 0xD4)
        a.str_w_imm12(2, 0, 0x88)
        a.b_w(ex.topbar_inv_tgt)
        a.label("tb_key_off")
        _emit_addr(2, 0x000F000E)
        a.str_w_imm12(2, 0, 0xA8)
        a.movs(2, 31)
        a.strh_w_imm12(2, 0, 0xAC)
        _emit_addr(2, 0xFFFAF7F7)
        a.str_w_imm12(2, 0, 0xD4)
        _emit_addr(2, 0xFFFFFFFF)
        a.str_w_imm12(2, 0, 0x88)
        a.b_w(ex.topbar_inv_tgt)

        # A2b) Screen1_1View::handleTickEvent 实时轮询 KEY_ON 变化（零劫持 ModelListener！）
        if ex.tick_slot:
            a.label("inj_tick_key_badge")
            _emit_addr(1, flag_ram)
            a.ldrb(2, 1)
            _emit_addr(1, KEY_TICK_CACHE_RAM)
            a.ldrb(3, 1)
            a.cmp_reg(2, 3)
            a.beq("tick_kb_noop")
            a.strb(2, 1)
            a.b_w(ex.topbar_fn)
            a.label("tick_kb_noop")
            a.bx_lr()

    # ---- 模块 B：M 档功率范围可定制拓展 1/256..1/8192 ~ 1/1 ~ 1.1/1 | 1.3/1 ----
    if power_ext:
        # B1) Model::setGroupParam（允许 <= max_pwr；开启超频时允许 0xFE）
        a.label("inj_sgp")
        a.cmp_imm(3, max_pwr)
        a.bls("sgp_accept")
        if overdrive_en:
            a.cmp_imm(3, 0xFE)
            a.beq("sgp_accept")
        a.b_w(ex.sgp_rej)
        a.label("sgp_accept")
        a.b_w(ex.sgp_cmp + 4)

        # B2) Model::setSetting Min.Power（精确放行 0x46, 0x50, ..., max_pwr，零额外寄存器污染）
        a.label("inj_minp")
        for st_idx in range(n_stops):
            a.cmp_imm(2, 0x46 + st_idx * 10)
            a.beq("minp_accept")
        a.b_w(ex.minp_cmp + 4)
        a.label("minp_accept")
        a.b_w(ex.minp_ok)

        # B3) pwr_codec_get（g_sys_cfg[0]=dec, [1]=min_pwr -> 滚轮索引 0..2*n_stops-1）
        a.label("inj_codec_get")
        _emit_addr(3, ex.g_sys_cfg)
        a.ldrb(2, 3, 0)                           # dec_mode
        a.ldrb(0, 3, 1)                           # min_power
        a.cmp_imm(0, 0x46)
        a.bcc("cg_zero")
        a.subs_imm8(0, 0x46)
        a.movs(1, 10)
        a.udiv(0, 0, 1)
        a.cmp_imm(0, n_stops - 1)
        a.bls("cg_dec")
        a.movs(0, n_stops - 1)
        a.b_w("cg_dec")
        a.label("cg_zero")
        a.movs(0, 0)
        a.label("cg_dec")
        a.cmp_imm(2, 0)
        a.beq("cg_ret")
        a.adds_imm8(0, n_stops)
        a.label("cg_ret")
        a.uxtb(0, 0)
        a.bx_lr()

        # B3b) pwr_codec_set(r0=idx 0..2*n_stops-1) -> 写 g_sys_cfg[0..1]
        a.label("inj_codec_set")
        a.cmp_imm(0, n_stops * 2)
        a.bcs("cs_ret")
        a.movs(1, 0)
        a.cmp_imm(0, n_stops)
        a.bcc("cs_wr")
        a.movs(1, 1)
        a.subs_imm8(0, n_stops)
        a.label("cs_wr")
        a.mul10(2, 0)
        a.adds_imm8(2, 0x46)
        a.lsls_imm(2, 2, 8)
        a.orrs(2, 1)
        _emit_addr(3, ex.g_sys_cfg)
        a.strh(2, 3, 0)
        a.label("cs_ret")
        a.bx_lr()

        # B3c) StepItem::updateItem(r0=this, r1=idx, r2=wheel) —— 修复原版写死 6 项 ASCII "     512"！
        if ex.step_item_upd:
            a.label("inj_step_item_upd")
            a.push(0x10, lr=True)                 # push {r4, lr}
            a.mov(4, 0)
            a.cmp_imm(2, 0)
            a.beq("siu_minp")
            a.b_w(ex.step_item_upd + 0x14)        # r2!=0 -> 原版 Step 0.3/0.1 滚轮
            a.label("siu_minp")
            a.cmp_imm(1, n_stops * 2)
            a.bcs("siu_ret")
            # The dimming mask spans x=46..165. Leave the number in place,
            # moving only "1/" for four digits. Recycled rows need a reset.
            a.movs(2, 52)
            a.cmp_imm(1, 3)
            a.bcc("siu_layout")
            a.cmp_imm(1, n_stops)
            a.bcs("siu_layout")
            a.movs(2, 35)
            a.label("siu_layout")
            a.strh_w_imm12(2, 4, 0x7C)
            a.push(0x60)                          # push {r5, r6}（保持 8B 栈对齐）
            a.mov(5, 1)
            a.cmp_imm(5, n_stops)
            a.bcs("siu_dec")
            # 分数行: r4+0xD8 = "1/", r4+0xC4 = tbl_step_frac[r5] (stride 12)
            a.add_w_imm12(0, 4, 0xD8)
            a.movs(1, 10)
            _emit_addr(2, str_1slash)
            a.bl(ex.snprintf_fn)
            a.add_w_imm12(0, 4, 0xC4)
            a.movs(1, 10)
            a.lsls_imm(3, 5, 1)
            a.add_reg(5, 5, 3)                    # r5 * 3
            a.lsls_imm(5, 5, 2)                   # r5 * 12
            _emit_addr(2, tbl_step_frac)
            a.add_reg(2, 2, 5)
            a.bl(ex.snprintf_fn)
            a.pop(0x60)
            a.pop(0x10, pc=True)
            a.label("siu_dec")
            # 小数行: r4+0xD8 = "", r4+0xC4 = tbl_step_dec[r5 - n_stops] (stride 8)
            a.subs_imm8(5, n_stops)
            a.add_w_imm12(0, 4, 0xD8)
            a.movs(1, 10)
            _emit_addr(2, str_empty)
            a.bl(ex.snprintf_fn)
            a.add_w_imm12(0, 4, 0xC4)
            a.movs(1, 10)
            a.lsls_imm(5, 5, 3)                   # * 8
            _emit_addr(2, tbl_step_dec)
            a.add_reg(2, 2, 5)
            a.bl(ex.snprintf_fn)
            a.pop(0x60)
            a.label("siu_ret")
            a.pop(0x10, pc=True)

        # B3d) SetView_Step::onMinPowerSelect(r0=this, r1=idx) —— 动态映射 0..2*n_stops-1
        if ex.step_sel_fn:
            a.label("inj_step_sel")
            a.push(0x70, lr=True)                 # push {r4, r5, r6, lr}
            a.mov(4, 0)
            a.cmp_imm(1, n_stops * 2)
            a.bcs("ss_ret")
            a.movs(5, 0)                          # dec_mode = 0
            a.cmp_imm(1, n_stops)
            a.bcc("ss_calc")
            a.movs(5, 1)                          # dec_mode = 1
            a.subs_imm8(1, n_stops)
            a.label("ss_calc")
            a.mul10(6, 1)
            a.adds_imm8(6, 0x46)                  # r6 = min_power
            a.ldr_imm(0, 4, 0x3C)
            a.ldr_imm(3, 0, 0)
            a.ldr_imm(3, 3, 0x14)
            a.movs(1, 0)
            a.mov(2, 5)
            a.blx(3)                              # presenter->setSetting(0, dec_mode)
            a.ldr_imm(0, 4, 0x3C)
            a.ldr_imm(3, 0, 0)
            a.ldr_imm(3, 3, 0x14)
            a.movs(1, 1)
            a.mov(2, 6)
            a.blx(3)                              # presenter->setSetting(1, min_power)
            a.label("ss_ret")
            a.pop(0x70, pc=True)

        # B3e) SetView_Step::vt[0x3C] (step_sync_fn) —— 进入页面时精准滚到当前档位
        if ex.step_sync_fn and ex.step_anim_fn:
            a.label("inj_step_sync")
            a.push(0x38, lr=True)                 # push {r3, r4, r5, lr}（与原版 +0x3C 帧一致）
            a.mov(4, 0)
            a.ldr_imm(0, 4, 0x3C)
            a.movs(1, 1)
            a.ldr_imm(3, 0, 0)
            a.ldr_imm(3, 3, 0x10)
            a.blx(3)                              # min_power
            a.uxtb(0, 0)
            a.cmp_imm(0, 0x46)
            a.bcc("ssy_zero")
            a.subs_imm8(0, 0x46)
            a.movs(1, 10)
            a.udiv(5, 0, 1)
            a.cmp_imm(5, n_stops - 1)
            a.bls("ssy_dec")
            a.movs(5, n_stops - 1)
            a.b_w("ssy_dec")
            a.label("ssy_zero")
            a.movs(5, 0)
            a.label("ssy_dec")
            a.ldr_imm(0, 4, 0x3C)
            a.movs(1, 0)
            a.ldr_imm(3, 0, 0)
            a.ldr_imm(3, 3, 0x10)
            a.blx(3)                              # dec_mode
            a.uxtb(0, 0)
            a.cmp_imm(0, 1)
            a.bne("ssy_anim")
            a.adds_imm8(5, n_stops)
            a.label("ssy_anim")
            a.add_w_imm12(0, 4, 0x98)
            a.mov(1, 5)
            a.movs(2, 0x14)
            a.bl(ex.step_anim_fn)
            a.b_w(ex.step_sync_fn + 0x3C)

        # B3e2) SetView_Step::setupScreen Min.Power -> r5 档位索引（叶安全 B.W，零破坏 r4/r8/sb/sl/fp/LR）
        ss_spec = _STEP_SETUP_SPECS.get(ex.ver_id)
        if ss_spec is not None:
            ss_cmp_va, _ss_o12, _ss_add3 = ss_spec
            a.label("inj_step_setup_idx")
            a.cmp_imm(0, 0x46)
            a.bcc("ssi_zero")
            a.subs_imm8(0, 0x46)
            a.movs(1, 10)
            a.udiv(5, 0, 1)
            a.cmp_imm(5, n_stops - 1)
            a.bls("ssi_ret")
            a.movs(5, n_stops - 1)
            a.b_w("ssi_ret")
            a.label("ssi_zero")
            a.movs(5, 0)
            a.label("ssi_ret")
            a.b_w(ss_cmp_va + 12)

        # B3f) 开机与预设解包功率校验桩（叶函数零 LR 破坏！允许 0x00..max_pwr + 0xFE，保护掉电/预设记忆）
        def _emit_leaf_pwr_chk(lbl: str, ret_va: int, allow_od: bool) -> None:
            a.label(lbl)
            a.cmp_imm(3, max_pwr)
            a.bls(lbl + "_ok")
            if allow_od and overdrive_en:
                a.cmp_imm(3, 0xFE)
                a.beq(lbl + "_ok")
            elif allow_od:
                a.cmp_imm(3, 0xFE)
                a.bne(lbl + "_rst")
                a.movs(3, 0x00)                   # 关闭超频时旧 0xFE 优雅回落 1/1
                a.b_w(ret_va)
            a.label(lbl + "_rst")
            a.movs(3, 0x46)
            a.label(lbl + "_ok")
            a.b_w(ret_va)

        if ex.unpack_grp_cmp:
            _emit_leaf_pwr_chk("inj_ug_chk", ex.unpack_grp_cmp + 6, allow_od=True)
        if ex.preset_grp_cmp:
            _emit_leaf_pwr_chk("inj_pg_chk", ex.preset_grp_cmp + 6, allow_od=True)
        if ex.preset_multi_cmp:
            _emit_leaf_pwr_chk("inj_pm_chk", ex.preset_multi_cmp + 6, allow_od=False)

        # B4) 核心旋钮/ALL 功率调整 PWR_ADJ(grp=r0, delta=r1)：保留标准 1/1 (0x00) 绝不跳档！
        a.label("inj_pwr_adj")
        a.push(0x30, lr=True)                     # push {r4, r5, lr}
        _emit_addr(4, ex.g_groups)
        _emit_addr(5, ex.g_sys_cfg)
        a.mul10(3, 0)                             # r3 = grp * 10
        a.add_reg(3, 4, 3)                        # r3 = &g_groups[grp]
        a.ldrb(2, 3, 1)                           # r2 = cur M-power
        a.cmp_imm(1, 0)
        a.bgt("adj_up")
        a.beq("adj_ret")
        # delta < 0
        a.cmp_imm(2, 0xFE)
        a.bne("adj_orig")
        a.movs(2, 0x00)
        a.strb(2, 3, 1)
        a.pop(0x30, pc=True)
        a.label("adj_up")
        if overdrive_en:
            a.cmp_imm(2, 0xFE)
            a.beq("adj_ret")
            a.cmp_imm(2, 0x00)
            a.bne("adj_orig")
            a.movs(2, 0xFE)
            a.strb(2, 3, 1)
        else:
            a.cmp_imm(2, 0xFE)
            a.bne("adj_up_no_fe")
            a.movs(2, 0x00)
            a.strb(2, 3, 1)
            a.b_w("adj_ret")
            a.label("adj_up_no_fe")
            a.cmp_imm(2, 0x00)
            a.bne("adj_orig")
        a.label("adj_ret")
        a.pop(0x30, pc=True)
        a.label("adj_orig")
        a.b_w(ex.pwr_adj + 6)                     # 跳回原版 add.w r3, r0, r0, lsl #2

        # B5) ALL 组上调触顶判断（开启超频 -> 0xFE 才触顶；关闭超频 -> 0x00/0xFE 触顶）
        a.label("inj_all_top")
        a.ldrb(1, 3, 1)
        if overdrive_en:
            a.cmp_imm(1, 0xFE)
            a.beq("all_top_hit")
        else:
            a.cmp_imm(1, 0x00)
            a.beq("all_top_hit")
            a.cmp_imm(1, 0xFE)
            a.beq("all_top_hit")
        a.b_w(ex.pwr_all_top + 2)
        a.label("all_top_hit")
        a.b_w(ex.pwr_all_top_tgt)

        # B6) 触摸屏 +/- 按钮 Screen1_1View::vt[+0x60]（r4=view, r5=cur, r6=delta, r7=grp, r0=step）
        a.label("inj_pm")
        a.uxtb(3, 0)
        a.cmp_imm(6, 0)
        a.bgt("pm_up")
        a.beq("pm_orig")
        # delta < 0
        a.cmp_imm(5, 0xFE)
        a.bne("pm_orig")
        a.movs(3, 0x00)
        a.b_w(ex.pm_fn + 0x62)
        a.label("pm_up")
        if overdrive_en:
            a.cmp_imm(5, 0xFE)
            a.beq("pm_set_top")
            a.cmp_imm(5, 0x00)
            a.bne("pm_orig")
            a.label("pm_set_top")
            a.movs(3, 0xFE)
            a.b_w(ex.pm_fn + 0x62)
        else:
            a.cmp_imm(5, 0xFE)
            a.beq("pm_set_zero")
            a.cmp_imm(5, 0x00)
            a.bne("pm_orig")
            a.label("pm_set_zero")
            a.movs(3, 0x00)
            a.b_w(ex.pm_fn + 0x62)
        a.label("pm_orig")
        a.cmp_imm(6, 0)
        a.b_w(ex.pm_fn + 0x26)

        # B7) GroupCard::render（支持 1/1024..1/8192 +0.x、小数 0.0..-3.0 与 1.1/1 | 1.3/1 | 1/1）
        #     所有 4 位分母与负小数均动态切换 Font[16]（已实证含 '-0123456789.' 且宽 <= 254px，零裁切零缺字！）
        sh = ex.gc_shift
        has_gc_scale = bool(ex.gc_orig_tid and ex.gc_small_tid)

        def _card_xy(offset: int, x: int, y: int) -> None:
            a.movw(3, x)
            a.movt(3, y & 0xFFFF)
            a.str_w_imm12(3, 4, offset + sh)

        a.label("inj_gc_render")
        a.cmp_imm(5, 0xFE)
        a.bne("gc_not_fe")
        a.b_w("gc_fe")
        a.label("gc_not_fe")
        a.cmp_imm(5, 0x5B)
        a.bcc("gc_go_orig")
        a.cmp_imm(5, 0x82)
        a.bls("gc_ext")
        a.label("gc_go_orig")
        a.b_w("gc_clamp_orig")

        a.label("gc_ext")
        a.cmp_ip_0()
        a.beq("gc_ext_frac")
        # 十进制模式: 0x5B..0x64 (0.9..0.0) 走原版 Font[44]; 0x65..0x82 (-0.1..-3.0) 走 Font[16] "-%d.%d"
        a.cmp_imm(5, 0x64)
        a.bls("gc_go_orig")
        if has_gc_scale:
            a.movw(3, ex.gc_small_tid)
            a.strh_w_imm12(3, 4, 0x22C + sh)
        a.mov(0, 5)
        a.subs_imm8(0, 100)                       # d = pwr - 100 (1..30)
        a.movs(1, 10)
        a.udiv(3, 0, 1)                           # ip = 0..3
        a.mul10(1, 3)
        a.sub_reg(0, 0, 1)                        # fp = 0..9
        a.str_sp(0, 0)                            # [sp+0] = fp
        a.add_w_imm12(0, 4, 0x594 + sh)
        a.movs(1, 10)
        _emit_addr(2, str_fmt_neg)
        a.bl(ex.snprintf_fn)
        a.movs(3, 0)
        a.strb_w_imm12(3, 4, 0x1DD + sh)
        a.strb_w_imm12(3, 4, 0x2BD + sh)
        a.strb_w_imm12(3, 4, 0x271 + sh)
        # Center the smaller signed value on the native decimal line.
        _card_xy(0x204, 95 if has_gc_scale else 93, 53 if has_gc_scale else 10)
        a.b_w("gc_bar_clamp")

        a.label("gc_ext_frac")
        # 分数模式 0x5B..0x82: 1/1024..1/8192 (+0.1..+0.9) 动态切换 Font[16]
        if has_gc_scale:
            a.movw(3, ex.gc_small_tid)
            a.strh_w_imm12(3, 4, 0x22C + sh)
        a.mov(0, 5)
        a.subs_imm8(0, 91)                        # x = pwr - 91 (0..39)
        a.movs(1, 10)
        a.udiv(2, 0, 1)                           # q = 0..3
        a.mul10(1, 2)
        a.sub_reg(0, 0, 1)                        # x % 10
        a.movs(6, 9)
        a.sub_reg(6, 6, 0)                        # rem = 0..9 (0=整档)
        a.lsls_imm(2, 2, 3)                       # q * 8
        _emit_addr(3, tbl_den4)
        a.add_reg(2, 3, 2)
        a.add_w_imm12(0, 4, 0x594 + sh)
        a.movs(1, 10)
        a.bl(ex.snprintf_fn)
        a.movs(3, 1)
        a.strb_w_imm12(3, 4, 0x1DD + sh)          # '1/' visible = 1
        a.cmp_imm(6, 0)
        a.bne("gc_ext_frac_plus")
        a.movs(3, 0)
        a.strb_w_imm12(3, 4, 0x2BD + sh)          # '+' visible = 0
        a.strb_w_imm12(3, 4, 0x271 + sh)          # dec visible = 0
        # Align Font[16] digits with the native "1/" before any optional
        # group controls replace them with the larger numeric wildcard.
        _card_xy(0x1BC, 116 if has_gc_scale else 32, 51)
        _card_xy(0x204, 121 if has_gc_scale else 82, 56 if has_gc_scale else -9)
        a.b_w("gc_bar_clamp")

        a.label("gc_ext_frac_plus")
        a.add_w_imm12(0, 4, 0x5A8 + sh)
        a.movs(1, 10)
        _emit_addr(2, str_fmt_0d)
        a.mov(3, 6)
        a.bl(ex.snprintf_fn)
        a.movs(3, 1)
        a.strb_w_imm12(3, 4, 0x2BD + sh)          # '+' visible = 1
        a.strb_w_imm12(3, 4, 0x271 + sh)          # '0.x' visible = 1
        _card_xy(0x1BC, 57 if has_gc_scale else 26, 51)      # 1/
        _card_xy(0x204, 60 if has_gc_scale else 76, 56 if has_gc_scale else -9)
        _card_xy(0x29C, 263 if has_gc_scale else 298, 64)    # +
        _card_xy(0x250, 293 if has_gc_scale else 328, 51)    # tenths
        a.label("gc_bar_clamp")
        a.cmp_reg(5, 7)
        a.bls("gc_bar")
        a.mov(5, 7)
        a.label("gc_bar")
        a.b_w(ex.gc_fn + 0x9E)

        # r5 == 0xFE (1.1/1 | 1.3/1 | 1/1): 分数恢复 Font[44] + Font[30] "/1"；十进制 "10.1" | "10.3" | "10.0"
        a.label("gc_fe")
        if has_gc_scale:
            a.movw(3, ex.gc_orig_tid)
            a.strh_w_imm12(3, 4, 0x22C + sh)
        a.cmp_ip_0()
        a.bne("gc_fe_dec")
        a.add_w_imm12(0, 4, 0x594 + sh)
        a.movs(1, 10)
        _emit_addr(2, str_od_main)
        a.bl(ex.snprintf_fn)
        a.add_w_imm12(0, 4, 0x5A8 + sh)
        a.movs(1, 10)
        _emit_addr(2, str_div1)
        a.bl(ex.snprintf_fn)
        a.movs(3, 0)
        a.strb_w_imm12(3, 4, 0x1DD + sh)          # '1/' visible = 0
        a.strb_w_imm12(3, 4, 0x2BD + sh)          # '+' visible = 0
        a.movs(3, 1)
        a.strb_w_imm12(3, 4, 0x271 + sh)          # '/1' (dec widget, Font[30]) visible = 1
        _card_xy(0x204, 72, -9)
        _card_xy(0x250, 296 if overdrive_en else 234, 51)
        a.movs(5, 0)                              # 进度条满格
        a.b_w(ex.gc_fn + 0x9E)

        a.label("gc_fe_dec")
        a.add_w_imm12(0, 4, 0x594 + sh)
        a.movs(1, 10)
        _emit_addr(2, str_od_dec)
        a.bl(ex.snprintf_fn)
        a.movs(3, 0)
        a.strb_w_imm12(3, 4, 0x1DD + sh)
        a.strb_w_imm12(3, 4, 0x2BD + sh)
        a.strb_w_imm12(3, 4, 0x271 + sh)
        _emit_addr(3, 0x000A005D)
        a.str_w_imm12(3, 4, 0x204 + sh)
        a.movs(5, 0)
        a.b_w(ex.gc_fn + 0x9E)

        a.label("gc_clamp_orig")
        if has_gc_scale:
            a.movw(3, ex.gc_orig_tid)
            a.strh_w_imm12(3, 4, 0x22C + sh)      # 恢复原版 Font[44] H=128
        a.cmp_reg(5, 7)
        a.bls("gc_orig")
        a.mov(5, 7)                               # 仅钳位进度条用 r5，不改十进制计算用 r2
        a.label("gc_orig")
        a.cmp_ip_0()
        a.b_w(ex.gc_fn + 0x1E)

        # B8) Screen1_1View::vt[+0x5c] 功率数字格式化（r4=power, r5=buf, r6=out_digits*, r0=dec_mode）
        has_fmt_scale = bool(ex.fmt_orig_tid and ex.fmt_small_tid)
        if has_fmt_scale:
            a.label("fmt_set_tid")
            _emit_addr(1, ex.fmt_ta_delta)
            a.sub_reg(1, 5, 1)
            a.lsrs_imm(3, 1, 24)
            a.cmp_imm(3, 0x20)
            a.bne("fst_ret")
            a.ldrh_w_imm12(3, 1, 0x2C)
            a.push(0x10)
            a.movw(4, ex.fmt_orig_tid)
            a.cmp_reg(3, 4)
            a.beq("fst_write")
            a.movw(4, ex.fmt_small_tid)
            a.cmp_reg(3, 4)
            a.bne("fst_pop")
            a.label("fst_write")
            a.strh_w_imm12(2, 1, 0x2C)
            a.label("fst_pop")
            a.pop(0x10)
            a.label("fst_ret")
            a.bx_lr()

        a.label("inj_fmt_pwr")
        a.uxtb(0, 0)
        a.cmp_imm(4, 0xFE)
        a.beq("fmt_fe")
        a.cmp_imm(4, 0x5B)
        a.bcc("fmt_orig")
        a.cmp_imm(4, 0x82)
        a.bhi("fmt_orig")
        a.cmp_imm(0, 0)
        a.bne("fmt_ext_dec")
        # 分数 0x5B..0x82 -> "1024"/"2048"/"4096"/"8192", Font[16], digits=4
        if has_fmt_scale:
            a.movw(2, ex.fmt_small_tid)
            a.bl("fmt_set_tid")
        a.mov(0, 4)
        a.subs_imm8(0, 91)
        a.movs(1, 10)
        a.udiv(2, 0, 1)
        a.lsls_imm(2, 2, 3)
        _emit_addr(3, tbl_den4)
        a.add_reg(2, 3, 2)
        a.mov(0, 5)
        a.movs(1, 10)
        a.bl(ex.snprintf_fn)
        a.movs(3, 4)
        a.strb(3, 6, 0)
        a.b_w(ex.fmt_fn + 0x64)

        a.label("fmt_ext_dec")
        a.cmp_imm(4, 0x64)
        a.bls("fmt_dec_restore")
        if has_fmt_scale:
            a.movw(2, ex.fmt_small_tid)
            a.bl("fmt_set_tid")
        a.mov(0, 4)
        a.subs_imm8(0, 100)
        a.movs(1, 10)
        a.udiv(3, 0, 1)
        a.mul10(1, 3)
        a.sub_reg(0, 0, 1)
        a.str_sp(0, 0)
        a.mov(0, 5)
        a.movs(1, 10)
        _emit_addr(2, str_fmt_neg)
        a.bl(ex.snprintf_fn)
        a.b_w(ex.fmt_fn + 0x64)

        a.label("fmt_fe")
        a.cmp_imm(0, 0)
        a.bne("fmt_fe_dec")
        if has_fmt_scale:
            a.movw(2, ex.fmt_orig_tid)
            a.bl("fmt_set_tid")
        a.mov(0, 5)
        a.movs(1, 10)
        _emit_addr(2, str_od_main)
        a.bl(ex.snprintf_fn)
        a.movs(3, 3 if overdrive_en else 1)
        a.strb(3, 6, 0)
        a.b_w(ex.fmt_fn + 0x64)
        a.label("fmt_fe_dec")
        if has_fmt_scale:
            a.movw(2, ex.fmt_small_tid)
            a.bl("fmt_set_tid")
        a.mov(0, 5)
        a.movs(1, 10)
        _emit_addr(2, str_od_dec)
        a.bl(ex.snprintf_fn)
        a.b_w(ex.fmt_fn + 0x64)
        a.label("fmt_orig")
        if has_fmt_scale:
            a.movw(2, ex.fmt_orig_tid)
            a.bl("fmt_set_tid")
        a.cmp_imm(0, 0)
        a.bne("fmt_dec")
        a.b_w(ex.fmt_fn + 0x18)
        a.label("fmt_dec_restore")
        if has_fmt_scale:
            a.movw(2, ex.fmt_orig_tid)
            a.bl("fmt_set_tid")
        a.label("fmt_dec")
        a.b_w(ex.fmt_fn + 0x3C)

        # B9) 主屏 4 行列表 GroupListItem 功率格式化钩子（r4=this, r5=pwr, r2=pwr, r1=dec_mode）
        #     支持 0xFE (1.1/1|1.3/1|10.1|10.3)、0x5B..0x82 分数 (1/1024..1/8192 +0.x) 与小数 (-0.1..-3.0)！
        if ex.gl_pwr_fn:
            a.label("inj_gl_pwr")
            a.add_w_imm12(0, 4, 0x660)
            a.cmp_imm(5, 0xFE)
            a.beq("gl_fe")
            a.cmp_imm(5, 0x5B)
            a.bcc("gl_orig")
            a.cmp_imm(5, 0x82)
            a.bhi("gl_orig")
            a.cmp_imm(1, 0)
            a.bne("gl_ext_dec")
            # 分数 0x5B..0x82: r6 = (0 if xmod==9 else xmod+1), 写 denominator 后直落原版 +0x3C (宽字布局 + +0.x)
            a.mov(1, 5)
            a.subs_imm8(1, 91)
            a.movs(2, 10)
            a.udiv(3, 1, 2)                       # q = 0..3
            a.mul10(2, 3)
            a.sub_reg(1, 1, 2)                    # xmod = 0..9
            a.cmp_imm(1, 9)
            a.bne("gl_has_frac")
            a.movs(6, 0)
            a.b_w("gl_do_den")
            a.label("gl_has_frac")
            a.adds_imm3(6, 1, 1)                  # r6 = 1..9 -> 原版计算 10 - r6 = 9..1
            a.label("gl_do_den")
            a.lsls_imm(3, 3, 3)
            _emit_addr(2, tbl_den4)
            a.add_reg(2, 2, 3)
            a.movs(1, 10)
            a.bl(ex.snprintf_fn)
            a.b_w("gl_den4_layout")               # 跳至 4 位分母专属坐标布局（防盖住 '+' 撞上 '0.x'）
            a.label("gl_ext_dec")
            a.cmp_imm(5, 0x64)
            a.bls("gl_orig")
            a.mov(1, 5)
            a.subs_imm8(1, 100)
            a.movs(2, 10)
            a.udiv(3, 1, 2)
            a.mul10(2, 3)
            a.sub_reg(1, 1, 2)
            a.str_sp(1, 0)
            a.movs(1, 10)
            _emit_addr(2, str_fmt_neg)
            a.bl(ex.snprintf_fn)
            a.movs(5, 0)
            a.b_w(ex.gl_pwr_fn + 0xE6)
            a.label("gl_fe")
            a.cmp_imm(1, 0)
            a.bne("gl_fe_dec")
            if overdrive_en:
                # 1.1/1 | 1.3/1：主缓冲写 "1.1"/"1.3"（无 '/' 防 '?'），启用原版 '/' 控件 + 小数缓冲 "1"
                _emit_addr(2, str_od_main)
                a.movs(1, 10)
                a.bl(ex.snprintf_fn)
                a.add_w_imm12(0, 4, 0x674)
                a.movs(1, 10)
                _emit_addr(2, str_div1 + 1)       # "1\0"
                a.bl(ex.snprintf_fn)
                a.movs(3, 0)
                a.strb_w_imm12(3, 4, 0x1B1)       # '1' prefix visible = 0
                a.strb_w_imm12(3, 4, 0x28D)       # '+' visible = 0
                a.movs(3, 1)
                a.strb_w_imm12(3, 4, 0x1F9)       # '/' widget visible = 1 (原版原生 '/' 字形!)
                a.strb_w_imm12(3, 4, 0x2D5)       # '1' suffix visible = 1
                # "3" extends further right than "1". Open the gap on both
                # sides of the join without moving the center of the row.
                gap = 6 if od_lv == "1.3" else 2
                _emit_addr(3, 0x000C00AE - gap)   # main
                a.str_w_imm12(3, 4, 0x220)
                _emit_addr(3, 0x001E00FA + gap)   # slash
                a.str_w_imm12(3, 4, 0x1D8)
                _emit_addr(3, 0x0021010C + gap)   # suffix
                a.str_w_imm12(3, 4, 0x2B4)
                a.emit(struct.pack("<H", 0xB002)) # add sp, #8
                a.pop(0x70, pc=True)              # pop {r4, r5, r6, pc}
            else:
                _emit_addr(2, str_div1 + 1)       # "1\0" -> 原生 "1" + "/" + "1"
                a.movs(1, 10)
                a.bl(ex.snprintf_fn)
                a.movs(3, 1)
                a.strb_w_imm12(3, 4, 0x1B1)       # '1' visible = 1
                a.strb_w_imm12(3, 4, 0x1F9)       # '/' visible = 1
                a.movs(6, 0)                      # no +0.x
                a.b_w(ex.gl_pwr_fn + 0x10E)
            a.label("gl_fe_dec")
            _emit_addr(2, str_od_dec)
            a.movs(1, 10)
            a.bl(ex.snprintf_fn)
            a.movs(5, 0)
            a.b_w(ex.gl_pwr_fn + 0xE6)
            a.label("gl_orig")
            a.b_w(ex.gl_pwr_fn + 0x0C)
            a.label("gl_den4_layout")
            # 恢复 '1' 与 '/' 可见性（防从 1.1/1 或小数模式切回后隐藏）
            a.movs(3, 1)
            a.strb_w_imm12(3, 4, 0x1B1)
            a.strb_w_imm12(3, 4, 0x1F9)
            a.cmp_imm(6, 0)
            a.bne("gl_den4_plus")
            a.movs(5, 0x8E)                       # '1'   x=142
            a.movs(0, 0xA4)                       # '/'   x=164
            a.movs(1, 0xB3)                       # 'den' x=179
            a.movw(2, 0x13E)                      # '+'   x=318 (hidden)
            a.movw(3, 0x152)                      # '0.x' x=338 (hidden)
            a.b_w(ex.gl_pwr_fn + 0x70)
            a.label("gl_den4_plus")
            a.movs(5, 0x76)                       # '1'   x=118
            a.movs(0, 0x8C)                       # '/'   x=140
            a.movs(1, 0x9B)                       # 'den' x=155 (4位宽 ~132px -> 287)
            a.movw(2, 0x12D)                      # '+'   x=301 (留足 ~14px 间距，彻底告别 1/10240.7 叠字)
            a.movw(3, 0x141)                      # '0.x' x=321 (止于 ~367，远离右侧 '+' 按钮)
            a.b_w(ex.gl_pwr_fn + 0x70)

            # Only the display uses this delta. 0xFE is above full power,
            # not a level below the minimum. Clamp stale out-of-range values
            # before the native multiply/divide sees a negative width.
            site = _list_bar_site(ex, orig_image, base)
            info["inj_gl_bar"] = a.here()
            a.cmp_imm(6, 0xFE)
            a.bne("gl_delta")
            a.movs(6, 0)
            a.label("gl_delta")
            a.emit(bytes.fromhex("baeb0606"))      # subs.w r6, r10, r6
            a.bcs("gl_delta_ok")
            a.movs(6, 0)
            a.label("gl_delta_ok")
            a.b_w(site + 4)

    # ---- 模块 A3：Font[4] 零拷贝字形扩展（补充 'E'/'K'/'Y' 3 字形，零豆腐块）----
    if touch_ui:
        while len(a.buf) % 4:
            a.emit(b"\xff")
        ext_f4, f4_gl, f4_gd, f4_n = build_font_extension(
            orig_image, base, ex.font4_glist, ex.font4_gdata, ex.font4_n,
            get_font4_key_glyphs(), a.here(),
        )
        a.emit(ext_f4)
        info["font4_meta"] = (f4_gl, f4_gd, f4_n)

    # 应用预设时 r8 装有 [0..3]。拆开原版整字写入，保留 [3] 屏幕亮度。
    # 此后 r8 不再用到，返回前原版 pop.w 恢复它。B.W 往返不占用仍在使用的 lr。
    if len(a.buf) % 2:
        a.emit(b"\xff")
    info["inj_preset_settings"] = a.here()
    a.strh_w_imm12(8, 1, 0)                  # [0..1] 显示格式和最低功率
    a.emit(bytes.fromhex("4fea1848"))          # lsr.w r8, r8, #16
    a.strb_w_imm12(8, 1, 2)                  # [2] 步进
    a.b_w(ex.preset_apply + 0x8E)

    if power_ext and ex.gc_orig_tid and ex.gc_small_tid:
        # TTL bypasses the M formatter. Both the four-digit wildcard and
        # the optional single-group overlay can leave a different font on
        # this recycled card. Preserve CMP flags and the FEC value in r3.
        info["inj_gc_ttl"] = a.here()
        a.strb_w_imm12(1, 4, 0x305 + ex.gc_shift)
        a.movw(2, ex.gc_orig_tid)
        a.strh_w_imm12(2, 4, 0x22C + ex.gc_shift)
        a.b_w(ex.gc_fn + 0xDC)

    blob = a.build()
    for k in (
        "inj_tg_get", "inj_topbar_key", "inj_tick_key_badge",
        "inj_sgp", "inj_minp", "inj_codec_get", "inj_codec_set",
        "inj_step_item_upd", "inj_step_sel", "inj_step_sync", "inj_step_setup_idx",
        "inj_ug_chk", "inj_pg_chk", "inj_pm_chk",
        "inj_pwr_adj", "inj_all_top", "inj_pm", "inj_gc_render", "inj_fmt_pwr", "inj_gl_pwr",
    ):
        if k in a.labels:
            info[k] = a.labels[k]
    return blob, info


def build_extras_regions(ex: X3ProExtras, orig_image: bytes, base: int,
                         tgfx_get_text: int, extra_info: dict,
                         touch_ui: bool = True,
                         power_ext: bool = True,
                         min_power: str = "1024",
                         overdrive_level: str = "1.1") -> list[tuple[int, bytes, bytes, str]]:
    """生成主屏 KEY 指示 + 可定制功率扩展 (1/256..1/8192 & 1/1..1.3/1) + 版本号 v9.1.2 的全部原位补丁点。"""
    mp_str, n_stops, max_pwr, od_lv, overdrive_en = _resolve_x3pro_power_opts(min_power, overdrive_level)
    regions: list[tuple[int, bytes, bytes, str]] = []

    def _bw(src: int, dst: int, pad_nops: int = 0) -> bytes:
        asm = _Asm(src)
        asm.b_w(dst)
        for _ in range(pad_nops):
            asm.nop()
        return asm.build()

    # 原版此处 r3=0，ip=0x100。只换半字写入的源寄存器，保留后面复用的 ip。
    # [8] 仍为 0，[9] 英文 1 → 中文 0；正常启动仍由 unpack_syscfg 恢复用户选择。
    regions.append((
        ex.default_lang_store, bytes.fromhex("a1f808c0"), bytes.fromhex("a1f80830"),
        "X3 Pro 初始/恢复出厂语言默认中文，保留已保存的语言设置",
    ))
    # 只修改应用预设的两条写指令，正常开机读档与预设数据布局均不变。
    # str.w r8,[r1] → 仅写 [0..2]，strh r6,[r1,#8] → strb，保留 [9] 语言。
    preset_store = ex.preset_apply + 0x8A
    regions.append((
        preset_store, bytes.fromhex("c1f800800e81"),
        _bw(preset_store, extra_info["inj_preset_settings"]) + bytes.fromhex("0e72"),
        "读取预设时保留当前系统语言和屏幕亮度，拍摄设置照常恢复",
    ))

    # 采样入口已将 r7 清零。交换使用 r1/r2 直接写回，无需把 r2 留在 r7。
    # 否则最后一次交换的值会额外计入中间 24 项的和，令评分随采样顺序变化。
    regions.append((
        ex.scan_rssi_swap, bytes.fromhex("17 46"), bytes.fromhex("00 bf"),
        "频道扫描 RSSI 排序保留 r7 零初值（mov r7, r2 -> nop）",
    ))

    if ex.ver_addr and ex.ver_orig:
        if ex.ver_ptr_addr and extra_info.get("str_fw_ver"):
            regions.append((
                ex.ver_ptr_addr,
                struct.pack("<I", ex.ver_addr),
                struct.pack("<I", extra_info["str_fw_ver"]),
                "固件版本号指针 0x%08X 重指代码洞 'v9.1.2' (0x%08X)，保留原版 0x%08X 尾合并串零破坏"
                % (ex.ver_ptr_addr, extra_info["str_fw_ver"], ex.ver_addr),
            ))
        else:
            regions.append((
                ex.ver_addr, ex.ver_orig, FW_VER_BRAND,
                "固件版本号原位升级 %r -> 'v9.1.2'" % ex.ver_orig.rstrip(b"\x00").decode("ascii", errors="replace"),
            ))

    if touch_ui:
        f4_gl, f4_gd, f4_n = extra_info["font4_meta"]
        tb_inv_orig = _bw(ex.topbar_inv_bw, ex.topbar_inv_tgt)
        regions += [
            (tgfx_get_text, bytes.fromhex("044a054b"),
             _bw(tgfx_get_text, extra_info["inj_tg_get"]),
             "Texts::getText(0x%08X) -> inj_tg_get（主屏 tid=%d 'CH' <-> 'KEY'）"
             % (tgfx_get_text, ex.tid_ch)),
            (ex.topbar_inv_bw, tb_inv_orig,
             _bw(ex.topbar_inv_bw, extra_info["inj_topbar_key"]),
             "Screen1_1View::vt[47] 尾部 -> inj_topbar_key（主屏左上角金黄 KEY 徽标）"),
            (ex.font4_glist_lit, struct.pack("<I", ex.font4_glist), struct.pack("<I", f4_gl),
             "Font[4] glyphs 表重指代码洞 0x%08X（补全 E/K/Y 零豆腐块）" % f4_gl),
            (ex.font4_gdata_lit, struct.pack("<I", ex.font4_gdata), struct.pack("<I", f4_gd),
             "Font[4] glyphData 桶指针表重指代码洞 0x%08X" % f4_gd),
            (ex.font4_n_insn, bytes([ex.font4_n, 0x22]), bytes([f4_n, 0x22]),
             "Font[4] glyph 数量 movs r2, #%d -> #%d" % (ex.font4_n, f4_n)),
        ]
        if ex.tick_slot and "inj_tick_key_badge" in extra_info:
            regions.append((
                ex.tick_slot, struct.pack("<I", ex.tick_orig),
                struct.pack("<I", extra_info["inj_tick_key_badge"] | 1),
                "Screen1_1View::handleTickEvent vtable -> inj_tick_key_badge（不劫持 ModelListener，实时刷新金黄 KEY）",
            ))

    if power_ext:
        od_tag = "1.3/1" if od_lv == "1.3" else ("1.1/1" if overdrive_en else "1/1")
        sgp_orig = bytes.fromhex("5a2b53d8")
        minp_orig = bytes.fromhex("5a2a4cd0")
        at_off = ex.pwr_all_top_tgt - (ex.pwr_all_top + 4)
        assert 0 <= at_off <= 126 and at_off % 2 == 0
        at_cbz_hw = 0xB100 | (((at_off >> 6) & 1) << 9) | (((at_off >> 1) & 0x1F) << 3) | 1
        all_top_orig = bytes.fromhex("5978") + struct.pack("<H", at_cbz_hw)
        adj_orig = bytes.fromhex("30b55a4c")

        regions += [
            (ex.sgp_cmp, sgp_orig, _bw(ex.sgp_cmp, extra_info["inj_sgp"]),
             "Model::setGroupParam 放开 M 档功率 0x00..0x%02X(1/%s)%s"
             % (max_pwr, mp_str, " & 0xFE(%s)" % od_tag if overdrive_en else "")),
            (ex.minp_cmp, minp_orig, _bw(ex.minp_cmp, extra_info["inj_minp"]),
             "Model::setSetting Min.Power 放开至 0x%02X(1/%s，共 %d 档)" % (max_pwr, mp_str, n_stops)),
            (ex.pwr_codec_cmp - 12, bytes.fromhex("084b1878"), _bw(ex.pwr_codec_cmp - 12, extra_info["inj_codec_get"]),
             "Min.Power codec_get -> 动态映射 %d 档分数/小数索引 (0..%d)" % (n_stops, n_stops * 2 - 1)),
            (ex.pwr_codec_cmp + 0x1C, bytes.fromhex("052808d8"), _bw(ex.pwr_codec_cmp + 0x1C, extra_info["inj_codec_set"]),
             "Min.Power codec_set -> 动态写回 0x46..0x%02X(1/%s)" % (max_pwr, mp_str)),
            (ex.pwr_adj, adj_orig, _bw(ex.pwr_adj, extra_info["inj_pwr_adj"]),
             "核心旋钮功率调节 PWR_ADJ 支持 1/%s ~ %s（保留标准 1/1 不跳档）" % (mp_str, od_tag)),
            (ex.pwr_all_top - 2, all_top_orig, _bw(ex.pwr_all_top - 2, extra_info["inj_all_top"]),
             "ALL 组上调触顶阈值 -> %s" % od_tag),
            (ex.pm_fn + 0x22, bytes.fromhex("002ec3b2"), _bw(ex.pm_fn + 0x22, extra_info["inj_pm"]),
             "触摸屏 +/- 按钮支持 1/%s ~ %s（保留标准 1/1 不跳档）" % (mp_str, od_tag)),
            (ex.gc_fn + 0x1A, bytes.fromhex("bcf1000f"), _bw(ex.gc_fn + 0x1A, extra_info["inj_gc_render"]),
             "GroupCard 功率渲染支持 1/1024..1/8192(+0.x)、小数 0.0..-3.0 与 %s" % od_tag),
            (ex.fmt_fn + 0x14, bytes.fromhex("c0b288b9"), _bw(ex.fmt_fn + 0x14, extra_info["inj_fmt_pwr"]),
             "Screen1_1View 功率格式化支持 1/1024..1/8192、小数 -0.1..-3.0 与 %s" % od_tag),
        ]
        if ex.gc_orig_tid and ex.gc_small_tid:
            site = ex.gc_fn + 0xD8
            before = struct.pack("<HH", 0xF884, 0x1305 + ex.gc_shift)  # strb.w r1, [r4, ...]
            regions.append((site, before, _bw(site, extra_info["inj_gc_ttl"]),
                            "GroupCard 切回 TTL 时恢复曝光补偿数字和小数点字形"))
        if n_stops >= 4:
            str_mp_u16 = (("%8s\x00" % mp_str).encode("utf-16le"))
            regions.append((
                ex.str_512, "     512\x00".encode("utf-16le"), str_mp_u16,
                "UTF-16LE 备用 Min.Power 文本 '     512' -> '%8s'" % mp_str,
            ))
        if ex.step_wheel_n_addr:
            regions.append((
                ex.step_wheel_n_addr, bytes.fromhex("0621"), bytes([n_stops * 2, 0x21]),
                "SetView_StepBase Min.Power 滚轮项数 6 -> %d（1/128..1/%s + 小数）" % (n_stops * 2, mp_str),
            ))
        if ex.step_item_upd and "inj_step_item_upd" in extra_info:
            regions.append((
                ex.step_item_upd, bytes.fromhex("10b50446"), _bw(ex.step_item_upd, extra_info["inj_step_item_upd"]),
                "StepItem::updateItem -> 完整渲染 1/128..1/%s 与 3.0..-3.0（修复原版写死 1/512）" % mp_str,
            ))
        if ex.step_sel_fn and "inj_step_sel" in extra_info:
            regions.append((
                ex.step_sel_fn, bytes.fromhex("10b50446"), _bw(ex.step_sel_fn, extra_info["inj_step_sel"]),
                "SetView_Step::onMinPowerSelect -> 动态下发 0x46..0x%02X(1/%s)" % (max_pwr, mp_str),
            ))
        if ex.step_sync_fn and "inj_step_sync" in extra_info:
            regions.append((
                ex.step_sync_fn, bytes.fromhex("38b50446"), _bw(ex.step_sync_fn, extra_info["inj_step_sync"]),
                "SetView_Step::vt[0x3C] -> 进入设置页滚轮精准定位 0..%d" % (n_stops * 2 - 1),
            ))
        ss_spec = _STEP_SETUP_SPECS.get(ex.ver_id)
        if ss_spec is not None and "inj_step_setup_idx" in extra_info:
            ss_cmp_va, ss_o12, ss_add3 = ss_spec
            regions.append((
                ss_cmp_va, bytes.fromhex(ss_o12),
                _bw(ss_cmp_va, extra_info["inj_step_setup_idx"], 4),
                "SetView_Step::setupScreen Min.Power 档位映射 0x46..0x%02X -> 0..%d（修复重进/重启滚轮回弹 1/512）"
                % (max_pwr, n_stops - 1),
            ))
            regions.append((
                ss_add3, bytes.fromhex("0335"), bytes([n_stops, 0x35]),
                "SetView_Step::setupScreen 小数模式偏移 addeq r5, #3 -> #%d" % n_stops,
            ))
        if ex.enc_step_cw_cmp:
            hi_idx = n_stops * 2 - 1
            regions.append((
                ex.enc_step_cw_cmp, bytes.fromhex("052828bf0520"),
                bytes([hi_idx, 0x28, 0x28, 0xBF, hi_idx, 0x20]),
                "Encoder_CW Min.Power 页上限 5 -> %d（旋钮可选全 %d 档）" % (hi_idx, n_stops * 2),
            ))
        if ex.unpack_grp_cmp and "inj_ug_chk" in extra_info:
            regions.append((
                ex.unpack_grp_cmp, bytes.fromhex("5b2b28bf4623"),
                _bw(ex.unpack_grp_cmp, extra_info["inj_ug_chk"], 1),
                "开机 unpack_group 放行 1/%s & %s（修复重启回退 1/128）" % (mp_str, od_tag),
            ))
        if ex.preset_grp_cmp and "inj_pg_chk" in extra_info:
            regions.append((
                ex.preset_grp_cmp, bytes.fromhex("5b2b28bf4623"),
                _bw(ex.preset_grp_cmp, extra_info["inj_pg_chk"], 1),
                "预设加载 preset_unpack_group 放行 1/%s & %s（修复读取预设回退 1/128）" % (mp_str, od_tag),
            ))
        if ex.preset_multi_cmp and "inj_pm_chk" in extra_info:
            regions.append((
                ex.preset_multi_cmp, bytes.fromhex("5b2b28bf4623"),
                _bw(ex.preset_multi_cmp, extra_info["inj_pm_chk"], 1),
                "预设加载 preset_unpack_multi 放行至 1/%s" % mp_str,
            ))
        if ex.unpack_syscfg_cmp:
            span = max_pwr - 0x46
            regions.append((
                ex.unpack_syscfg_cmp, bytes.fromhex("142a"), bytes([span, 0x2A]),
                "开机 unpack_syscfg Min.Power 范围 0x14 -> 0x%02X（修复重启 Min.Power 回退 1/128）" % span,
            ))
        if ex.preset_syscfg_cmp:
            span = max_pwr - 0x46
            regions.append((
                ex.preset_syscfg_cmp, bytes.fromhex("142a"), bytes([span, 0x2A]),
                "预设加载 preset_unpack_syscfg Min.Power 范围 0x14 -> 0x%02X" % span,
            ))
        if ex.unpack_multi_cmp:
            regions.append((
                ex.unpack_multi_cmp + 2, bytes([0x5B]), bytes([max_pwr + 1]),
                "开机 unpack_settings Multi 功率上限 0x5B -> 0x%02X(1/%s)" % (max_pwr + 1, mp_str),
            ))
        if ex.gl_pwr_fn and "inj_gl_pwr" in extra_info:
            site = _list_bar_site(ex, orig_image, base)
            regions.append((
                site, bytes.fromhex("aaeb0606"), _bw(site, extra_info["inj_gl_bar"]),
                "四组列表功率条与单组视图使用相同的满功率和最低功率边界",
            ))
            regions.append((
                ex.gl_pwr_fn + 0x08, bytes.fromhex("00f5cc60"),
                _bw(ex.gl_pwr_fn + 0x08, extra_info["inj_gl_pwr"]),
                "主屏 4 行列表 GroupListItem 功率格式化支持 1/1024..1/8192(+0.x)、-0.1..-3.0 与 %s" % od_tag,
            ))
    return regions


# ---- x3pro_led_prog 无冲突叠加/还原/偏移计算（只读复用 keypatch/x3pro_led_prog.py）----
def detect_led_prog(patched: bytes, base: int = 0x08020000) -> bool:
    """自动检测镜像中是否已叠加 x3pro_led_prog 引擎（0x081D0000 非 0xFF）。"""
    off = _led_prog.INJ_BASE - base
    if off + 4 > len(patched):
        return False
    return bytes(patched[off:off + 4]) != b"\xff\xff\xff\xff"


def overlay_led_prog(patched: bytes, ver_id: str, log: list[dict],
                     kp_regions: list[tuple[int, bytes, bytes, str]],
                     base: int = 0x08020000) -> bytes:
    """在 keypatch 完成后无冲突叠加 x3pro_led_prog 四合一引擎，并严格断言 0 字节重叠。"""
    lspec = _led_prog.SPECS[ver_id]
    lplan, _lsyms = _led_prog.build_patch_plan(lspec)
    # 防碰撞硬断言：keypatch 与 led_prog 补丁字节集 100% 零重叠
    kp_bytes: set[int] = set()
    for addr, _b, after, _d in kp_regions:
        for i in range(len(after)):
            kp_bytes.add(addr + i)
    for va, _orig, after, desc in lplan:
        for i in range(len(after)):
            if (va + i) in kp_bytes:
                raise RuntimeError("地址碰撞：keypatch 与 x3pro_led_prog 在 0x%08X 重叠（%s）" % (va + i, desc))
    out, meta = _led_prog.apply_led_prog(patched, ver_id)
    if len(out) != len(patched):
        raise RuntimeError("x3pro_led_prog 叠加改变了镜像长度 (%d -> %d)" % (len(patched), len(out)))
    for entry in meta["patch_log"]:
        log.append({
            "addr": entry["va"],
            "offset": entry["offset"],
            "before": entry["before"],
            "after": entry["after"],
            "desc": "[led_prog] " + entry["desc"],
        })
    return out


def unpatch_led_prog(patched: bytes, ver_id: str, base: int = 0x08020000) -> bytes:
    """还原 x3pro_led_prog 的所有补丁点与 0x081D0000 注入区（用于严格 SHA256 与精确差异校验）。"""
    lspec = _led_prog.SPECS[ver_id]
    lplan, _lsyms = _led_prog.build_patch_plan(lspec)
    buf = bytearray(patched)
    for va, orig, _after, _desc in lplan:
        o = va - base
        buf[o:o + len(orig)] = orig
    return bytes(buf)


def expected_led_prog_offsets(ver_id: str, base: int = 0x08020000) -> set[int]:
    """返回 x3pro_led_prog 产生差异的全部文件偏移集合。"""
    lspec = _led_prog.SPECS[ver_id]
    lplan, _lsyms = _led_prog.build_patch_plan(lspec)
    offs: set[int] = set()
    for va, orig, after, _desc in lplan:
        o = va - base
        for i, (b, a) in enumerate(zip(orig, after)):
            if b != a:
                offs.add(o + i)
    return offs


def build_led_mgr_strings(str_patches: tuple[tuple[int, str, str], ...],
                          menu_cn_addr: int, menu_cn_orig: bytes, menu_cn_after: bytes,
                          menu_en_addr: int, menu_en_orig: bytes, menu_en_after: bytes) -> list[tuple[int, bytes, bytes, str]]:
    """生成常亮灯管理 UI 文本原位替换列表（严格校验槽位长度，零越界）。"""
    out: list[tuple[int, bytes, bytes, str]] = [
        (menu_cn_addr, menu_cn_orig, menu_cn_after,
         "设置菜单中文末项 '闪光灯模式' -> '常亮灯管理'"),
        (menu_en_addr, menu_en_orig, menu_en_after,
         "设置菜单英文末项 'FlashLight Mode' -> 'LED Lamp Mgr'"),
    ]
    for addr, old_s, new_s in str_patches:
        before = (old_s + "\x00").encode("utf-16-le")
        raw_after = (new_s + "\x00").encode("utf-16-le")
        if len(raw_after) > len(before):
            raise ValueError("UTF-16LE 槽位溢出 @0x%08X: %r (%dB) > %r (%dB)"
                             % (addr, new_s, len(raw_after), old_s, len(before)))
        after = raw_after + b"\x00" * (len(before) - len(raw_after))
        out.append((addr, before, after, "FlashMode 文本 %r -> %r" % (old_s, new_s)))
    return out


# ===========================================================================
# 注入代码生成（含独立 KEY Mode 第 15 项 + 三层抗重放 SPECK-64/128 + Font 补全 + 1/1024 动态缩放）
# ===========================================================================
def build_injection(spec: X3ProSpec, key: int, touch_ui: bool = True,
                    led_mgr: bool = True, base_image: bytes | None = None,
                    anti_replay: bool = True, tx_id: int = 0,
                    min_power: str = "1024",
                    overdrive_level: str = "1.1",
                    native_ttl: bool = False) -> tuple[bytes, dict]:
    """生成 spec.inj_base 起的完整注入区代码、Font 扩展数据与符号布局。"""
    tx_id = int(tx_id) & 0x03
    ex = spec.extras
    eff_ar = bool(anti_replay and ex is not None and ex.freq_f2_tbl)
    eff_ded_ui = bool(touch_ui and ex is not None and ex.sv_ctor_tail)
    eff_pdm_preset = bool(ex is not None and ex.pdm_ctor_tail)
    nttl_spec = _native_ttl.get_spec(spec.device_id) if native_ttl else None
    eff_nttl = bool(native_ttl and nttl_spec is not None and nttl_spec.hs_spec is not None)
    eff_nttl_ui = bool(eff_nttl and eff_ded_ui)
    nttl_main_layout = _native_ttl.get_main_layout(spec.device_id) if eff_nttl else None
    flag_ram = (DEDICATED_KEY_ON_RAM if eff_ded_ui else spec.key_on_flag_ram) if touch_ui else spec.pa6_key_on_flag_ram
    a = _Asm(spec.inj_base)

    def _emit_addr(reg: int, addr: int) -> None:
        a.movw(reg, addr & 0xFFFF)
        a.movt(reg, (addr >> 16) & 0xFFFF)

    def _align4() -> None:
        while len(a.buf) % 4:
            a.emit(b"\xff")

    # 0) 4B 抗重放标识头（供 verify(options=None) 零歧义自动识别 anti_replay 与 tx_id）
    a.emit(b"AR\x01" + bytes([tx_id]) if eff_ar else b"AR\x00\x00")

    # 0b) 常量与只读数据区（前置 4B 对齐，后续直接 movw/movt 零前向引用）
    ar_k128_va = 0
    speck_va = 0
    if eff_ar:
        _align4()
        ar_k128_va = a.here()
        a.emit(struct.pack("<4I", *antireplay.derive_master_key_128(key)))
        speck_va = a.here()
        a.emit(antireplay.emit_speck64_128_thumb1())
        _align4()

    str_menu_key_cn = str_menu_key_en = 0
    str_key_on = str_key_off = 0
    str_ar_cn_off = str_ar_cn_on = str_ar_en_off = str_ar_en_on = 0
    str_menu_ttl_cn = str_menu_ttl_en = 0
    str_ttl_stock_cn = str_ttl_native_cn = str_ttl_stock_en = str_ttl_native_en = 0
    if touch_ui:
        _align4()
        str_menu_key_cn = a.here()
        a.emit("锁频模式\x00".encode("utf-8"))
        _align4()
        str_menu_key_en = a.here()
        a.emit(b"KEY Mode\x00")
        _align4()
        a.label("str_key_on")
        str_key_on = a.here()
        a.emit("KEY ON\x00".encode("utf-16le"))
        _align4()
        a.label("str_key_off")
        str_key_off = a.here()
        a.emit("KEY OFF\x00".encode("utf-16le"))
        if eff_ar:
            _align4()
            str_ar_cn_off = a.here()
            a.emit("抗重放:关\x00".encode("utf-16le"))
            _align4()
            str_ar_cn_on = a.here()
            a.emit("抗重放:开\x00".encode("utf-16le"))
            _align4()
            str_ar_en_off = a.here()
            a.emit("Anti-Replay: OFF\x00".encode("utf-16le"))
            _align4()
            str_ar_en_on = a.here()
            a.emit("Anti-Replay: ON\x00".encode("utf-16le"))
        if eff_nttl_ui and nttl_spec is not None:
            _align4()
            str_menu_ttl_cn = a.here()
            a.emit((nttl_spec.menu_cn + "\x00").encode("utf-8"))
            _align4()
            str_menu_ttl_en = a.here()
            a.emit((nttl_spec.menu_en + "\x00").encode("ascii"))
            _align4()
            str_ttl_stock_cn = a.here()
            a.emit((nttl_spec.stock_cn + "\x00").encode("utf-16le"))
            _align4()
            str_ttl_native_cn = a.here()
            a.emit((nttl_spec.native_cn + "\x00").encode("utf-16le"))
            _align4()
            str_ttl_stock_en = a.here()
            a.emit((nttl_spec.stock_en + "\x00").encode("utf-16le"))
            _align4()
            str_ttl_native_en = a.here()
            a.emit((nttl_spec.native_en + "\x00").encode("utf-16le"))
        _align4()

    str_pdm_preset_cn = str_pdm_preset_en = 0
    if eff_pdm_preset:
        _align4()
        str_pdm_preset_cn = a.here()
        a.emit("预设\x00".encode("utf-8"))
        _align4()
        str_pdm_preset_en = a.here()
        a.emit(b"Preset\x00")
        _align4()

    # 1) 同步字函数分流（CH + ID 双区分：KEY_ON != 0 时 SYNC = KEY ^ (ID & 0x7F)）
    a.label("inj_sync")
    if eff_ar:
        _emit_addr(3, AR_PHY_CACHE_RAM)
        a.movs(2, 0)
        a.str_imm(2, 3, 0)               # 同步字重写/初始化时失效 AR PHY 温缓存
    _emit_addr(3, flag_ram)
    a.ldrb(3, 3)
    a.cmp_imm(3, 0)
    a.beq("sync_orig")
    a.movs(2, 1)
    a.movw(4, key & 0xFFFF)
    a.and_imm(3, 0, 0x7F)
    a.eors(4, 3)
    a.b_w(spec.sync_cont)
    a.label("sync_orig")
    a.movs(2, 1)
    a.mov(3, 0)
    a.emit(spec.sync_orig_10)        # movw r4,#0xC368; add r3,r2; udiv r4,r4,r3
    a.b_w(spec.sync_cont)

    # 2) TX4 / TX2 入口包装（KEY_ON + 抗重放=ON -> 12B SPECK 纯单发；KEY_ON + 抗重放=OFF -> KEY^ID+ORD 双发）
    def _tx_wrapper(label: str, t_key: str, t_ord: str, is_tx4: bool) -> None:
        a.label(label)
        a.push(0x10, lr=True)        # push {r4, lr}
        _emit_addr(3, flag_ram)
        a.ldrb(3, 3)
        a.cmp_imm(3, 0)
        a.beq(label + "_single")
        if eff_ar:
            _emit_addr(3, AR_ON_FLAG_RAM)
            a.ldrb(3, 3)
            a.cmp_imm(3, 0)
            a.beq(label + "_norm_key")
            _emit_addr(1, spec.tx_buf)
            if is_tx4:
                a.ldr_imm(0, 1, 0)
            else:
                a.ldrh(0, 1, 0)
            a.bl("ar_send_frame")
            a.pop(0x10, pc=True)
            a.label(label + "_norm_key")
        a.bl(t_key)
        if spec.dual_send:
            a.bl(t_ord)
            a.bl("set_key")          # 恢复 KEY ^ ID，队列/中断路径仍走 KEY ^ ID
        a.pop(0x10, pc=True)
        a.label(label + "_single")
        a.bl(t_ord)
        a.pop(0x10, pc=True)

    _tx_wrapper("inj_tx4", "tramp4_key", "tramp4_ord", True)
    _tx_wrapper("inj_tx2", "tramp2_key", "tramp2_ord", False)

    # 2b) RF_PUMP 队列发送分流（所有 LED 常亮灯 / HYBRID 队列帧）
    # KEY_ON!=0 & AR_ON!=0 -> 同步发 12B SPECK 帧（严格纯单发，零双发，零原版帧泄露）并直接推进 tail！
    a.label("inj_pump_c0")
    _emit_addr(3, flag_ram)
    a.ldrb(0, 3)
    a.cmp_imm(0, 0)
    a.beq("pump_c0_ord_clr")
    if eff_ar:
        _emit_addr(3, AR_ON_FLAG_RAM)
        a.ldrb(0, 3)
        a.cmp_imm(0, 0)
        a.beq("pump_c0_no_ar")
        _emit_addr(3, spec.rf_dual_ram)
        a.movs(0, 0)
        a.strb(0, 3)
        a.ldrb(1, 4, 0)              # r1 = tail
        a.lsls_imm(1, 1, 2)          # r1 = tail * 4
        _emit_addr(2, spec.rf_fifo)
        a.ldr_reg(0, 2, 1)           # r0 = u32 RF_FIFO[tail]
        a.bl("ar_send_frame")        # 12B SPECK-64/128 纯单发 + 恢复 CC2500 + 清 BUSY
        a.ldrb(2, 4, 0)              # 推进 tail (0..0x95 回卷)
        a.movs(3, 0)
        a.cmp_imm(2, 0x94)
        a.bhi("pump_c0_ar_wrap")
        a.adds_imm3(2, 2, 1)
        a.uxtb(3, 2)
        a.label("pump_c0_ar_wrap")
        a.strb(3, 4, 0)              # *(&tail) = next_tail
        a.movs(2, 0)
        a.strb(2, 5, 0)              # state = 0
        a.b_w(spec.rf_pump_epi)
    a.label("pump_c0_no_ar")
    if eff_ar:
        a.bl("ar_ensure_stock_phy")
    _emit_addr(3, spec.rf_dual_ram)
    a.ldrb(0, 3)
    a.cmp_imm(0, 0)
    a.bne("pump_c0_ord")
    a.bl("set_key")
    a.b_w("pump_c0_ret")
    a.label("pump_c0_ord_clr")
    _emit_addr(3, spec.rf_dual_ram)
    a.movs(0, 0)
    a.strb(0, 3)
    a.label("pump_c0_ord")
    if eff_ar:
        a.bl("ar_ensure_stock_phy")
    a.bl("set_ord")
    a.label("pump_c0_ret")
    a.emit(spec.rf_pump_c0_orig)      # cpsid i; movs r2, #1
    a.b_w(spec.rf_pump_c0 + 4)

    # case 3（等待计数完成，准备推进 tail）
    a.label("inj_pump_c3")
    _emit_addr(3, spec.rf_dual_ram)
    a.ldrb(1, 3)
    a.cmp_imm(1, 0)
    a.bne("pump_c3_pass2_done")
    _emit_addr(1, flag_ram)
    a.ldrb(1, 1)
    a.cmp_imm(1, 0)
    a.beq("pump_c3_advance")
    if spec.dual_send:
        a.movs(1, 1)
        a.strb(1, 3)
        a.movs(1, 0)
        a.strb(1, 0)                 # cnt3 = 0
        a.strb(1, 5)                 # state = 0（保留 tail 重发一次）
        a.b_w(spec.rf_pump_epi)
    a.label("pump_c3_pass2_done")
    a.movs(1, 0)
    a.strb(1, 3)                     # rf_dual_ram = 0
    _emit_addr(1, flag_ram)
    a.ldrb(1, 1)
    a.cmp_imm(1, 0)
    a.beq("pump_c3_advance")
    a.push(0x05)                     # push {r0, r2}（保持 8B 栈对齐）
    a.bl("set_key")
    a.pop(0x05)                      # pop {r0, r2}
    a.label("pump_c3_advance")
    a.movs(3, 0)                     # 原版期望尾指针回卷时 r3=0
    a.emit(spec.rf_pump_c3_orig)     # cmp r2,#0x94; itt ls; addls r2,#1; uxtbls r3,r2
    a.b_w(spec.rf_pump_c3 + 8)

    # 3) 按键扫描长按 PA6 开关（翻转 flag_ram，独立持久化模式下同时置 FORCE_SAVE=1）
    a.label("inj_btn")
    a.push(0x10, lr=True)            # push {r4, lr}
    _emit_addr(0, spec.btn_gpio)
    a.movs(1, spec.btn_mask)
    a.bl(spec.gpio_read)
    a.cmp_imm(0, 0)
    a.bne("btn_released")
    # 按下态
    _emit_addr(1, spec.btn_latch_ram)
    a.ldrb(2, 1)
    a.cmp_imm(2, 0)
    a.bne("btn_scan")                # 本次按住已触发过
    _emit_addr(2, spec.btn_cnt_ram)
    a.ldrh(3, 2)
    a.adds_imm3(3, 3, 1)
    a.strh(3, 2)
    a.cmp_imm(3, spec.btn_ticks)
    a.bne("btn_scan")
    # 到达阈值：0 -> 1 或 非0 -> 0 + 置 latch + 持久化 + 射频反馈
    _emit_addr(3, flag_ram)
    a.ldrb(0, 3)
    a.movs(2, spec.key_off_val)
    a.cmp_imm(0, 0)
    a.bne("btn_write_flag")
    a.movs(2, spec.key_on_val)
    a.label("btn_write_flag")
    a.strb(2, 3)
    a.mov(0, 2)
    if eff_ded_ui:
        _emit_addr(1, FORCE_SAVE_RAM)
        a.movs(2, 1)
        a.strb(2, 1)
    _emit_addr(1, spec.btn_latch_ram)
    a.movs(2, 1)
    a.strb(2, 1)
    a.bl("btn_toggle_rf")
    a.b_w("btn_scan")
    # 松开态：清计数与 latch
    a.label("btn_released")
    _emit_addr(1, spec.btn_cnt_ram)
    a.movs(2, 0)
    a.strh(2, 1)
    _emit_addr(1, spec.btn_latch_ram)
    a.strb(2, 1)
    a.label("btn_scan")
    a.bl("tramp_btn")
    a.pop(0x10, pc=True)

    # 3b) 开关切换后的射频反馈（r0 = 新 KEY_ON）
    a.label("btn_toggle_rf")
    a.push(0x30, lr=True)            # push {r4, r5, lr}
    a.mov(4, 0)                      # r4 = new KEY_ON
    _emit_addr(3, spec.busy_flag)
    a.ldrb(2, 3)
    a.cmp_imm(2, 0)
    a.bne("btn_rf_done")             # 射频正忙：安全跳过
    a.cmp_imm(4, 0)
    a.beq("btn_rf_off")
    if eff_ar:
        _emit_addr(3, AR_ON_FLAG_RAM)
        a.ldrb(2, 3)
        a.cmp_imm(2, 0)
        a.beq("btn_rf_on_norm")
        a.movw(0, 0x00D5 | ((spec.beep_cmd & 0xFF) << 8))
        a.bl("ar_send_frame")
        a.b_w("btn_rf_done")
        a.label("btn_rf_on_norm")
    # 开启：保存 TX_BUF -> 写 [D5 00] -> 经单发蹦床发 KEY^ID 提示帧 -> 恢复 TX_BUF
    _emit_addr(3, spec.tx_buf)
    a.ldrh(5, 3, 0)
    a.movw(0, 0x00D5 | ((spec.beep_cmd & 0xFF) << 8))
    a.strh(0, 3, 0)
    a.bl("tramp2_key")
    _emit_addr(3, spec.tx_buf)
    a.strh(5, 3, 0)
    a.b_w("btn_rf_done")
    # 关闭：静默立即切回普通 SYNC（若先前处于 AR 温缓存态则恢复原版 CC2500 PHY）
    a.label("btn_rf_off")
    a.bl(spec.radio_wake)
    if eff_ar:
        a.bl("ar_ensure_stock_phy")
    a.bl("set_ord")
    _emit_addr(3, spec.busy_flag)
    a.movs(0, 0)
    a.strb(0, 3)
    a.label("btn_rf_done")
    a.pop(0x30, pc=True)

    # B6 writes 0x28 *before* calling the preloader. A nonzero byte tells
    # EXTI to strobe the FIFO instead of going through TX2. That would
    # skip the second KEY transmission or strobe an empty FIFO under AR.
    if ex and ex.prearm_fn:
        shoe = _native_ttl.get_spec(spec.device_id)
        if shoe is None or shoe.hotshoe_prearm_fn != ex.prearm_fn:
            raise ValueError(f"{spec.device_id}: missing HSS prearm layout")
        a.label("inj_prearm_guard")
        _emit_addr(3, flag_ram)
        a.ldrb(2, 3, 0)
        a.cmp_imm(2, 0)
        a.beq("pre_orig")
        _emit_addr(3, shoe.prearm_flag_ram)
        a.movs(2, 0)
        a.strb(2, 3, 0)
        a.bx_lr()
        a.label("pre_orig")
        a.push(0x30, lr=True)
        if eff_ar:
            a.sub_sp(4)              # preserve 8-byte alignment across BL
            a.bl("ar_ensure_stock_phy")
            a.add_sp(4)
        a.movs(4, 1)
        a.b_w(ex.prearm_fn + 4)

    # 3c) 三层抗重放 12B SPECK-64/128 发送核心 ar_send_frame(r0 = u32 payload4)
    if eff_ar:
        # 辅助 1：单字节写 CC2500 寄存器 ar_wreg1(r0=reg, r1=val)
        a.label("ar_wreg1")
        a.push(0x10, lr=True)        # push {r4, lr}
        a.sub_sp(8)
        a.mov_sp(2)
        a.strb(1, 2, 0)
        a.mov(1, 2)
        a.movs(2, 1)
        a.bl(spec.write_reg)
        a.add_sp(8)
        a.pop(0x10, pc=True)

        # 辅助 2：写 24-bit FREQ2/FREQ1/FREQ0 ar_set_freq(r0=freq24)
        a.label("ar_set_freq")
        a.push(0x10, lr=True)        # push {r4, lr}
        a.mov(4, 0)
        a.movs(0, 0x0D)
        a.lsrs_imm(1, 4, 16)
        a.uxtb(1, 1)
        a.bl("ar_wreg1")
        a.movs(0, 0x0E)
        a.lsrs_imm(1, 4, 8)
        a.uxtb(1, 1)
        a.bl("ar_wreg1")
        a.movs(0, 0x0F)
        a.uxtb(1, 4)
        a.bl("ar_wreg1")
        a.pop(0x10, pc=True)

        # 辅助 3：退出 AR 模式前懒恢复原版 CC2500 PHY（热路径 AR_PHY_CACHE_RAM==0 仅 4 条指令直返，零开销）
        ar_delay_fn = ex.delay_us_tim or spec.delay_us
        a.label("ar_ensure_stock_phy")
        _emit_addr(3, AR_PHY_CACHE_RAM)
        a.ldr_imm(2, 3, 0)
        a.cmp_imm(2, 0)
        a.bne("ar_rst_do")
        a.bx_lr()
        a.label("ar_rst_do")
        a.push(0x30, lr=True)        # push {r4, r5, lr} -> wait 12B, push {r4, r5, r6, lr} for 8B align
        a.sub_sp(4)
        a.movs(2, 0)
        a.str_imm(2, 3, 0)               # 清 AR_PHY_CACHE_RAM = 0
        a.movs(0, 0x36)              # SIDLE
        a.bl(spec.strobe)
        a.movs(0, 0x08)
        a.movs(1, 0x00)
        a.bl("ar_wreg1")             # PKTCTRL0 = 0x00
        a.movs(0, 0x06)
        a.movs(1, 4)
        a.bl("ar_wreg1")             # PKTLEN = 4
        _emit_addr(3, spec.settings)
        a.ldrb(5, 3, 0)
        a.and_imm(5, 5, 0x1F)
        _emit_addr(1, ex.freq_f2_tbl)
        a.ldrb_reg(4, 1, 5)
        a.lsls_imm(4, 4, 16)
        _emit_addr(1, ex.freq_f1_tbl)
        a.ldrb_reg(2, 1, 5)
        a.lsls_imm(2, 2, 8)
        a.orrs(4, 2)
        _emit_addr(1, ex.freq_f0_tbl)
        a.ldrb_reg(2, 1, 5)
        a.orrs(4, 2)
        a.mov(0, 4)
        a.bl("ar_set_freq")          # 恢复原版 FREQ2/1/0
        a.movs(0, 0x33)              # SCAL
        a.bl(spec.strobe)
        a.movw(0, 700)
        a.bl(ar_delay_fn)
        a.movs(0, 0x36)              # SIDLE
        a.bl(spec.strobe)
        a.add_sp(4)
        a.pop(0x30, pc=True)

        # 辅助 4：set_channel 入口钩子（切信道/重初始化时失效 AR_PHY_CACHE_RAM）
        if ex.set_ch_fn:
            a.label("inj_set_ch")
            a.push(0x10, lr=True)    # 原 push {r4, lr}
            a.mov(4, 0)              # 原 mov r4, r0
            _emit_addr(3, AR_PHY_CACHE_RAM)
            a.movs(2, 0)
            a.str_imm(2, 3, 0)
            a.b_w(ex.set_ch_fn + 4)

        # 主函数：ar_send_frame(r0 = u32 payload4_le) —— 温缓存零 SCAL 极速发射（支持 1/250s 全速同步）
        freq_delta_u24 = antireplay.derive_cc2500_freq_delta(key) & 0xFFFFFF
        a.label("ar_send_frame")
        a.push(0xF8, lr=True)        # push {r3, r4, r5, r6, r7, lr} (24B, 8B 对齐)
        a.sub_sp(32)                 # [sp+0..11]=frame12, [sp+12..19]=xy, [sp+24]=ch_idx, [sp+28]=rf_id
        a.mov(4, 0)                  # r4 = payload4
        _emit_addr(3, spec.settings)
        a.ldrb(0, 3, 0)              # SETTINGS[0] = ch_idx (0..31)
        a.and_imm(0, 0, 0x1F)
        a.str_sp(0, 24)
        a.ldrb(6, 3, spec.id_off)    # r6 = rf_id (0..99)
        a.and_imm(6, 6, 0x7F)
        a.str_sp(6, 28)

        # 取并推进 (EPOCH, SEQ) -> ctr24 (r5)
        _emit_addr(1, AR_EPOCH_RAM)
        a.ldrh(2, 1, 0)              # r2 = epoch (u16)
        a.cmp_imm(2, 0)
        a.beq("ar_ep_init")
        a.movw(3, 0xFFFF)
        a.cmp_reg(2, 3)
        a.bne("ar_ep_ok")
        a.label("ar_ep_init")
        a.movs(2, 1)
        a.strh(2, 1, 0)
        a.label("ar_ep_ok")
        _emit_addr(3, AR_SEQ_RAM)
        a.ldrb(0, 3, 0)
        a.and_imm(0, 0, 0x3F)        # r0 = seq (0..63)
        a.lsls_imm(5, 2, 6)
        a.orrs(5, 0)                 # r5 = (epoch << 6) | seq
        # 精确 24-bit 掩码: (r5 << 8) >> 8
        a.lsls_imm(5, 5, 8)
        a.lsrs_imm(5, 5, 8)          # r5 = ctr24 (0..0xFFFFFF)
        # 递增 seq，每 64 次进位 epoch 并置 FORCE_SAVE=1
        a.adds_imm3(0, 0, 1)
        a.cmp_imm(0, 64)
        a.bcc("ar_seq_store")
        a.movs(0, 0)
        a.adds_imm3(2, 2, 1)
        a.uxth(2, 2)
        a.cmp_imm(2, 0)
        a.bne("ar_ep_save")
        a.movs(2, 1)
        a.label("ar_ep_save")
        a.strh(2, 1, 0)
        _emit_addr(1, FORCE_SAVE_RAM)
        a.movs(2, 1)
        a.strb(2, 1, 0)
        a.label("ar_seq_store")
        a.strb(0, 3, 0)

        # frame[4..7] = ctr24 | (tx_id << 24)
        a.mov(0, 5)
        if tx_id:
            a.movs(1, tx_id)
            a.lsls_imm(1, 1, 24)
            a.orrs(0, 1)
        a.str_sp(0, 4)

        # x1 = (ctr24 << 8) | meta -> r7 & [sp+12]
        a.lsls_imm(7, 5, 8)
        if tx_id:
            a.movs(1, tx_id)
            a.orrs(7, 1)
        a.str_sp(7, 12)

        # y1 = ((ch_idx + 1) << 24) | (rf_id << 16) | 0xA55A -> [sp+16]
        a.ldr_sp(0, 24)
        a.adds_imm3(0, 0, 1)
        a.lsls_imm(0, 0, 24)
        a.lsls_imm(1, 6, 16)
        a.orrs(0, 1)
        a.movw(1, 0xA55A)
        a.orrs(0, 1)
        a.str_sp(0, 16)

        # Block 1: (ks_hi, ks_lo) = SPECK64_128(x1, y1, k128)
        a.add_sp_imm(0, 12)
        _emit_addr(1, ar_k128_va)
        a.bl(speck_va)
        a.ldr_sp(2, 12)              # r2 = ks_hi
        a.ldr_sp(3, 16)              # r3 = ks_lo
        a.eors(4, 3)                 # r4 = c_word = payload4 ^ ks_lo
        a.str_sp(4, 0)               # frame[0..3] = c_word

        # Block 2 (32-bit CBC-MAC): x2 = ks_hi ^ c_word, y2 = ks_lo ^ x1
        a.eors(2, 4)
        a.str_sp(2, 12)
        a.eors(3, 7)
        a.str_sp(3, 16)
        a.add_sp_imm(0, 12)
        _emit_addr(1, ar_k128_va)
        a.bl(speck_va)
        a.ldr_sp(2, 12)              # tag_hi
        a.ldr_sp(3, 16)              # tag_lo
        a.eors(2, 3)                 # tag = tag_lo ^ tag_hi
        a.str_sp(2, 8)               # frame[8..11] = TAG

        # 三层物理反制 CC2500 温缓存发射序列：
        #   - 冷路径（首次/换信道/换 ID/切回 AR）：写 SYNC=KEY^ID + 偏移 FREQ + WHITE_DATA=1 + PKTLEN=12 + SCAL(700us) 并登记缓存；
        #   - 热路径（后续全部连拍与快门引闪帧）：CC2500 已锁定校准在 AR 频点与 12B 白化态，直接跳过 SCAL/写频点，
        #     ~40us 即起跳 STX，且发完不回刷原版 SCAL（退出 AR 时由 ar_ensure_stock_phy 懒还原），消除 1/125s~1/250s 同步延迟！
        a.bl(spec.radio_wake)
        a.ldr_sp(5, 24)              # r5 = ch_idx (0..31)
        a.ldr_sp(6, 28)              # r6 = rf_id (0..127)
        a.lsls_imm(4, 5, 16)
        a.lsls_imm(1, 6, 8)
        a.orrs(4, 1)
        a.movs(1, 0xA5)
        a.orrs(4, 1)                 # r4 = want_cache = (ch<<16)|(id<<8)|0xA5
        _emit_addr(3, AR_PHY_CACHE_RAM)
        a.ldr_imm(0, 3, 0)
        a.cmp_reg(0, 4)
        a.beq("ar_phy_warm")

        # 冷路径：计算偏移后频点并校准一次 CC2500
        _emit_addr(1, ex.freq_f2_tbl)
        a.ldrb_reg(6, 1, 5)
        a.lsls_imm(6, 6, 16)
        _emit_addr(1, ex.freq_f1_tbl)
        a.ldrb_reg(2, 1, 5)
        a.lsls_imm(2, 2, 8)
        a.orrs(6, 2)
        _emit_addr(1, ex.freq_f0_tbl)
        a.ldrb_reg(2, 1, 5)
        a.orrs(6, 2)                 # r6 = factory freq24
        _emit_addr(7, freq_delta_u24)
        a.add_reg(7, 6, 7)           # r7 = (freq24 + delta)
        a.bl("set_key")
        a.movs(0, 0x36)              # SIDLE
        a.bl(spec.strobe)
        a.mov(0, 7)
        a.bl("ar_set_freq")          # 写入偏移后 FREQ2/1/0
        a.movs(0, 0x08)
        a.movs(1, antireplay.CC2500_WHITE_DATA_BIT)
        a.bl("ar_wreg1")             # PKTCTRL0 = 0x40 (WHITE_DATA=1)
        a.movs(0, 0x06)
        a.movs(1, antireplay.SECURE_PKTLEN)
        a.bl("ar_wreg1")             # PKTLEN = 12 (640us > 403.2us esp-sdr 上限)
        a.movs(0, 0x33)              # SCAL
        a.bl(spec.strobe)
        a.movw(0, 700)
        a.bl(ar_delay_fn)
        _emit_addr(3, AR_PHY_CACHE_RAM)
        a.str_imm(4, 3, 0)               # 登记温缓存签名，后续所有帧零 SCAL 发射！

        a.label("ar_phy_warm")
        _emit_addr(0, TX_RF_SW_GPIO)
        a.movs(1, 1)
        a.movs(2, 1)
        a.bl(spec.gpio_write)
        _emit_addr(0, TX_RF_SW_GPIO)
        a.movs(1, 2)
        a.movs(2, 0)
        a.bl(spec.gpio_write)
        a.movs(0, 0x7F)
        a.mov_sp(1)
        a.movs(2, antireplay.SECURE_PKTLEN)
        a.bl(spec.write_reg)         # TXFIFO 12B burst
        a.movs(0, 0x35)              # STX
        a.bl(spec.strobe)
        a.movw(0, 900)
        a.bl(ar_delay_fn)            # 精确 900us（完整覆盖 640~768us 12B 空口 + ~80us 起振）
        a.movs(0, 0x3B)              # SFTX
        a.bl(spec.strobe)
        a.movs(0, 0x36)              # SIDLE
        a.bl(spec.strobe)
        _emit_addr(0, TX_RF_SW_GPIO)
        a.movs(1, 1)
        a.movs(2, 0)
        a.bl(spec.gpio_write)
        _emit_addr(0, TX_RF_SW_GPIO)
        a.movs(1, 2)
        a.movs(2, 0)
        a.bl(spec.gpio_write)
        _emit_addr(1, spec.busy_flag)
        a.movs(0, 0)
        a.strb(0, 1, 0)
        a.add_sp(32)
        a.pop(0xF8, pc=True)

    # 3d) 独立第 15 项设置入口（锁频模式 / KEY Mode）+ 双模 SetView_DistanceView + 开机持久化清洗
    if eff_ded_ui:
        # 辅助：按字拷贝 memcpy_w(r0=dst, r1=src, r2=n_words)
        a.label("ui_memcpy_w")
        a.push(0x10)                 # push {r4}
        a.label("ui_mc_lp")
        a.cmp_imm(2, 0)
        a.beq("ui_mc_end")
        a.subs_imm3(2, 2, 1)
        a.lsls_imm(3, 2, 2)
        a.ldr_reg(4, 1, 3)
        a.str_reg(4, 0, 3)
        a.b_w("ui_mc_lp")
        a.label("ui_mc_end")
        a.pop(0x10)
        a.bx_lr()

        # 开机 unpack_settings 钩子：清洗擦除态 0xFF、清 AR_SEQ、开机推进 Epoch、初始化主屏 tick 缓存
        a.label("inj_unpack_sanitize")
        a.emit(ex.unpack_orig[:2])   # 原 push {r3,r4,r5,lr} 或 push {r4,r5,r6,lr}
        _emit_addr(1, DEDICATED_KEY_ON_RAM)
        a.ldrb(0, 1, 0)
        a.cmp_imm(0, 1)
        a.bls("upk_key_ok")
        a.movs(0, 0)
        a.strb(0, 1, 0)
        a.label("upk_key_ok")
        if eff_ar:
            _emit_addr(1, AR_ON_FLAG_RAM)
            a.ldrb(0, 1, 0)
            a.cmp_imm(0, 1)
            a.bls("upk_ar_ok")
            a.movs(0, 0)
            a.strb(0, 1, 0)
            a.label("upk_ar_ok")
            _emit_addr(2, AR_SEQ_RAM)
            a.movs(3, 0)
            a.strb(3, 2, 0)
            _emit_addr(2, AR_PHY_CACHE_RAM)
            a.str_imm(3, 2, 0)           # 开机清零 AR PHY 温缓存
            _emit_addr(2, AR_EPOCH_RAM)
            a.ldrh(3, 2, 0)
            a.cmp_imm(3, 0)
            a.beq("upk_ep_one")
            a.movw(1, 0xFFFF)
            a.cmp_reg(3, 1)
            a.beq("upk_ep_one")
            a.adds_imm3(3, 3, 1)
            a.uxth(3, 3)
            a.cmp_imm(3, 0)
            a.bne("upk_ep_store")
            a.label("upk_ep_one")
            a.movs(3, 1)
            a.label("upk_ep_store")
            a.strh(3, 2, 0)
            a.cmp_imm(0, 0)          # r0 仍是清洗后的 AR_ON
            a.beq("upk_ar_nosave")
            _emit_addr(1, FORCE_SAVE_RAM)
            a.movs(3, 1)
            a.strb(3, 1, 0)
            a.label("upk_ar_nosave")
        _emit_addr(1, KEY_TICK_CACHE_RAM)
        a.movs(0, 0xFF)
        a.strb(0, 1, 0)
        if eff_nttl_ui:
            _emit_addr(1, _native_ttl.TTL_PROTO_RAM)
            a.ldrb(0, 1, 0)
            a.cmp_imm(0, 1)
            a.bls("upk_ttl_ok")
            a.movs(0, 0)
            a.strb(0, 1, 0)
            a.label("upk_ttl_ok")
            _emit_addr(1, _native_ttl.TTL_A0_PUSH_REQ_RAM)
            a.movs(0, 0)
            a.strb(0, 1, 0)
        _emit_addr(4, SHADOW_RAM)    # 精确重建被覆盖的 ldr r4, [pc, #0x14C]
        a.b_w(ex.unpack_settings + 4)

        # SetView::ctor 尾部钩子：在 SetView+0x5800 构造独立第 15 项 SetView_Item (x=10, y=1422) 并加入 ScrollableContainer
        a.label("inj_sv_ctor_tail")
        a.str_w_imm12(2, 3, 0x7B0)   # 精确重建原 str.w r2, [r3, #0x7b0]
        a.push(0x60)                 # push {r5, r6} (保持 8B 栈对齐)
        _emit_addr(5, 0x5800)
        a.add_reg(5, 4, 5)           # r5 = SetView + 0x5800
        a.mov(0, 5)
        a.bl(ex.sv_item_ctor)
        # 关键修复：复制 item1 (SetView+0x154) 的 ClickListener<SetView_Item> 虚表，清零 clickAction (+0x3DC)，置 touchable=1 (+0x24)！
        a.ldr_w_imm12(1, 4, 0x154)
        a.str_imm(1, 5, 0)
        a.movs(1, 0)
        a.str_w_imm12(1, 5, 0x3DC)
        a.movs(1, 1)
        a.strb_w_imm12(1, 5, 0x24)
        _emit_addr(1, 0x058E000A)    # x=10, y=1422（与原版 14 项 x=10 精确左对齐）
        a.str_imm(1, 5, 4)
        _emit_addr(1, 0x5750)
        a.add_reg(1, 4, 1)           # 复用 SetView+0x5750 itemClicked 回调
        a.str_w_imm12(1, 5, 0x3D4)
        a.add_w_imm12(0, 4, 0x98)    # ScrollableContainer @ SetView + 0x98
        a.mov(1, 5)
        a.bl(ex.sv_scroll_add)
        if eff_nttl_ui:
            # 构造独立第 16 项 SetView_Item「TTL协议 / TTL Protocol」@ TTL_ITEM_RAM (0x20182400, x=10, y=1522)
            _emit_addr(5, _native_ttl.TTL_ITEM_RAM)
            a.mov(0, 5)
            a.bl(ex.sv_item_ctor)
            a.ldr_w_imm12(1, 4, 0x154)
            a.str_imm(1, 5, 0)
            a.movs(1, 0)
            a.str_imm(1, 5, 0x14)    # parent = NULL
            a.str_imm(1, 5, 0x18)    # nextSibling = NULL
            a.str_w_imm12(1, 5, 0x3DC)
            a.movs(1, 1)
            a.strb_w_imm12(1, 5, 0x24)
            a.strb_w_imm12(1, 5, 0x25)
            _emit_addr(1, 0x05F2000A)  # x=10, y=1522
            a.str_imm(1, 5, 4)
            _emit_addr(1, 0x5750)
            a.add_reg(1, 4, 1)
            a.str_w_imm12(1, 5, 0x3D4)
            a.add_w_imm12(0, 4, 0x98)
            a.mov(1, 5)
            a.bl(ex.sv_scroll_add)
        # 进入设置页时重置主屏 KEY 徽标 tick 缓存为 0xFF，确保返回主屏首帧立即重绘金黄宽框 KEY（绝不出现白色截断 KE）
        _emit_addr(1, KEY_TICK_CACHE_RAM)
        a.movs(2, 0xFF)
        a.strb(2, 1, 0)
        a.mov(0, 4)                  # SetView::ctor 必须返回 this (r0 = r4)
        a.pop(0x60)
        a.pop(0x10, pc=True)

        # SetView::setupScreen 尾部钩子：设置第 15 项图标=2、click_id=17 与中/英文标题（锁频模式 / KEY Mode）
        # 安全校验：核对原版镜像 sv_setup_tail 前 36 B 内是否执行了 `add.w r4, r4, #0x3000` (04f54054，如 X3 Pro S)
        _sv_orig = base_image if base_image is not None else _load_firmware_from_relpath(spec.image)
        _sv_pre = bytes(_sv_orig[_off(spec, ex.sv_setup_tail - 0x24):_off(spec, ex.sv_setup_tail)])
        _has_r4_add3000 = bytes.fromhex("04f54054") in _sv_pre
        _expect_r4_delta = 0x3000 if _has_r4_add3000 else 0
        if ex.sv_setup_r4_delta != _expect_r4_delta:
            raise ValueError(
                "%s sv_setup_r4_delta=0x%X 与原版 SetView::setupScreen 尾部指令不符（应为 0x%X）"
                % (spec.model, ex.sv_setup_r4_delta, _expect_r4_delta)
            )
        a.label("inj_sv_setup_tail")
        if eff_pdm_preset:
            _emit_addr(0, PRESET_FROM_DRAWER_RAM)
            a.movs(1, 0)
            a.strb(1, 0, 0)          # 从设置页进入预设时退出回到设置页
        _emit_addr(6, 0x5800 - ex.sv_setup_r4_delta)
        a.add_reg(6, 4, 6)           # r6 = item (SetView + 0x5800；S 版 r4=SetView+0x3000 故加 0x2800)
        a.mov(0, 6)
        a.movs(1, 2)                 # icon 2 (RF 无线图标)
        a.bl(ex.sv_item_set_icon)
        a.mov(0, 6)
        a.movs(1, 17)                # click_id = 17（超出原版 1..16）
        a.bl(ex.sv_item_set_cid)
        _emit_addr(0, ex.g_sys_cfg + 9)
        a.ldrb(0, 0, 0)              # 0 = 中文, != 0 = 英文
        a.cmp_imm(0, 0)
        a.bne("sv_setup_en")
        # 中文：显示 CN (item+0x1FD=1, +0x1B1=0)，UTF-8 '锁频模式' -> item+0x3AC
        a.movs(1, 0)
        a.strb_w_imm12(1, 6, 0x1B1)
        a.movs(1, 1)
        a.strb_w_imm12(1, 6, 0x1FD)
        _emit_addr(0, str_menu_key_cn)
        a.add_w_imm12(1, 6, 0x3AC)
        a.movs(2, 16)
        a.bl(ex.from_utf8_fn)
        a.b_w("sv_setup_inv")
        a.label("sv_setup_en")
        # 英文：显示 EN (item+0x1B1=1, +0x1FD=0)，ASCII 'KEY Mode' -> item+0x384
        a.movs(1, 0)
        a.strb_w_imm12(1, 6, 0x1FD)
        a.movs(1, 1)
        a.strb_w_imm12(1, 6, 0x1B1)
        a.add_w_imm12(0, 6, 0x384)
        a.movs(1, 20)
        _emit_addr(2, str_menu_key_en)
        a.bl(ex.snprintf_fn)
        a.label("sv_setup_inv")
        a.add_w_imm12(0, 6, 0x18C)
        a.bl(ex.inv_fn)
        a.add_w_imm12(0, 6, 0x1D8)
        a.bl(ex.inv_fn)
        if eff_nttl_ui:
            # 配置独立第 16 项「TTL协议 / TTL Protocol」(icon=1 热靴图标, cid=18)
            _emit_addr(6, _native_ttl.TTL_ITEM_RAM)
            a.mov(0, 6)
            a.movs(1, 1)             # icon 1 (原生热靴图标)
            a.bl(ex.sv_item_set_icon)
            a.mov(0, 6)
            a.movs(1, 18)            # click_id = 18
            a.bl(ex.sv_item_set_cid)
            _emit_addr(0, ex.g_sys_cfg + 9)
            a.ldrb(0, 0, 0)
            a.cmp_imm(0, 0)
            a.bne("sv_ttl_en")
            a.movs(1, 0)
            a.strb_w_imm12(1, 6, 0x1B1)
            a.movs(1, 1)
            a.strb_w_imm12(1, 6, 0x1FD)
            _emit_addr(0, str_menu_ttl_cn)
            a.add_w_imm12(1, 6, 0x3AC)
            a.movs(2, 16)
            a.bl(ex.from_utf8_fn)
            a.b_w("sv_ttl_inv")
            a.label("sv_ttl_en")
            a.movs(1, 0)
            a.strb_w_imm12(1, 6, 0x1FD)
            a.movs(1, 1)
            a.strb_w_imm12(1, 6, 0x1B1)
            a.add_w_imm12(0, 6, 0x384)
            a.movs(1, 20)
            _emit_addr(2, str_menu_ttl_en)
            a.bl(ex.snprintf_fn)
            a.label("sv_ttl_inv")
            a.add_w_imm12(0, 6, 0x18C)
            a.bl(ex.inv_fn)
            a.add_w_imm12(0, 6, 0x1D8)
            a.bl(ex.inv_fn)
        a.add_sp(0x24)
        a.pop_w(0x8FF0)              # pop.w {r4..r11, pc}

        # SetView::click 分发钩子：cid=17 -> KEY_PAGE=1；cid=18 -> KEY_PAGE=2 (TTL协议)；cid=5 -> KEY_PAGE=0 原版引闪距离
        a.label("inj_sv_click")
        a.cmp_imm(3, 17)
        a.bne("sv_clk_chk18")
        _emit_addr(2, KEY_PAGE_FLAG_RAM)
        a.movs(1, 1)
        a.strb(1, 2, 0)
        _emit_addr(2, KEY_UI_READY_RAM)
        a.movs(1, 0)
        a.strb(1, 2, 0)
        _emit_addr(2, KEY_DIST_ENC_REQ_RAM)
        a.strb(1, 2, 0)
        a.b_w(ex.sv_click2_va & ~1)
        a.label("sv_clk_chk18")
        if eff_nttl_ui:
            a.cmp_imm(3, 18)
            a.bne("sv_clk_chk5")
            _emit_addr(2, KEY_PAGE_FLAG_RAM)
            a.movs(1, 2)
            a.strb(1, 2, 0)
            _emit_addr(2, KEY_UI_READY_RAM)
            a.movs(1, 0)
            a.strb(1, 2, 0)
            _emit_addr(2, KEY_DIST_ENC_REQ_RAM)
            a.strb(1, 2, 0)
            a.b_w(ex.sv_click2_va & ~1)
        a.label("sv_clk_chk5")
        a.cmp_imm(3, 5)
        a.bne("sv_clk_orig")
        _emit_addr(2, KEY_PAGE_FLAG_RAM)
        a.movs(1, 0)
        a.strb(1, 2, 0)
        _emit_addr(2, KEY_UI_READY_RAM)
        a.movs(1, 0)
        a.strb(1, 2, 0)
        _emit_addr(2, KEY_DIST_ENC_REQ_RAM)
        a.strb(1, 2, 0)
        a.label("sv_clk_orig")
        a.subs_imm3(3, 3, 1)
        a.cmp_imm(3, 0x0F)
        a.b_w(ex.sv_sw_va + 4)

        # SetView_DistancePresenter::getSetting 钩子（KEY_PAGE=1 -> KEY_ON；KEY_PAGE=2 -> 1^(TTL_PROTO&1)；KEY_PAGE=0 -> 原版 Trigger Dist）
        a.label("inj_dist_get")
        _emit_addr(2, KEY_PAGE_FLAG_RAM)
        a.ldrb(2, 2, 0)
        a.cmp_imm(2, 0)
        a.beq("dg_orig")
        a.cmp_imm(1, spec.dist_off)
        a.bne("dg_orig")
        if eff_nttl_ui:
            a.cmp_imm(2, 2)
            a.beq("dg_ttl")
        _emit_addr(0, flag_ram)
        a.ldrb(0, 0, 0)
        a.bx_lr()
        if eff_nttl_ui:
            a.label("dg_ttl")
            _emit_addr(0, _native_ttl.TTL_PROTO_RAM)
            a.ldrb(0, 0, 0)
            a.cmp_imm(0, 1)
            a.beq("dg_ttl_nat")
            a.movs(0, 1)             # TTL_PROTO=0 (标准原版) -> 返回 1 -> Row 0 勾选
            a.bx_lr()
            a.label("dg_ttl_nat")
            a.movs(0, 0)             # TTL_PROTO=1 (精准线性协议) -> 返回 0 -> Row 1 勾选
            a.bx_lr()
        a.label("dg_orig")
        a.push(0x08, lr=True)        # push {r3, lr}
        a.ldr_imm(0, 0, 8)
        a.b_w(ex.dist_get_fn + 4)

        # SetView_DistancePresenter::setSetting 钩子（KEY_PAGE=1 -> KEY_ON+RF；KEY_PAGE=2 -> TTL_PROTO+Flash+0xA0热推；KEY_PAGE=0 -> 原版 Trigger Dist）
        a.label("inj_dist_set")
        _emit_addr(3, KEY_PAGE_FLAG_RAM)
        a.ldrb(3, 3, 0)
        a.cmp_imm(3, 0)
        a.beq("ds_orig")
        a.cmp_imm(1, spec.dist_off)
        a.bne("ds_orig")
        if eff_nttl_ui:
            a.cmp_imm(3, 2)
            a.bne("ds_key_go")
            # Row 0 (r2=1) -> TTL_PROTO=0；Row 1 (r2=0) -> TTL_PROTO=1（零污染 KEY_ON 与 SETTINGS[2]）
            a.and_imm(2, 2, 1)
            a.movs(1, 1)
            a.eors(2, 1)
            _emit_addr(3, _native_ttl.TTL_PROTO_RAM)
            a.strb(2, 3, 0)
            _emit_addr(3, FORCE_SAVE_RAM)
            a.strb(1, 3, 0)
            _emit_addr(3, _native_ttl.TTL_A0_PUSH_REQ_RAM)
            a.strb(1, 3, 0)
            a.bx_lr()
            a.label("ds_key_go")
        a.push(0x70, lr=True)        # push {r4, r5, r6, lr}
        _emit_addr(3, flag_ram)
        a.ldrb(6, 3, 0)              # r6 = old KEY_ON
        a.and_imm(4, 2, 1)           # r4 = new KEY_ON (0/1)
        a.strb(4, 3, 0)
        _emit_addr(3, FORCE_SAVE_RAM)
        a.movs(2, 1)
        a.strb(2, 3, 0)
        a.cmp_imm(4, 0)
        a.bne("ds_on")
        a.movs(0, 0)
        a.bl("btn_toggle_rf")
        a.pop(0x70, pc=True)
        a.label("ds_on")
        a.cmp_imm(6, 0)
        a.bne("ds_refresh_key")
        a.movs(0, 1)
        a.bl("btn_toggle_rf")
        a.pop(0x70, pc=True)
        a.label("ds_refresh_key")
        _emit_addr(2, spec.busy_flag)
        a.ldrb(3, 2, 0)
        a.cmp_imm(3, 0)
        a.bne("ds_done")
        a.bl(spec.radio_wake)
        a.bl("set_key")
        _emit_addr(2, spec.busy_flag)
        a.movs(3, 0)
        a.strb(3, 2, 0)
        a.label("ds_done")
        a.pop(0x70, pc=True)
        a.label("ds_orig")
        a.ldr_imm(0, 0, 8)
        a.b_w(spec.model_set_setting)

        # SetView_DistanceView::setupScreen 尾部钩子（KEY_PAGE=1 挂载 KEY ON/OFF+抗重放；KEY_PAGE=2 挂载标准原版/精准线性 TTL 协议）
        a.label("inj_dist_setup")
        a.emit(ex.dist_setup_orig[:4])  # 重建原 strb.w r3, [r4, #0x7D5/#0x859]
        _emit_addr(1, KEY_DIST_ENC_REQ_RAM)
        a.movs(2, 0)
        a.strb(2, 1, 0)                 # 进入子页清零旋钮确认请求，防止残留
        _emit_addr(1, KEY_PAGE_FLAG_RAM)
        a.ldrb(1, 1, 0)
        a.cmp_imm(1, 1)
        a.beq("dsu_key_mode")
        if eff_nttl_ui:
            a.cmp_imm(1, 2)
            a.bne("dsu_ret_orig")
            a.b_w("dsu_ttl_mode")
        a.label("dsu_ret_orig")
        a.pop(0x10, pc=True)         # 原版 Trigger Dist：零额外开销直接返回！
        a.label("dsu_key_mode")
        a.push(0xE8)                 # push {r3, r5, r6, r7} (16B, 保持 8B 栈对齐)
        # 隐藏原版 '0-30m' (0x630+0x25=0x655) 与 '1-100m' (0x6A4+0x25=0x6C9)
        a.movs(3, 0)
        a.strb_w_imm12(3, 4, 0x655)
        a.strb_w_imm12(3, 4, 0x6C9)
        # 源原型 TextAreaWithOneWildcard = r4 + ex.dist_ta_proto
        _emit_addr(6, ex.dist_ta_proto)
        a.add_reg(6, 4, 6)           # r6 = ta_proto

        def _clone_ta_row(dst_off: int, xy_val: int, wh_val: int, tid_val: int, str_va: int) -> None:
            _emit_addr(5, dst_off)
            a.add_reg(5, 4, 5)       # r5 = dst TextArea
            a.mov(0, 5)
            a.mov(1, 6)
            a.movs(2, 19)            # 0x4C / 4 = 19 words
            a.bl("ui_memcpy_w")
            a.movs(3, 0)
            a.str_imm(3, 5, 0x14)    # parent = NULL
            a.str_imm(3, 5, 0x18)    # nextSibling = NULL
            _emit_addr(3, xy_val)
            a.str_imm(3, 5, 4)
            _emit_addr(3, wh_val)
            a.str_imm(3, 5, 8)
            a.movs(3, 1)
            a.strb_w_imm12(3, 5, 0x25)  # visible = 1
            a.movw(3, tid_val)
            a.strh_w_imm12(3, 5, 0x2C)
            _emit_addr(3, 0xFFFFFFFF)
            a.str_w_imm12(3, 5, 0x30)   # color = white
            _emit_addr(3, str_va)
            a.str_w_imm12(3, 5, 0x48)   # wildcard1 = ROM UTF-16LE str
            a.adds_imm3(0, 4, 4)     # root container = view + 4
            a.mov(1, 5)
            a.bl(ex.cont_add_fn)

        # Row 0: "KEY ON" @ (30, 74, 254, 42)
        _clone_ta_row(0x2640, 0x004A001E, 0x002A00FE, ex.fdist_wc_tid, str_key_on)
        # Row 1: "KEY OFF" @ (30, 176, 254, 42)
        _clone_ta_row(0x2690, 0x00B0001E, 0x002A00FE, ex.fdist_wc_tid, str_key_off)

        if eff_ar:
            # Row 2 卡片：DistanceItem @ view+0x2700 (x=10, y=250, click_id=3)
            _emit_addr(5, 0x2700)
            a.add_reg(5, 4, 5)
            a.mov(0, 5)
            a.bl(ex.di_ctor_fn)
            # 关键修复：复制 Row 0 (view+0x98) 的 ClickListener<DistanceItem> 虚表，清零 clickAction (+0x2C8)，置 touchable=1 (+0x24)！
            a.ldr_w_imm12(3, 4, 0x98)
            a.str_imm(3, 5, 0)
            a.movs(3, 0)
            a.str_w_imm12(3, 5, 0x2C8)
            a.movs(3, 1)
            a.strb_w_imm12(3, 5, 0x24)
            _emit_addr(3, 0x00FA000A)   # x=10, y=250
            a.str_imm(3, 5, 4)
            a.ldr_w_imm12(3, 4, 0x358)  # 直接复制 Row 0 回调指针（全 5 版通用）
            a.str_w_imm12(3, 5, 0x2C0)
            a.mov(0, 5)
            a.movs(1, 3)                # click_id = 3
            a.bl(ex.di_setid_fn)
            a.adds_imm3(0, 4, 4)
            a.mov(1, 5)
            a.bl(ex.cont_add_fn)
            # Row 2 文本：TextAreaWithOneWildcard @ view+0x2A00 (x=30, y=274, w=350, h=46)
            _clone_ta_row(0x2A00, 0x0112001E, 0x002E015E, ex.fdist_wc_tid, str_ar_en_off)
            # Row 2 勾选图标：克隆 Row 0 Check Image (view+0x678, 0x2C B) -> view+0x29D0 (x=400, y=270)
            _emit_addr(5, 0x29D0)
            a.add_reg(5, 4, 5)
            a.mov(0, 5)
            a.add_w_imm12(1, 4, 0x678)
            a.movs(2, 11)               # 0x2C / 4 = 11 words
            a.bl("ui_memcpy_w")
            a.movs(3, 0)
            a.str_imm(3, 5, 0x14)
            a.str_imm(3, 5, 0x18)
            _emit_addr(3, 0x010E0190)   # x=400, y=270
            a.str_imm(3, 5, 4)
            a.adds_imm3(0, 4, 4)
            a.mov(1, 5)
            a.bl(ex.cont_add_fn)

        a.label("dsu_finish")
        _emit_addr(1, KEY_UI_READY_RAM)
        a.movs(0, 1)
        a.strb(0, 1, 0)
        a.mov(0, 4)
        a.bl(ex.dist_ref_fn)            # 立即刷新全部勾选与文案
        a.pop(0xE8)
        a.pop(0x10, pc=True)

        if eff_nttl_ui:
            # KEY_PAGE=2（TTL 协议选择页）：仅挂载 Row 0 标准原版 / Row 1 原版协议（无 Row 2，中英自适应字体）
            a.label("dsu_ttl_mode")
            a.push(0xE8)
            a.movs(3, 0)
            a.strb_w_imm12(3, 4, 0x655)
            a.strb_w_imm12(3, 4, 0x6C9)
            _emit_addr(6, ex.dist_ta_proto)
            a.add_reg(6, 4, 6)
            _emit_addr(1, ex.g_sys_cfg + 9)
            a.ldrb(1, 1, 0)
            a.cmp_imm(1, 0)
            a.bne("dsu_ttl_en")
            _clone_ta_row(0x2640, 0x004A001E, 0x002E015E, ex.f43_wc_tid, str_ttl_stock_cn)
            _clone_ta_row(0x2690, 0x00B0001E, 0x002E015E, ex.f43_wc_tid, str_ttl_native_cn)
            a.b_w("dsu_finish")
            a.label("dsu_ttl_en")
            _clone_ta_row(0x2640, 0x004A001E, 0x002E015E, ex.fdist_wc_tid, str_ttl_stock_en)
            _clone_ta_row(0x2690, 0x00B0001E, 0x002E015E, ex.fdist_wc_tid, str_ttl_native_en)
            a.b_w("dsu_finish")

        # SetView_DistanceView::refresh 尾部钩子（先刷新 Row 0 勾选；仅 KEY_PAGE==1 且就绪时刷新 Row 2 抗重放文案与勾选）
        a.label("inj_dist_refresh")
        a.bl(ex.inv_fn)                 # r0 = view + 0x678（Row 0 勾选图标）
        if eff_ar:
            _emit_addr(1, KEY_PAGE_FLAG_RAM)
            a.ldrb(1, 1, 0)
            a.cmp_imm(1, 1)
            a.bne("dref_done")
            _emit_addr(1, KEY_UI_READY_RAM)
            a.ldrb(1, 1, 0)
            a.cmp_imm(1, 0)
            a.beq("dref_done")
            a.push(0x60)                # push {r5, r6} (保持 8B 对齐)
            _emit_addr(1, AR_ON_FLAG_RAM)
            a.ldrb(5, 1, 0)             # r5 = AR_ON (0/1)
            _emit_addr(2, 0x29D0)
            a.add_reg(2, 4, 2)          # r2 = Row 2 Check Image
            a.strb_w_imm12(5, 2, 0x25)  # visible = AR_ON
            _emit_addr(6, 0x2A00)
            a.add_reg(6, 4, 6)          # r6 = Row 2 TextArea
            _emit_addr(1, ex.g_sys_cfg + 9)
            a.ldrb(1, 1, 0)             # 0 = CN, != 0 = EN
            a.cmp_imm(1, 0)
            a.bne("dref_ar_en")
            a.movw(3, ex.f43_wc_tid)
            a.strh_w_imm12(3, 6, 0x2C)
            _emit_addr(3, str_ar_cn_off)
            a.cmp_imm(5, 0)
            a.beq("dref_ar_setstr")
            _emit_addr(3, str_ar_cn_on)
            a.b_w("dref_ar_setstr")
            a.label("dref_ar_en")
            a.movw(3, ex.fdist_wc_tid)
            a.strh_w_imm12(3, 6, 0x2C)
            _emit_addr(3, str_ar_en_off)
            a.cmp_imm(5, 0)
            a.beq("dref_ar_setstr")
            _emit_addr(3, str_ar_en_on)
            a.label("dref_ar_setstr")
            a.str_w_imm12(3, 6, 0x48)
            _emit_addr(0, 0x2700)
            a.add_reg(0, 4, 0)
            a.bl(ex.inv_fn)
            a.mov(0, 6)
            a.bl(ex.inv_fn)
            _emit_addr(0, 0x29D0)
            a.add_reg(0, 4, 0)
            a.bl(ex.inv_fn)
            a.pop(0x60)
        a.label("dref_done")
        a.pop(0x10, pc=True)

        # SetView_DistanceView::handleClickEvent 钩子（KEY_PAGE=0 走原版 Trigger Dist；KEY_PAGE=1 支持 Row 0/1/2）
        a.label("inj_dist_click")
        _emit_addr(3, KEY_PAGE_FLAG_RAM)
        a.ldrb(3, 3, 0)
        a.cmp_imm(3, 0)
        a.bne("dclk_key_mode")
        a.cmp_imm(1, 1)
        a.beq("dclk_orig_hit1")
        a.b_w(ex.dist_click_cmp1 + 4)
        a.label("dclk_orig_hit1")
        a.b_w(ex.dist_click_cmp1 + 0x1E)
        a.label("dclk_key_mode")
        a.cmp_imm(1, 1)
        a.bne("dclk_chk2")
        a.ldr_imm(0, 4, 0x3C)
        a.movs(1, spec.dist_off)
        a.movs(2, 1)
        a.ldr_imm(3, 0, 0)
        a.ldr_imm(3, 3, 0x20)
        a.blx(3)
        a.mov(0, 4)
        a.bl(ex.dist_ref_fn)
        a.b_w(ex.dist_click_cmp1 + 8)
        a.label("dclk_chk2")
        a.cmp_imm(1, 2)
        a.bne("dclk_chk3")
        a.ldr_imm(0, 4, 0x3C)
        a.movs(1, spec.dist_off)
        a.movs(2, 0)
        a.ldr_imm(3, 0, 0)
        a.ldr_imm(3, 3, 0x20)
        a.blx(3)
        a.mov(0, 4)
        a.bl(ex.dist_ref_fn)
        a.b_w(ex.dist_click_cmp1 + 8)
        a.label("dclk_chk3")
        if eff_ar:
            a.cmp_imm(1, 3)
            a.bne("dclk_end")
            if eff_nttl_ui:
                _emit_addr(3, KEY_PAGE_FLAG_RAM)
                a.ldrb(3, 3, 0)
                a.cmp_imm(3, 1)
                a.bne("dclk_end")
            _emit_addr(3, AR_ON_FLAG_RAM)
            a.ldrb(0, 3, 0)
            a.movs(2, 1)
            a.eors(0, 2)
            a.and_imm(0, 0, 1)
            a.strb(0, 3, 0)
            _emit_addr(3, FORCE_SAVE_RAM)
            a.strb(2, 3, 0)
            # 开启抗重放时自动同步开启 KEY ON（避免开了 AR 却处于 KEY OFF 导致未生效）
            a.cmp_imm(0, 0)
            a.beq("dclk_ar_ref")
            a.ldr_imm(0, 4, 0x3C)
            a.movs(1, spec.dist_off)
            a.movs(2, 1)
            a.ldr_imm(3, 0, 0)
            a.ldr_imm(3, 3, 0x20)
            a.blx(3)
            a.label("dclk_ar_ref")
            a.mov(0, 4)
            a.bl(ex.dist_ref_fn)
        a.label("dclk_end")
        a.b_w(ex.dist_click_cmp1 + 8)

        # 3e) SetView 第 15 项 & SetView_DistanceView 双模完整旋钮支持（滚动 + 高亮 + 按下确认）
        if ex.enc_state_ram and ex.sv_hl_bl:
            # 1) SetView::vt+0x34 尾部钩子：清第 14/15(/16) 项高亮；idx==14/15 时高亮对应项并触发原版自动滚动
            a.label("inj_sv_hl_tail")
            a.bl(ex.sv_item_setsel)     # 重建原版清第 14 项高亮 (r0=item14, r1=0)
            _emit_addr(0, 0x5800)
            a.add_reg(0, 5, 0)          # r0 = SetView + 0x5800 (item15)
            a.movs(1, 0)
            a.bl(ex.sv_item_setsel)     # 清第 15 项高亮（不破坏 r4/r5/r6/sp）
            if eff_nttl_ui:
                _emit_addr(0, _native_ttl.TTL_ITEM_RAM)
                a.movs(1, 0)
                a.bl(ex.sv_item_setsel)  # 清第 16 项高亮
            a.ldr_sp(2, 0x18)           # [sp, #0x18] = focused
            a.cmp_imm(2, 0)
            a.bne("svhl_focused")
            a.b_w(ex.sv_hl_bl + 0x3E)   # 未聚焦 -> 原版返回 (add sp, #0x2c; pop.w {r4..r11, pc})
            a.label("svhl_focused")
            a.ldr_sp(2, 0x1C)
            a.uxtb(2, 2)                # r2 = [sp, #0x1C] (encoder idx)
            a.cmp_imm(2, 14)
            a.bne("svhl_chk15")
            _emit_addr(0, 0x5800)
            a.add_reg(0, 5, 0)
            a.movs(1, 1)
            a.bl(ex.sv_item_setsel)     # 高亮第 15 项！
            a.movs(2, 14)               # 供 scroll (vt+0x38) 滚动至第 15 项
            a.b_w(ex.sv_hl_bl + 0x2E)
            a.label("svhl_chk15")
            if eff_nttl_ui:
                a.cmp_imm(2, 15)
                a.bne("svhl_orig")
                _emit_addr(0, _native_ttl.TTL_ITEM_RAM)
                a.movs(1, 1)
                a.bl(ex.sv_item_setsel)  # 高亮第 16 项！
                a.movs(2, 15)            # 供 scroll (vt+0x38) 滚动至第 16 项
                a.b_w(ex.sv_hl_bl + 0x2E)
            a.label("svhl_orig")
            a.cmp_imm(2, 13)
            a.bls("svhl_tbb")
            a.b_w(ex.sv_hl_bl + 0x2E)
            a.label("svhl_tbb")
            a.b_w(ex.sv_hl_bl + 0x10)   # 原版 tbb [pc, r2]

            # 2) Encoder_Click page=1 (SetView)：idx==14 KEY Mode；idx==15 TTL协议；idx==4 原版引闪距离
            a.label("inj_enc_clk_p1")
            _emit_addr(2, ex.enc_state_ram)
            a.ldrb(3, 2, 1)             # r3 = idx
            a.cmp_imm(3, 14)
            a.bne("ecp1_chk15")
            _emit_addr(1, KEY_PAGE_FLAG_RAM)
            a.movs(3, 1)
            a.strb(3, 1, 0)
            _emit_addr(1, KEY_UI_READY_RAM)
            a.movs(3, 0)
            a.strb(3, 1, 0)
            _emit_addr(1, KEY_DIST_ENC_REQ_RAM)
            a.strb(3, 1, 0)
            a.movs(3, 7)
            a.strb(3, 0, 0)             # [page_id_ram] = 7 (SetView_DistanceView)
            a.mov(1, 2)                 # 同时置 r1=r2=enc_state_ram（C/S/F/O 尾用 strh [r1]，N 尾用 strh [r2]）
            a.b_w(ex.enc_clk_p1_tail)   # 清旋钮子索引并退出
            a.label("ecp1_chk15")
            if eff_nttl_ui:
                a.cmp_imm(3, 15)
                a.bne("ecp1_chk4")
                _emit_addr(1, KEY_PAGE_FLAG_RAM)
                a.movs(3, 2)
                a.strb(3, 1, 0)
                _emit_addr(1, KEY_UI_READY_RAM)
                a.movs(3, 0)
                a.strb(3, 1, 0)
                _emit_addr(1, KEY_DIST_ENC_REQ_RAM)
                a.strb(3, 1, 0)
                a.movs(3, 7)
                a.strb(3, 0, 0)
                a.mov(1, 2)
                a.b_w(ex.enc_clk_p1_tail)
            a.label("ecp1_chk4")
            a.cmp_imm(3, 4)             # 原版引闪距离 idx=4 -> page=7
            a.bne("ecp1_orig")
            _emit_addr(1, KEY_PAGE_FLAG_RAM)
            a.movs(3, 0)
            a.strb(3, 1, 0)
            _emit_addr(1, KEY_UI_READY_RAM)
            a.strb(3, 1, 0)
            _emit_addr(1, KEY_DIST_ENC_REQ_RAM)
            a.strb(3, 1, 0)
            a.label("ecp1_orig")
            a.b_w(ex.enc_clk_p1_orig & ~1)

            # 3) Encoder_Inc page=7 (SetView_DistanceView)：仅 KEY_PAGE==1 + 抗重放时上限 1 -> 2（原版引闪距离与 TTL 协议页保持上限 1）
            if eff_ar:
                a.label("inj_enc_inc_p7")
                _emit_addr(1, KEY_PAGE_FLAG_RAM)
                a.ldrb(1, 1, 0)
                a.cmp_imm(1, 1)
                a.bne("eip7_orig")
                _emit_addr(2, ex.enc_sub_ram)
                _emit_addr(3, ex.enc_state_ram)
                a.ldrb(2, 2, 0)
                a.ldrb(1, 3, 0)
                a.orrs(2, 1)
                a.bne("eip7_ret")
                a.ldrb(2, 3, 1)
                a.adds_imm3(2, 2, 1)
                a.uxtb(2, 2)
                a.cmp_imm(2, 2)
                a.bls("eip7_store")
                a.movs(2, 2)
                a.label("eip7_store")
                a.strb(2, 3, 1)
                a.label("eip7_ret")
                a.b_w(ex.enc_inc_ret)
                a.label("eip7_orig")
                a.b_w(ex.enc_inc_p7_orig & ~1)

            # 4) Encoder_Click page=7 (SetView_DistanceView)：KEY Mode / TTL 协议写原子请求标志给 GUI tick 消费，绝不改 SETTINGS[2]
            a.label("inj_enc_clk_p7")
            _emit_addr(1, KEY_PAGE_FLAG_RAM)
            a.ldrb(1, 1, 0)
            a.cmp_imm(1, 0)
            a.beq("ecp7_orig")
            _emit_addr(2, ex.enc_state_ram)
            a.ldrb(3, 2, 1)             # r3 = idx (0=Row0, 1=Row1, 2=抗重放仅KEY Mode)
            if eff_nttl_ui:
                a.cmp_imm(1, 2)
                a.bne("ecp7_lim_key")
                a.cmp_imm(3, 1)
                a.bhi("ecp7_ret")
                a.b_w("ecp7_req")
                a.label("ecp7_lim_key")
            a.cmp_imm(3, 2 if eff_ar else 1)
            a.bhi("ecp7_ret")
            a.label("ecp7_req")
            a.adds_imm3(3, 3, 1)        # 0->1, 1->2, 2->3
            _emit_addr(1, KEY_DIST_ENC_REQ_RAM)
            a.strb(3, 1, 0)
            a.label("ecp7_ret")
            a.b_w(ex.enc_clk_ret)
            a.label("ecp7_orig")
            a.b_w(ex.enc_clk_p7_orig & ~1)

            # 5) SetView_DistanceView::handleTickEvent (vtable+0x24)：消费旋钮确认请求 + 异步热推 0xA0 至热靴
            a.label("inj_dist_tick")
            _emit_addr(2, KEY_DIST_ENC_REQ_RAM)
            a.ldrb(1, 2, 0)
            a.cmp_imm(1, 0)
            a.bne("dt_has_req")
            a.b_w("dt_chk_a0")
            a.label("dt_has_req")
            a.movs(3, 0)
            a.strb(3, 2, 0)             # 立即清零请求，防止重入
            _emit_addr(2, KEY_PAGE_FLAG_RAM)
            a.ldrb(2, 2, 0)
            a.cmp_imm(2, 0)
            a.bne("dt_chk_rdy")
            a.b_w("dt_chk_a0")
            a.label("dt_chk_rdy")
            _emit_addr(2, KEY_UI_READY_RAM)
            a.ldrb(2, 2, 0)
            a.cmp_imm(2, 0)
            a.bne("dt_do_req")
            a.b_w("dt_chk_a0")
            a.label("dt_do_req")
            a.push(0x10, lr=True)       # push {r4, lr}
            a.mov(4, 0)                 # r4 = DistanceView this
            a.cmp_imm(1, 1)
            a.bne("dt_chk2")
            a.ldr_imm(0, 4, 0x3C)
            a.movs(1, spec.dist_off)
            a.movs(2, 1)
            a.ldr_imm(3, 0, 0)
            a.ldr_imm(3, 3, 0x20)       # Presenter::setSetting -> inj_dist_set
            a.blx(3)
            a.mov(0, 4)
            a.bl(ex.dist_ref_fn)
            a.pop(0x10, pc=True)
            a.label("dt_chk2")
            a.cmp_imm(1, 2)
            a.bne("dt_chk3")
            a.ldr_imm(0, 4, 0x3C)
            a.movs(1, spec.dist_off)
            a.movs(2, 0)
            a.ldr_imm(3, 0, 0)
            a.ldr_imm(3, 3, 0x20)
            a.blx(3)
            a.mov(0, 4)
            a.bl(ex.dist_ref_fn)
            a.pop(0x10, pc=True)
            a.label("dt_chk3")
            if eff_ar:
                a.cmp_imm(1, 3)
                a.bne("dt_pop")
                if eff_nttl_ui:
                    _emit_addr(3, KEY_PAGE_FLAG_RAM)
                    a.ldrb(3, 3, 0)
                    a.cmp_imm(3, 1)
                    a.bne("dt_pop")
                _emit_addr(3, AR_ON_FLAG_RAM)
                a.ldrb(0, 3, 0)
                a.movs(2, 1)
                a.eors(0, 2)
                a.and_imm(0, 0, 1)
                a.strb(0, 3, 0)
                _emit_addr(3, FORCE_SAVE_RAM)
                a.strb(2, 3, 0)
                # 旋钮开启抗重放时自动同步开启 KEY ON
                a.cmp_imm(0, 0)
                a.beq("dt_ar_ref")
                a.ldr_imm(0, 4, 0x3C)
                a.movs(1, spec.dist_off)
                a.movs(2, 1)
                a.ldr_imm(3, 0, 0)
                a.ldr_imm(3, 3, 0x20)
                a.blx(3)
                a.label("dt_ar_ref")
                a.mov(0, 4)
                a.bl(ex.dist_ref_fn)
            a.label("dt_pop")
            a.pop(0x10, pc=True)
            a.label("dt_chk_a0")
            if eff_nttl_ui and nttl_main_layout is not None:
                _emit_addr(2, _native_ttl.TTL_A0_PUSH_REQ_RAM)
                a.ldrb(1, 2, 0)
                a.cmp_imm(1, 0)
                a.beq("dt_orig")
                a.movs(3, 0)
                a.strb(3, 2, 0)
                a.push(0x10, lr=True)   # push {r4, lr}
                a.mov(4, 0)             # 保护 r0 = DistanceView*
                a.bl(nttl_main_layout["hlp_push_a0_async"])
                a.mov(0, 4)
                a.pop_w(0x4010)         # pop.w {r4, lr}
            a.label("dt_orig")
            a.b_w(ex.dist_tick_orig & ~1)

            # 6) SetView_DistanceView::vt+0x38 尾部钩子：仅 KEY_PAGE==1 + 抗重放时支持 Row 2 (view+0x2700 = r7+0x2668) 高亮
            if eff_ar:
                a.label("inj_dist_hl_tail")
                a.bl(ex.di_setsel_fn)   # 重建原版清 Row 1 高亮 (r0=r4=view+0x364, r1=0; r7=view+0x98)
                _emit_addr(1, KEY_PAGE_FLAG_RAM)
                a.ldrb(1, 1, 0)
                a.cmp_imm(1, 1)
                a.bne("dhl_focus")
                _emit_addr(1, KEY_UI_READY_RAM)
                a.ldrb(1, 1, 0)
                a.cmp_imm(1, 0)
                a.beq("dhl_focus")
                _emit_addr(0, 0x2668)
                a.add_reg(0, 7, 0)      # r0 = view + 0x2700 (Row 2)
                a.movs(1, 0)
                a.bl(ex.di_setsel_fn)   # 清 Row 2 高亮
                a.label("dhl_focus")
                a.cmp_imm(6, 0)         # r6 = focused
                a.beq("dhl_ret")
                a.and_imm(1, 5, 0xFF)   # r5 = idx
                a.cmp_imm(1, 0)
                a.bne("dhl_chk1")
                a.mov(0, 7)
                a.movs(1, 1)
                a.pop_w(0x40F8)         # pop.w {r3, r4, r5, r6, r7, lr}
                a.b_w(ex.di_setsel_fn)
                a.label("dhl_chk1")
                a.cmp_imm(1, 1)
                a.bne("dhl_chk2")
                a.mov(0, 4)
                a.movs(1, 1)
                a.pop_w(0x40F8)
                a.b_w(ex.di_setsel_fn)
                a.label("dhl_chk2")
                a.cmp_imm(1, 2)
                a.bne("dhl_ret")
                _emit_addr(2, KEY_PAGE_FLAG_RAM)
                a.ldrb(2, 2, 0)
                a.cmp_imm(2, 1)
                a.bne("dhl_ret")
                _emit_addr(2, KEY_UI_READY_RAM)
                a.ldrb(2, 2, 0)
                a.cmp_imm(2, 0)
                a.beq("dhl_ret")
                _emit_addr(0, 0x2668)
                a.add_reg(0, 7, 0)
                a.movs(1, 1)
                a.pop_w(0x40F8)
                a.b_w(ex.di_setsel_fn)
                a.label("dhl_ret")
                a.pop(0xF8, pc=True)    # pop {r3, r4, r5, r6, r7, pc}
    elif touch_ui:
        # 兼容无独立 UI 规格时的回退钩子
        a.label("inj_ui_dist")
        a.push(0x70, lr=True)
        a.mov(4, 1)
        a.mov(5, 2)
        _emit_addr(3, flag_ram)
        a.ldrb(6, 3)
        a.ldr_imm(0, 0, 8)
        a.bl(spec.model_set_setting)
        a.cmp_imm(4, spec.dist_off)
        a.bne("ui_dist_done")
        _emit_addr(3, flag_ram)
        a.ldrb(0, 3)
        a.cmp_imm(0, 0)
        a.bne("ui_dist_on")
        a.bl("btn_toggle_rf")
        a.label("ui_dist_done")
        a.pop(0x70, pc=True)
        a.label("ui_dist_on")
        a.cmp_imm(6, 0)
        a.bne("ui_dist_refresh_key")
        a.movs(0, 1)
        a.bl("btn_toggle_rf")
        a.pop(0x70, pc=True)
        a.label("ui_dist_refresh_key")
        _emit_addr(2, spec.busy_flag)
        a.ldrb(3, 2)
        a.cmp_imm(3, 0)
        a.bne("ui_dist_done")
        a.bl(spec.radio_wake)
        a.bl("set_key")
        _emit_addr(2, spec.busy_flag)
        a.movs(3, 0)
        a.strb(3, 2)
        a.pop(0x70, pc=True)

    # 3f) 主屏下滑快捷菜单底部新增原生「预设 / Preset」直达入口（全 5 版 C/S/N/F/O，触屏 + 旋钮 + 退出直返主屏）
    if eff_pdm_preset:
        # 辅助：根据 g_sys_cfg[9] 更新 PRESET_ITEM_RAM 的中/英文文案并失效重绘
        a.label("pdm_set_preset_lang")
        a.push(0x10, lr=True)            # push {r4, lr} (8B 对齐)
        a.mov(4, 0)                      # r4 = PRESET_ITEM_RAM
        _emit_addr(0, ex.g_sys_cfg + 9)
        a.ldrb(0, 0, 0)                  # 0 = 中文, != 0 = 英文
        a.cmp_imm(0, 0)
        a.bne("pdm_pl_en")
        a.movs(1, 0)
        a.strb_w_imm12(1, 4, 0x1B1)      # EN TextArea visible = 0
        a.movs(1, 1)
        a.strb_w_imm12(1, 4, 0x1FD)      # CN TextArea visible = 1
        _emit_addr(0, str_pdm_preset_cn)
        a.add_w_imm12(1, 4, 0x3AC)       # CN wildcard buf
        a.movs(2, 16)
        a.bl(ex.from_utf8_fn)
        a.b_w("pdm_pl_inv")
        a.label("pdm_pl_en")
        a.movs(1, 0)
        a.strb_w_imm12(1, 4, 0x1FD)      # CN TextArea visible = 0
        a.movs(1, 1)
        a.strb_w_imm12(1, 4, 0x1B1)      # EN TextArea visible = 1
        a.add_w_imm12(0, 4, 0x384)       # EN wildcard buf
        a.movs(1, 20)
        _emit_addr(2, str_pdm_preset_en)
        a.bl(ex.snprintf_fn)
        a.label("pdm_pl_inv")
        a.add_w_imm12(0, 4, 0x18C)
        a.bl(ex.inv_fn)
        a.add_w_imm12(0, 4, 0x1D8)
        a.bl(ex.inv_fn)
        a.pop(0x10, pc=True)

        # 1) 紧缩 9 张原生卡片（h=183 -> 152, Row0=14 / Row1=178 / Row2=342），幂等兼容正常/Legacy/Single 三模式
        a.label("inj_pdm_relayout")
        a.push(0x70, lr=True)            # push {r4, r5, r6, lr}
        a.add_w_imm12(4, 0, 0x58)        # r4 = card 0 (this + 0x58)
        a.movs(5, 0)                     # r5 = i (0..8)
        a.label("pdm_rl_loop")
        a.ldrh(0, 4, 6)                  # r0 = old_y
        a.cmp_imm(0, 120)
        a.bcc("pdm_rl_y0")
        a.movw(1, 320)
        a.cmp_reg(0, 1)
        a.bcc("pdm_rl_y1")
        a.movw(6, 342)                   # Row 2: y=342 (342..494)
        a.b_w("pdm_rl_apply")
        a.label("pdm_rl_y0")
        a.movs(6, 14)                    # Row 0: y=14  (14..166)
        a.b_w("pdm_rl_apply")
        a.label("pdm_rl_y1")
        a.movs(6, 178)                   # Row 1: y=178 (178..330)
        a.label("pdm_rl_apply")
        a.strh(6, 4, 6)                  # card.y = ny
        a.movs(1, 152)
        a.strh(1, 4, 10)                 # card.h = 152
        a.movs(1, 123)
        a.strh_w_imm12(1, 4, 0x036)      # mid fill Box.h = 123
        a.movs(1, 137)
        a.strh_w_imm12(1, 4, 0x08A)      # bot fill Box.y = 137
        a.strh_w_imm12(1, 4, 0x10E)      # norm BR corner.y = 137
        a.strh_w_imm12(1, 4, 0x13A)      # norm BL corner.y = 137
        a.movs(1, 131)
        a.strh_w_imm12(1, 4, 0x1BE)      # focus BL corner.y = 131
        a.strh_w_imm12(1, 4, 0x1EA)      # focus BR corner.y = 131
        a.movs(1, 117)
        a.strh_w_imm12(1, 4, 0x21A)      # focus border Left.h = 117
        a.movs(1, 118)
        a.strh_w_imm12(1, 4, 0x246)      # focus border Right.h = 118
        a.movs(1, 148)
        a.strh_w_imm12(1, 4, 0x29A)      # focus border Bottom.y = 148
        # Icon (+0x2C0) / EN (+0x2EC) / CN (+0x334) 均直属于 PullDownMenu，使用抽屉绝对坐标
        a.add_w_imm12(1, 6, 16)
        a.strh_w_imm12(1, 4, 0x2C6)      # icon.y = ny + 16
        a.add_w_imm12(1, 6, 104)
        a.cmp_imm(5, 7)                  # card #7 = 双行英文 'Shutter\nControl'
        a.bne("pdm_rl_en_st")
        a.add_w_imm12(1, 6, 94)
        a.label("pdm_rl_en_st")
        a.strh_w_imm12(1, 4, 0x2F2)      # en_ta.y = ny + (94 if i==7 else 104)
        a.add_w_imm12(1, 6, 103)
        a.strh_w_imm12(1, 4, 0x33A)      # cn_ta.y = ny + 103
        a.add_w_imm12(4, 4, 0x37C)       # stride = 0x37C
        a.adds_imm3(5, 5, 1)
        a.cmp_imm(5, 9)
        a.bcc("pdm_rl_loop")
        a.pop(0x70, pc=True)

        # 2) PullDownMenu::ctor 尾部钩子：紧缩 9 卡 + 构造第 4 行原生 SetView_Item「预设 / Preset」加入抽屉
        a.label("inj_pdm_ctor_tail")
        a.mov(0, 4)
        a.bl("inj_pdm_relayout")
        _emit_addr(0, PRESET_ITEM_RAM)
        a.bl(ex.sv_item_ctor)
        _emit_addr(0, PRESET_ITEM_RAM)
        _emit_addr(1, 0x01FE000A)        # x=10, y=510 (w=460, h=90 -> y=510..600，距底把手 y=627 留白 27px)
        a.str_imm(1, 0, 4)
        a.movs(1, 0)
        a.str_imm(1, 0, 0x14)            # parent = NULL
        a.str_imm(1, 0, 0x18)            # nextSibling = NULL
        a.strb_w_imm12(1, 0, 0x24)       # touchable = 0（不拦截从预设条起手的上滑收起手势！）
        a.movs(1, 1)
        a.strb_w_imm12(1, 0, 0x25)       # visible = 1
        a.movs(1, 10)                    # Preset 原生图标索引 = 10（全 5 版 100% 一致）
        a.bl(ex.sv_item_set_icon)
        _emit_addr(0, PRESET_ITEM_RAM)
        a.bl("pdm_set_preset_lang")
        a.mov(0, 4)
        _emit_addr(1, PRESET_ITEM_RAM)
        a.bl(ex.cont_add_fn)             # PullDownMenu 本身继承 Container，直接加入
        _emit_addr(1, PRESET_FROM_DRAWER_RAM)
        a.movs(2, 0)
        a.strb(2, 1, 0)                  # 重建主屏时清零直返标志与旋钮待消费请求
        _emit_addr(1, DRAWER_PRESET_REQ_RAM)
        a.strb(2, 1, 0)
        a.mov(0, 4)                      # PullDownMenu::ctor 返回 this (r4)
        a.pop(0x10, pc=True)

        # 3) Legacy / Single 模式切换后同步重排 9 卡，确保底行「预设 / Preset」始终清晰独立
        a.label("inj_pdm_leg_wrap")
        a.push(0x10, lr=True)
        a.mov(4, 0)
        a.bl(ex.pdm_leg_fn)
        a.mov(0, 4)
        a.bl("inj_pdm_relayout")
        a.pop(0x10, pc=True)

        a.label("inj_pdm_sng_wrap")
        a.push(0x10, lr=True)
        a.mov(4, 0)
        a.bl(ex.pdm_sng_fn)
        a.mov(0, 4)
        a.bl("inj_pdm_relayout")
        a.pop(0x10, pc=True)

        # 4) PullDownMenu::setLang 尾部钩子：中英文切换时同步刷新「预设 / Preset」文案
        a.label("inj_pdm_setlang")
        a.push(0x10, lr=True)
        a.bl(ex.inv_fn)                  # 完成原版最后一枚 TextArea 失效重绘
        _emit_addr(0, PRESET_ITEM_RAM)
        a.bl("pdm_set_preset_lang")
        a.pop(0x10, pc=True)

        # 5) PullDownMenu::setHighlight 分发钩子：idx1based==10 高亮底行「预设 / Preset」，其余清预设高亮走原版 tbb
        a.label("inj_pdm_sethl")
        a.ldr_sp(3, 4)                   # r3 = idx1based (0..10)
        a.movs(1, 0)
        a.cmp_imm(3, 10)
        a.bne("pdm_shl_set")
        a.movs(1, 1)
        a.label("pdm_shl_set")
        _emit_addr(0, PRESET_ITEM_RAM)
        a.bl(ex.sv_item_setsel)          # 严守 AAPCS，不破坏 r4..r11 与 sp
        a.ldr_sp(3, 4)
        a.subs_imm3(1, 3, 1)             # r1 = idx1based - 1
        a.cmp_imm(1, 8)
        a.bhi("pdm_shl_ret")
        a.b_w(ex.pdm_sethl_disp + 8)     # 直落原版 tbb [pc, r1]
        a.label("pdm_shl_ret")
        a.b_w(ex.pdm_sethl_ret)

        # 6) PullDownMenu::handleClickEvent 命中重算：Row 0..2 (<172/<336/<502) -> 原版重映射，Row 3 (502..616) -> idx=9 预设
        a.label("inj_pdm_click")
        a.cmp_imm(5, 0)                  # r5 = release_y (signed)
        a.blt("pdm_clk_ign")
        a.movw(3, 616)
        a.cmp_reg(5, 3)
        a.bgt("pdm_clk_ign")
        a.ldrsh_w_imm12(2, 6, 0)         # r2 = press_y ([r6, #0])
        a.cmp_imm(2, 0)
        a.blt("pdm_clk_ign")
        a.cmp_reg(2, 3)                  # press_y > 616 -> 留给底把手拖拽
        a.bgt("pdm_clk_ign")
        a.movw(3, 502)
        a.cmp_reg(2, 3)                  # press_y >= 502 -> Row 3 预设条！
        a.blt("pdm_clk_grid")
        a.movs(1, 9)                     # 直接分发 idx=9（绕过 Legacy/Single 重映射，三模式全可用）
        a.b_w(ex.pdm_click_disp)
        a.label("pdm_clk_grid")
        a.movs(3, 172)
        a.cmp_reg(2, 3)
        a.blt("pdm_clk_r0")
        a.movw(3, 336)
        a.cmp_reg(2, 3)
        a.blt("pdm_clk_r1")
        a.movs(2, 6)                     # Row 2 -> row*3 = 6
        a.b_w("pdm_clk_col")
        a.label("pdm_clk_r0")
        a.movs(2, 0)                     # Row 0 -> row*3 = 0
        a.b_w("pdm_clk_col")
        a.label("pdm_clk_r1")
        a.movs(2, 3)                     # Row 1 -> row*3 = 3
        a.label("pdm_clk_col")
        a.ldrsh_w_imm12(3, 7, 0xFFE)     # r3 = press_x ([r7, #0xFFE])
        a.cmp_imm(3, 0)
        a.blt("pdm_clk_ign")
        a.movs(1, 160)
        a.cmp_reg(3, 1)
        a.blt("pdm_clk_c0")
        a.movw(1, 320)
        a.cmp_reg(3, 1)
        a.blt("pdm_clk_c1")
        a.movs(1, 2)                     # Col 2
        a.b_w(ex.pdm_click_remap)
        a.label("pdm_clk_c0")
        a.movs(1, 0)                     # Col 0
        a.b_w(ex.pdm_click_remap)
        a.label("pdm_clk_c1")
        a.movs(1, 1)                     # Col 1
        a.b_w(ex.pdm_click_remap)
        a.label("pdm_clk_ign")
        a.b_w(ex.pdm_click_ign)

        # 7) Screen1_1View::s1_pdm_cb 分发钩子：idx=9 置直返标志并打开原生 SetView_PresetView，0..8 走原版 tbb
        a.label("inj_s1_pdm_cb")
        a.cmp_imm(5, 8)
        a.bls("s1_pdm_orig")
        a.cmp_imm(5, 9)
        a.bne("s1_pdm_ret")
        _emit_addr(1, PRESET_FROM_DRAWER_RAM)
        a.movs(2, 1)
        a.strb(2, 1, 0)                  # 标记来自下滑菜单 -> 退出预设直返主屏
        a.ldr_imm(0, 4, 0x3C)            # presenter->vt[+0x3C](0x15, 0x0D) -> page_id = PresetView
        a.movs(1, 0x15)
        a.movs(2, 0x0D)
        a.ldr_imm(3, 0, 0)
        a.ldr_imm(3, 3, 0x3C)
        a.blx(3)
        a.ldr_imm(0, 4, 0x3C)            # presenter->vt[+0x3C](0x1C, 5) -> 切屏过渡保护
        a.movs(1, 0x1C)
        a.movs(2, 5)
        a.ldr_imm(3, 0, 0)
        a.ldr_imm(3, 3, 0x3C)
        a.blx(3)
        a.bl(ex.app_get_inst)
        a.bl(ex.goto_preset)
        a.label("s1_pdm_ret")
        a.b_w(ex.s1_pdm_cb_ret)
        a.label("s1_pdm_orig")
        a.b_w(ex.s1_pdm_cb_cmp + 4)      # 直落原版 tbb [pc, r5]

        # 8) Screen1_1View::handleTickEvent (vtable+0x24)：消费旋钮在下滑菜单第 10 项的确认请求 + 兜底异步热推 0xA0
        a.label("inj_s1_tick")
        if eff_nttl_ui and nttl_main_layout is not None:
            _emit_addr(2, _native_ttl.TTL_A0_PUSH_REQ_RAM)
            a.ldrb(1, 2, 0)
            a.cmp_imm(1, 0)
            a.beq("s1t_chk_pdm")
            a.movs(3, 0)
            a.strb(3, 2, 0)
            a.push(0x10, lr=True)
            a.mov(4, 0)
            a.bl(nttl_main_layout["hlp_push_a0_async"])
            a.mov(0, 4)
            a.pop_w(0x4010)
            a.label("s1t_chk_pdm")
        _emit_addr(2, DRAWER_PRESET_REQ_RAM)
        a.ldrb(1, 2, 0)
        a.cmp_imm(1, 0)
        a.beq("s1t_orig")
        a.movs(3, 0)
        a.strb(3, 2, 0)
        a.movs(1, 9)                     # r0 仍是 Screen1_1View *this -> 尾调 s1_pdm_cb(this, 9)
        a.b_w(ex.s1_pdm_cb)
        a.label("s1t_orig")
        a.b_w(ex.s1_tick_orig & ~1)

        # 9) SetView_PresetView 退出路由（右滑返回 / 实体 MENU 返回共用）：来自下滑菜单直返主屏，来自设置页仍回设置页
        a.label("inj_preset_exit")
        _emit_addr(1, PRESET_FROM_DRAWER_RAM)
        a.ldrb(2, 1, 0)
        a.cmp_imm(2, 0)
        a.beq("pex_sv")
        a.movs(2, 0)
        a.strb(2, 1, 0)                  # 清直返标志
        _emit_addr(1, PAGE_ID_RAM)
        a.strb(2, 1, 0)                  # g_cur_page = 0 (主屏)
        _emit_addr(1, ex.enc_sub_ram)
        a.strb(2, 1, 0)                  # sub_page = 0 (抽屉关闭态)
        _emit_addr(1, ex.enc_state_ram)
        a.strh(2, 1, 0)                  # 清旋钮模式与索引
        a.b_w(ex.goto_s1_west)           # r0 仍是 Application::getInstance()
        a.label("pex_sv")
        a.b_w(ex.goto_sv_west)

        # 10) Encoder_Click sub_page==0x12：idx=9 置 GUI tick 请求并清旋钮状态；0..8 零破坏直落原版 tbh
        a.label("inj_enc_clk_p12")
        a.cmp_imm(4, 8)
        a.bls("ec12_orig")
        a.cmp_imm(4, 9)
        a.bne("ec12_exit")
        _emit_addr(0, DRAWER_PRESET_REQ_RAM)
        a.movs(3, 1)
        a.strb(3, 0, 0)
        _emit_addr(0, ex.enc_state_ram)
        a.movs(3, 0)
        a.strh(3, 0, 0)
        a.label("ec12_exit")
        a.b_w(ex.enc12_clk_exit)
        a.label("ec12_orig")
        a.b_w(ex.enc12_clk_cmp + 4)

    # 4) 写同步字辅助函数（burst reg 0x44 -> SYNC1/SYNC0）
    a.label("set_sync")
    a.push(0x10, lr=True)
    a.sub_sp(8)
    a.mov(4, 0)
    a.lsrs_imm(3, 4, 8)
    a.mov_sp(1)
    a.strb(3, 1, 0)
    a.strb(4, 1, 1)
    a.movs(2, 2)
    a.movs(0, 0x44)
    a.bl(spec.write_reg)
    a.add_sp(8)
    a.pop(0x10, pc=True)

    a.label("set_key")
    _emit_addr(3, spec.settings)
    a.ldrb(0, 3, spec.id_off)
    a.and_imm(0, 0, 0x7F)
    a.movw(1, key & 0xFFFF)
    a.eors(0, 1)
    a.b_w("set_sync")

    a.label("set_ord")
    _emit_addr(3, spec.settings)
    a.ldrb(0, 3, spec.id_off)
    a.adds_imm3(0, 0, 1)
    a.movw(1, common.ID_NUMERATOR & 0xFFFF)
    a.udiv(2, 1, 0)
    a.mov(0, 2)
    a.b_w("set_sync")

    # 5) 蹦床：重建原入口指令后跳回原函数体
    def _tramp_tx(label: str, resume: int, is_key: bool) -> None:
        a.label(label)
        a.push(0x10, lr=True)        # 原 push {r4, lr}
        a.bl(spec.radio_wake)        # 原 bl RADIO_WAKE
        if eff_ar:
            a.bl("ar_ensure_stock_phy")
        a.bl("set_key" if is_key else "set_ord")
        a.b_w(resume)

    _tramp_tx("tramp4_key", spec.tx4_resume, True)
    _tramp_tx("tramp4_ord", spec.tx4_resume, False)
    _tramp_tx("tramp2_key", spec.tx2_resume, True)
    _tramp_tx("tramp2_ord", spec.tx2_resume, False)

    a.label("tramp_btn")
    a.emit(spec.keyscan_orig)        # 精确重建原 push.w（X3ProN=4FF0, C/S/F/O=4FF8）
    a.b_w(spec.keyscan_resume)

    # 6) TouchGFX 字体扩展：Font[33]（常/亮）与 Font[43]（合并 常/亮/管/理 + 抗/放/开/:，单次零重复扩展！）
    font_meta: dict[int, tuple[int, int, int]] = {}
    orig_img = base_image if base_image is not None else _load_firmware_from_relpath(spec.image)
    if led_mgr:
        glyphs_map = _get_led_glyphs()
        _align4()
        ext33, gl33, gd33, n33 = build_font_extension(
            orig_img, spec.base, spec.font33_glist, spec.font33_gdata, spec.font33_n,
            glyphs_map["33"], a.here(),
        )
        a.emit(ext33)
        font_meta[33] = (gl33, gd33, n33)

    f43_add: list[dict] = []
    if led_mgr:
        f43_add += list(_get_led_glyphs()["43"])
    if eff_ded_ui and eff_ar:
        f43_add += list(_get_ar_font43_glyphs())
    if eff_nttl_ui and nttl_spec is not None:
        f43_add += _native_ttl.get_ttl_font43_glyphs(nttl_spec.extra_cn_chars)
    if f43_add:
        _align4()
        ext43, gl43, gd43, n43 = build_font_extension(
            orig_img, spec.base, spec.font43_glist, spec.font43_gdata, spec.font43_n,
            f43_add, a.here(),
        )
        a.emit(ext43)
        font_meta[43] = (gl43, gd43, n43)

    extra_info: dict = {}
    if ex is not None:
        _align4()
        ext_blob, extra_info = build_extras_blob(
            ex, orig_img, spec.base, spec.tgfx_get_text, flag_ram, a.here(),
            touch_ui=touch_ui, power_ext=True,
            min_power=min_power, overdrive_level=overdrive_level,
        )
        a.emit(ext_blob)

    code = a.build()
    if len(code) > spec.inj_size:
        raise ValueError("注入代码 %d B 超出预留空闲区 %d B" % (len(code), spec.inj_size))
    if spec.inj_base + len(code) > _led_prog.INJ_BASE:
        raise ValueError("注入代码末端 0x%08X 侵入 x3pro_led_prog 区域 0x%08X"
                         % (spec.inj_base + len(code), _led_prog.INJ_BASE))
    layout = {
        "inj_sync": a.labels["inj_sync"],
        "inj_tx4": a.labels["inj_tx4"],
        "inj_tx2": a.labels["inj_tx2"],
        "inj_pump_c0": a.labels["inj_pump_c0"],
        "inj_pump_c3": a.labels["inj_pump_c3"],
        "inj_btn": a.labels["inj_btn"],
        "set_sync": a.labels["set_sync"],
        "set_key": a.labels["set_key"],
        "set_ord": a.labels["set_ord"],
        "tramp_btn": a.labels["tramp_btn"],
        "eff_ar": eff_ar,
        "eff_ded_ui": eff_ded_ui,
        "eff_pdm_preset": eff_pdm_preset,
        "eff_nttl": eff_nttl,
        "eff_nttl_ui": eff_nttl_ui,
        "tx_id": tx_id,
        "flag_ram": flag_ram,
        "size": len(code),
    }
    if eff_ar:
        layout["ar_send_frame"] = a.labels["ar_send_frame"]
        layout["ar_ensure_stock_phy"] = a.labels["ar_ensure_stock_phy"]
        layout["ar_k128"] = ar_k128_va
        layout["speck64_128_enc"] = speck_va
        if ex is not None and ex.set_ch_fn:
            layout["inj_set_ch"] = a.labels["inj_set_ch"]
    if ex and ex.prearm_fn:
        layout["inj_prearm_guard"] = a.labels["inj_prearm_guard"]
    if eff_ded_ui:
        for k in (
            "inj_unpack_sanitize", "inj_sv_ctor_tail", "inj_sv_setup_tail",
            "inj_sv_click", "inj_dist_get", "inj_dist_set",
            "inj_dist_setup", "inj_dist_refresh", "inj_dist_click",
        ):
            layout[k] = a.labels[k]
        if ex.enc_state_ram and ex.sv_hl_bl:
            for k in ("inj_sv_hl_tail", "inj_enc_clk_p1", "inj_enc_clk_p7", "inj_dist_tick"):
                layout[k] = a.labels[k]
            if eff_ar:
                layout["inj_enc_inc_p7"] = a.labels["inj_enc_inc_p7"]
                layout["inj_dist_hl_tail"] = a.labels["inj_dist_hl_tail"]
    elif touch_ui:
        layout["inj_ui_dist"] = a.labels["inj_ui_dist"]
    if eff_pdm_preset:
        for k in (
            "pdm_set_preset_lang", "inj_pdm_relayout", "inj_pdm_ctor_tail",
            "inj_pdm_leg_wrap", "inj_pdm_sng_wrap", "inj_pdm_setlang",
            "inj_pdm_sethl", "inj_pdm_click", "inj_s1_pdm_cb",
            "inj_s1_tick", "inj_preset_exit", "inj_enc_clk_p12",
        ):
            layout[k] = a.labels[k]
    if touch_ui:
        layout["str_key_on"] = str_key_on
        layout["str_key_off"] = str_key_off
    if font_meta:
        layout["font_meta"] = font_meta
    if ex is not None:
        layout["extras"] = extra_info
    return code, layout


def _off(spec: X3ProSpec, addr: int) -> int:
    return addr - spec.base


def _patched_regions(spec: X3ProSpec, key: int, touch_ui: bool = True,
                     led_mgr: bool = True, base_image: bytes | None = None,
                     anti_replay: bool = True, tx_id: int = 0,
                     min_power: str = "1024",
                     overdrive_level: str = "1.1",
                     native_ttl: bool = False) -> list[tuple[int, bytes, bytes, str]]:
    inj_code, layout = build_injection(
        spec, key, touch_ui=touch_ui, led_mgr=led_mgr, base_image=base_image,
        anti_replay=anti_replay, tx_id=tx_id,
        min_power=min_power, overdrive_level=overdrive_level,
        native_ttl=native_ttl,
    )
    ex = spec.extras
    eff_ded_ui = layout["eff_ded_ui"]
    eff_ar = layout["eff_ar"]
    eff_nttl_ui = layout.get("eff_nttl_ui", False)

    def _bw(src: int, dst: int, pad_nops: int = 0) -> bytes:
        asm = _Asm(src)
        asm.b_w(dst)
        for _ in range(pad_nops):
            asm.nop()
        return asm.build()

    regions = [
        (spec.tx4, spec.tx4_orig, _bw(spec.tx4, layout["inj_tx4"]),
         "TX4(0x%08X) 4B 帧发送入口 -> inj_tx4（抗重放=ON 12B SPECK 纯单发，否则 KEY^ID+ORD 双发）" % spec.tx4),
        (spec.tx2, spec.tx2_orig, _bw(spec.tx2, layout["inj_tx2"]),
         "TX2(0x%08X) 2B 帧发送入口 -> inj_tx2（抗重放=ON 12B SPECK 纯单发，否则 KEY^ID+ORD 双发）" % spec.tx2),
        (spec.rf_pump_c0, spec.rf_pump_c0_orig, _bw(spec.rf_pump_c0, layout["inj_pump_c0"]),
         "RF_PUMP case 0 (0x%08X) -> inj_pump_c0（常亮灯 FIFO 帧支持抗重放 12B 纯单发 / KEY^ID 双发）" % spec.rf_pump_c0),
        (spec.rf_pump_c3, spec.rf_pump_c3_orig, _bw(spec.rf_pump_c3, layout["inj_pump_c3"], 2),
         "RF_PUMP case 3 (0x%08X) -> inj_pump_c3（KEY_ON 时常亮灯队列双发并恢复 KEY^ID）" % spec.rf_pump_c3),
        (spec.sync_patch_addr, spec.sync_orig_10, _bw(spec.sync_patch_addr, layout["inj_sync"], 3),
         "同步字函数 0x%08X 10B 改写：KEY_ON -> KEY^(ID&0x7F)，否则原版 50024/(ID+1)"
         % spec.sync_patch_addr),
    ]
    if layout.get("eff_ar") and ex is not None:
        if ex.set_ch_fn and "inj_set_ch" in layout:
            regions.append((
                ex.set_ch_fn, bytes.fromhex("10b50446"), _bw(ex.set_ch_fn, layout["inj_set_ch"]),
                "set_channel(0x%08X) -> inj_set_ch（切信道时失效 AR_PHY_CACHE_RAM 温缓存）" % ex.set_ch_fn,
            ))
    if ex and ex.prearm_fn:
        regions.append((
            ex.prearm_fn, bytes.fromhex("30b50124"), _bw(ex.prearm_fn, layout["inj_prearm_guard"]),
            "HSS 预装按模式分派，KEY 双发和 AR 单发均经 TX2",
        ))
    if not (eff_ded_ui and ex is not None):
        # 仅在关闭触摸屏独立 KEY Mode（touch_ui=False）时才回退劫持 PA6 长按作为物理开关；
        # 默认独立触摸屏模式下 100% 保留原版开关键（PA6）长按关机功能！
        regions += [
            (spec.keyscan_fn, spec.keyscan_orig, _bw(spec.keyscan_fn, layout["inj_btn"]),
             "按键扫描入口 0x%08X -> inj_btn（长按 PA6 ≈1.5s 翻转 KEY_ON）" % spec.keyscan_fn),
            (spec.long_cmp_addr, spec.long_cmp_orig, spec.long_cmp_after,
             "禁用原版 PA6 长按动作 A（0x%08X, cmp r3,#0x21 -> #0xFF）" % spec.long_cmp_addr),
            (spec.long_cmp_addr2, spec.long_cmp_orig, spec.long_cmp_after,
             "禁用原版 PA6 长按动作 B（0x%08X, cmp r3,#0x21 -> #0xFF）" % spec.long_cmp_addr2),
        ]
    if eff_ded_ui and ex is not None:
        # 100% 保留原版 Trigger Dist（0-30m/1-100m & PA 功率分支）！仅挂载独立第 15 项 KEY Mode + 双模页 + 持久化
        dref_orig = bytes.fromhex("bde81040") + _bw(ex.dist_ref_tail + 4, ex.inv_fn)
        regions += [
            (ex.unpack_settings, ex.unpack_orig, _bw(ex.unpack_settings, layout["inj_unpack_sanitize"]),
             "unpack_settings -> inj_unpack_sanitize（清洗独立 Flash 持久化槽 + 开机推进抗重放 Epoch）"),
            (ex.sv_ctor_tail, bytes.fromhex("c3f8b02710bd"), _bw(ex.sv_ctor_tail, layout["inj_sv_ctor_tail"], 1),
             "SetView::ctor 尾部 -> 新增独立第 15 项 SetView_Item (x=10, y=1422，精确左对齐)"),
            (ex.sv_setup_tail, bytes.fromhex("09b0bde8f08f"), _bw(ex.sv_setup_tail, layout["inj_sv_setup_tail"], 1),
             "SetView::setupScreen 尾部 -> 第 15 项 '锁频模式 / KEY Mode' (cid=17)"),
            (ex.sv_sw_va, bytes.fromhex("013b0f2b"), _bw(ex.sv_sw_va, layout["inj_sv_click"]),
             "SetView::click -> cid=17 进入独立 KEY Mode (DistanceView)，cid=5 保持原版 Trigger Dist"),
            (ex.sv_spacer_lit, struct.pack("<I", 0x05860000),
             struct.pack("<I", 0x064E0000 if eff_nttl_ui else 0x05EA0000),
             "SetView 滚动底距 y=1414 -> y=%d（保证底部扩展项完整滚入可视区）" % (1614 if eff_nttl_ui else 1514)),
            (ex.dist_get_fn, bytes.fromhex("08b58068"), _bw(ex.dist_get_fn, layout["inj_dist_get"]),
             "SetView_DistancePresenter::getSetting -> 双模读取（KEY Mode 读 0x20000E14，Trigger Dist 原版不变）"),
            (spec.ui_dist_set_fn, spec.ui_dist_set_orig, _bw(spec.ui_dist_set_fn, layout["inj_dist_set"], 1),
             "SetView_DistancePresenter::setSetting -> 双模写入（KEY Mode 写 0x20000E14+Flash+RF，Trigger Dist 原版不变）"),
            (ex.dist_setup_tail, ex.dist_setup_orig, _bw(ex.dist_setup_tail, layout["inj_dist_setup"], 1),
             "SetView_DistanceView::setupScreen 尾部 -> KEY Mode 动态挂载 KEY ON / KEY OFF / 抗重放（含 ClickListener 虚表与 touchable=1）"),
            (ex.dist_ref_tail, dref_orig, _bw(ex.dist_ref_tail, layout["inj_dist_refresh"], 2),
             "SetView_DistanceView::refresh 尾部 -> 同步刷新第 3 行抗重放文案与勾选状态"),
            (ex.dist_click_cmp1, bytes.fromhex("01290cd0"), _bw(ex.dist_click_cmp1, layout["inj_dist_click"]),
             "SetView_DistanceView::handleClickEvent -> 双模点击（KEY Mode 支持 Row 0/1/2，Trigger Dist 原版不变）"),
        ]
        if ex.enc_state_ram and ex.sv_hl_bl:
            def _bl_bytes(src: int, dst: int) -> bytes:
                asm = _Asm(src)
                asm.bl(dst)
                return asm.build()

            regions += [
                (ex.enc_inc_p1_cmp, bytes.fromhex("0d2b88bf0d23"),
                 bytes.fromhex("0f2b88bf0f23" if eff_nttl_ui else "0e2b88bf0e23"),
                 "Encoder_Inc page=1(SetView) 旋钮上限 13 -> %d（可选中底部扩展菜单项）" % (15 if eff_nttl_ui else 14)),
                (ex.sv_hl_bl, _bl_bytes(ex.sv_hl_bl, ex.sv_item_setsel), _bw(ex.sv_hl_bl, layout["inj_sv_hl_tail"]),
                 "SetView::vt+0x34 旋钮高亮与自动滚动 -> 支持第 15 项高亮并平滑滚入可视区"),
                (ex.enc_clk_p1_slot, struct.pack("<I", ex.enc_clk_p1_orig), struct.pack("<I", layout["inj_enc_clk_p1"] | 1),
                 "Encoder_Click page=1 跳表 -> idx=14 确认进入独立 KEY Mode，idx=4 隔离原版 Trigger Dist"),
                (ex.enc_clk_p7_slot, struct.pack("<I", ex.enc_clk_p7_orig), struct.pack("<I", layout["inj_enc_clk_p7"] | 1),
                 "Encoder_Click page=7 跳表 -> KEY Mode 旋钮确认切换 KEY ON/OFF/抗重放（绝不污染 SETTINGS[2]）"),
                (ex.dist_tick_slot, struct.pack("<I", ex.dist_tick_orig), struct.pack("<I", layout["inj_dist_tick"] | 1),
                 "SetView_DistanceView::handleTickEvent -> GUI 线程安全消费旋钮确认请求并即时刷新屏幕"),
            ]
            if eff_ar:
                regions += [
                    (ex.enc_inc_p7_slot, struct.pack("<I", ex.enc_inc_p7_orig), struct.pack("<I", layout["inj_enc_inc_p7"] | 1),
                     "Encoder_Inc page=7 跳表 -> KEY Mode 下旋钮上限放宽至 2（可选中第 3 行抗重放）"),
                    (ex.dist_hl_bl2, _bl_bytes(ex.dist_hl_bl2, ex.di_setsel_fn), _bw(ex.dist_hl_bl2, layout["inj_dist_hl_tail"]),
                     "SetView_DistanceView::vt+0x38 旋钮高亮 -> KEY Mode 支持第 3 行抗重放卡片高亮"),
                ]
    elif touch_ui:
        idx_on_after = struct.pack("<I", (layout["str_key_on"] - spec.tgfx_texts_base) // 2)
        idx_off_after = struct.pack("<I", (layout["str_key_off"] - spec.tgfx_texts_base) // 2)
        regions += [
            (spec.pa_patch_addr, spec.pa_patch_orig, spec.pa_patch_after,
             "CC2500 PA 功率分支锁定 1-100m 满功率 (cbz r4 -> b.n, 0x3E=0xFF)"),
            (spec.ui_dist_set_fn, spec.ui_dist_set_orig, _bw(spec.ui_dist_set_fn, layout["inj_ui_dist"], 1),
             "触摸屏 SetView_DistancePresenter::setSetting -> inj_ui_dist"),
            (spec.tgfx_idx_on_addr, spec.tgfx_idx_on_orig, idx_on_after,
             "TouchGFX tid=%d ('0-30m' -> 'KEY ON')" % spec.tgfx_tid_on),
            (spec.tgfx_idx_off_addr, spec.tgfx_idx_off_orig, idx_off_after,
             "TouchGFX tid=%d ('1-100m' -> 'KEY OFF')" % spec.tgfx_tid_off),
            (spec.menu_cn_addr, spec.menu_cn_orig, spec.menu_cn_after,
             "设置菜单中文标题 '引闪距离' -> '锁频模式'"),
            (spec.menu_en_addr, spec.menu_en_orig, spec.menu_en_after,
             "设置菜单英文标题 'Trigger Dist' -> 'KEY Mode'"),
        ]
    if led_mgr:
        regions += build_led_mgr_strings(
            spec.fm_str_patches,
            spec.fm_menu_cn_addr, spec.fm_menu_cn_orig, spec.fm_menu_cn_after,
            spec.fm_menu_en_addr, spec.fm_menu_en_orig, spec.fm_menu_en_after,
        )
    fmeta = layout.get("font_meta", {})
    for fid, orig_gl, gl_lit, orig_gd, gd_lit, orig_n, n_insn in (
        (33, spec.font33_glist, spec.font33_glist_lit, spec.font33_gdata,
         spec.font33_gdata_lit, spec.font33_n, spec.font33_n_insn),
        (43, spec.font43_glist, spec.font43_glist_lit, spec.font43_gdata,
         spec.font43_gdata_lit, spec.font43_n, spec.font43_n_insn),
    ):
        if fid in fmeta:
            new_gl, new_gd, new_n = fmeta[fid]
            regions += [
                (gl_lit, struct.pack("<I", orig_gl), struct.pack("<I", new_gl),
                 "Font[%d] glyphs 表指针重指代码洞 0x%08X" % (fid, new_gl)),
                (gd_lit, struct.pack("<I", orig_gd), struct.pack("<I", new_gd),
                 "Font[%d] glyphData 桶指针表重指代码洞 0x%08X" % (fid, new_gd)),
                (n_insn, bytes([orig_n, 0x22]), bytes([new_n, 0x22]),
                 "Font[%d] glyph 数量 movs r2, #%d -> #%d" % (fid, orig_n, new_n)),
            ]
    if ex is not None:
        orig_img = base_image if base_image is not None else _load_firmware_from_relpath(spec.image)
        regions += build_extras_regions(
            ex, orig_img, spec.base, spec.tgfx_get_text,
            layout["extras"], touch_ui=touch_ui, power_ext=True,
            min_power=min_power, overdrive_level=overdrive_level,
        )
    if layout.get("eff_pdm_preset") and ex is not None:
        def _bl_pdm(src: int, dst: int) -> bytes:
            asm = _Asm(src)
            asm.bl(dst)
            return asm.build()

        bhi_off = (ex.enc12_clk_exit - (ex.enc12_clk_cmp + 6)) // 2
        enc12_clk_orig4 = struct.pack("<HH", 0x2C08, 0xD800 | (bhi_off & 0xFF))
        regions += [
            (ex.pdm_ctor_tail, bytes.fromhex("204610bd"), _bw(ex.pdm_ctor_tail, layout["inj_pdm_ctor_tail"]),
             "PullDownMenu::ctor 尾部 -> 紧缩 9 卡 (h=152) 并挂载底行原生 SetView_Item「预设 / Preset」"),
            (ex.pdm_leg_caller, _bl_pdm(ex.pdm_leg_caller, ex.pdm_leg_fn),
             _bl_pdm(ex.pdm_leg_caller, layout["inj_pdm_leg_wrap"]),
             "PullDownMenu::setLegacyMode 包装 -> Legacy 模式保持 9 卡紧缩布局"),
            (ex.pdm_sng_caller, _bl_pdm(ex.pdm_sng_caller, ex.pdm_sng_fn),
             _bl_pdm(ex.pdm_sng_caller, layout["inj_pdm_sng_wrap"]),
             "PullDownMenu::setSingleMode 包装 -> Single 模式保持 9 卡紧缩布局"),
            (ex.pdm_setlang_tail + 4, _bw(ex.pdm_setlang_tail + 4, ex.inv_fn),
             _bw(ex.pdm_setlang_tail + 4, layout["inj_pdm_setlang"]),
             "PullDownMenu::setLang 尾部 -> 中英文切换同步刷新「预设 / Preset」"),
            (ex.pdm_sethl_disp, bytes.fromhex("019b591e"), _bw(ex.pdm_sethl_disp, layout["inj_pdm_sethl"]),
             "PullDownMenu::setHighlight -> 旋钮聚焦第 10 项高亮「预设 / Preset」"),
            (ex.pdm_click_hit, bytes.fromhex("40f23923"), _bw(ex.pdm_click_hit, layout["inj_pdm_click"]),
             "PullDownMenu::handleClickEvent -> 适配紧缩 3x3 命中区与 Row 3 预设点击 (y=502..616)"),
            (ex.s1_pdm_cb_cmp, bytes.fromhex("082d16d8"), _bw(ex.s1_pdm_cb_cmp, layout["inj_s1_pdm_cb"]),
             "Screen1_1View::s1_pdm_cb -> idx=9 置直返标志并打开原生 SetView_PresetView"),
            (ex.s1_tick_slot, struct.pack("<I", ex.s1_tick_orig), struct.pack("<I", layout["inj_s1_tick"] | 1),
             "Screen1_1View::handleTickEvent -> GUI 线程安全消费下滑菜单旋钮确认「预设」请求"),
            (ex.preset_exit_bw, _bw(ex.preset_exit_bw, ex.goto_sv_west),
             _bw(ex.preset_exit_bw, layout["inj_preset_exit"]),
             "SetView_PresetView 退出路由 -> 下滑菜单进入则直返主屏，设置页进入仍回设置页"),
            (ex.enc12_inc_cmp, bytes.fromhex("082a"), bytes.fromhex("092a"),
             "Encoder_Inc sub_page==0x12 上限比较 8 -> 9（旋钮可转到第 10 项「预设」）"),
            (ex.enc12_inc_cmp + 6, bytes.fromhex("0822"), bytes.fromhex("0922"),
             "Encoder_Inc sub_page==0x12 上限钳位 8 -> 9"),
            (ex.enc12_clk_cmp, enc12_clk_orig4, _bw(ex.enc12_clk_cmp, layout["inj_enc_clk_p12"]),
             "Encoder_Click sub_page==0x12 -> idx=9 按下确认请求打开「预设 / Preset」"),
        ]
    regions.append(
        (spec.inj_base, b"\xff" * len(inj_code), inj_code,
         "空闲闪存 0x%08X 注入区（%d B，touch_ui=%s led_mgr=%s ar=%s tx_id=%d）"
         % (spec.inj_base, len(inj_code), touch_ui, led_mgr, eff_ar, tx_id)),
    )
    from families import shoot_x3
    if spec.inj_base + len(inj_code) > shoot_x3.PRO:
        raise ValueError("X3 Pro All-Shoot overlaps the core")
    regions.extend(shoot_x3.regions(spec))
    return regions


# ===========================================================================
# 打补丁（apply）
# ===========================================================================
def apply(spec: X3ProSpec, data: bytes, key: int,
          options: dict | None = None) -> tuple[bytes, list[dict]]:
    """对 X3 Pro 系列原版镜像执行原位补丁（输出长度不变）。支持 touch_ui / anti_replay / tx_id / led_mgr / led_prog / min_power / overdrive_level / native_ttl。"""
    key = common.validate_key(key)
    opts = common.normalize_options(make_device_dict(spec), options)
    touch_ui = bool(opts.get("touch_ui", True))
    anti_replay = bool(opts.get("anti_replay", True))
    tx_id = int(opts.get("tx_id", "0")) & 0x03
    led_mgr = bool(opts.get("led_mgr", True))
    led_prog = bool(opts.get("led_prog", True))
    min_power = str(opts.get("min_power", "1024"))
    overdrive_level = str(opts.get("overdrive_level", "1.1"))
    native_ttl = bool(opts.get("native_ttl", _native_ttl.is_enabled_device(spec.device_id))) and _native_ttl.is_enabled_device(spec.device_id)
    if len(data) != spec.image_size:
        raise ValueError("%s 固件长度 %d 与预期 %d 不符（版本不对）"
                         % (spec.model, len(data), spec.image_size))
    got_sha = common.sha256_hex(data)
    if got_sha != spec.sha256:
        raise ValueError("%s 固件 sha256 不符：%s（预期 %s，版本不对）"
                         % (spec.model, got_sha, spec.sha256))

    buf = bytearray(data)
    log: list[dict] = []
    kp_regions = _patched_regions(
        spec, key, touch_ui=touch_ui, led_mgr=led_mgr, base_image=data,
        anti_replay=anti_replay, tx_id=tx_id,
        min_power=min_power, overdrive_level=overdrive_level,
        native_ttl=native_ttl,
    )
    for addr, before, after, desc in kp_regions:
        o = _off(spec, addr)
        got_bytes = bytes(data[o:o + len(before)])
        if got_bytes != before:
            raise ValueError("补丁点 0x%08X 原始字节不符：%s（预期 %s）"
                             % (addr, got_bytes[:8].hex(" "), before[:8].hex(" ")))
        if len(before) != len(after):
            raise ValueError("补丁点 0x%08X 长度不一致" % addr)
        buf[o:o + len(after)] = after
        log.append({
            "addr": addr,
            "offset": o,
            "before": (before.hex(" ") if len(before) <= 10 else
                       before[:4].hex(" ") + " …(%d B)" % len(before)),
            "after": (after.hex(" ") if len(after) <= 10 else
                      after[:4].hex(" ") + " …(%d B)" % len(after)),
            "desc": desc,
        })
    patched = bytes(buf)
    eff_lp = bool(led_mgr and led_prog and spec.extras is not None)
    if eff_lp:
        patched = overlay_led_prog(patched, spec.extras.ver_id, log, kp_regions, base=spec.base)
    if native_ttl:
        patched = _native_ttl.overlay_native_ttl(
            patched, spec.device_id, log, kp_regions, base=spec.base, check_led_prog=eff_lp,
        )
    if len(patched) != len(data):
        raise ValueError("原位补丁改变了长度（%d -> %d）" % (len(data), len(patched)))
    return patched, log


# ===========================================================================
# 离线验证（静态 + Unicorn 真实 Thumb-2 执行）
# ===========================================================================
UC_FLASH = 0x08000000
UC_FLASH_SIZE = 0x00200000
UC_RAM = 0x20000000
UC_RAM_SIZE = 0x00020000
UC_SENTINEL = 0x2001E000
UC_STACK = 0x2001FF00


def _effective_flag_ram(spec: X3ProSpec, touch_ui: bool) -> int:
    if not touch_ui:
        return spec.pa6_key_on_flag_ram
    if spec.extras is not None and spec.extras.sv_ctor_tail:
        return DEDICATED_KEY_ON_RAM
    return spec.key_on_flag_ram


def _detect_touch_ui(spec: X3ProSpec, patched: bytes) -> bool:
    if len(patched) != spec.image_size:
        return True
    if spec.extras is not None and spec.extras.sv_ctor_tail:
        o = _off(spec, spec.extras.sv_ctor_tail)
        return bytes(patched[o:o + 4]) != bytes.fromhex("c3f8b027")
    pa_patched = bytes(patched[_off(spec, spec.pa_patch_addr):_off(spec, spec.pa_patch_addr) + 2]) == spec.pa_patch_after
    ui_patched = bytes(patched[_off(spec, spec.ui_dist_set_fn):_off(spec, spec.ui_dist_set_fn) + 2]) != spec.ui_dist_set_orig[:2]
    return pa_patched and ui_patched


def _detect_anti_replay(spec: X3ProSpec, patched: bytes) -> tuple[bool, int]:
    if len(patched) != spec.image_size:
        return True, 0
    hdr = bytes(patched[_off(spec, spec.inj_base):_off(spec, spec.inj_base) + 4])
    if hdr[:2] == b"AR":
        return (hdr[2] == 1), (hdr[3] & 0x03)
    return False, 0


def _detect_led_mgr(spec: X3ProSpec, patched: bytes) -> bool:
    if len(patched) != spec.image_size:
        return True
    o_cn = _off(spec, spec.fm_menu_cn_addr)
    cn_ok = bytes(patched[o_cn:o_cn + len(spec.fm_menu_cn_after)]) == spec.fm_menu_cn_after
    o_n33 = _off(spec, spec.font33_n_insn)
    f33_ok = bytes(patched[o_n33:o_n33 + 2]) != bytes([spec.font33_n, 0x22])
    return cn_ok and f33_ok


def _detect_power_ext(spec: X3ProSpec, patched: bytes) -> tuple[str, str]:
    """从补丁镜像零歧义自动识别 (min_power, overdrive_level)。"""
    ex = spec.extras
    if ex is None or len(patched) != spec.image_size:
        return "1024", "1.1"
    min_power = "1024"
    if ex.step_wheel_n_addr:
        n_items = patched[_off(spec, ex.step_wheel_n_addr)]
        if n_items % 2 == 0 and (n_items // 2) in _X3PRO_NSTOPS_TO_MINP:
            min_power = _X3PRO_NSTOPS_TO_MINP[n_items // 2]
    inj = bytes(patched[_off(spec, spec.inj_base):_off(spec, spec.inj_base) + spec.inj_size])
    if b"1.3/1\x00" in inj:
        od = "1.3"
    elif b"1.1/1\x00" in inj:
        od = "1.1"
    else:
        od = "off"
    return min_power, od


def _unpatch(spec: X3ProSpec, patched: bytes, key: int, touch_ui: bool | None = None,
             led_mgr: bool | None = None, led_prog: bool | None = None,
             anti_replay: bool | None = None, tx_id: int | None = None,
             min_power: str | None = None, overdrive_level: str | None = None,
             native_ttl: bool | None = None) -> bytes:
    if touch_ui is None:
        touch_ui = _detect_touch_ui(spec, patched)
    if led_mgr is None:
        led_mgr = _detect_led_mgr(spec, patched)
    if led_prog is None:
        led_prog = False
    if native_ttl is None:
        native_ttl = _native_ttl.detect_native_ttl(patched, base=spec.base)
    if anti_replay is None or tx_id is None:
        det_ar, det_tx = _detect_anti_replay(spec, patched)
        if anti_replay is None:
            anti_replay = det_ar
        if tx_id is None:
            tx_id = det_tx
    if min_power is None or overdrive_level is None:
        det_mp, det_od = _detect_power_ext(spec, patched)
        if min_power is None:
            min_power = det_mp
        if overdrive_level is None:
            overdrive_level = det_od
    cur = patched
    if native_ttl and _native_ttl.is_enabled_device(spec.device_id):
        cur = _native_ttl.unpatch_native_ttl(cur, spec.device_id, base=spec.base)
    if led_mgr and led_prog and spec.extras is not None:
        cur = unpatch_led_prog(cur, spec.extras.ver_id, base=spec.base)
    buf = bytearray(cur)
    for addr, before, _after, _desc in _patched_regions(
        spec, key, touch_ui=touch_ui, led_mgr=led_mgr, base_image=cur,
        anti_replay=anti_replay, tx_id=tx_id,
        min_power=min_power, overdrive_level=overdrive_level,
        native_ttl=native_ttl,
    ):
        o = _off(spec, addr)
        buf[o:o + len(before)] = before
    return bytes(buf)


def _expected_diff_offsets(spec: X3ProSpec, key: int, touch_ui: bool = True,
                           led_mgr: bool = True, led_prog: bool = False,
                           base_image: bytes | None = None,
                           anti_replay: bool = True, tx_id: int = 0,
                           min_power: str = "1024",
                           overdrive_level: str = "1.1",
                           native_ttl: bool = False) -> set[int]:
    offs: set[int] = set()
    for addr, before, after, _desc in _patched_regions(
        spec, key, touch_ui=touch_ui, led_mgr=led_mgr, base_image=base_image,
        anti_replay=anti_replay, tx_id=tx_id,
        min_power=min_power, overdrive_level=overdrive_level,
        native_ttl=native_ttl,
    ):
        o = _off(spec, addr)
        for i, (b, a) in enumerate(zip(before, after)):
            if b != a:
                offs.add(o + i)
    if led_mgr and led_prog and spec.extras is not None:
        offs |= expected_led_prog_offsets(spec.extras.ver_id, base=spec.base)
    if native_ttl and _native_ttl.is_enabled_device(spec.device_id):
        offs |= _native_ttl.expected_native_ttl_offsets(spec.device_id, base=spec.base)
    return offs


def _ord_sync(ident: int) -> int:
    return common.ID_NUMERATOR // (ident + 1)


def _uc_run(spec: X3ProSpec, image: bytes, entry: int, regs: dict | None = None,
            stop_at: int | None = None, gpio_pressed: bool = False,
            arg_r0: int | None = None, arg_r1: int | None = None,
            arg_r2: int | None = None, key_on: int = 0,
            touch_ui: bool | None = None,
            watch: list[tuple[int, int]] | None = None,
            ident: int = 5, max_insn: int = 200000) -> dict:
    from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
                         UC_HOOK_CODE)
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP,
                                   UC_ARM_REG_CPSR)

    if touch_ui is None:
        touch_ui = _detect_touch_ui(spec, image)
    flag_ram = _effective_flag_ram(spec, touch_ui)

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, UC_RAM_SIZE)
    uc.mem_write(spec.base, image)
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
    uc.mem_write(spec.settings, bytes([0, ident & 0xFF, 0, 3]))
    uc.mem_write(spec.tx_buf, b"\x11\x22\x33\x44")
    uc.mem_write(spec.busy_flag, b"\x00")
    uc.mem_write(spec.pa6_key_on_flag_ram, b"\x00")
    uc.mem_write(DEDICATED_KEY_ON_RAM, b"\x00")
    uc.mem_write(AR_ON_FLAG_RAM, b"\x00")
    uc.mem_write(AR_EPOCH_RAM, b"\x01\x00")
    uc.mem_write(AR_SEQ_RAM, b"\x00")
    uc.mem_write(FORCE_SAVE_RAM, b"\x00")
    uc.mem_write(KEY_DIST_ENC_REQ_RAM, b"\x00")
    uc.mem_write(KEY_PAGE_FLAG_RAM, b"\x00")
    uc.mem_write(KEY_UI_READY_RAM, b"\x00")
    uc.mem_write(flag_ram, bytes([key_on & 0xFF]))
    uc.mem_write(spec.btn_cnt_ram, b"\x00\x00")
    uc.mem_write(spec.btn_latch_ram, b"\x00")
    uc.mem_write(spec.rf_dual_ram, b"\x00")
    for addr, val in (regs or {}).get("mem", []):
        uc.mem_write(addr, val)

    seq: list[tuple] = []
    fifo_payloads: list[bytes] = []
    wreg_writes: list[tuple[int, bytes]] = []
    state = {"error": None, "hit_stop": False}

    def hook(_uc, address, _size, _user):
        if stop_at is not None and address == stop_at:
            state["hit_stop"] = True
            _uc.emu_stop()
            return
        if address == UC_SENTINEL:
            _uc.emu_stop()
            return
        if address == spec.write_reg:
            reg = _uc.reg_read(UC_ARM_REG_R0) & 0xFF
            buf_ptr = _uc.reg_read(UC_ARM_REG_R1)
            ln = _uc.reg_read(UC_ARM_REG_R2)
            data_bytes = bytes(_uc.mem_read(buf_ptr, ln)) if ln else b""
            wreg_writes.append((reg, data_bytes))
            if reg == 0x44 and ln == 2:
                seq.append(("sync", (data_bytes[0] << 8) | data_bytes[1]))
            elif reg == 0x7F:
                seq.append(("fifo", len(data_bytes)))
                fifo_payloads.append(data_bytes)
            elif reg in (4, 5) and ln == 1:
                seq.append(("syncbyte", reg, data_bytes[0]))
            else:
                seq.append(("wreg", reg, ln))
        elif address == spec.strobe:
            seq.append(("strobe", _uc.reg_read(UC_ARM_REG_R0) & 0xFF))
        elif address == spec.radio_wake:
            _uc.mem_write(spec.busy_flag, b"\x01")
        elif address in (spec.delay_us, spec.gpio_write, spec.screen_click_fn) or (spec.extras and spec.extras.delay_us_tim and address == spec.extras.delay_us_tim):
            pass
        elif address == spec.gpio_read:
            _uc.reg_write(UC_ARM_REG_R0, 0 if gpio_pressed else 1)
        else:
            return
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    if arg_r0 is not None:
        uc.reg_write(UC_ARM_REG_R0, arg_r0 & 0xFFFFFFFF)
    if arg_r1 is not None:
        uc.reg_write(UC_ARM_REG_R1, arg_r1 & 0xFFFFFFFF)
    if arg_r2 is not None:
        uc.reg_write(UC_ARM_REG_R2, arg_r2 & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    try:
        uc.emu_start(entry | 1, 0, count=max_insn)
    except UcError as exc:  # noqa: BLE001
        state["error"] = "%s (pc=0x%08X lr=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR))
    watched = {addr: bytes(uc.mem_read(addr, sz)) for addr, sz in (watch or [])}
    return {
        "seq": seq,
        "fifo_payloads": fifo_payloads,
        "wreg_writes": wreg_writes,
        "error": state["error"],
        "hit_stop": state["hit_stop"],
        "watch": watched,
        "ram": {
            "key_on": uc.mem_read(flag_ram, 1)[0],
            "cnt": int.from_bytes(uc.mem_read(spec.btn_cnt_ram, 2), "little"),
            "latch": uc.mem_read(spec.btn_latch_ram, 1)[0],
            "busy": uc.mem_read(spec.busy_flag, 1)[0],
            "tx_buf": bytes(uc.mem_read(spec.tx_buf, 4)),
            "settings": bytes(uc.mem_read(spec.settings, 4)),
        },
    }


def _fmt(seq: list[tuple]) -> str:
    out = []
    for item in seq:
        if item[0] == "sync":
            out.append("SYNC=0x%04X" % item[1])
        elif item[0] == "syncbyte":
            out.append("SYNC%d=0x%02X" % (item[1], item[2]))
        elif item[0] == "fifo":
            out.append("FIFO(%d)" % item[1])
        elif item[0] == "wreg":
            out.append("wreg(0x%02X,%d)" % (item[1], item[2]))
        else:
            out.append("strobe(0x%02X)" % item[1])
    return " -> ".join(out)


def _sync_word_from_seq(seq: list[tuple]) -> tuple[int | None, list[tuple]]:
    hi = lo = None
    rest: list[tuple] = []
    for item in seq:
        if item[0] == "sync":
            hi, lo = (item[1] >> 8) & 0xFF, item[1] & 0xFF
        elif item[0] == "syncbyte":
            if item[1] == 4:
                hi = item[2]
            else:
                lo = item[2]
        else:
            rest.append(item)
    if hi is None or lo is None:
        return None, rest
    return (hi << 8) | lo, rest


def _check_sync_fn(spec: X3ProSpec, image: bytes, key: int, ident: int,
                   key_on: int, patched_mode: bool, touch_ui: bool = True) -> tuple[bool, str]:
    label = "补丁版" if patched_mode else "原版(自证)"
    res = _uc_run(spec, image, spec.sync_fn, arg_r0=ident, key_on=key_on,
                  touch_ui=touch_ui, ident=ident)
    if res["error"]:
        return False, "set_sync(ID=%d) %s 执行失败: %s" % (ident, label, res["error"])
    want = common.private_sync(key, ident) if (patched_mode and key_on) else _ord_sync(ident)
    got, rest = _sync_word_from_seq(res["seq"])
    strobes = [item[1] for item in rest if item[0] == "strobe"]
    ok = (got == want) and strobes == [0x33, 0x36]
    mode = "密钥模式(KEY^ID)" if (patched_mode and key_on) else "原版模式"
    return ok, ("set_sync(%s ID=%-2d, %s): SYNC=0x%04X（期望 0x%04X）, SCAL/SIDLE=%s"
                % (label, ident, mode, got if got is not None else -1, want,
                   [hex(s) for s in strobes]))


def _check_tx(spec: X3ProSpec, patched: bytes, orig: bytes, key: int,
              which: int, key_on: int, ident: int, patched_mode: bool,
              touch_ui: bool = True) -> tuple[bool, str]:
    image = patched if patched_mode else orig
    fn = spec.tx4 if which == 4 else spec.tx2
    label = "补丁版" if patched_mode else "原版(自证)"
    st_val = bytes([1, ident, key_on if (patched_mode and touch_ui) else 0, 3])
    res = _uc_run(spec, image, fn, regs={"mem": [(spec.settings, st_val)]},
                  key_on=key_on, touch_ui=touch_ui, ident=ident)
    if res["error"]:
        return False, "TX%d ID=%d 执行失败: %s" % (which, ident, res["error"])
    seq = res["seq"]
    body = [("fifo", which), ("strobe", 0x35), ("strobe", 0x3B), ("strobe", 0x36)]
    if not patched_mode:
        return seq == body, "TX%d ID=%-2d %s：原版单发（无 SYNC 写入）" % (which, ident, label)
    if key_on:
        priv = common.private_sync(key, ident)
        want = [("sync", priv)] + body
        if spec.dual_send:
            want += [("sync", _ord_sync(ident))] + body + [("sync", priv)]
        return seq == want, ("TX%d ID=%-2d %s(KEY^ID=0x%04X)：%s" % (which, ident, label, priv, _fmt(seq)))
    want = [("sync", _ord_sync(ident))] + body
    return seq == want, ("TX%d ID=%-2d %s(普通模式)：%s" % (which, ident, label, _fmt(seq)))


def _check_rf_pump_common(image: bytes, base: int, key: int,
                          rf_pump: int, rf_enq: int, write_reg: int, strobe: int,
                          gpio_write: int, settings: int, busy_flag: int,
                          rf_head_ram: int, rf_fifo: int, rf_dual_ram: int,
                          flag_ram: int, touch_ui: bool,
                          ident: int, key_on: int, pkt: bytes,
                          patched_mode: bool = True, dual_send: bool = True,
                          id99_mode: bool = False, ord_sync_override: int | None = None,
                          desc_prefix: str = "") -> tuple[bool, str]:
    """Unicorn 真实多 tick 执行 RF_ENQ + RF_PUMP 队列状态机，校验常亮灯等 4B 帧在 KEY^ID 下双发。"""
    from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_PC,
                                   UC_ARM_REG_SP, UC_ARM_REG_CPSR)

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, UC_RAM_SIZE)
    uc.mem_write(base, image)
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
    uc.mem_write(settings, bytes([1, ident & 0xFF, (key_on & 0xFF) if touch_ui else 0, 3]))
    if not id99_mode:
        uc.mem_write(flag_ram, bytes([key_on & 0xFF]))
    uc.mem_write(AR_ON_FLAG_RAM, b"\x00")
    uc.mem_write(busy_flag, b"\x00")
    uc.mem_write(rf_head_ram - 3, b"\x00\x00\x00\x00\x00")
    uc.mem_write(rf_dual_ram, b"\x00")

    seq: list[tuple] = []
    fifo_payloads: list[bytes] = []
    err = [None]

    def _hook(_u, address, _sz, _ud):
        if address == UC_SENTINEL:
            _u.emu_stop()
            return
        if address == write_reg:
            reg = _u.reg_read(UC_ARM_REG_R0) & 0xFF
            buf_ptr = _u.reg_read(UC_ARM_REG_R1)
            ln = _u.reg_read(UC_ARM_REG_R2)
            db = bytes(_u.mem_read(buf_ptr, ln)) if ln else b""
            if reg == 0x44 and ln == 2:
                seq.append(("sync", (db[0] << 8) | db[1]))
            elif reg == 0x7F:
                seq.append(("fifo", len(db)))
                fifo_payloads.append(db)
        elif address == strobe:
            seq.append(("strobe", _u.reg_read(UC_ARM_REG_R0) & 0xFF))
        elif address == gpio_write:
            pass
        else:
            return
        _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, _hook)

    def _call(entry: int, r0: int = 0, r1: int = 0, r2: int = 0, r3: int = 0) -> None:
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_R0, r0)
        uc.reg_write(UC_ARM_REG_R1, r1)
        uc.reg_write(UC_ARM_REG_R2, r2)
        uc.reg_write(UC_ARM_REG_R3, r3)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(entry | 1, 0, count=20000)

    try:
        _call(rf_enq, pkt[0], pkt[1], pkt[2], pkt[3])
        ticks = 0
        while ticks < 40:
            ticks += 1
            _call(rf_pump)
            head = uc.mem_read(rf_head_ram, 1)[0]
            tail = uc.mem_read(rf_head_ram + 1, 1)[0]
            state = uc.mem_read(rf_head_ram - 1, 1)[0]
            if head == tail and state == 0:
                break
    except UcError as exc:  # noqa: BLE001
        err[0] = "%s" % exc

    if err[0]:
        return False, "%sRF_PUMP(%s ID=%d KEY_ON=%d) 异常: %s" % (desc_prefix, pkt.hex(), ident, key_on, err[0])

    body = [("fifo", 4), ("strobe", 0x35), ("strobe", 0x3B), ("strobe", 0x36)]
    ord_s = ord_sync_override if ord_sync_override is not None else _ord_sync(ident)
    priv_s = common.private_sync(key, ident)
    head = uc.mem_read(rf_head_ram, 1)[0]
    tail = uc.mem_read(rf_head_ram + 1, 1)[0]
    dual_left = uc.mem_read(rf_dual_ram, 1)[0]

    if not patched_mode:
        ok = (seq == body and fifo_payloads == [pkt] and head == 1 and tail == 1)
        return ok, "%sRF_PUMP 原版[%s ID=%d]: %s" % (desc_prefix, pkt.hex(" "), ident, _fmt(seq))

    active = (ident == 99) if id99_mode else bool(key_on)
    if active:
        want = [("sync", priv_s)] + body
        want_fifo = [pkt]
        if dual_send:
            want += [("sync", ord_s)] + body + [("sync", priv_s)]
            want_fifo = [pkt, pkt]
        ok = (seq == want and fifo_payloads == want_fifo and head == 1 and tail == 1 and dual_left == 0)
        return ok, ("%sRF_PUMP 密钥双发[%s ID=%d KEY^ID=0x%04X]: %s"
                    % (desc_prefix, pkt.hex(" "), ident, priv_s, _fmt(seq)))

    if id99_mode:
        ok = (seq == body and fifo_payloads == [pkt] and head == 1 and tail == 1 and dual_left == 0)
    else:
        want = [("sync", ord_s)] + body
        ok = (seq == want and fifo_payloads == [pkt] and head == 1 and tail == 1 and dual_left == 0)
    return ok, ("%sRF_PUMP 普通[%s ID=%d SYNC=0x%04X]: %s"
                % (desc_prefix, pkt.hex(" "), ident, ord_s, _fmt(seq)))


def _check_button(spec: X3ProSpec, patched: bytes, key: int,
                  touch_ui: bool = True) -> list[tuple[bool, str]]:
    out: list[tuple[bool, str]] = []
    flag_ram = _effective_flag_ram(spec, touch_ui)
    priv5 = common.private_sync(key, 5)
    ord5 = _ord_sync(5)
    want_on_seq = [("sync", priv5), ("fifo", 2), ("strobe", 0x35),
                   ("strobe", 0x3B), ("strobe", 0x36)]
    want_off_seq = [("sync", ord5)]
    cases = [
        (False, "松开复位", {"key_on": 1, "cnt": 5, "latch": 1, "busy": 0},
         {"cnt": 0, "key_on": 1, "latch": 0, "busy": 0, "tx_buf": b"\x11\x22\x33\x44"},
         [], []),
        (True, "按下 #1", {"key_on": 0, "cnt": 0, "latch": 0, "busy": 0},
         {"cnt": 1, "key_on": 0, "latch": 0, "busy": 0, "tx_buf": b"\x11\x22\x33\x44"},
         [], []),
        (True, "按下 #34（0->1 开启+提示音帧 D5 00 @KEY^5）",
         {"key_on": 0, "cnt": spec.btn_ticks - 1, "latch": 0, "busy": 0},
         {"cnt": spec.btn_ticks, "key_on": 1, "latch": 1, "busy": 0, "tx_buf": b"\x11\x22\x33\x44"},
         want_on_seq, [bytes([0xD5, spec.beep_cmd])]),
        (True, "第 35 次（已 latch 无重复）",
         {"key_on": 1, "cnt": spec.btn_ticks, "latch": 1, "busy": 0},
         {"cnt": spec.btn_ticks, "key_on": 1, "latch": 1, "busy": 0, "tx_buf": b"\x11\x22\x33\x44"},
         [], []),
        (True, "再次长按 #34（1->0 静默+立即切回普通 SYNC）",
         {"key_on": 1, "cnt": spec.btn_ticks - 1, "latch": 0, "busy": 0},
         {"cnt": spec.btn_ticks, "key_on": 0, "latch": 1, "busy": 0, "tx_buf": b"\x11\x22\x33\x44"},
         want_off_seq, []),
        (True, "BUSY=1 时长按 #34（保护并发发送）",
         {"key_on": 0, "cnt": spec.btn_ticks - 1, "latch": 0, "busy": 1},
         {"cnt": spec.btn_ticks, "key_on": 1, "latch": 1, "busy": 1, "tx_buf": b"\x11\x22\x33\x44"},
         [], []),
    ]
    for pressed, desc, before, expect, want_seq, want_fifo in cases:
        mem = [
            (flag_ram, bytes([before["key_on"]])),
            (spec.btn_cnt_ram, int(before["cnt"]).to_bytes(2, "little")),
            (spec.btn_latch_ram, bytes([before["latch"]])),
            (spec.busy_flag, bytes([before["busy"]])),
        ]
        res = _uc_run(spec, patched, spec.keyscan_fn, regs={"mem": mem},
                      stop_at=spec.keyscan_resume, gpio_pressed=pressed,
                      key_on=before["key_on"], touch_ui=touch_ui, ident=5)
        if res["error"]:
            out.append((False, "按键 %s 执行失败: %s" % (desc, res["error"])))
            continue
        got = res["ram"]
        ok = (res["hit_stop"]
              and all(got[k] == v for k, v in expect.items())
              and res["seq"] == want_seq
              and res["fifo_payloads"] == want_fifo)
        out.append((ok, "按键 %s：KEY_ON=%d cnt=%d latch=%d busy=%d TX_BUF恢复=%s | RF=%s fifo=%s"
                    % (desc, got["key_on"], got["cnt"], got["latch"], got["busy"],
                       got["tx_buf"] == b"\x11\x22\x33\x44",
                       _fmt(res["seq"]) or "静默",
                       [p.hex() for p in res["fifo_payloads"]])))
    return out


def _read_utf16le_z(image: bytes, base: int, addr: int, max_chars: int = 32) -> str:
    o = addr - base
    if o < 0 or o + 2 > len(image):
        return ""
    raw = bytearray()
    for i in range(max_chars):
        if o + i * 2 + 2 > len(image):
            break
        cu = image[o + i * 2:o + i * 2 + 2]
        if cu == b"\x00\x00":
            break
        raw += cu
    return bytes(raw).decode("utf-16le", errors="replace")


def _check_tgfx_static(spec: X3ProSpec, patched: bytes) -> list[tuple[bool, str]]:
    out: list[tuple[bool, str]] = []
    o_on = _off(spec, spec.tgfx_idx_on_addr)
    o_off = _off(spec, spec.tgfx_idx_off_addr)
    idx_on = int.from_bytes(patched[o_on:o_on + 4], "little")
    idx_off = int.from_bytes(patched[o_off:o_off + 4], "little")
    addr_on = spec.tgfx_texts_base + idx_on * 2
    addr_off = spec.tgfx_texts_base + idx_off * 2
    txt_on = _read_utf16le_z(patched, spec.base, addr_on)
    txt_off = _read_utf16le_z(patched, spec.base, addr_off)
    inj_end = spec.inj_base + spec.inj_size
    out.append((txt_on == "KEY ON" and spec.inj_base <= addr_on < inj_end,
                "TouchGFX tid=%d 指向 0x%08X UTF-16LE=%r（期望 'KEY ON'）"
                % (spec.tgfx_tid_on, addr_on, txt_on)))
    out.append((txt_off == "KEY OFF" and spec.inj_base <= addr_off < inj_end,
                "TouchGFX tid=%d 指向 0x%08X UTF-16LE=%r（期望 'KEY OFF'）"
                % (spec.tgfx_tid_off, addr_off, txt_off)))
    cn_raw = bytes(patched[_off(spec, spec.menu_cn_addr):_off(spec, spec.menu_cn_addr) + len(spec.menu_cn_after)])
    en_raw = bytes(patched[_off(spec, spec.menu_en_addr):_off(spec, spec.menu_en_addr) + len(spec.menu_en_after)])
    out.append((cn_raw == spec.menu_cn_after,
                "设置菜单中文标题 0x%08X=%r（期望 '锁频模式'）"
                % (spec.menu_cn_addr, cn_raw.rstrip(b"\x00").decode("utf-8", errors="replace"))))
    out.append((en_raw == spec.menu_en_after,
                "设置菜单英文标题 0x%08X=%r（期望 'KEY Mode'）"
                % (spec.menu_en_addr, en_raw.rstrip(b"\x00").decode("ascii", errors="replace"))))
    return out


def check_touchgfx_fonts_and_texts_common(
    patched: bytes,
    base: int,
    tgfx_get_text: int,
    tgfx_texts_base: int,
    tgfx_indices_base: int,
    inj_base: int,
    inj_size: int,
    font_text_checks: list[tuple[int, str, str]],
    get_text_checks: list[tuple[int, int, str]] | None = None,
    verify_added_pixels: dict[int, str] | None = None,
) -> list[tuple[bool, str]]:
    """Unicorn 真机执行 GeneratedFont ctor + vt[2](getGlyph+getPixelData) + Texts::getText，零豆腐块实证。"""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_PC,
                                   UC_ARM_REG_SP, UC_ARM_REG_CPSR)

    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    gt_off = tgfx_get_text - base
    flash_lits = [
        int.from_bytes(patched[o:o + 4], "little")
        for o in range(gt_off - 0x28, gt_off, 4)
        if base + 0x100000 <= int.from_bytes(patched[o:o + 4], "little") < base + len(patched)
    ]
    tt_data = int.from_bytes(patched[flash_lits[-3] - base:flash_lits[-3] - base + 4], "little")

    font_init_fn = None
    for off in range(gt_off + 0x20, gt_off + 0x60, 2):
        insns = list(md.disasm(patched[off:off + 4], base + off))
        if insns and insns[0].mnemonic == "push" and "r4, lr" in insns[0].op_str:
            font_init_fn = base + off
            break
    font_ctors: list[int] = []
    for ins in md.disasm(patched[font_init_fn - base:font_init_fn - base + 0x180], font_init_fn):
        if ins.mnemonic == "bl":
            font_ctors.append(int(ins.op_str.lstrip("#"), 16))
        elif ins.mnemonic == "pop":
            break
    bls0 = [
        int(ins.op_str.lstrip("#"), 16)
        for ins in md.disasm(patched[font_ctors[0] - base:font_ctors[0] - base + 0x80], font_ctors[0])
        if ins.mnemonic == "bl"
    ]
    cxa_guard_acq = bls0[0]
    atexit_fn = bls0[2]
    cxa_guard_rel = bls0[3]

    # 解析 Texts::getText 的 RAM 指针槽（固定位于 tgfx_get_text + 0x14 / +0x18 字面量池，兼容首部被 b.w 挂钩）
    ram_ptrs = [
        int.from_bytes(patched[gt_off + 0x14:gt_off + 0x18], "little"),
        int.from_bytes(patched[gt_off + 0x18:gt_off + 0x1C], "little"),
    ]

    needed_fids = sorted({fid for fid, _, _ in font_text_checks}
                         | {tid_fid for _t, tid_fid, _s in (get_text_checks or [])}
                         | set((verify_added_pixels or {}).keys()))

    uc_f = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc_f.mem_map(UC_FLASH, UC_FLASH_SIZE)
    uc_f.mem_map(UC_RAM, 0x00040000)
    uc_f.mem_write(base, patched)
    uc_f.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))

    if len(ram_ptrs) == 2:
        uc_f.mem_write(ram_ptrs[0], struct.pack("<I", tgfx_indices_base))
        uc_f.mem_write(ram_ptrs[1], struct.pack("<I", tgfx_texts_base))

    def _h(_u, addr, _sz, _ud):
        if addr == UC_SENTINEL:
            _u.emu_stop()
            return
        if addr == cxa_guard_acq:
            _u.reg_write(UC_ARM_REG_R0, 1)
        elif addr in (atexit_fn, cxa_guard_rel):
            pass
        else:
            return
        _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

    uc_f.hook_add(UC_HOOK_CODE, _h)

    def _run_call(entry: int, r0: int = 0, r1: int = 0, r2: int = 0, r3: int = 0) -> int:
        uc_f.reg_write(UC_ARM_REG_SP, 0x20038000)
        uc_f.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc_f.reg_write(UC_ARM_REG_R0, r0)
        uc_f.reg_write(UC_ARM_REG_R1, r1)
        uc_f.reg_write(UC_ARM_REG_R2, r2)
        uc_f.reg_write(UC_ARM_REG_R3, r3)
        uc_f.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc_f.emu_start(entry | 1, 0, count=50000)
        return uc_f.reg_read(UC_ARM_REG_R0)

    out: list[tuple[bool, str]] = []
    # 1) 真机调用 Texts::getText 验证 tid -> UTF-16LE 字符串
    for tid, exp_fid, exp_txt in (get_text_checks or []):
        got_fid = patched[tt_data - base + tid * 2]
        ptr = _run_call(tgfx_get_text, 0, tid)
        got_txt = _read_utf16le_z(patched, base, ptr) if base <= ptr < base + len(patched) else ""
        ok = (got_fid == exp_fid and got_txt == exp_txt)
        out.append((ok, "Texts::getText(tid=%d) -> fid=%d(期望%d) @0x%08X=%r（期望 %r）"
                    % (tid, got_fid, exp_fid, ptr, got_txt, exp_txt)))

    # 2) 真机初始化每个 Font 对象并逐字符调用 ConstFont::getGlyph(vt[2]) + getPixelData
    font_objs: dict[int, tuple[int, int]] = {}
    for fid in needed_fids:
        obj = _run_call(font_ctors[fid])
        vt = int.from_bytes(uc_f.mem_read(obj, 4), "little")
        get_glyph_fn = int.from_bytes(patched[vt - base + 8:vt - base + 12], "little") & ~1
        font_objs[fid] = (obj, get_glyph_fn)

    tmp_pix_ptr = 0x20030000
    tmp_bpp_ptr = 0x20030004
    inj_end = inj_base + inj_size
    for fid, txt, tag in font_text_checks:
        obj, get_glyph_fn = font_objs[fid]
        miss = []
        bad_pix = []
        ng_bytes = bytes(uc_f.mem_read(obj + 8, 2))
        ng = int.from_bytes(ng_bytes, "little")
        for ch in txt:
            if ch in ("\n", "\r"):
                continue
            uc_f.mem_write(tmp_pix_ptr, b"\x00\x00\x00\x00")
            uc_f.mem_write(tmp_bpp_ptr, b"\x00")
            gptr = _run_call(get_glyph_fn, obj, ord(ch), tmp_pix_ptr, tmp_bpp_ptr)
            if gptr == 0:
                miss.append(ch)
                continue
            pptr = int.from_bytes(uc_f.mem_read(tmp_pix_ptr, 4), "little")
            if ch != " ":
                if not (base <= pptr < base + len(patched)):
                    bad_pix.append((ch, hex(pptr)))
                    continue
                gnode = bytes(patched[gptr - base:gptr - base + 14])
                w, h = gnode[6], gnode[7]
                pix_bytes = bytes(patched[pptr - base:pptr - base + ((w + 1) // 2) * h])
                if w == 0 or h == 0 or not any(pix_bytes):
                    bad_pix.append((ch, "empty"))
                elif verify_added_pixels and ch in verify_added_pixels.get(fid, ""):
                    if not (inj_base <= gptr < inj_end and inj_base <= pptr < inj_end):
                        bad_pix.append((ch, "not_in_cave"))
        ok = (not miss) and (not bad_pix)
        out.append((ok, "字形与像素实证 %s Font[%d] (%d字形): %r -> %s"
                    % (tag, fid, ng, txt,
                       "全部命中且像素有效(零豆腐块)" if ok else "miss=%r bad=%r" % (miss, bad_pix))))
    return out


def _measure_font_string_px(patched: bytes, base: int, tgfx_get_text: int,
                            fid: int, text: str) -> tuple[bool, int]:
    """解析 ROM 中真实 TouchGFX GeneratedFont 字形表，返回 (全字符命中, 精确渲染总像素宽)。"""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    gt_off = tgfx_get_text - base
    font_init_fn = None
    for off in range(gt_off + 0x20, gt_off + 0x60, 2):
        insns = list(md.disasm(patched[off:off + 4], base + off))
        if insns and insns[0].mnemonic == "push" and "r4, lr" in insns[0].op_str:
            font_init_fn = base + off
            break
    font_ctors: list[int] = []
    for ins in md.disasm(patched[font_init_fn - base:font_init_fn - base + 0x180], font_init_fn):
        if ins.mnemonic == "bl":
            font_ctors.append(int(ins.op_str.lstrip("#"), 16))
        elif ins.mnemonic == "pop":
            break
    ctor = font_ctors[fid]
    glist = None
    n = 0
    for ins in md.disasm(patched[ctor - base:ctor - base + 0x60], ctor):
        if ins.mnemonic in ("movs", "mov.w") and ins.op_str.startswith("r2, #"):
            n = int(ins.op_str.split("#")[1], 16)
        elif ins.mnemonic == "ldr" and ins.op_str.startswith("r1, [pc,"):
            pc4 = (ins.address + 4) & ~3
            imm = int(ins.op_str.split("#")[1].rstrip("]"), 16)
            v = struct.unpack_from("<I", patched, pc4 + imm - base)[0]
            if base + 0x100000 <= v < base + len(patched):
                glist = v
    if glist is None or n == 0:
        return False, 0
    adv_map: dict[int, int] = {}
    for k in range(n):
        _doff, u, _w, _h, _top, _left, adv = struct.unpack_from("<IHBBbbb", patched, glist - base + k * 14)
        adv_map[u] = adv
    total = 0
    for ch in text:
        if ord(ch) not in adv_map:
            return False, total
        total += adv_map[ord(ch)]
    return True, total


def _check_tgfx_glyphs(spec: X3ProSpec, patched: bytes,
                       touch_ui: bool = True, led_mgr: bool = True,
                       anti_replay: bool = True,
                       native_ttl: bool = False) -> list[tuple[bool, str]]:
    ex = spec.extras
    eff_ded_ui = bool(touch_ui and ex is not None and ex.sv_ctor_tail)
    eff_ar = bool(anti_replay and ex is not None and ex.freq_f2_tbl)
    nttl_spec = _native_ttl.get_spec(spec.device_id) if native_ttl else None
    eff_nttl_ui = bool(native_ttl and eff_ded_ui and nttl_spec is not None and nttl_spec.hs_spec is not None)

    font_checks: list[tuple[int, str, str]] = []
    added_pix: dict[int, str] = {}
    if touch_ui:
        font_checks += [
            (27, "KEY ON", "KEY ON (Font27)"),
            (27, "KEY OFF", "KEY OFF (Font27)"),
            (42, "KEY Mode", "独立第15项英文标题"),
            (43, "锁频模式", "独立第15项中文标题"),
        ]
        if eff_ded_ui and eff_ar:
            font_checks += [
                (43, "抗重放:关", "抗重放开关中文关"),
                (43, "抗重放:开", "抗重放开关中文开"),
                (27, "Anti-Replay: OFF", "抗重放开关英文OFF"),
                (27, "Anti-Replay: ON", "抗重放开关英文ON"),
            ]
            added_pix[43] = added_pix.get(43, "") + "抗放开:"
        if eff_nttl_ui and nttl_spec is not None:
            font_checks += [
                (43, nttl_spec.menu_cn, "独立第16项TTL协议中文标题"),
                (42, nttl_spec.menu_en, "独立第16项TTL协议英文标题"),
                (43, nttl_spec.stock_cn, "TTL协议标准原版中文"),
                (43, nttl_spec.native_cn, "TTL协议原版中文"),
                (27, nttl_spec.stock_en, "TTL协议标准原版英文"),
                (27, nttl_spec.native_en, "TTL协议原版英文"),
            ]
            added_pix[43] = added_pix.get(43, "") + nttl_spec.extra_cn_chars
        if ex is not None:
            font_checks.append((4, "CHKEY", "主屏TopBar KEY徽标"))
            added_pix[4] = "EKY"
    if ex is not None:
        font_checks += [
            (8, "-0123456789./", "Min.Power 1/128..1/8192与负小数菜单"),
            (16, "-0123456789.", "4位分母与负小数动态缩放字号"),
            (22, "v9.1.2", "固件版本号v9.1.2"),
            (44, "1.3024", "GroupCard大号功率"),
            (30, "1/0.9-", "GroupCard分数/小数"),
        ]
    get_text_checks: list[tuple[int, int, str]] = []
    if led_mgr:
        font_checks += [
            (43, "常亮灯管理", "常亮灯菜单中文"),
            (42, "LED Lamp Mgr", "常亮灯菜单英文"),
            (33, "LED常亮灯", "常亮灯选项中文"),
            (33, "闪光灯模式", "闪光灯选项中文"),
            (27, "LED Lamp", "常亮灯选项英文"),
            (27, "Flash Mode", "闪光灯选项英文"),
        ]
        get_text_checks = list(spec.fm_tids)
        added_pix[33] = "常亮"
        added_pix[43] = added_pix.get(43, "") + "常亮管理"
    return check_touchgfx_fonts_and_texts_common(
        patched, spec.base, spec.tgfx_get_text,
        spec.tgfx_texts_base, spec.tgfx_indices_base,
        spec.inj_base, spec.inj_size,
        font_checks, get_text_checks=get_text_checks,
        verify_added_pixels=(added_pix or None),
    )


def _check_led_mgr_menu(spec: X3ProSpec, patched: bytes) -> list[tuple[bool, str]]:
    out: list[tuple[bool, str]] = []
    cn_raw = bytes(patched[_off(spec, spec.fm_menu_cn_addr):_off(spec, spec.fm_menu_cn_addr) + 16])
    en_raw = bytes(patched[_off(spec, spec.fm_menu_en_addr):_off(spec, spec.fm_menu_en_addr) + 16])
    out.append((cn_raw == spec.fm_menu_cn_after,
                "常亮灯设置菜单中文 0x%08X=%r（期望 '常亮灯管理'）"
                % (spec.fm_menu_cn_addr, cn_raw.rstrip(b"\x00").decode("utf-8", errors="replace"))))
    out.append((en_raw == spec.fm_menu_en_after,
                "常亮灯设置菜单英文 0x%08X=%r（期望 'LED Lamp Mgr'）"
                % (spec.fm_menu_en_addr, en_raw.rstrip(b"\x00").decode("ascii", errors="replace"))))
    return out


def _check_pa_power(spec: X3ProSpec, patched: bytes, restored_factory: bool = True) -> list[tuple[bool, str]]:
    out: list[tuple[bool, str]] = []
    if restored_factory:
        # 原版引闪距离 100% 保留：dist=0(1-100m)->0xFF, dist=1(0-30m)->0x46, dist=2->0x50
        for dist, exp in ((0, b"\xff"), (1, b"\x46"), (2, b"\x50")):
            res = _uc_run(spec, patched, spec.pa_power_fn, arg_r0=dist, touch_ui=True)
            pa_vals = [val for reg, val in res["wreg_writes"] if reg == 0x3E]
            ok = (not res["error"]) and pa_vals == [exp]
            out.append((ok, "原版引闪距离 PA_POWER_FN(dist=%d) 100%%保留: PATABLE(0x3E)=%s（期望 %s）"
                        % (dist, [v.hex() for v in pa_vals], exp.hex())))
    else:
        for dist in (0, 1, 2):
            res = _uc_run(spec, patched, spec.pa_power_fn, arg_r0=dist, touch_ui=True)
            pa_vals = [val for reg, val in res["wreg_writes"] if reg == 0x3E]
            ok = (not res["error"]) and pa_vals == [b"\xff"]
            out.append((ok, "PA 发射功率 PA_POWER_FN(dist=%d): PATABLE(0x3E)=%s（期望 ff 满功率）"
                        % (dist, [v.hex() for v in pa_vals])))
    return out


def _check_dedicated_key_ui_and_dist(spec: X3ProSpec, patched: bytes, key: int,
                                     anti_replay: bool = True,
                                     native_ttl: bool = False) -> list[tuple[bool, str]]:
    """Unicorn 真实执行独立第 15(/16) 项设置入口、多模 SetView_DistanceView、抗重放行与开机持久化清洗。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)

    ex = spec.extras
    assert ex is not None
    eff_ar = bool(anti_replay and ex.freq_f2_tbl)
    eff_nttl = bool(native_ttl and _native_ttl.is_enabled_device(spec.device_id))
    out: list[tuple[bool, str]] = []

    # 1) 静态验证原版引闪距离标题 100% 未被劫持，且滚动底距已扩展至 y=1514 / y=1614
    cn_raw = bytes(patched[_off(spec, spec.menu_cn_addr):_off(spec, spec.menu_cn_addr) + len(spec.menu_cn_orig)])
    en_raw = bytes(patched[_off(spec, spec.menu_en_addr):_off(spec, spec.menu_en_addr) + len(spec.menu_en_orig)])
    sp_val = struct.unpack_from("<I", patched, _off(spec, ex.sv_spacer_lit))[0]
    exp_sp = 0x064E0000 if eff_nttl else 0x05EA0000
    out.append((cn_raw == spec.menu_cn_orig and en_raw == spec.menu_en_orig,
                "原版「引闪距离 / Trigger Dist」菜单标题 100%%保留未占用 (%r / %r)"
                % (cn_raw.rstrip(b"\x00").decode("utf-8", errors="replace"),
                   en_raw.rstrip(b"\x00").decode("ascii", errors="replace"))))
    out.append((sp_val == exp_sp,
                "SetView 滚动底距 spacer=0x%08X（y=%d，保证底部扩展项完整可见）" % (sp_val, sp_val >> 16)))

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, 0x40000)
    uc.mem_map(0x20180000, 0x10000)
    uc.mem_write(spec.base, patched)
    sentinel = 0x2003E000
    stack_top = 0x2003FF00
    uc.mem_write(sentinel, bytes.fromhex("fee7"))

    def _read_u16(va: int) -> str:
        raw = bytes(uc.mem_read(va, 40))
        chars = []
        for i in range(0, len(raw), 2):
            v = raw[i] | (raw[i + 1] << 8)
            if v == 0:
                break
            chars.append(chr(v))
        return "".join(chars)

    # 2) SetView::ctor 尾部 + SetView::setupScreen 尾部（中/英双语实证）
    sv_view = 0x20020000
    sv_item = sv_view + 0x5800
    sv_calls: list[tuple] = []

    def _hk_sv(_u, addr, _sz, _ud):
        if addr == ex.sv_item_ctor:
            sv_calls.append(("item_ctor", _u.reg_read(UC_ARM_REG_R0)))
        elif addr == ex.sv_scroll_add:
            sv_calls.append(("scroll_add", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
        elif addr == ex.sv_item_set_icon:
            sv_calls.append(("set_icon", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
        elif addr == ex.sv_item_set_cid:
            sv_calls.append(("set_cid", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
        elif addr == ex.inv_fn:
            sv_calls.append(("inv", _u.reg_read(UC_ARM_REG_R0)))
        else:
            return
        _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

    h_sv = uc.hook_add(UC_HOOK_CODE, _hk_sv)
    try:
        # 2a) SetView::ctor tail
        uc.mem_write(sv_view, b"\x00" * 0x5C00)
        uc.mem_write(sv_view + 0x154, struct.pack("<I", 0x080BAA24))  # 模拟 item1 的 ClickListener<SetView_Item> 虚表
        uc.mem_write(KEY_TICK_CACHE_RAM, bytes([1]))
        sp_init = stack_top - 8
        uc.mem_write(sp_init, struct.pack("<II", 0xCAFEBABE, sentinel | 1))
        uc.reg_write(UC_ARM_REG_SP, sp_init)
        uc.reg_write(UC_ARM_REG_R4, sv_view)
        uc.reg_write(UC_ARM_REG_R3, sv_view + 0x5000)
        uc.reg_write(UC_ARM_REG_R2, 0)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.sv_ctor_tail | 1, sentinel, count=10000)
        ret_this = uc.reg_read(UC_ARM_REG_R0)
        item_vt = struct.unpack("<I", uc.mem_read(sv_item, 4))[0]
        item_xy = struct.unpack("<I", uc.mem_read(sv_item + 4, 4))[0]
        item_touch = uc.mem_read(sv_item + 0x24, 1)[0]
        item_cb = struct.unpack("<I", uc.mem_read(sv_item + 0x3D4, 4))[0]
        item_ca = struct.unpack("<I", uc.mem_read(sv_item + 0x3DC, 4))[0]
        tick_cache = uc.mem_read(KEY_TICK_CACHE_RAM, 1)[0]
        ctor_ok = (
            ret_this == sv_view
            and item_vt == 0x080BAA24
            and item_touch == 1
            and item_ca == 0
            and tick_cache == 0xFF
            and item_xy == 0x058E000A
            and item_cb == sv_view + 0x5750
            and ("item_ctor", sv_item) in sv_calls
            and ("scroll_add", sv_view + 0x98, sv_item) in sv_calls
        )
        out.append((ctor_ok, "SetView::ctor 独立第15项构造: item=0x%08X vt=0x%08X touch=%d xy=(%d,%d) cb=0x%08X cache=0x%02X scroll_add=%s"
                    % (sv_item, item_vt, item_touch, item_xy & 0xFFFF, item_xy >> 16, item_cb, tick_cache,
                       ("scroll_add", sv_view + 0x98, sv_item) in sv_calls)))

        # 2b) SetView::setupScreen 真实尾部指令段 -> inj_sv_setup_tail (CN=0, EN=1)
        #     从原版末尾收尾指令前起跑（S 版含 0x0808BE40 `add.w r4, r4, #0x3000`，其余含 6 条 strb [r5,...]），
        #     确保任何编译器寄存器分配差异都会在 Unicorn 中立即暴露！
        sv_setup_pre = ex.sv_setup_tail - (0x24 if ex.sv_setup_r4_delta else 0x1A)
        for lang_v, exp_cn, exp_en, exp_vis_cn, exp_vis_en in (
            (0, "锁频模式", "", 1, 0),
            (1, "", "KEY Mode", 0, 1),
        ):
            sv_calls.clear()
            uc.mem_write(sv_item, b"\x00" * 0x3E0)
            uc.mem_write(ex.g_sys_cfg + 9, bytes([lang_v]))
            sp_s = stack_top - 0x24 - 36
            uc.mem_write(sp_s + 0x24 + 32, struct.pack("<I", sentinel | 1))
            uc.reg_write(UC_ARM_REG_SP, sp_s)
            uc.reg_write(UC_ARM_REG_R4, sv_view)
            uc.reg_write(UC_ARM_REG_R5, sv_view + 0x3000)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(sv_setup_pre | 1, sentinel, count=20000)
            got_cn = _read_u16(sv_item + 0x3AC)
            got_en = _read_u16(sv_item + 0x384)
            v_en = uc.mem_read(sv_item + 0x1B1, 1)[0]
            v_cn = uc.mem_read(sv_item + 0x1FD, 1)[0]
            ok_st = (
                ("set_icon", sv_item, 2) in sv_calls
                and ("set_cid", sv_item, 17) in sv_calls
                and ("inv", sv_item + 0x18C) in sv_calls
                and ("inv", sv_item + 0x1D8) in sv_calls
                and v_cn == exp_vis_cn and v_en == exp_vis_en
                and (got_cn == exp_cn if lang_v == 0 else got_en == exp_en)
            )
            out.append((ok_st, "SetView::setupScreen(%s, r4_delta=0x%X): cid=17 icon=2 item=0x%08X vis=(cn:%d,en:%d) txt=%r"
                        % ("中文" if lang_v == 0 else "English", ex.sv_setup_r4_delta, sv_item, v_cn, v_en,
                           got_cn if lang_v == 0 else got_en)))
    finally:
        uc.hook_del(h_sv)

    # 3) SetView::click 分流：cid=17 -> KEY_PAGE=1 & 跳转 cid=5 (SetView_DistanceView)；cid=5 -> KEY_PAGE=0 & 走原版引闪距离
    clk_ok = True
    for cid, exp_page, exp_stop in (
        (17, 1, ex.sv_click2_va & ~1),
        (5, 0, ex.sv_sw_va + 4),
    ):
        uc.mem_write(KEY_PAGE_FLAG_RAM, bytes([1 - exp_page]))
        uc.mem_write(KEY_UI_READY_RAM, b"\x01")
        uc.mem_write(KEY_DIST_ENC_REQ_RAM, b"\x02")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_R3, cid)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.sv_sw_va | 1, exp_stop, count=200)
        pc_end = uc.reg_read(UC_ARM_REG_PC) & ~1
        pg = uc.mem_read(KEY_PAGE_FLAG_RAM, 1)[0]
        rdy = uc.mem_read(KEY_UI_READY_RAM, 1)[0]
        req = uc.mem_read(KEY_DIST_ENC_REQ_RAM, 1)[0]
        if pc_end != exp_stop or pg != exp_page or rdy != 0 or req != 0:
            clk_ok = False
    out.append((clk_ok, "SetView::click 双模分流: cid=17->KEY_PAGE=1(SetView_DistanceView), cid=5->KEY_PAGE=0(原版引闪距离)"))

    # 4) SetView_DistanceView::setupScreen + refresh + handleClickEvent 双模端到端实证
    d_view = 0x20020000
    d_pres = 0x20010000
    d_model = 0x20010100
    d_evt = 0x20010400
    uc.mem_write(d_view, b"\x00" * 0x2C00)
    uc.mem_write(d_view + 0x3C, struct.pack("<I", d_pres))
    uc.mem_write(d_pres, struct.pack("<III", spec.ui_dist_presenter_vtbl, 0, d_model))
    uc.mem_write(d_model, b"\x00" * 0x220)
    # 初始化原型 TextAreaWithOneWildcard (ta_proto)、Row 0 ClickListener 虚表/回调 与 Check Image (0x678)
    uc.mem_write(d_view + 0x98, struct.pack("<I", 0x080B4BD0))
    uc.mem_write(d_view + 0x358, struct.pack("<I", d_view + 0x25FC))
    uc.mem_write(d_view + ex.dist_ta_proto, struct.pack("<I", 0x080B7777))
    uc.mem_write(d_view + 0x678, struct.pack("<I", 0x080B8888))
    uc.mem_write(d_view + 0x678 + 0x28, struct.pack("<H", 0x007E))
    uc.mem_write(d_view + 0x655, b"\x01")
    uc.mem_write(d_view + 0x6C9, b"\x01")
    uc.mem_write(spec.settings, bytes([0, 5, 0, 3]))
    uc.mem_write(DEDICATED_KEY_ON_RAM, b"\x00")
    uc.mem_write(AR_ON_FLAG_RAM, b"\x00")
    uc.mem_write(FORCE_SAVE_RAM, b"\x00")
    uc.mem_write(KEY_PAGE_FLAG_RAM, b"\x01")
    uc.mem_write(KEY_UI_READY_RAM, b"\x00")
    uc.mem_write(ex.g_sys_cfg + 9, b"\x00")   # 中文

    d_calls: list[tuple] = []
    def _hk_dist(_u, addr, _sz, _ud):
        if addr == ex.di_ctor_fn:
            d_calls.append(("di_ctor", _u.reg_read(UC_ARM_REG_R0)))
        elif addr == ex.di_setid_fn:
            d_calls.append(("di_setid", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
        elif addr == ex.inv_fn:
            d_calls.append(("inv", _u.reg_read(UC_ARM_REG_R0)))
        elif addr in (spec.write_reg, spec.strobe, spec.delay_us, spec.gpio_write, spec.screen_click_fn) or (ex.delay_us_tim and addr == ex.delay_us_tim):
            pass
        elif addr == spec.radio_wake:
            _u.mem_write(spec.busy_flag, b"\x01")
        else:
            return
        _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

    h_d = uc.hook_add(UC_HOOK_CODE, _hk_dist)
    try:
        # 4a) KEY_PAGE=1 setupScreen tail -> 隐藏 0-30m/1-100m, 挂载 KEY ON/OFF (+ 抗重放 Row 2)
        sp_d = stack_top - 8
        uc.mem_write(sp_d, struct.pack("<II", 0xCAFEBABE, sentinel | 1))
        uc.reg_write(UC_ARM_REG_SP, sp_d)
        uc.reg_write(UC_ARM_REG_R4, d_view)
        uc.reg_write(UC_ARM_REG_R3, 0)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.dist_setup_tail | 1, sentinel, count=40000)

        h0 = uc.mem_read(d_view + 0x655, 1)[0]
        h1 = uc.mem_read(d_view + 0x6C9, 1)[0]
        s_row0 = _read_u16(struct.unpack("<I", uc.mem_read(d_view + 0x2640 + 0x48, 4))[0])
        s_row1 = _read_u16(struct.unpack("<I", uc.mem_read(d_view + 0x2690 + 0x48, 4))[0])
        rdy = uc.mem_read(KEY_UI_READY_RAM, 1)[0]
        ok_dsu = (h0 == 0 and h1 == 0 and s_row0 == "KEY ON" and s_row1 == "KEY OFF" and rdy == 1)
        row2_info = "no_ar"
        if eff_ar:
            r2_vt = struct.unpack("<I", uc.mem_read(d_view + 0x2700, 4))[0]
            r2_touch = uc.mem_read(d_view + 0x2700 + 0x24, 1)[0]
            r2_cb = struct.unpack("<I", uc.mem_read(d_view + 0x2700 + 0x2C0, 4))[0]
            r2_ca = struct.unpack("<I", uc.mem_read(d_view + 0x2700 + 0x2C8, 4))[0]
            r2_tid_cn = struct.unpack("<H", uc.mem_read(d_view + 0x2A00 + 0x2C, 2))[0]
            r2_str_cn = _read_u16(struct.unpack("<I", uc.mem_read(d_view + 0x2A00 + 0x48, 4))[0])
            r2_chk = uc.mem_read(d_view + 0x29D0 + 0x25, 1)[0]
            ok_dsu = ok_dsu and (
                ("di_ctor", d_view + 0x2700) in d_calls
                and ("di_setid", d_view + 0x2700, 3) in d_calls
                and r2_vt == 0x080B4BD0 and r2_touch == 1 and r2_ca == 0 and r2_cb == d_view + 0x25FC
                and r2_tid_cn == ex.f43_wc_tid and r2_str_cn == "抗重放:关" and r2_chk == 0
            )
            row2_info = "%r(vt=0x%08X,touch=%d,tid=%d,chk=%d)" % (r2_str_cn, r2_vt, r2_touch, r2_tid_cn, r2_chk)
        out.append((ok_dsu, "独立 KEY Mode 页面 setupScreen: 隐藏原距离=(%d,%d) Row0=%r Row1=%r Row2=%s"
                    % (h0, h1, s_row0, s_row1, row2_info)))

        # 4b) KEY_PAGE=1 点击 Row 0 (cid=1 -> KEY ON), Row 1 (cid=2 -> KEY OFF), Row 2 (cid=3 -> 抗重放翻转)
        uc.mem_write(d_evt, b"\x00\x00\x00\x00\x01\x00\x00\x00\x00\x00")
        uc.mem_write(spec.busy_flag, b"\x00")

        def _click_row(cid: int) -> None:
            uc.mem_write(d_view + 0x2621, bytes([cid, 0]))
            uc.mem_write(FORCE_SAVE_RAM, b"\x00")
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
            uc.reg_write(UC_ARM_REG_R0, d_view)
            uc.reg_write(UC_ARM_REG_R1, d_evt)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(spec.ui_dist_click_fn | 1, sentinel, count=40000)

        _click_row(1)
        k1 = uc.mem_read(DEDICATED_KEY_ON_RAM, 1)[0]
        fs1 = uc.mem_read(FORCE_SAVE_RAM, 1)[0]
        st2_after_k1 = uc.mem_read(spec.settings + spec.dist_off, 1)[0]
        chk0_k1 = uc.mem_read(d_view + 0x69D, 1)[0]
        chk1_k1 = uc.mem_read(d_view + 0x711, 1)[0]
        _click_row(2)
        k0 = uc.mem_read(DEDICATED_KEY_ON_RAM, 1)[0]
        fs0 = uc.mem_read(FORCE_SAVE_RAM, 1)[0]
        ok_kclk = (k1 == 1 and fs1 == 1 and st2_after_k1 == 0 and chk0_k1 == 1 and chk1_k1 == 0 and k0 == 0 and fs0 == 1)
        out.append((ok_kclk, "独立 KEY Mode 点击 KEY ON/OFF: KEY_ON=%d->%d FORCE_SAVE=(%d,%d) 原SETTINGS[2]=%d(未污染!)"
                    % (k1, k0, fs1, fs0, st2_after_k1)))

        if eff_ar:
            # 中文下点击抗重放 0->1，再切英文下验证 'Anti-Replay: ON'，再点回 1->0 验证 'Anti-Replay: OFF'
            _click_row(3)
            ar1 = uc.mem_read(AR_ON_FLAG_RAM, 1)[0]
            fs_ar1 = uc.mem_read(FORCE_SAVE_RAM, 1)[0]
            s_cn_on = _read_u16(struct.unpack("<I", uc.mem_read(d_view + 0x2A00 + 0x48, 4))[0])
            chk_ar1 = uc.mem_read(d_view + 0x29D0 + 0x25, 1)[0]
            uc.mem_write(ex.g_sys_cfg + 9, b"\x01")  # 切换英文
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
            uc.reg_write(UC_ARM_REG_R0, d_view)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(ex.dist_ref_fn | 1, sentinel, count=20000)
            s_en_on = _read_u16(struct.unpack("<I", uc.mem_read(d_view + 0x2A00 + 0x48, 4))[0])
            t_en_on = struct.unpack("<H", uc.mem_read(d_view + 0x2A00 + 0x2C, 2))[0]
            _click_row(3)
            ar0 = uc.mem_read(AR_ON_FLAG_RAM, 1)[0]
            s_en_off = _read_u16(struct.unpack("<I", uc.mem_read(d_view + 0x2A00 + 0x48, 4))[0])
            chk_ar0 = uc.mem_read(d_view + 0x29D0 + 0x25, 1)[0]
            ok_arui = (
                ar1 == 1 and fs_ar1 == 1 and s_cn_on == "抗重放:开" and chk_ar1 == 1
                and s_en_on == "Anti-Replay: ON" and t_en_on == ex.fdist_wc_tid
                and ar0 == 0 and s_en_off == "Anti-Replay: OFF" and chk_ar0 == 0
            )
            out.append((ok_arui, "KEY 选框内「抗重放」开关实证: CN=%r(chk=%d) | EN=%r->%r(chk=%d, tid=%d)"
                        % (s_cn_on, chk_ar1, s_en_on, s_en_off, chk_ar0, t_en_on)))

        # 4c) KEY_PAGE=0 原版 Trigger Dist 点击：写入 SETTINGS[2] 与 model，完全不碰 DEDICATED_KEY_ON_RAM!
        uc.mem_write(KEY_PAGE_FLAG_RAM, b"\x00")
        uc.mem_write(DEDICATED_KEY_ON_RAM, b"\x00")
        uc.mem_write(spec.settings, bytes([0, 5, 0, 3]))
        _click_row(1)   # 原版 0-30m -> SETTINGS[2]=1
        st2_dist = uc.mem_read(spec.settings + spec.dist_off, 1)[0]
        k_untouched = uc.mem_read(DEDICATED_KEY_ON_RAM, 1)[0]
        # 同时验证 dist_get 在 KEY_PAGE=0 读 SETTINGS[2]=1，在 KEY_PAGE=1 读 DEDICATED_KEY_ON_RAM=0
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, d_pres)
        uc.reg_write(UC_ARM_REG_R1, 2)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.dist_get_fn | 1, sentinel, count=10000)
        dg0 = uc.reg_read(UC_ARM_REG_R0)
        uc.mem_write(KEY_PAGE_FLAG_RAM, b"\x01")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, d_pres)
        uc.reg_write(UC_ARM_REG_R1, 2)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.dist_get_fn | 1, sentinel, count=10000)
        dg1 = uc.reg_read(UC_ARM_REG_R0)
        ok_orig_dist = (st2_dist == 1 and k_untouched == 0 and dg0 == 1 and dg1 == 0)
        out.append((ok_orig_dist, "原版 Trigger Dist (KEY_PAGE=0) 100%%隔离实证: SETTINGS[2]=%d, KEY_ON=%d, get=(%d vs %d)"
                    % (st2_dist, k_untouched, dg0, dg1)))
    finally:
        uc.hook_del(h_d)

    # 5) unpack_settings 开机清洗与 Epoch 推进实证
    # 场景 A: 全擦除 0xFF -> KEY_ON=0, AR_ON=0, AR_SEQ=0, EPOCH=1, TICK_CACHE=0xFF, r4=0x20000D38
    uc.mem_write(DEDICATED_KEY_ON_RAM, b"\xff")
    uc.mem_write(AR_ON_FLAG_RAM, b"\xff")
    uc.mem_write(AR_EPOCH_RAM, b"\xff\xff")
    uc.mem_write(AR_SEQ_RAM, b"\x2a")
    uc.mem_write(FORCE_SAVE_RAM, b"\x00")
    uc.mem_write(KEY_TICK_CACHE_RAM, b"\x00")
    uc.reg_write(UC_ARM_REG_SP, stack_top)
    uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
    uc.reg_write(UC_ARM_REG_R4, 0)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.emu_start(ex.unpack_settings | 1, ex.unpack_settings + 4, count=500)
    a_k = uc.mem_read(DEDICATED_KEY_ON_RAM, 1)[0]
    a_ar = uc.mem_read(AR_ON_FLAG_RAM, 1)[0]
    a_ep = struct.unpack("<H", uc.mem_read(AR_EPOCH_RAM, 2))[0]
    a_seq = uc.mem_read(AR_SEQ_RAM, 1)[0]
    a_tc = uc.mem_read(KEY_TICK_CACHE_RAM, 1)[0]
    a_r4 = uc.reg_read(UC_ARM_REG_R4)
    ok_upk_a = (a_k == 0 and a_tc == 0xFF and a_r4 == SHADOW_RAM
                and (not eff_ar or (a_ar == 0 and a_ep == 1 and a_seq == 0)))
    # 场景 B: 已开启 AR_ON=1, EPOCH=5 -> 开机自动推进 EPOCH=6 且 FORCE_SAVE=1
    ok_upk_b = True
    b_ep = 5
    b_fs = 0
    if eff_ar:
        uc.mem_write(DEDICATED_KEY_ON_RAM, b"\x01")
        uc.mem_write(AR_ON_FLAG_RAM, b"\x01")
        uc.mem_write(AR_EPOCH_RAM, struct.pack("<H", 5))
        uc.mem_write(FORCE_SAVE_RAM, b"\x00")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.unpack_settings | 1, ex.unpack_settings + 4, count=500)
        b_ep = struct.unpack("<H", uc.mem_read(AR_EPOCH_RAM, 2))[0]
        b_fs = uc.mem_read(FORCE_SAVE_RAM, 1)[0]
        ok_upk_b = (b_ep == 6 and b_fs == 1 and uc.mem_read(DEDICATED_KEY_ON_RAM, 1)[0] == 1)
    out.append((ok_upk_a and ok_upk_b,
                "开机 unpack_settings 持久化实证: 擦除清洗(k=%d,ar=%d,ep=%d,seq=%d,r4=0x%08X) | 重启推进(ep=5->%d,save=%d)"
                % (a_k, a_ar, a_ep, a_seq, a_r4, b_ep, b_fs)))

    # 6) SetView 第 15 项 & SetView_DistanceView 双模完整旋钮交互实证
    if ex.enc_state_ram and ex.sv_hl_bl:
        # 6a) Encoder_Inc page=1 上限 13 -> 14 (或启用 native_ttl 时 15) 实证
        p1_inc_vals = []
        for start_idx in (12, 13, 14):
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_R3, start_idx + 1)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(ex.enc_inc_p1_cmp | 1, ex.enc_inc_p1_cmp + 6, count=20)
            p1_inc_vals.append(uc.reg_read(UC_ARM_REG_R3))
        exp_p1_inc = [13, 14, 15] if eff_nttl else [13, 14, 14]
        out.append((p1_inc_vals == exp_p1_inc,
                    "SetView 旋钮上限 Encoder_Inc(page=1): 12->%d, 13->%d, 14->%d（支持选中底部扩展项）"
                    % tuple(p1_inc_vals)))

        # 6b) SetView::vt+0x34 旋钮高亮与自动滚动实证（idx=14 高亮 item15 并带 r2=14 跳 scroll；idx=3 清扩展项并走原版 tbb）
        hl_calls: list[tuple] = []

        def _hk_svhl(_u, addr, _sz, _ud):
            if addr == ex.sv_item_setsel:
                hl_calls.append((_u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
                _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

        h_svhl = uc.hook_add(UC_HOOK_CODE, _hk_svhl)
        try:
            sp_hl = stack_top - 0x40
            # idx=14, focused=1
            hl_calls.clear()
            uc.mem_write(sp_hl + 0x18, struct.pack("<II", 1, 14))
            uc.reg_write(UC_ARM_REG_SP, sp_hl)
            uc.reg_write(UC_ARM_REG_R0, sv_view + 0x2054)
            uc.reg_write(UC_ARM_REG_R1, 0)
            uc.reg_write(UC_ARM_REG_R5, sv_view)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(ex.sv_hl_bl | 1, ex.sv_hl_bl + 0x2E, count=200)
            pc_14 = uc.reg_read(UC_ARM_REG_PC) & ~1
            r2_14 = uc.reg_read(UC_ARM_REG_R2)
            exp_hl14 = (
                [(sv_view + 0x2054, 0), (sv_item, 0), (_native_ttl.TTL_ITEM_RAM, 0), (sv_item, 1)]
                if eff_nttl else [(sv_view + 0x2054, 0), (sv_item, 0), (sv_item, 1)]
            )
            ok_hl14 = (pc_14 == ex.sv_hl_bl + 0x2E and r2_14 == 14 and hl_calls == exp_hl14)
            # idx=3, focused=1 -> 清扩展项后跳原版 tbb
            hl_calls.clear()
            uc.mem_write(sp_hl + 0x18, struct.pack("<II", 1, 3))
            uc.reg_write(UC_ARM_REG_SP, sp_hl)
            uc.reg_write(UC_ARM_REG_R0, sv_view + 0x2054)
            uc.reg_write(UC_ARM_REG_R1, 0)
            uc.reg_write(UC_ARM_REG_R5, sv_view)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(ex.sv_hl_bl | 1, ex.sv_hl_bl + 0x10, count=200)
            pc_3 = uc.reg_read(UC_ARM_REG_PC) & ~1
            r2_3 = uc.reg_read(UC_ARM_REG_R2)
            exp_hl3 = (
                [(sv_view + 0x2054, 0), (sv_item, 0), (_native_ttl.TTL_ITEM_RAM, 0)]
                if eff_nttl else [(sv_view + 0x2054, 0), (sv_item, 0)]
            )
            ok_hl3 = (pc_3 == ex.sv_hl_bl + 0x10 and r2_3 == 3 and hl_calls == exp_hl3)
            out.append((ok_hl14 and ok_hl3,
                        "SetView 旋钮高亮 vt+0x34 实证: idx=14 高亮 item15+滚动(r2=%d) | idx=3 清 item15 走原版 tbb"
                        % r2_14))
        finally:
            uc.hook_del(h_svhl)

        # 6c) Encoder_Click page=1 旋钮按下确认：idx=14 -> KEY_PAGE=1 & page=7 且全程跑完 enc_clk_p1_tail 清零旋钮状态；idx=4 -> KEY_PAGE=0 走原版引闪距离
        p1_clk_fn = struct.unpack_from("<I", patched, _off(spec, ex.enc_clk_p1_slot))[0] & ~1
        page_ram = 0x20000087
        uc.mem_write(page_ram, b"\x01")
        uc.mem_write(ex.enc_state_ram, bytes([1, 14]))
        uc.mem_write(ex.enc_sub_ram, b"\x01")
        uc.mem_write(KEY_PAGE_FLAG_RAM, b"\x00")
        uc.mem_write(KEY_UI_READY_RAM, b"\x01")
        uc.mem_write(KEY_DIST_ENC_REQ_RAM, b"\x02")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_R0, page_ram)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(p1_clk_fn | 1, ex.enc_clk_ret, count=200)
        ok_ec1_14 = (
            (uc.reg_read(UC_ARM_REG_PC) & ~1) == ex.enc_clk_ret
            and uc.mem_read(page_ram, 1)[0] == 7
            and uc.mem_read(KEY_PAGE_FLAG_RAM, 1)[0] == 1
            and uc.mem_read(KEY_UI_READY_RAM, 1)[0] == 0
            and uc.mem_read(KEY_DIST_ENC_REQ_RAM, 1)[0] == 0
            and struct.unpack("<H", uc.mem_read(ex.enc_state_ram, 2))[0] == 0
            and uc.mem_read(ex.enc_sub_ram, 1)[0] == 0
        )
        # idx=4 (原版引闪距离)
        uc.mem_write(ex.enc_state_ram, bytes([0, 4]))
        uc.mem_write(KEY_PAGE_FLAG_RAM, b"\x01")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_R0, page_ram)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(p1_clk_fn | 1, ex.enc_clk_p1_orig & ~1, count=200)
        ok_ec1_4 = (
            (uc.reg_read(UC_ARM_REG_PC) & ~1) == (ex.enc_clk_p1_orig & ~1)
            and uc.mem_read(KEY_PAGE_FLAG_RAM, 1)[0] == 0
            and uc.reg_read(UC_ARM_REG_R0) == page_ram
        )
        out.append((ok_ec1_14 and ok_ec1_4,
                    "SetView 旋钮按下确认 Encoder_Click(page=1): idx=14->KEY Mode(page=7) | idx=4->原版引闪距离(KEY_PAGE=0)"))

        # 6d) SetView_DistanceView 旋钮上限 (Encoder_Inc page=7) + Row 2 高亮 (vt+0x38) 实证
        if eff_ar:
            p7_inc_fn = struct.unpack_from("<I", patched, _off(spec, ex.enc_inc_p7_slot))[0] & ~1
            uc.mem_write(ex.enc_sub_ram, b"\x00")
            # KEY_PAGE=1: 0->1->2->2
            uc.mem_write(KEY_PAGE_FLAG_RAM, b"\x01")
            uc.mem_write(ex.enc_state_ram, bytes([0, 0]))
            p7_seq = []
            for _ in range(3):
                uc.reg_write(UC_ARM_REG_SP, stack_top)
                uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
                uc.emu_start(p7_inc_fn | 1, ex.enc_inc_ret, count=200)
                p7_seq.append(uc.mem_read(ex.enc_state_ram + 1, 1)[0])
            # KEY_PAGE=0: 走原版 enc_inc_p7_orig
            uc.mem_write(KEY_PAGE_FLAG_RAM, b"\x00")
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(p7_inc_fn | 1, ex.enc_inc_p7_orig & ~1, count=200)
            ok_p7_orig = (uc.reg_read(UC_ARM_REG_PC) & ~1) == (ex.enc_inc_p7_orig & ~1)

            # DistanceView::vt+0x38 Row 2 高亮实证
            dhl_calls: list[tuple] = []

            def _hk_dvhl(_u, addr, _sz, _ud):
                if addr == ex.di_setsel_fn:
                    dhl_calls.append((_u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
                    _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

            h_dvhl = uc.hook_add(UC_HOOK_CODE, _hk_dvhl)
            try:
                dhl_calls.clear()
                uc.mem_write(KEY_PAGE_FLAG_RAM, b"\x01")
                uc.mem_write(KEY_UI_READY_RAM, b"\x01")
                sp_dhl = stack_top - 24
                uc.mem_write(sp_dhl, struct.pack("<IIIIII", 0, 0, 0, 0, 0, sentinel | 1))
                uc.reg_write(UC_ARM_REG_SP, sp_dhl)
                uc.reg_write(UC_ARM_REG_R0, d_view + 0x364)
                uc.reg_write(UC_ARM_REG_R1, 0)
                uc.reg_write(UC_ARM_REG_R4, d_view + 0x364)
                uc.reg_write(UC_ARM_REG_R5, 2)
                uc.reg_write(UC_ARM_REG_R6, 1)
                uc.reg_write(UC_ARM_REG_R7, d_view + 0x98)
                uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
                uc.emu_start(ex.dist_hl_bl2 | 1, sentinel, count=200)
                ok_dhl2 = (dhl_calls == [(d_view + 0x364, 0), (d_view + 0x2700, 0), (d_view + 0x2700, 1)])
            finally:
                uc.hook_del(h_dvhl)
            out.append((p7_seq == [1, 2, 2] and ok_p7_orig and ok_dhl2,
                        "KEY Mode 子页旋钮滚动与高亮实证: idx 0->%s(原版隔离=%s) Row2高亮=%s"
                        % (p7_seq, ok_p7_orig, ok_dhl2)))

        # 6e) Encoder_Click page=7 + DistanceView::handleTickEvent 串联：KEY ON / KEY OFF / 抗重放切换，零污染 SETTINGS[2]！
        p7_clk_fn = struct.unpack_from("<I", patched, _off(spec, ex.enc_clk_p7_slot))[0] & ~1
        dv_tick_fn = struct.unpack_from("<I", patched, _off(spec, ex.dist_tick_slot))[0] & ~1
        uc.mem_write(spec.settings, bytes([0, 5, 0, 3]))
        uc.mem_write(DEDICATED_KEY_ON_RAM, b"\x00")
        uc.mem_write(AR_ON_FLAG_RAM, b"\x00")
        uc.mem_write(KEY_PAGE_FLAG_RAM, b"\x01")
        uc.mem_write(KEY_UI_READY_RAM, b"\x01")
        uc.mem_write(KEY_DIST_ENC_REQ_RAM, b"\x00")
        uc.mem_write(spec.busy_flag, b"\x00")
        h_d2 = uc.hook_add(UC_HOOK_CODE, _hk_dist)
        try:
            def _enc_confirm(idx_v: int) -> None:
                uc.mem_write(ex.enc_state_ram, bytes([0, idx_v]))
                uc.mem_write(FORCE_SAVE_RAM, b"\x00")
                uc.reg_write(UC_ARM_REG_SP, stack_top)
                uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
                uc.emu_start(p7_clk_fn | 1, ex.enc_clk_ret, count=200)
                uc.reg_write(UC_ARM_REG_SP, stack_top)
                uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
                uc.reg_write(UC_ARM_REG_R0, d_view)
                uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
                uc.emu_start(dv_tick_fn | 1, sentinel, count=40000)

            _enc_confirm(0)   # KEY ON
            ek1 = uc.mem_read(DEDICATED_KEY_ON_RAM, 1)[0]
            efs1 = uc.mem_read(FORCE_SAVE_RAM, 1)[0]
            est2_1 = uc.mem_read(spec.settings + spec.dist_off, 1)[0]
            _enc_confirm(1)   # KEY OFF
            ek0 = uc.mem_read(DEDICATED_KEY_ON_RAM, 1)[0]
            ear1 = 0
            if eff_ar:
                _enc_confirm(2)  # 抗重放 0 -> 1
                ear1 = uc.mem_read(AR_ON_FLAG_RAM, 1)[0]
            # KEY_PAGE=0 原版 Trigger Dist 旋钮按下应跳原版 enc_clk_p7_orig
            uc.mem_write(KEY_PAGE_FLAG_RAM, b"\x00")
            uc.mem_write(ex.enc_state_ram, bytes([0, 0]))
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(p7_clk_fn | 1, ex.enc_clk_p7_orig & ~1, count=200)
            ok_p7c_orig = (uc.reg_read(UC_ARM_REG_PC) & ~1) == (ex.enc_clk_p7_orig & ~1)
            ok_e7 = (ek1 == 1 and efs1 == 1 and est2_1 == 0 and ek0 == 0
                     and (not eff_ar or ear1 == 1) and ok_p7c_orig
                     and uc.mem_read(KEY_DIST_ENC_REQ_RAM, 1)[0] == 0)
            out.append((ok_e7,
                        "KEY Mode 子页旋钮确认+GUI Tick 实证: KEY_ON=%d->%d AR=%d FORCE_SAVE=%d SETTINGS[2]=%d(零污染!) 原版隔离=%s"
                        % (ek1, ek0, ear1, efs1, est2_1, ok_p7c_orig)))
        finally:
            uc.hook_del(h_d2)

    return out


def _check_anti_replay_tx(spec: X3ProSpec, patched: bytes, key: int,
                          touch_ui: bool = True, tx_id: int = 0) -> list[tuple[bool, str]]:
    """Unicorn 端到端实证三层抗重放发射：TX4 / TX2 / RF_PUMP / 64闪 Epoch 进位 + unpack_secure_frame 100% 验签！"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)

    ex = spec.extras
    assert ex is not None and ex.freq_f2_tbl
    flag_ram = _effective_flag_ram(spec, touch_ui)
    prearm = _native_ttl.get_spec(spec.device_id).prearm_flag_ram
    out: list[tuple[bool, str]] = []

    def _run_ar_case(entry: int, ch_idx: int, ident: int, payload4: bytes,
                     epoch: int, seq_in: int, is_pump: bool = False,
                     init_phy_cache: int = 0, ar_on: int = 1, key_on: int = 1) -> dict:
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(UC_FLASH, UC_FLASH_SIZE)
        uc.mem_map(UC_RAM, UC_RAM_SIZE)
        uc.mem_write(spec.base, patched)
        uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
        uc.mem_write(spec.settings, bytes([ch_idx & 0x1F, ident & 0xFF, 0, 3]))
        uc.mem_write(flag_ram, bytes([key_on]))
        uc.mem_write(AR_ON_FLAG_RAM, bytes([ar_on]))
        uc.mem_write(AR_EPOCH_RAM, struct.pack("<H", epoch))
        uc.mem_write(AR_SEQ_RAM, bytes([seq_in & 0x3F]))
        uc.mem_write(AR_PHY_CACHE_RAM, struct.pack("<I", init_phy_cache))
        uc.mem_write(FORCE_SAVE_RAM, b"\x00")
        uc.mem_write(spec.busy_flag, b"\x00")
        uc.mem_write(spec.rf_dual_ram, b"\x00")
        uc.mem_write(spec.tx_buf, payload4)
        if entry == ex.prearm_fn:
            uc.mem_write(prearm, b"\x28")
        uc.mem_write(spec.rf_head_ram - 3, b"\x00\x00\x00\x00\x00")

        wregs: list[tuple[int, bytes]] = []
        fifos: list[bytes] = []
        syncs: list[int] = []
        strobes: list[int] = []
        delays: list[int] = []
        ar_dly_addrs = {spec.delay_us}
        if ex.delay_us_tim:
            ar_dly_addrs.add(ex.delay_us_tim)

        def _hk(_u, addr, _sz, _ud):
            if addr == UC_SENTINEL:
                _u.emu_stop()
                return
            if addr == spec.write_reg:
                reg = _u.reg_read(UC_ARM_REG_R0) & 0xFF
                bp = _u.reg_read(UC_ARM_REG_R1)
                ln = _u.reg_read(UC_ARM_REG_R2)
                dat = bytes(_u.mem_read(bp, ln)) if ln else b""
                wregs.append((reg, dat))
                if reg == 0x44 and ln == 2:
                    syncs.append((dat[0] << 8) | dat[1])
                elif reg == 0x7F:
                    fifos.append(dat)
            elif addr == spec.strobe:
                strobes.append(_u.reg_read(UC_ARM_REG_R0) & 0xFF)
            elif addr == spec.radio_wake:
                _u.mem_write(spec.busy_flag, b"\x01")
            elif addr in ar_dly_addrs:
                delays.append(_u.reg_read(UC_ARM_REG_R0) & 0xFFFF)
            elif addr == spec.gpio_write:
                pass
            else:
                return
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, _hk)

        def _call(fn: int, r0=0, r1=0, r2=0, r3=0) -> None:
            uc.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            uc.reg_write(UC_ARM_REG_R0, r0)
            uc.reg_write(UC_ARM_REG_R1, r1)
            uc.reg_write(UC_ARM_REG_R2, r2)
            uc.reg_write(UC_ARM_REG_R3, r3)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(fn | 1, 0, count=200000)

        if is_pump:
            _call(spec.rf_enq, payload4[0], payload4[1], payload4[2], payload4[3])
            _call(spec.rf_pump)
        else:
            _call(entry)

        return {
            "wregs": wregs,
            "fifos": fifos,
            "syncs": syncs,
            "strobes": strobes,
            "delays": delays,
            "prearm": uc.mem_read(prearm, 1)[0],
            "phy_cache_after": struct.unpack("<I", uc.mem_read(AR_PHY_CACHE_RAM, 4))[0],
            "epoch_after": struct.unpack("<H", uc.mem_read(AR_EPOCH_RAM, 2))[0],
            "seq_after": uc.mem_read(AR_SEQ_RAM, 1)[0],
            "force_save": uc.mem_read(FORCE_SAVE_RAM, 1)[0],
            "busy": uc.mem_read(spec.busy_flag, 1)[0],
            "tail": uc.mem_read(spec.rf_head_ram + 1, 1)[0],
        }

    # 校验 CC2500 物理层反制 + 温缓存低延迟 + 12B SPECK 验签（TX4 / TX2 / RF_PUMP + 64 闪进位）
    cases = [
        ("TX4(CH1,ID=5)", spec.tx4, 0, 5, b"\xa9\x00\xd1\x32", 7, 3, False),
        ("TX2(CH16,ID=37)", spec.tx2, 15, 37, b"\xd5\x09\x00\x00", 12, 19, False),
        ("RF_PUMP(CH32,ID=99)", spec.rf_pump, 31, 99, b"\xa9\x05\xd8\x38", 20, 63, True),
    ]
    for tag, fn, ch_idx, ident, payload4, ep, sq, is_pump in cases:
        r = _run_ar_case(fn, ch_idx, ident, payload4, ep, sq, is_pump=is_pump, init_phy_cache=0)
        exp_payload = payload4[:2] + b"\x00\x00" if fn == spec.tx2 else payload4
        exp_ctr = ((ep << 6) | sq) & 0xFFFFFF
        want_cache = ((ch_idx & 0x1F) << 16) | ((ident & 0x7F) << 8) | 0xA5
        # 1) 严格纯单发 + 12B 长度 + unpack_secure_frame 100% 验签通过
        dec = (antireplay.unpack_secure_frame(key, r["fifos"][0], channel=ch_idx + 1, rf_id=ident)
               if len(r["fifos"]) == 1 else {"ok": False, "reason": "fifo_cnt_%d" % len(r["fifos"])})
        # 2) 冷路径：首次校准一次 CC2500 物理层反制寄存器并登记温缓存（发完不再二次 SCAL 还原）
        orig_f2 = patched[_off(spec, ex.freq_f2_tbl) + ch_idx]
        orig_f1 = patched[_off(spec, ex.freq_f1_tbl) + ch_idx]
        orig_f0 = patched[_off(spec, ex.freq_f0_tbl) + ch_idx]
        ar_f2, ar_f1, ar_f0 = antireplay.apply_cc2500_freq_offset(orig_f2, orig_f1, orig_f0, key)
        pktctrl_seq = [d[0] for reg, d in r["wregs"] if reg == 0x08]
        pktlen_seq = [d[0] for reg, d in r["wregs"] if reg == 0x06]
        f2_seq = [d[0] for reg, d in r["wregs"] if reg == 0x0D]
        f1_seq = [d[0] for reg, d in r["wregs"] if reg == 0x0E]
        f0_seq = [d[0] for reg, d in r["wregs"] if reg == 0x0F]
        cc_ok = (
            r["syncs"] == [common.private_sync(key, ident)]
            and pktctrl_seq == [0x40]
            and pktlen_seq == [12]
            and f2_seq == [ar_f2]
            and f1_seq == [ar_f1]
            and f0_seq == [ar_f0]
            and r["strobes"].count(0x33) == 1
            and r["phy_cache_after"] == want_cache
            and r["busy"] == 0
        )
        # 3) 滚动计数推进 & 64 闪进位检验
        if sq == 63:
            ctr_adv_ok = (r["seq_after"] == 0 and r["epoch_after"] == ep + 1 and r["force_save"] == 1)
        else:
            ctr_adv_ok = (r["seq_after"] == sq + 1 and r["epoch_after"] == ep and r["force_save"] == 0)
        if is_pump:
            ctr_adv_ok = ctr_adv_ok and (r["tail"] == 1)
        ok = (
            len(r["fifos"]) == 1
            and dec.get("ok") is True
            and dec.get("payload4") == exp_payload
            and dec.get("ctr") == exp_ctr
            and dec.get("tx_id") == (tx_id & 3)
            and cc_ok and ctr_adv_ok
        )
        out.append((ok, "抗重放 %s: 纯单发12B=%s SPECK验签=%s(ctr=%d,tx_id=%d) WHITE/PKTLEN12/频偏+温缓存=%s 进位(ep=%d,seq=%d,save=%d)"
                    % (tag, len(r["fifos"]) == 1 and len(r["fifos"][0]) == 12, dec.get("ok"),
                       dec.get("ctr", -1), dec.get("tx_id", -1), cc_ok,
                       r["epoch_after"], r["seq_after"], r["force_save"])))

    # 校验热路径零 SCAL 极速引闪（支持 1/250s 全速同步）+ 退出 AR 懒还原原版 PHY + hotshoe_prearm 守卫
    w_ch, w_id = 15, 37
    want_c = ((w_ch & 0x1F) << 16) | ((w_id & 0x7F) << 8) | 0xA5
    r_warm = _run_ar_case(spec.tx2, w_ch, w_id, b"\xd5\x19\x00\x00", 12, 20, init_phy_cache=want_c)
    dec_w = antireplay.unpack_secure_frame(key, r_warm["fifos"][0], channel=w_ch + 1, rf_id=w_id) if len(r_warm["fifos"]) == 1 else {"ok": False}
    warm_ok = (
        len(r_warm["fifos"]) == 1
        and dec_w.get("ok") is True
        and dec_w.get("payload4") == b"\xd5\x19\x00\x00"
        and r_warm["strobes"] == [0x35, 0x3B, 0x36]   # 零 SCAL！直接 STX -> SFTX -> SIDLE
        and r_warm["syncs"] == []
        and [reg for reg, _ in r_warm["wregs"]] == [0x7F]
        and r_warm["delays"] == [900]
        and r_warm["phy_cache_after"] == want_c
    )
    r_rst = _run_ar_case(spec.tx2, w_ch, w_id, b"\xd5\x19\x00\x00", 12, 21, init_phy_cache=want_c, ar_on=0, key_on=0)
    orig_f2 = patched[_off(spec, ex.freq_f2_tbl) + w_ch]
    orig_f1 = patched[_off(spec, ex.freq_f1_tbl) + w_ch]
    orig_f0 = patched[_off(spec, ex.freq_f0_tbl) + w_ch]
    rst_ok = (
        r_rst["phy_cache_after"] == 0
        and [d[0] for reg, d in r_rst["wregs"] if reg == 0x08] == [0x00]
        and [d[0] for reg, d in r_rst["wregs"] if reg == 0x06] == [4]
        and [d[0] for reg, d in r_rst["wregs"] if reg == 0x0D] == [orig_f2]
        and [d[0] for reg, d in r_rst["wregs"] if reg == 0x0E] == [orig_f1]
        and [d[0] for reg, d in r_rst["wregs"] if reg == 0x0F] == [orig_f0]
        and 0x33 in r_rst["strobes"]
    )
    pre_ok = True
    if ex.prearm_fn:
        r_pre_ar = _run_ar_case(ex.prearm_fn, w_ch, w_id, b"\x00\x00\x00\x00", 12, 21, init_phy_cache=want_c, ar_on=1, key_on=1)
        r_pre_dual = _run_ar_case(ex.prearm_fn, w_ch, w_id, bytes(4), 12, 21, init_phy_cache=0, ar_on=0, key_on=1)
        r_pre_off = _run_ar_case(ex.prearm_fn, w_ch, w_id, b"\x00\x00\x00\x00", 12, 21, init_phy_cache=want_c, ar_on=0, key_on=0)
        pre_ok = (
            r_pre_ar["wregs"] == [] and r_pre_dual["wregs"] == []
            and r_pre_dual["prearm"] == 0
            and r_pre_ar["prearm"] == 0 and r_pre_off["prearm"] == 0x32
            and r_pre_ar["phy_cache_after"] == want_c
            and r_pre_off["phy_cache_after"] == 0
            and any(reg == 0x06 and d == b"\x01" for reg, d in r_pre_off["wregs"])
        )
    out.append((
        warm_ok and rst_ok and pre_ok,
        "抗重放 1/250s 温缓存极速同步实证: 热路径零SCAL直发(strobes=%s,delay=%s)=%s | 退AR懒恢复原版PHY=%s | hotshoe_prearm守卫=%s"
        % ([hex(x) for x in r_warm["strobes"]], r_warm["delays"], warm_ok, rst_ok, pre_ok),
    ))
    return out


# ===========================================================================
# 共享 Unicorn 联合验证：主屏 KEY 徽标 / 功率 1/1024~1/1~1.1/1(含动态缩放) / led_prog+KEY^ID
# ===========================================================================
def check_topbar_key_common(patched: bytes, base: int, ex: X3ProExtras,
                            tgfx_get_text: int, tgfx_texts_base: int,
                            tgfx_indices_base: int, flag_ram: int) -> list[tuple[bool, str]]:
    """Unicorn 实证主屏左上角 KEY 锁定指示：getText('CH'<->'KEY') + TopBar 几何/颜色 + handleTickEvent 实时联动。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR,
                                   UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)

    out: list[tuple[bool, str]] = []
    # 1) ModelListener vtable 100% 保持原版未劫持；改由 Screen1_1View::handleTickEvent 实时同步 TopBar！
    got_ml = struct.unpack_from("<I", patched, ex.ml_dist_slot - base)[0]
    out.append((got_ml == ex.ml_dist_orig,
                "ModelListener[0x%08X]=0x%08X（100%%保持原版未劫持）" % (ex.ml_dist_slot, got_ml)))

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, 0x40000)
    uc.mem_write(base, patched)
    sentinel = 0x2003E000
    stack_top = 0x2003FF00
    uc.mem_write(sentinel, bytes.fromhex("fee7"))

    if ex.tick_slot:
        tick_fn = struct.unpack_from("<I", patched, ex.tick_slot - base)[0] & ~1
        # 1a) KEY_ON 变化 (0 -> 1)：尾跳 ex.topbar_fn
        uc.mem_write(flag_ram, b"\x01")
        uc.mem_write(KEY_TICK_CACHE_RAM, b"\x00")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, 0x20028000)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(tick_fn | 1, ex.topbar_fn, count=200)
        hit_tb = ((uc.reg_read(UC_ARM_REG_PC) & ~1) == ex.topbar_fn
                  and uc.mem_read(KEY_TICK_CACHE_RAM, 1)[0] == 1)
        # 1b) KEY_ON 未变 (1 == 1)：快速路径直接 bx lr 返回 sentinel
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, 0x20028000)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(tick_fn | 1, sentinel, count=200)
        fast_ret = ((uc.reg_read(UC_ARM_REG_PC) & ~1) == sentinel)
        out.append((hit_tb and fast_ret,
                    "主屏 handleTickEvent 实时同步 TopBar: 变化触发vt[47]=%s, 无变化快速返回=%s"
                    % (hit_tb, fast_ret)))

    ptr_idx_ram = struct.unpack_from("<I", patched, (tgfx_get_text + 0x14) - base)[0]
    ptr_txt_ram = struct.unpack_from("<I", patched, (tgfx_get_text + 0x18) - base)[0]
    uc.mem_write(ptr_idx_ram, struct.pack("<I", tgfx_indices_base))
    uc.mem_write(ptr_txt_ram, struct.pack("<I", tgfx_texts_base))

    def _read_u16_str(va: int) -> str:
        raw = bytes(uc.mem_read(va, 24))
        chars = []
        for i in range(0, len(raw), 2):
            v = raw[i] | (raw[i + 1] << 8)
            if v == 0:
                break
            chars.append(chr(v))
        return "".join(chars)

    def _run_get_text(tid: int, key_on: int) -> str:
        uc.mem_write(flag_ram, bytes([key_on & 0xFF]))
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_R1, tid)
        uc.emu_start(tgfx_get_text | 1, sentinel, count=2000)
        ptr = uc.reg_read(UC_ARM_REG_R0)
        return _read_u16_str(ptr)

    s_off = _run_get_text(ex.tid_ch, 0)
    s_on = _run_get_text(ex.tid_ch, 1)
    out.append((s_off == "CH" and s_on == "KEY",
                "主屏 Texts::getText(tid=%d): KEY_ON=0 -> %r，KEY_ON=1 -> %r"
                % (ex.tid_ch, s_off, s_on)))

    # 2) TopBar 尾跳 hook（从 topbar_inv_bw 起步，停在 topbar_inv_tgt）
    tb_obj = 0x20028000
    for key_on, exp_xy, exp_w, exp_lc, exp_nc, tag in (
        (1, 0x000F0002, 44, 0xFFFFCC00, 0xFFFFCC00, "KEY_ON=1 金黄KEY"),
        (0, 0x000F000E, 31, 0xFFFAF7F7, 0xFFFFFFFF, "KEY_ON=0 恢复原版白色CH"),
    ):
        uc.mem_write(tb_obj, b"\x00" * 0x100)
        uc.mem_write(flag_ram, bytes([key_on]))
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.reg_write(UC_ARM_REG_R0, tb_obj)
        uc.emu_start(ex.topbar_inv_bw | 1, ex.topbar_inv_tgt, count=2000)
        pc_end = uc.reg_read(UC_ARM_REG_PC) & ~1
        got_xy = struct.unpack("<I", uc.mem_read(tb_obj + 0xA8, 4))[0]
        got_w = struct.unpack("<H", uc.mem_read(tb_obj + 0xAC, 2))[0]
        got_lc = struct.unpack("<I", uc.mem_read(tb_obj + 0xD4, 4))[0]
        got_nc = struct.unpack("<I", uc.mem_read(tb_obj + 0x88, 4))[0]
        hit_inv = (pc_end == ex.topbar_inv_tgt)
        ok = (hit_inv and uc.reg_read(UC_ARM_REG_R0) == tb_obj
              and got_xy == exp_xy and got_w == exp_w
              and got_lc == exp_lc and got_nc == exp_nc)
        out.append((ok, "主屏 TopBar(%s): xy=0x%08X w=%d lblCol=0x%08X numCol=0x%08X inv=%s"
                    % (tag, got_xy, got_w, got_lc, got_nc, hit_inv)))
    return out


def check_power_ext_common(patched: bytes, base: int, ex: X3ProExtras,
                           tgfx_get_text: int = 0,
                           min_power: str = "1024",
                           overdrive_level: str = "1.1") -> list[tuple[bool, str]]:
    """Unicorn 实证可定制 M 档功率拓展 1/256..1/8192 & 1/1..1.3/1 + Min.Power 滚轮 + 开机/预设防回退 + v9.1.2。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)

    mp_str, n_stops, max_pwr, od_lv, overdrive_en = _resolve_x3pro_power_opts(min_power, overdrive_level)
    od_main = "1.3" if od_lv == "1.3" else ("1.1" if overdrive_en else "1")
    od_dec = "10.3" if od_lv == "1.3" else ("10.1" if overdrive_en else "10.0")
    od_gl = "1.3/1" if od_lv == "1.3" else ("1.1/1" if overdrive_en else "1/1")
    top_code = 0xFE if overdrive_en else 0x00

    out: list[tuple[bool, str]] = []
    # 0) 静态检查固件版本号 v9.1.2 及真实 Font[22] 宽度（指针重指模式下同时断言原版 ver_addr 尾合并串完好）
    if ex.ver_addr and ex.ver_orig:
        ver_px_ok = True
        ver_px = 0
        if tgfx_get_text:
            ver_px_ok, ver_px = _measure_font_string_px(patched, base, tgfx_get_text, 22, "v9.1.2")
        if ex.ver_ptr_addr:
            ptr_va = struct.unpack_from("<I", patched, ex.ver_ptr_addr - base)[0]
            got_ver = (
                bytes(patched[ptr_va - base:ptr_va - base + 8])
                if base <= ptr_va <= base + len(patched) - 8
                else b""
            )
            orig_intact = bytes(patched[ex.ver_addr - base:ex.ver_addr - base + len(ex.ver_orig)]) == ex.ver_orig
            out.append((
                got_ver == FW_VER_BRAND and orig_intact and ver_px_ok and ver_px <= 126,
                "固件版本号指针 0x%08X->0x%08X=%r（原版尾合并串 0x%08X 完好=%s，Font[22]宽 %dpx <= 126px）"
                % (ex.ver_ptr_addr, ptr_va, got_ver.rstrip(b"\x00").decode("ascii", errors="replace"),
                   ex.ver_addr, orig_intact, ver_px),
            ))
        else:
            got_ver = bytes(patched[ex.ver_addr - base:ex.ver_addr - base + 8])
            out.append((got_ver == FW_VER_BRAND and ver_px_ok and ver_px <= 126,
                        "固件版本号 0x%08X=%r（期望 'v9.1.2'，Font[22]实测宽 %dpx <= 126px）"
                        % (ex.ver_addr, got_ver.rstrip(b"\x00").decode("ascii", errors="replace"), ver_px)))

    if ex.step_wheel_n_addr:
        got_wn = patched[ex.step_wheel_n_addr - base]
        out.append((got_wn == n_stops * 2,
                    "SetView_StepBase Min.Power 滚轮项数 = %d（期望 %d，覆盖 1/128..1/%s 与小数）"
                    % (got_wn, n_stops * 2, mp_str)))

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, 0x40000)
    uc.mem_write(base, patched)
    sentinel = 0x2003E000
    stack_top = 0x2003FF00
    uc.mem_write(sentinel, bytes.fromhex("fee7"))

    def _call(fn: int, r0=0, r1=0, r2=0, r3=0, sp_args: tuple[int, ...] = (), max_n: int = 20000) -> int:
        sp = stack_top - len(sp_args) * 4
        for idx, val in enumerate(sp_args):
            uc.mem_write(sp + idx * 4, struct.pack("<I", val & 0xFFFFFFFF))
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R2, r2 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R3, r3 & 0xFFFFFFFF)
        uc.emu_start(fn | 1, sentinel, count=max_n)
        return uc.reg_read(UC_ARM_REG_R0)

    # 从原版 movs r3,#0 开始执行初始化片段，验证只改变语言，邻接设置不受影响。
    uc.mem_write(ex.g_sys_cfg + 8, b"\xff\xff\xa5")
    uc.emu_start((ex.default_lang_store - 34) | 1, ex.default_lang_store + 4, count=32)
    default_ok = bytes(uc.mem_read(ex.g_sys_cfg + 8, 3)) == b"\x00\x00\xa5"
    # 原版 unpack_syscfg 的首条指令为 ldr r3,[pc,#0x70]，从其字面量解析存档缓冲区。
    unpack = ex.unpack_syscfg_cmp - 0x14
    assert bytes(uc.mem_read(unpack, 2)) == b"\x1c\x4b"
    saved = struct.unpack("<I", uc.mem_read(((unpack + 4) & ~3) + 0x70, 4))[0] + 0xB5
    restored = []
    for lang, brightness in ((1, 0), (0, 100), (0xFF, 0xFF)):
        uc.mem_write(saved + 3, bytes([brightness]))
        uc.mem_write(saved + 9, bytes([lang]))
        uc.mem_write(ex.g_sys_cfg, b"\xa5" * 10)
        _call(unpack, 0xB5, ex.g_sys_cfg)
        restored.append((uc.mem_read(ex.g_sys_cfg + 9, 1)[0], uc.mem_read(ex.g_sys_cfg + 3, 1)[0]))
    out.append((default_ok and restored == [(1, 0), (0, 100), (0, 50)],
                "X3 Pro 初始化默认中文，开机恢复语言和亮度（英文/中文/无效值）: %r" % restored))

    # 八个 12 B 系统配置槽紧邻 g_sys_cfg 之前。用相反语言逐槽执行原版应用函数，
    # 同时核对相邻字节和全部 16 组的功率，防止只跳过整个预设复制。
    preset_ok = 0
    for slot in range(8):
        slot_cfg = ex.g_sys_cfg - (8 - slot) * 12
        slot_groups = ex.g_groups - (8 - slot) * 160
        for lang, brightness in ((0, 100), (1, 0)):
            cfg = bytes([1, 80, 1, 50, 0, 1, 2, 0, 1, 1 - lang])
            uc.mem_write(slot_cfg, cfg)
            uc.mem_write(ex.g_sys_cfg, b"\xa5" * 11)
            uc.mem_write(ex.g_sys_cfg + 3, bytes([brightness]))
            uc.mem_write(ex.g_sys_cfg + 9, bytes([lang]))
            powers = bytes(10 + slot + idx + 20 * lang for idx in range(16))
            for idx, power in enumerate(powers):
                uc.mem_write(slot_groups + 10 * idx + 1, bytes([power]))
            _call(ex.preset_apply, slot)
            expected = cfg[:3] + bytes([brightness]) + cfg[4:9] + bytes([lang, 0xA5])
            preset_ok += int(uc.reg_read(UC_ARM_REG_PC) == sentinel
                             and uc.mem_read(ex.g_sys_cfg, 11) == expected
                             and uc.mem_read(slot_cfg, 10) == cfg
                             and uc.mem_read(ex.g_groups, 160)[1::10] == powers)
    out.append((preset_ok == 16, "预设 P1..P8 保留当前语言与亮度、恢复分组与拍摄设置: %d/16" % preset_ok))

    def _read_u16(va: int) -> str:
        raw = bytes(uc.mem_read(va, 24))
        res = []
        for i in range(0, len(raw), 2):
            v = raw[i] | (raw[i + 1] << 8)
            if v == 0:
                break
            res.append(chr(v))
        return "".join(res)

    # 1) 核心旋钮 PWR_ADJ：验证 0.1 EV 和 0.3 EV 下 1/min_power <-> 1/1 <-> top_code 完整不跳档
    def _adj_step(step_mode: int, min_p: int, cur_p: int, delta: int) -> int:
        uc.mem_write(ex.g_sys_cfg, bytes([0, min_p, step_mode, 0]))
        uc.mem_write(ex.g_groups, bytes([0, cur_p]) + b"\x00" * 8)
        _call(ex.pwr_adj, 0, delta & 0xFFFFFFFF)
        return uc.mem_read(ex.g_groups + 1, 1)[0]

    seq_01 = [
        _adj_step(1, max_pwr, 0x01, +1),
        _adj_step(1, max_pwr, 0x00, +1),
        _adj_step(1, max_pwr, 0xFE, +1),
        _adj_step(1, max_pwr, 0xFE, -1),
        _adj_step(1, max_pwr, 0x00, -1),
        _adj_step(1, max_pwr, max_pwr - 10, -10),
        _adj_step(1, max_pwr, max_pwr, -1),
    ]
    exp_01 = [0x00, top_code, top_code, 0x00, 0x01, max_pwr, max_pwr]
    out.append((seq_01 == exp_01,
                "功率步进 PWR_ADJ (0.1 EV, 1/%s~%s): %s（期望 %s）"
                % (mp_str, od_gl, [hex(x) for x in seq_01], [hex(x) for x in exp_01])))

    seq_03 = [
        _adj_step(0, max_pwr, 0x03, +1),
        _adj_step(0, max_pwr, 0x00, +1),
        _adj_step(0, max_pwr, 0xFE, -1),
        _adj_step(0, max_pwr, 0x00, -1),
        _adj_step(0, max_pwr, max_pwr - 10, -3),
        _adj_step(0, max_pwr, max_pwr, -1),
    ]
    exp_03 = [0x00, top_code, 0x00, 0x03, max_pwr, max_pwr]
    out.append((seq_03 == exp_03,
                "功率步进 PWR_ADJ (0.3 EV, 1/%s~%s): %s（期望 %s）"
                % (mp_str, od_gl, [hex(x) for x in seq_03], [hex(x) for x in exp_03])))

    # 2) Model::setGroupParam (sgp_cmp) 范围验收
    sgp_res = {}
    for val in (0x00, 0x50, max_pwr, max_pwr + 1, 0xFD, 0xFE, 0xFF):
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.reg_write(UC_ARM_REG_R3, val)
        stop_hit = [0]

        def _hk_sgp(_uc, addr, _sz, _ud):
            if addr in (ex.sgp_cmp + 4, ex.sgp_rej):
                stop_hit[0] = addr
                _uc.emu_stop()

        h1 = uc.hook_add(UC_HOOK_CODE, _hk_sgp)
        try:
            uc.emu_start(ex.sgp_cmp | 1, sentinel, count=100)
        finally:
            uc.hook_del(h1)
        sgp_res[val] = (stop_hit[0] == ex.sgp_cmp + 4)
    exp_sgp = {0x00: True, 0x50: True, max_pwr: True, max_pwr + 1: False, 0xFD: False, 0xFE: overdrive_en, 0xFF: False}
    out.append((sgp_res == exp_sgp,
                "Model::setGroupParam 范围校验 (max=0x%02X, od=%s): %s" % (max_pwr, od_lv, sgp_res)))

    # 3) Model::setSetting Min.Power & pwr_codec_get/set 全档位往返
    minp_res = {}
    test_mps = [0x46 + i * 10 for i in range(n_stops)] + [max_pwr + 10]
    for val in test_mps:
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.reg_write(UC_ARM_REG_R2, val)
        stop_hit = [0]

        def _hk_mp(_uc, addr, _sz, _ud):
            if addr in (ex.minp_ok, ex.minp_cmp + 12):
                stop_hit[0] = addr
                _uc.emu_stop()

        h2 = uc.hook_add(UC_HOOK_CODE, _hk_mp)
        try:
            uc.emu_start(ex.minp_cmp | 1, sentinel, count=100)
        finally:
            uc.hook_del(h2)
        minp_res[val] = (stop_hit[0] == ex.minp_ok)
    exp_minp = {v: (v <= max_pwr) for v in test_mps}
    out.append((minp_res == exp_minp,
                "Model::setSetting Min.Power (%d 档, max=0x%02X): %s" % (n_stops, max_pwr, minp_res)))

    codec_get_fn = ex.pwr_codec_cmp - 12
    codec_set_fn = ex.pwr_codec_cmp + 0x1C
    codec_ok = True
    for idx in range(n_stops * 2):
        uc.mem_write(ex.g_sys_cfg, b"\x00\x00\x00\x00")
        _call(codec_set_fn, idx)
        dec_got, mp_got = uc.mem_read(ex.g_sys_cfg, 2)
        want_dec = 1 if idx >= n_stops else 0
        want_mp = 0x46 + (idx % n_stops) * 10
        got_idx = _call(codec_get_fn) & 0xFF
        if dec_got != want_dec or mp_got != want_mp or got_idx != idx:
            codec_ok = False
    out.append((codec_ok, "Min.Power codec_set/get 全 %d 档分数/小数双向往返" % (n_stops * 2)))

    # 3b) StepItem::updateItem + SetView_Step::onMinPowerSelect + 开机/预设防回退实证
    if ex.step_item_upd:
        si_obj = 0x20028000
        want_fracs = ["     128", "     256", "     512", "    1024", "    2048", "    4096", "    8192"][:n_stops]
        want_decs = ["  3.0", "  2.0", "  1.0", "  0.0", " -1.0", " -2.0", " -3.0"][:n_stops]
        si_ok = True
        uc.mem_write(si_obj, b"\x00" * 0x100)
        for i in range(n_stops * 2):
            _call(ex.step_item_upd, si_obj, i, 0)
            prefix_x, = struct.unpack("<H", uc.mem_read(si_obj + 0x7C, 2))
            si_ok &= prefix_x == (35 if 3 <= i < n_stops else 52)
            p_s = _read_u16(si_obj + 0xD8)
            v_s = _read_u16(si_obj + 0xC4)
            if i < n_stops:
                if p_s != "1/" or v_s != want_fracs[i]:
                    si_ok = False
            else:
                if p_s != "" or v_s != want_decs[i - n_stops]:
                    si_ok = False
        out.append((si_ok, "StepItem::updateItem 全 %d 行滚轮文案及前缀位置 (1/128..1/%s & 3.0..%s)"
                    % (n_stops * 2, mp_str, want_decs[-1].strip())))

    if ex.unpack_grp_cmp and ex.preset_grp_cmp:
        pers_ok = True
        for chk_va in (ex.unpack_grp_cmp, ex.preset_grp_cmp):
            for in_v, exp_v in ((0x00, 0x00), (max_pwr, max_pwr), (0xFE, top_code), (0xFF, 0x46)):
                uc.reg_write(UC_ARM_REG_SP, stack_top)
                uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
                uc.reg_write(UC_ARM_REG_R3, in_v)
                uc.emu_start(chk_va | 1, chk_va + 6, count=100)
                if (uc.reg_read(UC_ARM_REG_R3) & 0xFF) != exp_v:
                    pers_ok = False
        out.append((pers_ok, "开机 unpack_group & 预设加载 preset_unpack_group 功率防回退 (max=0x%02X, 0xFE->0x%02X, 0xFF->0x46)"
                    % (max_pwr, top_code)))

    # 3c) 开机 unpack_syscfg + SetView_Step::setupScreen 重启/重进 Min.Power 精准还原实证
    if ex.unpack_syscfg_cmp and ex.preset_syscfg_cmp:
        sys_pers_ok = True
        for sc_va in (ex.unpack_syscfg_cmp, ex.preset_syscfg_cmp):
            # sc_va - 4 = `sub.w r2, r3, #0x46; cmp r2, #span; it hi; movhi r3, #0x46` (10 B)
            for mp_in, want_mp in ((0x46, 0x46), (0x64, 0x64 if max_pwr >= 0x64 else 0x46), (max_pwr, max_pwr), (max_pwr + 10, 0x46)):
                uc.reg_write(UC_ARM_REG_SP, stack_top)
                uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
                uc.reg_write(UC_ARM_REG_R3, mp_in)
                uc.emu_start((sc_va - 4) | 1, sc_va + 6, count=50)
                if (uc.reg_read(UC_ARM_REG_R3) & 0xFF) != want_mp:
                    sys_pers_ok = False
        ss_spec = _STEP_SETUP_SPECS.get(ex.ver_id)
        if ss_spec is not None:
            ss_cmp_va, _ss_o12, ss_add3 = ss_spec
            for st_i in range(n_stops):
                mp_in = 0x46 + st_i * 10
                uc.reg_write(UC_ARM_REG_SP, stack_top)
                uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
                uc.reg_write(UC_ARM_REG_R0, mp_in)
                uc.emu_start(ss_cmp_va | 1, ss_cmp_va + 12, count=50)
                if (uc.reg_read(UC_ARM_REG_R5) & 0xFF) != st_i:
                    sys_pers_ok = False
            if patched[ss_add3 - base : ss_add3 - base + 2] != bytes([n_stops, 0x35]):
                sys_pers_ok = False
        out.append((sys_pers_ok, "开机/预设 unpack_syscfg & SetView_Step::setupScreen Min.Power 重启防回退实证 (1/128..1/%s)" % mp_str))

    # 4) 触摸屏 +/- 按钮 pm_fn (Screen1_1View::vt[+0x60])
    fake_view = 0x20020000
    fake_pres = 0x20026000
    fake_pvt = 0x20026100
    fake_set_stub = 0x20026200
    uc.mem_write(fake_set_stub, bytes.fromhex("7047"))
    uc.mem_write(fake_pvt + 0x18, struct.pack("<I", fake_set_stub | 1))
    uc.mem_write(fake_pvt + 0x1C, struct.pack("<I", fake_set_stub | 1))
    uc.mem_write(fake_pvt + 0x38, struct.pack("<I", fake_set_stub | 1))
    uc.mem_write(fake_pres, struct.pack("<I", fake_pvt))
    uc.mem_write(fake_view + 0x3C, struct.pack("<I", fake_pres))
    pm_captured = []

    def _pm_test(cur_p: int, delta: int) -> int:
        pm_captured.clear()
        def _hk_pm(_uc, addr, _sz, _ud):
            if addr == fake_set_stub:
                r1v = _uc.reg_read(UC_ARM_REG_R1)
                r2v = _uc.reg_read(UC_ARM_REG_R2)
                r3v = _uc.reg_read(UC_ARM_REG_R3)
                lr = _uc.reg_read(UC_ARM_REG_LR) & ~1
                if lr == sentinel:
                    pm_captured.append(r3v)
                elif r2v == 1 and r1v == 0:
                    _uc.reg_write(UC_ARM_REG_R0, cur_p)
                else:
                    _uc.reg_write(UC_ARM_REG_R0, 1)
        hp = uc.hook_add(UC_HOOK_CODE, _hk_pm, begin=fake_set_stub, end=fake_set_stub + 2)
        try:
            _call(ex.pm_fn, fake_view, 0, delta & 0xFFFFFFFF)
        finally:
            uc.hook_del(hp)
        return pm_captured[-1] if pm_captured else -1

    pm_seq = [_pm_test(0x01, +1), _pm_test(0x00, +1), _pm_test(0xFE, -1)]
    out.append((pm_seq == [0x00, top_code, 0x00],
                "触摸屏 +/- 按钮 pm_fn (0x01->+1->0x00->+1->0x%02X->-1->0x00): %s"
                % (top_code, [hex(x) for x in pm_seq])))

    # 5) GroupCard::render 实证（含 1/1024..1/8192 +0.x、-3.0 负小数、1.1/1.3/off 动态缩放防裁切！）
    gc_obj = 0x20029000
    sh = ex.gc_shift
    has_gc_scale = bool(ex.gc_orig_tid and ex.gc_small_tid)
    gc_ok_all = True
    gc_summary = []
    for pwr, dec_mode, exp_b1, exp_b2, exp_vis, exp_r5, exp_tid, exp_fid in (
        (0x64, 0, "1024", "",    (1, 0, 0), 0x64, ex.gc_small_tid, 16),
        (0x82, 0, "8192", "",    (1, 0, 0), 0x82, ex.gc_small_tid, 16),
        (0x7F, 0, "8192", "0.3", (1, 1, 1), 0x7F, ex.gc_small_tid, 16),
        (0x64, 1, "0.0",  "",    (0, 0, 0), 0x64, ex.gc_orig_tid,  44),
        (0x82, 1, "-3.0", "",    (0, 0, 0), 0x82, ex.gc_small_tid, 16),
        (0x5A, 0, "512",  "",    (1, 0, 0), 0x5A, ex.gc_orig_tid,  44),
        (0xFE, 0, od_main, "/1", (0, 0, 1), 0x00, ex.gc_orig_tid,  44),
        (0xFE, 1, od_dec, "",    (0, 0, 0), 0x00, ex.gc_orig_tid,  44),
    ):
        uc.mem_write(gc_obj, b"\x00" * 0x640)
        if has_gc_scale:
            uc.mem_write(gc_obj + 0x22C + sh, struct.pack("<H", ex.gc_small_tid if exp_tid == ex.gc_orig_tid else ex.gc_orig_tid))
        got_r5 = [-1]

        def _hk_gc(_uc, addr, _sz, _ud):
            if addr == ex.gc_fn + 0x9E:
                got_r5[0] = _uc.reg_read(UC_ARM_REG_R5)
                _uc.emu_stop()

        hg = uc.hook_add(UC_HOOK_CODE, _hk_gc, begin=ex.gc_fn + 0x9E, end=ex.gc_fn + 0xA0)
        try:
            _call(ex.gc_fn, gc_obj, 0, pwr, 0, sp_args=(dec_mode, 0x82))
        finally:
            uc.hook_del(hg)
        b1 = _read_u16(gc_obj + 0x594 + sh)
        b2 = _read_u16(gc_obj + 0x5A8 + sh)
        vis = (
            uc.mem_read(gc_obj + 0x1DD + sh, 1)[0],
            uc.mem_read(gc_obj + 0x2BD + sh, 1)[0],
            uc.mem_read(gc_obj + 0x271 + sh, 1)[0],
        )
        got_tid = struct.unpack("<H", uc.mem_read(gc_obj + 0x22C + sh, 2))[0]
        px_ok = True
        px_w = 0
        if tgfx_get_text and has_gc_scale:
            px_ok, px_w = _measure_font_string_px(patched, base, tgfx_get_text, exp_fid, b1)
            px_ok = px_ok and (px_w <= 254)
        ok_one = (b1 == exp_b1 and b2 == exp_b2 and vis == exp_vis and got_r5[0] == exp_r5
                  and (not has_gc_scale or got_tid == exp_tid) and px_ok)
        gc_ok_all = gc_ok_all and ok_one
        gc_summary.append("p=0x%02X/d=%d->%r%s(F%d=%dpx)" % (pwr, dec_mode, b1, ("+" + b2) if b2 else "", exp_fid, px_w))
    out.append((gc_ok_all, "GroupCard::render 动态缩放防裁切实证(<=254px): " + " | ".join(gc_summary)))

    # 6) Screen1_1View::vt[+0x5c] (fmt_fn) 实证（含 1/8192、-3.0 与 1.1/1.3/off！）
    has_fmt_scale = bool(ex.fmt_orig_tid and ex.fmt_small_tid)
    fmt_ta = 0x20024000
    fmt_buf = fmt_ta + ex.fmt_ta_delta
    fmt_dig = 0x2002A800
    fmt_ok = True
    fmt_desc = []
    for pwr, dec_mode, exp_s, exp_d, exp_tid, exp_fid in (
        (0x00, 0, "1",    1, ex.fmt_orig_tid,  44),
        (0x0A, 0, "2",    1, ex.fmt_orig_tid,  44),
        (0x14, 0, "4",    1, ex.fmt_orig_tid,  44),
        (0x1E, 0, "8",    1, ex.fmt_orig_tid,  44),
        (0x28, 0, "16",   2, ex.fmt_orig_tid,  44),
        (0x32, 0, "32",   2, ex.fmt_orig_tid,  44),
        (0x3C, 0, "64",   2, ex.fmt_orig_tid,  44),
        (0x46, 0, "128",  3, ex.fmt_orig_tid,  44),
        (0x50, 0, "256",  3, ex.fmt_orig_tid,  44),
        (0x5A, 0, "512",  3, ex.fmt_orig_tid,  44),
        (0x64, 0, "1024", 4, ex.fmt_small_tid, 16),
        (0x82, 0, "8192", 4, ex.fmt_small_tid, 16),
        (0x64, 1, "0.0",  0, ex.fmt_orig_tid,  44),
        (0x82, 1, "-3.0", 0, ex.fmt_small_tid, 16),
        (0xFE, 0, od_main, 3 if overdrive_en else 1, ex.fmt_orig_tid, 44),
        (0xFE, 1, od_dec,  0, ex.fmt_small_tid, 16),
    ):
        uc.mem_write(fmt_buf, b"\x00" * 24)
        uc.mem_write(fmt_dig, b"\x00")
        if has_fmt_scale:
            uc.mem_write(fmt_ta + 0x2C, struct.pack("<H", ex.fmt_orig_tid if exp_tid == ex.fmt_small_tid else ex.fmt_small_tid))
        def _hk_f(_uc, addr, _sz, _ud):
            if addr == fake_set_stub:
                _uc.reg_write(UC_ARM_REG_R0, dec_mode)
        hf = uc.hook_add(UC_HOOK_CODE, _hk_f, begin=fake_set_stub, end=fake_set_stub + 2)
        try:
            _call(ex.fmt_fn, fake_view, fmt_buf, pwr, fmt_dig)
        finally:
            uc.hook_del(hf)
        got_s = _read_u16(fmt_buf)
        got_d = uc.mem_read(fmt_dig, 1)[0]
        got_tid = struct.unpack("<H", uc.mem_read(fmt_ta + 0x2C, 2))[0]
        px_ok = True
        px_w = 0
        if tgfx_get_text and has_fmt_scale:
            px_ok, px_w = _measure_font_string_px(patched, base, tgfx_get_text, exp_fid, got_s)
            px_ok = px_ok and (px_w <= 223)
        ok_one = (got_s == exp_s and (dec_mode != 0 or got_d == exp_d)
                  and (not has_fmt_scale or got_tid == exp_tid) and px_ok)
        fmt_ok = fmt_ok and ok_one
        fmt_desc.append("0x%02X/d%d=%r(F%d=%dpx)" % (pwr, dec_mode, got_s, exp_fid, px_w))
    out.append((fmt_ok, "Screen1_1View::fmtPower 动态缩放防裁切实证(<=223px): " + ", ".join(fmt_desc)))

    # 7) GroupListItem::gl_pwr_fn 主屏 4 行列表实证（1/8192, 1/8192+0.3, -3.0, 1.1/1.3/off）
    if ex.gl_pwr_fn:
        gl_obj = 0x2002B000
        gl_ok = True
        gl_desc = []
        for pwr, dec_mode, exp_s1, exp_s2 in (
            (0x82, 0, "8192", "0.10"),  # stock writes "0.%d", 10 while hiding +0.x
            (0x7F, 0, "8192", "0.3"),
            (0x82, 1, "-3.0", ""),
            (0xFE, 0, od_main, "1" if overdrive_en else "0.10"),
            (0xFE, 1, od_dec, ""),
        ):
            uc.mem_write(gl_obj, b"\x00" * 0x700)
            _call(ex.gl_pwr_fn, gl_obj, dec_mode, pwr)
            got_s1 = _read_u16(gl_obj + 0x660)
            got_s2 = _read_u16(gl_obj + 0x674)
            vis_1 = uc.mem_read(gl_obj + 0x1B1, 1)[0]
            vis_sl = uc.mem_read(gl_obj + 0x1F9, 1)[0]
            vis_p = uc.mem_read(gl_obj + 0x28D, 1)[0]
            vis_f = uc.mem_read(gl_obj + 0x2D5, 1)[0]
            if pwr == 0x82 and dec_mode == 0:
                ok_g = (got_s1 == exp_s1 and vis_p == 0)
            elif pwr == 0x7F and dec_mode == 0:
                ok_g = (got_s1 == exp_s1 and got_s2 == exp_s2 and vis_p == 1)
            elif pwr == 0xFE and dec_mode == 0:
                if overdrive_en:
                    ok_g = (got_s1 == exp_s1 and "/" not in got_s1 and got_s2 == "1"
                            and vis_1 == 0 and vis_sl == 1 and vis_p == 0 and vis_f == 1)
                else:
                    ok_g = (got_s1 == "1" and "/" not in got_s1 and vis_1 == 1 and vis_sl == 1 and vis_p == 0 and vis_f == 0)
            else:
                ok_g = (got_s1 == exp_s1 and vis_p == 0)
            gl_ok = gl_ok and ok_g
            suf = ("/" + got_s2) if (pwr == 0xFE and dec_mode == 0 and overdrive_en) else (("+" + got_s2) if vis_p else "")
            gl_desc.append("0x%02X/d%d=%r%s" % (pwr, dec_mode, got_s1, suf))
        out.append((gl_ok, "GroupListItem 主屏4行列表实证(原生'/'零'?'): " + ", ".join(gl_desc)))
    return out


def check_led_prog_joint_common(patched: bytes, orig: bytes, base: int, key: int,
                                ver_id: str, settings: int, busy_flag: int, tx_buf: int,
                                write_reg: int, strobe: int, delay_us: int, gpio_write: int,
                                rf_pump: int, rf_enq: int, rf_head_ram: int,
                                rf_fifo: int, rf_dual_ram: int, flag_ram: int,
                                touch_ui: bool = True, dual_send: bool = True,
                                fixed_key_id: int | None = None,
                                allowed_tail_offsets: set[int] | None = None,
                                delay_us_tim: int = 0) -> list[tuple[bool, str]]:
    """静态 + Unicorn 联合实证：x3pro_led_prog HYBRID 闪光同步脉冲与 KEY^ID 双发 100% 无缝串联！"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)

    out: list[tuple[bool, str]] = []
    lspec = _led_prog.SPECS[ver_id]
    lplan, lsyms = _led_prog.build_patch_plan(lspec)

    # 1) 静态验证 led_prog 全部补丁点 + 0x081EC000..EOF 零改动保护区
    lp_ok = all(
        bytes(patched[va - base : va - base + len(after)]) == after
        for va, _orig, after, _desc in lplan
    )
    out.append((lp_ok, "led_prog(%s) 全部 %d 处原位补丁与 0x081D0000(%d B) 代码洞精确匹配"
                % (ver_id, len(lplan), lsyms["INJ_SIZE"])))
    tail_off = _led_prog.PROTECTED_TAIL_VA - base
    if allowed_tail_offsets:
        tail_diffs = {i for i in range(tail_off, len(patched)) if patched[i] != orig[i]}
        exp_tail = {i for i in allowed_tail_offsets if i >= tail_off}
        ring_end = 0x081F4000 - base
        ring_ok = patched[tail_off:ring_end] == orig[tail_off:ring_end]
        out.append((tail_diffs == exp_tail and ring_ok,
                    "led_prog 禁区保护 0x081EC000..0x081F3FFF Shadow 环 0 差异且尾部仅含 native_ttl 热靴补丁 (%d B)"
                    % len(tail_diffs)))
    else:
        out.append((patched[tail_off:] == orig[tail_off:],
                    "led_prog 禁区保护 0x081EC000..EOF (%d B) 与原版 0 差异"
                    % (len(patched) - tail_off)))

    # 2) Unicorn 联合实证 A：Hook_RF_Send2B -> TX2(inj_tx2) 快门触发双发(KEY^ID + 普通SYNC) + 预闪滤波
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, 0x40000)
    uc.mem_map(_led_prog.EXT_RAM_BASE & ~0xFFF, 0x4000)
    uc.mem_map(0x42020000, 0x2000)       # GPIOA/B/C IDR 映射（默认高电平=按键松开）
    uc.mem_write(0x42020000, b"\xff" * 0x2000)
    uc.mem_write(base, patched)
    sentinel = 0x2003E000
    stack_top = 0x2003FF00
    uc.mem_write(sentinel, bytes.fromhex("fee7"))

    sync_seq: list[int] = []
    fifo_seq: list[bytes] = []
    uart_frames: list[bytes] = []

    def _hk(_uc, addr, _sz, _ud):
        if addr == write_reg:
            reg = _uc.reg_read(UC_ARM_REG_R0) & 0xFF
            buf_p = _uc.reg_read(UC_ARM_REG_R1)
            ln = _uc.reg_read(UC_ARM_REG_R2) & 0xFF
            raw = bytes(_uc.mem_read(buf_p, ln))
            if reg == 0x44 and ln == 2:
                sync_seq.append((raw[0] << 8) | raw[1])
            elif reg == 0x7F:
                fifo_seq.append(raw)
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR) | 1)
        elif addr in (strobe, delay_us, gpio_write) or (delay_us_tim and addr == delay_us_tim):
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == lspec.hal_uart_transmit:
            buf_p = _uc.reg_read(UC_ARM_REG_R1)
            ln = _uc.reg_read(UC_ARM_REG_R2) & 0xFFFF
            uart_frames.append(bytes(_uc.mem_read(buf_p, ln)))
            _uc.reg_write(UC_ARM_REG_R0, 0)
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == lspec.rf_tx_scheduler:
            # Main5msTick 尾部调用原 rf_tx_scheduler -> 本测试分开验证 RF_PUMP，此处直接返回
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR) | 1)

    uc.hook_add(UC_HOOK_CODE, _hk)

    def _run_fn(va: int, r0: int = 0, max_n: int = 50000) -> None:
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
        uc.emu_start(va | 1, sentinel, count=max_n)

    ext = _led_prog.EXT_RAM_BASE
    uc.mem_write(ext, b"\x00" * _led_prog.EXT_RAM_CLEAR_SIZE)
    # 冷启动初始化 EXT_RAM（验证 MAGIC='X3LP' 且默认 OFF_FLASH_SYNC_MODE==0 防常规拍摄误闪 A 组造型灯！）
    _run_fn(lsyms["Hook_Main5msTick"])
    magic = struct.unpack("<I", uc.mem_read(ext + _led_prog.OFF_MAGIC, 4))[0]
    boot_sm = uc.mem_read(ext + _led_prog.OFF_FLASH_SYNC_MODE, 1)[0]
    out.append((magic == _led_prog.EXT_RAM_MAGIC and boot_sm == 0,
                "led_prog 冷启动 Hook_Main5msTick: MAGIC=0x%08X sync_mode=%d（默认OFF，零误闪A组造型灯）" % (magic, boot_sm)))

    # 回归实证：冷启动默认 sync_mode=0 时按下试闪/快门 RF_Send2B(0x09) + 5ms tick，严禁发出任何 0xA9 造型灯/常亮灯脉冲！
    uc.mem_write(rf_head_ram, b"\x00\x00\x00\x00")
    uc.mem_write(rf_fifo, b"\x00" * (150 * 4))
    uc.mem_write(busy_flag, b"\x00")
    uc.mem_write(rf_dual_ram, b"\x00")
    uart_frames.clear()
    _run_fn(lspec.rf_send2b, 0x09)
    _run_fn(lsyms["Hook_Main5msTick"])
    q_head_off = uc.mem_read(rf_head_ram, 1)[0]
    rem_off = struct.unpack("<H", uc.mem_read(ext + _led_prog.OFF_SYNC_ACTIVE_REM, 2))[0]
    fc_off = uc.mem_read(ext + _led_prog.OFF_FIRE_COUNT, 1)[0]
    out.append((q_head_off == 0 and rem_off == 0 and fc_off == 0 and len(uart_frames) == 0,
                "回归实证 sync_mode=OFF 快门不误触常亮灯: RF_FIFO=%d帧 rem=%d fire_cnt=%d uart=%d"
                % (q_head_off, rem_off, fc_off, len(uart_frames))))

    # 开启 HYBRID 闪光同步模式（mode=1）+ 脉宽 2 ticks
    uc.mem_write(ext + _led_prog.OFF_FLASH_SYNC_MODE, bytes([1]))
    uc.mem_write(ext + _led_prog.OFF_SYNC_PULSE_TICKS, struct.pack("<H", 2))

    # 测试真实快门触发 RF_Send2B(0x09) & 预闪 RF_Send2B(0x19)
    test_id = fixed_key_id if fixed_key_id is not None else 5
    priv = common.private_sync(key, test_id)
    ord_s = _ord_sync(test_id)
    uc.mem_write(settings, bytes([1, test_id, 1 if touch_ui else 0, 3]))
    uc.mem_write(flag_ram, bytes([1]))
    uc.mem_write(AR_ON_FLAG_RAM, b"\x00")
    uc.mem_write(busy_flag, b"\x00")
    uc.mem_write(rf_dual_ram, b"\x00")

    # 预闪 0x19：仍正常双发，但 OFF_TRIGGER_PENDING 保持 0
    sync_seq.clear()
    fifo_seq.clear()
    _run_fn(lspec.rf_send2b, 0x19)
    pend_pre = uc.mem_read(ext + _led_prog.OFF_TRIGGER_PENDING, 1)[0]
    want_2b_sync = [priv, ord_s, priv] if dual_send else [priv]
    out.append((pend_pre == 0 and sync_seq == want_2b_sync and fifo_seq == ([b"\xd5\x19", b"\xd5\x19"] if dual_send else [b"\xd5\x19"]),
                "联合实证 预闪 RF_Send2B(0x19): KEY^ID双发=%s 且预闪屏蔽 pending=%d"
                % ([hex(x) for x in sync_seq], pend_pre)))

    # 真实快门 0x09：穿过 Hook_RF_Send2B -> TX2(inj_tx2) 双发，并置位 OFF_TRIGGER_PENDING=1!
    sync_seq.clear()
    fifo_seq.clear()
    _run_fn(lspec.rf_send2b, 0x09)
    pend_fire = uc.mem_read(ext + _led_prog.OFF_TRIGGER_PENDING, 1)[0]
    last_cmd = uc.mem_read(ext + _led_prog.OFF_LAST_FIRE_CMD, 1)[0]
    out.append((pend_fire == 1 and last_cmd == 0x09 and sync_seq == want_2b_sync
                and fifo_seq == ([b"\xd5\x09", b"\xd5\x09"] if dual_send else [b"\xd5\x09"]),
                "联合实证 快门触发 RF_Send2B(0x09): Hook_RF_Send2B->TX2 双发=%s pending=%d cmd=0x%02X"
                % ([hex(x) for x in sync_seq], pend_fire, last_cmd)))

    # 3) Unicorn 联合实证 B：Hook_Main5msTick 消费 pending -> HYBRID 峰值入队 -> RF_PUMP KEY^ID双发 -> 倒计时自动回暗 0%
    uc.mem_write(rf_head_ram, b"\x00\x00\x00\x00")
    uc.mem_write(rf_fifo, b"\x00" * (150 * 4))
    uart_frames.clear()
    _run_fn(lsyms["Hook_Main5msTick"])
    pend_after = uc.mem_read(ext + _led_prog.OFF_TRIGGER_PENDING, 1)[0]
    rem_after = struct.unpack("<H", uc.mem_read(ext + _led_prog.OFF_SYNC_ACTIVE_REM, 2))[0]
    q_head = uc.mem_read(rf_head_ram, 1)[0]
    has_b8_p1 = any(
        len(f) >= 13 and f[0] == 0xF0 and f[1] == 0xB8 and f[3] == 0x09 and f[4] == 1
        and f[-1] == _led_prog.crc8_maxim(f[:-1])
        for f in uart_frames
    )
    out.append((pend_after == 0 and rem_after == 2 and q_head >= 3 and has_b8_p1,
                "联合实证 HYBRID 脉冲入队: pending=%d rem=%d RF_FIFO入队=%d帧 UART_0xB8(cmd=09,phase=1,CRC)=%s"
                % (pend_after, rem_after, q_head, has_b8_p1)))

    # 用真实 RF_PUMP 泵出全部 HYBRID 峰值 2.4G 帧，验证每一帧都按 KEY^ID + 普通SYNC 双发！
    sync_seq.clear()
    fifo_seq.clear()
    uc.mem_write(busy_flag, b"\x00")
    uc.mem_write(rf_dual_ram, b"\x00")
    for _ in range(q_head * 24):
        _run_fn(rf_pump)
        if uc.mem_read(rf_head_ram + 1, 1)[0] == q_head and uc.mem_read(rf_head_ram + 2, 1)[0] == 0:
            break
    exp_sync_all = ([priv, ord_s, priv] if dual_send else [priv]) * q_head
    out.append((sync_seq == exp_sync_all and len(fifo_seq) == (q_head * 2 if dual_send else q_head),
                "联合实证 HYBRID 峰值 2.4G 经 RF_PUMP 泵出: %d 帧全部 KEY^ID(0x%04X)+普通(0x%04X) 双发 (%d 包)"
                % (q_head, priv, ord_s, len(fifo_seq))))

    # 倒计时 2 ticks 结束自动压回 0% + UART 0xF0 0xB8 (phase=0)
    uart_frames.clear()
    _run_fn(lsyms["Hook_Main5msTick"])
    _run_fn(lsyms["Hook_Main5msTick"])
    rem_end = struct.unpack("<H", uc.mem_read(ext + _led_prog.OFF_SYNC_ACTIVE_REM, 2))[0]
    has_b8_p0 = any(
        len(f) >= 13 and f[0] == 0xF0 and f[1] == 0xB8 and f[3] == 0x09 and f[4] == 0
        and f[-1] == _led_prog.crc8_maxim(f[:-1])
        for f in uart_frames
    )
    out.append((rem_end == 0 and has_b8_p0,
                "联合实证 HYBRID 脉冲结束自动回暗 0%%: rem=%d UART_0xB8(cmd=09,phase=0,CRC)=%s"
                % (rem_end, has_b8_p0)))
    return out


def _check_pulldown_preset(spec: X3ProSpec, patched: bytes) -> list[tuple[bool, str]]:
    """Unicorn 真实 Thumb-2 端到端实证：主屏下滑快捷菜单底部原生「预设 / Preset」全部 12 处钩子。"""
    ex = spec.extras
    if ex is None or not ex.pdm_ctor_tail:
        return []
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
    )

    out: list[tuple[bool, str]] = []
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, UC_RAM_SIZE)
    uc.mem_map(0x20180000, 0x00020000)       # 0x20180000..0x2019FFFF (PRESET_ITEM_RAM + 测试对象 + 栈)
    uc.mem_write(spec.base, patched)

    sentinel = 0x2019E000
    stack_top = 0x2019F800
    pdm_obj = 0x20190000
    s1_view = 0x20194000
    s1_pres = 0x20195000
    s1_pres_vt = 0x20195100
    pdm_vt = 0x20195200
    app_inst = 0x20195300
    stub_get16 = 0x2019D000
    stub_setp = 0x2019D010
    stub_pdm_disp = 0x2019D020
    uc.mem_write(sentinel, bytes.fromhex("fee7"))
    uc.mem_write(stub_get16, bytes.fromhex("7047"))
    uc.mem_write(stub_setp, bytes.fromhex("7047"))
    uc.mem_write(stub_pdm_disp, bytes.fromhex("7047"))

    calls: list[tuple] = []
    pres_calls: list[tuple[int, int]] = []
    disp_ids: list[int] = []
    sub_page_val = [0x12]

    def _read_u16(va: int) -> str:
        raw = bytes(uc.mem_read(va, 64))
        chars = []
        for k in range(0, len(raw), 2):
            v = raw[k] | (raw[k + 1] << 8)
            if v == 0:
                break
            chars.append(chr(v))
        return "".join(chars)

    def _hk(_u, addr, _sz, _ud):
        if addr == sentinel:
            _u.emu_stop()
            return
        if addr == ex.sv_item_ctor:
            obj = _u.reg_read(UC_ARM_REG_R0)
            calls.append(("sv_item_ctor", obj))
            _u.mem_write(obj, b"\x00" * 0x3E4)
            _u.mem_write(obj + 8, struct.pack("<hh", 460, 90))
            _u.mem_write(obj + 0x25, b"\x01")
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == ex.sv_item_set_icon:
            calls.append(("set_icon", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == ex.sv_item_setsel:
            calls.append(("setsel", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == ex.cont_add_fn:
            calls.append(("cont_add", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == ex.inv_fn:
            calls.append(("inv", _u.reg_read(UC_ARM_REG_R0)))
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == ex.app_get_inst:
            calls.append(("app_get_inst",))
            _u.reg_write(UC_ARM_REG_R0, app_inst)
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == ex.goto_preset:
            calls.append(("goto_preset", _u.reg_read(UC_ARM_REG_R0)))
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == ex.goto_s1_west:
            calls.append(("goto_s1_west", _u.reg_read(UC_ARM_REG_R0)))
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == ex.goto_sv_west:
            calls.append(("goto_sv_west", _u.reg_read(UC_ARM_REG_R0)))
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == (ex.s1_tick_orig & ~1):
            calls.append(("s1_tick_orig", _u.reg_read(UC_ARM_REG_R0)))
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == stub_get16:
            _u.reg_write(UC_ARM_REG_R0, sub_page_val[0])
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == stub_setp:
            pres_calls.append((_u.reg_read(UC_ARM_REG_R1), _u.reg_read(UC_ARM_REG_R2)))
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr == stub_pdm_disp:
            disp_ids.append(_u.reg_read(UC_ARM_REG_R1) & 0xFF)
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

    h = uc.hook_add(UC_HOOK_CODE, _hk)
    try:
        # 1) PullDownMenu::ctor 真实全流程（含尾部 inj_pdm_ctor_tail -> inj_pdm_relayout + 原生 SetView_Item「预设 / Preset」）
        pdm_ctor = ex.pdm_ctor_tail - 0x20
        for lang_v, exp_txt, exp_vis_cn, exp_vis_en in ((0, "预设", 1, 0), (1, "Preset", 0, 1)):
            calls.clear()
            uc.mem_write(pdm_obj, b"\x00" * 0x2400)
            uc.mem_write(PRESET_ITEM_RAM, b"\x00" * 0x400)
            uc.mem_write(ex.g_sys_cfg + 9, bytes([lang_v]))
            uc.mem_write(PRESET_FROM_DRAWER_RAM, b"\x01")
            uc.mem_write(DRAWER_PRESET_REQ_RAM, b"\x01")
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
            uc.reg_write(UC_ARM_REG_R0, pdm_obj)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(pdm_ctor | 1, sentinel, count=600000)
            ret_r0 = uc.reg_read(UC_ARM_REG_R0)
            px, py, pw, ph = struct.unpack("<hhhh", uc.mem_read(PRESET_ITEM_RAM + 4, 8))
            ptouch = uc.mem_read(PRESET_ITEM_RAM + 0x24, 1)[0]
            pvis = uc.mem_read(PRESET_ITEM_RAM + 0x25, 1)[0]
            v_en = uc.mem_read(PRESET_ITEM_RAM + 0x1B1, 1)[0]
            v_cn = uc.mem_read(PRESET_ITEM_RAM + 0x1FD, 1)[0]
            txt = _read_u16(PRESET_ITEM_RAM + (0x3AC if lang_v == 0 else 0x384))
            # 验证全部 9 张原生卡片高度紧缩为 152、y 落在 {14, 178, 342} 且 icon/en/cn 均在卡片内部
            cards_ok = True
            for ci in range(9):
                c = pdm_obj + 0x58 + ci * 0x37C
                _cx, cy, _cw, ch = struct.unpack("<hhhh", uc.mem_read(c + 4, 8))
                mh = struct.unpack("<h", uc.mem_read(c + 0x036, 2))[0]
                by = struct.unpack("<h", uc.mem_read(c + 0x08A, 2))[0]
                fb = struct.unpack("<h", uc.mem_read(c + 0x29A, 2))[0]
                iy = struct.unpack("<h", uc.mem_read(c + 0x2C6, 2))[0]
                ey = struct.unpack("<h", uc.mem_read(c + 0x2F2, 2))[0]
                cny = struct.unpack("<h", uc.mem_read(c + 0x33A, 2))[0]
                if not (cy in (14, 178, 342) and ch == 152 and mh == 123 and by == 137 and fb == 148
                        and iy == cy + 16 and ey == cy + (94 if ci == 7 else 104) and cny == cy + 103):
                    cards_ok = False
            ok_ctor = (
                ret_r0 == pdm_obj and cards_ok
                and (px, py, pw, ph) == (10, 510, 460, 90)
                and ptouch == 0 and pvis == 1
                and v_cn == exp_vis_cn and v_en == exp_vis_en and txt == exp_txt
                and ("set_icon", PRESET_ITEM_RAM, 10) in calls
                and ("cont_add", pdm_obj, PRESET_ITEM_RAM) in calls
                and uc.mem_read(PRESET_FROM_DRAWER_RAM, 1)[0] == 0
                and uc.mem_read(DRAWER_PRESET_REQ_RAM, 1)[0] == 0
            )
            out.append((ok_ctor, "下滑菜单构造(%s): 9卡紧缩h=152=%s 预设条=(%d,%d,%dx%d,touch=%d,icon=10,txt=%r)"
                        % ("中文" if lang_v == 0 else "English", cards_ok, px, py, pw, ph, ptouch, txt)))

        # 2) Legacy / Single 包装重排验证：调用 pdm_leg_caller / pdm_sng_caller 对应包装后可见卡片仅占 Row 0/1 (14/178)
        def _decode_bl(va: int) -> int:
            o = _off(spec, va)
            hw1, hw2 = struct.unpack_from("<HH", patched, o)
            S = (hw1 >> 10) & 1
            J1 = (hw2 >> 13) & 1
            J2 = (hw2 >> 11) & 1
            I1 = ~(J1 ^ S) & 1
            I2 = ~(J2 ^ S) & 1
            imm = (S << 24) | (I1 << 23) | (I2 << 22) | ((hw1 & 0x3FF) << 12) | ((hw2 & 0x7FF) << 1)
            if S:
                imm -= (1 << 25)
            return va + 4 + imm

        for mode_lbl, caller_va in (("Legacy", ex.pdm_leg_caller), ("Single", ex.pdm_sng_caller)):
            wrap_fn = _decode_bl(caller_va)
            uc.mem_write(pdm_obj, b"\x00" * 0x2400)
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
            uc.reg_write(UC_ARM_REG_R0, pdm_obj)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(pdm_ctor | 1, sentinel, count=600000)
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
            uc.reg_write(UC_ARM_REG_R0, pdm_obj)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(wrap_fn | 1, sentinel, count=200000)
            vis_ys = []
            all_h152 = True
            for ci in range(9):
                c = pdm_obj + 0x58 + ci * 0x37C
                _cx, cy, _cw, ch = struct.unpack("<hhhh", uc.mem_read(c + 4, 8))
                if ch != 152:
                    all_h152 = False
                if uc.mem_read(c + 0x25, 1)[0]:
                    vis_ys.append(cy)
            ok_mode = all_h152 and len(vis_ys) >= 5 and all(y in (14, 178) for y in vis_ys)
            out.append((ok_mode, "下滑菜单 %s 模式重排: 全部h=152=%s 可见卡(%d张)全在Row0/1(y=%s)不遮挡底行预设"
                        % (mode_lbl, all_h152, len(vis_ys), sorted(set(vis_ys)))))

        # 3) PullDownMenu::setLang 中英动态切换验证（直接从 pdm_setlang_tail 执行至返回）
        for lang_v, exp_txt in ((0, "预设"), (1, "Preset")):
            calls.clear()
            uc.mem_write(ex.g_sys_cfg + 9, bytes([lang_v]))
            uc.mem_write(PRESET_ITEM_RAM + 0x384, b"\x00" * 0x50)
            sp_sl = stack_top - 8
            uc.mem_write(sp_sl, struct.pack("<II", pdm_obj, sentinel | 1))
            uc.reg_write(UC_ARM_REG_SP, sp_sl)
            uc.reg_write(UC_ARM_REG_R0, pdm_obj + 0x1BA8)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(ex.pdm_setlang_tail | 1, sentinel, count=20000)
            got_txt = _read_u16(PRESET_ITEM_RAM + (0x3AC if lang_v == 0 else 0x384))
            ok_sl = (
                got_txt == exp_txt
                and ("inv", pdm_obj + 0x1BA8) in calls
                and ("inv", PRESET_ITEM_RAM + 0x18C) in calls
                and ("inv", PRESET_ITEM_RAM + 0x1D8) in calls
            )
            out.append((ok_sl, "下滑菜单语言切换(%s): 同步更新预设文案=%r 且失效重绘"
                        % ("中文" if lang_v == 0 else "English", got_txt)))

        # 4) PullDownMenu::setHighlight 验证：idx=10 高亮预设条，idx=1/0 清除预设高亮并分发原版卡片
        hl_ok = True
        for idx1, exp_sel, exp_stop in ((10, 1, ex.pdm_sethl_ret), (1, 0, ex.pdm_sethl_disp + 8), (0, 0, ex.pdm_sethl_ret)):
            calls.clear()
            sp_h = stack_top - 16
            uc.mem_write(sp_h + 4, struct.pack("<I", idx1))
            uc.reg_write(UC_ARM_REG_SP, sp_h)
            uc.reg_write(UC_ARM_REG_R4, pdm_obj)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(ex.pdm_sethl_disp | 1, exp_stop, count=2000)
            pc_end = uc.reg_read(UC_ARM_REG_PC) & ~1
            if pc_end != exp_stop or ("setsel", PRESET_ITEM_RAM, exp_sel) not in calls:
                hl_ok = False
        out.append((hl_ok, "下滑菜单旋钮高亮 setHighlight: idx=10 高亮预设条(sel=1)，idx=0/1..9 清除预设高亮并走原版tbb"))

        # 5) PullDownMenu::handleClickEvent 触摸命中区实证：Row0..2 9宫格 + Row3 预设条（三模式）+ 底把手忽略
        uc.mem_write(pdm_vt + 0x8C, struct.pack("<I", stub_pdm_disp | 1))
        uc.mem_write(pdm_obj, struct.pack("<I", pdm_vt))
        clk_ok = True
        is_fuji = (ex.ver_id == "x3pro_f")
        for px, py, ry, leg_f, sng_f, exp_idx in (
            (80,  90,  90,  0, 0, 0),                             # Row 0 Col 0 -> 0
            (240, 250, 250, 0, 0, 4),                             # Row 1 Col 1 -> 4
            (240, 410, 410, 0, 0, 8 if is_fuji else 7),           # Row 2 Col 1 -> F 版跳号至 8，其余为 7
            (400, 410, 410, 0, 0, None if is_fuji else 8),        # Row 2 Col 2 -> F 版空位忽略，其余为 8
            (240, 555, 555, 0, 0, 9),                             # Row 3 Preset (Normal) -> 9
            (100, 520, 520, 1, 0, 9),                             # Row 3 Preset (Legacy) -> 9
            (380, 595, 595, 0, 1, 9),                             # Row 3 Preset (Single) -> 9
            (240, 627, 627, 0, 0, None),                          # 底部拖拽把手 -> 忽略
        ):
            disp_ids.clear()
            uc.mem_write(pdm_obj + 0x1FFE, struct.pack("<h", px))
            uc.mem_write(pdm_obj + 0x2000, struct.pack("<h", py))
            uc.mem_write(pdm_obj + 0x2003, bytes([1, leg_f, sng_f]))
            sp_c = stack_top - 24
            uc.mem_write(sp_c + 20, struct.pack("<I", sentinel | 1))
            uc.reg_write(UC_ARM_REG_SP, sp_c)
            uc.reg_write(UC_ARM_REG_R4, pdm_obj)
            uc.reg_write(UC_ARM_REG_R5, ry)
            uc.reg_write(UC_ARM_REG_R6, pdm_obj + 0x2000)
            uc.reg_write(UC_ARM_REG_R7, pdm_obj + 0x1000)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(ex.pdm_click_hit | 1, sentinel, count=5000)
            got_idx = disp_ids[0] if disp_ids else None
            if got_idx != exp_idx:
                clk_ok = False
        out.append((clk_ok, "下滑菜单触屏命中: 紧缩3x3格(0/4/8) + Row3预设条(Normal/Legacy/Single->9) + 底把手(y=627)忽略"))

        # 6) Screen1_1View::s1_pdm_cb(9) + 旋钮 Encoder_Inc(8->9->9) + Encoder_Click(9) + handleTickEvent 消费
        uc.mem_write(s1_pres_vt + 0x38, struct.pack("<I", stub_get16 | 1))
        uc.mem_write(s1_pres_vt + 0x3C, struct.pack("<I", stub_setp | 1))
        uc.mem_write(s1_pres, struct.pack("<I", s1_pres_vt))
        uc.mem_write(s1_view + 0x3C, struct.pack("<I", s1_pres))

        # 6a) 触屏直调 s1_pdm_cb(view, 9)
        calls.clear()
        pres_calls.clear()
        sub_page_val[0] = 0x12
        uc.mem_write(PRESET_FROM_DRAWER_RAM, b"\x00")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, s1_view)
        uc.reg_write(UC_ARM_REG_R1, 9)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.s1_pdm_cb | 1, sentinel, count=5000)
        ok_cb = (
            uc.mem_read(PRESET_FROM_DRAWER_RAM, 1)[0] == 1
            and (0x15, 0x0D) in pres_calls
            and (0x1C, 5) in pres_calls
            and ("goto_preset", app_inst) in calls
        )
        out.append((ok_cb, "下滑菜单点击预设 s1_pdm_cb(9): 置直返标志=1 + page_id=0x0D + goto_preset"))

        # 6b) Encoder_Inc sub_page==0x12: 8 -> 9 (通过 bls.w), 9 -> 9 (钳位至 9)
        uc.mem_write(ex.enc_state_ram, bytes([0, 9]))
        sp_i = stack_top - 16
        uc.mem_write(sp_i + 12, struct.pack("<I", sentinel | 1))
        uc.mem_write(sp_i + 4, struct.pack("<I", sentinel | 1))
        uc.reg_write(UC_ARM_REG_SP, sp_i)
        uc.reg_write(UC_ARM_REG_R2, 9)
        uc.reg_write(UC_ARM_REG_R3, ex.enc_state_ram)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.enc12_inc_cmp | 1, ex.enc_inc_ret, count=100)
        inc9_ok = (uc.reg_read(UC_ARM_REG_PC) & ~1) == ex.enc_inc_ret
        uc.mem_write(ex.enc_state_ram, bytes([0, 10]))
        uc.reg_write(UC_ARM_REG_SP, sp_i)
        uc.reg_write(UC_ARM_REG_R2, 10)
        uc.reg_write(UC_ARM_REG_R3, ex.enc_state_ram)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.enc12_inc_cmp | 1, sentinel, count=100)
        clamp9_val = uc.mem_read(ex.enc_state_ram + 1, 1)[0]

        # 6c) Encoder_Click sub_page==0x12: r4=9 -> DRAWER_PRESET_REQ=1 & 清 enc_state; r4=8 -> 直落原版 tbh
        uc.mem_write(DRAWER_PRESET_REQ_RAM, b"\x00")
        uc.mem_write(ex.enc_state_ram, bytes([1, 9]))
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_R4, 9)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.enc12_clk_cmp | 1, ex.enc12_clk_exit, count=200)
        req_set = uc.mem_read(DRAWER_PRESET_REQ_RAM, 1)[0]
        enc_clr = struct.unpack("<H", uc.mem_read(ex.enc_state_ram, 2))[0]
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_R4, 8)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.enc12_clk_cmp | 1, ex.enc12_clk_cmp + 4, count=200)
        clk8_ok = (uc.reg_read(UC_ARM_REG_PC) & ~1) == (ex.enc12_clk_cmp + 4)

        # 6d) Screen1_1View::handleTickEvent (s1_tick_slot) 消费 DRAWER_PRESET_REQ_RAM=1 -> goto_preset; =0 -> 原版 tick
        s1_tick_fn = struct.unpack_from("<I", patched, _off(spec, ex.s1_tick_slot))[0] & ~1
        calls.clear()
        pres_calls.clear()
        uc.mem_write(PRESET_FROM_DRAWER_RAM, b"\x00")
        uc.mem_write(DRAWER_PRESET_REQ_RAM, b"\x01")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, s1_view)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(s1_tick_fn | 1, sentinel, count=5000)
        tick_go_ok = (
            uc.mem_read(DRAWER_PRESET_REQ_RAM, 1)[0] == 0
            and uc.mem_read(PRESET_FROM_DRAWER_RAM, 1)[0] == 1
            and ("goto_preset", app_inst) in calls
        )
        calls.clear()
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, s1_view)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(s1_tick_fn | 1, sentinel, count=5000)
        tick_orig_ok = ("s1_tick_orig", s1_view) in calls
        ok_enc = inc9_ok and clamp9_val == 9 and req_set == 1 and enc_clr == 0 and clk8_ok and tick_go_ok and tick_orig_ok
        out.append((ok_enc, "下滑菜单旋钮全链路: Inc(9通过/10->9) + Click(9置req=%d清态=%d, 8落原tbh) + GUI tick消费=%s/原版=%s"
                    % (req_set, enc_clr, tick_go_ok, tick_orig_ok)))

        # 7) SetView_PresetView 退出双路由验证：来自下滑菜单直返主屏(goto_s1_west + 清状态)，来自设置页回设置页(goto_sv_west)
        calls.clear()
        uc.mem_write(PRESET_FROM_DRAWER_RAM, b"\x01")
        uc.mem_write(PAGE_ID_RAM, b"\x0d")
        uc.mem_write(ex.enc_sub_ram, b"\x12")
        uc.mem_write(ex.enc_state_ram, bytes([1, 9]))
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, app_inst)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.preset_exit_bw | 1, sentinel, count=500)
        ok_ret_s1 = (
            ("goto_s1_west", app_inst) in calls
            and uc.mem_read(PRESET_FROM_DRAWER_RAM, 1)[0] == 0
            and uc.mem_read(PAGE_ID_RAM, 1)[0] == 0
            and uc.mem_read(ex.enc_sub_ram, 1)[0] == 0
            and struct.unpack("<H", uc.mem_read(ex.enc_state_ram, 2))[0] == 0
        )
        calls.clear()
        uc.mem_write(PRESET_FROM_DRAWER_RAM, b"\x00")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, app_inst)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.preset_exit_bw | 1, sentinel, count=500)
        ok_ret_sv = ("goto_sv_west", app_inst) in calls
        out.append((ok_ret_s1 and ok_ret_sv, "预设页退出双路由: 来自下滑菜单->直返主屏(goto_s1_west且清状态)=%s | 来自设置页->回设置页(goto_sv_west)=%s"
                    % (ok_ret_s1, ok_ret_sv)))
    finally:
        uc.hook_del(h)
    return out


def verify(spec: X3ProSpec, patched: bytes, key: int,
           options: dict | None = None) -> list[tuple[bool, str]]:
    """离线验证：静态字节/边界/精确差异/TouchGFX字形/独立KEY页/抗重放/常亮灯/主屏KEY/1/1024缩放/v9.1.2/led_prog/native_ttl + Unicorn 实证。"""
    key = common.validate_key(key)
    if options is None:
        touch_ui = _detect_touch_ui(spec, patched)
        led_mgr = _detect_led_mgr(spec, patched)
        led_prog = detect_led_prog(patched, base=spec.base)
        anti_replay, tx_id = _detect_anti_replay(spec, patched)
        min_power, overdrive_level = _detect_power_ext(spec, patched)
        native_ttl = _native_ttl.detect_native_ttl(patched, base=spec.base)
    else:
        norm = common.normalize_options(make_device_dict(spec), options)
        touch_ui = bool(norm.get("touch_ui", True))
        anti_replay = bool(norm.get("anti_replay", True))
        tx_id = int(norm.get("tx_id", "0")) & 0x03
        led_mgr = bool(norm.get("led_mgr", True))
        led_prog = bool(norm.get("led_prog", True))
        min_power = str(norm.get("min_power", "1024"))
        overdrive_level = str(norm.get("overdrive_level", "1.1"))
        native_ttl = bool(norm.get("native_ttl", _native_ttl.is_enabled_device(spec.device_id)))
    ex = spec.extras
    eff_led_prog = bool(led_mgr and led_prog and ex is not None)
    eff_ded_ui = bool(touch_ui and ex is not None and ex.sv_ctor_tail)
    eff_ar = bool(anti_replay and ex is not None and ex.freq_f2_tbl)
    eff_nttl = bool(native_ttl and _native_ttl.is_enabled_device(spec.device_id))
    flag_ram = _effective_flag_ram(spec, touch_ui)
    results: list[tuple[bool, str]] = []

    results.append((len(patched) == spec.image_size,
                    "固件长度 %d 字节（应为 %d，原位补丁+注入，touch_ui=%s ar=%s tx_id=%d led_mgr=%s led_prog=%s min=1/%s od=%s native_ttl=%s）"
                    % (len(patched), spec.image_size, touch_ui, eff_ar, tx_id, led_mgr, eff_led_prog, min_power, overdrive_level, eff_nttl)))
    if len(patched) != spec.image_size:
        return results

    inj_code, _layout = build_injection(
        spec, key, touch_ui=touch_ui, led_mgr=led_mgr, base_image=patched,
        anti_replay=anti_replay, tx_id=tx_id,
        min_power=min_power, overdrive_level=overdrive_level,
        native_ttl=eff_nttl,
    )
    o_inj = _off(spec, spec.inj_base)
    results.append((patched[o_inj:o_inj + len(inj_code)] == inj_code,
                    "注入区 0x%08X 起 %d 字节（touch_ui=%s ar=%s tx_id=%d led_mgr=%s min=1/%s od=%s nttl=%s，共 %d/%d B，严格 < 0x081D0000）"
                    % (spec.inj_base, len(inj_code), touch_ui, eff_ar, tx_id, led_mgr, min_power, overdrive_level, eff_nttl, len(inj_code), spec.inj_size)))
    from families import shoot_x3
    core_end = min(o_inj + spec.inj_size, shoot_x3.PRO - spec.base)
    rest = patched[o_inj + len(inj_code):core_end]
    results.append((rest == b"\xff" * len(rest),
                    "注入区剩余 %d 字节保持擦除态 0xFF（不越界）" % len(rest)))

    for addr, _before, after, desc in _patched_regions(
        spec, key, touch_ui=touch_ui, led_mgr=led_mgr, base_image=patched,
        anti_replay=anti_replay, tx_id=tx_id,
        min_power=min_power, overdrive_level=overdrive_level,
        native_ttl=eff_nttl,
    ):
        if addr == spec.inj_base:
            continue
        got = patched[_off(spec, addr):_off(spec, addr) + len(after)]
        results.append((got == after, "补丁点 0x%08X = %s（%s）"
                        % (addr, got[:12].hex(" "), desc)))

    if touch_ui and not eff_ded_ui:
        results += _check_tgfx_static(spec, patched)
    if led_mgr:
        results += _check_led_mgr_menu(spec, patched)

    orig = _unpatch(spec, patched, key, touch_ui=touch_ui, led_mgr=led_mgr,
                    led_prog=eff_led_prog, anti_replay=anti_replay, tx_id=tx_id,
                    min_power=min_power, overdrive_level=overdrive_level,
                    native_ttl=eff_nttl)
    results.append((common.sha256_hex(orig) == spec.sha256,
                    "还原原版镜像 sha256 精确匹配（补丁区域外 0 改动）"))
    diffs = {i for i in range(len(patched)) if patched[i] != orig[i]}
    expected = _expected_diff_offsets(spec, key, touch_ui=touch_ui,
                                      led_mgr=led_mgr, led_prog=eff_led_prog,
                                      base_image=orig, anti_replay=anti_replay, tx_id=tx_id,
                                      min_power=min_power, overdrive_level=overdrive_level,
                                      native_ttl=eff_nttl)
    results.append((diffs == expected,
                    "与原版差异 %d 字节（应为 %d，全部落在补丁点/注入区）"
                    % (len(diffs), len(expected))))

    try:
        import unicorn  # noqa: F401
    except Exception:  # noqa: BLE001
        results.append((True, "警告: unicorn 不可用，跳过模拟执行验证（静态检查已全通过）"))
        return results

    if touch_ui or led_mgr or ex is not None:
        results += _check_tgfx_glyphs(spec, patched, touch_ui=touch_ui, led_mgr=led_mgr,
                                      anti_replay=eff_ar, native_ttl=eff_nttl)
    if eff_ded_ui:
        results += _check_pa_power(spec, patched, restored_factory=True)
        results += _check_dedicated_key_ui_and_dist(spec, patched, key, anti_replay=eff_ar,
                                                    native_ttl=eff_nttl)
    elif touch_ui:
        results += _check_pa_power(spec, patched, restored_factory=False)
    if eff_ar:
        results += _check_anti_replay_tx(spec, patched, key, touch_ui=touch_ui, tx_id=tx_id)
    if ex is not None:
        if touch_ui:
            results += check_topbar_key_common(
                patched, spec.base, ex,
                spec.tgfx_get_text, spec.tgfx_texts_base, spec.tgfx_indices_base, flag_ram,
            )
        results += check_power_ext_common(
            patched, spec.base, ex, tgfx_get_text=spec.tgfx_get_text,
            min_power=min_power, overdrive_level=overdrive_level,
        )
        if ex.pdm_ctor_tail:
            results += _check_pulldown_preset(spec, patched)
    if eff_led_prog and ex is not None:
        nttl_offs = _native_ttl.expected_native_ttl_offsets(spec.device_id, base=spec.base) if eff_nttl else None
        results += check_led_prog_joint_common(
            patched, orig, spec.base, key, ex.ver_id,
            spec.settings, spec.busy_flag, spec.tx_buf,
            spec.write_reg, spec.strobe, spec.delay_us, spec.gpio_write,
            spec.rf_pump, spec.rf_enq, spec.rf_head_ram, spec.rf_fifo, spec.rf_dual_ram,
            flag_ram, touch_ui=touch_ui, dual_send=spec.dual_send,
            allowed_tail_offsets=nttl_offs,
        )
    if eff_nttl:
        results += _native_ttl.verify_native_ttl_suite(spec, patched, orig, touch_ui=touch_ui)

    # 同步字函数：KEY_ON=1 -> KEY ^ (ID & 0x7F)；KEY_ON=0 -> 原版公式；原版镜像自证
    sync_priv_set: set[int] = set()
    for ident in (0, 1, 5, 37, 99):
        ok_s, msg_s = _check_sync_fn(spec, patched, key, ident, 1, True, touch_ui=touch_ui)
        results.append((ok_s, msg_s))
        sync_priv_set.add(common.private_sync(key, ident))
    results.append((len(sync_priv_set) == 5,
                    "CH+ID 双区分检查：ID=0/1/5/37/99 产出 5 个互不相同私有 SYNC=%s"
                    % [hex(x) for x in sorted(sync_priv_set)]))
    for ident in (0, 1, 37, 99):
        results.append(_check_sync_fn(spec, patched, key, ident, 0, True, touch_ui=touch_ui))
    for ident in (0, 1, 37, 99):
        results.append(_check_sync_fn(spec, orig, key, ident, 0, False, touch_ui=touch_ui))

    # 发送入口 TX4 / TX2（抗重放=OFF 兼容模式）：密钥模式双发（KEY^ID + 当前ID普通SYNC） / 普通模式单发 / 原版自证
    for ident in (99, 37, 5, 1, 0):
        results.append(_check_tx(spec, patched, orig, key, 4, 1, ident, True, touch_ui=touch_ui))
        results.append(_check_tx(spec, patched, orig, key, 2, 1, ident, True, touch_ui=touch_ui))
    for ident in (99, 5, 0):
        results.append(_check_tx(spec, patched, orig, key, 4, 0, ident, True, touch_ui=touch_ui))
        results.append(_check_tx(spec, patched, orig, key, 2, 0, ident, True, touch_ui=touch_ui))
    results.append(_check_tx(spec, patched, orig, key, 4, 0, 99, False, touch_ui=touch_ui))
    results.append(_check_tx(spec, patched, orig, key, 2, 0, 99, False, touch_ui=touch_ui))

    # 常亮灯等 RF 队列 RF_ENQ + RF_PUMP（抗重放=OFF 兼容双发）
    for ident, pkt in (
        (5, b"\xd5\x89\x00\x00"),
        (5, b"\xa9\x00\xd3\x01"),
        (5, b"\xa9\x00\xd1\x32"),
        (37, b"\xa9\x00\xd8\x38"),
    ):
        results.append(_check_rf_pump_common(
            patched, spec.base, key,
            spec.rf_pump, spec.rf_enq, spec.write_reg, spec.strobe, spec.gpio_write,
            spec.settings, spec.busy_flag, spec.rf_head_ram, spec.rf_fifo, spec.rf_dual_ram,
            flag_ram, touch_ui, ident=ident, key_on=1, pkt=pkt,
            patched_mode=True, dual_send=spec.dual_send,
        ))
    results.append(_check_rf_pump_common(
        patched, spec.base, key,
        spec.rf_pump, spec.rf_enq, spec.write_reg, spec.strobe, spec.gpio_write,
        spec.settings, spec.busy_flag, spec.rf_head_ram, spec.rf_fifo, spec.rf_dual_ram,
        flag_ram, touch_ui, ident=5, key_on=0, pkt=b"\xd5\x89\x00\x00",
        patched_mode=True, dual_send=spec.dual_send,
    ))
    results.append(_check_rf_pump_common(
        orig, spec.base, key,
        spec.rf_pump, spec.rf_enq, spec.write_reg, spec.strobe, spec.gpio_write,
        spec.settings, spec.busy_flag, spec.rf_head_ram, spec.rf_fifo, spec.rf_dual_ram,
        flag_ram, touch_ui, ident=5, key_on=0, pkt=b"\xd5\x89\x00\x00",
        patched_mode=False, dual_send=spec.dual_send,
    ))

    # 独立触摸屏模式：断言原版 PA6 开关键长按关机 100% 未改动；仅 touch_ui=False 时验证 PA6 长按开关
    if touch_ui and spec.extras is not None and spec.extras.sv_ctor_tail:
        pwr_ok = (
            patched[spec.keyscan_fn - spec.base : spec.keyscan_fn - spec.base + len(spec.keyscan_orig)] == spec.keyscan_orig
            and patched[spec.long_cmp_addr - spec.base : spec.long_cmp_addr - spec.base + len(spec.long_cmp_orig)] == spec.long_cmp_orig
            and patched[spec.long_cmp_addr2 - spec.base : spec.long_cmp_addr2 - spec.base + len(spec.long_cmp_orig)] == spec.long_cmp_orig
        )
        results.append((pwr_ok, "原版开关键 (PA6) 长按关机 100% 保留未改（keyscan/long_cmp A&B 原版字节完好）"))
    else:
        results += _check_button(spec, patched, key, touch_ui=touch_ui)
    import gc
    gc.collect()
    return results
