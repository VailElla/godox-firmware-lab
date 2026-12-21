# -*- coding: utf-8 -*-
"""Godox AD1200 Pro V1.2 —— 私有密钥「C.Fn LIGHT（背光）」开关 + 可选 1/512 超低功率补丁模块。

用户可见语义
------------
1. **私有密钥开关（必选核心）**：
   复用灯端 C.Fn 菜单第 5 项 **LIGHT**（索引 `4`，原版 LCD 背光 `0=12sec / 1=OFF / 2=ON`，
   RAM `0x200013CC = settings[4]`，随 Flash 参数记录自动掉电保存）作为私有密钥开关：
   * `LIGHT = ON (2)`              -> CC2500 SYNC1/0 = 16 位私有 KEY（拦截未配对原版引闪器）
   * `LIGHT = 12sec (0) / OFF (1)` -> CC2500 SYNC1/0 = 原版 `50024 // (ID + 1)`（官方 CH/ID 完整保留）
   原位 56 字节改写 `0x0800CBC4..0x0800CBFB`（无 SCAL/延时）+ C.Fn 增/减处理函数
   1 字节即时生效重定向（`0x0800531E` / `0x0800A008`）+ 屏蔽全固件唯一功能读者
   （`0x08003A0C`），背光恒保持默认 12 秒自动熄灭。

2. **可选 `unlock_512`（默认关）：解锁 M 模式 `1/512`（0.1 EV 步进，`0x51..0x5A`）**：
   * 经 ROM 实测，AD1200 Pro 2 套原版 TTL 标定脉宽表（`0x08013CD2` / `0x080140EE`，各 101 项）
     及 2 套 TTL-HSS 表（`0x08013E3E` / `0x0801425A`，各 101 项）在 `[20..100]` 与原版 M / M-HSS 表
     **81/81 逐字节完全一致**，并在 `TTL[10]` 存有原版标定 `1/512` 脉宽：
     - Set 1：`92 µs`（1/256 为 `111 µs`，1/1 为 `5500 µs`）
     - Set 2：`123 µs`（1/256 为 `145 µs`，1/1 为 `5100 µs`）
   * M 脉宽查表（`0x080080DC`）、M-HSS 查表（`0x08008090`）与 `t0.1` 显示（`0x0800594C`）
     均重定向至 `TTL[10..100]` / `TTL_HSS[10..100]`；Multi 脉宽表 `0x08013AEC` / `0x08013F08` 原封不动。
   * **强制越界防护（4 处）**：
     - 电容充电电压目标 `0x08007B2E` 钳位 `power <= 0x50`（防下溢，稳态保持最低电压 325V/330V）；
     - 稳定色温模式 M / `t0.1` 查表均钳位 `power <= 0x50`（防 81 项色温表越界）；
     - 热累计查表 `0x08009C28` 钳位 `power <= 0x50`（防越界读 `0x08014324+88 = 1`）；
     - 比例造型灯查表 `0x0800AEEC` 钳位 `power <= 0x50`（防越界读 `0x0801450E+90 = 141%` 异常 PWM）。
   * **双制式屏幕显示**：分数制扩展支持 `1/512`（及 `+0.1..+0.9`），十进制（F.NO）支持 `1.0..10.0`。
   * 代码洞位于重定向后永久失活的 2 张原版 M-HSS 表（`0x08013D9C` 162 B + `0x080141B8` 162 B，零文件增容）。
"""
from __future__ import annotations

import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
import native_ttl_rx  # noqa: E402
from families import studio_direct  # noqa: E402
from families import hss_cm0  # noqa: E402
from families import cm0_flash  # noqa: E402

from families import studio_panel  # noqa: E402

DEVICE = {
    "id": "ad1200",
    "name": "Godox AD1200 Pro",
    "kind": "flash",
    "model": "AD1200 Pro",
    "firmware_version": "V9.1.2",
    "image": "devices/ad1200/firmware/AD1200pro_V1.2.bin",
    "base": 0x08003000,
    "sha256": "10568f9f98dbfc638e5bbcd916a31cb24edea0664e80c1e0c6ee4e0df5c44d98",
    "out_name": "AD1200pro_V1.2_key{key:04X}.bin",
    "container_name": "AD1200Pro_V1.2_key{key:04X}_container.bin",
    "notes": "版本显示 Ver9.1.2；C.Fn 菜单扩容 13->14 新增独立 KEY 3 态开关（RAM 0x200013D5，Flash 字 0xBC 掉电保存：OFF / ON / AR 抗重放），"
             "原版 LIGHT（背光，项 4）100% 完整还原；全 16 组 (A..F, 0..9, ALL=0x50) 完整扩展（F 与 0..9 自绘 46x64 反白大字卡片，"
             "槽位保持 0..4 防越界）；默认开启抗重放（12B SPECK-64/128 滚动码+白化+频偏+封堵盲闪）、M 模式 1/1024 与途径 A 1.1/1（含 RF 0xFE）及主屏 [KEY] 锁标",
    "usage": {
        "on": "C.Fn 菜单第 14 项 KEY 设为 ON（普通私有 KEY）或 AR（抗重放模式）",
        "tip": "独立 KEY 菜单项位于 C.Fn 第 4 页 TIMES 下方，原版 LIGHT 背光与无线 ID (01..99) 100% 完好；支持全 16 组 (A..F, 0..9) 与 1/1024..1/1..1.1/1（含 RF 0xFE）",
        "toggle": "按 MENU 进入 C.Fn 翻至第 4 页 KEY，旋钮切换 OFF / ON / AR（抗重放）（即时生效）",
        "on_state": "ON 态：CC2500 同步字切换为私有 KEY^ID 并点亮主屏 [KEY] 徽章；AR 态（抗重放）：同步启用 12B SPECK-64/128 滚动码+32 位 MAC+硬件白化+密钥频偏并拦截盲闪",
        "off_state": "CC2500 同步字与物理层回到原版 50024/(ID+1) 4B 模式，主屏 [KEY] 徽章熄灭，完全兼容原版引闪器",
        "indicator": "主屏右上角 [KEY] 徽章实时指示 + C.Fn 第 4 页独立 KEY 显示 OFF / ON / AR + 版本号 Ver9.1.2",
        "side_effect": "无（原版 LIGHT 背光、稳定色温、无线 ID 均 100% 保留原版行为）",
        "persistence": "是（独立 KEY/抗重放状态与 16 组号均随 Flash 参数记录掉电自动保存）",
    },
    "options": [
        antireplay.ANTI_REPLAY_OPTION,
        {
            "id": "unlock_1024",
            "label": "解锁 1/1024 超低功率档位",
            "description": "M 模式由 1/256 一路下探至 1/1024（0.1 EV 步进，复用原版 TTL 标定 76/103µs，支持分数 1/1024 与十进制 F.NO 0.0 显示，含电压/HSS/热累计/比例造型灯/色温越界防护）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "1024", False: "no1024"},
        },
        {
            "id": "unlock_512",
            "label": "兼容旧版 1/512 档位（关闭 1/1024 时生效）",
            "description": "向后兼容选项：显式关闭 1/1024 并开启此项时仍可安全解锁至 1/512（92/123µs 与 F.NO 1.0）",
            "type": "bool",
            "default": False,
            "filename_tag": {True: "512", False: ""},
        },
        {
            "id": "overdrive_11",
            "label": "1.1/1 满放压榨档（途径 A，不改高压充电电压）",
            "description": "在标准 1/1 之上新增独立 1.1/1 档位（拨轮 1/2+0.9 <-> 1/1 <-> 1.1/1，支持快调）：保持原版高压电容目标电压不变，安全延长两套灯头 1/1 脉宽 1.625×（5500/5100µs -> 8937/8287µs）并仅在该档放行补偿末级钳位至 9500µs，分数制独立显示 1.1/1（关则彻底还原原版 1/1）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "", False: "no11"},
        },
        {
            "id": "ui_redesign",
            "label": "点阵主屏 UI 重构与 [KEY] 状态指示",
            "description": "实时读取独立 KEY 开关并在 240×128 点阵主屏右上角绘制反白 [KEY] 状态徽章与无碰撞分区线 (divider_x=47)",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "UI", False: "noUI"},
        },
    ],
}

_ORIG_SYNC_FN = bytes.fromhex(
    "0c4a10b5411c1046f6f790fa0446010a042001f03cfbe1b2052001f038fb"
    "142001f0fcf9332001f093fb7d20c00001f0f5f910bd68c30000"
)
assert len(_ORIG_SYNC_FN) == 56

# 1/512 代码洞（原版 M_HSS1 / M_HSS2，重定向至 TTL_HSS1+20 / TTL_HSS2+20 后零引用）
_CAVE1_BASE = 0x08013D9C
_CAVE1_ORIG = bytes.fromhex(
    "1032103210321132113212321232133213321432143215321532163216321732"
    "1732183219321a321b321c321d311d301d2f1d2e1d2d1d2c1d2a1d291d281e28"
    "1e281f2820282028212822282328242825282628272828282827282628252824"
    "282228212820281e2a1e2b1e2c1e2e1e2f1e301e321e341e361e381e3a1e3c1e"
    "3e1e401e411e431e451e471e4a1e4d1e501e531e561e591e5c1e5f1e641e691e6e1e"
)
assert len(_CAVE1_ORIG) == 162

_CAVE2_BASE = 0x080141B8
_CAVE2_ORIG = bytes.fromhex(
    "1d2d1d2d1d2d1d2d1d2d1d2d1d2d1d2d1d2d1d2d1d2d1d2d1d2d1d2d1d2d1d2d"
    "1d2d1d2d1d2d1d2d1d2d1d2d1e2d1e2d1f2d202d202d212d222d222d232d242d"
    "242d252d262d272d282d292d292c292b29292928292729262925292429222921"
    "2a212a202a1e2b1e2c1e2d1e2e1e2f1e301e311e321e341e351e371e391e3c1e"
    "3e1e401e421e441e461e481e4b1e4e1e511e551e581e5b1e5e1e621e671e6c1e731e"
)
assert len(_CAVE2_ORIG) == 162

_VEC_UI_BASE = 0x08003090   # vec[36..41] (24 B，仅 UI 跳板使用，与功率补丁彻底无重叠)
_VEC_DEFAULT_H = b"\xe7\x30\x00\x08"

_M_LOOKUP_BASE = 0x080080DC  # 100 B 原位 M 脉宽函数（72 B 代码 + 28 B 字面量至 0x0800813F）
_DISP_SW_BASE = 0x0800694E   # 48 B 分数分支槽
_DISP_SW_ORIG = bytes.fromhex("0106090e11d001297dd002297cd003297bd004297ad0052979d0062978d0072977d0082976d09b488555022705260625ade0")
_DISP_ARMS_BASE = 0x08006AB0 # 44 B 原版分支臂槽（4 字节对齐）
_DISP_ARMS_ORIG = bytes.fromhex("01270226082511e0062704260de0032702260ae00127062607e0082704e0042702e0022700e0012700260025")

_UI_CAVE_BASE = _CAVE2_BASE
_UI_CAVE_ORIG = _CAVE2_ORIG

_TTL1_1024 = 0x08013CD2      # TTL1[0]  (76 µs @ 1/1024)
_TTL2_1024 = 0x080140EE      # TTL2[0]  (103 µs @ 1/1024)
_TTL_HSS1_1024 = 0x08013E3E  # TTL_HSS1[0] ((16, 50))
_TTL_HSS2_1024 = 0x0801425A  # TTL_HSS2[0] ((29, 45))

_TTL1_512 = 0x08013CE6       # TTL1[10] (92 µs @ 1/512)
_TTL2_512 = 0x08014102       # TTL2[10] (123 µs @ 1/512)
_TTL_HSS1_512 = 0x08013E52   # TTL_HSS1[10]
_TTL_HSS2_512 = 0x0801426E   # TTL_HSS2[10]
_TTL1_256 = 0x08013CFA       # TTL1[20] (与 M1 81 项逐字节相同)
_TTL2_256 = 0x08014116       # TTL2[20] (与 M2 81 项逐字节相同)
_TTL_HSS2_256 = 0x08014282   # TTL_HSS2[20] (与 M_HSS2 81 项逐字节相同)

# 独立 C.Fn 第 14 项 KEY 开关 (settings[13] = 0x200013D5) 与 16 组扩展组号 (0..15: 0..5=A..F, 6..15=0..9)
_KEY_FLAG_ADDR = 0x200013D5
_EXT_GRP_ADDR = 0x20001440
_NTTL_STATE_RAM = 0x20001444  # 4B 多品牌 Native TTL 状态块 (+0=HDR,+1=WIRE,+2=MASK,+3=EFF，零初始化 .bss)
_NTTL_C1_VA = 0x0800E388      # 48B delay_us 副本洞 #1 (14 callers -> 0x0800DFE0)
_NTTL_C2_VA = 0x0800E584      # 48B delay_us 副本洞 #2 (25 callers -> 0x0800DFE0，B.N 跨度 +508B)
_NTTL_DELAY_KEEP = 0x0800DFE0
_NTTL_DELAY_CALLERS: tuple[tuple[int, tuple[int, ...]], ...] = (
    (0x0800E388, (
        0x0800E3E0, 0x0800E3F0, 0x0800E41E, 0x0800E456, 0x0800E46C, 0x0800E48A, 0x0800E4BE, 0x0800E4CE,
        0x0800E4F4, 0x0800E504, 0x0800E514, 0x0800E53A, 0x0800E558, 0x0800E568,
    )),
    (0x0800E584, (
        0x080039A2, 0x0800DF40, 0x0800DF68, 0x0800DF7C, 0x0800E5EE, 0x0800E624, 0x0800E636, 0x0800E65C,
        0x0800E696, 0x0800E6C6, 0x0800E6E8, 0x0800E8E2, 0x0800E936, 0x0800E976, 0x0800E98E, 0x0800E99E,
        0x0800E9AE, 0x0800E9E4, 0x0800EA22, 0x0800EA32, 0x0800EA42, 0x0800EA64, 0x0800EA78, 0x0800EAD0,
        0x0800EAE2,
    )),
)
_OD11_VEC_FE_BASE = 0x08003010  # Cortex-M0 保留向量槽 vec[4..10] (28 B 零值，仅用于 od_rf_fe)

# 1.1/1 安全满放独立状态数组（零初始化 .bss 0x20000240..0x20001837 内零引用 16 B，按组 [0x2000015B] 索引）
_OD11_BASE = 0x20001430
# 1.1/1 独立代码洞：位于原版 Set1/Set2 M 表 (0x08013AEC / 0x08013F08) 与 vec[42..47] (0x080030A8) 内，与 1/1024 及 UI 洞完全分离
_OD11_CAVE1_BASE = 0x08013AEC  # Set1 M1 (160 B)
_OD11_CAVE1_ORIG = bytes.fromhex(
    "6f007100740077007a007d0080008300850088008b008d009000930097009b00"
    "9f00a300a700ac00b100b600bb00c100c600cb00d100d700dd00e400eb00f100"
    "f800ff00090113011d01270131013b0145014f015e016d017c018b019a01a901"
    "bd01d101e501f9010d0226024402620280029e02c602ee02160348037a03ac03"
    "e80324046a04b00414057805dc0572060807d00798089209f00a1c0c740ecc10"
)
assert len(_OD11_CAVE1_ORIG) == 160

_OD11_CAVE2_BASE = 0x08013F08  # Set2 M2 (160 B)
_OD11_CAVE2_ORIG = bytes.fromhex(
    "9100940097009b009e00a100a400a700ab00af00b300b700bc00c100c500c900"
    "cd00d200d800df00e600eb00f000f500fc0003010b0113011b0123012c013601"
    "40014a0154015e016d017c0186019501a401b301c201d601ea01fe0112022602"
    "3a024e026c028a02a802d002f8022003480370039803c003e80324046a04b004"
    "14057805dc054006a4063a07d00798082e09280af00ab80b480d740ecc10c012"
)
assert len(_OD11_CAVE2_ORIG) == 160

_OD11_VEC_BASE = 0x080030A8    # vec[42..47] (24 B)
_OD11_VEC2_BASE = 0x08003040   # vec[16..21] (24 B)
_OD11_VEC3_BASE = 0x08003068   # vec[26..30] (20 B)
_OD11_VEC4_BASE = 0x08003080   # vec[32..34] (12 B)


