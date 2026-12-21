# -*- coding: utf-8 -*-
"""Godox AD400 Pro V1.50 —— 私有密钥「C.Fn LIGHT（背光）」开关 + 可选 1/512 超低功率补丁模块。

用户可见语义
------------
1. **私有密钥开关（必选核心）**：
   复用灯端 C.Fn 菜单第 5 项 **LIGHT**（索引 `4`，原版 LCD 背光 `0=12sec / 1=OFF / 2=ON`，
   RAM `0x200013EC = settings[4]`，随 Flash 参数记录自动掉电保存）作为私有密钥开关：
   * `LIGHT = ON (2)`              -> CC2500 SYNC1/0 = 16 位私有 KEY（拦截未配对原版引闪器）
   * `LIGHT = 12sec (0) / OFF (1)` -> CC2500 SYNC1/0 = 原版 `50024 // (ID + 1)`（官方 CH/ID 完整保留）
   原位 56 字节改写 `0x0800CAFC..0x0800CB33`（无 SCAL/延时）+ C.Fn 增/减处理函数
   1 字节即时生效重定向（`0x08005088` / `0x08009C8A`）+ 屏蔽全固件唯一功能读者
   （`0x08003938`），背光恒保持默认 12 秒自动熄灭。

2. **可选 `unlock_512`（默认关）：解锁 M 模式 `1/512`（0.1 EV 步进，`0x51..0x5A`）**：
   * 经 ROM 实测，AD400 Pro 表组初始化函数 `0x0800E52C` 管理的全部 3 套硬件表组中，
     原版 101 项 TTL 表（`0x08014048` / `0x08014464` / `0x08014880`）与 TTL-HSS 表
     （`0x080141B4` / `0x080145D0` / `0x080149EC`）在 `[20..100]` 与原版 M / M-HSS 表
     **81/81 逐字节完全一致**，且 `TTL[10]` 存有原版标定 `1/512` 脉宽：
     - Set 0：`75 µs`（1/256 为 `91 µs`，1/1 为 `4700 µs`）
     - Set 1：`71 µs`（1/256 为 `86 µs`，1/1 为 `5400 µs`）
     - Set 2：`70 µs`（1/256 为 `86 µs`，1/1 为 `5400 µs`）
   * 重定向 3 套表组的 RAM 指针初值至 `TTL[10]` / `TTL_HSS[10]`，并同步更新全部 7 路
     品牌闪光脉宽函数、7 路 HSS 函数及 `t0.1` 显示索引基准 `0x50 -> 0x5A`（Multi 档位
     仍止步 `0x50`，且索引平移与表基址平移精确抵消，Multi 脉宽零漂移）。
   * **强制越界防护（4 类 10 处）**：
     - 全部 7 路品牌闪光函数 + `t0.1` 的稳定色温（CT）查表钳位 `max(0, (0x5A-power)-10)`
       （防止 81 项 CT 表越界，1/512 稳态等于 1/256 色温脉宽 143/115 µs）；
     - 电容充电电压目标 `0x08007792` 钳位 `power <= 0x50`（防下溢，稳态保持 240/270V）；
     - 热累计查表 `0x080099A4` 钳位 `power <= 0x50`（防越界读 `0x08014AB6+82 = 6`）；
     - 比例造型灯查表 `0x0800AC1A` 钳位 `power <= 0x50`（防越界读 `byte 82 = 6` 导致 1/512 反升至 28%）。
   * 扩展主屏显示 `0x08006614` 支持 `1/512` 及 `+0.1..+0.9`，放开 `-` 键、Flash 载入与
     RF `0xBC` M 功率上限至 `0x5A`（RF Multi 仍钳位 `0x50`）。
   * 代码洞位于重定向后永久失活的 2 张原版 M-HSS 表（`0x08014114` 160 B + `0x08014530` 160 B，零文件增容）。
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
    "id": "ad400",
    "name": "Godox AD400 Pro",
    "kind": "flash",
    "model": "AD400 Pro",
    "firmware_version": "V9.1.2",
    "image": "devices/ad400/firmware/AD400pro_V1.50.bin",
    "base": 0x08003000,
    "sha256": "7eea75d17dea9d0ab8345ea4410148305ffb755b241132e3c5facd936a429dcb",
    "out_name": "AD400pro_V1.50_key{key:04X}.bin",
    "container_name": "AD400Pro_V1.50_key{key:04X}_container.bin",
    "notes": "版本显示 Ver9.1.2；C.Fn 菜单扩容 13->14 新增独立 KEY 3 态开关（RAM 0x200013F5，Flash 字 0xBC 掉电保存：OFF / ON / AR 抗重放），"
             "原版 LIGHT（背光，项 4）100% 完整还原；SLAVE 改标为 RX；全 16 组 (A..F, 0..9, ALL=0x50) 无条件解锁；"
             "默认开启抗重放（12B SPECK-64/128 滚动码+白化+频偏+封堵盲闪）、M 模式（含正常/光引闪/无线 RX）1/1024 与途径 A 1.1/1（含 RF 0xFE）及主屏 [KEY] 锁标",
    "usage": {
        "on": "C.Fn 菜单第 14 项 KEY 设为 ON（普通私有 KEY）或 AR（抗重放模式）",
        "tip": "独立 KEY 菜单项位于 C.Fn 第 4 页 RESET 下方，原版 LIGHT 背光与无线 ID (01..99) 100% 完好；支持全 16 组与 1/1024..1/1..1.1/1（含 RF 0xFE）",
        "toggle": "按 MENU 进入 C.Fn 翻至第 4 页 KEY，旋钮切换 OFF / ON / AR（抗重放）（即时生效）",
        "on_state": "ON 态：CC2500 同步字切换为私有 KEY^ID 并点亮主屏 [KEY] 徽章；AR 态（抗重放）：同步启用 12B SPECK-64/128 滚动码+32 位 MAC+硬件白化+密钥频偏并拦截盲闪",
        "off_state": "CC2500 同步字与物理层回到原版 50024/(ID+1) 4B 模式，主屏 [KEY] 徽章熄灭，完全兼容原版引闪器",
        "indicator": "主屏右上角 [KEY] 徽章实时指示 + C.Fn 第 4 页独立 KEY 显示 OFF / ON / AR + 版本号 Ver9.1.2",
        "side_effect": "无（原版 LIGHT 背光、稳定色温、无线 ID 均 100% 保留原版行为）",
        "persistence": "是（独立 KEY/抗重放状态随 Flash 参数记录字 0xBC 掉电自动保存）",
    },
    "options": [
        antireplay.ANTI_REPLAY_OPTION,
        {
            "id": "unlock_1024",
            "label": "解锁 1/1024 超低功率档位",
            "description": "M 模式由 1/256 一路下探至 1/1024（0.1 EV 步进，复用 3 表组原版 TTL 标定 61/59/57µs，主屏完整显示 1/1024，含全部 7 品牌/HSS 与电压/色温/热累计/比例造型灯越界防护）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "1024", False: "no1024"},
        },
        {
            "id": "unlock_512",
            "label": "兼容旧版 1/512 档位（关闭 1/1024 时生效）",
            "description": "向后兼容选项：显式关闭 1/1024 并开启此项时仍可安全解锁至 1/512（75/71/70µs）",
            "type": "bool",
            "default": False,
            "filename_tag": {True: "512", False: ""},
        },
        {
            "id": "overdrive_11",
            "label": "1.1/1 满放压榨档（途径 A，不改高压充电电压）",
            "description": "在标准 1/1 之上新增独立 1.1/1 档位（拨轮 1/2+0.9 <-> 1/1 <-> 1.1/1）：保持原版高压电容充电目标电压不变，安全延长全部 7 品牌/3 表组 1/1 脉宽 1.625×（4700/5400µs -> 7637/8775µs）并仅在该档放行补偿末级钳位至 9500µs，点阵主屏独立显示 1.1/1（关则彻底还原原版 1/1）",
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
    "0c4a10b5411c1046f6f7f4fa0446010a042001f074fbe1b2052001f070fb"
    "142001f034fa332001f0cbfb7d20c00001f02dfa10bd68c30000"
)
assert len(_ORIG_SYNC_FN) == 56

# 1/512 代码洞（4 字节对齐，位于重定向后零引用的原版 M_HSS0 / M_HSS1 表内）
_CAVE1_BASE = 0x08014114   # 0x08014112 + 2 (160 B available)
_CAVE1_ORIG = bytes.fromhex(
    "1332143214321432143215321532153216321632173217321731173118311831"
    "19311a311a311b311c311c311d311d311e311e311f311f301f2f1f2e1f2d1f2c"
    "1f2b1f2a1f291f291f2820282128222823282428262827282728282828282827"
    "2826282428232822282128202820281f281e291e2b1e2d1e2e1e301e321e331e"
    "341e351e371e391e3b1e3c1e3e1e401e421e441e461e481e4b1e501e551e5a1e"
)
assert len(_CAVE1_ORIG) == 160

_CAVE2_BASE = 0x08014530   # 0x0801452E + 2 (160 B available)
_CAVE2_ORIG = bytes.fromhex(
    "1032113211321132123212321232123213321332133214321432153215321532"
    "163216321732173218321832193219321a321b321b321c321c321d321e321f32"
    "1f311f301f2f1f2e1f2d1f2c1f2b1f2a202a212a222a232a242a242a252a262a"
    "272a282a282928282827282628252823282228212820281f291e2b1e2c1e2e1e"
    "2f1e311e321e341e361e381e3a1e3d1e3f1e411e441e461e481e4e1e541e5a1e"
)
assert len(_CAVE2_ORIG) == 160

_VEC_CAVE_BASE = 0x08003090  # 未使用的中断向量槽 vec[36..41] (24 B 连续 Default_Handler 0x080030E7)
_VEC_CAVE_ORIG = b"\xe7\x30\x00\x08" * 6

# 独立 C.Fn 第 14 项 KEY 开关地址（紧邻原 settings[0..12] 0x200013E8..0x200013F4 的零初始化未使用字节）
_KEY_FLAG_ADDR = 0x200013F5

_UI_CAVE_BASE = 0x0801494C  # 0x0801494A + 2 (Set2 M_HSS2 160 B，重定向后零引用)
_UI_CAVE_ORIG = bytes.fromhex(
    "1132113212321232123212321232133213321332133214321432153215321532"
    "163216321732173218321832193219321a321b321b321c321c321d321e321e32"
    "1f321f311f311f301f2f1f2e1f2d1f2c1f2b1f291f2820282128222823282428"
    "252826282728272828282827282628242823282228212820281e291e2b1e2c1e"
    "2e1e2f1e301e321e341e361e381e3b1e3d1e401e431e451e481e4e1e541e5a1e"
)
assert len(_UI_CAVE_ORIG) == 160

# 3 套表组的原版 TTL[0/10/20] / TTL_HSS[0/10/20] 基址
_TTL0_1024     = 0x08014048  # TTL0[0]  (61 µs)
_TTL_HSS0_1024 = 0x080141B4  # TTL_HSS0[0] ((18, 50))
_TTL1_1024     = 0x08014464  # TTL1[0]  (59 µs)
_TTL_HSS1_1024 = 0x080145D0  # TTL_HSS1[0] ((16, 50))
_TTL2_1024     = 0x08014880  # TTL2[0]  (57 µs)
_TTL_HSS2_1024 = 0x080149EC  # TTL_HSS2[0] ((17, 50))

_TTL0_512      = 0x0801405C  # TTL0[10] (75 µs)
_TTL_HSS0_512  = 0x080141C8  # TTL_HSS0[10]
_TTL1_512      = 0x08014478  # TTL1[10] (71 µs)
_TTL_HSS1_512  = 0x080145E4  # TTL_HSS1[10]
_TTL2_512      = 0x08014894  # TTL2[10] (70 µs)
_TTL_HSS2_512  = 0x08014A00  # TTL_HSS2[10]
_TTL0_256      = 0x08014070  # TTL0[20] (与 M_TBL0 81 项逐字节相同)
_TTL1_256      = 0x0801448C  # TTL1[20] (与 M_TBL1 81 项逐字节相同)
_TTL2_256      = 0x080148A8  # TTL2[20] (与 M_TBL2 81 项逐字节相同)
_TTL_HSS2_256  = 0x08014A14  # TTL_HSS2[20] (与 M_HSS2 81 项逐字节相同)

# 1.1/1 安全满放独立状态槽（零初始化 .bss 0x2000023C..0x20001837 内零引用字节）与独立代码洞
# 位于重定向至 TTL0[20]/TTL1[20] 后零引用的原版 Set0/Set1 M 表内，与 1/1024 及 UI 洞完全分离
_OD11_FLAG = 0x20001400
_NTTL_STATE_RAM = 0x20001404  # 4B 多品牌 Native TTL 状态块 (+0=HDR,+1=WIRE,+2=MASK,+3=EFF，零初始化 .bss)
_NTTL_C1_VA = 0x0800DF2E      # 48B delay_us 副本洞 #1 (65 callers -> 0x0800DF88)
_NTTL_C2_VA = 0x0800E330      # 48B delay_us 副本洞 #2 (14 callers -> 0x0800DF88，B.N 跨度 +1026B)
_NTTL_DELAY_KEEP = 0x0800DF88
_NTTL_DELAY_CALLERS: tuple[tuple[int, tuple[int, ...]], ...] = (
    (0x0800DF2E, (
        0x080035E4, 0x080040F6, 0x08004108, 0x08004118, 0x08004130, 0x08004180, 0x08004190, 0x080052E6,
        0x08006F24, 0x08006F34, 0x08006F40, 0x080072DA, 0x080072EA, 0x08007580, 0x08007592, 0x0800763E,
        0x0800768A, 0x08007B28, 0x08007BA4, 0x08007DE6, 0x08009FC4, 0x0800A024, 0x0800A094, 0x0800A2D0,
        0x0800A532, 0x0800A542, 0x0800A552, 0x0800A56A, 0x0800A594, 0x0800A5CA, 0x0800A5DA, 0x0800AE3A,
        0x0800AE4A, 0x0800AEA4, 0x0800AEB4, 0x0800B1C0, 0x0800B6EE, 0x0800B6FE, 0x0800B94E, 0x0800B95E,
        0x0800B970, 0x0800B980, 0x0800B98E, 0x0800BA9E, 0x0800BDC8, 0x0800BDDE, 0x0800C24A, 0x0800C262,
        0x0800C696, 0x0800C6C2, 0x0800C6D2, 0x0800D824, 0x0800D9D8, 0x0800DA4E, 0x0800DA5E, 0x0800DA6E,
        0x0800DA90, 0x0800DAC4, 0x0800DB00, 0x0800DB10, 0x0800DBB8, 0x0800DBC8, 0x0800DC5C, 0x0800DCAA,
        0x0800DF6C,
    )),
    (0x0800E330, (
        0x0800E388, 0x0800E398, 0x0800E3C6, 0x0800E3FE, 0x0800E414, 0x0800E432, 0x0800E466, 0x0800E476,
        0x0800E49C, 0x0800E4AC, 0x0800E4BC, 0x0800E4E2, 0x0800E500, 0x0800E510,
    )),
)
_OD11_CAVE1_BASE = 0x08013E64  # Set0 M_TBL0 + 2 (160 B available)
_OD11_CAVE1_ORIG = bytes.fromhex(
    "5d005f0061006300660068006b006d006f0071007400760079007c0080008300"
    "87008a008e009100950099009d00a200a700ac00b100b600bb00c100c600cc00"
    "d200d900e000e800f000f8000001090113011d012701310140014f015e016d01"
    "7c0190019f01b301c701db01f401120230024e0276029e02c602ee022a036603"
    "9803d4031a047e04e20478050e06a4063a070208fc088c0a1c0cac0d04105c12"
)
assert len(_OD11_CAVE1_ORIG) == 160

_OD11_CAVE2_BASE = 0x08014280  # Set1 M_TBL1 + 2 (160 B available)
_OD11_CAVE2_ORIG = bytes.fromhex(
    "58005a005c005e00600062006400660068006a006d0070007300760079007b00"
    "7e008100840087008c009000950099009e00a300a700ac00b000b500bc00c400"
    "cb00d300da00e100e900f000f800ff000b01160122012d013901440150015b01"
    "670172018a01a201ba01d201ea0102021a0232024a0262029402c602f8023403"
    "7003ac03e8033b048f04e2044605aa0572063a0702082e098c0a480dcc101815"
)
assert len(_OD11_CAVE2_ORIG) == 160

_OD11_CAVE3_BASE = 0x0801469C  # Set2 M_TBL2 + 2 (160 B available)
_OD11_CAVE3_ORIG = bytes.fromhex(
    "58005a005c005e00610063006500670069006b006e007100740077007a007d00"
    "80008300860089008e00920097009b00a000a500a900ae00b200b700bf00c600"
    "ce00d500dd00e400ec00f300fb0002010f011b012801350142014e015b016801"
    "740181019b01b501cf01e90103021d02370251026b028502b002dc0207034603"
    "8403c30301046504c9042d05bb054806d60602082e095a0a860b480dd20f1815"
)
assert len(_OD11_CAVE3_ORIG) == 160


def _build_caves(is_1024: bool) -> tuple[bytes, bytes, dict[str, int]]:
    ct_off = 20 if is_1024 else 10
    max_pwr = 0x64 if is_1024 else 0x5A
    max_quot = 10 if is_1024 else 9

    # ---- Cave 1 @ 0x08014114 (<= 160 B)：全部 6 个安全钳位子程序 ----
    a1 = cm0_flash.Asm(_CAVE1_BASE)

    # 1. ct_r1r5: 替代 6 处品牌 CT 尾部 `ldr r1,[r1,#0x1c]; lsls r0,r5,#2; adds r0,r0,r1; ldrh r0,[r0,#2]`
    a1.label("ct_r1r5")
    a1.emit(cm0_flash.t_ldr_imm(1, 1, 0x1C))
    a1.emit(cm0_flash.t_cmp_imm(5, ct_off))
    a1.branch("bhs", "ct1_sub")
    a1.emit(cm0_flash.t_movs_imm(0, 0))
    a1.branch("b", "ct1_ld")
    a1.label("ct1_sub")
    a1.emit(cm0_flash.t_mov(0, 5))
    a1.emit(cm0_flash.t_subs_imm8(0, ct_off))
    a1.label("ct1_ld")
    a1.emit(cm0_flash.t_lsls_imm(0, 0, 2))
    a1.emit(cm0_flash.t_adds_reg(0, 0, 1))
    a1.emit(cm0_flash.t_ldrh_imm(0, 0, 2))
    a1.emit(cm0_flash.t_bx_lr())

    # 2. ct_r4r1: 替代品牌 #4 CT 尾部 `lsls r0,r1,#2; ldr r1,[r4,#0x1c]; adds r0,r0,r1; ldrh r0,[r0,#2]`
    a1.label("ct_r4r1")
    a1.emit(cm0_flash.t_cmp_imm(1, ct_off))
    a1.branch("bhs", "ct4_sub")
    a1.emit(cm0_flash.t_movs_imm(0, 0))
    a1.branch("b", "ct4_ld")
    a1.label("ct4_sub")
    a1.emit(cm0_flash.t_mov(0, 1))
    a1.emit(cm0_flash.t_subs_imm8(0, ct_off))
    a1.label("ct4_ld")
    a1.emit(cm0_flash.t_ldr_imm(1, 4, 0x1C))
    a1.emit(cm0_flash.t_lsls_imm(0, 0, 2))
    a1.emit(cm0_flash.t_adds_reg(0, 0, 1))
    a1.emit(cm0_flash.t_ldrh_imm(0, 0, 2))
    a1.emit(cm0_flash.t_bx_lr())

    # 3. t01_ct: 替代 0x08005804 `ldr r1,=0x08013F04; lsls r0,r0,#2; adds r0,r0,r1; ldrh r0,[r0,#2]`
    a1.label("t01_ct")
    a1.emit(cm0_flash.t_cmp_imm(0, ct_off))
    a1.branch("bhs", "tc_sub")
    a1.emit(cm0_flash.t_movs_imm(0, 0))
    a1.branch("b", "tc_ld")
    a1.label("tc_sub")
    a1.emit(cm0_flash.t_subs_imm8(0, ct_off))
    a1.label("tc_ld")
    a1.ldr_pc(1, "lit_ct0")
    a1.emit(cm0_flash.t_lsls_imm(0, 0, 2))
    a1.emit(cm0_flash.t_adds_reg(0, 0, 1))
    a1.emit(cm0_flash.t_ldrh_imm(0, 0, 2))
    a1.emit(cm0_flash.t_bx_lr())

    # 4. volt: 替代 0x08007792 `movs r1,#0x50; subs r0,r1,r0`
    a1.label("volt")
    a1.emit(cm0_flash.t_movs_imm(1, 0x50))
    a1.emit(cm0_flash.t_cmp_reg(0, 1))
    a1.branch("bls", "v_ok")
    a1.emit(cm0_flash.t_mov(0, 1))
    a1.label("v_ok")
    a1.emit(cm0_flash.t_subs_reg(0, 1, 0))
    a1.emit(cm0_flash.t_bx_lr())

    # 5. thermal: 替代 0x080099A4 `ldrb r2,[r2]; ldrb r0,[r0,r2]`
    a1.label("thermal")
    a1.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
    a1.emit(cm0_flash.t_cmp_imm(2, 0x50))
    a1.branch("bls", "th_ok")
    a1.emit(cm0_flash.t_movs_imm(2, 0x50))
    a1.label("th_ok")
    a1.emit(cm0_flash.t_ldrb_reg(0, 0, 2))
    a1.emit(cm0_flash.t_bx_lr())

    # 6. modeling: 替代 0x0800AC1A `ldrb r1,[r1]; ldrb r1,[r6,r1]`
    a1.label("modeling")
    a1.emit(cm0_flash.t_ldrb_imm(1, 1, 0))
    a1.emit(cm0_flash.t_cmp_imm(1, 0x50))
    a1.branch("bls", "md_ok")
    a1.emit(cm0_flash.t_movs_imm(1, 0x50))
    a1.label("md_ok")
    a1.emit(cm0_flash.t_ldrb_reg(1, 6, 1))
    a1.emit(cm0_flash.t_bx_lr())

    # 7. rf: 替代 0x0800C3BE（M=0x20000133 -> max_pwr, Multi=0x20000134 -> 0x50）
    a1.label("rf")
    a1.emit(cm0_flash.t_uxtb(1, 0))
    a1.emit(cm0_flash.t_cmp_imm(1, 0x33))
    a1.branch("beq", "rf_m")
    a1.emit(cm0_flash.t_movs_imm(1, 0x50))
    a1.branch("b", "rf_chk")
    a1.label("rf_m")
    a1.emit(cm0_flash.t_movs_imm(1, max_pwr))
    a1.label("rf_chk")
    a1.emit(cm0_flash.t_strb_imm(2, 0, 0))
    a1.emit(cm0_flash.t_cmp_reg(2, 1))
    a1.branch("bls", "rf_ret")
    a1.emit(cm0_flash.t_cmp_imm(2, 0xFF))
    a1.branch("beq", "rf_ret")
    a1.emit(cm0_flash.t_strb_imm(1, 0, 0))
    a1.label("rf_ret")
    a1.emit(cm0_flash.t_bx_lr())

    a1.align4()
    a1.label("lit_ct0")
    a1.word(0x08013F04)
    cave1 = a1.finish()
    assert len(cave1) <= len(_CAVE1_ORIG), len(cave1)

    # ---- Cave 2 @ 0x08014530 (<= 160 B)：主屏数字表 + 1/1024 四位渲染 ----
    a2 = cm0_flash.Asm(_CAVE2_BASE)

    # 8. disp: 输入 r0=(max_pwr-power)/10, r2=y_big, r4=x_base
    #    - 1/1024 (r0==0 或超限) 直接绘制 6 字符 "1/1024" 并返回 r7=10
    #    - 1/512..1/1 返回 r7,r6,r5 三位数字
    a2.label("disp")
    a2.emit(cm0_flash.t_uxtb(0, 0))
    a2.emit(cm0_flash.t_cmp_imm(0, max_quot))
    a2.branch("bls", "d_ok")
    a2.ldr_pc(1, "lit_m_pwr")
    a2.emit(cm0_flash.t_movs_imm(3, max_pwr))
    a2.emit(cm0_flash.t_strb_imm(3, 1, 0))
    a2.emit(cm0_flash.t_movs_imm(0, 0))
    a2.label("d_ok")
    if is_1024:
        a2.emit(cm0_flash.t_cmp_imm(0, 0))
        a2.branch("beq", "d_1024")
        a2.emit(cm0_flash.t_subs_imm8(0, 1))
    a2.emit(cm0_flash.t_lsls_imm(1, 0, 1))
    a2.emit(cm0_flash.t_adds_reg(1, 1, 0))
    a2.ldr_pc(2, "lit_disp_tbl")
    a2.emit(cm0_flash.t_adds_reg(1, 1, 2))
    a2.emit(cm0_flash.t_ldrb_imm(7, 1, 0))
    a2.emit(cm0_flash.t_ldrb_imm(6, 1, 1))
    a2.emit(cm0_flash.t_ldrb_imm(5, 1, 2))
    a2.emit(cm0_flash.t_bx_lr())

    if is_1024:
        # 使用紧凑 12B 规格表逐一绘制 '1', '/', '1', '0', '2', '4'
        a2.label("d_1024")
        a2.emit(cm0_flash.t_push(0xF0, lr=True))
        a2.emit(cm0_flash.t_mov(5, 2))       # y_big
        a2.emit(cm0_flash.t_mov(6, 4))       # x_base
        a2.ldr_pc(7, "lit_s1024")
        a2.emit(cm0_flash.t_movs_imm(4, 0))
        a2.label("d1k_lp")
        a2.emit(cm0_flash.t_ldrb_reg(3, 7, 4))  # bits: [7]=is_big, [6:0]=glyph
        a2.emit(cm0_flash.t_adds_imm8(4, 1))
        a2.emit(cm0_flash.t_ldrb_reg(1, 7, 4))
        a2.emit(cm0_flash.t_adds_imm8(4, 1))
        a2.emit(cm0_flash.t_subs_imm8(1, 16))   # signed offset = byte - 16
        a2.emit(cm0_flash.t_adds_reg(1, 6, 1))
        a2.emit(cm0_flash.t_uxtb(1, 1))
        a2.emit(cm0_flash.t_movs_imm(2, 0x7F))
        a2.emit(cm0_flash.t_ands(2, 3))
        a2.emit(cm0_flash.t_lsrs_imm(0, 3, 7))
        a2.branch("bne", "d1k_big")
        a2.emit(cm0_flash.t_adds_ri(0, 5, 1))
        a2.emit(cm0_flash.t_uxtb(0, 0))
        a2.bl(0x08005B18)
        a2.branch("b", "d1k_nx")
        a2.label("d1k_big")
        a2.emit(cm0_flash.t_mov(0, 5))
        a2.bl(0x08005BE4)
        a2.label("d1k_nx")
        a2.emit(cm0_flash.t_cmp_imm(4, 12))
        a2.branch("blo", "d1k_lp")
        a2.emit(cm0_flash.t_movs_imm(7, 10))
        a2.emit(cm0_flash.t_pop(0x70))
        a2.emit(cm0_flash.t_add_sp(4))       # 跳过 r7（保留哨兵值 10）
        a2.emit(cm0_flash.t_pop(0, pc=True))

    a2.align4()
    a2.label("lit_m_pwr")
    a2.word(0x20000133)
    if is_1024:
        a2.label("lit_s1024")
        s_addr = a2.here() + 4
        a2.word(s_addr)
        assert a2.here() == s_addr
        # 每项 2B: [is_big<<7 | glyph, x_off + 16] (1/1024 -> 47,59,64,81,104,127)
        a2.emit(bytes([
            0x01, 16 - 11,  # keep two blank columns before the slash
            0x0D, 16 + 1,
            0x81, 16 + 6,
            0x80, 16 + 23,
            0x82, 16 + 46,
            0x84, 16 + 69,
        ]))
    a2.label("lit_disp_tbl")
    tbl_addr = a2.here() + 4
    a2.word(tbl_addr)
    assert a2.here() == tbl_addr
    a2.emit(bytes([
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
    ]))
    cave2 = a2.finish()
    assert len(cave2) <= len(_CAVE2_ORIG), len(cave2)

    labels = {}
    labels.update(a1.labels)
    labels.update(a2.labels)
    return cave1, cave2, labels


def _build_power_patches(
    _data: bytes, is_1024: bool, *, is_od11: bool = False
) -> list[tuple[int, bytes, bytes, str]]:
    cave1, cave2, labels = _build_caves(is_1024)
    nop4 = b"\x00\xbf\x00\xbf"
    max_pwr = 0x64 if is_1024 else 0x5A
    tag = "1/1024" if is_1024 else "1/512"

    t0 = _TTL0_1024 if is_1024 else _TTL0_512
    h0 = _TTL_HSS0_1024 if is_1024 else _TTL_HSS0_512
    t1 = _TTL1_1024 if is_1024 else _TTL1_512
    h1 = _TTL_HSS1_1024 if is_1024 else _TTL_HSS1_512
    t2 = _TTL2_1024 if is_1024 else _TTL2_512
    h2 = _TTL_HSS2_1024 if is_1024 else _TTL_HSS2_512

    # Display switch @ 0x0800663A (18 B)
    a_d = cm0_flash.Asm(0x0800663A)
    a_d.emit(cm0_flash.t_ldr_sp(2, 0x0C))
    a_d.bl(labels["disp"])
    if is_1024:
        a_d.emit(cm0_flash.t_cmp_imm(7, 10))
        a_d.branch("bne", 0x080066C4)
        a_d.emit(cm0_flash.t_ldr_sp(0, 0x0C))
        a_d.emit(cm0_flash.t_adds_imm8(0, 1))
        a_d.emit(cm0_flash.t_str_sp(0, 0x00))
        a_d.branch("b", 0x08006718)
    else:
        a_d.branch("b", 0x080066C4)
    while len(a_d.code) < 18:
        a_d.emit(cm0_flash.t_nop())
    disp_new = a_d.finish()

    # RF clamp @ 0x0800C3BE (12 B): bl rf; b 0x0800C462; nop; nop; nop
    a_rf = cm0_flash.Asm(0x0800C3BE)
    a_rf.bl(labels["rf"])
    a_rf.branch("b", 0x0800C462)
    while len(a_rf.code) < 12:
        a_rf.emit(cm0_flash.t_nop())
    rf_new = a_rf.finish()

    patches: list[tuple[int, bytes, bytes, str]] = [
        (_CAVE1_BASE, _CAVE1_ORIG[: len(cave1)], cave1, f"{tag} 代码洞 #1（CT/t0.1/电压/热累计/造型灯越界钳位）"),
        (_CAVE2_BASE, _CAVE2_ORIG[: len(cave2)], cave2, f"{tag} 代码洞 #2（RF 区分限幅 + {tag} 屏幕数字表）"),
        # 3 表组指针重定向至 TTL[0/10] / TTL_HSS[0/10]
        (0x0800E5D8, bytes.fromhex("623e0108"), struct.pack("<I", t0), f"{tag}：Set 0 M 表 -> TTL0"),
        (0x0800E5E4, bytes.fromhex("12410108"), struct.pack("<I", h0), f"{tag}：Set 0 HSS 表 -> TTL_HSS0"),
        (0x0800E5FC, bytes.fromhex("7e420108"), struct.pack("<I", t1), f"{tag}：Set 1 M 表 -> TTL1"),
        (0x0800E608, bytes.fromhex("2e450108"), struct.pack("<I", h1), f"{tag}：Set 1 HSS 表 -> TTL_HSS1"),
        (0x0800E618, bytes.fromhex("9a460108"), struct.pack("<I", t2), f"{tag}：Set 2 M 表 -> TTL2"),
        (0x0800E624, bytes.fromhex("4a490108"), struct.pack("<I", h2), f"{tag}：Set 2 HSS 表 -> TTL_HSS2"),
        # Dial / Flash load / RF / Display / t0.1
        (0x08006630, bytes.fromhex("5020"), bytes([max_pwr, 0x20]), f"{tag}：主屏显示基准 0x50 -> 0x{max_pwr:02X}"),
        (0x0800663A, bytes.fromhex("0006000e12d0012829d002282bd003282cd0"), disp_new, f"{tag}：主屏显示扩展至 {tag}"),
        (0x0800671C, bytes.fromhex("5020"), bytes([max_pwr, 0x20]), f"{tag}：主屏 +0.1..+0.9 小数档基准 0x50 -> 0x{max_pwr:02X}"),
        (0x08005750, bytes.fromhex("5022"), bytes([max_pwr, 0x22]), f"{tag}：t0.1 普通 M 索引基准 0x50 -> 0x{max_pwr:02X}"),
        (0x0800586C, bytes.fromhex("623e0108"), struct.pack("<I", t0), f"{tag}：t0.1 普通 M 表基址 -> TTL0"),
        (0x08005804, bytes.fromhex("1c49800040184088"), cm0_flash.t_bl(0x08005804, labels["t01_ct"]) + nop4, f"{tag} 安全防护：t0.1 色温查表防越界"),
        # 电压 / 热累计 / 比例造型灯安全钳位
        (0x08007792, bytes.fromhex("5021081a"), cm0_flash.t_bl(0x08007792, labels["volt"]), f"{tag} 安全防护：电容充电电压查表钳位 power<=0x50（防下溢）"),
        (0x080099A4, bytes.fromhex("1278805c"), cm0_flash.t_bl(0x080099A4, labels["thermal"]), f"{tag} 安全防护：热累计查表钳位 power<=0x50（防越界读）"),
        (0x0800AC1A, bytes.fromhex("0978715c"), cm0_flash.t_bl(0x0800AC1A, labels["modeling"]), f"{tag} 安全防护：比例造型灯查表钳位 power<=0x50（防越界反升）"),
    ]
    if not is_od11:
        patches.extend([
            (0x080050D0, bytes.fromhex("5028"), bytes([max_pwr, 0x28]), f"{tag}：减键 M 功率下探上限 0x50 -> 0x{max_pwr:02X}"),
            (0x0800BEFA, bytes.fromhex("502b"), bytes([max_pwr, 0x2B]), f"{tag}：Flash 载入校验放开 M 上限至 0x{max_pwr:02X}"),
            (0x0800C3BE, bytes.fromhex("502a02704ed9ff2af7d14be0"), rf_new, f"{tag}：RF 0xBC M 接收 0x{max_pwr:02X}（Multi 仍钳位 0x50）"),
        ])
    patches.append((0x0800BEEE, bytes.fromhex("5024"), bytes([max_pwr, 0x24]), f"{tag}：Flash 载入钳位基值 0x50 -> 0x{max_pwr:02X}"))

    # 全部 7 路品牌 M/Multi 脉宽函数 + 7 路 CT 越界防护 + 7 路 HSS 函数
    brand_m_r5 = (
        (1, 0x08003EF4, 0x08003F92, 0x08004052),
        (2, 0x08007136, 0x080071A8, 0x08007236),
        (3, 0x0800A2FE, 0x0800A370, 0x0800A3FE),
        (5, 0x0800B546, 0x0800B5B8, 0x0800B646),
        (6, 0x0800B7A6, 0x0800B818, 0x0800B8A6),
        (7, 0x0800C52A, 0x0800C59C, 0x0800C62A),
    )
    for idx, m_addr, ct_addr, hss_addr in brand_m_r5:
        patches.append((m_addr, bytes.fromhex("5025"), bytes([max_pwr, 0x25]), f"{tag}：品牌路径 #{idx} M/Multi 基准 0x50 -> 0x{max_pwr:02X}"))
        patches.append((ct_addr, bytes.fromhex("c969a80040184088"), cm0_flash.t_bl(ct_addr, labels["ct_r1r5"]) + nop4, f"{tag} 安全防护：品牌路径 #{idx} 色温查表防越界"))
        patches.append((hss_addr, bytes.fromhex("5025"), bytes([max_pwr, 0x25]), f"{tag}：品牌路径 #{idx} HSS 基准 0x50 -> 0x{max_pwr:02X}"))

    # 品牌路径 #4 使用 r1/r4 寄存器
    patches.append((0x0800AFD2, bytes.fromhex("5021"), bytes([max_pwr, 0x21]), f"{tag}：品牌路径 #4 M/Multi 基准 0x50 -> 0x{max_pwr:02X}"))
    patches.append((0x0800B066, bytes.fromhex("8800e16940184088"), cm0_flash.t_bl(0x0800B066, labels["ct_r4r1"]) + nop4, f"{tag} 安全防护：品牌路径 #4 色温查表防越界"))
    patches.append((0x0800B124, bytes.fromhex("5021"), bytes([max_pwr, 0x21]), f"{tag}：品牌路径 #4 HSS 基准 0x50 -> 0x{max_pwr:02X}"))

    return patches


def _build_ui_cave() -> tuple[bytes, bytes, int]:
    """在空闲向量槽 (0x08003090) 与 Set2 M_HSS2 (0x0801494C) 生成主屏跳板 + [KEY] 徽章绘制例程。"""
    ah = cm0_flash.Asm(_UI_CAVE_BASE)
    cm0_flash.emit_dotmatrix_ui_hook(
        ah, "ui_hook", fb_addr=0x200004E8, key_flag_addr=_KEY_FLAG_ADDR, key_on_value=1, pill_x=180, divider_x=47,
    )
    ui_blob = ah.finish()
    assert len(ui_blob) <= len(_UI_CAVE_ORIG), len(ui_blob)

    at = cm0_flash.Asm(_VEC_CAVE_BASE)
    at.label("ui_tramp")
    at.emit(cm0_flash.t_orrs(5, 2))
    at.emit(cm0_flash.t_strb_imm(5, 1, 0))
    at.emit(cm0_flash.t_cmp_imm(0, 0xF0))
    at.branch("blo", "u_fast")
    at.emit(cm0_flash.t_push(0x0F, lr=True))
    at.bl(ah.labels["ui_hook"])
    at.emit(cm0_flash.t_pop(0x0F))
    at.emit(cm0_flash.t_cmp_imm(0, 0xF0))  # C=1 确保回流后不再跳转循环
    at.emit(cm0_flash.t_pop(0, pc=True))
    at.label("u_fast")
    at.emit(cm0_flash.t_bx_lr())
    tramp_blob = at.finish()
    assert len(tramp_blob) <= len(_VEC_CAVE_ORIG), len(tramp_blob)
    return ui_blob, tramp_blob, at.labels["ui_tramp"]


def _build_od11_patches(max_pwr: int, *, power_active: bool) -> list[tuple[int, bytes, bytes, str]]:
    """在 Set0/Set1 原 M 表洞 (0x08013E64, 0x08014280) 构建 1.1/1 独立额外档位。"""
    # ---- Cave 1 @ 0x08013E64 (<= 160 B)：muldiv 统一缩放+末级钳位 / t0.1 / 状态检查 / 显示 ----
    a1 = cm0_flash.Asm(_OD11_CAVE1_BASE)

    # is_od11_m() -> r0=1 iff non-HSS M mode && M_PWR==0 && OD11!=0 (preserves r1..r7)
    a1.label("chk")
    a1.ldr_pc(0, "p_mode")
    a1.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a1.emit(cm0_flash.t_movs_imm(3, 0x13))
    a1.emit(cm0_flash.t_ands(0, 3))
    a1.emit(cm0_flash.t_cmp_imm(0, 1))
    a1.branch("bne", "chk_no")
    a1.ldr_pc(0, "p_pwr")
    a1.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a1.emit(cm0_flash.t_cmp_imm(0, 0))
    a1.branch("bne", "chk_no")
    a1.ldr_pc(0, "p_od")
    a1.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a1.emit(cm0_flash.t_cmp_imm(0, 0))
    a1.branch("beq", "chk_no")
    a1.emit(cm0_flash.t_movs_imm(0, 1))
    a1.emit(cm0_flash.t_bx_lr())
    a1.label("chk_no")
    a1.emit(cm0_flash.t_movs_imm(0, 0))
    a1.emit(cm0_flash.t_bx_lr())

    # 1. od_muldiv(r0=pulse_us, r1=V_adc, r2=Vref): 1.1/1 时缩放 r0=(r0*13)>>3 且末级上限=9500µs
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
    a1.emit(cm0_flash.t_mov(4, 3))       # save cap in r4 across bl
    a1.bl(0x080030F0)
    a1.emit(cm0_flash.t_cmp_reg(0, 4))
    a1.branch("bls", "md_ux")
    a1.label("md_ret_r4")
    a1.emit(cm0_flash.t_mov(0, 4))
    a1.label("md_ux")
    a1.emit(cm0_flash.t_uxth(0, 0))
    a1.emit(cm0_flash.t_pop((1 << 4) | (1 << 5) | (1 << 6), pc=True))

    # 2. od_t01(r0=pulse*9, r1=10) -> 1.1/1 时缩放 r0=(r0*13)>>3 后调用 0x080030F0
    a1.label("t01")
    a1.emit(cm0_flash.t_push((1 << 4) | (1 << 5), lr=True))
    a1.emit(cm0_flash.t_mov(4, 0))
    a1.emit(cm0_flash.t_mov(5, 1))
    a1.bl(a1.labels["chk"])
    a1.emit(cm0_flash.t_cmp_imm(0, 0))
    a1.branch("beq", "t01_go")
    a1.emit(cm0_flash.t_movs_imm(0, 13))
    a1.emit(cm0_flash.t_muls(4, 0))
    a1.emit(cm0_flash.t_lsrs_imm(4, 4, 3))
    a1.label("t01_go")
    a1.emit(cm0_flash.t_mov(0, 4))
    a1.emit(cm0_flash.t_mov(1, 5))
    a1.bl(0x080030F0)
    a1.emit(cm0_flash.t_pop((1 << 4) | (1 << 5), pc=True))

    a1.align4()
    a1.label("p_mode"); a1.word(0x20000132)
    a1.label("p_pwr");  a1.word(0x20000133)
    a1.label("p_od");   a1.word(_OD11_FLAG)
    a1.label("p_5500"); a1.word(5500)
    a1.label("p_9500"); a1.word(9500)
    od_cave1 = a1.finish()
    assert len(od_cave1) <= len(_OD11_CAVE1_ORIG), len(od_cave1)

    # ---- Cave 2 @ 0x08014280 (<= 160 B)：步进状态机 / Flash 载入 / RF / 主屏 1.1/1 ----
    a2 = cm0_flash.Asm(_OD11_CAVE2_BASE)

    # 3. od_dec() — r4=0x20000120; MUST preserve r0, r1, r2, r4, r5, r6!
    a2.label("dec")
    a2.emit(cm0_flash.t_push((1 << 0) | (1 << 1) | (1 << 2), lr=False))
    a2.emit(cm0_flash.t_ldrb_imm(0, 4, 0x13))
    a2.ldr_pc(1, "p2_od")
    a2.emit(cm0_flash.t_cmp_imm(0, 0))
    a2.branch("bne", "d_step")
    a2.emit(cm0_flash.t_ldrb_imm(2, 1, 0))
    a2.emit(cm0_flash.t_cmp_imm(2, 0))
    a2.branch("beq", "d_step")
    a2.emit(cm0_flash.t_movs_imm(2, 0))
    a2.emit(cm0_flash.t_strb_imm(2, 1, 0))
    a2.branch("b", "d_done")
    a2.label("d_step")
    a2.emit(cm0_flash.t_movs_imm(2, 0))
    a2.emit(cm0_flash.t_strb_imm(2, 1, 0))
    a2.emit(cm0_flash.t_cmp_imm(0, max_pwr))
    a2.branch("bhs", "d_done")
    a2.emit(cm0_flash.t_adds_ri(0, 0, 1))
    a2.emit(cm0_flash.t_strb_imm(0, 4, 0x13))
    a2.label("d_done")
    a2.emit(cm0_flash.t_pop((1 << 0) | (1 << 1) | (1 << 2), pc=False))
    a2.emit(cm0_flash.t_bx_lr())

    # 4. od_inc() — r4=0x20000120; MUST preserve r0, r1, r4, r5, r6!
    a2.label("inc")
    a2.emit(cm0_flash.t_ldrb_imm(2, 4, 0x13))
    a2.emit(cm0_flash.t_cmp_imm(2, 0))
    a2.branch("bne", "i_step")
    a2.emit(cm0_flash.t_ldrb_imm(2, 4, 0x12))  # 0x20000132 (HSS=bit4)
    a2.emit(cm0_flash.t_movs_imm(3, 0x10))
    a2.emit(cm0_flash.t_ands(2, 3))
    a2.emit(cm0_flash.t_cmp_imm(2, 0))
    a2.branch("bne", "i_clr")
    a2.ldr_pc(2, "p2_od")
    a2.emit(cm0_flash.t_movs_imm(3, 1))
    a2.emit(cm0_flash.t_strb_imm(3, 2, 0))
    a2.emit(cm0_flash.t_bx_lr())
    a2.label("i_step")
    a2.emit(cm0_flash.t_subs_ri(2, 2, 1))
    a2.emit(cm0_flash.t_strb_imm(2, 4, 0x13))
    a2.label("i_clr")
    a2.ldr_pc(2, "p2_od")
    a2.emit(cm0_flash.t_movs_imm(3, 0))
    a2.emit(cm0_flash.t_strb_imm(3, 2, 0))
    a2.emit(cm0_flash.t_bx_lr())

    # 5. od_flash_m(r0=0x20000133, r3=val, r4=max_pwr) — preserves r1, r4
    a2.label("flash_m")
    a2.emit(cm0_flash.t_strb_imm(3, 0, 0))
    a2.emit(cm0_flash.t_cmp_reg(3, 4))
    a2.branch("bls", "fl_od")
    a2.emit(cm0_flash.t_strb_imm(4, 0, 0))
    a2.label("fl_od")
    a2.ldr_pc(0, "p2_od")
    a2.emit(cm0_flash.t_movs_imm(3, 0))
    a2.emit(cm0_flash.t_strb_imm(3, 0, 0))
    a2.emit(cm0_flash.t_bx_lr())

    # 6. od_rf(r0=0x20000133/0x20000134, r2=val): 支持 RF 0xFE -> 1.1/1，正常 M 功率清零 OD11
    a2.label("rf")
    a2.emit(cm0_flash.t_uxtb(1, 0))
    a2.emit(cm0_flash.t_cmp_imm(1, 0x33))
    a2.branch("beq", "rf_m")
    a2.emit(cm0_flash.t_movs_imm(1, 0x50))
    a2.branch("b", "rf_chk")
    a2.label("rf_m")
    a2.ldr_pc(1, "p2_od")
    a2.emit(cm0_flash.t_cmp_imm(2, 0xFE))
    a2.branch("bne", "rf_m_clr")
    a2.emit(cm0_flash.t_movs_imm(3, 0))
    a2.emit(cm0_flash.t_strb_imm(3, 0, 0))
    a2.emit(cm0_flash.t_movs_imm(3, 1))
    a2.emit(cm0_flash.t_strb_imm(3, 1, 0))
    a2.emit(cm0_flash.t_bx_lr())
    a2.label("rf_m_clr")
    a2.emit(cm0_flash.t_movs_imm(3, 0))
    a2.emit(cm0_flash.t_strb_imm(3, 1, 0))
    a2.emit(cm0_flash.t_movs_imm(1, max_pwr))
    a2.label("rf_chk")
    a2.emit(cm0_flash.t_strb_imm(2, 0, 0))
    a2.emit(cm0_flash.t_cmp_reg(2, 1))
    a2.branch("bls", "rf_ret")
    a2.emit(cm0_flash.t_cmp_imm(2, 0xFF))
    a2.branch("beq", "rf_ret")
    a2.emit(cm0_flash.t_strb_imm(1, 0, 0))
    a2.label("rf_ret")
    a2.emit(cm0_flash.t_bx_lr())

    a2.align4()
    a2.label("p2_od");   a2.word(_OD11_FLAG)
    od_cave2 = a2.finish()
    assert len(od_cave2) <= len(_OD11_CAVE2_ORIG), len(od_cave2)

    # ---- Cave 3 @ 0x0801469C (<= 160 B)：主屏 1.1/1 绘制 ----
    a3 = cm0_flash.Asm(_OD11_CAVE3_BASE)

    # 7. od_disp_11(r0=y_small, r1=x_base) — preserves r4..r7; returns 1 if drew "1.1/1", else draws small '1' and returns 0
    a3.label("disp_11")
    a3.emit(cm0_flash.t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), lr=True))
    a3.emit(cm0_flash.t_mov(5, 0))       # y_small
    a3.emit(cm0_flash.t_mov(6, 1))       # x_base
    a3.ldr_pc(0, "p3_mode")
    a3.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a3.emit(cm0_flash.t_movs_imm(1, 0x10))
    a3.emit(cm0_flash.t_ands(0, 1))
    a3.emit(cm0_flash.t_cmp_imm(0, 0))
    a3.branch("bne", "dp_normal")
    a3.ldr_pc(0, "p3_pwr")
    a3.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a3.emit(cm0_flash.t_cmp_imm(0, 0))
    a3.branch("bne", "dp_normal")
    a3.ldr_pc(0, "p3_od")
    a3.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a3.emit(cm0_flash.t_cmp_imm(0, 0))
    a3.branch("beq", "dp_normal")
    a3.ldr_pc(7, "p3_s11")
    a3.emit(cm0_flash.t_movs_imm(4, 0))
    a3.label("d11_lp")
    a3.emit(cm0_flash.t_ldrb_reg(3, 7, 4))
    a3.emit(cm0_flash.t_adds_imm8(4, 1))
    a3.emit(cm0_flash.t_ldrb_reg(1, 7, 4))
    a3.emit(cm0_flash.t_adds_imm8(4, 1))
    a3.emit(cm0_flash.t_subs_imm8(1, 16))
    a3.emit(cm0_flash.t_adds_reg(1, 6, 1))
    a3.emit(cm0_flash.t_uxtb(1, 1))
    a3.emit(cm0_flash.t_movs_imm(2, 0x7F))
    a3.emit(cm0_flash.t_ands(2, 3))
    a3.emit(cm0_flash.t_lsrs_imm(0, 3, 7))
    a3.branch("bne", "d11_big")
    a3.emit(cm0_flash.t_mov(0, 5))
    a3.bl(0x08005B18)
    a3.branch("b", "d11_nx")
    a3.label("d11_big")
    a3.emit(cm0_flash.t_subs_ri(0, 5, 1))
    a3.emit(cm0_flash.t_uxtb(0, 0))
    a3.bl(0x08005BE4)
    a3.label("d11_nx")
    a3.emit(cm0_flash.t_cmp_imm(4, 10))
    a3.branch("blo", "d11_lp")
    a3.emit(cm0_flash.t_movs_imm(0, 1))
    a3.emit(cm0_flash.t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True))
    a3.label("dp_normal")
    a3.emit(cm0_flash.t_mov(0, 5))
    a3.emit(cm0_flash.t_mov(1, 6))
    a3.emit(cm0_flash.t_movs_imm(2, 1))
    a3.bl(0x08005B18)
    a3.emit(cm0_flash.t_movs_imm(0, 0))
    a3.emit(cm0_flash.t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True))

    a3.align4()
    a3.label("p3_od");   a3.word(_OD11_FLAG)
    a3.label("p3_mode"); a3.word(0x20000132)
    a3.label("p3_pwr");  a3.word(0x20000133)
    a3.label("p3_s11")
    s11_addr = a3.here() + 4
    a3.word(s11_addr)
    assert a3.here() == s11_addr
    # "1.1/1": small '1', '.', '1', '/' at y_small=7 + big '1' at y_big=6 (x_base=58 -> 49,59,63,75,81)
    a3.emit(bytes([
        0x01, 16 - 9,
        0x0C, 16 + 1,
        0x01, 16 + 5,
        0x0D, 16 + 17,
        0x81, 16 + 23,
    ]))
    od_cave3 = a3.finish()
    assert len(od_cave3) <= len(_OD11_CAVE3_ORIG), len(od_cave3)

    a_md = cm0_flash.Asm(0x0800C110)
    a_md.emit(cm0_flash.t_push(0, lr=True))
    a_md.bl(a1.labels["muldiv"])
    a_md.emit(cm0_flash.t_pop(0, pc=True))
    md_new = a_md.finish()
    assert len(md_new) == 8

    a_dp = cm0_flash.Asm(0x080066C4)
    a_dp.emit(cm0_flash.t_ldr_sp(0, 0x0C))
    a_dp.emit(cm0_flash.t_adds_ri(0, 0, 1))
    a_dp.emit(cm0_flash.t_str_sp(0, 0x00))
    a_dp.emit(cm0_flash.t_mov(1, 4))
    a_dp.bl(a3.labels["disp_11"])
    a_dp.emit(cm0_flash.t_cmp_imm(0, 0))
    a_dp.branch("bne", 0x08006718)
    dp11_new = a_dp.finish()
    assert len(dp11_new) == 16

    a_dec = cm0_flash.Asm(0x080050CE)
    a_dec.bl(a2.labels["dec"])
    a_dec.branch("b", 0x080050F8)
    while len(a_dec.code) < 12:
        a_dec.emit(cm0_flash.t_nop())

    a_inc = cm0_flash.Asm(0x08009CE2)
    a_inc.bl(a2.labels["inc"])
    a_inc.branch("b", 0x08009D2E)
    while len(a_inc.code) < 12:
        a_inc.emit(cm0_flash.t_nop())

    a_fl = cm0_flash.Asm(0x0800BEFA)
    a_fl.bl(a2.labels["flash_m"])
    while len(a_fl.code) < 8:
        a_fl.emit(cm0_flash.t_nop())

    a_rf = cm0_flash.Asm(0x0800C3BE)
    a_rf.bl(a2.labels["rf"])
    a_rf.branch("b", 0x0800C462)
    while len(a_rf.code) < 12:
        a_rf.emit(cm0_flash.t_nop())

    patches: list[tuple[int, bytes, bytes, str]] = [
        (_OD11_CAVE1_BASE, _OD11_CAVE1_ORIG[: len(od_cave1)], od_cave1, "1.1/1 代码洞 #1（muldiv 7品牌统一缩放与9500µs钳位 / t0.1）"),
        (_OD11_CAVE2_BASE, _OD11_CAVE2_ORIG[: len(od_cave2)], od_cave2, "1.1/1 代码洞 #2（1/2+0.9<->1/1<->1.1/1 状态机 / RF / Flash载入）"),
        (_OD11_CAVE3_BASE, _OD11_CAVE3_ORIG[: len(od_cave3)], od_cave3, "1.1/1 代码洞 #3（点阵主屏 1.1/1 显示例程）"),
        (0x0800C110, bytes.fromhex("10b50346914209d2"), md_new, "1.1/1：muldiv 挂钩（全部 7 品牌路径 1.1/1 缩放 1.625x，上限 9500µs，标准仍 5500µs）"),
        (0x08005776, bytes.fromhex("fdf7bbfc"), cm0_flash.t_bl(0x08005776, a1.labels["t01"]), "1.1/1：t0.1 同步缩放"),
        (0x080066C4, bytes.fromhex("03980122401c0090c0b22146fff722fa"), dp11_new, "1.1/1：主屏显示 1.1/1（1/1 及其他档位零漂移）"),
        (0x080050CE, bytes.fromhex("e07c502811d2401ce0740ee0"), a_dec.finish(), "1.1/1：减键状态机（1.1/1 -> 1/1 -> 1/2+0.9 -> 1/max）"),
        (0x08009CE2, bytes.fromhex("e27c002a22d0521ee2741fe0"), a_inc.finish(), "1.1/1：加键状态机（1/2+0.9 -> 1/1 -> 1.1/1）"),
        (0x0800BEFA, bytes.fromhex("502b037000d90470"), a_fl.finish(), "1.1/1：Flash 载入清零 OD11 并按上限钳位"),
        (0x0800C3BE, bytes.fromhex("502a02704ed9ff2af7d14be0"), a_rf.finish(), f"1.1/1：RF 0xBC M 接收 0x{max_pwr:02X} 并清零 OD11"),
    ]
    if not power_active:
        patches.extend([
            (0x0800E5D8, bytes.fromhex("623e0108"), struct.pack("<I", _TTL0_256), "1.1/1：Set 0 M 表切至等价 TTL0[20] 腾出代码洞 #1"),
            (0x0800586C, bytes.fromhex("623e0108"), struct.pack("<I", _TTL0_256), "1.1/1：t0.1 M 表切至等价 TTL0[20]"),
            (0x0800E5FC, bytes.fromhex("7e420108"), struct.pack("<I", _TTL1_256), "1.1/1：Set 1 M 表切至等价 TTL1[20] 腾出代码洞 #2"),
            (0x0800E618, bytes.fromhex("9a460108"), struct.pack("<I", _TTL2_256), "1.1/1：Set 2 M 表切至等价 TTL2[20] 腾出代码洞 #3"),
        ])
    return patches


def _build_options(data: bytes, opts: dict) -> list[tuple[int, bytes, bytes, str]]:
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
        patches.extend(_build_power_patches(data, is_1024=True, is_od11=is_od11))
    elif is_512:
        patches.extend(_build_power_patches(data, is_1024=False, is_od11=is_od11))

    if is_od11:
        max_pwr = 0x64 if is_1024 else (0x5A if is_512 else 0x50)
        patches.extend(_build_od11_patches(max_pwr, power_active=power_active))

    if opts.get("ui_redesign"):
        ui_blob, tramp_blob, ui_tramp = _build_ui_cave()
        if not power_active:
            patches.append((0x0800E624, bytes.fromhex("4a490108"), struct.pack("<I", _TTL_HSS2_256), "UI 重构：Set 2 HSS 表切至等价 TTL_HSS2[20] 腾出 UI 代码洞"))
        a_hook = cm0_flash.Asm(0x08005552)
        a_hook.bl(ui_tramp)
        a_hook.branch("blo", 0x0800553C)
        a_hook.emit(cm0_flash.t_nop())
        patches.extend([
            (_UI_CAVE_BASE, _UI_CAVE_ORIG[: len(ui_blob)], ui_blob, "UI 重构代码洞（240x128 主屏 [KEY] 徽章与无碰撞分区线 divider_x=47）"),
            (_VEC_CAVE_BASE, _VEC_CAVE_ORIG[: len(tramp_blob)], tramp_blob, "UI 重构跳板洞（主屏分隔循环结束触发 UI 绘制）"),
            (0x08005552, bytes.fromhex("15430d70f028f0d3"), a_hook.finish(), "UI 重构：主屏帧完成时绘制 [KEY] 状态徽章（不影响 C.Fn/警告页）"),
        ])
    return patches


_P3_ORIG_146 = bytes.fromhex(
    "032006231b220190009900f055ff2a2106230e22019800f04fff342106231c22"
    "019800f049ff3e2106230e22019800f043ff492106231d22019800f03dff0620"
    "0190a0200090584800780c2823d122223846009900f008ffaa210e22384600f0"
    "03ff31461c22384600f0fefe17220099019800f0f9feab211822019800f0f4fe"
    "207b29464000801dc0b2402200f0ecfe207b"
)
assert len(_P3_ORIG_146) == 146

_SLAVE_AVE_ORIG_36 = bytes.fromhex(
    "322106230a22019801f082fb3c2106231f22019801f07cfb472106230e22019801f076fb"
)
assert len(_SLAVE_AVE_ORIG_36) == 36


def _build_core_cfn_ver_grp16_patches(*, anti_replay: bool = True) -> tuple[tuple[int, bytes, bytes, str], ...]:
    """构建核心常驻补丁：独立 C.Fn 第 14 项 KEY（OFF/ON[/AR]，还原 LIGHT）、Ver9.1.2、SLAVE->RX、全 16 组与 Flash 掉电保存。"""
    key_max = 2 if anti_replay else 1
    # 1. vec[4..10] @ 0x08003010 (28 B): cfn_dec_disp(r0=settings, r1=item)
    a_v4 = cm0_flash.Asm(0x08003010)
    a_v4.label("cfn_dec_disp")
    a_v4.emit(cm0_flash.t_push(0, lr=True))
    a_v4.emit(cm0_flash.t_cmp_imm(1, 9))
    a_v4.branch("beq", "do_sync")
    a_v4.emit(cm0_flash.t_cmp_imm(1, 13))
    a_v4.branch("beq", "do_sync")
    a_v4.emit(cm0_flash.t_cmp_imm(1, 8))
    a_v4.branch("bne", "disp_ret")
    a_v4.bl(0x0800DE58)
    a_v4.emit(cm0_flash.t_pop(0, pc=True))
    a_v4.label("do_sync")
    a_v4.emit(cm0_flash.t_ldrb_imm(0, 0, 9))
    a_v4.bl(0x0800CAFC)
    a_v4.label("disp_ret")
    a_v4.emit(cm0_flash.t_pop(0, pc=True))
    v4_blob = a_v4.finish()
    assert len(v4_blob) <= 28, len(v4_blob)

    # 2. 原位无 BL 压缩叶函数 0x08005360..0x080053CC 内 0x08005384..0x0800539F (28 B):
    #    绝不在叶函数内插 BL（保护 LR 供 0x080053CC: bx lr 安全返回），以字/半字清零 settings[0..13] 与 OD11，并设 GROUP=16
    a_rst = cm0_flash.Asm(0x08005384)
    a_rst.emit(cm0_flash.t_str_imm(0, 1, 0))         # settings[0..3] = 0
    a_rst.emit(cm0_flash.t_str_imm(0, 1, 4))         # settings[4..7] = 0
    a_rst.emit(cm0_flash.t_str_imm(0, 1, 8))         # settings[8..11] = 0
    a_rst.emit(cm0_flash.t_strh_imm(0, 1, 12))       # settings[12](RESET)=0, settings[13](KEY)=0
    a_rst.emit(cm0_flash.t_strb_imm(0, 1, 24))       # _OD11_FLAG (0x20001400) = 0
    a_rst.emit(cm0_flash.t_strb_imm(3, 1, 3))        # settings[3] = 2 (r3==2)
    a_rst.emit(cm0_flash.t_movs_imm(3, 3))           # r3 = 3
    a_rst.emit(cm0_flash.t_strb_imm(3, 1, 8))        # settings[8] = 3 (LCD)
    a_rst.emit(cm0_flash.t_strb_imm(2, 1, 10))       # settings[10] = 1 (r2==1)
    a_rst.emit(cm0_flash.t_strb_imm(2, 1, 11))       # settings[11] = 1 (默认 16 组)
    while len(a_rst.code) < 28:
        a_rst.emit(cm0_flash.t_nop())
    rst_blob = a_rst.finish()
    assert len(rst_blob) == 28, len(rst_blob)
    _RST_ORIG_28 = bytes.fromhex(
        "087048708870cb70087148718871c87103230b7248728a72c8720873"
    )

    # 3. vec[16..21] @ 0x08003040 (24 B): cfn_inc_disp + flash_save_key
    a_v16 = cm0_flash.Asm(0x08003040)
    a_v16.label("cfn_inc_disp")
    a_v16.emit(cm0_flash.t_mov(1, 0))
    a_v16.emit(cm0_flash.t_mov(0, 2))
    a_v16.branch("b", a_v4.labels["cfn_dec_disp"])
    a_v16.label("flash_save_key")
    a_v16.emit(cm0_flash.t_push(0, lr=True))
    a_v16.emit(cm0_flash.t_ldrb_imm(3, 2, 13))     # settings[13]
    a_v16.emit(cm0_flash.t_mov(1, 0))              # r0 = 0x20000414
    a_v16.emit(cm0_flash.t_adds_imm8(1, 0x80))     # r1 = 0x20000494
    a_v16.emit(cm0_flash.t_str_imm(3, 1, 0x3C))    # word 0xBC = settings[13]
    a_v16.bl(0x08007318)
    a_v16.emit(cm0_flash.t_pop(0, pc=True))
    v16_blob = a_v16.finish()
    assert len(v16_blob) <= 24, len(v16_blob)

    # 4. vec[26..30] @ 0x08003068 (20 B): flash_load_key (r1=0x20000414, r3=0x200013E8 -> r0=0x20000494, settings[13]<=key_max)
    a_v26 = cm0_flash.Asm(0x08003068)
    a_v26.label("flash_load_key")
    a_v26.emit(cm0_flash.t_mov(0, 1))
    a_v26.emit(cm0_flash.t_adds_imm8(0, 0x80))
    a_v26.emit(cm0_flash.t_ldr_imm(5, 0, 0x3C))
    a_v26.emit(cm0_flash.t_uxtb(5, 5))
    a_v26.emit(cm0_flash.t_cmp_imm(5, key_max))
    a_v26.branch("bls", "flk_ok")
    a_v26.emit(cm0_flash.t_movs_imm(5, 0))
    a_v26.label("flk_ok")
    a_v26.emit(cm0_flash.t_strb_imm(5, 3, 13))
    a_v26.emit(cm0_flash.t_bx_lr())
    v26_blob = a_v26.finish()
    assert len(v26_blob) <= 20, len(v26_blob)

    # 5. vec[32..34] @ 0x08003080 (12 B): cfn_max_inc (r0=item -> r4=max, key_max for item 13)
    a_v32 = cm0_flash.Asm(0x08003080)
    a_v32.label("cfn_max_inc")
    a_v32.emit(cm0_flash.t_movs_imm(4, key_max))
    a_v32.emit(cm0_flash.t_cmp_imm(0, 13))
    a_v32.branch("beq", "mi_ret")
    a_v32.ldr_pc(4, 0x080030BC)
    a_v32.emit(cm0_flash.t_ldrb_reg(4, 4, 0))
    a_v32.label("mi_ret")
    a_v32.emit(cm0_flash.t_bx_lr())
    v32_blob = a_v32.finish()
    assert len(v32_blob) == 12, len(v32_blob)

    # 6. vec[42..47] @ 0x080030A8 (24 B): cfn_max_dec (12 B) + literal 0x08013D88 @ 0x080030BC (shared by vec[32..34]!)
    a_v42 = cm0_flash.Asm(0x080030A8)
    a_v42.label("cfn_max_dec")
    a_v42.emit(cm0_flash.t_movs_imm(3, key_max))
    a_v42.emit(cm0_flash.t_cmp_imm(1, 13))
    a_v42.branch("beq", "md_ret")
    a_v42.ldr_pc(3, "p_max_tbl")
    a_v42.emit(cm0_flash.t_ldrb_reg(3, 3, 1))
    a_v42.label("md_ret")
    a_v42.emit(cm0_flash.t_bx_lr())
    while a_v42.here() < 0x080030BC:
        a_v42.emit(cm0_flash.t_nop())
    a_v42.label("p_max_tbl")
    assert a_v42.here() == 0x080030BC
    a_v42.word(0x08013D88)
    v42_blob = a_v42.finish()
    assert len(v42_blob) == 24, len(v42_blob)

    # 7. Dead A,V,E of SLAVE->RX @ 0x08004300 (36 B): b 0x08004324 + ver_tail_912 ("1.2" @ x=0xCA,0xD2,0xD6)
    a_ave = cm0_flash.Asm(0x08004300)
    a_ave.branch("b", 0x08004324)
    a_ave.label("ver_tail_912")
    a_ave.emit(cm0_flash.t_push(0, lr=True))
    a_ave.bl(0x080059C0)                           # draws '1' (r0=0, r1=0xCA, r2=1)
    a_ave.emit(cm0_flash.t_movs_imm(2, 0x3F))      # '.'
    a_ave.emit(cm0_flash.t_movs_imm(1, 0xD2))
    a_ave.emit(cm0_flash.t_movs_imm(0, 0))
    a_ave.bl(0x080059C0)
    a_ave.emit(cm0_flash.t_movs_imm(2, 2))         # '2'
    a_ave.emit(cm0_flash.t_movs_imm(1, 0xD6))
    a_ave.emit(cm0_flash.t_movs_imm(0, 0))
    a_ave.bl(0x080059C0)
    a_ave.emit(cm0_flash.t_pop(0, pc=True))
    while len(a_ave.code) < 36:
        a_ave.emit(cm0_flash.t_nop())
    ave_blob = a_ave.finish()
    assert len(ave_blob) == 36, len(ave_blob)

    # 8. C.Fn Page 3 @ 0x08004B58..0x08004BE9 (146 B，完整保留 0x08004BEA: bl 0x08004D48 供 Page 2 Item 11 复用!):
    #    - Row 0 (y=3): RESET; Row 1 (y=6): KEY
    #    - Item 12: YES(y=8)/NO(y=6); Item 13: OFF(y=6)/ON(y=8)[/AR(y=10)] + arrow 0x40 + b 0x08004BEA (0x08004D48)
    a_p3 = cm0_flash.Asm(0x08004B58)
    a_p3.adr_pc(6, "tbl_rk")
    a_p3.emit(cm0_flash.t_movs_imm(7, 0))
    a_p3.label("lp_rk")
    a_p3.emit(cm0_flash.t_movs_imm(0, 3))
    a_p3.emit(cm0_flash.t_cmp_imm(7, 10))
    a_p3.branch("blo", "rk_yok")
    a_p3.emit(cm0_flash.t_movs_imm(0, 6))
    a_p3.label("rk_yok")
    a_p3.emit(cm0_flash.t_ldrb_reg(1, 6, 7))
    a_p3.emit(cm0_flash.t_adds_imm8(7, 1))
    a_p3.emit(cm0_flash.t_ldrb_reg(2, 6, 7))
    a_p3.emit(cm0_flash.t_adds_imm8(7, 1))
    a_p3.emit(cm0_flash.t_movs_imm(3, 6))
    a_p3.bl(0x08005A10)
    a_p3.emit(cm0_flash.t_cmp_imm(7, 16))
    a_p3.branch("blo", "lp_rk")
    # 8b. Page 3 必为 item 12 (RESET) 或 13 (KEY)；复用 r5 为循环计数（0x08004BFC 即覆盖 r5）
    a_p3.ldr_pc(0, 0x08004D00)                     # r0 = &0x2000013A
    a_p3.emit(cm0_flash.t_ldrb_imm(7, 0, 0))       # r7 = item (12 or 13)
    a_p3.adr_pc(6, "tbl_yn")
    a_p3.emit(cm0_flash.t_movs_imm(5, 10))         # RESET: 5 chars (10 B)
    a_p3.emit(cm0_flash.t_cmp_imm(7, 12))
    a_p3.branch("beq", "lp_opt")
    a_p3.emit(cm0_flash.t_adds_imm8(6, 10))        # KEY table
    if anti_replay:
        a_p3.emit(cm0_flash.t_movs_imm(5, 14))     # KEY: 7 chars (OFF/ON/AR = 14 B)
    a_p3.label("lp_opt")
    a_p3.emit(cm0_flash.t_subs_imm8(5, 1))
    a_p3.emit(cm0_flash.t_ldrb_reg(1, 6, 5))       # x
    a_p3.emit(cm0_flash.t_subs_imm8(5, 1))
    a_p3.emit(cm0_flash.t_ldrb_reg(2, 6, 5))       # [7:6]=row(0/1/2), [5:0]=ch
    a_p3.emit(cm0_flash.t_lsrs_imm(0, 2, 6))       # 0, 1, or 2
    a_p3.emit(cm0_flash.t_lsls_imm(0, 0, 1))       # 0, 2, or 4
    a_p3.emit(cm0_flash.t_adds_ri(0, 0, 6))        # y = 6, 8, or 10
    a_p3.emit(cm0_flash.t_movs_imm(3, 0x3F))
    a_p3.emit(cm0_flash.t_ands(2, 3))              # ch
    a_p3.bl(0x080059C0)
    a_p3.emit(cm0_flash.t_cmp_imm(5, 0))
    a_p3.branch("bne", "lp_opt")
    # Arrow 0x40 @ x=0x96 + edit-mode right highlight via preserved 0x08004BEA (bl 0x08004D48)!
    a_p3.emit(cm0_flash.t_ldrb_reg(0, 4, 7))       # settings[item] (0, 1, or 2)
    a_p3.emit(cm0_flash.t_lsls_imm(0, 0, 1))
    a_p3.emit(cm0_flash.t_adds_ri(0, 0, 6))        # y = 6, 8, or 10
    a_p3.emit(cm0_flash.t_movs_imm(1, 0x96))
    a_p3.emit(cm0_flash.t_movs_imm(2, 0x40))
    a_p3.bl(0x080059C0)
    a_p3.emit(cm0_flash.t_ldrb_reg(0, 4, 7))
    a_p3.branch("b", 0x08004BEA)

    # 8c. cfn_scroll_clamp helper (12 B) tucked cleanly into Page 3 spare tail!
    a_p3.label("cfn_scroll_clamp")
    a_p3.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
    a_p3.emit(cm0_flash.t_cmp_imm(2, 12))
    a_p3.branch("bls", "sc_ok")
    a_p3.emit(cm0_flash.t_movs_imm(2, 12))
    a_p3.label("sc_ok")
    a_p3.emit(cm0_flash.t_movs_imm(6, 13))
    a_p3.emit(cm0_flash.t_bx_lr())

    a_p3.align4()
    a_p3.label("tbl_rk")
    a_p3.emit(bytes([
        0x1E, 0x1B, 0x2A, 0x0E, 0x34, 0x1C, 0x3E, 0x0E, 0x49, 0x1D,  # RESET (y=3)
        0x1E, 0x14, 0x2A, 0x0E, 0x36, 0x22,                          # KEY   (y=6)
    ]))
    a_p3.label("tbl_yn")
    key_rows = [
        0x40 | 0x18, 0xA0, 0x40 | 0x17, 0xAB,                        # ON  (row1, y=8)
        0x18, 0xA0, 0x0F, 0xAB, 0x0F, 0xB4,                          # OFF (row0, y=6)
    ]
    if anti_replay:
        key_rows.extend([0x80 | 0x0A, 0xA0, 0x80 | 0x1B, 0xAB])      # AR  (row2, y=10)
    a_p3.emit(bytes([
        0x40 | 0x22, 0xA0, 0x40 | 0x0E, 0xAA, 0x40 | 0x1C, 0xB4,     # YES (row1, y=8)
        0x17, 0xA0, 0x18, 0xAB,                                      # NO  (row0, y=6)
    ] + key_rows))
    while len(a_p3.code) < 146:
        a_p3.emit(b"\x00")
    p3_blob = a_p3.finish()
    assert len(p3_blob) == 146, len(p3_blob)

    # Call-site patches
    a_dec_d = cm0_flash.Asm(0x08005082)
    a_dec_d.bl(a_v4.labels["cfn_dec_disp"])
    a_dec_d.emit(cm0_flash.t_pop(0x70, pc=True))
    a_dec_d.emit(cm0_flash.t_nop())

    a_inc_d = cm0_flash.Asm(0x08009C84)
    a_inc_d.bl(a_v16.labels["cfn_inc_disp"])
    a_inc_d.emit(cm0_flash.t_pop(0x70, pc=True))
    a_inc_d.emit(cm0_flash.t_nop())

    nttl_c1, nttl_c2 = studio_direct.receive(
        "ad400", _NTTL_C1_VA, 0x20000123, _NTTL_STATE_RAM, 0x20000143, second=_NTTL_C2_VA
    )
    rf_nttl_hook = native_ttl_rx.build_cm0_rx_hook10(0x0800C136, _NTTL_C1_VA)

    return (
        (0x08003010, b"\x00" * len(v4_blob), v4_blob, "独立 KEY C.Fn 分发洞 vec[4..10]（ID/KEY 刷新 SYNC，LCD 保留原版刷新）"),
        (0x08003040, (b"\xe7\x30\x00\x08" * 6)[: len(v16_blob)], v16_blob, "C.Fn INC 分发 + Flash 字 0xBC 保存 KEY 洞 vec[16..21]"),
        (0x08003068, (b"\xe7\x30\x00\x08" * 5)[: len(v26_blob)], v26_blob, "Flash 字 0xBC 载入 KEY 洞 vec[26..30]"),
        (0x08003080, b"\xe7\x30\x00\x08" * 3, v32_blob, "C.Fn INC 项 13 上限=1 洞 vec[32..34]"),
        (0x080030A8, b"\xe7\x30\x00\x08" * 6, v42_blob, "C.Fn DEC 项 13 上限=1 与共享表指针洞 vec[42..47]"),
        (0x080041D2, bytes.fromhex("0122"), bytes.fromhex("0922"), "版本号品牌化：Ver1.5 -> Ver9.1.2（主版本 9）"),
        (0x080041E6, bytes.fromhex("0522"), bytes.fromhex("0122"), "版本号品牌化：Ver1.5 -> Ver9.1.2（次版本 1）"),
        (0x080041EC, bytes.fromhex("01f0e8fb"), cm0_flash.t_bl(0x080041EC, a_ave.labels["ver_tail_912"]), "版本号品牌化：续绘 .2（完整 Ver9.1.2）"),
        (0x080042EC, bytes.fromhex("1c22"), bytes.fromhex("1b22"), "发射/接收改标：C.Fn SLAVE -> RX（首字母 R）"),
        (0x080042F4, bytes.fromhex("282106231522"), bytes.fromhex("2a2106232122"), "发射/接收改标：C.Fn SLAVE -> RX（次字母 X @ x=0x2A）"),
        (0x08004300, _SLAVE_AVE_ORIG_36, ave_blob, "发射/接收改标：清除 AVE 零残影 + 复用为 Ver9.1.2 尾绘洞"),
        (0x08004B58, _P3_ORIG_146, p3_blob, "C.Fn 第 4 页扩容：绘 RESET + 独立 KEY（OFF/ON[/AR]、箭头、反白、滚动条钳位，并保留 0x08004BEA）"),
        (0x08004CBC, bytes.fromhex("12780d26"), cm0_flash.t_bl(0x08004CBC, a_p3.labels["cfn_scroll_clamp"]), "C.Fn 滚动条索引钳位 <=12（修复项 13 越界读 0x08013C4C）"),
        (0x0800505E, bytes.fromhex("0c20"), bytes.fromhex("0d20"), "C.Fn DEC 项数扩容 13 -> 14（0..13）"),
        (0x08005078, bytes.fromhex("844b5b5c"), cm0_flash.t_bl(0x08005078, a_v42.labels["cfn_max_dec"]), "C.Fn DEC 项 13 最大值=1（不改 ROM 表）"),
        (0x08005082, bytes.fromhex("09290dd00829f0d1"), a_dec_d.finish(), "C.Fn DEC 即时生效：ID(9)/KEY(13) 刷新 SYNC，LCD(8) 原版生效，LIGHT(4) 完全还原"),
        (0x08005384, _RST_ORIG_28, rst_blob, "恢复出厂叶函数原位无 BL 压缩 (0x08005384, 28B)：默认 16 组 + 清零 RESET/KEY/OD11，完整保留 LR 供 bx lr 返回"),
        (0x08007ECC, bytes.fromhex("02d0"), bytes.fromhex("00bf"), "16 组解锁：GR 按键无条件循环全部 16 组 (A..F, 0..9)"),
        (0x08009C72, bytes.fromhex("964c245c"), cm0_flash.t_bl(0x08009C72, a_v32.labels["cfn_max_inc"]), "C.Fn INC 项 13 最大值=1（不改 ROM 表）"),
        (0x08009C84, bytes.fromhex("092816d00828d0d1"), a_inc_d.finish(), "C.Fn INC 即时生效：ID(9)/KEY(13) 刷新 SYNC，LCD(8) 原版生效，LIGHT(4) 完全还原"),
        (0x08009C9A, bytes.fromhex("0c28"), bytes.fromhex("0d28"), "C.Fn INC 项数扩容 13 -> 14（0..13）"),
        (0x0800C03C, bytes.fromhex("21488030"), cm0_flash.t_bl(0x0800C03C, a_v26.labels["flash_load_key"]), "Flash 载入：从字 0xBC 恢复独立 KEY 开关并钳位 <=1"),
        (0x0800C06A, bytes.fromhex("26d0"), bytes.fromhex("00bf"), "16 组解锁：Flash 载入无条件保留全部 16 组 (0x00..0x0F)"),
        (0x0800C136, bytes.fromhex("502803d0cf4b1b789842"), rf_nttl_hook, "2.4G RX 0xA9 多品牌 Native TTL (0xE0..0xE5) 入口钩子"),
        *studio_direct.patches("ad400"),
        (_NTTL_C1_VA, native_ttl_rx.CM0_DELAY_US_ORIG48[:len(nttl_c1)], nttl_c1, f"多品牌 Native TTL RX 洞 #1 @0x{_NTTL_C1_VA:08X} ({len(nttl_c1)}/48 B)"),
        (_NTTL_C2_VA, native_ttl_rx.CM0_DELAY_US_ORIG48[:len(nttl_c2)], nttl_c2, f"多品牌 Native TTL RX 洞 #2 @0x{_NTTL_C2_VA:08X} ({len(nttl_c2)}/48 B)"),
        (0x0800C920, bytes.fromhex("faf7fafc"), cm0_flash.t_bl(0x0800C920, a_v16.labels["flash_save_key"]), "Flash 保存：将独立 KEY 开关写入字 0xBC 掉电保存"),
    ) + tuple(native_ttl_rx.cm0_dup_redirect_patches(_NTTL_DELAY_KEEP, _NTTL_DELAY_CALLERS))


def _verify_reader_mask(patched: bytes, orig_data: bytes | None) -> list[tuple[bool, str]]:
    """Unicorn 实测：原版 LIGHT 还原 + 独立 C.Fn 项 13 KEY 真实 240x128 FB 渲染 + Ver9.1.2 + SLAVE->RX + 16 组 + Flash 持久化。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3  # type: ignore

    results: list[tuple[bool, str]] = []
    fb_addr = 0x200004E8

    # 1. 原版 LIGHT (item 4) 100% 还原验证：0x08003934 真实读取 settings[4] == 2（不再被屏蔽为 0）
    mu_lt = cm0_flash.run_uc_call(
        patched, 0x08003934, ram_init={0x200013EC: b"\x02"}, stop_addr=0x0800393A
    )
    r2_lt = mu_lt.reg_read(UC_ARM_REG_R2)
    results.append((
        r2_lt == 2,
        f"Unicorn 原版 LIGHT(项 4) 100% 还原 0x08003938：settings[4]=2 真实读得 r2={r2_lt}",
    ))

    # 2. C.Fn 项数滚动 0..13 循环 + LCD(8) 原版回调验证
    mu_w1 = cm0_flash.run_uc_call(
        patched, 0x08009BF4,
        ram_init={0x20000120 + 0x18: b"\x01", 0x20000120 + 0x19: b"\x00", 0x20000120 + 0x1A: b"\x0c"},
        stubs={0x08003990: lambda uc: None, 0x0800CB98: lambda uc: None, 0x0800DE58: lambda uc: None},
    )
    mu_w2 = cm0_flash.run_uc_call(
        patched, 0x08009BF4,
        ram_init={0x20000120 + 0x18: b"\x01", 0x20000120 + 0x19: b"\x00", 0x20000120 + 0x1A: b"\x0d"},
        stubs={0x08003990: lambda uc: None, 0x0800CB98: lambda uc: None, 0x0800DE58: lambda uc: None},
    )
    mu_w3 = cm0_flash.run_uc_call(
        patched, 0x08004FD0,
        ram_init={0x20000120 + 0x18: b"\x01", 0x20000120 + 0x19: b"\x00", 0x20000120 + 0x1A: b"\x00"},
        stubs={0x08003990: lambda uc: None, 0x0800CB98: lambda uc: None, 0x0800DE58: lambda uc: None},
    )
    lcd_called = [0]
    cm0_flash.run_uc_call(
        patched, 0x08009BF4,
        ram_init={0x20000120 + 0x18: b"\x01", 0x20000120 + 0x19: b"\x01", 0x20000120 + 0x1A: b"\x08", 0x200013F0: b"\x03"},
        stubs={0x08003990: lambda uc: None, 0x0800CB98: lambda uc: None, 0x0800DE58: lambda uc: lcd_called.__setitem__(0, 1)},
    )
    ok_nav = (
        mu_w1.mem_read(0x2000013A, 1)[0] == 13
        and mu_w2.mem_read(0x2000013A, 1)[0] == 0
        and mu_w3.mem_read(0x2000013A, 1)[0] == 13
        and lcd_called[0] == 1
    )
    results.append((
        ok_nav,
        f"Unicorn C.Fn 14 项导航与 LCD 原版回调：12->13->{mu_w2.mem_read(0x2000013A,1)[0]}, 0->13, LCD_cb={lcd_called[0]}",
    ))

    # 3. 真实 240x128 FB 执行 C.Fn 绘制 0x080041B0（不打桩字体函数！）验证 Ver9.1.2、SLAVE->RX、LIGHT 还原与独立项 13 KEY
    def _render_cfn(item: int, key_val: int = 0, edit: int = 0) -> bytes:
        mu = cm0_flash.run_uc_call(
            patched, 0x080041B0,
            ram_init={0x2000013A: bytes([item]), 0x20000139: bytes([edit]), _KEY_FLAG_ADDR: bytes([key_val])},
            max_insns=500000,
        )
        return bytes(mu.mem_read(fb_addr, 240 * 16))

    fb_p0 = _render_cfn(item=1)          # Page 0: COLOR, RX (was SLAVE), MODEL, STANDBY + Ver9.1.2
    fb_p1 = _render_cfn(item=4)          # Page 1: LIGHT restored!
    fb_k_off = _render_cfn(item=13, key_val=0, edit=1)
    fb_k_on = _render_cfn(item=13, key_val=1, edit=1)
    fb_rst = _render_cfn(item=12, key_val=0, edit=0)

    # Ver9.1.2 在 y=0..1, x=210..222 必须有真实像素（原 Ver1.5 在 x>=210 全 0）
    ver_tail_px = sum(b != 0 for b in fb_p0[210:224] + fb_p0[240 + 210 : 240 + 224])
    # Page 0 Row 1 (y=6..8, 反白区)：检查 x=0x1E..0x33 有 RX 像素，且对比不反白时原 AVE 列 (x=0x34..0x52) 零残影
    fb_p0_item0 = _render_cfn(item=0)    # Row 1 不反白 -> 干净检查 RX 像素与 AVE 区域全零
    rx_px = sum(b != 0 for p in (6, 7) for b in fb_p0_item0[p * 240 + 0x1E : p * 240 + 0x34])
    ave_ghost = sum(b != 0 for p in (6, 7) for b in fb_p0_item0[p * 240 + 0x36 : p * 240 + 0x52])
    # Page 1 Row 0 (y=3..4): 原版 LIGHT 完整存在（x=0x44..0x54 有原 T 字母像素）
    fb_p1_item5 = _render_cfn(item=5)    # Row 0 不反白 -> 干净检查 LIGHT 5 字母全部存在
    light_tail_px = sum(b != 0 for p in (3, 4) for b in fb_p1_item5[p * 240 + 0x42 : p * 240 + 0x52])
    # Page 3: item=12 时 Row 1 (y=6..7) 不反白，x=0x1E..0x42 存在清晰 "KEY" 像素；item=13 时右侧 OFF/ON 与箭头/反白随 key_val 变化
    key_lbl_px = sum(b != 0 for p in (6, 7) for b in fb_rst[p * 240 + 0x1E : p * 240 + 0x42])
    key_opt_diff = sum(a != b for a, b in zip(fb_k_off[6 * 240 : 10 * 240], fb_k_on[6 * 240 : 10 * 240]))
    # 滚动条校验：item=13 必须与 item=12 使用完全相同的底部滚动条（无 0x08013C4C 越界乱码）
    sb_12 = [fb_rst[p * 240 + 0xEC] for p in range(3, 15)]
    sb_13 = [fb_k_off[p * 240 + 0xEC] for p in range(3, 15)]
    ok_fb = (
        ver_tail_px > 0 and rx_px > 0 and ave_ghost == 0 and light_tail_px > 0
        and key_lbl_px > 0 and key_opt_diff > 0 and sb_12 == sb_13
    )
    results.append((
        ok_fb,
        f"Unicorn 真实 240x128 FB 渲染：Ver9.1.2 尾绘={ver_tail_px}B, RX={rx_px}B(残影={ave_ghost}), "
        f"LIGHT还原={light_tail_px}B, 独立KEY标签={key_lbl_px}B, OFF/ON切换差分={key_opt_diff}B, 滚动条钳位一致={sb_12 == sb_13}",
    ))

    # 4. Flash 保存/载入/恢复出厂持久化验证（word 0xBC <-> settings[13]）
    mu_sv = cm0_flash.run_uc_call(
        patched, 0x0800C8A8,
        ram_init={_KEY_FLAG_ADDR: b"\x01"},
        stubs={0x08007318: lambda uc: None, 0x0800DF60: lambda uc: None, 0x08007438: lambda uc: None},
    )
    saved_bc = struct.unpack("<I", mu_sv.mem_read(0x20000414 + 0xBC, 4))[0]
    mu_ld = cm0_flash.run_uc_call(
        patched, 0x0800C03C,
        regs={UC_ARM_REG_R1: 0x20000414, UC_ARM_REG_R3: 0x200013E8},
        ram_init={0x20000414 + 0xBC: struct.pack("<I", 1), _KEY_FLAG_ADDR: b"\x00"},
        stop_addr=0x0800C040,
    )
    ld_key = mu_ld.mem_read(_KEY_FLAG_ADDR, 1)[0]
    mu_ld_bad = cm0_flash.run_uc_call(
        patched, 0x0800C03C,
        regs={UC_ARM_REG_R1: 0x20000414, UC_ARM_REG_R3: 0x200013E8},
        ram_init={0x20000414 + 0xBC: struct.pack("<I", 0xFF), _KEY_FLAG_ADDR: b"\x01"},
        stop_addr=0x0800C040,
    )
    ld_bad = mu_ld_bad.mem_read(_KEY_FLAG_ADDR, 1)[0]
    # 端到端验证恢复出厂叶函数 0x08005360..0x080053CC (bx lr) 的全部两个真实调用点：
    # 0x0800BECC -> 0x0800BED0（Flash 首次默认初始化）与 0x0800CA82 -> 0x0800CA86（C.Fn RESET）
    from unicorn.arm_const import UC_ARM_REG_PC  # type: ignore

    want_settings = bytes([0, 0, 0, 2, 0, 0, 0, 0, 3, 0, 1, 1, 0, 0])
    canary = b"\xA5" * 10
    rst_callers_ok = True
    rst_g16 = rst_key = rst_od = -1
    for caller in (0x0800BECC, 0x0800CA82):
        mu_rst = cm0_flash.run_uc_call(
            patched, caller,
            ram_init={
                0x200013E8: b"\x77" * 14,
                0x200013F6: canary,
                _OD11_FLAG: b"\x01",
            },
            stop_addr=caller + 4,
            max_insns=500,
        )
        got_pc = mu_rst.reg_read(UC_ARM_REG_PC) & ~1
        got_set = bytes(mu_rst.mem_read(0x200013E8, 14))
        got_can = bytes(mu_rst.mem_read(0x200013F6, 10))
        rst_od = mu_rst.mem_read(_OD11_FLAG, 1)[0]
        rst_g16 = got_set[11]
        rst_key = got_set[13]
        if not (got_pc == caller + 4 and got_set == want_settings and got_can == canary and rst_od == 0):
            rst_callers_ok = False
    ok_fl = (saved_bc == 1 and ld_key == 1 and ld_bad == 0 and rst_callers_ok)
    results.append((
        ok_fl,
        f"Unicorn Flash 字 0xBC 与恢复出厂完整调用点 (0x0800BECC/0x0800CA82 -> bx lr 返回)：save={saved_bc}, load(1)={ld_key}, "
        f"load(0xFF)={ld_bad}, 双方bx_lr安全返回={rst_callers_ok} (G16={rst_g16}, KEY={rst_key}, OD11={rst_od})",
    ))

    # 5. 全 16 组 (A..F, 0..9, ALL=0x50) 按键循环 + 真实 46x64 FB 字形渲染 + RF 0xA9 匹配
    grp_seq = []
    cur_g = 0x0A
    for _ in range(16):
        mu = cm0_flash.run_uc_call(
            patched, 0x08007EBE,
            regs={UC_ARM_REG_R0: 0x20000120, UC_ARM_REG_R1: 0},
            ram_init={0x20000123: bytes([cur_g]), 0x200013E8 + 0x0B: b"\x00"},
        )
        cur_g = mu.mem_read(0x20000123, 1)[0]
        grp_seq.append(cur_g)
    # 16 个 46x64 组字形真实 FB 渲染（0x08005C50，覆盖 0..9 和 A..F）
    g_fbs = set()
    for g in range(16):
        mu_g = cm0_flash.run_uc_call(
            patched, 0x08005C50, regs={UC_ARM_REG_R0: 4, UC_ARM_REG_R1: 0, UC_ARM_REG_R2: g}
        )
        fb_g = bytes(mu_g.mem_read(fb_addr + 4 * 240, 8 * 240))
        if any(fb_g):
            g_fbs.add(fb_g)
    # RF 0xA9 组匹配验证：A(0x0A), F(0x0F), 0(0x00), 9(0x09), ALL(0x50) + 错组拒收
    ok_rfg = True
    for loc_g, wire, want_hit in ((0x0A, 0x0A, True), (0x0F, 0x0F, True), (0x00, 0x00, True), (0x09, 0x09, True), (0x09, 0x50, True), (0x0F, 0x0A, False)):
        mu_r = cm0_flash.run_uc_call(
            patched, 0x0800C134,
            regs={UC_ARM_REG_R0: wire, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0x30},
            ram_init={0x20000123: bytes([loc_g]), 0x20000132: b"\x01", 0x20000133: b"\x10"},
            stubs={0x0800DDF8: lambda uc: None},
        )
        hit = (mu_r.mem_read(0x20000133, 1)[0] == 0x30)
        if hit != want_hit:
            ok_rfg = False
            break
    ok_grp16 = (grp_seq == [0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 0x0A] and len(g_fbs) == 16 and ok_rfg)
    results.append((
        ok_grp16,
        f"Unicorn 全 16 组 (A..F, 0..9)：按键循环={len(grp_seq)} 步完整、FB 字形={len(g_fbs)}/16 互异非零、RF 0xA9 匹配={ok_rfg}",
    ))
    return results


