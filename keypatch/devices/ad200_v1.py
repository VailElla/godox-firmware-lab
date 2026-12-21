# -*- coding: utf-8 -*-
"""Godox AD200 V2.6（闪光灯）—— 独立 C.Fn F8 (KEY=OFF/On/Ar) + 抗重放 + 16 组 + 1/1024 + 1.1/1 + V9.1 补丁模块。

固件格式
--------
* 原版文件：``devices/ad200_v1/firmware/AD200 V2.6.dfu``（40,921 B，ST DfuSe v1.1a 容器，
  裸 Cortex-M0 payload 40,612 B，加载基址 ``0x08003000``）。
* 输出保持 ST DfuSe v1.1a 容器格式与总长度并重算 USB DFU CRC32，可直接用官方 Godox G2 刷入。

核心特性
--------
1. **独立新增 C.Fn F8 (KEY) 三态密钥/抗重放开关**（``settings[7] = RAM 0x20000333``，持久化至
   ``EEPROM[0x27]``）：
   * 100% 恢复原版 ``F6 (t.1)`` 闪光时长显示功能（不再劫持/屏蔽任何原版菜单项）；
   * C.Fn 菜单项数由 7 项 (``F1..F7``) 扩展至 8 项 (``F1..F8``)，``F8`` 显示 ``OFF / On / Ar``（抗重放）；
   * ``F8 = OFF (0)`` -> 原版 ``50024 // (ID + 1)``；``On (1)`` -> ``KEY ^ (ID & 0x7F)``；
     ``Ar (2)`` -> 启用 CC2500 SPECK-64/128 抗重放（``WHITE_DATA=1`` + 8B 前导 + ``PKTLEN=12`` +
     密钥频偏 + 12B 滚动码验签 + ``W=4096`` + KeeLoq 双帧重同步 + 4 槽 ``TX_ID`` + 封堵 0x1A/PKTLEN=1）；
   * ``F7 (ID 0..99)`` 与 ``F8 (KEY)`` 改值均即时刷新同步字与抗重放 PHY。
2. **机内固件版本号显示 ``U 9.1``**（原版 2 位段码版本屏 ``U 2.6`` -> ``U 9.1``）。
3. **16 组无线扩展（``A..F, 0..9``，兼容 AD200 Pro II / X3 协议）**：
   * ``GR`` 键循环 ``A..F, 0..9``（16 组），独立持久化至 ``EEPROM[0x2C]``；
   * 原版 10 段字母数字组别位 (``0x0800C4D4``) 完整渲染 ``A..F, 0..9``；
   * 2.4G ``0xA9`` 接收精确匹配 ``0..9=0x00..0x09``, ``A..F=0x0A..0x0F``, ``ALL=0x50``，
     同时安全维持内部 6 槽功率数组索引不越界。
4. **1/1024 超低功率 + Path A 独立 1.1/1 满放压榨档（本地 + 无线接收引闪双模式）**：
   * 绝不修改高压电容充电电压；严格保持 ``1/2+0.7 <-> 1/1 <-> 1.1`` 绝不跳过 ``1/1``；
   * 2.4G RF ``0xA9`` 接收支持 ``0x00..0x64`` (``1/1..1/1024``, 清 ``OD11=0``) 与
     ``0xFE`` (``1.1/1``, 置 ``pwr=1/1, OD11=1``)；
   * 全部补丁均落在已压缩函数洞与未使用向量槽，100% 避开 ``vec[18]`` 与 ``.data`` 初始区。
"""
from __future__ import annotations

import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import common  # noqa: E402
import ext_8192  # noqa: E402
import native_ttl_rx  # noqa: E402
from families import studio_direct  # noqa: E402
from families import hss_cm0
from families import cm0_dfuse as fam  # noqa: E402

from families import strobe_segment  # noqa: E402

DEVICE = {
    "id": "ad200_v1",
    "name": "Godox AD200",
    "kind": "flash",
    "model": "AD200",
    "firmware_version": "V9.1.2",
    "image": "devices/ad200_v1/firmware/AD200 V2.6.dfu",
    "base": 0x08003000,
    "sha256": "aafad9dc8fc739c1681ad473366bdd10b36ffa1fac91737218f0cf133a1b4af2",
    "out_name": "AD200_V2.6_key{key:04X}.dfu",
    "container_builtin": True,
    "dfuse_builtin": True,
    "notes": (
        "独立新增 C.Fn F8 (KEY) 三态开关(settings[7]=0x20000333, EEPROM[0x27])，100% 保留原版 F6(t.1)："
        "OFF(0) -> 原版 50024/(ID+1)，On(1) -> SYNC=KEY^(ID&0x7F)，Ar(2) -> CC2500 SPECK-64/128 抗重放"
        "(12B 滚动码+32bit MAC+白化+8B前导+密钥频偏+封堵 0x1A 盲闪)。支持全 16 组 (A..F, 0..9)、"
        "版本号 U 9.1、本地与无线接收 1/1024 + 独立 1.1/1 (含 RF 0xFE) 与 HT1621B C.Fn KEY 徽章，"
        "ST DfuSe .dfu 原位重封。"
    ),
    "usage": {
        "on": "C.Fn 菜单新增 F8 (KEY)：OFF(0)=原版，On(1)=密钥模式，Ar(2)=抗重放(SPECK-64/128 滚动码+防盲闪)",
        "tip": "F6(t.1) 100% 保留原版功能；支持 16 组(A..F, 0..9)、ID 01..99、本地与无线接收 1/1024 及 1.1/1(RF 0xFE)",
        "toggle": "C.Fn 菜单 F8 (KEY) 在 OFF(0) / On(1) / Ar(2, 抗重放) 间切换并即时刷新同步字与射频 PHY",
        "on_state": "On(1)：同步字 = KEY ^ (ID & 0x7F)；Ar(2)：叠加抗重放(12B SPECK 滚动码 + 白化 + 8B 前导 + 密钥频偏 + 封堵 0x1A)，面板 C.Fn 徽章点亮",
        "off_state": "恢复原版公式 50024/(ID+1) 及 4B/无白化/原频点；面板 C.Fn 徽章熄灭",
        "indicator": "C.Fn F8 (KEY)=On/Ar（开启 ui_redesign 时主屏同步点亮 C.Fn 徽章）；版本屏显示 U 9.1",
        "side_effect": "无（F6 t.1 等全部原版 C.Fn 项 100% 保留）",
        "persistence": "是（F8 KEY/抗重放写入独立 EEPROM[0x27]，16 组写入 EEPROM[0x2C]）",
    },
    "options": [
        fam.ar_mod.ANTI_REPLAY_OPTION,
        {
            "id": "unlock_1024",
            "type": "bool",
            "default": True,
            "label": "解锁 1/1024 超低功率档（2.7..0.0 清晰档位 + 原版 T101 低脉冲，含无线接收）",
            "description": "将本地 M/Multi 与 2.4G 无线接收最低功率从 1/128 延伸至 1/1024；1/256..1/1024 在段码屏以 2.7..0.0 清晰无乱码显示",
            "filename_tag": "1024",
        },
        {
            "id": "unlock_512",
            "type": "bool",
            "default": True,
            "label": "解锁 1/512 超低功率档位",
            "description": "当关闭 1/1024 时单独保留 1/512 解锁（本地 M/Multi 与 2.4G 无线接收 0x5A 同步，段码屏清晰显示 2.7..1.0；开启 1/1024 时自动包含）",
            "filename_tag": {True: "512", False: "no512"},
        },
        {
            "id": "ui_redesign",
            "type": "bool",
            "default": True,
            "label": "段码屏 KEY 状态徽章指示（点亮主屏 C.Fn 图标）",
            "description": "实时监测独立密钥开关 F8 RAM[0x20000333]>=1 (On/Ar)，于 HT1621B 刷屏前自动点亮 C.Fn 徽章 (seg 8,3)，关闭密钥时熄灭",
            "filename_tag": "ui",
        },
        {
            "id": "overdrive_11",
            "type": "bool",
            "default": True,
            "label": "1.1/1 满放压榨档（本地 + 无线 RF 0xFE，安全拉长 1/1 脉宽不升压）",
            "description": "绝不改动电容充电高压，仅在 1/1 之上新增独立 1.1 档（绝不跳过 1/1），安全将满放脉宽从 5000/5600us 拉长至 8000/8600us（上限 5500->9000us），支持无线接收 RF 0xFE",
            "filename_tag": {False: "no11"},
        },
        dict(ext_8192.OVERDRIVE_LEVEL_OPTION),
        dict(ext_8192.UNLOCK_8192_OPTION),
    ],
}

# ---------------------------------------------------------------------------
# AD200 固件扩展地址常量（全部经真实反汇编确认，避开 vec[18] 与 .data 初始区）
# ---------------------------------------------------------------------------
_SEG_BUF = 0x200002CC
_SEG_SET = 0x0800C260
_DIGIT_DRAW = 0x080085E0
_HT_BL = 0x080088FC
_HT_WR = 0x08007B44

# Keil 8B 栈对齐填充区 0x20000333..0x20000337（由 __scatterload_zeroinit 冷启动自动清 0！）
_KEY_FLAG_ADDR = 0x20000333      # settings[7]: 独立 F8 KEY (0=OFF, 1=On, 2=Ar 抗重放)，EEPROM[0x27]
_OD11_FLAG_ADDR = 0x20000334     # 1 B: 1.1/1 独立超频标志 (0/1)，冷启动由 zeroinit 清 0
_EXT_GRP_ADDR = 0x20000335       # 1 B: 16 组真实组号 (1..16 -> A..F, 0..9)，EEPROM[0x2C]
_AR_RAM_ADDR = 0x20000FA0        # 64 B 抗重放状态块（MSP=0x20000738，安全位于 4 KB SRAM 内）
_NTTL_STATE_RAM = 0x20000FE0     # 4 B 多品牌 Native TTL 状态块 (+0=HDR,+1=WIRE,+2=MASK,+3=EFF，位于 4 KB SRAM 内)
_NTTL_CAVE_VA = 0x08008354       # 174 B 单调用者完全重复函数洞 (0x08008354 == 0x080053B0，仅 1 处调用 0x08005B58)
_NTTL_DUP_KEEP = 0x080053B0
_NTTL_DUP_CALLER = 0x08005B58

_HELPER56_VA = 0x080059C8
_M31_TABLE_VA = 0x080059D0       # Helper56 释放洞 (194 B, 放 8B 跳板 + 3*31*2 = 186 B)
_CAVE_VEC26_VA = 0x08003068      # vec[26..30] (20 B 未使用向量槽): grp_draw_helper
_CAVE_VEC37_VA = 0x08003094      # vec[37..47] (44 B 未使用向量槽): f8_disp_hook (36..44 B)
_CAVE_SCALE_VA = 0x08007D78      # KeyUp 重写释放尾部 (0x08007D78..0x08007DB2, 58 B): Scale_od_hook
_CAVE_RF_VA = 0x0800A740         # 原 186 B RF_Power_To_MP 梯子 (0x0800A740..0x0800A7FA)
_CAVE_DISP_VA = 0x0800A780       # RF 洞尾部 (0x0800A780..0x0800A7FA, 122 B): disp_hook
_CAVE_EE_VA = 0x0800A1AC         # 原 112 B EE_Load 校验梯子 (0x0800A1AC..0x0800A21C)
_CAVE_H56_VA = 0x0800A1D0        # EE 洞内 (32 B): helper56_31
_CAVE_H22_VA = 0x0800A1F0        # EE 洞内 (16 B): h22_clamp
_CAVE_GRPRX_VA = 0x0800A200      # EE 洞内 (28 B): grp_rx_helper
_CAVE_KD_SUB_VA = 0x08004378     # KeyDown 洞尾部 (0x08004378..0x080043E4, 108 B): od_sub + 3×grp hooks
_FEC_CAVE_VA = 0x080043E8        # KeyDown 死槽 (56 B): 压缩 FEC 步进 (52 B，含 20B 表 @0x08004408)
_FEC_TBL_VA = 0x08004408         # 19 合法 FEC 字节 + 尾 0x18 (20 B，KeyDown 与 EE_Load 共用)
_AR_CAVE3_VA = 0x080044A0        # 原 FEC 160 B 洞前 128 B: 抗重放 Cave 3 (ar_set_ch_core)
_DRAW_AR_VA = 0x08004520         # 原 FEC 洞尾 32 B 前 18 B: F8='Ar' 渲染 helper
_EE_M_TBL_VA = 0x08004534        # 原 FEC 洞尾 11 B: Multi_Hz/Times 合法表
_EE_VAL_VA = 0x0800A25E          # EE_Load 246 B 校验洞前 90 B: 压缩 Multi_Hz/Times/FEC 校验
_AR_CAVE2_VA = 0x0800A2B8        # EE_Load 校验洞后 156 B: 抗重放 Cave 2 (ar_rx_unpack)
_FONT_R_VA = 0x0800C4D2          # 7 段字库冗余槽 font[0x1E] (0xE9 -> 0x60 'r')
_CFN_F8_MAX_VA = 0x0800C62D      # cfn_max_table[7]: 0x01 -> 0x02 (OFF/On/Ar)

_FEC_VALID_19 = bytes([
    0xE8, 0xEB, 0xED, 0xF0, 0xF3, 0xF5, 0xF8, 0xFB, 0xFD,
    0x00, 0x03, 0x05, 0x08, 0x0B, 0x0D, 0x10, 0x13, 0x15, 0x18,
])
_MULTI_VALID_11 = bytes([25, 30, 35, 40, 45, 50, 60, 70, 80, 90, 99])

_M_TBL_ORIG_VA = 0x0800C67E      # 3 * 22 u16
_DISP_1024_DIGITS = bytes([0x27, 0x23, 0x20, 0x17, 0x13, 0x10, 0x07, 0x03, 0x00])

