# -*- coding: utf-8 -*-
"""Godox AD600Pro V1.9 —— 独立 C.Fn「KEY」菜单项 + 1/1024 原版标定解锁 + 独立 1.1/1 满放压榨 + V9.1.2/RX 标识 + 16 组。

固件格式
--------
* 原版文件：``devices/ad600pro/firmware/AD600pro_V1.90.dfu``（68,409 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 68,100 B，加载基址 ``0x08003000``）。
* 输出保持标准 ST DfuSe v1.1a 格式并重算 USB DFU CRC32，可直接用官方 Godox G2 刷入。

独立 C.Fn 菜单第 13 项 KEY（不劫持 LIGHT，原版背光 100% 保留）
-------------------------------------------------------------
* 原版 12 项 C.Fn（0..11）扩展为 13 项（0..12），第 4 项 **LIGHT**（背光 12sec/OFF/ON）
  100% 原版功能保留；
* 新增第 13 项（Page 3 Row 0）独立菜单 **KEY**（``OFF(0) / ON(1)``），运行态存于独立空闲 SRAM
  ``0x20001835``（紧邻 ``OD11_FLAG=0x20001834``，绝不触碰 ``0x200012A0`` ``hadc``），
  持久化存于 Flash 参数缓冲区未用字偏移 ``0x2000133C + 0x9C``；
* ``KEY = ON`` (1) -> CC2500 同步字 = ``KEY ^ (ID & 0x7F)``（ID=0 时等于 KEY，支持 CH + ID 01..99 双隔离）；
* ``KEY = OFF`` (0) -> 原版公式 ``50024 // (ID + 1)``；
* 改动 ``KEY`` 或 ``ID`` 均立即刷新 CC2500 SYNC1/SYNC0，恢复出厂设置时自动清零 ``KEY=OFF``
  并默认启用 16 组（``0..9 = 0x00..0x09, A..F = 0x0A..0x0F, ALL = 0x50``）。

版本与模式标识
--------------
* C.Fn 顶栏版本由 ``Ver 1.9`` 改为 ``Ver 9.1.2``；
* C.Fn 无线模式项由 ``SLAVE`` 改为 ``RX``（无残余像素）；
* 滚动条查表索引钳位至 ``min(idx, 11)``，确保第 13 项不越界读取。

功率解锁与独立 1.1/1（不升压、不跳过 1/1、支持 RF 0xFE）
--------------------------------------------------------
* 全部 6 张原版旧表指针始终重定向至原版标定 101 档 ``t3/t5`` 表（Rev0/Rev1/Rev2 全覆盖）；
* ``unlock_1024=True``（默认）：101 档 ``1/1024..1/1``（含全部 7 条引闪/HSS 路径、COLOR 电压保护、
  造型灯钳位、t.1 显示与 1/1024 点阵渲染）；
* ``overdrive_11=True``（默认）：通过独立 ``OD11_FLAG (0x20001834)`` 实现严格
  ``1/2+0.9 <-> 1/1 (5000/5400us) <-> 1.1/1 (8000/8500us)`` 步进，不改动任何充电电压；
* 2.4G RF ``0xA9`` 远程功率接收支持 ``0x00..0x64``（自动清 ``OD11=0``）与 ``0xFE``（置 ``1/1 + OD11=1``）。
"""
from __future__ import annotations

import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import native_ttl_rx  # noqa: E402
from families import studio_direct  # noqa: E402
from families import hss_cm0  # noqa: E402
from families import cm0_dfuse as fam  # noqa: E402

from families import studio_panel  # noqa: E402

DEVICE = {
    "id": "ad600pro",
    "name": "Godox AD600Pro",
    "kind": "flash",
    "model": "AD600Pro",
    "firmware_version": "V9.1.2",
    "image": "devices/ad600pro/firmware/AD600pro_V1.90.dfu",
    "base": 0x08003000,
    "sha256": "c5ee8043cb2dc86ae2c54558820f21cc44d4b80067bd462a22e72687e72649ac",
    "out_name": "AD600pro_V9.1.2_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "notes": "新增独立 C.Fn 第 13 项 KEY（OFF/ON/AR 三态：OFF=原版 / ON=KEY^ID / AR=12B SPECK-64/128 抗重放，Flash 0x9C 独立持久化），100% 保留原版 LIGHT 背光；"
             "KEY=ON/AR 时 CC2500 同步字=KEY^(ID&0x7F)（支持 Wireless ID OFF/01..99 双隔离），AR 模式额外启用 12B SPECK-64/128 滚动码 + 32-bit MAC + 硬件白化 + 8B 前导 + 密钥频偏 + 0x1A 盲闪封堵。"
             "机内版本显示 Ver 9.1.2，C.Fn 菜单 SLAVE 改为 RX，默认 16 组（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）；"
             "默认解锁原版 101 档 1/1024 + 独立 1.1/1（含 RF 0xFE 接收与全部 7 条引闪路径）及点阵主屏 [KEY] 胶囊。"
             "ST DfuSe .dfu 重新封装并核对长度及 CRC。G2 刷写与回退待实测。",
    "usage": {
        "on": "进入 C.Fn 菜单翻至第 13 项 KEY：ON(1) 开启私有密钥，AR(2) 开启 12B SPECK 抗重放，OFF(0) 关闭",
        "tip": "改动 KEY 或 ID 立即生效（AR 模式同步刷新白化/8B前导/密钥频偏）；原版 LIGHT 背光 100% 保留；默认 16 组、1/1024 与独立 1.1/1",
        "toggle": "C.Fn 菜单新增独立项 KEY（OFF / ON / AR 三态循环，改值即时生效）",
        "on_state": "ON: SYNC = KEY ^ (ID & 0x7F)；AR: 额外启用 12B SPECK-64/128 滚动码 + 32-bit MAC + 白化 + 8B 前导 + 密钥频偏；主屏顶部点亮反白 [KEY] 徽章",
        "off_state": "恢复原版公式 50024/(ID+1) 及 4B 原版空口帧；主屏顶部 [KEY] 徽章熄灭",
        "indicator": "C.Fn 第 13 项 KEY=ON/AR（开启 ui_redesign 时主屏同步显示 [KEY] 反白胶囊徽章）",
        "side_effect": "无（原版 LIGHT / BEEP / DELAY / GROUP 等全部 C.Fn 项 100% 保留）",
        "persistence": "是（独立保存于 Flash 参数区未用槽位 0x9C，恢复出厂自动清零）",
    },
    "options": [
        {
            "id": "unlock_1024",
            "type": "bool",
            "default": True,
            "label": "解锁原版标定 1/1024 超低功率档",
            "description": "使用 ROM 内置 101 档原版 TTL/HSS 标定表扩展手动功率下限 1/256 -> 1/1024（全 3 硬件版本，含 COLOR 电压保护、RF 远程接收与 1/1024 点阵渲染）",
            "filename_tag": "1024",
        },
        {
            "id": "unlock_512",
            "type": "bool",
            "default": False,
            "label": "兼容 1/512 低功率档（关闭 unlock_1024 时生效）",
            "description": "仅在关闭 unlock_1024 时启用 91 档 1/512 解锁；unlock_1024 开启时优先使用 1/1024",
            "filename_tag": "512",
        },
        {
            "id": "ui_redesign",
            "type": "bool",
            "default": True,
            "label": "点阵液晶 UI 重构（主屏 [KEY] 徽章 + 分隔线优化）",
            "description": "在主拍摄界面顶部栏空白区实时显示反白 [KEY] 密钥状态胶囊，并增加顶部双线视觉分隔修饰",
            "filename_tag": "ui",
        },
        {
            "id": "overdrive_11",
            "type": "bool",
            "default": True,
            "label": "1.1/1 满放压榨档（安全拉长 1/1 脉宽释尽余电，不升压）",
            "description": "不改动高压电容充电电压，也不跳过 1/1；在 1/1 之上增加独立 1.1/1 档（5000->8000us / Rev2 5400->8500us）并支持 RF 0xFE 远程触发",
            "filename_tag": {False: "no11"},
        },
        fam.ar_mod.ANTI_REPLAY_OPTION,
    ],
}

# ---------------------------------------------------------------------------
# 内存与死代码槽规划（6 个 162 B 释放表槽均已永久重定向至 t3/t5）
# ---------------------------------------------------------------------------
_DEFAULT_IRQ_TRAP = struct.pack("<I", 0x080030E7)
_VOLT_GUARD_ADDR = 0x08003040     # vec[16..21] (24 B)
_T1_COLOR_ADDR = 0x08003068       # vec[26..30] (20 B)
_MOD_CLAMP_ADDR = 0x08003080      # vec[32..34] (12 B)
_COLOR_PULSE6_ADDR = 0x08003090   # vec[36..41] (24 B)
_COLOR_PULSE7_ADDR = 0x080030A8   # vec[42..47] (24 B)

_OD11_FLAG_ADDR = 0x20001834      # 1 B 空闲 SRAM（msp=0x20001830 以上，Reset 清 0）
_KEY_FLAG_ADDR = 0x20001835       # 1 B 独立 KEY 开关（Reset 清 0，EE_Load 从 Flash+0x9C 恢复）
_NTTL_STATE_RAM = 0x20001838      # 4 B 多品牌 Native TTL 状态块 (+0=HDR,+1=WIRE,+2=MASK,+3=EFF)
_NTTL_C1_VA = 0x0800DD9E          # 48 B delay_us 副本洞 #1 (64 callers -> 0x0800DE9C)
_NTTL_C2_VA = 0x0800E244          # 48 B delay_us 副本洞 #2 (14 callers -> 0x0800DE9C，B.N 跨度 +1190B)
_NTTL_DELAY_KEEP = 0x0800DE9C
_NTTL_DELAY_CALLERS: tuple[tuple[int, tuple[int, ...]], ...] = (
    (0x0800DD9E, (
        0x080035E4, 0x080040DA, 0x080040EC, 0x080040FC, 0x08004114, 0x08004164, 0x08004174, 0x08005202,
        0x08006D3C, 0x08006D4C, 0x08006D58, 0x080070F2, 0x08007102, 0x08007398, 0x080073AA, 0x08007456,
        0x080074A2, 0x08007910, 0x08007986, 0x08007B92, 0x08009D60, 0x08009DC6, 0x08009E36, 0x0800A060,
        0x0800A2C2, 0x0800A2D2, 0x0800A2E2, 0x0800A2FA, 0x0800A324, 0x0800A35A, 0x0800A36A, 0x0800ABC6,
        0x0800ABD6, 0x0800AC30, 0x0800AC40, 0x0800AF44, 0x0800B472, 0x0800B482, 0x0800B6D2, 0x0800B6E2,
        0x0800B6F4, 0x0800B704, 0x0800B712, 0x0800BABC, 0x0800BAD2, 0x0800C21A, 0x0800C232, 0x0800C662,
        0x0800C68E, 0x0800C69E, 0x0800D850, 0x0800D8C4, 0x0800D8D4, 0x0800D8E4, 0x0800D906, 0x0800D93A,
        0x0800D96E, 0x0800D97E, 0x0800DA28, 0x0800DA38, 0x0800DACC, 0x0800DB1A, 0x0800DDDC, 0x0800DE42,
    )),
    (0x0800E244, (
        0x0800E29C, 0x0800E2AC, 0x0800E2DA, 0x0800E312, 0x0800E328, 0x0800E346, 0x0800E37A, 0x0800E38A,
        0x0800E3B0, 0x0800E3C0, 0x0800E3D0, 0x0800E3F6, 0x0800E414, 0x0800E424,
    )),
)
_M_POWER_ADDR = 0x2000013F
_FB_ADDR = 0x20000394

_REV0_T1_VA = 0x08012BA6          # 162 B: LCD 1/1024 + 1.1/1 渲染引擎
_REV0_T4_VA = 0x08012E56          # 162 B: 常驻核心洞 #1 (Reset / C.Fn KEY 增减 / EE_Load / EE_Save / RF RX)
_REV1_T1_VA = 0x08012FC2          # 162 B: ui_redesign 主屏 [KEY] 胶囊 + 双分隔线
_REV1_T4_VA = 0x08013272          # 162 B: overdrive_11 COLOR=1 脉宽增强 helper
_REV2_T1_VA = 0x080133DE          # 162 B: overdrive_11 拨轮独立步进 + C0E0 脉宽缩放
_REV2_T4_VA = 0x0801368E          # 162 B: 常驻核心洞 #2 (Ver 9.1.2 / C.Fn Page3 KEY / 滚动条钳位 / FactoryReset)

_REV0_T1_ORIG = bytes.fromhex(
    "6f0071007300760079007b007e0080008200850087008a008d00910094009700"
    "9b009f00a300a700ab00af00b400b900be00c300c800cd00d400da00e100e800"
    "ee00f500fc0004010b0113011d01270131013b01450154015e016d017c019001"
    "9f01ae01c201d601ea01fe011c023a02580276029402bc02e402160348038403"
    "ca0310046004b00414057805dc0572060807d0079808c409f00a800cd80e3011"
    "8813"
)
_REV1_T1_ORIG = bytes.fromhex(
    "6f0071007400760079007b007d0080008200850087008a008e00910095009800"
    "9b009f00a200a600a900ae00b300b800bd00c200c600cb00d000d500da00e200"
    "ea00f200fa0002010a0112011a0122012a01380146015501630171017f018d01"
    "9c01aa01b801d301ee01090224023f025a0275029002ab02c6020b0350039503"
    "da031f046404a904ee04330578052206a4066c07340860098c0aea0bde0dcc10"
    "8813"
)

_UI_BAT_BL_VA = 0x08005438
_BAT_ICON_FN_VA = 0x080063D8
_DRAW_SMALL_VA = 0x080058CC
_DRAW_MENU_VA = 0x0800591C
_DRAW_13X20_VA = 0x08005A24
_DRAW_24X32_VA = 0x08005AF0
_DRAW_6X16_VA = 0x08005C10
_CFN_INVERT_VA = 0x08004C88
_SYNC_FN_VA = 0x0800CAC8
_EE_SAVE_COMMIT_VA = 0x08007130


def _effective_power_mode(norm_opts: dict) -> str | None:
    if norm_opts.get("unlock_1024"):
        return "1024"
    if norm_opts.get("unlock_512"):
        return "512"
    return None


_ad600_orig_bytes = fam.OriginalDfu(DEVICE)


