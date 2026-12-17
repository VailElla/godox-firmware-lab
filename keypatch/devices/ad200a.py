# -*- coding: utf-8 -*-
"""Godox AD200 Pro (Version A) V1.60 —— 私有密钥「F8 开关」+ 可选 1/512 超低功率补丁模块。

用户可见语义
------------
1. **私有密钥开关（必选核心）**：
   复用灯端 C.Fn 菜单第 8 项 **F8**（原厂「稳定色温模式 OFF/ON」，RAM `0x2000034B = settings[7]`，
   随 EEPROM 字节 `0x27` 自动掉电保存）作为私有密钥开关：
   * `F8 = ON  (1)` -> CC2500 SYNC1/0 = 16 位私有 KEY（拦截未配对原厂引闪器）
   * `F8 = OFF (0)` -> CC2500 SYNC1/0 = 原厂 `50024 // (ID + 1)`（官方 CH/ID 完整保留）
   原位 56 字节改写 `0x0800B9A4..0x0800B9DB`（无 SCAL/延时）+ F8 改值即时生效
   （`0x08004573`/`0x080083DB`: `bne -> blo`）+ 屏蔽全部 6 处稳定色温读者与 1 处静默清零
   （`0x0800BC6A`）。

2. **可选 `unlock_512`（默认关）：解锁 M 模式 `1/512`（0.1 EV 步进，`0x51..0x5A`）**：
   * 经 ROM 实测，AD200 Pro VerA 原厂 4 灯头 TTL 标定脉宽表 `0x0800D68A`（每头 101 项 u16，
     步距 202 B）的 `[20..100]` 与原厂 4 灯头 M 表 `0x0800CEF2`（81 项）**81/81 逐字节完全一致**，
     且在 `TTL[h][10]` 存有原厂标定 `1/512` 脉宽：
     - 菲涅尔灯头 (Head 0)：`52 µs`（1/256 为 `65 µs`）
     - 裸管灯头 (Head 1)：`61 µs`（1/256 为 `74 µs`）
     - H200R 圆灯头 (Head 2)：`143 µs`（原厂 TTL 钳位底限，与 1/256 相同）
     - 扩展灯头 (Head 3)：`122 µs`（原厂 TTL 钳位底限，与 1/256 相同）
   * M 脉宽查表（`0x08006154`）与 `t0.1` 闪光持续时间显示（`0x08004AF4`）重定向至
     `TTL[h][10..100]`（基址 `0x0800D69E`，步距 `0xCA`）；Multi 脉宽表 `0x0800CEF2` 原封不动。
   * **强制越界防护**：
     - M-HSS 查表 `0x080060E0` 原位钳位 `power > 0x50 -> 0x50`（实测 `TTL_HSS[h][10..20]`
       全部等于 `M_HSS[h][0]`，钳位后与原厂 100% 一致且零下溢）；
     - 热累计查表 `0x080080B0` 钳位 `power > 0x50 -> 0x50`（防止越界读 `0x0800DF62+82 = 6`）；
     - 放开 `-` 键、`EEPROM` 载入与 RF `0xBC` M 功率上限至 `0x5A`（RF `0xBD` Multi 仍钳位 `0x50`）；
     - 扩展主屏 3 位数码管显示 `0x0800508C` 支持 `1/512` 及 `1/512 +0.1..+0.9`。
   * 代码洞位于已被 F8 屏蔽永久失活的 1296 B 色温表 `0x0800D17C`（仅占 ~104 B，零文件增容）。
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
import common  # noqa: E402
import ext_8192  # noqa: E402
import native_ttl_rx  # noqa: E402
from families import cm0_flash  # noqa: E402

DEVICE = {
    "id": "ad200a",
    "name": "Godox AD200 Pro (Version A)",
    "kind": "flash",
    "model": "AD200 Pro (VerA)",
    "firmware_version": "V9.1.2",
    "image": "devices/ad200a/firmware/AD200pro_V1.60_VerA.bin",
    "base": 0x08003000,
    "sha256": "7cf66503f996e45348538b43aacb081bf2448d34e5cb02e8086c5cdfba7b7b2a",
    "out_name": "AD200pro_V1.60_VerA_key{key:04X}.bin",
    "container_name": "AD200Pro_V1.60_VerA_key{key:04X}_container.bin",
    "notes": "版本显示 V9.1；全 16 组 (A..F, 0..9, ALL=0x50)；C.Fn F8（RAM 0x2000034B）为 3 态密钥/抗重放开关（F1..F7 含 F7 无线 ID 0..99 完整保留）："
             "OFF -> 原厂 50024/(ID+1)，On -> 私有 SYNC=KEY^ID，Ar(抗重放) -> 12B SPECK-64/128 滚动码+白化+频偏+封堵盲闪；"
             "默认开启 M 模式（含正常/光引闪/无线 RX）1/1024 与途径 A 1.1/1（含 RF 0xFE 远程 1.1/1）",
    "usage": {
        "on": "C.Fn 菜单 F8 设为 On（普通私有 KEY）或 Ar（抗重放模式）",
        "tip": "设为 OFF 即切回原厂 ID 通信，F1..F7（含 F7 无线 ID 01..99）完好；支持 16 组 (A..F, 0..9)；M 模式（正常/无线 RX）支持 1/1024..1/1..1.1/1 及 RF 0xFE",
        "toggle": "按 MENU 进入 C.Fn 翻至 F8，旋钮切换 OFF / On / Ar（抗重放）（即时生效）",
        "on_state": "On 态：CC2500 同步字切换为私有 KEY^ID；Ar 态（抗重放）：同步启用 12B SPECK-64/128 滚动码+32 位 MAC+硬件白化+密钥频偏，彻底拦截重放与盲闪",
        "off_state": "CC2500 同步字与物理层回到原厂 50024/(ID+1) 4B 模式，完全兼容原厂引闪器",
        "indicator": "C.Fn 菜单 F8 显示 OFF / On / Ar；固件版本显示 9.1；主屏 COLOR 徽章随 KEY(On/Ar) 点亮",
        "side_effect": "复用 F8 标志位（F1..F7 原封不动），原厂稳定色温模式已屏蔽；HSS 1/1024 自动钳位至原厂最低 HSS 档",
        "persistence": "是（密钥/抗重放状态与 16 组号均随 EEPROM 掉电自动保存）",
    },
    "options": [
        antireplay.ANTI_REPLAY_OPTION,
        {
            "id": "unlock_1024",
            "label": "解锁 1/1024 超低功率档位",
            "description": "M 模式由 1/256 下探至 1/1024（0.1 EV 步进，复用 4 灯头原厂 TTL 标定脉宽 42/50/143/122µs，含 t0.1/HSS/热累计越界防护与屏幕显示）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "1024", False: "no1024"},
        },
        {
            "id": "unlock_512",
            "label": "兼容旧版 1/512 超低功率档位（仅在关闭 1/1024 时生效）",
            "description": "向后兼容选项：显式关闭 unlock_1024 且开启 unlock_512 时仍精确止步于 1/512 (52/61/143/122µs)",
            "type": "bool",
            "default": False,
            "filename_tag": {True: "512", False: ""},
        },
        {
            "id": "overdrive_11",
            "label": "1.1/1 满放压榨档（途径 A，不改高压充电电压）",
            "description": "在标准 1/1 之上新增独立 1.1/1 档位（拨轮 1/2+0.9 <-> 1/1 <-> 1.1）：保持原厂高压电容目标电压不变，安全延长满功率脉宽 1.625×（5000..5600µs -> 8125..9100µs）并仅在该档放行电压补偿末级钳位至 9500µs，3 位数码管净显 1.1（关则彻底还原原厂 1/1）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "", False: "no11"},
        },
        {
            "id": "ui_redesign",
            "label": "主屏状态指示重构",
            "description": "在主屏 HT1621B 段落 LCD 上复用 COLOR 徽章实时指示私有密钥锁定状态（F8=ON 点亮，F8=OFF 熄灭还原原厂视觉）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "UI", False: "noUI"},
        },
        dict(ext_8192.OVERDRIVE_LEVEL_OPTION),
        dict(ext_8192.UNLOCK_8192_OPTION),
    ],
}

_ORIG_SYNC_FN = bytes.fromhex(
    "0c4a10b5411c1046f7f7a0fb0446010a042000f08cffe1b2052000f088ff"
    "142000f050fe332000f0dbff7d20c00000f049fe10bd68c30000"
)
assert len(_ORIG_SYNC_FN) == 56

# 1/512 与 1/1024 代码洞起点（位于已被 F8 读者屏蔽永久失活的 1296 B 色温表 0x0800D17A..0x0800D689 内）
_CAVE_BASE = 0x0800D17C
_CAVE_ORIG_196 = bytes.fromhex(
    "6a00f0006c00f0006f00f0007200f0007500f0007800f0007b00f0007e00"
    "f0008200f0008600f0008a00f0008d00f0009000f0009400f0009800f000"
    "9c00f000a000f000a400f000a900f000ae00f000b400f000ba00f000c000"
    "f000c600f000ce00f000d400f000da00f500dc00f500e300f500eb00fa00"
    "eb00fa00f500fa00ff00ff000401ff000e01ff001801ff002701ff003601"
    "ff004501ff005401ff006801ff007c01ff009001ff00a401ff00b801ff00"
    "cc01ff00ea010401f401040108020401"
)
assert len(_CAVE_ORIG_196) == 196

# UI 指示独立代码洞（0x0800D240..0x0800D27F，与功率代码洞彻底分离，支持独立开关）
_UI_CAVE_BASE = 0x0800D240
_UI_CAVE_ORIG_64 = bytes.fromhex(
    "12020e0112020e012b020e01440218014402180162021801800218019e02"
    "2201a8022201d00222010c0327013403270152032c017a032c01ac033101"
    "e8033101"
)
assert len(_UI_CAVE_ORIG_64) == 64

# 1.1/1 安全满放独立代码洞（0x0800D280..0x0800D47F，同样位于已失活的色温表内，6 组独立状态槽位于零初始化 .bss 0x20000360）
_OD11_BASE = 0x20000360
_OD11_CAVE_BASE = 0x0800D280
_OD11_CAVE_ORIG_512 = bytes.fromhex(
    "1a0436014c0436017e043b01b0043b014605400178054501aa054a014006"
    "4a01a4064a016c074a0198084a01f6094a01b80b4a01d80e4a0124134a01"
    "b414f0007700f0007900f0007b00f0007d00f0007f00f0008100f0008400"
    "f0008700f0008a00f0008d00f0009100f0009500f0009a00f0009f00f000"
    "a400f000a900f000ae00f000b300f000b700f000bc00f000c100f000c600"
    "f000cc00f000d200f000d800f000de00f000e400f000eb00f000f500f000"
    "ff00f0000901f0001301f0001d01f0002c01f0003601f0004001f0004f01"
    "f0005e01f0006d01f0007c01f5008601f5009501f500a401fa00ae01fa00"
    "c201fa00d601fa00f401ff00fe01ff00"
    "1c02ff003a02ff005802ff008002ff009402090194020901b2020901da02"
    "09010c0313010c031301340313015c031d015c0322017a0327018e032c01"
    "a2033101ac033101de033601e8033b011a0440014c0445017e044501e204"
    "450178054a01aa054a0172064a013a074a0102084a0160094a01220b4a01"
    "e40c4a0168104a01b4140e01d2000e01d5000e01d8000e01dc000e01df00"
    "0e01e3000e01e7000e01eb000e01f0000e01f5000e01fa000e01ff000e01"
    "04010e0109010e010e010e0113010e0118010e011d010e0125010e012d01"
    "0e0136010e013c010e0143010e014a010e0152010e0159010e0163010e01"
    "6d010e0177010e0181010e0190010e01"
)
assert len(_OD11_CAVE_ORIG_512) == 512

# 16 组 (A..F, 0..9) 扩展代码洞（0x0800D480..0x0800D57F，位于已失活色温表后半段；真组号 1..16 存于零初始化 .bss 0x20000370）
_EXT_GRP_ADDR = 0x20000370
_NTTL_STATE_RAM = 0x20000374  # 4B 多品牌 Native TTL 状态块 (+0=HDR,+1=WIRE,+2=MASK,+3=EFF，零初始化 .bss)
_NTTL_CAVE_VA = 0x0800D410    # 112B 连续洞 (0x0800D410..0x0800D47F，位于已失活色温表内，零调用重定向)
_GRP16_CAVE_BASE = 0x0800D480
_GRP16_CAVE_ORIG_256 = bytes.fromhex(
    "9a010e01a9010e01b8010e01c2010e01cc010e01db011301e0011301ea01"
    "1301f9011301080213011c0213013002130144021301580213016c021301"
    "8002180194021801b2021801d0021801ee0218010c0318012a031d013e03"
    "1d0152031d0170031d01840327018e032701ac032701d4033101de033101"
    "1004310142043b014c043b0192043b01e2043b0146053b01aa053b010e06"
    "3b01a4063b013a073b0102083b01ca083b0192093b015a0a3b01220b3b01"
    "1c0c4a01800c4a01d80e4a01f8114a01e0150e01b0000e01b4000e01b700"
    "0e01bb000e01bf000e01c3000e01c6000e01ca000e01ce000e01d1000e01"
    "d5000e01da000e01df000e01e5000e01"
)
assert len(_GRP16_CAVE_ORIG_256) == 256

_TTL_HEAD0_1024 = 0x0800D68A  # TTL[0][0]  (42 µs)
_TTL_HEAD3_1024 = 0x0800D8E8  # TTL[3][0]  (122 µs)
_TTL_HEAD0_512 = 0x0800D69E   # TTL[0][10] (52 µs)
_TTL_HEAD3_512 = 0x0800D8FC   # TTL[3][10] (122 µs)


def _build_cave(is_1024: bool) -> tuple[bytes, dict[str, int]]:
    """在 0x0800D17C 生成 1/512 或 1/1024 辅助子程序（thermal 钳位 / RF 限幅 / 屏幕数字查表）。"""
    max_pwr = 0x64 if is_1024 else 0x5A
    max_idx = 10 if is_1024 else 9
    a = cm0_flash.Asm(_CAVE_BASE)

    # 1. cave_thermal: 替代 0x080080B0 `ldrb r0,[r3,r0]; ldrb r0,[r1,r0]`
    a.label("thermal")
    a.emit(cm0_flash.t_ldrb_reg(0, 3, 0))
    a.emit(cm0_flash.t_cmp_imm(0, 0x50))
    a.branch("bls", "th_ok")
    a.emit(cm0_flash.t_movs_imm(0, 0x50))
    a.label("th_ok")
    a.emit(cm0_flash.t_ldrb_reg(0, 1, 0))
    a.emit(cm0_flash.t_bx_lr())

    # 2. cave_rf: 替代 0x0800B2DA M/Multi 限幅（0x20000068 -> max_pwr, 0x2000006E -> 0x50）
    a.label("rf")
    a.emit(cm0_flash.t_uxtb(1, 0))
    a.emit(cm0_flash.t_cmp_imm(1, 0x68))
    a.branch("beq", "rf_m")
    a.emit(cm0_flash.t_movs_imm(1, 0x50))
    a.branch("b", "rf_chk")
    a.label("rf_m")
    a.emit(cm0_flash.t_movs_imm(1, max_pwr))
    a.label("rf_chk")
    a.emit(cm0_flash.t_strb_reg(2, 0, 6))
    a.emit(cm0_flash.t_cmp_reg(2, 1))
    a.branch("bls", "rf_ret")
    a.emit(cm0_flash.t_cmp_imm(2, 0xFF))
    a.branch("beq", "rf_ret")
    a.emit(cm0_flash.t_strb_reg(1, 0, 6))
    a.label("rf_ret")
    a.emit(cm0_flash.t_bx_lr())

    # 3. cave_disp: 输入 r0=(max_pwr-power)/10, r4=0x20000068, r5=group, r6=max_pwr -> 输出 r0,r7,r5
    a.label("disp")
    a.emit(cm0_flash.t_uxtb(0, 0))
    a.emit(cm0_flash.t_cmp_imm(0, max_idx))
    a.branch("bls", "disp_ok")
    a.emit(cm0_flash.t_strb_reg(6, 4, 5))
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.label("disp_ok")
    a.emit(cm0_flash.t_lsls_imm(1, 0, 1))
    a.emit(cm0_flash.t_adds_reg(1, 1, 0))
    a.ldr_pc(2, "disp_tbl_ptr")
    a.emit(cm0_flash.t_adds_reg(1, 1, 2))
    a.emit(cm0_flash.t_ldrb_imm(0, 1, 0))
    a.emit(cm0_flash.t_ldrb_imm(7, 1, 1))
    a.emit(cm0_flash.t_ldrb_imm(5, 1, 2))
    a.emit(cm0_flash.t_bx_lr())

    a.align4()
    a.label("disp_tbl_ptr")
    tbl_addr = a.here() + 4
    a.word(tbl_addr)
    a.label("disp_tbl")
    assert a.here() == tbl_addr
    rows = []
    if is_1024:
        # 1/1024 档位在 3 位数码管（已自带左侧 "1/" 符号）上以 "1/024" 完整展示尾数 + 支持 +0.1..+0.9
        rows.extend([0, 2, 4])
    rows.extend([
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
    ])
    a.emit(bytes(rows))
    blob = a.finish()
    assert len(blob) <= len(_CAVE_ORIG_196), len(blob)
    return blob, dict(a.labels)


def _build_ui_cave() -> tuple[bytes, int]:
    """在 0x0800D240 生成主屏 COLOR 段（KEY 状态指示）钩子，与功率代码洞完全独立。"""
    a = cm0_flash.Asm(_UI_CAVE_BASE)
    a.label("ui_hook")
    a.emit(cm0_flash.t_push(0, lr=True))
    a.emit(cm0_flash.t_movs_imm(1, 0x0A))
    a.emit(cm0_flash.t_movs_imm(0, 3))
    a.bl(0x0800CACC)
    a.ldr_pc(0, "u_flag")
    a.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a.emit(cm0_flash.t_cmp_imm(0, 1))
    a.branch("blo", "u_ret")
    a.emit(cm0_flash.t_movs_imm(1, 0x1C))
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.bl(0x0800CACC)
    a.label("u_ret")
    a.emit(cm0_flash.t_pop(0, pc=True))
    a.align4()
    a.label("u_flag")
    a.word(0x2000034B)
    blob = a.finish()
    assert len(blob) <= len(_UI_CAVE_ORIG_64), len(blob)
    return blob, a.labels["ui_hook"]


def _build_hss_clamp_inplace() -> bytes:
    """原位重写 0x080060E0..0x08006105（38 B）：M-HSS 查表前钳位 power > 0x50 -> 0x50。"""
    a = cm0_flash.Asm(0x080060E0)
    a.ldr_pc(1, 0x0800613C)                # r1 = &0x2000004A (group)
    a.ldr_pc(0, 0x08006138)                # r0 = 0x20000068 (M_POWER_ARR)
    a.emit(cm0_flash.t_ldrb_imm(1, 1, 0))  # r1 = group
    a.emit(cm0_flash.t_ldrb_reg(0, 0, 1))  # r0 = M_POWER[group]
    a.emit(cm0_flash.t_movs_imm(1, 0x50))  # r1 = 0x50
    a.emit(cm0_flash.t_cmp_reg(0, 1))      # if (power > 0x50)
    a.branch("bls", "ok")
    a.emit(cm0_flash.t_mov(0, 1))          #   power = 0x50
    a.label("ok")
    a.emit(cm0_flash.t_subs_reg(0, 1, 0))  # r0 = 0x50 - clamped (0..80)
    a.ldr_pc(1, 0x08006140)                # r1 = &0x2000007A
    a.emit(cm0_flash.t_strb_imm(0, 1, 0))  # *(0x2000007A) = r0
    a.emit(cm0_flash.t_lsls_imm(1, 0, 1))  # r1 = idx * 2
    a.ldr_pc(0, 0x08006144)                # r0 = &0x2000000A (head_type)
    a.emit(cm0_flash.t_ldrb_imm(3, 0, 0))  # r3 = head_type
    a.ldr_pc(2, 0x08006148)                # r2 = 0x0800D9B2 (M_HSS)
    while len(a.code) < 38:
        a.emit(cm0_flash.t_nop())
    out = a.finish()
    assert len(out) == 38, len(out)
    return out


def _build_power_patches(
    is_1024: bool, *, is_od11: bool = False
) -> list[tuple[int, bytes, bytes, str]]:
    """构建 1/1024（默认）或向后兼容 1/512 的全部补丁；is_od11=True 时跳过与 overdrive_11 共享的槽位。"""
    cave_blob, labels = _build_cave(is_1024)
    cave_orig = _CAVE_ORIG_196[: len(cave_blob)]
    max_pwr = 0x64 if is_1024 else 0x5A
    tag = "1/1024" if is_1024 else "1/512"
    ttl_h0 = _TTL_HEAD0_1024 if is_1024 else _TTL_HEAD0_512
    ttl_h3 = _TTL_HEAD3_1024 if is_1024 else _TTL_HEAD3_512

    a_m3 = cm0_flash.Asm(0x080061D8)
    a_m3.emit(cm0_flash.t_lsls_imm(0, 0, 1))
    a_m3.ldr_pc(2, 0x08006204)
    a_m3.emit(cm0_flash.t_ldrh_reg(0, 2, 0))
    if is_od11:
        a_m3.branch("b", 0x08006192)
    else:
        a_m3.emit(cm0_flash.t_bx_lr())
    a_m3.emit(cm0_flash.t_nop())
    a_m3.emit(cm0_flash.t_nop())
    m_head3_new = a_m3.finish()

    a_t3 = cm0_flash.Asm(0x08004C14)
    a_t3.emit(cm0_flash.t_lsls_imm(0, 1, 1))
    a_t3.ldr_pc(2, 0x08004C90)
    a_t3.emit(cm0_flash.t_ldrh_reg(1, 2, 0))
    a_t3.branch("b", 0x08004B40)
    a_t3.emit(cm0_flash.t_nop())
    a_t3.emit(cm0_flash.t_nop())
    t01_head3_new = a_t3.finish()

    a_dp = cm0_flash.Asm(0x08005104)
    a_dp.bl(labels["disp"])
    a_dp.emit(cm0_flash.t_cmp_imm(7, 0))
    a_dp.branch("beq", 0x080051AC)
    a_dp.branch("b", 0x08005148)
    a_dp.emit(cm0_flash.t_nop())
    disp_head_new = a_dp.finish()

    patches: list[tuple[int, bytes, bytes, str]] = [
        (_CAVE_BASE, cave_orig, cave_blob, f"{tag} 代码洞（热累计钳位 / RF 限幅 / 数码管查表）"),
        (0x080050B4, bytes.fromhex("50265028"), bytes([max_pwr, 0x26, max_pwr, 0x28]), f"{tag}：M 功率显示基准与上限 0x50 -> 0x{max_pwr:02X}"),
        (0x08005104, bytes.fromhex("0006000e10d0012812d00228"), disp_head_new, f"{tag}：M 功率显示扩展至分母表（含 {tag}）"),
        (0x0800615C, bytes.fromhex("5021"), bytes([max_pwr, 0x21]), f"{tag}：M 脉宽查表索引基准 0x50 -> 0x{max_pwr:02X}"),
        (0x080061C2, bytes.fromhex("8030"), bytes.fromhex("a830"), f"{tag}：M 脉宽 Head 1 步距 0xA2 -> 0xCA"),
        (0x080061D2, bytes.fromhex("4130"), bytes.fromhex("9130"), f"{tag}：M 脉宽 Head 2 步距 0x144 -> 0x194"),
        (0x080061D8, bytes.fromhex("40008018ff30c130c08c7047"), m_head3_new, f"{tag}：M 脉宽 Head 3 重定向至 TTL[3]"),
        (0x08006200, bytes.fromhex("f2ce00087ad10008"), struct.pack("<II", ttl_h0, ttl_h3), f"{tag}：M 脉宽表基址 -> TTL[0] / TTL[3]"),
        (0x08004B12, bytes.fromhex("5021"), bytes([max_pwr, 0x21]), f"{tag}：t0.1 脉宽查表索引基准 0x50 -> 0x{max_pwr:02X}"),
        (0x08004BFE, bytes.fromhex("8030"), bytes.fromhex("a830"), f"{tag}：t0.1 Head 1 步距 0xA2 -> 0xCA"),
        (0x08004C0E, bytes.fromhex("4130"), bytes.fromhex("9130"), f"{tag}：t0.1 Head 2 步距 0x144 -> 0x194"),
        (0x08004C14, bytes.fromhex("48008018ff30c130c18c8fe7"), t01_head3_new, f"{tag}：t0.1 Head 3 重定向至 TTL[3]"),
        (0x08004C80, bytes.fromhex("f2ce0008"), struct.pack("<I", ttl_h0), f"{tag}：t0.1 表基址 -> TTL[0]"),
        (0x08004C90, bytes.fromhex("7ad10008"), struct.pack("<I", ttl_h3), f"{tag}：t0.1 Head 3 字面量 -> TTL[3]"),
        (0x080060E0, bytes.fromhex("1649154809785022415c1548511a017014481249037810480978134a405c5021081a0006c10d"), _build_hss_clamp_inplace(), f"{tag} 安全防护：M-HSS 查表原位钳位 power<=0x50（防下溢）"),
        (0x080080B0, bytes.fromhex("185c085c"), cm0_flash.t_bl(0x080080B0, labels["thermal"]), f"{tag} 安全防护：热累计查表钳位 power<=0x50（防越界读）"),
    ]
    if not is_od11:
        a_rf = cm0_flash.Asm(0x0800B2DA)
        a_rf.bl(labels["rf"])
        a_rf.branch("b", 0x0800B356)
        while len(a_rf.code) < 16:
            a_rf.emit(cm0_flash.t_nop())
        patches.extend([
            (0x080045E0, bytes.fromhex("5028"), bytes([max_pwr, 0x28]), f"{tag}：减键 M 功率下探上限 0x50 -> 0x{max_pwr:02X}"),
            (0x0800AB42, bytes.fromhex("5028"), bytes([max_pwr, 0x28]), f"{tag}：EEPROM 载入 M 功率上限 0x50 -> 0x{max_pwr:02X}"),
            (0x0800B2DA, bytes.fromhex("502a82553ad9ff2a38d05021815535e0"), a_rf.finish(), f"{tag}：RF 0xBC M 功率接受 0x{max_pwr:02X}（Multi 保持 0x50）"),
        ])
    return patches


def _build_od11_patches(max_pwr: int, has_power_tier: bool) -> list[tuple[int, bytes, bytes, str]]:
    """构建 1.1/1 独立额外档位（途径 A：1/2+0.9 <-> 1/1 <-> 1.1，不改高压充电电压，1.625x 脉宽）。"""
    a = cm0_flash.Asm(_OD11_CAVE_BASE)

    def _emit_is_od11_m(fail_lbl: str, *, use_eff_grp: bool = False) -> None:
        """检查非 HSS M 模式 + M_PWR[grp]==0 + OD11[grp]!=0；仅使用 r1, r2, r3，保留 r0。"""
        a.ldr_pc(1, "p_41")
        a.emit(cm0_flash.t_ldrb_imm(1, 1, 0))
        a.emit(cm0_flash.t_movs_imm(2, 0x13))
        a.emit(cm0_flash.t_ands(1, 2))
        a.emit(cm0_flash.t_cmp_imm(1, 1))
        a.branch("bne", fail_lbl)
        if use_eff_grp:
            a.ldr_pc(1, "p_49")
            a.emit(cm0_flash.t_ldrb_imm(1, 1, 0))
            a.emit(cm0_flash.t_movs_imm(2, 0))
            a.emit(cm0_flash.t_cmp_imm(1, 0))
            a.branch("beq", "grp_ok_" + fail_lbl)
            a.ldr_pc(2, "p_4a")
            a.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
            a.label("grp_ok_" + fail_lbl)
        else:
            a.ldr_pc(2, "p_4a")
            a.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
        a.ldr_pc(1, "p_68")
        a.emit(cm0_flash.t_ldrb_reg(1, 1, 2))
        a.emit(cm0_flash.t_cmp_imm(1, 0))
        a.branch("bne", fail_lbl)
        a.ldr_pc(1, "p_od")
        a.emit(cm0_flash.t_ldrb_reg(1, 1, 2))
        a.emit(cm0_flash.t_cmp_imm(1, 0))
        a.branch("beq", fail_lbl)

    # 1. od_pulse_scale(r0=pulse_us) -> (pulse*13)>>3 iff 1.1 active
    a.label("pulse_scale")
    _emit_is_od11_m("ps_ret")
    a.emit(cm0_flash.t_movs_imm(1, 13))
    a.emit(cm0_flash.t_muls(0, 1))
    a.emit(cm0_flash.t_lsrs_imm(0, 0, 3))
    a.label("ps_ret")
    a.emit(cm0_flash.t_bx_lr())

    # 2. od_muldiv_clamp(r0=scaled_us) -> clamp to 9500 iff 1.1 active else 5500
    a.label("muldiv_clamp")
    _emit_is_od11_m("mc_norm")
    a.ldr_pc(1, "p_9500")
    a.branch("b", "mc_chk")
    a.label("mc_norm")
    a.ldr_pc(1, "p_5500")
    a.label("mc_chk")
    a.emit(cm0_flash.t_cmp_reg(0, 1))
    a.branch("bls", "mc_ret")
    a.emit(cm0_flash.t_mov(0, 1))
    a.label("mc_ret")
    a.emit(cm0_flash.t_uxth(0, 0))
    a.emit(cm0_flash.t_bx_lr())

    # 3. od_t01_div(r0=1000000, r1=pulse_us) -> scale r1=(r1*13)>>3 iff 1.1 active, tail-call 0x080030F0
    a.label("t01_div")
    a.emit(cm0_flash.t_push((1 << 4) | (1 << 5), lr=True))
    a.emit(cm0_flash.t_mov(4, 0))
    a.emit(cm0_flash.t_mov(5, 1))
    _emit_is_od11_m("t01_go", use_eff_grp=True)
    a.emit(cm0_flash.t_movs_imm(0, 13))
    a.emit(cm0_flash.t_muls(5, 0))
    a.emit(cm0_flash.t_lsrs_imm(5, 5, 3))
    a.label("t01_go")
    a.emit(cm0_flash.t_mov(0, 4))
    a.emit(cm0_flash.t_mov(1, 5))
    a.bl(0x080030F0)
    a.emit(cm0_flash.t_pop((1 << 4) | (1 << 5), pc=True))

    # 4. od_disp_pre(r0=M_PWR[r5], r5=grp) -> returns 1 if drew "1.1" (no "1/"), else turns on "1/" and returns 0
    # Must preserve r4, r5!
    a.label("disp_pre")
    a.emit(cm0_flash.t_push(0, lr=True))
    a.emit(cm0_flash.t_cmp_imm(0, 0))
    a.branch("bne", "dp_normal")
    a.ldr_pc(0, "p_41")
    a.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a.emit(cm0_flash.t_movs_imm(1, 0x10))
    a.emit(cm0_flash.t_ands(0, 1))
    a.emit(cm0_flash.t_cmp_imm(0, 0))
    a.branch("bne", "dp_normal")
    a.ldr_pc(0, "p_od")
    a.emit(cm0_flash.t_ldrb_reg(0, 0, 5))
    a.emit(cm0_flash.t_cmp_imm(0, 0))
    a.branch("beq", "dp_normal")
    # Draw blank leftmost + '1' + '.' + '1' without "1/"
    a.emit(cm0_flash.t_movs_imm(1, 0x14))
    a.emit(cm0_flash.t_movs_imm(0, 0x10))
    a.bl(0x08008F70)
    a.emit(cm0_flash.t_movs_imm(1, 0x12))
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.bl(0x08008FDC)
    a.emit(cm0_flash.t_movs_imm(1, 0x16))
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.bl(0x0800CACC)
    a.emit(cm0_flash.t_movs_imm(1, 0x10))
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.bl(0x08009048)
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.emit(cm0_flash.t_pop(0, pc=True))
    a.label("dp_normal")
    a.emit(cm0_flash.t_movs_imm(1, 0x16))
    a.emit(cm0_flash.t_movs_imm(0, 3))
    a.bl(0x0800CACC)
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.emit(cm0_flash.t_pop(0, pc=True))

    # 5. od_dec(r0=0x20000068, r1=grp) — MUST preserve r2! (used at 0x0800460E)
    a.label("dec")
    a.emit(cm0_flash.t_ldrb_reg(3, 0, 1))
    a.ldr_pc(0, "p_od")
    a.emit(cm0_flash.t_cmp_imm(3, 0))
    a.branch("bne", "dec_step")
    a.emit(cm0_flash.t_ldrb_reg(3, 0, 1))
    a.emit(cm0_flash.t_cmp_imm(3, 0))
    a.branch("beq", "dec_zero_to_1")
    a.emit(cm0_flash.t_movs_imm(3, 0))
    a.emit(cm0_flash.t_strb_reg(3, 0, 1))
    a.emit(cm0_flash.t_bx_lr())
    a.label("dec_zero_to_1")
    a.emit(cm0_flash.t_movs_imm(3, 0))
    a.label("dec_step")
    a.emit(cm0_flash.t_push(1 << 4, lr=False))
    a.emit(cm0_flash.t_movs_imm(4, 0))
    a.emit(cm0_flash.t_strb_reg(4, 0, 1))
    a.emit(cm0_flash.t_cmp_imm(3, max_pwr))
    a.branch("bhs", "dec_pop")
    a.emit(cm0_flash.t_adds_ri(3, 3, 1))
    a.ldr_pc(0, "p_68")
    a.emit(cm0_flash.t_strb_reg(3, 0, 1))
    a.label("dec_pop")
    a.emit(cm0_flash.t_pop(1 << 4, pc=False))
    a.emit(cm0_flash.t_bx_lr())

    # 6. od_inc(r0=0x20000068, r1=grp) — MUST preserve r2! (used at 0x0800848A)
    a.label("inc")
    a.emit(cm0_flash.t_ldrb_reg(3, 0, 1))
    a.emit(cm0_flash.t_cmp_imm(3, 0))
    a.branch("bne", "inc_step")
    a.ldr_pc(3, "p_41")
    a.emit(cm0_flash.t_ldrb_imm(3, 3, 0))
    a.emit(cm0_flash.t_movs_imm(0, 0x10))
    a.emit(cm0_flash.t_ands(3, 0))
    a.emit(cm0_flash.t_cmp_imm(3, 0))
    a.branch("bne", "inc_clr")
    a.ldr_pc(0, "p_od")
    a.emit(cm0_flash.t_movs_imm(3, 1))
    a.emit(cm0_flash.t_strb_reg(3, 0, 1))
    a.emit(cm0_flash.t_bx_lr())
    a.label("inc_step")
    a.emit(cm0_flash.t_subs_ri(3, 3, 1))
    a.emit(cm0_flash.t_strb_reg(3, 0, 1))
    a.label("inc_clr")
    a.ldr_pc(0, "p_od")
    a.emit(cm0_flash.t_movs_imm(3, 0))
    a.emit(cm0_flash.t_strb_reg(3, 0, 1))
    a.emit(cm0_flash.t_bx_lr())

    # 7. od_eeprom_m(r0=pwr, r2=grp, r4=0x20000068) — preserves r2, r4, r5, r6
    a.label("eeprom_m")
    a.emit(cm0_flash.t_cmp_imm(0, max_pwr))
    a.branch("bls", "ee_ok")
    a.emit(cm0_flash.t_movs_imm(0, max_pwr))
    a.label("ee_ok")
    a.emit(cm0_flash.t_strb_reg(0, 4, 2))
    a.ldr_pc(1, "p_od")
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.emit(cm0_flash.t_strb_reg(0, 1, 2))
    a.emit(cm0_flash.t_bx_lr())

    # 8. od_rf(r0=base 0x20000068/0x2000006E, r2=val, r6=grp) — 支持 RF 0xFE -> 1.1/1，其余 M 功率清零 OD11[r6]
    a.label("rf")
    a.emit(cm0_flash.t_uxtb(1, 0))
    a.emit(cm0_flash.t_cmp_imm(1, 0x68))
    a.branch("beq", "rf_m")
    a.emit(cm0_flash.t_movs_imm(1, 0x50))
    a.branch("b", "rf_chk")
    a.label("rf_m")
    a.emit(cm0_flash.t_cmp_imm(6, 5))
    a.branch("bhi", "rf_m_lim")
    a.ldr_pc(1, "p_od")
    a.emit(cm0_flash.t_cmp_imm(2, 0xFE))
    a.branch("bne", "rf_m_clr")
    a.emit(cm0_flash.t_movs_imm(3, 0))
    a.emit(cm0_flash.t_strb_reg(3, 0, 6))
    a.emit(cm0_flash.t_movs_imm(3, 1))
    a.emit(cm0_flash.t_strb_reg(3, 1, 6))
    a.emit(cm0_flash.t_bx_lr())
    a.label("rf_m_clr")
    a.emit(cm0_flash.t_movs_imm(3, 0))
    a.emit(cm0_flash.t_strb_reg(3, 1, 6))
    a.label("rf_m_lim")
    a.emit(cm0_flash.t_movs_imm(1, max_pwr))
    a.label("rf_chk")
    a.emit(cm0_flash.t_strb_reg(2, 0, 6))
    a.emit(cm0_flash.t_cmp_reg(2, 1))
    a.branch("bls", "rf_ret")
    a.emit(cm0_flash.t_cmp_imm(2, 0xFF))
    a.branch("beq", "rf_ret")
    a.emit(cm0_flash.t_strb_reg(1, 0, 6))
    a.label("rf_ret")
    a.emit(cm0_flash.t_bx_lr())

    a.align4()
    a.label("p_41"); a.word(0x20000041)
    a.label("p_49"); a.word(0x20000049)
    a.label("p_4a"); a.word(0x2000004A)
    a.label("p_68"); a.word(0x20000068)
    a.label("p_od"); a.word(_OD11_BASE)
    a.label("p_5500"); a.word(5500)
    a.label("p_9500"); a.word(9500)
    od_blob = a.finish()
    assert len(od_blob) <= len(_OD11_CAVE_ORIG_512), len(od_blob)

    a_ps = cm0_flash.Asm(0x08006192)
    a_ps.emit(bytes.fromhex("00b5"))
    a_ps.bl(a.labels["pulse_scale"])
    a_ps.emit(bytes.fromhex("00bd"))
    ps_entry = a_ps.finish()
    assert len(ps_entry) == 8

    a_mc = cm0_flash.Asm(0x0800B02E)
    a_mc.emit(cm0_flash.t_mov(0, 1))
    a_mc.bl(a.labels["muldiv_clamp"])
    a_mc.emit(bytes.fromhex("10bd"))  # pop {r4, pc}
    mc_new = a_mc.finish()
    assert len(mc_new) == 8

    a_dp = cm0_flash.Asm(0x080050AA)
    a_dp.bl(a.labels["disp_pre"])
    a_dp.emit(cm0_flash.t_cmp_imm(0, 0))
    a_dp.branch("bne", 0x080050E6)
    dp_new = a_dp.finish()
    assert len(dp_new) == 8

    a_dec = cm0_flash.Asm(0x080045DE)
    a_dec.emit(cm0_flash.t_mov(0, 3))
    a_dec.bl(a.labels["dec"])
    a_dec.branch("b", 0x0800460E)
    while len(a_dec.code) < 12:
        a_dec.emit(cm0_flash.t_nop())
    dec_new = a_dec.finish()

    a_inc = cm0_flash.Asm(0x0800843C)
    a_inc.emit(cm0_flash.t_mov(1, 3))
    a_inc.bl(a.labels["inc"])
    a_inc.branch("b", 0x0800848A)
    while len(a_inc.code) < 12:
        a_inc.emit(cm0_flash.t_nop())
    inc_new = a_inc.finish()

    a_ee = cm0_flash.Asm(0x0800AB40)
    a_ee.bl(a.labels["eeprom_m"])
    while len(a_ee.code) < 8:
        a_ee.emit(cm0_flash.t_nop())
    ee_new = a_ee.finish()

    a_rf = cm0_flash.Asm(0x0800B2DA)
    a_rf.bl(a.labels["rf"])
    a_rf.branch("b", 0x0800B356)
    while len(a_rf.code) < 16:
        a_rf.emit(cm0_flash.t_nop())
    rf_new = a_rf.finish()

    patches: list[tuple[int, bytes, bytes, str]] = [
        (_OD11_CAVE_BASE, _OD11_CAVE_ORIG_512[: len(od_blob)], od_blob, "1.1/1 安全满放代码洞（1.625x 脉宽 / 9500µs 补偿钳位 / 1.1 状态机与显示）"),
        (0x08006190, bytes.fromhex("7047"), cm0_flash.t_b(0x08006190, 0x08006192), "1.1/1：Head 0 出口接入脉宽缩放"),
        (0x08006192, bytes.fromhex("022906d0032904d0"), ps_entry, "1.1/1：0x08006192 脉宽缩放入口"),
        (0x080061C6, bytes.fromhex("7047"), cm0_flash.t_b(0x080061C6, 0x08006192), "1.1/1：Head 1 出口接入脉宽缩放"),
        (0x080061D6, bytes.fromhex("7047"), cm0_flash.t_b(0x080061D6, 0x08006192), "1.1/1：Head 2 出口接入脉宽缩放"),
        (0x0800B02E, bytes.fromhex("0448814200d288b2"), mc_new, "1.1/1：muldiv 末级钳位（标准 5500µs，仅 1.1/1 放行至 9500µs）"),
        (0x08004B42, bytes.fromhex("fef7d5fa"), cm0_flash.t_bl(0x08004B42, a.labels["t01_div"]), "1.1/1：t0.1 脉宽同步缩放"),
        (0x080050AA, bytes.fromhex("1621032007f00dfd"), dp_new, "1.1/1：主屏数码管净显 1.1（不点亮 1/）"),
        (0x080045DE, bytes.fromhex("585c502814d2401c585411e0"), dec_new, "1.1/1：减键状态机（1.1 -> 1/1 -> 1/2+0.9 -> 1/max）"),
        (0x0800843C, bytes.fromhex("c15c002923d0491ec15420e0"), inc_new, "1.1/1：加键状态机（1/2+0.9 -> 1/1 -> 1.1）"),
        (0x0800AB40, bytes.fromhex("a054502800d9a654"), ee_new, "1.1/1：EEPROM 载入清零 OD11 并按上限钳位"),
        (0x0800B2DA, bytes.fromhex("502a82553ad9ff2a38d05021815535e0"), rf_new, f"1.1/1：RF 0xBC M 功率接受 0x{max_pwr:02X} 并清零 OD11"),
    ]
    if not has_power_tier:
        patches.append(
            (0x080061E2, bytes.fromhex("7047"), cm0_flash.t_b(0x080061E2, 0x08006192), "1.1/1：Head 3 出口接入脉宽缩放")
        )
    return patches


def _build_grp16_patches() -> tuple[tuple[int, bytes, bytes, str], ...]:
    """构建全 16 组 (A..F, 0..9, wire 0x0A..0x0F / 0x00..0x09, ALL=0x50) 与 9.1 版本号补丁。"""
    a = cm0_flash.Asm(_GRP16_CAVE_BASE)

    # 1. grp_cycle(r0=0x20000034): GR 按键循环 1..16 (A..F, 0..9)，并同步安全槽 [0x2000004A] in 1..5
    a.label("grp_cycle")
    a.ldr_pc(2, "p_ext")
    a.emit(cm0_flash.t_ldrb_imm(3, 2, 0))
    a.emit(cm0_flash.t_cmp_imm(3, 0))
    a.branch("beq", "cyc_fb")
    a.emit(cm0_flash.t_cmp_imm(3, 16))
    a.branch("bls", "cyc_inc")
    a.label("cyc_fb")
    a.emit(cm0_flash.t_ldrb_imm(3, 0, 0x16))
    a.label("cyc_inc")
    a.emit(cm0_flash.t_adds_ri(3, 3, 1))
    a.emit(cm0_flash.t_cmp_imm(3, 16))
    a.branch("bls", "cyc_ok")
    a.emit(cm0_flash.t_movs_imm(3, 1))
    a.label("cyc_ok")
    a.emit(cm0_flash.t_strb_imm(3, 2, 0))
    a.emit(cm0_flash.t_cmp_imm(3, 5))
    a.branch("bls", "cyc_slot")
    a.emit(cm0_flash.t_movs_imm(3, 1))
    a.label("cyc_slot")
    a.emit(cm0_flash.t_strb_imm(3, 0, 0x16))
    a.emit(cm0_flash.t_bx_lr())

    # 2. grp_disp_idx(r4=fallback slot): 返回 r0 = (ext_grp + 9) & 0x0F (A..F=0x0A..0x0F, 0..9=0x00..0x09)
    a.label("grp_disp")
    a.ldr_pc(0, "p_ext")
    a.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a.emit(cm0_flash.t_cmp_imm(0, 0))
    a.branch("beq", "dp_fb")
    a.emit(cm0_flash.t_cmp_imm(0, 16))
    a.branch("bls", "dp_map")
    a.label("dp_fb")
    a.emit(cm0_flash.t_mov(0, 4))
    a.label("dp_map")
    a.emit(cm0_flash.t_adds_imm8(0, 9))
    a.emit(cm0_flash.t_lsls_imm(0, 0, 28))
    a.emit(cm0_flash.t_lsrs_imm(0, 0, 28))
    a.emit(cm0_flash.t_bx_lr())

    # 3. grp_rf_wire(r6=fallback slot): 仅改 r3 = (ext_grp + 9) & 0x0F，严格保留 r0, r1, r2, r6
    a.label("grp_rf")
    a.ldr_pc(3, "p_ext")
    a.emit(cm0_flash.t_ldrb_imm(3, 3, 0))
    a.emit(cm0_flash.t_cmp_imm(3, 0))
    a.branch("beq", "rf_fb")
    a.emit(cm0_flash.t_cmp_imm(3, 16))
    a.branch("bls", "rf_map")
    a.label("rf_fb")
    a.emit(cm0_flash.t_mov(3, 6))
    a.label("rf_map")
    a.emit(cm0_flash.t_adds_imm8(3, 9))
    a.emit(cm0_flash.t_lsls_imm(3, 3, 28))
    a.emit(cm0_flash.t_lsrs_imm(3, 3, 28))
    a.emit(cm0_flash.t_bx_lr())

    # 4. grp_ee_load(r0=ee[0x2C], r1=0x2000004A, r2=&0x20000049, r3=0): 保留 r3..r6
    a.label("grp_ee_ld")
    a.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
    a.emit(cm0_flash.t_cmp_imm(2, 1))
    a.branch("beq", "ld_wl")
    a.emit(cm0_flash.t_strb_imm(3, 1, 0))
    a.ldr_pc(2, "p_ext")
    a.emit(cm0_flash.t_strb_imm(3, 2, 0))
    a.emit(cm0_flash.t_bx_lr())
    a.label("ld_wl")
    a.emit(cm0_flash.t_cmp_imm(0, 0))
    a.branch("beq", "ld_def")
    a.emit(cm0_flash.t_cmp_imm(0, 16))
    a.branch("bls", "ld_ok")
    a.label("ld_def")
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.label("ld_ok")
    a.ldr_pc(2, "p_ext")
    a.emit(cm0_flash.t_strb_imm(0, 2, 0))
    a.emit(cm0_flash.t_cmp_imm(0, 5))
    a.branch("bls", "ld_slot")
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.label("ld_slot")
    a.emit(cm0_flash.t_strb_imm(0, 1, 0))
    a.emit(cm0_flash.t_bx_lr())

    # 5. grp_ee_save(r0=old ee[0x2C]): 保留 r0/r2，输出 r1 = 待保存组号 (0 或 1..16)
    a.label("grp_ee_sv")
    a.emit(cm0_flash.t_push(1 << 2, lr=False))
    a.ldr_pc(2, "p_wl")
    a.emit(cm0_flash.t_ldrb_imm(1, 2, 0))
    a.emit(cm0_flash.t_cmp_imm(1, 0))
    a.branch("beq", "sv_ret")
    a.ldr_pc(2, "p_ext")
    a.emit(cm0_flash.t_ldrb_imm(1, 2, 0))
    a.emit(cm0_flash.t_cmp_imm(1, 0))
    a.branch("beq", "sv_fb")
    a.emit(cm0_flash.t_cmp_imm(1, 16))
    a.branch("bls", "sv_ret")
    a.label("sv_fb")
    a.ldr_pc(2, "p_4a")
    a.emit(cm0_flash.t_ldrb_imm(1, 2, 0))
    a.label("sv_ret")
    a.emit(cm0_flash.t_pop(1 << 2, pc=False))
    a.emit(cm0_flash.t_bx_lr())

    # 6. grp_wl_on(r1=0x20000034): 开启无线时恢复 _EXT_GRP_ADDR (1..16) 与安全槽 1..5
    a.label("grp_wl_on")
    a.ldr_pc(2, "p_ext")
    a.emit(cm0_flash.t_ldrb_imm(0, 2, 0))
    a.emit(cm0_flash.t_cmp_imm(0, 0))
    a.branch("beq", "wl_fb")
    a.emit(cm0_flash.t_cmp_imm(0, 16))
    a.branch("bls", "wl_ok")
    a.label("wl_fb")
    a.emit(cm0_flash.t_ldrb_imm(0, 1, 0x16))
    a.emit(cm0_flash.t_cmp_imm(0, 0))
    a.branch("beq", "wl_def")
    a.emit(cm0_flash.t_cmp_imm(0, 16))
    a.branch("bls", "wl_sv")
    a.label("wl_def")
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.label("wl_sv")
    a.emit(cm0_flash.t_strb_imm(0, 2, 0))
    a.label("wl_ok")
    a.emit(cm0_flash.t_cmp_imm(0, 5))
    a.branch("bls", "wl_slot")
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.label("wl_slot")
    a.emit(cm0_flash.t_strb_imm(0, 1, 0x16))
    a.emit(cm0_flash.t_bx_lr())

    # 7. grp_reset(r4=0): 恢复出厂清零 [0x2000004A] 与 _EXT_GRP_ADDR，置 r1=r4
    a.label("grp_reset")
    a.ldr_pc(0, "p_4a")
    a.emit(cm0_flash.t_strb_imm(4, 0, 0))
    a.ldr_pc(0, "p_ext")
    a.emit(cm0_flash.t_strb_imm(4, 0, 0))
    a.emit(cm0_flash.t_mov(1, 4))
    a.emit(cm0_flash.t_bx_lr())

    a.align4()
    a.label("p_ext"); a.word(_EXT_GRP_ADDR)
    a.label("p_wl");  a.word(0x20000049)
    a.label("p_4a");  a.word(0x2000004A)
    cave_blob = a.finish()
    assert len(cave_blob) <= len(_GRP16_CAVE_ORIG_256), len(cave_blob)

    # Call-site patches
    a_cyc = cm0_flash.Asm(0x080062EC)
    a_cyc.emit(cm0_flash.t_push(0x03, lr=True))        # push {r0, r1, lr}
    a_cyc.bl(a.labels["grp_cycle"])
    a_cyc.emit(cm0_flash.t_pop(0x03, pc=False))        # pop {r0, r1}
    a_cyc.emit(cm0_flash.t_strb_imm(1, 0, 0x0F))       # strb r1, [r0, #0xf]
    a_cyc.emit(cm0_flash.t_pop(0, pc=True))            # pop {pc}
    while len(a_cyc.code) < 16:
        a_cyc.emit(cm0_flash.t_nop())

    nttl_blob = native_ttl_rx.build_cm0_nttl_gr16_single(
        _NTTL_CAVE_VA, a.labels["grp_rf"], _NTTL_STATE_RAM, 0x20000052
    )
    assert len(nttl_blob) <= 112, len(nttl_blob)
    nttl_orig = _OD11_CAVE_ORIG_512[
        _NTTL_CAVE_VA - _OD11_CAVE_BASE : _NTTL_CAVE_VA - _OD11_CAVE_BASE + len(nttl_blob)
    ]
    rf_nttl_hook = native_ttl_rx.build_cm0_rx_hook12(0x0800B048, _NTTL_CAVE_VA)

    a_ld = cm0_flash.Asm(0x0800ACAE)
    a_ld.bl(a.labels["grp_ee_ld"])
    a_ld.branch("b", 0x0800ACB8)
    while len(a_ld.code) < 10:
        a_ld.emit(cm0_flash.t_nop())

    a_wl = cm0_flash.Asm(0x0800C1D0)
    a_wl.bl(a.labels["grp_wl_on"])
    while len(a_wl.code) < 10:
        a_wl.emit(cm0_flash.t_nop())

    a_rst = cm0_flash.Asm(0x08004948)
    a_rst.bl(a.labels["grp_reset"])
    a_rst.emit(cm0_flash.t_nop())

    return (
        (_GRP16_CAVE_BASE, _GRP16_CAVE_ORIG_256[: len(cave_blob)], cave_blob, "16 组 (A..F, 0..9) 代码洞（按键循环/显示/RF 0xA9/EEPROM/无线开关/复位）"),
        (0x080062EC, bytes.fromhex("827d521cd2b28275052a01d901228275"), a_cyc.finish(), "16 组：GR 键循环 A..F, 0..9（保持槽位 [0x2000004A]∈1..5）"),
        (0x08004CAC, bytes.fromhex("0934e0b2"), cm0_flash.t_bl(0x08004CAC, a.labels["grp_disp"]), "16 组：组号段码渲染映射 (ext+9)&0xF -> 0x0800CD48[0..15]"),
        (0x0800B048, bytes.fromhex("50281e7803d0334609339842"), rf_nttl_hook, "2.4G RX 0xA9 统一 16 组 + 多品牌 Native TTL (0xE0..0xE5) 入口钩子"),
        (_NTTL_CAVE_VA, nttl_orig, nttl_blob, f"多品牌 Native TTL RX 引擎 @0x{_NTTL_CAVE_VA:08X} ({len(nttl_blob)}/112 B)"),
        (0x0800ACAE, bytes.fromhex("08701278012a09d00b70"), a_ld.finish(), "16 组：EEPROM 0x2C 载入接受 1..16"),
        (0x0800B7F4, bytes.fromhex("14490978"), cm0_flash.t_bl(0x0800B7F4, a.labels["grp_ee_sv"]), "16 组：EEPROM 0x2C 掉电保存真组号 1..16"),
        (0x0800C1D0, bytes.fromhex("887d002801d101208875"), a_wl.finish(), "16 组：开启无线时恢复真组号 1..16"),
        (0x08004948, bytes.fromhex("0f4821460470"), a_rst.finish(), "16 组：恢复出厂清零真组号"),
        (0x080091C0, bytes.fromhex("0120"), bytes.fromhex("0920"), "版本号品牌化：U1.6 -> U9.1（十位 '9'）"),
        (0x080091C8, bytes.fromhex("0620"), bytes.fromhex("0120"), "版本号品牌化：U1.6 -> U9.1（小数位 '1'）"),
    )


def _build_f8_ar_ui_patches(data: bytes) -> list[tuple[int, bytes, bytes, str]]:
    """C.Fn F8 3 态菜单扩容 (0=OFF, 1=On, 2=Ar) 与 7 段 'r' 字形。"""
    cave_addr = 0x0800D554  # 位于已失活色温表内（GRP16 洞 0x0800D480+208=0x0800D550 之后，0x0800D580 Aux 洞之前）
    a = cm0_flash.Asm(cave_addr)
    a.label("f8_ar_disp")
    a.emit(cm0_flash.t_push(1 << 4, lr=True))
    a.emit(cm0_flash.t_mov(4, 0))
    a.emit(cm0_flash.t_movs_imm(1, 3))
    a.emit(cm0_flash.t_movs_imm(0, 0))           # '0' (On)
    a.emit(cm0_flash.t_cmp_imm(4, 2))
    a.branch("bne", "d1")
    a.emit(cm0_flash.t_movs_imm(0, 0x0A))        # 'A' (Ar)
    a.label("d1")
    a.bl(0x08008DC0)
    a.emit(cm0_flash.t_movs_imm(1, 5))
    a.emit(cm0_flash.t_movs_imm(0, 0x1A))        # 'n' (On)
    a.emit(cm0_flash.t_cmp_imm(4, 2))
    a.branch("bne", "d2")
    a.emit(cm0_flash.t_movs_imm(0, 0x1F))        # 'r' (Ar)
    a.label("d2")
    a.bl(0x08008E2C)
    a.emit(cm0_flash.t_pop(1 << 4, pc=True))
    blob = a.finish()
    assert len(blob) <= (0x0800D580 - cave_addr), len(blob)

    a_h = cm0_flash.Asm(0x080042A6)
    a_h.bl(cave_addr)
    a_h.emit(cm0_flash.t_pop(0xF8, pc=True))     # pop {r3..r7, pc}
    while len(a_h.code) < 14:
        a_h.emit(cm0_flash.t_nop())

    def _orig(addr: int, n: int) -> bytes:
        return data[addr - 0x08003000 : addr - 0x08003000 + n] if data else b"\x00" * n

    return [
        (0x0800CEA1, bytes.fromhex("01"), bytes.fromhex("02"), "抗重放 UI：C.Fn F8 上限 1 -> 2 (0=OFF, 1=On, 2=Ar；同时支持 INC/DEC/EEPROM)"),
        (0x0800CD47, bytes.fromhex("e9"), bytes.fromhex("60"), "抗重放 UI：7 段字库闲置槽 0x1F -> 'r' (e+g 段 0x60)"),
        (cave_addr, _orig(cave_addr, len(blob)), blob, f"抗重放 UI：F8 3 态显示钩子 ({len(blob)} B，On / Ar)"),
        (0x080042A6, bytes.fromhex("0321002004f089fd05211a201be7"), a_h.finish(), "抗重放 UI：F8 显示挂钩 On/Ar 分支"),
    ]


def _build_options(data: bytes, opts: dict) -> list[tuple[int, bytes, bytes, str]]:
    patches: list[tuple[int, bytes, bytes, str]] = []
    if opts.get("anti_replay"):
        patches.extend(_build_f8_ar_ui_patches(data))
    is_1024 = bool(opts.get("unlock_1024"))
    is_512 = (not is_1024) and bool(opts.get("unlock_512"))
    is_od11 = bool(opts.get("overdrive_11"))
    if is_1024:
        patches.extend(_build_power_patches(is_1024=True, is_od11=is_od11))
    elif is_512:
        patches.extend(_build_power_patches(is_1024=False, is_od11=is_od11))

    if is_od11:
        max_pwr = 0x64 if is_1024 else (0x5A if is_512 else 0x50)
        patches.extend(_build_od11_patches(max_pwr, has_power_tier=(is_1024 or is_512)))

    if opts.get("ui_redesign"):
        ui_blob, ui_entry = _build_ui_cave()
        a_hook = cm0_flash.Asm(0x08009308)
        a_hook.bl(ui_entry)
        while len(a_hook.code) < 8:
            a_hook.emit(cm0_flash.t_nop())
        patches.extend([
            (_UI_CAVE_BASE, _UI_CAVE_ORIG_64[: len(ui_blob)], ui_blob, "UI 重构代码洞（读取 F8 标志控制主屏 COLOR 锁定徽章）"),
            (0x08009308, bytes.fromhex("0a21032003f0defb"), a_hook.finish(), "UI 重构：主屏刷新挂钩 COLOR(com=1,seg=0x1C) 实时指示 KEY"),
        ])
    return patches


def _verify_readers_and_silent_clear(patched: bytes, orig_data: bytes | None) -> list[tuple[bool, str]]:
    """Unicorn 实测 F8 读者屏蔽与静默清零阻断。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2  # type: ignore

    results: list[tuple[bool, str]] = []

    # 1. M 脉宽查表 0x08006154：F8=1 时不切稳定色温表（1/256 菲涅尔仍为 65µs，原厂切至 106µs）
    ram = {0x2000004A: b"\x00", 0x20000068: b"\x50", 0x2000000A: b"\x00", 0x20000041: b"\x01", 0x2000034B: b"\x01"}
    mu_p = cm0_flash.run_uc_call(patched, 0x08006154, ram_init=ram)
    pw_p = mu_p.reg_read(UC_ARM_REG_R0) & 0xFFFF
    ok_r = (pw_p == 65)
    if orig_data is not None:
        mu_o = cm0_flash.run_uc_call(orig_data, 0x08006154, ram_init=ram)
        pw_o = mu_o.reg_read(UC_ARM_REG_R0) & 0xFFFF
        ok_r = ok_r and (pw_o == 106)
        results.append((ok_r, f"Unicorn F8 色温读者屏蔽 0x08006178：F8=1 补丁 1/256={pw_p}µs（原厂切色温={pw_o}µs）"))
    else:
        results.append((ok_r, f"Unicorn F8 色温读者屏蔽 0x08006178：F8=1 补丁 1/256={pw_p}µs"))

    # 2. 静默清零阻断 0x0800BC68..0x0800BC6C
    mu_sp = cm0_flash.run_uc_call(
        patched, 0x0800BC68, regs={UC_ARM_REG_R2: 0}, ram_init={0x2000034B: b"\x01"}, stop_addr=0x0800BC6C
    )
    flag_p = mu_sp.mem_read(0x2000034B, 1)[0]
    ok_s = (flag_p == 1)
    if orig_data is not None:
        mu_so = cm0_flash.run_uc_call(
            orig_data, 0x0800BC68, regs={UC_ARM_REG_R2: 0}, ram_init={0x2000034B: b"\x01"}, stop_addr=0x0800BC6C
        )
        flag_o = mu_so.mem_read(0x2000034B, 1)[0]
        ok_s = ok_s and (flag_o == 0)
        results.append((ok_s, f"Unicorn 静默清零阻断 0x0800BC6A：补丁 settings[7]={flag_p}（原厂被清为 {flag_o}）"))
    else:
        results.append((ok_s, f"Unicorn 静默清零阻断 0x0800BC6A：补丁 settings[7]={flag_p}"))

    return results