_LOW9_T101 = (
    (36, 39, 43, 46, 50, 54, 59, 63, 69),
    (50, 53, 57, 61, 65, 69, 74, 79, 85),
    (143, 143, 143, 143, 143, 143, 143, 151, 161),
)
_M22_ORIG = (
    (75, 81, 89, 98, 108, 118, 133, 149, 168, 195, 228, 261, 310, 371, 455, 550, 696, 880, 1150, 1666, 2500, 5000),
    (91, 98, 108, 117, 126, 138, 153, 171, 191, 215, 243, 276, 310, 356, 430, 520, 646, 830, 1100, 1566, 2500, 5000),
    (169, 177, 188, 205, 221, 237, 260, 281, 306, 340, 378, 426, 490, 546, 650, 800, 966, 1160, 1550, 2066, 3000, 5600),
)


def _pad4(code: bytearray) -> None:
    while len(code) % 4 != 0:
        code += fam.t_nop()


_ad200_orig_bytes = fam.OriginalDfu(DEVICE)


def _build_f8_disp_hook(ar_on: bool) -> bytes:
    """<=44 B @ 0x08003094 (vec[37..47]): C.Fn F8 (KEY) 渲染 OFF/On(/Ar)。"""
    a = _CAVE_VEC37_VA
    c = bytearray()
    c += fam.t_cmp_imm(0, 6)
    bne_chk7 = len(c); c += b"\x00\x00"
    c += fam.t_bx_lr()                                   # r0==6 -> 返回 0x08003E26 (F7 ID)
    chk7_va = a + len(c)
    c[bne_chk7:bne_chk7 + 2] = fam.t_bcond(a + bne_chk7, chk7_va, 0x1)
    c += fam.t_cmp_imm(0, 7)
    bne_pop = len(c); c += b"\x00\x00"
    c += fam.t_ldrb_imm(0, 5, 0)                         # edit_mode
    c += fam.t_cmp_imm(0, 1)
    bne_show = len(c); c += b"\x00\x00"
    c += fam.t_ldrb_imm(0, 6, 3)                         # blink phase
    c += fam.t_cmp_imm(0, 0)
    beq_pop = len(c); c += b"\x00\x00"
    show_va = a + len(c)
    c[bne_show:bne_show + 2] = fam.t_bcond(a + bne_show, show_va, 0x1)
    c += fam.t_ldrb_imm(0, 4, 7)                         # settings[7] = F8 KEY
    beq_ar = None
    if ar_on:
        c += fam.t_cmp_imm(0, 2)
        beq_ar = len(c); c += b"\x00\x00"
    ldr_fn = len(c); c += b"\x00\x00"                    # ldr r1, =0x08003FE7 (原版 On/OFF 渲染)
    c += struct.pack("<H", 0x4708)                       # bx r1
    if ar_on:
        ar_va = a + len(c)
        c[beq_ar:beq_ar + 2] = fam.t_bcond(a + beq_ar, ar_va, 0x0)
        c += fam.t_bl(a + len(c), _DRAW_AR_VA)           # 尾调用 draw_ar (含 pop {r3..r7,pc})
    pop_va = a + len(c)
    c[bne_pop:bne_pop + 2] = fam.t_bcond(a + bne_pop, pop_va, 0x1)
    c[beq_pop:beq_pop + 2] = fam.t_bcond(a + beq_pop, pop_va, 0x0)
    c += fam.t_pop(0xF8, pc=True)                        # pop {r3,r4,r5,r6,r7,pc}
    _pad4(c)
    lit_va = a + len(c)
    c += struct.pack("<I", 0x08003FE7)
    c[ldr_fn:ldr_fn + 2] = fam.t_ldr_lit(1, a + ldr_fn, lit_va)
    assert len(c) <= 44, len(c)
    return bytes(c)