# ---------------------------------------------------------------------------
# 常驻核心洞 #1 (Rev0 t4 @0x08012E58, <=160 B):
#   rst_va / cfn_dec_key_va / cfn_inc_key_va / ee_load_key_va / ee_save_key_va / rf_rx_power_va
# ---------------------------------------------------------------------------
def _build_core1_cave(max_mp: int, od_on: bool, ar_on: bool = True) -> tuple[bytes, dict[str, int]]:
    a = _REV0_T4_VA + 2
    assert a % 4 == 0
    code = bytearray()
    syms: dict[str, int] = {}

    # 1) rst_va: 清零 OD11_FLAG (0x20001834) 与 KEY_FLAG (0x20001835)，然后跳原版 Reset 0x080030D5
    syms["rst"] = a + len(code)
    ldr_rst_flags = len(code)
    code += b"\x00\x00"                                  # ldr r0, =_OD11_FLAG_ADDR (4B aligned)
    code += fam.t_movs_imm(1, 0)
    code += fam.t_strh_imm(1, 0, 0)                      # 同时清零 OD11_FLAG & KEY_FLAG
    ldr_rst_fn = len(code)
    code += b"\x00\x00"                                  # ldr r0, =0x080030D5
    code += fam.t_bx_reg(0)                              # bx  r0

    # 2) cfn_dec_key (hook @0x08004F64, 替代 cmp r1,#7; beq 0x8004f82):
    #    r0=settings_base(0x20001294), r1=cfn_idx; 原函数栈帧 {r3..r7, lr}
    syms["cfn_dec"] = a + len(code)
    code += fam.t_cmp_imm(1, 12)
    bne_dec_chk7 = len(code)
    code += b"\x00\x00"
    ldr_dec_kf = len(code)
    code += b"\x00\x00"                                  # ldr r3, =_OD11_FLAG_ADDR
    code += fam.t_ldrb_imm(2, 3, 1)                      # r2 = KEY_FLAG
    if ar_on:
        code += fam.t_cmp_imm(2, 0)
        bne_d1 = len(code); code += b"\x00\x00"
        code += fam.t_movs_imm(2, 3)                     # 0 -> 3-1 = 2 (AR)
        code[bne_d1:bne_d1 + 2] = fam.t_bcond(a + bne_d1, a + len(code), 0x1)
        code += fam.t_subs_imm8(2, 1)
    else:
        code += fam.t_movs_imm(1, 1)
        code += fam.t_eors(2, 1)
    code += fam.t_strb_imm(2, 3, 1)                      # 更新 KEY_FLAG
    code += fam.t_ldrb_imm(0, 0, 9)                      # r0 = settings[9] (ID)
    code += fam.t_bl(a + len(code), _SYNC_FN_VA)
    code += fam.t_pop((1 << 3) | (1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True)
    dec_chk7_va = a + len(code)
    code += fam.t_cmp_imm(1, 7)
    bne_dec_ret = len(code)
    code += b"\x00\x00"
    ldr_dec_7 = len(code)
    code += b"\x00\x00"                                  # ldr r3, =0x08004F83
    code += fam.t_bx_reg(3)
    dec_ret_va = a + len(code)
    code += fam.t_bx_lr()

    # 3) cfn_inc_key (hook @0x08009A08, 替代 ldrb r3,[r2,r0]; adds r3,#1):
    #    r0=cfn_idx, r1=0(非12路径须保持!), r2=settings_base; 原函数栈帧 {r4..r6, lr}
    syms["cfn_inc"] = a + len(code)
    code += fam.t_cmp_imm(0, 12)
    bne_inc_norm = len(code)
    code += b"\x00\x00"
    ldr_inc_kf = len(code)
    code += b"\x00\x00"                                  # ldr r3, =_OD11_FLAG_ADDR
    code += fam.t_ldrb_imm(0, 3, 1)
    if ar_on:
        code += fam.t_adds_imm8(0, 1)
        code += fam.t_cmp_imm(0, 2)
        bls_i1 = len(code); code += b"\x00\x00"
        code += fam.t_movs_imm(0, 0)                     # 2+1 -> 0 (OFF)
        code[bls_i1:bls_i1 + 2] = fam.t_bcond(a + bls_i1, a + len(code), 0x9)
    else:
        code += fam.t_movs_imm(1, 1)
        code += fam.t_eors(0, 1)
    code += fam.t_strb_imm(0, 3, 1)                      # 更新 KEY_FLAG
    code += fam.t_ldrb_imm(0, 2, 9)                      # r0 = settings[9] (ID)
    code += fam.t_bl(a + len(code), _SYNC_FN_VA)
    code += fam.t_pop((1 << 4) | (1 << 5) | (1 << 6), pc=True)
    inc_norm_va = a + len(code)
    code += fam.t_ldrb_reg(3, 2, 0)                      # 原 0x08009A08
    code += fam.t_adds_ri(3, 3, 1)                       # 原 0x08009A0A
    code += fam.t_bx_lr()

    # 4) ee_load_key (hook @0x0800BD30, 替代 ldr r0,=0x2000133C; adds r0,#0x80):
    #    r4, r5 死寄存器; 返回 r0 = 0x200013BC
    syms["ee_load"] = a + len(code)
    ldr_eel_buf = len(code)
    code += b"\x00\x00"                                  # ldr r0, =0x2000133C
    code += fam.t_adds_imm8(0, 0x80)                     # r0 = 0x200013BC
    code += fam.t_ldr_imm(5, 0, 7)                       # r5 = [0x2000133C + 0x9C]
    code += fam.t_cmp_imm(5, 2 if ar_on else 1)
    bls_eel_ok = len(code)
    code += b"\x00\x00"
    code += fam.t_movs_imm(5, 0)                         # 非法/擦除态(>max) 归零
    eel_ok_va = a + len(code)
    ldr_eel_kf = len(code)
    code += b"\x00\x00"                                  # ldr r4, =_OD11_FLAG_ADDR
    code += fam.t_strb_imm(5, 4, 1)                      # KEY_FLAG = r5
    code += fam.t_bx_lr()

    # 5) rf_rx_power (hook @0x0800C38E, r0=目标地址 0x2000013F/0x20000140, r2=RF 功率字节, r1/r3 死):
    syms["rf_rx"] = a + len(code)
    ldr_rf_mp = len(code)
    code += b"\x00\x00"                                  # ldr r1, =_M_POWER_ADDR
    ldr_rf_od = len(code)
    code += b"\x00\x00"                                  # ldr r3, =_OD11_FLAG_ADDR
    code += fam.t_cmp_imm(2, 0xFE)
    bne_rf_norm = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(2, 0)                         # 0xFE -> 1/1 (mp=0)
    code += fam.t_strb_imm(2, 0, 0)
    code += fam.t_cmp_rr(0, 1)                           # r0 == m_power ?
    bne_rf_ret1 = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(1, 1 if od_on else 0)
    code += fam.t_strb_imm(1, 3, 0)                      # OD11 = 1 (or 0 if od_on=False)
    rf_ret_va = a + len(code)
    code += fam.t_bx_lr()
    rf_norm_va = a + len(code)
    code += fam.t_cmp_rr(0, 1)                           # r0 == m_power ?
    bne_rf_chkff = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(1, 0)
    code += fam.t_strb_imm(1, 3, 0)                      # 普通功率清 OD11=0
    rf_chkff_va = a + len(code)
    code += fam.t_cmp_imm(2, 0xFF)
    beq_rf_st = len(code); code += b"\x00\x00"
    code += fam.t_cmp_imm(2, max_mp)
    bls_rf_st = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(2, max_mp)
    rf_st_va = a + len(code)
    code += fam.t_strb_imm(2, 0, 0)
    code += fam.t_bx_lr()

    while len(code) % 4 != 0:
        code += fam.t_nop()
    lit_flags = a + len(code)
    code += struct.pack("<I", _OD11_FLAG_ADDR)
    lit_rst = a + len(code)
    code += struct.pack("<I", 0x080030D5)
    lit_dec7 = a + len(code)
    code += struct.pack("<I", 0x08004F83)
    lit_buf = a + len(code)
    code += struct.pack("<I", 0x2000133C)
    lit_mp = a + len(code)
    code += struct.pack("<I", _M_POWER_ADDR)

    # 回填文字池
    code[ldr_rst_flags:ldr_rst_flags + 2] = fam.t_ldr_lit(0, a + ldr_rst_flags, lit_flags)
    code[ldr_rst_fn:ldr_rst_fn + 2] = fam.t_ldr_lit(0, a + ldr_rst_fn, lit_rst)
    code[ldr_dec_kf:ldr_dec_kf + 2] = fam.t_ldr_lit(3, a + ldr_dec_kf, lit_flags)
    code[ldr_dec_7:ldr_dec_7 + 2] = fam.t_ldr_lit(3, a + ldr_dec_7, lit_dec7)
    code[ldr_inc_kf:ldr_inc_kf + 2] = fam.t_ldr_lit(3, a + ldr_inc_kf, lit_flags)
    code[ldr_eel_buf:ldr_eel_buf + 2] = fam.t_ldr_lit(0, a + ldr_eel_buf, lit_buf)
    code[ldr_eel_kf:ldr_eel_kf + 2] = fam.t_ldr_lit(4, a + ldr_eel_kf, lit_flags)
    code[ldr_rf_mp:ldr_rf_mp + 2] = fam.t_ldr_lit(1, a + ldr_rf_mp, lit_mp)
    code[ldr_rf_od:ldr_rf_od + 2] = fam.t_ldr_lit(3, a + ldr_rf_od, lit_flags)

    # 回填分支
    code[bne_dec_chk7:bne_dec_chk7 + 2] = fam.t_bcond(a + bne_dec_chk7, dec_chk7_va, 0x1)
    code[bne_dec_ret:bne_dec_ret + 2] = fam.t_bcond(a + bne_dec_ret, dec_ret_va, 0x1)
    code[bne_inc_norm:bne_inc_norm + 2] = fam.t_bcond(a + bne_inc_norm, inc_norm_va, 0x1)
    code[bls_eel_ok:bls_eel_ok + 2] = fam.t_bcond(a + bls_eel_ok, eel_ok_va, 0x9)
    code[bne_rf_norm:bne_rf_norm + 2] = fam.t_bcond(a + bne_rf_norm, rf_norm_va, 0x1)
    code[bne_rf_ret1:bne_rf_ret1 + 2] = fam.t_bcond(a + bne_rf_ret1, rf_ret_va, 0x1)
    code[bne_rf_chkff:bne_rf_chkff + 2] = fam.t_bcond(a + bne_rf_chkff, rf_chkff_va, 0x1)
    code[beq_rf_st:beq_rf_st + 2] = fam.t_bcond(a + beq_rf_st, rf_st_va, 0x0)
    code[bls_rf_st:bls_rf_st + 2] = fam.t_bcond(a + bls_rf_st, rf_st_va, 0x9)

    orig = _ad600_orig_bytes(_REV0_T4_VA, 162)
    assert len(code) <= len(orig) - 2, f"core1 cave overflow: {len(code)} > {len(orig) - 2}"
    blob = orig[:2] + bytes(code)
    blob += b"\x00" * (len(orig) - len(blob))
    return blob, syms


# ---------------------------------------------------------------------------
# 常驻核心洞 #2 (Rev2 t4 @0x08013690, <=160 B):
#   ee_save / cfn_page3 / scrollbar_clamp / factory_reset_key
# ---------------------------------------------------------------------------
def _build_core2_cave(ar_on: bool = True) -> tuple[bytes, dict[str, int]]:
    a = _REV2_T4_VA + 2
    assert a % 4 == 0
    code = bytearray()
    syms: dict[str, int] = {}

    # 1) ee_save_key (hook @0x0800C8EC, 替代 bl 0x08007130):
    #    r0 = 0x2000133C (Flash RAM buffer)
    syms["ee_save"] = a + len(code)
    code += fam.t_push(0, lr=True)
    ldr_ees_kf = len(code)
    code += b"\x00\x00"                                  # ldr r1, =_KEY_FLAG_ADDR
    code += fam.t_ldrb_imm(1, 1, 0)                      # r1 = KEY_FLAG (0/1)
    code += fam.t_movs_imm(3, 0x9C)
    code += fam.t_str_reg(1, 0, 3)                       # [0x2000133C + 0x9C] = KEY_FLAG
    code += fam.t_bl(a + len(code), _EE_SAVE_COMMIT_VA)
    code += fam.t_pop(0, pc=True)

    # 2) cfn_page3 (hook @0x08004B30, 替代 movs r3,#0x2d; ldr r1,[sp,#0x14]):
    #    若 cfn_idx == 12，绘制左标签 "KEY"、右侧 "OFF"/"ON"、指针 '>' 及编辑反白
    syms["cfn_p3"] = a + len(code)
    code += fam.t_push((1 << 4) | (1 << 5) | (1 << 6), lr=True)  # 4 regs = 16 B -> caller [sp,#0x14] 在 [sp,#0x24]
    ldr_p3_idx = len(code)
    code += b"\x00\x00"                                  # ldr r4, =0x20000146
    code += fam.t_ldrb_imm(4, 4, 0)
    code += fam.t_cmp_imm(4, 12)
    bne_p3_ret = len(code)
    code += b"\x00\x00"
    adr_p3_tbl = len(code)
    code += b"\x00\x00"                                  # adr r4, .tbl_p3
    p3_loop_va = a + len(code)
    code += fam.t_ldrb_imm(0, 4, 0)
    code += fam.t_cmp_imm(0, 0xFF)
    beq_p3_arrow = len(code)
    code += b"\x00\x00"
    code += fam.t_ldrb_imm(1, 4, 1)
    code += fam.t_ldrb_imm(2, 4, 2)
    code += fam.t_adds_ri(4, 4, 3)
    code += fam.t_cmp_imm(0, 0x80)
    blo_p3_small = len(code)
    code += b"\x00\x00"
    code += fam.t_subs_imm8(0, 0x80)
    code += fam.t_movs_imm(3, 6)
    code += fam.t_bl(a + len(code), _DRAW_MENU_VA)
    code += fam.t_bn(a + len(code), p3_loop_va)
    p3_small_va = a + len(code)
    code += fam.t_bl(a + len(code), _DRAW_SMALL_VA)
    code += fam.t_bn(a + len(code), p3_loop_va)
    p3_arrow_va = a + len(code)
    ldr_p3_kf = len(code)
    code += b"\x00\x00"                                  # ldr r5, =_KEY_FLAG_ADDR
    code += fam.t_ldrb_imm(5, 5, 0)
    code += fam.t_lsls(0, 5, 1)
    code += fam.t_adds_ri(0, 0, 6)
    code += fam.t_movs_imm(1, 0x96)
    code += fam.t_movs_imm(2, 0x40)
    code += fam.t_bl(a + len(code), _DRAW_SMALL_VA)
    code += fam.t_mov(0, 5)
    code += fam.t_bl(a + len(code), _CFN_INVERT_VA)
    p3_ret_va = a + len(code)
    code += fam.t_movs_imm(3, 0x2D)
    code += struct.pack("<H", 0x9909)                    # ldr r1, [sp, #0x24]
    code += fam.t_pop((1 << 4) | (1 << 5) | (1 << 6), pc=True)

    # 3) scrollbar_clamp (hook @0x08004BFE, 替代 ldrb r2,[r2]; movs r6,#0xc):
    syms["scroll"] = a + len(code)
    code += fam.t_ldrb_imm(2, 2, 0)
    code += fam.t_movs_imm(6, 0x0C)
    code += fam.t_cmp_imm(2, 0x0B)
    bls_sc_ok = len(code)
    code += b"\x00\x00"
    code += fam.t_movs_imm(2, 0x0B)
    sc_ok_va = a + len(code)
    code += fam.t_bx_lr()

    # 4) factory_reset_key (hook @0x080052E2: push {lr}; bl factory_reset_key):
    syms["freset"] = a + len(code)
    ldr_fr_kf = len(code)
    code += b"\x00\x00"                                  # ldr r2, =_KEY_FLAG_ADDR
    code += fam.t_strb_imm(0, 2, 0)
    ldr_fr_dst = len(code)
    code += b"\x00\x00"                                  # ldr r0, =0x20000134
    code += fam.t_strb_imm(1, 0, 0)
    code += fam.t_pop(0, pc=True)

    while len(code) % 4 != 0:
        code += fam.t_nop()
    lit_idx = a + len(code)
    code += struct.pack("<I", 0x20000146)
    lit_kf = a + len(code)
    code += struct.pack("<I", _KEY_FLAG_ADDR)
    lit_fr_dst = a + len(code)
    code += struct.pack("<I", 0x20000134)

    tbl_p3_va = a + len(code)
    assert tbl_p3_va % 4 == 0
    p3_rows = bytearray([
        0x83, 0x1E, 0x14,  # 'K'
        0x83, 0x29, 0x0E,  # 'E'
        0x83, 0x34, 0x22,  # 'Y'
        0x06, 0xA0, 0x18,  # 'O' (OFF)
        0x06, 0xAB, 0x0F,  # 'F'
        0x06, 0xB4, 0x0F,  # 'F'
        0x08, 0xA0, 0x18,  # 'O' (ON)
        0x08, 0xAB, 0x17,  # 'N'
    ])
    if ar_on:
        p3_rows += bytes([
            0x0A, 0xA0, 0x0A,  # 'A' (AR 抗重放)
            0x0A, 0xAB, 0x1B,  # 'R'
        ])
    p3_rows.append(0xFF)
    code += bytes(p3_rows)

    code[ldr_ees_kf:ldr_ees_kf + 2] = fam.t_ldr_lit(1, a + ldr_ees_kf, lit_kf)
    code[ldr_p3_idx:ldr_p3_idx + 2] = fam.t_ldr_lit(4, a + ldr_p3_idx, lit_idx)
    code[bne_p3_ret:bne_p3_ret + 2] = fam.t_bcond(a + bne_p3_ret, p3_ret_va, 0x1)
    code[adr_p3_tbl:adr_p3_tbl + 2] = fam.t_adr(4, a + adr_p3_tbl, tbl_p3_va)
    code[beq_p3_arrow:beq_p3_arrow + 2] = fam.t_bcond(a + beq_p3_arrow, p3_arrow_va, 0x0)
    code[blo_p3_small:blo_p3_small + 2] = fam.t_bcond(a + blo_p3_small, p3_small_va, 0x3)
    code[ldr_p3_kf:ldr_p3_kf + 2] = fam.t_ldr_lit(5, a + ldr_p3_kf, lit_kf)
    code[bls_sc_ok:bls_sc_ok + 2] = fam.t_bcond(a + bls_sc_ok, sc_ok_va, 0x9)
    code[ldr_fr_kf:ldr_fr_kf + 2] = fam.t_ldr_lit(2, a + ldr_fr_kf, lit_kf)
    code[ldr_fr_dst:ldr_fr_dst + 2] = fam.t_ldr_lit(0, a + ldr_fr_dst, lit_fr_dst)

    orig = _ad600_orig_bytes(_REV2_T4_VA, 162)
    assert len(code) <= len(orig) - 2, f"core2 cave overflow: {len(code)} > {len(orig) - 2}"
    blob = orig[:2] + bytes(code)
    blob += b"\x00" * (len(orig) - len(blob))
    return blob, syms


def _build_volt_guard() -> bytes:
    """24 B：COLOR 充电电压保护，仅当 settings[0]==1 且 m_power<=80 时返回 Z=1。"""
    a = _VOLT_GUARD_ADDR
    code = bytearray()
    code += fam.t_ldrb_imm(1, 1, 0)                      # +00 ldrb r1, [r1] (COLOR)
    code += fam.t_cmp_imm(1, 1)                          # +02 cmp  r1, #1
    code += fam.t_bcond(a + 4, a + 0x12, 0x1)            # +04 bne  .ret (Z=0 -> 509V)
    code += fam.t_ldr_lit(1, a + 6, a + 0x14)            # +06 ldr  r1, =0x2000013F
    code += fam.t_ldrb_imm(1, 1, 0)                      # +08 ldrb r1, [r1] (m_power)
    code += fam.t_cmp_imm(1, 0x50)                       # +0A cmp  r1, #0x50
    code += fam.t_bcond(a + 0x0C, a + 0x10, 0x9)         # +0C bls  .eq (<=80)
    code += struct.pack("<H", 0x4770)                    # +0E bx   lr (>80 -> Z=0 -> 509V)
    code += struct.pack("<H", 0x4289)                    # +10 .eq: cmp r1, r1 (Z=1 -> t2)
    code += struct.pack("<H", 0x4770)                    # +12 .ret: bx lr
    code += struct.pack("<I", 0x2000013F)                # +14 .word m_power addr
    assert len(code) == 24, len(code)
    return bytes(code)


def _build_t1_color_sub(color_cut: int) -> bytes:
    """16 B：t.1 显示 COLOR=1 分支，idx>=color_cut 时读 t2[idx-color_cut].pulse。"""
    a = _T1_COLOR_ADDR
    code = bytearray()
    code += fam.t_subs_imm8(0, color_cut)                # +00 subs r0, #color_cut
    code += fam.t_ldr_lit(1, a + 2, a + 0x0C)            # +02 ldr  r1, =0x08012C48 (t2)
    code += fam.t_lsls(0, 0, 2)                          # +04 lsls r0, r0, #2
    code += fam.t_adds_rr(0, 0, 1)                       # +06 adds r0, r0, r1
    code += fam.t_ldrh_imm(0, 0, 1)                      # +08 ldrh r0, [r0, #2]
    code += fam.t_bx_lr()                                # +0A bx   lr
    code += struct.pack("<I", 0x08012C48)                # +0C .word 0x08012C48
    assert len(code) == 16, len(code)
    return bytes(code)


def _build_mod_clamp() -> bytes:
    """12 B：比例造型灯查表钳位 r1 <= 80（防止越界读出 0x080137FA[81..100] 脏值）。"""
    a = _MOD_CLAMP_ADDR
    code = bytearray()
    code += fam.t_ldrb_imm(1, 1, 0)                      # +00 ldrb r1, [r1] (m_power)
    code += fam.t_cmp_imm(1, 0x50)                       # +02 cmp  r1, #0x50
    code += fam.t_bcond(a + 4, a + 8, 0x9)               # +04 bls  .ok
    code += fam.t_movs_imm(1, 0x50)                      # +06 movs r1, #0x50
    code += fam.t_ldrb_reg(1, 6, 1)                      # +08 .ok: ldrb r1, [r6, r1]
    code += fam.t_bx_lr()                                # +0A bx   lr
    assert len(code) == 12, len(code)
    return bytes(code)


def _build_color_pulse_helper(addr: int, idx_reg: int, struct_reg: int,
                              t1_reg: int, color_cut: int) -> bytes:
    """24 B：COLOR=1 脉宽查表安全守护：idx<color_cut 走 t1[idx]，否则走 t2[idx-color_cut].pulse。"""
    code = bytearray()
    code += fam.t_cmp_imm(idx_reg, color_cut)            # +00 cmp idx, #color_cut
    code += fam.t_bcond(addr + 2, addr + 0x0A, 0x2)      # +02 bhs .use_t2
    code += fam.t_lsls(0, idx_reg, 1)                    # +04 lsls r0, idx, #1
    code += fam.t_ldrh_reg(0, t1_reg, 0)                 # +06 ldrh r0, [t1, r0]
    code += fam.t_bx_lr()                                # +08 bx lr
    code += fam.t_mov(0, idx_reg)                        # +0A .use_t2: mov r0, idx
    code += fam.t_subs_imm8(0, color_cut)                # +0C subs r0, #color_cut
    code += fam.t_ldr_imm(1, struct_reg, 7)              # +0E ldr r1, [struct, #0x1C]
    code += fam.t_lsls(0, 0, 2)                          # +10 lsls r0, r0, #2
    code += fam.t_adds_rr(0, 0, 1)                       # +12 adds r0, r0, r1
    code += fam.t_ldrh_imm(0, 0, 1)                      # +14 ldrh r0, [r0, #2]
    code += fam.t_bx_lr()                                # +16 bx lr
    assert len(code) == 24, len(code)
    return bytes(code)


def _build_lcd_cave_helpers() -> tuple[bytes, int, int]:
    """注入 Rev0 t1 释放槽 (0x08012BA8, <=160 B)：共享渲染循环同时提供 1/1024 与 1.1/1。"""
    a = _REV0_T1_VA + 2
    assert a % 4 == 0
    render_1024_va = a
    code = bytearray()

    code += fam.t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), lr=True)
    code += struct.pack("<H", 0xB081)                    # sub sp, #4 (保栈 8B 对齐，page 在 [sp,#0x24])
    code += struct.pack("<H", 0x9D09)                    # ldr r5, [sp, #0x24] (top page)
    ldr_mp_off = len(code)
    code += b"\x00\x00"                                  # ldr r7, =_M_POWER_ADDR
    code += fam.t_ldrb_imm(1, 7, 0)                      # ldrb r1, [r7]
    code += fam.t_movs_imm(0, 0x64)                      # movs r0, #0x64
    code += fam.t_subs_rr(0, 0, 1)                       # subs r0, r0, r1
    code += fam.t_movs_imm(1, 10)
    code += fam.t_bl(a + len(code), 0x0800311C)          # __aeabi_uidivmod -> r1 = rem (0..9)
    code += fam.t_mov(6, 1)                              # r6 = rem (0..9)
    adr_1024_off = len(code)
    code += b"\x00\x00"                                  # adr r7, .tbl_1024
    b_loop_off = len(code)
    code += b"\x00\x00"                                  # b.n .loop

    render_11_va = a + len(code)
    ldr_od_off = len(code)
    code += b"\x00\x00"                                  # ldr r1, =_OD11_FLAG_ADDR
    code += fam.t_ldrb_imm(1, 1, 0)
    code += fam.t_cmp_imm(1, 1)
    beq_go11_off = len(code)
    code += b"\x00\x00"
    code += fam.t_bx_lr()                                # r0 保持原值(10/9/8) -> 原版 "1/1"
    go11_va = a + len(code)
    code[beq_go11_off:beq_go11_off + 2] = fam.t_bcond(a + beq_go11_off, go11_va, 0x0)
    code += fam.t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), lr=True)
    code += struct.pack("<H", 0xB081)
    code += struct.pack("<H", 0x9D09)
    adr_11_off = len(code)
    code += b"\x00\x00"                                  # adr r7, .tbl_11

    loop_va = a + len(code)
    code[b_loop_off:b_loop_off + 2] = fam.t_bn(a + b_loop_off, loop_va)
    code += fam.t_ldrb_imm(1, 7, 0)
    code += fam.t_cmp_imm(1, 0xFF)
    beq_done1_off = len(code)
    code += b"\x00\x00"
    code += fam.t_ldrb_imm(2, 7, 1)
    code += fam.t_adds_imm8(7, 2)
    code += fam.t_cmp_imm(2, 0x40)
    bne_chk24_off = len(code)
    code += b"\x00\x00"
    code += fam.t_cmp_imm(6, 0)
    beq_done2_off = len(code)
    code += b"\x00\x00"
    code += fam.t_bn(a + len(code), loop_va)

    chk24_va = a + len(code)
    code += fam.t_adds_rr(1, 1, 4)
    code += fam.t_uxtb(1, 1)
    code += fam.t_cmp_imm(2, 0x80)
    bhs_g24_off = len(code)
    code += b"\x00\x00"
    code += fam.t_cmp_imm(2, 0x3F)
    bne_g13_off = len(code)
    code += b"\x00\x00"
    code += fam.t_mov(2, 6)
    g13_va = a + len(code)
    code += fam.t_adds_ri(0, 5, 1)
    code += fam.t_uxtb(0, 0)
    code += fam.t_bl(a + len(code), _DRAW_13X20_VA)
    code += fam.t_bn(a + len(code), loop_va)

    g24_va = a + len(code)
    code += fam.t_subs_imm8(2, 0x80)
    code += fam.t_uxtb(0, 5)
    code += fam.t_bl(a + len(code), _DRAW_24X32_VA)
    code += fam.t_bn(a + len(code), loop_va)

    done_va = a + len(code)
    code += fam.t_movs_imm(0, 0)
    code += struct.pack("<H", 0xB001)
    code += fam.t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True)
    while len(code) % 4 != 0:
        code += fam.t_nop()
    mp_lit_va = a + len(code)
    code += struct.pack("<I", _M_POWER_ADDR)
    od_lit_va = a + len(code)
    code += struct.pack("<I", _OD11_FLAG_ADDR)
    tbl_1024_va = a + len(code)
    assert tbl_1024_va % 4 == 0
    code += bytes([
        # Signed x offsets relative to the native anchor (58). The
        # display loop truncates to u8 after adding the anchor.
        (-11) & 255, 0x01,
        1, 0x0D,       # '/'
        6, 0x81,       # '1'
        23, 0x80,      # '0'
        46, 0x82,      # '2'
        69, 0x84,      # '4'
        0, 0x40,       # rem == 0 则结束
        95, 0x0A,      # '+'
        110, 0x00,     # '0'
        124, 0x0C,     # '.'
        130, 0x3F,     # rem
        0xFF, 0xFF,
    ])
    tbl_11_va = a + len(code)
    assert tbl_11_va % 4 == 0
    code += bytes([
        0, 0x81,       # '1' (24x32)
        18, 0x0C,      # '.' (13x20), separate from both '1' stems
        22, 0x81,      # '1' (24x32)
        42, 0x0D,      # '/' (13x20)
        50, 0x81,      # '1' (24x32)
        0xFF, 0xFF,
    ])
    code[ldr_mp_off:ldr_mp_off + 2] = fam.t_ldr_lit(7, a + ldr_mp_off, mp_lit_va)
    code[ldr_od_off:ldr_od_off + 2] = fam.t_ldr_lit(1, a + ldr_od_off, od_lit_va)
    for off, t_va in ((adr_1024_off, tbl_1024_va), (adr_11_off, tbl_11_va)):
        code[off:off + 2] = fam.t_adr(7, a + off, t_va)
    code[beq_done1_off:beq_done1_off + 2] = fam.t_bcond(a + beq_done1_off, done_va, 0x0)
    code[bne_chk24_off:bne_chk24_off + 2] = fam.t_bcond(a + bne_chk24_off, chk24_va, 0x1)
    code[beq_done2_off:beq_done2_off + 2] = fam.t_bcond(a + beq_done2_off, done_va, 0x0)
    code[bhs_g24_off:bhs_g24_off + 2] = fam.t_bcond(a + bhs_g24_off, g24_va, 0x2)
    code[bne_g13_off:bne_g13_off + 2] = fam.t_bcond(a + bne_g13_off, g13_va, 0x1)

    assert len(code) <= len(_REV0_T1_ORIG) - 2, len(code)
    blob = b"\x00\x00" + bytes(code)
    blob += b"\x00" * (len(_REV0_T1_ORIG) - len(blob))
    return blob, render_1024_va, render_11_va