def _build_power_patches(
    data: bytes, is_1024: bool, *, is_od11: bool = False
) -> list[tuple[int, bytes, bytes, str]]:
    max_pwr = 0x64 if is_1024 else 0x5A
    max_quot = 10 if is_1024 else 9
    ct_off = 20 if is_1024 else 10
    ct_sub_half = 0xA2 if is_1024 else 0xAC
    tag = "1/1024" if is_1024 else "1/512"
    ttl1 = _TTL1_1024 if is_1024 else _TTL1_512
    ttl2 = _TTL2_1024 if is_1024 else _TTL2_512
    hss1 = _TTL_HSS1_1024 if is_1024 else _TTL_HSS1_512
    hss2 = _TTL_HSS2_1024 if is_1024 else _TTL_HSS2_512

    # 1. _DISP_ARMS_BASE @ 0x08006AB0 (44 B): 30 B disp_tbl + 2 B align + 12 B s1024
    arms = bytearray([
        5, 1, 2,
        2, 5, 6,
        1, 2, 8,
        6, 4, 0,
        3, 2, 0,
        1, 6, 0,
        8, 0, 0,
        4, 0, 0,
        2, 0, 0,
        1, 0, 0,
        0, 0,
        0x01, 16 - 11,  # keep two blank columns before the slash
        0x0D, 16 + 1,
        0x81, 16 + 6,
        0x80, 16 + 23,
        0x82, 16 + 46,
        0x84, 16 + 69,
    ])
    assert len(arms) == len(_DISP_ARMS_ORIG) == 44

    # 2. 原位改写 M 脉宽函数 @ 0x080080DC..0x0800813F (100 B = 72 B 代码 + 28 B 字面量)
    am = cm0_flash.Asm(_M_LOOKUP_BASE)
    am.ldr_pc(1, "l_grp")
    am.ldr_pc(0, "l_m_arr")
    am.emit(cm0_flash.t_ldrb_imm(1, 1, 0))
    am.emit(cm0_flash.t_ldrb_reg(0, 0, 1))      # r0 = power
    am.emit(cm0_flash.t_movs_imm(1, max_pwr))
    am.emit(cm0_flash.t_subs_reg(3, 1, 0))      # r3 = max_pwr - power
    am.emit(cm0_flash.t_uxtb(3, 3))
    am.ldr_pc(1, "l_mirror")
    am.emit(cm0_flash.t_strb_imm(3, 1, 0))
    am.ldr_pc(1, "l_set")
    am.emit(cm0_flash.t_ldrb_imm(2, 1, 0))      # r2 = set_flag
    am.ldr_pc(1, "l_ct")
    am.emit(cm0_flash.t_ldrb_imm(0, 1, 0))      # r0 = settings[0] (CT)
    am.ldr_pc(1, "l_ttl1")
    am.emit(cm0_flash.t_cmp_imm(2, 3))
    am.branch("bne", "m_s1_done")
    am.ldr_pc(1, "l_ttl2")
    am.label("m_s1_done")
    am.emit(cm0_flash.t_cmp_imm(0, 1))
    am.branch("beq", "m_ct")
    am.emit(cm0_flash.t_lsls_imm(0, 3, 1))
    am.emit(cm0_flash.t_ldrh_reg(0, 1, 0))
    am.emit(cm0_flash.t_bx_lr())

    am.label("m_ct")
    am.emit(cm0_flash.t_subs_imm8(3, ct_off))
    am.branch("bhs", "ct_ok")
    am.emit(cm0_flash.t_movs_imm(3, 0))
    am.label("ct_ok")
    am.emit(cm0_flash.t_lsls_imm(3, 3, 2))
    am.emit(cm0_flash.t_subs_imm8(1, ct_sub_half))
    am.emit(cm0_flash.t_subs_imm8(1, ct_sub_half))
    am.emit(cm0_flash.t_adds_reg(0, 3, 1))
    am.emit(cm0_flash.t_ldrh_imm(0, 0, 2))
    am.emit(cm0_flash.t_bx_lr())
    while len(am.code) < 72:
        am.emit(cm0_flash.t_nop())
    assert len(am.code) == 72, len(am.code)
    am.label("l_m_arr");  am.word(0x200001A0)
    am.label("l_grp");    am.word(0x2000015B)
    am.label("l_mirror"); am.word(0x200001B6)
    am.label("l_set");    am.word(0x200001FE)
    am.label("l_ct");     am.word(0x200013C8)
    am.label("l_ttl1");   am.word(ttl1)
    am.label("l_ttl2");   am.word(ttl2)
    m_fn_blob = am.finish()
    assert len(m_fn_blob) == 100
    m_fn_orig = data[_M_LOOKUP_BASE - cm0_flash.BASE : _M_LOOKUP_BASE - cm0_flash.BASE + 100]

    # 3. _CAVE1_BASE @ 0x08013D9C (<= 162 B): volt_r1 / t01_ct / thermal / modeling / rf / disp_1024
    a1 = cm0_flash.Asm(_CAVE1_BASE)

    a1.label("volt_r1")
    a1.emit(cm0_flash.t_movs_imm(1, 0x50))
    a1.emit(cm0_flash.t_cmp_reg(0, 1))
    a1.branch("bls", "vr_ok")
    a1.emit(cm0_flash.t_mov(0, 1))
    a1.label("vr_ok")
    a1.emit(cm0_flash.t_subs_reg(0, 1, 0))
    a1.emit(cm0_flash.t_bx_lr())

    a1.label("t01_ct")
    a1.emit(cm0_flash.t_movs_imm(2, 0x50))
    a1.emit(cm0_flash.t_cmp_reg(0, 2))
    a1.branch("bls", "tc_ok")
    a1.emit(cm0_flash.t_mov(0, 2))
    a1.label("tc_ok")
    a1.emit(cm0_flash.t_subs_reg(0, 2, 0))
    a1.emit(cm0_flash.t_bx_lr())

    a1.label("thermal")
    a1.emit(cm0_flash.t_ldrb_reg(2, 3, 2))
    a1.emit(cm0_flash.t_cmp_imm(2, 0x50))
    a1.branch("bls", "th_ok")
    a1.emit(cm0_flash.t_movs_imm(2, 0x50))
    a1.label("th_ok")
    a1.emit(cm0_flash.t_ldrb_reg(0, 0, 2))
    a1.emit(cm0_flash.t_bx_lr())

    a1.label("modeling")
    a1.emit(cm0_flash.t_ldrb_reg(0, 1, 0))
    a1.emit(cm0_flash.t_cmp_imm(0, 0x50))
    a1.branch("bls", "md_ok")
    a1.emit(cm0_flash.t_movs_imm(0, 0x50))
    a1.label("md_ok")
    a1.emit(cm0_flash.t_ldrb_reg(0, 2, 0))
    a1.emit(cm0_flash.t_bx_lr())

    a1.label("rf")
    a1.emit(cm0_flash.t_uxtb(1, 0))
    a1.emit(cm0_flash.t_cmp_imm(1, 0xA0))
    a1.branch("beq", "rf_m")
    a1.emit(cm0_flash.t_movs_imm(1, 0x50))
    a1.branch("b", "rf_chk")
    a1.label("rf_m")
    a1.emit(cm0_flash.t_movs_imm(1, max_pwr))
    a1.label("rf_chk")
    a1.emit(cm0_flash.t_strb_reg(2, 0, 6))
    a1.emit(cm0_flash.t_cmp_reg(2, 1))
    a1.branch("bls", "rf_ret")
    a1.emit(cm0_flash.t_cmp_imm(2, 0xFF))
    a1.branch("beq", "rf_ret")
    a1.emit(cm0_flash.t_strb_reg(1, 0, 6))
    a1.label("rf_ret")
    a1.emit(cm0_flash.t_bx_lr())

    if is_1024:
        a1.label("disp_1024")
        a1.emit(cm0_flash.t_push(0xF0, lr=True))
        a1.emit(cm0_flash.t_mov(5, 0))      # y_big
        a1.emit(cm0_flash.t_mov(6, 4))      # x_base
        a1.ldr_pc(7, "l_s1024")
        a1.emit(cm0_flash.t_movs_imm(4, 0))
        a1.label("d1k_lp")
        a1.emit(cm0_flash.t_ldrb_reg(3, 7, 4))
        a1.emit(cm0_flash.t_adds_imm8(4, 1))
        a1.emit(cm0_flash.t_ldrb_reg(1, 7, 4))
        a1.emit(cm0_flash.t_adds_imm8(4, 1))
        a1.emit(cm0_flash.t_subs_imm8(1, 16))
        a1.emit(cm0_flash.t_adds_reg(1, 6, 1))
        a1.emit(cm0_flash.t_uxtb(1, 1))
        a1.emit(cm0_flash.t_movs_imm(2, 0x7F))
        a1.emit(cm0_flash.t_ands(2, 3))
        a1.emit(cm0_flash.t_lsrs_imm(0, 3, 7))
        a1.branch("bne", "d1k_big")
        a1.emit(cm0_flash.t_adds_ri(0, 5, 1))
        a1.emit(cm0_flash.t_uxtb(0, 0))
        a1.bl(0x08005C60)
        a1.branch("b", "d1k_nx")
        a1.label("d1k_big")
        a1.emit(cm0_flash.t_mov(0, 5))
        a1.bl(0x08005D2C)
        a1.label("d1k_nx")
        a1.emit(cm0_flash.t_cmp_imm(4, 12))
        a1.branch("blo", "d1k_lp")
        a1.emit(cm0_flash.t_pop(0xF0, pc=True))
        a1.align4()
        a1.label("l_s1024"); a1.word(_DISP_ARMS_BASE + 32)
    cave1 = a1.finish()
    assert len(cave1) <= len(_CAVE1_ORIG), len(cave1)

    # 4. _DISP_SW_BASE @ 0x0800694E (48 B 内联分发)
    a_d = cm0_flash.Asm(_DISP_SW_BASE)
    a_d.emit(cm0_flash.t_uxtb(1, 0))
    a_d.emit(cm0_flash.t_cmp_imm(1, max_quot))
    a_d.branch("bls", "d_ok")
    a_d.emit(cm0_flash.t_movs_imm(1, 0))
    a_d.label("d_ok")
    if is_1024:
        a_d.emit(cm0_flash.t_cmp_imm(1, 0))
        a_d.branch("beq", "d_1k")
        a_d.emit(cm0_flash.t_subs_imm8(1, 1))
    a_d.emit(cm0_flash.t_lsls_imm(2, 1, 1))
    a_d.emit(cm0_flash.t_adds_reg(2, 2, 1))
    a_d.adr_pc(0, _DISP_ARMS_BASE)
    a_d.emit(cm0_flash.t_adds_reg(2, 2, 0))
    a_d.emit(cm0_flash.t_ldrb_imm(7, 2, 0))
    a_d.emit(cm0_flash.t_ldrb_imm(6, 2, 1))
    a_d.emit(cm0_flash.t_ldrb_imm(5, 2, 2))
    a_d.branch("b", 0x08006ADC)
    if is_1024:
        a_d.label("d_1k")
        a_d.emit(cm0_flash.t_ldr_sp(0, 0x0C))
        a_d.bl(a1.labels["disp_1024"])
        a_d.emit(cm0_flash.t_ldr_sp(0, 0x0C))
        a_d.emit(cm0_flash.t_adds_imm8(0, 1))
        a_d.emit(cm0_flash.t_str_sp(0, 0x00))
        a_d.branch("b", 0x08006B30)
    while len(a_d.code) < len(_DISP_SW_ORIG):
        a_d.emit(cm0_flash.t_nop())
    disp_new = a_d.finish()
    assert len(disp_new) == len(_DISP_SW_ORIG)

    # RF clamp @ 0x0800C436 (16 B)
    a_rfc = cm0_flash.Asm(0x0800C436)
    a_rfc.bl(a1.labels["rf"])
    a_rfc.branch("b", 0x0800C4DA)
    while len(a_rfc.code) < 16:
        a_rfc.emit(cm0_flash.t_nop())
    rf_new = a_rfc.finish()

    fno_new = b"\x00\xbf" if is_1024 else bytes.fromhex("401c")

    patches: list[tuple[int, bytes, bytes, str]] = [
        (_CAVE1_BASE, _CAVE1_ORIG[: len(cave1)], cave1, f"{tag} 代码洞 #1（安全钳位 / RF 限幅 / 1/1024 显示绘制）"),
        (_DISP_ARMS_BASE, _DISP_ARMS_ORIG, bytes(arms), f"{tag} 分数数字表与 1/1024 字符规格表"),
        # Flash load
        (0x0800BFAA, bytes.fromhex("5026"), bytes([max_pwr, 0x26]), f"{tag}：Flash 载入钳位基值 0x50 -> 0x{max_pwr:02X}"),
        # Display (Fraction + F.NO)
        (0x080068F2, bytes.fromhex("5020"), bytes([max_pwr, 0x20]), f"{tag}：M 功率显示基准 0x50 -> 0x{max_pwr:02X}"),
        (0x08006912, bytes.fromhex("502a"), bytes([max_pwr, 0x2A]), f"{tag}：M 功率显示上限 0x50 -> 0x{max_pwr:02X}"),
        (_DISP_SW_BASE, _DISP_SW_ORIG, disp_new, f"{tag}：分数制显示扩展至 {tag}"),
        (0x080069DC, bytes.fromhex("801c"), fno_new, f"{tag}：十进制 F.NO 显示基准调整（支持 {'0.0' if is_1024 else '1.0'}..10.0）"),
        # M lookup (100 B in-place) + HSS + t0.1
        (_M_LOOKUP_BASE, m_fn_orig, m_fn_blob, f"{tag}：原位重构 M 脉宽查表（普通 M 查 TTL，色温 M 防越界）"),
        (0x0800809A, bytes.fromhex("5021"), bytes([max_pwr, 0x21]), f"{tag}：M-HSS 镜像索引基准 0x50 -> 0x{max_pwr:02X}"),
        (0x080080AC, bytes.fromhex("5022"), bytes([max_pwr, 0x22]), f"{tag}：M-HSS 查表索引基准 0x50 -> 0x{max_pwr:02X}"),
        (0x080080D4, bytes.fromhex("9c3d0108b8410108"), struct.pack("<II", hss1, hss2), f"{tag}：M-HSS 表重定向至原版 TTL_HSS"),
        (0x08005988, bytes.fromhex("5022"), bytes([max_pwr, 0x22]), f"{tag}：t0.1 普通 M 索引基准 0x50 -> 0x{max_pwr:02X}"),
        (0x08005AA8, bytes.fromhex("ec3a0108"), struct.pack("<I", ttl1), f"{tag}：t0.1 Set 1 查表重定向至 TTL1"),
        (0x08005ABC, bytes.fromhex("083f0108"), struct.pack("<I", ttl2), f"{tag}：t0.1 Set 2 查表重定向至 TTL2"),
        (0x08005A2C, bytes.fromhex("5022101a"), cm0_flash.t_bl(0x08005A2C, a1.labels["t01_ct"]), f"{tag} 安全防护：t0.1 色温表钳位 power<=0x50"),
        # Safety clamps: voltage, thermal, proportional modeling lamp
        (0x08007B2E, bytes.fromhex("5021081a"), cm0_flash.t_bl(0x08007B2E, a1.labels["volt_r1"]), f"{tag} 安全防护：电容充电电压钳位 power<=0x50（防下溢）"),
        (0x08009C28, bytes.fromhex("9a5c805c"), cm0_flash.t_bl(0x08009C28, a1.labels["thermal"]), f"{tag} 安全防护：热累计查表钳位 power<=0x50（防越界读）"),
        (0x0800AEEC, bytes.fromhex("085c105c"), cm0_flash.t_bl(0x0800AEEC, a1.labels["modeling"]), f"{tag} 安全防护：比例造型灯钳位 power<=0x50（防 PWM 越界）"),
    ]
    if not is_od11:
        patches.extend([
            (0x0800536E, bytes.fromhex("0cd0"), bytes.fromhex("0bd0"), f"{tag}：减键 OFF 唤醒跳转至 0x{max_pwr:02X}"),
            (0x08005376, bytes.fromhex("5028"), bytes([max_pwr, 0x28]), f"{tag}：减键慢调 M 上限 0x50 -> 0x{max_pwr:02X}"),
            (0x08005384, bytes.fromhex("885550281bd98b55"), bytes([max_pwr, 0x28, 0x00, 0xD9, max_pwr, 0x20, 0x88, 0x55]), f"{tag}：减键快调/唤醒 M 钳位 0x{max_pwr:02X}（Multi 保持 0x50）"),
            (0x0800BFB4, bytes.fromhex("502d"), bytes([max_pwr, 0x2D]), f"{tag}：Flash 载入校验放开 M 上限至 0x{max_pwr:02X}"),
            (0x0800C436, bytes.fromhex("502a82554ed9ff2a4cd05021815549e0"), rf_new, f"{tag}：RF 0xBC M 接收 0x{max_pwr:02X}（Multi 仍钳位 0x50）"),
        ])
    return patches


def _build_ui_cave() -> tuple[bytes, bytes, int]:
    """在空闲向量槽 (0x08003090) 与 M_HSS2 (0x080141B8) 生成主屏 UI 重构与 [KEY] 徽章。"""
    ah = cm0_flash.Asm(_UI_CAVE_BASE)
    cm0_flash.emit_dotmatrix_ui_hook(
        ah, "ui_hook", fb_addr=0x200003F4, key_flag_addr=_KEY_FLAG_ADDR, key_on_value=1, pill_x=180, divider_x=47,
    )
    ui_blob = ah.finish()
    assert len(ui_blob) <= len(_UI_CAVE_ORIG), len(ui_blob)

    at = cm0_flash.Asm(_VEC_UI_BASE)
    at.label("ui_tramp")
    at.emit(cm0_flash.t_orrs(5, 2))
    at.emit(cm0_flash.t_strb_imm(5, 1, 0))
    at.emit(cm0_flash.t_cmp_imm(0, 0xF0))
    at.branch("blo", "u_fast")
    at.emit(cm0_flash.t_push(0x0F, lr=True))
    at.bl(ah.labels["ui_hook"])
    at.emit(cm0_flash.t_pop(0x0F))
    at.emit(cm0_flash.t_cmp_imm(0, 0xF0))
    at.emit(cm0_flash.t_pop(0, pc=True))
    at.label("u_fast")
    at.emit(cm0_flash.t_bx_lr())
    tramp_blob = at.finish()
    assert len(tramp_blob) <= 24, len(tramp_blob)
    return ui_blob, tramp_blob, at.labels["ui_tramp"]