def _verify_power_tier(patched: bytes, orig_data: bytes | None, is_1024: bool) -> list[tuple[bool, str]]:
    """Unicorn 验证 AD400 Pro 1/1024 或 1/512：3 表组初始化、品牌 M/Multi/CT/HSS、电压、热累计、比例造型灯、显示与 RF。"""
    from unicorn.arm_const import (  # type: ignore
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R6,
    )

    results: list[tuple[bool, str]] = []
    results.append(hss_cm0.verify_studio(DEVICE["id"], patched, cm0_flash.BASE))
    max_pwr = 0x64 if is_1024 else 0x5A
    tag = "1/1024" if is_1024 else "1/512"
    want_t0 = _TTL0_1024 if is_1024 else _TTL0_512
    want_h0 = _TTL_HSS0_1024 if is_1024 else _TTL_HSS0_512
    want_t1 = _TTL1_1024 if is_1024 else _TTL1_512
    want_h1 = _TTL_HSS1_1024 if is_1024 else _TTL_HSS1_512

    # 1. 表组初始化 0x0800E52C
    set_ptrs: dict[int, tuple[int, int, int]] = {}
    for hw_id in (0, 1):
        mu = cm0_flash.run_uc_call(
            patched,
            0x0800E52C,
            ram_init={0x20000109: bytes([hw_id])},
            stubs={0x080098B4: lambda uc: None},
        )
        m_ptr = struct.unpack("<I", mu.mem_read(0x200001C4, 4))[0]
        ct_ptr = struct.unpack("<I", mu.mem_read(0x200001C8, 4))[0]
        hss_ptr = struct.unpack("<I", mu.mem_read(0x200001D0, 4))[0]
        set_ptrs[hw_id] = (m_ptr, ct_ptr, hss_ptr)
    ok_init = (
        set_ptrs[0] == (want_t0, 0x08013F04, want_h0)
        and set_ptrs[1] == (want_t1, 0x08014320, want_h1)
    )
    results.append((
        ok_init,
        f"Unicorn {tag} 表组初始化 0x0800E52C：Set0/Set1 RAM 指针精准指向 TTL 与 TTL_HSS",
    ))

    # 2. 品牌闪光脉宽函数验证（品牌 #1 0x08003ED8 与 品牌 #4 0x0800AFB8，覆盖 M / Multi / CT）
    ok_pw = True
    err_pw = ""
    base_ptrs = {
        0x200001C4: struct.pack("<I", want_t0),
        0x200001C8: struct.pack("<I", 0x08013F04),
        0x200001D0: struct.pack("<I", want_h0),
        0x20000160: struct.pack("<H", 500),
    }
    flash_cases = [
        *([("B1-M-1024", 0x08003ED8, 1, 0, 0x64, 0x50, 61)] if is_1024 else []),
        ("B1-M-512",     0x08003ED8, 1, 0, 0x5A, 0x50, 75),
        ("B1-M-256",     0x08003ED8, 1, 0, 0x50, 0x50, 91),
        ("B1-M-1/1",     0x08003ED8, 1, 0, 0x00, 0x50, 4700),
        ("B1-Multi-256", 0x08003ED8, 2, 0, max_pwr, 0x50, 91),
        (f"B1-CT-{tag}", 0x08003ED8, 1, 1, max_pwr, 0x50, 143),
        ("B1-CT-1/1",    0x08003ED8, 1, 1, 0x00, 0x50, 4700),
        *( [("B4-M-1024", 0x0800AFB8, 1, 0, 0x64, 0x50, 61)] if is_1024 else []),
        ("B4-M-512",     0x0800AFB8, 1, 0, 0x5A, 0x50, 75),
        (f"B4-CT-{tag}", 0x0800AFB8, 1, 1, max_pwr, 0x50, 143),
        ("B4-Multi-1/4", 0x0800AFB8, 2, 0, max_pwr, 0x14, 1080),
    ]
    orig_m_14 = struct.unpack_from("<H", patched, want_t0 - cm0_flash.BASE + (max_pwr - 0x14) * 2)[0]
    for cname, entry, mode, ct, m_p, u_p, want in flash_cases:
        if cname == "B4-Multi-1/4":
            want = orig_m_14
        ram = dict(base_ptrs)
        ram.update({
            0x20000132: bytes([mode]),
            0x20000133: bytes([m_p]),
            0x20000134: bytes([u_p]),
            0x200013E8: bytes([ct]),
        })
        mu = cm0_flash.run_uc_call(patched, entry, ram_init=ram)
        got = struct.unpack("<H", mu.mem_read(0x2000016A, 2))[0]
        if got != want:
            ok_pw = False
            err_pw = f"{cname}: got {got}µs != want {want}µs"
            break
    results.append((
        ok_pw,
        f"Unicorn {tag} 品牌闪光路径 #1/#4："
        + ("M 1/1024=61µs、" if is_1024 else "")
        + "1/512=75µs、1/256=91µs、1/1=4700µs，Multi 零漂移，CT 稳态钳位 143µs"
        if ok_pw else f"{tag} 品牌闪光路径失败：{err_pw}",
    ))

    # 3. 品牌 HSS 路径 #1 (0x08004050)
    mu_h1 = cm0_flash.run_uc_call(
        patched,
        0x08004050,
        regs={UC_ARM_REG_R0: 0x20003000, UC_ARM_REG_R1: 0x20003004, UC_ARM_REG_R3: 0x200001AC},
        ram_init={0x20000133: bytes([max_pwr]), 0x200001D0: struct.pack("<I", want_h0)},
        stop_addr=0x0800406C,
    )
    h1_a = struct.unpack("<H", mu_h1.mem_read(0x20003004, 2))[0]
    h1_b = struct.unpack("<H", mu_h1.mem_read(0x20003000, 2))[0]
    ok_hss = (h1_a, h1_b) == (12 if is_1024 else 16, 50)
    results.append((
        ok_hss,
        f"Unicorn {tag} HSS 查表 0x08004050：power=0x{max_pwr:02X} 输出={(h1_a, h1_b)}",
    ))

    # 4. 电容充电电压防下溢 0x0800778A..0x080077A6
    mu_v = cm0_flash.run_uc_call(
        patched,
        0x0800778A,
        regs={UC_ARM_REG_R6: 0x20003000},
        ram_init={0x20000133: bytes([max_pwr]), 0x200001C8: struct.pack("<I", 0x08013F04)},
        stop_addr=0x080077A6,
    )
    v_got = struct.unpack("<H", mu_v.mem_read(0x2000300C, 2))[0]
    results.append((
        v_got == 240,
        f"Unicorn {tag} 电容充电电压防下溢：power=0x{max_pwr:02X} 目标电压={v_got}V（稳态=240V）",
    ))

    # 5. 热累计防越界 0x0800999C..0x080099A8
    mu_th = cm0_flash.run_uc_call(
        patched,
        0x0800999C,
        regs={UC_ARM_REG_R2: 1},
        ram_init={0x20000133: bytes([max_pwr])},
        stop_addr=0x080099A8,
    )
    th_p = mu_th.reg_read(UC_ARM_REG_R0) & 0xFF
    ok_th = (th_p == 0)
    if orig_data is not None:
        mu_tho = cm0_flash.run_uc_call(
            orig_data,
            0x0800999C,
            regs={UC_ARM_REG_R2: 1},
            ram_init={0x20000133: bytes([max_pwr])},
            stop_addr=0x080099A8,
        )
        th_o = mu_tho.reg_read(UC_ARM_REG_R0) & 0xFF
        ok_th = ok_th and (th_o != 0)
        results.append((ok_th, f"Unicorn {tag} 热累计防越界：power=0x{max_pwr:02X} 查得={th_p}（原版越界={th_o}）"))
    else:
        results.append((ok_th, f"Unicorn {tag} 热累计防越界：power=0x{max_pwr:02X} 查得={th_p}"))

    # 6. 比例造型灯防越界 0x0800AC18..0x0800AC24
    mu_md = cm0_flash.run_uc_call(
        patched,
        0x0800AC18,
        regs={UC_ARM_REG_R0: 0x20000157, UC_ARM_REG_R3: 0x08014C96, UC_ARM_REG_R4: 0x20003000, UC_ARM_REG_R6: 0x08014AB6},
        ram_init={0x20000133: bytes([max_pwr])},
        stop_addr=0x0800AC24,
    )
    md_p = mu_md.mem_read(0x20003003, 1)[0]
    ok_md = (md_p == 10)
    if orig_data is not None:
        mu_mdo = cm0_flash.run_uc_call(
            orig_data,
            0x0800AC18,
            regs={UC_ARM_REG_R0: 0x20000157, UC_ARM_REG_R3: 0x08014C96, UC_ARM_REG_R4: 0x20003000, UC_ARM_REG_R6: 0x08014AB6},
            ram_init={0x20000133: bytes([max_pwr])},
            stop_addr=0x0800AC24,
        )
        md_o = mu_mdo.mem_read(0x20003003, 1)[0]
        ok_md = ok_md and (md_o != 10)
        results.append((ok_md, f"Unicorn {tag} 比例造型灯防越界：power=0x{max_pwr:02X} 亮度={md_p}%（原版越界={md_o}%）"))
    else:
        results.append((ok_md, f"Unicorn {tag} 比例造型灯防越界：power=0x{max_pwr:02X} 亮度={md_p}%"))

    # 7. 主屏显示 0x08006614（含 1/1024 四位数字真实坐标）
    ok_disp = True
    d_trace: dict[str, list[tuple[int, int]]] = {}
    disp_cases = ((0x64, [(64, 1), (81, 0), (104, 2), (127, 4)]), (0x5A, [(78, 5), (102, 1), (126, 2)]), (0x50, [(78, 2), (102, 5), (126, 6)]), (0x00, [(78, 1)]))
    if not is_1024:
        disp_cases = ((0x5A, [(78, 5), (102, 1), (126, 2)]), (0x50, [(78, 2), (102, 5), (126, 6)]), (0x00, [(78, 1)]))
    for pwr, want_d in disp_cases:
        digits: list[tuple[int, int]] = []
        cm0_flash.run_uc_call(
            patched,
            0x08006614,
            regs={UC_ARM_REG_R0: 6, UC_ARM_REG_R1: 0x3A},
            ram_init={0x20000133: bytes([pwr]), 0x20000140: b"\x00"},
            stubs={
                0x08005B18: lambda uc: None,
                0x08005B78: lambda uc: None,
                0x08005BE4: lambda uc: digits.append((uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF)),
            },
        )
        d_trace[f"{pwr:02X}"] = digits
        if digits != want_d:
            ok_disp = False
    results.append((
        ok_disp,
        f"Unicorn {tag} 主屏显示 0x08006614 坐标与字形验证通过 ({d_trace})"
        if ok_disp else f"{tag} 主屏显示失败：{d_trace}",
    ))

    # 8. RF 限幅验证：M(0x20000133) 接受 max_pwr，Multi(0x20000134) 仍钳位 0x50
    mu_rfm = cm0_flash.run_uc_call(
        patched, 0x0800C3B4, regs={UC_ARM_REG_R2: max_pwr}, stop_addr=0x0800C462
    )
    mu_rfu = cm0_flash.run_uc_call(
        patched, 0x0800C3BC, regs={UC_ARM_REG_R2: max_pwr}, stop_addr=0x0800C462
    )
    m_v = mu_rfm.mem_read(0x20000133, 1)[0]
    u_v = mu_rfu.mem_read(0x20000134, 1)[0]
    results.append((
        m_v == max_pwr and u_v == 0x50,
        f"Unicorn {tag} RF 限幅：M 接收 0x{max_pwr:02X}→0x{m_v:02X}，Multi 仍钳位→0x{u_v:02X}",
    ))

    return results