def _build_lcd_switch_and_table(mode: str | None, overdrive_11: bool,
                                render_1024_va: int, render_11_va: int) -> tuple[bytes, bytes]:
    """原位替换 0x0800646E (48 B) 与 0x080064C8 (44 B)，支持 1/1024、1/512 与独立 1/1 vs 1.1/1 显示。"""
    a = 0x0800646E
    tbl_va = 0x080064C8
    code = bytearray()

    if mode == "1024":
        code += fam.t_cmp_imm(0, 0)
        beq_1024_off = len(code)
        code += b"\x00\x00"
        code += fam.t_cmp_imm(0, 10)
        blo_ok_off = len(code)
        code += b"\x00\x00"
        if overdrive_11:
            beq_c11_off = len(code)
            code += b"\x00\x00"
        else:
            b_ok2_off = len(code)
            code += b"\x00\x00"
        code += fam.t_ldr_lit(1, a + len(code), 0x0800660C)
        code += fam.t_movs_imm(0, 0x64)
        code += fam.t_strb_imm(0, 1, 0)
        c1024_va = a + len(code)
        code[beq_1024_off:beq_1024_off + 2] = fam.t_bcond(a + beq_1024_off, c1024_va, 0x0)
        code += fam.t_bl(c1024_va, render_1024_va)
        inv_va = a + len(code)
        code += fam.t_bn(inv_va, 0x0800659C)
        if overdrive_11:
            c11_va = a + len(code)
            code[beq_c11_off:beq_c11_off + 2] = fam.t_bcond(a + beq_c11_off, c11_va, 0x0)
            code += fam.t_bl(c11_va, render_11_va)
            code += fam.t_cmp_imm(0, 0)
            code += fam.t_bcond(a + len(code), inv_va, 0x0)
        ok_va = a + len(code)
        code[blo_ok_off:blo_ok_off + 2] = fam.t_bcond(a + blo_ok_off, ok_va, 0x3)
        if not overdrive_11:
            code[b_ok2_off:b_ok2_off + 2] = fam.t_bcond(a + b_ok2_off, ok_va, 0x0)
        code += fam.t_subs_imm8(0, 1)
    else:
        max_idx = 9 if mode == "512" else 8
        max_mp = 0x5A if mode == "512" else 0x50
        code += fam.t_cmp_imm(0, max_idx)
        blo_ok_off = len(code)
        code += b"\x00\x00"
        if overdrive_11:
            beq_c11_off = len(code)
            code += b"\x00\x00"
        code += fam.t_ldr_lit(1, a + len(code), 0x0800660C)
        code += fam.t_movs_imm(0, max_mp)
        code += fam.t_strb_imm(0, 1, 0)
        code += fam.t_movs_imm(0, 0)
        b_ok2_off = len(code)
        code += b"\x00\x00"
        if overdrive_11:
            c11_va = a + len(code)
            code[beq_c11_off:beq_c11_off + 2] = fam.t_bcond(a + beq_c11_off, c11_va, 0x0)
            code += fam.t_bl(c11_va, render_11_va)
            code += fam.t_cmp_imm(0, 0)
            bne_ok_inv = len(code)
            code += b"\x00\x00"
            code += fam.t_bn(a + len(code), 0x0800659C)
        ok_va = a + len(code)
        code[blo_ok_off:blo_ok_off + 2] = fam.t_bcond(a + blo_ok_off, ok_va, 0x3 if overdrive_11 else 0x9)
        code[b_ok2_off:b_ok2_off + 2] = fam.t_bn(a + b_ok2_off, ok_va)
        if overdrive_11:
            code[bne_ok_inv:bne_ok_inv + 2] = fam.t_bcond(a + bne_ok_inv, ok_va, 0x1)

    code += fam.t_lsls(1, 0, 1)
    code += fam.t_adds_rr(0, 0, 1)
    code += fam.t_adr(1, a + len(code), tbl_va)
    code += fam.t_adds_rr(1, 1, 0)
    code += fam.t_ldrb_imm(7, 1, 0)
    code += fam.t_ldrb_imm(6, 1, 1)
    code += fam.t_ldrb_imm(5, 1, 2)
    code += fam.t_bn(a + len(code), 0x080064F4)
    assert len(code) <= 48, len(code)
    code += fam.t_nop() * ((48 - len(code)) // 2)

    digits = bytes([
        5, 1, 2,   # 512
        2, 5, 6,   # 256
        1, 2, 8,   # 128
        6, 4, 0,   # 64
        3, 2, 0,   # 32
        1, 6, 0,   # 16
        8, 0, 0,   # 8
        4, 0, 0,   # 4
        2, 0, 0,   # 2
        1, 0, 0,   # 1
    ])
    if mode is None:
        digits = digits[3:]
    table = digits + bytes(44 - len(digits))
    assert len(table) == 44
    return bytes(code), table


def _build_ui_redesign_patches() -> list[tuple[int, bytes, bytes, str]]:
    """主拍摄界面点阵 UI 重构：双线顶部视觉分隔 + 实心反白 [KEY] 状态胶囊（读取独立 0x20001835==1）。"""
    out: list[tuple[int, bytes, bytes, str]] = []

    def build_pill_drawer(pill_va: int) -> bytes:
        code = bytearray()
        code += fam.t_push(1 << 4, lr=True)
        for ch_x, ch_idx in ((133, 20), (140, 14), (147, 34)):
            code += fam.t_movs_imm(0, 0)
            code += fam.t_movs_imm(1, ch_x)
            code += fam.t_movs_imm(2, ch_idx)
            code += fam.t_bl(pill_va + len(code), _DRAW_6X16_VA)
        ldr_fb_off = len(code)
        code += b"\x00\x00"
        code += fam.t_movs_imm(1, 130)
        code += fam.t_movs_imm(4, 240)
        loop_va = pill_va + len(code)
        code += fam.t_ldrb_reg(2, 0, 1)
        code += fam.t_movs_imm(3, 0x07)
        code += fam.t_eors(2, 3)
        code += fam.t_strb_reg(2, 0, 1)
        code += fam.t_adds_rr(3, 0, 4)
        code += fam.t_ldrb_reg(2, 3, 1)
        code += struct.pack("<H", 0x43D2)                # mvns r2, r2
        code += fam.t_strb_reg(2, 3, 1)
        code += fam.t_adds_ri(1, 1, 1)
        code += fam.t_cmp_imm(1, 156)
        code += fam.t_bcond(pill_va + len(code), loop_va, 0x3)
        code += fam.t_pop(1 << 4, pc=True)
        while len(code) % 4 != 0:
            code += fam.t_nop()
        code += struct.pack("<I", _FB_ADDR)
        code[ldr_fb_off:ldr_fb_off + 2] = fam.t_ldr_lit(0, pill_va + ldr_fb_off, pill_va + len(code) - 4)
        return bytes(code)

    entry_va = _REV1_T1_VA + 2
    assert entry_va % 4 == 0
    code = bytearray()
    code += fam.t_push(0, lr=True)
    code += fam.t_bl(entry_va + len(code), _BAT_ICON_FN_VA)
    ldr_fb_off = len(code)
    code += b"\x00\x00"
    code += fam.t_movs_imm(1, 0x2D)
    code += fam.t_lsls(1, 1, 4)
    code += fam.t_adds_rr(0, 0, 1)
    code += fam.t_movs_imm(1, 0)
    code += fam.t_movs_imm(2, 0x20)
    div_loop_va = entry_va + len(code)
    code += fam.t_ldrb_reg(3, 0, 1)
    code += fam.t_orrs(3, 2)
    code += fam.t_strb_reg(3, 0, 1)
    code += fam.t_adds_ri(1, 1, 2)
    code += fam.t_cmp_imm(1, 0xF0)
    code += fam.t_bcond(entry_va + len(code), div_loop_va, 0x3)
    ldr_flag_off = len(code)
    code += b"\x00\x00"                                  # ldr r3, =_KEY_FLAG_ADDR (0x20001835)
    code += fam.t_ldrb_imm(3, 3, 0)
    code += fam.t_cmp_imm(3, 1)                          # KEY == 1
    bne_done_off = len(code)
    code += b"\x00\x00"
    pill_call_off = len(code)
    code += b"\x00\x00\x00\x00"
    done_va = entry_va + len(code)
    code += fam.t_pop(0, pc=True)
    while len(code) % 4 != 0:
        code += fam.t_nop()
    fb_lit_va = entry_va + len(code)
    code += struct.pack("<I", _FB_ADDR)
    flag_lit_va = entry_va + len(code)
    code += struct.pack("<I", _KEY_FLAG_ADDR)
    pill_va = entry_va + len(code)
    code += build_pill_drawer(pill_va)
    code[ldr_fb_off:ldr_fb_off + 2] = fam.t_ldr_lit(0, entry_va + ldr_fb_off, fb_lit_va)
    code[ldr_flag_off:ldr_flag_off + 2] = fam.t_ldr_lit(3, entry_va + ldr_flag_off, flag_lit_va)
    code[bne_done_off:bne_done_off + 2] = fam.t_bcond(entry_va + bne_done_off, done_va, 0x3)  # blo (ON=1 与 AR=2 均亮)
    code[pill_call_off:pill_call_off + 4] = fam.t_bl(entry_va + pill_call_off, pill_va)

    assert len(code) <= len(_REV1_T1_ORIG) - 2, len(code)
    blob = b"\x00\x00" + bytes(code)
    blob += b"\x00" * (len(_REV1_T1_ORIG) - len(blob))
    out.append((
        _REV1_T1_VA, _REV1_T1_ORIG, blob,
        "ui_redesign: 注入主屏 UI 重构与 [KEY] 胶囊 hook (Rev1 t1 槽, %d B, 监测 RAM[0x20001835]==1)" % len(code),
    ))
    out.append((
        _UI_BAT_BL_VA,
        fam.t_bl(_UI_BAT_BL_VA, _BAT_ICON_FN_VA),
        fam.t_bl(_UI_BAT_BL_VA, entry_va),
        "ui_redesign: 主屏尾帧电池入口 @0x%08X 转接至 UI 重构 hook" % _UI_BAT_BL_VA,
    ))
    return out


def _build_rev2_od11_helpers(max_mp: int) -> tuple[bytes, int, int, int]:
    """注入 Rev2 t1 释放槽 (0x080133E0, <=160 B)：KeyDown / KeyUp / C0E0 独立 1.1/1 缩放。"""
    a = _REV2_T1_VA + 2
    assert a % 4 == 0
    code = bytearray()

    # 1) kd_helper (0x08004FEE 调入): 1.1/1 -> 1/1 -> 1/2+0.9 (保 r0,r1,r2,r4)
    kd_va = a + len(code)
    code += fam.t_push((1 << 0) | (1 << 1) | (1 << 2), lr=True)
    ldr_kd_od = len(code)
    code += b"\x00\x00"
    code += fam.t_ldrb_imm(1, 4, 0x13)
    code += fam.t_cmp_imm(1, 0)
    bne_kd_norm = len(code)
    code += b"\x00\x00"
    code += fam.t_ldrb_imm(0, 3, 0)
    code += fam.t_cmp_imm(0, 1)
    bne_kd_norm2 = len(code)
    code += b"\x00\x00"
    code += fam.t_movs_imm(0, 0)
    code += fam.t_strb_imm(0, 3, 0)                      # 1.1/1 -> 1/1 (mp 仍 0)
    code += fam.t_pop((1 << 0) | (1 << 1) | (1 << 2), pc=True)
    kd_norm_va = a + len(code)
    code += fam.t_movs_imm(0, 0)
    code += fam.t_strb_imm(0, 3, 0)
    code += fam.t_cmp_imm(1, max_mp)
    bhs_kd_done = len(code)
    code += b"\x00\x00"
    code += fam.t_adds_imm8(1, 1)
    code += fam.t_strb_imm(1, 4, 0x13)
    kd_done_va = a + len(code)
    code += fam.t_pop((1 << 0) | (1 << 1) | (1 << 2), pc=True)

    # 2) ku_helper (0x08009A84 调入): 1/2+0.9 -> 1/1 -> 1.1/1 (保 r0,r1,r4)
    ku_va = a + len(code)
    code += fam.t_push(1 << 1, lr=True)
    ldr_ku_od = len(code)
    code += b"\x00\x00"
    code += fam.t_ldrb_imm(2, 4, 0x13)
    code += fam.t_cmp_imm(2, 0)
    beq_ku_od = len(code)
    code += b"\x00\x00"
    code += fam.t_subs_imm8(2, 1)
    code += fam.t_strb_imm(2, 4, 0x13)
    code += fam.t_movs_imm(1, 0)
    code += fam.t_strb_imm(1, 3, 0)
    code += fam.t_pop(1 << 1, pc=True)
    ku_od_va = a + len(code)
    code += fam.t_movs_imm(1, 1)
    code += fam.t_strb_imm(1, 3, 0)
    code += fam.t_pop(1 << 1, pc=True)

    # 3) scale_od11 (0x0800C0E2 bl 调入): 仅 mode==M && mp==0 && OD11==1 且 pulse>=4992 延至 8000/8500
    sc_va = a + len(code)
    code += fam.t_movs_imm(3, 0x4E)
    code += fam.t_lsls(3, 3, 6)                          # r3 = 4992
    code += fam.t_cmp_rr(0, 3)
    blo_sc_done = len(code)
    code += b"\x00\x00"
    ldr_sc_od = len(code)
    code += b"\x00\x00"
    code += fam.t_ldrb_imm(3, 3, 0)
    code += fam.t_cmp_imm(3, 1)
    bne_sc_done1 = len(code)
    code += b"\x00\x00"
    ldr_sc_st = len(code)
    code += b"\x00\x00"                                  # ldr r3, =0x2000013E
    code += fam.t_ldrb_imm(4, 3, 0)                      # mode
    code += fam.t_lsls(4, 4, 0x1E)
    code += fam.t_lsrs(4, 4, 0x1E)
    code += fam.t_cmp_imm(4, 1)
    bne_sc_done2 = len(code)
    code += b"\x00\x00"
    code += fam.t_ldrb_imm(4, 3, 1)                      # [0x2000013F] = m_power
    code += fam.t_cmp_imm(4, 0)
    bne_sc_done3 = len(code)
    code += b"\x00\x00"
    ldr_sc_add = len(code)
    code += b"\x00\x00"                                  # ldr r3, =3000
    code += fam.t_adds_rr(0, 0, 3)
    code += fam.t_movs_imm(3, 0x20)
    code += fam.t_lsls(3, 3, 8)                          # 8192
    code += fam.t_cmp_rr(0, 3)
    blo_sc_done4 = len(code)
    code += b"\x00\x00"
    code += fam.t_adds_imm8(0, 100)                      # Rev2: 8400->8500
    sc_done_va = a + len(code)
    code += fam.t_mov(3, 0)
    code += fam.t_cmp_rr(1, 2)
    code += fam.t_bx_lr()

    while len(code) % 4 != 0:
        code += fam.t_nop()
    od_lit = a + len(code)
    code += struct.pack("<I", _OD11_FLAG_ADDR)
    st_lit = a + len(code)
    code += struct.pack("<I", 0x2000013E)
    add_lit = a + len(code)
    code += struct.pack("<I", 3000)

    for off in (ldr_kd_od, ldr_ku_od, ldr_sc_od):
        code[off:off + 2] = fam.t_ldr_lit(3, a + off, od_lit)
    code[ldr_sc_st:ldr_sc_st + 2] = fam.t_ldr_lit(3, a + ldr_sc_st, st_lit)
    code[ldr_sc_add:ldr_sc_add + 2] = fam.t_ldr_lit(3, a + ldr_sc_add, add_lit)

    code[bne_kd_norm:bne_kd_norm + 2] = fam.t_bcond(a + bne_kd_norm, kd_norm_va, 0x1)
    code[bne_kd_norm2:bne_kd_norm2 + 2] = fam.t_bcond(a + bne_kd_norm2, kd_norm_va, 0x1)
    code[bhs_kd_done:bhs_kd_done + 2] = fam.t_bcond(a + bhs_kd_done, kd_done_va, 0x2)
    code[beq_ku_od:beq_ku_od + 2] = fam.t_bcond(a + beq_ku_od, ku_od_va, 0x0)
    code[blo_sc_done:blo_sc_done + 2] = fam.t_bcond(a + blo_sc_done, sc_done_va, 0x3)
    code[bne_sc_done1:bne_sc_done1 + 2] = fam.t_bcond(a + bne_sc_done1, sc_done_va, 0x1)
    code[bne_sc_done2:bne_sc_done2 + 2] = fam.t_bcond(a + bne_sc_done2, sc_done_va, 0x1)
    code[bne_sc_done3:bne_sc_done3 + 2] = fam.t_bcond(a + bne_sc_done3, sc_done_va, 0x1)
    code[blo_sc_done4:blo_sc_done4 + 2] = fam.t_bcond(a + blo_sc_done4, sc_done_va, 0x3)

    orig = _ad600_orig_bytes(_REV2_T1_VA, 162)
    assert len(code) <= len(orig) - 2, len(code)
    blob = orig[:2] + bytes(code)
    blob += b"\x00" * (len(orig) - len(blob))
    return blob, kd_va, ku_va, sc_va


def _build_rev1_t4_color_od(color_cut: int) -> tuple[bytes, int, int]:
    """注入 Rev1 t4 释放槽 (0x08013274, <=160 B)：COLOR=1 查表守护 + OD11_FLAG==1 满放脉宽增强。"""
    a = _REV1_T4_VA + 2
    assert a % 4 == 0
    code = bytearray()

    def build_entry(idx_reg: int, struct_reg: int, t1_reg: int, b_tail_list: list) -> int:
        va = a + len(code)
        if color_cut > 0:
            code.extend(fam.t_cmp_imm(idx_reg, color_cut))
            bhs_off = len(code)
            code.extend(b"\x00\x00")
            code.extend(fam.t_lsls(0, idx_reg, 1))
            code.extend(fam.t_ldrh_reg(0, t1_reg, 0))
            code.extend(fam.t_bx_lr())
            t2_va = a + len(code)
            code[bhs_off:bhs_off + 2] = fam.t_bcond(a + bhs_off, t2_va, 0x2)
            code.extend(fam.t_mov(0, idx_reg))
            code.extend(fam.t_subs_imm8(0, color_cut))
        else:
            code.extend(fam.t_mov(0, idx_reg))
        code.extend(fam.t_ldr_imm(1, struct_reg, 7))
        code.extend(fam.t_lsls(0, 0, 2))
        code.extend(fam.t_adds_rr(0, 0, 1))
        code.extend(fam.t_ldrh_imm(0, 0, 1))
        b_tail_list.append(len(code))
        code.extend(b"\x00\x00")
        return va

    b_tails: list[int] = []
    cp6_va = build_entry(5, 1, 3, b_tails)
    cp7_va = build_entry(1, 4, 2, b_tails)

    tail_va = a + len(code)
    for boff in b_tails:
        code[boff:boff + 2] = fam.t_bn(a + boff, tail_va)
    code += fam.t_movs_imm(1, 0x4E)
    code += fam.t_lsls(1, 1, 6)
    code += fam.t_cmp_rr(0, 1)
    blo_ret = len(code)
    code += b"\x00\x00"
    ldr_od = len(code)
    code += b"\x00\x00"
    code += fam.t_ldrb_imm(1, 1, 0)
    code += fam.t_cmp_imm(1, 1)
    bne_ret1 = len(code)
    code += b"\x00\x00"
    ldr_st = len(code)
    code += b"\x00\x00"
    code += fam.t_ldrb_imm(1, 1, 0)
    code += fam.t_lsls(1, 1, 0x1E)
    code += fam.t_lsrs(1, 1, 0x1E)
    code += fam.t_cmp_imm(1, 1)
    bne_ret2 = len(code)
    code += b"\x00\x00"
    ldr_st2 = len(code)
    code += b"\x00\x00"
    code += fam.t_ldrb_imm(1, 1, 1)
    code += fam.t_cmp_imm(1, 0)
    bne_ret3 = len(code)
    code += b"\x00\x00"
    ldr_add = len(code)
    code += b"\x00\x00"
    code += fam.t_adds_rr(0, 0, 1)
    code += fam.t_movs_imm(1, 0x20)
    code += fam.t_lsls(1, 1, 8)
    code += fam.t_cmp_rr(0, 1)
    blo_ret2 = len(code)
    code += b"\x00\x00"
    code += fam.t_adds_imm8(0, 100)
    ret_va = a + len(code)
    code += fam.t_bx_lr()

    while len(code) % 4 != 0:
        code += fam.t_nop()
    od_lit = a + len(code)
    code += struct.pack("<I", _OD11_FLAG_ADDR)
    st_lit = a + len(code)
    code += struct.pack("<I", 0x2000013E)
    add_lit = a + len(code)
    code += struct.pack("<I", 3000)

    code[ldr_od:ldr_od + 2] = fam.t_ldr_lit(1, a + ldr_od, od_lit)
    code[ldr_st:ldr_st + 2] = fam.t_ldr_lit(1, a + ldr_st, st_lit)
    code[ldr_st2:ldr_st2 + 2] = fam.t_ldr_lit(1, a + ldr_st2, st_lit)
    code[ldr_add:ldr_add + 2] = fam.t_ldr_lit(1, a + ldr_add, add_lit)
    for bo, cond in ((blo_ret, 0x3), (bne_ret1, 0x1), (bne_ret2, 0x1), (bne_ret3, 0x1), (blo_ret2, 0x3)):
        code[bo:bo + 2] = fam.t_bcond(a + bo, ret_va, cond)

    orig = _ad600_orig_bytes(_REV1_T4_VA, 162)
    assert len(code) <= len(orig) - 2, len(code)
    blob = orig[:2] + bytes(code)
    blob += b"\x00" * (len(orig) - len(blob))
    return blob, cp6_va, cp7_va


_ERR_DISP_VA = 0x0800692A
_ERR_CAVE2_VA = 0x080069EC         # 0x080069EC..0x08006BB0 (452 B 连续抗重放 Cave 2)
_ERR_DISP_END = 0x08006BB0


def _build_err_disp_head() -> bytes:
    """将 Error_Disp (0x0800692A..0x08006BB0, 646 B) 压缩至 <=194 B，100% 像素还原 E1/E3/E9 并释放 452 B Cave 2。"""
    a = _ERR_DISP_VA
    total = _ERR_CAVE2_VA - _ERR_DISP_VA
    s1_raw = bytes([
        75, 25, 82, 47, 89, 40, 96, 36, 103, 54, 110, 40,
        124, 53, 131, 40, 138, 37, 145, 50, 152, 50, 159, 55, 166, 64, 0,
    ])
    s2_raw = bytes([
        57, 25, 64, 47, 71, 40, 78, 36, 85, 54, 92, 40,
        106, 38, 113, 50, 120, 49, 127, 55, 134, 36, 141, 38, 148, 55,
        162, 55, 169, 43, 176, 40, 0xFF, 10,
        57, 36, 64, 41, 71, 55, 78, 40, 85, 53, 92, 71, 99, 54, 106, 36,
        113, 47, 120, 40, 127, 54, 141, 54, 148, 40, 155, 53, 162, 57,
        169, 44, 176, 38, 183, 40, 190, 64, 0,
    ])
    s3_raw = bytes([
        71, 15, 78, 44, 85, 53, 92, 48, 100, 58, 108, 36, 115, 53, 122, 40,
        136, 40, 143, 53, 150, 53, 157, 50, 164, 53, 171, 64, 0,
    ])

    def emit(t1: int, t2: int, t3: int) -> bytearray:
        c = bytearray()
        c += fam.t_cmp_imm(0, 0xE1)
        bne2 = len(c); c += b"\x00\x00"
        c += fam.t_adr(5, a + len(c), t1)
        b_go1 = len(c); c += b"\x00\x00"
        c2_va = a + len(c)
        c[bne2:bne2 + 2] = fam.t_bcond(a + bne2, c2_va, 0x1)
        c += fam.t_cmp_imm(0, 0xE3)
        bne3 = len(c); c += b"\x00\x00"
        c += fam.t_adr(5, a + len(c), t2)
        b_go2 = len(c); c += b"\x00\x00"
        c3_va = a + len(c)
        c[bne3:bne3 + 2] = fam.t_bcond(a + bne3, c3_va, 0x1)
        c += fam.t_cmp_imm(0, 0xE9)
        bne_d = len(c); c += b"\x00\x00"
        c += fam.t_adr(5, a + len(c), t3)
        go_va = a + len(c)
        c[b_go1:b_go1 + 2] = fam.t_bn(a + b_go1, go_va)
        c[b_go2:b_go2 + 2] = fam.t_bn(a + b_go2, go_va)
        c += fam.t_movs_imm(4, 8)
        lp = a + len(c)
        c += fam.t_ldrb_imm(1, 5, 0)
        c += fam.t_cmp_imm(1, 0)
        beq_d = len(c); c += b"\x00\x00"
        c += fam.t_cmp_imm(1, 0xFF)
        bne_dr = len(c); c += b"\x00\x00"
        c += fam.t_ldrb_imm(4, 5, 1)
        c += fam.t_adds_imm8(5, 2)
        c += fam.t_bn(a + len(c), lp)
        dr_va = a + len(c)
        c[bne_dr:bne_dr + 2] = fam.t_bcond(a + bne_dr, dr_va, 0x1)
        c += fam.t_ldrb_imm(2, 5, 1)
        c += fam.t_adds_imm8(5, 2)
        c += fam.t_mov(0, 4)
        c += fam.t_bl(a + len(c), _DRAW_6X16_VA)
        c += fam.t_bn(a + len(c), lp)
        done_va = a + len(c)
        c[bne_d:bne_d + 2] = fam.t_bcond(a + bne_d, done_va, 0x1)
        c[beq_d:beq_d + 2] = fam.t_bcond(a + beq_d, done_va, 0x0)
        c += fam.t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True)
        return c

    pr = emit((a + 0x40) & ~3, (a + 0x60) & ~3, (a + 0xB0) & ~3)
    t1_va = (a + len(pr) + 3) & ~3
    t2_va = (t1_va + len(s1_raw) + 3) & ~3
    t3_va = (t2_va + len(s2_raw) + 3) & ~3
    c = emit(t1_va, t2_va, t3_va)
    while (a + len(c)) < t1_va:
        c += fam.t_nop()
    c += s1_raw
    while (a + len(c)) < t2_va:
        c += b"\x00"
    c += s2_raw
    while (a + len(c)) < t3_va:
        c += b"\x00"
    c += s3_raw
    assert len(c) <= total, ("err_disp head overflow", len(c), total)
    while len(c) < total:
        c += b"\x00"
    return bytes(c)