def _verify_power_tier(patched: bytes, orig_data: bytes | None, is_1024: bool) -> list[tuple[bool, str]]:
    """Unicorn 验证 AD200 Pro VerA 1/1024 或 1/512：4 灯头脉宽、Multi 无漂移、HSS/热累计防越界、显示与 RF。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R2, UC_ARM_REG_R6  # type: ignore

    results: list[tuple[bool, str]] = []
    max_pwr = 0x64 if is_1024 else 0x5A
    tag = "1/1024" if is_1024 else "1/512"

    # 1. 4 灯头 M 脉宽验证（TTL[h][0]=1/1024, TTL[h][10]=1/512, TTL[h][20]=1/256, TTL[h][100]=1/1）
    head_cases = [
        ("Head0-Fresnel", 0, 0, {**({0x64: 42} if is_1024 else {}), 0x5A: 52, 0x50: 65, 0x00: 5300}),
        ("Head1-BareBulb", 2, 0, {**({0x64: 50} if is_1024 else {}), 0x5A: 61, 0x50: 74, 0x00: 5000}),
        ("Head2-H200R", 4, 0, {**({0x64: 143} if is_1024 else {}), 0x5A: 143, 0x50: 143, 0x00: 5600}),
        ("Head3-Ext", 4, 6, {**({0x64: 122} if is_1024 else {}), 0x5A: 122, 0x50: 122, 0x00: 5600}),
    ]
    ok_pw = True
    err_pw = ""
    for hname, h_a, h_c, expected in head_cases:
        for pwr, want_us in expected.items():
            mu = cm0_flash.run_uc_call(
                patched,
                0x08006154,
                ram_init={
                    0x2000004A: b"\x00",
                    0x20000068: bytes([pwr]),
                    0x2000000A: bytes([h_a]),
                    0x2000000C: bytes([h_c]),
                    0x20000041: b"\x01",
                },
            )
            got_us = mu.reg_read(UC_ARM_REG_R0) & 0xFFFF
            if got_us != want_us:
                ok_pw = False
                err_pw = f"{hname} pwr=0x{pwr:02X}: got {got_us}µs != want {want_us}µs"
                break
        if not ok_pw:
            break
    results.append((
        ok_pw,
        f"Unicorn {tag} 4 灯头 M 脉宽精准匹配原厂 TTL 标定（"
        + ("42/50/143/122µs @ 1/1024，" if is_1024 else "")
        + "52/61/143/122µs @ 1/512，1/256 与 1/1 零漂移）"
        if ok_pw else f"{tag} 4 灯头 M 脉宽失败：{err_pw}",
    ))

    # 2. M-HSS 钳位防护（<=0x64 均钳位输出 M_HSS[h][0]，零下溢）
    ok_hss = True
    err_hss = ""
    for h_a, want_pair in ((0, (16, 40)), (2, (16, 40)), (4, (45, 40))):
        for pwr in (0x50, 0x55, 0x5A, 0x64):
            mu = cm0_flash.run_uc_call(
                patched,
                0x080060E0,
                ram_init={0x2000004A: b"\x00", 0x20000068: bytes([pwr]), 0x2000000A: bytes([h_a])},
            )
            a_val = struct.unpack("<H", mu.mem_read(0x200000AA, 2))[0]
            b_val = struct.unpack("<H", mu.mem_read(0x2000009A, 2))[0]
            if (a_val, b_val) != want_pair:
                ok_hss = False
                err_hss = f"head={h_a} pwr=0x{pwr:02X}: got {(a_val, b_val)} != {want_pair}"
                break
    results.append((
        ok_hss,
        f"Unicorn {tag} M-HSS 越界防护：0x50..0x64 全灯头稳态钳位至原厂最低 HSS 参数（(16,40)/(45,40)）"
        if ok_hss else f"{tag} M-HSS 防护失败：{err_hss}",
    ))

    # 3. 热累计防越界（执行 0x08008090 到 0x080080B4 止，确认 r0 == 0）
    mu_th = cm0_flash.run_uc_call(
        patched,
        0x08008090,
        ram_init={0x20000041: b"\x01", 0x2000004A: b"\x00", 0x20000068: bytes([max_pwr])},
        stop_addr=0x080080B4,
    )
    th_p = mu_th.reg_read(UC_ARM_REG_R0) & 0xFF
    ok_th = (th_p == 0)
    if orig_data is not None:
        mu_tho = cm0_flash.run_uc_call(
            orig_data,
            0x08008090,
            ram_init={0x20000041: b"\x01", 0x2000004A: b"\x00", 0x20000068: bytes([max_pwr])},
            stop_addr=0x080080B4,
        )
        th_o = mu_tho.reg_read(UC_ARM_REG_R0) & 0xFF
        ok_th = ok_th and (th_o != 0)
        results.append((ok_th, f"Unicorn {tag} 热累计防越界：power=0x{max_pwr:02X} 查得={th_p}（未防护原厂越界读={th_o}）"))
    else:
        results.append((ok_th, f"Unicorn {tag} 热累计防越界：power=0x{max_pwr:02X} 查得={th_p}"))

    # 4. 屏幕显示 0x0800508C（1/1024 -> 0,2,4 配合 "1/" 段；1/512 -> 5,1,2；1/256 -> 2,5,6）
    ok_disp = True
    disp_trace = {}
    disp_cases = ((0x64, [0, 2, 4]), (0x5A, [5, 1, 2]), (0x50, [2, 5, 6]), (0x28, [1, 6]), (0x00, [1]))
    if not is_1024:
        disp_cases = ((0x5A, [5, 1, 2]), (0x50, [2, 5, 6]), (0x28, [1, 6]), (0x00, [1]))
    for pwr, want_digits in disp_cases:
        digits: list[int] = []

        def _rec(uc):
            digits.append(uc.reg_read(UC_ARM_REG_R0) & 0xFF)

        cm0_flash.run_uc_call(
            patched,
            0x0800508C,
            ram_init={
                0x20000049: b"\x01",
                0x2000004A: b"\x00",
                0x20000068: bytes([pwr]),
                0x20000108: b"\x00",
            },
            stubs={
                0x0800CACC: lambda uc: None,
                0x08008F70: _rec,
                0x08008FDC: _rec,
                0x08009048: _rec,
                0x08008D50: lambda uc: None,
            },
        )
        disp_trace[hex(pwr)] = digits
        if digits != want_digits:
            ok_disp = False
    results.append((
        ok_disp,
        f"Unicorn {tag} 屏幕显示 0x0800508C 验证通过 ({disp_trace})"
        if ok_disp else f"{tag} 屏幕显示失败：{disp_trace}",
    ))

    # 5. RF 限幅验证：M(0x20000068) 接受 max_pwr，Multi(0x2000006E) 仍钳位 0x50
    mu_rfm = cm0_flash.run_uc_call(
        patched, 0x0800B2D4, regs={UC_ARM_REG_R2: max_pwr, UC_ARM_REG_R6: 0}, stop_addr=0x0800B356
    )
    mu_rfu = cm0_flash.run_uc_call(
        patched, 0x0800B2D8, regs={UC_ARM_REG_R2: max_pwr, UC_ARM_REG_R6: 0}, stop_addr=0x0800B356
    )
    m_v = mu_rfm.mem_read(0x20000068, 1)[0]
    u_v = mu_rfu.mem_read(0x2000006E, 1)[0]
    ok_rf = (m_v == max_pwr and u_v == 0x50)
    results.append((
        ok_rf,
        f"Unicorn {tag} RF 限幅：M 接收 0x{max_pwr:02X}→0x{m_v:02X}，Multi 仍钳位→0x{u_v:02X}",
    ))

    return results


def _verify_ui_redesign(patched: bytes) -> list[tuple[bool, str]]:
    """Unicorn 验证 AD200 Pro 段码主屏 0x08009308 KEY 状态徽章：F8=1 点亮 (1,0x1C)，F8=0 不点亮。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1  # type: ignore

    results: list[tuple[bool, str]] = []
    segs_on: list[tuple[int, int]] = []
    segs_off: list[tuple[int, int]] = []

    def _mk_cap(out: list[tuple[int, int]]):
        def _cap(uc):
            out.append((uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF))
        return _cap

    cm0_flash.run_uc_call(
        patched,
        0x08009308,
        ram_init={0x2000034B: b"\x01"},
        stubs={0x0800CACC: _mk_cap(segs_on)},
        stop_addr=0x08009310,
    )
    cm0_flash.run_uc_call(
        patched,
        0x08009308,
        ram_init={0x2000034B: b"\x00"},
        stubs={0x0800CACC: _mk_cap(segs_off)},
        stop_addr=0x08009310,
    )
    ok_ui = ((3, 0x0A) in segs_on and (1, 0x1C) in segs_on and (3, 0x0A) in segs_off and (1, 0x1C) not in segs_off)
    results.append((
        ok_ui,
        f"Unicorn UI 重构 0x08009308：KEY ON={segs_on}，KEY OFF={segs_off}（独立开关无互扰）",
    ))
    return results