def _verify_ui_redesign(patched: bytes) -> list[tuple[bool, str]]:
    """Unicorn 验证 AD400 Pro 240x128 主屏 [KEY] 徽章与 divider_x=47 无碰撞渲染。"""
    from unicorn.arm_const import UC_ARM_REG_R5  # type: ignore

    results: list[tuple[bool, str]] = []

    # 1. 主屏 0x08005456..0x0800555E（key=ON 时 FB x=180..211 y=2..12 绘制反白 [KEY] 徽章，key=OFF 时不绘制，divider_x=47 与 x=49 数字零碰撞）
    fb_addr = 0x200004E8
    stubs = {0x0800DDD4: lambda uc: None}
    mu_on = cm0_flash.run_uc_call(
        patched,
        0x08005456,
        regs={UC_ARM_REG_R5: 0},
        ram_init={0x20000132: b"\x01", 0x20000133: b"\x00", _OD11_FLAG: b"\x01", _KEY_FLAG_ADDR: b"\x01"},
        stubs=stubs,
        stop_addr=0x0800555E,
        max_insns=500000,
    )
    fb_on = bytes(mu_on.mem_read(fb_addr, 240 * 12))
    mu_off = cm0_flash.run_uc_call(
        patched,
        0x08005456,
        regs={UC_ARM_REG_R5: 0},
        ram_init={0x20000132: b"\x01", 0x20000133: b"\x50", _KEY_FLAG_ADDR: b"\x00"},
        stubs=stubs,
        stop_addr=0x0800555E,
        max_insns=500000,
    )
    fb_off = bytes(mu_off.mem_read(fb_addr, 240 * 12))
    # 检查右上角 x=180..211 在 pages 0..1 的像素差异、分隔线 x=47 (pages 4..11) 及间隔列 x=48 在 pages 6..10 零碰撞
    pill_on_bytes = fb_on[180:212] + fb_on[240 + 180 : 240 + 212]
    pill_off_bytes = fb_off[180:212] + fb_off[240 + 180 : 240 + 212]
    gap48_clean = all(fb_on[p * 240 + 48] == 0 for p in range(6, 11))
    ok_pill = (any(pill_on_bytes) and not any(pill_off_bytes) and fb_on[4 * 240 + 47] == 0xFF and gap48_clean)
    results.append((
        ok_pill,
        f"Unicorn UI 重构主屏 [KEY] 徽章与分区线：KEY ON({sum(b != 0 for b in pill_on_bytes)}B) / KEY OFF({sum(b != 0 for b in pill_off_bytes)}B), "
        f"divider_x=47 且 x=48 间隔列零碰撞={gap48_clean}",
    ))
    return results