def _ad600pro_extra_patches(spec: fam.ModelSpec, norm_opts: dict) -> list[tuple[int, bytes, bytes, str]]:
    mode = _effective_power_mode(norm_opts)
    ui_on = bool(norm_opts.get("ui_redesign"))
    od_on = bool(norm_opts.get("overdrive_11"))
    ar_on = bool(norm_opts.get("anti_replay", True))
    out: list[tuple[int, bytes, bytes, str]] = []

    if ar_on:
        err_head = _build_err_disp_head()
        out.append((
            _ERR_DISP_VA, _ad600_orig_bytes(_ERR_DISP_VA, len(err_head)), err_head,
            "ar_cave: 压缩 Error_Disp (E1/E3/E9 100%% 像素一致)，腾出 0x080069EC..0x08006BB0 (452 B) 抗重放 Cave 2",
        ))

    if mode in ("1024", "512"):
        out.extend(hss_cm0.studio_banks(DEVICE["id"]))
    if mode == "1024":
        off_words, mode_tag, p_lo = 0, "101档 1/1024", "78/75/71"
    elif mode == "512":
        off_words, mode_tag, p_lo = 10, "91档 1/512", "94/92/87"
    else:
        off_words, mode_tag, p_lo = 20, "81档原版下限", "111/111/107"

    max_mp = 0x64 if mode == "1024" else (0x5A if mode == "512" else 0x50)
    color_cut = 20 if mode == "1024" else (10 if mode == "512" else 0)

    # 1) 始终重定向全部 6 张旧表指针至 t3/t5（释放全部 6 个 162 B 死代码槽供常驻功能与可选功能安全复用）
    hi_pulse = "5000/5400us (+独立 1.1/1:8000/8500us)" if od_on else "5000/5400us"
    ptr_updates = (
        (0x0800E4EC, 0x08012BA6, 0x08012D8C + off_words * 2, "Rev0 手动脉宽表 t1 -> &t3[%d] (%s, %s..%s)" % (off_words, mode_tag, p_lo, hi_pulse)),
        (0x0800E4F8, 0x08012E56, 0x08012EF8 + off_words * 2, "Rev0 HSS 表 t4 -> &t5[%d]" % off_words),
        (0x0800E510, 0x08012FC2, 0x080131A8 + off_words * 2, "Rev1 手动脉宽表 t1 -> &t3[%d]" % off_words),
        (0x0800E51C, 0x08013272, 0x08013314 + off_words * 2, "Rev1 HSS 表 t4 -> &t5[%d]" % off_words),
        (0x0800E52C, 0x080133DE, 0x080135C4 + off_words * 2, "Rev2 手动脉宽表 t1 -> &t3[%d]" % off_words),
        (0x0800E538, 0x0801368E, 0x08013730 + off_words * 2, "Rev2 HSS 表 t4 -> &t5[%d]" % off_words),
        (0x08005778, 0x08012BA6, 0x08012D8C + off_words * 2, "t.1 时长显示表指针 -> &t3_rev0[%d]" % off_words),
    )
    for addr, old_ptr, new_ptr, desc in ptr_updates:
        out.append((addr, struct.pack("<I", old_ptr), struct.pack("<I", new_ptr), desc))

    # 2) 常驻核心洞 #1 (Rev0 t4) 与 #2 (Rev2 t4)：独立 C.Fn KEY(第13项)、Flash 0x9C 持久化、
    #    Ver 9.1.2、SLAVE->RX、滚动条钳位、默认 16 组与 RF 0xFE 远程功率处理
    core1_blob, s1 = _build_core1_cave(max_mp=max_mp, od_on=od_on, ar_on=ar_on)
    out.append((
        _REV0_T4_VA, _ad600_orig_bytes(_REV0_T4_VA, len(core1_blob)), core1_blob,
        "core1: 注入 Rev0 t4 常驻核心引擎 (Reset/CFn KEY/EE_Load/EE_Save/RF 0xFE)",
    ))
    core2_blob, s2 = _build_core2_cave(ar_on=ar_on)
    out.append((
        _REV2_T4_VA, _ad600_orig_bytes(_REV2_T4_VA, len(core2_blob)), core2_blob,
        "core2: 注入 Rev2 t4 常驻显示与复位引擎 (Ver 9.1.2/CFn Page3 KEY/滚动条钳位/FactoryReset)",
    ))

    # 2a) vec[1] Reset -> 清零 OD11_FLAG 与 KEY_FLAG
    out.append((
        0x08003004, struct.pack("<I", 0x080030D5), struct.pack("<I", s1["rst"] | 1),
        "core: vec[1] Reset -> 清零 OD11_FLAG(0x20001834) 与 KEY_FLAG(0x20001835) 后跳原版 0x080030D5",
    ))

    # 2b) C.Fn 导航 12 -> 13 项 (0..12) + 独立 KEY(12) 增减与即时同步刷新
    out.append((
        0x08004F32, b"\x0b\x25", b"\x0c\x25",
        "cfn_key: KeyDown 导航回绕上限 11 -> 12 (扩展为 13 项，新增第 13 项 KEY)",
    ))
    out.append((
        0x08009A3C, b"\x0b\x28", b"\x0c\x28",
        "cfn_key: KeyUp 导航回绕上限 11 -> 12 (扩展为 13 项，新增第 13 项 KEY)",
    ))
    out.append((
        0x08004F64, bytes.fromhex("07290cd0"), fam.t_bl(0x08004F64, s1["cfn_dec"]),
        "cfn_key: KeyDown 拦截第 13 项 KEY 翻转 RAM[0x20001835] 并立即刷新同步字（不越界 0x200012A0）",
    ))
    out.append((
        0x08009A08, bytes.fromhex("135c5b1c"), fam.t_bl(0x08009A08, s1["cfn_inc"]),
        "cfn_key: KeyUp 拦截第 13 项 KEY 翻转 RAM[0x20001835] 并立即刷新同步字（不越界 0x200012A0）",
    ))

    # 2c) Flash 参数持久化 (0x2000133C + 0x9C) 与出厂复位默认 16 组 + 清 KEY=0
    out.append((
        0x0800BD30, bytes.fromhex("21488030"), fam.t_bl(0x0800BD30, s1["ee_load"]),
        "cfn_key: EE_Load 从 Flash 缓冲区未用偏移 0x9C 恢复 KEY_FLAG（非法值自动归零）",
    ))
    out.append((
        0x0800C8EC, fam.t_bl(0x0800C8EC, _EE_SAVE_COMMIT_VA), fam.t_bl(0x0800C8EC, s2["ee_save"]),
        "cfn_key: EE_Save 写入 KEY_FLAG 至 Flash 缓冲区偏移 0x9C 后提交保存",
    ))
    out.append((
        0x080052B6, b"\x88\x72", b"\x8a\x72",
        "group16: FactoryReset 默认启用 16 组 (settings[10]=1: 0..9 + A..F)",
    ))
    out.append((
        0x080052E2, bytes.fromhex("114801707047"),
        fam.t_push(0, lr=True) + fam.t_bl(0x080052E4, s2["freset"]),
        "cfn_key: FactoryReset 尾部清零 KEY_FLAG=0 并安全返回",
    ))

    # 2d) C.Fn Page 3 KEY 菜单渲染 + 滚动条索引钳位
    out.append((
        0x08004B30, bytes.fromhex("2d230599"), fam.t_bl(0x08004B30, s2["cfn_p3"]),
        "cfn_key: C.Fn Page 3 渲染第 13 项 KEY (OFF/ON + 箭头 + 编辑反白)",
    ))
    out.append((
        0x08004BFE, bytes.fromhex("12780c26"), fam.t_bl(0x08004BFE, s2["scroll"]),
        "cfn_key: C.Fn 滚动条查表钳位 min(idx, 11) 防止第 13 项越界读表",
    ))

    # 2e) 机内版本 Ver 1.9 -> Ver 9.1.2 (原位 0x08004198..0x080041D3, 60 B，零洞表驱动循环)
    ver_orig = _ad600_orig_bytes(0x08004198, 60)
    va_v = 0x08004198
    vc = bytearray()
    vc += fam.t_adr(4, va_v + len(vc), va_v + 0x1C)      # adr r4, .tbl_ver (0x080041B4)
    vc += fam.t_movs_imm(5, 0)
    v_loop = va_v + len(vc)
    vc += fam.t_ldrb_reg(1, 4, 5)
    vc += fam.t_cmp_imm(1, 0xFF)
    vc += fam.t_bcond(va_v + len(vc), va_v + 0x18, 0x0)  # beq .done
    vc += fam.t_adds_ri(5, 5, 1)
    vc += fam.t_ldrb_reg(2, 4, 5)
    vc += fam.t_adds_ri(5, 5, 1)
    vc += fam.t_movs_imm(0, 0)
    vc += fam.t_bl(va_v + len(vc), _DRAW_SMALL_VA)
    vc += fam.t_bn(va_v + len(vc), v_loop)
    assert va_v + len(vc) == va_v + 0x18
    vc += fam.t_bn(va_v + len(vc), 0x080041D4)           # b.n 跳过数据表
    vc += fam.t_nop()                                    # 对齐至 0x080041B4
    assert va_v + len(vc) == va_v + 0x1C
    vc += bytes([
        0x92, 0x1F,  # 'V'
        0x9C, 0x28,  # 'e'
        0xA4, 0x35,  # 'r'
        0xB0, 0x09,  # '9'
        0xB8, 0x3F,  # '.'
        0xBC, 0x01,  # '1'
        0xC4, 0x3F,  # '.'
        0xC8, 0x02,  # '2'
        0xFF, 0xFF,
    ])
    vc += fam.t_nop() * ((60 - len(vc)) // 2)
    assert len(vc) == 60
    out.append((
        0x08004198, ver_orig, bytes(vc),
        "brand: C.Fn 顶栏版本号 Ver 1.9 -> Ver 9.1.2 (原位 60 B 表驱动)",
    ))

    # 2f) C.Fn 左栏 SLAVE -> RX (0x080042C8..0x08004303, 60 B，2 次原版 591C 调用 + NOP，无残余像素)
    slave_orig = _ad600_orig_bytes(0x080042C8, 60)
    rx_code = bytearray()
    for x_pos, ch_idx in ((0x1E, 0x1B), (0x29, 0x21)):   # 'R'(0x1B), 'X'(0x21)
        rx_code += fam.t_movs_imm(1, x_pos)
        rx_code += fam.t_movs_imm(3, 6)
        rx_code += fam.t_movs_imm(2, ch_idx)
        rx_code += struct.pack("<H", 0x9801)             # ldr r0, [sp, #4] (page=6)
        rx_code += fam.t_bl(0x080042C8 + len(rx_code), _DRAW_MENU_VA)
    rx_code += fam.t_nop() * ((60 - len(rx_code)) // 2)
    assert len(rx_code) == 60
    out.append((
        0x080042C8, slave_orig, bytes(rx_code),
        "brand: C.Fn 无线模式字符 SLAVE -> RX（清零多余 3 字位，无残余像素）",
    ))

    # 2g) RF 0xA9 远程功率处理（0x0800C38E..0x0800C399, 12 B）：支持 0x00..max_mp、0xFF 与 0xFE (1.1/1)
    rf_orig = bytes.fromhex("502a02704cd9ff2af7d149e0")
    rf_patch = fam.t_bl(0x0800C38E, s1["rf_rx"]) + fam.t_bn(0x0800C392, 0x0800C42E) + fam.t_nop() * 3
    assert len(rf_patch) == len(rf_orig)
    out.append((
        0x0800C38E, rf_orig, rf_patch,
        "rf_rx: 2.4G 0xA9 远程功率处理 (max=0x%02X, 0xFE->1/1+OD11=%d, 普通档清 OD11=0)" % (max_mp, int(od_on)),
    ))

    # 3) overdrive_11: 独立 OD11_FLAG 步进与脉宽缩放（不升压、不跳过 1/1）
    if od_on:
        rev2_blob, kd_va, ku_va, sc_va = _build_rev2_od11_helpers(max_mp)
        out.append((
            _REV2_T1_VA, _ad600_orig_bytes(_REV2_T1_VA, len(rev2_blob)), rev2_blob,
            "overdrive_11: 注入 Rev2 t1 独立 1.1/1 引擎 (KeyDown/KeyUp/C0E0)",
        ))
        kd_patch = fam.t_bl(0x08004FEE, kd_va) + fam.t_bn(0x08004FF2, 0x0800502A) + fam.t_nop() * 3
        out.append((
            0x08004FEE, bytes.fromhex("e37c502b1ad25b1ce37417e0"), kd_patch,
            "overdrive_11: KeyDown(减档) 独立步进 1.1/1 -> 1/1 -> 1/2+0.9 (不跳过 1/1)",
        ))
        ku_patch = fam.t_bl(0x08009A84, ku_va) + fam.t_bn(0x08009A88, 0x08009ACC) + fam.t_nop() * 3
        out.append((
            0x08009A84, bytes.fromhex("e27c002a20d0521ee2741de0"), ku_patch,
            "overdrive_11: KeyUp(增档) 独立步进 1/2+0.9 -> 1/1 -> 1.1/1 (不跳过 1/1)",
        ))
        out.append((
            0x0800C0E2, bytes.fromhex("03469142"), fam.t_bl(0x0800C0E2, sc_va),
            "overdrive_11: C0E0 脉宽缩放拦截 (1/1=5000/5400, 1.1/1=8000/8500us)",
        ))
        out.append((
            0x0800C100, struct.pack("<I", 5500), struct.pack("<I", 9000),
            "overdrive_11: 电压缩放脉宽钳位 5500 -> 9000us（不溢出 16 位定时器）",
        ))

    # 4) unlock_1024 / unlock_512（调整全部 0x50 上限及 COLOR / 造型灯 / t.1 安全保护）
    if mode is not None:
        tag = "unlock_1024" if mode == "1024" else "unlock_512"
        p_label = "1/1024" if mode == "1024" else "1/512"

        imm50_sites = [
            (0x0800BBEE, b"\x50\x2b", "Flash 参数加载上限 cmp r3,#0x50 -> #0x%02X" % max_mp),
            (0x0800C388, b"\x50\x21", "RF 远程越界钳位备用 movs r1,#0x50 -> #0x%02X" % max_mp),
            (0x08003ED8, b"\x50\x25", "引闪路径#1 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x08006F4E, b"\x50\x25", "引闪路径#2 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800A08E, b"\x50\x25", "引闪路径#3 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800AD56, b"\x50\x21", "引闪路径#4 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800B2CA, b"\x50\x25", "引闪路径#5 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800B52A, b"\x50\x25", "引闪路径#6 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800C4F6, b"\x50\x25", "引闪路径#7 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x08004036, b"\x50\x25", "HSS路径#1 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800704E, b"\x50\x25", "HSS路径#2 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800A18E, b"\x50\x25", "HSS路径#3 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800AEA8, b"\x50\x21", "HSS路径#4 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800B3CA, b"\x50\x25", "HSS路径#5 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800B62A, b"\x50\x25", "HSS路径#6 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800C5F6, b"\x50\x25", "HSS路径#7 索引基址 0x50 -> 0x%02X" % max_mp),
            (0x0800565C, b"\x50\x22", "t.1 时长显示索引基址 0x50 -> 0x%02X" % max_mp),
            (0x08006460, b"\x50\x20", "LCD 功率整档计算基址 0x50 -> 0x%02X" % max_mp),
            (0x0800654C, b"\x50\x20", "LCD 0.1档小数计算基址 0x50 -> 0x%02X" % max_mp),
        ]
        if not od_on:
            imm50_sites.insert(0, (0x08004FF0, b"\x50\x2b", "手动旋钮下限 cmp r3,#0x50 -> #0x%02X (%s)" % (max_mp, p_label)))
        for addr, orig2, desc in imm50_sites:
            out.append((addr, orig2, bytes([max_mp, orig2[1]]), "%s: %s" % (tag, desc)))

        out.append((
            _VOLT_GUARD_ADDR, _DEFAULT_IRQ_TRAP * 6, _build_volt_guard(),
            "%s: 注入 COLOR 充电电压保护 (vec[16..21], 24 B)：m_power>80 自动走标准满压" % tag,
        ))
        out.append((
            0x08007584, bytes.fromhex("09780129"), fam.t_bl(0x08007584, _VOLT_GUARD_ADDR),
            "%s: 充电电压调节入口调用 COLOR 电压保护" % tag,
        ))
        out.append((
            _T1_COLOR_ADDR, _DEFAULT_IRQ_TRAP * 4, _build_t1_color_sub(color_cut),
            "%s: 注入 t.1 COLOR 分支查表保护 (vec[26..30], cut=%d)" % (tag, color_cut),
        ))
        t1_call = (
            fam.t_cmp_imm(0, color_cut)
            + fam.t_bcond(0x08005712, 0x08005676, 0x3)
            + fam.t_bl(0x08005714, _T1_COLOR_ADDR)
        )
        out.append((
            0x08005710, bytes.fromhex("1c49800040184088"), t1_call,
            "%s: t.1 COLOR 分支 idx<%d 走 &t3，否则走 t2[idx-%d]" % (tag, color_cut, color_cut),
        ))
        out.append((
            _MOD_CLAMP_ADDR, _DEFAULT_IRQ_TRAP * 3, _build_mod_clamp(),
            "%s: 注入比例造型灯查表钳位 (vec[32..34], 12 B)：m_power 钳位 <=80" % tag,
        ))
        out.append((
            0x0800A9AA, bytes.fromhex("0978715c"), fam.t_bl(0x0800A9AA, _MOD_CLAMP_ADDR),
            "%s: 比例造型灯查表调用钳位 helper" % tag,
        ))

    if od_on or mode is not None:
        if od_on:
            t4_blob, cp6_va, cp7_va = _build_rev1_t4_color_od(color_cut)
            out.append((
                _REV1_T4_VA, _ad600_orig_bytes(_REV1_T4_VA, len(t4_blob)), t4_blob,
                "color: 注入 Rev1 t4 COLOR=1 脉宽与 OD11 独立增强 helper (cut=%d)" % color_cut,
            ))
        else:
            cp6 = _build_color_pulse_helper(_COLOR_PULSE6_ADDR, idx_reg=5, struct_reg=1, t1_reg=3, color_cut=color_cut)
            cp7 = _build_color_pulse_helper(_COLOR_PULSE7_ADDR, idx_reg=1, struct_reg=4, t1_reg=2, color_cut=color_cut)
            cp6_va, cp7_va = _COLOR_PULSE6_ADDR, _COLOR_PULSE7_ADDR
            out.append((
                _COLOR_PULSE6_ADDR, _DEFAULT_IRQ_TRAP * 12, cp6 + cp7,
                "color: 注入 7 处 COLOR=1 脉宽安全守护 (vec[36..47], cut=%d)" % color_cut,
            ))
        for addr in (0x08003F76, 0x08006FC0, 0x0800A100, 0x0800B33C, 0x0800B59C, 0x0800C568):
            out.append((
                addr, bytes.fromhex("c969a80040184088"),
                fam.t_bl(addr, cp6_va) + b"\x00\xbf\x00\xbf",
                "color: COLOR=1 脉宽查表 -> helper #1 @0x%08X" % addr,
            ))
        out.append((
            0x0800ADEA, bytes.fromhex("8800e16940184088"),
            fam.t_bl(0x0800ADEA, cp7_va) + b"\x00\xbf\x00\xbf",
            "color: COLOR=1 脉宽查表 -> helper #2 @0x0800ADEA",
        ))

    # 5) LCD 功率分母 / 1/1024 / 1.1/1 显示重构
    if mode is not None or od_on:
        lcd_blob, render_1024_va, render_11_va = _build_lcd_cave_helpers()
        if mode == "1024" or od_on:
            out.append((
                _REV0_T1_VA, _REV0_T1_ORIG, lcd_blob,
                "lcd: 注入 Rev0 t1 释放槽渲染引擎 (1/1024 + 1.1/1 共用循环)",
            ))
        lcd_code, lcd_tbl = _build_lcd_switch_and_table(mode, od_on, render_1024_va, render_11_va)
        out.append((
            0x0800646E,
            bytes.fromhex(
                "12d0012829d002282bd003282cd004282dd005282ed006282ed007282ed00828"
                "2ed05e49502008700227052606252ae0"
            ),
            lcd_code,
            "lcd: 原位重写 LCD 分母分发逻辑 (mode=%s, overdrive_11=%s)" % (mode or "oem", od_on),
        ))
        out.append((
            0x080064C8,
            bytes.fromhex(
                "01270226082511e0062704260de0032702260ae00127062607e0082704e00427"
                "02e0022700e0012700260025"
            ),
            lcd_tbl,
            "lcd: 分母数字查表 (%s)" % ("256..2" if mode is None else "512..1"),
        ))

    # 6) 主拍摄界面点阵 UI 重构
    if ui_on:
        out.extend(_build_ui_redesign_patches())

    # 7) 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 统一接收引擎（常驻）
    nttl_c1, nttl_c2 = studio_direct.receive(
        "ad600pro", _NTTL_C1_VA, 0x2000012F, _NTTL_STATE_RAM, 0x20000150, second=_NTTL_C2_VA
    )
    out.extend(studio_direct.patches("ad600pro"))
    out.append((
        0x0800C106, bytes.fromhex("502803d0ce4b1b789842"),
        native_ttl_rx.build_cm0_rx_hook10(0x0800C106, _NTTL_C1_VA),
        "nttl: 2.4G RX 0xA9 多品牌 Native TTL (0xE0..0xE5) 入口钩子",
    ))
    out.append((
        _NTTL_C1_VA, native_ttl_rx.CM0_DELAY_US_ORIG48[:len(nttl_c1)], nttl_c1,
        "nttl: 多品牌 Native TTL RX 洞 #1 @0x%08X (%d/48 B)" % (_NTTL_C1_VA, len(nttl_c1)),
    ))
    out.append((
        _NTTL_C2_VA, native_ttl_rx.CM0_DELAY_US_ORIG48[:len(nttl_c2)], nttl_c2,
        "nttl: 多品牌 Native TTL RX 洞 #2 @0x%08X (%d/48 B)" % (_NTTL_C2_VA, len(nttl_c2)),
    ))
    out.extend(native_ttl_rx.cm0_dup_redirect_patches(_NTTL_DELAY_KEEP, _NTTL_DELAY_CALLERS))

    return out


def _ad600pro_extra_verify(spec: fam.ModelSpec, patched_pay: bytes, orig_pay: bytes,
                           key: int, norm_opts: dict) -> list[tuple[bool, str]]:
    """Unicorn 全量深度验证：独立 C.Fn KEY、Ver 9.1.2、SLAVE->RX、16 组、RF 0xFE、1/1024、1.1/1 与 [KEY] 胶囊。"""
    mode = _effective_power_mode(norm_opts)
    ui_on = bool(norm_opts.get("ui_redesign"))
    od_on = bool(norm_opts.get("overdrive_11"))
    max_mp = 0x64 if mode == "1024" else (0x5A if mode == "512" else 0x50)

    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_HOOK_CODE, UC_PROT_ALL
    from unicorn.arm_const import (
        UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP,
    )
    import common

    results: list[tuple[bool, str]] = []

    def new_uc(pay: bytes):
        uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
        uc.mem_map(0x08000000, 0x20000, UC_PROT_ALL)
        uc.mem_map(0x20000000, spec.uc_ram_size, UC_PROT_ALL)
        uc.mem_write(fam.BASE, pay)
        uc.mem_write(spec.uc_sentinel, bytes.fromhex("fee7"))
        uc.reg_write(UC_ARM_REG_SP, spec.uc_stack)
        uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        return uc

    # -----------------------------------------------------------------------
    # 0) 常驻功能验证：LIGHT 未被劫持 / Reset 双清零 / C.Fn 第 13 项 KEY 导航、改值与持久化 /
    #    Ver 9.1.2 / SLAVE->RX / Page 3 KEY 与滚动条渲染 / 16 组 / RF 0xFE 远程功率
    # -----------------------------------------------------------------------
    light_orig = patched_pay[0x08003938 - fam.BASE:0x0800393A - fam.BASE] == bytes.fromhex("0a79")
    results.append((light_orig, "原版 LIGHT 背光读者 @0x08003938 保持原字节 0a 79（100%% 保留背光功能）"))

    # 0a) Reset 向量双清零 OD11_FLAG + KEY_FLAG
    rst_vec = struct.unpack_from("<I", patched_pay, 4)[0]
    uc_r = new_uc(patched_pay)
    uc_r.mem_write(_OD11_FLAG_ADDR, b"\x01\x01")
    uc_r.mem_write(0x080030D4, bytes.fromhex("7047"))
    uc_r.emu_start(rst_vec, spec.uc_sentinel, 0, 200)
    rst_ok = bytes(uc_r.mem_read(_OD11_FLAG_ADDR, 2)) == b"\x00\x00"
    results.append((rst_ok, "Reset 向量冷启动双清零：OD11_FLAG=0, KEY_FLAG=0 (%s)" % rst_ok))

    # 0b) C.Fn 导航回绕 (0..12) + 第 13 项 KEY 翻转与即时 SYNC 刷新（不触碰 0x200012A0 hadc）
    def run_cfn_nav(is_up: bool, start_idx: int) -> int:
        u = new_uc(patched_pay)
        u.mem_write(0x20000146, bytes([start_idx]))
        sp = spec.uc_stack - 24
        u.reg_write(UC_ARM_REG_SP, sp)
        if is_up:
            # 0x08009A34 epilogue: pop {r4,r5,r6,pc} (16 B)
            u.mem_write(sp + 12, struct.pack("<I", spec.uc_sentinel | 1))
            u.reg_write(UC_ARM_REG_R4, 0x2000012C)
            u.reg_write(UC_ARM_REG_R1, 0)
            u.emu_start(0x08009A34 | 1, spec.uc_sentinel, 0, 200)
        else:
            # 0x08004F72 epilogue: pop {r3,r4,r5,r6,r7,pc} (24 B)
            u.mem_write(sp + 20, struct.pack("<I", spec.uc_sentinel | 1))
            u.reg_write(UC_ARM_REG_R4, 0x2000012C)
            u.reg_write(UC_ARM_REG_R5, 12)
            u.emu_start(0x08004F72 | 1, spec.uc_sentinel, 0, 200)
        return u.mem_read(0x20000146, 1)[0]

    nav_ok = (
        run_cfn_nav(True, 11) == 12 and run_cfn_nav(True, 12) == 0
        and run_cfn_nav(False, 0) == 12 and run_cfn_nav(False, 12) == 11
    )
    results.append((nav_ok, "C.Fn 13 项导航闭环：11->12->0 & 0->12->11 (%s)" % nav_ok))

    def run_cfn_toggle(is_up: bool, init_kf: int, ident: int = 37) -> tuple[int, list, bytes]:
        u = new_uc(patched_pay)
        for addr in (spec.write_reg, spec.write_cmd, spec.delay_us):
            u.mem_write(addr, bytes.fromhex("7047"))
        u.mem_write(0x20000144, b"\x01\x01\x0c")          # in_cfn=1, edit=1, idx=12
        u.mem_write(0x20001294 + 9, bytes([ident]))
        u.mem_write(0x200012A0, b"\xAA\xBB\xCC\xDD")      # hadc 哨兵字节，严禁被改
        u.mem_write(_KEY_FLAG_ADDR, bytes([init_kf]))
        sp = spec.uc_stack - 24
        u.reg_write(UC_ARM_REG_SP, sp)
        calls: list = []

        def hk(_u, addr, _sz, _ud):
            if addr == spec.write_reg:
                calls.append((_u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))

        u.hook_add(UC_HOOK_CODE, hk)
        u.reg_write(UC_ARM_REG_R4, 0x2000012C)
        if is_up:
            u.mem_write(sp + 12, struct.pack("<I", spec.uc_sentinel | 1))
            u.reg_write(UC_ARM_REG_R1, 0)
            u.reg_write(UC_ARM_REG_R2, 0x20001294)
            u.emu_start(0x08009A04 | 1, spec.uc_sentinel, 0, 2000)
        else:
            u.mem_write(sp + 20, struct.pack("<I", spec.uc_sentinel | 1))
            u.emu_start(0x08004F60 | 1, spec.uc_sentinel, 0, 2000)
        return u.mem_read(_KEY_FLAG_ADDR, 1)[0], calls, bytes(u.mem_read(0x200012A0, 4))

    ar_on = bool(norm_opts.get("anti_replay", True))
    exp_on37 = common.private_sync(key, 37)
    exp_off37 = fam.ID_NUMERATOR // 38
    want_on37 = [(4, exp_on37 >> 8), (5, exp_on37 & 0xFF)]
    want_off37 = [(4, exp_off37 >> 8), (5, exp_off37 & 0xFF)]
    t1 = run_cfn_toggle(True, 0)
    t2 = run_cfn_toggle(True, 1)
    t3 = run_cfn_toggle(False, 0)
    t4 = run_cfn_toggle(False, 1)
    if ar_on:
        t5 = run_cfn_toggle(True, 2)
        t6 = run_cfn_toggle(False, 2)
        tog_ok = (
            t1[0] == 1 and t1[1][:2] == want_on37 and t1[2] == b"\xAA\xBB\xCC\xDD"
            and t2[0] == 2 and t2[1][:2] == want_on37 and t2[2] == b"\xAA\xBB\xCC\xDD"
            and t5[0] == 0 and t5[1][:2] == want_off37 and t5[2] == b"\xAA\xBB\xCC\xDD"
            and t3[0] == 2 and t3[1][:2] == want_on37 and t3[2] == b"\xAA\xBB\xCC\xDD"
            and t6[0] == 1 and t6[1][:2] == want_on37 and t6[2] == b"\xAA\xBB\xCC\xDD"
            and t4[0] == 0 and t4[1][:2] == want_off37 and t4[2] == b"\xAA\xBB\xCC\xDD"
        )
    else:
        tog_ok = (
            t1 == (1, want_on37, b"\xAA\xBB\xCC\xDD")
            and t2 == (0, want_off37, b"\xAA\xBB\xCC\xDD")
            and t3 == (1, want_on37, b"\xAA\xBB\xCC\xDD")
            and t4 == (0, want_off37, b"\xAA\xBB\xCC\xDD")
        )
    results.append((
        tog_ok,
        "C.Fn 第 13 项 KEY 增/减循环与即时同步：OFF/ON%s (0x%04X / 0x%04X), hadc(0x200012A0) 完好"
        % ("/AR" if ar_on else "", exp_on37, exp_off37),
    ))

    # 0c) EE_Save / EE_Load Flash 0x9C 独立持久化 + FactoryReset 默认 16 组与清 KEY
    ee_ok = True
    for flash_val, want_kf in ((0, 0), (1, 1), (2, 2 if ar_on else 0), (0xFFFFFFFF, 0)):
        u = new_uc(patched_pay)
        u.mem_write(0x2000133C + 0x9C, struct.pack("<I", flash_val))
        u.mem_write(_KEY_FLAG_ADDR, b"\x55")
        u.mem_write(0x0800BD34, bytes.fromhex("fee7"))
        u.emu_start(0x0800BD30 | 1, 0x0800BD34, 0, 500)
        if u.mem_read(_KEY_FLAG_ADDR, 1)[0] != want_kf or u.reg_read(UC_ARM_REG_R0) != 0x200013BC:
            ee_ok = False
    for kf_val in ((0, 1, 2) if ar_on else (0, 1)):
        u = new_uc(patched_pay)
        u.mem_write(_KEY_FLAG_ADDR, bytes([kf_val]))
        u.mem_write(_EE_SAVE_COMMIT_VA, bytes.fromhex("7047"))
        u.reg_write(UC_ARM_REG_R0, 0x2000133C)
        u.mem_write(0x0800C8F0, bytes.fromhex("fee7"))
        u.emu_start(0x0800C8EC | 1, 0x0800C8F0, 0, 500)
        if struct.unpack("<I", u.mem_read(0x2000133C + 0x9C, 4))[0] != kf_val:
            ee_ok = False
    if ar_on:
        # 压缩 Error_Disp 与原版逐调用比对 (E1/E3/E9/E0)
        err_ok = True
        for ec in (0xE1, 0xE3, 0xE9, 0xE0):
            outs = []
            for pay_x in (orig_pay, patched_pay):
                ue = new_uc(pay_x)
                ue.mem_write(_DRAW_SMALL_VA, b"\x70\x47")
                ue.mem_write(_DRAW_6X16_VA, b"\x70\x47")
                ue.mem_write(0x20000130, bytes([ec]))
                cs: list = []
                def hke(u_, ad, _s, _d, _c=cs):
                    if ad == _DRAW_6X16_VA:
                        _c.append((u_.reg_read(UC_ARM_REG_R0), u_.reg_read(UC_ARM_REG_R1), u_.reg_read(UC_ARM_REG_R2)))
                ue.hook_add(UC_HOOK_CODE, hke)
                ue.emu_start(0x080068E1, spec.uc_sentinel, 0, 5000)
                outs.append(cs)
            if outs[0] != outs[1]:
                err_ok = False
        results.append((err_ok, "压缩 Error_Disp (E1/E3/E9/E0) 与原版逐像素调用 100%% 一致"))
    u_fr = new_uc(patched_pay)
    u_fr.mem_write(_KEY_FLAG_ADDR, b"\x01")
    u_fr.emu_start(0x0800527C | 1, spec.uc_sentinel, 0, 1000)
    fr_ok = (
        u_fr.mem_read(_KEY_FLAG_ADDR, 1)[0] == 0
        and u_fr.mem_read(0x20001294 + 10, 1)[0] == 1
        and u_fr.mem_read(0x20000134, 1)[0] == 0x14
    )
    results.append((
        ee_ok and fr_ok,
        "Flash 0x9C 持久化 (EE_Load/EE_Save=%s) & FactoryReset (KEY=0, 16组默认=1: %s)" % (ee_ok, fr_ok),
    ))

    # 0d) 帧缓冲实测：Ver 9.1.2、SLAVE->RX（零残余像素）与 Page 3 KEY (OFF/ON/编辑反白/滚动条)
    def render_cfn(cfn_idx: int, key_val: int, edit_mode: int) -> bytes:
        u = new_uc(patched_pay)
        u.mem_write(0x20000146, bytes([cfn_idx]))
        u.mem_write(0x20000145, bytes([edit_mode]))
        u.mem_write(_KEY_FLAG_ADDR, bytes([key_val]))
        u.emu_start(0x08004194 | 1, spec.uc_sentinel, 0, 60000)
        return bytes(u.mem_read(_FB_ADDR, 240 * 16))

    def box_bits(fb: bytes, p0: int, p1: int, x0: int, x1: int) -> int:
        return sum(bin(fb[p * 240 + x]).count("1") for p in range(p0, p1) for x in range(x0, x1))

    fb_p0 = render_cfn(0, 0, 0)
    fb_p3_off = render_cfn(12, 0, 0)
    fb_p3_on = render_cfn(12, 1, 0)
    fb_p3_edit = render_cfn(12, 1, 1)

    # Ver 9.1.2 在 page 0..2 x=0x92..0xD2
    ver_lit = box_bits(fb_p0, 0, 2, 0x92, 0xD2)
    ver_dot1 = box_bits(fb_p0, 0, 2, 0xB8, 0xBC)
    ver_dot2 = box_bits(fb_p0, 0, 2, 0xC4, 0xC8)
    ver_ok = ver_lit > 140 and ver_dot1 > 0 and ver_dot2 > 0
    results.append((ver_ok, "点阵 Ver 9.1.2 渲染实测：像素=%d, 小数点1=%d, 小数点2=%d" % (ver_lit, ver_dot1, ver_dot2)))

    # Page 0 第 2 行 SLAVE -> RX (page 6..8, 'R' x=0x1E..0x28, 'X' x=0x29..0x33, 原 AVE x=0x35..0x55 须全空)
    rx_lit = box_bits(fb_p0, 6, 8, 0x1E, 0x35)
    rx_tail = box_bits(fb_p0, 6, 8, 0x35, 0x55)
    rx_ok = rx_lit > 40 and rx_tail == 0
    results.append((rx_ok, "点阵 SLAVE->RX 替换实测：'RX'像素=%d, 右侧原'AVE'区域残余=%d" % (rx_lit, rx_tail)))

    # Page 3 第 13 项 KEY：行0反白框含 KEY、右栏 OFF/ON(/AR)、箭头 '>' (x=0x96..0x9F) 在 OFF(p6)/ON(p8)/AR(p10) 切换、编辑反白
    p3_key_area = box_bits(fb_p3_off, 3, 5, 0x1E, 0x42)
    p3_off_txt = box_bits(fb_p3_off, 6, 8, 0xA0, 0xBE)
    p3_on_txt = box_bits(fb_p3_off, 8, 10, 0xA0, 0xB6)
    arr_off_p6 = box_bits(fb_p3_off, 6, 8, 0x96, 0x9F)
    arr_off_p8 = box_bits(fb_p3_off, 8, 10, 0x96, 0x9F)
    arr_on_p6 = box_bits(fb_p3_on, 6, 8, 0x96, 0x9F)
    arr_on_p8 = box_bits(fb_p3_on, 8, 10, 0x96, 0x9F)
    ar_p3_ok = True
    if ar_on:
        fb_p3_ar = render_cfn(12, 2, 0)
        p3_ar_txt = box_bits(fb_p3_ar, 10, 12, 0xA0, 0xB6)
        arr_ar_p6 = box_bits(fb_p3_ar, 6, 8, 0x96, 0x9F)
        arr_ar_p8 = box_bits(fb_p3_ar, 8, 10, 0x96, 0x9F)
        arr_ar_p10 = box_bits(fb_p3_ar, 10, 12, 0x96, 0x9F)
        ar_p3_ok = p3_ar_txt > 35 and arr_ar_p6 == 0 and arr_ar_p8 == 0 and arr_ar_p10 > 0
    edit_diff = fb_p3_edit != fb_p3_on
    # 滚动条底端滑块 (0x08012971[11]) 与 idx=11 一致
    fb_p2_11 = render_cfn(11, 0, 0)
    sb_col_11 = [fb_p2_11[p * 240 + 0xEC] for p in range(3, 15)]
    sb_col_12 = [fb_p3_off[p * 240 + 0xEC] for p in range(3, 15)]
    p3_ok = (
        p3_key_area > 100 and p3_off_txt > 50 and p3_on_txt > 35
        and arr_off_p6 > 0 and arr_off_p8 == 0
        and arr_on_p6 == 0 and arr_on_p8 > 0
        and ar_p3_ok and edit_diff and sb_col_12 == sb_col_11
    )
    results.append((
        p3_ok,
        "C.Fn Page 3 独立 KEY 菜单渲染实测：KEY=%d, OFF=%d, ON=%d, AR=%s, 箭头切换(p6:%d->%d,p8:%d->%d), 编辑反白=%s, 滚动条不越界=%s"
        % (p3_key_area, p3_off_txt, p3_on_txt, ar_p3_ok, arr_off_p6, arr_on_p6, arr_off_p8, arr_on_p8, edit_diff, sb_col_12 == sb_col_11),
    ))

    # 0e) 16 组完整验证 (GR 键循环 0..9/A..F + 2.4G 0xA9 组号匹配 0x00..0x0F & 0x50 ALL)
    u_gr = new_uc(patched_pay)
    u_gr.mem_write(0x20001294 + 10, b"\x01")              # 16 组模式
    u_gr.mem_write(0x2000012F, b"\x00")
    seq_gr = [0]
    for _ in range(16):
        u_gr.reg_write(UC_ARM_REG_R0, 0x2000012C)
        u_gr.reg_write(UC_ARM_REG_R1, 0)
        u_gr.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        u_gr.emu_start(0x08007C6A | 1, spec.uc_sentinel, 0, 200)
        seq_gr.append(u_gr.mem_read(0x2000012F, 1)[0])
    gr_cycle_ok = seq_gr == list(range(16)) + [0]

    def rf_grp_match(local_g: int, rx_g: int) -> bool:
        u = new_uc(patched_pay)
        u.mem_write(0x2000012F, bytes([local_g]))
        u.reg_write(UC_ARM_REG_R0, rx_g)
        u.mem_write(0x0800C112, bytes.fromhex("fee7"))    # matched
        u.mem_write(0x0800C206, bytes.fromhex("fee7"))    # rejected
        hit = [0]

        def hk(_u, addr, _sz, _ud):
            if addr in (0x0800C112, 0x0800C206):
                hit[0] = addr
                _u.emu_stop()

        u.hook_add(UC_HOOK_CODE, hk)
        u.emu_start(0x0800C104 | 1, 0, 0, 200)
        return hit[0] == 0x0800C112

    gr_rf_ok = (
        all(rf_grp_match(g, g) and rf_grp_match(g, 0x50) and not rf_grp_match(g, (g + 1) & 0xF) for g in range(16))
    )
    results.append((
        gr_cycle_ok and gr_rf_ok,
        "16 组全链路实测 (0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50)：GR循环=%s, 0xA9匹配=%s"
        % (gr_cycle_ok, gr_rf_ok),
    ))

    # 0f) 2.4G RF 0xA9 远程功率接收实测（含 0x00..max_mp、0xFE->1/1+OD11、0xFF、越界钳位）
    def run_rf_pwr(target_va: int, rf_byte: int, init_od: int = 1) -> tuple[int, int]:
        u = new_uc(patched_pay)
        u.mem_write(_OD11_FLAG_ADDR, bytes([init_od]))
        u.mem_write(target_va, b"\x22")
        u.reg_write(UC_ARM_REG_R0, target_va)
        u.reg_write(UC_ARM_REG_R2, rf_byte)
        u.mem_write(0x0800C42E, bytes.fromhex("fee7"))
        u.emu_start(0x0800C38E | 1, 0x0800C42E, 0, 500)
        return u.mem_read(target_va, 1)[0], u.mem_read(_OD11_FLAG_ADDR, 1)[0]

    rf_cases = [
        (0xFE, (0, 1 if od_on else 0)),
        (0x00, (0, 0)),
        (0x50, (0x50, 0)),
        (max_mp, (max_mp, 0)),
        (0x70, (max_mp, 0)),
        (0xFF, (0xFF, 0)),
    ]
    rf_ok = all(run_rf_pwr(_M_POWER_ADDR, b_in, init_od=1) == want for b_in, want in rf_cases)
    # Multi 功率 (0x20000140) 收到 0xFE 落 0 且不置位 OD11
    rf_multi_ok = run_rf_pwr(0x20000140, 0xFE, init_od=0) == (0, 0)
    results.append((
        rf_ok and rf_multi_ok,
        "2.4G RF 0xA9 远程功率接收实测 (max=0x%02X, 0xFE->1/1+OD11=%d, 正常档清OD11, 0xFF保留): %s"
        % (max_mp, int(od_on), rf_ok and rf_multi_ok),
    ))

    # -----------------------------------------------------------------------
    # 1) 全 3 硬件版本表初始化 + 引闪脉宽校验（含原版 1/1、独立 1.1/1 与 COLOR 保护）
    # -----------------------------------------------------------------------
    if mode == "1024":
        off_w = 0
        rev_pulses = {
            0: {0: 5000, 10: 1500, 80: 111, 90: 94, 100: 78},
            1: {0: 5000, 10: 1400, 80: 111, 90: 92, 100: 75},
            2: {0: 5400, 10: 1500, 80: 107, 90: 87, 100: 71},
        }
    elif mode == "512":
        off_w = 10
        rev_pulses = {
            0: {0: 5000, 10: 1500, 80: 111, 85: 102, 90: 94},
            1: {0: 5000, 10: 1400, 80: 111, 85: 102, 90: 92},
            2: {0: 5400, 10: 1500, 80: 107, 85: 97, 90: 87},
        }
    else:
        off_w = 20
        rev_pulses = {
            0: {0: 5000, 10: 1500, 80: 111},
            1: {0: 5000, 10: 1400, 80: 111},
            2: {0: 5400, 10: 1500, 80: 107},
        }

    revs = (
        (0, 0x08012D8C + off_w * 2, 0x08012C48, 0x08012EF8 + off_w * 2),
        (1, 0x080131A8 + off_w * 2, 0x08013064, 0x08013314 + off_w * 2),
        (2, 0x080135C4 + off_w * 2, 0x08013480, 0x08013730 + off_w * 2),
    )
    for rev_id, want_t1, want_t2, want_t4 in revs:
        if rev_id <= 1:
            uc = new_uc(patched_pay)
            uc.mem_write(0x08009660, bytes.fromhex("7047"))
            uc.mem_write(0x20000102, bytes([rev_id]))
            uc.emu_start(0x0800E440 | 1, spec.uc_sentinel, 0, 2000)
            got_t1 = struct.unpack("<I", uc.mem_read(0x200001D0, 4))[0]
            got_t2 = struct.unpack("<I", uc.mem_read(0x200001D4, 4))[0]
            got_t4 = struct.unpack("<I", uc.mem_read(0x200001DC, 4))[0]
            results.append((
                got_t1 == want_t1 and got_t2 == want_t2 and got_t4 == want_t4,
                "Rev%d 表初始化：t1=0x%08X t2=0x%08X t4=0x%08X" % (rev_id, got_t1, got_t2, got_t4),
            ))

        t2_volt80 = struct.unpack_from("<H", patched_pay, (want_t2 - fam.BASE) + 80 * 4)[0]
        results.append((
            t2_volt80 == 330,
            "Rev%d 满功率充电电压校验：t2[80].volt=%d (保持原版不升压)" % (rev_id, t2_volt80),
        ))

        want_pulses = rev_pulses[rev_id]
        for color_on in (0, 1):
            for mp, exp_normal in sorted(want_pulses.items()):
                uc2 = new_uc(patched_pay)
                uc2.mem_write(0x200001D0, struct.pack("<I", want_t1))
                uc2.mem_write(0x200001D4, struct.pack("<I", want_t2))
                uc2.mem_write(0x200001DC, struct.pack("<I", want_t4))
                uc2.mem_write(0x2000013E, b"\x01")
                uc2.mem_write(0x2000013F, bytes([mp]))
                uc2.mem_write(0x20001294, bytes([color_on]))
                uc2.mem_write(_OD11_FLAG_ADDR, b"\x00")
                uc2.mem_write(0x20000170, struct.pack("<H", 500))
                uc2.mem_write(0x0800C0E0, bytes.fromhex("7047"))
                uc2.emu_start(0x08003EBC | 1, spec.uc_sentinel, 0, 2000)
                pulse = struct.unpack("<H", uc2.mem_read(0x2000017A, 2))[0]
                if color_on == 1 and mp <= 80:
                    exp = struct.unpack_from("<H", patched_pay, (want_t2 - fam.BASE) + (80 - mp) * 4 + 2)[0]
                else:
                    exp = exp_normal
                if pulse != exp:
                    results.append((False, "Rev%d COLOR=%d mp=%d pulse=%d != %d" % (rev_id, color_on, mp, pulse, exp)))
                    break
            else:
                lo_mp = max(want_pulses)
                results.append((
                    True,
                    "Rev%d COLOR=%d 原版裸表脉宽通过 (1/1=%dus, 1/2=%dus, 最低mp=%d:%dus)"
                    % (rev_id, color_on, want_pulses[0], want_pulses[10], lo_mp, want_pulses[lo_mp]),
                ))

        if od_on:
            od_ok = True
            od_msgs = []
            for color_on in (0, 1):
                for od_flag, want_p in ((0, 5400 if rev_id == 2 else 5000), (1, 8500 if rev_id == 2 else 8000)):
                    uc_od = new_uc(patched_pay)
                    uc_od.mem_write(0x200001D0, struct.pack("<I", want_t1))
                    uc_od.mem_write(0x200001D4, struct.pack("<I", want_t2))
                    uc_od.mem_write(0x200001DC, struct.pack("<I", want_t4))
                    uc_od.mem_write(0x2000013E, b"\x01")
                    uc_od.mem_write(0x2000013F, b"\x00")
                    uc_od.mem_write(0x20001294, bytes([color_on]))
                    uc_od.mem_write(_OD11_FLAG_ADDR, bytes([od_flag]))
                    uc_od.mem_write(0x20000170, struct.pack("<H", 500))
                    uc_od.emu_start(0x08003EBC | 1, spec.uc_sentinel, 0, 2000)
                    got_p = struct.unpack("<H", uc_od.mem_read(0x2000017A, 2))[0]
                    if got_p != want_p:
                        od_ok = False
                    od_msgs.append("C%d/OD%d=%dus" % (color_on, od_flag, got_p))
            results.append((od_ok, "Rev%d 独立 1/1 vs 1.1/1 真实引闪：%s" % (rev_id, ", ".join(od_msgs))))

    # 2) 0x0800C0E0 电压缩放与安全钳位
    uc_s = new_uc(patched_pay)
    uc_s.mem_write(0x2000013E, b"\x01")
    uc_s.mem_write(0x2000013F, b"\x00")
    uc_s.mem_write(_OD11_FLAG_ADDR, bytes([1 if od_on else 0]))
    uc_s.reg_write(UC_ARM_REG_R0, 5000)
    uc_s.reg_write(UC_ARM_REG_R1, 200)
    uc_s.reg_write(UC_ARM_REG_R2, 330)
    uc_s.emu_start(0x0800C0E0 | 1, spec.uc_sentinel, 0, 2000)
    scaled = uc_s.reg_read(UC_ARM_REG_R0)
    exp_cap = 9000 if od_on else 5500
    results.append((
        scaled == exp_cap,
        "电压缩放脉宽钳位 @0x0800C0E0：%dus（期望 %dus，%s）"
        % (scaled, exp_cap, "1.1/1 解锁 9000us 安全上限" if od_on else "原版 5500us 上限"),
    ))

    # 2b) 拨轮独立步进链路 1/2+0.9 <-> 1/1 <-> 1.1/1
    if od_on:
        st_addr = 0x2000013E

        def step_up(mp: int, od: int) -> tuple[int, int, bool]:
            u = new_uc(patched_pay)
            u.mem_write(st_addr + 0x13, bytes([mp]))
            u.mem_write(_OD11_FLAG_ADDR, bytes([od]))
            u.reg_write(UC_ARM_REG_R4, st_addr)
            u.reg_write(UC_ARM_REG_R0, 0xA1)
            u.reg_write(UC_ARM_REG_R1, 0xB2)
            u.mem_write(0x08009ACC, bytes.fromhex("fee7"))
            u.emu_start(0x08009A84 | 1, 0x08009ACC, 0, 400)
            regs_ok = u.reg_read(UC_ARM_REG_R4) == st_addr and u.reg_read(UC_ARM_REG_R0) == 0xA1 and u.reg_read(UC_ARM_REG_R1) == 0xB2
            return u.mem_read(st_addr + 0x13, 1)[0], u.mem_read(_OD11_FLAG_ADDR, 1)[0], regs_ok

        def step_dn(mp: int, od: int) -> tuple[int, int, bool]:
            u = new_uc(patched_pay)
            u.mem_write(st_addr + 0x13, bytes([mp]))
            u.mem_write(_OD11_FLAG_ADDR, bytes([od]))
            u.reg_write(UC_ARM_REG_R4, st_addr)
            u.reg_write(UC_ARM_REG_R0, 0xA1)
            u.reg_write(UC_ARM_REG_R1, 0xB2)
            u.reg_write(UC_ARM_REG_R2, 0xC3)
            u.mem_write(0x0800502A, bytes.fromhex("fee7"))
            u.emu_start(0x08004FEE | 1, 0x0800502A, 0, 400)
            regs_ok = (
                u.reg_read(UC_ARM_REG_R4) == st_addr and u.reg_read(UC_ARM_REG_R0) == 0xA1
                and u.reg_read(UC_ARM_REG_R1) == 0xB2 and u.reg_read(UC_ARM_REG_R2) == 0xC3
            )
            return u.mem_read(st_addr + 0x13, 1)[0], u.mem_read(_OD11_FLAG_ADDR, 1)[0], regs_ok

        s1 = step_up(1, 0)
        s2 = step_up(0, 0)
        s3 = step_dn(0, 1)
        s4 = step_dn(0, 0)
        s5 = step_dn(max_mp, 0)
        chain_ok = s1 == (0, 0, True) and s2 == (0, 1, True) and s3 == (0, 0, True) and s4 == (1, 0, True) and s5 == (max_mp, 0, True)
        results.append((
            chain_ok,
            "拨轮独立步进链路 1/2+0.9->1/1->1.1/1->1/1->1/2+0.9: %s->%s->%s->%s"
            % (s1[:2], s2[:2], s3[:2], s4[:2]),
        ))

    # 3) COLOR 充电电压保护 + 造型灯钳位
    if mode is not None:
        for mp, want_z in ((80, True), (81, False), (max_mp, False)):
            uc = new_uc(patched_pay)
            uc.mem_write(0x20001294, b"\x01")
            uc.mem_write(0x2000013F, bytes([mp]))
            uc.reg_write(UC_ARM_REG_R1, 0x20001294)
            uc.reg_write(UC_ARM_REG_R0, 0x55)
            uc.mem_write(0x080075A2, bytes.fromhex("fee7"))
            uc.mem_write(0x0800758A, bytes.fromhex("fee7"))
            stopped = [0]

            def hk(_u, addr, _sz, _ud):
                if addr in (0x080075A2, 0x0800758A):
                    stopped[0] = addr
                    _u.emu_stop()

            uc.hook_add(UC_HOOK_CODE, hk)
            uc.emu_start(0x08007584 | 1, 0, 0, 500)
            took_t2 = (stopped[0] == 0x080075A2)
            r0_ok = (uc.reg_read(UC_ARM_REG_R0) == 0x55)
            results.append((
                took_t2 == want_z and r0_ok,
                "COLOR 电压保护 mp=%d -> %s (r0完好=%s)"
                % (mp, "走 t2 色温低压" if took_t2 else "回退 509V 标准满压", r0_ok),
            ))

        uc_m = new_uc(patched_pay)
        uc_m.mem_write(0x2000013F, bytes([max_mp]))
        uc_m.reg_write(UC_ARM_REG_R1, 0x2000013F)
        uc_m.reg_write(UC_ARM_REG_R6, 0x080137FA)
        uc_m.mem_write(0x0800A9AE, bytes.fromhex("fee7"))
        uc_m.emu_start(0x0800A9AA | 1, 0x0800A9AE, 0, 500)
        m_pat = uc_m.reg_read(UC_ARM_REG_R1)
        results.append((
            m_pat == 0,
            "比例造型灯越界钳位 mp=%d：补丁=%d（安全最低档）" % (max_mp, m_pat),
        ))

    # 4) LCD 功率渲染实测
    if mode is not None or od_on:
        def draw_lcd_fb(mp: int, od: int = 0) -> bytes:
            u = new_uc(patched_pay)
            u.mem_write(_M_POWER_ADDR, bytes([mp]))
            u.mem_write(_OD11_FLAG_ADDR, bytes([od]))
            u.mem_write(0x2000014D, b"\x00")
            u.mem_write(0x20000141, b"\x00")
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_R1, 20)
            u.emu_start(0x08006444 | 1, spec.uc_sentinel, 0, 20000)
            return bytes(u.mem_read(_FB_ADDR, 240 * 16))

        fb_1 = draw_lcd_fb(0, 0)
        fb_10 = draw_lcd_fb(10, 0)
        lit_1 = box_bits(fb_1, 1, 5, 18, 120)
        tail_1 = box_bits(fb_1, 1, 5, 72, 96)
        ok_disp0 = 250 <= lit_1 <= 450 and fb_1 != fb_10 and tail_1 == 0
        msg_disp0 = "LCD 1/1 (OD=0): lit=%d, 右侧留白(72..95)=%d" % (lit_1, tail_1)
        if od_on:
            fb_11 = draw_lcd_fb(0, 1)
            lit_11 = box_bits(fb_11, 1, 5, 18, 120)
            tail_11 = box_bits(fb_11, 1, 5, 72, 96)
            point = box_bits(fb_11, 4, 5, 39, 42)
            gaps = box_bits(fb_11, 1, 5, 37, 39) + box_bits(fb_11, 1, 5, 42, 46)
            ok_disp0 = ok_disp0 and lit_11 > 600 and tail_11 > 80 and point > 0 and not gaps and fb_11 != fb_1
            msg_disp0 += " | 1.1/1 (OD=1): lit=%d, 分母'1'(72..95)=%d" % (lit_11, tail_11)
        results.append((ok_disp0, msg_disp0))

        if mode == "1024":
            fb_100 = draw_lcd_fb(100)
            fb_95 = draw_lcd_fb(95)
            lit_100 = box_bits(fb_100, 1, 5, 20, 118)
            tail_95 = box_bits(fb_95, 1, 5, 118, 165)
            tail_100 = box_bits(fb_100, 1, 5, 118, 165)
            results.append((
                lit_100 > 500 and tail_95 > 40 and tail_100 == 0,
                "LCD 1/1024 渲染实测：1/1024 像素=%d，+0.5 尾缀=%d，整档尾缀=%d"
                % (lit_100, tail_95, tail_100),
            ))

        mid_cases = [(90, (5, 1, 2), "1/512"), (80, (2, 5, 6), "1/256"), (10, (2, 0, 0), "1/2")]
        if mode is None:
            mid_cases = [(80, (2, 5, 6), "1/256"), (70, (1, 2, 8), "1/128"), (10, (2, 0, 0), "1/2")]
        mid_ok = True
        mid_msg = []
        for mp, want_d, lbl in mid_cases:
            uc_l = new_uc(patched_pay)
            uc_l.mem_write(_M_POWER_ADDR, bytes([mp]))
            uc_l.mem_write(0x080064F4, bytes.fromhex("fee7"))
            uc_l.emu_start(0x08006458 | 1, 0x080064F4, 0, 2000)
            got_d = (uc_l.reg_read(UC_ARM_REG_R7), uc_l.reg_read(UC_ARM_REG_R6), uc_l.reg_read(UC_ARM_REG_R5))
            if got_d != want_d:
                mid_ok = False
            mid_msg.append("%s=%s" % (lbl, got_d))
        results.append((mid_ok, "LCD 中间分母查表：" + ", ".join(mid_msg)))

    # 5) 主拍摄界面 UI 重构 [KEY] 胶囊 (读取 RAM[0x20001835] >= 1)
    if ui_on:
        def run_ui_hook(key_val: int) -> bytes:
            uc_u = new_uc(patched_pay)
            uc_u.mem_write(0x080063D8, bytes.fromhex("7047"))
            uc_u.mem_write(_KEY_FLAG_ADDR, bytes([key_val]))
            uc_u.mem_write(0x0800543C, bytes.fromhex("fee7"))
            uc_u.emu_start(0x08005438 | 1, 0x0800543C, 0, 5000)
            return bytes(uc_u.mem_read(_FB_ADDR, 240 * 8))

        fb_off = run_ui_hook(0)
        fb_on = run_ui_hook(1)
        fb_ar = run_ui_hook(2)
        div_ok = (fb_off[3 * 240 + 0] & 0x20) != 0 and (fb_off[3 * 240 + 1] & 0x20) == 0
        pill_off_zero = all(fb_off[240 + x] == 0 and fb_off[x] == 0 for x in range(130, 156))
        pill_border_on = fb_on[240 + 130] == 0xFF and fb_on[240 + 155] == 0xFF and (fb_on[130] & 0x07) == 0x07
        glyphs_inverted = any(fb_on[240 + x] < 0xFF for x in range(133, 153))
        results.append((
            div_ok and pill_off_zero and pill_border_on and glyphs_inverted and fb_ar == fb_on,
            "点阵 UI 重构 [KEY] 胶囊 & y=26 分隔线实测：分隔线=%s, KEY OFF全空=%s, KEY ON/AR反白胶囊=%s"
            % (div_ok, pill_off_zero, pill_border_on and glyphs_inverted and fb_ar == fb_on),
        ))

    if mode in ("1024", "512"):
        results.append(hss_cm0.verify_studio(DEVICE["id"], patched_pay, fam.BASE))

    # 6) 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) + 原版 0xB9 回归 Unicorn 实证
    def _rx_nttl(wire: int, key_b: int, val_b: int, *,
                 my_grp: int = 0x0A, init_ttl: int = 0x77, init_brand: int = 3):
        un = new_uc(patched_pay)
        un.mem_write(0x2000012F, bytes([my_grp]))
        un.mem_write(0x2000013E, b"\x00")           # TTL 模式
        un.mem_write(0x20000148, b"\x01")           # r4 -> 直接返回路径 0x0800C434..0x0800C442
        un.mem_write(0x20000150, bytes([init_brand]))
        un.mem_write(0x20000179, bytes([init_ttl]))
        un.mem_write(_NTTL_STATE_RAM, bytes(4))
        un.reg_write(UC_ARM_REG_R0, wire)
        un.reg_write(UC_ARM_REG_R1, key_b)
        un.reg_write(UC_ARM_REG_R2, val_b)
        un.emu_start(0x0800C104 | 1, spec.uc_sentinel, 0, 2000)
        return (
            un.mem_read(0x20000179, 1)[0],
            un.mem_read(0x20000150, 1)[0],
            bytes(un.mem_read(_NTTL_STATE_RAM, 4)),
        )

    nttl_hdr_ok = all(
        _rx_nttl(0x50, native_ttl_rx.KEY_HDR, h) == (0x77, 3, bytes([h, 0, 0, 0]))
        for h in native_ttl_rx.TEST_BRAND_HDRS + native_ttl_rx.TEST_BRAND_HDRS_HSS
    )
    nttl_tel_ok = all(
        (r := _rx_nttl(g, k, v))[0] == 0x77 and r[1] == 3
        and (k != native_ttl_rx.KEY_WIRE or r[2][1] == v)
        for g, k, v in native_ttl_rx.TEST_TELEMETRY_FRAMES
    )
    r_msk = _rx_nttl(0x50, native_ttl_rx.KEY_EFF, native_ttl_rx.TEST_PREFLASH_MASK)
    r_mis = _rx_nttl(0x0B, native_ttl_rx.KEY_EFF, 0x58, my_grp=0x0A)
    nttl_e5_ok = (
        r_msk == (0x77, 3, bytes([0, 0, native_ttl_rx.TEST_PREFLASH_MASK, 0]))
        and r_mis == (0x77, 3, bytes(4))
        and all(
            _rx_nttl(0x0A, native_ttl_rx.KEY_EFF, eff, my_grp=0x0A)
            == (eff, native_ttl_rx.STOCK_BRAND_8EV, bytes([0, 0, 0, eff]))
            for eff in native_ttl_rx.TEST_EFF_B0S
        )
        and _rx_nttl(0x0F, native_ttl_rx.KEY_EFF, 0x58, my_grp=0x0F)
        == (0x58, native_ttl_rx.STOCK_BRAND_8EV, bytes([0, 0, 0, 0x58]))
    )
    nttl_b9_ok = all(
        _rx_nttl(0x0A, native_ttl_rx.KEY_STOCK_TTL, v, init_brand=3) == (v, 3, bytes(4))
        for v in native_ttl_rx.TEST_STOCK_B9_VALS
    )
    results.append((
        nttl_hdr_ok and nttl_tel_ok and nttl_e5_ok and nttl_b9_ok,
        "多品牌 Native TTL RX (0xE0..0xE5 + 0xB9回归) Unicorn 实证: "
        "6品牌0xE0=%s, 遥测0xE1..0xE4=%s, 0xE5掩码/拒收/16组全范围至1/8192=%s, 0xB9回归=%s"
        % (nttl_hdr_ok, nttl_tel_ok, nttl_e5_ok, nttl_b9_ok),
    ))

    return results


def _build_ar_spec(*, allow_missing: bool = False) -> fam.Cc2500ArSpec:
    return fam.Cc2500ArSpec(
        role="rx",
        ar_ram=0x20001840,
        cc_init_va=0x0800DED6,
        orig_cc_init=_ad600_orig_bytes(0x0800DED6, 376, allow_missing=allow_missing),
        set_ch_va=0x0800CA88,
        orig_set_ch=_ad600_orig_bytes(0x0800CA88, 60, allow_missing=allow_missing),
        freq_tbl_va=0x08013922,
        spi_wr_va=0x0800E1E8,
        spi_rd_va=0x0800E1A4,
        orig_write_reg=_ad600_orig_bytes(0x0800E10E, 12, allow_missing=allow_missing),
        cave2_va=_ERR_CAVE2_VA,
        orig_cave2=_ad600_orig_bytes(_ERR_CAVE2_VA, _ERR_DISP_END - _ERR_CAVE2_VA, allow_missing=allow_missing),
        rx_fifo_va=0x0800E07C,
        arm_1a_va=0x0800C29E,
        arm_1a_mode="r4_r3_mov1",
    )


AR_SPEC = _build_ar_spec(allow_missing=True)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=68409,
    payload_size=68100,
    payload_sha256="19f575d6786d577dbb03bbd21659dd9f729bb1d589f1dc23c6814d8ef376a0e5",
    sync_fn=0x0800CAC8,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f6f70efb0446010a042001f018fbe1b2052001f014fb"
        "142001f0d8f9332001f06ffb7d20c00001f0d1f910bd68c30000"
    ),
    div_fn=0x080030F0,
    write_reg=0x0800E10E,
    write_cmd=0x0800E1D0,
    delay_us=0x0800DE9C,
    settings_base=0x20001294,
    id_idx=9,
    flag_idx=12,
    flag_on_value=1,
    flag_label="C.Fn KEY (item 13)",
    refresh=fam.VecHookSpec(
        dec_addr=0x08004FA2,
        dec_orig=bytes.fromhex("09290dd0"),
        dec_item_reg=1,
        dec_base_reg=0,
        inc_addr=0x08009A26,
        inc_orig=bytes.fromhex("092816d0"),
        inc_item_reg=0,
        inc_base_reg=2,
    ),
    reader_masks=(),
    cfn_max_table_addr=0x08012B3E,
    cfn_max_table=bytes.fromhex("010201040296020406630101"),
    uc_ram_size=0x4000,
    uc_stack=0x20002800,
    uc_sentinel=0x20003C00,
    ar_spec=AR_SPEC,
    extra_patches_fn=_ad600pro_extra_patches,
    extra_verify_fn=_ad600pro_extra_verify,
    key_flag_addr_override=_KEY_FLAG_ADDR,
)


def _ensure_ar_spec() -> None:
    global AR_SPEC, SPEC
    if not AR_SPEC.orig_cc_init:
        from dataclasses import replace
        AR_SPEC = _build_ar_spec(allow_missing=False)
        SPEC = replace(SPEC, ar_spec=AR_SPEC)


def _apply_base(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    _ad600_orig_bytes.load(data)
    _ensure_ar_spec()
    return fam.apply_model(SPEC, data, key, options=options)


def _verify_base(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    _ensure_ar_spec()
    return fam.verify_model(SPEC, patched, key, options=options)


_PANEL = studio_panel.section(DEVICE["id"], SPEC)
DEVICE["out_size"] = _PANEL.source_size + _PANEL.size
DEVICE["notes"] += " C.Fn 第 4 页增加 TTL 接收，默认自动。按本机范围处理手动请求。"
DEVICE["usage"]["tip"] += " 第 4 页 TTL 的 AUT 按组接收，STD 仅使用标准读数，独立保存。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _PANEL.apply(DEVICE, _apply_base, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _PANEL.verify(DEVICE, _verify_base, patched, key, options)