def _verify_od11(patched: bytes, max_pwr: int) -> list[tuple[bool, str]]:
    """Unicorn 验证 AD200 Pro VerA 1.1/1 独立额外档：往返步进、4 灯头 1.625x、muldiv、t0.1、LCD、RF/EEPROM。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R6  # type: ignore

    results: list[tuple[bool, str]] = []

    def _step(fn_addr: int, pwr: int, od: int, grp: int = 0) -> tuple[int, int]:
        mu = cm0_flash.run_uc_call(
            patched,
            fn_addr,
            ram_init={
                0x20000034 + 0x12: b"\x00",
                0x20000034 + 0x0D: b"\x01",
                0x20000034 + 0x0F: b"\x00",
                0x2000004A: bytes([grp]),
                0x20000068 + grp: bytes([pwr]),
                _OD11_BASE + grp: bytes([od]),
            },
            stubs={0x08003960: lambda uc: None, 0x0800BA38: lambda uc: None, 0x0800B6E0: lambda uc: None},
        )
        return mu.mem_read(0x20000068 + grp, 1)[0], mu.mem_read(_OD11_BASE + grp, 1)[0]

    # 1. 严格往返步进：1/2+0.9 -> 1/1 -> 1.1 -> 1.1 -> 1/1 -> 1/2+0.9 + 下限钳位
    s0 = (1, 0)
    s1 = _step(0x08008390, *s0, grp=2)  # 1/2+0.9 -> 1/1 (must not skip!)
    s2 = _step(0x08008390, *s1, grp=2)  # 1/1 -> 1.1
    s3 = _step(0x08008390, *s2, grp=2)  # clamp at 1.1
    s4 = _step(0x08004530, *s3, grp=2)  # 1.1 -> 1/1
    s5 = _step(0x08004530, *s4, grp=2)  # 1/1 -> 1/2+0.9
    s_bot = _step(0x08004530, max_pwr, 0, grp=2)
    ok_seq = (
        s1 == (0, 0) and s2 == (0, 1) and s3 == (0, 1)
        and s4 == (0, 0) and s5 == (1, 0) and s_bot == (max_pwr, 0)
    )
    results.append((
        ok_seq,
        f"Unicorn 1.1/1 往返步进验证 (1/2+0.9->{s1}->{s2}->{s3}->{s4}->{s5}, bottom={s_bot})"
        if ok_seq else f"1.1/1 步进异常：{s1}, {s2}, {s3}, {s4}, {s5}, bot={s_bot}",
    ))

    # 2. 4 灯头 M 脉宽：OD=0 保持原厂 1/1，OD=1 放大 1.625x，HSS=1 保持 1/1
    pw_cases = [
        (0, 0, 5300, 8612),
        (2, 0, 5000, 8125),
        (4, 0, 5600, 9100),
        (4, 6, 5600, 9100),
    ]
    ok_pw = True
    pw_detail = []
    for h_a, h_c, w0, w1 in pw_cases:
        g0 = cm0_flash.run_uc_call(
            patched, 0x08006154,
            ram_init={0x2000004A: b"\x00", 0x20000068: b"\x00", 0x2000000A: bytes([h_a]), 0x2000000C: bytes([h_c]), 0x20000041: b"\x01", _OD11_BASE: b"\x00"},
        ).reg_read(UC_ARM_REG_R0) & 0xFFFF
        g1 = cm0_flash.run_uc_call(
            patched, 0x08006154,
            ram_init={0x2000004A: b"\x00", 0x20000068: b"\x00", 0x2000000A: bytes([h_a]), 0x2000000C: bytes([h_c]), 0x20000041: b"\x01", _OD11_BASE: b"\x01"},
        ).reg_read(UC_ARM_REG_R0) & 0xFFFF
        pw_detail.append((g0, g1))
        if g0 != w0 or g1 != w1:
            ok_pw = False
    g_hss = cm0_flash.run_uc_call(
        patched, 0x08006154,
        ram_init={0x2000004A: b"\x00", 0x20000068: b"\x00", 0x2000000A: b"\x00", 0x20000041: b"\x11", _OD11_BASE: b"\x01"},
    ).reg_read(UC_ARM_REG_R0) & 0xFFFF
    ok_pw = ok_pw and (g_hss == 5300)
    results.append((
        ok_pw,
        f"Unicorn 1.1/1 4灯头脉宽 (1/1->1.1={pw_detail}, HSS={g_hss}µs)"
        if ok_pw else f"1.1/1 脉宽异常：{pw_detail}, HSS={g_hss}",
    ))

    # 3. muldiv 0x0800B008 末级钳位（1/1 保持 5500µs，1.1/1 允许到 9500µs）
    m_11 = cm0_flash.run_uc_call(
        patched, 0x0800B008,
        regs={UC_ARM_REG_R0: 5600, UC_ARM_REG_R1: 400, UC_ARM_REG_R2: 500},
        ram_init={0x20000041: b"\x01", 0x2000004A: b"\x00", 0x20000068: b"\x00", _OD11_BASE: b"\x00"},
    ).reg_read(UC_ARM_REG_R0) & 0xFFFF
    m_od_pass = cm0_flash.run_uc_call(
        patched, 0x0800B008,
        regs={UC_ARM_REG_R0: 9100, UC_ARM_REG_R1: 490, UC_ARM_REG_R2: 500},
        ram_init={0x20000041: b"\x01", 0x2000004A: b"\x00", 0x20000068: b"\x00", _OD11_BASE: b"\x01"},
    ).reg_read(UC_ARM_REG_R0) & 0xFFFF
    m_od_cap = cm0_flash.run_uc_call(
        patched, 0x0800B008,
        regs={UC_ARM_REG_R0: 9100, UC_ARM_REG_R1: 400, UC_ARM_REG_R2: 500},
        ram_init={0x20000041: b"\x01", 0x2000004A: b"\x00", 0x20000068: b"\x00", _OD11_BASE: b"\x01"},
    ).reg_read(UC_ARM_REG_R0) & 0xFFFF
    ok_md = (m_11 == 5500 and m_od_pass == 9475 and m_od_cap == 9500)
    results.append((
        ok_md,
        f"Unicorn 1.1/1 muldiv 钳位：1/1={m_11}µs，1.1/1 补偿={m_od_pass}µs，末级上限={m_od_cap}µs",
    ))

    # 4. t0.1 0x08004AF4 在 1.1/1 传入缩放脉宽 (8612µs)
    t01_r1: list[int] = []

    def _div_stub(uc):
        r0 = uc.reg_read(UC_ARM_REG_R0)
        r1 = uc.reg_read(UC_ARM_REG_R1)
        t01_r1.append(r1)
        uc.reg_write(UC_ARM_REG_R0, (r0 // r1) if r1 else 0)

    cm0_flash.run_uc_call(
        patched, 0x08004AF4,
        regs={UC_ARM_REG_R0: 0},
        ram_init={0x2000000A: b"\x00", 0x2000000C: b"\x00", 0x20000041: b"\x01", 0x20000049: b"\x01", 0x2000004A: b"\x00", 0x20000068: b"\x00", _OD11_BASE: b"\x01", 0x20000108: b"\x00", 0x20000349: b"\x01"},
        stubs={0x08008C78: lambda uc: None, 0x08008DC0: lambda uc: None, 0x08008E2C: lambda uc: None, 0x080030F0: _div_stub},
    )
    ok_t01 = bool(t01_r1 and t01_r1[0] == 8612)
    results.append((ok_t01, f"Unicorn 1.1/1 t0.1 首除脉宽={t01_r1[:1]} (期望 [8612])"))

    # 5. 数码管显示：1/1 显示 "1/" + [1]，1.1 不点亮 "1/"、点亮小数点 (0,0x16)、数字 [0x10, 1, 1]
    def _cap_disp(pwr: int, od: int) -> tuple[list[tuple[int, int]], list[int]]:
        segs: list[tuple[int, int]] = []
        digs: list[int] = []
        cm0_flash.run_uc_call(
            patched, 0x0800508C,
            ram_init={0x20000049: b"\x01", 0x2000004A: b"\x00", 0x20000068: bytes([pwr]), _OD11_BASE: bytes([od]), 0x20000108: b"\x00"},
            stubs={
                0x0800CACC: lambda uc: segs.append((uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF)),
                0x08008F70: lambda uc: digs.append(uc.reg_read(UC_ARM_REG_R0) & 0xFF),
                0x08008FDC: lambda uc: digs.append(uc.reg_read(UC_ARM_REG_R0) & 0xFF),
                0x08009048: lambda uc: digs.append(uc.reg_read(UC_ARM_REG_R0) & 0xFF),
                0x08008D50: lambda uc: None,
            },
        )
        return segs, digs

    segs_11, digs_11 = _cap_disp(0, 0)
    segs_od, digs_od = _cap_disp(0, 1)
    ok_dp = (
        (3, 0x16) in segs_11 and digs_11 == [1]
        and (3, 0x16) not in segs_od and (0, 0x16) in segs_od and digs_od == [0x10, 1, 1]
    )
    results.append((
        ok_dp,
        f"Unicorn 1.1/1 数码管显示：1/1={digs_11}+{segs_11}，1.1={digs_od}+{segs_od}",
    ))

    # 6. RF 0xFE (1.1/1) 接收 + 正常 RF 清零 + EEPROM 载入清零 OD11（含无线 RX 组 F/9 全链路 IGBT 脉宽与段码实测）
    mu_rf_fe = cm0_flash.run_uc_call(
        patched, 0x0800B2D4,
        regs={UC_ARM_REG_R2: 0xFE, UC_ARM_REG_R6: 1},
        ram_init={0x20000068 + 1: b"\x32", _OD11_BASE + 1: b"\x00"},
        stop_addr=0x0800B356,
    )
    fe_m = mu_rf_fe.mem_read(0x20000068 + 1, 1)[0]
    fe_od = mu_rf_fe.mem_read(_OD11_BASE + 1, 1)[0]
    # Verify real Slave RX IGBT pulse output for group F (ext=6, slot=1) after RF 0xFE
    mu_fe_pw = cm0_flash.run_uc_call(
        patched, 0x08006154,
        ram_init={
            0x20000049: b"\x01",
            0x2000004A: b"\x01",
            _EXT_GRP_ADDR: b"\x06",
            0x20000068 + 1: bytes([fe_m]),
            _OD11_BASE + 1: bytes([fe_od]),
            0x2000000A: b"\x00",
            0x2000000C: b"\x00",
            0x20000041: b"\x01",
        },
    )
    fe_pw = mu_fe_pw.reg_read(UC_ARM_REG_R0) & 0xFFFF

    mu_rf = cm0_flash.run_uc_call(
        patched, 0x0800B2D4,
        regs={UC_ARM_REG_R2: max_pwr, UC_ARM_REG_R6: 1},
        ram_init={_OD11_BASE + 1: b"\x01"},
        stop_addr=0x0800B356,
    )
    rf_m = mu_rf.mem_read(0x20000068 + 1, 1)[0]
    rf_od = mu_rf.mem_read(_OD11_BASE + 1, 1)[0]
    from unicorn.arm_const import UC_ARM_REG_R4  # type: ignore
    mu_ee = cm0_flash.run_uc_call(
        patched, 0x0800AB40,
        regs={UC_ARM_REG_R0: max_pwr + 1, UC_ARM_REG_R2: 0, UC_ARM_REG_R4: 0x20000068},
        ram_init={0x20000068: b"\x00", _OD11_BASE: b"\x01"},
        stop_addr=0x0800AB48,
    )
    ee_m = mu_ee.mem_read(0x20000068, 1)[0]
    ee_od = mu_ee.mem_read(_OD11_BASE, 1)[0]
    ok_clr = (
        fe_m == 0 and fe_od == 1 and fe_pw == 8612
        and rf_m == max_pwr and rf_od == 0 and ee_m == max_pwr and ee_od == 0
    )
    results.append((
        ok_clr,
        f"Unicorn 1.1/1 RF 0xFE 与清零：RF_FE=(pwr={fe_m},od={fe_od},IGBT={fe_pw}µs)，RF_norm=({hex(rf_m)},od={rf_od})，EEPROM=({hex(ee_m)},od={ee_od})",
    ))
    return results


def _verify_ver_and_grp16(patched: bytes, orig_data: bytes | None) -> list[tuple[bool, str]]:
    """Unicorn 实测版本段码 U9.1、F1..F7 完整性、全 16 组 (A..F, 0..9) 按键循环/段码渲染/RF 0xA9/EEPROM。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4  # type: ignore

    results: list[tuple[bool, str]] = []

    # 1. 真实段码缓冲 0x200002E4 验证版本显示 U9.1（不打桩 0x0800CACC / 0x08008E2C / 0x08008E98）
    mu_vp = cm0_flash.run_uc_call(patched, 0x080091A6, stop_addr=0x080091D2)
    seg_vp = bytes(mu_vp.mem_read(0x200002E4, 32))
    # 对比原厂 U1.6：pos 5 的 '9' vs '1' 和 pos 7 的 '1' vs '6' 必须明显不同且非零
    ok_ver = (any(seg_vp) and patched[0x080091C0 - cm0_flash.BASE : 0x080091C2 - cm0_flash.BASE] == b"\x09\x20"
              and patched[0x080091C8 - cm0_flash.BASE : 0x080091CA - cm0_flash.BASE] == b"\x01\x20")
    if orig_data is not None:
        mu_vo = cm0_flash.run_uc_call(orig_data, 0x080091A6, stop_addr=0x080091D2)
        seg_vo = bytes(mu_vo.mem_read(0x200002E4, 32))
        ok_ver = ok_ver and (seg_vp != seg_vo)
    results.append((
        ok_ver,
        f"Unicorn 版本段码渲染 U9.1：实测 HT1621B seg_buf[0..15]={seg_vp[:16].hex()}",
    ))

    # 2. C.Fn F1..F7 (含 F7 Wireless ID 0..99) 完整保留验证（F8=1 或 2 抗重放 3 态）
    cfn_tbl = list(patched[0x0800CE9A - cm0_flash.BASE : 0x0800CE9A - cm0_flash.BASE + 8])
    ok_cfn = (cfn_tbl[:7] == [1, 2, 3, 150, 2, 1, 99] and cfn_tbl[7] in (1, 2))
    results.append((ok_cfn, f"C.Fn F1..F8 上限表完整（F7 ID=0..99 完好）：{cfn_tbl}"))

    # 3. 16 组按键循环 (0x080062E6)：从 A(1) 连续按 16 次应遍历 1..16 再回 1，且槽位 [0x2000004A] 始终∈1..5
    ext_seq: list[int] = []
    slot_seq: list[int] = []
    cur_ext, cur_slot = 1, 1
    for _ in range(16):
        mu = cm0_flash.run_uc_call(
            patched, 0x080062E6,
            regs={UC_ARM_REG_R0: 0x20000034, UC_ARM_REG_R1: 1},
            ram_init={0x20000049: b"\x01", 0x2000004A: bytes([cur_slot]), _EXT_GRP_ADDR: bytes([cur_ext])},
        )
        cur_ext = mu.mem_read(_EXT_GRP_ADDR, 1)[0]
        cur_slot = mu.mem_read(0x2000004A, 1)[0]
        ext_seq.append(cur_ext)
        slot_seq.append(cur_slot)
    ok_cyc = (ext_seq == list(range(2, 17)) + [1] and all(1 <= s <= 5 for s in slot_seq))
    results.append((
        ok_cyc,
        f"Unicorn 16 组 GR 按键循环：ext={ext_seq}，安全槽位∈[1..5]",
    ))

    # 4. 真实段码缓冲 0x200002E4 验证全 16 组 (A..F, 0..9) 渲染：16 个全部非零且两两互异
    grp_segs: dict[int, bytes] = {}
    for g in range(1, 17):
        slot = g if g <= 5 else 1
        mu = cm0_flash.run_uc_call(
            patched, 0x08004CA0,
            regs={UC_ARM_REG_R0: slot},
            ram_init={_EXT_GRP_ADDR: bytes([g])},
        )
        grp_segs[g] = bytes(mu.mem_read(0x200002E4, 32))
    uniq_segs = len(set(grp_segs.values()))
    ok_gdisp = (uniq_segs == 16 and all(any(b) for b in grp_segs.values()))
    results.append((
        ok_gdisp,
        f"Unicorn 16 组 HT1621B 真实段码渲染：{uniq_segs}/16 互异非零（A/F/0/9 全覆盖）",
    ))

    # 5. RF 0xA9 组匹配实测：A(0x0A), F(0x0F), 0(0x00), 9(0x09), ALL(0x50) + 不匹配拒收
    rf_cases = [
        (1, 0x0A, True),   # A matches 0x0A
        (6, 0x0F, True),   # F matches 0x0F
        (7, 0x00, True),   # 0 matches 0x00
        (16, 0x09, True),  # 9 matches 0x09
        (16, 0x50, True),  # 9 matches ALL(0x50)
        (6, 0x0A, False),  # F rejects A(0x0A)
        (16, 0x00, False), # 9 rejects 0(0x00)
    ]
    ok_rfg = True
    rfg_err = ""
    for g, wire, want_hit in rf_cases:
        slot = g if g <= 5 else 1
        mu = cm0_flash.run_uc_call(
            patched, 0x0800B044,
            regs={UC_ARM_REG_R0: wire, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0x40},
            ram_init={
                0x20000049: b"\x01",
                0x2000004A: bytes([slot]),
                _EXT_GRP_ADDR: bytes([g]),
                0x20000068 + slot: b"\x20",
                0x20000041: b"\x01",
            },
            stubs={0x0800C408: lambda uc: None},
        )
        got_pwr = mu.mem_read(0x20000068 + slot, 1)[0]
        hit = (got_pwr == 0x40)
        if hit != want_hit:
            ok_rfg = False
            rfg_err = f"g={g} wire=0x{wire:02X}: got_pwr=0x{got_pwr:02X} hit={hit} != want={want_hit}"
            break
    results.append((
        ok_rfg,
        "Unicorn 16 组 RF 0xA9 匹配实测通过（A=0x0A, F=0x0F, 0=0x00, 9=0x09, ALL=0x50, 错组拒收）"
        if ok_rfg else f"16 组 RF 匹配失败：{rfg_err}",
    ))

    # 6. EEPROM 载入/保存 + 无线恢复 + 复位验证（以 Group 9 = ext 16 为例）
    mu_ld = cm0_flash.run_uc_call(
        patched, 0x0800ACAE,
        regs={UC_ARM_REG_R0: 16, UC_ARM_REG_R1: 0x2000004A, UC_ARM_REG_R2: 0x20000049, UC_ARM_REG_R3: 0},
        ram_init={0x20000049: b"\x01"},
        stop_addr=0x0800ACB8,
    )
    ld_ext = mu_ld.mem_read(_EXT_GRP_ADDR, 1)[0]
    ld_slot = mu_ld.mem_read(0x2000004A, 1)[0]
    mu_sv = cm0_flash.run_uc_call(
        patched, 0x0800B7F4,
        regs={UC_ARM_REG_R0: 1},
        ram_init={0x20000049: b"\x01", 0x2000004A: b"\x01", _EXT_GRP_ADDR: b"\x10"},
        stop_addr=0x0800B7F8,
    )
    sv_r1 = mu_sv.reg_read(UC_ARM_REG_R1) & 0xFF
    mu_wl = cm0_flash.run_uc_call(
        patched, 0x0800C1D0,
        regs={UC_ARM_REG_R1: 0x20000034},
        ram_init={0x2000004A: b"\x00", _EXT_GRP_ADDR: b"\x06"},
        stop_addr=0x0800C1DA,
    )
    wl_ext = mu_wl.mem_read(_EXT_GRP_ADDR, 1)[0]
    wl_slot = mu_wl.mem_read(0x2000004A, 1)[0]
    mu_rst = cm0_flash.run_uc_call(
        patched, 0x08004948,
        regs={UC_ARM_REG_R4: 0},
        ram_init={0x2000004A: b"\x01", _EXT_GRP_ADDR: b"\x10"},
        stop_addr=0x0800494E,
    )
    rst_ext = mu_rst.mem_read(_EXT_GRP_ADDR, 1)[0]
    rst_slot = mu_rst.mem_read(0x2000004A, 1)[0]
    ok_ee = (ld_ext == 16 and ld_slot == 1 and sv_r1 == 16 and wl_ext == 6 and wl_slot == 1 and rst_ext == 0 and rst_slot == 0)
    results.append((
        ok_ee,
        f"Unicorn 16 组 EEPROM/无线/复位持久化：ld=({ld_ext},{ld_slot}), sv={sv_r1}, wl=({wl_ext},{wl_slot}), rst=({rst_ext},{rst_slot})",
    ))

    # 7. 多品牌原厂 TTL 2.4G RF v1 (0xE0..0xE5) + 原厂 0xB9 回归 Unicorn 实证
    def _rx_nttl(wire: int, key_b: int, val_b: int, *,
                 g: int = 1, slot: int = 1, init_ttl: int = 0x77, init_brand: int = 3):
        mu = cm0_flash.run_uc_call(
            patched, 0x0800B044,
            regs={UC_ARM_REG_R0: wire, UC_ARM_REG_R1: key_b, UC_ARM_REG_R2: val_b},
            ram_init={
                0x20000049: b"\x01",
                0x2000004A: bytes([slot]),
                0x20000041: b"\x00",       # TTL 模式
                0x20000052: bytes([init_brand]),
                0x2000008F: bytes([init_ttl] * 6),
                _EXT_GRP_ADDR: bytes([g]),
                _NTTL_STATE_RAM: bytes(4),
            },
            stubs={0x0800C408: lambda uc: None},
        )
        return (
            mu.mem_read(0x2000008F + slot, 1)[0],
            mu.mem_read(0x20000052, 1)[0],
            bytes(mu.mem_read(_NTTL_STATE_RAM, 4)),
        )

    nttl_hdr_ok = all(
        (r := _rx_nttl(0x50, native_ttl_rx.KEY_HDR, h)) == (0x77, 3, bytes([h, 0, 0, 0]))
        for h in native_ttl_rx.TEST_BRAND_HDRS + native_ttl_rx.TEST_BRAND_HDRS_HSS
    )
    nttl_tel_ok = all(
        (r := _rx_nttl(g, k, v))[0] == 0x77 and r[1] == 3
        and (k != native_ttl_rx.KEY_WIRE or r[2][1] == v)
        for g, k, v in native_ttl_rx.TEST_TELEMETRY_FRAMES
    )
    r_msk = _rx_nttl(0x50, native_ttl_rx.KEY_EFF, native_ttl_rx.TEST_PREFLASH_MASK)
    r_mis = _rx_nttl(0x0B, native_ttl_rx.KEY_EFF, 0x58, g=1, slot=1)
    nttl_e5_ok = (
        r_msk == (0x77, 3, bytes([0, 0, native_ttl_rx.TEST_PREFLASH_MASK, 0]))
        and r_mis == (0x77, 3, bytes(4))
        and all(
            _rx_nttl(0x0A, native_ttl_rx.KEY_EFF, eff, g=1, slot=1)
            == (eff, native_ttl_rx.STOCK_BRAND_8EV, bytes([0, 0, 0, eff]))
            for eff in native_ttl_rx.TEST_EFF_B0S
        )
        and _rx_nttl(0x0F, native_ttl_rx.KEY_EFF, 0x58, g=6, slot=1)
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
    return results


def _verify_options(patched: bytes, orig_data: bytes | None, opts: dict) -> list[tuple[bool, str]]:
    results: list[tuple[bool, str]] = []
    results.extend(_verify_ver_and_grp16(patched, orig_data))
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
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4  # type: ignore

        def _f8_draw(val: int) -> list[tuple[int, int]]:
            calls: list[tuple[int, int]] = []
            def _rec(uc):
                calls.append((uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R0) & 0xFF))
            cm0_flash.run_uc_call(
                patched, 0x080042A0,
                regs={UC_ARM_REG_R4: 0x20000344},
                ram_init={
                    0x2000034B: bytes([val]),
                    cm0_flash.UC_STACK + 20: struct.pack("<I", cm0_flash.UC_SENTINEL | 1),
                },
                stubs={0x08008DC0: _rec, 0x08008E2C: _rec, 0x08008E98: _rec},
            )
            return calls

        d0, d1, d2 = _f8_draw(0), _f8_draw(1), _f8_draw(2)
        ok_f8 = (
            d0 == [(3, 0), (5, 0x0F), (7, 0x0F)]
            and d1 == [(3, 0), (5, 0x1A)]
            and d2 == [(3, 0x0A), (5, 0x1F)]
            and patched[0x0800CD47 - 0x08003000] == 0x60
        )
        results.append((
            ok_f8,
            f"Unicorn C.Fn F8 3 态显示实测：0=OFF({d0}), 1=On({d1}), 2=Ar({d2}, 'r'=0x60)",
        ))
    if opts.get("ui_redesign"):
        results.extend(_verify_ui_redesign(patched))
    return results


