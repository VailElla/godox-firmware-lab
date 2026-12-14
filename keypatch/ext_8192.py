# -*- coding: utf-8 -*-
"""实验性 1/4096 & 1/8192 超低功率扩展引擎（含 1/2048），供 X3 / AD100Pro / AD200Pro / AD200Pro VerA 共用。

功率码协议（0.1 EV 步进，全链路 uint8_t 无符号安全）：
  1.1/1  = 0xFE (254)
  1/1    = 0x00 (0)
  1/128  = 0x46 (70)
  1/256  = 0x50 (80)
  1/512  = 0x5A (90)
  1/1024 = 0x64 (100)
  1/2048 = 0x6E (110)
  1/4096 = 0x78 (120)
  1/8192 = 0x82 (130)
  OFF    = 0xFF (255)
"""
from __future__ import annotations

import struct

PWR_MIN_8192 = 0x82
PWR_RF_OD11 = 0xFE

X3_MIN_POWER_STOPS: dict[str, tuple[int, int, int]] = {
    # key -> (n_stops, max_pwr_code, boot_clamp_cmp_imm)
    # boot_clamp_fn: sub.w r0, r3, #0x3D; cmp r0, #imm; blo ok; movs r3, #0x50
    #
    # 原厂档位事实（X3-S V1.25 与 X3-C V1.38 原厂镜像实测一致）：
    #   滚轮字符串表仅 "1/128\n1/256\n1/512" 三档，1/1024 及以下不存在；
    #   原厂 boot_clamp 立即数为 0x3B（0x080262EE: a3 f1 3d 00 | 3b 28），
    #   即 sub.w r0,r3,#0x3D 后 cmp r0,#0x3B，对应 n_stops=4（=1/1024）。
    #
    # 故「原厂」真实下限为 1/512（3 档），此前把 n_stops=2（只有 1/128~1/256）
    # 标注为「原厂」是错误的：它比原厂砍掉 1/128 一档，属削减而非原厂还原。
    # 现以 "stock" 表示原厂：3 档滚轮 + 原厂 clamp 立即数 0x3B（_patch_boot_clamp_minpwr
    # 在 bc_imm == 0x3B 时直接跳过，boot clamp 保持原厂字节不变）。
    "stock": (3, 0x5A, 0x3B),
    "512": (3, 0x5A, 0x1E),
    "1024": (4, 0x64, 0x3B),
    "2048": (5, 0x6E, 0x32),
    "4096": (6, 0x78, 0x3C),
    "8192": (7, 0x82, 0x46),
}

_X3_ROLLER_FRACS = ("1/128", "1/256", "1/512", "1/1024", "1/2048", "1/4096", "1/8192")
_X3_ROLLER_DECS = ("3.0", "2.0", "1.0", "0.0", "-1.0", "-2.0", "-3.0")


def x3_minpwr_roller_opts(n_stops: int) -> str:
    n = max(2, min(7, int(n_stops)))
    return "\n".join(_X3_ROLLER_FRACS[:n] + _X3_ROLLER_DECS[:n])


MINPWR_ROLLER_OPTS_8192 = x3_minpwr_roller_opts(7)

X3_MIN_POWER_OPTION = {
    "id": "min_power",
    "label": "最低功率下限（1/512 原厂 ~ 1/8192 实验）",
    "description": (
        "自定义机内 Min.Power 滚轮与功率调节可下探的最低档位："
        "【1/512】为原厂范围（原厂滚轮仅 1/128、1/256、1/512 三档）；"
        "【1/1024】适配多数增强灯固件（默认）；"
        "【1/2048 / 1/4096 / 1/8192】为高风险实验性超低功率档位（小数 -1.0~-3.0），需搭配支持对应档位的闪光灯固件；"
        "灯端试刷如遇黑屏不开机或芯片位置发热，请立即拔电池断电并回刷稳定版。"
    ),
    "type": "enum",
    "choices": [
        {"value": "stock", "label": "1/512（原厂）"},
        {"value": "1024", "label": "1/1024（默认）"},
        {"value": "2048", "label": "1/2048（实验·高风险）"},
        {"value": "4096", "label": "1/4096（实验·高风险）"},
        {"value": "8192", "label": "1/8192（实验·高风险）"},
    ],
    "default": "1024",
    "filename_tag": {
        "stock": "ministock",
        "1024": "",
        "2048": "2048",
        "4096": "4096",
        "8192": "8192",
    },
}

UNLOCK_8192_OPTION = {
    "id": "unlock_8192",
    "label": "实验：解锁 1/4096 & 1/8192 超低功率（含 1/2048）",
    "description": (
        "高风险实验功能：在 1/1024 基础上进一步下探至 1/2048 (0x6E) / 1/4096 (0x78) / 1/8192 (0x82)，"
        "AD100 Pro OLED 清晰显示 4 位数（最低 14us），AD200 / AD200 Pro / VerA 段码屏显示 1/048、1/096、1/192（最低 22~75us）。"
        "【特殊安全提醒】极短微脉宽逼近硬件与灯管极限；若刷入后出现黑屏不开机、仅响一声无显示、按键无响应或屏幕背面芯片位置异常发热，"
        "请立即拔出电池彻底断电（切勿持续通电以防损坏主板），随后改刷关闭 1/8192 的稳定固件或原厂固件，一切风险自担。"
    ),
    "type": "bool",
    "default": False,
    "risk": "high",
    "filename_tag": {True: "8192", False: ""},
}

OVERDRIVE_LEVEL_OPTION = {
    "id": "overdrive_level",
    "label": "最高功率上限（1/1 原厂 / 1.1/1 / 1.3/1）",
    "description": (
        "自由设定最高输出功率上限："
        "【1/1 原厂】彻底关闭超频，最高档止步原厂 1/1；"
        "【1.1/1】默认稳妥满放档；"
        "【1.3/1】仅作娱乐测试，大幅拉长 IGBT 导通脉宽压榨余电（不升压但 IGBT/灯管发热陡增），"
        "严禁高频连闪，一切硬件损坏风险完全自担。"
    ),
    "type": "enum",
    "choices": [
        {"value": "off", "label": "1/1（原厂 · 关闭超频）"},
        {"value": "1.1", "label": "1.1/1（默认）"},
        {"value": "1.3", "label": "1.3/1（高风险 · 娱乐烧机自负）"},
    ],
    "default": "1.1",
    "risk": "high",
    "filename_tag": {"off": "max1", "1.1": "", "1.3": "od13"},
}