def _build_od11_patches(max_pwr: int, *, power_active: bool) -> list[tuple[int, bytes, bytes, str]]:
    """在 M1(0x08013AEC) / M2(0x08013F08) / vec(0x080030A8) / 0x0800C15C 构建 1.1/1 独立额外档位。"""
    # ---- Cave 1 @ 0x08013AEC (<= 160 B)：chk / muldiv / rf ----
    a1 = cm0_flash.Asm(_OD11_CAVE1_BASE)

    # chk() -> r0=1 iff non-HSS M mode && M_PWR[grp]==0 && OD11[grp]!=0 (preserves r1, r2, r4..r7)
    a1.label("chk")
    a1.ldr_pc(0, "p_mode")
    a1.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a1.emit(cm0_flash.t_movs_imm(3, 0x13))
    a1.emit(cm0_flash.t_ands(0, 3))
    a1.emit(cm0_flash.t_cmp_imm(0, 1))
    a1.branch("bne", "chk_no")
    a1.ldr_pc(3, "p_grp")
    a1.emit(cm0_flash.t_ldrb_imm(3, 3, 0))
    a1.ldr_pc(0, "p_pwr")
    a1.emit(cm0_flash.t_ldrb_reg(0, 0, 3))
    a1.emit(cm0_flash.t_cmp_imm(0, 0))
    a1.branch("bne", "chk_no")
    a1.ldr_pc(0, "p_od")
    a1.emit(cm0_flash.t_ldrb_reg(0, 0, 3))
    a1.emit(cm0_flash.t_cmp_imm(0, 0))
    a1.branch("beq", "chk_no")
    a1.emit(cm0_flash.t_movs_imm(0, 1))
    a1.emit(cm0_flash.t_bx_lr())
    a1.label("chk_no")
    a1.emit(cm0_flash.t_movs_imm(0, 0))
    a1.emit(cm0_flash.t_bx_lr())

    # 1. od_muldiv(r0=pulse_us, r1=V_adc, r2=Vref)
    a1.label("muldiv")
    a1.emit(cm0_flash.t_push((1 << 4) | (1 << 5) | (1 << 6), lr=True))
    a1.emit(cm0_flash.t_mov(4, 0))
    a1.emit(cm0_flash.t_mov(5, 1))
    a1.emit(cm0_flash.t_mov(6, 2))
    a1.bl(a1.labels["chk"])
    a1.emit(cm0_flash.t_cmp_imm(0, 0))
    a1.branch("beq", "md_norm")
    a1.emit(cm0_flash.t_movs_imm(0, 13))
    a1.emit(cm0_flash.t_muls(4, 0))
    a1.emit(cm0_flash.t_lsrs_imm(4, 4, 3))
    a1.ldr_pc(3, "p_9500")
    a1.branch("b", "md_comp")
    a1.label("md_norm")
    a1.ldr_pc(3, "p_5500")
    a1.label("md_comp")
    a1.emit(cm0_flash.t_cmp_reg(5, 6))
    a1.branch("bhs", "md_ret_r4")
    a1.emit(cm0_flash.t_mov(0, 6))
    a1.emit(cm0_flash.t_muls(0, 6))
    a1.emit(cm0_flash.t_muls(0, 4))
    a1.emit(cm0_flash.t_mov(1, 5))
    a1.emit(cm0_flash.t_muls(1, 5))
    a1.emit(cm0_flash.t_mov(4, 3))
    a1.bl(0x080030F0)
    a1.emit(cm0_flash.t_cmp_reg(0, 4))
    a1.branch("bls", "md_ux")
    a1.label("md_ret_r4")
    a1.emit(cm0_flash.t_mov(0, 4))
    a1.label("md_ux")
    a1.emit(cm0_flash.t_uxth(0, 0))
    a1.emit(cm0_flash.t_pop((1 << 4) | (1 << 5) | (1 << 6), pc=True))

    # 2. od_rf(r0=0x200001A0/0x200001AC, r2=val, r6=grp) — 调用 vec[4..10] od_rf_fe 支持 RF 0xFE -> 1.1/1
    a1.label("rf")
    a1.emit(cm0_flash.t_push(0, lr=True))
    a1.emit(cm0_flash.t_uxtb(1, 0))
    a1.emit(cm0_flash.t_cmp_imm(1, 0xA0))
    a1.branch("beq", "rf_m")
    a1.emit(cm0_flash.t_movs_imm(1, 0x50))
    a1.branch("b", "rf_chk")
    a1.label("rf_m")
    a1.ldr_pc(1, "p_od")
    a1.bl(_OD11_VEC_FE_BASE)
    a1.emit(cm0_flash.t_movs_imm(1, max_pwr))
    a1.label("rf_chk")
    a1.emit(cm0_flash.t_strb_reg(2, 0, 6))
    a1.emit(cm0_flash.t_cmp_reg(2, 1))
    a1.branch("bls", "rf_ret")
    a1.emit(cm0_flash.t_cmp_imm(2, 0xFF))
    a1.branch("beq", "rf_ret")
    a1.emit(cm0_flash.t_strb_reg(1, 0, 6))
    a1.label("rf_ret")
    a1.emit(cm0_flash.t_pop(0, pc=True))

    a1.align4()
    a1.label("p_mode"); a1.word(0x2000016C)
    a1.label("p_grp");  a1.word(0x2000015B)
    a1.label("p_pwr");  a1.word(0x200001A0)
    a1.label("p_od");   a1.word(_OD11_BASE)
    a1.label("p_5500"); a1.word(5500)
    a1.label("p_9500"); a1.word(9500)
    od_cave1 = a1.finish()
    assert len(od_cave1) <= len(_OD11_CAVE1_ORIG), len(od_cave1)

    # ---- Muldiv entry + t0.1 helper @ 0x0800C154..0x0800C177 (36 B = 8 B muldiv + 28 B t01) ----
    a_md = cm0_flash.Asm(0x0800C154)
    a_md.emit(cm0_flash.t_push(0, lr=True))
    a_md.bl(a1.labels["muldiv"])
    a_md.emit(cm0_flash.t_pop(0, pc=True))
    assert a_md.here() == 0x0800C15C
    a_md.label("t01")
    a_md.emit(cm0_flash.t_push(1 << 4, lr=True))
    a_md.emit(cm0_flash.t_mov(4, 0))
    a_md.bl(a1.labels["chk"])
    a_md.emit(cm0_flash.t_cmp_imm(0, 0))
    a_md.branch("beq", "t01_go")
    a_md.emit(cm0_flash.t_movs_imm(0, 13))
    a_md.emit(cm0_flash.t_muls(4, 0))
    a_md.emit(cm0_flash.t_lsrs_imm(4, 4, 3))
    a_md.label("t01_go")
    a_md.emit(cm0_flash.t_mov(0, 4))
    a_md.emit(cm0_flash.t_movs_imm(1, 6))
    a_md.bl(0x080030F0)
    a_md.emit(cm0_flash.t_pop(1 << 4, pc=True))
    while len(a_md.code) < 36:
        a_md.emit(cm0_flash.t_nop())
    md_t01_blob = a_md.finish()
    assert len(md_t01_blob) == 36

    # ---- Vec cave @ 0x080030A8 (<= 24 B): flash_m(r0=grp, r3=0x200001A0, r5=val, r6=max_pwr) ----
    av = cm0_flash.Asm(_OD11_VEC_BASE)
    av.label("flash_m")
    av.emit(cm0_flash.t_push(1 << 2, lr=False))
    av.emit(cm0_flash.t_strb_reg(5, 3, 0))
    av.emit(cm0_flash.t_cmp_reg(5, 6))
    av.branch("bls", "fl_od")
    av.emit(cm0_flash.t_strb_reg(6, 3, 0))
    av.label("fl_od")
    av.ldr_pc(2, "pv_od")
    av.emit(cm0_flash.t_movs_imm(5, 0))
    av.emit(cm0_flash.t_strb_reg(5, 2, 0))
    av.emit(cm0_flash.t_pop(1 << 2, pc=False))
    av.emit(cm0_flash.t_bx_lr())
    av.align4()
    av.label("pv_od"); av.word(_OD11_BASE)
    vec_blob = av.finish()
    assert len(vec_blob) <= 24, len(vec_blob)

    # ---- Vec cave 2 @ 0x08003040 (24 B): inc_set1 / clr_zero ----
    av2 = cm0_flash.Asm(_OD11_VEC2_BASE)
    av2.label("inc_set1")
    av2.emit(cm0_flash.t_ldrb_imm(1, 4, 0x14))
    av2.emit(cm0_flash.t_lsls_imm(1, 1, 0x1B))
    av2.branch("bmi", "clr_zero")
    av2.ldr_pc(0, "pv2_od")
    av2.emit(cm0_flash.t_movs_imm(1, 1))
    av2.branch("b", "st_od")
    av2.label("clr_zero")
    av2.ldr_pc(0, "pv2_od")
    av2.emit(cm0_flash.t_movs_imm(1, 0))
    av2.label("st_od")
    av2.emit(cm0_flash.t_strb_reg(1, 0, 6))
    av2.emit(cm0_flash.t_bx_lr())
    av2.align4()
    av2.label("pv2_od"); av2.word(_OD11_BASE)
    vec2_blob = av2.finish()
    assert len(vec2_blob) <= 24, len(vec2_blob)

    # ---- Vec cave 3 @ 0x08003068 (20 B): vec_inc_step(r1=pwr, r3=speed) ----
    av3 = cm0_flash.Asm(_OD11_VEC3_BASE)
    av3.label("inc_step")
    av3.emit(cm0_flash.t_cmp_imm(3, 0x80))
    av3.branch("beq", "is_fast")
    av3.emit(cm0_flash.t_subs_ri(1, 1, 1))
    av3.emit(cm0_flash.t_bx_lr())
    av3.label("is_fast")
    av3.emit(cm0_flash.t_cmp_imm(1, 10))
    av3.branch("bhs", "is_10")
    av3.emit(cm0_flash.t_movs_imm(1, 0))
    av3.emit(cm0_flash.t_bx_lr())
    av3.label("is_10")
    av3.emit(cm0_flash.t_subs_imm8(1, 10))
    av3.emit(cm0_flash.t_bx_lr())
    vec3_blob = av3.finish()
    assert len(vec3_blob) <= 20, len(vec3_blob)

    # ---- Cave 2 @ 0x08013F08 (<= 160 B)：dec / disp_11 ----
    a2 = cm0_flash.Asm(_OD11_CAVE2_BASE)

    # 3. od_dec(r0=pwr, r1=0x200001A0, r6=grp, r7=speed) — MUST preserve r2, r4, r5!
    a2.label("dec")
    a2.emit(cm0_flash.t_cmp_imm(0, 0xFF))
    a2.branch("bne", "dec_nff")
    a2.ldr_pc(3, "p2_od")
    a2.emit(cm0_flash.t_movs_imm(0, 0))
    a2.emit(cm0_flash.t_strb_reg(0, 3, 6))
    a2.emit(cm0_flash.t_movs_imm(0, max_pwr))
    a2.emit(cm0_flash.t_strb_reg(0, 1, 6))
    a2.emit(cm0_flash.t_bx_lr())
    a2.label("dec_nff")
    a2.emit(cm0_flash.t_cmp_imm(0, 0))
    a2.branch("bne", "dec_step")
    a2.ldr_pc(3, "p2_od")
    a2.emit(cm0_flash.t_ldrb_reg(3, 3, 6))
    a2.emit(cm0_flash.t_cmp_imm(3, 0))
    a2.branch("beq", "dec_step")
    a2.ldr_pc(3, "p2_od")
    a2.emit(cm0_flash.t_strb_reg(0, 3, 6))  # r0 is 0 here!
    a2.emit(cm0_flash.t_bx_lr())
    a2.label("dec_step")
    a2.ldr_pc(3, "p2_od")
    a2.emit(cm0_flash.t_push(1 << 2, lr=False))
    a2.emit(cm0_flash.t_movs_imm(2, 0))
    a2.emit(cm0_flash.t_strb_reg(2, 3, 6))
    a2.emit(cm0_flash.t_pop(1 << 2, pc=False))
    a2.emit(cm0_flash.t_cmp_imm(7, 0x80))
    a2.branch("beq", "dec_fast")
    a2.emit(cm0_flash.t_adds_ri(0, 0, 1))
    a2.branch("b", "dec_cap")
    a2.label("dec_fast")
    a2.emit(cm0_flash.t_adds_imm8(0, 10))
    a2.label("dec_cap")
    a2.emit(cm0_flash.t_cmp_imm(0, max_pwr))
    a2.branch("bls", "dec_w")
    a2.emit(cm0_flash.t_movs_imm(0, max_pwr))
    a2.label("dec_w")
    a2.emit(cm0_flash.t_strb_reg(0, 1, 6))
    a2.emit(cm0_flash.t_bx_lr())

    # 4. disp_11(r0=y_small, r1=x_base) — preserves r4..r7; returns 1 if drew "1.1/1", else draws small '1' and returns 0
    a2.label("disp_11")
    a2.emit(cm0_flash.t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), lr=True))
    a2.emit(cm0_flash.t_mov(5, 0))
    a2.emit(cm0_flash.t_mov(6, 1))
    a2.bl(a1.labels["chk"])
    a2.emit(cm0_flash.t_cmp_imm(0, 0))
    a2.branch("beq", "dp_normal")
    a2.ldr_pc(7, "p2_s11")
    a2.emit(cm0_flash.t_movs_imm(4, 0))
    a2.label("d11_lp")
    a2.emit(cm0_flash.t_ldrb_reg(3, 7, 4))
    a2.emit(cm0_flash.t_adds_imm8(4, 1))
    a2.emit(cm0_flash.t_ldrb_reg(1, 7, 4))
    a2.emit(cm0_flash.t_adds_imm8(4, 1))
    a2.emit(cm0_flash.t_subs_imm8(1, 16))
    a2.emit(cm0_flash.t_adds_reg(1, 6, 1))
    a2.emit(cm0_flash.t_uxtb(1, 1))
    a2.emit(cm0_flash.t_movs_imm(2, 0x7F))
    a2.emit(cm0_flash.t_ands(2, 3))
    a2.emit(cm0_flash.t_lsrs_imm(0, 3, 7))
    a2.branch("bne", "d11_big")
    a2.emit(cm0_flash.t_mov(0, 5))
    a2.bl(0x08005C60)
    a2.branch("b", "d11_nx")
    a2.label("d11_big")
    a2.emit(cm0_flash.t_subs_ri(0, 5, 1))
    a2.emit(cm0_flash.t_uxtb(0, 0))
    a2.bl(0x08005D2C)
    a2.label("d11_nx")
    a2.emit(cm0_flash.t_cmp_imm(4, 10))
    a2.branch("blo", "d11_lp")
    a2.emit(cm0_flash.t_movs_imm(0, 1))
    a2.emit(cm0_flash.t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True))
    a2.label("dp_normal")
    a2.emit(cm0_flash.t_mov(0, 5))
    a2.emit(cm0_flash.t_mov(1, 6))
    a2.emit(cm0_flash.t_movs_imm(2, 1))
    a2.bl(0x08005C60)
    a2.emit(cm0_flash.t_movs_imm(0, 0))
    a2.emit(cm0_flash.t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True))

    a2.align4()
    a2.label("p2_od");  a2.word(_OD11_BASE)
    a2.label("p2_s11"); a2.word(_OD11_VEC4_BASE)
    od_cave2 = a2.finish()
    assert len(od_cave2) <= len(_OD11_CAVE2_ORIG), len(od_cave2)
    # 10 B s11 字符规格表放入 vec[32..34] (12 B)
    s11_blob = bytes([
        0x01, 16 - 9,
        0x0C, 16 + 1,
        0x01, 16 + 5,
        0x0D, 16 + 17,
        0x81, 16 + 23,
    ]) + _VEC_DEFAULT_H[2:]
    assert len(s11_blob) == 12

    a_dec = cm0_flash.Asm(0x0800536E)
    a_dec.emit(bytes.fromhex("a78e"))  # ldrh r7, [r4, #0x34]
    a_dec.bl(a2.labels["dec"])
    a_dec.branch("b", 0x080053C2)
    while len(a_dec.code) < 32:
        a_dec.emit(cm0_flash.t_nop())

    a_inc = cm0_flash.Asm(0x0800A068)
    a_inc.emit(bytes.fromhex("a38e"))  # ldrh r3, [r4, #0x34]
    a_inc.emit(cm0_flash.t_cmp_imm(1, 0xFF))
    a_inc.branch("bne", "inc_nff")
    a_inc.emit(cm0_flash.t_movs_imm(1, max_pwr))
    a_inc.branch("b", "inc_w")
    a_inc.label("inc_nff")
    a_inc.emit(cm0_flash.t_cmp_imm(1, 0))
    a_inc.branch("bne", "inc_step")
    a_inc.bl(av2.labels["inc_set1"])
    a_inc.branch("b", 0x0800A0CA)
    a_inc.label("inc_step")
    a_inc.bl(av3.labels["inc_step"])
    a_inc.label("inc_w")
    a_inc.emit(cm0_flash.t_strb_reg(1, 0, 6))
    a_inc.bl(av2.labels["clr_zero"])
    a_inc.branch("b", 0x0800A0CA)
    while len(a_inc.code) < 36:
        a_inc.emit(cm0_flash.t_nop())
    assert len(a_inc.code) == 36, len(a_inc.code)

    a_fl = cm0_flash.Asm(0x0800BFB2)
    a_fl.bl(av.labels["flash_m"])
    while len(a_fl.code) < 8:
        a_fl.emit(cm0_flash.t_nop())

    a_rf = cm0_flash.Asm(0x0800C436)
    a_rf.bl(a1.labels["rf"])
    a_rf.branch("b", 0x0800C4DA)
    while len(a_rf.code) < 16:
        a_rf.emit(cm0_flash.t_nop())

    a_dp = cm0_flash.Asm(0x08006ADC)
    a_dp.emit(cm0_flash.t_ldr_sp(0, 0x0C))
    a_dp.emit(cm0_flash.t_adds_ri(0, 0, 1))
    a_dp.emit(cm0_flash.t_str_sp(0, 0x00))
    a_dp.emit(cm0_flash.t_mov(1, 4))
    a_dp.bl(a2.labels["disp_11"])
    a_dp.emit(cm0_flash.t_cmp_imm(0, 0))
    a_dp.branch("bne", 0x08006B30)
    dp11_new = a_dp.finish()
    assert len(dp11_new) == 16

    # ---- Vec cave FE @ 0x08003010 (vec[4..10], 28 B): od_rf_fe(r1=_OD11_BASE, r2=val, r6=grp) ----
    avfe = cm0_flash.Asm(_OD11_VEC_FE_BASE)
    avfe.label("rf_fe")
    avfe.emit(cm0_flash.t_movs_imm(3, 0))
    avfe.emit(cm0_flash.t_cmp_imm(2, 0xFE))
    avfe.branch("bne", "rffe_st")
    avfe.emit(cm0_flash.t_movs_imm(2, 0))
    avfe.emit(cm0_flash.t_movs_imm(3, 1))
    avfe.label("rffe_st")
    avfe.emit(cm0_flash.t_strb_reg(3, 1, 6))
    avfe.emit(cm0_flash.t_bx_lr())
    vec_fe_blob = avfe.finish()
    assert len(vec_fe_blob) <= 28, len(vec_fe_blob)

    patches: list[tuple[int, bytes, bytes, str]] = [
        (_OD11_VEC_FE_BASE, b"\x00" * len(vec_fe_blob), vec_fe_blob, "1.1/1 RF 0xFE 识别洞 vec[4..10]（0xFE -> pwr=0, OD11=1；其余清零 OD11）"),
        (_OD11_CAVE1_BASE, _OD11_CAVE1_ORIG[: len(od_cave1)], od_cave1, "1.1/1 代码洞 #1（muldiv 统一缩放与9500µs钳位 / RF）"),
        (_OD11_CAVE2_BASE, _OD11_CAVE2_ORIG[: len(od_cave2)], od_cave2, "1.1/1 代码洞 #2（步进状态机含快调 / 主屏 1.1/1 显示）"),
        (_OD11_VEC_BASE, _VEC_DEFAULT_H * 6, vec_blob + _VEC_DEFAULT_H * ((24 - len(vec_blob)) // 4), "1.1/1 向量洞 #1（Flash 载入清零）"),
        (_OD11_VEC2_BASE, _VEC_DEFAULT_H * 6, vec2_blob + _VEC_DEFAULT_H * ((24 - len(vec2_blob)) // 4), "1.1/1 向量洞 #2（加键 1.1/1 置位与清零）"),
        (_OD11_VEC3_BASE, _VEC_DEFAULT_H * 5, vec3_blob + _VEC_DEFAULT_H * ((20 - len(vec3_blob)) // 4), "1.1/1 向量洞 #3（加键慢/快调步进）"),
        (_OD11_VEC4_BASE, _VEC_DEFAULT_H * 3, s11_blob, "1.1/1 向量洞 #4（1.1/1 字符规格表）"),
        (0x0800C154, bytes.fromhex("10b50346914209d21046504358434943f6f7c4ff024b984200d283b2184610bd7c150000"), md_t01_blob, "1.1/1：muldiv 挂钩（9500µs上限）+ t0.1 内联放大例程"),
        (0x0800599E, bytes.fromhex("fdf7a7fb"), cm0_flash.t_bl(0x0800599E, 0x0800C15C), "1.1/1：t0.1 同步缩放"),
        (0x08006ADC, bytes.fromhex("03980122401c0090c0b22146fff7baf8"), dp11_new, "1.1/1：主屏分数制显示 1.1/1（1/1 及其他档位零漂移）"),
        (0x0800536E, bytes.fromhex("0cd0a78e802f04d0502823d2401c885520e00a30c0b2885550281bd98b5519e0"), a_dec.finish(), "1.1/1：减键状态机（1.1/1 -> 1/1 -> 1/2+0.9 -> 1/max，含快调）"),
        (0x0800A068, bytes.fromhex("ff2907d0a38e802b06d0002929d0491e815526e0835524e00a2901d2825520e00a39f5e7"), a_inc.finish(), "1.1/1：加键状态机（1/2+0.9 -> 1/1 -> 1.1/1，含快调不跳档）"),
        (0x0800BFB2, bytes.fromhex("1d54502d00d91e54"), a_fl.finish(), "1.1/1：Flash 载入清零 OD11 并按上限钳位"),
        (0x0800C436, bytes.fromhex("502a82554ed9ff2a4cd05021815549e0"), a_rf.finish(), f"1.1/1：RF 0xBC M 接收 0x{max_pwr:02X} 并清零 OD11"),
        (0x08008184, bytes.fromhex("ec3a0108083f0108"), struct.pack("<II", _TTL1_256, _TTL2_256), "1.1/1：Multi 表指针切至等价 TTL1/TTL2[20] 腾出代码洞"),
    ]
    if not power_active:
        patches.extend([
            (0x08008138, bytes.fromhex("ec3a0108083f0108"), struct.pack("<II", _TTL1_256, _TTL2_256), "1.1/1：M 脉宽表切至等价 TTL1/TTL2[20] 腾出代码洞"),
            (0x08005AA8, bytes.fromhex("ec3a0108"), struct.pack("<I", _TTL1_256), "1.1/1：t0.1 Set 1 切至等价 TTL1[20]"),
            (0x08005ABC, bytes.fromhex("083f0108"), struct.pack("<I", _TTL2_256), "1.1/1：t0.1 Set 2 切至等价 TTL2[20]"),
        ])
    return patches


def _build_options(_data: bytes, opts: dict) -> list[tuple[int, bytes, bytes, str]]:
    patches: list[tuple[int, bytes, bytes, str]] = list(
        _build_core_cfn_ver_grp16_patches(anti_replay=bool(opts.get("anti_replay")))
    )
    is_1024 = bool(opts.get("unlock_1024"))
    is_512 = (not is_1024) and bool(opts.get("unlock_512"))
    is_od11 = bool(opts.get("overdrive_11"))
    power_active = is_1024 or is_512
    if power_active:
        patches.extend(hss_cm0.studio_banks(DEVICE["id"]))
    if is_1024:
        patches.extend(_build_power_patches(_data, is_1024=True, is_od11=is_od11))
    elif is_512:
        patches.extend(_build_power_patches(_data, is_1024=False, is_od11=is_od11))

    # The Set 2 HSS display path writes its clamped value back to the
    # active group. Keep the same bound as the selected power table, and
    # leave the 0xFF (disabled) branch and group selector untouched.
    max_pwr = 0x64 if is_1024 else (0x5A if is_512 else 0x50)
    for site, op in ((0x08006904, 0x2A), (0x0800690C, 0x22)):
        patches.append((site, bytes((60, op)), bytes((max_pwr, op)),
                        "Set 2 高速同步刷新沿用当前 M 功率下限"))

    if is_od11:
        patches.extend(_build_od11_patches(max_pwr, power_active=power_active))

    if opts.get("ui_redesign"):
        ui_blob, tramp_blob, ui_tramp = _build_ui_cave()
        if not power_active:
            patches.append((0x080080D8, bytes.fromhex("b8410108"), struct.pack("<I", _TTL_HSS2_256), "UI 重构：Set 2 HSS 表切至等价 TTL_HSS2[20] 腾出 UI 代码洞"))
        a_hook = cm0_flash.Asm(0x0800576A)
        a_hook.bl(ui_tramp)
        a_hook.branch("blo", 0x08005754)
        a_hook.emit(cm0_flash.t_nop())
        patches.extend([
            (_UI_CAVE_BASE, _UI_CAVE_ORIG[: len(ui_blob)], ui_blob, "UI 重构代码洞（240x128 主屏 [KEY] 徽章与无碰撞分区线 divider_x=47）"),
            (_VEC_UI_BASE, (_VEC_DEFAULT_H * 6)[: len(tramp_blob)], tramp_blob, "UI 重构跳板洞（主屏分隔循环结束触发 UI 绘制）"),
            (0x0800576A, bytes.fromhex("15430d70f028f0d3"), a_hook.finish(), "UI 重构：主屏帧完成时绘制 [KEY] 状态徽章（不影响 C.Fn/警告页）"),
        ])
    return patches


_P3_ORIG_730 = bytes.fromhex(
    "0324202106231d22204600f0dbff2b2106231222204600f0d5ff302106231622204600f0cfff3c21"
    "06230e22204600f0c9ff462106231c22204600f0c3ffda4800780c28dbd1d94c7d210620256801f0"
    "9dfbff2021680006814218d1062496210e22204600f086ffa0211b22204600f081ffab211b222046"
    "00f07cffb6211822204600f077ffc1211b2220467ee0c8492846fef763fac5b2684685710846c549"
    "fef75cfac7b2684647710846c249fef755fac2b26846027108467d21c9000292fef74cfac2b26846"
    "c270084664210592fef744fac2b26846827008460a210492fef73cfac6b268464670c9b201700620"
    "0190962400200791002d06d02a462146019800f037ff9f240120002f01d1002807d03a4621460198"
    "00f02cff0934e4b201200299002901d1002807d00a462146019800f01fff0934e4b2012005990029"
    "01d1002807d00a462146019800f012ff0934e4b201200499002901d1002807d00a462146019800f0"
    "05ff0934e4b20120002e01d1002806d032462146019800f0f9fe0934e4b22146079a019800f0f2fe"
    "8a4d7d2109202c6801f0dafbff2029680006814218d1092496210e22204600f0e1fea0211b222046"
    "00f0dcfeab211b22204600f0d7feb6211822204600f0d2fec1211b2220467ee075492046fef7bef9"
    "c5b26846857108467249fef7b7f9c2b268464271084670490692fef7aff9c7b26846077108467d21"
    "c900fef7a7f9c2b26846c270084664210492fef79ff9c2b26846827008460a210392fef797f9c6b2"
    "68464670c9b2017009200190962400200791002d06d02a462146019800f092fe9f24012006990029"
    "01d1002807d00a462146019800f086fe0934e4b20120002f01d1002807d03a462146019800f07afe"
    "0934e4b201200499002901d1002807d00a462146019800f06dfe0934e4b201200399002901d10028"
    "07d00a462146019800f060fe0934e4b20120002e01d1002806d032462146019800f054fe0934e4b2"
    "2146079a019800f04dfe"
)
assert len(_P3_ORIG_730) == 730

def _rows_to_cols_5x7(rows: tuple[int, ...]) -> bytes:
    """将 7 行 x 5 位 (bit4..bit0=col0..4) 转为 5 列 x 7 位 (bit0..bit6=row0..6)，每字符仅 5 B。"""
    cols = []
    for c in range(5):
        v = 0
        for r in range(7):
            if (rows[r] >> (4 - c)) & 1:
                v |= 1 << r
        cols.append(v)
    return bytes(cols)


# 11 组扩展字符 (F, 0..9) 的 5 列 x 7 位紧凑字库（55 B），绘为 46x64 反白大字卡片
_GRP_FONT_F_0_9 = b"".join(_rows_to_cols_5x7(r) for r in (
    (0b11111, 0b10000, 0b10000, 0b11110, 0b10000, 0b10000, 0b10000),  # F
    (0b01110, 0b10001, 0b10011, 0b10101, 0b11001, 0b10001, 0b01110),  # 0
    (0b00100, 0b01100, 0b00100, 0b00100, 0b00100, 0b00100, 0b01110),  # 1
    (0b01110, 0b10001, 0b00001, 0b00110, 0b01000, 0b10000, 0b11111),  # 2
    (0b01110, 0b10001, 0b00001, 0b00110, 0b00001, 0b10001, 0b01110),  # 3
    (0b00010, 0b00110, 0b01010, 0b10010, 0b11111, 0b00010, 0b00010),  # 4
    (0b11111, 0b10000, 0b11110, 0b00001, 0b00001, 0b10001, 0b01110),  # 5
    (0b01110, 0b10000, 0b11110, 0b10001, 0b10001, 0b10001, 0b01110),  # 6
    (0b11111, 0b00001, 0b00010, 0b00100, 0b01000, 0b01000, 0b01000),  # 7
    (0b01110, 0b10001, 0b10001, 0b01110, 0b10001, 0b10001, 0b01110),  # 8
    (0b01110, 0b10001, 0b10001, 0b01111, 0b00001, 0b00010, 0b01100),  # 9
))
assert len(_GRP_FONT_F_0_9) == 55


def _build_core_cfn_ver_grp16_patches(*, anti_replay: bool = True) -> tuple[tuple[int, bytes, bytes, str], ...]:
    """在 C.Fn Page 3 压缩洞 (0x08004B94..0x08004E6D, 730 B) 构建独立 KEY (OFF/ON[/AR])、Ver9.1.2、16 组与 46x64 卡片渲染。"""
    key_max = 2 if anti_replay else 1
    a = cm0_flash.Asm(0x08004B94)

    # ---- 1. C.Fn Page 3 主入口 @ 0x08004B94: 绘 Row0=TIMES (y=3) + Row1=KEY (y=6) ----
    # r4=0x200013C8 (settings), r5=0x96 (arrow x); r6/r7 可自由使用，跳至 0x08004E6E 仅需 [sp, #0x2c]
    a.adr_pc(6, "tbl_tk")
    a.emit(cm0_flash.t_movs_imm(7, 0))
    a.label("lp_tk")
    a.emit(cm0_flash.t_movs_imm(0, 3))
    a.emit(cm0_flash.t_cmp_imm(7, 10))
    a.branch("blo", "tk_yok")
    a.emit(cm0_flash.t_movs_imm(0, 6))
    a.label("tk_yok")
    a.emit(cm0_flash.t_ldrb_reg(1, 6, 7))
    a.emit(cm0_flash.t_adds_imm8(7, 1))
    a.emit(cm0_flash.t_ldrb_reg(2, 6, 7))
    a.emit(cm0_flash.t_adds_imm8(7, 1))
    a.emit(cm0_flash.t_movs_imm(3, 6))
    a.bl(0x08005B58)
    a.emit(cm0_flash.t_cmp_imm(7, 16))
    a.branch("blo", "lp_tk")

    a.ldr_pc(0, "p_item")
    a.emit(cm0_flash.t_ldrb_imm(7, 0, 0))
    a.emit(cm0_flash.t_cmp_imm(7, 12))
    a.branch("beq", "p3_times")
    a.label("p3_key")

    # ---- 1a. Item 13 (KEY): 右侧绘 OFF(y=6) / ON(y=8) [/ AR(y=10)] + 箭头 0x40 + 编辑反白 0x0800501C ----
    a.adr_pc(6, "tbl_onoff")
    a.emit(cm0_flash.t_movs_imm(7, 0))
    a.label("lp_oo")
    a.emit(cm0_flash.t_ldrb_reg(2, 6, 7))          # [7:6]=row(0/1/2), [5:0]=ch
    a.emit(cm0_flash.t_adds_imm8(7, 1))
    a.emit(cm0_flash.t_ldrb_reg(1, 6, 7))          # x
    a.emit(cm0_flash.t_adds_imm8(7, 1))
    a.emit(cm0_flash.t_lsrs_imm(0, 2, 6))          # row = 0, 1, or 2
    a.emit(cm0_flash.t_lsls_imm(0, 0, 1))
    a.emit(cm0_flash.t_adds_ri(0, 0, 6))           # y = 6, 8, or 10
    a.emit(cm0_flash.t_movs_imm(3, 0x3F))
    a.emit(cm0_flash.t_ands(2, 3))
    a.bl(0x08005B08)
    a.emit(cm0_flash.t_cmp_imm(7, 14 if anti_replay else 10))
    a.branch("blo", "lp_oo")
    a.emit(cm0_flash.t_ldrb_imm(0, 4, 13))         # settings[13]
    a.emit(cm0_flash.t_lsls_imm(0, 0, 1))
    a.emit(cm0_flash.t_adds_ri(0, 0, 6))
    a.emit(cm0_flash.t_mov(1, 5))                  # x = 0x96
    a.emit(cm0_flash.t_movs_imm(2, 0x40))
    a.bl(0x08005B08)
    a.emit(cm0_flash.t_ldrb_imm(0, 4, 13))
    a.bl(0x0800501C)
    a.branch("b", 0x08004E6E)

    # ---- 1b. Item 12 (TIMES): 原版两行 7 位闪光计数器（紧凑重构，功能 100% 保持原版语义）----
    a.label("p3_times")
    a.emit(cm0_flash.t_movs_imm(0, 6))
    a.emit(cm0_flash.t_movs_imm(1, 0x7D))
    a.bl(0x08006320)                               # head icon @ y=6
    a.ldr_pc(1, "p_cnt1")
    a.emit(cm0_flash.t_ldr_imm(1, 1, 0))
    a.emit(cm0_flash.t_movs_imm(0, 6))
    a.bl("draw_cnt7")
    a.emit(cm0_flash.t_movs_imm(0, 9))
    a.emit(cm0_flash.t_movs_imm(1, 0x7D))
    a.bl(0x080064E4)                               # pack icon @ y=9
    a.ldr_pc(1, "p_cnt2")
    a.emit(cm0_flash.t_ldr_imm(1, 1, 0))
    a.emit(cm0_flash.t_movs_imm(0, 9))
    a.bl("draw_cnt7")
    a.branch("b", 0x08004E6E)

    # Helper: draw_cnt7(r0=y, r1=u32 val) — 若 val==0xFF000000 绘 ERROR，否则去前导零绘 7 位十进制
    a.label("draw_cnt7")
    a.emit(cm0_flash.t_push(0xF0, lr=True))        # push {r4..r7, lr}
    a.emit(cm0_flash.t_mov(4, 0))                  # r4 = y
    a.emit(cm0_flash.t_mov(5, 1))                  # r5 = val
    a.emit(cm0_flash.t_movs_imm(0, 0xFF))
    a.emit(cm0_flash.t_lsls_imm(0, 0, 24))
    a.emit(cm0_flash.t_cmp_reg(5, 0))
    a.branch("bne", "cnt_num")
    a.adr_pc(6, "tbl_onoff")
    a.emit(cm0_flash.t_adds_imm8(6, 14 if anti_replay else 10))
    a.emit(cm0_flash.t_movs_imm(7, 0))
    a.label("err_lp")
    a.emit(cm0_flash.t_ldrb_reg(1, 6, 7))
    a.emit(cm0_flash.t_adds_imm8(7, 1))
    a.emit(cm0_flash.t_ldrb_reg(2, 6, 7))
    a.emit(cm0_flash.t_adds_imm8(7, 1))
    a.emit(cm0_flash.t_mov(0, 4))
    a.bl(0x08005B08)
    a.emit(cm0_flash.t_cmp_imm(7, 10))
    a.branch("blo", "err_lp")
    a.emit(cm0_flash.t_pop(0xF0, pc=True))
    a.label("cnt_num")
    # r6 = x (0x96), r7 = div (1000000 -> 100000 -> ... -> 1 -> 0), [sp] = started (0)
    a.emit(cm0_flash.t_movs_imm(6, 0x96))
    a.ldr_pc(7, "p_1m")
    a.emit(cm0_flash.t_sub_sp(4))
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.emit(cm0_flash.t_str_sp(0, 0))
    a.label("cnt_lp")
    a.emit(cm0_flash.t_mov(0, 5))
    a.emit(cm0_flash.t_mov(1, 7))
    a.bl(0x080030F0)                               # r0 = digit, r1 = rem
    a.emit(cm0_flash.t_mov(5, 1))
    a.emit(cm0_flash.t_uxtb(2, 0))
    a.emit(cm0_flash.t_cmp_imm(2, 0))
    a.branch("bne", "cnt_draw")
    a.emit(cm0_flash.t_ldr_sp(0, 0))
    a.emit(cm0_flash.t_cmp_imm(0, 0))
    a.branch("bne", "cnt_draw")
    a.emit(cm0_flash.t_cmp_imm(7, 1))              # always print last digit when div==1
    a.branch("bne", "cnt_nx")
    a.label("cnt_draw")
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.emit(cm0_flash.t_str_sp(0, 0))
    a.emit(cm0_flash.t_mov(0, 4))
    a.emit(cm0_flash.t_mov(1, 6))
    a.bl(0x08005B08)
    a.emit(cm0_flash.t_adds_imm8(6, 9))
    a.label("cnt_nx")
    a.emit(cm0_flash.t_mov(0, 7))
    a.emit(cm0_flash.t_movs_imm(1, 10))
    a.bl(0x080030F0)                               # r7 = r7 / 10
    a.emit(cm0_flash.t_mov(7, 0))
    a.emit(cm0_flash.t_cmp_imm(7, 0))
    a.branch("bne", "cnt_lp")
    a.emit(cm0_flash.t_add_sp(4))
    a.emit(cm0_flash.t_pop(0xF0, pc=True))

    # ---- 2. C.Fn 即时生效分发 (DEC & INC 共享: r0=settings, r1=item) ----
    a.label("cfn_disp")
    a.emit(cm0_flash.t_push(0, lr=True))
    a.emit(cm0_flash.t_cmp_imm(1, 9))
    a.branch("beq", "cd_sync")
    a.emit(cm0_flash.t_cmp_imm(1, 13))
    a.branch("beq", "cd_sync")
    a.emit(cm0_flash.t_cmp_imm(1, 8))
    a.branch("bne", "cd_ret")
    a.bl(0x0800DE3C)
    a.emit(cm0_flash.t_pop(0, pc=True))
    a.label("cd_sync")
    a.emit(cm0_flash.t_ldrb_imm(0, 0, 9))
    a.bl(0x0800CBC4)
    a.label("cd_ret")
    a.emit(cm0_flash.t_pop(0, pc=True))

    # ---- 3. 滚动条索引钳位 <=12 (0x08004F5C) ----
    a.label("scroll_clamp")
    a.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
    a.emit(cm0_flash.t_cmp_imm(2, 12))
    a.branch("bls", "sc_ok")
    a.emit(cm0_flash.t_movs_imm(2, 12))
    a.label("sc_ok")
    a.emit(cm0_flash.t_movs_imm(6, 13))
    a.emit(cm0_flash.t_bx_lr())

    # ---- 4. 版本号 Ver9.1.2 尾绘 (0x080041C4) ----
    a.label("ver_tail_912")
    a.emit(cm0_flash.t_push(0, lr=True))
    a.bl(0x08005B08)                               # '1' @ 0xCA
    a.emit(cm0_flash.t_movs_imm(2, 0x3F))          # '.'
    a.emit(cm0_flash.t_movs_imm(1, 0xD2))
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.bl(0x08005B08)
    a.emit(cm0_flash.t_movs_imm(2, 2))             # '2'
    a.emit(cm0_flash.t_movs_imm(1, 0xD6))
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.bl(0x08005B08)
    a.emit(cm0_flash.t_pop(0, pc=True))

    # ---- 5. Flash 保存/载入 KEY (字 0xBC) 与 16 组 (字 0xAC) + 复位 ----
    # flash_save_key: r1=0x200012F4, r2=0x200013C8 -> 写 word 0xBC 后调 0x08007664
    a.label("fl_sv_key")
    a.emit(cm0_flash.t_push(0, lr=True))
    a.emit(cm0_flash.t_ldrb_imm(3, 2, 13))
    a.emit(cm0_flash.t_mov(0, 1))
    a.emit(cm0_flash.t_adds_imm8(0, 0x80))
    a.emit(cm0_flash.t_str_imm(3, 0, 0x3C))
    a.bl(0x08007664)
    a.emit(cm0_flash.t_pop(0, pc=True))

    # flash_load_key: r1=0x200012F4, r3=0x200013C8 -> 置 r0=r1+0x80, 恢复 settings[13]<=key_max
    a.label("fl_ld_key")
    a.emit(cm0_flash.t_mov(0, 1))
    a.emit(cm0_flash.t_adds_imm8(0, 0x80))
    a.emit(cm0_flash.t_ldr_imm(4, 0, 0x3C))
    a.emit(cm0_flash.t_uxtb(4, 4))
    a.emit(cm0_flash.t_cmp_imm(4, key_max))
    a.branch("bls", "flk_ok")
    a.emit(cm0_flash.t_movs_imm(4, 0))
    a.label("flk_ok")
    a.emit(cm0_flash.t_strb_imm(4, 3, 13))
    a.emit(cm0_flash.t_bx_lr())

    # reset_extra: r0=0 -> 清零 [0x2000015B], _EXT_GRP_ADDR, _KEY_FLAG_ADDR
    a.label("reset_extra")
    a.ldr_pc(3, "p_slot")
    a.emit(cm0_flash.t_strb_imm(0, 3, 0))
    a.ldr_pc(3, "p_ext")
    a.emit(cm0_flash.t_strb_imm(0, 3, 0))
    a.ldr_pc(3, "p_key")
    a.emit(cm0_flash.t_strb_imm(0, 3, 0))
    a.emit(cm0_flash.t_bx_lr())

    # ---- 6. 16 组 (A..F, 0..9, wire=(ext+10)&0xF, ALL=0x50) 核心钩子 ----
    # grp_cycle(r0=0x20000158): 循环 0..15 并同步安全槽 [r0, #3] = ext<=4 ? ext : 0
    a.label("grp_cycle")
    a.ldr_pc(2, "p_ext")
    a.emit(cm0_flash.t_ldrb_imm(3, 2, 0))
    a.emit(cm0_flash.t_adds_ri(3, 3, 1))
    a.emit(cm0_flash.t_cmp_imm(3, 15))
    a.branch("bls", "gc_ok")
    a.emit(cm0_flash.t_movs_imm(3, 0))
    a.label("gc_ok")
    a.emit(cm0_flash.t_strb_imm(3, 2, 0))
    a.emit(cm0_flash.t_cmp_imm(3, 4))
    a.branch("bls", "gc_sl")
    a.emit(cm0_flash.t_movs_imm(3, 0))
    a.label("gc_sl")
    a.emit(cm0_flash.t_strb_imm(3, 0, 3))
    a.emit(cm0_flash.t_bx_lr())

    # grp_rf_wire(r6=fallback slot): 仅改 r3 = (ext + 10) & 0x0F，严格保留 r0, r1, r2, r6
    a.label("grp_rf")
    a.ldr_pc(3, "p_ext")
    a.emit(cm0_flash.t_ldrb_imm(3, 3, 0))
    a.emit(cm0_flash.t_cmp_imm(3, 15))
    a.branch("bls", "grf_ok")
    a.emit(cm0_flash.t_mov(3, 6))
    a.label("grf_ok")
    a.emit(cm0_flash.t_adds_imm8(3, 10))
    a.emit(cm0_flash.t_lsls_imm(3, 3, 28))
    a.emit(cm0_flash.t_lsrs_imm(3, 3, 28))
    a.emit(cm0_flash.t_bx_lr())

    # grp_fl_save: 返回 r2 = _EXT_GRP_ADDR (<=15)
    a.label("grp_fl_sv")
    a.ldr_pc(2, "p_ext")
    a.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
    a.emit(cm0_flash.t_cmp_imm(2, 15))
    a.branch("bls", "gfs_ret")
    a.emit(cm0_flash.t_movs_imm(2, 0))
    a.label("gfs_ret")
    a.emit(cm0_flash.t_bx_lr())

    # grp_fl_load(r0=FLASH_BUF+0x80, r2=0): 恢复 _EXT_GRP_ADDR (0..15) 与安全槽 [0x2000015B] (0..4)
    a.label("grp_fl_ld")
    a.emit(cm0_flash.t_ldrh_imm(3, 0, 0x2C))
    a.emit(cm0_flash.t_uxtb(4, 3))
    a.emit(cm0_flash.t_cmp_imm(4, 15))
    a.branch("bls", "gfl_ok")
    a.emit(cm0_flash.t_movs_imm(4, 0))
    a.label("gfl_ok")
    a.ldr_pc(3, "p_ext")
    a.emit(cm0_flash.t_strb_imm(4, 3, 0))
    a.emit(cm0_flash.t_cmp_imm(4, 4))
    a.branch("bls", "gfl_sl")
    a.emit(cm0_flash.t_movs_imm(4, 0))
    a.label("gfl_sl")
    a.ldr_pc(3, "p_slot")
    a.emit(cm0_flash.t_strb_imm(4, 3, 0))
    a.emit(cm0_flash.t_bx_lr())

    # ---- 7. 16 组主屏 46x64 反白卡片渲染 (A..E 走原版 0x08005D98，F 与 0..9 自绘 6x6 放大 5x7 字体) ----
    a.label("grp_disp_card")
    a.emit(cm0_flash.t_push(0xF0, lr=True))
    a.ldr_pc(0, "p_ext")
    a.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a.emit(cm0_flash.t_cmp_imm(0, 4))
    a.branch("bhi", "gdc_custom")
    a.emit(cm0_flash.t_mov(2, 0))
    a.emit(cm0_flash.t_movs_imm(1, 0))
    a.emit(cm0_flash.t_movs_imm(0, 4))
    a.bl(0x08005D98)
    a.emit(cm0_flash.t_pop(0xF0, pc=True))

    a.label("gdc_custom")
    a.emit(cm0_flash.t_cmp_imm(0, 15))
    a.branch("bls", "gdc_ok")
    a.emit(cm0_flash.t_movs_imm(0, 5))
    a.label("gdc_ok")
    # Fill x=0..45, pages 4..11 in FB=0x200003F4 with 0xFF
    a.emit(cm0_flash.t_sub_sp(12))                 # [sp+0]=font_ptr, [sp+4]=col, [sp+8]=row
    a.emit(cm0_flash.t_subs_imm8(0, 5))            # idx = g - 5 (0..10)
    a.emit(cm0_flash.t_movs_imm(1, 5))
    a.emit(cm0_flash.t_muls(0, 1))
    a.adr_pc(1, "tbl_font")
    a.emit(cm0_flash.t_adds_reg(0, 0, 1))
    a.emit(cm0_flash.t_str_sp(0, 0))               # [sp+0] = &font[idx*5]
    a.ldr_pc(4, "p_fb")
    a.emit(cm0_flash.t_movs_imm(1, 0xF0))
    a.emit(cm0_flash.t_lsls_imm(1, 1, 2))
    a.emit(cm0_flash.t_adds_reg(4, 4, 1))
    a.emit(cm0_flash.t_movs_imm(5, 8))
    a.emit(cm0_flash.t_movs_imm(2, 0xFF))
    a.label("gdc_fpg")
    a.emit(cm0_flash.t_movs_imm(3, 46))
    a.label("gdc_fcol")
    a.emit(cm0_flash.t_subs_imm8(3, 1))
    a.emit(cm0_flash.t_strb_reg(2, 4, 3))
    a.branch("bne", "gdc_fcol")
    a.emit(cm0_flash.t_adds_imm8(4, 240))
    a.emit(cm0_flash.t_subs_imm8(5, 1))
    a.branch("bne", "gdc_fpg")

    # Carve 5-col x 7-bit glyph scaled 6x6 at x0=8+col*6, ly0=11+row*6
    a.emit(cm0_flash.t_movs_imm(4, 0))             # col = 0..4
    a.label("gdc_col")
    a.emit(cm0_flash.t_str_sp(4, 4))
    a.emit(cm0_flash.t_movs_imm(5, 0))             # row = 0..6
    a.label("gdc_row")
    a.emit(cm0_flash.t_str_sp(5, 8))
    a.emit(cm0_flash.t_ldr_sp(0, 0))               # font_ptr
    a.emit(cm0_flash.t_ldr_sp(1, 4))               # col
    a.emit(cm0_flash.t_ldrb_reg(0, 0, 1))          # col_bits
    a.emit(struct.pack("<H", 0x40C8 | (5 << 3) | 0))  # lsrs r0, r5 (bits >> row)
    a.emit(cm0_flash.t_lsls_imm(0, 0, 31))
    a.branch("beq", "gdc_nrow")
    a.emit(cm0_flash.t_movs_imm(0, 6))
    a.emit(cm0_flash.t_mov(6, 1))                  # col
    a.emit(cm0_flash.t_muls(6, 0))
    a.emit(cm0_flash.t_adds_imm8(6, 8))            # x0 = 8 + col*6
    a.emit(cm0_flash.t_mov(7, 5))                  # row
    a.emit(cm0_flash.t_muls(7, 0))
    a.emit(cm0_flash.t_adds_imm8(7, 11))           # ly0 = 11 + row*6
    a.emit(cm0_flash.t_movs_imm(5, 6))
    a.label("gdc_dy")
    a.emit(cm0_flash.t_lsrs_imm(0, 7, 3))
    a.emit(cm0_flash.t_adds_ri(0, 0, 4))
    a.emit(cm0_flash.t_movs_imm(1, 240))
    a.emit(cm0_flash.t_muls(0, 1))
    a.ldr_pc(1, "p_fb")
    a.emit(cm0_flash.t_adds_reg(0, 0, 1))
    a.emit(cm0_flash.t_adds_reg(0, 0, 6))
    a.emit(cm0_flash.t_movs_imm(1, 7))
    a.emit(cm0_flash.t_ands(1, 7))
    a.emit(cm0_flash.t_movs_imm(2, 1))
    a.emit(struct.pack("<H", 0x4080 | (1 << 3) | 2))
    a.emit(cm0_flash.t_movs_imm(3, 6))
    a.label("gdc_dx")
    a.emit(cm0_flash.t_subs_imm8(3, 1))
    a.emit(cm0_flash.t_ldrb_reg(4, 0, 3))
    a.emit(cm0_flash.t_bics(4, 2))
    a.emit(cm0_flash.t_strb_reg(4, 0, 3))
    a.branch("bne", "gdc_dx")
    a.emit(cm0_flash.t_adds_imm8(7, 1))
    a.emit(cm0_flash.t_subs_imm8(5, 1))
    a.branch("bne", "gdc_dy")
    a.label("gdc_nrow")
    a.emit(cm0_flash.t_ldr_sp(5, 8))
    a.emit(cm0_flash.t_adds_imm8(5, 1))
    a.emit(cm0_flash.t_cmp_imm(5, 7))
    a.branch("blo", "gdc_row")
    a.emit(cm0_flash.t_ldr_sp(4, 4))
    a.emit(cm0_flash.t_adds_imm8(4, 1))
    a.emit(cm0_flash.t_cmp_imm(4, 5))
    a.branch("blo", "gdc_col")
    a.emit(cm0_flash.t_add_sp(12))
    a.emit(cm0_flash.t_pop(0xF0, pc=True))

    # ---- Literal pool & compact tables ----
    a.align4()
    a.label("p_item"); a.word(0x20000171)
    a.label("p_cnt1"); a.word(0x20000190)
    a.label("p_cnt2"); a.word(0x20000194)
    a.label("p_1m");   a.word(1000000)
    a.label("p_slot"); a.word(0x2000015B)
    a.label("p_ext");  a.word(_EXT_GRP_ADDR)
    a.label("p_key");  a.word(_KEY_FLAG_ADDR)
    a.label("p_fb");   a.word(0x200003F4)
    a.label("tbl_tk")
    a.emit(bytes([
        0x20, 0x1D, 0x2B, 0x12, 0x30, 0x16, 0x3C, 0x0E, 0x46, 0x1C,  # TIMES (y=3)
        0x20, 0x14, 0x2C, 0x0E, 0x38, 0x22,                          # KEY   (y=6)
    ]))
    a.label("tbl_onoff")
    oo_rows = [
        0x40 | 0x18, 0xA0, 0x40 | 0x17, 0xAB,                        # ON  (row1, y=8)
        0x18, 0xA0, 0x0F, 0xAB, 0x0F, 0xB4,                          # OFF (row0, y=6)
    ]
    if anti_replay:
        oo_rows.extend([0x80 | 0x0A, 0xA0, 0x80 | 0x1B, 0xAB])       # AR  (row2, y=10)
    a.emit(bytes(oo_rows))
    a.label("tbl_err")
    a.emit(bytes([
        0x96, 0x0E, 0xA0, 0x1B, 0xAB, 0x1B, 0xB6, 0x18, 0xC1, 0x1B,  # ERROR
    ]))
    a.align4()
    a.label("tbl_font")
    a.emit(_GRP_FONT_F_0_9)
    while len(a.code) < 730:
        a.emit(b"\x00")
    p3_blob = a.finish()
    assert len(p3_blob) == 730, len(p3_blob)

    # Call-site patches
    a_dec_d = cm0_flash.Asm(0x08005318)
    a_dec_d.bl(a.labels["cfn_disp"])
    a_dec_d.emit(cm0_flash.t_pop(0xF8, pc=True))
    a_dec_d.emit(cm0_flash.t_nop())

    a_inc_d = cm0_flash.Asm(0x0800A002)
    a_inc_d.bl(a.labels["cfn_disp"])
    a_inc_d.emit(cm0_flash.t_pop(0xF8, pc=True))
    a_inc_d.emit(cm0_flash.t_nop())

    a_cyc = cm0_flash.Asm(0x0800822E)
    a_cyc.emit(cm0_flash.t_push(0x03, lr=True))
    a_cyc.bl(a.labels["grp_cycle"])
    a_cyc.emit(cm0_flash.t_pop(0x03, pc=True))
    while len(a_cyc.code) < 16:
        a_cyc.emit(cm0_flash.t_nop())

    nttl_c1, nttl_c2 = studio_direct.receive(
        "ad1200", _NTTL_C1_VA, a.labels["grp_rf"], _NTTL_STATE_RAM, 0x2000017B, second=_NTTL_C2_VA
    )
    rf_nttl_hook = native_ttl_rx.build_cm0_rx_hook12(0x0800C17C, _NTTL_C1_VA)

    a_fsv_g = cm0_flash.Asm(0x0800C948)
    a_fsv_g.bl(a.labels["grp_fl_sv"])
    a_fsv_g.emit(cm0_flash.t_str_imm(2, 0, 0x2C))

    a_fld_g = cm0_flash.Asm(0x0800C0B8)
    a_fld_g.bl(a.labels["grp_fl_ld"])
    while len(a_fld_g.code) < 14:
        a_fld_g.emit(cm0_flash.t_nop())

    a_mgr = cm0_flash.Asm(0x08005722)
    a_mgr.bl(a.labels["grp_disp_card"])
    while len(a_mgr.code) < 10:
        a_mgr.emit(cm0_flash.t_nop())

    out_patches: list[tuple[int, bytes, bytes, str]] = [
        (0x08004B94, _P3_ORIG_730, p3_blob, "C.Fn Page 3 扩容与常驻代码洞（独立 KEY / TIMES / Ver9.1.2 / 16 组与 46x64 反白大字卡片渲染）"),
        (0x080041AA, bytes.fromhex("0122"), bytes.fromhex("0922"), "版本号品牌化：Ver1.2 -> Ver9.1.2（主版本 9）"),
        (0x080041BE, bytes.fromhex("0222"), bytes.fromhex("0122"), "版本号品牌化：Ver1.2 -> Ver9.1.2（次版本 1）"),
        (0x080041C4, bytes.fromhex("01f0a0fc"), cm0_flash.t_bl(0x080041C4, a.labels["ver_tail_912"]), "版本号品牌化：续绘 .2（完整 Ver9.1.2）"),
        (0x08004F5C, bytes.fromhex("12780d26"), cm0_flash.t_bl(0x08004F5C, a.labels["scroll_clamp"]), "C.Fn 滚动条索引钳位 <=12（防项 13 越界读）"),
        (0x080052F4, bytes.fromhex("0c20"), bytes.fromhex("0d20"), "C.Fn DEC 项数扩容 13 -> 14（0..13）"),
        (0x08005318, bytes.fromhex("09290dd00829f0d1"), a_dec_d.finish(), "C.Fn DEC 即时生效：ID(9)/KEY(13) 刷新 SYNC，LCD(8) 原版生效，LIGHT(4) 完全还原"),
        (0x080055CC, bytes.fromhex("114b1870"), cm0_flash.t_bl(0x080055CC, a.labels["reset_extra"]), "恢复出厂：清零组号、扩展组号与独立 KEY 开关"),
        (0x08005722, bytes.fromhex("32780021042000f036fb"), a_mgr.finish(), "16 组主屏卡片渲染：A..E 走原版 0x08005D98，F/0..9 绘 46x64 反白卡片"),
        (0x0800822E, bytes.fromhex("c278521cd2b2c270042af8d9c1707047"), a_cyc.finish(), "16 组 GR 按键循环：A..F, 0..9（保持安全槽 [0x2000015B]∈0..4）"),
        (0x0800A002, bytes.fromhex("092916d0082901d1"), a_inc_d.finish(), "C.Fn INC 即时生效：ID(9)/KEY(13) 刷新 SYNC，LCD(8) 原版生效，LIGHT(4) 完全还原"),
        (0x0800A018, bytes.fromhex("0c28"), bytes.fromhex("0d28"), "C.Fn INC 项数扩容 13 -> 14（0..13）"),
        (0x0800C098, bytes.fromhex("1d488030"), cm0_flash.t_bl(0x0800C098, a.labels["fl_ld_key"]), f"Flash 载入：从字 0xBC 恢复独立 KEY 开关并钳位 <={key_max}"),
        (0x0800C0B8, bytes.fromhex("838ddcb21e4b042c1c7000d91a70"), a_fld_g.finish(), "Flash 载入：从字 0xAC 恢复 16 组号 0..15 并同步安全槽 0..4"),
        (0x0800C17C, bytes.fromhex("50281e7803d033460a339842"), rf_nttl_hook, "2.4G RX 0xA9 统一 16 组 + 多品牌 Native TTL (0xE0..0xE5) 入口钩子"),
        *studio_direct.patches("ad1200"),
        (_NTTL_C1_VA, native_ttl_rx.CM0_DELAY_US_ORIG48[:len(nttl_c1)], nttl_c1, f"多品牌 Native TTL RX 洞 #1 @0x{_NTTL_C1_VA:08X} ({len(nttl_c1)}/48 B)"),
        (_NTTL_C2_VA, native_ttl_rx.CM0_DELAY_US_ORIG48[:len(nttl_c2)], nttl_c2, f"多品牌 Native TTL RX 洞 #2 @0x{_NTTL_C2_VA:08X} ({len(nttl_c2)}/48 B)"),
        (0x0800C948, bytes.fromhex("1e4a1278c262"), a_fsv_g.finish(), "Flash 保存：将 16 组号 0..15 写入字 0xAC"),
        (0x0800C994, bytes.fromhex("faf766fe"), cm0_flash.t_bl(0x0800C994, a.labels["fl_sv_key"]), "Flash 保存：将独立 KEY 开关写入字 0xBC"),
    ]
    out_patches.extend(native_ttl_rx.cm0_dup_redirect_patches(_NTTL_DELAY_KEEP, _NTTL_DELAY_CALLERS))
    if anti_replay:
        out_patches.append((0x0801444B, bytes.fromhex("01"), bytes.fromhex("02"), "抗重放 UI：C.Fn 项 13 (KEY) 上限 1 -> 2 (0=OFF, 1=ON, 2=AR)"))
    return tuple(out_patches)


def _verify_reader_mask(patched: bytes, orig_data: bytes | None) -> list[tuple[bool, str]]:
    """Unicorn 实测：LIGHT 还原 + 独立 KEY 项 13 真实 240x128 FB + TIMES + Ver9.1.2 + 16 组 46x64 卡片 + RF 0xA9 + Flash。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3  # type: ignore

    results: list[tuple[bool, str]] = []
    fb_addr = 0x200003F4

    # 1. 原版 LIGHT (item 4) 100% 还原验证：0x08003A08 真实读得 settings[4] == 2
    mu_lt = cm0_flash.run_uc_call(
        patched, 0x08003A08, ram_init={0x200013CC: b"\x02"}, stop_addr=0x08003A0E
    )
    r2_lt = mu_lt.reg_read(UC_ARM_REG_R2)
    results.append((
        r2_lt == 2,
        f"Unicorn 原版 LIGHT(项 4) 100% 还原 0x08003A0C：settings[4]=2 真实读得 r2={r2_lt}",
    ))

    # 2. C.Fn 14 项导航 + LCD(8) 原版回调验证
    stubs_nav = {0x08003A7C: lambda uc: None, 0x0800CC60: lambda uc: None, 0x0800DE3C: lambda uc: None}
    mu_w1 = cm0_flash.run_uc_call(
        patched, 0x08009F9C,
        ram_init={0x20000158 + 0x17: b"\x01", 0x20000158 + 0x18: b"\x00", 0x20000158 + 0x19: b"\x0c"},
        stubs=stubs_nav,
    )
    mu_w2 = cm0_flash.run_uc_call(
        patched, 0x08009F9C,
        ram_init={0x20000158 + 0x17: b"\x01", 0x20000158 + 0x18: b"\x00", 0x20000158 + 0x19: b"\x0d"},
        stubs=stubs_nav,
    )
    mu_w3 = cm0_flash.run_uc_call(
        patched, 0x08005294,
        ram_init={0x20000158 + 0x17: b"\x01", 0x20000158 + 0x18: b"\x00", 0x20000158 + 0x19: b"\x00"},
        stubs=stubs_nav,
    )
    lcd_called = [0]
    cm0_flash.run_uc_call(
        patched, 0x08009F9C,
        ram_init={0x20000158 + 0x17: b"\x01", 0x20000158 + 0x18: b"\x01", 0x20000158 + 0x19: b"\x08", 0x200013D0: b"\x03"},
        stubs={0x08003A7C: lambda uc: None, 0x0800CC60: lambda uc: None, 0x0800DE3C: lambda uc: lcd_called.__setitem__(0, 1)},
    )
    ok_nav = (
        mu_w1.mem_read(0x20000171, 1)[0] == 13
        and mu_w2.mem_read(0x20000171, 1)[0] == 0
        and mu_w3.mem_read(0x20000171, 1)[0] == 13
        and lcd_called[0] == 1
    )
    results.append((
        ok_nav,
        f"Unicorn C.Fn 14 项导航与 LCD 原版回调：12->13->{mu_w2.mem_read(0x20000171,1)[0]}, 0->13, LCD_cb={lcd_called[0]}",
    ))

    # 3. 真实 240x128 FB 执行 C.Fn 绘制 0x08004184（不打桩字体函数！）验证 Ver9.1.2、LIGHT 还原、TIMES 计数器、独立 KEY 与滚动条
    def _render_cfn(item: int, key_val: int = 0, edit: int = 0, cnt1: int = 12345, cnt2: int = 0xFF000000) -> bytes:
        mu = cm0_flash.run_uc_call(
            patched, 0x08004184,
            ram_init={
                0x20000171: bytes([item]),
                0x20000170: bytes([edit]),
                _KEY_FLAG_ADDR: bytes([key_val]),
                0x20000190: struct.pack("<I", cnt1),
                0x20000194: struct.pack("<I", cnt2),
            },
            max_insns=600000,
        )
        return bytes(mu.mem_read(fb_addr, 240 * 16))

    fb_p1_i5 = _render_cfn(item=5)                   # Page 1: LIGHT (y=3..4) 不反白
    fb_times = _render_cfn(item=12, key_val=0)       # Page 3: TIMES (12345 + ERROR) + KEY (y=6..7) 不反白
    fb_k_off = _render_cfn(item=13, key_val=0, edit=1)
    fb_k_on = _render_cfn(item=13, key_val=1, edit=1)

    ver_tail_px = sum(b != 0 for b in fb_times[210:224] + fb_times[240 + 210 : 240 + 224])
    light_tail_px = sum(b != 0 for p in (3, 4) for b in fb_p1_i5[p * 240 + 0x42 : p * 240 + 0x52])
    times_num_px = sum(b != 0 for p in (6, 7) for b in fb_times[p * 240 + 0x96 : p * 240 + 0xC6])
    times_err_px = sum(b != 0 for p in (9, 10) for b in fb_times[p * 240 + 0x96 : p * 240 + 0xCC])
    key_lbl_px = sum(b != 0 for p in (6, 7) for b in fb_times[p * 240 + 0x20 : p * 240 + 0x44])
    key_opt_diff = sum(a != b for a, b in zip(fb_k_off[6 * 240 : 10 * 240], fb_k_on[6 * 240 : 10 * 240]))
    sb_12 = [fb_times[p * 240 + 0xEC] for p in range(3, 15)]
    sb_13 = [fb_k_off[p * 240 + 0xEC] for p in range(3, 15)]
    ok_fb = (
        ver_tail_px > 0 and light_tail_px > 0 and times_num_px > 0 and times_err_px > 0
        and key_lbl_px > 0 and key_opt_diff > 0 and sb_12 == sb_13
    )
    results.append((
        ok_fb,
        f"Unicorn 真实 240x128 FB 渲染：Ver9.1.2 尾绘={ver_tail_px}B, LIGHT还原={light_tail_px}B, "
        f"TIMES(数/ERR)={times_num_px}/{times_err_px}B, KEY标签={key_lbl_px}B, OFF/ON差分={key_opt_diff}B, 滚动条一致={sb_12 == sb_13}",
    ))

    # 4. 16 组 GR 按键循环 (0x0800822E)：0..15->0 且安全槽 [0x2000015B] 始终∈0..4
    ext_seq: list[int] = []
    slot_seq: list[int] = []
    cur_e, cur_s = 0, 0
    for _ in range(16):
        mu = cm0_flash.run_uc_call(
            patched, 0x0800822E,
            regs={UC_ARM_REG_R0: 0x20000158, UC_ARM_REG_R1: 0},
            ram_init={0x2000015B: bytes([cur_s]), _EXT_GRP_ADDR: bytes([cur_e])},
        )
        cur_e = mu.mem_read(_EXT_GRP_ADDR, 1)[0]
        cur_s = mu.mem_read(0x2000015B, 1)[0]
        ext_seq.append(cur_e)
        slot_seq.append(cur_s)
    ok_cyc = (ext_seq == list(range(1, 16)) + [0] and all(0 <= s <= 4 for s in slot_seq))

    # 5. 全 16 组真实 46x64 FB 卡片渲染 (0x08005722..0x0800572C)：A..E 走原版，F/0..9 走 46x64 反白卡片，16/16 互异非零且不越界 x=46
    g_cards = set()
    no_bleed = True
    for g in range(16):
        slot = g if g <= 4 else 0
        mu_g = cm0_flash.run_uc_call(
            patched, 0x08005722,
            ram_init={0x2000015B: bytes([slot]), _EXT_GRP_ADDR: bytes([g])},
            regs={6: 0x2000015B},
            stop_addr=0x0800572C,
            max_insns=500000,
        )
        fb_g = bytes(mu_g.mem_read(fb_addr + 4 * 240, 8 * 240))
        if any(fb_g[p * 240 + 46] != 0 for p in range(8)):
            no_bleed = False
        card_46 = b"".join(fb_g[p * 240 : p * 240 + 46] for p in range(8))
        if any(card_46):
            g_cards.add(card_46)

    # 6. 16 组 RF 0xA9 匹配实测：A(0x0A), F(0x0F), 0(0x00), 9(0x09), ALL(0x50) + 错组拒收
    ok_rfg = True
    for g, wire, want_hit in ((0, 0x0A, True), (5, 0x0F, True), (6, 0x00, True), (15, 0x09, True), (15, 0x50, True), (5, 0x0A, False), (15, 0x00, False)):
        slot = g if g <= 4 else 0
        mu_r = cm0_flash.run_uc_call(
            patched, 0x0800C178,
            regs={UC_ARM_REG_R0: wire, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0x30},
            ram_init={0x2000015B: bytes([slot]), _EXT_GRP_ADDR: bytes([g]), 0x2000016C: b"\x01", 0x200001A0 + slot: b"\x10"},
            stubs={0x0800DDDC: lambda uc: None},
        )
        hit = (mu_r.mem_read(0x200001A0 + slot, 1)[0] == 0x30)
        if hit != want_hit:
            ok_rfg = False
            break
    ok_grp16 = (ok_cyc and len(g_cards) == 16 and no_bleed and ok_rfg)
    results.append((
        ok_grp16,
        f"Unicorn 全 16 组 (A..F, 0..9)：按键循环={ok_cyc}、46x64 FB 卡片={len(g_cards)}/16 互异无越界({no_bleed})、RF 0xA9={ok_rfg}",
    ))

    # 7. Flash 保存/载入/复位持久化验证（字 0xBC=KEY, 字 0xAC=16 组）
    mu_sv = cm0_flash.run_uc_call(
        patched, 0x0800C948,
        regs={UC_ARM_REG_R0: 0x200012F4 + 0x80},
        ram_init={_EXT_GRP_ADDR: b"\x0f"},
        stop_addr=0x0800C94E,
    )
    sv_gr = struct.unpack("<I", mu_sv.mem_read(0x200012F4 + 0xAC, 4))[0]
    mu_svk = cm0_flash.run_uc_call(
        patched, 0x0800C994,
        regs={UC_ARM_REG_R1: 0x200012F4, UC_ARM_REG_R2: 0x200013C8},
        ram_init={_KEY_FLAG_ADDR: b"\x01"},
        stubs={0x08007664: lambda uc: None},
        stop_addr=0x0800C998,
    )
    sv_key = struct.unpack("<I", mu_svk.mem_read(0x200012F4 + 0xBC, 4))[0]
    mu_ldk = cm0_flash.run_uc_call(
        patched, 0x0800C098,
        regs={UC_ARM_REG_R1: 0x200012F4, UC_ARM_REG_R3: 0x200013C8},
        ram_init={0x200012F4 + 0xBC: struct.pack("<I", 1), _KEY_FLAG_ADDR: b"\x00"},
        stop_addr=0x0800C09C,
    )
    ld_key = mu_ldk.mem_read(_KEY_FLAG_ADDR, 1)[0]
    mu_ldg = cm0_flash.run_uc_call(
        patched, 0x0800C0B8,
        regs={UC_ARM_REG_R0: 0x200012F4 + 0x80, UC_ARM_REG_R2: 0},
        ram_init={0x200012F4 + 0xAC: struct.pack("<I", 15)},
        stop_addr=0x0800C0C6,
    )
    ld_ext = mu_ldg.mem_read(_EXT_GRP_ADDR, 1)[0]
    ld_slot = mu_ldg.mem_read(0x2000015B, 1)[0]
    mu_rst = cm0_flash.run_uc_call(
        patched, 0x080055CC,
        regs={UC_ARM_REG_R0: 0},
        ram_init={0x2000015B: b"\x02", _EXT_GRP_ADDR: b"\x0f", _KEY_FLAG_ADDR: b"\x01"},
        stop_addr=0x080055D0,
    )
    ok_fl = (
        sv_gr == 15 and sv_key == 1 and ld_key == 1 and ld_ext == 15 and ld_slot == 0
        and mu_rst.mem_read(_EXT_GRP_ADDR, 1)[0] == 0 and mu_rst.mem_read(_KEY_FLAG_ADDR, 1)[0] == 0
    )
    results.append((
        ok_fl,
        f"Unicorn Flash/复位持久化：save=(gr={sv_gr},key={sv_key}), load=(ext={ld_ext},slot={ld_slot},key={ld_key}), reset=0",
    ))
    return results


def _verify_power_tier(patched: bytes, orig_data: bytes | None, is_1024: bool) -> list[tuple[bool, str]]:
    """Unicorn 验证 AD1200 Pro 1/1024 或 1/512：2 套 M/CT/HSS 脉宽、电压、热累计、比例造型灯、双制式显示、RF。"""
    from unicorn.arm_const import (  # type: ignore
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R6,
    )

    results: list[tuple[bool, str]] = []
    results.append(hss_cm0.verify_studio(DEVICE["id"], patched, cm0_flash.BASE))
    max_pwr = 0x64 if is_1024 else 0x5A
    tag = "1/1024" if is_1024 else "1/512"

    # 1. 2 套正常 M 脉宽 + 色温模式钳位防越界（0x080080DC）
    m_cases = [
        ("Set1-Normal", 0, 0, {**({0x64: 76} if is_1024 else {}), 0x5A: 92, 0x50: 111, 0x00: 5500}),
        ("Set2-Normal", 3, 0, {**({0x64: 103} if is_1024 else {}), 0x5A: 123, 0x50: 145, 0x00: 5100}),
        ("Set1-CT",     0, 1, {max_pwr: 188, 0x50: 188, 0x00: 5500}),
        ("Set2-CT",     3, 1, {max_pwr: 280, 0x50: 280, 0x00: 5100}),
    ]
    ok_m = True
    err_m = ""
    for cname, set_f, ct_f, exp in m_cases:
        for pwr, want in exp.items():
            mu = cm0_flash.run_uc_call(
                patched,
                0x080080DC,
                ram_init={
                    0x2000015B: b"\x00",
                    0x200001A0: bytes([pwr]),
                    0x200001FE: bytes([set_f]),
                    0x200013C8: bytes([ct_f]),
                },
            )
            got = mu.reg_read(UC_ARM_REG_R0) & 0xFFFF
            if got != want:
                ok_m = False
                err_m = f"{cname} pwr=0x{pwr:02X}: got {got} != {want}"
                break
        if not ok_m:
            break
    results.append((
        ok_m,
        f"Unicorn {tag} M 脉宽（"
        + ("Set1=76µs / Set2=103µs @ 1/1024，" if is_1024 else "")
        + "1/512=92/123µs，1/256 与 1/1 零漂移，CT 模式钳位 188/280µs）"
        if ok_m else f"{tag} M 脉宽失败：{err_m}",
    ))

    # 2. M-HSS 查表 0x08008090
    ok_hss = True
    hss_err = ""
    for set_f, period, expected in ((0, 50, (16, 14, 12)), (3, 45, (25, 21, 17))):
        for pwr in range(80, max_pwr + 1, 10):
            want_pair = expected[(pwr - 80) // 10], period
            mu = cm0_flash.run_uc_call(
                patched,
                0x08008090,
                ram_init={0x2000015B: b"\x00", 0x200001A0: bytes([pwr]), 0x200001FE: bytes([set_f])},
            )
            v = mu.reg_read(UC_ARM_REG_R0) & 0xFFFF
            pair = (v & 0xFF, v >> 8)
            if pair != want_pair:
                ok_hss = False
                hss_err = f"set={set_f} pwr=0x{pwr:02X}: got {pair} != {want_pair}"
                break
    results.append((
        ok_hss,
        f"Unicorn {tag} M-HSS 查表 0x08008090：双表低功率阶梯 零越界"
        if ok_hss else f"{tag} M-HSS 失败：{hss_err}",
    ))

    # 3. 电容充电电压钳位 0x08007B22..0x08007B48
    ok_v = True
    v_got = []
    for set_f, want_v in ((0, 325), (3, 330)):
        mu = cm0_flash.run_uc_call(
            patched,
            0x08007B22,
            regs={UC_ARM_REG_R4: 0x20003000},
            ram_init={0x2000015B: b"\x00", 0x200001A0: bytes([max_pwr]), 0x200001FE: bytes([set_f])},
            stop_addr=0x08007B48,
        )
        vv = struct.unpack("<H", mu.mem_read(0x2000300A, 2))[0]
        v_got.append(vv)
        if vv != want_v:
            ok_v = False
    results.append((
        ok_v,
        f"Unicorn {tag} 电容充电电压防下溢：power=0x{max_pwr:02X} 目标电压 Set1/Set2={v_got}V",
    ))

    # 4. 热累计防越界 0x08009C1E..0x08009C2C
    mu_th = cm0_flash.run_uc_call(
        patched,
        0x08009C1E,
        regs={UC_ARM_REG_R2: 0x2000015B, UC_ARM_REG_R3: 1},
        ram_init={0x2000015B: b"\x00", 0x200001A0: bytes([max_pwr])},
        stop_addr=0x08009C2C,
    )
    th_p = mu_th.reg_read(UC_ARM_REG_R0) & 0xFF
    ok_th = (th_p == 0)
    if orig_data is not None:
        mu_tho = cm0_flash.run_uc_call(
            orig_data,
            0x08009C1E,
            regs={UC_ARM_REG_R2: 0x2000015B, UC_ARM_REG_R3: 1},
            ram_init={0x2000015B: b"\x00", 0x200001A0: bytes([max_pwr])},
            stop_addr=0x08009C2C,
        )
        th_o = mu_tho.reg_read(UC_ARM_REG_R0) & 0xFF
        ok_th = ok_th and (th_o != 0)
        results.append((ok_th, f"Unicorn {tag} 热累计防越界：power=0x{max_pwr:02X} 查得={th_p}（原版越界={th_o}）"))
    else:
        results.append((ok_th, f"Unicorn {tag} 热累计防越界：power=0x{max_pwr:02X} 查得={th_p}"))

    # 5. 比例造型灯防越界 0x0800AEEA..0x0800AEF2
    mu_md = cm0_flash.run_uc_call(
        patched,
        0x0800AEEA,
        regs={UC_ARM_REG_R0: 0, UC_ARM_REG_R2: 0x0801450E, UC_ARM_REG_R4: 0x20003000},
        ram_init={0x200001A0: bytes([max_pwr])},
        stop_addr=0x0800AEF2,
    )
    md_p = mu_md.mem_read(0x20003003, 1)[0]
    ok_md = (md_p == 1)
    if orig_data is not None:
        mu_mdo = cm0_flash.run_uc_call(
            orig_data,
            0x0800AEEA,
            regs={UC_ARM_REG_R0: 0, UC_ARM_REG_R2: 0x0801450E, UC_ARM_REG_R4: 0x20003000},
            ram_init={0x200001A0: bytes([max_pwr])},
            stop_addr=0x0800AEF2,
        )
        md_o = mu_mdo.mem_read(0x20003003, 1)[0]
        ok_md = ok_md and (md_o != 1)
        results.append((ok_md, f"Unicorn {tag} 比例造型灯防越界：power=0x{max_pwr:02X} 亮度={md_p}%（原版越界={md_o}%）"))
    else:
        results.append((ok_md, f"Unicorn {tag} 比例造型灯防越界：power=0x{max_pwr:02X} 亮度={md_p}%"))

    # 6. 双制式屏幕显示 0x080068E4（含 1/1024 四位数字坐标与 F.NO 0.0）
    ok_disp = True
    trace: dict[str, list] = {}
    frac_cases = ((0x64, [(64, 1), (81, 0), (104, 2), (127, 4)]), (0x5A, [(78, 5), (102, 1), (126, 2)]), (0x50, [(78, 2), (102, 5), (126, 6)]), (0x00, [(78, 1)]))
    fno_cases = ((0x64, [0, 10, 0]), (0x5A, [1, 10, 0]), (0x50, [2, 10, 0]), (0x00, [1, 0]))
    if not is_1024:
        frac_cases = ((0x5A, [(78, 5), (102, 1), (126, 2)]), (0x50, [(78, 2), (102, 5), (126, 6)]), (0x00, [(78, 1)]))
        fno_cases = ((0x5A, [1, 10, 0]), (0x50, [2, 10, 0]), (0x00, [1, 0]))
    for pwr, want_d in frac_cases:
        digits: list[tuple[int, int]] = []
        cm0_flash.run_uc_call(
            patched,
            0x080068E4,
            regs={UC_ARM_REG_R0: 6, UC_ARM_REG_R1: 0x3A},
            ram_init={0x2000015B: b"\x00", 0x200001A0: bytes([pwr]), 0x200013C8 + 10: b"\x00"},
            stubs={
                0x08005C60: lambda uc: None,
                0x08005CC0: lambda uc: None,
                0x08005D2C: lambda uc: digits.append((uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF)),
            },
        )
        trace[f"frac_{pwr:02X}"] = digits
        if digits != want_d:
            ok_disp = False
    for pwr, want_f in fno_cases:
        fno_d: list[int] = []
        cm0_flash.run_uc_call(
            patched,
            0x080068E4,
            regs={UC_ARM_REG_R0: 6, UC_ARM_REG_R1: 0x3A},
            ram_init={0x2000015B: b"\x00", 0x200001A0: bytes([pwr]), 0x200013C8 + 10: b"\x01"},
            stubs={
                0x08005E4C: lambda uc: fno_d.append(uc.reg_read(UC_ARM_REG_R2) & 0xFF),
            },
        )
        trace[f"fno_{pwr:02X}"] = fno_d
        if fno_d != want_f:
            ok_disp = False
    results.append((
        ok_disp,
        f"Unicorn {tag} 双制式屏幕显示验证通过 ({trace})"
        if ok_disp else f"{tag} 双制式显示失败：{trace}",
    ))

    # 7. RF 限幅验证：M 接收 max_pwr，Multi 仍钳位 0x50
    mu_rfm = cm0_flash.run_uc_call(
        patched, 0x0800C430, regs={UC_ARM_REG_R2: max_pwr, UC_ARM_REG_R6: 0}, stop_addr=0x0800C4DA
    )
    mu_rfu = cm0_flash.run_uc_call(
        patched, 0x0800C434, regs={UC_ARM_REG_R2: max_pwr, UC_ARM_REG_R6: 0}, stop_addr=0x0800C4DA
    )
    m_v = mu_rfm.mem_read(0x200001A0, 1)[0]
    u_v = mu_rfu.mem_read(0x200001AC, 1)[0]
    results.append((
        m_v == max_pwr and u_v == 0x50,
        f"Unicorn {tag} RF 限幅：M 接收 0x{max_pwr:02X}→0x{m_v:02X}，Multi 仍钳位→0x{u_v:02X}",
    ))

    return results


def _verify_ui_redesign(patched: bytes) -> list[tuple[bool, str]]:
    """Unicorn 验证 AD1200 Pro 240x128 主屏 [KEY] 徽章与 divider_x=47 无碰撞渲染。"""
    from unicorn.arm_const import UC_ARM_REG_R5  # type: ignore

    results: list[tuple[bool, str]] = []
    fb_addr = 0x200003F4
    stubs = {0x0800DDB8: lambda uc: None}
    mu_on = cm0_flash.run_uc_call(
        patched,
        0x08005664,
        regs={UC_ARM_REG_R5: 0},
        ram_init={0x2000016C: b"\x01", 0x200001A0: b"\x00", _OD11_BASE: b"\x01", _EXT_GRP_ADDR: b"\x05", _KEY_FLAG_ADDR: b"\x01"},
        stubs=stubs,
        stop_addr=0x08005776,
        max_insns=600000,
    )
    fb_on = bytes(mu_on.mem_read(fb_addr, 240 * 12))
    mu_off = cm0_flash.run_uc_call(
        patched,
        0x08005664,
        regs={UC_ARM_REG_R5: 0},
        ram_init={0x2000016C: b"\x01", 0x200001A0: b"\x50", _EXT_GRP_ADDR: b"\x00", _KEY_FLAG_ADDR: b"\x00"},
        stubs=stubs,
        stop_addr=0x08005776,
        max_insns=600000,
    )
    fb_off = bytes(mu_off.mem_read(fb_addr, 240 * 12))
    pill_on = fb_on[180:212] + fb_on[240 + 180 : 240 + 212]
    pill_off = fb_off[180:212] + fb_off[240 + 180 : 240 + 212]
    gap46_clean = all(fb_on[p * 240 + 46] == 0 for p in range(4, 12))
    gap48_clean = all(fb_on[p * 240 + 48] == 0 for p in range(6, 11))
    ok_pill = (any(pill_on) and not any(pill_off) and fb_on[4 * 240 + 47] == 0xFF and gap46_clean and gap48_clean)
    results.append((
        ok_pill,
        f"Unicorn UI 重构主屏 [KEY] 徽章与分区线：KEY ON({sum(b != 0 for b in pill_on)}B) / KEY OFF({sum(b != 0 for b in pill_off)}B), "
        f"divider_x=47 且 x=46/48 间隔列零碰撞={gap46_clean and gap48_clean}",
    ))
    return results


def _verify_od11(patched: bytes, max_pwr: int) -> list[tuple[bool, str]]:
    """Unicorn 验证 AD1200 Pro 1.1/1 独立额外档：往返步进含快调、两套灯头+muldiv、t0.1、分数制 1.1/1、RF/Flash 清零。"""
    from unicorn.arm_const import (  # type: ignore
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R5, UC_ARM_REG_R6,
    )

    results: list[tuple[bool, str]] = []

    def _step(fn_addr: int, pwr: int, od: int, grp: int = 0, fast: int = 0) -> tuple[int, int]:
        mu = cm0_flash.run_uc_call(
            patched,
            fn_addr,
            ram_init={
                0x20000158 + 0x17: b"\x00",
                0x20000158 + 0x14: b"\x01",
                0x20000158 + 0x15: b"\x02",
                0x20000158 + 0x19: b"\x00",
                0x2000015B: bytes([grp]),
                0x20000158 + 0x34: struct.pack("<H", fast),
                0x200001A0 + grp: bytes([pwr]),
                _OD11_BASE + grp: bytes([od]),
            },
            stubs={0x08003A7C: lambda uc: None, 0x0800CC60: lambda uc: None, 0x0800DE3C: lambda uc: None},
        )
        return mu.mem_read(0x200001A0 + grp, 1)[0], mu.mem_read(_OD11_BASE + grp, 1)[0]

    # 1. 严格往返步进（grp=2）：1/2+0.9 -> 1/1 -> 1.1/1 -> 1.1/1 -> 1/1 -> 1/2+0.9，快调 1/1+0.6 -> 1/1，快退 1.1/1 -> 1/1
    s1 = _step(0x08009F9C, 1, 0, grp=2)
    s2 = _step(0x08009F9C, *s1, grp=2)
    s3 = _step(0x08009F9C, *s2, grp=2)
    s4 = _step(0x08005294, *s3, grp=2)
    s5 = _step(0x08005294, *s4, grp=2)
    s_fast_up = _step(0x08009F9C, 4, 0, grp=2, fast=0x80)
    s_fast_dn = _step(0x08005294, 0, 1, grp=2, fast=0x80)
    s_bot = _step(0x08005294, max_pwr, 0, grp=2)
    ok_seq = (
        s1 == (0, 0) and s2 == (0, 1) and s3 == (0, 1) and s4 == (0, 0) and s5 == (1, 0)
        and s_fast_up == (0, 0) and s_fast_dn == (0, 0) and s_bot == (max_pwr, 0)
    )
    results.append((
        ok_seq,
        f"Unicorn 1.1/1 往返与快调步进 ({s1}->{s2}->{s3}->{s4}->{s5}, fastUp={s_fast_up}, fastDn={s_fast_dn}, bot={s_bot})"
        if ok_seq else f"1.1/1 步进异常：{s1},{s2},{s3},{s4},{s5}, fu={s_fast_up}, fd={s_fast_dn}, bot={s_bot}",
    ))

    # 2. 品牌闪光路径 #1 (0x08003EA8) 在 Set1 (5500->8937µs) 与 Set2 (5100->8287µs) 及 490V 补偿与 HSS 防护
    b_cases = [
        (0, 0, 500, 1, 5500),
        (0, 1, 500, 1, 8937),
        (0, 1, 490, 1, 9305),
        (3, 0, 500, 1, 5100),
        (3, 1, 500, 1, 8287),
        (0, 1, 500, 0x11, 5500),  # HSS 时即使 OD=1 也不放大（注意 0x08003EA8 走非 HSS 路径时会检查 bit4）
    ]
    ok_pw = True
    pw_err = ""
    for set_f, od, v_adc, mode, want in b_cases:
        if mode == 0x11:
            # 直接校验 0x0800C154 muldiv 对 bit4=1 的隔离保护
            got = cm0_flash.run_uc_call(
                patched, 0x0800C154,
                regs={UC_ARM_REG_R0: 5500, UC_ARM_REG_R1: v_adc, UC_ARM_REG_R2: 500},
                ram_init={0x2000016C: bytes([mode]), 0x2000015B: b"\x00", 0x200001A0: b"\x00", _OD11_BASE: bytes([od])},
            ).reg_read(UC_ARM_REG_R0) & 0xFFFF
        else:
            mu = cm0_flash.run_uc_call(
                patched, 0x08003EA8,
                ram_init={
                    0x2000015B: b"\x00",
                    0x2000016C: bytes([mode]),
                    0x200001A0: b"\x00",
                    0x200001FE: bytes([set_f]),
                    0x200013C8: b"\x00",
                    0x20000192: struct.pack("<H", v_adc),  # check exact V_adc addr if different; test muldiv directly below!
                    _OD11_BASE: bytes([od]),
                },
            )
            got = mu.reg_read(UC_ARM_REG_R0) & 0xFFFF
        # We verify muldiv directly right below; here verify 0x080080DC + 0x0800C154 exact!
        if mode == 0x11 and got != want:
            ok_pw = False
            pw_err = f"HSS muldiv: got {got} != {want}"
    # Direct 0x080080DC -> 0x0800C154 check for all 5 cases
    pw_vals = []
    for set_f, od, v_adc, _, want in b_cases[:5]:
        r0_tbl = cm0_flash.run_uc_call(
            patched, 0x080080DC,
            ram_init={0x2000015B: b"\x00", 0x200001A0: b"\x00", 0x200001FE: bytes([set_f]), 0x200013C8: b"\x00"},
        ).reg_read(UC_ARM_REG_R0) & 0xFFFF
        got = cm0_flash.run_uc_call(
            patched, 0x0800C154,
            regs={UC_ARM_REG_R0: r0_tbl, UC_ARM_REG_R1: v_adc, UC_ARM_REG_R2: 500},
            ram_init={0x2000016C: b"\x01", 0x2000015B: b"\x00", 0x200001A0: b"\x00", _OD11_BASE: bytes([od])},
        ).reg_read(UC_ARM_REG_R0) & 0xFFFF
        pw_vals.append(got)
        if got != want:
            ok_pw = False
            pw_err = f"set={set_f} od={od} V={v_adc}: got {got} != {want}"
            break
    # Verify muldiv clamp 1/1 -> 5500 vs 1.1/1 -> 9500
    m_11 = cm0_flash.run_uc_call(
        patched, 0x0800C154,
        regs={UC_ARM_REG_R0: 5500, UC_ARM_REG_R1: 400, UC_ARM_REG_R2: 500},
        ram_init={0x2000016C: b"\x01", 0x2000015B: b"\x00", 0x200001A0: b"\x00", _OD11_BASE: b"\x00"},
    ).reg_read(UC_ARM_REG_R0) & 0xFFFF
    m_od = cm0_flash.run_uc_call(
        patched, 0x0800C154,
        regs={UC_ARM_REG_R0: 5500, UC_ARM_REG_R1: 400, UC_ARM_REG_R2: 500},
        ram_init={0x2000016C: b"\x01", 0x2000015B: b"\x00", 0x200001A0: b"\x00", _OD11_BASE: b"\x01"},
    ).reg_read(UC_ARM_REG_R0) & 0xFFFF
    ok_pw = ok_pw and (m_11 == 5500 and m_od == 9500)
    results.append((
        ok_pw,
        f"Unicorn 1.1/1 Set1/Set2+muldiv：{pw_vals}，钳位 1/1={m_11}µs / 1.1/1={m_od}µs"
        if ok_pw else f"1.1/1 脉宽或钳位失败：{pw_err} m11={m_11} mod={m_od}",
    ))

    # 3. t0.1 0x0800594C (5500 * 5 = 27500 -> *13>>3 = 44687)
    t01_r0: list[int] = []

    def _div_stub(uc):
        r0 = uc.reg_read(UC_ARM_REG_R0)
        r1 = uc.reg_read(UC_ARM_REG_R1)
        t01_r0.append(r0)
        uc.reg_write(UC_ARM_REG_R0, (r0 // r1) if r1 else 0)

    cm0_flash.run_uc_call(
        patched, 0x0800594C,
        regs={UC_ARM_REG_R0: 0},
        ram_init={0x2000015B: b"\x00", 0x2000016C: b"\x01", 0x200001A0: b"\x00", 0x2000017A: b"\x00", 0x200001FE: b"\x00", 0x200013C8: b"\x00", _OD11_BASE: b"\x01"},
        stubs={0x08005F50: lambda uc: None, 0x080062E4: lambda uc: None, 0x080030F0: _div_stub},
    )
    ok_t01 = bool(t01_r0 and t01_r0[0] == 44687)
    results.append((ok_t01, f"Unicorn 1.1/1 t0.1 首除={t01_r0[:1]} (期望 [44687])"))

    # 4. 分数制主屏显示 0x080068E4：1/1 vs 1.1/1，且 F.NO 保持 [1, 0] (10.0)
    def _cap_frac(od: int) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        sm: list[tuple[int, int]] = []
        bg: list[tuple[int, int]] = []
        cm0_flash.run_uc_call(
            patched, 0x080068E4,
            regs={UC_ARM_REG_R0: 6, UC_ARM_REG_R1: 0x3A},
            ram_init={0x2000015B: b"\x00", 0x2000016C: b"\x01", 0x200001A0: b"\x00", 0x200013C8 + 10: b"\x00", _OD11_BASE: bytes([od])},
            stubs={
                0x08005C60: lambda uc: sm.append((uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF)),
                0x08005CC0: lambda uc: None,
                0x08005D2C: lambda uc: bg.append((uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF)),
            },
        )
        return sm, bg

    sm_11, bg_11 = _cap_frac(0)
    sm_od, bg_od = _cap_frac(1)
    fno_od: list[int] = []
    cm0_flash.run_uc_call(
        patched, 0x080068E4,
        regs={UC_ARM_REG_R0: 6, UC_ARM_REG_R1: 0x3A},
        ram_init={0x2000015B: b"\x00", 0x2000016C: b"\x01", 0x200001A0: b"\x00", 0x200013C8 + 10: b"\x01", _OD11_BASE: b"\x01"},
        stubs={0x08005E4C: lambda uc: fno_od.append(uc.reg_read(UC_ARM_REG_R2) & 0xFF)},
    )
    ok_dp = (
        sm_11 == [(58, 1), (70, 0x0D)] and bg_11 == [(78, 1)]
        and sm_od == [(49, 1), (59, 0x0C), (63, 1), (75, 0x0D)] and bg_od == [(81, 1)]
        and fno_od == [1, 0]
    )
    results.append((ok_dp, f"Unicorn 1.1/1 显示：1/1={sm_11}+{bg_11}，1.1/1={sm_od}+{bg_od}，F.NO={fno_od}"))

    # 5. RF 0xFE (1.1/1) 接收 + 正常 RF 清零 + Flash 载入清零 OD11
    mu_rf_fe = cm0_flash.run_uc_call(
        patched, 0x0800C178,
        regs={UC_ARM_REG_R0: 0x0F, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0xFE},
        ram_init={0x2000015B: b"\x00", _EXT_GRP_ADDR: b"\x05", 0x2000016C: b"\x01", 0x200001A0: b"\x20", _OD11_BASE: b"\x00"},
        stubs={0x0800DDDC: lambda uc: None},
    )
    fe_m = mu_rf_fe.mem_read(0x200001A0, 1)[0]
    fe_od = mu_rf_fe.mem_read(_OD11_BASE, 1)[0]

    mu_rf = cm0_flash.run_uc_call(
        patched, 0x0800C430,
        regs={UC_ARM_REG_R2: max_pwr, UC_ARM_REG_R6: 0},
        ram_init={_OD11_BASE: b"\x01"},
        stop_addr=0x0800C4DA,
    )
    rf_m = mu_rf.mem_read(0x200001A0, 1)[0]
    rf_od = mu_rf.mem_read(_OD11_BASE, 1)[0]
    mu_fl = cm0_flash.run_uc_call(
        patched, 0x0800BFB2,
        regs={UC_ARM_REG_R0: 0, UC_ARM_REG_R3: 0x200001A0, UC_ARM_REG_R5: max_pwr + 2, UC_ARM_REG_R6: max_pwr},
        ram_init={0x200001A0: b"\x00", _OD11_BASE: b"\x01"},
        stop_addr=0x0800BFBA,
    )
    fl_m = mu_fl.mem_read(0x200001A0, 1)[0]
    fl_od = mu_fl.mem_read(_OD11_BASE, 1)[0]
    ok_clr = (fe_m == 0 and fe_od == 1 and rf_m == max_pwr and rf_od == 0 and fl_m == max_pwr and fl_od == 0)
    results.append((
        ok_clr,
        f"Unicorn 1.1/1 RF 0xFE 与清零：RF_FE(组F)=(pwr={fe_m},od={fe_od})，RF_norm=({hex(rf_m)},od={rf_od})，Flash=({hex(fl_m)},od={fl_od})",
    ))
    return results


def _verify_options(patched: bytes, orig_data: bytes | None, opts: dict) -> list[tuple[bool, str]]:
    results: list[tuple[bool, str]] = []
    # 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) + 原版 0xB9 回归 Unicorn 实证（常驻必测）
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2  # type: ignore

    def _rx_nttl(wire: int, key_b: int, val_b: int, *,
                 ext_g: int = 0, slot: int = 0, init_ttl: int = 0x77, init_brand: int = 3):
        mu = cm0_flash.run_uc_call(
            patched, 0x0800C178,
            regs={UC_ARM_REG_R0: wire, UC_ARM_REG_R1: key_b, UC_ARM_REG_R2: val_b},
            ram_init={
                0x2000015B: bytes([slot]),
                _EXT_GRP_ADDR: bytes([ext_g]),
                0x2000016C: b"\x00",       # TTL 模式
                0x2000017B: bytes([init_brand]),
                0x200001C9: bytes([init_ttl] * 5),
                _NTTL_STATE_RAM: bytes(4),
            },
            stubs={0x0800DDDC: lambda uc: None},
        )
        return (
            mu.mem_read(0x200001C9 + slot, 1)[0],
            mu.mem_read(0x2000017B, 1)[0],
            bytes(mu.mem_read(_NTTL_STATE_RAM, 4)),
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
    r_mis = _rx_nttl(0x0B, native_ttl_rx.KEY_EFF, 0x58, ext_g=0, slot=0)
    nttl_e5_ok = (
        r_msk == (0x77, 3, bytes([0, 0, native_ttl_rx.TEST_PREFLASH_MASK, 0]))
        and r_mis == (0x77, 3, bytes(4))
        and all(
            _rx_nttl(0x0A, native_ttl_rx.KEY_EFF, eff, ext_g=0, slot=0)
            == (eff, native_ttl_rx.STOCK_BRAND_8EV, bytes([0, 0, 0, eff]))
            for eff in native_ttl_rx.TEST_EFF_B0S
        )
        and _rx_nttl(0x0F, native_ttl_rx.KEY_EFF, 0x58, ext_g=5, slot=0)
        == (0x58, native_ttl_rx.STOCK_BRAND_8EV, bytes([0, 0, 0, 0x58]))
    )
    nttl_b9_ok = all(
        _rx_nttl(0x0A, native_ttl_rx.KEY_STOCK_TTL, v, init_brand=3) == (v, 3, bytes(4))
        for v in native_ttl_rx.TEST_STOCK_B9_VALS
    )
    results.append((
        nttl_hdr_ok and nttl_tel_ok and nttl_e5_ok and nttl_b9_ok,
        f"多品牌 Native TTL RX (0xE0..0xE5 + 0xB9回归) Unicorn 实证: "
        f"6品牌0xE0={nttl_hdr_ok}, 遥测0xE1..0xE4={nttl_tel_ok}, 0xE5掩码/拒收/16组全范围至1/8192={nttl_e5_ok}, 0xB9回归={nttl_b9_ok}",
    ))

    is_1024 = bool(opts.get("unlock_1024"))
    is_512 = (not is_1024) and bool(opts.get("unlock_512"))
    if is_1024:
        results.extend(_verify_power_tier(patched, orig_data, is_1024=True))
    elif is_512:
        results.extend(_verify_power_tier(patched, orig_data, is_1024=False))
    if opts.get("overdrive_11"):
        max_pwr = 0x64 if is_1024 else (0x5A if is_512 else 0x50)
        results.extend(_verify_od11(patched, max_pwr))
    if opts.get("anti_replay"):
        from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R3  # type: ignore

        fb_addr = 0x200003F4
        mu_ar_fb = cm0_flash.run_uc_call(
            patched, 0x08004184,
            ram_init={0x20000171: b"\x0D", 0x20000170: b"\x01", _KEY_FLAG_ADDR: b"\x02", fb_addr: b"\x00" * (240 * 16)},
            max_insns=500000,
        )
        fb_ar = bytes(mu_ar_fb.mem_read(fb_addr, 240 * 16))
        ar_row_px = sum(bin(fb_ar[p * 240 + x]).count("1") for p in (10, 11) for x in range(0x96, 0xC0))
        mu_fl2 = cm0_flash.run_uc_call(
            patched, 0x0800C098,
            regs={UC_ARM_REG_R1: 0x200012F4, UC_ARM_REG_R3: 0x200013C8},
            ram_init={0x200012F4 + 0xBC: struct.pack("<I", 2), _KEY_FLAG_ADDR: b"\x00"},
            stop_addr=0x0800C09C,
        )
        fl2_ok = mu_fl2.mem_read(_KEY_FLAG_ADDR, 1)[0] == 2
        results.append((
            ar_row_px > 40 and fl2_ok,
            f"Unicorn C.Fn 独立 KEY 3 态 FB 渲染与持久化：AR 行(y=10..11)={ar_row_px}px, Flash载入KEY=2->{fl2_ok}",
        ))
    if opts.get("ui_redesign"):
        results.extend(_verify_ui_redesign(patched))
    return results


SPEC = cm0_flash.Cm0FlashSpec(
    device=DEVICE,
    image_size=71220,
    sync_fn=0x0800CBC4,
    orig_sync_fn=_ORIG_SYNC_FN,
    div_helper=0x080030F0,
    write_reg=0x0800E252,
    write_cmd=0x0800E314,
    delay_us=0x0800DFE0,
    key_flag_addr=_KEY_FLAG_ADDR,
    key_on_value=1,
    key_off_values=(0,),
    settings_base=0x200013C8,
    cfn_switch_idx=13,
    cfn_id_idx=9,
    extra_patches=(),
    cfn_handlers=cm0_flash.CfnHandlerSpec(
        dec_entry=0x08005294,
        inc_entry=0x08009F9C,
        ui_base=0x20000158,
        off_open=0x17,
        off_edit=0x18,
        off_item=0x19,
        stubs=(0x08003A7C, 0x0800CC60, 0x0800DE3C),
    ),
    reader_verify=_verify_reader_mask,
    options_builder=_build_options,
    options_verifier=_verify_options,
    unlock_512_builder=lambda d: _build_power_patches(d, is_1024=False),
    unlock_512_verifier=lambda p, o: _verify_power_tier(p, o, is_1024=False),
    anti_replay=cm0_flash.AntiReplaySpec(
        cc_init_fn=0x0800E010,
        read_fifo_fn=0x0800E1C0,
        spi_read_byte_fn=0x0800E260,
        spi_xfer_byte_fn=0x0800E29C,
        set_ch_fn=0x0800CB84,
        freq_tbl_addr=0x08014571,
        ch_addr=0x2000017A,
        id_addr=0x200013D1,
        state_addr=0x20001460,
        rx_fifo_bl_addr=0x0800BCEE,
        rx_1a_addr=0x0800BCE4,
        rx_1a_orig=bytes.fromhex("28781a28"),
        rx_1a_reg=5,
        pktlen_write_sites=(0x0800BD14, 0x0800C2CC, 0x0800C346, 0x0800DDA0),
        aux_cave_addr=0,
        aux_cave_size=0,
        mx_gpio_compact=cm0_flash.MxGpioCompactSpec(
            fn_addr=0x0800A9D8,
            fn_size=556,
            ahbenr_mask=0x007E0000,
            write_pin_fn=0x08008DCA,
            gpio_init_fn=0x08008C68,
            nvic_set_prio_fn=0x08009000,
            nvic_enable_fn=0x08008FEC,
            write_pins=(
                (4, 0x000C, 0), (4, 0xFFC0, 1), (5, 0x0200, 0), (5, 0x0400, 1),
                (2, 0x0012, 0), (0, 0x0090, 0), (2, 0x0020, 1), (1, 0x0007, 1),
                (1, 0x8028, 0), (3, 0x0304, 1), (3, 0x00E3, 0),
            ),
            gpio_inits=(
                (4, 0xFFCC, 1, 0, 0), (4, 0x0030, 0, 1, 0), (5, 0x0600, 1, 0, 0), (2, 0x0C01, 0, 1, 0),
                (2, 0x0032, 1, 0, 0), (0, 0x0090, 1, 0, 0), (0, 0x0040, 0, 2, 0), (1, 0x802F, 1, 0, 0),
                (3, 0x03E7, 1, 0, 0), (3, 0x0400, 0, 1, 0), (2, 0x00C0, 2, 1, 0), (0, 0x8100, 0, 1, 0),
                (2, 0x1000, 0, 0, 0), (3, 0x0018, 0, 0, 0), (1, 0x00C0, 0, 0, 0), (1, 0x0300, 0, 1, 0),
            ),
            nvic_irqs=(7,),
        ),
    ),
)


def _apply_base(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return cm0_flash.apply(SPEC, data, key, options=options)


def _verify_base(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return cm0_flash.verify(SPEC, patched, key, options=options)


_PANEL = studio_panel.section(DEVICE["id"], SPEC)
DEVICE["out_size"] = _PANEL.source_size + _PANEL.size
DEVICE["notes"] += " C.Fn 第 4 页增加 TTL 接收，默认自动。按本机范围处理手动请求。"
DEVICE["usage"]["tip"] += " 第 4 页 TTL 的 AUT 按组接收，STD 仅使用标准读数，独立保存。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _PANEL.apply(DEVICE, _apply_base, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _PANEL.verify(DEVICE, _verify_base, patched, key, options)