def _build_fec_compact() -> bytes:
    """56 B @ 0x080043E8..0x0800441F: 压缩 KeyDown FEC 步进（保持 r3=0x0A 与 r4 完好，表于 0x08004408）。"""
    a = _FEC_CAVE_VA
    c = bytearray()
    c += fam.t_ldrb_imm(0, 4, 0x10)                      # +00 r0 = FEC
    adr_off = len(c); c += b"\x00\x00"                   # +02 adr r1, tbl
    c += fam.t_movs_imm(2, 0)                            # +04
    lp_va = a + len(c)
    c += fam.t_ldrb_reg(5, 1, 2)                         # +06 (不用 r3! 保 r3=0x0A)
    c += fam.t_cmp_rr(0, 5)                              # +08
    beq_hit = len(c); c += b"\x00\x00"                   # +0A
    c += fam.t_adds_imm8(2, 1)                           # +0C
    c += fam.t_cmp_imm(2, 19)                            # +0E
    c += fam.t_bcond(a + len(c), lp_va, 0x3)             # +10 blo .lp
    c += fam.t_mov(0, 6)                                 # +12 r0 = r6 (0)
    bn_st = len(c); c += b"\x00\x00"                     # +14
    hit_va = a + len(c)
    c[beq_hit:beq_hit + 2] = fam.t_bcond(a + beq_hit, hit_va, 0x0)
    c += fam.t_adds_imm8(2, 1)                           # +16
    c += fam.t_ldrb_reg(0, 1, 2)                         # +18
    st_va = a + len(c)
    c[bn_st:bn_st + 2] = fam.t_bn(a + bn_st, st_va)
    c += fam.t_strb_imm(0, 4, 0x10)                      # +1A
    c += fam.t_bn(a + len(c), 0x08004556)                # +1C
    _pad4(c)                                             # +1E -> 0x08004408
    assert a + len(c) == _FEC_TBL_VA, hex(a + len(c))
    c[adr_off:adr_off + 2] = fam.t_adr(1, a + adr_off, _FEC_TBL_VA)
    c += _FEC_VALID_19 + b"\x18"                         # 20 B
    assert len(c) <= 56, len(c)
    c += fam.t_nop() * ((56 - len(c)) // 2)
    return bytes(c)


def _build_draw_ar_and_mtbl() -> bytes:
    """32 B @ 0x08004520..0x0800453F: F8='Ar' 渲染 helper (18 B) + Multi_Hz/Times 合法表 (11 B @0x08004534)。"""
    a = _DRAW_AR_VA
    c = bytearray()
    c += fam.t_movs_imm(0, 0x0A)                         # 'A'
    c += fam.t_movs_imm(1, 7)                            # col 7
    c += fam.t_bl(a + len(c), _DIGIT_DRAW)
    c += fam.t_movs_imm(0, 0x1E)                         # 'r' (font[0x1E]=0x60)
    c += fam.t_movs_imm(1, 9)                            # col 9
    c += fam.t_bl(a + len(c), _DIGIT_DRAW)
    c += fam.t_pop(0xF8, pc=True)                        # pop {r3,r4,r5,r6,r7,pc}
    while a + len(c) < _EE_M_TBL_VA:
        c += fam.t_nop()
    assert a + len(c) == _EE_M_TBL_VA
    c += _MULTI_VALID_11                                 # 11 B
    while len(c) < 32:
        c += b"\x00"
    assert len(c) == 32
    return bytes(c)


def _build_ee_val_head() -> bytes:
    """90 B @ 0x0800A25E..0x0800A2B7: 压缩 EE_Load Multi_Hz/Times/FEC 校验，释放后 156 B 作 Cave 2。"""
    a = _EE_VAL_VA
    total = _AR_CAVE2_VA - _EE_VAL_VA
    assert total == 90
    c = bytearray()
    c += fam.t_ldr_lit(5, a + len(c), 0x0800A3E4)        # r5 = 0x20000035 (复用原池!)
    c += fam.t_movs_imm(4, 1)                            # r4 = 1
    c += fam.t_movs_imm(6, 1)                            # r6 = 1 (Multi 默认值)
    # 1) Multi_Hz (EEPROM[0x1E] -> [r5,#1]=0x20000036, 11 项表)
    c += fam.t_movs_imm(0, 0x1E)
    c += fam.t_bl(a + len(c), 0x0800500C)
    c += fam.t_movs_imm(1, 11)
    bl_chk1 = len(c); c += b"\x00\x00\x00\x00"
    c += fam.t_strb_imm(0, 5, 1)
    # 2) Multi_Times (EEPROM[0x1D] -> [r5,#0]=0x20000035, 10 项表)
    c += fam.t_movs_imm(0, 0x1D)
    c += fam.t_bl(a + len(c), 0x0800500C)
    c += fam.t_movs_imm(1, 10)
    bl_chk2 = len(c); c += b"\x00\x00\x00\x00"
    c += fam.t_strb_imm(0, 5, 0)
    # 3) FEC (EEPROM[0x1F] -> [r5,#0x0F]=0x20000044, 19 项表, 默认 0)
    c += fam.t_movs_imm(0, 0x1F)
    c += fam.t_bl(a + len(c), 0x0800500C)
    ldr_fec = len(c); c += b"\x00\x00"
    c += fam.t_movs_imm(1, 19)
    c += fam.t_movs_imm(6, 0)
    bl_scan = len(c); c += b"\x00\x00\x00\x00"
    c += fam.t_strb_imm(0, 5, 0x0F)
    c += fam.t_movs_imm(3, 0)                            # 保持 r3=0 给 0x0800A354
    c += fam.t_bn(a + len(c), 0x0800A354)
    # chk_m(r0=val, r1=len, r6=1)
    chk_m_va = a + len(c)
    c += fam.t_cmp_imm(0, 0)
    beq_miss = len(c); c += b"\x00\x00"
    c += fam.t_cmp_imm(0, 20)
    bls_hit = len(c); c += b"\x00\x00"
    ldr_mtbl = len(c); c += b"\x00\x00"
    # scan(r0=val, r1=len, r2=tbl, r6=default)
    scan_va = a + len(c)
    c += fam.t_subs_imm8(1, 1)
    bmi_miss = len(c); c += b"\x00\x00"
    c += fam.t_ldrb_reg(3, 2, 1)
    c += fam.t_cmp_rr(0, 3)
    c += fam.t_bcond(a + len(c), scan_va, 0x1)           # bne scan
    hit_va = a + len(c)
    c += fam.t_bx_lr()
    miss_va = a + len(c)
    c += fam.t_mov(0, 6)
    c += fam.t_bx_lr()
    while (a + len(c)) % 4 != 0:
        c += fam.t_nop()
    lit_fec = a + len(c); c += struct.pack("<I", _FEC_TBL_VA)
    lit_mtbl = a + len(c); c += struct.pack("<I", _EE_M_TBL_VA)
    c[bl_chk1:bl_chk1 + 4] = fam.t_bl(a + bl_chk1, chk_m_va)
    c[bl_chk2:bl_chk2 + 4] = fam.t_bl(a + bl_chk2, chk_m_va)
    c[bl_scan:bl_scan + 4] = fam.t_bl(a + bl_scan, scan_va)
    c[beq_miss:beq_miss + 2] = fam.t_bcond(a + beq_miss, miss_va, 0x0)
    c[bls_hit:bls_hit + 2] = fam.t_bcond(a + bls_hit, hit_va, 0x9)
    c[bmi_miss:bmi_miss + 2] = fam.t_bcond(a + bmi_miss, miss_va, 0x4)
    c[ldr_fec:ldr_fec + 2] = fam.t_ldr_lit(2, a + ldr_fec, lit_fec)
    c[ldr_mtbl:ldr_mtbl + 2] = fam.t_ldr_lit(2, a + ldr_mtbl, lit_mtbl)
    assert len(c) == total, (len(c), total)
    return bytes(c)


def _build_grp_draw_helper() -> bytes:
    """<=20 B @ 0x08003068 (vec[26..30]): Draw_Group 读取 EXT_GRP 映射至 0x0A..0x0F(A..F)/0..9。"""
    a = _CAVE_VEC26_VA
    c = bytearray()
    ldr_ext = len(c); c += b"\x00\x00"
    c += fam.t_ldrb_imm(0, 0, 0)
    c += fam.t_cmp_imm(0, 0)
    bne_ok = len(c); c += b"\x00\x00"
    c += fam.t_mov(0, 4)                                 # 若 EXT_GRP==0 回退 r4
    ok_va = a + len(c)
    c[bne_ok:bne_ok + 2] = fam.t_bcond(a + bne_ok, ok_va, 0x1)
    c += fam.t_adds_imm8(0, 9)                           # 1..6->10..15(A..F), 7..16->16..25(&0xF=0..9)
    c += fam.t_uxtb(0, 0)
    c += fam.t_bx_lr()
    _pad4(c)
    lit_va = a + len(c)
    c += struct.pack("<I", _EXT_GRP_ADDR)
    c[ldr_ext:ldr_ext + 2] = fam.t_ldr_lit(0, a + ldr_ext, lit_va)
    assert len(c) <= 20, len(c)
    return bytes(c)


def _build_grp_rx_helper() -> bytes:
    """<=28 B @ 0x0800A200: 2.4G 0xA9 接收组别匹配 (EXT_GRP+9)&0xF -> A..F=0x0A..0x0F, 0..9=0x00..0x09。"""
    a = _CAVE_GRPRX_VA
    c = bytearray()
    ldr_ext = len(c); c += b"\x00\x00"
    c += fam.t_ldrb_imm(3, 3, 0)
    c += fam.t_cmp_imm(3, 0)
    bne_ok = len(c); c += b"\x00\x00"
    c += fam.t_mov(3, 6)
    ok_va = a + len(c)
    c[bne_ok:bne_ok + 2] = fam.t_bcond(a + bne_ok, ok_va, 0x1)
    c += fam.t_adds_imm8(3, 9)
    c += fam.t_lsls(3, 3, 28)
    c += fam.t_lsrs(3, 3, 28)
    c += fam.t_bx_lr()
    _pad4(c)
    lit_va = a + len(c)
    c += struct.pack("<I", _EXT_GRP_ADDR)
    c[ldr_ext:ldr_ext + 2] = fam.t_ldr_lit(3, a + ldr_ext, lit_va)
    assert len(c) <= 28, len(c)
    return bytes(c)


def _build_kd_sub_bundle(od_on: bool) -> tuple[bytes, int | None, int, int, int]:
    """<=100 B @ 0x08004380..0x080043E4: 共享字面量打包 od_sub + grp_cycle + grp_eeload + grp_eesave。"""
    a = _CAVE_KD_SUB_VA
    c = bytearray()
    od_va: int | None = None
    ldr_base_offs: list[tuple[int, int]] = []

    if od_on:
        # 1) od_sub (24 B): KeyDown 清 OD11；若 r2==0 且原 OD11==1 则返回 r3=1 (1.1->1/1 不减档)
        od_va = a + len(c)
        c += fam.t_push(1 << 0, lr=True)
        ldr_base_offs.append((len(c), 3)); c += b"\x00\x00"  # ldr r3, =0x20000334
        c += fam.t_ldrb_imm(0, 3, 0)
        c += fam.t_cmp_imm(0, 1)
        bne_r0 = len(c); c += b"\x00\x00"
        c += fam.t_movs_imm(0, 0)
        c += fam.t_strb_imm(0, 3, 0)                         # OD11 = 0
        c += fam.t_cmp_imm(2, 0)
        bne_r0b = len(c); c += b"\x00\x00"
        c += fam.t_movs_imm(3, 1)
        c += fam.t_pop(1 << 0, pc=True)
        r0_va = a + len(c)
        c[bne_r0:bne_r0 + 2] = fam.t_bcond(a + bne_r0, r0_va, 0x1)
        c[bne_r0b:bne_r0b + 2] = fam.t_bcond(a + bne_r0b, r0_va, 0x1)
        c += fam.t_movs_imm(3, 0)
        c += fam.t_pop(1 << 0, pc=True)

    # 2) grp_cycle_hook (由 0x08005BA0 GR 键调用，r0=0x20000034, r1=0)
    cyc_va = a + len(c)
    ldr_base_offs.append((len(c), 3)); c += b"\x00\x00"      # ldr r3, =0x20000334
    c += fam.t_ldrb_imm(2, 3, 1)                             # [0x20000335] = EXT_GRP
    c += fam.t_cmp_imm(2, 0)
    bne_inc = len(c); c += b"\x00\x00"
    c += fam.t_movs_imm(2, 1)
    inc_va = a + len(c)
    c[bne_inc:bne_inc + 2] = fam.t_bcond(a + bne_inc, inc_va, 0x1)
    c += fam.t_adds_ri(2, 2, 1)
    c += fam.t_cmp_imm(2, 16)
    bls_ok = len(c); c += b"\x00\x00"
    c += fam.t_movs_imm(2, 1)
    ok_va = a + len(c)
    c[bls_ok:bls_ok + 2] = fam.t_bcond(a + bls_ok, ok_va, 0x9)
    c += fam.t_strb_imm(2, 3, 1)                             # EXT_GRP = 1..16
    c += fam.t_cmp_imm(2, 5)
    bls_sl = len(c); c += b"\x00\x00"
    c += fam.t_movs_imm(2, 1)
    sl_va = a + len(c)
    c[bls_sl:bls_sl + 2] = fam.t_bcond(a + bls_sl, sl_va, 0x9)
    c += fam.t_strb_imm(2, 0, 0x15)                          # RAM[0x20000049] = 1..5
    c += fam.t_bx_lr()

    # 3) grp_eeload_hook (由 0x0800A3BA 调用，r0=EEPROM[0x2C], r1=0x20000049)
    eel_va = a + len(c)
    c += fam.t_cmp_imm(0, 16)
    bhi_edef = len(c); c += b"\x00\x00"
    c += fam.t_cmp_imm(0, 0)
    bne_eok = len(c); c += b"\x00\x00"
    edef_va = a + len(c)
    c[bhi_edef:bhi_edef + 2] = fam.t_bcond(a + bhi_edef, edef_va, 0x8)
    c += fam.t_movs_imm(0, 1)
    eok_va = a + len(c)
    c[bne_eok:bne_eok + 2] = fam.t_bcond(a + bne_eok, eok_va, 0x1)
    ldr_base_offs.append((len(c), 2)); c += b"\x00\x00"      # ldr r2, =0x20000334
    c += fam.t_strb_imm(0, 2, 1)                             # EXT_GRP = 1..16
    c += fam.t_cmp_imm(0, 5)
    bls_esl = len(c); c += b"\x00\x00"
    c += fam.t_movs_imm(0, 1)
    esl_va = a + len(c)
    c[bls_esl:bls_esl + 2] = fam.t_bcond(a + bls_esl, esl_va, 0x9)
    c += fam.t_strb_imm(0, 1, 0)                             # RAM[0x20000049] = 1..5
    c += fam.t_bx_lr()

    # 4) grp_eesave_hook (由 0x0800AFBC 调用，返回 r1 = 要存入 EEPROM[0x2C] 的值，保 r0)
    ees_va = a + len(c)
    ldr_g49 = len(c); c += b"\x00\x00"                       # ldr r1, =0x20000049
    c += fam.t_ldrb_imm(1, 1, 0)
    c += fam.t_cmp_imm(1, 0)
    beq_sret = len(c); c += b"\x00\x00"
    ldr_base_offs.append((len(c), 2)); c += b"\x00\x00"      # ldr r2, =0x20000334
    c += fam.t_ldrb_imm(2, 2, 1)                             # EXT_GRP
    c += fam.t_cmp_imm(2, 0)
    beq_sret2 = len(c); c += b"\x00\x00"
    c += fam.t_mov(1, 2)
    sret_va = a + len(c)
    c[beq_sret:beq_sret + 2] = fam.t_bcond(a + beq_sret, sret_va, 0x0)
    c[beq_sret2:beq_sret2 + 2] = fam.t_bcond(a + beq_sret2, sret_va, 0x0)
    c += fam.t_bx_lr()

    _pad4(c)
    base_lit_va = a + len(c)
    c += struct.pack("<I", _OD11_FLAG_ADDR)                  # +0=OD11, +1=EXT_GRP
    g49_lit_va = a + len(c)
    c += struct.pack("<I", 0x20000049)

    for off, reg in ldr_base_offs:
        c[off:off + 2] = fam.t_ldr_lit(reg, a + off, base_lit_va)
    c[ldr_g49:ldr_g49 + 2] = fam.t_ldr_lit(1, a + ldr_g49, g49_lit_va)

    assert len(c) <= 0x080043E4 - _CAVE_KD_SUB_VA, len(c)
    return bytes(c), od_va, cyc_va, eel_va, ees_va


def _build_rf_power_fn(max_rf: int, od_on: bool) -> bytes:
    """<=64 B @ 0x0800A740: RF_Power_To_MP(r0=rf_code)，支持 0..max_rf(0x46/0x5A/0x64) + 0xFF + 0xFE(1.1/1)。"""
    a = _CAVE_RF_VA
    c = bytearray()
    ldr_od = len(c); c += b"\x00\x00"                        # ldr r2, =_OD11_FLAG_ADDR
    c += fam.t_movs_imm(1, 0)
    c += fam.t_strb_imm(1, 2, 0)                             # 默认清 OD11=0
    c += fam.t_cmp_imm(0, 0xFF)
    beq_ret = len(c); c += b"\x00\x00"
    c += fam.t_cmp_imm(0, 0xFE)
    bne_norm = len(c); c += b"\x00\x00"
    if od_on:
        c += fam.t_movs_imm(1, 1)
        c += fam.t_strb_imm(1, 2, 0)                         # RF 0xFE -> OD11=1
    c += fam.t_movs_imm(0, 0)                                # mp = 0x00 (1/1)
    c += fam.t_bx_lr()
    norm_va = a + len(c)
    c[bne_norm:bne_norm + 2] = fam.t_bcond(a + bne_norm, norm_va, 0x1)
    c += fam.t_cmp_imm(0, max_rf)
    bls_ok = len(c); c += b"\x00\x00"
    c += fam.t_movs_imm(0, max_rf)
    ok_va = a + len(c)
    c[bls_ok:bls_ok + 2] = fam.t_bcond(a + bls_ok, ok_va, 0x9)
    c += fam.t_movs_imm(1, 3)
    c += fam.t_muls(0, 1)
    c += fam.t_adds_imm8(0, 1)
    ldr_cccd = len(c); c += b"\x00\x00"
    c += fam.t_muls(0, 1)
    c += fam.t_lsrs(0, 0, 19)                                # idx = (r0*3+1)//10
    c += fam.t_lsls(0, 0, 3)
    ldr_aaab = len(c); c += b"\x00\x00"
    c += fam.t_muls(0, 1)
    c += fam.t_lsrs(0, 0, 17)                                # (idx*8)//3
    ret_va = a + len(c)
    c[beq_ret:beq_ret + 2] = fam.t_bcond(a + beq_ret, ret_va, 0x0)
    c += fam.t_bx_lr()
    _pad4(c)
    od_lit = a + len(c); c += struct.pack("<I", _OD11_FLAG_ADDR)
    cccd_lit = a + len(c); c += struct.pack("<I", 0x0000CCCD)
    aaab_lit = a + len(c); c += struct.pack("<I", 0x0000AAAB)
    c[ldr_od:ldr_od + 2] = fam.t_ldr_lit(2, a + ldr_od, od_lit)
    c[ldr_cccd:ldr_cccd + 2] = fam.t_ldr_lit(1, a + ldr_cccd, cccd_lit)
    c[ldr_aaab:ldr_aaab + 2] = fam.t_ldr_lit(1, a + ldr_aaab, aaab_lit)
    assert len(c) <= _CAVE_DISP_VA - _CAVE_RF_VA, len(c)
    return bytes(c)


def _build_disp_hook(max_mp: int, od_on: bool) -> bytes:
    """于 0x0800A780 (<=122 B) 生成 M_disp/Multi_disp 显示扩展 hook（支持 1/512 2.7..1.0 / 1/1024 2.7..0.0）。"""
    a = _CAVE_DISP_VA
    has_low = max_mp > 0x38
    code = bytearray()
    code += fam.t_push(1 << 4, lr=True)
    bne_chk_off = None
    beq_oem0_off = None
    ldr_od_off = None
    b_draw_off = None
    bls_oem_off = None

    if od_on:
        code += fam.t_cmp_imm(0, 0)
        bne_chk_off = len(code); code += b"\x00\x00"
        ldr_od_off = len(code); code += b"\x00\x00"
        code += fam.t_ldrb_imm(1, 1, 0)
        code += fam.t_cmp_imm(1, 1)
        beq_oem0_off = len(code); code += b"\x00\x00"
        code += fam.t_movs_imm(4, 0x11)                  # 1.1
        b_draw_off = len(code); code += b"\x00\x00"

    chk1024_va = a + len(code)
    if has_low:
        code += fam.t_cmp_imm(0, 0x38)
        bls_oem_off = len(code); code += b"\x00\x00"
        code += fam.t_cmp_imm(0, max_mp)
        bls_in_off = len(code); code += b"\x00\x00"
        code += fam.t_movs_imm(0, max_mp)
        in_va = a + len(code)
        code[bls_in_off:bls_in_off + 2] = fam.t_bcond(a + bls_in_off, in_va, 0x9)
        code += fam.t_subs_imm8(0, 0x38)
        code += fam.t_lsls(1, 0, 1)
        code += fam.t_adds_rr(0, 0, 1)
        code += fam.t_adds_imm8(0, 2)
        code += fam.t_lsrs(0, 0, 3)
        code += fam.t_subs_imm8(0, 1)
        adr_off = len(code); code += b"\x00\x00"
        code += fam.t_ldrb_reg(4, 1, 0)
    else:
        b_oem_off = len(code); code += b"\x00\x00"

    draw_va = a + len(code)
    code += fam.t_lsrs(0, 4, 4)
    code += fam.t_movs_imm(1, 0x10)
    code += fam.t_bl(a + len(code), _DIGIT_DRAW)
    code += fam.t_movs_imm(1, 0x11)
    code += fam.t_movs_imm(0, 3)
    code += fam.t_bl(a + len(code), _SEG_SET)
    code += fam.t_movs_imm(0, 0x0F)
    code += fam.t_ands(0, 4)
    code += fam.t_movs_imm(1, 0x12)
    code += fam.t_bl(a + len(code), _DIGIT_DRAW)
    code += fam.t_movs_imm(0, 1)
    code += fam.t_pop(1 << 4, pc=True)

    oem_va = a + len(code)
    code += fam.t_movs_imm(1, 0x16)
    code += fam.t_movs_imm(0, 0)
    code += fam.t_bl(a + len(code), _SEG_SET)
    code += fam.t_movs_imm(0, 0)
    code += fam.t_pop(1 << 4, pc=True)

    if has_low or od_on:
        _pad4(code)
    if od_on:
        od_lit_va = a + len(code)
        code += struct.pack("<I", _OD11_FLAG_ADDR)
        code[ldr_od_off:ldr_od_off + 2] = fam.t_ldr_lit(1, a + ldr_od_off, od_lit_va)
    if has_low:
        tbl_va = a + len(code)
        code += _DISP_1024_DIGITS
        if len(code) % 2 != 0:
            code += b"\x00"
        adr_pc = (a + adr_off + 4) & ~3
        assert (tbl_va - adr_pc) % 4 == 0
        code[adr_off:adr_off + 2] = struct.pack("<H", 0xA100 | ((tbl_va - adr_pc) // 4))
    else:
        code[b_oem_off:b_oem_off + 2] = fam.t_bn(a + b_oem_off, oem_va)

    if bne_chk_off is not None:
        code[bne_chk_off:bne_chk_off + 2] = fam.t_bcond(a + bne_chk_off, chk1024_va, 0x1)
    if beq_oem0_off is not None:
        code[beq_oem0_off:beq_oem0_off + 2] = fam.t_bcond(a + beq_oem0_off, oem_va, 0x1)
    if b_draw_off is not None:
        code[b_draw_off:b_draw_off + 2] = fam.t_bn(a + b_draw_off, draw_va)
    if bls_oem_off is not None:
        code[bls_oem_off:bls_oem_off + 2] = fam.t_bcond(a + bls_oem_off, oem_va, 0x9)

    assert len(code) <= 0x0800A7FA - _CAVE_DISP_VA, len(code)
    return bytes(code)


def _build_helper56_31() -> bytes:
    """28 B @ 0x0800A1D4: 将 m_power(0x50..0x00) 映射至 0..30 并写入 RAM[0x20000072]。"""
    a = _CAVE_H56_VA
    code = bytearray()
    code += fam.t_cmp_imm(0, 0x50)
    bls_ok_off = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(0, 0)
    b_st_off = len(code); code += b"\x00\x00"
    ok_va = a + len(code)
    code += fam.t_movs_imm(1, 0x50)
    code += fam.t_subs_rr(0, 1, 0)
    code += fam.t_lsls(1, 0, 1)
    code += fam.t_adds_rr(0, 0, 1)
    code += fam.t_adds_imm8(0, 1)
    code += fam.t_lsrs(0, 0, 3)
    st_va = a + len(code)
    ldr_off = len(code); code += b"\x00\x00"
    code += fam.t_strb_imm(0, 1, 0)
    code += fam.t_bx_lr()
    _pad4(code)
    lit_va = a + len(code)
    code += struct.pack("<I", 0x20000072)
    code[bls_ok_off:bls_ok_off + 2] = fam.t_bcond(a + bls_ok_off, ok_va, 0x9)
    code[b_st_off:b_st_off + 2] = fam.t_bn(a + b_st_off, st_va)
    code[ldr_off:ldr_off + 2] = fam.t_ldr_lit(1, a + ldr_off, lit_va)
    assert len(code) <= 32, len(code)
    return bytes(code)


def _build_h22_clamp() -> bytes:
    """16 B @ 0x0800A1F0: 为读取 22 档表(H22/CC42)的 8 处调用者将 0..30 钳回 0..21。"""
    a = _CAVE_H22_VA
    code = bytearray()
    code += fam.t_push(0, lr=True)
    code += fam.t_bl(a + len(code), _CAVE_H56_VA)
    code += fam.t_subs_imm8(0, 9)
    bhs_ok_off = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(0, 0)
    ok_va = a + len(code)
    code += fam.t_strb_imm(0, 1, 0)
    code += fam.t_pop(0, pc=True)
    code[bhs_ok_off:bhs_ok_off + 2] = fam.t_bcond(a + bhs_ok_off, ok_va, 0x2)
    assert len(code) == 16, len(code)
    return bytes(code)


def _build_m31_table() -> bytes:
    """由原版 T101 低脉冲与原版 M_tbl[0..21] 拼接 3 组灯头 x 31 档 (186 B)。"""
    out = bytearray()
    for head in range(3):
        row = list(_LOW9_T101[head]) + list(_M22_ORIG[head])
        assert len(row) == 31 and all(row[i] <= row[i + 1] for i in range(30))
        out += struct.pack("<31H", *row)
    assert len(out) == 186
    return bytes(out)


def _build_scale_od_hook() -> bytes:
    """<=58 B @ 0x08007D78: 0x0800A71E hook，仅 M 模式下 OD11_FLAG==1 且 1/1 原脉宽(>=4992) +3000us。"""
    a = _CAVE_SCALE_VA
    code = bytearray()
    code += fam.t_movs_imm(3, 0x4E)
    code += fam.t_lsls(3, 3, 6)                          # r3 = 4992
    code += fam.t_cmp_rr(0, 3)
    blo_done_off = len(code); code += b"\x00\x00"
    ldr_od = len(code); code += b"\x00\x00"
    code += fam.t_ldrb_imm(3, 3, 0)
    code += fam.t_cmp_imm(3, 1)
    bne_done1_off = len(code); code += b"\x00\x00"
    ldr_mode = len(code); code += b"\x00\x00"
    code += fam.t_ldrb_imm(3, 3, 0)
    code += fam.t_lsls(3, 3, 0x1E)
    code += fam.t_lsrs(3, 3, 0x1E)
    code += fam.t_cmp_imm(3, 1)
    bne_done2_off = len(code); code += b"\x00\x00"
    ldr_add = len(code); code += b"\x00\x00"
    code += fam.t_adds_rr(0, 0, 3)
    done_va = a + len(code)
    code += fam.t_mov(3, 0)
    code += fam.t_cmp_rr(1, 2)
    code += fam.t_bx_lr()
    _pad4(code)
    od_va = a + len(code); code += struct.pack("<I", _OD11_FLAG_ADDR)
    mode_va = a + len(code); code += struct.pack("<I", 0x2000003F)
    add_va = a + len(code); code += struct.pack("<I", 3000)
    code[blo_done_off:blo_done_off + 2] = fam.t_bcond(a + blo_done_off, done_va, 0x3)
    code[bne_done1_off:bne_done1_off + 2] = fam.t_bcond(a + bne_done1_off, done_va, 0x1)
    code[bne_done2_off:bne_done2_off + 2] = fam.t_bcond(a + bne_done2_off, done_va, 0x1)
    code[ldr_od:ldr_od + 2] = fam.t_ldr_lit(3, a + ldr_od, od_va)
    code[ldr_mode:ldr_mode + 2] = fam.t_ldr_lit(3, a + ldr_mode, mode_va)
    code[ldr_add:ldr_add + 2] = fam.t_ldr_lit(3, a + ldr_add, add_va)
    assert len(code) <= 58, len(code)
    return bytes(code)


def _build_keydown_step(pad_to: int, od_sub_va: int | None = None) -> bytes:
    """0x08004348 (56 B) 压缩算术步进：支持 0x00..r6 并维持 1.1->1/1->9.7 顺序。"""
    a = 0x08004348
    code = bytearray()
    if od_sub_va is not None:
        code += fam.t_bl(a + len(code), od_sub_va)
        code += fam.t_cmp_imm(3, 1)
        beq_exit_off = len(code); code += b"\x00\x00"
    code += fam.t_cmp_rr(2, 6)
    bhs_clamp_off = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(3, 7)
    code += fam.t_ands(3, 2)
    beq_plus2_off = len(code); code += b"\x00\x00"
    code += fam.t_adds_imm8(2, 3)
    b_chk_off = len(code); code += b"\x00\x00"
    plus2_va = a + len(code)
    code += fam.t_adds_imm8(2, 2)
    chk_va = a + len(code)
    code += fam.t_cmp_rr(2, 6)
    bls_store_off = len(code); code += b"\x00\x00"
    clamp_va = a + len(code)
    code += fam.t_mov(2, 6)
    store_va = a + len(code)
    code += fam.t_strb_reg(2, 1, 0)
    code += fam.t_movs_imm(3, 7)
    code += fam.t_ands(3, 2)
    bne_exit_off = len(code); code += b"\x00\x00"
    code += fam.t_strb_reg(2, 7, 0)
    exit_va = a + len(code)
    code += fam.t_bn(a + len(code), 0x08004556)
    if od_sub_va is not None:
        code[beq_exit_off:beq_exit_off + 2] = fam.t_bcond(a + beq_exit_off, exit_va, 0x0)
    code[bhs_clamp_off:bhs_clamp_off + 2] = fam.t_bcond(a + bhs_clamp_off, clamp_va, 0x2)
    code[beq_plus2_off:beq_plus2_off + 2] = fam.t_bcond(a + beq_plus2_off, plus2_va, 0x0)
    code[b_chk_off:b_chk_off + 2] = fam.t_bn(a + b_chk_off, chk_va)
    code[bls_store_off:bls_store_off + 2] = fam.t_bcond(a + bls_store_off, store_va, 0x9)
    code[bne_exit_off:bne_exit_off + 2] = fam.t_bcond(a + bne_exit_off, exit_va, 0x1)
    assert len(code) <= pad_to, len(code)
    code += fam.t_nop() * ((pad_to - len(code)) // 2)
    return bytes(code)


def _build_keydown_multi(pad_to: int) -> bytes:
    a = 0x08004428
    code = bytearray()
    code += fam.t_adds_imm8(2, 8)
    code += fam.t_cmp_imm(2, 0x10)
    bhs_1_off = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(2, 0x10)
    ok1_va = a + len(code)
    code += fam.t_cmp_rr(2, 6)
    bls_2_off = len(code); code += b"\x00\x00"
    code += fam.t_mov(2, 6)
    ok2_va = a + len(code)
    code += fam.t_strb_reg(2, 0, 1)
    code += fam.t_bn(a + len(code), 0x08004556)
    code[bhs_1_off:bhs_1_off + 2] = fam.t_bcond(a + bhs_1_off, ok1_va, 0x2)
    code[bls_2_off:bls_2_off + 2] = fam.t_bcond(a + bls_2_off, ok2_va, 0x9)
    assert len(code) <= pad_to
    code += fam.t_nop() * ((pad_to - len(code)) // 2)
    return bytes(code)


def _build_keyup_step(pad_to: int, max_mp: int = 0x50, od_on: bool = True) -> bytes:
    a = 0x08007D14
    code = bytearray()
    code += fam.t_cmp_imm(2, 0)
    if od_on:
        beq_od_off = len(code); code += b"\x00\x00"
    else:
        beq_both_off = len(code); code += b"\x00\x00"
    code += fam.t_cmp_imm(2, max_mp)
    bls_ok_off = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(2, max_mp)
    b_both_off = len(code); code += b"\x00\x00"
    ok_va = a + len(code)
    if od_on:
        ldr_od0 = len(code); code += b"\x00\x00"
        code += fam.t_push(1 << 0)
        code += fam.t_movs_imm(0, 0)
        code += fam.t_strb_imm(0, 3, 0)
        code += fam.t_pop(1 << 0)
    code += fam.t_movs_imm(3, 7)
    code += fam.t_ands(3, 2)
    code += fam.t_cmp_imm(3, 2)
    beq_sub2_off = len(code); code += b"\x00\x00"
    code += fam.t_cmp_imm(2, 3)
    bhs_sub3_off = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(2, 0)
    b_both2_off = len(code); code += b"\x00\x00"
    sub3_va = a + len(code)
    code += fam.t_subs_imm8(2, 3)
    b_chk_off = len(code); code += b"\x00\x00"
    sub2_va = a + len(code)
    code += fam.t_subs_imm8(2, 2)
    chk_va = a + len(code)
    code += fam.t_strb_reg(2, 1, 0)
    code += fam.t_movs_imm(3, 7)
    code += fam.t_ands(3, 2)
    bne_exit_off = len(code); code += b"\x00\x00"
    both_va = a + len(code)
    code += fam.t_strb_reg(2, 1, 0)
    code += fam.t_strb_reg(2, 7, 0)
    exit_va = a + len(code)
    code += fam.t_bn(a + len(code), 0x08007F24)
    if od_on:
        od_va = a + len(code)
        ldr_od1 = len(code); code += b"\x00\x00"
        code += fam.t_movs_imm(2, 1)
        code += fam.t_strb_imm(2, 3, 0)
        code += fam.t_bn(a + len(code), 0x08007F24)
        _pad4(code)
        lit_od_va = a + len(code)
        code += struct.pack("<I", _OD11_FLAG_ADDR)
        code[beq_od_off:beq_od_off + 2] = fam.t_bcond(a + beq_od_off, od_va, 0x0)
        code[ldr_od0:ldr_od0 + 2] = fam.t_ldr_lit(3, a + ldr_od0, lit_od_va)
        code[ldr_od1:ldr_od1 + 2] = fam.t_ldr_lit(3, a + ldr_od1, lit_od_va)
    else:
        code[beq_both_off:beq_both_off + 2] = fam.t_bcond(a + beq_both_off, both_va, 0x0)
    code[bls_ok_off:bls_ok_off + 2] = fam.t_bcond(a + bls_ok_off, ok_va, 0x9)
    code[b_both_off:b_both_off + 2] = fam.t_bn(a + b_both_off, both_va)
    code[beq_sub2_off:beq_sub2_off + 2] = fam.t_bcond(a + beq_sub2_off, sub2_va, 0x0)
    code[bhs_sub3_off:bhs_sub3_off + 2] = fam.t_bcond(a + bhs_sub3_off, sub3_va, 0x2)
    code[b_both2_off:b_both2_off + 2] = fam.t_bn(a + b_both2_off, both_va)
    code[b_chk_off:b_chk_off + 2] = fam.t_bn(a + b_chk_off, chk_va)
    code[bne_exit_off:bne_exit_off + 2] = fam.t_bcond(a + bne_exit_off, exit_va, 0x1)
    assert len(code) <= pad_to, len(code)
    code += fam.t_nop() * ((pad_to - len(code)) // 2)
    return bytes(code)


def _build_keyup_multi(pad_to: int, max_mp: int = 0x50) -> bytes:
    a = 0x08007DF6
    code = bytearray()
    code += fam.t_cmp_imm(2, 0x18)
    bls_min_off = len(code); code += b"\x00\x00"
    code += fam.t_subs_imm8(2, 8)
    b_chk_off = len(code); code += b"\x00\x00"
    min_va = a + len(code)
    code += fam.t_movs_imm(2, 0x10)
    chk_va = a + len(code)
    code += fam.t_cmp_imm(2, max_mp)
    bls_st_off = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(2, max_mp)
    st_va = a + len(code)
    code += fam.t_strb_reg(2, 0, 1)
    code += fam.t_bn(a + len(code), 0x08007F24)
    code[bls_min_off:bls_min_off + 2] = fam.t_bcond(a + bls_min_off, min_va, 0x9)
    code[b_chk_off:b_chk_off + 2] = fam.t_bn(a + b_chk_off, chk_va)
    code[bls_st_off:bls_st_off + 2] = fam.t_bcond(a + bls_st_off, st_va, 0x9)
    assert len(code) <= pad_to
    code += fam.t_nop() * ((pad_to - len(code)) // 2)
    return bytes(code)


def _build_eeload_chk(pad_to: int, max_mp: int) -> bytes:
    a = _CAVE_EE_VA
    code = bytearray()
    code += fam.t_cmp_imm(0, max_mp)
    bhi_bad_off = len(code); code += b"\x00\x00"
    code += fam.t_movs_imm(1, 7)
    code += fam.t_ands(1, 0)
    beq_good_off = len(code); code += b"\x00\x00"
    code += fam.t_cmp_imm(1, 2)
    beq_good2_off = len(code); code += b"\x00\x00"
    code += fam.t_cmp_imm(1, 5)
    beq_good3_off = len(code); code += b"\x00\x00"
    bad_va = a + len(code)
    code += fam.t_strb_reg(4, 5, 2)
    code += fam.t_strb_reg(4, 6, 2)
    good_va = _CAVE_EE_VA + 112                          # 0x0800A21C
    code += fam.t_bn(a + len(code), good_va)
    code[bhi_bad_off:bhi_bad_off + 2] = fam.t_bcond(a + bhi_bad_off, bad_va, 0x8)
    for o in (beq_good_off, beq_good2_off, beq_good3_off):
        code[o:o + 2] = fam.t_bcond(a + o, good_va, 0x0)
    assert len(code) <= pad_to, len(code)
    code += fam.t_nop() * ((pad_to - len(code)) // 2)
    return bytes(code)


def _ad200_extra_patches(spec: fam.ModelSpec, norm_opts: dict) -> list[tuple[int, bytes, bytes, str]]:
    u1024 = bool(norm_opts.get("unlock_1024"))
    u512 = u1024 or bool(norm_opts.get("unlock_512"))
    max_mp = 0x50 if u1024 else (0x48 if u512 else 0x38)
    max_rf = 0x64 if u1024 else (0x5A if u512 else 0x46)
    multi_ee_max = 0x0A if u1024 else (0x09 if u512 else 0x07)
    tier_tag = "unlock_1024" if u1024 else ("unlock_512" if u512 else "stock")
    ui_on = bool(norm_opts.get("ui_redesign"))
    od_on = bool(norm_opts.get("overdrive_11"))
    ar_on = bool(norm_opts.get("anti_replay", True))
    out: list[tuple[int, bytes, bytes, str]] = []

    # 1) 独立 C.Fn F8 (KEY) 菜单扩展 (7->8 项，EEPROM[0x27]，恢复原版 F6 t.1)
    out.append((0x080042E8, b"\x06\x20", b"\x07\x20", "cfn_f8: KeyDown C.Fn 项数回绕 6->7 (新增 F8 KEY)"))
    out.append((0x08007CBC, b"\x06\x28", b"\x07\x28", "cfn_f8: KeyUp C.Fn 项数上限 6->7 (新增 F8 KEY)"))
    out.append((0x0800A372, b"\x07\x2a", b"\x08\x2a", "cfn_f8: EE_Load 循环扩展 7->8 (加载 settings[7] <- EEPROM[0x27])"))
    out.append((0x0800AF8A, b"\x07\x2c", b"\x08\x2c", "cfn_f8: EE_Save 循环扩展 7->8 (保存 settings[7] -> EEPROM[0x27])"))

    if ar_on:
        out.append((_CFN_F8_MAX_VA, b"\x01", b"\x02", "ar_cfn: C.Fn F8 上限 1->2 (OFF/On/Ar 三态)"))
        out.append((_FONT_R_VA, b"\xe9", b"\x60", "ar_cfn: 7 段字库冗余槽 font[0x1E] -> 'r' (0x60，用于 F8 显示 'Ar')"))
        out.append((0x080043E4, b"\x5c\xe0", fam.t_bn(0x080043E4, _FEC_CAVE_VA),
                    "ar_cave: KeyDown FEC 分支转接至死槽 0x080043E8 压缩版，腾出 160 B Cave 3"))
        fec_blob = _build_fec_compact()
        out.append((_FEC_CAVE_VA, _ad200_orig_bytes(_FEC_CAVE_VA, len(fec_blob)), fec_blob,
                    "ar_cave: 压缩 KeyDown FEC 步进 @0x080043E8 (52 B，保 r3=0x0A)"))
        tail_blob = _build_draw_ar_and_mtbl()
        out.append((_DRAW_AR_VA, _ad200_orig_bytes(_DRAW_AR_VA, len(tail_blob)), tail_blob,
                    "ar_cfn: F8='Ar' 渲染 helper + Multi 校验表 @0x08004520 (32 B)"))
        ee_head = _build_ee_val_head()
        out.append((_EE_VAL_VA, _ad200_orig_bytes(_EE_VAL_VA, len(ee_head)), ee_head,
                    "ar_cave: 压缩 EE_Load Multi/FEC 校验 @0x0800A25E (90 B)，腾出 156 B Cave 2"))

    f8_disp = _build_f8_disp_hook(ar_on)
    out.append((
        _CAVE_VEC37_VA, _ad200_orig_bytes(_CAVE_VEC37_VA, len(f8_disp)), f8_disp,
        "cfn_f8: 注入 F8 (KEY) %s 渲染 hook @vec[37..47] (%d B)"
        % ("OFF/On/Ar" if ar_on else "OFF/On", len(f8_disp)),
    ))
    out.append((
        0x08003E22, bytes.fromhex("062815d1"), fam.t_bl(0x08003E22, _CAVE_VEC37_VA),
        "cfn_f8: C.Fn 显示分发 @0x08003E22 接管 F8(7) 并保留 F6(t.1)/F7(ID)",
    ))

    # 2) 机内固件版本号显示 U 2.6 -> U 9.1
    out.append((0x080087B2, b"\x02\x20", b"\x09\x20", "ver: 机内版本号主位 '2' -> '9' (U 9.1)"))
    out.append((0x080087BA, b"\x06\x20", b"\x01\x20", "ver: 机内版本号次位 '6' -> '1' (U 9.1)"))

    # 3) 16 组扩展 (A..F, 0..9) + KeyDown 洞共享打包 (od_sub + grp_cycle + grp_eeload + grp_eesave)
    grp_draw = _build_grp_draw_helper()
    out.append((
        _CAVE_VEC26_VA, _ad200_orig_bytes(_CAVE_VEC26_VA, len(grp_draw)), grp_draw,
        "grp16: 注入 Draw_Group 16 组查表 helper @vec[26..30] (%d B)" % len(grp_draw),
    ))
    out.append((
        0x08004A54, bytes.fromhex("0934e0b2"), fam.t_bl(0x08004A54, _CAVE_VEC26_VA),
        "grp16: Draw_Group 渲染 EXT_GRP (A..F, 0..9)",
    ))

    sub_bundle, od_sub_va, cyc_va, eel_va, ees_va = _build_kd_sub_bundle(od_on)
    kd_step = _build_keydown_step(_CAVE_KD_SUB_VA - 0x08004348, od_sub_va=od_sub_va)
    kd_tail = fam.t_nop() * ((156 - len(kd_step) - len(sub_bundle)) // 2)
    kd_blob = kd_step + sub_bundle + kd_tail
    assert len(kd_blob) == 156, len(kd_blob)
    out.append((
        0x08004348, _ad200_orig_bytes(0x08004348, 156), kd_blob,
        "key+grp16: KeyDown 步进 + od_sub/grp16 共享子程序 @0x08004348",
    ))

    gr_btn_patch = (
        fam.t_push(0, lr=True)
        + fam.t_bl(0x08005BA2, cyc_va)
        + fam.t_strb_imm(1, 0, 0x0D)
        + fam.t_pop(0, pc=True)
        + fam.t_nop() * 5
    )
    assert len(gr_btn_patch) == 20
    out.append((
        0x08005BA0, _ad200_orig_bytes(0x08005BA0, 20), gr_btn_patch,
        "grp16: GR 键循环扩展至 16 组 (A..F -> 0..9 -> A)",
    ))

    eel_patch = fam.t_bl(0x0800A3BA, eel_va) + fam.t_bn(0x0800A3BE, 0x0800A3A8) + fam.t_nop() * 3
    assert len(eel_patch) == 12
    out.append((
        0x0800A3BA, _ad200_orig_bytes(0x0800A3BA, 12), eel_patch,
        "grp16: EE_Load 允许并还原 16 组 (1..16 <- EEPROM[0x2C])",
    ))

    out.append((
        0x0800AFBC, bytes.fromhex("14490978"), fam.t_bl(0x0800AFBC, ees_va),
        "grp16: EE_Save 持久化 EXT_GRP (1..16 -> EEPROM[0x2C])",
    ))

    # EE_Load 112 B 洞: EE 功率校验 (36 B) + helper56_31 (32 B) + h22_clamp (16 B) + grp_rx_helper (28 B)
    ee_chk = _build_eeload_chk(_CAVE_H56_VA - _CAVE_EE_VA, max_mp=max_mp)
    h56_code = _build_helper56_31() if u512 else (fam.t_nop() * 16)
    h22_code = _build_h22_clamp() if u512 else (fam.t_nop() * 8)
    grprx_code = _build_grp_rx_helper()
    ee_blob = (
        ee_chk
        + h56_code + fam.t_nop() * ((32 - len(h56_code)) // 2)
        + h22_code + fam.t_nop() * ((16 - len(h22_code)) // 2)
        + grprx_code + fam.t_nop() * ((28 - len(grprx_code)) // 2)
    )
    assert len(ee_blob) == 112, len(ee_blob)
    out.append((
        _CAVE_EE_VA, _ad200_orig_bytes(_CAVE_EE_VA, 112), ee_blob,
        "ee+grp16: EE_Load 校验 + H56/H22 + 2.4G 16 组 RX 匹配 @0x%08X" % _CAVE_EE_VA,
    ))
    nttl_blob = studio_direct.receive(
        "ad200_v1", _NTTL_CAVE_VA, _CAVE_GRPRX_VA, _NTTL_STATE_RAM, 0x20000051
    )
    out.extend(studio_direct.patches("ad200_v1"))
    assert len(nttl_blob) <= 174, len(nttl_blob)
    rf_nttl_hook = native_ttl_rx.build_cm0_rx_hook12(0x0800A800, _NTTL_CAVE_VA)
    out.append((
        0x0800A800, bytes.fromhex("50281e7803d0334609339842"), rf_nttl_hook,
        "nttl+grp16: 2.4G 0xA9 统一 16 组 + 多品牌 Native TTL (0xE0..0xE5) 入口钩子",
    ))
    out.append((
        _NTTL_CAVE_VA, _ad200_orig_bytes(_NTTL_CAVE_VA, len(nttl_blob)), nttl_blob,
        "nttl: 多品牌 Native TTL RX 引擎 @0x%08X (%d/174 B, 单调用重复函数洞)" % (_NTTL_CAVE_VA, len(nttl_blob)),
    ))
    out.append((
        _NTTL_DUP_CALLER,
        native_ttl_rx.t16_bl(_NTTL_DUP_CALLER, _NTTL_CAVE_VA),
        native_ttl_rx.t16_bl(_NTTL_DUP_CALLER, _NTTL_DUP_KEEP),
        "nttl: 重复函数单调用重定向 0x%08X -> 0x%08X" % (_NTTL_CAVE_VA, _NTTL_DUP_KEEP),
    ))

    # 4) RF_Power_To_MP (0x0800A740, 186 B): 永远压缩，支持 0..max_rf + 0xFE(1.1/1) + 0xFF，尾洞放 disp_hook
    rf_code = _build_rf_power_fn(max_rf, od_on)
    rf_mid = fam.t_nop() * ((_CAVE_DISP_VA - _CAVE_RF_VA - len(rf_code)) // 2)
    disp_code = _build_disp_hook(max_mp, od_on) if (u512 or od_on) else b""
    rf_tail = fam.t_nop() * ((186 - len(rf_code) - len(rf_mid) - len(disp_code)) // 2)
    rf_blob = rf_code + rf_mid + disp_code + rf_tail
    assert len(rf_blob) == 186, len(rf_blob)
    out.append((
        _CAVE_RF_VA, _ad200_orig_bytes(_CAVE_RF_VA, 186), rf_blob,
        "rf+disp: RF_Power_To_MP (0..%d + 0xFE=%s) + M_disp 渲染引擎 @0x%08X"
        % (max_rf, "1.1" if od_on else "1/1", _CAVE_RF_VA),
    ))

    # 5) ui_redesign: HT1621B KEY 徽章 (监测独立 F8 RAM[0x20000333]==1)
    if ui_on:
        out.extend(fam.ht1621b_key_badge_patches(
            spec, ht_bl_addr=_HT_BL, ht_wr_addr=_HT_WR,
            seg_byte_idx=4, seg_bit_mask=0x10, badge_label="C.Fn (8,3)",
        ))

    # 6) overdrive_11: Scale_A71C 拦截与钳位 (OD11_FLAG @ 0x20000334 由 __scatterload_zeroinit 冷启动自动清 0)
    if od_on:
        out.append((0x0800A71E, bytes.fromhex("03469142"), fam.t_bl(0x0800A71E, _CAVE_SCALE_VA),
                    "overdrive_11: Scale_A71C 入口拦截 (仅 1/1+OD11 延至 8000/8600us，1/1 原脉宽保留 5000/5600)"))
        out.append((0x0800A73C, struct.pack("<I", 5500), struct.pack("<I", 9000),
                    "overdrive_11: 电压缩放脉宽钳位 5500->9000us (16 位延时循环安全)"))

    # 7) M_disp / Multi_disp 入口挂钩与 KeyUp 步进
    if u512 or od_on:
        m_hook = (
            fam.t_bl(0x08004D84, _CAVE_DISP_VA)
            + fam.t_cmp_imm(0, 0)
            + fam.t_bcond(0x08004D8A, 0x08004E74, 0x1)
        )
        out.append((0x08004D84, bytes.fromhex("1621002007f06afa"), m_hook,
                    "disp: M_disp 入口分流 1.1 与 2.7..%s (本地与无线接收共用)" % ("0.0" if u1024 else "1.0")))
        if u512:
            multi_hook = (
                fam.t_bl(0x08004ED2, _CAVE_DISP_VA)
                + fam.t_cmp_imm(0, 0)
                + fam.t_bcond(0x08004ED8, 0x08004F48, 0x1)
            )
            out.append((0x08004ED2, bytes.fromhex("1621002007f0c3f9"), multi_hook,
                        "disp: Multi_disp 入口分流 2.7..%s (保持 Hz 标识)" % ("0.0" if u1024 else "1.0")))

        ku_head_len = _CAVE_SCALE_VA - 0x08007D14   # 100 B
        ku_step = _build_keyup_step(ku_head_len, max_mp=max_mp, od_on=od_on)
        scale_code = _build_scale_od_hook() if od_on else b""
        ku_tail = fam.t_nop() * ((158 - ku_head_len - len(scale_code)) // 2)
        ku_blob = ku_step + scale_code + ku_tail
        assert len(ku_blob) == 158, len(ku_blob)
        out.append((0x08007D14, _ad200_orig_bytes(0x08007D14, 158), ku_blob,
                    "key: KeyUp 步进 + M 1.1 Scale hook (..->9.7->1/1%s)" % ("->1.1" if od_on else "")))

    # 8) unlock_512 / unlock_1024: M31 表 + Multi 步进 + 钳位点 + 8 处灯头表指针与 7 路 HSS 和热累计保护
    if u512:
        tramp = (
            fam.t_ldr_lit(2, _HELPER56_VA, _HELPER56_VA + 4)
            + struct.pack("<H", 0x4710)
            + struct.pack("<I", _CAVE_H56_VA | 1)
        )
        m31 = _build_m31_table()
        h56_blob = tramp + m31
        assert len(h56_blob) == 194
        out.append((_HELPER56_VA, _ad200_orig_bytes(_HELPER56_VA, 194), h56_blob,
                    "%s: Helper56 原位跳板 + 3x31 脉宽表 M31 @0x%08X (186 B)" % (tier_tag, _M31_TABLE_VA)))

        out.append((0x08004428, _ad200_orig_bytes(0x08004428, 38), _build_keydown_multi(38),
                    "%s: KeyDown Multi 整档步进至 0x%02X" % (tier_tag, max_mp)))
        out.append((0x08007DF6, _ad200_orig_bytes(0x08007DF6, 52), _build_keyup_multi(52, max_mp=max_mp),
                    "%s: KeyUp Multi 从 0x%02X 步进回升" % (tier_tag, max_mp)))

        for addr, orig2, repl2, desc in (
            (0x0800432E, b"\x38\x26", bytes([max_mp, 0x26]), "KeyDown 最大下限 0x38->0x%02X" % max_mp),
            (0x080046A8, b"\x38\x25", bytes([max_mp, 0x25]), "Reset1 默认最低功率 0x38->0x%02X" % max_mp),
            (0x0800B99C, b"\x38\x26", bytes([max_mp, 0x26]), "Reset2 默认最低功率 0x38->0x%02X" % max_mp),
            (0x0800A19E, b"\x38\x24", bytes([max_mp, 0x24]), "EE_Load 非法回退上限 0x38->0x%02X" % max_mp),
            (0x0800A234, b"\x07\x28", bytes([multi_ee_max, 0x28]), "EE_Load Multi actual 档位校验 7->%d" % multi_ee_max),
            (0x0800A250, b"\x07\x28", bytes([multi_ee_max, 0x28]), "EE_Load Multi base 档位校验 7->%d" % multi_ee_max),
            (0x0800A5A4, b"\x38\x22", bytes([max_mp, 0x22]), "RF/光引闪远程接收功率下限 0x38->0x%02X" % max_mp),
        ):
            out.append((addr, orig2, repl2, "%s: %s" % (tier_tag, desc)))

        m31_callers = (
            (0x08003B78, 0x08003B52, b"\x80\x8d", b"\xc0\x8f", 0x08003B5C, b"\x00\x8b", b"\x80\x8f"),
            (0x08004A3C, 0x080049D8, b"\x81\x8d", b"\xc1\x8f", 0x080049E2, b"\x01\x8b", b"\x81\x8f"),
            (0x08005390, 0x08005370, b"\x80\x8d", b"\xc0\x8f", 0x0800537A, b"\x00\x8b", b"\x80\x8f"),
            (0x08008334, 0x08008314, b"\x80\x8d", b"\xc0\x8f", 0x0800831E, b"\x00\x8b", b"\x80\x8f"),
            (0x080094E4, 0x080094C6, b"\x80\x8d", b"\xc0\x8f", 0x080094D0, b"\x00\x8b", b"\x80\x8f"),
            (0x08009874, 0x08009854, b"\x80\x8d", b"\xc0\x8f", 0x0800985E, b"\x00\x8b", b"\x80\x8f"),
            (0x08009B84, 0x08009B64, b"\x80\x8d", b"\xc0\x8f", 0x08009B6E, b"\x00\x8b", b"\x80\x8f"),
            (0x0800ACEC, 0x0800ACCC, b"\x80\x8d", b"\xc0\x8f", 0x0800ACD6, b"\x00\x8b", b"\x80\x8f"),
        )
        for lit_a, h1_a, h1_o, h1_n, h2_a, h2_o, h2_n in m31_callers:
            out.append((lit_a, struct.pack("<I", _M_TBL_ORIG_VA), struct.pack("<I", _M31_TABLE_VA),
                        "%s: 脉宽表指针 @0x%08X -> M31" % (tier_tag, lit_a)))
            out.append((h1_a, h1_o, h1_n, "%s: 头1偏移 #0x2C -> #0x3E @0x%08X" % (tier_tag, h1_a)))
            out.append((h2_a, h2_o, h2_n, "%s: 头2偏移 #0x18 -> #0x3C @0x%08X" % (tier_tag, h2_a)))

        out.extend(hss_cm0.first_gen(_ad200_orig_bytes, _CAVE_H22_VA))
        thermal = 0x080079C0
        out.append((thermal, fam.t_bl(thermal, _HELPER56_VA), fam.t_bl(thermal, _CAVE_H22_VA),
                    "Thermal accounting stays on the 22-entry table"))

    return out


def _ad200_extra_verify(spec: fam.ModelSpec, patched_pay: bytes, orig_pay: bytes,
                        key: int, norm_opts: dict) -> list[tuple[bool, str]]:
    u1024 = bool(norm_opts.get("unlock_1024"))
    u512 = u1024 or bool(norm_opts.get("unlock_512"))
    max_mp = 0x50 if u1024 else (0x48 if u512 else 0x38)
    max_rf = 0x64 if u1024 else (0x5A if u512 else 0x46)
    ui_on = bool(norm_opts.get("ui_redesign"))
    od_on = bool(norm_opts.get("overdrive_11"))
    ar_on = bool(norm_opts.get("anti_replay", True))
    results: list[tuple[bool, str]] = []

    # 0) 静态安全自证：vec[18] 与 .data 初始区 100% 未被篡改，F6(t.1) 读者已恢复原版
    vec18 = struct.unpack_from("<I", patched_pay, 18 * 4)[0]
    data_orig = orig_pay[0x0800CDA0 - fam.BASE:0x0800CEA4 - fam.BASE]
    data_pat = patched_pay[0x0800CDA0 - fam.BASE:0x0800CEA4 - fam.BASE]
    f6_insn = patched_pay[0x0800490C - fam.BASE:0x0800490E - fam.BASE]
    results.append((
        vec18 == 0x0800A0ED and data_pat == data_orig and f6_insn == bytes.fromhex("4979"),
        "安全完整性：vec[18]=0x%08X 完好, .data 初始区 0 改动, F6(t.1) 原版读者 4979 已恢复" % vec18,
    ))

    if ui_on:
        results.extend(fam.verify_ht1621b_key_badge(
            spec, patched_pay,
            ht_bl_addr=_HT_BL, ht_wr_addr=_HT_WR, seg_buf_addr=_SEG_BUF,
            seg_byte_idx=4, seg_bit_mask=0x10, badge_label="C.Fn (8,3)",
        ))

    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_PROT_ALL
    from unicorn.arm_const import (
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
        UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_SP,
    )

    def new_uc(pay: bytes = patched_pay):
        uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
        uc.mem_map(0x08000000, 0x20000, UC_PROT_ALL)
        uc.mem_map(0x20000000, spec.uc_ram_size, UC_PROT_ALL)
        uc.mem_write(fam.BASE, pay)
        uc.mem_write(spec.uc_sentinel, bytes.fromhex("fee7"))
        uc.reg_write(UC_ARM_REG_SP, spec.uc_stack)
        uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        return uc

    def eval_segs(pay: bytes, calls: list[tuple[str, int, int]]) -> bytes:
        u = new_uc(pay)
        u.mem_write(_SEG_BUF, b"\x00" * 16)
        for kind, a0, a1 in calls:
            u.reg_write(UC_ARM_REG_R0, a0)
            u.reg_write(UC_ARM_REG_R1, a1)
            u.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
            fn = _SEG_SET if kind == "s" else (_DIGIT_DRAW if kind == "d" else 0x0800854C)
            u.emu_start(fn | 1, spec.uc_sentinel, 0, 500)
        return bytes(u.mem_read(_SEG_BUF, 16))

    # A) 验证 C.Fn F8 (KEY) 渲染 OFF / On (/ Ar) / Blink & 项数循环 0..7 + 压缩 FEC/EE_Load 逐字节等价
    gold_f8_on = eval_segs(orig_pay, [("s", 2, 0), ("d", 0xF, 0x10), ("d", 8, 0x12), ("s", 3, 6), ("d", 0, 7), ("d", 0x1A, 9)])
    gold_f8_off = eval_segs(orig_pay, [("s", 2, 0), ("d", 0xF, 0x10), ("d", 8, 0x12), ("s", 3, 6), ("d", 0, 7), ("d", 0xF, 9), ("d", 0xF, 0xB)])
    gold_f8_blk = eval_segs(orig_pay, [("s", 2, 0), ("d", 0xF, 0x10), ("d", 8, 0x12), ("s", 3, 6)])

    def run_cfn_disp(idx: int, val: int, edit: int = 0, blink: int = 1) -> bytes:
        u = new_uc()
        u.mem_write(_SEG_BUF, b"\x00" * 16)
        u.mem_write(0x20000047, bytes([idx]))
        u.mem_write(0x20000046, bytes([edit]))
        u.mem_write(0x20000005, bytes([blink]))
        u.mem_write(spec.settings_base + idx, bytes([val]))
        u.emu_start(0x08003DD8 | 1, spec.uc_sentinel, 0, 5000)
        return bytes(u.mem_read(_SEG_BUF, 16))

    got_f8_on = run_cfn_disp(7, 1, 0, 1)
    got_f8_off = run_cfn_disp(7, 0, 0, 1)
    got_f8_blk = run_cfn_disp(7, 1, 1, 0)
    ok_ar_disp = True
    if ar_on:
        gold_f8_ar = eval_segs(patched_pay, [("s", 2, 0), ("d", 0xF, 0x10), ("d", 8, 0x12), ("s", 3, 6), ("d", 0x0A, 7), ("d", 0x1E, 9)])
        got_f8_ar = run_cfn_disp(7, 2, 0, 1)
        ok_ar_disp = (got_f8_ar == gold_f8_ar and got_f8_ar != got_f8_on and got_f8_ar != got_f8_off)
    # 同时验证 F6(t.1) 仍完整渲染
    got_f6_on = run_cfn_disp(5, 1, 0, 1)
    got_f6_off = run_cfn_disp(5, 0, 0, 1)
    # 验证 C.Fn 项循环: 0 -dec-> 7, 7 -inc-> 0
    u_w = new_uc()
    u_w.mem_write(0x20000034 + 0x13, b"\x00")
    u_w.reg_write(UC_ARM_REG_R4, 0x20000034)
    u_w.mem_write(0x080042E6, bytes.fromhex("fee7"))
    u_w.emu_start(0x080042DC | 1, 0x080042E6, 0, 100)
    dec_wrap = u_w.mem_read(0x20000034 + 0x13, 1)[0]
    u_w2 = new_uc()
    u_w2.mem_write(0x20000034 + 0x13, b"\x07")
    u_w2.reg_write(UC_ARM_REG_R4, 0x20000034)
    u_w2.reg_write(UC_ARM_REG_R3, 0)
    u_w2.mem_write(0x08007CC2, bytes.fromhex("fee7"))
    u_w2.emu_start(0x08007CB4 | 1, 0x08007CC2, 0, 100)
    inc_wrap = u_w2.mem_read(0x20000034 + 0x13, 1)[0]
    ok_f8 = (
        got_f8_on == gold_f8_on and got_f8_off == gold_f8_off and got_f8_blk == gold_f8_blk
        and ok_ar_disp and got_f6_on != got_f6_off and dec_wrap == 7 and inc_wrap == 0
    )
    results.append((
        ok_f8,
        "独立 C.Fn F8 (KEY) 实测：F8 OFF/On%s/闪烁 精确匹配，F6(t.1) 完整保留，菜单循环 0<->7 (%d/%d)"
        % ("/Ar" if ar_on else "", dec_wrap, inc_wrap),
    ))

    if ar_on:
        # A2) 验证压缩后的 KeyDown FEC 与 EE_Load Multi/FEC 与原版 100% 逐值等价
        fec_eq = True
        for v in list(_FEC_VALID_19) + [0x01, 0x55, 0xFF]:
            outs = []
            for pay_i in (orig_pay, patched_pay):
                uf = new_uc(pay_i)
                uf.mem_write(0x20000034 + 0x10, bytes([v]))
                uf.reg_write(UC_ARM_REG_R4, 0x20000034)
                uf.reg_write(UC_ARM_REG_R2, 3)
                uf.reg_write(UC_ARM_REG_R3, 0x0A)
                uf.reg_write(UC_ARM_REG_R5, 0x18)
                uf.reg_write(UC_ARM_REG_R6, 0)
                uf.mem_write(0x08004556, bytes.fromhex("fee7"))
                uf.emu_start(0x080043E4 | 1, 0x08004556, 0, 500)
                outs.append((uf.mem_read(0x20000034 + 0x10, 1)[0], uf.reg_read(UC_ARM_REG_R3)))
            if outs[0] != outs[1]:
                fec_eq = False
        ee_eq = True
        for hz, tm, fc in (
            (0, 0, 0x55), (1, 20, 0xE8), (21, 99, 0xFD), (25, 90, 0x00),
            (50, 50, 0x18), (99, 19, 0x0D), (100, 100, 0xFF),
        ):
            outs = []
            for pay_i in (orig_pay, patched_pay):
                ue = new_uc(pay_i)
                ue.mem_map(0x08080000, 0x1000, UC_PROT_ALL)
                ue.mem_write(0x08080000 + 0x1E, bytes([hz]))
                ue.mem_write(0x08080000 + 0x1D, bytes([tm]))
                ue.mem_write(0x08080000 + 0x1F, bytes([fc]))
                ue.reg_write(UC_ARM_REG_R3, 0)
                ue.mem_write(0x0800A354, bytes.fromhex("fee7"))
                ue.emu_start(0x0800A25E | 1, 0x0800A354, 0, 1000)
                outs.append((
                    ue.mem_read(0x20000036, 1)[0],
                    ue.mem_read(0x20000035, 1)[0],
                    ue.mem_read(0x20000044, 1)[0],
                    ue.reg_read(UC_ARM_REG_R3),
                ))
            if outs[0] != outs[1]:
                ee_eq = False
        results.append((
            fec_eq and ee_eq,
            "抗重放压缩洞等价性实测：KeyDown FEC(22值+保r3=0x0A)=%s, EE_Load Multi/FEC(7组+保r3=0)=%s"
            % (fec_eq, ee_eq),
        ))

    # B) 验证机内版本号渲染 U 9.1
    gold_v91 = eval_segs(orig_pay, [("d", 0x13, 5), ("s", 1, 8), ("s", 3, 0xA), ("d", 9, 9), ("d", 1, 0xB)])
    u_ver = new_uc()
    u_ver.mem_write(_SEG_BUF, b"\x00" * 16)
    u_ver.mem_write(0x080087C0, bytes.fromhex("fee7"))
    u_ver.emu_start(0x08008798 | 1, 0x080087C0, 0, 2000)
    got_v91 = bytes(u_ver.mem_read(_SEG_BUF, 16))
    results.append((got_v91 == gold_v91, "机内版本号段码实测：U 9.1 帧缓冲 100% 匹配"))

    # C) 验证 16 组 (A..F, 0..9)：GR 循环 + Draw_Group 16 独立字形 + 2.4G 0xA9 匹配 + EE_Load/EE_Save
    u_gr = new_uc()
    u_gr.mem_write(0x20000034, bytes(0x30))
    u_gr.mem_write(0x20000034 + 0x14, b"\x01")
    u_gr.mem_write(_EXT_GRP_ADDR, b"\x01")
    u_gr.mem_write(0x20000049, b"\x01")
    cyc_seq = [1]
    slot_ok = True
    for _ in range(16):
        u_gr.reg_write(UC_ARM_REG_R0, 0x20000034)
        u_gr.reg_write(UC_ARM_REG_R1, 0)
        u_gr.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        u_gr.emu_start(0x08005BA0 | 1, spec.uc_sentinel, 0, 300)
        eg = u_gr.mem_read(_EXT_GRP_ADDR, 1)[0]
        sl = u_gr.mem_read(0x20000049, 1)[0]
        cyc_seq.append(eg)
        if not (1 <= sl <= 5):
            slot_ok = False
    cyc_ok = (cyc_seq == list(range(1, 17)) + [1]) and slot_ok

    # Draw_Group 16 组字形校验
    grp_glyphs = []
    draw_ok = True
    for eg in range(1, 17):
        want_idx = (eg + 9) & 0x0F
        gold_g = eval_segs(orig_pay, [("s", 0, 2), ("d2", want_idx, 2)])
        ug = new_uc()
        ug.mem_write(_SEG_BUF, b"\x00" * 16)
        ug.mem_write(_EXT_GRP_ADDR, bytes([eg]))
        ug.reg_write(UC_ARM_REG_R0, eg if eg <= 5 else 1)
        ug.emu_start(0x08004A48 | 1, spec.uc_sentinel, 0, 1000)
        got_g = bytes(ug.mem_read(_SEG_BUF, 16))
        if got_g != gold_g:
            draw_ok = False
        grp_glyphs.append(got_g)
    draw_ok = draw_ok and (len(set(grp_glyphs)) == 16)

    # 2.4G 0xA9 组别匹配校验 (A..F=0x0A..0x0F, 0..9=0x00..0x09, ALL=0x50)
    rx_grp_ok = True
    for eg in range(1, 17):
        wire_want = (eg + 9) & 0x0F
        for pkt_grp, expect_match in ((wire_want, True), (0x50, True), ((wire_want + 1) & 0x0F, False)):
            urx = new_uc()
            urx.mem_write(_EXT_GRP_ADDR, bytes([eg]))
            urx.mem_write(0x20000049, bytes([eg if eg <= 5 else 1]))
            urx.mem_write(0x0800A80E, bytes.fromhex("fee7"))
            urx.mem_write(0x0800A8F4, bytes.fromhex("fee7"))
            urx.reg_write(UC_ARM_REG_R0, pkt_grp)
            urx.emu_start(0x0800A7FC | 1, 0, 0, 200)
            pc = urx.reg_read(UC_ARM_REG_PC) & ~1
            if (pc == 0x0800A80E) != expect_match:
                rx_grp_ok = False

    # EE_Load / EE_Save 16 组校验 (含 16='9' 与 6='F')
    ee_grp_ok = True
    for eg in (1, 5, 6, 7, 16):
        uel = new_uc()
        uel.mem_write(0x0800A3A8, bytes.fromhex("fee7"))
        uel.reg_write(UC_ARM_REG_R0, eg)
        uel.reg_write(UC_ARM_REG_R1, 0x20000049)
        uel.reg_write(UC_ARM_REG_R4, 1)
        uel.emu_start(0x0800A3BA | 1, 0x0800A3A8, 0, 200)
        got_eg = uel.mem_read(_EXT_GRP_ADDR, 1)[0]
        got_sl = uel.mem_read(0x20000049, 1)[0]
        if got_eg != eg or got_sl != (eg if eg <= 5 else 1):
            ee_grp_ok = False
        # EE_Save helper
        ues = new_uc()
        ues.mem_write(_EXT_GRP_ADDR, bytes([eg]))
        ues.mem_write(0x20000049, bytes([got_sl]))
        ues.mem_write(0x0800AFC0, bytes.fromhex("fee7"))
        ues.reg_write(UC_ARM_REG_R0, 0xAA)
        ues.emu_start(0x0800AFBC | 1, 0x0800AFC0, 0, 200)
        if ues.reg_read(UC_ARM_REG_R1) != eg or ues.reg_read(UC_ARM_REG_R0) != 0xAA:
            ee_grp_ok = False
    results.append((
        cyc_ok and draw_ok and rx_grp_ok and ee_grp_ok,
        "16 组 (A..F, 0..9) 全实测：GR循环=%s, 16字形=%s, 0xA9匹配(0x0A..0x0F/0x00..0x09/0x50)=%s, EE读写=%s"
        % (cyc_ok, draw_ok, rx_grp_ok, ee_grp_ok),
    ))

    # C2) 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) + 原版 0xB9 回归 Unicorn 实证
    def _rx_nttl(wire: int, key_b: int, val_b: int, *,
                 eg: int = 1, slot: int = 1, init_ttl: int = 0x77, init_brand: int = 3):
        un = new_uc()
        un.mem_write(0x20000049, bytes([slot]))
        un.mem_write(_EXT_GRP_ADDR, bytes([eg]))
        un.mem_write(0x2000003F, b"\x00")           # TTL 模式
        un.mem_write(0x20000051, bytes([init_brand]))
        un.mem_write(0x2000007C, b"\x01")           # r4 -> 直接返回路径 0x0800AACE..0x0800AADC
        un.mem_write(0x20000087, bytes([init_ttl] * 6))
        un.mem_write(_NTTL_STATE_RAM, bytes(4))
        un.reg_write(UC_ARM_REG_R0, wire)
        un.reg_write(UC_ARM_REG_R1, key_b)
        un.reg_write(UC_ARM_REG_R2, val_b)
        un.emu_start(0x0800A7FC | 1, spec.uc_sentinel, 0, 2000)
        return (
            un.mem_read(0x20000087 + slot, 1)[0],
            un.mem_read(0x20000051, 1)[0],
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
    r_mis = _rx_nttl(0x0B, native_ttl_rx.KEY_EFF, 0x58, eg=1, slot=1)
    nttl_e5_ok = (
        r_msk == (0x77, 3, bytes([0, 0, native_ttl_rx.TEST_PREFLASH_MASK, 0]))
        and r_mis == (0x77, 3, bytes(4))
        and all(
            _rx_nttl(0x0A, native_ttl_rx.KEY_EFF, eff, eg=1, slot=1)
            == (eff, native_ttl_rx.STOCK_BRAND_8EV, bytes([0, 0, 0, eff]))
            for eff in native_ttl_rx.TEST_EFF_B0S
        )
        and _rx_nttl(0x0F, native_ttl_rx.KEY_EFF, 0x58, eg=6, slot=1)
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

    # D) 验证 RF_Power_To_MP (0x0800A740): 0..max_rf + 0xFF + 0xFE (1.1/1 无线接收!)
    rf_ok = True
    for code, want_mp, want_od in (
        (0x00, 0x00, 0),
        (0x46, 0x38, 0),
        (0x5A, 0x48 if u512 else 0x38, 0),
        (0x64, max_mp, 0),
        (0xFF, 0xFF, 0),
        (0xFE, 0x00, 1 if od_on else 0),
    ):
        u_rf = new_uc()
        u_rf.mem_write(_OD11_FLAG_ADDR, bytes([0 if code == 0xFE else 1]))
        u_rf.reg_write(UC_ARM_REG_R0, code)
        u_rf.emu_start(0x0800A740 | 1, spec.uc_sentinel, 0, 300)
        if u_rf.reg_read(UC_ARM_REG_R0) != want_mp or u_rf.mem_read(_OD11_FLAG_ADDR, 1)[0] != want_od:
            rf_ok = False
    results.append((
        rf_ok,
        "2.4G RF 接收功率实测：0x00->1/1(OD=0), 0x%02X->最低档 0x%02X(OD=0), 0xFE->1/1(OD=%d), 0xFF->'--'"
        % (max_rf, max_mp, 1 if od_on else 0),
    ))

    if not (u512 or od_on):
        return results

    # 1) 测试 1/1 原版脉宽(OD11=0) vs 1.1 独立脉宽(OD11=1, 三灯头) + 0x0800A71C 缩放钳位
    exp_oem = {0: 5000, 2: 5000, 4: 5600}
    exp_od = {0: 8000 if od_on else 5000, 2: 8000 if od_on else 5000, 4: 8600 if od_on else 5600}
    exp_lo = {0: 36, 2: 50, 4: 143} if u1024 else {0: 46, 2: 61, 4: 143}
    want_idx_lo = 0 if u1024 else 3
    for head, want_oem in exp_oem.items():
        u = new_uc()
        u.mem_write(0x2000003F, b"\x01")
        u.mem_write(_OD11_FLAG_ADDR, b"\x00")
        u.reg_write(UC_ARM_REG_R0, 0)
        u.emu_start(_HELPER56_VA | 1, spec.uc_sentinel, 0, 1000)
        idx0 = u.reg_read(UC_ARM_REG_R0)
        row_idx = head // 2
        tbl_base = _M31_TABLE_VA if u512 else _M_TBL_ORIG_VA
        tbl_stride = 62 if u512 else 44
        raw_full = struct.unpack_from("<H", patched_pay, (tbl_base - fam.BASE) + row_idx * tbl_stride + idx0 * 2)[0]
        u_sc0 = new_uc()
        u_sc0.mem_write(0x2000003F, b"\x01")
        u_sc0.mem_write(_OD11_FLAG_ADDR, b"\x00")
        u_sc0.reg_write(UC_ARM_REG_R0, raw_full)
        u_sc0.reg_write(UC_ARM_REG_R1, 496)
        u_sc0.reg_write(UC_ARM_REG_R2, 496)
        u_sc0.emu_start(0x0800A71C | 1, spec.uc_sentinel, 0, 2000)
        got_oem = u_sc0.reg_read(UC_ARM_REG_R0)

        u_sc1 = new_uc()
        u_sc1.mem_write(0x2000003F, b"\x01")
        u_sc1.mem_write(_OD11_FLAG_ADDR, b"\x01")
        u_sc1.reg_write(UC_ARM_REG_R0, raw_full)
        u_sc1.reg_write(UC_ARM_REG_R1, 496)
        u_sc1.reg_write(UC_ARM_REG_R2, 496)
        u_sc1.emu_start(0x0800A71C | 1, spec.uc_sentinel, 0, 2000)
        got_od = u_sc1.reg_read(UC_ARM_REG_R0)

        ok_lo = True
        got_lo = 0
        if u512:
            u2 = new_uc()
            u2.reg_write(UC_ARM_REG_R0, max_mp)
            u2.emu_start(_HELPER56_VA | 1, spec.uc_sentinel, 0, 1000)
            idx_lo = u2.reg_read(UC_ARM_REG_R0)
            got_lo = struct.unpack_from("<H", patched_pay, (tbl_base - fam.BASE) + row_idx * tbl_stride + idx_lo * 2)[0]
            ok_lo = (idx_lo == want_idx_lo and got_lo == exp_lo[head])
        results.append((
            got_oem == want_oem and got_od == exp_od[head] and ok_lo,
            "头%d 脉宽校验：1/1=%dus, 1.1=%dus (期望%d), 最低=%dus"
            % (head, got_oem, got_od, exp_od[head], got_lo if u512 else _M22_ORIG[row_idx][0]),
        ))

    # 2) 验证 0x0800A71C 电压缩放钳位（5500 vs 9000）与 __scatterload_zeroinit 冷启动清零
    us = new_uc()
    us.mem_write(0x2000003F, b"\x01")
    us.mem_write(_OD11_FLAG_ADDR, b"\x01")
    us.reg_write(UC_ARM_REG_R0, 5000)
    us.reg_write(UC_ARM_REG_R1, 200)
    us.reg_write(UC_ARM_REG_R2, 496)
    us.emu_start(0x0800A71C | 1, spec.uc_sentinel, 0, 2000)
    got_cap = us.reg_read(UC_ARM_REG_R0)
    want_cap = 9000 if od_on else 5500
    results.append((got_cap == want_cap, "电压缩放脉宽钳位 @0x0800A71C=%dus (期望 %dus)" % (got_cap, want_cap)))
    if od_on:
        uz = new_uc()
        uz.mem_write(_OD11_FLAG_ADDR, b"\x01")
        uz.reg_write(UC_ARM_REG_R1, 0x20000104)
        uz.reg_write(UC_ARM_REG_R2, 0x0634)
        uz.emu_start(0x0800BD80 | 1, spec.uc_sentinel, 0, 5000)
        results.append((uz.mem_read(_OD11_FLAG_ADDR, 1)[0] == 0, "冷启动 __scatterload_zeroinit 自动清零 OD11_FLAG"))

    # 3) 验证 M_disp 显示（含本地 grp=0 与无线接收 grp=1）：1/1, 1.1, 与 2.7..0.0
    def run_mdisp(actual_mp: int, base_mp: int, od_flag: int = 0, wireless: int = 0) -> bytes:
        u = new_uc()
        u.mem_write(_SEG_BUF, b"\x00" * 16)
        u.mem_write(_OD11_FLAG_ADDR, bytes([od_flag]))
        u.mem_write(0x20000048, bytes([wireless]))
        u.mem_write(0x20000049, bytes([1 if wireless else 0]))
        u.mem_write(0x200000EF, b"\x00")
        grp = 1 if wireless else 0
        u.mem_write(0x20000060 + grp, bytes([actual_mp]))
        u.mem_write(0x20000066 + grp, bytes([base_mp]))
        u.emu_start(0x08004D64 | 1, spec.uc_sentinel, 0, 5000)
        return bytes(u.mem_read(_SEG_BUF, 16))

    def seg_on(buf: bytes, col: int, com: int) -> bool:
        b = buf[col >> 1]
        m = (0x80 >> com) >> ((col & 1) * 4)
        return (b & m) != 0

    for w_mode, w_lbl in ((0, "本地"), (1, "无线接收")):
        b0_oem = run_mdisp(0x00, 0x00, 0, w_mode)
        b0_od = run_mdisp(0x00, 0x00, 1, w_mode)
        b8 = run_mdisp(0x08, 0x08, 0, w_mode)
        ok_1_1 = seg_on(b0_oem, 0x16, 0) and not seg_on(b0_oem, 0x11, 3)
        if od_on:
            has_dot = seg_on(b0_od, 0x11, 3)
            no_slash = not seg_on(b0_od, 0x16, 0)
            results.append((
                ok_1_1 and has_dot and no_slash and b0_od != b8 and b0_od != b0_oem,
                "M_disp[%s] 1/1(有'/')=%s 与 1.1(无'/',点=%s) 独立区分" % (w_lbl, ok_1_1, has_dot),
            ))
        else:
            results.append((
                ok_1_1 and b0_od == b0_oem,
                "M_disp[%s] 原版 1/1 段码实测：有'1/'斜杠=%s" % (w_lbl, seg_on(b0_oem, 0x16, 0)),
            ))

    # 3.5) 显式验证拨轮往返链路（本地 grp=0 与无线接收 grp=1）
    def step_ku(uc_obj, grp: int = 0):
        uc_obj.mem_write(0x20000034 + 0x0B, b"\x01")
        uc_obj.mem_write(0x20000034 + 0x15, bytes([grp]))
        uc_obj.mem_write(0x08007F24, bytes.fromhex("fee7"))
        uc_obj.reg_write(UC_ARM_REG_R4, 0x20000034)
        uc_obj.emu_start(0x08007CFA | 1, 0x08007F24, 0, 1000)
        return uc_obj.mem_read(0x20000060 + grp, 1)[0], uc_obj.mem_read(_OD11_FLAG_ADDR, 1)[0]

    def step_kd(uc_obj, grp: int = 0):
        uc_obj.mem_write(0x20000034 + 0x0B, b"\x01")
        uc_obj.mem_write(0x20000034 + 0x0D, b"\x00")
        uc_obj.mem_write(0x20000034 + 0x15, bytes([grp]))
        uc_obj.mem_write(0x08004556, bytes.fromhex("fee7"))
        uc_obj.reg_write(UC_ARM_REG_R4, 0x20000034)
        uc_obj.reg_write(UC_ARM_REG_R0, grp)
        uc_obj.emu_start(0x0800432C | 1, 0x08004556, 0, 1000)
        return uc_obj.mem_read(0x20000060 + grp, 1)[0], uc_obj.mem_read(_OD11_FLAG_ADDR, 1)[0]

    for grp, g_lbl in ((0, "本地"), (1, "无线接收")):
        u_rt = new_uc()
        u_rt.mem_write(0x20000048, bytes([1 if grp else 0]))
        u_rt.mem_write(0x20000049, bytes([grp]))
        u_rt.mem_write(0x2000003F, b"\x01")
        u_rt.mem_write(0x20000060 + grp, b"\x02")
        u_rt.mem_write(_OD11_FLAG_ADDR, b"\x00")
        s1 = step_ku(u_rt, grp)
        s2 = step_ku(u_rt, grp)
        s3 = step_kd(u_rt, grp)
        s4 = step_kd(u_rt, grp)
        want_rt = [(0, 0), (0, 1), (0, 0), (2, 0)] if od_on else [(0, 0), (0, 0), (2, 0), (5, 0)]
        results.append((
            [s1, s2, s3, s4] == want_rt,
            "拨轮[%s] 1/2+0.7<->1/1<->1.1 独立往返实测=%s (期望 %s)" % (g_lbl, [s1, s2, s3, s4], want_rt),
        ))

    if u512:
        b_128 = run_mdisp(0x38, 0x38, 0, 1)
        b_27 = run_mdisp(0x3A, 0x38, 0, 1)
        b_20 = run_mdisp(0x40, 0x40, 0, 1)
        b_10 = run_mdisp(0x48, 0x48, 0, 1)
        low_bufs = [b_27, b_20, b_10]
        if u1024:
            low_bufs.append(run_mdisp(0x50, 0x50, 0, 1))
        disp_ok = (
            seg_on(b_128, 0x16, 0)
            and all(not seg_on(b, 0x16, 0) and seg_on(b, 0x11, 3) for b in low_bufs)
            and len(set(low_bufs)) == len(low_bufs)
        )
        results.append((
            disp_ok,
            "M_disp[无线接收] 1/128..%s 清晰无乱码实测=%s"
            % ("1/1024(2.7/2.0/1.0/0.0)" if u1024 else "1/512(2.7/2.0/1.0)", disp_ok),
        ))

        base_stops = [0, 2, 5, 8, 10, 13, 16, 18, 21, 24, 26, 29, 32, 34, 37, 40,
                      42, 45, 48, 50, 53, 56, 58, 61, 64, 66, 69, 72]
        if u1024:
            base_stops += [74, 77, 80]
        n_steps = len(base_stops) + 1
        u_kd = new_uc()
        u_kd.mem_write(0x20000049, b"\x00")
        u_kd.mem_write(0x20000048, b"\x00")
        u_kd.mem_write(0x2000003F, b"\x01")
        u_kd.mem_write(_OD11_FLAG_ADDR, b"\x00")
        seq_down = [0]
        cur = 0
        for _ in range(n_steps):
            u_kd.mem_write(0x20000060, bytes([cur]))
            cur, _ = step_kd(u_kd, 0)
            seq_down.append(cur)
        exp_seq = base_stops + [max_mp, max_mp]
        results.append((
            seq_down == exp_seq,
            "KeyDown 0x00->0x%02X 全 %d 档步进=%s" % (max_mp, len(base_stops), seq_down == exp_seq),
        ))

        u_ku = new_uc()
        u_ku.mem_write(_OD11_FLAG_ADDR, b"\x00")
        seq_up = [max_mp]
        cur = max_mp
        for _ in range(n_steps):
            u_ku.mem_write(0x20000060, bytes([cur]))
            cur, _ = step_ku(u_ku, 0)
            seq_up.append(cur)
        exp_up = list(reversed(base_stops)) + [0, 0]
        results.append((
            seq_up == exp_up,
            "KeyUp 0x%02X->0x00 全 %d 档步进=%s" % (max_mp, len(base_stops), seq_up == exp_up),
        ))

        results.append(hss_cm0.verify_first_gen(patched_pay, max_mp))
        h22_vals = []
        for mp in (max_mp, 0x38, 0x35, 0x00):
            u_h = new_uc()
            u_h.reg_write(UC_ARM_REG_R0, mp)
            u_h.emu_start(_CAVE_H22_VA | 1, spec.uc_sentinel, 0, 500)
            h22_vals.append(u_h.reg_read(UC_ARM_REG_R0))
        results.append((h22_vals == [0, 0, 1, 21], "热累计 22 档兼容 %s" % h22_vals))

    return results


def _build_ar_spec(*, allow_missing: bool = False) -> fam.Cc2500ArSpec:
    return fam.Cc2500ArSpec(
        role="rx",
        ar_ram=_AR_RAM_ADDR,
        cc_init_va=0x0800BE2E,
        orig_cc_init=_ad200_orig_bytes(0x0800BE2E, 376, allow_missing=allow_missing),
        set_ch_va=0x0800B12C,
        orig_set_ch=_ad200_orig_bytes(0x0800B12C, 60, allow_missing=allow_missing),
        freq_tbl_va=0x0800CD04,
        spi_wr_va=0x0800C138,
        spi_rd_va=0x0800C0F4,
        orig_write_reg=_ad200_orig_bytes(0x0800C06E, 12, allow_missing=allow_missing),
        cave2_va=_AR_CAVE2_VA,
        orig_cave2=_ad200_orig_bytes(_AR_CAVE2_VA, 0x0800A354 - _AR_CAVE2_VA, allow_missing=allow_missing),
        cave3_va=_AR_CAVE3_VA,
        orig_cave3=_ad200_orig_bytes(_AR_CAVE3_VA, _DRAW_AR_VA - _AR_CAVE3_VA, allow_missing=allow_missing),
        rx_fifo_va=0x0800BFD4,
        arm_1a_va=0x0800A93E,
        arm_1a_mode="r4_0x1a",
    )


AR_SPEC = _build_ar_spec(allow_missing=True)

SPEC = fam.ModelSpec(
    device=DEVICE,
    dfu_size=40921,
    payload_size=40612,
    payload_sha256="46fd3684f25c8d92c34bf0a7d72c9b58a905cd1037b64a7325f7e65d9218e019",
    sync_fn=0x0800B16C,
    orig_sync_func=bytes.fromhex(
        "0c4a10b5411c1046f7f7beff0446010a042000f076ffe1b2052000f0"
        "72ff142000f03afe332000f0c5ff7d20c00000f033fe10bd68c30000"
    ),
    div_fn=0x080030F4,
    write_reg=0x0800C06E,
    write_cmd=0x0800C120,
    delay_us=0x0800BE04,
    settings_base=0x2000032C,
    id_idx=6,
    flag_idx=7,
    flag_on_value=1,
    flag_label="C.Fn F8 (KEY)",
    refresh=fam.GateBloSpec(
        dec_addr=0x080042D0,
        dec_orig=bytes.fromhex("062902d1"),
        dec_patched=bytes.fromhex("062902d3"),
        dec_item_reg=1,
        dec_base_reg=0,
        inc_addr=0x08007CA8,
        inc_orig=bytes.fromhex("062802d1"),
        inc_patched=bytes.fromhex("062802d3"),
        inc_item_reg=0,
        inc_base_reg=1,
    ),
    reader_masks=(),
    cfn_max_table_addr=0x0800C626,
    cfn_max_table=bytes.fromhex("0102039602016301"),
    ar_spec=AR_SPEC,
    extra_patches_fn=_ad200_extra_patches,
    extra_verify_fn=_ad200_extra_verify,
)


def _ensure_ar_spec() -> None:
    global AR_SPEC, SPEC
    if not AR_SPEC.orig_cc_init:
        from dataclasses import replace
        AR_SPEC = _build_ar_spec(allow_missing=False)
        SPEC = replace(SPEC, ar_spec=AR_SPEC)


def _apply_base(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    _ad200_orig_bytes.load(data)
    _ensure_ar_spec()
    norm = common.normalize_options(DEVICE, options)
    if norm.get("unlock_8192"):
        base_opts = {**norm, "unlock_1024": True, "unlock_512": True, "overdrive_11": True,
                     "ui_redesign": True, "anti_replay": True}
        patched, log = fam.apply_model(SPEC, data, key, options=base_opts)
        patched, log8 = ext_8192.apply_ad200_v1_8192(patched)
        log.extend(log8)
    else:
        eff_opts = ({**norm, "overdrive_11": False} if norm.get("overdrive_level") == "off" else options)
        patched, log = fam.apply_model(SPEC, data, key, options=eff_opts)
    if (norm.get("overdrive_11") or norm.get("unlock_8192")) and norm.get("overdrive_level") == "1.3":
        import dfuse
        info = dfuse.unpack_dfu(patched)
        pay = bytearray(info["targets"][0]["elements"][0]["data"])
        for desc in ext_8192.apply_ad200_v1_od13(pay):
            log.append({"addr": 0x0800A73C, "offset": 0x0800A73C - fam.BASE,
                        "before": "1.1/1", "after": "1.3/1", "desc": desc})
        patched = dfuse.repack_dfu(patched, bytes(pay))
    return patched, log


def _verify_base(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    _ensure_ar_spec()
    if options is not None:
        norm = common.normalize_options(DEVICE, options)
        unlock_8192 = bool(norm.get("unlock_8192", False))
        eff_opts = ({**norm, "overdrive_11": False}
                    if (not unlock_8192 and norm.get("overdrive_level") == "off") else options)
    else:
        import dfuse
        pay = dfuse.unpack_dfu(patched)["targets"][0]["elements"][0]["data"]
        unlock_8192 = (pay[0x0800432E - fam.BASE] == 0x68)
        eff_opts = None
    if unlock_8192:
        res8 = [(len(patched) == SPEC.dfu_size,
                 "输出长度 %d 与原版 %d 一致" % (len(patched), SPEC.dfu_size))]
        import dfuse
        res8.extend(ext_8192.verify_ad200_v1_8192(patched))
        res8.append(hss_cm0.verify_first_gen(dfuse.unpack_dfu(patched)["payload"], 104))
        return res8
    is_od13, patched_chk, od13_res = ext_8192.check_and_revert_ad200_v1_od13(patched)
    if is_od13:
        base_opts = ({**common.normalize_options(DEVICE, options), "overdrive_level": "1.1"}
                     if options is not None else None)
        return fam.verify_model(SPEC, patched_chk, key, options=base_opts) + od13_res
    return fam.verify_model(SPEC, patched, key, options=eff_opts)


_PANEL = strobe_segment.section(DEVICE["id"], 40921)
DEVICE["out_size"] = _PANEL.source_size + _PANEL.size
DEVICE["notes"] += " 末项 F9 单独控制 TTL 接收。AU 自动，St 仅标准。"
DEVICE["usage"]["tip"] += " F9 选择 TTL 接收方式，首次和复位默认为 AU。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _PANEL.apply(DEVICE, _apply_base, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _PANEL.verify(DEVICE, _verify_base, patched, key, options)