SPEC = cm0_flash.Cm0FlashSpec(
    device=DEVICE,
    image_size=45636,
    sync_fn=0x0800B9A4,
    orig_sync_fn=_ORIG_SYNC_FN,
    div_helper=0x080030F0,
    write_reg=0x0800C8D2,
    write_cmd=0x0800C984,
    delay_us=0x0800C668,
    key_flag_addr=0x2000034B,
    key_on_value=1,
    key_off_values=(0,),
    settings_base=0x20000344,
    cfn_switch_idx=7,
    cfn_id_idx=6,
    extra_patches=(
        (0x08004573, bytes.fromhex("d1"), bytes.fromhex("d3"), "C.Fn DEC 即时生效：bne -> blo（item>=6 即 ID/F8 均刷新同步字）"),
        (0x080083DB, bytes.fromhex("d1"), bytes.fromhex("d3"), "C.Fn INC 即时生效：bne -> blo（item>=6 即 ID/F8 均刷新同步字）"),
        (0x08004B28, bytes.fromhex("e279"), bytes.fromhex("0022"), "屏蔽 F8 色温读者 #1（t0.1 脉宽表不切色温）"),
        (0x08005020, bytes.fromhex("c079"), bytes.fromhex("0020"), "屏蔽 F8 色温读者 #2（主屏显示页不改标志）"),
        (0x08005B3C, bytes.fromhex("c979"), bytes.fromhex("0021"), "屏蔽 F8 色温读者 #3（充电电压不切色温分支）"),
        (0x08006178, bytes.fromhex("d279"), bytes.fromhex("0022"), "屏蔽 F8 色温读者 #4（M 脉宽查表不切色温表）"),
        (0x0800B018, bytes.fromhex("db79"), bytes.fromhex("0023"), "屏蔽 F8 色温读者 #5（功率缩放不切色温）"),
        (0x0800B0FC, bytes.fromhex("d279"), bytes.fromhex("0022"), "屏蔽 F8 色温读者 #6（RF 远程分支不切色温）"),
        (0x0800BC6A, bytes.fromhex("ca71"), bytes.fromhex("00bf"), "阻断模式切换静默清零 settings[7]（防密钥开关被意外关闭）"),
    ) + _build_grp16_patches(),
    cfn_handlers=cm0_flash.CfnHandlerSpec(
        dec_entry=0x08004530,
        inc_entry=0x08008390,
        ui_base=0x20000034,
        off_open=0x12,
        off_edit=0x13,
        off_item=0x14,
        stubs=(0x08003960, 0x0800BA38, 0x0800B6E0),
    ),
    reader_verify=_verify_readers_and_silent_clear,
    options_builder=_build_options,
    options_verifier=_verify_options,
    unlock_512_builder=lambda _d: _build_power_patches(is_1024=False),
    unlock_512_verifier=lambda p, o: _verify_power_tier(p, o, is_1024=False),
    anti_replay=cm0_flash.AntiReplaySpec(
        cc_init_fn=0x0800C688,
        read_fifo_fn=0x0800C838,
        spi_read_byte_fn=0x0800C8E0,
        spi_xfer_byte_fn=0x0800C914,
        set_ch_fn=0x0800B964,
        freq_tbl_addr=0x0800E08E,
        ch_addr=0x20000050,
        id_addr=0x2000034A,
        state_addr=0x20000380,
        rx_fifo_bl_addr=0x0800A7F2,
        rx_1a_addr=0x0800A7E8,
        rx_1a_orig=bytes.fromhex("28781a28"),
        rx_1a_reg=5,
        pktlen_write_sites=(0x0800A818, 0x0800B1E2, 0x0800C574),
        aux_cave_addr=0x0800D580,
        aux_cave_size=0x108,
    ),
)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    norm = common.normalize_options(DEVICE, options)
    eff_od11 = bool(norm.get("overdrive_11", True)) and norm.get("overdrive_level") != "off"
    eff_ar = bool(norm.get("anti_replay", True))
    if norm.get("unlock_8192"):
        base_opts = {
            **norm,
            "unlock_1024": True,
            "overdrive_11": eff_od11,
            "anti_replay": eff_ar,
        }
        patched, log = cm0_flash.apply(SPEC, data, key, options=base_opts)
        patched, log8 = ext_8192.apply_ad200a_8192(
            patched, overdrive_11=eff_od11, anti_replay=eff_ar,
        )
        log.extend(log8)
    else:
        eff_opts = ({**norm, "overdrive_11": False} if not eff_od11 else options)
        patched, log = cm0_flash.apply(SPEC, data, key, options=eff_opts)
    if eff_od11 and norm.get("overdrive_level") == "1.3":
        buf_od = bytearray(patched)
        for desc in ext_8192.apply_ad200a_od13(buf_od):
            log.append({"addr": 0x0800D280, "offset": 0x0800D280 - SPEC.base,
                        "before": "1.1/1", "after": "1.3/1", "desc": desc})
        patched = bytes(buf_od)
    return patched, log


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    key = common.validate_key(key)
    if len(patched) != SPEC.image_size:
        return [(False, f"固件长度 {len(patched)} 字节（应为 {SPEC.image_size}）")]
    is_od13, patched_chk, od13_res = ext_8192.check_and_revert_ad200a_od13(patched)
    if options is not None:
        norm = common.normalize_options(DEVICE, options)
        unlock_8192 = bool(norm.get("unlock_8192", False))
        eff_od11 = bool(norm.get("overdrive_11", True)) and norm.get("overdrive_level") != "off"
        eff_ar = bool(norm.get("anti_replay", True))
        if is_od13 != (eff_od11 and norm.get("overdrive_level") == "1.3"):
            return [(False, "最高功率档与选项不一致")]
        eff_opts = {**norm, "overdrive_11": eff_od11}
    else:
        unlock_8192 = (patched[0x080050B4 - SPEC.base] == ext_8192.PWR_MIN_8192)
        eff_opts = None
    if unlock_8192:
        if eff_opts is None:
            # 0x08006184 为 BL 或双 NOP，0x0800CEA1 是 F8 上限。
            eff_od11 = patched[0x08006184 - SPEC.base:0x08006188 - SPEC.base] != b"\x00\xbf\x00\xbf"
            eff_ar = patched[0x0800CEA1 - SPEC.base] == 2
            eff_opts = {
                "unlock_8192": True,
                "overdrive_11": eff_od11,
                "overdrive_level": "1.3" if is_od13 else "1.1",
                "anti_replay": eff_ar,
                "ui_redesign": (patched[0x08009308 - SPEC.base:0x08009310 - SPEC.base]
                                != bytes.fromhex("0a21032003f0defb")),
            }
        lit_key = struct.unpack_from("<I", patched, SPEC.sync_fn + 0x2C - SPEC.base)[0]
        res8 = [(lit_key == key, "SYNC_FN 密钥与输入一致")] + od13_res
        # 1/8192 会改写基础补丁中的若干子程序，不能仅验证功率表或沿用 1/1024 的差异表。
        path = cm0_flash.resolve_image(SPEC)
        if os.path.isfile(path):
            original = common.read_file(path)
            if common.sha256_hex(original) != DEVICE["sha256"]:
                return [(False, "原厂固件 SHA-256 不匹配")]
            expected, _ = apply(original, key, options=eff_opts)
            res8.append((patched == expected, "1/8192 全镜像逐字节匹配原厂固件和所选补丁"))
        else:
            res8.append((True, "[SKIP] 未放置原厂镜像，跳过全镜像比对"))
        if not all(ok for ok, _ in res8):
            return res8
        res8.extend(ext_8192.verify_ad200a_8192(
            patched, overdrive_11=eff_od11, anti_replay=eff_ar,
        ))
        return res8
    if is_od13:
        base_opts = ({**common.normalize_options(DEVICE, options), "overdrive_level": "1.1"}
                     if options is not None else None)
        return cm0_flash.verify(SPEC, patched_chk, key, options=base_opts) + od13_res
    return cm0_flash.verify(SPEC, patched, key, options=eff_opts)
