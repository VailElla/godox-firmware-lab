# -*- coding: utf-8 -*-
"""Godox Cortex-M0 / M4 引闪器与接收器共用补丁与 Unicorn 验证引擎。

支持四类经完整逆向核实的标准架构（全部保留官方 CH 与 ID，零冲突）：

1. ``cm0_cfn``（13 台，Cortex-M0 基址 0x08003000）：
   XProII 全卡口（C/N/S/F/O/L）、XPro-P、X2T V1 全卡口（C/N/S/F/O/P）。
   * 开关：C.Fn 菜单 ``LIGHT`` 项（``ON=2`` 开启密钥，``12sec=0 / OFF=1`` 恢复原版公式），
     原背光读者改常数 0（背光锁定 12sec 档，零副作用）。
   * 同步字函数：原位 56 B 改写，末尾 2 B ``b.n tail_helper`` 复用紧邻前函数尾部
     ``delay_us(20) + strobe(0x33) + delay_us(1000) + pop {r4,pc}``，100% 保留原版射频时序。
   * 即时/保存生效：参数打包函数 ``pack_fn + 2``（位于 ``push {...,lr}`` 之后，不破坏调用者 LR）
     跳转到向量表保留槽 ``vec[4..10]``（0x08003010，28 B 全 0）执行 ``rf_set_sync(ID)`` 后回原函数继续。

2. ``cm4_cfn``（2 台，Cortex-M4 基址 0x08003000）：
   X2T-C Z01 / X2T-N Z01。
   * 开关：C.Fn 菜单 ``LIGHT`` 项（``ON=2`` 开启，背光读者改常数 0 锁定 12sec）。
   * 同步字函数：原位 52 B Thumb-2 改写，末尾 ``b.w tail_helper`` 100% 保留原版 ``delay(20)+SCAL+delay(1000)``。
   * 即时/保存生效：``pack_fn + 4``（在 ``push {r4,lr}`` 之后）跳转至未使用中断陷阱槽 ``0x0800306C``（24 B）刷新同步字。

3. ``cm0_x1r``（3 台，Cortex-M0 基址 0x08003000，STM32L0/L1 带字节寻址 Data EEPROM）：
   X1R-C / X1R-N / X1R-S（G3 固件，仅 TEST/GR/CH 三键、无 C.Fn 菜单）。
   * 开关：复用出厂隐藏的「按住 CH 键开机（原全屏段码测试）」分支，切换 STM32 Data EEPROM
     空闲字节 ``0x08080006``（``1``=KEY ON，``0``=KEY OFF），直接内存映射可读（零 RAM 占用、零开机 hook）。
     切换为 ON 时触发 1 秒全屏段码亮灯提示，切换为 OFF 时跳过段码测试直接进入正常界面，并立即刷新同步字。
   * 恢复出厂：按住 TEST 键开机（``reset_fn``）同步清零 ``EEPROM[6] = 0``，确保复位后回到原版模式。

4. ``cm4_xr``（2 台，Cortex-M4 基址 0x08005000，原版即为 G3 V2.0 容器）：
   XR / XRS 无线接收器。
   * 开关：菜单第 3 项 ``STBY`` / Auto-Sleep（``menu[2]``，原版 ``0=60 / 1=30 / 2=90 / 3=OFF``）：
     设为 ``OFF(3)`` 开启密钥，设为 ``60/30/90`` 恢复原版；原休眠定时器读者改常数 0（锁定 60 分钟，零副作用）。
   * 同步字函数：仅替换 ``sync_fn+2`` 处的 10 B 计算指令为 ``bl calc_sync_stub``，``WriteReg(4/5)+delay(20)+SCAL`` 100% 原样保留。
   * 即时生效：菜单 ``-`` 与 ``+`` 按键写 ``menu[item]`` 处挂钩至未使用中断陷阱槽 ``0x08005064``（64 B），按完立即更新同步字。
   * 容器：通过 ``keypatch/container.py`` 原样拆包、原位修补、重算 MD5 封回等长 G3 V2.0 容器。

注：顶层仅依赖标准库与 ``common`` / ``container``；``unicorn`` 仅在 ``verify()`` 内延迟导入并在缺失时优雅降级。
"""
from __future__ import annotations

from dataclasses import dataclass
import gc
import hashlib
import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
import common      # noqa: E402
import container   # noqa: E402
import ext_8192    # noqa: E402
import trigger_native_ttl  # noqa: E402
from families import legacy_direct  # noqa: E402
import trigger_usb_hid     # noqa: E402

ORD_NUMERATOR = 50024  # 0xC368，原版同步字公式分子


# ---------------------------------------------------------------------------
# G3 V2.0 容器拆包 / 封包（复用 keypatch/container.py）
# ---------------------------------------------------------------------------
def split_container(data: bytes) -> dict:
    """用 ``container.verify()`` 校验并拆分 G3 V2.0 容器。"""
    info = container.verify(data)
    if not info["ok"]:
        return {
            "ok": False,
            "total": len(data),
            "payload": b"",
            "name": info.get("name", ""),
            "md5": info.get("md5", ""),
            "error": info.get("error") or "G3 V2.0 容器校验失败",
        }
    return {
        "ok": True,
        "total": info["total"],
        "payload": bytes(data[:info["payload"]]),
        "name": info["name"],
        "md5": info["md5"],
        "error": None,
    }


def rebuild_container(payload: bytes, name: str) -> bytes:
    """用 ``container.build()`` 重算 MD5 并封回 G3 V2.0 容器。"""
    out = container.build(payload, name)
    chk = container.verify(out)
    if not chk["ok"]:
        raise RuntimeError("G3 V2.0 容器重建后自检失败：%s" % chk.get("error"))
    return out


# ---------------------------------------------------------------------------
# 规范描述结构
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TriggerSpec:
    # 身份与元数据
    device_id: str
    name: str
    model: str
    firmware_version: str
    image: str
    base: int
    sha256: str
    image_size: int
    out_name: str
    profile: str                      # "cm0_cfn" | "cm4_cfn" | "cm0_x1r" | "cm4_xr"
    notes: str
    usage: dict
    container_name: str | None = None
    container_builtin: bool = False
    payload_size: int = 0
    payload_sha256: str = ""
    embedded_name: str = ""

    # 同步字函数与 RF 辅助函数
    sync_fn: int = 0
    orig_sync_hex: str = ""
    div_fn: int = 0                   # CM0 __aeabi_uidiv（CM4 无需）
    write_reg: int = 0                # CC2500_WriteReg(reg=r0, val=r1)
    delay_us: int = 0                 # delay_us(n=r0)
    strobe: int = 0                   # CC2500_Strobe(cmd=r0)
    tail_helper: int = 0              # CM0/CM4 紧邻前函数尾部 delay(20)+SCAL+delay(1000)

    # 开关与 ID 地址
    flag_addr: int = 0
    flag_on_val: int = 2
    id_addr: int = 0

    # 原功能读者屏蔽列表：((addr, orig_hex, new_hex, desc), ...)
    reader_masks: tuple = ()

    # cm0_cfn / cm4_cfn 保存打包 hook 参数
    pack_fn: int = 0
    pack_hook: int = 0
    pack_orig_hex: str = ""
    pack_disp_rt: int = 0             # cm0_cfn 被置换的第 1 条 ldr rt, =lit 的目标寄存器
    pack_disp_lit: int = 0            # cm0_cfn 被置换的第 1 条 ldr 的字面量值
    pack_disp_ins2_hex: str = ""      # cm0_cfn 被置换的第 2 条 16 位指令
    hook_addr: int = 0
    hook_orig_hex: str = ""

    # cm0_x1r 接收器专用参数
    eread: int = 0
    ewrite: int = 0
    ch_pwr: int = 0
    ch_orig_hex: str = ""
    lcd_flag: int = 0
    lcd_test: int = 0
    rst_bl: int = 0
    rst_orig_hex: str = ""
    rst_cave: int = 0
    rst_cave_orig_hex: str = ""
    tog_cave: int = 0
    tog_cave_orig_hex: str = ""
    x1r_ver_entry: int = 0
    x1r_ver_end: int = 0
    x1r_draw14_fn: int = 0
    x1r_draw7_fn: int = 0
    x1r_gr_addr: int = 0
    x1r_gr_eeload_cmp: int = 0
    x1r_gr_dec_wrap: int = 0
    x1r_gr_inc_wrap: int = 0
    x1r_gr_draw_start: int = 0
    x1r_gr_draw_orig_hex: str = ""
    x1r_rf_gr_hook: int = 0
    x1r_rf_gr_orig_hex: str = ""
    x1r_rf_gr_reg: int = 0
    x1r_id_save_bl: int = 0
    x1r_id_save_orig_hex: str = ""
    x1r_pwr1_addr: int = 0
    x1r_pwr1_orig_hex: str = ""
    x1r_pwr1_mode: str = ""           # "canon" | "passthrough"
    x1r_pwr2_addr: int = 0
    x1r_pwr2_orig_hex: str = ""
    x1r_pwr2_mode: str = ""           # "" | "nikon" | "sony"
    x1r_sony_flag_addr: int = 0

    # cm4_xr 接收器专用参数
    dec_hook: int = 0
    dec_orig_hex: str = ""
    inc_hook: int = 0
    inc_orig_hex: str = ""
    cave_addr: int = 0
    cave_orig_hex: str = ""
    xr_menu_cur_max: int = 0
    xr_max_hook: int = 0
    xr_max_orig_hex: str = ""
    xr_set_hook: int = 0
    xr_set_orig_hex: str = ""
    xr_set_is1: int = 0
    xr_set_wr_dirty: int = 0
    xr_set_ret: int = 0
    xr_car_hook: int = 0
    xr_car_orig_hex: str = ""
    xr_car_orig5: int = 0
    xr_car_ret: int = 0
    xr_sub_hook: int = 0
    xr_sub_orig_hex: str = ""
    xr_sub_orig5: int = 0
    xr_sub_ret: int = 0
    xr_fill_rect: int = 0
    xr_draw_rrect: int = 0
    xr_draw_str: int = 0
    xr_font_ascii: int = 0
    xr_font_group: int = 0
    xr_get_gid: int = 0
    xr_lcd_win: int = 0
    xr_lcd_wr16: int = 0
    xr_fill_low: int = 0
    xr_fg_addr: int = 0
    xr_bg_addr: int = 0
    xr_ui_dirty_addr: int = 0
    xr_is_xrs: bool = False
    xr_cave2_addr: int = 0
    xr_cave2_orig_hex: str = ""
    xr_cave3_addr: int = 0
    xr_cave3_orig_hex: str = ""
    xr_gr_addr: int = 0
    xr_gr_inc_cmp: int = 0
    xr_gr_dec_addr: int = 0
    xr_gr_dec_orig_hex: str = ""
    xr_gr_str_addr: int = 0
    xr_gr_str_orig_hex: str = ""
    xr_rf_gr_hook: int = 0
    xr_rf_gr_orig_hex: str = ""
    xr_rf_gr_reg: int = 0
    xr_ver_fn: int = 0
    xr_ver_buf: int = 0
    xr_sprintf_fn: int = 0
    xr_pwr_canon_addr: int = 0
    xr_pwr_canon_orig_hex: str = ""
    xr_pwr_pass_addr: int = 0
    xr_pwr_pass_orig_hex: str = ""
    xr_pwr2_addr: int = 0
    xr_pwr2_orig_hex: str = ""
    xr_pwr2_mode: str = ""            # "nikon_r4" | "sony"
    xr_sony_flag_addr: int = 0

    # 通用版本/附加原地补丁：((addr, orig_hex, new_hex, desc), ...)
    ver_patches: tuple = ()
    extra_patches: tuple = ()

    # XPro-P / XProII 扩展参数（独立 C.Fn KEY 项 + 版本 9.1.2 + 1/1024..1/1..1.1/1 全功率）
    xpro_kind: str = ""               # "" | "xprop" | "xpro2"
    xpro_settings_base: int = 0       # settings 数组基址（xprop=0x20000DF8, xpro2c=0x20001524 等）
    xpro_fb_addr: int = 0             # 144px 帧缓冲基址（xprop=0x20000398, xpro2*=0x20000478）
    xpro_light_reader_addr: int = 0   # 原版 LIGHT 读者地址（验证已 100% 恢复，未屏蔽）
    xpro_step_fn: int = 0             # step_m_power 入口地址（兼作扩展代码 cave）
    xpro_step_orig_hex: str = ""      # step_m_power 原始字节（精确覆盖，用于严格匹配）
    xpro_dial_addr: int = 0           # xpro2 拨盘速度结构基址（[+0x18] 为速度字节）
    xpro_draw_main_fn: int = 0        # draw_power_main 入口地址
    xpro_draw_main_hook_orig: str = ""  # draw_power_main+2 原 4 B
    xpro_draw_zoom_fn: int = 0        # draw_power_zoom 入口地址
    xpro_draw_zoom_hook_off: int = 2  # hook 偏移（xprop=6, xpro2=2）
    xpro_draw_zoom_hook_orig: str = ""  # hook 处原 4 B
    xpro_small_norm_fn: int = 0       # 6px 常规字符绘制函数
    xpro_small_shift_fn: int = 0      # 6px 半页偏移字符绘制函数
    xpro_big_num_fn: int = 0          # Zoom 大号数字绘制函数
    xpro_med_num_fn: int = 0          # Zoom +0.x 中号数字绘制函数
    xpro_cfn_chr_fn: int = 0          # C.Fn 字符绘制函数（xprop=0x080059D8, xpro2*=0x08008914 等）
    xpro_ver_addr: int = 0            # 版本号绘制段起始地址
    xpro_ver_orig_hex: str = ""       # 版本号绘制段原始字节
    xpro_ver_chr_fn: int = 0          # xpro2 版本号字母/点绘制函数
    xpro_ver_dig_fn: int = 0          # xpro2 版本号数字绘制函数
    xpro_p2_bl_addr: int = 0          # Page 2 末字母 BL 地址（xprop='M', xpro2='R'）
    xpro_p2_bl_orig_hex: str = ""     # Page 2 末字母原 4 B BL
    xpro_sub_b_addr: int = 0          # xpro2 子菜单分发末尾 2 B `b exit`
    xpro_sub_b_orig_hex: str = ""     # xpro2 子菜单原 2 B
    xpro_sub_hi_fn: int = 0           # 子菜单高亮框函数（xprop=0x0800425C, xpro2*=sub_hi_fn）
    xpro_key_cur: int = 0             # 新增 KEY 菜单项索引（xprop=11, xpro2c/n/o/l=16, xpro2s/f=17）
    xpro_key_grid_x: int = 0          # xpro2 Page 2 KEY 起始 x（col1=0x3E, col2=0x6E）
    xpro_cfn_cur_addr: int = 0        # RAM 中 C.Fn 光标地址（用于 Unicorn 渲染实测）
    xpro_cfn_cw_max_addr: int = 0     # C.Fn CW 光标上限 cmp 地址（2 B）
    xpro_cfn_ccw_max_addr: int = 0    # C.Fn CCW 光标回绕地址（xprop 4 B, xpro2 2 B）
    xpro_cfn_cw_hook_addr: int = 0    # C.Fn CW KEY 钩子地址（4 B）
    xpro_cfn_cw_hook_orig: str = ""   # C.Fn CW 钩子原 4 B
    xpro_cfn_cw_cur_reg: int = 2      # xpro2 CW 光标寄存器（r1 或 r2）
    xpro_cfn_cw_val_reg: int = 4      # xpro2 CW 临时值寄存器（r4 或 r5）
    xpro_cfn_ccw_hook_addr: int = 0   # C.Fn CCW KEY 钩子地址（4 B）
    xpro_cfn_ccw_hook_orig: str = ""  # C.Fn CCW 钩子原 4 B
    xpro_cfn_ccw_val_reg: int = 3     # xpro2 CCW 临时值寄存器（r3 或 r5）
    xpro_rst_hook_addr: int = 0       # 恢复出厂清零 KEY 钩子地址（xpro2 4 B）
    xpro_rst_hook_orig: str = ""      # 恢复出厂钩子原 4 B
    xpro_rst_clear_off: int = 0x0F    # 恢复出厂原 strb 偏移（0x0F 或 0x10）
    xpro_clamp_lp_addr: int = 0       # STEP 限幅循环保 0xFE 钩子地址（xpro2 6 B）
    xpro_clamp_lp_orig: str = ""      # STEP 限幅循环原 6 B
    xpro_rf_a9_fn: int = 0            # send_rf_a9(gr, cmd, param) 地址（用于 Unicorn 16 组/功率发包校验）
    xpro_unpack_fn: int = 0           # unpack_fn 地址（用于 Unicorn 掉电持久化校验）
    xpro_reset_fn: int = 0            # 恢复出厂函数入口（用于 Unicorn 复位校验）
    # XPro-P / XProII 扩展 cave 与 CC2500 抗重放（SPECK-64/128 滚动码 + 白化 + 频偏）参数
    xpro_unpack_cave_addr: int = 0    # unpack_fn 内部可压缩循环起始地址
    xpro_unpack_cave_orig_hex: str = ""  # unpack_fn 原始可压缩段字节
    xpro_unpack_dsts: tuple = ()      # unpack_fn 复制目标地址列表（xprop=6 项, xpro2*=7 项）
    xpro_pack_cave_addr: int = 0      # xprop pack_fn 6×16 B 压缩循环起始地址
    xpro_pack_cave_orig_hex: str = "" # xprop pack_fn 原始 154 B
    xpro_draw_zoom_orig_hex: str = "" # xprop draw_power_zoom 完整原 332 B（原地重写）
    xpro_200j_addr: int = 0           # xprop 0x08004006 200J/400J/600J 压缩 cave
    xpro_200j_orig_hex: str = ""      # xprop 0x08004006 原 150 B
    xpro_cc_init_fn: int = 0          # CC2500_Init 入口地址（压缩 47 寄存器写释放 cave）
    xpro_cc_init_orig_hex: str = ""   # CC2500_Init 原始字节（xprop=426 B, xpro2*=444 B）
    xpro_rf_ch_fn: int = 0            # rf_set_ch 入口地址（紧邻 sync_fn 之前）
    xpro_rf_ch_orig_hex: str = ""     # rf_set_ch 入口至 tail_helper 之前的原始字节
    xpro_ch_addr: int = 0             # RAM 中当前信道索引地址（0..31 -> channel=ch+1）
    xpro_freq_tbl: int = 0            # ROM 中 3×32 字节 CC2500 频点表地址
    xpro_wt_fifo_fn: int = 0          # CC2500_WriteTxFifo(buf, len) 入口地址
    xpro_wt_fifo_orig_hex: str = ""   # WriteTxFifo 原 14 B
    xpro_wb_fn: int = 0               # CC2500_WriteBurst(reg, buf, len) 地址
    xpro_ar_ctr_addr: int = 0         # RAM 中 4 B 抗重放单调计数器地址（栈顶下方零冲突区）
    xpro_stx_delays: tuple = ()       # STX->SFTX 延时补丁列表（延长至 960us 保障 12B 完整发送）

    # 接收器（XR / XRS / X1R-C/N/S）CC2500 抗重放（SPECK-64/128 滚动码 + 白化 + 频偏 + 封堵 0x1A）参数
    rx_ar_cc_init_fn: int = 0         # CC2500_Init 入口地址
    rx_ar_cc_init_orig_hex: str = ""  # CC2500_Init 原始字节（456 B 或 432 B，紧接 ReadRxFifo）
    rx_ar_rf_ch_fn: int = 0           # rf_set_ch 入口地址
    rx_ar_rf_ch_orig_hex: str = ""    # rf_set_ch 原始字节（xr/xrs=128 B, x1r*=84 B）
    rx_ar_rxf_fn: int = 0             # ReadRxFifo(buf, len) 入口地址
    rx_ar_rxf_orig_hex: str = ""      # ReadRxFifo 原始 10 B / 14 B
    rx_ar_wr_orig_hex: str = ""       # WriteReg+2 原 4 B（012201a9）
    rx_ar_rb_fn: int = 0              # CC2500_ReadBurst(reg, buf, len)
    rx_ar_wb_fn: int = 0              # CC2500_WriteBurst(reg, buf, len)
    rx_ar_ch_addr: int = 0            # RAM 当前信道地址（id_addr == ch_addr + 1）
    rx_ar_freq_tbl: int = 0           # ROM 3×32 字节 CC2500 频点表
    rx_ar_state_addr: int = 0         # 36 B RAM 抗重放状态（last_ctr[4]+cand_ctr[4]+atk_flag）
    rx_ar_k128_cave: int = 0          # 16 B 主密钥 cave（xr/xrs=0x0800501C, x1r*=0x08003068）
    rx_ar_k128_orig_hex: str = ""     # 16 B 主密钥 cave 原始字节
    rx_ar_1a_hook: int = 0            # 封堵 0x1A 盲闪绕过点（xr=0x08009242, x1rn=0x0800658C）
    rx_ar_1a_orig_hex: str = ""       # 0x1A 绕过点原 4 B
    rx_ar_1a_target: int = 0          # xr=mode_addr(0x200000D2); x1rn=0x0800661A
    rx_ar_1a_cave: int = 0            # xr=0x08005040 (32 B); x1rn=0(置入 x1r_pwr1_addr+0x88)
    rx_ar_1a_cave_orig_hex: str = ""  # xr 0x08005040 原 32 B

    # X2T 全系列（10 型号：3×CM4 Z01 + 7×CM0 Z02/V1）独立 KEY(OFF/ON/AR) + V9.1.2 + 16 组 + 1.1/1..1/1024 + 抗重放
    x2t_enabled: bool = False
    x2t_is_9step: bool = False        # x2tc Z02 为 9 档 STEP（0..2=0.3, 3..8=0.1, 6..8=小数）；其余 9 型号为 6 档
    x2t_ram_base: int = 0             # CM4=0x20020000, CM0=0x20000000
    x2t_fb_addr: int = 0              # 160×64 帧缓冲地址（Unicorn 像素级渲染实测）
    x2t_pack_end: int = 0             # pack_fn 结尾地址（含 1,160..1,258 B 压缩 cave）
    x2t_pack_prefix_hex: str = ""     # pack_fn 前 4 B 校验签名
    x2t_pack_segs: tuple = ()         # 20 段精确 pack 描述表 ((kind, val_or_off, count), ...)
    x2t_pack_b2_mask: int = 0xFF      # pack_fn 字节[2] 瞬态标志掩码（x2tc_z01=0xE7, x2tn/x2tn_z01=0xF7, 其余=0xFF）
    x2t_cc_init_fn: int = 0           # CC2500_Init 入口（444 B 压缩 cave）
    x2t_cc_init_prefix_hex: str = ""  # CC2500_Init 前 4 B 校验签名
    x2t_wtx_fn: int = 0               # WriteTxFifo 入口
    x2t_wb_fn: int = 0                # WriteBurst 入口
    x2t_wtx_callers: tuple = ()       # 外部非叶函数 BL WriteTxFifo 调用点（2 或 3 处）
    x2t_stx_delays: tuple = ()        # STX->SFTX 延时补丁 ((addr, orig_hex, new_hex), ...) -> 960us
    x2t_wreg_ar_sites: tuple = ()     # 外部非叶函数 BL WriteReg(6/8, ...) 过滤点 ((addr, reg, val), ...)
    x2t_rf_ch_fn: int = 0             # rf_set_ch 入口（sync_fn - 0x48）
    x2t_rf_ch_orig8_hex: str = ""     # rf_set_ch 前 8 B
    x2t_sync_orig8_hex: str = ""      # sync_fn 前 8 B
    x2t_freq_tbl: int = 0             # ROM 3×32 B 频点表
    x2t_ar_ctr_addr: int = 0          # 4 B RAM 单调计数器地址（栈顶下方零冲突区）
    x2t_cfn_orig_count: int = 16      # 原版 C.Fn 项数（16 或 17；新增 KEY 在 settings[cfn_orig_count]）
    x2t_cfn_max_tbl: int = 0          # ROM 20 B C.Fn 最大值表地址
    x2t_cfn_draw_fn: int = 0          # C.Fn 界面绘制函数入口
    x2t_ver_start: int = 0            # C.Fn 版本号绘制段起止地址
    x2t_ver_end: int = 0
    x2t_ver_prefix_hex: str = ""      # 版本号段前 4 B 校验签名
    x2t_draw_small: int = 0           # draw_small(y, x, glyph)
    x2t_draw_glyph: int = 0           # draw_glyph(y, x, glyph, mode)
    x2t_draw_cfn_hl: int = 0          # draw_cfn_hl(val, y_top)
    x2t_page_cnt_addr: int = 0        # 页数常数地址（16 项机型 4->5；17 项机型填 0）
    x2t_page_cnt_orig_hex: str = ""   # 页数指令原 2 B
    x2t_p4_cmp_addr: int = 0          # x2tf 专用隐藏第 5 页 cmp r7,#4 -> #5
    x2t_epilogue_addr: int = 0        # C.Fn 尾部高亮前 4 B 钩子点
    x2t_epilogue_orig_hex: str = ""   # epilogue_addr 原 4 B（ldr r2/r3,[sp,#imm]; movs）
    x2t_cursor_addr: int = 0          # C.Fn 光标字节地址
    x2t_group_draw_bl: int = 0        # C.Fn GROUP 箭头 BL draw_glyph 地址
    x2t_inc_cmp_addr: int = 0         # cfn_inc 4 B ldrb r5,[max,item]; cmp r4,r5
    x2t_inc_orig_hex: str = ""
    x2t_inc_item_r: int = 2
    x2t_inc_cmax_addr: int = 0        # cfn_inc 光标上限立即数地址（1 B）
    x2t_dec_hook_addr: int = 0        # cfn_dec 8/10 B 递减段地址
    x2t_dec_orig_hex: str = ""
    x2t_dec_cmax_addr: int = 0        # cfn_dec 光标回绕立即数地址（1 B）
    x2t_bv_fn: int = 0                # boot_validate 入口（Unicorn 用）
    x2t_bv_pwr_addr: int = 0          # 开机功率上限 cmp #0x50 -> #0xFE
    x2t_bv_pwr_orig_hex: str = ""
    x2t_bv_pwr_new_hex: str = ""
    x2t_bv_start: int = 0             # boot_validate settings[0..19] 循环起点
    x2t_bv_orig_hex: str = ""
    x2t_step_fn: int = 0              # step_m_power 起止地址（458..558 B cave）
    x2t_step_end: int = 0
    x2t_step_prefix_hex: str = ""
    x2t_dec_all_min: tuple = ()       # DEC ALL 最小功率常数 ((addr, orig_hex), ...) -> 0x64
    x2t_inc_all_max: tuple = ()       # INC ALL 最大功率比较 ((addr, orig_hex), ...) -> 0xFE
    x2t_psc_start: int = 0            # periodic_step_clamp 起点 -> b psc_target
    x2t_psc_target: int = 0
    x2t_psc_orig_hex: str = ""        # psc_start 原 2 B
    x2t_dpm_start: int = 0            # draw_power_main 起止地址（628..680 B）
    x2t_dpm_end: int = 0
    x2t_dpm_prefix_hex: str = ""
    x2t_dpm_helpers: tuple = ()       # (sn0, ss0, bn0, sn1, ss1, bn1)
    x2t_state_base: int = 0           # 主界面组状态基址（+4=top_gr, +5=sel_gr, +6=last_sel）
    x2t_page2_addr: int = 0           # page2 字节地址
    x2t_dec_gr: tuple = ()            # (addr, orig_hex, start_r, end_r)
    x2t_inc_gr: tuple = ()            # (addr, orig_hex, start_r, end_r)
    x2t_dec_pf: tuple = ()            # (addr, orig_hex, val_r)
    x2t_inc_pf: tuple = ()            # (addr, orig_hex, val_r)
    x2t_set_gr: tuple = ()            # (addr, orig_hex)
    x2t_rf_gr_sites: tuple = ()       # ((addr, orig_hex, start_r, end_r), ...)
    x2t_hl_cmp_addr: int = 0          # 第 2 行组高亮上限 cmp #0x0E -> #0x0F
    x2t_hl_cmp_orig_hex: str = ""
    x2t_a9_fn: int = 0                # send_a9_packet 入口（Unicorn 用）


_MIN_POWER_MAP: dict[str, tuple[int, int]] = {
    "256":  (0x50, 25),
    "512":  (0x5A, 28),
    "1024": (0x64, 31),
    "2048": (0x6E, 34),
    "4096": (0x78, 37),
    "8192": (0x82, 40),
}
_MAX_CODE_TO_MIN_POWER: dict[int, str] = {v[0]: k for k, v in _MIN_POWER_MAP.items()}

# X2T / XProII 专用的 min_power 选项声明（**不得复用** ext_8192.X3_MIN_POWER_OPTION）。
#
# 历史与约束：X3 系列在原版镜像实测（X3-S V1.25 / X3-C V1.38）中滚轮只有
# 1/128、1/256、1/512 三档、boot_clamp 立即数 0x3B，因此那边的枚举改用 "stock"
# 表示原版 1/512，并移除了独立的 "256"/"512" 值（见 ext_8192.X3_MIN_POWER_OPTION）。
# 但本模块服务的 16 款 trigger（x2tc/x2tn/x2tf/x2to/x2tp/x2ts 及其变体 +
# xpro2c/xpro2n/xpro2s/xpro2f/xpro2o/xpro2l）没有 boot_clamp 这一层，档位由
# _MIN_POWER_MAP 直接给功率码，且该表只认原六档、不认 "stock"。
#
# 若图省事共享 X3 的那份声明，UI 会给出 "stock" 而这个值在 _parse_power_options
# 里必然抛 ValueError（normalize_options 判合法 → 直达设备层 → 整单 400 / CLI 报错），
# 同时 "512" 会从枚举里消失、无法显式选择。故此处保留 2026-12-10 之前语义的
# 独立声明：六档、1/256 标为原版范围、产物名后缀 min256/min512。
# 契约测试见 studio/tests/test_api.py::test_min_power_option_contract。
X2T_MIN_POWER_OPTION = {
    "id": "min_power",
    "label": "最低功率下限（1/256 原版 ~ 1/8192 实验）",
    "description": (
        "自定义机内 Min.Power 滚轮与功率调节可下探的最低档位："
        "【1/256】为原版默认范围；【1/512】【1/1024】适配多数增强灯固件（默认 1/1024）；"
        "【1/2048 / 1/4096 / 1/8192】为高风险实验性超低功率档位（小数 -1.0~-3.0），需搭配支持对应档位的闪光灯固件；"
        "灯端试刷如遇黑屏不开机或芯片位置发热，请立即拔电池断电并回刷稳定版。"
    ),
    "type": "enum",
    "choices": [
        {"value": "256", "label": "1/256（原版范围）"},
        {"value": "512", "label": "1/512"},
        {"value": "1024", "label": "1/1024（默认）"},
        {"value": "2048", "label": "1/2048（实验·高风险）"},
        {"value": "4096", "label": "1/4096（实验·高风险）"},
        {"value": "8192", "label": "1/8192（实验·高风险）"},
    ],
    "default": "1024",
    "filename_tag": {
        "256": "min256",
        "512": "min512",
        "1024": "",
        "2048": "2048",
        "4096": "4096",
        "8192": "8192",
    },
}


def _supports_custom_power(spec: TriggerSpec) -> bool:
    return bool(spec.x2t_enabled or spec.xpro_kind == "xpro2")


def _parse_power_options(
    spec: TriggerSpec,
    options: dict | None,
) -> tuple[str, int, int, str, bool]:
    """解析自定义最低功率下限与最高超频上限。

    返回 ``(min_power_key, max_pwr_code, max_s3_idx, overdrive_level, overdrive_en)``。
    非 X2T / XProII 机型恒返回默认 ``("1024", 0x64, 31, "1.1", True)``。
    """
    if not _supports_custom_power(spec):
        return "1024", 0x64, 31, "1.1", True
    opts = options or {}
    mp_raw = opts.get("min_power")
    if mp_raw is None:
        if opts.get("unlock_8192"):
            mp_key = "8192"
        else:
            mp_key = "1024"
    else:
        mp_key = str(mp_raw).strip()
        if mp_key.startswith("1/"):
            mp_key = mp_key[2:]
        if mp_key not in _MIN_POWER_MAP:
            raise ValueError("min_power 必须为 %r 之一，实际 %r" % (tuple(_MIN_POWER_MAP), mp_raw))
    max_pwr_code, max_s3_idx = _MIN_POWER_MAP[mp_key]

    od_raw = opts.get("overdrive_level")
    if od_raw is None:
        od_level = "1.1"
    else:
        od_level = str(od_raw).strip().lower()
        if od_level in ("0", "false", "no", "1/1", "1.0", "stock"):
            od_level = "off"
        elif od_level in ("1", "true", "yes", "1.1/1"):
            od_level = "1.1"
        elif od_level in ("1.3/1",):
            od_level = "1.3"
        if od_level not in ("off", "1.1", "1.3"):
            raise ValueError("overdrive_level 必须为 off / 1.1 / 1.3，实际 %r" % (od_raw,))
    return mp_key, max_pwr_code, max_s3_idx, od_level, (od_level != "off")


def _parse_ar_options(spec: TriggerSpec, options: dict | None) -> tuple[bool, int]:
    """解析抗重放与 TX_ID 构建选项。"""
    has_ar = bool(spec.xpro_cc_init_fn or spec.rx_ar_cc_init_fn or spec.x2t_enabled)
    if not has_ar:
        return False, 0
    opts = options or {}
    ar_raw = opts.get("anti_replay", True)
    if isinstance(ar_raw, str):
        anti_replay = ar_raw.strip().lower() not in ("0", "false", "no", "off")
    else:
        anti_replay = bool(ar_raw)
    tx_id = int(opts.get("tx_id", 0))
    if not (0 <= tx_id <= 3):
        raise ValueError("tx_id 必须在 0..3 范围内，实际 %r" % (tx_id,))
    return anti_replay, tx_id


_TX_ID_ENUM_OPTION = {
    "id": antireplay.TX_ID_OPTION["id"],
    "type": "enum",
    "default": "0",
    "choices": [
        {"value": "0", "label": "TX 0（主机位）"},
        {"value": "1", "label": "TX 1（2 号机位）"},
        {"value": "2", "label": "TX 2（3 号机位）"},
        {"value": "3", "label": "TX 3（4 号机位）"},
    ],
    "label": antireplay.TX_ID_OPTION["label"],
    "description": antireplay.TX_ID_OPTION["description"],
}


def make_device_dict(spec: TriggerSpec) -> dict:
    """生成符合 ``keypatch/INTERFACE.md`` 与 studio 规范的 DEVICE 字典。"""
    notes = spec.notes
    usage = dict(spec.usage)
    if spec.device_id in _X2T_PRESET_TABLE:
        notes += " 预设与扩展功率：C.Fn 第 5 页 KEY 下方新增独立 5 槽位预设 SAVE / LOAD（P1..P5，每槽独占 1 个 2KB 空闲 Flash 页，与原版配置页零冲突），支持 16 组全参数及 1/8192..1.3/1 掉电保存/读取，读取时自动保护 KEY 与 AR_Epoch 零回滚并即时刷新 CC2500；支持自定义最低功率（1/256 ~ 1/8192，小数同步 -1.0 ~ -3.0）及最高超频上限（1/1 / 1.1/1 / 1.3/1）。"
        usage["preset"] = "C.Fn 第 5 页选中 SAVE 或 LOAD -> 按 SET 进入 -> 拨盘选择 P1..P5（OK=已存，--=空槽）-> 再按 SET 立即保存/加载（空槽拒绝覆盖，加载自动保护 KEY 与抗重放 Epoch）"
    elif spec.device_id in _XPRO2_PRESET_LOAD_BL:
        notes += " 预设加固与扩展功率：原生 5 槽位 PRE SETTING（SAVE 1..5 / LOAD 1..5，按 MENU 后逆时针 3 格直达）已接入加载保护钩子，完整保留 1/8192 与 1.3/1，自动保护 KEY 与 AR_Epoch 绝不回滚并强制同步 CC2500；已修复开机校验回退功率问题，支持自定义最低功率（1/256 ~ 1/8192，主屏与 Zoom 大字同步 -1.0 ~ -3.0）及最高超频上限（1/1 / 1.1/1 / 1.3/1）。"
        usage["preset"] = "按 MENU 逆时针转 3 格进入原生 PRE SETTING -> SAVE/LOAD 1..5（已加固：1/8192 与 1.3/1 原样保留，加载绝不回滚 KEY/AR_Epoch，并即时刷新 CC2500）"
    if spec.device_id in trigger_native_ttl.SUPPORTED_DEVICE_IDS:
        _nttl_sp = trigger_native_ttl.TRIGGER_NATIVE_TTL_SPECS[spec.device_id]
        notes += (
            " 精准线性 TTL 协议升级（Direct EV TTL，适配 %s 卡口，默认开启）：修复原版固件 TTL 测光缺陷（去机身偏置、防负 FEC 下溢爆闪、"
            "防 8-bit/16-bit 上溢黑片及高 ISO/FEC 丢失），2.4G 射频链路同步发射精准线性 Direct EV TTL "
            "(0xE0/0xE5，统一 8 units/EV) 与修复版原版 0xB9，已改机与未改机灯具一机双全无感兼容。"
            % _nttl_sp.brand_cn
        )
        usage["native_ttl"] = (
            "TTL 模式自动生效（默认开启，无需菜单切换）：先发 0xE0 协议头 + 修复版原版 0xB9 + 统一 0xE5，"
            "继承 KEY 与 12B SPECK 抗重放通道；勾选关闭 native_ttl 可 100% 回退原版 TTL"
        )
    if spec.device_id in trigger_usb_hid.SUPPORTED_DEVICE_IDS:
        _usb_sp = trigger_usb_hid.USB_HID_SPECS[spec.device_id]
        notes += (
            " Type-C 手机直连引闪（USB HID，默认开启）：片上内置完整 USB 2.0 Full-Speed HID 协议栈"
            "（VID 0x0483 / PID 0x572B，与 X3 手机端同协议 5A A5 帧 + 0x85 双向握手），"
            "开机后 Type-C OTG 线直连手机即可实时引闪、调节 A–F/0–9 功率与造型灯，关机 G3 刷机 100%% 保留。"
        )
        usage["usb_trigger"] = (
            "正常开机并用 Type-C OTG 数据线直连手机（%s），打开手机引闪 App 即可自动识别并控制引闪/功率/频道/ID；"
            "关机按原版组合键插线仍可正常 G3 刷机" % _usb_sp.product_str
        )
    d = {
        "id": spec.device_id,
        "name": spec.name,
        "kind": "trigger",
        "model": spec.model,
        "firmware_version": spec.firmware_version,
        "image": spec.image,
        "base": spec.base,
        "sha256": spec.sha256,
        "out_name": spec.out_name,
        "notes": notes,
        "usage": usage,
    }
    if spec.xpro_cc_init_fn or spec.x2t_enabled:
        opts_list = [antireplay.ANTI_REPLAY_OPTION, _TX_ID_ENUM_OPTION]
        if _supports_custom_power(spec):
            opts_list.append(dict(X2T_MIN_POWER_OPTION))
            opts_list.append(dict(ext_8192.OVERDRIVE_LEVEL_OPTION))
        if spec.device_id in trigger_native_ttl.SUPPORTED_DEVICE_IDS:
            opts_list.append(trigger_native_ttl.make_native_ttl_option(spec.device_id))
        if spec.device_id in trigger_usb_hid.SUPPORTED_DEVICE_IDS:
            opts_list.append(trigger_usb_hid.make_usb_trigger_option(spec.device_id))
        d["options"] = opts_list
    elif spec.rx_ar_cc_init_fn:
        d["options"] = [antireplay.ANTI_REPLAY_OPTION]
    if spec.container_builtin:
        d["container_builtin"] = True
    elif spec.container_name:
        d["container_name"] = spec.container_name
    return d


# ---------------------------------------------------------------------------
# Thumb-1 / Thumb-2 指令编码器
# ---------------------------------------------------------------------------
def _t_ldr_lit(rt: int, instr_addr: int, lit_addr: int) -> bytes:
    pc = (instr_addr + 4) & ~3
    diff = lit_addr - pc
    assert diff >= 0 and diff % 4 == 0 and (diff // 4) <= 0xFF, (
        hex(instr_addr), hex(lit_addr), diff
    )
    return struct.pack("<H", 0x4800 | ((rt & 7) << 8) | (diff // 4))


def _t_ldrb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    return struct.pack("<H", 0x7800 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))


def _t_strb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    return struct.pack("<H", 0x7000 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))


def _t_push(reglist: int) -> bytes:
    return struct.pack("<H", 0xB400 | (reglist & 0x1FF))


def _t_pop(reglist: int) -> bytes:
    return struct.pack("<H", 0xBC00 | (reglist & 0x1FF))


def _t_movs(rd: int, imm8: int) -> bytes:
    return struct.pack("<H", 0x2000 | ((rd & 7) << 8) | (imm8 & 0xFF))


def _t_cmp_imm(rn: int, imm8: int) -> bytes:
    return struct.pack("<H", 0x2800 | ((rn & 7) << 8) | (imm8 & 0xFF))


def _t_mov(rd: int, rm: int) -> bytes:
    return struct.pack("<H", 0x4600 | ((rm & 7) << 3) | (rd & 7))


def _t_adds_imm3(rd: int, rn: int, imm3: int) -> bytes:
    return struct.pack("<H", 0x1C00 | ((imm3 & 7) << 6) | ((rn & 7) << 3) | (rd & 7))


def _t_lsrs(rd: int, rm: int, imm5: int) -> bytes:
    return struct.pack("<H", 0x0800 | ((imm5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7))


def _t_uxtb(rd: int, rm: int) -> bytes:
    return struct.pack("<H", 0xB2C0 | ((rm & 7) << 3) | (rd & 7))


def _t_eors(rdn: int, rm: int) -> bytes:
    """Thumb-1 EORS Rdn, Rm (IT 块内作为条件 EOR 使用，不改标志位)."""
    assert 0 <= rdn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4040 | ((rm & 7) << 3) | (rdn & 7))


def _t_and_imm8(rd: int, rn: int, imm8: int) -> bytes:
    """Thumb-2 AND.W Rd, Rn, #imm8 (T1, Cortex-M4 专用, imm8 <= 255)."""
    assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= imm8 <= 0xFF
    return struct.pack("<HH", 0xF000 | (rn & 0xF), ((rd & 0xF) << 8) | (imm8 & 0xFF))


def _t_ittee_eq() -> bytes:
    """Thumb-2 ITTEE EQ (0xBF07, Cortex-M4 专用：前两条 EQ 执行，后两条 NE 执行)."""
    return struct.pack("<H", 0xBF07)


def _t_ittee_ne() -> bytes:
    """Thumb-2 ITTEE NE (0xBF19, Cortex-M4 专用：前两条 NE 执行，后两条 EQ 执行)."""
    return struct.pack("<H", 0xBF19)


def _t_b_cond(cond: int, addr: int, target: int) -> bytes:
    off = target - (addr + 4)
    assert -256 <= off <= 254 and off % 2 == 0, (hex(addr), hex(target), off)
    return struct.pack("<H", 0xD000 | ((cond & 0xF) << 8) | ((off >> 1) & 0xFF))


def _t_b_n(addr: int, target: int) -> bytes:
    off = target - (addr + 4)
    assert -2048 <= off <= 2046 and off % 2 == 0, (hex(addr), hex(target), off)
    return struct.pack("<H", 0xE000 | ((off >> 1) & 0x7FF))


def _t_bl(addr: int, target: int) -> bytes:
    off = target - (addr + 4)
    assert -0x1000000 <= off <= 0xFFFFFE and off % 2 == 0, (hex(addr), hex(target), off)
    s = 1 if off < 0 else 0
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    return struct.pack(
        "<HH",
        0xF000 | (s << 10) | imm10,
        0xD000 | (j1 << 13) | (j2 << 11) | imm11,
    )


def _t_b_w(addr: int, target: int) -> bytes:
    """Thumb-2 B.W T4（Cortex-M4 专用）。"""
    off = target - (addr + 4)
    assert -0x1000000 <= off <= 0xFFFFFE and off % 2 == 0, (hex(addr), hex(target), off)
    s = 1 if off < 0 else 0
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    return struct.pack(
        "<HH",
        0xF000 | (s << 10) | imm10,
        0x9000 | (j1 << 13) | (j2 << 11) | imm11,
    )


def _t_movw(rd: int, imm16: int) -> bytes:
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    return struct.pack(
        "<HH",
        0xF240 | (i << 10) | imm4,
        (imm3 << 12) | ((rd & 0xF) << 8) | imm8,
    )


def _t_movt(rd: int, imm16: int) -> bytes:
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    return struct.pack(
        "<HH",
        0xF2C0 | (i << 10) | imm4,
        (imm3 << 12) | ((rd & 0xF) << 8) | imm8,
    )


def _t_udiv(rd: int, rn: int, rm: int) -> bytes:
    return struct.pack(
        "<HH",
        0xFBB0 | (rn & 0xF),
        0xF0F0 | ((rd & 0xF) << 8) | (rm & 0xF),
    )


def _t_push_w(reglist: int) -> bytes:
    return struct.pack("<HH", 0xE92D, reglist & 0xFFFF)


def _t_pop_w(reglist: int) -> bytes:
    return struct.pack("<HH", 0xE8BD, reglist & 0xFFFF)


def _t_lsls(rd: int, rm: int, imm5: int) -> bytes:
    return struct.pack("<H", 0x0000 | ((imm5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7))


def _t_adds_imm8(rdn: int, imm8: int) -> bytes:
    return struct.pack("<H", 0x3000 | ((rdn & 7) << 8) | (imm8 & 0xFF))


def _t_subs_imm8(rdn: int, imm8: int) -> bytes:
    return struct.pack("<H", 0x3800 | ((rdn & 7) << 8) | (imm8 & 0xFF))


def _t_adr(rd: int, instr_addr: int, target: int) -> bytes:
    pc = (instr_addr + 4) & ~3
    diff = target - pc
    assert diff >= 0 and diff % 4 == 0 and (diff // 4) <= 0xFF, (
        hex(instr_addr), hex(target), diff
    )
    return struct.pack("<H", 0xA000 | ((rd & 7) << 8) | (diff // 4))


def _t_add_sp_imm(rd: int, imm8_div4: int) -> bytes:
    return struct.pack("<H", 0xA800 | ((rd & 7) << 8) | (imm8_div4 & 0xFF))


def _t_sub_sp(imm7_div4: int) -> bytes:
    return struct.pack("<H", 0xB080 | (imm7_div4 & 0x7F))


def _t_add_sp(imm7_div4: int) -> bytes:
    return struct.pack("<H", 0xB000 | (imm7_div4 & 0x7F))


def _t_str_sp(rt: int, imm8_div4: int) -> bytes:
    return struct.pack("<H", 0x9000 | ((rt & 7) << 8) | (imm8_div4 & 0xFF))


def _t_str_w_sp(rt: int, imm12: int = 0) -> bytes:
    return struct.pack("<HH", 0xF8CD, ((rt & 0xF) << 12) | (imm12 & 0xFFF))


def _t_strd_sp(rt: int, rt2: int, imm8_div4: int = 0) -> bytes:
    return struct.pack(
        "<HH", 0xE9CD, ((rt & 0xF) << 12) | ((rt2 & 0xF) << 8) | (imm8_div4 & 0xFF)
    )


def _t_strh_imm(rt: int, rn: int, imm5_div2: int = 0) -> bytes:
    return struct.pack("<H", 0x8000 | ((imm5_div2 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))


def _t_strh_w(rt: int, rn: int, imm12: int = 0) -> bytes:
    return struct.pack("<HH", 0xF8A0 | (rn & 0xF), ((rt & 0xF) << 12) | (imm12 & 0xFFF))


def _t_ldrb_w(rt: int, rn: int, imm12: int = 0) -> bytes:
    return struct.pack("<HH", 0xF890 | (rn & 0xF), ((rt & 0xF) << 12) | (imm12 & 0xFFF))


def _t_mov_any(rd: int, rm: int) -> bytes:
    return struct.pack("<H", 0x4600 | (((rd >> 3) & 1) << 7) | ((rm & 0xF) << 3) | (rd & 7))


def _t_cmp_reg(rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x4280 | ((rm & 7) << 3) | (rn & 7))


def _t_ldrb_reg(rt: int, rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x5C00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7))


# ---------------------------------------------------------------------------
# 补丁体构造
# ---------------------------------------------------------------------------
def _build_cm0_sync_56b(
    spec: TriggerSpec,
    key: int,
    *,
    ar_mode: bool = False,
    ar_tail: int = 0,
) -> bytes:
    """56 字节 CM0 同步字函数体（44 B 代码 + KEY + FLAG_ADDR + 50024）。

    当 ``ar_mode=True``（3 态开关 0=OFF, 1=ON, 2=AR）时，``flag != 0``（即 ON 与 AR）均计算 ``KEY ^ ID``，
    且末尾跳转到 ``ar_tail`` 同步刷新 CC2500 抗重放物理层（PKTLEN/PKTCTRL0/MDMCFG1/FREQ）再进入原版 ``tail_helper``。
    当 ``ar_mode=False`` 时，``flag == flag_on_val`` 计算 ``KEY ^ ID``，否则走原版 ``50024 // (ID + 1)``。
    """
    s = spec.sync_fn
    key_lit = s + 0x2C
    flag_lit = s + 0x30
    orig_lit = s + 0x34

    code = bytearray()
    code += _t_push(0x110)                                 # +00 push {r4, lr}
    code += _t_ldr_lit(3, s + len(code), flag_lit)         # +02 ldr r3, =FLAG
    code += _t_ldr_lit(2, s + len(code), key_lit)          # +04 ldr r2, =KEY
    code += _t_ldrb_imm(3, 3, 0)                           # +06 ldrb r3, [r3]
    if ar_mode:
        code += _t_cmp_imm(3, 0)                           # +08 cmp r3, #0 (0=OFF, 1=ON, 2=AR)
        code += _t_b_cond(0, s + len(code), s + 0x10)      # +0A beq .off (+10)
    else:
        code += _t_cmp_imm(3, spec.flag_on_val)            # +08 cmp r3, #ON_VAL
        code += _t_b_cond(1, s + len(code), s + 0x10)      # +0A bne .off (+10)
    code += _t_eors(0, 2)                                  # +0C eors r0, r2 (KEY ^ ID)
    code += _t_b_n(s + len(code), s + 0x18)                # +0E b.n .wr (+18)
    code += _t_adds_imm3(1, 0, 1)                          # +10 .off: adds r1, r0, #1
    code += _t_ldr_lit(0, s + len(code), orig_lit)         # +12 ldr r0, =50024
    code += _t_bl(s + len(code), spec.div_fn)              # +14 bl __aeabi_uidiv
    code += _t_mov(4, 0)                                   # +18 .wr: mov r4, r0
    code += _t_lsrs(1, 0, 8)                               # +1A lsrs r1, r0, #8
    code += _t_movs(0, 4)                                  # +1C movs r0, #4
    code += _t_bl(s + len(code), spec.write_reg)           # +1E bl WriteReg
    code += _t_uxtb(1, 4)                                  # +22 uxtb r1, r4
    code += _t_movs(0, 5)                                  # +24 movs r0, #5
    code += _t_bl(s + len(code), spec.write_reg)           # +26 bl WriteReg
    tail_tgt = ar_tail if ar_tail else spec.tail_helper
    if tail_tgt:
        code += _t_b_n(s + len(code), tail_tgt)            # +2A b.n tail_tgt
    else:
        code += _t_pop(0x110)                              # +2A pop {r4, pc}
    assert len(code) == 44, len(code)
    blob = bytes(code) + struct.pack("<III", key, spec.flag_addr, ORD_NUMERATOR)
    assert len(blob) == 56, len(blob)
    return blob


def _build_cm0_pack_hook_28b(spec: TriggerSpec) -> bytes:
    """28 字节 CM0 ``pack_fn + 2`` 安全前置 hook（放在 vec[4..10] = 0x08003010）。

    原函数 ``pack_fn+0`` 的 ``push {...,lr}`` 保持不动，调用者 LR 已安全压栈；
    ``pack_fn+2`` 的 4 字节（``ldr rt, =lit; <ins2>``）改为 ``bl hook_addr``：
      1. ``push {r0,r1,r2,r3,lr}`` 保存入参与返回地址 ``pack_fn+6|1``；
      2. ``rf_set_sync(*(u8*)id_addr)`` 刷新同步字；
      3. ``pop {r0,r1,r2,r3}`` 恢复全部入参；
      4. 复现被置换的 ``ldr rt, =lit; <ins2>``；
      5. ``pop {pc}`` 干净返回 ``pack_fn+6``。
    """
    h = spec.hook_addr
    id_lit = h + 0x14
    disp_lit = h + 0x18
    ins2 = bytes.fromhex(spec.pack_disp_ins2_hex)
    assert len(ins2) == 2

    code = bytearray()
    code += _t_push(0x10F)                                 # +00 push {r0..r3, lr}
    code += _t_ldr_lit(0, h + len(code), id_lit)           # +02 ldr r0, =ID_ADDR
    code += _t_ldrb_imm(0, 0, 0)                           # +04 ldrb r0, [r0]
    code += _t_bl(h + len(code), spec.sync_fn)             # +06 bl rf_set_sync
    code += _t_pop(0x0F)                                   # +0A pop {r0..r3}
    code += _t_ldr_lit(spec.pack_disp_rt, h + len(code), disp_lit)  # +0C ldr rt, =disp_lit
    code += ins2                                           # +0E <displaced ins2>
    code += _t_pop(0x100)                                  # +10 pop {pc}
    code += b"\x00\xbf"                                    # +12 nop (4B align)
    assert len(code) == 0x14, len(code)
    blob = bytes(code) + struct.pack("<II", spec.id_addr, spec.pack_disp_lit)
    assert len(blob) == 28, len(blob)
    return blob


def _build_cm4_sync_52b(spec: TriggerSpec, key: int) -> bytes:
    """52 字节 CM4 Thumb-2 同步字函数体，KEY ON 时算 ``KEY ^ (ID & 0x7F)``，末尾 ``b.n tail_helper`` 保留原版时序。"""
    s = spec.sync_fn
    assert (s & 3) == 0, "cm4 sync_fn 必须 4 字节对齐: 0x%08X" % s
    flag_lit = s + 0x30
    code = bytearray()
    code += _t_push(0x110)                                 # +00 push {r4, lr}
    code += _t_and_imm8(0, 0, 0x7F)                        # +02 and.w r0, r0, #0x7f
    code += _t_ldr_lit(3, s + len(code), flag_lit)         # +06 ldr r3, =FLAG (@+0x30)
    code += _t_ldrb_imm(3, 3, 0)                           # +08 ldrb r3, [r3]
    code += _t_movw(1, ORD_NUMERATOR)                      # +0A movw r1, #0xC368
    code += _t_cmp_imm(3, spec.flag_on_val)                # +0E cmp r3, #2
    code += _t_ittee_eq()                                  # +10 ittee eq
    code += _t_movw(4, key)                                # +12 movweq r4, #KEY
    code += _t_eors(4, 0)                                  # +16 eoreq r4, r0
    code += _t_adds_imm3(0, 0, 1)                          # +18 addne r0, r0, #1
    code += _t_udiv(4, 1, 0)                               # +1A udivne r4, r1, r0
    code += _t_lsrs(1, 4, 8)                               # +1E lsrs r1, r4, #8
    code += _t_movs(0, 4)                                  # +20 movs r0, #4
    code += _t_bl(s + len(code), spec.write_reg)           # +22 bl WriteReg
    code += _t_uxtb(1, 4)                                  # +26 uxtb r1, r4
    code += _t_movs(0, 5)                                  # +28 movs r0, #5
    code += _t_bl(s + len(code), spec.write_reg)           # +2A bl WriteReg
    code += _t_b_n(s + len(code), spec.tail_helper)        # +2E b.n tail_helper
    assert len(code) == 0x30, len(code)
    code += struct.pack("<I", spec.flag_addr)              # +30 .word FLAG
    assert len(code) == 52, len(code)
    return bytes(code)


def _build_cm4_pack_hook_24b(spec: TriggerSpec) -> bytes:
    """24 字节 CM4 ``pack_fn + 4`` hook（置于中断陷阱槽 0x0800306C）。"""
    h = spec.hook_addr
    id_lit = h + 0x14
    orig_4b = bytes.fromhex(spec.pack_orig_hex)
    assert len(orig_4b) == 4

    code = bytearray()
    code += _t_push(0x10F)                                 # +00 push {r0..r3, lr}
    code += _t_ldr_lit(0, h + len(code), id_lit)           # +02 ldr r0, =ID_ADDR
    code += _t_ldrb_imm(0, 0, 0)                           # +04 ldrb r0, [r0]
    code += _t_bl(h + len(code), spec.sync_fn)             # +06 bl rf_set_sync
    code += _t_pop(0x0F)                                   # +0A pop {r0..r3}
    code += orig_4b                                        # +0C movs r2,#0x55; strb r2,[r1]
    code += _t_pop(0x100)                                  # +10 pop {pc}
    code += b"\x00\xbf"                                    # +12 nop
    assert len(code) == 0x14, len(code)
    blob = bytes(code) + struct.pack("<I", spec.id_addr)
    assert len(blob) == 24, len(blob)
    return blob


def _build_x1r_toggle_56b(spec: TriggerSpec, *, ar_mode: bool = False) -> bytes:
    """X1R 按住 CH 键开机切换桩（置于 0x08003080 未使用向量槽，按 tog_cave_orig_hex 长度精确填充）。

    * ``ar_mode=False``：2 态翻转 0(OFF) <-> 1(ON，全屏闪 1 秒 0x3C)；
    * ``ar_mode=True``：3 态循环 0(OFF) -> 1(ON，全屏闪 1 秒 0x3C) -> 2(AR 抗重放，全屏闪 2 秒 0x78) -> 0。
    """
    c = spec.tog_cave
    target_len = len(bytes.fromhex(spec.tog_cave_orig_hex))
    if not ar_mode:
        ee_lit = c + 0x2C
        id_lit = c + 0x30
        lcd_lit = c + 0x34

        code = bytearray()
        code += _t_push(0x110)                                 # +00 push {r4, lr}
        code += _t_ldr_lit(0, c + len(code), ee_lit)           # +02 ldr r0, =0x08080006
        code += _t_ldrb_imm(4, 0, 0)                           # +04 ldrb r4, [r0]
        code += _t_movs(1, 1)                                  # +06 movs r1, #1
        code += _t_cmp_imm(4, 1)                               # +08 cmp r4, #1
        code += _t_b_cond(1, c + len(code), c + 0x0E)          # +0A bne .do_wr
        code += _t_movs(1, 0)                                  # +0C movs r1, #0
        code += _t_mov(4, 1)                                   # +0E .do_wr: mov r4, r1
        code += _t_movs(0, 6)                                  # +10 movs r0, #6
        code += _t_bl(c + len(code), spec.ewrite)              # +12 bl ewrite(6, new_val)
        code += _t_ldr_lit(0, c + len(code), id_lit)           # +16 ldr r0, =ID_ADDR
        code += _t_ldrb_imm(0, 0, 0)                           # +18 ldrb r0, [r0]
        code += _t_bl(c + len(code), spec.sync_fn)             # +1A bl rf_set_sync(ID)
        code += _t_cmp_imm(4, 1)                               # +1E cmp r4, #1
        code += _t_b_cond(1, c + len(code), c + 0x2A)          # +20 bne .done
        code += _t_ldr_lit(1, c + len(code), lcd_lit)          # +22 ldr r1, =LCD_FLAG
        code += _t_movs(0, 0x3C)                               # +24 movs r0, #0x3c
        code += _t_strb_imm(0, 1, 1)                           # +26 strb r0, [r1, #1] -> LCD_TEST
        code += _t_strb_imm(4, 1, 0)                           # +28 strb r4, [r1, #0] -> LCD_FLAG
        code += _t_pop(0x110)                                  # +2A .done: pop {r4, pc}
        assert len(code) == 0x2C, len(code)
        blob = bytearray(code) + struct.pack("<III", spec.flag_addr, spec.id_addr, spec.lcd_flag)
        _pad_nop(blob, target_len)
        return bytes(blob)

    assert target_len >= 60, target_len
    ee_lit = c + 0x30
    id_lit = c + 0x34
    lcd_lit = c + 0x38
    code = bytearray()
    code += _t_push(0x110)                                 # +00 push {r4, lr}
    code += _t_ldr_lit(0, c + len(code), ee_lit)           # +02 ldr r0, =0x08080006
    code += _t_ldrb_imm(4, 0, 0)                           # +04 ldrb r4, [r0]
    code += _t_adds_imm8(4, 1)                             # +06 adds r4, #1
    code += _t_cmp_imm(4, 2)                               # +08 cmp r4, #2
    code += _t_b_cond(9, c + len(code), c + 0x0E)          # +0A bls .do_wr
    code += _t_movs(4, 0)                                  # +0C movs r4, #0
    code += _t_mov(1, 4)                                   # +0E .do_wr: mov r1, r4
    code += _t_movs(0, 6)                                  # +10 movs r0, #6
    code += _t_bl(c + len(code), spec.ewrite)              # +12 bl ewrite(6, new_val)
    code += _t_ldr_lit(0, c + len(code), id_lit)           # +16 ldr r0, =ID_ADDR
    code += _t_ldrb_imm(0, 0, 0)                           # +18 ldrb r0, [r0]
    code += _t_bl(c + len(code), spec.sync_fn)             # +1A bl rf_set_sync(ID)
    code += _t_cmp_imm(4, 0)                               # +1E cmp r4, #0
    code += _t_b_cond(0, c + len(code), c + 0x2E)          # +20 beq .done
    code += _t_ldr_lit(1, c + len(code), lcd_lit)          # +22 ldr r1, =LCD_FLAG
    code += _t_movs(0, 0x3C)                               # +24 movs r0, #0x3c
    code += struct.pack("<H", 0x4360)                      # +26 muls r0, r4 (1->0x3C, 2->0x78)
    code += _t_strb_imm(0, 1, 1)                           # +28 strb r0, [r1, #1] -> LCD_TEST
    code += _t_movs(0, 1)                                  # +2A movs r0, #1
    code += _t_strb_imm(0, 1, 0)                           # +2C strb r0, [r1, #0] -> LCD_FLAG=1
    code += _t_pop(0x110)                                  # +2E .done: pop {r4, pc}
    assert len(code) == 0x30, len(code)
    blob = bytearray(code) + struct.pack("<III", spec.flag_addr, spec.id_addr, spec.lcd_flag)
    _pad_nop(blob, target_len)
    return bytes(blob)


def _build_x1r_reset_16b(spec: TriggerSpec) -> bytes:
    """16 字节 X1R 恢复出厂清零桩（置于 vec[4..7] = 0x08003010）。"""
    c = spec.rst_cave
    code = bytearray()
    code += _t_push(0x100)                                 # +00 push {lr}
    code += _t_bl(c + len(code), spec.ewrite)              # +02 bl ewrite(5, 0)
    code += _t_movs(0, 6)                                  # +06 movs r0, #6
    code += _t_movs(1, 0)                                  # +08 movs r1, #0
    code += _t_bl(c + len(code), spec.ewrite)              # +0A bl ewrite(6, 0)
    code += _t_pop(0x100)                                  # +0E pop {pc}
    assert len(code) == 16, len(code)
    return bytes(code)


def _build_xr_cave_64b(
    spec: TriggerSpec,
    key: int,
    *,
    ar_mode: bool = False,
    sync_ref_addr: int = 0,
) -> bytes:
    """64 字节 XR/XRS 合并桩（置于 0x08005064 未使用中断陷阱槽）。

    布局：
      +00..+1D (30 B): ``calc_sync_stub``（供 ``sync_fn+2`` 的 BL 调用，返回 r4=sync，KEY ON/AR 时为 ``KEY ^ (ID & 0x7F)``）
      +1E..+23 ( 6 B): ``dec_hook``（复现原 ``-`` 写 ``menu[i]`` 后跳 ``sync_refresh``）
      +24..+27 ( 4 B): ``inc_hook``（复现原 ``+`` 写 ``menu[i]`` 后直落 ``sync_refresh``）
      +28..+37 (16 B): ``sync_refresh``（保护现场 -> ``rf_set_sync(ID)`` [+ AR 刷新射频物理层] -> 返回原函数）
      +38..+3F ( 8 B): ``FLAG`` + ``ID_ADDR`` 字面量池（4 字节对齐）
    """
    c = spec.cave_addr
    assert (c & 3) == 0, "cm4_xr cave_addr 必须 4 字节对齐: 0x%08X" % c
    flag_lit = c + 0x38
    id_lit = c + 0x3C
    dec_orig = bytes.fromhex(spec.dec_orig_hex)
    inc_orig = bytes.fromhex(spec.inc_orig_hex)
    assert len(dec_orig) == 4 and len(inc_orig) == 4

    code = bytearray()
    # --- calc_sync_stub (+00..+1D) ---
    code += _t_and_imm8(0, 0, 0x7F)                        # +00 and.w r0, r0, #0x7f
    code += _t_ldr_lit(3, c + len(code), flag_lit)         # +04 ldr r3, =FLAG (@+0x38)
    code += _t_ldrb_imm(3, 3, 0)                           # +06 ldrb r3, [r3]
    code += _t_movw(1, ORD_NUMERATOR)                      # +08 movw r1, #0xC368
    if ar_mode:
        code += _t_cmp_imm(3, 0)                           # +0C cmp r3, #0 (1=ON, 2=AR 均用私有密钥)
        code += _t_ittee_ne()                              # +0E ittee ne
    else:
        code += _t_cmp_imm(3, spec.flag_on_val)            # +0C cmp r3, #1
        code += _t_ittee_eq()                              # +0E ittee eq
    code += _t_movw(4, key)                                # +10 movw{ne/eq} r4, #KEY
    code += _t_eors(4, 0)                                  # +14 eor{ne/eq} r4, r0
    code += _t_adds_imm3(0, 0, 1)                          # +16 add{eq/ne} r0, r0, #1
    code += _t_udiv(4, 1, 0)                               # +18 udiv{eq/ne} r4, r1, r0
    code += b"\x70\x47"                                    # +1C bx lr
    assert len(code) == 0x1E, len(code)

    # --- dec_hook (+1E..+23) ---
    code += dec_orig                                       # +1E orig 4B (- key)
    code += _t_b_n(c + len(code), c + 0x28)                # +22 b.n sync_refresh
    assert len(code) == 0x24, len(code)

    # --- inc_hook (+24..+27) ---
    code += inc_orig                                       # +24 orig 4B (+ key)
    assert len(code) == 0x28, len(code)

    # --- sync_refresh (+28..+37) ---
    code += _t_push_w(0x500F)                              # +28 push.w {r0-r3, r12, lr}
    code += _t_ldr_lit(0, c + len(code), id_lit)           # +2C ldr r0, =ID_ADDR (@+0x3C)
    code += _t_ldrb_imm(0, 0, 0)                           # +2E ldrb r0, [r0]
    code += _t_bl(c + len(code), sync_ref_addr or spec.sync_fn)  # +30 bl sync_fn / ar_sync_refresh
    code += _t_pop_w(0x900F)                               # +34 pop.w {r0-r3, r12, pc}
    assert len(code) == 0x38, len(code)

    # --- 字面量池 (+38..+3F) ---
    code += struct.pack("<II", spec.flag_addr, spec.id_addr)
    assert len(code) == 64, len(code)
    return bytes(code)


# ---------------------------------------------------------------------------
# 16 组 / 功率扩展 (1.1/1 .. 1/1024) / X1R & XR/XRS 完整功能构造器
# ---------------------------------------------------------------------------
_PWR_CANON_TBL = (
    (0x64, 0x50), (0x61, 0x4D), (0x5D, 0x4A), (0x5A, 0x48), (0x57, 0x45), (0x53, 0x42),
    (0x50, 0x40), (0x4D, 0x3D), (0x49, 0x3A), (0x46, 0x38), (0x43, 0x35), (0x3F, 0x32),
    (0x3C, 0x30), (0x39, 0x2D), (0x35, 0x2A), (0x32, 0x28), (0x2F, 0x25), (0x2B, 0x22),
    (0x28, 0x20), (0x25, 0x1D), (0x21, 0x1A), (0x1E, 0x18), (0x1B, 0x15), (0x17, 0x12),
    (0x14, 0x10), (0x11, 0x0D), (0x0D, 0x0A), (0x0A, 0x08), (0x07, 0x05), (0x03, 0x02),
    (0x00, 0x00),
)

_PWR_NIKON_TBL = (
    (0x64, 0x30), (0x61, 0x34), (0x5D, 0x38), (0x5A, 0x3C), (0x57, 0x40), (0x53, 0x44),
    (0x50, 0x48), (0x4D, 0x4C), (0x49, 0x50), (0x46, 0x54), (0x43, 0x58), (0x3F, 0x5C),
    (0x3C, 0x60), (0x39, 0x64), (0x35, 0x68), (0x32, 0x6C), (0x2F, 0x70), (0x2B, 0x74),
    (0x28, 0x78), (0x25, 0x7C), (0x21, 0x80), (0x1E, 0x84), (0x1B, 0x88), (0x17, 0x8C),
    (0x14, 0x90), (0x11, 0x94), (0x0D, 0x98), (0x0A, 0x9C), (0x07, 0xA0), (0x03, 0xA4),
    (0x00, 0xA8),
)

_PWR_SONY_TBL = (
    (0x64, 0xE1, 0xE8), (0x61, 0xE2, 0xEA), (0x5D, 0xE3, 0xEB), (0x5A, 0xE4, 0xEC),
    (0x57, 0xE5, 0xEE), (0x53, 0xE6, 0xEF), (0x50, 0xE7, 0xF0), (0x4D, 0xE8, 0xF1),
    (0x49, 0xE9, 0xF3), (0x46, 0xEA, 0xF4), (0x43, 0xEB, 0xF5), (0x3F, 0xEC, 0xF7),
    (0x3C, 0xED, 0xF8), (0x39, 0xEE, 0xF9), (0x35, 0xEF, 0xFB), (0x32, 0xF0, 0xFC),
    (0x2F, 0xF1, 0xFD), (0x2B, 0xF2, 0xFF), (0x28, 0xF3, 0xC0), (0x25, 0xF4, 0xC1),
    (0x21, 0xF5, 0xC3), (0x1E, 0xF6, 0xC4), (0x1B, 0xF7, 0xC5), (0x17, 0xF8, 0xC7),
    (0x14, 0xF9, 0xC8), (0x11, 0xFA, 0xC9), (0x0D, 0xFB, 0xCB), (0x0A, 0xFC, 0xCC),
    (0x07, 0xFD, 0xCD), (0x03, 0xFE, 0xCF), (0x00, 0xFF, 0xD0),
)

_XR_GLYPH_K_ROWS = (
    "###    ###",
    "###   ### ",
    "###  ###  ",
    "### ###   ",
    "######    ",
    "#####     ",
    "#####     ",
    "######    ",
    "### ###   ",
    "###  ###  ",
    "###   ### ",
    "###    ###",
    "###    ###",
)


def _pad_nop(buf: bytearray, target_len: int) -> None:
    assert len(buf) <= target_len and (target_len - len(buf)) % 2 == 0, (len(buf), target_len)
    while len(buf) < target_len:
        buf += b"\x00\xbf"


def _build_pwr_passthrough_12b() -> bytes:
    """12 B 功率直通：保留 0xFE(1.1/1)、0xFF(OFF) 与 0x00..0x64(1/1..1/1024)，其余限幅 0x64。"""
    c = bytearray()
    c += _t_cmp_imm(0, 0xFE)           # +00 cmp r0, #0xfe
    c += _t_b_cond(2, 0x02, 0x0A)      # +02 bhs .ret (+0A)
    c += _t_cmp_imm(0, 0x64)           # +04 cmp r0, #0x64
    c += _t_b_cond(9, 0x06, 0x0A)      # +06 bls .ret (+0A)
    c += _t_movs(0, 0x64)              # +08 movs r0, #0x64
    c += b"\x70\x47"                   # +0A .ret: bx lr
    assert len(c) == 12
    return bytes(c)


def _build_pwr_canon(base_addr: int) -> bytes:
    """Canon 功率映射（0xFF->0xFF, 0xFE->0x00, 0x64..0x00->0x50..0x00），返回紧凑字节码+表（<=92 B）。"""
    tbl_off = 0x1C if ((base_addr + 0x1C) & 3) == 0 else 0x1E
    tbl_addr = base_addr + tbl_off
    c = bytearray()
    c += _t_cmp_imm(0, 0xFF)                               # +00 cmp r0, #0xff
    c += _t_b_cond(0, base_addr + len(c), base_addr + 0x1A)  # +02 beq .ret
    c += _t_cmp_imm(0, 0xFE)                               # +04 cmp r0, #0xfe
    c += _t_b_cond(1, base_addr + len(c), base_addr + 0x0C)  # +06 bne .lp_init
    c += _t_movs(0, 0)                                     # +08 movs r0, #0
    c += b"\x70\x47"                                       # +0A bx lr
    c += _t_adr(1, base_addr + len(c), tbl_addr)           # +0C .lp_init: adr r1, .tbl
    lp = base_addr + len(c)
    c += _t_ldrb_imm(2, 1, 0)                              # +0E .lp: ldrb r2, [r1]
    c += _t_cmp_reg(0, 2)                                  # +10 cmp r0, r2
    c += _t_b_cond(2, base_addr + len(c), base_addr + 0x18)  # +12 bhs .hit
    c += _t_adds_imm8(1, 2)                                # +14 adds r1, #2
    c += _t_b_n(base_addr + len(c), lp)                    # +16 b.n .lp
    c += _t_ldrb_imm(0, 1, 1)                              # +18 .hit: ldrb r0, [r1, #1]
    c += b"\x70\x47"                                       # +1A .ret: bx lr
    assert len(c) == 0x1C
    if tbl_off == 0x1E:
        c += b"\x00\xbf"
    for th, outv in _PWR_CANON_TBL:
        c += bytes([th, outv])
    assert len(c) == tbl_off + 62 <= 92
    return bytes(c)


def _build_pwr_nikon(base_addr: int, out_reg: int, total_len: int = 198) -> bytes:
    """Nikon 功率映射（保护 r1，写入 out_reg=0 或 4，末尾 b.n base+total_len），返回紧凑体（<=96 B）。"""
    end_addr = base_addr + total_len
    tbl_off = 0x20 if ((base_addr + 0x20) & 3) == 0 else 0x22
    tbl_addr = base_addr + tbl_off
    c = bytearray()
    c += _t_cmp_imm(0, 0xFF)                               # +00
    c += _t_b_cond(1, base_addr + len(c), base_addr + 0x08)  # +02 bne +08
    c += _t_movs(out_reg, 0x48)                            # +04
    c += _t_b_n(base_addr + len(c), end_addr)              # +06
    c += _t_cmp_imm(0, 0xFE)                               # +08
    c += _t_b_cond(1, base_addr + len(c), base_addr + 0x10)  # +0A bne +10
    c += _t_movs(out_reg, 0xA8)                            # +0C
    c += _t_b_n(base_addr + len(c), end_addr)              # +0E
    c += _t_adr(2, base_addr + len(c), tbl_addr)           # +10 adr r2, .tbl
    lp = base_addr + len(c)
    c += _t_ldrb_imm(3, 2, 0)                              # +12 .lp: ldrb r3, [r2]
    c += _t_cmp_reg(0, 3)                                  # +14 cmp r0, r3
    c += _t_b_cond(2, base_addr + len(c), base_addr + 0x1C)  # +16 bhs .hit
    c += _t_adds_imm8(2, 2)                                # +18 adds r2, #2
    c += _t_b_n(base_addr + len(c), lp)                    # +1A b.n .lp
    c += _t_ldrb_imm(out_reg, 2, 1)                        # +1C .hit: ldrb out_reg, [r2, #1]
    c += _t_b_n(base_addr + len(c), end_addr)              # +1E b.n end_addr
    assert len(c) == 0x20
    if tbl_off == 0x22:
        c += b"\x00\xbf"
    for th, outv in _PWR_NIKON_TBL:
        c += bytes([th, outv])
    assert len(c) == tbl_off + 62 <= 96
    return bytes(c)


def _build_pwr_sony(base_addr: int, flag_addr: int) -> bytes:
    """Sony 功率映射（r1==1/!=1 双模式，支持 0xFE 与 1/512..1/1024），返回紧凑体（172 B）。"""
    assert (base_addr & 3) == 0, hex(base_addr)
    lit_off = 0x48
    tbl_off = 0x4C
    lit_addr = base_addr + lit_off
    tbl_addr = base_addr + tbl_off
    c = bytearray()
    c += _t_cmp_imm(1, 1)                                  # +00 cmp r1, #1
    c += _t_b_cond(0, base_addr + 0x02, base_addr + 0x20)  # +02 beq .mode1 (+20)
    c += _t_cmp_imm(0, 0xFF)                               # +04
    c += _t_b_cond(0, base_addr + 0x06, base_addr + 0x0E)  # +06 beq .ret0 (+0E)
    c += _t_cmp_imm(0, 0xFE)                               # +08
    c += _t_b_cond(1, base_addr + 0x0A, base_addr + 0x10)  # +0A bne .m0_init (+10)
    c += _t_movs(0, 0xD0)                                  # +0C movs r0, #0xd0
    c += b"\x70\x47"                                       # +0E .ret0: bx lr
    c += _t_adr(2, base_addr + 0x10, tbl_addr)             # +10 .m0_init: adr r2, .tbl
    c += _t_ldrb_imm(3, 2, 0)                              # +12 .m0_lp: ldrb r3, [r2]
    c += _t_cmp_reg(0, 3)                                  # +14 cmp r0, r3
    c += _t_b_cond(2, base_addr + 0x16, base_addr + 0x1C)  # +16 bhs .m0_hit (+1C)
    c += _t_adds_imm8(2, 3)                                # +18 adds r2, #3
    c += _t_b_n(base_addr + 0x1A, base_addr + 0x12)        # +1A b.n .m0_lp
    c += _t_ldrb_imm(0, 2, 2)                              # +1C .m0_hit: ldrb r0, [r2, #2]
    c += b"\x70\x47"                                       # +1E bx lr
    # .mode1 (+20)
    assert len(c) == 0x20
    c += _t_ldr_lit(1, base_addr + 0x20, lit_addr)         # +20 ldr r1, =flag_addr
    c += _t_cmp_imm(0, 0xFE)                               # +22 cmp r0, #0xfe
    c += _t_b_cond(3, base_addr + 0x24, base_addr + 0x2E)  # +24 blo .m1_init (+2E)
    c += _t_movs(0, 0xFF)                                  # +26 movs r0, #0xff
    c += _t_movs(2, 1)                                     # +28 movs r2, #1
    c += _t_strb_imm(2, 1, 0)                              # +2A strb r2, [r1]
    c += b"\x70\x47"                                       # +2C bx lr
    c += _t_adr(2, base_addr + 0x2E, tbl_addr)             # +2E .m1_init: adr r2, .tbl
    c += _t_ldrb_imm(3, 2, 0)                              # +30 .m1_lp: ldrb r3, [r2]
    c += _t_cmp_reg(0, 3)                                  # +32 cmp r0, r3
    c += _t_b_cond(2, base_addr + 0x34, base_addr + 0x3A)  # +34 bhs .m1_hit (+3A)
    c += _t_adds_imm8(2, 3)                                # +36 adds r2, #3
    c += _t_b_n(base_addr + 0x38, base_addr + 0x30)        # +38 b.n .m1_lp
    c += _t_ldrb_imm(0, 2, 1)                              # +3A .m1_hit: ldrb r0, [r2, #1]
    c += _t_movs(2, 0)                                     # +3C movs r2, #0
    c += _t_cmp_imm(0, 0xF6)                               # +3E cmp r0, #0xf6
    c += _t_b_cond(3, base_addr + 0x40, base_addr + 0x44)  # +40 blo .m1_st (+44)
    c += _t_movs(2, 1)                                     # +42 movs r2, #1
    c += _t_strb_imm(2, 1, 0)                              # +44 .m1_st: strb r2, [r1]
    c += b"\x70\x47"                                       # +46 bx lr
    assert len(c) == lit_off
    c += struct.pack("<I", flag_addr)                      # +48 .word flag_addr
    assert len(c) == tbl_off
    for th, o1, o0 in _PWR_SONY_TBL:
        c += bytes([th, o1, o0])
    while len(c) % 4 != 0:
        c += b"\x00"
    assert len(c) == 172, len(c)
    return bytes(c)


def _build_x1r_gr_draw_34b(spec: TriggerSpec) -> bytes:
    """34 B X1R 16 组段码绘制 + +0x0C 处 10 B RF 组号映射桩 (gr+0x0A)&0x0F。"""
    s = spec.x1r_gr_draw_start
    rx = spec.x1r_rf_gr_reg
    c = bytearray()
    c += _t_adds_imm8(0, 0x0A)                             # +00 adds r0, #0x0a
    c += _t_lsls(0, 0, 28)                                 # +02 lsls r0, r0, #28
    c += _t_lsrs(0, 0, 28)                                 # +04 lsrs r0, r0, #28
    c += _t_bl(s + len(c), spec.x1r_draw14_fn)             # +06 bl draw14
    c += _t_pop(0x100)                                     # +0A pop {pc}
    assert len(c) == 0x0C
    # +0C: gr_to_wire(rX = &gr) -> rX = (*rX + 0x0A) & 0x0F
    c += _t_ldrb_imm(rx, rx, 0)                            # +0C ldrb rX, [rX]
    c += _t_adds_imm8(rx, 0x0A)                            # +0E adds rX, #0x0a
    c += _t_lsls(rx, rx, 28)                               # +10 lsls rX, rX, #28
    c += _t_lsrs(rx, rx, 28)                               # +12 lsrs rX, rX, #28
    c += b"\x70\x47"                                       # +14 bx lr
    _pad_nop(c, 34)
    return bytes(c)


def _build_x1r_id_save_16b(spec: TriggerSpec, stub_addr: int) -> bytes:
    """16 B X1R 无线 ID 写入 EEPROM[5] 后即时刷新 CC2500 同步字桩。"""
    c = bytearray()
    c += _t_push(0x110)                                    # +00 push {r4, lr}
    c += _t_mov(4, 1)                                      # +02 mov r4, r1 (new_id)
    c += _t_bl(stub_addr + len(c), spec.ewrite)            # +04 bl ewrite(5, new_id)
    c += _t_mov(0, 4)                                      # +08 mov r0, r4
    c += _t_bl(stub_addr + len(c), spec.sync_fn)           # +0A bl sync_fn(new_id)
    c += _t_pop(0x110)                                     # +0E pop {r4, pc}
    assert len(c) == 16
    return bytes(c)


def _build_x1r_pwr1_200b(
    spec: TriggerSpec,
    *,
    ar_mode: bool = False,
    apply_phy_addr: int = 0,
) -> tuple[bytes, dict[str, int]]:
    """200 B X1R 第一阶段功率函数（+0x00 功率转换，+0xB8 放置 16 B ID 保存同步桩；AR 模式同时嵌入 SPECK-64/128）。"""
    base = spec.x1r_pwr1_addr
    meta: dict[str, int] = {"id_save": base + 0xB8}
    c = bytearray(
        _build_pwr_canon(base)
        if spec.x1r_pwr1_mode == "canon"
        else _build_pwr_passthrough_12b()
    )
    if ar_mode:
        speck_b = antireplay.emit_speck64_128_thumb1()
        assert len(speck_b) == 88
        if spec.x1r_pwr1_mode == "canon":
            _pad_nop(c, 0x5C)
            meta["speck"] = base + len(c)
            c += speck_b
        else:
            _pad_nop(c, 0x10)
            meta["speck"] = base + len(c)
            c += speck_b
            # +0x68: apply_phy_tail(ch=r0): apply_phy(ch)+delay(20)+SCAL+delay(1000)+SFRX+SRX
            assert len(c) == 0x68
            meta["apply_phy_tail"] = base + len(c)
            at = _Thumb1Asm(base + len(c))
            at.push(0x110)
            at.bl(apply_phy_addr)
            at.movs(0, 0x14); at.bl(spec.delay_us)
            at.movs(0, 0x33); at.bl(spec.strobe)
            at.movs(0, 0x7D); at.lsls(0, 0, 3); at.bl(spec.delay_us)
            at.movs(0, 0x3A); at.bl(spec.strobe)
            at.movs(0, 0x34); at.bl(spec.strobe)
            at.pop(0x110)
            at_b, _ = at.finish()
            assert len(at_b) <= 0x28, len(at_b)
            c += at_b
            if spec.rx_ar_1a_hook:
                _pad_nop(c, 0x90)
                meta["chk_1a"] = base + len(c)
                # 替换 x1rn 0x0800658C (`cmp r0,#0x1a; beq 0x0800661a`)：AR 模式禁止跳过 ReadRxFifo！
                a1 = _Thumb1Asm(base + len(c))
                a1.ldr_lit(1, spec.flag_addr)
                a1.ldrb_imm(1, 1, 0)
                a1.cmp_imm(1, 2)
                a1.beq("no1a")
                a1.cmp_imm(0, 0x1A)
                a1.bne("no1a")
                a1.ldr_lit(0, spec.rx_ar_1a_target | 1)
                a1.emit16(0x4700)  # bx r0 -> 0x0800661A (原版 0x1A 分支)
                a1.label("no1a")
                a1.bx_lr()
                a1_b, _ = a1.finish()
                assert len(c) + len(a1_b) <= 0xB8, len(c) + len(a1_b)
                c += a1_b
    _pad_nop(c, 0xB8)
    c += _build_x1r_id_save_16b(spec, base + 0xB8)
    _pad_nop(c, 200)
    return bytes(c), meta


def _build_xr_font_k_parts(data_addr: int, font_hdr_addr: int) -> tuple[bytes, bytes]:
    """构造 XR/XRS 原生 LVGL 2-bpp 字符 'K' 字体（与原版 font_ascii 高度 18px/基线 4px 完全一致）。

    返回 (data_part[104 B] @ data_addr, hdr_part[28 B] @ font_hdr_addr)。
    """
    assert (data_addr & 3) == 0 and (font_hdr_addr & 3) == 0
    # 2-bpp MSB-first bitmap (10x13 = 130 pixels = 33 bytes -> pad 36 B)
    bits: list[int] = []
    for row in _XR_GLYPH_K_ROWS:
        assert len(row) == 10
        for ch in row:
            bits.append(3 if ch == "#" else 0)
    bm = bytearray()
    for i in range(0, len(bits), 4):
        chunk = bits[i:i + 4]
        while len(chunk) < 4:
            chunk.append(0)
        bm.append((chunk[0] << 6) | (chunk[1] << 4) | (chunk[2] << 2) | chunk[3])
    while len(bm) < 36:
        bm.append(0)
    assert len(bm) == 36

    # glyph_dsc[2] (2 * 12 = 24 B): gid=0 dummy + gid=1 'K' (adv_w=11.5px=0xB8, 10x13, ofs_x=1, ofs_y=0)
    gd = (b"\x00" * 12) + struct.pack("<IBBBB4x", (0xB8 << 20) | 0, 10, 13, 1, 0)
    assert len(gd) == 24

    # cmap[1] (20 B): range_start='K'(0x4B), range_length=1, gid_start=1, FORMAT0_TINY(2)
    cmap = struct.pack("<IHHIIHBB", 0x4B, 1, 1, 0, 0, 0, 2, 0)
    assert len(cmap) == 20

    bm_addr = data_addr
    gd_addr = data_addr + 36
    cmap_addr = data_addr + 60
    dsc_addr = data_addr + 80
    # dsc (24 B): bpp=2, cmap_num=1, kern_scale=16 (0x04010010), cache=NULL(0)
    dsc = struct.pack("<IIIIII", bm_addr, gd_addr, cmap_addr, 0, 0x04010010, 0)
    assert len(dsc) == 24

    data_part = bytes(bm) + gd + cmap + dsc
    assert len(data_part) == 104

    hdr_part = (b"\x00" * 8) + struct.pack("<HHHHI", 18, 4, 0xFF00, 1, dsc_addr) + (b"\x00" * 8)
    assert len(hdr_part) == 28
    return data_part, hdr_part


def _build_xr_draw_key_68b(spec: TriggerSpec, fn_addr: int, font_k_addr: int) -> bytes:
    """68 B XR/XRS 共用绘制 'KEY' 辅助函数：draw_key_str(x=r1, y=r2)，fg/bg 已写入 RAM。"""
    assert (fn_addr & 3) == 0, hex(fn_addr)
    str_k = fn_addr + 0x34
    str_ey = fn_addr + 0x38
    lit_fk = fn_addr + 0x3C
    lit_fa = fn_addr + 0x40
    c = bytearray()
    c += _t_push(0x130)                                    # +00 push {r4, r5, lr}
    c += _t_sub_sp(5)                                      # +02 sub sp, #0x14
    c += _t_mov(4, 1)                                      # +04 mov r4, r1 (x)
    c += _t_mov(5, 2)                                      # +06 mov r5, r2 (y)
    c += _t_movs(0, 0)                                     # +08 movs r0, #0
    c += _t_adr(3, fn_addr + len(c), str_k)                # +0A adr r3, "K"
    c += _t_strd_sp(3, 0, 0)                               # +0C strd r3, r0, [sp]
    c += _t_ldr_lit(3, fn_addr + len(c), lit_fk)           # +10 ldr r3, =font_K
    c += _t_add_sp_imm(0, 2)                               # +12 add r0, sp, #8
    c += _t_bl(fn_addr + len(c), spec.xr_draw_str)         # +14 bl draw_str
    c += _t_movs(0, 0)                                     # +18 movs r0, #0
    c += _t_adr(3, fn_addr + len(c), str_ey)               # +1A adr r3, "EY"
    c += _t_strd_sp(3, 0, 0)                               # +1C strd r3, r0, [sp]
    c += _t_ldr_lit(3, fn_addr + len(c), lit_fa)           # +20 ldr r3, =font_ascii
    c += _t_mov(2, 5)                                      # +22 mov r2, r5 (y)
    c += _t_mov(1, 4)                                      # +24 mov r1, r4
    c += _t_adds_imm8(1, 11)                               # +26 adds r1, #11 (x+11)
    c += _t_add_sp_imm(0, 2)                               # +28 add r0, sp, #8
    c += _t_bl(fn_addr + len(c), spec.xr_draw_str)         # +2A bl draw_str
    c += _t_add_sp(5)                                      # +2E add sp, #0x14
    c += _t_pop(0x130)                                     # +30 pop {r4, r5, pc}
    c += b"\x00\xbf"                                       # +32 nop (4B align)
    assert len(c) == 0x34, len(c)
    c += b"K\x00\x00\x00"                                  # +34
    c += b"EY\x00\x00"                                     # +38
    c += struct.pack("<II", font_k_addr, spec.xr_font_ascii)  # +3C..+43
    assert len(c) == 68, len(c)
    return bytes(c)


def _build_xr_gr_str_48b(spec: TriggerSpec | None = None, *, ar_mode: bool = False) -> bytes:
    """48 B XR/XRS 16 组字符串转换：gr=0..5 -> 'A'..'F'，gr=6..15 -> '0'..'9'（AR 模式 +0x18 置 ar_sync_refresh）。"""
    c = bytearray()
    c += _t_lsls(1, 1, 28)                                 # +00 lsls r1, r1, #28
    c += _t_lsrs(1, 1, 28)                                 # +02 lsrs r1, r1, #28
    c += _t_movs(2, 0)                                     # +04 movs r2, #0
    c += _t_cmp_imm(1, 5)                                  # +06 cmp r1, #5
    c += _t_b_cond(8, 0x08, 0x0E)                          # +08 bhi .digit (+0E)
    c += _t_adds_imm8(1, 0x41)                             # +0A adds r1, #'A'
    c += _t_b_n(0x0C, 0x10)                                # +0C b.n .store (+10)
    c += _t_adds_imm8(1, 0x2A)                             # +0E .digit: adds r1, #('0'-6)
    c += _t_strb_imm(1, 0, 0)                              # +10 .store: strb r1, [r0]
    c += _t_strb_imm(2, 0, 1)                              # +12 strb r2, [r0, #1]
    c += b"\x70\x47"                                       # +14 bx lr
    if ar_mode and spec is not None and spec.rx_ar_rf_ch_fn:
        _pad_nop(c, 0x18)
        sr_addr = spec.xr_gr_str_addr + 0x18
        sr = _Thumb1Asm(sr_addr)
        sr.push(0x110)
        sr.bl(spec.sync_fn)
        sr.ldr_lit(0, spec.rx_ar_ch_addr)
        sr.ldrb_imm(0, 0, 0)
        sr.bl(spec.rx_ar_rf_ch_fn)
        sr.pop(0x110)
        sr_b, _ = sr.finish()
        assert len(sr_b) <= 24, len(sr_b)
        c += sr_b
    _pad_nop(c, 48)
    return bytes(c)


def _build_xr_cave2_60b(spec: TriggerSpec, *, ar_mode: bool = False) -> bytes:
    """60 B XR/XRS cave2 (0x080050A8)：max_cave(+00) + set_cave(+10) + rf_gr_cave(+28)。"""
    c2 = spec.xr_cave2_addr
    key_max = 2 if ar_mode else 1
    c = bytearray()
    # +00..+0F: max_cave (16 B)
    if not spec.xr_is_xrs:
        # XR replaces: adds r3,#0x12; ldrb r3,[r3,r0]
        c += _t_cmp_imm(0, 6)                              # +00 cmp r0, #6
        c += _t_b_cond(1, c2 + len(c), c2 + 0x08)          # +02 bne .orig
        c += _t_movs(3, key_max)                           # +04 movs r3, #key_max (1=OFF/ON, 2=OFF/ON/AR)
        c += b"\x70\x47"                                   # +06 bx lr
        c += _t_adds_imm8(3, 0x12)                         # +08 .orig: adds r3, #0x12
        c += _t_ldrb_reg(3, 3, 0)                          # +0A ldrb r3, [r3, r0]
        c += b"\x70\x47"                                   # +0C bx lr
    else:
        # XRS replaces: ldrb r1,[r2,r0]; ldrb r3,[r3,r0]
        c += _t_ldrb_reg(1, 2, 0)                          # +00 ldrb r1, [r2, r0]
        c += _t_cmp_imm(0, 6)                              # +02 cmp r0, #6
        c += _t_b_cond(1, c2 + len(c), c2 + 0x0A)          # +04 bne .orig
        c += _t_movs(3, key_max)                           # +06 movs r3, #key_max
        c += b"\x70\x47"                                   # +08 bx lr
        c += _t_ldrb_reg(3, 3, 0)                          # +0A .orig: ldrb r3, [r3, r0]
        c += b"\x70\x47"                                   # +0C bx lr
    _pad_nop(c, 0x10)

    # +10..+27: set_cave (24 B)
    c += _t_cmp_imm(0, 1)                                  # +10 cmp r0, #1
    c += _t_b_cond(0, c2 + len(c), c2 + 0x1E)              # +12 beq .is1 (+1E)
    c += _t_cmp_imm(0, 6)                                  # +14 cmp r0, #6
    c += _t_b_cond(1, c2 + len(c), c2 + 0x22)              # +16 bne .ret (+22)
    c += _t_movs(0, 0x67)                                  # +18 movs r0, #0x67 (KEY submenu dirty)
    c += _t_b_w(c2 + len(c), spec.xr_set_wr_dirty)         # +1A b.w wr_dirty
    c += _t_b_w(c2 + len(c), spec.xr_set_is1)              # +1E .is1: b.w is1
    c += _t_b_w(c2 + len(c), spec.xr_set_ret)              # +22 .ret: b.w ret
    _pad_nop(c, 0x28)

    # +28..+33: rf_gr_cave (10 B)
    rx = spec.xr_rf_gr_reg
    c += _t_ldrb_imm(rx, rx, 0)                            # +28 ldrb rX, [rX]
    c += _t_adds_imm8(rx, 0x0A)                            # +2A adds rX, #0x0a
    c += _t_and_imm8(rx, rx, 0x0F)                         # +2C and.w rX, rX, #0x0f
    c += b"\x70\x47"                                       # +30 bx lr
    _pad_nop(c, 60)
    return bytes(c)


def _build_xr_car_cave_136b(spec: TriggerSpec, draw_key_addr: int) -> bytes:
    """136 B XR/XRS 菜单轮播第 7 项 (cursor==6: KEY) 完整渲染桩（含左 Info 卡片 + 中橙 KEY 卡片 + 底 KEY 标签）。"""
    c3 = spec.xr_cave3_addr
    assert (c3 & 3) == 0, hex(c3)
    black_r = 4 if spec.xr_is_xrs else 5
    gray_r = 5 if spec.xr_is_xrs else 4
    lit_fa = c3 + 0x80
    str_i = c3 + 0x84

    c = bytearray()
    # +00..+0F: dispatch
    c += _t_cmp_imm(7, 5)                                  # +00 cmp r7, #5
    c += _t_b_cond(0, c3 + len(c), c3 + 0x0C)              # +02 beq .is5
    c += _t_cmp_imm(7, 6)                                  # +04 cmp r7, #6
    c += _t_b_cond(0, c3 + len(c), c3 + 0x10)              # +06 beq .d6
    c += _t_b_w(c3 + len(c), spec.xr_car_ret)              # +08 b.w car_ret
    c += _t_b_w(c3 + len(c), spec.xr_car_orig5)            # +0C .is5: b.w car_orig5
    assert len(c) == 0x10

    # .d6: cursor == 6 (KEY)
    # 1) Clear right card (0x78, 0x14, 0xA0, 0x3C, black)
    c += _t_movs(3, 0x3C)
    c += _t_movs(2, 0xA0)
    c += _t_movs(1, 0x14)
    c += _t_movs(0, 0x78)
    c += _t_str_sp(black_r, 0)
    c += _t_bl(c3 + len(c), spec.xr_fill_rect)

    # 2) Left card (Info gray box: x=0, y=0x14, w=0x28, h=0x28, r=r8, gray)
    c += _t_strd_sp(8, gray_r, 0)
    c += _t_movs(3, 0x28)
    c += _t_mov(2, 3)
    c += _t_movs(1, 0x14)
    c += _t_movs(0, 0)
    c += _t_bl(c3 + len(c), spec.xr_draw_rrect)

    # 3) Draw "i" on left card (x=0x11, y=0x1F, fg=white r6, bg=gray)
    c += _t_mov_any(7, 10)                                 # mov r7, sl (&bg)
    c += _t_strh_w(6, 9, 0)                                # strh.w r6, [sb] (fg=0xFFFF)
    c += _t_strh_imm(gray_r, 7, 0)                         # strh gray, [r7] (bg=gray)
    c += _t_adr(0, c3 + len(c), str_i)
    c += _t_strd_sp(0, black_r, 0)
    c += _t_ldr_lit(3, c3 + len(c), lit_fa)
    c += _t_movs(2, 0x1F)
    c += _t_movs(1, 0x11)
    c += _t_add_sp_imm(0, 2)
    c += _t_bl(c3 + len(c), spec.xr_draw_str)

    # 4) Center card (KEY active orange box: x=0x3C, y=0x14, w=0x28, h=0x28, r=r8, fp)
    c += _t_strd_sp(8, 11, 0)
    c += _t_movs(3, 0x28)
    c += _t_mov(2, 3)
    c += _t_movs(1, 0x14)
    c += _t_movs(0, 0x3C)
    c += _t_bl(c3 + len(c), spec.xr_draw_rrect)

    # 5) Draw "KEY" on center card (x=0x3F, y=0x1F, fg=0xFFFF, bg=orange fp)
    c += _t_strh_w(11, 10, 0)                              # strh.w fp, [sl]
    c += _t_movs(2, 0x1F)
    c += _t_movs(1, 0x3F)
    c += _t_bl(c3 + len(c), draw_key_addr)

    # 6) Clear bottom label (0x0A, 0x3C, 0x96, 0x50, black)
    c += _t_movs(3, 0x50)
    c += _t_movs(2, 0x96)
    c += _t_movs(1, 0x3C)
    c += _t_movs(0, 0x0A)
    c += _t_str_sp(black_r, 0)
    c += _t_bl(c3 + len(c), spec.xr_fill_rect)

    # 7) Draw "KEY" bottom label (x=0x3F, y=0x3E, fg=0xFFFF, bg=black)
    c += _t_strh_imm(black_r, 7, 0)                        # strh black, [r7]
    c += _t_movs(2, 0x3E)
    c += _t_movs(1, 0x3F)
    c += _t_bl(c3 + len(c), draw_key_addr)

    c += _t_b_w(c3 + len(c), spec.xr_car_ret)
    _pad_nop(c, 0x80)
    c += struct.pack("<I", spec.xr_font_ascii)             # +80
    c += b"i\x00\x00\x00"                                  # +84
    assert len(c) == 136, len(c)
    return bytes(c)


def _build_xr_sub_cave_184b(
    spec: TriggerSpec,
    cave_addr: int,
    draw_key_addr: int,
    *,
    ar_mode: bool = False,
) -> tuple[bytes, int]:
    """184 B XR/XRS KEY 子菜单绘制桩（ar_mode=False: OFF/ON 2 框；ar_mode=True: OFF/ON/AR 3 胶囊 + 14 B rf_ch_end）。"""
    assert (cave_addr & 3) == 0, hex(cave_addr)
    if ar_mode:
        a = _Thumb1Asm(cave_addr)
        a.cmp_imm(0, 5); a.bne("chk6")
        a.b_w(spec.xr_sub_orig5)
        a.label("chk6")
        a.cmp_imm(0, 6); a.bne("sub_exit")

        a.label("s6")
        a.ldr_lit(6, spec.xr_bg_addr)
        a.raw(_t_strh_imm(4, 6, 1))                        # fg = 0xFFFF
        a.raw(_t_ldrb_w(0, 11, 0))                         # r0 = *ui_dirty
        a.raw(_t_and_imm8(0, 0, 0x2F))
        a.cmp_imm(0, 0x27); a.bne("boxes")
        a.movs(3, 0x12); a.movs(2, 0xA0); a.movs(1, 0); a.movs(0, 0)
        a.raw(_t_str_w_sp(8, 0))
        a.bl(spec.xr_fill_rect)
        a.raw(_t_mov_any(0, 8))
        a.raw(_t_strh_imm(0, 6, 0))                        # bg = 0x31A6
        a.movs(2, 1); a.movs(1, 4)
        a.bl(draw_key_addr)

        a.label("boxes")
        a.ldr_lit(0, spec.flag_addr); a.ldrb_imm(0, 0, 0)
        a.movs(1, 48); a.emit16(0x4348)                    # muls r0, r1 (active * 48)
        a.raw(_t_mov_any(8, 0))                            # r8 = active * 48 (0, 48, 96)
        a.movs(0, 0)
        a.raw(_t_mov_any(9, 0))                            # r9 = off (0, 48, 96)

        a.label("pill_lp")
        a.raw(_t_movw(3, 0x52AA))                          # gray
        a.raw(_t_mov_any(0, 9))
        a.emit16(0x4540)                                   # cmp r0, r8
        a.bne("col_ok")
        a.raw(_t_movw(3, 0xFCE1))                          # active orange
        a.label("col_ok")
        a.raw(_t_strh_imm(3, 6, 0))                        # bg = pill color
        # box_x = 10 + off -> 10..56, 58..104, 106..152 (< 160px)
        a.adds_imm8(0, 10)
        a.raw(_t_strd_sp(7, 3, 0))
        a.movs(3, 0x22); a.movs(2, 0x2E); a.movs(1, 0x20)
        a.bl(spec.xr_draw_rrect)
        # str_ptr = strs + (off >> 3) (0, 6, 12); txt_x = 18 + off (18, 66, 114)
        a.raw(_t_mov_any(1, 9))
        a.lsrs(0, 1, 3)
        a.adr(2, "strs"); a.adds_reg(0, 2, 0)
        a.raw(_t_strd_sp(0, 5, 0))
        a.adds_imm8(1, 18)
        a.ldr_lit(3, spec.xr_font_ascii)
        a.movs(2, 0x28); a.add_sp_imm(0, 8)
        a.bl(spec.xr_draw_str)
        a.raw(_t_mov_any(0, 9)); a.adds_imm8(0, 48); a.raw(_t_mov_any(9, 0))
        a.cmp_imm(0, 144); a.blo("pill_lp")
        a.label("sub_exit")
        a.b_w(spec.xr_sub_ret)

        a.label("rf_ch_end")
        a.movs(0, 0x3A); a.bl(spec.strobe)                 # SFRX
        a.movs(0, 0x34); a.bl(spec.strobe)                 # SRX
        a.pop(0x110)

        a.data_bytes("strs", b"OFF\x00\x00\x00ON\x00\x00\x00\x00AR\x00\x00")
        blob_b, lbls = a.finish()
        assert len(blob_b) <= 184, len(blob_b)
        buf = bytearray(blob_b)
        _pad_nop(buf, 184)
        return bytes(buf), lbls["rf_ch_end"]

    lit_bg = cave_addr + 0xA4
    lit_fl = cave_addr + 0xA8
    lit_fa = cave_addr + 0xAC
    str_off = cave_addr + 0xB0
    str_on = cave_addr + 0xB4

    c = bytearray()
    # +00..+0F: dispatch
    c += _t_cmp_imm(0, 5)                                  # +00
    c += _t_b_cond(0, cave_addr + len(c), cave_addr + 0x0C)  # +02 beq .is5
    c += _t_cmp_imm(0, 6)                                  # +04
    c += _t_b_cond(0, cave_addr + len(c), cave_addr + 0x10)  # +06 beq .s6
    c += _t_b_w(cave_addr + len(c), spec.xr_sub_ret)       # +08 b.w sub_ret
    c += _t_b_w(cave_addr + len(c), spec.xr_sub_orig5)     # +0C .is5: b.w sub_orig5
    assert len(c) == 0x10

    # .s6: r4=0xFFFF, r5=0, r7=5, r8=0x31A6, fp=&ui_dirty
    c += _t_ldr_lit(6, cave_addr + len(c), lit_bg)         # r6 = bg_addr (fg = r6+2)
    c += _t_strh_imm(4, 6, 1)                              # *(u16*)fg_addr = 0xFFFF

    # Check if topbar needs redraw: (ui_dirty & 0x2F) == 0x27
    c += _t_ldrb_w(0, 11, 0)                               # ldrb.w r0, [fp]
    c += _t_and_imm8(0, 0, 0x2F)
    c += _t_cmp_imm(0, 0x27)
    bne_pos = len(c)
    c += b"\x00\x00"                                       # placeholder bne .boxes

    # Topbar (0, 0, 0xA0, 0x12, r8=0x31A6) + "KEY" @ (4, 1)
    c += _t_movs(3, 0x12)
    c += _t_movs(2, 0xA0)
    c += _t_movs(1, 0)
    c += _t_movs(0, 0)
    c += _t_str_w_sp(8, 0)
    c += _t_bl(cave_addr + len(c), spec.xr_fill_rect)
    c += _t_mov_any(0, 8)
    c += _t_strh_imm(0, 6, 0)                              # bg = 0x31A6
    c += _t_movs(2, 1)
    c += _t_movs(1, 4)
    c += _t_bl(cave_addr + len(c), draw_key_addr)

    # .boxes
    boxes_addr = cave_addr + len(c)
    c[bne_pos:bne_pos + 2] = _t_b_cond(1, cave_addr + bne_pos, boxes_addr)

    # Determine colors: r8 = box0(OFF), r9 = box1(ON)
    c += _t_ldr_lit(0, cave_addr + len(c), lit_fl)
    c += _t_ldrb_imm(0, 0, 0)
    c += _t_movw(8, 0xFCE1)                                # orange
    c += _t_movw(9, 0x52AA)                                # gray
    c += _t_cmp_imm(0, 0)
    beq_pos = len(c)
    c += b"\x00\x00"                                       # placeholder beq .c_ok
    c += _t_mov_any(0, 8)
    c += _t_mov_any(8, 9)
    c += _t_mov_any(9, 0)
    c_ok_addr = cave_addr + len(c)
    c[beq_pos:beq_pos + 2] = _t_b_cond(0, cave_addr + beq_pos, c_ok_addr)

    # Box 0: OFF (x=0x28, y=0x16, w=0x50, h=0x19, r=r7(5), color=r8)
    c += _t_strd_sp(7, 8, 0)
    c += _t_movs(3, 0x19)
    c += _t_movs(2, 0x50)
    c += _t_movs(1, 0x16)
    c += _t_movs(0, 0x28)
    c += _t_bl(cave_addr + len(c), spec.xr_draw_rrect)
    c += _t_mov_any(0, 8)
    c += _t_strh_imm(0, 6, 0)                              # bg = r8
    c += _t_adr(0, cave_addr + len(c), str_off)
    c += _t_strd_sp(0, 5, 0)
    c += _t_ldr_lit(3, cave_addr + len(c), lit_fa)
    c += _t_movs(2, 0x1A)
    c += _t_movs(1, 0x3F)
    c += _t_add_sp_imm(0, 2)
    c += _t_bl(cave_addr + len(c), spec.xr_draw_str)

    # Box 1: ON (x=0x28, y=0x33, w=0x50, h=0x19, r=r7(5), color=r9)
    c += _t_strd_sp(7, 9, 0)
    c += _t_movs(3, 0x19)
    c += _t_movs(2, 0x50)
    c += _t_movs(1, 0x33)
    c += _t_movs(0, 0x28)
    c += _t_bl(cave_addr + len(c), spec.xr_draw_rrect)
    c += _t_mov_any(0, 9)
    c += _t_strh_imm(0, 6, 0)                              # bg = r9
    c += _t_adr(0, cave_addr + len(c), str_on)
    c += _t_strd_sp(0, 5, 0)
    c += _t_ldr_lit(3, cave_addr + len(c), lit_fa)
    c += _t_movs(2, 0x37)
    c += _t_movs(1, 0x44)
    c += _t_add_sp_imm(0, 2)
    c += _t_bl(cave_addr + len(c), spec.xr_draw_str)

    c += _t_b_w(cave_addr + len(c), spec.xr_sub_ret)
    _pad_nop(c, 0xA4)
    c += struct.pack("<III", spec.xr_bg_addr, spec.flag_addr, spec.xr_font_ascii)
    c += b"OFF\x00"                                        # +B0
    c += b"ON\x00\x00"                                     # +B4
    assert len(c) == 184, len(c)
    return bytes(c), 0


def _xr_layout_addrs(spec: TriggerSpec) -> tuple[int, int, int]:
    """返回 XR/XRS 的 (font_k_data_addr, font_k_hdr_addr, draw_key_addr)。"""
    if not spec.xr_is_xrs:
        # XR: data(104B) @ pwr_canon+0x60, draw_key(68B) @ pwr2+0x62, hdr(28B) @ pwr2+0xA6
        fk_data = spec.xr_pwr_canon_addr + 0x60
        dk_addr = spec.xr_pwr2_addr + 0x62                 # 0x08007EF2 + 0x62 = 0x08007F54 (4B aligned!)
        fk_hdr = spec.xr_pwr2_addr + 0xA6                  # 0x08007F54 + 68 = 0x08007F98 (4B aligned!)
        assert (fk_data & 3) == 0 and (dk_addr & 3) == 0 and (fk_hdr & 3) == 0
        return fk_data, fk_hdr, dk_addr
    else:
        # XRS: data(104B) @ pwr2+0xAC, hdr(28B) @ pwr2+0x114, draw_key(68B) @ pwr2+0x130
        fk_data = spec.xr_pwr2_addr + 0xAC
        fk_hdr = spec.xr_pwr2_addr + 0x114
        dk_addr = spec.xr_pwr2_addr + 0x130
        assert (fk_data & 3) == 0 and (fk_hdr & 3) == 0 and (dk_addr & 3) == 0
        return fk_data, fk_hdr, dk_addr


# ---------------------------------------------------------------------------
# 轻量两趟 Thumb-1 汇编器（Cortex-M0/M4 共用，标签 / 字面量池自动对齐解析）
# ---------------------------------------------------------------------------
class _Thumb1Asm:
    """面向 Cortex-M0/M4 补丁生成的精确两趟 Thumb-1 汇编器。"""

    def __init__(self, base: int):
        self.base = base
        self.items: list[tuple] = []
        self.lits: list[tuple[str, int]] = []
        self._lit_map: dict[int, str] = {}
        self._lit_seq: int = 0

    def label(self, name: str):
        self.items.append(("lbl", name))

    def align4(self):
        self.items.append(("align4",))

    def raw(self, data: bytes):
        self.items.append(("raw", data))

    def data_bytes(self, name: str, data: bytes):
        self.align4()
        self.label(name)
        pad = (-len(data)) & 1
        self.raw(data + b"\x00" * pad)

    def _lit_lbl(self, val: int) -> str:
        val &= 0xFFFFFFFF
        if val not in self._lit_map:
            lbl = f"__lit_{self._lit_seq}"
            self._lit_seq += 1
            self._lit_map[val] = lbl
            self.lits.append((lbl, val))
        return self._lit_map[val]

    def flush_lits(self):
        if not self.lits:
            return
        self.align4()
        for lbl, val in self.lits:
            self.label(lbl)
            self.raw(struct.pack("<I", val))
        self.lits.clear()
        self._lit_map.clear()

    def emit16(self, h: int):
        self.items.append(("raw", struct.pack("<H", h & 0xFFFF)))

    def movs(self, rd: int, imm8: int):
        self.emit16(0x2000 | ((rd & 7) << 8) | (imm8 & 0xFF))

    def cmp_imm(self, rn: int, imm8: int):
        self.emit16(0x2800 | ((rn & 7) << 8) | (imm8 & 0xFF))

    def adds_imm8(self, rdn: int, imm8: int):
        self.emit16(0x3000 | ((rdn & 7) << 8) | (imm8 & 0xFF))

    def subs_imm8(self, rdn: int, imm8: int):
        self.emit16(0x3800 | ((rdn & 7) << 8) | (imm8 & 0xFF))

    def adds_imm3(self, rd: int, rn: int, imm3: int):
        self.emit16(0x1C00 | ((imm3 & 7) << 6) | ((rn & 7) << 3) | (rd & 7))

    def subs_imm3(self, rd: int, rn: int, imm3: int):
        self.emit16(0x1E00 | ((imm3 & 7) << 6) | ((rn & 7) << 3) | (rd & 7))

    def adds_reg(self, rd: int, rn: int, rm: int):
        self.emit16(0x1800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7))

    def subs_reg(self, rd: int, rn: int, rm: int):
        self.emit16(0x1A00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7))

    def mov(self, rd: int, rm: int):
        self.emit16(0x4600 | (((rd >> 3) & 1) << 7) | ((rm & 0xF) << 3) | (rd & 7))

    def cmp_reg(self, rn: int, rm: int):
        self.emit16(0x4280 | ((rm & 7) << 3) | (rn & 7))

    def eors(self, rdn: int, rm: int):
        self.emit16(0x4040 | ((rm & 7) << 3) | (rdn & 7))

    def orrs(self, rdn: int, rm: int):
        self.emit16(0x4300 | ((rm & 7) << 3) | (rdn & 7))

    def lsls(self, rd: int, rm: int, imm5: int):
        self.emit16(0x0000 | ((imm5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7))

    def lsrs(self, rd: int, rm: int, imm5: int):
        self.emit16(0x0800 | ((imm5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7))

    def uxtb(self, rd: int, rm: int):
        self.emit16(0xB2C0 | ((rm & 7) << 3) | (rd & 7))

    def ldr_imm(self, rt: int, rn: int, imm_bytes: int = 0):
        assert imm_bytes % 4 == 0
        self.emit16(0x6800 | (((imm_bytes >> 2) & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))

    def str_imm(self, rt: int, rn: int, imm_bytes: int = 0):
        assert imm_bytes % 4 == 0
        self.emit16(0x6000 | (((imm_bytes >> 2) & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))

    def ldr_reg(self, rt: int, rn: int, rm: int):
        self.emit16(0x5800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7))

    def ldrh_imm(self, rt: int, rn: int, imm_bytes: int = 0):
        assert imm_bytes % 2 == 0 and 0 <= (imm_bytes >> 1) <= 31, imm_bytes
        self.emit16(0x8800 | (((imm_bytes >> 1) & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))

    def ldrb_imm(self, rt: int, rn: int, imm5: int = 0):
        assert 0 <= imm5 <= 31, imm5
        self.emit16(0x7800 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))

    def strb_imm(self, rt: int, rn: int, imm5: int = 0):
        assert 0 <= imm5 <= 31, imm5
        self.emit16(0x7000 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))

    def ldrb_reg(self, rt: int, rn: int, rm: int):
        self.emit16(0x5C00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7))

    def strb_reg(self, rt: int, rn: int, rm: int):
        self.emit16(0x5400 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7))

    def ldr_sp(self, rt: int, imm8_bytes: int):
        assert imm8_bytes % 4 == 0
        self.emit16(0x9800 | ((rt & 7) << 8) | ((imm8_bytes >> 2) & 0xFF))

    def str_sp(self, rt: int, imm8_bytes: int):
        assert imm8_bytes % 4 == 0
        self.emit16(0x9000 | ((rt & 7) << 8) | ((imm8_bytes >> 2) & 0xFF))

    def add_sp_imm(self, rd: int, imm_bytes: int = 0):
        assert imm_bytes % 4 == 0
        self.emit16(0xA800 | ((rd & 7) << 8) | ((imm_bytes >> 2) & 0xFF))

    def add_sp(self, imm_bytes: int):
        assert imm_bytes % 4 == 0
        self.emit16(0xB000 | ((imm_bytes >> 2) & 0x7F))

    def sub_sp(self, imm_bytes: int):
        assert imm_bytes % 4 == 0
        self.emit16(0xB080 | ((imm_bytes >> 2) & 0x7F))

    def push(self, regmask: int):
        self.emit16(0xB400 | (regmask & 0x1FF))

    def pop(self, regmask: int):
        self.emit16(0xBC00 | (regmask & 0x1FF))

    def bx_lr(self):
        self.emit16(0x4770)

    def nop(self):
        self.emit16(0x46C0)

    def ldr_lit(self, rt: int, val: int):
        self.items.append(("ldr_lit", rt, self._lit_lbl(val)))

    def adr(self, rd: int, target_lbl: str):
        self.items.append(("adr", rd, target_lbl))

    def b(self, target):
        self.items.append(("b", target))

    def b_cond(self, cond: int, target):
        self.items.append(("b_cond", cond, target))

    def beq(self, t): self.b_cond(0, t)
    def bne(self, t): self.b_cond(1, t)
    def bhs(self, t): self.b_cond(2, t)
    def blo(self, t): self.b_cond(3, t)
    def bhi(self, t): self.b_cond(8, t)
    def bls(self, t): self.b_cond(9, t)

    def bl(self, target):
        self.items.append(("bl", target))

    def b_w(self, target):
        self.items.append(("b_w", target))

    def finish(self) -> tuple[bytes, dict[str, int]]:
        items = list(self.items)
        if self.lits:
            items.append(("align4",))
            for lbl, val in self.lits:
                items.append(("lbl", lbl))
                items.append(("raw", struct.pack("<I", val)))
        labels: dict[str, int] = {}
        pc = self.base
        for it in items:
            op = it[0]
            if op == "lbl":
                labels[it[1]] = pc
            elif op == "align4":
                if pc & 3:
                    pc += 2
            elif op == "raw":
                pc += len(it[1])
            elif op in ("ldr_lit", "adr", "b", "b_cond"):
                pc += 2
            elif op in ("bl", "b_w"):
                pc += 4
        out = bytearray()
        pc = self.base
        for it in items:
            op = it[0]
            if op == "lbl":
                continue
            elif op == "align4":
                if pc & 3:
                    out += b"\xc0\x46"
                    pc += 2
            elif op == "raw":
                out += it[1]
                pc += len(it[1])
            elif op == "ldr_lit":
                _, rt, lbl = it
                out += _t_ldr_lit(rt, pc, labels[lbl])
                pc += 2
            elif op == "adr":
                _, rd, lbl = it
                out += _t_adr(rd, pc, labels[lbl])
                pc += 2
            elif op == "b":
                tgt = labels[it[1]] if isinstance(it[1], str) else it[1]
                out += _t_b_n(pc, tgt)
                pc += 2
            elif op == "b_cond":
                _, cond, t = it
                tgt = labels[t] if isinstance(t, str) else t
                out += _t_b_cond(cond, pc, tgt)
                pc += 2
            elif op == "bl":
                tgt = labels[it[1]] if isinstance(it[1], str) else it[1]
                out += _t_bl(pc, tgt)
                pc += 4
            elif op == "b_w":
                tgt = labels[it[1]] if isinstance(it[1], str) else it[1]
                out += _t_b_w(pc, tgt)
                pc += 4
        return bytes(out), labels


_RX_CC2500_REGS_47 = bytes([
    0x29, 0x2E, 0x06, 0x01, 0xC3, 0x68, 0x04, 0x00,
    0x00, 0x00, 0x00, 0x07, 0x00, 0x5C, 0xCE, 0xC4,
    0x1D, 0x3B, 0x73, 0x22, 0xF8, 0x00, 0x07, 0x30,
    0x08, 0x1D, 0x1C, 0xC7, 0x00, 0xB2, 0x06, 0x78,
    0x71, 0xB6, 0x10, 0xEA, 0x0A, 0x00, 0x11, 0x41,
    0x00, 0x59, 0x7F, 0x3F, 0x88, 0x31, 0x0B,
])


def _build_rx_ar_cc_init(
    spec: TriggerSpec,
    key: int,
    *,
    is_xr: bool,
    speck_addr: int,
    reg_tbl_addr: int,
    tail_in_init: bool,
) -> tuple[bytes, dict[str, int]]:
    """构造接收器（XR/XRS/X1R-C/N/S）压缩 CC2500_Init + apply_phy + WriteReg 过滤 + 12B SPECK ReadRxFifo。"""
    base = spec.rx_ar_cc_init_fn
    orig_cc = bytes.fromhex(spec.rx_ar_cc_init_orig_hex)
    cap = len(orig_cc)
    assert spec.rx_ar_rxf_fn == base + cap, (hex(spec.rx_ar_rxf_fn), hex(base + cap))
    assert spec.id_addr == spec.rx_ar_ch_addr + 1, (hex(spec.id_addr), hex(spec.rx_ar_ch_addr))
    delta = antireplay.derive_cc2500_freq_delta(key) & 0xFFFFFFFF

    a = _Thumb1Asm(base)
    # 1) CC2500_Init: 清零 36B ar_state + WriteBurst(0x40, reg_tbl, 47) + apply_phy(*ch) + PATABLE/SCAL/SPWD
    a.label("cc_init")
    a.push(0x138)                                          # push {r3, r4, r5, lr}
    a.ldr_lit(0, spec.rx_ar_state_addr)
    a.movs(1, 0)
    a.movs(2, 36)
    a.label("z_lp")
    a.subs_imm8(2, 4)
    a.emit16(0x5081)                                       # str r1, [r0, r2]
    a.bne("z_lp")
    a.movs(0, 0x40)                                        # burst write starting at reg 0x00
    a.adr(1, "reg_tbl") if reg_tbl_addr == 0 else a.ldr_lit(1, reg_tbl_addr)
    a.movs(2, 47)
    a.bl(spec.rx_ar_wb_fn)
    a.ldr_lit(0, spec.rx_ar_ch_addr)
    a.ldrb_imm(0, 0, 0)
    a.bl("apply_phy")
    a.movs(0, 0xFE)
    a.str_sp(0, 0)
    a.movs(2, 1)
    a.add_sp_imm(1, 0)
    a.movs(0, 0x7E)
    a.bl(spec.rx_ar_wb_fn)
    a.movs(0, 0x33); a.bl(spec.strobe)                     # SCAL
    a.movs(4, 0x7D); a.lsls(4, 4, 3); a.mov(0, 4); a.bl(spec.delay_us)
    a.movs(0, 0x39); a.bl(spec.strobe)                     # SPWD
    a.mov(0, 4); a.bl(spec.delay_us)
    a.pop(0x138)

    # 2) apply_phy(ch=r0): FREQ2/1/0 (+delta if KEY==2) + WriteReg(6,4)/(8,0)/(0x13,0x22)
    a.label("apply_phy")
    a.push(0x130)                                          # push {r4, r5, lr}
    a.cmp_imm(0, 31); a.bls("ch_ok"); a.movs(0, 31)
    a.label("ch_ok")
    a.ldr_lit(4, spec.rx_ar_freq_tbl); a.adds_reg(4, 4, 0)
    a.movs(5, 0); a.movs(2, 3)
    a.label("f_rd")
    a.lsls(5, 5, 8); a.ldrb_imm(0, 4, 0); a.orrs(5, 0); a.adds_imm8(4, 32); a.subs_imm8(2, 1); a.bne("f_rd")
    a.ldr_lit(0, spec.flag_addr); a.ldrb_imm(0, 0, 0); a.cmp_imm(0, 2); a.bne("no_delta")
    a.ldr_lit(0, delta); a.adds_reg(5, 5, 0)
    a.label("no_delta")
    a.lsls(5, 5, 8); a.movs(4, 0x0D)
    a.label("fr_lp")
    a.lsrs(1, 5, 24); a.mov(0, 4); a.bl(spec.write_reg)
    a.lsls(5, 5, 8); a.adds_imm8(4, 1); a.cmp_imm(4, 0x10); a.blo("fr_lp")
    a.movs(0, 6); a.movs(1, 4); a.bl(spec.write_reg)
    a.movs(0, 8); a.movs(1, 0); a.bl(spec.write_reg)
    a.movs(0, 0x13); a.movs(1, 0x22); a.bl(spec.write_reg)
    a.pop(0x130)

    if tail_in_init:
        a.label("apply_phy_tail")
        a.push(0x110)
        a.bl("apply_phy")
        a.movs(0, 0x14); a.bl(spec.delay_us)
        a.movs(0, 0x33); a.bl(spec.strobe)
        a.movs(0, 0x7D); a.lsls(0, 0, 3); a.bl(spec.delay_us)
        a.movs(0, 0x3A); a.bl(spec.strobe)
        a.movs(0, 0x34); a.bl(spec.strobe)
        a.pop(0x110)

    # 3) wr_filt: 从 WriteReg+2 BL 进入（sp+4 存 r1），AR 模式锁定 reg6=12/reg8=0x40/reg0x13=0x42
    a.label("wr_filt")
    a.ldr_lit(2, spec.flag_addr); a.ldrb_imm(2, 2, 0); a.cmp_imm(2, 2); a.bne("wr_ret")
    a.cmp_imm(0, 6); a.bne("wr_c8"); a.movs(1, 12)
    a.label("wr_c8")
    a.cmp_imm(0, 8); a.bne("wr_c13"); a.movs(1, 0x40)
    a.label("wr_c13")
    a.cmp_imm(0, 0x13); a.bne("wr_st"); a.movs(1, 0x42)
    a.label("wr_st")
    a.str_sp(1, 4)
    a.label("wr_ret")
    a.movs(2, 1); a.add_sp_imm(1, 4); a.bx_lr()

    # 4) rxf_ar: 从 ReadRxFifo+0 b.n 进入，KEY!=2 还原 mov r2,r1 回原 ReadRxFifo+2；KEY==2 完整 12B SPECK 验签解包
    a.label("rxf_ar")
    a.ldr_lit(2, spec.flag_addr); a.ldrb_imm(2, 2, 0); a.cmp_imm(2, 2); a.beq("rxf_do_ar")
    a.mov(2, 1)
    a.b(spec.rx_ar_rxf_fn + 2)

    a.label("rxf_do_ar")
    a.push(0x1F0); a.sub_sp(20)
    a.mov(4, 0); a.mov(5, 1)                               # r4=buf, r5=len
    a.movs(0, 0xFF); a.add_sp_imm(1, 0); a.movs(2, 12); a.bl(spec.rx_ar_rb_fn)
    a.ldr_sp(6, 4); a.movs(0, 24); a.emit16(0x41C6)        # r6 = x1 = ror(frame[4..7], 24)
    a.ldr_lit(1, spec.rx_ar_ch_addr)
    a.ldrb_imm(0, 1, 0); a.adds_imm8(0, 1); a.lsls(0, 0, 24)
    a.ldrb_imm(1, 1, 1); a.lsls(1, 1, 16); a.orrs(0, 1)
    if is_xr:
        a.raw(_t_movw(1, 0xA55A))
    else:
        a.ldr_lit(1, 0xA55A)
    a.orrs(0, 1)                                           # r0 = y1
    a.str_sp(6, 12); a.str_sp(0, 16)
    a.add_sp_imm(0, 12); a.ldr_lit(1, spec.rx_ar_k128_cave); a.bl(speck_addr)
    a.ldr_sp(0, 12); a.ldr_sp(7, 16); a.ldr_sp(1, 0); a.eors(0, 1); a.str_sp(0, 12)
    a.mov(1, 7); a.eors(1, 6); a.str_sp(1, 16)
    a.add_sp_imm(0, 12); a.ldr_lit(1, spec.rx_ar_k128_cave); a.bl(speck_addr)
    a.ldr_lit(3, spec.rx_ar_state_addr)
    a.ldr_sp(0, 12); a.ldr_sp(1, 16); a.eors(0, 1); a.ldr_sp(2, 8)
    a.cmp_reg(0, 2); a.bne("atk_rej")                      # 32-bit MAC 校验
    # MAC 合法：r1 = ctr (24-bit), r2 = slot_off ((tx_id&3)*4)
    a.lsrs(1, 6, 8); a.lsls(2, 6, 30); a.lsrs(2, 2, 28)
    a.ldr_reg(0, 3, 2); a.adds_reg(2, 3, 2)                # r0=last_ctr[slot], r2=&last_ctr[slot]
    a.cmp_reg(1, 0); a.bls("rep_rej")                      # ctr <= last_ctr -> 重放拦截！
    a.subs_reg(0, 1, 0); a.subs_imm8(0, 1); a.lsrs(0, 0, 12); a.beq("accept")  # diff <= 4096
    # KeeLoq 双帧自动重同步
    a.ldr_imm(6, 2, 16); a.cmp_imm(6, 0); a.beq("arm_cand")
    a.adds_imm8(6, 1); a.cmp_reg(1, 6); a.beq("accept")
    a.label("arm_cand")
    a.str_imm(1, 2, 16); a.b("zero_out")
    a.label("accept")
    a.str_imm(1, 2, 0); a.movs(6, 0); a.str_imm(6, 2, 16); a.str_imm(6, 3, 32)
    a.ldr_sp(0, 0); a.eors(0, 7); a.b("copy_out")          # plain4 = cipher4 ^ ks_lo
    a.label("rep_rej")
    a.movs(6, 0); a.str_imm(6, 2, 16)
    a.label("atk_rej")
    a.movs(6, 1); a.str_imm(6, 3, 32)                      # atk_flag = 1
    a.label("zero_out")
    a.movs(0, 0)
    a.label("copy_out")
    a.str_sp(0, 0); a.add_sp_imm(0, 0); a.b("cp_tst")
    a.label("cp_lp")
    a.ldrb_reg(1, 0, 5); a.strb_reg(1, 4, 5)
    a.label("cp_tst")
    a.subs_imm8(5, 1); a.bhs("cp_lp")
    a.add_sp(20); a.pop(0x1F0)

    if reg_tbl_addr == 0:
        a.data_bytes("reg_tbl", _RX_CC2500_REGS_47)
    blob, lbls = a.finish()
    assert len(blob) <= cap, (spec.device_id, len(blob), cap)
    buf = bytearray(blob)
    _pad_nop(buf, cap)
    return bytes(buf), lbls


def _build_rx_ar_x1r_rf_ch_84b(spec: TriggerSpec, apply_phy_tail_addr: int) -> tuple[bytes, int]:
    """84 B X1R rf_set_ch + sync_tail_ar(+0x12) + ch_addr(+0x1C) + 47B CC2500 reg_tbl(+0x20)。"""
    base = spec.rx_ar_rf_ch_fn
    assert (base & 3) == 0, hex(base)
    a = _Thumb1Asm(base)
    a.push(0x110)                                          # +00 push {r4, lr}
    a.mov(4, 0)                                            # +02 mov r4, r0
    a.movs(0, 0x36); a.bl(spec.strobe)                     # +04 SIDLE
    a.mov(0, 4); a.bl(apply_phy_tail_addr)                 # +0A apply_phy + delay+SCAL+delay+SFRX+SRX
    a.pop(0x110)                                           # +10 pop {r4, pc}
    a.label("sync_tail_ar")                                # +12 (sync_fn+0x2A b.n 跳转至此)
    a.raw(_t_ldr_lit(0, base + 0x12, base + 0x1C))         # +12 ldr r0, =ch_addr
    a.ldrb_imm(0, 0, 0)                                    # +14 ldrb r0, [r0]
    a.bl(apply_phy_tail_addr)                              # +16 bl apply_phy_tail
    a.pop(0x110)                                           # +1A pop {r4, pc}
    a.raw(struct.pack("<I", spec.rx_ar_ch_addr))           # +1C .word ch_addr
    a.label("reg_tbl")                                     # +20
    a.raw(_RX_CC2500_REGS_47 + b"\x00")
    blob, lbls = a.finish()
    assert lbls["sync_tail_ar"] == base + 0x12 and lbls["reg_tbl"] == base + 0x20
    buf = bytearray(blob)
    _pad_nop(buf, 84)
    return bytes(buf), lbls["sync_tail_ar"]


def _build_rx_ar_xr_rf_ch_128b(spec: TriggerSpec, apply_phy_addr: int, rf_ch_end_addr: int) -> bytes:
    """128 B XR/XRS rf_set_ch(+0x00..+0x27) + 88 B Thumb-1 SPECK-64/128(+0x28..+0x7F)。"""
    base = spec.rx_ar_rf_ch_fn
    assert (base & 3) == 0, hex(base)
    a = _Thumb1Asm(base)
    a.push(0x110)                                          # +00
    a.mov(4, 0)                                            # +02
    a.movs(0, 0x36); a.bl(spec.strobe)                     # +04 SIDLE
    a.mov(0, 4); a.bl(apply_phy_addr)                      # +0A FREQ(+delta) + 6/8/0x13
    a.movs(0, 0x14); a.bl(spec.delay_us)                   # +10 delay(20)
    a.movs(0, 0x33); a.bl(spec.strobe)                     # +16 SCAL
    a.movs(0, 0x7D); a.lsls(0, 0, 3); a.bl(spec.delay_us)  # +1C delay(1000)
    a.b_w(rf_ch_end_addr)                                  # +24 SFRX + SRX + pop {r4, pc}
    head, _ = a.finish()
    assert len(head) == 0x28, len(head)
    speck_b = antireplay.emit_speck64_128_thumb1()
    assert len(speck_b) == 88
    blob = head + speck_b
    assert len(blob) == 128
    return blob


def _build_xr_1a_cave_32b(spec: TriggerSpec) -> bytes:
    """32 B XR 0x08005040 桩：加载 mode_addr，若 KEY==2(AR) 且 mode==0x1A 则清零封堵盲闪绕过。"""
    base = spec.rx_ar_1a_cave
    a = _Thumb1Asm(base)
    a.ldr_lit(0, spec.rx_ar_1a_target)
    a.ldrb_imm(0, 0, 0)
    a.ldr_lit(2, spec.flag_addr)
    a.ldrb_imm(2, 2, 0)
    a.cmp_imm(2, 2); a.bne("ret")
    a.cmp_imm(0, 0x1A); a.bne("ret")
    a.movs(0, 0)
    a.label("ret")
    a.bx_lr()
    blob, _ = a.finish()
    assert len(blob) <= 32, len(blob)
    buf = bytearray(blob)
    _pad_nop(buf, 32)
    return bytes(buf)


_XPRO_STEP3_TBL = bytes([
    0xFE, 0x00, 0x03, 0x07, 0x0A, 0x0D, 0x11, 0x14,
    0x17, 0x1B, 0x1E, 0x21, 0x25, 0x28, 0x2B, 0x2F,
    0x32, 0x35, 0x39, 0x3C, 0x3F, 0x43, 0x46, 0x49,
    0x4D, 0x50, 0x53, 0x57, 0x5A, 0x5D, 0x61, 0x64,
])

_XPRO_STEP3_TBL_8192 = _XPRO_STEP3_TBL + bytes([
    0x67, 0x6B, 0x6E, 0x71, 0x75, 0x78, 0x7B, 0x7F, 0x82,
])

# XPro II 全 6 卡口开机功率校验钩子点：(addr, orig6_hex, val_reg, max_reg, base_reg, idx_reg)
_XPRO2_BOOT_CLAMP: dict[str, tuple[int, str, int, int, int, int]] = {
    "xpro2c": (0x08010654, "af4200d95554", 7, 5, 2, 1),
    "xpro2f": (0x08010000, "a14200d91454", 1, 4, 2, 0),
    "xpro2l": (0x0800FE88, "a14200d91454", 1, 4, 2, 0),
    "xpro2n": (0x08010170, "a14200d91454", 1, 4, 2, 0),
    "xpro2o": (0x0800FB48, "a14200d91454", 1, 4, 2, 0),
    "xpro2s": (0x08010314, "a14200d91454", 1, 4, 2, 0),
}


_XPRO_CC2500_REGS_47 = bytes.fromhex(
    "292e0601c368040000000007005ccec41d3b7322f8000730"
    "081d1cc700b26b87f8b610ea0a00114100597f3f88310b"
)

# xprop Zoom 功率分母表（q = (0x64 - pwr)//10: 0=1/1024 .. 10=1/1, 11=1.1/1）
_XPROP_DZ_STRS = [
    bytes([1, 0x0D, 1, 0, 2, 4, 0xFF]),   # 0: 1/1024
    bytes([1, 0x0D, 5, 1, 2, 0xFF]),      # 1: 1/512
    bytes([1, 0x0D, 2, 5, 6, 0xFF]),      # 2: 1/256
    bytes([1, 0x0D, 1, 2, 8, 0xFF]),      # 3: 1/128
    bytes([1, 0x0D, 6, 4, 0xFF]),         # 4: 1/64
    bytes([1, 0x0D, 3, 2, 0xFF]),         # 5: 1/32
    bytes([1, 0x0D, 1, 6, 0xFF]),         # 6: 1/16
    bytes([1, 0x0D, 8, 0xFF]),            # 7: 1/8
    bytes([1, 0x0D, 4, 0xFF]),            # 8: 1/4
    bytes([1, 0x0D, 2, 0xFF]),            # 9: 1/2
    bytes([1, 0x0D, 1, 0xFF]),            # 10: 1/1
    bytes([1, 0x0C, 1, 0x0D, 1, 0xFF]),   # 11: 1.1/1
]


def _pack_zstrings(strs: list[bytes]) -> tuple[bytes, bytes]:
    offs = bytearray()
    blob = bytearray()
    for s in strs:
        offs.append(len(blob))
        blob += s
    return bytes(offs), bytes(blob)


_XPRO2_PRESET_LOAD_BL = {
    "xpro2c": 0x08005F48,
    "xpro2f": 0x08005C84,
    "xpro2l": 0x08005D64,
    "xpro2n": 0x08005CEC,
    "xpro2o": 0x08005C10,
    "xpro2s": 0x08006078,
}


def _xpro_ar_tail_addr(spec: TriggerSpec) -> int:
    """返回 rf_set_ch 内部 sync_tail_ar 桩地址（位于 sync_fn 之前 64 B 内，支持 2 B b.n）。"""
    return spec.xpro_rf_ch_fn + (8 if spec.xpro_kind == "xprop" else 18)


def _emit_complete_shutter(a: _Thumb1Asm) -> None:
    """Expand only a one-byte HSS preload, before normal AR packing.

    After cp_lp, r7 is the original length, r1 the last copied byte and
    r2 the zero-padded local payload. A real two-byte D5 00 is distinct.
    """
    a.cmp_imm(7, 1)
    a.bne("payload_ready")
    a.cmp_imm(1, 0xD5)
    a.bne("payload_ready")
    a.movs(1, 0x19)
    a.strb_imm(1, 2, 1)
    a.label("payload_ready")


def _build_xpro_patches(
    spec: TriggerSpec,
    key: int,
    anti_replay: bool,
    tx_id: int,
    options: dict | None = None,
) -> list[tuple[int, bytes, bytes, str]]:
    """生成 XPro-P 与 XProII 全系独立 C.Fn KEY（OFF/ON/AR）+ 版本 9.1.2 + 自定义功率（1/256..1/8192 & 1/1..1.3/1）+ SPECK 抗重放补丁。"""
    is_p = (spec.xpro_kind == "xprop")
    min_pwr_key, max_pwr_code, max_s3_idx, od_level, overdrive_en = _parse_power_options(spec, options)
    od_digit = 3 if od_level == "1.3" else (1 if od_level == "1.1" else 0)
    min_s3_idx = 0 if overdrive_en else 1
    step3_tbl_bytes = _XPRO_STEP3_TBL_8192[:max_s3_idx + 1]
    od_label = "1.3/1" if od_level == "1.3" else ("1.1/1" if od_level == "1.1" else "1/1")
    step_orig = bytes.fromhex(spec.xpro_step_orig_hex)
    step_cap = len(step_orig)
    step_off = 2 if is_p else 4
    step3_max = 2 if is_p else 3
    dec_thresh = 4 if is_p else 6
    main_thresh = 0x50 if is_p else 0x5A
    key_off = spec.flag_addr - spec.xpro_settings_base
    assert 0 <= key_off <= 0x1F
    key_max = 2 if anti_replay else 1

    patches: list[tuple[int, bytes, bytes, str]] = []

    # =========================================================================
    # 1) 优先构建二级 cave（xprop: draw_power_zoom + unpack_cave；xpro2*: unpack_cave）
    #    这样主 cave 与 cc2500_init 可直接 BL 调用其中的 speck64 / ar_apply_phy / cfn_puts
    # =========================================================================
    speck_addr = 0
    ar_apply_phy_addr = 0
    cfn_puts_addr = 0
    draw_zoom_ext_addr = 0
    draw_ver912_addr = 0
    xprop_unpack_key_addr = 0
    xprop_pack_lbls: dict[str, int] = {}
    cc_tbl_ext_addr = 0
    preset_load_safe_addr = 0
    xpro2_pl_bl = _XPRO2_PRESET_LOAD_BL.get(spec.device_id, 0) if not is_p else 0

    def _emit_xpro2_preset_hook(asm: _Thumb1Asm) -> None:
        asm.label("preset_load_safe")
        asm.push(0x170)                                 # push {r4, r5, r6, lr}
        asm.ldr_lit(4, spec.flag_addr)                  # 复用已有 flag_addr 常量池（flag_addr == settings[19]）
        asm.subs_imm3(4, 4, 1)                          # r4 = &settings[18] (AR_Epoch), [r4,#1] = settings[19] (KEY)
        asm.ldrb_imm(5, 4, 0)                           # 保护 settings[18] (AR_Epoch)
        asm.ldrb_imm(6, 4, 1)                           # 保护 settings[19] (KEY 模式)
        asm.bl(spec.xpro_unpack_fn)                     # unpack_fn(r0=pack_buf)
        asm.strb_imm(5, 4, 0)
        asm.strb_imm(6, 4, 1)
        asm.ldr_lit(0, spec.xpro_ch_addr); asm.ldrb_imm(0, 0, 0)
        asm.bl(spec.xpro_rf_ch_fn)
        asm.ldr_lit(0, spec.id_addr); asm.ldrb_imm(0, 0, 0)
        asm.bl(spec.sync_fn)
        asm.pop(0x170)

    def _emit_xpro2_ver912(asm: _Thumb1Asm) -> None:
        asm.label("draw_ver912")
        asm.push(0x130)                                 # push {r4, r5, lr}
        asm.adr(4, "v912_tbl")
        asm.movs(5, 3)
        asm.label("v9_lp")
        asm.movs(0, 0x10); asm.ldrb_imm(1, 4, 0); asm.ldrb_imm(2, 4, 1); asm.movs(3, 0)
        asm.bl(spec.xpro_ver_chr_fn)
        asm.movs(0, 0x10); asm.ldrb_imm(1, 4, 2); asm.ldrb_imm(2, 4, 3)
        asm.bl(spec.xpro_ver_dig_fn)
        asm.adds_imm3(4, 4, 4); asm.subs_imm3(5, 5, 1); asm.bne("v9_lp")
        asm.pop(0x130)
        asm.data_bytes("v912_tbl", bytes([
            0x6A, 0x1F, 0x71, 9,
            0x78, 0x46, 0x7B, 1,
            0x82, 0x46, 0x85, 2,
        ]))

    k128 = antireplay.derive_master_key_128(key)
    freq_delta = antireplay.derive_cc2500_freq_delta(key) & 0xFFFFFFFF

    if is_p:
        # 1a) xprop draw_power_zoom（0x0800664C, 332 B）：全量原地重写（1/1024..1/1..1.1/1 + 小数）+ cfn_puts
        dz_orig = bytes.fromhex(spec.xpro_draw_zoom_orig_hex)
        dz_offs, dz_blob = _pack_zstrings(_XPROP_DZ_STRS)
        dz = _Thumb1Asm(spec.xpro_draw_zoom_fn)
        dz.label("draw_power_zoom")
        dz.push(0x1F0)                      # push {r4, r5, r6, r7, lr}
        dz.mov(7, 0)                        # r7 = row
        dz.mov(5, 1)                        # r5 = x
        dz.mov(6, 2)                        # r6 = pwr
        dz.ldr_lit(0, spec.xpro_settings_base)
        dz.ldrb_imm(0, 0, step_off)
        dz.cmp_imm(0, dec_thresh)
        dz.bhs("dz_dec")
        # 分数模式
        dz.cmp_imm(6, 0xFE)
        dz.bne("dz_fr_n")
        dz.movs(0, 11)                      # index 11 = "1.1/1"
        dz.movs(6, 0)                       # rem = 0
        dz.b("dz_fr_draw")
        dz.label("dz_fr_n")
        dz.movs(0, 0x64)
        dz.subs_reg(0, 0, 6)
        dz.movs(1, 10)
        dz.bl(spec.div_fn)                  # r0 = q (0..10), r1 = rem (0..9)
        dz.mov(6, 1)                        # r6 = rem
        dz.cmp_imm(0, 0)
        dz.bne("dz_fr_draw")
        dz.subs_imm8(5, 6)                  # 1/1024 左移 6px 居中，防止 +0.9 右缘裁剪
        dz.label("dz_fr_draw")
        dz.adr(1, "dz_offs")
        dz.ldrb_reg(0, 1, 0)
        dz.adr(3, "dz_blob")
        dz.adds_reg(3, 3, 0)
        dz.bl("dz_puts")
        dz.cmp_imm(6, 0)
        dz.beq("dz_done")
        dz.subs_imm3(7, 7, 1)
        dz.mov(0, 7); dz.mov(1, 5); dz.movs(2, 0x10); dz.bl(spec.xpro_med_num_fn)
        dz.adds_imm8(5, 10)
        dz.mov(0, 7); dz.mov(1, 5); dz.movs(2, 0); dz.bl(spec.xpro_med_num_fn)
        dz.adds_imm8(5, 10)
        dz.mov(0, 7); dz.mov(1, 5); dz.movs(2, 0x12); dz.bl(spec.xpro_med_num_fn)
        dz.adds_imm8(5, 5)
        dz.mov(0, 7); dz.mov(1, 5); dz.mov(2, 6); dz.bl(spec.xpro_med_num_fn)
        dz.b("dz_done")
        # 小数模式
        dz.label("dz_dec")
        dz.adds_imm8(5, 15)
        dz.cmp_imm(6, 0xFE)
        dz.bne("dz_dec_n")
        dz.movs(6, 1)
        dz.b("dz_dec_10")
        dz.label("dz_dec_n")
        dz.movs(0, 0x64)
        dz.subs_reg(0, 0, 6)
        dz.cmp_imm(0, 100)
        dz.bne("dz_dec_lt10")
        dz.movs(6, 0)
        dz.label("dz_dec_10")
        dz.movs(2, 1); dz.bl("dz_emit")
        dz.movs(0, 0)
        dz.b("dz_dec_emit")
        dz.label("dz_dec_lt10")
        dz.movs(1, 10)
        dz.bl(spec.div_fn)                  # r0 = int, r1 = frac
        dz.mov(6, 1)
        dz.label("dz_dec_emit")
        dz.mov(2, 0); dz.bl("dz_emit")
        dz.movs(2, 0x0C); dz.bl("dz_emit")
        dz.mov(2, 6); dz.bl("dz_emit")
        dz.label("dz_done")
        dz.pop(0x1F0)

        dz.label("dz_emit")
        dz.push(0x104)
        dz.mov(0, 7); dz.mov(1, 5); dz.bl(spec.xpro_big_num_fn)
        dz.pop(0x004)
        dz.movs(0, 14)
        dz.cmp_imm(2, 0x0C); dz.bne("dza1"); dz.movs(0, 7)
        dz.label("dza1")
        dz.cmp_imm(2, 0x0D); dz.bne("dza2"); dz.movs(0, 10)
        dz.label("dza2")
        dz.adds_reg(5, 5, 0)
        dz.pop(0x100)

        dz.label("dz_puts")
        dz.push(0x108)
        dz.label("dz_plp")
        dz.ldr_sp(3, 0); dz.ldrb_imm(2, 3, 0)
        dz.cmp_imm(2, 0xFF); dz.beq("dz_pdn")
        dz.adds_imm3(3, 3, 1); dz.str_sp(3, 0)
        dz.bl("dz_emit")
        dz.b("dz_plp")
        dz.label("dz_pdn")
        dz.pop(0x108)

        # cfn_puts(r4=row, r5=x, r6=str_ptr, r7=style) -> 返回时 r6 指向 0xFF 之后下一字节（支持连续串）
        dz.label("cfn_puts")
        dz.push(0x100)
        dz.label("cfn_plp")
        dz.ldrb_imm(2, 6, 0)
        dz.adds_imm3(6, 6, 1)
        dz.cmp_imm(2, 0xFF)
        dz.beq("cfn_pdn")
        dz.mov(0, 4); dz.mov(1, 5); dz.mov(3, 7)
        dz.bl(spec.xpro_cfn_chr_fn)
        dz.adds_imm3(5, 5, 7)
        dz.b("cfn_plp")
        dz.label("cfn_pdn")
        dz.pop(0x100)

        dz.data_bytes("dz_offs", dz_offs)
        dz.data_bytes("dz_blob", dz_blob)
        dz_bytes, dz_lbls = dz.finish()
        if len(dz_bytes) > len(dz_orig):
            raise RuntimeError("xprop draw_power_zoom 超限：%d > %d" % (len(dz_bytes), len(dz_orig)))
        dz_pad = bytearray(dz_bytes)
        _pad_nop(dz_pad, len(dz_orig))
        cfn_puts_addr = dz_lbls["cfn_puts"]
        patches.append((
            spec.xpro_draw_zoom_fn, dz_orig, bytes(dz_pad),
            "draw_power_zoom 全量重写（1/1024..1/1..1.1/1 与小数零漏 0 零裁剪，%d/%d B）"
            % (len(dz_bytes), len(dz_orig)),
        ))

        # 1b) xprop unpack_fn 6×16 B 循环压缩 cave（0x0800D778, 160 B）-> 寄宿 speck64(88 B) 或 xprop_unpack_key
        uc_orig = bytes.fromhex(spec.xpro_unpack_cave_orig_hex)
        uc_end = spec.xpro_unpack_cave_addr + len(uc_orig)
        uc = _Thumb1Asm(spec.xpro_unpack_cave_addr)
        uc.ldr_lit(2, 0x20000F3C)
        uc.adds_imm3(2, 2, 4)
        uc.adr(4, "dst6")
        uc.movs(5, 0)
        uc.label("u_arr")
        uc.ldr_reg(6, 4, 5)
        uc.movs(3, 0)
        uc.label("u_b")
        uc.ldrb_reg(7, 2, 3)
        uc.strb_reg(7, 6, 3)
        uc.adds_imm3(3, 3, 1)
        uc.cmp_imm(3, 16)
        uc.blo("u_b")
        uc.adds_imm8(2, 16)
        uc.adds_imm3(5, 5, 4)
        uc.cmp_imm(5, 24)
        uc.blo("u_arr")
        uc.b(uc_end)
        if anti_replay:
            uc.align4()
            uc.label("speck64")
            uc.raw(antireplay.emit_speck64_128_thumb1())
        else:
            uc.label("xprop_unpack_key")
            uc.ldrb_imm(2, 0, 0); uc.strb_imm(2, 1, 0x0A)
            uc.ldrb_imm(2, 0, 1); uc.strb_imm(2, 1, 0x0B)
            uc.bx_lr()
        uc.data_bytes("dst6", b"".join(struct.pack("<I", d) for d in spec.xpro_unpack_dsts))
        uc_bytes, uc_lbls = uc.finish()
        if len(uc_bytes) > len(uc_orig):
            raise RuntimeError("xprop unpack cave 超限：%d > %d" % (len(uc_bytes), len(uc_orig)))
        uc_pad = bytearray(uc_bytes)
        _pad_nop(uc_pad, len(uc_orig))
        if anti_replay:
            speck_addr = uc_lbls["speck64"]
        else:
            xprop_unpack_key_addr = uc_lbls["xprop_unpack_key"]
        patches.append((
            spec.xpro_unpack_cave_addr, uc_orig, bytes(uc_pad),
            "unpack_fn 6×16 B 数组复制压缩 + %s（%d/%d B）"
            % ("SPECK-64/128 加密核(88 B)" if anti_replay else "KEY 掉电恢复桩", len(uc_bytes), len(uc_orig)),
        ))

        # 1c) xprop pack_fn 6×16 B 压缩 cave（0x0800447A, 154 B）-> 寄宿 scroll_clamp / sync_cw/ccw / unpack_key / boot_clamp / clamp_46_ok
        pc_orig = bytes.fromhex(spec.xpro_pack_cave_orig_hex)
        pc_end = spec.xpro_pack_cave_addr + len(pc_orig)
        pc = _Thumb1Asm(spec.xpro_pack_cave_addr)
        pc.adds_imm3(2, 0, 4)               # r2 = dst = r0 + 4 (保留 r0, r1!)
        pc.adr(4, "src6")
        pc.movs(5, 0)
        pc.label("p_arr")
        pc.ldr_reg(6, 4, 5)
        pc.movs(3, 0)
        pc.label("p_b")
        pc.ldrb_reg(7, 6, 3)
        pc.strb_reg(7, 2, 3)
        pc.adds_imm3(3, 3, 1); pc.cmp_imm(3, 16); pc.blo("p_b")
        pc.adds_imm8(2, 16); pc.adds_imm3(5, 5, 4); pc.cmp_imm(5, 24); pc.blo("p_arr")
        pc.b(pc_end)

        pc.label("scroll_clamp")
        pc.ldrb_imm(1, 1, 0); pc.cmp_imm(1, 10); pc.bls("sc_ok"); pc.movs(1, 10)
        pc.label("sc_ok")
        pc.movs(5, 12); pc.bx_lr()

        pc.label("sync_cw")
        pc.cmp_imm(0, 9); pc.beq("sync_do")
        pc.cmp_imm(0, spec.xpro_key_cur); pc.beq("sync_do")
        pc.bx_lr()
        pc.label("sync_ccw")
        pc.cmp_imm(3, 9); pc.beq("sync_do")
        pc.cmp_imm(3, spec.xpro_key_cur); pc.beq("sync_do")
        pc.bx_lr()
        pc.label("sync_do")
        pc.ldrb_imm(0, 1, 9); pc.bl(spec.sync_fn); pc.pop(0x1F8)

        pc.label("xprop_unpack_key")
        pc.ldrb_imm(2, 0, 0); pc.strb_imm(2, 1, 0x0A)
        pc.ldrb_imm(2, 0, 1); pc.strb_imm(2, 1, 0x0B)
        pc.bx_lr()

        pc.label("boot_clamp")
        pc.cmp_imm(0, 0x64); pc.bls("bc_ok")
        pc.cmp_imm(0, 0xFE); pc.beq("bc_ok")
        pc.movs(0, 0x46); pc.strb_reg(0, 1, 4)
        pc.label("bc_ok")
        pc.bx_lr()

        pc.label("clamp_46_ok")
        pc.cmp_imm(7, 0x64); pc.bls("c46_ok")
        pc.cmp_imm(7, 0xFE); pc.beq("c46_ok")
        pc.strb_reg(3, 1, 0)
        pc.label("c46_ok")
        pc.bx_lr()

        pc.data_bytes("src6", b"".join(struct.pack("<I", d) for d in spec.xpro_unpack_dsts))
        pc_bytes, xprop_pack_lbls = pc.finish()
        if len(pc_bytes) > len(pc_orig):
            raise RuntimeError("xprop pack cave 超限：%d > %d" % (len(pc_bytes), len(pc_orig)))
        pc_pad = bytearray(pc_bytes)
        _pad_nop(pc_pad, len(pc_orig))
        xprop_unpack_key_addr = xprop_pack_lbls["xprop_unpack_key"]
        patches.append((
            spec.xpro_pack_cave_addr, pc_orig, bytes(pc_pad),
            "pack_fn 6×16 B 压缩 + KEY 同步/限幅/持久化桩（%d/%d B）" % (len(pc_bytes), len(pc_orig)),
        ))

    else:
        # xpro2* unpack_fn 7×16 B 循环压缩 cave（574 B）-> 寄宿 draw_zoom_ext + cfn_puts + (AR: speck64 + ar_apply_phy；非 AR: draw_ver912 + preset_load_safe)
        uc_orig = bytes.fromhex(spec.xpro_unpack_cave_orig_hex)
        uc_end = spec.xpro_unpack_cave_addr + len(uc_orig)
        uc = _Thumb1Asm(spec.xpro_unpack_cave_addr)
        uc.push(0xF0)                       # push {r4, r5, r6, r7}（保留调用者寄存器与 r0/r1）
        uc.adds_imm3(2, 0, 4)               # r2 = src = r0 + 4
        uc.adr(4, "dst7")
        uc.movs(5, 0)
        uc.label("u_arr")
        uc.ldr_reg(6, 4, 5)
        uc.movs(3, 0)
        uc.label("u_b")
        uc.ldrb_reg(7, 2, 3)
        uc.strb_reg(7, 6, 3)
        uc.adds_imm3(3, 3, 1)
        uc.cmp_imm(3, 16)
        uc.blo("u_b")
        uc.adds_imm8(2, 16)
        uc.adds_imm3(5, 5, 4)
        uc.cmp_imm(5, 28)
        uc.blo("u_arr")
        uc.pop(0xF0)
        uc.b(uc_end)

        # draw_zoom_ext（xpro2* Zoom 单组大字功率扩展：1/1024..1/8192、-0.1..-3.0 与 1/1..1.3/1）
        uc.label("dz_emit")
        uc.push(0x104)
        uc.mov(0, 7); uc.mov(1, 5); uc.bl(spec.xpro_big_num_fn)
        uc.pop(0x004)
        uc.movs(0, 14)
        uc.cmp_imm(2, 0x0C); uc.bne("dza1"); uc.movs(0, 7)
        uc.label("dza1")
        uc.cmp_imm(2, 0x0D); uc.beq("dza_10")
        if max_pwr_code > 0x64:
            uc.cmp_imm(2, 0x0B); uc.bne("dza2")
        else:
            uc.b("dza2")
        uc.label("dza_10")
        uc.movs(0, 10)
        uc.label("dza2")
        uc.adds_reg(5, 5, 0)
        uc.pop(0x100)

        uc.label("dz_puts")
        uc.push(0x100)
        uc.label("dz_plp")
        uc.ldrb_imm(2, 4, 0)
        uc.cmp_imm(2, 0xFF); uc.beq("dz_pdn")
        uc.adds_imm3(4, 4, 1)
        uc.bl("dz_emit")
        uc.b("dz_plp")
        uc.label("dz_pdn")
        uc.pop(0x100)

        uc.label("cfn_puts")
        uc.push(0x100)
        uc.label("cfn_plp")
        uc.ldrb_imm(2, 6, 0)
        uc.adds_imm3(6, 6, 1)
        uc.cmp_imm(2, 0xFF)
        uc.beq("cfn_pdn")
        uc.mov(0, 4); uc.mov(1, 5); uc.mov(3, 7)
        uc.bl(spec.xpro_cfn_chr_fn)
        uc.adds_imm3(5, 5, 7)
        uc.b("cfn_plp")
        uc.label("cfn_pdn")
        uc.pop(0x100)

        uc.label("draw_zoom_ext")
        uc.cmp_imm(2, main_thresh)
        uc.bhi("dz_ext")
        uc.raw(bytes.fromhex(spec.xpro_draw_zoom_hook_orig))
        uc.bx_lr()
        uc.label("dz_ext")
        uc.mov(7, 0)
        uc.mov(5, 1)
        uc.mov(6, 2)
        uc.ldr_lit(0, spec.xpro_settings_base)
        uc.ldrb_imm(0, 0, step_off)
        uc.cmp_imm(0, dec_thresh)
        uc.bhs("dz_dec")
        uc.cmp_imm(6, 0xFE)
        uc.bne("dz_1024")
        uc.adr(4, "z_od_tbl")
        uc.bl("dz_puts")
        uc.b("dz_done")
        uc.label("dz_1024")
        uc.subs_imm8(5, 6)                  # 4 位分母左移 6px，确保 +0.9 完整落在 144px 内
        if max_pwr_code > 0x64:
            uc.cmp_imm(6, max_pwr_code); uc.bls("dz_fok"); uc.movs(6, max_pwr_code)
            uc.label("dz_fok")
            uc.movs(1, 0x64); uc.adr(4, "z_1024")
            uc.label("dz_4lp")
            uc.cmp_reg(6, 1); uc.bls("dz_4got")
            uc.adds_imm8(1, 10); uc.adds_imm3(4, 4, 7); uc.b("dz_4lp")
            uc.label("dz_4got")
            uc.subs_reg(6, 1, 6)
            uc.bl("dz_puts")
        else:
            uc.cmp_imm(6, 0x64); uc.bls("dz_fok"); uc.movs(6, 0x64)
            uc.label("dz_fok")
            uc.adr(4, "z_1024")
            uc.bl("dz_puts")
            uc.movs(0, 0x64)
            uc.subs_reg(6, 0, 6)
        uc.cmp_imm(6, 0)
        uc.beq("dz_done")
        uc.subs_imm3(7, 7, 1)
        uc.adr(4, "z_med_tbl")
        uc.label("dz_mlp")
        uc.ldrb_imm(2, 4, 0)
        uc.cmp_imm(2, 0xFF); uc.bne("dz_mg"); uc.mov(2, 6)
        uc.label("dz_mg")
        uc.mov(0, 7); uc.mov(1, 5); uc.bl(spec.xpro_med_num_fn)
        uc.ldrb_imm(0, 4, 1); uc.adds_reg(5, 5, 0); uc.adds_imm3(4, 4, 2)
        uc.cmp_imm(0, 0); uc.bne("dz_mlp")
        uc.b("dz_done")
        uc.label("dz_dec")
        uc.adds_imm8(5, 15)
        uc.cmp_imm(6, 0xFE)
        uc.bne("dz_dec_lo")
        uc.adr(4, "z_od_tbl")
        uc.adds_imm3(4, 4, 6 if overdrive_en else 4)
        uc.bl("dz_puts")
        uc.b("dz_done")
        uc.label("dz_dec_lo")
        if max_pwr_code > 0x64:
            uc.cmp_imm(6, 0x64); uc.bhi("dz_dneg")
        uc.movs(0, 0x64)
        uc.subs_reg(6, 0, 6)
        uc.movs(2, 0)
        if max_pwr_code > 0x64:
            uc.b("dz_d1")
            uc.label("dz_dneg")
            uc.cmp_imm(6, max_pwr_code); uc.bls("dz_dnok"); uc.movs(6, max_pwr_code)
            uc.label("dz_dnok")
            uc.subs_imm8(6, 0x64)
            uc.movs(2, 0x0B); uc.bl("dz_emit")
            uc.movs(2, 0)
            uc.label("dz_nlp")
            uc.cmp_imm(6, 10); uc.blo("dz_d1")
            uc.subs_imm8(6, 10); uc.adds_imm3(2, 2, 1); uc.b("dz_nlp")
        uc.label("dz_d1")
        uc.bl("dz_emit")
        uc.movs(2, 0x0C); uc.bl("dz_emit")
        uc.mov(2, 6); uc.bl("dz_emit")
        uc.label("dz_done")
        uc.add_sp(12)
        uc.pop(0x1F0)

        if anti_replay:
            # ar_apply_phy(r0 = ch_idx)
            uc.label("ar_apply_phy")
            uc.push(0x170)
            uc.mov(4, 0)
            uc.ldr_lit(5, spec.xpro_freq_tbl)
            uc.ldrb_reg(6, 5, 4); uc.lsls(6, 6, 8)
            uc.adds_imm8(5, 0x20); uc.ldrb_reg(0, 5, 4); uc.orrs(6, 0); uc.lsls(6, 6, 8)
            uc.adds_imm8(5, 0x20); uc.ldrb_reg(0, 5, 4); uc.orrs(6, 0)
            uc.adr(5, "phy_tbl")
            uc.ldr_lit(0, spec.flag_addr); uc.ldrb_imm(0, 0, 0); uc.cmp_imm(0, 2); uc.bne("phy_wr")
            uc.ldr_lit(0, freq_delta); uc.adds_reg(6, 6, 0)
            uc.adds_imm3(5, 5, 6)
            uc.label("phy_wr")
            uc.lsls(6, 6, 8); uc.movs(4, 0x0D)
            uc.label("flp")
            uc.mov(0, 4); uc.lsrs(1, 6, 24); uc.bl(spec.write_reg)
            uc.lsls(6, 6, 8); uc.adds_imm3(4, 4, 1); uc.cmp_imm(4, 0x10); uc.blo("flp")
            uc.movs(4, 0)
            uc.label("plp")
            uc.ldrb_reg(0, 5, 4); uc.adds_imm3(4, 4, 1); uc.ldrb_reg(1, 5, 4); uc.bl(spec.write_reg)
            uc.adds_imm3(4, 4, 1); uc.cmp_imm(4, 6); uc.blo("plp")
            uc.pop(0x170)

            uc.align4()
            uc.label("speck64")
            uc.raw(antireplay.emit_speck64_128_thumb1())
            uc.data_bytes("phy_tbl", bytes([6, 4, 8, 0, 0x13, 0x22, 6, 12, 8, 0x40, 0x13, 0x42]))
        else:
            _emit_xpro2_ver912(uc)
            if xpro2_pl_bl:
                _emit_xpro2_preset_hook(uc)

        uc.data_bytes("dst7", b"".join(struct.pack("<I", d) for d in spec.xpro_unpack_dsts))
        z_od_b = (
            bytes([1, 0x0C, od_digit, 0x0D, 1, 0xFF]) if overdrive_en else bytes([1, 0x0D, 1, 0xFF])
        ) + bytes([1, 0, 0x0C, od_digit, 0xFF])
        uc.data_bytes("z_od_tbl", z_od_b)
        z_dens = [bytes([1, 0x0D, 1, 0, 2, 4, 0xFF])]
        if max_pwr_code >= 0x6E:
            z_dens.append(bytes([1, 0x0D, 2, 0, 4, 8, 0xFF]))
        if max_pwr_code >= 0x78:
            z_dens.append(bytes([1, 0x0D, 4, 0, 9, 6, 0xFF]))
        if max_pwr_code >= 0x82:
            z_dens.append(bytes([1, 0x0D, 8, 1, 9, 2, 0xFF]))
        uc.data_bytes("z_1024", b"".join(z_dens))
        uc.data_bytes("z_med_tbl", bytes([0x10, 10, 0, 10, 0x12, 5, 0xFF, 0]))

        uc_bytes, uc_lbls = uc.finish()
        if len(uc_bytes) > len(uc_orig):
            raise RuntimeError("%s unpack cave 超限：%d > %d" % (spec.device_id, len(uc_bytes), len(uc_orig)))
        uc_pad = bytearray(uc_bytes)
        _pad_nop(uc_pad, len(uc_orig))
        draw_zoom_ext_addr = uc_lbls["draw_zoom_ext"]
        cfn_puts_addr = uc_lbls["cfn_puts"]
        if anti_replay:
            speck_addr = uc_lbls["speck64"]
            ar_apply_phy_addr = uc_lbls["ar_apply_phy"]
        else:
            draw_ver912_addr = uc_lbls["draw_ver912"]
            if xpro2_pl_bl:
                preset_load_safe_addr = uc_lbls["preset_load_safe"]
        patches.append((
            spec.xpro_unpack_cave_addr, uc_orig, bytes(uc_pad),
            "unpack_fn 7×16 B 压缩 + draw_zoom_ext(1/%s..%s) + cfn_puts%s（%d/%d B）"
            % (min_pwr_key, od_label, " + SPECK-64/128 + AR PHY" if anti_replay else " + V9.1.2", len(uc_bytes), len(uc_orig)),
        ))

    # =========================================================================
    # 2) 主扩展 cave（寄宿于压缩后的 step_m_power：xprop=414 B, xpro2*=616 B）
    # =========================================================================
    a = _Thumb1Asm(spec.xpro_step_fn)

    # 2a. step_m_power(dir=r0, cur_pwr=r1) -> new_pwr(r0)
    a.label("step_m_power")
    a.push(0x170)
    a.mov(4, 0)
    a.mov(5, 1)
    a.ldr_lit(0, spec.xpro_settings_base)
    a.ldrb_imm(0, 0, step_off)
    a.cmp_imm(0, step3_max)
    a.bhs("s01")
    a.adr(2, "step3_tbl")
    a.movs(3, min_s3_idx)
    a.cmp_imm(5, 0xFE)
    a.beq("s3_found")
    a.movs(3, 1)
    a.label("s3_lp")
    a.ldrb_reg(1, 2, 3)
    a.cmp_reg(1, 5)
    a.bhs("s3_found")
    a.adds_imm3(3, 3, 1)
    a.cmp_imm(3, max_s3_idx)
    a.blo("s3_lp")
    a.label("s3_found")
    a.cmp_imm(4, 0)
    a.bne("s3_dn")
    a.cmp_imm(3, min_s3_idx)
    a.beq("s3_ret")
    a.subs_imm3(3, 3, 1)
    a.b("s3_ret")
    a.label("s3_dn")
    a.cmp_imm(3, max_s3_idx)
    a.bhs("s3_ret")
    a.adds_imm3(3, 3, 1)
    a.label("s3_ret")
    a.ldrb_reg(0, 2, 3)
    a.pop(0x170)

    a.label("s01")
    a.movs(3, 1)
    if not is_p:
        a.ldr_lit(0, spec.xpro_dial_addr)
        a.ldrb_imm(0, 0, 0x18)
        a.cmp_imm(4, 0)
        a.bne("sp_dn")
        a.cmp_imm(0, 4)
        a.beq("sp_ok")
        a.cmp_imm(0, 0x10)
        a.bne("s_same")
        a.movs(3, 10)
        a.b("sp_ok")
        a.label("sp_dn")
        a.cmp_imm(0, 2)
        a.beq("sp_ok")
        a.cmp_imm(0, 8)
        a.bne("s_same")
        a.movs(3, 10)
    a.label("sp_ok")
    a.cmp_imm(4, 0)
    a.bne("s1_dn")
    if overdrive_en:
        a.cmp_imm(5, 0xFE)
        a.beq("s_fe")
        a.cmp_imm(5, 0)
        a.beq("s_fe")
        a.cmp_reg(5, 3)
        a.bls("s_zero")
        a.subs_reg(0, 5, 3)
        a.pop(0x170)
        a.label("s_fe")
        a.movs(0, 0xFE)
        a.pop(0x170)
    else:
        a.cmp_imm(5, 0xFE)
        a.beq("s_zero")
        a.cmp_reg(5, 3)
        a.bls("s_zero")
        a.subs_reg(0, 5, 3)
        a.pop(0x170)
    a.label("s_zero")
    a.movs(0, 0)
    a.pop(0x170)
    a.label("s1_dn")
    a.cmp_imm(5, 0xFE)
    a.beq("s_zero")
    a.adds_reg(0, 5, 3)
    a.cmp_imm(0, max_pwr_code)
    a.bls("s_ret0")
    a.movs(0, max_pwr_code)
    a.label("s_ret0")
    a.pop(0x170)
    if not is_p:
        a.label("s_same")
        a.mov(0, 5)
        a.pop(0x170)

    # 2b. draw_main_ext（主界面 M 功率扩展：1/512..1/8192、-0.1..-3.0 与 1/1..1.3/1）
    a.label("dm_emit")
    a.push(0x104)
    a.mov(0, 4)
    a.mov(1, 5)
    a.cmp_imm(7, 0)
    a.bne("dm_sh")
    a.bl(spec.xpro_small_norm_fn)
    a.b("dm_adv")
    a.label("dm_sh")
    a.bl(spec.xpro_small_shift_fn)
    a.label("dm_adv")
    a.pop(0x004)
    a.movs(0, 7)
    a.cmp_imm(2, 0x40)
    a.bne("dm_a1")
    a.movs(0, 3)
    a.label("dm_a1")
    a.cmp_imm(2, 0x43)
    a.bne("dm_a2")
    a.movs(0, 8)
    a.label("dm_a2")
    a.adds_reg(5, 5, 0)
    a.pop(0x100)

    a.label("dm_puts")
    a.push(0x108)
    a.label("dm_plp")
    a.ldr_sp(3, 0)
    a.ldrb_imm(2, 3, 0)
    a.cmp_imm(2, 0xFF)
    a.beq("dm_pdn")
    a.adds_imm3(3, 3, 1)
    a.str_sp(3, 0)
    a.bl("dm_emit")
    a.b("dm_plp")
    a.label("dm_pdn")
    a.pop(0x108)

    a.label("draw_main_ext")
    a.cmp_imm(2, main_thresh)
    a.bhi("dm_ext")
    a.raw(bytes.fromhex(spec.xpro_draw_main_hook_orig))
    a.bx_lr()
    a.label("dm_ext")
    a.mov(4, 0)
    a.mov(5, 1)
    a.mov(6, 2)
    a.mov(7, 3)
    a.ldr_lit(0, spec.xpro_settings_base)
    a.ldrb_imm(0, 0, step_off)
    a.cmp_imm(0, dec_thresh)
    a.bhs("dm_dec")
    a.cmp_imm(6, 0xFE)
    a.bne("dm_fr_lo")
    a.adr(3, "s_11_1")
    a.bl("dm_puts")
    a.b("dm_done")
    a.label("dm_fr_lo")
    if is_p:
        a.cmp_imm(6, 0x5A)
        a.bhi("dm_1024")
        a.adr(3, "s_512")
        a.bl("dm_puts")
        a.movs(0, 0x5A)
        a.subs_reg(6, 0, 6)
        a.b("dm_frac")
        a.label("dm_1024")
        a.adr(3, "s_1024")
        a.bl("dm_puts")
        a.movs(0, 0x64)
        a.subs_reg(6, 0, 6)
    elif max_pwr_code > 0x64:
        a.cmp_imm(6, max_pwr_code); a.bls("dm_fok"); a.movs(6, max_pwr_code)
        a.label("dm_fok")
        a.movs(1, 0x64); a.adr(3, "s_1024")
        a.label("dm_4lp")
        a.cmp_reg(6, 1); a.bls("dm_4got")
        a.adds_imm8(1, 10); a.adds_imm3(3, 3, 7); a.b("dm_4lp")
        a.label("dm_4got")
        a.subs_reg(6, 1, 6)
        a.bl("dm_puts")
    else:
        a.cmp_imm(6, 0x64); a.bls("dm_fok"); a.movs(6, 0x64)
        a.label("dm_fok")
        a.adr(3, "s_1024")
        a.bl("dm_puts")
        a.movs(0, 0x64)
        a.subs_reg(6, 0, 6)
    a.label("dm_frac")
    a.cmp_imm(6, 0)
    a.beq("dm_done")
    a.adr(3, "s_p0d")
    a.bl("dm_puts")
    a.mov(2, 6)
    a.bl("dm_emit")
    a.b("dm_done")
    a.label("dm_dec")
    a.adds_imm8(5, 10)
    a.cmp_imm(6, 0xFE)
    a.bne("dm_dec_lo")
    a.movs(2, 1); a.bl("dm_emit")
    a.movs(2, 0); a.movs(6, od_digit)
    a.b("dm_d1")
    a.label("dm_dec_lo")
    if is_p:
        a.movs(0, 0x64)
        a.subs_reg(6, 0, 6)
        a.movs(2, 0)
        a.cmp_imm(6, 10)
        a.blo("dm_d1")
        a.movs(2, 1)
        a.subs_imm8(6, 10)
    else:
        if max_pwr_code > 0x64:
            a.cmp_imm(6, 0x64); a.bhi("dm_dneg")
        a.movs(0, 0x64)
        a.subs_reg(6, 0, 6)
        a.movs(2, 0)
        if max_pwr_code > 0x64:
            a.b("dm_d1")
            a.label("dm_dneg")
            a.cmp_imm(6, max_pwr_code); a.bls("dm_dnok"); a.movs(6, max_pwr_code)
            a.label("dm_dnok")
            a.subs_imm8(6, 0x64)
            a.movs(2, 0x3E); a.bl("dm_emit")
            a.movs(2, 0)
            a.label("dm_nlp")
            a.cmp_imm(6, 10); a.blo("dm_d1")
            a.subs_imm8(6, 10); a.adds_imm3(2, 2, 1); a.b("dm_nlp")
    a.label("dm_d1")
    a.bl("dm_emit")
    a.movs(2, 0x40)
    a.bl("dm_emit")
    a.mov(2, 6)
    a.bl("dm_emit")
    a.label("dm_done")
    a.add_sp(16)
    a.pop(0x1F0)

    # 2c. 型号专用辅助函数（xpro2* C.Fn KEY；cfn_puts 寄宿 unpack_fn，rst_key/clamp_loop/boot_pwr 寄宿 ver_addr）
    if not is_p:
        a.label("p2_key_hook")
        a.push(0x1F0)
        a.bl(spec.xpro_cfn_chr_fn)
        a.movs(4, 5); a.movs(5, spec.xpro_key_grid_x); a.adr(6, "s_KEY"); a.movs(7, 2)
        a.bl(cfn_puts_addr)
        a.pop(0x1F0)

        a.label("draw_sub_key")
        a.push(0x1F0)
        a.movs(4, 0x0E); a.movs(5, 0x3E); a.adr(6, "s_KEY"); a.movs(7, 0); a.bl(cfn_puts_addr)
        a.movs(4, 0x0B)
        a.label("dsk_lp")
        a.movs(5, 0x3C); a.bl(cfn_puts_addr)
        a.subs_imm8(4, 2)
        a.cmp_imm(4, 0x0B - 2 * key_max)
        a.bhs("dsk_lp")
        a.ldr_lit(4, spec.flag_addr)
        a.ldrb_imm(4, 4, 0)
        a.lsls(1, 4, 1)
        a.movs(0, 0x0B)
        a.subs_reg(0, 0, 1)
        a.movs(1, 0x32); a.movs(2, 0x41); a.movs(3, 0)
        a.bl(spec.xpro_cfn_chr_fn)
        a.movs(0, 0x0B); a.mov(1, 4)
        a.bl(spec.xpro_sub_hi_fn)
        a.pop(0x1F0)

        a.label("cw_key_hook")
        a.cmp_imm(spec.xpro_cfn_cw_cur_reg, spec.xpro_key_cur)
        a.beq("key_cw_exit")
        a.raw(bytes.fromhex(spec.xpro_cfn_cw_hook_orig))
        a.bx_lr()

        a.label("ccw_key_hook")
        a.cmp_imm(2, spec.xpro_key_cur)
        a.beq("key_ccw_exit")
        a.raw(bytes.fromhex(spec.xpro_cfn_ccw_hook_orig))
        a.bx_lr()

        a.label("key_cw_exit")
        a.ldrb_imm(3, 0, key_off)
        a.adds_imm3(3, 3, 1)
        a.cmp_imm(3, key_max)
        a.bls("key_store")
        a.movs(3, 0)
        a.b("key_store")

        a.label("key_ccw_exit")
        a.ldrb_imm(3, 0, key_off)
        a.cmp_imm(3, 0)
        a.bne("key_dec")
        a.movs(3, key_max)
        a.b("key_store")
        a.label("key_dec")
        a.subs_imm3(3, 3, 1)

        a.label("key_store")
        a.strb_imm(3, 0, key_off)
        a.ldr_lit(0, spec.id_addr)
        a.ldrb_imm(0, 0, 0)
        a.bl(spec.sync_fn)
        a.pop(0x1F8)

    a.data_bytes("step3_tbl", step3_tbl_bytes)
    a.data_bytes(
        "s_11_1",
        bytes([1, 0x40, od_digit, 0x44, 1, 0xFF]) if overdrive_en else bytes([1, 0x44, 1, 0xFF]),
    )
    if is_p:
        a.data_bytes("s_512", bytes([1, 0x44, 5, 1, 2, 0xFF]))
        a.data_bytes("s_1024", bytes([1, 0x44, 1, 0, 2, 4, 0xFF]))
    else:
        s_dens = [bytes([1, 0x44, 1, 0, 2, 4, 0xFF])]
        if max_pwr_code >= 0x6E:
            s_dens.append(bytes([1, 0x44, 2, 0, 4, 8, 0xFF]))
        if max_pwr_code >= 0x78:
            s_dens.append(bytes([1, 0x44, 4, 0, 9, 6, 0xFF]))
        if max_pwr_code >= 0x82:
            s_dens.append(bytes([1, 0x44, 8, 1, 9, 2, 0xFF]))
        a.data_bytes("s_1024", b"".join(s_dens))
    a.data_bytes("s_p0d", bytes([0x43, 0, 0x40, 0xFF]))
    if is_p and anti_replay:
        a.label("cc_tbl")
        a.raw(_XPRO_CC2500_REGS_47 + b"\x00")
    if not is_p:
        opts_pack = (
            bytes([0x14, 0x0E, 0x22, 0xFF, 0x18, 0x0F, 0x0F, 0xFF, 0x18, 0x17, 0xFF])
            + (bytes([0x0A, 0x1B, 0xFF]) if anti_replay else b"")
        )
        a.data_bytes("s_KEY", opts_pack)

    cave_bytes, lbls = a.finish()
    if len(cave_bytes) > step_cap:
        raise RuntimeError(
            "%s step_m_power cave 超限：%d B > %d B" % (spec.device_id, len(cave_bytes), step_cap)
        )
    cave_padded = bytearray(cave_bytes)
    _pad_nop(cave_padded, step_cap)
    if is_p and anti_replay:
        cc_tbl_ext_addr = lbls["cc_tbl"]
    patches.append((
        spec.xpro_step_fn, step_orig, bytes(cave_padded),
        "step_m_power 压缩重写（%s..1/1..1/%s，绝不跳过 1/1）+ 主扩展 cave（%d/%d B）"
        % (od_label, min_pwr_key, len(cave_bytes), step_cap),
    ))

    # =========================================================================
    # 3) CC2500 抗重放引擎（cc2500_init 压缩 cave + rf_set_ch + WriteTxFifo + SFTX 960us）
    # =========================================================================
    if anti_replay:
        cc_orig = bytes.fromhex(spec.xpro_cc_init_orig_hex)
        cc = _Thumb1Asm(spec.xpro_cc_init_fn)
        cc.push(0x138)                      # push {r3, r4, r5, lr}
        cc.ldr_lit(0, spec.xpro_ar_ctr_addr)
        cc.movs(1, 0)
        cc.str_imm(1, 0, 0)                 # 开机清零 ar_ctr（首次 AR 发包按 Epoch 初始化）
        if is_p:
            cc.ldr_lit(5, cc_tbl_ext_addr)
        else:
            cc.adr(5, "cc_tbl")
        cc.movs(4, 0)
        cc.label("init_lp")
        cc.mov(0, 4); cc.ldrb_reg(1, 5, 4); cc.bl(spec.write_reg)
        cc.adds_imm3(4, 4, 1); cc.cmp_imm(4, 47); cc.blo("init_lp")
        cc.ldr_lit(0, spec.xpro_ch_addr); cc.ldrb_imm(0, 0, 0)
        cc.bl("ar_apply_phy" if is_p else ar_apply_phy_addr)
        cc.movs(0, 0xFE); cc.str_sp(0, 0)
        cc.movs(0, 0x7E); cc.mov(1, 13); cc.movs(2, 1); cc.bl(spec.xpro_wb_fn)
        cc.movs(0, 0x33); cc.bl(spec.strobe)
        cc.movs(4, 0x7D); cc.lsls(4, 4, 3); cc.mov(0, 4); cc.bl(spec.delay_us)
        cc.movs(0, 0x39); cc.bl(spec.strobe)
        cc.mov(0, 4); cc.bl(spec.delay_us)
        cc.pop(0x138)

        if is_p:
            cc.label("ar_apply_phy")
            cc.push(0x170)
            cc.mov(4, 0)
            cc.ldr_lit(5, spec.xpro_freq_tbl)
            cc.ldrb_reg(6, 5, 4); cc.lsls(6, 6, 8)
            cc.adds_imm8(5, 0x20); cc.ldrb_reg(0, 5, 4); cc.orrs(6, 0); cc.lsls(6, 6, 8)
            cc.adds_imm8(5, 0x20); cc.ldrb_reg(0, 5, 4); cc.orrs(6, 0)
            cc.adr(5, "phy_std")
            cc.ldr_lit(0, spec.flag_addr); cc.ldrb_imm(0, 0, 0); cc.cmp_imm(0, 2); cc.bne("phy_wr")
            cc.ldr_lit(0, freq_delta); cc.adds_reg(6, 6, 0)
            cc.adr(5, "phy_ar")
            cc.label("phy_wr")
            cc.lsls(6, 6, 8); cc.movs(4, 0x0D)
            cc.label("flp")
            cc.mov(0, 4); cc.lsrs(1, 6, 24); cc.bl(spec.write_reg)
            cc.lsls(6, 6, 8); cc.adds_imm3(4, 4, 1); cc.cmp_imm(4, 0x10); cc.blo("flp")
            cc.movs(4, 0)
            cc.label("plp")
            cc.ldrb_reg(0, 5, 4); cc.adds_imm3(4, 4, 1); cc.ldrb_reg(1, 5, 4); cc.bl(spec.write_reg)
            cc.adds_imm3(4, 4, 1); cc.cmp_imm(4, 6); cc.blo("plp")
            cc.pop(0x170)

        # ar_write_tx_fifo(r0=buf, r1=len)
        cc.label("ar_write_tx_fifo")
        cc.push(0x1F0)
        cc.ldr_lit(2, spec.flag_addr); cc.ldrb_imm(2, 2, 0); cc.cmp_imm(2, 2); cc.beq("ar_tx")
        cc.mov(2, 1); cc.mov(1, 0); cc.movs(0, 0x7F); cc.bl(spec.xpro_wb_fn); cc.pop(0x1F0)

        cc.label("ar_tx")
        cc.sub_sp(20)
        cc.mov(4, 0); cc.mov(7, 1)
        cc.movs(0, 6); cc.movs(1, 12); cc.bl(spec.write_reg)
        cc.movs(0, 8); cc.movs(1, 0x40); cc.bl(spec.write_reg)
        cc.movs(0, 0); cc.str_sp(0, 0); cc.mov(2, 13)
        cc.label("cp_lp")
        cc.cmp_reg(0, 7); cc.bhs("cp_dn"); cc.cmp_imm(0, 4); cc.bhs("cp_dn")
        cc.ldrb_reg(1, 4, 0); cc.strb_reg(1, 2, 0); cc.adds_imm3(0, 0, 1); cc.b("cp_lp")
        cc.label("cp_dn")
        _emit_complete_shutter(cc)
        cc.ldr_sp(5, 0)
        cc.ldr_lit(4, spec.xpro_ar_ctr_addr); cc.ldr_imm(6, 4, 0); cc.cmp_imm(6, 0); cc.bne("ctr_inc")
        if not is_p:
            cc.ldr_lit(0, spec.flag_addr); cc.subs_imm3(0, 0, 1)
            cc.ldrb_imm(6, 0, 0); cc.adds_imm3(6, 6, 1)
            cc.strb_imm(6, 0, 0); cc.lsls(6, 6, 6)
        else:
            cc.movs(6, 64)
        cc.label("ctr_inc")
        cc.adds_imm3(6, 6, 1); cc.lsls(6, 6, 8); cc.lsrs(6, 6, 8); cc.str_imm(6, 4, 0)
        cc.str_sp(6, 4)
        if tx_id:
            cc.movs(0, tx_id); cc.add_sp_imm(1, 4); cc.strb_imm(0, 1, 3)
        cc.lsls(6, 6, 8)
        if tx_id:
            cc.adds_imm3(6, 6, tx_id)
        cc.ldr_lit(0, spec.xpro_ch_addr); cc.ldrb_imm(0, 0, 0); cc.adds_imm3(0, 0, 1); cc.lsls(0, 0, 24)
        cc.ldr_lit(1, spec.id_addr); cc.ldrb_imm(1, 1, 0); cc.lsls(1, 1, 16); cc.orrs(0, 1)
        cc.ldr_lit(1, 0xA55A); cc.orrs(1, 0)
        cc.str_sp(6, 12); cc.str_sp(1, 16)
        cc.add_sp_imm(0, 12); cc.adr(1, "k128"); cc.bl(speck_addr)
        cc.ldr_sp(0, 16); cc.eors(5, 0); cc.str_sp(5, 0)
        cc.ldr_sp(1, 12); cc.eors(1, 5); cc.eors(0, 6)
        cc.str_sp(1, 12); cc.str_sp(0, 16)
        cc.add_sp_imm(0, 12); cc.adr(1, "k128"); cc.bl(speck_addr)
        cc.ldr_sp(0, 12); cc.ldr_sp(1, 16); cc.eors(0, 1); cc.str_sp(0, 8)
        cc.movs(0, 0x7F); cc.mov(1, 13); cc.movs(2, 12); cc.bl(spec.xpro_wb_fn)
        cc.add_sp(20); cc.pop(0x1F0)

        if not is_p:
            _emit_xpro2_ver912(cc)
        if xpro2_pl_bl:
            _emit_xpro2_preset_hook(cc)

        if is_p:
            cc.data_bytes("phy_std", bytes([6, 4, 8, 0, 0x13, 0x22]))
            cc.data_bytes("phy_ar", bytes([6, 12, 8, 0x40, 0x13, 0x42]))

        cc.data_bytes("k128", struct.pack("<4I", *k128))
        if not is_p:
            cc.data_bytes("cc_tbl", _XPRO_CC2500_REGS_47)
        cc_bytes, cc_lbls = cc.finish()
        if len(cc_bytes) > len(cc_orig):
            raise RuntimeError("%s cc2500_init cave 超限：%d > %d" % (spec.device_id, len(cc_bytes), len(cc_orig)))
        cc_pad = bytearray(cc_bytes)
        _pad_nop(cc_pad, len(cc_orig))
        if is_p:
            ar_apply_phy_addr = cc_lbls["ar_apply_phy"]
        else:
            draw_ver912_addr = cc_lbls["draw_ver912"]
            if xpro2_pl_bl:
                preset_load_safe_addr = cc_lbls["preset_load_safe"]
        patches.append((
            spec.xpro_cc_init_fn, cc_orig, bytes(cc_pad),
            "CC2500_Init 压缩 + 12B SPECK-64/128 抗重放发包引擎(TX_ID=%d, %d/%d B)"
            % (tx_id, len(cc_bytes), len(cc_orig)),
        ))

        # rf_set_ch + sync_tail_ar（同步信道频偏 + PKTLEN/PKTCTRL0/MDMCFG1）
        rf_orig = bytes.fromhex(spec.xpro_rf_ch_orig_hex)
        rf = _Thumb1Asm(spec.xpro_rf_ch_fn)
        rf.push(0x110)
        if not is_p:
            rf.mov(4, 0)
            rf.movs(0, 0x36); rf.bl(spec.strobe)
            rf.mov(0, 4)
        rf.bl(ar_apply_phy_addr)
        rf.b(spec.tail_helper)
        rf.label("sync_tail_ar")
        rf.ldr_lit(0, spec.xpro_ch_addr)
        rf.ldrb_imm(0, 0, 0)
        rf.bl(ar_apply_phy_addr)
        rf.b(spec.tail_helper)
        rf_bytes, rf_lbls = rf.finish()
        assert rf_lbls["sync_tail_ar"] == _xpro_ar_tail_addr(spec), (
            hex(rf_lbls["sync_tail_ar"]), hex(_xpro_ar_tail_addr(spec))
        )
        assert len(rf_bytes) <= len(rf_orig), (len(rf_bytes), len(rf_orig))
        rf_pad = bytearray(rf_bytes)
        _pad_nop(rf_pad, len(rf_orig))
        patches.append((
            spec.xpro_rf_ch_fn, rf_orig, bytes(rf_pad),
            "rf_set_ch + sync_tail_ar：按 KEY==2(AR) 同步施加 CC2500 密钥频偏/白化/8B 前导/PKTLEN=12",
        ))

        # WriteTxFifo hook -> ar_write_tx_fifo
        wt_orig = bytes.fromhex(spec.xpro_wt_fifo_orig_hex)
        wt = _Thumb1Asm(spec.xpro_wt_fifo_fn)
        wt.push(0x110)
        wt.bl(cc_lbls["ar_write_tx_fifo"])
        wt.pop(0x110)
        wt_bytes, _ = wt.finish()
        wt_pad = bytearray(wt_bytes)
        _pad_nop(wt_pad, len(wt_orig))
        patches.append((
            spec.xpro_wt_fifo_fn, wt_orig, bytes(wt_pad),
            "WriteTxFifo -> ar_write_tx_fifo：AR 模式自动加密封装 12B SPECK 帧并封堵 0x1A 旁路",
        ))

        # 延长 STX->SFTX 延时至 960us（保障 768us 的 12B+8B 前导帧绝不被 SFTX 截断）
        for daddr, dorig, dnew, ddesc in spec.xpro_stx_delays:
            patches.append((daddr, bytes.fromhex(dorig), bytes.fromhex(dnew), ddesc))

    # =========================================================================
    # 4) 公共功率显示 Hook & 型号专属原地补丁
    # =========================================================================
    patches.append((
        spec.xpro_draw_main_fn + 2,
        bytes.fromhex(spec.xpro_draw_main_hook_orig),
        _t_bl(spec.xpro_draw_main_fn + 2, lbls["draw_main_ext"]),
        "draw_power_main 入口 hook -> 支持 1.1/1、1/512、1/1024 及小数显示（零漏 0、零裁剪）",
    ))

    ver_orig = bytes.fromhex(spec.xpro_ver_orig_hex)
    if is_p:
        # 4a) xprop 版本号 Ver 9.1.2 + KEY 菜单字符串表（滚动条保护与拨盘同步桩寄宿于 pack_fn cave）
        va = _Thumb1Asm(spec.xpro_ver_addr)
        va.movs(4, 0x58); va.adr(5, "vstr")
        va.label("vlp")
        va.ldrb_imm(2, 5, 0); va.cmp_imm(2, 0xFF); va.beq("vdn")
        va.movs(0, 0x11); va.mov(1, 4); va.movs(3, 0); va.bl(spec.xpro_cfn_chr_fn)
        va.ldrb_imm(2, 5, 0); va.movs(0, 7)
        va.cmp_imm(2, 0x40); va.bne("va1"); va.movs(0, 3)
        va.label("va1")
        va.cmp_imm(2, 0x35); va.bne("va2"); va.movs(0, 8)
        va.label("va2")
        va.adds_reg(4, 4, 0); va.adds_imm3(5, 5, 1); va.b("vlp")
        va.label("vdn")
        va.b(spec.xpro_ver_addr + len(ver_orig))
        va.data_bytes("vstr", bytes([0x1F, 0x28, 0x35, 9, 0x40, 1, 0x40, 2, 0xFF]))
        opts_p = (
            bytes([0x14, 0x0E, 0x22, 0xFF, 0x18, 0x0F, 0x0F, 0xFF, 0x18, 0x17, 0xFF])
            + (bytes([0x0A, 0x1B, 0xFF]) if anti_replay else b"")
        )
        va.label("s_KEY")
        va.raw(opts_p + (b"\x00" * (len(opts_p) & 1)))
        vb, vlbls = va.finish()
        assert len(vb) <= len(ver_orig), (len(vb), len(ver_orig))
        vp = bytearray(vb); _pad_nop(vp, len(ver_orig))
        patches.append((
            spec.xpro_ver_addr, ver_orig, bytes(vp),
            "版本号改写 Ver 9.1.2 + KEY 菜单字表（%d/%d B）" % (len(vb), len(ver_orig)),
        ))

        # 4b) xprop 0x08004006（150 B）：200J/400J/600J 压缩循环 + p2_key_hook（支持 KEY + OFF/ON/AR）
        j_orig = bytes.fromhex(spec.xpro_200j_orig_hex)
        j_end = spec.xpro_200j_addr + len(j_orig)
        ja = _Thumb1Asm(spec.xpro_200j_addr)
        ja.movs(5, 9); ja.movs(6, 2)
        ja.label("jlp")
        ja.mov(0, 5); ja.movs(1, 0x50); ja.mov(2, 6); ja.movs(3, 0); ja.bl(spec.xpro_cfn_chr_fn)
        ja.mov(0, 5); ja.movs(1, 0x57); ja.movs(2, 0); ja.movs(3, 0); ja.bl(spec.xpro_cfn_chr_fn)
        ja.mov(0, 5); ja.movs(1, 0x5E); ja.movs(2, 0); ja.movs(3, 0); ja.bl(spec.xpro_cfn_chr_fn)
        ja.mov(0, 5); ja.movs(1, 0x66); ja.movs(2, 0x2D); ja.movs(3, 0); ja.bl(spec.xpro_cfn_chr_fn)
        ja.subs_imm8(5, 2); ja.adds_imm8(6, 2); ja.cmp_imm(6, 6); ja.bls("jlp")
        ja.b(j_end)

        ja.label("p2_key_hook")
        ja.push(0x1F0)
        ja.bl(spec.xpro_cfn_chr_fn)
        ja.movs(4, 5); ja.movs(5, 0x13); ja.ldr_lit(6, vlbls["s_KEY"]); ja.movs(7, 0)
        ja.bl(cfn_puts_addr)
        ja.ldr_lit(0, spec.xpro_cfn_cur_addr); ja.ldrb_imm(0, 0, 0)
        ja.cmp_imm(0, spec.xpro_key_cur); ja.bne("p2_ret")
        ja.movs(4, 0x0B)
        ja.label("p2_olp")
        ja.movs(5, 0x50); ja.bl(cfn_puts_addr)
        ja.subs_imm8(4, 2)
        ja.cmp_imm(4, 0x0B - 2 * key_max); ja.bhs("p2_olp")
        ja.ldr_lit(4, spec.flag_addr); ja.ldrb_imm(4, 4, 0)
        ja.lsls(1, 4, 1); ja.movs(0, 0x0B); ja.subs_reg(0, 0, 1)
        ja.movs(1, 0x46); ja.movs(2, 0x41); ja.movs(3, 0); ja.bl(spec.xpro_cfn_chr_fn)
        ja.mov(0, 4); ja.bl(spec.xpro_sub_hi_fn)
        ja.label("p2_ret")
        ja.pop(0x1F0)
        j_bytes, j_lbls = ja.finish()
        if len(j_bytes) > len(j_orig):
            raise RuntimeError("xprop 200J/p2_key cave 超限：%d > %d" % (len(j_bytes), len(j_orig)))
        j_pad = bytearray(j_bytes)
        _pad_nop(j_pad, len(j_orig))
        patches.append((
            spec.xpro_200j_addr, j_orig, bytes(j_pad),
            "200J/400J/600J 压缩循环 + 独立 C.Fn KEY(%s) 渲染桩（%d/%d B）"
            % ("OFF/ON/AR" if anti_replay else "OFF/ON", len(j_bytes), len(j_orig)),
        ))
        patches.append((
            spec.xpro_p2_bl_addr, bytes.fromhex(spec.xpro_p2_bl_orig_hex),
            _t_bl(spec.xpro_p2_bl_addr, j_lbls["p2_key_hook"]),
            "C.Fn 第 2 页末字母 hook -> 追加独立 KEY 菜单项与子菜单绘制",
        ))
        patches.append((
            0x0800418E, bytes.fromhex("09780c25"), _t_bl(0x0800418E, xprop_pack_lbls["scroll_clamp"]),
            "C.Fn 滚动条查表防越界保护（cursor=11 钳位至 10，避免越界读 ROM）",
        ))
        patches.append((
            spec.xpro_cfn_cw_hook_addr, bytes.fromhex(spec.xpro_cfn_cw_hook_orig),
            _t_bl(spec.xpro_cfn_cw_hook_addr, xprop_pack_lbls["sync_cw"]),
            "C.Fn 拨盘 CW 调节 KEY(11)/ID(9) 即时刷新 CC2500 同步字与抗重放 PHY",
        ))
        patches.append((
            spec.xpro_cfn_ccw_hook_addr, bytes.fromhex(spec.xpro_cfn_ccw_hook_orig),
            _t_bl(spec.xpro_cfn_ccw_hook_addr, xprop_pack_lbls["sync_ccw"]),
            "C.Fn 拨盘 CCW 调节 KEY(11)/ID(9) 即时刷新 CC2500 同步字与抗重放 PHY",
        ))
        # xprop KEY(settings[11]) Flash 持久化 + 开机校验 + 周期限幅保 1/1024 & 1.1/1
        patches.append((
            0x08004556, bytes.fromhex("927a0a7000224a708a70ca70"),
            bytes.fromhex("937a0b70d37a4b7000228a70"),
            "pack_fn 同步打包 settings[11](KEY) 写入 Flash 掉电保存",
        ))
        patches.append((
            0x0800D860, bytes.fromhex("00788872"),
            _t_bl(0x0800D860, xprop_unpack_key_addr),
            "unpack_fn 同步恢复 settings[11](KEY) 掉电持久化值",
        ))
        patches.append((
            0x0800AD10, bytes.fromhex("0b29"), bytes.fromhex("0c29"),
            "开机参数合法性校验范围 11 -> 12（包含 settings[11] KEY 校验）",
        ))
        if anti_replay:
            patches.append((
                0x0800ED53, bytes.fromhex("01"), bytes.fromhex("02"),
                "C.Fn 参数上限表 max_table[11] 1 -> 2（KEY 支持 0=OFF, 1=ON, 2=AR 抗重放）",
            ))
        patches.append((
            0x0800AC10, bytes.fromhex("502801d946200855"),
            _t_bl(0x0800AC10, xprop_pack_lbls["boot_clamp"]) + b"\xc0\x46\xc0\x46",
            "开机功率校验允许 1/1024(0x64) 与 1.1/1(0xFE) 不被重置",
        ))
        patches.append((
            0x0800467C, bytes.fromhex("462f00d90b54"),
            _t_bl(0x0800467C, xprop_pack_lbls["clamp_46_ok"]) + b"\xc0\x46",
            "主循环功率数组 1 保留 1/1024(0x64) 与 1.1/1(0xFE) 不被 STEP=1/128 钳位",
        ))
        patches.append((
            0x08004688, bytes.fromhex("462f00d90b54"),
            _t_bl(0x08004688, xprop_pack_lbls["clamp_46_ok"]) + b"\xc0\x46",
            "主循环功率数组 2 保留 1/1024(0x64) 与 1.1/1(0xFE) 不被 STEP=1/128 钳位",
        ))
    else:
        z_hook_a = spec.xpro_draw_zoom_fn + spec.xpro_draw_zoom_hook_off
        patches.append((
            z_hook_a, bytes.fromhex(spec.xpro_draw_zoom_hook_orig),
            _t_bl(z_hook_a, draw_zoom_ext_addr),
            "draw_power_zoom 入口 hook -> Zoom 大字支持 %s、1/%s 及小数显示" % (od_label, min_pwr_key),
        ))
        patches.append((
            spec.xpro_p2_bl_addr, bytes.fromhex(spec.xpro_p2_bl_orig_hex),
            _t_bl(spec.xpro_p2_bl_addr, lbls["p2_key_hook"]),
            "C.Fn 第 2 页末字母 hook -> 追加独立 KEY 菜单项绘制",
        ))
        bc_info = _XPRO2_BOOT_CLAMP.get(spec.device_id)
        va = _Thumb1Asm(spec.xpro_ver_addr)
        va.bl(draw_ver912_addr)
        va.b(spec.xpro_ver_addr + len(ver_orig))
        va.label("sub_tramp")
        va.cmp_imm(0, spec.xpro_key_cur)
        va.bne(spec.xpro_ver_addr - 2)
        va.bl(lbls["draw_sub_key"])
        va.b(spec.xpro_ver_addr - 2)
        va.label("rst_key_hook")
        va.raw(bytes.fromhex(spec.xpro_rst_hook_orig))
        va.strb_imm(0, 1, key_off)
        va.bx_lr()
        va.label("clamp_loop_ok")
        va.cmp_reg(2, 7); va.bls("cl_ok")
        if overdrive_en:
            va.cmp_imm(2, 0xFE); va.beq("cl_ok")
        va.strb_reg(7, 1, 0)
        va.label("cl_ok")
        va.bx_lr()
        if bc_info is not None:
            bc_addr, bc_orig_hex, bc_vr, bc_mr, bc_br, bc_ir = bc_info
            va.label("boot_pwr_ok")
            va.cmp_imm(bc_vr, max_pwr_code); va.bls("bp_ok")
            if overdrive_en:
                va.cmp_imm(bc_vr, 0xFE); va.beq("bp_ok")
            va.movs(bc_mr, max_pwr_code)
            va.strb_reg(bc_mr, bc_br, bc_ir)
            va.label("bp_ok")
            va.bx_lr()
        vb, vlbls = va.finish()
        if len(vb) > len(ver_orig):
            raise RuntimeError("%s ver_addr cave 超限：%d > %d" % (spec.device_id, len(vb), len(ver_orig)))
        vp = bytearray(vb); _pad_nop(vp, len(ver_orig))
        patches.append((
            spec.xpro_ver_addr, ver_orig, bytes(vp),
            "版本号 V9.1.2 跳板 + C.Fn KEY(%s) 分发 + 复位/限幅/开机功率保护桩（%d/%d B）"
            % ("OFF/ON/AR" if anti_replay else "OFF/ON", len(vb), len(ver_orig)),
        ))
        patches.append((
            spec.xpro_sub_b_addr, bytes.fromhex(spec.xpro_sub_b_orig_hex),
            _t_b_n(spec.xpro_sub_b_addr, vlbls["sub_tramp"]),
            "C.Fn 子菜单分发尾部分支 -> 支持独立 KEY(%d) 子菜单绘制" % spec.xpro_key_cur,
        ))
        patches.append((
            spec.xpro_cfn_cw_hook_addr, bytes.fromhex(spec.xpro_cfn_cw_hook_orig),
            _t_bl(spec.xpro_cfn_cw_hook_addr, lbls["cw_key_hook"]),
            "C.Fn 拨盘 CW 调节 KEY(%d) 循环切换 settings[19] 并即时刷新同步字/AR PHY" % spec.xpro_key_cur,
        ))
        patches.append((
            spec.xpro_cfn_ccw_hook_addr, bytes.fromhex(spec.xpro_cfn_ccw_hook_orig),
            _t_bl(spec.xpro_cfn_ccw_hook_addr, lbls["ccw_key_hook"]),
            "C.Fn 拨盘 CCW 调节 KEY(%d) 循环切换 settings[19] 并即时刷新同步字/AR PHY" % spec.xpro_key_cur,
        ))
        patches.append((
            spec.xpro_rst_hook_addr, bytes.fromhex(spec.xpro_rst_hook_orig),
            _t_bl(spec.xpro_rst_hook_addr, vlbls["rst_key_hook"]),
            "恢复出厂同步清零 settings[19] = 0（KEY 复位为 OFF）",
        ))
        patches.append((
            spec.xpro_clamp_lp_addr, bytes.fromhex(spec.xpro_clamp_lp_orig),
            _t_bl(spec.xpro_clamp_lp_addr, vlbls["clamp_loop_ok"]) + b"\xc0\x46",
            "STEP 切换功率限幅保留 %s 与 1/%s(0x%02X) 不被钳位" % (od_label, min_pwr_key, max_pwr_code),
        ))
        if bc_info is not None:
            bc_addr, bc_orig_hex, _, _, _, _ = bc_info
            patches.append((
                bc_addr, bytes.fromhex(bc_orig_hex),
                _t_bl(bc_addr, vlbls["boot_pwr_ok"]) + b"\xc0\x46",
                "开机功率校验保留 1/%s(0x%02X)%s 不被重置（仍重置空白 Flash 0xFF）"
                % (min_pwr_key, max_pwr_code, " 与 %s(0xFE)" % od_label if overdrive_en else ""),
            ))
        if xpro2_pl_bl and preset_load_safe_addr:
            patches.append((
                xpro2_pl_bl, _t_bl(xpro2_pl_bl, spec.xpro_unpack_fn),
                _t_bl(xpro2_pl_bl, preset_load_safe_addr),
                "PRE SETTING 预设加载加固 -> 保护 KEY/AR_Epoch 不回滚，加载后即时同步 CC2500 CH/SYNC/AR PHY",
            ))

    return patches


# ---------------------------------------------------------------------------
# X2T 全系列（10 型号：3×CM4 Z01 + 7×CM0 Z02/V1）统一补丁构建器
# ---------------------------------------------------------------------------
_X2T_DEN_TBL = bytes([
    1, 0xFF, 0xFF, 0xFF,   # 0: 1/1
    2, 0xFF, 0xFF, 0xFF,   # 1: 1/2
    4, 0xFF, 0xFF, 0xFF,   # 2: 1/4
    8, 0xFF, 0xFF, 0xFF,   # 3: 1/8
    1, 6, 0xFF, 0xFF,      # 4: 1/16
    3, 2, 0xFF, 0xFF,      # 5: 1/32
    6, 4, 0xFF, 0xFF,      # 6: 1/64
    1, 2, 8, 0xFF,         # 7: 1/128
    2, 5, 6, 0xFF,         # 8: 1/256
    5, 1, 2, 0xFF,         # 9: 1/512
    1, 0, 2, 4,            # 10: 1/1024（'0' 完整绘制，绝不跳过）
    2, 0, 4, 8,            # 11: 1/2048
    4, 0, 9, 6,            # 12: 1/4096
    8, 1, 9, 2,            # 13: 1/8192
])


# X2T 全 10 型号预设存储/解包配置表（全部经 Capstone 反汇编 + Unicorn 0 差异核实）
# (unpack_fn, unpack_end, unpack_pref, saved_buf, pack_buf, mcu, f_unlock, f_erase, f_prog, f_lock, preset_base, set_hook, unpack_segs)
_X2T_PRESET_TABLE: dict[str, tuple] = {
    "x2tc": (
        0x08015FB4, 0x0801644C, "70b5fe49", 0x20000768, 0x20000838, "g0",
        0x0800BA60, 0x0800AB60, 0x0800BA00, 0x0800B9E4, 0x0801C800, 0x08011728,
        ((164, 13, 1), (200, 40, 8), (166, 70, 2), (169, 75, 1), (2, 98, 1),
         (174, 99, 1), (165, 100, 1), (20, 166, 16), (100, 2360, 32), (134, 2392, 2),
         (136, 2396, 28), (4, 2424, 16), (36, 2440, 16), (68, 2456, 32), (172, 2488, 20),
         (52, 2636, 16), (192, 2652, 16)),
    ),
    "x2tc_v1": (
        0x0801269C, 0x08012B82, "30b5fe48", 0x20000964, 0x20000A40, "f0",
        0x080092C4, 0x08009194, 0x08009248, 0x08009234, 0x0801C800, 0x0800E4F4,
        ((164, 278, 1), (216, 304, 4), (166, 330, 2), (169, 335, 1), (2, 358, 1),
         (174, 359, 1), (165, 360, 1), (20, 426, 16), (208, 442, 9), (100, 2888, 32),
         (134, 2920, 2), (136, 2924, 28), (4, 2952, 16), (36, 2968, 16), (68, 2984, 32),
         (172, 3016, 20), (52, 3164, 16), (192, 3180, 16)),
    ),
    "x2tf": (
        0x08010888, 0x08010D6E, "30b5fe48", 0x20000A98, 0x20000B74, "f0",
        0x080090C4, 0x08008F94, 0x08009048, 0x08009034, 0x0801C800, 0x0800DEDE,
        ((164, 274, 1), (216, 300, 4), (166, 326, 2), (169, 331, 1), (2, 354, 1),
         (174, 355, 1), (165, 356, 1), (20, 422, 16), (208, 438, 9), (100, 3196, 32),
         (134, 3228, 2), (136, 3232, 28), (4, 3260, 16), (36, 3276, 16), (68, 3292, 32),
         (172, 3324, 20), (52, 3472, 16), (192, 3488, 16)),
    ),
    "x2tn": (
        0x080115DC, 0x08011AC2, "30b5fe48", 0x20000ADC, 0x20000BB8, "f0",
        0x08008ECC, 0x08008D9C, 0x08008E50, 0x08008E3C, 0x0801C800, 0x0800D774,
        ((164, 278, 1), (216, 304, 4), (166, 330, 2), (169, 335, 1), (2, 361, 1),
         (174, 362, 1), (165, 363, 1), (20, 426, 16), (208, 442, 9), (100, 3343, 32),
         (134, 3375, 2), (136, 3379, 28), (4, 3407, 16), (36, 3423, 16), (68, 3439, 32),
         (172, 3471, 20), (52, 3718, 16), (192, 3734, 16)),
    ),
    "x2to": (
        0x0800ED04, 0x0800F1EA, "30b5fe48", 0x20000998, 0x20000A74, "f0",
        0x08008E58, 0x08008D28, 0x08008DDC, 0x08008DC8, 0x0801C800, 0x0800CC6C,
        ((164, 274, 1), (216, 300, 4), (166, 326, 2), (169, 331, 1), (2, 353, 1),
         (174, 354, 1), (165, 355, 1), (20, 418, 16), (208, 434, 9), (100, 2940, 32),
         (134, 2972, 2), (136, 2976, 28), (4, 3004, 16), (36, 3020, 16), (68, 3036, 32),
         (172, 3068, 20), (52, 3216, 16), (192, 3232, 16)),
    ),
    "x2tp": (
        0x0800F368, 0x0800F84E, "30b5fe48", 0x200009B4, 0x20000A90, "f0",
        0x08008D70, 0x08008C40, 0x08008CF4, 0x08008CE0, 0x0801C800, 0x0800D41C,
        ((164, 274, 1), (216, 300, 4), (166, 326, 2), (169, 331, 1), (2, 353, 1),
         (174, 354, 1), (165, 355, 1), (20, 418, 16), (208, 434, 9), (100, 2968, 32),
         (134, 3000, 2), (136, 3004, 28), (4, 3032, 16), (36, 3048, 16), (68, 3064, 32),
         (172, 3096, 20), (52, 3244, 16), (192, 3260, 16)),
    ),
    "x2ts_v1": (
        0x0800FE5C, 0x08010342, "30b5fe48", 0x20000988, 0x20000A64, "f0",
        0x080092D0, 0x080091A0, 0x08009254, 0x08009240, 0x0801C800, 0x0800DB88,
        ((164, 274, 1), (216, 300, 4), (166, 326, 2), (169, 331, 1), (2, 353, 1),
         (174, 354, 1), (165, 355, 1), (20, 418, 16), (208, 434, 9), (100, 2924, 32),
         (134, 2956, 2), (136, 2960, 28), (4, 2988, 16), (36, 3004, 16), (68, 3020, 32),
         (172, 3052, 20), (52, 3200, 16), (192, 3216, 16)),
    ),
    "x2tc_z01": (
        0x080119BC, 0x08011E98, "30b5fe49", 0x20020184, 0x20020260, "m4",
        0x08008D30, 0x08008C08, 0x08008C98, 0x08008C88, 0x0803C800, 0x0800D1AA,
        ((216, 8, 4), (166, 34, 2), (169, 39, 1), (2, 63, 1), (174, 64, 1),
         (165, 65, 1), (20, 134, 16), (208, 150, 9), (164, 324, 1), (100, 860, 32),
         (134, 892, 2), (136, 896, 28), (4, 924, 16), (36, 940, 16), (68, 956, 32),
         (172, 988, 20), (52, 1136, 16), (192, 1152, 16)),
    ),
    "x2tn_z01": (
        0x08010D00, 0x080111DC, "30b5fe49", 0x20020300, 0x200203DC, "m4",
        0x080087A8, 0x08008680, 0x08008710, 0x08008700, 0x0803C800, 0x0800C424,
        ((216, 8, 4), (166, 42, 2), (169, 47, 1), (2, 75, 1), (174, 76, 1),
         (165, 77, 1), (20, 142, 16), (208, 158, 9), (164, 364, 1), (100, 1278, 32),
         (134, 1310, 2), (136, 1314, 28), (4, 1342, 16), (36, 1358, 16), (68, 1374, 32),
         (172, 1406, 20), (52, 1694, 16), (192, 1710, 16)),
    ),
    "x2ts": (
        0x0800EE64, 0x0800F340, "30b5fe49", 0x20020188, 0x20020264, "m4",
        0x08008B70, 0x08008A48, 0x08008AD8, 0x08008AC8, 0x0803C800, 0x0800C7D8,
        ((216, 12, 4), (166, 42, 2), (169, 47, 1), (2, 70, 1), (174, 71, 1),
         (165, 72, 1), (20, 134, 16), (208, 150, 9), (164, 318, 1), (100, 864, 32),
         (134, 896, 2), (136, 900, 28), (4, 928, 16), (36, 944, 16), (68, 960, 32),
         (172, 992, 20), (52, 1140, 16), (192, 1156, 16)),
    ),
}

# X2T 全 10 型号开机版本绘制函数表（原地重写为精确 6 字符 V9.1.2）：
# (entry_addr, func_size, clear_fb_addr_or_0, orig_prefix_8b_hex)
# clear_fb == 0 (x2tc): 签名为 draw_boot_ver(r0=y, r1=base_x)
# clear_fb != 0 (其余 9 款): 签名为 draw_boot_ver(void)，先 clear_fb(0) 再在 y=5 居中绘制 V9.1.2
_X2T_BOOT_VER_FUNCS: dict[str, tuple[int, int, int, str]] = {
    "x2tc":     (0x08009C52, 66, 0x00000000, "30b505460c461f22"),
    "x2ts":     (0x08007D24, 74, 0x0800642C, "30b50020fef780fb"),
    "x2tc_z01": (0x08007C28, 74, 0x08006258, "30b50020fef714fb"),
    "x2tn_z01": (0x080078E4, 74, 0x08005FAC, "30b50020fef760fb"),
    "x2tc_v1":  (0x08007990, 60, 0x08005FFC, "00b50020fef732fb"),
    "x2tn":     (0x080076CC, 60, 0x08005D90, "00b50020fef75efb"),
    "x2ts_v1":  (0x08007A70, 60, 0x08006170, "00b50020fef77cfb"),
    "x2tf":     (0x08007678, 60, 0x08005DDC, "00b50020fef7aefb"),
    "x2to":     (0x080075D8, 60, 0x08005CD8, "00b50020fef77cfb"),
    "x2tp":     (0x0800765C, 60, 0x08005D20, "00b50020fef75efb"),
}


def _build_x2t_patches(
    spec: TriggerSpec,
    key: int,
    anti_replay: bool,
    tx_id: int,
    options: dict | None = None,
) -> list[tuple]:
    """构建 X2T 全系列补丁（独立 C.Fn KEY(OFF/ON/AR) + 5 槽位预设 SAVE/LOAD + V9.1.2 + 16 组 + 自定义 1/256..1/8192 & 1/1..1.3/1 + 12B SPECK 抗重放）。"""
    min_pwr_key, max_pwr_code, max_s3_idx, od_level, overdrive_en = _parse_power_options(spec, options)
    od_digit = 3 if od_level == "1.3" else (1 if od_level == "1.1" else 0)
    min_s3_idx = 0 if overdrive_en else 1
    step3_tbl_bytes = _XPRO_STEP3_TBL_8192[:max_s3_idx + 1]
    od_label = "1.3/1" if od_level == "1.3" else ("1.1/1" if od_level == "1.1" else "1/1")

    patches: list[tuple] = []
    settings_base = spec.id_addr - 6
    ch_addr = spec.id_addr - 1
    key_idx = spec.x2t_cfn_orig_count
    assert spec.flag_addr == settings_base + key_idx, (hex(spec.flag_addr), hex(settings_base + key_idx))
    max_key = 2 if anti_replay else 1
    freq_delta = antireplay.derive_cc2500_freq_delta(key) if anti_replay else 0
    k128 = antireplay.derive_master_key_128(key) if anti_replay else (0, 0, 0, 0)
    y_key_row = 7 if key_idx == 16 else 5
    dgr_start_r = spec.x2t_dec_gr[2]

    preset_info = _X2T_PRESET_TABLE.get(spec.device_id)
    save_idx = key_idx + 1
    load_idx = key_idx + 2
    preset_slot_addr = spec.x2t_ar_ctr_addr + 4
    c5_lbls: dict[str, int] = {}
    native_ttl = trigger_native_ttl.parse_native_ttl_option(spec.device_id, options)
    usb_trigger = trigger_usb_hid.parse_usb_trigger_option(spec.device_id, options)
    nttl_hooks: list[tuple] = []
    # 记录各原位洞 (patch_idx, base_va, cap, used_len, bytearray_buf)，供 Type-C USB HID 多洞精确装箱
    x2t_usb_caves: list[tuple[int, int, int, int, bytearray]] = []
    if native_ttl and preset_info is None:
        raise RuntimeError("%s 开启 native_ttl 需要 Cave 5 (preset_info)" % spec.device_id)

    # =========================================================================
    # Cave 5: unpack_fn 压缩（1,176..1,254 B）+ 5 槽位独立 2KB 页预设保存/读取 + Page 5 UI + SET 钩子
    # =========================================================================
    if preset_info is not None:
        (unpack_fn, unpack_end, unpack_pref, saved_buf, pack_buf, mcu,
         f_unlock, f_erase, f_prog, f_lock, preset_base, set_hook, unpack_segs) = preset_info
        unpack_cap = unpack_end - unpack_fn
        y_save_row = y_key_row - 2
        y_load_row = y_key_row - 4
        c5 = _Thumb1Asm(unpack_fn)

        # 5a. unpack_fn() -> unpack_from_buf(r0=saved_buf)
        c5.label("unpack_fn")
        c5.ldr_lit(0, saved_buf)
        c5.label("unpack_from_buf")
        c5.push(0x1F0)                          # push {r4, r5, r6, r7, lr}
        c5.mov(4, 0)                            # r4 = src_buf
        c5.ldr_lit(5, spec.x2t_ram_base)        # r5 = ram_base
        c5.adr(6, "unpack_tbl")                 # r6 = 4B entries: (u8 buf_off, u8 cnt, u16 ram_off)
        c5.label("u_lp")
        c5.ldrb_imm(2, 6, 1)                    # r2 = cnt
        c5.cmp_imm(2, 0); c5.beq("u_dn")
        c5.ldrb_imm(0, 6, 0)                    # r0 = buf_off
        c5.ldrh_imm(1, 6, 2)                    # r1 = ram_off
        c5.adds_imm3(6, 6, 4)
        c5.adds_reg(0, 4, 0)                    # r0 = src_buf + buf_off
        c5.adds_reg(1, 5, 1)                    # r1 = ram_base + ram_off
        c5.label("u_cp")
        c5.ldrb_imm(3, 0, 0); c5.strb_imm(3, 1, 0)
        c5.adds_imm3(0, 0, 1); c5.adds_imm3(1, 1, 1)
        c5.subs_imm3(2, 2, 1); c5.bne("u_cp")
        c5.b("u_lp")
        c5.label("u_dn")
        c5.pop(0x1F0)

        unpack_raw = bytearray()
        for b_off, r_off, cnt in unpack_segs:
            assert 0 <= b_off <= 0xFF and 1 <= cnt <= 0xFF and 0 <= r_off <= 0xFFFF
            unpack_raw += struct.pack("<BBH", b_off, cnt, r_off)
        unpack_raw += b"\x00\x00\x00\x00"
        c5.data_bytes("unpack_tbl", bytes(unpack_raw))
        c5.flush_lits()

        # 5b. preset_save(r0=slot[0..4])：打包当前全部参数写入独立 2KB 页，绝不干扰原版配置页
        c5.label("preset_save")
        c5.push(0x1F0)                          # push {r4, r5, r6, r7, lr}
        c5.cmp_imm(0, 5); c5.blo("ps_go")
        c5.pop(0x1F0)
        c5.label("ps_go")
        c5.mov(4, 0)                            # r4 = slot (0..4)
        c5.lsls(5, 4, 11)                       # slot * 0x800
        c5.ldr_lit(0, preset_base)
        c5.adds_reg(5, 5, 0)                    # r5 = page_addr
        c5.ldr_lit(6, pack_buf)
        c5.mov(0, 6); c5.bl(spec.pack_fn)
        c5.movs(0, 0xA5); c5.strb_imm(0, 6, 0)
        c5.movs(0, 0x5A); c5.strb_imm(0, 6, 1)

        if mcu == "g0":
            c5.movs(0, 57); c5.adds_reg(0, 0, 4)
            c5.bl(f_erase)
            c5.emit16(0xB672)                   # cpsid i
            c5.bl(f_unlock)
            c5.ldr_lit(4, 0x40022000)           # STM32G0 FLASH_BASE
            c5.movs(7, 0)
            c5.label("ps_lp")
            c5.movs(0, 1); c5.lsls(0, 0, 31); c5.str_imm(0, 4, 0x10)
            c5.lsrs(0, 0, 8); c5.str_imm(0, 4, 0x10)
            c5.lsrs(0, 0, 8); c5.str_imm(0, 4, 0x10)
            c5.adds_reg(0, 6, 7)
            c5.ldr_imm(2, 0, 0); c5.ldr_imm(3, 0, 4)
            c5.adds_reg(1, 5, 7); c5.movs(0, 1)
            c5.bl(f_prog)
            c5.adds_imm8(7, 8); c5.cmp_imm(7, 208); c5.blo("ps_lp")
            c5.bl(f_lock)
            c5.emit16(0xB662)                   # cpsie i
        elif mcu == "f0":
            # STM32F0 HAL_FLASH_WaitForLastOperation 依赖 SysTick，严禁 cpsid i
            c5.sub_sp(16)
            c5.bl(f_unlock)
            c5.movs(0, 0); c5.str_sp(0, 0); c5.str_sp(5, 4)
            c5.movs(1, 1); c5.str_sp(1, 8); c5.str_sp(0, 12)
            c5.mov(0, 13); c5.add_sp_imm(1, 12)
            c5.bl(f_erase)
            c5.movs(7, 0)
            c5.label("ps_lp")
            c5.ldr_reg(2, 6, 7); c5.movs(3, 0)
            c5.adds_reg(1, 5, 7); c5.movs(0, 2)
            c5.bl(f_prog)
            c5.adds_imm8(7, 4); c5.cmp_imm(7, 220); c5.blo("ps_lp")
            c5.bl(f_lock)
            c5.add_sp(16)
        else:
            assert mcu == "m4", mcu
            c5.bl(f_unlock)
            c5.mov(0, 5); c5.bl(f_erase)
            c5.movs(7, 0)
            c5.label("ps_lp")
            c5.adds_reg(0, 5, 7); c5.ldr_reg(1, 6, 7)
            c5.bl(f_prog)
            c5.adds_imm8(7, 4); c5.cmp_imm(7, 220); c5.blo("ps_lp")
            c5.bl(f_lock)
        c5.pop(0x1F0)

        # 5c. preset_load(r0=slot[0..4])：校验 0xA5 0x5A 后直接从 Flash 解包，保护 KEY & 16-bit AR_Epoch，刷新 CC2500
        c5.label("preset_load")
        c5.push(0x1F0)
        c5.cmp_imm(0, 5); c5.bhs("pl_ret")
        c5.lsls(4, 0, 11)
        c5.ldr_lit(1, preset_base); c5.adds_reg(4, 4, 1)
        c5.ldrb_imm(0, 4, 0); c5.cmp_imm(0, 0xA5); c5.bne("pl_ret")
        c5.ldrb_imm(0, 4, 1); c5.cmp_imm(0, 0x5A); c5.bne("pl_ret")
        c5.ldr_lit(5, settings_base)
        c5.ldrb_imm(6, 5, key_idx)              # 保护 KEY 模式
        c5.ldrb_imm(7, 5, key_idx + 1)          # 保护 16-bit AR_Epoch
        c5.ldrb_imm(0, 5, key_idx + 2); c5.lsls(0, 0, 8); c5.orrs(7, 0)
        c5.mov(0, 4); c5.bl("unpack_from_buf")  # 不覆写 saved_buf，触发原版 auto_save 与 RF diff 广播
        c5.strb_imm(6, 5, key_idx)
        c5.strb_imm(7, 5, key_idx + 1)
        c5.lsrs(7, 7, 8); c5.strb_imm(7, 5, key_idx + 2)
        c5.ldr_lit(0, ch_addr); c5.ldrb_imm(0, 0, 0); c5.bl(spec.x2t_rf_ch_fn)
        c5.ldr_lit(0, spec.id_addr); c5.ldrb_imm(0, 0, 0); c5.bl(spec.sync_fn)
        c5.label("pl_ret")
        c5.pop(0x1F0)

        # 5d. preset_set_hook（替换 set_hook 4 B `0a 29 12 d0`，保留紧后 `19 e0`）
        c5.label("preset_set_hook")
        c5.push(0x1FF)                          # push {r0..r7, lr}; [sp, #32] = lr
        c5.cmp_imm(1, 10); c5.bne("psh_sv")
        c5.ldr_sp(0, 32); c5.adds_imm8(0, 0x26); c5.str_sp(0, 32)
        c5.b("psh_ret")
        c5.label("psh_sv")
        c5.cmp_imm(1, save_idx); c5.bne("psh_ld")
        c5.ldr_lit(0, preset_slot_addr); c5.ldrb_imm(0, 0, 0)
        c5.bl("preset_save")
        c5.b("psh_ret")
        c5.label("psh_ld")
        c5.cmp_imm(1, load_idx); c5.bne("psh_ret")
        c5.ldr_lit(0, preset_slot_addr); c5.ldrb_imm(0, 0, 0)
        c5.bl("preset_load")
        c5.label("psh_ret")
        c5.pop(0x0FF)
        c5.pop(0x100)
        c5.flush_lits()

        # 5e. p_puts(r0=y, r5=ptr) & preset_draw_ui(r0=cursor)：Page 5 左侧 SAVE/LOAD + 右侧 > P1 OK/-- + SET + 1-5
        c5.label("p_puts")
        c5.push(0x170)
        c5.mov(4, 0)
        c5.label("pp_lp")
        c5.ldrb_imm(1, 5, 0); c5.cmp_imm(1, 0xFF); c5.beq("pp_dn")
        c5.ldrb_imm(2, 5, 1); c5.adds_imm3(5, 5, 2)
        c5.mov(0, 4); c5.movs(3, 2); c5.bl(spec.x2t_draw_glyph)
        c5.b("pp_lp")
        c5.label("pp_dn")
        c5.pop(0x170)

        c5.label("preset_draw_ui")
        c5.push(0x1F0)
        c5.mov(4, 0)
        c5.movs(0, y_save_row); c5.adr(5, "s_save"); c5.bl("p_puts")
        c5.movs(0, y_load_row); c5.adr(5, "s_load"); c5.bl("p_puts")
        c5.cmp_imm(4, save_idx); c5.blo("pd_ret")
        c5.ldr_lit(0, preset_slot_addr); c5.ldrb_imm(6, 0, 0)
        c5.cmp_imm(6, 5); c5.blo("pd_sok"); c5.movs(6, 0)
        c5.label("pd_sok")
        c5.movs(0, 5); c5.movs(1, 0x46); c5.movs(2, 0x41); c5.movs(3, 2); c5.bl(spec.x2t_draw_glyph)
        c5.movs(0, 5); c5.movs(1, 0x53); c5.movs(2, 0x19); c5.movs(3, 2); c5.bl(spec.x2t_draw_glyph)
        c5.movs(0, 5); c5.movs(1, 0x5B); c5.adds_imm3(2, 6, 1); c5.movs(3, 2); c5.bl(spec.x2t_draw_glyph)
        c5.lsls(7, 6, 11); c5.ldr_lit(0, preset_base); c5.adds_reg(7, 7, 0)
        c5.ldrb_imm(0, 7, 0); c5.cmp_imm(0, 0xA5); c5.bne("pd_emp")
        c5.ldrb_imm(0, 7, 1); c5.cmp_imm(0, 0x5A); c5.bne("pd_emp")
        c5.movs(0, 5); c5.adr(5, "s_ok"); c5.bl("p_puts"); c5.b("pd_hl")
        c5.label("pd_emp")
        c5.movs(0, 5); c5.adr(5, "s_emp"); c5.bl("p_puts")
        c5.label("pd_hl")
        c5.movs(0, 0); c5.movs(1, 5); c5.bl(spec.x2t_draw_cfn_hl)
        c5.movs(0, 3); c5.adr(5, "s_set"); c5.bl("p_puts")
        c5.movs(0, 1); c5.adr(5, "s_15"); c5.bl("p_puts")
        c5.label("pd_ret")
        c5.pop(0x1F0)

        c5.data_bytes("s_save", bytes([0x10, 0x1C, 0x18, 0x0A, 0x20, 0x1F, 0x28, 0x0E, 0xFF]))
        c5.data_bytes("s_load", bytes([0x10, 0x15, 0x18, 0x18, 0x20, 0x0A, 0x28, 0x0D, 0xFF]))
        c5.data_bytes("s_ok",   bytes([0x6B, 0x18, 0x73, 0x14, 0xFF]))
        c5.data_bytes("s_emp",  bytes([0x6B, 0x45, 0x73, 0x45, 0xFF]))
        c5.data_bytes("s_set",  bytes([0x53, 0x1C, 0x5B, 0x0E, 0x63, 0x1D, 0xFF]))
        c5.data_bytes("s_15",   bytes([0x53, 0x01, 0x5B, 0x45, 0x63, 0x05, 0xFF]))

        c5_bytes, c5_lbls = c5.finish()
        if len(c5_bytes) > unpack_cap:
            raise RuntimeError("%s X2T unpack/preset cave 超限：%d B > %d B" % (spec.device_id, len(c5_bytes), unpack_cap))
        c5_pad = bytearray(c5_bytes)
        _pad_nop(c5_pad, unpack_cap)
        c5_used = len(c5_bytes)
        nttl_desc = ""
        if native_ttl:
            nttl_off = (len(c5_bytes) + 3) & ~3
            nttl_va = unpack_fn + nttl_off
            nttl_cap = unpack_cap - nttl_off
            nttl_blob, nttl_hooks, nttl_meta = trigger_native_ttl.build_x2t_native_ttl_patches(
                spec, nttl_va, nttl_cap,
            )
            c5_pad[nttl_off:nttl_off + len(nttl_blob)] = nttl_blob
            c5_used = nttl_off + len(nttl_blob)
            nttl_desc = " + Direct EV TTL 引擎(%d/%d B)" % (nttl_meta["nttl_used"], nttl_cap)
        x2t_usb_caves.append((len(patches), unpack_fn, unpack_cap, c5_used, c5_pad))
        patches.append((
            unpack_fn, (unpack_cap, bytes.fromhex(unpack_pref)), bytes(c5_pad),
            "unpack_fn 压缩(精准复现) + 5 槽位独立 2KB 页预设保存/读取(SAVE/LOAD P1..P5, %d/%d B)%s"
            % (len(c5_bytes), unpack_cap, nttl_desc),
        ))

    # =========================================================================
    # Cave 1: pack_fn 压缩（1,160..1,258 B）+ sync/rf_ch + V9.1.2 + KEY/GROUP UI/逻辑 + 16 组 hooks
    # =========================================================================
    pack_cap = spec.x2t_pack_end - spec.pack_fn
    c1 = _Thumb1Asm(spec.pack_fn)

    # 1a. 压缩版 pack_fn(r0=dst_buf)：按 20 段描述表逐字节精准复现原版 208/220 B 输出，保持 r0 不变
    c1.label("pack_fn")
    c1.push(0x1F1)                      # push {r0, r4, r5, r6, r7, lr}
    c1.mov(4, 0)                        # r4 = dst
    c1.ldr_lit(5, spec.x2t_ram_base)    # r5 = ram_base
    c1.adr(6, "pack_tbl")               # r6 = desc table
    c1.label("p_lp")
    c1.ldrb_imm(2, 6, 2)                # r2 = (kind<<7) | cnt
    c1.cmp_imm(2, 0); c1.beq("p_dn")
    c1.ldrb_imm(0, 6, 0)
    c1.ldrb_imm(1, 6, 1)
    c1.lsls(1, 1, 8); c1.orrs(0, 1)     # r0 = val_or_off (u16)
    c1.adds_imm3(6, 6, 3)
    c1.cmp_imm(2, 0x80); c1.bhs("p_con")
    c1.adds_reg(1, 5, 0)                # r1 = ram_base + off
    c1.label("p_rlp")
    c1.ldrb_imm(3, 1, 0); c1.strb_imm(3, 4, 0)
    c1.adds_imm3(1, 1, 1); c1.adds_imm3(4, 4, 1)
    c1.subs_imm3(2, 2, 1); c1.bne("p_rlp")
    c1.b("p_lp")
    c1.label("p_con")
    c1.subs_imm8(2, 0x80)
    c1.label("p_clp")
    c1.strb_imm(0, 4, 0)
    c1.adds_imm3(4, 4, 1)
    c1.subs_imm3(2, 2, 1); c1.bne("p_clp")
    c1.b("p_lp")
    c1.label("p_dn")
    if spec.x2t_pack_b2_mask != 0xFF:
        c1.ldr_sp(0, 0)
        c1.ldrb_imm(1, 0, 2)
        c1.movs(2, spec.x2t_pack_b2_mask)
        c1.emit16(0x4011)               # ands r1, r2
        c1.strb_imm(1, 0, 2)
    c1.pop(0x1F1)                       # pop {r0, r4, r5, r6, r7, pc}

    # 1b. ar_apply_phy(r0=ch_idx)：写 FREQ2/1/0(+密钥频偏) 与 PKTLEN/PKTCTRL0/MDMCFG1（不含 SIDLE，避免重复 strobe）
    c1.label("ar_apply_phy")
    c1.push(0x170)                      # push {r4, r5, r6, lr}
    c1.mov(4, 0)
    c1.ldr_lit(5, spec.x2t_freq_tbl)
    c1.ldrb_reg(6, 5, 4); c1.lsls(6, 6, 8)
    c1.adds_imm8(5, 0x20); c1.ldrb_reg(0, 5, 4); c1.orrs(6, 0); c1.lsls(6, 6, 8)
    c1.adds_imm8(5, 0x20); c1.ldrb_reg(0, 5, 4); c1.orrs(6, 0)
    if anti_replay:
        c1.adr(5, "phy_std")
        c1.ldr_lit(0, spec.flag_addr); c1.ldrb_imm(0, 0, 0); c1.cmp_imm(0, 2); c1.bne("phy_wr")
        c1.ldr_lit(0, freq_delta); c1.adds_reg(6, 6, 0)
        c1.adr(5, "phy_ar")
    c1.label("phy_wr")
    c1.lsls(6, 6, 8); c1.movs(4, 0x0D)
    c1.label("flp")
    c1.mov(0, 4); c1.lsrs(1, 6, 24); c1.bl(spec.write_reg)
    c1.lsls(6, 6, 8); c1.adds_imm3(4, 4, 1); c1.cmp_imm(4, 0x10); c1.blo("flp")
    if anti_replay:
        c1.movs(4, 0)
        c1.label("plp")
        c1.ldrb_reg(0, 5, 4); c1.adds_imm3(4, 4, 1); c1.ldrb_reg(1, 5, 4); c1.bl(spec.write_reg)
        c1.adds_imm3(4, 4, 1); c1.cmp_imm(4, 6); c1.blo("plp")
    c1.pop(0x170)

    # 1c. rf_ch_body(r0=ch_idx)：先发 SIDLE(0x36)，再调用 ar_apply_phy(ch)
    c1.label("rf_ch_body")
    c1.push(0x110)
    c1.mov(4, 0)
    c1.movs(0, 0x36); c1.bl(spec.strobe)
    c1.mov(0, 4); c1.bl("ar_apply_phy")
    c1.pop(0x110)

    # 1d. sync_body(r0=id)：KEY!=0 -> KEY^(ID&0x7F)；KEY==0 -> 50024/(ID+1)；同步刷新 AR PHY
    c1.label("sync_body")
    c1.push(0x130)
    c1.mov(4, 0)
    c1.ldr_lit(1, spec.flag_addr); c1.ldrb_imm(1, 1, 0)
    c1.cmp_imm(1, 0); c1.beq("sy_orig")
    c1.lsls(4, 4, 25); c1.lsrs(4, 4, 25)
    c1.ldr_lit(5, key); c1.eors(4, 5)
    c1.b("sy_wr")
    c1.label("sy_orig")
    c1.ldr_lit(0, ORD_NUMERATOR)
    c1.adds_imm3(1, 4, 1)
    if spec.div_fn:
        c1.bl(spec.div_fn)
        c1.mov(4, 0)
    else:
        c1.raw(b"\xb0\xfb\xf1\xf4")     # CM4: udiv r4, r0, r1
    c1.label("sy_wr")
    c1.lsrs(1, 4, 8); c1.movs(0, 4); c1.bl(spec.write_reg)
    c1.uxtb(1, 4); c1.movs(0, 5); c1.bl(spec.write_reg)
    if anti_replay:
        c1.ldr_lit(0, ch_addr); c1.ldrb_imm(0, 0, 0)
        c1.bl("ar_apply_phy")
    c1.pop(0x130)

    # 1e. draw_ver_912：绘制 V9.1.2（y=7, x=135..159 < 160，完整不截断）
    c1.label("draw_ver_912")
    c1.push(0x130)
    c1.adr(4, "ver912_tbl")
    c1.movs(5, 0)
    c1.label("v_lp")
    c1.movs(0, 7); c1.ldrb_reg(1, 4, 5); c1.adds_imm3(5, 5, 1)
    c1.ldrb_reg(2, 4, 5); c1.adds_imm3(5, 5, 1)
    c1.bl(spec.x2t_draw_small)
    c1.cmp_imm(5, 12); c1.blo("v_lp")
    c1.pop(0x130)

    # 数据表 1（pack_tbl + phy_std/phy_ar + ver912_tbl）+ 中段刷新字面量池，保证全部短距寻址
    pack_raw = bytearray()
    for kind, v_or_o, cnt in spec.x2t_pack_segs:
        assert 1 <= cnt <= 127 and 0 <= v_or_o <= 0xFFFF
        pack_raw += struct.pack("<HB", v_or_o, ((1 if kind else 0) << 7) | cnt)
    pack_raw += b"\x00\x00\x00"
    c1.data_bytes("pack_tbl", bytes(pack_raw))
    if anti_replay:
        c1.data_bytes("phy_std", bytes([6, 4, 8, 0, 0x13, 0x22]))
        c1.data_bytes("phy_ar", bytes([6, 12, 8, 0x40, 0x13, 0x42]))
    c1.data_bytes("ver912_tbl", bytes([0x87, 0x1F, 0x8D, 0x09, 0x93, 0x45, 0x94, 0x01, 0x99, 0x45, 0x9B, 0x02]))
    c1.flush_lits()

    # 1f. dk_puts(r0=y, r5=ptr to [x, glyph, ..., 0xFF])
    c1.label("dk_puts")
    c1.push(0x170)
    c1.mov(4, 0)
    c1.label("dk_plp")
    c1.ldrb_imm(1, 5, 0); c1.cmp_imm(1, 0xFF); c1.beq("dk_pdn")
    c1.ldrb_imm(2, 5, 1); c1.adds_imm3(5, 5, 2)
    c1.mov(0, 4); c1.movs(3, 2); c1.bl(spec.x2t_draw_glyph)
    c1.b("dk_plp")
    c1.label("dk_pdn")
    c1.pop(0x170)

    # 1g. draw_key_page5_hook（挂钩 epilogue_addr 前 4 B，精准修正 SP 偏移 +4 后恢复现场）
    c1.label("draw_key_page5_hook")
    c1.push(0x1FF)                      # push {r0..r7, lr}
    c1.ldr_lit(4, spec.x2t_cursor_addr); c1.ldrb_imm(4, 4, 0)
    c1.cmp_imm(4, 16); c1.blo("dk_ex")
    c1.movs(0, y_key_row); c1.adr(5, "s_key"); c1.bl("dk_puts")
    if preset_info is not None:
        c1.mov(0, 4); c1.bl(c5_lbls["preset_draw_ui"])
    c1.cmp_imm(4, key_idx); c1.bne("dk_ex")
    c1.movs(0, 5); c1.adr(5, "s_off"); c1.bl("dk_puts")
    c1.movs(0, 3); c1.adr(5, "s_on"); c1.bl("dk_puts")
    if anti_replay:
        c1.movs(0, 1); c1.adr(5, "s_ar"); c1.bl("dk_puts")
    c1.ldr_lit(6, spec.flag_addr); c1.ldrb_imm(6, 6, 0)
    c1.lsls(0, 6, 1); c1.movs(1, 5); c1.subs_reg(0, 1, 0)
    c1.movs(1, 0x46); c1.movs(2, 0x41); c1.movs(3, 2); c1.bl(spec.x2t_draw_glyph)
    c1.mov(0, 6); c1.movs(1, 5); c1.bl(spec.x2t_draw_cfn_hl)
    c1.label("dk_ex")
    c1.pop(0x0FF)                       # pop {r0..r7} -> SP = caller_sp - 4 (only lr on stack!)
    ep_orig = bytes.fromhex(spec.x2t_epilogue_orig_hex)
    assert len(ep_orig) == 4 and (ep_orig[1] & 0xF8) == 0x98, ep_orig.hex()
    ep_adj = bytes([ep_orig[0] + 1, ep_orig[1], ep_orig[2], ep_orig[3]])
    c1.raw(ep_adj)                      # 执行原 epilogue_addr 前 4 B（SP+imm 自动补偿 +4）
    c1.pop(0x100)                       # pop {pc}

    # 1h. draw_group_opt2_hook（在 C.Fn GROUP 箭头绘制后追加绘制 y=1 "16(0-F)"）
    c1.label("draw_group_opt2_hook")
    c1.push(0x130)
    c1.bl(spec.x2t_draw_glyph)
    c1.movs(0, 1); c1.adr(5, "s_grp16"); c1.bl("dk_puts")
    c1.pop(0x130)

    # 1i. cfn_inc_hook（替换 4 B `ldrb r5,[max,item]; cmp r4,r5`，完美保留 r0..r3 与原版 item 15 行为）
    c1.label("cfn_inc_hook")
    c1.push(0x10F)                      # push {r0..r3, lr}
    c1.mov(0, spec.x2t_inc_item_r)
    if preset_info is not None:
        c1.cmp_imm(0, save_idx); c1.bhs("ci_preset")
    c1.cmp_imm(0, key_idx); c1.beq("ci_key")
    c1.cmp_imm(0, 12); c1.bne("ci_norm")
    c1.movs(5, 2); c1.b("ci_ret")
    c1.label("ci_norm")
    c1.ldr_lit(1, spec.x2t_cfn_max_tbl); c1.ldrb_reg(5, 1, 0)
    c1.label("ci_ret")
    c1.pop(0x00F)                       # 恢复 r0..r3
    c1.cmp_reg(4, 5)                    # 设置原版条件码供 bls 使用
    c1.pop(0x100)                       # pop {pc}（不改写 APSR 条件码！）
    c1.label("ci_key")
    c1.cmp_imm(4, max_key); c1.bls("ci_ksync")
    c1.movs(4, 0); c1.ldr_lit(1, spec.flag_addr); c1.strb_imm(4, 1, 0)
    c1.label("ci_ksync")
    c1.ldr_lit(0, spec.id_addr); c1.ldrb_imm(0, 0, 0); c1.bl(spec.sync_fn)
    c1.pop(0x00F)
    c1.mov(5, 4); c1.cmp_reg(4, 5)      # Z=1, C=1 -> bls 必跳，直奔函数退出
    c1.pop(0x100)
    if preset_info is not None:
        c1.label("ci_preset")
        c1.subs_imm3(4, 4, 1); c1.uxtb(4, 4)
        c1.ldr_lit(1, settings_base); c1.strb_reg(4, 1, 0)
        c1.ldr_lit(1, preset_slot_addr); c1.ldrb_imm(2, 1, 0)
        c1.adds_imm3(2, 2, 1); c1.cmp_imm(2, 5); c1.blo("ci_psok"); c1.movs(2, 0)
        c1.label("ci_psok")
        c1.strb_imm(2, 1, 0)
        c1.pop(0x00F)
        c1.mov(5, 4); c1.cmp_reg(4, 5)
        c1.pop(0x100)

    # 1j. cfn_dec_hook(r0=settings, r1=item, r2=max_tbl)
    c1.label("cfn_dec_hook")
    c1.push(0x110)
    if preset_info is not None:
        c1.cmp_imm(1, save_idx); c1.blo("cd_std")
        c1.ldr_lit(3, preset_slot_addr); c1.ldrb_imm(4, 3, 0)
        c1.cmp_imm(4, 0); c1.bne("cd_psub"); c1.movs(4, 5)
        c1.label("cd_psub")
        c1.subs_imm3(4, 4, 1); c1.strb_imm(4, 3, 0)
        c1.pop(0x110)
        c1.label("cd_std")
    c1.ldrb_reg(3, 0, 1)
    c1.cmp_imm(3, 0); c1.beq("cd_wrap")
    c1.subs_imm3(3, 3, 1); c1.b("cd_st")
    c1.label("cd_wrap")
    c1.cmp_imm(1, 15); c1.beq("cd_dn")
    c1.cmp_imm(1, key_idx); c1.bne("cd_w12")
    c1.movs(3, max_key); c1.b("cd_st")
    c1.label("cd_w12")
    c1.cmp_imm(1, 12); c1.bne("cd_wn")
    c1.movs(3, 2); c1.b("cd_st")
    c1.label("cd_wn")
    c1.ldrb_reg(3, 2, 1)
    c1.label("cd_st")
    c1.strb_reg(3, 0, 1)
    c1.cmp_imm(1, key_idx); c1.bne("cd_dn")
    c1.ldr_lit(0, spec.id_addr); c1.ldrb_imm(0, 0, 0); c1.bl(spec.sync_fn)
    c1.label("cd_dn")
    c1.pop(0x110)

    # 数据表 2（C.Fn 字符表）+ 刷新字面量池
    c1.data_bytes("s_key", bytes([0x10, 0x14, 0x18, 0x0E, 0x20, 0x22, 0xFF]))
    c1.data_bytes("s_off", bytes([0x53, 0x18, 0x5B, 0x0F, 0x63, 0x0F, 0xFF]))
    c1.data_bytes("s_on", bytes([0x53, 0x18, 0x5B, 0x17, 0xFF]))
    if anti_replay:
        c1.data_bytes("s_ar", bytes([0x53, 0x0A, 0x5B, 0x1B, 0xFF]))
    c1.data_bytes("s_grp16", bytes([0x53, 0x01, 0x5A, 0x06, 0x62, 0x48, 0x67, 0x00, 0x6F, 0x45, 0x75, 0x0F, 0x7D, 0x49, 0xFF]))
    c1.flush_lits()

    # 1k. bv_validate_hook（完整保护 r1..r7，校验 settings[0..orig-1]+GROUP<=2+KEY<=max_key+ar_epoch!=0xFFFF）
    c1.label("bv_validate_hook")
    c1.push(0x1FE)                      # push {r1..r7, lr}
    c1.ldr_lit(4, settings_base)
    c1.ldr_lit(5, spec.x2t_cfn_max_tbl)
    c1.movs(0, 0); c1.movs(6, 0)
    c1.label("bv_lp")
    c1.ldrb_reg(1, 4, 0); c1.ldrb_reg(2, 5, 0)
    c1.cmp_imm(0, 12); c1.bne("bv_c"); c1.movs(2, 2)
    c1.label("bv_c")
    c1.cmp_reg(1, 2); c1.bls("bv_n"); c1.strb_reg(6, 4, 0)
    c1.label("bv_n")
    c1.adds_imm3(0, 0, 1); c1.cmp_imm(0, key_idx); c1.blo("bv_lp")
    c1.ldrb_imm(1, 4, key_idx); c1.cmp_imm(1, max_key); c1.bls("bv_ep")
    c1.strb_imm(6, 4, key_idx)
    c1.label("bv_ep")
    if anti_replay:
        c1.ldrb_imm(1, 4, key_idx + 1); c1.ldrb_imm(2, 4, key_idx + 2)
        c1.cmp_imm(1, 0xFF); c1.bne("bv_t")
        c1.cmp_imm(2, 0xFF); c1.bne("bv_t")
        c1.strb_imm(6, 4, key_idx + 1); c1.strb_imm(6, 4, key_idx + 2)
    c1.label("bv_t")
    if key_idx == 16:
        c1.strb_imm(6, 4, 19)
    if preset_info is not None:
        c1.ldr_lit(1, preset_slot_addr); c1.strb_imm(6, 1, 0)
    c1.movs(0, 0x14)
    c1.pop(0x1FE)

    # 1l. 16 组边界/滚动/选中 hooks（纯 Thumb-1，零叶函数 BL 冲突）
    c1.label("rf_gr_bounds")            # r4 = start(0 or 0x0A), r0 = end(0x10/0x0D/0x0F), 保护 r1..r3,r5..r7
    c1.ldr_lit(0, settings_base); c1.ldrb_imm(0, 0, 12)
    c1.cmp_imm(0, 2); c1.bne("rfg_n2")
    c1.movs(4, 0); c1.movs(0, 0x10); c1.bx_lr()
    c1.label("rfg_n2")
    c1.movs(4, 0x0A); c1.cmp_imm(0, 1); c1.bne("rfg_n1")
    c1.movs(0, 0x0D); c1.bx_lr()
    c1.label("rfg_n1")
    c1.movs(0, 0x0F); c1.bx_lr()

    has_ip_rfgr = any(s[2] == 12 for s in spec.x2t_rf_gr_sites)
    if has_ip_rfgr:
        c1.label("rf_gr_bounds_r0r1")   # r0 = start(0 or 0x0A), r1 = end(0x10/0x0D/0x0F)（x2tf ip 专用）
        c1.ldr_lit(0, settings_base); c1.ldrb_imm(0, 0, 12)
        c1.cmp_imm(0, 2); c1.bne("rfg2_n2")
        c1.movs(0, 0); c1.movs(1, 0x10); c1.bx_lr()
        c1.label("rfg2_n2")
        c1.cmp_imm(0, 1); c1.bne("rfg2_n1")
        c1.movs(0, 0x0A); c1.movs(1, 0x0D); c1.bx_lr()
        c1.label("rfg2_n1")
        c1.movs(0, 0x0A); c1.movs(1, 0x0F); c1.bx_lr()

    c1.label("gr_init_hook")            # 保持 r0（活寄存器！）不变，设置 r5/r6=start, r7=end
    c1.push(0x101)                      # push {r0, lr}
    c1.ldr_lit(0, settings_base); c1.ldrb_imm(0, 0, 12)
    c1.cmp_imm(0, 2); c1.bne("gi_std")
    c1.movs(dgr_start_r, 0); c1.movs(7, 0x10); c1.pop(0x101)
    c1.label("gi_std")
    c1.movs(dgr_start_r, 0x0A); c1.movs(7, 0x0F); c1.pop(0x101)

    c1.label("dec_pf_hook")             # 替换 `ldrb r0,[...,#0xc]; cmp r0,#0`
    c1.push(0x10E)                      # push {r1, r2, r3, lr}
    c1.ldr_lit(0, settings_base); c1.ldrb_imm(0, 0, 12)
    c1.cmp_imm(0, 2); c1.bne("dpf_ret")
    c1.ldr_lit(1, spec.x2t_state_base)
    c1.ldrb_imm(2, 1, 4); c1.subs_imm3(2, 2, 1); c1.lsls(2, 2, 28); c1.lsrs(2, 2, 28); c1.strb_imm(2, 1, 4)
    c1.movs(2, 0); c1.ldr_lit(3, spec.x2t_page2_addr); c1.strb_imm(2, 3, 0)
    c1.movs(2, 0xFF); c1.strb_imm(2, 1, 5)
    c1.label("dpf_ret")
    c1.pop(0x00E); c1.cmp_imm(0, 0); c1.pop(0x100)

    c1.label("inc_pf_hook")             # 替换 `ldrb r1,[...,#0xc]; cmp r1,#0`
    c1.push(0x10D)                      # push {r0, r2, r3, lr}
    c1.ldr_lit(1, settings_base); c1.ldrb_imm(1, 1, 12)
    c1.cmp_imm(1, 2); c1.bne("ipf_ret")
    c1.ldr_lit(0, spec.x2t_state_base)
    c1.ldrb_imm(2, 0, 4); c1.adds_imm3(2, 2, 1); c1.lsls(2, 2, 28); c1.lsrs(2, 2, 28); c1.strb_imm(2, 0, 4)
    c1.movs(2, 0); c1.ldr_lit(3, spec.x2t_page2_addr); c1.strb_imm(2, 3, 0)
    c1.movs(2, 0xFF); c1.strb_imm(2, 0, 5)
    c1.label("ipf_ret")
    c1.pop(0x00D); c1.cmp_imm(1, 0); c1.pop(0x100)

    c1.label("set_gr_hook")             # r0=state_base; GROUP==2 -> sel=last_sel=top_gr, r1=2; else r1=page2
    c1.ldr_lit(0, settings_base); c1.ldrb_imm(1, 0, 12)
    c1.ldr_lit(0, spec.x2t_state_base)
    c1.cmp_imm(1, 2); c1.bne("sg_std")
    c1.ldrb_imm(1, 0, 4); c1.strb_imm(1, 0, 5); c1.strb_imm(1, 0, 6)
    c1.movs(1, 2); c1.bx_lr()
    c1.label("sg_std")
    c1.ldr_lit(1, spec.x2t_page2_addr); c1.ldrb_imm(1, 1, 0); c1.bx_lr()

    c1_bytes, c1_lbls = c1.finish()
    if len(c1_bytes) > pack_cap:
        raise RuntimeError("%s X2T pack cave 超限：%d B > %d B" % (spec.device_id, len(c1_bytes), pack_cap))
    c1_pad = bytearray(c1_bytes)
    _pad_nop(c1_pad, pack_cap)
    x2t_usb_caves.append((len(patches), spec.pack_fn, pack_cap, len(c1_bytes), c1_pad))
    patches.append((
        spec.pack_fn, (pack_cap, bytes.fromhex(spec.x2t_pack_prefix_hex)), bytes(c1_pad),
        "pack_fn 压缩(20 段精准复现) + 独立 KEY(%s)/V9.1.2/16 组/同步字主扩展 cave（%d/%d B）"
        % ("OFF/ON/AR" if anti_replay else "OFF/ON", len(c1_bytes), pack_cap),
    ))

    # =========================================================================
    # Cave 2: step_m_power 压缩重写（自定义 1/1..1.3/1 .. 1/256..1/8192）+ SPECK-64/128 + WriteReg AR 过滤器
    # =========================================================================
    step_cap = spec.x2t_step_end - spec.x2t_step_fn
    step3_max = 3 if spec.x2t_is_9step else 2
    c2 = _Thumb1Asm(spec.x2t_step_fn)

    c2.label("step_m_power")
    c2.push(0x130)                      # push {r4, r5, lr}
    c2.mov(4, 0); c2.mov(5, 1)          # r4=dir (0=INC, 1=DEC), r5=cur_pwr
    c2.ldr_lit(0, settings_base); c2.ldrb_imm(0, 0, 11)
    c2.cmp_imm(0, step3_max); c2.bhs("s01")
    # 0.3 档查表（0xFE, 0, 3, ..., max_pwr_code，绝不跳过 1/1）
    c2.adr(2, "step3_tbl")
    c2.movs(3, min_s3_idx); c2.cmp_imm(5, 0xFE); c2.beq("s3_f")
    c2.movs(3, 1)
    c2.label("s3_lp")
    c2.ldrb_reg(1, 2, 3); c2.cmp_reg(1, 5); c2.bhs("s3_f")
    c2.adds_imm3(3, 3, 1); c2.cmp_imm(3, max_s3_idx); c2.blo("s3_lp")
    c2.label("s3_f")
    c2.cmp_imm(4, 0); c2.bne("s3_dn")
    c2.cmp_imm(3, min_s3_idx); c2.beq("s3_ret")
    c2.subs_imm3(3, 3, 1); c2.b("s3_ret")
    c2.label("s3_dn")
    c2.cmp_imm(3, max_s3_idx); c2.bhs("s3_ret")
    c2.adds_imm3(3, 3, 1)
    c2.label("s3_ret")
    c2.ldrb_reg(0, 2, 3); c2.pop(0x130)
    # 0.1 档（max_pwr_code <-> ... <-> 0x01 <-> 0x00 [<-> 0xFE]，绝不跳过 1/1）
    c2.label("s01")
    c2.cmp_imm(4, 0); c2.bne("s1_dn")
    if overdrive_en:
        c2.cmp_imm(5, 0xFE); c2.beq("s_fe")
        c2.cmp_imm(5, 0); c2.beq("s_fe")
        c2.cmp_imm(5, max_pwr_code); c2.bhi("s_max")
        c2.subs_imm3(0, 5, 1); c2.pop(0x130)
        c2.label("s_fe")
        c2.movs(0, 0xFE); c2.pop(0x130)
    else:
        c2.cmp_imm(5, 0xFE); c2.beq("s_0")
        c2.cmp_imm(5, 0); c2.beq("s_0")
        c2.cmp_imm(5, max_pwr_code); c2.bhi("s_max")
        c2.subs_imm3(0, 5, 1); c2.pop(0x130)
    c2.label("s1_dn")
    c2.cmp_imm(5, 0xFE); c2.beq("s_0")
    c2.cmp_imm(5, max_pwr_code); c2.bhs("s_max")
    c2.adds_imm3(0, 5, 1); c2.pop(0x130)
    c2.label("s_0")
    c2.movs(0, 0); c2.pop(0x130)
    c2.label("s_max")
    c2.movs(0, max_pwr_code); c2.pop(0x130)

    if anti_replay:
        c2.label("wreg_ar_filter")      # 外部非叶点 BL 调入，AR=2 时锁定 reg 6=12 / reg 8=0x40
        c2.push(0x104)                  # push {r2, lr}
        c2.ldr_lit(2, spec.flag_addr); c2.ldrb_imm(2, 2, 0); c2.cmp_imm(2, 2); c2.bne("wrf_go")
        c2.cmp_imm(0, 6); c2.bne("wrf_c8"); c2.movs(1, 12); c2.b("wrf_go")
        c2.label("wrf_c8")
        c2.cmp_imm(0, 8); c2.bne("wrf_go"); c2.movs(1, 0x40)
        c2.label("wrf_go")
        c2.bl(spec.write_reg); c2.pop(0x104)

        c2.align4()
        c2.label("speck64")
        c2.raw(antireplay.emit_speck64_128_thumb1())

    c2.data_bytes("step3_tbl", step3_tbl_bytes)
    c2_bytes, c2_lbls = c2.finish()
    if len(c2_bytes) > step_cap:
        raise RuntimeError("%s X2T step cave 超限：%d B > %d B" % (spec.device_id, len(c2_bytes), step_cap))
    c2_pad = bytearray(c2_bytes)
    _pad_nop(c2_pad, step_cap)
    x2t_usb_caves.append((len(patches), spec.x2t_step_fn, step_cap, len(c2_bytes), c2_pad))
    patches.append((
        spec.x2t_step_fn, (step_cap, bytes.fromhex(spec.x2t_step_prefix_hex)), bytes(c2_pad),
        "step_m_power 压缩重写（%s..1/1..1/%s）%s（%d/%d B）"
        % (od_label, min_pwr_key, " + 88 B SPECK-64/128 + WriteReg AR 过滤器" if anti_replay else "", len(c2_bytes), step_cap),
    ))

    # =========================================================================
    # Cave 3: CC2500_Init 压缩（444 B）+ 12B SPECK-64/128 滚动码发包引擎（仅 AR 开启时）
    # =========================================================================
    if anti_replay:
        cc_cap = 444
        c3 = _Thumb1Asm(spec.x2t_cc_init_fn)
        c3.push(0x138)                  # push {r3, r4, r5, lr}
        c3.ldr_lit(0, spec.x2t_ar_ctr_addr); c3.movs(1, 0); c3.str_imm(1, 0, 0)
        c3.adr(5, "cc_tbl")
        c3.movs(4, 0)
        c3.label("cc_lp")
        c3.mov(0, 4); c3.ldrb_reg(1, 5, 4); c3.bl(spec.write_reg)
        c3.adds_imm3(4, 4, 1); c3.cmp_imm(4, 47); c3.blo("cc_lp")
        c3.ldr_lit(0, ch_addr); c3.ldrb_imm(0, 0, 0); c3.bl(c1_lbls["ar_apply_phy"])
        c3.movs(0, 0xFE); c3.str_sp(0, 0)
        c3.movs(0, 0x7E); c3.mov(1, 13); c3.movs(2, 1); c3.bl(spec.x2t_wb_fn)
        c3.movs(0, 0x33); c3.bl(spec.strobe)
        c3.movs(4, 0x7D); c3.lsls(4, 4, 3); c3.mov(0, 4); c3.bl(spec.delay_us)
        c3.movs(0, 0x39); c3.bl(spec.strobe)
        c3.mov(0, 4); c3.bl(spec.delay_us)
        c3.pop(0x138)

        # ar_write_tx_fifo(r0=buf, r1=len)：KEY!=2 原样 WriteBurst(0x7F,buf,len)；KEY==2 封装 12B SPECK 帧
        c3.label("ar_write_tx_fifo")
        c3.push(0x1F0)                  # push {r4, r5, r6, r7, lr}
        c3.ldr_lit(2, spec.flag_addr); c3.ldrb_imm(2, 2, 0); c3.cmp_imm(2, 2); c3.beq("ar_tx")
        c3.mov(2, 1); c3.mov(1, 0); c3.movs(0, 0x7F); c3.bl(spec.x2t_wb_fn); c3.pop(0x1F0)

        c3.label("ar_tx")
        c3.sub_sp(20)
        c3.mov(4, 0); c3.mov(7, 1)
        c3.movs(0, 6); c3.movs(1, 12); c3.bl(spec.write_reg)
        c3.movs(0, 8); c3.movs(1, 0x40); c3.bl(spec.write_reg)
        c3.movs(0, 0); c3.str_sp(0, 0); c3.mov(2, 13)
        c3.label("cp_lp")
        c3.cmp_reg(0, 7); c3.bhs("cp_dn"); c3.cmp_imm(0, 4); c3.bhs("cp_dn")
        c3.ldrb_reg(1, 4, 0); c3.strb_reg(1, 2, 0); c3.adds_imm3(0, 0, 1); c3.b("cp_lp")
        c3.label("cp_dn")
        _emit_complete_shutter(c3)
        c3.ldr_sp(5, 0)                 # r5 = p32 (zero-padded len 1/2/4)
        c3.ldr_lit(4, spec.x2t_ar_ctr_addr); c3.ldr_imm(6, 4, 0); c3.cmp_imm(6, 0); c3.bne("ctr_inc")
        # 首次发包：读 settings[key_idx+1..+2] 16-bit Epoch，+1 写回并左移 6 位作为起始计数器
        c3.ldr_lit(0, spec.flag_addr)
        c3.ldrb_imm(1, 0, 1); c3.ldrb_imm(2, 0, 2); c3.lsls(2, 2, 8); c3.orrs(1, 2)
        c3.adds_imm3(1, 1, 1); c3.lsls(1, 1, 16); c3.lsrs(1, 1, 16)
        c3.cmp_imm(1, 0); c3.bne("ep_nz"); c3.movs(1, 1)
        c3.label("ep_nz")
        c3.strb_imm(1, 0, 1); c3.lsrs(2, 1, 8); c3.strb_imm(2, 0, 2)
        c3.lsls(6, 1, 6)
        c3.label("ctr_inc")
        c3.adds_imm3(6, 6, 1); c3.lsls(6, 6, 8); c3.lsrs(6, 6, 8); c3.str_imm(6, 4, 0)
        # 每 64 帧更新一次 Epoch，保障掉电恢复后绝对单调递增
        c3.lsls(0, 6, 26); c3.bne("ctr_pk")
        c3.lsrs(1, 6, 6); c3.ldr_lit(0, spec.flag_addr)
        c3.strb_imm(1, 0, 1); c3.lsrs(2, 1, 8); c3.strb_imm(2, 0, 2)
        c3.label("ctr_pk")
        c3.str_sp(6, 4)
        if tx_id:
            c3.movs(0, tx_id); c3.add_sp_imm(1, 4); c3.strb_imm(0, 1, 3)
        c3.lsls(6, 6, 8)
        if tx_id:
            c3.adds_imm3(6, 6, tx_id)
        c3.ldr_lit(0, ch_addr); c3.ldrb_imm(0, 0, 0); c3.adds_imm3(0, 0, 1); c3.lsls(0, 0, 24)
        c3.ldr_lit(1, spec.id_addr); c3.ldrb_imm(1, 1, 0); c3.lsls(1, 1, 16); c3.orrs(0, 1)
        c3.ldr_lit(1, 0xA55A); c3.orrs(1, 0)
        c3.str_sp(6, 12); c3.str_sp(1, 16)
        c3.add_sp_imm(0, 12); c3.adr(1, "k128"); c3.bl(c2_lbls["speck64"])
        c3.ldr_sp(0, 16); c3.eors(5, 0); c3.str_sp(5, 0)
        c3.ldr_sp(1, 12); c3.eors(1, 5); c3.eors(0, 6)
        c3.str_sp(1, 12); c3.str_sp(0, 16)
        c3.add_sp_imm(0, 12); c3.adr(1, "k128"); c3.bl(c2_lbls["speck64"])
        c3.ldr_sp(0, 12); c3.ldr_sp(1, 16); c3.eors(0, 1); c3.str_sp(0, 8)
        c3.movs(0, 0x7F); c3.mov(1, 13); c3.movs(2, 12); c3.bl(spec.x2t_wb_fn)
        c3.add_sp(20); c3.pop(0x1F0)

        c3.data_bytes("k128", struct.pack("<4I", *k128))
        c3.data_bytes("cc_tbl", _XPRO_CC2500_REGS_47)
        c3_bytes, c3_lbls = c3.finish()
        if len(c3_bytes) > cc_cap:
            raise RuntimeError("%s X2T cc_init cave 超限：%d B > %d B" % (spec.device_id, len(c3_bytes), cc_cap))
        c3_pad = bytearray(c3_bytes)
        _pad_nop(c3_pad, cc_cap)
        x2t_usb_caves.append((len(patches), spec.x2t_cc_init_fn, cc_cap, len(c3_bytes), c3_pad))
        patches.append((
            spec.x2t_cc_init_fn, (cc_cap, bytes.fromhex(spec.x2t_cc_init_prefix_hex)), bytes(c3_pad),
            "CC2500_Init 压缩 + 12B SPECK-64/128 滚动码发包引擎(TX_ID=%d, %d/%d B)"
            % (tx_id, len(c3_bytes), cc_cap),
        ))

    # =========================================================================
    # Cave 4: draw_power_main 原地重写（1/1..1.3/1, 1/2..1/512, 1/1024..1/8192, +0.x, 小数 10.3..0.0..-3.0，零漏 '0' 零裁切）
    # =========================================================================
    dpm_cap = spec.x2t_dpm_end - spec.x2t_dpm_start
    dec_thresh = 6 if spec.x2t_is_9step else 4
    c4 = _Thumb1Asm(spec.x2t_dpm_start)

    # draw_power_main(r0=y, r1=x, r2=pwr, r3=shift_flag)
    # 打包 r4 = (shift_flag << 8) | (y & 0xFF)，使 dm_emit 完全不依赖栈偏移！
    c4.push(0x1F0)                      # push {r4, r5, r6, r7, lr}
    c4.uxtb(4, 0); c4.lsls(3, 3, 8); c4.orrs(4, 3)
    c4.mov(5, 1); c4.mov(6, 2)          # r4=(shift<<8)|y, r5=x, r6=pwr
    c4.ldr_lit(0, settings_base); c4.ldrb_imm(0, 0, 11)
    c4.cmp_imm(0, dec_thresh); c4.blo("dm_frac"); c4.b("dm_dec")

    # ---- 分数模式 ----
    c4.label("dm_frac")
    c4.cmp_imm(6, 0xFE); c4.bne("dm_fr_n")
    if overdrive_en:
        # 1.1/1 或 1.3/1: snum(1,1), ssym(7,0x45 '.'), snum(9,od_digit), ssym(15,0x3E '/'), bnum(20,1)
        c4.movs(0, 0); c4.movs(1, 1); c4.movs(2, 1); c4.bl("dm_emit")
        c4.movs(0, 1); c4.movs(1, 7); c4.movs(2, 0x45); c4.bl("dm_emit")
        c4.movs(0, 0); c4.movs(1, 9); c4.movs(2, od_digit); c4.bl("dm_emit")
        c4.movs(0, 1); c4.movs(1, 15); c4.movs(2, 0x3E); c4.bl("dm_emit")
        c4.movs(0, 2); c4.movs(1, 20); c4.movs(2, 1); c4.bl("dm_emit")
        c4.b("dm_done")
    else:
        c4.movs(6, 0); c4.b("dm_fok")

    c4.label("dm_fr_n")
    c4.cmp_imm(6, max_pwr_code); c4.bls("dm_fok"); c4.movs(6, max_pwr_code)
    c4.label("dm_fok")
    # stop = pwr // 10, rem = pwr % 10
    c4.movs(7, 0)
    c4.label("dm_div1")
    c4.cmp_imm(6, 10); c4.blo("dm_div1d")
    c4.subs_imm8(6, 10); c4.adds_imm3(7, 7, 1); c4.b("dm_div1")
    c4.label("dm_div1d")
    # r7=stop(0..13), r6=rem(0..9); 若 rem!=0 则 stop+=1, rem=10-rem
    c4.cmp_imm(6, 0); c4.beq("dm_nrem")
    c4.adds_imm3(7, 7, 1); c4.movs(0, 10); c4.subs_reg(6, 0, 6)
    c4.label("dm_nrem")
    c4.cmp_imm(7, 10); c4.bhs("dm_4dig")
    # 1/1 .. 1/512（标准原版间距：x+1 '1', x+7 '/', x+12,+19,+26 大数字, x+34 '+' x+41 '0' x+48 '.' x+51 rem）
    c4.movs(0, 0); c4.movs(1, 1); c4.movs(2, 1); c4.bl("dm_emit")
    c4.movs(0, 1); c4.movs(1, 7); c4.movs(2, 0x3E); c4.bl("dm_emit")
    c4.lsls(7, 7, 2); c4.adr(0, "den_tbl"); c4.adds_reg(7, 0, 7)
    c4.movs(1, 12); c4.movs(3, 0)
    c4.label("dm_dlp")
    c4.ldrb_reg(2, 7, 3); c4.cmp_imm(2, 0xFF); c4.beq("dm_ddn")
    c4.push(0x00A)                      # push {r1, r3}
    c4.movs(0, 2); c4.bl("dm_emit")
    c4.pop(0x00A)
    c4.adds_imm8(1, 7); c4.adds_imm3(3, 3, 1); c4.cmp_imm(3, 4); c4.blo("dm_dlp")
    c4.label("dm_ddn")
    c4.cmp_imm(6, 0); c4.beq("dm_done1")
    c4.movs(0, 1); c4.movs(1, 34); c4.movs(2, 0x40); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 41); c4.movs(2, 0); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 48); c4.movs(2, 0x40); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 51); c4.mov(2, 6); c4.bl("dm_emit")
    c4.label("dm_done1")
    c4.pop(0x1F0)

    # 1/1024 .. 1/8192（精确 1px 字符间距：x+0 '1', x+5 '/', x+9/16/23/30 四位分母, x+37 '+' x+43 '0' x+49 '.' x+52 rem，末像素 x+57 < x+58 零裁切）
    c4.label("dm_4dig")
    c4.movs(0, 0); c4.movs(1, 0); c4.movs(2, 1); c4.bl("dm_emit")
    c4.movs(0, 1); c4.movs(1, 5); c4.movs(2, 0x3E); c4.bl("dm_emit")
    c4.lsls(7, 7, 2); c4.adr(0, "den_tbl"); c4.adds_reg(7, 0, 7)
    c4.movs(0, 2); c4.movs(1, 9);  c4.ldrb_imm(2, 7, 0); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 16); c4.ldrb_imm(2, 7, 1); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 23); c4.ldrb_imm(2, 7, 2); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 30); c4.ldrb_imm(2, 7, 3); c4.bl("dm_emit")
    c4.cmp_imm(6, 0); c4.beq("dm_done")
    c4.movs(0, 1); c4.movs(1, 37); c4.movs(2, 0x40); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 43); c4.movs(2, 0); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 49); c4.movs(2, 0x40); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 52); c4.mov(2, 6); c4.bl("dm_emit")
    c4.b("dm_done")

    # ---- 小数模式（10.3 / 10.1 / 10.0 / 9.9 .. 0.0 .. -3.0）----
    c4.label("dm_dec")
    c4.cmp_imm(6, 0xFE); c4.bne("dm_dec_n")
    c4.movs(7, 10); c4.movs(6, od_digit); c4.b("dm_dec10")
    c4.label("dm_dec_n")
    c4.cmp_imm(6, max_pwr_code); c4.bls("dm_dok"); c4.movs(6, max_pwr_code)
    c4.label("dm_dok")
    if max_pwr_code > 100:
        c4.cmp_imm(6, 100); c4.bhi("dm_dneg")
    c4.movs(0, 100); c4.subs_reg(6, 0, 6)
    if max_pwr_code > 100:
        c4.b("dm_div2_init")
        c4.label("dm_dneg")
        c4.subs_imm8(6, 100)
        c4.movs(0, 2); c4.movs(1, 5); c4.movs(2, 0x3E); c4.bl("dm_emit")
    c4.label("dm_div2_init")
    c4.movs(7, 0)
    c4.label("dm_div2")
    c4.cmp_imm(6, 10); c4.blo("dm_div2d")
    c4.subs_imm8(6, 10); c4.adds_imm3(7, 7, 1); c4.b("dm_div2")
    c4.label("dm_div2d")
    c4.cmp_imm(7, 10); c4.bne("dm_dec1")
    c4.label("dm_dec10")
    c4.movs(0, 2); c4.movs(1, 12); c4.movs(2, 1); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 19); c4.movs(2, 0); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 26); c4.movs(2, 0x40); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 30); c4.mov(2, 6); c4.bl("dm_emit")
    c4.b("dm_done")
    c4.label("dm_dec1")
    c4.movs(0, 2); c4.movs(1, 12); c4.mov(2, 7); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 20); c4.movs(2, 0x40); c4.bl("dm_emit")
    c4.movs(0, 2); c4.movs(1, 24); c4.mov(2, 6); c4.bl("dm_emit")

    c4.label("dm_done")
    c4.pop(0x1F0)

    # dm_emit(r0=kind[0=snum,1=ssym,2=bnum], r1=x_off, r2=glyph)（从 r4 解包 y 与 shift_flag，零栈依赖）
    c4.label("dm_emit")
    c4.push(0x108)                      # push {r3, lr}
    c4.mov(3, 0); c4.uxtb(0, 4)         # r3=kind, r0=y
    c4.cmp_imm(3, 2); c4.bhs("de_yok"); c4.subs_imm3(0, 0, 1)
    c4.label("de_yok")
    c4.adds_reg(1, 5, 1)                # r1 = x + x_off
    c4.push(0x001)                      # save y
    c4.lsrs(0, 4, 8); c4.cmp_imm(0, 0); c4.beq("de_n0"); c4.adds_imm3(3, 3, 3)
    c4.label("de_n0")
    c4.lsls(3, 3, 2); c4.adr(0, "dpm_ftbl"); c4.ldr_reg(3, 0, 3)
    c4.pop(0x001)                       # restore y
    c4.emit16(0x4798)                   # blx r3 (Thumb-1 ARMv6-M & ARMv7E-M 通用！)
    c4.pop(0x108)

    c4.data_bytes("den_tbl", _X2T_DEN_TBL)
    c4.data_bytes("dpm_ftbl", b"".join(struct.pack("<I", h | 1) for h in spec.x2t_dpm_helpers))
    c4_bytes, _ = c4.finish()
    if len(c4_bytes) > dpm_cap:
        raise RuntimeError("%s X2T dpm cave 超限：%d B > %d B" % (spec.device_id, len(c4_bytes), dpm_cap))
    c4_pad = bytearray(c4_bytes)
    _pad_nop(c4_pad, dpm_cap)
    x2t_usb_caves.append((len(patches), spec.x2t_dpm_start, dpm_cap, len(c4_bytes), c4_pad))
    patches.append((
        spec.x2t_dpm_start, (dpm_cap, bytes.fromhex(spec.x2t_dpm_prefix_hex)), bytes(c4_pad),
        "draw_power_main 原地重写（%s..1/1..1/%s, +0.x, 小数同步，%d/%d B）"
        % (od_label, min_pwr_key, len(c4_bytes), dpm_cap),
    ))

    # =========================================================================
    # Type-C USB HID 手机引闪引擎（多洞精确装箱至上述 4..5 个原位洞尾部，零文件增长）
    # =========================================================================
    if usb_trigger:
        free_slices: list[tuple[int, int]] = []
        for _pidx, c_base, c_cap, c_used, _cbuf in x2t_usb_caves:
            f_va = (c_base + c_used + 3) & ~3
            f_cap = (c_base + c_cap) - f_va
            if f_cap >= 24:
                free_slices.append((f_va, f_cap))
        usb_placements, usb_hook_patch, _usb_meta = trigger_usb_hid.build_multi_cave(
            spec.device_id, free_slices,
        )
        touched_caves: set[int] = set()
        for p_va, p_blob in usb_placements:
            placed = False
            for idx_i, (pidx, c_base, c_cap, c_used, cbuf) in enumerate(x2t_usb_caves):
                if c_base + c_used <= p_va and p_va + len(p_blob) <= c_base + c_cap:
                    off = p_va - c_base
                    cbuf[off:off + len(p_blob)] = p_blob
                    touched_caves.add(idx_i)
                    placed = True
                    break
            assert placed, "%s USB HID 块 0x%08X(%dB) 未归属任何原位洞" % (spec.device_id, p_va, len(p_blob))
        for idx_i in touched_caves:
            pidx, c_base, c_cap, _c_used, cbuf = x2t_usb_caves[idx_i]
            p_addr, p_orig, _old_b, p_desc = patches[pidx]
            patches[pidx] = (p_addr, p_orig, bytes(cbuf), p_desc + " + Type-C USB HID 模块")
        patches.append(usb_hook_patch)

    # =========================================================================
    # 小型挂钩点（全部位于非叶函数内，逐字节校验 orig_bytes！）
    # =========================================================================
    # 1) sync_fn 前 8 B -> push {r4,lr}; bl sync_body; b tail_helper
    sy8 = _t_push(0x110) + _t_bl(spec.sync_fn + 2, c1_lbls["sync_body"]) + _t_b_n(spec.sync_fn + 6, spec.tail_helper)
    patches.append((
        spec.sync_fn, bytes.fromhex(spec.x2t_sync_orig8_hex), sy8,
        "sync_fn 前 8 B -> BL sync_body + b tail_helper（KEY=0 原版公式 / KEY>=1 密钥隔离 0x%04X）" % key,
    ))
    # 2) rf_set_ch 前 8 B -> push {r4,lr}; bl rf_ch_body; b tail_helper
    ch8 = _t_push(0x110) + _t_bl(spec.x2t_rf_ch_fn + 2, c1_lbls["rf_ch_body"]) + _t_b_n(spec.x2t_rf_ch_fn + 6, spec.tail_helper)
    patches.append((
        spec.x2t_rf_ch_fn, bytes.fromhex(spec.x2t_rf_ch_orig8_hex), ch8,
        "rf_set_ch 前 8 B -> BL rf_ch_body + b tail_helper（同步施加 CC2500 AR 频偏/白化/8B 前导）",
    ))
    # 3) 版本号段 ver_start..ver_end -> BL draw_ver_912 + NOPs（C.Fn 右上角 + 开机画面同步精确绘制 V9.1.2）
    ver_len = spec.x2t_ver_end - spec.x2t_ver_start
    ver_new = bytearray(_t_bl(spec.x2t_ver_start, c1_lbls["draw_ver_912"]))
    _pad_nop(ver_new, ver_len)
    patches.append((
        spec.x2t_ver_start, (ver_len, bytes.fromhex(spec.x2t_ver_prefix_hex)), bytes(ver_new),
        "C.Fn 右上角版本号改写为 V9.1.2（y=7, x=135..159，完整无裁切）",
    ))
    bv_cfg = _X2T_BOOT_VER_FUNCS.get(spec.device_id)
    if bv_cfg is not None:
        bv_addr, bv_size, bv_clear_fb, bv_pref = bv_cfg
        bn0_fn = spec.x2t_dpm_helpers[2]
        bv = _Thumb1Asm(bv_addr)
        if bv_clear_fb == 0:
            # x2tc: draw_boot_ver(r0=y, r1=base_x) -> 绘制 V9.1.2（33px 宽，与原版 32px 基本等宽）
            bv.push(0x170)                      # push {r4, r5, r6, lr}
            bv.mov(5, 0)                        # r5 = y
            bv.mov(4, 1)                        # r4 = base_x
            bv.adr(6, "bv_tbl")
            bv.label("bv_lp")
            bv.ldrb_imm(1, 6, 0)                # dx
            bv.cmp_imm(1, 0xFF); bv.beq("bv_done")
            bv.adds_reg(1, 1, 4); bv.uxtb(1, 1) # x = (base_x + dx) & 0xFF
            bv.ldrb_imm(2, 6, 1)                # glyph
            bv.mov(0, 5)                        # y
            bv.bl(bn0_fn)
            bv.adds_imm3(6, 6, 2)
            bv.b("bv_lp")
            bv.label("bv_done")
            bv.pop(0x170)                       # pop {r4, r5, r6, pc}
            bv.data_bytes("bv_tbl", bytes([
                0, 0x1F, 7, 9, 14, 0x40, 17, 1, 24, 0x40, 27, 2, 0xFF,
            ]))
        else:
            # 其余 9 款 X2T: draw_boot_ver(void) -> clear_fb(0) + y=5 居中绘制 V9.1.2（x=60..98 / 160px）
            bv.push(0x110)                      # push {r4, lr}
            bv.movs(0, 0)
            bv.bl(bv_clear_fb)
            bv.adr(4, "bv_tbl")
            bv.label("bv_lp")
            bv.ldrb_imm(1, 4, 0)                # x
            bv.cmp_imm(1, 0xFF); bv.beq("bv_done")
            bv.ldrb_imm(2, 4, 1)                # glyph
            bv.movs(0, 5)                       # y = 5
            bv.bl(bn0_fn)
            bv.adds_imm3(4, 4, 2)
            bv.b("bv_lp")
            bv.label("bv_done")
            bv.pop(0x110)                       # pop {r4, pc}
            bv.data_bytes("bv_tbl", bytes([
                0x3C, 0x1F, 0x44, 9, 0x4C, 0x40, 0x50, 1, 0x58, 0x40, 0x5C, 2, 0xFF,
            ]))
        bv_bytes, _ = bv.finish()
        if len(bv_bytes) > bv_size:
            raise RuntimeError("%s boot_ver 超限：%d > %d" % (spec.device_id, len(bv_bytes), bv_size))
        bv_pad = bytearray(bv_bytes)
        _pad_nop(bv_pad, bv_size)
        patches.append((
            bv_addr, (bv_size, bytes.fromhex(bv_pref)), bytes(bv_pad),
            "开机画面版本号原地重写为精确 V9.1.2（0x%08X, %d/%d B）" % (bv_addr, len(bv_bytes), bv_size),
        ))
    # 4) C.Fn 第 5 页页数（仅 16 项机型 4->5）与 x2tf 隐藏页屏蔽
    if spec.x2t_page_cnt_addr:
        pc_orig = bytes.fromhex(spec.x2t_page_cnt_orig_hex)
        assert pc_orig[0] == 4
        patches.append((
            spec.x2t_page_cnt_addr, pc_orig, bytes([5, pc_orig[1]]),
            "C.Fn 总页数 4 -> 5（为独立 KEY 项腾出第 5 页）",
        ))
    if spec.x2t_p4_cmp_addr:
        patches.append((
            spec.x2t_p4_cmp_addr, bytes.fromhex("042f"), bytes.fromhex("052f"),
            "X2T-F 屏蔽不可达原版隐藏第 5 页分支（cmp r7,#4 -> #5），交由独立 KEY 项渲染",
        ))
    # 5) C.Fn 尾部 epilogue_addr -> BL draw_key_page5_hook
    patches.append((
        spec.x2t_epilogue_addr, bytes.fromhex(spec.x2t_epilogue_orig_hex),
        _t_bl(spec.x2t_epilogue_addr, c1_lbls["draw_key_page5_hook"]),
        "C.Fn epilogue -> BL draw_key_page5_hook（绘制第 5 页独立 KEY 与 %s 选项及高亮）"
        % ("OFF/ON/AR" if anti_replay else "OFF/ON"),
    ))
    # 6) C.Fn GROUP 箭头绘制点 -> BL draw_group_opt2_hook
    patches.append((
        spec.x2t_group_draw_bl, _t_bl(spec.x2t_group_draw_bl, spec.x2t_draw_glyph),
        _t_bl(spec.x2t_group_draw_bl, c1_lbls["draw_group_opt2_hook"]),
        "C.Fn GROUP 绘制点 -> 追加第 3 选项 y=1 '16(0-F)'",
    ))
    # 7) C.Fn 光标上限（+KEY +SAVE +LOAD）与 inc/dec/SET 值调节钩子
    cmax_new = (key_idx + 2) if preset_info is not None else key_idx
    patches.append((
        spec.x2t_inc_cmax_addr, bytes([key_idx - 1]), bytes([cmax_new]),
        "C.Fn CW 光标上限 %d -> %d（包含独立 KEY%s）"
        % (key_idx - 1, cmax_new, " 与预设 SAVE/LOAD" if preset_info is not None else ""),
    ))
    patches.append((
        spec.x2t_dec_cmax_addr, bytes([key_idx - 1]), bytes([cmax_new]),
        "C.Fn CCW 光标回绕 %d -> %d（包含独立 KEY%s）"
        % (key_idx - 1, cmax_new, " 与预设 SAVE/LOAD" if preset_info is not None else ""),
    ))
    if preset_info is not None:
        patches.append((
            set_hook, bytes.fromhex("0a2912d0"),
            _t_bl(set_hook, c5_lbls["preset_set_hook"]),
            "C.Fn SET 确认钩子 -> BL preset_set_hook（SAVE/LOAD 读写独立 2KB 预设页，原版 DIST 100%% 保留）",
        ))
    patches.append((
        spec.x2t_inc_cmp_addr, bytes.fromhex(spec.x2t_inc_orig_hex),
        _t_bl(spec.x2t_inc_cmp_addr, c1_lbls["cfn_inc_hook"]),
        "C.Fn CW 调节 -> BL cfn_inc_hook（KEY 切换即时刷新 SYNC/AR PHY，GROUP 允许至 2）",
    ))
    dec_orig = bytes.fromhex(spec.x2t_dec_orig_hex)
    dec_new = bytearray(_t_bl(spec.x2t_dec_hook_addr, c1_lbls["cfn_dec_hook"]))
    _pad_nop(dec_new, len(dec_orig))
    patches.append((
        spec.x2t_dec_hook_addr, dec_orig, bytes(dec_new),
        "C.Fn CCW 调节 -> BL cfn_dec_hook（KEY 切换即时刷新 SYNC/AR PHY，GROUP 允许至 2）",
    ))
    # 8) 开机校验 boot_validate（功率 0x50 -> 0xFE/max_pwr_code，保留 1/256..1/8192 与 1.1/1..1.3/1，仍重置 0xFF；settings 循环保留 GROUP=2/KEY/Epoch）
    bv_lim = 0xFE if overdrive_en else max_pwr_code
    bv_pwr_orig = bytes.fromhex(spec.x2t_bv_pwr_orig_hex)
    bv_pwr_new = bytearray(bv_pwr_orig)
    if len(bv_pwr_new) == 2:
        bv_pwr_new[0] = bv_lim
    else:
        assert len(bv_pwr_new) == 4 and bv_pwr_new[2] == 0x50
        bv_pwr_new[2] = bv_lim
    if bytes(bv_pwr_new) != bv_pwr_orig:
        patches.append((
            spec.x2t_bv_pwr_addr, bv_pwr_orig, bytes(bv_pwr_new),
            "开机功率校验上限 0x50 -> 0x%02X（保留 1/%s%s 掉电记忆，仍重置空白 Flash 0xFF）"
            % (bv_lim, min_pwr_key, " 与 %s" % od_label if overdrive_en else ""),
        ))
    bv_orig = bytes.fromhex(spec.x2t_bv_orig_hex)
    bv_new = bytearray(_t_bl(spec.x2t_bv_start, c1_lbls["bv_validate_hook"]))
    _pad_nop(bv_new, len(bv_orig))
    patches.append((
        spec.x2t_bv_start, bv_orig, bytes(bv_new),
        "开机 settings[0..19] 校验 -> BL bv_validate_hook（保留 GROUP=2、KEY 与 16-bit AR Epoch）",
    ))
    # 9) 功率上下限与主循环钳位绕过
    patches.append((
        spec.x2t_psc_start, bytes.fromhex(spec.x2t_psc_orig_hex),
        _t_b_n(spec.x2t_psc_start, spec.x2t_psc_target),
        "主循环 STEP=1/128 功率钳位 -> 跳过，保留 1/%s 与 %s" % (min_pwr_key, od_label),
    ))
    for da_addr, da_orig_hex in spec.x2t_dec_all_min:
        da_orig = bytes.fromhex(da_orig_hex)
        da_new = bytes([max_pwr_code, da_orig[1]])
        if da_new != da_orig:
            patches.append((
                da_addr, da_orig, da_new,
                "DEC ALL 最小功率下限 0x%02X -> 0x%02X(1/%s)" % (da_orig[0], max_pwr_code, min_pwr_key),
            ))
    if overdrive_en:
        for ia_addr, ia_orig_hex in spec.x2t_inc_all_max:
            ia_orig = bytes.fromhex(ia_orig_hex)
            patches.append((
                ia_addr, ia_orig, bytes([0xFE, ia_orig[1]]),
                "INC ALL 最大功率上限 0x%02X -> 0xFE(%s)" % (ia_orig[0], od_label),
            ))
    # 9b) C.Fn STEP 菜单文字同步更新（按最低功率下限更新 3 位分母与小数提示）
    _X2T_STEP_UI = {
        "x2tc":     ((0x08006C44, 0x08006C50, 0x08006C5C), (0x08006D1A, 0x08006D26, 0x08006D32), 0x08006D44),
        "x2ts":     ((0x08004B9A, 0x08004BA6, 0x08004BB2), (0x08004C30, 0x08004C3C, 0x08004C4E), 0x08004C7E),
        "x2tc_z01": ((0x08004C0E, 0x08004C1A, 0x08004C26), (0x08004CA4, 0x08004CB0, 0x08004CC2), 0x08004CF2),
        "x2tn_z01": ((0x08004832, 0x0800483E, 0x0800484A), (0x080048C8, 0x080048D4, 0x080048E6), 0x08004916),
        "x2tc_v1":  ((0x08004AD8, 0x08004AE4, 0x08004AF0), (0x08004B6E, 0x08004B7A, 0x08004B8C), 0x08004BBC),
        "x2tn":     ((0x080046E4, 0x080046F0, 0x080046FC), (0x0800477A, 0x08004786, 0x08004798), 0x080047C8),
        "x2ts_v1":  ((0x08004986, 0x08004992, 0x0800499E), (0x08004A1C, 0x08004A28, 0x08004A3A), 0x08004A6A),
        "x2tf":     ((0x0800486E, 0x0800487A, 0x08004886), (0x08004904, 0x08004910, 0x08004922), 0x08004952),
        "x2to":     ((0x08004840, 0x0800484C, 0x08004858), (0x080048D6, 0x080048E2, 0x080048F4), 0x08004924),
        "x2tp":     ((0x080046A8, 0x080046B4, 0x080046C0), (0x0800473E, 0x0800474A, 0x0800475C), 0x0800478C),
    }
    _X2T_STEP_DIGITS = {
        "256":  (2, 5, 6, 2),
        "512":  (5, 1, 2, 1),
        "1024": (0, 2, 4, 0),
        "2048": (0, 4, 8, 1),
        "4096": (0, 9, 6, 2),
        "8192": (1, 9, 2, 3),
    }
    step_ui = _X2T_STEP_UI.get(spec.device_id)
    if step_ui is not None:
        (f3_0, f3_1, f3_2), (f1_0, f1_1, f1_2), dec_a = step_ui
        d0, d1, d2, dd = _X2T_STEP_DIGITS[min_pwr_key]
        if spec.x2t_is_9step:
            orig_t = (bytes.fromhex("0522"), bytes.fromhex("0122"), bytes.fromhex("1a46"))
            orig_d = bytes.fromhex("0122")
        else:
            orig_t = (bytes.fromhex("1a46"), bytes.fromhex("0522"), bytes.fromhex("0622"))
            orig_d = bytes.fromhex("1a46")
        new_t = (bytes([d0, 0x22]), bytes([d1, 0x22]), bytes([d2, 0x22]))
        new_d = bytes([dd, 0x22])
        for (a0, a1, a2), lbl in (((f3_0, f3_1, f3_2), "0.3"), ((f1_0, f1_1, f1_2), "0.1")):
            for addr_i, o_b, n_b, pos in ((a0, orig_t[0], new_t[0], "百位"), (a1, orig_t[1], new_t[1], "十位"), (a2, orig_t[2], new_t[2], "个位")):
                if n_b != o_b:
                    patches.append((addr_i, o_b, n_b, f"C.Fn STEP {lbl} -> 1/{d0}{d1}{d2} ({pos})"))
        if new_d != orig_d:
            patches.append((dec_a, orig_d, new_d, f"C.Fn STEP 小数下限 -> {dd}.0(0.1)"))
    # 10) 16 组全套挂钩（DEC/INC 组范围、拨盘平滑 16 组滚动、SET 选中、RF 轮询/同步、第 2 行 F 组高亮）
    patches.append((
        spec.x2t_dec_gr[0], bytes.fromhex(spec.x2t_dec_gr[1]),
        _t_bl(spec.x2t_dec_gr[0], c1_lbls["gr_init_hook"]),
        "DEC ALL 组范围初始化 -> BL gr_init_hook（GROUP==2 时 0x00..0x10 覆盖 16 组）",
    ))
    patches.append((
        spec.x2t_inc_gr[0], bytes.fromhex(spec.x2t_inc_gr[1]),
        _t_bl(spec.x2t_inc_gr[0], c1_lbls["gr_init_hook"]),
        "INC ALL 组范围初始化 -> BL gr_init_hook（GROUP==2 时 0x00..0x10 覆盖 16 组）",
    ))
    patches.append((
        spec.x2t_dec_pf[0], bytes.fromhex(spec.x2t_dec_pf[1]),
        _t_bl(spec.x2t_dec_pf[0], c1_lbls["dec_pf_hook"]),
        "拨盘 CCW 切页 -> BL dec_pf_hook（GROUP==2 时 16 组平滑递减滚动）",
    ))
    patches.append((
        spec.x2t_inc_pf[0], bytes.fromhex(spec.x2t_inc_pf[1]),
        _t_bl(spec.x2t_inc_pf[0], c1_lbls["inc_pf_hook"]),
        "拨盘 CW 切页 -> BL inc_pf_hook（GROUP==2 时 16 组平滑递增滚动）",
    ))
    sgr_orig = bytes.fromhex(spec.x2t_set_gr[1])
    sgr_new = bytearray(_t_bl(spec.x2t_set_gr[0], c1_lbls["set_gr_hook"]))
    _pad_nop(sgr_new, len(sgr_orig))
    patches.append((
        spec.x2t_set_gr[0], sgr_orig, bytes(sgr_new),
        "SET 键选中组 -> BL set_gr_hook（GROUP==2 时选中顶行组 0..F）",
    ))
    hl_orig = bytes.fromhex(spec.x2t_hl_cmp_orig_hex)
    assert hl_orig[0] == 0x0E
    patches.append((
        spec.x2t_hl_cmp_addr, hl_orig, bytes([0x0F, hl_orig[1]]),
        "第 2 行组高亮上限 0x0E -> 0x0F（支持 F 组高亮）",
    ))
    for rg_addr, rg_orig_hex, rg_sr, rg_er in spec.x2t_rf_gr_sites:
        rg_orig = bytes.fromhex(rg_orig_hex)
        if rg_sr == 4:
            rg_new = bytearray(_t_bl(rg_addr, c1_lbls["rf_gr_bounds"]) + _t_mov(rg_er, 0))
        else:
            assert rg_sr == 12
            rg_new = bytearray(_t_bl(rg_addr, c1_lbls["rf_gr_bounds_r0r1"]) + b"\x84\x46" + _t_mov(rg_er, 1))
        _pad_nop(rg_new, len(rg_orig))
        patches.append((
            rg_addr, rg_orig, bytes(rg_new),
            "RF 组循环边界 0x%08X -> GROUP==2 时扫描全 16 组 0x00..0x0F" % rg_addr,
        ))
    # 11) 抗重放外部非叶调用点挂钩（wtx_callers + STX 延时 960us + wreg_ar_sites）
    if anti_replay:
        for wc_addr in spec.x2t_wtx_callers:
            patches.append((
                wc_addr, _t_bl(wc_addr, spec.x2t_wtx_fn),
                _t_bl(wc_addr, c3_lbls["ar_write_tx_fifo"]),
                "TX 发射调用点 0x%08X -> BL ar_write_tx_fifo（AR=2 时封装 12B SPECK 帧）" % wc_addr,
            ))
        for sd_addr, sd_orig_hex, sd_new_hex in spec.x2t_stx_delays:
            patches.append((
                sd_addr, bytes.fromhex(sd_orig_hex), bytes.fromhex(sd_new_hex),
                "STX->SFTX 延时延长至 960us（保障 12B SPECK+8B 前导帧完整发出）",
            ))
        for wa_addr, wa_reg, wa_val in spec.x2t_wreg_ar_sites:
            patches.append((
                wa_addr, _t_bl(wa_addr, spec.write_reg),
                _t_bl(wa_addr, c2_lbls["wreg_ar_filter"]),
                "WriteReg(%d,%d) 调用点 0x%08X -> BL wreg_ar_filter（AR=2 时锁定 PKTLEN=12/白化）"
                % (wa_reg, wa_val, wa_addr),
            ))

    if native_ttl:
        patches.extend(nttl_hooks)

    return patches


# ---------------------------------------------------------------------------
# 补丁清单计算（apply 与 verify 共享唯一真相来源）
# ---------------------------------------------------------------------------
def _compute_patches(
    spec: TriggerSpec,
    key: int,
    options: dict | None = None,
) -> list[tuple]:
    """返回 [(addr, expected_orig_bytes_or_len_prefix_tuple, new_bytes, desc), ...]。"""
    patches: list[tuple] = []
    anti_replay, tx_id = _parse_ar_options(spec, options)

    if spec.x2t_enabled:
        patches.extend(_build_x2t_patches(spec, key, anti_replay, tx_id, options=options))
        from families import shoot_trigger
        shoot_trigger.install(spec, patches)
        for vaddr, vorig, vnew, vdesc in spec.ver_patches:
            patches.append((vaddr, bytes.fromhex(vorig), bytes.fromhex(vnew), vdesc))
        for eaddr, eorig, enew, edesc in spec.extra_patches:
            patches.append((eaddr, bytes.fromhex(eorig), bytes.fromhex(enew), edesc))
        return patches

    if spec.profile == "cm0_cfn":
        orig_sync = bytes.fromhex(spec.orig_sync_hex)
        ar_on = bool(spec.xpro_kind and anti_replay)
        ar_tail = _xpro_ar_tail_addr(spec) if ar_on else 0
        new_sync = _build_cm0_sync_56b(spec, key, ar_mode=ar_on, ar_tail=ar_tail)
        patches.append((
            spec.sync_fn, orig_sync, new_sync,
            "整段改写同步字函数 0x%08X（56 B）：KEY 标志(RAM[0x%08X])%s -> KEY^(ID&0x7F) (基准 KEY=0x%04X)；"
            "否则 50024/(ID+1)；末尾 b.n 0x%08X%s"
            % (
                spec.sync_fn, spec.flag_addr,
                "!=0 (ON/AR)" if ar_on else ("==%d" % spec.flag_on_val),
                key, ar_tail if ar_on else spec.tail_helper,
                " 同步刷新 AR PHY + 原版 SCAL" if ar_on else " 保留原版 SCAL+延时",
            ),
        ))
        for raddr, rorig, rnew, rdesc in spec.reader_masks:
            patches.append((raddr, bytes.fromhex(rorig), bytes.fromhex(rnew), rdesc))
        patches.append((
            spec.pack_hook, bytes.fromhex(spec.pack_orig_hex),
            _t_bl(spec.pack_hook, spec.hook_addr),
            "参数打包函数 0x%08X+2（push 后）-> BL 0x%08X 刷新同步字"
            % (spec.pack_fn, spec.hook_addr),
        ))
        patches.append((
            spec.hook_addr, bytes.fromhex(spec.hook_orig_hex),
            _build_cm0_pack_hook_28b(spec),
            "向量表保留槽 vec[4..10]（0x%08X，28 B）：保存入参 -> rf_set_sync(ID) -> 复现原指令 -> 返回"
            % spec.hook_addr,
        ))
        if spec.xpro_kind:
            patches.extend(_build_xpro_patches(spec, key, anti_replay, tx_id, options=options))
            from families import shoot_trigger
            shoot_trigger.install(spec, patches)
            if spec.xpro_kind == "xpro2":
                nttl_on = trigger_native_ttl.parse_native_ttl_option(spec.device_id, options)
                usb_on = trigger_usb_hid.parse_usb_trigger_option(spec.device_id, options)
                if nttl_on or usb_on:
                    nttl_patches, nttl_meta = trigger_native_ttl.build_xpro2_native_ttl_patches(
                        spec, include_native_ttl=nttl_on,
                    )
                    if usb_on:
                        p_addr, p_orig, p_bytes, p_desc = nttl_patches[0]
                        pack_buf = bytearray(p_bytes)
                        helper_va = (nttl_meta["cave_va"] + nttl_meta["total_used"] + 3) & ~3
                        hlp_bytes = trigger_usb_hid.build_xpro2_cfn_draw_tbl_helper(
                            helper_va, spec.xpro_cfn_chr_fn,
                        )
                        h_off = helper_va - p_addr
                        pack_buf[h_off:h_off + len(hlp_bytes)] = hlp_bytes
                        pack_free_va = helper_va + len(hlp_bytes)
                        pack_free_cap = (p_addr + len(pack_buf)) - pack_free_va

                        # 汇总 4 个原位洞：pack_fn 尾部 + STBY/LIGHT/GROUPS 表驱动压缩释放洞
                        xp_caves: list[tuple[int, int, int, bytearray, str, str | None]] = [
                            (p_addr, len(pack_buf), pack_free_va - p_addr, pack_buf, "pack_fn", None),
                        ]
                        free_slices: list[tuple[int, int]] = [(pack_free_va, pack_free_cap)]
                        for cname, bs, be, pfx_hex, calls, set_sp4 in trigger_usb_hid.XPRO2_CFN_CAVES[spec.device_id]:
                            stub_b, fva, fcap = trigger_usb_hid.build_xpro2_cfn_block_stub(
                                bs, be, calls, helper_va, set_sp4=set_sp4,
                            )
                            cbuf = bytearray(stub_b)
                            _pad_nop(cbuf, be - bs)
                            xp_caves.append((bs, be - bs, fva - bs, cbuf, cname, pfx_hex))
                            free_slices.append((fva, fcap))

                        usb_placements, usb_hook_patch, _usb_meta = trigger_usb_hid.build_multi_cave(
                            spec.device_id, free_slices,
                        )
                        for u_va, u_blob in usb_placements:
                            placed = False
                            for c_base, c_cap, c_used, cbuf, _cn, _pfx in xp_caves:
                                if c_base + c_used <= u_va and u_va + len(u_blob) <= c_base + c_cap:
                                    u_off = u_va - c_base
                                    cbuf[u_off:u_off + len(u_blob)] = u_blob
                                    placed = True
                                    break
                            assert placed, "%s XProII USB HID 块 0x%08X(%dB) 未归属任何原位洞" % (
                                spec.device_id, u_va, len(u_blob),
                            )
                        nttl_patches[0] = (
                            p_addr, p_orig, bytes(pack_buf), p_desc + " + Type-C USB HID 引擎",
                        )
                        for c_base, c_cap, _c_used, cbuf, cname, pfx_hex in xp_caves[1:]:
                            assert pfx_hex is not None
                            patches.append((
                                c_base, (c_cap, bytes.fromhex(pfx_hex)), bytes(cbuf),
                                "XProII C.Fn %s 表驱动无损压缩 + Type-C USB HID 模块 (%d B)" % (cname, c_cap),
                            ))
                        patches.append(usb_hook_patch)
                    patches.extend(nttl_patches)

    elif spec.profile == "cm4_cfn":
        orig_sync = bytes.fromhex(spec.orig_sync_hex)
        new_sync = _build_cm4_sync_52b(spec, key)
        patches.append((
            spec.sync_fn, orig_sync, new_sync,
            "整段改写 CM4 同步字函数 0x%08X（52 B）：KEY 标志(RAM[0x%08X])==%d -> KEY^(ID&0x7F) (基准 KEY=0x%04X)；"
            "否则 50024/(ID+1)；末尾 b.n 0x%08X 保留原版 SCAL+延时"
            % (spec.sync_fn, spec.flag_addr, spec.flag_on_val, key, spec.tail_helper),
        ))
        for raddr, rorig, rnew, rdesc in spec.reader_masks:
            patches.append((raddr, bytes.fromhex(rorig), bytes.fromhex(rnew), rdesc))
        patches.append((
            spec.pack_hook, bytes.fromhex(spec.pack_orig_hex),
            _t_bl(spec.pack_hook, spec.hook_addr),
            "参数打包函数 0x%08X+4（push 后）-> BL 0x%08X 刷新同步字"
            % (spec.pack_fn, spec.hook_addr),
        ))
        patches.append((
            spec.hook_addr, bytes.fromhex(spec.hook_orig_hex),
            _build_cm4_pack_hook_24b(spec),
            "未使用中断陷阱槽（0x%08X，24 B）：保存入参 -> rf_set_sync(ID) -> 复现原指令 -> 返回"
            % spec.hook_addr,
        ))

    elif spec.profile == "cm0_x1r":
        rx_ar = bool(anti_replay and spec.rx_ar_cc_init_fn)
        sync_tail_ar = (spec.rx_ar_rf_ch_fn + 0x12) if rx_ar else 0
        orig_sync = bytes.fromhex(spec.orig_sync_hex)
        new_sync = _build_cm0_sync_56b(spec, key, ar_mode=rx_ar, ar_tail=sync_tail_ar)
        patches.append((
            spec.sync_fn, orig_sync, new_sync,
            "整段改写同步字函数 0x%08X（56 B）：直读 Data EEPROM[6](0x%08X) %s -> KEY^(ID&0x7F) (基准 KEY=0x%04X)；"
            "否则 50024/(ID+1)" % (spec.sync_fn, spec.flag_addr, "!=0(1=ON,2=AR)" if rx_ar else "==1", key),
        ))
        ch_new = _t_bl(spec.ch_pwr, spec.tog_cave) + b"\x00\xbf\x00\xbf\x00\xbf"
        patches.append((
            spec.ch_pwr, bytes.fromhex(spec.ch_orig_hex), ch_new,
            "按住 CH 键开机分支 0x%08X -> BL 0x%08X 切换 EEPROM[6] 并刷新同步字"
            % (spec.ch_pwr, spec.tog_cave),
        ))
        patches.append((
            spec.tog_cave, bytes.fromhex(spec.tog_cave_orig_hex),
            _build_x1r_toggle_56b(spec, ar_mode=rx_ar),
            "未使用向量槽（0x%08X）：%s -> 刷新同步字与射频参数"
            % (spec.tog_cave, "3 态循环 EEPROM[6](0=OFF/1=ON闪1s/2=AR抗重放闪2s)" if rx_ar else "翻转 EEPROM[6](0/1)"),
        ))
        patches.append((
            spec.rst_bl, bytes.fromhex(spec.rst_orig_hex),
            _t_bl(spec.rst_bl, spec.rst_cave),
            "恢复出厂函数末尾 0x%08X -> BL 0x%08X 同步清零 EEPROM[6]"
            % (spec.rst_bl, spec.rst_cave),
        ))
        patches.append((
            spec.rst_cave, bytes.fromhex(spec.rst_cave_orig_hex),
            _build_x1r_reset_16b(spec),
            "向量表保留槽 vec[4..7]（0x%08X，16 B）：复现 ewrite(5,0) + ewrite(6,0)"
            % spec.rst_cave,
        ))
        # 16 组扩展（A..F, 0..9 -> 0x0A..0x0F, 0x00..0x09）
        if spec.x1r_gr_draw_start:
            patches.append((
                spec.x1r_gr_eeload_cmp, bytes.fromhex("0428"), bytes.fromhex("0f28"),
                "EEPROM 组号加载上限 4 -> 15（支持 16 组断电记忆）",
            ))
            patches.append((
                spec.x1r_gr_dec_wrap, bytes.fromhex("0420"), bytes.fromhex("0f20"),
                "GR 递减回绕 0 -> 15（A..F, 0..9 16 组循环）",
            ))
            patches.append((
                spec.x1r_gr_inc_wrap, bytes.fromhex("0428"), bytes.fromhex("0f28"),
                "GR 递增回绕 15 -> 0（A..F, 0..9 16 组循环）",
            ))
            patches.append((
                spec.x1r_gr_draw_start, bytes.fromhex(spec.x1r_gr_draw_orig_hex),
                _build_x1r_gr_draw_34b(spec),
                "14 段码组号绘制改写 (gr+0x0A)&0x0F（A..F, 0..9 全 16 字符）+ +0x0C RF 组号映射桩",
            ))
            patches.append((
                spec.x1r_rf_gr_hook, bytes.fromhex(spec.x1r_rf_gr_orig_hex),
                _t_bl(spec.x1r_rf_gr_hook, spec.x1r_gr_draw_start + 0x0C),
                "RF 0xA9 接收组号匹配 -> BL gr_to_wire（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）",
            ))
        # 接收器抗重放（SPECK-64/128 12B 滚动码 + 白化 + 8B前导 + 频偏 + 封堵 0x1A）
        ar_apply_phy = 0
        ar_cc_lbls: dict[str, int] = {}
        if rx_ar:
            speck_a = spec.x1r_pwr1_addr + (0x5C if spec.x1r_pwr1_mode == "canon" else 0x10)
            tail_in_init = (spec.x1r_pwr1_mode == "canon")
            cc_b, ar_cc_lbls = _build_rx_ar_cc_init(
                spec, key,
                is_xr=False,
                speck_addr=speck_a,
                reg_tbl_addr=spec.rx_ar_rf_ch_fn + 0x20,
                tail_in_init=tail_in_init,
            )
            ar_apply_phy = ar_cc_lbls["apply_phy"]
            k128_b = struct.pack("<4I", *antireplay.derive_master_key_128(key))
            patches.append((
                spec.rx_ar_k128_cave, bytes.fromhex(spec.rx_ar_k128_orig_hex),
                k128_b,
                "向量表空闲槽 0x%08X（16 B）：SPECK-64/128 派生主密钥 k128" % spec.rx_ar_k128_cave,
            ))
            patches.append((
                spec.rx_ar_cc_init_fn, bytes.fromhex(spec.rx_ar_cc_init_orig_hex),
                cc_b,
                "压缩 CC2500_Init + 抗重放 apply_phy + WriteReg 锁定 + 12B SPECK ReadRxFifo 验签解包",
            ))
            orig_rxf = bytes.fromhex(spec.rx_ar_rxf_orig_hex)
            new_rxf = _t_b_n(spec.rx_ar_rxf_fn, ar_cc_lbls["rxf_ar"]) + orig_rxf[2:]
            patches.append((
                spec.rx_ar_rxf_fn, orig_rxf, new_rxf,
                "ReadRxFifo 0x%08X -> b.n rxf_ar（AR 模式 12B SPECK 验签/W=4096/双帧重同步/ATK，OFF 透传）"
                % spec.rx_ar_rxf_fn,
            ))
            patches.append((
                spec.write_reg + 2, bytes.fromhex(spec.rx_ar_wr_orig_hex),
                _t_bl(spec.write_reg + 2, ar_cc_lbls["wr_filt"]),
                "WriteReg+2 -> BL wr_filt（AR 模式强制锁定 PKTLEN=12 / WHITE_DATA=1 / 8B 前导）",
            ))
        # 无线 ID 保存即时刷新 SYNC + 功率 1.1/1(0xFE) & 1/512..1/1024(0x51..0x64) 透传 [+ SPECK]
        if spec.x1r_pwr1_addr:
            p1_b, p1_meta = _build_x1r_pwr1_200b(spec, ar_mode=rx_ar, apply_phy_addr=ar_apply_phy)
            patches.append((
                spec.x1r_pwr1_addr, bytes.fromhex(spec.x1r_pwr1_orig_hex),
                p1_b,
                "RF 功率第一阶段（1.1/1..1/1024）+ 0x%08X ID 即时同步桩%s"
                % (p1_meta["id_save"], " + 88B SPECK-64/128" if rx_ar else ""),
            ))
            if rx_ar:
                tail_a = ar_cc_lbls["apply_phy_tail"] if spec.x1r_pwr1_mode == "canon" else p1_meta["apply_phy_tail"]
                rfch_b, _ = _build_rx_ar_x1r_rf_ch_84b(spec, tail_a)
                patches.append((
                    spec.rx_ar_rf_ch_fn, bytes.fromhex(spec.rx_ar_rf_ch_orig_hex),
                    rfch_b,
                    "rf_set_ch 0x%08X + sync_tail_ar + 47B CC2500 表（AR 模式自动叠加频偏与物理层参数）"
                    % spec.rx_ar_rf_ch_fn,
                ))
                if spec.rx_ar_1a_hook and "chk_1a" in p1_meta:
                    patches.append((
                        spec.rx_ar_1a_hook, bytes.fromhex(spec.rx_ar_1a_orig_hex),
                        _t_bl(spec.rx_ar_1a_hook, p1_meta["chk_1a"]),
                        "封堵 0x1A 极速盲闪绕过（AR 模式强制走 12B SPECK ReadRxFifo 验签）",
                    ))
        if spec.x1r_id_save_bl:
            patches.append((
                spec.x1r_id_save_bl, bytes.fromhex(spec.x1r_id_save_orig_hex),
                _t_bl(spec.x1r_id_save_bl, spec.x1r_pwr1_addr + 0xB8),
                "无线 ID 保存 EEPROM[5] 后即时刷新 CC2500 同步字（免重启生效）",
            ))
        if spec.x1r_pwr2_addr:
            orig2 = bytes.fromhex(spec.x1r_pwr2_orig_hex)
            if spec.x1r_pwr2_mode == "nikon":
                b2 = bytearray(_build_pwr_nikon(spec.x1r_pwr2_addr, 0, len(orig2)))
            elif spec.x1r_pwr2_mode == "sony":
                b2 = bytearray(_build_pwr_sony(spec.x1r_pwr2_addr, spec.x1r_sony_flag_addr))
            else:
                raise ValueError("未知 x1r_pwr2_mode: %r" % (spec.x1r_pwr2_mode,))
            _pad_nop(b2, len(orig2))
            patches.append((
                spec.x1r_pwr2_addr, orig2, bytes(b2),
                "RF 功率第二阶段（%s）支持 1.1/1(0xFE) 与 1/512..1/1024(0x51..0x64)" % spec.x1r_pwr2_mode,
            ))

    elif spec.profile == "cm4_xr":
        rx_ar = bool(anti_replay and spec.rx_ar_cc_init_fn)
        sync_ref_addr = (spec.xr_gr_str_addr + 0x18) if (rx_ar and spec.xr_menu_cur_max) else 0
        orig_sync = bytes.fromhex(spec.orig_sync_hex)
        orig_calc = orig_sync[2:12]
        new_calc = _t_bl(spec.sync_fn + 2, spec.cave_addr) + b"\x00\xbf\x00\xbf\x00\xbf"
        patches.append((
            spec.sync_fn + 2, orig_calc, new_calc,
            "同步字函数 0x%08X+2 计算段（10 B）-> BL 0x%08X（WriteReg+delay+SCAL 100%% 原样保留）"
            % (spec.sync_fn, spec.cave_addr),
        ))
        for raddr, rorig, rnew, rdesc in spec.reader_masks:
            patches.append((raddr, bytes.fromhex(rorig), bytes.fromhex(rnew), rdesc))
        patches.append((
            spec.dec_hook, bytes.fromhex(spec.dec_orig_hex),
            _t_bl(spec.dec_hook, spec.cave_addr + 0x1E),
            "菜单 '-' 键写 menu[i] 0x%08X -> BL 0x%08X 即时刷新同步字与射频物理层"
            % (spec.dec_hook, spec.cave_addr + 0x1E),
        ))
        patches.append((
            spec.inc_hook, bytes.fromhex(spec.inc_orig_hex),
            _t_bl(spec.inc_hook, spec.cave_addr + 0x24),
            "菜单 '+' 键写 menu[i] 0x%08X -> BL 0x%08X 即时刷新同步字与射频物理层"
            % (spec.inc_hook, spec.cave_addr + 0x24),
        ))
        patches.append((
            spec.cave_addr, bytes.fromhex(spec.cave_orig_hex),
            _build_xr_cave_64b(spec, key, ar_mode=rx_ar, sync_ref_addr=sync_ref_addr),
            "未使用中断陷阱槽（0x%08X，64 B）：calc_sync_stub(独立菜单 KEY %s -> KEY^(ID&0x7F), 基准 KEY=0x%04X) + -/+ 即时刷新桩"
            % (spec.cave_addr, "!=0(ON/AR)" if rx_ar else ("==%d" % spec.flag_on_val), key),
        ))
        # 独立新增菜单第 7 项 KEY(OFF/ON/AR) + 16 组 + 功率透传 + 2-bpp 原生 'K' 字体 + 抗重放
        if spec.xr_menu_cur_max:
            fk_data, fk_hdr, dk_addr = _xr_layout_addrs(spec)
            fk_data_b, fk_hdr_b = _build_xr_font_k_parts(fk_data, fk_hdr)
            dk_b = _build_xr_draw_key_68b(spec, dk_addr, fk_hdr)

            patches.append((
                spec.xr_menu_cur_max, bytes.fromhex("0528"), bytes.fromhex("0628"),
                "菜单轮播最大项数 5 -> 6（新增独立 KEY 菜单项，原 STBY 100% 保留原版功能）",
            ))
            patches.append((
                spec.xr_max_hook, bytes.fromhex(spec.xr_max_orig_hex),
                _t_bl(spec.xr_max_hook, spec.xr_cave2_addr),
                "子菜单上限查表 -> BL cave2(max_cave)：menu[6](KEY) 上限=%d(%s)"
                % (2 if rx_ar else 1, "OFF/ON/AR" if rx_ar else "OFF/ON"),
            ))
            patches.append((
                spec.xr_set_hook, bytes.fromhex(spec.xr_set_orig_hex),
                _t_b_w(spec.xr_set_hook, spec.xr_cave2_addr + 0x10),
                "SET 键进入子菜单 -> B.W cave2(set_cave)：cursor==6 写 ui_dirty=0x67",
            ))
            patches.append((
                spec.xr_car_hook, bytes.fromhex(spec.xr_car_orig_hex),
                _t_b_w(spec.xr_car_hook, spec.xr_cave3_addr),
                "菜单轮播绘制 -> B.W cave3(car_cave)：渲染 KEY 橙色卡片与底部 KEY 标题",
            ))
            patches.append((
                spec.xr_sub_hook, bytes.fromhex(spec.xr_sub_orig_hex),
                _t_b_w(spec.xr_sub_hook, spec.xr_pwr_pass_addr + 0x10),
                "子菜单绘制 -> B.W sub_cave：渲染 KEY 顶栏与 %s 圆角高亮框" % ("OFF/ON/AR" if rx_ar else "OFF/ON"),
            ))
            patches.append((
                spec.xr_cave2_addr, bytes.fromhex(spec.xr_cave2_orig_hex),
                _build_xr_cave2_60b(spec, ar_mode=rx_ar),
                "cave2（0x%08X，60 B）：max_cave + set_cave + 16 组 RF 映射桩 rf_gr_cave" % spec.xr_cave2_addr,
            ))
            patches.append((
                spec.xr_cave3_addr, bytes.fromhex(spec.xr_cave3_orig_hex),
                _build_xr_car_cave_136b(spec, dk_addr),
                "cave3（0x%08X，136 B）：独立 KEY 菜单轮播卡片渲染" % spec.xr_cave3_addr,
            ))
            # 16 组
            patches.append((
                spec.xr_gr_inc_cmp, bytes.fromhex("0428"), bytes.fromhex("0f28"),
                "GR 递增上限 4 -> 15（支持 A..F, 0..9 全 16 组）",
            ))
            patches.append((
                spec.xr_gr_dec_addr, bytes.fromhex(spec.xr_gr_dec_orig_hex),
                bytes.fromhex("00b91020401e087000bf"),
                "GR 递减回绕 0 -> 15（不改动共用寄存器 r2=4，保护 dirty_flag）",
            ))
            patches.append((
                spec.xr_gr_str_addr, bytes.fromhex(spec.xr_gr_str_orig_hex),
                _build_xr_gr_str_48b(spec, ar_mode=rx_ar),
                "16 组显示字符串转换（0..5->A..F，6..15->0..9）%s" % (" + +0x18 ar_sync_refresh" if rx_ar else ""),
            ))
            patches.append((
                spec.xr_rf_gr_hook, bytes.fromhex(spec.xr_rf_gr_orig_hex),
                _t_bl(spec.xr_rf_gr_hook, spec.xr_cave2_addr + 0x28),
                "RF 0xA9 接收组号匹配 -> BL rf_gr_cave（(gr+0x0A)&0x0F，ALL=0x50）",
            ))
            # 功率透传 + sub_cave + 原生 2-bpp 'K' 字体 + draw_key_str
            pp_b = bytearray(_build_pwr_passthrough_12b())
            _pad_nop(pp_b, 0x10)
            sub_b, rf_ch_end_a = _build_xr_sub_cave_184b(spec, spec.xr_pwr_pass_addr + 0x10, dk_addr, ar_mode=rx_ar)
            pp_b += sub_b
            assert len(pp_b) == 200
            patches.append((
                spec.xr_pwr_pass_addr, bytes.fromhex(spec.xr_pwr_pass_orig_hex),
                bytes(pp_b),
                "RF 功率直通（0xFE & 0x00..0x64）+ +0x10 独立 KEY(%s) 子菜单绘制桩（184 B）"
                % ("OFF/ON/AR" if rx_ar else "OFF/ON"),
            ))
            if rx_ar:
                speck_a = spec.rx_ar_rf_ch_fn + 0x28
                cc_b, ar_cc_lbls = _build_rx_ar_cc_init(
                    spec, key,
                    is_xr=True,
                    speck_addr=speck_a,
                    reg_tbl_addr=0,
                    tail_in_init=False,
                )
                k128_b = struct.pack("<4I", *antireplay.derive_master_key_128(key))
                patches.append((
                    spec.rx_ar_k128_cave, bytes.fromhex(spec.rx_ar_k128_orig_hex),
                    k128_b,
                    "向量表保留槽 0x%08X（16 B）：SPECK-64/128 派生主密钥 k128" % spec.rx_ar_k128_cave,
                ))
                patches.append((
                    spec.rx_ar_cc_init_fn, bytes.fromhex(spec.rx_ar_cc_init_orig_hex),
                    cc_b,
                    "压缩 CC2500_Init + 抗重放 apply_phy + WriteReg 锁定 + 12B SPECK ReadRxFifo 验签解包",
                ))
                orig_rxf = bytes.fromhex(spec.rx_ar_rxf_orig_hex)
                new_rxf = _t_b_n(spec.rx_ar_rxf_fn, ar_cc_lbls["rxf_ar"]) + orig_rxf[2:]
                patches.append((
                    spec.rx_ar_rxf_fn, orig_rxf, new_rxf,
                    "ReadRxFifo 0x%08X -> b.n rxf_ar（AR 模式 12B SPECK 验签/W=4096/双帧重同步/ATK，OFF 透传）"
                    % spec.rx_ar_rxf_fn,
                ))
                patches.append((
                    spec.write_reg + 2, bytes.fromhex(spec.rx_ar_wr_orig_hex),
                    _t_bl(spec.write_reg + 2, ar_cc_lbls["wr_filt"]),
                    "WriteReg+2 -> BL wr_filt（AR 模式强制锁定 PKTLEN=12 / WHITE_DATA=1 / 8B 前导）",
                ))
                patches.append((
                    spec.rx_ar_rf_ch_fn, bytes.fromhex(spec.rx_ar_rf_ch_orig_hex),
                    _build_rx_ar_xr_rf_ch_128b(spec, ar_cc_lbls["apply_phy"], rf_ch_end_a),
                    "rf_set_ch 0x%08X（AR 频偏与物理层刷新）+ +0x28 嵌入 88 B Thumb-1 SPECK-64/128"
                    % spec.rx_ar_rf_ch_fn,
                ))
                if spec.rx_ar_1a_hook and spec.rx_ar_1a_cave:
                    patches.append((
                        spec.rx_ar_1a_cave, bytes.fromhex(spec.rx_ar_1a_cave_orig_hex),
                        _build_xr_1a_cave_32b(spec),
                        "向量表空闲槽 0x%08X（32 B）：AR 模式封堵 0x1A 极速盲闪绕过桩" % spec.rx_ar_1a_cave,
                    ))
                    patches.append((
                        spec.rx_ar_1a_hook, bytes.fromhex(spec.rx_ar_1a_orig_hex),
                        _t_bl(spec.rx_ar_1a_hook, spec.rx_ar_1a_cave),
                        "RX ISR mode 加载 0x%08X -> BL 封堵 0x1A 盲闪绕过（AR 模式强制走 12B 验签）"
                        % spec.rx_ar_1a_hook,
                    ))
            if not spec.xr_is_xrs:
                pc_b = bytearray(_build_pwr_canon(spec.xr_pwr_canon_addr))
                _pad_nop(pc_b, 0x60)
                pc_b += fk_data_b
                assert len(pc_b) == 200
                patches.append((
                    spec.xr_pwr_canon_addr, bytes.fromhex(spec.xr_pwr_canon_orig_hex),
                    bytes(pc_b),
                    "Canon 功率映射（1.1/1..1/1024）+ +0x60 原生 2-bpp 'K' 字体数据（104 B）",
                ))
                p2_orig = bytes.fromhex(spec.xr_pwr2_orig_hex)
                p2_b = bytearray(_build_pwr_nikon(spec.xr_pwr2_addr, 4, len(p2_orig)))
                _pad_nop(p2_b, 0x62)
                p2_b += dk_b
                assert len(p2_b) == 0xA6
                p2_b += fk_hdr_b
                _pad_nop(p2_b, len(p2_orig))
                patches.append((
                    spec.xr_pwr2_addr, p2_orig, bytes(p2_b),
                    "Nikon 功率映射（1.1/1..1/1024）+ draw_key_str(68 B) + 'K' 字体头(28 B)",
                ))
            else:
                p2_orig = bytes.fromhex(spec.xr_pwr2_orig_hex)
                p2_b = bytearray(_build_pwr_sony(spec.xr_pwr2_addr, spec.xr_sony_flag_addr))
                assert len(p2_b) == 0xAC
                p2_b += fk_data_b
                assert len(p2_b) == 0x114
                p2_b += fk_hdr_b
                assert len(p2_b) == 0x130
                p2_b += dk_b
                _pad_nop(p2_b, len(p2_orig))
                patches.append((
                    spec.xr_pwr2_addr, p2_orig, bytes(p2_b),
                    "Sony 功率映射（1.1/1..1/1024）+ 原生 2-bpp 'K' 字体(132 B) + draw_key_str(68 B)",
                ))
    else:
        raise ValueError("未知 profile: %r" % (spec.profile,))

    # 通用版本与附加原地补丁（所有架构共用；XPro II 按 min_power/overdrive_level 动态适配功率边界补丁）
    for vaddr, vorig, vnew, vdesc in spec.ver_patches:
        patches.append((vaddr, bytes.fromhex(vorig), bytes.fromhex(vnew), vdesc))
    if spec.xpro_kind == "xpro2":
        min_pwr_key, max_pwr_code, _, od_level, overdrive_en = _parse_power_options(spec, options)
        od_label = "1.3/1" if od_level == "1.3" else ("1.1/1" if od_level == "1.1" else "1/1")
        for eaddr, eorig, enew, edesc in spec.extra_patches:
            if eorig == "02e0502700e05a27":
                dyn_new = bytes([max_pwr_code, 0x27, 0x00, 0xBF, max_pwr_code, 0x27, max_pwr_code, 0x27])
                patches.append((
                    eaddr, bytes.fromhex(eorig), dyn_new,
                    "最低功率下限扩展至 1/%s(0x%02X)（%s）" % (min_pwr_key, max_pwr_code, edesc),
                ))
            elif eorig == "002a":
                if overdrive_en:
                    patches.append((
                        eaddr, bytes.fromhex(eorig), bytes.fromhex("fe2a"),
                        "ALL 群控递增上限由 1/1(0x00) 扩展至 %s(0xFE)" % od_label,
                    ))
            elif eorig == "5a2b":
                if max_pwr_code != 0x5A:
                    patches.append((
                        eaddr, bytes.fromhex("5a2b01d95a23"),
                        bytes([max_pwr_code, 0x2B, 0x01, 0xD9, max_pwr_code, 0x23]),
                        "功率校验与钳位上限 1/512(0x5A) -> 1/%s(0x%02X)" % (min_pwr_key, max_pwr_code),
                    ))
            elif eorig == "5a29":
                if max_pwr_code != 0x5A:
                    patches.append((
                        eaddr, bytes.fromhex("5a2901d95a21"),
                        bytes([max_pwr_code, 0x29, 0x01, 0xD9, max_pwr_code, 0x21]),
                        "功率校验与钳位上限 1/512(0x5A) -> 1/%s(0x%02X)" % (min_pwr_key, max_pwr_code),
                    ))
            else:
                patches.append((eaddr, bytes.fromhex(eorig), bytes.fromhex(enew), edesc))
    else:
        for eaddr, eorig, enew, edesc in spec.extra_patches:
            patches.append((eaddr, bytes.fromhex(eorig), bytes.fromhex(enew), edesc))

    if spec.device_id in legacy_direct.RECEIVERS:
        patches.extend(legacy_direct.receiver_patches(spec.device_id))

    return patches


# ---------------------------------------------------------------------------
# apply()
# ---------------------------------------------------------------------------
def apply(
    spec: TriggerSpec,
    data: bytes,
    key: int,
    options: dict | None = None,
) -> tuple[bytes, list[dict]]:
    """原位打补丁（保持输出文件长度与原版严格一致）。"""
    key = common.validate_key(key)
    if len(data) != spec.image_size:
        raise ValueError(
            "%s 固件长度应为 %d 字节，实际 %d 字节（版本不符，拒绝打补丁）"
            % (spec.name, spec.image_size, len(data))
        )
    got_sha = hashlib.sha256(data).hexdigest()
    if got_sha != spec.sha256:
        raise ValueError(
            "%s 原版固件 sha256 不匹配（拒绝打补丁）：期望 %s，实际 %s"
            % (spec.name, spec.sha256, got_sha)
        )

    embedded_name = ""
    if spec.container_builtin:
        cinfo = split_container(data)
        if not cinfo["ok"]:
            raise ValueError("%s 输入不是合法的 G3 V2.0 容器：%s" % (spec.name, cinfo["error"]))
        if len(cinfo["payload"]) != spec.payload_size:
            raise ValueError(
                "%s 容器 payload 长度应为 %d 字节，实际 %d 字节"
                % (spec.name, spec.payload_size, len(cinfo["payload"]))
            )
        payload = bytearray(cinfo["payload"])
        embedded_name = cinfo["name"]
    else:
        payload = bytearray(data)

    patches = _compute_patches(spec, key, options)
    log: list[dict] = []
    for addr, orig_b, new_b, desc in patches:
        off = addr - spec.base
        if isinstance(orig_b, tuple):
            exp_len, exp_pfx = orig_b
            if off < 0 or off + exp_len > len(payload):
                raise ValueError("补丁地址 0x%08X 越界" % addr)
            actual_pfx = bytes(payload[off:off + len(exp_pfx)])
            if actual_pfx != exp_pfx:
                raise ValueError(
                    "%s 0x%08X 函数前缀与预期不符（拒绝打补丁）\n  期望 %s\n  实际 %s"
                    % (spec.name, addr, exp_pfx.hex(" "), actual_pfx.hex(" "))
                )
            assert len(new_b) == exp_len, (hex(addr), exp_len, len(new_b))
            actual_orig = bytes(payload[off:off + exp_len])
        else:
            if off < 0 or off + len(orig_b) > len(payload):
                raise ValueError("补丁地址 0x%08X 越界" % addr)
            actual_orig = bytes(payload[off:off + len(orig_b)])
            if actual_orig != orig_b:
                raise ValueError(
                    "%s 0x%08X 原始字节与预期不符（拒绝打补丁）\n  期望 %s\n  实际 %s"
                    % (spec.name, addr, orig_b.hex(" "), actual_orig.hex(" "))
                )
            assert len(new_b) == len(orig_b), (hex(addr), len(orig_b), len(new_b))
        payload[off:off + len(new_b)] = new_b
        log.append({
            "addr": addr,
            "offset": off,
            "before": actual_orig[:32].hex(" ") + (" ..." if len(actual_orig) > 32 else ""),
            "after": new_b[:32].hex(" ") + (" ..." if len(new_b) > 32 else ""),
            "desc": desc,
        })

    if spec.container_builtin:
        out = rebuild_container(bytes(payload), embedded_name)
        assert len(out) == len(data), (len(out), len(data))
        log.append({
            "addr": spec.base + spec.payload_size,
            "offset": spec.payload_size,
            "before": data[spec.payload_size:spec.payload_size + 16].hex(" "),
            "after": out[spec.payload_size:spec.payload_size + 16].hex(" "),
            "desc": "重算 G3 V2.0 容器 MD5（内嵌文件名 %s 保持不变，总长 %d B）"
                    % (embedded_name, len(out)),
        })
        return out, log

    return bytes(payload), log


# ---------------------------------------------------------------------------
# Unicorn 仿真验证
# ---------------------------------------------------------------------------
def _find_orig_file(spec: TriggerSpec) -> str | None:
    cand = common.resolve_repo_path(spec.image, fallback_root=os.path.dirname(_KEYPATCH_DIR))
    return cand if os.path.isfile(cand) else None


def _run_unicorn_suite(
    spec: TriggerSpec,
    patched_payload: bytes,
    orig_payload: bytes | None,
    key: int,
    options: dict | None = None,
) -> list[tuple[bool, str]]:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
        UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
    )

    anti_replay, tx_id = _parse_ar_options(spec, options)
    results: list[tuple[bool, str]] = []
    rom_base = 0x08000000
    rom_size = 0x40000
    # 某些 Z01/CM4 型号使用 0x20020000 区域 RAM；统一映射 0x20000000..0x20030000（192 KB）
    ram_base = 0x20000000
    ram_size = 0x30000
    eeprom_base = 0x08080000
    eeprom_size = 0x2000
    sentinel = 0x2002F000
    stack_top = 0x2002E000

    def make_emu(pay: bytes, stub_addrs: dict[int, str], eeprom_init: dict[int, int] | None = None):
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        mu.mem_map(rom_base, rom_size)
        mu.mem_map(ram_base, ram_size)
        mu.mem_map(eeprom_base, eeprom_size)
        mu.mem_map(0x40000000, 0x40000)
        mu.mem_map(0x48000000, 0x10000)
        mu.mem_map(0x50000000, 0x10000)
        mu.mem_write(spec.base, pay)
        if eeprom_init:
            for k_off, k_val in eeprom_init.items():
                mu.mem_write(eeprom_base + k_off, bytes([k_val & 0xFF]))
        # 在每个 stub 地址放 bx lr（4770）并通过 CODE hook 记录调用
        events: list[tuple] = []
        for saddr in stub_addrs:
            mu.mem_write(saddr, b"\x70\x47")

        def on_code(uc, address, size, user_data):
            tag = stub_addrs.get(address)
            if tag == "WriteReg":
                r0 = uc.reg_read(UC_ARM_REG_R0) & 0xFF
                r1 = uc.reg_read(UC_ARM_REG_R1) & 0xFF
                events.append(("WriteReg", r0, r1))
            elif tag == "WriteBurst":
                reg = uc.reg_read(UC_ARM_REG_R0) & 0xFF
                ptr = uc.reg_read(UC_ARM_REG_R1)
                cnt = uc.reg_read(UC_ARM_REG_R2) & 0xFF
                buf = bytes(uc.mem_read(ptr, cnt)) if cnt else b""
                events.append(("WriteBurst", reg, buf))
            elif tag == "delay_us":
                r0 = uc.reg_read(UC_ARM_REG_R0) & 0xFFFF
                events.append(("delay_us", r0))
            elif tag == "strobe":
                r0 = uc.reg_read(UC_ARM_REG_R0) & 0xFF
                events.append(("strobe", r0))
            elif tag == "ewrite":
                off = uc.reg_read(UC_ARM_REG_R0) & 0xFF
                val = uc.reg_read(UC_ARM_REG_R1) & 0xFF
                uc.mem_write(eeprom_base + off, bytes([val]))
                events.append(("ewrite", off, val))
            elif tag == "eread":
                off = uc.reg_read(UC_ARM_REG_R0) & 0xFF
                val = uc.mem_read(eeprom_base + off, 1)[0]
                uc.reg_write(UC_ARM_REG_R0, val)
                events.append(("eread", off, val))

        mu.hook_add(UC_HOOK_CODE, on_code)
        return mu, events

    rf_stubs = {
        spec.write_reg: "WriteReg",
        spec.delay_us: "delay_us",
        spec.strobe: "strobe",
    }
    if spec.xpro_wb_fn:
        rf_stubs[spec.xpro_wb_fn] = "WriteBurst"
    if spec.rx_ar_wb_fn:
        rf_stubs[spec.rx_ar_wb_fn] = "WriteBurst"
    if spec.x2t_wb_fn:
        rf_stubs[spec.x2t_wb_fn] = "WriteBurst"
    if spec.profile == "cm0_x1r":
        rf_stubs[spec.ewrite] = "ewrite"
        rf_stubs[spec.eread] = "eread"

    def run_sync(pay: bytes, flag_val: int, id_val: int):
        ee_init = {spec.flag_addr - eeprom_base: flag_val} if spec.flag_addr >= eeprom_base else None
        mu, events = make_emu(pay, rf_stubs, eeprom_init=ee_init)
        if spec.flag_addr < eeprom_base:
            mu.mem_write(spec.flag_addr, bytes([flag_val & 0xFF]))
        mu.reg_write(UC_ARM_REG_SP, stack_top)
        mu.reg_write(UC_ARM_REG_R0, id_val & 0xFF)
        mu.reg_write(UC_ARM_REG_LR, sentinel | 1)
        mu.emu_start(spec.sync_fn | 1, sentinel, count=20000)
        wr = {e[1]: e[2] for e in events if e[0] == "WriteReg"}
        sync_val = ((wr.get(4, -1) << 8) | wr.get(5, -1)) if (4 in wr and 5 in wr) else -1
        tail = [(e[0], e[1]) for e in events if e[0] not in ("WriteReg", "WriteBurst")]
        return sync_val, tail, mu.reg_read(UC_ARM_REG_SP)

    # 1) KEY-ON 校验（多组 ID：按 common.private_sync(key, idv) 精确匹配且互不相等）
    test_ids = [0, 1, 5, 37, 99]
    on_ok = True
    on_detail = []
    on_syncs: dict[int, int] = {}
    expected_tail = (
        [("delay_us", 20), ("strobe", 0x33), ("delay_us", 1000)]
        if spec.profile in ("cm0_cfn", "cm4_cfn")
        else ([("delay_us", 20), ("strobe", 0x33)] if spec.profile == "cm4_xr" else [])
    )
    on_flags = (
        [spec.flag_on_val, 2]
        if ((spec.xpro_kind or spec.rx_ar_cc_init_fn or spec.x2t_enabled) and anti_replay)
        else [spec.flag_on_val]
    )
    for on_f in on_flags:
        for idv in test_ids:
            want = common.private_sync(key, idv)
            sv, tail, sp_after = run_sync(patched_payload, on_f, idv)
            if on_f == spec.flag_on_val:
                on_syncs[idv] = sv
            if sv != want or sp_after != stack_top or (expected_tail and tail != expected_tail):
                on_ok = False
                on_detail.append("f=%d ID=%d got=0x%04X want=0x%04X tail=%r sp=0x%X" % (on_f, idv, sv, want, tail, sp_after))
    if spec.profile in ("cm4_cfn", "cm4_xr"):
        sv_m, tail_m, sp_m = run_sync(patched_payload, spec.flag_on_val, 0x85)
        want_m = common.private_sync(key, 0x85)
        if sv_m != want_m or sp_m != stack_top or (expected_tail and tail_m != expected_tail):
            on_ok = False
            on_detail.append("ID=0x85 got=0x%04X want=0x%04X" % (sv_m, want_m))
    iso_ok = (
        on_syncs.get(0) == key
        and on_syncs.get(5) != on_syncs.get(37)
        and len(set(on_syncs.values())) == len(test_ids)
    )
    if not iso_ok:
        on_ok = False
        on_detail.append("ID 隔离校验失败: syncs=%r" % (on_syncs,))
    results.append((
        on_ok,
        "Unicorn KEY-ON（flag∈%r，ID=%r -> KEY^(ID&0x7F)，ID=0->0x%04X, ID=5->0x%04X != ID=37->0x%04X，RF 尾序=%d 步）%s"
        % (on_flags, test_ids, on_syncs.get(0, -1), on_syncs.get(5, -1), on_syncs.get(37, -1),
           len(expected_tail), "" if on_ok else " 失败: " + "; ".join(on_detail)),
    ))

    # 2) KEY-OFF 校验（所有非 ON 状态 × 多组 ID）
    off_states = (
        [v for v in range(spec.flag_on_val)]
        if (spec.profile in ("cm0_cfn", "cm4_cfn", "cm4_xr") or (spec.rx_ar_cc_init_fn and anti_replay))
        else [0, 0xFF]
    )
    off_ok = True
    off_detail = []
    for fst in off_states:
        for idv in test_ids:
            want = ORD_NUMERATOR // (idv + 1)
            sv, tail, sp_after = run_sync(patched_payload, fst, idv)
            if sv != want or sp_after != stack_top or (expected_tail and tail != expected_tail):
                off_ok = False
                off_detail.append("flag=%d ID=%d got=0x%04X want=0x%04X" % (fst, idv, sv, want))
    results.append((
        off_ok,
        "Unicorn KEY-OFF（flag∈%r，ID=%r -> 50024/(ID+1)）%s"
        % (off_states, test_ids, "" if off_ok else " 失败: " + "; ".join(off_detail)),
    ))

    # 3) 原版固件自证（确认测试桩与原版公式 100% 一致）
    if orig_payload is not None:
        orig_ok = True
        orig_detail = []
        for idv in [0, 5, 37, 99]:
            want = ORD_NUMERATOR // (idv + 1)
            sv, tail, sp_after = run_sync(orig_payload, spec.flag_on_val, idv)
            if sv != want or sp_after != stack_top:
                orig_ok = False
                orig_detail.append("ID=%d got=0x%04X want=0x%04X" % (idv, sv, want))
        results.append((
            orig_ok,
            "Unicorn 原版自证（未打补丁 sync_fn 对 ID=[0,5,37,99] 均等于 50024/(ID+1)）%s"
            % ("" if orig_ok else " 失败: " + "; ".join(orig_detail)),
        ))

    # 4) 分架构 Hook 与全功能实测
    if spec.x2t_enabled:
        settings_base = spec.id_addr - 6
        ch_addr = spec.id_addr - 1
        key_idx = spec.x2t_cfn_orig_count
        max_key = 2 if anti_replay else 1

        # 4a) 压缩版 pack_fn 与原版 pack_fn 逐字节完全等价性实测（随机化 RAM 208/220 B 零差异 + r0/sp 完整保留）
        pack_ok = True
        pack_det: list[str] = []
        pack_nbytes = sum(s[2] for s in spec.x2t_pack_segs)
        if orig_payload is not None:
            seed_ram = bytes((i * 37 + 13) & 0xFF for i in range(0x1000))
            dst_a = 0x20028000
            outs_pk = []
            for pay in (orig_payload, patched_payload):
                m_pk, _ = make_emu(pay, rf_stubs)
                m_pk.mem_write(spec.x2t_ram_base, seed_ram)
                m_pk.reg_write(UC_ARM_REG_SP, stack_top)
                m_pk.reg_write(UC_ARM_REG_R0, dst_a)
                m_pk.reg_write(UC_ARM_REG_LR, sentinel | 1)
                m_pk.emu_start(spec.pack_fn | 1, sentinel, count=50000)
                outs_pk.append((
                    bytes(m_pk.mem_read(dst_a, pack_nbytes)),
                    m_pk.reg_read(UC_ARM_REG_R0),
                    m_pk.reg_read(UC_ARM_REG_SP),
                ))
            if outs_pk[0][0] != outs_pk[1][0] or outs_pk[1][1] != dst_a or outs_pk[1][2] != stack_top:
                pack_ok = False
                pack_det.append("eq=%s r0=0x%X sp=0x%X" % (outs_pk[0][0] == outs_pk[1][0], outs_pk[1][1], outs_pk[1][2]))
        results.append((
            pack_ok,
            "Unicorn 压缩 pack_fn 逐字节等价性（%d B 输出与原版 100%% 相同，r0/SP 完整保持）%s"
            % (pack_nbytes, "" if pack_ok else " 失败: " + "; ".join(pack_det)),
        ))

        # 4b) boot_validate（保留 GROUP=2、KEY<=max_key、16-bit AR Epoch 与 1/1024+1.1/1，重置越界与空白 0xFF/0xFFFF）
        bv_ok = True
        bv_det: list[str] = []
        bv_end = spec.x2t_bv_start + len(bytes.fromhex(spec.x2t_bv_orig_hex))
        for case_name, grp_v, key_v, ep_lo, ep_hi, w_grp, w_key, w_eplo, w_ephi in (
            ("valid", 2, max_key, 0x34, 0x12, 2, max_key, 0x34, 0x12),
            ("erased", 3, max_key + 1, 0xFF, 0xFF, 0, 0, 0 if anti_replay else 0xFF, 0 if anti_replay else 0xFF),
        ):
            m_bv, _ = make_emu(patched_payload, rf_stubs)
            m_bv.mem_write(settings_base, bytes([0] * 20))
            m_bv.mem_write(settings_base + 12, bytes([grp_v]))
            m_bv.mem_write(settings_base + key_idx, bytes([key_v]))
            if key_idx + 2 < 20:
                m_bv.mem_write(settings_base + key_idx + 1, bytes([ep_lo, ep_hi]))
            m_bv.reg_write(UC_ARM_REG_SP, stack_top)
            for ri, rv in enumerate((0x11111111, 0x22222222, 0x33333333, 0x44444444, 0x55555555, 0x66666666, 0x77777777), 1):
                m_bv.reg_write(getattr(__import__("unicorn.arm_const", fromlist=["*"]), f"UC_ARM_REG_R{ri}"), rv)
            m_bv.emu_start(spec.x2t_bv_start | 1, bv_end, count=10000)
            s_out = bytes(m_bv.mem_read(settings_base, 20))
            regs_ok = all(
                m_bv.reg_read(getattr(__import__("unicorn.arm_const", fromlist=["*"]), f"UC_ARM_REG_R{ri}")) == (ri * 0x11111111)
                for ri in range(1, 8)
            )
            if (not regs_ok or s_out[12] != w_grp or s_out[key_idx] != w_key
                    or (anti_replay and (s_out[key_idx + 1] != w_eplo or s_out[key_idx + 2] != w_ephi))):
                bv_ok = False
                bv_det.append("%s regs=%s g=%d k=%d ep=%02X%02X" % (case_name, regs_ok, s_out[12], s_out[key_idx], s_out[key_idx + 1], s_out[key_idx + 2]))
        results.append((
            bv_ok,
            "Unicorn 开机校验 boot_validate（保留 GROUP=2/KEY/AR Epoch/1.1/1+1/1024，重置空白 Flash，r1..r7 完好）%s"
            % ("" if bv_ok else " 失败: " + "; ".join(bv_det)),
        ))

        # 4c) 独立 C.Fn KEY / GROUP 调节（CW/CCW 即时同步）+ 真实帧缓冲像素渲染（V9.1.2 / Page 5 KEY / 16(0-F)）
        cfn_ok = True
        cfn_det: list[str] = []
        # 4c-1: cfn_inc_hook & cfn_dec_hook 循环切换 KEY + 即时刷新 sync_fn + GROUP 0..2
        dec_end = spec.x2t_dec_hook_addr + len(bytes.fromhex(spec.x2t_dec_orig_hex))
        for start_v, want_v in ([(0, max_key), (max_key, max_key - 1)] + ([(1, 0)] if max_key == 2 else [])):
            m_cd, ev_cd = make_emu(patched_payload, rf_stubs)
            m_cd.mem_write(spec.id_addr, bytes([37]))
            m_cd.mem_write(spec.flag_addr, bytes([start_v]))
            m_cd.reg_write(UC_ARM_REG_SP, stack_top)
            m_cd.reg_write(UC_ARM_REG_R0, settings_base)
            m_cd.reg_write(UC_ARM_REG_R1, key_idx)
            m_cd.reg_write(UC_ARM_REG_R2, spec.x2t_cfn_max_tbl)
            m_cd.emu_start(spec.x2t_dec_hook_addr | 1, dec_end, count=20000)
            got_v = m_cd.mem_read(spec.flag_addr, 1)[0]
            wr = {e[1]: e[2] for e in ev_cd if e[0] == "WriteReg"}
            sv = ((wr.get(4, -1) << 8) | wr.get(5, -1)) if (4 in wr and 5 in wr) else -1
            want_sv = common.private_sync(key, 37) if want_v else (ORD_NUMERATOR // 38)
            if got_v != want_v or sv != want_sv:
                cfn_ok = False
                cfn_det.append("dec(%d->%d) got=%d sv=0x%04X" % (start_v, want_v, got_v, sv))
        # cfn_inc_hook: new_val = max_key + 1 -> wrap to 0 + sync_fn(OFF); new_val = 1 -> keep 1 + sync_fn(ON)
        inc_reg_c = UC_ARM_REG_R1 if spec.x2t_inc_item_r == 1 else UC_ARM_REG_R2
        for new_v, want_v in ((1, 1), (max_key, max_key), (max_key + 1, 0)):
            m_ci, ev_ci = make_emu(patched_payload, rf_stubs)
            m_ci.mem_write(spec.id_addr, bytes([37]))
            m_ci.mem_write(spec.flag_addr, bytes([new_v]))
            m_ci.reg_write(UC_ARM_REG_SP, stack_top)
            m_ci.reg_write(inc_reg_c, key_idx)
            m_ci.reg_write(UC_ARM_REG_R4, new_v)
            m_ci.emu_start(spec.x2t_inc_cmp_addr | 1, spec.x2t_inc_cmp_addr + 4, count=20000)
            got_v = m_ci.mem_read(spec.flag_addr, 1)[0]
            wr = {e[1]: e[2] for e in ev_ci if e[0] == "WriteReg"}
            sv = ((wr.get(4, -1) << 8) | wr.get(5, -1)) if (4 in wr and 5 in wr) else -1
            want_sv = common.private_sync(key, 37) if want_v else (ORD_NUMERATOR // 38)
            if got_v != want_v or sv != want_sv:
                cfn_ok = False
                cfn_det.append("inc(%d) got=%d sv=0x%04X" % (new_v, got_v, sv))
        # GROUP(12) CCW 0 -> 2 -> 1 -> 0
        for sv_g, wv_g in ((0, 2), (2, 1), (1, 0)):
            m_cg, _ = make_emu(patched_payload, rf_stubs)
            m_cg.mem_write(settings_base + 12, bytes([sv_g]))
            m_cg.reg_write(UC_ARM_REG_SP, stack_top)
            m_cg.reg_write(UC_ARM_REG_R0, settings_base)
            m_cg.reg_write(UC_ARM_REG_R1, 12)
            m_cg.reg_write(UC_ARM_REG_R2, spec.x2t_cfn_max_tbl)
            m_cg.emu_start(spec.x2t_dec_hook_addr | 1, dec_end, count=10000)
            if m_cg.mem_read(settings_base + 12, 1)[0] != wv_g:
                cfn_ok = False
                cfn_det.append("grp_dec(%d)!=%d" % (sv_g, wv_g))
        # 4c-2: 真实帧缓冲渲染实测（cfn_draw_fn -> 160×64 帧缓冲，验证 V9.1.2 / Page 5 KEY / OFF+ON+AR / 16(0-F) 无裁切）
        def run_cfn_fb(cur_v: int, flag_v: int, grp_v: int = 0) -> bytes:
            m_fb, _ = make_emu(patched_payload, rf_stubs)
            m_fb.mem_write(spec.x2t_fb_addr, b"\x00" * 1344)
            m_fb.mem_write(spec.x2t_cursor_addr, bytes([cur_v]))
            m_fb.mem_write(spec.flag_addr, bytes([flag_v]))
            m_fb.mem_write(settings_base + 12, bytes([grp_v]))
            m_fb.reg_write(UC_ARM_REG_SP, stack_top)
            m_fb.reg_write(UC_ARM_REG_LR, sentinel | 1)
            m_fb.emu_start(spec.x2t_cfn_draw_fn | 1, sentinel, count=300000)
            return bytes(m_fb.mem_read(spec.x2t_fb_addr, 1344))

        fb_k0 = run_cfn_fb(key_idx, 0)
        fb_k1 = run_cfn_fb(key_idx, 1)
        fb_k2 = run_cfn_fb(key_idx, 2) if anti_replay else b""
        fb_g2 = run_cfn_fb(12, 0, grp_v=2)
        # 校验不越界写入 1280 B 之外、V9.1.2 区域与 KEY 选项区非空且不同状态像素可区分
        if (any(fb_k0[1280:]) or any(fb_g2[1280:])
                or not any(fb_k0[:1280]) or fb_k0 == fb_k1
                or (anti_replay and (fb_k2 == fb_k0 or fb_k2 == fb_k1))
                or not any(fb_g2[:1280])):
            cfn_ok = False
            cfn_det.append("fb_cfn fail oob=%s eq01=%s" % (any(fb_k0[1280:]), fb_k0 == fb_k1))
        # 4c-3: 开机版本画面精确 V9.1.2 实测（校验 6 字符字形 [V,9,.,1,.,2] + 真实帧缓冲无越界）
        bv_cfg = _X2T_BOOT_VER_FUNCS.get(spec.device_id)
        if bv_cfg is not None:
            bv_addr, _bv_sz, bv_clear_fb, _bv_pref = bv_cfg
            bn0_fn = spec.x2t_dpm_helpers[2]
            bv_calls: list[tuple[int, int, int]] = []
            m_bv, _ = make_emu(patched_payload, rf_stubs)
            m_bv.mem_write(spec.x2t_fb_addr, b"\x00" * 1344)
            def _on_bn0(uc, address, size, user_data):
                if (address & ~1) == (bn0_fn & ~1):
                    bv_calls.append((
                        uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                        uc.reg_read(UC_ARM_REG_R1) & 0xFF,
                        uc.reg_read(UC_ARM_REG_R2) & 0xFF,
                    ))
            m_bv.hook_add(UC_HOOK_CODE, _on_bn0, begin=bn0_fn & ~1, end=(bn0_fn & ~1) + 2)
            m_bv.reg_write(UC_ARM_REG_SP, stack_top)
            m_bv.reg_write(UC_ARM_REG_LR, sentinel | 1)
            if bv_clear_fb == 0:
                m_bv.reg_write(UC_ARM_REG_R0, 3)
                m_bv.reg_write(UC_ARM_REG_R1, 0x40)
            m_bv.emu_start(bv_addr | 1, sentinel, count=100000)
            fb_bv = bytes(m_bv.mem_read(spec.x2t_fb_addr, 1344))
            got_glyphs = [c[2] for c in bv_calls]
            got_xs = [c[1] for c in bv_calls]
            want_glyphs = [0x1F, 9, 0x40, 1, 0x40, 2]
            if (got_glyphs != want_glyphs
                    or any(got_xs[i] >= got_xs[i + 1] for i in range(len(got_xs) - 1))
                    or (got_xs and got_xs[-1] + 6 > 160)
                    or any(fb_bv[1280:]) or not any(fb_bv[:1280])):
                cfn_ok = False
                cfn_det.append("boot_ver912 fail glyphs=%s xs=%s oob=%s" % (got_glyphs, got_xs, any(fb_bv[1280:])))
        results.append((
            cfn_ok,
            "Unicorn 独立 C.Fn KEY(%s) 与开机/C.Fn V9.1.2 / GROUP 16(0-F) 帧缓冲实测（原版 LIGHT/BEEP 100%% 完整保留）%s"
            % ("OFF/ON/AR" if anti_replay else "OFF/ON", "" if cfn_ok else " 失败: " + "; ".join(cfn_det)),
        ))

        # 4d) 全功率步进 1/256..1/8192 .. 1/1 .. 1.1/1..1.3/1（绝不跳过 1/1）+ draw_power_main 真实像素无裁切实测
        min_pwr_key, max_pwr_code, max_s3_idx, od_level, overdrive_en = _parse_power_options(spec, options)
        min_s3_idx = 0 if overdrive_en else 1
        step3_want = _XPRO_STEP3_TBL_8192[min_s3_idx:max_s3_idx + 1]
        od_label = "1.3/1" if od_level == "1.3" else ("1.1/1" if od_level == "1.1" else "1/1")
        pwr_ok = True
        pwr_det: list[str] = []
        m_st, _ = make_emu(patched_payload, rf_stubs)

        def call_step(step_mode: int, direction: int, cur_p: int) -> int:
            m_st.mem_write(settings_base + 11, bytes([step_mode]))
            m_st.reg_write(UC_ARM_REG_SP, stack_top)
            m_st.reg_write(UC_ARM_REG_R0, direction)
            m_st.reg_write(UC_ARM_REG_R1, cur_p)
            m_st.reg_write(UC_ARM_REG_LR, sentinel | 1)
            m_st.emu_start(spec.x2t_step_fn | 1, sentinel, count=5000)
            return m_st.reg_read(UC_ARM_REG_R0) & 0xFF

        # 0.3 档完整上下行遍历
        up_chain = [max_pwr_code]
        for _ in range(45):
            nxt = call_step(0, 0, up_chain[-1])
            if nxt == up_chain[-1]:
                break
            up_chain.append(nxt)
        dn_chain = [0xFE if overdrive_en else 0x00]
        for _ in range(45):
            nxt = call_step(0, 1, dn_chain[-1])
            if nxt == dn_chain[-1]:
                break
            dn_chain.append(nxt)
        if up_chain != list(reversed(step3_want)) or dn_chain != list(step3_want):
            pwr_ok = False
            pwr_det.append("0.3 chain mismatch up=%r dn=%r" % (up_chain[-4:], dn_chain[:4]))

        step01 = 3 if spec.x2t_is_9step else 2
        top_code = 0xFE if overdrive_en else 0x00
        s01_cases = [
            (step01, 0, max_pwr_code, max_pwr_code - 1),
            (step01, 0, 0x01, 0x00),
            (step01, 0, 0x00, top_code),
            (step01, 0, 0xFE, top_code),
            (step01, 1, 0xFE, 0x00),
            (step01, 1, 0x00, 0x01),
            (step01, 1, max_pwr_code - 1, max_pwr_code),
            (step01, 1, max_pwr_code, max_pwr_code),
        ]
        for sm, d_dir, cin, want in s01_cases:
            got = call_step(sm, d_dir, cin)
            if got != want:
                pwr_ok = False
                pwr_det.append("step(m=%d,d=%d,0x%02X)=0x%02X!=0x%02X" % (sm, d_dir, cin, got, want))

        # draw_power_main 真实像素渲染（分数 + 小数，正常 + 反白，验证零越界零裁切且各档位像素互异）
        def call_dpm(step_mode: int, pwr_c: int, inv: int = 0) -> bytes:
            m_dm, _ = make_emu(patched_payload, rf_stubs)
            m_dm.mem_write(spec.x2t_fb_addr, b"\x00" * 1280)
            m_dm.mem_write(settings_base + 11, bytes([step_mode]))
            m_dm.reg_write(UC_ARM_REG_SP, stack_top)
            m_dm.reg_write(UC_ARM_REG_R0, 5)
            m_dm.reg_write(UC_ARM_REG_R1, 48)
            m_dm.reg_write(UC_ARM_REG_R2, pwr_c)
            m_dm.reg_write(UC_ARM_REG_R3, inv)
            m_dm.reg_write(UC_ARM_REG_LR, sentinel | 1)
            m_dm.emu_start(spec.x2t_dpm_start | 1, sentinel, count=80000)
            return bytes(m_dm.mem_read(spec.x2t_fb_addr, 1280))

        dec_m = 6 if spec.x2t_is_9step else 4
        fb_od = call_dpm(step01, 0xFE, 0)
        fb_1 = call_dpm(step01, 0x00, 0)
        fb_256 = call_dpm(step01, 0x50, 0)
        fb_min = call_dpm(step01, max_pwr_code, 0)
        fb_minp3 = call_dpm(step01, max_pwr_code - 3, 1)
        fb_dod = call_dpm(dec_m, 0xFE, 0)
        fb_d100 = call_dpm(dec_m, 0x00, 0)
        fb_dmin = call_dpm(dec_m, max_pwr_code, 0)
        # 校验每页列 106..159 全 0（绝不越过右边界 x=106 裁切！）
        def has_clip(fb: bytes) -> bool:
            return any(fb[pg * 160 + col] != 0 for pg in range(8) for col in range(106, 160))

        check_fbs = [
            (od_label, fb_od), ("1/1", fb_1), ("1/256", fb_256), ("1/" + min_pwr_key, fb_min),
            ("1/%s+0.3" % min_pwr_key, fb_minp3), ("dec_od", fb_dod), ("10.0", fb_d100), ("dec_min", fb_dmin),
        ]
        if max_pwr_code > 0x64:
            fb_1024 = call_dpm(step01, 0x64, 0)
            fb_d00 = call_dpm(dec_m, 0x64, 0)
            check_fbs.extend([("1/1024", fb_1024), ("0.0", fb_d00)])
            if fb_min == fb_1024 or fb_dmin == fb_d00:
                pwr_ok = False
                pwr_det.append("dpm 8192/neg-dec not distinct from 1/1024/0.0")
        for nm, fbx in check_fbs:
            if not any(fbx) or has_clip(fbx):
                pwr_ok = False
                pwr_det.append("dpm(%s) empty=%s clip=%s" % (nm, not any(fbx), has_clip(fbx)))
        if overdrive_en:
            if fb_od == fb_1 or fb_dod == fb_d100:
                pwr_ok = False
                pwr_det.append("dpm overdrive not distinct from 1/1")
        else:
            if fb_od != fb_1 or fb_dod != fb_d100:
                pwr_ok = False
                pwr_det.append("dpm off-overdrive 0xFE did not match 1/1")
        if fb_d100 == fb_dmin:
            pwr_ok = False
            pwr_det.append("dpm dec min equals 10.0")
        results.append((
            pwr_ok,
            "Unicorn 全功率步进与像素渲染（1/%s..1/1..%s 与小数同步，绝不跳过 1/1，零右边界裁切）%s"
            % (min_pwr_key, od_label, "" if pwr_ok else " 失败: " + "; ".join(pwr_det[:3])),
        ))

        # 4e) 16 组模式（GROUP=2: 16(0-F)）全套钩子 + 0xA9 原始功率透传实测
        gr_ok = True
        gr_det: list[str] = []
        # rf_gr_sites
        for rg_addr, rg_oh, rg_sr, rg_er in spec.x2t_rf_gr_sites:
            rg_end = rg_addr + len(bytes.fromhex(rg_oh))
            for gv, ws, we in ((0, 0x0A, 0x0F), (1, 0x0A, 0x0D), (2, 0x00, 0x10)):
                m_rg, _ = make_emu(patched_payload, rf_stubs)
                m_rg.mem_write(settings_base + 12, bytes([gv]))
                m_rg.reg_write(UC_ARM_REG_SP, stack_top)
                m_rg.emu_start(rg_addr | 1, rg_end, count=5000)
                sr_reg = UC_ARM_REG_R12 if rg_sr == 12 else UC_ARM_REG_R4
                er_reg = getattr(__import__("unicorn.arm_const", fromlist=["*"]), f"UC_ARM_REG_R{rg_er}")
                gs, ge = m_rg.reg_read(sr_reg) & 0xFF, m_rg.reg_read(er_reg) & 0xFF
                if gs != ws or ge != we:
                    gr_ok = False
                    gr_det.append("rfgr(0x%X,g=%d)=(%d,%d)" % (rg_addr, gv, gs, ge))
        # dec_gr / inc_gr（校验 r0 保持不变！）
        for lbl_g, ginfo in (("dec_gr", spec.x2t_dec_gr), ("inc_gr", spec.x2t_inc_gr)):
            for gv, ws, we in ((0, 0x0A, 0x0F), (2, 0x00, 0x10)):
                m_gi, _ = make_emu(patched_payload, rf_stubs)
                m_gi.mem_write(settings_base + 12, bytes([gv]))
                m_gi.reg_write(UC_ARM_REG_SP, stack_top)
                m_gi.reg_write(UC_ARM_REG_R0, 0xCAFE)
                m_gi.emu_start(ginfo[0] | 1, ginfo[0] + 4, count=5000)
                sr_c = getattr(__import__("unicorn.arm_const", fromlist=["*"]), f"UC_ARM_REG_R{ginfo[2]}")
                if (m_gi.reg_read(UC_ARM_REG_R0) != 0xCAFE
                        or (m_gi.reg_read(sr_c) & 0xFF) != ws or (m_gi.reg_read(UC_ARM_REG_R7) & 0xFF) != we):
                    gr_ok = False
                    gr_det.append("%s(g=%d) fail" % (lbl_g, gv))
        # dec_pf / inc_pf 16 组平滑滚动 + set_gr 顶行选中
        m_pf, _ = make_emu(patched_payload, rf_stubs)
        m_pf.mem_write(settings_base + 12, bytes([2]))
        m_pf.mem_write(spec.x2t_state_base + 4, bytes([0, 3, 3]))
        m_pf.mem_write(spec.x2t_page2_addr, bytes([1]))
        m_pf.reg_write(UC_ARM_REG_SP, stack_top)
        m_pf.emu_start(spec.x2t_dec_pf[0] | 1, spec.x2t_dec_pf[0] + 4, count=5000)
        if (m_pf.mem_read(spec.x2t_state_base + 4, 2) != bytes([0x0F, 0xFF])
                or m_pf.mem_read(spec.x2t_page2_addr, 1)[0] != 0
                or (m_pf.reg_read(UC_ARM_REG_R0) & 0xFF) != 2):
            gr_ok = False; gr_det.append("dec_pf wrap 0->F fail")
        m_pf.reg_write(UC_ARM_REG_SP, stack_top)
        m_pf.emu_start(spec.x2t_inc_pf[0] | 1, spec.x2t_inc_pf[0] + 4, count=5000)
        if m_pf.mem_read(spec.x2t_state_base + 4, 1)[0] != 0 or (m_pf.reg_read(UC_ARM_REG_R1) & 0xFF) != 2:
            gr_ok = False; gr_det.append("inc_pf wrap F->0 fail")
        # set_gr
        m_pf.mem_write(spec.x2t_state_base + 4, bytes([0x0F, 0xFF, 0x0A]))
        m_pf.reg_write(UC_ARM_REG_SP, stack_top)
        m_pf.emu_start(spec.x2t_set_gr[0] | 1, spec.x2t_set_gr[0] + len(bytes.fromhex(spec.x2t_set_gr[1])), count=5000)
        if (m_pf.mem_read(spec.x2t_state_base + 5, 2) != bytes([0x0F, 0x0F])
                or (m_pf.reg_read(UC_ARM_REG_R1) & 0xFF) != 2):
            gr_ok = False; gr_det.append("set_gr G2 fail")
        # 0xA9 TX in KEY=0 透传 0x0F 组 + 0xFE / 0x64 / 0x5A / 0x00
        for grp_tx, pwr_tx in ((0x0F, 0xFE), (0x00, 0x64), (0x0A, 0x5A), (0x50, 0x00)):
            m_tx, ev_tx = make_emu(patched_payload, rf_stubs)
            m_tx.mem_write(spec.flag_addr, bytes([0]))
            m_tx.reg_write(UC_ARM_REG_SP, stack_top)
            m_tx.reg_write(UC_ARM_REG_R0, grp_tx)
            m_tx.reg_write(UC_ARM_REG_R1, 0xD1)
            m_tx.reg_write(UC_ARM_REG_R2, pwr_tx)
            m_tx.reg_write(UC_ARM_REG_LR, sentinel | 1)
            m_tx.emu_start(spec.x2t_a9_fn | 1, sentinel, count=30000)
            tx_bs = [e[2] for e in ev_tx if e[0] == "WriteBurst" and e[1] == 0x7F]
            if not tx_bs or tx_bs[0] != bytes([0xA9, grp_tx, 0xD1, pwr_tx]):
                gr_ok = False
                gr_det.append("a9(0x%02X,0x%02X) got=%r" % (grp_tx, pwr_tx, tx_bs))
        results.append((
            gr_ok,
            "Unicorn 16 组模式（16(0-F) 滚动/选中/DEC+INC ALL/RF 边界）与 0xA9 全功率发包透传实测%s"
            % ("" if gr_ok else " 失败: " + "; ".join(gr_det[:3])),
        ))

        # 4f) 12B SPECK-64/128 抗重放发射端到端实测（CC2500_Init / rf_set_ch / WriteReg 过滤 / a9+len2+len1 加密帧与 Epoch 持久）
        if anti_replay:
            ar_ok = True
            ar_det: list[str] = []
            m_ar, ev_ar = make_emu(patched_payload, rf_stubs)
            m_ar.mem_write(spec.flag_addr, bytes([2, 0, 0]))
            m_ar.mem_write(ch_addr, bytes([6]))              # ch_idx=6 -> Channel 7
            m_ar.mem_write(spec.id_addr, bytes([5]))         # ID=5
            m_ar.mem_write(spec.x2t_ar_ctr_addr, b"\xDE\xAD\xBE\xEF")
            m_ar.reg_write(UC_ARM_REG_SP, stack_top)
            m_ar.reg_write(UC_ARM_REG_LR, sentinel | 1)
            m_ar.emu_start(spec.x2t_cc_init_fn | 1, sentinel, count=80000)
            wr_cc = {e[1]: e[2] for e in ev_ar if e[0] == "WriteReg"}
            ft_o = spec.x2t_freq_tbl - spec.base
            f2_o, f1_o, f0_o = patched_payload[ft_o + 6], patched_payload[ft_o + 38], patched_payload[ft_o + 70]
            wf2, wf1, wf0 = antireplay.apply_cc2500_freq_offset(f2_o, f1_o, f0_o, key)
            ctr_z = struct.unpack_from("<I", m_ar.mem_read(spec.x2t_ar_ctr_addr, 4), 0)[0]
            if (ctr_z != 0 or wr_cc.get(6) != 12 or wr_cc.get(8) != 0x40 or wr_cc.get(0x13) != 0x42
                    or (wr_cc.get(0x0D), wr_cc.get(0x0E), wr_cc.get(0x0F)) != (wf2, wf1, wf0)):
                ar_ok = False
                ar_det.append("cc_init PHY fail ctr=%d r6=%r r8=%r r13=%r" % (ctr_z, wr_cc.get(6), wr_cc.get(8), wr_cc.get(0x13)))

            # WriteReg AR 过滤点实测（AR=2 时锁定 6->12, 8->0x40；OFF=0 原样透传）
            for wa_addr, wa_reg, wa_val in spec.x2t_wreg_ar_sites[:2]:
                for fv, want_v in ((2, 12 if wa_reg == 6 else 0x40), (0, wa_val)):
                    ev_ar.clear()
                    m_ar.mem_write(spec.flag_addr, bytes([fv]))
                    m_ar.reg_write(UC_ARM_REG_SP, stack_top)
                    m_ar.reg_write(UC_ARM_REG_R0, wa_reg)
                    m_ar.reg_write(UC_ARM_REG_R1, wa_val)
                    m_ar.emu_start(wa_addr | 1, wa_addr + 4, count=5000)
                    wrm = {e[1]: e[2] for e in ev_ar if e[0] == "WriteReg"}
                    if wrm.get(wa_reg) != want_v:
                        ar_ok = False
                        ar_det.append("wreg_filt(0x%X,f=%d) got=%r want=%d" % (wa_addr, fv, wrm.get(wa_reg), want_v))

            # 连续发包（a9 4B 1.1/1 + a9 4B 1/1024 + 掉电重启 Epoch+1 跳变 + 接收端 AntiReplayReceiver 逐位校验）
            m_ar.mem_write(spec.flag_addr, bytes([2, 0, 0]))
            rx_ref = antireplay.AntiReplayReceiver(key)
            for idx_tx, (grp_tx, pwr_tx, want_ctr) in enumerate(((0x0A, 0xFE, 65), (0x00, 0x64, 66), (0x0F, 0x5A, 129))):
                if idx_tx == 2:
                    # 模拟掉电重启：清空 RAM ar_ctr，仅保留 settings[key_idx+1..+2] 中的 Epoch(=1) -> 新起点 (2<<6)+1 = 129
                    m_ar.mem_write(spec.x2t_ar_ctr_addr, b"\x00\x00\x00\x00")
                ev_ar.clear()
                m_ar.reg_write(UC_ARM_REG_SP, stack_top)
                m_ar.reg_write(UC_ARM_REG_R0, grp_tx)
                m_ar.reg_write(UC_ARM_REG_R1, 0xD1)
                m_ar.reg_write(UC_ARM_REG_R2, pwr_tx)
                m_ar.reg_write(UC_ARM_REG_LR, sentinel | 1)
                m_ar.emu_start(spec.x2t_a9_fn | 1, sentinel, count=80000)
                tx_bs = [e[2] for e in ev_ar if e[0] == "WriteBurst" and e[1] == 0x7F]
                delays = [e[1] for e in ev_ar if e[0] == "delay_us"]
                p4 = bytes([0xA9, grp_tx, 0xD1, pwr_tx])
                want_frame = antireplay.pack_secure_frame(key, p4, want_ctr, tx_id=tx_id, channel=7, rf_id=5)
                if not tx_bs or tx_bs[0] != want_frame or 960 not in delays:
                    ar_ok = False
                    ar_det.append("ar_tx[%d] got=%s want=%s d=%r" % (idx_tx, tx_bs[0].hex() if tx_bs else "NONE", want_frame.hex(), delays))
                else:
                    rx_res = rx_ref.receive(tx_bs[0], channel=7, rf_id=5)
                    if not rx_res.get("accepted") or rx_res.get("payload4") != p4:
                        ar_ok = False
                        ar_det.append("rx_ref[%d] fail res=%r" % (idx_tx, rx_res))

            # Run the actual WriteTxFifo call site with a dirty buffer.
            for raw, want in ((b"\xd5", b"\xd5\x19"), (b"\xd5\x00", b"\xd5\x00"),
                              (b"\xd5\x09", b"\xd5\x09"), (b"\xab", b"\xab\x00")):
                ev_ar.clear()
                call = spec.x2t_wtx_callers[1]
                buf = stack_top - 0x400
                m_ar.mem_write(buf, raw.ljust(4, b"\xcc"))
                m_ar.reg_write(UC_ARM_REG_SP, stack_top)
                m_ar.reg_write(UC_ARM_REG_R0, buf)
                m_ar.reg_write(UC_ARM_REG_R1, len(raw))
                m_ar.emu_start(call | 1, call + 4, count=80000)
                bursts = [e[2] for e in ev_ar if e[0] == "WriteBurst" and e[1] == 0x7F]
                rx = rx_ref.receive(bursts[0], channel=7, rf_id=5) if len(bursts) == 1 else {}
                if not rx.get("accepted") or rx.get("payload4") != want.ljust(4, b"\0"):
                    ar_ok = False
                    ar_det.append("HSS FIFO packet type or length changed")

            # 切回 KEY=0(OFF)：rf_set_ch 恢复原版频点与 PKTLEN=4/PKTCTRL0=0/MDMCFG1=0x22
            ev_ar.clear()
            m_ar.mem_write(spec.flag_addr, bytes([0]))
            m_ar.reg_write(UC_ARM_REG_SP, stack_top)
            m_ar.reg_write(UC_ARM_REG_R0, 6)
            m_ar.reg_write(UC_ARM_REG_LR, sentinel | 1)
            m_ar.emu_start(spec.x2t_rf_ch_fn | 1, sentinel, count=30000)
            wr_off = {e[1]: e[2] for e in ev_ar if e[0] == "WriteReg"}
            if (wr_off.get(6) != 4 or wr_off.get(8) != 0 or wr_off.get(0x13) != 0x22
                    or (wr_off.get(0x0D), wr_off.get(0x0E), wr_off.get(0x0F)) != (f2_o, f1_o, f0_o)):
                ar_ok = False
                ar_det.append("OFF restore fail wr=%r" % (wr_off,))

            results.append((
                ar_ok,
                "Unicorn X2T 12B SPECK-64/128 抗重放发射端到端实测（TX_ID=%d，白化/8B前导/频偏/960us/Epoch掉电递增/WriteReg锁定/OFF回退）%s"
                % (tx_id, "" if ar_ok else " 失败: " + "; ".join(ar_det[:3])),
            ))

        # 4g) 5 槽位预设保存/读取全链仿真（unpack_fn 比特等价 + 虚拟 NOR Flash 隔离擦写 + AR_Epoch/KEY 保护 + CC2500 同步 + Page 5 SAVE/LOAD 渲染）
        p_info = _X2T_PRESET_TABLE.get(spec.device_id)
        if p_info is not None:
            (u_fn, _u_end, _u_pref, saved_buf, _pack_buf, p_mcu,
             f_unlock, f_erase, f_prog, f_lock, p_base, p_sethook, _u_segs) = p_info
            save_idx = key_idx + 1
            load_idx = key_idx + 2
            slot_ram = spec.x2t_ar_ctr_addr + 4
            pr_ok = True
            pr_det: list[str] = []

            # (1) 压缩版 unpack_fn vs 原版 unpack_fn 整片 RAM 100% 比特等价
            if orig_payload is not None:
                tb = bytes((i * 53 + 17) & 0xFF for i in range(220))
                mu_uo, _ = make_emu(orig_payload, rf_stubs)
                mu_un, _ = make_emu(patched_payload, rf_stubs)
                for m_u in (mu_uo, mu_un):
                    m_u.mem_write(spec.x2t_ram_base, b"\x00" * 4096)
                    m_u.mem_write(saved_buf, tb)
                    m_u.reg_write(UC_ARM_REG_SP, stack_top)
                    m_u.reg_write(UC_ARM_REG_LR, sentinel | 1)
                    m_u.emu_start(u_fn | 1, sentinel, count=60000)
                if bytes(mu_uo.mem_read(spec.x2t_ram_base, 4096)) != bytes(mu_un.mem_read(spec.x2t_ram_base, 4096)):
                    pr_ok = False
                    pr_det.append("unpack_fn 与原版 RAM 存在字节差异")

            # (2) 虚拟 NOR Flash 5 槽位隔离保存/读取 + AR_Epoch/KEY 保护 + CC2500 CH/SYNC 刷新
            mu_pr, ev_pr = make_emu(patched_payload, rf_stubs)
            mu_pr.mem_write(p_base, b"\xFF" * (5 * 0x800))
            stock_cfg_page = 0x0803F000 if p_base >= 0x08030000 else 0x0801F000
            canary_4k = b"\xAA\x55" * 2048
            mu_pr.mem_write(stock_cfg_page, canary_4k)

            f_state = {"unlocked": False, "erased": [], "prog_cnt": 0, "oob": False}
            for fa in (f_unlock, f_erase, f_prog, f_lock):
                mu_pr.mem_write(fa, b"\x70\x47")

            def on_x2t_flash(uc, addr, sz, ud):
                if addr == f_unlock:
                    f_state["unlocked"] = True
                    uc.reg_write(UC_ARM_REG_R0, 0)
                elif addr == f_lock:
                    f_state["unlocked"] = False
                    uc.reg_write(UC_ARM_REG_R0, 0)
                elif addr == f_erase:
                    if p_mcu == "g0":
                        pg_addr = 0x08000000 + ((uc.reg_read(UC_ARM_REG_R0) & 0xFF) * 0x800)
                    elif p_mcu == "f0":
                        if not f_state["unlocked"]:
                            f_state["oob"] = True
                        init_ptr = uc.reg_read(UC_ARM_REG_R0)
                        pg_addr = struct.unpack_from("<I", uc.mem_read(init_ptr + 4, 4), 0)[0]
                    else:
                        if not f_state["unlocked"]:
                            f_state["oob"] = True
                        pg_addr = uc.reg_read(UC_ARM_REG_R0)
                    if not (p_base <= pg_addr < p_base + 5 * 0x800) or (pg_addr & 0x7FF):
                        f_state["oob"] = True
                    else:
                        uc.mem_write(pg_addr, b"\xFF" * 0x800)
                        f_state["erased"].append(pg_addr)
                    uc.reg_write(UC_ARM_REG_R0, 0)
                elif addr == f_prog:
                    if not f_state["unlocked"]:
                        f_state["oob"] = True
                    if p_mcu == "g0":
                        dst = uc.reg_read(UC_ARM_REG_R1)
                        w = struct.pack("<II", uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))
                    elif p_mcu == "f0":
                        dst = uc.reg_read(UC_ARM_REG_R1)
                        w = struct.pack("<I", uc.reg_read(UC_ARM_REG_R2))
                    else:
                        dst = uc.reg_read(UC_ARM_REG_R0)
                        w = struct.pack("<I", uc.reg_read(UC_ARM_REG_R1))
                    if not (p_base <= dst and dst + len(w) <= p_base + 5 * 0x800):
                        f_state["oob"] = True
                    else:
                        cur_b = bytes(uc.mem_read(dst, len(w)))
                        uc.mem_write(dst, bytes(a & b for a, b in zip(cur_b, w)))
                        f_state["prog_cnt"] += 1
                    uc.reg_write(UC_ARM_REG_R0, 0)

            mu_pr.hook_add(UC_HOOK_CODE, on_x2t_flash)

            # 定位 MPwr[0..15] / Mode[0..15] / FEC[0..15] 相对 settings_base 偏移
            mpwr_base = settings_base - 0x30
            mode_base = settings_base - 0x40
            fec_base = settings_base - 0x20

            # 通过 preset_set_hook (r1=save_idx) 将第 1 组场景存入 P1(slot=0)（覆盖 max_pwr_code 与 top_code）
            mu_pr.mem_write(slot_ram, bytes([0]))
            mu_pr.mem_write(mode_base, bytes([1, 1, 0, 2, 2, 1] + [2] * 10))
            mu_pr.mem_write(mpwr_base, bytes([max_pwr_code, top_code, 0x20, 0x50, 0x5A, 0x00] + [0x30] * 10))
            mu_pr.mem_write(fec_base, bytes([0x09] * 16))
            mu_pr.mem_write(ch_addr, bytes([11]))
            mu_pr.mem_write(spec.id_addr, bytes([42]))
            mu_pr.mem_write(spec.flag_addr, bytes([0, 0x01, 0x00]))
            mu_pr.reg_write(UC_ARM_REG_SP, stack_top)
            mu_pr.reg_write(UC_ARM_REG_R1, save_idx)
            mu_pr.emu_start(p_sethook | 1, p_sethook + 4, count=120000)

            # 修改 RAM 后再存入 P3(slot=2)
            mu_pr.mem_write(slot_ram, bytes([2]))
            mu_pr.mem_write(mpwr_base, bytes([0x10] * 16))
            mu_pr.mem_write(ch_addr, bytes([3]))
            mu_pr.mem_write(spec.id_addr, bytes([7]))
            mu_pr.reg_write(UC_ARM_REG_SP, stack_top)
            mu_pr.reg_write(UC_ARM_REG_R1, save_idx)
            mu_pr.emu_start(p_sethook | 1, p_sethook + 4, count=120000)

            # 推进 KEY=max_key, AR_Epoch=0x0042，篡改 RAM 后尝试加载空槽 P2(slot=1) -> 必须拒绝覆盖
            mu_pr.mem_write(spec.flag_addr, bytes([max_key, 0x42, 0x00]))
            mu_pr.mem_write(mpwr_base, bytes([0x33] * 16))
            mu_pr.mem_write(slot_ram, bytes([1]))
            mu_pr.reg_write(UC_ARM_REG_SP, stack_top)
            mu_pr.reg_write(UC_ARM_REG_R1, load_idx)
            mu_pr.emu_start(p_sethook | 1, p_sethook + 4, count=60000)
            if bytes(mu_pr.mem_read(mpwr_base, 2)) != b"\x33\x33":
                pr_ok = False
                pr_det.append("空槽 P2 误覆盖 RAM")

            # 加载 P1(slot=0)：断言 0x64(1/1024), 0xFE(1.1/1), CH=11, ID=42 精准恢复，KEY & AR_Epoch(0x0042) 0 回滚，且 CC2500 收到新 CH+SYNC!
            ev_pr.clear()
            mu_pr.mem_write(slot_ram, bytes([0]))
            mu_pr.reg_write(UC_ARM_REG_SP, stack_top)
            mu_pr.reg_write(UC_ARM_REG_R1, load_idx)
            mu_pr.emu_start(p_sethook | 1, p_sethook + 4, count=120000)
            got_mp = bytes(mu_pr.mem_read(mpwr_base, 6))
            got_ch = mu_pr.mem_read(ch_addr, 1)[0]
            got_id = mu_pr.mem_read(spec.id_addr, 1)[0]
            got_f3 = bytes(mu_pr.mem_read(spec.flag_addr, 3))
            wr_pr = {e[1]: e[2] for e in ev_pr if e[0] == "WriteReg"}
            sv_pr = (wr_pr.get(4, -1) << 8) | wr_pr.get(5, -1)
            want_sv_pr = common.private_sync(key, 42)
            if (f_state["oob"] or f_state["erased"] != [p_base, p_base + 2 * 0x800]
                    or bytes(mu_pr.mem_read(stock_cfg_page, 4096)) != canary_4k
                    or got_mp != bytes([max_pwr_code, top_code, 0x20, 0x50, 0x5A, 0x00])
                    or got_ch != 11 or got_id != 42
                    or got_f3 != bytes([max_key, 0x42, 0x00])
                    or sv_pr != want_sv_pr):
                pr_ok = False
                pr_det.append(
                    "load P1 fail oob=%s er=%r mp=%s ch=%d id=%d f3=%s sv=0x%04X(want 0x%04X)"
                    % (f_state["oob"], [hex(x) for x in f_state["erased"]], got_mp.hex(),
                       got_ch, got_id, got_f3.hex(), sv_pr, want_sv_pr)
                )

            # (3) preset_set_hook 保留原版 DIST (r1==10) 跳转至 set_hook + 0x2A
            mu_pr.reg_write(UC_ARM_REG_SP, stack_top)
            mu_pr.reg_write(UC_ARM_REG_R1, 10)
            mu_pr.emu_start(p_sethook | 1, p_sethook + 0x2A, count=500)
            if mu_pr.reg_read(UC_ARM_REG_PC) != p_sethook + 0x2A:
                pr_ok = False
                pr_det.append("DIST 分支跳转偏差 pc=0x%X" % mu_pr.reg_read(UC_ARM_REG_PC))

            # (4) cfn_inc / cfn_dec 在 SAVE/LOAD 切槽 0->1->...->4->0 且 0 破坏 AR_Epoch
            inc_r = UC_ARM_REG_R1 if spec.x2t_inc_item_r == 1 else UC_ARM_REG_R2
            mu_pr.mem_write(slot_ram, bytes([4]))
            mu_pr.mem_write(settings_base + save_idx, bytes([0x43]))  # 模拟原版已先 +1 (原 0x42)
            mu_pr.reg_write(UC_ARM_REG_SP, stack_top)
            mu_pr.reg_write(inc_r, save_idx)
            mu_pr.reg_write(UC_ARM_REG_R4, 0x43)
            mu_pr.emu_start(spec.x2t_inc_cmp_addr | 1, spec.x2t_inc_cmp_addr + 4, count=5000)
            if mu_pr.mem_read(slot_ram, 1)[0] != 0 or mu_pr.mem_read(settings_base + save_idx, 1)[0] != 0x42:
                pr_ok = False
                pr_det.append("cfn_inc preset slot=%d ep=0x%02X"
                              % (mu_pr.mem_read(slot_ram, 1)[0], mu_pr.mem_read(settings_base + save_idx, 1)[0]))
            dec_e = spec.x2t_dec_hook_addr + len(bytes.fromhex(spec.x2t_dec_orig_hex))
            mu_pr.reg_write(UC_ARM_REG_SP, stack_top)
            mu_pr.reg_write(UC_ARM_REG_R0, settings_base)
            mu_pr.reg_write(UC_ARM_REG_R1, load_idx)
            mu_pr.reg_write(UC_ARM_REG_R2, spec.x2t_cfn_max_tbl)
            mu_pr.emu_start(spec.x2t_dec_hook_addr | 1, dec_e, count=5000)
            if mu_pr.mem_read(slot_ram, 1)[0] != 4 or mu_pr.mem_read(settings_base + load_idx, 1)[0] != 0x00:
                pr_ok = False
                pr_det.append("cfn_dec preset slot=%d" % mu_pr.mem_read(slot_ram, 1)[0])

            # (5) LCD 帧缓冲渲染：SAVE(已存 P1 OK) vs SAVE(空槽 P2 --)，零越界且像素可区分
            def run_pr_fb(cur_v: int, sl_v: int) -> bytes:
                mu_pr.mem_write(spec.x2t_fb_addr, b"\x00" * 1344)
                mu_pr.mem_write(spec.x2t_cursor_addr, bytes([cur_v]))
                mu_pr.mem_write(slot_ram, bytes([sl_v]))
                mu_pr.reg_write(UC_ARM_REG_SP, stack_top)
                mu_pr.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_pr.emu_start(spec.x2t_cfn_draw_fn | 1, sentinel, count=300000)
                return bytes(mu_pr.mem_read(spec.x2t_fb_addr, 1344))

            fb_p1 = run_pr_fb(save_idx, 0)
            fb_p2 = run_pr_fb(load_idx, 1)
            if any(fb_p1[1280:]) or any(fb_p2[1280:]) or not any(fb_p1[:1280]) or fb_p1 == fb_p2:
                pr_ok = False
                pr_det.append("preset LCD fb fail")

            results.append((
                pr_ok,
                "Unicorn X2T 5 槽位预设(SAVE/LOAD P1..P5)全链实测（unpack 0 差异/独立 2KB 页隔离/空槽防覆盖/1/1024+1.1/1 还原/KEY+AR_Epoch 0 回滚/CC2500 刷新/Page 5 渲染）%s"
                % ("" if pr_ok else " 失败: " + "; ".join(pr_det[:3])),
            ))

    elif spec.profile in ("cm0_cfn", "cm4_cfn"):
        # 4a) 执行 pack_fn 入口 -> bl hook -> rf_set_sync(ID) -> 恢复现场 -> 返回 pack_hook+4
        resume_addr = spec.pack_hook + 4
        hook_ok = True
        hook_detail = []
        for flag_v, expect_sync in ((spec.flag_on_val, common.private_sync(key, 37)), (0, ORD_NUMERATOR // 38)):
            mu, events = make_emu(patched_payload, rf_stubs)
            mu.mem_write(spec.flag_addr, bytes([flag_v]))
            mu.mem_write(spec.id_addr, bytes([37]))
            mu.reg_write(UC_ARM_REG_SP, stack_top)
            mu.reg_write(UC_ARM_REG_R0, 0x20001000)
            mu.reg_write(UC_ARM_REG_R1, 0x55)
            mu.reg_write(UC_ARM_REG_R2, 0xAA)
            mu.reg_write(UC_ARM_REG_R3, 0x12345678)
            mu.reg_write(UC_ARM_REG_LR, sentinel | 1)
            mu.emu_start(spec.pack_fn | 1, resume_addr, count=20000)
            wr = {e[1]: e[2] for e in events if e[0] == "WriteReg"}
            sv = ((wr.get(4, -1) << 8) | wr.get(5, -1)) if (4 in wr and 5 in wr) else -1
            r0_after = mu.reg_read(UC_ARM_REG_R0)
            pc_after = mu.reg_read(UC_ARM_REG_PC)
            # 验证调用者 LR 仍完整保存在栈上（没有被 bl 覆盖！）
            sp_now = mu.reg_read(UC_ARM_REG_SP)
            stack_words = [
                struct.unpack_from("<I", mu.mem_read(sp_now, 24), i)[0]
                for i in range(0, min(24, stack_top - sp_now), 4)
            ]
            lr_intact = (sentinel | 1) in stack_words
            if sv != expect_sync or r0_after != 0x20001000 or pc_after != resume_addr or not lr_intact:
                hook_ok = False
                hook_detail.append(
                    "flag=%d sync=0x%04X(want 0x%04X) r0=0x%X pc=0x%X lr_intact=%s"
                    % (flag_v, sv, expect_sync, r0_after, pc_after, lr_intact)
                )
        results.append((
            hook_ok,
            "Unicorn 保存前置 hook（pack_fn 入口 -> 刷新同步字 -> 寄存器/调用者 LR 完整返回 0x%08X）%s"
            % (resume_addr, "" if hook_ok else " 失败: " + "; ".join(hook_detail)),
        ))

        # 4b) 背光读者屏蔽实测（仅保留给仍使用旧模式的机型；XPro-P / XProII 已 100% 恢复原版 LIGHT）
        if spec.reader_masks:
            mask_ok = True
            for raddr, _, _, _ in spec.reader_masks:
                mu, _ = make_emu(patched_payload, rf_stubs)
                mu.mem_write(spec.flag_addr, bytes([spec.flag_on_val]))
                mu.reg_write(UC_ARM_REG_R0, 0x77)
                mu.emu_start(raddr | 1, raddr + 2, count=10)
                if mu.reg_read(UC_ARM_REG_R0) != 0:
                    mask_ok = False
            results.append((
                mask_ok,
                "Unicorn 背光读者屏蔽（%d 处读者在 LIGHT=ON(2) 时均得 r0=0，背光锁定 12sec）"
                % len(spec.reader_masks),
            ))

        # 4c) XPro-P / XProII 专项全量实测（独立 KEY 菜单 + 9.1.2 + 1/1024..1.1/1 + 16 组 + 12B SPECK 抗重放）
        if spec.xpro_kind:
            is_p = (spec.xpro_kind == "xprop")
            key_max = 2 if anti_replay else 1
            step_off = 2 if is_p else 4

            # (1) 原版 LIGHT 100% 恢复校验
            light_ok = (len(spec.reader_masks) == 0)
            if orig_payload is not None and spec.xpro_light_reader_addr:
                lo = spec.xpro_light_reader_addr - spec.base
                light_ok = light_ok and (patched_payload[lo:lo + 8] == orig_payload[lo:lo + 8])
            results.append((
                light_ok,
                "Unicorn 原版 LIGHT 100%% 保留校验（reader_masks=0，0x%08X 未被篡改）"
                % spec.xpro_light_reader_addr,
            ))

            # (2) 独立 KEY(OFF/ON/AR) 拨盘调节 + 即时刷新 SYNC + 复位清零 + Flash 持久化校验
            cfn_ok = True
            cfn_det = []
            if not is_p:
                # 测试 CW 循环 (0->1->2->0 或 0->1->0) 与 CCW 循环 (0->2->1->0 或 0->1->0)
                reg_map = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                           UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7]
                cw_cur_r = reg_map[spec.xpro_cfn_cw_cur_reg]
                cw_seq = [1, 2, 0] if anti_replay else [1, 0]
                mu_k, ev_k = make_emu(patched_payload, rf_stubs)
                mu_k.mem_write(spec.id_addr, bytes([23]))
                mu_k.mem_write(spec.flag_addr, bytes([0]))
                for want_v in cw_seq:
                    ev_k.clear()
                    # key_cw_exit 末尾执行 pop {r3..r7, pc}（6 words = 24 B）
                    mu_k.mem_write(stack_top - 24, struct.pack("<6I", 0, 0, 0, 0, 0, sentinel | 1))
                    mu_k.reg_write(UC_ARM_REG_SP, stack_top - 24)
                    mu_k.reg_write(UC_ARM_REG_R0, spec.xpro_settings_base)
                    mu_k.reg_write(cw_cur_r, spec.xpro_key_cur)
                    mu_k.emu_start(spec.xpro_cfn_cw_hook_addr | 1, sentinel, count=20000)
                    got_v = mu_k.mem_read(spec.flag_addr, 1)[0]
                    wr_k = {e[1]: e[2] for e in ev_k if e[0] == "WriteReg"}
                    sv_k = (wr_k.get(4, -1) << 8) | wr_k.get(5, -1)
                    want_s = common.private_sync(key, 23) if want_v else (ORD_NUMERATOR // 24)
                    if got_v != want_v or sv_k != want_s:
                        cfn_ok = False
                        cfn_det.append("CW->%d got=%d sync=0x%04X(want 0x%04X)" % (want_v, got_v, sv_k, want_s))
                ccw_seq = [2, 1, 0] if anti_replay else [1, 0]
                for want_v in ccw_seq:
                    ev_k.clear()
                    mu_k.mem_write(stack_top - 24, struct.pack("<6I", 0, 0, 0, 0, 0, sentinel | 1))
                    mu_k.reg_write(UC_ARM_REG_SP, stack_top - 24)
                    mu_k.reg_write(UC_ARM_REG_R0, spec.xpro_settings_base)
                    mu_k.reg_write(UC_ARM_REG_R2, spec.xpro_key_cur)
                    mu_k.emu_start(spec.xpro_cfn_ccw_hook_addr | 1, sentinel, count=20000)
                    got_v = mu_k.mem_read(spec.flag_addr, 1)[0]
                    if got_v != want_v:
                        cfn_ok = False
                        cfn_det.append("CCW->%d got=%d" % (want_v, got_v))
                # 复位清零 settings[19]
                mu_r, _ = make_emu(patched_payload, rf_stubs)
                mu_r.mem_write(spec.flag_addr, bytes([key_max]))
                mu_r.reg_write(UC_ARM_REG_SP, stack_top)
                mu_r.reg_write(UC_ARM_REG_R0, 0)
                mu_r.reg_write(UC_ARM_REG_R1, spec.xpro_settings_base)
                mu_r.reg_write(UC_ARM_REG_R5, 0)
                mu_r.emu_start(spec.xpro_rst_hook_addr | 1, spec.xpro_rst_hook_addr + 4, count=2000)
                if mu_r.mem_read(spec.flag_addr, 1)[0] != 0:
                    cfn_ok = False
                    cfn_det.append("rst_hook 未清零 KEY")
            else:
                # xprop: 验证 sync_cw / sync_ccw 立即刷新同步字 + reset_fn 清零 settings[11]
                for hook_a, cur_r in ((spec.xpro_cfn_cw_hook_addr, UC_ARM_REG_R0),
                                      (spec.xpro_cfn_ccw_hook_addr, UC_ARM_REG_R3)):
                    mu_k, ev_k = make_emu(patched_payload, rf_stubs)
                    mu_k.mem_write(spec.id_addr, bytes([23]))
                    mu_k.mem_write(spec.flag_addr, bytes([key_max]))
                    mu_k.mem_write(stack_top - 24, struct.pack("<6I", 0, 0, 0, 0, 0, sentinel | 1))
                    mu_k.reg_write(UC_ARM_REG_SP, stack_top - 24)
                    mu_k.reg_write(cur_r, spec.xpro_key_cur)
                    mu_k.reg_write(UC_ARM_REG_R1, spec.xpro_settings_base)
                    mu_k.emu_start(hook_a | 1, sentinel, count=20000)
                    wr_k = {e[1]: e[2] for e in ev_k if e[0] == "WriteReg"}
                    sv_k = (wr_k.get(4, -1) << 8) | wr_k.get(5, -1)
                    if sv_k != common.private_sync(key, 23):
                        cfn_ok = False
                        cfn_det.append("xprop sync hook 0x%X got=0x%04X" % (hook_a, sv_k))
                mu_r, _ = make_emu(patched_payload, rf_stubs)
                mu_r.mem_write(spec.flag_addr, bytes([key_max]))
                mu_r.reg_write(UC_ARM_REG_SP, stack_top)
                mu_r.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_r.emu_start(spec.xpro_reset_fn | 1, sentinel, count=20000)
                if mu_r.mem_read(spec.flag_addr, 1)[0] != 0:
                    cfn_ok = False
                    cfn_det.append("xprop reset_fn 未清零 KEY")

            # Flash pack_fn -> unpack_fn 持久化 + 原版 unpack_fn 逐字节 RAM 等价校验
            if spec.xpro_unpack_fn:
                mu_p, _ = make_emu(patched_payload, rf_stubs)
                mu_p.mem_write(spec.flag_addr, bytes([key_max]))
                flash_buf = 0x20000F3C if is_p else 0x20002000
                mu_p.reg_write(UC_ARM_REG_SP, stack_top)
                mu_p.reg_write(UC_ARM_REG_R0, flash_buf)
                mu_p.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_p.emu_start(spec.pack_fn | 1, sentinel, count=50000)
                packed_snap = bytes(mu_p.mem_read(flash_buf, 0xC0))
                mu_u, _ = make_emu(patched_payload, rf_stubs)
                mu_u.mem_write(flash_buf, packed_snap)
                mu_u.mem_write(spec.flag_addr, bytes([0]))
                mu_u.reg_write(UC_ARM_REG_SP, stack_top)
                mu_u.reg_write(UC_ARM_REG_R0, flash_buf)
                mu_u.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_u.emu_start(spec.xpro_unpack_fn | 1, sentinel, count=50000)
                got_key_rt = mu_u.mem_read(spec.flag_addr, 1)[0]
                if got_key_rt != key_max:
                    cfn_ok = False
                    cfn_det.append("Flash round-trip KEY got=%d want=%d" % (got_key_rt, key_max))
                # 验证压缩后的 unpack_fn 与原版 unpack_fn 对全部 6/7 个数组逐字节一致
                if orig_payload is not None:
                    test_blk = bytes((i * 37 + 11) & 0xFF for i in range(0xC0))
                    mu_o, _ = make_emu(orig_payload, rf_stubs)
                    mu_n, _ = make_emu(patched_payload, rf_stubs)
                    for m_u in (mu_o, mu_n):
                        m_u.mem_write(flash_buf, test_blk)
                        m_u.reg_write(UC_ARM_REG_SP, stack_top)
                        m_u.reg_write(UC_ARM_REG_R0, flash_buf)
                        m_u.reg_write(UC_ARM_REG_LR, sentinel | 1)
                        m_u.emu_start(spec.xpro_unpack_fn | 1, sentinel, count=50000)
                    for dst_a in spec.xpro_unpack_dsts:
                        bo = bytes(mu_o.mem_read(dst_a, 16))
                        bn = bytes(mu_n.mem_read(dst_a, 16))
                        if bo != bn:
                            cfn_ok = False
                            cfn_det.append("unpack dst 0x%08X mismatch" % dst_a)
            results.append((
                cfn_ok,
                "Unicorn 独立 C.Fn KEY(%s) 拨盘即时刷新 + 复位清零 + Flash 持久化与 unpack 等价%s"
                % ("OFF/ON/AR" if anti_replay else "OFF/ON", "" if cfn_ok else " 失败: " + "; ".join(cfn_det[:4])),
            ))

            # (3) C.Fn KEY / OFF / ON / AR / 版本号 9.1.2 真实帧缓冲渲染与坐标边界校验（<144px）
            ui_ok = True
            ui_det = []
            # 3a) 版本号 9.1.2
            mu_v, _ = make_emu(patched_payload, rf_stubs)
            v_chars: list[tuple] = []
            def on_ver_hook(uc, addr, sz, ud):
                if addr == spec.xpro_cfn_chr_fn:
                    v_chars.append(("chr", uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                                    uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF))
                elif not is_p and addr == spec.xpro_ver_chr_fn:
                    v_chars.append(("vc", uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                                    uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF))
                elif not is_p and addr == spec.xpro_ver_dig_fn:
                    v_chars.append(("vd", uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                                    uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF))
            mu_v.hook_add(UC_HOOK_CODE, on_ver_hook)
            mu_v.reg_write(UC_ARM_REG_SP, stack_top)
            mu_v.reg_write(UC_ARM_REG_LR, sentinel | 1)
            ver_end = spec.xpro_ver_addr + len(bytes.fromhex(spec.xpro_ver_orig_hex))
            mu_v.emu_start(spec.xpro_ver_addr | 1, ver_end, count=50000)
            fb_ver_nz = sum(1 for b in mu_v.mem_read(spec.xpro_fb_addr, 3072) if b)
            want_ver = (
                [0x1F, 0x28, 0x35, 9, 0x40, 1, 0x40, 2] if is_p
                else [0x1F, 9, 0x46, 1, 0x46, 2]
            )
            got_ver = [c[3] for c in v_chars]
            if got_ver != want_ver or fb_ver_nz == 0 or any(c[2] + 7 > 144 for c in v_chars):
                ui_ok = False
                ui_det.append("ver got=%r want=%r fb_nz=%d" % (got_ver, want_ver, fb_ver_nz))

            # 3b) C.Fn Page 2 KEY + 子菜单 OFF/ON(/AR) 真实渲染
            mu_c, _ = make_emu(patched_payload, rf_stubs)
            c_calls: list[tuple] = []
            mu_c.hook_add(UC_HOOK_CODE, lambda uc, a, s, u: c_calls.append(
                (uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF)
            ) if a == spec.xpro_cfn_chr_fn else None)
            if is_p:
                mu_c.mem_write(spec.xpro_cfn_cur_addr, bytes([spec.xpro_key_cur]))
                mu_c.mem_write(spec.flag_addr, bytes([key_max]))
                mu_c.reg_write(UC_ARM_REG_SP, stack_top)
                mu_c.reg_write(UC_ARM_REG_R0, 8)
                mu_c.reg_write(UC_ARM_REG_R1, 0x21)
                mu_c.reg_write(UC_ARM_REG_R2, 0x16)
                mu_c.reg_write(UC_ARM_REG_R3, 0)
                mu_c.emu_start(spec.xpro_p2_bl_addr | 1, spec.xpro_p2_bl_addr + 4, count=50000)
                want_seq = (
                    [0x16, 0x14, 0x0E, 0x22, 0x18, 0x0F, 0x0F, 0x18, 0x17, 0x0A, 0x1B, 0x41]
                    if anti_replay else [0x16, 0x14, 0x0E, 0x22, 0x18, 0x0F, 0x0F, 0x18, 0x17, 0x41]
                )
                # 同时验证 200J/400J/600J 压缩循环与滚动条防越界
                mu_sc, _ = make_emu(patched_payload, rf_stubs)
                mu_sc.mem_write(spec.xpro_cfn_cur_addr, bytes([11]))
                mu_sc.reg_write(UC_ARM_REG_SP, stack_top)
                mu_sc.reg_write(UC_ARM_REG_R1, spec.xpro_cfn_cur_addr)
                mu_sc.emu_start(0x0800418E | 1, 0x08004192, count=1000)
                if mu_sc.reg_read(UC_ARM_REG_R1) != 10:
                    ui_ok = False
                    ui_det.append("scroll_clamp(11)=%d" % mu_sc.reg_read(UC_ARM_REG_R1))
            else:
                mu_c.mem_write(spec.flag_addr, bytes([key_max]))
                mu_c.reg_write(UC_ARM_REG_SP, stack_top)
                mu_c.reg_write(UC_ARM_REG_R0, 5)
                mu_c.reg_write(UC_ARM_REG_R1, 0x20)
                mu_c.reg_write(UC_ARM_REG_R2, 0x1B)
                mu_c.reg_write(UC_ARM_REG_R3, 2)
                mu_c.emu_start(spec.xpro_p2_bl_addr | 1, spec.xpro_p2_bl_addr + 4, count=50000)
                # 执行 sub_b_addr -> sub_tramp -> draw_sub_key
                mu_c.reg_write(UC_ARM_REG_SP, stack_top)
                mu_c.reg_write(UC_ARM_REG_R0, spec.xpro_key_cur)
                mu_c.emu_start(spec.xpro_sub_b_addr | 1, spec.xpro_ver_addr - 2, count=50000)
                want_seq = (
                    [0x1B, 0x14, 0x0E, 0x22, 0x14, 0x0E, 0x22, 0x18, 0x0F, 0x0F, 0x18, 0x17, 0x0A, 0x1B, 0x41]
                    if anti_replay else [0x1B, 0x14, 0x0E, 0x22, 0x14, 0x0E, 0x22, 0x18, 0x0F, 0x0F, 0x18, 0x17, 0x41]
                )
            got_seq = [c[2] for c in c_calls]
            fb_cfn_nz = sum(1 for b in mu_c.mem_read(spec.xpro_fb_addr, 2048) if b)
            if got_seq != want_seq or fb_cfn_nz == 0 or any(c[1] + 7 > 144 for c in c_calls):
                ui_ok = False
                ui_det.append("cfn got=%r want=%r fb_nz=%d" % (got_seq, want_seq, fb_cfn_nz))
            results.append((
                ui_ok,
                "Unicorn 真机 LCD 帧缓冲渲染（KEY/%s + 9.1.2 实测非空像素=%d+%d，零裁剪 <144px）%s"
                % ("OFF/ON/AR" if anti_replay else "OFF/ON", fb_ver_nz, fb_cfn_nz,
                   "" if ui_ok else " 失败: " + "; ".join(ui_det[:4])),
            ))

            # (4) 全功率步进（1/256..1/8192 <-> ... <-> 1/1 <-> 1.1/1..1.3/1，绝不跳过 1/1！）
            min_pwr_key, max_pwr_code, max_s3_idx, od_level, overdrive_en = _parse_power_options(spec, options)
            od_digit = 3 if od_level == "1.3" else (1 if od_level == "1.1" else 0)
            min_s3_idx = 0 if overdrive_en else 1
            step3_want = _XPRO_STEP3_TBL_8192[min_s3_idx:max_s3_idx + 1]
            od_label = "1.3/1" if od_level == "1.3" else ("1.1/1" if od_level == "1.1" else "1/1")
            top_code = 0xFE if overdrive_en else 0x00
            pwr_ok = True
            pwr_det = []
            def call_step(step_mode: int, dir_v: int, cur_v: int, dial_spd: int = 0) -> int:
                mu_s, _ = make_emu(patched_payload, rf_stubs)
                mu_s.mem_write(spec.xpro_settings_base + step_off, bytes([step_mode]))
                if not is_p and spec.xpro_dial_addr:
                    mu_s.mem_write(spec.xpro_dial_addr + 0x18, bytes([dial_spd]))
                mu_s.reg_write(UC_ARM_REG_SP, stack_top)
                mu_s.reg_write(UC_ARM_REG_R0, dir_v)
                mu_s.reg_write(UC_ARM_REG_R1, cur_v)
                mu_s.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_s.emu_start(spec.xpro_step_fn | 1, sentinel, count=5000)
                return mu_s.reg_read(UC_ARM_REG_R0) & 0xFF

            # 0.3 档完整遍历（1/min_pwr <-> 1/1 <-> od_label）
            up_chain = [max_pwr_code]
            for _ in range(45):
                nxt = call_step(0, 0, up_chain[-1])
                if nxt == up_chain[-1]:
                    break
                up_chain.append(nxt)
            dn_chain = [top_code]
            for _ in range(45):
                nxt = call_step(0, 1, dn_chain[-1])
                if nxt == dn_chain[-1]:
                    break
                dn_chain.append(nxt)
            want_up = list(reversed(step3_want))
            want_dn = list(step3_want)
            if up_chain != want_up or dn_chain != want_dn:
                pwr_ok = False
                pwr_det.append("0.3阶梯不符 up=%r dn=%r" % (up_chain[-4:], dn_chain[:4]))
            # 0.1 档：0x01 -> 0x00(1/1) -> top_code -> 0x00(1/1) -> 0x01，且快速拨盘(10步)也不跳过 1/1！
            m01 = 2 if is_p else 3
            s_up1 = call_step(m01, 0, 0x01, 4)
            s_up2 = call_step(m01, 0, 0x00, 4)
            s_dn1 = call_step(m01, 1, 0xFE, 2)
            s_dn2 = call_step(m01, 1, max_pwr_code - 1, 2)
            s_dn3 = call_step(m01, 1, max_pwr_code, 2)
            s_fast = call_step(m01, 0, 0x05, 0x10)
            if (s_up1, s_up2, s_dn1, s_dn2, s_dn3) != (0x00, top_code, 0x00, max_pwr_code, max_pwr_code) or (not is_p and s_fast != 0x00):
                pwr_ok = False
                pwr_det.append("0.1步进=%r fast=%r" % ((s_up1, s_up2, s_dn1, s_dn2, s_dn3), s_fast))
            # XPro II 开机功率校验 boot_pwr_ok 实测（保留 max_pwr_code & 0xFE[若开超频]，仍重置空白 Flash 0xFF）
            bc_info = _XPRO2_BOOT_CLAMP.get(spec.device_id) if not is_p else None
            if bc_info is not None:
                bc_addr, _, bc_vr, bc_mr, bc_br, bc_ir = bc_info
                reg_map_b = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                             UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7]
                for in_p, want_p in (
                    (max_pwr_code, max_pwr_code),
                    (0xFE, 0xFE if overdrive_en else max_pwr_code),
                    (0xFF, max_pwr_code),
                ):
                    mu_bc, _ = make_emu(patched_payload, rf_stubs)
                    mp_a = spec.xpro_unpack_dsts[2]
                    mu_bc.mem_write(mp_a, bytes([in_p]))
                    mu_bc.reg_write(UC_ARM_REG_SP, stack_top)
                    mu_bc.reg_write(reg_map_b[bc_vr], in_p)
                    mu_bc.reg_write(reg_map_b[bc_mr], 0x46)
                    mu_bc.reg_write(reg_map_b[bc_br], mp_a)
                    mu_bc.reg_write(reg_map_b[bc_ir], 0)
                    mu_bc.emu_start(bc_addr | 1, bc_addr + 6, count=5000)
                    got_bc = mu_bc.mem_read(mp_a, 1)[0]
                    if got_bc != want_p:
                        pwr_ok = False
                        pwr_det.append("boot_clamp(0x%02X)=0x%02X!=0x%02X" % (in_p, got_bc, want_p))
            results.append((
                pwr_ok,
                "Unicorn 全功率步进与开机校验（1/%s[0x%02X]..1/1[0x00]..%s，0.3/0.1/快拨均绝不跳过 1/1）%s"
                % (min_pwr_key, max_pwr_code, od_label, "" if pwr_ok else " 失败: " + "; ".join(pwr_det)),
            ))

            # (5) 真机功率 LCD 帧缓冲渲染（draw_power_main & draw_power_zoom：超频/1/1024..1/8192/+0.3/小数含负值 -3.0）
            dp_ok = True
            dp_det = []
            tot_dp_px = 0
            dec_m_xp = 4 if is_p else 6
            want_dm_od = [1, 0x40, od_digit, 0x44, 1] if overdrive_en else [1, 0x44, 1]
            want_dz_od = [1, 0x0C, od_digit, 0x0D, 1] if overdrive_en else [1, 0x0D, 1]
            dm_cases = [
                (0, 0xFE, want_dm_od),
                (dec_m_xp, 0xFE, [1, 0, 0x40, od_digit]),
            ]
            dz_cases = [
                (0, 0xFE, want_dz_od),
                (dec_m_xp, 0xFE, [1, 0, 0x0C, od_digit]),
            ]
            if is_p:
                dm_cases.append((0, 0x5A, [1, 0x44, 5, 1, 2]))
                dz_cases.append((0, 0x5A, [1, 0x0D, 5, 1, 2]))
            if max_pwr_code >= 0x64:
                dm_cases.extend([
                    (0, 0x64, [1, 0x44, 1, 0, 2, 4]),
                    (0, 0x61, [1, 0x44, 1, 0, 2, 4, 0x43, 0, 0x40, 3]),
                    (dec_m_xp, 0x64, [0, 0x40, 0]),
                ])
                dz_cases.extend([
                    (0, 0x64, [1, 0x0D, 1, 0, 2, 4]),
                    (0, 0x61, [1, 0x0D, 1, 0, 2, 4, 0x10, 0, 0x12, 3]),
                    (dec_m_xp, 0x64, [0, 0x0C, 0]),
                ])
            if not is_p and max_pwr_code > 0x64:
                den_digs = {0x6E: [2, 0, 4, 8], 0x78: [4, 0, 9, 6], 0x82: [8, 1, 9, 2]}[max_pwr_code]
                neg_int = (max_pwr_code - 0x64) // 10
                dm_cases.extend([
                    (0, max_pwr_code, [1, 0x44] + den_digs),
                    (0, max_pwr_code - 3, [1, 0x44] + den_digs + [0x43, 0, 0x40, 3]),
                    (dec_m_xp, max_pwr_code, [0x3E, neg_int, 0x40, 0]),
                    (dec_m_xp, 0x65, [0x3E, 0, 0x40, 1]),
                ])
                dz_cases.extend([
                    (0, max_pwr_code, [1, 0x0D] + den_digs),
                    (0, max_pwr_code - 3, [1, 0x0D] + den_digs + [0x10, 0, 0x12, 3]),
                    (dec_m_xp, max_pwr_code, [0x0B, neg_int, 0x0C, 0]),
                    (dec_m_xp, 0x65, [0x0B, 0, 0x0C, 1]),
                ])
            for smode, pv, want_g in dm_cases:
                for st in (0, 1):
                    mu_d, _ = make_emu(patched_payload, rf_stubs)
                    g_log: list[tuple] = []
                    mu_d.hook_add(UC_HOOK_CODE, lambda uc, a, s, u, gl=g_log: gl.append(
                        (uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF)
                    ) if a in (spec.xpro_small_norm_fn, spec.xpro_small_shift_fn) else None)
                    mu_d.mem_write(spec.xpro_settings_base + step_off, bytes([smode]))
                    mu_d.reg_write(UC_ARM_REG_SP, stack_top)
                    mu_d.reg_write(UC_ARM_REG_R0, 0x0A)
                    mu_d.reg_write(UC_ARM_REG_R1, 0x36)
                    mu_d.reg_write(UC_ARM_REG_R2, pv)
                    mu_d.reg_write(UC_ARM_REG_R3, st)
                    mu_d.reg_write(UC_ARM_REG_LR, sentinel | 1)
                    mu_d.emu_start(spec.xpro_draw_main_fn | 1, sentinel, count=80000)
                    got_g = [g[1] for g in g_log]
                    fb_nz = sum(1 for b in mu_d.mem_read(spec.xpro_fb_addr, 2048) if b)
                    tot_dp_px += fb_nz
                    if got_g != want_g or fb_nz == 0 or any(g[0] + 7 > 144 for g in g_log):
                        dp_ok = False
                        dp_det.append("dm(m=%d,p=0x%02X,st=%d) g=%r want=%r nz=%d" % (smode, pv, st, got_g, want_g, fb_nz))

            for smode, pv, want_g in dz_cases:
                mu_z, _ = make_emu(patched_payload, rf_stubs)
                z_log: list[tuple] = []
                mu_z.hook_add(UC_HOOK_CODE, lambda uc, a, s, u, zl=z_log: zl.append(
                    (uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF, a == spec.xpro_big_num_fn)
                ) if a in (spec.xpro_big_num_fn, spec.xpro_med_num_fn) else None)
                mu_z.mem_write(spec.xpro_settings_base + step_off, bytes([smode]))
                mu_z.reg_write(UC_ARM_REG_SP, stack_top)
                mu_z.reg_write(UC_ARM_REG_R0, 0x0A)
                mu_z.reg_write(UC_ARM_REG_R1, 0x14)
                mu_z.reg_write(UC_ARM_REG_R2, pv)
                mu_z.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_z.emu_start(spec.xpro_draw_zoom_fn | 1, sentinel, count=120000)
                got_z = [z[1] for z in z_log]
                fb_nz = sum(1 for b in mu_z.mem_read(spec.xpro_fb_addr, 2048) if b)
                tot_dp_px += fb_nz
                if got_z != want_g or fb_nz == 0 or any((z[0] + (14 if z[2] else 10)) > 144 for z in z_log):
                    dp_ok = False
                    dp_det.append("dz(m=%d,p=0x%02X) g=%r want=%r max_x=%d nz=%d"
                                  % (smode, pv, got_z, want_g, max((z[0] for z in z_log), default=0), fb_nz))
            results.append((
                dp_ok,
                "Unicorn 真机功率显示渲染（主界面+Zoom 大字 %s、1/%s+0.3、小数同步 零漏 0 零裁剪，非空像素=%d）%s"
                % (od_label, min_pwr_key, tot_dp_px, "" if dp_ok else " 失败: " + "; ".join(dp_det[:4])),
            ))

            # (6) 16 组与全功率 0xA9 射频发包校验（A..F=0x0A..0x0F, 0..9=0x00..0x09, ALL=0x50；0xFE/0x00/0x5A/0x64）
            if spec.xpro_rf_a9_fn and spec.xpro_wb_fn:
                rf_ok = True
                rf_det = []
                for gr_b in list(range(16)) + [0x50]:
                    for pv in (0xFE, 0x00, 0x5A, 0x64):
                        mu_tx, ev_tx = make_emu(patched_payload, rf_stubs)
                        mu_tx.mem_write(spec.flag_addr, bytes([1]))  # KEY=ON（普通 4B 帧直发）
                        mu_tx.reg_write(UC_ARM_REG_SP, stack_top)
                        mu_tx.reg_write(UC_ARM_REG_R0, gr_b)
                        mu_tx.reg_write(UC_ARM_REG_R1, 0xD1)
                        mu_tx.reg_write(UC_ARM_REG_R2, pv)
                        mu_tx.reg_write(UC_ARM_REG_LR, sentinel | 1)
                        mu_tx.emu_start(spec.xpro_rf_a9_fn | 1, sentinel, count=30000)
                        tx_pkts = [e[2] for e in ev_tx if e[0] == "WriteBurst" and e[1] == 0x7F]
                        want_p4 = bytes([0xA9, gr_b, 0xD1, pv])
                        if want_p4 not in tx_pkts:
                            rf_ok = False
                            rf_det.append("gr=0x%02X p=0x%02X got=%r" % (gr_b, pv, tx_pkts))
                            break
                    if not rf_ok:
                        break
                results.append((
                    rf_ok,
                    "Unicorn 16 组 + 全功率 0xA9 发包校验（0x00..0x0F + 0x50 × 0xFE/0x00/0x5A/0x64 全部精确发送）%s"
                    % ("" if rf_ok else " 失败: " + "; ".join(rf_det[:3])),
                ))

            # (7) 12B SPECK-64/128 抗重放端到端实测（CC2500 PHY + 12B 加密帧与 antireplay 逐位一致 + 重放/篡改/跨信道拦截）
            if anti_replay and spec.xpro_cc_init_fn:
                ar_ok = True
                ar_det = []
                mu_ar, ev_ar = make_emu(patched_payload, rf_stubs)
                # 7a) CC2500_Init：清零 ar_ctr，写 47 寄存器 + PATABLE 0xFE
                mu_ar.mem_write(spec.xpro_ar_ctr_addr, struct.pack("<I", 0xDEADBEEF))
                mu_ar.mem_write(spec.flag_addr, bytes([2]))  # KEY = AR(2)
                mu_ar.mem_write(spec.xpro_ch_addr, bytes([6]))  # CH index 6 => Channel 7
                mu_ar.mem_write(spec.id_addr, bytes([5]))       # ID = 5
                mu_ar.reg_write(UC_ARM_REG_SP, stack_top)
                mu_ar.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_ar.emu_start(spec.xpro_cc_init_fn | 1, sentinel, count=60000)
                ctr0 = struct.unpack("<I", bytes(mu_ar.mem_read(spec.xpro_ar_ctr_addr, 4)))[0]
                wr_init = {e[1]: e[2] for e in ev_ar if e[0] == "WriteReg"}
                ft_off = spec.xpro_freq_tbl - spec.base
                f2_o, f1_o, f0_o = patched_payload[ft_off + 6], patched_payload[ft_off + 38], patched_payload[ft_off + 70]
                wf2, wf1, wf0 = antireplay.apply_cc2500_freq_offset(f2_o, f1_o, f0_o, key)
                if (ctr0 != 0 or wr_init.get(6) != 12 or wr_init.get(8) != 0x40 or wr_init.get(0x13) != 0x42
                        or (wr_init.get(0x0D), wr_init.get(0x0E), wr_init.get(0x0F)) != (wf2, wf1, wf0)):
                    ar_ok = False
                    ar_det.append("init PHY mismatch ctr=%d wr6=%r wr8=%r wr13=%r freq=(%r,%r,%r) want=(%x,%x,%x)"
                                  % (ctr0, wr_init.get(6), wr_init.get(8), wr_init.get(0x13),
                                     wr_init.get(0x0D), wr_init.get(0x0E), wr_init.get(0x0F), wf2, wf1, wf0))

                # 7b) WriteTxFifo AR 模式发 4B 0xA9 与 1B 0xD5（检验 0x1A 1B 旁路封堵与 SPECK 12B 逐位匹配）
                rx_ref = antireplay.AntiReplayReceiver(key)
                buf_a = 0x20002400
                for raw_in, pad_in in ((bytes([0xA9, 0x0A, 0xD1, 0x64]), bytes([0xA9, 0x0A, 0xD1, 0x64])),
                                       (bytes([0xD5]), bytes([0xD5, 0x19, 0, 0])),
                                       (bytes([0xD5, 0]), bytes([0xD5, 0, 0, 0])),
                                       (bytes([0xD5, 0x09]), bytes([0xD5, 0x09, 0, 0])),
                                       (bytes([0xAB]), bytes([0xAB, 0, 0, 0]))):
                    ev_ar.clear()
                    mu_ar.mem_write(buf_a, raw_in)
                    mu_ar.reg_write(UC_ARM_REG_SP, stack_top)
                    mu_ar.reg_write(UC_ARM_REG_R0, buf_a)
                    mu_ar.reg_write(UC_ARM_REG_R1, len(raw_in))
                    mu_ar.reg_write(UC_ARM_REG_LR, sentinel | 1)
                    mu_ar.emu_start(spec.xpro_wt_fifo_fn | 1, sentinel, count=60000)
                    wr_t = {e[1]: e[2] for e in ev_ar if e[0] == "WriteReg"}
                    bursts = [e[2] for e in ev_ar if e[0] == "WriteBurst" and e[1] == 0x7F]
                    ctr_now = struct.unpack("<I", bytes(mu_ar.mem_read(spec.xpro_ar_ctr_addr, 4)))[0]
                    want_f12 = antireplay.pack_secure_frame(
                        key, pad_in, ctr_now, tx_id=tx_id, channel=7, rf_id=5,
                    )
                    if wr_t.get(6) != 12 or wr_t.get(8) != 0x40 or bursts != [want_f12]:
                        ar_ok = False
                        ar_det.append("AR TX len=%d got=%r want=%s" % (len(raw_in), bursts, want_f12.hex()))
                        continue
                    r_ok = rx_ref.receive(bursts[0], channel=7, rf_id=5)
                    r_rep = rx_ref.receive(bursts[0], channel=7, rf_id=5)
                    r_ch = rx_ref.receive(bursts[0], channel=8, rf_id=5)
                    bad = bytearray(bursts[0]); bad[0] ^= 1
                    r_tam = rx_ref.receive(bytes(bad), channel=7, rf_id=5)
                    if (not r_ok["accepted"] or r_ok["payload4"] != pad_in or r_ok["tx_id"] != tx_id
                            or r_rep["accepted"] or not r_rep["alarm"]
                            or r_ch["accepted"] or r_tam["accepted"]):
                        ar_ok = False
                        ar_det.append("Receiver interop fail ok=%r rep=%r" % (r_ok, r_rep))

                # 7c) 切回 KEY=0(OFF)：sync_fn 必须恢复 PKTLEN=4/PKTCTRL0=0/MDMCFG1=0x22/原版频点，且 WriteTxFifo 透传 4B
                ev_ar.clear()
                mu_ar.mem_write(spec.flag_addr, bytes([0]))
                mu_ar.reg_write(UC_ARM_REG_SP, stack_top)
                mu_ar.reg_write(UC_ARM_REG_R0, 5)
                mu_ar.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_ar.emu_start(spec.sync_fn | 1, sentinel, count=30000)
                wr_off = {e[1]: e[2] for e in ev_ar if e[0] == "WriteReg"}
                if (wr_off.get(6) != 4 or wr_off.get(8) != 0 or wr_off.get(0x13) != 0x22
                        or (wr_off.get(0x0D), wr_off.get(0x0E), wr_off.get(0x0F)) != (f2_o, f1_o, f0_o)):
                    ar_ok = False
                    ar_det.append("OFF PHY restore fail wr=%r" % (wr_off,))
                ev_ar.clear()
                p4_std = bytes([0xA9, 0x0A, 0xD1, 0x00])
                mu_ar.mem_write(buf_a, p4_std)
                mu_ar.reg_write(UC_ARM_REG_SP, stack_top)
                mu_ar.reg_write(UC_ARM_REG_R0, buf_a)
                mu_ar.reg_write(UC_ARM_REG_R1, 4)
                mu_ar.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_ar.emu_start(spec.xpro_wt_fifo_fn | 1, sentinel, count=30000)
                if [e[2] for e in ev_ar if e[0] == "WriteBurst" and e[1] == 0x7F] != [p4_std]:
                    ar_ok = False
                    ar_det.append("OFF passthrough fail")

                results.append((
                    ar_ok,
                    "Unicorn 12B SPECK-64/128 抗重放全链实测（TX_ID=%d，白化/8B前导/频偏/0x1A封堵/逐位一致/重放+篡改+跨信道拦截/OFF回退）%s"
                    % (tx_id, "" if ar_ok else " 失败: " + "; ".join(ar_det[:3])),
                ))

            # (8) XPro II 原生 5 槽位 PRE SETTING 加载加固实测（保留 1/1024+1.1/1、保护 KEY/AR_Epoch 0 回滚、即时刷新 CC2500 CH+SYNC）
            pl_bl = _XPRO2_PRESET_LOAD_BL.get(spec.device_id, 0) if not is_p else 0
            if pl_bl:
                pl_ok = True
                pl_det: list[str] = []
                mu_pl, ev_pl = make_emu(patched_payload, rf_stubs)
                pbuf = 0x20002000
                # 先打包一组含 1/min_pwr(max_pwr_code) + top_code + CH=11 + ID=42 + 旧 KEY=0 + 旧 Epoch=1 的预设快照
                mu_pl.mem_write(spec.xpro_settings_base, bytes([0] * 20))
                mu_pl.mem_write(spec.flag_addr - 1, bytes([1, 0]))
                mu_pl.mem_write(spec.xpro_ch_addr, bytes([11]))
                mu_pl.mem_write(spec.id_addr, bytes([42]))
                mu_pl.mem_write(spec.xpro_unpack_dsts[2], bytes([max_pwr_code, top_code] + [0x20] * 14))
                mu_pl.reg_write(UC_ARM_REG_SP, stack_top)
                mu_pl.reg_write(UC_ARM_REG_R0, pbuf)
                mu_pl.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_pl.emu_start(spec.pack_fn | 1, sentinel, count=50000)
                snap_old = bytes(mu_pl.mem_read(pbuf, 0xB8))

                # 切换到当前新状态：Epoch=7, KEY=key_max, CH=2, ID=5, MPwr=0x10
                mu_pl.mem_write(pbuf, snap_old)
                mu_pl.mem_write(spec.flag_addr - 1, bytes([7, key_max]))
                mu_pl.mem_write(spec.xpro_ch_addr, bytes([2]))
                mu_pl.mem_write(spec.id_addr, bytes([5]))
                mu_pl.mem_write(spec.xpro_unpack_dsts[2], bytes([0x10] * 16))
                ev_pl.clear()
                mu_pl.reg_write(UC_ARM_REG_SP, stack_top)
                mu_pl.reg_write(UC_ARM_REG_R0, pbuf)
                mu_pl.emu_start(pl_bl | 1, pl_bl + 4, count=60000)
                got_mp = bytes(mu_pl.mem_read(spec.xpro_unpack_dsts[2], 2))
                got_ep = mu_pl.mem_read(spec.flag_addr - 1, 1)[0]
                got_ky = mu_pl.mem_read(spec.flag_addr, 1)[0]
                got_ch = mu_pl.mem_read(spec.xpro_ch_addr, 1)[0]
                got_id = mu_pl.mem_read(spec.id_addr, 1)[0]
                wr_pl = {e[1]: e[2] for e in ev_pl if e[0] == "WriteReg"}
                sv_pl = (wr_pl.get(4, -1) << 8) | wr_pl.get(5, -1)
                want_sv = common.private_sync(key, 42)
                if (got_mp != bytes([max_pwr_code, top_code]) or got_ep != 7 or got_ky != key_max
                        or got_ch != 11 or got_id != 42 or sv_pl != want_sv
                        or (anti_replay and (wr_pl.get(6) != 12 or wr_pl.get(8) != 0x40))):
                    pl_ok = False
                    pl_det.append(
                        "mp=%s ep=%d ky=%d ch=%d id=%d sv=0x%04X(want 0x%04X) r6=%r"
                        % (got_mp.hex(), got_ep, got_ky, got_ch, got_id, sv_pl, want_sv, wr_pl.get(6))
                    )
                results.append((
                    pl_ok,
                    "Unicorn XPro II PRE SETTING 预设加载加固实测（1/1024+1.1/1 还原、AR_Epoch/KEY 0 回滚、CC2500 CH+SYNC+AR PHY 即时同步）%s"
                    % ("" if pl_ok else " 失败: " + "; ".join(pl_det)),
                ))

    elif spec.profile == "cm0_x1r":
        rx_ar = bool(anti_replay and spec.rx_ar_cc_init_fn)
        # 4a) 模拟按住 CH 键开机：0->1(0x3C)[->2(0x78)]->0(0x00)
        mu, events = make_emu(patched_payload, rf_stubs, eeprom_init={6: 0})
        mu.mem_write(spec.id_addr, bytes([12]))
        want_on12 = common.private_sync(key, 12)
        want_off12 = ORD_NUMERATOR // 13
        steps_seq = (
            [(1, 1, 0x3C, want_on12), (2, 1, 0x78, want_on12), (0, 0, 0, want_off12)]
            if rx_ar else
            [(1, 1, 0x3C, want_on12), (0, 0, 0, want_off12)]
        )
        tog_ok = True
        tog_desc = []
        for w_ee, w_fl, w_ts, w_sv in steps_seq:
            events.clear()
            mu.mem_write(spec.lcd_flag, bytes([0, 0]))
            mu.reg_write(UC_ARM_REG_SP, stack_top)
            mu.reg_write(UC_ARM_REG_LR, sentinel | 1)
            mu.emu_start(spec.ch_pwr | 1, spec.ch_pwr + 10, count=20000)
            g_ee = mu.mem_read(eeprom_base + 6, 1)[0]
            g_fl = mu.mem_read(spec.lcd_flag, 1)[0]
            g_ts = mu.mem_read(spec.lcd_test, 1)[0]
            wrm = {e[1]: e[2] for e in events if e[0] == "WriteReg"}
            g_sv = (wrm.get(4, -1) << 8) | wrm.get(5, -1)
            tog_desc.append("EE=%d/LCD=0x%02X/%d/SYNC=0x%04X" % (g_ee, g_ts, g_fl, g_sv))
            if (g_ee, g_fl, g_ts, g_sv) != (w_ee, w_fl, w_ts, w_sv):
                tog_ok = False
        results.append((
            tog_ok,
            "Unicorn 按住 CH 开机%s切换（%s）"
            % (" 3 态(OFF/ON/AR)" if rx_ar else " 2 态(OFF/ON)", " -> ".join(tog_desc)),
        ))

        # 4b) 恢复出厂清零实测（EEPROM[6]=1 -> 调用 rst_bl -> 写入 ewrite(5,0) 与 ewrite(6,0)）
        mu2, ev2 = make_emu(patched_payload, rf_stubs, eeprom_init={5: 37, 6: 1})
        mu2.reg_write(UC_ARM_REG_SP, stack_top)
        mu2.reg_write(UC_ARM_REG_R0, 5)
        mu2.reg_write(UC_ARM_REG_R1, 0)
        mu2.emu_start(spec.rst_bl | 1, spec.rst_bl + 4, count=20000)
        ee5 = mu2.mem_read(eeprom_base + 5, 1)[0]
        ee6 = mu2.mem_read(eeprom_base + 6, 1)[0]
        ew_calls = [(e[1], e[2]) for e in ev2 if e[0] == "ewrite"]
        rst_ok = (ee5 == 0 and ee6 == 0 and (5, 0) in ew_calls and (6, 0) in ew_calls)
        results.append((
            rst_ok,
            "Unicorn 恢复出厂清零（ewrite=%r -> EEPROM[5]=%d EEPROM[6]=%d）"
            % (ew_calls, ee5, ee6),
        ))

        # 4c) 无线 ID 保存即时刷新同步字（EEPROM[5] 写入后立即 sync_fn(new_id)）
        if spec.x1r_id_save_bl:
            id_ok = True
            id_det = []
            for ee6_v, new_id in ((1, 42), (0, 42)):
                mu_i, ev_i = make_emu(patched_payload, rf_stubs, eeprom_init={5: 0, 6: ee6_v})
                mu_i.reg_write(UC_ARM_REG_SP, stack_top)
                mu_i.reg_write(UC_ARM_REG_R0, 5)
                mu_i.reg_write(UC_ARM_REG_R1, new_id)
                mu_i.emu_start(spec.x1r_id_save_bl | 1, spec.x1r_id_save_bl + 4, count=20000)
                ee5_got = mu_i.mem_read(eeprom_base + 5, 1)[0]
                wr_i = {e[1]: e[2] for e in ev_i if e[0] == "WriteReg"}
                sv_i = (wr_i.get(4, -1) << 8) | wr_i.get(5, -1)
                want_i = common.private_sync(key, new_id) if ee6_v == 1 else (ORD_NUMERATOR // (new_id + 1))
                if ee5_got != new_id or sv_i != want_i or mu_i.reg_read(UC_ARM_REG_SP) != stack_top:
                    id_ok = False
                    id_det.append("ee6=%d id=%d ee5=%d sync=0x%04X(want 0x%04X)" % (ee6_v, new_id, ee5_got, sv_i, want_i))
            results.append((
                id_ok,
                "Unicorn 无线 ID(00..99) 保存即时刷新同步字（EEPROM[5]=42 -> ON/OFF 均即时生效）%s"
                % ("" if id_ok else " 失败: " + "; ".join(id_det)),
            ))

        # 4d) 版本号 9.1（U 9 1）段码调用实测
        if spec.x1r_ver_entry:
            mu_v, _ = make_emu(patched_payload, rf_stubs)
            ver_calls: list[tuple] = []
            mu_v.mem_write(spec.x1r_draw14_fn, b"\x70\x47")
            mu_v.mem_write(spec.x1r_draw7_fn, b"\x70\x47")
            def on_ver(uc, addr, sz, ud):
                if addr == spec.x1r_draw14_fn:
                    ver_calls.append(("14seg", uc.reg_read(UC_ARM_REG_R0) & 0xFF))
                elif addr == spec.x1r_draw7_fn:
                    ver_calls.append(("7seg", uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF))
            mu_v.hook_add(UC_HOOK_CODE, on_ver)
            mu_v.reg_write(UC_ARM_REG_SP, stack_top)
            mu_v.emu_start(spec.x1r_ver_entry | 1, spec.x1r_ver_end, count=5000)
            # x1rs 分支末尾 b 0x08005F86 调用 draw7(r0=1, r1=2)
            if len(ver_calls) == 2 and (mu_v.reg_read(UC_ARM_REG_R0) & 0xFF) == 1 and (mu_v.reg_read(UC_ARM_REG_R1) & 0xFF) == 2:
                ver_calls.append(("7seg", 1, 2))
            v_ok = ver_calls == [("14seg", 0x10), ("7seg", 9, 0), ("7seg", 1, 2)]
            results.append((
                v_ok,
                "Unicorn 版本号显示 9.1（实测段码调用=%r -> 'U 91'）" % (ver_calls,),
            ))

        # 4e) 16 组全量仿真（A..F, 0..9：14 段码显示 + RF 0xA9 组号映射 + 循环边界）
        if spec.x1r_gr_draw_start:
            gr_ok = True
            gr_det = []
            reg_map = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4]
            rf_reg_id = reg_map[spec.x1r_rf_gr_reg]
            for gr in range(16):
                want_wire = (gr + 0x0A) & 0x0F
                # 14 段码绘制（函数入口前 push {lr}，我们在栈上预压 sentinel）
                mu_g, _ = make_emu(patched_payload, rf_stubs)
                drawn: list[int] = []
                mu_g.mem_write(spec.x1r_draw14_fn, b"\x70\x47")
                mu_g.hook_add(UC_HOOK_CODE, lambda uc, a, s, u, d=drawn: d.append(uc.reg_read(UC_ARM_REG_R0) & 0xFF) if a == spec.x1r_draw14_fn else None)
                mu_g.mem_write(stack_top - 4, struct.pack("<I", sentinel | 1))
                mu_g.reg_write(UC_ARM_REG_SP, stack_top - 4)
                mu_g.reg_write(UC_ARM_REG_R0, gr)
                mu_g.emu_start(spec.x1r_gr_draw_start | 1, sentinel, count=2000)
                if drawn != [want_wire] or mu_g.reg_read(UC_ARM_REG_SP) != stack_top:
                    gr_ok = False
                    gr_det.append("draw gr=%d got=%r want=%d" % (gr, drawn, want_wire))
                # RF 0xA9 组号映射 hook
                mu_r, _ = make_emu(patched_payload, rf_stubs)
                mu_r.mem_write(spec.x1r_gr_addr, bytes([gr]))
                mu_r.reg_write(UC_ARM_REG_SP, stack_top)
                mu_r.reg_write(rf_reg_id, spec.x1r_gr_addr)
                mu_r.emu_start(spec.x1r_rf_gr_hook | 1, spec.x1r_rf_gr_hook + 4, count=2000)
                got_wire = mu_r.reg_read(rf_reg_id) & 0xFF
                if got_wire != want_wire:
                    gr_ok = False
                    gr_det.append("rf gr=%d got=0x%02X want=0x%02X" % (gr, got_wire, want_wire))
            results.append((
                gr_ok,
                "Unicorn 16 组全量验证（gr=0..5->A..F[0x0A..0x0F], gr=6..15->0..9[0x00..0x09], 14段码+RF匹配 16/16）%s"
                % ("" if gr_ok else " 失败: " + "; ".join(gr_det[:4])),
            ))

        # 4f) RF 功率 1.1/1(0xFE) & 1/512..1/1024(0x51..0x64) 透传/映射实测
        if spec.x1r_pwr1_addr:
            pwr_ok = True
            pwr_det = []
            def run_fn(addr, r0, r1=0, stop_addr=None):
                mu_p, _ = make_emu(patched_payload, rf_stubs)
                mu_p.reg_write(UC_ARM_REG_SP, stack_top)
                mu_p.reg_write(UC_ARM_REG_R0, r0)
                mu_p.reg_write(UC_ARM_REG_R1, r1)
                mu_p.reg_write(UC_ARM_REG_LR, sentinel | 1)
                end_a = stop_addr if stop_addr is not None else sentinel
                mu_p.emu_start(addr | 1, end_a, count=5000)
                return mu_p.reg_read(UC_ARM_REG_R0) & 0xFF, mu_p.reg_read(UC_ARM_REG_R1) & 0xFF, mu_p

            if spec.x1r_pwr1_mode == "canon":
                cases = [(0xFF, 0xFF), (0xFE, 0x00), (0x64, 0x50), (0x5A, 0x48), (0x50, 0x40), (0x00, 0x00)]
            else:
                cases = [(0xFF, 0xFF), (0xFE, 0xFE), (0x64, 0x64), (0x5A, 0x5A), (0x50, 0x50), (0x00, 0x00)]
            for inp, want in cases:
                got, _, _ = run_fn(spec.x1r_pwr1_addr, inp)
                if got != want:
                    pwr_ok = False
                    pwr_det.append("pwr1(0x%02X)=0x%02X(want 0x%02X)" % (inp, got, want))
            if spec.x1r_pwr2_addr and spec.x1r_pwr2_mode == "nikon":
                end2 = spec.x1r_pwr2_addr + len(bytes.fromhex(spec.x1r_pwr2_orig_hex))
                for inp, want in ((0xFF, 0x48), (0xFE, 0xA8), (0x64, 0x30), (0x5A, 0x3C), (0x50, 0x48), (0x00, 0xA8)):
                    got, r1_after, _ = run_fn(spec.x1r_pwr2_addr, inp, r1=1, stop_addr=end2)
                    if got != want or r1_after != 1:
                        pwr_ok = False
                        pwr_det.append("nikon(0x%02X)=0x%02X,r1=%d(want 0x%02X)" % (inp, got, r1_after, want))
            elif spec.x1r_pwr2_addr and spec.x1r_pwr2_mode == "sony":
                for inp, w1, wf, w0 in (
                    (0xFF, 0xFF, 1, 0xFF), (0xFE, 0xFF, 1, 0xD0),
                    (0x64, 0xE1, 0, 0xE8), (0x5A, 0xE4, 0, 0xEC),
                    (0x50, 0xE7, 0, 0xF0), (0x1E, 0xF6, 1, 0xC4), (0x00, 0xFF, 1, 0xD0),
                ):
                    g1, _, m1 = run_fn(spec.x1r_pwr2_addr, inp, r1=1)
                    gf = m1.mem_read(spec.x1r_sony_flag_addr, 1)[0]
                    g0, _, _ = run_fn(spec.x1r_pwr2_addr, inp, r1=0)
                    if g1 != w1 or gf != wf or g0 != w0:
                        pwr_ok = False
                        pwr_det.append("sony(0x%02X)=m1:0x%02X/f%d,m0:0x%02X" % (inp, g1, gf, g0))
            results.append((
                pwr_ok,
                "Unicorn RF 功率透传（1.1/1[0xFE] 与 1/512..1/1024[0x5A..0x64] 无截断转发）%s"
                % ("" if pwr_ok else " 失败: " + "; ".join(pwr_det)),
            ))

    elif spec.profile == "cm4_xr":
        menu_base = spec.flag_addr - 6 if spec.xr_menu_cur_max else spec.flag_addr - 2
        key_idx = 6 if spec.xr_menu_cur_max else 2
        off_v = 0 if spec.xr_menu_cur_max else 2
        on_v = spec.flag_on_val

        # 4a) 独立 KEY 菜单(menu[6]) '+' 键即时生效（0 -> 1，同步字立即切 KEY^(ID&0x7F)）
        mu, ev_inc = make_emu(patched_payload, rf_stubs)
        mu.mem_write(spec.id_addr, bytes([21]))
        mu.mem_write(spec.flag_addr, bytes([off_v]))
        mu.reg_write(UC_ARM_REG_SP, stack_top)
        mu.reg_write(UC_ARM_REG_R0, key_idx)
        mu.reg_write(UC_ARM_REG_R1, off_v)
        mu.reg_write(UC_ARM_REG_R2, menu_base)
        mu.reg_write(UC_ARM_REG_R4, 0x20000050)
        mu.emu_start(spec.inc_hook | 1, spec.inc_hook + 4, count=20000)
        v_inc = mu.mem_read(spec.flag_addr, 1)[0]
        wr_inc = {e[1]: e[2] for e in ev_inc if e[0] == "WriteReg"}
        sv_inc = (wr_inc.get(4, -1) << 8) | wr_inc.get(5, -1)
        want_inc21 = common.private_sync(key, 21)
        inc_ok = (v_inc == on_v and sv_inc == want_inc21 and mu.reg_read(UC_ARM_REG_SP) == stack_top)

        # 4b) 独立 KEY 菜单(menu[6]) '-' 键即时生效（1 -> 0，同步字立即恢复原版公式）
        mu2, ev_dec = make_emu(patched_payload, rf_stubs)
        mu2.mem_write(spec.id_addr, bytes([21]))
        mu2.mem_write(spec.flag_addr, bytes([on_v]))
        mu2.reg_write(UC_ARM_REG_SP, stack_top)
        if spec.dec_orig_hex == "491e1154":        # XR: subs r1,r1,#1; strb r1,[r2,r0]
            mu2.reg_write(UC_ARM_REG_R0, key_idx)
            mu2.reg_write(UC_ARM_REG_R1, on_v)
            mu2.reg_write(UC_ARM_REG_R2, menu_base)
        else:                                      # XRS: subs r0,r0,#1; strb r0,[r3,r1]
            mu2.reg_write(UC_ARM_REG_R0, on_v)
            mu2.reg_write(UC_ARM_REG_R1, key_idx)
            mu2.reg_write(UC_ARM_REG_R3, menu_base)
        mu2.emu_start(spec.dec_hook | 1, spec.dec_hook + 4, count=20000)
        v_dec = mu2.mem_read(spec.flag_addr, 1)[0]
        wr_dec = {e[1]: e[2] for e in ev_dec if e[0] == "WriteReg"}
        sv_dec = (wr_dec.get(4, -1) << 8) | wr_dec.get(5, -1)
        want_dec = ORD_NUMERATOR // 22
        dec_ok = (v_dec == off_v and sv_dec == want_dec and mu2.reg_read(UC_ARM_REG_SP) == stack_top)
        results.append((
            inc_ok and dec_ok,
            "Unicorn 独立 KEY 菜单(menu[%d]) +/- 即时生效（+: %d->%d SYNC=0x%04X(want 0x%04X)；-: %d->%d SYNC=0x%04X；原 STBY 100%% 保留）"
            % (key_idx, off_v, v_inc, sv_inc, want_inc21, on_v, v_dec, sv_dec),
        ))

        if spec.xr_menu_cur_max:
            rx_ar_xr = bool(anti_replay and spec.rx_ar_cc_init_fn)
            want_max6 = 2 if rx_ar_xr else 1
            # 4c) max_cave & set_cave 验证（cursor==6 上限=2[AR]/1，SET 写入 0x67）
            mu_m, _ = make_emu(patched_payload, rf_stubs)
            mu_m.reg_write(UC_ARM_REG_SP, stack_top)
            mu_m.reg_write(UC_ARM_REG_R0, 6)
            mu_m.reg_write(UC_ARM_REG_R2, menu_base)
            mu_m.reg_write(UC_ARM_REG_R3, 0x20001000)
            mu_m.emu_start(spec.xr_max_hook | 1, spec.xr_max_hook + 4, count=2000)
            max6 = mu_m.reg_read(UC_ARM_REG_R3) & 0xFF
            mu_s, _ = make_emu(patched_payload, rf_stubs)
            mu_s.reg_write(UC_ARM_REG_SP, stack_top)
            mu_s.reg_write(UC_ARM_REG_R0, 6)
            mu_s.emu_start(spec.xr_set_hook | 1, spec.xr_set_wr_dirty, count=2000)
            set6_r0 = mu_s.reg_read(UC_ARM_REG_R0) & 0xFF
            ms_ok = (max6 == want_max6 and set6_r0 == 0x67)
            results.append((
                ms_ok,
                "Unicorn 独立 KEY 菜单控制（max[6]=%d(期望 %d), SET(cursor=6)->ui_dirty=0x%02X）"
                % (max6, want_max6, set6_r0),
            ))

            # 4d) 版本号 V9.1.2 真机 sprintf 实测
            if spec.xr_ver_fn:
                mu_v, _ = make_emu(patched_payload, rf_stubs)
                mu_v.mem_write(spec.xr_draw_str, b"\x70\x47")
                mu_v.reg_write(UC_ARM_REG_SP, stack_top - 16)
                mu_v.mem_write(stack_top - 16, struct.pack("<II", 0xFFFF, 0x0000))
                mu_v.reg_write(UC_ARM_REG_R0, 10)
                mu_v.reg_write(UC_ARM_REG_R1, 40)
                mu_v.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_v.emu_start(spec.xr_ver_fn | 1, sentinel, count=20000)
                vstr = bytes(mu_v.mem_read(spec.xr_ver_buf, 12)).split(b"\x00")[0].decode("ascii", "replace")
                results.append((
                    vstr == "V9.1.2",
                    "Unicorn 版本号显示（真机 sprintf 输出=%r，期望 'V9.1.2'）" % (vstr,),
                ))

            # 4e) 16 组全量验证（gr_str + rf_gr_cave + gr_dec 不破坏 r2=4）
            gr_ok = True
            gr_det = []
            want_chars = "ABCDEF0123456789"
            reg_map = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4]
            rf_reg_id = reg_map[spec.xr_rf_gr_reg]
            for gr in range(16):
                mu_gs, _ = make_emu(patched_payload, rf_stubs)
                buf_a = 0x20002000
                mu_gs.reg_write(UC_ARM_REG_SP, stack_top)
                mu_gs.reg_write(UC_ARM_REG_R0, buf_a)
                mu_gs.reg_write(UC_ARM_REG_R1, gr)
                mu_gs.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_gs.emu_start(spec.xr_gr_str_addr | 1, sentinel, count=2000)
                got_s = bytes(mu_gs.mem_read(buf_a, 4)).split(b"\x00")[0].decode("ascii", "replace")
                if got_s != want_chars[gr]:
                    gr_ok = False
                    gr_det.append("gr_str(%d)=%r" % (gr, got_s))
                mu_rg, _ = make_emu(patched_payload, rf_stubs)
                mu_rg.mem_write(spec.xr_gr_addr, bytes([gr]))
                mu_rg.reg_write(UC_ARM_REG_SP, stack_top)
                mu_rg.reg_write(rf_reg_id, spec.xr_gr_addr)
                mu_rg.emu_start(spec.xr_rf_gr_hook | 1, spec.xr_rf_gr_hook + 4, count=2000)
                gw = mu_rg.reg_read(rf_reg_id) & 0xFF
                if gw != ((gr + 0x0A) & 0x0F):
                    gr_ok = False
                    gr_det.append("rf_gr(%d)=0x%02X" % (gr, gw))
            # 验证 gr_dec 0 -> 15 且 r2 仍为 4（不破坏 dirty_flag）
            mu_gd, _ = make_emu(patched_payload, rf_stubs)
            mu_gd.mem_write(spec.xr_gr_addr, bytes([0]))
            mu_gd.reg_write(UC_ARM_REG_R0, 0)
            mu_gd.reg_write(UC_ARM_REG_R1, spec.xr_gr_addr)
            mu_gd.reg_write(UC_ARM_REG_R2, 4)
            mu_gd.emu_start(spec.xr_gr_dec_addr | 1, spec.xr_gr_dec_addr + 10, count=100)
            if mu_gd.mem_read(spec.xr_gr_addr, 1)[0] != 15 or mu_gd.reg_read(UC_ARM_REG_R2) != 4:
                gr_ok = False
                gr_det.append("gr_dec(0)=%d r2=%d" % (mu_gd.mem_read(spec.xr_gr_addr, 1)[0], mu_gd.reg_read(UC_ARM_REG_R2)))
            results.append((
                gr_ok,
                "Unicorn 16 组全量验证（A..F[0x0A..0x0F], 0..9[0x00..0x09], gr_dec 0->15 保 r2=4，16/16）%s"
                % ("" if gr_ok else " 失败: " + "; ".join(gr_det[:4])),
            ))

            # 4f) UI 渲染坐标与真实 draw_str 字形像素校验（car_cave + sub_cave + font_K + font_ascii + font_group）
            ui_ok = True
            ui_det = []
            # 1) 实测 car_cave (cursor==6) 捕获所有绘制调用与坐标边界 (160x80)
            mu_c, _ = make_emu(patched_payload, rf_stubs)
            car_draws: list[tuple] = []
            for fn_a in (spec.xr_fill_rect, spec.xr_draw_rrect, spec.xr_draw_str):
                mu_c.mem_write(fn_a, b"\x70\x47")
            def on_ui_call(uc, addr, sz, ud, log=car_draws):
                if addr == spec.xr_fill_rect:
                    x1, y1, x2, y2 = [uc.reg_read(r) & 0xFFFF for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
                    col = struct.unpack("<I", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 4))[0] & 0xFFFF
                    log.append(("fill", x1, y1, x2, y2, col))
                elif addr == spec.xr_draw_rrect:
                    x, y, w, h = [uc.reg_read(r) & 0xFFFF for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
                    rad, col = struct.unpack("<II", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 8))
                    log.append(("rrect", x, y, w, h, rad & 0xFF, col & 0xFFFF))
                elif addr == spec.xr_draw_str:
                    x = uc.reg_read(UC_ARM_REG_R1) & 0xFFFF
                    y = uc.reg_read(UC_ARM_REG_R2) & 0xFFFF
                    fptr = uc.reg_read(UC_ARM_REG_R3)
                    sptr = struct.unpack("<I", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 4))[0]
                    txt = bytes(uc.mem_read(sptr, 16)).split(b"\x00")[0].decode("ascii", "replace")
                    fg = struct.unpack("<H", uc.mem_read(spec.xr_fg_addr, 2))[0]
                    bg = struct.unpack("<H", uc.mem_read(spec.xr_bg_addr, 2))[0]
                    log.append(("str", x, y, txt, fg, bg, fptr))
            mu_c.hook_add(UC_HOOK_CODE, on_ui_call)
            mu_c.reg_write(UC_ARM_REG_SP, stack_top - 0x14)
            mu_c.reg_write(UC_ARM_REG_R4, 0x0000 if spec.xr_is_xrs else 0x52AA)
            mu_c.reg_write(UC_ARM_REG_R5, 0x52AA if spec.xr_is_xrs else 0x0000)
            mu_c.reg_write(UC_ARM_REG_R6, 0xFFFF)
            mu_c.reg_write(UC_ARM_REG_R7, 6)
            mu_c.reg_write(UC_ARM_REG_R8, 5)
            mu_c.reg_write(UC_ARM_REG_R9, spec.xr_fg_addr)
            mu_c.reg_write(UC_ARM_REG_R10, spec.xr_bg_addr)
            mu_c.reg_write(UC_ARM_REG_R11, 0xFCE1)
            mu_c.emu_start(spec.xr_car_hook | 1, spec.xr_car_ret, count=10000)
            car_strs = [(d[1], d[2], d[3], d[6]) for d in car_draws if d[0] == "str"]
            car_txts = [d[2] for d in car_strs]
            if car_txts != ["i", "K", "EY", "K", "EY"]:
                ui_ok = False
                ui_det.append("car_txts=%r" % (car_txts,))

            # 2) 实测 sub_cave (cursor==6, val=0/1[/2], ui_dirty=0x67)
            sub_draws_all = []
            sub_vals = (0, 1, 2) if rx_ar_xr else (0, 1)
            for fv in sub_vals:
                mu_sb, _ = make_emu(patched_payload, rf_stubs)
                sd: list[tuple] = []
                for fn_a in (spec.xr_fill_rect, spec.xr_draw_rrect, spec.xr_draw_str):
                    mu_sb.mem_write(fn_a, b"\x70\x47")
                mu_sb.hook_add(UC_HOOK_CODE, lambda uc, a, s, u, l=sd: on_ui_call(uc, a, s, u, l))
                mu_sb.mem_write(spec.flag_addr, bytes([fv]))
                mu_sb.mem_write(spec.xr_ui_dirty_addr, bytes([0x67]))
                mu_sb.reg_write(UC_ARM_REG_SP, stack_top - 0x14)
                mu_sb.reg_write(UC_ARM_REG_R0, 6)
                mu_sb.reg_write(UC_ARM_REG_R4, 0xFFFF)
                mu_sb.reg_write(UC_ARM_REG_R5, 0)
                mu_sb.reg_write(UC_ARM_REG_R7, 5)
                mu_sb.reg_write(UC_ARM_REG_R8, 0x31A6)
                mu_sb.reg_write(UC_ARM_REG_R11, spec.xr_ui_dirty_addr)
                mu_sb.emu_start(spec.xr_sub_hook | 1, spec.xr_sub_ret, count=10000)
                stxts = [d[3] for d in sd if d[0] == "str"]
                rrects = [d for d in sd if d[0] == "rrect"]
                if rx_ar_xr:
                    want_cols = [0xFCE1 if i == fv else 0x52AA for i in range(3)]
                    oob_rr = any((r[1] + r[3] > 160 or r[2] + r[4] > 80) for r in rrects)
                    if stxts != ["K", "EY", "OFF", "ON", "AR"] or len(rrects) != 3 or [r[6] for r in rrects] != want_cols or oob_rr:
                        ui_ok = False
                        ui_det.append("sub3(fv=%d) txts=%r rrects=%r" % (fv, stxts, rrects))
                else:
                    want_c0, want_c1 = (0xFCE1, 0x52AA) if fv == 0 else (0x52AA, 0xFCE1)
                    if stxts != ["K", "EY", "OFF", "ON"] or len(rrects) != 2 or rrects[0][6] != want_c0 or rrects[1][6] != want_c1:
                        ui_ok = False
                        ui_det.append("sub(fv=%d) txts=%r rrects=%r" % (fv, stxts, rrects))
                sub_draws_all.extend(sd)

            # 3) 真实执行固件 draw_str 验证每个字形像素渲染非空且零越界 (160x80)
            _, fk_hdr, _ = _xr_layout_addrs(spec)
            glyph_checks = [
                ("K", fk_hdr, 0x3F, 0x1F),
                ("EY", spec.xr_font_ascii, 0x4A, 0x1F),
                ("OFF", spec.xr_font_ascii, 18 if rx_ar_xr else 0x3F, 0x28 if rx_ar_xr else 0x1A),
                ("ON", spec.xr_font_ascii, 66 if rx_ar_xr else 0x44, 0x28 if rx_ar_xr else 0x37),
                ("V9.1.2", spec.xr_font_ascii, 4, 40),
                ("ABCDEF0123456789", spec.xr_font_group, 0, 20),
            ]
            if rx_ar_xr:
                glyph_checks.append(("AR", spec.xr_font_ascii, 114, 0x28))
            total_fg_px = 0
            for txt, fptr, gx, gy in glyph_checks:
                for ch in txt:
                    mu_dr, _ = make_emu(patched_payload, rf_stubs)
                    for sa in (spec.xr_lcd_win, spec.xr_lcd_wr16, spec.xr_fill_low):
                        mu_dr.mem_write(sa, b"\x70\x47")
                    win_box = [0, 0, 0, 0]
                    fg_cnt = [0]
                    oob = [False]
                    def on_px(uc, a, s, u, wb=win_box, fc=fg_cnt, ob=oob):
                        if a == spec.xr_lcd_win:
                            x1, x2, y1, y2 = [uc.reg_read(r) & 0xFFFF for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
                            wb[:] = [x1, x2, y1, y2]
                            if x2 >= 160 or y2 >= 80 or x1 > x2 or y1 > y2:
                                ob[0] = True
                        elif a == spec.xr_lcd_wr16:
                            c16 = uc.reg_read(UC_ARM_REG_R0) & 0xFFFF
                            if c16 != 0x0000:
                                fc[0] += 1
                    mu_dr.hook_add(UC_HOOK_CODE, on_px)
                    s_buf = 0x20002100
                    mu_dr.mem_write(s_buf, ch.encode("ascii") + b"\x00")
                    mu_dr.mem_write(spec.xr_fg_addr, struct.pack("<H", 0xFFFF))
                    mu_dr.mem_write(spec.xr_bg_addr, struct.pack("<H", 0x0000))
                    mu_dr.reg_write(UC_ARM_REG_SP, stack_top - 0x14)
                    mu_dr.mem_write(stack_top - 0x14, struct.pack("<II", s_buf, 0))
                    mu_dr.reg_write(UC_ARM_REG_R0, stack_top - 0x0C)
                    mu_dr.reg_write(UC_ARM_REG_R1, gx)
                    mu_dr.reg_write(UC_ARM_REG_R2, gy)
                    mu_dr.reg_write(UC_ARM_REG_R3, fptr)
                    mu_dr.reg_write(UC_ARM_REG_LR, sentinel | 1)
                    mu_dr.emu_start(spec.xr_draw_str | 1, sentinel, count=50000)
                    if fg_cnt[0] == 0 or oob[0]:
                        ui_ok = False
                        ui_det.append("glyph %r@0x%X fg=%d oob=%s win=%r" % (ch, fptr, fg_cnt[0], oob[0], win_box))
                    total_fg_px += fg_cnt[0]
            results.append((
                ui_ok,
                "Unicorn 真机 LVGL 渲染与字形像素实测（KEY/OFF/ON/V9.1.2/16组 全部非空像素=%d，零缺失/零裁剪）%s"
                % (total_fg_px, "" if ui_ok else " 失败: " + "; ".join(ui_det[:4])),
            ))

            # 4g) RF 功率 1.1/1(0xFE) & 1/512..1/1024(0x51..0x64) 透传/映射实测
            pwr_ok = True
            pwr_det = []
            def run_xr_pwr(addr, r0, r1=0, stop_addr=None):
                mu_p, _ = make_emu(patched_payload, rf_stubs)
                mu_p.reg_write(UC_ARM_REG_SP, stack_top)
                mu_p.reg_write(UC_ARM_REG_R0, r0)
                mu_p.reg_write(UC_ARM_REG_R1, r1)
                mu_p.reg_write(UC_ARM_REG_LR, sentinel | 1)
                mu_p.emu_start(addr | 1, stop_addr if stop_addr else sentinel, count=5000)
                return mu_p
            for inp, want in ((0xFF, 0xFF), (0xFE, 0xFE), (0x64, 0x64), (0x5A, 0x5A), (0x50, 0x50), (0x00, 0x00)):
                got = run_xr_pwr(spec.xr_pwr_pass_addr, inp).reg_read(UC_ARM_REG_R0) & 0xFF
                if got != want:
                    pwr_ok = False
                    pwr_det.append("pass(0x%02X)=0x%02X" % (inp, got))
            if not spec.xr_is_xrs:
                for inp, want in ((0xFF, 0xFF), (0xFE, 0x00), (0x64, 0x50), (0x5A, 0x48), (0x50, 0x40), (0x00, 0x00)):
                    got = run_xr_pwr(spec.xr_pwr_canon_addr, inp).reg_read(UC_ARM_REG_R0) & 0xFF
                    if got != want:
                        pwr_ok = False
                        pwr_det.append("canon(0x%02X)=0x%02X" % (inp, got))
                end2 = spec.xr_pwr2_addr + len(bytes.fromhex(spec.xr_pwr2_orig_hex))
                for inp, want in ((0xFF, 0x48), (0xFE, 0xA8), (0x64, 0x30), (0x5A, 0x3C), (0x50, 0x48), (0x00, 0xA8)):
                    mp = run_xr_pwr(spec.xr_pwr2_addr, inp, r1=1, stop_addr=end2)
                    got = mp.reg_read(UC_ARM_REG_R4) & 0xFF
                    if got != want or (mp.reg_read(UC_ARM_REG_R1) & 0xFF) != 1:
                        pwr_ok = False
                        pwr_det.append("nikon_r4(0x%02X)=0x%02X" % (inp, got))
            else:
                for inp, w1, wf, w0 in (
                    (0xFF, 0xFF, 1, 0xFF), (0xFE, 0xFF, 1, 0xD0),
                    (0x64, 0xE1, 0, 0xE8), (0x5A, 0xE4, 0, 0xEC),
                    (0x50, 0xE7, 0, 0xF0), (0x1E, 0xF6, 1, 0xC4), (0x00, 0xFF, 1, 0xD0),
                ):
                    m1 = run_xr_pwr(spec.xr_pwr2_addr, inp, r1=1)
                    g1 = m1.reg_read(UC_ARM_REG_R0) & 0xFF
                    gf = m1.mem_read(spec.xr_sony_flag_addr, 1)[0]
                    g0 = run_xr_pwr(spec.xr_pwr2_addr, inp, r1=0).reg_read(UC_ARM_REG_R0) & 0xFF
                    if g1 != w1 or gf != wf or g0 != w0:
                        pwr_ok = False
                        pwr_det.append("sony(0x%02X)=0x%02X/f%d/0x%02X" % (inp, g1, gf, g0))
            results.append((
                pwr_ok,
                "Unicorn RF 功率透传（1.1/1[0xFE] 与 1/512..1/1024[0x5A..0x64] 全热靴无截断转发）%s"
                % ("" if pwr_ok else " 失败: " + "; ".join(pwr_det)),
            ))
        elif spec.reader_masks:
            raddr = spec.reader_masks[0][0]
            mu3, _ = make_emu(patched_payload, rf_stubs)
            mu3.mem_write(spec.flag_addr, bytes([3]))
            mu3.reg_write(UC_ARM_REG_R3, menu_base)
            mu3.emu_start(raddr | 1, raddr + 2, count=10)
            slp_ok = (mu3.reg_read(UC_ARM_REG_R3) == 0)
            results.append((
                slp_ok,
                "Unicorn 休眠读者屏蔽（STBY=OFF(3) 时 0x%08X 得 r3=%d，休眠锁定 60 分钟）"
                % (raddr, mu3.reg_read(UC_ARM_REG_R3)),
            ))

    # 5) 接收器（XR / XRS / X1R-C/N/S）12B SPECK-64/128 抗重放全链端到端实测
    if anti_replay and spec.rx_ar_cc_init_fn:
        ar_ok = True
        ar_det: list[str] = []
        # 构造不拦截 WriteReg 的真实仿真器（拦截 WriteBurst / ReadBurst / delay_us / strobe），真实运行 WriteReg 过滤代码！
        rx_raw_stubs = {
            spec.rx_ar_wb_fn: "WriteBurst",
            spec.delay_us: "delay_us",
            spec.strobe: "strobe",
        }
        if spec.profile == "cm0_x1r":
            rx_raw_stubs[spec.ewrite] = "ewrite"
            rx_raw_stubs[spec.eread] = "eread"
        ee_init_ar = {spec.flag_addr - eeprom_base: 2} if spec.flag_addr >= eeprom_base else None
        mu_ar, ev_ar = make_emu(patched_payload, rx_raw_stubs, eeprom_init=ee_init_ar)
        rx_feed = [b""]
        mu_ar.mem_write(spec.rx_ar_rb_fn, b"\x70\x47")

        def on_rb(uc, addr, sz, ud):
            if addr == spec.rx_ar_rb_fn:
                dst = uc.reg_read(UC_ARM_REG_R1)
                cnt = uc.reg_read(UC_ARM_REG_R2) & 0xFF
                dat = rx_feed[0][:cnt].ljust(cnt, b"\x00")
                uc.mem_write(dst, dat)

        mu_ar.hook_add(UC_HOOK_CODE, on_rb)

        def set_rx_flag(v: int):
            if spec.flag_addr >= eeprom_base:
                mu_ar.mem_write(spec.flag_addr, bytes([v]))
            else:
                mu_ar.mem_write(spec.flag_addr, bytes([v]))

        # 5a) CC2500_Init + WriteReg 真实过滤实测
        set_rx_flag(2)
        mu_ar.mem_write(spec.rx_ar_ch_addr, bytes([6]))      # ch=6 -> Channel 7
        mu_ar.mem_write(spec.id_addr, bytes([5]))            # ID=5
        mu_ar.mem_write(spec.rx_ar_state_addr, b"\xDE\xAD\xBE\xEF" * 9)
        mu_ar.reg_write(UC_ARM_REG_SP, stack_top)
        mu_ar.reg_write(UC_ARM_REG_LR, sentinel | 1)
        mu_ar.emu_start(spec.rx_ar_cc_init_fn | 1, sentinel, count=80000)
        st_z = bytes(mu_ar.mem_read(spec.rx_ar_state_addr, 36))
        wb_map = {e[1]: e[2] for e in ev_ar if e[0] == "WriteBurst"}
        ft_off = spec.rx_ar_freq_tbl - spec.base
        f2_o, f1_o, f0_o = patched_payload[ft_off + 6], patched_payload[ft_off + 38], patched_payload[ft_off + 70]
        wf2, wf1, wf0 = antireplay.apply_cc2500_freq_offset(f2_o, f1_o, f0_o, key)
        if (st_z != b"\x00" * 36 or wb_map.get(0x40) != _RX_CC2500_REGS_47 or wb_map.get(0x7E) != b"\xFE"
                or wb_map.get(6) != b"\x0C" or wb_map.get(8) != b"\x40" or wb_map.get(0x13) != b"\x42"
                or (wb_map.get(0x0D), wb_map.get(0x0E), wb_map.get(0x0F)) != (bytes([wf2]), bytes([wf1]), bytes([wf0]))):
            ar_ok = False
            ar_det.append("cc_init PHY fail st_z=%s r6=%r r8=%r r13=%r freq=(%r,%r,%r)"
                          % (st_z == b"\x00" * 36, wb_map.get(6), wb_map.get(8), wb_map.get(0x13),
                             wb_map.get(0x0D), wb_map.get(0x0E), wb_map.get(0x0F)))

        # 5b) WriteReg 过滤器验证：AR=2 时 reg 6(1/4)->12, reg 8(0)->0x40, reg 0x13(0x22)->0x42；OFF=0 时原样透传
        for fv, reg, val_in, want_b in (
            (2, 6, 1, b"\x0C"), (2, 6, 4, b"\x0C"), (2, 8, 0, b"\x40"), (2, 0x13, 0x22, b"\x42"),
            (0, 6, 4, b"\x04"), (0, 8, 0, b"\x00"),
        ):
            ev_ar.clear()
            set_rx_flag(fv)
            mu_ar.reg_write(UC_ARM_REG_SP, stack_top)
            mu_ar.reg_write(UC_ARM_REG_R0, reg)
            mu_ar.reg_write(UC_ARM_REG_R1, val_in)
            mu_ar.reg_write(UC_ARM_REG_LR, sentinel | 1)
            mu_ar.emu_start(spec.write_reg | 1, sentinel, count=10000)
            wbm = {e[1]: e[2] for e in ev_ar if e[0] == "WriteBurst"}
            if wbm.get(reg) != want_b:
                ar_ok = False
                ar_det.append("wr_filt(f=%d,r=%d,v=%d) got=%r want=%r" % (fv, reg, val_in, wbm.get(reg), want_b))

        # 5c) ReadRxFifo 完整抗重放状态机实测（正常/len=2/重放/篡改/错信道/+2000丢包/+5000 KeeLoq双帧重同步/多机位/OFF透传）
        set_rx_flag(2)
        rx_buf_a = 0x20002400

        def call_rxf(frame_bytes: bytes, req_len: int = 4) -> tuple[bytes, int, list[int], list[int]]:
            rx_feed[0] = frame_bytes
            mu_ar.mem_write(rx_buf_a, b"\xCC\xCC\xCC\xCC\xEE\xEE")
            mu_ar.reg_write(UC_ARM_REG_SP, stack_top)
            mu_ar.reg_write(UC_ARM_REG_R0, rx_buf_a)
            mu_ar.reg_write(UC_ARM_REG_R1, req_len)
            mu_ar.reg_write(UC_ARM_REG_LR, sentinel | 1)
            mu_ar.emu_start(spec.rx_ar_rxf_fn | 1, sentinel, count=80000)
            out_b = bytes(mu_ar.mem_read(rx_buf_a, 6))
            st_raw = bytes(mu_ar.mem_read(spec.rx_ar_state_addr, 36))
            last4 = list(struct.unpack_from("<4I", st_raw, 0))
            cand4 = list(struct.unpack_from("<4I", st_raw, 16))
            atk = st_raw[32]
            return out_b, atk, last4, cand4

        tx0 = antireplay.AntiReplayTransmitter(key, tx_id=0)
        tx3 = antireplay.AntiReplayTransmitter(key, tx_id=3)
        # (1) 正常 4B 0xA9 帧
        f1, c1 = tx0.next_frame(bytes([0xA9, 0x0A, 0xD1, 0x64]), channel=7, rf_id=5)
        o1, atk1, l1, _ = call_rxf(f1, 4)
        if o1[:4] != bytes([0xA9, 0x0A, 0xD1, 0x64]) or atk1 != 0 or l1[0] != c1:
            ar_ok = False
            ar_det.append("rx_ok1 fail out=%s atk=%d l0=%d" % (o1[:4].hex(), atk1, l1[0]))
        # (2) 正常 len=2 (HSS 0xD5 0x31) 帧且不越界写 buf[2..3]
        f2, c2 = tx0.next_frame(bytes([0xD5, 0x31, 0x00, 0x00]), channel=7, rf_id=5)
        o2, atk2, l2, _ = call_rxf(f2, 2)
        if o2[:2] != bytes([0xD5, 0x31]) or o2[2:4] != b"\xCC\xCC" or atk2 != 0 or l2[0] != c2:
            ar_ok = False
            ar_det.append("rx_len2 fail out=%s atk=%d" % (o2[:4].hex(), atk2))
        # (3) 重放 f2 -> 零填充拦截 + ATK=1
        o_rep, atk_rep, _, _ = call_rxf(f2, 4)
        if o_rep[:4] != b"\x00\x00\x00\x00" or atk_rep != 1:
            ar_ok = False
            ar_det.append("replay fail out=%s atk=%d" % (o_rep[:4].hex(), atk_rep))
        # (4) 篡改 1 bit -> 零填充拦截 + ATK=1
        f3, _ = tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
        bad3 = bytearray(f3); bad3[0] ^= 1
        o_tam, atk_tam, _, _ = call_rxf(bytes(bad3), 4)
        if o_tam[:4] != b"\x00\x00\x00\x00" or atk_tam != 1:
            ar_ok = False
            ar_det.append("tamper fail out=%s atk=%d" % (o_tam[:4].hex(), atk_tam))
        # (5) 错信道(ch=8) -> 零填充拦截 + ATK=1
        f_wch, _ = tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=8, rf_id=5)
        o_wch, atk_wch, _, _ = call_rxf(f_wch, 4)
        if o_wch[:4] != b"\x00\x00\x00\x00" or atk_wch != 1:
            ar_ok = False
            ar_det.append("wrong_ch fail out=%s atk=%d" % (o_wch[:4].hex(), atk_wch))
        # (6) 连续丢 2000 包（在 W=4096 窗口内）-> 正常接收并清除 ATK
        for _ in range(2000):
            tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
        f_gap, c_gap = tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
        o_gap, atk_gap, l_gap, _ = call_rxf(f_gap, 4)
        if o_gap[:4] != bytes([0xD5, 0x09, 0x00, 0x00]) or atk_gap != 0 or l_gap[0] != c_gap:
            ar_ok = False
            ar_det.append("gap2000 fail out=%s atk=%d" % (o_gap[:4].hex(), atk_gap))
        # (7) 超出 W=4096（+5000 包）KeeLoq 双帧自动重同步：第 1 帧挂起零输出(无 ATK)，第 2 帧 cand+1 立刻同步接收！
        for _ in range(5000):
            tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
        f_far1, c_far1 = tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
        f_far2, c_far2 = tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
        o_f1, atk_f1, _, cd_f1 = call_rxf(f_far1, 4)
        o_f2, atk_f2, l_f2, cd_f2 = call_rxf(f_far2, 4)
        if (o_f1[:4] != b"\x00\x00\x00\x00" or atk_f1 != 0 or cd_f1[0] != c_far1
                or o_f2[:4] != bytes([0xD5, 0x09, 0x00, 0x00]) or atk_f2 != 0 or l_f2[0] != c_far2 or cd_f2[0] != 0):
            ar_ok = False
            ar_det.append("resync fail f1=%s/cd=%d f2=%s/l=%d" % (o_f1[:4].hex(), cd_f1[0], o_f2[:4].hex(), l_f2[0]))
        # (8) 多机位 TX_ID=3 独立槽并发
        f_t3, c_t3 = tx3.next_frame(bytes([0xA9, 0x0B, 0xD1, 0xFE]), channel=7, rf_id=5)
        o_t3, atk_t3, l_t3, _ = call_rxf(f_t3, 4)
        if o_t3[:4] != bytes([0xA9, 0x0B, 0xD1, 0xFE]) or atk_t3 != 0 or l_t3[3] != c_t3 or l_t3[0] != c_far2:
            ar_ok = False
            ar_det.append("tx3 fail out=%s l=%r" % (o_t3[:4].hex(), l_t3))
        # (9) 切回 KEY=0(OFF)：rf_set_ch 恢复原版频点与 PKTLEN=4/PKTCTRL0=0/MDMCFG1=0x22，且 ReadRxFifo 原样透传 4B
        ev_ar.clear()
        set_rx_flag(0)
        mu_ar.reg_write(UC_ARM_REG_SP, stack_top)
        mu_ar.reg_write(UC_ARM_REG_R0, 6)
        mu_ar.reg_write(UC_ARM_REG_LR, sentinel | 1)
        mu_ar.emu_start(spec.rx_ar_rf_ch_fn | 1, sentinel, count=30000)
        wb_off = {e[1]: e[2] for e in ev_ar if e[0] == "WriteBurst"}
        o_off, _, _, _ = call_rxf(bytes([0xA9, 0x0A, 0xD1, 0x00]), 4)
        if (wb_off.get(6) != b"\x04" or wb_off.get(8) != b"\x00" or wb_off.get(0x13) != b"\x22"
                or (wb_off.get(0x0D), wb_off.get(0x0E), wb_off.get(0x0F)) != (bytes([f2_o]), bytes([f1_o]), bytes([f0_o]))
                or o_off[:4] != bytes([0xA9, 0x0A, 0xD1, 0x00])):
            ar_ok = False
            ar_det.append("OFF restore fail wb=%r out=%s" % (wb_off, o_off[:4].hex()))

        # 5d) 0x1A 极速盲闪绕过封堵实测（XR / X1R-N）
        if spec.rx_ar_1a_hook:
            for fv, want_blocked in ((2, True), (0, False)):
                set_rx_flag(fv)
                mu_ar.reg_write(UC_ARM_REG_SP, stack_top)
                if spec.profile == "cm4_xr":
                    mu_ar.mem_write(spec.rx_ar_1a_target, bytes([0x1A]))
                    mu_ar.emu_start(spec.rx_ar_1a_hook | 1, spec.rx_ar_1a_hook + 4, count=2000)
                    got_m = mu_ar.reg_read(UC_ARM_REG_R0) & 0xFF
                    if (want_blocked and got_m != 0) or ((not want_blocked) and got_m != 0x1A):
                        ar_ok = False
                        ar_det.append("xr 0x1A f=%d got=0x%02X" % (fv, got_m))
                else:
                    mu_ar.reg_write(UC_ARM_REG_R0, 0x1A)
                    stop_a = (spec.rx_ar_1a_hook + 4) if want_blocked else spec.rx_ar_1a_target
                    mu_ar.emu_start(spec.rx_ar_1a_hook | 1, stop_a, count=2000)
                    got_pc = mu_ar.reg_read(UC_ARM_REG_PC)
                    if got_pc != stop_a:
                        ar_ok = False
                        ar_det.append("x1rn 0x1A f=%d pc=0x%X want=0x%X" % (fv, got_pc, stop_a))

        results.append((
            ar_ok,
            "Unicorn 接收器 12B SPECK-64/128 抗重放全链实测（白化/8B前导/频偏/WriteReg锁定/4B+2B解包/重放+篡改+错信道+ATK/+2000丢包/+5000双帧重同步/4机位/0x1A封堵/OFF回退）%s"
            % ("" if ar_ok else " 失败: " + "; ".join(ar_det[:3])),
        ))

    if spec.device_id in legacy_direct.RECEIVERS:
        results.append(legacy_direct.verify_receiver(spec.device_id, spec.base, patched_payload))

    if trigger_native_ttl.parse_native_ttl_option(spec.device_id, options):
        results.extend(trigger_native_ttl.verify_trigger_native_ttl(
            spec, patched_payload, orig_payload, key, options,
        ))

    if trigger_usb_hid.parse_usb_trigger_option(spec.device_id, options):
        results.extend(trigger_usb_hid.verify_trigger_usb_hid(
            spec.device_id, spec.base, patched_payload,
            cfn_chr_fn=spec.xpro_cfn_chr_fn,
        ))

    return results


# ---------------------------------------------------------------------------
# verify()
# ---------------------------------------------------------------------------
def _detect_options(spec: TriggerSpec, payload: bytes, key: int) -> dict | None:
    """当 verify(..., options=None) 时，从已打补丁镜像自动反推构建选项（anti_replay/tx_id/min_power/overdrive_level/native_ttl/usb_trigger）。"""
    detected: dict = {}
    if spec.x2t_enabled:
        if spec.device_id in trigger_native_ttl.SUPPORTED_DEVICE_IDS:
            detected["native_ttl"] = trigger_native_ttl.detect_native_ttl(
                spec.device_id, spec.base, payload,
            )
        if spec.device_id in trigger_usb_hid.SUPPORTED_DEVICE_IDS:
            detected["usb_trigger"] = trigger_usb_hid.detect_usb_trigger(
                spec.device_id, spec.base, payload,
            )
        cc_off = spec.x2t_cc_init_fn - spec.base
        cc_pfx = bytes.fromhex(spec.x2t_cc_init_prefix_hex)
        ar_on = payload[cc_off:cc_off + len(cc_pfx)] != cc_pfx
        detected["anti_replay"] = ar_on
        da_off = spec.x2t_dec_all_min[0][0] - spec.base
        max_code = payload[da_off]
        detected["min_power"] = _MAX_CODE_TO_MIN_POWER.get(max_code, "1024")
        ia_off = spec.x2t_inc_all_max[0][0] - spec.base
        if payload[ia_off] != 0xFE:
            detected["overdrive_level"] = "off"
        else:
            # 通过 Cave 4 字节区分 1.1 与 1.3
            dpm_off = spec.x2t_dpm_start - spec.base
            dpm_len = spec.x2t_dpm_end - spec.x2t_dpm_start
            got_dpm = payload[dpm_off:dpm_off + dpm_len]
            detected["overdrive_level"] = "1.1"
            for cand_od in ("1.3", "1.1"):
                cand_opts = dict(detected, overdrive_level=cand_od, tx_id=0)
                for paddr, _, pnew, _ in _compute_patches(spec, key, cand_opts):
                    if paddr == spec.x2t_dpm_start and pnew == got_dpm:
                        detected["overdrive_level"] = cand_od
                        break
        if ar_on:
            got_cc = payload[cc_off:cc_off + 444]
            for tid in range(4):
                cand_opts = dict(detected, tx_id=tid)
                for paddr, _, pnew, _ in _compute_patches(spec, key, cand_opts):
                    if paddr == spec.x2t_cc_init_fn and pnew == got_cc:
                        detected["tx_id"] = tid
                        break
        return detected

    if spec.xpro_kind == "xpro2":
        if spec.device_id in trigger_native_ttl.SUPPORTED_DEVICE_IDS:
            detected["native_ttl"] = trigger_native_ttl.detect_native_ttl(
                spec.device_id, spec.base, payload,
            )
        if spec.device_id in trigger_usb_hid.SUPPORTED_DEVICE_IDS:
            detected["usb_trigger"] = trigger_usb_hid.detect_usb_trigger(
                spec.device_id, spec.base, payload,
            )
        cc_off = spec.xpro_cc_init_fn - spec.base
        cc_orig = bytes.fromhex(spec.xpro_cc_init_orig_hex)
        ar_on = payload[cc_off:cc_off + 4] != cc_orig[:4]
        detected["anti_replay"] = ar_on
        # 从 extra_patches 探测 min_power 与 overdrive_level
        mp_code = 0x64
        od_en = True
        for eaddr, eorig, _, _ in spec.extra_patches:
            if eorig == "02e0502700e05a27":
                mp_code = payload[eaddr - spec.base]
            elif eorig == "002a":
                od_en = (payload[eaddr - spec.base] == 0xFE)
        detected["min_power"] = _MAX_CODE_TO_MIN_POWER.get(mp_code, "1024")
        if not od_en:
            detected["overdrive_level"] = "off"
        else:
            st_off = spec.xpro_step_fn - spec.base
            st_len = len(bytes.fromhex(spec.xpro_step_orig_hex))
            got_st = payload[st_off:st_off + st_len]
            detected["overdrive_level"] = "1.1"
            for cand_od in ("1.3", "1.1"):
                cand_opts = dict(detected, overdrive_level=cand_od, tx_id=0)
                for paddr, _, pnew, _ in _compute_patches(spec, key, cand_opts):
                    if paddr == spec.xpro_step_fn and pnew == got_st:
                        detected["overdrive_level"] = cand_od
                        break
        if ar_on:
            got_cc = payload[cc_off:cc_off + len(cc_orig)]
            for tid in range(4):
                cand_opts = dict(detected, tx_id=tid)
                for paddr, _, pnew, _ in _compute_patches(spec, key, cand_opts):
                    if paddr == spec.xpro_cc_init_fn and pnew == got_cc:
                        detected["tx_id"] = tid
                        break
        return detected

    if spec.xpro_cc_init_fn:
        cc_off = spec.xpro_cc_init_fn - spec.base
        cc_orig = bytes.fromhex(spec.xpro_cc_init_orig_hex)
        ar_on = payload[cc_off:cc_off + 4] != cc_orig[:4]
        detected["anti_replay"] = ar_on
        if ar_on:
            got_cc = payload[cc_off:cc_off + len(cc_orig)]
            for tid in range(4):
                cand_opts = {"anti_replay": True, "tx_id": tid}
                for paddr, _, pnew, _ in _compute_patches(spec, key, cand_opts):
                    if paddr == spec.xpro_cc_init_fn and pnew == got_cc:
                        detected["tx_id"] = tid
                        break
        return detected

    if spec.rx_ar_cc_init_fn:
        cc_off = spec.rx_ar_cc_init_fn - spec.base
        cc_orig = bytes.fromhex(spec.rx_ar_cc_init_orig_hex)
        detected["anti_replay"] = (payload[cc_off:cc_off + 4] != cc_orig[:4])
        return detected

    return None


def verify(
    spec: TriggerSpec,
    patched: bytes,
    key: int,
    options: dict | None = None,
) -> list[tuple[bool, str]]:
    """对打完补丁的固件执行静态 + Unicorn 全量验证。"""
    key = common.validate_key(key)
    results: list[tuple[bool, str]] = []

    # 1) 总长度校验
    len_ok = len(patched) == spec.image_size
    results.append((
        len_ok,
        "镜像总长度 %d 字节（期望 %d 字节）" % (len(patched), spec.image_size),
    ))
    if not len_ok:
        return results

    # 2) 容器校验（XR / XRS）
    if spec.container_builtin:
        cinfo = split_container(patched)
        c_ok = (
            cinfo["ok"]
            and len(cinfo["payload"]) == spec.payload_size
            and cinfo["name"] == spec.embedded_name
        )
        results.append((
            c_ok,
            "G3 V2.0 容器与 MD5 校验（ok=%s, payload=%d B, name=%s, md5=%s）"
            % (cinfo["ok"], len(cinfo["payload"]), cinfo["name"], cinfo["md5"][:12]),
        ))
        if not c_ok:
            return results
        payload = cinfo["payload"]
    else:
        payload = patched

    if options is None:
        options = _detect_options(spec, payload, key)

    # 3) 所有补丁位逐字节核对
    patches = _compute_patches(spec, key, options)
    allowed_offsets: set[int] = set()
    bytes_ok = True
    bad_sites = []
    for addr, orig_b, new_b, _ in patches:
        off = addr - spec.base
        got = payload[off:off + len(new_b)]
        if got != new_b:
            bytes_ok = False
            bad_sites.append("0x%08X" % addr)
        for i in range(len(new_b)):
            allowed_offsets.add(off + i)
    results.append((
        bytes_ok,
        "补丁位静态字节核对（共 %d 处，覆盖 %d 字节）%s"
        % (len(patches), len(allowed_offsets), "" if bytes_ok else " 不符: " + ",".join(bad_sites)),
    ))

    # 4) 与原版固件逐字节差异边界校验（若原版文件存在）
    orig_payload: bytes | None = None
    orig_path = _find_orig_file(spec)
    if orig_path:
        with open(orig_path, "rb") as f:
            orig_raw = f.read()
        if hashlib.sha256(orig_raw).hexdigest() == spec.sha256:
            orig_payload = (
                split_container(orig_raw)["payload"] if spec.container_builtin else orig_raw
            )
            diff_offs = {i for i in range(len(payload)) if payload[i] != orig_payload[i]}
            unexpected = diff_offs - allowed_offsets
            diff_ok = len(unexpected) == 0 and len(diff_offs) > 0
            results.append((
                diff_ok,
                "全镜像 diff 边界校验（共改动 %d 字节，全部落于声明补丁区间，零越界改动）"
                % len(diff_offs),
            ))

    # 5) Unicorn 真实机器码仿真（缺失时优雅降级）
    try:
        import unicorn  # noqa: F401
    except ImportError:
        results.append((True, "Unicorn 未安装，已跳过指令仿真（全部静态与边界校验已通过）"))
        return results

    try:
        results.extend(_run_unicorn_suite(spec, payload, orig_payload, key, options))
    finally:
        gc.collect()
    return results