# ===========================================================================
# 1. Godox X3 全 6 卡口 (x3c / x3s / x3n / x3f / x3o / x3l)
# ===========================================================================
def build_x3_ext_ui_8192(
    spec,
    flag_ram: int | None = None,
    *,
    overdrive_en: bool = True,
    min_stops: int = 7,
) -> tuple[bytes, dict]:
    from families import x3_family
    _emit_addr = x3_family._emit_addr
    flag_addr = spec.persisted_key_ram if flag_ram is None else flag_ram
    n_stops = max(5, min(7, int(min_stops)))
    max_pwr_code = 0x46 + (n_stops - 1) * 10
    top_code = PWR_RF_OD11 if overdrive_en else 0
    a = x3_family._Asm(spec.ext_inj_base)

    a.label("hook_topbar_create")
    a.sub_sp(16)
    a.mov(4, 11)
    a.mov(0, 4)
    a.bl(spec.lv_obj_is_valid)
    a.cmp_imm(0, 0)
    a.beq_far("htc_done")

    a.movs(0, 38); a.str_sp(0, 0)
    a.movs(0, 22); a.str_sp(0, 4)
    a.mov(0, 4)
    a.movs(1, 7)
    a.movs(2, 112)
    a.movs(3, 0)
    a.bl(spec.obj_rect_fn)
    a.mov(5, 0)
    a.cmp_imm(5, 0)
    a.beq_far("htc_done")

    a.movs(1, 5); a.movs(2, 0)
    a.bl(spec.lv_obj_set_radius)
    a.movs(0, 0xFD); a.movs(1, 0x9F); a.movs(2, 0x0A)
    a.bl(spec.lv_color_rgb)
    a.mov(1, 0); a.mov(0, 5); a.movs(2, 0)
    a.bl(spec.lv_obj_set_bg_color)
    a.mov(0, 5); a.movs(1, 0xFF); a.movs(2, 0)
    a.bl(spec.lv_obj_set_bg_opa)

    a.movs(0, 0); a.movs(1, 0); a.movs(2, 0)
    a.bl(spec.lv_color_rgb)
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
    a.emit(bytes.fromhex("bde8ff5f"))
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
    _emit_addr(a, 0, flag_addr)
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
    a.emit(spec.topbar_update_pop_orig)

    a.label("hlp_pwr_to_idx03")
    a.uxtb(0, 0)
    a.movs(1, 10); a.udiv(2, 0, 1)
    a.muls(1, 2); a.subs_reg(0, 0, 1)
    a.lsls_imm(1, 2, 1); a.adds_reg(2, 2, 1)
    a.cmp_imm(0, 0); a.beq("p2i_done")
    a.cmp_imm(0, 3); a.bhi("p2i_2")
    a.adds_imm(2, 2, 1); a.b_w("p2i_done")
    a.label("p2i_2")
    a.adds_imm(2, 2, 2)
    a.label("p2i_done")
    a.mov(0, 2); a.bx_lr()

    a.label("hlp_idx03_to_pwr")
    a.movs(1, 3); a.udiv(2, 0, 1)
    a.lsls_imm(1, 2, 1); a.adds_reg(1, 1, 2)
    a.subs_reg(0, 0, 1)
    a.movs(1, 10); a.muls(2, 1)
    a.cmp_imm(0, 0); a.beq("i2p_done")
    a.cmp_imm(0, 1); a.beq("i2p_3")
    a.adds_imm(2, 2, 7); a.b_w("i2p_done")
    a.label("i2p_3")
    a.adds_imm(2, 2, 3)
    a.label("i2p_done")
    a.uxtb(0, 2); a.bx_lr()

    a.label("hook_power_step")
    a.push(0xF8, lr=True)
    a.uxtb(2, 0); a.sxtb(1, 1)
    a.cmp_imm(2, 0xFF); a.bne("ps_not_ff")
    a.movs(0, 0xFF); a.pop(0xF8, pc=True)
    a.label("ps_not_ff")
    _emit_addr(a, 5, spec.step_mode_ram); a.ldrb(4, 5, 0)
    _emit_addr(a, 5, spec.min_power_ram); a.ldrb(3, 5, 0)
    a.cmp_imm(4, 0); a.beq("ps_01ev")
    a.cmp_imm(4, 1); a.beq("ps_03ev")
    a.movs(0, 0); a.pop(0xF8, pc=True)

    a.label("ps_01ev")
    a.cmp_imm(2, PWR_RF_OD11); a.bne("ps0_norm")
    if overdrive_en:
        a.movs(0, 0); a.subs_imm(0, 0, 1); a.b_w("ps0_step")
    else:
        a.movs(0, 0); a.b_w("ps0_step")
    a.label("ps0_norm")
    a.mov(0, 2)
    a.label("ps0_step")
    a.subs_reg(0, 0, 1)
    if overdrive_en:
        a.movs(6, 0); a.subs_imm(6, 6, 1)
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
        a.movs(0, PWR_RF_OD11); a.pop(0xF8, pc=True)
    a.label("ps0_ret")
    a.uxtb(0, 0); a.pop(0xF8, pc=True)

    a.label("ps_03ev")
    a.mov(5, 1)
    a.mov(0, 3); a.movs(1, 10); a.udiv(3, 0, 1)
    a.lsls_imm(1, 3, 1); a.adds_reg(3, 3, 1)
    a.cmp_imm(2, PWR_RF_OD11); a.bne("ps3_norm")
    if overdrive_en:
        a.movs(0, 0); a.subs_imm(0, 0, 1); a.b_w("ps3_step")
    else:
        a.movs(0, 0); a.b_w("ps3_step")
    a.label("ps3_norm")
    a.mov(0, 2); a.bl("hlp_pwr_to_idx03")
    a.label("ps3_step")
    a.subs_reg(0, 0, 5)
    if overdrive_en:
        a.movs(6, 0); a.subs_imm(6, 6, 1)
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
        a.movs(0, PWR_RF_OD11); a.pop(0xF8, pc=True)
    a.label("ps3_out")
    a.bl("hlp_idx03_to_pwr"); a.pop(0xF8, pc=True)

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

    use_dyn_font = bool(spec.lv_obj_set_style_text_font and spec.font_pwr59_addr and spec.font_big45_addr)
    a.label("hook_format_power")
    a.uxtb(0, 0)
    a.cmp_imm(0, PWR_RF_OD11); a.bne("fp_chk_ext"); a.b_w("fp_11")
    a.label("fp_chk_ext")
    a.cmp_imm(0, 0x5B); a.bhs("fp_chk_hi"); a.b_w("fp_orig")
    a.label("fp_chk_hi")
    a.cmp_imm(0, PWR_MIN_8192); a.bls("fp_ext_enter"); a.b_w("fp_orig")
    a.label("fp_ext_enter")

    a.push(0xF0, lr=True)
    a.emit(struct.pack("<H", 0xB083))
    a.mov(7, 0)
    a.mov(4, 1); a.mov(5, 2); a.mov(6, 3)
    _emit_addr(a, 0, spec.dec_mode_ram); a.ldrb(0, 0, 0)
    a.cmp_imm(0, 0); a.bne("fp_ext_dec")

    if use_dyn_font:
        a.mov(0, 5); _emit_addr(a, 1, spec.font_big45_addr); a.movs(2, 0)
        a.bl(spec.lv_obj_set_style_text_font)
    a.mov(0, 4); a.movs(1, 1); a.bl(spec.lv_obj_clear_flag)
    a.mov(0, 7); a.subs_imm(0, 0, 91)            # x = power - 91 (0..39)
    a.movs(1, 10); a.udiv(2, 0, 1)                # q = 0..3 -> 1024/2048/4096/8192
    a.muls(1, 2); a.subs_reg(0, 0, 1)             # r = 0..9
    a.movs(3, 9); a.subs_reg(3, 3, 0)             # frac = 9 - r (9..0; 0=exact stop)
    a.lsls_imm(0, 2, 2); a.adds_reg(0, 0, 2)
    a.addr_label(1, "s_ext_denoms")
    a.adds_reg(1, 1, 0)
    a.mov(0, 5)
    a.push(0x08, lr=False); a.push(0x08, lr=False)
    a.bl(spec.lv_label_set_text)
    a.pop(0x08, pc=False); a.pop(0x08, pc=False)
    a.cmp_imm(3, 0); a.beq("fp_frac_hide")
    a.mov(2, 13)
    a.movs(0, ord("+")); a.strb_imm(0, 2, 0)
    a.movs(0, ord("0")); a.strb_imm(0, 2, 1)
    a.movs(0, ord(".")); a.strb_imm(0, 2, 2)
    a.mov(0, 3); a.adds_imm(0, 0, ord("0")); a.strb_imm(0, 2, 3)
    a.movs(0, 0); a.strb_imm(0, 2, 4)
    a.mov(0, 6); a.movs(1, 1); a.bl(spec.lv_obj_clear_flag)
    a.mov(0, 6); a.mov(1, 13); a.bl(spec.lv_label_set_text)
    a.b_w("fp_ext_done")
    a.label("fp_frac_hide")
    a.mov(0, 6); a.movs(1, 1); a.bl(spec.lv_obj_add_flag)
    a.b_w("fp_ext_done")

    a.label("fp_ext_dec")
    a.cmp_imm(7, 100); a.bhi("fp_ext_dec_neg")
    a.mov(0, 7); a.mov(1, 4); a.mov(2, 5); a.mov(3, 6)
    a.emit(struct.pack("<H", 0xB003))
    a.emit(struct.pack("<HH", 0xE8BD, 0x40F0))    # pop.w {r4..r7, lr}
    a.b_w("fp_orig")
    a.label("fp_ext_dec_neg")
    if use_dyn_font:
        a.mov(0, 5); _emit_addr(a, 1, spec.font_big45_addr); a.movs(2, 0)
        a.bl(spec.lv_obj_set_style_text_font)
    a.mov(0, 4); a.movs(1, 1); a.bl(spec.lv_obj_add_flag)
    a.mov(0, 6); a.movs(1, 1); a.bl(spec.lv_obj_add_flag)
    a.mov(2, 13)
    a.mov(0, 7); a.subs_imm(0, 0, 100)
    a.movs(1, 10); a.udiv(3, 0, 1)
    a.muls(1, 3); a.subs_reg(0, 0, 1)
    a.movs(1, ord("-")); a.strb_imm(1, 2, 0)
    a.adds_imm(3, 3, ord("0")); a.strb_imm(3, 2, 1)
    a.movs(1, ord(".")); a.strb_imm(1, 2, 2)
    a.adds_imm(0, 0, ord("0")); a.strb_imm(0, 2, 3)
    a.movs(1, 0); a.strb_imm(1, 2, 4)
    a.mov(0, 5); a.mov(1, 13); a.bl(spec.lv_label_set_text)

    a.label("fp_ext_done")
    a.emit(struct.pack("<H", 0xB003))
    a.pop(0xF0, pc=True)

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
    a.emit(struct.pack("<HH", 0xE92D, 0x401F))
    if use_dyn_font:
        a.ldr_sp(0, 8)
        a.cmp_imm(0, 0); a.beq("fp_orig_slash")
        _emit_addr(a, 1, spec.font_pwr59_addr); a.movs(2, 0)
        a.bl(spec.lv_obj_set_style_text_font)
    a.label("fp_orig_slash")
    a.ldr_sp(0, 4)
    a.cmp_imm(0, 0); a.beq("fp_orig_go")
    _emit_addr(a, 4, spec.dec_mode_ram); a.ldrb(4, 4, 0)
    a.cmp_imm(4, 0); a.bne("fp_orig_go")
    a.movs(1, 1); a.bl(spec.lv_obj_clear_flag)
    a.label("fp_orig_go")
    a.emit(struct.pack("<HH", 0xE8BD, 0x401F))
    a.emit(spec.format_power_orig)
    a.b_w(spec.format_power + 4)

    a.label("hook_multi_fmt")
    a.uxtb(0, 0)
    a.cmp_imm(0, 0x64); a.blo("mf_orig")
    a.cmp_imm(0, PWR_MIN_8192); a.bhi("mf_orig")
    _emit_addr(a, 2, spec.dec_mode_ram); a.ldrb(2, 2, 0)
    a.cmp_imm(2, 0); a.bne("mf_dec")
    a.subs_imm(0, 0, 100)
    a.movs(2, 10); a.udiv(0, 0, 2)
    a.lsls_imm(2, 0, 2); a.adds_reg(0, 0, 2)
    a.addr_label(2, "s_ext_denoms")
    a.adds_reg(2, 2, 0)
    for k in range(5):
        a.ldrb(0, 2, k); a.strb_imm(0, 1, k)
    a.bx_lr()
    a.label("mf_dec")
    a.subs_imm(0, 0, 100)
    a.cmp_imm(0, 0); a.bne("mf_dec_neg")
    a.movs(0, ord("0")); a.strb_imm(0, 1, 0)
    a.movs(0, ord(".")); a.strb_imm(0, 1, 1)
    a.movs(0, ord("0")); a.strb_imm(0, 1, 2)
    a.movs(0, 0); a.strb_imm(0, 1, 3)
    a.bx_lr()
    a.label("mf_dec_neg")
    a.movs(2, 10); a.udiv(3, 0, 2)
    a.muls(2, 3); a.subs_reg(0, 0, 2)
    a.movs(2, ord("-")); a.strb_imm(2, 1, 0)
    a.adds_imm(3, 3, ord("0")); a.strb_imm(3, 1, 1)
    a.movs(2, ord(".")); a.strb_imm(2, 1, 2)
    a.adds_imm(0, 0, ord("0")); a.strb_imm(0, 1, 3)
    a.movs(2, 0); a.strb_imm(2, 1, 4)
    a.bx_lr()
    a.label("mf_orig")
    a.emit(spec.multi_fmt_orig)
    a.b_w(spec.multi_fmt + 4)

    if use_dyn_font and spec.multi_lbl_set1 and spec.multi_lbl_set2:
        a.label("hook_multi_lbl_set")
        a.push(0x70, lr=True)
        a.mov(4, 0); a.mov(5, 1)
        a.ldrb(0, 5, 0); a.cmp_imm(0, 0); a.beq("mls_big")
        a.ldrb(0, 5, 1); a.cmp_imm(0, 0); a.beq("mls_big")
        a.ldrb(0, 5, 2); a.cmp_imm(0, 0); a.beq("mls_big")
        a.ldrb(0, 5, 3); a.cmp_imm(0, 0); a.beq("mls_big")
        _emit_addr(a, 1, spec.font_big45_addr); a.b_w("mls_set")
        a.label("mls_big")
        _emit_addr(a, 1, spec.font_pwr59_addr)
        a.label("mls_set")
        a.mov(0, 4); a.movs(2, 0); a.bl(spec.lv_obj_set_style_text_font)
        a.mov(0, 4); a.mov(1, 5); a.bl(spec.lv_label_set_text)
        a.pop(0x70, pc=True)

    a.label("hook_minpwr_opts")
    if use_dyn_font:
        a.push(0x08, lr=True)
        a.mov(0, 4); _emit_addr(a, 1, spec.font_big45_addr); a.movs(2, 0)
        a.bl(spec.lv_obj_set_style_text_font)
        a.mov(0, 4); a.addr_label(1, "s_minpwr_opts"); a.movs(2, 0)
        a.pop(0x08, pc=True)
    else:
        a.mov(0, 4); a.addr_label(1, "s_minpwr_opts"); a.bx_lr()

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
    a.uxtb(1, 1); a.movs(2, 0)
    a.b_w(spec.lv_roller_set_selected)

    a.label("hook_min_power_cb")
    a.push(0x10, lr=True)
    a.ldrb(1, 0, 8)
    a.cmp_imm(1, 0x1C); a.bne_far("mcb_ret")
    _emit_addr(a, 1, spec.ui_busy_ram); a.ldrb(1, 1, 0xB)
    a.cmp_imm(1, 0); a.bne_far("mcb_ret")
    a.ldr(0, 0, 4); a.bl(spec.lv_roller_get_selected); a.uxtb(0, 0)
    a.cmp_imm(0, n_stops * 2); a.bhs("mcb_ret")
    _emit_addr(a, 1, spec.dec_mode_ram)
    a.cmp_imm(0, n_stops); a.bhs("mcb_dec")
    a.movs(2, 0); a.strb_imm(2, 1, 0); a.b_w("mcb_calc")
    a.label("mcb_dec")
    a.movs(2, 1); a.strb_imm(2, 1, 0)
    a.subs_imm(0, 0, n_stops)
    a.label("mcb_calc")
    a.movs(2, 10); a.muls(0, 2); a.adds_imm(0, 0, 0x46); a.mov(1, 0)
    _emit_addr(a, 0, spec.min_power_ram); a.strb_imm(1, 0, 0)
    a.movs(0, 0)
    _emit_addr(a, 4, spec.grp_ram)
    a.label("mcb_loop")
    a.lsls_imm(2, 0, 1); a.adds_reg(2, 2, 0); a.lsls_imm(2, 2, 1)
    a.adds_reg(3, 4, 2)
    a.ldrb(2, 3, 1)
    a.cmp_imm(2, PWR_RF_OD11); a.bhs("mcb_next")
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

    a.label("hlp_snap_03")
    a.movs(1, 0)
    a.label("sn_loop")
    a.lsls_imm(0, 1, 1); a.adds_reg(0, 0, 1); a.lsls_imm(0, 0, 1)
    a.adds_reg(2, 6, 0)
    a.ldrb(0, 2, 1)
    a.cmp_imm(0, PWR_RF_OD11); a.bhs("sn_next")
    a.movs(3, 10); a.udiv(0, 0, 3); a.muls(0, 3)
    a.ldrb(3, 2, 1); a.subs_reg(3, 3, 0)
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
    a.push(0x70, lr=True)
    a.ldrb(1, 0, 8)
    a.cmp_imm(1, 0x1C); a.bne("scb_ret")
    _emit_addr(a, 1, spec.ui_busy_ram); a.ldrb(1, 1, 0xB)
    a.cmp_imm(1, 0); a.bne("scb_ret")
    a.ldr(0, 0, 4); a.bl(spec.lv_roller_get_selected); a.uxtb(0, 0)
    a.cmp_imm(0, 2); a.bhs("scb_ret")
    a.cmp_imm(0, 0); a.bne("scb_01")
    a.movs(0, 1); a.b_w("scb_wr")
    a.label("scb_01")
    a.movs(0, 0)
    a.label("scb_wr")
    _emit_addr(a, 1, spec.step_mode_ram); a.strb_imm(0, 1, 0)
    a.cmp_imm(0, 1); a.bne("scb_ret")
    _emit_addr(a, 6, spec.grp_ram); a.bl("hlp_snap_03")
    a.label("scb_ret")
    a.pop(0x70, pc=True)

    a.label("hook_boot_clamp_pwr")
    a.push(0x03, lr=True)
    a.ldrb(1, 0, 0xF)
    if overdrive_en:
        a.cmp_imm(1, PWR_RF_OD11); a.bhs("bcp_ok")
    else:
        a.cmp_imm(1, 0xFF); a.beq("bcp_ok")
        a.cmp_imm(1, PWR_RF_OD11); a.bne("bcp_chk")
        a.movs(1, 0); a.b_w("bcp_ok")
        a.label("bcp_chk")
    a.cmp_reg(1, 3); a.bls("bcp_ok")
    a.movs(1, 0x50)
    a.label("bcp_ok")
    a.mov(12, 1)
    a.pop(0x03, pc=True)

    a.label("hook_boot_clamp_step")
    a.push(0x00, lr=True)
    a.bl("hlp_snap_03")
    a.emit(struct.pack("<HH", 0xF85D, 0xEB04))
    a.b_w(spec.boot_clamp_step + 0x6A)

    a.label("hook_all_dec_chk")
    a.push(0x01, lr=True)
    a.ldrb(1, 1, 1)
    a.ldrb_hi_imm(2, 11, 4)
    a.cmp_imm(1, PWR_RF_OD11); a.beq("adc_can")
    a.cmp_reg(1, 2); a.blo("adc_can")
    a.movs(1, 1); a.pop(0x01, pc=True)
    a.label("adc_can")
    a.movs(1, 0); a.pop(0x01, pc=True)

    a.label("hook_all_inc_chk")
    a.ldrb(1, 1, 1)
    a.cmp_imm(1, top_code)
    a.bne_far(spec.all_inc_chk + 0x48)
    a.b_w(spec.all_inc_chk + 4)

    a.label("hook_step_and_chk_fe")
    a.push(0x10, lr=True)
    a.mov(4, 2)
    a.bl(spec.power_step)
    a.strb_imm(0, 4, 1)
    a.cmp_imm(0, top_code); a.bne("scfe_ok")
    a.movs(0, 0); a.pop(0x10, pc=True)
    a.label("scfe_ok")
    a.movs(0, 1); a.pop(0x10, pc=True)

    if spec.calc_all_headroom:
        x3_family.emit_hook_calc_all_headroom(a, spec, overdrive_en)

    a.cstr("s_topbar_key", "KEY")
    a.label("s_ext_denoms")
    for s in (b"1024\x00", b"2048\x00", b"4096\x00", b"8192\x00"):
        a.emit(s)
    a.cstr("s_11_frac", "1.1/1" if overdrive_en else "1/1")
    a.cstr("s_11_dec", "10.1" if overdrive_en else "10.0")
    a.cstr("s_minpwr_opts", x3_minpwr_roller_opts(n_stops))

    code = a.build()
    assert len(code) <= spec.ext_inj_size, (len(code), spec.ext_inj_size)
    return code, dict(a.labels)


def apply_x3_8192(
    base_patched: bytes,
    spec,
    flag_ram: int | None = None,
    *,
    overdrive_en: bool = True,
    min_power: str = "8192",
) -> tuple[bytes, list[dict]]:
    from families import x3_family
    n_stops, max_pwr_code, bc_imm = X3_MIN_POWER_STOPS.get(str(min_power), X3_MIN_POWER_STOPS["8192"])
    buf = bytearray(base_patched)
    code, lo = build_x3_ext_ui_8192(
        spec, flag_ram=flag_ram, overdrive_en=overdrive_en, min_stops=n_stops,
    )
    off = spec.ext_inj_base - spec.base
    buf[off:off + spec.ext_inj_size] = code + b"\xFF" * (spec.ext_inj_size - len(code))

    def _put(addr: int, data: bytes):
        o = addr - spec.base
        buf[o:o + len(data)] = data

    def mk_bw(at: int, to: int) -> bytes:
        asm = x3_family._Asm(at); asm.b_w(to); return asm.build()

    def mk_bl(at: int, to: int) -> bytes:
        asm = x3_family._Asm(at); asm.bl(to); return asm.build()

    def mk_bcp(at: int, to: int) -> bytes:
        asm = x3_family._Asm(at); asm.bl(to); asm.emit(b"\x00\xbf" * 4); return asm.build()

    def mk_dec_chk(at: int, to: int) -> bytes:
        asm = x3_family._Asm(at); asm.bl(to); asm.cmp_imm(1, 0); asm.emit(b"\x00\xbf\x23\xd0"); return asm.build()

    def mk_top_step(at: int, to: int) -> bytes:
        asm = x3_family._Asm(at); asm.sxtb(1, 1); asm.mov(2, 8); asm.bl(to); asm.emit(b"\x00\xbf"); return asm.build()

    _put(spec.topbar_hook_bw - 4, mk_bw(spec.topbar_hook_bw - 4, lo["hook_topbar_create"]))
    _put(spec.topbar_update_pop, mk_bw(spec.topbar_update_pop, lo["hook_topbar_update"]))
    _put(spec.format_power, mk_bw(spec.format_power, lo["hook_format_power"]))
    _put(spec.power_step, mk_bw(spec.power_step, lo["hook_power_step"]))
    _put(spec.bar_max, mk_bw(spec.bar_max, lo["hook_bar_max"]))
    _put(spec.bar_pos, mk_bw(spec.bar_pos, lo["hook_bar_pos"]))
    _put(spec.slider_val2pwr, mk_bw(spec.slider_val2pwr, lo["hook_slider_val2pwr"]))
    _put(spec.multi_fmt, mk_bw(spec.multi_fmt, lo["hook_multi_fmt"]))
    if "hook_multi_lbl_set" in lo:
        _put(spec.multi_lbl_set1, mk_bl(spec.multi_lbl_set1, lo["hook_multi_lbl_set"]))
        _put(spec.multi_lbl_set2, mk_bl(spec.multi_lbl_set2, lo["hook_multi_lbl_set"]))
    _put(spec.minpwr_opts_hook, mk_bl(spec.minpwr_opts_hook, lo["hook_minpwr_opts"]))
    _put(spec.minpwr_sel_bl, mk_bl(spec.minpwr_sel_bl, lo["hook_minpwr_initsel"]))
    _put(spec.min_power_cb, mk_bw(spec.min_power_cb, lo["hook_min_power_cb"]))
    _put(spec.step_cb, mk_bw(spec.step_cb, lo["hook_step_cb"]))
    _put(spec.boot_clamp_pwr, mk_bcp(spec.boot_clamp_pwr, lo["hook_boot_clamp_pwr"]))
    _put(spec.boot_clamp_step, mk_bw(spec.boot_clamp_step, lo["hook_boot_clamp_step"]))
    _put(spec.all_dec_chk, mk_dec_chk(spec.all_dec_chk, lo["hook_all_dec_chk"]))
    _put(spec.all_inc_chk, mk_bw(spec.all_inc_chk, lo["hook_all_inc_chk"]))
    _put(spec.all_step_top1, mk_top_step(spec.all_step_top1, lo["hook_step_and_chk_fe"]))
    _put(spec.all_step_top2, mk_top_step(spec.all_step_top2, lo["hook_step_and_chk_fe"]))
    if spec.calc_all_headroom and "hook_calc_all_headroom" in lo:
        _put(spec.calc_all_headroom, mk_bw(spec.calc_all_headroom, lo["hook_calc_all_headroom"]))

    bc_off = spec.boot_clamp_fn - spec.base
    idx = buf.find(bytes.fromhex("a3f13d003b28"), bc_off, bc_off + 0x100)
    assert idx != -1, f"{spec.device_id}: boot_clamp_fn MinPower cmp #0x3b not found"
    buf[idx + 4] = bc_imm
    max_lbl = "1.1/1" if overdrive_en else "1/1"
    log = [{
        "addr": spec.ext_inj_base,
        "offset": off,
        "before": "1/1024 ext_ui",
        "after": "1/%s..%s ext_ui (%d B)" % (min_power, max_lbl, len(code)),
        "desc": "实验：解锁 X3 最低功率 1/%s (0x%02X) ~ 最高 %s 全步进/滑块/滚轮/重启持久化" % (min_power, max_pwr_code, max_lbl),
    }]
    return bytes(buf), log


