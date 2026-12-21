# -*- coding: utf-8 -*-
"""Godox CM4 0x08008000 家族（V100×5 / V480×5 / V1mid N / Lux Master）共用补丁与 Unicorn 验证引擎。

架构特征
--------
本家族共 12 台彩屏/触屏 LVGL 闪光灯，均为 Cortex-M4F（Thumb-2 含硬件 UDIV），App 镜像链接于
Flash 基址 ``0x08008000``（前 32 KB 为厂商 bootloader），CC2500 射频收发芯片。

* **裸 `.bin`（6 台）**：V100C / V100N / V100S / V100F / V100O、Lux Master
* **G3 V2.0 容器（6 台）**：V480C / V480N / V480S / V480F / V480O、V1mid N
  （原版文件自带 G3 V2.0 尾部 MD5+文件名+魔数；``apply()`` 拆容器、原位打补丁、
  重算 MD5 并封回等长容器，设备元数据声明 ``container_builtin=True``）

六大核心功能（全选项可独立开关，向下兼容）
----------------------------------------
0. **私有同步字密钥（常开，独立菜单槽位，公式 ``KEY ^ (ID & 0x7F)``）**：
   - **绝不占用原版功能**：11 台触屏机顶灯 100% 保留原版 **Units / 单位（m / ft）**，Lux Master 100% 保留原版 **Auto Off（自动关机）**；
   - V100×5 / V480×5 / V1mid N：在设置菜单末尾新增独立 **KEY（OFF / ON）** 与 **No Optical / 关闭光控（OFF / ON）** 两行菜单项，
     通过 Flash 打包高位持久化并在恢复出厂设置时自动归零，点击即时置 ``prev_id=0xFF`` 刷新 CC2500 同步字；
   - Lux Master：在设置子菜单第 3 页空闲位置新增独立圆形 **KEY（ON / OFF）** 按钮，通过 Flash 打包高位持久化并在恢复出厂设置时自动归零；
   - 全 12 台本机版本号显示统一更新为 **``V9.1.2``**；
   - 全 12 台 2.4G 组别全面拓展至 **16 组（``A..F, 0..9``，遵循通用 Godox 2.4G 线协议 ``0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50``）**，
     并修复原版子集字库缺字问题（零豆腐块）。
1. **``unlock_1024``（默认开启，关闭后缀 ``no1024``）**：
   - 全 12 台安全解锁 **1/512 与 1/1024** 超低功率输出（含机顶 M / 2.4G 从灯接收 RX / 光控 S1/S2 / 主控 TX / Multi 频闪）：
     * V100×5 / V480×5 / V1mid N 切换至原版 ROM 标定 101 档 IGBT 脉宽表 ``m101``
       （V100 最低安全下限 ``34µs``，V480 / V1mid N 最低 ``20µs``），同步对 4 处 81 档 HSS/电压表做
       ``pwr <= 0x50`` 下溢钳位保护，拓展 0.1/0.3/1.0 EV 步进、Multi 步进、触屏进度条/滑块与 2.4G 无线限幅；
     * Lux Master 在代码洞构造 101 档单调 IGBT 拓展表（最低安全下限 ``20µs``，原 ``1/256..1/1`` 逐字节原版，
       电压表字段零改动），同步修复 ``0x0800B0C8`` HSS 表下溢保护，拓展旋转编码器/滚轮/无线限幅；
     * M 与 Multi 渲染均用 ``1024 >> ((100 - pwr) // 10)`` 精确显示 ``1/512`` / ``1/1024`` 与小数 ``1.0`` / ``0.0``。
2. **``overdrive_11``（默认开启，关闭后缀 ``no11``）**：
   - 途径 A 安全满放档 **1.1/1**（**绝不升压**，零电压改动！支持机顶 M + 2.4G 接收引闪 RX ``0xFE`` + 光控 S1/S2 + 主控发射 TX ``0xFE``）：
     * 使用冷启动自动清零（``EXT_INIT_MAGIC=0xA5`` 守卫）的独立 1 字节 ``OD11_FLAG``，
       严格维持 ``1/2+0.9 <-> 1/1 (原版脉宽与 "1/1" 显示) <-> 1.1/1 (安全满放脉宽与 "1.1/1" 显示)``，绝不跳过 ``1/1``！
     * 仅在 ``OD11_FLAG==1`` 且 Manual ``1/1`` 时拉长 IGBT 满放脉宽（V100/V480/V1midN: ``4500 -> 7200µs``；
       Lux Master: ``3500 -> 5600µs`` / ``4500 -> 7200µs``）并放宽低压补偿上限至 ``7200µs``（普通档保持原版 ``5500µs``）；
     * 每次切换 ``OD11_FLAG`` 立即失效 UI 脏检查缓存，确保 ``1/1 <-> 1.1/1`` 屏幕实时刷新；分数模式显示 ``1.1/1``、小数模式显示 ``11.0``，全字库零豆腐块。
3. **``ui_redesign``（默认开启，关闭后缀 ``noui``）**：
   - 全 12 台在主屏顶栏空闲区注入高对比度圆角 ``KEY`` 锁定状态徽章（``lv_obj_is_valid`` 安全防悬空指针）：
     * KEY ON 显示醒目翠绿 ``KEY`` 徽章；KEY OFF（未启用 ``touch_ui`` 时）自动隐藏恢复 100% 原版界面，
       完整保留原版所有顶栏与主卡元素。
4. **``touch_ui``（默认开启，关闭后缀 ``notouch``，适用于 11 台触屏机顶灯 V100×5 / V480×5 / V1mid N）**：
   - 顶栏空闲区提供直接触屏点击的 ``KEY`` 开关胶囊（点击翻转 ``flag_addr`` 并置 ``prev_id=0xFF`` 即时生效）
     与 ``TTL / M / RPT`` 模式切换胶囊（点击循环切换闪光模式并自动清理 ``OD11_FLAG``），全字符经真机字库零豆腐块校验。
5. **``led_flash_mode``（默认开启，关闭后缀 ``noflash``，适用于 11 台内置 LED 造型灯机顶灯 V100×5 / V480×5 / V1mid N）**：
   - （注：Lux Master 硬件无内置 LED 造型灯，``0x0800A0F0/0x0800A138`` 为 LCD 背光休眠/唤醒，不提供该选项）
   - 顶栏提供 ``FL`` 触屏切换胶囊控制独立 ``LED_FLASH_EN`` 状态：
     * 空闲态自动将造型灯 DAC 输出压至 ``0%`` 并关闭 DAC，但完整保留 ``mod_on_ram`` 与 ``mod_lvl_ram`` 目标亮度；
     * 拍摄/热靴/2.4G/光引闪触发瞬间（全部 3–4 路触发点）立即恢复 ``ramp_tbl[mod_lvl_ram]`` 目标亮度并使能 DAC；
     * 曝光窗口结束后由 ``mod_tick`` 自动归 ``0%`` 并关闭 DAC。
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

from families.transmitter import number_option
import antireplay  # noqa: E402
import common  # noqa: E402
import container  # noqa: E402
from families.lvgl_menu_font import build_ar_title_font  # noqa: E402
import native_ttl_rx as nttl_rx  # noqa: E402
from families import compact_preferences as prefs  # noqa: E402
from families import hss_cm4, hss_touch, shoot_touch, shoot_v100  # noqa: E402
import speedlite_cm4_native_ttl as sl_nttl  # noqa: E402

BASE = 0x08008000
ORIG_S1_10 = bytes.fromhex("4cf26830611cb0fbf1f4")   # movw r0,#0xC368; adds r1,r4,#1; udiv r4,r0,r1
ORIG_S2_10 = bytes.fromhex("4cf26831401cb1fbf0f4")   # movw r1,#0xC368; adds r0,r0,#1; udiv r4,r1,r0
NOP_2 = b"\x00\xbf"

EXT_CAVE_OFFSET = 0x80       # 相对 spec.cave_addr 偏移（0x00..0x7F 留给既有同步字与点击桩）
EXT_INIT_MAGIC = 0xA5
PERSIST_MAGIC = 0x5A
OD11_PULSE_SL = 7200         # V100 / V480 / V1mid N: 4500 * 1.6 = 7200us（安全满放，绝不升压）
OD11_VCOMP_CAP = 7200        # 低压补偿安全上限（OD11=1 时 7200us；OD11=0 保持原版 5500us = 0x157C）
OD11_PULSE_LM_1 = 5600       # Lux Master Path1: 3500 * 1.6 = 5600us（绝不升压）
OD11_PULSE_LM_2 = 7200       # Lux Master Path2: 4500 * 1.6 = 7200us（绝不升压）
LED_FLASH_HOLD_TICKS = 16    # 造型灯闪光曝光保持 tick 数（曝光结束归 0%）
VER_ORIG_8 = b"V%d.%d%d"
VER_NEW_8 = b"V9.1.2\x00\x00"

AR_OFF_TITLE = 0x30          # u32: Speedlight 抗重放标题对象，紧随光控指针

# 抗重放 ext_sram 布局（位于 16 组按钮/标签表 +0x40..+0xBF 之后的 +0xC0..+0x113，共 84 B）
AR_OFF_FLAG = 0xC0           # u8: AR_FLAG（Flash 持久化，默认 0 关闭）
AR_OFF_ATK = 0xC1            # u8: ATK_FLAG（重放/验签失败告警标志）
AR_OFF_APPLIED = 0xC2        # u8: CC2500 硬件已生效的抗重放状态（0/1）
AR_OFF_ROW = 0xC4            # u32: Speedlight Anti-Replay 行指针 / Lux Master AR 按钮指针
AR_OFF_VAL = 0xC8            # u32: Speedlight Anti-Replay 值指针 / Lux Master AR 标签指针
AR_OFF_TX_CTR = 0xCC         # u32: 24-bit 单调发射计数器（冷启动初值 0x40 = Epoch 1）
AR_OFF_LAST_CTR = 0xD0       # 4 x u32 (16B): 4 机位独立接收窗 last_ctr[0..3]
AR_OFF_CAND_CTR = 0xE0       # 4 x u32 (16B): KeeLoq 双帧重同步候选 cand_ctr[0..3]（初值 0xFFFFFFFF）
AR_OFF_RX_BUF = 0xF0         # 12B: CC2500 RX FIFO 原始 12 字节帧缓存
NTTL_PROFILE = 0xFC          # +FC..FD: active, saved profile in the gap between buffers
AR_OFF_TX_BUF = 0x100        # 12B: CC2500 TX FIFO 打包 12 字节安全帧缓存
AR_OFF_XY = 0x10C            # 8B: SPECK-64/128 {x, y} 原地运算区
NTTL_OFF_STATE = 0x114       # 4B: 多品牌 Native TTL 2.4G RF v1 状态 [hdr, wire, mask, eff]
NTTL_SUB_ORIG4 = bytes.fromhex("a1f1b000")  # sub.w r0, r1, #0xb0

# 全 12 款 CM4_V100 经 Capstone 逐条反汇编核实的 2.4G rx_dispatch 与 case 0xB9/0xC0 精确地址表
NATIVE_TTL_RX_SPECS: dict[str, dict[str, int]] = {
    "v100c":     {"fn": 0x08016D5C, "sub": 0x08016D6A, "b9": 0x08017212, "done": 0x080172AE, "rx_s": 0x2000038C, "cur_g": 0x20000553, "ttl_arr": 0x20000563, "brand": 0x2000059A},
    "v100n":     {"fn": 0x08017074, "sub": 0x08017082, "b9": 0x08017510, "done": 0x080175AC, "rx_s": 0x2000034C, "cur_g": 0x20000513, "ttl_arr": 0x20000523, "brand": 0x2000055A},
    "v100s":     {"fn": 0x08017880, "sub": 0x0801788E, "b9": 0x08017D1C, "done": 0x08017DB8, "rx_s": 0x2000038C, "cur_g": 0x20000555, "ttl_arr": 0x20000565, "brand": 0x2000059C},
    "v100f":     {"fn": 0x08017C80, "sub": 0x08017C8E, "b9": 0x0801811C, "done": 0x080181B8, "rx_s": 0x2000033C, "cur_g": 0x20000503, "ttl_arr": 0x20000513, "brand": 0x2000054C},
    "v100o":     {"fn": 0x08017184, "sub": 0x08017192, "b9": 0x08017620, "done": 0x080176BC, "rx_s": 0x2000038C, "cur_g": 0x2000054D, "ttl_arr": 0x2000055D, "brand": 0x20000597},
    "v480c":     {"fn": 0x0801711C, "sub": 0x0801712A, "b9": 0x080175E4, "done": 0x08017680, "rx_s": 0x200003A0, "cur_g": 0x200005AF, "ttl_arr": 0x200005BF, "brand": 0x200005F6},
    "v480n":     {"fn": 0x08017268, "sub": 0x08017276, "b9": 0x0801770C, "done": 0x080177A8, "rx_s": 0x20000360, "cur_g": 0x2000056B, "ttl_arr": 0x2000057B, "brand": 0x200005B2},
    "v480s":     {"fn": 0x080179A4, "sub": 0x080179B2, "b9": 0x08017E48, "done": 0x08017EE4, "rx_s": 0x200003A0, "cur_g": 0x200005AD, "ttl_arr": 0x200005BD, "brand": 0x200005F4},
    "v480f":     {"fn": 0x08017DFC, "sub": 0x08017E0A, "b9": 0x080182A0, "done": 0x0801833C, "rx_s": 0x20000350, "cur_g": 0x2000055B, "ttl_arr": 0x2000056B, "brand": 0x200005A4},
    "v480o":     {"fn": 0x080172EC, "sub": 0x080172FA, "b9": 0x08017790, "done": 0x0801782C, "rx_s": 0x200003A0, "cur_g": 0x200005A5, "ttl_arr": 0x200005B5, "brand": 0x200005EE},
    "v1midn":    {"fn": 0x08016FFC, "sub": 0x0801700A, "b9": 0x080174A0, "done": 0x0801753C, "rx_s": 0x20000360, "cur_g": 0x2000056B, "ttl_arr": 0x2000057B, "brand": 0x200005B2},
    "luxmaster": {"fn": 0x0800DC34, "sub": 0x0800DC42, "b9": 0x0800DFFA, "done": 0x0800E0C2, "rx_s": 0x200000CE, "cur_g": 0x20000177, "ttl_arr": 0x200001CF, "brand": 0x2000016D},
}

# Lux Master 1/1024..1/256-0.1 安全单调扩展脉宽段（20 项，最低安全下限 20us / 24us，零升压）
LM_EXT_LOW20_M1 = (
    20, 21, 21, 22, 23, 24, 24, 25, 26, 27,
    28, 29, 30, 31, 32, 33, 35, 36, 37, 39,
)
LM_EXT_LOW20_T2_PULSE = (
    24, 25, 26, 27, 28, 29, 30, 31, 32, 33,
    34, 35, 36, 37, 38, 40, 41, 43, 44, 46,
)

# RGB565 配色常量（零需运行时换算，高对比易读）
COL_BLACK = 0x0000
COL_WHITE = 0xFFFF
COL_RED = 0xF800        # #FF0000 鲜红（ATK 重放告警）
COL_CYAN = 0x07DF       # #00FAFF 青（KEY+AR 抗重放激活）
COL_GREEN = 0x064A      # #00C850 翠绿（KEY ON）
COL_SLATE = 0x2104      # #202020 深灰底（未激活触控胶囊）
COL_GRAY = 0x8410       # #808080 浅灰字
COL_AZURE = 0x045F      # #0088FF 蓝（TTL）
COL_AMBER = 0xD320      # #D06400 橙（M）
COL_VIOLET = 0x819F     # #8030FF 紫（RPT / Anti-Replay 图标）
COL_GOLD = 0xFD40       # #FFA800 金（FL 空闲待发）
COL_YELLOW = 0xFFE0     # #FFFF00 亮黄（FL 触发曝光中）
COL_DARK_CARD = 0x2945  # #282828 深灰底（16 组未选中卡片）
COL_LM_OFF = 0x31A6     # #363636 深灰底（LM 圆形 KEY/AR 关按钮）

# ===========================================================================
# 公共选项声明（供各设备模块复用）
# ===========================================================================

OPT_UNLOCK_1024 = {
    "id": "unlock_1024",
    "type": "bool",
    "default": True,
    "label": "解锁 1/1024 超低功率输出（含 1/512 与 1/1024 +0.x）",
    "description": (
        "安全拓展 Manual 与 Multi 功率下限至 1/1024（0x00=1/1..0x50=1/256..0x5A=1/512..0x64=1/1024）："
        "启用 101 档单调 IGBT 安全脉宽表并保护 HSS/电压表不越界，同步拓展拨轮/滑块/进度条/2.4G 上限，"
        "主屏与 Multi 清晰无重叠渲染 1/512 与 1/1024（含小数 1.0/0.0）。"
    ),
    "filename_tag": {False: "no1024"},
}

OPT_OVERDRIVE_11 = {
    "id": "overdrive_11",
    "type": "bool",
    "default": True,
    "label": "1.1/1 安全满放压榨档（绝不升压，严格保留 1/1）",
    "description": (
        "途径 A 安全满放超频档：绝不修改电容充电高压，使用独立 1 字节 OD11_FLAG 严格维持 "
        "1/2+0.9 ↔ 1/1(原版脉宽与 1/1 显示) ↔ 1.1/1(安全满放脉宽与 1.1/1 显示)，绝不跳过 1/1；"
        "仅在 1.1/1 档拉长 IGBT 满放脉宽约 1.6× 并同步放宽低压补偿上限，分数显示 1.1/1、小数显示 11.0。"
    ),
    "filename_tag": {False: "no11"},
}

OPT_UI_REDESIGN = {
    "id": "ui_redesign",
    "type": "bool",
    "default": True,
    "label": "主屏顶栏 KEY 锁定徽章与 1/1024・1.1/1 清晰显示",
    "description": (
        "完整保留原版全部顶栏与主屏功能元素，在顶栏空白区融入醒目高对比 KEY 状态徽章"
        "（KEY ON 翠绿高亮显示，KEY OFF 自动恢复原版洁净界面），经 lv_obj_is_valid 与字库零豆腐块校验。"
    ),
    "filename_tag": {False: "noui"},
}

OPT_TOUCH_UI = {
    "id": "touch_ui",
    "type": "bool",
    "default": True,
    "label": "触摸屏直点切换 KEY ON/OFF 与闪光模式（TTL/M/RPT）",
    "description": (
        "在彩屏顶栏空闲区挂载可点击的 KEY 切换胶囊与 TTL/M/RPT 模式胶囊："
        "直接点按即可开关密钥模式（即时刷新 CC2500 同步字）或切换闪光模式，全字符零豆腐块校验。"
    ),
    "filename_tag": {False: "notouch"},
}

OPT_LED_FLASH_MODE = {
    "id": "led_flash_mode",
    "type": "bool",
    "default": True,
    "label": "LED 造型灯闪光模式（空闲 0% 保留亮度・引闪瞬亮・结束归 0%）",
    "description": (
        "为内置 LED 造型灯新增常亮灯闪光模式（顶栏 FL 胶囊直点切换）："
        "开启后空闲自动压低 DAC 输出至 0% 但完整保留原版目标亮度档位；热靴/2.4G/光引闪触发瞬间"
        "恢复目标亮度辅助曝光，曝光结束后自动归 0%。"
    ),
    "filename_tag": {False: "noflash"},
}


def make_speedlight_options() -> list[dict]:
    """返回 11 台内置 LED 触屏机顶灯（V100×5 / V480×5 / V1mid N）的标准选项列表。"""
    return [
        dict(OPT_UNLOCK_1024),
        dict(OPT_OVERDRIVE_11),
        dict(OPT_UI_REDESIGN),
        dict(OPT_TOUCH_UI),
        dict(OPT_LED_FLASH_MODE),
        dict(antireplay.ANTI_REPLAY_OPTION),
        dict(sl_nttl.OPT_NATIVE_TTL),
        number_option(),
    ]


def make_luxmaster_options() -> list[dict]:
    """返回 Lux Master（无内置 LED 造型灯）的标准 4 选项列表。"""
    return [
        dict(OPT_UNLOCK_1024),
        dict(OPT_OVERDRIVE_11),
        dict(OPT_UI_REDESIGN),
        dict(antireplay.ANTI_REPLAY_OPTION),
    ]


# ===========================================================================
# 规格数据结构
# ===========================================================================

@dataclass(frozen=True)
class SyncSite:
    fn: int
    movw: int
    resume: int
    orig10: bytes
    pre_bl: int | None = None


@dataclass(frozen=True)
class ClickHookV100:
    click_m_addr: int
    click_m_orig: bytes
    click_ft_addr: int
    click_ft_orig: bytes
    flag_offset: int


@dataclass(frozen=True)
class ClickHookLux:
    addr: int
    orig: bytes
    displaced_lit: int


@dataclass(frozen=True)
class ReaderMask:
    addr: int
    orig: bytes
    new: bytes
    desc: str


@dataclass(frozen=True)
class FireBlankHook:
    cmp1_va: int
    orig4: bytes
    skip_va: int


@dataclass(frozen=True)
class SonyGuardSpec:
    """Sony MI 热靴协议防越界钳位与回波保护规格（V100-S / V480-S）。

    Sony内置副控（HVL-F60RM2 能力声明 ``66 2E D0``）原生支持最暗 ``0x50`` (1/256 -> ``0x40 0x20``)。
    直接经 SPI3 发送 ``0x51..0x64`` (1/512..1/1024) 或 ``0xFF`` (OFF 溢出为 ``0x48 0x2E``)
    超出Sony协议上限，可导致Sony机身 MI 热靴异常、死机或重启。
    在 SPI3 组包校验前将 M/Multi 钳位至 ``<= 0x50``（完整保留 TTL FEC），
    同时在 ``sony_rx_parse`` 收到Sony副控回波 ``0x50`` 时保护本机 ``0x51..0x64`` 不被回弹，
    且保留从Sony机身菜单向上调亮（``< 0x50``）的双向控制能力。
    """
    tx_d1_va: int
    n_groups: int
    rx_multi_va: int
    rx_m_store_va: int
    rx_m_store_orig4: bytes
    rx_m_done_va: int
    rx_grp_va: int
    rx_grp_orig: bytes
    rx_m_hi_va: int = 0
    skip_rx_m_store: bool = False


@dataclass(frozen=True)
class AntiReplaySpec:
    """CC2500 三层抗重放精确钩子地址规格（Speedlight 含收发，Lux Master 仅接收）。"""
    ch_fn: int
    ch_hook_va: int
    ch_hook_orig4: bytes
    ch_resume_va: int
    ch_freq2_tbl: int
    ch_freq1_tbl: int
    ch_freq0_tbl: int
    ch_ram_addr: int
    rx_1a_va: int
    rx_1a_beq_tgt: int
    rx_1a_orig6: bytes
    rx_hook_va: int
    rx_hook_orig4: bytes
    rx_resume_va: int
    rx_cs_wait: int
    rx_tx_byte: int
    rx_spi_rx: int
    rx_gpio_set: int          # 0 表示 Lux Master（直接执行 str.w sl, [fp] 拉高 CS）
    rx_cs_pin: int
    tx_hook_va: int = 0
    tx_orig4: bytes = b""
    tx_buf_ram: int = 0
    tx_delay_va: int = 0
    tx_delay_orig4: bytes = b""


@dataclass(frozen=True)
class SpeedlightExtSpec:
    """V100×5 / V480×5 / V1mid N 扩展功能精确二进制地址规格。"""
    ext_sram: int
    is_v100: bool
    m81_va: int
    m101_va: int
    min_floor: int
    # LUT 查表函数
    m_lookup_va: int
    m_lookup_rsb_va: int
    m_lookup_lit_va: int
    multi_lookup_va: int
    multi_lookup_rsb_va: int
    multi_lookup_lit_va: int
    # M_fire 与低压补偿
    mfire_m81_lit_va: int
    mfire_rsb0_va: int
    mfire_rsb0_orig: bytes
    mfire_rsb1_va: int
    mfire_rsb1_orig: bytes
    mfire_hook_va: int
    mfire_pulse_reg: int
    mfire_hook_orig6: bytes
    vcomp_va: int
    vcomp_reg1: int
    vcomp_reg2: int
    vcomp_orig14: bytes
    svcomp_va: int
    svcomp_reg1: int
    svcomp_reg2: int
    svcomp_orig14: bytes
    # 4 处 81 档 HSS/电压表安全钳位
    hss_clamps: tuple[int, ...]
    # 步进函数与核心状态 RAM
    step_pwr_va: int
    step_pwr_orig4: bytes
    step_multi_va: int
    step_multi_orig4: bytes
    mode_byte_ram: int
    m_arr_ram: int
    multi_arr_ram: int
    cur_grp_ram: int
    # 1/1024 立即数拓展点 (va, orig_bytes, new_bytes, tag)
    imm_patches: tuple[tuple[int, bytes, bytes, str], ...]
    # M / Multi 渲染
    m_render_va: int
    m_render_rsb5a_va: int
    m_render_post_tbb_va: int
    m_render_disp_ram: int
    m_render_denom_off: int
    m_render_rem_off: int
    m_render_set1_va: int
    m_render_set1_orig8: bytes
    m_render_dec10_va: int
    m_render_dec10_orig8: bytes
    multi_render_va: int
    multi_render_rsb5a_va: int
    multi_render_post_tbb_va: int
    multi_render_disp_ram: int
    multi_render_denom_off: int
    # 顶栏与 LVGL API
    topbar_create_va: int
    topbar_upd_va: int
    tu_lit_r6: int
    tu_lit_r4: int
    ui_font: int
    main_frac_font: int
    num1_font: int
    denom_font: int
    lv_is_valid: int
    lv_lbl_create: int
    lv_set_text: int
    lv_set_text_fmt: int
    lv_set_pos: int
    lv_set_size: int
    lv_bg_color: int
    lv_bg_opa: int
    lv_text_color: int
    lv_text_font: int
    lv_text_align: int
    lv_radius: int
    lv_add_flag: int
    lv_clear_flag: int
    lv_add_event_cb: int
    lv_event_get_code: int
    # LED 造型灯闪光模式
    mod_tick_va: int
    mod_on_ram: int
    mod_lvl_ram: int
    mod_blank_ram: int
    mod_inter_ram: int
    ramp_tbl_va: int
    ramp_state_ram: int
    dac_ch: int
    dac_set_val_va: int
    dac_enable_bl: int
    dac_disable_bl: int
    fire_blank_hooks: tuple[FireBlankHook, ...]
    # 版本号 V9.1.2 (3 处 "V%d.%d%d")
    ver_sites: tuple[int, ...]
    # 独立设置菜单项（KEY + No Optical / 关闭光控）
    menu_append_bl_va: int
    menu_append_orig4: bytes
    menu_titles_va: int
    menu_val_upd_va: int
    menu_val_callers: tuple[int, ...]
    menu_create_row_va: int
    menu_row_w: int
    menu_row_h: int
    menu_cont_off: int
    menu_font: int
    menu_ui_struct: int
    menu_rows_struct: int
    menu_click_hook_va: int
    menu_click_orig6: bytes
    lang_off: int
    lv_get_child_va: int
    lv_align_va: int
    lv_border_w_va: int
    lv_rgb_conv: int
    # 关闭光控引闪开关（v100c/n/s/f 在设置菜单行；v100o/v480*/v1midn 在下拉快捷磁贴）
    ph_in_settings: bool
    ph_row_idx: int
    qt_titles_va: int
    qt_callers: tuple[int, ...]
    ph_tile_struct: int
    ph_set_off: int
    opt_mode_ram: int
    # Flash 持久化与恢复出厂设置
    flash_last_off: int
    pack_hook_va: int
    pack_orig6: bytes
    unpack_hook_va: int
    unpack_orig4: bytes
    save_flag_addr: int
    freset_ret_va: int
    freset_ret_orig4: bytes
    # 2.4G 接收引闪 RX 0xFE & 主控发射 TX 0xFE & UI 脏检查缓存
    rf_rx_m_va: int
    rf_rx_m_orig4: bytes
    rf_rx_m_done_va: int
    rf_tx_a9_tail_va: int
    rf_tx_a9_orig4: bytes
    rf_tx_send_va: int
    prev_m_arr_ram: int
    # 16 组拓展（A..F, 0..9）
    rf_rx_grp_ram: int
    grp_cur_base: int
    grp_set_off: int
    grp_badge_create_fn: int
    grp_badge_ok_va: int
    grp_badge_font_lit: int
    grp_badge_font_orig: int
    grp_badge_upd_fn: int
    grp_badge_upd_sub: int
    grp_hl_fn: int
    grp_color_tbl_ram: int
    grp_ui_struct_ram: int
    grp_picker_loop_va: int
    grp_picker_loop_orig6: bytes
    grp_picker_resume_va: int
    grp_picker_cb_va: int
    grp_picker_cb_hook_va: int
    grp_picker_cb_orig4: bytes
    grp_picker_cb_resume_va: int
    grp_create_box_fn: int
    boot_grp_va: int
    boot_grp_orig4: bytes
    boot_grp_resume_va: int
    btn_grp_start_va: int
    btn_grp_end_va: int
    # 1/1024 防溢出动态缩字（主屏/从灯/主控卡片/Multi 零裁剪）
    dec_mode_ram: int
    denom_big1024_font: int
    denom_1024_font: int
    # CC2500 三层抗重放精确钩子地址
    ar: AntiReplaySpec | None = None
    # Sony MI 热靴协议防越界钳位与回波保护（仅 Sony 机身机型：V100-S / V480-S）
    sony_guard: SonyGuardSpec | None = None
    # T.hiery V100 RC9 社区基线融合参数（零冲突串联 unpack、独立持久化字节、跳过已由基线原生实现的 16 组与 Direct EV TTL）
    thiery_unpack_va: int = 0
    thiery_persist_off: int = -1
    thiery_persist_mask_r1_off: int = -1
    skip_16grp: bool = False
    skip_nttl: bool = False


@dataclass(frozen=True)
class LuxMasterExtSpec:
    """Lux Master V1.02 扩展功能精确二进制地址规格（无内置 LED 造型灯）。"""
    ext_sram: int
    m81_va: int
    t2_va: int
    m_lookup_va: int
    multi_lookup_va: int
    idx_ram: int
    mode_byte_ram: int
    m_arr_ram: int
    multi_arr_ram: int
    cur_grp_ram: int
    vcomp_va: int
    vcomp_orig14: bytes
    enc_inc_va: int
    enc_dec_va: int
    enc_inc_m_va: int
    enc_inc_m_resume: int
    enc_inc_m_orig4: bytes
    enc_dec_m_va: int
    enc_dec_m_resume: int
    enc_dec_m_orig4: bytes
    enc_inc_multi_va: int
    enc_inc_multi_resume: int
    enc_inc_multi_orig4: bytes
    enc_dec_multi_va: int
    enc_dec_multi_resume: int
    enc_dec_multi_orig4: bytes
    imm_patches: tuple[tuple[int, bytes, bytes, str], ...]
    m_render_va: int
    m_render_rsb50_va: int
    m_render_post_tbb_va: int
    m_render_set1_va: int
    m_render_set1_orig8: bytes
    m_render_dec10_va: int
    m_render_dec10_orig6: bytes
    multi_render_va: int
    multi_render_rsb50_va: int
    multi_render_post_tbb_va: int
    disp_state_ram: int
    topbar_create_va: int
    topbar_upd_va: int
    ui_font: int
    main_frac_font: int
    lv_is_valid: int
    lv_lbl_create: int
    lv_set_text: int
    lv_set_text_fmt: int
    lv_set_pos: int
    lv_set_size: int
    lv_bg_color: int
    lv_bg_opa: int
    lv_text_color: int
    lv_text_font: int
    lv_text_align: int
    lv_radius: int
    lv_add_flag: int
    lv_clear_flag: int
    # 新增：独立 KEY 按钮、Flash 持久化、V9.1.2、16 组、HSS 钳位、2.4G 0xFE 接收
    ver_site: int
    ver_font: int
    grp_font_lit: int
    grp_font_orig: int
    grp_font_new: int
    lv_btn_create: int
    lv_obj_create: int
    lv_align: int
    lv_add_event_cb: int
    lv_event_get_code: int
    lv_roller_get_sel: int
    save_flag_addr: int
    ui_redraw_addr: int
    rf_rx_grp_ram: int
    rf_mode_ram: int
    setting_p3_hook_va: int
    setting_p3_orig8: bytes
    pack_key_va: int
    pack_key_orig4: bytes
    unpack_key_va: int
    unpack_key_orig4: bytes
    freset_bl_va: int
    freset_orig4: bytes
    freset_target_va: int
    hss_rsb50_va: int
    rf_rx_m_va: int
    rf_rx_m_orig4: bytes
    rf_rx_m_done_va: int
    grp_str1_va: int
    grp_str1_orig8: bytes
    grp_str2_va: int
    grp_str2_orig4: bytes
    grp_roller_idx_vas: tuple[int, ...]
    grp_boot_cmp_va: int
    grp_sync_va: int
    grp_sync_orig10: bytes
    grp_cb_va: int
    grp_cb_orig4: bytes
    grp_char_va: int
    grp_char_orig4: bytes
    dec_mode_ram: int
    denom_1024_font: int
    ar: AntiReplaySpec | None = None


@dataclass(frozen=True)
class FamilySpec:
    device_id: str
    model: str
    version: str
    file_size: int
    payload_size: int
    file_sha256: str
    payload_sha256: str
    is_g3_container: bool
    embedded_name: str | None
    s2: SyncSite
    s1: SyncSite | None
    write_reg: int
    delay_us: int
    cs_wait: int
    strobe: int
    post_fn: int | None
    cave_addr: int
    flag_addr: int
    flag_on_val: int
    settings_base: int
    rf_cfg_base: int
    id_addr: int
    prev_id_addr: int
    click_v100: ClickHookV100 | None
    click_lux: ClickHookLux | None
    reader_masks: tuple[ReaderMask, ...]
    ext_sl: SpeedlightExtSpec | None = None
    ext_lm: LuxMasterExtSpec | None = None


# ===========================================================================
# Thumb / Thumb-2 指令编码器与微型汇编器（仅依赖标准库）
# ===========================================================================

def _t_movw(rd: int, imm16: int) -> bytes:
    """Thumb-2 ``MOVW Rd, #imm16`` (T3)。"""
    imm16 &= 0xFFFF
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    hw1 = 0xF240 | (i << 10) | imm4
    hw2 = (imm3 << 12) | ((rd & 0xF) << 8) | imm8
    return struct.pack("<HH", hw1, hw2)


def _t_movt(rd: int, imm16: int) -> bytes:
    """Thumb-2 ``MOVT Rd, #imm16`` (T1)。"""
    imm16 &= 0xFFFF
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    hw1 = 0xF2C0 | (i << 10) | imm4
    hw2 = (imm3 << 12) | ((rd & 0xF) << 8) | imm8
    return struct.pack("<HH", hw1, hw2)


def _t_branch_w(addr: int, target: int, link: bool) -> bytes:
    """Thumb-2 32 位 ``B.W`` (T4, link=False) 或 ``BL`` (T1, link=True)。"""
    off = target - (addr + 4)
    assert -0x1000000 <= off <= 0xFFFFFE and (off & 1) == 0, (
        hex(addr), hex(target), hex(off))
    s = 1 if off < 0 else 0
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = ((~i1) ^ s) & 1
    j2 = ((~i2) ^ s) & 1
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = (0xD000 if link else 0x9000) | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def _t_bw(addr: int, target: int) -> bytes:
    return _t_branch_w(addr, target, link=False)


def _t_bl(addr: int, target: int) -> bytes:
    return _t_branch_w(addr, target, link=True)


def _t_ldr_lit(rt: int, addr: int, target: int) -> bytes:
    """Thumb-1 ``LDR Rt, [PC, #imm8*4]``。"""
    pc = (addr + 4) & ~3
    diff = target - pc
    assert diff >= 0 and (diff & 3) == 0 and (diff // 4) <= 0xFF, (
        hex(addr), hex(target), diff)
    return struct.pack("<H", 0x4800 | ((rt & 7) << 8) | (diff // 4))


def _t_adr(rd: int, addr: int, target: int) -> bytes:
    """Thumb-1 ``ADR Rd, label`` (T1, 4 字节对齐，前向 0..1020)。"""
    pc = (addr + 4) & ~3
    diff = target - pc
    assert diff >= 0 and (diff & 3) == 0 and (diff // 4) <= 0xFF, (
        hex(addr), hex(target), diff)
    return struct.pack("<H", 0xA000 | ((rd & 7) << 8) | (diff // 4))


def _t_bcond(addr: int, target: int, cond: int) -> bytes:
    off = target - (addr + 4)
    assert -256 <= off <= 254 and (off & 1) == 0, (hex(addr), hex(target), off)
    return struct.pack("<H", 0xD000 | ((cond & 0xF) << 8) | ((off // 2) & 0xFF))


def _t_bcond_w(addr: int, target: int, cond: int) -> bytes:
    """Thumb-2 ``B<c>.W`` (T3, ±1 MiB)。"""
    off = target - (addr + 4)
    assert -0x100000 <= off <= 0xFFFFE and (off & 1) == 0, (hex(addr), hex(target), off)
    s = 1 if off < 0 else 0
    j2 = (off >> 19) & 1
    j1 = (off >> 18) & 1
    imm6 = (off >> 12) & 0x3F
    imm11 = (off >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | ((cond & 0xF) << 6) | imm6
    hw2 = 0x8000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def _t_bne(addr: int, target: int) -> bytes:
    return _t_bcond(addr, target, 1)


def _t_b_short(addr: int, target: int) -> bytes:
    """Thumb-1 ``B`` (T2)。"""
    off = target - (addr + 4)
    assert -2048 <= off <= 2046 and (off & 1) == 0, (hex(addr), hex(target), off)
    return struct.pack("<H", 0xE000 | ((off // 2) & 0x7FF))


def _t_cbz(rn: int, addr: int, target: int, nz: bool = False) -> bytes:
    off = target - (addr + 4)
    assert 0 <= rn <= 7 and 0 <= off <= 126 and (off & 1) == 0, (hex(addr), hex(target), off)
    i = (off >> 6) & 1
    imm5 = (off >> 1) & 0x1F
    return struct.pack("<H", (0xB900 if nz else 0xB100) | (i << 9) | (imm5 << 3) | rn)


def _t_movs_imm(rd: int, imm8: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2000 | ((rd & 7) << 8) | (imm8 & 0xFF))


def _t_cmp_imm(rn: int, imm8: int) -> bytes:
    assert 0 <= rn <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2800 | ((rn & 7) << 8) | (imm8 & 0xFF))


def _t_ldrb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
    return struct.pack("<H", 0x7800 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))


def _t_strb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
    return struct.pack("<H", 0x7000 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))


def _t_eors(rdn: int, rm: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4040 | (rm << 3) | rdn)


def _t_and_imm_7f(rd: int, rn: int) -> bytes:
    assert 0 <= rd <= 12 and 0 <= rn <= 12
    return struct.pack("<HH", 0xF000 | rn, (rd << 8) | 0x7F)


_COND_MAP = {
    "eq": 0, "ne": 1, "hs": 2, "cs": 2, "lo": 3, "cc": 3,
    "mi": 4, "pl": 5, "vs": 6, "vc": 7, "hi": 8, "ls": 9,
    "ge": 10, "lt": 11, "gt": 12, "le": 13,
}


class T2Asm:
    """轻量级 Thumb-2 汇编器（纯标准库，支持局部/分段字面量池与标签解析）。"""

    def __init__(self, base_va: int) -> None:
        assert (base_va & 3) == 0
        self.base = base_va
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self._fixups: list[tuple[int, str, str, object]] = []
        self._pending_lits: list[tuple[int, int, int]] = []      # (off, rt, u32_val)
        self._pending_strs: list[tuple[int, int, bytes]] = []    # (off, rd, cstr_bytes)

    @property
    def pc(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str) -> int:
        assert name not in self.labels, f"duplicate label {name}"
        self.labels[name] = self.pc
        return self.pc

    def align(self, n: int = 4, pad_byte: int = 0x00) -> None:
        while len(self.buf) % n != 0:
            self.buf.append(pad_byte)

    def emit(self, data: bytes) -> None:
        self.buf += data

    def emit16(self, hw: int) -> None:
        self.buf += struct.pack("<H", hw & 0xFFFF)

    def emit32(self, hw1: int, hw2: int) -> None:
        self.buf += struct.pack("<HH", hw1 & 0xFFFF, hw2 & 0xFFFF)

    def nop(self) -> None:
        self.emit16(0xBF00)

    def bx_lr(self) -> None:
        self.emit16(0x4770)

    def push(self, regs: list[int], lr: bool = False) -> None:
        mask = 0
        for r in regs:
            assert 0 <= r <= 7
            mask |= (1 << r)
        self.emit16(0xB400 | (0x100 if lr else 0) | mask)

    def pop(self, regs: list[int], pc: bool = False) -> None:
        mask = 0
        for r in regs:
            assert 0 <= r <= 7
            mask |= (1 << r)
        self.emit16(0xBC00 | (0x100 if pc else 0) | mask)

    def push_w(self, mask16: int) -> None:
        self.emit32(0xE92D, mask16)

    def pop_w(self, mask16: int) -> None:
        self.emit32(0xE8BD, mask16)

    def mov(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 15 and 0 <= rm <= 15
        self.emit16(0x4600 | ((rd & 8) << 4) | (rm << 3) | (rd & 7))

    def movs_i(self, rd: int, imm8: int) -> None:
        self.emit(_t_movs_imm(rd, imm8))

    def movw(self, rd: int, imm16: int) -> None:
        self.emit(_t_movw(rd, imm16))

    def adds_i3(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm3 <= 7
        self.emit16(0x1C00 | (imm3 << 6) | (rn << 3) | rd)

    def subs_i3(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm3 <= 7
        self.emit16(0x1E00 | (imm3 << 6) | (rn << 3) | rd)

    def adds_i8(self, rdn: int, imm8: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
        self.emit16(0x3000 | (rdn << 8) | imm8)

    def subs_i8(self, rdn: int, imm8: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
        self.emit16(0x3800 | (rdn << 8) | imm8)

    def adds_r(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit16(0x1800 | (rm << 6) | (rn << 3) | rd)

    def subs_r(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit16(0x1A00 | (rm << 6) | (rn << 3) | rd)

    def rsb_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= imm8 <= 0xFF
        self.emit32(0xF1C0 | rn, (rd << 8) | imm8)

    def and_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= imm8 <= 0xFF
        self.emit32(0xF000 | rn, (rd << 8) | imm8)

    def bic_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= imm8 <= 0xFF
        self.emit32(0xF020 | rn, (rd << 8) | imm8)

    def orr_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= imm8 <= 0xFF
        self.emit32(0xF040 | rn, (rd << 8) | imm8)

    def eor_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= imm8 <= 0xFF
        self.emit32(0xF080 | rn, (rd << 8) | imm8)

    def orrs(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit16(0x4300 | (rm << 3) | rdn)

    def eors(self, rdn: int, rm: int) -> None:
        self.emit(_t_eors(rdn, rm))

    def muls(self, rdm: int, rn: int) -> None:
        assert 0 <= rdm <= 7 and 0 <= rn <= 7
        self.emit16(0x4340 | (rn << 3) | rdm)

    def udiv(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= rm <= 12
        self.emit32(0xFBB0 | rn, 0xF0F0 | (rd << 8) | rm)

    def mls(self, rd: int, rn: int, rm: int, ra: int) -> None:
        """Rd = Ra - Rn * Rm."""
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= rm <= 12 and 0 <= ra <= 12
        self.emit32(0xFB00 | rn, (ra << 12) | (rd << 8) | 0x0010 | rm)

    def lsrs_r(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit16(0x40C0 | (rm << 3) | rdn)

    def lsrs_i(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 1 <= imm5 <= 31
        self.emit16(0x0800 | (imm5 << 6) | (rm << 3) | rd)

    def lsls_i(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 0 <= imm5 <= 31
        self.emit16(0x0000 | (imm5 << 6) | (rm << 3) | rd)

    def add_sp(self, imm_bytes: int) -> None:
        assert (imm_bytes & 3) == 0 and 0 <= imm_bytes <= 508
        self.emit16(0xB000 | (imm_bytes // 4))

    def ldr_sp(self, rt: int, imm_bytes: int = 0) -> None:
        assert 0 <= rt <= 7 and (imm_bytes & 3) == 0 and 0 <= imm_bytes <= 1020
        self.emit16(0x9800 | (rt << 8) | (imm_bytes // 4))

    def str_sp(self, rt: int, imm_bytes: int = 0) -> None:
        assert 0 <= rt <= 7 and (imm_bytes & 3) == 0 and 0 <= imm_bytes <= 1020
        self.emit16(0x9000 | (rt << 8) | (imm_bytes // 4))

    def uxtb(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit16(0xB2C0 | (rm << 3) | rd)

    def uxth(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit16(0xB280 | (rm << 3) | rd)

    def cmp_i(self, rn: int, imm8: int) -> None:
        self.emit(_t_cmp_imm(rn, imm8))

    def cmp_r(self, rn: int, rm: int) -> None:
        assert 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit16(0x4280 | (rm << 3) | rn)

    def cmp_hi(self, rn: int, rm: int) -> None:
        assert 0 <= rn <= 15 and 0 <= rm <= 15
        self.emit16(0x4500 | ((rn & 8) << 4) | (rm << 3) | (rn & 7))

    def ldrb_i(self, rt: int, rn: int, imm5: int = 0) -> None:
        self.emit(_t_ldrb_imm(rt, rn, imm5))

    def ldrb_w_i(self, rt: int, rn: int, imm12: int = 0) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit32(0xF890 | rn, (rt << 12) | imm12)

    def strb_i(self, rt: int, rn: int, imm5: int = 0) -> None:
        self.emit(_t_strb_imm(rt, rn, imm5))

    def strb_w_i(self, rt: int, rn: int, imm12: int = 0) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit32(0xF880 | rn, (rt << 12) | imm12)

    def ldrb_r(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit16(0x5C00 | (rm << 6) | (rn << 3) | rt)

    def strb_r(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit16(0x5400 | (rm << 6) | (rn << 3) | rt)

    def ldrh_i(self, rt: int, rn: int, imm: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and (imm & 1) == 0 and 0 <= imm <= 62
        self.emit16(0x8800 | ((imm // 2) << 6) | (rn << 3) | rt)

    def ldrh_w_i(self, rt: int, rn: int, imm12: int = 0) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit32(0xF8B0 | rn, (rt << 12) | imm12)

    def strh_i(self, rt: int, rn: int, imm: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and (imm & 1) == 0 and 0 <= imm <= 62
        self.emit16(0x8000 | ((imm // 2) << 6) | (rn << 3) | rt)

    def ldrh_w_lsl(self, rt: int, rn: int, rm: int, shift: int = 1) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= rm <= 12 and 0 <= shift <= 3
        self.emit32(0xF830 | rn, (rt << 12) | (shift << 4) | rm)

    def ldr_i(self, rt: int, rn: int, imm: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and (imm & 3) == 0 and 0 <= imm <= 124
        self.emit16(0x6800 | ((imm // 4) << 6) | (rn << 3) | rt)

    def ldr_w_i(self, rt: int, rn: int, imm12: int = 0) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit32(0xF8D0 | rn, (rt << 12) | imm12)

    def str_i(self, rt: int, rn: int, imm: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and (imm & 3) == 0 and 0 <= imm <= 124
        self.emit16(0x6000 | ((imm // 4) << 6) | (rn << 3) | rt)

    def str_w_i(self, rt: int, rn: int, imm12: int = 0) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit32(0xF8C0 | rn, (rt << 12) | imm12)

    def ldr_r_lsl2(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= rm <= 12
        self.emit32(0xF850 | rn, (rt << 12) | (2 << 4) | rm)

    def str_r_lsl2(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= rm <= 12
        self.emit32(0xF840 | rn, (rt << 12) | (2 << 4) | rm)

    def ldr_lit(self, rt: int, val: int) -> None:
        assert 0 <= rt <= 7
        self._pending_lits.append((len(self.buf), rt, val & 0xFFFFFFFF))
        self.emit16(0x4800 | (rt << 8))

    def ldr_label(self, rt: int, lbl: str, thumb_bit: bool = False) -> None:
        """Load 32-bit address of label (optionally | 1 for Thumb fn ptr) via MOVW+MOVT (无距离限制)。"""
        assert 0 <= rt <= 12
        self._fixups.append((len(self.buf), "mov32_lbl", lbl, (rt, thumb_bit)))
        self.emit32(0xF240, rt << 8)
        self.emit32(0xF2C0, rt << 8)

    def adr_str(self, rd: int, text: str) -> None:
        assert 0 <= rd <= 7
        raw = text.encode("ascii") + b"\x00"
        self._pending_strs.append((len(self.buf), rd, raw))
        self.emit16(0xA000 | (rd << 8))

    def adr_utf8(self, rd: int, text: str) -> None:
        assert 0 <= rd <= 7
        raw = text.encode("utf-8") + b"\x00"
        self._pending_strs.append((len(self.buf), rd, raw))
        self.emit16(0xA000 | (rd << 8))

    def b(self, lbl: str) -> None:
        self._fixups.append((len(self.buf), "b16", lbl, None))
        self.emit16(0xE000)

    def bcond(self, cond: str, lbl: str) -> None:
        self._fixups.append((len(self.buf), "bcond", lbl, _COND_MAP[cond]))
        self.emit16(0xD000)

    def bcond_w(self, cond: str, lbl: str) -> None:
        self._fixups.append((len(self.buf), "bcond_w", lbl, _COND_MAP[cond]))
        self.emit32(0xF000, 0x8000)

    def cbz(self, rn: int, lbl: str) -> None:
        self._fixups.append((len(self.buf), "cbz", lbl, (rn, False)))
        self.emit16(0xB100)

    def cbnz(self, rn: int, lbl: str) -> None:
        self._fixups.append((len(self.buf), "cbz", lbl, (rn, True)))
        self.emit16(0xB900)

    def bw_abs(self, target_va: int) -> None:
        self.emit(_t_bw(self.pc, target_va))

    def bl_abs(self, target_va: int) -> None:
        self.emit(_t_bl(self.pc, target_va))

    def bw(self, lbl: str) -> None:
        self._fixups.append((len(self.buf), "bw", lbl, None))
        self.emit32(0xF000, 0x9000)

    def bl(self, lbl: str) -> None:
        self._fixups.append((len(self.buf), "bl", lbl, None))
        self.emit32(0xF000, 0xD000)

    def flush_pool(self) -> None:
        """把已收集的字面量与字符串对齐写出，防止超过 Thumb-1 PC+1020 限制。"""
        if not self._pending_lits and not self._pending_strs:
            return
        self.align(4)
        # 1) u32 字面量（同段去重）
        lit_vas: dict[int, int] = {}
        for off, rt, val in self._pending_lits:
            if val not in lit_vas:
                self.align(4)
                lit_vas[val] = self.pc
                self.emit(struct.pack("<I", val))
            self.buf[off:off + 2] = _t_ldr_lit(rt, self.base + off, lit_vas[val])
        self._pending_lits.clear()
        # 2) ASCII 字符串（4 字节对齐，同段去重）
        str_vas: dict[bytes, int] = {}
        for off, rd, raw in self._pending_strs:
            if raw not in str_vas:
                self.align(4)
                str_vas[raw] = self.pc
                self.emit(raw)
                self.align(4)
            self.buf[off:off + 2] = _t_adr(rd, self.base + off, str_vas[raw])
        self._pending_strs.clear()

    def finalize(self) -> bytes:
        self.flush_pool()
        for off, kind, lbl, arg in self._fixups:
            assert lbl in self.labels, f"unknown label {lbl}"
            addr = self.base + off
            tgt = self.labels[lbl]
            if kind == "mov32_lbl":
                rt, thumb_bit = arg
                val = tgt | (1 if thumb_bit else 0)
                self.buf[off:off + 4] = _t_movw(rt, val & 0xFFFF)
                self.buf[off + 4:off + 8] = _t_movt(rt, (val >> 16) & 0xFFFF)
            elif kind == "b16":
                self.buf[off:off + 2] = _t_b_short(addr, tgt)
            elif kind == "bcond":
                self.buf[off:off + 2] = _t_bcond(addr, tgt, arg)
            elif kind == "bcond_w":
                self.buf[off:off + 4] = _t_bcond_w(addr, tgt, arg)
            elif kind == "cbz":
                rn, nz = arg
                self.buf[off:off + 2] = _t_cbz(rn, addr, tgt, nz=nz)
            elif kind == "bw":
                self.buf[off:off + 4] = _t_bw(addr, tgt)
            elif kind == "bl":
                self.buf[off:off + 4] = _t_bl(addr, tgt)
        self.align(4, pad_byte=0xFF)
        return bytes(self.buf)


# ===========================================================================
# 基础同步字代码洞构造（保持 0x00..0x67 / 0x3F 100% 向下兼容）
# ===========================================================================

def _off(va: int) -> int:
    return va - BASE


def cave_layout(spec: FamilySpec) -> dict[str, int]:
    """返回基础同步字代码洞内各子块及字面量的虚拟地址与总长度。"""
    c = spec.cave_addr
    assert (c & 3) == 0
    if spec.s1 is not None:
        return {
            "s2": c + 0x00,
            "s1": c + 0x28,
            "set0": c + 0x50,
            "set1": c + 0x54,
            "lit_flag": c + 0x60,
            "lit_prev_id": c + 0x64,
            "size": 0x68,
        }
    return {
        "s2": c + 0x00,
        "lux_click": c + 0x28,
        "lit_flag": c + 0x34,
        "lit_prev_id": c + 0x38,
        "lit_disp": c + 0x3C,
        "size": 0x40,
    }


def build_sync_patch_10(site: SyncSite, target_cave: int) -> bytes:
    blob = _t_bw(site.movw, target_cave) + NOP_2 * 3
    assert len(blob) == 10
    return blob


def _build_sync_cave_block(
    start_va: int,
    site: SyncSite,
    lit_flag_va: int,
    flag_on_val: int,
    key: int,
    id_reg: int,
) -> bytes:
    """构造 40 字节同步字分支代码洞块，KEY ON 计算 ``KEY ^ (ID & 0x7F)``。"""
    assert id_reg in (0, 4)
    buf = bytearray()
    buf += _t_ldr_lit(3, start_va + len(buf), lit_flag_va)
    buf += _t_ldrb_imm(3, 3, 0)
    buf += _t_cmp_imm(3, flag_on_val)
    buf += _t_bne(start_va + len(buf), start_va + 0x16)
    buf += _t_and_imm_7f(id_reg, id_reg)
    if id_reg == 0:
        buf += _t_movw(4, key)
        buf += _t_eors(4, 0)
    else:
        buf += _t_movw(0, key)
        buf += _t_eors(4, 0)
    buf += _t_bw(start_va + len(buf), site.resume)
    assert len(buf) == 0x16
    buf += site.orig10
    buf += _t_bw(start_va + len(buf), site.resume)
    buf += NOP_2 * 2
    assert len(buf) == 0x28
    return bytes(buf)


def build_cave(spec: FamilySpec, key: int) -> bytes:
    """构造基础代码洞二进制块（V100/V480/V1mid_N 为 104 B，Lux Master 为 64 B）。"""
    key = common.validate_key(key)
    lay = cave_layout(spec)
    buf = bytearray()

    buf += _build_sync_cave_block(lay["s2"], spec.s2, lay["lit_flag"], spec.flag_on_val, key, id_reg=0)
    assert len(buf) == 0x28

    if spec.s1 is not None:
        buf += _build_sync_cave_block(lay["s1"], spec.s1, lay["lit_flag"], spec.flag_on_val, key, id_reg=4)
        assert len(buf) == 0x50
        c = spec.cave_addr
        if spec.click_v100 is not None:
            buf += _t_movs_imm(0, 0)
            buf += _t_b_short(c + len(buf), lay["set0"] + 6)
            buf += _t_movs_imm(0, 1)
            buf += _t_strb_imm(0, 1, spec.click_v100.flag_offset)
            buf += _t_ldr_lit(2, c + len(buf), lay["lit_prev_id"])
            buf += _t_movs_imm(3, 0xFF)
            buf += _t_strb_imm(3, 2, 0)
            buf += b"\x70\x47"
        else:
            buf += NOP_2 * 8
        assert len(buf) == 0x60
        buf += struct.pack("<II", spec.flag_addr, spec.prev_id_addr)
    else:
        c = spec.cave_addr
        if spec.click_lux is not None:
            buf += _t_ldr_lit(0, c + len(buf), lay["lit_prev_id"])
            buf += _t_movs_imm(1, 0xFF)
            buf += _t_strb_imm(1, 0, 0)
            buf += _t_ldr_lit(0, c + len(buf), lay["lit_disp"])
            buf += _t_ldrb_imm(0, 0, 0)
            buf += b"\x70\x47"
            disp_lit = spec.click_lux.displaced_lit
        else:
            buf += NOP_2 * 6
            disp_lit = 0
        assert len(buf) == 0x34
        buf += struct.pack("<III", spec.flag_addr, spec.prev_id_addr, disp_lit)

    assert len(buf) == lay["size"], (len(buf), lay["size"])
    return bytes(buf)


# ===========================================================================
# 扩展代码洞构造：Speedlight（11 台 V100 / V480 / V1mid N）
# ===========================================================================

def _emit_ext_ensure_init(
    a: T2Asm,
    ext_sram: int,
    clear_menu_ptrs: bool = False,
    has_ar: bool = False,
    gr_menu: bool = False,
    shoot: bool = False,
) -> None:
    """公共冷启动 SRAM 守卫：
    - 若 [+3] != 0xA5，清零运行期状态（+0..+15、+0x12，可选 +0x14..+0x33 与抗重放运行态）并置 [+3]=0xA5；
    - 若 [+0x13] != 0x5A（unpack 尚未执行时的冷启动兜底），清零 KEY_FLAG(+0x10)/OPT_HIDE_FLAG(+0x11)/AR_FLAG(+0xC0)
      并置 [+0x13]=0x5A；若 [+0x13]==0x5A 则完整保留已从 Flash 解包的持久化标志！
    """
    a.label("ext_ensure_init")
    a.push([0, 1], lr=True)
    a.ldr_lit(0, ext_sram)
    a.ldrb_i(1, 0, 3)
    a.cmp_i(1, EXT_INIT_MAGIC)
    a.bcond("eq", "ext_init_chk_p")
    a.movs_i(1, 0)
    a.str_i(1, 0, 0)
    a.str_i(1, 0, 4)
    a.str_i(1, 0, 8)
    a.str_i(1, 0, 12)
    a.strb_i(1, 0, 0x12)
    a.str_w_i(1, 0, NTTL_OFF_STATE)
    a.str_w_i(1, 0, NTTL_PROFILE)
    if clear_menu_ptrs:
        for off_p in range(0x14, 0x40 if gr_menu or shoot else AR_OFF_TITLE + 4, 4):
            a.str_i(1, 0, off_p)
    if shoot:
        a.ldr_lit(0, prefs.PANEL_STATE)
        a.str_i(1, 0, 0)
        a.ldr_lit(0, ext_sram)
        for off in prefs.POINTERS:
            a.str_w_i(1, 0, off)
    if has_ar:
        a.strb_w_i(1, 0, AR_OFF_ATK)
        a.strb_w_i(1, 0, AR_OFF_APPLIED)
        a.str_w_i(1, 0, AR_OFF_ROW)
        a.str_w_i(1, 0, AR_OFF_VAL)
        for off_c in range(AR_OFF_LAST_CTR, AR_OFF_LAST_CTR + 16, 4):
            a.str_w_i(1, 0, off_c)
        a.movs_i(1, 1 << antireplay.EPOCH_SHIFT)   # TX_CTR 初值 0x40 (Epoch 1)
        a.str_w_i(1, 0, AR_OFF_TX_CTR)
        a.ldr_lit(1, 0xFFFFFFFF)
        for off_c in range(AR_OFF_CAND_CTR, AR_OFF_CAND_CTR + 16, 4):
            a.str_w_i(1, 0, off_c)
    a.movs_i(1, EXT_INIT_MAGIC)
    a.strb_i(1, 0, 3)
    a.label("ext_init_chk_p")
    a.ldrb_i(1, 0, 0x13)
    a.cmp_i(1, PERSIST_MAGIC)
    a.bcond("eq", "ext_init_done")
    a.movs_i(1, 0)
    a.strb_i(1, 0, 0x10)
    a.strb_i(1, 0, 0x11)
    if shoot:
        a.strb_w_i(1, 0, shoot_touch.FLAG)
        a.str_w_i(1, 0, prefs.TX)
    if has_ar:
        a.strb_w_i(1, 0, AR_OFF_FLAG)
    a.movs_i(1, PERSIST_MAGIC)
    a.strb_i(1, 0, 0x13)
    a.label("ext_init_done")
    a.pop([0, 1], pc=True)


def _emit_native_ttl_rx(a: T2Asm, ext_sram: int, nttl: dict[str, int], *, compact=False) -> None:
    """在扩展代码洞中发射多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 统一接收钩子。

    钩子挂在 ``rx_dispatch`` 组过滤之后的 ``sub.w r0, r1, #0xb0`` (4 B)：
    入口 ``r0 = group``（已匹配 ``0x50`` 或本灯 16 组），``r1 = key``，``r2 = val``，``r4 = rx_struct``（严格保留）。
    * ``0xE0`` (group=0x50): 记录品牌会话头 ``hdr`` 至 ``ext_sram + NTTL_OFF_STATE + 0``，干净跳 ``done``；
    * ``0xE1`` (group=0x50): 记录同步/预闪线码至 ``+1``，干净跳 ``done``；
    * ``0xE2..0xE4``: 遥测字节，干净跳 ``done``；
    * ``0xE5``:
      - ``group == 0x50``: 预闪组掩码记录至 ``+2``，不覆盖功率，干净跳 ``done``；
      - ``group != 0x50``: 记录 ``eff_b0`` 至 ``+3``，置 ``brand_ram = 1`` (8 units/EV 解码)，
        直接路由至原版 ``case 0xB9`` 无截断写入 ``ttl_arr[cur_grp]``（支持 0x00..0xFF 至 1/8192）；
    * 其余键（含原版 ``0xB9``）：执行原 ``sub.w r0, r1, #0xb0`` 并跳回 ``sub + 4``，100% 零回归。
    """
    a.label("cave_nttl_rx")
    a.cmp_i(1, nttl_rx.KEY_MIN)
    a.bcond("lo", "nttl_stock")
    a.cmp_i(1, nttl_rx.KEY_MAX)
    a.bcond("hi", "nttl_stock")

    if compact:
        a.ldr_lit(3, ext_sram)
        a.ldrb_w_i(3, 3, prefs.RX)
        a.cmp_i(3, 1)
        a.bcond("eq", "nttl_done")
    a.ldr_lit(3, ext_sram)
    a.cmp_i(1, nttl_rx.KEY_HDR)
    a.bcond("ne", "nttl_chk_e1")
    a.strb_w_i(2, 3, NTTL_OFF_STATE + nttl_rx.NTTL_OFF_HDR)
    a.bw_abs(nttl["done"])

    a.label("nttl_chk_e1")
    a.cmp_i(1, nttl_rx.KEY_WIRE)
    a.bcond("ne", "nttl_chk_e5")
    a.strb_w_i(2, 3, NTTL_OFF_STATE + nttl_rx.NTTL_OFF_WIRE)
    a.bw_abs(nttl["done"])

    a.label("nttl_chk_e5")
    a.cmp_i(1, nttl_rx.KEY_EFF)
    a.bcond("ne", "nttl_done")
    a.cmp_i(0, nttl_rx.GRP_ALL)
    a.bcond("ne", "nttl_e5_pwr")
    a.strb_w_i(2, 3, NTTL_OFF_STATE + nttl_rx.NTTL_OFF_MASK)
    a.bw_abs(nttl["done"])

    a.label("nttl_e5_pwr")
    a.strb_w_i(2, 3, NTTL_OFF_STATE + nttl_rx.NTTL_OFF_EFF)
    cache = ext_sram + NTTL_PROFILE
    nttl_rx.emit_borrow(a, cache, nttl["brand"], a.bcond, a.movs_i)
    a.bw_abs(nttl["b9"])

    a.label("nttl_done")
    a.bw_abs(nttl["done"])

    a.label("nttl_stock")
    nttl_rx.emit_release(a, cache, nttl["brand"], a.bcond, a.movs_i)
    a.emit(NTTL_SUB_ORIG4)              # sub.w r0, r1, #0xb0
    a.bw_abs(nttl["sub"] + 4)
    a.flush_pool()


def _emit_ar_core(
    a: T2Asm,
    spec: FamilySpec,
    ext_sram: int,
    ar: AntiReplaySpec,
    key: int,
    *,
    is_lux: bool = False,
    tx_id: int = 0,
) -> list[tuple[int, bytes, bytes, str]]:
    """向代码洞发射真实三层抗重放机器码（SPECK-64/128 + CC2500 物理层反制 + 4 槽滑动窗/双帧重同步），
    并返回需要挂接的原位补丁项列表（延后待 finalize 后按 label 地址生成）。
    """
    a.flush_pool()

    # 0) 嵌入 128-bit 派生主密钥（16 B）与 88 B 纯 Thumb-1 SPECK-64/128 块加密函数
    a.align(4)
    a.label("ar_k128")
    k0, k1, k2, k3 = antireplay.derive_master_key_128(key)
    a.emit(struct.pack("<4I", k0, k1, k2, k3))

    a.align(4)
    a.label("ar_speck64")
    a.emit(antireplay.emit_speck64_128_thumb1())
    a.align(4)

    # 1) ar_is_active() -> r0 = 1 当且仅当 KEY_FLAG==flag_on_val 且 AR_FLAG==1（保护 r1..r12）
    a.label("ar_is_active")
    a.push([1], lr=True)
    a.bl("ext_ensure_init")
    a.ldr_lit(1, spec.flag_addr)
    a.ldrb_i(0, 1, 0)
    a.cmp_i(0, spec.flag_on_val)
    a.bcond("ne", "ar_act_no")
    a.ldr_lit(1, ext_sram)
    a.ldrb_w_i(0, 1, AR_OFF_FLAG)
    a.cmp_i(0, 1)
    a.bcond("ne", "ar_act_no")
    a.movs_i(0, 1)
    a.pop([1], pc=True)
    a.label("ar_act_no")
    a.movs_i(0, 0)
    a.pop([1], pc=True)

    # 2) ar_crypt_and_tag(r0=x1, r1=in_word, r2=is_tx) -> (r0=out_word, r1=tag32)
    #    100% 对齐 antireplay._compute_ks_and_tag，channel = ([ch_ram_addr] & 0x1F) + 1 (1..32)
    a.label("ar_crypt_and_tag")
    a.push([4, 5, 6, 7], lr=True)
    a.mov(4, 0)                         # r4 = x1
    a.mov(5, 1)                         # r5 = in_word
    a.mov(6, 2)                         # r6 = is_tx
    a.ldr_lit(0, ar.ch_ram_addr)
    a.ldrb_i(0, 0, 0)
    a.and_i(0, 0, 0x1F)
    a.adds_i3(0, 0, 1)                  # human CH 1..32
    a.lsls_i(3, 0, 24)
    a.ldr_lit(0, spec.id_addr)
    a.ldrb_i(0, 0, 0)
    a.lsls_i(0, 0, 16)
    a.orrs(3, 0)
    a.movw(0, 0xA55A)
    a.orrs(3, 0)                        # r3 = y1 = (ch<<24)|(id<<16)|0xA55A
    a.ldr_lit(7, ext_sram + AR_OFF_XY)
    a.str_i(4, 7, 0)                    # xy[0] = x1
    a.str_i(3, 7, 4)                    # xy[1] = y1
    a.mov(0, 7)
    a.ldr_label(1, "ar_k128")
    a.bl("ar_speck64")
    a.ldr_i(2, 7, 0)                    # r2 = ks_hi
    a.ldr_i(3, 7, 4)                    # r3 = ks_lo
    a.mov(0, 5)
    a.eors(0, 3)                        # r0 = out_word = in_word ^ ks_lo
    a.push([0])                         # 保存 out_word
    a.mov(1, 5)                         # RX: c_word = in_word
    a.cbz(6, "act_cw_ready")
    a.mov(1, 0)                         # TX: c_word = out_word
    a.label("act_cw_ready")
    a.eors(2, 1)                        # x2 = ks_hi ^ c_word
    a.eors(3, 4)                        # y2 = ks_lo ^ x1
    a.str_i(2, 7, 0)
    a.str_i(3, 7, 4)
    a.mov(0, 7)
    a.ldr_label(1, "ar_k128")
    a.bl("ar_speck64")
    a.ldr_i(1, 7, 0)                    # tag_hi
    a.ldr_i(2, 7, 4)                    # tag_lo
    a.eors(1, 2)                        # r1 = tag32 = tag_hi ^ tag_lo
    a.pop([0])                          # r0 = out_word
    a.pop([4, 5, 6, 7], pc=True)
    a.flush_pool()

    # 3) ar_verify_rx_12b(r0=dst_4b_ptr) -> r0 = 1(接受并写入4B明文) / 0(丢弃并清零首字节)
    a.label("ar_verify_rx_12b")
    a.push([4, 5, 6, 7], lr=True)
    a.mov(4, 0)                         # r4 = dst_4b_ptr（可能非 4 字节对齐）
    a.ldr_lit(7, ext_sram)
    a.ldr_w_i(1, 7, AR_OFF_RX_BUF)      # r1 = c_word
    a.ldr_w_i(2, 7, AR_OFF_RX_BUF + 4)  # r2 = (meta<<24) | ctr24
    a.lsls_i(5, 2, 8)
    a.lsrs_i(5, 5, 8)                   # r5 = rx_ctr (24-bit)
    a.lsrs_i(6, 2, 24)                  # r6 = meta
    a.lsls_i(0, 5, 8)
    a.orrs(0, 6)                        # r0 = x1 = (rx_ctr<<8) | meta
    a.movs_i(2, 0)                      # is_tx = 0
    a.bl("ar_crypt_and_tag")            # r0 = payload_word, r1 = want_tag
    a.ldr_w_i(2, 7, AR_OFF_RX_BUF + 8)  # r2 = rx_tag
    a.cmp_r(1, 2)
    a.bcond("ne", "ar_rx_atk")
    a.push([0])                         # 暂存 payload_word
    a.and_i(6, 6, 3)                    # r6 = slot (0..3)
    # 24-bit 顶格防永锁拦截 (rx_ctr >= 0xFFFF00 -> 清 cand + 置 ATK 拒收)
    a.lsrs_i(1, 5, 8)
    a.adds_i3(1, 1, 1)
    a.lsrs_i(1, 1, 16)
    a.bcond("ne", "ar_rx_replay")
    a.ldr_lit(2, ext_sram + AR_OFF_LAST_CTR)
    a.ldr_r_lsl2(3, 2, 6)               # r3 = last_ctr[slot]
    a.cmp_r(5, 3)
    a.bcond("ls", "ar_rx_replay")       # rx_ctr <= prev -> 重放攻击！
    a.subs_r(1, 5, 3)                   # diff = rx_ctr - prev
    a.movw(0, antireplay.REPLAY_WINDOW)
    a.cmp_r(1, 0)
    a.bcond("ls", "ar_rx_accept")       # diff <= 4096 -> 正常滑动窗接受
    # 超出窗口 -> KeeLoq 双帧重同步
    a.ldr_lit(2, ext_sram + AR_OFF_CAND_CTR)
    a.ldr_r_lsl2(3, 2, 6)               # r3 = cand_ctr[slot]
    a.adds_i3(1, 3, 1)                  # cand == 0xFFFFFFFF -> r1 == 0
    a.cbz(1, "ar_rx_arm_resync")
    a.cmp_r(5, 1)                       # rx_ctr == cand + 1 ?
    a.bcond("eq", "ar_rx_accept")
    a.label("ar_rx_arm_resync")
    a.str_r_lsl2(5, 2, 6)               # 暂存 cand_ctr[slot] = rx_ctr（第 1 帧不闪光也不误报 ATK）
    a.pop([0])
    a.movs_i(0, 0)
    a.strb_i(0, 4, 0)                   # 丢弃帧
    a.pop([4, 5, 6, 7], pc=True)

    a.label("ar_rx_replay")
    a.pop([0])
    a.ldr_lit(2, ext_sram + AR_OFF_CAND_CTR)
    a.ldr_lit(1, 0xFFFFFFFF)
    a.str_r_lsl2(1, 2, 6)
    a.label("ar_rx_atk")
    a.movs_i(1, 1)
    a.strb_w_i(1, 7, AR_OFF_ATK)        # 置位 ATK 告警标志！
    a.movs_i(0, 0)
    a.strb_i(0, 4, 0)                   # 丢弃帧
    a.pop([4, 5, 6, 7], pc=True)

    a.label("ar_rx_accept")
    a.ldr_lit(2, ext_sram + AR_OFF_LAST_CTR)
    a.str_r_lsl2(5, 2, 6)               # last_ctr[slot] = rx_ctr
    a.ldr_lit(2, ext_sram + AR_OFF_CAND_CTR)
    a.ldr_lit(1, 0xFFFFFFFF)
    a.str_r_lsl2(1, 2, 6)               # cand_ctr[slot] = -1
    a.movs_i(1, 0)
    a.strb_w_i(1, 7, AR_OFF_ATK)        # 合法帧清除 ATK 告警
    a.pop([0])                          # r0 = payload_word
    a.strb_i(0, 4, 0)                   # 按字节写回（兼容非 4B 对齐 RX 缓冲）
    a.lsrs_i(0, 0, 8)
    a.strb_i(0, 4, 1)
    a.lsrs_i(0, 0, 8)
    a.strb_i(0, 4, 2)
    a.lsrs_i(0, 0, 8)
    a.strb_i(0, 4, 3)
    a.movs_i(0, 1)
    a.pop([4, 5, 6, 7], pc=True)
    a.flush_pool()

    # 4) ar_pack_tx_12b(r0=src_4b_ptr)（仅 11 台带 Master TX 的机顶灯发射）
    if ar.tx_hook_va != 0:
        a.label("ar_pack_tx_12b")
        a.push([4, 5, 6, 7], lr=True)
        a.ldrb_i(1, 0, 3)
        a.lsls_i(1, 1, 8)
        a.ldrb_i(2, 0, 2)
        a.orrs(1, 2)
        a.lsls_i(1, 1, 8)
        a.ldrb_i(2, 0, 1)
        a.orrs(1, 2)
        a.lsls_i(1, 1, 8)
        a.ldrb_i(2, 0, 0)
        a.orrs(1, 2)                    # r1 = payload4 (LE u32)
        a.ldr_lit(7, ext_sram)
        a.ldr_w_i(4, 7, AR_OFF_TX_CTR)
        a.cbnz(4, "apt_inc")
        a.movs_i(4, 1 << antireplay.EPOCH_SHIFT)
        a.label("apt_inc")
        a.adds_i3(4, 4, 1)
        a.lsls_i(4, 4, 8)
        a.lsrs_i(4, 4, 8)               # 24-bit wrap
        a.cbnz(4, "apt_st_ctr")
        a.movs_i(4, 1)
        a.label("apt_st_ctr")
        a.str_w_i(4, 7, AR_OFF_TX_CTR)
        a.movs_i(5, tx_id & 3)          # meta = tx_id (0..3)
        a.lsls_i(0, 4, 8)
        a.orrs(0, 5)                    # x1 = (ctr<<8) | meta
        a.movs_i(2, 1)                  # is_tx = 1
        a.bl("ar_crypt_and_tag")        # r0 = c_word, r1 = tag32
        a.str_w_i(0, 7, AR_OFF_TX_BUF)
        a.lsls_i(2, 5, 24)
        a.orrs(2, 4)                    # (meta<<24) | ctr24
        a.str_w_i(2, 7, AR_OFF_TX_BUF + 4)
        a.str_w_i(1, 7, AR_OFF_TX_BUF + 8)
        a.pop([4, 5, 6, 7], pc=True)
        a.flush_pool()

    # 5) CC2500 write_reg 钩子：AR_ACTIVE 强制 PKTLEN=12 / WHITE_DATA=1 / 8B 前导，
    #    并在 SYNC0(0x05) 写入检测到 AR 状态切换时立即原子刷新 PKTLEN/PKTCTRL0/MDMCFG1/FREQ
    a.label("ar_wreg_orig")
    a.emit(bytes.fromhex("73b50446"))   # displaced `push {r0,r1,r4,r5,r6,lr}; mov r4,r0`
    a.bw_abs(spec.write_reg + 4)

    a.label("cave_ar_wreg")
    a.push([0, 1, 4], lr=True)          # [sp+0]=reg, [sp+4]=val, [sp+8]=r4, [sp+12]=lr
    a.bl("ar_is_active")
    a.mov(4, 0)                         # r4 = want_ar (0 or 1)
    a.ldr_sp(0, 0)                      # r0 = reg
    a.ldr_sp(1, 4)                      # r1 = val
    a.cbz(4, "caw_chk_sync")
    a.cmp_i(0, 0x06)                    # PKTLEN -> 强制 12（封堵 PKTLEN=1 盲闪绕过）
    a.bcond("ne", "caw_not06")
    a.movs_i(1, antireplay.SECURE_PKTLEN)
    a.b("caw_chk_sync")
    a.label("caw_not06")
    a.cmp_i(0, 0x08)                    # PKTCTRL0 -> 强制 WHITE_DATA=1 (bit 6)
    a.bcond("ne", "caw_not08")
    a.orr_i(1, 1, antireplay.CC2500_WHITE_DATA_BIT)
    a.b("caw_chk_sync")
    a.label("caw_not08")
    a.cmp_i(0, 0x13)                    # MDMCFG1 -> 强制 8B 前导 (NUM_PREAMBLE=100b -> 768us)
    a.bcond("ne", "caw_chk_sync")
    a.bic_i(1, 1, 0x70)
    a.orr_i(1, 1, antireplay.CC2500_PREAMBLE_8B_MASK)

    a.label("caw_chk_sync")
    a.cmp_i(0, 0x05)                    # SYNC0?
    a.bcond("ne", "caw_fast_tail")
    a.ldr_lit(2, ext_sram)
    a.ldrb_w_i(3, 2, AR_OFF_APPLIED)
    a.cmp_r(3, 4)
    a.bcond("eq", "caw_fast_tail")
    # AR 状态发生切换（0->1 或 1->0）：先记 AR_APPLIED 杜绝递归，再全套重配 CC2500
    a.strb_w_i(4, 2, AR_OFF_APPLIED)
    a.bl("ar_wreg_orig")                # 先写本次 SYNC0
    a.movs_i(0, 0x06)
    a.movs_i(1, 4)
    a.cbz(4, "caw_p6")
    a.movs_i(1, antireplay.SECURE_PKTLEN)
    a.label("caw_p6")
    a.bl("ar_wreg_orig")
    a.movs_i(0, 0x08)
    a.movs_i(1, 0x00)
    a.cbz(4, "caw_p8")
    a.movs_i(1, antireplay.CC2500_WHITE_DATA_BIT)
    a.label("caw_p8")
    a.bl("ar_wreg_orig")
    a.movs_i(0, 0x13)
    a.movs_i(1, 0x22)
    a.cbz(4, "caw_p13")
    a.movs_i(1, 0x42)
    a.label("caw_p13")
    a.bl("ar_wreg_orig")
    a.ldr_lit(2, ar.ch_ram_addr)
    a.ldrb_i(0, 2, 0)
    a.bl_abs(ar.ch_fn)                  # 同步刷新 FREQ2/1/0 密钥频偏 + SCAL
    a.add_sp(8)
    a.pop([4], pc=True)

    a.label("caw_fast_tail")
    a.add_sp(8)                         # 丢弃暂存的原始 r0/r1，保留过滤后的 r0/r1
    a.pop_w(0x4010)                     # pop.w {r4, lr}（还原调用者 r4 与 lr）
    a.b("ar_wreg_orig")
    a.flush_pool()

    # 6) CC2500 set_channel 密钥频偏钩子（AR_ACTIVE 对 24-bit FREQ2:1:0 施加确定性 ISM 微偏移）
    freq_delta = antireplay.derive_cc2500_freq_delta(key) & 0xFFFFFF
    a.label("cave_ar_set_ch")
    a.push([5])
    a.ldr_lit(0, ar.ch_freq2_tbl)
    a.ldrb_r(5, 0, 4)
    a.lsls_i(5, 5, 8)
    a.ldr_lit(0, ar.ch_freq1_tbl)
    a.ldrb_r(1, 0, 4)
    a.orrs(5, 1)
    a.lsls_i(5, 5, 8)
    a.ldr_lit(0, ar.ch_freq0_tbl)
    a.ldrb_r(1, 0, 4)
    a.orrs(5, 1)                        # r5 = 24-bit factory FREQ
    a.bl("ar_is_active")
    a.cbz(0, "casc_wr")
    a.ldr_lit(1, antireplay.derive_cc2500_freq_delta(key) & 0xFFFFFFFF)
    a.adds_r(5, 5, 1)
    a.lsls_i(5, 5, 8)
    a.lsrs_i(5, 5, 8)                   # 保持 24-bit 无溢出
    a.label("casc_wr")
    a.lsrs_i(1, 5, 16)
    a.movs_i(0, 0x0D)
    a.bl_abs(spec.write_reg)
    a.lsrs_i(1, 5, 8)
    a.uxtb(1, 1)
    a.movs_i(0, 0x0E)
    a.bl_abs(spec.write_reg)
    a.uxtb(1, 5)
    a.movs_i(0, 0x0F)
    a.bl_abs(spec.write_reg)
    a.pop([5])
    a.bw_abs(ar.ch_resume_va)
    a.flush_pool()

    # 7) 封堵 0x1A 1-byte PKTLEN=1 极速盲闪绕过路径
    a.label("cave_ar_rx_1a")
    a.bl("ar_is_active")
    a.cbnz(0, "car1a_skip")             # AR_ACTIVE 强制禁用 0x1A 盲闪，一律走 12B 验签！
    a.ldrb_i(0, 7 if is_lux else 6, 0)
    a.cmp_i(0, 0x1A)
    a.bcond("eq", "car1a_take")
    a.label("car1a_skip")
    a.bw_abs(ar.rx_1a_va + 6)
    a.label("car1a_take")
    a.bw_abs(ar.rx_1a_beq_tgt)

    # 8) CC2500 RX FIFO 读包钩子：AR_ACTIVE 读 12B 经 SPECK 验签解密；AR_OFF 走 100% 原版 4B 路径
    a.label("cave_ar_rx_fifo")
    a.bl("ar_is_active")
    a.cbnz(0, "carf_12b")
    a.bl_abs(ar.rx_cs_wait)             # 原版路径：执行被顶的 bl cs_wait 并跳回 +4
    a.bw_abs(ar.rx_hook_va + 4)

    a.label("carf_12b")
    a.push([4, 5])                      # 严格保护 r4/r5（Lux Master 依赖 r4==0）
    a.bl_abs(ar.rx_cs_wait)
    a.movs_i(0, 0xFF)                   # RX FIFO 突发读命令
    a.bl_abs(ar.rx_tx_byte)
    a.ldr_lit(5, ext_sram + AR_OFF_RX_BUF)
    a.movs_i(4, 0)
    a.label("carf_loop")
    a.bl_abs(ar.rx_spi_rx)
    a.strb_r(0, 5, 4)
    a.adds_i3(4, 4, 1)
    a.cmp_i(4, antireplay.SECURE_PKTLEN)
    a.bcond("lo", "carf_loop")
    if is_lux:
        a.emit(bytes.fromhex("cbf800a0"))   # str.w sl, [fp] 拉高 CS
        a.mov(0, 6)                         # dst = r6 (0x200000DD)
    else:
        a.mov(0, 7)                         # GPIO port = r7
        a.movw(1, ar.rx_cs_pin)
        a.bl_abs(ar.rx_gpio_set)
        a.mov(0, 8)                         # dst = r8 (rx_buf)
    a.bl("ar_verify_rx_12b")
    a.pop([4, 5])
    a.bw_abs(ar.rx_resume_va)

    # 9) Master TX 打包 12B SPECK 安全帧 + 空口延时扩至 1000us（仅 11 台机顶灯）
    if ar.tx_hook_va != 0:
        a.label("cave_ar_tx_pack")
        a.push([], lr=True)
        a.bl("ar_is_active")
        a.cbz(0, "catp_legacy")
        a.ldr_lit(0, ar.tx_buf_ram)
        a.bl("ar_pack_tx_12b")
        a.ldr_lit(5, ext_sram + AR_OFF_TX_BUF)
        a.movs_i(6, antireplay.SECURE_PKTLEN)
        a.pop([], pc=True)
        a.label("catp_legacy")
        a.ldr_lit(5, ar.tx_buf_ram)
        a.movs_i(6, 4)
        a.pop([], pc=True)

        a.label("cave_ar_tx_delay")
        a.push([], lr=True)
        a.bl("ar_is_active")
        a.cbz(0, "catd_legacy")
        a.movw(0, 0x03E8)               # 1000us > 768us (12B+8B前导完整发射)
        a.pop([], pc=True)
        a.label("catd_legacy")
        a.movw(0, 0x0258)               # 原版 600us（零影响原版/普通 KEY 时序）
        a.pop([], pc=True)

    a.flush_pool()
    return []


def _make_ar_patches(
    spec: FamilySpec,
    ar: AntiReplaySpec,
    labels: dict[str, int],
) -> list[tuple[int, bytes, bytes, str]]:
    """根据已解析的代码洞标签生成 CC2500 三层抗重放原位补丁列表。"""
    ps: list[tuple[int, bytes, bytes, str]] = [
        (
            spec.write_reg,
            bytes.fromhex("73b50446"),
            _t_bw(spec.write_reg, labels["cave_ar_wreg"]),
            "抗重放 CC2500 write_reg：AR_ACTIVE 强制 PKTLEN=12/WHITE_DATA=1/8B前导并联动 SYNC0 刷新",
        ),
        (
            ar.ch_hook_va,
            ar.ch_hook_orig4,
            _t_bw(ar.ch_hook_va, labels["cave_ar_set_ch"]),
            "抗重放 CC2500 set_channel：AR_ACTIVE 对 FREQ2:1:0 施加确定性密钥 ISM 频偏",
        ),
        (
            ar.rx_1a_va,
            ar.rx_1a_orig6,
            _t_bw(ar.rx_1a_va, labels["cave_ar_rx_1a"]) + NOP_2,
            "抗重放封堵 0x1A 1-byte PKTLEN=1 盲闪绕过路径",
        ),
        (
            ar.rx_hook_va,
            ar.rx_hook_orig4,
            _t_bw(ar.rx_hook_va, labels["cave_ar_rx_fifo"]),
            "抗重放 CC2500 RX FIFO：AR_ACTIVE 读 12B 执行 SPECK-64/128 验签与 4 槽滑动窗/双帧重同步",
        ),
    ]
    if ar.tx_hook_va != 0:
        ps.append((
            ar.tx_hook_va,
            ar.tx_orig4,
            _t_bl(ar.tx_hook_va, labels["cave_ar_tx_pack"]),
            "抗重放 Master TX：AR_ACTIVE 将 4B 载荷封装为 12B SPECK-64/128 滚动码安全帧",
        ))
        ps.append((
            ar.tx_delay_va,
            ar.tx_delay_orig4,
            _t_bl(ar.tx_delay_va, labels["cave_ar_tx_delay"]),
            "抗重放 Master TX 空口延时：AR_ACTIVE 扩至 1000us (>768us)，关闭保持原版 600us",
        ))
    return ps


@dataclass(frozen=True)
class _RC9Sliders:
    """V100 RC9 的三个 LVGL 事件入口、各模式功率下限和回放时隔离的绘图函数。"""
    gr: int
    rx: int
    body: int
    limit_ram: int
    anim_del: int
    invalidate: int


_RC9_SLIDERS = {
    "v100c": _RC9Sliders(0x08016114, 0x080169D0, 0x0801A960, 0x20001054, 0x0802F198, 0x0803CBC4),
    "v100n": _RC9Sliders(0x08016418, 0x08016CE8, 0x08019E04, 0x20001018, 0x0802E9C8, 0x0803C3F0),
    "v100s": _RC9Sliders(0x08016C24, 0x080174F4, 0x0801AC04, 0x20001058, 0x0802F2E8, 0x0803CD10),
    "v100f": _RC9Sliders(0x08017038, 0x080178F4, 0x0801AAF8, 0x20001008, 0x0802F278, 0x0803CCA0),
    "v100o": _RC9Sliders(0x0801653C, 0x08016DF8, 0x08019FA4, 0x20001054, 0x0802E77C, 0x0803C1A4),
}


def _rc9_slider_patches(device_id: str) -> list[tuple[int, bytes, bytes, str]]:
    """让 0.3 EV 的 10n+3 分支与 10n、10n+7 共用 RC9 限幅、写回和进度条更新。"""
    sliders = _RC9_SLIDERS[device_id]
    patches = []
    if device_id != "v100n":  # N 的 Gr 已在 STRB 处跳至 BL 起点
        # RC9 用 32 位 BL 替换了 STRB + UXTB，原旁路仍跳到 UXTB（现为 BL 后半字）。
        # 在写入前汇合，避免短暂写入未限幅值。r0=行号，r1=功率，r3=M 数组。
        src = sliders.gr + 0x494
        patches.append((
            src, bytes.fromhex("19547be7"), _t_bw(src, sliders.gr + 0x38E),
            "V100 RC9 主控 Gr：修复 0.3 EV 滑动跳入 BL 后半字导致的死机",
        ))
    for name, callback in (("从灯", sliders.rx), ("机顶", sliders.body)):
        # 这里原 STRB.W 与 BL 等宽，旧分支虽能返回，却跳过了最低功率限制。
        # r0=功率，r2=组号，r12=M 数组。用 B.W 保留回调的调用约定。
        src = callback + 0x276
        patches.append((
            src, bytes.fromhex("0cf80200"), _t_bw(src, callback + 0x19C),
            "V100 RC9 %s：0.3 EV 滑动遵守当前模式的最低功率" % name,
        ))
    return patches


def _build_speedlight_ext(
    spec: FamilySpec,
    key: int,
    opts: dict,
) -> tuple[bytes, dict[str, int], list[tuple[int, bytes, bytes, str]]]:
    """构造 11 台机顶灯（V100×5 / V480×5 / V1mid N）的完整扩展代码洞与原位补丁项。"""
    ext = spec.ext_sl
    assert ext is not None
    u1024 = bool(opts.get("unlock_1024", False))
    od11 = bool(opts.get("overdrive_11", False))
    ui = bool(opts.get("ui_redesign", False))
    touch = bool(opts.get("touch_ui", False))
    led_fl = bool(opts.get("led_flash_mode", False))
    ar_on = bool(opts.get("anti_replay", False)) and (ext.ar is not None)

    cave_base = spec.cave_addr + EXT_CAVE_OFFSET
    a = T2Asm(cave_base)
    max_pwr = 0x64 if u1024 else 0x50
    lut_va = ext.m101_va if u1024 else ext.m81_va

    # 0) 冷启动 SRAM 初始化守卫 + UI 脏检查缓存失效辅助函数
    gr_menu = ext.is_v100 and bool(opts.get("tx_gr_scroll"))
    from . import v100_menu
    menu_face = v100_menu.MENU if ext.is_v100 else v100_menu.COMPACT
    controls = () if ext.is_v100 else tuple(prefs.rows(opts))
    if gr_menu:
        from . import v100s_gr_menu
    _emit_ext_ensure_init(a, ext.ext_sram, clear_menu_ptrs=True, has_ar=ar_on,
                          gr_menu=gr_menu, shoot=not ext.is_v100)

    a.label("invalidate_prev_m")
    a.push([0, 1])
    a.ldr_lit(0, ext.prev_m_arr_ram)
    a.movs_i(1, 0xFE)
    for _i in range(6):
        a.strb_i(1, 0, _i)
    a.pop([0, 1])
    a.bx_lr()
    a.flush_pool()

    # ------------------------------------------------------------------
    # 1) unlock_1024 / overdrive_11：HSS 钳位 + LUT + M_fire + vcomp
    # ------------------------------------------------------------------
    if u1024:
        for i, hva in enumerate(ext.hss_clamps):
            if hva in hss_cm4.sites(spec.device_id):
                continue
            lbl = f"hss_clamp_{i}"
            a.label(lbl)
            a.cmp_i(0, 0x50)
            a.bcond("ls", f"{lbl}_ok")
            a.movs_i(0, 0x50)
            a.label(f"{lbl}_ok")
            a.rsb_i(0, 0, 0x50)
            a.bw_abs(hva + 4)

    if u1024 or od11:
        a.label("m_lookup_tail")
        a.cmp_i(0, max_pwr)
        a.bcond("ls", "ml_ok")
        a.movs_i(0, max_pwr)
        a.label("ml_ok")
        a.rsb_i(2, 0, max_pwr)
        a.strb_i(2, 1, 0)
        if od11:
            a.cbnz(0, "ml_norm")
            a.ldr_lit(3, ext.ext_sram)
            a.ldrb_i(1, 3, 3)
            a.cmp_i(1, EXT_INIT_MAGIC)
            a.bcond("ne", "ml_norm")
            a.ldrb_i(1, 3, 0)
            a.cmp_i(1, 1)
            a.bcond("ne", "ml_norm")
            a.movw(0, OD11_PULSE_SL)
            a.bx_lr()
        a.label("ml_norm")
        a.ldr_lit(1, lut_va)
        a.ldrh_w_lsl(0, 1, 2, shift=1)
        a.bx_lr()

    if u1024:
        a.label("multi_lookup_tail")
        a.cmp_i(0, 0x64)
        a.bcond("ls", "mul_ok")
        a.movs_i(0, 0x64)
        a.label("mul_ok")
        a.rsb_i(2, 0, 0x64)
        a.strb_i(2, 1, 0)
        a.ldr_lit(1, ext.m101_va)
        a.ldrh_w_lsl(0, 1, 2, shift=1)
        a.bx_lr()

    if od11:
        rp = ext.mfire_pulse_reg
        a.label("mfire_od11")
        a.push([4, 5])
        a.ldr_lit(4, ext.ext_sram)
        a.ldrb_i(5, 4, 3)
        a.cmp_i(5, EXT_INIT_MAGIC)
        a.bcond("ne", "mf_done")
        a.ldrb_i(5, 4, 0)
        a.cmp_i(5, 1)
        a.bcond("ne", "mf_done")
        a.ldr_lit(4, ext.mode_byte_ram)
        a.ldrb_i(5, 4, 0)
        a.and_i(5, 5, 3)
        a.cmp_i(5, 1)
        a.bcond("ne", "mf_done")
        a.movw(5, 4500)
        a.cmp_r(rp, 5)
        a.bcond("ne", "mf_done")
        a.movw(rp, OD11_PULSE_SL)
        a.label("mf_done")
        a.pop([4, 5])
        a.movw(2, 0x01EF)
        a.strh_i(rp, 3, 0)
        a.bw_abs(ext.mfire_hook_va + 6)

        for tag, vc_va, r1_id, r2_id in (
            ("vcomp", ext.vcomp_va, ext.vcomp_reg1, ext.vcomp_reg2),
            ("svcomp", ext.svcomp_va, ext.svcomp_reg1, ext.svcomp_reg2),
        ):
            a.label(f"cave_{tag}")
            a.movw(r1_id, 0x157C)
            a.push([2, 3])
            a.ldr_lit(2, ext.ext_sram)
            a.ldrb_i(3, 2, 3)
            a.cmp_i(3, EXT_INIT_MAGIC)
            a.bcond("ne", f"{tag}_cmp")
            a.ldrb_i(3, 2, 0)
            a.cmp_i(3, 1)
            a.bcond("ne", f"{tag}_cmp")
            a.movw(r1_id, OD11_VCOMP_CAP)
            a.label(f"{tag}_cmp")
            a.pop([2, 3])
            a.cmp_r(0, r1_id)
            a.bcond("hs", f"{tag}_cap")
            a.uxth(r2_id, 0)
            a.bw_abs(vc_va + 14)
            a.label(f"{tag}_cap")
            a.mov(r2_id, r1_id)
            a.bw_abs(vc_va + 14)

    a.flush_pool()

    # ------------------------------------------------------------------
    # 2) step_pwr & step_multi
    # ------------------------------------------------------------------
    if u1024 or od11:
        a.label("cave_step_pwr")
        a.push([4, 5, 6, 7], lr=True)
        a.mov(4, 0)                     # r4 = dir
        a.mov(5, 1)                     # r5 = cur
        a.mov(6, 2)                     # r6 = step_mode
        a.bl("ext_ensure_init")
        a.ldr_lit(7, ext.ext_sram)

        if not ext.is_v100:
            # The native list shares a single local OD latch. Remote OD is
            # selected explicitly on a group, never by that global latch.
            a.ldr_lit(3, spec.rf_cfg_base)
            a.ldrb_i(3, 3, 0)
            a.cmp_i(3, 3)
            a.bcond("ne", "sp_local")
            a.cmp_i(4, 0)
            a.bcond("ne", "sp_down_tx")
            a.cmp_i(5, 0)
            a.bcond("eq", "sp_ret_0")
            a.b("sp_local")
            a.label("sp_down_tx")
            a.ldrb_w_i(3, 7, prefs.LOW)
            a.cmp_i(3, 1)
            a.bcond("eq", "sp_local")
            a.cmp_i(5, 80)
            a.bcond("lo", "sp_local")
            a.mov(0, 5)
            a.pop([4, 5, 6, 7], pc=True)
            a.label("sp_local")
        a.cmp_i(4, 0)
        a.bcond("eq", "sp_up")
        # dir != 0: Step DOWN (decrease power)
        a.cmp_i(5, 0xFF)
        a.bcond("ne", "sp_dn_not_ff")
        a.movs_i(0, 0xFF)
        a.pop([4, 5, 6, 7], pc=True)
        a.label("sp_dn_not_ff")
        if od11:
            a.cbnz(5, "sp_dn_clr")
            a.ldrb_i(0, 7, 0)
            a.cbz(0, "sp_dn_clr")
            # 1.1/1 -> 1/1（绝不跳过 1/1，并失效 UI 脏检查缓存！）
            a.movs_i(0, 0)
            a.strb_i(0, 7, 0)
            a.bl("invalidate_prev_m")
            a.pop([4, 5, 6, 7], pc=True)
            a.label("sp_dn_clr")
            a.ldrb_i(0, 7, 0)
            a.cbz(0, "sp_dn_go")
            a.movs_i(0, 0)
            a.strb_i(0, 7, 0)
            a.bl("invalidate_prev_m")
            a.label("sp_dn_go")
        a.cmp_i(6, 1)
        a.bcond("eq", "sp_dn_01")
        a.cmp_i(6, 10)
        a.bcond("eq", "sp_dn_10")
        a.cmp_i(6, 3)
        a.bcond("eq", "sp_dn_03")
        a.mov(0, 5)
        a.pop([4, 5, 6, 7], pc=True)

        a.label("sp_dn_01")
        a.cmp_i(5, max_pwr)
        a.bcond("hs", "sp_ret_max")
        a.adds_i3(0, 5, 1)
        if u1024 and not ext.is_v100:
            a.b("sp_tx_bounds")
        else:
            a.pop([4, 5, 6, 7], pc=True)

        a.label("sp_dn_10")
        a.adds_i8(5, 10)
        a.cmp_i(5, max_pwr)
        a.bcond("hs", "sp_ret_max")
        a.mov(0, 5)
        if u1024 and not ext.is_v100:
            a.b("sp_tx_bounds")
        else:
            a.pop([4, 5, 6, 7], pc=True)

        a.label("sp_dn_03")
        a.cmp_i(5, max_pwr)
        a.bcond("hs", "sp_ret_max")
        a.movs_i(1, 10)
        a.udiv(2, 5, 1)
        a.mls(0, 2, 1, 5)
        a.muls(2, 1)
        a.cmp_i(0, 3)
        a.bcond("hs", "sp_dn03_r3")
        a.adds_i3(0, 2, 3)
        a.b("sp_dn03_clamp")
        a.label("sp_dn03_r3")
        a.cmp_i(0, 7)
        a.bcond("hs", "sp_dn03_r7")
        a.adds_i3(0, 2, 7)
        a.b("sp_dn03_clamp")
        a.label("sp_dn03_r7")
        a.adds_i8(2, 10)
        a.mov(0, 2)
        a.label("sp_dn03_clamp")
        a.cmp_i(0, max_pwr)
        a.bcond("hs", "sp_ret_max")
        if u1024 and not ext.is_v100:
            a.b("sp_tx_bounds")
        else:
            a.pop([4, 5, 6, 7], pc=True)

        a.label("sp_ret_max")
        a.movs_i(0, max_pwr)
        if u1024 and not ext.is_v100:
            a.b("sp_tx_bounds")
        else:
            a.pop([4, 5, 6, 7], pc=True)
        if u1024 and not ext.is_v100:
            a.label("sp_tx_bounds")
            a.cmp_i(0, 80)
            a.bcond("ls", "sp_tx_done")
            a.ldr_lit(3, spec.rf_cfg_base)
            a.ldrb_i(3, 3, 0)
            a.cmp_i(3, 3)
            a.bcond("ne", "sp_tx_done")
            a.ldrb_w_i(3, 7, prefs.LOW)
            a.cmp_i(3, 1)
            a.bcond("eq", "sp_tx_done")
            a.movs_i(0, 80)
            a.label("sp_tx_done")
            a.pop([4, 5, 6, 7], pc=True)

        # dir == 0: Step UP (increase power)
        a.label("sp_up")
        a.cmp_i(5, 0xFF)
        a.bcond("ne", "sp_up_not_ff")
        if od11:
            a.ldrb_i(0, 7, 0)
            a.cmp_i(0, 0)
            a.bcond("eq", "sp_ret_max")
            a.movs_i(0, 0)
            a.strb_i(0, 7, 0)
            a.bl("invalidate_prev_m")
        a.b("sp_ret_max")
        a.label("sp_up_not_ff")
        a.cbnz(5, "sp_up_nz")
        if od11:
            a.ldrb_i(0, 7, 0)
            a.cbnz(0, "sp_ret_0")
            # 1/1 -> 1.1/1（并失效 UI 脏检查缓存！）
            a.movs_i(0, 1)
            a.strb_i(0, 7, 0)
            a.bl("invalidate_prev_m")
        a.label("sp_ret_0")
        a.movs_i(0, 0)
        a.pop([4, 5, 6, 7], pc=True)

        a.label("sp_up_nz")
        if od11:
            a.ldrb_i(0, 7, 0)
            a.cbz(0, "sp_up_go")
            a.movs_i(0, 0)
            a.strb_i(0, 7, 0)
            a.bl("invalidate_prev_m")
            a.label("sp_up_go")
        a.cmp_i(6, 1)
        a.bcond("eq", "sp_up_01")
        a.cmp_i(6, 10)
        a.bcond("eq", "sp_up_10")
        a.cmp_i(6, 3)
        a.bcond("eq", "sp_up_03")
        a.mov(0, 5)
        a.pop([4, 5, 6, 7], pc=True)

        a.label("sp_up_01")
        a.subs_i3(0, 5, 1)
        a.pop([4, 5, 6, 7], pc=True)

        a.label("sp_up_10")
        a.cmp_i(5, 10)
        a.bcond("lo", "sp_ret_0")
        a.subs_i8(5, 10)
        a.mov(0, 5)
        a.pop([4, 5, 6, 7], pc=True)

        a.label("sp_up_03")
        a.movs_i(1, 10)
        a.udiv(2, 5, 1)
        a.mls(0, 2, 1, 5)
        a.muls(2, 1)
        a.cmp_i(0, 7)
        a.bcond("ls", "sp_up03_r7")
        a.adds_i3(0, 2, 7)
        a.pop([4, 5, 6, 7], pc=True)
        a.label("sp_up03_r7")
        a.cmp_i(0, 3)
        a.bcond("ls", "sp_up03_r3")
        a.adds_i3(0, 2, 3)
        a.pop([4, 5, 6, 7], pc=True)
        a.label("sp_up03_r3")
        a.cbz(0, "sp_up03_r0")
        a.mov(0, 2)
        a.pop([4, 5, 6, 7], pc=True)
        a.label("sp_up03_r0")
        a.cmp_i(2, 10)
        a.bcond("lo", "sp_ret_0")
        a.subs_i8(2, 10)
        a.adds_i3(0, 2, 7)
        a.pop([4, 5, 6, 7], pc=True)

    if u1024:
        a.label("cave_step_multi")
        a.cbz(0, "sm_up")
        a.cmp_i(1, 0xFF)
        a.bcond("ne", "sm_dn_1")
        a.movs_i(0, 0xFF)
        a.bx_lr()
        a.label("sm_dn_1")
        a.cmp_i(1, 0x14)
        a.bcond("hs", "sm_dn_2")
        a.movs_i(0, 0x1E)
        a.bx_lr()
        a.label("sm_dn_2")
        a.cmp_i(1, 0x64)
        a.bcond("hs", "sm_ret_64")
        a.movs_i(2, 10)
        a.udiv(0, 1, 2)
        a.adds_i3(0, 0, 1)
        a.muls(0, 2)
        a.cmp_i(0, 0x64)
        a.bcond("hs", "sm_ret_64")
        a.bx_lr()
        a.label("sm_up")
        a.cmp_i(1, 0xFF)
        a.bcond("eq", "sm_ret_64")
        a.cmp_i(1, 0x14)
        a.bcond("hi", "sm_up_2")
        a.movs_i(0, 0x14)
        a.bx_lr()
        a.label("sm_up_2")
        a.cmp_i(1, 0x64)
        a.bcond("hi", "sm_ret_64")
        a.subs_i3(1, 1, 1)
        a.movs_i(2, 10)
        a.udiv(0, 1, 2)
        a.muls(0, 2)
        a.bx_lr()
        a.label("sm_ret_64")
        a.movs_i(0, 0x64)
        a.bx_lr()

    a.flush_pool()

    # ------------------------------------------------------------------
    # 3) M_render & Multi_render（含 1/1024 四位分母动态缩字防溢出）
    # ------------------------------------------------------------------
    if u1024:
        a.label("mrender_calc")
        a.cmp_i(0, 0x64)
        a.bcond("ls", "mrc_ok")
        a.movs_i(0, 0x64)
        a.label("mrc_ok")
        a.rsb_i(0, 0, 0x64)
        a.movs_i(1, 10)
        a.udiv(2, 0, 1)
        a.mls(3, 2, 1, 0)
        a.movw(1, 1024)
        a.lsrs_r(1, 2)                  # r1 = denom (1..1024)
        a.ldr_lit(0, ext.m_render_disp_ram)
        a.strh_i(1, 0, ext.m_render_denom_off)
        a.strb_i(3, 0, ext.m_render_rem_off)
        # 动态缩字防溢出：仅 r4(denom_lbl)!=0 且 lv_is_valid(r4) 时按 denom==1024 & dec_mode==0 切换紧凑字库
        a.cbz(4, "mrc_end")
        a.push([1, 2, 3], lr=True)
        a.mov(0, 4)
        a.bl_abs(ext.lv_is_valid)
        a.cbz(0, "mrc_fpop")
        # 读 stack 上保存的 denom (r1) -> [sp, #0]
        a.ldr_lit(2, ext.m_render_disp_ram)
        a.ldrh_i(2, 2, ext.m_render_denom_off)
        a.movw(3, 1024)
        a.cmp_r(2, 3)
        a.bcond("ne", "mrc_frest")
        a.ldr_lit(2, ext.dec_mode_ram)
        a.ldrb_i(2, 2, 0)
        a.cbnz(2, "mrc_frest")
        # denom==1024 且分数模式：按 [sl]==1（主控小卡片）选 denom_1024_font，否则选 denom_big1024_font
        a.mov(2, 10)
        a.cbz(2, "mrc_fbig1024")
        a.ldrb_i(2, 2, 0)
        a.cmp_i(2, 1)
        a.bcond("ne", "mrc_fbig1024")
        a.ldr_lit(1, ext.denom_1024_font)
        a.b("mrc_fapply")
        a.label("mrc_fbig1024")
        a.ldr_lit(1, ext.denom_big1024_font)
        a.b("mrc_fapply")
        a.label("mrc_frest")
        # 非 1024（或小数模式）：V100 在 [sl]!=1 恢复 giant denom_font；V480 入口已按 [sl] 恢复原版字体
        if ext.is_v100:
            a.mov(2, 10)
            a.cbz(2, "mrc_fgiant")
            a.ldrb_i(2, 2, 0)
            a.cmp_i(2, 1)
            a.bcond("eq", "mrc_fpop")
            a.label("mrc_fgiant")
            a.ldr_lit(1, ext.denom_font)
        else:
            a.b("mrc_fpop")
        a.label("mrc_fapply")
        a.mov(0, 4)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.label("mrc_fpop")
        a.pop_w(0x400E)                 # pop.w {r1, r2, r3, lr}
        a.label("mrc_end")
        a.bw_abs(ext.m_render_post_tbb_va)

        a.label("multirender_calc")
        a.cmp_i(0, 0x64)
        a.bcond("ls", "murc_ok")
        a.movs_i(0, 0x64)
        a.label("murc_ok")
        a.rsb_i(0, 0, 0x64)
        a.movs_i(1, 10)
        a.udiv(2, 0, 1)
        a.movw(1, 1024)
        a.lsrs_r(1, 2)
        a.ldr_lit(0, ext.multi_render_disp_ram)
        a.strh_i(1, 0, ext.multi_render_denom_off)
        a.cbz(4, "murc_end")
        a.push([1, 2, 3], lr=True)
        a.mov(0, 4)
        a.bl_abs(ext.lv_is_valid)
        a.cbz(0, "murc_fpop")
        a.ldr_lit(2, ext.multi_render_disp_ram)
        a.ldrh_i(2, 2, ext.multi_render_denom_off)
        a.movw(3, 1024)
        a.cmp_r(2, 3)
        a.bcond("ne", "murc_frest")
        a.ldr_lit(2, ext.dec_mode_ram)
        a.ldrb_i(2, 2, 0)
        a.cbnz(2, "murc_frest")
        a.ldr_lit(1, ext.denom_big1024_font)
        a.b("murc_fapply")
        a.label("murc_frest")
        a.ldr_lit(1, ext.denom_font)
        a.label("murc_fapply")
        a.mov(0, 4)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.label("murc_fpop")
        a.pop_w(0x400E)                 # pop.w {r1, r2, r3, lr}
        a.label("murc_end")
        a.bw_abs(ext.multi_render_post_tbb_va)

    if od11:
        a.label("mrender_num1")
        a.push([0, 1, 2, 3], lr=True)
        # 检查 r10(sl) 小卡片标志：sl!=0 且 [sl]==1 时为主控小卡片，绝不套用 60px 大字体
        a.movs_i(3, 0)                  # r3 = is_small (0=big, 1=small)
        a.mov(1, 10)
        a.cbz(1, "mr1_chk_od")
        a.ldrb_i(1, 1, 0)
        a.cmp_i(1, 1)
        a.bcond("ne", "mr1_chk_od")
        a.movs_i(3, 1)
        a.label("mr1_chk_od")
        a.ldr_lit(0, ext.ext_sram)
        a.ldrb_i(1, 0, 3)
        a.cmp_i(1, EXT_INIT_MAGIC)
        a.bcond("ne", "mr1_norm")
        a.ldrb_i(1, 0, 0)
        a.cmp_i(1, 1)
        a.bcond("ne", "mr1_norm")
        a.ldrh_w_i(1, 8, ext.m_render_denom_off)
        a.cmp_i(1, 1)
        a.bcond("ne", "mr1_norm")
        a.ldrb_w_i(1, 8, ext.m_render_rem_off)
        a.cbnz(1, "mr1_norm")
        # 1.1/1 渲染：大屏用 main_frac_font，小卡片用 ui_font（零豆腐块、不溢出）
        a.mov(0, 7)
        a.cbnz(3, "mr1_od_sm")
        a.ldr_lit(1, ext.main_frac_font)
        a.b("mr1_od_fn")
        a.label("mr1_od_sm")
        a.ldr_lit(1, ext.ui_font)
        a.label("mr1_od_fn")
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.mov(0, 7)
        a.adr_str(1, "1.1")
        a.bl_abs(ext.lv_set_text)
        a.pop([0, 1, 2, 3], pc=True)
        a.label("mr1_norm")
        a.cbnz(3, "mr1_norm_sm")
        a.mov(0, 7)
        a.ldr_lit(1, ext.num1_font)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.b("mr1_norm_txt")
        a.label("mr1_norm_sm")
        a.mov(0, 7)
        a.ldr_lit(1, ext.ui_font)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.label("mr1_norm_txt")
        a.mov(0, 7)
        a.adr_str(1, "1")
        a.bl_abs(ext.lv_set_text)
        a.pop([0, 1, 2, 3], pc=True)

        a.label("mrender_dec10")
        a.push([0, 1, 2, 3], lr=True)
        a.ldr_lit(0, ext.ext_sram)
        a.ldrb_i(1, 0, 3)
        a.cmp_i(1, EXT_INIT_MAGIC)
        a.bcond("ne", "md10_norm")
        a.ldrb_i(1, 0, 0)
        a.cmp_i(1, 1)
        a.bcond("ne", "md10_norm")
        a.mov(0, 4)
        a.adr_str(1, "11.0")
        a.bl_abs(ext.lv_set_text)
        a.pop([0, 1, 2, 3], pc=True)
        a.label("md10_norm")
        a.mov(0, 4)
        a.adr_str(1, "%d")
        a.movs_i(2, 10)
        a.bl_abs(ext.lv_set_text_fmt)
        a.pop([0, 1, 2, 3], pc=True)

    a.flush_pool()

    # ------------------------------------------------------------------
    # 4) 顶栏 UI 重构 + 触屏直点切换 KEY / Mode / LED Flash
    # ------------------------------------------------------------------
    need_topbar = (ui or touch or led_fl) and not gr_menu
    v100_menu.emit_cleanup(a, ext, need_topbar, gr_menu, AR_OFF_ROW, AR_OFF_VAL,
                            ct=spec.device_id == "v480s")
    if ext.is_v100:
        v100_menu.emit_protocol(a, spec)
    v100_menu.emit_transition(a, spec)
    if need_topbar:
        def badge_text(dest, en, cn, tag):
            if ext.is_v100:
                v100_menu.localized(a, spec, dest, en, cn, tag)
            else:
                a.adr_str(dest, en)

        if ext.is_v100:
            key_x, key_y, key_w, key_h = 70, 4, 54, 28
            mode_x, mode_y, mode_w, mode_h = 126, 4, 54, 28
            led_x, led_y, led_w, led_h = 182, 4, 34, 28
        else:
            key_x, key_y, key_w, key_h = 74, 5, 46, 24
            mode_x, mode_y, mode_w, mode_h = 123, 5, 48, 24
            led_x, led_y, led_w, led_h = 174, 5, 38, 24

        # make_pill(r0=parent, r1=x, r2=y, r3=w, r4=h) -> r0=lbl_obj (preserves r4..r8!)
        a.label("make_pill")
        a.push_w(0x41F0)                # push.w {r4, r5, r6, r7, r8, lr}
        a.mov(5, 1)                     # x
        a.mov(6, 2)                     # y
        a.mov(7, 3)                     # w
        # r4 = h
        a.bl_abs(ext.lv_lbl_create)
        a.mov(8, 0)                     # r8 = obj
        a.mov(1, 5)
        a.mov(2, 6)
        a.bl_abs(ext.lv_set_pos)
        a.mov(0, 8)
        a.mov(1, 7)
        a.mov(2, 4)
        a.bl_abs(ext.lv_set_size)
        a.mov(0, 8)
        a.ldr_lit(1, v100_menu.SMALL if ext.is_v100 else ext.ui_font)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.mov(0, 8)
        a.movs_i(1, 2)                  # LV_TEXT_ALIGN_CENTER
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_align)
        a.mov(0, 8)
        a.movs_i(1, 6)                  # radius = 6
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_radius)
        a.mov(0, 8)
        a.movs_i(1, 255)                # LV_OPA_COVER
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_bg_opa)
        a.mov(0, 8)
        v100_menu.on_delete(a, ext, "v100_badge_deleted")
        a.mov(0, 8)
        a.pop_w(0x81F0)                 # pop.w {r4, r5, r6, r7, r8, pc}

        # topbar_create wrapper: runs original topbar_create then creates our pills on top
        a.label("tc_tramp")
        a.push_w(0x41F0)                # displaced `push.w {r4,r5,r6,r7,r8,lr}`
        a.bw_abs(ext.topbar_create_va + 4)

        a.label("cave_tc_wrap")
        a.push([0, 4, 5], lr=True)
        a.mov(5, 0)                     # r5 = parent scr
        a.bl("ext_ensure_init")
        a.mov(0, 5)
        a.bl("tc_tramp")                # runs 100% original topbar_create(parent)
        a.ldr_lit(4, ext.ext_sram)

        if ui or touch:
            a.mov(0, 5)
            a.movs_i(1, key_x)
            a.movs_i(2, key_y)
            a.movs_i(3, key_w)
            a.push([4])
            a.movs_i(4, key_h)
            a.bl("make_pill")
            a.pop([4])
            a.str_i(0, 4, 4)            # ext_sram[+4] = KEY_BADGE_PTR
            if touch:
                a.push([0])
                a.movs_i(1, 2)          # LV_OBJ_FLAG_CLICKABLE
                a.bl_abs(ext.lv_add_flag)
                a.pop([0])
                a.ldr_label(1, "cb_key_click", thumb_bit=True)
                a.movs_i(2, 4)          # LV_EVENT_SHORT_CLICKED = 4
                a.movs_i(3, 0)
                a.bl_abs(ext.lv_add_event_cb)

        if touch:
            a.mov(0, 5)
            a.movs_i(1, mode_x)
            a.movs_i(2, mode_y)
            a.movs_i(3, mode_w)
            a.push([4])
            a.movs_i(4, mode_h)
            a.bl("make_pill")
            a.pop([4])
            a.str_i(0, 4, 8)            # ext_sram[+8] = MODE_BTN_PTR
            a.push([0])
            a.movs_i(1, 2)              # CLICKABLE
            a.bl_abs(ext.lv_add_flag)
            a.pop([0])
            a.ldr_label(1, "cb_mode_click", thumb_bit=True)
            a.movs_i(2, 4)
            a.movs_i(3, 0)
            a.bl_abs(ext.lv_add_event_cb)

        if led_fl:
            a.mov(0, 5)
            a.movs_i(1, led_x)
            a.movs_i(2, led_y)
            a.movs_i(3, led_w)
            a.push([4])
            a.movs_i(4, led_h)
            a.bl("make_pill")
            a.pop([4])
            a.str_i(0, 4, 12)           # ext_sram[+12] = LED_BTN_PTR
            a.push([0])
            a.movs_i(1, 2)              # CLICKABLE
            a.bl_abs(ext.lv_add_flag)
            a.pop([0])
            a.ldr_label(1, "cb_led_click", thumb_bit=True)
            a.movs_i(2, 4)
            a.movs_i(3, 0)
            a.bl_abs(ext.lv_add_event_cb)

        a.bl("update_badges")
        a.pop([0, 4, 5], pc=True)

        a.flush_pool()

        # topbar_upd wrapper: runs original topbar_upd then refreshes our badges
        a.label("tu_tramp")
        a.push([4, 5, 6], lr=True)      # displaced `push {r4,r5,r6,lr}`
        a.ldr_lit(6, ext.tu_lit_r6)     # displaced `ldr r6, [pc, #0x3f8]`
        a.ldr_lit(4, ext.tu_lit_r4)     # displaced `ldr r4, [pc, #0x3f8]`
        a.bw_abs(ext.topbar_upd_va + 6)

        a.label("cave_tu_wrap")
        a.push([4], lr=True)
        a.bl("tu_tramp")
        a.bl("update_badges")
        a.pop([4], pc=True)

        # update_badges: validates every obj ptr with lv_obj_is_valid before touching LVGL!
        a.label("update_badges")
        a.push([4, 5, 6], lr=True)
        a.bl("ext_ensure_init")
        a.ldr_lit(4, ext.ext_sram)

        # OD11 脏检查兜底：若 OD11_FLAG != OD11_LAST，立即失效 prev_m_arr 强刷屏幕
        if od11:
            a.ldrb_i(0, 4, 0)           # OD11_FLAG
            a.ldrb_i(1, 4, 0x12)        # OD11_LAST
            a.cmp_r(0, 1)
            a.bcond("eq", "ub_od_same")
            a.strb_i(0, 4, 0x12)
            a.bl("invalidate_prev_m")
            a.label("ub_od_same")

        # OPT_HIDE_FLAG==1 时常驻钳位光控模式为 OFF（防止快捷键误切回 S1/S2）
        a.ldrb_i(0, 4, 0x11)
        a.cbz(0, "ub_opt_ok")
        a.movs_i(1, 0)
        a.ldr_lit(0, spec.settings_base)
        a.strb_i(1, 0, ext.ph_set_off)
        a.ldr_lit(0, ext.opt_mode_ram)
        a.strb_i(1, 0, 0)
        a.label("ub_opt_ok")

        if ui or touch:
            a.ldr_i(5, 4, 4)            # KEY_BADGE_PTR
            a.cmp_i(5, 0)
            a.bcond_w("eq", "upd_key_done")
            a.mov(0, 5)
            a.bl_abs(ext.lv_is_valid)
            a.cmp_i(0, 0)
            a.bcond_w("eq", "upd_key_done")
            if ar_on:
                # 最高优先级：ATK 重放攻击鲜红告警（点击即可手动消警）
                a.ldrb_w_i(0, 4, AR_OFF_ATK)
                a.cbz(0, "upd_key_no_atk")
                a.mov(0, 5)
                a.movs_i(1, 1)          # clear HIDDEN
                a.bl_abs(ext.lv_clear_flag)
                a.mov(0, 5)
                a.movw(1, COL_RED)
                a.movs_i(2, 0)
                a.bl_abs(ext.lv_bg_color)
                a.mov(0, 5)
                a.movw(1, COL_WHITE)
                a.movs_i(2, 0)
                a.bl_abs(ext.lv_text_color)
                a.mov(0, 5)
                badge_text(1, "ATK", "告警", "ub_alarm")
                a.bl_abs(ext.lv_set_text)
                a.b("upd_key_done")
                a.label("upd_key_no_atk")
            a.ldr_lit(0, spec.flag_addr)
            a.ldrb_i(0, 0, 0)
            a.cmp_i(0, spec.flag_on_val)
            a.bcond("ne", "upd_key_off")
            # KEY ON -> visible; 若同时开启 Anti-Replay 显示青底 "AR"，否则翠绿 "KEY"
            a.mov(0, 5)
            a.movs_i(1, 1)              # clear HIDDEN
            a.bl_abs(ext.lv_clear_flag)
            if ar_on:
                a.ldrb_w_i(0, 4, AR_OFF_FLAG)
                a.cbz(0, "upd_key_plain")
                a.mov(0, 5)
                a.movw(1, COL_CYAN)
                a.movs_i(2, 0)
                a.bl_abs(ext.lv_bg_color)
                a.mov(0, 5)
                a.movs_i(1, COL_BLACK)
                a.movs_i(2, 0)
                a.bl_abs(ext.lv_text_color)
                a.mov(0, 5)
                badge_text(1, "AR", "防护", "ub_guard")
                a.bl_abs(ext.lv_set_text)
                a.b("upd_key_done")
                a.label("upd_key_plain")
            a.mov(0, 5)
            a.movw(1, COL_GREEN)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_bg_color)
            a.mov(0, 5)
            a.movs_i(1, COL_BLACK)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_text_color)
            a.mov(0, 5)
            badge_text(1, "KEY", "密钥", "ub_key_on")
            a.bl_abs(ext.lv_set_text)
            a.b("upd_key_done")

            a.label("upd_key_off")
            if touch:
                # touch_ui ON -> dim clickable "KEY" pill
                a.mov(0, 5)
                a.movs_i(1, 1)
                a.bl_abs(ext.lv_clear_flag)
                a.mov(0, 5)
                a.movw(1, COL_SLATE)
                a.movs_i(2, 0)
                a.bl_abs(ext.lv_bg_color)
                a.mov(0, 5)
                a.movw(1, COL_GRAY)
                a.movs_i(2, 0)
                a.bl_abs(ext.lv_text_color)
                a.mov(0, 5)
                badge_text(1, "KEY", "密钥", "ub_key_off")
                a.bl_abs(ext.lv_set_text)
            else:
                # ui_redesign only -> KEY OFF hides badge (100% factory display!)
                a.mov(0, 5)
                a.movs_i(1, 1)          # add HIDDEN
                a.bl_abs(ext.lv_add_flag)
            a.label("upd_key_done")

        if touch:
            a.ldr_i(5, 4, 8)            # MODE_BTN_PTR
            a.cbz(5, "upd_mode_done")
            a.mov(0, 5)
            a.bl_abs(ext.lv_is_valid)
            a.cbz(0, "upd_mode_done")
            a.ldr_lit(0, ext.mode_byte_ram)
            a.ldrb_i(6, 0, 0)
            a.and_i(6, 6, 3)
            a.cmp_i(6, 1)
            a.bcond("eq", "um_m")
            a.cmp_i(6, 2)
            a.bcond("eq", "um_rpt")
            # TTL (0)
            a.movw(1, COL_AZURE)
            a.adr_str(6, "TTL")
            a.b("um_apply")
            a.label("um_m")
            a.movw(1, COL_AMBER)
            badge_text(6, "M", "手动", "ub_manual")
            a.b("um_apply")
            a.label("um_rpt")
            a.movw(1, COL_VIOLET)
            badge_text(6, "RPT", "频闪", "ub_repeat")
            a.label("um_apply")
            a.mov(0, 5)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_bg_color)
            a.mov(0, 5)
            a.movw(1, COL_WHITE)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_text_color)
            a.mov(0, 5)
            a.mov(1, 6)
            a.bl_abs(ext.lv_set_text)
            a.label("upd_mode_done")

        if led_fl:
            a.ldr_i(5, 4, 12)           # LED_BTN_PTR
            a.cbz(5, "upd_led_done")
            a.mov(0, 5)
            a.bl_abs(ext.lv_is_valid)
            a.cbz(0, "upd_led_done")
            a.ldrb_i(6, 4, 1)           # LED_FLASH_EN
            a.cbz(6, "ul_off")
            a.ldrb_i(6, 4, 2)           # LED_FLASH_CNT
            a.cbz(6, "ul_idle")
            a.movw(1, COL_YELLOW)       # exposing!
            a.b("ul_on_bg")
            a.label("ul_idle")
            a.movw(1, COL_GOLD)         # armed idle 0%
            a.label("ul_on_bg")
            a.mov(0, 5)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_bg_color)
            a.mov(0, 5)
            a.movs_i(1, COL_BLACK)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_text_color)
            a.b("ul_text")
            a.label("ul_off")
            a.mov(0, 5)
            a.movw(1, COL_SLATE)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_bg_color)
            a.mov(0, 5)
            a.movw(1, COL_GRAY)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_text_color)
            a.label("ul_text")
            a.mov(0, 5)
            badge_text(1, "FL", "灯", "ub_led")
            a.bl_abs(ext.lv_set_text)
            a.label("upd_led_done")

        a.pop([4, 5, 6], pc=True)
        a.flush_pool()

        # 4b) Touch click callbacks
        if touch:
            a.label("cb_key_click")
            a.push([4], lr=True)
            a.bl_abs(ext.lv_event_get_code)
            a.cmp_i(0, 4)               # LV_EVENT_SHORT_CLICKED
            a.bcond("eq", "ckc_go")
            a.cmp_i(0, 7)               # LV_EVENT_CLICKED
            a.bcond("ne", "ckc_ret")
            a.label("ckc_go")
            a.bl("ext_ensure_init")
            if ar_on:
                # 若当前正弹出 ATK 告警，点按顶栏胶囊优先消警而不误关 KEY
                a.ldr_lit(4, ext.ext_sram)
                a.ldrb_w_i(0, 4, AR_OFF_ATK)
                a.cbz(0, "ckc_no_atk")
                a.movs_i(0, 0)
                a.strb_w_i(0, 4, AR_OFF_ATK)
                a.bl("update_badges")
                a.b("ckc_ret")
                a.label("ckc_no_atk")
            a.ldr_lit(4, spec.flag_addr)
            a.ldrb_i(0, 4, 0)
            a.cmp_i(0, spec.flag_on_val)
            a.bcond("eq", "ckc_to_off")
            a.movs_i(0, spec.flag_on_val)
            a.b("ckc_wr")
            a.label("ckc_to_off")
            a.movs_i(0, 0)
            a.label("ckc_wr")
            a.strb_i(0, 4, 0)
            a.ldr_lit(4, ext.ext_sram)
            a.movs_i(0, PERSIST_MAGIC)
            a.strb_i(0, 4, 0x13)
            # Instant CC2500 refresh: prev_id = 0xFF + 触发 Flash 保存
            a.ldr_lit(4, spec.prev_id_addr)
            a.movs_i(0, 0xFF)
            a.strb_i(0, 4, 0)
            a.ldr_lit(4, ext.save_flag_addr)
            a.movs_i(0, 1)
            a.strb_i(0, 4, 0)
            a.bl("update_badges")
            if not ext.is_v100:
                a.bl("upd_menu_rows")
            a.label("ckc_ret")
            a.pop([4], pc=True)

            a.label("cb_mode_click")
            a.push([4, 5], lr=True)
            a.bl_abs(ext.lv_event_get_code)
            a.cmp_i(0, 4)
            a.bcond("eq", "cmc_go")
            a.cmp_i(0, 7)
            a.bcond("ne", "cmc_ret")
            a.label("cmc_go")
            a.bl("ext_ensure_init")
            a.ldr_lit(4, ext.mode_byte_ram)
            a.ldrb_i(0, 4, 0)
            a.and_i(1, 0, 3)            # cur mode 0/1/2
            a.bic_i(0, 0, 3)            # keep upper bits (HSS/wireless/etc.)
            a.adds_i3(1, 1, 1)
            a.cmp_i(1, 3)
            a.bcond("lo", "cmc_ok")
            a.movs_i(1, 0)
            a.label("cmc_ok")
            a.orrs(0, 1)
            a.strb_i(0, 4, 0)
            if od11:
                a.cmp_i(1, 1)
                a.bcond("eq", "cmc_upd")
                a.ldr_lit(5, ext.ext_sram)
                a.movs_i(0, 0)
                a.strb_i(0, 5, 0)       # leaving M clears OD11_FLAG
                a.bl("invalidate_prev_m")
            a.label("cmc_upd")
            a.bl("update_badges")
            a.label("cmc_ret")
            a.pop([4, 5], pc=True)

        if led_fl:
            a.label("cb_led_click")
            a.push([4], lr=True)
            a.bl_abs(ext.lv_event_get_code)
            a.cmp_i(0, 4)
            a.bcond("eq", "clc_go")
            a.cmp_i(0, 7)
            a.bcond("ne", "clc_ret")
            a.label("clc_go")
            a.bl("ext_ensure_init")
            a.ldr_lit(4, ext.ext_sram)
            a.ldrb_i(0, 4, 1)           # LED_FLASH_EN
            a.eor_i(0, 0, 1)
            a.strb_i(0, 4, 1)
            a.movs_i(0, 0)
            a.strb_i(0, 4, 2)           # reset LED_FLASH_CNT = 0
            a.bl("update_badges")
            a.label("clc_ret")
            a.pop([4], pc=True)

        a.flush_pool()

    # ------------------------------------------------------------------
    # 5) LED 造型灯闪光模式（mod_tick + 全部 fire_blank_hooks）
    # ------------------------------------------------------------------
    if led_fl:
        # 辅助：dac_cut_off() -> ramp_state[3]=1; dac_set_val(ch, 2, 0); dac_disable(ch)
        a.label("led_dac_off")
        a.push([4], lr=True)
        a.ldr_lit(4, ext.ramp_state_ram)
        a.movs_i(0, 1)
        a.strb_i(0, 4, 3)
        a.movs_i(0, ext.dac_ch)
        a.movs_i(1, 2)
        a.movs_i(2, 0)
        a.bl_abs(ext.dac_set_val_va)
        a.movs_i(0, ext.dac_ch)
        a.bl_abs(ext.dac_disable_bl)
        a.pop([4], pc=True)

        # 辅助：led_dac_target() -> 立即设置 DAC = ramp_tbl[clamp(mod_lvl_ram, 0..10)] 并 enable
        a.label("led_dac_target")
        a.push([4, 5], lr=True)
        a.ldr_lit(4, ext.mod_lvl_ram)
        a.ldrb_i(0, 4, 0)
        a.cmp_i(0, 10)
        a.bcond("ls", "ldt_ok")
        a.movs_i(0, 10)
        a.label("ldt_ok")
        a.ldr_lit(5, ext.ramp_tbl_va)
        a.ldrb_r(2, 5, 0)               # r2 = dac_val
        a.ldr_lit(4, ext.ramp_state_ram)
        a.strb_i(2, 4, 3)
        a.movs_i(0, ext.dac_ch)
        a.movs_i(1, 2)
        a.bl_abs(ext.dac_set_val_va)
        a.movs_i(0, ext.dac_ch)
        a.bl_abs(ext.dac_enable_bl)
        a.pop([4, 5], pc=True)

        # mod_tick 钩子（替代 0x00 处的 4B push.w {r4..sl, lr}）
        a.label("cave_mod_tick")
        a.push([4, 5], lr=True)
        a.bl("ext_ensure_init")
        a.ldr_lit(4, ext.ext_sram)
        a.ldrb_i(0, 4, 1)               # LED_FLASH_EN
        a.cbnz(0, "mt_flash_mode")
        # 常规模式 -> 还原调用者 LR 并继续执行原版 mod_tick
        a.pop_w(0x4030)                 # pop.w {r4, r5, lr}
        a.push_w(0x47F0)                # displaced `push.w {r4, r5, r6, r7, r8, sb, sl, lr}`
        a.bw_abs(ext.mod_tick_va + 4)

        a.label("mt_flash_mode")
        # 检查 mod_on_ram：关闭则压 0% 并清零计数
        a.ldr_lit(5, ext.mod_on_ram)
        a.ldrb_i(0, 5, 0)
        a.cbnz(0, "mt_fl_on")
        a.movs_i(0, 0)
        a.strb_i(0, 4, 2)
        a.bl("led_dac_off")
        a.pop([4, 5], pc=True)

        a.label("mt_fl_on")
        a.ldrb_i(0, 4, 2)               # LED_FLASH_CNT
        a.cbz(0, "mt_fl_idle")
        a.subs_i3(0, 0, 1)
        a.strb_i(0, 4, 2)
        a.cbz(0, "mt_fl_idle")          # 计数刚归 0 -> 曝光结束，立刻归 0%！
        # 仍在曝光保持期 -> 保持目标亮度
        a.bl("led_dac_target")
        a.pop([4, 5], pc=True)

        a.label("mt_fl_idle")
        # 空闲态：压至 0%，但完整保留 mod_on_ram 与 mod_lvl_ram！
        a.bl("led_dac_off")
        a.pop([4, 5], pc=True)

        # 共享引闪触发处理：input r0 = mod_inter_ram; output r0 = 1(走原版 INTER blank) / 0(跳过 blank)
        # 严格保护 r1..r12（防破坏 hook#2 的 r8/sl 等寄存器）
        a.label("shared_fire_led")
        a.push([1, 2, 3, 4], lr=True)
        a.mov(4, 0)                     # r4 = mod_inter_ram
        a.bl("ext_ensure_init")
        a.ldr_lit(3, ext.ext_sram)
        a.ldrb_i(0, 3, 1)               # LED_FLASH_EN
        a.cbz(0, "sfl_normal")
        # LED Flash Mode 开启：若 mod_on_ram != 0 则瞬间点亮目标亮度并置保持计数！
        a.ldr_lit(1, ext.mod_on_ram)
        a.ldrb_i(0, 1, 0)
        a.cbz(0, "sfl_skip_blank")
        a.movs_i(0, LED_FLASH_HOLD_TICKS)
        a.strb_i(0, 3, 2)               # LED_FLASH_CNT = 16
        a.bl("led_dac_target")
        a.label("sfl_skip_blank")
        a.movs_i(0, 0)                  # 返回 0 -> 跳过原版 dac_disable
        a.pop([1, 2, 3, 4], pc=True)

        a.label("sfl_normal")
        a.cmp_i(4, 1)
        a.bcond("eq", "sfl_do_blank")
        a.movs_i(0, 0)
        a.pop([1, 2, 3, 4], pc=True)
        a.label("sfl_do_blank")
        a.movs_i(0, 1)                  # 返回 1（在 V100 上同时充当 dac_ch=1！）
        a.pop([1, 2, 3, 4], pc=True)

        a.flush_pool()

        # 每个 fire_blank_hook 的 16 B 跳板（B.W 进，零破坏调用者 LR）
        for idx, fh in enumerate(ext.fire_blank_hooks):
            lbl = f"fb_tramp_{idx}"
            a.label(lbl)
            a.push([1], lr=True)        # 仅保存 caller LR（r1 仅作 8 字节栈对齐）
            a.bl("shared_fire_led")
            a.pop_w(0x4002)             # pop.w {r1, lr}（不改标志，还原 caller LR）
            a.cbz(0, f"{lbl}_skip")
            a.bw_abs(fh.cmp1_va + 4)    # r0 == 1 -> 执行原版 blank（dac_disable）
            a.label(f"{lbl}_skip")
            a.bw_abs(fh.skip_va)

        a.flush_pool()

    # ------------------------------------------------------------------
    # 6) Flash 持久化（pack / unpack 高位 5..7 打包 AR_FLAG + KEY_FLAG + OPT_HIDE_FLAG）与恢复出厂清零
    # ------------------------------------------------------------------
    if ext.thiery_unpack_va:
        # T.hiery V100 RC9 融合模式：完整保留 T.hiery 在 [r0, #flash_last_off] 的原编码，
        # 将本工坊 3 位标志写入独立字节 [r0, #thiery_persist_off]（C/N/F/O 为 0x4F 专属空闲字节；
        # S 为 0x4E 高 3 位并保留低 5 位原版枚举），unpack 还原后 B.W 串联进 T.hiery unpack 桩。
        assert ext.thiery_persist_off >= 0
        a.label("cave_pack")
        a.push([2, 3])
        a.strb_w_i(1, 0, ext.flash_last_off)   # 100% 保留 T.hiery 在 flash_last_off 的打包值
        a.ldr_lit(2, ext.ext_sram)
        if ext.thiery_persist_mask_r1_off >= 0:
            a.ldrb_w_i(1, 0, ext.thiery_persist_off)
            a.and_i(1, 1, 0x1F if ar_on else 0x3F)
        else:
            a.movs_i(1, 0)
        a.ldrb_i(3, 2, 0x13)                   # PERSIST_MAGIC
        a.cmp_i(3, PERSIST_MAGIC)
        a.bcond("ne", "cpk_store")
        if ar_on:
            a.ldrb_w_i(3, 2, AR_OFF_FLAG)      # AR_FLAG -> bit 5
            a.and_i(3, 3, 1)
            a.lsls_i(3, 3, 5)
            a.orrs(1, 3)
        a.ldrb_i(3, 2, 0x10)                   # KEY_FLAG -> bit 6
        a.and_i(3, 3, 1)
        a.lsls_i(3, 3, 6)
        a.orrs(1, 3)
        a.ldrb_i(3, 2, 0x11)                   # OPT_HIDE_FLAG -> bit 7
        a.and_i(3, 3, 1)
        a.lsls_i(3, 3, 7)
        a.orrs(1, 3)
        a.label("cpk_store")
        a.strb_w_i(1, 0, ext.thiery_persist_off)
        a.pop([2, 3])
        a.bx_lr()

        a.label("cave_unpack")
        a.push([1, 2, 3])
        a.ldrb_w_i(3, 0, ext.thiery_persist_off)
        a.ldr_lit(2, ext.ext_sram)
        a.cmp_i(3, 0xFF)                       # 空白 Flash 0xFF -> 默认全关
        a.bcond("eq", "cupk_virgin")
        if ar_on:
            a.lsrs_i(1, 3, 5)
            a.and_i(1, 1, 1)
            a.strb_w_i(1, 2, AR_OFF_FLAG)      # AR_FLAG
        a.lsrs_i(1, 3, 6)
        a.and_i(1, 1, 1)
        a.strb_i(1, 2, 0x10)                   # KEY_FLAG
        a.lsrs_i(1, 3, 7)
        a.and_i(1, 1, 1)
        a.strb_i(1, 2, 0x11)                   # OPT_HIDE_FLAG
        if ext.thiery_persist_mask_r1_off >= 0:
            # 恢复原版 [r1, #thiery_persist_mask_r1_off] 低位值（清掉本工坊高 3 位）
            a.and_i(3, 3, 0x1F if ar_on else 0x3F)
            a.pop([1])                         # 暂时取回原 r1 (settings_base)
            a.strb_i(3, 1, ext.thiery_persist_mask_r1_off)
            a.push([1])
        a.b("cupk_magic")
        a.label("cupk_virgin")
        a.movs_i(1, 0)
        a.strb_i(1, 2, 0x10)
        a.strb_i(1, 2, 0x11)
        if ar_on:
            a.strb_w_i(1, 2, AR_OFF_FLAG)
        a.label("cupk_magic")
        a.movs_i(1, PERSIST_MAGIC)
        a.strb_i(1, 2, 0x13)
        a.pop([1, 2, 3])
        a.bw_abs(ext.thiery_unpack_va)         # 串联 T.hiery unpack 桩（叶安全零破坏 LR）
    else:
        a.label("cave_pack")
        a.push([2, 3])
        a.ldr_lit(2, ext.ext_sram)
        a.ldrb_i(3, 2, 0x13)                # PERSIST_MAGIC
        a.cmp_i(3, PERSIST_MAGIC)
        a.bcond("ne", "cpk_store")
        # The original final byte stores the 0/1 step selector on all six
        # builds. Keep bit 4 separate for the optional S CT writer.
        a.and_i(1, 1, 7)
        a.ldrb_w_i(3, 2, shoot_touch.FLAG)
        a.and_i(3, 3, 1)
        a.lsls_i(3, 3, 3)
        a.orrs(1, 3)
        if ar_on:
            a.ldrb_w_i(3, 2, AR_OFF_FLAG)   # AR_FLAG -> bit 5
            a.and_i(3, 3, 1)
            a.lsls_i(3, 3, 5)
            a.orrs(1, 3)
        a.ldrb_i(3, 2, 0x10)                # KEY_FLAG -> bit 6
        a.and_i(3, 3, 1)
        a.lsls_i(3, 3, 6)
        a.orrs(1, 3)
        a.ldrb_i(3, 2, 0x11)                # OPT_HIDE_FLAG -> bit 7
        a.and_i(3, 3, 1)
        a.lsls_i(3, 3, 7)
        a.orrs(1, 3)
        a.label("cpk_store")
        a.strb_w_i(1, 0, ext.flash_last_off)
        a.pop([2, 3])
        a.bx_lr()

        a.label("cave_unpack")
        a.push([1, 2, 3])
        a.ldrb_w_i(0, 0, ext.flash_last_off)
        a.ldr_lit(2, ext.ext_sram)
        a.cmp_i(0, 0xFF)                    # 空白 Flash 0xFF -> 默认全关
        a.bcond("eq", "cupk_virgin")
        if ar_on:
            a.lsrs_i(1, 0, 5)
            a.and_i(1, 1, 1)
            a.strb_w_i(1, 2, AR_OFF_FLAG)   # AR_FLAG
        a.lsrs_i(1, 0, 6)
        a.and_i(1, 1, 1)
        a.strb_i(1, 2, 0x10)                # KEY_FLAG
        a.lsrs_i(1, 0, 7)
        a.and_i(1, 1, 1)
        a.strb_i(1, 2, 0x11)                # OPT_HIDE_FLAG
        a.lsrs_i(1, 0, 3)
        a.and_i(1, 1, 1)
        a.strb_w_i(1, 2, shoot_touch.FLAG)
        a.and_i(0, 0, 7)
        a.b("cupk_magic")
        a.label("cupk_virgin")
        a.movs_i(1, 0)
        a.strb_i(1, 2, 0x10)
        a.strb_i(1, 2, 0x11)
        a.strb_w_i(1, 2, shoot_touch.FLAG)
        if ar_on:
            a.strb_w_i(1, 2, AR_OFF_FLAG)
        a.label("cupk_magic")
        a.movs_i(1, PERSIST_MAGIC)
        a.strb_i(1, 2, 0x13)
        a.pop([1, 2, 3])
        a.bw_abs(ext.unpack_hook_va + 4)    # 叶函数无 push {lr}，严禁 BL/bx lr，B.W 零破坏 LR 返回下一条指令！

    a.label("cave_freset")
    a.ldr_lit(0, ext.ext_sram)
    a.movs_i(1, 0)
    a.strb_i(1, 0, 0)                   # OD11_FLAG = 0
    a.strb_i(1, 0, 0x10)                # KEY_FLAG = 0
    a.strb_i(1, 0, 0x11)                # OPT_HIDE_FLAG = 0
    if not ext.is_v100:
        a.strb_w_i(1, 0, shoot_touch.FLAG)
        a.str_w_i(1, 0, prefs.TX)
        a.ldr_lit(0, prefs.PANEL_STATE)
        a.str_i(1, 0, 0)
        a.ldr_lit(0, ext.ext_sram)
    if ar_on:
        a.strb_w_i(1, 0, AR_OFF_FLAG)   # AR_FLAG = 0
        a.strb_w_i(1, 0, AR_OFF_ATK)    # ATK_FLAG = 0
    a.movs_i(1, PERSIST_MAGIC)
    a.strb_i(1, 0, 0x13)
    a.ldr_lit(0, spec.prev_id_addr)
    a.movs_i(1, 0xFF)
    a.strb_i(1, 0, 0)
    fres_mask = struct.unpack_from("<H", ext.freset_ret_orig4, 2)[0]
    a.pop_w(fres_mask)
    if (fres_mask & 0x8000) == 0:
        a.bx_lr()

    a.flush_pool()

    # ------------------------------------------------------------------
    # 7) 独立设置菜单行：KEY (OFF/ON/ON+AR) + Anti-Replay (OFF/ON) + No Optical / 关闭光控 (OFF/ON)
    # ------------------------------------------------------------------
    off_row = ext.menu_cont_off - 0x14
    off_ibox = ext.menu_cont_off - 0x10
    off_ilbl = ext.menu_cont_off - 0x0C
    off_ttl = ext.menu_cont_off - 0x08
    off_val = ext.menu_cont_off - 0x04

    a.label("apply_opt_hide")
    a.push([4, 5], lr=True)
    a.bl("ext_ensure_init")
    a.ldr_lit(4, ext.ext_sram)
    a.ldrb_i(5, 4, 0x11)                # r5 = OPT_HIDE_FLAG
    a.cbz(5, "aoh_ui")
    # 关闭光控开启时强制清空原版光控模式（settings[ph_set_off]=0 & opt_mode_ram=0）
    a.movs_i(1, 0)
    a.ldr_lit(0, spec.settings_base)
    a.strb_i(1, 0, ext.ph_set_off)
    a.ldr_lit(0, ext.opt_mode_ram)
    a.strb_i(1, 0, 0)
    a.label("aoh_ui")
    if ext.ph_in_settings:
        a.ldr_lit(0, ext.menu_ui_struct)
        a.ldr_w_i(0, 0, ext.menu_cont_off)
        a.cbz(0, "aoh_done")
        a.push([0])
        a.bl_abs(ext.lv_is_valid)
        a.mov(1, 0)
        a.pop([0])
        a.cbz(1, "aoh_done")
        a.movs_i(1, ext.ph_row_idx)
        a.bl_abs(ext.lv_get_child_va)
        a.cbz(0, "aoh_done")
        a.str_i(0, 4, 0x2C)             # PH_ROW_PTR
        a.push([0])
        a.bl_abs(ext.lv_is_valid)
        a.mov(1, 0)
        a.pop([0])
        a.cbz(1, "aoh_done")
    else:
        a.ldr_lit(0, ext.ph_tile_struct)
        a.ldr_w_i(0, 0, 0x4C)
        a.cbz(0, "aoh_done")
        a.push([0])
        a.bl_abs(ext.lv_is_valid)
        a.mov(1, 0)
        a.pop([0])
        a.cbz(1, "aoh_done")
    a.movs_i(1, 1)                      # LV_OBJ_FLAG_HIDDEN
    a.cbz(5, "aoh_show")
    a.bl_abs(ext.lv_add_flag)
    a.b("aoh_done")
    a.label("aoh_show")
    a.bl_abs(ext.lv_clear_flag)
    a.label("aoh_done")
    a.pop([4, 5], pc=True)

    def menu_text(en: str, cn: str, name: str) -> None:
        # 与原版 menu_titles 使用相同的语言字节，0 为中文。保留 r0 的标签对象。
        a.ldr_lit(1, spec.settings_base)
        a.ldrb_i(1, 1, ext.lang_off)
        a.cbz(1, name + "_cn")
        a.adr_str(1, en)
        a.b(name + "_set")
        a.label(name + "_cn")
        a.adr_utf8(1, cn)
        a.label(name + "_set")
        a.bl_abs(ext.lv_set_text)

    a.label("upd_menu_rows")
    a.push([4, 5], lr=True)
    a.bl("ext_ensure_init")
    a.ldr_lit(4, ext.ext_sram)
    a.ldr_i(5, 4, 0x1C)
    a.cbz(5, "umr_key_val")
    a.mov(0, 5)
    a.bl_abs(ext.lv_is_valid)
    a.cbz(0, "umr_key_val")
    a.mov(0, 5)
    menu_text("KEY", "无线密钥", "umr_key_title")
    a.label("umr_key_val")
    # 7a) KEY 行值刷新（开启抗重放时同步显示 ON+AR）
    a.ldr_i(5, 4, 0x18)                 # KEY_VAL_PTR
    a.cmp_i(5, 0)
    a.bcond_w("eq", "umr_ar_val")
    a.mov(0, 5)
    a.bl_abs(ext.lv_is_valid)
    a.cmp_i(0, 0)
    a.bcond_w("eq", "umr_ar_val")
    if ar_on:
        a.ldrb_w_i(0, 4, AR_OFF_ATK)
        a.cbz(0, "umr_gr_no_atk")
        a.mov(0, 5)
        menu_text("ATK", "告警", "umr_key_alert")
        a.mov(0, 5)
        a.movw(1, 0xF800)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.b("umr_ar_val")
        a.label("umr_gr_no_atk")
    a.ldrb_i(0, 4, 0x10)                # KEY_FLAG
    a.cbz(0, "umr_key_off")
    if ar_on:
        a.ldrb_w_i(0, 4, AR_OFF_FLAG)
        a.cbz(0, "umr_key_plain")
        a.mov(0, 5)
        menu_text("ON+AR", "已保护", "umr_key_ar_text")
        a.mov(0, 5)
        a.movw(1, COL_CYAN)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.b("umr_ar_val")
        a.label("umr_key_plain")
    a.mov(0, 5)
    menu_text("ON", "开", "umr_key_on_text")
    a.mov(0, 5)
    a.movw(1, COL_GREEN)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_color)
    a.b("umr_ar_val")
    a.label("umr_key_off")
    a.mov(0, 5)
    menu_text("OFF", "关", "umr_key_off_text")
    a.mov(0, 5)
    a.movw(1, COL_GRAY)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_color)

    # 7a-2) Anti-Replay 独立开关行值刷新
    a.label("umr_ar_val")
    if ar_on:
        # 原版菜单字库不含「抗重放」，只对这个标题切换字体。
        a.ldr_i(5, 4, AR_OFF_TITLE)
        a.cbz(5, "umr_ar_status")
        a.mov(0, 5)
        a.bl_abs(ext.lv_is_valid)
        a.cbz(0, "umr_ar_status")
        a.ldr_lit(0, spec.settings_base)
        a.ldrb_i(0, 0, ext.lang_off)
        a.cbz(0, "umr_ar_cn")
        a.ldr_lit(1, ext.menu_font)
        a.mov(0, 5)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.adr_str(1, "Anti-Replay")
        a.b("umr_ar_set")
        a.label("umr_ar_cn")
        if ext.is_v100:
            a.ldr_label(1, "ar_cn_font")
        else:
            a.ldr_lit(1, menu_face)
        a.mov(0, 5)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.adr_utf8(1, "抗重放")
        a.label("umr_ar_set")
        a.mov(0, 5)
        a.bl_abs(ext.lv_set_text)

        a.label("umr_ar_status")
        a.ldr_w_i(5, 4, AR_OFF_VAL)     # AR_VAL_PTR
        a.cmp_i(5, 0)
        a.bcond_w("eq", "umr_opt_ttl")
        a.mov(0, 5)
        a.bl_abs(ext.lv_is_valid)
        a.cmp_i(0, 0)
        a.bcond_w("eq", "umr_opt_ttl")
        a.ldrb_w_i(0, 4, AR_OFF_FLAG)
        a.cbz(0, "umr_ar_off")
        # Keep the saved preference but show that protection is inactive without KEY.
        a.ldrb_i(0, 4, 0x10)
        a.cbnz(0, "umr_ar_active")
        a.mov(0, 5)
        menu_text("Paused", "已暂停", "umr_paused")
        a.mov(0, 5)
        a.movw(1, COL_AMBER)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.b("umr_opt_ttl")
        a.label("umr_ar_active")
        a.mov(0, 5)
        menu_text("ON", "开", "umr_ar_on_text")
        a.mov(0, 5)
        a.movw(1, COL_CYAN)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.b("umr_opt_ttl")
        a.label("umr_ar_off")
        a.mov(0, 5)
        menu_text("OFF", "关", "umr_ar_off_text")
        a.mov(0, 5)
        a.movw(1, COL_GRAY)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)

    # 7b) No Optical / 关闭光控 行标题（随系统语言实时切换）
    a.label("umr_opt_ttl")
    a.ldr_i(5, 4, 0x28)                 # OPT_TTL_PTR
    a.cbz(5, "umr_opt_val")
    a.mov(0, 5)
    a.bl_abs(ext.lv_is_valid)
    a.cbz(0, "umr_opt_val")
    a.mov(0, 5)
    menu_text("No Optical", "关闭光控", "umr_opt_title")

    # 7c) No Optical 行值刷新
    a.label("umr_opt_val")
    a.ldr_i(5, 4, 0x24)                 # OPT_VAL_PTR
    a.cbz(5, "umr_opt_apply")
    a.mov(0, 5)
    a.bl_abs(ext.lv_is_valid)
    a.cbz(0, "umr_opt_apply")
    a.ldrb_i(0, 4, 0x11)                # OPT_HIDE_FLAG
    a.cbz(0, "umr_opt_off")
    a.mov(0, 5)
    menu_text("ON", "开", "umr_opt_on_text")
    a.mov(0, 5)
    a.movw(1, COL_GREEN)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_color)
    a.b("umr_opt_apply")
    a.label("umr_opt_off")
    a.mov(0, 5)
    menu_text("OFF", "关", "umr_opt_off_text")
    a.mov(0, 5)
    a.movw(1, COL_GRAY)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_color)

    a.label("umr_opt_apply")
    if not ext.is_v100:
        a.ldr_i(5, 4, shoot_touch.TITLE)
        a.cbz(5, "umr_shoot_value")
        a.mov(0, 5)
        a.bl_abs(ext.lv_is_valid)
        a.cbz(0, "umr_shoot_value")
        a.mov(0, 5)
        menu_text("Shoot", "拍摄模式", "umr_shoot_title")
        a.label("umr_shoot_value")
        a.ldr_i(5, 4, shoot_touch.VALUE)
        a.cbz(5, "umr_shoot_end")
        a.mov(0, 5)
        a.bl_abs(ext.lv_is_valid)
        a.cbz(0, "umr_shoot_end")
        a.ldrb_w_i(1, 4, shoot_touch.FLAG)
        a.cbz(1, "umr_shoot_one")
        a.mov(0, 5)
        menu_text("ALL", "群拍", "umr_shoot_all_text")
        a.b("umr_shoot_end")
        a.label("umr_shoot_one")
        a.mov(0, 5)
        menu_text("ONE", "单拍", "umr_shoot_one_text")
        a.label("umr_shoot_end")
        prefs.refresh(a, ext, controls, menu_text)
    if gr_menu:
        v100s_gr_menu.refresh(a, ext, touch, led_fl, menu_text)
    a.bl("apply_opt_hide")
    a.pop([4, 5], pc=True)
    a.flush_pool()

    def menu_value_font(face=None) -> None:
        a.ldr_lit(1, face or ext.menu_font)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)

    # 7d) 设置菜单创建末尾追加独立行：KEY + Anti-Replay（抗重放）+ No Optical / 关闭光控
    a.label("cave_menu_append")
    a.push([4, 5, 6], lr=True)
    a.bl("ext_ensure_init")
    a.ldr_lit(4, ext.menu_ui_struct)
    a.ldr_lit(5, ext.ext_sram)

    # Row N: KEY
    a.ldr_w_i(0, 4, ext.menu_cont_off)
    a.movw(1, ext.menu_row_w)
    a.movs_i(2, ext.menu_row_h)
    a.bl_abs(ext.menu_create_row_va)
    a.ldr_w_i(0, 4, off_row)
    a.str_i(0, 5, 0x14)                 # KEY_ROW_PTR
    v100_menu.on_delete(a, ext, "v100_menu_deleted")
    a.ldr_w_i(0, 4, off_val)
    a.str_i(0, 5, 0x18)                 # KEY_VAL_PTR
    menu_value_font(menu_face)
    a.ldr_w_i(0, 4, off_ttl)
    a.str_i(0, 5, 0x1C)                 # KEY_TTL_PTR
    menu_value_font(menu_face)
    a.ldr_w_i(0, 4, off_ibox)
    a.movw(1, COL_GREEN)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_bg_color)
    a.ldr_w_i(6, 4, off_ilbl)
    a.mov(0, 6)
    a.ldr_lit(1, ext.ui_font)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_font)
    a.mov(0, 6)
    a.movw(1, COL_WHITE)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_color)
    a.mov(0, 6)
    a.adr_str(1, "K")
    a.bl_abs(ext.lv_set_text)

    if ar_on:
        # Row N+1: Anti-Replay（抗重放独立开关，紧随 KEY 行；零豆腐块且 V480 240px 实测留白 19px）
        a.ldr_w_i(0, 4, ext.menu_cont_off)
        a.movw(1, ext.menu_row_w)
        a.movs_i(2, ext.menu_row_h)
        a.bl_abs(ext.menu_create_row_va)
        a.ldr_w_i(0, 4, off_row)
        a.str_w_i(0, 5, AR_OFF_ROW)     # AR_ROW_PTR
        a.ldr_w_i(0, 4, off_val)
        a.str_w_i(0, 5, AR_OFF_VAL)     # AR_VAL_PTR
        menu_value_font(menu_face)
        a.ldr_w_i(0, 4, off_ttl)
        a.str_i(0, 5, AR_OFF_TITLE)
        a.ldr_w_i(0, 4, off_ibox)
        a.movw(1, COL_VIOLET)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_bg_color)
        a.ldr_w_i(6, 4, off_ilbl)
        a.mov(0, 6)
        a.ldr_lit(1, ext.ui_font)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.mov(0, 6)
        a.movw(1, COL_WHITE)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.mov(0, 6)
        a.adr_str(1, "A")
        a.bl_abs(ext.lv_set_text)

    # Row N+2: No Optical / 关闭光控
    a.ldr_w_i(0, 4, ext.menu_cont_off)
    a.movw(1, ext.menu_row_w)
    a.movs_i(2, ext.menu_row_h)
    a.bl_abs(ext.menu_create_row_va)
    a.ldr_w_i(0, 4, off_row)
    a.str_i(0, 5, 0x20)                 # OPT_ROW_PTR
    a.ldr_w_i(0, 4, off_val)
    a.str_i(0, 5, 0x24)                 # OPT_VAL_PTR
    menu_value_font()
    a.ldr_w_i(0, 4, off_ttl)
    a.str_i(0, 5, 0x28)                 # OPT_TTL_PTR
    a.ldr_w_i(0, 4, off_ibox)
    a.movw(1, COL_AZURE)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_bg_color)
    a.ldr_w_i(6, 4, off_ilbl)
    a.mov(0, 6)
    a.ldr_lit(1, ext.ui_font)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_font)
    a.mov(0, 6)
    a.movw(1, COL_WHITE)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_color)
    a.mov(0, 6)
    a.adr_str(1, "S")
    a.bl_abs(ext.lv_set_text)

    if not ext.is_v100:
        for slot, icon in [(shoot_touch.ROW, "G"), *((row.slot, row.icon) for row in controls)]:
            a.ldr_w_i(0, 4, ext.menu_cont_off)
            a.movw(1, ext.menu_row_w)
            a.movs_i(2, ext.menu_row_h)
            a.bl_abs(ext.menu_create_row_va)
            a.ldr_w_i(0, 4, off_row)
            a.str_w_i(0, 5, slot)
            a.ldr_w_i(0, 4, off_val)
            a.str_w_i(0, 5, slot + 8)
            menu_value_font(menu_face)
            a.ldr_w_i(0, 4, off_ttl)
            a.str_w_i(0, 5, slot + 4)
            menu_value_font(menu_face)
            a.ldr_w_i(0, 4, off_ibox)
            a.movw(1, COL_VIOLET)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_bg_color)
            a.ldr_w_i(6, 4, off_ilbl)
            a.mov(0, 6)
            menu_value_font(ext.ui_font)
            a.mov(0, 6)
            a.movw(1, COL_WHITE)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_text_color)
            a.mov(0, 6)
            a.adr_str(1, icon)
            a.bl_abs(ext.lv_set_text)
    if gr_menu:
        v100s_gr_menu.append(a, ext, touch, led_fl)
    a.bl_abs(ext.menu_titles_va)        # 完整执行原版菜单标题设置
    a.bl("upd_menu_rows")
    a.pop([4, 5, 6], pc=True)

    a.label("cave_menu_val_wrap")
    a.push([4], lr=True)
    a.bl_abs(ext.menu_val_upd_va)
    a.bl("upd_menu_rows")
    a.pop([4], pc=True)

    if ext.qt_titles_va != 0:
        a.label("cave_qt_wrap")
        a.push([4], lr=True)
        a.bl_abs(ext.qt_titles_va)
        a.bl("apply_opt_hide")
        a.pop([4], pc=True)

    # 7e) 设置菜单行点击分发（r4=被点行对象，r6=menu_ui_struct，栈帧={r4..r8,lr}）
    a.label("cave_menu_click")
    a.cmp_i(4, 0)
    a.bcond_w("eq", "cmc_orig")
    a.ldr_lit(0, ext.ext_sram)
    a.ldr_i(1, 0, 0x14)                 # KEY_ROW_PTR
    a.cmp_r(4, 1)
    a.bcond("ne", "cmc_chk_ar")
    # 点击 KEY 行 -> 翻转 KEY_FLAG + prev_id=0xFF + save_flag=1 + 刷新菜单/顶栏
    if ar_on:
        # 在菜单内确认重放告警时不误关 KEY。
        a.ldrb_w_i(1, 0, AR_OFF_ATK)
        a.cbz(1, "cmc_gr_no_atk")
        a.movs_i(1, 0)
        a.strb_w_i(1, 0, AR_OFF_ATK)
        a.bl("upd_menu_rows")
        a.pop_w(0x81F0)
        a.label("cmc_gr_no_atk")
    a.ldrb_i(1, 0, 0x10)
    a.eor_i(1, 1, 1)
    a.strb_i(1, 0, 0x10)
    a.movs_i(1, PERSIST_MAGIC)
    a.strb_i(1, 0, 0x13)
    a.ldr_lit(2, spec.prev_id_addr)
    a.movs_i(1, 0xFF)
    a.strb_i(1, 2, 0)
    a.ldr_lit(2, ext.save_flag_addr)
    a.movs_i(1, 1)
    a.strb_i(1, 2, 0)
    a.bl("upd_menu_rows")
    # Settings and the status strip belong to different screens.
    # Each refreshes on entry. A valid address can now belong to a new widget.
    a.pop_w(0x81F0)

    a.label("cmc_chk_ar")
    if ar_on:
        a.ldr_w_i(1, 0, AR_OFF_ROW)     # AR_ROW_PTR
        a.cmp_r(4, 1)
        a.bcond("ne", "cmc_chk_opt")
        # 点击 Anti-Replay 行 -> 翻转 AR_FLAG + 清 ATK + 若开启则自动打开 KEY + 立即刷新 CC2500
        a.ldrb_w_i(1, 0, AR_OFF_FLAG)
        a.eor_i(1, 1, 1)
        a.strb_w_i(1, 0, AR_OFF_FLAG)
        a.movs_i(2, 0)
        a.strb_w_i(2, 0, AR_OFF_ATK)
        a.cbz(1, "cmc_ar_keep_key")
        a.movs_i(2, spec.flag_on_val)
        a.strb_i(2, 0, 0x10)            # 开抗重放自动联动开启 KEY
        a.label("cmc_ar_keep_key")
        a.movs_i(1, PERSIST_MAGIC)
        a.strb_i(1, 0, 0x13)
        a.ldr_lit(2, spec.prev_id_addr)
        a.movs_i(1, 0xFF)
        a.strb_i(1, 2, 0)
        a.ldr_lit(2, ext.save_flag_addr)
        a.movs_i(1, 1)
        a.strb_i(1, 2, 0)
        a.bl("upd_menu_rows")
        a.pop_w(0x81F0)

    a.label("cmc_chk_opt")
    a.ldr_i(1, 0, 0x20)                 # OPT_ROW_PTR
    a.cmp_r(4, 1)
    a.bcond("ne", "cmc_chk_ph")
    # 点击 No Optical / 关闭光控 行 -> 翻转 OPT_HIDE_FLAG + save_flag=1 + 隐藏/恢复光控
    a.ldrb_i(1, 0, 0x11)
    a.eor_i(1, 1, 1)
    a.strb_i(1, 0, 0x11)
    a.movs_i(1, PERSIST_MAGIC)
    a.strb_i(1, 0, 0x13)
    a.ldr_lit(2, ext.save_flag_addr)
    a.movs_i(1, 1)
    a.strb_i(1, 2, 0)
    a.bl("upd_menu_rows")
    a.pop_w(0x81F0)

    a.label("cmc_chk_ph")
    if not ext.is_v100:
        a.ldr_i(1, 0, shoot_touch.ROW)
        a.cmp_r(4, 1)
        a.bcond("ne", "cmc_pass_sht")
        a.ldrb_w_i(1, 0, shoot_touch.FLAG)
        a.eor_i(1, 1, 1)
        a.strb_w_i(1, 0, shoot_touch.FLAG)
        a.ldr_lit(2, ext.save_flag_addr)
        a.movs_i(1, 1)
        a.strb_i(1, 2, 0)
        a.bl("upd_menu_rows")
        a.pop_w(0x81F0)
        a.label("cmc_pass_sht")
        prefs.click(a, ext, controls)
    if gr_menu:
        v100s_gr_menu.click(a, ext, touch, led_fl)
    if ext.ph_in_settings:
        a.ldrb_i(1, 0, 0x11)
        a.cbz(1, "cmc_orig")
        a.ldr_i(1, 0, 0x2C)             # PH_ROW_PTR
        a.cmp_r(4, 1)
        a.bcond("ne", "cmc_orig")
        a.pop_w(0x81F0)                 # 光控隐藏中，拦截进入光控子菜单

    a.label("cmc_orig")
    a.movs_i(1, 0)
    a.ldr_w_i(0, 6, ext.menu_cont_off)
    a.bw_abs(ext.menu_click_hook_va + 6)
    a.flush_pool()

    # ------------------------------------------------------------------
    # 8) 2.4G RF 0xA9 接收引闪 RX 0xFE (1.1/1) 与主控发射 TX 0xFE
    # ------------------------------------------------------------------
    a.label("cave_rf_rx_m")
    a.push([3], lr=True)
    a.bl("ext_ensure_init")
    a.ldr_lit(0, ext.cur_grp_ram)
    a.ldrb_i(0, 0, 0)
    a.ldr_lit(1, ext.m_arr_ram)
    if od11:
        a.cmp_i(2, 0xFE)
        a.bcond("ne", "rrm_norm")
        # 收到 0xFE -> m_arr[cur_grp]=0 (1/1), OD11_FLAG=1, 失效脏检查强刷屏幕
        a.movs_i(2, 0)
        a.strb_r(2, 1, 0)
        a.ldr_lit(3, ext.ext_sram)
        a.movs_i(2, 1)
        a.strb_i(2, 3, 0)
        a.bl("invalidate_prev_m")
        a.pop_w(0x4008)                 # pop.w {r3, lr}
        a.bw_abs(ext.rf_rx_m_done_va)
        a.label("rrm_norm")
        a.ldr_lit(3, ext.ext_sram)
        a.ldrb_i(3, 3, 0)
        a.cbz(3, "rrm_clamp")
        a.ldr_lit(3, ext.ext_sram)
        a.push([2])
        a.movs_i(2, 0)
        a.strb_i(2, 3, 0)               # 正常档位自动清零 OD11_FLAG
        a.pop([2])
        a.bl("invalidate_prev_m")
        a.label("rrm_clamp")
    rx_max_pwr = 0x64 if (u1024 or ext.thiery_unpack_va) else 0x50
    a.cmp_i(2, rx_max_pwr)
    a.bcond("ls", "rrm_st")
    a.cmp_i(2, 100)
    a.bcond("ls", "rrm_limit")
    # Codes above the manual range are not powers. Retire unknown
    # commands and unsupported OD like the explicit OFF sentinel.
    a.movs_i(2, 0xFF)
    a.b("rrm_st")
    a.label("rrm_limit")
    a.movs_i(2, rx_max_pwr)
    a.label("rrm_st")
    a.strb_r(2, 1, 0)
    a.pop_w(0x4008)                     # pop.w {r3, lr}
    a.bw_abs(ext.rf_rx_m_done_va)

    if od11 and ext.is_v100:
        a.label("cave_rf_tx_a9")
        a.cmp_i(1, 0xBC)                # M 功率设置指令
        a.bcond("ne", "rftx_go")
        a.cbnz(2, "rftx_go")            # 仅 val == 0 (1/1) 时检查 OD11
        a.push([0, 1])
        a.ldr_lit(0, ext.ext_sram)
        a.ldrb_i(1, 0, 3)
        a.cmp_i(1, EXT_INIT_MAGIC)
        a.bcond("ne", "rftx_pop")
        a.ldrb_i(1, 0, 0)
        a.cmp_i(1, 1)
        a.bcond("ne", "rftx_pop")
        a.movs_i(0, 0xFE)               # 发射 1.1/1 无线编码 0xFE
        a.strb_i(0, 3, 3)
        a.label("rftx_pop")
        a.pop([0, 1])
        a.label("rftx_go")
        a.bw_abs(ext.rf_tx_send_va)

    a.flush_pool()

    # 8b) 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 统一接收引擎
    nttl_spec = None if ext.skip_nttl else NATIVE_TTL_RX_SPECS[spec.device_id]
    if nttl_spec is not None:
        _emit_native_ttl_rx(a, ext.ext_sram, nttl_spec, compact=not ext.is_v100)

    # ------------------------------------------------------------------
    # 9) 16 组拓展（A..F=0x0A..0x0F, 0..9=0x00..0x09，4x4 网格 + 零豆腐块字库）
    # ------------------------------------------------------------------
    # 9a) 主屏从灯组别徽章创建：直接读 rf_rx_grp_ram (<16 放行)
    a.label("cave_grp_badge_create")
    a.ldr_lit(0, ext.rf_rx_grp_ram)
    a.ldrb_i(4, 0, 0)
    a.cmp_i(4, 16)
    a.bcond("lo", "gbc_ok")
    a.movs_i(4, 0x0A)
    a.strb_i(4, 0, 0)
    a.label("gbc_ok")
    a.bw_abs(ext.grp_badge_ok_va)

    # 9b) 16 组 4x4 选择器创建（r6=grp_ui_struct_ram，[r6,#0x84]=弹窗容器）
    if ext.is_v100:
        g_w, g_h, g_x0, g_dx, g_y0, g_dy, g_rad = 104, 50, 16, 116, 62, 58, 8
    else:
        g_w, g_h, g_x0, g_dx, g_y0, g_dy, g_rad = 70, 40, 10, 76, 42, 46, 5

    a.label("cave_grp_picker_create")
    a.ldr_w_i(0, 6, 0x84)
    a.mov(8, 0)                         # r8 = parent popup cont
    a.ldr_lit(0, ext.ext_sram + 0x40)
    a.mov(9, 0)                         # r9 = &GRP_BTN_PTRS[0]
    a.ldr_lit(0, ext.ext_sram + 0x80)
    a.mov(10, 0)                        # sl = &GRP_LBL_PTRS[0]
    a.movs_i(4, 0)                      # r4 = idx (0..15)
    a.label("gpc_loop")
    a.mov(0, 8)
    a.bl_abs(ext.lv_lbl_create)
    a.mov(5, 0)                         # r5 = btn obj
    a.str_r_lsl2(5, 9, 4)               # GRP_BTN_PTRS[idx] = btn
    a.adr_str(1, "")
    a.bl_abs(ext.lv_set_text)
    # 坐标 x = g_x0 + (idx & 3) * g_dx, y = g_y0 + (idx >> 2) * g_dy
    a.and_i(1, 4, 3)
    a.movs_i(2, g_dx)
    a.muls(1, 2)
    a.adds_i8(1, g_x0)
    a.lsrs_i(2, 4, 2)
    a.movs_i(3, g_dy)
    a.muls(2, 3)
    a.adds_i8(2, g_y0)
    a.mov(0, 5)
    a.bl_abs(ext.lv_set_pos)
    a.mov(0, 5)
    a.movs_i(1, g_w)
    a.movs_i(2, g_h)
    a.bl_abs(ext.lv_set_size)
    a.mov(0, 5)
    a.movs_i(1, g_rad)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_radius)
    a.mov(0, 5)
    a.movs_i(1, 255)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_bg_opa)
    a.mov(0, 5)
    a.movs_i(1, 0)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_border_w_va)
    a.mov(0, 5)
    a.movs_i(1, 2)                      # CLICKABLE
    a.bl_abs(ext.lv_add_flag)
    a.mov(0, 5)
    a.ldr_lit(1, ext.grp_picker_cb_va | 1)
    a.movs_i(2, 0)
    a.movs_i(3, 0)
    a.bl_abs(ext.lv_add_event_cb)
    # 子标签：绑定 menu_font（含完整 0..9 A..F 零豆腐块）并居中显示字母/数字
    a.mov(0, 5)
    a.bl_abs(ext.lv_lbl_create)
    a.mov(7, 0)                         # r7 = lbl obj
    a.str_r_lsl2(7, 10, 4)              # GRP_LBL_PTRS[idx] = lbl
    a.ldr_lit(1, ext.menu_font)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_font)
    a.mov(0, 7)
    a.movs_i(1, 9)                      # LV_ALIGN_CENTER
    a.movs_i(2, 0)
    a.movs_i(3, 0)
    a.bl_abs(ext.lv_align_va)
    # 字符：idx<6 -> 'A'+idx (0x41+idx); idx>=6 -> '0'+(idx-6) (0x2A+idx)
    a.cmp_i(4, 6)
    a.bcond("hs", "gpc_digit")
    a.mov(2, 4)
    a.adds_i8(2, 0x41)
    a.b("gpc_fmt")
    a.label("gpc_digit")
    a.mov(2, 4)
    a.adds_i8(2, 0x2A)
    a.label("gpc_fmt")
    a.mov(0, 7)
    a.adr_str(1, "%c")
    a.bl_abs(ext.lv_set_text_fmt)
    # 前 5 项同步写回原版 [r6,#0x88..0x98] & [r6,#0x9C..0xAC] 保持结构体兼容
    a.cmp_i(4, 5)
    a.bcond("hs", "gpc_next")
    a.lsls_i(0, 4, 2)
    a.adds_r(0, 6, 0)
    a.str_w_i(5, 0, 0x88)
    a.str_w_i(7, 0, 0x9C)
    a.label("gpc_next")
    a.adds_i3(4, 4, 1)
    a.cmp_i(4, 16)
    a.bcond_w("lo", "gpc_loop")
    a.bw_abs(ext.grp_picker_resume_va)
    a.flush_pool()

    # 9c) 16 组选择器高亮函数（r0=当前 wire 组别 0x00..0x0F）
    a.label("cave_grp_hl")
    a.push_w(0x47F0)                    # push.w {r4..sl, lr}
    a.cmp_i(0, 16)
    a.bcond("lo", "ghl_ok")
    a.movs_i(0, 0x0A)
    a.label("ghl_ok")
    a.mov(8, 0)                         # r8 = active wire
    a.ldr_lit(0, ext.ext_sram + 0x40)
    a.mov(9, 0)                         # r9 = &GRP_BTN_PTRS[0]
    a.ldr_lit(0, ext.ext_sram + 0x80)
    a.mov(10, 0)                        # sl = &GRP_LBL_PTRS[0]
    a.movs_i(4, 0)                      # r4 = idx 0..15
    a.label("ghl_loop")
    a.ldr_r_lsl2(6, 9, 4)               # r6 = btn
    a.cbz(6, "ghl_next")
    a.mov(0, 6)
    a.bl_abs(ext.lv_is_valid)
    a.cbz(0, "ghl_next")
    a.mov(5, 4)
    a.adds_i8(5, 10)
    a.and_i(5, 5, 0x0F)                 # r5 = wire = (idx + 10) & 0xF
    a.ldr_r_lsl2(7, 10, 4)              # r7 = lbl
    a.cmp_hi(5, 8)
    a.bcond("ne", "ghl_inact")
    # Active tile -> factory 16-entry RGB565 color table + exact dark/white text contrast
    a.ldr_lit(0, ext.grp_color_tbl_ram)
    a.ldrh_w_lsl(1, 0, 5, shift=1)
    a.mov(0, 6)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_bg_color)
    a.cbz(7, "ghl_next")
    a.mov(0, 7)
    a.bl_abs(ext.lv_is_valid)
    a.cbz(0, "ghl_next")
    a.movw(0, 0xAAB0)                   # bits {4,5,7,9,11,13,15} -> dark text
    a.lsrs_r(0, 5)
    a.and_i(0, 0, 1)
    a.cbz(0, "ghl_fg_w")
    a.movs_i(1, COL_BLACK)
    a.b("ghl_fg_set")
    a.label("ghl_fg_w")
    a.movw(1, COL_WHITE)
    a.label("ghl_fg_set")
    a.mov(0, 7)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_color)
    a.b("ghl_next")
    a.label("ghl_inact")
    a.mov(0, 6)
    a.movw(1, COL_DARK_CARD)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_bg_color)
    a.cbz(7, "ghl_next")
    a.mov(0, 7)
    a.bl_abs(ext.lv_is_valid)
    a.cbz(0, "ghl_next")
    a.mov(0, 7)
    a.movw(1, COL_WHITE)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_color)
    a.label("ghl_next")
    a.adds_i3(4, 4, 1)
    a.cmp_i(4, 16)
    a.bcond_w("lo", "ghl_loop")
    a.pop_w(0x87F0)                     # pop.w {r4..sl, pc}

    # 9d) 16 组选择器点击回调（r4=被点按钮，栈帧={r4,r5,r6,lr}）
    a.label("cave_grp_cb")
    a.ldr_lit(1, ext.ext_sram + 0x40)
    a.movs_i(2, 0)                      # idx = 0..15
    a.label("gcb_scan")
    a.ldr_r_lsl2(3, 1, 2)
    a.cmp_r(3, 4)
    a.bcond("eq", "gcb_hit")
    a.adds_i3(2, 2, 1)
    a.cmp_i(2, 16)
    a.bcond("lo", "gcb_scan")
    a.pop([4, 5, 6], pc=True)
    a.label("gcb_hit")
    # wire = (idx + 10) & 0xF; safe_cur = (idx < 5 ? idx : 0) + grp_cur_base
    a.mov(0, 2)
    a.adds_i8(0, 10)
    a.and_i(0, 0, 0x0F)                 # r0 = wire
    a.ldr_lit(3, ext.rf_rx_grp_ram)
    a.strb_i(0, 3, 0)
    a.ldr_lit(3, spec.settings_base)
    a.strb_i(0, 3, ext.grp_set_off)
    a.cmp_i(2, 5)
    a.bcond("lo", "gcb_cur_ok")
    a.movs_i(2, 0)
    a.label("gcb_cur_ok")
    if ext.grp_cur_base != 0:
        a.adds_i3(2, 2, ext.grp_cur_base)
    a.ldr_lit(3, ext.cur_grp_ram)
    a.strb_i(2, 3, 0)
    a.ldr_lit(3, ext.save_flag_addr)
    a.movs_i(1, 1)
    a.strb_i(1, 3, 0)
    # 关键：grp_picker_cb_resume_va 要求 r0=wire, r5=grp_ui_struct_ram, r6=0!
    a.ldr_lit(5, ext.grp_ui_struct_ram)
    a.movs_i(6, 0)
    a.bw_abs(ext.grp_picker_cb_resume_va)

    # 9e) 开机 16 组持久化恢复（从 Flash 解包的 settings[grp_set_off] 恢复 0x00..0x0F）
    a.label("cave_boot_grp")
    a.push([0, 1, 2, 3])
    a.ldr_lit(0, spec.settings_base)
    a.ldrb_i(1, 0, ext.grp_set_off)     # wire
    a.cmp_i(1, 16)
    a.bcond("lo", "bg_ok")
    a.movs_i(1, 0x0A)
    a.label("bg_ok")
    a.strb_i(1, 0, ext.grp_set_off)
    a.ldr_lit(2, ext.rf_rx_grp_ram)
    a.strb_i(1, 2, 0)
    a.adds_i8(1, 6)
    a.and_i(1, 1, 0x0F)                 # idx = (wire + 6) & 0xF
    a.cmp_i(1, 5)
    a.bcond("lo", "bg_cur_ok")
    a.movs_i(1, 0)
    a.label("bg_cur_ok")
    if ext.grp_cur_base != 0:
        a.adds_i3(1, 1, ext.grp_cur_base)
    a.ldr_lit(2, ext.cur_grp_ram)
    a.strb_i(1, 2, 0)
    a.pop([0, 1, 2, 3])
    a.bw_abs(ext.boot_grp_resume_va)

    # 9f) 实体按键 16 组循环（A->B->C->D->E->F->0->1->...->9->A）
    a.label("cave_btn_grp")
    a.ldr_lit(2, ext.rf_rx_grp_ram)
    a.ldrb_i(0, 2, 0)
    a.cmp_i(0, 16)
    a.bcond("lo", "btg_ok")
    a.movs_i(0, 0x0A)
    a.label("btg_ok")
    a.adds_i8(0, 7)                     # next_idx = ((wire + 6) & 0xF) + 1 = (wire + 7) & 0xF
    a.and_i(0, 0, 0x0F)                 # r0 = next_idx (0..15)
    a.mov(1, 0)
    a.adds_i8(1, 10)
    a.and_i(1, 1, 0x0F)                 # r1 = new_wire = (next_idx + 10) & 0xF
    a.strb_i(1, 2, 0)
    a.ldr_lit(3, spec.settings_base)
    a.strb_i(1, 3, ext.grp_set_off)
    a.cmp_i(0, 5)
    a.bcond("lo", "btg_cur_ok")
    a.movs_i(0, 0)
    a.label("btg_cur_ok")
    if ext.grp_cur_base != 0:
        a.adds_i3(0, 0, ext.grp_cur_base)
    a.ldr_lit(3, ext.cur_grp_ram)
    a.strb_i(0, 3, 0)
    a.bw_abs(ext.btn_grp_end_va)

    # 10) 三层抗重放内核（SPECK-64/128 + CC2500 物理层反制 + 4 槽滑动窗/双帧重同步）
    if ar_on:
        assert ext.ar is not None
        _emit_ar_core(a, spec, ext.ext_sram, ext.ar, key, is_lux=False, tx_id=int(opts["tx_id"]))

    # 11) Sony MI 热靴协议防越界钳位（TX <= 0x50，保留 TTL FEC）与回波保护（RX 0x50 不回弹 0x51..0x64）
    sg = ext.sony_guard
    if sg is not None:
        # 11a) SPI3 TX 24B 组包校验前钳位（入口 r8 == sp，r0..r4 保护压栈）
        a.label("cave_sony_tx_clamp")
        a.push([0, 1, 2, 3, 4])
        a.mov(0, 8)
        # Multi 功率 pkt[0x0A] <= 0x50
        a.ldrb_i(1, 0, 0x0A)
        a.cmp_i(1, 0x50)
        a.bcond("ls", "stx_m_ok")
        a.movs_i(1, 0x50)
        a.strb_i(1, 0, 0x0A)
        a.label("stx_m_ok")
        # 机顶单灯 (rf_cfg == 0) 检查 (mode_byte & 3): 1=M 钳位 pkt[0x0E]；0=TTL 绝不碰 FEC
        a.ldr_lit(2, spec.rf_cfg_base)
        a.ldrb_i(2, 2, 0)
        a.cbnz(2, "stx_grp_all")
        a.ldr_lit(2, ext.mode_byte_ram)
        a.ldrb_i(2, 2, 0)
        a.and_i(2, 2, 3)
        a.cmp_i(2, 1)
        a.bcond("ne", "stx_oncam_not_m")
        a.ldrb_i(1, 0, 0x0E)
        a.cmp_i(1, 0x50)
        a.bcond("ls", "stx_g1_start")
        a.movs_i(1, 0x50)
        a.strb_i(1, 0, 0x0E)
        a.b("stx_g1_start")
        a.label("stx_oncam_not_m")
        a.cbz(2, "stx_g1_start")
        a.label("stx_grp_all")
        a.movs_i(3, 0)
        a.b("stx_g_loop")
        a.label("stx_g1_start")
        a.movs_i(3, 1)
        a.label("stx_g_loop")
        a.cmp_i(3, sg.n_groups)
        a.bcond("hs", "stx_done")
        a.lsls_i(4, 3, 1)
        a.adds_r(4, 0, 4)
        a.ldrb_i(1, 4, 0x0D)
        a.cmp_i(1, 1)
        a.bcond("ne", "stx_g_next")
        a.ldrb_i(1, 4, 0x0E)
        a.cmp_i(1, 0x50)
        a.bcond("ls", "stx_g_next")
        a.movs_i(1, 0x50)
        a.strb_i(1, 4, 0x0E)
        a.label("stx_g_next")
        a.adds_i3(3, 3, 1)
        a.b("stx_g_loop")
        a.label("stx_done")
        a.pop([0, 1, 2, 3, 4])
        a.movs_i(0, 0xD1)
        a.emit(bytes.fromhex("8df81700"))  # strb.w r0, [sp, #0x17]
        a.bw_abs(sg.tx_d1_va + 6)

        # 11b) sony_rx_parse Multi 回波保护（r7=rx_buf, r5=sony_st, r0/r1 临时）
        a.label("cave_sony_rx_multi")
        a.ldrb_i(0, 7, 0x0A)
        a.cmp_i(0, 0x14)
        a.bcond("hs", "srm_ge_min")
        a.movs_i(0, 0x14)
        a.label("srm_ge_min")
        a.cmp_i(0, 0x5A)
        a.bcond("hi", "srm_chk_loc")
        a.cmp_i(0, 0x50)
        a.bcond("ne", "srm_store")
        a.label("srm_chk_loc")
        a.ldr_lit(1, ext.multi_arr_ram)
        a.ldrb_i(1, 1, 0)
        a.cmp_i(1, 0x51)
        a.bcond("lo", "srm_clamp_hi")
        a.cmp_i(1, 0x64)
        a.bcond("hi", "srm_clamp_hi")
        a.mov(0, 1)
        a.b("srm_store")
        a.label("srm_clamp_hi")
        a.cmp_i(0, 0x5A)
        a.bcond("ls", "srm_store")
        a.movs_i(0, 0x5A)
        a.label("srm_store")
        a.strb_i(0, 5, 0x0F)
        a.bw_abs(sg.rx_multi_va + 22)

        # 11c) sony_rx_parse 单灯/GrpA M 写入回波保护（r0=rx_pwr, r3=&m_arr[0], r1 死）
        a.label("cave_sony_rx_m_store")
        a.cmp_i(0, 0x50)
        a.bcond("ne", "srms_store")
        a.ldrb_i(1, 3, 0)
        a.cmp_i(1, 0x51)
        a.bcond("lo", "srms_store")
        a.cmp_i(1, 0x64)
        a.bcond("hi", "srms_store")
        a.mov(0, 1)
        a.label("srms_store")
        a.strb_i(0, 3, 0)
        a.bw_abs(sg.rx_m_done_va)

        # 11d) sony_rx_parse Master 无线分组 A..E M 回波保护（r0=3*g, r1=rx_pwr, r3=g, r4=sony_grp）
        a.label("cave_sony_rx_grp")
        a.lsls_i(2, 0, 1)
        a.adds_r(2, 4, 2)
        a.cmp_i(1, 0x5A)
        a.bcond("hi", "srg_keep")
        a.cmp_i(1, 0x50)
        a.bcond("ne", "srg_store")
        a.push([0])
        a.ldr_lit(0, ext.m_arr_ram)
        a.ldrb_r(0, 0, 3)
        a.cmp_i(0, 0x51)
        a.bcond("lo", "srg_pop_store")
        a.cmp_i(0, 0x64)
        a.bcond("hi", "srg_pop_store")
        a.mov(1, 0)
        a.label("srg_pop_store")
        a.pop([0])
        a.b("srg_store")
        a.label("srg_keep")
        a.push([0])
        a.ldr_lit(0, ext.m_arr_ram)
        a.ldrb_r(1, 0, 3)
        a.pop([0])
        a.label("srg_store")
        a.strb_i(1, 2, 1)
        a.bw_abs(sg.rx_grp_va + len(sg.rx_grp_orig))
        a.flush_pool()

    if ext.is_v100:
        shoot_v100.emit(a, spec)
    else:
        shoot_touch.emit_v(a, spec)
        prefs.emit_storage(a, spec)
    if ext.is_v100 and ar_on:
        a.flush_pool()
        a.align(4)
        a.label("ar_cn_font")  # 由 _patch_entries 根据本机型原版菜单字库头追加

    blob = a.finalize()
    labels = dict(a.labels)

    # ------------------------------------------------------------------
    # 组装全部原位补丁项
    # ------------------------------------------------------------------
    patches: list[tuple[int, bytes, bytes, str]] = []

    if ext.is_v100:
        patches.extend(shoot_v100.patches(spec.device_id, labels, _t_bl))
    else:
        patches.extend(shoot_touch.patches(spec.device_id, labels, 0, _t_bl))
        patches.extend(prefs.patches(spec.device_id, labels, _t_bw))
        from . import compact_panel
        patches.extend(compact_panel.patches(spec, opts, _t_bl, _t_bw))
        patches.extend(v100_menu.patches(spec, labels))
    # V100 的 1/1024 由 RC9 自带，设备层固定关闭通用 unlock_1024。
    if ext.thiery_unpack_va:
        patches.extend(_rc9_slider_patches(spec.device_id))
        if ext.is_v100:
            patches.extend(v100_menu.patches(spec, labels))
        if gr_menu:
            from . import v100s_gr

            patches.extend(v100s_gr.patches(spec.device_id, standalone=bool(opts.get("led_mgr"))))
        elif ext.is_v100 and opts.get("led_mgr"):
            from . import v100s_gr
            patches.extend(v100s_gr.patches(spec.device_id, standalone=True, strip=True))

    # A) 常开核心：版本号 V9.1.2 + Flash 持久化 + 独立 KEY/关闭光控菜单 + RF 0xA9 RX + 16 组
    for v_idx, v_va in enumerate(ext.ver_sites):
        patches.append((
            v_va,
            VER_ORIG_8,
            VER_NEW_8,
            "本机版本号显示 #%d: V%%d.%%d%%d -> V9.1.2" % v_idx,
        ))
    patches.append((
        ext.pack_hook_va,
        ext.pack_orig6,
        _t_bw(ext.pack_hook_va, labels["cave_pack"]) + NOP_2,
        "Flash pack 打包钩子：将 KEY_FLAG/OPT_HIDE_FLAG 存入高位 6..7（兼容全型号含 Sony）",
    ))
    patches.append((
        ext.unpack_hook_va,
        _t_bw(ext.unpack_hook_va, ext.thiery_unpack_va) if ext.thiery_unpack_va else ext.unpack_orig4,
        _t_bw(ext.unpack_hook_va, labels["cave_unpack"]),
        "Flash unpack 解包钩子(B.W叶函数零破坏LR)：开机还原 AR/KEY/OPT_HIDE_FLAG（空白 0xFF 归零）",
    ))
    patches.append((
        ext.freset_ret_va,
        ext.freset_ret_orig4,
        _t_bw(ext.freset_ret_va, labels["cave_freset"]),
        "恢复出厂设置钩子：清零 KEY_FLAG / OPT_HIDE_FLAG / OD11_FLAG",
    ))
    patches.append((
        ext.menu_append_bl_va,
        ext.menu_append_orig4,
        _t_bl(ext.menu_append_bl_va, labels["cave_menu_append"]),
        "设置菜单末尾新增独立 KEY 行与 No Optical/关闭光控 行（不占原版 Units）",
    ))
    for mc_idx, mc_va in enumerate(ext.menu_val_callers):
        patches.append((
            mc_va,
            _t_bl(mc_va, ext.menu_val_upd_va),
            _t_bl(mc_va, labels["cave_menu_val_wrap"]),
            "设置菜单值刷新包装 #%d：同步更新 KEY 与 No Optical 状态及中英标题" % mc_idx,
        ))
    if ext.qt_titles_va != 0:
        for q_idx, q_va in enumerate(ext.qt_callers):
            patches.append((
                q_va,
                _t_bl(q_va, ext.qt_titles_va),
                _t_bl(q_va, labels["cave_qt_wrap"]),
                "下拉快捷磁贴包装 #%d：按 OPT_HIDE_FLAG 隐藏/恢复光控引闪磁贴" % q_idx,
            ))
    patches.append((
        ext.menu_click_hook_va,
        ext.menu_click_orig6,
        _t_bw(ext.menu_click_hook_va, labels["cave_menu_click"]) + NOP_2,
        "设置菜单点击分发钩子：处理独立 KEY 与 No Optical 开关并即时刷新同步字",
    ))
    patches.append((
        ext.rf_rx_m_va,
        ext.rf_rx_m_orig4,
        _t_bw(ext.rf_rx_m_va, labels["cave_rf_rx_m"]),
        "2.4G 0xA9 从灯接收 M 功率钩子：支持 1/1024(0x64)..1/1(0x00) 与 1.1/1(0xFE) 并强刷屏幕",
    ))
    if nttl_spec is not None:
        patches.append((
            nttl_spec["sub"],
            NTTL_SUB_ORIG4,
            _t_bw(nttl_spec["sub"], labels["cave_nttl_rx"]),
            "2.4G 0xA9 多品牌 Native TTL v1 (0xE0..0xE5) 接收引擎：消费 0xE0..0xE4 / 0xE5(0x50) 掩码，路由 0xE5(eff_b0) -> 0xB9",
        ))
    if od11 and ext.is_v100:
        patches.append((
            ext.rf_tx_a9_tail_va,
            ext.rf_tx_a9_orig4,
            _t_bw(ext.rf_tx_a9_tail_va, labels["cave_rf_tx_a9"]),
            "2.4G 0xA9 主控发射 M 功率钩子：1.1/1(OD11=1) 发射 0xFE 协议码",
        ))
    if not ext.skip_16grp:
        grp_bc_orig4 = bytes([0x08, 0x78, 0x0A if ext.grp_cur_base == 0 else 0x09, 0x30])
        patches.append((
            ext.grp_badge_create_fn + 8,
            grp_bc_orig4,
            _t_bw(ext.grp_badge_create_fn + 8, labels["cave_grp_badge_create"]),
            "16 组主屏徽章创建：直接按 rf_rx_grp (0x00..0x0F) 渲染 A..F 与 0..9",
        ))
        patches.append((
            ext.grp_badge_font_lit,
            struct.pack("<I", ext.grp_badge_font_orig),
            struct.pack("<I", ext.menu_font),
            "16 组主屏徽章字库替换为完整 menu_font（补齐 0..9 与 F 零豆腐块）",
        ))
        patches.append((
            ext.grp_badge_upd_sub,
            bytes.fromhex("a4f10a000528"),
            bytes.fromhex("00bf00bf102c"),
            "16 组主屏徽章刷新范围放宽：A..E(5组) -> 0..9/A..F(16组)",
        ))
        patches.append((
            ext.grp_picker_loop_va,
            ext.grp_picker_loop_orig6,
            _t_bw(ext.grp_picker_loop_va, labels["cave_grp_picker_create"]) + NOP_2,
            "16 组弹窗改 4x4 网格（A..F, 0..9 全部可见，绑定 menu_font 零豆腐块）",
        ))
        patches.append((
            ext.grp_hl_fn,
            bytes.fromhex("2de9f047"),
            _t_bw(ext.grp_hl_fn, labels["cave_grp_hl"]),
            "16 组弹窗高亮刷新：按原版 16 色表与高对比反白渲染选中组别",
        ))
        patches.append((
            ext.grp_picker_cb_hook_va,
            ext.grp_picker_cb_orig4,
            _t_bw(ext.grp_picker_cb_hook_va, labels["cave_grp_cb"]),
            "16 组弹窗点击回调：写入 0x00..0x0F 协议组别并保护 cur_grp 不越界",
        ))
        patches.append((
            ext.boot_grp_va,
            ext.boot_grp_orig4,
            _t_bw(ext.boot_grp_va, labels["cave_boot_grp"]),
            "开机 16 组持久化恢复：保留 0x00..0x0F 跨重启不丢组",
        ))
        patches.append((
            ext.btn_grp_start_va,
            bytes.fromhex("0878401c"),
            _t_bw(ext.btn_grp_start_va, labels["cave_btn_grp"]),
            "实体按键 16 组循环：A..F -> 0..9 -> A",
        ))
    if ar_on:
        assert ext.ar is not None
        patches.extend(_make_ar_patches(spec, ext.ar, labels))

    if sg is not None:
        patches.append((
            sg.tx_d1_va,
            bytes.fromhex("d1208df81700"),
            _t_bw(sg.tx_d1_va, labels["cave_sony_tx_clamp"]) + NOP_2,
            "Sony MI 热靴 SPI3 TX 钳位：M/Multi 发包 <= 0x50 (1/256) 防机身死机重启（完整保留 TTL FEC）",
        ))
        patches.append((
            sg.rx_multi_va,
            bytes.fromhex("b87a5a2888bf5a2004d8e873142838bf142000d2e873"),
            _t_bw(sg.rx_multi_va, labels["cave_sony_rx_multi"]) + NOP_2 * 9,
            "Sony RX Multi 回波保护：副控回传 0x50 时保持本机 1/512..1/1024 不回弹",
        ))
        if not sg.skip_rx_m_store:
            patches.append((
                sg.rx_m_store_va,
                sg.rx_m_store_orig4,
                _t_bw(sg.rx_m_store_va, labels["cave_sony_rx_m_store"]),
                "Sony RX 单灯/GrpA M 回波保护：副控回传 0x50 保持本机 0x51..0x64，机身调亮 (<0x50) 立即生效",
            ))
        if sg.rx_m_hi_va != 0:
            patches.append((
                sg.rx_m_hi_va,
                bytes.fromhex("5a20"),
                bytes.fromhex("1878"),
                "Sony RX M 越界保护：>0x5A 改为保持原值 ldrb r0,[r3]（避免强制回写 0x5A）",
            ))
        patches.append((
            sg.rx_grp_va,
            sg.rx_grp_orig,
            _t_bw(sg.rx_grp_va, labels["cave_sony_rx_grp"]) + NOP_2 * ((len(sg.rx_grp_orig) - 4) // 2),
            "Sony RX 主控无线分组 A..E 回波保护：副控回传 0x50 保持本机 0x51..0x64 不回弹",
        ))

    if u1024:
        for i, hva in enumerate(ext.hss_clamps):
            if hva in hss_cm4.sites(spec.device_id):
                continue
            patches.append((
                hva,
                bytes.fromhex("c0f15000"),
                _t_bw(hva, labels[f"hss_clamp_{i}"]),
                "非输出路径 81档表安全钳位 #%d (pwr>0x50 钳位至索引 0 防下溢)" % i,
            ))
        patches.append((
            ext.m_lookup_lit_va,
            struct.pack("<I", ext.m81_va),
            struct.pack("<I", ext.m101_va),
            "m_lookup 脉宽表指针 m81 -> m101（原版 101 档 IGBT 表，下限 %dµs）" % ext.min_floor,
        ))
        patches.append((
            ext.multi_lookup_lit_va,
            struct.pack("<I", ext.m81_va),
            struct.pack("<I", ext.m101_va),
            "multi_lookup 脉宽表指针 m81 -> m101",
        ))
        patches.append((
            ext.multi_lookup_rsb_va,
            bytes.fromhex("c0f15000"),
            _t_bw(ext.multi_lookup_rsb_va, labels["multi_lookup_tail"]),
            "multi_lookup 索引 0x64-pwr 含安全下限钳位",
        ))
        patches.append((
            ext.mfire_m81_lit_va,
            struct.pack("<I", ext.m81_va),
            struct.pack("<I", ext.m101_va),
            "m_fire 脉宽表指针 m81 -> m101",
        ))
        rsb0_new = ext.mfire_rsb0_orig[:2] + bytes([0x64]) + ext.mfire_rsb0_orig[3:]
        rsb1_new = ext.mfire_rsb1_orig[:2] + bytes([0x64]) + ext.mfire_rsb1_orig[3:]
        patches.append((ext.mfire_rsb0_va, ext.mfire_rsb0_orig, rsb0_new, "m_fire M 查表 rsb #0x50 -> #0x64（保持 APSR）"))
        patches.append((ext.mfire_rsb1_va, ext.mfire_rsb1_orig, rsb1_new, "m_fire Multi 查表 rsb #0x50 -> #0x64"))
        patches.append((
            ext.step_multi_va,
            ext.step_multi_orig4,
            _t_bw(ext.step_multi_va, labels["cave_step_multi"]),
            "step_multi 扩展至 1/512(0x5A) 与 1/1024(0x64)",
        ))
        patches.append((
            ext.m_render_rsb5a_va,
            bytes.fromhex("c0f15a00"),
            _t_bw(ext.m_render_rsb5a_va, labels["mrender_calc"]),
            "M_render 分母/余数改 1024>>((100-pwr)/10)，清晰显示 1/512 与 1/1024",
        ))
        patches.append((
            ext.multi_render_rsb5a_va,
            bytes.fromhex("c0f15a00"),
            _t_bw(ext.multi_render_rsb5a_va, labels["multirender_calc"]),
            "Multi_render 分母改 1024>>((100-pwr)/10)，清晰显示 1/512 与 1/1024",
        ))
        for va, orig_b, new_b, tag in ext.imm_patches:
            patches.append((va, orig_b, new_b, "unlock_1024 限幅/滑块/进度条拓展 (%s)" % tag))

    if u1024 or od11:
        patches.append((
            ext.m_lookup_rsb_va,
            bytes.fromhex("c0f15000"),
            _t_bw(ext.m_lookup_rsb_va, labels["m_lookup_tail"]),
            "m_lookup 脉宽查表钩子（1/1024 安全钳位 + 1.1/1 7200µs 满放）",
        ))
        patches.append((
            ext.step_pwr_va,
            ext.step_pwr_orig4,
            _t_bw(ext.step_pwr_va, labels["cave_step_pwr"]),
            "step_pwr 0.1/0.3/1.0 EV 步进（1/1024 下限 + 1/2+0.9↔1/1↔1.1/1 不跳档）",
        ))

    if od11:
        patches.append((
            ext.mfire_hook_va,
            ext.mfire_hook_orig6,
            _t_bw(ext.mfire_hook_va, labels["mfire_od11"]) + NOP_2,
            "m_fire 满放钩子：OD11_FLAG==1 且 M 1/1 时脉宽 4500->7200µs（绝不升压）",
        ))
        patches.append((
            ext.vcomp_va,
            ext.vcomp_orig14,
            _t_bw(ext.vcomp_va, labels["cave_vcomp"]) + NOP_2 * 5,
            "m_fire 低压补偿上限：OD11=1 放宽至 7200µs，OD11=0 保持原版 5500µs",
        ))
        patches.append((
            ext.svcomp_va,
            ext.svcomp_orig14,
            _t_bw(ext.svcomp_va, labels["cave_svcomp"]) + NOP_2 * 5,
            "shared_vcomp 低压补偿上限：OD11=1 放宽至 7200µs，OD11=0 保持原版 5500µs",
        ))
        patches.append((
            ext.m_render_set1_va,
            ext.m_render_set1_orig8,
            _t_bl(ext.m_render_set1_va, labels["mrender_num1"]) + NOP_2 * 2,
            "M_render 分数分子钩子：OD11=1 切 main_frac_font 渲染 '1.1'（零豆腐块），否则恢复 '1'",
        ))
        patches.append((
            ext.m_render_dec10_va,
            ext.m_render_dec10_orig8,
            _t_bl(ext.m_render_dec10_va, labels["mrender_dec10"]) + NOP_2 * 2,
            "M_render 小数 10 钩子：OD11=1 显示 '11.0'，否则原版 '10'",
        ))

    if need_topbar:
        patches.append((
            ext.topbar_create_va,
            bytes.fromhex("2de9f041"),
            _t_bw(ext.topbar_create_va, labels["cave_tc_wrap"]),
            "topbar_create 包装器：创建顶栏 KEY / 模式 / FL 胶囊（零重叠）",
        ))
        patches.append((
            ext.topbar_upd_va,
            bytes.fromhex("70b5fe4efe4c"),
            _t_bw(ext.topbar_upd_va, labels["cave_tu_wrap"]) + NOP_2,
            "topbar_upd 包装器：动态刷新 KEY 锁定徽章 / 模式 / LED 闪光状态（含 lv_obj_is_valid）",
        ))

    if led_fl:
        patches.append((
            ext.mod_tick_va,
            bytes.fromhex("2de9f047"),
            _t_bw(ext.mod_tick_va, labels["cave_mod_tick"]),
            "mod_tick 造型灯闪光模式钩子（空闲 0% 保留目标档位 / 曝光结束归 0%）",
        ))
        for idx, fh in enumerate(ext.fire_blank_hooks):
            patches.append((
                fh.cmp1_va,
                fh.orig4,
                _t_bw(fh.cmp1_va, labels[f"fb_tramp_{idx}"]),
                "引闪造型灯触发点 #%d：LED 闪光模式瞬间恢复目标亮度" % idx,
            ))

    return blob, labels, patches


# ===========================================================================
# 扩展代码洞构造：Lux Master V1.02
# ===========================================================================

def _build_luxmaster_ext(
    spec: FamilySpec,
    key: int,
    opts: dict,
    payload_in: bytes,
) -> tuple[bytes, dict[str, int], list[tuple[int, bytes, bytes, str]]]:
    """构造 Lux Master 的扩展代码洞（101 档安全表 + OD11 + 编码器 + 渲染 + 顶栏 KEY 徽章 + 抗重放）。"""
    from . import lux_receiver as rx

    ext = spec.ext_lm
    assert ext is not None
    u1024 = bool(opts.get("unlock_1024", False))
    od11 = bool(opts.get("overdrive_11", False))
    ui = bool(opts.get("ui_redesign", False))
    ar_on = bool(opts.get("anti_replay", False)) and (ext.ar is not None)

    cave_base = spec.cave_addr + EXT_CAVE_OFFSET
    a = T2Asm(cave_base)
    max_pwr = 0x64 if u1024 else 0x50

    # 0) 扩展 101 档 IGBT 表（仅 unlock_1024 时嵌入；1/256..1/1 逐字节取自原版镜像，电压零改动！）
    if u1024:
        orig_m81 = struct.unpack_from("<81H", payload_in, _off(ext.m81_va))
        orig_t2 = struct.unpack_from("<162H", payload_in, _off(ext.t2_va))
        a.align(4)
        a.label("lm_m101_tbl")
        m101_vals = LM_EXT_LOW20_M1 + orig_m81
        assert len(m101_vals) == 101
        a.emit(struct.pack("<101H", *m101_vals))
        a.align(4)
        a.label("lm_t101_tbl")
        base_volt = orig_t2[0]          # 原版 285，绝不改动电压！
        t101_pairs: list[int] = []
        for p in LM_EXT_LOW20_T2_PULSE:
            t101_pairs.extend((base_volt, p))
        t101_pairs.extend(orig_t2)
        assert len(t101_pairs) == 202
        a.emit(struct.pack("<202H", *t101_pairs))
        a.align(4)

    m1_tbl_va = a.labels["lm_m101_tbl"] if u1024 else ext.m81_va
    t2_tbl_va = a.labels["lm_t101_tbl"] if u1024 else ext.t2_va

    # 1) 冷启动 SRAM 守卫
    _emit_ext_ensure_init(a, ext.ext_sram, has_ar=ar_on)
    a.flush_pool()

    # 2) lm_m_lookup & lm_multi_lookup & lm_vcomp
    if u1024 or od11:
        a.label("lm_m_lookup_cave")
        a.ldr_lit(1, ext.cur_grp_ram)
        a.ldr_lit(0, ext.m_arr_ram)
        a.ldrb_i(1, 1, 0)
        a.ldrb_r(0, 0, 1)               # r0 = pwr
        a.cmp_i(0, max_pwr)
        a.bcond("ls", "lml_ok")
        a.movs_i(0, max_pwr)
        a.label("lml_ok")
        a.rsb_i(2, 0, max_pwr)          # r2 = idx (0..max_pwr)
        a.ldr_lit(1, ext.idx_ram)
        a.strb_i(2, 1, 0)
        # 检查是否走 t2 路径（mode_byte & 0x10 == 0 && settings[6] == 1）
        a.ldr_lit(1, ext.mode_byte_ram)
        a.ldrb_i(1, 1, 0)
        a.and_i(1, 1, 0x10)
        a.cbnz(1, "lml_path1")
        a.ldr_lit(1, spec.settings_base)
        a.ldrb_i(1, 1, 6)
        a.cmp_i(1, 1)
        a.bcond("eq", "lml_path2")

        a.label("lml_path1")
        if od11:
            a.cbnz(0, "lml_p1_norm")
            a.ldr_lit(3, ext.ext_sram)
            a.ldrb_i(1, 3, 3)
            a.cmp_i(1, EXT_INIT_MAGIC)
            a.bcond("ne", "lml_p1_norm")
            a.ldrb_i(1, 3, 0)
            a.cmp_i(1, 1)
            a.bcond("ne", "lml_p1_norm")
            a.movw(0, OD11_PULSE_LM_1)
            a.bx_lr()
        a.label("lml_p1_norm")
        a.ldr_lit(1, m1_tbl_va)
        a.ldrh_w_lsl(0, 1, 2, shift=1)
        a.bx_lr()

        a.label("lml_path2")
        if od11:
            a.cbnz(0, "lml_p2_norm")
            a.ldr_lit(3, ext.ext_sram)
            a.ldrb_i(1, 3, 3)
            a.cmp_i(1, EXT_INIT_MAGIC)
            a.bcond("ne", "lml_p2_norm")
            a.ldrb_i(1, 3, 0)
            a.cmp_i(1, 1)
            a.bcond("ne", "lml_p2_norm")
            a.movw(0, OD11_PULSE_LM_2)
            a.bx_lr()
        a.label("lml_p2_norm")
        a.ldr_lit(1, t2_tbl_va)
        a.lsls_i(2, 2, 2)               # idx * 4
        a.adds_r(1, 1, 2)
        a.ldrh_i(0, 1, 2)               # [t2 + idx*4 + 2] = pulse
        a.bx_lr()

    if u1024:
        a.label("lm_multi_lookup_cave")
        a.ldr_lit(1, ext.cur_grp_ram)
        a.ldr_lit(0, ext.multi_arr_ram)
        a.ldrb_i(1, 1, 0)
        a.ldrb_r(0, 0, 1)
        a.cmp_i(0, 0x64)
        a.bcond("ls", "lmul_ok")
        a.movs_i(0, 0x64)
        a.label("lmul_ok")
        a.rsb_i(2, 0, 0x64)
        a.ldr_lit(1, ext.idx_ram)
        a.strb_i(2, 1, 0)
        a.ldr_lit(1, m1_tbl_va)
        a.ldrh_w_lsl(0, 1, 2, shift=1)
        a.bx_lr()

    if od11:
        a.label("lm_vcomp_cave")
        a.movw(1, 0x157C)
        a.push([2, 3])
        a.ldr_lit(2, ext.ext_sram)
        a.ldrb_i(3, 2, 3)
        a.cmp_i(3, EXT_INIT_MAGIC)
        a.bcond("ne", "lmvc_cmp")
        a.ldrb_i(3, 2, 0)
        a.cmp_i(3, 1)
        a.bcond("ne", "lmvc_cmp")
        a.movw(1, OD11_VCOMP_CAP)
        a.label("lmvc_cmp")
        a.pop([2, 3])
        a.cmp_r(0, 1)
        a.bcond("hs", "lmvc_cap")
        a.uxth(0, 0)
        a.bx_lr()
        a.label("lmvc_cap")
        a.mov(0, 1)
        a.bx_lr()

    a.flush_pool()

    # 3) Lux Master 编码器 enc_inc / enc_dec (M & Multi)
    # 注意：enc_inc / enc_dec 是叶函数（未压 lr），不能直接 BL 破坏 caller lr！
    # 故内联 6 指令 magic 检查，零触碰 LR！
    if u1024 or od11:
        # enc_inc M: 降功率（pwr 增大，1.1/1 -> 1/1 -> 1/2+0.9 .. max_pwr）
        # 入口寄存器：r0=cur_grp, r2=new_flag, r3=mode_byte, r5=0x20000164, ip=0x20000008
        a.label("lm_enc_inc_m")
        a.ldr_lit(4, ext.m_arr_ram)
        a.ldrb_r(1, 4, 0)               # r1 = cur_pwr
        a.ldr_lit(7, ext.ext_sram)
        a.ldrb_i(6, 7, 3)
        a.cmp_i(6, EXT_INIT_MAGIC)
        a.bcond("eq", "leim_inited")
        a.movs_i(6, 0)
        a.str_i(6, 7, 0)
        a.movs_i(6, EXT_INIT_MAGIC)
        a.strb_i(6, 7, 3)
        a.label("leim_inited")
        a.cmp_i(1, 0xFF)
        a.bcond("ne", "leim_not_ff")
        a.movs_i(6, 0)
        a.strb_i(6, 7, 0)
        a.movs_i(1, max_pwr)
        a.strb_r(1, 4, 0)
        a.bw_abs(ext.enc_inc_m_resume)
        a.label("leim_not_ff")
        if od11:
            a.cbnz(1, "leim_clr")
            a.ldrb_i(6, 7, 0)
            a.cbz(6, "leim_clr")
            # 1.1/1 -> 1/1（绝不跳过 1/1！）
            a.movs_i(6, 0)
            a.strb_i(6, 7, 0)
            a.bw_abs(ext.enc_inc_m_resume)
            a.label("leim_clr")
            a.movs_i(6, 0)
            a.strb_i(6, 7, 0)
        a.ldrh_i(7, 5, 0x16)
        a.cmp_i(7, 2)
        a.bcond("ne", "leim_step")
        a.adds_i8(1, 10)
        a.b("leim_clamp")
        a.label("leim_step")
        a.ldrb_i(7, 5, 0x10)
        a.adds_r(1, 1, 7)
        a.label("leim_clamp")
        a.uxtb(1, 1)
        a.cmp_i(1, max_pwr)
        a.bcond("ls", "leim_st")
        a.movs_i(1, max_pwr)
        a.label("leim_st")
        a.strb_r(1, 4, 0)
        a.bw_abs(ext.enc_inc_m_resume)

        # enc_dec M: 升功率（pwr 减小，max_pwr .. 1/2+0.9 -> 1/1 -> 1.1/1）
        # 入口寄存器：r0=cur_grp, r2=new_flag, r3=mode_byte, r5=0x20000164, ip=0x20000008
        a.label("lm_enc_dec_m")
        a.ldr_lit(7, ext.m_arr_ram)
        a.ldrb_r(1, 7, 0)
        a.ldr_lit(4, ext.ext_sram)
        a.ldrb_i(6, 4, 3)
        a.cmp_i(6, EXT_INIT_MAGIC)
        a.bcond("eq", "ledm_inited")
        a.movs_i(6, 0)
        a.str_i(6, 4, 0)
        a.movs_i(6, EXT_INIT_MAGIC)
        a.strb_i(6, 4, 3)
        a.label("ledm_inited")
        a.cmp_i(1, 0xFF)
        a.bcond("ne", "ledm_not_ff")
        a.movs_i(6, 0)
        a.strb_i(6, 4, 0)
        a.movs_i(1, max_pwr)
        a.strb_r(1, 7, 0)
        a.bw_abs(ext.enc_dec_m_resume)
        a.label("ledm_not_ff")
        a.cbnz(1, "ledm_nz")
        # cur == 0 (1/1): if od11 -> OD11_FLAG = 1!
        if od11:
            a.movs_i(6, 1)
            a.strb_i(6, 4, 0)
        a.bw_abs(ext.enc_dec_m_resume)
        a.label("ledm_nz")
        if od11:
            a.movs_i(6, 0)
            a.strb_i(6, 4, 0)           # 从 pwr > 0 升档必先清 OD11（1/2+0.9 -> 1/1 不跳档！）
        a.ldrh_i(4, 5, 0x16)
        a.cmp_i(4, 2)
        a.bcond("ne", "ledm_step")
        a.movs_i(4, 10)
        a.b("ledm_sub")
        a.label("ledm_step")
        a.ldrb_i(4, 5, 0x0F)
        a.label("ledm_sub")
        a.cmp_r(1, 4)
        a.bcond("hi", "ledm_do_sub")
        a.movs_i(1, 0)
        a.b("ledm_st")
        a.label("ledm_do_sub")
        a.subs_r(1, 1, 4)
        a.label("ledm_st")
        a.strb_r(1, 7, 0)
        a.bw_abs(ext.enc_dec_m_resume)

    if u1024:
        # enc_inc Multi (降功率 0x14 -> ... -> 0x5A -> 0x64)
        a.label("lm_enc_inc_multi")
        a.ldr_lit(3, ext.multi_arr_ram)
        a.ldrb_r(1, 3, 0)
        a.cmp_i(1, 0x64)
        a.bcond("hs", "leimu_max")
        a.movs_i(4, 10)
        a.udiv(1, 1, 4)
        a.adds_i3(1, 1, 1)
        a.muls(1, 4)
        a.cmp_i(1, 0x64)
        a.bcond("ls", "leimu_st")
        a.label("leimu_max")
        a.movs_i(1, 0x64)
        a.label("leimu_st")
        a.strb_r(1, 3, 0)
        a.bw_abs(ext.enc_inc_multi_resume)

        # enc_dec Multi (升功率 0x64 -> 0x5A -> ... -> 0x14)
        a.label("lm_enc_dec_multi")
        a.ldr_lit(3, ext.multi_arr_ram)
        a.ldrb_r(1, 3, 0)
        a.cmp_i(1, 0x14)
        a.bcond("hi", "ledmu_sub")
        a.movs_i(1, 0x14)
        a.b("ledmu_st")
        a.label("ledmu_sub")
        a.cmp_i(1, 0x64)
        a.bcond("ls", "ledmu_do")
        a.movs_i(1, 0x64)
        a.b("ledmu_st")
        a.label("ledmu_do")
        a.subs_i3(1, 1, 1)
        a.movs_i(4, 10)
        a.udiv(1, 1, 4)
        a.muls(1, 4)
        a.label("ledmu_st")
        a.strb_r(1, 3, 0)
        a.bw_abs(ext.enc_dec_multi_resume)

    a.flush_pool()

    # 4) Lux Master M_render & Multi_render（含 240x240 圆屏 1/1024 动态缩字防溢出）
    if u1024:
        # M_render @ 0x0800c50a: 保护 r0(denom_lbl), r2(pwr), 设置 r4=disp_state, ip=0xcccccccd!
        a.label("lm_mrender_calc")
        a.push([0, 2, 3], lr=True)
        a.cmp_i(2, 0x64)
        a.bcond("ls", "lmmr_ok")
        a.movs_i(2, 0x64)
        a.label("lmmr_ok")
        a.rsb_i(1, 2, 0x64)
        a.movs_i(0, 10)
        a.udiv(3, 1, 0)                 # q = (100 - pwr) / 10
        a.mls(2, 3, 0, 1)               # rem = (100 - pwr) % 10
        a.movw(0, 1024)
        a.lsrs_r(0, 3)                  # denom = 1024 >> q
        a.ldr_lit(4, ext.disp_state_ram)
        a.strh_i(0, 4, 2)               # [r4, #2] = denom
        a.strb_i(2, 4, 0)               # [r4, #0] = rem
        # 240x240 圆屏动态缩字：denom==1024 且分数模式切 42px (w=84px)，其余恢复 67px main_frac_font
        a.ldr_i(0, 13, 0) if False else a.emit16(0x9800)  # ldr r0, [sp, #0] = orig denom_lbl
        a.cbz(0, "lmmr_done_f")
        a.bl_abs(ext.lv_is_valid)
        a.cbz(0, "lmmr_done_f")
        a.ldrh_i(2, 4, 2)
        a.movw(3, 1024)
        a.cmp_r(2, 3)
        a.bcond("ne", "lmmr_fgiant")
        a.ldr_lit(2, ext.dec_mode_ram)
        a.ldrb_i(2, 2, 0)
        a.cbnz(2, "lmmr_fgiant")
        a.ldr_lit(1, ext.denom_1024_font)
        a.b("lmmr_fset")
        a.label("lmmr_fgiant")
        a.ldr_lit(1, ext.main_frac_font)
        a.label("lmmr_fset")
        a.emit16(0x9800)                # ldr r0, [sp, #0]
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.label("lmmr_done_f")
        a.ldr_lit(0, 0xCCCCCCCD)
        a.mov(12, 0)                    # ip = 0xcccccccd（必须在 BL 之后恢复，防被 lv_text_font 改写！）
        a.pop_w(0x400D)                 # pop.w {r0, r2, r3, lr}
        a.bw_abs(ext.m_render_post_tbb_va)

        # Multi_render @ 0x0800c8d2: 保护 r0(denom_lbl), r2(pwr), 设置 r1=disp_state!
        a.label("lm_multirender_calc")
        a.push([0, 2, 3], lr=True)
        a.cmp_i(2, 0x64)
        a.bcond("ls", "lmmur_ok")
        a.movs_i(2, 0x64)
        a.label("lmmur_ok")
        a.rsb_i(1, 2, 0x64)
        a.movs_i(0, 10)
        a.udiv(3, 1, 0)
        a.movw(0, 1024)
        a.lsrs_r(0, 3)
        a.ldr_lit(1, ext.disp_state_ram)
        a.strh_i(0, 1, 4)               # [r1, #4] = denom
        a.emit16(0x9800)                # ldr r0, [sp, #0] = denom_lbl
        a.cbz(0, "lmmur_done_f")
        a.bl_abs(ext.lv_is_valid)
        a.cbz(0, "lmmur_done_f")
        a.ldr_lit(1, ext.disp_state_ram)
        a.ldrh_i(2, 1, 4)
        a.movw(3, 1024)
        a.cmp_r(2, 3)
        a.bcond("ne", "lmmur_fgiant")
        a.ldr_lit(2, ext.dec_mode_ram)
        a.ldrb_i(2, 2, 0)
        a.cbnz(2, "lmmur_fgiant")
        a.ldr_lit(1, ext.denom_1024_font)
        a.b("lmmur_fset")
        a.label("lmmur_fgiant")
        a.ldr_lit(1, ext.main_frac_font)
        a.label("lmmur_fset")
        a.emit16(0x9800)                # ldr r0, [sp, #0]
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.label("lmmur_done_f")
        a.ldr_lit(1, ext.disp_state_ram)
        a.pop_w(0x400D)                 # pop.w {r0, r2, r3, lr}
        a.bw_abs(ext.multi_render_post_tbb_va)

    if od11:
        # M_render fraction prefix @ 0x0800c5c4: `[r6]` = " 1.1/" (OD11) vs "   1/" (normal)
        a.label("lm_mrender_num1")
        a.push([0, 1, 2, 3], lr=True)
        a.ldr_lit(0, ext.ext_sram)
        a.ldrb_i(1, 0, 3)
        a.cmp_i(1, EXT_INIT_MAGIC)
        a.bcond("ne", "lmr1_norm")
        a.ldrb_i(1, 0, 0)
        a.cmp_i(1, 1)
        a.bcond("ne", "lmr1_norm")
        a.ldrh_i(1, 4, 2)               # denom
        a.cmp_i(1, 1)
        a.bcond("ne", "lmr1_norm")
        a.ldrb_i(1, 4, 0)               # rem
        a.cbnz(1, "lmr1_norm")
        a.ldr_i(0, 6, 0)
        a.adr_str(1, " 1.1/")
        a.bl_abs(ext.lv_set_text)
        a.pop([0, 1, 2, 3], pc=True)
        a.label("lmr1_norm")
        a.ldr_i(0, 6, 0)
        a.adr_str(1, "   1/")
        a.bl_abs(ext.lv_set_text)
        a.pop([0, 1, 2, 3], pc=True)

        # M_render decimal 10 @ 0x0800c5e4: r0=denom_lbl, r2=10
        a.label("lm_mrender_dec10")
        a.push([0, 1, 2, 3], lr=True)
        a.ldr_lit(1, ext.ext_sram)
        a.ldrb_i(3, 1, 3)
        a.cmp_i(3, EXT_INIT_MAGIC)
        a.bcond("ne", "lmd10_norm")
        a.ldrb_i(3, 1, 0)
        a.cmp_i(3, 1)
        a.bcond("ne", "lmd10_norm")
        a.adr_str(1, "11.0")
        a.bl_abs(ext.lv_set_text)
        a.pop([0, 1, 2, 3], pc=True)
        a.label("lmd10_norm")
        a.adr_str(1, "%d")
        a.movs_i(2, 10)
        a.bl_abs(ext.lv_set_text_fmt)
        a.pop([0, 1, 2, 3], pc=True)

    a.flush_pool()

    # 5) The stock mode strip starts at y=36. Keep the entire 46x24
    # badge inside the 240 px circle and above the strip.
    from . import v100_menu

    # LVGL can recycle the previous screen's memory during a transition.
    # An address can be valid again but no longer refer to a label.
    for owner, slots in ((4, (4,)), (8, (8, 12, rx.ROW, rx.VALUE, AR_OFF_ROW, AR_OFF_VAL))):
        if owner == 4 and not ui:
            continue
        a.label(f"lm_delete_{owner}")
        a.ldr_i(1, 0, 4)  # current_target
        a.ldr_lit(0, ext.ext_sram)
        a.ldr_i(2, 0, owner)
        a.cmp_r(1, 2)
        a.bcond("ne", f"lm_keep_{owner}")
        a.movs_i(1, 0)
        for slot in slots:
            if slot < AR_OFF_ROW or ar_on:
                a.str_w_i(1, 0, slot)
        a.label(f"lm_keep_{owner}")
        a.bx_lr()

    if ui:
        a.label("lm_tc_tramp")
        a.push_w(0x41F0)                # displaced `push.w {r4,r5,r6,r7,r8,lr}`
        a.bw_abs(ext.topbar_create_va + 4)

        a.label("lm_tc_wrap")
        a.push([0, 4, 5], lr=True)
        a.mov(5, 0)
        a.bl("ext_ensure_init")
        a.mov(0, 5)
        a.bl("lm_tc_tramp")
        a.ldr_lit(4, ext.ext_sram)
        a.mov(0, 5)
        a.bl_abs(ext.lv_lbl_create)
        a.mov(5, 0)                     # r5 = badge obj
        a.str_i(5, 4, 4)                # ext_sram[+4] = KEY_BADGE_PTR
        v100_menu.on_delete(a, ext, "lm_delete_4")
        a.mov(0, 5)
        a.movs_i(1, 120)
        a.movs_i(2, 11)
        a.bl_abs(ext.lv_set_pos)
        a.mov(0, 5)
        a.movs_i(1, 46)
        a.movs_i(2, 24)
        a.bl_abs(ext.lv_set_size)
        a.mov(0, 5)
        a.ldr_lit(1, ext.ui_font)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.mov(0, 5)
        a.movs_i(1, 2)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_align)
        a.mov(0, 5)
        a.movs_i(1, 6)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_radius)
        a.mov(0, 5)
        a.movs_i(1, 255)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_bg_opa)
        a.bl("lm_upd_badge")
        a.pop([0, 4, 5], pc=True)

        a.label("lm_tu_tramp")
        a.push_w(0x5FF0)                # displaced `push.w {r4..r8,sb,sl,fp,ip,lr}`
        a.bw_abs(ext.topbar_upd_va + 4)

        a.label("lm_tu_wrap")
        a.push([4], lr=True)
        a.bl("lm_tu_tramp")
        a.bl("lm_upd_badge")
        a.pop([4], pc=True)

        a.label("lm_upd_badge")
        a.push([4, 5], lr=True)
        a.bl("ext_ensure_init")
        a.ldr_lit(4, ext.ext_sram)
        a.ldr_i(5, 4, 4)
        a.cmp_i(5, 0)
        a.bcond_w("eq", "lmub_done")
        a.mov(0, 5)
        a.bl_abs(ext.lv_is_valid)
        a.cmp_i(0, 0)
        a.bcond_w("eq", "lmub_done")
        if ar_on:
            a.ldrb_w_i(0, 4, AR_OFF_ATK)
            a.cbz(0, "lmub_no_atk")
            a.mov(0, 5)
            a.movs_i(1, 1)              # clear HIDDEN
            a.bl_abs(ext.lv_clear_flag)
            a.mov(0, 5)
            a.movw(1, COL_RED)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_bg_color)
            a.mov(0, 5)
            a.movw(1, COL_WHITE)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_text_color)
            a.mov(0, 5)
            a.adr_str(1, "ATK")
            a.bl_abs(ext.lv_set_text)
            a.pop([4, 5], pc=True)
            a.label("lmub_no_atk")
        a.ldr_lit(0, spec.flag_addr)
        a.ldrb_i(0, 0, 0)
        a.cmp_i(0, spec.flag_on_val)
        a.bcond("ne", "lmub_off")
        a.mov(0, 5)
        a.movs_i(1, 1)                  # clear HIDDEN
        a.bl_abs(ext.lv_clear_flag)
        if ar_on:
            a.ldrb_w_i(0, 4, AR_OFF_FLAG)
            a.cbz(0, "lmub_plain")
            a.mov(0, 5)
            a.movw(1, COL_CYAN)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_bg_color)
            a.mov(0, 5)
            a.movs_i(1, COL_BLACK)
            a.movs_i(2, 0)
            a.bl_abs(ext.lv_text_color)
            a.mov(0, 5)
            a.adr_str(1, "AR")
            a.bl_abs(ext.lv_set_text)
            a.pop([4, 5], pc=True)
            a.label("lmub_plain")
        a.mov(0, 5)
        a.movw(1, COL_GREEN)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_bg_color)
        a.mov(0, 5)
        a.movs_i(1, COL_BLACK)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.mov(0, 5)
        a.adr_str(1, "KEY")
        a.bl_abs(ext.lv_set_text)
        a.pop([4, 5], pc=True)
        a.label("lmub_off")
        a.mov(0, 5)
        a.movs_i(1, 1)                  # add HIDDEN (KEY OFF 恢复原版显示)
        a.bl_abs(ext.lv_add_flag)
        a.label("lmub_done")
        a.pop([4, 5], pc=True)
        a.flush_pool()

    # ------------------------------------------------------------------
    # 6) Lux Master Flash 持久化（Beep 高位 bit 6 存 AR_FLAG、bit 7 存 KEY_FLAG）与恢复出厂清零
    # ------------------------------------------------------------------
    a.label("cave_lm_pack_key")
    a.push([0, 4])
    a.ldrb_i(3, 2, 0)
    a.ldr_lit(0, ext.ext_sram)
    a.ldrb_i(4, 0, 0x13)                # PERSIST_MAGIC
    a.cmp_i(4, PERSIST_MAGIC)
    a.bcond("ne", "lmpk_st")
    rx.pack(a)
    if ar_on:
        a.ldrb_w_i(4, 0, AR_OFF_FLAG)   # AR_FLAG -> bit 6
        a.and_i(4, 4, 1)
        a.lsls_i(4, 4, 6)
        a.orrs(3, 4)
    a.ldrb_i(4, 0, 0x10)                # KEY_FLAG -> bit 7
    a.and_i(4, 4, 1)
    a.lsls_i(4, 4, 7)
    a.orrs(3, 4)
    a.label("lmpk_st")
    a.strb_i(3, 1, 0)
    a.pop([0, 4])
    a.bw_abs(ext.pack_key_va + 4)       # 叶函数 0x08009A58..0x08009B58(bx lr) 零破坏 LR！

    a.label("cave_lm_unpack_key")
    a.push([1, 4])
    a.ldrb_i(3, 0, 0)
    a.ldr_lit(1, ext.ext_sram)
    a.cmp_i(3, 0xFF)
    a.bcond("eq", "lmupk_virgin")
    if ar_on:
        a.lsrs_i(4, 3, 6)
        a.and_i(4, 4, 1)
        a.strb_w_i(4, 1, AR_OFF_FLAG)   # AR_FLAG
    a.lsrs_i(4, 3, 7)
    a.and_i(4, 4, 1)
    a.strb_i(4, 1, 0x10)                # KEY_FLAG
    rx.unpack(a)
    a.and_i(3, 3, 0x1F)  # 剥离高位还原原版 Beep
    a.b("lmupk_magic")
    a.label("lmupk_virgin")
    a.movs_i(4, 0)
    a.strb_i(4, 1, rx.PREF)
    a.strb_i(4, 1, 0x10)
    if ar_on:
        a.strb_w_i(4, 1, AR_OFF_FLAG)
    a.label("lmupk_magic")
    a.movs_i(4, PERSIST_MAGIC)
    a.strb_i(4, 1, 0x13)
    a.strb_i(3, 2, 0)
    a.pop([1, 4])
    a.bw_abs(ext.unpack_key_va + 4)     # 叶函数 0x08020BA8..0x08020CB2(bx lr) 零破坏 LR！

    a.label("cave_lm_reset")
    a.push([0, 1, 2], lr=True)
    a.bl("lm_rx_release")
    a.ldr_lit(0, ext.ext_sram)
    a.movs_i(1, 0)
    a.strb_i(1, 0, 0)                   # OD11_FLAG = 0
    a.strb_i(1, 0, rx.PREF)
    a.strb_i(1, 0, 0x10)                # KEY_FLAG = 0
    if ar_on:
        a.strb_w_i(1, 0, AR_OFF_FLAG)   # AR_FLAG = 0
        a.strb_w_i(1, 0, AR_OFF_ATK)    # ATK_FLAG = 0
    a.movs_i(1, PERSIST_MAGIC)
    a.strb_i(1, 0, 0x13)
    a.ldr_lit(0, spec.prev_id_addr)
    a.movs_i(1, 0xFF)
    a.strb_i(1, 0, 0)
    a.pop_w(0x4007)
    a.bw_abs(ext.freset_target_va)

    a.flush_pool()

    # ------------------------------------------------------------------
    # 7) 设置子菜单第 3 页独立圆形 KEY、可选 AR 与 TTL RX，保留 Auto Off
    # ------------------------------------------------------------------
    a.label("lm_upd_key_btn")
    a.push([4, 5, 6], lr=True)
    a.bl("ext_ensure_init")
    a.ldr_lit(4, ext.ext_sram)
    a.ldr_i(5, 4, 8)                    # LM_KEY_BTN_PTR
    a.ldr_i(6, 4, 12)                   # LM_KEY_LBL_PTR
    a.cmp_i(5, 0)
    a.bcond_w("eq", "lmuk_ar")
    a.mov(0, 5)
    a.bl_abs(ext.lv_is_valid)
    a.cmp_i(0, 0)
    a.bcond_w("eq", "lmuk_ar")
    a.cmp_i(6, 0)
    a.bcond_w("eq", "lmuk_ar")
    a.mov(0, 6)
    a.bl_abs(ext.lv_is_valid)
    a.cmp_i(0, 0)
    a.bcond_w("eq", "lmuk_ar")
    if ar_on:
        a.ldrb_w_i(0, 4, AR_OFF_ATK)
        a.cbz(0, "lmuk_normal")
        a.mov(0, 5)
        a.movw(1, COL_RED)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_bg_color)
        a.mov(0, 6)
        a.movw(1, COL_WHITE)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.mov(0, 6)
        a.adr_str(1, "KEY\nATK")
        a.bl_abs(ext.lv_set_text)
        a.b("lmuk_ar")
        a.label("lmuk_normal")
    a.ldrb_i(0, 4, 0x10)                # KEY_FLAG
    a.cbz(0, "lmuk_off")
    a.mov(0, 5)
    a.movw(1, COL_GREEN)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_bg_color)
    a.mov(0, 6)
    a.movs_i(1, COL_BLACK)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_color)
    a.mov(0, 6)
    a.adr_str(1, "KEY\nON")
    a.bl_abs(ext.lv_set_text)
    a.b("lmuk_ar")
    a.label("lmuk_off")
    a.mov(0, 5)
    a.movw(1, COL_LM_OFF)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_bg_color)
    a.mov(0, 6)
    a.movw(1, COL_WHITE)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_color)
    a.mov(0, 6)
    a.adr_str(1, "KEY\nOFF")
    a.bl_abs(ext.lv_set_text)

    a.label("lmuk_ar")
    if ar_on:
        a.ldr_w_i(5, 4, AR_OFF_ROW)     # LM_AR_BTN_PTR
        a.ldr_w_i(6, 4, AR_OFF_VAL)     # LM_AR_LBL_PTR
        a.cmp_i(5, 0)
        a.bcond_w("eq", "lmuk_done")
        a.mov(0, 5)
        a.bl_abs(ext.lv_is_valid)
        a.cmp_i(0, 0)
        a.bcond_w("eq", "lmuk_done")
        a.cmp_i(6, 0)
        a.bcond_w("eq", "lmuk_done")
        a.mov(0, 6)
        a.bl_abs(ext.lv_is_valid)
        a.cmp_i(0, 0)
        a.bcond_w("eq", "lmuk_done")
        a.ldrb_w_i(0, 4, AR_OFF_FLAG)
        a.cbz(0, "lmukar_off")
        a.ldrb_i(0, 4, 0x10)
        a.cbnz(0, "lmukar_active")
        a.mov(0, 5)
        a.movw(1, COL_GOLD)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_bg_color)
        a.mov(0, 6)
        a.movs_i(1, COL_BLACK)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.mov(0, 6)
        a.adr_str(1, "AR\nPAUSE")
        a.bl_abs(ext.lv_set_text)
        a.b("lmuk_done")
        a.label("lmukar_active")
        a.mov(0, 5)
        a.movw(1, COL_CYAN)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_bg_color)
        a.mov(0, 6)
        a.movs_i(1, COL_BLACK)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.mov(0, 6)
        a.adr_str(1, "AR\nON")
        a.bl_abs(ext.lv_set_text)
        a.b("lmuk_done")
        a.label("lmukar_off")
        a.mov(0, 5)
        a.movw(1, COL_LM_OFF)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_bg_color)
        a.mov(0, 6)
        a.movw(1, COL_WHITE)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.mov(0, 6)
        a.adr_str(1, "AR\nOFF")
        a.bl_abs(ext.lv_set_text)
    a.label("lmuk_done")
    a.pop([4, 5, 6], pc=True)

    a.label("cb_lm_key_btn")
    a.push([4], lr=True)
    a.bl_abs(ext.lv_event_get_code)
    a.cmp_i(0, 4)                       # LV_EVENT_SHORT_CLICKED
    a.bcond("ne", "clkb_ret")
    a.bl("ext_ensure_init")
    a.ldr_lit(4, ext.ext_sram)
    if ar_on:
        a.ldrb_w_i(0, 4, AR_OFF_ATK)
        a.cbz(0, "clkb_toggle")
        a.movs_i(0, 0)
        a.strb_w_i(0, 4, AR_OFF_ATK)
        a.b("clkb_update")
        a.label("clkb_toggle")
    a.ldrb_i(0, 4, 0x10)
    a.eor_i(0, 0, 1)
    a.strb_i(0, 4, 0x10)
    a.movs_i(0, PERSIST_MAGIC)
    a.strb_i(0, 4, 0x13)
    a.ldr_lit(4, spec.prev_id_addr)
    a.movs_i(0, 0xFF)
    a.strb_i(0, 4, 0)
    a.ldr_lit(4, ext.save_flag_addr)
    a.movs_i(0, 1)
    a.strb_i(0, 4, 0)
    a.label("clkb_update")
    a.bl("lm_upd_key_btn")
    if ui:
        a.bl("lm_upd_badge")
    a.label("clkb_ret")
    a.pop([4], pc=True)

    if ar_on:
        a.label("cb_lm_ar_btn")
        a.push([4], lr=True)
        a.bl_abs(ext.lv_event_get_code)
        a.cmp_i(0, 4)                   # LV_EVENT_SHORT_CLICKED
        a.bcond("ne", "clar_ret")
        a.bl("ext_ensure_init")
        a.ldr_lit(4, ext.ext_sram)
        a.ldrb_w_i(0, 4, AR_OFF_FLAG)
        a.eor_i(0, 0, 1)
        a.strb_w_i(0, 4, AR_OFF_FLAG)
        a.movs_i(1, 0)
        a.strb_w_i(1, 4, AR_OFF_ATK)
        a.cbz(0, "clar_keep_key")
        a.movs_i(1, spec.flag_on_val)
        a.strb_i(1, 4, 0x10)            # 开抗重放自动联动开启 KEY
        a.label("clar_keep_key")
        a.movs_i(0, PERSIST_MAGIC)
        a.strb_i(0, 4, 0x13)
        a.ldr_lit(4, spec.prev_id_addr)
        a.movs_i(0, 0xFF)
        a.strb_i(0, 4, 0)
        a.ldr_lit(4, ext.save_flag_addr)
        a.movs_i(0, 1)
        a.strb_i(0, 4, 0)
        a.bl("lm_upd_key_btn")
        if ui:
            a.bl("lm_upd_badge")
        a.label("clar_ret")
        a.pop([4], pc=True)

    a.label("cave_lm_add_key_btn")
    a.push([4, 5, 6, 7], lr=True)
    a.bl("ext_ensure_init")
    a.ldr_w_i(0, 4, 0x190)              # Page 3 container
    a.bl_abs(ext.lv_btn_create)
    a.mov(5, 0)                         # r5 = KEY btn
    a.ldr_lit(7, ext.ext_sram)
    a.str_i(5, 7, 8)                    # LM_KEY_BTN_PTR
    v100_menu.on_delete(a, ext, "lm_delete_8")
    a.mov(0, 5)
    a.movs_i(1, 60 if ar_on else 80)
    a.movs_i(2, 60 if ar_on else 80)
    a.bl_abs(ext.lv_set_size)
    a.mov(0, 5)
    a.movs_i(1, 16 if ar_on else 36)
    a.movs_i(2, 132 if ar_on else 124)
    a.bl_abs(ext.lv_set_pos)
    a.mov(0, 5)
    a.movs_i(1, 30 if ar_on else 40)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_radius)
    a.mov(0, 5)
    a.movs_i(1, 255)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_bg_opa)
    a.mov(0, 5)
    a.ldr_label(1, "cb_lm_key_btn", thumb_bit=True)
    a.movs_i(2, 4)                      # LV_EVENT_SHORT_CLICKED
    a.movs_i(3, 0)
    a.bl_abs(ext.lv_add_event_cb)
    a.mov(0, 5)
    a.bl_abs(ext.lv_lbl_create)
    a.mov(6, 0)                         # r6 = KEY lbl
    a.str_i(6, 7, 12)                   # LM_KEY_LBL_PTR
    a.movs_i(1, 9)                      # LV_ALIGN_CENTER
    a.movs_i(2, 0)
    a.movs_i(3, 0)
    a.bl_abs(ext.lv_align)
    a.mov(0, 6)
    a.ldr_lit(1, ext.ui_font)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_font)
    a.mov(0, 6)
    a.movs_i(1, 2)                      # LV_TEXT_ALIGN_CENTER
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_align)

    if ar_on:
        # 中间圆形 AR 按钮
        a.ldr_w_i(0, 4, 0x190)          # Page 3 container
        a.bl_abs(ext.lv_btn_create)
        a.mov(5, 0)                     # r5 = AR btn
        a.str_w_i(5, 7, AR_OFF_ROW)     # LM_AR_BTN_PTR
        a.movs_i(1, 76)
        a.movs_i(2, 76)
        a.bl_abs(ext.lv_set_size)
        a.mov(0, 5)
        a.movs_i(1, 82)
        a.movs_i(2, 124)
        a.bl_abs(ext.lv_set_pos)
        a.mov(0, 5)
        a.movs_i(1, 38)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_radius)
        a.mov(0, 5)
        a.movs_i(1, 255)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_bg_opa)
        a.mov(0, 5)
        a.ldr_label(1, "cb_lm_ar_btn", thumb_bit=True)
        a.movs_i(2, 4)                  # LV_EVENT_SHORT_CLICKED
        a.movs_i(3, 0)
        a.bl_abs(ext.lv_add_event_cb)
        a.mov(0, 5)
        a.bl_abs(ext.lv_lbl_create)
        a.mov(6, 0)                     # r6 = AR lbl
        a.str_w_i(6, 7, AR_OFF_VAL)     # LM_AR_LBL_PTR
        a.movs_i(1, 9)                  # LV_ALIGN_CENTER
        a.movs_i(2, 0)
        a.movs_i(3, 0)
        a.bl_abs(ext.lv_align)
        a.mov(0, 6)
        a.ldr_lit(1, ext.ui_font)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.mov(0, 6)
        a.movs_i(1, 2)                  # LV_TEXT_ALIGN_CENTER
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_align)

    rx.create(a, ext, ar_on)
    a.bl("lm_upd_key_btn")
    # 执行原位被顶掉的两条指令：ldr.w r0, [r4, #0xa4]; bl lv_obj_create
    a.ldr_w_i(0, 4, 0xA4)
    a.bl_abs(ext.lv_obj_create)
    a.pop([4, 5, 6, 7], pc=True)
    a.flush_pool()

    # ------------------------------------------------------------------
    # 8) Lux Master HSS 下溢修复 (0x0800B0C8) 与 2.4G RF 0xA9 RX 0xFE (0x0800E004)
    # ------------------------------------------------------------------
    a.label("cave_lm_rf_rx_m")
    a.push([3], lr=True)
    a.bl("ext_ensure_init")
    a.ldr_lit(0, ext.cur_grp_ram)
    a.ldrb_i(0, 0, 0)
    a.ldr_lit(1, ext.m_arr_ram)
    if od11:
        a.cmp_i(2, 0xFE)
        a.bcond("ne", "lmrrm_norm")
        a.movs_i(2, 0)
        a.strb_r(2, 1, 0)
        a.ldr_lit(3, ext.ext_sram)
        a.movs_i(2, 1)
        a.strb_i(2, 3, 0)               # OD11_FLAG = 1
        a.ldr_lit(3, ext.ui_redraw_addr)
        a.ldrb_i(2, 3, 0)
        a.orr_i(2, 2, 4)                # 置位 UI 重绘标志
        a.strb_i(2, 3, 0)
        a.pop_w(0x4008)                 # pop.w {r3, lr}
        a.bw_abs(ext.rf_rx_m_done_va)
        a.label("lmrrm_norm")
        a.ldr_lit(3, ext.ext_sram)
        a.ldrb_i(3, 3, 0)
        a.cbz(3, "lmrrm_clamp")
        a.ldr_lit(3, ext.ext_sram)
        a.push([2])
        a.movs_i(2, 0)
        a.strb_i(2, 3, 0)
        a.ldr_lit(3, ext.ui_redraw_addr)
        a.ldrb_i(2, 3, 0)
        a.orr_i(2, 2, 4)
        a.strb_i(2, 3, 0)
        a.pop([2])
        a.label("lmrrm_clamp")
    a.cmp_i(2, max_pwr)
    a.bcond("ls", "lmrrm_st")
    a.cmp_i(2, 0xFF)
    a.bcond("eq", "lmrrm_st")
    a.movs_i(2, max_pwr)
    a.label("lmrrm_st")
    a.strb_r(2, 1, 0)
    a.pop_w(0x4008)                     # pop.w {r3, lr}
    a.bw_abs(ext.rf_rx_m_done_va)

    a.flush_pool()

    # 8b) 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 统一接收引擎
    nttl_spec = NATIVE_TTL_RX_SPECS[spec.device_id]
    rx.handlers(a, ext, nttl_spec, (COL_CYAN, COL_LM_OFF, COL_WHITE), NTTL_PROFILE, NTTL_OFF_STATE)
    rx.policy(a, ext, nttl_spec, od11, max_pwr)
    _emit_native_ttl_rx(a, ext.ext_sram, nttl_spec)

    # ------------------------------------------------------------------
    # 9) Lux Master 16 组拓展（A..F, 0..9 + 主屏字库 0x0804DA78 零豆腐块）
    # ------------------------------------------------------------------
    a.label("cave_lm_grp_str_r5")
    a.ldr_label(5, "lm_grp16_str")
    a.bx_lr()

    a.label("cave_lm_grp_str_r1")
    a.ldr_label(1, "lm_grp16_str")
    a.bx_lr()

    a.label("cave_lm_grp_roller_idx")
    a.ldrb_i(0, 0, 0)
    a.adds_i8(0, 6)
    a.and_i(1, 0, 0x0F)                 # idx = (wire + 6) & 0xF
    a.bx_lr()

    a.label("cave_lm_grp_sync")
    a.ldr_lit(0, ext.rf_rx_grp_ram)
    a.ldrb_i(0, 0, 0)
    a.cmp_i(0, 0x0A)
    a.bcond("lo", "lmgs_def")
    a.cmp_i(0, 0x0E)
    a.bcond("hi", "lmgs_def")
    a.subs_i8(0, 9)
    a.b("lmgs_st")
    a.label("lmgs_def")
    a.movs_i(0, 1)
    a.label("lmgs_st")
    a.strb_w_i(0, 12, 0x13)             # [ip, #0x13] = cur_grp (1..5 绝不越界)
    a.bw_abs(ext.grp_sync_va + 10)

    a.label("cave_lm_grp_cb")
    a.mov(0, 8)
    a.bl_abs(ext.lv_roller_get_sel)     # r0 = idx (0..15)
    a.mov(4, 0)
    a.adds_i8(0, 10)
    a.and_i(0, 0, 0x0F)                 # r0 = wire = (idx + 10) & 0xF
    a.ldr_lit(5, ext.rf_rx_grp_ram)
    a.strb_i(0, 5, 0)
    a.ldr_lit(1, ext.rf_mode_ram)
    a.ldrb_i(1, 1, 0)
    a.ldr_lit(2, ext.cur_grp_ram)
    a.cmp_i(1, 1)
    a.bcond("ne", "lmgc_loc")
    a.cmp_i(4, 5)
    a.bcond("hs", "lmgc_c1")
    a.adds_i3(3, 4, 1)
    a.b("lmgc_st")
    a.label("lmgc_c1")
    a.movs_i(3, 1)
    a.b("lmgc_st")
    a.label("lmgc_loc")
    a.movs_i(3, 0)
    a.label("lmgc_st")
    a.strb_i(3, 2, 0)
    a.ldr_lit(3, ext.save_flag_addr)
    a.movs_i(1, 1)
    a.strb_i(1, 3, 0)
    a.add_sp(0x24)
    a.pop_w(0x8FF0)                     # pop.w {r4..fp, pc}

    a.label("cave_lm_grp_char")
    a.cmp_i(0, 10)
    a.bcond("lo", "lmgch_dig")
    a.mov(2, 0)
    a.adds_i8(2, 0x37)                  # 'A'..'F'
    a.bx_lr()
    a.label("lmgch_dig")
    a.mov(2, 0)
    a.adds_i8(2, 0x30)                  # '0'..'9'
    a.bx_lr()

    a.flush_pool()
    a.align(4)
    a.label("lm_grp16_str")
    a.emit(b"A\nB\nC\nD\nE\nF\n0\n1\n2\n3\n4\n5\n6\n7\n8\n9\x00")
    a.align(4)

    # 10) 三层抗重放内核（SPECK-64/128 + CC2500 物理层反制 + 4 槽滑动窗/双帧重同步）
    if ar_on:
        assert ext.ar is not None
        _emit_ar_core(a, spec, ext.ext_sram, ext.ar, key, is_lux=True, tx_id=0)

    blob = a.finalize()
    labels = dict(a.labels)
    patches: list[tuple[int, bytes, bytes, str]] = []

    # A) 常开核心：V9.1.2 + 独立圆形 KEY 按钮 + Flash 持久化 + 16 组 + 2.4G RX 0xFE
    patches.append((
        ext.ver_site,
        VER_ORIG_8,
        VER_NEW_8,
        "LM 本机版本号显示: V%d.%d%d -> V9.1.2",
    ))
    patches.append((
        ext.pack_key_va,
        ext.pack_key_orig4,
        _t_bw(ext.pack_key_va, labels["cave_lm_pack_key"]),
        "LM Flash pack 钩子(B.W叶函数零破坏LR)：TTL/AR/KEY_FLAG 持久化存入 Beep 高位 bit 5..7（不占 Auto Off）",
    ))
    patches.append((
        ext.unpack_key_va,
        ext.unpack_key_orig4,
        _t_bw(ext.unpack_key_va, labels["cave_lm_unpack_key"]),
        "LM Flash unpack 钩子(B.W叶函数零破坏LR)：开机恢复 TTL/AR/KEY_FLAG 并还原 Beep 低位",
    ))
    patches.append((
        ext.freset_bl_va,
        ext.freset_orig4,
        _t_bl(ext.freset_bl_va, labels["cave_lm_reset"]),
        "LM 恢复出厂设置钩子：清零 KEY_FLAG 与 OD11_FLAG",
    ))
    patches.append((
        ext.setting_p3_hook_va,
        ext.setting_p3_orig8,
        _t_bl(ext.setting_p3_hook_va, labels["cave_lm_add_key_btn"]) + NOP_2 * 2,
        "LM 设置第 3 页独立 KEY、可选 AR 与 TTL RX 按钮，保留 Auto Off",
    ))
    patches.append((
        ext.rf_rx_m_va,
        ext.rf_rx_m_orig4,
        _t_bw(ext.rf_rx_m_va, labels["cave_lm_rf_rx_m"]),
        "LM 2.4G 0xA9 接收 M 功率钩子：支持 1/1024(0x64)..1/1(0x00) 与 1.1/1(0xFE) 并置 UI 重绘",
    ))
    patches.append((
        nttl_spec["sub"],
        NTTL_SUB_ORIG4,
        _t_bw(nttl_spec["sub"], labels["lm_rx_policy"]),
        "LM 2.4G 0xA9 多品牌 Native TTL v1 (0xE0..0xE5) 接收引擎：消费 0xE0..0xE4 / 0xE5(0x50) 掩码，路由 0xE5(eff_b0) -> 0xB9",
    ))
    # 16 组补丁
    # 0x0803C810..0x0803C817: bne +4 (0xD102) + bl cave_lm_grp_str_r5 + b +6 (0xE003)
    str1_new = struct.pack("<H", 0xD102) + _t_bl(ext.grp_str1_va + 2, labels["cave_lm_grp_str_r5"]) + struct.pack("<H", 0xE003)
    patches.append((
        ext.grp_str1_va,
        ext.grp_str1_orig8,
        str1_new,
        "LM 无线页初始组别滚轮选项切换为 16 组 (A..F, 0..9)",
    ))
    patches.append((
        ext.grp_str2_va,
        ext.grp_str2_orig4,
        _t_bl(ext.grp_str2_va, labels["cave_lm_grp_str_r1"]),
        "LM 无线页切换组别滚轮选项为 16 组 (A..F, 0..9)",
    ))
    for gi_idx, gi_va in enumerate(ext.grp_roller_idx_vas):
        patches.append((
            gi_va,
            bytes.fromhex("00780a3881b2"),
            _t_bl(gi_va, labels["cave_lm_grp_roller_idx"]) + NOP_2,
            "LM 组别滚轮初始选中索引 #%d: (wire+6)&0xF 映射 16 组" % gi_idx,
        ))
    patches.append((
        ext.grp_boot_cmp_va,
        bytes.fromhex("0e2c"),
        bytes.fromhex("0f2c"),
        "LM 开机组别合法校验上限放宽: <=0x0E -> <=0x0F (0..9, A..F)",
    ))
    patches.append((
        ext.grp_sync_va,
        ext.grp_sync_orig10,
        _t_bw(ext.grp_sync_va, labels["cave_lm_grp_sync"]) + NOP_2 * 3,
        "LM 16 组无线同步 cur_grp 安全防越界映射",
    ))
    patches.append((
        ext.grp_cb_va,
        ext.grp_cb_orig4,
        _t_bw(ext.grp_cb_va, labels["cave_lm_grp_cb"]),
        "LM 16 组滚轮选择回调：写入 0x00..0x0F 线协议组别并防 cur_grp 越界",
    ))
    patches.append((
        ext.grp_char_va,
        ext.grp_char_orig4,
        _t_bl(ext.grp_char_va, labels["cave_lm_grp_char"]),
        "LM 主屏组别字符渲染支持 0..9 ('0'+wire) 与 A..F ('7'+wire)",
    ))
    patches.append((
        ext.grp_font_lit,
        struct.pack("<I", ext.grp_font_orig),
        struct.pack("<I", ext.grp_font_new),
        "LM 主屏组别字库替换 0x0805232C -> 0x0804DA78（补齐 1..9 零豆腐块）",
    ))
    if ar_on:
        assert ext.ar is not None
        patches.extend(_make_ar_patches(spec, ext.ar, labels))

    if u1024 or od11:
        patches.append((
            ext.m_lookup_va,
            bytes.fromhex("0e490d48"),
            _t_bw(ext.m_lookup_va, labels["lm_m_lookup_cave"]),
            "LM m_lookup：101 档安全单调表（下限 20µs 零升压）+ 1.1/1 满放（5600/7200µs）",
        ))
        patches.append((
            ext.enc_inc_m_va,
            ext.enc_inc_m_orig4,
            _t_bw(ext.enc_inc_m_va, labels["lm_enc_inc_m"]),
            "LM enc_inc M：降档拓展至 1/1024 且 1.1/1 -> 1/1 绝不跳档",
        ))
        patches.append((
            ext.enc_dec_m_va,
            ext.enc_dec_m_orig4,
            _t_bw(ext.enc_dec_m_va, labels["lm_enc_dec_m"]),
            "LM enc_dec M：升档严格 1/2+0.9 -> 1/1 -> 1.1/1",
        ))

    if u1024:
        patches.append((
            ext.multi_lookup_va,
            bytes.fromhex("07490648"),
            _t_bw(ext.multi_lookup_va, labels["lm_multi_lookup_cave"]),
            "LM multi_lookup：切换至 101 档安全单调表（支持 1/512 与 1/1024）",
        ))
        patches.append((
            ext.enc_inc_multi_va,
            ext.enc_inc_multi_orig4,
            _t_bw(ext.enc_inc_multi_va, labels["lm_enc_inc_multi"]),
            "LM enc_inc Multi：拓展至 1/512(0x5A) 与 1/1024(0x64)",
        ))
        patches.append((
            ext.enc_dec_multi_va,
            ext.enc_dec_multi_orig4,
            _t_bw(ext.enc_dec_multi_va, labels["lm_enc_dec_multi"]),
            "LM enc_dec Multi：支持 1/1024 -> 1/512 -> ... -> 1/4",
        ))
        patches.append((
            ext.m_render_rsb50_va,
            bytes.fromhex("c2f15001"),
            _t_bw(ext.m_render_rsb50_va, labels["lm_mrender_calc"]),
            "LM M_render 分母改 1024>>((100-pwr)/10)，清晰显示 1/512 与 1/1024",
        ))
        patches.append((
            ext.multi_render_rsb50_va,
            bytes.fromhex("c2f15001"),
            _t_bw(ext.multi_render_rsb50_va, labels["lm_multirender_calc"]),
            "LM Multi_render 分母改 1024>>((100-pwr)/10)",
        ))
        # The denominator shrinks from 67 to 42 px at 1/1024. Align the
        # adjacent labels to its bottom (-3 px) in both sizes, preserving
        # the old 67 px baseline. MOVS r3,2 / RSBS r3,r3,0 / SUBS rd,r3,1
        # supplies x=-2 and y=-3 (rd=r4 for M, r0 for Multi).
        for va, before, after in (
            (0x0800C5FA, "0f2400946ff001031122", "02235b425c1e00941222"),  # OUT_LEFT_BOTTOM
            (0x0800C610, "1422", "1522"),                                    # OUT_RIGHT_BOTTOM
            (0x0800C954, "0f2000906ff001031122", "02235b42581e00901222"),
        ):
            patches.append((va, bytes.fromhex(before), bytes.fromhex(after),
                            "LM 分数前缀与补偿值随分母缩放对齐"))
        for va, orig_b, new_b, tag in ext.imm_patches:
            patches.append((va, orig_b, new_b, "LM unlock_1024 限幅/滚轮/无线拓展 (%s)" % tag))

    if od11:
        patches.append((
            ext.vcomp_va,
            ext.vcomp_orig14,
            _t_bw(ext.vcomp_va, labels["lm_vcomp_cave"]) + NOP_2 * 5,
            "LM vcomp 低压补偿上限：OD11=1 放宽至 7200µs，OD11=0 保持原版 5500µs",
        ))
        patches.append((
            ext.m_render_set1_va,
            ext.m_render_set1_orig8,
            _t_bl(ext.m_render_set1_va, labels["lm_mrender_num1"]) + NOP_2 * 2,
            "LM M_render 分数前缀：OD11=1 显示 ' 1.1/'，否则恢复原版 '   1/'",
        ))
        patches.append((
            ext.m_render_dec10_va,
            ext.m_render_dec10_orig6,
            _t_bl(ext.m_render_dec10_va, labels["lm_mrender_dec10"]) + NOP_2,
            "LM M_render 小数 10：OD11=1 显示 '11.0'，否则原版 '10'",
        ))

    if ui:
        patches.append((
            ext.topbar_create_va,
            bytes.fromhex("2de9f041"),
            _t_bw(ext.topbar_create_va, labels["lm_tc_wrap"]),
            "LM topbar_create 包装器：创建右上角圆屏安全区 KEY 徽章",
        ))
        patches.append((
            ext.topbar_upd_va,
            bytes.fromhex("2de9f05f"),
            _t_bw(ext.topbar_upd_va, labels["lm_tu_wrap"]),
            "LM topbar_upd 包装器：KEY ON 高亮显示 / KEY OFF 隐藏恢复原版",
        ))

    return blob, labels, patches


# ===========================================================================
# 完整补丁表汇编与公共 apply()
# ===========================================================================

def _find_speedlight_03ev_slider_patches(
    pay: bytes,
    ext_sl: SpeedlightExtSpec,
) -> list[tuple[int, bytes, bytes, str]]:
    """自动定位全部 11 款触屏灯（V100×5 / V480×5 / V1mid N）0.3 EV 触屏功率滑块 32 处补丁点。

    修复：原 unlock_1024 仅放宽了 0.1 EV 步进支路（0x50 -> 0x64），遗漏了出厂默认的 0.3 EV
    触屏滑块支路（仍按 0x18 = 24 步钳位与反转，并按 0x51 刷新黄色进度条），导致拖动功率滑块时
    在 >= 1/4 档位（步骤 >= 24）立即被钳位回 1/1 (0x00) 且进度条停留在 81/101。
    本函数兼容原版与已打补丁镜像（幂等），供 apply 与 verify/_unpatch_payload 共用。
    """
    seen = {va for va, _, _, _ in ext_sl.imm_patches}
    r18_vas: list[int] = []
    lo_scan = 0x08014000 - BASE
    hi_scan = min(len(pay) - 4, 0x08020000 - BASE)
    for off in range(lo_scan, hi_scan, 2):
        h1, h2 = struct.unpack_from("<HH", pay, off)
        if (h1 & 0xFFF0) == 0xF1C0 and (h2 & 0xF0FF) in (0x0018, 0x001E):
            imm = h2 & 0xFF
            if off >= 6 and pay[off - 6:off] == bytes([imm, 0x29, 0x88, 0xBF, imm, 0x21]):
                r18_vas.append(BASE + off)
    if len(r18_vas) != 3:
        raise ValueError("0.3 EV 触屏滑块锚点数量异常: %d (%r)" % (len(r18_vas), [hex(x) for x in r18_vas]))

    patches: list[tuple[int, bytes, bytes, str]] = []
    for idx, rva in enumerate(r18_vas):
        win_lo = rva - (0x168 if idx == 0 else 0x80)
        win_hi = rva + 0x50
        off = win_lo - BASE
        end = win_hi - BASE
        while off < end:
            va = BASE + off
            h1 = struct.unpack_from("<H", pay, off)[0]
            if (h1 & 0xF800) in (0xE800, 0xF000, 0xF800) and off + 4 <= end:
                h2 = struct.unpack_from("<H", pay, off + 2)[0]
                if va not in seen:
                    if (h1 & 0xFFF0) == 0xF1C0 and (h2 & 0xF0FF) in (0x0018, 0x001E):
                        patches.append((
                            va,
                            struct.pack("<HH", h1, (h2 & 0xFF00) | 0x18),
                            struct.pack("<HH", h1, (h2 & 0xFF00) | 0x1E),
                            "unlock_1024 0.3EV 触屏滑块反转上限 0x18 -> 0x1E (slider03_rsb18->1e)",
                        ))
                        seen.add(va)
                    elif (h1 & 0xFFF0) == 0xF1B0 and h2 in (0x0F18, 0x0F1E):
                        patches.append((
                            va,
                            struct.pack("<HH", h1, 0x0F18),
                            struct.pack("<HH", h1, 0x0F1E),
                            "unlock_1024 0.3EV 触屏滑块边界比较 0x18 -> 0x1E (slider03_cmpw18->1e)",
                        ))
                        seen.add(va)
                    elif (h1 & 0xFFF0) == 0xF1C0 and (h2 & 0xF0FF) in (0x0051, 0x0065):
                        patches.append((
                            va,
                            struct.pack("<HH", h1, (h2 & 0xFF00) | 0x51),
                            struct.pack("<HH", h1, (h2 & 0xFF00) | 0x65),
                            "unlock_1024 0.3EV 触屏进度条映射 0x51 -> 0x65 (slider03_bar_rsb51->65)",
                        ))
                        seen.add(va)
                off += 4
            else:
                if va not in seen:
                    op = h1 >> 11
                    imm = h1 & 0xFF
                    if op in (0b00100, 0b00101) and imm in (0x18, 0x1E):
                        patches.append((
                            va,
                            struct.pack("<H", (h1 & 0xFF00) | 0x18),
                            struct.pack("<H", (h1 & 0xFF00) | 0x1E),
                            "unlock_1024 0.3EV 触屏滑块上限 0x18 -> 0x1E (slider03_u16_18->1e)",
                        ))
                        seen.add(va)
                    elif idx == 0 and h1 in (0x2150, 0x2164) and off >= 4 and pay[off - 4:off] == bytes.fromhex("ff2904bf"):
                        patches.append((
                            va,
                            b"\x50\x21",
                            b"\x64\x21",
                            "unlock_1024 触屏滑块 0xFF 默认下限 0x50 -> 0x64 (slider03_ff_def50->64)",
                        ))
                        seen.add(va)
                off += 2

    bar_r8_vas = [va for va, orig, _, _ in ext_sl.imm_patches if orig == bytes.fromhex("4ff05008")]
    if len(bar_r8_vas) != 1:
        raise ValueError("0.3 EV 进度条初始化锚点异常: %r" % bar_r8_vas)
    s_lo = bar_r8_vas[0]
    s_hi = s_lo + 0x390
    off = s_lo - BASE
    end = s_hi - BASE
    while off < end:
        va = BASE + off
        h1 = struct.unpack_from("<H", pay, off)[0]
        if (h1 & 0xF800) in (0xE800, 0xF000, 0xF800) and off + 4 <= end:
            h2 = struct.unpack_from("<H", pay, off + 2)[0]
            if va not in seen and h1 == 0xF04F and (h2 & 0xF0FF) in (0x0018, 0x001E):
                patches.append((
                    va,
                    struct.pack("<HH", h1, (h2 & 0xFF00) | 0x18),
                    struct.pack("<HH", h1, (h2 & 0xFF00) | 0x1E),
                    "unlock_1024 0.3EV 进度条最大步数 0x18 -> 0x1E (bar_sb_18->1e)",
                ))
                seen.add(va)
            off += 4
        else:
            if va not in seen and h1 in (0x2218, 0x221E, 0x2818, 0x281E):
                patches.append((
                    va,
                    struct.pack("<H", (h1 & 0xFF00) | 0x18),
                    struct.pack("<H", (h1 & 0xFF00) | 0x1E),
                    "unlock_1024 0.3EV 滑块范围设定 0x18 -> 0x1E (bar03_18->1e)",
                ))
                seen.add(va)
            off += 2
    if len(patches) != 32:
        raise ValueError("0.3 EV 触屏滑块补丁数应为 32，实际 %d" % len(patches))
    return patches


def _patch_entries(
    spec: FamilySpec,
    key: int,
    opts: dict | None = None,
    payload_in: bytes | None = None,
) -> tuple[list[tuple[int, bytes, bytes, str]], dict[str, int]]:
    """返回 payload 内全部原位补丁项 ``[(va, orig, new, desc), ...]`` 与扩展标签表。"""
    lay = cave_layout(spec)
    entries: list[tuple[int, bytes, bytes, str]] = []

    # 1) S2 (rf_set_sync) 10 B -> B.W cave_s2 + 3*NOP
    entries.append((
        spec.s2.movw,
        spec.s2.orig10,
        build_sync_patch_10(spec.s2, lay["s2"]),
        "rf_set_sync 同步字计算 10 B -> B.W 0x%08X（保留原版写 reg4/5 + SCAL + 延时）" % lay["s2"],
    ))

    # 2) S1 (rf_wireless_sync_set) 10 B -> B.W cave_s1 + 3*NOP
    if spec.s1 is not None:
        entries.append((
            spec.s1.movw,
            spec.s1.orig10,
            build_sync_patch_10(spec.s1, lay["s1"]),
            "rf_wireless_sync_set 同步字计算 10 B -> B.W 0x%08X（防止无线同步退出恢复公开同步字）"
            % lay["s1"],
        ))

    # 3) 即时生效点击 hook
    if spec.click_v100 is not None:
        entries.append((
            spec.click_v100.click_m_addr,
            spec.click_v100.click_m_orig,
            _t_bl(spec.click_v100.click_m_addr, lay["set0"]),
            "Units 点击 m(关闭密钥) -> BL 0x%08X（置 Units=0 并令 prev_id=0xFF 即时刷新同步字）"
            % lay["set0"],
        ))
        entries.append((
            spec.click_v100.click_ft_addr,
            spec.click_v100.click_ft_orig,
            _t_bl(spec.click_v100.click_ft_addr, lay["set1"]),
            "Units 点击 ft(开启密钥) -> BL 0x%08X（置 Units=1 并令 prev_id=0xFF 即时刷新同步字）"
            % lay["set1"],
        ))
    elif spec.click_lux is not None:
        entries.append((
            spec.click_lux.addr,
            spec.click_lux.orig,
            _t_bl(spec.click_lux.addr, lay["lux_click"]),
            "Auto Off 切档回调 -> BL 0x%08X（令 prev_id=0xFF 即时触发主循环重设同步字）"
            % lay["lux_click"],
        ))

    # 4) 读者屏蔽与防覆盖保护
    for rm in spec.reader_masks:
        entries.append((rm.addr, rm.orig, rm.new, rm.desc))

    # 5) 基础代码洞写入（0x00..0x67 / 0x3F）
    cave_blob = build_cave(spec, key)
    entries.append((
        spec.cave_addr,
        b"\xff" * len(cave_blob),
        cave_blob,
        "基础代码洞 %d B @ 0x%08X：读开关 RAM[0x%08X]==%d -> KEY 0x%04X^(ID&0x7F)，否则 50024/(ID+1)"
        % (len(cave_blob), spec.cave_addr, spec.flag_addr, spec.flag_on_val, key),
    ))

    # 6) 扩展功能代码洞（cave_addr + 0x80）与各原位钩子（含常开核心：独立 KEY 菜单、V9.1.2、16 组、RF 0xA9）
    ext_labels: dict[str, int] = {}
    eff_opts = opts or {}
    ext_blob = b""
    ext_patches: list[tuple[int, bytes, bytes, str]] = []
    if spec.ext_sl is not None:
        ext_blob, ext_labels, ext_patches = _build_speedlight_ext(spec, key, eff_opts)
        from . import v100_menu
        assert payload_in is not None
        gr = bool(eff_opts.get("tx_gr_scroll"))
        ext_patches.extend(v100_menu.fonts(spec.ext_sl, payload_in, gr))
        if "ar_cn_font" in ext_labels:
            assert payload_in is not None
            font_va = ext_labels["ar_cn_font"]
            assert font_va == spec.cave_addr + EXT_CAVE_OFFSET + len(ext_blob)
            off = _off(spec.ext_sl.menu_font)
            ext_blob += build_ar_title_font(font_va, payload_in[off:off + 12])
        if eff_opts.get("unlock_1024", False) and payload_in is not None:
            ext_patches.extend(_find_speedlight_03ev_slider_patches(payload_in, spec.ext_sl))
            if not spec.ext_sl.is_v100:
                ext_patches.extend(hss_touch.multi_refresh(spec.ext_sl))
            for orig_s, new_s, desc_s in (
                (b"1/256\x00\x00\x00", b"1/1024\x00\x00", "主菜单功率步进摘要 1/256 -> 1/1024"),
                (b"1/256\n2.0\x00\x00\x00", b"1/1024\n0.0\x00\x00", "主菜单类型/步进滚轮 1/256\\n2.0 -> 1/1024\\n0.0"),
            ):
                pos = payload_in.find(orig_s)
                if pos < 0:
                    pos = payload_in.find(new_s)
                if pos >= 0:
                    ext_patches.append((BASE + pos, orig_s, new_s, desc_s))
    elif spec.ext_lm is not None and payload_in is not None:
        ext_blob, ext_labels, ext_patches = _build_luxmaster_ext(spec, key, eff_opts, payload_in)
    if ext_blob:
        ext_va = spec.cave_addr + EXT_CAVE_OFFSET
        entries.extend(ext_patches)
        active_tags = [k for k, v in eff_opts.items() if v]
        tag_desc = "core" + ((", " + ", ".join(active_tags)) if active_tags else "")
        entries.append((
            ext_va,
            b"\xff" * len(ext_blob),
            ext_blob,
            "扩展代码洞 %d B @ 0x%08X（%s）" % (len(ext_blob), ext_va, tag_desc),
        ))

    # 7) 机顶原版热靴 TTL 协议修复与 Master 0xE0/0xE5 双兼容发射（独立高地址 0xFF 洞，零重叠）
    if eff_opts.get("native_ttl", False) and sl_nttl.is_supported(spec.device_id):
        nttl_entries, nttl_labels = sl_nttl.plan_patches(spec.device_id, BASE)
        entries.extend(nttl_entries)
        ext_labels.update(nttl_labels)

    if eff_opts.get("unlock_1024"):
        entries.extend(hss_cm4.patches(spec.device_id))
    from . import speedlite_direct
    state = (spec.ext_sl or spec.ext_lm).ext_sram + NTTL_PROFILE
    entries.extend(speedlite_direct.patches(spec.device_id, state))
    if spec.device_id in ("v100s", "v100f", "v100o"):
        entries.extend(sl_nttl.v100_meter_patches(spec.device_id))
    return entries, ext_labels


def _split_input(spec: FamilySpec, data: bytes) -> tuple[bytes, dict | None]:
    if len(data) != spec.file_size:
        raise ValueError(
            "%s %s 固件长度应为 %d 字节，实际 %d 字节（版本不符，拒绝打补丁）"
            % (spec.model, spec.version, spec.file_size, len(data)))
    if spec.is_g3_container:
        cinfo = container.verify(data)
        if not cinfo["ok"]:
            raise ValueError("%s G3 V2.0 容器校验失败：%s" % (spec.model, cinfo["error"]))
        if cinfo["payload"] != spec.payload_size:
            raise ValueError("%s 容器 payload 长度应为 %d，实际 %d"
                             % (spec.model, spec.payload_size, cinfo["payload"]))
        if spec.embedded_name and cinfo["name"] != spec.embedded_name:
            raise ValueError("%s 容器内嵌文件名应为 %r，实际 %r"
                             % (spec.model, spec.embedded_name, cinfo["name"]))
        return data[:cinfo["payload"]], cinfo
    return data, None


def apply_spec(
    spec: FamilySpec,
    device_info: dict,
    data: bytes,
    key: int,
    options: dict | None = None,
) -> tuple[bytes, list[dict]]:
    """对原版镜像（裸 bin 或 G3 V2.0 容器）执行原位补丁，返回 ``(patched, log)``。"""
    key = common.validate_key(key)
    norm_opts = common.normalize_options(device_info, options)

    got_sha = hashlib.sha256(data).hexdigest()
    if got_sha != spec.file_sha256:
        raise ValueError(
            "%s %s 原版固件 sha256 不匹配（拒绝打补丁）\n  期望 %s\n  实际 %s"
            % (spec.model, spec.version, spec.file_sha256, got_sha))

    payload_in, cinfo = _split_input(spec, data)
    if hashlib.sha256(payload_in).hexdigest() != spec.payload_sha256:
        raise ValueError("%s payload sha256 不匹配（拒绝打补丁）" % spec.model)

    buf = bytearray(payload_in)
    log: list[dict] = []
    entries, _labels = _patch_entries(spec, key, norm_opts, payload_in)

    # 防重叠检查
    touched: set[int] = set()
    for va, orig, new, desc in entries:
        assert len(orig) == len(new)
        o = _off(va)
        for pos in range(o, o + len(orig)):
            if pos in touched:
                raise ValueError("%s 补丁地址重叠 @ 0x%08X (%s)" % (spec.model, BASE + pos, desc))
            touched.add(pos)
        got = bytes(buf[o:o + len(orig)])
        if got != orig:
            raise ValueError(
                "%s 补丁点 0x%08X 原始字节不符（拒绝打补丁）\n  期望 %s\n  实际 %s\n  说明 %s"
                % (spec.model, va, orig.hex(" "), got.hex(" "), desc))
        buf[o:o + len(new)] = new
        log.append({
            "addr": va,
            "offset": o,
            "before": orig.hex(" ") if len(orig) <= 16 else (orig[:8].hex(" ") + " … (%d B)" % len(orig)),
            "after": new.hex(" ") if len(new) <= 16 else (new[:8].hex(" ") + " … (%d B)" % len(new)),
            "desc": desc,
        })

    patched_payload = bytes(buf)
    if spec.is_g3_container:
        assert cinfo is not None
        patched = container.build(patched_payload, cinfo["name"])
        assert len(patched) == len(data), (len(patched), len(data))
        log.append({
            "addr": BASE + spec.payload_size,
            "offset": spec.payload_size,
            "before": cinfo["md5"],
            "after": hashlib.md5(patched_payload).hexdigest(),
            "desc": "G3 V2.0 容器 MD5 重算并封回（内嵌文件名 %r，总长 %d B 不变）"
                    % (cinfo["name"], len(patched)),
        })
    else:
        patched = patched_payload
        assert len(patched) == len(data)

    return patched, log


# ===========================================================================
# Unicorn 离线真机指令级验证（verify 内部延迟导入 unicorn）
# ===========================================================================

UC_FLASH = 0x08000000
UC_FLASH_SIZE = 0x100000          # 1 MiB（覆盖 0x08008000..0x080FFFFF）
UC_RAM = 0x20000000
UC_RAM_SIZE = 0xC0000             # 768 KiB（覆盖 V100 MSP 0x200AD6B8）
UC_PERIPH = 0x40000000
UC_PERIPH_SIZE = 0x40000          # 256 KiB
UC_STACK = 0x2003F000
UC_SENTINEL = 0x2003F800
MAX_INSNS = 25000


def _unpatch_payload(spec: FamilySpec, payload: bytes, entries: list[tuple[int, bytes, bytes, str]]) -> bytes:
    buf = bytearray(payload)
    for va, orig, _new, _desc in entries:
        o = _off(va)
        buf[o:o + len(orig)] = orig
    return bytes(buf)


def _uc_create(spec: FamilySpec, payload: bytes, extra_stubs: list[int] | None = None):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_PROT_ALL
    from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH, UC_FLASH_SIZE, UC_PROT_ALL)
    uc.mem_map(UC_RAM, UC_RAM_SIZE, UC_PROT_ALL)
    uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE, UC_PROT_ALL)
    uc.mem_write(BASE, payload)
    uc.mem_write(UC_SENTINEL, b"\xfe\xe7")

    stubs = [spec.write_reg, spec.delay_us, spec.cs_wait, spec.strobe]
    if spec.post_fn is not None:
        stubs.append(spec.post_fn)
    if spec.s1 is not None and spec.s1.pre_bl is not None:
        stubs.append(spec.s1.pre_bl)
    if extra_stubs:
        stubs.extend(extra_stubs)
    for addr in stubs:
        uc.mem_write(addr, b"\x70\x47")

    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    return uc


def _uc_read_cstr(uc, addr: int, max_len: int = 64) -> str:
    if addr == 0:
        return ""
    raw = bytes(uc.mem_read(addr, max_len))
    nul = raw.find(b"\x00")
    if nul >= 0:
        raw = raw[:nul]
    return raw.decode("utf-8", errors="replace")


def _uc_run_s2(spec: FamilySpec, payload: bytes, ident: int, flag: int) -> dict:
    from unicorn import UC_HOOK_CODE, UcError
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_PC, UC_ARM_REG_LR,
    )

    uc = _uc_create(spec, payload)
    uc.mem_write(spec.flag_addr, bytes([flag & 0xFF]))
    calls: list[tuple] = []
    state = {"error": None, "returned": False, "insn": 0}

    def hook(_uc, address, _size, _user):
        state["insn"] += 1
        if address == UC_SENTINEL:
            state["returned"] = True
            _uc.emu_stop()
            return
        if address == spec.write_reg:
            calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
        elif address == spec.delay_us:
            calls.append(("delay", _uc.reg_read(UC_ARM_REG_R0)))
        elif address == spec.cs_wait:
            calls.append(("cs",))
        elif address == spec.strobe:
            calls.append(("strobe", _uc.reg_read(UC_ARM_REG_R0)))
        elif spec.post_fn is not None and address == spec.post_fn:
            calls.append(("post",))

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_R0, ident & 0xFF)
    uc.reg_write(UC_ARM_REG_R1, 0x1111)
    uc.reg_write(UC_ARM_REG_R2, 0x2222)
    uc.reg_write(UC_ARM_REG_R3, 0x3333)
    try:
        uc.emu_start(spec.s2.fn | 1, 0, 0, MAX_INSNS)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X, lr=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR))
    if state["error"] is None and not state["returned"]:
        state["error"] = "未在 %d 条指令内返回 (pc=0x%08X)" % (
            MAX_INSNS, uc.reg_read(UC_ARM_REG_PC))
    return {"calls": calls, "error": state["error"]}


def _uc_run_s1(spec: FamilySpec, payload: bytes, mode: int, ch: int, ident: int, flag: int) -> dict:
    from unicorn import UC_HOOK_CODE, UcError
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_PC, UC_ARM_REG_LR,
    )

    assert spec.s1 is not None
    uc = _uc_create(spec, payload)
    uc.mem_write(spec.flag_addr, bytes([flag & 0xFF]))
    calls: list[tuple] = []
    state = {"error": None, "returned": False, "insn": 0}

    def hook(_uc, address, _size, _user):
        state["insn"] += 1
        if address == UC_SENTINEL:
            state["returned"] = True
            _uc.emu_stop()
            return
        if address == spec.write_reg:
            calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
        elif address == spec.delay_us:
            calls.append(("delay", _uc.reg_read(UC_ARM_REG_R0)))
        elif address == spec.cs_wait:
            calls.append(("cs",))
        elif address == spec.strobe:
            calls.append(("strobe", _uc.reg_read(UC_ARM_REG_R0)))
        elif spec.post_fn is not None and address == spec.post_fn:
            calls.append(("post",))
        elif spec.s1.pre_bl is not None and address == spec.s1.pre_bl:
            calls.append(("pre", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_R0, mode & 0xFF)
    uc.reg_write(UC_ARM_REG_R1, ch & 0xFF)
    uc.reg_write(UC_ARM_REG_R2, ident & 0xFF)
    try:
        uc.emu_start(spec.s1.fn | 1, 0, 0, MAX_INSNS)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X, lr=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR))
    if state["error"] is None and not state["returned"]:
        state["error"] = "未在 %d 条指令内返回 (pc=0x%08X)" % (
            MAX_INSNS, uc.reg_read(UC_ARM_REG_PC))
    return {"calls": calls, "error": state["error"]}


def _uc_run_click_hook(spec: FamilySpec, payload: bytes, target_va: int) -> dict:
    from unicorn import UC_HOOK_CODE, UcError
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC

    uc = _uc_create(spec, payload)
    uc.mem_write(spec.prev_id_addr, bytes([37]))
    uc.mem_write(spec.flag_addr, bytes([0xAA]))
    if spec.click_lux is not None:
        uc.mem_write(spec.click_lux.displaced_lit, bytes([0x0F]))

    state = {"error": None, "returned": False}

    def hook(_uc, address, _size, _user):
        if address == UC_SENTINEL:
            state["returned"] = True
            _uc.emu_stop()

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_R1, spec.settings_base)
    try:
        uc.emu_start(target_va | 1, 0, 0, 2000)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X)" % (exc, uc.reg_read(UC_ARM_REG_PC))
    return {
        "error": state["error"],
        "returned": state["returned"],
        "flag_after": uc.mem_read(spec.flag_addr, 1)[0],
        "prev_id_after": uc.mem_read(spec.prev_id_addr, 1)[0],
        "r0_after": uc.reg_read(UC_ARM_REG_R0),
    }


def _uc_check_font_glyphs(spec: FamilySpec, payload: bytes, font_va: int, text: str) -> list[str]:
    """调用固件真实 lv_font_t->get_glyph_dsc 校验字符串无缺字（零豆腐块）。"""
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_SP, UC_ARM_REG_LR,
    )

    get_dsc = struct.unpack_from("<I", payload, _off(font_va))[0]
    uc = _uc_create(spec, payload)
    missing: list[str] = []
    dsc_buf = 0x20038000
    for ch in text:
        uc.mem_write(dsc_buf, b"\x00" * 32)
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_R0, font_va)
        uc.reg_write(UC_ARM_REG_R1, dsc_buf)
        uc.reg_write(UC_ARM_REG_R2, ord(ch))
        uc.reg_write(UC_ARM_REG_R3, 0)
        uc.emu_start(get_dsc | 1, UC_SENTINEL, 0, 5000)
        if not uc.reg_read(UC_ARM_REG_R0):
            missing.append(ch)
    return missing


def _uc_measure_text_width(spec: FamilySpec, payload: bytes, font_va: int, text: str) -> int:
    """调用固件真实 lv_font_t->get_glyph_dsc 计算字符串真实像素前进宽度（adv_w 累加）。"""
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_SP, UC_ARM_REG_LR,
    )

    get_dsc = struct.unpack_from("<I", payload, _off(font_va))[0]
    uc = _uc_create(spec, payload)
    dsc_buf = 0x20038000
    total = 0
    for ch in text:
        uc.mem_write(dsc_buf, b"\x00" * 32)
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_R0, font_va)
        uc.reg_write(UC_ARM_REG_R1, dsc_buf)
        uc.reg_write(UC_ARM_REG_R2, ord(ch))
        uc.reg_write(UC_ARM_REG_R3, 0)
        uc.emu_start(get_dsc | 1, UC_SENTINEL, 0, 5000)
        if not uc.reg_read(UC_ARM_REG_R0):
            return -1
        total += struct.unpack_from("<H", uc.mem_read(dsc_buf, 16), 4)[0]
    return total


def _want_rf_tail(spec: FamilySpec, sync: int) -> list[tuple]:
    seq: list[tuple] = [
        ("wreg", 4, (sync >> 8) & 0xFF),
        ("wreg", 5, sync & 0xFF),
        ("delay", 20),
        ("cs",),
        ("strobe", 0x33),
    ]
    if spec.post_fn is not None:
        seq.append(("post",))
    seq.append(("delay", 1000))
    return seq


def _verify_ar_core(
    spec: FamilySpec,
    payload: bytes,
    key: int,
    ext_sram: int,
    ar: AntiReplaySpec,
    labels: dict[str, int],
    check,
    *,
    is_lux: bool = False,
    tx_id: int = 0,
) -> None:
    """对三层抗重放真机器码执行端到端 Unicorn 2.1.4 指令级验证（与 Python antireplay.py 逐字节交叉校验）。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_R5,
        UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R10,
        UC_ARM_REG_R11, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
    )

    def mk_ar_uc(extra_stubs: list[int] | None = None):
        st = [ar.rx_spi_rx]
        if ar.rx_gpio_set:
            st.append(ar.rx_gpio_set)
        if extra_stubs:
            st.extend(extra_stubs)
        u = _uc_create(spec, payload, extra_stubs=st)
        # 还原 spec.write_reg 处的真补丁指令，让 cave_ar_wreg + 原版 SPI 循环全程真跑！
        o_wr = _off(spec.write_reg)
        u.mem_write(spec.write_reg, payload[o_wr:o_wr + 4])
        return u

    def seed_ar_state(u, *, key_on: int = 1, ar_flag: int = 1, applied: int = 0, ch_idx: int = 4, rf_id: int = 37):
        u.mem_write(ext_sram, bytes([0, 0, 0, EXT_INIT_MAGIC]))
        u.mem_write(ext_sram + 0x10, bytes([key_on, 0, 0, PERSIST_MAGIC]))
        u.mem_write(ext_sram + AR_OFF_FLAG, bytes([ar_flag, 0, applied, 0]))
        u.mem_write(ext_sram + AR_OFF_TX_CTR, struct.pack("<I", 1 << antireplay.EPOCH_SHIFT))
        u.mem_write(ext_sram + AR_OFF_LAST_CTR, b"\x00" * 16)
        u.mem_write(ext_sram + AR_OFF_CAND_CTR, b"\xff" * 16)
        u.mem_write(ar.ch_ram_addr, bytes([ch_idx]))
        u.mem_write(spec.id_addr, bytes([rf_id]))

    def capture_wreg_calls(u, start_va: int, r0_in: int = 0, r1_in: int = 0) -> list[tuple[int, int]]:
        spi_bytes: list[int] = []
        tx_seq: list[tuple[int, int]] = []
        in_cs = [False]

        def hk(_uc, addr, _sz, _u):
            if addr == UC_SENTINEL:
                _uc.emu_stop()
            elif addr == spec.cs_wait:
                if len(spi_bytes) == 2:
                    tx_seq.append((spi_bytes[0], spi_bytes[1]))
                spi_bytes.clear()
                in_cs[0] = True
            elif addr == spec.strobe:
                spi_bytes.append(_uc.reg_read(UC_ARM_REG_R0) & 0xFF)

        h = u.hook_add(UC_HOOK_CODE, hk)
        u.reg_write(UC_ARM_REG_SP, UC_STACK)
        u.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        u.reg_write(UC_ARM_REG_R0, r0_in)
        u.reg_write(UC_ARM_REG_R1, r1_in)
        u.emu_start(start_va | 1, 0, 0, 15000)
        u.hook_del(h)
        if len(spi_bytes) == 2:
            tx_seq.append((spi_bytes[0], spi_bytes[1]))
        return tx_seq

    # 1) CC2500 write_reg 拦截（PKTLEN=1->12 封堵盲闪、WHITE_DATA=1、8B 前导）+ SYNC0 原子切换 0->1 & 1->0
    u_wr = mk_ar_uc()
    seed_ar_state(u_wr, key_on=1, ar_flag=1, applied=1, ch_idx=4, rf_id=37)
    w_p6 = capture_wreg_calls(u_wr, spec.write_reg, 0x06, 1)
    w_p8 = capture_wreg_calls(u_wr, spec.write_reg, 0x08, 0x00)
    w_p13 = capture_wreg_calls(u_wr, spec.write_reg, 0x13, 0x22)
    check(w_p6 == [(0x06, 12)] and w_p8 == [(0x08, 0x40)] and w_p13 == [(0x13, 0x42)],
          "AR CC2500 write_reg 物理层反制: PKTLEN(1->12)=%s WHITE_DATA=%s 8B前导=%s"
          % (w_p6, w_p8, w_p13))

    # 2) set_channel 确定性密钥频偏 + SYNC0 切换 0->1 / 1->0 全寄存器自动同步
    f2_s = payload[_off(ar.ch_freq2_tbl) + 4]
    f1_s = payload[_off(ar.ch_freq1_tbl) + 4]
    f0_s = payload[_off(ar.ch_freq0_tbl) + 4]
    f2_ar, f1_ar, f0_ar = antireplay.apply_cc2500_freq_offset(f2_s, f1_s, f0_s, key)

    u_tr = mk_ar_uc()
    seed_ar_state(u_tr, key_on=1, ar_flag=1, applied=0, ch_idx=4, rf_id=37)
    tr_on = capture_wreg_calls(u_tr, spec.write_reg, 0x05, 0x98)
    app_on = u_tr.mem_read(ext_sram + AR_OFF_APPLIED, 1)[0]
    # 切换 AR_FLAG=0 -> SYNC0 自动恢复原版 4B/无白化/4B前导/原版频点
    u_tr.mem_write(ext_sram + AR_OFF_FLAG, b"\x00")
    tr_off = capture_wreg_calls(u_tr, spec.write_reg, 0x05, 0x98)
    app_off = u_tr.mem_read(ext_sram + AR_OFF_APPLIED, 1)[0]
    want_on = [(0x05, 0x98), (0x06, 12), (0x08, 0x40), (0x13, 0x42),
               (0x0D, f2_ar), (0x0E, f1_ar), (0x0F, f0_ar)]
    want_off = [(0x05, 0x98), (0x06, 4), (0x08, 0x00), (0x13, 0x22),
                (0x0D, f2_s), (0x0E, f1_s), (0x0F, f0_s)]
    check(tr_on == want_on and app_on == 1 and tr_off == want_off and app_off == 0,
          "AR SYNC0 原子切换 & 密钥频偏: ON->FREQ(%02X%02X%02X) OFF->原版(%02X%02X%02X)"
          % (f2_ar, f1_ar, f0_ar, f2_s, f1_s, f0_s))

    # 3) 封堵 0x1A 1-byte PKTLEN=1 极速盲闪绕过路径
    def run_1a(ar_f: int) -> int:
        u = mk_ar_uc()
        seed_ar_state(u, key_on=1, ar_flag=ar_f, applied=ar_f)
        u.mem_write(0x20039400, b"\x1a")
        u.reg_write(UC_ARM_REG_R7 if is_lux else UC_ARM_REG_R6, 0x20039400)
        end_pc = [0]

        def hk(_uc, addr, _sz, _u):
            if addr in (ar.rx_1a_va + 6, ar.rx_1a_beq_tgt):
                end_pc[0] = addr
                _uc.emu_stop()

        u.hook_add(UC_HOOK_CODE, hk)
        u.emu_start(ar.rx_1a_va | 1, 0, 0, 2000)
        return end_pc[0]

    pc_1a_on = run_1a(1)
    pc_1a_off = run_1a(0)
    check(pc_1a_on == ar.rx_1a_va + 6 and pc_1a_off == ar.rx_1a_beq_tgt,
          "AR 0x1A 1-byte 盲闪封堵: AR=ON 跳过(0x%08X), AR=OFF 保持原版(0x%08X)" % (pc_1a_on, pc_1a_off))

    # 4) 端到端 12B SPECK-64/128 RX FIFO 验签 + 滑动窗 + 重放拦截 + KeeLoq 双帧重同步 + 多机位槽隔离
    u_rx = mk_ar_uc()
    seed_ar_state(u_rx, key_on=1, ar_flag=1, applied=1, ch_idx=4, rf_id=37)  # human CH=5, ID=37
    rx_dst = 0x200000DD if is_lux else 0x20039500  # 故意测试非 4 字节对齐目标缓冲！

    def feed_rx_fifo(raw_bytes: bytes) -> tuple[bytes, int, int, int]:
        u_rx.mem_write(rx_dst, b"\xEE\xEE\xEE\xEE")
        idx = [0]

        def hk(_uc, addr, _sz, _u):
            if addr == ar.rx_resume_va:
                _uc.emu_stop()
            elif addr == ar.rx_spi_rx:
                b = raw_bytes[idx[0]] if idx[0] < len(raw_bytes) else 0
                idx[0] += 1
                _uc.reg_write(UC_ARM_REG_R0, b)

        h = u_rx.hook_add(UC_HOOK_CODE, hk)
        u_rx.reg_write(UC_ARM_REG_SP, UC_STACK)
        u_rx.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        if is_lux:
            u_rx.reg_write(UC_ARM_REG_R4, 0)
            u_rx.reg_write(UC_ARM_REG_R6, rx_dst)
            u_rx.reg_write(UC_ARM_REG_R10, 0x8000)
            u_rx.reg_write(UC_ARM_REG_R11, 0x40020818)
        else:
            u_rx.reg_write(UC_ARM_REG_R7, 0x40020800)
            u_rx.reg_write(UC_ARM_REG_R8, rx_dst)
        u_rx.emu_start(ar.rx_hook_va | 1, 0, 0, 25000)
        u_rx.hook_del(h)
        out4 = bytes(u_rx.mem_read(rx_dst, 4))
        atk = u_rx.mem_read(ext_sram + AR_OFF_ATK, 1)[0]
        last0 = struct.unpack_from("<I", u_rx.mem_read(ext_sram + AR_OFF_LAST_CTR, 4), 0)[0]
        return out4, atk, last0, idx[0]

    # 4a) 合法引闪帧 (0xD5) + 合法 2.4G 1.1/1 功率帧 (0xA9 0xFE)
    f_fire = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 100, tx_id=0, channel=5, rf_id=37)
    o1, a1, l1, n1 = feed_rx_fifo(f_fire)
    f_od11 = antireplay.pack_secure_frame(key, b"\xA9\x0A\xBC\xFE", 101, tx_id=0, channel=5, rf_id=37)
    o2, a2, l2, n2 = feed_rx_fifo(f_od11)
    # 4b) 重放攻击 (ctr=101 再次重放 -> 必须拦截并拉红 ATK=1)
    o_rep, a_rep, l_rep, _ = feed_rx_fifo(f_od11)
    # 4c) 1-bit 篡改 MAC -> 必须拦截并保持 ATK=1
    f_bad = bytearray(antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 102, tx_id=0, channel=5, rf_id=37))
    f_bad[11] ^= 0x01
    o_mac, a_mac, l_mac, _ = feed_rx_fifo(bytes(f_bad))
    # 4d) +2000 丢包滑动窗口 (ctr=2101 <= 101+4096 -> 接受且自动消警 ATK=0)
    f_win = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 2101, tx_id=0, channel=5, rf_id=37)
    o_win, a_win, l_win, _ = feed_rx_fifo(f_win)
    # 4e) 超窗 KeeLoq 双帧自动重同步 (ctr=8000 挂起不闪也不误报 ATK -> ctr=8001 立刻同步并闪光)
    f_rs1 = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 8000, tx_id=0, channel=5, rf_id=37)
    o_rs1, a_rs1, l_rs1, _ = feed_rx_fifo(f_rs1)
    cand0 = struct.unpack_from("<I", u_rx.mem_read(ext_sram + AR_OFF_CAND_CTR, 4), 0)[0]
    f_rs2 = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 8001, tx_id=0, channel=5, rf_id=37)
    o_rs2, a_rs2, l_rs2, _ = feed_rx_fifo(f_rs2)
    # 4f) 多机位槽隔离 (tx_id=2, ctr=50 < last0=8001 -> 独立槽位照常通过!)
    f_s2 = antireplay.pack_secure_frame(key, b"\xA9\x0B\xBC\x64", 50, tx_id=2, channel=5, rf_id=37)
    o_s2, a_s2, l_s2, _ = feed_rx_fifo(f_s2)
    last2 = struct.unpack_from("<I", u_rx.mem_read(ext_sram + AR_OFF_LAST_CTR + 8, 4), 0)[0]
    # 4g) AR=OFF 回退原版 4B 读取
    u_rx.mem_write(ext_sram + AR_OFF_FLAG, b"\x00")
    o_leg, _, _, n_leg = feed_rx_fifo(b"\xD5\x09\x11\x22")

    check(o1 == b"\xD5\x09\x00\x00" and a1 == 0 and l1 == 100 and n1 == 12
          and o2 == b"\xA9\x0A\xBC\xFE" and a2 == 0 and l2 == 101 and n2 == 12
          and o_rep[0] == 0 and a_rep == 1 and l_rep == 101
          and o_mac[0] == 0 and a_mac == 1 and l_mac == 101
          and o_win == b"\xD5\x09\x00\x00" and a_win == 0 and l_win == 2101
          and o_rs1[0] == 0 and a_rs1 == 0 and cand0 == 8000 and l_rs1 == 2101
          and o_rs2 == b"\xD5\x09\x00\x00" and a_rs2 == 0 and l_rs2 == 8001
          and o_s2 == b"\xA9\x0B\xBC\x64" and a_s2 == 0 and last2 == 50 and l_s2 == 8001
          and o_leg == b"\xD5\x09\x11\x22" and n_leg == 4,
          "AR SPECK-64/128 RX 全闭环(对标 antireplay.py): 验签(0xD5/0xFE) + 重放拦截(ATK=1) + "
          "篡改拦截 + 滑动窗(+2000) + KeeLoq双帧重同步(8000/8001) + 4槽隔离 + AR=OFF原版4B")

    # 5) Master TX 12B SPECK 打包 + 1000us 空口延时验证（仅 11 台带 Master TX 的机顶灯）
    if ar.tx_hook_va != 0:
        u_tx = mk_ar_uc()
        seed_ar_state(u_tx, key_on=1, ar_flag=1, applied=1, ch_idx=4, rf_id=37)
        u_tx.mem_write(ar.tx_buf_ram, b"\xA9\x0A\xBC\xFE")
        u_tx.emu_start(ar.tx_hook_va | 1, ar.tx_hook_va + 4, 0, 20000)
        r5_1, r6_1 = u_tx.reg_read(UC_ARM_REG_R5), u_tx.reg_read(UC_ARM_REG_R6)
        fr1 = bytes(u_tx.mem_read(ext_sram + AR_OFF_TX_BUF, 12))
        dec1 = antireplay.unpack_secure_frame(key, fr1, channel=5, rf_id=37)

        # 第 2 次发射 -> 计数器单调递增 +1
        u_tx.mem_write(ar.tx_buf_ram, b"\xD5\x09\x00\x00")
        u_tx.reg_write(UC_ARM_REG_SP, UC_STACK)
        u_tx.emu_start(ar.tx_hook_va | 1, ar.tx_hook_va + 4, 0, 20000)
        fr2 = bytes(u_tx.mem_read(ext_sram + AR_OFF_TX_BUF, 12))
        dec2 = antireplay.unpack_secure_frame(key, fr2, channel=5, rf_id=37)

        # 延时验证: AR=ON -> 1000us (0x3E8); AR=OFF -> 原版 600us (0x258)
        u_tx.reg_write(UC_ARM_REG_SP, UC_STACK)
        u_tx.emu_start(ar.tx_delay_va | 1, ar.tx_delay_va + 4, 0, 2000)
        dly_on = u_tx.reg_read(UC_ARM_REG_R0)
        u_tx.mem_write(ext_sram + AR_OFF_FLAG, b"\x00")
        u_tx.reg_write(UC_ARM_REG_SP, UC_STACK)
        u_tx.emu_start(ar.tx_delay_va | 1, ar.tx_delay_va + 4, 0, 2000)
        dly_off = u_tx.reg_read(UC_ARM_REG_R0)
        u_tx.reg_write(UC_ARM_REG_SP, UC_STACK)
        u_tx.emu_start(ar.tx_hook_va | 1, ar.tx_hook_va + 4, 0, 2000)
        r5_off, r6_off = u_tx.reg_read(UC_ARM_REG_R5), u_tx.reg_read(UC_ARM_REG_R6)

        check(r5_1 == ext_sram + AR_OFF_TX_BUF and r6_1 == 12
              and dec1["ok"] and dec1["payload4"] == b"\xA9\x0A\xBC\xFE" and dec1["ctr"] == 0x41
              and dec2["ok"] and dec2["payload4"] == b"\xD5\x09\x00\x00" and dec2["ctr"] == 0x42
              and dec1["tx_id"] == dec2["tx_id"] == tx_id
              and dly_on == 0x3E8 and dly_off == 0x258
              and r5_off == ar.tx_buf_ram and r6_off == 4,
              "AR Master TX 打包(对标 antireplay.unpack_secure_frame): ctr=0x%X->0x%X, dly=%dus/%dus, AR=OFF回退4B"
              % (dec1.get("ctr", 0), dec2.get("ctr", 0), dly_on, dly_off))


def _rc9_slider_cases(exhaustive: bool) -> list[tuple[int, int, int, int, int, int]]:
    # (步进, 下限配置, 起始功率码, 前后滑块值, 预期功率码)。0xBF 各模式均允许 1/1024。
    grid = [p for p in range(101) if p % 10 in (0, 3, 7)]
    if exhaustive:
        # 只在独立回归中遍历所有合法起点、所有终点和四种最低功率。
        return [
            (step, 0x80 | (idx * 0x15), p, len(scale) - 1 - i, len(scale) - 1 - j, min(q, floor))
            for step, scale in enumerate((range(101), grid))
            for idx, floor in enumerate((70, 80, 90, 100))
            for i, p in enumerate(scale) if p <= floor
            for j, q in enumerate(scale)
        ]
    cases = [(1, 0xBF, grid[i], 30 - i, 30 - j, grid[j])
             for i in range(31) for j in (i - 1, i + 1) if 0 <= j <= 30]
    cases.extend([
        (1, 0xBF, 0, 30, 2, 93),     # 快速跨档，仍走 10n+3
        (1, 0x95, 80, 6, 5, 80),     # 1/256 下限，不能写入 83
        (0, 0xBF, 0, 100, 99, 1),    # 0.1 EV 原路径
        (0, 0xBF, 100, 0, 1, 99),
    ])
    return cases


def _verify_rc9_sliders(spec: FamilySpec, payload: bytes, check, *, exhaustive: bool = False) -> None:
    """从 LV_EVENT_VALUE_CHANGED 到回调返回，执行实际的取值、限幅、写回和进度条函数。"""
    from unicorn import UcError
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

    ext = spec.ext_sl
    assert ext is not None
    sl = _RC9_SLIDERS[spec.device_id]
    # 五个卡口的 Gr 回调字面量池布局相同，三种界面共用触摸状态。
    touch, _, rows, _, gr_prev = struct.unpack_from("<5I", payload, _off(sl.gr + 0x418))
    if not all(UC_RAM <= addr <= UC_RAM + UC_RAM_SIZE - 0x100 for addr in (touch, rows, gr_prev)):
        check(False, "V100 RC9 滑动回调的触摸状态或行指针超出 SRAM")
        return
    event, slider, bar = 0x20030000, 0x20031000, 0x20032000
    cases = _rc9_slider_cases(exhaustive)
    for name, cb, role, group, bar_ptr, prev in (
        ("Gr", sl.gr, 3, 3, rows + 3 * 28 + 0x7C, gr_prev + 3),
        ("RX", sl.rx, 4, 2, ext.grp_ui_struct_ram + 0x18, touch + 0x17),
        ("机顶", sl.body, 0, 0, ext.tu_lit_r4 + 0x18, touch + 0x15),
    ):
        uc = _uc_create(spec, payload, extra_stubs=[sl.anim_del, sl.invalidate, ext.lv_bg_color])
        uc.mem_write(spec.rf_cfg_base, bytes([role]))
        uc.mem_write(ext.mode_byte_ram, b"\x01" * 6)  # M 及各原生行的 M 模式
        uc.mem_write(ext.cur_grp_ram, bytes([group]))
        uc.mem_write(event, struct.pack("<IIB", slider, slider, 0x1C))
        uc.mem_write(slider + 0x48, b"\xff" * 4)  # 无滑动动画
        uc.mem_write(bar + 0x28, struct.pack("<II", 0, 101))
        uc.mem_write(bar_ptr - 4, struct.pack("<II", slider, bar))
        title = "V100 RC9 %s M 滑动回调" % name
        for step, limit, power, old, new, expected in cases:
            powers = bytearray([20, 30, 40, 50, 60, 70])
            powers[group] = power
            uc.mem_write(ext.m_arr_ram, bytes(powers))
            uc.mem_write(0x2000005A, bytes([step]))
            uc.mem_write(sl.limit_ram, bytes([limit]))
            uc.mem_write(prev, bytes([old]))
            uc.mem_write(slider + 0x24, struct.pack("<I", new))
            uc.mem_write(bar + 0x24, bytes(4))
            uc.reg_write(UC_ARM_REG_R0, event)
            uc.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            try:
                uc.emu_start(cb | 1, UC_SENTINEL, 0, 1200)
            except UcError as exc:
                check(False, "%s %d→%d @ 0x%08X: %s" % (title, old, new, uc.reg_read(UC_ARM_REG_PC), exc))
                break
            powers[group] = expected
            actual = uc.mem_read(ext.m_arr_ram, len(powers))
            level = struct.unpack("<I", uc.mem_read(bar + 0x24, 4))[0]
            if (uc.reg_read(UC_ARM_REG_PC) != UC_SENTINEL or uc.reg_read(UC_ARM_REG_SP) != UC_STACK
                    or actual != powers or level != 101 - expected or uc.mem_read(prev, 1)[0] != new):
                check(False, "%s %d→%d: 功率 %d (期望 %d), 进度条 %d, PC=0x%08X"
                      % (title, old, new, actual[group], expected, level, uc.reg_read(UC_ARM_REG_PC)))
                break
        else:
            check(True, "%s: 0.3 EV 全档双向、跨档、下限与 0.1 EV，%d 次返回正常" % (title, len(cases)))


def _verify_speedlight_ext(
    spec: FamilySpec,
    payload: bytes,
    key: int,
    opts: dict,
    labels: dict[str, int],
    check,
) -> None:
    """对 11 台机顶灯（V100×5 / V480×5 / V1mid N）所有启用增强选项执行 Unicorn 真机指令级验证。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_R8, UC_ARM_REG_SP, UC_ARM_REG_LR,
    )

    ext = spec.ext_sl
    assert ext is not None
    u1024 = bool(opts.get("unlock_1024", False))
    od11 = bool(opts.get("overdrive_11", False))
    ui = bool(opts.get("ui_redesign", False))
    touch = bool(opts.get("touch_ui", False))
    led_fl = bool(opts.get("led_flash_mode", False))
    ar_on = bool(opts.get("anti_replay", False)) and (ext.ar is not None)

    # 1) 冷启动 SRAM 随机脏值自动清零守卫（且当 PERSIST_MAGIC=0x5A 时完整保留 KEY/OPT 持久化状态）
    uc = _uc_create(spec, payload)
    uc.mem_write(ext.ext_sram, bytes([0xFF, 0xFF, 0xFF, 0x33, 0xDE, 0xAD, 0xBE, 0xEF]))
    uc.mem_write(ext.ext_sram + 0x10, bytes([1, 1, 0xCC, PERSIST_MAGIC]))
    uc.emu_start(labels["ext_ensure_init"] | 1, UC_SENTINEL, 0, 2000)
    raw_init = bytes(uc.mem_read(ext.ext_sram, 8))
    raw_pers = bytes(uc.mem_read(ext.ext_sram + 0x10, 4))
    check(raw_init == bytes([0, 0, 0, EXT_INIT_MAGIC, 0, 0, 0, 0])
          and raw_pers == bytes([1, 1, 0, PERSIST_MAGIC]),
          "冷启动 ext_sram 清零运行区 + MAGIC=0xA5，保留已解包 KEY/OPT (got=%s/%s)"
          % (raw_init.hex(), raw_pers.hex()))

    if ext.thiery_unpack_va:
        _verify_rc9_sliders(spec, payload, check)

    # 2) unlock_1024 & overdrive_11: step_pwr + step_multi + m_lookup + multi_lookup + vcomp + HSS clamp
    if u1024 or od11:
        def run_step_pwr(direction: int, cur: int, step_mode: int, od_in: int = 0, mode_b: int = 1) -> tuple[int, int]:
            u = _uc_create(spec, payload)
            u.mem_write(ext.ext_sram, bytes([od_in, 0, 0, EXT_INIT_MAGIC]))
            u.mem_write(ext.mode_byte_ram, bytes([mode_b]))
            u.reg_write(UC_ARM_REG_R0, direction)
            u.reg_write(UC_ARM_REG_R1, cur)
            u.reg_write(UC_ARM_REG_R2, step_mode)
            u.emu_start(ext.step_pwr_va | 1, UC_SENTINEL, 0, 3000)
            return u.reg_read(UC_ARM_REG_R0), u.mem_read(ext.ext_sram, 1)[0]

        def run_m_lookup(pwr: int, od_in: int = 0) -> int:
            u = _uc_create(spec, payload)
            u.mem_write(ext.ext_sram, bytes([od_in, 0, 0, EXT_INIT_MAGIC]))
            u.mem_write(ext.cur_grp_ram, b"\x00")
            u.mem_write(ext.m_arr_ram, bytes([pwr & 0xFF]))
            u.emu_start(ext.m_lookup_va | 1, UC_SENTINEL, 0, 3000)
            return u.reg_read(UC_ARM_REG_R0)

        if u1024:
            # 0.1 / 0.3 / 1.0 EV 下探至 1/1024 (0x64)
            s_dn01, _ = run_step_pwr(1, 0x50, 1)
            s_dn01_end, _ = run_step_pwr(1, 0x64, 1)
            s_dn03_seq = []
            cur_v = 0x50
            for _ in range(7):
                cur_v, _ = run_step_pwr(1, cur_v, 3)
                s_dn03_seq.append(cur_v)
            s_dn10_a, _ = run_step_pwr(1, 0x50, 10)
            s_dn10_b, _ = run_step_pwr(1, 0x5A, 10)
            check(s_dn01 == 0x51 and s_dn01_end == 0x64 and s_dn03_seq == [83, 87, 90, 93, 97, 100, 100]
                  and s_dn10_a == 0x5A and s_dn10_b == 0x64,
                  "step_pwr 1/1024 步进精确: 0.1=%#x..%#x, 0.3=%r, 1.0=%#x->%#x"
                  % (s_dn01, s_dn01_end, s_dn03_seq, s_dn10_a, s_dn10_b))

            # step_multi 1/256 -> 1/512 -> 1/1024 -> 1/512
            def run_step_multi(direction: int, cur: int) -> int:
                u = _uc_create(spec, payload)
                u.reg_write(UC_ARM_REG_R0, direction)
                u.reg_write(UC_ARM_REG_R1, cur)
                u.emu_start(ext.step_multi_va | 1, UC_SENTINEL, 0, 2000)
                return u.reg_read(UC_ARM_REG_R0)

            check(run_step_multi(1, 0x50) == 0x5A and run_step_multi(1, 0x5A) == 0x64
                  and run_step_multi(1, 0x64) == 0x64 and run_step_multi(0, 0x64) == 0x5A
                  and run_step_multi(0, 0x5A) == 0x50,
                  "step_multi 1/256 ↔ 1/512 ↔ 1/1024 双向精确")

            # m_lookup & multi_lookup 单调安全脉宽（含 0xFF 越界下限保护）
            p1_1 = run_m_lookup(0x00, 0)
            p1_256 = run_m_lookup(0x50, 0)
            p1_512 = run_m_lookup(0x5A, 0)
            p1_1024 = run_m_lookup(0x64, 0)
            p_oob = run_m_lookup(0xFF, 0)
            check(p1_1 == 4500 and p1_256 > p1_512 > p1_1024 == ext.min_floor >= 20 and p_oob == ext.min_floor,
                  "m_lookup 单调安全脉宽: 1/1=%dµs > 1/256=%dµs > 1/512=%dµs > 1/1024=%dµs (OOB钳位=%dµs)"
                  % (p1_1, p1_256, p1_512, p1_1024, p_oob))

            u_mul = _uc_create(spec, payload)
            u_mul.mem_write(ext.cur_grp_ram, b"\x00")
            u_mul.mem_write(ext.multi_arr_ram, bytes([0x64]))
            u_mul.emu_start(ext.multi_lookup_va | 1, UC_SENTINEL, 0, 2000)
            mul_1024 = u_mul.reg_read(UC_ARM_REG_R0)
            check(mul_1024 == ext.min_floor, "multi_lookup(1/1024) = %dµs（原版安全下限）" % mul_1024)

            # HSS 81 档表安全钳位验证（pwr=0x64 -> 索引 0 无下溢）
            u_h = _uc_create(spec, payload)
            h0 = next(addr for addr in ext.hss_clamps if addr not in hss_cm4.sites(spec.device_id))
            u_h.reg_write(UC_ARM_REG_R0, 0x64)
            u_h.emu_start(h0 | 1, h0 + 4, 0, 100)
            check(u_h.reg_read(UC_ARM_REG_R0) == 0,
                  "非输出路径 81档表安全钳位: pwr=0x64 -> idx=0（防无符号下溢）")

        if od11:
            # 严格三态状态机：1/2+0.9 (1,0) ↔ 1/1 (0,0) ↔ 1.1/1 (0,1) 绝不跳过 1/1！
            p_to_11, od_a = run_step_pwr(0, 1, 1, od_in=0, mode_b=1)      # 1/2+0.9 + UP -> 1/1 (0, 0)
            p_to_od, od_b = run_step_pwr(0, 0, 1, od_in=0, mode_b=1)      # 1/1 + UP -> 1.1/1 (0, 1)
            p_stay, od_c = run_step_pwr(0, 0, 1, od_in=1, mode_b=1)       # 1.1/1 + UP -> 1.1/1 (0, 1)
            p_bk_11, od_d = run_step_pwr(1, 0, 1, od_in=1, mode_b=1)      # 1.1/1 + DN -> 1/1 (0, 0)
            p_bk_11_03, od_d3 = run_step_pwr(1, 0, 3, od_in=1, mode_b=1)  # 1.1/1 + DN(0.3EV) -> 1/1 (0, 0)
            p_bk_29, od_e = run_step_pwr(1, 0, 1, od_in=0, mode_b=1)      # 1/1 + DN -> 1/2+0.9 (1, 0)
            check((p_to_11, od_a) == (0, 0) and (p_to_od, od_b) == (0, 1)
                  and (p_stay, od_c) == (0, 1) and (p_bk_11, od_d) == (0, 0)
                  and (p_bk_11_03, od_d3) == (0, 0) and (p_bk_29, od_e) == (1, 0),
                  "OD11 状态机不跳档: 1/2+0.9->(0,0)->(0,1)->(0,0)->(1,0) 全通过")

            # m_lookup 1/1 vs 1.1/1 脉宽
            p_std = run_m_lookup(0x00, od_in=0)
            p_od = run_m_lookup(0x00, od_in=1)
            check(p_std == 4500 and p_od == OD11_PULSE_SL,
                  "OD11 m_lookup: 1/1(OD=0)=%dµs原版, 1.1/1(OD=1)=%dµs满放" % (p_std, p_od))

            # m_fire convergence hook + shared_vcomp
            def run_mfire_hook(od_in: int, pulse_in: int, mode_b: int = 1) -> int:
                u = _uc_create(spec, payload)
                u.mem_write(ext.ext_sram, bytes([od_in, 0, 0, EXT_INIT_MAGIC]))
                u.mem_write(ext.mode_byte_ram, bytes([mode_b]))
                dst_ram = 0x20039000
                u.reg_write(UC_ARM_REG_R3, dst_ram)
                reg_p = UC_ARM_REG_R0 if ext.mfire_pulse_reg == 0 else UC_ARM_REG_R1
                u.reg_write(reg_p, pulse_in)
                u.emu_start(ext.mfire_hook_va | 1, ext.mfire_hook_va + 6, 0, 200)
                return struct.unpack_from("<H", u.mem_read(dst_ram, 2), 0)[0]

            check(run_mfire_hook(0, 4500) == 4500 and run_mfire_hook(1, 4500) == OD11_PULSE_SL
                  and run_mfire_hook(1, 2700) == 2700 and run_mfire_hook(1, 4500, mode_b=2) == 4500,
                  "m_fire OD11 钩子精确: OD=0->4500µs, OD=1(M 1/1)->7200µs, 非1/1/Multi不变")

            def run_vcomp_site(vc_va: int, od_in: int, pulse_in: int, out_reg: int) -> int:
                u = _uc_create(spec, payload)
                u.mem_write(ext.ext_sram, bytes([od_in, 0, 0, EXT_INIT_MAGIC]))
                u.reg_write(UC_ARM_REG_R0, pulse_in)
                u.emu_start(vc_va | 1, vc_va + 14, 0, 200)
                return u.reg_read(UC_ARM_REG_R0 if out_reg == 0 else UC_ARM_REG_R1)

            check(run_vcomp_site(ext.vcomp_va, 0, 6800, ext.vcomp_reg2) == 5500
                  and run_vcomp_site(ext.vcomp_va, 1, 6800, ext.vcomp_reg2) == 6800
                  and run_vcomp_site(ext.vcomp_va, 1, 9000, ext.vcomp_reg2) == OD11_VCOMP_CAP
                  and run_vcomp_site(ext.svcomp_va, 0, 6800, ext.svcomp_reg2) == 5500
                  and run_vcomp_site(ext.svcomp_va, 1, 6800, ext.svcomp_reg2) == 6800
                  and run_vcomp_site(ext.svcomp_va, 1, 9000, ext.svcomp_reg2) == OD11_VCOMP_CAP,
                  "vcomp & shared_vcomp 双处上限精确: OD=0 钳位 5500µs, OD=1 放宽至 7200µs")

    # 3) M_render & Multi_render 渲染验证 + 字库零豆腐块校验
    if u1024 or od11:
        def run_mrender_calc(pwr: int) -> tuple[int, int]:
            u = _uc_create(spec, payload)
            u.reg_write(UC_ARM_REG_R0, pwr)
            u.emu_start(ext.m_render_rsb5a_va | 1, ext.m_render_post_tbb_va, 0, 300)
            denom = struct.unpack_from("<H", u.mem_read(ext.m_render_disp_ram + ext.m_render_denom_off, 2), 0)[0]
            rem = u.mem_read(ext.m_render_disp_ram + ext.m_render_rem_off, 1)[0]
            return denom, rem

        if u1024:
            from unicorn.arm_const import UC_ARM_REG_R10

            def run_mrender_font(pwr: int, is_small: int = 0, dec_mode: int = 0) -> tuple[int, int, int]:
                u = _uc_create(spec, payload, extra_stubs=[ext.lv_is_valid, ext.lv_text_font])
                u.mem_write(0x20031500, bytes([is_small]))
                u.mem_write(ext.dec_mode_ram, bytes([dec_mode]))
                rec = {"font": 0}

                def hk(_uc, addr, _sz, _u):
                    if addr == ext.lv_is_valid:
                        _uc.reg_write(UC_ARM_REG_R0, 1)
                    elif addr == ext.lv_text_font:
                        rec["font"] = _uc.reg_read(UC_ARM_REG_R1)

                u.hook_add(UC_HOOK_CODE, hk)
                u.reg_write(UC_ARM_REG_R0, pwr)
                u.reg_write(UC_ARM_REG_R4, 0x20031000)
                u.reg_write(UC_ARM_REG_R10, 0x20031500)
                u.emu_start(ext.m_render_rsb5a_va | 1, ext.m_render_post_tbb_va, 0, 1000)
                denom = struct.unpack_from("<H", u.mem_read(ext.m_render_disp_ram + ext.m_render_denom_off, 2), 0)[0]
                rem = u.mem_read(ext.m_render_disp_ram + ext.m_render_rem_off, 1)[0]
                return denom, rem, rec["font"]

            r1 = run_mrender_calc(0x00)
            r256 = run_mrender_calc(0x50)
            r512 = run_mrender_calc(0x5A)
            r512_3 = run_mrender_calc(0x57)
            r1024 = run_mrender_calc(0x64)
            r1024_5 = run_mrender_calc(0x5F)
            check(r1 == (1, 0) and r256 == (256, 0) and r512 == (512, 0)
                  and r512_3 == (512, 3) and r1024 == (1024, 0) and r1024_5 == (1024, 5),
                  "M_render 分母/余数: 1/1=%r 1/256=%r 1/512=%r 1/512+0.3=%r 1/1024=%r 1/1024+0.5=%r"
                  % (r1, r256, r512, r512_3, r1024, r1024_5))

            _, _, f_big1024 = run_mrender_font(0x64, is_small=0, dec_mode=0)
            _, _, f_sm1024 = run_mrender_font(0x64, is_small=1, dec_mode=0)
            _, _, f_big512 = run_mrender_font(0x5A, is_small=0, dec_mode=0)
            w_big1024 = _uc_measure_text_width(spec, payload, ext.denom_big1024_font, "1024")
            w_sm1024 = _uc_measure_text_width(spec, payload, ext.denom_1024_font, "1024")
            w_g256 = _uc_measure_text_width(spec, payload, ext.denom_font, "256")
            rest_ok = (f_big512 == ext.denom_font) if ext.is_v100 else (f_big512 == 0)
            max_big = 144 if ext.is_v100 else 112
            max_sm = 120 if ext.is_v100 else 88
            check(f_big1024 == ext.denom_big1024_font and f_sm1024 == ext.denom_1024_font and rest_ok
                  and 0 < w_big1024 <= max_big and 0 < w_sm1024 <= max_sm,
                  "1/1024 动态缩字防溢出: 主/从灯w=%dpx(原256=%dpx), 卡片w=%dpx (零裁剪)"
                  % (w_big1024, w_g256, w_sm1024))

            u_mr = _uc_create(spec, payload, extra_stubs=[ext.lv_is_valid, ext.lv_text_font])
            u_mr.mem_write(ext.dec_mode_ram, b"\x00")
            mr_f = [0]

            def hk_mr(_uc, addr, _sz, _u):
                if addr == ext.lv_is_valid:
                    _uc.reg_write(UC_ARM_REG_R0, 1)
                elif addr == ext.lv_text_font:
                    mr_f[0] = _uc.reg_read(UC_ARM_REG_R1)

            u_mr.hook_add(UC_HOOK_CODE, hk_mr)
            u_mr.reg_write(UC_ARM_REG_R0, 0x64)
            u_mr.reg_write(UC_ARM_REG_R4, 0x20031000)
            u_mr.emu_start(ext.multi_render_rsb5a_va | 1, ext.multi_render_post_tbb_va, 0, 1000)
            mu_den = struct.unpack_from("<H", u_mr.mem_read(ext.multi_render_disp_ram + ext.multi_render_denom_off, 2), 0)[0]
            check(mu_den == 1024 and mr_f[0] == ext.denom_big1024_font,
                  "Multi_render(0x64) 分母=%d 且切换紧凑字库 (w=%dpx)" % (mu_den, w_big1024))

            # 0.3 EV 触屏滑块实跑回归验证（防拖动回弹至 1/1，且进度条范围对齐 1..101）
            s03_patches = _find_speedlight_03ev_slider_patches(payload, ext)
            cb1_rsb18 = [va for va, _o, _n, d in s03_patches if "slider03_rsb18" in d][0]
            cb1_bar51 = [va for va, _o, _n, d in s03_patches if "slider03_bar_rsb51" in d][0]
            cb1_entry = cb1_rsb18 - 0x158
            cb1_end = cb1_bar51 + 6
            # 解析 cb1 入口 PC-relative 字面量得到 m_arr 与 step_mode 地址
            h_m = struct.unpack_from("<H", payload, _off(cb1_entry))[0]
            h_s = struct.unpack_from("<H", payload, _off(cb1_entry + 0x0C))[0]
            m_arr_va = struct.unpack_from("<I", payload, _off(((cb1_entry + 4) & ~3) + ((h_m & 0xFF) << 2)))[0]
            step_m_va = struct.unpack_from("<I", payload, _off(((cb1_entry + 0x0C + 4) & ~3) + ((h_s & 0xFF) << 2)))[0]

            def run_slider03_drag(start_pwr: int, prev_sl: int, new_sl: int) -> tuple[int, int]:
                us = _uc_create(spec, payload)
                us.mem_write(m_arr_va, bytes([start_pwr]))
                us.mem_write(step_m_va, b"\x01")          # 0.3 EV 默认步进
                us.mem_write(0x20032000, bytes([prev_sl]))
                us.mem_write(0x20032100 + 0x17, bytes([prev_sl]))
                us.reg_write(UC_ARM_REG_R0, 0)
                us.reg_write(UC_ARM_REG_R2, new_sl)
                us.reg_write(UC_ARM_REG_R5, 0x20032000)
                us.reg_write(UC_ARM_REG_R7, 0x20032100)
                us.emu_start(cb1_entry | 1, cb1_end, 0, 500)
                return us.mem_read(m_arr_va, 1)[0], us.reg_read(UC_ARM_REG_R4)

            p_dn, b_dn = run_slider03_drag(0x00, 0x1E, 0x1D)   # 1/1 下拉 1 档 -> 1/2+0.7 (0x03), bar=98
            p_mid, b_mid = run_slider03_drag(0x1E, 0x15, 0x16) # 1/8 上拉 1 档 -> 1/8+0.3 (0x1B), bar=74
            p_hi, b_hi = run_slider03_drag(0x14, 0x18, 0x19)   # 1/4 上拉 1 档 -> 1/4+0.3 (0x11), bar=84 (原 bug 会回弹至 0x00!)
            p_lo, b_lo = run_slider03_drag(0x64, 0x00, 0x01)   # 1/1024 上拉 1 档 -> 1/1024+0.3 (0x61), bar=4
            check(
                (p_dn, b_dn) == (0x03, 0x62)
                and (p_mid, b_mid) == (0x1B, 0x4A)
                and (p_hi, b_hi) == (0x11, 0x54)
                and (p_lo, b_lo) == (0x61, 0x04),
                "0.3EV 触屏滑块回归(防回弹1/1): 1/1-0.3=(%#x,%d) 1/8+0.3=(%#x,%d) 1/4+0.3=(%#x,%d) 1/1024+0.3=(%#x,%d)"
                % (p_dn, b_dn, p_mid, b_mid, p_hi, b_hi, p_lo, b_lo),
            )

        if od11:
            from unicorn.arm_const import UC_ARM_REG_R10

            def run_num1_hook(od_in: int, denom: int, rem: int, is_small: int = 0) -> tuple[int, str]:
                u = _uc_create(spec, payload, extra_stubs=[ext.lv_text_font, ext.lv_set_text])
                u.mem_write(ext.ext_sram, bytes([od_in, 0, 0, EXT_INIT_MAGIC]))
                u.mem_write(ext.m_render_disp_ram + ext.m_render_denom_off, struct.pack("<H", denom))
                u.mem_write(ext.m_render_disp_ram + ext.m_render_rem_off, bytes([rem]))
                u.mem_write(0x20031500, bytes([is_small]))
                rec = {"font": 0, "text": ""}

                def hk(_uc, addr, _sz, _u):
                    if addr == ext.lv_text_font:
                        rec["font"] = _uc.reg_read(UC_ARM_REG_R1)
                    elif addr == ext.lv_set_text:
                        rec["text"] = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))

                u.hook_add(UC_HOOK_CODE, hk)
                u.reg_write(UC_ARM_REG_R7, 0x20031000)
                u.reg_write(UC_ARM_REG_R8, ext.m_render_disp_ram)
                u.reg_write(UC_ARM_REG_R10, 0x20031500)
                u.emu_start(ext.m_render_set1_va | 1, ext.m_render_set1_va + 8, 0, 300)
                return rec["font"], rec["text"]

            f_std, t_std = run_num1_hook(0, 1, 0, 0)
            f_od, t_od = run_num1_hook(1, 1, 0, 0)
            f_low, t_low = run_num1_hook(1, 2, 9, 0)
            f_sm_od, t_sm_od = run_num1_hook(1, 1, 0, 1)
            f_sm_std, t_sm_std = run_num1_hook(0, 1, 0, 1)
            check(f_std == ext.num1_font and t_std == "1"
                  and f_od == ext.main_frac_font and t_od == "1.1"
                  and f_low == ext.num1_font and t_low == "1"
                  and f_sm_od == ext.ui_font and t_sm_od == "1.1"
                  and f_sm_std == ext.ui_font and t_sm_std == "1",
                  "M_render 分子渲染(含主屏+小卡片): big(1/1,1.1/1) & small(ui_font,'1.1'/'1') 全通过")

            # Decimal 10 vs 11.0
            def run_dec10_hook(od_in: int) -> str:
                u = _uc_create(spec, payload, extra_stubs=[ext.lv_set_text, ext.lv_set_text_fmt])
                u.mem_write(ext.ext_sram, bytes([od_in, 0, 0, EXT_INIT_MAGIC]))
                rec = {"text": ""}

                def hk(_uc, addr, _sz, _u):
                    if addr == ext.lv_set_text:
                        rec["text"] = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                    elif addr == ext.lv_set_text_fmt:
                        fmt = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                        rec["text"] = fmt % _uc.reg_read(UC_ARM_REG_R2)

                u.hook_add(UC_HOOK_CODE, hk)
                u.reg_write(UC_ARM_REG_R4, 0x20031000)
                u.reg_write(UC_ARM_REG_R2, 10)
                u.emu_start(ext.m_render_dec10_va | 1, ext.m_render_dec10_va + 8, 0, 300)
                return rec["text"]

            check(run_dec10_hook(0) == "10" and run_dec10_hook(1) == "11.0",
                  "M_render 小数模式: OD=0->'10', OD=1->'11.0'")

    # 4) 零豆腐块字库真机校验（全常开：menu_font + ui_font + main_frac + denom）
    miss_menu = _uc_check_font_glyphs(spec, payload, ext.menu_font, "KEY NoOptical关闭光控OFFON0123456789ABCDEFV9.1.2")
    miss_ui = _uc_check_font_glyphs(spec, payload, ext.ui_font, "KEYSTTLMPRFL0123456789.")
    miss_mf = _uc_check_font_glyphs(spec, payload, ext.main_frac_font, "0123456789./")
    miss_dn = _uc_check_font_glyphs(spec, payload, ext.denom_font, "0123456789.")
    check(not miss_menu and not miss_ui and not miss_mf and not miss_dn,
          "LVGL 字库零豆腐块校验: menu=%r ui=%r main_frac=%r denom=%r (全空)"
          % (miss_menu, miss_ui, miss_mf, miss_dn))
    rad_bytes = payload[_off(ext.lv_radius):_off(ext.lv_radius) + 6]
    bw_bytes = payload[_off(ext.lv_border_w_va):_off(ext.lv_border_w_va) + 6]
    check(rad_bytes == bytes.fromhex("13460a460b21") and bw_bytes == bytes.fromhex("13460a463221"),
          "LVGL 样式函数机器码守卫: lv_radius(0x%08X)=prop#0x0B(%s), lv_border_w(0x%08X)=prop#0x32(%s)"
          % (ext.lv_radius, rad_bytes == bytes.fromhex("13460a460b21"),
             ext.lv_border_w_va, bw_bytes == bytes.fromhex("13460a463221")))

    # 5) 顶栏 UI 重构 + 触屏直点回调 Unicorn 验证
    gr_menu = ext.is_v100 and bool(opts.get("tx_gr_scroll"))
    if gr_menu:
        check(payload[ext.topbar_create_va - BASE:ext.topbar_create_va - BASE + 4] == bytes.fromhex("2de9f041")
              and payload[ext.topbar_upd_va - BASE:ext.topbar_upd_va - BASE + 6] == bytes.fromhex("70b5fe4efe4c"),
              "V100 Gr 使用原版状态栏创建和刷新入口")
    elif ui or touch or led_fl:
        lv_stubs = [
            ext.lv_is_valid, ext.lv_lbl_create, ext.lv_set_text, ext.lv_set_text_fmt,
            ext.lv_set_pos, ext.lv_set_size, ext.lv_bg_color, ext.lv_bg_opa,
            ext.lv_text_color, ext.lv_text_font, ext.lv_text_align, ext.lv_radius,
            ext.lv_add_flag, ext.lv_clear_flag, ext.lv_add_event_cb, ext.lv_event_get_code,
            ext.lv_get_child_va,
        ]

        # 5a) topbar_create 包装器实跑（校验 make_pill 坐标创建与 MOVW+MOVT 回调地址注册）
        u_tc = _uc_create(spec, payload, extra_stubs=lv_stubs + [labels["tc_tramp"]])
        u_tc.mem_write(ext.ext_sram + 0x13, bytes([PERSIST_MAGIC]))
        u_tc.mem_write(spec.flag_addr, bytes([spec.flag_on_val]))
        u_tc.mem_write(ext.mode_byte_ram, b"\x01")
        created_objs: list[int] = []
        reg_cbs: list[int] = []
        delete_cbs = []
        next_obj = [0x2003A100]

        def hk_tc(_uc, addr, _sz, _u):
            if addr == UC_SENTINEL:
                _uc.emu_stop()
            elif addr == ext.lv_lbl_create:
                oid = next_obj[0]
                next_obj[0] += 0x10
                created_objs.append(oid)
                _uc.reg_write(UC_ARM_REG_R0, oid)
            elif addr == ext.lv_is_valid:
                _uc.reg_write(UC_ARM_REG_R0, 1)
            elif addr == ext.lv_add_event_cb:
                if _uc.reg_read(UC_ARM_REG_R2) == 33:
                    delete_cbs.append((_uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
                else:
                    reg_cbs.append(_uc.reg_read(UC_ARM_REG_R1))

        u_tc.hook_add(UC_HOOK_CODE, hk_tc)
        u_tc.reg_write(UC_ARM_REG_R0, 0x2003A000)
        u_tc.emu_start(ext.topbar_create_va | 1, 0, 0, 15000)
        want_cbs: list[int] = []
        if touch:
            want_cbs.extend([labels["cb_key_click"] | 1, labels["cb_mode_click"] | 1])
        if led_fl:
            want_cbs.append(labels["cb_led_click"] | 1)
        want_pills = (1 if (ui or touch) else 0) + (1 if touch else 0) + (1 if led_fl else 0)
        check(len(created_objs) == want_pills and reg_cbs == want_cbs,
              "topbar_create 实跑: 创建 %d 个顶栏胶囊, 注册触屏回调 %d 个 (精确匹配)"
              % (len(created_objs), len(reg_cbs)))
        check(delete_cbs == [(obj, labels["v100_badge_deleted"] | 1) for obj in created_objs],
              "顶栏对象释放前清除缓存")

        def run_upd(flag_val: int, mode_val: int = 1, led_en: int = 0, led_cnt: int = 0, lang: int = 1) -> dict:
            u = _uc_create(spec, payload, extra_stubs=lv_stubs)
            u.mem_write(spec.settings_base + ext.lang_off, bytes([lang]))
            u.mem_write(ext.ext_sram, struct.pack(
                "<BBBBIII", 0, led_en, led_cnt, EXT_INIT_MAGIC,
                0x2003A001, 0x2003A002, 0x2003A003))
            u.mem_write(ext.ext_sram + 0x13, bytes([PERSIST_MAGIC]))
            u.mem_write(spec.flag_addr, bytes([flag_val]))
            u.mem_write(ext.mode_byte_ram, bytes([mode_val]))
            state: dict[int, dict] = {}

            def hk(_uc, addr, _sz, _u):
                if addr == UC_SENTINEL:
                    _uc.emu_stop()
                    return
                if addr == ext.lv_is_valid:
                    _uc.reg_write(UC_ARM_REG_R0, 1)
                elif addr == ext.lv_set_text:
                    obj = _uc.reg_read(UC_ARM_REG_R0)
                    state.setdefault(obj, {})["text"] = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                elif addr == ext.lv_bg_color:
                    obj = _uc.reg_read(UC_ARM_REG_R0)
                    state.setdefault(obj, {})["bg"] = _uc.reg_read(UC_ARM_REG_R1) & 0xFFFF
                elif addr == ext.lv_add_flag:
                    obj = _uc.reg_read(UC_ARM_REG_R0)
                    if _uc.reg_read(UC_ARM_REG_R1) & 1:
                        state.setdefault(obj, {})["hidden"] = True
                elif addr == ext.lv_clear_flag:
                    obj = _uc.reg_read(UC_ARM_REG_R0)
                    if _uc.reg_read(UC_ARM_REG_R1) & 1:
                        state.setdefault(obj, {})["hidden"] = False

            u.hook_add(UC_HOOK_CODE, hk)
            u.emu_start(labels["update_badges"] | 1, 0, 0, 10000)
            return state

        st_on = run_upd(spec.flag_on_val, mode_val=1, led_en=1, led_cnt=0)
        st_off = run_upd(0, mode_val=2, led_en=0, led_cnt=0)
        if ext.is_v100:
            zh = run_upd(spec.flag_on_val, mode_val=2, lang=0)
            check((not (ui or touch) or zh.get(0x2003A001, {}).get("text") == "密钥")
                  and (not touch or zh.get(0x2003A002, {}).get("text") == "频闪")
                  and (not led_fl or zh.get(0x2003A003, {}).get("text") == "灯"),
                  "V100 中文顶栏显示与已启用的触屏选项一致")
        if ui or touch:
            k_on = st_on.get(0x2003A001, {})
            k_off = st_off.get(0x2003A001, {})
            if touch:
                ok_ui = (k_on.get("text") == "KEY" and k_on.get("bg") == COL_GREEN and not k_on.get("hidden")
                         and k_off.get("text") == "KEY" and k_off.get("bg") == COL_SLATE and not k_off.get("hidden"))
            else:
                ok_ui = (k_on.get("text") == "KEY" and k_on.get("bg") == COL_GREEN and not k_on.get("hidden")
                         and k_off.get("hidden") is True)
            check(ok_ui, "顶栏 KEY 徽章渲染: ON=%r, OFF=%r" % (k_on, k_off))

        if touch:
            m_m = st_on.get(0x2003A002, {})
            m_rpt = st_off.get(0x2003A002, {})
            st_ttl = run_upd(0, mode_val=0)
            m_ttl = st_ttl.get(0x2003A002, {})
            check(m_ttl.get("text") == "TTL" and m_m.get("text") == "M" and m_rpt.get("text") == "RPT",
                  "顶栏模式胶囊显示: TTL=%r M=%r RPT=%r" % (m_ttl.get("text"), m_m.get("text"), m_rpt.get("text")))

            # 测试点击 KEY 胶囊：翻转 flag_addr 且置 prev_id=0xFF + save_flag=1
            def click_cb(cb_va: int, init_flag: int = 0, init_mode: int = 0x10, init_od: int = 1, init_led: int = 0) -> dict:
                u = _uc_create(spec, payload, extra_stubs=lv_stubs)
                u.mem_write(ext.ext_sram, struct.pack(
                    "<BBBBIII", init_od, init_led, 5, EXT_INIT_MAGIC, 0, 0, 0))
                u.mem_write(ext.ext_sram + 0x13, bytes([PERSIST_MAGIC]))
                u.mem_write(spec.flag_addr, bytes([init_flag]))
                u.mem_write(spec.prev_id_addr, bytes([37]))
                u.mem_write(ext.mode_byte_ram, bytes([init_mode]))
                u.mem_write(ext.save_flag_addr, b"\x00")

                def hk(_uc, addr, _sz, _u):
                    if addr == UC_SENTINEL:
                        _uc.emu_stop()
                    elif addr == ext.lv_event_get_code:
                        _uc.reg_write(UC_ARM_REG_R0, 4)     # LV_EVENT_SHORT_CLICKED

                u.hook_add(UC_HOOK_CODE, hk)
                u.reg_write(UC_ARM_REG_R0, 0x2003B000)
                u.emu_start(cb_va | 1, 0, 0, 5000)
                return {
                    "flag": u.mem_read(spec.flag_addr, 1)[0],
                    "prev_id": u.mem_read(spec.prev_id_addr, 1)[0],
                    "save": u.mem_read(ext.save_flag_addr, 1)[0],
                    "mode": u.mem_read(ext.mode_byte_ram, 1)[0],
                    "od11": u.mem_read(ext.ext_sram, 1)[0],
                    "led_en": u.mem_read(ext.ext_sram + 1, 1)[0],
                }

            r_k1 = click_cb(labels["cb_key_click"], init_flag=0)
            r_k2 = click_cb(labels["cb_key_click"], init_flag=spec.flag_on_val)
            check(r_k1["flag"] == spec.flag_on_val and r_k1["prev_id"] == 0xFF and r_k1["save"] == 1
                  and r_k2["flag"] == 0 and r_k2["prev_id"] == 0xFF and r_k2["save"] == 1,
                  "触屏直点 KEY 胶囊: OFF->ON->OFF 即时刷新(prev_id=0xFF) + Flash 保存触发")

            # 点击模式胶囊：0x10(TTL+HSS) -> 0x11(M+HSS) -> 0x12(RPT+HSS, 清 OD11) -> 0x10(TTL+HSS)
            r_m1 = click_cb(labels["cb_mode_click"], init_mode=0x10, init_od=0)
            r_m2 = click_cb(labels["cb_mode_click"], init_mode=0x11, init_od=1)
            r_m3 = click_cb(labels["cb_mode_click"], init_mode=0x12, init_od=0)
            check(r_m1["mode"] == 0x11 and r_m2["mode"] == 0x12
                  and (not od11 or r_m2["od11"] == 0) and r_m3["mode"] == 0x10,
                  "触屏直点模式胶囊: TTL(0x10)->M(0x11)->RPT(0x12,清OD11)->TTL(0x10) 保留高位标志")

        if led_fl:
            # 点击 FL 胶囊翻转 LED_FLASH_EN (0 -> 1 -> 0) 并清计数
            def click_led(init_led: int) -> tuple[int, int]:
                u = _uc_create(spec, payload, extra_stubs=lv_stubs)
                u.mem_write(ext.ext_sram, struct.pack("<BBBBIII", 0, init_led, 9, EXT_INIT_MAGIC, 0, 0, 0))

                def hk(_uc, addr, _sz, _u):
                    if addr == UC_SENTINEL:
                        _uc.emu_stop()
                    elif addr == ext.lv_event_get_code:
                        _uc.reg_write(UC_ARM_REG_R0, 4)

                u.hook_add(UC_HOOK_CODE, hk)
                u.reg_write(UC_ARM_REG_R0, 0x2003B000)
                u.emu_start(labels["cb_led_click"] | 1, 0, 0, 5000)
                return u.mem_read(ext.ext_sram + 1, 1)[0], u.mem_read(ext.ext_sram + 2, 1)[0]

            check(click_led(0) == (1, 0) and click_led(1) == (0, 0),
                  "触屏直点 FL 胶囊: LED_FLASH_EN 0->1->0 切换并归零保持计数")

    # 6) LED 造型灯闪光模式全生命周期 Unicorn 验证
    if led_fl:
        dac_stubs = [ext.dac_set_val_va, ext.dac_enable_bl, ext.dac_disable_bl]
        ramp_tbl = bytes(payload[_off(ext.ramp_tbl_va):_off(ext.ramp_tbl_va) + 11])
        target_lvl = 7
        want_dac = ramp_tbl[target_lvl]

        def run_mod_tick(led_en: int, led_cnt: int, mod_on: int, mod_lvl: int) -> dict:
            u = _uc_create(spec, payload, extra_stubs=dac_stubs)
            u.mem_write(ext.ext_sram, bytes([0, led_en, led_cnt, EXT_INIT_MAGIC]))
            u.mem_write(ext.mod_on_ram, bytes([mod_on]))
            u.mem_write(ext.mod_lvl_ram, bytes([mod_lvl]))
            calls: list[tuple] = []

            def hk(_uc, addr, _sz, _u):
                if addr == UC_SENTINEL:
                    _uc.emu_stop()
                elif addr == ext.dac_set_val_va:
                    calls.append(("set", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R2)))
                elif addr == ext.dac_enable_bl:
                    calls.append(("en", _uc.reg_read(UC_ARM_REG_R0)))
                elif addr == ext.dac_disable_bl:
                    calls.append(("dis", _uc.reg_read(UC_ARM_REG_R0)))

            u.hook_add(UC_HOOK_CODE, hk)
            u.emu_start(ext.mod_tick_va | 1, 0, 0, 5000)
            return {
                "calls": calls,
                "cnt": u.mem_read(ext.ext_sram + 2, 1)[0],
                "mod_on": u.mem_read(ext.mod_on_ram, 1)[0],
                "mod_lvl": u.mem_read(ext.mod_lvl_ram, 1)[0],
            }

        # 6a) 空闲态：压至 0% + disable DAC，保留 mod_on=1 & mod_lvl=7
        r_idle = run_mod_tick(led_en=1, led_cnt=0, mod_on=1, mod_lvl=target_lvl)
        check(r_idle["calls"] == [("set", ext.dac_ch, 0), ("dis", ext.dac_ch)]
              and r_idle["mod_on"] == 1 and r_idle["mod_lvl"] == target_lvl,
              "LED 闪光模式空闲态: DAC=0+关闭, 完整保留目标档位 lvl=%d (calls=%r)"
              % (r_idle["mod_lvl"], r_idle["calls"]))

        # 6b) 全部引闪触发点（3–4 路）：触发瞬间立即恢复 target DAC + enable + 装填计数
        all_fb_ok = True
        for idx, fh in enumerate(ext.fire_blank_hooks):
            u = _uc_create(spec, payload, extra_stubs=dac_stubs)
            u.mem_write(ext.ext_sram, bytes([0, 1, 0, EXT_INIT_MAGIC]))
            u.mem_write(ext.mod_on_ram, b"\x01")
            u.mem_write(ext.mod_lvl_ram, bytes([target_lvl]))
            calls_fb: list[tuple] = []

            def hk_fb(_uc, addr, _sz, _u, _c=calls_fb):
                if addr == ext.dac_set_val_va:
                    _c.append(("set", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R2)))
                elif addr == ext.dac_enable_bl:
                    _c.append(("en", _uc.reg_read(UC_ARM_REG_R0)))
                elif addr == ext.dac_disable_bl:
                    _c.append(("dis", _uc.reg_read(UC_ARM_REG_R0)))

            u.hook_add(UC_HOOK_CODE, hk_fb)
            u.reg_write(UC_ARM_REG_R0, 1)       # 即使处于 INTER=1 也不应关闭 DAC！
            u.emu_start(fh.cmp1_va | 1, fh.skip_va, 0, 2000)
            cnt_after = u.mem_read(ext.ext_sram + 2, 1)[0]
            ok_i = (calls_fb == [("set", ext.dac_ch, want_dac), ("en", ext.dac_ch)]
                    and cnt_after == LED_FLASH_HOLD_TICKS)
            if not ok_i:
                all_fb_ok = False
        check(all_fb_ok,
              "LED 闪光模式全部 %d 路引闪触发点: 瞬间恢复目标 DAC=%d + enable, 计数=%d"
              % (len(ext.fire_blank_hooks), want_dac, LED_FLASH_HOLD_TICKS))

        # 6c) 曝光保持期（cnt=2 -> 1 保持目标亮度）与曝光结束（cnt=1 -> 0 立刻归 0%）
        r_hold = run_mod_tick(led_en=1, led_cnt=2, mod_on=1, mod_lvl=target_lvl)
        r_end = run_mod_tick(led_en=1, led_cnt=1, mod_on=1, mod_lvl=target_lvl)
        check(r_hold["calls"] == [("set", ext.dac_ch, want_dac), ("en", ext.dac_ch)] and r_hold["cnt"] == 1
              and r_end["calls"] == [("set", ext.dac_ch, 0), ("dis", ext.dac_ch)] and r_end["cnt"] == 0
              and r_end["mod_lvl"] == target_lvl,
              "LED 闪光模式曝光保持(DAC=%d) -> 曝光结束瞬间归 0%% 并保留目标档位 lvl=%d"
              % (want_dac, r_end["mod_lvl"]))

        # 6d) LED_FLASH_EN == 0（常亮原版模式）穿透回归：mod_tick 直达原版 + fire_blank_hook 按 INTER 路由
        u_nm = _uc_create(spec, payload, extra_stubs=dac_stubs)
        u_nm.mem_write(ext.ext_sram, bytes([0, 0, 0, EXT_INIT_MAGIC]))
        u_nm.emu_start(ext.mod_tick_va | 1, ext.mod_tick_va + 4, 0, 500)
        from unicorn.arm_const import UC_ARM_REG_PC
        nm_mt_ok = (u_nm.reg_read(UC_ARM_REG_PC) == ext.mod_tick_va + 4)

        fh0 = ext.fire_blank_hooks[0]
        u_fb1 = _uc_create(spec, payload, extra_stubs=dac_stubs)
        u_fb1.mem_write(ext.ext_sram, bytes([0, 0, 0, EXT_INIT_MAGIC]))
        u_fb1.reg_write(UC_ARM_REG_R0, 1)
        u_fb1.emu_start(fh0.cmp1_va | 1, fh0.cmp1_va + 4, 0, 500)
        fb1_ok = (u_fb1.reg_read(UC_ARM_REG_PC) == fh0.cmp1_va + 4 and u_fb1.reg_read(UC_ARM_REG_R0) == 1)

        u_fb0 = _uc_create(spec, payload, extra_stubs=dac_stubs)
        u_fb0.mem_write(ext.ext_sram, bytes([0, 0, 0, EXT_INIT_MAGIC]))
        u_fb0.reg_write(UC_ARM_REG_R0, 0)
        u_fb0.emu_start(fh0.cmp1_va | 1, fh0.skip_va, 0, 500)
        fb0_ok = (u_fb0.reg_read(UC_ARM_REG_PC) == fh0.skip_va)

        check(nm_mt_ok and fb1_ok and fb0_ok,
              "LED 常规常亮模式(LED_FLASH_EN=0)穿透无损: mod_tick/INTER=1/INTER=0 全通过")

    # 7) 本机版本号 V9.1.2 全点位校验
    ver_ok = all(payload[_off(vs):_off(vs) + 8] == VER_NEW_8 for vs in ext.ver_sites)
    check(ver_ok, "本机版本号显示 V9.1.2 (%d 处全匹配)" % len(ext.ver_sites))

    # 8) Flash pack/unpack 持久化与恢复出厂设置清零（Unicorn 实跑）
    from unicorn.arm_const import UC_ARM_REG_PC as _UC_PC
    if ext.thiery_unpack_va:
        u_pk = _uc_create(spec, payload)
        u_pk.mem_write(ext.ext_sram + 0x10, bytes([1, 1, 0, PERSIST_MAGIC]))
        if ar_on:
            u_pk.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([1]))
        low_seed = 2 if ext.thiery_persist_mask_r1_off >= 0 else 0
        if low_seed:
            u_pk.mem_write(0x20039100 + ext.thiery_persist_off, bytes([low_seed]))
        u_pk.reg_write(UC_ARM_REG_R0, 0x20039100)
        u_pk.reg_write(UC_ARM_REG_R1, 0xAA)  # T.hiery flash_last_off 样本编码（必须逐位保留）
        u_pk.emu_start(ext.pack_hook_va | 1, UC_SENTINEL, 0, 500)
        kept_last = u_pk.mem_read(0x20039100 + ext.flash_last_off, 1)[0]
        packed_byte = u_pk.mem_read(0x20039100 + ext.thiery_persist_off, 1)[0]

        u_up = _uc_create(spec, payload)
        u_up.mem_write(0x20039100 + ext.flash_last_off, bytes([kept_last]))
        u_up.mem_write(0x20039100 + ext.thiery_persist_off, bytes([packed_byte]))
        if ext.thiery_persist_mask_r1_off >= 0:
            u_up.mem_write(0x20039200 + ext.thiery_persist_mask_r1_off, bytes([packed_byte]))
        u_up.reg_write(UC_ARM_REG_R0, 0x20039100)
        u_up.reg_write(UC_ARM_REG_R1, 0x20039200)
        u_up.reg_write(UC_ARM_REG_R7, 0x20039280)
        u_up.reg_write(UC_ARM_REG_R8, 0x20039290)
        u_up.reg_write(UC_ARM_REG_SP, UC_STACK - 24)
        u_up.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        u_up.emu_start(ext.unpack_hook_va | 1, UC_SENTINEL, 0, 1500)
        unpk_lr_ok = (u_up.reg_read(_UC_PC) == UC_SENTINEL and u_up.reg_read(UC_ARM_REG_LR) == (UC_SENTINEL | 1))
        unpk_key = u_up.mem_read(ext.ext_sram + 0x10, 1)[0]
        unpk_opt = u_up.mem_read(ext.ext_sram + 0x11, 1)[0]
        unpk_ar = u_up.mem_read(ext.ext_sram + AR_OFF_FLAG, 1)[0] if ar_on else 0
        mask_r1_ok = (
            ext.thiery_persist_mask_r1_off < 0
            or u_up.mem_read(0x20039200 + ext.thiery_persist_mask_r1_off, 1)[0] == low_seed
        )
        unpk_r0 = 1 if (kept_last == 0xAA and mask_r1_ok) else 0

        u_vg = _uc_create(spec, payload)
        u_vg.mem_write(0x20039100 + ext.flash_last_off, b"\xff")
        u_vg.mem_write(0x20039100 + ext.thiery_persist_off, b"\xff")
        u_vg.mem_write(ext.ext_sram + 0x10, bytes([1, 1, 0, 0]))
        if ar_on:
            u_vg.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([1]))
        u_vg.reg_write(UC_ARM_REG_R0, 0x20039100)
        u_vg.reg_write(UC_ARM_REG_R1, 0x20039200)
        u_vg.reg_write(UC_ARM_REG_R7, 0x20039280)
        u_vg.reg_write(UC_ARM_REG_R8, 0x20039290)
        u_vg.reg_write(UC_ARM_REG_SP, UC_STACK - 24)
        u_vg.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        u_vg.emu_start(ext.unpack_hook_va | 1, UC_SENTINEL, 0, 1500)
        vg_ok = (u_vg.reg_read(_UC_PC) == UC_SENTINEL
                 and u_vg.reg_read(UC_ARM_REG_LR) == (UC_SENTINEL | 1)
                 and u_vg.mem_read(ext.ext_sram + 0x10, 2) == bytearray([0, 0])
                 and (not ar_on or u_vg.mem_read(ext.ext_sram + AR_OFF_FLAG, 1)[0] == 0))
        want_pk = (0xE0 if ar_on else 0xC0) | low_seed
    else:
        u_pk = _uc_create(spec, payload)
        u_pk.mem_write(ext.ext_sram + 0x10, bytes([1, 1, 0, PERSIST_MAGIC]))
        if ar_on:
            u_pk.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([1]))
        u_pk.reg_write(UC_ARM_REG_R0, 0x20039100)
        u_pk.mem_write(ext.ext_sram + shoot_touch.FLAG, bytes([1]))
        u_pk.reg_write(UC_ARM_REG_R1, 1)    # 原版低位值为 1
        u_pk.emu_start(ext.pack_hook_va | 1, UC_SENTINEL, 0, 500)
        packed_byte = u_pk.mem_read(0x20039100 + ext.flash_last_off, 1)[0]

        u_up = _uc_create(spec, payload)
        u_up.mem_write(0x20039100 + ext.flash_last_off, bytes([packed_byte]))
        u_up.reg_write(UC_ARM_REG_R0, 0x20039100)
        u_up.reg_write(UC_ARM_REG_R1, 0x20039200)
        u_up.reg_write(UC_ARM_REG_R7, 0x20039280)
        u_up.reg_write(UC_ARM_REG_R8, 0x20039290)
        u_up.reg_write(UC_ARM_REG_SP, UC_STACK - 24)
        u_up.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        # 端到端贯穿叶函数 unpack_hook_va -> cave_unpack(B.W) -> pop.w {r4..sb}; bx lr -> UC_SENTINEL!
        u_up.emu_start(ext.unpack_hook_va | 1, UC_SENTINEL, 0, 1000)
        unpk_lr_ok = (u_up.reg_read(_UC_PC) == UC_SENTINEL and u_up.reg_read(UC_ARM_REG_LR) == (UC_SENTINEL | 1))
        unpk_r0 = u_up.mem_read(0x20039290, 1)[0]
        unpk_key = u_up.mem_read(ext.ext_sram + 0x10, 1)[0]
        unpk_opt = u_up.mem_read(ext.ext_sram + 0x11, 1)[0]
        unpk_ar = u_up.mem_read(ext.ext_sram + AR_OFF_FLAG, 1)[0] if ar_on else 0

        # 空白 Flash 0xFF 解包 -> KEY=0, OPT=0, AR=0 且 r0 保留 0xFF，且完整 bx lr 安全返回
        u_vg = _uc_create(spec, payload)
        u_vg.mem_write(0x20039100 + ext.flash_last_off, b"\xff")
        u_vg.mem_write(ext.ext_sram + shoot_touch.FLAG, bytes([1]))
        u_vg.mem_write(ext.ext_sram + 0x10, bytes([1, 1, 0, 0]))
        if ar_on:
            u_vg.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([1]))
        u_vg.reg_write(UC_ARM_REG_R0, 0x20039100)
        u_vg.reg_write(UC_ARM_REG_R1, 0x20039200)
        u_vg.reg_write(UC_ARM_REG_R7, 0x20039280)
        u_vg.reg_write(UC_ARM_REG_R8, 0x20039290)
        u_vg.reg_write(UC_ARM_REG_SP, UC_STACK - 24)
        u_vg.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        u_vg.emu_start(ext.unpack_hook_va | 1, UC_SENTINEL, 0, 1000)
        vg_ok = (u_vg.reg_read(_UC_PC) == UC_SENTINEL
                 and u_vg.reg_read(UC_ARM_REG_LR) == (UC_SENTINEL | 1)
                 and u_vg.mem_read(0x20039290, 1)[0] == 0xFF
                 and u_vg.mem_read(ext.ext_sram + 0x10, 2) == bytearray([0, 0])
                 and (not ar_on or u_vg.mem_read(ext.ext_sram + AR_OFF_FLAG, 1)[0] == 0))
        want_pk = 0xE9 if ar_on else 0xC9
        check(u_up.mem_read(ext.ext_sram + shoot_touch.FLAG, 1)[0] == 1
              and u_vg.mem_read(ext.ext_sram + shoot_touch.FLAG, 1)[0] == 0,
              "Shoot 断电恢复和擦除态")

    # Factory Reset 归零验证
    u_fr = _uc_create(spec, payload)
    u_fr.mem_write(ext.ext_sram, bytes([1, 0, 0, EXT_INIT_MAGIC]))
    u_fr.mem_write(ext.ext_sram + 0x10, bytes([1, 1, 0, PERSIST_MAGIC]))
    if ar_on:
        u_fr.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([1, 1]))
    u_fr.mem_write(spec.prev_id_addr, bytes([37]))
    if not ext.is_v100:
        u_fr.mem_write(ext.ext_sram + shoot_touch.FLAG, bytes([1]))
        u_fr.mem_write(ext.ext_sram + prefs.TX, bytes([1] * 4))
        u_fr.mem_write(prefs.PANEL_STATE, bytes([255]*4))
    fres_mask = struct.unpack_from("<H", ext.freset_ret_orig4, 2)[0]
    pop_cnt = bin(fres_mask).count("1")
    sp_base = UC_STACK - pop_cnt * 4
    u_fr.reg_write(UC_ARM_REG_SP, sp_base)
    if fres_mask & 0x8000:
        u_fr.mem_write(sp_base + (pop_cnt - 1) * 4, struct.pack("<I", UC_SENTINEL | 1))
    u_fr.emu_start(ext.freset_ret_va | 1, UC_SENTINEL, 0, 500)
    fr_ok = (u_fr.mem_read(ext.ext_sram, 1)[0] == 0
             and bytes(u_fr.mem_read(ext.ext_sram + 0x10, 2)) == b"\x00\x00"
             and (not ar_on or bytes(u_fr.mem_read(ext.ext_sram + AR_OFF_FLAG, 2)) == b"\x00\x00")
             and u_fr.mem_read(spec.prev_id_addr, 1)[0] == 0xFF)
    if not ext.is_v100:
        fr_ok &= u_fr.mem_read(ext.ext_sram + shoot_touch.FLAG, 1)[0] == 0
        fr_ok &= u_fr.mem_read(ext.ext_sram + prefs.TX, 4) == bytes(4)
        fr_ok &= u_fr.mem_read(prefs.PANEL_STATE, 4) == bytes(4)
    check(packed_byte == want_pk and unpk_lr_ok and unpk_r0 == 1 and unpk_key == 1 and unpk_opt == 1
          and (not ar_on or unpk_ar == 1) and vg_ok and fr_ok,
          "Flash 持久化闭环(端到端bx lr零破坏LR): pack=0x%02X -> unpack(r0=%d,KEY=%d,OPT=%d,AR=%d) + 空白0xFF + 出厂归零"
          % (packed_byte, unpk_r0, unpk_key, unpk_opt, unpk_ar))

    # 9) 独立设置菜单行（KEY + Anti-Replay + No Optical / 关闭光控）创建、点击切换、语言联动与光控隐藏
    # 直接取原版第一行标题作对照，防止不同卡口的语言偏移或中英文判断写反。
    native_titles = []
    for lang in (0, 1):
        native = _uc_create(spec, payload)
        native.mem_write(spec.settings_base + ext.lang_off, bytes([lang]))
        native.emu_start(ext.menu_titles_va | 1, ext.lv_set_text, 0, 150)
        native_titles.append(_uc_read_cstr(native, native.reg_read(UC_ARM_REG_R1)))
    check(any("\u4e00" <= c <= "\u9fff" for c in native_titles[0])
          and bool(native_titles[1]) and native_titles[1].isascii(),
          "原版首行菜单中英文顺序: %r" % native_titles)

    menu_stubs = [
        ext.lv_is_valid, ext.lv_set_text, ext.lv_bg_color, ext.lv_text_color,
        ext.lv_text_font, ext.lv_add_flag, ext.lv_clear_flag, ext.lv_get_child_va,
        ext.menu_create_row_va, ext.menu_titles_va, ext.menu_val_upd_va,
    ]
    menu_stubs.append(ext.lv_add_event_cb)
    if ext.qt_titles_va:
        menu_stubs.append(ext.qt_titles_va)
    u_ma = _uc_create(spec, payload, extra_stubs=menu_stubs)
    u_ma.mem_write(ext.ext_sram + 0x10, bytes([0, 0, 0, PERSIST_MAGIC]))
    if ar_on:
        u_ma.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([0]))
    u_ma.mem_write(ext.menu_ui_struct + ext.menu_cont_off, struct.pack("<I", 0x2003C000))
    if not ext.ph_in_settings:
        u_ma.mem_write(ext.ph_tile_struct + 0x4C, struct.pack("<I", 0x2003C900))
    u_ma.mem_write(spec.settings_base + ext.lang_off, b"\x01")  # EN -> "No Optical"
    off_row = ext.menu_cont_off - 0x14
    off_ibox = ext.menu_cont_off - 0x10
    off_ilbl = ext.menu_cont_off - 0x0C
    off_ttl = ext.menu_cont_off - 0x08
    off_val = ext.menu_cont_off - 0x04
    controls = () if ext.is_v100 else tuple(prefs.rows(opts))
    menu_glyphs = "关闭光控开+AR" + ("本机闪光造型灯LEDMTKP" if gr_menu else "")
    if not ext.is_v100:
        menu_glyphs += "ShootONEALLTTL RXStdAutoLinear"
    check(not _uc_check_font_glyphs(spec, payload, ext.menu_font, menu_glyphs),
          "设置菜单中文标题和开关值字形齐全")
    from . import v100_menu
    if ext.is_v100:
        from . import ttl_labels
        protocol_glyphs = "".join(sorted({c for row in ttl_labels.buttons(False) for c in row if not c.isascii()}))
        required = [(v100_menu.MENU, "无线密钥已保护告警手动频闪跟随暂停"),
                    (v100_menu.SMALL, "密钥防护告警灯手动频闪色温发送保存失败<" + protocol_glyphs)]
        if gr_menu:
            required.append((v100_menu.POWER, "关闭"))
        check(all(not _uc_check_font_glyphs(spec, payload, font, chars) for font, chars in required),
              "V100 增补字形覆盖协议、开关、告警与返回键")
    else:
        check(not _uc_check_font_glyphs(spec, payload, v100_menu.COMPACT,
                                        "无线密钥已保护暂停告警拍摄模式单群抗重放发射接收标准仅自动线性"),
              "小屏新增菜单字形齐全")
    v100_menu.verify(spec, payload, labels, gr_menu, check)
    row_seq = [0]
    m_texts: dict[int, str] = {}
    m_fonts: dict[int, int] = {}
    m_flags: dict[int, list[tuple[str, int]]] = {}
    menu_callbacks = []

    def hk_ma(_uc, addr, _sz, _u):
        if addr == UC_SENTINEL:
            _uc.emu_stop()
        elif addr == ext.menu_create_row_va:
            idx_r = row_seq[0]
            row_seq[0] += 1
            base_id = 0x2003C100 + idx_r * 0x100
            _uc.mem_write(ext.menu_ui_struct + off_row, struct.pack("<I", base_id + 0x00))
            _uc.mem_write(ext.menu_ui_struct + off_ibox, struct.pack("<I", base_id + 0x10))
            _uc.mem_write(ext.menu_ui_struct + off_ilbl, struct.pack("<I", base_id + 0x20))
            _uc.mem_write(ext.menu_ui_struct + off_ttl, struct.pack("<I", base_id + 0x30))
            _uc.mem_write(ext.menu_ui_struct + off_val, struct.pack("<I", base_id + 0x40))
        elif addr == ext.lv_is_valid:
            _uc.reg_write(UC_ARM_REG_R0, 1)
        elif addr == ext.lv_get_child_va:
            _uc.reg_write(UC_ARM_REG_R0, 0x2003C900)
        elif addr == ext.lv_set_text:
            m_texts[_uc.reg_read(UC_ARM_REG_R0)] = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
        elif addr == ext.lv_text_font:
            m_fonts[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1)
        elif addr == ext.lv_add_event_cb:
            menu_callbacks.append(tuple(_uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)))
        elif addr == ext.lv_add_flag:
            m_flags.setdefault(_uc.reg_read(UC_ARM_REG_R0), []).append(("add", _uc.reg_read(UC_ARM_REG_R1)))
        elif addr == ext.lv_clear_flag:
            m_flags.setdefault(_uc.reg_read(UC_ARM_REG_R0), []).append(("clr", _uc.reg_read(UC_ARM_REG_R1)))

    u_ma.hook_add(UC_HOOK_CODE, hk_ma)
    u_ma.emu_start(labels["cave_menu_append"] | 1, 0, 0, 15000)
    key_row_ptr = struct.unpack_from("<I", u_ma.mem_read(ext.ext_sram + 0x14, 4), 0)[0]
    check(menu_callbacks == [(key_row_ptr, labels["v100_menu_deleted"] | 1, 33)],
          "菜单对象释放前清除缓存")
    ar_row_ptr = struct.unpack_from("<I", u_ma.mem_read(ext.ext_sram + AR_OFF_ROW, 4), 0)[0] if ar_on else 0
    opt_row_ptr = struct.unpack_from("<I", u_ma.mem_read(ext.ext_sram + 0x20, 4), 0)[0]
    opt_ttl_obj = 0x2003C330 if ar_on else 0x2003C230
    gr_rows = {}
    if gr_menu:
        from . import v100s_gr_menu
        for slot, *_ in v100s_gr_menu.rows(touch, led_fl):
            gr_rows[slot] = opt_row_ptr + (len(gr_rows) + 1) * 0x100

    def menu_snapshot() -> tuple:
        state = (m_texts.get(0x2003C130), m_texts.get(0x2003C140),
                 m_texts.get(opt_ttl_obj), m_texts.get(opt_ttl_obj + 0x10))
        if ar_on:
            state += (m_texts.get(0x2003C230), m_texts.get(0x2003C240), m_fonts.get(0x2003C230))
        if not ext.is_v100:
            state += (m_texts.get(opt_ttl_obj + 0x100), m_texts.get(opt_ttl_obj + 0x110))
            for i in range(len(controls)):
                title = opt_ttl_obj + 0x200 + i * 0x100
                state += (m_texts.get(title), m_texts.get(title + 0x10))
        for base in gr_rows.values():
            state += (m_texts.get(base + 0x30), m_texts.get(base + 0x40))
        return state

    en = ("KEY", "OFF", "No Optical", "OFF")
    cn = ("无线密钥", "关", "关闭光控", "关")
    if ar_on:
        en += ("Anti-Replay", "OFF", ext.menu_font)
        ar_font = labels["ar_cn_font"] if ext.is_v100 else v100_menu.COMPACT
        cn += ("抗重放", "关", ar_font)
    if not ext.is_v100:
        en += ("Shoot", "ONE")
        cn += ("拍摄模式", "单拍")
        for row in controls:
            en += (row.caption[0], row.off[0])
            cn += (row.caption[1], row.off[1])
    if gr_menu and touch:
        en += ("Flash mode", "TTL")
        cn += ("本机闪光", "TTL")
    if gr_menu and led_fl:
        en += ("LED flash", "OFF")
        cn += ("造型灯闪光", "关")
    snapshots = [menu_snapshot()]
    for lang in (0, 1):
        u_ma.mem_write(spec.settings_base + ext.lang_off, bytes([lang]))
        u_ma.reg_write(UC_ARM_REG_SP, UC_STACK)
        u_ma.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        u_ma.emu_start(labels["upd_menu_rows"] | 1, 0, 0, 15000)
        snapshots.append(menu_snapshot())
    want_rows = (3 if ar_on else 2) + (int(touch) + int(led_fl) if gr_menu else 0) + int(not ext.is_v100) + len(controls)
    want_opt_row = 0x2003C300 if ar_on else 0x2003C200
    value_fonts = {0x2003C140 + n * 0x100: ext.menu_font for n in range(want_rows)}
    if ext.is_v100:
        value_fonts[0x2003C140] = v100_menu.MENU
        if ar_on:
            value_fonts[0x2003C240] = v100_menu.MENU
        if gr_menu and touch:
            value_fonts[gr_rows[v100s_gr_menu.MODE] + 0x40] = v100_menu.MENU
    else:
        value_fonts[0x2003C140] = v100_menu.COMPACT
        for i in range(len(controls) + 1):
            value_fonts[want_opt_row + 0x140 + i * 0x100] = v100_menu.COMPACT
        if ar_on:
            value_fonts[0x2003C240] = v100_menu.COMPACT
    check(row_seq[0] == want_rows and key_row_ptr == 0x2003C100 and opt_row_ptr == want_opt_row
          and (not ar_on or ar_row_ptr == 0x2003C200) and m_texts.get(0x2003C130) == "KEY"
          and snapshots == [en, cn, en]
          and all(m_fonts.get(obj) == face for obj, face in value_fonts.items()),
          "独立设置菜单 %d 行，标题、值与字体英→中→英: %r" % (want_rows, snapshots))

    # 点击 KEY 行 & Anti-Replay 行 & OPT 行 & 非新行穿透（验证 Units 未被劫持）
    def run_menu_click(target_obj: int, init_key: int = 0, init_opt: int = 0, init_ar: int = 0,
                       atk: int = 0, mode: int = 0, shoot: int = 0, protocol=bytes(2)) -> dict:
        u = _uc_create(spec, payload, extra_stubs=menu_stubs)
        u.mem_write(ext.ext_sram, bytes([0, 0, 0, EXT_INIT_MAGIC]))
        u.mem_write(ext.ext_sram + 0x10, struct.pack("<BBBBIIIIIII",
                    init_key, init_opt, 0, PERSIST_MAGIC,
                    0x2003C100, 0x2003C140, 0x2003C130,
                    want_opt_row, want_opt_row + 0x40, want_opt_row + 0x30, 0x2003C900))
        if ar_on:
            u.mem_write(ext.ext_sram + AR_OFF_FLAG, struct.pack("<BBBBII",
                        init_ar, atk, 0, 0, 0x2003C200, 0x2003C240))
        if not ext.is_v100:
            u.mem_write(ext.ext_sram + shoot_touch.ROW,
                        bytes(u_ma.mem_read(ext.ext_sram + shoot_touch.ROW, 12)))
            u.mem_write(ext.ext_sram + shoot_touch.FLAG, bytes([shoot]))
            u.mem_write(ext.ext_sram + prefs.TX, protocol)
            for row in controls:
                u.mem_write(ext.ext_sram + row.slot, bytes(u_ma.mem_read(ext.ext_sram + row.slot, 12)))
        if gr_menu:
            u.mem_write(ext.mode_byte_ram, bytes([mode]))
            for slot in gr_rows:
                u.mem_write(ext.ext_sram + slot, bytes(u_ma.mem_read(ext.ext_sram + slot, 12)))
        u.mem_write(ext.menu_ui_struct + ext.menu_cont_off, struct.pack("<I", 0x2003C000))
        if not ext.ph_in_settings:
            u.mem_write(ext.ph_tile_struct + 0x4C, struct.pack("<I", 0x2003C900))
        u.mem_write(spec.prev_id_addr, bytes([37]))
        u.mem_write(ext.save_flag_addr, b"\x00")
        u.mem_write(spec.settings_base + ext.ph_set_off, b"\x02")
        u.mem_write(ext.opt_mode_ram, b"\x02")
        ph_act = []
        clk_texts: dict[int, str] = {}

        def hk(_uc, addr, _sz, _u):
            if addr in (UC_SENTINEL, ext.menu_click_hook_va + 6):
                _uc.emu_stop()
            elif addr == ext.lv_is_valid:
                _uc.reg_write(UC_ARM_REG_R0, 1)
            elif addr == ext.lv_get_child_va:
                _uc.reg_write(UC_ARM_REG_R0, 0x2003C900)
            elif addr == ext.lv_set_text:
                clk_texts[_uc.reg_read(UC_ARM_REG_R0)] = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
            elif addr == ext.lv_add_flag and _uc.reg_read(UC_ARM_REG_R0) == 0x2003C900:
                ph_act.append("hide")
            elif addr == ext.lv_clear_flag and _uc.reg_read(UC_ARM_REG_R0) == 0x2003C900:
                ph_act.append("show")

        u.hook_add(UC_HOOK_CODE, hk)
        sp_b = UC_STACK - 24
        u.reg_write(UC_ARM_REG_SP, sp_b)
        u.mem_write(sp_b + 20, struct.pack("<I", UC_SENTINEL | 1))
        u.reg_write(UC_ARM_REG_R4, target_obj)
        u.reg_write(UC_ARM_REG_R6, ext.menu_ui_struct)
        u.emu_start(ext.menu_click_hook_va | 1, 0, 0, 15000)
        from unicorn.arm_const import UC_ARM_REG_PC
        return {
            "pc": u.reg_read(UC_ARM_REG_PC),
            "key": u.mem_read(ext.ext_sram + 0x10, 1)[0],
            "opt": u.mem_read(ext.ext_sram + 0x11, 1)[0],
            "ar": u.mem_read(ext.ext_sram + AR_OFF_FLAG, 1)[0] if ar_on else 0,
            "atk": u.mem_read(ext.ext_sram + AR_OFF_ATK, 1)[0] if ar_on else 0,
            "mode": u.mem_read(ext.mode_byte_ram, 1)[0] if gr_menu else 0,
            "shoot": u.mem_read(ext.ext_sram + shoot_touch.FLAG, 1)[0],
            "protocol": bytes(u.mem_read(ext.ext_sram + prefs.TX, 2)),
            "led": u.mem_read(ext.ext_sram + 1, 1)[0],
            "prev_id": u.mem_read(spec.prev_id_addr, 1)[0],
            "save": u.mem_read(ext.save_flag_addr, 1)[0],
            "ph_set": u.mem_read(spec.settings_base + ext.ph_set_off, 1)[0],
            "opt_ram": u.mem_read(ext.opt_mode_ram, 1)[0],
            "ph_act": ph_act,
            "texts": clk_texts,
        }

    if not ext.is_v100:
        obj = want_opt_row + 0x100
        for start, label in ((0, "群拍"), (1, "单拍")):
            row = run_menu_click(obj, init_key=1, init_opt=1, init_ar=int(ar_on), shoot=start, protocol=b"\x01\x01")
            check(row["pc"] == UC_SENTINEL and row["save"] == row["key"] == row["opt"] == 1
                  and row["protocol"] == b"\x01\x01" and row["shoot"] == 1 - start and row["ar"] == int(ar_on)
                  and row["texts"].get(obj + 0x40) == label,
                  "Shoot 独立切换 " + label)
        for i, control in enumerate(controls):
            obj = want_opt_row + (2 + i) * 0x100
            for start in (0, 1):
                flags = bytearray([1, 1])
                flags[control.flag - prefs.TX] = start
                row = run_menu_click(obj, init_key=1, init_opt=1, init_ar=int(ar_on),
                                     shoot=1, protocol=bytes(flags))
                flags[control.flag - prefs.TX] ^= 1
                check(row["pc"] == UC_SENTINEL and row["protocol"] == flags
                      and row["save"] == row["key"] == row["opt"] == row["shoot"] == 1
                      and row["ar"] == int(ar_on)
                      and row["texts"].get(obj + 0x40) == (control.off if start else control.on)[1],
                      f"{control.caption[1]} 独立切换 {start} → {1-start}")
        prefs.verify_storage(spec, payload, check)
        shoot_touch.verify(spec, payload, labels, check)
    rk = run_menu_click(0x2003C100, init_key=0)
    ro_on = run_menu_click(want_opt_row, init_opt=0)
    ro_off = run_menu_click(want_opt_row, init_opt=1)
    rfact = run_menu_click(0x2003C555, init_key=0, init_opt=0)
    ar_clk_ok = True
    if ar_on:
        rar = run_menu_click(0x2003C200, init_key=0, init_ar=0, atk=1)
        ar_clk_ok = (rar["ar"] == 1 and rar["key"] == 1 and rar["atk"] == 0
                     and rar["prev_id"] == 0xFF and rar["save"] == 1
                     and rar["texts"].get(0x2003C140) == "已保护"
                     and rar["texts"].get(0x2003C240) == "开")
    check(rk["key"] == 1 and rk["prev_id"] == 0xFF and rk["save"] == 1 and ar_clk_ok
          and rk["texts"].get(0x2003C140) == "开"
          and ro_on["texts"].get(want_opt_row + 0x40) == "开" and ro_off["texts"].get(want_opt_row + 0x40) == "关"
          and ro_on["opt"] == 1 and ro_on["save"] == 1 and ro_on["ph_set"] == 0 and ro_on["opt_ram"] == 0 and "hide" in ro_on["ph_act"]
          and ro_off["opt"] == 0 and "show" in ro_off["ph_act"]
          and rfact["pc"] == ext.menu_click_hook_va + 6,
          "设置菜单点击验证: 密钥翻转%s + 光控隐藏与恢复(S1/S2归零) + 其他行正常响应"
          % (" + 抗重放联动密钥" if ar_on else ""))
    if ar_on:
        ack = run_menu_click(key_row_ptr, init_key=1, init_ar=1, atk=1)
        check(ack["atk"] == 0 and ack["key"] == ack["ar"] == 1 and ack["save"] == 0
              and ack["texts"].get(key_row_ptr + 0x40) == "已保护",
              "设置中点密钥只确认当前告警，保留密钥和抗重放")
        paused = run_menu_click(key_row_ptr, init_key=1, init_ar=1)
        check(not paused["key"] and paused["ar"] and paused["texts"].get(ar_row_ptr + 0x40) == "已暂停",
              "密钥关闭时抗重放显示已暂停，保留开关偏好")
    if gr_menu and touch:
        row = gr_rows[v100s_gr_menu.MODE]
        modes = [run_menu_click(row, mode=0xA0 + n) for n in range(3)]
        check([x["mode"] for x in modes] == [0xA1, 0xA2, 0xA0]
              and [x["texts"].get(row + 0x40) for x in modes] == ["手动", "频闪", "TTL"]
              and all(x["save"] == 1 and not x["led"] for x in modes),
              "V100 Gr 本机闪光菜单循环切换 TTL/M/RPT，保留高位")
    if gr_menu and led_fl:
        row = gr_rows[v100s_gr_menu.LED]
        led = run_menu_click(row, mode=1)
        check(led["led"] == 1 and led["mode"] == 1 and led["texts"].get(row + 0x40) == "开",
              "V100 Gr LED 闪光菜单独立开关")

    # 10) 2.4G RF 0xA9 接收引闪 RX (1/1024..1/1..1.1/1=0xFE) 与主控发射 TX 0xFE
    def run_rf_rx(code: int, init_od: int = 0) -> dict:
        u = _uc_create(spec, payload)
        u.mem_write(ext.ext_sram, bytes([init_od, 0, 0, EXT_INIT_MAGIC]))
        u.mem_write(ext.cur_grp_ram, b"\x01")
        u.mem_write(ext.m_arr_ram, b"\x20" * 6)
        u.mem_write(ext.prev_m_arr_ram, b"\x00" * 6)
        u.reg_write(UC_ARM_REG_R2, code)
        u.emu_start(ext.rf_rx_m_va | 1, ext.rf_rx_m_done_va, 0, 2000)
        return {
            "pwr": u.mem_read(ext.m_arr_ram + 1, 1)[0],
            "od": u.mem_read(ext.ext_sram, 1)[0],
            "prev": bytes(u.mem_read(ext.prev_m_arr_ram, 6)),
        }

    rx_1024 = run_rf_rx(0x64, 0)
    rx_fe = run_rf_rx(0xFE, 0)
    rx_clr = run_rf_rx(0x32, 1)
    want_max = 0x64 if (u1024 or ext.thiery_unpack_va) else 0x50
    rx_ok = (all(run_rf_rx(code, int(od11))["pwr"] == 0xFF for code in (101, 173, 253, 255))
             and (od11 or rx_fe["pwr"] == 0xFF) and rx_1024["pwr"] == want_max and rx_1024["od"] == 0
             and (not od11 or (rx_fe["pwr"] == 0 and rx_fe["od"] == 1 and rx_fe["prev"] == b"\xfe" * 6
                               and rx_clr["pwr"] == 0x32 and rx_clr["od"] == 0 and rx_clr["prev"] == b"\xfe" * 6)))
    tx_ok = True
    if od11:
        for od_t, want_b in ((1, 0xFE if ext.is_v100 else 0), (0, 0x00)):
            utx = _uc_create(spec, payload, extra_stubs=[ext.rf_tx_send_va])
            utx.mem_write(ext.ext_sram, bytes([od_t, 0, 0, EXT_INIT_MAGIC]))
            utx.mem_write(0x20039200, bytes([0xA9, 0x0A, 0xBC, 0x00]))
            utx.reg_write(UC_ARM_REG_R1, 0xBC)
            utx.reg_write(UC_ARM_REG_R2, 0x00)
            utx.reg_write(UC_ARM_REG_R3, 0x20039200)
            utx.emu_start(ext.rf_tx_a9_tail_va | 1, ext.rf_tx_send_va, 0, 500)
            if utx.mem_read(0x20039203, 1)[0] != want_b:
                tx_ok = False
    check(rx_ok and tx_ok,
          "2.4G RF 0xA9 收发对齐: RX 0x64->%#x, RX 0xFE->(pwr=%d,OD=%d,强刷), TX 远程手动档隔离 (%s)"
          % (rx_1024["pwr"], rx_fe["pwr"], rx_fe["od"], "OK" if tx_ok else "FAIL"))

    # 11) 16 组拓展（A..F=0x0A..0x0F, 0..9=0x00..0x09）：4x4 选择器 + 点击 + 徽章 + 开机恢复 + 按键循环
    if not ext.skip_16grp:
        grp_stubs = [
            ext.lv_is_valid, ext.lv_lbl_create, ext.lv_set_text, ext.lv_set_text_fmt,
            ext.lv_set_pos, ext.lv_set_size, ext.lv_bg_color, ext.lv_bg_opa,
            ext.lv_text_color, ext.lv_text_font, ext.lv_radius, ext.lv_border_w_va,
            ext.lv_add_flag, ext.lv_add_event_cb, ext.lv_align_va,
        ]
        u_gp = _uc_create(spec, payload, extra_stubs=grp_stubs)
        u_gp.mem_write(ext.grp_ui_struct_ram + 0x84, struct.pack("<I", 0x2003D000))
        u_gp.reg_write(UC_ARM_REG_R6, ext.grp_ui_struct_ram)
        gp_chars: list[str] = []
        gp_pos: list[tuple[int, int]] = []
        gp_oid = [0x2003D100]

        def hk_gp(_uc, addr, _sz, _u):
            if addr == ext.lv_lbl_create:
                oid = gp_oid[0]
                gp_oid[0] += 0x10
                _uc.reg_write(UC_ARM_REG_R0, oid)
            elif addr == ext.lv_set_pos:
                gp_pos.append((_uc.reg_read(UC_ARM_REG_R1), _uc.reg_read(UC_ARM_REG_R2)))
            elif addr == ext.lv_set_text_fmt:
                gp_chars.append(chr(_uc.reg_read(UC_ARM_REG_R2) & 0xFF))

        u_gp.hook_add(UC_HOOK_CODE, hk_gp)
        u_gp.emu_start(ext.grp_picker_loop_va | 1, ext.grp_picker_resume_va, 0, 20000)
        max_x = max(p[0] for p in gp_pos) + (104 if ext.is_v100 else 70)
        max_y = max(p[1] for p in gp_pos) + (50 if ext.is_v100 else 40)
        scr_w, scr_h = (480, 320) if ext.is_v100 else (320, 240)
        picker_ok = ("".join(gp_chars) == "ABCDEF0123456789" and max_x <= scr_w and max_y <= scr_h)

        # 点击组 F (idx=5 -> wire=0x0F), 组 0 (idx=6 -> wire=0x00), 组 9 (idx=15 -> wire=0x09)
        cb_ok = True
        for click_idx, want_wire, want_cur in (
            (0, 0x0A, ext.grp_cur_base),
            (4, 0x0E, 4 + ext.grp_cur_base),
            (5, 0x0F, ext.grp_cur_base),
            (6, 0x00, ext.grp_cur_base),
            (15, 0x09, ext.grp_cur_base),
        ):
            btn_ptr = struct.unpack_from("<I", u_gp.mem_read(ext.ext_sram + 0x40 + click_idx * 4, 4), 0)[0]
            ucb = _uc_create(spec, payload)
            ucb.mem_write(ext.ext_sram + 0x40, bytes(u_gp.mem_read(ext.ext_sram + 0x40, 64)))
            ucb.reg_write(UC_ARM_REG_R4, btn_ptr)
            ucb.emu_start(ext.grp_picker_cb_hook_va | 1, ext.grp_picker_cb_resume_va, 0, 2000)
            if not (ucb.reg_read(UC_ARM_REG_R0) == want_wire
                    and ucb.reg_read(UC_ARM_REG_R5) == ext.grp_ui_struct_ram
                    and ucb.reg_read(UC_ARM_REG_R6) == 0
                    and ucb.mem_read(ext.rf_rx_grp_ram, 1)[0] == want_wire
                    and ucb.mem_read(spec.settings_base + ext.grp_set_off, 1)[0] == want_wire
                    and ucb.mem_read(ext.cur_grp_ram, 1)[0] == want_cur):
                cb_ok = False

        # 实体按键循环：0x0E(E)->0x0F(F)->0x00(0) 与 0x09(9)->0x0A(A) + 开机恢复 0x0F/0x00
        btn_seq_ok = True
        for w_in, w_out in ((0x0E, 0x0F), (0x0F, 0x00), (0x00, 0x01), (0x09, 0x0A)):
            ubt = _uc_create(spec, payload)
            ubt.mem_write(ext.rf_rx_grp_ram, bytes([w_in]))
            ubt.emu_start(ext.btn_grp_start_va | 1, ext.btn_grp_end_va, 0, 500)
            if ubt.mem_read(ext.rf_rx_grp_ram, 1)[0] != w_out:
                btn_seq_ok = False
        boot_ok = True
        for w_boot in (0x00, 0x09, 0x0A, 0x0F):
            ubo = _uc_create(spec, payload)
            ubo.mem_write(spec.settings_base + ext.grp_set_off, bytes([w_boot]))
            ubo.emu_start(ext.boot_grp_va | 1, ext.boot_grp_resume_va, 0, 500)
            if ubo.mem_read(ext.rf_rx_grp_ram, 1)[0] != w_boot:
                boot_ok = False
        badge_font_ok = (struct.unpack_from("<I", payload, _off(ext.grp_badge_font_lit))[0] == ext.menu_font)
        check(picker_ok and cb_ok and btn_seq_ok and boot_ok and badge_font_ok,
              "16 组全链路 Unicorn 验证: 4x4(%s, <=%dx%d) + 点击映射 + 按键循环 + 开机持久化 + 字库替换"
              % ("".join(gp_chars), scr_w, scr_h))

    # 12) 三层抗重放（抗重放 UI 零豆腐块 + 顶栏 AR/ATK 告警消警 + SPECK/CC2500 全闭环）
    if ar_on:
        assert ext.ar is not None
        width_cn = _uc_measure_text_width(spec, payload, ar_font, "抗重放")
        bitmap_fn = struct.unpack_from("<I", payload, _off(ar_font) + 4)[0]
        u_font = _uc_create(spec, payload)
        font_off = _off(ext.menu_font)
        if ext.is_v100:
            font_end = ar_font + len(build_ar_title_font(ar_font, payload[font_off:font_off + 12]))
        else:
            font_end = ar_font + len(v100_menu.fonts(ext, payload, False)[0][2])
        bitmaps = set()
        for ch in "抗重放":
            u_font.reg_write(UC_ARM_REG_R0, ar_font)
            u_font.reg_write(UC_ARM_REG_R1, ord(ch))
            u_font.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            u_font.emu_start(bitmap_fn | 1, UC_SENTINEL, 0, 5000)
            ptr = u_font.reg_read(UC_ARM_REG_R0)
            if ar_font < ptr <= font_end - 32 and any(u_font.mem_read(ptr, 32)):
                bitmaps.add(ptr)
        check(len(bitmaps) == 3 and 0 < width_cn <= ext.menu_row_w - 100,
              "抗重放中文标题实测 %d px，独立非空位图 %d/3" % (width_cn, len(bitmaps)))
        miss_ar_ui = _uc_check_font_glyphs(spec, payload, ext.ui_font, "ARATKKEY")
        miss_ar_menu = _uc_check_font_glyphs(spec, payload, ext.menu_font, "Anti-ReplayON+AROFF")
        w_ar_row = _uc_measure_text_width(spec, payload, ext.menu_font, "Anti-Replay")
        w_off_val = _uc_measure_text_width(spec, payload, ext.menu_font, "OFF")
        w_atk_pill = _uc_measure_text_width(spec, payload, ext.ui_font, "ATK")
        row_x0 = 56 if ext.is_v100 else 44
        row_w = 320 if ext.is_v100 else 240
        pill_w = 54 if ext.is_v100 else 46
        check(not miss_ar_ui and not miss_ar_menu
              and (row_x0 + w_ar_row + w_off_val + 12 <= row_w) and (w_atk_pill <= pill_w),
              "AR 字库与防裁剪校验: 0 缺字, Anti-Replay=%dpx(+OFF=%dpx<=%dpx), ATK=%dpx<=%dpx"
              % (w_ar_row, w_off_val, row_w - row_x0, w_atk_pill, pill_w))
        if (ui or touch) and not gr_menu:
            ar_ui_stubs = [
                ext.lv_is_valid, ext.lv_set_text, ext.lv_bg_color, ext.lv_text_color,
                ext.lv_add_flag, ext.lv_clear_flag, ext.lv_event_get_code,
            ]
            # 验证顶栏 AR 青底徽章 + ATK 红底告警 + 点按消警不误关 KEY
            def run_ar_badge(k_v: int, ar_v: int, atk_v: int) -> tuple[str, int]:
                u = _uc_create(spec, payload, extra_stubs=ar_ui_stubs)
                u.mem_write(ext.ext_sram, struct.pack("<BBBBIII", 0, 0, 0, EXT_INIT_MAGIC, 0x2003A001, 0, 0))
                u.mem_write(ext.ext_sram + 0x10, bytes([k_v, 0, 0, PERSIST_MAGIC]))
                u.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([ar_v, atk_v, 0, 0]))
                got_t, got_bg = [""], [0]

                def hk(_uc, addr, _sz, _u):
                    if addr == UC_SENTINEL:
                        _uc.emu_stop()
                    elif addr == ext.lv_is_valid:
                        _uc.reg_write(UC_ARM_REG_R0, 1)
                    elif addr == ext.lv_set_text and _uc.reg_read(UC_ARM_REG_R0) == 0x2003A001:
                        got_t[0] = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                    elif addr == ext.lv_bg_color and _uc.reg_read(UC_ARM_REG_R0) == 0x2003A001:
                        got_bg[0] = _uc.reg_read(UC_ARM_REG_R1) & 0xFFFF

                u.hook_add(UC_HOOK_CODE, hk)
                u.emu_start(labels["update_badges"] | 1, 0, 0, 6000)
                return got_t[0], got_bg[0]

            b_ar = run_ar_badge(1, 1, 0)
            b_atk = run_ar_badge(1, 1, 1)
            atk_clr_ok = True
            if touch:
                u_ac = _uc_create(spec, payload, extra_stubs=ar_ui_stubs)
                u_ac.mem_write(ext.ext_sram, struct.pack("<BBBBIII", 0, 0, 0, EXT_INIT_MAGIC, 0x2003A001, 0, 0))
                u_ac.mem_write(ext.ext_sram + 0x10, bytes([1, 0, 0, PERSIST_MAGIC]))
                u_ac.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([1, 1, 0, 0]))

                def hk_ac(_uc, addr, _sz, _u):
                    if addr == UC_SENTINEL:
                        _uc.emu_stop()
                    elif addr == ext.lv_event_get_code:
                        _uc.reg_write(UC_ARM_REG_R0, 4)
                    elif addr == ext.lv_is_valid:
                        _uc.reg_write(UC_ARM_REG_R0, 1)

                u_ac.hook_add(UC_HOOK_CODE, hk_ac)
                u_ac.emu_start(labels["cb_key_click"] | 1, 0, 0, 6000)
                atk_clr_ok = (u_ac.mem_read(ext.ext_sram + AR_OFF_ATK, 1)[0] == 0
                              and u_ac.mem_read(ext.ext_sram + 0x10, 1)[0] == 1)
            check(b_ar == ("防护" if ext.is_v100 else "AR", COL_CYAN)
                  and b_atk == ("告警" if ext.is_v100 else "ATK", COL_RED) and atk_clr_ok,
                  "AR 顶栏状态徽章: AR=%r, ATK告警=%r, 点按消警保留KEY=%s" % (b_ar, b_atk, atk_clr_ok))
        _verify_ar_core(spec, payload, key, ext.ext_sram, ext.ar, labels, check, is_lux=False, tx_id=int(opts["tx_id"]))

    # 12) Sony MI 热靴防越界钳位 + 回波保护 Unicorn 真机器码全路径验证
    sg = ext.sony_guard
    if sg is not None:
        from unicorn.arm_const import UC_ARM_REG_R8, UC_ARM_REG_SP

        def run_sony_tx(pkt_in: bytes, rf_cfg: int, mode_b: int) -> bytes:
            u = _uc_create(spec, payload)
            pkt_sp = UC_STACK - 0x40
            u.mem_write(pkt_sp, pkt_in)
            u.mem_write(spec.rf_cfg_base, bytes([rf_cfg]))
            u.mem_write(ext.mode_byte_ram, bytes([mode_b]))
            u.reg_write(UC_ARM_REG_SP, pkt_sp)
            u.reg_write(UC_ARM_REG_R8, pkt_sp)
            # 运行 TX 钳位钩子 + 紧随其后的原版 0xD1 累加校验循环（到 cmp r0,#0x17 后的 bl 发送前）
            u.emu_start(sg.tx_d1_va | 1, sg.tx_d1_va + 0x1E, 0, 1000)
            return bytes(u.mem_read(pkt_sp, 24))

        # 12a) 机顶单灯 M (rf_cfg=0, mode=1): 0x5A / 0x64 / 0xFF 均钳位为 0x50，0x32 保持原值，且校验和合法
        tx_m_ok = True
        for m_in, m_exp in ((0x00, 0x00), (0x32, 0x32), (0x50, 0x50), (0x5A, 0x50), (0x64, 0x50), (0xFF, 0x50)):
            p = bytearray(24)
            p[0x0A] = 0x64
            p[0x0D] = 0       # 故意置 grp0.mode=0 (TTL)，验证机顶单灯 M 仍按 mode_byte 精准钳位
            p[0x0E] = m_in
            out = run_sony_tx(bytes(p), rf_cfg=0, mode_b=1)
            want_chk = (0xD1 + sum(out[:23])) & 0xFF
            if out[0x0A] != 0x50 or out[0x0E] != m_exp or out[0x17] != want_chk:
                tx_m_ok = False
        # 12b) 机顶单灯 TTL (rf_cfg=0, mode=0): FEC 字节 0x85 绝不误钳位
        p_ttl = bytearray(24)
        p_ttl[0x0D] = 0
        p_ttl[0x0E] = 0x85
        out_ttl = run_sony_tx(bytes(p_ttl), rf_cfg=0, mode_b=0)
        ttl_ok = (out_ttl[0x0E] == 0x85 and out_ttl[0x17] == ((0xD1 + sum(out_ttl[:23])) & 0xFF))
        # 12c) 无线主控 Master (rf_cfg=3): 混合 TTL(0x85) + M 1/1024(0x64) + M 1/512(0x5A) + M 1/32(0x32) + OFF(0xFF)
        p_wl = bytearray(24)
        p_wl[0x0A] = 0x64
        p_wl[0x0D:0x17] = bytes([0, 0x85, 1, 0x64, 1, 0x5A, 1, 0x32, 2, 0xFF])
        out_wl = run_sony_tx(bytes(p_wl), rf_cfg=3, mode_b=1)
        wl_ok = (
            out_wl[0x0A] == 0x50
            and out_wl[0x0E] == 0x85
            and out_wl[0x10] == 0x50
            and out_wl[0x12] == 0x50
            and out_wl[0x14] == 0x32
            and out_wl[0x16] == 0xFF
            and out_wl[0x17] == ((0xD1 + sum(out_wl[:23])) & 0xFF)
        )
        check(tx_m_ok and ttl_ok and wl_ok,
              "Sony MI 热靴 SPI3 TX 钳位: 机顶M(0x5A/0x64/0xFF->0x50)=%s, TTL FEC保留=%s, 主控多组=%s (校验和合法)"
              % (tx_m_ok, ttl_ok, wl_ok))

        # 12d) RX 单灯/GrpA M 回波保护：0x50 保持本机 0x64/0x5A/0x53，0x32 机身调亮立刻生效，0x46->0x50 机身调暗生效
        rx_m_cases = [
            (0x50, 0x64, 0x64),
            (0x50, 0x5A, 0x5A),
            (0x50, 0x53, 0x53),
            (0x32, 0x64, 0x32),
            (0x50, 0x46, 0x50),
        ]
        rx_m_ok = True
        for rx_v, loc_v, exp_v in rx_m_cases:
            u = _uc_create(spec, payload)
            u.mem_write(ext.m_arr_ram, bytes([loc_v]))
            u.reg_write(UC_ARM_REG_R0, rx_v)
            u.reg_write(UC_ARM_REG_R3, ext.m_arr_ram)
            u.emu_start(sg.rx_m_store_va | 1, sg.rx_m_done_va, 0, 500)
            if u.mem_read(ext.m_arr_ram, 1)[0] != exp_v:
                rx_m_ok = False

        # 12e) RX 主控无线分组 A..E 回波保护
        rx_grp_ok = True
        for rx_v, loc_v, exp_v in ((0x50, 0x64, 0x64), (0x50, 0x5A, 0x5A), (0x32, 0x64, 0x32), (0xFF, 0x64, 0x64)):
            u = _uc_create(spec, payload)
            grp_base = 0x20039400
            g_idx = 2
            u.mem_write(ext.m_arr_ram + g_idx, bytes([loc_v]))
            u.mem_write(grp_base + 6 * g_idx + 1, bytes([0x50]))
            u.reg_write(UC_ARM_REG_R0, 3 * g_idx)
            u.reg_write(UC_ARM_REG_R1, rx_v)
            u.reg_write(UC_ARM_REG_R3, g_idx)
            u.reg_write(UC_ARM_REG_R4, grp_base)
            u.emu_start(sg.rx_grp_va | 1, sg.rx_grp_va + len(sg.rx_grp_orig), 0, 500)
            if u.mem_read(grp_base + 6 * g_idx + 1, 1)[0] != exp_v:
                rx_grp_ok = False

        # 12f) RX Multi 回波保护
        rx_mul_ok = True
        for rx_v, loc_v, exp_v in ((0x50, 0x64, 0x64), (0x50, 0x5A, 0x5A), (0x3C, 0x64, 0x3C), (0x50, 0x46, 0x50), (0x10, 0x30, 0x14)):
            u = _uc_create(spec, payload)
            rx_buf = 0x20039500
            st_buf = 0x20039540
            u.mem_write(rx_buf + 0x0A, bytes([rx_v]))
            u.mem_write(ext.multi_arr_ram, bytes([loc_v]))
            u.reg_write(UC_ARM_REG_R7, rx_buf)
            u.reg_write(UC_ARM_REG_R5, st_buf)
            u.emu_start(sg.rx_multi_va | 1, sg.rx_multi_va + 22, 0, 500)
            if u.mem_read(st_buf + 0x0F, 1)[0] != exp_v:
                rx_mul_ok = False

        check(rx_m_ok and rx_grp_ok and rx_mul_ok,
              "Sony RX 回波保护: 单灯M=%s, 主控分组A..E=%s, Multi=%s (0x50 保持 1/512..1/1024 且机身调亮生效)"
              % (rx_m_ok, rx_grp_ok, rx_mul_ok))


def _verify_luxmaster_ext(
    spec: FamilySpec,
    payload: bytes,
    key: int,
    opts: dict,
    labels: dict[str, int],
    check,
) -> None:
    """对 Lux Master V1.02 所有启用增强选项执行 Unicorn 真机指令级验证。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_R12,
    )

    ext = spec.ext_lm
    assert ext is not None
    u1024 = bool(opts.get("unlock_1024", False))
    od11 = bool(opts.get("overdrive_11", False))
    ui = bool(opts.get("ui_redesign", False))
    ar_on = bool(opts.get("anti_replay", False)) and (ext.ar is not None)

    # 1) 冷启动 SRAM 守卫（保留 PERSIST_MAGIC=0x5A 下的 KEY_FLAG）
    uc = _uc_create(spec, payload)
    uc.mem_write(ext.ext_sram, bytes([0xFF, 0xFF, 0xFF, 0x11, 0xAA, 0xBB, 0xCC, 0xDD]))
    uc.mem_write(ext.ext_sram + 0x10, bytes([1, 0, 0, PERSIST_MAGIC]))
    uc.emu_start(labels["ext_ensure_init"] | 1, UC_SENTINEL, 0, 2000)
    check(bytes(uc.mem_read(ext.ext_sram, 8)) == bytes([0, 0, 0, EXT_INIT_MAGIC, 0, 0, 0, 0])
          and uc.mem_read(ext.ext_sram + 0x10, 1)[0] == 1,
          "LM 冷启动 ext_sram 脏值自动清零 + MAGIC=0xA5 且保留已解包 KEY_FLAG")

    # 2) m_lookup / multi_lookup / enc_inc / enc_dec / vcomp
    if u1024 or od11:
        def run_lm_lookup(pwr: int, od_in: int = 0, path2: bool = False) -> int:
            u = _uc_create(spec, payload)
            u.mem_write(ext.ext_sram, bytes([od_in, 0, 0, EXT_INIT_MAGIC]))
            u.mem_write(ext.cur_grp_ram, b"\x00")
            u.mem_write(ext.m_arr_ram, bytes([pwr & 0xFF]))
            u.mem_write(ext.mode_byte_ram, b"\x00")
            u.mem_write(spec.settings_base + 6, bytes([1 if path2 else 0]))
            u.emu_start(ext.m_lookup_va | 1, UC_SENTINEL, 0, 3000)
            return u.reg_read(UC_ARM_REG_R0)

        def run_lm_enc(is_dec: bool, cur_pwr: int, od_in: int = 0, step_val: int = 1, multi: bool = False) -> tuple[int, int]:
            u = _uc_create(spec, payload)
            u.mem_write(ext.ext_sram, bytes([od_in, 0, 0, EXT_INIT_MAGIC]))
            if multi:
                u.mem_write(ext.multi_arr_ram, bytes([cur_pwr & 0xFF]))
            else:
                u.mem_write(ext.m_arr_ram, bytes([cur_pwr & 0xFF]))
            # [0x20000164]: +0=page(2=M, 3=Multi), +1=subitem(0=pwr), +6=mode_byte(0=M, 1=Multi), +0xf=dec_step, +0x10=inc_step, +0x13=cur_grp(0), +0x16=step_mode(0)
            base_s = 0x20000164
            u.mem_write(base_s + 0x00, bytes([3 if multi else 2]))
            u.mem_write(base_s + 0x01, b"\x00")
            u.mem_write(base_s + 0x06, bytes([1 if multi else 0]))
            u.mem_write(base_s + 0x0F, bytes([step_val]))
            u.mem_write(base_s + 0x10, bytes([step_val]))
            u.mem_write(base_s + 0x13, b"\x00")
            u.mem_write(base_s + 0x16, b"\x00\x00")
            fn = ext.enc_dec_va if is_dec else ext.enc_inc_va
            u.emu_start(fn | 1, UC_SENTINEL, 0, 3000)
            arr_addr = ext.multi_arr_ram if multi else ext.m_arr_ram
            return u.mem_read(arr_addr, 1)[0], u.mem_read(ext.ext_sram, 1)[0]

        if u1024:
            p1 = run_lm_lookup(0x00, 0, False)
            p256 = run_lm_lookup(0x50, 0, False)
            p512 = run_lm_lookup(0x5A, 0, False)
            p1024 = run_lm_lookup(0x64, 0, False)
            p_oob = run_lm_lookup(0xFF, 0, False)
            t2_1 = run_lm_lookup(0x00, 0, True)
            t2_1024 = run_lm_lookup(0x64, 0, True)
            check(p1 == 3500 and p256 == 40 and p512 == 28 and p1024 == 20 and p_oob == 20
                  and t2_1 == 4500 and t2_1024 == 24,
                  "LM m_lookup 双表安全单调: P1(3500..40..28..20µs), P2(4500..24µs), OOB=20µs")

            # enc_inc M 降档至 0x64 + Multi 1/256 ↔ 1/512 ↔ 1/1024
            p_dn1, _ = run_lm_enc(False, 0x50, 0, step_val=1)
            p_dn2, _ = run_lm_enc(False, 0x64, 0, step_val=1)
            m_dn1, _ = run_lm_enc(False, 0x50, 0, multi=True)
            m_dn2, _ = run_lm_enc(False, 0x5A, 0, multi=True)
            m_up1, _ = run_lm_enc(True, 0x64, 0, multi=True)
            check(p_dn1 == 0x51 and p_dn2 == 0x64 and m_dn1 == 0x5A and m_dn2 == 0x64 and m_up1 == 0x5A,
                  "LM enc M/Multi 降档至 1/1024: M(0x50->%#x,0x64->%#x) Multi(0x50->%#x->%#x->%#x)"
                  % (p_dn1, p_dn2, m_dn1, m_dn2, m_up1))

            # multi_lookup 1/1024
            u_m = _uc_create(spec, payload)
            u_m.mem_write(ext.cur_grp_ram, b"\x00")
            u_m.mem_write(ext.multi_arr_ram, bytes([0x64]))
            u_m.emu_start(ext.multi_lookup_va | 1, UC_SENTINEL, 0, 2000)
            check(u_m.reg_read(UC_ARM_REG_R0) == 20, "LM multi_lookup(1/1024) = 20µs")

        if od11:
            # 严格三态不跳档：1/2+0.9 (1,0) ↔ 1/1 (0,0) ↔ 1.1/1 (0,1)
            a_st = run_lm_enc(True, 1, 0, 1)    # 1/2+0.9 + UP -> (0, 0) 1/1
            b_st = run_lm_enc(True, 0, 0, 1)    # 1/1 + UP -> (0, 1) 1.1/1
            c_st = run_lm_enc(True, 0, 1, 1)    # 1.1/1 + UP -> (0, 1)
            d_st = run_lm_enc(False, 0, 1, 1)   # 1.1/1 + DN -> (0, 0) 1/1
            e_st = run_lm_enc(False, 0, 0, 1)   # 1/1 + DN -> (1, 0) 1/2+0.9
            check(a_st == (0, 0) and b_st == (0, 1) and c_st == (0, 1)
                  and d_st == (0, 0) and e_st == (1, 0),
                  "LM OD11 状态机不跳档: 1/2+0.9->(0,0)->(0,1)->(0,0)->(1,0) 全通过")

            check(run_lm_lookup(0, 0, False) == 3500 and run_lm_lookup(0, 1, False) == OD11_PULSE_LM_1
                  and run_lm_lookup(0, 0, True) == 4500 and run_lm_lookup(0, 1, True) == OD11_PULSE_LM_2,
                  "LM OD11 脉宽: P1 3500->5600µs, P2 4500->7200µs（零升压）")

            def run_lm_vcomp(od_in: int, pulse_in: int) -> int:
                u = _uc_create(spec, payload)
                u.mem_write(ext.ext_sram, bytes([od_in, 0, 0, EXT_INIT_MAGIC]))
                u.reg_write(UC_ARM_REG_R0, pulse_in)
                u.emu_start(ext.vcomp_va | 1, UC_SENTINEL, 0, 300)
                return u.reg_read(UC_ARM_REG_R0)

            check(run_lm_vcomp(0, 6800) == 5500 and run_lm_vcomp(1, 6800) == 6800
                  and run_lm_vcomp(1, 9000) == OD11_VCOMP_CAP,
                  "LM vcomp 上限: OD=0 钳位 5500µs, OD=1 放宽至 7200µs")

    # 3) M_render & Multi_render 验证 + 圆屏 1/1024 动态缩字像素宽验证
    if u1024:
        def run_lm_mr(pwr: int, dec_mode: int = 0) -> tuple[int, int, int, int]:
            u = _uc_create(spec, payload, extra_stubs=[ext.lv_is_valid, ext.lv_text_font])
            u.mem_write(ext.dec_mode_ram, bytes([dec_mode]))
            rec = {"font": 0}

            def hk(_uc, addr, _sz, _u):
                if addr == ext.lv_is_valid:
                    _uc.reg_write(UC_ARM_REG_R0, 1)
                elif addr == ext.lv_text_font:
                    rec["font"] = _uc.reg_read(UC_ARM_REG_R1)

            u.hook_add(UC_HOOK_CODE, hk)
            u.reg_write(UC_ARM_REG_R0, 0x20031111)
            u.reg_write(UC_ARM_REG_R2, pwr)
            u.emu_start(ext.m_render_rsb50_va | 1, ext.m_render_post_tbb_va, 0, 1000)
            den = struct.unpack_from("<H", u.mem_read(ext.disp_state_ram + 2, 2), 0)[0]
            rem = u.mem_read(ext.disp_state_ram, 1)[0]
            return den, rem, u.reg_read(UC_ARM_REG_R12), rec["font"]

        r512 = run_lm_mr(0x5A)
        r1024 = run_lm_mr(0x64)
        r1 = run_lm_mr(0x00)
        w_lm1024 = _uc_measure_text_width(spec, payload, ext.denom_1024_font, "1024")
        w_lm256 = _uc_measure_text_width(spec, payload, ext.main_frac_font, "256")
        check(r1 == (1, 0, 0xCCCCCCCD, ext.main_frac_font)
              and r512 == (512, 0, 0xCCCCCCCD, ext.main_frac_font)
              and r1024 == (1024, 0, 0xCCCCCCCD, ext.denom_1024_font)
              and 0 < w_lm1024 <= w_lm256,
              "LM M_render 分母/余数+IP+圆屏缩字: 1/1024切42px(w=%dpx<=原256=%dpx, 184<=222px圆弦)"
              % (w_lm1024, w_lm256))

        u_mu = _uc_create(spec, payload, extra_stubs=[ext.lv_is_valid, ext.lv_text_font])
        u_mu.mem_write(ext.dec_mode_ram, b"\x00")
        mu_f = [0]

        def hk_mu(_uc, addr, _sz, _u):
            if addr == ext.lv_is_valid:
                _uc.reg_write(UC_ARM_REG_R0, 1)
            elif addr == ext.lv_text_font:
                mu_f[0] = _uc.reg_read(UC_ARM_REG_R1)

        u_mu.hook_add(UC_HOOK_CODE, hk_mu)
        u_mu.reg_write(UC_ARM_REG_R0, 0x20031111)
        u_mu.reg_write(UC_ARM_REG_R2, 0x64)
        u_mu.emu_start(ext.multi_render_rsb50_va | 1, ext.multi_render_post_tbb_va, 0, 1000)
        mu_den = struct.unpack_from("<H", u_mu.mem_read(ext.disp_state_ram + 4, 2), 0)[0]
        check(mu_den == 1024 and mu_f[0] == ext.denom_1024_font,
              "LM Multi_render(0x64) 分母=%d 且切换42px紧凑字库 (w=%dpx)" % (mu_den, w_lm1024))

    if od11:
        def run_lm_num1(od_in: int, den: int, rem: int) -> str:
            u = _uc_create(spec, payload, extra_stubs=[ext.lv_set_text])
            u.mem_write(ext.ext_sram, bytes([od_in, 0, 0, EXT_INIT_MAGIC]))
            u.mem_write(ext.disp_state_ram, struct.pack("<BBH", rem, 0, den))
            u.mem_write(0x20031200, struct.pack("<I", 0x20031300))
            rec = {"text": ""}

            def hk(_uc, addr, _sz, _u):
                if addr == ext.lv_set_text:
                    rec["text"] = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))

            u.hook_add(UC_HOOK_CODE, hk)
            u.reg_write(UC_ARM_REG_R4, ext.disp_state_ram)
            u.reg_write(UC_ARM_REG_R6, 0x20031200)
            u.emu_start(ext.m_render_set1_va | 1, ext.m_render_set1_va + 8, 0, 300)
            return rec["text"]

        check(run_lm_num1(0, 1, 0) == "   1/" and run_lm_num1(1, 1, 0) == " 1.1/",
              "LM M_render 前缀: OD=0->'   1/', OD=1->' 1.1/'")

        def run_lm_dec10(od_in: int) -> str:
            u = _uc_create(spec, payload, extra_stubs=[ext.lv_set_text, ext.lv_set_text_fmt])
            u.mem_write(ext.ext_sram, bytes([od_in, 0, 0, EXT_INIT_MAGIC]))
            rec = {"text": ""}

            def hk(_uc, addr, _sz, _u):
                if addr == ext.lv_set_text:
                    rec["text"] = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                elif addr == ext.lv_set_text_fmt:
                    fmt = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                    rec["text"] = fmt % _uc.reg_read(UC_ARM_REG_R2)

            u.hook_add(UC_HOOK_CODE, hk)
            u.reg_write(UC_ARM_REG_R0, 0x20031300)
            u.reg_write(UC_ARM_REG_R2, 10)
            u.emu_start(ext.m_render_dec10_va | 1, ext.m_render_dec10_va + 6, 0, 300)
            return rec["text"]

        check(run_lm_dec10(0) == "10" and run_lm_dec10(1) == "11.0",
              "LM M_render 小数模式: OD=0->'10', OD=1->'11.0'")

    # 字库零豆腐块校验（包含 ui_font、main_frac_font、grp_font_new、ver_font）
    miss_ui = _uc_check_font_glyphs(spec, payload, ext.ui_font, "KEYONOFF")
    miss_mf = _uc_check_font_glyphs(spec, payload, ext.main_frac_font, " 0123456789./")
    miss_gp = _uc_check_font_glyphs(spec, payload, ext.grp_font_new, "0123456789ABCDEF")
    miss_vr = _uc_check_font_glyphs(spec, payload, ext.ver_font, "V9.1.2")
    check(not miss_ui and not miss_mf and not miss_gp and not miss_vr,
          "LM LVGL 字库零豆腐块校验: ui=%r main_frac=%r grp=%r ver=%r"
          % (miss_ui, miss_mf, miss_gp, miss_vr))
    rad_lm = payload[_off(ext.lv_radius):_off(ext.lv_radius) + 6]
    check(rad_lm == bytes.fromhex("13460a460b21"),
          "LM LVGL 样式函数机器码守卫: lv_radius(0x%08X)=prop#0x0B(%s)"
          % (ext.lv_radius, rad_lm == bytes.fromhex("13460a460b21")))

    # 4) LM 顶栏 KEY 徽章验证
    if ui:
        lv_stubs = [
            ext.lv_is_valid, ext.lv_lbl_create, ext.lv_set_text, ext.lv_set_text_fmt,
            ext.lv_set_pos, ext.lv_set_size, ext.lv_bg_color, ext.lv_bg_opa,
            ext.lv_text_color, ext.lv_text_font, ext.lv_text_align, ext.lv_radius,
            ext.lv_add_flag, ext.lv_clear_flag,
        ]

        u_tc = _uc_create(spec, payload, extra_stubs=lv_stubs + [ext.lv_add_event_cb, labels["lm_tc_tramp"]])
        u_tc.mem_write(ext.ext_sram + 0x13, bytes([PERSIST_MAGIC]))
        u_tc.mem_write(spec.flag_addr, bytes([spec.flag_on_val]))
        tc_pos = []

        def hk_tc(_uc, addr, _sz, _u):
            if addr == UC_SENTINEL:
                _uc.emu_stop()
            elif addr == ext.lv_lbl_create:
                _uc.reg_write(UC_ARM_REG_R0, 0x2003A100)
            elif addr == ext.lv_is_valid:
                _uc.reg_write(UC_ARM_REG_R0, 1)
            elif addr == ext.lv_set_pos:
                tc_pos.append((_uc.reg_read(UC_ARM_REG_R1), _uc.reg_read(UC_ARM_REG_R2)))

        u_tc.hook_add(UC_HOOK_CODE, hk_tc)
        u_tc.reg_write(UC_ARM_REG_R0, 0x2003A000)
        u_tc.emu_start(ext.topbar_create_va | 1, 0, 0, 10000)
        saved_ptr = struct.unpack_from("<I", u_tc.mem_read(ext.ext_sram + 4, 4), 0)[0]
        check(saved_ptr == 0x2003A100 and tc_pos == [(120, 11)],
              "LM topbar_create 实跑: 创建圆屏模式栏上方 (120,11) KEY 徽章")

        def run_lm_upd(flag_val: int) -> dict:
            u = _uc_create(spec, payload, extra_stubs=lv_stubs)
            u.mem_write(ext.ext_sram, struct.pack("<BBBBI", 0, 0, 0, EXT_INIT_MAGIC, 0x2003A001))
            u.mem_write(ext.ext_sram + 0x13, bytes([PERSIST_MAGIC]))
            u.mem_write(spec.flag_addr, bytes([flag_val]))
            rec: dict = {}

            def hk(_uc, addr, _sz, _u):
                if addr == UC_SENTINEL:
                    _uc.emu_stop()
                elif addr == ext.lv_is_valid:
                    _uc.reg_write(UC_ARM_REG_R0, 1)
                elif addr == ext.lv_set_text:
                    rec["text"] = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                elif addr == ext.lv_bg_color:
                    rec["bg"] = _uc.reg_read(UC_ARM_REG_R1) & 0xFFFF
                elif addr == ext.lv_add_flag:
                    if _uc.reg_read(UC_ARM_REG_R1) & 1:
                        rec["hidden"] = True
                elif addr == ext.lv_clear_flag:
                    if _uc.reg_read(UC_ARM_REG_R1) & 1:
                        rec["hidden"] = False

            u.hook_add(UC_HOOK_CODE, hk)
            u.emu_start(labels["lm_upd_badge"] | 1, 0, 0, 5000)
            return rec

        r_on = run_lm_upd(spec.flag_on_val)
        r_off = run_lm_upd(0)
        check(r_on.get("text") == "KEY" and r_on.get("bg") == COL_GREEN and not r_on.get("hidden")
              and r_off.get("hidden") is True,
              "LM 顶栏 KEY 徽章: ON=%r, OFF=%r" % (r_on, r_off))

    # 5) LM 版本号 V9.1.2 + Flash Save/Load 完整叶函数端到端(0x08009A58->bx lr / 0x08020BA8->bx lr) + 恢复出厂清零
    from unicorn.arm_const import UC_ARM_REG_LR as _LM_LR, UC_ARM_REG_PC as _LM_PC
    check(payload[_off(ext.ver_site):_off(ext.ver_site) + 8] == VER_NEW_8,
          "LM 本机版本号显示 V9.1.2 (0x%08X)" % ext.ver_site)
    # 5a) 完整端到端 Flash Save: 0x08009A58(r0=0x20000C24) -> 0x08009AF2(B.W) -> 0x08009B58(bx lr) -> 0x08000000
    u_pk = _uc_create(spec, payload)
    u_pk.mem_write(ext.ext_sram + 0x10, bytes([1, 0, 0, PERSIST_MAGIC]))
    if ar_on:
        u_pk.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([1]))
    u_pk.mem_write(0x20000CB4, b"\x01")         # 原版 Beep = 1
    u_pk.reg_write(UC_ARM_REG_R0, 0x20000C24)
    u_pk.reg_write(_LM_LR, 0x08000001)
    u_pk.emu_start(0x08009A58 | 1, 0x08000000, 0, 5000)
    lm_pk_lr_ok = (u_pk.reg_read(_LM_PC) == 0x08000000 and u_pk.reg_read(_LM_LR) == 0x08000001)
    lm_flash_blob = bytes(u_pk.mem_read(0x20000C24, 0x28))
    lm_pk = lm_flash_blob[0x18]                 # [0x20000C24 + 0x18] byte 0 = packed Beep+AR+KEY

    # 5b) 完整端到端 Flash Load: 0x08020BA8() -> 0x08020C4C(B.W) -> 0x08020CB2(bx lr) -> 0x08000000
    u_up = _uc_create(spec, payload)
    u_up.mem_write(0x20000C24, lm_flash_blob)
    u_up.reg_write(_LM_LR, 0x08000001)
    u_up.emu_start(0x08020BA8 | 1, 0x08000000, 0, 5000)
    lm_up_lr_ok = (u_up.reg_read(_LM_PC) == 0x08000000 and u_up.reg_read(_LM_LR) == 0x08000001)
    lm_unpk_beep = u_up.mem_read(0x20000CB4, 1)[0]
    lm_unpk_key = u_up.mem_read(ext.ext_sram + 0x10, 1)[0]
    lm_unpk_ar = u_up.mem_read(ext.ext_sram + AR_OFF_FLAG, 1)[0] if ar_on else 0

    # 5c) 空白 Flash 0xFF 端到端解包 + bx lr 返回
    u_vg = _uc_create(spec, payload)
    u_vg.mem_write(0x20000C24, b"\xff" * 0x28)
    u_vg.mem_write(ext.ext_sram + 0x10, bytes([1, 0, 0, 0]))
    if ar_on:
        u_vg.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([1]))
    u_vg.reg_write(_LM_LR, 0x08000001)
    u_vg.emu_start(0x08020BA8 | 1, 0x08000000, 0, 5000)
    lm_vg_ok = (u_vg.reg_read(_LM_PC) == 0x08000000 and u_vg.reg_read(_LM_LR) == 0x08000001
                and u_vg.mem_read(ext.ext_sram + 0x10, 1)[0] == 0
                and (not ar_on or u_vg.mem_read(ext.ext_sram + AR_OFF_FLAG, 1)[0] == 0))

    u_fr = _uc_create(spec, payload, extra_stubs=[ext.freset_target_va])
    u_fr.mem_write(ext.ext_sram, bytes([1, 0, 0, EXT_INIT_MAGIC]))
    u_fr.mem_write(ext.ext_sram + 0x10, bytes([1, 0, 0, PERSIST_MAGIC]))
    if ar_on:
        u_fr.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([1, 1]))
    u_fr.mem_write(spec.prev_id_addr, bytes([37]))
    u_fr.emu_start(ext.freset_bl_va | 1, ext.freset_bl_va + 4, 0, 500)
    lm_fr_ok = (u_fr.mem_read(ext.ext_sram, 1)[0] == 0
                and u_fr.mem_read(ext.ext_sram + 0x10, 1)[0] == 0
                and (not ar_on or bytes(u_fr.mem_read(ext.ext_sram + AR_OFF_FLAG, 2)) == b"\x00\x00")
                and u_fr.mem_read(spec.prev_id_addr, 1)[0] == 0xFF)
    want_lm_pk = 0xC1 if ar_on else 0x81
    check(lm_pk == want_lm_pk and lm_pk_lr_ok and lm_up_lr_ok and lm_vg_ok
          and lm_unpk_beep == 1 and lm_unpk_key == 1
          and (not ar_on or lm_unpk_ar == 1) and lm_fr_ok,
          "LM Flash 端到端叶函数闭环(0x08009A58/0x08020BA8->bx lr零破坏LR): pack=0x%02X -> unpack(Beep=%d,KEY=%d,AR=%d) + 空白0xFF + 出厂归零"
          % (lm_pk, lm_unpk_beep, lm_unpk_key, lm_unpk_ar))

    # 6) LM 设置第 3 页独立圆形 KEY、可选 AR 和 TTL RX 按钮创建与点击切换
    lm_btn_stubs = [
        ext.lv_is_valid, ext.lv_btn_create, ext.lv_obj_create, ext.lv_lbl_create,
        ext.lv_set_size, ext.lv_set_pos, ext.lv_radius, ext.lv_bg_opa,
        ext.lv_bg_color, ext.lv_text_color, ext.lv_text_font, ext.lv_text_align,
        ext.lv_set_text, ext.lv_align, ext.lv_add_event_cb, ext.lv_event_get_code,
        ext.lv_add_flag, ext.lv_clear_flag,
    ]
    u_kb = _uc_create(spec, payload, extra_stubs=lm_btn_stubs)
    u_kb.mem_write(ext.ext_sram + 0x10, bytes([0, 0, 0, PERSIST_MAGIC]))
    if ar_on:
        u_kb.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([0]))
    u_kb.mem_write(0x2003B000 + 0x190, struct.pack("<I", 0x2003B190))
    u_kb.mem_write(0x2003B000 + 0xA4, struct.pack("<I", 0x2003B0A4))
    u_kb.reg_write(UC_ARM_REG_R4, 0x2003B000)
    kb_pos, kb_txt, kb_cb = [], [], []
    btn_seq, lbl_seq = [0], [0]

    def hk_kb(_uc, addr, _sz, _u):
        if addr == UC_SENTINEL:
            _uc.emu_stop()
        elif addr == ext.lv_btn_create:
            _uc.reg_write(UC_ARM_REG_R0, 0x2003B200 + btn_seq[0] * 0x20)
            btn_seq[0] += 1
        elif addr == ext.lv_lbl_create:
            _uc.reg_write(UC_ARM_REG_R0, 0x2003B210 + lbl_seq[0] * 0x20)
            lbl_seq[0] += 1
        elif addr == ext.lv_obj_create:
            _uc.reg_write(UC_ARM_REG_R0, 0x2003B300)
        elif addr == ext.lv_is_valid:
            _uc.reg_write(UC_ARM_REG_R0, 1)
        elif addr == ext.lv_set_pos:
            kb_pos.append((_uc.reg_read(UC_ARM_REG_R1), _uc.reg_read(UC_ARM_REG_R2)))
        elif addr == ext.lv_set_text:
            kb_txt.append(_uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1)))
        elif addr == ext.lv_add_event_cb and _uc.reg_read(UC_ARM_REG_R2) == 4:
            kb_cb.append(_uc.reg_read(UC_ARM_REG_R1))

    u_kb.hook_add(UC_HOOK_CODE, hk_kb)
    u_kb.emu_start(ext.setting_p3_hook_va | 1, ext.setting_p3_hook_va + 8, 0, 15000)
    dot_ret = u_kb.reg_read(UC_ARM_REG_R0)

    # 模拟点击圆形 KEY 按钮 OFF -> ON
    u_kc = _uc_create(spec, payload, extra_stubs=lm_btn_stubs)
    u_kc.mem_write(ext.ext_sram, struct.pack("<BBBBIII", 0, 0, 0, EXT_INIT_MAGIC, 0, 0x2003B200, 0x2003B210))
    u_kc.mem_write(ext.ext_sram + 0x10, bytes([0, 0, 0, PERSIST_MAGIC]))
    u_kc.mem_write(spec.prev_id_addr, bytes([37]))
    u_kc.mem_write(ext.save_flag_addr, b"\x00")
    kc_txt = []

    def hk_kc(_uc, addr, _sz, _u):
        if addr == UC_SENTINEL:
            _uc.emu_stop()
        elif addr == ext.lv_event_get_code:
            _uc.reg_write(UC_ARM_REG_R0, 4)
        elif addr == ext.lv_is_valid:
            _uc.reg_write(UC_ARM_REG_R0, 1)
        elif addr == ext.lv_set_text:
            kc_txt.append(_uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1)))

    u_kc.hook_add(UC_HOOK_CODE, hk_kc)
    u_kc.emu_start(labels["cb_lm_key_btn"] | 1, 0, 0, 6000)

    want_pos = [(16, 132), (82, 124), (164, 132)] if ar_on else [(36, 124), (124, 124)]
    want_cb = ([labels["cb_lm_key_btn"] | 1, labels["cb_lm_ar_btn"] | 1]
               if ar_on else [labels["cb_lm_key_btn"] | 1])
    want_cb.append(labels["lm_rx_click"] | 1)
    ar_btn_ok = True
    if ar_on:
        u_ac = _uc_create(spec, payload, extra_stubs=lm_btn_stubs)
        u_ac.mem_write(ext.ext_sram, struct.pack("<BBBBIII", 0, 0, 0, EXT_INIT_MAGIC, 0, 0x2003B200, 0x2003B210))
        u_ac.mem_write(ext.ext_sram + 0x10, bytes([0, 0, 0, PERSIST_MAGIC]))
        u_ac.mem_write(ext.ext_sram + AR_OFF_FLAG, struct.pack("<BBBBII", 0, 1, 0, 0, 0x2003B220, 0x2003B230))
        u_ac.mem_write(spec.prev_id_addr, bytes([37]))
        u_ac.mem_write(ext.save_flag_addr, b"\x00")
        ac_txt = []

        def hk_ac(_uc, addr, _sz, _u):
            if addr == UC_SENTINEL:
                _uc.emu_stop()
            elif addr == ext.lv_event_get_code:
                _uc.reg_write(UC_ARM_REG_R0, 4)
            elif addr == ext.lv_is_valid:
                _uc.reg_write(UC_ARM_REG_R0, 1)
            elif addr == ext.lv_set_text:
                ac_txt.append(_uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1)))

        u_ac.hook_add(UC_HOOK_CODE, hk_ac)
        u_ac.emu_start(labels["cb_lm_ar_btn"] | 1, 0, 0, 6000)
        ar_btn_ok = ("AR\nOFF" in kb_txt and "AR\nON" in ac_txt and "KEY\nON" in ac_txt
                     and u_ac.mem_read(ext.ext_sram + AR_OFF_FLAG, 1)[0] == 1
                     and u_ac.mem_read(ext.ext_sram + AR_OFF_ATK, 1)[0] == 0
                     and u_ac.mem_read(ext.ext_sram + 0x10, 1)[0] == 1
                     and u_ac.mem_read(spec.prev_id_addr, 1)[0] == 0xFF
                     and u_ac.mem_read(ext.save_flag_addr, 1)[0] == 1)

    check(kb_pos == want_pos and "KEY\nOFF" in kb_txt and "TTL\nAUT" in kb_txt
          and kb_cb == want_cb and ar_btn_ok
          and dot_ret == 0x2003B300 and u_kc.mem_read(ext.ext_sram + 0x10, 1)[0] == 1
          and u_kc.mem_read(spec.prev_id_addr, 1)[0] == 0xFF and u_kc.mem_read(ext.save_flag_addr, 1)[0] == 1
          and "KEY\nON" in kc_txt,
          "LM 设置第 3 页独立圆形按钮 KEY%s + TTL RX + 点击联动及保存"
          % (" + AR" if ar_on else ""))

    # 7) LM HSS 0x0800B0C8 下溢钳位 + 2.4G RF 0xA9 RX 0xFE 接收
    def run_lm_rx(code: int, init_od: int = 0) -> tuple[int, int, int]:
        u = _uc_create(spec, payload)
        u.mem_write(ext.ext_sram, bytes([init_od, 0, 0, EXT_INIT_MAGIC]))
        u.mem_write(ext.cur_grp_ram, b"\x01")
        u.mem_write(ext.m_arr_ram, b"\x20" * 6)
        u.mem_write(ext.ui_redraw_addr, b"\x00")
        u.reg_write(UC_ARM_REG_R2, code)
        u.emu_start(ext.rf_rx_m_va | 1, ext.rf_rx_m_done_va, 0, 1000)
        return (u.mem_read(ext.m_arr_ram + 1, 1)[0],
                u.mem_read(ext.ext_sram, 1)[0],
                u.mem_read(ext.ui_redraw_addr, 1)[0])

    rx_m = run_lm_rx(0x64, 0)
    rx_fe = run_lm_rx(0xFE, 0)
    rx_cl = run_lm_rx(0x32, 1)
    want_lm_max = 0x64 if u1024 else 0x50
    check(rx_m[0] == want_lm_max and rx_m[1] == 0
          and (not od11 or (rx_fe == (0, 1, 4) and rx_cl == (0x32, 0, 4))),
          "LM 2.4G 0xA9 接收引闪: 0x64->%#x, 0xFE->(pwr=%d,OD=%d,redraw=%d)"
          % (rx_m[0], rx_fe[0], rx_fe[1], rx_fe[2]))

    # 8) LM 16 组全链路 Unicorn 验证 (A..F, 0..9 + 主屏字库 0x0804DA78)
    u_g = _uc_create(spec, payload)
    u_g.reg_write(UC_ARM_REG_R0, 1)
    u_g.emu_start(ext.grp_str1_va - 2 | 1, ext.grp_str1_va + 8 + 8, 0, 200)  # cmp r0,#1 -> b #0x0803c820
    s1_txt = _uc_read_cstr(u_g, u_g.reg_read(UC_ARM_REG_R5), 40)

    u_g2 = _uc_create(spec, payload)
    u_g2.emu_start(ext.grp_str2_va | 1, ext.grp_str2_va + 4, 0, 200)
    s2_txt = _uc_read_cstr(u_g2, u_g2.reg_read(UC_ARM_REG_R1), 40)

    ridx_ok = True
    for g_va in ext.grp_roller_idx_vas:
        for wire, want_i in ((0x0A, 0), (0x0F, 5), (0x00, 6), (0x09, 15)):
            u_ri = _uc_create(spec, payload)
            u_ri.mem_write(0x20039300, bytes([wire]))
            u_ri.reg_write(UC_ARM_REG_R0, 0x20039300)
            u_ri.emu_start(g_va | 1, g_va + 6, 0, 200)
            if u_ri.reg_read(UC_ARM_REG_R1) != want_i:
                ridx_ok = False

    gch_ok = True
    for wire, want_ch in ((0, ord("0")), (9, ord("9")), (10, ord("A")), (15, ord("F"))):
        u_ch = _uc_create(spec, payload)
        u_ch.reg_write(UC_ARM_REG_R0, wire)
        u_ch.emu_start(ext.grp_char_va | 1, ext.grp_char_va + 4, 0, 200)
        if u_ch.reg_read(UC_ARM_REG_R2) != want_ch:
            gch_ok = False

    # grp_cb 点击验证（idx 5 -> 0x0F cur=1; idx 6 -> 0x00 cur=1; idx 15 -> 0x09 cur=1）
    gcb_ok = True
    from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_R8
    for sel_idx, want_w, want_c in ((0, 0x0A, 1), (4, 0x0E, 5), (5, 0x0F, 1), (6, 0x00, 1), (15, 0x09, 1)):
        u_cb = _uc_create(spec, payload, extra_stubs=[ext.lv_roller_get_sel])
        u_cb.mem_write(ext.rf_mode_ram, b"\x01")
        u_cb.reg_write(UC_ARM_REG_R8, 0x2003D500)
        sp_b = UC_STACK - 0x48
        u_cb.reg_write(UC_ARM_REG_SP, sp_b)
        u_cb.mem_write(sp_b + 0x24 + 32, struct.pack("<I", UC_SENTINEL | 1))

        def hk_cb(_uc, addr, _sz, _u, _si=sel_idx):
            if addr == UC_SENTINEL:
                _uc.emu_stop()
            elif addr == ext.lv_roller_get_sel:
                _uc.reg_write(UC_ARM_REG_R0, _si)

        u_cb.hook_add(UC_HOOK_CODE, hk_cb)
        u_cb.emu_start(ext.grp_cb_va | 1, 0, 0, 2000)
        if not (u_cb.mem_read(ext.rf_rx_grp_ram, 1)[0] == want_w
                and u_cb.mem_read(ext.cur_grp_ram, 1)[0] == want_c):
            gcb_ok = False

    # grp_sync 16 组防越界映射
    u_gs = _uc_create(spec, payload)
    u_gs.mem_write(ext.rf_rx_grp_ram, bytes([0x0F]))
    u_gs.reg_write(UC_ARM_REG_R12, 0x20000164)
    u_gs.emu_start(ext.grp_sync_va | 1, ext.grp_sync_va + 10, 0, 200)
    gs_ok = (u_gs.mem_read(0x20000164 + 0x13, 1)[0] == 1)
    gfont_ok = (struct.unpack_from("<I", payload, _off(ext.grp_font_lit))[0] == ext.grp_font_new)
    want_str = "A\nB\nC\nD\nE\nF\n0\n1\n2\n3\n4\n5\n6\n7\n8\n9"
    check(s1_txt == want_str and s2_txt == want_str and ridx_ok and gch_ok and gcb_ok and gs_ok and gfont_ok,
          "LM 16 组全链路 Unicorn 验证: 滚轮16项 + 选中映射 + 回调 + 字符0..9/A..F + 字库0x0804DA78")

    # 9) LM 三层抗重放（抗重放字库/徽章 AR & ATK + CC2500/SPECK RX 全闭环）
    if ar_on:
        assert ext.ar is not None
        miss_lm_ar = _uc_check_font_glyphs(spec, payload, ext.ui_font, "ARATKONFKEYPAUSE")
        w_atk = _uc_measure_text_width(spec, payload, ext.ui_font, "ATK")
        check(not miss_lm_ar and w_atk <= 46,
              "LM AR 字库与防裁剪校验: 0 缺字, ATK=%dpx<=46px" % w_atk)
        if ui:
            lm_b_stubs = [
                ext.lv_is_valid, ext.lv_set_text, ext.lv_bg_color, ext.lv_text_color,
                ext.lv_add_flag, ext.lv_clear_flag,
            ]

            def run_lm_ar_badge(k_v: int, ar_v: int, atk_v: int) -> tuple[str, int]:
                u = _uc_create(spec, payload, extra_stubs=lm_b_stubs)
                u.mem_write(ext.ext_sram, struct.pack("<BBBBI", 0, 0, 0, EXT_INIT_MAGIC, 0x2003A001))
                u.mem_write(ext.ext_sram + 0x10, bytes([k_v, 0, 0, PERSIST_MAGIC]))
                u.mem_write(ext.ext_sram + AR_OFF_FLAG, bytes([ar_v, atk_v, 0, 0]))
                got_t, got_bg = [""], [0]

                def hk(_uc, addr, _sz, _u):
                    if addr == UC_SENTINEL:
                        _uc.emu_stop()
                    elif addr == ext.lv_is_valid:
                        _uc.reg_write(UC_ARM_REG_R0, 1)
                    elif addr == ext.lv_set_text and _uc.reg_read(UC_ARM_REG_R0) == 0x2003A001:
                        got_t[0] = _uc_read_cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
                    elif addr == ext.lv_bg_color and _uc.reg_read(UC_ARM_REG_R0) == 0x2003A001:
                        got_bg[0] = _uc.reg_read(UC_ARM_REG_R1) & 0xFFFF

                u.hook_add(UC_HOOK_CODE, hk)
                u.emu_start(labels["lm_upd_badge"] | 1, 0, 0, 5000)
                return got_t[0], got_bg[0]

            lb_ar = run_lm_ar_badge(1, 1, 0)
            lb_atk = run_lm_ar_badge(1, 1, 1)
            check(lb_ar == ("AR", COL_CYAN) and lb_atk == ("ATK", COL_RED),
                  "LM AR 顶栏徽章: AR=%r, ATK告警=%r" % (lb_ar, lb_atk))
        _verify_ar_core(spec, payload, key, ext.ext_sram, ext.ar, labels, check, is_lux=True)


def verify_spec(
    spec: FamilySpec,
    device_info: dict,
    patched: bytes,
    key: int,
    options: dict | None = None,
) -> list[tuple[bool, str]]:
    """静态校验（容器/长度/每处补丁字节/差异集合）+ Unicorn Cortex-M4 真机器码全路径验证。"""
    key = common.validate_key(key)
    norm_opts = common.normalize_options(device_info, options)
    results: list[tuple[bool, str]] = []

    def check(ok: bool, msg: str) -> None:
        results.append((bool(ok), msg))

    # 1) 文件总长不变
    check(len(patched) == spec.file_size,
          "固件长度 %d 字节（期望 %d，原位补丁）" % (len(patched), spec.file_size))
    if len(patched) != spec.file_size:
        return results

    # 2) G3 V2.0 容器结构与 MD5 校验
    if spec.is_g3_container:
        cinfo = container.verify(patched)
        check(cinfo["ok"],
              "G3 V2.0 容器合法：payload=%d B，MD5=%s，文件名=%r"
              % (cinfo["payload"], cinfo["md5"], cinfo["name"]))
        check(cinfo["name"] == spec.embedded_name,
              "容器内嵌文件名保持 %r" % (spec.embedded_name,))
        if not cinfo["ok"] or cinfo["payload"] != spec.payload_size:
            return results
        payload = patched[:cinfo["payload"]]
    else:
        payload = patched

    # 3) 逐点核对补丁字节（注意 Lux Master m81/t2 原版段未被原位修改，可直接从 payload 读取构造预期表）
    entries, ext_labels = _patch_entries(spec, key, norm_opts, payload)
    expected_diff: set[int] = set()
    all_bytes_ok = True
    bad_sites: list[str] = []
    for va, orig, new, desc in entries:
        o = _off(va)
        got = payload[o:o + len(new)]
        if got != new:
            all_bytes_ok = False
            bad_sites.append("0x%08X(%s)" % (va, desc))
        for i in range(len(new)):
            if orig[i] != new[i]:
                expected_diff.add(o + i)
    check(all_bytes_ok,
          "全部 %d 处补丁点字节逐一匹配%s"
          % (len(entries), "" if all_bytes_ok else " [失败: %s]" % ", ".join(bad_sites[:5])))

    # 4) 还原原版镜像并校验差异集合 + 原版 SHA-256 闭环自证
    orig_payload = _unpatch_payload(spec, payload, entries)
    check(hashlib.sha256(orig_payload).hexdigest() == spec.payload_sha256,
          "还原补丁区后与原版 payload sha256 完全一致（无任何越界改动）")
    actual_diff = {i for i in range(len(payload)) if payload[i] != orig_payload[i]}
    check(actual_diff == expected_diff,
          "payload 差异恰为 %d 字节，全部落在声明补丁区" % len(actual_diff))

    # 4b) 静态叶函数 BL 安全门禁：禁止在无 push {lr}（bx lr 结尾）的叶函数内新插入 BL 破坏 LR
    # A different Lux button layout moves every later entry point.
    # Never emulate a mismatched image with those computed addresses.
    if spec.ext_lm is not None and not all(ok for ok, _ in results):
        return results

    def _is_t2_bl(buf_b: bytes, pos: int) -> bool:
        if pos + 4 > len(buf_b):
            return False
        h1, h2 = struct.unpack_from("<HH", buf_b, pos)
        return (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000

    leaf_bl_bad: list[str] = []
    for va, orig, new, desc in entries:
        if va >= spec.cave_addr:
            continue
        new_has_bl = any(_is_t2_bl(new, p) and not _is_t2_bl(orig, p) for p in range(0, len(new) - 3, 2))
        if not new_has_bl:
            continue
        cur = _off(va)
        end_scan = min(len(orig_payload) - 2, cur + 0x800)
        recent_pop_lr = 0
        while cur < end_scan:
            h1 = struct.unpack_from("<H", orig_payload, cur)[0]
            is32 = (h1 & 0xF800) in (0xE800, 0xF000, 0xF800)
            if is32 and cur + 4 <= len(orig_payload):
                h2 = struct.unpack_from("<H", orig_payload, cur + 2)[0]
                if (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000:
                    break  # 函数自身已有 BL -> 非叶函数
                if h1 == 0xE8BD and (h2 & 0x8000):
                    break  # pop.w {..., pc} -> 非叶函数
                if h1 == 0xE8BD and (h2 & 0x4000):
                    recent_pop_lr = 4  # pop.w {..., lr} -> 即将尾调用/bx lr
                else:
                    recent_pop_lr = max(0, recent_pop_lr - 1)
                cur += 4
            else:
                if (h1 & 0xFF00) == 0xBD00:
                    break  # pop {..., pc} -> 非叶函数
                if h1 == 0x4770:  # bx lr
                    if recent_pop_lr == 0:
                        leaf_bl_bad.append("0x%08X(%s)" % (va, desc))
                    break
                recent_pop_lr = max(0, recent_pop_lr - 1)
                cur += 2
    check(not leaf_bl_bad,
          "叶函数 BL 安全门禁: 0 处叶函数内新增 BL 破坏 LR%s"
          % ("" if not leaf_bl_bad else " [违规: %s]" % ", ".join(leaf_bl_bad)))

    # 5) Unicorn Cortex-M4 指令级执行
    try:
        import unicorn
    except Exception:  # noqa: BLE001
        check(True, "警告: unicorn 不可用，跳过模拟执行验证（静态校验已全部通过）")
        return results

    check(True, "Unicorn %s Cortex-M4 调用级验证：S2=0x%08X%s，FLAG=0x%08X(ON=%d)"
          % (getattr(unicorn, "__version__", "?"), spec.s2.fn,
             (", S1=0x%08X" % spec.s1.fn) if spec.s1 else "",
             spec.flag_addr, spec.flag_on_val))

    # 5a) S2：KEY ON（KEY ^ (ID & 0x7F)）与 KEY OFF（50024 // (ID + 1)）
    test_ids = (0, 1, 5, 37, 99)
    s2_on_syncs: list[int] = []
    for ident in test_ids:
        r = _uc_run_s2(spec, payload, ident, spec.flag_on_val)
        want_sync = common.private_sync(key, ident)
        s2_on_syncs.append(want_sync)
        want = _want_rf_tail(spec, want_sync)
        ok = (r["error"] is None and r["calls"] == want)
        check(ok, "S2 KEY-ON  ID=%-2d flag=%d -> SYNC=0x%04X (KEY^ID)%s"
              % (ident, spec.flag_on_val, want_sync,
                 "" if ok else " [ERR=%s calls=%s]" % (r["error"], r["calls"])))
    check(len(set(s2_on_syncs)) == len(test_ids),
          "S2 KEY-ON  ID∈%r 派生同步字两两互异" % (test_ids,))

    off_flags = (0,) if spec.flag_on_val == 1 else (0, 2)
    for flag in off_flags:
        for ident in test_ids:
            r = _uc_run_s2(spec, payload, ident, flag)
            exp = common.ID_NUMERATOR // (ident + 1)
            want = _want_rf_tail(spec, exp)
            ok = (r["error"] is None and r["calls"] == want)
            check(ok, "S2 KEY-OFF ID=%-2d flag=%d -> SYNC=0x%04X (50024/%d)%s"
                  % (ident, flag, exp, ident + 1,
                     "" if ok else " [ERR=%s calls=%s]" % (r["error"], r["calls"])))

    # 5b) S1（V100/V480/V1mid_N 无线同步/恢复函数）
    if spec.s1 is not None:
        s1_on_syncs: list[int] = []
        for ident in test_ids:
            r_on = _uc_run_s1(spec, payload, mode=4, ch=5, ident=ident, flag=spec.flag_on_val)
            want_sync = common.private_sync(key, ident)
            s1_on_syncs.append(want_sync)
            want_on = [("pre", 4, 5)] + _want_rf_tail(spec, want_sync)
            check(r_on["error"] is None and r_on["calls"] == want_on,
                  "S1 KEY-ON  mode=4 ch=5 ID=%-2d -> SYNC=0x%04X (KEY^ID)" % (ident, want_sync))
        check(len(set(s1_on_syncs)) == len(test_ids),
              "S1 KEY-ON  ID∈%r 派生同步字两两互异" % (test_ids,))

        r_off = _uc_run_s1(spec, payload, mode=4, ch=5, ident=37, flag=0)
        exp37 = common.ID_NUMERATOR // 38
        want_off = [("pre", 4, 5)] + _want_rf_tail(spec, exp37)
        check(r_off["error"] is None and r_off["calls"] == want_off,
              "S1 KEY-OFF mode=4 ch=5 ID=37 -> SYNC=0x%04X (50024/38)" % exp37)

    # 5c) 即时生效点击 hook 验证
    lay = cave_layout(spec)
    if spec.click_v100 is not None:
        r0 = _uc_run_click_hook(spec, payload, lay["set0"])
        r1 = _uc_run_click_hook(spec, payload, lay["set1"])
        check(r0["error"] is None and r0["returned"]
              and r0["flag_after"] == 0 and r0["prev_id_after"] == 0xFF,
              "点击 m(关) 钩子: flag=0 且 prev_id=0xFF 即时刷新同步字")
        check(r1["error"] is None and r1["returned"]
              and r1["flag_after"] == 1 and r1["prev_id_after"] == 0xFF,
              "点击 ft(开) 钩子: flag=1 且 prev_id=0xFF 即时刷新同步字")
    elif spec.click_lux is not None:
        rl = _uc_run_click_hook(spec, payload, lay["lux_click"])
        check(rl["error"] is None and rl["returned"]
              and rl["prev_id_after"] == 0xFF and rl["r0_after"] == 0x0F,
              "Auto Off 切档钩子: prev_id=0xFF 且保留被顶指令结果 r0=0x0F")

    # 5d) 扩展功能全路径 Unicorn 指令级验证
    if spec.ext_sl is not None:
        _verify_speedlight_ext(spec, payload, key, norm_opts, ext_labels, check)
    elif spec.ext_lm is not None:
        _verify_luxmaster_ext(spec, payload, key, norm_opts, ext_labels, check)

    if norm_opts.get("unlock_1024"):
        hss_cm4.verify(spec.device_id, payload, BASE, check)

    # 5e) 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 与 0xB9 回归 Unicorn 机器码验证
    if not (spec.ext_sl and spec.ext_sl.skip_nttl):
        _verify_native_ttl_rx(spec, payload, check)

    # 5f) 机顶原版热靴 TTL 缺陷修复与 Master 0xE0/0xB9/0xE5 发射 Unicorn 验证
    if sl_nttl.is_supported(spec.device_id) and not (spec.ext_sl and spec.ext_sl.skip_nttl):
        sl_nttl.verify_unicorn(
            spec.device_id, payload, BASE, check,
            enabled=bool(norm_opts.get("native_ttl", False)),
        )

    return results


def _verify_native_ttl_rx(
    spec: FamilySpec,
    payload: bytes,
    check,
) -> None:
    """从 rx_dispatch 入口全路径执行 ARM Thumb-2 机器码，实证 0xE0..0xE5 多品牌解码与 0xB9 回归。"""
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_LR,
    )

    nttl = NATIVE_TTL_RX_SPECS[spec.device_id]
    ext = spec.ext_sl if spec.ext_sl is not None else spec.ext_lm
    assert ext is not None
    state_va = ext.ext_sram + NTTL_OFF_STATE
    my_grp_wire = 0x0A   # Group A
    my_cur_idx = 1

    def call_rx(uc, grp: int, key_b: int, val: int) -> None:
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_R0, grp & 0xFF)
        uc.reg_write(UC_ARM_REG_R1, key_b & 0xFF)
        uc.reg_write(UC_ARM_REG_R2, val & 0xFF)
        uc.emu_start(nttl["fn"] | 1, UC_SENTINEL, 0, 2000)

    def make_uc(init_ttl: int = 0x77, init_brand: int = 3):
        uc = _uc_create(spec, payload)
        uc.mem_write(nttl["rx_s"], bytes([0, 0, my_grp_wire, 0, 0, 0]))
        uc.mem_write(nttl["cur_g"], bytes([my_cur_idx]))
        uc.mem_write(nttl["ttl_arr"] + my_cur_idx, bytes([init_ttl]))
        uc.mem_write(nttl["brand"], bytes([init_brand]))
        uc.mem_write(state_va, b"\x00\x00\x00\x00")
        return uc

    if spec.device_id in prefs.LAYOUT:
        for tx in (0, 1):
            u = make_uc()
            u.mem_write(ext.ext_sram + prefs.TX, bytes([tx, 1]))
            call_rx(u, my_grp_wire, 0xB9, 0x68)
            for key in range(0xE0, 0xE6):
                for group in (my_grp_wire, nttl_rx.GRP_ALL):
                    call_rx(u, group, key, 0x89)
            check(u.mem_read(nttl["ttl_arr"] + my_cur_idx, 1)[0] == 0x68
                  and u.mem_read(nttl["brand"], 1)[0] == 3 and u.mem_read(state_va, 4) == bytes(4),
                  f"仅标准接收保留 B9，忽略 E0–E5，TX={tx}")

    # (a) 6 大品牌 0xE0 (0x10..0x60 + HSS 0x11..0x61) 与 0xE1..0xE4 遥测帧干净消费
    hdr_ok = True
    for hdr in nttl_rx.TEST_BRAND_HDRS + nttl_rx.TEST_BRAND_HDRS_HSS:
        uc = make_uc(init_ttl=0x77, init_brand=3)
        call_rx(uc, nttl_rx.GRP_ALL, nttl_rx.KEY_HDR, hdr)
        got_hdr = uc.mem_read(state_va + nttl_rx.NTTL_OFF_HDR, 1)[0]
        got_err = uc.mem_read(nttl["rx_s"] + 5, 1)[0]
        got_ttl = uc.mem_read(nttl["ttl_arr"] + my_cur_idx, 1)[0]
        if got_hdr != hdr or got_err != 0 or got_ttl != 0x77:
            hdr_ok = False
    uc_tel = make_uc(init_ttl=0x77, init_brand=3)
    for grp_t, key_t, val_t in nttl_rx.TEST_TELEMETRY_FRAMES:
        call_rx(uc_tel, grp_t, key_t, val_t)
    tel_ok = (
        uc_tel.mem_read(state_va + nttl_rx.NTTL_OFF_WIRE, 1)[0] == 0x25
        and uc_tel.mem_read(nttl["rx_s"] + 5, 1)[0] == 0
        and uc_tel.mem_read(nttl["ttl_arr"] + my_cur_idx, 1)[0] == 0x77
    )
    check(hdr_ok and tel_ok,
          "Native TTL 0xE0(6品牌0x10..0x60+HSS)+0xE1..0xE4 遥测干净消费无误错 (hook=0x%08X)"
          % nttl["sub"])

    # (b) 0xE5: group=0x50 预闪掩码不覆盖功率；group=0x0A 匹配本灯组写入 eff_b0 (0xB8/0x98/0x58) 并置 brand=1；group=0x0B 过滤不覆盖
    uc_mask = make_uc(init_ttl=0x77, init_brand=3)
    call_rx(uc_mask, nttl_rx.GRP_ALL, nttl_rx.KEY_EFF, nttl_rx.TEST_PREFLASH_MASK)
    mask_ok = (
        uc_mask.mem_read(state_va + nttl_rx.NTTL_OFF_MASK, 1)[0] == nttl_rx.TEST_PREFLASH_MASK
        and uc_mask.mem_read(nttl["ttl_arr"] + my_cur_idx, 1)[0] == 0x77
        and uc_mask.mem_read(nttl["brand"], 1)[0] == 3
        and uc_mask.mem_read(nttl["rx_s"] + 5, 1)[0] == 0
    )
    eff_ok = True
    for eff in nttl_rx.TEST_EFF_B0S:
        uc_e = make_uc(init_ttl=0x77, init_brand=3)
        call_rx(uc_e, my_grp_wire, nttl_rx.KEY_EFF, eff)
        if (uc_e.mem_read(nttl["ttl_arr"] + my_cur_idx, 1)[0] != eff
                or uc_e.mem_read(state_va + nttl_rx.NTTL_OFF_EFF, 1)[0] != eff
                or uc_e.mem_read(nttl["brand"], 1)[0] != nttl_rx.STOCK_BRAND_8EV
                or uc_e.mem_read(nttl["rx_s"] + 5, 1)[0] != 0):
            eff_ok = False
    uc_other = make_uc(init_ttl=0x77, init_brand=3)
    call_rx(uc_other, 0x0B, nttl_rx.KEY_EFF, 0xB8)
    other_ok = (uc_other.mem_read(nttl["ttl_arr"] + my_cur_idx, 1)[0] == 0x77)
    check(mask_ok and eff_ok and other_ok,
          "Native TTL 0xE5(0x0A->0xB8/0x98/0x58直通0xB9+brand=1, 0x50掩码保功率, 0x0B组过滤)")

    # (c) 原版 0xB9 回归测试（100% 原版行为，不改动 brand_ram 与 NTTL 状态）
    b9_ok = True
    for v_b9 in nttl_rx.TEST_STOCK_B9_VALS:
        uc_b9 = make_uc(init_ttl=0x11, init_brand=3)
        call_rx(uc_b9, my_grp_wire, nttl_rx.KEY_STOCK_TTL, v_b9)
        if (uc_b9.mem_read(nttl["ttl_arr"] + my_cur_idx, 1)[0] != v_b9
                or uc_b9.mem_read(nttl["brand"], 1)[0] != 3
                or bytes(uc_b9.mem_read(state_va, 4)) != b"\x00\x00\x00\x00"
                or uc_b9.mem_read(nttl["rx_s"] + 5, 1)[0] != 0):
            b9_ok = False
    check(b9_ok, "原版 0xB9 回归测试 (0xC0/0xA0/0x80/0x58 -> ttl_arr[0x%08X+grp], brand保持)"
          % nttl["ttl_arr"])
