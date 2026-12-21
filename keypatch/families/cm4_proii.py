# -*- coding: utf-8 -*-
"""Godox CM4 ``0x0800C000`` 家族（Pro II 影室灯×4 / iT30Pro×6 / iT32×2）共用私有密钥与全功能增强补丁引擎。

架构特征
--------
本家族共 12 台设备（与仓库既有的 ``AD200ProII`` 同源），均为 Cortex-M4F（Thumb-2 含硬件
``UDIV``），App 镜像真实链接基址为 Flash **``0x0800C000``**（前 48 KB 为厂商 bootloader），
无线链路使用 TI CC2500（同步字公式 ``50024 // (ID + 1)``，即两处 ``MOVW #0xC368``）：

1. **Pro II 影室闪光灯（4 台，裸 ``.bin``）**：
   ``AD300ProII`` / ``AD400ProII`` / ``AD600ProII`` / ``AD600BMII``
   * 私有密钥：两处 88 B CC2500 同步字函数原位改写（``KEY ^ (ID & 0x7F)``）+ 向量槽
     ``vecs[7..10]`` 轮询即时生效 + 屏蔽 Mask 交替漏闪门限；
   * ``unlock_1024``：复用原版 ``TTL101`` 101 项出厂校准脉冲表与 ``M91`` 去重代码洞，安全解锁
     M 档 ``1/1024``（``0.0``）超低功率输出、``t0.1`` 计算与彩屏显示，同时钳位 PROP 造型灯查表索引；
   * ``overdrive_11``：途径 A 安全满放档 ``1.1/1``（**绝不修改高压目标电压**，独立 1 字节
     ``OD11_FLAG`` 严格保持 ``1/2+0.9 <-> 1/1 (原版脉宽与 "1/1") <-> 1.1/1 (1.6× 满放脉宽与 "1.1/1")``，
     HSS 模式自动禁止并清零，绝不跳过 ``1/1``）；
   * ``ui_redesign``：彩屏主界面状态栏 ``KEY ON`` 时显示金色零豆腐块 ``KEY`` 指示（``KEY OFF`` 自动隐藏），
     完整保留前置分组识别色灯 ``FN_FRONT_LED`` 与全部原版元素；
   * ``led_flash_mode``：造型灯模式循环扩展为 ``Cont/持续 <-> Inter/闪灭 <-> Flash/闪光``（EEPROM 持久化）：
     空闲自动压至 ``0%`` 保留目标亮度显示，闪光/引闪触发瞬间恢复目标亮度，结束后归 ``0%``。

2. **iT30Pro（6 台）与 iT32 / iT32_WZ（2 台，含 7 份内嵌 X5 Cortex-M0 子固件，G3 V2.0 容器）**：
   * 私有密钥：``Trigger Dist`` 复用（``0-30m`` -> ``KEY ^ (ID & 0x7F)``）+ 双同步字点 + TX/RX 轮询即时生效 +
     PA 满功率保持 + （iT32）磁吸 pogo-pin bit7 同步与全部 7 份 X5 子固件改写；
   * ``unlock_1024``：扩展 ``step_M_power``、滑块/按键上限至 ``0x64``（``1/1024`` / ``0.0``），
     脉冲查表通过代码洞安全单调低脉宽表避免越界下溢，``fmt_MTX``/``fmt_RX`` 清晰零豆腐块显示 ``1/1024``；
   * ``overdrive_11``：途径 A 安全满放档 ``1.1/1``（**绝不改高压充电电压**，1.6× 安全脉宽 + 仅满放档放宽
     Vcap 钳位，独立 ``OD11_FLAG`` 严格保留 ``1/2+0.9 <-> 1/1 <-> 1.1/1``，支持全部热靴通道）；
   * ``ui_redesign``：状态栏使用全 ASCII ``FONT_17`` 零豆腐块显示金色 ``KEY`` 锁定指示；
   * ``touch_ui``：触屏状态栏直接点击 ``KEY/STD`` 胶囊即时切换私有密钥（iT32 同步联动 X5），
     点击 ``TTL/M/MULTI`` 胶囊快捷切换常用模式，全程零豆腐块。
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
import common  # noqa: E402
import container  # noqa: E402
import native_ttl_rx as nttl_rx  # noqa: E402
from families import hss_cm4, hss_touch, proii_fonts, proii_rx, shoot_touch  # noqa: E402
import speedlite_cm4_native_ttl as sl_nttl  # noqa: E402
from families.lvgl_menu_font import AR_KANG_BMP, AR_FANG_BMP, AR_ZHONG_BMP, build_menu_font  # noqa: E402

BASE = 0x0800C000
VT_HOOK_ADDR = 0x0800C01C          # Cortex-M4 保留向量槽 vecs[7..10]（16 B 全 0）
VT_HOOK_SIZE = 16

# 12 台设备统一未用高址 SRAM（全部高于各机型 MSP 且避开 Unicorn SENTINEL 0x2001F000）
EXT_RAM_BASE = 0x2001FF40          # 96 B（启动 Reset_Handler 零初始化: 0x2001FF40..0x2001FF9F）
EXT_RAM_SIZE = 96
EXT_RAM_OD11 = EXT_RAM_BASE + 0x00          # 1 B: 1.1/1 独立标志（0=正常, 1=1.1/1）
EXT_RAM_KEY_SH = EXT_RAM_BASE + 0x01        # 1 B: UI KEY 指示缓存
EXT_RAM_OD_SH = EXT_RAM_BASE + 0x02         # 1 B: UI 1.1/1 刷新缓存
EXT_RAM_LED_ACT = EXT_RAM_BASE + 0x03       # 1 B: LED 闪光触发状态
EXT_RAM_TKEY_LBL = EXT_RAM_BASE + 0x04      # 4 B: 主屏/状态栏独立 KEY/AR/ATK 标签 lv_obj_t*
EXT_RAM_TMODE_LBL = EXT_RAM_BASE + 0x08     # 4 B: 触屏模式标签 lv_obj_t*
EXT_RAM_MENU_KEY_SH = EXT_RAM_BASE + 0x0C   # 1 B: 菜单 KEY 刷新缓存
EXT_RAM_ATK_ALARM = EXT_RAM_BASE + 0x0D     # 1 B: 抗重放攻击告警标志（1=主屏红字 ATK）
EXT_RAM_AR_SYNCED = EXT_RAM_BASE + 0x0E     # 1 B: RF2 抗重放模式同步缓存（0/1/2）
EXT_RAM_TTL_BIAS = EXT_RAM_BASE + 0x0F      # 1 B: 影室灯去重脉冲函数临时 TTL bias 传参槽
EXT_RAM_BM_ROW15 = EXT_RAM_BASE + 0x10      # 4 B: AD600BMII 独立第 16 行容器 / iT 菜单 KEY 磁贴 lv_obj_t*
EXT_RAM_BM_TITLE15 = EXT_RAM_BASE + 0x14    # 4 B: AD600BMII 独立第 16 行标题 / iT 菜单 OPT 磁贴 lv_obj_t*
EXT_RAM_BM_VAL15 = EXT_RAM_BASE + 0x18      # 4 B: AD600BMII 独立第 16 行值标签 lv_obj_t*
EXT_RAM_TILE_KEY = EXT_RAM_BASE + 0x10      # 4 B (iT): Settings 轮播独立 KEY 磁贴 lv_obj_t*
EXT_RAM_TILE_OPT = EXT_RAM_BASE + 0x14      # 4 B (iT): Settings 轮播独立 隐藏光控 磁贴 lv_obj_t*
EXT_RAM_KEY_MODE = EXT_RAM_BASE + 0x18      # 1 B (iT): 独立持久化 KEY 模式 (0=关, 1=KEY开, 2=抗重放)
EXT_RAM_OPT_HIDE = EXT_RAM_BASE + 0x19      # 1 B (iT): 独立持久化 隐藏光控 开关 (0=显示S1/S2, 1=隐藏并关闭)
EXT_RAM_OPT_HIDE_SH = EXT_RAM_BASE + 0x1C   # 1 B: 机顶灯隐藏光控模式刷新缓存
EXT_RAM_AR_LAST_CTR = EXT_RAM_BASE + 0x20   # 16 B: uint32_t last_ctr[4]（4 槽滚动码防重放）
EXT_RAM_AR_CAND_CTR = EXT_RAM_BASE + 0x30   # 16 B: uint32_t cand_ctr[4]（KeeLoq 双帧重同步）
EXT_RAM_AR_RXBUF = EXT_RAM_BASE + 0x40      # 12 B: 12 字节安全帧 RX/TX 缓冲区
EXT_RAM_AR_TX_CTR = EXT_RAM_BASE + 0x4C     # 4 B: TX 单调递增 24 位计数器（iT30Pro/iT32）
# The Gr overlay owns these same bytes in builds with its own Shoot menu.
EXT_RAM_SHOOT = EXT_RAM_BASE + 0x54         # 1 B: 0=One-Shoot, 1=All-Shoot
# Match the Gr overlay's PREF->borrowed / PREF->brand in both layouts.
IT_TTL_CACHE = EXT_RAM_SHOOT + 1
EXT_RAM_TILE_SHOOT = EXT_RAM_BASE + 0x58    # 4 B: lv_obj_t *
EXT_RAM_NTTL = EXT_RAM_BASE + 0x50          # +0x50..53: hdr/wire/mask/eff, +0x56..57: Pro II Direct EV state

# 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 各机型已核验精确挂钩规格
PROII_NTTL_SPECS: dict[str, dict] = {
    "ad300proii": {
        "p1_fn": 0x08017388, "p1_hook": 0x080173A0, "p1_orig8": bytes.fromhex("502801d098426dd1"),
        "p2_fn": 0x08018BCC, "p2_hook": 0x08018BE4, "p2_orig8": bytes.fromhex("502801d098426ed1"),
        "ttl": 0x200000EB, "brand": 0x2000010F, "grp_s": 0x20000E80, "grp_off": 0x10,
        "extra_dedup": ((0x08028DD8, 0x08017DCC, 64),),
    },
    "ad400proii": {
        "p1_fn": 0x08018828, "p1_hook": 0x08018840, "p1_orig8": bytes.fromhex("502801d098426fd1"),
        "p2_fn": 0x0801A088, "p2_hook": 0x0801A0A0, "p2_orig8": bytes.fromhex("502801d0984275d1"),
        "ttl": 0x2000007D, "brand": 0x20000062, "grp_s": 0x20000E98, "grp_off": 0x10,
        "extra_dedup": ((0x080295CC, 0x08019024, 64),),
    },
    "ad600proii": {
        "p1_fn": 0x080182C4, "p1_hook": 0x080182DC, "p1_orig8": bytes.fromhex("502801d098426fd1"),
        "p2_fn": 0x08019AF8, "p2_hook": 0x08019B10, "p2_orig8": bytes.fromhex("502801d0984275d1"),
        "ttl": 0x200000F3, "brand": 0x20000117, "grp_s": 0x20000EA0, "grp_off": 0x10,
        "extra_dedup": ((0x08028DAC, 0x08018ACC, 64),),
    },
    "ad600bmii": {
        # AD600BM II 为纯手动灯（无 TTL 模式，原版 case 0xB9 走 default）；安全消费 0xE0..0xE5 记录状态且绝不改动手动功率
        "p1_fn": 0x080168EC, "p1_hook": 0x08016908, "p1_orig8": bytes.fromhex("502801d098427ad1"),
        "p2_fn": 0x08017FF8, "p2_hook": 0x08018014, "p2_orig8": bytes.fromhex("502801d098427ad1"),
        "ttl": 0, "brand": 0, "grp_s": 0x20000F18, "grp_off": 0x0F,
        "extra_dedup": ((0x0801EFA8, 0x0801DE34, 28),),
        # lv_area_get_width 3x10B 重复副本 (0x080283C4..0x080283D8, 20 B) + 1 处字面量指针重定向 -> 0x080283BB
        "extra_clusters": ((0x080283BA, 3, 10),),
        "extra_ptrs": ((0x08023214, 0x080283C5, 0x080283BB),),
    },
}

IT_NTTL_SPECS: dict[str, dict[str, int]] = {
    "it30proc": {"fn": 0x0801B918, "sub": 0x0801B926, "b9": 0x0801BDB2, "done": 0x0801BE68, "rx_s": 0x200003D8, "cur_g": 0x200005BF, "ttl": 0x200005CF, "brand": 0x20000607},
    "it30pron": {"fn": 0x0801B380, "sub": 0x0801B38E, "b9": 0x0801B7F4, "done": 0x0801B8AA, "rx_s": 0x20000394, "cur_g": 0x20000579, "ttl": 0x20000589, "brand": 0x200005C1},
    "it30pros": {"fn": 0x0801B70C, "sub": 0x0801B71A, "b9": 0x0801BB80, "done": 0x0801BC36, "rx_s": 0x200003D8, "cur_g": 0x200005C1, "ttl": 0x200005D1, "brand": 0x20000609},
    "it30prof": {"fn": 0x0801BC54, "sub": 0x0801BC62, "b9": 0x0801C0C8, "done": 0x0801C17E, "rx_s": 0x2000038C, "cur_g": 0x20000571, "ttl": 0x20000581, "brand": 0x200005BB},
    "it30proo": {"fn": 0x0801B92C, "sub": 0x0801B93A, "b9": 0x0801BDA0, "done": 0x0801BE56, "rx_s": 0x200003D8, "cur_g": 0x200005B7, "ttl": 0x200005C7, "brand": 0x20000602},
    "it30prol": {"fn": 0x0801B7BC, "sub": 0x0801B7CA, "b9": 0x0801BC10, "done": 0x0801BCC6, "rx_s": 0x200003D8, "cur_g": 0x200005C3, "ttl": 0x200005D3, "brand": 0x2000060B},
    # iT32 叠加 T.hiery PR#3 基线后 16 组 ttl_arr 重定位至 STM32F4 CCM RAM 0x1000FF48
    "it32":     {"fn": 0x080268FC, "sub": 0x0802690A, "b9": 0x08026D98, "done": 0x08026F04, "rx_s": 0x20000828, "cur_g": 0x20000B3B, "ttl": 0x1000FF48, "brand": 0x20000B87},
    "it32_wz":  {"fn": 0x08026990, "sub": 0x0802699E, "b9": 0x08026E2C, "done": 0x08026F98, "rx_s": 0x20000828, "cur_g": 0x20000B3B, "ttl": 0x20000B4B, "brand": 0x20000B87},
}

# iT30 Pro 主控全 16 组 (A..F, 0..9) 独立翻页状态区（位于 EXT_RAM_BASE 下方 160 B，开机随 Reset 清零）
TX16_RAM_BASE = 0x2001FEA0                  # 0x2001FEA0..0x2001FF3F (160 B)
TX16_RAM_BANK = TX16_RAM_BASE + 0x00        # 1 B: 当前分组页 (C: 0..3; S/N/F/O/L: 0..5)
TX16_RAM_INIT = TX16_RAM_BASE + 0x01        # 1 B: 16 组表是否已初始化 (0/1)
TX16_RAM_LBL = TX16_RAM_BASE + 0x04         # 4 B: 顶栏分组页可点击胶囊 lv_obj_t*
TX16_RAM_MODE = TX16_RAM_BASE + 0x10        # 16 B: grp16_mode[0..15] (A..F, 0..9)
TX16_RAM_MPWR = TX16_RAM_BASE + 0x20        # 16 B: grp16_mpwr[0..15]
TX16_RAM_ENABLED = TX16_RAM_BASE + 0x30     # 16 B: Multi group enable
TX16_RAM_FEC = TX16_RAM_BASE + 0x40         # 16 B: TTL compensation
TX16_RAM_VISITED = TX16_RAM_BASE + 0x50     # 16 B: groups saved on page change

ORIG_S1_10 = bytes.fromhex("4cf26830611cb0fbf1f4")   # movw r0,#0xC368; adds r1,r4,#1; udiv r4,r0,r1
ORIG_S2_10 = bytes.fromhex("4cf26831401cb1fbf0f4")   # movw r1,#0xC368; adds r0,r0,#1; udiv r4,r1,r0
ORIG_PA_CBZ = bytes.fromhex("adb1")                  # cbz r5, +0x2E (0-30m vs 1-100m/1-80m)

TEST_IDS = (0, 1, 5, 37, 99)

# 统一选项声明模板（所有非默认值均含 filename_tag，保证 selftest 变体文件名唯一，零 Unicode Emoji）
PROII_OPTIONS = [
    antireplay.ANTI_REPLAY_OPTION,
    {
        "id": "unlock_1024",
        "label": "解锁 1/1024 超低功率",
        "default": True,
        "filename_tag": {False: "no1024"},
        "desc": "复用原版 TTL101 出厂校准表，安全解锁 M 档 1/1024 (0.0) 输出、t0.1 与动态缩放彩屏显示并保护 PROP 查表",
    },
    {
        "id": "overdrive_11",
        "label": "安全满放档 1.1/1",
        "default": True,
        "filename_tag": {False: "no11"},
        "desc": "途径 A 在 1/1 之上新增 1.1/1（绝不升压，IGBT 脉宽 1.6x，严格保留 1/2+0.9 <-> 1/1 <-> 1.1/1，支持 RF 0xFE 遥控）",
    },
    {
        "id": "ui_redesign",
        "label": "彩屏独立 KEY/AR/ATK 状态徽标",
        "default": True,
        "filename_tag": {False: "noui"},
        "desc": "主屏状态栏独立渲染金色 KEY / 青色 AR / 红色 ATK 告警徽标，完整保留原版 Mask 图标与前置分组识别色灯",
    },
    {
        "id": "led_flash_mode",
        "label": "LED 造型灯闪光模式",
        "default": True,
        "filename_tag": {False: "noflash"},
        "desc": "造型灯循环新增 Flash/闪光 档：空闲自动归 0% 保留目标亮度，闪光触发瞬间恢复目标亮度，结束后归 0%",
    },
]

IT_OPTIONS = [
    antireplay.ANTI_REPLAY_OPTION,
    {
        "id": "tx_id",
        "type": "enum",
        "choices": ["0", "1", "2", "3"],
        "default": "0",
        "filename_tag": {"1": "tx1", "2": "tx2", "3": "tx3"},
        "label": "多机位引闪器编号 TX_ID（0..3，抗重放独立计数槽）",
        "desc": "多机位共用同一套灯开启抗重放时，给每台引闪器分配不同 TX_ID（0..3），避免滚动计数器互相抢占",
    },
    {
        "id": "unlock_1024",
        "label": "解锁 1/1024 超低功率",
        "default": True,
        "filename_tag": {False: "no1024"},
        "desc": "解锁本地 M / 主控 TX / 接收 RX 全路径 1/1024 (0.0) 步进、单调安全脉宽表与动态缩字不越界显示",
    },
    {
        "id": "overdrive_11",
        "label": "安全满放档 1.1/1",
        "default": True,
        "filename_tag": {False: "no11"},
        "desc": "途径 A 在 1/1 之上新增 1.1/1（绝不升压，IGBT 脉宽 1.6x，严格保留 1/2+0.9 <-> 1/1 <-> 1.1/1，支持 RF 0xFE 遥控与发射）",
    },
    {
        "id": "ui_redesign",
        "label": "彩屏独立 KEY/AR/ATK 状态徽标",
        "default": True,
        "filename_tag": {False: "noui"},
        "desc": "顶部状态栏零豆腐块显示金色 KEY / 青色 AR / 红色 ATK 告警徽标，完整保留原版 Trigger Dist 引闪距离设置",
    },
    {
        "id": "touch_ui",
        "label": "触屏快捷切换 KEY 与模式",
        "default": True,
        "filename_tag": {False: "notouch"},
        "desc": "主屏状态栏触控循环切换 STD / KEY / AR 抗重放（iT32 联动 X5），点击模式胶囊快捷循环 TTL/M/MULTI",
    },
    dict(sl_nttl.OPT_NATIVE_TTL),
]


# ==============================================================================
# 1. 纯标准库 Thumb-1 / Thumb-2 指令编码器与两遍符号汇编器
# ==============================================================================

def _off(va: int, base: int = BASE) -> int:
    off = va - base
    if off < 0:
        raise ValueError("地址 0x%08X 小于基址 0x%08X" % (va, base))
    return off


def t32_movw(rd: int, imm16: int) -> bytes:
    """Thumb-2 `movw rd, #imm16` (T3 编码)。"""
    if not (0 <= rd <= 12):
        raise ValueError("非法寄存器 rd=%d" % rd)
    imm16 &= 0xFFFF
    i = (imm16 >> 11) & 1
    imm4 = (imm16 >> 12) & 0xF
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    h1 = 0xF240 | (i << 10) | imm4
    h2 = (imm3 << 12) | (rd << 8) | imm8
    return struct.pack("<HH", h1, h2)


def t32_movt(rd: int, imm16: int) -> bytes:
    """Thumb-2 `movt rd, #imm16` (T1 编码)。"""
    if not (0 <= rd <= 12):
        raise ValueError("非法寄存器 rd=%d" % rd)
    imm16 &= 0xFFFF
    i = (imm16 >> 11) & 1
    imm4 = (imm16 >> 12) & 0xF
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    h1 = 0xF2C0 | (i << 10) | imm4
    h2 = (imm3 << 12) | (rd << 8) | imm8
    return struct.pack("<HH", h1, h2)


def t32_addw(rd: int, rn: int, imm12: int) -> bytes:
    """Thumb-2 `addw rd, rn, #imm12` (T4 编码, 0..4095)。"""
    if not (0 <= rd <= 12 and 0 <= rn <= 15 and 0 <= imm12 <= 4095):
        raise ValueError("ADDW 参数非法: rd=%d rn=%d imm12=%d" % (rd, rn, imm12))
    i = (imm12 >> 11) & 1
    imm3 = (imm12 >> 8) & 0x7
    imm8 = imm12 & 0xFF
    h1 = 0xF200 | (i << 10) | rn
    h2 = (imm3 << 12) | (rd << 8) | imm8
    return struct.pack("<HH", h1, h2)


def _t32_branch(pc_addr: int, target_addr: int, is_bl: bool) -> bytes:
    """Thumb-2 32 位 `B.W` (T4) / `BL` (T1)，范围 ±16 MiB。"""
    diff = target_addr - (pc_addr + 4)
    if (diff & 1) != 0 or not (-16777216 <= diff <= 16777214):
        raise ValueError("Thumb-2 分支越界: 0x%08X -> 0x%08X (diff=%d)" % (pc_addr, target_addr, diff))
    s = 1 if diff < 0 else 0
    u = diff & 0x1FFFFFF
    i1 = (u >> 23) & 1
    i2 = (u >> 22) & 1
    imm10 = (u >> 12) & 0x3FF
    imm11 = (u >> 1) & 0x7FF
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    h1 = 0xF000 | (s << 10) | imm10
    h2 = (0xD000 if is_bl else 0x9000) | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", h1, h2)


def t32_bl(pc_addr: int, target_addr: int) -> bytes:
    return _t32_branch(pc_addr, target_addr, is_bl=True)


def t32_bw(pc_addr: int, target_addr: int) -> bytes:
    return _t32_branch(pc_addr, target_addr, is_bl=False)


def t32_bcc_w(cond: int, pc_addr: int, target_addr: int) -> bytes:
    """Thumb-2 32 位条件跳转 `B<cc>.W` (T3)，范围 ±1 MiB。"""
    diff = target_addr - (pc_addr + 4)
    if (diff & 1) != 0 or not (-1048576 <= diff <= 1048574):
        raise ValueError("Bcc.W 越界: 0x%08X -> 0x%08X (diff=%d)" % (pc_addr, target_addr, diff))
    s = (diff >> 20) & 1
    j2 = (diff >> 19) & 1
    j1 = (diff >> 18) & 1
    imm6 = (diff >> 12) & 0x3F
    imm11 = (diff >> 1) & 0x7FF
    h1 = 0xF000 | (s << 10) | ((cond & 0xF) << 6) | imm6
    h2 = 0x8000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", h1, h2)


def t16_bl_m0(pc_addr: int, target_addr: int) -> bytes:
    """Cortex-M0 兼容的 32 位 `BL`（J1=J2=!(S)，范围 ±4 MiB）。"""
    diff = target_addr - (pc_addr + 4)
    if (diff & 1) != 0 or not (-4194304 <= diff <= 4194302):
        raise ValueError("M0 BL 越界: 0x%08X -> 0x%08X" % (pc_addr, target_addr))
    u = diff & 0x7FFFFF
    imm11_hi = (u >> 12) & 0x7FF
    imm11_lo = (u >> 1) & 0x7FF
    return struct.pack("<HH", 0xF000 | imm11_hi, 0xF800 | imm11_lo)


def t16_b(pc_addr: int, target_addr: int) -> bytes:
    """16 位无条件 `B target` (T2)，范围 -2048..+2046。"""
    diff = target_addr - (pc_addr + 4)
    if (diff & 1) != 0 or not (-2048 <= diff <= 2046):
        raise ValueError("Thumb-16 B 越界: 0x%08X -> 0x%08X (diff=%d)" % (pc_addr, target_addr, diff))
    return struct.pack("<H", 0xE000 | ((diff >> 1) & 0x7FF))


def t16_bcc(cond: int, pc_addr: int, target_addr: int) -> bytes:
    """16 位条件跳转 `B<cc> target` (T1)，范围 -256..+254。"""
    diff = target_addr - (pc_addr + 4)
    if (diff & 1) != 0 or not (-256 <= diff <= 254):
        raise ValueError("Thumb-16 Bcc 越界: 0x%08X -> 0x%08X (diff=%d)" % (pc_addr, target_addr, diff))
    return struct.pack("<H", 0xD000 | ((cond & 0xF) << 8) | ((diff >> 1) & 0xFF))


def t16_cbz(rn: int, pc_addr: int, target_addr: int) -> bytes:
    """16 位 `CBZ Rn, target`（仅向前跳转 0..126 B 偶数偏移）。"""
    diff = target_addr - (pc_addr + 4)
    if not (0 <= rn <= 7) or (diff & 1) != 0 or not (0 <= diff <= 126):
        raise ValueError("CBZ 越界: r%d 0x%08X -> 0x%08X (diff=%d)" % (rn, pc_addr, target_addr, diff))
    i = (diff >> 6) & 1
    imm5 = (diff >> 1) & 0x1F
    return struct.pack("<H", 0xB100 | (i << 9) | (imm5 << 3) | rn)


def t16_ldr_pc(rt: int, pc_addr: int, lit_addr: int) -> bytes:
    """16 位 `LDR Rt, [PC, #imm]`（lit_addr 需 4 字节对齐，偏移 0..1020）。"""
    base_pc = (pc_addr + 4) & ~3
    diff = lit_addr - base_pc
    if not (0 <= rt <= 7) or (lit_addr & 3) != 0 or (diff & 3) != 0 or not (0 <= diff <= 1020):
        raise ValueError("LDR PC-rel 越界: r%d 0x%08X -> 0x%08X (diff=%d)" % (rt, pc_addr, lit_addr, diff))
    return struct.pack("<H", 0x4800 | (rt << 8) | (diff >> 2))


def t16_ldrb_imm(rt: int, rn: int, imm5: int) -> bytes:
    """16 位 `LDRB Rt, [Rn, #imm5]` (0..31)。"""
    if not (0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31):
        raise ValueError("LDRB 参数非法: rt=%d rn=%d imm5=%d" % (rt, rn, imm5))
    return struct.pack("<H", 0x7800 | (imm5 << 6) | (rn << 3) | rt)


def t16_eors(rdn: int, rm: int) -> bytes:
    """16 位 `EORS Rdn, Rm` (T1)。"""
    if not (0 <= rdn <= 7 and 0 <= rm <= 7):
        raise ValueError("EORS 参数非法: rdn=%d rm=%d" % (rdn, rm))
    return struct.pack("<H", 0x4040 | (rm << 3) | rdn)


def t32_and_imm_7f(rd: int, rn: int) -> bytes:
    """Thumb-2 32 位 `AND.W Rd, Rn, #0x7F` (T1)。"""
    if not (0 <= rd <= 12 and 0 <= rn <= 12):
        raise ValueError("AND.W 参数非法: rd=%d rn=%d" % (rd, rn))
    return struct.pack("<HH", 0xF000 | rn, (rd << 8) | 0x7F)


def _nop_pad(nbytes: int) -> bytes:
    if nbytes < 0 or (nbytes & 1):
        raise ValueError("非法 NOP 填充长度: %d" % nbytes)
    return b"\x00\xbf" * (nbytes // 2)


_COND = {
    "eq": 0, "ne": 1, "hs": 2, "cs": 2, "lo": 3, "cc": 3,
    "mi": 4, "pl": 5, "vs": 6, "vc": 7, "hi": 8, "ls": 9,
    "ge": 10, "lt": 11, "gt": 12, "le": 13,
}


class _ThumbAsm:
    """简洁两遍 Thumb-2 符号汇编器（支持内部标签、自动共享字面量池、远距离分支、分段洞穴与严格越界检查）。"""

    def __init__(self, base_va: int, end_va: int, wide_lit: bool | None = None, multi_seg: bool = False):
        self.base_va = base_va
        self.end_va = end_va
        self.wide_lit = (end_va - base_va > 900) if wide_lit is None else bool(wide_lit)
        self.multi_seg = bool(multi_seg)
        self.ops: list[tuple[str, tuple]] = []
        self.labels: dict[str, int] = {}
        self._pool: list[int] = []
        self._pool_set: set[int] = set()
        self._segs: list[tuple[int, int]] = [(base_va, end_va)]
        self._seg_pools: list[list[int]] = [[]]
        self._seg_pool_sets: list[set[int]] = [set()]

    def switch_segment(self, base_va: int, end_va: int) -> None:
        """切换到下一块不连续 0xFF 洞穴段（每段独立尾部字面量池，跨段引用自动用 32-bit 分支 / movw+movt）。"""
        self.multi_seg = True
        self.wide_lit = True
        idx = len(self._segs)
        self._segs.append((base_va, end_va))
        self._seg_pools.append([])
        self._seg_pool_sets.append(set())
        self.ops.append(("segment", (idx, base_va, end_va)))

    def label(self, name: str) -> None:
        self.ops.append(("label", (name,)))

    def raw(self, data: bytes) -> None:
        self.ops.append(("raw", (data,)))

    def align(self, n: int = 4) -> None:
        self.ops.append(("align", (n,)))

    def cstr(self, name: str, s: str) -> None:
        self.label(name)
        b = s.encode("utf-8") + b"\x00"
        if len(b) & 1:
            b += b"\x00"
        self.raw(b)

    def hwords(self, name: str, vals: tuple[int, ...] | list[int]) -> None:
        self.align(2)
        self.label(name)
        self.raw(b"".join(struct.pack("<H", v & 0xFFFF) for v in vals))

    def ldr_lit(self, rt: int, val: int) -> None:
        assert 0 <= rt <= 7
        v = val & 0xFFFFFFFF
        if v not in self._pool_set:
            self._pool_set.add(v)
            self._pool.append(v)
        seg_idx = len(self._segs) - 1
        if v not in self._seg_pool_sets[seg_idx]:
            self._seg_pool_sets[seg_idx].add(v)
            self._seg_pools[seg_idx].append(v)
        self.ops.append(("ldr_lit", (rt, v)))

    def adr(self, rt: int, sym: str) -> None:
        assert 0 <= rt <= 7
        self.ops.append(("adr", (rt, sym)))

    def mov_sym_thumb(self, rd: int, sym: str) -> None:
        """加载符号地址 | 1（Thumb 函数指针）至 rd（8 B: movw+movt）。"""
        self.ops.append(("mov_sym_thumb", (rd, sym)))

    def nop(self) -> None:
        self.raw(b"\x00\xbf")

    def movs(self, rd: int, imm8: int) -> None:
        assert 0 <= rd <= 7 and 0 <= imm8 <= 255
        self.raw(struct.pack("<H", 0x2000 | (rd << 8) | imm8))

    def movw(self, rd: int, imm16: int) -> None:
        self.raw(t32_movw(rd, imm16))

    def mov32(self, rd: int, val: int) -> None:
        val &= 0xFFFFFFFF
        self.raw(t32_movw(rd, val & 0xFFFF))
        if val >> 16:
            self.raw(t32_movt(rd, (val >> 16) & 0xFFFF))

    def mov_r(self, rd: int, rm: int) -> None:
        self.raw(struct.pack("<H", 0x4600 | ((rd >> 3) << 7) | ((rm & 0xF) << 3) | (rd & 7)))

    def cmp_i(self, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 255
        if 0 <= rn <= 7:
            self.raw(struct.pack("<H", 0x2800 | (rn << 8) | imm8))
        else:
            self.raw(struct.pack("<HH", 0xF1B0 | rn, 0x0F00 | imm8))

    def cmp_r(self, rn: int, rm: int) -> None:
        if 0 <= rn <= 7 and 0 <= rm <= 7:
            self.raw(struct.pack("<H", 0x4280 | (rm << 3) | rn))
        else:
            self.raw(struct.pack("<H", 0x4500 | ((rn >> 3) << 7) | ((rm & 0xF) << 3) | (rn & 7)))

    def adds_i(self, rd: int, imm8: int) -> None:
        assert 0 <= rd <= 7 and 0 <= imm8 <= 255
        self.raw(struct.pack("<H", 0x3000 | (rd << 8) | imm8))

    def subs_i(self, rd: int, imm8: int) -> None:
        assert 0 <= rd <= 7 and 0 <= imm8 <= 255
        self.raw(struct.pack("<H", 0x3800 | (rd << 8) | imm8))

    def adds_r(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x1800 | (rm << 6) | (rn << 3) | rd))

    def subs_r(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x1A00 | (rm << 6) | (rn << 3) | rd))

    def rsb_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 255
        self.raw(struct.pack("<HH", 0xF1C0 | (rn & 0xF), ((rd & 0xF) << 8) | imm8))

    def and_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 255
        self.raw(struct.pack("<HH", 0xF000 | (rn & 0xF), ((rd & 0xF) << 8) | imm8))

    def orr_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 255
        self.raw(struct.pack("<HH", 0xF040 | (rn & 0xF), ((rd & 0xF) << 8) | imm8))

    def eor_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 255
        self.raw(struct.pack("<HH", 0xF080 | (rn & 0xF), ((rd & 0xF) << 8) | imm8))

    def eors_r(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x4040 | (rm << 3) | rdn))

    def orrs_r(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x4300 | (rm << 3) | rdn))

    def orr_lsl(self, rd: int, rn: int, rm: int, shift: int) -> None:
        """Thumb-2 `ORR.W Rd, Rn, Rm, LSL #shift` (T2)."""
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= rm <= 12 and 0 <= shift <= 31
        imm3 = (shift >> 2) & 7
        imm2 = shift & 3
        self.raw(struct.pack("<HH", 0xEA40 | rn, (imm3 << 12) | (rd << 8) | (imm2 << 6) | rm))

    def ror_i(self, rd: int, rm: int, imm5: int) -> None:
        """Thumb-2 `ROR.W Rd, Rm, #imm5` (T1, 1..31)."""
        assert 0 <= rd <= 12 and 0 <= rm <= 12 and 1 <= imm5 <= 31
        imm3 = (imm5 >> 2) & 7
        imm2 = imm5 & 3
        self.raw(struct.pack("<HH", 0xEA4F, (imm3 << 12) | (rd << 8) | (imm2 << 6) | 0x30 | rm))

    def ubfx(self, rd: int, rn: int, lsb: int, width: int) -> None:
        """Thumb-2 `UBFX Rd, Rn, #lsb, #width` (T1)."""
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= lsb <= 31 and 1 <= width <= 32 - lsb
        imm3 = (lsb >> 2) & 7
        imm2 = lsb & 3
        self.raw(struct.pack("<HH", 0xF3C0 | rn, (imm3 << 12) | (rd << 8) | (imm2 << 6) | (width - 1)))

    def lsls_i(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 0 <= imm5 <= 31
        self.raw(struct.pack("<H", 0x0000 | (imm5 << 6) | (rm << 3) | rd))

    def lsrs_i(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 1 <= imm5 <= 32
        self.raw(struct.pack("<H", 0x0800 | ((imm5 & 31) << 6) | (rm << 3) | rd))

    def muls(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x4340 | (rm << 3) | rd))

    def udiv(self, rd: int, rn: int, rm: int) -> None:
        self.raw(struct.pack("<HH", 0xFBB0 | (rn & 0xF), 0xF0F0 | ((rd & 0xF) << 8) | (rm & 0xF)))

    def sxtb(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0xB240 | (rm << 3) | rd))

    def uxtb(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0xB2C0 | (rm << 3) | rd))

    def uxth(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0xB280 | (rm << 3) | rd))

    def ldrb_i(self, rt: int, rn: int, imm: int = 0) -> None:
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm <= 31:
            self.raw(struct.pack("<H", 0x7800 | (imm << 6) | (rn << 3) | rt))
        else:
            assert 0 <= imm <= 4095
            self.raw(struct.pack("<HH", 0xF890 | rn, (rt << 12) | imm))

    def ldrb_idx(self, rt: int, rn: int, rm: int) -> None:
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7:
            self.raw(struct.pack("<H", 0x5C00 | (rm << 6) | (rn << 3) | rt))
        else:
            self.raw(struct.pack("<HH", 0xF810 | rn, (rt << 12) | rm))

    def strb_i(self, rt: int, rn: int, imm: int = 0) -> None:
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm <= 31:
            self.raw(struct.pack("<H", 0x7000 | (imm << 6) | (rn << 3) | rt))
        else:
            assert 0 <= imm <= 4095
            self.raw(struct.pack("<HH", 0xF880 | rn, (rt << 12) | imm))

    def strb_idx(self, rt: int, rn: int, rm: int) -> None:
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7:
            self.raw(struct.pack("<H", 0x5400 | (rm << 6) | (rn << 3) | rt))
        else:
            self.raw(struct.pack("<HH", 0xF800 | rn, (rt << 12) | rm))

    def ldrh_i(self, rt: int, rn: int, off: int = 0) -> None:
        assert (off & 1) == 0
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 62:
            self.raw(struct.pack("<H", 0x8800 | ((off >> 1) << 6) | (rn << 3) | rt))
        else:
            assert 0 <= off <= 4095
            self.raw(struct.pack("<HH", 0xF8B0 | rn, (rt << 12) | off))

    def strh_i(self, rt: int, rn: int, off: int = 0) -> None:
        assert (off & 1) == 0
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 62:
            self.raw(struct.pack("<H", 0x8000 | ((off >> 1) << 6) | (rn << 3) | rt))
        else:
            assert 0 <= off <= 4095
            self.raw(struct.pack("<HH", 0xF8A0 | rn, (rt << 12) | off))

    def ldrh_idx2(self, rt: int, rn: int, rm: int) -> None:
        self.raw(struct.pack("<HH", 0xF830 | (rn & 0xF), ((rt & 0xF) << 12) | 0x0010 | (rm & 0xF)))

    def ldr_i(self, rt: int, rn: int, off: int = 0) -> None:
        assert (off & 3) == 0
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 124:
            self.raw(struct.pack("<H", 0x6800 | ((off >> 2) << 6) | (rn << 3) | rt))
        else:
            assert 0 <= off <= 4095
            self.raw(struct.pack("<HH", 0xF8D0 | rn, (rt << 12) | off))

    def str_i(self, rt: int, rn: int, off: int = 0) -> None:
        assert (off & 3) == 0
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 124:
            self.raw(struct.pack("<H", 0x6000 | ((off >> 2) << 6) | (rn << 3) | rt))
        else:
            assert 0 <= off <= 4095
            self.raw(struct.pack("<HH", 0xF8C0 | rn, (rt << 12) | off))

    def ldr_idx(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x5800 | (rm << 6) | (rn << 3) | rt))

    def str_idx(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x5000 | (rm << 6) | (rn << 3) | rt))

    def ldr_idx4(self, rt: int, rn: int, rm: int) -> None:
        """Thumb-2 `LDR.W Rt, [Rn, Rm, LSL #2]` (T2)."""
        self.raw(struct.pack("<HH", 0xF850 | (rn & 0xF), ((rt & 0xF) << 12) | 0x0020 | (rm & 0xF)))

    def str_idx4(self, rt: int, rn: int, rm: int) -> None:
        """Thumb-2 `STR.W Rt, [Rn, Rm, LSL #2]` (T2)."""
        self.raw(struct.pack("<HH", 0xF840 | (rn & 0xF), ((rt & 0xF) << 12) | 0x0020 | (rm & 0xF)))

    def ldrsh_i(self, rt: int, rn: int, off: int = 0) -> None:
        """Thumb-2 `LDRSH.W Rt, [Rn, #off]` (T1)."""
        assert 0 <= off <= 4095
        self.raw(struct.pack("<HH", 0xF9B0 | (rn & 0xF), ((rt & 0xF) << 12) | off))

    def add_sp_to(self, rd: int, imm: int) -> None:
        """Thumb-1 `ADD Rd, SP, #imm` (imm = 0..1020, 4B aligned)."""
        assert 0 <= rd <= 7 and (imm & 3) == 0 and 0 <= imm <= 1020
        self.raw(struct.pack("<H", 0xA800 | (rd << 8) | (imm >> 2)))

    def sub_sp(self, imm: int) -> None:
        assert (imm & 3) == 0 and 0 <= imm <= 508
        self.raw(struct.pack("<H", 0xB080 | (imm >> 2)))

    def add_sp(self, imm: int) -> None:
        assert (imm & 3) == 0 and 0 <= imm <= 508
        self.raw(struct.pack("<H", 0xB000 | (imm >> 2)))

    def str_sp(self, rt: int, off: int = 0) -> None:
        assert 0 <= rt <= 7 and (off & 3) == 0 and 0 <= off <= 1020
        self.raw(struct.pack("<H", 0x9000 | (rt << 8) | (off >> 2)))

    def ldr_sp(self, rt: int, off: int = 0) -> None:
        assert 0 <= rt <= 7 and (off & 3) == 0 and 0 <= off <= 1020
        self.raw(struct.pack("<H", 0x9800 | (rt << 8) | (off >> 2)))

    def push(self, regs: list[int], lr: bool = False) -> None:
        if any(r >= 8 for r in regs):
            mask = sum(1 << r for r in regs) | (0x4000 if lr else 0)
            self.raw(struct.pack("<HH", 0xE92D, mask))
        else:
            mask = sum(1 << r for r in regs) | (0x100 if lr else 0)
            self.raw(struct.pack("<H", 0xB400 | mask))

    def pop(self, regs: list[int], pc: bool = False, lr: bool = False) -> None:
        assert not (pc and lr)
        if any(r >= 8 for r in regs) or lr:
            mask = sum(1 << r for r in regs) | (0x8000 if pc else 0) | (0x4000 if lr else 0)
            self.raw(struct.pack("<HH", 0xE8BD, mask))
        else:
            mask = sum(1 << r for r in regs) | (0x100 if pc else 0)
            self.raw(struct.pack("<H", 0xBC00 | mask))

    def bx_lr(self) -> None:
        self.raw(b"\x70\x47")

    def b16(self, target) -> None:
        self.ops.append(("b16", (target,)))

    def b(self, target) -> None:
        self.ops.append(("b", (target,)))

    def bl(self, target) -> None:
        self.ops.append(("bl", (target,)))

    def bcc16(self, cond_name: str, target) -> None:
        self.ops.append(("bcc16", (_COND[cond_name], target)))

    def bcc(self, cond_name: str, target) -> None:
        self.ops.append(("bcc", (_COND[cond_name], target)))

    def build(self) -> tuple[bytes, dict[str, int]]:
        cur = self.base_va
        self.labels = {}
        for kind, args in self.ops:
            if kind == "label":
                name = args[0]
                if name in self.labels:
                    raise ValueError("重复标签: %s" % name)
                self.labels[name] = cur
            elif kind == "raw":
                cur += len(args[0])
            elif kind == "align":
                n = args[0]
                cur = (cur + n - 1) & ~(n - 1)
            elif kind == "ldr_lit":
                cur += 4 if self.wide_lit else 2
            elif kind in ("b16", "bcc16"):
                cur += 2
            elif kind in ("b", "bl", "bcc", "adr"):
                cur += 4
            elif kind == "mov_sym_thumb":
                cur += 8
            else:
                raise ValueError("未知汇编指令: %s" % kind)

        # 尾部 4 字节对齐字面量池
        pool_start = (cur + 3) & ~3
        pool_map: dict[int, int] = {}
        pcur = pool_start
        for v in self._pool:
            pool_map[v] = pcur
            pcur += 4

        total_end = pcur
        if total_end > self.end_va:
            raise ValueError(
                "代码洞溢出: 0x%08X..0x%08X 需要 %d B，上限 %d B (超出 %d B)"
                % (self.base_va, self.end_va, total_end - self.base_va,
                   self.end_va - self.base_va, total_end - self.end_va)
            )

        out = bytearray()

        def resolve(tgt) -> int:
            return self.labels[tgt] if isinstance(tgt, str) else int(tgt)

        for kind, args in self.ops:
            pc = self.base_va + len(out)
            if kind == "label":
                assert pc == self.labels[args[0]]
            elif kind == "raw":
                out.extend(args[0])
            elif kind == "align":
                n = args[0]
                pad = ((pc + n - 1) & ~(n - 1)) - pc
                if pad:
                    out.extend(b"\x00" * pad)
            elif kind == "ldr_lit":
                rt, val = args
                if self.wide_lit:
                    pc4 = (pc + 4) & ~3
                    diff = pool_map[val] - pc4
                    if not (0 <= diff <= 4095):
                        raise ValueError("LDR.W PC-rel 越界: r%d 0x%08X -> 0x%08X (diff=%d)" % (rt, pc, pool_map[val], diff))
                    out.extend(struct.pack("<HH", 0xF8DF, ((rt & 0xF) << 12) | diff))
                else:
                    out.extend(t16_ldr_pc(rt, pc, pool_map[val]))
            elif kind == "adr":
                rt, sym = args
                tgt = self.labels[sym]
                pc4 = (pc + 4) & ~3
                diff = tgt - pc4
                if diff >= 0:
                    assert diff <= 4095, "ADR.W 正偏移越界: %d" % diff
                    out.extend(t32_addw(rt, 15, diff))
                else:
                    diff = -diff
                    assert diff <= 4095, "ADR.W 负偏移越界: -%d" % diff
                    i = (diff >> 11) & 1
                    imm3 = (diff >> 8) & 7
                    imm8 = diff & 0xFF
                    out.extend(struct.pack("<HH", 0xF2AF | (i << 10), (imm3 << 12) | (rt << 8) | imm8))
            elif kind == "mov_sym_thumb":
                rd, sym = args
                val = self.labels[sym] | 1
                out.extend(t32_movw(rd, val & 0xFFFF))
                out.extend(t32_movt(rd, (val >> 16) & 0xFFFF))
            elif kind == "b16":
                out.extend(t16_b(pc, resolve(args[0])))
            elif kind == "b":
                out.extend(t32_bw(pc, resolve(args[0])))
            elif kind == "bl":
                out.extend(t32_bl(pc, resolve(args[0])))
            elif kind == "bcc16":
                out.extend(t16_bcc(args[0], pc, resolve(args[1])))
            elif kind == "bcc":
                out.extend(t32_bcc_w(args[0], pc, resolve(args[1])))

        # 对齐到字面量池并写出字面量
        while self.base_va + len(out) < pool_start:
            out.append(0x00)
        for v in self._pool:
            out.extend(struct.pack("<I", v))

        assert self.base_va + len(out) == total_end
        return bytes(out), self.labels

    def build_segments(self) -> tuple[list[tuple[int, bytes]], dict[str, int]]:
        """分段构建：每段独立对齐尾部字面量池，支持不连续多块 0xFF 洞穴。"""
        if not self.multi_seg and len(self._segs) == 1:
            blob, lbls = self.build()
            return [(self.base_va, blob)], lbls

        seg_idx = 0
        cur = self._segs[0][0]
        seg_code_end: dict[int, int] = {}
        self.labels = {}
        for kind, args in self.ops:
            if kind == "segment":
                seg_code_end[seg_idx] = cur
                seg_idx, cur, _ = args
            elif kind == "label":
                name = args[0]
                if name in self.labels:
                    raise ValueError("重复标签: %s" % name)
                self.labels[name] = cur
            elif kind == "raw":
                cur += len(args[0])
            elif kind == "align":
                n = args[0]
                cur = (cur + n - 1) & ~(n - 1)
            elif kind == "ldr_lit":
                cur += 4 if self.wide_lit else 2
            elif kind in ("b16", "bcc16"):
                cur += 2
            elif kind in ("b", "bl", "bcc"):
                cur += 4
            elif kind in ("adr", "mov_sym_thumb"):
                cur += 8
            else:
                raise ValueError("未知汇编指令: %s" % kind)
        seg_code_end[seg_idx] = cur

        seg_pool_start: dict[int, int] = {}
        seg_pool_maps: dict[int, dict[int, int]] = {}
        seg_total_end: dict[int, int] = {}
        for si, (s_base, s_end) in enumerate(self._segs):
            ce = seg_code_end.get(si, s_base)
            ps = (ce + 3) & ~3
            seg_pool_start[si] = ps
            pmap: dict[int, int] = {}
            pcur = ps
            for v in self._seg_pools[si]:
                pmap[v] = pcur
                pcur += 4
            seg_pool_maps[si] = pmap
            seg_total_end[si] = pcur
            if pcur > s_end:
                raise ValueError(
                    "分段代码洞 #%d 溢出: 0x%08X..0x%08X 需要 %d B，上限 %d B (超出 %d B)"
                    % (si, s_base, s_end, pcur - s_base, s_end - s_base, pcur - s_end)
                )

        seg_outs: list[bytearray] = [bytearray() for _ in self._segs]

        def resolve(tgt) -> int:
            return self.labels[tgt] if isinstance(tgt, str) else int(tgt)

        si = 0
        for kind, args in self.ops:
            if kind == "segment":
                si = args[0]
                continue
            s_base = self._segs[si][0]
            out = seg_outs[si]
            pc = s_base + len(out)
            if kind == "label":
                assert pc == self.labels[args[0]]
            elif kind == "raw":
                out.extend(args[0])
            elif kind == "align":
                n = args[0]
                pad = ((pc + n - 1) & ~(n - 1)) - pc
                if pad:
                    out.extend(b"\x00" * pad)
            elif kind == "ldr_lit":
                rt, val = args
                pva = seg_pool_maps[si][val]
                if self.wide_lit:
                    pc4 = (pc + 4) & ~3
                    diff = pva - pc4
                    if not (0 <= diff <= 4095):
                        raise ValueError("LDR.W PC-rel 越界: seg#%d r%d 0x%08X -> 0x%08X (diff=%d)" % (si, rt, pc, pva, diff))
                    out.extend(struct.pack("<HH", 0xF8DF, ((rt & 0xF) << 12) | diff))
                else:
                    out.extend(t16_ldr_pc(rt, pc, pva))
            elif kind == "adr":
                rt, sym = args
                val = self.labels[sym]
                out.extend(t32_movw(rt, val & 0xFFFF))
                out.extend(t32_movt(rt, (val >> 16) & 0xFFFF))
            elif kind == "mov_sym_thumb":
                rd, sym = args
                val = self.labels[sym] | 1
                out.extend(t32_movw(rd, val & 0xFFFF))
                out.extend(t32_movt(rd, (val >> 16) & 0xFFFF))
            elif kind == "b16":
                out.extend(t16_b(pc, resolve(args[0])))
            elif kind == "b":
                out.extend(t32_bw(pc, resolve(args[0])))
            elif kind == "bl":
                out.extend(t32_bl(pc, resolve(args[0])))
            elif kind == "bcc16":
                out.extend(t16_bcc(args[0], pc, resolve(args[1])))
            elif kind == "bcc":
                out.extend(t32_bcc_w(args[0], pc, resolve(args[1])))

        result: list[tuple[int, bytes]] = []
        for si, (s_base, _) in enumerate(self._segs):
            out = seg_outs[si]
            while s_base + len(out) < seg_pool_start[si]:
                out.append(0x00)
            for v in self._seg_pools[si]:
                out.extend(struct.pack("<I", v))
            assert s_base + len(out) == seg_total_end[si]
            if out:
                result.append((s_base, bytes(out)))
        return result, self.labels


# ==============================================================================
# 2. 数据结构声明
# ==============================================================================

@dataclass(frozen=True)
class ProIISyncFn:
    """Pro II 影室灯 88 B 原位改写同步字函数描述。"""
    label: str
    fn_va: int
    strobe_va: int
    write_reg_va: int
    delay_va: int
    orig_hex: str


@dataclass(frozen=True)
class MaskGate:
    """Pro II 影室灯 Mask 交替跳过门限（cbz -> b）。"""
    cbz_va: int
    orig_2b: bytes
    target_va: int
    desc: str


@dataclass(frozen=True)
class ProIIExtSpec:
    """Pro II 影室灯全功能增强规格（1/1024 + 1.1/1 + 彩屏 KEY + LED 闪光模式）。"""
    # 启动零初始化
    reset_main_lit_va: int
    # 代码洞回收：重复品牌脉冲函数 + M91（TTL101[10:] == M91）
    dedup_fns: tuple[tuple[int, int], ...]    # ((fn_va, ttl_bias), ...)，最后一项保留共享主体
    dedup_span: int                           # 每个重复函数总跨度（含尾部字面量池）
    dedup_ttl_cmp_va: int                     # dedup_fns[-1] 内 `cmp r0, #bias` (8 B 序列起点)
    dedup_ttl_cmp_orig8: bytes
    pulse_m_hooks: tuple[tuple[int, bytes], ...]  # 所有活脉冲函数 M 档查表挂钩 (hook_va, orig_bytes)
    pulse_tbl_reg: int                        # M 档查表基址寄存器（ad300/600=5, ad400=2, ad600bm=3）
    pulse_is_bm: bool                         # ad600bm 无 Color 档，4 B ldrh 挂钩
    sub_b6_sites: tuple[int, ...]             # ad300/600: `sub.w r5, r4, #0xb6` -> `addw r5, r4, #diff`
    m91_va: int                               # 182 B M91 回收洞
    m91_lit_vas: tuple[int, ...]              # 指向 M91 的字面量池 VA -> 重定向到 ttl101_va + 20
    ttl101_va: int
    color91_va: int                           # 0 on ad600bm
    hss_add_b6_sites: tuple[tuple[int, bytes, int], ...] = ()  # ad600bm: (va, orig4, dst_reg) -> bl hss_base
    extra_dedup_caves: tuple[tuple[int, int, int], ...] = ()   # 逐字节完全相同的重复函数去重 (dup_va, keep_va, span)
    rev0_m91_lit_va: int = 0                  # ad400 Rev0_M91 字面量重定向 -> rev0_ttl101_va + 20
    rev0_ttl101_va: int = 0
    # scale_igbt 与 duration_fn (t0.1)
    scale_igbt_fn_va: int = 0
    scale_igbt_clamp_va: int = 0
    scale_igbt_orig_clamp: int = 0x2134
    scale_igbt_od_clamp: int = 0x36B0
    dur_fn_va: int = 0
    dur_ldrh_va: int = 0                      # `ldrh.w r2, [r0, r2, lsl #1]` (4 B)
    # 功率 RAM / RX / EEP / 旋钮
    mpwr_ram: int = 0
    mode_ram: int = 0
    rx_eep_5a_sites: tuple[tuple[int, bytes, bytes], ...] = ()
    dial_kind: str = ""                       # "ad300", "ad400", "ad600", "ad600bm"
    dial_ccw_fine_va: int = 0
    dial_ccw_fine_orig: bytes = b""
    dial_ccw_fine_done_va: int = 0
    dial_cw_fine_va: int = 0
    dial_cw_fine_orig: bytes = b""
    dial_cw_fine_done_va: int = 0
    dial_ccw_coarse_va: int = 0
    dial_ccw_coarse_orig: bytes = b""
    dial_ccw_coarse_done_va: int = 0
    dial_cw_coarse_va: int = 0
    dial_cw_coarse_orig: bytes = b""
    dial_cw_coarse_done_va: int = 0
    # fmt_power 显示与字库
    fmtp_fn_va: int = 0
    fmtp_hook_va: int = 0
    fmtp_orig8: bytes = b""
    fmtp_ret_va: int = 0
    font1_lit_va: int = 0
    font1_orig_va: int = 0
    font27_va: int = 0
    snprintf_va: int = 0
    lv_label_set_text_va: int = 0
    lv_obj_add_flag_va: int = 0
    lv_obj_clear_flag_va: int = 0
    # 主界面状态栏 KEY 徽标 (ui_redesign)
    home_mask_bl_va: int = 0
    home_mask_orig4: bytes = b""
    lv_label_create_va: int = 0
    lv_set_text_font_va: int = 0
    lv_set_text_color_va: int = 0
    lv_color_hex_va: int = 0
    lv_obj_align_va: int = 0
    font_ascii_va: int = 0
    # LED 造型灯闪光模式 (led_flash_mode)
    cfn_model_max_va: int = 0
    eep_model_cmp_va: int = 0
    eep_model_orig2: bytes = b""
    mmod_cn_va: int = 0
    mmod_cn_orig: bytes = b""
    mmod_cn_reg: int = 5                      # `ldrb r0, [r?, #4]` 中的基址寄存器
    mmod_cn_str_flash: int = 0                # 固件自带 "闪光\0" VA
    mmod_cn_str_inter: int = 0                # 原版 "闪灭\0" VA
    mmod_cn_str_cont: int = 0                 # 原版 "持续\0" VA
    mmod_en_va: int = 0
    mmod_en_orig: bytes = b""
    mmod_en_str_inter: int = 0                # 原版 "Inter\0" VA
    mmod_en_str_cont: int = 0                 # 原版 "Cont\0" VA
    mtask_fn_va: int = 0
    mtask_gate_va: int = 0
    mtask_gate_orig: bytes = b""
    mtask_poff_va: int = 0
    mtask_cont_va: int = 0
    mtask_is_bm: bool = False
    mtask_prop_va: int = 0
    mtask_prop_orig4: bytes = b""
    trig_sites: tuple[tuple[int, bytes, int], ...] = ()  # (cmp_va, orig8, skip_va)
    poff_va: int = 0
    spwm_va: int = 0
    supp_ram: int = 0
    mod_on_ram: int = 0
    mod_state_ram: int = 0
    target_pct_off: int = 7
    ct_ram: int = 0                           # ad300/400/600: 色温 RAM；ad600bm: 101 B PWM 表地址
    led_gpio_fn: int = 0
    led_gpio_port: int = 0
    led_gpio_pin: int = 0
    # 安全禁改锚点（验证 HV 高压控制与前置色灯原封不动）
    untouched_anchors: tuple[tuple[int, bytes, str], ...] = ()
    # --- V9.1.2 独立第 16 行 KEY 菜单 + 抗重放 + 1/1024 动态缩小字库 + RF 0xFE ---
    ch_off: int = 0x11
    ver_vas: tuple[int, ...] = ()
    ver_orig8: bytes = b""
    dup_clusters: tuple[tuple[int, int, int], ...] = ()  # ((keep_va, count, stride), ...)
    font_giant_va: int = 0
    font_39_va: int = 0
    font_cn_va: int = 0
    font_en_va: int = 0
    lv_get_glyph_dsc_va: int = 0
    lv_get_glyph_dsc_fmt_va: int = 0
    lv_get_bitmap_fmt_va: int = 0
    # 独立 16 行菜单
    menu_sb: int = 0
    menu_cur_ram: int = 0
    menu_refresh_va: int = 0
    dial_max_va: int = 0
    set_d0_va: int = 0
    set_d0_orig6: bytes = b""
    set_done_va: int = 0
    row14_va: int = 0
    row14_orig12: bytes = b""
    row15_y: int = 0
    row_w: int = 0
    row_h: int = 0
    menu_parent_sp: int = 0x24
    box_create_va: int = 0
    lbl_create_va: int = 0
    style_bg_col_va: int = 0
    style_bg_opa_va: int = 0
    style_rad_va: int = 0
    style_b_opa_va: int = 0
    style_b_col_va: int = 0
    style_b_w_va: int = 0
    scroll_to_view_va: int = 0
    mc_bclr_va: int = 0
    mtask_bclr_va: int = 0
    mref_pop_va: int = 0
    mref_pop_orig6: bytes = b""
    mtask_chk_va: int = 0
    mtask_chk_orig6: bytes = b""
    mtask_chk_kind: str = ""                 # "ad300", "cbz2", "cbz1"
    # EEPROM 持久化 + 恢复出厂
    eep_pack_va: int = 0
    eep_pack_orig4: bytes = b""
    eep_dirty_va: int = 0
    eep_dirty_orig6: bytes = b""
    eep_load_va: int = 0
    eep_load_orig: bytes = b""
    eep_load_reg: int = 0                    # 存放 eep_buf 指针的寄存器编号
    fac_rst_va: int = 0
    fac_rst_orig4: bytes = b""
    # 主屏状态栏独立徽标 (保留原版 Mask 图标)
    home_create_img_va: int = 0
    href_hook_va: int = 0
    href_orig4: bytes = b""
    href_x_off: int = 8
    # RF 0xA9 0xFE (1.1/1) + 传统 1/3 档清 OD11 + RF1 轮询
    rf_a9_va: int = 0
    rf_a9_orig4: bytes = b""
    rf_a9_ff_va: int = 0
    rf_leg_va: int = 0
    rf_leg_orig4: bytes = b""
    rf1_poll_va: int = 0
    rf1_poll_orig4: bytes = b""
    rf1_cache_off: int = 4
    # RF2 抗重放 CC2500 挂钩
    rf2_wb_va: int = 0
    rf2_setch_va: int = 0
    rf2_ftbl_va: int = 0
    rf2_read_rx_va: int = 0
    rf2_rx_call_va: int = 0
    rf2_rx_buf: int = 0
    rf2_1a_va: int = 0
    rf2_1a_orig6: bytes = b""
    rf2_1a_reg: int = 6
    rf2_1a_blind_va: int = 0


@dataclass(frozen=True)
class ProIIStudioSpec:
    """AD300ProII / AD400ProII / AD600ProII / AD600BMII 家族规格。"""
    device_id: str
    model: str
    version: str
    file_size: int
    file_sha256: str
    settings_addr: int
    id_off: int
    mask_off: int
    cache_off: int
    rf_state_addr: int
    sync1: ProIISyncFn
    sync2: ProIISyncFn
    poll_hook_va: int
    poll_orig_4b: bytes
    poll_nop_va: int | None
    poll_nop_orig_2b: bytes | None
    mask_gates: tuple[MaskGate, ...]
    power_note: str
    ext: ProIIExtSpec | None = None
    poll_base_reg: int = 6
    poll_strb_va: int | None = None


@dataclass(frozen=True)
class SyncSite10:
    """iT30Pro / iT32 两处 10 B `MOVW #0xC368 + ADDS + UDIV` 补丁点。"""
    fn: int
    movw: int
    resume: int
    orig10: bytes
    pre_bl: int | None = None


@dataclass(frozen=True)
class X5SubSpec:
    """iT32 内嵌 X5 Cortex-M0 磁吸热靴子固件同步字规格。"""
    name: str
    file_off: int               # 在 iT32 payload 内的偏移（如 0x0A0000）
    sub_len: int                # 子固件分区跨度
    fn_va: int                  # 子固件虚拟地址（基址 0x08002000）
    div_va: int                 # __aeabi_uidiv
    write_reg_va: int           # CC2500_WriteReg(reg, val)
    delay_va: int               # delay_us(n)
    orig_fn_56_hex: str         # 原版 56 B 同步字函数
    cmp63_va: int               # Flash 加载范围检查 `cmp r1, #0x63`
    cmp63_orig: bytes = b"\x63\x29"
    sub_base: int = 0x08002000


@dataclass(frozen=True)
class ITSonyGuardSpec:
    """Sony MI 热靴协议防越界钳位与回波保护规格（iT30Pro-S / iT32 / iT32_WZ）。"""
    tx_d1_va: int
    n_groups: int
    brand_ram: int                  # 0=纯Sony机型(iT30Pro-S); 0x200000BC=iT32/iT32_WZ(仅==3即X5-S生效)
    multi_ram: int
    rx_multi_va: int
    rx_multi_orig: bytes
    rx_multi_buf_reg: int
    rx_multi_st_reg: int
    # iT30Pro-S 架构（共用单写回点 + 无线分组写回点）
    rx_m_store_va: int = 0
    rx_m_store_orig4: bytes = b""
    rx_m_done_va: int = 0
    rx_m_hi_va: int = 0
    rx_grp_va: int = 0
    rx_grp_orig: bytes = b""
    # iT32 / iT32_WZ 多卡口分支架构
    rx_m_b5_va: int = 0
    rx_m_b3_oncam_va: int = 0
    rx_m_b3_grpa_va: int = 0
    rx_grp_chain_va: int = 0
    rx_grp_chain_orig4: bytes = b""
    rx_grp_chain_orig_tgt: int = 0
    rx_grp_chain_resume: int = 0
    tx_d1_orig6: bytes = bytes.fromhex("d1208df81700")
    rx_oncam_chain_va: int = 0
    rx_oncam_chain_orig4: bytes = b""
    rx_oncam_chain_orig_tgt: int = 0
    rx_oncam_chain_resume: int = 0
    rx_grp_raw_va: int = 0
    rx_oncam_raw_va: int = 0
    grp_mpwr_ram: int = 0           # 0 -> 使用 ext.mpwr_ram；iT32 PR#3 为 CCM RAM 0x1000FF20


@dataclass(frozen=True)
class ITExtSpec:
    """iT30Pro×6 与 iT32×2 全功能增强规格（1/1024 + 1.1/1 + 彩屏 KEY + 触屏快捷操作）。"""
    reset_main_lit_va: int
    ext_cave_va: int            # 位于 spec.cave_addr + 0xC0 的大块 0xFF 洞
    ext_cave_size: int
    # 功率步进与上限
    step_m_va: int
    step_m_orig4: bytes
    mpwr_ram: int
    mode_ram: int
    hss_ram: int
    cl46_sites: tuple[int, ...]
    slider_sync_46_va: int
    # 脉冲查表与 Vcap 钳位
    mp_sites: tuple[tuple[int, bytes, int, int, int], ...]  # (ldrh_va, orig4, rb, rt, ri)
    vcap_clamp_va: int          # 14 B clamp 区间起点 (`movw r1, #0x157c ... uxthlo`)
    vcap_clamp_orig14: bytes
    vcap_clamp_dst_reg: int     # 0 (C/N/iT32) or 1 (S/F/O/L)
    scale_igbt_fn_va: int       # 非 0 仅 iT32/iT32_WZ（独立 scale_igbt 函数）
    low20_pulses: tuple[int, ...]  # 20 项单调安全低脉宽表（idx 0 = 1/1024 .. idx 19 = 1/256-0.1）
    # fmt_MTX / fmt_RX 功率显示
    mtx_hook_va: int
    mtx_orig6: bytes
    mtx_done_va: int
    rx_hook_va: int
    rx_orig6: bytes
    rx_done_va: int
    dec_flag_off: int
    # 状态栏与触屏 LVGL API
    sbar_va: int
    sbar_callers: tuple[int, ...]
    lv_label_create_va: int
    lv_label_set_text_va: int
    lv_label_set_text_fmt_va: int
    lv_set_text_font_va: int
    lv_set_text_color_va: int
    lv_color_hex_va: int
    lv_obj_align_va: int
    lv_obj_add_flag_va: int
    lv_obj_add_event_cb_va: int
    lv_event_get_code_va: int
    font17_va: int
    # === v9.1.2 全功能扩展字段（独立 KEY+隐藏光控 菜单 / 16分组 / RF 0xA9 / 抗重放 TX+RX / 动态缩字） ===
    ver_en_va: int = 0
    ver_cn_va: int = 0
    lv_get_glyph_dsc_va: int = 0
    lv_get_glyph_dsc_fmt_va: int = 0
    lv_get_bitmap_fmt_va: int = 0
    lv_obj_clear_flag_va: int = 0
    lv_obj_get_child_va: int = 0
    lv_obj_scroll_to_view_va: int = 0
    lv_set_bg_color_va: int = 0
    font_33_va: int = 0
    font_grp20_va: int = 0
    font_menu24_va: int = 0
    mtx_cl46_va: int = 0
    mtx_dec_font_va: int = 0
    rx_cl46_va: int = 0
    rx_dec_font_va: int = 0
    # Settings 轮播扩展 N -> N+2 (KEY + 隐藏光控)
    car_n_items: int = 0              # iT30Pro=11/12, iT32=-1 (动态读 [car_cnt_ram])
    car_cnt_ram: int = 0
    cur_setting_ram: int = 0
    car_page_reg: int = 4             # r4 on iT30Pro, r5 on iT32
    car_cont_off: int = 0xD0
    car_spacer_off: int = 0xC8
    car_tile_lbl_off: int = 0xCC
    car_before_spacer_va: int = 0
    car_create_tile_va: int = 0
    car_hook_after_create_va: int = 0
    car_scroll_restore_va: int = 0
    car_focus_restore_va: int = 0     # 仅 iT32
    car_restore_clamp_va: int = 0     # 仅 iT32
    car_snap_clamp_va: int = 0
    car_click_miss_va: int = 0
    car_click_match_va: int = 0
    car_click_same_va: int = 0
    car_click_done_va: int = 0
    car_title_fn_va: int = 0
    car_title_settings_ram: int = 0
    car_title_ui_ram: int = 0
    lang_idx_ram: int = 0             # iT32 从 RAM 读取动态索引
    lang_off: int = 9                 # iT30Pro C/S 固定 +9，N/F/O/L 固定 +8
    photocell_car_idx: int = -1       # iT30Pro 固定索引, iT32=-1 (读 [photocell_idx_ram])
    photocell_idx_ram: int = 0
    photocell_ram: int = 0
    # EEPROM 持久化 + 恢复出厂 (叶安全 B.W)
    eep_pack_tail_va: int = 0
    eep_pack_tail_orig6: bytes = b""
    eep_slot_nibble: bool = False     # True on it30pros / it32 / it32_wz (高半字节)
    eep_unpack_va: int = 0
    eep_unpack_orig4: bytes = b""
    eep_load_pop_va: int = 0
    eep_load_pop_orig4: bytes = b""
    fac_rst_pop_va: int = 0
    fac_rst_pop_orig4: bytes = b""
    eep_ctrl_ram: int = 0
    eep_dirty_off: int = 3
    eep_load_wire_va: int = 0
    eep_load_wire_orig10: bytes = b""
    mode_apply_wire_va: int = 0
    # 全路径 0x46 -> 0x64 钳位 + RF 0xA9 TX/RX 1/1024 & 1.1/1
    san_46_vas: tuple[int, ...] = ()
    san_mov46_va: int = 0
    eep_san_46_vas: tuple[int, ...] = ()
    eep_tail_46_vas: tuple[int, ...] = ()
    tcm_46_vas: tuple[int, ...] = ()
    a9_rx_entry_va: int = 0
    send_a9_vas: tuple[int, ...] = ()
    # 16 分组 (A..F, 0..9; wire 0x00..0x0F, ALL=0x50)
    rx_grp_ram: int = 0
    rx_grp_base: int = 0              # 0=C, 1=N/S/F/O/L, -1=iT32 动态 [brand_off_ram]
    brand_off_ram: int = 0
    grp_upd_chk_va: int = 0
    grp_crt_chk_va: int = 0
    grp_font_lit_va: int = 0
    grp_font_orig_va: int = 0
    grp_dial_dec_va: int = 0
    grp_dial_dec_ret_va: int = 0
    grp_dial_inc_va: int = 0
    grp_dial_inc_ret_va: int = 0
    # CC2500 抗重放 (TX + RX)
    set_ch_va: int = 0
    ftbl_f2: int = 0
    ftbl_f1: int = 0
    ftbl_f0: int = 0
    rx_1a_va: int = 0
    rx_read_va: int = 0
    spi_rx_va: int = 0
    tx4_ldbuf_va: int = 0
    tx_buf_ram: int = 0
    tx4_dly_va: int = 0
    tx4_v2_ldbuf_va: int = 0
    tx4_v2_dly_va: int = 0
    # 可选次级代码洞（仅 it30pros 空间裕量扩展时自动启用）
    aux_cave_va: int = 0
    aux_cave_size: int = 0
    cl46_loop_sites: tuple[tuple[int, str, str], ...] = ()
    od11_loop_sites: tuple[tuple[int, str, str], ...] = ()
    # Sony MI 热靴防越界钳位与回波保护（iT30Pro-S / iT32 / iT32_WZ）
    sony_guard: ITSonyGuardSpec | None = None
    # 可选分段主扩展洞穴（(va, size), ...），用于主 Flash 无单一大块连续 0xFF 时（如 T.hiery iT32 mounted-idle）
    ext_cave_segs: tuple[tuple[int, int], ...] = ()
    # 跳过本引擎 0xE0..0xE5 注入（当社区基线已原生内置 Direct EV TTL 接收引擎时）
    skip_nttl: bool = False
    large_glyphs: bool = False  # LV_FONT_FMT_TXT_LARGE, 16-byte records on iT32.


@dataclass(frozen=True)
class IT30ProSpec:
    """iT30Pro（C/N/S/F/O/L）与 iT32（标准/王者）统一规格。"""
    device_id: str
    model: str
    version: str
    file_size: int
    payload_size: int
    file_sha256: str
    payload_sha256: str
    embedded_name: str
    s1: SyncSite10
    s2: SyncSite10
    write_reg: int
    delay_us: int
    cs_wait: int
    strobe: int
    post_fn: int
    settings_addr: int
    dist_idx_addr: int | None       # None -> iT30Pro 固定 settings[0]；非 None -> iT32 动态索引
    pa_setter_fn: int
    pa_cbz_va: int
    pa_cbz_target: int
    poll_tx_va: int
    poll_rx_va: int
    poll_orig_4b: bytes
    poll_base_reg: int              # 6 (r6) for iT30Pro; 7 (r7) for iT32
    poll_cache_off: int             # 0x0A for iT30Pro; 0x0B for iT32
    poll_mode_off: int              # 0x15 for iT30Pro; 0x17 for iT32
    rf_state_addr: int
    cave_addr: int
    power_note: str
    # iT32 专属：磁吸 pogo-pin 同步 + 7 份内嵌 X5 子固件
    pogo_id_va: int | None = None
    pogo_id_orig: bytes | None = None
    id_ram_addr: int | None = None
    x5_subs: tuple[X5SubSpec, ...] = ()
    ext: ITExtSpec | None = None


# ==============================================================================
# 3. 私有密钥核心机器码构造器（完整保留原有逻辑）
# ==============================================================================

def build_proii_sync_fn(spec: ProIIStudioSpec, fn: ProIISyncFn, key: int) -> bytes:
    """为 Pro II 影室灯原位重建 88 B 同步字函数，100% 保留 SIDLE/SCAL/SFRX/SRX 时序。"""
    va = fn.fn_va
    assert (va & 3) == 0, "fn_va 必须 4 字节对齐"
    lit_va = va + 0x54
    orig_branch_va = va + 0x18
    write_sync_va = va + 0x22

    code = bytearray()
    code += bytes.fromhex("10b5")                              # +00: push {r4, lr}
    code += bytes.fromhex("0446")                              # +02: mov  r4, r0 (ID)
    code += bytes.fromhex("3620")                              # +04: movs r0, #0x36 (SIDLE)
    code += t32_bl(va + len(code), fn.strobe_va)               # +06: bl   strobe
    code += t16_ldr_pc(3, va + len(code), lit_va)              # +0A: ldr  r3, [pc, #0x48] -> settings
    code += t16_ldrb_imm(3, 3, spec.mask_off)                  # +0C: ldrb r3, [r3, #mask_off]
    code += t16_cbz(3, va + len(code), orig_branch_va)         # +0E: cbz  r3, orig (+0x18)
    code += t32_movw(0, key)                                   # +10: movw r0, #KEY
    code += t16_eors(4, 0)                                     # +14: eors r4, r0 (KEY ^ ID)
    code += t16_b(va + len(code), write_sync_va)               # +16: b    write_sync (+0x22)
    assert va + len(code) == orig_branch_va
    code += t32_movw(0, common.ID_NUMERATOR)                   # +18: movw r0, #0xC368
    code += bytes.fromhex("641c")                              # +1C: adds r4, r4, #1
    code += bytes.fromhex("b0fbf4f4")                          # +1E: udiv r4, r0, r4
    assert va + len(code) == write_sync_va
    code += bytes.fromhex("210a")                              # +22: lsrs r1, r4, #8
    code += bytes.fromhex("0420")                              # +24: movs r0, #4 (SYNC1)
    code += t32_bl(va + len(code), fn.write_reg_va)            # +26: bl   write_reg
    code += bytes.fromhex("e1b2")                              # +2A: uxtb r1, r4
    code += bytes.fromhex("0520")                              # +2C: movs r0, #5 (SYNC0)
    code += t32_bl(va + len(code), fn.write_reg_va)            # +2E: bl   write_reg
    code += bytes.fromhex("1420")                              # +32: movs r0, #0x14 (20us)
    code += t32_bl(va + len(code), fn.delay_va)                # +34: bl   delay
    code += bytes.fromhex("3320")                              # +38: movs r0, #0x33 (SCAL)
    code += t32_bl(va + len(code), fn.strobe_va)               # +3A: bl   strobe
    code += bytes.fromhex("4ff47a70")                          # +3E: mov.w r0, #0x3e8 (1000us)
    code += t32_bl(va + len(code), fn.delay_va)                # +42: bl   delay
    code += bytes.fromhex("3a20")                              # +46: movs r0, #0x3a (SFRX)
    code += t32_bl(va + len(code), fn.strobe_va)               # +48: bl   strobe
    code += bytes.fromhex("3420")                              # +4C: movs r0, #0x34 (SRX)
    code += t32_bl(va + len(code), fn.strobe_va)               # +4E: bl   strobe
    code += bytes.fromhex("10bd")                              # +52: pop  {r4, pc}
    assert va + len(code) == lit_va
    code += struct.pack("<I", spec.settings_addr)              # +54: .word SETTINGS_ADDR
    assert len(code) == 88, len(code)
    return bytes(code)


def build_proii_vt_hook(spec: ProIIStudioSpec) -> bytes:
    """构造放入保留向量槽 ``0x0800C01C``（16 B）的 14 B 即时生效轮询辅助函数。"""
    va = VT_HOOK_ADDR
    code = bytearray()
    code += t16_ldrb_imm(0, 4, spec.id_off)                    # +00: ldrb r0, [r4, #id_off]
    code += t16_ldrb_imm(3, 4, spec.mask_off)                  # +02: ldrb r3, [r4, #mask_off]
    code += bytes.fromhex("0246")                              # +04: mov  r2, r0
    code += t16_cbz(3, va + len(code), va + 0x0A)              # +06: cbz  r3, +0x0A (skip adds)
    code += bytes.fromhex("8032")                              # +08: adds r2, #0x80
    code += t16_ldrb_imm(1, spec.poll_base_reg, spec.cache_off)   # +0A: ldrb r1, [r6/r7, #cache_off]
    code += bytes.fromhex("7047")                              # +0C: bx   lr
    assert len(code) == 14 <= VT_HOOK_SIZE
    return bytes(code)


def build_it_cave(spec: IT30ProSpec, key: int) -> tuple[bytes, dict[str, int]]:
    """为 iT30Pro / iT32 / iT32R 在 ``spec.cave_addr`` 构造私有密钥代码洞（<= 0xB0 B），返回 ``(blob, addrs)``。

    - 当 ``spec.ext is not None``（iT30Pro / iT32）：读取独立持久化状态字节 ``EXT_RAM_KEY_MODE``，零占用原版 ``Trigger Dist``；
    - 当 ``spec.ext is None``（如主 Flash 仅余 180 B 的 iT32R）：读取原版 ``settings[dist_idx]``（``Trigger Dist`` 0-30m=KEY开 / 1-80m=原版）。
    """
    base = spec.cave_addr
    assert (base & 3) == 0
    has_pogo = spec.pogo_id_va is not None
    use_dist = (spec.ext is None)

    if use_dist:
        lit_settings_va = base + 0xA4
        lit_dist_idx_va = base + 0xA8
        lit_id_ram_va = base + 0xAC if has_pogo else None
        lit_start_va = lit_settings_va
    else:
        lit_keymode_va = base + 0x98
        lit_id_ram_va = base + 0x9C if has_pogo else None
        lit_start_va = lit_keymode_va

    buf = bytearray()
    addrs: dict[str, int] = {}

    def emit_read_keymode(dst_reg: int, tmp_reg: int = 2) -> None:
        if use_dist:
            buf.extend(t16_ldr_pc(dst_reg, base + len(buf), lit_dist_idx_va))
            buf.extend(t16_ldrb_imm(dst_reg, dst_reg, 0))
            buf.extend(t16_ldr_pc(tmp_reg, base + len(buf), lit_settings_va))
            # ldrb dst_reg, [tmp_reg, dst_reg] (0101 110 Rm Rn Rt)
            buf.extend(struct.pack("<H", 0x5C00 | (dst_reg << 6) | (tmp_reg << 3) | dst_reg))
        else:
            buf.extend(t16_ldr_pc(dst_reg, base + len(buf), lit_keymode_va))
            buf.extend(t16_ldrb_imm(dst_reg, dst_reg, 0))

    # 1) H1: S1 (id in r4; r0/r1/r2/r3 scratch)
    addrs["h1"] = base + len(buf)
    emit_read_keymode(dst_reg=3, tmp_reg=2)
    cbz_pos = len(buf)
    buf.extend(b"\x00\x00")
    buf.extend(t32_and_imm_7f(4, 4))
    buf.extend(t32_movw(0, key))
    buf.extend(t16_eors(4, 0))
    buf.extend(t32_bw(base + len(buf), spec.s1.resume))
    h1_orig_va = base + len(buf)
    buf[cbz_pos:cbz_pos + 2] = t16_cbz(3, base + cbz_pos, h1_orig_va)
    buf.extend(t32_movw(0, common.ID_NUMERATOR))
    buf.extend(t32_and_imm_7f(4, 4))
    buf.extend(bytes.fromhex("611c"))
    buf.extend(bytes.fromhex("b0fbf1f4"))
    buf.extend(t32_bw(base + len(buf), spec.s1.resume))

    # 2) H2: S2 (id in r0; r1/r2/r3 scratch)
    if len(buf) & 3:
        buf.extend(b"\x00\xbf")
    addrs["h2"] = base + len(buf)
    emit_read_keymode(dst_reg=3, tmp_reg=2)
    cbz_pos = len(buf)
    buf.extend(b"\x00\x00")
    buf.extend(t32_and_imm_7f(0, 0))
    buf.extend(t32_movw(4, key))
    buf.extend(t16_eors(4, 0))
    buf.extend(t32_bw(base + len(buf), spec.s2.resume))
    h2_orig_va = base + len(buf)
    buf[cbz_pos:cbz_pos + 2] = t16_cbz(3, base + cbz_pos, h2_orig_va)
    buf.extend(t32_movw(1, common.ID_NUMERATOR))
    buf.extend(t32_and_imm_7f(0, 0))
    buf.extend(bytes.fromhex("401c"))
    buf.extend(bytes.fromhex("b1fbf0f4"))
    buf.extend(t32_bw(base + len(buf), spec.s2.resume))

    # 3) POLL: TX/RX 轮询即时生效（非抗重放后备；抗重放模式下改调 cave_it_poll）
    if len(buf) & 3:
        buf.extend(b"\x00\xbf")
    addrs["poll"] = base + len(buf)
    emit_read_keymode(dst_reg=3, tmp_reg=2)
    buf.extend(t16_ldrb_imm(1, spec.poll_base_reg, spec.poll_cache_off))
    buf.extend(t16_ldrb_imm(0, spec.poll_base_reg, 3))
    cbz_pos = len(buf)
    buf.extend(b"\x00\x00")
    buf.extend(bytes.fromhex("8030"))
    poll_ret_va = base + len(buf)
    buf[cbz_pos:cbz_pos + 2] = t16_cbz(3, base + cbz_pos, poll_ret_va)
    buf.extend(bytes.fromhex("7047"))

    # 4) POGO: (仅 iT32 / iT32R) 磁吸 pogo-pin 同步（KEY_ON → bit7 同步至 X5）
    if has_pogo:
        if len(buf) & 3:
            buf.extend(b"\x00\xbf")
        addrs["pogo"] = base + len(buf)
        assert lit_id_ram_va is not None
        buf.extend(bytes.fromhex("06b4"))           # push {r1, r2}
        buf.extend(t16_ldr_pc(0, base + len(buf), lit_id_ram_va))
        buf.extend(t16_ldrb_imm(0, 0, 0))
        emit_read_keymode(dst_reg=1, tmp_reg=2)
        cbz_pos = len(buf)
        buf.extend(b"\x00\x00")
        buf.extend(bytes.fromhex("8030"))
        pogo_ret_va = base + len(buf)
        buf[cbz_pos:cbz_pos + 2] = t16_cbz(1, base + cbz_pos, pogo_ret_va)
        buf.extend(bytes.fromhex("06bc"))           # pop {r1, r2}
        buf.extend(bytes.fromhex("7047"))

    assert base + len(buf) <= lit_start_va, "代码洞超出字面量槽: len=0x%X > 0x%X" % (len(buf), lit_start_va - base)
    while base + len(buf) < lit_start_va:
        buf.extend(b"\x00\xbf")

    if use_dist:
        buf.extend(struct.pack("<I", spec.settings_addr))
        buf.extend(struct.pack("<I", spec.dist_idx_addr))
    else:
        buf.extend(struct.pack("<I", EXT_RAM_KEY_MODE))
    if has_pogo:
        assert spec.id_ram_addr is not None
        buf.extend(struct.pack("<I", spec.id_ram_addr))

    return bytes(buf), addrs


def build_x5_sub_sync_fn(sub: X5SubSpec, key: int) -> bytes:
    """为 iT32 内嵌 X5 Cortex-M0 子固件原位重建 56 B ``rf_set_id(uint8_t id)``。"""
    va = sub.fn_va
    assert (va & 3) == 0, "X5 fn_va 必须 4 字节对齐"
    lit_key80_va = va + 0x30
    lit_orig_va = va + 0x34

    code = bytearray()
    code += bytes.fromhex("10b5")                              # +00: push {r4, lr}
    code += bytes.fromhex("c0b2")                              # +02: uxtb r0, r0
    code += bytes.fromhex("0406")                              # +04: lsls r4, r0, #24
    code += bytes.fromhex("04d4")                              # +06: bmi  +0x12
    code += bytes.fromhex("411c")                              # +08: adds r1, r0, #1
    code += t16_ldr_pc(0, va + len(code), lit_orig_va)         # +0A: ldr  r0, =50024
    code += t16_bl_m0(va + len(code), sub.div_va)              # +0C: bl   __aeabi_uidiv
    code += bytes.fromhex("01e0")                              # +10: b    +0x16
    code += t16_ldr_pc(4, va + len(code), lit_key80_va)        # +12: ldr  r4, =(KEY^0x80)
    code += t16_eors(0, 4)                                     # +14: eors r0, r4
    code += bytes.fromhex("0446")                              # +16: mov  r4, r0
    code += bytes.fromhex("010a")                              # +18: lsrs r1, r0, #8
    code += bytes.fromhex("0420")                              # +1A: movs r0, #4 (SYNC1)
    code += t16_bl_m0(va + len(code), sub.write_reg_va)        # +1C: bl   write_reg
    code += bytes.fromhex("e1b2")                              # +20: uxtb r1, r4
    code += bytes.fromhex("0520")                              # +22: movs r0, #5 (SYNC0)
    code += t16_bl_m0(va + len(code), sub.write_reg_va)        # +24: bl   write_reg
    code += bytes.fromhex("1420")                              # +28: movs r0, #0x14
    code += t16_bl_m0(va + len(code), sub.delay_va)            # +2A: bl   delay_us
    code += bytes.fromhex("10bd")                              # +2E: pop  {r4, pc}
    assert len(code) == 0x30
    code += struct.pack("<I", key ^ 0x80)                      # +30: .word KEY ^ 0x80
    code += struct.pack("<I", common.ID_NUMERATOR)             # +34: .word 50024
    assert len(code) == 56
    return bytes(code)


# ==============================================================================
# 4. Pro II 影室灯增强补丁规划（独立 KEY 菜单 / 抗重放 / 1/1024 / 1.1/1 / UI / LED）
# ==============================================================================

_AR_FB_ZHONG_BMP = bytes.fromhex(
    "7ffe00403fffe01003ffe1041082087ffc208210410fff8410400803fff80201ffff"
)
_PROII_AR_FB_SIZE = 192  # 32B lv_font_t + 24B dsc + 20B cmap + 24B gdsc[3] + 4B ulist + 87B bmp + 1B pad


def _build_lvgl_fallback_font_32(fb_va: int, get_dsc_fmt_va: int, get_bmp_va: int) -> bytes:
    """构造 192 B LVGL v8 1-bpp 中文回退字库（补齐 '抗'(0x6297)/'放'(0x653E)，适配 32 B lv_font_t）。"""
    assert (fb_va & 3) == 0
    dsc_va = fb_va + 0x20
    cmap_va = fb_va + 0x38
    gdsc_va = fb_va + 0x4C
    ulist_va = fb_va + 0x64
    bmp_va = fb_va + 0x68

    def _gdsc(bidx: int, adv_w: int, bw: int, bh: int, ox: int, oy: int) -> bytes:
        w0 = (bidx & 0xFFFFF) | ((adv_w & 0xFFF) << 20)
        return struct.pack("<IBBbb", w0, bw, bh, ox, oy)

    lv_font = struct.pack(
        "<IIiiBbbBIII",
        get_dsc_fmt_va | 1,
        get_bmp_va | 1,
        25, 6,
        0, -3, 1, 0,
        dsc_va,
        0,
        0,
    )
    assert len(lv_font) == 0x20
    fmt_dsc = struct.pack("<IIIIHHI", bmp_va, gdsc_va, cmap_va, 0, 0, 0x0201, 0)
    assert len(fmt_dsc) == 0x18
    cmap = struct.pack("<IHHIIHH", 0x6297, (0x653E - 0x6297 + 1), 1, ulist_va, 0, 2, 3)
    assert len(cmap) == 0x14
    gdscs = (
        bytes(8)
        + _gdsc(0, 352, 18, 17, 2, -1)
        + _gdsc(len(AR_KANG_BMP), 352, 19, 20, 1, -2)
    )
    assert len(gdscs) == 0x18
    ulist = struct.pack("<HH", 0, 0x653E - 0x6297)
    blob = lv_font + fmt_dsc + cmap + gdscs + ulist + AR_KANG_BMP + AR_FANG_BMP + b"\x00"
    assert len(blob) == _PROII_AR_FB_SIZE, len(blob)
    return blob


# iT30Pro / iT32 MENU24 28 B 回退字库（7 字: 式/抗/放/模/藏/重/隐，严格按 Unicode 升序）
_IT_FB_GLYPHS: tuple[tuple[int, int, int, int, int, int, bytes], ...] = (
    # (cp, adv16, bw, bh, ox, oy, 1bpp_bmp)
    (0x5F0F, 304, 19, 18, 0, -2, bytes.fromhex(
        "001200023000447ffff00100002000040000807fc8008100102002040040820808417908f032e003c00038"
    )),  # 式
    (0x6297, 304, 18, 17, 0, -1, AR_KANG_BMP),  # 抗
    (0x653E, 304, 19, 20, 0, -3, AR_FANG_BMP),  # 放
    (0x6A21, 304, 18, 18, 0, -2, bytes.fromhex(
        "10420410813ffc4108fc42047fe31008e7fe350094c0251ffb4422900804fff103c0419011c3058030"
    )),  # 模
    (0x85CF, 304, 19, 18, 0, -3, bytes.fromhex(
        "02101ffff80842200224fffe900812fd1251227a24817e93e84c250984bf20944c928a96510a9bf9420018"
    )),  # 藏
    (0x91CD, 304, 17, 17, 1, -1, AR_ZHONG_BMP),  # 重
    (0x9690, 304, 18, 19, 1, -3, bytes.fromhex(
        "00403e20089fc24c30920829ffea000a800291ffa40029000a47fe9020bcac48692a120b8482623f080000"
    )),  # 隐
)


def _build_lvgl_fallback_font_28(fb_va: int, ext: ITExtSpec) -> bytes:
    return build_menu_font(
        fb_va, ext.lv_get_glyph_dsc_fmt_va, ext.lv_get_bitmap_fmt_va,
        24, 5, 1, _IT_FB_GLYPHS, large_glyphs=ext.large_glyphs,
    )


def _find_dup_cluster_patches(
    orig_data: bytes,
    clusters: tuple[tuple[int, int, int], ...],
) -> tuple[list[tuple[int, bytes, bytes, str]], list[tuple[int, int]]]:
    """验证并去重连续完全相同的 LVGL 内联函数副本（如 lv_color_make/lv_color_mix），返回 (重定向补丁, 新释放洞)。"""
    redir_patches: list[tuple[int, bytes, bytes, str]] = []
    caves: list[tuple[int, int]] = []
    if not clusters:
        return redir_patches, caves

    dup_to_keep: dict[int, int] = {}
    dup_ranges: list[tuple[int, int]] = []
    for keep_va, count, stride in clusters:
        ref = orig_data[_off(keep_va):_off(keep_va) + stride]
        for idx in range(1, count):
            dva = keep_va + idx * stride
            assert orig_data[_off(dva):_off(dva) + stride] == ref, (
                "重复函数簇 0x%08X[%d] 非逐字节相同" % (keep_va, idx)
            )
            dup_to_keep[dva] = keep_va
        caves.append((keep_va + stride, keep_va + count * stride))
        dup_ranges.append((keep_va + stride, keep_va + count * stride))

    # 全固件扫描所有指向副本的 Thumb-2 BL / B.W 并重定向到 keep_va（同时检查零函数指针引用）
    n = len(orig_data)
    for off in range(0, n - 3, 2):
        h1, h2 = struct.unpack_from("<HH", orig_data, off)
        if (h1 & 0xF800) != 0xF000:
            continue
        is_bl = (h2 & 0xD000) == 0xD000
        is_bw = (h2 & 0xD000) == 0x9000
        if not (is_bl or is_bw):
            continue
        s = (h1 >> 10) & 1
        j1 = (h2 >> 13) & 1
        j2 = (h2 >> 11) & 1
        i1 = (~(j1 ^ s)) & 1
        i2 = (~(j2 ^ s)) & 1
        imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
        if s:
            imm -= 1 << 25
        va = BASE + off
        tgt = (va + 4 + imm) & 0xFFFFFFFF
        if tgt in dup_to_keep:
            # 跳过落入将被回收覆盖的洞内自身的分支
            if any(cs <= va < ce for cs, ce in dup_ranges):
                continue
            keep_va = dup_to_keep[tgt]
            new_b = t32_bl(va, keep_va) if is_bl else t32_bw(va, keep_va)
            redir_patches.append((
                off, orig_data[off:off + 4], new_b,
                "去重内联副本调用 0x%08X → 0x%08X" % (va, keep_va),
            ))
    return redir_patches, caves


def _fn_sem_equal(orig_data: bytes, va1: int, va2: int, span: int) -> bool:
    """校验两段 Thumb-2 函数字节完全一致，或仅相对 BL/B.W 偏移不同但绝对跳转目标完全相同。"""
    b1 = orig_data[_off(va1):_off(va1) + span]
    b2 = orig_data[_off(va2):_off(va2) + span]
    if b1 == b2:
        return True
    i = 0
    while i < span:
        if i + 4 <= span:
            h1a, h2a = struct.unpack_from("<HH", b1, i)
            h1b, h2b = struct.unpack_from("<HH", b2, i)
            if (h1a & 0xF800) == 0xF000 and (h1b & 0xF800) == 0xF000 and (h2a & 0xD000) == (h2b & 0xD000) and (h2a & 0xD000) in (0xD000, 0x9000):
                def _tgt(va_base: int, h1: int, h2: int) -> int:
                    s = (h1 >> 10) & 1
                    j1 = (h2 >> 13) & 1
                    j2 = (h2 >> 11) & 1
                    i1 = (~(j1 ^ s)) & 1
                    i2 = (~(j2 ^ s)) & 1
                    imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
                    if s:
                        imm -= 1 << 25
                    return (va_base + i + 4 + imm) & 0xFFFFFFFF
                if _tgt(va1, h1a, h2a) == _tgt(va2, h1b, h2b):
                    i += 4
                    continue
                return False
        if b1[i:i + 2] == b2[i:i + 2]:
            i += 2
            continue
        return False
    return True


def _emit_boot_zero_init(
    asm: _ThumbAsm, label_name: str = "boot_init", clear_tx16: bool = False
) -> None:
    """清零 EXT_RAM_BASE..EXT_RAM_BASE+0x5F (96 B)（iT30Pro 同时清 TX16_RAM_BASE 共 256 B）后跳回原版 __main。"""
    asm.label(label_name)
    if clear_tx16:
        asm.ldr_lit(0, TX16_RAM_BASE)
        asm.movs(1, 0)
        asm.movw(2, (EXT_RAM_BASE + EXT_RAM_SIZE) - TX16_RAM_BASE)
    else:
        asm.ldr_lit(0, EXT_RAM_BASE)
        asm.movs(1, 0)
        asm.movs(2, EXT_RAM_SIZE)
    asm.label(label_name + "_lp")
    asm.subs_i(2, 4)
    asm.str_idx(1, 0, 2)
    asm.bcc16("ne", label_name + "_lp")
    asm.b(0x0800C188)


def _find_it30_touch_slider_1024_patches(
    pay: bytes, slider_sync_46_va: int, cl46_sites: tuple[int, ...] = ()
) -> list[tuple[int, bytes, bytes, str]]:
    """自动定位 iT30 Pro 全 6 卡口与 iT32 WZ 的触屏功率滑动条、触屏减功率步进与后台 0x46 钳位并解锁至 1/1024 (0x64/0x65/0x1E)。"""
    patches: list[tuple[int, bytes, bytes, str]] = []
    rsb46: list[int] = []
    scan_end = min(len(pay) - 4, slider_sync_46_va - BASE + 0x600)
    for off in range(0, scan_end, 2):
        hw1, hw2 = struct.unpack_from("<HH", pay, off)
        if (hw1 & 0xFFF0) == 0xF1C0 and (hw2 & 0xF0FF) == 0x0046:
            rsb46.append(BASE + off)
    if len(rsb46) != 16:
        raise ValueError(f"Unexpected M slider anchor count: {len(rsb46)}")
    # [0]=Multi(不改), [1..3]=TX 触屏滑块, [4..6]=本地 M 触屏滑块, [7..9]=RX 触屏滑块, [10,12,15]=slider_sync M 分支
    ranges = [
        ("TX_slider", rsb46[1] - 0x20, rsb46[3] + 0x10),
        ("M_slider",  rsb46[4] - 0x20, rsb46[6] + 0x10),
        ("RX_slider", rsb46[7] - 0x20, rsb46[9] + 0x10),
        ("sync_M0",   rsb46[10] - 0x14, rsb46[10] + 0x44),
        ("sync_M1",   rsb46[12] - 0x14, rsb46[12] + 0x44),
        ("sync_M2",   rsb46[15] - 0x18, rsb46[15] + 0x46),
    ]
    # iT32 WZ has a literal pool between the 0.3 and 0.1 EV refresh
    # branches. The latter is outside the compact iT30 Pro window.
    if slider_sync_46_va == 0x080594BA:
        ranges.append(("sync_Gr_01", 0x080599F6, 0x08059A08))
    s0 = slider_sync_46_va - BASE
    idx_sl = pay.find(bytes.fromhex("4ff0150a"), max(0, s0 - 0x40), min(len(pay), s0 + 0x40))
    if idx_sl != -1:
        patches.append((idx_sl, bytes.fromhex("4ff0150a"), bytes.fromhex("4ff01e0a"),
                        "触屏滑块 0.3EV 同步上限 sl 0x15->0x1E (1/1024)"))
    seen_offs: set[int] = set()
    # 1) TX 组卡片视觉进度条范围 movs r2, #0x47 -> #0x65（位于 sync_M2 常量池前）
    m2_47 = pay.find(b"\x47\x22", max(0, rsb46[15] - BASE - 0x90), rsb46[15] - BASE)
    if m2_47 != -1 and m2_47 not in seen_offs:
        seen_offs.add(m2_47)
        patches.append((m2_47, b"\x47\x22", b"\x65\x22",
                        "触屏滑块 1/1024 (sync_M2 视觉进度条上限 0x47->0x65)"))
    # 2) 触屏/按键减功率 0.3EV/0.1EV 钳位 (0x0800C000..0x08010000: cmp r1,#0x46; blo/it hs; mov #0x46)
    pos = 0
    while True:
        p = pay.find(b"\x46\x29", pos, min(len(pay), 0x4000))
        if p < 0:
            break
        if pay[p + 4:p + 6] == b"\x46\x20":
            for o, old, new, d in (
                (p, b"\x46\x29", b"\x64\x29", "触屏减功率 1/1024 (cmp r1,#0x46->#0x64)"),
                (p + 4, b"\x46\x20", b"\x64\x20", "触屏减功率 1/1024 (mov r0,#0x46->#0x64)"),
            ):
                if o not in seen_offs:
                    seen_offs.add(o)
                    patches.append((o, old, new, d))
        pos = p + 2
    # 3) cl46_sites 所在函数内补全遗漏的中间 movs r0,#0x46; strb r0,[r3] 与第二处 cmp r0,#0x46; it hi; movhi r0,#0x46
    cl46_offs = {va - BASE for va in cl46_sites}
    if cl46_sites:
        c0 = cl46_sites[0] - BASE
        p_mid = pay.find(bytes.fromhex("46201870"), c0 + 2, min(len(pay), c0 + 0x40))
        if p_mid != -1 and p_mid not in seen_offs and p_mid not in cl46_offs and (p_mid - 4) not in cl46_offs:
            seen_offs.add(p_mid)
            patches.append((p_mid, b"\x46\x20", b"\x64\x20",
                            "触屏减功率 1/1024 (补全 movs r0,#0x46->#0x64)"))
        p_cl2 = pay.find(b"\x46\x28", c0 + 0x10, min(len(pay), c0 + 0x50))
        if p_cl2 != -1 and pay[p_cl2 + 4:p_cl2 + 6] == b"\x46\x20" and p_cl2 not in cl46_offs:
            for o, old, new in ((p_cl2, b"\x46\x28", b"\x64\x28"), (p_cl2 + 4, b"\x46\x20", b"\x64\x20")):
                if o not in seen_offs:
                    seen_offs.add(o)
                    patches.append((o, old, new, "触屏减功率 1/1024 (补全第二处 0x46->0x64 钳位)"))
    # 4) 后台周期校验 mpwr 钳位 (0x08018000..0x0801A500: movs r2,#0x46; ldrb; cmp r0,#0x46; it hi; strbhi)
    pos = max(0, 0x08018000 - BASE)
    end_b = min(len(pay), 0x0801A500 - BASE)
    while True:
        p = pay.find(bytes.fromhex("462888bf"), pos, end_b)
        if p < 0:
            break
        m2_off = -1
        if p >= 6 and pay[p - 6:p - 4] == b"\x46\x22":
            m2_off = p - 6
        elif p >= 4 and pay[p - 4:p - 2] == b"\x46\x22":
            m2_off = p - 4
        if m2_off >= 0:
            for o, old, new in ((m2_off, b"\x46\x22", b"\x64\x22"), (p, b"\x46\x28", b"\x64\x28")):
                if o not in seen_offs:
                    seen_offs.add(o)
                    patches.append((o, old, new, "后台功率校验 1/1024 (0x46->0x64 放行)"))
        pos = p + 2
    p_d = pay.find(bytes.fromhex("46251cf0100f"), 0, min(len(pay), 0x10000))
    if p_d != -1 and p_d not in seen_offs:
        seen_offs.add(p_d)
        patches.append((p_d, b"\x46\x25", b"\x64\x25", "后台功率校验 1/1024 (movs r5,#0x46->#0x64)"))
    for tag, va_s, va_e in ranges:
        off = va_s - BASE
        end = va_e - BASE
        while off < end:
            hw = struct.unpack_from("<H", pay, off)[0]
            if (hw & 0xF800) in (0xE800, 0xF000, 0xF800) and off + 4 <= end:
                hw2 = struct.unpack_from("<H", pay, off + 2)[0]
                if (hw & 0xFFF0) == 0xF1C0 and (hw2 & 0xF0FF) in (0x0046, 0x0047, 0x0015):
                    imm = hw2 & 0xFF
                    nimm = {0x46: 0x64, 0x47: 0x65, 0x15: 0x1E}[imm]
                    if off not in seen_offs:
                        seen_offs.add(off)
                        patches.append((off, struct.pack("<HH", hw, hw2),
                                        struct.pack("<HH", hw, (hw2 & 0xFF00) | nimm),
                                        "触屏滑块 1/1024 (%s rsb #%#x->#%#x)" % (tag, imm, nimm)))
                elif hw == 0xF04F and (hw2 & 0xF0FF) == 0x0046:
                    if off not in seen_offs:
                        seen_offs.add(off)
                        patches.append((off, struct.pack("<HH", hw, hw2),
                                        struct.pack("<HH", hw, (hw2 & 0xFF00) | 0x64),
                                        "触屏滑块 1/1024 (%s mov.w #0x46->#0x64)" % tag))
                elif (hw & 0xFFF0) == 0xF1B0 and hw2 in (0x0F46, 0x0F15):
                    imm = hw2 & 0xFF
                    nimm = 0x64 if imm == 0x46 else 0x1E
                    if off not in seen_offs:
                        seen_offs.add(off)
                        patches.append((off, struct.pack("<HH", hw, hw2),
                                        struct.pack("<HH", hw, (hw2 & 0xFF00) | nimm),
                                        "触屏滑块 1/1024 (%s cmp.w #%#x->#%#x)" % (tag, imm, nimm)))
                off += 4
            else:
                op = hw >> 11
                imm = hw & 0xFF
                if op in (0b00100, 0b00101) and imm in (0x46, 0x47, 0x15):
                    nimm = {0x46: 0x64, 0x47: 0x65, 0x15: 0x1E}[imm]
                    if off not in seen_offs:
                        seen_offs.add(off)
                        patches.append((off, struct.pack("<H", hw),
                                        struct.pack("<H", (hw & 0xFF00) | nimm),
                                        "触屏滑块 1/1024 (%s t16 #%#x->#%#x)" % (tag, imm, nimm)))
                off += 2
    return patches


def _detect_lv_obj_is_valid_va(pay: bytes | None) -> int:
    """自动定位 LVGL lv_obj_is_valid(const lv_obj_t *obj) 入口 VA（防跨屏切页悬空指针 UAF 死机）。"""
    if pay is None:
        return 0
    sig = bytes.fromhex("2de9f05f81460020")
    pos = pay.find(sig)
    if pos < 0 or pay.find(sig, pos + 2) != -1:
        return 0
    return BASE + pos


def _detect_it30_drawer_hook(pay: bytes | None, ext: ITExtSpec) -> dict[str, int] | None:
    """自动定位 iT30Pro 下拉抽屉创建尾部与 LVGL lv_obj_move_to_index，用于将顶栏胶囊置顶于抽屉之上。"""
    if pay is None:
        return None
    sig_drw = bytes.fromhex("606802b00023bde8f0471a46")
    idx_drw = pay.find(sig_drw)
    if idx_drw < 0 or idx_drw + 18 > len(pay):
        return None
    drw_bw_va = BASE + idx_drw + 14
    h1, h2 = struct.unpack_from("<HH", pay, idx_drw + 14)
    if not ((h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0x9000):
        return None
    s = (h1 >> 10) & 1
    j1 = (h2 >> 13) & 1
    j2 = (h2 >> 11) & 1
    imm = (s << 24) | ((~(j1 ^ s) & 1) << 23) | ((~(j2 ^ s) & 1) << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
    if s:
        imm -= (1 << 25)
    if drw_bw_va + 4 + imm != ext.lv_obj_add_event_cb_va:
        return None

    sig_mv = bytes.fromhex("70b506460c00")
    mv_va = 0
    pos = 0
    while True:
        k = pay.find(sig_mv, pos)
        if k < 0:
            break
        if k + 8 <= len(pay) and pay[k + 7] == 0xD5:
            if mv_va != 0:
                return None
            mv_va = BASE + k
        pos = k + 2
    if not mv_va:
        return None
    return {
        "drw_bw_va": drw_bw_va,
        "lv_obj_move_to_index_va": mv_va,
    }


def _find_it_unhooked_rsb50_sites(pay: bytes | None, ext: ITExtSpec) -> list[tuple[int, int]]:
    """自动扫描 iT30Pro / iT32 全部未挂钩 mp_sites 的 `rsb.w r0/r1, r0/r1, #0x50` 查表点。

    修复：当 mpwr > 0x50 (1/256..1/1024) 时，未钳位的 `rsb.w r0, r0, #0x50` 会产生负数 (-20 = 0xFFFFFFEC / uxtb 0xEC = 236)，
    致使机顶 IGBT 脉宽比较器 (IGBT_tbl[-20]=20583 vs 满功率 750!)、Multi/HSS/从灯查表越界读取，触发 1/1024 偶发爆大功率。
    """
    if pay is None:
        return []
    mp_vas = [va for va, *_ in ext.mp_sites]
    sites: list[tuple[int, int]] = []
    for off in range(0, len(pay) - 4, 2):
        h1, h2 = struct.unpack_from("<HH", pay, off)
        if h1 == 0xF1C0 and h2 == 0x0050:
            reg = 0
        elif h1 == 0xF1C1 and h2 == 0x0150:
            reg = 1
        else:
            continue
        va = BASE + off
        # 排除已被 mp_sites 挂钩的 M 主查表点（其依赖 uxtb(0x50-mpwr) 索引 low20_tbl）
        if any(0 <= (m - va) <= 0x280 for m in mp_vas):
            continue
        sites.append((va, reg))
    return sites


def _detect_it30_tx16_info(pay: bytes, ext: ITExtSpec) -> dict[str, int] | None:
    """自动检测 iT30 Pro 主控全 16 组 (A..F, 0..9) 所需的全部原版地址（含快门/试闪前 0xB2 与 0x50/0xB1/2 同步点）。"""
    idx_sp = pay.find(bytes.fromhex("4ff0a90c"))
    idx_m = pay.find(b"Multi\x00\x00\x00Gr\x00")
    if idx_sp == -1 or idx_m == -1:
        return None
    ui_struct = struct.unpack_from("<I", pay, idx_m + 16)[0]
    idx_ref = pay.rfind(bytes.fromhex("2de9f04f"), max(0, idx_m - 0x400), idx_m)
    if idx_ref == -1:
        return None
    sp_fn_va = BASE + idx_sp - 12
    # 解析 send_prop 尾部 `b.w rf_tx_4bytes` 目标地址（位于 idx_sp + 22）
    tx4_bw_off = idx_sp + 22
    h1, h2 = struct.unpack_from("<HH", pay, tx4_bw_off)
    if not ((h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0x9000):
        return None
    s = (h1 >> 10) & 1
    j1 = (h2 >> 13) & 1
    j2 = (h2 >> 11) & 1
    imm = (s << 24) | ((~(j1 ^ s) & 1) << 23) | ((~(j2 ^ s) & 1) << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
    if s:
        imm -= (1 << 25)
    sp_tx4_va = BASE + tx4_bw_off + 4 + imm
    # 定位快门/试闪发送 0xB2 全体广播引闪帧的 bl send_prop 点位（movs r1,#0xB2 ... movs r0,#0x50; bl send_prop）
    fire_b2_bl_va = 0
    pos = 0
    while True:
        p = pay.find(b"\xb2\x21", pos)
        if p < 0:
            break
        for d in range(2, 12, 2):
            if p + d + 6 <= len(pay) and pay[p + d:p + d + 2] == b"\x50\x20":
                h1, h2 = struct.unpack_from("<2H", pay, p + d + 2)
                if (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000:
                    s = (h1 >> 10) & 1
                    j1 = (h2 >> 13) & 1
                    j2 = (h2 >> 11) & 1
                    i1 = ~(j1 ^ s) & 1
                    i2 = ~(j2 ^ s) & 1
                    imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
                    if s:
                        imm -= (1 << 25)
                    if BASE + p + d + 2 + 4 + imm == sp_fn_va:
                        fire_b2_bl_va = BASE + p + d + 2
                        break
        if fire_b2_bl_va:
            break
        pos = p + 2
    mpwr = ext.mpwr_ram
    return {
        "send_prop_fn_va": sp_fn_va,
        "send_prop_a9_va": BASE + idx_sp,
        "send_prop_hook_va": BASE + idx_sp + 12,
        "send_prop_ret_va": BASE + idx_sp + 18,
        "send_prop_tx4_va": sp_tx4_va,
        "fire_b2_bl_va": fire_b2_bl_va,
        "ui_struct_va": ui_struct,
        "tx_refresh_va": BASE + idx_ref,
        "grp_mode_ram": ext.mode_ram + 1,
        "grp_mpwr_ram": mpwr,
    }


def _detect_it_tx_extra(
    pay: bytes | None,
    spec: IT30ProSpec,
) -> dict | None:
    """定位 iT32 / iT30Pro 的 TX_2B (0xD5 xx 引闪触发) 与 TX_1B_D5 (半按预装 1B 0xD5) 补丁点。"""
    if not pay:
        return None
    out: dict = {}
    # 1) TX_2B: movs r6, #2; movs r4, #0x7f (02 26 7f 24)
    p2 = pay.find(bytes.fromhex("02267f24"))
    if p2 >= 2 and pay.find(bytes.fromhex("02267f24"), p2 + 2) < 0:
        out["tx2_hook_va"] = BASE + p2
        dly_sites: list[tuple[int, bytes]] = []
        scan_end = min(len(pay) - 4, p2 + 0xB0)
        dly_pats = (
            bytes.fromhex("4ff4fa70"),  # mov.w r0, #0x1f4 (500us)
            bytes.fromhex("4ff4f070"),  # mov.w r0, #0x1e0 (480us, iT30Pro-S)
            bytes.fromhex("4ff4e870"),  # mov.w r0, #0x1d0 (464us, iT32 Nikon 分支)
            bytes.fromhex("40f2e910"),  # movwne r0, #0x1e9 (489us, iT32 Nikon 分支)
        )
        for o in range(p2, scan_end, 2):
            chunk = pay[o:o + 4]
            if chunk in dly_pats:
                dly_sites.append((BASE + o, chunk))
        out["tx2_dly_sites"] = dly_sites
    # 2) TX_1B_D5: push {r4,r5,r6,lr}; movs r1,#1 ... movs r6,#1; movs r4,#0x7f (01 26 7f 24)
    p1 = pay.find(bytes.fromhex("01267f24"))
    if p1 >= 18 and pay.find(bytes.fromhex("01267f24"), p1 + 2) < 0:
        if pay[p1 - 18:p1 - 14] == bytes.fromhex("70b50121"):
            out["tx1_entry_va"] = BASE + p1 - 18
    return out or None


# The display driver transfers 320 px, but the AD300 Pro II UI reserves
# the last 24 px. Each native 16 px face fits KEY and ATK in 28 px.
# Values: status font, right inset including the battery, EV gap at creation and refresh.
_STUDIO_DISPLAY = {
    "ad300proii": (0x0803EA64, 59, 0x08039BE2, 0x08015E1A),
    "ad400proii": (0x08040448, 35, 0x0803A74C, 0x080172EA),
    "ad600proii": (0x0803EC10, 35, 0x08039D18, 0x08016CF6),
    "ad600bmii": (0x0803C1E8, 35, 0x080374B8, 0x08015776),
}


def _plan_proii_ext(
    spec: ProIIStudioSpec,
    key: int,
    orig_data: bytes | None,
    opts: dict[str, bool],
) -> tuple[list[tuple[int, bytes, bytes, str]], dict[str, int]]:
    """生成 Pro II 影室灯全功能增强补丁列表，返回 (patches, sym_addrs)。"""
    ext = spec.ext
    if ext is None:
        return [], {}
    ar = bool(opts.get("anti_replay", False))
    u1024 = bool(opts.get("unlock_1024", False))
    od11 = bool(opts.get("overdrive_11", False))
    ui = bool(opts.get("ui_redesign", False))
    led = bool(opts.get("led_flash_mode", False))
    max_key_mode = 2 if ar else 1

    patches: list[tuple[int, bytes, bytes, str]] = []
    syms: dict[str, int] = {}

    def orig_at(va: int, n: int) -> bytes:
        assert orig_data is not None, "需要原版镜像以校验去重洞原版字节"
        return orig_data[_off(va):_off(va) + n]

    # 规划全部回收代码洞：dedup_fns + extra_dedup_caves + M91 (182B) + LVGL dup_clusters (+544B)
    nttl = PROII_NTTL_SPECS.get(spec.device_id)
    all_extra_dedups = list(ext.extra_dedup_caves) + (list(nttl["extra_dedup"]) if nttl is not None else [])
    shared_fn_va, shared_bias = ext.dedup_fns[-1]
    cave_chunks: list[tuple[int, int]] = []
    for fn_va, _bias in ext.dedup_fns[:-1]:
        cave_chunks.append((fn_va + 6, fn_va + ext.dedup_span))
    for dup_va, keep_va, span in all_extra_dedups:
        assert _fn_sem_equal(orig_data, dup_va, keep_va, span), (
            "重复函数 0x%08X 与 0x%08X (%d B) 非语义完全相同" % (dup_va, keep_va, span)
        )
        cave_chunks.append((dup_va + 4, dup_va + span))
    cave_chunks.append((ext.m91_va, ext.m91_va + 182))
    if ext.rev0_m91_lit_va and ext.rev0_ttl101_va:
        rev0_m91_va = ext.rev0_ttl101_va - (ext.ttl101_va - ext.m91_va)
        assert orig_at(rev0_m91_va, 182) == orig_at(ext.rev0_ttl101_va + 20, 182)
        cave_chunks.append((rev0_m91_va, rev0_m91_va + 182))
    if ext.font1_lit_va and ext.font1_orig_va and ext.font27_va:
        # font_1_28 (248B) + 紧邻其前的单字形 font_slash_30 (260B) 均仅有一处字面量引用，重定向至超集字库后合并释放 508 B 连续洞！
        if ext.font_en_va and struct.unpack_from("<I", orig_data, _off(ext.font1_lit_va + 8))[0] == ext.font1_orig_va - 0xF8:
            cave_chunks.append((ext.font1_orig_va - 0x1DC, ext.font1_orig_va + 0x20))
        else:
            cave_chunks.append((ext.font1_orig_va - 0xD8, ext.font1_orig_va + 0x20))
    if ext.dup_clusters and orig_data is not None:
        # lv_area_copy 实际有 10 份连续完全相同副本（第 10 份零指针引用，额外释放 +18 B 连续洞）
        eff_clusters = tuple(
            (k, 10, st) if (nttl is not None and c == 9 and st == 18) else (k, c, st)
            for k, c, st in ext.dup_clusters
        )
        if nttl is not None and nttl.get("extra_clusters"):
            eff_clusters = eff_clusters + tuple(nttl["extra_clusters"])
        dup_redir, dup_caves = _find_dup_cluster_patches(orig_data, eff_clusters)
        patches.extend(dup_redir)
        cave_chunks.extend(dup_caves)
        if nttl is not None and nttl.get("extra_ptrs"):
            for pva, pold, pnew in nttl["extra_ptrs"]:
                patches.append((
                    _off(pva), struct.pack("<I", pold), struct.pack("<I", pnew),
                    "去重内联副本函数指针重定向 0x%08X: 0x%08X → 0x%08X" % (pva, pold, pnew),
                ))
    has_rx = not ext.mtask_is_bm and spec.device_id in proii_fonts.FACES
    if has_rx:
        space, fonts = proii_fonts.arrange(spec.device_id, orig_data)
        for address, data, note in fonts:
            patches.append((_off(address), orig_at(address, len(data)), data, note))
        cave_chunks.append(space)
    assert len(cave_chunks) >= 4

    units: list[tuple[str, object]] = []

    def u_boot(a: _ThumbAsm, _s: dict[str, int]) -> None:
        _emit_boot_zero_init(a, "boot_init")

    def u_shared(a: _ThumbAsm, _s: dict[str, int]) -> None:
        a.label("shared_entry")
        a.push([4], lr=True)
        a.ldr_lit(4, EXT_RAM_TTL_BIAS)
        a.strb_i(0, 4, 0)
        a.bl(shared_fn_va)
        a.movs(0, 0)
        a.strb_i(0, 4, 0)
        a.pop([4], pc=True)
        a.label("ttl_bias_helper")
        a.push([1], lr=False)
        a.ldr_lit(1, EXT_RAM_TTL_BIAS)
        a.ldrb_i(1, 1, 0)
        a.cmp_i(1, 0)
        a.bcc16("ne", "tb_got")
        a.movs(1, shared_bias)
        a.label("tb_got")
        a.cmp_r(0, 1)
        a.bcc16("hs", "tb_sub")
        a.mov_r(0, 1)
        a.label("tb_sub")
        a.subs_r(0, 0, 1)
        a.pop([1], pc=False)
        a.bx_lr()

    units.append(("boot_init", u_boot))
    units.append(("shared_ttl", u_shared))

    if nttl is not None:
        if nttl["brand"]:
            from . import hss_studio, proii_direct

            def u_prepare(a, _s):
                proii_direct.emit_prepare(a, spec.device_id)

            units.append(("ttl_prepare", u_prepare))
            sites = proii_direct.SITES[spec.device_id]
            start, end = hss_studio.direct_space(spec.device_id, 100 if u1024 else 90)
            decoder = _ThumbAsm(start, end)
            proii_direct.emit(decoder, EXT_RAM_NTTL, nttl["ttl"], nttl["brand"], sites)
            body, direct = decoder.build()
            patches.append((_off(start), orig_at(start, len(body)), body, "Direct EV TTL selectors"))
            for name, (site, lookup) in zip(("normal", "hss"), sites, strict=True):
                # Verify the displaced literal load and destination, and
                # that the original conversion caps the index at 100.
                old = orig_at(site, 4)
                literal = ((site + 4) & ~3) + 4 * old[0]
                if (old[1:] != bytes.fromhex("480078")
                        or orig_at(literal, 4) != struct.pack("<I", nttl["ttl"])
                        or orig_at(lookup - 6, 6) != bytes.fromhex("642800d96420")):
                    raise ValueError(f"{spec.device_id}: unexpected {name} TTL lookup")
                patches.append((_off(site), old, t32_bw(site, direct[name]), f"{name} linear TTL index"))

        def u_nttl_rx(a: _ThumbAsm, _s: dict[str, int]) -> None:
            # 双路径 RF1/RF2 共享原版 TTL 2.4G RF v1 (0xE0..0xE5) 组过滤+分发子程序
            # 入参: r0=group, r1=key, r2=val, r3=my_group_wire
            # 出参: r3=0 继续原版 tbb（0xE5 匹配本灯组时同步置 brand=1 并改写 r1=0xB9 直通原版 case 0xB9）; r3=1 干净退出
            a.label("nttl_rx_check")
            a.cmp_i(0, nttl_rx.GRP_ALL)
            a.bcc16("eq", "nttl_grp_ok")
            a.cmp_r(0, 3)
            a.bcc16("ne", "nttl_ret_exit")
            a.label("nttl_grp_ok")
            if nttl["brand"] and not ext.mtask_is_bm:
                a.cmp_i(1, 0xD8)
                a.bcc16("eq", "cct_set")
            a.mov_r(3, 1)
            a.subs_i(3, nttl_rx.KEY_MIN)
            a.cmp_i(3, nttl_rx.KEY_MAX - nttl_rx.KEY_MIN)
            if nttl["brand"]:
                a.bcc("hi", direct["standard"])
                a.push([4], lr=False)
                a.ldr_lit(4, EXT_RAM_NTTL)
                if has_rx:
                    proii_rx.filter_extensions(a, EXT_RAM_NTTL)
                a.cmp_i(3, 1)
                a.bcc16("ls", "nttl_st_idx")
                a.cmp_i(3, nttl_rx.KEY_EFF - nttl_rx.KEY_MIN)
                a.bcc16("ne", "nttl_pop_exit")
                a.cmp_i(0, nttl_rx.GRP_ALL)
                a.bcc16("eq", "nttl_e5_mask")
                a.strb_i(2, 4, nttl_rx.NTTL_OFF_EFF)
                a.pop([4])
                a.b(direct["direct"])
                a.label("nttl_e5_mask")
                a.strb_i(2, 4, nttl_rx.NTTL_OFF_MASK)
                a.b16("nttl_pop_exit")
                a.label("nttl_st_idx")
                a.strb_idx(2, 4, 3)
                a.label("nttl_pop_exit")
                a.pop([4], pc=False)
                if not ext.mtask_is_bm:
                    a.b16("nttl_ret_exit")
                    # Both radios already matched the stored group. These three
                    # boards store hundreds of kelvin and subtract 28 at PWM
                    # lookup. The AD200 Pro II stores the index instead.
                    a.label("cct_set")
                    a.cmp_i(2, 18)
                    a.bcc16("lo", "nttl_ret_exit")
                    a.cmp_i(2, 100)
                    a.bcc16("hi", "nttl_ret_exit")
                    a.cmp_i(2, 28)
                    a.bcc16("hs", "cct_upper")
                    a.movs(2, 28)
                    a.label("cct_upper")
                    a.cmp_i(2, 60)
                    a.bcc16("ls", "cct_store")
                    a.movs(2, 60)
                    a.label("cct_store")
                    a.ldr_lit(3, ext.ct_ram)
                    a.strb_i(2, 3)
                a.label("nttl_ret_exit")
                a.movs(3, 1)
                a.bx_lr()
            else:
                a.bcc16("hi", "nttl_ret_cont")
                # 纯手动灯 (AD600BM II): r4 在双路径入口与退出前均已压栈且死寄存器，零 push/pop 紧凑 44 B
                a.ldr_lit(4, EXT_RAM_NTTL)
                a.cmp_i(3, 1)
                a.bcc16("ls", "nttl_st_idx")
                a.cmp_i(3, nttl_rx.KEY_EFF - nttl_rx.KEY_MIN)
                a.bcc16("ne", "nttl_ret_exit")
                a.cmp_i(0, nttl_rx.GRP_ALL)
                a.raw(bytes.fromhex("0cbf"))  # ite eq
                a.strb_i(2, 4, nttl_rx.NTTL_OFF_MASK)
                a.strb_i(2, 4, nttl_rx.NTTL_OFF_EFF)
                a.b16("nttl_ret_exit")
                a.label("nttl_st_idx")
                a.strb_idx(2, 4, 3)
                a.label("nttl_ret_exit")
                a.movs(3, 1)
                a.bx_lr()
                a.label("nttl_ret_cont")
                a.movs(3, 0)
                a.bx_lr()

        units.append(("nttl_rx", u_nttl_rx))

    # --- A) 核心 RF1/RF2 即时生效轮询（含抗重放模式切档联动重配 CC2500） ---
    def u_rf2_poll(a: _ThumbAsm, _s: dict[str, int]) -> None:
        # RF2 轮询挂钩: 入参 r4=settings_addr, r6=rf_state_addr; 出参 r0=id, r1=old_cache, r2=new_cache
        a.label("rf2_poll_hook")
        a.ldrb_i(0, 4, spec.id_off)
        a.ldrb_i(3, 4, spec.mask_off)
        a.mov_r(2, 0)
        a.cmp_i(3, 0)
        a.bcc16("eq", "rp2_noc")
        a.adds_i(2, 0x80)
        a.label("rp2_noc")
        a.ldrb_i(1, 6, spec.cache_off)
        if ar and ext.rf2_setch_va:
            a.push([5], lr=True)
            a.ldr_lit(5, EXT_RAM_AR_SYNCED)
            a.ldrb_i(5, 5, 0)
            a.cmp_r(3, 5)
            a.bcc16("eq", "rp2_done")
            a.ldr_lit(5, EXT_RAM_AR_SYNCED)
            a.strb_i(3, 5, 0)
            a.push([0, 1, 2, 3], lr=False)
            a.movs(0, 0x06)
            a.movs(1, 0x04)                 # ar_write_reg_hook 会按 mode==2 自动转为 12，否则 4
            a.bl(spec.sync2.write_reg_va)
            a.movs(0, 0x08)
            a.movs(1, 0x00)                 # ar_write_reg_hook 会按 mode==2 自动置位 0x40
            a.bl(spec.sync2.write_reg_va)
            a.ldrb_i(0, 4, ext.ch_off)
            a.bl(ext.rf2_setch_va)          # 自动施加/撤销频偏 + SCAL + SFRX + SRX
            a.pop([0, 1, 2, 3], pc=False)
            a.eor_i(1, 2, 1)                # 强制触发 caller 重新写 SYNC1/SYNC0
            a.label("rp2_done")
            a.pop([5], pc=True)
        else:
            a.bx_lr()

    units.append(("rf2_poll", u_rf2_poll))

    if ext.rf1_poll_va:
        def u_rf1_poll(a: _ThumbAsm, _s: dict[str, int]) -> None:
            # RF1 轮询挂钩: 入参 r6=settings_addr, r4=rf1_state; 出参 r0=id, r1=old_cache, r2=new_cache
            a.label("rf1_poll_hook")
            a.ldrb_i(0, 6, spec.id_off)
            a.ldrb_i(3, 6, spec.mask_off)
            a.mov_r(2, 0)
            a.cmp_i(3, 0)
            a.bcc16("eq", "rp1_noc")
            a.adds_i(2, 0x80)
            a.label("rp1_noc")
            a.ldrb_i(1, 4, ext.rf1_cache_off)
            a.bx_lr()

        units.append(("rf1_poll", u_rf1_poll))

    # --- B) 独立第 16 行 KEY 菜单（创建 + SET 一键切换 + 刷新 + mtask 脏检查 + BM 焦点） ---
    if ext.row14_va:
        def u_menu_create15(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("create_row15_hook")
            a.raw(ext.row14_orig12)
            a.push([0, 1, 2, 3, 4, 5, 6, 7], lr=True)
            a.sub_sp(16)
            # 1) 创建行容器 box_create(parent, align=2, x=0, y=row15_y, w=row_w, h=row_h)
            if has_rx:
                a.movw(3, ext.row15_y)
                a.str_sp(3, 12)
                a.label("next_setting")
            a.movw(0, ext.row_w)
            a.movs(1, ext.row_h)
            a.str_sp(0, 0)
            a.str_sp(1, 4)
            a.ldr_sp(0, 52 + ext.menu_parent_sp)
            a.movs(1, 2)
            a.movs(2, 0)
            if has_rx:
                a.ldr_sp(3, 12)
            else:
                a.movw(3, ext.row15_y)
            a.bl(ext.box_create_va)
            a.mov_r(6, 0)                   # r6 = row15 container
            # 2) 设置与原版一致的圆角深灰行样式（默认未选中边框透明）
            a.movw(1, 0x18E3)               # #1D1D1D RGB565
            a.movs(2, 0)
            a.bl(ext.style_bg_col_va)
            a.mov_r(0, 6)
            a.movs(1, 0xFF)
            a.movs(2, 0)
            a.bl(ext.style_bg_opa_va)
            a.mov_r(0, 6)
            a.movs(1, 0x0F)
            a.movs(2, 0)
            a.bl(ext.style_rad_va)
            a.mov_r(0, 6)
            a.movs(1, 0)
            a.movs(2, 0)
            a.bl(ext.style_b_opa_va)
            a.mov_r(0, 6)
            a.movw(1, 0xFFFF)               # 白色高亮边框
            a.movs(2, 0)
            a.bl(ext.style_b_col_va)
            a.mov_r(0, 6)
            a.movs(1, 2)
            a.movs(2, 0)
            a.bl(ext.style_b_w_va)
            # 3) 创建左侧标题与右侧值标签 (lbl_create: [sp]=font, [sp+4]=color_u16, [sp+8]=text)
            a.ldr_lit(4, ext.font_cn_va)
            a.movw(5, 0xFFFF)
            a.adr(7, "mk_init_t")
            a.str_sp(4, 0)
            a.str_sp(5, 4)
            a.str_sp(7, 8)
            a.mov_r(0, 6)
            a.movs(1, 7)                    # LV_ALIGN_LEFT_MID
            a.movs(2, 0x34)
            a.movs(3, 0)
            a.bl(ext.lbl_create_va)
            a.mov_r(7, 0)                   # r7 = title15
            a.str_sp(4, 0)
            a.str_sp(5, 4)
            a.adr(1, "mk_init_v")
            a.str_sp(1, 8)
            a.mov_r(0, 6)
            a.movs(1, 8)                    # LV_ALIGN_RIGHT_MID
            a.movs(2, 10)
            a.rsb_i(2, 2, 0)                # x = -10
            a.movs(3, 0)
            a.bl(ext.lbl_create_va)         # r0 = val15
            # 4) 保存指针到 menu_sb[15]（AD600BMII 存 EXT_RAM_BM_*）
            if ext.mtask_is_bm:
                a.ldr_lit(4, EXT_RAM_BM_ROW15)
                a.str_i(6, 4, 0)
                a.str_i(7, 4, 4)
                a.str_i(0, 4, 8)
            else:
                if has_rx:
                    a.ldr_sp(3, 12)
                    a.movw(2, ext.row15_y)
                    a.cmp_r(3, 2)
                    a.bcc16("ne", "bind_rx")
                a.ldr_lit(4, ext.menu_sb)
                a.str_i(6, 4, 0x44)
                a.str_i(7, 4, 0x84)
                a.str_i(0, 4, 0xC4)
                if has_rx:
                    a.adds_i(3, ext.row_h + 4)
                    a.str_sp(3, 12)
                    a.b16("next_setting")
                    a.label("bind_rx")
                    a.ldr_lit(4, proii_rx.ROW)
                    a.str_i(6, 4, 0)
                    a.str_i(7, 4, 4)
                    a.str_i(0, 4, 8)
                    a.mov_r(0, 7)
                    a.adr(1, "mk_rx_t")
                    a.bl(ext.lv_label_set_text_va)
            a.add_sp(16)
            a.pop([0, 1, 2, 3, 4, 5, 6, 7], pc=True)
            a.cstr("mk_init_t", "KEY")
            a.cstr("mk_init_v", "Off")
            if has_rx:
                a.cstr("mk_rx_t", "TTL RX")

        def u_menu_set_d0(a: _ThumbAsm, _s: dict[str, int]) -> None:
            # 1) SET 按键一键切换第 16 行 (cursor==15): 0 -> 1 -> (2 if ar) -> 0，同时清除 ATK 告警
            a.label("set_d0_hook")
            if has_rx:
                a.cmp_i(0, 16)
                a.bcc16("ne", "sd_key")
                proii_rx.toggle(a, EXT_RAM_NTTL)
                # The native task repaints when the KEY shadow differs.
                a.ldr_lit(2, EXT_RAM_MENU_KEY_SH)
                a.movs(3, 0xFF)
                a.strb_i(3, 2)
                a.b(ext.set_done_va)
                a.label("sd_key")
            a.cmp_i(0, 15)
            a.bcc16("ne", "sd_orig")
            a.ldr_lit(2, spec.settings_addr)
            a.ldrb_i(3, 2, spec.mask_off)
            a.adds_i(3, 1)
            a.cmp_i(3, max_key_mode)
            a.bcc16("ls", "sd_st")
            a.movs(3, 0)
            a.label("sd_st")
            a.strb_i(3, 2, spec.mask_off)
            a.ldr_lit(2, EXT_RAM_ATK_ALARM)
            a.movs(3, 0)
            a.strb_i(3, 2, 0)
            a.b(ext.set_done_va)
            a.label("sd_orig")
            a.raw(ext.set_d0_orig6)
            a.b(ext.set_d0_va + 6)

        def u_menu_mtask_chk(a: _ThumbAsm, _s: dict[str, int]) -> None:
            # 2) mtask 脏检查挂钩：settings[key_off] 变化时立即刷新菜单文本与颜色
            a.label("mtask_chk_hook")
            if ext.mtask_chk_kind == "ad300":
                a.push([0, 1], lr=False)
                a.ldr_lit(0, spec.settings_addr)
                a.ldrb_i(0, 0, spec.mask_off)
                a.ldr_lit(1, EXT_RAM_MENU_KEY_SH)
                a.ldrb_i(3, 1, 0)
                a.cmp_r(0, 3)
                a.bcc16("eq", "mc_same")
                a.strb_i(0, 1, 0)
                a.movs(2, 1)
                a.label("mc_same")
                a.pop([0, 1], pc=False)
                a.cmp_i(2, 0)
                a.bcc("eq", ext.mtask_chk_va - 0xB8)  # 0x0801BDB2
                a.b(ext.mtask_chk_va + 4)
            else:
                dirty_reg = 2 if ext.mtask_chk_kind == "cbz2" else 1
                a.push([0, 3], lr=True)
                a.ldr_lit(0, spec.settings_addr)
                a.ldrb_i(0, 0, spec.mask_off)
                a.ldr_lit(3, EXT_RAM_MENU_KEY_SH)
                a.ldrb_i(3, 3, 0)
                a.cmp_r(0, 3)
                a.bcc16("eq", "mc_same")
                a.ldr_lit(3, EXT_RAM_MENU_KEY_SH)
                a.strb_i(0, 3, 0)
                a.movs(dirty_reg, 1)
                a.label("mc_same")
                a.cmp_i(dirty_reg, 0)
                a.bcc16("eq", "mc_ret")
                a.bl(ext.menu_refresh_va)
                a.label("mc_ret")
                a.pop([0, 3], pc=True)

        def u_menu_bm_focus(a: _ThumbAsm, _s: dict[str, int]) -> None:
            # 3) AD600BMII 独立第 16 行高亮与滚动聚焦辅助
            a.label("bm_mc_focus_hook")
            a.push([6], lr=True)
            a.ldrb_i(6, 5, 0)               # r6 = menu_cur
            a.movs(1, 0)                    # anim = 0
            a.b16("bm_foc_core")
            a.label("bm_mtask_focus_hook")
            a.mov_r(5, 8)
            a.push([6], lr=True)
            a.ldrb_i(6, 5, 0x0D)            # r6 = new cur
            a.movs(1, 1)                    # anim = 1
            a.label("bm_foc_core")
            a.push([1], lr=False)           # save anim
            a.ldr_lit(0, EXT_RAM_BM_ROW15)
            a.ldr_i(0, 0, 0)
            a.cmp_i(0, 0)
            a.bcc16("eq", "bm_no15")
            a.movs(1, 0)
            a.movs(2, 0)
            a.bl(ext.style_b_opa_va)
            a.label("bm_no15")
            a.cmp_i(6, 15)
            a.bcc16("ne", "bm_not15")
            a.ldr_lit(6, EXT_RAM_BM_ROW15)
            a.ldr_i(6, 6, 0)
            a.b16("bm_do_hi")
            a.label("bm_not15")
            a.adds_i(6, 1)                  # [r4 + 4 + cur*4] == [r4 + (cur+1)*4]
            a.ldr_idx4(6, 4, 6)
            a.label("bm_do_hi")
            a.mov_r(0, 6)
            a.movs(1, 0xFF)
            a.movs(2, 0)
            a.bl(ext.style_b_opa_va)
            a.pop([1], pc=False)            # anim
            a.mov_r(0, 6)
            a.bl(ext.scroll_to_view_va)
            a.pop([6], pc=True)

        def u_menu_refresh(a: _ThumbAsm, _s: dict[str, int]) -> None:
            # menu_refresh 尾挂钩：更新 title15 与 val15（中英文零豆腐块 + 金/青色区分）后恢复栈并返回
            a.label("menu_refresh_key")
            if has_rx:
                a.bl(_s.get("rx_refresh", 0x08020000))
            if ext.mtask_is_bm:
                a.ldr_lit(4, EXT_RAM_BM_TITLE15)
                a.ldr_i(6, 4, 0)            # title15
                a.ldr_i(7, 4, 4)            # val15
            else:
                a.ldr_lit(4, ext.menu_sb)
                a.ldr_i(6, 4, 0x84)         # title15
                a.ldr_i(7, 4, 0xC4)         # val15
            a.cmp_i(6, 0)
            a.bcc16("eq", "mr_exit")
            a.ldr_lit(4, spec.settings_addr)
            a.ldrb_i(5, 4, 0x0C)            # r5 = lang (0=CN, else EN)
            a.ldrb_i(4, 4, spec.mask_off)   # r4 = key_mode (0/1/2)
            a.ldr_lit(0, EXT_RAM_MENU_KEY_SH)
            a.strb_i(4, 0, 0)
            # 设置 title15
            a.cmp_i(5, 0)
            a.bcc16("ne", "mr_t_en")
            a.adr(1, "s_t_cn")
            a.ldr_lit(3, ext.font_cn_va)
            a.b16("mr_t_set")
            a.label("mr_t_en")
            a.adr(1, "s_t_en")
            a.ldr_lit(3, ext.font_en_va)
            a.label("mr_t_set")
            a.push([3], lr=False)
            a.mov_r(0, 6)
            a.bl(ext.lv_label_set_text_va)
            a.pop([1], pc=False)
            a.push([1], lr=False)           # 保留当前语言字库指针给 val15
            a.movs(2, 0)
            a.mov_r(0, 6)
            a.bl(ext.lv_set_text_font_va)
            # 设置 val15 文本与颜色
            a.cmp_i(4, 0)
            a.bcc16("eq", "mr_v0")
            if ar:
                a.cmp_i(4, 2)
                a.bcc16("eq", "mr_v2")
            # mode == 1: 开 / On (金色 0xFEA0)
            a.movw(6, 0xFEA0)
            a.cmp_i(5, 0)
            a.bcc16("ne", "mr_v1e")
            a.adr(1, "s_on_cn")
            a.b16("mr_v_set")
            a.label("mr_v1e")
            a.adr(1, "s_on_en")
            a.b16("mr_v_set")
            if ar:
                a.label("mr_v2")
                a.movw(6, 0x073F)           # 青色 #00E5FF
                a.cmp_i(5, 0)
                a.bcc16("ne", "mr_v2e")
                a.adr(1, "s_ar_cn")
                a.b16("mr_v_set")
                a.label("mr_v2e")
                a.adr(1, "s_ar_en")
                a.b16("mr_v_set")
            a.label("mr_v0")
            a.movw(6, 0xFFFF)               # 白色 #FFFFFF
            a.cmp_i(5, 0)
            a.bcc16("ne", "mr_v0e")
            a.adr(1, "s_off_cn")
            a.b16("mr_v_set")
            a.label("mr_v0e")
            a.adr(1, "s_off_en")
            a.label("mr_v_set")
            a.mov_r(0, 7)
            a.bl(ext.lv_label_set_text_va)
            a.pop([1], pc=False)            # font_cn / font_en
            a.movs(2, 0)
            a.mov_r(0, 7)
            a.bl(ext.lv_set_text_font_va)
            a.mov_r(1, 6)                   # RGB565 color
            a.movs(2, 0)
            a.mov_r(0, 7)
            a.bl(ext.lv_set_text_color_va)
            a.label("mr_exit")
            a.raw(ext.mref_pop_orig6)
            a.cstr("s_t_cn", "KEY模式")
            a.cstr("s_t_en", "KEY")
            a.cstr("s_off_cn", "关")
            a.cstr("s_off_en", "Off")
            a.cstr("s_on_cn", "开")
            a.cstr("s_on_en", "On")
            if ar:
                a.cstr("s_ar_cn", "抗重放")
                a.cstr("s_ar_en", "AR-ON")

        units.append(("menu_create15", u_menu_create15))
        units.append(("menu_set_d0", u_menu_set_d0))
        units.append(("menu_mtask_chk", u_menu_mtask_chk))
        if ext.mtask_is_bm:
            units.append(("menu_bm_focus", u_menu_bm_focus))
        units.append(("menu_refresh", u_menu_refresh))
        if has_rx:
            units.append(("rx_refresh", lambda a, _: proii_rx.refresh(a, spec, EXT_RAM_NTTL)))
            units.append(("rx_focus", lambda a, _: proii_rx.focus(a, ext)))

    # --- C) EEPROM 持久化 (eep[0x1A] <-> settings[0x15]) + 恢复出厂清零 ---
    if ext.eep_pack_va:
        def u_eep_pd(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("eep_pack_hook")
            if ext.mtask_is_bm:
                a.push([3], lr=False)
                a.ldrb_i(3, 0, spec.mask_off)
                a.strb_i(3, 2, 0x1A)
                a.pop([3], pc=False)
            else:
                a.push([2], lr=False)
                a.ldrb_i(2, 1, spec.mask_off)
                a.strb_i(2, 0, 0x1A)
                if has_rx:
                    a.ldr_lit(2, EXT_RAM_NTTL)
                    a.ldrb_i(2, 2, proii_rx.OFFSET)
                    a.strb_i(2, 0, proii_rx.EEPROM)
                a.pop([2], pc=False)
            a.raw(ext.eep_pack_orig4)
            a.bx_lr()

            a.label("eep_dirty_hook")
            if has_rx:
                a.ldrb_i(1, 2, proii_rx.EEPROM)
                a.ldr_lit(3, EXT_RAM_NTTL)
                a.ldrb_i(3, 3, proii_rx.OFFSET)
                a.cmp_r(1, 3)
                a.bcc16("eq", "ed_rx_same")
                a.movs(0, 1)
                a.label("ed_rx_same")
            if ext.mtask_is_bm:
                a.ldrb_i(1, 3, 0x1A)
                a.ldrb_i(2, 6, spec.mask_off)
                a.cmp_r(1, 2)
            else:
                a.ldrb_i(1, 2, 0x1A)
                a.ldrb_i(3, 6, spec.mask_off)
                a.cmp_r(1, 3)
            a.bcc16("eq", "ed_same")
            a.movs(0, 1)
            a.label("ed_same")
            a.raw(ext.eep_dirty_orig6)
            a.bx_lr()

        def u_eep_lr(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("eep_load_hook")
            a.raw(ext.eep_load_orig)
            a.push([2, 3], lr=False)
            a.ldrb_i(2, ext.eep_load_reg, 0x1A)
            a.cmp_i(2, max_key_mode)
            a.bcc16("ls", "el_ok")
            a.movs(2, 0)                    # 擦除态 0xFF 默认复位为 KEY=OFF
            a.label("el_ok")
            a.ldr_lit(3, spec.settings_addr)
            a.strb_i(2, 3, spec.mask_off)
            if has_rx:
                proii_rx.restore(a, ext.eep_load_reg, proii_rx.EEPROM, 2, 3, EXT_RAM_NTTL)
            a.pop([2, 3], pc=False)
            a.bx_lr()

            a.label("fac_rst_hook")
            a.raw(ext.fac_rst_orig4)        # r0==0, r1==settings
            a.strb_i(0, 1, spec.mask_off)
            a.push([3], lr=False)
            a.ldr_lit(3, EXT_RAM_BASE)
            a.strb_i(0, 3, 0x00)            # EXT_RAM_OD11 = 0
            a.strb_i(0, 3, 0x0D)            # EXT_RAM_ATK_ALARM = 0
            if has_rx:
                a.strb_i(0, 3, EXT_RAM_NTTL + proii_rx.OFFSET - EXT_RAM_BASE)
            a.pop([3], pc=False)
            a.bx_lr()

        units.append(("eep_pd", u_eep_pd))
        units.append(("eep_lr", u_eep_lr))

    # --- D) RF 0xA9 0xFE (1.1/1) 遥控接收 + 传统 1/3 档清理 OD11 ---
    if ext.rf_a9_va and (u1024 or od11):
        def u_rf_rx_pwr(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("rf_a9_hook")
            a.cmp_i(2, 0xFE)
            a.bcc16("ne", "ra9_norm")
            a.movs(2, 0)                    # mpwr = 0 (1/1 基值)
            if od11:
                a.movs(0, 0)
                a.lsls_i(1, 3, 27)          # bit 4 = RF HSS 标志
                a.bcc16("mi", "ra9_st_od")
                if ext.dial_kind == "ad300":
                    a.cmp_i(5, 1)
                    a.bcc16("eq", "ra9_st_od")
                a.ldr_lit(1, spec.settings_addr)
                a.ldrb_i(1, 1, 1)           # 本地 HSS 标志
                a.cmp_i(1, 1)
                a.bcc16("eq", "ra9_st_od")
                a.movs(0, 1)                # 非 HSS: 激活 1.1/1
                a.label("ra9_st_od")
                a.ldr_lit(1, EXT_RAM_OD11)
                a.strb_i(0, 1, 0)
            a.b(ext.rf_a9_va + 4)
            a.label("ra9_norm")
            if od11:
                a.ldr_lit(1, EXT_RAM_OD11)
                a.movs(0, 0)
                a.strb_i(0, 1, 0)
            a.cmp_i(2, 0xFF)
            a.bcc("eq", ext.rf_a9_ff_va)
            a.b(ext.rf_a9_va + 4)

            if ext.rf_leg_va and od11:
                a.label("rf_leg_hook")
                a.push([1], lr=False)
                a.ldr_lit(1, EXT_RAM_OD11)
                a.push([2], lr=False)
                a.movs(2, 0)
                a.strb_i(2, 1, 0)
                a.pop([2], pc=False)
                a.pop([1], pc=False)
                a.raw(ext.rf_leg_orig4)
                a.bx_lr()

        units.append(("rf_rx_pwr", u_rf_rx_pwr))

    # --- E) 抗重放 3 层防御核心（192 B 中文回退字库 + 88 B SPECK + CC2500 + 12 B RX 验签） ---
    if ar and ext.rf2_setch_va:
        k128 = struct.pack("<4I", *antireplay.derive_master_key_128(key))
        fdelta = antireplay.derive_cc2500_freq_delta(key)
        speck_code = antireplay.emit_speck64_128_thumb1()

        def u_ar_fb_font(a: _ThumbAsm, s: dict[str, int]) -> None:
            a.align(4)
            a.label("ar_fb_font")
            if "ar_fb_font" in s:
                a.raw(_build_lvgl_fallback_font_32(
                    s["ar_fb_font"], ext.lv_get_glyph_dsc_fmt_va, ext.lv_get_bitmap_fmt_va,
                ))
            else:
                a.raw(bytes(_PROII_AR_FB_SIZE))

        def u_ar_speck(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.align(4)
            a.label("ar_speck_fn")
            a.raw(speck_code)
            a.align(4)
            a.label("ar_k128")
            a.raw(k128)

        def u_ar_wr_1a(a: _ThumbAsm, _s: dict[str, int]) -> None:
            # 1) RF2.write_reg 拦截: mode==2 时强制 PKTLEN=12, PKTCTRL0|=0x40
            a.label("ar_write_reg_hook")
            a.ldr_lit(3, spec.settings_addr)
            a.ldrb_i(3, 3, spec.mask_off)
            a.cmp_i(3, 2)
            a.bcc16("ne", "awr_orig")
            a.cmp_i(0, 0x06)
            a.bcc16("ne", "awr_c8")
            a.movs(1, antireplay.SECURE_PKTLEN)
            a.b16("awr_orig")
            a.label("awr_c8")
            a.cmp_i(0, 0x08)
            a.bcc16("ne", "awr_orig")
            a.orr_i(1, 1, antireplay.CC2500_WHITE_DATA_BIT)
            a.label("awr_orig")
            a.push([0, 1, 4], lr=True)
            a.movs(2, 1)
            a.b(spec.sync2.write_reg_va + 4)

            # 2) RF2 0x1A 盲闪拦截: mode==2 时禁止 1 字节盲闪旁路
            a.label("ar_1a_gate")
            a.ldrb_i(0, ext.rf2_1a_reg, 0)
            a.cmp_i(0, 0x1A)
            a.bcc("ne", ext.rf2_1a_va + 6)
            a.ldr_lit(3, spec.settings_addr)
            a.ldrb_i(3, 3, spec.mask_off)
            a.cmp_i(3, 2)
            a.bcc("ne", ext.rf2_1a_blind_va)
            a.b(ext.rf2_1a_va + 6)

        def u_ar_setch(a: _ThumbAsm, _s: dict[str, int]) -> None:
            # 3) RF2 set_channel 24 位频偏注入（入参 r4 = ch_idx 0..32）
            a.label("ar_setch_hook")
            a.push([5, 6], lr=True)
            a.ldr_lit(5, ext.rf2_ftbl_va)
            a.ldrb_idx(6, 5, 4)             # FREQ2
            a.lsls_i(6, 6, 16)
            a.adds_i(5, 0x21)
            a.ldrb_idx(1, 5, 4)             # FREQ1
            a.orr_lsl(6, 6, 1, 8)
            a.adds_i(5, 0x21)
            a.ldrb_idx(1, 5, 4)             # FREQ0
            a.orrs_r(6, 1)                  # r6 = 24-bit base FREQ
            a.ldr_lit(0, spec.settings_addr)
            a.ldrb_i(0, 0, spec.mask_off)
            a.cmp_i(0, 2)
            a.bcc16("ne", "asc_wr")
            a.ldr_lit(1, fdelta & 0xFFFFFFFF)
            a.adds_r(6, 6, 1)               # 24-bit + signed freq_delta
            a.label("asc_wr")
            a.lsrs_i(1, 6, 16)
            a.uxtb(1, 1)
            a.movs(0, 0x0D)
            a.bl(spec.sync2.write_reg_va)
            a.lsrs_i(1, 6, 8)
            a.uxtb(1, 1)
            a.movs(0, 0x0E)
            a.bl(spec.sync2.write_reg_va)
            a.uxtb(1, 6)
            a.movs(0, 0x0F)
            a.bl(spec.sync2.write_reg_va)
            a.pop([5, 6], pc=True)

        def u_ar_rx(a: _ThumbAsm, s: dict[str, int]) -> None:
            # RF2 RX 12B SPECK-64/128 解密 + MAC 验签 + W=4096 滚动码 + KeeLoq 双帧重同步 + ATK 告警
            a.label("ar_rx_hook")
            a.ldr_lit(2, spec.settings_addr)
            a.ldrb_i(3, 2, spec.mask_off)
            a.cmp_i(3, 2)
            a.bcc("ne", ext.rf2_read_rx_va)  # mode < 2: 原版 4B 直通
            a.push([4, 5, 6, 7], lr=True)
            a.sub_sp(16)                    # [sp+0..7]=blk, [sp+8]=ks_hi, [sp+12]=ks_lo
            a.mov_r(4, 0)                   # r4 = rf2_rx_buf
            a.ldr_lit(5, EXT_RAM_BASE)      # r5 = EXT_RAM_BASE
            a.mov_r(0, 5)
            a.adds_i(0, 0x40)               # EXT_RAM_AR_RXBUF (12B)
            a.movs(1, antireplay.SECURE_PKTLEN)
            a.bl(ext.rf2_read_rx_va)
            # 加载 12B 帧: rxbuf[0..3]=c_word, rxbuf[4..7]=r6(ctr24|meta<<24), rxbuf[8..11]=tag
            a.ldr_i(7, 5, 0x40)             # r7 = c_word
            a.ldr_i(6, 5, 0x44)             # r6 = (meta<<24)|ctr24
            a.ror_i(2, 6, 24)               # r2 = x1 = (ctr24<<8)|meta
            a.ldr_lit(3, spec.settings_addr)
            a.ldrb_i(0, 3, ext.ch_off)      # ch_0based (0..31)
            a.adds_i(0, 1)                  # channel_1based (1..32)
            a.ldrb_i(1, 3, spec.id_off)     # rf_id (0..99)
            a.movw(3, 0xA55A)
            a.orr_lsl(3, 3, 1, 16)
            a.orr_lsl(3, 3, 0, 24)          # r3 = y1 = (ch<<24)|(id<<16)|0xA55A
            a.str_sp(2, 0)                  # blk[0] = x1
            a.str_sp(3, 4)                  # blk[1] = y1
            a.mov_r(0, 13)
            a.ldr_lit(1, s.get("ar_k128", 0x0807FFF4))
            a.bl(s.get("ar_speck_fn", 0x08020000))
            a.ldr_sp(0, 0)                  # ks_hi
            a.ldr_sp(1, 4)                  # ks_lo
            a.str_sp(0, 8)
            a.str_sp(1, 12)
            # Block 2 MAC: x2 = ks_hi ^ c_word, y2 = ks_lo ^ x1
            a.eors_r(0, 7)
            a.ror_i(2, 6, 24)
            a.eors_r(1, 2)
            a.str_sp(0, 0)
            a.str_sp(1, 4)
            a.mov_r(0, 13)
            a.ldr_lit(1, s.get("ar_k128", 0x0807FFF4))
            a.bl(s.get("ar_speck_fn", 0x08020000))
            a.ldr_sp(0, 0)                  # tag_hi
            a.ldr_sp(1, 4)                  # tag_lo
            a.eors_r(0, 1)                  # want_tag
            a.ldr_i(1, 5, 0x48)             # recv_tag
            a.cmp_r(0, 1)
            a.bcc16("ne", "ar_atk")
            # 滑动窗口 W=4096 + 顶格防永锁 + 4 槽 last_ctr[tx_id] + KeeLoq 双帧重同步
            a.ubfx(0, 6, 0, 24)             # r0 = ctr24
            a.cmp_i(0, 0)
            a.bcc16("eq", "ar_atk")
            a.lsrs_i(3, 0, 8)
            a.adds_i(3, 1)
            a.lsrs_i(3, 3, 16)
            a.bcc16("ne", "ar_atk")         # rx_ctr >= 0xFFFF00 -> 顶格防永锁拦截!
            a.ubfx(1, 6, 24, 2)             # r1 = tx_id (0..3)
            a.lsls_i(1, 1, 2)               # r1 = slot_byte_off (0,4,8,12)
            a.mov_r(2, 5)
            a.adds_i(2, 0x20)               # &last_ctr[0]
            a.ldr_idx(3, 2, 1)              # prev = last_ctr[slot]
            a.cmp_i(3, 0)
            a.bcc16("eq", "ar_ok")          # 首帧直接接受
            a.cmp_r(0, 3)
            a.bcc16("ls", "ar_atk")         # ctr <= prev -> 重放攻击告警!
            a.subs_r(6, 0, 3)               # diff = ctr - prev (>= 1)
            a.subs_i(6, 1)
            a.lsrs_i(6, 6, 12)              # (diff-1)>>12 == 0 <=> diff <= 4096
            a.bcc16("eq", "ar_ok")
            # 超窗 -> KeeLoq 双帧重同步
            a.mov_r(3, 5)
            a.adds_i(3, 0x30)               # &cand_ctr[0]
            a.ldr_idx(6, 3, 1)
            a.cmp_i(6, 0)
            a.bcc16("eq", "ar_arm")
            a.adds_i(6, 1)
            a.cmp_r(0, 6)
            a.bcc16("eq", "ar_ok")
            a.label("ar_arm")
            a.str_idx(0, 3, 1)
            a.b16("ar_drop")
            a.label("ar_ok")
            a.str_idx(0, 2, 1)              # last_ctr[slot] = ctr
            a.mov_r(3, 5)
            a.adds_i(3, 0x30)
            a.movs(0, 0)
            a.str_idx(0, 3, 1)              # cand_ctr[slot] = 0
            a.ldr_sp(1, 12)                 # ks_lo
            a.eors_r(7, 1)                  # payload4 = c_word ^ ks_lo
            a.str_i(7, 4, 0)                # 写回解密后的 4B 载荷
            a.b16("ar_ret")
            a.label("ar_atk")
            a.movs(0, 1)
            a.strb_i(0, 5, 0x0D)            # EXT_RAM_ATK_ALARM = 1
            a.label("ar_drop")
            a.movs(0, 0)
            a.str_i(0, 4, 0)                # 清零接收缓冲丢弃
            a.label("ar_ret")
            a.add_sp(16)
            a.pop([4, 5, 6, 7], pc=True)

        units.append(("ar_fb_font", u_ar_fb_font))
        units.append(("ar_speck", u_ar_speck))
        units.append(("ar_wr_1a", u_ar_wr_1a))
        units.append(("ar_setch", u_ar_setch))
        units.append(("ar_rx", u_ar_rx))

    if u1024 or od11:
        def u_m_pulse(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("m_pulse_helper")
            a.push([6, 7], lr=True)
            a.sxtb(6, 0)
            a.cmp_i(6, 0)
            a.bcc16("ge", "mp_nonneg")
            if u1024:
                a.movs(7, 10)
                a.rsb_i(7, 7, 0)
                a.cmp_r(6, 7)
                a.bcc16("ge", "mp_neg_ok")
                a.mov_r(6, 7)
                a.label("mp_neg_ok")
                a.lsls_i(6, 6, 1)
                a.mov_r(7, ext.pulse_tbl_reg)
                a.adds_r(7, 7, 6)
                a.ldrh_i(0, 7, 0)
                a.pop([6, 7], pc=True)
            else:
                a.movs(6, 0)
            a.label("mp_nonneg")
            if not ext.pulse_is_bm:
                a.cmp_i(1, 2)
                a.bcc16("ne", "mp_norm")
                a.ldrh_idx2(0, 4, 6)
                a.b16("mp_od")
                a.label("mp_norm")
            a.ldrh_idx2(0, ext.pulse_tbl_reg, 6)
            a.label("mp_od")
            if od11:
                a.cmp_i(6, 0x5A)
                a.bcc16("ne", "mp_ret")
                if ext.pulse_is_bm:
                    a.ldr_lit(7, ext.mode_ram)
                    a.ldrb_i(7, 7, 0)
                    a.and_i(7, 7, 3)
                    a.cmp_i(7, 1)
                    a.bcc16("ne", "mp_ret")
                a.ldr_lit(7, EXT_RAM_OD11)
                a.ldrb_i(7, 7, 0)
                a.cmp_i(7, 0)
                a.bcc16("eq", "mp_ret")
                a.lsls_i(0, 0, 3)
                a.movs(7, 5)
                a.udiv(0, 0, 7)
            a.label("mp_ret")
            a.pop([6, 7], pc=True)

        units.append(("m_pulse", u_m_pulse))

        if od11:
            def u_igbt_clamp(a: _ThumbAsm, _s: dict[str, int]) -> None:
                # 叶函数 scale_igbt (bx lr) 安全跳出/跳回（零 BL，绝不破坏 LR！）
                a.label("igbt_clamp_helper")
                a.ldr_lit(0, EXT_RAM_OD11)
                a.ldrb_i(0, 0, 0)
                a.cmp_i(0, 0)
                a.bcc16("eq", "ic_norm")
                a.movw(0, ext.scale_igbt_od_clamp)
                a.b(ext.scale_igbt_clamp_va + 4)
                a.label("ic_norm")
                a.movw(0, ext.scale_igbt_orig_clamp)
                a.b(ext.scale_igbt_clamp_va + 4)

            units.append(("igbt_clamp", u_igbt_clamp))

        def u_dur_lookup(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("dur_lookup_helper")
            a.push([3], lr=False)
            a.sxtb(2, 2)
            a.cmp_i(2, 0)
            a.bcc16("ge", "dl_nonneg")
            if u1024:
                a.movs(3, 10)
                a.rsb_i(3, 3, 0)
                a.cmp_r(2, 3)
                a.bcc16("ge", "dl_neg_ok")
                a.mov_r(2, 3)
                a.label("dl_neg_ok")
                a.lsls_i(2, 2, 1)
                a.adds_r(3, 0, 2)
                a.ldrh_i(2, 3, 0)
                a.pop([3], pc=False)
                a.bx_lr()
            else:
                a.movs(2, 0)
            a.label("dl_nonneg")
            a.mov_r(3, 2)
            a.ldrh_idx2(2, 0, 2)
            if od11:
                a.cmp_i(3, 0x5A)
                a.bcc16("ne", "dl_ret")
                a.ldr_lit(3, EXT_RAM_OD11)
                a.ldrb_i(3, 3, 0)
                a.cmp_i(3, 0)
                a.bcc16("eq", "dl_ret")
                a.lsls_i(2, 2, 3)
                a.movs(3, 5)
                a.udiv(2, 2, 3)
            a.label("dl_ret")
            a.pop([3], pc=False)
            a.bx_lr()

        units.append(("dur_lookup", u_dur_lookup))

        rom_hide_ret = ext.fmtp_ret_va - 0x10

        def u_fmt_power_main(a: _ThumbAsm, s: dict[str, int]) -> None:
            # 拆分为主分支（HSS清OD11 + 1.1/1 显示 + 正常恢复 "1" + 公共显示尾段）与 1/1024 子分支
            a.label("fmt_power_hook")
            a.mov_r(4, 0)
            a.ldr_lit(7, spec.settings_addr)
            a.ldrb_i(1, 7, 1)
            a.cmp_i(1, 1)
            a.bcc16("ne", "fp_nohss")
            a.ldr_lit(2, EXT_RAM_OD11)
            a.movs(3, 0)
            a.strb_i(3, 2, 0)
            a.label("fp_nohss")
            a.ldrb_i(7, 7, 6)
            if u1024 and ext.font_39_va and ext.font_giant_va:
                # 动态字体缩放：仅 1/1024 分数显示切至 FONT_39（防 4 位分母溢出 320px 屏宽），其余恢复原版巨型字库
                a.ldr_lit(1, ext.font_giant_va)
                a.cmp_i(7, 0)
                a.bcc16("eq", "fp_font_set")
                a.cmp_i(4, 0x5A)
                a.bcc16("ls", "fp_font_set")
                a.cmp_i(4, 0x64)
                a.bcc16("hi", "fp_font_set")
                a.ldr_lit(1, ext.font_39_va)
                a.label("fp_font_set")
                a.movs(2, 0)
                a.mov_r(0, 6)
                a.bl(ext.lv_set_text_font_va)
            if od11:
                a.cmp_i(4, 0)
                a.bcc16("ne", "fp_chk1024")
                a.ldr_lit(2, EXT_RAM_OD11)
                a.ldrb_i(2, 2, 0)
                a.cmp_i(2, 0)
                a.bcc16("eq", "fp_norm")
                a.cmp_i(7, 0)
                a.bcc16("eq", "fp_od_dec")
                a.adr(1, "s_1p1")
                a.mov_r(0, 8)
                a.bl(ext.lv_label_set_text_va)
                a.adr(1, "s_1")
                a.mov_r(0, 6)
                a.bl(ext.lv_label_set_text_va)
                a.adr(1, "s_sp")
                a.mov_r(0, 5)
                a.bl(ext.lv_label_set_text_va)
                a.b16("fp_show_ret")
                a.label("fp_od_dec")
                a.adr(1, "s_10p1")
                a.mov_r(0, 6)
                a.bl(ext.lv_label_set_text_va)
                a.b(rom_hide_ret)

            a.label("fp_chk1024")
            if u1024:
                a.cmp_i(4, 0x5A)
                a.bcc("hi", s.get("fmt_power_1024", 0x08020000))

            a.label("fp_norm")
            if od11:
                a.cmp_i(7, 0)
                a.bcc16("eq", "fp_orig")
                a.adr(1, "s_1")
                a.mov_r(0, 8)
                a.bl(ext.lv_label_set_text_va)
            a.label("fp_orig")
            a.cmp_i(4, 0x5A)
            a.bcc("hi", ext.fmtp_ret_va)
            a.rsb_i(0, 4, 0x5A)
            a.b(ext.fmtp_hook_va + 8)

            a.label("fp_show_ret")
            a.movs(1, 1)
            a.mov_r(0, 8)
            a.bl(ext.lv_obj_clear_flag_va)
            a.movs(1, 1)
            a.mov_r(0, 5)
            a.bl(ext.lv_obj_clear_flag_va)
            a.b(ext.fmtp_ret_va)

            a.label("s_1p1")
            a.raw(b"1.")
            a.label("s_1")
            a.raw(b"1\x00")
            a.cstr("s_sp", " ")
            if od11:
                a.cstr("s_10p1", "10.1")

        units.append(("fmt_power_main", u_fmt_power_main))

        if u1024:
            def u_fmt_power_1024(a: _ThumbAsm, s: dict[str, int]) -> None:
                a.label("fmt_power_1024")
                a.cmp_i(4, 0x64)
                a.bcc16("ls", "fp_1024_ok")
                a.b(ext.fmtp_ret_va)
                a.label("fp_1024_ok")
                a.rsb_i(3, 4, 0x64)
                a.cmp_i(7, 0)
                a.bcc16("eq", "fp_1024_dec")
                a.push([3], lr=False)
                a.adr(1, "s_1b")
                a.mov_r(0, 8)
                a.bl(ext.lv_label_set_text_va)
                a.adr(1, "s_1024")
                a.mov_r(0, 6)
                a.bl(ext.lv_label_set_text_va)
                a.pop([3], pc=False)
                a.cmp_i(3, 0)
                a.bcc16("ne", "fp_1024_f")
                a.adr(1, "s_spb")
                a.mov_r(0, 5)
                a.bl(ext.lv_label_set_text_va)
                a.b(s.get("fp_show_ret", 0x08020000))
                a.label("fp_1024_f")
                a.adr(2, "s_0df")
                a.movs(1, 10)
                a.mov_r(0, 13)
                a.bl(ext.snprintf_va)
                a.mov_r(1, 13)
                a.mov_r(0, 5)
                a.bl(ext.lv_label_set_text_va)
                a.b(s.get("fp_show_ret", 0x08020000))
                a.label("fp_1024_dec")
                a.adr(2, "s_0df")
                a.movs(1, 10)
                a.mov_r(0, 13)
                a.bl(ext.snprintf_va)
                a.mov_r(1, 13)
                a.mov_r(0, 6)
                a.bl(ext.lv_label_set_text_va)
                a.b(rom_hide_ret)
                a.cstr("s_1b", "1")
                a.cstr("s_spb", " ")
                a.cstr("s_1024", "1024")
                a.cstr("s_0df", "0.%d")

            units.append(("fmt_power_1024", u_fmt_power_1024))

        max_norm = 0x64 if u1024 else 0x5A

        def u_dial_core(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("dial_step_core")
            a.push([3, 4, 5, 6], lr=False)
            a.ldr_lit(4, ext.mpwr_ram)
            a.ldr_lit(5, EXT_RAM_OD11)
            a.ldrb_i(3, 4, 0)
            a.ldrb_i(6, 5, 0)
            # The independent colour table has fewer entries. HSS by
            # itself disables OD but keeps the selected M power tier.
            a.ldr_lit(7, spec.settings_addr)
            a.ldrb_i(7, 7, 1)
            a.cmp_i(7, 1)
            a.bcc16("ne", "ds_m_limit")
            a.movs(2, 1)
            a.movs(7, 80)
            a.b16("ds_hss_done")
            a.label("ds_m_limit")
            a.movs(7, max_norm)
            a.label("ds_hss_done")
            a.cmp_i(0, 0)
            a.bcc16("ne", "ds_ccw")
            a.cmp_i(2, 0)
            a.bcc16("eq", "ds_cw_norm")
            a.movs(6, 0)
            a.strb_i(6, 5, 0)
            a.cmp_r(3, 7)
            a.bcc16("ls", "ds_cw_sub")
            a.mov_r(3, 7)
            a.b16("ds_store")
            a.label("ds_cw_norm")
            a.cmp_i(3, 0)
            a.bcc16("ne", "ds_cw_from_gt0")
            if od11:
                a.movs(6, 1)
                a.strb_i(6, 5, 0)
            a.b16("ds_store")
            a.label("ds_cw_from_gt0")
            a.movs(6, 0)
            a.strb_i(6, 5, 0)
            a.cmp_i(3, max_norm)
            a.bcc16("ls", "ds_cw_sub")
            a.movs(3, max_norm)
            a.b16("ds_store")
            a.label("ds_cw_sub")
            a.cmp_r(3, 1)
            a.bcc16("hi", "ds_cw_do_sub")
            a.movs(3, 0)
            a.b16("ds_store")
            a.label("ds_cw_do_sub")
            a.subs_r(3, 3, 1)
            a.b16("ds_store")
            a.label("ds_ccw")
            if od11:
                a.cmp_i(3, 0)
                a.bcc16("ne", "ds_ccw_clrod")
                a.cmp_i(6, 0)
                a.bcc16("eq", "ds_ccw_clrod")
                a.movs(6, 0)
                a.strb_i(6, 5, 0)
                a.b16("ds_store")
            a.label("ds_ccw_clrod")
            a.movs(6, 0)
            a.strb_i(6, 5, 0)
            a.adds_r(3, 3, 1)
            a.cmp_r(3, 7)
            a.bcc16("ls", "ds_store")
            a.mov_r(3, 7)
            a.label("ds_store")
            a.strb_i(3, 4, 0)
            a.pop([3, 4, 5, 6], pc=False)
            a.bx_lr()

        units.append(("dial_core", u_dial_core))

        def make_dial_wrap(lbl: str, dir_val: int, step_val: int, hss_mode: str, done_va: int):
            def _u(a: _ThumbAsm, s: dict[str, int]) -> None:
                a.label(lbl)
                a.push([7], lr=False)
                if hss_mode == "ad300_ccw":
                    a.movs(2, 0)
                    a.cmp_i(12, 1)
                    a.bcc16("eq", lbl + "_h1")
                    a.cmp_i(1, 1)
                    a.bcc16("ne", lbl + "_h0")
                    a.label(lbl + "_h1")
                    a.movs(2, 1)
                    a.label(lbl + "_h0")
                elif hss_mode == "ad300_cw":
                    a.cmp_i(8, 1)
                    a.bcc16("eq", lbl + "_h1")
                    a.cmp_i(2, 1)
                    a.bcc16("eq", lbl + "_h1")
                    a.movs(2, 0)
                    a.b16(lbl + "_h0")
                    a.label(lbl + "_h1")
                    a.movs(2, 1)
                    a.label(lbl + "_h0")
                elif hss_mode == "lr_nz":
                    a.mov_r(2, 14)
                elif hss_mode == "fp_nz":
                    a.mov_r(2, 11)
                elif hss_mode == "bm_ccw":
                    a.ldrb_i(2, 0, 3)
                elif hss_mode == "bm_cw":
                    a.ldrb_i(2, 1, 3)
                a.movs(0, dir_val)
                a.movs(1, step_val)
                a.bl(s.get("dial_step_core", 0x08020000))
                a.pop([7], pc=False)
                a.b(done_va)
            return _u

        if ext.dial_kind == "ad300":
            units.append(("dial_ccw_c", make_dial_wrap("dial_ccw_c", 1, 10, "ad300_ccw", ext.dial_ccw_coarse_done_va)))
            units.append(("dial_ccw_f", make_dial_wrap("dial_ccw_f", 1, 1, "ad300_ccw", ext.dial_ccw_fine_done_va)))
            units.append(("dial_cw_c", make_dial_wrap("dial_cw_c", 0, 10, "ad300_cw", ext.dial_cw_coarse_done_va)))
            units.append(("dial_cw_f", make_dial_wrap("dial_cw_f", 0, 1, "ad300_cw", ext.dial_cw_fine_done_va)))
        elif ext.dial_kind in ("ad400", "ad600"):
            units.append(("dial_ccw_f", make_dial_wrap("dial_ccw_f", 1, 1, "lr_nz", ext.dial_ccw_fine_done_va)))
            units.append(("dial_cw_f", make_dial_wrap("dial_cw_f", 0, 1, "fp_nz", ext.dial_cw_fine_done_va)))
        elif ext.dial_kind == "ad600bm":
            units.append(("dial_ccw_f", make_dial_wrap("dial_ccw_f", 1, 1, "bm_ccw", ext.dial_ccw_fine_done_va)))
            units.append(("dial_cw_f", make_dial_wrap("dial_cw_f", 0, 1, "bm_cw", ext.dial_cw_fine_done_va)))

        if u1024:
            def u_prop_clamp(a: _ThumbAsm, _s: dict[str, int]) -> None:
                a.label("prop_clamp_helper")
                if ext.mtask_is_bm:
                    a.push([0], lr=False)
                    a.mov_r(0, 8)
                    a.cmp_i(0, 0x5A)
                    a.bcc16("ls", "pc_ok")
                    a.movs(0, 0x5A)
                    a.label("pc_ok")
                    a.ldrb_idx(1, 1, 0)
                    a.pop([0], pc=False)
                    a.bx_lr()
                else:
                    a.ldrb_i(7, 7, 0)
                    a.cmp_i(7, 0x5A)
                    a.bcc16("ls", "pc_ok")
                    a.movs(7, 0x5A)
                    a.label("pc_ok")
                    a.ldrb_idx(0, 0, 7)
                    a.bx_lr()

            units.append(("prop_clamp", u_prop_clamp))

    if ext.hss_add_b6_sites:
        def u_bm_hss(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("bm_hss_r1")
            a.ldr_lit(1, ext.m91_va + 0xB6)
            a.bx_lr()
            a.label("bm_hss_r2")
            a.ldr_lit(2, ext.m91_va + 0xB6)
            a.bx_lr()

        units.append(("bm_hss", u_bm_hss))

    if (ui or ar) and ext.home_create_img_va:
        face, inset, _, _ = _STUDIO_DISPLAY[spec.device_id]

        def u_ui_badge_create(a: _ThumbAsm, _s: dict[str, int]) -> None:
            # 1) 完整保留原版 Mask 图标：先转发 5 参调用原版 create_img，再创建独立状态栏标签 EXT_RAM_TKEY_LBL
            a.label("create_key_badge")
            a.push([4, 5], lr=True)
            a.mov_r(5, 0)                   # 保存 parent
            a.sub_sp(8)                     # 为第 5 参留栈槽（调用方 [sp] 现位于 [sp+20]）
            a.ldr_sp(4, 20)
            a.str_sp(4, 0)
            a.bl(ext.home_create_img_va)
            a.mov_r(4, 0)                   # r4 = 原版 Mask 图标对象（原封不动返回）
            a.add_sp(8)
            # 创建独立状态栏徽标（初始隐藏，由 home_badge_refresh 动态排版显示 KEY/AR/ATK）
            a.mov_r(0, 5)
            a.bl(ext.lv_label_create_va)
            a.mov_r(5, 0)
            a.ldr_lit(1, EXT_RAM_TKEY_LBL)
            a.str_i(5, 1, 0)
            a.movs(2, 0)
            a.ldr_lit(1, face)
            a.bl(ext.lv_set_text_font_va)
            a.movs(1, 1)
            a.mov_r(0, 5)
            a.bl(ext.lv_obj_add_flag_va)
            a.mov_r(0, 4)                   # 返回原版 Mask 对象
            a.pop([4, 5], pc=True)

        def u_ui_badge_refresh(a: _ThumbAsm, _s: dict[str, int]) -> None:
            # 2) 主屏状态栏刷新挂钩：动态右对齐渲染 金色 KEY / 青色 AR / 红色 ATK（不遮挡 Mask 与造型灯图标）
            a.label("home_badge_refresh")
            a.push([1, 2, 3, 4, 6], lr=True)
            a.ldr_lit(4, EXT_RAM_TKEY_LBL)
            a.ldr_i(4, 4, 0)
            a.cmp_i(4, 0)
            a.bcc16("eq", "hbr_ret")
            if ar:
                a.ldr_lit(0, EXT_RAM_ATK_ALARM)
                a.ldrb_i(0, 0, 0)
                a.cmp_i(0, 0)
                a.bcc16("eq", "hbr_noatk")
                a.adr(6, "s_atk")
                a.movw(1, 0xF9C6)           # 鲜红 #FF3B30
                a.b16("hbr_show")
                a.label("hbr_noatk")
            a.ldr_lit(0, spec.settings_addr)
            a.ldrb_i(0, 0, spec.mask_off)
            if ar:
                a.cmp_i(0, 2)
                a.bcc16("ne", "hbr_chk1")
                a.adr(6, "s_ar")
                a.movw(1, 0x073F)           # 青色 #00E5FF
                a.b16("hbr_show")
                a.label("hbr_chk1")
            if ui:
                a.cmp_i(0, 0)
                a.bcc16("eq", "hbr_hide")
                a.adr(6, "s_key")
                a.movw(1, 0xFEA0)           # 金色 #FFD700
                a.b16("hbr_show")
            a.label("hbr_hide")
            a.movs(1, 1)
            a.mov_r(0, 4)
            a.bl(ext.lv_obj_add_flag_va)
            a.b16("hbr_ret")
            a.label("hbr_show")
            a.movs(2, 0)
            a.mov_r(0, 4)
            a.bl(ext.lv_set_text_color_va)
            a.mov_r(1, 6)
            a.mov_r(0, 4)
            a.bl(ext.lv_label_set_text_va)
            a.movs(1, 1)
            a.mov_r(0, 4)
            a.bl(ext.lv_obj_clear_flag_va)
            # The cursor excludes the battery. Match the native
            # right-aligned icon column, including its reserved inset.
            a.ldrsh_i(2, 5, ext.href_x_off)
            a.subs_i(2, inset)
            a.movs(3, 12)
            a.movs(1, 3)                    # LV_ALIGN_TOP_RIGHT
            a.mov_r(0, 4)
            a.bl(ext.lv_obj_align_va)
            a.ldrh_i(0, 5, ext.href_x_off)
            a.subs_i(0, 34)
            a.strh_i(0, 5, ext.href_x_off)
            a.label("hbr_ret")
            a.ldr_lit(0, ext.mod_on_ram)
            a.ldrb_i(0, 0, 0)
            a.pop([1, 2, 3, 4, 6], pc=True)
            a.cstr("s_key", "KEY")
            if ar:
                a.cstr("s_ar", "AR")
                a.cstr("s_atk", "ATK")

        units.append(("ui_badge_create", u_ui_badge_create))
        units.append(("ui_badge_refresh", u_ui_badge_refresh))

    if led:
        def u_mtask_gate(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("mtask_gate")
            if ext.mtask_is_bm:
                a.push([1], lr=False)
                a.ldr_lit(1, spec.settings_addr)
                a.ldrb_i(1, 1, 4)
                a.cmp_i(1, 2)
                a.bcc16("eq", "mg_flash")
                a.cmp_i(12, 0)
                a.bcc16("ne", "mg_off")
                a.cmp_i(1, 1)
                a.bcc16("ne", "mg_on")
                a.cmp_i(0, 1)
                a.bcc16("eq", "mg_off")
                a.label("mg_on")
                a.movs(0, 0)
                a.pop([1], pc=False)
                a.bx_lr()
                a.label("mg_flash")
                a.cmp_i(12, 0)
                a.bcc16("ne", "mg_on")
                a.cmp_i(0, 0)
                a.bcc16("ne", "mg_on")
                a.label("mg_off")
                a.movs(0, 1)
                a.pop([1], pc=False)
                a.bx_lr()
            else:
                a.ldrh_i(8, 8, 0)
                a.cmp_i(12, 2)
                a.bcc16("eq", "mg_flash")
                a.cmp_i(8, 0)
                a.bcc16("ne", "mg_off")
                a.cmp_i(12, 1)
                a.bcc16("ne", "mg_on")
                a.cmp_i(9, 1)
                a.bcc16("eq", "mg_off")
                a.label("mg_on")
                a.movw(8, 0)
                a.bx_lr()
                a.label("mg_flash")
                a.cmp_i(8, 0)
                a.bcc16("ne", "mg_on")
                a.cmp_i(9, 0)
                a.bcc16("ne", "mg_on")
                a.label("mg_off")
                a.movw(8, 1)
                a.bx_lr()

        def u_trig_led(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("trig_led_helper")
            a.push([0, 1, 2, 3], lr=True)
            a.cmp_i(0, 1)
            a.bcc16("eq", "tl_inter")
            a.cmp_i(0, 2)
            a.bcc16("ne", "tl_ret")
            a.ldr_lit(1, ext.mod_on_ram)
            a.ldrb_i(1, 1, 0)
            a.cmp_i(1, 0)
            a.bcc16("eq", "tl_ret")
            a.ldr_lit(1, ext.supp_ram)
            a.movs(0, 0x32)
            a.strh_i(0, 1, 0)
            if ext.led_gpio_fn:
                a.ldr_lit(0, ext.led_gpio_port)
                a.movw(1, ext.led_gpio_pin)
                a.movs(2, 1)
                a.bl(ext.led_gpio_fn)
            a.ldr_lit(2, ext.mod_state_ram)
            a.ldrb_i(0, 2, ext.target_pct_off)
            if ext.mtask_is_bm:
                a.ldr_lit(1, ext.ct_ram)
                a.ldrb_idx(0, 1, 0)
                a.bl(ext.spwm_va)
            else:
                a.ldr_lit(1, ext.ct_ram)
                a.ldrb_i(1, 1, 0)
                a.subs_i(1, 0x1C)
                a.uxtb(1, 1)
                a.bl(ext.spwm_va)
            a.b16("tl_ret")
            a.label("tl_inter")
            a.bl(ext.poff_va)
            a.ldr_lit(1, ext.supp_ram)
            a.movs(0, 0x32)
            a.strh_i(0, 1, 0)
            a.label("tl_ret")
            a.pop([0, 1, 2, 3], pc=True)

        def u_mmod_cn(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("mmod_cn_sel")
            a.ldrb_i(0, ext.mmod_cn_reg, 4)
            a.cmp_i(0, 2)
            a.bcc16("eq", "mc_fl")
            a.cmp_i(0, 1)
            a.bcc16("eq", "mc_in")
            a.ldr_lit(2, ext.mmod_cn_str_cont)
            a.bx_lr()
            a.label("mc_in")
            a.ldr_lit(2, ext.mmod_cn_str_inter)
            a.bx_lr()
            a.label("mc_fl")
            a.ldr_lit(2, ext.mmod_cn_str_flash)
            a.bx_lr()

        def u_mmod_en(a: _ThumbAsm, _s: dict[str, int]) -> None:
            a.label("mmod_en_sel")
            a.ldrb_i(0, ext.mmod_cn_reg, 4)
            a.cmp_i(0, 2)
            a.bcc16("eq", "me_fl")
            a.cmp_i(0, 1)
            a.bcc16("eq", "me_in")
            a.ldr_lit(2, ext.mmod_en_str_cont)
            a.bx_lr()
            a.label("me_in")
            a.ldr_lit(2, ext.mmod_en_str_inter)
            a.bx_lr()
            a.label("me_fl")
            a.adr(2, "s_flash")
            a.bx_lr()
            a.cstr("s_flash", "Flash")

        units.append(("mtask_gate", u_mtask_gate))
        units.append(("trig_led", u_trig_led))
        units.append(("mmod_cn", u_mmod_cn))
        units.append(("mmod_en", u_mmod_en))

    # 精确多洞装箱器（First-Fit Decreasing + 字面量共享优化，三遍保证最终机器码与符号 100% 精确）
    def _trial_size(c_s: int, c_e: int, ulist: list[tuple[str, object]]) -> int | None:
        a = _ThumbAsm(c_s, c_e, wide_lit=False)
        for _nm, fn in ulist:
            fn(a, {})
        try:
            blob, _ = a.build()
            return len(blob)
        except ValueError:
            return None

    # 测量每个单元独立字节数并按从大到小排序
    sized_units: list[tuple[int, str, object]] = []
    for nm, fn in units:
        a_probe = _ThumbAsm(0x08020000, 0x08020400, wide_lit=False)
        fn(a_probe, {})
        b_probe, _ = a_probe.build()
        sized_units.append((len(b_probe), nm, fn))
    sized_units.sort(key=lambda x: -x[0])

    bins: list[list[tuple[str, object]]] | None = None
    last_err = ""
    for strategy in ("best", "first", "worst"):
        cand_bins: list[list[tuple[str, object]]] = [[] for _ in cave_chunks]
        ok = True
        for _sz, nm, fn in sized_units:
            pick_idx = -1
            pick_score = 10**9 if strategy == "best" else -1
            for idx, (c_s, c_e) in enumerate(cave_chunks):
                used = _trial_size(c_s, c_e, cand_bins[idx] + [(nm, fn)])
                if used is None:
                    continue
                slack = (c_e - c_s) - used
                if strategy == "first":
                    pick_idx = idx
                    break
                if strategy == "best" and slack < pick_score:
                    pick_score = slack
                    pick_idx = idx
                elif strategy == "worst" and slack > pick_score:
                    pick_score = slack
                    pick_idx = idx
            if pick_idx < 0:
                # 确定性单单元腾挪回退：将某洞内一个已装单元迁至其余有余量的洞，为当前单元腾出连续空间
                relocated = False
                for bi in range(len(cave_chunks)):
                    c_si, c_ei = cave_chunks[bi]
                    for u_idx in range(len(cand_bins[bi])):
                        moved = cand_bins[bi][u_idx]
                        trial_i = cand_bins[bi][:u_idx] + cand_bins[bi][u_idx + 1:] + [(nm, fn)]
                        if _trial_size(c_si, c_ei, trial_i) is None:
                            continue
                        for bj in range(len(cave_chunks)):
                            if bj == bi:
                                continue
                            c_sj, c_ej = cave_chunks[bj]
                            if _trial_size(c_sj, c_ej, cand_bins[bj] + [moved]) is not None:
                                cand_bins[bi] = trial_i
                                cand_bins[bj].append(moved)
                                relocated = True
                                break
                        if relocated:
                            break
                    if relocated:
                        break
                if relocated:
                    continue
                last_err = "%s 增强代码洞总容量不足：单元 %s (%d B) 无法装入 %d 个洞" % (
                    spec.device_id, nm, _sz, len(cave_chunks)
                )
                ok = False
                break
            cand_bins[pick_idx].append((nm, fn))
        if ok:
            bins = cand_bins
            break
    if bins is None:
        raise ValueError(last_err)

    # Pass B：固定所有跨洞符号最终地址（t32_bl 恒定 4 B，地址与最终 Pass C 完全一致）
    for (c_s, c_e), ulist in zip(cave_chunks, bins):
        if not ulist:
            continue
        a = _ThumbAsm(c_s, c_e, wide_lit=False)
        for _nm, fn in ulist:
            fn(a, {})
        _blob, lbls = a.build()
        syms.update(lbls)

    # Pass C：带真实跨洞符号发射最终机器码
    chunk_blobs: list[tuple[int, bytes]] = []
    for (c_s, c_e), ulist in zip(cave_chunks, bins):
        if not ulist:
            continue
        a = _ThumbAsm(c_s, c_e, wide_lit=False)
        for _nm, fn in ulist:
            fn(a, syms)
        blob, lbls = a.build()
        for k, v in lbls.items():
            assert syms[k] == v, "跨洞符号 %s 地址漂移: 0x%08X != 0x%08X" % (k, syms[k], v)
        chunk_blobs.append((c_s, blob))

    # ==========================================================================
    # 组装全部补丁点
    # ==========================================================================

    # 1) 写入去重桩 + 各洞机器码
    for fn_va, bias in ext.dedup_fns[:-1]:
        stub = struct.pack("<H", 0x2000 | bias) + t32_bw(fn_va + 2, syms["shared_entry"])
        assert len(stub) == 6
        patches.append((
            _off(fn_va), orig_at(fn_va, 6), stub,
            "脉冲函数 0x%08X 去重桩 (bias=0x%02X → shared_entry 0x%08X)" % (fn_va, bias, syms["shared_entry"]),
        ))
    for dup_va, keep_va, span in all_extra_dedups:
        patches.append((
            _off(dup_va), orig_at(dup_va, 4), t32_bw(dup_va, keep_va),
            "完全相同重复函数 0x%08X 去重跳转 → 0x%08X (释放 %d B 洞)" % (dup_va, keep_va, span - 4),
        ))
    if nttl is not None:
        if nttl["brand"]:
            for site, old in proii_direct.PREPARE[spec.device_id][4]:
                patches.append((_off(site), bytes.fromhex(old), t32_bl(site, syms["ttl_prepare"]),
                                "Refresh TTL width when arming the main flash"))
        for p_lbl, hva, orig8 in (
            ("RF1", nttl["p1_hook"], nttl["p1_orig8"]),
            ("RF2", nttl["p2_hook"], nttl["p2_orig8"]),
        ):
            hook8 = t32_bl(hva, syms["nttl_rx_check"]) + b"\x00\x2b" + orig8[6:8]
            patches.append((
                _off(hva), orig8, hook8,
                "多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) %s 接收挂钩 @ 0x%08X" % (p_lbl, hva),
            ))
    # 共享主体内 TTL bias 挂钩
    ttl_hook = t32_bl(ext.dedup_ttl_cmp_va, syms["ttl_bias_helper"]) + _nop_pad(4)
    patches.append((
        _off(ext.dedup_ttl_cmp_va), ext.dedup_ttl_cmp_orig8, ttl_hook,
        "共享脉冲函数 0x%08X 动态 TTL bias 挂钩" % shared_fn_va,
    ))
    for c_start, blob in chunk_blobs:
        if blob:
            patches.append((
                _off(c_start), orig_at(c_start, len(blob)), blob,
                "回收代码洞 0x%08X 写入增强机器码 %d B" % (c_start, len(blob)),
            ))

    # 2) 重定向所有 M91 引用 -> TTL101 + 20（确保 M91 洞 182 B 零残余引用）
    if ext.sub_b6_sites:
        diff = (ext.ttl101_va + 20) - ext.color91_va
        addw_b = t32_addw(5, 4, diff)
        orig_sub_b6 = bytes.fromhex("a4f1b605")
        for va in ext.sub_b6_sites:
            patches.append((
                _off(va), orig_sub_b6, addw_b,
                "重定向 M91 基址 0x%08X → TTL101+20 (addw r5, r4, #0x%X)" % (va, diff),
            ))
    for lva in ext.m91_lit_vas:
        patches.append((
            _off(lva), struct.pack("<I", ext.m91_va), struct.pack("<I", ext.ttl101_va + 20),
            "重定向 M91 字面量 0x%08X → TTL101+20 (0x%08X)" % (lva, ext.ttl101_va + 20),
        ))
    if ext.rev0_m91_lit_va:
        patches.append((
            _off(ext.rev0_m91_lit_va),
            struct.pack("<I", ext.rev0_ttl101_va - (ext.ttl101_va - ext.m91_va)),
            struct.pack("<I", ext.rev0_ttl101_va + 20),
            "重定向 Rev0 M91 字面量 0x%08X → Rev0_TTL101+20" % ext.rev0_m91_lit_va,
        ))
    for hva, horig4, dst_r in ext.hss_add_b6_sites:
        tgt = syms["bm_hss_r1"] if dst_r == 1 else syms["bm_hss_r2"]
        patches.append((
            _off(hva), horig4, t32_bl(hva, tgt),
            "AD600BMII HSS 表基址保持 0x%08X (r%d = 0x%08X)" % (hva, dst_r, ext.m91_va + 0xB6),
        ))

    # 2B) 固定重定向 font1_lit_va -> font27_va & font1_lit_va+8 -> font_en_va（合并释放 508 B 连续洞，零豆腐块）
    if ext.font1_lit_va and ext.font1_orig_va and ext.font27_va:
        patches.append((
            _off(ext.font1_lit_va),
            struct.pack("<I", ext.font1_orig_va),
            struct.pack("<I", ext.font27_va),
            "主功率分子字库替换 font_1_28 → 超集 font_27 (0x%08X，零豆腐块支持 '1.1' 并释放 248 B 洞)" % ext.font27_va,
        ))
        fslash_va = ext.font1_orig_va - 0xF8
        if ext.font_en_va and struct.unpack_from("<I", orig_data, _off(ext.font1_lit_va + 8))[0] == fslash_va:
            patches.append((
                _off(ext.font1_lit_va + 8),
                struct.pack("<I", fslash_va),
                struct.pack("<I", ext.font_en_va),
                "主功率斜杠字库替换 font_slash_30 → 全 ASCII font_en (0x%08X，零豆腐块并合并释放 508 B 连续洞)" % ext.font_en_va,
            ))

    # 3) Reset_Handler 启动清零 EXT_RAM_BASE (96 B)
    patches.append((
        _off(ext.reset_main_lit_va),
        struct.pack("<I", 0x0800C189),
        struct.pack("<I", syms["boot_init"] | 1),
        "Reset_Handler 启动清零扩展 RAM 0x%08X..0x%08X (%d B) 后跳回 __main"
        % (EXT_RAM_BASE, EXT_RAM_BASE + EXT_RAM_SIZE - 1, EXT_RAM_SIZE),
    ))

    # 3B) 固件版本号升级 -> v9.1.2
    if ext.ver_vas and ext.ver_orig8:
        ver_new8 = b"v9.1.2\x00\x00"
        for vva in ext.ver_vas:
            patches.append((
                _off(vva), ext.ver_orig8, ver_new8,
                "固件版本号显示更新 %r → 'v9.1.2' @ 0x%08X" % (ext.ver_orig8.rstrip(b"\x00").decode(), vva),
            ))

    # 3C) 独立第 16 行 KEY 菜单（不占用 Mask 蒙版）+ EEPROM 持久化 + 恢复出厂
    if ext.row14_va:
        patches.append((
            _off(ext.dial_max_va), b"\x0e", bytes([16 if has_rx else 15]),
            "菜单光标上限包含 KEY 与 TTL RX" if has_rx else "菜单光标上限包含 KEY",
        ))
        patches.append((
            _off(ext.row14_va), ext.row14_orig12,
            t32_bl(ext.row14_va, syms["create_row15_hook"]) + _nop_pad(8),
            "menu_create 挂钩创建独立第 16 行 KEY/KEY模式（含滚动容器自适应）",
        ))
        patches.append((
            _off(ext.set_d0_va), ext.set_d0_orig6,
            t32_bw(ext.set_d0_va, syms["set_d0_hook"]) + _nop_pad(2),
            "SET 按键 cursor==15 一键循环切换 KEY 模式（关/开%s，清 ATK）" % ("/抗重放" if ar else ""),
        ))
        patches.append((
            _off(ext.mref_pop_va), ext.mref_pop_orig6,
            t32_bw(ext.mref_pop_va, syms["menu_refresh_key"]) + _nop_pad(2),
            "menu_refresh 尾挂钩刷新独立第 16 行中英文文本与状态色",
        ))
        if ext.mtask_chk_kind == "ad300":
            patches.append((
                _off(ext.mtask_chk_va), ext.mtask_chk_orig6[:4],
                t32_bw(ext.mtask_chk_va, syms["mtask_chk_hook"]),
                "menu_task 脏检查挂钩（KEY 切档实时刷新菜单）",
            ))
        else:
            patches.append((
                _off(ext.mtask_chk_va), ext.mtask_chk_orig6,
                t32_bl(ext.mtask_chk_va, syms["mtask_chk_hook"]) + _nop_pad(2),
                "menu_task 脏检查挂钩（KEY 切档实时刷新菜单）",
            ))
        if ext.mtask_is_bm:
            patches.append((
                _off(ext.mc_bclr_va), orig_at(ext.mc_bclr_va, 26),
                t32_bl(ext.mc_bclr_va, syms["bm_mc_focus_hook"]) + _nop_pad(22),
                "AD600BMII menu_create 聚焦挂钩（支持第 16 行高亮与滚动）",
            ))
            patches.append((
                _off(ext.mtask_bclr_va), orig_at(ext.mtask_bclr_va, 34),
                t32_bl(ext.mtask_bclr_va, syms["bm_mtask_focus_hook"]) + _nop_pad(30),
                "AD600BMII menu_task 聚焦挂钩（支持第 16 行高亮与滚动）",
            ))
        else:
            patches.append((
                _off(ext.mc_bclr_va), b"\x0f", b"\x10",
                "menu_create 清边框循环上限 15 → 16（覆盖第 16 行 KEY）",
            ))
            patches.append((
                _off(ext.mtask_bclr_va), b"\x0f", b"\x10",
                "menu_task 清边框循环上限 15 → 16（覆盖第 16 行 KEY）",
            ))

    if has_rx:
        for site, reg, name in proii_rx.focus_sites(ext):
            patches.append((_off(site), proii_rx.row_address(reg), t32_bl(site, syms[name]),
                            "TTL RX selection without indexing the native arrays"))

    if ext.eep_pack_va:
        patches.append((
            _off(ext.eep_pack_va), ext.eep_pack_orig4,
            t32_bl(ext.eep_pack_va, syms["eep_pack_hook"]),
            "EEPROM 打包保存独立 KEY 字节 settings[+0x%02X] → eep[+0x1A]" % spec.mask_off,
        ))
        patches.append((
            _off(ext.eep_dirty_va), ext.eep_dirty_orig6,
            t32_bl(ext.eep_dirty_va, syms["eep_dirty_hook"]) + _nop_pad(2),
            "EEPROM 脏检查纳入独立 KEY 字节",
        ))
        patches.append((
            _off(ext.eep_load_va), ext.eep_load_orig,
            t32_bl(ext.eep_load_va, syms["eep_load_hook"]) + _nop_pad(len(ext.eep_load_orig) - 4),
            "EEPROM 加载恢复独立 KEY 字节（擦除态 0xFF 归零）",
        ))
        patches.append((
            _off(ext.fac_rst_va), ext.fac_rst_orig4,
            t32_bl(ext.fac_rst_va, syms["fac_rst_hook"]),
            "恢复出厂清零 KEY / OD11 / ATK 告警",
        ))

    if ext.rf1_poll_va:
        patches.append((
            _off(ext.rf1_poll_va), ext.rf1_poll_orig4,
            t32_bl(ext.rf1_poll_va, syms["rf1_poll_hook"]),
            "RF1 外部模块轮询 hook → rf1_poll_hook（KEY 切档即时重设同步字）",
        ))
        patches.append((
            _off(ext.rf1_poll_va + 4), b"\x88\x42", b"\x8a\x42",
            "RF1 轮询比较改用 cmp r2, r1",
        ))
        if ext.mtask_is_bm:
            patches.append((
                _off(ext.rf1_poll_va + 8), bytes.fromhex("707c"), b"\x00\xbf",
                "RF1 轮询 NOP 冗余 ID 重载",
            ))
            strb1_va = ext.rf1_poll_va + 10
        else:
            strb1_va = ext.rf1_poll_va + 8
        strb1_orig = struct.pack("<H", 0x7020 | (ext.rf1_cache_off << 6))
        strb1_new = struct.pack("<H", 0x7022 | (ext.rf1_cache_off << 6))
        patches.append((
            _off(strb1_va), strb1_orig, strb1_new,
            "RF1 缓存写回改用 strb r2, [r4, #0x%02X]" % ext.rf1_cache_off,
        ))

    # 3D) 抗重放 3 层防御挂钩
    if ar and ext.rf2_setch_va:
        patches.append((
            _off(ext.font_cn_va + 0x18), bytes(4),
            struct.pack("<I", syms["ar_fb_font"]),
            "FONT_CN.fallback 挂载 192 B 1-bpp 中文回退字库（零豆腐块渲染 '抗重放'）",
        ))
        patches.append((
            _off(spec.sync2.write_reg_va), bytes.fromhex("13b50122"),
            t32_bw(spec.sync2.write_reg_va, syms["ar_write_reg_hook"]),
            "RF2.write_reg 挂钩：抗重放模式强制 PKTLEN=12 与 PKTCTRL0|=0x40 (WHITE_DATA)",
        ))
        setch_hook_va = ext.rf2_setch_va + 0x1A
        setch_new = t32_bl(setch_hook_va, syms["ar_setch_hook"]) + t16_b(setch_hook_va + 4, ext.rf2_setch_va + 0x3C) + _nop_pad(28)
        patches.append((
            _off(setch_hook_va), orig_at(setch_hook_va, 34), setch_new,
            "RF2.set_channel 挂钩：抗重放模式注入 24 位私钥频偏",
        ))
        patches.append((
            _off(ext.rf2_1a_va), ext.rf2_1a_orig6,
            t32_bw(ext.rf2_1a_va, syms["ar_1a_gate"]) + _nop_pad(2),
            "RF2 0x1A 盲闪门控：抗重放模式阻断 1 字节盲闪旁路",
        ))
        patches.append((
            _off(ext.rf2_rx_call_va), t32_bl(ext.rf2_rx_call_va, ext.rf2_read_rx_va),
            t32_bl(ext.rf2_rx_call_va, syms["ar_rx_hook"]),
            "RF2 RX 12B SPECK-64/128 滚动码验签 + KeeLoq 重同步 + ATK 告警",
        ))

    # 4) unlock_1024 / overdrive_11 挂钩
    if u1024 or od11:
        if ext.rf_a9_va:
            patches.append((
                _off(ext.rf_a9_va), ext.rf_a9_orig4,
                t32_bw(ext.rf_a9_va, syms["rf_a9_hook"]),
                "RF 0xA9 远程功率挂钩：接收 0xFE 激活 1.1/1，常规功率/HSS 清零 OD11",
            ))
        if ext.rf_leg_va and od11:
            patches.append((
                _off(ext.rf_leg_va), ext.rf_leg_orig4,
                t32_bl(ext.rf_leg_va, syms["rf_leg_hook"]),
                "RF 传统 1/3 档功率接收自动清零 OD11",
            ))
        for pva, porig in ext.pulse_m_hooks:
            new_b = t32_bl(pva, syms["m_pulse_helper"]) + _nop_pad(len(porig) - 4)
            patches.append((
                _off(pva), porig, new_b,
                "脉冲查表 0x%08X 挂钩 m_pulse_helper（1/1024 校准表 + 1.1/1 1.6× 安全满放）" % pva,
            ))
        if od11:
            patches.append((
                _off(ext.scale_igbt_clamp_va),
                t32_movw(0, ext.scale_igbt_orig_clamp),
                t32_bw(ext.scale_igbt_clamp_va, syms["igbt_clamp_helper"]),
                "scale_igbt 钳位 0x%08X (叶安全 B.W): OD11=1 放宽至 %d us，正常保持 %d us"
                % (ext.scale_igbt_clamp_va, ext.scale_igbt_od_clamp, ext.scale_igbt_orig_clamp),
            ))
        # duration_fn (t0.1)
        patches.append((
            _off(ext.dur_ldrh_va),
            bytes.fromhex("30f81220"),
            t32_bl(ext.dur_ldrh_va, syms["dur_lookup_helper"]),
            "duration_fn t0.1 查表挂钩 dur_lookup_helper（支持 1/1024 与 1.1/1）",
        ))
        # fmt_power 显示挂钩
        patches.append((
            _off(ext.fmtp_hook_va),
            ext.fmtp_orig8,
            t32_bw(ext.fmtp_hook_va, syms["fmt_power_hook"]) + _nop_pad(4),
            "fmt_power 彩屏功率显示挂钩（清晰展示 1/1024、0.0 与 1.1/1、10.1）",
        ))
        # 旋钮 CCW / CW 挂钩
        patches.append((
            _off(ext.dial_ccw_fine_va),
            ext.dial_ccw_fine_orig,
            t32_bw(ext.dial_ccw_fine_va, syms["dial_ccw_f"]) + _nop_pad(len(ext.dial_ccw_fine_orig) - 4),
            "旋钮细调 CCW 挂钩（严格 1.1/1 → 1/1 → … → 1/1024）",
        ))
        patches.append((
            _off(ext.dial_cw_fine_va),
            ext.dial_cw_fine_orig,
            t32_bw(ext.dial_cw_fine_va, syms["dial_cw_f"]) + _nop_pad(len(ext.dial_cw_fine_orig) - 4),
            "旋钮细调 CW 挂钩（严格 1/2+0.9 → 1/1 → 1.1/1，不跳过 1/1）",
        ))
        if ext.dial_ccw_coarse_va:
            patches.append((
                _off(ext.dial_ccw_coarse_va),
                ext.dial_ccw_coarse_orig,
                t32_bw(ext.dial_ccw_coarse_va, syms["dial_ccw_c"]) + _nop_pad(len(ext.dial_ccw_coarse_orig) - 4),
                "旋钮粗调 CCW 挂钩（1.1/1 严格先回 1/1）",
            ))
            patches.append((
                _off(ext.dial_cw_coarse_va),
                ext.dial_cw_coarse_orig,
                t32_bw(ext.dial_cw_coarse_va, syms["dial_cw_c"]) + _nop_pad(len(ext.dial_cw_coarse_orig) - 4),
                "旋钮粗调 CW 挂钩（1/2 粗调先落 1/1，再转才入 1.1/1）",
            ))
        if u1024:
            for rva, rorig, rnew in ext.rx_eep_5a_sites:
                patches.append((
                    _off(rva), rorig, rnew,
                    "M 档 RX/EEPROM 功率上限 0x5A → 0x64 (1/1024) @ 0x%08X" % rva,
                ))
            patches.append((
                _off(ext.mtask_prop_va),
                ext.mtask_prop_orig4,
                t32_bl(ext.mtask_prop_va, syms["prop_clamp_helper"]),
                "mtask PROP 造型灯功率查表索引钳位 <= 0x5A（保护 1/1024 无越界）",
            ))

    if u1024:
        for gap in _STUDIO_DISPLAY[spec.device_id][2:]:
            patches.append((_off(gap), b"\x04\x23", b"\x08\x23", "主屏分母与补偿值间距 8 px"))

    if spec.device_id == "ad600bmii":
        # On this panel +0x20 can be NULL even on the first refresh. Save
        # the eight bytes for the guard by removing a redundant clear:
        # the two blink paths reaching 3577A already cleared HIDDEN at
        # 35742. The hide path at 35770 and the cursor update stay intact.
        guard = (
            bytes.fromhex("206a")                 # ldr r0, [r4, #0x20]
            + t16_cbz(0, 0x0803577C, 0x08035782)
            + t16_ldrb_imm(0, 7, 1)               # displaced setting read
            + t16_b(0x08035780, 0x08035726)
        )
        for va, before, after in (
            (0x08035724, "7878", t16_b(0x08035724, 0x0803577A)),
            (0x08035760, "58b1", t16_cbz(0, 0x08035760, 0x08035782)),
            (0x0803576E, "04d8", t16_bcc(8, 0x0803576E, 0x08035782)),
            (0x0803577A, "0121206af9f742f9", guard),
        ):
            patches.append((_off(va), bytes.fromhex(before), after,
                            "AD600BM II 省略未创建的状态图标"))

    # 5) ui_redesign / anti_replay: 主屏独立状态栏徽标（完整保留原版 Mask 图标）
    if (ui or ar) and ext.home_create_img_va:
        patches.append((
            _off(ext.home_mask_bl_va),
            ext.home_mask_orig4,
            t32_bl(ext.home_mask_bl_va, syms["create_key_badge"]),
            "主屏保留原版 Mask 图标并新增独立 KEY/AR/ATK 状态栏徽标（零豆腐块）",
        ))
        patches.append((
            _off(ext.href_hook_va),
            ext.href_orig4,
            t32_bl(ext.href_hook_va, syms["home_badge_refresh"]),
            "主屏状态栏动态刷新独立 KEY(金)/AR(青)/ATK(红) 徽标（不遮挡原版图标）",
        ))

    # 6) led_flash_mode: 造型灯闪光模式
    if led:
        patches.append((
            _off(ext.cfn_model_max_va), b"\x01", b"\x02",
            "CFn 菜单 Model 模式上限 1 → 2（Cont <-> Inter <-> Flash）",
        ))
        eep_new = bytes([0x03, ext.eep_model_orig2[1]])
        patches.append((
            _off(ext.eep_model_cmp_va), ext.eep_model_orig2, eep_new,
            "EEPROM Model 持久化上限 cmp #2 → #3（断电保存 Flash 档）",
        ))
        # mmod CN / EN 文本选择挂钩
        patches.append((
            _off(ext.mmod_cn_va),
            ext.mmod_cn_orig,
            t32_bl(ext.mmod_cn_va, syms["mmod_cn_sel"]) + _nop_pad(len(ext.mmod_cn_orig) - 4),
            "菜单 Model 中文文本挂钩（持续 / 闪灭 / 闪光，零豆腐块）",
        ))
        patches.append((
            _off(ext.mmod_en_va),
            ext.mmod_en_orig,
            t32_bl(ext.mmod_en_va, syms["mmod_en_sel"]) + _nop_pad(len(ext.mmod_en_orig) - 4),
            "菜单 Model 英文文本挂钩（Cont / Inter / Flash，零豆腐块）",
        ))
        # mtask 门控挂钩
        if ext.mtask_is_bm:
            mg_seq = (
                t32_bl(ext.mtask_gate_va, syms["mtask_gate"])
                + t16_cbz(0, ext.mtask_gate_va + 4, ext.mtask_cont_va)
                + t32_bw(ext.mtask_gate_va + 6, ext.mtask_poff_va)
            )
            mg_seq += _nop_pad(len(ext.mtask_gate_orig) - len(mg_seq))
        else:
            mg_seq = (
                t32_bl(ext.mtask_gate_va, syms["mtask_gate"])
                + bytes.fromhex("b8f1000f")  # cmp.w r8, #0
                + t32_bcc_w(_COND["ne"], ext.mtask_gate_va + 8, ext.mtask_poff_va)
            )
            mg_seq += _nop_pad(len(ext.mtask_gate_orig) - len(mg_seq))
        patches.append((
            _off(ext.mtask_gate_va), ext.mtask_gate_orig, mg_seq,
            "mtask 造型灯 Flash 门控（空闲 0% 保留目标亮度，触发瞬间恢复目标亮度，结束归 0%）",
        ))
        # 全部引闪触发点挂钩
        for tva, torig8, skip_va in ext.trig_sites:
            tnew = t32_bl(tva, syms["trig_led_helper"]) + t16_b(tva + 4, skip_va) + _nop_pad(2)
            assert len(tnew) == len(torig8)
            patches.append((
                _off(tva), torig8, tnew,
                "引闪触发点 0x%08X 挂钩 trig_led_helper（Inter 熄灭 / Flash 瞬时点亮目标亮度）" % tva,
            ))

    return patches, syms


# ==============================================================================
# 5. iT30Pro / iT32 触屏机顶灯全功能增强补丁规划
#    (独立 KEY/抗重放 + 隐藏光控菜单 / 16 分组 / RF 0xA9 / 动态缩字 / 抗重放 TX+RX / V9.1.2)
# ==============================================================================

def _build_it_sony_guard(
    sg_va: int,
    end_va: int,
    spec: IT30ProSpec,
    ext: ITExtSpec,
    sg: ITSonyGuardSpec,
) -> tuple[bytes, dict[str, int], list[tuple[int, bytes, bytes, str]]]:
    """在独立微型代码洞中汇编Sony MI 热靴 TX 钳位与 RX 回波保护（零影响主洞穴字面量池距离）。"""
    a = _ThumbAsm(sg_va, end_va, wide_lit=False)
    sg_patches: list[tuple[int, bytes, bytes, str]] = []

    # 1) SPI3 TX 24B 组包校验前钳位（入口 r8 == sp，保护 r0..r4）
    a.label("cave_sony_tx_clamp")
    a.push([0, 1, 2, 3, 4])
    if sg.brand_ram:
        a.ldr_lit(1, sg.brand_ram)
        a.ldrb_i(1, 1, 0)
        a.cmp_i(1, 3)
        a.bcc("ne", "stx_done")
    a.mov_r(0, 8)
    # Multi 功率 pkt[0x0A] <= 0x50
    a.ldrb_i(1, 0, 0x0A)
    a.cmp_i(1, 0x50)
    a.bcc16("ls", "stx_m_ok")
    a.movs(1, 0x50)
    a.strb_i(1, 0, 0x0A)
    a.label("stx_m_ok")
    # 机顶单灯 (rf_state == 0) 精确区分 M vs TTL（绝不误伤 TTL FEC）
    a.ldr_lit(2, spec.rf_state_addr)
    a.ldrb_i(2, 2, 0)
    a.cmp_i(2, 0)
    a.bcc16("ne", "stx_grp_all")
    a.ldr_lit(2, ext.mode_ram)
    a.ldrb_i(2, 2, 0)
    a.and_i(2, 2, 3)
    a.cmp_i(2, 1)
    a.bcc16("ne", "stx_oncam_not_m")
    a.ldrb_i(1, 0, 0x0E)
    a.cmp_i(1, 0x50)
    a.bcc16("ls", "stx_g1_start")
    a.movs(1, 0x50)
    a.strb_i(1, 0, 0x0E)
    a.b16("stx_g1_start")
    a.label("stx_oncam_not_m")
    a.cmp_i(2, 0)
    a.bcc16("eq", "stx_g1_start")
    a.label("stx_grp_all")
    a.movs(3, 0)
    a.b16("stx_g_loop")
    a.label("stx_g1_start")
    a.movs(3, 1)
    a.label("stx_g_loop")
    a.cmp_i(3, sg.n_groups)
    a.bcc16("hs", "stx_done")
    a.lsls_i(4, 3, 1)
    a.adds_r(4, 0, 4)
    a.ldrb_i(1, 4, 0x0D)
    a.cmp_i(1, 1)
    a.bcc16("ne", "stx_g_next")
    a.ldrb_i(1, 4, 0x0E)
    a.cmp_i(1, 0x50)
    a.bcc16("ls", "stx_g_next")
    a.movs(1, 0x50)
    a.strb_i(1, 4, 0x0E)
    a.label("stx_g_next")
    a.adds_i(3, 1)
    a.b16("stx_g_loop")
    a.label("stx_done")
    a.pop([0, 1, 2, 3, 4])
    a.movs(0, 0xD1)
    a.raw(bytes.fromhex("8df81700"))  # strb.w r0, [sp, #0x17]
    a.b(sg.tx_d1_va + 6)

    # 2) sony_rx_parse Multi 回波保护（保护 r1/r2）
    a.label("cave_sony_rx_multi")
    a.push([1, 2])
    a.ldrb_i(0, sg.rx_multi_buf_reg, 0x0A)
    a.cmp_i(0, 0x14)
    a.bcc16("hs", "srm_ge_min")
    a.movs(0, 0x14)
    a.label("srm_ge_min")
    if sg.brand_ram:
        a.ldr_lit(1, sg.brand_ram)
        a.ldrb_i(1, 1, 0)
        a.cmp_i(1, 3)
        a.bcc16("ne", "srm_clamp_hi")
    a.cmp_i(0, 0x5A)
    a.bcc16("hi", "srm_chk_loc")
    a.cmp_i(0, 0x50)
    a.bcc16("ne", "srm_store")
    a.label("srm_chk_loc")
    a.ldr_lit(1, sg.multi_ram)
    a.ldrb_i(1, 1, 0)
    a.cmp_i(1, 0x51)
    a.bcc16("lo", "srm_clamp_hi")
    a.cmp_i(1, 0x64)
    a.bcc16("hi", "srm_clamp_hi")
    a.mov_r(0, 1)
    a.b16("srm_store")
    a.label("srm_clamp_hi")
    a.cmp_i(0, 0x5A)
    a.bcc16("ls", "srm_store")
    a.movs(0, 0x5A)
    a.label("srm_store")
    a.strb_i(0, sg.rx_multi_st_reg, 0x0F)
    a.pop([1, 2])
    a.b(sg.rx_multi_va + len(sg.rx_multi_orig))

    # 3) iT30Pro-S 架构 RX M 写回保护 + Master 分组 A..D 回波保护
    if sg.rx_m_store_va:
        a.label("cave_sony_rx_m_store")
        a.cmp_i(0, 0x50)
        a.bcc16("ne", "srms_store")
        a.ldrb_i(1, 3, 0)
        a.cmp_i(1, 0x51)
        a.bcc16("lo", "srms_store")
        a.cmp_i(1, 0x64)
        a.bcc16("hi", "srms_store")
        a.mov_r(0, 1)
        a.label("srms_store")
        a.strb_i(0, 3, 0)
        a.b(sg.rx_m_done_va)

    if sg.rx_grp_va:
        a.label("cave_sony_rx_grp")
        a.lsls_i(2, 0, 1)
        a.adds_r(2, 4, 2)
        a.cmp_i(1, 0x5A)
        a.bcc16("hi", "srg_keep")
        a.cmp_i(1, 0x50)
        a.bcc16("ne", "srg_store")
        a.push([0])
        a.ldr_lit(0, ext.mpwr_ram)
        a.ldrb_idx(0, 0, 3)
        a.cmp_i(0, 0x51)
        a.bcc16("lo", "srg_pop_store")
        a.cmp_i(0, 0x64)
        a.bcc16("hi", "srg_pop_store")
        a.mov_r(1, 0)
        a.label("srg_pop_store")
        a.pop([0])
        a.b16("srg_store")
        a.label("srg_keep")
        a.push([0])
        a.ldr_lit(0, ext.mpwr_ram)
        a.ldrb_idx(1, 0, 3)
        a.pop([0])
        a.label("srg_store")
        a.strb_i(1, 2, 1)
        a.b(sg.rx_grp_va + len(sg.rx_grp_orig))

    # 4) iT32 / iT32_WZ 多卡口 RX 分支保护（仅 [brand_ram]==3 Sony X5-S 触发 0x50 回波保护）
    if sg.rx_m_b5_va or sg.rx_m_b3_oncam_va or sg.rx_m_b3_grpa_va:
        # 共享过滤子程序：输入 r0=rx_pwr, r5=m_arr, r1=grp_idx；输出过滤后 r0（其余寄存器全保留）
        a.label("sony_rx_flt_r5_r1")
        a.push([2, 3])
        a.ldr_lit(2, sg.brand_ram)
        a.ldrb_i(2, 2, 0)
        a.cmp_i(2, 3)
        a.bcc16("ne", "srf_nonsony")
        a.cmp_i(0, 0x5A)
        a.bcc16("hi", "srf_chk")
        a.cmp_i(0, 0x50)
        a.bcc16("ne", "srf_ret")
        a.label("srf_chk")
        a.ldrb_idx(3, 5, 1)
        a.cmp_i(3, 0x51)
        a.bcc16("lo", "srf_nonsony")
        a.cmp_i(3, 0x64)
        a.bcc16("hi", "srf_nonsony")
        a.mov_r(0, 3)
        a.b16("srf_ret")
        a.label("srf_nonsony")
        a.cmp_i(0, 0x5A)
        a.bcc16("ls", "srf_ret")
        a.movs(0, 0x5A)
        a.label("srf_ret")
        a.pop([2, 3])
        a.bx_lr()

    if sg.rx_m_b5_va:
        a.label("cave_sony_rx_m_b5")
        a.ldrb_i(1, 2, 0)
        a.push([2], lr=True)
        a.bl("sony_rx_flt_r5_r1")
        a.pop([2], lr=True)
        a.strb_idx(0, 5, 1)
        a.b(sg.rx_m_b5_va + 10)

    if sg.rx_m_b3_oncam_va:
        a.label("cave_sony_rx_m_b3_oncam")
        a.ldrb_i(1, 2, 0)
        a.push([2], lr=True)
        a.bl("sony_rx_flt_r5_r1")
        a.pop([2], lr=True)
        a.strb_idx(0, 5, 1)
        a.b(sg.rx_m_b3_oncam_va + 10)

    if sg.rx_m_b3_grpa_va:
        a.label("cave_sony_rx_m_b3_grpa")
        a.push([2], lr=True)
        a.bl("sony_rx_flt_r5_r1")
        a.pop([2], lr=True)
        a.strb_idx(0, 5, 1)
        a.b(sg.rx_m_b3_grpa_va + 8)

    if sg.rx_grp_chain_va:
        a.label("cave_sony_rx_grp_chain")
        a.push([3, 4])
        a.ldr_lit(3, sg.brand_ram)
        a.ldrb_i(3, 3, 0)
        a.cmp_i(3, 3)
        a.bcc16("ne", "srgc_orig")
        a.cmp_i(1, 0x50)
        a.bcc16("ne", "srgc_orig")
        a.ldr_lit(3, sg.grp_mpwr_ram or ext.mpwr_ram)
        a.ldrb_idx(4, 3, 2)
        a.cmp_i(4, 0x51)
        a.bcc16("lo", "srgc_orig")
        a.cmp_i(4, 0x64)
        a.bcc16("hi", "srgc_orig")
        a.mov_r(1, 4)
        a.pop([3, 4])
        a.b(sg.rx_grp_chain_resume)
        a.label("srgc_orig")
        a.pop([3, 4])
        a.cmp_i(1, 0x5A)
        a.b(sg.rx_grp_chain_orig_tgt)

    if sg.rx_oncam_chain_va:
        a.label("cave_sony_rx_oncam_chain")
        a.push([1, 2])
        a.ldr_lit(1, sg.brand_ram)
        a.ldrb_i(1, 1, 0)
        a.cmp_i(1, 3)
        a.bcc16("ne", "sroc_orig")
        a.cmp_i(0, 0x50)
        a.bcc16("ne", "sroc_orig")
        a.ldrb_i(2, 5, 0)
        a.cmp_i(2, 0x51)
        a.bcc16("lo", "sroc_orig")
        a.cmp_i(2, 0x64)
        a.bcc16("hi", "sroc_orig")
        a.mov_r(0, 2)
        a.pop([1, 2])
        a.b(sg.rx_oncam_chain_resume)
        a.label("sroc_orig")
        a.pop([1, 2])
        a.cmp_i(0, 0x5A)
        a.b(sg.rx_oncam_chain_orig_tgt)

    if sg.rx_grp_raw_va:
        a.label("cave_sony_rx_grp_raw")
        a.push([3, 4])
        a.ldr_lit(3, sg.brand_ram)
        a.ldrb_i(3, 3, 0)
        a.cmp_i(3, 3)
        a.bcc16("ne", "srgr_nonsony")
        a.cmp_i(1, 0x5A)
        a.bcc16("hi", "srgr_chk")
        a.cmp_i(1, 0x50)
        a.bcc16("ne", "srgr_store")
        a.label("srgr_chk")
        a.ldr_lit(3, ext.mpwr_ram)
        a.ldrb_idx(4, 3, 2)
        a.cmp_i(4, 0x51)
        a.bcc16("lo", "srgr_nonsony")
        a.cmp_i(4, 0x64)
        a.bcc16("hi", "srgr_nonsony")
        a.mov_r(1, 4)
        a.b16("srgr_store")
        a.label("srgr_nonsony")
        a.cmp_i(1, 0x5A)
        a.bcc16("ls", "srgr_store")
        a.movs(1, 0x5A)
        a.label("srgr_store")
        a.pop([3, 4])
        a.raw(bytes.fromhex("08eb400c8cf80110"))  # add.w ip, r8, r0, lsl #1; strb.w r1, [ip, #1]
        a.b(sg.rx_grp_raw_va + 14)

    if sg.rx_oncam_raw_va:
        a.label("cave_sony_rx_oncam_raw")
        a.push([1, 2])
        a.ldr_lit(1, sg.brand_ram)
        a.ldrb_i(1, 1, 0)
        a.cmp_i(1, 3)
        a.bcc16("ne", "sror_nonsony")
        a.cmp_i(0, 0x5A)
        a.bcc16("hi", "sror_chk")
        a.cmp_i(0, 0x50)
        a.bcc16("ne", "sror_store")
        a.label("sror_chk")
        a.ldrb_i(2, 5, 0)
        a.cmp_i(2, 0x51)
        a.bcc16("lo", "sror_nonsony")
        a.cmp_i(2, 0x64)
        a.bcc16("hi", "sror_nonsony")
        a.mov_r(0, 2)
        a.b16("sror_store")
        a.label("sror_nonsony")
        a.cmp_i(0, 0x5A)
        a.bcc16("ls", "sror_store")
        a.movs(0, 0x5A)
        a.label("sror_store")
        a.pop([1, 2])
        a.strb_i(0, 5, 0)
        a.b(sg.rx_oncam_raw_va + 8)

    sg_blob, sg_syms = a.build()

    sg_patches.append((
        _off(sg.tx_d1_va), sg.tx_d1_orig6,
        t32_bw(sg.tx_d1_va, sg_syms["cave_sony_tx_clamp"]) + _nop_pad(2),
        "Sony MI 热靴 SPI3 TX 钳位：M/Multi 发包 <= 0x50 (1/256) 防机身死机重启（完整保留 TTL FEC）",
    ))
    sg_patches.append((
        _off(sg.rx_multi_va), sg.rx_multi_orig,
        t32_bw(sg.rx_multi_va, sg_syms["cave_sony_rx_multi"]) + _nop_pad(len(sg.rx_multi_orig) - 4),
        "Sony RX Multi 回波保护：副控回传 0x50 时保持本机 1/512..1/1024 不回弹",
    ))
    if sg.rx_m_store_va:
        sg_patches.append((
            _off(sg.rx_m_store_va), sg.rx_m_store_orig4,
            t32_bw(sg.rx_m_store_va, sg_syms["cave_sony_rx_m_store"]),
            "Sony RX 单灯/GrpA M 回波保护：副控回传 0x50 保持本机 0x51..0x64，机身调亮 (<0x50) 立即生效",
        ))
    if sg.rx_m_hi_va:
        sg_patches.append((
            _off(sg.rx_m_hi_va), bytes.fromhex("5a20"), bytes.fromhex("1878"),
            "Sony RX M 越界保护：>0x5A 改为保持原值 ldrb r0,[r3]（避免强制回写 0x5A）",
        ))
    if sg.rx_grp_va:
        sg_patches.append((
            _off(sg.rx_grp_va), sg.rx_grp_orig,
            t32_bw(sg.rx_grp_va, sg_syms["cave_sony_rx_grp"]) + _nop_pad(len(sg.rx_grp_orig) - 4),
            "Sony RX 主控无线分组回波保护：副控回传 0x50 保持本机 0x51..0x64 不回弹",
        ))
    if sg.rx_m_b5_va:
        sg_patches.append((
            _off(sg.rx_m_b5_va), bytes.fromhex("5a2888bf5a2011786854"),
            t32_bw(sg.rx_m_b5_va, sg_syms["cave_sony_rx_m_b5"]) + _nop_pad(6),
            "Sony X5-S RX 分支 b5 M 回波保护（0x50 保持 0x51..0x64，非Sony保持原版）",
        ))
    if sg.rx_m_b3_oncam_va:
        sg_patches.append((
            _off(sg.rx_m_b3_oncam_va), bytes.fromhex("5a2888bf5a2011786854"),
            t32_bw(sg.rx_m_b3_oncam_va, sg_syms["cave_sony_rx_m_b3_oncam"]) + _nop_pad(6),
            "Sony X5-S RX 机顶单灯 M 回波保护（0x50 保持 0x51..0x64，非Sony保持原版）",
        ))
    if sg.rx_m_b3_grpa_va:
        sg_patches.append((
            _off(sg.rx_m_b3_grpa_va), bytes.fromhex("5a2888bf5a206854"),
            t32_bw(sg.rx_m_b3_grpa_va, sg_syms["cave_sony_rx_m_b3_grpa"]) + _nop_pad(4),
            "Sony X5-S RX 主控 GrpA M 回波保护（0x50 保持 0x51..0x64，非Sony保持原版）",
        ))
    if sg.rx_grp_chain_va:
        sg_patches.append((
            _off(sg.rx_grp_chain_va), sg.rx_grp_chain_orig4,
            t32_bw(sg.rx_grp_chain_va, sg_syms["cave_sony_rx_grp_chain"]),
            "Sony X5-S RX 主控分组 A..D 回波保护（串联 T.hiery PR#3 洞穴，0x50 保持 0x51..0x64）",
        ))
    if sg.rx_oncam_chain_va:
        sg_patches.append((
            _off(sg.rx_oncam_chain_va), sg.rx_oncam_chain_orig4,
            t32_bw(sg.rx_oncam_chain_va, sg_syms["cave_sony_rx_oncam_chain"]),
            "Sony X5-S RX 单灯回波保护（串联 T.hiery PR#3 洞穴，0x50 保持 0x51..0x64）",
        ))
    if sg.rx_grp_raw_va:
        sg_patches.append((
            _off(sg.rx_grp_raw_va), bytes.fromhex("5a2988bf5a2108eb400c8cf80110"),
            t32_bw(sg.rx_grp_raw_va, sg_syms["cave_sony_rx_grp_raw"]) + _nop_pad(10),
            "Sony X5-S RX 主控分组 A..D 回波保护（0x50 保持 0x51..0x64，非Sony保持原版）",
        ))
    if sg.rx_oncam_raw_va:
        sg_patches.append((
            _off(sg.rx_oncam_raw_va), bytes.fromhex("5a2888bf5a202870"),
            t32_bw(sg.rx_oncam_raw_va, sg_syms["cave_sony_rx_oncam_raw"]) + _nop_pad(4),
            "Sony X5-S RX 单灯回波保护（0x50 保持 0x51..0x64，非Sony保持原版）",
        ))
    return sg_blob, sg_syms, sg_patches


def _plan_it_ext(
    spec: IT30ProSpec,
    key: int,
    orig_payload: bytes | None,
    opts: dict,
) -> tuple[list[tuple[int, bytes, bytes, str]], dict[str, int]]:
    """生成 iT30Pro / iT32 全功能增强补丁列表，返回 (patches, sym_addrs)。"""
    ext = spec.ext
    if ext is None:
        return [], {}
    u1024 = bool(opts.get("unlock_1024", False))
    od11 = bool(opts.get("overdrive_11", False))
    ui = bool(opts.get("ui_redesign", False))
    touch = bool(opts.get("touch_ui", False))
    ar = bool(opts.get("anti_replay", False)) and bool(ext.set_ch_va)
    tx_id = int(opts.get("tx_id", 0)) & 0x03
    is_it32 = ext.car_n_items < 0
    add_shoot = spec.device_id == "it32_wz" or (
        spec.device_id.startswith("it30pro") and not opts.get("tx_gr_scroll")
    )
    is_it30pro = (not is_it32) and spec.device_id.startswith("it30pro")
    # The optical setting is at index 2 on C and 1 on the other iT30Pro mounts.
    # Keep the Gr menu's hide, boot and restore paths off the TCM byte.
    optical_index = ext.photocell_car_idx
    tx16_info = (
        _detect_it30_tx16_info(orig_payload, ext)
        if (is_it30pro and orig_payload is not None and (ui or touch))
        else None
    )
    lv_is_valid_va = _detect_lv_obj_is_valid_va(orig_payload)
    drw_info = (
        _detect_it30_drawer_hook(orig_payload, ext)
        if (is_it30pro and (ui or touch or ar))
        else None
    )
    rsb50_clamp_sites = _find_it_unhooked_rsb50_sites(orig_payload, ext) if u1024 else []
    # The timer lookup owns its 14-byte sequence, including the initial RSB.
    drive_sites = hss_cm4.sites(spec.device_id)
    rsb50_clamp_sites = [(va, r) for va, r in rsb50_clamp_sites if va not in drive_sites]
    tx_extra = _detect_it_tx_extra(orig_payload, spec) if ar else None

    def orig_at(va: int, n: int) -> bytes:
        if orig_payload is None:
            raise ValueError("需要原版 payload 以读取 0x%08X 处 %d B 原版字节" % (va, n))
        o = _off(va)
        return orig_payload[o:o + n]

    use_segs = bool(ext.ext_cave_segs)
    if use_segs:
        s0_va, s0_sz = ext.ext_cave_segs[0]
        a = _ThumbAsm(s0_va, s0_va + s0_sz, wide_lit=True, multi_seg=True)
    else:
        a = _ThumbAsm(ext.ext_cave_va, ext.ext_cave_va + ext.ext_cave_size)
    patches: list[tuple[int, bytes, bytes, str]] = []

    # 1) 启动零初始化 EXT_RAM_BASE (iT30Pro 同时清零 TX16_RAM_BASE 共 256 B)
    _emit_boot_zero_init(a, "boot_init", clear_tx16=is_it30pro)

    # 2) step_M_power / M_pulse_lookup / Vcap / fmt_MTX & fmt_RX (含 1/1024 FONT_33 动态缩字 + 1.1/1 零豆腐块)
    if u1024 or od11:
        max_pwr = 0x64 if u1024 else 0x50
        a.label("cave_step_m")
        a.push([3, 4, 5], lr=False)
        a.cmp_i(1, 0xFF)
        a.bcc16("ne", "sm_not_off")
        a.movs(0, 0xFF)
        a.pop([3, 4, 5], pc=False)
        a.bx_lr()

        a.label("sm_not_off")
        a.ldr_lit(4, EXT_RAM_OD11)
        a.ldrb_i(5, 4, 0)
        a.ldr_lit(3, ext.hss_ram)
        a.ldrb_i(3, 3, 0)
        a.cmp_i(3, 0)
        a.bcc16("eq", "sm_chk_dir")
        a.movs(5, 0)
        a.strb_i(5, 4, 0)

        a.label("sm_chk_dir")
        a.cmp_i(0, 0)
        a.bcc16("ne", "sm_down")

        # UP: 仅 cur==0 且非 HSS 时进入 1.1/1，绝不跳过 1/1
        a.cmp_i(1, 0)
        a.bcc16("ne", "sm_up_gt0")
        if od11:
            a.cmp_i(3, 0)
            a.bcc16("ne", "sm_ret0")
            a.movs(5, 1)
            a.strb_i(5, 4, 0)
        a.label("sm_ret0")
        a.movs(0, 0)
        a.pop([3, 4, 5], pc=False)
        a.bx_lr()

        a.label("sm_up_gt0")
        a.movs(5, 0)
        a.strb_i(5, 4, 0)
        a.cmp_i(2, 3)
        a.bcc16("eq", "sm_up_3rd")
        a.cmp_r(1, 2)
        a.bcc16("hi", "sm_up_sub")
        a.b16("sm_ret0")
        a.label("sm_up_sub")
        a.subs_r(0, 1, 2)
        a.pop([3, 4, 5], pc=False)
        a.bx_lr()

        a.label("sm_up_3rd")
        a.movs(3, 10)
        a.udiv(0, 1, 3)
        a.mov_r(5, 0)
        a.muls(5, 3)
        a.subs_r(5, 1, 5)
        a.cmp_i(5, 0)
        a.bcc16("ne", "sm_u3_nz")
        a.subs_i(0, 1)
        a.muls(0, 3)
        a.adds_i(0, 7)
        a.pop([3, 4, 5], pc=False)
        a.bx_lr()
        a.label("sm_u3_nz")
        a.muls(0, 3)
        a.cmp_i(5, 7)
        a.bcc16("lo", "sm_u3_lt7")
        a.adds_i(0, 3)
        a.label("sm_u3_lt7")
        a.pop([3, 4, 5], pc=False)
        a.bx_lr()

        # DOWN: (0, OD11=1) 严格先退回 (0, OD11=0) = 1/1
        a.label("sm_down")
        if od11:
            a.cmp_i(1, 0)
            a.bcc16("ne", "sm_dn_clrod")
            a.cmp_i(5, 0)
            a.bcc16("eq", "sm_dn_clrod")
            a.movs(5, 0)
            a.strb_i(5, 4, 0)
            a.b16("sm_ret0")
        a.label("sm_dn_clrod")
        a.movs(5, 0)
        a.strb_i(5, 4, 0)
        a.cmp_i(2, 3)
        a.bcc16("eq", "sm_dn_3rd")
        a.adds_r(0, 1, 2)
        a.b16("sm_dn_cap")

        a.label("sm_dn_3rd")
        a.movs(3, 10)
        a.udiv(0, 1, 3)
        a.mov_r(5, 0)
        a.muls(5, 3)
        a.subs_r(5, 1, 5)
        a.muls(0, 3)
        a.cmp_i(5, 3)
        a.bcc16("hs", "sm_d3_ge3")
        a.adds_i(0, 3)
        a.b16("sm_dn_cap")
        a.label("sm_d3_ge3")
        a.cmp_i(5, 7)
        a.bcc16("hs", "sm_d3_ge7")
        a.adds_i(0, 7)
        a.b16("sm_dn_cap")
        a.label("sm_d3_ge7")
        a.adds_i(0, 10)

        a.label("sm_dn_cap")
        a.cmp_i(0, max_pwr)
        a.bcc16("ls", "sm_ret_ok")
        a.movs(0, max_pwr)
        a.label("sm_ret_ok")
        a.pop([3, 4, 5], pc=False)
        a.bx_lr()

        # M_pulse_lookup 通用核
        a.label("mp_core")
        a.push([2, 3], lr=False)
        a.uxtb(1, 1)
        a.cmp_i(1, 0x50)
        a.bcc16("hi", "mpc_low")
        a.ldrh_idx2(0, 0, 1)
        if od11:
            a.cmp_i(1, 0x50)
            a.bcc16("ne", "mpc_ret")
            a.ldr_lit(2, EXT_RAM_OD11)
            a.ldrb_i(2, 2, 0)
            a.cmp_i(2, 0)
            a.bcc16("eq", "mpc_ret")
            a.ldr_lit(2, ext.hss_ram)
            a.ldrb_i(2, 2, 0)
            a.cmp_i(2, 0)
            a.bcc16("ne", "mpc_ret")
            a.lsls_i(0, 0, 3)
            a.movs(2, 5)
            a.udiv(0, 0, 2)
        a.b16("mpc_ret")
        a.label("mpc_low")
        if u1024:
            a.cmp_i(1, 0xEC)
            a.bcc16("hs", "mpc_l_ge")
            a.movs(1, 0xEC)
            a.label("mpc_l_ge")
            a.subs_i(1, 0xEC)
            a.adr(2, "low20_tbl")
            a.ldrh_idx2(0, 2, 1)
        else:
            a.ldrh_i(0, 0, 0)
        a.label("mpc_ret")
        a.pop([2, 3], pc=False)
        a.bx_lr()

        for idx, (lva, _orig4, rb, rt, ri) in enumerate(ext.mp_sites):
            # 叶安全 B.W 包装：保护调用方原始 LR（push lr -> bl mp_core -> pop lr -> b.w lva+4）
            a.label("mp_wrap_%d" % idx)
            save_regs = [r for r in (0, 1, 2, 3) if r != rt]
            a.push(save_regs, lr=True)
            if rb == 1 and ri == 0:
                a.mov_r(12, 0)
                a.mov_r(0, 1)
                a.mov_r(1, 12)
            elif ri == 0:
                a.mov_r(1, 0)
                a.mov_r(0, rb)
            else:
                a.mov_r(0, rb)
                a.mov_r(1, ri)
            a.bl("mp_core")
            if rt != 0:
                a.mov_r(rt, 0)
            a.pop(save_regs, lr=True)
            a.b(lva + 4)

        # Vcap 钳位替代（叶安全 B.W 跳出再 B.W 跳回，绝不修改 LR！）
        if od11:
            a.label("cave_vcap_clamp")
            a.push([2], lr=False)
            a.ldr_lit(2, EXT_RAM_OD11)
            a.ldrb_i(2, 2, 0)
            a.cmp_i(2, 0)
            a.bcc16("eq", "vc_norm")
            a.movw(2, 0x2328)
            a.b16("vc_cmp")
            a.label("vc_norm")
            a.movw(2, 0x157C)
            a.label("vc_cmp")
            a.cmp_r(0, 2)
            a.bcc16("lo", "vc_lo")
            a.mov_r(ext.vcap_clamp_dst_reg, 2)
            a.b16("vc_ret")
            a.label("vc_lo")
            a.uxth(ext.vcap_clamp_dst_reg, 0)
            a.label("vc_ret")
            a.pop([2], pc=False)
            a.b(ext.vcap_clamp_va + 14)

        # fmt_ext_render(r0=pwr, r1=lbl_main, r2=lbl_num, r3=lbl_slash, [sp]=lbl_dec, [sp+4]=dec_font_va)
        a.label("fmt_ext_render")
        a.push([4, 5, 6, 7], lr=True)
        # 压栈 20 B -> lbl_dec 在 [sp+20], dec_font_va 在 [sp+24]
        a.mov_r(4, 0)
        a.mov_r(5, 1)
        a.mov_r(6, 2)
        a.mov_r(7, 3)
        a.ldr_lit(0, ext.hss_ram)
        a.ldrb_i(0, 0, 0)
        a.cmp_i(0, 0)
        a.bcc16("eq", "fer_nohss")
        a.ldr_lit(1, EXT_RAM_OD11)
        a.movs(0, 0)
        a.strb_i(0, 1, 0)
        a.label("fer_nohss")
        a.ldr_lit(0, spec.settings_addr)
        a.ldrb_i(3, 0, ext.dec_flag_off)
        if od11:
            a.cmp_i(4, 0)
            a.bcc16("ne", "fer_chk1024")
            a.ldr_lit(1, EXT_RAM_OD11)
            a.ldrb_i(1, 1, 0)
            a.cmp_i(1, 0)
            a.bcc16("eq", "fer_pass")
            a.cmp_i(3, 0)
            a.bcc16("ne", "fer_od_dec")
            # 1.1/1 分数：lbl_num 切换为含 '.' 的 dec_font_va（彻底消除豆腐块！）
            if ext.mtx_dec_font_va:
                a.movs(2, 0)
                a.ldr_sp(1, 24)
                a.mov_r(0, 6)
                a.bl(ext.lv_set_text_font_va)
            a.mov_r(0, 5)
            a.adr(1, "ts_1")
            a.bl(ext.lv_label_set_text_va)
            a.mov_r(0, 6)
            a.adr(1, "ts_1p1")
            a.bl(ext.lv_label_set_text_va)
            a.mov_r(0, 7)
            a.adr(1, "ts_sl")
            a.bl(ext.lv_label_set_text_va)
            a.ldr_sp(0, 20)
            a.adr(1, "ts_emp")
            a.bl(ext.lv_label_set_text_va)
            a.b16("fer_handled")
            a.label("fer_od_dec")
            a.mov_r(0, 5)
            a.adr(1, "ts_10p1")
            a.bl(ext.lv_label_set_text_va)
            a.b16("fer_clr_aux")

        a.label("fer_chk1024")
        if u1024:
            a.cmp_i(4, 0x5A)
            a.bcc16("ls", "fer_pass")
            a.cmp_i(4, 0x64)
            a.bcc16("ls", "fer_1024_ok")
            a.movs(4, 0x64)
            a.label("fer_1024_ok")
            a.rsb_i(2, 4, 0x64)
            a.cmp_i(3, 0)
            a.bcc16("ne", "fer_1024_dec")
            # 1/1024 分数：lbl_main 动态缩字至 FONT_33（w("1024")=92px < 原版 w("512")，绝不超屏宽！）
            a.push([2], lr=False)
            if ext.font_33_va:
                a.movs(2, 0)
                a.ldr_lit(1, ext.font_33_va)
                a.mov_r(0, 5)
                a.bl(ext.lv_set_text_font_va)
            a.mov_r(0, 5)
            a.adr(1, "ts_1024")
            a.bl(ext.lv_label_set_text_va)
            a.mov_r(0, 6)
            a.adr(1, "ts_1")
            a.bl(ext.lv_label_set_text_va)
            a.mov_r(0, 7)
            a.adr(1, "ts_sl")
            a.bl(ext.lv_label_set_text_va)
            a.pop([2], pc=False)
            a.ldr_sp(0, 20)
            a.cmp_i(2, 0)
            a.bcc16("ne", "fer_1024_f")
            a.adr(1, "ts_emp")
            a.bl(ext.lv_label_set_text_va)
            a.b16("fer_handled")
            a.label("fer_1024_f")
            a.adr(1, "ts_p0d")
            a.bl(ext.lv_label_set_text_fmt_va)
            a.b16("fer_handled")

            a.label("fer_1024_dec")
            a.mov_r(0, 5)
            a.adr(1, "ts_0d")
            a.bl(ext.lv_label_set_text_fmt_va)
            a.label("fer_clr_aux")
            a.mov_r(0, 6)
            a.adr(1, "ts_emp")
            a.bl(ext.lv_label_set_text_va)
            a.mov_r(0, 7)
            a.adr(1, "ts_emp")
            a.bl(ext.lv_label_set_text_va)
            a.ldr_sp(0, 20)
            a.adr(1, "ts_emp")
            a.bl(ext.lv_label_set_text_va)
        else:
            a.label("fer_clr_aux")
            a.mov_r(0, 6)
            a.adr(1, "ts_emp")
            a.bl(ext.lv_label_set_text_va)
            a.mov_r(0, 7)
            a.adr(1, "ts_emp")
            a.bl(ext.lv_label_set_text_va)
            a.ldr_sp(0, 20)
            a.adr(1, "ts_emp")
            a.bl(ext.lv_label_set_text_va)

        a.label("fer_handled")
        a.movs(0, 1)
        a.pop([4, 5, 6, 7], pc=True)
        a.label("fer_pass")
        a.movs(0, 0)
        a.pop([4, 5, 6, 7], pc=True)

        # fmt_MTX 入口
        a.label("cave_fmt_mtx")
        a.sub_sp(12)                        # [sp+0]=lbl_dec, [sp+4]=dec_font, [sp+8]=pwr
        a.str_sp(6, 0)
        a.ldr_lit(1, ext.mtx_dec_font_va)
        a.str_sp(1, 4)
        a.str_sp(0, 8)
        a.mov_r(1, 4)
        a.mov_r(2, 7)
        a.mov_r(3, 5)
        a.bl("fmt_ext_render")
        a.ldr_sp(1, 8)
        a.add_sp(12)
        a.cmp_i(0, 0)
        a.bcc("ne", ext.mtx_done_va)
        a.rsb_i(0, 1, 0x5A)
        a.uxth(0, 0)
        a.b(ext.mtx_hook_va + 6)

        # fmt_RX 入口
        a.label("cave_fmt_rx")
        a.sub_sp(16)                        # [sp+0]=lbl_dec, [sp+4]=dec_font, [sp+8]=pwr, [sp+12]=disp_ram
        a.mov_r(2, 8)
        a.str_sp(2, 0)
        a.ldr_lit(2, ext.rx_dec_font_va)
        a.str_sp(2, 4)
        a.str_sp(0, 8)
        a.str_sp(1, 12)
        a.mov_r(1, 4)
        a.mov_r(2, 6)
        a.mov_r(3, 5)
        a.bl("fmt_ext_render")
        a.ldr_sp(2, 8)
        a.ldr_sp(1, 12)
        a.add_sp(16)
        a.cmp_i(0, 0)
        a.bcc("ne", ext.rx_done_va)
        a.rsb_i(0, 2, 0x5A)
        a.uxth(0, 0)
        a.b(ext.rx_hook_va + 6)

        # RF 0xA9 RX 接收 0xFE (1.1/1) 与正常功率清 OD11（钩在 a9_rx_entry + 8，叶安全 B.W）
        if ext.a9_rx_entry_va:
            a.label("cave_a9_rx")
            a.ldrb_i(3, 3, 0)               # 原版 displaced: ldrb r3, [r3] (HSS 标志字节)
            a.push([4, 5], lr=False)
            a.ldr_lit(4, EXT_RAM_OD11)
            a.movs(5, 0)                    # 默认 OD11 = 0
            if od11:
                a.cmp_i(2, 0xFE)
                a.bcc16("ne", "a9r_st")
                a.movs(2, 0)                # 0xFE -> pwr = 0 (1/1)
                a.lsls_i(5, 3, 27)          # bit 4 = HSS
                a.bcc16("mi", "a9r_clr")
                a.movs(5, 1)                # 非 HSS: 激活 1.1/1
                a.b16("a9r_st")
                a.label("a9r_clr")
                a.movs(5, 0)
            a.label("a9r_st")
            a.strb_i(5, 4, 0)
            a.pop([4, 5], pc=False)
            a.strb_idx(2, 1, 0)             # 原版 displaced: strb r2, [r1, r0]
            a.b(ext.a9_rx_entry_va + 12)

        # Master TX send_a9 发送 0xFE (1.1/1)（叶函数！严格 B.W 无 BL！）
        if od11 and ext.send_a9_vas:
            for sidx, sva in enumerate(ext.send_a9_vas):
                a.label("cave_send_a9_%d" % sidx)
                a.cmp_i(1, 0xBC)
                a.bcc16("ne", "sa9_go_%d" % sidx)
                a.cmp_i(2, 0)
                a.bcc16("ne", "sa9_go_%d" % sidx)
                a.push([3], lr=False)
                a.ldr_lit(3, EXT_RAM_OD11)
                a.ldrb_i(3, 3, 0)
                a.cmp_i(3, 0)
                a.bcc16("eq", "sa9_pop_%d" % sidx)
                a.movs(2, 0xFE)
                a.label("sa9_pop_%d" % sidx)
                a.pop([3], pc=False)
                a.label("sa9_go_%d" % sidx)
                a.raw(bytes.fromhex("4ff0a90c"))  # displaced: mov.w ip, #0xa9
                a.b(sva + 0x10)

    # 3) 16 分组（A..F, 0..9; wire 0x00..0x0F, ALL=0x50）— 徽标读取 wire_ram + 拨轮循环
    if ext.grp_upd_chk_va:
        wire_ram = spec.rf_state_addr + 2
        a.label("cave_grp_load_wire")
        a.ldr_lit(4, wire_ram)
        a.ldrb_i(4, 4, 0)
        a.bx_lr()

        # 拨轮 16 分组步进核心（r0 = delta: +1 或 -1），rx_grp_ram 严格保持原版安全范围（零数组越界）
        a.label("cave_grp_dial_dec")
        a.movs(0, 0xFF)
        a.b16("grp_dial_step")
        a.label("cave_grp_dial_inc")
        a.movs(0, 1)
        a.label("grp_dial_step")
        a.push([0, 2, 3], lr=False)         # 保存 delta 用于返回目标选择
        a.ldr_lit(1, wire_ram)
        a.ldrb_i(2, 1, 0)
        a.adds_r(2, 2, 0)
        a.and_i(2, 2, 0x0F)                 # wire ∈ 0x00..0x0F
        a.strb_i(2, 1, 0)                   # [wire_ram] = w
        a.ldr_lit(1, spec.settings_addr)
        a.strb_i(2, 1, 0x16)                # [settings+0x16] = w（断电持久化）
        # rx_grp_slot = (w - 0x0A) if 0x0A<=w<=0x0D else 0, 再加 base (0 / 1 / [brand_off_ram])
        a.movs(3, 0)
        a.cmp_i(2, 0x0A)
        a.bcc16("lo", "gds_base")
        a.cmp_i(2, 0x0D)
        a.bcc16("hi", "gds_base")
        a.subs_i(2, 0x0A)
        a.mov_r(3, 2)
        a.label("gds_base")
        if ext.rx_grp_base == 1:
            a.adds_i(3, 1)
        elif ext.rx_grp_base < 0:
            a.ldr_lit(1, ext.brand_off_ram)
            a.ldrb_i(1, 1, 0)
            a.adds_r(3, 3, 1)
        a.ldr_lit(1, ext.rx_grp_ram)
        a.strb_i(3, 1, 0)
        a.pop([0, 2, 3], pc=False)
        a.cmp_i(0, 1)
        a.bcc("eq", ext.grp_dial_inc_ret_va)
        a.b(ext.grp_dial_dec_ret_va)

    # 4) EEPROM 持久化 + 恢复出厂（100% 叶安全 B.W，零占用 Trigger Dist，高半字节兼容 Sony/iT32）
    if ext.eep_pack_tail_va:
        # eep_pack 尾钩子（叶函数！）: r0=buf, r1=原版尾字节
        a.label("cave_eep_pack_tail")
        a.push([2, 3], lr=False)
        a.ldr_lit(2, EXT_RAM_KEY_MODE)
        a.ldrb_i(3, 2, 0)                   # key_mode (0..2)
        a.and_i(3, 3, 3)
        a.ldrb_i(2, 2, 1)                   # opt_hide (0..1)
        a.and_i(2, 2, 1)
        a.lsls_i(2, 2, 2)
        a.orrs_r(3, 2)                      # bits = (opt_hide<<2) | key_mode
        if ext.eep_slot_nibble:
            if add_shoot:
                # Keep the old 8..A / C..E tags for ONE. ALL uses 1..3 / 5..7.
                # Untagged stock (0) and erased (F) can never enable it.
                a.ldr_lit(2, EXT_RAM_SHOOT)
                a.ldrb_i(2, 2, 0)
                a.cmp_i(2, 1)
                a.bcc16("ne", "ep_one")
                a.adds_i(3, 1)
                a.b16("ep_tag")
                a.label("ep_one")
            a.orr_i(3, 3, 8)
            if add_shoot:
                a.label("ep_tag")
            a.lsls_i(3, 3, 4)
            a.and_i(1, 1, 0x0F)             # 100% 保留原版低 4 位（Sony/iT32 bit0）
            a.orrs_r(1, 3)
            a.strb_i(1, 0, 0x4F)
        else:
            a.raw(ext.eep_pack_tail_orig6[:4])  # displaced: strb.w r1, [r0, #0x4e]
            if add_shoot:
                a.ldr_lit(2, EXT_RAM_SHOOT)
                a.ldrb_i(2, 2, 0)
                a.lsls_i(2, 2, 3)
                a.orrs_r(3, 2)
            a.orr_i(3, 3, 0xA0)             # 魔数 0xA0
            a.strb_i(3, 0, 0x4F)
        a.pop([2, 3], pc=False)
        a.bx_lr()

        # eep_unpack 钩子（叶安全 B.W）
        def read_tag(done):
            # r1 = saved byte, r2 = OPT/KEY flags. Neither r0 nor the
            # original low nibble may be overwritten on the iT32 tail.
            a.lsrs_i(2, 1, 4)
            if not add_shoot:
                a.cmp_i(2, 8)
                a.bcc16("lo", done)
                return
            a.cmp_i(2, 8)
            a.bcc16("hs", "eu_one")
            a.and_i(3, 2, 3)
            a.cmp_i(3, 0)
            a.bcc16("eq", done)
            a.subs_i(2, 1)
            a.movs(3, 1)
            a.b16("eu_shoot")
            a.label("eu_one")
            a.and_i(3, 2, 3)
            a.cmp_i(3, 3)
            a.bcc16("eq", done)
            a.movs(3, 0)
            a.label("eu_shoot")
            a.ldr_lit(1, EXT_RAM_SHOOT)
            a.strb_i(3, 1, 0)

        a.label("cave_eep_unpack")
        if add_shoot:
            a.push([1, 2], lr=False)
            a.ldr_lit(1, EXT_RAM_SHOOT)
            a.movs(2, 0)
            a.strb_i(2, 1, 0)
            a.pop([1, 2], pc=False)
        if is_it32:
            # r4 = buf, r0 = settings_ram, 尾部 pop {r4, r5, r6, pc}
            a.ldrb_i(1, 4, 0x4F)
            a.push([2, 3], lr=False)
            read_tag("eu_mask_32")
            a.and_i(3, 2, 3)
            a.cmp_i(3, 2 if ar else 1)
            a.bcc16("ls", "eu_km_ok32")
            a.movs(3, 0)
            a.label("eu_km_ok32")
            a.ldr_lit(1, EXT_RAM_KEY_MODE)
            a.strb_i(3, 1, 0)
            a.lsrs_i(3, 2, 2)
            a.and_i(3, 3, 1)
            a.strb_i(3, 1, 1)               # EXT_RAM_OPT_HIDE
            a.ldrb_i(1, 4, 0x4F)
            a.label("eu_mask_32")
            a.and_i(1, 1, 0x0F)
            a.pop([2, 3], pc=False)
            a.strb_i(1, 0, 0x1A)            # 原版 displaced: strb r1, [r0, #0x1a]
            a.pop([4, 5, 6], pc=True)
        else:
            # iT30Pro: r0 = buf，原版 ldrb.w r0, [r0, #0x4e/#0x4f]（叶函数，绝不破坏 r1..r8/ip）
            a.push([1, 2, 3], lr=False)
            a.ldrb_i(1, 0, 0x4F)
            if ext.eep_slot_nibble:
                read_tag("eu_done_p")
            else:
                a.and_i(2, 1, 0xF0)
                a.cmp_i(2, 0xA0)
                a.bcc16("ne", "eu_done_p")
                a.mov_r(2, 1)
                if add_shoot:
                    a.lsrs_i(3, 2, 3)
                    a.and_i(3, 3, 1)
                    a.ldr_lit(1, EXT_RAM_SHOOT)
                    a.strb_i(3, 1, 0)
            a.and_i(3, 2, 3)
            a.cmp_i(3, 2 if ar else 1)
            a.bcc16("ls", "eu_km_okp")
            a.movs(3, 0)
            a.label("eu_km_okp")
            a.ldr_lit(1, EXT_RAM_KEY_MODE)
            a.strb_i(3, 1, 0)
            a.lsrs_i(3, 2, 2)
            a.and_i(3, 3, 1)
            a.strb_i(3, 1, 1)
            a.label("eu_done_p")
            a.pop([1, 2, 3], pc=False)
            a.raw(ext.eep_unpack_orig4)
            if ext.eep_slot_nibble:
                a.and_i(0, 0, 0x0F)
            a.b(ext.eep_unpack_va + 4)

        # eep_load 尾钩子：若 OPT_HIDE==1 则强制关闭光控 S1/S2（清零 settings[pc] 与 photocell_ram）
        a.label("cave_eep_load_pop")
        a.ldr_lit(0, EXT_RAM_OPT_HIDE)
        a.ldrb_i(0, 0, 0)
        a.cmp_i(0, 0)
        a.bcc16("eq", "elp_ret")
        a.movs(0, 0)
        a.ldr_lit(1, ext.photocell_ram)
        a.strb_i(0, 1, 0)
        a.ldr_lit(1, spec.settings_addr)
        if is_it32:
            a.ldr_lit(2, ext.photocell_idx_ram)
            a.ldrb_i(2, 2, 0)
            a.strb_idx(0, 1, 2)
        else:
            a.strb_i(0, 1, optical_index)
        a.label("elp_ret")
        a.raw(ext.eep_load_pop_orig4)       # pop.w {r4..ip, pc}

        # factory_reset 尾钩子：清零 KEY_MODE / OPT_HIDE / OD11 / ATK / AR_SYNCED
        a.label("cave_fac_rst_pop")
        a.ldr_lit(0, EXT_RAM_BASE)
        a.movs(1, 0)
        a.strb_i(1, 0, 0x00)                # OD11
        a.strb_i(1, 0, 0x0D)                # ATK
        a.strb_i(1, 0, 0x0E)                # AR_SYNCED
        a.strb_i(1, 0, 0x18)                # KEY_MODE
        a.strb_i(1, 0, 0x19)                # OPT_HIDE
        if add_shoot:
            a.strb_i(1, 0, EXT_RAM_SHOOT - EXT_RAM_BASE)
        a.raw(ext.fac_rst_pop_orig4)        # pop.w {r4..fp/sl, pc}

    # 5) Settings 轮播扩展：KEY、隐藏光控、拍摄模式和 28 B 回退字库
    if ext.car_before_spacer_va:
        # All extensions use the existing tile constructor before the real Spacer.
        tiles = [(EXT_RAM_TILE_KEY, 0xC88A00, "ts_key"), (EXT_RAM_TILE_OPT, 0x1E7A5A, "ts_opt")]
        if add_shoot:
            tiles.append((EXT_RAM_TILE_SHOOT, 0x5458C4, "ts_shoot"))
        a.label("cave_car_add_tiles")
        a.push([2, 3, 4, 5], lr=True)
        if ext.car_page_reg == 5:
            a.mov_r(4, 5)                   # 统一 r4 = page struct
        for ptr, color, name in tiles:
            a.ldr_i(0, 4, ext.car_cont_off)
            a.movs(1, 0x40)
            a.movs(2, 0x40)
            a.bl(ext.car_create_tile_va)
            a.ldr_i(5, 4, ext.car_spacer_off)
            a.ldr_lit(0, ptr)
            a.str_i(5, 0, 0)
            a.ldr_lit(0, color)
            a.bl(ext.lv_color_hex_va)
            a.mov_r(1, 0)
            a.movs(2, 0)
            a.mov_r(0, 5)
            a.bl(ext.lv_set_bg_color_va)
            a.ldr_i(5, 4, ext.car_tile_lbl_off)
            a.movs(2, 0)
            a.ldr_lit(1, ext.font17_va)
            a.mov_r(0, 5)
            a.bl(ext.lv_set_text_font_va)
            a.adr(1, name)
            a.mov_r(0, 5)
            a.bl(ext.lv_label_set_text_va)
        a.pop([2, 3, 4, 5], lr=True)
        a.movs(1, 0x40)                     # displaced: movs r1, #0x40
        a.movs(0, 0x4A)                     # displaced: movs r0, #0x4a
        a.bx_lr()

        # 5b) 轮播布局后定位新增磁贴与 Spacer，应用隐藏光控并刷新标题
        a.label("cave_car_after_layout")
        a.push([4, 5, 6, 7], lr=True)
        if ext.car_page_reg == 5:
            a.mov_r(4, 5)                   # r4 = page struct
        if is_it32:
            a.ldr_lit(5, ext.car_cnt_ram)
            a.ldrb_i(5, 5, 0)               # r5 = N
        else:
            a.movs(5, ext.car_n_items)
        # x_N = 128 + N * 118
        a.movs(6, 118)
        a.muls(6, 5)
        a.adds_i(6, 128)                    # r6 = x_N
        for idx, (ptr, _, _) in enumerate(tiles):
            if idx:
                a.adds_i(6, 118)
            a.ldr_lit(0, ptr)
            a.ldr_i(0, 0, 0)
            a.movs(1, 7)
            a.mov_r(2, 6)
            a.movs(3, 0)
            a.bl(ext.lv_obj_align_va)
        # align Spacer
        a.adds_i(6, 118)
        a.ldr_i(0, 4, ext.car_spacer_off)
        a.movs(1, 7)
        a.mov_r(2, 6)
        a.movs(3, 0)
        a.bl(ext.lv_obj_align_va)
        # 根据 OPT_HIDE 隐藏/显示原版 Photocell 磁贴
        a.ldr_i(0, 4, ext.car_cont_off)
        if is_it32:
            a.ldr_lit(1, ext.photocell_idx_ram)
            a.ldrb_i(1, 1, 0)
        else:
            a.movs(1, ext.photocell_car_idx)
        a.bl(ext.lv_obj_get_child_va)
        a.cmp_i(0, 0)
        a.bcc16("eq", "cal_title")
        a.ldr_lit(2, EXT_RAM_OPT_HIDE)
        a.ldrb_i(2, 2, 0)
        a.movs(1, 1)                        # LV_OBJ_FLAG_HIDDEN = 1
        a.cmp_i(2, 0)
        a.bcc16("eq", "cal_show_pc")
        a.bl(ext.lv_obj_add_flag_va)
        a.b16("cal_title")
        a.label("cal_show_pc")
        a.bl(ext.lv_obj_clear_flag_va)
        a.label("cal_title")
        a.bl(ext.car_title_fn_va)
        a.pop([4, 5, 6, 7], pc=True)

        # 5c) 恢复选中项：通过 lv_obj_get_child(carousel, [cur_setting_ram]) 安全返回已选磁贴
        a.label("cave_car_get_cur_tile")
        a.ldr_i(0, ext.car_page_reg, ext.car_cont_off)
        a.ldr_lit(1, ext.cur_setting_ram)
        a.ldrb_i(1, 1, 0)
        a.b(ext.lv_obj_get_child_va)

        # 5d) 按对象指针匹配新增磁贴
        a.label("cave_car_click_miss")
        if not is_it32:
            a.bcc16("ne", "ccm_chk_ext")
            a.movs(0, ext.car_n_items - 1)
            a.b(ext.car_click_match_va)
            a.label("ccm_chk_ext")
        for idx, (ptr, _, _) in enumerate(tiles):
            a.ldr_lit(1, ptr)
            a.ldr_i(1, 1, 0)
            a.cmp_r(4, 1)
            a.bcc16("ne", "ccm_next_%d" % idx)
            if is_it32:
                a.ldr_lit(0, ext.car_cnt_ram)
                a.ldrb_i(0, 0, 0)
                if idx:
                    a.adds_i(0, idx)
            else:
                a.movs(0, ext.car_n_items + idx)
            a.b(ext.car_click_match_va)
            a.label("ccm_next_%d" % idx)
        a.label("ccm_ret")
        a.raw(bytes.fromhex("bde8f087" if is_it32 else "bde8f081"))

        # 5e) 居中点击触发：KEY 循环 0->1->(2)->0，OPT 切换 0<->1 并隐藏/显示光控
        a.label("cave_car_click_same")
        if is_it32:
            a.ldr_lit(2, ext.car_cnt_ram)
            a.ldrb_i(2, 2, 0)               # r2 = N
        else:
            a.movs(2, ext.car_n_items)
        a.cmp_r(0, 2)
        a.bcc16("eq", "ccs_key")
        a.adds_i(2, 1)
        a.cmp_r(0, 2)
        a.bcc16("eq", "ccs_opt")
        if add_shoot:
            a.adds_i(2, 1)
            a.cmp_r(0, 2)
            a.bcc16("ne", "ccs_native")
            a.ldr_lit(1, EXT_RAM_SHOOT)
            a.ldrb_i(0, 1, 0)
            a.eor_i(0, 0, 1)
            a.strb_i(0, 1, 0)
            a.b16("ccs_save_ref")
            a.label("ccs_native")
        # 若 OPT_HIDE==1，拦截点击原版 Photocell 磁贴进入子页
        if is_it32:
            a.ldr_lit(2, ext.photocell_idx_ram)
            a.ldrb_i(2, 2, 0)
        else:
            a.movs(2, ext.photocell_car_idx)
        a.cmp_r(0, 2)
        a.bcc16("ne", "ccs_orig")
        a.ldr_lit(2, EXT_RAM_OPT_HIDE)
        a.ldrb_i(2, 2, 0)
        a.cmp_i(2, 0)
        a.bcc("ne", ext.car_click_done_va)
        a.label("ccs_orig")
        if is_it32:
            a.raw(orig_at(ext.car_click_same_va, 4))  # ldrb r1,[r7]; cmp r0, r1 (位置无关)
            a.b(ext.car_click_same_va + 4)
        else:
            # 解码原版 4B: `cmp r0, #imm8; beq tgt`（避免拷贝 PC-rel 分支！）
            o4 = orig_at(ext.car_click_same_va, 4)
            hw0, hw1 = struct.unpack("<HH", o4)
            assert (hw0 & 0xFF00) == 0x2800 and (hw1 & 0xFF00) == 0xD000
            imm8_c = hw0 & 0xFF
            off_b = hw1 & 0xFF
            if off_b >= 0x80:
                off_b -= 0x100
            tgt_b = ext.car_click_same_va + 2 + 4 + off_b * 2
            a.cmp_i(0, imm8_c)
            a.bcc("eq", tgt_b)
            a.b(ext.car_click_same_va + 4)

        a.label("ccs_key")
        a.ldr_lit(1, EXT_RAM_KEY_MODE)
        a.ldrb_i(0, 1, 0)
        a.adds_i(0, 1)
        a.cmp_i(0, 3 if ar else 2)
        a.bcc16("lo", "ccsk_st")
        a.movs(0, 0)
        a.label("ccsk_st")
        a.strb_i(0, 1, 0)
        a.ldr_lit(1, EXT_RAM_ATK_ALARM)
        a.movs(0, 0)
        a.strb_i(0, 1, 0)                   # 清除 ATK 告警
        a.b16("ccs_save_ref")

        a.label("ccs_opt")
        a.ldr_lit(1, EXT_RAM_OPT_HIDE)
        a.ldrb_i(0, 1, 0)
        a.eor_i(0, 0, 1)
        a.and_i(0, 0, 1)
        a.strb_i(0, 1, 0)
        a.cmp_i(0, 0)
        a.bcc16("eq", "ccso_vis")
        # 开启隐藏光控 -> 立刻关闭 S1/S2（清零 settings[pc] 与 photocell_ram）
        a.movs(2, 0)
        a.ldr_lit(1, ext.photocell_ram)
        a.strb_i(2, 1, 0)
        a.ldr_lit(1, spec.settings_addr)
        if is_it32:
            a.ldr_lit(3, ext.photocell_idx_ram)
            a.ldrb_i(3, 3, 0)
            a.strb_idx(2, 1, 3)
        else:
            a.strb_i(2, 1, optical_index)
        a.label("ccso_vis")
        a.push([0], lr=False)               # 保存新 OPT_HIDE 值
        a.ldr_i(0, 6, ext.car_cont_off)     # click_cb 中 r6 指向 page struct
        if is_it32:
            a.ldr_lit(1, ext.photocell_idx_ram)
            a.ldrb_i(1, 1, 0)
        else:
            a.movs(1, ext.photocell_car_idx)
        a.bl(ext.lv_obj_get_child_va)
        a.pop([2], pc=False)
        a.cmp_i(0, 0)
        a.bcc16("eq", "ccs_save_ref")
        a.movs(1, 1)
        a.cmp_i(2, 0)
        a.bcc16("eq", "ccso_clr")
        a.bl(ext.lv_obj_add_flag_va)
        a.b16("ccs_save_ref")
        a.label("ccso_clr")
        a.bl(ext.lv_obj_clear_flag_va)

        a.label("ccs_save_ref")
        # 触发后台 EEPROM 持久化写盘
        a.ldr_lit(1, ext.eep_ctrl_ram)
        a.movs(0, 1)
        a.strb_i(0, 1, ext.eep_dirty_off)
        a.bl(ext.car_title_fn_va)
        if ui or touch or ar:
            a.bl("refresh_key_lbl")
        a.b(ext.car_click_done_va)

        # 5f) 轮播标题渲染（叶安全 B.W，零 BL！中/英文双语零豆腐块！）
        a.label("cave_car_title")
        a.ldr_lit(1, ext.cur_setting_ram)
        a.ldrb_i(1, 1, 0)
        if is_it32:
            a.ldr_lit(2, ext.car_cnt_ram)
            a.ldrb_i(2, 2, 0)
        else:
            a.movs(2, ext.car_n_items)
        a.cmp_r(1, 2)
        a.bcc16("hs", "cct_ext")
        if is_it32:
            a.raw(bytes.fromhex("2de9f04f"))  # displaced: push.w {r4..fp, lr}
        else:
            a.ldr_lit(0, ext.car_title_settings_ram)
            a.ldr_lit(1, ext.cur_setting_ram)
        a.b(ext.car_title_fn_va + 4)

        a.label("cct_ext")
        # r1 = idx (N 或 N+1), r2 = N -> r3 = lang (0=CN, !=0=EN)
        a.ldr_lit(0, ext.car_title_settings_ram)
        if is_it32:
            a.ldr_lit(3, ext.lang_idx_ram)
            a.ldrb_i(3, 3, 0)
            a.ldrb_idx(3, 0, 3)
        else:
            a.ldrb_i(3, 0, ext.lang_off)
        a.ldr_lit(0, ext.car_title_ui_ram)
        a.ldr_i(0, 0, 0)                    # r0 = title_lbl
        a.cmp_r(1, 2)
        a.bcc16("ne", "cct_opt")
        # KEY 标题
        a.ldr_lit(2, EXT_RAM_KEY_MODE)
        a.ldrb_i(2, 2, 0)
        a.cmp_i(3, 0)
        a.bcc16("ne", "cct_key_en")
        a.cmp_i(2, 1)
        a.bcc16("eq", "cct_k_cn1")
        a.cmp_i(2, 2)
        a.bcc16("eq", "cct_k_cn2")
        a.adr(1, "s_key_cn0")
        a.b(ext.lv_label_set_text_va)
        a.label("cct_k_cn1")
        a.adr(1, "s_key_cn1")
        a.b(ext.lv_label_set_text_va)
        a.label("cct_k_cn2")
        a.adr(1, "s_key_cn2")
        a.b(ext.lv_label_set_text_va)
        a.label("cct_key_en")
        a.cmp_i(2, 1)
        a.bcc16("eq", "cct_k_en1")
        a.cmp_i(2, 2)
        a.bcc16("eq", "cct_k_en2")
        a.adr(1, "s_key_en0")
        a.b(ext.lv_label_set_text_va)
        a.label("cct_k_en1")
        a.adr(1, "s_key_en1")
        a.b(ext.lv_label_set_text_va)
        a.label("cct_k_en2")
        a.adr(1, "s_key_en2")
        a.b(ext.lv_label_set_text_va)
        # OPT (隐藏光控) 标题
        a.label("cct_opt")
        if add_shoot:
            a.adds_i(2, 2)
            a.cmp_r(1, 2)
            a.bcc16("ne", "cct_no_shoot")
            a.ldr_lit(2, EXT_RAM_SHOOT)
            a.ldrb_i(2, 2, 0)
            a.cmp_i(2, 1)
            a.bcc16("eq", "cct_all")
            a.adr(1, "s_shoot_one")
            a.b(ext.lv_label_set_text_va)
            a.label("cct_all")
            a.adr(1, "s_shoot_all")
            a.b(ext.lv_label_set_text_va)
            a.label("cct_no_shoot")
        a.ldr_lit(2, EXT_RAM_OPT_HIDE)
        a.ldrb_i(2, 2, 0)
        a.cmp_i(3, 0)
        a.bcc16("ne", "cct_opt_en")
        a.cmp_i(2, 0)
        a.bcc16("ne", "cct_o_cn1")
        a.adr(1, "s_opt_cn0")
        a.b(ext.lv_label_set_text_va)
        a.label("cct_o_cn1")
        a.adr(1, "s_opt_cn1")
        a.b(ext.lv_label_set_text_va)
        a.label("cct_opt_en")
        a.cmp_i(2, 0)
        a.bcc16("ne", "cct_o_en1")
        a.adr(1, "s_opt_en0")
        a.b(ext.lv_label_set_text_va)
        a.label("cct_o_en1")
        a.adr(1, "s_opt_en1")
        a.b(ext.lv_label_set_text_va)

    # 6) 3 层抗重放核心（TX + RX: 88 B SPECK-64/128 + CC2500 白化/12B/频偏/0x1A拦截 + 轮询即时同步）
    if use_segs and len(ext.ext_cave_segs) >= 2:
        a.switch_segment(ext.ext_cave_segs[1][0], ext.ext_cave_segs[1][0] + ext.ext_cave_segs[1][1])
    if ar:
        k128 = struct.pack("<4I", *antireplay.derive_master_key_128(key))
        fdelta = antireplay.derive_cc2500_freq_delta(key)
        speck_code = antireplay.emit_speck64_128_thumb1()

        a.align(4)
        a.label("ar_speck_fn")
        a.raw(speck_code)
        a.align(4)
        a.label("ar_k128")
        a.raw(k128)

        # 6a) write_reg 入口拦截: KEY_MODE==2 时 PKTLEN(4/1)->12, PKTCTRL0|=0x40
        a.label("cave_ar_wr")
        a.ldr_lit(3, EXT_RAM_KEY_MODE)
        a.ldrb_i(3, 3, 0)
        a.cmp_i(3, 2)
        a.bcc16("ne", "awr_go")
        a.cmp_i(0, 0x06)
        a.bcc16("ne", "awr_c8")
        a.cmp_i(1, 4)
        a.bcc16("eq", "awr_set12")
        a.cmp_i(1, 1)
        a.bcc16("ne", "awr_go")
        a.label("awr_set12")
        a.movs(1, antireplay.SECURE_PKTLEN)
        a.b16("awr_go")
        a.label("awr_c8")
        a.cmp_i(0, 0x08)
        a.bcc16("ne", "awr_c13")
        a.orr_i(1, 1, antireplay.CC2500_WHITE_DATA_BIT)
        a.b16("awr_go")
        a.label("awr_c13")
        a.cmp_i(0, 0x13)
        a.bcc16("ne", "awr_go")
        a.movs(1, 0x42)                     # 8B 前导（与 TT685/AD200/X3/V100 统一物理层反制）
        a.label("awr_go")
        a.raw(bytes.fromhex("73b50446"))    # displaced: push {r0,r1,r4,r5,r6,lr}; mov r4, r0
        a.b(spec.write_reg + 4)

        # 6b) set_ch 24 位密钥频偏注入（r4 = ch 0..31）
        a.label("cave_ar_setch")
        a.push([5, 6], lr=True)
        a.ldr_lit(5, ext.ftbl_f2)
        a.ldrb_idx(6, 5, 4)
        a.lsls_i(6, 6, 16)
        a.ldr_lit(5, ext.ftbl_f1)
        a.ldrb_idx(1, 5, 4)
        a.orr_lsl(6, 6, 1, 8)
        a.ldr_lit(5, ext.ftbl_f0)
        a.ldrb_idx(1, 5, 4)
        a.orrs_r(6, 1)
        a.ldr_lit(0, EXT_RAM_KEY_MODE)
        a.ldrb_i(0, 0, 0)
        a.cmp_i(0, 2)
        a.bcc16("ne", "iasc_wr")
        a.ldr_lit(1, fdelta & 0xFFFFFFFF)
        a.adds_r(6, 6, 1)
        a.label("iasc_wr")
        a.lsrs_i(1, 6, 16)
        a.uxtb(1, 1)
        a.movs(0, 0x0D)
        a.bl(spec.write_reg)
        a.lsrs_i(1, 6, 8)
        a.uxtb(1, 1)
        a.movs(0, 0x0E)
        a.bl(spec.write_reg)
        a.uxtb(1, 6)
        a.movs(0, 0x0F)
        a.bl(spec.write_reg)
        a.pop([5, 6], pc=True)

        # 6c) poll_tx / poll_rx 即时同步 CC2500（0 <-> 1 <-> 2 切换毫秒级写入 PKTLEN/PKTCTRL0/FREQ/SYNC）
        a.label("cave_it_poll")
        a.push([2, 3, 4], lr=True)
        a.ldr_lit(4, EXT_RAM_BASE)
        a.ldrb_i(3, 4, 0x18)                # cur = EXT_RAM_KEY_MODE
        a.ldrb_i(2, 4, 0x0E)                # synced = EXT_RAM_AR_SYNCED
        a.cmp_r(3, 2)
        a.bcc16("eq", "cip_steady")
        a.strb_i(3, 4, 0x0E)
        a.movs(1, antireplay.SECURE_PKTLEN if True else 4)
        a.cmp_i(3, 2)
        a.bcc16("eq", "cip_w6")
        a.movs(1, 4)
        a.label("cip_w6")
        a.movs(0, 0x06)
        a.bl(spec.write_reg)
        a.movs(1, 0x00)                     # write_reg 钩子在 mode==2 自动 |= 0x40
        a.movs(0, 0x08)
        a.bl(spec.write_reg)
        a.movs(1, 0x22)                     # write_reg 钩子在 mode==2 自动改为 0x42 (8B 前导)
        a.movs(0, 0x13)
        a.bl(spec.write_reg)
        a.ldrb_i(0, spec.poll_base_reg, 1)  # ch_0based = [rf_state+1]
        a.bl(ext.set_ch_va)
        a.ldrb_i(3, 4, 0x18)                # 重新加载 KEY_MODE (r3 为调用方保存寄存器)
        a.ldrb_i(0, spec.poll_base_reg, 3)  # id
        a.cmp_i(3, 0)
        a.bcc16("eq", "cip_force")
        a.adds_i(0, 0x80)
        a.label("cip_force")
        a.movs(1, 0xFF)                     # 强制与 cache 不等 -> 原版立刻调 s2.fn 刷新 SYNC!
        a.pop([2, 3, 4], pc=True)
        a.label("cip_steady")
        a.ldrb_i(1, spec.poll_base_reg, spec.poll_cache_off)
        a.ldrb_i(0, spec.poll_base_reg, 3)
        a.cmp_i(3, 0)
        a.bcc16("eq", "cip_ret")
        a.adds_i(0, 0x80)
        a.label("cip_ret")
        a.pop([2, 3, 4], pc=True)

        # 6d) 0x1A 盲闪旁路拦截（KEY_MODE==2 时禁用 1 B 盲闪）
        a.label("cave_ar_1a")
        a.ldrb_i(0, 7, 0)
        a.push([1], lr=False)
        a.ldr_lit(1, EXT_RAM_KEY_MODE)
        a.ldrb_i(1, 1, 0)
        a.cmp_i(1, 2)
        a.bcc16("ne", "a1a_ok")
        a.movs(0, 0)
        a.label("a1a_ok")
        a.pop([1], pc=False)
        a.cmp_i(0, 0x1A)
        a.bx_lr()

        # 6e) RX 读 FIFO + 12 B SPECK-64/128 解密/MAC/W=4096/KeeLoq/ATK（r6 = rx_buf）
        a.label("cave_ar_rx_burst")
        a.push([4, 5, 7], lr=True)
        a.ldr_lit(5, EXT_RAM_BASE)
        a.ldrb_i(0, 5, 0x18)
        a.cmp_i(0, 2)
        a.bcc16("eq", "iarx_sec")
        # 非抗重放: 原版 4 字节读取
        a.movs(4, 0)
        a.label("iarx_4l")
        a.bl(ext.spi_rx_va)
        a.strb_idx(0, 6, 4)
        a.adds_i(4, 1)
        a.cmp_i(4, 4)
        a.bcc16("lo", "iarx_4l")
        a.pop([4, 5, 7], pc=True)

        a.label("iarx_sec")
        # 读取 12 字节到 EXT_RAM_AR_RXBUF
        a.movs(4, 0)
        a.label("iarx_12l")
        a.bl(ext.spi_rx_va)
        a.adds_i(4, 0x40)
        a.strb_idx(0, 5, 4)
        a.subs_i(4, 0x3F)
        a.cmp_i(4, antireplay.SECURE_PKTLEN)
        a.bcc16("lo", "iarx_12l")
        a.sub_sp(16)                        # [sp+0..7]=blk, [sp+8]=ks_hi, [sp+12]=ks_lo
        a.ldr_i(7, 5, 0x40)                 # c_word
        a.ldr_i(4, 5, 0x44)                 # (meta<<24)|ctr24
        a.ror_i(2, 4, 24)                   # x1 = (ctr24<<8)|meta
        a.ldr_lit(3, spec.rf_state_addr)
        a.ldrb_i(0, 3, 1)                   # ch_0based
        a.adds_i(0, 1)                      # channel_1based (1..32)
        a.ldrb_i(1, 3, 3)                   # rf_id (0..99)
        a.movw(3, 0xA55A)
        a.orr_lsl(3, 3, 1, 16)
        a.orr_lsl(3, 3, 0, 24)              # y1 = (ch<<24)|(id<<16)|0xA55A
        a.str_sp(2, 0)
        a.str_sp(3, 4)
        a.mov_r(0, 13)
        a.adr(1, "ar_k128")
        a.bl("ar_speck_fn")
        a.ldr_sp(0, 0)
        a.ldr_sp(1, 4)
        a.str_sp(0, 8)
        a.str_sp(1, 12)
        # Block 2 MAC
        a.eors_r(0, 7)
        a.ror_i(2, 4, 24)
        a.eors_r(1, 2)
        a.str_sp(0, 0)
        a.str_sp(1, 4)
        a.mov_r(0, 13)
        a.adr(1, "ar_k128")
        a.bl("ar_speck_fn")
        a.ldr_sp(0, 0)
        a.ldr_sp(1, 4)
        a.eors_r(0, 1)
        a.ldr_i(1, 5, 0x48)
        a.cmp_r(0, 1)
        a.bcc16("ne", "iarx_atk")
        a.ubfx(0, 4, 0, 24)                 # ctr24
        a.cmp_i(0, 0)
        a.bcc16("eq", "iarx_atk")
        a.lsrs_i(3, 0, 8)
        a.adds_i(3, 1)
        a.lsrs_i(3, 3, 16)
        a.bcc16("ne", "iarx_atk")           # rx_ctr >= 0xFFFF00 -> 顶格防永锁拦截!
        a.ubfx(1, 4, 24, 2)                 # tx_id (0..3)
        a.lsls_i(1, 1, 2)
        a.mov_r(2, 5)
        a.adds_i(2, 0x20)                   # &last_ctr[0]
        a.ldr_idx(3, 2, 1)
        a.cmp_i(3, 0)
        a.bcc16("eq", "iarx_ok")
        a.cmp_r(0, 3)
        a.bcc16("ls", "iarx_atk")
        a.subs_r(4, 0, 3)
        a.subs_i(4, 1)
        a.lsrs_i(4, 4, 12)                  # diff <= 4096
        a.bcc16("eq", "iarx_ok")
        # KeeLoq 双帧重同步
        a.mov_r(3, 5)
        a.adds_i(3, 0x30)
        a.ldr_idx(4, 3, 1)
        a.cmp_i(4, 0)
        a.bcc16("eq", "iarx_arm")
        a.adds_i(4, 1)
        a.cmp_r(0, 4)
        a.bcc16("eq", "iarx_ok")
        a.label("iarx_arm")
        a.str_idx(0, 3, 1)
        a.b16("iarx_drop")
        a.label("iarx_ok")
        a.str_idx(0, 2, 1)
        a.mov_r(3, 5)
        a.adds_i(3, 0x30)
        a.movs(0, 0)
        a.str_idx(0, 3, 1)
        a.strb_i(0, 5, 0x0D)                # 清 ATK 告警
        a.ldr_sp(1, 12)
        a.eors_r(7, 1)                      # 解密 4 B 载荷
        a.str_i(7, 6, 0)
        a.b16("iarx_ret")
        a.label("iarx_atk")
        a.movs(0, 1)
        a.strb_i(0, 5, 0x0D)                # 置红字 ATK 告警
        a.label("iarx_drop")
        a.movs(0, 0)
        a.str_i(0, 6, 0)                    # 清零丢弃伪造/重放帧
        a.label("iarx_ret")
        a.add_sp(16)
        a.pop([4, 5, 7], pc=True)

        # 6f) TX 12 B SPECK-64/128 打包核（入参 r0 = orig_tx_buf -> 返回 r0 = tx_ptr, r1 = tx_len）
        a.label("ar_tx_pack_core")
        a.push([2, 3, 4, 5, 6, 7], lr=True)
        a.ldr_lit(5, EXT_RAM_BASE)
        a.ldrb_i(1, 5, 0x18)
        a.cmp_i(1, 2)
        a.bcc16("eq", "iatx_sec")
        a.movs(1, 4)                        # 非抗重放: 原版 4B
        a.pop([2, 3, 4, 5, 6, 7], pc=True)

        a.label("iatx_sec")
        a.sub_sp(8)                         # [sp+0..7] = SPECK blk
        a.ldr_i(7, 0, 0)                    # r7 = payload4 (LE)
        a.ldr_i(4, 5, 0x4C)                 # ctr = ++EXT_RAM_AR_TX_CTR (24-bit, skip 0)
        a.adds_i(4, 1)
        a.ubfx(4, 4, 0, 24)
        a.cmp_i(4, 0)
        a.bcc16("ne", "iatx_cnz")
        a.movs(4, 1)
        a.label("iatx_cnz")
        a.str_i(4, 5, 0x4C)
        # r6 = (meta<<24) | ctr24, meta = tx_id & 3
        a.movs(0, tx_id)
        a.orr_lsl(6, 4, 0, 24)
        a.ror_i(2, 6, 24)                   # x1 = (ctr24<<8) | meta
        a.ldr_lit(3, spec.rf_state_addr)
        a.ldrb_i(0, 3, 1)                   # ch_0based
        a.adds_i(0, 1)                      # channel_1based
        a.ldrb_i(1, 3, 3)                   # rf_id
        a.movw(3, 0xA55A)
        a.orr_lsl(3, 3, 1, 16)
        a.orr_lsl(3, 3, 0, 24)              # y1
        a.str_sp(2, 0)
        a.str_sp(3, 4)
        a.mov_r(0, 13)
        a.adr(1, "ar_k128")
        a.bl("ar_speck_fn")
        a.ldr_sp(0, 0)                      # ks_hi
        a.ldr_sp(1, 4)                      # ks_lo
        a.eors_r(7, 1)                      # cipher4 = payload4 ^ ks_lo
        a.str_i(7, 5, 0x40)                 # rxbuf[0..3] = cipher4
        a.str_i(6, 5, 0x44)                 # rxbuf[4..7] = ctr24 | (meta<<24)
        # Block 2 MAC: x2 = ks_hi ^ cipher4, y2 = ks_lo ^ x1
        a.eors_r(0, 7)
        a.ror_i(2, 6, 24)
        a.eors_r(1, 2)
        a.str_sp(0, 0)
        a.str_sp(1, 4)
        a.mov_r(0, 13)
        a.adr(1, "ar_k128")
        a.bl("ar_speck_fn")
        a.ldr_sp(0, 0)
        a.ldr_sp(1, 4)
        a.eors_r(0, 1)                      # tag4 = tag_hi ^ tag_lo
        a.str_i(0, 5, 0x48)                 # rxbuf[8..11] = tag4
        a.add_sp(8)
        a.mov_r(0, 5)
        a.adds_i(0, 0x40)                   # r0 = EXT_RAM_AR_RXBUF
        a.movs(1, antireplay.SECURE_PKTLEN) # r1 = 12
        a.pop([2, 3, 4, 5, 6, 7], pc=True)

        # TX_4B 包装 (buf in r5, len in r6, r4=0x7F)
        a.label("cave_tx4_prep")
        a.push([0, 1], lr=True)
        a.mov_r(0, 5)
        a.bl("ar_tx_pack_core")
        a.mov_r(5, 0)
        a.mov_r(6, 1)
        a.movs(4, 0x7F)
        a.pop([0, 1], pc=True)

        if ext.tx4_v2_ldbuf_va:
            # iT32 TX_4B_v2 包装 (buf in r6, len in r5, r4=0x7F)
            a.label("cave_tx4_v2_prep")
            a.push([0, 1], lr=True)
            a.mov_r(0, 6)
            a.bl("ar_tx_pack_core")
            a.mov_r(6, 0)
            a.mov_r(5, 1)
            a.movs(4, 0x7F)
            a.pop([0, 1], pc=True)

        # TX_2B (0xD5 xx 引闪触发/预闪/试闪) 包装 (buf in r5, len in r6, r4=0x7F)
        # 抗重放模式下仅取前 2B 零填充至 4B ([0xD5, cmd, 0x00, 0x00])，经 SPECK-64/128 打包为 12B 发送
        if tx_extra and tx_extra.get("tx2_hook_va"):
            a.label("cave_tx2_prep")
            a.push([0, 1], lr=True)
            a.ldr_lit(0, EXT_RAM_KEY_MODE)
            a.ldrb_i(0, 0, 0)
            a.cmp_i(0, 2)
            a.bcc16("eq", "ct2_ar")
            a.movs(6, 2)
            a.movs(4, 0x7F)
            a.pop([0, 1], pc=True)
            a.label("ct2_ar")
            a.sub_sp(4)
            a.ldrb_i(0, 5, 0)
            a.ldrb_i(1, 5, 1)
            a.orr_lsl(0, 0, 1, 8)           # [b0, b1, 0x00, 0x00]，杜绝残余字节污染
            a.str_sp(0, 0)
            a.mov_r(0, 13)
            a.bl("ar_tx_pack_core")
            a.add_sp(4)
            a.mov_r(5, 0)
            a.mov_r(6, 1)
            a.movs(4, 0x7F)
            a.pop([0, 1], pc=True)

        # TX_1B_D5 半按预装门控：KEY_MODE==2 时跳过 1B 0xD5 预装，使快门自动走 TX_2B ([0xD5, 0x19]) 12B SPECK
        if tx_extra and tx_extra.get("tx1_entry_va"):
            a.label("cave_tx1_guard")
            a.ldr_lit(0, EXT_RAM_KEY_MODE)
            a.ldrb_i(0, 0, 0)
            a.cmp_i(0, 2)
            a.bcc16("ne", "ct1_orig")
            a.bx_lr()
            a.label("ct1_orig")
            a.raw(bytes.fromhex("70b50121"))
            a.b(tx_extra["tx1_entry_va"] + 4)

    # 7) 状态栏独立 KEY(金) / AR(青) / ATK(红) / STD(灰) 徽标 + 触屏循环切换
    if use_segs and len(ext.ext_cave_segs) >= 3:
        a.switch_segment(ext.ext_cave_segs[2][0], ext.ext_cave_segs[2][0] + ext.ext_cave_segs[2][1])
    if ui or touch or ar:
        a.label("refresh_key_lbl")
        a.push([4, 5], lr=True)
        a.ldr_lit(4, EXT_RAM_TKEY_LBL)
        a.ldr_i(4, 4, 0)
        a.cmp_i(4, 0)
        a.bcc16("eq", "rkl_ret")
        if lv_is_valid_va:
            a.mov_r(0, 4)
            a.bl(lv_is_valid_va)
            a.cmp_i(0, 0)
            a.bcc16("eq", "rkl_ret")
        a.ldr_lit(5, EXT_RAM_ATK_ALARM)
        a.ldrb_i(5, 5, 0)
        a.cmp_i(5, 0)
        a.bcc16("eq", "rkl_noatk")
        a.ldr_lit(0, 0x00FF2020)            # 红色 ATK 告警
        a.bl(ext.lv_color_hex_va)
        a.mov_r(1, 0)
        a.movs(2, 0)
        a.mov_r(0, 4)
        a.bl(ext.lv_set_text_color_va)
        a.adr(1, "ts_atk")
        a.mov_r(0, 4)
        a.bl(ext.lv_label_set_text_va)
        a.b16("rkl_ret")
        a.label("rkl_noatk")
        a.ldr_lit(5, EXT_RAM_KEY_MODE)
        a.ldrb_i(5, 5, 0)
        a.cmp_i(5, 0)
        a.bcc16("eq", "rkl_off")
        a.cmp_i(5, 2)
        a.bcc16("eq", "rkl_ar")
        a.ldr_lit(0, 0x00FFD700)            # 金色 KEY
        a.bl(ext.lv_color_hex_va)
        a.mov_r(1, 0)
        a.movs(2, 0)
        a.mov_r(0, 4)
        a.bl(ext.lv_set_text_color_va)
        a.adr(1, "ts_key")
        a.mov_r(0, 4)
        a.bl(ext.lv_label_set_text_va)
        a.b16("rkl_ret")
        a.label("rkl_ar")
        a.ldr_lit(0, 0x0000E5FF)            # 青色 AR 抗重放
        a.bl(ext.lv_color_hex_va)
        a.mov_r(1, 0)
        a.movs(2, 0)
        a.mov_r(0, 4)
        a.bl(ext.lv_set_text_color_va)
        a.adr(1, "ts_ar")
        a.mov_r(0, 4)
        a.bl(ext.lv_label_set_text_va)
        a.b16("rkl_ret")
        a.label("rkl_off")
        a.ldr_lit(0, 0x00808080)            # 灰色 STD
        a.bl(ext.lv_color_hex_va)
        a.mov_r(1, 0)
        a.movs(2, 0)
        a.mov_r(0, 4)
        a.bl(ext.lv_set_text_color_va)
        a.adr(1, "ts_std" if touch else "ts_emp")
        a.mov_r(0, 4)
        a.bl(ext.lv_label_set_text_va)
        a.label("rkl_ret")
        a.pop([4, 5], pc=True)

        if touch:
            if use_segs and len(ext.ext_cave_segs) >= 6:
                a.switch_segment(ext.ext_cave_segs[3][0], ext.ext_cave_segs[3][0] + ext.ext_cave_segs[3][1])
            a.label("refresh_mode_lbl")
            a.push([4], lr=True)
            a.ldr_lit(4, EXT_RAM_TMODE_LBL)
            a.ldr_i(4, 4, 0)
            a.cmp_i(4, 0)
            a.bcc16("eq", "rml_ret")
            if lv_is_valid_va:
                a.mov_r(0, 4)
                a.bl(lv_is_valid_va)
                a.cmp_i(0, 0)
                a.bcc16("eq", "rml_ret")
            a.ldr_lit(0, ext.mode_ram)
            a.ldrb_i(0, 0, 0)
            a.and_i(0, 0, 3)
            a.cmp_i(0, 1)
            a.bcc16("eq", "rml_m")
            a.cmp_i(0, 2)
            a.bcc16("eq", "rml_mul")
            a.adr(1, "ts_ttl")
            a.b16("rml_set")
            a.label("rml_m")
            a.adr(1, "ts_m")
            a.b16("rml_set")
            a.label("rml_mul")
            a.adr(1, "ts_mul")
            a.label("rml_set")
            a.mov_r(0, 4)
            a.bl(ext.lv_label_set_text_va)
            a.label("rml_ret")
            a.pop([4], pc=True)

            # touch_key_cb: 点击循环 EXT_RAM_KEY_MODE 0->1->(2)->0 + 清 ATK + 持久化 + 刷新徽标
            a.label("touch_key_cb")
            a.push([4, 5], lr=True)
            a.bl(ext.lv_event_get_code_va)
            a.cmp_i(0, 7)                    # LV_EVENT_CLICKED == 7（抗轻抖，单次稳定触发）
            a.bcc16("ne", "tkc_ret")
            a.ldr_lit(4, EXT_RAM_KEY_MODE)
            a.ldrb_i(0, 4, 0)
            a.adds_i(0, 1)
            a.cmp_i(0, 3 if ar else 2)
            a.bcc16("lo", "tkc_st")
            a.movs(0, 0)
            a.label("tkc_st")
            a.strb_i(0, 4, 0)
            a.ldr_lit(4, EXT_RAM_ATK_ALARM)
            a.movs(0, 0)
            a.strb_i(0, 4, 0)
            if ext.eep_ctrl_ram:
                a.ldr_lit(4, ext.eep_ctrl_ram)
                a.movs(0, 1)
                a.strb_i(0, 4, ext.eep_dirty_off)
            a.bl("refresh_key_lbl")
            a.label("tkc_ret")
            a.pop([4, 5], pc=True)

            a.label("touch_mode_cb")
            a.push([4, 5], lr=True)
            a.bl(ext.lv_event_get_code_va)
            a.cmp_i(0, 7)                    # LV_EVENT_CLICKED == 7
            a.bcc16("ne", "tmc_ret")
            a.ldr_lit(4, ext.mode_ram)
            a.ldrb_i(0, 4, 0)
            a.and_i(1, 0, 0xFC)
            a.and_i(2, 0, 3)
            a.adds_i(2, 1)
            a.cmp_i(2, 3)
            a.bcc16("lo", "tmc_ok")
            a.movs(2, 0)
            a.label("tmc_ok")
            a.adds_r(0, 1, 2)
            a.strb_i(0, 4, 0)
            a.cmp_i(2, 1)
            a.bcc16("eq", "tmc_upd")
            a.ldr_lit(5, EXT_RAM_OD11)
            a.movs(0, 0)
            a.strb_i(0, 5, 0)
            a.label("tmc_upd")
            a.bl("refresh_mode_lbl")
            a.label("tmc_ret")
            a.pop([4, 5], pc=True)

        # cave_sbar_wrap: 本地闪光 / RX 从属屏共用（绝不创建 TX 分组按钮、绝不解引用已销毁 TX 卡片！）
        if use_segs and len(ext.ext_cave_segs) >= 6:
            a.switch_segment(ext.ext_cave_segs[4][0], ext.ext_cave_segs[4][0] + ext.ext_cave_segs[4][1])
        elif use_segs and len(ext.ext_cave_segs) >= 5:
            a.switch_segment(ext.ext_cave_segs[3][0], ext.ext_cave_segs[3][0] + ext.ext_cave_segs[3][1])
        a.label("cave_sbar_wrap")
        a.push([4, 5], lr=True)
        a.mov_r(4, 0)
        a.bl(ext.sbar_va)
        if tx16_info is not None:
            a.ldr_lit(1, TX16_RAM_LBL)
            a.movs(0, 0)
            a.str_i(0, 1, 0)                # 离开 TX 屏立即清零 TX16_RAM_LBL，杜绝悬空指针
        a.mov_r(0, 4)
        a.bl(ext.lv_label_create_va)
        a.mov_r(5, 0)
        a.ldr_lit(1, EXT_RAM_TKEY_LBL)
        a.str_i(5, 1, 0)
        a.movs(2, 0)
        a.ldr_lit(1, ext.font17_va)
        a.bl(ext.lv_set_text_font_va)
        if touch and is_it30pro:
            # 扩大点击热区 (pad_ver=4, pad_hor=6)，对齐 y=0 满占 24px 顶栏高度
            for pad_off, pad_v in ((232, 4), (242, 6), (252, 6), (262, 4)):
                a.movs(2, 0)
                a.movs(1, pad_v)
                a.mov_r(0, 5)
                a.bl(ext.lv_set_bg_color_va + pad_off)
            a.movs(3, 0)
        else:
            a.movs(3, 4)
        a.movs(2, 24)
        a.rsb_i(2, 2, 0)
        a.movs(1, 2)
        a.mov_r(0, 5)
        a.bl(ext.lv_obj_align_va)
        if touch:
            a.movs(1, 2)
            a.mov_r(0, 5)
            a.bl(ext.lv_obj_add_flag_va)
            a.movs(3, 0)
            a.movs(2, 0)
            a.mov_sym_thumb(1, "touch_key_cb")
            a.mov_r(0, 5)
            a.bl(ext.lv_obj_add_event_cb_va)
        a.bl("refresh_key_lbl")
        if touch:
            a.mov_r(0, 4)
            a.bl(ext.lv_label_create_va)
            a.mov_r(5, 0)
            a.ldr_lit(1, EXT_RAM_TMODE_LBL)
            a.str_i(5, 1, 0)
            a.movs(2, 0)
            a.ldr_lit(1, ext.font17_va)
            a.bl(ext.lv_set_text_font_va)
            a.ldr_lit(0, 0x0000D4FF)
            a.bl(ext.lv_color_hex_va)
            a.mov_r(1, 0)
            a.movs(2, 0)
            a.mov_r(0, 5)
            a.bl(ext.lv_set_text_color_va)
            if is_it30pro:
                for pad_off, pad_v in ((232, 4), (242, 6), (252, 6), (262, 4)):
                    a.movs(2, 0)
                    a.movs(1, pad_v)
                    a.mov_r(0, 5)
                    a.bl(ext.lv_set_bg_color_va + pad_off)
                a.movs(3, 0)
            else:
                a.movs(3, 4)
            a.movs(2, 26)
            a.movs(1, 2)
            a.mov_r(0, 5)
            a.bl(ext.lv_obj_align_va)
            a.movs(1, 2)
            a.mov_r(0, 5)
            a.bl(ext.lv_obj_add_flag_va)
            a.movs(3, 0)
            a.movs(2, 0)
            a.mov_sym_thumb(1, "touch_mode_cb")
            a.mov_r(0, 5)
            a.bl(ext.lv_obj_add_event_cb_va)
            a.bl("refresh_mode_lbl")
        a.pop([4, 5], pc=True)

        # cave_sbar_wrap_tx: 仅挂钩 TX 主控屏 Status_bar 调用点 (sbar_callers[1])，在卡片创建后添加圆角分组翻页胶囊并居中刷新卡片
        if tx16_info is not None:
            a.label("cave_sbar_wrap_tx")
            a.push([4, 5], lr=True)
            a.mov_r(4, 0)
            a.bl("cave_sbar_wrap")
            # 顶栏 TX 分组页圆角深青绿按钮 (x=+72, y=2, pad_hor=6, pad_ver=2, radius=6):
            # A-D/E-1/2-5/6-9 (C) 或 A-C/D-F/0-2/3-5/6-8/9-B (S/N/F/O/L)
            a.mov_r(0, 4)
            a.bl(ext.lv_label_create_va)
            a.mov_r(5, 0)
            a.ldr_lit(1, TX16_RAM_LBL)
            a.str_i(5, 1, 0)
            a.movs(2, 0)
            a.ldr_lit(1, ext.font17_va)
            a.bl(ext.lv_set_text_font_va)
            a.ldr_lit(0, 0x0000FF88)
            a.bl(ext.lv_color_hex_va)
            a.mov_r(1, 0)
            a.movs(2, 0)
            a.mov_r(0, 5)
            a.bl(ext.lv_set_text_color_va)
            a.ldr_lit(0, 0x000F403C)        # 深青绿胶囊底色
            a.bl(ext.lv_color_hex_va)
            a.mov_r(1, 0)
            a.movs(2, 0)
            a.mov_r(0, 5)
            a.bl(ext.lv_set_bg_color_va)
            for st_off, st_v in ((24, 0xFF), (272, 6), (232, 4), (242, 8), (252, 8), (262, 4)):
                a.movs(2, 0)
                a.movs(1, st_v)
                a.mov_r(0, 5)
                a.bl(ext.lv_set_bg_color_va + st_off)
            a.movs(3, 0)
            a.movs(2, 72)
            a.movs(1, 2)
            a.mov_r(0, 5)
            a.bl(ext.lv_obj_align_va)
            a.movs(1, 2)
            a.mov_r(0, 5)
            a.bl(ext.lv_obj_add_flag_va)
            a.movs(3, 0)
            a.movs(2, 0)
            a.mov_sym_thumb(1, "touch_txbank_cb")
            a.mov_r(0, 5)
            a.bl(ext.lv_obj_add_event_cb_va)
            a.bl("refresh_tx16_labels")
            a.pop([4, 5], pc=True)

    # 7b) iT30 Pro 主控全 16 分组 (A..F, 0..9) 翻页引擎（RF send_prop 与同步放在尾部次块以避开主池 4KB 限制）
    if tx16_info is not None:
        tx_is_c = (ext.rx_grp_base == 0)
        tx_n_slots = 4 if tx_is_c else 3
        tx_slot0 = 0 if tx_is_c else 1
        tx_n_banks = 4 if tx_is_c else 6

        # (b) refresh_tx16_labels: 刷新顶栏分组页胶囊 + 刷新无线卡片左侧组标文字 (24px 全十六进制字库 + 重新居中对齐防偏歪)
        a.label("refresh_tx16_labels")
        a.push([4, 5, 6, 7], lr=True)        # 20 B
        a.sub_sp(12)                         # +12 B = 32 B (8B 对齐); [sp+0]=y_ofs, [sp+4]=card_pill
        a.ldr_lit(4, TX16_RAM_BASE)
        a.ldrb_i(5, 4, 0)                    # r5 = tx_bank
        a.ldr_i(4, 4, 4)                     # r4 = txbank_lbl_obj
        a.cmp_i(4, 0)
        a.bcc16("eq", "rt16_cards")
        if lv_is_valid_va:
            a.mov_r(0, 4)
            a.bl(lv_is_valid_va)
            a.cmp_i(0, 0)
            a.bcc16("eq", "rt16_cards")
        a.lsls_i(1, 5, 2)                    # bank * 4 ("A-D\0" 每项 4B)
        a.adr(2, "s_tx_banks")
        a.adds_r(1, 2, 1)
        a.mov_r(0, 4)
        a.bl(ext.lv_label_set_text_va)
        a.label("rt16_cards")
        a.ldr_lit(6, tx16_info["ui_struct_va"])
        a.movs(7, 0)                         # rel = 0..tx_n_slots-1
        a.label("rt16_lp")
        a.mov_r(0, 7)
        if tx_slot0:
            a.adds_i(0, tx_slot0)            # slot = rel + 1
        a.lsls_i(0, 0, 2)                    # slot * 4
        a.adds_r(0, 6, 0)
        a.ldr_i(1, 0, 0x14)                  # r1 = card left pill ([ui_struct + 0x14 + slot*4])
        a.str_sp(1, 4)
        a.ldr_i(4, 0, 0x34)                  # r4 = card group label lv_obj_t*
        a.cmp_i(4, 0)
        a.bcc16("eq", "rt16_next")
        if lv_is_valid_va:
            a.mov_r(0, 4)
            a.bl(lv_is_valid_va)
            a.cmp_i(0, 0)
            a.bcc16("eq", "rt16_next")
        # 设全十六进制 24px 字体 FONT_MENU24（与原版 25px M 同高，0..9/A..F 零豆腐块）
        card_font_va = ext.font_menu24_va or ext.font_grp20_va
        if card_font_va:
            a.movs(2, 0)
            a.ldr_lit(1, card_font_va)
            a.mov_r(0, 4)
            a.bl(ext.lv_set_text_font_va)
        # 计算组名索引 idx = (bank * tx_n_slots + rel) & 0x0F -> s_hex16[idx*2]
        if tx_is_c:
            a.lsls_i(1, 5, 2)
        else:
            a.lsls_i(1, 5, 1)
            a.adds_r(1, 1, 5)
        a.adds_r(1, 1, 7)
        a.and_i(1, 1, 0x0F)
        a.lsls_i(1, 1, 1)                    # idx * 2 ("A\0" 每项 2B)
        a.adr(2, "s_hex16")
        a.adds_r(1, 2, 1)
        a.mov_r(0, 4)
        a.bl(ext.lv_label_set_text_va)
        # 重新居中对齐至左侧卡片色块 lv_obj_align_to(card_lbl, card_pill, LV_ALIGN_CENTER=9, 0, -3)
        a.ldr_sp(0, 4)
        a.cmp_i(0, 0)
        a.bcc16("eq", "rt16_next")
        if lv_is_valid_va:
            a.bl(lv_is_valid_va)
            a.cmp_i(0, 0)
            a.bcc16("eq", "rt16_next")
        a.movs(0, 3)
        a.rsb_i(0, 0, 0)                     # y_ofs = -3
        a.str_sp(0, 0)
        a.movs(3, 0)                         # x_ofs = 0
        a.movs(2, 9)                         # LV_ALIGN_CENTER = 9
        a.ldr_sp(1, 4)                       # r1 = card_pill
        a.mov_r(0, 4)                        # r0 = card_lbl
        a.bl(ext.lv_obj_align_va + 0x1C)     # lv_obj_align_to
        a.label("rt16_next")
        a.adds_i(7, 1)
        a.cmp_i(7, tx_n_slots)
        a.bcc16("lo", "rt16_lp")
        a.add_sp(12)
        a.pop([4, 5, 6, 7], pc=True)

        # (c) touch_txbank_cb: 点击顶栏分组页胶囊 -> 保存当前页 -> 切换下一页 -> 载入新页 16 组状态 -> 先刷新卡片再写组标
        a.label("touch_txbank_cb")
        a.push([4, 5, 6, 7], lr=True)
        a.bl(ext.lv_event_get_code_va)
        a.cmp_i(0, 7)                        # LV_EVENT_CLICKED == 7（抗手指轻抖，稳定触发）
        a.bcc16("ne", "ttb_ret")
        a.ldr_lit(4, TX16_RAM_BASE)
        a.ldrb_i(0, 4, 1)                    # tx_inited
        a.cmp_i(0, 0)
        a.bcc16("ne", "ttb_save")
        # 首次切换：初始化 16 组默认态 mode=2(OFF), mpwr=0x46, enabled=0, fec=0
        a.movs(0, 1)
        a.strb_i(0, 4, 1)
        a.movs(1, 0)
        a.label("ttb_init_lp")
        a.mov_r(2, 4); a.adds_i(2, 0x10); a.movs(3, 2);    a.strb_idx(3, 2, 1)  # mode=OFF
        a.mov_r(2, 4); a.adds_i(2, 0x20); a.movs(3, 0x46); a.strb_idx(3, 2, 1)  # mpwr=1/128
        # ENABLE, FEC and VISITED are already zeroed at boot.
        a.adds_i(1, 1)
        a.cmp_i(1, 16)
        a.bcc16("lo", "ttb_init_lp")

        # 1) Save 当前页无线槽位到 TX16_RAM_*
        a.label("ttb_save")
        a.ldrb_i(5, 4, 0)                    # r5 = old bank
        a.movs(7, 0)                         # rel = 0..tx_n_slots-1
        a.label("ttb_sv_lp")
        if tx_is_c:
            a.lsls_i(6, 5, 2)
        else:
            a.lsls_i(6, 5, 1); a.adds_r(6, 6, 5)
        a.adds_r(6, 6, 7); a.and_i(6, 6, 0x0F)  # r6 = idx (0..15)
        a.mov_r(1, 7)
        if tx_slot0:
            a.adds_i(1, tx_slot0)            # r1 = slot
        for ram_addr, tbl_off in shoot_touch.page_slots(spec):
            a.ldr_lit(2, ram_addr)
            a.ldrb_idx(0, 2, 1)
            a.mov_r(3, 4); a.adds_i(3, tbl_off)
            a.strb_idx(0, 3, 6)
        a.movs(0, 1)
        a.ldr_lit(3, TX16_RAM_VISITED)
        a.strb_idx(0, 3, 6)
        a.adds_i(7, 1)
        a.cmp_i(7, tx_n_slots)
        a.bcc16("lo", "ttb_sv_lp")

        # 2) bank = (bank + 1) % tx_n_banks
        a.adds_i(5, 1)
        a.cmp_i(5, tx_n_banks)
        a.bcc16("lo", "ttb_bst")
        a.movs(5, 0)
        a.label("ttb_bst")
        a.strb_i(5, 4, 0)

        # 3) Load 新页无线槽位回原版 RAM
        a.movs(7, 0)
        a.label("ttb_ld_lp")
        if tx_is_c:
            a.lsls_i(6, 5, 2)
        else:
            a.lsls_i(6, 5, 1); a.adds_r(6, 6, 5)
        a.adds_r(6, 6, 7); a.and_i(6, 6, 0x0F)
        a.mov_r(1, 7)
        if tx_slot0:
            a.adds_i(1, tx_slot0)
        for ram_addr, tbl_off in shoot_touch.page_slots(spec):
            a.mov_r(3, 4); a.adds_i(3, tbl_off)
            a.ldrb_idx(0, 3, 6)
            a.ldr_lit(2, ram_addr)
            a.strb_idx(0, 2, 1)
        a.adds_i(7, 1)
        a.cmp_i(7, tx_n_slots)
        a.bcc16("lo", "ttb_ld_lp")

        # 4) 先刷新原版主屏卡片内容，再覆写 24px 十六进制组标与居中对齐（防止原版刷新还原 A/B/C 文字）
        a.bl(tx16_info["tx_refresh_va"])
        a.bl("refresh_tx16_labels")
        a.label("ttb_ret")
        a.pop([4, 5, 6, 7], pc=True)

    # 8) 数据表与字符串（零豆腐块、全字库验证）
    if use_segs and len(ext.ext_cave_segs) >= 6:
        a.switch_segment(ext.ext_cave_segs[5][0], ext.ext_cave_segs[5][0] + ext.ext_cave_segs[5][1])
    elif use_segs and len(ext.ext_cave_segs) >= 5:
        a.switch_segment(ext.ext_cave_segs[4][0], ext.ext_cave_segs[4][0] + ext.ext_cave_segs[4][1])
    elif use_segs and len(ext.ext_cave_segs) >= 4:
        a.switch_segment(ext.ext_cave_segs[3][0], ext.ext_cave_segs[3][0] + ext.ext_cave_segs[3][1])
    if u1024 or od11:
        a.hwords("low20_tbl", ext.low20_pulses)
        a.cstr("ts_1", "1")
        a.cstr("ts_1p1", "1.1")
        a.cstr("ts_sl", "/")
        a.cstr("ts_10p1", "10.1")
        a.cstr("ts_1024", "1024")
        a.cstr("ts_p0d", "+0.%d")
        a.cstr("ts_0d", "0.%d")
    if (u1024 or od11) or (ui or touch or ar):
        a.cstr("ts_emp", "")
    if ext.car_before_spacer_va or (ui or touch or ar):
        a.cstr("ts_key", "KEY")
    if ext.car_before_spacer_va:
        if add_shoot:
            a.cstr("ts_shoot", "SHT")
            a.cstr("s_shoot_one", "Shoot: ONE")
            a.cstr("s_shoot_all", "Shoot: ALL")
        a.cstr("ts_opt", "OPT")
        a.cstr("s_key_cn0", "KEY模式: 关")
        a.cstr("s_key_cn1", "KEY模式: 开")
        a.cstr("s_key_cn2", "KEY模式: 抗重放")
        a.cstr("s_key_en0", "KEY: OFF")
        a.cstr("s_key_en1", "KEY: ON")
        a.cstr("s_key_en2", "KEY: AR-ON")
        a.cstr("s_opt_cn0", "隐藏光控: 关")
        a.cstr("s_opt_cn1", "隐藏光控: 开")
        a.cstr("s_opt_en0", "Hide Opt: OFF")
        a.cstr("s_opt_en1", "Hide Opt: ON")
    if ui or touch or ar:
        a.cstr("ts_std", "STD")
        a.cstr("ts_ar", "AR")
        a.cstr("ts_atk", "ATK")
    if touch:
        a.cstr("ts_ttl", "TTL")
        a.cstr("ts_m", "M")
        a.cstr("ts_mul", "MULTI")
    if tx16_info is not None:
        a.label("s_tx_banks")
        bank_strs = (
            (b"A-D\x00", b"E-1\x00", b"2-5\x00", b"6-9\x00")
            if ext.rx_grp_base == 0
            else (b"A-C\x00", b"D-F\x00", b"0-2\x00", b"3-5\x00", b"6-8\x00", b"9-B\x00")
        )
        for bs in bank_strs:
            a.raw(bs)
        a.label("s_hex16")
        for ch in "ABCDEF0123456789":
            a.raw(ch.encode("ascii") + b"\x00")

    # 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 统一接收钩子（复用主 0xFF 洞，零触碰热靴区）
    it_nttl = None if ext.skip_nttl else IT_NTTL_SPECS.get(spec.device_id)

    def emit_it_receiver(a):
        a.align(2)
        a.label("cave_nttl_rx")
        a.cmp_i(1, nttl_rx.KEY_MIN)
        a.bcc16("lo", "nttl_stock")
        a.cmp_i(1, nttl_rx.KEY_MAX)
        a.bcc16("hi", "nttl_stock")
        a.ldr_lit(3, EXT_RAM_NTTL)
        a.cmp_i(1, nttl_rx.KEY_HDR)
        a.bcc16("ne", "nttl_chk_e1")
        a.strb_i(2, 3, nttl_rx.NTTL_OFF_HDR)
        a.b(it_nttl["done"])
        a.label("nttl_chk_e1")
        a.cmp_i(1, nttl_rx.KEY_WIRE)
        a.bcc16("ne", "nttl_chk_e5")
        a.strb_i(2, 3, nttl_rx.NTTL_OFF_WIRE)
        a.b(it_nttl["done"])
        a.label("nttl_chk_e5")
        a.cmp_i(1, nttl_rx.KEY_EFF)
        a.bcc16("ne", "nttl_done")
        a.cmp_i(0, nttl_rx.GRP_ALL)
        a.bcc16("ne", "nttl_e5_pwr")
        a.strb_i(2, 3, nttl_rx.NTTL_OFF_MASK)
        a.b(it_nttl["done"])
        a.label("nttl_e5_pwr")
        a.strb_i(2, 3, nttl_rx.NTTL_OFF_EFF)
        # The optional Gr menu already owns the profile lifetime in
        # gr_rx_policy. Other builds use the padding before the Shoot tile.
        cache = IT_TTL_CACHE
        if add_shoot:
            nttl_rx.emit_borrow(a, cache, it_nttl["brand"], a.bcc16, a.movs)
        else:
            a.ldr_lit(0, it_nttl["brand"])
            a.movs(1, nttl_rx.STOCK_BRAND_8EV)
            a.strb_i(1, 0, 0)
        a.b(it_nttl["b9"])
        a.label("nttl_done")
        a.b(it_nttl["done"])
        a.label("nttl_stock")
        if add_shoot:
            nttl_rx.emit_release(a, cache, it_nttl["brand"], a.bcc16, a.movs)
        a.raw(bytes.fromhex("a1f1b000"))  # sub.w r0, r1, #0xb0
        a.b(it_nttl["sub"] + 4)

    # The extra profile handling must use the tail's own literal pool.
    # Otherwise a full-featured S build exceeds the first LDR.W's 4 KiB range.
    if it_nttl is not None and not add_shoot:
        emit_it_receiver(a)
    if use_segs:
        seg_blobs, syms = a.build_segments()
        ext_blob = b""
    else:
        ext_blob, syms = a.build()
        seg_blobs = []
    if lv_is_valid_va:
        syms["lv_is_valid_va"] = lv_is_valid_va
    if tx16_info is not None:
        for tk, tv in tx16_info.items():
            syms["tx16_" + tk] = tv
    if tx_extra is not None:
        if tx_extra.get("tx2_hook_va"):
            syms["tx2_hook_va"] = tx_extra["tx2_hook_va"]
        if tx_extra.get("tx1_entry_va"):
            syms["tx1_entry_va"] = tx_extra["tx1_entry_va"]

    # 尾部次级汇编块（独立字面量池，彻底规避主洞穴 LDR.W 4KB 偏移限制）：
    #   1) 全路径 rsb #0x50 查表防下溢安全钳位（彻底消除 1/1024 机顶 IGBT 爆大功率与 Multi/HSS 越界）
    #   2) iT30Pro 下拉抽屉尾置顶顶栏胶囊（解除点击遮挡）
    #   3) iT30Pro TX16 RF send_prop 0x50/0xB1/2 全体同步保活 16 组与试闪补发
    if add_shoot or rsb50_clamp_sites or drw_info is not None or tx16_info is not None:
        t2_pad = ((len(ext_blob) + 3) & ~3) - len(ext_blob)
        t2_va = ext.ext_cave_va + len(ext_blob) + t2_pad
        a2 = _ThumbAsm(t2_va, ext.ext_cave_va + ext.ext_cave_size)
        for ridx, (rva, rreg) in enumerate(rsb50_clamp_sites):
            a2.label("rsb50_clamp_%d" % ridx)
            a2.cmp_i(rreg, 0x50)
            a2.bcc16("ls", "rsb50_ok_%d" % ridx)
            a2.movs(rreg, 0x50)
            a2.label("rsb50_ok_%d" % ridx)
            a2.raw(bytes.fromhex("c0f15000" if rreg == 0 else "c1f15001"))
            a2.b(rva + 4)

        if drw_info is not None:
            a2.label("cave_drw_tail")
            a2.push([4], lr=True)
            a2.bl(ext.lv_obj_add_event_cb_va)
            for ptr_idx, ptr_va in enumerate((EXT_RAM_TKEY_LBL, EXT_RAM_TMODE_LBL, TX16_RAM_LBL)):
                a2.ldr_lit(4, ptr_va)
                a2.ldr_i(4, 4, 0)
                a2.cmp_i(4, 0)
                a2.bcc16("eq", "drw_nx_%d" % ptr_idx)
                if lv_is_valid_va:
                    a2.mov_r(0, 4)
                    a2.bl(lv_is_valid_va)
                    a2.cmp_i(0, 0)
                    a2.bcc16("eq", "drw_nx_%d" % ptr_idx)
                a2.mov_r(0, 4)
                a2.ldr_lit(1, 0xFFFFFFFF)
                a2.bl(drw_info["lv_obj_move_to_index_va"])
                a2.label("drw_nx_%d" % ptr_idx)
            a2.pop([4], pc=True)

        if tx16_info is not None:
            tx_is_c = (ext.rx_grp_base == 0)

            shoot_touch.emit_pages(a2, spec, TX16_RAM_BASE, EXT_RAM_SHOOT)

            a2.label("cave_tx16_send_prop")
            a2.cmp_i(0, 0x50)
            a2.bcc16("ne", "txsp_not50")
            a2.cmp_i(1, 0xB1)
            a2.bcc16("ne", "txsp_store")
            a2.cmp_i(2, 2)
            a2.bcc16("ne", "txsp_store")
            a2.push([4], lr=True)
            a2.ldr_lit(4, TX16_RAM_BASE)
            a2.ldrb_i(4, 4, 1)
            a2.cmp_i(4, 0)
            a2.bcc16("ne", "txsp_alloff_go")
            a2.pop([4], lr=True)
            a2.b16("txsp_store")
            a2.label("txsp_alloff_go")
            a2.strb_i(0, 3, 1)
            a2.strb_i(1, 3, 2)
            a2.strb_i(2, 3, 3)
            a2.bl(tx16_info["send_prop_tx4_va"])
            a2.movs(0, 0xC8)
            a2.bl(spec.delay_us)
            a2.bl("tx16_sync_offpage")
            a2.pop([4], pc=True)

            a2.label("txsp_not50")
            a2.cmp_i(0, 0x80)
            a2.bcc16("lo", "txsp_slot")
            a2.and_i(0, 0, 0x0F)
            a2.b16("txsp_store")
            a2.label("txsp_slot")
            if not tx_is_c:
                a2.cmp_i(0, 0)
                a2.bcc16("ne", "txsp_map")
                a2.movs(0, 9)
                a2.b16("txsp_store")
                a2.label("txsp_map")
                a2.subs_i(0, 1)
            a2.push([4, 5], lr=False)
            a2.ldr_lit(4, TX16_RAM_BANK)
            a2.ldrb_i(4, 4, 0)
            if tx_is_c:
                a2.lsls_i(4, 4, 2)
            else:
                a2.lsls_i(5, 4, 1)
                a2.adds_r(4, 4, 5)
            a2.adds_r(0, 0, 4)
            a2.adds_i(0, 10)
            a2.and_i(0, 0, 0x0F)
            a2.pop([4, 5], pc=False)
            a2.label("txsp_store")
            a2.strb_i(0, 3, 1)
            a2.b(tx16_info["send_prop_ret_va"])

            if tx16_info.get("fire_b2_bl_va"):
                a2.label("cave_tx16_fire_sync")
                a2.push([0, 1, 2], lr=True)
                a2.bl("tx16_sync_offpage")
                a2.pop([0, 1, 2], lr=True)
                a2.b(tx16_info["send_prop_fn_va"])

        if add_shoot:
            if it_nttl is not None:
                emit_it_receiver(a2)
            shoot_touch.emit(a2, spec, EXT_RAM_SHOOT, tx16_info is not None)
        t2_blob, t2_syms = a2.build()
        if add_shoot:
            patches.extend(shoot_touch.patches(spec.device_id, t2_syms, BASE, t32_bl))
        ext_blob = ext_blob + (b"\xff" * t2_pad) + t2_blob
        syms.update(t2_syms)

    # The iT32 table needs 512 bytes, versus 448 for iT30 Pro. Check
    # the serialized length before writing either the auxiliary slot or tail.
    if ext.car_before_spacer_va and ext.font_menu24_va:
        tail = ext.ext_cave_va + len(ext_blob)
        fb_va = ext.aux_cave_va or ((tail + 3) & ~3)
        fb_blob = _build_lvgl_fallback_font_28(fb_va, ext)
        if ext.aux_cave_va:
            available = ext.aux_cave_size
        else:
            available = 0 if use_segs else ext.ext_cave_va + ext.ext_cave_size - fb_va
        if len(fb_blob) > available:
            raise ValueError(f"{spec.device_id} MENU24 needs {len(fb_blob)} B, {available} B available")
        if ext.aux_cave_va:
            patches.append((
                _off(fb_va), b"\xff" * len(fb_blob), fb_blob,
                f"MENU24 中文回退字库 0x{fb_va:08X} ({len(fb_blob)} B)",
            ))
        else:
            ext_blob += b"\xff" * (fb_va - tail) + fb_blob
        syms["it_fb_font"] = fb_va
        patches.append((
            _off(ext.font_menu24_va + 0x14),
            struct.pack("<I", 0),
            struct.pack("<I", fb_va),
            "MENU24->fallback 挂接 28 B 中文回退字库 0x%08X（零豆腐块）" % fb_va,
        ))

    # Sony MI 热靴防越界钳位与回波保护（追加于 ext_blob 尾部，4B 对齐，零影响主洞穴字面量池）
    if ext.sony_guard is not None:
        sg_pad = ((len(ext_blob) + 3) & ~3) - len(ext_blob)
        sg_va = ext.ext_cave_va + len(ext_blob) + sg_pad
        sg_blob, sg_syms, sg_patches = _build_it_sony_guard(
            sg_va, ext.ext_cave_va + ext.ext_cave_size, spec, ext, ext.sony_guard
        )
        ext_blob = ext_blob + (b"\xff" * sg_pad) + sg_blob
        syms.update(sg_syms)
        patches.extend(sg_patches)

    # 写出主扩展代码洞
    if use_segs:
        for s_idx, (s_va, s_blob) in enumerate(seg_blobs):
            patches.append((
                _off(s_va), b"\xff" * len(s_blob), s_blob,
                "空闲 0xFF 代码洞 #%d (0x%08X) 写入全功能增强机器码 %d B" % (s_idx, s_va, len(s_blob)),
            ))
    else:
        patches.append((
            _off(ext.ext_cave_va), b"\xff" * len(ext_blob), ext_blob,
            "空闲 0xFF 代码洞 0x%08X 写入全功能增强机器码 %d B" % (ext.ext_cave_va, len(ext_blob)),
        ))
    if it_nttl is not None:
        patches.append((
            _off(it_nttl["sub"]), bytes.fromhex("a1f1b000"),
            t32_bw(it_nttl["sub"], syms["cave_nttl_rx"]),
            "多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 统一接收钩子 @ 0x%08X" % it_nttl["sub"],
        ))
    # Reset_Handler 启动清零 (96 B)
    patches.append((
        _off(ext.reset_main_lit_va),
        struct.pack("<I", 0x0800C189),
        struct.pack("<I", syms["boot_init"] | 1),
        "Reset_Handler 启动清零扩展 RAM 0x%08X..0x%08X (96 B) 后跳回 __main" % (EXT_RAM_BASE, EXT_RAM_BASE + EXT_RAM_SIZE - 1),
    ))

    # 版本号品牌化 V9.1.2（保留 G3 内嵌文件名不变）
    if ext.ver_en_va:
        patches.append((
            _off(ext.ver_en_va), b"Version: V%d.%d%d", b"Version: V9.1.2\x00\x00",
            "英文固件版本号显示改为 V9.1.2",
        ))
    if ext.ver_cn_va:
        patches.append((
            _off(ext.ver_cn_va),
            "固件版本: V%d.%d%d".encode("utf-8"),
            "固件版本: V9.1.2\x00\x00".encode("utf-8"),
            "中文固件版本号显示改为 V9.1.2",
        ))

    # 1/1024 + 1.1/1 全路径补丁点（含 MTX/RX/Sanitizer/EEPROM/TCM/RF 0xA9 TX+RX）
    if u1024 or od11:
        patches.append((
            _off(ext.step_m_va), ext.step_m_orig4, t32_bw(ext.step_m_va, syms["cave_step_m"]),
            "step_M_power 入口跳至增强步进核（1/1024 与严格 1/2+0.9 <-> 1/1 <-> 1.1/1）",
        ))
        for idx, (lva, lorig4, _rb, _rt, _ri) in enumerate(ext.mp_sites):
            patches.append((
                _off(lva), lorig4, t32_bw(lva, syms["mp_wrap_%d" % idx]),
                "M 档脉冲查表 #%d (0x%08X, 叶安全 B.W) 挂钩安全低脉宽表与 1.1/1 (1.6x)" % (idx + 1, lva),
            ))
        for ridx, (rva, rreg) in enumerate(rsb50_clamp_sites):
            orig4 = bytes.fromhex("c0f15000" if rreg == 0 else "c1f15001")
            patches.append((
                _off(rva), orig4, t32_bw(rva, syms["rsb50_clamp_%d" % ridx]),
                "全路径 rsb #0x50 查表防下溢安全钳位 #%d (0x%08X, r%d>0x50->0)" % (ridx + 1, rva, rreg),
            ))
        if od11:
            patches.append((
                _off(ext.vcap_clamp_va), ext.vcap_clamp_orig14,
                t32_bw(ext.vcap_clamp_va, syms["cave_vcap_clamp"]) + _nop_pad(10),
                "Vcap 脉宽钳位 0x%08X (叶安全 B.W): OD11=1 放宽至 9000 us，正常保持 5500 us" % ext.vcap_clamp_va,
            ))
        if u1024:
            for cva in ext.cl46_sites:
                patches.append((
                    _off(cva), bytes.fromhex("462884bf4620"), bytes.fromhex("642884bf6420"),
                    "M 档步进调用方钳位 0x46 -> 0x64 @ 0x%08X" % cva,
                ))
            for lva, lorig, lnew in ext.cl46_loop_sites:
                patches.append((
                    _off(lva), bytes.fromhex(lorig), bytes.fromhex(lnew),
                    "周期功率钳位循环 0x46(1/128) -> 0x64(1/1024) @ 0x%08X" % lva,
                ))
        if od11:
            for ova, oorig, onew in ext.od11_loop_sites:
                patches.append((
                    _off(ova), bytes.fromhex(oorig), bytes.fromhex(onew),
                    "周期功率钳位循环豁免 0xFE(1.1/1) 与 0xFF(OFF) @ 0x%08X" % ova,
                ))
        if u1024:
            patches.append((
                _off(ext.slider_sync_46_va), bytes.fromhex("4ff04608"), bytes.fromhex("4ff06408"),
                "滑块同步上限 0x46 -> 0x64 @ 0x%08X" % ext.slider_sync_46_va,
            ))
            if (is_it30pro or spec.device_id == "it32_wz") and orig_payload is not None:
                for t_off, t_orig, t_new, t_desc in _find_it30_touch_slider_1024_patches(
                    orig_payload, ext.slider_sync_46_va, ext.cl46_sites
                ):
                    if t_off != _off(ext.slider_sync_46_va):
                        patches.append((t_off, t_orig, t_new, t_desc))
            if ext.mtx_cl46_va:
                patches.append((
                    _off(ext.mtx_cl46_va), bytes.fromhex("462804d9ff281cbf4620"),
                    bytes.fromhex("642804d9ff281cbf6420"),
                    "fmt_MTX 入口功率钳位 0x46 -> 0x64 (1/1024)",
                ))
            if ext.rx_cl46_va:
                o_rx = orig_at(ext.rx_cl46_va, 10)
                assert o_rx[0] == 0x46 and o_rx[8] == 0x46
                n_rx = bytearray(o_rx)
                n_rx[0] = 0x64
                n_rx[8] = 0x64
                patches.append((
                    _off(ext.rx_cl46_va), o_rx, bytes(n_rx),
                    "fmt_RX 入口功率钳位 0x46 -> 0x64 (1/1024)",
                ))
            for sva in ext.san_46_vas:
                patches.append((
                    _off(sva), b"\x46\x29", b"\x64\x29",
                    "M_pwr 校验上限 0x46 -> 0x64 @ 0x%08X" % sva,
                ))
            if ext.san_mov46_va:
                patches.append((
                    _off(ext.san_mov46_va), b"\x46\x26", b"\x64\x26",
                    "M_pwr 校验回落值 0x46 -> 0x64 @ 0x%08X" % ext.san_mov46_va,
                ))
            for eva in ext.eep_san_46_vas:
                patches.append((
                    _off(eva), bytes.fromhex("4623075d462f"), bytes.fromhex("6423075d642f"),
                    "EEPROM 读取 M_pwr 上限 0x46 -> 0x64 @ 0x%08X" % eva,
                ))
            for etva in ext.eep_tail_46_vas:
                o2 = orig_at(etva, 2)
                assert o2[0] == 0x46
                patches.append((
                    _off(etva), o2, bytes([0x64, o2[1]]),
                    "EEPROM 读取当前功率上限 0x46 -> 0x64 @ 0x%08X" % etva,
                ))
            for tva in ext.tcm_46_vas:
                patches.append((
                    _off(tva), bytes.fromhex("462828bf4620"), bytes.fromhex("642828bf6420"),
                    "TCM 转换下限 0x46 -> 0x64 @ 0x%08X" % tva,
                ))
        patches.append((
            _off(ext.mtx_hook_va), ext.mtx_orig6,
            t32_bw(ext.mtx_hook_va, syms["cave_fmt_mtx"]) + _nop_pad(2),
            "fmt_MTX 功率显示挂钩（1/1024 FONT_33 动态缩字 + 1.1/1 零豆腐块）",
        ))
        patches.append((
            _off(ext.rx_hook_va), ext.rx_orig6,
            t32_bw(ext.rx_hook_va, syms["cave_fmt_rx"]) + _nop_pad(2),
            "fmt_RX 功率显示挂钩（1/1024 FONT_33 动态缩字 + 1.1/1 零豆腐块）",
        ))
        if ext.a9_rx_entry_va:
            patches.append((
                _off(ext.a9_rx_entry_va + 8), bytes.fromhex("0a541b78"),
                t32_bw(ext.a9_rx_entry_va + 8, syms["cave_a9_rx"]),
                "RF 0xA9 RX 接收 0xFE (1.1/1) 与正常档清 OD11",
            ))
            if u1024:
                patches.append((
                    _off(ext.a9_rx_entry_va + 0x22), b"\x46\x2a", b"\x64\x2a",
                    "RF 0xA9 RX 非 HSS 功率上限 0x46 -> 0x64",
                ))
                patches.append((
                    _off(ext.a9_rx_entry_va + 0x2A), b"\x46\x22", b"\x64\x22",
                    "RF 0xA9 RX 非 HSS 功率钳位 0x46 -> 0x64",
                ))
                patches.append((
                    _off(ext.a9_rx_entry_va + 0x34), b"\x46\x2a", b"\x64\x2a",
                    "RF 0xA9 RX 次路径功率上限 0x46 -> 0x64",
                ))
                patches.append((
                    _off(ext.a9_rx_entry_va + 0x40), b"\x46\x22", b"\x64\x22",
                    "RF 0xA9 RX 次路径功率钳位 0x46 -> 0x64",
                ))
        if od11 and ext.send_a9_vas:
            for sidx, sva in enumerate(ext.send_a9_vas):
                patches.append((
                    _off(sva + 0x0C), bytes.fromhex("4ff0a90c"),
                    t32_bw(sva + 0x0C, syms["cave_send_a9_%d" % sidx]),
                    "Master TX send_a9 #%d 发射 1.1/1 编码 0xFE（叶安全 B.W）" % (sidx + 1),
                ))

    # 16 分组补丁点
    if ext.grp_upd_chk_va:
        patches.append((
            _off(ext.grp_upd_chk_va), bytes.fromhex("a4f10a000528"),
            t32_bl(ext.grp_upd_chk_va, syms["cave_grp_load_wire"]) + b"\x10\x2c",
            "RX 分组徽标刷新解锁 16 组 (0..9, A..F; wire 0x00..0x0F)",
        ))
        patches.append((
            _off(ext.grp_crt_chk_va), bytes.fromhex("a4f10a000528"),
            t32_bl(ext.grp_crt_chk_va, syms["cave_grp_load_wire"]) + b"\x10\x2c",
            "RX 分组徽标创建解锁 16 组 (0..9, A..F; wire 0x00..0x0F)",
        ))
        patches.append((
            _off(ext.grp_font_lit_va),
            struct.pack("<I", ext.grp_font_orig_va),
            struct.pack("<I", ext.font_grp20_va),
            "RX 分组徽标字体改为全十六进制 FONT_GRP20 (0..9, A..F 零豆腐块)",
        ))
        patches.append((
            _off(ext.grp_dial_dec_va), orig_at(ext.grp_dial_dec_va, 4),
            t32_bw(ext.grp_dial_dec_va, syms["cave_grp_dial_dec"]),
            "RX 分组拨轮逆时针循环 16 组 (A..F, 0..9)",
        ))
        patches.append((
            _off(ext.grp_dial_inc_va), orig_at(ext.grp_dial_inc_va, 4),
            t32_bw(ext.grp_dial_inc_va, syms["cave_grp_dial_inc"]),
            "RX 分组拨轮顺时针循环 16 组 (A..F, 0..9)",
        ))
        # 原位修复 mode_apply & eeprom_load 保留 settings[0x16] 16 分组值不覆盖
        if ext.mode_apply_wire_va:
            if not is_it32:
                # 12 B: [0..1] ldr r0,=rx_grp; [2..3] ldr r1,=wire; [4..5] ldrb; [6..7] adds #9/#10; [8..9] strb r0,[r1]; [10..11] strb r0,[r5,#0x16]
                ma_orig = orig_at(ext.mode_apply_wire_va, 12)
                ma_new = (
                    bytes.fromhex("a87d")          # ldrb r0, [r5, #0x16]
                    + ma_orig[2:4]                 # 保留 ldr r1, [pc, #..] (=wire_ram)
                    + bytes.fromhex("0f2888bf0a200870")  # cmp r0,#15; it hi; movhi r0,#10; strb r0,[r1]
                )
                assert len(ma_new) == 12
                patches.append((
                    _off(ext.mode_apply_wire_va), ma_orig, ma_new,
                    "mode_apply 从 settings[0x16] 恢复 16 分组 wire 字节",
                ))
            else:
                # iT32 18 B: [0..9] rx_grp-brand_off; [10..11] ldr r1,=wire; [12..17] adds #10; strb; strb
                ma_orig = orig_at(ext.mode_apply_wire_va, 18)
                ma_new = (
                    bytes.fromhex("a87d0f2888bf0a2000bf")  # ldrb r0,[r5,#0x16]; cmp #15; it hi; movhi #10; nop
                    + ma_orig[10:12]                       # 保留 ldr r1, [pc, #..] (=wire_ram)
                    + bytes.fromhex("087000bf00bf")        # strb r0, [r1]; nop; nop
                )
                assert len(ma_new) == 18
                patches.append((
                    _off(ext.mode_apply_wire_va), ma_orig, ma_new,
                    "iT32 mode_apply 从 settings[0x16] 恢复 16 分组 wire 字节",
                ))
        if ext.eep_load_wire_va:
            # 10 B: [0..1] ldr r2/r3,=wire; [2..3] adds r1/r0,#9/#10; [4..5] strb r1/r0,[r2/r3]; [6..9] strb.w r1/r0,[sl,#0x16]
            el_orig = ext.eep_load_wire_orig10
            val_reg = el_orig[3] & 7        # r0 (0x30) or r1 (0x31)
            ptr_reg = (el_orig[4] >> 3) & 7 # r2 or r3
            # 保留 [0..1] ldr ptr_reg, =wire; 接着 ldrb.w val_reg, [sl, #0x16]; strb val_reg, [ptr_reg]; nop
            el_new = (
                el_orig[0:2]
                + struct.pack("<HH", 0xF89A, (val_reg << 12) | 0x16)
                + struct.pack("<H", 0x7000 | (ptr_reg << 3) | val_reg)
                + b"\x00\xbf"
            )
            assert len(el_new) == 10
            patches.append((
                _off(ext.eep_load_wire_va), el_orig, el_new,
                "eeprom_load 从持久化 settings[0x16] 恢复 16 分组 wire 字节",
            ))

    # EEPROM + 恢复出厂补丁点（全部叶安全 B.W）
    if ext.eep_pack_tail_va:
        patches.append((
            _off(ext.eep_pack_tail_va), ext.eep_pack_tail_orig6,
            t32_bw(ext.eep_pack_tail_va, syms["cave_eep_pack_tail"]) + _nop_pad(2),
            "eeprom_pack 尾部打包持久化 KEY_MODE 与 隐藏光控（叶安全 B.W，零占 Trigger Dist）",
        ))
        patches.append((
            _off(ext.eep_unpack_va), ext.eep_unpack_orig4,
            t32_bw(ext.eep_unpack_va, syms["cave_eep_unpack"]),
            "eeprom_unpack 恢复持久化 KEY_MODE 与 隐藏光控（叶安全 B.W，保留原版低 4 位）",
        ))
        patches.append((
            _off(ext.eep_load_pop_va), ext.eep_load_pop_orig4,
            t32_bw(ext.eep_load_pop_va, syms["cave_eep_load_pop"]),
            "eeprom_load 出口根据 隐藏光控 开关同步光控 S1/S2 状态",
        ))
        patches.append((
            _off(ext.fac_rst_pop_va), ext.fac_rst_pop_orig4,
            t32_bw(ext.fac_rst_pop_va, syms["cave_fac_rst_pop"]),
            "factory_reset 恢复出厂清零 KEY_MODE / 隐藏光控 / OD11 / ATK",
        ))

    # Settings 轮播扩展补丁点
    if ext.car_before_spacer_va:
        names = "KEY / OPT / SHT" if add_shoot else "KEY / OPT"
        last_offset = len(tiles) - 1
        patches.append((
            _off(ext.car_before_spacer_va), bytes.fromhex("40214a20"),
            t32_bl(ext.car_before_spacer_va, syms["cave_car_add_tiles"]),
            f"Settings 轮播新增 {names} (N -> N+{len(tiles)})",
        ))
        patches.append((
            _off(ext.car_hook_after_create_va), t32_bl(ext.car_hook_after_create_va, ext.car_title_fn_va),
            t32_bl(ext.car_hook_after_create_va, syms["cave_car_after_layout"]),
            "Settings 轮播扩展布局定位磁贴和 Spacer 并应用隐藏光控",
        ))
        patches.append((
            _off(ext.car_scroll_restore_va), orig_at(ext.car_scroll_restore_va, 10),
            t32_bl(ext.car_scroll_restore_va, syms["cave_car_get_cur_tile"]) + bytes.fromhex("0021") + _nop_pad(4),
            "Settings 轮播滚动恢复支持全部新磁贴",
        ))
        if is_it32 and ext.car_focus_restore_va:
            patches.append((
                _off(ext.car_focus_restore_va), orig_at(ext.car_focus_restore_va, 8),
                t32_bl(ext.car_focus_restore_va, syms["cave_car_get_cur_tile"]) + _nop_pad(4),
                "iT32 Settings 轮播焦点恢复支持全部新磁贴",
            ))
            patches.append((
                _off(ext.car_restore_clamp_va), b"\x40\x1e", bytes([last_offset << 6, 0x1C]),
                f"iT32 Settings 轮播恢复上限 car_cnt-1 -> car_cnt+{last_offset}",
            ))
            patches.append((
                _off(ext.car_snap_clamp_va), b"\x40\x1e", bytes([last_offset << 6, 0x1C]),
                f"iT32 Settings 轮播滚动对齐上限 car_cnt-1 -> car_cnt+{last_offset}",
            ))
            patches.append((
                _off(ext.car_click_miss_va), bytes.fromhex("bde8f087"),
                t32_bw(ext.car_click_miss_va, syms["cave_car_click_miss"]),
                "iT32 Settings 轮播点击识别所有新增磁贴",
            ))
        else:
            nm1 = ext.car_n_items - 1
            np1 = ext.car_n_items + last_offset
            patches.append((
                _off(ext.car_snap_clamp_va),
                bytes([nm1, 0x2C, 0x84, 0xBF, nm1, 0x20]),
                bytes([np1, 0x2C, 0x84, 0xBF, np1, 0x20]),
                "Settings 轮播滚动对齐上限 %d -> %d" % (nm1, np1),
            ))
            patches.append((
                _off(ext.car_click_miss_va),
                bytes([0x0C, 0xBF, nm1, 0x20, 0xBD, 0xE8, 0xF0, 0x81]),
                t32_bw(ext.car_click_miss_va, syms["cave_car_click_miss"]) + _nop_pad(4),
                "Settings 轮播点击识别所有新增磁贴",
            ))
        patches.append((
            _off(ext.car_click_same_va), orig_at(ext.car_click_same_va, 4),
            t32_bw(ext.car_click_same_va, syms["cave_car_click_same"]),
            "Settings 居中点击切换扩展设置",
        ))
        patches.append((
            _off(ext.car_title_fn_va), orig_at(ext.car_title_fn_va, 4),
            t32_bw(ext.car_title_fn_va, syms["cave_car_title"]),
            "Settings 扩展标题渲染",
        ))

    # 抗重放 CC2500 (TX + RX) 补丁点
    if ar:
        patches.append((
            _off(spec.write_reg), bytes.fromhex("73b50446"),
            t32_bw(spec.write_reg, syms["cave_ar_wr"]),
            "CC2500 write_reg 拦截（抗重放自动切 PKTLEN=12 与 PKTCTRL0|=0x40 白化）",
        ))
        sc_hook_va = ext.set_ch_va + 0x0E
        sc_orig30 = orig_at(sc_hook_va, 30)
        sc_new30 = t32_bl(sc_hook_va, syms["cave_ar_setch"]) + t16_b(sc_hook_va + 4, sc_hook_va + 30) + _nop_pad(24)
        patches.append((
            _off(sc_hook_va), sc_orig30, sc_new30,
            "CC2500 set_channel 注入 24 位密钥频偏（抗重放专属）",
        ))
        patches.append((
            _off(ext.rx_1a_va), bytes.fromhex("38781a28"),
            t32_bl(ext.rx_1a_va, syms["cave_ar_1a"]),
            "CC2500 RX 0x1A 盲闪旁路拦截（抗重放开启时彻底禁用）",
        ))
        rx_b_va = ext.rx_read_va + 10
        rx_orig24 = orig_at(rx_b_va, 24)
        rx_new24 = t32_bl(rx_b_va, syms["cave_ar_rx_burst"]) + t16_b(rx_b_va + 4, rx_b_va + 24) + _nop_pad(18)
        patches.append((
            _off(rx_b_va), rx_orig24, rx_new24,
            "CC2500 RX 升级 12 B SPECK-64/128 解密 + MAC + W=4096 + KeeLoq + ATK",
        ))
        patches.append((
            _off(ext.tx4_ldbuf_va + 2), bytes.fromhex("04267f24"),
            t32_bl(ext.tx4_ldbuf_va + 2, syms["cave_tx4_prep"]),
            "CC2500 TX_4B 升级 12 B SPECK-64/128 滚动码加密封装 (TX_ID=%d)" % tx_id,
        ))
        patches.append((
            _off(ext.tx4_dly_va), bytes.fromhex("4ff41670"), bytes.fromhex("40f2b040"),
            "CC2500 TX_4B 发射等待延时 600us -> 1200us（确保 8B 前导 + 12B 安全帧完整发出）",
        ))
        if ext.tx4_v2_ldbuf_va:
            patches.append((
                _off(ext.tx4_v2_ldbuf_va + 2), bytes.fromhex("04257f24"),
                t32_bl(ext.tx4_v2_ldbuf_va + 2, syms["cave_tx4_v2_prep"]),
                "iT32 CC2500 TX_4B_v2 升级 12 B SPECK-64/128 滚动码加密封装 (TX_ID=%d)" % tx_id,
            ))
            patches.append((
                _off(ext.tx4_v2_dly_va), bytes.fromhex("4ff40270"), bytes.fromhex("40f2b040"),
                "iT32 CC2500 TX_4B_v2 发射等待延时 520us -> 1200us（确保 8B 前导 + 12B 安全帧完整发出）",
            ))
        if tx_extra and tx_extra.get("tx2_hook_va"):
            tx2_va = tx_extra["tx2_hook_va"]
            patches.append((
                _off(tx2_va), bytes.fromhex("02267f24"),
                t32_bl(tx2_va, syms["cave_tx2_prep"]),
                "CC2500 TX_2B (0xD5 xx 引闪触发) 升级 12 B SPECK-64/128 滚动码加密封装 (TX_ID=%d)" % tx_id,
            ))
            for d_va, d_orig in tx_extra.get("tx2_dly_sites", []):
                patches.append((
                    _off(d_va), d_orig, bytes.fromhex("40f2b040"),
                    "CC2500 TX_2B 发射等待延时扩至 1200us @0x%08X（确保 8B 前导 + 12B 触发帧完整发出）" % d_va,
                ))
        if tx_extra and tx_extra.get("tx1_entry_va"):
            tx1_va = tx_extra["tx1_entry_va"]
            patches.append((
                _off(tx1_va), bytes.fromhex("70b50121"),
                t32_bw(tx1_va, syms["cave_tx1_guard"]),
                "CC2500 TX_1B_D5 半按预装门控：抗重放模式跳过 1B 盲闪预装，自动走 TX_2B 12B SPECK 触发",
            ))

    # 主屏状态栏徽标（TX 主控屏 sbar_callers[1] 独占 cave_sbar_wrap_tx，本地/RX 屏走 cave_sbar_wrap 杜绝切屏 UAF）
    if ui or touch or ar:
        for idx, scva in enumerate(ext.sbar_callers):
            is_tx_caller = (tx16_info is not None and "cave_sbar_wrap_tx" in syms and idx == 1)
            tgt_sym = "cave_sbar_wrap_tx" if is_tx_caller else "cave_sbar_wrap"
            patches.append((
                _off(scva),
                t32_bl(scva, ext.sbar_va),
                t32_bl(scva, syms[tgt_sym]),
                "主屏 Status_bar 调用点 0x%08X 挂钩独立 KEY/AR/ATK 徽标%s"
                % (scva, "与 TX16 分组圆角胶囊" if is_tx_caller else ("与触屏快捷切换" if touch else "")),
            ))
        if drw_info is not None and "cave_drw_tail" in syms:
            dva = drw_info["drw_bw_va"]
            patches.append((
                _off(dva),
                t32_bw(dva, ext.lv_obj_add_event_cb_va),
                t32_bw(dva, syms["cave_drw_tail"]),
                "下拉抽屉创建尾部 0x%08X 将顶栏 KEY/MODE/TX16 胶囊置顶 (lv_obj_move_to_index -1)，解除点击遮挡" % dva,
            ))

    if tx16_info is not None and "cave_tx16_send_prop" in syms:
        sp_va = tx16_info["send_prop_hook_va"]
        sp_orig6 = orig_at(sp_va, 6)
        sp_new6 = t32_bw(sp_va, syms["cave_tx16_send_prop"]) + b"\x00\xbf"
        patches.append((
            _off(sp_va), sp_orig6, sp_new6,
            "主控 RF send_prop 0xA9 挂钩全 16 组动态映射 (A..F=0x0A..0x0F, 0..9=0x00..0x09, 0x80|wire直通)",
        ))
        if tx16_info.get("fire_b2_bl_va") and "cave_tx16_fire_sync" in syms:
            fb_va = tx16_info["fire_b2_bl_va"]
            fb_orig4 = orig_at(fb_va, 4)
            fb_new4 = t32_bl(fb_va, syms["cave_tx16_fire_sync"])
            patches.append((
                _off(fb_va), fb_orig4, fb_new4,
                "主控快门/试闪前补发全 16 组非当前页已开启组模式与功率，再发 0x50/0xB2 全体引闪",
            ))

    return patches, syms


# ==============================================================================
# 6. 统一补丁计划生成与 apply()
# ==============================================================================

def _plan_proii(
    spec: ProIIStudioSpec,
    key: int,
    orig_data: bytes | None = None,
    opts: dict | None = None,
) -> tuple[list[tuple[int, bytes, bytes, str]], dict[str, int]]:
    """返回 (patches, sym_addrs)。"""
    patches: list[tuple[int, bytes, bytes, str]] = []

    for fn in (spec.sync1, spec.sync2):
        orig = bytes.fromhex(fn.orig_hex)
        assert len(orig) == 88
        new = build_proii_sync_fn(spec, fn, key)
        patches.append((
            _off(fn.fn_va), orig, new,
            "%s 同步字函数 88 B 原位改写（KEY(+0x%02X)!=0 → 0x%04X^(ID&0x7F)，否则 50024/(ID+1)）"
            % (fn.label, spec.mask_off, key),
        ))

    ext_patches, syms = _plan_proii_ext(spec, key, orig_data, opts or {})

    if "rf2_poll_hook" in syms:
        poll_tgt = syms["rf2_poll_hook"]
    else:
        vt_new = build_proii_vt_hook(spec)
        patches.append((
            _off(VT_HOOK_ADDR), bytes(len(vt_new)), vt_new,
            "保留向量槽 vecs[7..10] 注入 14 B 即时生效轮询辅助函数（r0=纯ID, r2=ID|(KEY?0x80:0)）",
        ))
        poll_tgt = VT_HOOK_ADDR

    poll_new = t32_bl(spec.poll_hook_va, poll_tgt)
    patches.append((
        _off(spec.poll_hook_va), spec.poll_orig_4b, poll_new,
        "主循环 ID 轮询改调用 0x%08X（KEY/抗重放切档毫秒级即时重设 CC2500）" % poll_tgt,
    ))
    patches.append((
        _off(spec.poll_hook_va + 4), b"\x88\x42", b"\x8a\x42",
        "主循环轮询比较改用 cmp r2, r1（r0 保留纯 ID 传入 sync2，r2 携带 KEY 缓存标志）",
    ))

    if spec.poll_nop_va is not None:
        assert spec.poll_nop_orig_2b is not None
        patches.append((
            _off(spec.poll_nop_va), spec.poll_nop_orig_2b, b"\x00\xbf",
            "NOP 冗余 ID 重载，确保缓存字节保存含 KEY 位的状态",
        ))

    strb_va = (spec.poll_strb_va if spec.poll_strb_va is not None
               else ((spec.poll_nop_va + 2) if spec.poll_nop_va is not None else (spec.poll_hook_va + 8)))
    strb_orig = struct.pack("<H", 0x7000 | (spec.poll_base_reg << 3) | (spec.cache_off << 6))
    strb_new = struct.pack("<H", 0x7002 | (spec.poll_base_reg << 3) | (spec.cache_off << 6))
    patches.append((
        _off(strb_va), strb_orig, strb_new,
        "主循环缓存写回改用 strb r2, [r%d, #0x%02X]（保存 ID|KEY位，r0 纯净传入 sync2）" % (spec.poll_base_reg, spec.cache_off),
    ))

    for g in spec.mask_gates:
        b_new = t16_b(g.cbz_va, g.target_va)
        patches.append((_off(g.cbz_va), g.orig_2b, b_new, g.desc))

    if spec.ext is not None and orig_data is not None:
        from . import hss_studio
        limit = 100 if (opts or {}).get("unlock_1024") else 90
        for addr, before, after, note in hss_studio.patches(spec.device_id, orig_data, limit):
            patches.append((_off(addr), before, after, note))
    patches.extend(ext_patches)
    return patches, syms


def _plan_it(
    spec: IT30ProSpec,
    key: int,
    orig_payload: bytes | None = None,
    opts: dict | None = None,
) -> tuple[list[tuple[int, bytes, bytes, str]], dict[str, int]]:
    """返回 iT30Pro / iT32 在 payload 内的 (patches, sym_addrs)。"""
    cave_blob, addrs = build_it_cave(spec, key)
    ext_patches, ext_syms = _plan_it_ext(spec, key, orig_payload, opts or {})
    addrs.update(ext_syms)
    patches: list[tuple[int, bytes, bytes, str]] = []

    patches.append((
        _off(spec.cave_addr), b"\xff" * len(cave_blob), cave_blob,
        "空闲 0xFF 代码洞写入 %d B（独立 KEY_MODE S1/S2 同步字 + 轮询%s）"
        % (len(cave_blob), " + 磁吸 X5 同步" if spec.pogo_id_va else ""),
    ))

    s1_jump = t32_bw(spec.s1.movw, addrs["h1"]) + b"\x00\xbf" * 3
    s2_jump = t32_bw(spec.s2.movw, addrs["h2"]) + b"\x00\xbf" * 3
    patches.append((
        _off(spec.s1.movw), spec.s1.orig10, s1_jump,
        "S1 无线同步/恢复跳至代码洞 0x%08X（KEY 开启 -> 0x%04X^(ID&0x7F)）" % (addrs["h1"], key),
    ))
    patches.append((
        _off(spec.s2.movw), spec.s2.orig10, s2_jump,
        "S2 常规同步字函数跳至代码洞 0x%08X（KEY 开启 -> 0x%04X^(ID&0x7F)）" % (addrs["h2"], key),
    ))

    poll_tgt = addrs.get("cave_it_poll", addrs["poll"])
    patches.append((
        _off(spec.poll_tx_va), spec.poll_orig_4b, t32_bl(spec.poll_tx_va, poll_tgt),
        "Master(TX) 主循环轮询 hook -> 0x%08X（KEY/抗重放切档毫秒级即时生效）" % poll_tgt,
    ))
    patches.append((
        _off(spec.poll_rx_va), spec.poll_orig_4b, t32_bl(spec.poll_rx_va, poll_tgt),
        "Receiver(RX) 主循环轮询 hook -> 0x%08X（KEY/抗重放切档毫秒级即时生效）" % poll_tgt,
    ))

    # 仅在 ext is None（如主 Flash 仅余 180 B 的 iT32R 复用 Trigger Dist）时旁路 PA 衰减，保持满功率发射；
    # 其余拥有独立 KEY 磁贴的机型 100% 保留原版 Trigger Dist (0-30m / 1-80m) PA 衰减逻辑！
    if spec.ext is None:
        patches.append((
            _off(spec.pa_cbz_va), ORIG_PA_CBZ, t16_b(spec.pa_cbz_va, spec.pa_cbz_target),
            "旁路 Trigger Dist PA 衰减分支 (0-30m 保持满功率发射，与私有密钥开关复用)",
        ))

    if spec.device_id == "it32r":
        # This board uses the former distance selector as its KEY switch.
        # Rename the carousel, detail page and choices in place. Value 1
        # is the FIRST row. Do not change stored bits or the radio path.
        for va, old, new, size in (
            (0x08060328, "Trigger Dist", "Wireless KEY", 16),
            (0x08060284, "引闪距离", "引闪 KEY", 16),
            (0x08020884, "Trigger Dist", "Wireless KEY", 16),
            (0x08020894, "引闪距离", "引闪 KEY", 16),
            (0x080208A4, "0-30m", "KEY ON", 8),
            (0x080208AC, "1-80m", "KEY OFF", 8),
        ):
            assert len(new.encode()) < size
            patches.append((_off(va), old.encode().ljust(size, b"\0"),
                            new.encode().ljust(size, b"\0"), "iT32R 引闪 KEY 菜单"))

    if spec.pogo_id_va is not None:
        assert spec.pogo_id_orig is not None
        patches.append((
            _off(spec.pogo_id_va), spec.pogo_id_orig, t32_bl(spec.pogo_id_va, addrs["pogo"]),
            "磁吸 pogo-pin 发包打包 ID hook -> 0x%08X（独立 KEY_MODE!=0 bit7 同步至 X5）" % addrs["pogo"],
        ))
    for sub in spec.x5_subs:
        fn_off_in_payload = sub.file_off + (sub.fn_va - sub.sub_base)
        cmp_off_in_payload = sub.file_off + (sub.cmp63_va - sub.sub_base)
        patches.append((
            fn_off_in_payload, bytes.fromhex(sub.orig_fn_56_hex), build_x5_sub_sync_fn(sub, key),
            "内嵌 X5 %s 同步字函数 56 B 原位改写（id&0x80 -> 0x%04X^(id&0x7F)，否则 50024/(id+1)）" % (sub.name, key),
        ))
        patches.append((
            cmp_off_in_payload, sub.cmp63_orig, b"\xe3\x29",
            "内嵌 X5 %s Flash 读出上限 0x63 -> 0xE3（保留 bit7 KEY_ON 持久化）" % sub.name,
        ))

    if spec.x5_subs:
        from . import shoot_x5
        patches.extend(shoot_x5.patches(spec, BASE))

    patches.extend(ext_patches)
    extended = (opts or {}).get("unlock_1024") or spec.device_id in ("it32", "it32r")
    for addr, old, new, text in hss_cm4.it_limits(spec.device_id, 100 if extended else 70):
        patches.append((_off(addr), old, new, text))
    for addr, old, new, text in hss_touch.it_sliders(spec.device_id):
        patches.append((_off(addr), old, new, text))
    if extended:
        for addr, old, new, text in hss_cm4.patches(spec.device_id):
            patches.append((_off(addr), old, new, text))

    if (opts or {}).get("native_ttl", False) and sl_nttl.is_supported(spec.device_id):
        nttl_entries, nttl_labels = sl_nttl.plan_patches(
            spec.device_id, BASE, gr=bool(opts.get("tx_gr_scroll"))
        )
        for va, orig, new, desc in nttl_entries:
            patches.append((_off(va), orig, new, desc))
        addrs.update(nttl_labels)
        if spec.device_id == "it32_wz":
            from . import it32_direct
            patches.extend(it32_direct.patches(spec, BASE))

    if (opts or {}).get("tx_gr_scroll"):
        from . import it30pros_gr
        patches = it30pros_gr.integrate(spec, patches, addrs, opts.get("led_mgr", False))
    elif spec.device_id.startswith("it30pro") and (opts or {}).get("led_mgr"):
        from . import it30pros_gr
        patches = it30pros_gr.standalone_header(spec, patches, addrs)

    from . import speedlite_direct
    for addr, old, new, text in speedlite_direct.patches(spec.device_id, IT_TTL_CACHE):
        patches.append((_off(addr), old, new, text))

    return patches, addrs


def _apply_patches_to_payload(payload: bytes, patches: list[tuple[int, bytes, bytes, str]]) -> tuple[bytes, list[dict]]:
    out = bytearray(payload)
    log: list[dict] = []
    touched: set[int] = set()
    for foff, orig, new, desc in patches:
        if len(orig) != len(new):
            raise ValueError("补丁长度不一致: off=0x%X (%d != %d)" % (foff, len(orig), len(new)))
        span = set(range(foff, foff + len(orig)))
        overlap = touched & span
        if overlap:
            raise ValueError("补丁区间重叠: 0x%08X (%s)" % (BASE + min(overlap), desc))
        touched.update(span)
        actual = bytes(out[foff:foff + len(orig)])
        if actual != orig:
            raise ValueError(
                "0x%08X (off+0x%05X) 原版字节不符：期望 %s，实际 %s（固件版本不符或已打过补丁）"
                % (BASE + foff, foff, orig[:12].hex(" "), actual[:12].hex(" "))
            )
        out[foff:foff + len(new)] = new
        before_s = orig.hex(" ") if len(orig) <= 12 else (orig[:8].hex(" ") + "…(%dB)" % len(orig))
        after_s = new.hex(" ") if len(new) <= 12 else (new[:8].hex(" ") + "…(%dB)" % len(new))
        log.append({
            "addr": BASE + foff,
            "offset": foff,
            "before": before_s,
            "after": after_s,
            "desc": desc,
        })
    return bytes(out), log


def apply_spec(
    spec: ProIIStudioSpec | IT30ProSpec,
    device_info: dict,
    data: bytes,
    key: int,
    options: dict | None = None,
) -> tuple[bytes, list[dict]]:
    """统一打补丁入口：校验 key / options / 文件长度 / sha256 / 原版字节，返回等长补丁镜像。"""
    key = common.validate_key(key)
    norm_opts = common.normalize_options(device_info, options)

    if len(data) != spec.file_size:
        raise ValueError(
            "固件长度应为 %d 字节，实际 %d 字节（版本不符，拒绝打补丁）"
            % (spec.file_size, len(data))
        )
    digest = hashlib.sha256(data).hexdigest()
    if digest != spec.file_sha256:
        raise ValueError("原版固件 sha256 不匹配（期望 %s，实际 %s）" % (spec.file_sha256, digest))

    if isinstance(spec, ProIIStudioSpec):
        patches, _syms = _plan_proii(spec, key, orig_data=data, opts=norm_opts)
        patched, log = _apply_patches_to_payload(data, patches)
        assert len(patched) == len(data)
        return patched, log

    cinfo = container.verify(data)
    if not cinfo["ok"]:
        raise ValueError("原版 G3 V2.0 容器校验失败: %s" % cinfo["error"])
    if cinfo["payload"] != spec.payload_size:
        raise ValueError("容器 payload 长度不符（期望 %d，实际 %d）" % (spec.payload_size, cinfo["payload"]))
    if cinfo["name"] != spec.embedded_name:
        raise ValueError("容器内嵌文件名不符（期望 %r，实际 %r）" % (spec.embedded_name, cinfo["name"]))
    payload = data[:spec.payload_size]
    if hashlib.sha256(payload).hexdigest() != spec.payload_sha256:
        raise ValueError("容器 payload sha256 不匹配")

    patches, _syms = _plan_it(spec, key, orig_payload=payload, opts=norm_opts)
    patched_payload, log = _apply_patches_to_payload(payload, patches)
    rebuilt = container.build(patched_payload, spec.embedded_name)
    if len(rebuilt) != len(data):
        raise ValueError("重封 G3 V2.0 容器后长度改变（%d -> %d）" % (len(data), len(rebuilt)))
    return rebuilt, log


# ==============================================================================
# 7. 离线静态校验 + Unicorn 2.1.4 全功能真机器码执行验证
# ==============================================================================

def _resolve_original(device_info: dict) -> bytes | None:
    path = common.resolve_repo_path(device_info["image"], fallback_root=os.path.dirname(_KEYPATCH_DIR))
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read()


def _make_uc(payload: bytes, flash_size: int = 0x00100000):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
    from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_CPSR

    SENTINEL = 0x2001F000
    STACK = 0x2001E000
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, flash_size)
    uc.mem_map(0x20000000, 0x00020000)
    uc.mem_write(BASE, payload)
    uc.mem_write(SENTINEL, b"\xfe\xe7")
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    return uc, SENTINEL, STACK


def _read_cstr(uc, addr: int, max_len: int = 64) -> str:
    raw = bytes(uc.mem_read(addr, max_len))
    return raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")


def _emu_proii_sync(payload: bytes, spec: ProIIStudioSpec, fn: ProIISyncFn, ident: int, mask_val: int) -> tuple[int, list[int]]:
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC, UC_ARM_REG_LR

    uc, SENTINEL, _ = _make_uc(payload, flash_size=0x00080000)
    uc.mem_write(spec.settings_addr + spec.id_off, bytes([ident & 0xFF]))
    uc.mem_write(spec.settings_addr + spec.mask_off, bytes([mask_val & 0xFF]))
    uc.reg_write(UC_ARM_REG_R0, ident)

    regs: dict[int, int] = {}
    strobes: list[int] = []

    def hook(_uc, addr, _sz, _user):
        if addr == fn.write_reg_va:
            regs[_uc.reg_read(UC_ARM_REG_R0) & 0xFF] = _uc.reg_read(UC_ARM_REG_R1) & 0xFF
        elif addr == fn.strobe_va:
            strobes.append(_uc.reg_read(UC_ARM_REG_R0) & 0xFF)
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    for stub in (fn.write_reg_va, fn.strobe_va, fn.delay_va):
        uc.hook_add(UC_HOOK_CODE, hook, begin=stub, end=stub)

    uc.emu_start(fn.fn_va | 1, SENTINEL, count=2000)
    if 4 not in regs or 5 not in regs:
        raise RuntimeError("未捕获到 CC2500 SYNC1/SYNC0 写入: %r" % (regs,))
    return ((regs[4] << 8) | regs[5]), strobes


def _emu_proii_poll_immediate(
    payload: bytes,
    spec: ProIIStudioSpec,
    ident: int,
    cached_init: int,
    mask_val: int,
    synced_init: int | None = None,
) -> tuple[bool, int, int, dict[int, int]]:
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR,
    )

    uc, SENTINEL, STACK = _make_uc(payload, flash_size=0x00080000)
    uc.mem_map(0x40000000, 0x00040000)
    uc.mem_write(spec.settings_addr + spec.id_off, bytes([ident & 0xFF]))
    uc.mem_write(spec.settings_addr + spec.mask_off, bytes([mask_val & 0xFF]))
    if spec.ext is not None:
        uc.mem_write(spec.settings_addr + spec.ext.ch_off, bytes([10]))
    uc.mem_write(spec.rf_state_addr + spec.cache_off, bytes([cached_init & 0xFF]))
    uc.mem_write(EXT_RAM_AR_SYNCED, bytes([(mask_val if synced_init is None else synced_init) & 0xFF]))

    sp_frame = STACK - 24
    uc.mem_write(sp_frame, struct.pack("<6I", 0, 0, 0, 0, 0, SENTINEL | 1))
    uc.reg_write(UC_ARM_REG_SP, sp_frame)
    uc.reg_write(UC_ARM_REG_R4, spec.settings_addr)
    uc.reg_write(UC_ARM_REG_R7 if spec.poll_base_reg == 7 else UC_ARM_REG_R6, spec.rf_state_addr)

    regs: dict[int, int] = {}
    called = [False]
    wb_va = spec.ext.rf2_wb_va if (spec.ext and spec.ext.rf2_wb_va) else 0
    extra_stubs: set[int] = set()
    if spec.ext and spec.ext.rf2_setch_va:
        # 扫描 set_channel 体内所有非 RF 寄存器/Strobe/ar_setch 辅助调用（如 delay_us、PA/LNA GPIO、EXTI）予以短桩
        for off_d in range(0, 0x66, 2):
            va_t = spec.ext.rf2_setch_va + off_d
            h1, h2 = struct.unpack_from("<HH", payload, _off(va_t))
            if (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) in (0xD000, 0x9000):
                s = (h1 >> 10) & 1
                j1 = (h2 >> 13) & 1
                j2 = (h2 >> 11) & 1
                i1 = (~(j1 ^ s)) & 1
                i2 = (~(j2 ^ s)) & 1
                imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
                if s:
                    imm -= 1 << 25
                tgt = (va_t + 4 + imm) & 0xFFFFFFFF
                # ar_setch 钩子位于 0x0801D04E (off_d == 0x1A)，必须真实执行！
                if off_d == 0x1A:
                    continue
                if tgt not in (spec.sync2.write_reg_va, spec.sync2.strobe_va, wb_va, spec.sync2.fn_va):
                    extra_stubs.add(tgt)

    def hook(_uc, addr, _sz, _user):
        if addr == spec.sync2.fn_va:
            called[0] = True
            return
        if wb_va and addr == wb_va:
            # write_burst(reg=r0, buf_ptr=r1, len=r2) — 真实穿行 ar_write_reg_hook!
            reg = _uc.reg_read(UC_ARM_REG_R0) & 0xFF
            buf_p = _uc.reg_read(UC_ARM_REG_R1)
            val = _uc.mem_read(buf_p, 1)[0]
            regs[reg] = val
        elif (not wb_va) and addr == spec.sync2.write_reg_va:
            regs[_uc.reg_read(UC_ARM_REG_R0) & 0xFF] = _uc.reg_read(UC_ARM_REG_R1) & 0xFF
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook, begin=spec.sync2.fn_va, end=spec.sync2.fn_va)
    stubs = {wb_va if wb_va else spec.sync2.write_reg_va, spec.sync2.strobe_va, spec.sync2.delay_va} | extra_stubs
    for stub in stubs:
        uc.hook_add(UC_HOOK_CODE, hook, begin=stub, end=stub)

    uc.emu_start(spec.poll_hook_va | 1, SENTINEL, count=8000)
    new_cache = uc.mem_read(spec.rf_state_addr + spec.cache_off, 1)[0]
    sync16 = ((regs[4] << 8) | regs[5]) if (4 in regs and 5 in regs) else -1
    return called[0], sync16, new_cache, regs


def _emu_proii_mask_gate(payload: bytes, gate: MaskGate) -> int:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R3, UC_ARM_REG_PC, UC_ARM_REG_CPSR

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x00080000)
    uc.mem_write(BASE, payload)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.reg_write(UC_ARM_REG_R0, 1)
    uc.reg_write(UC_ARM_REG_R3, 1)
    uc.emu_start(gate.cbz_va | 1, gate.target_va, count=1)
    return uc.reg_read(UC_ARM_REG_PC) & ~1


def _verify_proii_ext(
    payload: bytes,
    spec: ProIIStudioSpec,
    key: int,
    opts: dict[str, bool],
    syms: dict[str, int],
    check,
) -> None:
    """Unicorn 2.1.4 全功能真机模拟验证 Pro II 影室灯（独立 KEY 菜单 / 抗重放 / 1/1024 动态缩放 / 1.1/1 / UI / LED）。"""
    ext = spec.ext
    if ext is None:
        return
    ar = bool(opts.get("anti_replay", False))
    u1024 = bool(opts.get("unlock_1024", False))
    od11 = bool(opts.get("overdrive_11", False))
    ui = bool(opts.get("ui_redesign", False))
    led = bool(opts.get("led_flash_mode", False))

    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
        UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR,
    )

    # 0) 启动清零 EXT_RAM_BASE (96 B) + 版本号 v9.1.2 验证
    uc, SENTINEL, _ = _make_uc(payload, flash_size=0x00080000)
    uc.mem_write(EXT_RAM_BASE, b"\xaa" * EXT_RAM_SIZE)
    uc.emu_start(syms["boot_init"] | 1, 0x0800C188, count=300)
    boot_ok = bytes(uc.mem_read(EXT_RAM_BASE, EXT_RAM_SIZE)) == bytes(EXT_RAM_SIZE)
    check(boot_ok, "Unicorn 启动清零: boot_init 清零 0x%08X..0x%08X (%d B) 并跳回 __main"
          % (EXT_RAM_BASE, EXT_RAM_BASE + EXT_RAM_SIZE - 1, EXT_RAM_SIZE))

    if ext.ver_vas:
        ver_ok = all(payload[_off(v):_off(v) + 8] == b"v9.1.2\x00\x00" for v in ext.ver_vas)
        check(ver_ok, "固件版本号显示校验 (%d 处): 全部为 'v9.1.2'" % len(ext.ver_vas))

    # 0B) 真实固件 LVGL 字库 & 1-bpp 中文回退字库真机验证（零豆腐块！）
    if ext.lv_get_glyph_dsc_va and ext.font_cn_va and ext.font_en_va:
        def _query_glyph(font_va: int, ch: str) -> tuple[bool, int, int, int]:
            u, sent, _ = _make_uc(payload, flash_size=0x00080000)
            dsc_buf = 0x2001D000
            u.mem_write(dsc_buf, bytes(32))
            u.reg_write(UC_ARM_REG_R0, font_va)
            u.reg_write(UC_ARM_REG_R1, dsc_buf)
            u.reg_write(UC_ARM_REG_R2, ord(ch))
            u.reg_write(UC_ARM_REG_R3, 0)
            u.emu_start(ext.lv_get_glyph_dsc_va | 1, sent, count=5000)
            ok = (u.reg_read(UC_ARM_REG_R0) & 0xFF) != 0
            # lv_font_glyph_dsc_t: resolved_font(4), adv_w(2), box_w(2), box_h(2), ofs_x(2), ofs_y(2), bpp(1), is_placeholder(1)
            res_font, adv_w, bw, bh, _ox, _oy, bpp, is_ph = struct.unpack_from("<IHHHhhBB", bytes(u.mem_read(dsc_buf, 16)), 0)
            bmp_ok = False
            if ok and is_ph == 0 and res_font != 0:
                u.reg_write(UC_ARM_REG_R0, res_font)
                u.reg_write(UC_ARM_REG_R1, ord(ch))
                u.reg_write(UC_ARM_REG_LR, sent | 1)
                get_bmp_ptr = struct.unpack_from("<I", payload, _off(res_font + 4))[0]
                u.emu_start(get_bmp_ptr, sent, count=5000)
                bmp_ok = (u.reg_read(UC_ARM_REG_R0) != 0)
            return (ok and is_ph == 0 and bpp >= 1 and bmp_ok), adv_w, bw, bpp

        cn_chars = "KEY模式开关" + ("抗重放" if ar else "")
        if not ext.mtask_is_bm:
            cn_chars += "TTLRX自动标准AutoStd"
        cn_bad = []
        for ch in cn_chars:
            gok, adv, _bw, _bpp = _query_glyph(ext.font_cn_va, ch)
            if not gok or adv <= 0:
                cn_bad.append(ch)
        en_bad = []
        for ch in "KEYAR-ONTf":
            gok, adv, _bw, _bpp = _query_glyph(ext.font_en_va, ch)
            if not gok or adv <= 0:
                en_bad.append(ch)
        check(
            (not cn_bad) and (not en_bad),
            "Unicorn 真实 LVGL 字库校验: CN(%r)与EN 全字形命中且位图非空（零豆腐块，缺失=%r/%r）"
            % (cn_chars, cn_bad, en_bad),
        )
        if u1024 and ext.font_39_va:
            w_1024 = 0
            f39_ok = True
            for ch in "1024":
                gok, adv, _bw, _bpp = _query_glyph(ext.font_39_va, ch)
                f39_ok = f39_ok and gok
                w_1024 += adv
            check(
                f39_ok and 0 < w_1024 <= 180,
                "Unicorn FONT_39 实测 '1024' 像素宽=%d px（320px 屏宽安全裕量 >= 14px，零溢出）" % w_1024,
            )

    # 0C) 独立第 16 行 KEY 菜单（创建 + SET 一键切换 + 中英文刷新 + mtask + EEPROM + 恢复出厂）
    if ext.row14_va:
        # 1) create_row15_hook 创建验证
        u, sent, stk = _make_uc(payload, flash_size=0x00080000)
        sp_call = stk - 0x44
        u.reg_write(UC_ARM_REG_SP, sp_call)
        u.mem_write(sp_call + ext.menu_parent_sp, struct.pack("<I", 0x20007777))  # scroll container
        u.reg_write(UC_ARM_REG_R9, ext.menu_sb)
        u.reg_write(UC_ARM_REG_R10, ext.menu_sb)
        u.reg_write(UC_ARM_REG_R6, 0x20008100)
        u.reg_write(UC_ARM_REG_R5, 0x20008200)
        u.reg_write(UC_ARM_REG_R4, 0x20008100)
        u.reg_write(UC_ARM_REG_R0, 0x20008300)
        c15 = {"parent": 0, "y": 0, "lbls": 0}
        nxt_o = [0x20009000]

        def hc15(_uc, addr, _sz, _user):
            if addr == ext.box_create_va:
                c15["parent"] = _uc.reg_read(UC_ARM_REG_R0)
                c15["y"] = _uc.reg_read(UC_ARM_REG_R3)
                if c15["lbls"]:
                    nxt_o[0] += 0x10
                _uc.reg_write(UC_ARM_REG_R0, nxt_o[0])
            elif addr == ext.lbl_create_va:
                c15["lbls"] += 1
                nxt_o[0] += 0x10
                _uc.reg_write(UC_ARM_REG_R0, nxt_o[0])
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        for st in (ext.box_create_va, ext.lbl_create_va, ext.style_bg_col_va, ext.style_bg_opa_va,
                   ext.style_rad_va, ext.style_b_opa_va, ext.style_b_col_va, ext.style_b_w_va,
                   ext.lv_label_set_text_va):
            u.hook_add(UC_HOOK_CODE, hc15, begin=st, end=st)
        u.emu_start(syms["create_row15_hook"] | 1, sent, count=1000)
        if ext.mtask_is_bm:
            r15, t15, v15 = struct.unpack_from("<III", bytes(u.mem_read(EXT_RAM_BM_ROW15, 12)), 0)
        else:
            r15 = struct.unpack_from("<I", bytes(u.mem_read(ext.menu_sb + 0x44, 4)), 0)[0]
            t15 = struct.unpack_from("<I", bytes(u.mem_read(ext.menu_sb + 0x84, 4)), 0)[0]
            v15 = struct.unpack_from("<I", bytes(u.mem_read(ext.menu_sb + 0xC4, 4)), 0)[0]
        if not ext.mtask_is_bm:
            row16 = struct.unpack("<III", u.mem_read(proii_rx.ROW, 12))
            check(row16 == (0x20009030, 0x20009040, 0x20009050), "TTL RX 保存独立控件")
        expected_y = ext.row15_y + (0 if ext.mtask_is_bm else ext.row_h + 4)
        check(
            c15["parent"] == 0x20007777 and c15["y"] == expected_y and c15["lbls"] == (2 if ext.mtask_is_bm else 4)
            and r15 == 0x20009000 and t15 == 0x20009010 and v15 == 0x20009020,
            "Unicorn 独立第 16 行菜单创建: parent=0x%08X y=%d row=0x%08X title=0x%08X val=0x%08X（Mask 完全未占用）"
            % (c15["parent"], c15["y"], r15, t15, v15),
        )

        # 2) SET 一键切换验证 (0 -> 1 -> 2 -> 0 或 0 -> 1 -> 0，且清零 ATK_ALARM)
        seq_set = []
        atk_after = 1
        u, sent, _ = _make_uc(payload, flash_size=0x00080000)
        u.mem_write(spec.settings_addr + spec.mask_off, b"\x00")
        u.mem_write(EXT_RAM_ATK_ALARM, b"\x01")
        for _ in range(3 if ar else 2):
            u.reg_write(UC_ARM_REG_R0, 15)
            u.emu_start(syms["set_d0_hook"] | 1, ext.set_done_va, count=200)
            seq_set.append(u.mem_read(spec.settings_addr + spec.mask_off, 1)[0])
        atk_after = u.mem_read(EXT_RAM_ATK_ALARM, 1)[0]
        want_seq = [1, 2, 0] if ar else [1, 0]
        check(
            seq_set == want_seq and atk_after == 0,
            "Unicorn SET 第 16 行一键循环: 0→%r (ATK清零=%d)" % (seq_set, atk_after),
        )

        # 3) menu_refresh_key 中英文文本与 RGB565 配色验证
        def run_mref(lang: int, kmode: int) -> tuple[str, str, int]:
            um, st, stk_m = _make_uc(payload, flash_size=0x00080000)
            sp_m = stk_m - 0x40
            um.reg_write(UC_ARM_REG_SP, sp_m)
            um.mem_write(sp_m + 0x28, struct.pack("<6I", 0, 0, 0, 0, 0, st | 1))
            if ext.mtask_is_bm:
                um.mem_write(EXT_RAM_BM_TITLE15, struct.pack("<II", 0x20009010, 0x20009020))
            else:
                um.mem_write(ext.menu_sb + 0x84, struct.pack("<I", 0x20009010))
                um.mem_write(ext.menu_sb + 0xC4, struct.pack("<I", 0x20009020))
            um.mem_write(spec.settings_addr + 0x0C, bytes([lang]))
            um.mem_write(spec.settings_addr + spec.mask_off, bytes([kmode]))
            cap = {"t": "", "v": "", "c": 0}

            def hm(_uc, addr, _sz, _user):
                if addr == ext.lv_label_set_text_va:
                    obj = _uc.reg_read(UC_ARM_REG_R0)
                    txt = _read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                    if obj == 0x20009010:
                        cap["t"] = txt
                    elif obj == 0x20009020:
                        cap["v"] = txt
                elif addr == ext.lv_set_text_color_va:
                    if _uc.reg_read(UC_ARM_REG_R0) == 0x20009020:
                        cap["c"] = _uc.reg_read(UC_ARM_REG_R1) & 0xFFFF
                _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

            for stub in (ext.lv_label_set_text_va, ext.lv_set_text_font_va, ext.lv_set_text_color_va):
                um.hook_add(UC_HOOK_CODE, hm, begin=stub, end=stub)
            um.emu_start(syms["menu_refresh_key"] | 1, st, count=1000)
            return cap["t"], cap["v"], cap["c"]

        mr_cn0 = run_mref(0, 0)
        mr_cn1 = run_mref(0, 1)
        mr_en1 = run_mref(1, 1)
        mr_ok = (mr_cn0 == ("KEY模式", "关", 0xFFFF) and mr_cn1 == ("KEY模式", "开", 0xFEA0)
                 and mr_en1 == ("KEY", "On", 0xFEA0))
        if ar:
            mr_cn2 = run_mref(0, 2)
            mr_en2 = run_mref(1, 2)
            mr_ok = mr_ok and (mr_cn2 == ("KEY模式", "抗重放", 0x073F) and mr_en2 == ("KEY", "AR-ON", 0x073F))
        check(
            mr_ok,
            "Unicorn 第 16 行菜单刷新: CN=%r/%r%s, EN=%r"
            % (mr_cn0[:2], mr_cn1[:2], ("/" + repr(run_mref(0, 2)[:2])) if ar else "", mr_en1[:2]),
        )

    # 0D) EEPROM 持久化 + 擦除态清洗 + 恢复出厂验证
    if ext.eep_pack_va:
        u, sent, _ = _make_uc(payload, flash_size=0x00080000)
        eep_buf = 0x2001C000
        test_v = 2 if ar else 1
        u.mem_write(spec.settings_addr + spec.mask_off, bytes([test_v]))
        if not ext.mtask_is_bm:
            u.mem_write(EXT_RAM_NTTL + 5, bytes([0xA5]))
        if ext.mtask_is_bm:
            u.reg_write(UC_ARM_REG_R0, spec.settings_addr)
            u.reg_write(UC_ARM_REG_R2, eep_buf)
        else:
            u.reg_write(UC_ARM_REG_R0, eep_buf)
            u.reg_write(UC_ARM_REG_R1, spec.settings_addr)
        u.emu_start(syms["eep_pack_hook"] | 1, sent, count=200)
        packed_v = u.mem_read(eep_buf + 0x1A, 1)[0]
        saved_rx = u.mem_read(eep_buf + 0x1B, 1)[0]
        choices = []
        if not ext.mtask_is_bm:
            dirty = []
            for old in (saved_rx, 0):
                u.mem_write(eep_buf + 0x1B, bytes([old]))
                u.reg_write(UC_ARM_REG_R0, 0)
                u.reg_write(UC_ARM_REG_R2, eep_buf)
                u.reg_write(UC_ARM_REG_R6, spec.settings_addr)
                u.reg_write(UC_ARM_REG_LR, sent | 1)
                u.emu_start(syms["eep_dirty_hook"] | 1, sent, count=200)
                dirty.append(u.reg_read(UC_ARM_REG_R0))
            check(dirty == [0, 1], "TTL RX 标记独立触发设置保存")

        # eep_load 有效值 + 0xFF 擦除态复位为 0
        def run_eload(raw_b: int, rx: int = 0) -> int:
            ue, st, _ = _make_uc(payload, flash_size=0x00080000)
            ue.mem_write(eep_buf + 0x1A, bytes([raw_b, rx]))
            ue.mem_write(spec.settings_addr + spec.mask_off, b"\x55")
            reg_map = {1: UC_ARM_REG_R1, 7: UC_ARM_REG_R7, 9: UC_ARM_REG_R9, 11: UC_ARM_REG_R11}
            ue.reg_write(reg_map[ext.eep_load_reg], eep_buf)
            ue.reg_write(UC_ARM_REG_R5, spec.settings_addr)
            ue.reg_write(UC_ARM_REG_R6, spec.settings_addr)
            ue.reg_write(UC_ARM_REG_R8, spec.settings_addr)
            ue.reg_write(UC_ARM_REG_R12, spec.settings_addr)
            ue.emu_start(syms["eep_load_hook"] | 1, st, count=200)
            choices.append(ue.mem_read(EXT_RAM_NTTL + 5, 1)[0])
            return ue.mem_read(spec.settings_addr + spec.mask_off, 1)[0]

        ld_ok = run_eload(test_v, saved_rx)
        ld_ff = run_eload(0xFF, 0xFF)
        run_eload(0, 0xA4)
        # fac_rst 清零 KEY/OD11/ATK
        uf, stf, _ = _make_uc(payload, flash_size=0x00080000)
        uf.mem_write(spec.settings_addr + spec.mask_off, bytes([test_v]))
        uf.mem_write(EXT_RAM_OD11, b"\x01")
        if not ext.mtask_is_bm:
            uf.mem_write(EXT_RAM_NTTL + 5, b"\xa5")
        uf.mem_write(EXT_RAM_ATK_ALARM, b"\x01")
        uf.reg_write(UC_ARM_REG_R0, 0)
        uf.reg_write(UC_ARM_REG_R1, spec.settings_addr)
        uf.emu_start(syms["fac_rst_hook"] | 1, stf, count=200)
        fr_ok = (uf.mem_read(spec.settings_addr + spec.mask_off, 1)[0] == 0
                 and uf.mem_read(EXT_RAM_OD11, 1)[0] == 0
                 and uf.mem_read(EXT_RAM_ATK_ALARM, 1)[0] == 0)
        if not ext.mtask_is_bm:
            check(saved_rx == 0xA5 and choices == [0xA5, 0, 0] and uf.mem_read(EXT_RAM_NTTL + 5, 1)[0] == 0,
                  "TTL RX 保存、重启、擦除与无效值回退、复位")
        check(
            packed_v == test_v and ld_ok == test_v and ld_ff == 0 and fr_ok,
            "Unicorn EEPROM & 恢复出厂: pack=%d, load=%d, 0xFF→%d, fac_rst全清=%s" % (packed_v, ld_ok, ld_ff, fr_ok),
        )

    # 0E) 抗重放 3 层防御端到端真机验证（对齐 antireplay.pack_secure_frame）
    if ar and ext.rf2_setch_va:
        # 1) RF2.write_reg (经由真实 ar_write_reg_hook 穿行至 rf2_wb_va)
        def run_wr2(kmode: int, reg: int, val: int) -> tuple[int, int]:
            uw, st, _ = _make_uc(payload, flash_size=0x00080000)
            uw.mem_write(spec.settings_addr + spec.mask_off, bytes([kmode]))
            uw.reg_write(UC_ARM_REG_R0, reg)
            uw.reg_write(UC_ARM_REG_R1, val)
            got = [-1, -1]

            def hwb(_uc, _addr, _sz, _user):
                got[0] = _uc.reg_read(UC_ARM_REG_R0) & 0xFF
                got[1] = _uc.mem_read(_uc.reg_read(UC_ARM_REG_R1), 1)[0]
                _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

            uw.hook_add(UC_HOOK_CODE, hwb, begin=ext.rf2_wb_va, end=ext.rf2_wb_va)
            uw.emu_start(spec.sync2.write_reg_va | 1, st, count=500)
            return got[0], got[1]

        wr_ar6 = run_wr2(2, 0x06, 4)
        wr_ar8 = run_wr2(2, 0x08, 0)
        wr_n6 = run_wr2(1, 0x06, 4)
        wr_n8 = run_wr2(1, 0x08, 0)
        check(
            wr_ar6 == (6, 12) and wr_ar8 == (8, 0x40) and wr_n6 == (6, 4) and wr_n8 == (8, 0),
            "Unicorn 抗重放 CC2500 寄存器: AR(PKTLEN=%d,PKTCTRL0=0x%02X), KEY(PKTLEN=%d,PKTCTRL0=0x%02X)"
            % (wr_ar6[1], wr_ar8[1], wr_n6[1], wr_n8[1]),
        )

        # 2) RF2.set_channel 24 位私钥频偏验证
        def run_setch(kmode: int, ch_idx: int) -> int:
            us, st, _ = _make_uc(payload, flash_size=0x00080000)
            us.mem_write(spec.settings_addr + spec.mask_off, bytes([kmode]))
            us.reg_write(UC_ARM_REG_R4, ch_idx)
            fregs: dict[int, int] = {}

            def hsc(_uc, addr, _sz, _user):
                if addr == ext.rf2_wb_va:
                    fregs[_uc.reg_read(UC_ARM_REG_R0) & 0xFF] = _uc.mem_read(_uc.reg_read(UC_ARM_REG_R1), 1)[0]
                _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

            us.hook_add(UC_HOOK_CODE, hsc, begin=ext.rf2_wb_va, end=ext.rf2_wb_va)
            us.emu_start(syms["ar_setch_hook"] | 1, st, count=2000)
            return (fregs[0x0D] << 16) | (fregs[0x0E] << 8) | fregs[0x0F]

        f_plain = run_setch(1, 10)
        f_ar = run_setch(2, 10)
        want_delta = antireplay.derive_cc2500_freq_delta(key)
        check(
            ((f_plain + want_delta) & 0xFFFFFF) == f_ar and f_ar != f_plain,
            "Unicorn 抗重放 24 位私钥频偏: CH11 原版=0x%06X, 抗重放=0x%06X (delta=%+d)"
            % (f_plain, f_ar, want_delta),
        )

        # 3) 0x1A 盲闪阻断验证
        def run_1a(kmode: int) -> int:
            u1, _, _ = _make_uc(payload, flash_size=0x00080000)
            u1.mem_write(spec.settings_addr + spec.mask_off, bytes([kmode]))
            u1.mem_write(0x2001C100, b"\x1a")
            u1.reg_write(UC_ARM_REG_R6 if ext.rf2_1a_reg == 6 else UC_ARM_REG_R7, 0x2001C100)
            u1.emu_start(ext.rf2_1a_va | 1, ext.rf2_1a_blind_va, count=30)
            return u1.reg_read(UC_ARM_REG_PC) & ~1

        pc_1a_ar = run_1a(2)
        pc_1a_key = run_1a(1)
        check(
            pc_1a_ar != ext.rf2_1a_blind_va and pc_1a_key == ext.rf2_1a_blind_va,
            "Unicorn 0x1A 盲闪门控: 抗重放阻断(PC=0x%08X != blind), 普通KEY直通(0x%08X)" % (pc_1a_ar, pc_1a_key),
        )

        # 4) 轮询 1 -> 2 切档即时重配 PKTLEN=12 / PKTCTRL0=0x40 / FREQ+delta / SYNC
        c_ar, s_ar, _ca, ar_regs = _emu_proii_poll_immediate(
            payload, spec, ident=5, cached_init=5 | 0x80, mask_val=2, synced_init=1,
        )
        check(
            c_ar and s_ar == common.private_sync(key, 5) and ar_regs.get(6) == 12 and ar_regs.get(8) == 0x40,
            "Unicorn 轮询切入抗重放(1→2): 即时下发 PKTLEN=%r PKTCTRL0=0x%02X SYNC=0x%04X"
            % (ar_regs.get(6), ar_regs.get(8, 0), s_ar),
        )

        # 5) 12 B SPECK-64/128 RX 全链路验证（合法/重放+ATK/篡改MAC+ATK/多TX独立槽/KeeLoq重同步/模式1直通）
        ur, strx, _ = _make_uc(payload, flash_size=0x00080000)
        ur.mem_write(EXT_RAM_BASE, bytes(EXT_RAM_SIZE))
        ur.mem_write(spec.settings_addr + spec.mask_off, b"\x02")
        ur.mem_write(spec.settings_addr + ext.ch_off, bytes([10]))     # CH11 (1-based = 11)
        ur.mem_write(spec.settings_addr + spec.id_off, bytes([37]))    # ID = 37
        fifo_pkt = [b""]

        def hrx(_uc, _addr, _sz, _user):
            dst = _uc.reg_read(UC_ARM_REG_R0)
            ln = _uc.reg_read(UC_ARM_REG_R1)
            _uc.mem_write(dst, fifo_pkt[0][:ln])
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        ur.hook_add(UC_HOOK_CODE, hrx, begin=ext.rf2_read_rx_va, end=ext.rf2_read_rx_va)

        def feed_rx(pkt: bytes, kmode: int = 2) -> tuple[bytes, int]:
            fifo_pkt[0] = pkt
            ur.mem_write(spec.settings_addr + spec.mask_off, bytes([kmode]))
            ur.mem_write(ext.rf2_rx_buf, b"\xee\xee\xee\xee")
            ur.reg_write(UC_ARM_REG_R0, ext.rf2_rx_buf)
            ur.reg_write(UC_ARM_REG_R1, 4)
            ur.reg_write(UC_ARM_REG_LR, strx | 1)
            ur.emu_start(syms["ar_rx_hook"] | 1, strx, count=10000)
            return bytes(ur.mem_read(ext.rf2_rx_buf, 4)), ur.mem_read(EXT_RAM_ATK_ALARM, 1)[0]

        p_valid = bytes([0xA9, 0x0A, 0x20, 0x00])
        f100 = antireplay.pack_secure_frame(key, p_valid, 100, tx_id=0, channel=11, rf_id=37)
        got1, atk1 = feed_rx(f100)
        got_rep, atk_rep = feed_rx(f100)                               # 重放攻击!
        ur.mem_write(EXT_RAM_ATK_ALARM, b"\x00")
        f101_bad = bytearray(antireplay.pack_secure_frame(key, p_valid, 101, tx_id=0, channel=11, rf_id=37))
        f101_bad[11] ^= 0x01                                           # 篡改 MAC!
        got_bad, atk_bad = feed_rx(bytes(f101_bad))
        ur.mem_write(EXT_RAM_ATK_ALARM, b"\x00")
        p_tx1 = bytes([0xA9, 0x0B, 0x30, 0x00])
        f_tx1 = antireplay.pack_secure_frame(key, p_tx1, 5, tx_id=1, channel=11, rf_id=37)
        got_tx1, atk_tx1 = feed_rx(f_tx1)                              # 多引闪器独立 tx_id=1!
        p_rs = bytes([0xA9, 0x0C, 0x10, 0x00])
        f_rs1 = antireplay.pack_secure_frame(key, p_rs, 6000, tx_id=0, channel=11, rf_id=37)
        f_rs2 = antireplay.pack_secure_frame(key, p_rs, 6001, tx_id=0, channel=11, rf_id=37)
        got_rs1, atk_rs1 = feed_rx(f_rs1)                              # KeeLoq 第1帧静默挂起
        got_rs2, atk_rs2 = feed_rx(f_rs2)                              # KeeLoq 第2帧重同步放行
        got_p4, _ = feed_rx(bytes([0xA9, 0x0A, 0x50, 0x00]), kmode=1)  # 抗重放=OFF 4B 直通
        check(
            got1 == p_valid and atk1 == 0
            and got_rep == bytes(4) and atk_rep == 1
            and got_bad == bytes(4) and atk_bad == 1
            and got_tx1 == p_tx1 and atk_tx1 == 0
            and got_rs1 == bytes(4) and atk_rs1 == 0 and got_rs2 == p_rs and atk_rs2 == 0
            and got_p4 == bytes([0xA9, 0x0A, 0x50, 0x00]),
            "Unicorn 12B SPECK-64/128 RX 全链路: 合法放行/重放拒收+ATK/坏MAC拒收+ATK/tx_id=1独立槽/KeeLoq双帧重同步/KEY=1直通 100% 通过",
        )

    # 1) 脉冲查表（含去重桩 + 1/1024 + 1.1/1 + 1/1 保持 + scale_igbt + duration_fn + RF 0xA9 0xFE）
    if u1024 or od11:
        ttl101 = struct.unpack_from("<101H", payload, _off(ext.ttl101_va))
        want_1024, want_512, want_1_1 = ttl101[0], ttl101[10], ttl101[100]
        want_od11 = (want_1_1 * 8) // 5

        def run_m_pulse(mpwr: int, od_val: int) -> int:
            u, sent, _ = _make_uc(payload, flash_size=0x00080000)
            u.mem_write(EXT_RAM_OD11, bytes([od_val]))
            u.mem_write(ext.mode_ram, b"\x01")
            r0_in = (0x5A - mpwr) & 0xFF
            u.reg_write(UC_ARM_REG_R0, r0_in)
            u.reg_write(UC_ARM_REG_R1, 0)  # Normal
            u.reg_write(UC_ARM_REG_R4, ext.color91_va)
            tbl_reg = {2: UC_ARM_REG_R2, 3: UC_ARM_REG_R3, 5: UC_ARM_REG_R5}[ext.pulse_tbl_reg]
            u.reg_write(tbl_reg, ext.ttl101_va + 20)
            u.emu_start(syms["m_pulse_helper"] | 1, sent, count=500)
            return u.reg_read(UC_ARM_REG_R0) & 0xFFFF

        p_1_1 = run_m_pulse(0x00, 0)
        p_512 = run_m_pulse(0x5A, 0)
        p_1024 = run_m_pulse(0x64, 0)
        p_od = run_m_pulse(0x00, 1)

        if u1024:
            check(
                p_1024 == want_1024 and p_512 == want_512 and p_1024 < p_512,
                "Unicorn 1/1024 脉冲表: 1/1024=%d us < 1/512=%d us (1/1=%d us)" % (p_1024, p_512, p_1_1),
            )
        if od11:
            check(
                p_1_1 == want_1_1 and p_od == want_od11 and (1.5 * want_1_1 <= p_od <= 1.7 * want_1_1),
                "Unicorn 1.1/1 安全满放脉冲: 1/1 原版=%d us, 1.1/1=%d us (%.2f×，未升压)"
                % (p_1_1, p_od, p_od / float(want_1_1)),
            )
            # scale_igbt 钳位验证（欠压 Vcap=350 -> 500 补偿）
            def run_scale(pulse: int, od_val: int) -> int:
                u, sent, _ = _make_uc(payload, flash_size=0x00080000)
                u.mem_write(EXT_RAM_OD11, bytes([od_val]))
                u.reg_write(UC_ARM_REG_R0, pulse)
                u.reg_write(UC_ARM_REG_R1, 350)
                u.reg_write(UC_ARM_REG_R2, 500)
                u.emu_start(ext.scale_igbt_fn_va | 1, sent, count=500)
                return u.reg_read(UC_ARM_REG_R0) & 0xFFFF

            sc_norm = run_scale(want_1_1, 0)
            sc_od = run_scale(want_od11, 1)
            check(
                sc_norm == ext.scale_igbt_orig_clamp and sc_od > ext.scale_igbt_orig_clamp and sc_od <= ext.scale_igbt_od_clamp,
                "Unicorn scale_igbt 动态钳位: 正常=%d us (原版 %d), 1.1/1=%d us (上限 %d)"
                % (sc_norm, ext.scale_igbt_orig_clamp, sc_od, ext.scale_igbt_od_clamp),
            )

        # 旋钮严格阶梯验证: (1,0) -> CW -> (0,0)[1/1!] -> CW -> (0,1)[1.1/1!] -> CCW -> (0,0)[1/1!] -> CCW -> (1,0)
        def run_dial(is_ccw: bool, step: int, old_pwr: int, old_od: int, hss: int = 0, colour: int = 0) -> tuple[int, int]:
            u, sent, _ = _make_uc(payload, flash_size=0x00080000)
            u.mem_write(ext.mpwr_ram, bytes([old_pwr]))
            u.mem_write(EXT_RAM_OD11, bytes([old_od]))
            u.mem_write(spec.settings_addr + 1, bytes([colour]))
            u.reg_write(UC_ARM_REG_R0, 1 if is_ccw else 0)
            u.reg_write(UC_ARM_REG_R1, step)
            u.reg_write(UC_ARM_REG_R2, hss)
            u.emu_start(syms["dial_step_core"] | 1, sent, count=500)
            return u.mem_read(ext.mpwr_ram, 1)[0], u.mem_read(EXT_RAM_OD11, 1)[0]

        s1 = run_dial(False, 1, 1, 0)       # 1/2+0.9 -> CW -> (0, 0) 必须停在 1/1！
        s2 = run_dial(False, 1, 0, 0)       # 1/1 -> CW -> (0, 1) 或 (0, 0)
        s3 = run_dial(True, 1, 0, 1)        # 1.1/1 -> CCW -> (0, 0) 必须回 1/1！
        s4 = run_dial(True, 1, 0, 0)        # 1/1 -> CCW -> (1, 0)
        s_coarse = run_dial(False, 10, 10, 0)  # 1/2 粗调 CW -> (0, 0) 绝不跳过 1/1！
        s_hss = run_dial(False, 1, 0, 0, hss=1)  # HSS 下禁止进入 1.1/1！
        selected = 100 if u1024 else 90
        check(run_dial(True, 1, selected - 1, 0, hss=1) == (selected, 0)
              and run_dial(False, 1, selected, 0, hss=1) == (selected - 1, 0)
              and run_dial(True, 1, 80, 0, colour=1) == (80, 0),
              "Dial: full HSS M range, separate colour limit")
        s_lo = run_dial(True, 1, 0x63, 0)   # 1/1024+0.1 -> CCW -> 0x64 (u1024) or 0x5A
        if od11:
            check(
                s1 == (0, 0) and s2 == (0, 1) and s3 == (0, 0) and s4 == (1, 0)
                and s_coarse == (0, 0) and s_hss == (0, 0),
                "Unicorn 旋钮严格阶梯: (1,0)→%r→%r→%r→%r, 粗调1/2→%r, HSS→%r（绝不跳过1/1）"
                % (s1, s2, s3, s4, s_coarse, s_hss),
            )
        if u1024:
            check(s_lo == (0x64, 0), "Unicorn 旋钮下探 1/1024: 0x63→CCW→0x%02X" % s_lo[0])

        # fmt_power 显示 + 动态字库切换验证（捕获 lv_label_set_text 与 lv_set_text_font 调用）
        def run_fmtp(pwr: int, od_val: int, dec_mode: int) -> tuple[dict[int, str], dict[int, int]]:
            u, sent, _ = _make_uc(payload, flash_size=0x00080000)
            u.mem_write(EXT_RAM_OD11, bytes([od_val]))
            u.mem_write(spec.settings_addr + 1, b"\x00")
            u.mem_write(spec.settings_addr + 6, bytes([dec_mode]))
            u.reg_write(UC_ARM_REG_R0, pwr)
            u.reg_write(UC_ARM_REG_R1, 0x1001)  # lbl_num
            u.reg_write(UC_ARM_REG_R2, 0x1002)  # lbl_main
            u.reg_write(UC_ARM_REG_R3, 0x1003)  # lbl_dec
            texts: dict[int, str] = {}
            fonts: dict[int, int] = {}

            def h(_uc, addr, _sz, _user):
                if addr == ext.lv_label_set_text_va:
                    texts[_uc.reg_read(UC_ARM_REG_R0)] = _read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                elif addr == ext.lv_set_text_font_va:
                    fonts[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1)
                elif addr == ext.snprintf_va:
                    buf_p = _uc.reg_read(UC_ARM_REG_R0)
                    fmt_s = _read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R2))
                    arg3 = _uc.reg_read(UC_ARM_REG_R3)
                    rendered = (fmt_s % arg3) if "%d" in fmt_s else fmt_s
                    _uc.mem_write(buf_p, rendered.encode("utf-8") + b"\x00")
                _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

            for stub in (ext.lv_label_set_text_va, ext.lv_set_text_font_va,
                         ext.lv_obj_add_flag_va, ext.lv_obj_clear_flag_va, ext.snprintf_va):
                u.hook_add(UC_HOOK_CODE, h, begin=stub, end=stub)
            u.emu_start(ext.fmtp_fn_va | 1, sent, count=2000)
            return texts, fonts

        if u1024:
            t_f1024, f_f1024 = run_fmtp(0x64, 0, 1)
            t_d1024, f_d1024 = run_fmtp(0x64, 0, 0)
            t_f512, f_f512 = run_fmtp(0x5A, 0, 1)
            font_dyn_ok = (
                (not ext.font_39_va)
                or (f_f1024.get(0x1002) == ext.font_39_va
                    and f_d1024.get(0x1002) == ext.font_giant_va
                    and f_f512.get(0x1002) == ext.font_giant_va)
            )
            check(
                t_f1024.get(0x1001) == "1" and t_f1024.get(0x1002) == "1024" and t_d1024.get(0x1002) == "0.0" and font_dyn_ok,
                "Unicorn fmt_power 1/1024 动态缩放: 分数=%s/%s(FONT_39=0x%08X), 小数=%s & 1/512 恢复大字库(0x%08X)"
                % (t_f1024.get(0x1001), t_f1024.get(0x1002), f_f1024.get(0x1002, 0),
                   t_d1024.get(0x1002), f_f512.get(0x1002, 0)),
            )
        if od11:
            t_fod, f_fod = run_fmtp(0x00, 1, 1)
            t_dod, _ = run_fmtp(0x00, 1, 0)
            t_f11, _ = run_fmtp(0x00, 0, 1)
            check(
                t_fod.get(0x1001) == "1.1" and t_fod.get(0x1002) == "1"
                and t_dod.get(0x1002) == "10.1"
                and t_f11.get(0x1001) == "1" and t_f11.get(0x1002) == "1"
                and ((not ext.font_giant_va) or (not u1024) or f_fod.get(0x1002) == ext.font_giant_va),
                "Unicorn fmt_power 1.1/1 显示: 1.1/1=%s/%s(小数=%s), 原版1/1=%s/%s（零豆腐块）"
                % (t_fod.get(0x1001), t_fod.get(0x1002), t_dod.get(0x1002), t_f11.get(0x1001), t_f11.get(0x1002)),
            )
            # RF 0xA9 0xFE 遥控接收 + 传统 1/3 档清理 OD11
            if ext.rf_a9_va:
                def run_rfa9(code_r2: int, flags_r3: int, hss_local: int = 0) -> tuple[int, int, int]:
                    ua, _, _ = _make_uc(payload, flash_size=0x00080000)
                    ua.mem_write(EXT_RAM_OD11, b"\x01")
                    ua.mem_write(spec.settings_addr + 1, bytes([hss_local]))
                    ua.reg_write(UC_ARM_REG_R2, code_r2)
                    ua.reg_write(UC_ARM_REG_R3, flags_r3)
                    ua.reg_write(UC_ARM_REG_R5, 0)
                    ua.emu_start(ext.rf_a9_va | 1, ext.rf_a9_va + 4, count=60)
                    return (
                        ua.reg_read(UC_ARM_REG_R2) & 0xFF,
                        ua.mem_read(EXT_RAM_OD11, 1)[0],
                        ua.reg_read(UC_ARM_REG_PC) & ~1,
                    )

                a9_fe = run_rfa9(0xFE, 0x00)       # 非 HSS -> r2=0, OD11=1
                a9_fe_hss = run_rfa9(0xFE, 0x10)   # RF HSS -> r2=0, OD11=0
                a9_norm = run_rfa9(0x50, 0x00)     # 常规功率 -> OD11=0
                check(
                    a9_fe[:2] == (0, 1) and a9_fe_hss[:2] == (0, 0) and a9_norm[:2] == (0x50, 0),
                    "Unicorn RF 0xA9 遥控: 0xFE→(pwr=%d,OD11=%d), HSS+0xFE→(%d,%d), 常规0x50→OD11=%d"
                    % (a9_fe[0], a9_fe[1], a9_fe_hss[0], a9_fe_hss[1], a9_norm[1]),
                )

    # 2) ui_redesign / anti_replay 独立主屏徽标验证（完整保留原版 Mask 图标）
    if (ui or ar) and ext.home_create_img_va:
        u, sent, stk = _make_uc(payload, flash_size=0x00080000)
        sp_c = stk - 16
        u.reg_write(UC_ARM_REG_SP, sp_c)
        u.mem_write(sp_c, struct.pack("<I", 0x08055555))  # 第 5 参: 原版 Mask 图标源
        u.reg_write(UC_ARM_REG_R0, 0x20005000)
        u.reg_write(UC_ARM_REG_R1, 3)
        u.reg_write(UC_ARM_REG_R2, (-0x64) & 0xFFFFFFFF)
        u.reg_write(UC_ARM_REG_R3, 0x0C)
        ui_cap = {"img_src": 0, "font": 0}

        def hui(_uc, addr, _sz, _user):
            if addr == ext.home_create_img_va:
                ui_cap["img_src"] = struct.unpack_from("<I", bytes(_uc.mem_read(_uc.reg_read(UC_ARM_REG_SP), 4)), 0)[0]
                _uc.reg_write(UC_ARM_REG_R0, 0x2000AAAA)  # 原版 Mask 对象
            elif addr == ext.lv_label_create_va:
                _uc.reg_write(UC_ARM_REG_R0, 0x20006666)  # 独立状态栏徽标对象
            elif addr == ext.lv_set_text_font_va:
                ui_cap["font"] = _uc.reg_read(UC_ARM_REG_R1)
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        for stub in (ext.home_create_img_va, ext.lv_label_create_va, ext.lv_set_text_font_va, ext.lv_obj_add_flag_va):
            u.hook_add(UC_HOOK_CODE, hui, begin=stub, end=stub)
        u.emu_start(syms["create_key_badge"] | 1, sent, count=600)
        ret_mask_obj = u.reg_read(UC_ARM_REG_R0)
        lbl_obj = struct.unpack_from("<I", bytes(u.mem_read(EXT_RAM_TKEY_LBL, 4)), 0)[0]

        # 验证 home_badge_refresh 动态渲染 KEY(金) / AR(青) / ATK(红) / 隐藏
        def run_hbr(kmode: int, atk_v: int) -> tuple[str, int, bool]:
            uh, sth, _ = _make_uc(payload, flash_size=0x00080000)
            uh.mem_write(EXT_RAM_TKEY_LBL, struct.pack("<I", 0x20006666))
            uh.mem_write(spec.settings_addr + spec.mask_off, bytes([kmode]))
            uh.mem_write(EXT_RAM_ATK_ALARM, bytes([atk_v]))
            uh.mem_write(ext.mod_on_ram, b"\x01")
            r5_buf = 0x2001C200
            uh.mem_write(r5_buf + ext.href_x_off, struct.pack("<h", -100))
            uh.reg_write(UC_ARM_REG_R5, r5_buf)
            cap = {"txt": "", "col": 0, "hidden": False}

            def hh(_uc, addr, _sz, _user):
                if addr == ext.lv_label_set_text_va:
                    cap["txt"] = _read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                elif addr == ext.lv_set_text_color_va:
                    cap["col"] = _uc.reg_read(UC_ARM_REG_R1) & 0xFFFF
                elif addr == ext.lv_obj_add_flag_va:
                    cap["hidden"] = True
                elif addr == ext.lv_obj_clear_flag_va:
                    cap["hidden"] = False
                _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

            for stub in (ext.lv_label_set_text_va, ext.lv_set_text_color_va,
                         ext.lv_obj_add_flag_va, ext.lv_obj_clear_flag_va, ext.lv_obj_align_va):
                uh.hook_add(UC_HOOK_CODE, hh, begin=stub, end=stub)
            uh.emu_start(syms["home_badge_refresh"] | 1, sth, count=800)
            return cap["txt"], cap["col"], cap["hidden"]

        h0 = run_hbr(0, 0)
        h_ok = (ret_mask_obj == 0x2000AAAA and ui_cap["img_src"] == 0x08055555
                and lbl_obj == 0x20006666 and h0[2] is True)
        if ui:
            h1 = run_hbr(1, 0)
            h_ok = h_ok and (h1 == ("KEY", 0xFEA0, False))
        if ar:
            h2 = run_hbr(2, 0)
            ha = run_hbr(2, 1)
            h_ok = h_ok and (h2 == ("AR", 0x073F, False)) and (ha == ("ATK", 0xF9C6, False))
        check(
            h_ok,
            "Unicorn 主屏状态栏: 原版 Mask 100%% 保留(0x%08X) + 独立徽标(OFF隐藏/KEY金/AR青/ATK红)全通过" % ret_mask_obj,
        )

    # 3) led_flash_mode 完整验证（菜单文本 + mtask 门控 + 触发瞬时恢复目标亮度 + 结束归 0%）
    if led:
        # 菜单中文/英文文本
        def run_mmod(sym_name: str, mode_val: int) -> str:
            u, sent, _ = _make_uc(payload, flash_size=0x00080000)
            u.mem_write(spec.settings_addr + 4, bytes([mode_val]))
            reg_map = {5: UC_ARM_REG_R5, 6: UC_ARM_REG_R6}
            u.reg_write(reg_map[ext.mmod_cn_reg], spec.settings_addr)
            u.emu_start(syms[sym_name] | 1, sent, count=200)
            return _read_cstr(u, u.reg_read(UC_ARM_REG_R2))

        cn2 = run_mmod("mmod_cn_sel", 2)
        en2 = run_mmod("mmod_en_sel", 2)
        check(
            cn2 == "闪光" and en2 == "Flash",
            "Unicorn led_flash_mode 菜单文本: CN=%r, EN=%r（零豆腐块）" % (cn2, en2),
        )

        # mtask 门控：Flash(2) 空闲 -> OFF(1)，触发中(supp>0) -> ON(0)，Inter(1) 空闲 -> ON(0) / 触发 -> OFF(1)
        def run_mgate(mode_val: int, supp_val: int, flashing: int) -> int:
            u, sent, _ = _make_uc(payload, flash_size=0x00080000)
            u.mem_write(spec.settings_addr + 4, bytes([mode_val]))
            u.mem_write(ext.supp_ram, struct.pack("<H", supp_val))
            if ext.mtask_is_bm:
                u.reg_write(UC_ARM_REG_R0, flashing)
                u.reg_write(UC_ARM_REG_R12, supp_val)
                u.emu_start(syms["mtask_gate"] | 1, sent, count=200)
                return u.reg_read(UC_ARM_REG_R0)
            u.reg_write(UC_ARM_REG_R8, ext.supp_ram)
            u.reg_write(UC_ARM_REG_R12, mode_val)
            u.reg_write(UC_ARM_REG_R9, flashing)
            u.emu_start(syms["mtask_gate"] | 1, sent, count=200)
            return u.reg_read(UC_ARM_REG_R8)

        g_fl_idle = run_mgate(2, 0, 0)      # Flash 空闲 -> 1 (OFF 0%)
        g_fl_trig = run_mgate(2, 0x32, 0)   # Flash 触发 -> 0 (ON 目标亮度)
        g_fl_end = run_mgate(2, 0, 0)       # Flash 结束 -> 1 (归 0%)
        g_in_idle = run_mgate(1, 0, 0)      # Inter 空闲 -> 0 (ON)
        g_in_trig = run_mgate(1, 0x32, 0)   # Inter 触发 -> 1 (OFF)
        check(
            g_fl_idle == 1 and g_fl_trig == 0 and g_fl_end == 1 and g_in_idle == 0 and g_in_trig == 1,
            "Unicorn led_flash_mode mtask 门控: Flash(空闲=%d/触发=%d/结束=%d), Inter(空闲=%d/触发=%d)"
            % (g_fl_idle, g_fl_trig, g_fl_end, g_in_idle, g_in_trig),
        )

        # 引闪触发器：Flash 模式下瞬间以目标亮度 75% 调用 spwm 且保留 target_pct=75 不变！
        u, sent, _ = _make_uc(payload, flash_size=0x00080000)
        u.mem_write(ext.mod_on_ram, b"\x01")
        u.mem_write(ext.mod_state_ram + ext.target_pct_off, bytes([75]))
        if not ext.mtask_is_bm:
            u.mem_write(ext.ct_ram, bytes([0x1C + 20]))
        u.reg_write(UC_ARM_REG_R0, 2)       # model_mode = Flash
        spwm_got = [-1, -1]
        poff_called = [False]

        def htr(_uc, addr, _sz, _user):
            if addr == ext.spwm_va:
                spwm_got[:] = [_uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)]
            elif addr == ext.poff_va:
                poff_called[0] = True
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        stubs = [ext.spwm_va, ext.poff_va]
        if ext.led_gpio_fn:
            stubs.append(ext.led_gpio_fn)
        for st in stubs:
            u.hook_add(UC_HOOK_CODE, htr, begin=st, end=st)
        u.emu_start(syms["trig_led_helper"] | 1, sent, count=500)
        supp_after = struct.unpack_from("<H", bytes(u.mem_read(ext.supp_ram, 2)), 0)[0]
        tgt_after = u.mem_read(ext.mod_state_ram + ext.target_pct_off, 1)[0]
        want_spwm = payload[_off(ext.ct_ram) + 75] if ext.mtask_is_bm else 75
        check(
            (not poff_called[0]) and spwm_got[0] == want_spwm and supp_after == 0x32 and tgt_after == 75
            and (ext.mtask_is_bm or spwm_got[1] == 20),
            "Unicorn led_flash_mode 触发瞬时点亮: spwm(%d)==%d, supp=0x%02X, target_pct 保留 %d%%"
            % (spwm_got[0], want_spwm, supp_after, tgt_after),
        )

    # 4) 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 双路径 RF1/RF2 真机器码验证
    nttl = PROII_NTTL_SPECS.get(spec.device_id)
    if nttl is not None:
        def run_proii_rx(fn_va: int, grp: int, key_b: int, val_b: int, init_ttl: int = 0x77, init_brand: int = 2) -> tuple[int, int, bytes]:
            u, sent, _ = _make_uc(payload, flash_size=0x00080000)
            u.mem_write(nttl["grp_s"] + nttl["grp_off"], b"\x00")  # 本灯 Group A (idx 0 -> wire 0x0A)
            if nttl["ttl"]:
                u.mem_write(nttl["ttl"], bytes([init_ttl]))
            if nttl["brand"]:
                u.mem_write(nttl["brand"], bytes([init_brand]))
            u.reg_write(UC_ARM_REG_R0, grp)
            u.reg_write(UC_ARM_REG_R1, key_b)
            u.reg_write(UC_ARM_REG_R2, val_b)
            u.emu_start(fn_va | 1, sent, count=400)
            ttl_v = u.mem_read(nttl["ttl"], 1)[0] if nttl["ttl"] else 0
            br_v = u.mem_read(nttl["brand"], 1)[0] if nttl["brand"] else 0
            return ttl_v, br_v, bytes(u.mem_read(EXT_RAM_NTTL, 4))

        if not ext.mtask_is_bm:
            for name in ("p1_fn", "p2_fn"):
                u, sent, _ = _make_uc(payload, flash_size=0x00080000)
                u.mem_write(nttl["grp_s"] + nttl["grp_off"], bytes([0]))
                u.mem_write(ext.mod_on_ram, bytes([0, 42]))
                u.mem_write(ext.mod_state_ram + ext.target_pct_off, bytes([67]))
                before = u.mem_read(0x20000000, 0x1000)
                good = True
                for group, value, expected in ((11, 53, 42), (10, 101, 42), (10, 18, 28),
                                                (10, 100, 60), (10, 45, 45)):
                    u.reg_write(UC_ARM_REG_R0, group)
                    u.reg_write(UC_ARM_REG_R1, 0xD8)
                    u.reg_write(UC_ARM_REG_R2, value)
                    u.reg_write(UC_ARM_REG_LR, sent | 1)
                    u.emu_start(nttl[name] | 1, sent, count=400)
                    before[ext.ct_ram - 0x20000000] = expected
                    good &= u.mem_read(0x20000000, len(before)) == before
                check(good, f"{name}: D8 group, range, dim and lamp state")
        nttl_ok = True
        for p_fn in (nttl["p1_fn"], nttl["p2_fn"]):
            if nttl["brand"]:
                u, end, _ = _make_uc(payload, flash_size=0x80000)
                u.mem_write(nttl["grp_s"] + nttl["grp_off"], bytes(1))
                u.mem_write(EXT_RAM_NTTL + 5, bytes([0xA5]))
                u.mem_write(nttl["brand"], bytes([2]))
                for group, prop, value in [(10, 0xB9, 0x88)] + [
                    (g, k, 0xAF) for g in (10, 0x50) for k in range(0xE0, 0xE6)
                ]:
                    u.reg_write(UC_ARM_REG_R0, group)
                    u.reg_write(UC_ARM_REG_R1, prop)
                    u.reg_write(UC_ARM_REG_R2, value)
                    u.reg_write(UC_ARM_REG_LR, end | 1)
                    u.emu_start(p_fn | 1, end, count=500)
                check(u.mem_read(nttl["ttl"], 1)[0] == 0x88 and u.mem_read(nttl["brand"], 1)[0] == 2
                      and u.mem_read(EXT_RAM_NTTL, 4) == bytes(4),
                      f"TTL RX 仅标准接收 B9，过滤 E0..E5 {p_fn:#x}")
            # (a) 0xE0 6 品牌 + HSS 会话头
            for hdr in nttl_rx.TEST_BRAND_HDRS + nttl_rx.TEST_BRAND_HDRS_HSS:
                tv, bv, st = run_proii_rx(p_fn, nttl_rx.GRP_ALL, nttl_rx.KEY_HDR, hdr)
                if st[0] != hdr or (nttl["ttl"] and tv != 0x77) or (nttl["brand"] and bv != 2):
                    nttl_ok = False
            # (b) 0xE1..0xE4 线码/遥测安全消费
            for g_b, k_b, v_b in nttl_rx.TEST_TELEMETRY_FRAMES:
                tv, bv, st = run_proii_rx(p_fn, g_b, k_b, v_b)
                if (k_b == nttl_rx.KEY_WIRE and st[1] != v_b) or (nttl["ttl"] and tv != 0x77) or (nttl["brand"] and bv != 2):
                    nttl_ok = False
            # (c) 0xE5 group=0x50 预闪掩码不覆写功率
            tv, bv, st = run_proii_rx(p_fn, nttl_rx.GRP_ALL, nttl_rx.KEY_EFF, nttl_rx.TEST_PREFLASH_MASK)
            if st[2] != nttl_rx.TEST_PREFLASH_MASK or st[3] != 0 or (nttl["ttl"] and tv != 0x77) or (nttl["brand"] and bv != 2):
                nttl_ok = False
            # (d) 0xE5 组不匹配 (Group B = 0x0B) 拦截不写入
            tv, bv, st = run_proii_rx(p_fn, 0x0B, nttl_rx.KEY_EFF, 0xB8)
            if st != b"\x00\x00\x00\x00" or (nttl["ttl"] and tv != 0x77) or (nttl["brand"] and bv != 2):
                nttl_ok = False
            # (e) 0xE5 匹配本灯组 (Group A = 0x0A) 有效能量写入（含 0x58=1/8192 无截断）
            for eff in nttl_rx.TEST_EFF_B0S:
                tv, bv, st = run_proii_rx(p_fn, 0x0A, nttl_rx.KEY_EFF, eff)
                if st[3] != eff:
                    nttl_ok = False
                if nttl["ttl"] and (tv != eff or bv != nttl_rx.STOCK_BRAND_8EV):
                    nttl_ok = False
            # (f) 原版 0xB9 回归兼容（保持原 brand 与 NTTL 状态不动）
            for b9v in nttl_rx.TEST_STOCK_B9_VALS:
                tv, bv, st = run_proii_rx(p_fn, 0x0A, nttl_rx.KEY_STOCK_TTL, b9v, init_brand=2)
                if st != b"\x00\x00\x00\x00":
                    nttl_ok = False
                if nttl["ttl"] and (tv != b9v or bv != 2):
                    nttl_ok = False
        check(
            nttl_ok,
            "Unicorn 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) RF1/RF2 双路径: 6品牌+HSS/遥测/掩码/0xE5(0xB8,0x98,0x58)/0xB9回归全通过%s"
            % ("" if nttl["ttl"] else "（纯手动灯安全消费）"),
        )

    # 5) 安全禁改锚点检查
    for ava, aorig, adesc in ext.untouched_anchors:
        check(
            payload[_off(ava):_off(ava) + len(aorig)] == aorig,
            "安全禁改校验 %s (0x%08X): 原版字节 100%% 未改动" % (adesc, ava),
        )


def _emu_it_sync(
    payload: bytes,
    spec: IT30ProSpec,
    site: SyncSite10,
    ident: int,
    key_mode: int,
    mode_arg: int = 4,
) -> int | None:
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_PC, UC_ARM_REG_LR

    uc, SENTINEL, _ = _make_uc(payload)
    if spec.ext is None:
        uc.mem_write(spec.dist_idx_addr, bytes([5]))
        uc.mem_write(spec.settings_addr + 5, bytes([1 if key_mode else 0]))
    else:
        uc.mem_write(EXT_RAM_KEY_MODE, bytes([key_mode & 0xFF]))

    if site is spec.s1:
        uc.reg_write(UC_ARM_REG_R0, mode_arg)
        uc.reg_write(UC_ARM_REG_R1, 20)
        uc.reg_write(UC_ARM_REG_R2, ident)
    else:
        uc.reg_write(UC_ARM_REG_R0, ident)

    regs: dict[int, int] = {}

    def hook(_uc, addr, _sz, _user):
        if addr == spec.write_reg:
            regs[_uc.reg_read(UC_ARM_REG_R0) & 0xFF] = _uc.reg_read(UC_ARM_REG_R1) & 0xFF
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    stubs = [spec.write_reg, spec.delay_us, spec.cs_wait, spec.strobe, spec.post_fn]
    if site.pre_bl is not None:
        stubs.append(site.pre_bl)
    for stub in stubs:
        uc.hook_add(UC_HOOK_CODE, hook, begin=stub, end=stub)

    uc.emu_start(site.fn | 1, SENTINEL, count=2000)
    if 4 not in regs and 5 not in regs:
        return None
    if 4 not in regs or 5 not in regs:
        raise RuntimeError("同步字写入不完整: %r" % (regs,))
    return (regs[4] << 8) | regs[5]


def _emu_it_poll(
    payload: bytes,
    spec: IT30ProSpec,
    poll_va: int,
    mode_val: int,
    ident: int,
    cached_init: int,
    key_mode: int,
    synced_init: int | None = None,
) -> tuple[bool, int, int, dict[int, int]]:
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_R5,
        UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR,
    )

    uc, _, _ = _make_uc(payload)
    uc.mem_map(0x40000000, 0x00040000)
    STOP_VA = poll_va + 18
    uc.mem_write(spec.rf_state_addr + 1, bytes([10]))  # ch_0based = 10 -> channel 11
    uc.mem_write(spec.rf_state_addr + 3, bytes([ident & 0xFF]))
    uc.mem_write(spec.rf_state_addr + spec.poll_cache_off, bytes([cached_init & 0xFF]))
    uc.mem_write(spec.rf_state_addr + spec.poll_mode_off, bytes([mode_val & 0xFF]))
    if spec.ext is None:
        uc.mem_write(spec.dist_idx_addr, bytes([5]))
        uc.mem_write(spec.settings_addr + 5, bytes([1 if key_mode else 0]))
    else:
        uc.mem_write(EXT_RAM_KEY_MODE, bytes([key_mode & 0xFF]))
    uc.mem_write(EXT_RAM_AR_SYNCED, bytes([(key_mode if synced_init is None else synced_init) & 0xFF]))

    uc.reg_write(UC_ARM_REG_R6 if spec.poll_base_reg == 6 else UC_ARM_REG_R7, spec.rf_state_addr)

    regs: dict[int, int] = {}
    called = [False]
    # 若 write_reg 已被抗重放钩子拦截，则在 write_reg+4 截获经修改后的 r0/r1!
    wr_hook_pt = (spec.write_reg + 4) if (payload[_off(spec.write_reg):_off(spec.write_reg) + 4] != bytes.fromhex("73b50446")) else spec.write_reg

    def hook(_uc, addr, _sz, _user):
        if addr == spec.s2.fn:
            called[0] = True
            return
        if addr == wr_hook_pt:
            if wr_hook_pt == spec.write_reg + 4:
                sp = _uc.reg_read(UC_ARM_REG_SP)
                r0_v, r1_v, r4_v, r5_v, r6_v, lr_v = struct.unpack_from("<6I", bytes(_uc.mem_read(sp, 24)), 0)
                regs[r0_v & 0xFF] = r1_v & 0xFF
                _uc.reg_write(UC_ARM_REG_SP, sp + 24)
                _uc.reg_write(UC_ARM_REG_R4, r4_v)
                _uc.reg_write(UC_ARM_REG_R5, r5_v)
                _uc.reg_write(UC_ARM_REG_R6, r6_v)
                _uc.reg_write(UC_ARM_REG_PC, lr_v)
                return
            regs[_uc.reg_read(UC_ARM_REG_R0) & 0xFF] = _uc.reg_read(UC_ARM_REG_R1) & 0xFF
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook, begin=spec.s2.fn, end=spec.s2.fn)
    stubs = {wr_hook_pt, spec.delay_us, spec.cs_wait, spec.strobe, spec.post_fn}
    # 在 set_ch 内也短桩所有除 write_reg/cave_ar_setch 之外的辅助调用 (delay/cs/spi)
    if spec.ext and spec.ext.set_ch_va:
        for off_d in range(0, 0x58, 2):
            va_t = spec.ext.set_ch_va + off_d
            h1, h2 = struct.unpack_from("<HH", payload, _off(va_t))
            if (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) in (0xD000, 0x9000):
                s = (h1 >> 10) & 1; j1 = (h2 >> 13) & 1; j2 = (h2 >> 11) & 1
                imm = (s << 24) | ((~(j1 ^ s) & 1) << 23) | ((~(j2 ^ s) & 1) << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
                if s:
                    imm -= 1 << 25
                tgt = (va_t + 4 + imm) & 0xFFFFFFFF
                if off_d != 0x0E and tgt != spec.write_reg:
                    stubs.add(tgt)
    for stub in stubs:
        uc.hook_add(UC_HOOK_CODE, hook, begin=stub, end=stub)

    uc.emu_start(poll_va | 1, STOP_VA, count=4000)
    new_cache = uc.mem_read(spec.rf_state_addr + spec.poll_cache_off, 1)[0]
    sync16 = ((regs[4] << 8) | regs[5]) if (4 in regs and 5 in regs) else -1
    return called[0], sync16, new_cache, regs


def _emu_it_pa_setter(payload: bytes, spec: IT30ProSpec, dist_val: int) -> int:
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC, UC_ARM_REG_LR

    uc, SENTINEL, _ = _make_uc(payload)
    uc.mem_write(spec.rf_state_addr + 4, b"\x02")
    uc.mem_write(spec.rf_state_addr + 5, b"\x0f")
    uc.reg_write(UC_ARM_REG_R0, dist_val)

    pa_val = [-1]

    def hook(_uc, addr, _sz, _user):
        if addr == spec.write_reg and (_uc.reg_read(UC_ARM_REG_R0) & 0xFF) == 0x3E:
            pa_val[0] = _uc.reg_read(UC_ARM_REG_R1) & 0xFF
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    for stub in (spec.write_reg, spec.delay_us, spec.cs_wait, spec.strobe, spec.post_fn):
        uc.hook_add(UC_HOOK_CODE, hook, begin=stub, end=stub)

    uc.emu_start(spec.pa_setter_fn | 1, SENTINEL, count=2000)
    return pa_val[0]


def _emu_it32_pogo(payload: bytes, spec: IT30ProSpec, ident: int, key_mode: int) -> int:
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_LR

    assert spec.pogo_id_va is not None and spec.id_ram_addr is not None
    uc, _, _ = _make_uc(payload)
    STOP_VA = spec.pogo_id_va + 4
    uc.mem_write(spec.id_ram_addr, bytes([ident & 0xFF]))
    if spec.ext is None:
        uc.mem_write(spec.dist_idx_addr, bytes([5]))
        uc.mem_write(spec.settings_addr + 5, bytes([1 if key_mode else 0]))
    else:
        uc.mem_write(EXT_RAM_KEY_MODE, bytes([key_mode & 0xFF]))
    uc.reg_write(UC_ARM_REG_LR, STOP_VA | 1)
    uc.reg_write(UC_ARM_REG_R1, 0x12345678)
    uc.reg_write(UC_ARM_REG_R2, 0x87654321)

    uc.emu_start(spec.pogo_id_va | 1, STOP_VA, count=500)
    if uc.reg_read(UC_ARM_REG_R1) != 0x12345678 or uc.reg_read(UC_ARM_REG_R2) != 0x87654321:
        raise RuntimeError("cave_pogo 破坏了 r1/r2")
    return uc.reg_read(UC_ARM_REG_R0) & 0xFF


def _emu_x5_sub(payload: bytes, sub: X5SubSpec, id_byte: int) -> int:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC,
        UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_CPSR,
    )

    SENTINEL = 0x20003000
    sub_img = payload[sub.file_off:sub.file_off + sub.sub_len]
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x00020000)
    uc.mem_map(0x20000000, 0x00004000)
    uc.mem_write(sub.sub_base, sub_img)
    uc.mem_write(SENTINEL, b"\xfe\xe7")
    uc.reg_write(UC_ARM_REG_SP, 0x20002800)
    uc.reg_write(UC_ARM_REG_LR, SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.reg_write(UC_ARM_REG_R0, id_byte & 0xFF)

    regs: dict[int, int] = {}

    def hook(_uc, addr, _sz, _user):
        if addr == sub.div_va:
            n = _uc.reg_read(UC_ARM_REG_R0)
            d = _uc.reg_read(UC_ARM_REG_R1)
            _uc.reg_write(UC_ARM_REG_R0, (n // d) if d else 0)
            _uc.reg_write(UC_ARM_REG_R1, (n % d) if d else 0)
        elif addr == sub.write_reg_va:
            regs[_uc.reg_read(UC_ARM_REG_R0) & 0xFF] = _uc.reg_read(UC_ARM_REG_R1) & 0xFF
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    for stub in (sub.div_va, sub.write_reg_va, sub.delay_va):
        uc.hook_add(UC_HOOK_CODE, hook, begin=stub, end=stub)

    uc.emu_start(sub.fn_va | 1, SENTINEL, count=2000)
    if 4 not in regs or 5 not in regs:
        raise RuntimeError("X5 %s 未捕获到 SYNC1/SYNC0 写入: %r" % (sub.name, regs))
    return (regs[4] << 8) | regs[5]


def _verify_it_ext(
    payload: bytes,
    spec: IT30ProSpec,
    key: int,
    opts: dict,
    syms: dict[str, int],
    check,
) -> None:
    """Unicorn 2.1.4 全功能真机模拟验证 iT30Pro / iT32 全部增强功能。"""
    ext = spec.ext
    if ext is None:
        return
    u1024 = bool(opts.get("unlock_1024", False))
    od11 = bool(opts.get("overdrive_11", False))
    ui = bool(opts.get("ui_redesign", False))
    touch = bool(opts.get("touch_ui", False))
    ar = bool(opts.get("anti_replay", False)) and bool(ext.set_ch_va)
    tx_id = int(opts.get("tx_id", 0)) & 0x03
    is_it32 = ext.car_n_items < 0
    add_shoot = spec.device_id == "it32_wz" or (
        spec.device_id.startswith("it30pro") and not opts.get("tx_gr_scroll")
    )

    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
        UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR,
    )

    # 0) 启动零初始化 (96 B) + 版本号 V9.1.2 + 原版 Trigger Dist (pa_cbz) 未占用
    u, sent, _ = _make_uc(payload)
    u.mem_write(EXT_RAM_BASE, b"\x55" * EXT_RAM_SIZE)
    u.emu_start(syms["boot_init"] | 1, 0x0800C188, count=300)
    check(bytes(u.mem_read(EXT_RAM_BASE, EXT_RAM_SIZE)) == bytes(EXT_RAM_SIZE),
          "Unicorn 启动清零 EXT_RAM_BASE (%d B) 通过" % EXT_RAM_SIZE)
    if ext.ver_en_va and ext.ver_cn_va:
        ven = payload[_off(ext.ver_en_va):_off(ext.ver_en_va) + 17].split(b"\x00", 1)[0].decode("utf-8")
        vcn = payload[_off(ext.ver_cn_va):_off(ext.ver_cn_va) + 22].split(b"\x00", 1)[0].decode("utf-8")
        check(ven == "Version: V9.1.2" and vcn == "固件版本: V9.1.2",
              "版本号品牌化校验: EN=%r CN=%r（G3 内嵌名保持原版）" % (ven, vcn))

    # 0b) 真实 LVGL 28 B 回退字库 + FONT_33 像素宽度 + FONT_GRP20 字模验证（0 豆腐块！）
    if ext.lv_get_glyph_dsc_va and ext.font_menu24_va:
        uf, sf, _ = _make_uc(payload)

        def query_glyph(font_va: int, ch: str) -> tuple[bool, int, int]:
            uf.mem_write(0x2001D000, bytes(32))
            uf.reg_write(UC_ARM_REG_R0, font_va)
            uf.reg_write(UC_ARM_REG_R1, 0x2001D000)
            uf.reg_write(UC_ARM_REG_R2, ord(ch))
            uf.reg_write(UC_ARM_REG_R3, 0)
            uf.reg_write(UC_ARM_REG_LR, sf | 1)
            uf.emu_start(ext.lv_get_glyph_dsc_va | 1, sf, count=8000)
            ok = (uf.reg_read(UC_ARM_REG_R0) & 0xFF) != 0
            adv_w, bw, bh = struct.unpack_from("<HHH", bytes(uf.mem_read(0x2001D004, 6)), 0)
            return ok, adv_w, bw

        menu_chars = "KEY模式: 关开抗重放隐藏光控HideOptOFFONAR-"
        if add_shoot:
            menu_chars += "Shoot: ONEALL"
            check(all(query_glyph(ext.font17_va, c)[0] for c in "SHT"), "SHT 磁贴字形")
        miss_m = [c for c in menu_chars if not query_glyph(ext.font_menu24_va, c)[0]]
        # A successful lookup alone is insufficient. Using an 8-byte record
        # in a large-font build can return success with an 8291 px advance.
        fb_va = syms.get("it_fb_font", 0)
        bmp_ok = bool(fb_va)
        if fb_va:
            fb_end = fb_va + len(_build_lvgl_fallback_font_28(fb_va, ext))
            for cp, adv16, w, h, x, y, ink in _IT_FB_GLYPHS:
                found, _, _ = query_glyph(fb_va, chr(cp))
                metrics = struct.unpack("<IHHHhhB", uf.mem_read(0x2001D000, 15))
                bmp_ok &= found and metrics == (fb_va, (adv16 + 8) // 16, w, h, x, y, 1)
                uf.reg_write(UC_ARM_REG_R0, fb_va)
                uf.reg_write(UC_ARM_REG_R1, cp)
                uf.reg_write(UC_ARM_REG_LR, sf | 1)
                uf.emu_start(ext.lv_get_bitmap_fmt_va | 1, sf, count=8000)
                ptr = uf.reg_read(UC_ARM_REG_R0)
                bmp_ok &= fb_va <= ptr <= fb_end - len(ink) and uf.mem_read(ptr, len(ink)) == ink
        w1024 = sum(query_glyph(ext.font_33_va, c)[1] for c in "1024")
        miss_grp = [c for c in "0123456789ABCDEF" if not query_glyph(ext.font_grp20_va, c)[0]]
        check(
            (not miss_m) and bmp_ok and (60 <= w1024 <= 115) and (not miss_grp),
            "Unicorn LVGL 真字库校验: MENU24+回退(缺=%d, 位图=%s) FONT_33('1024'=%dpx防溢屏) GRP20(缺=%d)"
            % (len(miss_m), bmp_ok, w1024, len(miss_grp)),
        )

    # 1) step_M_power + M_pulse + Vcap + fmt_MTX/fmt_RX (含 FONT_33 缩字与 dec_font 切换) + RF 0xA9 TX/RX
    if u1024 or od11:
        def run_step(direction: int, cur_pwr: int, step: int, old_od: int, hss: int = 0) -> tuple[int, int]:
            uc, st, _ = _make_uc(payload)
            uc.mem_write(EXT_RAM_OD11, bytes([old_od]))
            uc.mem_write(ext.hss_ram, bytes([hss]))
            uc.reg_write(UC_ARM_REG_R0, direction)
            uc.reg_write(UC_ARM_REG_R1, cur_pwr)
            uc.reg_write(UC_ARM_REG_R2, step)
            uc.emu_start(ext.step_m_va | 1, st, count=500)
            return uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.mem_read(EXT_RAM_OD11, 1)[0]

        s1 = run_step(0, 1, 1, 0)
        s2 = run_step(0, 0, 1, 0)
        s3 = run_step(1, 0, 1, 1)
        s4 = run_step(1, 0, 1, 0)
        s_c = run_step(0, 10, 10, 0)
        s_3 = run_step(0, 3, 3, 0)
        s_h = run_step(0, 0, 1, 0, hss=1)
        s_lo = run_step(1, 0x63, 1, 0)
        s_lo3 = run_step(1, 0x61, 3, 0)
        if od11:
            check(
                s1 == (0, 0) and s2 == (0, 1) and s3 == (0, 0) and s4 == (1, 0)
                and s_c == (0, 0) and s_3 == (0, 0) and s_h == (0, 0),
                "Unicorn step_M_power 严格阶梯: (1,0)->%r->%r->%r->%r, 1.0/0.3档->%r/%r, HSS->%r"
                % (s1, s2, s3, s4, s_c, s_3, s_h),
            )
        if u1024:
            check(s_lo == (0x64, 0) and s_lo3 == (0x64, 0),
                  "Unicorn step_M_power 下探 1/1024: 0.1档->0x%02X, 1/3档->0x%02X" % (s_lo[0], s_lo3[0]))

        def run_mp(mpwr: int, od_val: int, hss: int = 0) -> int:
            uc, st, _ = _make_uc(payload)
            tbl = 0x20008000
            uc.mem_write(tbl, struct.pack("<81H", *([25] * 80 + [3000])))
            uc.mem_write(EXT_RAM_OD11, bytes([od_val]))
            uc.mem_write(ext.hss_ram, bytes([hss]))
            uc.reg_write(UC_ARM_REG_R0, tbl)
            uc.reg_write(UC_ARM_REG_R1, (0x50 - mpwr) & 0xFF)
            uc.emu_start(syms["mp_core"] | 1, st, count=500)
            return uc.reg_read(UC_ARM_REG_R0) & 0xFFFF

        p_1_1 = run_mp(0x00, 0)
        p_od = run_mp(0x00, 1)
        p_od_hss = run_mp(0x00, 1, hss=1)
        p_512 = run_mp(0x5A, 0)
        p_1024 = run_mp(0x64, 0)
        if u1024:
            check(
                p_1024 == ext.low20_pulses[0] and p_1024 < p_512 < 25,
                "Unicorn M_pulse 安全单调低脉宽: 1/1024=%d < 1/512=%d < 1/256=25" % (p_1024, p_512),
            )
        if od11:
            check(
                p_1_1 == 3000 and p_od == 4800 and p_od_hss == 3000,
                "Unicorn M_pulse 1.1/1: 1/1=%d, 1.1/1=%d (1.60x), HSS禁满放=%d" % (p_1_1, p_od, p_od_hss),
            )

            def run_vc(val: int, od_val: int) -> tuple[int, bool]:
                uc, st, _ = _make_uc(payload)
                uc.mem_write(EXT_RAM_OD11, bytes([od_val]))
                uc.reg_write(UC_ARM_REG_R0, val)
                uc.reg_write(UC_ARM_REG_LR, st | 1)
                uc.emu_start(ext.vcap_clamp_va | 1, ext.vcap_clamp_va + 14, count=300)
                lr_ok = (uc.reg_read(UC_ARM_REG_LR) == (st | 1))
                return uc.reg_read(UC_ARM_REG_R0 if ext.vcap_clamp_dst_reg == 0 else UC_ARM_REG_R1) & 0xFFFF, lr_ok

            vc0, lr0 = run_vc(7000, 0)
            vc1, lr1 = run_vc(7000, 1)
            vc2, lr2 = run_vc(12000, 1)
            check(
                vc0 == 0x157C and vc1 == 7000 and vc2 == 0x2328 and lr0 and lr1 and lr2,
                "Unicorn Vcap 钳位 (叶安全 B.W, LR完好): 正常=5500, 1.1/1(7000->7000, 上限 9000)",
            )

        # fmt_MTX + fmt_RX 显示验证（含 FONT_33 动态缩字与 lbl_num 切 dec_font_va 零豆腐块）
        def run_fmt(is_rx: bool, pwr: int, od_val: int, dec_flag: int) -> tuple[dict[int, str], dict[int, int]]:
            uc, _st, _ = _make_uc(payload)
            uc.mem_write(EXT_RAM_OD11, bytes([od_val]))
            uc.mem_write(ext.hss_ram, b"\x00")
            uc.mem_write(spec.settings_addr + ext.dec_flag_off, bytes([dec_flag]))
            uc.reg_write(UC_ARM_REG_R0, pwr)
            uc.reg_write(UC_ARM_REG_R4, 0x2001)  # lbl_main
            if is_rx:
                uc.reg_write(UC_ARM_REG_R6, 0x2002)  # lbl_num
                uc.reg_write(UC_ARM_REG_R5, 0x2003)  # lbl_slash
                uc.reg_write(UC_ARM_REG_R8, 0x2004)  # lbl_dec
                uc.reg_write(UC_ARM_REG_R1, 0x20005000)
            else:
                uc.reg_write(UC_ARM_REG_R7, 0x2002)
                uc.reg_write(UC_ARM_REG_R5, 0x2003)
                uc.reg_write(UC_ARM_REG_R6, 0x2004)
            texts: dict[int, str] = {}
            fonts: dict[int, int] = {}

            def hf(_uc, addr, _sz, _user):
                if addr == ext.lv_label_set_text_va:
                    texts[_uc.reg_read(UC_ARM_REG_R0)] = _read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                elif addr == ext.lv_label_set_text_fmt_va:
                    fmt_s = _read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                    arg2 = _uc.reg_read(UC_ARM_REG_R2)
                    texts[_uc.reg_read(UC_ARM_REG_R0)] = (fmt_s % arg2) if "%d" in fmt_s else fmt_s
                elif addr == ext.lv_set_text_font_va:
                    fonts[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1)
                _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

            for stub in (ext.lv_label_set_text_va, ext.lv_label_set_text_fmt_va, ext.lv_set_text_font_va):
                uc.hook_add(UC_HOOK_CODE, hf, begin=stub, end=stub)
            uc.emu_start(
                (syms["cave_fmt_rx"] if is_rx else syms["cave_fmt_mtx"]) | 1,
                ext.rx_done_va if is_rx else ext.mtx_done_va,
                count=1200,
            )
            return texts, fonts

        if u1024:
            tf, fm = run_fmt(False, 0x64, 0, 0)
            td, _ = run_fmt(False, 0x64, 0, 1)
            rf, fr = run_fmt(True, 0x64, 0, 0)
            check(
                tf.get(0x2002) == "1" and tf.get(0x2003) == "/" and tf.get(0x2001) == "1024"
                and td.get(0x2001) == "0.0" and rf.get(0x2001) == "1024"
                and fm.get(0x2001) == ext.font_33_va and fr.get(0x2001) == ext.font_33_va,
                "Unicorn fmt_MTX & fmt_RX 1/1024: MTX=%s/%s(F33) RX=%s/%s(F33) 小数=%s（防越界零豆腐块）"
                % (tf.get(0x2002), tf.get(0x2001), rf.get(0x2002), rf.get(0x2001), td.get(0x2001)),
            )
        if od11:
            tf, fm = run_fmt(False, 0x00, 1, 0)
            td, _ = run_fmt(False, 0x00, 1, 1)
            rf, fr = run_fmt(True, 0x00, 1, 0)
            check(
                tf.get(0x2002) == "1.1" and tf.get(0x2001) == "1" and td.get(0x2001) == "10.1"
                and rf.get(0x2002) == "1.1" and rf.get(0x2001) == "1"
                and fm.get(0x2002) == ext.mtx_dec_font_va and fr.get(0x2002) == ext.rx_dec_font_va,
                "Unicorn fmt_MTX & fmt_RX 1.1/1: MTX=1.1/1(dec_font) RX=1.1/1(dec_font) 小数=10.1（零豆腐块）",
            )

        # RF 0xA9 RX 接收 (0x64 / 0xFE / 正常 / HSS) + Master TX send_a9 (0xFE)
        if ext.a9_rx_entry_va:
            def run_a9_rx(rf_val: int, hss_byte: int = 0) -> tuple[int, int]:
                uc, _st, _ = _make_uc(payload)
                uc.mem_write(EXT_RAM_OD11, b"\x01")  # 预置 1 测试清零
                uc.mem_write(0x20009000, bytes(8))
                uc.mem_write(0x20009010, bytes([hss_byte]))
                uc.reg_write(UC_ARM_REG_R0, 0)
                uc.reg_write(UC_ARM_REG_R1, 0x20009000)
                uc.reg_write(UC_ARM_REG_R2, rf_val)
                uc.reg_write(UC_ARM_REG_R3, 0x20009010)
                uc.emu_start(syms["cave_a9_rx"] | 1, ext.a9_rx_entry_va + 12, count=200)
                return uc.mem_read(0x20009000, 1)[0], uc.mem_read(EXT_RAM_OD11, 1)[0]

            r_fe = run_a9_rx(0xFE, 0)
            r_fe_hss = run_a9_rx(0xFE, 0x10)
            r_64 = run_a9_rx(0x64, 0)
            r_00 = run_a9_rx(0x00, 0)
            check(
                ((r_fe == (0, 1) and r_fe_hss == (0, 0)) if od11 else (r_fe[1] == 0 and r_fe_hss[1] == 0))
                and r_64 == (0x64, 0) and r_00 == (0, 0),
                "Unicorn RF 0xA9 RX: 0xFE->%r, HSS+0xFE->%r, 0x64->%r, 0x00->%r"
                % (r_fe, r_fe_hss, r_64, r_00),
            )
        if od11 and ext.send_a9_vas:
            sva = ext.send_a9_vas[0]
            uc, _st, _ = _make_uc(payload)
            uc.mem_write(EXT_RAM_OD11, b"\x01")
            uc.reg_write(UC_ARM_REG_R0, 0x50)
            uc.reg_write(UC_ARM_REG_R1, 0xBC)
            uc.reg_write(UC_ARM_REG_R2, 0x00)
            uc.emu_start((sva + 0x0C) | 1, sva + 0x10, count=200)
            tx_fe = uc.reg_read(UC_ARM_REG_R2) & 0xFF
            uc.mem_write(EXT_RAM_OD11, b"\x00")
            uc.reg_write(UC_ARM_REG_R2, 0x00)
            uc.emu_start((sva + 0x0C) | 1, sva + 0x10, count=200)
            tx_00 = uc.reg_read(UC_ARM_REG_R2) & 0xFF
            check(tx_fe == 0xFE and tx_00 == 0x00,
                  "Unicorn Master TX send_a9 (叶安全): OD11=1->0x%02X, OD11=0->0x%02X" % (tx_fe, tx_00))

    # 2) 16 分组拨轮循环 + 安全 rx_grp_ram 钳位 + wire_ram 读取
    if ext.grp_upd_chk_va:
        wire_ram = spec.rf_state_addr + 2
        uc, st, _ = _make_uc(payload)
        uc.mem_write(wire_ram, b"\x0A")  # Group A
        if ext.brand_off_ram:
            uc.mem_write(ext.brand_off_ram, b"\x01")
        seq_inc = []
        slots_ok = True
        for _ in range(16):
            uc.emu_start(ext.grp_dial_inc_va | 1, ext.grp_dial_inc_ret_va, count=300)
            w = uc.mem_read(wire_ram, 1)[0]
            s_val = uc.mem_read(ext.rx_grp_ram, 1)[0]
            pers = uc.mem_read(spec.settings_addr + 0x16, 1)[0]
            seq_inc.append(w)
            lo_b = 0 if ext.rx_grp_base == 0 else 1
            if not (lo_b <= s_val <= lo_b + 3 and pers == w):
                slots_ok = False
        # 再验证逆时针从 A(0x0A) -> 9(0x09)
        uc.emu_start(ext.grp_dial_dec_va | 1, ext.grp_dial_dec_ret_va, count=300)
        w_dec = uc.mem_read(wire_ram, 1)[0]
        # 验证 cave_grp_load_wire 读取 wire_ram (0x09)
        uc.reg_write(UC_ARM_REG_LR, st | 1)
        uc.emu_start(syms["cave_grp_load_wire"] | 1, st, count=100)
        r4_w = uc.reg_read(UC_ARM_REG_R4) & 0xFF
        want_inc = [(0x0A + i + 1) & 0x0F for i in range(16)]
        check(
            seq_inc == want_inc and w_dec == 0x09 and r4_w == 0x09 and slots_ok,
            "Unicorn 16 分组 (0..9, A..F): 完整16步闭环, A-1=0x%02X, rx_grp安全零越界=%s" % (w_dec, slots_ok),
        )

    # 3) EEPROM 持久化 pack -> unpack -> load -> factory_reset（零占 Trigger Dist，保留 Sony/iT32 bit0）
    if ext.eep_pack_tail_va:
        uc, st, _ = _make_uc(payload)
        eep_buf = 0x2000A000
        uc.mem_write(eep_buf, bytes(0x54))
        if add_shoot:
            uc.mem_write(EXT_RAM_SHOOT, bytes([1]))
        uc.mem_write(EXT_RAM_KEY_MODE, bytes([2 if ar else 1]))
        uc.mem_write(EXT_RAM_OPT_HIDE, b"\x01")
        uc.reg_write(UC_ARM_REG_R0, eep_buf)
        uc.reg_write(UC_ARM_REG_R1, 0x01)  # 模拟原版 bit0 = 1
        uc.reg_write(UC_ARM_REG_LR, st | 1)
        uc.emu_start(ext.eep_pack_tail_va | 1, st, count=300)
        packed_4f = uc.mem_read(eep_buf + 0x4F, 1)[0]
        # 清空 RAM 后执行 eep_unpack 验证还原
        if add_shoot:
            uc.mem_write(EXT_RAM_SHOOT, bytes([0]))
        uc.mem_write(EXT_RAM_KEY_MODE, b"\x00\x00")
        if is_it32:
            sp_u = 0x2001D800
            uc.mem_write(sp_u, struct.pack("<4I", 0, 0, 0, st | 1))
            uc.reg_write(UC_ARM_REG_SP, sp_u)
            uc.reg_write(UC_ARM_REG_R0, spec.settings_addr)
            uc.reg_write(UC_ARM_REG_R4, eep_buf)
            uc.emu_start(ext.eep_unpack_va | 1, st, count=300)
            fac_low = uc.mem_read(spec.settings_addr + 0x1A, 1)[0]
        else:
            uc.reg_write(UC_ARM_REG_R0, eep_buf)
            uc.emu_start(ext.eep_unpack_va | 1, ext.eep_unpack_va + 4, count=300)
            fac_low = uc.reg_read(UC_ARM_REG_R0) & 0xFF
        km_rest = uc.mem_read(EXT_RAM_KEY_MODE, 1)[0]
        oh_rest = uc.mem_read(EXT_RAM_OPT_HIDE, 1)[0]
        if add_shoot:
            check(uc.mem_read(EXT_RAM_SHOOT, 1)[0] == 1, "SHT 断电恢复 ALL")
        # 验证 eep_load_pop 在 OPT_HIDE=1 时强制关停光控 S1/S2
        uc.mem_write(ext.photocell_ram, b"\x02")
        pc_off_v = 2 if is_it32 else ext.photocell_car_idx
        if is_it32:
            uc.mem_write(ext.photocell_idx_ram, bytes([pc_off_v]))
        uc.mem_write(spec.settings_addr + pc_off_v, b"\x02")
        sp_l = 0x2001D700
        uc.mem_write(sp_l, struct.pack("<10I", *([0] * 9 + [st | 1])))
        uc.reg_write(UC_ARM_REG_SP, sp_l)
        # The Gr startup path also restores the mask and builds the live slots.
        uc.emu_start(ext.eep_load_pop_va | 1, st, count=8000 if opts.get("tx_gr_scroll") else 300)
        if opts.get("tx_gr_scroll"):
            check(
                uc.reg_read(UC_ARM_REG_PC) == st and uc.reg_read(UC_ARM_REG_SP) == sp_l + 40,
                "Unicorn TX Gr 启动恢复后返回原调用栈",
            )
        pc_after_load = (uc.mem_read(ext.photocell_ram, 1)[0], uc.mem_read(spec.settings_addr + pc_off_v, 1)[0])
        # 验证 factory_reset 清零全部扩展标志
        sp_f = 0x2001D600
        n_pop = 9 if ext.fac_rst_pop_orig4 == bytes.fromhex("bde8f08f") else 8
        uc.mem_write(sp_f, struct.pack("<%dI" % n_pop, *([0] * (n_pop - 1) + [st | 1])))
        uc.reg_write(UC_ARM_REG_SP, sp_f)
        # The single-group controls also clear their session-only settings.
        uc.emu_start(ext.fac_rst_pop_va | 1, st, count=1600 if opts.get("tx_gr_scroll") else 300)
        if opts.get("tx_gr_scroll"):
            check(
                uc.reg_read(UC_ARM_REG_PC) == st and uc.reg_read(UC_ARM_REG_SP) == sp_f + 4 * n_pop,
                "Unicorn TX Gr 恢复出厂后返回原调用栈",
            )
        rst_ok = bytes(uc.mem_read(EXT_RAM_KEY_MODE, 2)) == b"\x00\x00"
        if add_shoot:
            rst_ok &= uc.mem_read(EXT_RAM_SHOOT, 1)[0] == 0
        want_km = 2 if ar else 1
        check(
            km_rest == want_km and oh_rest == 1 and (fac_low == 1 if ext.eep_slot_nibble else True)
            and pc_after_load == (0, 0) and rst_ok,
            "Unicorn EEPROM 持久化/恢复出厂: buf[4F]=0x%02X -> (KEY=%d, OPT=%d, 原版位=%d), 关光控=%r, 复位清零=%s"
            % (packed_4f, km_rest, oh_rest, fac_low, pc_after_load, rst_ok),
        )

    # 4) Settings 轮播：新磁贴的位置、居中点击、标题与存盘
    if ext.car_before_spacer_va:
        uc, st, _ = _make_uc(payload)
        page_ptr = 0x2000B000
        car_ptr = 0x2000B200
        ui_ptr = 0x2000B300
        pc_tile = 0x2000B400
        spacer_ptr = 0x2000B500
        uc.mem_write(page_ptr + ext.car_cont_off, struct.pack("<I", car_ptr))
        uc.mem_write(page_ptr + ext.car_spacer_off, struct.pack("<I", spacer_ptr))
        uc.mem_write(ext.car_title_ui_ram, struct.pack("<I", ui_ptr))
        n_val = 12 if is_it32 else ext.car_n_items
        lang_off = 9 if is_it32 else ext.lang_off
        if is_it32:
            uc.mem_write(ext.car_cnt_ram, bytes([n_val]))
            uc.mem_write(ext.photocell_idx_ram, b"\x02")
            uc.mem_write(ext.lang_idx_ram, b"\x09")
        uc.mem_write(ext.car_title_settings_ram + lang_off, b"\x00")  # CN
        uc.mem_write(EXT_RAM_KEY_MODE, b"\x00")
        uc.mem_write(EXT_RAM_OPT_HIDE, b"\x00")

        tile_seq = [0x2000B600]
        aligned: dict[int, int] = {}
        flags_added: list[tuple[int, int]] = []
        flags_cleared: list[tuple[int, int]] = []
        title_text = [""]
        tile_lbls: dict[int, str] = {}
        tile_bg: dict[int, int] = {}

        def h_car(_uc, addr, _sz, _user):
            if addr == ext.car_create_tile_va:
                t = tile_seq[0]
                tile_seq[0] += 0x40
                _uc.mem_write(page_ptr + ext.car_spacer_off, struct.pack("<I", t))
                _uc.mem_write(page_ptr + ext.car_tile_lbl_off, struct.pack("<I", t + 0x10))
            elif addr == ext.lv_set_bg_color_va:
                tile_bg[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1)
            elif addr == ext.lv_obj_align_va:
                aligned[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R2)
            elif addr == ext.lv_obj_get_child_va:
                _uc.reg_write(UC_ARM_REG_R0, pc_tile)
            elif addr == ext.lv_obj_add_flag_va:
                flags_added.append((_uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
            elif addr == ext.lv_obj_clear_flag_va:
                flags_cleared.append((_uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
            elif addr == ext.lv_label_set_text_va:
                obj = _uc.reg_read(UC_ARM_REG_R0)
                txt = _read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                if obj == ui_ptr:
                    title_text[0] = txt
                else:
                    tile_lbls[obj] = txt
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        for stub in (ext.car_create_tile_va, ext.lv_set_bg_color_va,
                     ext.lv_set_text_font_va, ext.lv_label_set_text_va, ext.lv_obj_align_va,
                     ext.lv_obj_get_child_va, ext.lv_obj_add_flag_va, ext.lv_obj_clear_flag_va):
            uc.hook_add(UC_HOOK_CODE, h_car, begin=stub, end=stub)

        # 4a) 创建 KEY + OPT 磁贴
        uc.reg_write(UC_ARM_REG_R4 if ext.car_page_reg == 4 else UC_ARM_REG_R5, page_ptr)
        uc.reg_write(UC_ARM_REG_LR, st | 1)
        uc.emu_start(syms["cave_car_add_tiles"] | 1, st, count=2000)
        t_key = struct.unpack_from("<I", bytes(uc.mem_read(EXT_RAM_TILE_KEY, 4)), 0)[0]
        t_opt = struct.unpack_from("<I", bytes(uc.mem_read(EXT_RAM_TILE_OPT, 4)), 0)[0]
        # Exercise the device converter, then check RGB565 at the LVGL boundary.
        check(tile_bg.get(t_key) == 0xCC40 and tile_bg.get(t_opt) == 0x1BCB,
              "Settings KEY / OPT RGB565: %r" % tile_bg)
        # 恢复 spacer ptr 并运行 layout
        uc.mem_write(page_ptr + ext.car_spacer_off, struct.pack("<I", spacer_ptr))
        uc.mem_write(ext.cur_setting_ram, bytes([n_val]))
        uc.reg_write(UC_ARM_REG_R4 if ext.car_page_reg == 4 else UC_ARM_REG_R5, page_ptr)
        uc.reg_write(UC_ARM_REG_LR, st | 1)
        uc.emu_start(syms["cave_car_after_layout"] | 1, st, count=2000)
        title_cn0 = title_text[0]
        # 4b) 居中点击 KEY 磁贴 (0->1->2) 与 OPT 磁贴 (0->1)
        uc.reg_write(UC_ARM_REG_R0, n_val)
        uc.reg_write(UC_ARM_REG_R6, page_ptr)
        uc.emu_start(syms["cave_car_click_same"] | 1, ext.car_click_done_va, count=2000)
        km1, t_cn1 = uc.mem_read(EXT_RAM_KEY_MODE, 1)[0], title_text[0]
        uc.reg_write(UC_ARM_REG_R0, n_val)
        uc.emu_start(syms["cave_car_click_same"] | 1, ext.car_click_done_va, count=2000)
        km2, t_cn2 = uc.mem_read(EXT_RAM_KEY_MODE, 1)[0], title_text[0]
        # 点击 OPT 磁贴 -> 开启隐藏光控
        uc.mem_write(ext.photocell_ram, b"\x02")
        uc.mem_write(ext.cur_setting_ram, bytes([n_val + 1]))
        uc.reg_write(UC_ARM_REG_R0, n_val + 1)
        uc.emu_start(syms["cave_car_click_same"] | 1, ext.car_click_done_va, count=2000)
        oh1, t_opt_cn1 = uc.mem_read(EXT_RAM_OPT_HIDE, 1)[0], title_text[0]
        pc_zeroed = uc.mem_read(ext.photocell_ram, 1)[0] == 0
        eep_dirty = uc.mem_read(ext.eep_ctrl_ram + ext.eep_dirty_off, 1)[0] == 1
        # 以原版光控标题为语言基准，防止扩展项和测试同时把中英文写反。
        def read_title(index: int, lang: int) -> str:
            uc.mem_write(ext.car_title_settings_ram + lang_off, bytes([lang]))
            uc.mem_write(ext.cur_setting_ram, bytes([index]))
            title_text[0] = ""
            uc.reg_write(UC_ARM_REG_LR, st | 1)
            uc.emu_start(ext.car_title_fn_va | 1, st, count=2000)
            return title_text[0]

        pc_idx = uc.mem_read(ext.photocell_idx_ram, 1)[0] if is_it32 else ext.photocell_car_idx
        stock_titles = (read_title(pc_idx, 0), read_title(pc_idx, 1))
        check(stock_titles == ("光控引闪", "Photocell"), "原版光控中英文顺序: %r" % (stock_titles,))
        t_opt_en1 = read_title(n_val + 1, 1)
        t_key_en = read_title(n_val, 1)
        uc.mem_write(EXT_RAM_OPT_HIDE, bytes([0]))
        off_titles = (read_title(n_val + 1, 1), read_title(n_val + 1, 0))
        want_km2 = 2 if ar else 0
        want_t2 = "KEY模式: 抗重放" if ar else "KEY模式: 关"
        check(
            t_key != 0 and t_opt != 0 and tile_lbls.get(t_key + 0x10) == "KEY" and tile_lbls.get(t_opt + 0x10) == "OPT"
            and aligned.get(t_key) == 128 + n_val * 118 and aligned.get(t_opt) == 128 + (n_val + 1) * 118
            and aligned.get(spacer_ptr) == 128 + (n_val + 2 + int(add_shoot)) * 118
            and title_cn0 == "KEY模式: 关" and km1 == 1 and t_cn1 == "KEY模式: 开"
            and km2 == want_km2 and t_cn2 == want_t2
            and t_key_en == ("KEY: AR-ON" if ar else "KEY: OFF")
            and off_titles == ("Hide Opt: OFF", "隐藏光控: 关")
            and oh1 == 1 and t_opt_cn1 == "隐藏光控: 开" and t_opt_en1 == "Hide Opt: ON"
            and pc_zeroed and eep_dirty and (pc_tile, 1) in flags_added,
            "Unicorn Settings 轮播: KEY=%r->%r->%r, 隐藏光控=%r/%r(清S1/S2+隐藏磁贴+存盘)"
            % (title_cn0, t_cn1, t_cn2, t_opt_cn1, t_opt_en1),
        )

        if add_shoot:
            tile = struct.unpack("<I", uc.mem_read(EXT_RAM_TILE_SHOOT, 4))[0]
            index = n_val + 2
            ok = tile_lbls.get(tile + 0x10) == "SHT" and aligned.get(tile) == 128 + index * 118
            uc.reg_write(UC_ARM_REG_R4, tile)
            # Non-iT32 dispatch branches here with NE set on unmatched native tiles.
            if not is_it32:
                from unicorn.arm_const import UC_ARM_REG_APSR
                uc.reg_write(UC_ARM_REG_APSR, 0)
            uc.emu_start(ext.car_click_miss_va | 1, ext.car_click_match_va, count=200)
            ok &= uc.reg_read(UC_ARM_REG_R0) == index
            for lang, v, label in ((0, 1, "Shoot: ALL"), (1, 0, "Shoot: ONE")):
                read_title(index, lang)
                uc.mem_write(ext.eep_ctrl_ram + ext.eep_dirty_off, bytes([0]))
                uc.reg_write(UC_ARM_REG_R0, index)
                uc.emu_start(ext.car_click_same_va | 1, ext.car_click_done_va, count=2000)
                ok &= title_text[0] == label and uc.mem_read(EXT_RAM_SHOOT, 1)[0] == v
                ok &= uc.mem_read(ext.eep_ctrl_ram + ext.eep_dirty_off, 1)[0] == 1
                ok &= uc.mem_read(EXT_RAM_KEY_MODE, 2) == bytes([want_km2, 0])
            check(ok, "SHT 磁贴点击、标题、独立存盘 ONE -> ALL -> ONE")

    # 5) 抗重放 3 层防御真机校验 (write_reg + set_ch 频偏 + 0x1A 拦截 + 12B RX 验签/重放/KeeLoq + 12B TX 打包)
    if ar:
        uc, st, _ = _make_uc(payload)
        uc.mem_write(EXT_RAM_KEY_MODE, b"\x02")
        uc.mem_write(spec.rf_state_addr + 1, bytes([10]))  # ch_0based=10 -> ch=11
        uc.mem_write(spec.rf_state_addr + 3, bytes([37]))  # rf_id=37

        # 5a) write_reg 拦截 PKTLEN(4->12, 1->12), PKTCTRL0(0x00->0x40)
        wr_cap: dict[int, int] = {}

        def h_wr(_uc, addr, _sz, _user):
            if addr == spec.write_reg + 4:
                sp = _uc.reg_read(UC_ARM_REG_SP)
                r0_v, r1_v, r4_v, r5_v, r6_v, lr_v = struct.unpack_from("<6I", bytes(_uc.mem_read(sp, 24)), 0)
                wr_cap[r0_v & 0xFF] = r1_v & 0xFF
                _uc.reg_write(UC_ARM_REG_SP, sp + 24)
                _uc.reg_write(UC_ARM_REG_R4, r4_v)
                _uc.reg_write(UC_ARM_REG_R5, r5_v)
                _uc.reg_write(UC_ARM_REG_R6, r6_v)
                _uc.reg_write(UC_ARM_REG_PC, lr_v)

        uc.hook_add(UC_HOOK_CODE, h_wr, begin=spec.write_reg + 4, end=spec.write_reg + 4)
        for rg, vl in ((0x06, 4), (0x08, 0x00), (0x13, 0x22)):
            uc.reg_write(UC_ARM_REG_R0, rg)
            uc.reg_write(UC_ARM_REG_R1, vl)
            uc.reg_write(UC_ARM_REG_LR, st | 1)
            uc.emu_start(spec.write_reg | 1, st, count=300)
        # 5b) set_ch 24 位密钥频偏
        uc.reg_write(UC_ARM_REG_R4, 10)
        uc.reg_write(UC_ARM_REG_LR, st | 1)
        uc.emu_start(syms["cave_ar_setch"] | 1, st, count=500)
        f_base = (payload[_off(ext.ftbl_f2) + 10] << 16) | (payload[_off(ext.ftbl_f1) + 10] << 8) | payload[_off(ext.ftbl_f0) + 10]
        f_want = (f_base + antireplay.derive_cc2500_freq_delta(key)) & 0xFFFFFF
        f_got = (wr_cap.get(0x0D, 0) << 16) | (wr_cap.get(0x0E, 0) << 8) | wr_cap.get(0x0F, 0)
        # 5c) 0x1A 盲闪拦截
        uc.mem_write(0x2000C000, b"\x1A")
        uc.reg_write(UC_ARM_REG_R7, 0x2000C000)
        uc.reg_write(UC_ARM_REG_LR, st | 1)
        uc.emu_start(syms["cave_ar_1a"] | 1, st, count=200)
        r0_1a = uc.reg_read(UC_ARM_REG_R0) & 0xFF
        check(
            wr_cap.get(0x06) == 12 and wr_cap.get(0x08) == 0x40 and wr_cap.get(0x13) == 0x42
            and f_got == f_want and r0_1a == 0,
            "Unicorn 抗重放物理层: PKTLEN=%d, PKTCTRL0=0x%02X, MDMCFG1=0x%02X(8B前导), FREQ=0x%06X(含频偏), 0x1A盲闪屏蔽=%s"
            % (wr_cap.get(0x06, 0), wr_cap.get(0x08, 0), wr_cap.get(0x13, 0), f_got, r0_1a == 0),
        )

        # 5d) TX 12 B SPECK-64/128 加密打包 -> antireplay.unpack_secure_frame 互验
        tx_orig = 0x2000C100
        tx_pay = bytes([0xA9, 0x50, 0xBC, 0xFE])
        uc.mem_write(tx_orig, tx_pay)
        uc.mem_write(EXT_RAM_AR_TX_CTR, struct.pack("<I", 99))
        uc.reg_write(UC_ARM_REG_R0, tx_orig)
        uc.reg_write(UC_ARM_REG_LR, st | 1)
        uc.emu_start(syms["ar_tx_pack_core"] | 1, st, count=6000)
        tx_ptr = uc.reg_read(UC_ARM_REG_R0)
        tx_len = uc.reg_read(UC_ARM_REG_R1) & 0xFF
        tx_frame = bytes(uc.mem_read(tx_ptr, 12))
        unp = antireplay.unpack_secure_frame(key, tx_frame, channel=11, rf_id=37)
        check(
            tx_len == 12 and unp.get("ok") and unp.get("payload4") == tx_pay
            and unp.get("ctr") == 100 and unp.get("tx_id") == tx_id,
            "Unicorn 抗重放 TX 12B SPECK 加密: len=%d ctr=%s tx_id=%s 载荷还原=%s"
            % (tx_len, unp.get("ctr"), unp.get("tx_id"),
               unp["payload4"].hex() if unp.get("payload4") else None),
        )

        # 5d2) TX_2B ([0xD5, 0x19] 引闪触发) 12B SPECK 打包 + TX_1B_D5 门控验证
        if "cave_tx2_prep" in syms:
            tx2_buf = 0x2000C120
            uc.mem_write(tx2_buf, bytes([0xD5, 0x19, 0xAA, 0xBB]))  # 故意放入脏尾字节验证零填充
            uc.mem_write(EXT_RAM_KEY_MODE, b"\x02")
            uc.reg_write(UC_ARM_REG_R5, tx2_buf)
            uc.reg_write(UC_ARM_REG_R6, 0)
            uc.reg_write(UC_ARM_REG_R4, 0)
            uc.reg_write(UC_ARM_REG_LR, st | 1)
            uc.emu_start(syms["cave_tx2_prep"] | 1, st, count=6000)
            t2_ptr = uc.reg_read(UC_ARM_REG_R5)
            t2_len = uc.reg_read(UC_ARM_REG_R6) & 0xFF
            t2_cmd = uc.reg_read(UC_ARM_REG_R4) & 0xFF
            t2_fr = bytes(uc.mem_read(t2_ptr, 12))
            unp2 = antireplay.unpack_secure_frame(key, t2_fr, channel=11, rf_id=37)
            # 非 AR (KEY_MODE=1) 直通 2B 原版行为
            uc.mem_write(EXT_RAM_KEY_MODE, b"\x01")
            uc.reg_write(UC_ARM_REG_R5, tx2_buf)
            uc.reg_write(UC_ARM_REG_R6, 0)
            uc.reg_write(UC_ARM_REG_R4, 0)
            uc.reg_write(UC_ARM_REG_LR, st | 1)
            uc.emu_start(syms["cave_tx2_prep"] | 1, st, count=500)
            t2_off_ok = (
                uc.reg_read(UC_ARM_REG_R5) == tx2_buf
                and (uc.reg_read(UC_ARM_REG_R6) & 0xFF) == 2
                and (uc.reg_read(UC_ARM_REG_R4) & 0xFF) == 0x7F
            )
            uc.mem_write(EXT_RAM_KEY_MODE, b"\x02")
            check(
                t2_len == 12 and t2_cmd == 0x7F and unp2.get("ok")
                and unp2.get("payload4") == bytes([0xD5, 0x19, 0x00, 0x00])
                and unp2.get("ctr") == 101 and t2_off_ok,
                "Unicorn 抗重放 TX_2B (0xD5 0x19 引闪触发): AR->12B SPECK 零填充还原=%s ctr=%s, 非AR直通2B=%s"
                % (unp2["payload4"].hex() if unp2.get("payload4") else None, unp2.get("ctr"), t2_off_ok),
            )
        if "cave_tx1_guard" in syms and "tx1_entry_va" in syms:
            tx1_va = syms["tx1_entry_va"]
            uc.mem_write(EXT_RAM_KEY_MODE, b"\x02")
            uc.reg_write(UC_ARM_REG_LR, st | 1)
            uc.emu_start(tx1_va | 1, st, count=200)
            tx1_ar_skip = (uc.reg_read(UC_ARM_REG_PC) == st)
            uc.mem_write(EXT_RAM_KEY_MODE, b"\x01")
            uc.reg_write(UC_ARM_REG_LR, st | 1)
            uc.emu_start(tx1_va | 1, tx1_va + 4, count=200)
            tx1_norm_ok = (uc.reg_read(UC_ARM_REG_PC) == tx1_va + 4 and (uc.reg_read(UC_ARM_REG_R1) & 0xFF) == 1)
            uc.mem_write(EXT_RAM_KEY_MODE, b"\x02")
            check(
                tx1_ar_skip and tx1_norm_ok,
                "Unicorn TX_1B_D5 半按预装门控: AR模式安全跳过=%s(回落TX_2B), 非AR正常执行=%s"
                % (tx1_ar_skip, tx1_norm_ok),
            )

        # 5e) RX 12 B SPECK-64/128 解密 + 重放拦截 ATK + KeeLoq 双帧重同步
        rx_fifo = bytearray()
        rx_pos = [0]

        def h_spirx(_uc, addr, _sz, _user):
            if addr == ext.spi_rx_va:
                b = rx_fifo[rx_pos[0]] if rx_pos[0] < len(rx_fifo) else 0
                rx_pos[0] += 1
                _uc.reg_write(UC_ARM_REG_R0, b)
                _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, h_spirx, begin=ext.spi_rx_va, end=ext.spi_rx_va)
        rx_out = 0x2000C200

        def run_rx_frame(fr: bytes) -> tuple[bytes, int]:
            rx_fifo[:] = fr
            rx_pos[0] = 0
            uc.mem_write(rx_out, b"\xEE" * 4)
            uc.reg_write(UC_ARM_REG_R6, rx_out)
            uc.reg_write(UC_ARM_REG_LR, st | 1)
            uc.emu_start(syms["cave_ar_rx_burst"] | 1, st, count=10000)
            return bytes(uc.mem_read(rx_out, 4)), uc.mem_read(EXT_RAM_ATK_ALARM, 1)[0]

        uc.mem_write(EXT_RAM_AR_LAST_CTR, bytes(32))
        f1 = antireplay.pack_secure_frame(key, tx_pay, 100, tx_id=tx_id, channel=11, rf_id=37)
        o1, atk1 = run_rx_frame(f1)
        o_rep, atk_rep = run_rx_frame(f1)  # 原包重放 -> 拦截 + ATK=1!
        f_j1 = antireplay.pack_secure_frame(key, tx_pay, 5200, tx_id=tx_id, channel=11, rf_id=37)
        f_j2 = antireplay.pack_secure_frame(key, tx_pay, 5201, tx_id=tx_id, channel=11, rf_id=37)
        o_j1, _ = run_rx_frame(f_j1)       # KeeLoq 第1帧挂起
        o_j2, atk_j2 = run_rx_frame(f_j2)  # KeeLoq 第2帧连续重同步通过并清 ATK!
        check(
            o1 == tx_pay and atk1 == 0
            and o_rep == b"\x00\x00\x00\x00" and atk_rep == 1
            and o_j1 == b"\x00\x00\x00\x00" and o_j2 == tx_pay and atk_j2 == 0,
            "Unicorn 抗重放 RX 12B SPECK: 首帧通过, 重放拦截(ATK=%d), KeeLoq双帧重同步通过(ATK=%d)"
            % (atk_rep, atk_j2),
        )

    # 0c) 静态反汇编守卫：严防 lv_obj_add_flag_va (orrs 0x4320) 与 lv_obj_clear_flag_va (bics 0x43A0) 颠倒
    if ext.lv_obj_add_flag_va and ext.lv_obj_clear_flag_va:
        af_off = _off(ext.lv_obj_add_flag_va)
        cf_off = _off(ext.lv_obj_clear_flag_va)
        af_chunk = payload[af_off:af_off + 64]
        cf_chunk = payload[cf_off:cf_off + 64]
        af_ok = (b"\x20\x43" in af_chunk) and (b"\xa0\x43" not in af_chunk)
        cf_ok = (b"\xa0\x43" in cf_chunk) and (b"\x20\x43" not in cf_chunk)
        check(
            af_ok and cf_ok,
            "LVGL 标志函数机器码校验: add_flag(0x%08X)=orrs(%s) clear_flag(0x%08X)=bics(%s)"
            % (ext.lv_obj_add_flag_va, af_ok, ext.lv_obj_clear_flag_va, cf_ok),
        )

    # 6) ui_redesign & touch_ui: 状态栏 KEY(金)/AR(青)/ATK(红)/STD(灰) + 触屏循环切换 + TX16 分组圆角胶囊与防切屏 UAF
    if ui or touch or ar:
        is_it30pro = (not is_it32) and spec.device_id.startswith("it30pro")
        tx16_info = (
            {k[5:]: v for k, v in syms.items() if k.startswith("tx16_")}
            if "tx16_ui_struct_va" in syms and not opts.get("tx_gr_scroll")
            else None
        )
        lv_is_valid_va = syms.get("lv_is_valid_va", 0) or _detect_lv_obj_is_valid_va(payload)
        uc, st, _ = _make_uc(payload)
        uc.mem_write(EXT_RAM_KEY_MODE, b"\x00")
        uc.mem_write(EXT_RAM_ATK_ALARM, b"\x00")
        uc.mem_write(ext.mode_ram, b"\x01")
        uc.mem_write(EXT_RAM_OD11, b"\x01")
        uc.mem_write(TX16_RAM_BASE, bytes(0x60))
        uc.mem_write(TX16_RAM_LBL, struct.pack("<I", 0xDEADBEEF))  # 预置脏值验证 cave_sbar_wrap 清零

        next_obj = [0x20007000]
        valid_objs: set[int] = set()
        lbl_texts: dict[int, str] = {}
        lbl_colors: dict[int, int] = {}
        lbl_fonts: dict[int, int] = {}
        lbl_flags: dict[int, list[int]] = {}
        lbl_styles: dict[tuple[int, int], int] = {}
        align_to_calls: list[tuple[int, int, int, int, int]] = []
        ev_cbs: dict[int, int] = {}
        lv_calls = [0]
        tx_refreshes = [0]

        style_stubs = {
            ext.lv_set_bg_color_va: 0x20,
            ext.lv_set_bg_color_va + 24: 0x21,
            ext.lv_set_bg_color_va + 232: 0x11,
            ext.lv_set_bg_color_va + 242: 0x12,
            ext.lv_set_bg_color_va + 252: 0x13,
            ext.lv_set_bg_color_va + 262: 0x10,
            ext.lv_set_bg_color_va + 272: 0x0B,
        } if is_it30pro else {}
        align_to_va = (ext.lv_obj_align_va + 0x1C) if is_it30pro else 0
        tx_ref_va = tx16_info["tx_refresh_va"] if tx16_info else 0

        def h_ui(_uc, addr, _sz, _user):
            if addr == lv_is_valid_va:
                obj = _uc.reg_read(UC_ARM_REG_R0)
                _uc.reg_write(UC_ARM_REG_R0, 1 if obj in valid_objs else 0)
            elif addr == ext.sbar_va:
                pass
            elif addr == tx_ref_va and tx_ref_va:
                tx_refreshes[0] += 1
            elif addr == ext.lv_label_create_va:
                obj = next_obj[0]
                next_obj[0] += 0x100
                valid_objs.add(obj)
                _uc.reg_write(UC_ARM_REG_R0, obj)
                lv_calls[0] += 1
            elif addr == ext.lv_set_text_font_va:
                lbl_fonts[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1)
                lv_calls[0] += 1
            elif addr == ext.lv_set_text_color_va:
                lbl_colors[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1)
                lv_calls[0] += 1
            elif addr == ext.lv_label_set_text_va:
                lbl_texts[_uc.reg_read(UC_ARM_REG_R0)] = _read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                lv_calls[0] += 1
            elif addr == ext.lv_obj_add_flag_va:
                obj = _uc.reg_read(UC_ARM_REG_R0)
                lbl_flags.setdefault(obj, []).append(_uc.reg_read(UC_ARM_REG_R1))
                lv_calls[0] += 1
            elif addr == ext.lv_obj_add_event_cb_va:
                ev_cbs[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1) & ~1
                lv_calls[0] += 1
            elif addr == ext.lv_event_get_code_va:
                _uc.reg_write(UC_ARM_REG_R0, 7)
            elif addr == align_to_va and align_to_va:
                sp = _uc.reg_read(UC_ARM_REG_SP)
                y_ofs = struct.unpack_from("<i", bytes(_uc.mem_read(sp, 4)), 0)[0]
                align_to_calls.append((
                    _uc.reg_read(UC_ARM_REG_R0),
                    _uc.reg_read(UC_ARM_REG_R1),
                    _uc.reg_read(UC_ARM_REG_R2),
                    _uc.reg_read(UC_ARM_REG_R3),
                    y_ofs,
                ))
                lv_calls[0] += 1
            elif addr in style_stubs:
                lbl_styles[(_uc.reg_read(UC_ARM_REG_R0), style_stubs[addr])] = _uc.reg_read(UC_ARM_REG_R1)
                lv_calls[0] += 1
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        stubs = [
            ext.sbar_va, ext.lv_label_create_va, ext.lv_set_text_font_va,
            ext.lv_set_text_color_va, ext.lv_label_set_text_va, ext.lv_obj_align_va,
            ext.lv_obj_add_flag_va, ext.lv_obj_add_event_cb_va, ext.lv_event_get_code_va,
        ]
        if lv_is_valid_va:
            stubs.append(lv_is_valid_va)
        if align_to_va:
            stubs.append(align_to_va)
        if tx_ref_va:
            stubs.append(tx_ref_va)
        stubs.extend(style_stubs.keys())
        for stub in set(stubs):
            uc.hook_add(UC_HOOK_CODE, h_ui, begin=stub, end=stub)

        # 6a) 本地闪光 / RX 屏 cave_sbar_wrap: 清零 TX16_RAM_LBL，绝不访问 TX 卡片
        uc.reg_write(UC_ARM_REG_R0, 0x20006000)
        uc.reg_write(UC_ARM_REG_LR, st | 1)
        uc.emu_start(syms["cave_sbar_wrap"] | 1, st, count=2000)
        key_obj = struct.unpack_from("<I", bytes(uc.mem_read(EXT_RAM_TKEY_LBL, 4)), 0)[0]
        tx_lbl_local = struct.unpack_from("<I", bytes(uc.mem_read(TX16_RAM_LBL, 4)), 0)[0]
        check(
            key_obj == 0x20007000 and lbl_fonts.get(key_obj) == ext.font17_va
            and (tx_lbl_local == 0 if tx16_info else True)
            and (2 in lbl_flags.get(key_obj, []) if touch else True),
            "Unicorn 状态栏 KEY 徽标创建: obj=0x%08X font17=0x%08X 初始=%r CLICKABLE=%s 本地屏清TX胶囊=%s"
            % (key_obj, lbl_fonts.get(key_obj, 0), lbl_texts.get(key_obj),
               2 in lbl_flags.get(key_obj, []), tx_lbl_local == 0),
        )

        if touch:
            mode_obj = struct.unpack_from("<I", bytes(uc.mem_read(EXT_RAM_TMODE_LBL, 4)), 0)[0]
            check(lbl_colors.get(mode_obj) == 0x06BF, "Mode badge RGB565")
            steps = []
            for _ in range(3 if ar else 2):
                uc.reg_write(UC_ARM_REG_LR, st | 1)
                uc.reg_write(UC_ARM_REG_R0, 0x20009000)
                uc.emu_start(ev_cbs[key_obj] | 1, st, count=1000)
                steps.append((uc.mem_read(EXT_RAM_KEY_MODE, 1)[0], lbl_texts.get(key_obj), lbl_colors.get(key_obj)))
            want_steps = (
                [(1, "KEY", 0xFEA0), (2, "AR", 0x073F), (0, "STD", 0x8410)]
                if ar else [(1, "KEY", 0xFEA0), (0, "STD", 0x8410)]
            )
            check(steps == want_steps, "Unicorn touch_ui 点击 KEY 胶囊: %r" % (steps,))
            # 模拟 ATK 红字告警
            uc.mem_write(EXT_RAM_ATK_ALARM, b"\x01")
            uc.reg_write(UC_ARM_REG_LR, st | 1)
            uc.emu_start(syms["refresh_key_lbl"] | 1, st, count=500)
            check(lbl_texts.get(key_obj) == "ATK" and lbl_colors.get(key_obj) == 0xF904,
                  "Unicorn 状态栏 ATK 红色告警: text=%r RGB565=0x%04X" % (lbl_texts.get(key_obj), lbl_colors.get(key_obj, 0)))

            m_seq = []
            for _ in range(3):
                uc.reg_write(UC_ARM_REG_LR, st | 1)
                uc.reg_write(UC_ARM_REG_R0, 0x20009000)
                uc.emu_start(ev_cbs[mode_obj] | 1, st, count=1000)
                m_seq.append((uc.mem_read(ext.mode_ram, 1)[0], lbl_texts.get(mode_obj), uc.mem_read(EXT_RAM_OD11, 1)[0]))
            check(
                m_seq == [(2, "MULTI", 0), (0, "TTL", 0), (1, "M", 0)],
                "Unicorn touch_ui 点击模式胶囊: M -> %r -> %r -> %r（离M自动清OD11）" % tuple(m_seq),
            )
        else:
            uc.mem_write(EXT_RAM_KEY_MODE, b"\x01")
            uc.reg_write(UC_ARM_REG_LR, st | 1)
            uc.emu_start(syms["refresh_key_lbl"] | 1, st, count=500)
            check(
                lbl_texts.get(key_obj) == "KEY" and lbl_colors.get(key_obj) == 0xFEA0,
                "Unicorn 状态栏 KEY ON 显示: text=%r RGB565=0x%04X" % (lbl_texts.get(key_obj), lbl_colors.get(key_obj, 0)),
            )

        # 6b) 切屏销毁悬空指针防 UAF 验证：对象从 valid_objs 移除后，refresh_key/mode/tx16 必须 0 次 LVGL 写入
        if lv_is_valid_va:
            saved_valid = set(valid_objs)
            valid_objs.clear()
            before_uaf = lv_calls[0]
            uc.reg_write(UC_ARM_REG_LR, st | 1)
            uc.emu_start(syms["refresh_key_lbl"] | 1, st, count=500)
            if touch:
                uc.reg_write(UC_ARM_REG_LR, st | 1)
                uc.emu_start(syms["refresh_mode_lbl"] | 1, st, count=500)
            if tx16_info and "refresh_tx16_labels" in syms:
                uc.mem_write(TX16_RAM_LBL, struct.pack("<I", 0x20007900))
                uc.mem_write(tx16_info["ui_struct_va"] + 0x34, struct.pack("<4I", 0x20007A00, 0x20007B00, 0x20007C00, 0x20007D00))
                uc.reg_write(UC_ARM_REG_LR, st | 1)
                uc.emu_start(syms["refresh_tx16_labels"] | 1, st, count=1000)
            uaf_calls = lv_calls[0] - before_uaf
            valid_objs.update(saved_valid)
            check(
                uaf_calls == 0,
                "Unicorn 跨屏销毁悬空指针防 UAF (lv_obj_is_valid=0): 零非法 LVGL 写操作 (calls=%d)" % uaf_calls,
            )

        # 6c) iT30Pro TX 主控屏 cave_sbar_wrap_tx + 圆角胶囊 + 24px 居中重对齐 + 16 组全翻页闭环与 RF 映射
        if tx16_info and "cave_sbar_wrap_tx" in syms:
            tx_is_c = (ext.rx_grp_base == 0)
            tx_n_slots = 4 if tx_is_c else 3
            tx_slot0 = 0 if tx_is_c else 1
            tx_n_banks = 4 if tx_is_c else 6
            ui_st = tx16_info["ui_struct_va"]
            card_pills = [0x20008100 + i * 0x20 for i in range(4)]
            card_lbls = [0x20008200 + i * 0x20 for i in range(4)]
            valid_objs.update(card_pills)
            valid_objs.update(card_lbls)
            uc.mem_write(ui_st + 0x14, struct.pack("<4I", *card_pills))
            uc.mem_write(ui_st + 0x34, struct.pack("<4I", *card_lbls))
            uc.mem_write(TX16_RAM_BASE, bytes(0x60))
            align_to_calls.clear()
            uc.reg_write(UC_ARM_REG_R0, 0x20006100)
            uc.reg_write(UC_ARM_REG_LR, st | 1)
            uc.emu_start(syms["cave_sbar_wrap_tx"] | 1, st, count=4000)
            tx_lbl = struct.unpack_from("<I", bytes(uc.mem_read(TX16_RAM_LBL, 4)), 0)[0]
            want_font = ext.font_menu24_va or ext.font_grp20_va
            init_cards = [lbl_texts.get(card_lbls[tx_slot0 + r]) for r in range(tx_n_slots)]
            init_fonts_ok = all(lbl_fonts.get(card_lbls[tx_slot0 + r]) == want_font for r in range(tx_n_slots))
            init_align_ok = (
                len(align_to_calls) == tx_n_slots
                and all(
                    align_to_calls[r] == (card_lbls[tx_slot0 + r], card_pills[tx_slot0 + r], 9, 0, -3)
                    for r in range(tx_n_slots)
                )
            )
            pill_styled = (
                tx_lbl != 0
                and 2 in lbl_flags.get(tx_lbl, [])
                and lbl_styles.get((tx_lbl, 0x21)) == 0xFF
                and lbl_styles.get((tx_lbl, 0x0B)) == 6
            )
            # 模拟连续点击圆角分组胶囊走完所有分组页回到原点
            bank_seq = [(lbl_texts.get(tx_lbl), tuple(init_cards))]
            uc.mem_write(tx16_info["grp_mode_ram"] + tx_slot0, bytes([1] * tx_n_slots))
            uc.mem_write(tx16_info["grp_mpwr_ram"] + tx_slot0, bytes([0x28] * tx_n_slots))
            align_each_ok = True
            for _ in range(tx_n_banks):
                align_to_calls.clear()
                uc.reg_write(UC_ARM_REG_LR, st | 1)
                uc.reg_write(UC_ARM_REG_R0, 0x20009000)
                uc.emu_start(ev_cbs[tx_lbl] | 1, st, count=3000)
                if len(align_to_calls) != tx_n_slots:
                    align_each_ok = False
                bank_seq.append((
                    lbl_texts.get(tx_lbl),
                    tuple(lbl_texts.get(card_lbls[tx_slot0 + r]) for r in range(tx_n_slots)),
                ))
            # 验证切回 bank 0 后原版 RAM 中的 M 模式与 0x28 功率完整还原
            restored_mode = uc.mem_read(tx16_info["grp_mode_ram"] + tx_slot0, 1)[0]
            restored_pwr = uc.mem_read(tx16_info["grp_mpwr_ram"] + tx_slot0, 1)[0]
            # 验证 cave_tx16_send_prop 在各 bank 下动态映射到全部 16 线组号 (0x0A..0x0F, 0x00..0x09)
            tx_buf = 0x20009200
            uc.mem_write(tx_buf, b"\xA9\x00\x00\x00")
            wires_seen: set[int] = set()
            for bk in range(tx_n_banks):
                uc.mem_write(TX16_RAM_BANK, bytes([bk]))
                for r in range(tx_n_slots):
                    uc.reg_write(UC_ARM_REG_R0, tx_slot0 + r)
                    uc.reg_write(UC_ARM_REG_R3, tx_buf)
                    uc.emu_start(syms["cave_tx16_send_prop"] | 1, tx16_info["send_prop_ret_va"], count=200)
                    wires_seen.add(uc.mem_read(tx_buf + 1, 1)[0])
            want_banks = (
                ["A-D", "E-1", "2-5", "6-9", "A-D"]
                if tx_is_c else ["A-C", "D-F", "0-2", "3-5", "6-8", "9-B", "A-C"]
            )
            check(
                pill_styled and init_fonts_ok and init_align_ok and align_each_ok
                and [b[0] for b in bank_seq] == want_banks
                and restored_mode == 1 and restored_pwr == 0x28
                and wires_seen == set(range(16)) and tx_refreshes[0] == tx_n_banks,
                "Unicorn TX16 全 16 组圆角胶囊与对齐闭环: 翻页=%s, 24px+居中对齐=%s, 16组RF映射=%d/16"
                % ("->".join(want_banks), init_fonts_ok and init_align_ok and align_each_ok, len(wires_seen)),
            )

            # 6d) 验证 cave_drw_tail 置顶全部顶栏胶囊（解除下拉抽屉点击遮挡）
            if "cave_drw_tail" in syms:
                drw_info_v = _detect_it30_drawer_hook(payload, ext)
                if drw_info_v is None:
                    # payload 已打补丁，直接从 sig_mv 找 lv_obj_move_to_index
                    sig_mv = bytes.fromhex("70b506460c00")
                    mv_va_v = 0
                    p_mv = 0
                    while True:
                        k_mv = payload.find(sig_mv, p_mv)
                        if k_mv < 0:
                            break
                        if payload[k_mv + 7] == 0xD5:
                            mv_va_v = BASE + k_mv
                            break
                        p_mv = k_mv + 2
                else:
                    mv_va_v = drw_info_v["lv_obj_move_to_index_va"]
                mv_calls: list[tuple[int, int]] = []
                if mv_va_v:
                    def h_mv(_uc, _addr, _sz, _u):
                        mv_calls.append((_uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
                        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
                    uc.hook_add(UC_HOOK_CODE, h_mv, begin=mv_va_v, end=mv_va_v)
                    uc.reg_write(UC_ARM_REG_R0, 0x20006200)
                    uc.reg_write(UC_ARM_REG_R1, 0x0800ED91)
                    uc.reg_write(UC_ARM_REG_R2, 0)
                    uc.reg_write(UC_ARM_REG_R3, 0)
                    uc.reg_write(UC_ARM_REG_LR, st | 1)
                    uc.emu_start(syms["cave_drw_tail"] | 1, st, count=2000)
                tx_key_obj = struct.unpack_from("<I", bytes(uc.mem_read(EXT_RAM_TKEY_LBL, 4)), 0)[0]
                tx_mode_obj = struct.unpack_from("<I", bytes(uc.mem_read(EXT_RAM_TMODE_LBL, 4)), 0)[0]
                want_fg = [(tx_key_obj, 0xFFFFFFFF), (tx_mode_obj, 0xFFFFFFFF), (tx_lbl, 0xFFFFFFFF)] if touch else [(tx_key_obj, 0xFFFFFFFF), (tx_lbl, 0xFFFFFFFF)]
                check(
                    mv_calls == want_fg,
                    "Unicorn 抽屉尾置顶顶栏胶囊 (防点击遮挡): move_to_index(-1) 调用 %d/%d 个胶囊"
                    % (len(mv_calls), len(want_fg)),
                )

            # 6e) 验证 send_prop(0x50, 0xB1, 2) 全体关闭后立即自动补发非当前页活跃组 (M/TTL 全 16 组引闪闭环)
            uc_rf, st_rf, _ = _make_uc(payload)
            rf_pkts: list[tuple[int, int, int]] = []
            # 直接读 send_prop 里的 tx_buf 字面量
            sp_off = _off(tx16_info["send_prop_fn_va"])
            ldr_hw = struct.unpack_from("<H", payload, sp_off + 18)[0]  # ldr r3, [pc, #imm]
            lit_ea = (((tx16_info["send_prop_fn_va"] + 18 + 4) & ~3) + ((ldr_hw & 0xFF) << 2))
            tx_buf_va = struct.unpack_from("<I", payload, _off(lit_ea))[0]
            tx4_va = tx16_info["send_prop_tx4_va"]

            def h_rf(_uc, addr, _sz, _u):
                if addr == tx4_va:
                    b = bytes(_uc.mem_read(tx_buf_va, 4))
                    rf_pkts.append((b[1], b[2], b[3]))
                _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

            for stub in (tx4_va, spec.delay_us):
                uc_rf.hook_add(UC_HOOK_CODE, h_rf, begin=stub, end=stub)
            # 预设：当前在 Bank 0，但 Bank 1 (D=idx3 M 0x32, E=idx4 TTL 0x1B) 和 Bank 2 (0=idx6 M 0x64) 均已开启
            uc_rf.mem_write(TX16_RAM_BASE, bytes(0x60))
            uc_rf.mem_write(TX16_RAM_BANK, b"\x00")
            uc_rf.mem_write(TX16_RAM_INIT, b"\x01")
            uc_rf.mem_write(TX16_RAM_MODE, bytes([2] * 16))
            uc_rf.mem_write(TX16_RAM_MODE + 3, b"\x01")   # D (wire 0x0D) = M
            uc_rf.mem_write(TX16_RAM_MPWR + 3, b"\x32")
            uc_rf.mem_write(TX16_RAM_MODE + 4, b"\x00")   # E (wire 0x0E) = TTL
            uc_rf.mem_write(TX16_RAM_FEC + 4, b"\x1B")
            uc_rf.mem_write(TX16_RAM_MODE + 6, b"\x01")   # 0 (wire 0x00) = M 1/1024
            uc_rf.mem_write(TX16_RAM_MPWR + 6, b"\x64")
            uc_rf.reg_write(UC_ARM_REG_R0, 0x50)
            uc_rf.reg_write(UC_ARM_REG_R1, 0xB1)
            uc_rf.reg_write(UC_ARM_REG_R2, 2)
            uc_rf.reg_write(UC_ARM_REG_LR, st_rf | 1)
            uc_rf.emu_start(tx16_info["send_prop_fn_va"] | 1, st_rf, count=8000)
            # 期望：首帧 (0x50,0xB1,2)，紧接着补发 D(0x0D) M+0x32、E(0x0E) 不下发未测光的补偿值、0(0x00) M+0x64（C 版 slot0..3=A..D，D在当前页跳过）
            want_pkts = [(0x50, 0xB1, 2)]
            if not tx_is_c:
                want_pkts.extend([(0x0D, 0xB1, 1), (0x0D, 0xBC, 0x32)])
            want_pkts.extend([(0x0E, 0xB1, 1), (0x0E, 0xBC, 0xFF), (0x00, 0xB1, 1), (0x00, 0xBC, 0x64)])
            check(
                rf_pkts == want_pkts and uc_rf.mem_read(TX16_RAM_BASE + 2, 1)[0] == 0,
                "Unicorn TX16 全体同步 0x50/0xB1/2 自动保留全 16 组活跃灯: 发射 %d 帧 (防重入锁已释放)" % len(rf_pkts),
            )

    if add_shoot:
        shoot_touch.verify(spec, payload, syms, check)
    if opts.get("tx_gr_scroll"):
        from . import it30pros_gr
        it30pros_gr.verify_slots(spec, payload, check, u1024)

    # 6f) 验证所有 rsb #0x50 查表防下溢安全钳位（彻底杜绝 1/1024 偶发爆大功率）
    if u1024:
        rsb_syms = sorted((k, v) for k, v in syms.items() if k.startswith("rsb50_clamp_"))
        if rsb_syms:
            uc_rsb, _st_r, _ = _make_uc(payload)
            rsb_ok = True
            for rname, rva_c in rsb_syms:
                # 读 trampoline 内第 1 条 cmp r0/r1, #0x50 判断寄存器号及尾部 b.w 返回目标
                h0 = struct.unpack_from("<H", payload, _off(rva_c))[0]
                rreg = (h0 >> 8) & 7
                # rsb50_clamp 共 14 B: [0..9] 指令 + [10..13] b.w target
                hb1, hb2 = struct.unpack_from("<HH", payload, _off(rva_c) + 10)
                s_b = (hb1 >> 10) & 1; j1_b = (hb2 >> 13) & 1; j2_b = (hb2 >> 11) & 1
                imm_b = (s_b << 24) | ((~(j1_b ^ s_b) & 1) << 23) | ((~(j2_b ^ s_b) & 1) << 22) | ((hb1 & 0x3FF) << 12) | ((hb2 & 0x7FF) << 1)
                if s_b:
                    imm_b -= (1 << 25)
                ret_va = (rva_c + 10) + 4 + imm_b
                reg_id = UC_ARM_REG_R0 if rreg == 0 else UC_ARM_REG_R1
                for mp_in, want_out in ((0x00, 0x50), (0x50, 0x00), (0x5A, 0x00), (0x64, 0x00)):
                    uc_rsb.reg_write(reg_id, mp_in)
                    uc_rsb.emu_start(rva_c | 1, ret_va, count=30)
                    if (uc_rsb.reg_read(reg_id) & 0xFFFFFFFF) != want_out:
                        rsb_ok = False
            check(
                rsb_ok,
                "Unicorn 全路径 rsb #0x50 查表防下溢钳位 (%d 处含机顶 IGBT 比较器): 1/1024(0x64)->索引0 (零爆大功率)" % len(rsb_syms),
            )

    # Sony MI 热靴协议防越界钳位 + 回波保护 Unicorn 全路径验证（iT30Pro-S / iT32 / iT32_WZ）
    sg = ext.sony_guard
    if sg is not None:
        from unicorn import UC_PROT_ALL
        from unicorn.arm_const import UC_ARM_REG_R8, UC_ARM_REG_SP

        def _uc_sony():
            u, st_va, _ = _make_uc(payload)
            if 0x10000000 <= sg.multi_ram < 0x10010000:
                u.mem_map(0x10000000, 0x10000, UC_PROT_ALL)
            return u, st_va

        def run_it_sony_tx(pkt_in: bytes, rf_st: int, mode_b: int, brand_v: int = 3) -> bytes:
            u, _ = _uc_sony()
            pkt_sp = 0x2001D000
            u.mem_write(pkt_sp, pkt_in)
            u.mem_write(spec.rf_state_addr, bytes([rf_st]))
            u.mem_write(ext.mode_ram, bytes([mode_b]))
            if sg.brand_ram:
                u.mem_write(sg.brand_ram, bytes([brand_v]))
            u.reg_write(UC_ARM_REG_SP, pkt_sp)
            u.reg_write(UC_ARM_REG_R8, pkt_sp)
            u.emu_start(sg.tx_d1_va | 1, sg.tx_d1_va + 0x1E, count=1000)
            return bytes(u.mem_read(pkt_sp, 24))

        # TX 1: 机顶单灯 M (rf=0, mode=1): 0x5A/0x64/0xFF -> 0x50，0x32 原样，校验和合法
        tx_m_ok = True
        for m_in, m_exp in ((0x00, 0x00), (0x32, 0x32), (0x50, 0x50), (0x5A, 0x50), (0x64, 0x50), (0xFF, 0x50)):
            p = bytearray(24)
            p[0x0A] = 0x64
            p[0x0D] = 0
            p[0x0E] = m_in
            out = run_it_sony_tx(bytes(p), rf_st=0, mode_b=1, brand_v=3)
            want_chk = (0xD1 + sum(out[:23])) & 0xFF
            if out[0x0A] != 0x50 or out[0x0E] != m_exp or out[0x17] != want_chk:
                tx_m_ok = False
        # TX 2: 机顶单灯 TTL (rf=0, mode=0): FEC 0x85 保留不动
        p_ttl = bytearray(24)
        p_ttl[0x0E] = 0x85
        out_ttl = run_it_sony_tx(bytes(p_ttl), rf_st=0, mode_b=0, brand_v=3)
        ttl_ok = (out_ttl[0x0E] == 0x85 and out_ttl[0x17] == ((0xD1 + sum(out_ttl[:23])) & 0xFF))
        # TX 3: 无线主控多组混合
        p_wl = bytearray(24)
        p_wl[0x0A] = 0x64
        p_wl[0x0D:0x15] = bytes([0, 0x85, 1, 0x64, 1, 0x5A, 1, 0x32])
        if sg.n_groups >= 5:
            p_wl[0x15:0x17] = bytes([1, 0x64])
        out_wl = run_it_sony_tx(bytes(p_wl), rf_st=3, mode_b=1, brand_v=3)
        wl_ok = (
            out_wl[0x0A] == 0x50
            and out_wl[0x0E] == 0x85
            and out_wl[0x10] == 0x50
            and out_wl[0x12] == 0x50
            and out_wl[0x14] == 0x32
            and (sg.n_groups < 5 or out_wl[0x16] == 0x50)
            and out_wl[0x17] == ((0xD1 + sum(out_wl[:23])) & 0xFF)
        )
        # TX 4: 多卡口机型（iT32/iT32_WZ）在非Sony卡口 (brand=1 Canon) 完全直通不钳位
        nonsony_ok = True
        if sg.brand_ram:
            p_ns = bytearray(24)
            p_ns[0x0A] = 0x5A
            p_ns[0x0D:0x0F] = bytes([1, 0x64])
            out_ns = run_it_sony_tx(bytes(p_ns), rf_st=0, mode_b=1, brand_v=1)
            nonsony_ok = (out_ns[0x0A] == 0x5A and out_ns[0x0E] == 0x64)
        check(
            tx_m_ok and ttl_ok and wl_ok and nonsony_ok,
            "Unicorn Sony MI 热靴 SPI3 TX 钳位: 机顶M=%s, TTL FEC保留=%s, 主控多组(%d组)=%s, 非Sony直通=%s"
            % (tx_m_ok, ttl_ok, sg.n_groups, wl_ok, nonsony_ok),
        )

        # RX Multi 回波保护
        rx_mul_ok = True
        for rx_v, loc_v, br_v, exp_v in (
            (0x50, 0x64, 3, 0x64),
            (0x50, 0x5A, 3, 0x5A),
            (0x3C, 0x64, 3, 0x3C),
            (0x50, 0x46, 3, 0x50),
            (0x10, 0x30, 3, 0x14),
        ):
            u, _ = _uc_sony()
            rbuf, sbuf = 0x2001D200, 0x2001D240
            u.mem_write(rbuf + 0x0A, bytes([rx_v]))
            u.mem_write(sg.multi_ram, bytes([loc_v]))
            if sg.brand_ram:
                u.mem_write(sg.brand_ram, bytes([br_v]))
            buf_reg_id = UC_ARM_REG_R7 if sg.rx_multi_buf_reg == 7 else UC_ARM_REG_R3
            st_reg_id = UC_ARM_REG_R5 if sg.rx_multi_st_reg == 5 else UC_ARM_REG_R6
            u.reg_write(buf_reg_id, rbuf)
            u.reg_write(st_reg_id, sbuf)
            u.emu_start(sg.rx_multi_va | 1, sg.rx_multi_va + len(sg.rx_multi_orig), count=500)
            if u.mem_read(sbuf + 0x0F, 1)[0] != exp_v:
                rx_mul_ok = False

        # RX M / 分组回波保护（按 iT30Pro-S vs iT32/iT32_WZ 架构分别全路径实跑）
        rx_m_ok = True
        rx_grp_ok = True
        if sg.rx_m_store_va:
            for rx_v, loc_v, exp_v in ((0x50, 0x64, 0x64), (0x50, 0x5A, 0x5A), (0x32, 0x64, 0x32), (0x50, 0x46, 0x50)):
                u, _ = _uc_sony()
                u.mem_write(ext.mpwr_ram, bytes([loc_v]))
                u.reg_write(UC_ARM_REG_R0, rx_v)
                u.reg_write(UC_ARM_REG_R3, ext.mpwr_ram)
                u.emu_start(sg.rx_m_store_va | 1, sg.rx_m_done_va, count=500)
                if u.mem_read(ext.mpwr_ram, 1)[0] != exp_v:
                    rx_m_ok = False
        if sg.rx_grp_va:
            for rx_v, loc_v, exp_v in ((0x50, 0x64, 0x64), (0x50, 0x5A, 0x5A), (0x32, 0x64, 0x32), (0xFF, 0x64, 0x64)):
                u, _ = _uc_sony()
                gbase, gidx = 0x2001D300, 2
                u.mem_write(ext.mpwr_ram + gidx, bytes([loc_v]))
                u.mem_write(gbase + 6 * gidx + 1, bytes([0x50]))
                u.reg_write(UC_ARM_REG_R0, 3 * gidx)
                u.reg_write(UC_ARM_REG_R1, rx_v)
                u.reg_write(UC_ARM_REG_R3, gidx)
                u.reg_write(UC_ARM_REG_R4, gbase)
                u.emu_start(sg.rx_grp_va | 1, sg.rx_grp_va + len(sg.rx_grp_orig), count=500)
                if u.mem_read(gbase + 6 * gidx + 1, 1)[0] != exp_v:
                    rx_grp_ok = False

        if sg.rx_m_b3_oncam_va:
            for site_va, site_len, pre_r1 in (
                (sg.rx_m_b5_va, 10, False),
                (sg.rx_m_b3_oncam_va, 10, False),
                (sg.rx_m_b3_grpa_va, 8, True),
            ):
                if not site_va:
                    continue
                for rx_v, loc_v, br_v, exp_v in (
                    (0x50, 0x64, 3, 0x64),
                    (0x50, 0x5A, 3, 0x5A),
                    (0x32, 0x64, 3, 0x32),
                    (0x50, 0x64, 1, 0x50),  # 非Sony保持原版不触发 0x50 保护
                ):
                    u, _ = _uc_sony()
                    u.mem_write(sg.brand_ram, bytes([br_v]))
                    u.mem_write(0x2001D380, bytes([1]))  # cur_grp = 1
                    u.mem_write(ext.mpwr_ram + 1, bytes([loc_v]))
                    u.reg_write(UC_ARM_REG_R0, rx_v)
                    u.reg_write(UC_ARM_REG_R2, 0x2001D380)
                    u.reg_write(UC_ARM_REG_R5, ext.mpwr_ram)
                    if pre_r1:
                        u.reg_write(UC_ARM_REG_R1, 1)
                    u.emu_start(site_va | 1, site_va + site_len, count=500)
                    if u.mem_read(ext.mpwr_ram + 1, 1)[0] != exp_v:
                        rx_m_ok = False

        if sg.rx_grp_chain_va:
            grp_mpwr = sg.grp_mpwr_ram or ext.mpwr_ram
            for rx_v, loc_v, br_v, exp_v in (
                (0x50, 0x64, 3, 0x64),
                (0x50, 0x5A, 3, 0x5A),
                (0x32, 0x64, 3, 0x32),
                (0x5A, 0x64, 1, 0x64),  # 非Sony (Canon) 穿透回 T.hiery 0x080A230C 仍保持 0x64
            ):
                u, _ = _uc_sony()
                gbase, gidx = 0x2001D400, 1
                u.mem_write(sg.brand_ram, bytes([br_v]))
                u.mem_write(0x20000AFA + gidx, b"\x01")
                u.mem_write(grp_mpwr + gidx, bytes([loc_v]))
                u.reg_write(UC_ARM_REG_R0, 3 * gidx)
                u.reg_write(UC_ARM_REG_R1, rx_v)
                u.reg_write(UC_ARM_REG_R2, gidx)
                u.reg_write(UC_ARM_REG_R8, gbase)
                u.emu_start(sg.rx_grp_chain_va | 1, sg.rx_grp_chain_resume + 8, count=500)
                if u.mem_read(gbase + 6 * gidx + 1, 1)[0] != exp_v:
                    rx_grp_ok = False

        if sg.rx_oncam_chain_va:
            oncam_mpwr = sg.grp_mpwr_ram or ext.mpwr_ram
            for rx_v, loc_v, br_v, exp_v in (
                (0x50, 0x64, 3, 0x64),
                (0x50, 0x5A, 3, 0x5A),
                (0x32, 0x64, 3, 0x32),
                (0x5A, 0x64, 1, 0x64),  # 非Sony (Canon) 穿透回 T.hiery 0x080A2344 仍保持 0x64
            ):
                u, _ = _uc_sony()
                u.mem_write(sg.brand_ram, bytes([br_v]))
                u.mem_write(spec.rf_state_addr, b"\x00")
                u.mem_write(ext.mode_ram, b"\x01")
                u.mem_write(oncam_mpwr, bytes([loc_v]))
                u.reg_write(UC_ARM_REG_R0, rx_v)
                u.reg_write(UC_ARM_REG_R5, oncam_mpwr)
                u.emu_start(sg.rx_oncam_chain_va | 1, sg.rx_oncam_chain_resume + 2, count=500)
                if u.mem_read(oncam_mpwr, 1)[0] != exp_v:
                    rx_m_ok = False

        if sg.rx_grp_raw_va:
            for rx_v, loc_v, br_v, exp_v in ((0x50, 0x64, 3, 0x64), (0x50, 0x5A, 3, 0x5A), (0x32, 0x64, 3, 0x32), (0x50, 0x64, 1, 0x50)):
                u, _ = _uc_sony()
                gbase, gidx = 0x2001D400, 1
                u.mem_write(sg.brand_ram, bytes([br_v]))
                u.mem_write(ext.mpwr_ram + gidx, bytes([loc_v]))
                u.reg_write(UC_ARM_REG_R0, 3 * gidx)
                u.reg_write(UC_ARM_REG_R1, rx_v)
                u.reg_write(UC_ARM_REG_R2, gidx)
                u.reg_write(UC_ARM_REG_R8, gbase)
                u.emu_start(sg.rx_grp_raw_va | 1, sg.rx_grp_raw_va + 14, count=500)
                if u.mem_read(gbase + 6 * gidx + 1, 1)[0] != exp_v:
                    rx_grp_ok = False

        if sg.rx_oncam_raw_va:
            for rx_v, loc_v, br_v, exp_v in ((0x50, 0x64, 3, 0x64), (0x50, 0x5A, 3, 0x5A), (0x32, 0x64, 3, 0x32), (0x50, 0x64, 1, 0x50)):
                u, _ = _uc_sony()
                u.mem_write(sg.brand_ram, bytes([br_v]))
                u.mem_write(ext.mpwr_ram, bytes([loc_v]))
                u.reg_write(UC_ARM_REG_R0, rx_v)
                u.reg_write(UC_ARM_REG_R5, ext.mpwr_ram)
                u.emu_start(sg.rx_oncam_raw_va | 1, sg.rx_oncam_raw_va + 8, count=500)
                if u.mem_read(ext.mpwr_ram, 1)[0] != exp_v:
                    rx_m_ok = False

        check(
            rx_mul_ok and rx_m_ok and rx_grp_ok,
            "Unicorn Sony RX 回波保护: Multi=%s, 单灯/分支M=%s, 主控分组=%s (0x50 保持 1/512..1/1024 且机身调亮生效)"
            % (rx_mul_ok, rx_m_ok, rx_grp_ok),
        )

    # 9) 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 真机器码验证
    it_nttl = None if ext.skip_nttl else IT_NTTL_SPECS.get(spec.device_id)
    if it_nttl is not None:
        def run_it_rx(grp: int, key_b: int, val_b: int, init_ttl: int = 0x77, init_brand: int = 2) -> tuple[int, int, int, bytes]:
            u, sent, _ = _make_uc(payload, flash_size=0x00100000)
            if 0x10000000 <= it_nttl["ttl"] < 0x10010000:
                u.mem_map(0x10000000, 0x00010000)         # STM32F4 CCM RAM (iT32 PR#3 16组表)
            u.mem_write(it_nttl["rx_s"], b"\x04")          # enter the actual receiver role
            u.mem_write(it_nttl["rx_s"] + 2, b"\x0a")     # 本灯组 wire = 0x0A (Group A)
            u.mem_write(it_nttl["rx_s"] + 7, b"\x00")     # unknown-cmd 告警标志清零
            u.mem_write(it_nttl["cur_g"], b"\x00")        # cur_grp = 0
            u.mem_write(it_nttl["ttl"], bytes([init_ttl]))
            u.mem_write(it_nttl["brand"], bytes([init_brand]))
            u.reg_write(UC_ARM_REG_R0, grp)
            u.reg_write(UC_ARM_REG_R1, key_b)
            u.reg_write(UC_ARM_REG_R2, val_b)
            u.emu_start(it_nttl["fn"] | 1, sent, count=400)
            return (
                u.mem_read(it_nttl["ttl"], 1)[0],
                u.mem_read(it_nttl["brand"], 1)[0],
                u.mem_read(it_nttl["rx_s"] + 7, 1)[0],
                bytes(u.mem_read(EXT_RAM_NTTL, 4)),
            )

        nttl_ok = True
        for hdr in nttl_rx.TEST_BRAND_HDRS + nttl_rx.TEST_BRAND_HDRS_HSS:
            tv, bv, errf, st = run_it_rx(nttl_rx.GRP_ALL, nttl_rx.KEY_HDR, hdr)
            if st[0] != hdr or tv != 0x77 or bv != 2 or errf != 0:
                nttl_ok = False
        for g_b, k_b, v_b in nttl_rx.TEST_TELEMETRY_FRAMES:
            tv, bv, errf, st = run_it_rx(g_b, k_b, v_b)
            if (k_b == nttl_rx.KEY_WIRE and st[1] != v_b) or tv != 0x77 or bv != 2 or errf != 0:
                nttl_ok = False
        tv, bv, errf, st = run_it_rx(nttl_rx.GRP_ALL, nttl_rx.KEY_EFF, nttl_rx.TEST_PREFLASH_MASK)
        if st[2] != nttl_rx.TEST_PREFLASH_MASK or st[3] != 0 or tv != 0x77 or bv != 2 or errf != 0:
            nttl_ok = False
        tv, bv, errf, st = run_it_rx(0x0B, nttl_rx.KEY_EFF, 0xB8)
        if st != b"\x00\x00\x00\x00" or tv != 0x77 or bv != 2 or errf != 0:
            nttl_ok = False
        for eff in nttl_rx.TEST_EFF_B0S:
            tv, bv, errf, st = run_it_rx(0x0A, nttl_rx.KEY_EFF, eff)
            if st[3] != eff or tv != eff or bv != nttl_rx.STOCK_BRAND_8EV or errf != 0:
                nttl_ok = False
        for b9v in nttl_rx.TEST_STOCK_B9_VALS:
            tv, bv, errf, st = run_it_rx(0x0A, nttl_rx.KEY_STOCK_TTL, b9v, init_brand=2)
            if st != b"\x00\x00\x00\x00" or tv != b9v or bv != 2 or errf != 0:
                nttl_ok = False
        check(
            nttl_ok,
            "Unicorn 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5): 6品牌+HSS/遥测零错标/掩码/0xE5(0xB8,0x98,0x58)/0xB9回归全通过",
        )


def verify_spec(
    spec: ProIIStudioSpec | IT30ProSpec,
    device_info: dict,
    patched: bytes,
    key: int,
    options: dict | None = None,
    orig_image: bytes | None = None,
) -> list[tuple[bool, str]]:
    """静态检查 + 原版边界 diff 检查 + Unicorn 2.1.4 真机器码全功能验证。"""
    key = common.validate_key(key)
    norm_opts = common.normalize_options(device_info, options)
    res: list[tuple[bool, str]] = []

    def check(ok: bool, msg: str) -> None:
        res.append((bool(ok), msg))

    check(len(patched) == spec.file_size, "文件长度 %d B 与原版完全一致" % len(patched))

    orig_file = orig_image if orig_image is not None else _resolve_original(device_info)
    if isinstance(spec, ProIIStudioSpec):
        payload = patched
        patches, syms = _plan_proii(spec, key, orig_data=orig_file, opts=norm_opts)
        if spec.device_id in proii_fonts.FACES:
            face = proii_fonts.FACES[spec.device_id]
            check(proii_fonts.read(payload, face) == proii_fonts.read(orig_file, face),
                  "209 个菜单字形保留尺寸、字距与每个像素")
    else:
        cinfo = container.verify(patched)
        check(
            cinfo["ok"] and cinfo["payload"] == spec.payload_size and cinfo["name"] == spec.embedded_name,
            "G3 V2.0 容器 MD5/魔数/内嵌文件名(%s)/payload(%d B) 校验通过"
            % (cinfo["name"], cinfo["payload"]),
        )
        payload = patched[:spec.payload_size]
        orig_pl = orig_file[:spec.payload_size] if orig_file is not None else None
        patches, syms = _plan_it(spec, key, orig_payload=orig_pl, opts=norm_opts)

    # 1) 逐补丁点静态字节校验
    all_bytes_ok = True
    allowed: set[int] = set()
    for foff, _orig, new, desc in patches:
        if payload[foff:foff + len(new)] != new:
            all_bytes_ok = False
            check(False, "补丁点 0x%08X (%s) 字节不匹配" % (BASE + foff, desc))
        allowed.update(range(foff, foff + len(new)))
    check(all_bytes_ok, "全部 %d 处补丁点静态字节精确匹配（共 %d B 区间）" % (len(patches), len(allowed)))

    # 2) 还原原版镜像 SHA-256 闭环自证 + 本地原版镜像逐字节 diff 检查
    unpatched = bytearray(payload)
    for foff, orig, _new, _desc in patches:
        unpatched[foff:foff + len(orig)] = orig
    want_pl_sha = spec.file_sha256 if isinstance(spec, ProIIStudioSpec) else spec.payload_sha256
    check(
        hashlib.sha256(unpatched).hexdigest() == want_pl_sha,
        "还原补丁区后与原版 payload sha256 完全一致（100%% 可逆无越界改动）",
    )
    if orig_file is None:
        check(True, "提示: 本地未放置原版固件 %s，跳过逐字节 diff 校验" % device_info["image"])
    else:
        orig_payload = orig_file if isinstance(spec, ProIIStudioSpec) else orig_file[:spec.payload_size]
        diff = {i for i in range(len(payload)) if payload[i] != orig_payload[i]}
        check(diff <= allowed and len(diff) > 0, "payload 差异 %d B，100%% 落在允许补丁区内" % len(diff))

    # 3) Unicorn 真机器码执行验证（惰性导入）
    try:
        import unicorn  # noqa: F401
    except Exception:  # noqa: BLE001
        check(True, "警告: unicorn 不可用，跳过模拟执行验证（静态检查已通过）")
        return res

    if isinstance(spec, ProIIStudioSpec):
        for fn in (spec.sync1, spec.sync2):
            off_ok = True
            for ident in TEST_IDS:
                got, strobes = _emu_proii_sync(payload, spec, fn, ident, mask_val=0)
                want = common.ID_NUMERATOR // (ident + 1)
                if got != want or strobes != [0x36, 0x33, 0x3A, 0x34]:
                    off_ok = False
                    check(False, "%s Mask=0 ID=%d 期望 0x%04X，实际 0x%04X strobes=%r" % (fn.label, ident, want, got, strobes))
            check(off_ok, "Unicorn %s KEY-OFF(Mask=0): ID∈%r 全匹配 50024/(ID+1) 且射频状态机完整" % (fn.label, TEST_IDS))

            on_ok = True
            on_syncs: list[int] = []
            for ident in TEST_IDS:
                got, strobes = _emu_proii_sync(payload, spec, fn, ident, mask_val=1)
                want = common.private_sync(key, ident)
                on_syncs.append(got)
                if got != want or strobes != [0x36, 0x33, 0x3A, 0x34]:
                    on_ok = False
                    check(False, "%s Mask=1 ID=%d 期望 0x%04X，实际 0x%04X" % (fn.label, ident, want, got))
            got3, strobes3 = _emu_proii_sync(payload, spec, fn, 99, mask_val=3)
            want99 = common.private_sync(key, 99)
            if got3 != want99 or strobes3 != [0x36, 0x33, 0x3A, 0x34]:
                on_ok = False
                check(False, "%s Mask=3 ID=99 期望 0x%04X，实际 0x%04X" % (fn.label, want99, got3))
            if len(set(on_syncs)) != len(TEST_IDS):
                on_ok = False
                check(False, "%s KEY-ON 派生同步字发生碰撞: %r" % (fn.label, on_syncs))
            check(on_ok, "Unicorn %s KEY-ON(Mask=1/3): ID∈%r -> KEY^(ID&0x7F) 互异且保留 SIDLE/SCAL/SFRX/SRX" % (fn.label, TEST_IDS))

        want_on5 = common.private_sync(key, 5)
        called1, s_on, cache1, _ = _emu_proii_poll_immediate(payload, spec, ident=5, cached_init=5, mask_val=1, synced_init=0)
        check(
            called1 and s_on == want_on5 and cache1 == (5 | 0x80),
            "Unicorn 轮询即时生效(KEY 0->1, ID=5 不变): 立即触发 sync2 -> 0x%04X (cache=0x%02X)" % (s_on, cache1),
        )
        called2, s_off, cache2, _ = _emu_proii_poll_immediate(payload, spec, ident=5, cached_init=5 | 0x80, mask_val=0, synced_init=1)
        want5 = common.ID_NUMERATOR // 6
        check(
            called2 and s_off == want5 and cache2 == 5,
            "Unicorn 轮询即时生效(KEY 1->0, ID=5 不变): 立即触发 sync2 -> 0x%04X (cache=0x%02X)" % (s_off, cache2),
        )
        called3, _, _, _ = _emu_proii_poll_immediate(payload, spec, ident=5, cached_init=5 | 0x80, mask_val=1, synced_init=1)
        check(not called3, "Unicorn 轮询稳态去重(KEY=1 未变): 不重复触发 SPI 写")

        if spec.mask_gates:
            gates_ok = all(_emu_proii_mask_gate(payload, g) == g.target_va for g in spec.mask_gates)
            check(gates_ok, "Unicorn Mask 交替漏闪门限(%d 处): Mask!=0 时无条件直通触发，不跳过闪光" % len(spec.mask_gates))
        else:
            check(True, "原版 Mask（蒙版）交替遮罩功能 100% 完整保留（未占用、未屏蔽）")

        _verify_proii_ext(payload, spec, key, norm_opts, syms, check)
        if spec.ext is not None:
            from . import hss_studio
            limit = 100 if norm_opts.get("unlock_1024") else 90
            hss_studio.verify(spec, payload, PROII_NTTL_SPECS[spec.device_id], limit, check)
        return res

    # iT30Pro / iT32：S1 + S2 + TX/RX 即时生效轮询 + 原版 PA 保持未改 + (iT32) pogo & 7xX5 + 全功能增强
    for label, site in (("S1(无线同步)", spec.s1), ("S2(常规同步)", spec.s2)):
        off_ok = True
        for ident in TEST_IDS:
            got = _emu_it_sync(payload, spec, site, ident, key_mode=0)
            want = common.ID_NUMERATOR // (ident + 1)
            if got != want:
                off_ok = False
                check(False, "%s KEY-OFF ID=%d 期望 0x%04X，实际 %r" % (label, ident, want, got))
        check(off_ok, "Unicorn %s KEY-OFF(KEY_MODE=0): ID∈%r 全匹配 50024/(ID+1)" % (label, TEST_IDS))

        on_ok = True
        on_syncs = []
        for ident in TEST_IDS:
            got = _emu_it_sync(payload, spec, site, ident, key_mode=1)
            want = common.private_sync(key, ident)
            on_syncs.append(got)
            if got != want:
                on_ok = False
                check(False, "%s KEY-ON ID=%d 期望 0x%04X，实际 %r" % (label, ident, want, got))
        if len(set(on_syncs)) != len(TEST_IDS):
            on_ok = False
            check(False, "%s KEY-ON 派生同步字碰撞: %r" % (label, on_syncs))
        check(on_ok, "Unicorn %s KEY-ON(KEY_MODE=1): ID∈%r -> KEY^(ID&0x7F) 全互异" % (label, TEST_IDS))

    early = _emu_it_sync(payload, spec, spec.s1, ident=5, key_mode=1, mode_arg=0)
    check(early is None, "Unicorn S1(mode=0): 保留原版早退路径，不误写 CC2500")

    want5 = common.ID_NUMERATOR // 6
    want_on5 = common.private_sync(key, 5)
    ar_on = bool(norm_opts.get("anti_replay", False)) and bool(spec.ext and spec.ext.set_ch_va)
    for mode_name, pva, mval in (("Master/TX", spec.poll_tx_va, 3), ("Receiver/RX", spec.poll_rx_va, 4)):
        c_on, s_on, ca1, _ = _emu_it_poll(payload, spec, pva, mval, ident=5, cached_init=5, key_mode=1, synced_init=0)
        c_off, s_off, ca2, _ = _emu_it_poll(payload, spec, pva, mval, ident=5, cached_init=5 | 0x80, key_mode=0, synced_init=1)
        c_idle, _, _, _ = _emu_it_poll(payload, spec, pva, mval, ident=5, cached_init=5 | 0x80, key_mode=1, synced_init=1)
        ok = (c_on and s_on == want_on5 and ca1 == (5 | 0x80) and c_off and s_off == want5 and ca2 == 5 and not c_idle)
        if ar_on:
            c_ar, s_ar, ca_ar, regs_ar = _emu_it_poll(payload, spec, pva, mval, ident=5, cached_init=5 | 0x80, key_mode=2, synced_init=1)
            ok = (
                ok and c_ar and s_ar == want_on5 and ca_ar == (5 | 0x80)
                and regs_ar.get(0x06) == 12 and regs_ar.get(0x08) == 0x40 and regs_ar.get(0x13) == 0x42
            )
        check(ok, "Unicorn %s 轮询即时生效: KEY 0->1(0x%04X) / 1->0(0x%04X)%s / 稳态去重全通过"
              % (mode_name, s_on, s_off, " / 1->2(AR 12B+白化+频偏)" if ar_on else ""))

    if spec.ext is None:
        want_b = t16_b(spec.pa_cbz_va, spec.pa_cbz_target)
        check(payload[_off(spec.pa_cbz_va):_off(spec.pa_cbz_va) + 2] == want_b,
              "Trigger Dist 0-30m PA 衰减旁路校验通过（开启私有密钥时保持满功率发射）")
    else:
        # 验证原版 Trigger Dist (pa_cbz_va) 100% 未占用、未改动！
        check(payload[_off(spec.pa_cbz_va):_off(spec.pa_cbz_va) + 2] == ORIG_PA_CBZ,
              "原版 Trigger Dist (0-30m / 1-100m / 1-80m) PA 衰减逻辑 100% 原版保留（零占用）")

    if spec.pogo_id_va is not None:
        p_off = _emu_it32_pogo(payload, spec, ident=5, key_mode=0)
        p_on5 = _emu_it32_pogo(payload, spec, ident=5, key_mode=1)
        p_on99 = _emu_it32_pogo(payload, spec, ident=99, key_mode=2)
        check(
            p_off == 5 and p_on5 == (5 | 0x80) and p_on99 == (99 | 0x80),
            "Unicorn 磁吸 pogo-pin 同步: KEY=0->0x%02X, KEY=1(ID=5)->0x%02X, AR=2(ID=99)->0x%02X"
            % (p_off, p_on5, p_on99),
        )
    if spec.x5_subs:
        x5_ok = True
        for sub in spec.x5_subs:
            x5_on_syncs: list[int] = []
            for ident in TEST_IDS:
                g_off = _emu_x5_sub(payload, sub, ident)
                want_off = common.ID_NUMERATOR // (ident + 1)
                g_on = _emu_x5_sub(payload, sub, ident | 0x80)
                want_on = common.private_sync(key, ident)
                x5_on_syncs.append(g_on)
                if g_off != want_off or g_on != want_on:
                    x5_ok = False
                    check(False, "X5 %s ID=%d 异常: off=0x%04X(期望0x%04X) on=0x%04X(期望0x%04X)"
                          % (sub.name, ident, g_off, want_off, g_on, want_on))
            if len(set(x5_on_syncs)) != len(TEST_IDS):
                x5_ok = False
                check(False, "X5 %s KEY-ON 同步字碰撞: %r" % (sub.name, x5_on_syncs))
        check(
            x5_ok,
            "Unicorn 全部 %d 份内嵌 X5 Cortex-M0 子固件: ID∈%r KEY-OFF(50024/(ID+1)) / KEY-ON(KEY^(ID&0x7F)) 100%% 互异且一致"
            % (len(spec.x5_subs), TEST_IDS),
        )

    _verify_it_ext(payload, spec, key, norm_opts, syms, check)
    extended = norm_opts.get("unlock_1024") or spec.device_id in ("it32", "it32r")
    hss_cm4.verify_it(spec, payload, BASE, IT_NTTL_SPECS.get(spec.device_id), 100 if extended else 70, check)
    if extended:
        hss_cm4.verify(spec.device_id, payload, BASE, check)

    if spec.device_id in ("it32", "it32r") or (
        spec.device_id == "it32_wz" and norm_opts.get("native_ttl")
    ):
        from . import it32_direct
        it32_direct.verify(spec, payload, BASE, check)

    if sl_nttl.is_supported(spec.device_id) and not (spec.ext and spec.ext.skip_nttl):
        sl_nttl.verify_unicorn(
            spec.device_id, payload, BASE, check,
            enabled=bool(norm_opts.get("native_ttl", False)),
            gr=bool(norm_opts.get("tx_gr_scroll")),
        )

    return res