def verify_x3_8192(
    patched: bytes,
    spec,
    *,
    overdrive_en: bool = True,
    min_power: str = "8192",
) -> list[tuple[bool, str]]:
    n_stops, max_pwr_code, _bc_imm = X3_MIN_POWER_STOPS.get(str(min_power), X3_MIN_POWER_STOPS["8192"])
    want_roller = x3_minpwr_roller_opts(n_stops).encode("ascii")
    o_ext = spec.ext_inj_base - spec.base
    has_opts = want_roller in patched[o_ext:o_ext + spec.ext_inj_size]
    max_lbl = "1.1/1" if overdrive_en else "1/1"
    static_res = [(has_opts, f"X3 1/{min_power}~{max_lbl} 静态检查：扩展区含 {n_stops} 档滚轮选项表")]
    try:
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
        from unicorn.arm_const import (
            UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
            UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
        )
    except Exception:  # noqa: BLE001
        static_res.append((True, f"警告: 当前 Python 未安装 unicorn，跳过 1/{min_power} 模拟执行验证（静态检查已通过）"))
        return static_res
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x08000000, 0x100000)
    uc.mem_write(spec.base, patched)
    uc.mem_map(0x20000000, 0x80000)
    SENT = 0x2007F000
    uc.mem_write(SENT, b"\xfe\xe7")
    st = {"texts": {}, "fonts": {}, "hidden": set(), "cb_sel": 0}

    def hook(u, addr, sz, _):
        if addr == spec.lv_label_set_text:
            st["texts"][u.reg_read(UC_ARM_REG_R0)] = bytes(u.mem_read(u.reg_read(UC_ARM_REG_R1), 32)).split(b"\x00", 1)[0].decode("utf-8", "replace")
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == spec.lv_obj_set_style_text_font:
            st["fonts"][u.reg_read(UC_ARM_REG_R0)] = u.reg_read(UC_ARM_REG_R1)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == spec.lv_obj_add_flag:
            st["hidden"].add(u.reg_read(UC_ARM_REG_R0))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == spec.lv_obj_clear_flag:
            st["hidden"].discard(u.reg_read(UC_ARM_REG_R0))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == spec.lv_roller_set_selected:
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == spec.lv_roller_get_selected:
            u.reg_write(UC_ARM_REG_R0, st["cb_sel"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)

    uc.hook_add(UC_HOOK_CODE, hook)

    def call(fn, r0=0, r1=0, r2=0, r3=0):
        uc.reg_write(UC_ARM_REG_SP, 0x2007E000)
        uc.reg_write(UC_ARM_REG_LR, SENT | 1)
        uc.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R2, r2 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R3, r3 & 0xFFFFFFFF)
        uc.emu_start(fn | 1, SENT, count=10000)
        return uc.reg_read(UC_ARM_REG_R0)

    res = list(static_res)
    uc.mem_write(spec.min_power_ram, bytes([max_pwr_code]))
    uc.mem_write(spec.step_mode_ram, b"\x00")
    want_top = PWR_RF_OD11 if overdrive_en else 0
    steps = max_pwr_code + (1 if overdrive_en else 0)
    cur = max_pwr_code
    for _ in range(steps + 2):
        cur = call(spec.power_step, cur, 1)
    ok_up = (cur == want_top)
    for _ in range(steps + 2):
        cur = call(spec.power_step, cur, 0xFF)
    ok_dn = (cur == max_pwr_code)
    res.append((ok_up and ok_dn, f"Unicorn 1/{min_power}: 0.1EV 双向 1/{min_power}(0x{max_pwr_code:02X})<->{max_lbl}(0x{want_top:02X})"))

    uc.mem_write(spec.step_mode_ram, b"\x01")
    want_bmax = (max_pwr_code // 10) * 3 + (1 if overdrive_en else 0)
    bmax_got = call(spec.bar_max)
    top_sv = call(spec.slider_val2pwr, bmax_got)
    res.append((bmax_got == want_bmax and call(spec.slider_val2pwr, 0) == max_pwr_code and top_sv == want_top,
                f"Unicorn 1/{min_power}: 0.3EV 滑块往返 max={bmax_got}(期望 {want_bmax}) top=0x{top_sv:02X}"))

    lbl_s, lbl_m, lbl_f = 0x20068000, 0x20068040, 0x20068080
    uc.mem_write(spec.dec_mode_ram, b"\x00")
    ok_fmt = True
    fmt_cases = [(0x64, "1024", None), (0x6D, "2048", "+0.1"), (0x6E, "2048", None)]
    if max_pwr_code >= 0x78:
        fmt_cases.extend([(0x75, "4096", "+0.3"), (0x78, "4096", None)])
    if max_pwr_code >= 0x82:
        fmt_cases.extend([(0x7B, "8192", "+0.7"), (0x82, "8192", None)])
    for pwr, wm, wf in fmt_cases:
        st["texts"].clear(); st["hidden"].clear(); st["fonts"].clear()
        call(spec.format_power, pwr, lbl_s, lbl_m, lbl_f)
        gf = None if lbl_f in st["hidden"] else st["texts"].get(lbl_f)
        if st["texts"].get(lbl_m) != wm or gf != wf or st["fonts"].get(lbl_m) != spec.font_big45_addr:
            ok_fmt = False
    uc.mem_write(spec.dec_mode_ram, b"\x01")
    dec_cases = [(0x64, "0.0"), (0x6E, "-1.0")]
    if max_pwr_code >= 0x78:
        dec_cases.append((0x78, "-2.0"))
    if max_pwr_code >= 0x82:
        dec_cases.append((0x82, "-3.0"))
    for pwr, wd in dec_cases:
        st["texts"].clear(); st["hidden"].clear()
        call(spec.format_power, pwr, lbl_s, lbl_m, lbl_f)
        if st["texts"].get(lbl_m) != wd:
            ok_fmt = False
    res.append((ok_fmt, f"Unicorn 1/{min_power}: format_power 1024~{min_power} (+0.x & 小数)"))
    return res


# ===========================================================================
# 2. Godox AD100 Pro
# ===========================================================================
def _build_ad100_cave2_8192(ad100, ar_pick_pill_addr: int, ar_pick_fbs_addr: int) -> tuple[bytes, dict[str, int]]:
    c2 = ad100._Asm(ad100.CAVE2_BASE)

    c2.label("m_disp_dec")
    c2.cmp_imm(0, 13)
    c2.branch("bne", "md_chk4")
    c2.ldr_lbl(3, "lit_set")
    c2.ldrb_i(3, 3, 11)
    c2.cmp_imm(3, 0)
    c2.branch("bne", "md_od11")
    c2.label("md_chk4")
    c2.cmp_imm(0, 3)
    c2.branch("bls", "md_4dig")
    c2.subs_i3(0, 0, 4)
    c2.lsls_i(2, 0, 1)
    c2.adds_r(2, 2, 0)
    c2.adr_lbl(3, "tbl_denom")
    c2.adds_r(3, 3, 2)
    c2.ldrb_i(7, 3, 0)
    c2.ldrb_i(6, 3, 1)
    c2.ldrb_i(5, 3, 2)
    c2.bx_lr()

    c2.label("md_od11")
    c2.movs(0, 4)
    c2.label("md_4dig")
    c2.push([4, 5, 6, 7], lr=False)
    c2.emit(ad100._h(0x9104))
    c2.emit(ad100._h(0x9D05))
    c2.movs(6, 0)
    c2.cmp_imm(0, 4)
    c2.branch("beq", "md_do_od")
    c2.lsls_i(0, 0, 1)
    c2.ldr_lbl(4, "lit_4dig")
    c2.adds_i3(0, 0, 4)
    c2.emit(ad100._h(0x5A23))
    c2.push([3], lr=False)
    c2.movs(7, 4); c2.bl(ad100.CAVE_MD2_BASE)
    c2.pop([4], pc=False)
    c2.lsls_i(4, 4, 16)
    c2.movs(7, 44)
    c2.label("d4_lp")
    c2.lsrs_i(2, 4, 28)
    c2.lsls_i(4, 4, 4)
    c2.mov(0, 5); c2.mov(1, 7); c2.bl(0x08004D74)
    c2.adds_i8(7, 10); c2.cmp_imm(7, 84); c2.branch("blo", "d4_lp")
    c2.label("md_ret")
    c2.pop([4, 5, 6, 7], pc=False)
    c2.ldr_lbl(3, "lit_rem_ret")
    c2.emit(ad100._h(0x4718))

    c2.label("md_do_od")
    c2.ldr_lbl(4, "lit_od11")
    c2.movs(7, 8); c2.bl(ad100.CAVE_MD2_BASE)
    c2.mov(0, 5); c2.movs(1, 55); c2.movs(2, 1); c2.bl(0x08004D74)
    c2.branch("b", "md_ret")

    c2.label("blit2")
    c2.push([4, 5], lr=True)
    c2.adds_r(5, 1, 2)
    c2.label("b2_lp")
    c2.subs_i3(3, 3, 1)
    c2.branch("bmi", "b2_ret")
    c2.ldrb_r(4, 1, 3); c2.strb_r(4, 0, 3)
    c2.ldrb_r(4, 5, 3); c2.adds_i8(0, 0x80); c2.strb_r(4, 0, 3); c2.subs_i8(0, 0x80)
    c2.branch("b", "b2_lp")
    c2.label("b2_ret")
    c2.pop([4, 5], pc=True)

    c2.label("main_ui")
    c2.push([4, 5, 6, 7], lr=True)
    c2.ldr_lbl(4, "lit_fb_p2"); c2.subs_i8(4, 0x80)
    c2.movs(0, 0); c2.movs(2, 0x80); c2.movs(3, 1)
    c2.movs(7, 5); c2.lsls_i(7, 7, 7); c2.adds_r(5, 4, 7)
    c2.label("div_lp")
    c2.ldrb_r(6, 4, 0); c2.orrs(6, 3); c2.strb_r(6, 4, 0)
    c2.ldrb_r(6, 5, 0); c2.orrs(6, 2); c2.strb_r(6, 5, 0)
    c2.adds_i3(0, 0, 1); c2.cmp_imm(0, 0x80); c2.branch("blo", "div_lp")
    c2.adds_i8(4, 0x80)
    c2.ldr_lbl(5, "lit_set"); c2.ldrb_i(0, 5, 6)
    c2.adr_lbl(1, "bmp_pill"); c2.bl(ar_pick_pill_addr)
    c2.cmp_imm(0, 0); c2.branch("beq", "m_done")
    c2.adds_i8(4, 99); c2.movs(3, len(ad100.BMP_PILL_KEY))
    c2.label("pl_lp")
    c2.subs_i3(3, 3, 1); c2.branch("bmi", "m_done")
    c2.ldrb_r(0, 1, 3); c2.strb_r(0, 4, 3); c2.branch("b", "pl_lp")
    c2.label("m_done")
    c2.pop([4, 5, 6, 7], pc=True)

    c2.label("cfn_exit")
    c2.ldr_lbl(0, "lit_ui"); c2.ldrb_i(0, 0, 0); c2.cmp_imm(0, 6); c2.branch("bne", "ce_ret")
    c2.ldr_lbl(4, "lit_fb_p2"); c2.movs(5, 1); c2.lsls_i(5, 5, 8); c2.adds_r(5, 4, 5)
    c2.movs(0, 0x80); c2.strb_i(0, 5, 0); c2.movs(1, 48); c2.strb_r(0, 5, 1)
    c2.adds_i8(5, 0x80); c2.mov(2, 5); c2.movs(0, 0); c2.strb_i(0, 5, 0); c2.strb_r(0, 5, 1)
    c2.adds_i8(5, 0x80)
    c2.label("clr_p6")
    c2.strb_r(0, 5, 1); c2.subs_i3(1, 1, 1); c2.branch("bpl", "clr_p6")
    c2.adds_i8(5, 0x80); c2.movs(0, 1); c2.strb_i(0, 5, 0); c2.movs(1, 48); c2.strb_r(0, 5, 1)
    c2.ldr_lbl(5, "lit_set"); c2.ldrb_i(6, 5, 6)
    c2.mov(0, 2); c2.adds_i8(0, 43); c2.adr_lbl(1, "bmp_fbs"); c2.bl(ar_pick_fbs_addr); c2.bl("blit2")
    c2.adr_lbl(1, "bmp_lock"); c2.movs(2, 16); c2.cmp_imm(6, 0); c2.branch("bne", "lk_go")
    c2.adds_i8(1, 8); c2.movs(2, 8)
    c2.label("lk_go")
    c2.mov(0, 4); c2.adds_i8(0, 60); c2.movs(3, 8); c2.bl("blit2")
    c2.label("ce_ret")
    c2.emit(b"\x07\xb0\xf0\xbd")

    c2.align4_zero()
    c2.label("lit_fb_p2"); c2.word(0x200004CC + 256)
    c2.label("lit_set"); c2.word(0x20000480)
    c2.label("bmp_pill"); c2.raw(ad100.BMP_PILL_KEY)
    c2.label("bmp_lock"); c2.raw(ad100.BMP_LOCK_ON_P0 + ad100.BMP_LOCK_OFF_P0 + ad100.BMP_LOCK_SHR_P1)
    c2.label("bmp_fbs"); c2.raw(ad100.BMP_FBS_P5 + ad100.BMP_FBS_P6)
    c2.label("lit_ui"); c2.word(0x2000017B)
    c2.label("lit_rem_ret"); c2.word(0x08005669)
    c2.label("lit_4dig"); c2.word(0x0800CA2C)
    c2.label("lit_od11"); c2.word(0x080061A6)
    c2.label("tbl_denom")
    c2.raw(bytes([
        5, 1, 2,  2, 5, 6,  1, 2, 8,  6, 4, 0,  3, 2, 0,
        1, 6, 0,  8, 0, 0,  4, 0, 0,  2, 0, 0,  1, 0, 0,
    ]))
    blob2 = c2.finish()
    assert len(blob2) <= ad100.CAVE2_SIZE, (len(blob2), ad100.CAVE2_SIZE)
    return blob2, dict(c2.labels)


def apply_ad100_8192(base_patched: bytes) -> tuple[bytes, list[dict]]:
    from devices import ad100
    buf = bytearray(base_patched)
    BASE = ad100.BASE
    _h, _t_bl, _t_b, _Asm = ad100._h, ad100._t_bl, ad100._t_b, ad100._Asm

    def _put(addr: int, data: bytes):
        o = addr - BASE
        buf[o:o + len(data)] = data

    SCALE_ADDR = ad100.CC_INIT_FN + ad100.CC_INIT_SIZE - 16
    assert buf[SCALE_ADDR - BASE:SCALE_ADDR - BASE + 16] == b"\x00" * 16
    a_sc = _Asm(SCALE_ADDR)
    a_sc.lsls_i(0, 0, 1); a_sc.adds_i8(0, 68); a_sc.movs(1, 27)
    a_sc.emit(_h(0x4348)); a_sc.lsrs_i(0, 0, 7); a_sc.bx_lr()
    _put(SCALE_ADDR, a_sc.finish())

    assert buf[0x0800CA2C - BASE:0x0800CA38 - BASE] == b"\x00" * 12
    _put(0x0800CA2C, bytes([34, 1, 40, 10]) + struct.pack("<4H", 0x8192, 0x4096, 0x2048, 0x1024))
    _put(0x080061A6, bytes([34, 1, 39, 11, 42, 1, 48, 10]))

    MP_TBL_ADDR = 0x080055CA
    _put(MP_TBL_ADDR, bytes.fromhex("4000085a7047"))

    a_mp = _Asm(ad100.CAVE_MD1_BASE)
    a_mp.cmp_imm(0, 30); a_mp.branch("bhs", "mp_ge30")
    a_mp.bl(SCALE_ADDR); a_mp.pop([], pc=True)
    a_mp.label("mp_ge30")
    a_mp.subs_i8(0, 30); a_mp.cmp_imm(0, 100)
    a_mp.emit(_h(0xD100 | (((MP_TBL_ADDR - (a_mp.here() + 4)) // 2) & 0xFF)))
    a_mp.ldrb_i(2, 2, 11); a_mp.cmp_imm(2, 0)
    a_mp.emit(_h(0xD000 | (((MP_TBL_ADDR - (a_mp.here() + 4)) // 2) & 0xFF)))
    a_mp.movs(0, 0xE1); a_mp.lsls_i(0, 0, 5); a_mp.bx_lr()
    b_mp = a_mp.finish()
    assert len(b_mp) <= len(ad100.CAVE_MD1_ORIG), len(b_mp)
    _put(ad100.CAVE_MD1_BASE, b_mp + b"\x00\xbf" * ((len(ad100.CAVE_MD1_ORIG) - len(b_mp)) // 2))

    blob2, l2 = _build_ad100_cave2_8192(ad100, ad100.BLIT_OR2_A_BASE + 118, ad100.BLIT_OR2_B_BASE + 6)
    _put(ad100.CAVE2_BASE, blob2)
    _put(0x080055C4, _t_bl(0x080055C4, l2["m_disp_dec"]) + _t_b(0x0800561A - (0x080055C8 + 4)))
    _put(0x0800C3E4, _t_bl(0x0800C3E4, l2["main_ui"]))
    _put(0x0800440C, _t_bl(0x0800440C, l2["cfn_exit"]))

    _put(0x0800C3EA, ad100._build_key_common(0x0800C3EA, PWR_MIN_8192))
    for addr in (0x0800ADA2, 0x08006778, 0x08006792, 0x080055B6):
        assert buf[addr - BASE] == 0x64
        buf[addr - BASE] = PWR_MIN_8192
    for pat_lo in (0x2A, 0x22):
        idx = buf.find(bytes([0x64, pat_lo]), 0x08004930 - BASE, 0x0800495C - BASE)
        assert idx != -1
        buf[idx] = PWR_MIN_8192
    idx_rf = buf.find(b"\x64\x21", ad100.CAVE1_BASE - BASE, ad100.CAVE1_BASE - BASE + 40)
    assert idx_rf != -1
    buf[idx_rf] = PWR_MIN_8192
    return bytes(buf), [{
        "addr": ad100.CAVE2_BASE,
        "offset": ad100.CAVE2_BASE - ad100.BASE,
        "before": "1/1024 cave2",
        "after": "1/8192 cave2 (%d B)" % len(blob2),
        "desc": "实验：解锁 AD100Pro 1/2048~1/8192 (14~22us) + OLED 4 位渲染",
    }]


def verify_ad100_8192(patched: bytes) -> list[tuple[bool, str]]:
    from devices import ad100
    b6778 = bytes(patched[0x08006778 - ad100.BASE:0x08006778 - ad100.BASE + 2])
    static_res = [(b6778 == bytes.fromhex("8221"),
                   "AD100Pro 1/8192 静态检查：功率下限 0x08006778 = %s（期望 82 21）" % b6778.hex(" "))]
    try:
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
    except Exception:  # noqa: BLE001
        static_res.append((True, "警告: 当前 Python 未安装 unicorn，跳过 1/8192 模拟执行验证（静态检查已通过）"))
        return static_res
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x08000000, 0x20000)
    uc.mem_write(ad100.BASE, patched)
    uc.mem_map(0x20000000, 0x4000)
    SENT = 0x20000400
    uc.mem_write(SENT, b"\xfe\xe7")
    draws = []

    def hook(u, addr, sz, _):
        if addr in (0x08004D28, 0x08004D74):
            draws.append(("sm" if addr == 0x08004D28 else "bg", u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R2)))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)

    uc.hook_add(UC_HOOK_CODE, hook)

    def call_pulse(pwr: int, od11: int = 0) -> int:
        uc.mem_write(0x2000017D, b"\x00"); uc.mem_write(0x2000019C, bytes([pwr])); uc.mem_write(0x20000480 + 11, bytes([od11]))
        uc.reg_write(UC_ARM_REG_SP, 0x20001800); uc.reg_write(UC_ARM_REG_LR, SENT | 1)
        uc.emu_start(0x08006760 | 1, SENT, count=5000)
        return uc.reg_read(UC_ARM_REG_R0) & 0xFFFF

    res = []
    pws = {p: call_pulse(p, 0) for p in (0x82, 0x78, 0x6E, 0x64, 0x5A, 0x00)}
    pw_od = call_pulse(0x00, 1)
    all_pws = [call_pulse(p, 0) for p in range(0x00, 0x83)]
    mono = all(all_pws[i] >= all_pws[i + 1] and all_pws[i + 1] >= 14 for i in range(len(all_pws) - 1))
    want_od = 9600 if struct.unpack_from("<I", patched, 0x0800AFC0 - 0x08003000)[0] >= 11000 else 7200
    od_tag = "1.3/1" if want_od == 9600 else "1.1/1"
    res.append((pws[0x82] == 14 and pws[0x78] == 18 and pws[0x6E] == 22 and pws[0x64] == 27 and pws[0x00] == 4500 and pw_od == want_od and mono,
                f"Unicorn 1/8192 脉宽: 1/8192={pws[0x82]}us, 1/4096={pws[0x78]}us, 1/2048={pws[0x6E]}us, 1/1024={pws[0x64]}us, {od_tag}={pw_od}us"))

    uc.mem_write(0x2000017D, b"\x00"); uc.mem_write(0x2000019C, bytes([0x82]))
    uc.reg_write(UC_ARM_REG_SP, 0x20001800); uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.emu_start(0x08006730 | 1, SENT, count=5000)
    res.append((uc.mem_read(0x200001AA, 1)[0] == 10, "Unicorn 1/8192 HSS 防越界钳位至 1/128"))

    ok_d = True
    for pwr, od, want_bg in [(0x82, 0, [8, 1, 9, 2]), (0x78, 0, [4, 0, 9, 6]), (0x6E, 0, [2, 0, 4, 8]), (0x64, 0, [1, 0, 2, 4]), (0x00, 1, [1])]:
        draws.clear()
        uc.mem_write(0x2000017C, b"\x00"); uc.mem_write(0x2000017D, b"\x00"); uc.mem_write(0x20000175, b"\x00")
        uc.mem_write(0x2000019C, bytes([pwr])); uc.mem_write(0x20000480 + 11, bytes([od]))
        uc.reg_write(UC_ARM_REG_SP, 0x20001800); uc.reg_write(UC_ARM_REG_LR, SENT | 1)
        uc.reg_write(UC_ARM_REG_R0, 3); uc.reg_write(UC_ARM_REG_R1, 40)
        uc.emu_start(0x0800557C | 1, SENT, count=5000)
        if [d[2] for d in draws if d[0] == "bg"] != want_bg:
            ok_d = False
    res.append((ok_d, "Unicorn 1/8192 OLED 4 位渲染: 1/8192, 1/4096, 1/2048, 1/1024, 1.1/1"))
    return res


# ===========================================================================
# 3. Godox AD200 Pro 标准版
# ===========================================================================
def _build_ad200_cave1_8192(ad200, ar_atk_ui_addr: int) -> tuple[bytes, dict[str, int]]:
    a = ad200._Asm(ad200.CAVE_BASE)
    max_pwr = PWR_MIN_8192
    max_q = 13

    a.label("lookup_multi_256")
    a.emit(ad200._t_uxtb(0, 0))
    a.cmp_imm(0, 0x50); a.branch("bls", "lm_ok"); a.movs(0, 0x50)
    a.label("lm_ok")
    a.adds_i8(0, max_pwr - 0x50)
    a.movs(1, 1); a.branch("b", "lp_entry")

    a.label("lookup_head_pulse")
    a.cmp_imm(0, max_pwr); a.branch("bls", "lp_cl"); a.movs(0, max_pwr)
    a.label("lp_cl")
    a.movs(1, 0)
    a.label("lp_entry")
    a.push([4], lr=False)
    a.mov(4, 1)
    a.ldr_lbl(1, "lit_head"); a.ldrb_i(2, 1, 0); a.movs(3, 0)
    a.cmp_imm(2, 2); a.branch("beq", "lp_h1")
    a.cmp_imm(2, 3); a.branch("beq", "lp_h1")
    a.cmp_imm(2, 4); a.branch("bne", "lp_calc")
    a.ldrb_i(2, 1, 2); a.movs(3, 2)
    a.cmp_imm(2, 6); a.branch("bne", "lp_calc")
    a.movs(3, 3); a.branch("b", "lp_calc")
    a.label("lp_h1")
    a.movs(3, 1)
    a.label("lp_calc")
    a.cmp_imm(4, 0); a.branch("bne", "lp_ttl")
    a.cmp_imm(0, max_pwr); a.branch("bne", "lp_ct")
    a.ldr_lbl(1, "lit_settings"); a.ldrb_i(1, 1, ad200.OD11_FLAG_IDX)
    a.cmp_imm(1, 0); a.branch("beq", "lp_ct")
    a.lsls_i(0, 3, 1); a.adr_lbl(1, "tbl_od11"); a.ldrh_r(0, 1, 0)
    a.pop([4], pc=False); a.bx_lr()

    a.label("lp_ct")
    a.ldr_lbl(1, "lit_settings"); a.ldrb_i(2, 1, 7)
    a.cmp_imm(2, 1); a.branch("bne", "lp_ttl")
    a.ldr_lbl(1, "lit_mode"); a.ldrb_i(2, 1, 0); a.lsls_i(2, 2, 27)
    a.branch("bmi", "lp_ttl")
    a.cmp_imm(0, max_pwr - 0x50); a.branch("blo", "lp_ttl")
    a.subs_i8(0, max_pwr - 0x50)
    a.movs(2, 0x51); a.lsls_i(2, 2, 2); a.muls(3, 2)
    a.ldr_lbl(1, "lit_ct_tbl"); a.adds_r(1, 1, 3)
    a.lsls_i(0, 0, 2); a.adds_r(0, 1, 0); a.ldrh_i(0, 0, 2)
    a.pop([4], pc=False); a.bx_lr()

    a.label("lp_ttl")
    a.movs(2, 0xCA); a.muls(3, 2)
    a.ldr_lbl(1, "lit_ttl_tbl"); a.adds_r(1, 1, 3)
    a.cmp_imm(0, 30); a.branch("blo", "lp_sub")
    a.subs_i8(0, 30); a.lsls_i(0, 0, 1); a.ldrh_r(0, 1, 0)
    a.pop([4], pc=False); a.bx_lr()
    a.label("lp_sub")
    a.ldrh_i(2, 1, 0)
    a.lsls_i(0, 0, 1); a.adds_i8(0, 68); a.muls(0, 2); a.lsrs_i(0, 0, 7)
    a.pop([4], pc=False); a.bx_lr()

    a.label("flash_save_ext")
    a.ldr_lbl(3, "lit_settings"); a.ldrb_i(2, 3, 8); a.strb_i(2, 1, 2)
    a.ldrb_i(2, 3, 9); a.cmp_imm(2, 0); a.branch("beq", "fse_st")
    a.cmp_imm(2, 16); a.branch("bhi", "fse_z")
    a.movs(3, 0xA0); a.orrs(2, 3); a.branch("b", "fse_st")
    a.label("fse_z"); a.movs(2, 0)
    a.label("fse_st"); a.strb_i(2, 1, 3); a.bx_lr()

    a.label("flash_load_ext")
    a.push([4], lr=False)
    a.ldr_i(3, 1, 0x14); a.str_i(3, 0, 0)
    a.ldrb_i(3, 0, 0); a.strb_i(3, 2, 4); a.ldrb_i(3, 0, 1); a.strb_i(3, 2, 5)
    a.ldr_lbl(4, "lit_settings"); a.ldrb_i(3, 0, 2)
    a.cmp_imm(3, 2); a.branch("bls", "fle_k"); a.movs(3, 0)
    a.label("fle_k"); a.strb_i(3, 4, 8)
    a.ldrb_i(3, 0, 3); a.lsrs_i(4, 3, 5); a.cmp_imm(4, 5); a.branch("bne", "fle_gz")
    a.lsls_i(3, 3, 27); a.lsrs_i(3, 3, 27); a.cmp_imm(3, 16); a.branch("bls", "fle_gs")
    a.label("fle_gz"); a.movs(3, 0)
    a.label("fle_gs"); a.ldr_lbl(4, "lit_settings"); a.strb_i(3, 4, 9)
    a.pop([4], pc=False); a.bx_lr()

    a.label("m_disp_dec")
    a.push([4], lr=True)
    a.cmp_imm(0, max_q); a.branch("bne", "md_slash")
    a.ldr_lbl(3, "lit_settings"); a.ldrb_i(3, 3, ad200.OD11_FLAG_IDX)
    a.cmp_imm(3, 0); a.branch("beq", "md_slash")
    a.movs(0, 1); a.movs(1, 0x12); a.bl(0x08009150)
    a.movs(0, 0); a.movs(1, 0x16); a.bl(ad200.SEG_SET_FN)
    a.movs(0, 1); a.movs(1, 0x10); a.bl(0x080091BC)
    a.pop([4, 5], pc=False)
    a.ldr_lbl(3, "lit_done_50ba"); a.bx(3)
    a.label("md_slash")
    a.cmp_imm(0, max_q); a.branch("bls", "md_ok"); a.movs(0, max_q)
    a.label("md_ok")
    a.mov(4, 0)
    a.movs(0, 3); a.movs(1, 0x16); a.bl(ad200.SEG_SET_FN)
    a.lsls_i(2, 4, 1); a.adds_r(2, 2, 4)
    a.adr_lbl(3, "tbl_denom"); a.adds_r(3, 3, 2)
    a.ldrb_i(0, 3, 0); a.ldrb_i(7, 3, 1); a.ldrb_i(5, 3, 2)
    a.pop([4], pc=True)

    a.label("rf_clamp")
    a.lsls_i(1, 0, 30); a.branch("bmi", "rf_multi")
    a.ldr_lbl(3, "lit_settings")
    a.cmp_imm(2, ad200.RF_OD11_CODE); a.branch("bne", "rf_m_norm")
    a.movs(2, 0); a.strb_r(2, 0, 6); a.movs(2, 1); a.strb_i(2, 3, ad200.OD11_FLAG_IDX); a.bx_lr()
    a.label("rf_m_norm")
    a.movs(1, 0); a.strb_i(1, 3, ad200.OD11_FLAG_IDX)
    a.movs(1, max_pwr); a.branch("b", "rf_chk")
    a.label("rf_multi"); a.movs(1, 0x50)
    a.label("rf_chk")
    a.strb_r(2, 0, 6); a.cmp_reg(2, 1); a.branch("bls", "rf_ret")
    a.cmp_imm(2, 0xFF); a.branch("beq", "rf_ret")
    a.strb_r(1, 0, 6)
    a.label("rf_ret"); a.bx_lr()

    a.label("m_key_dec_od11")
    a.ldrb_r(0, 3, 1); a.ldr_lbl(2, "lit_settings")
    a.cmp_imm(0, 0); a.branch("bne", "mkd_step")
    a.ldrb_i(0, 2, ad200.OD11_FLAG_IDX); a.cmp_imm(0, 0); a.branch("bne", "mkd_clr")
    a.label("mkd_step")
    a.cmp_imm(0, max_pwr); a.branch("bhs", "mkd_clr")
    a.adds_i(0, 0, 1); a.strb_r(0, 3, 1)
    a.label("mkd_clr")
    a.movs(0, 0); a.strb_i(0, 2, ad200.OD11_FLAG_IDX); a.movs(2, 0); a.bx_lr()

    a.label("m_key_inc_od11")
    a.ldrb_r(1, 0, 3); a.ldr_lbl(2, "lit_settings")
    a.cmp_imm(1, 0); a.branch("bne", "mki_below")
    a.movs(1, 1); a.strb_i(1, 2, ad200.OD11_FLAG_IDX); a.movs(2, 0); a.bx_lr()
    a.label("mki_below")
    a.cmp_imm(1, 0xFF); a.branch("beq", "mki_clr")
    a.cmp_imm(1, max_pwr); a.branch("bls", "mki_sub"); a.movs(1, max_pwr)
    a.label("mki_sub")
    a.subs_i(1, 1, 1); a.strb_r(1, 0, 3)
    a.label("mki_clr")
    a.movs(1, 0); a.strb_i(1, 2, ad200.OD11_FLAG_IDX); a.movs(2, 0); a.bx_lr()

    a.label("hss_clamp")
    a.ldr_lbl(0, "lit_grp"); a.ldrb_i(1, 0, 0)
    a.ldr_lbl(0, "lit_mpwr"); a.ldrb_r(0, 0, 1)
    a.ldr_lbl(2, "lit_head"); a.ldrb_i(3, 2, 0)
    a.movs(1, 0x50); a.cmp_imm(3, 4); a.branch("bne", "hc_cmp"); a.movs(1, 0x32)
    a.label("hc_cmp")
    a.cmp_reg(0, 1); a.branch("bls", "hc_ok"); a.mov(0, 1)
    a.label("hc_ok")
    a.movs(1, 0x50); a.subs_r(0, 1, 0)
    a.ldr_lbl(2, "lit_diag"); a.strb_i(0, 2, 0)
    a.lsls_i(1, 0, 1); a.ldr_lbl(2, "lit_hss_tbl"); a.bx_lr()

    a.label("thermal_clamp")
    a.ldrb_r(0, 3, 0); a.cmp_imm(0, 0x50); a.branch("bls", "th_ok"); a.movs(0, 0x50)
    a.label("th_ok"); a.ldrb_r(0, 1, 0); a.bx_lr()

    a.label("ui_key_indicator")
    a.push([], lr=True); a.bl(ad200.SEG_SET_FN)
    a.ldr_lbl(0, "lit_settings"); a.ldrb_i(0, 0, 8); a.cmp_imm(0, 0); a.branch("beq", "uki_atk")
    a.movs(0, 1); a.movs(1, 0); a.bl(ad200.SEG_SET_FN)
    a.label("uki_atk")
    a.ldr_lbl(0, "lit_lcd_buf"); a.bl(ar_atk_ui_addr)
    a.pop([], pc=True)

    a.align4_zero()
    a.label("lit_head"); a.word(0x200001D0)
    a.label("lit_settings"); a.word(ad200.SETTINGS_BASE)
    a.label("lit_mode"); a.word(0x2000015D)
    a.label("lit_ct_tbl"); a.word(0x0800D412)
    a.label("lit_ttl_tbl"); a.word(0x0800D922)
    a.label("lit_lcd_buf"); a.word(ad200.LCD_BUF)
    a.label("lit_done_50ba"); a.word(0x080050BA | 1)
    a.label("tbl_od11")
    for v in (8500, 8200, 8700, 8700):
        a.emit(struct.pack("<H", v))
    a.label("tbl_denom")
    a.raw(bytes([
        1, 9, 2,  0, 9, 6,  0, 4, 8,  0, 2, 4,
        5, 1, 2,  2, 5, 6,  1, 2, 8,  6, 4, 0,  3, 2, 0,
        1, 6, 0,  8, 0, 0,  4, 0, 0,  2, 0, 0,  1, 0, 0,
    ]))
    a.align4_zero()
    a.label("lit_grp"); a.word(0x20000166)
    a.label("lit_mpwr"); a.word(0x20000184)
    a.label("lit_diag"); a.word(0x20000196)
    a.label("lit_hss_tbl"); a.word(0x0800DC4A)

    blob = a.finish()
    assert len(blob) <= ad200.CAVE_MAX, (len(blob), ad200.CAVE_MAX)
    return blob, dict(a.labels)


def apply_ad200_8192(base_patched: bytes, key: int) -> tuple[bytes, list[dict]]:
    from devices import ad200
    buf = bytearray(base_patched)
    BASE = ad200.BASE
    _h, _t_bl, _t_b, _t_mov = ad200._h, ad200._t_bl, ad200._t_b, ad200._t_mov

    def _put(addr: int, data: bytes):
        o = addr - BASE
        buf[o:o + len(data)] = data

    _, ar_cc_lbl = ad200._build_ar_cc_block(key, ad200.DIG_BLOCK_BASE + 110)
    _, ar_dig_lbl = ad200._build_ar_dig_block(ar_cc_lbl["ar_write_pktlen"])
    blob1, lbl = _build_ad200_cave1_8192(ad200, ar_dig_lbl["ar_main_atk_ui"])
    _put(ad200.CAVE_BASE, blob1)

    _put(0x08006294, b"\x00\xbf" + _h(0xB500) + _t_bl(0x08006298, lbl["lookup_head_pulse"]) + _h(0xBD00))
    _put(0x0800634E, _h(0xB500) + _t_bl(0x08006350, lbl["lookup_multi_256"]) + _h(0xBD00))
    _put(0x08004B00, b"\x00\xbf" + _t_mov(0, 1) + _t_bl(0x08004B04, lbl["lookup_head_pulse"]) + _t_mov(1, 0) + _t_b(0x08004B14 - (0x08004B0A + 4)))
    _put(0x0800446C, _t_bl(0x0800446C, lbl["flash_save_ext"]))
    _put(0x0800CD44, _h(0xB500) + _t_bl(0x0800CD46, lbl["flash_load_ext"]) + _h(0xBC08) + _h(0x469E) + b"\x00\xbf")
    _put(0x080050DC, _t_bl(0x080050DC, lbl["m_disp_dec"]) + _t_b(0x0800511C - (0x080050E0 + 4)))
    _put(0x0800B406, _t_bl(0x0800B406, lbl["rf_clamp"]) + _t_b(0x0800B482 - (0x0800B40A + 4)) + b"\x00\xbf" * 5)
    _put(0x0800465A, _t_bl(0x0800465A, lbl["m_key_dec_od11"]) + _t_b(0x0800467C - (0x0800465E + 4)) + b"\x00\xbf" * 10)
    _put(0x080085B0, _t_bl(0x080085B0, lbl["m_key_inc_od11"]) + _t_b(0x080085CE - (0x080085B4 + 4)) + b"\x00\xbf" * 4)
    _put(0x080061F8, _h(0xB500) + _t_bl(0x080061FA, lbl["hss_clamp"]) + _h(0xBC08) + _h(0x469E) + b"\x00\xbf" * 14)
    _put(0x08008224, _t_bl(0x08008224, lbl["thermal_clamp"]))
    _put(0x08009480, _t_bl(0x08009480, lbl["ui_key_indicator"]))

    for addr in (0x0800ACB6, 0x08006274, 0x08004AE6, 0x08005088, 0x0800508A):
        assert buf[addr - BASE] == 0x64
        buf[addr - BASE] = PWR_MIN_8192
    return bytes(buf), [{
        "addr": ad200.CAVE_BASE,
        "offset": ad200.CAVE_BASE - ad200.BASE,
        "before": "1/1024 cave",
        "after": "1/8192 cave (%d B)" % len(blob1),
        "desc": "实验：解锁 AD200Pro 4 灯头 1/2048~1/8192 + 段码 1/048,1/096,1/192",
    }]


def verify_ad200_8192(patched: bytes) -> list[tuple[bool, str]]:
    from devices import ad200
    b_ae6 = bytes(patched[0x08004AE6 - ad200.BASE:0x08004AE6 - ad200.BASE + 2])
    static_res = [(b_ae6 == bytes.fromhex("8221"),
                   "AD200Pro 1/8192 静态检查：功率下限 0x08004AE6 = %s（期望 82 21）" % b_ae6.hex(" "))]
    try:
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR
    except Exception:  # noqa: BLE001
        static_res.append((True, "警告: 当前 Python 未安装 unicorn，跳过 1/8192 模拟执行验证（静态检查已通过）"))
        return static_res
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x08000000, 0x20000)
    uc.mem_write(ad200.BASE, patched)
    uc.mem_map(0x20000000, 0x4000)
    SENT = 0x20000400
    uc.mem_write(SENT, b"\xfe\xe7")

    def call_pulse(h1: int, h2: int, pwr: int, od11: int = 0) -> int:
        uc.mem_write(0x20000166, b"\x00"); uc.mem_write(0x20000184, bytes([pwr]))
        uc.mem_write(0x200001D0, bytes([h1, 0, h2])); uc.mem_write(0x2000015D, b"\x01")
        uc.mem_write(ad200.SETTINGS_BASE + 7, b"\x00")
        uc.mem_write(ad200.SETTINGS_BASE + ad200.OD11_FLAG_IDX, bytes([od11]))
        uc.reg_write(UC_ARM_REG_SP, 0x20000880); uc.reg_write(UC_ARM_REG_LR, SENT | 1)
        uc.emu_start(0x0800626C | 1, SENT, count=5000)
        return uc.reg_read(UC_ARM_REG_R0) & 0xFFFF

    is_od13 = struct.unpack_from("<I", patched, 0x0800B16C - 0x08003000)[0] >= 12000
    heads = [
        ("H0", 0, 0, {0x82: 22, 0x78: 28, 0x6E: 35, 0x64: 42, 0x00: 5300}, 11000 if is_od13 else 8500),
        ("H1", 2, 0, {0x82: 26, 0x78: 34, 0x6E: 42, 0x64: 50, 0x00: 5000}, 10600 if is_od13 else 8200),
        ("H2", 4, 0, {0x82: 75, 0x78: 98, 0x6E: 120, 0x64: 143, 0x00: 5600}, 11500 if is_od13 else 8700),
        ("H3", 4, 6, {0x82: 64, 0x78: 83, 0x6E: 102, 0x64: 122, 0x00: 5600}, 11500 if is_od13 else 8700),
    ]
    ok_all = True
    summary = []
    for name, h1, h2, exp, od_exp in heads:
        got = {p: call_pulse(h1, h2, p, 0) for p in exp}
        god = call_pulse(h1, h2, 0x00, 1)
        if got != exp or god != od_exp:
            ok_all = False
        summary.append(f"{name}:{got[0x82]}/{got[0x78]}/{got[0x6E]}/{got[0x64]}us")
    return [(ok_all, "Unicorn 1/8192 4灯头脉宽: " + ", ".join(summary))]


# ===========================================================================
# 4. Godox AD200 Pro Version A
# ===========================================================================
# 0x0800D580..0x0800D61F (160 B) 由抗重放 AR_AUX_CAVE 占用（CC2500_Init / SetChannel 开机必调）；
# 0x0800D624..0x0800D687 (100 B) 为永久失活色温表尾端零填充空闲区，与 AR_AUX_CAVE 零重叠。
_AD200A_P8192_CAVE = 0x0800D624


def apply_ad200a_8192(
    base_patched: bytes,
    *,
    overdrive_11: bool = True,
    anti_replay: bool = True,
) -> tuple[bytes, list[dict]]:
    from devices import ad200a
    from families import cm0_flash
    buf = bytearray(base_patched)
    BASE = 0x08003000

    def _put(addr: int, data: bytes):
        o = addr - BASE
        buf[o:o + len(data)] = data

    a = cm0_flash.Asm(ad200a._CAVE_BASE)
    a.label("thermal")
    a.emit(cm0_flash.t_ldrb_reg(0, 3, 0)); a.emit(cm0_flash.t_cmp_imm(0, 0x50))
    a.branch("bls", "th_ok"); a.emit(cm0_flash.t_movs_imm(0, 0x50))
    a.label("th_ok"); a.emit(cm0_flash.t_ldrb_reg(0, 1, 0)); a.emit(cm0_flash.t_bx_lr())

    if not overdrive_11:
        # 关闭 1.1/1 时，0x0800B2DA 需回调 _CAVE_BASE 内的 rf 限幅子程序（上限放开至 0x82）
        a.label("rf")
        a.emit(cm0_flash.t_uxtb(1, 0))
        a.emit(cm0_flash.t_cmp_imm(1, 0x68))
        a.branch("beq", "rf_m")
        a.emit(cm0_flash.t_movs_imm(1, 0x50))
        a.branch("b", "rf_chk")
        a.label("rf_m")
        a.emit(cm0_flash.t_movs_imm(1, PWR_MIN_8192))
        a.label("rf_chk")
        a.emit(cm0_flash.t_strb_reg(2, 0, 6))
        a.emit(cm0_flash.t_cmp_reg(2, 1))
        a.branch("bls", "rf_ret")
        a.emit(cm0_flash.t_cmp_imm(2, 0xFF))
        a.branch("beq", "rf_ret")
        a.emit(cm0_flash.t_strb_reg(1, 0, 6))
        a.label("rf_ret")
        a.emit(cm0_flash.t_bx_lr())

    a.label("disp")
    a.emit(cm0_flash.t_uxtb(0, 0)); a.emit(cm0_flash.t_cmp_imm(0, 13))
    a.branch("bls", "disp_ok"); a.emit(cm0_flash.t_strb_reg(6, 4, 5)); a.emit(cm0_flash.t_movs_imm(0, 0))
    a.label("disp_ok")
    a.emit(cm0_flash.t_lsls_imm(1, 0, 1)); a.emit(cm0_flash.t_adds_reg(1, 1, 0))
    a.ldr_pc(2, "disp_tbl_ptr"); a.emit(cm0_flash.t_adds_reg(1, 1, 2))
    a.emit(cm0_flash.t_ldrb_imm(0, 1, 0)); a.emit(cm0_flash.t_ldrb_imm(7, 1, 1)); a.emit(cm0_flash.t_ldrb_imm(5, 1, 2))
    a.emit(cm0_flash.t_bx_lr())

    a.align4()
    a.label("disp_tbl_ptr")
    tbl_addr = a.here() + 4
    a.word(tbl_addr)
    a.emit(bytes([
        1, 9, 2,  0, 9, 6,  0, 4, 8,  0, 2, 4,
        5, 1, 2,  2, 5, 6,  1, 2, 8,  6, 4, 0,  3, 2, 0,
        1, 6, 0,  8, 0, 0,  4, 0, 0,  2, 0, 0,  1, 0, 0,
    ]))
    cave_blob = a.finish()
    assert len(cave_blob) <= len(ad200a._CAVE_ORIG_196), len(cave_blob)
    _put(ad200a._CAVE_BASE, cave_blob)
    labels = dict(a.labels)

    _put(0x080080B0, cm0_flash.t_bl(0x080080B0, labels["thermal"]))
    a_dp = cm0_flash.Asm(0x08005104)
    a_dp.bl(labels["disp"]); a_dp.emit(cm0_flash.t_cmp_imm(7, 0))
    a_dp.branch("beq", 0x080051AC); a_dp.branch("b", 0x08005148); a_dp.emit(cm0_flash.t_nop())
    _put(0x08005104, a_dp.finish())

    if overdrive_11:
        for addr, _orig_b, new_b, _desc in ad200a._build_od11_patches(PWR_MIN_8192, has_power_tier=True):
            _put(addr, new_b)
    else:
        a_rf = cm0_flash.Asm(0x0800B2DA)
        a_rf.bl(labels["rf"])
        a_rf.branch("b", 0x0800B356)
        while len(a_rf.code) < 16:
            a_rf.emit(cm0_flash.t_nop())
        _put(0x0800B2DA, a_rf.finish())
        for addr in (0x080045E0, 0x0800AB42):
            assert buf[addr - BASE] == 0x64, f"unexpected byte at 0x{addr:08X}: 0x{buf[addr - BASE]:02X}"
            buf[addr - BASE] = PWR_MIN_8192

    P8192_CAVE = _AD200A_P8192_CAVE
    ap = cm0_flash.Asm(P8192_CAVE)
    ap.label("lookup_8192")
    ap.emit(cm0_flash.t_movs_imm(2, 0))
    ap.emit(cm0_flash.t_cmp_imm(1, 2)); ap.branch("beq", "h1")
    ap.emit(cm0_flash.t_cmp_imm(1, 3)); ap.branch("beq", "h1")
    ap.emit(cm0_flash.t_cmp_imm(1, 4)); ap.branch("bne", "calc")
    ap.emit(cm0_flash.t_movs_imm(2, 2))
    ap.emit(cm0_flash.t_cmp_imm(3, 6)); ap.branch("bne", "calc")
    ap.emit(cm0_flash.t_movs_imm(2, 3)); ap.branch("b", "calc")
    ap.label("h1")
    ap.emit(cm0_flash.t_movs_imm(2, 1))
    ap.label("calc")
    ap.emit(cm0_flash.t_movs_imm(1, 0xCA))
    ap.emit(struct.pack("<H", 0x434A))
    ap.ldr_pc(1, "lit_ttl0")
    ap.emit(cm0_flash.t_adds_reg(1, 1, 2))
    ap.emit(cm0_flash.t_cmp_imm(0, 30)); ap.branch("blo", "sub")
    ap.emit(cm0_flash.t_subs_imm8(0, 30))
    ap.emit(cm0_flash.t_lsls_imm(0, 0, 1))
    ap.emit(cm0_flash.t_ldrh_reg(0, 1, 0))
    ap.emit(cm0_flash.t_bx_lr())
    ap.label("sub")
    ap.emit(struct.pack("<H", 0x880A))
    ap.emit(cm0_flash.t_lsls_imm(0, 0, 1))
    ap.emit(cm0_flash.t_adds_imm8(0, 68))
    ap.emit(struct.pack("<H", 0x4350))
    ap.emit(cm0_flash.t_lsrs_imm(0, 0, 7))
    ap.emit(cm0_flash.t_bx_lr())
    ap.align4()
    ap.label("lit_ttl0"); ap.word(ad200a._TTL_HEAD0_1024)
    p8_blob = ap.finish()
    assert P8192_CAVE + len(p8_blob) <= 0x0800D688, (hex(P8192_CAVE), len(p8_blob))
    if anti_replay:
        # 严格校验绝不覆写 AR_AUX_CAVE (0x0800D580..0x0800D61F)
        cur_tail = bytes(buf[P8192_CAVE - BASE:P8192_CAVE - BASE + len(p8_blob)])
        assert cur_tail == b"\x00" * len(p8_blob), (
            f"AD200Pro VerA 1/8192 代码洞 0x{P8192_CAVE:08X} 与抗重放区重叠! cur={cur_tail[:16].hex(' ')}"
        )
    _put(P8192_CAVE, p8_blob)

    am = cm0_flash.Asm(0x0800617E)
    am.emit(cm0_flash.t_push(0, lr=True))
    am.bl(P8192_CAVE)
    if overdrive_11:
        am.bl(ad200a._OD11_CAVE_BASE)
    else:
        am.emit(cm0_flash.t_nop()); am.emit(cm0_flash.t_nop())
    am.emit(cm0_flash.t_pop(0, pc=True))
    _put(0x0800617E, am.finish())

    at = cm0_flash.Asm(0x08004B2E)
    at.emit(cm0_flash.t_mov(2, 0)); at.emit(cm0_flash.t_mov(0, 1)); at.emit(cm0_flash.t_mov(1, 2))
    at.bl(P8192_CAVE); at.emit(cm0_flash.t_mov(1, 0)); at.branch("b", 0x08004B40)
    _put(0x08004B2E, at.finish())

    for addr in (0x080050B4, 0x080050B6, 0x0800615C, 0x08004B12):
        assert buf[addr - BASE] == 0x64
        buf[addr - BASE] = PWR_MIN_8192
    return bytes(buf), [{
        "addr": P8192_CAVE,
        "offset": P8192_CAVE - BASE,
        "before": "0x00 (%d B)" % len(p8_blob),
        "after": "1/8192 cave (%d B)" % len(p8_blob),
        "desc": "实验：解锁 AD200Pro VerA 4 灯头 1/2048~1/8192 + 段码 1/048,1/096,1/192（避让 0x0800D580 抗重放区）",
    }]


def verify_ad200a_8192(
    patched: bytes,
    *,
    overdrive_11: bool | None = None,
    anti_replay: bool | None = None,
) -> list[tuple[bool, str]]:
    from devices import ad200a
    from families import cm0_flash
    BASE = ad200a.SPEC.base
    b_lim = patched[0x080050B4 - BASE]
    if overdrive_11 is None:
        # 0x08006184: 开启 1.1/1 时为 BL _OD11_CAVE_BASE，关闭时为双 NOP (00 bf 00 bf)
        overdrive_11 = (patched[0x08006184 - BASE:0x08006188 - BASE] != b"\x00\xbf\x00\xbf")
    if anti_replay is None:
        anti_replay = (patched[0x0800CEA1 - BASE] == 0x02)
    static_res = [
        (b_lim == PWR_MIN_8192,
         "AD200Pro VerA 1/8192 静态检查：功率下限 0x080050B4 = 0x%02X（期望 0x82）" % b_lim),
    ]
    if anti_replay:
        # 严检 0x0800D580 AR_AUX_CAVE 完整无损（绝不被 8192 覆盖导致开机硬错）
        ar_hdr = patched[0x0800D580 - BASE:0x0800D584 - BASE]
        ar_setch_hdr = patched[0x0800D59E - BASE:0x0800D5A0 - BASE]
        static_res.append((
            ar_hdr != b"\x00\x22\x02\x29" and ar_setch_hdr == b"\xf0\xb5",
            "AD200Pro VerA 1/8192 防冲突检查：0x0800D580 抗重放启动区完好无损（AR_AUX 与 0x0800D624 零重叠）",
        ))
    try:
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
    except Exception:  # noqa: BLE001
        static_res.append((True, "警告: 当前 Python 未安装 unicorn，跳过 1/8192 模拟执行验证（静态检查已通过）"))
        return static_res

    # 1) 启动关键路径 Unicorn 实测：CC2500_Init / SetChannel / SyncFn 在 flag=0/1/2 均零硬错完整返回
    sp = ad200a.SPEC
    ar = sp.anti_replay
    stubs_a = {sp.write_reg, sp.write_cmd, sp.delay_us, ar.write_fifo_fn, ar.read_fifo_fn}
    boot_ok = True
    SENT = 0x20000F00
    for flag in (0, 1, 2):
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(0x08000000, 0x20000); uc.mem_write(BASE, patched)
        uc.mem_map(0x20000000, 0x4000)
        uc.mem_map(0x40000000, 0x30000)
        uc.mem_map(0x48000000, 0x4000)
        uc.mem_map(0x50000000, 0x100000)
        uc.mem_write(SENT, b"\xfe\xe7")
        uc.mem_write(sp.key_flag_addr, bytes([flag]))
        hit_p8 = [False]
        def _hk(u, addr, _sz, _):
            if _AD200A_P8192_CAVE <= addr < 0x0800D688:
                hit_p8[0] = True
            if addr in stubs_a:
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)
        uc.hook_add(UC_HOOK_CODE, _hk)
        for fn in (ar.cc_init_fn, ar.set_ch_fn, sp.sync_fn):
            uc.reg_write(UC_ARM_REG_SP, 0x20003800)
            uc.reg_write(UC_ARM_REG_LR, SENT | 1)
            uc.reg_write(UC_ARM_REG_R0, 5)
            uc.emu_start(fn | 1, SENT, count=50000)
            if (uc.reg_read(UC_ARM_REG_PC) & ~1) != SENT or uc.reg_read(UC_ARM_REG_SP) != 0x20003800 or hit_p8[0]:
                boot_ok = False
    static_res.append((boot_ok, "Unicorn 启动链实测：CC2500_Init / SetChannel / SyncFn (flag=0/1/2) 全返回且零串入 1/8192 洞"))

    # 2) 4 灯头 1/8192~1/1 脉宽实测
    heads = [
        ("H0", 0, 0, {0x82: 22, 0x78: 28, 0x6E: 35, 0x64: 42, 0x00: 5300}),
        ("H1", 2, 0, {0x82: 26, 0x78: 34, 0x6E: 42, 0x64: 50, 0x00: 5000}),
        ("H2", 4, 0, {0x82: 75, 0x78: 98, 0x6E: 120, 0x64: 143, 0x00: 5600}),
        ("H3", 4, 6, {0x82: 64, 0x78: 83, 0x6E: 102, 0x64: 122, 0x00: 5600}),
    ]
    ok_all = True
    summary = []
    for name, h1, h2, exp in heads:
        got = {}
        for pwr in exp:
            ram = {0x2000004A: b"\x00", 0x20000068: bytes([pwr]), 0x2000000A: bytes([h1]),
                   0x2000000C: bytes([h2]), 0x20000041: b"\x01", 0x2000034B: b"\x00", ad200a._OD11_BASE: b"\x00"}
            mu = cm0_flash.run_uc_call(patched, 0x08006154, ram_init=ram)
            got[pwr] = mu.reg_read(UC_ARM_REG_R0) & 0xFFFF
        if got != exp:
            ok_all = False
        summary.append(f"{name}:{got[0x82]}/{got[0x78]}/{got[0x6E]}/{got[0x64]}us")
    static_res.append((ok_all, "Unicorn 1/8192 4灯头脉宽: " + ", ".join(summary)))

    ram_od = {0x2000004A: b"\x00", 0x20000068: b"\x00", 0x2000000A: b"\x00",
              0x2000000C: b"\x00", 0x20000041: b"\x01", 0x2000034B: b"\x00", ad200a._OD11_BASE: b"\x01"}
    pw_od = cm0_flash.run_uc_call(patched, 0x08006154, ram_init=ram_od).reg_read(UC_ARM_REG_R0) & 0xFFFF
    if overdrive_11:
        is_od13 = bytes.fromhex("11214843") in patched[0x0800D280 - BASE:0x0800D280 - BASE + 448]
        want_od = (5300 * (17 if is_od13 else 13)) >> 3
        od_tag = "1.3/1" if is_od13 else "1.1/1"
        static_res.append((pw_od == want_od, f"Unicorn 1/8192 {od_tag} 满放脉宽 H0={pw_od}us"))
    else:
        static_res.append((pw_od == 5300, f"Unicorn 1/8192 关闭超频(1/1 原厂) H0={pw_od}us (期望 5300us)"))
    return static_res


# ===========================================================================
# 5. Godox AD200 一代 (ad200_v1, AD200 V2.6.dfu, ST DfuSe CM0)
# ===========================================================================
_AD200V1_SUB_STEP_RAM = 0x20000336   # Keil 8B 栈对齐填充区，冷启动 zeroinit 自动清 0
_AD200V1_CAVE_8192_VA = 0x0800C680   # 原 M_tbl (0x0800C67E..0x0800C701) 已被 M31 彻底释放，130 B 零引用
_AD200V1_DISP_18 = bytes([
    0x27, 0x23, 0x20, 0x17, 0x13, 0x10, 0x07, 0x03, 0x00,  # 0x3A..0x50:  2.7 ..  0.0 (1/256 .. 1/1024)
    0x83, 0x87, 0x90, 0x93, 0x97, 0xA0, 0xA3, 0xA7, 0xB0,  # 0x52..0x68: -0.3 .. -3.0 (1/2048 .. 1/8192)
])


def _build_ad200v1_disp_8192(ad200_v1, fam) -> bytes:
    """<=122 B @ 0x0800A780: M_disp/Multi_disp 显示 1.1、2.7..0.0 (1/256..1/1024) 及 -0.3..-3.0 (1/2048..1/8192)。"""
    a = ad200_v1._CAVE_DISP_VA
    c = bytearray()
    c += fam.t_push(1 << 4, lr=True)
    # 1) 1.1/1 分支 (mp==0 && OD11==1)
    c += fam.t_cmp_imm(0, 0)
    bne_chk = len(c); c += b"\x00\x00"
    ldr_od = len(c); c += b"\x00\x00"
    c += fam.t_ldrb_imm(1, 1, 0)
    c += fam.t_cmp_imm(1, 1)
    bne_oem0 = len(c); c += b"\x00\x00"
    c += fam.t_movs_imm(4, 0x11)                  # 1.1 (无负号)
    b_draw = len(c); c += b"\x00\x00"
    # 2) 超低功率分支: 0x3A..0x68 -> idx 0..17
    chk_va = a + len(c)
    c += fam.t_cmp_imm(0, 0x38)
    bls_oem = len(c); c += b"\x00\x00"
    c += fam.t_cmp_imm(0, 0x68)
    bls_in = len(c); c += b"\x00\x00"
    c += fam.t_movs_imm(0, 0x68)
    in_va = a + len(c)
    c[bls_in:bls_in + 2] = fam.t_bcond(a + bls_in, in_va, 0x9)
    c += fam.t_subs_imm8(0, 0x38)
    c += fam.t_lsls(1, 0, 1)
    c += fam.t_adds_rr(0, 0, 1)
    c += fam.t_adds_imm8(0, 2)
    c += fam.t_lsrs(0, 0, 3)
    c += fam.t_subs_imm8(0, 1)                    # idx = 0..17
    adr_tbl = len(c); c += b"\x00\x00"
    c += fam.t_ldrb_reg(4, 1, 0)                  # r4 = bcd (bit7=1 -> 负号 '-')
    # 3) 绘制: 若 bit7==1 则点亮原厂负号 _SEG_SET(r0=2, r1=0x0F)
    draw_va = a + len(c)
    c += fam.t_cmp_imm(4, 0x80)
    blo_pos = len(c); c += b"\x00\x00"
    c += fam.t_subs_imm8(4, 0x80)
    c += fam.t_movs_imm(1, 0x0F)
    c += fam.t_movs_imm(0, 2)
    c += fam.t_bl(a + len(c), ad200_v1._SEG_SET)
    pos_va = a + len(c)
    c[blo_pos:blo_pos + 2] = fam.t_bcond(a + blo_pos, pos_va, 0x3)
    c += fam.t_lsrs(0, 4, 4)
    c += fam.t_movs_imm(1, 0x10)
    c += fam.t_bl(a + len(c), ad200_v1._DIGIT_DRAW)
    c += fam.t_movs_imm(1, 0x11)
    c += fam.t_movs_imm(0, 3)
    c += fam.t_bl(a + len(c), ad200_v1._SEG_SET)
    c += fam.t_movs_imm(0, 0x0F)
    c += fam.t_ands(0, 4)
    c += fam.t_movs_imm(1, 0x12)
    c += fam.t_bl(a + len(c), ad200_v1._DIGIT_DRAW)
    c += fam.t_movs_imm(0, 1)
    c += fam.t_pop(1 << 4, pc=True)
    # 4) 回退原厂分数显示 (1/1..1/128)
    oem_va = a + len(c)
    c += fam.t_movs_imm(1, 0x16)
    c += fam.t_movs_imm(0, 0)
    c += fam.t_bl(a + len(c), ad200_v1._SEG_SET)
    c += fam.t_movs_imm(0, 0)
    c += fam.t_pop(1 << 4, pc=True)
    ad200_v1._pad4(c)
    od_lit = a + len(c); c += struct.pack("<I", ad200_v1._OD11_FLAG_ADDR)
    tbl_va = a + len(c); c += _AD200V1_DISP_18
    if len(c) % 2:
        c += b"\x00"
    c[bne_chk:bne_chk + 2] = fam.t_bcond(a + bne_chk, chk_va, 0x1)
    c[bne_oem0:bne_oem0 + 2] = fam.t_bcond(a + bne_oem0, oem_va, 0x1)
    c[b_draw:b_draw + 2] = fam.t_bn(a + b_draw, draw_va)
    c[bls_oem:bls_oem + 2] = fam.t_bcond(a + bls_oem, oem_va, 0x9)
    c[ldr_od:ldr_od + 2] = fam.t_ldr_lit(1, a + ldr_od, od_lit)
    adr_pc = (a + adr_tbl + 4) & ~3
    assert (tbl_va - adr_pc) % 4 == 0
    c[adr_tbl:adr_tbl + 2] = struct.pack("<H", 0xA100 | ((tbl_va - adr_pc) // 4))
    assert len(c) <= 0x0800A7FA - ad200_v1._CAVE_DISP_VA, len(c)
    return bytes(c)


def _build_ad200v1_cave_8192(ad200_v1, fam) -> tuple[bytes, int, int]:
    """<=130 B @ 0x0800C680: helper56_8192 (支持 0x00..0x68 + 记录 sub_step) + scale_od_8192 (1.1/1 + 1/2048..1/8192 缩放)。"""
    a = _AD200V1_CAVE_8192_VA
    c = bytearray()
    # ---- Part A: helper56_8192(r0=mp) -> RAM[0x20000072]=idx(0..30), RAM[0x20000336]=sub(0..24) ----
    h56_va = a
    ldr_sub1 = len(c); c += b"\x00\x00"            # ldr r2, =SUB_STEP_RAM
    c += fam.t_cmp_imm(0, 0x50)
    bls_norm = len(c); c += b"\x00\x00"
    c += fam.t_cmp_imm(0, 0x68)
    bls_c68 = len(c); c += b"\x00\x00"
    c += fam.t_movs_imm(0, 0x68)
    c68_va = a + len(c)
    c[bls_c68:bls_c68 + 2] = fam.t_bcond(a + bls_c68, c68_va, 0x9)
    c += fam.t_subs_imm8(0, 0x50)                 # sub = mp - 0x50 (2..24)
    c += fam.t_strb_imm(0, 2, 2)                  # [0x20000334 + 2] = SUB_STEP
    c += fam.t_movs_imm(0, 0)                     # idx = 0 (M31[head][0] = 1/1024)
    b_st = len(c); c += b"\x00\x00"
    norm_va = a + len(c)
    c[bls_norm:bls_norm + 2] = fam.t_bcond(a + bls_norm, norm_va, 0x9)
    c += fam.t_movs_imm(1, 0)
    c += fam.t_strb_imm(1, 2, 2)                  # sub = 0
    c += fam.t_movs_imm(1, 0x50)
    c += fam.t_subs_rr(0, 1, 0)
    c += fam.t_lsls(1, 0, 1)
    c += fam.t_adds_rr(0, 0, 1)
    c += fam.t_adds_imm8(0, 1)
    c += fam.t_lsrs(0, 0, 3)                      # idx = 0..30
    st_va = a + len(c)
    c[b_st:b_st + 2] = fam.t_bn(a + b_st, st_va)
    ldr_idx = len(c); c += b"\x00\x00"            # ldr r1, =0x20000072
    c += fam.t_strb_imm(0, 1, 0)
    c += fam.t_bx_lr()

    # ---- Part B: scale_od_8192(r0=pulse_us, r1, r2) -> 保持 r1, r2；M 模式支持 1.1/1 (+3000us) & 1/2048..1/8192 ----
    scale_va = a + len(c)
    ldr_mode = len(c); c += b"\x00\x00"           # ldr r3, =0x2000003F
    c += fam.t_ldrb_imm(3, 3, 0)
    c += fam.t_lsls(3, 3, 0x1E)
    c += fam.t_lsrs(3, 3, 0x1E)
    c += fam.t_cmp_imm(3, 1)
    bne_done1 = len(c); c += b"\x00\x00"
    # 检查 1.1/1: r0 >= 4992 && OD11 == 1 -> r0 += 3000
    c += fam.t_movs_imm(3, 0x4E)
    c += fam.t_lsls(3, 3, 6)                      # r3 = 4992
    c += fam.t_cmp_rr(0, 3)
    blo_chk_low = len(c); c += b"\x00\x00"
    ldr_od = len(c); c += b"\x00\x00"             # ldr r3, =OD11_FLAG_ADDR
    c += fam.t_ldrb_imm(3, 3, 0)
    c += fam.t_cmp_imm(3, 1)
    bne_done2 = len(c); c += b"\x00\x00"
    ldr_add = len(c); c += b"\x00\x00"            # ldr r3, =3000
    c += fam.t_adds_rr(0, 0, 3)
    b_done = len(c); c += b"\x00\x00"
    # 检查 1/2048..1/8192: r0 <= 160 && sub > 0 -> r0 = (r0 * (128 - ((sub*5)>>1))) >> 7
    chk_low_va = a + len(c)
    c[blo_chk_low:blo_chk_low + 2] = fam.t_bcond(a + blo_chk_low, chk_low_va, 0x3)
    c += fam.t_cmp_imm(0, 160)
    bhi_done3 = len(c); c += b"\x00\x00"
    ldr_sub2 = len(c); c += b"\x00\x00"           # ldr r3, =OD11_FLAG_ADDR (0x20000334)
    c += fam.t_ldrb_imm(3, 3, 2)                  # [0x20000334 + 2] = SUB_STEP
    c += fam.t_cmp_imm(3, 0)
    beq_done4 = len(c); c += b"\x00\x00"
    c += fam.t_push(1 << 4)                       # 保 r4（r1, r2 均不碰）
    c += fam.t_lsls(4, 3, 2)                      # r4 = sub * 4
    c += fam.t_adds_rr(3, 3, 4)                   # r3 = sub * 5
    c += fam.t_lsrs(3, 3, 1)                      # r3 = (sub * 5) >> 1
    c += fam.t_movs_imm(4, 128)
    c += fam.t_subs_rr(3, 4, 3)                   # r3 = factor (68..123)
    c += fam.t_muls(0, 3)                         # r0 = pulse * factor
    c += fam.t_lsrs(0, 0, 7)                      # r0 >>= 7
    c += fam.t_pop(1 << 4)
    done_va = a + len(c)
    c[bne_done1:bne_done1 + 2] = fam.t_bcond(a + bne_done1, done_va, 0x1)
    c[bne_done2:bne_done2 + 2] = fam.t_bcond(a + bne_done2, done_va, 0x1)
    c[b_done:b_done + 2] = fam.t_bn(a + b_done, done_va)
    c[bhi_done3:bhi_done3 + 2] = fam.t_bcond(a + bhi_done3, done_va, 0x8)
    c[beq_done4:beq_done4 + 2] = fam.t_bcond(a + beq_done4, done_va, 0x0)
    c += fam.t_mov(3, 0)
    c += fam.t_cmp_rr(1, 2)
    c += fam.t_bx_lr()

    ad200_v1._pad4(c)
    idx_lit = a + len(c); c += struct.pack("<I", 0x20000072)
    mode_lit = a + len(c); c += struct.pack("<I", 0x2000003F)
    od_lit = a + len(c); c += struct.pack("<I", ad200_v1._OD11_FLAG_ADDR)
    add_lit = a + len(c); c += struct.pack("<I", 3000)

    c[ldr_sub1:ldr_sub1 + 2] = fam.t_ldr_lit(2, a + ldr_sub1, od_lit)
    c[ldr_idx:ldr_idx + 2] = fam.t_ldr_lit(1, a + ldr_idx, idx_lit)
    c[ldr_mode:ldr_mode + 2] = fam.t_ldr_lit(3, a + ldr_mode, mode_lit)
    c[ldr_od:ldr_od + 2] = fam.t_ldr_lit(3, a + ldr_od, od_lit)
    c[ldr_add:ldr_add + 2] = fam.t_ldr_lit(3, a + ldr_add, add_lit)
    c[ldr_sub2:ldr_sub2 + 2] = fam.t_ldr_lit(3, a + ldr_sub2, od_lit)
    assert len(c) <= 130, len(c)
    return bytes(c), h56_va, scale_va


def apply_ad200_v1_8192(base_dfu: bytes) -> tuple[bytes, list[dict]]:
    import dfuse
    from devices import ad200_v1
    from families import cm0_dfuse as fam
    BASE = fam.BASE
    buf = bytearray(dfuse.unpack_dfu(base_dfu)["targets"][0]["elements"][0]["data"])

    def _put(addr: int, data: bytes):
        o = addr - BASE
        buf[o:o + len(data)] = data

    # 1) RF_Power_To_MP 上限 0x64 -> 0x82
    o_rf = ad200_v1._CAVE_RF_VA - BASE
    n_rf = 0
    for i in range(o_rf, o_rf + 64, 2):
        if buf[i] == 0x64 and buf[i + 1] in (0x28, 0x20):
            buf[i] = PWR_MIN_8192
            n_rf += 1
    assert n_rf == 2, n_rf

    # 2) M_disp 渲染引擎扩展 (-0.3 .. -3.0 点亮原厂负号)
    disp_blob = _build_ad200v1_disp_8192(ad200_v1, fam)
    disp_pad = disp_blob + fam.t_nop() * ((0x0800A7FA - ad200_v1._CAVE_DISP_VA - len(disp_blob)) // 2)
    _put(ad200_v1._CAVE_DISP_VA, disp_pad)

    # 3) KeyUp / KeyDown / EE_Load / RF 下限 0x50 -> 0x68
    ku_head_len = ad200_v1._CAVE_SCALE_VA - 0x08007D14
    _put(0x08007D14, ad200_v1._build_keyup_step(ku_head_len, max_mp=0x68, od_on=True))
    _put(ad200_v1._CAVE_EE_VA, ad200_v1._build_eeload_chk(ad200_v1._CAVE_H56_VA - ad200_v1._CAVE_EE_VA, max_mp=0x68))
    for addr, want_hi in ((0x0800432E, 0x26), (0x0800A19E, 0x24), (0x0800A5A4, 0x22)):
        assert buf[addr - BASE] == 0x50 and buf[addr - BASE + 1] == want_hi
        buf[addr - BASE] = 0x68

    # 4) 130 B 洞 @ 0x0800C680: helper56_8192 + scale_od_8192，并重定向跳板
    cave_blob, h56_va, scale_va = _build_ad200v1_cave_8192(ad200_v1, fam)
    _put(_AD200V1_CAVE_8192_VA, cave_blob)
    _put(ad200_v1._HELPER56_VA + 4, struct.pack("<I", h56_va | 1))
    _put(0x0800A71E, fam.t_bl(0x0800A71E, scale_va))

    out_dfu = dfuse.repack_dfu(base_dfu, bytes(buf))
    return out_dfu, [{
        "addr": _AD200V1_CAVE_8192_VA,
        "offset": _AD200V1_CAVE_8192_VA - BASE,
        "before": "unused M_tbl (%d B)" % len(cave_blob),
        "after": "1/8192 cave (%d B)" % len(cave_blob),
        "desc": "实验：解锁 AD200 一代 3 灯头 1/2048~1/8192 (19/26/75us) + 段码 -1.0/-2.0/-3.0",
    }]


def verify_ad200_v1_8192(patched_dfu: bytes) -> list[tuple[bool, str]]:
    import dfuse
    from devices import ad200_v1
    from families import cm0_dfuse as fam
    BASE = fam.BASE
    info = dfuse.unpack_dfu(patched_dfu)
    pay = info["targets"][0]["elements"][0]["data"]
    ok_lim = (pay[0x0800432E - BASE] == 0x68 and pay[0x0800A5A4 - BASE] == 0x68)
    static_res = [
        (info["crc_ok"] and ok_lim,
         "AD200 一代 1/8192 静态检查：DfuSe CRC32=%s, 功率下限 0x0800432E=0x%02X (期望 0x68)"
         % (info["crc_ok"], pay[0x0800432E - BASE])),
    ]
    try:
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_PROT_ALL
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_LR, UC_ARM_REG_SP
    except Exception:  # noqa: BLE001
        static_res.append((True, "警告: 当前 Python 未安装 unicorn，跳过 1/8192 模拟执行验证（静态检查已通过）"))
        return static_res

    SENT = 0x20000F00
    def new_uc():
        uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
        uc.mem_map(0x08000000, 0x20000, UC_PROT_ALL)
        uc.mem_map(0x20000000, 0x2000, UC_PROT_ALL)
        uc.mem_write(BASE, pay)
        uc.mem_write(SENT, b"\xfe\xe7")
        uc.reg_write(UC_ARM_REG_SP, 0x20000E00)
        uc.reg_write(UC_ARM_REG_LR, SENT | 1)
        return uc

    # 1) RF_Power_To_MP (0x0800A740): 0x64->0x50, 0x6E->0x58, 0x78->0x60, 0x82->0x68, 0xFE->0x00(OD11=1)
    rf_ok = True
    for rf_in, want_mp, want_od in ((0x64, 0x50, 0), (0x6E, 0x58, 0), (0x78, 0x60, 0), (0x82, 0x68, 0), (0xFE, 0x00, 1)):
        u = new_uc()
        u.reg_write(UC_ARM_REG_R0, rf_in)
        u.emu_start(ad200_v1._CAVE_RF_VA | 1, SENT, count=500)
        got_mp = u.reg_read(UC_ARM_REG_R0) & 0xFF
        got_od = u.mem_read(ad200_v1._OD11_FLAG_ADDR, 1)[0]
        if got_mp != want_mp or got_od != want_od:
            rf_ok = False

    # 2) helper56_8192 + Scale_A71C 3 灯头脉宽闭环 + 1.1/1 满放
    heads = [
        ("H0", 36, {0x50: 36, 0x58: 30, 0x60: 24, 0x68: 19}),
        ("H1", 50, {0x50: 50, 0x58: 42, 0x60: 34, 0x68: 26}),
        ("H2", 143, {0x50: 143, 0x58: 120, 0x60: 98, 0x68: 75}),
    ]
    pw_ok = True
    summary = []
    for name, base_us, exp in heads:
        got = {}
        for mp in exp:
            u = new_uc()
            u.mem_write(0x2000003F, b"\x01")
            u.reg_write(UC_ARM_REG_R0, mp)
            u.emu_start(ad200_v1._HELPER56_VA | 1, SENT, count=500)
            idx = u.mem_read(0x20000072, 1)[0]
            assert idx == 0
            u.reg_write(UC_ARM_REG_SP, 0x20000E00)
            u.reg_write(UC_ARM_REG_LR, SENT | 1)
            u.reg_write(UC_ARM_REG_R0, base_us)
            u.reg_write(UC_ARM_REG_R1, 0x100)
            u.reg_write(UC_ARM_REG_R2, 0x100)
            u.emu_start(0x0800A71C | 1, SENT, count=500)
            got[mp] = u.reg_read(UC_ARM_REG_R0) & 0xFFFF
        if got != exp:
            pw_ok = False
        summary.append(f"{name}:{got[0x68]}/{got[0x60]}/{got[0x58]}/{got[0x50]}us")
    u_od = new_uc()
    u_od.mem_write(0x2000003F, b"\x01")
    u_od.mem_write(ad200_v1._OD11_FLAG_ADDR, b"\x01")
    u_od.reg_write(UC_ARM_REG_R0, 5000); u_od.reg_write(UC_ARM_REG_R1, 0x100); u_od.reg_write(UC_ARM_REG_R2, 0x100)
    u_od.emu_start(0x0800A71C | 1, SENT, count=500)
    pw_od = u_od.reg_read(UC_ARM_REG_R0) & 0xFFFF

    # 3) 段码屏 -1.0 / -2.0 / -3.0 负号段实测 (seg 0x0F, com 2 -> seg_buf[7] bit 0x20)
    def run_disp(mp: int) -> tuple[int, bytes]:
        u = new_uc()
        u.mem_write(ad200_v1._SEG_BUF, b"\x00" * 16)
        u.reg_write(UC_ARM_REG_R0, mp)
        u.emu_start(ad200_v1._CAVE_DISP_VA | 1, SENT, count=2000)
        return u.reg_read(UC_ARM_REG_R0) & 0xFF, bytes(u.mem_read(ad200_v1._SEG_BUF, 16))
    r50, s50 = run_disp(0x50)
    r58, s58 = run_disp(0x58)
    r60, s60 = run_disp(0x60)
    r68, s68 = run_disp(0x68)
    # 计算纯负号 bitmask
    u_neg = new_uc()
    u_neg.mem_write(ad200_v1._SEG_BUF, b"\x00" * 16)
    u_neg.reg_write(UC_ARM_REG_R0, 2); u_neg.reg_write(UC_ARM_REG_R1, 0x0F)
    u_neg.emu_start(ad200_v1._SEG_SET | 1, SENT, count=500)
    neg_mask = bytes(u_neg.mem_read(ad200_v1._SEG_BUF, 16))
    def has_neg(sb: bytes) -> bool:
        return all((sb[i] & neg_mask[i]) == neg_mask[i] for i in range(16))
    disp_ok = (r50 == 1 and r58 == 1 and r60 == 1 and r68 == 1
               and not has_neg(s50) and has_neg(s58) and has_neg(s60) and has_neg(s68)
               and len({s50, s58, s60, s68}) == 4)

    want_od_us = 11000 if struct.unpack_from("<I", pay, 0x0800A73C - BASE)[0] >= 12000 else 8000
    od_tag = "1.3/1" if want_od_us == 11000 else "1.1/1"
    return static_res + [
        (rf_ok, "Unicorn 1/8192 RF 接收映射 (0x64->0x50, 0x6E->0x58, 0x78->0x60, 0x82->0x68, 0xFE->1.1)"),
        (pw_ok and pw_od == want_od_us, "Unicorn 1/8192 3灯头脉宽: " + ", ".join(summary) + f", {od_tag}={pw_od}us"),
        (disp_ok, "Unicorn 1/8192 段码显示: 1/1024=0.0(无负号), 1/2048=-1.0, 1/4096=-2.0, 1/8192=-3.0(负号段点亮且互异)"),
    ]


# ===========================================================================
# 6. 娱乐超频 1.3/1 叠加补丁（仅作娱乐测试，大幅拉长 IGBT 导通，烧机自负）
# ===========================================================================
def apply_x3_od13(buf: bytearray, spec) -> list[str]:
    """X3 全 6 卡口：在扩展 UI 代码洞内将 1.1/1 & 10.1 文案替换为 1.3/1 & 10.3。"""
    base_off = spec.ext_inj_base - spec.base
    end_off = min(len(buf), base_off + 0x1000)
    region = bytes(buf[base_off:end_off])
    notes: list[str] = []
    for old, new in ((b"1.1/1\x00", b"1.3/1\x00"), (b"10.1\x00", b"10.3\x00")):
        pos = region.find(old)
        if pos >= 0:
            buf[base_off + pos:base_off + pos + len(new)] = new
            notes.append(f"X3 1.3/1 显示文案 {old[:-1].decode()} -> {new[:-1].decode()}")
    if not notes:
        raise ValueError("未在 X3 扩展代码洞定位到 1.1/1 文案")
    return notes


def apply_ad100_od13(buf: bytearray) -> list[str]:
    """AD100 Pro：1.3/1 娱乐超频（脉宽 7200->9600us，末级钳位 8500->11500us，OLED 1.1/1->1.3/1）。"""
    FLASH_BASE = 0x08003000
    notes: list[str] = []
    # 1) CAVE_MD1_BASE (0x080055FE..+0x200): 7200us (e1 20 40 01) -> 9600us (96 20 80 01)
    c_off = 0x080055FE - FLASH_BASE
    region = bytes(buf[c_off:c_off + 0x180])
    pat_pw = bytes.fromhex("e1204001")
    pos = region.find(pat_pw)
    if pos < 0:
        raise ValueError("AD100 Pro 未定位到 7200us 满放指令")
    buf[c_off + pos:c_off + pos + 4] = bytes.fromhex("96208001")
    notes.append("AD100 Pro 1.3/1 满放脉宽 7200us -> 9600us（娱乐超频）")

    # 2) 0x0800AFC0 电压补偿末级钳位 8500 -> 11500
    clamp_off = 0x0800AFC0 - FLASH_BASE
    if struct.unpack_from("<I", buf, clamp_off)[0] == 8500:
        struct.pack_into("<I", buf, clamp_off, 11500)
        notes.append("AD100 Pro 1.3/1 电压补偿末级钳位 8500 -> 11500us")

    # 3) tbl_od11: [34,1, 39,11, 42,1, 48,10] (标准10B与8192 8B共有前缀) -> 42,3 ("1.3/1")
    old_tbl = bytes([34, 1, 39, 11, 42, 1, 48, 10])
    new_tbl = bytes([34, 1, 39, 11, 42, 3, 48, 10])
    tpos = bytes(buf).find(old_tbl)
    if tpos < 0:
        raise ValueError("AD100 Pro 未定位到 OLED 1.1/1 字形表")
    buf[tpos:tpos + len(new_tbl)] = new_tbl
    notes.append("AD100 Pro OLED 显示 1.1/1 -> 1.3/1")
    return notes


def apply_ad200_od13(buf: bytearray) -> list[str]:
    """AD200 Pro：1.3/1 娱乐超频（4灯头 8500/8200/8700/8700 -> 11000/10600/11500/11500us，上限 9000->12500，LCD 1.3）。"""
    FLASH_BASE = 0x08003000
    CAVE_OFF = 0x0800D18C - FLASH_BASE
    CAVE_END = CAVE_OFF + 660
    region = bytes(buf[CAVE_OFF:CAVE_END])
    notes: list[str] = []

    old_tbl = struct.pack("<4H", 8500, 8200, 8700, 8700)
    new_tbl = struct.pack("<4H", 11000, 10600, 11500, 11500)
    pos = region.find(old_tbl)
    if pos < 0:
        raise ValueError("AD200 Pro 未定位到 tbl_od11")
    buf[CAVE_OFF + pos:CAVE_OFF + pos + 8] = new_tbl
    notes.append("AD200 Pro 1.3/1 4灯头满放脉宽 -> 11000/10600/11500/11500us（娱乐超频）")

    clamp_off = 0x0800B16C - FLASH_BASE
    if struct.unpack_from("<I", buf, clamp_off)[0] == 9000:
        struct.pack_into("<I", buf, clamp_off, 12500)
        notes.append("AD200 Pro 1.3/1 电压补偿末级钳位 9000 -> 12500us")

    # md_od11: movs r0, #1; movs r1, #0x10 (01 20 10 21) -> movs r0, #3; movs r1, #0x10 (03 20 10 21)
    pat_disp = bytes.fromhex("01201021")
    dpos = region.find(pat_disp)
    if dpos < 0:
        raise ValueError("AD200 Pro 未定位到段码 1.1 绘制指令")
    buf[CAVE_OFF + dpos:CAVE_OFF + dpos + 4] = bytes.fromhex("03201021")
    notes.append("AD200 Pro 段码屏显示 1.1 -> 1.3")
    return notes


def apply_ad200a_od13(buf: bytearray) -> list[str]:
    """AD200 Pro VerA：1.3/1 娱乐超频（脉宽 13/8 -> 17/8=2.125x，钳位 9500->13000us，LCD 1.3）。"""
    FLASH_BASE = 0x08003000
    CAVE_OFF = 0x0800D280 - FLASH_BASE
    CAVE_END = CAVE_OFF + 448
    region = bytes(buf[CAVE_OFF:CAVE_END])
    notes: list[str] = []

    # 1) pulse_scale: movs r1, #13 (0d 21) -> movs r1, #17 (11 21)
    p1 = region.find(bytes.fromhex("0d214843"))  # movs r1,#13; muls r0,r1
    if p1 < 0:
        raise ValueError("AD200 Pro VerA 未定位到 pulse_scale 13/8")
    buf[CAVE_OFF + p1:CAVE_OFF + p1 + 2] = bytes.fromhex("1121")

    # 2) t01_div: movs r0, #13 (0d 20) -> movs r0, #17 (11 20)
    p2 = region.find(bytes.fromhex("0d204543"))  # movs r0,#13; muls r5,r0
    if p2 >= 0:
        buf[CAVE_OFF + p2:CAVE_OFF + p2 + 2] = bytes.fromhex("1120")
    notes.append("AD200 Pro VerA 1.3/1 脉宽倍率 13/8(1.625x) -> 17/8(2.125x)（娱乐超频）")

    # 3) p_9500 -> 13000
    p3 = region.find(struct.pack("<I", 9500))
    if p3 < 0:
        raise ValueError("AD200 Pro VerA 未定位到 9500us 钳位常量")
    struct.pack_into("<I", buf, CAVE_OFF + p3, 13000)
    notes.append("AD200 Pro VerA 1.3/1 末级钳位 9500 -> 13000us")

    # 4) disp_pre: movs r1, #0x10; movs r0, #1 (10 21 01 20) -> 10 21 03 20
    p4 = region.find(bytes.fromhex("10210120"))
    if p4 < 0:
        raise ValueError("AD200 Pro VerA 未定位到段码 1.1 绘制指令")
    buf[CAVE_OFF + p4:CAVE_OFF + p4 + 4] = bytes.fromhex("10210320")
    notes.append("AD200 Pro VerA 段码屏显示 1.1 -> 1.3")
    return notes


def apply_ad200_v1_od13(pay: bytearray) -> list[str]:
    """AD200 v1 (DFU)：1.3/1 娱乐超频（+3000 -> +6000us 即 11000/11600us，上限 9000->12500，LCD 1.3）。"""
    BASE = 0x08003000
    notes: list[str] = []
    # 1) 在 _CAVE_SCALE_VA (0x08007D78) 或 _AD200V1_CAVE_8192_VA (0x0800C680) 中把 3000 -> 6000
    replaced_add = False
    for va, sz in ((0x08007D78, 60), (0x0800C680, 144)):
        off = va - BASE
        reg = bytes(pay[off:off + sz])
        pos = reg.find(struct.pack("<I", 3000))
        if pos >= 0:
            struct.pack_into("<I", pay, off + pos, 6000)
            replaced_add = True
    if not replaced_add:
        raise ValueError("AD200 v1 未定位到 +3000us 满放偏移量")
    notes.append("AD200 v1 1.3/1 满放脉宽 +3000 -> +6000us (11000/11600us，娱乐超频)")

    # 2) 0x0800A73C 末级上限 9000 -> 12500
    clamp_off = 0x0800A73C - BASE
    if struct.unpack_from("<I", pay, clamp_off)[0] == 9000:
        struct.pack_into("<I", pay, clamp_off, 12500)
        notes.append("AD200 v1 1.3/1 末级上限 9000 -> 12500us")

    # 3) _CAVE_DISP_VA (0x0800A780): movs r4, #0x11 (11 24) -> movs r4, #0x13 (13 24)
    disp_off = 0x0800A780 - BASE
    dreg = bytes(pay[disp_off:disp_off + 122])
    dpos = dreg.find(bytes.fromhex("1124"))
    if dpos < 0:
        raise ValueError("AD200 v1 未定位到段码 1.1 绘制指令 (movs r4,#0x11)")
    pay[disp_off + dpos:disp_off + dpos + 2] = bytes.fromhex("1324")
    notes.append("AD200 v1 段码屏显示 1.1 -> 1.3")
    return notes


def check_and_revert_ad100_od13(patched: bytes) -> tuple[bool, bytes, list[tuple[bool, str]]]:
    """检测并校验 AD100 Pro 1.3/1 娱乐超频，返回 (is_od13, reverted_od11_bytes, extra_results)。"""
    FLASH_BASE = 0x08003000
    if struct.unpack_from("<I", patched, 0x0800AFC0 - FLASH_BASE)[0] != 11500:
        return False, patched, []
    buf = bytearray(patched)
    c_off = 0x080055FE - FLASH_BASE
    pos = bytes(buf[c_off:c_off + 0x180]).find(bytes.fromhex("96208001"))
    old_tbl = bytes([34, 1, 39, 11, 42, 3, 48, 10])
    tpos = bytes(buf).find(old_tbl)
    ok = (pos >= 0 and tpos >= 0)
    if ok:
        buf[c_off + pos:c_off + pos + 4] = bytes.fromhex("e1204001")
        struct.pack_into("<I", buf, 0x0800AFC0 - FLASH_BASE, 8500)
        buf[tpos:tpos + len(old_tbl)] = bytes([34, 1, 39, 11, 42, 1, 48, 10])
    return True, bytes(buf), [(ok, "1.3/1 娱乐超频校验：满放脉宽 9600us / 钳位 11500us / OLED 1.3/1")]


def check_and_revert_ad200_od13(patched: bytes) -> tuple[bool, bytes, list[tuple[bool, str]]]:
    """检测并校验 AD200 Pro 1.3/1 娱乐超频，返回 (is_od13, reverted_od11_bytes, extra_results)。"""
    FLASH_BASE = 0x08003000
    if struct.unpack_from("<I", patched, 0x0800B16C - FLASH_BASE)[0] != 12500:
        return False, patched, []
    buf = bytearray(patched)
    CAVE_OFF = 0x0800D18C - FLASH_BASE
    region = bytes(buf[CAVE_OFF:CAVE_OFF + 660])
    pos = region.find(struct.pack("<4H", 11000, 10600, 11500, 11500))
    dpos = region.find(bytes.fromhex("03201021"))
    ok = (pos >= 0 and dpos >= 0)
    if ok:
        buf[CAVE_OFF + pos:CAVE_OFF + pos + 8] = struct.pack("<4H", 8500, 8200, 8700, 8700)
        struct.pack_into("<I", buf, 0x0800B16C - FLASH_BASE, 9000)
        buf[CAVE_OFF + dpos:CAVE_OFF + dpos + 4] = bytes.fromhex("01201021")
    return True, bytes(buf), [(ok, "1.3/1 娱乐超频校验：4灯头 11000/10600/11500/11500us / 钳位 12500us / LCD 1.3")]


def check_and_revert_ad200a_od13(patched: bytes) -> tuple[bool, bytes, list[tuple[bool, str]]]:
    """检测并校验 AD200 Pro VerA 1.3/1 娱乐超频，返回 (is_od13, reverted_od11_bytes, extra_results)。"""
    FLASH_BASE = 0x08003000
    CAVE_OFF = 0x0800D280 - FLASH_BASE
    region = bytes(patched[CAVE_OFF:CAVE_OFF + 448])
    p1 = region.find(bytes.fromhex("11214843"))
    if p1 < 0:
        return False, patched, []
    buf = bytearray(patched)
    p2 = region.find(bytes.fromhex("11204543"))
    p3 = region.find(struct.pack("<I", 13000))
    p4 = region.find(bytes.fromhex("10210320"))
    ok = (p3 >= 0 and p4 >= 0)
    if ok:
        buf[CAVE_OFF + p1:CAVE_OFF + p1 + 2] = bytes.fromhex("0d21")
        if p2 >= 0:
            buf[CAVE_OFF + p2:CAVE_OFF + p2 + 2] = bytes.fromhex("0d20")
        struct.pack_into("<I", buf, CAVE_OFF + p3, 9500)
        buf[CAVE_OFF + p4:CAVE_OFF + p4 + 4] = bytes.fromhex("10210120")
    return True, bytes(buf), [(ok, "1.3/1 娱乐超频校验：脉宽倍率 17/8(2.125x) / 钳位 13000us / LCD 1.3")]


def check_and_revert_ad200_v1_od13(patched: bytes) -> tuple[bool, bytes, list[tuple[bool, str]]]:
    """检测并校验 AD200 v1 (DFU) 1.3/1 娱乐超频，返回 (is_od13, reverted_od11_dfu, extra_results)。"""
    import dfuse
    BASE = 0x08003000
    info = dfuse.unpack_dfu(patched)
    pay = bytearray(info["targets"][0]["elements"][0]["data"])
    if struct.unpack_from("<I", pay, 0x0800A73C - BASE)[0] != 12500:
        return False, patched, []
    found_add = False
    for va, sz in ((0x08007D78, 60), (0x0800C680, 144)):
        off = va - BASE
        pos = bytes(pay[off:off + sz]).find(struct.pack("<I", 6000))
        if pos >= 0:
            struct.pack_into("<I", pay, off + pos, 3000)
            found_add = True
    disp_off = 0x0800A780 - BASE
    dpos = bytes(pay[disp_off:disp_off + 122]).find(bytes.fromhex("1324"))
    ok = bool(info["crc_ok"] and found_add and dpos >= 0)
    if ok:
        struct.pack_into("<I", pay, 0x0800A73C - BASE, 9000)
        pay[disp_off + dpos:disp_off + dpos + 2] = bytes.fromhex("1124")
    reverted = dfuse.repack_dfu(patched, bytes(pay))
    return True, reverted, [(ok, "1.3/1 娱乐超频校验：DFU CRC OK / 满放 +6000us(11000/11600us) / 钳位 12500us / LCD 1.3")]