def _verify_od11(patched: bytes, max_pwr: int, want_t0: int) -> list[tuple[bool, str]]:
    """Unicorn 验证 AD400 Pro 1.1/1 独立额外档：往返步进、全 7 品牌 1.625x + muldiv 9500µs、t0.1、点阵 1.1/1、RF/Flash 清零。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4  # type: ignore

    results: list[tuple[bool, str]] = []

    def _step(fn_addr: int, pwr: int, od: int) -> tuple[int, int]:
        mu = cm0_flash.run_uc_call(
            patched,
            fn_addr,
            ram_init={
                0x20000120 + 0x18: b"\x00",
                0x20000120 + 0x12: b"\x01",
                0x20000120 + 0x15: b"\x02",
                0x20000120 + 0x1A: b"\x00",
                0x20000133: bytes([pwr]),
                _OD11_FLAG: bytes([od]),
            },
            stubs={0x08003990: lambda uc: None, 0x0800CB98: lambda uc: None, 0x0800DE58: lambda uc: None},
        )
        return mu.mem_read(0x20000133, 1)[0], mu.mem_read(_OD11_FLAG, 1)[0]

    # 1. 严格往返步进：1/2+0.9 -> 1/1 -> 1.1/1 -> 1.1/1 -> 1/1 -> 1/2+0.9 + 下限钳位
    s1 = _step(0x08009BF4, 1, 0)
    s2 = _step(0x08009BF4, *s1)
    s3 = _step(0x08009BF4, *s2)
    s4 = _step(0x08004FD0, *s3)
    s5 = _step(0x08004FD0, *s4)
    s_bot = _step(0x08004FD0, max_pwr, 0)
    ok_seq = (s1 == (0, 0) and s2 == (0, 1) and s3 == (0, 1) and s4 == (0, 0) and s5 == (1, 0) and s_bot == (max_pwr, 0))
    results.append((
        ok_seq,
        f"Unicorn 1.1/1 往返步进验证 (1/2+0.9->{s1}->{s2}->{s3}->{s4}->{s5}, bottom={s_bot})"
        if ok_seq else f"1.1/1 步进异常：{s1}, {s2}, {s3}, {s4}, {s5}, bot={s_bot}",
    ))

    # 2. 全 7 品牌闪光路径 1/1 vs 1.1/1（Set 0=4700->7637µs；490V->7952µs；HSS=4700µs）
    brand_entries = (0x08003ED8, 0x0800711C, 0x0800A2E4, 0x0800AFB8, 0x0800B52C, 0x0800B78C, 0x0800C510)
    ok_b = True
    b_err = ""
    for b_idx, entry in enumerate(brand_entries, 1):
        for od, v_adc, want in ((0, 500, 4700), (1, 500, 7637), (1, 490, 7951)):
            mu = cm0_flash.run_uc_call(
                patched, entry,
                ram_init={
                    0x200001C4: struct.pack("<I", want_t0),
                    0x20000160: struct.pack("<H", v_adc),
                    0x20000132: b"\x01",
                    0x20000133: b"\x00",
                    0x200013E8: b"\x00",
                    _OD11_FLAG: bytes([od]),
                },
            )
            got = struct.unpack("<H", mu.mem_read(0x2000016A, 2))[0]
            if got != want:
                ok_b = False
                b_err = f"B{b_idx}(0x{entry:08X}) od={od} V={v_adc}: got {got} != {want}"
                break
        if not ok_b:
            break
    results.append((
        ok_b,
        "Unicorn 1.1/1 全 7 品牌路径验证通过（1/1=4700µs，1.1/1=7637µs@500V / 7951µs@490V）"
        if ok_b else f"1.1/1 品牌路径失败：{b_err}",
    ))

    # 3. muldiv 0x0800C110 末级钳位（1/1 5500µs，1.1/1 9500µs）
    m_norm = cm0_flash.run_uc_call(
        patched, 0x0800C110,
        regs={UC_ARM_REG_R0: 5400, UC_ARM_REG_R1: 400, UC_ARM_REG_R2: 500},
        ram_init={0x20000132: b"\x01", 0x20000133: b"\x00", _OD11_FLAG: b"\x00"},
    ).reg_read(UC_ARM_REG_R0) & 0xFFFF
    m_od_pass = cm0_flash.run_uc_call(
        patched, 0x0800C110,
        regs={UC_ARM_REG_R0: 5400, UC_ARM_REG_R1: 490, UC_ARM_REG_R2: 500},
        ram_init={0x20000132: b"\x01", 0x20000133: b"\x00", _OD11_FLAG: b"\x01"},
    ).reg_read(UC_ARM_REG_R0) & 0xFFFF
    m_od_cap = cm0_flash.run_uc_call(
        patched, 0x0800C110,
        regs={UC_ARM_REG_R0: 5400, UC_ARM_REG_R1: 400, UC_ARM_REG_R2: 500},
        ram_init={0x20000132: b"\x01", 0x20000133: b"\x00", _OD11_FLAG: b"\x01"},
    ).reg_read(UC_ARM_REG_R0) & 0xFFFF
    ok_md = (m_norm == 5500 and m_od_pass == 9136 and m_od_cap == 9500)
    results.append((ok_md, f"Unicorn 1.1/1 muldiv 钳位：1/1={m_norm}µs，1.1/1 490V={m_od_pass}µs，末级={m_od_cap}µs"))

    # 4. t0.1 0x08005730 传入缩放脉宽 (4700*9=42300 -> *13>>3=68737)
    t01_r0: list[int] = []

    def _div_stub(uc):
        r0 = uc.reg_read(UC_ARM_REG_R0)
        r1 = uc.reg_read(UC_ARM_REG_R1)
        t01_r0.append(r0)
        uc.reg_write(UC_ARM_REG_R0, (r0 // r1) if r1 else 0)

    cm0_flash.run_uc_call(
        patched, 0x08005730,
        regs={UC_ARM_REG_R0: 0, UC_ARM_REG_R1: 1},
        ram_init={0x20000140: b"\x00", 0x20000132: b"\x01", 0x20000133: b"\x00", 0x200013E8: b"\x00", _OD11_FLAG: b"\x01"},
        stubs={0x08005D54: lambda uc: None, 0x080060F8: lambda uc: None, 0x080030F0: _div_stub},
    )
    ok_t01 = bool(t01_r0 and t01_r0[0] == 68737)
    results.append((ok_t01, f"Unicorn 1.1/1 t0.1 首除={t01_r0[:1]} (期望 [68737])"))

    # 5. 点阵主屏显示 0x08006614：1/1 仅传 big(78,1)；1.1/1 绘制 small "1.1/" + big(81,1)
    def _cap_disp(od: int) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        sm: list[tuple[int, int]] = []
        bg: list[tuple[int, int]] = []
        cm0_flash.run_uc_call(
            patched, 0x08006614,
            regs={UC_ARM_REG_R0: 6, UC_ARM_REG_R1: 0x3A},
            ram_init={0x20000132: b"\x01", 0x20000133: b"\x00", 0x20000140: b"\x00", _OD11_FLAG: bytes([od])},
            stubs={
                0x08005B18: lambda uc: sm.append((uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF)),
                0x08005B78: lambda uc: None,
                0x08005BE4: lambda uc: bg.append((uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF)),
            },
        )
        return sm, bg

    sm_11, bg_11 = _cap_disp(0)
    sm_od, bg_od = _cap_disp(1)
    ok_dp = (
        sm_11 == [(58, 1), (70, 0x0D)] and bg_11 == [(78, 1)]
        and sm_od == [(49, 1), (59, 0x0C), (63, 1), (75, 0x0D)] and bg_od == [(81, 1)]
    )
    results.append((ok_dp, f"Unicorn 1.1/1 主屏显示：1/1={sm_11}+{bg_11}，1.1/1={sm_od}+{bg_od}"))

    # 6. RF 0xFE (1.1/1) 接收 + 正常 RF 清零 + Flash 载入清零 OD11
    mu_rf_fe = cm0_flash.run_uc_call(
        patched, 0x0800C134,
        regs={UC_ARM_REG_R0: 0x0F, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0xFE},
        ram_init={0x20000123: b"\x0f", 0x20000132: b"\x01", 0x20000133: b"\x20", _OD11_FLAG: b"\x00"},
        stubs={0x0800DDF8: lambda uc: None},
    )
    fe_m = mu_rf_fe.mem_read(0x20000133, 1)[0]
    fe_od = mu_rf_fe.mem_read(_OD11_FLAG, 1)[0]

    mu_rf = cm0_flash.run_uc_call(
        patched, 0x0800C3B4,
        regs={UC_ARM_REG_R2: max_pwr},
        ram_init={_OD11_FLAG: b"\x01"},
        stop_addr=0x0800C462,
    )
    rf_m = mu_rf.mem_read(0x20000133, 1)[0]
    rf_od = mu_rf.mem_read(_OD11_FLAG, 1)[0]
    mu_fl = cm0_flash.run_uc_call(
        patched, 0x0800BEFA,
        regs={UC_ARM_REG_R0: 0x20000133, UC_ARM_REG_R3: max_pwr + 2, UC_ARM_REG_R4: max_pwr},
        ram_init={0x20000133: b"\x00", _OD11_FLAG: b"\x01"},
        stop_addr=0x0800BF02,
    )
    fl_m = mu_fl.mem_read(0x20000133, 1)[0]
    fl_od = mu_fl.mem_read(_OD11_FLAG, 1)[0]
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
                 my_grp: int = 0x0A, init_ttl: int = 0x77, init_brand: int = 3):
        mu = cm0_flash.run_uc_call(
            patched, 0x0800C134,
            regs={UC_ARM_REG_R0: wire, UC_ARM_REG_R1: key_b, UC_ARM_REG_R2: val_b},
            ram_init={
                0x20000123: bytes([my_grp]),
                0x20000132: b"\x00",       # TTL 模式
                0x20000143: bytes([init_brand]),
                0x20000169: bytes([init_ttl]),
                _NTTL_STATE_RAM: bytes(4),
            },
            stubs={0x0800DDF8: lambda uc: None},
        )
        return (
            mu.mem_read(0x20000169, 1)[0],
            mu.mem_read(0x20000143, 1)[0],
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
        want_t0 = _TTL0_1024 if is_1024 else (_TTL0_512 if is_512 else _TTL0_256)
        results.extend(_verify_od11(patched, max_pwr, want_t0))
    if opts.get("anti_replay"):
        from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R3  # type: ignore

        # 验证 C.Fn Page 3 抗重放第 3 行 AR (y=10..11, x=0x96..0xC0) 真实 FB 渲染 + Page 2 Item 11 (0x08004BEA) + Flash 载入 KEY=2
        fb_addr = 0x200004E8
        mu_ar_fb = cm0_flash.run_uc_call(
            patched, 0x080041B0,
            ram_init={0x2000013A: b"\x0D", 0x20000139: b"\x01", _KEY_FLAG_ADDR: b"\x02", fb_addr: b"\x00" * (240 * 16)},
            max_insns=500000,
        )
        fb_ar = bytes(mu_ar_fb.mem_read(fb_addr, 240 * 16))
        ar_row_px = sum(bin(fb_ar[p * 240 + x]).count("1") for p in (10, 11) for x in range(0x96, 0xC0))
        mu_p2_11 = cm0_flash.run_uc_call(
            patched, 0x080041B0,
            ram_init={0x2000013A: b"\x0B", 0x20000139: b"\x01", fb_addr: b"\x00" * (240 * 16)},
            max_insns=500000,
        )
        p2_ok = any(mu_p2_11.mem_read(fb_addr, 240 * 16))
        mu_fl2 = cm0_flash.run_uc_call(
            patched, 0x08003068,
            regs={UC_ARM_REG_R1: 0x20000414, UC_ARM_REG_R3: 0x200013E8},
            ram_init={0x20000494 + 0x3C: struct.pack("<I", 2), _KEY_FLAG_ADDR: b"\x00"},
        )
        fl2_ok = mu_fl2.mem_read(_KEY_FLAG_ADDR, 1)[0] == 2
        results.append((
            ar_row_px > 40 and p2_ok and fl2_ok,
            f"Unicorn C.Fn 独立 KEY 3 态 FB 渲染与持久化：AR 行(y=10..11)={ar_row_px}px, Page2项11={p2_ok}, Flash载入KEY=2->{fl2_ok}",
        ))
    if opts.get("ui_redesign"):
        results.extend(_verify_ui_redesign(patched))
    return results


SPEC = cm0_flash.Cm0FlashSpec(
    device=DEVICE,
    image_size=72992,
    sync_fn=0x0800CAFC,
    orig_sync_fn=_ORIG_SYNC_FN,
    div_helper=0x080030F0,
    write_reg=0x0800E1FA,
    write_cmd=0x0800E2BC,
    delay_us=0x0800DF88,
    key_flag_addr=_KEY_FLAG_ADDR,
    key_on_value=1,
    key_off_values=(0,),
    settings_base=0x200013E8,
    cfn_switch_idx=13,
    cfn_id_idx=9,
    extra_patches=(),
    cfn_handlers=cm0_flash.CfnHandlerSpec(
        dec_entry=0x08004FD0,
        inc_entry=0x08009BF4,
        ui_base=0x20000120,
        off_open=0x18,
        off_edit=0x19,
        off_item=0x1A,
        stubs=(0x08003990, 0x0800CB98, 0x0800DE58),
    ),
    reader_verify=_verify_reader_mask,
    options_builder=_build_options,
    options_verifier=_verify_options,
    unlock_512_builder=lambda d: _build_power_patches(d, is_1024=False),
    unlock_512_verifier=lambda p, o: _verify_power_tier(p, o, is_1024=False),
    anti_replay=cm0_flash.AntiReplaySpec(
        cc_init_fn=0x0800DFB8,
        read_fifo_fn=0x0800E168,
        spi_read_byte_fn=0x0800E208,
        spi_xfer_byte_fn=0x0800E244,
        set_ch_fn=0x0800CABC,
        freq_tbl_addr=0x08013E02,
        ch_addr=0x20000142,
        id_addr=0x200013F1,
        state_addr=0x20001450,
        rx_fifo_bl_addr=0x0800BC2E,
        rx_1a_addr=0x0800BC24,
        rx_1a_orig=bytes.fromhex("28781a28"),
        rx_1a_reg=5,
        pktlen_write_sites=(0x0800BC54, 0x0800C2D4, 0x0800DDBC),
        aux_cave_addr=0,
        aux_cave_size=0,
        mx_gpio_compact=cm0_flash.MxGpioCompactSpec(
            fn_addr=0x0800A708,
            fn_size=556,
            ahbenr_mask=0x007E0000,
            write_pin_fn=0x08008A72,
            gpio_init_fn=0x08008910,
            nvic_set_prio_fn=0x08008CA8,
            nvic_enable_fn=0x08008C94,
            write_pins=(
                (4, 0x000C, 0), (5, 0x0200, 0), (5, 0x0400, 1), (2, 0x0012, 0),
                (0, 0x0090, 0), (2, 0x0020, 1), (1, 0x0007, 1), (4, 0xFF80, 1),
                (1, 0x8020, 0), (3, 0x0304, 1), (3, 0x0063, 0),
            ),
            gpio_inits=(
                (4, 0xFF8C, 1, 0, 0), (4, 0x0030, 0, 1, 0), (5, 0x0600, 1, 0, 0), (2, 0x0C01, 0, 1, 0),
                (2, 0x0032, 1, 0, 0), (0, 0x0090, 1, 0, 0), (0, 0x0040, 0, 2, 0), (1, 0x8027, 1, 0, 0),
                (3, 0x0367, 1, 0, 0), (3, 0x0400, 0, 1, 0), (2, 0x00C0, 2, 1, 0), (0, 0x8100, 0, 1, 0),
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
