# -*- coding: utf-8 -*-
"""Godox X3 Pro 全 5 版（C/S/N/F/O）常亮灯控制 + 16 步灯光编程 + 闪光同步 原位补丁引擎。

严格按照红队架构决议书 `work/ble_roundtable/agent6_redteam_arch/DECISION.md`
与全 5 版原版固件一手反汇编实证施工：
  - 支持全部 5 个官方 X3 Pro 固件：
      * x3pro_c: X3pro_C_v1.22_app.bin (1,941,020 B)
      * x3pro_s: X3pro_S_v1.11_app.bin (1,931,868 B)
      * x3pro_n: X3pro_N_v1.14_app.bin (1,939,048 B)
      * x3pro_f: X3pro_F_v1.08_app.bin (1,935,892 B)
      * x3pro_o: X3pro_O_v1.08_app.bin (1,931,404 B)
  - 注入代码严格锁死在 Flash `0x081D0000..0x081E7FFF`（全 5 版 100% 0xFF 且 0 引用），
    绝不触碰 `keypatch` 专属区 (`0x081C0000..0x081CA800`) 与原版配置/Preset/热靴区 (`0x081EC000..EOF`)；
  - 引擎运行状态严格锁死在 SRAM `0x20180000..0x2018FFFF`；
  - 无缝支持两种输入：
      1) 原版固件直接原位打补丁；
      2) 叠加在已打过 `keypatch/devices/x3pro*.py` 私有密钥补丁的镜像之上（零字节冲突，四合一！）；
  - 支持 `--container` 调用 `keypatch/container.py` 生成官方 Godox G3 V2.0 刷写容器包。

7 大核心模块：
  1. 原版 Bug #1 修复（52B 通用蹦床 @ 0x081D0000，含无符号 `(focus-1) <= 15` 护栏）
  2. 原版 Bug #2 + 全量同步孪生 Bug 修复（Multi LED CCT 增量 2 处 4B + 全量 1 处 2B）
  3. 1800K–10000K (`0x12..0x64`) 全色温量程解锁 + 滑条 `/82` 除数修复，各版本造型灯拖动按渲染尺度换算
  4. `HOOK_BLE_DISP` 统一增强（S/N/F/O 回移植 `0xA0[18..19]` & `0xA1[16..17]` + 全 5 版 `0xF0 0xB0..0xBF` ISR 快速入队）
  5. 零延迟快门/TEST 捕获链 `Hook_RF_Send2B`（先发 `RF_Tx2B_HW` 兼容 `keypatch`，过滤 `0x09/0x0A/0x21` 屏蔽预闪 `0x19/0x1A/0x29`，20ms 消抖，2.4G 脉冲 + 脉宽到期自动回暗 + USART2 `0xF0 0xB8` CRC8 广播）
  6. 16 步灯光编程时间轴引擎 `Hook_Main5msTick`（冷启动魔数 `0x58334C50` `"X3LP"`，4 套开箱即用预设，5ms 步进，2.4G + USART2 `0xF0 0xBA` 广播，支持 `0xB0..0xB6` 全部控制与 `0xF0 0xB9` 状态回报）
  7. 零冲突实体快捷操控（直读 GPIOB/C IDR，绝不碰 PA6：`PB5` 1.0s 切常亮灯模式并在 C 版安全唤出孤儿页 `LED_CCT_ScreenView` 含 `focus=0->1` 护栏；`PC15+PB5` 0.5s 启停/切预设时间轴；`PB5+PB4` 0.5s 开关常亮灯闪光同步）
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import os
import struct
import sys
from typing import Dict, List, Optional, Tuple

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import container  # noqa: E402
import x3pro_cct_program as dual  # noqa: E402

# ===========================================================================
# 常量与内存地图（全 5 版统一）
# ===========================================================================
FLASH_BASE = 0x08020000
INJ_BASE = 0x081D0000
INJ_LIMIT = 0x081E8000          # 96 KB 注入代码上限 (0x081D0000..0x081E7FFF)
FREE_CHECK_END = 0x081E8000     # 0x081D0000..0x081E7FFF 必须全 0xFF（0x081E8000..0x081EBFFF 归原版 TTL 协议引擎）
PROTECTED_TAIL_VA = 0x081EC000  # 0x081EC000..EOF (配置页/Preset/热靴子MCU) 绝对禁止改动

EXT_RAM_BASE = 0x20180000
EXT_RAM_MAGIC = 0x58334C50      # "X3LP" (LE: 50 4C 33 58)

# STM32U5 GPIO IDR 寄存器（低电平 0 = 按下）
GPIOB_IDR = 0x42020410          # PB4=0x0010, PB5=0x0020
GPIOC_IDR = 0x42020810          # PC15=0x8000

# EXT_RAM 字段偏移表（供固件汇编与 Unicorn 测试共享，零魔数！）
OFF_MAGIC              = 0x00   # u32: 0x58334C50 ('X3LP')
OFF_ENGINE_ENABLE      = 0x04   # u8 : bit0=LED编程使能, bit1=闪光同步使能, bit2=UART推送使能, bit3=LED_ONLY静音氙气
OFF_BRAND_MASK         = 0x05   # u8 : bit0=Godox2.4G, bit1=GodoxMesh, bit2=Zhiyun, bit3=Sidande_SIS, bit4=Sidande_Nor, bit5=AmaranMesh, bit6=InkeeGC
OFF_TRIGGER_PENDING    = 0x06   # u8 : ISR 置 1 / Main 清 0
OFF_LAST_FIRE_CMD      = 0x07   # u8 : 0x09 / 0x0A / 0x21
OFF_DEBOUNCE_TICKS     = 0x08   # u8 : 20ms (4 ticks) 消抖计数
OFF_FLASH_SYNC_MODE    = 0x09   # u8 : 0=OFF, 1=HYBRID, 2=LED_ONLY
OFF_SYNC_BRAND_MASK    = 0x0A   # u8 : 闪光同步品牌掩码
OFF_SYNC_GID           = 0x0B   # u8 : 闪光同步 2.4G 目标 gid (默认 0x0A=Group A)
OFF_SYNC_PEAK_DIM      = 0x0C   # u8 : 闪光峰值亮度 0..100
OFF_SYNC_PEAK_CCT      = 0x0D   # u8 : 闪光峰值色温 0x12..0x64
OFF_SYNC_PULSE_TICKS   = 0x0E   # u16: 脉宽 (5ms ticks, 默认 12 = 60ms)
OFF_SYNC_ACTIVE_REM    = 0x10   # u16: 脉冲剩余 ticks
OFF_SYNC_BASE_DIM      = 0x12   # u8 : 回暗底亮 0..100
OFF_SYNC_BASE_CCT      = 0x13   # u8 : 回暗底色温 0x12..0x64
OFF_SYNC_FLAGS         = 0x14   # u8 : bit0=屏蔽预闪(默认 1)
OFF_CUR_BRAND_ID       = 0x15   # u8 : 0xB1 实时品牌掩码
OFF_CUR_CH_GRP         = 0x16   # u8 : 0xB1 实时通道/组
OFF_CUR_POWER_ON       = 0x17   # u8 : 0xB1 开关 0/1
OFF_CUR_DIM            = 0x18   # u8 : 0xB1 亮度 0..100
OFF_CUR_CCT            = 0x19   # u8 : 0xB1 色温 0x12..0x64
OFF_CUR_MODE           = 0x1A   # u8 : 0xB1 模式 0=OFF,1=CCT,2=HSI,3=FX
OFF_CUR_SAT            = 0x1B   # u8 : 0xB2 饱和度 0..100
OFF_CUR_HUE            = 0x1C   # u16: 0xB2 色相 0..360
OFF_CUR_FX_GRP         = 0x1E   # u8 : 0xB2 FX 组
OFF_CUR_FX_SUB         = 0x1F   # u8 : 0xB2 FX 子项/速度

OFF_TL_STATE           = 0x20   # u8 : 0=STOP, 1=PLAY, 2=PAUSE
OFF_TL_PRESET_ID       = 0x21   # u8 : 0..3
OFF_TL_CUR_STEP        = 0x22   # u8 : 0..15
OFF_TL_TOTAL_STEPS     = 0x23   # u8 : 1..16
OFF_TL_LOOP_REM        = 0x24   # u8 : 剩余循环 (0xFF=无限)
OFF_TL_STEP_APPLIED    = 0x25   # u8 : 当前步是否已发包
OFF_TL_STEP_ELAPSED    = 0x26   # u16: 当前步已过 5ms ticks
OFF_TICK_5MS_TOTAL     = 0x28   # u32: 5ms 单调计数
OFF_KEY_PB5_CNT        = 0x2C   # u8 : PB5 长按计数 (200 = 1.0s)
OFF_KEY_PC15_PB5_CNT   = 0x2D   # u8 : PC15+PB5 组合计数 (100 = 0.5s)
OFF_KEY_PB5_PB4_CNT    = 0x2E   # u8 : PB5+PB4 组合计数 (100 = 0.5s)
OFF_KEY_LATCH          = 0x2F   # u8 : bit0=PB5, bit1=PC15+PB5, bit2=PB5+PB4
OFF_CMDQ_HEAD          = 0x30   # u8 : BLE 命令队头 (Main 读)
OFF_CMDQ_TAIL          = 0x31   # u8 : BLE 命令队尾 (ISR 写)
OFF_FIRE_COUNT         = 0x32   # u8 : 累计常亮灯闪光触发计数
OFF_STATUS_REQ         = 0x33   # u8 : 1=待发 0xF0 0xB9 状态帧
OFF_TX_SEQ             = 0x34   # u8 : 上行帧序号
OFF_VER_CODE           = 0x35   # u8 : 1=C,2=S,3=N,4=F,5=O
OFF_ORPHAN_OPEN_CNT    = 0x36   # u8 : C 版孤儿页唤出计数
OFF_LAST_RF_PACKED     = 0x38   # u32: 最近 2.4G 帧打包

OFF_STEPS_BASE         = 0x40   # 16 steps × 16 B = 256 B (0x40..0x13F)
STEP_STRIDE            = 16
OFF_CMDQ_BASE          = 0x140  # 8 slots × 32 B = 256 B (0x140..0x23F)
CMDQ_STRIDE            = 32
OFF_UART_TXBUF         = 0x240  # 64 B UART TX 拼装缓冲 (0x240..0x27F)
EXT_RAM_CLEAR_SIZE     = dual.END

# Step 内部偏移（16 B）
SOFF_BRAND_MASK = 0x00
SOFF_GID        = 0x01
SOFF_MODE       = 0x02
SOFF_DIM        = 0x03
SOFF_CCT        = 0x04
SOFF_SAT        = 0x05
SOFF_HUE        = 0x06  # u16
SOFF_DUR_TICKS  = 0x08  # u16
SOFF_FLAGS      = 0x0A  # bit0=fade, bit1=wait_trig
SOFF_FX_GRP     = 0x0B
SOFF_FX_SUB     = 0x0C


def crc8_maxim(data: bytes) -> int:
    """标准 CRC-8/MAXIM-DOW（反射多项式 0x8C，初值 0x00，与原版 256B 查找表 100% 一致）。"""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0x8C
            else:
                crc >>= 1
    return crc & 0xFF


def build_uart_frame(cmd: int, payload: bytes = b"") -> bytes:
    """构造 X3Pro 原生兼容的 0xF0 扩展帧（强制 LEN <= 16，CRC-8/MAXIM-DOW）。"""
    if len(payload) > 16:
        raise ValueError("扩展帧 payload 超出 16 字节安全上限（LEN=%d）" % len(payload))
    body = bytes([0xF0, cmd & 0xFF, len(payload)]) + payload
    return body + bytes([crc8_maxim(body)])


# ===========================================================================
# 全 5 版固件规格表（所有 VA 与原字节均经 rt01~rt05 + probe01~03 一手核实）
# ===========================================================================
@dataclasses.dataclass(frozen=True)
class X3ProLedSpec:
    ver_id: str                 # "x3pro_c" / ...
    short_id: str               # "C" / "S" / "N" / "F" / "O"
    ver_code: int               # 1..5
    device_dir: str             # "x3pro" / "x3pros" / ...
    extracted_dir: str          # "X3ProC" / ...
    filename: str
    out_stem: str               # 输出文件名前缀（含设备 ID 供 G3 容器匹配）
    image_size: int
    orig_sha256: str
    needs_ble_backport: bool    # S/N/F/O=True, C=False
    has_orphan_screen: bool     # 仅 C=True

    # 核心 SRAM 符号（严格处理 F 版 -8B 与 O 版 +8B 漂移）
    g_groups: int
    g_sys_cfg: int
    g_multi: int
    g_rf_busy: int
    g_rf_txbuf: int
    huart2: int
    g_ui_focus_grp: int
    g_ui_page: int

    # 核心代码符号与 Hook 点
    rf_send2b: int
    hook_rf2_bw: int
    rf_tx2b_hw: int
    rf_send4b: int
    rf_queue_frame: int
    hook_main_5ms: int
    rf_tx_scheduler: int
    hook_ble_disp: int          # cmp r3, #0xa1; beq.w handle_A1 (6B)
    ble_disp_orig: bytes
    ble_handle_a1: int
    ble_handle_c1: int
    ble_handle_a0: int
    ble_cleanup: int
    hal_uart_transmit: int
    crc8_table: int

    # C 版独有孤儿页切屏入口
    fe_get_instance: int = 0
    goto_led_cct: int = 0

    # 模块 1: Bug #1 坐标
    bug1_patch_va: int = 0
    bug1_exit_va: int = 0

    # 模块 2: Bug #2 坐标（增量 2 处 4B + 全量孪生 1 处 2B）
    bug2_inc1_va: int = 0
    bug2_inc2_va: int = 0
    bug2_full_va: int = 0

    # 模块 3: 1800K–10000K 全量程解锁 + 滑条除数修复原位补丁表 [(va, orig_hex, new_hex, desc)]
    cct_patches: Tuple[Tuple[int, str, str, str], ...] = ()


class ModelingPatch(tuple):
    """Flash modelling lamp control. Shares the group editor, not the timeline."""


def _make_cct_patches(
    led_ren: int,
    ld_ren: int,
    click_led_min: int,
    click_mod_min: int,
    click_mod_max: int,
    drag_led_max: int,
    drag_led_max_delta: int,
    drag_mod_max: int,
    drag_led_min: int,
    drag_mod_min: int,
    ld_dmax1: int,
    ld_dmax2: int,
    ld_dmin1: int,
    ld_dmin2: int,
    ld_dmin3: int,
    ld_clk_min: int,
    ld_clk_max: int,
    rot_ccw_led: int,
    rot_ccw_m1: Tuple[int, str, str],
    rot_ccw_m2: Tuple[int, str, str],
    rot_cw_led: int,
    rot_cw_m1: Tuple[int, str, str],
    rot_cw_m2: Tuple[int, str, str],
    c_mod_card: bool = False,
) -> Tuple[Tuple[int, str, str, str], ...]:
    items: List[Tuple[int, str, str, str]] = [
        # 1-4: 内联 LED CCT 卡片渲染 (/37 -> /82, 0x12..0x64)
        (led_ren,        "a1f11c05", "a1f11205", "内联LED渲染 sub #0x1c->#0x12"),
        (led_ren + 6,    "252b",     "522b",     "内联LED渲染 cmp #0x25->#0x52(82)"),
        (led_ren + 0x3E, "2a44",     "00bf",     "内联LED渲染移除 add r2,r5 -> nop"),
        (led_ren + 0x52, "a7c867dd", "3f06e763", "内联LED渲染魔数 /37->/82 (0x63e7063f)"),
        # 5-6: lampdetail_SetView 渲染 (/32 -> 硬件 sdiv / 82)
        (ld_ren,         "a4f11c03", "a4f11203", "lampdetail渲染 sub #0x1c->#0x12"),
        (ld_ren + 8,     "002bb8bf1f335b11", "522293fbf2f300bf", "lampdetail渲染 /32->sdiv/82"),
    ]
    if c_mod_card:
        # 7: C 版独有内联造型灯 CCT 渲染（2 处）
        items.extend([
            (0x0807A05A, "a3f11c0c", "a3f1120c", "C内联造型灯渲染#1 sub #0x1c->#0x12"),
            (0x0807A06A, "6544",     "00bf",     "C内联造型灯渲染#1 add->nop"),
            (0x0807A094, "ef23b88f", "3f06e763", "C内联造型灯渲染#1 魔数 /57->/82"),
            (0x0807A1D6, "a5f11c03", "a5f11203", "C内联造型灯渲染#2 sub #0x1c->#0x12"),
            (0x0807A1E6, "1a44",     "00bf",     "C内联造型灯渲染#2 add->nop"),
            (0x0807A294, "ef23b88f", "3f06e763", "C内联造型灯渲染#2 魔数 /57->/82"),
        ])
    items.extend([
        # 8, 10, 11: 内联点击下限/上限（9 已由 Bug#1 蹦床内 cmp #0x63 完成）
        (click_led_min, "1c28", "1228", "内联点击LED '-' 下限 2800K->1800K"),
        (click_mod_min, "1c28", "1228", "内联点击造型灯 '-' 下限 2800K->1800K"),
        (click_mod_max, "5428", "6328", "内联点击造型灯 '+' 上限 8500K->10000K"),
        # 12: 内联右拖 LED 上限
        (drag_led_max,                      "412b", "642b", "内联右拖LED上限 cmp 65->100"),
        (drag_led_max + drag_led_max_delta, "4123", "6423", "内联右拖LED上限 mov 65->100"),
        # 13: 内联右拖造型灯上限
        (drag_mod_max,     "3c2b", "642b", "内联右拖造型灯上限 cmp 60->100"),
        (drag_mod_max + 6, "3c23", "6423", "内联右拖造型灯上限 mov 60->100"),
        # 14: 内联左拖 LED 下限
        (drag_led_min,      "c2f11c01", "c2f11201", "内联左拖LED下限 rsb #0x1c->#0x12"),
        (drag_led_min + 10, "1c23",     "1223",     "内联左拖LED下限 mov #0x1c->#0x12"),
        # 15: 内联左拖造型灯下限
        (drag_mod_min,      "c2f11c01", "c2f11201", "内联左拖造型灯下限 rsb #0x1c->#0x12"),
        (drag_mod_min + 10, "1c23",     "1223",     "内联左拖造型灯下限 mov #0x1c->#0x12"),
        # 16: lampdetail 右拖上限 (2 处)
        (ld_dmax1,     "3c2b", "642b", "lampdetail右拖上限#1 cmp 60->100"),
        (ld_dmax1 + 4, "3c23", "6423", "lampdetail右拖上限#1 mov 60->100"),
        (ld_dmax2,     "3c2b", "642b", "lampdetail右拖上限#2 cmp 60->100"),
        (ld_dmax2 + 4, "3c23", "6423", "lampdetail右拖上限#2 mov 60->100"),
        # 17: lampdetail 左拖下限 (3 处)
        (ld_dmin1, "c3f11c02", "c3f11202", "lampdetail左拖下限#1 rsb #0x1c->#0x12"),
        (ld_dmin2, "c3f11c02", "c3f11202", "lampdetail左拖下限#2 rsb #0x1c->#0x12"),
        (ld_dmin3, "1c23",     "1223",     "lampdetail左拖下限#3 mov #0x1c->#0x12"),
        # 18: lampdetail 点击 '-'/'+'
        (ld_clk_min, "bbf11c0f", "bbf1120f", "lampdetail点击 '-' 下限 2800K->1800K"),
        (ld_clk_max, "bbf13b0f", "bbf1630f", "lampdetail点击 '+' 上限 6000K->10000K"),
        # 19-22: 物理旋钮 CCW / CW 限幅
        (rot_ccw_led,   "1c2b",       "122b",       "旋钮CCW LED下限 2800K->1800K"),
        (rot_ccw_m1[0], rot_ccw_m1[1], rot_ccw_m1[2], "旋钮CCW 造型灯下限#1 2800K->1800K"),
        (rot_ccw_m2[0], rot_ccw_m2[1], rot_ccw_m2[2], "旋钮CCW 造型灯下限#2 2800K->1800K"),
        (rot_cw_led,    "402b",       "632b",       "旋钮CW LED上限 6500K->10000K"),
        (rot_cw_m1[0],  rot_cw_m1[1], rot_cw_m1[2], "旋钮CW 造型灯上限#1 6000K->10000K"),
        (rot_cw_m2[0],  rot_cw_m2[1], rot_cw_m2[2], "旋钮CW 造型灯上限#2 6000K->10000K"),
    ])
    # Keep wire commands separate from the user interface target. Flash
    # modelling temperature is group field 8. Field 9 is the pulse colour
    # for the stand-alone lamp mode. No matching on translated display text.
    modeling = {
        ld_ren, ld_ren + 8, click_mod_min, click_mod_max, drag_mod_max,
        drag_mod_max + 6, drag_mod_min, drag_mod_min + 10,
        ld_dmax1, ld_dmax1 + 4, ld_dmax2, ld_dmax2 + 4, ld_dmin1,
        ld_dmin2, ld_dmin3, ld_clk_min, ld_clk_max, rot_ccw_m1[0],
        rot_ccw_m2[0], rot_cw_m1[0], rot_cw_m2[0],
    }
    if c_mod_card:
        modeling.update((0x0807A05A, 0x0807A06A, 0x0807A094, 0x0807A1D6, 0x0807A1E6, 0x0807A294))
    if len(items) != len(modeling) + 11 or not modeling <= {p[0] for p in items}:
        raise ValueError("Incomplete classification of X3 Pro lamp controls")
    return tuple(ModelingPatch(item) if item[0] in modeling else item for item in items)


SPECS: Dict[str, X3ProLedSpec] = {
    "x3pro_c": X3ProLedSpec(
        ver_id="x3pro_c", short_id="C", ver_code=1,
        device_dir="x3pro", extracted_dir="X3ProC",
        filename="X3pro_C_v1.22_app.bin",
        out_stem="X3pro_C_v1.22_app_ledprog",
        image_size=1_941_020,
        orig_sha256="2e2b8a3b5ff70e62c4acddc406b055ea2625e4833a213e81863f96c0da5a911b",
        needs_ble_backport=False, has_orphan_screen=True,
        g_groups=0x20001644, g_sys_cfg=0x20001744, g_multi=0x200010D4,
        g_rf_busy=0x20001998, g_rf_txbuf=0x20001D14, huart2=0x20001FD8,
        g_ui_focus_grp=0x20000FAE, g_ui_page=0x20000087,
        rf_send2b=0x0802CAC0, hook_rf2_bw=0x0802CAD0, rf_tx2b_hw=0x0802EE2C,
        rf_send4b=0x0802CADC, rf_queue_frame=0x0802EF90,
        hook_main_5ms=0x0802B2CA, rf_tx_scheduler=0x0802C4D4,
        hook_ble_disp=0x08022298, ble_disp_orig=bytes.fromhex("a12b00f09f80"),
        ble_handle_a1=0x080223DC, ble_handle_c1=0x080224A2,
        ble_handle_a0=0x080222AA, ble_cleanup=0x080220AE,
        hal_uart_transmit=0x08037144, crc8_table=0x080B2074,
        fe_get_instance=0x0809DC9C, goto_led_cct=0x0803E87C,
        bug1_patch_va=0x08087AB4, bug1_exit_va=0x08087674,
        bug2_inc1_va=0x0802D294, bug2_inc2_va=0x0802D2A6, bug2_full_va=0x0802D7C8,
        cct_patches=_make_cct_patches(
            led_ren=0x0807B5CA, ld_ren=0x0807DE74,
            click_led_min=0x0808774C, click_mod_min=0x08087C38, click_mod_max=0x08087C78,
            drag_led_max=0x08086986, drag_led_max_delta=4, drag_mod_max=0x08086934,
            drag_led_min=0x08086B9C, drag_mod_min=0x08086C78,
            ld_dmax1=0x0807FCB6, ld_dmax2=0x0807FCE0,
            ld_dmin1=0x0807FD3A, ld_dmin2=0x0807FD5E, ld_dmin3=0x0807FD6E,
            ld_clk_min=0x0807FEB0, ld_clk_max=0x0807FEF8,
            rot_ccw_led=0x08028B82,
            rot_ccw_m1=(0x08028D22, "1c29", "1229"),
            rot_ccw_m2=(0x08028ED2, "1c2a", "122a"),
            rot_cw_led=0x08029530,
            rot_cw_m1=(0x0802969A, "3b29", "6329"),
            rot_cw_m2=(0x08029876, "3b2a", "632a"),
            c_mod_card=True,
        ),
    ),
    "x3pro_s": X3ProLedSpec(
        ver_id="x3pro_s", short_id="S", ver_code=2,
        device_dir="x3pros", extracted_dir="X3ProS",
        filename="X3pro_S_v1.11_app.bin",
        out_stem="X3pro_S_v1.11_app_ledprog",
        image_size=1_931_868,
        orig_sha256="4b3465cab7975749dd3d109aa1b6f60ee065402869aa88d7b007325def90e103",
        needs_ble_backport=True, has_orphan_screen=False,
        g_groups=0x20001644, g_sys_cfg=0x20001744, g_multi=0x200010D4,
        g_rf_busy=0x20001998, g_rf_txbuf=0x20001D14, huart2=0x20001FD8,
        g_ui_focus_grp=0x20000FAE, g_ui_page=0x20000087,
        rf_send2b=0x0802CB40, hook_rf2_bw=0x0802CB50, rf_tx2b_hw=0x0802EEAC,
        rf_send4b=0x0802CB5C, rf_queue_frame=0x0802F010,
        hook_main_5ms=0x0802B35E, rf_tx_scheduler=0x0802C540,
        hook_ble_disp=0x08022290, ble_disp_orig=bytes.fromhex("a12b00f08580"),
        ble_handle_a1=0x080223A0, ble_handle_c1=0x08022428,
        ble_handle_a0=0x080222A2, ble_cleanup=0x080220A6,
        hal_uart_transmit=0x0803719C, crc8_table=0x080AF908,
        bug1_patch_va=0x0808558E, bug1_exit_va=0x0808500C,
        bug2_inc1_va=0x0802D314, bug2_inc2_va=0x0802D326, bug2_full_va=0x0802D848,
        cct_patches=_make_cct_patches(
            led_ren=0x08079362, ld_ren=0x0807BC7C,
            click_led_min=0x08085304, click_mod_min=0x08085564, click_mod_max=0x0808563C,
            drag_led_max=0x080842DA, drag_led_max_delta=6, drag_mod_max=0x08084338,
            drag_led_min=0x08084528, drag_mod_min=0x0808447A,
            ld_dmax1=0x0807DA82, ld_dmax2=0x0807DAAC,
            ld_dmin1=0x0807DB06, ld_dmin2=0x0807DB2A, ld_dmin3=0x0807DB3A,
            ld_clk_min=0x0807DC7C, ld_clk_max=0x0807DCC4,
            rot_ccw_led=0x08028C0C,
            rot_ccw_m1=(0x08028DAA, "1c29", "1229"),
            rot_ccw_m2=(0x08028F5A, "1c2a", "122a"),
            rot_cw_led=0x080295A8,
            rot_cw_m1=(0x08029712, "3b29", "6329"),
            rot_cw_m2=(0x080298EE, "3b2a", "632a"),
        ),
    ),
    "x3pro_n": X3ProLedSpec(
        ver_id="x3pro_n", short_id="N", ver_code=3,
        device_dir="x3pron", extracted_dir="X3ProN",
        filename="X3pro_N_v1.14_app.bin",
        out_stem="X3pro_N_v1.14_app_ledprog",
        image_size=1_939_048,
        orig_sha256="3ecbd50941f218c28969904ad587616ad99e7d0386b7b2feeb0c138be29ba0e5",
        needs_ble_backport=True, has_orphan_screen=False,
        g_groups=0x20001644, g_sys_cfg=0x20001744, g_multi=0x200010D4,
        g_rf_busy=0x20001998, g_rf_txbuf=0x20001D14, huart2=0x20001FD8,
        g_ui_focus_grp=0x20000FAE, g_ui_page=0x20000087,
        rf_send2b=0x0802CA78, hook_rf2_bw=0x0802CA88, rf_tx2b_hw=0x0802EE00,
        rf_send4b=0x0802CA94, rf_queue_frame=0x0802EF6C,
        hook_main_5ms=0x0802B296, rf_tx_scheduler=0x0802C490,
        hook_ble_disp=0x08022290, ble_disp_orig=bytes.fromhex("a12b00f08580"),
        ble_handle_a1=0x080223A0, ble_handle_c1=0x08022426,
        ble_handle_a0=0x080222A2, ble_cleanup=0x080220A6,
        hal_uart_transmit=0x080370F4, crc8_table=0x080AFCB0,
        bug1_patch_va=0x08085752, bug1_exit_va=0x08085308,
        bug2_inc1_va=0x0802D24C, bug2_inc2_va=0x0802D25E, bug2_full_va=0x0802D780,
        cct_patches=_make_cct_patches(
            led_ren=0x080794EE, ld_ren=0x0807BE0C,
            click_led_min=0x080853E0, click_mod_min=0x080858E0, click_mod_max=0x0808591E,
            drag_led_max=0x08084612, drag_led_max_delta=4, drag_mod_max=0x080845C0,
            drag_led_min=0x08084828, drag_mod_min=0x08084904,
            ld_dmax1=0x0807DC42, ld_dmax2=0x0807DC6C,
            ld_dmin1=0x0807DCC6, ld_dmin2=0x0807DCEA, ld_dmin3=0x0807DCFA,
            ld_clk_min=0x0807DE3C, ld_clk_max=0x0807DE84,
            rot_ccw_led=0x08027FB8,
            rot_ccw_m1=(0x080283C8, "1c2a", "122a"),
            rot_ccw_m2=(0x0802857E, "1c2a", "122a"),
            rot_cw_led=0x0802881C,
            rot_cw_m1=(0x08028BFE, "3b2a", "632a"),
            rot_cw_m2=(0x08028EC2, "3b2a", "632a"),
        ),
    ),
    "x3pro_f": X3ProLedSpec(
        ver_id="x3pro_f", short_id="F", ver_code=4,
        device_dir="x3prof", extracted_dir="X3ProF",
        filename="X3pro_F_v1.08_app.bin",
        out_stem="X3pro_F_v1.08_app_ledprog",
        image_size=1_935_892,
        orig_sha256="182ddff907ed7554492b477da10beb97616ec4d319b4ffe3d0b2de6a5d7cafa8",
        needs_ble_backport=True, has_orphan_screen=False,
        # F 版 -8B 漂移: g_rf_busy / g_rf_txbuf / huart2
        g_groups=0x20001644, g_sys_cfg=0x20001744, g_multi=0x200010D4,
        g_rf_busy=0x20001990, g_rf_txbuf=0x20001D0C, huart2=0x20001FD0,
        g_ui_focus_grp=0x20000FAE, g_ui_page=0x20000087,
        rf_send2b=0x0802CADC, hook_rf2_bw=0x0802CAEC, rf_tx2b_hw=0x0802EE48,
        rf_send4b=0x0802CAF8, rf_queue_frame=0x0802EFAC,
        hook_main_5ms=0x0802B33E, rf_tx_scheduler=0x0802C51C,
        hook_ble_disp=0x080222E0, ble_disp_orig=bytes.fromhex("a12b00f08780"),
        ble_handle_a1=0x080223F4, ble_handle_c1=0x0802247A,
        ble_handle_a0=0x080222F2, ble_cleanup=0x080220EA,
        hal_uart_transmit=0x08037124, crc8_table=0x080AF7C0,
        bug1_patch_va=0x08085320, bug1_exit_va=0x08084EDC,
        bug2_inc1_va=0x0802D2B0, bug2_inc2_va=0x0802D2C2, bug2_full_va=0x0802D7E4,
        cct_patches=_make_cct_patches(
            led_ren=0x08079216, ld_ren=0x0807BB30,
            click_led_min=0x08084FB4, click_mod_min=0x080854A4, click_mod_max=0x080854E4,
            drag_led_max=0x080841D2, drag_led_max_delta=4, drag_mod_max=0x08084180,
            drag_led_min=0x080843E8, drag_mod_min=0x080844C4,
            ld_dmax1=0x0807D962, ld_dmax2=0x0807D98C,
            ld_dmin1=0x0807D9E6, ld_dmin2=0x0807DA0A, ld_dmin3=0x0807DA1A,
            ld_clk_min=0x0807DB5C, ld_clk_max=0x0807DBA4,
            rot_ccw_led=0x08028BDA,
            rot_ccw_m1=(0x08028C58, "1c29", "1229"),
            rot_ccw_m2=(0x08028F46, "1c2a", "122a"),
            rot_cw_led=0x08029584,
            rot_cw_m1=(0x080296EE, "3b29", "6329"),
            rot_cw_m2=(0x080298BC, "3b2a", "632a"),
        ),
    ),
    "x3pro_o": X3ProLedSpec(
        ver_id="x3pro_o", short_id="O", ver_code=5,
        device_dir="x3proo", extracted_dir="X3ProO",
        filename="X3pro_O_v1.08_app.bin",
        out_stem="X3pro_O_v1.08_app_ledprog",
        image_size=1_931_404,
        orig_sha256="875206b6716e1c3f81b4d6306a3433c4efcea9834b78ca97dd48784e2da1606d",
        needs_ble_backport=True, has_orphan_screen=False,
        # O 版 +8B 漂移: g_groups / g_sys_cfg / g_multi / g_ui_focus_grp
        g_groups=0x2000164C, g_sys_cfg=0x2000174C, g_multi=0x200010DC,
        g_rf_busy=0x20001998, g_rf_txbuf=0x20001D14, huart2=0x20001FD8,
        g_ui_focus_grp=0x20000FB6, g_ui_page=0x20000087,
        rf_send2b=0x0802CA84, hook_rf2_bw=0x0802CA94, rf_tx2b_hw=0x0802EDF0,
        rf_send4b=0x0802CAA0, rf_queue_frame=0x0802EF54,
        hook_main_5ms=0x0802B2E6, rf_tx_scheduler=0x0802C4C8,
        hook_ble_disp=0x080222E0, ble_disp_orig=bytes.fromhex("a12b00f08780"),
        ble_handle_a1=0x080223F4, ble_handle_c1=0x0802247A,
        ble_handle_a0=0x080222F2, ble_cleanup=0x080220EA,
        hal_uart_transmit=0x080370FC, crc8_table=0x080AF860,
        bug1_patch_va=0x080853B6, bug1_exit_va=0x08084EF8,
        bug2_inc1_va=0x0802D258, bug2_inc2_va=0x0802D26A, bug2_full_va=0x0802D78C,
        cct_patches=_make_cct_patches(
            led_ren=0x08079282, ld_ren=0x0807BB9C,
            click_led_min=0x08084FD0, click_mod_min=0x08085556, click_mod_max=0x080855BE,
            drag_led_max=0x080841EA, drag_led_max_delta=4, drag_mod_max=0x08084198,
            drag_led_min=0x08084400, drag_mod_min=0x080844DC,
            ld_dmax1=0x0807D9C6, ld_dmax2=0x0807D9F0,
            ld_dmin1=0x0807DA4A, ld_dmin2=0x0807DA6E, ld_dmin3=0x0807DA7E,
            ld_clk_min=0x0807DBC0, ld_clk_max=0x0807DC08,
            rot_ccw_led=0x08028BC4,
            rot_ccw_m1=(0x08028D62, "1c29", "1229"),
            rot_ccw_m2=(0x08028F12, "1c2a", "122a"),
            rot_cw_led=0x08029560,
            rot_cw_m1=(0x080296CA, "3b29", "6329"),
            rot_cw_m2=(0x080298A6, "3b2a", "632a"),
        ),
    ),
}

ALIASES = {
    "c": "x3pro_c", "x3pro": "x3pro_c", "x3proc": "x3pro_c",
    "s": "x3pro_s", "x3pros": "x3pro_s",
    "n": "x3pro_n", "x3pron": "x3pro_n",
    "f": "x3pro_f", "x3prof": "x3pro_f",
    "o": "x3pro_o", "x3proo": "x3pro_o",
}


def resolve_ver_id(name: str) -> str:
    k = name.strip().lower()
    k = ALIASES.get(k, k)
    if k not in SPECS:
        raise ValueError("未知版本 %r，可选: %s" % (name, ", ".join(SPECS.keys())))
    return k


def find_official_firmware(spec: X3ProLedSpec, root: str = _ROOT) -> str:
    """自动从 devices/<id>/firmware/ 或 work/godox_official_fw/extracted/X3Pro*/ 查找原版镜像。"""
    candidates = [
        os.path.join(root, "devices", spec.device_dir, "firmware", spec.filename),
        os.path.join(root, "work", "godox_official_fw", "extracted", spec.extracted_dir, spec.filename),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    raise FileNotFoundError("找不到 %s 原版固件，已检查: %s" % (spec.ver_id, candidates))


# ===========================================================================
# 轻量 Thumb-2 汇编器（支持 16/32 位指令、标签回填与 32 位地址加载）
# ===========================================================================
_COND_CODE = {
    "beq": 0x0, "bne": 0x1, "bcs": 0x2, "bhs": 0x2, "bcc": 0x3, "blo": 0x3,
    "bmi": 0x4, "bpl": 0x5, "bvs": 0x6, "bvc": 0x7, "bhi": 0x8, "bls": 0x9,
    "bge": 0xA, "blt": 0xB, "bgt": 0xC, "ble": 0xD,
}


def _h(v: int) -> bytes:
    return struct.pack("<H", v & 0xFFFF)


def _hh(hw1: int, hw2: int) -> bytes:
    return struct.pack("<HH", hw1 & 0xFFFF, hw2 & 0xFFFF)


class Thumb2Asm:
    def __init__(self, base: int):
        self.base = base
        self.buf = bytearray()
        self.labels: Dict[str, int] = {}
        self.fix: List[Tuple[str, int, object, int]] = []

    def here(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str) -> None:
        if name in self.labels:
            raise ValueError("重复标签: %s" % name)
        self.labels[name] = self.here()

    def align(self, n: int = 4, pad_byte: int = 0x00) -> None:
        while (self.here() % n) != 0:
            if (self.here() % 2) == 0 and (n - (self.here() % n)) >= 2 and pad_byte == 0xBF:
                self.nop()
            else:
                self.buf.append(pad_byte & 0xFF)

    def emit(self, b: bytes) -> None:
        self.buf += b

    def word(self, v: int) -> None:
        self.emit(struct.pack("<I", v & 0xFFFFFFFF))

    # --- 16 位指令 ---------------------------------------------------------
    def nop(self) -> None:
        self.emit(b"\x00\xbf")

    def movs(self, rd: int, imm8: int) -> None:
        assert 0 <= rd <= 7 and 0 <= imm8 <= 0xFF
        self.emit(_h(0x2000 | (rd << 8) | imm8))

    def mov(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 15 and 0 <= rm <= 15
        d = (rd >> 3) & 1
        self.emit(_h(0x4600 | (d << 7) | (rm << 3) | (rd & 7)))

    def cmp_imm(self, rn: int, imm8: int) -> None:
        assert 0 <= rn <= 7 and 0 <= imm8 <= 0xFF
        self.emit(_h(0x2800 | (rn << 8) | imm8))

    def cmp_reg(self, rn: int, rm: int) -> None:
        if rn <= 7 and rm <= 7:
            self.emit(_h(0x4280 | (rm << 3) | rn))
        else:
            n = (rn >> 3) & 1
            self.emit(_h(0x4500 | (n << 7) | (rm << 3) | (rn & 7)))

    def adds_imm3(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm3 <= 7
        self.emit(_h(0x1C00 | (imm3 << 6) | (rn << 3) | rd))

    def subs_imm3(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm3 <= 7
        self.emit(_h(0x1E00 | (imm3 << 6) | (rn << 3) | rd))

    def adds_imm8(self, rdn: int, imm8: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
        self.emit(_h(0x3000 | (rdn << 8) | imm8))

    def subs_imm8(self, rdn: int, imm8: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
        self.emit(_h(0x3800 | (rdn << 8) | imm8))

    def add_reg(self, rdn: int, rm: int) -> None:
        dn = (rdn >> 3) & 1
        self.emit(_h(0x4400 | (dn << 7) | (rm << 3) | (rdn & 7)))

    def adds_reg(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x1800 | (rm << 6) | (rn << 3) | rd))

    def subs_reg(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x1A00 | (rm << 6) | (rn << 3) | rd))

    def lsls_imm(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 0 <= imm5 <= 31
        self.emit(_h(0x0000 | (imm5 << 6) | (rm << 3) | rd))

    def lsrs_imm(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 1 <= imm5 <= 31
        self.emit(_h(0x0800 | (imm5 << 6) | (rm << 3) | rd))

    def ands(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4000 | (rm << 3) | rdn))

    def eors(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4040 | (rm << 3) | rdn))

    def orrs(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4300 | (rm << 3) | rdn))

    def bics(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4380 | (rm << 3) | rdn))

    def tst(self, rn: int, rm: int) -> None:
        assert 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4200 | (rm << 3) | rn))

    def uxtb(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit(_h(0xB2C0 | (rm << 3) | rd))

    def uxth(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit(_h(0xB280 | (rm << 3) | rd))

    def ldrb(self, rt: int, rn: int, imm5: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
        self.emit(_h(0x7800 | (imm5 << 6) | (rn << 3) | rt))

    def strb(self, rt: int, rn: int, imm5: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
        self.emit(_h(0x7000 | (imm5 << 6) | (rn << 3) | rt))

    def ldrb_reg(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x5C00 | (rm << 6) | (rn << 3) | rt))

    def strb_reg(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x5400 | (rm << 6) | (rn << 3) | rt))

    def ldrh(self, rt: int, rn: int, off: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and off % 2 == 0 and 0 <= off <= 62
        self.emit(_h(0x8800 | ((off // 2) << 6) | (rn << 3) | rt))

    def strh(self, rt: int, rn: int, off: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and off % 2 == 0 and 0 <= off <= 62
        self.emit(_h(0x8000 | ((off // 2) << 6) | (rn << 3) | rt))

    def ldr(self, rt: int, rn: int, off: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and off % 4 == 0 and 0 <= off <= 124
        self.emit(_h(0x6800 | ((off // 4) << 6) | (rn << 3) | rt))

    def str(self, rt: int, rn: int, off: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and off % 4 == 0 and 0 <= off <= 124
        self.emit(_h(0x6000 | ((off // 4) << 6) | (rn << 3) | rt))

    def ldr_sp(self, rt: int, off: int = 0) -> None:
        assert 0 <= rt <= 7 and off % 4 == 0 and 0 <= off <= 1020
        self.emit(_h(0x9800 | (rt << 8) | (off // 4)))

    def str_sp(self, rt: int, off: int = 0) -> None:
        assert 0 <= rt <= 7 and off % 4 == 0 and 0 <= off <= 1020
        self.emit(_h(0x9000 | (rt << 8) | (off // 4)))

    def sub_sp(self, imm: int) -> None:
        assert 0 <= imm <= 0x1FC and imm % 4 == 0
        self.emit(_h(0xB080 | (imm // 4)))

    def add_sp(self, imm: int) -> None:
        assert 0 <= imm <= 0x1FC and imm % 4 == 0
        self.emit(_h(0xB000 | (imm // 4)))

    def push(self, low_mask: int, lr: bool = False) -> None:
        self.emit(_h(0xB400 | (0x100 if lr else 0) | (low_mask & 0xFF)))

    def pop(self, low_mask: int, pc: bool = False) -> None:
        self.emit(_h(0xBC00 | (0x100 if pc else 0) | (low_mask & 0xFF)))

    def bx_lr(self) -> None:
        self.emit(_h(0x4770))

    def blx(self, rm: int) -> None:
        assert 0 <= rm <= 14
        self.emit(_h(0x4780 | (rm << 3)))

    # --- 32 位指令 ---------------------------------------------------------
    def movw(self, rd: int, imm16: int) -> None:
        imm16 &= 0xFFFF
        imm4 = (imm16 >> 12) & 0xF
        i = (imm16 >> 11) & 1
        imm3 = (imm16 >> 8) & 0x7
        imm8 = imm16 & 0xFF
        self.emit(_hh(0xF240 | (i << 10) | imm4, (imm3 << 12) | ((rd & 0xF) << 8) | imm8))

    def movt(self, rd: int, imm16: int) -> None:
        imm16 &= 0xFFFF
        imm4 = (imm16 >> 12) & 0xF
        i = (imm16 >> 11) & 1
        imm3 = (imm16 >> 8) & 0x7
        imm8 = imm16 & 0xFF
        self.emit(_hh(0xF2C0 | (i << 10) | imm4, (imm3 << 12) | ((rd & 0xF) << 8) | imm8))

    def mov32(self, rd: int, val: int) -> None:
        self.movw(rd, val & 0xFFFF)
        self.movt(rd, (val >> 16) & 0xFFFF)

    def mov32_label(self, rd: int, label: str) -> None:
        off = len(self.buf)
        self.emit(b"\x00" * 8)
        self.fix.append(("mov32", off, label, rd))

    def push_w(self, regmask: int) -> None:
        self.emit(_hh(0xE92D, regmask & 0xFFFF))

    def pop_w(self, regmask: int) -> None:
        self.emit(_hh(0xE8BD, regmask & 0xFFFF))

    def ldrb_w(self, rt: int, rn: int, imm12: int = 0) -> None:
        assert 0 <= imm12 <= 0xFFF
        self.emit(_hh(0xF890 | (rn & 0xF), ((rt & 0xF) << 12) | imm12))

    def strb_w(self, rt: int, rn: int, imm12: int = 0) -> None:
        assert 0 <= imm12 <= 0xFFF
        self.emit(_hh(0xF880 | (rn & 0xF), ((rt & 0xF) << 12) | imm12))

    def ldrh_w(self, rt: int, rn: int, imm12: int = 0) -> None:
        assert 0 <= imm12 <= 0xFFF
        self.emit(_hh(0xF8B0 | (rn & 0xF), ((rt & 0xF) << 12) | imm12))

    def strh_w(self, rt: int, rn: int, imm12: int = 0) -> None:
        assert 0 <= imm12 <= 0xFFF
        self.emit(_hh(0xF8A0 | (rn & 0xF), ((rt & 0xF) << 12) | imm12))

    def ldr_w(self, rt: int, rn: int, imm12: int = 0) -> None:
        assert 0 <= imm12 <= 0xFFF
        self.emit(_hh(0xF8D0 | (rn & 0xF), ((rt & 0xF) << 12) | imm12))

    def str_w(self, rt: int, rn: int, imm12: int = 0) -> None:
        assert 0 <= imm12 <= 0xFFF
        self.emit(_hh(0xF8C0 | (rn & 0xF), ((rt & 0xF) << 12) | imm12))

    def addw(self, rd: int, rn: int, imm12: int) -> None:
        assert 0 <= imm12 <= 0xFFF
        i = (imm12 >> 11) & 1
        imm3 = (imm12 >> 8) & 7
        imm8 = imm12 & 0xFF
        self.emit(_hh(0xF200 | (i << 10) | (rn & 0xF), (imm3 << 12) | ((rd & 0xF) << 8) | imm8))

    def subw(self, rd: int, rn: int, imm12: int) -> None:
        assert 0 <= imm12 <= 0xFFF
        i = (imm12 >> 11) & 1
        imm3 = (imm12 >> 8) & 7
        imm8 = imm12 & 0xFF
        self.emit(_hh(0xF2A0 | (i << 10) | (rn & 0xF), (imm3 << 12) | ((rd & 0xF) << 8) | imm8))

    def and_imm8(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 0xFF
        self.emit(_hh(0xF000 | (rn & 0xF), ((rd & 0xF) << 8) | imm8))

    def orr_imm8(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 0xFF
        self.emit(_hh(0xF040 | (rn & 0xF), ((rd & 0xF) << 8) | imm8))

    def bic_imm8(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 0xFF
        self.emit(_hh(0xF020 | (rn & 0xF), ((rd & 0xF) << 8) | imm8))

    def tst_imm8(self, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 0xFF
        self.emit(_hh(0xF010 | (rn & 0xF), 0x0F00 | imm8))

    def mul(self, rd: int, rn: int, rm: int) -> None:
        self.emit(_hh(0xFB00 | (rn & 0xF), 0xF000 | ((rd & 0xF) << 8) | (rm & 0xF)))

    def udiv(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= rm <= 12
        self.emit(_hh(0xFBB0 | rn, 0xF0F0 | (rd << 8) | rm))

    # --- 分支指令 ----------------------------------------------------------
    def b_short(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("b16", off, target, 0))

    def bcond_w(self, cond: str, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("bcond32", off, target, _COND_CODE[cond]))

    def beq_w(self, target) -> None: self.bcond_w("beq", target)
    def bne_w(self, target) -> None: self.bcond_w("bne", target)
    def bhi_w(self, target) -> None: self.bcond_w("bhi", target)
    def bls_w(self, target) -> None: self.bcond_w("bls", target)
    def bcs_w(self, target) -> None: self.bcond_w("bcs", target)
    def bcc_w(self, target) -> None: self.bcond_w("bcc", target)
    def blo_w(self, target) -> None: self.bcond_w("blo", target)
    def bhs_w(self, target) -> None: self.bcond_w("bhs", target)

    def b_w(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("bw", off, target, 0))

    def bl(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("bl", off, target, 0))

    # --- 回填与编码 --------------------------------------------------------
    def _resolve(self, target) -> int:
        if isinstance(target, str):
            if target not in self.labels:
                raise ValueError("未定义标签: %s" % target)
            return self.labels[target]
        return int(target)

    @staticmethod
    def enc_bw(src: int, dst: int) -> bytes:
        off = dst - (src + 4)
        if (off & 1) or not (-(1 << 24) <= off < (1 << 24)):
            raise ValueError("B.W 越界: 0x%08X -> 0x%08X (%d)" % (src, dst, off))
        s = (off >> 24) & 1
        i1 = (off >> 23) & 1
        i2 = (off >> 22) & 1
        j1 = (1 ^ i1) ^ s
        j2 = (1 ^ i2) ^ s
        imm10 = (off >> 12) & 0x3FF
        imm11 = (off >> 1) & 0x7FF
        return _hh(0xF000 | (s << 10) | imm10, 0x9000 | (j1 << 13) | (j2 << 11) | imm11)

    @staticmethod
    def enc_bl(src: int, dst: int) -> bytes:
        off = dst - (src + 4)
        if (off & 1) or not (-(1 << 24) <= off < (1 << 24)):
            raise ValueError("BL 越界: 0x%08X -> 0x%08X (%d)" % (src, dst, off))
        s = (off >> 24) & 1
        i1 = (off >> 23) & 1
        i2 = (off >> 22) & 1
        j1 = (1 ^ i1) ^ s
        j2 = (1 ^ i2) ^ s
        imm10 = (off >> 12) & 0x3FF
        imm11 = (off >> 1) & 0x7FF
        return _hh(0xF000 | (s << 10) | imm10, 0xD000 | (j1 << 13) | (j2 << 11) | imm11)

    @staticmethod
    def enc_bcond_w(src: int, dst: int, cond: int) -> bytes:
        # Thumb-2 B<cond>.W T3 (±1 MB): S:J2:J1:imm6:imm11:0
        off = dst - (src + 4)
        if (off & 1) or not (-(1 << 20) <= off < (1 << 20)):
            raise ValueError("B<cond>.W 越界: 0x%08X -> 0x%08X (%d)" % (src, dst, off))
        s = (off >> 20) & 1
        j2 = (off >> 19) & 1
        j1 = (off >> 18) & 1
        imm6 = (off >> 12) & 0x3F
        imm11 = (off >> 1) & 0x7FF
        return _hh(0xF000 | (s << 10) | (cond << 6) | imm6,
                   0x8000 | (j1 << 13) | (j2 << 11) | imm11)

    @staticmethod
    def _enc_movw(rd: int, imm16: int) -> bytes:
        imm4 = (imm16 >> 12) & 0xF
        i = (imm16 >> 11) & 1
        imm3 = (imm16 >> 8) & 0x7
        imm8 = imm16 & 0xFF
        return _hh(0xF240 | (i << 10) | imm4, (imm3 << 12) | ((rd & 0xF) << 8) | imm8)

    @staticmethod
    def _enc_movt(rd: int, imm16: int) -> bytes:
        imm4 = (imm16 >> 12) & 0xF
        i = (imm16 >> 11) & 1
        imm3 = (imm16 >> 8) & 0x7
        imm8 = imm16 & 0xFF
        return _hh(0xF2C0 | (i << 10) | imm4, (imm3 << 12) | ((rd & 0xF) << 8) | imm8)

    def build(self) -> bytes:
        for kind, off, target, extra in self.fix:
            tgt = self._resolve(target)
            addr = self.base + off
            if kind == "bw":
                self.buf[off:off + 4] = self.enc_bw(addr, tgt)
            elif kind == "bl":
                self.buf[off:off + 4] = self.enc_bl(addr, tgt)
            elif kind == "bcond32":
                self.buf[off:off + 4] = self.enc_bcond_w(addr, tgt, extra)
            elif kind == "b16":
                imm = tgt - (addr + 4)
                if (imm & 1) or not (-2048 <= imm <= 2046):
                    raise ValueError("B16 越界: 0x%08X -> 0x%08X (%d)" % (addr, tgt, imm))
                self.buf[off:off + 2] = _h(0xE000 | ((imm // 2) & 0x7FF))
            elif kind == "mov32":
                rd = extra
                self.buf[off:off + 4] = self._enc_movw(rd, tgt & 0xFFFF)
                self.buf[off + 4:off + 8] = self._enc_movt(rd, (tgt >> 16) & 0xFFFF)
            else:
                raise ValueError("未知回填类型 %s" % kind)
        return bytes(self.buf)


# ===========================================================================
# 4 套开箱即用内置灯光编程预设（16B/step，按小端打包写入 Flash 常量表）
# ===========================================================================
def _pack_step(brand_mask: int, gid: int, mode: int, dim: int, cct: int,
               sat: int, hue: int, dur_ticks: int, flags: int = 0,
               fx_grp: int = 0, fx_sub: int = 0) -> bytes:
    return struct.pack(
        "<BBBBBBHHBBB3s",
        brand_mask & 0xFF,
        gid & 0xFF,
        mode & 0xFF,
        dim & 0xFF,
        cct & 0xFF,
        sat & 0xFF,
        hue & 0xFFFF,
        dur_ticks & 0xFFFF,
        flags & 0xFF,
        fx_grp & 0xFF,
        fx_sub & 0xFF,
        b"\x00\x00\x00",
    )


# 每个预设在 Flash 占 4 + 6*16 = 100 字节（头部: total_steps, loop_cnt, sync_mode, pad）
# 预设 0: 常亮灯快门单次闪光同步模式（待命底亮 0% -> 100% 闪光 60ms -> 回暗 0%）
# 预设 1: 3 连高速频闪编程（100% 35ms / 0% 45ms ×3 循环）
# 预设 2: 冷暖色温呼吸渐变编程（2700K <-> 5600K <-> 8500K 柔和步进）
# 预设 3: 影视 FX 闪电/警灯多步编程（冷白爆闪 + 红蓝交替步进）
PRESET_DEFS = [
    # Preset 0: 常亮灯快门单次闪光同步（2 步演示：底亮 0% 100ms / 峰值 100% 5600K 60ms）
    (2, 0xFF, 1, [
        _pack_step(0x0F, 0x0A, 0, 0,   0x38, 0,   0,   20, flags=0x02),
        _pack_step(0x0F, 0x0A, 1, 100, 0x38, 0,   0,   12, flags=0x00),
    ]),
    # Preset 1: 3 连高速频闪（100% 35ms=7t / 0% 45ms=9t × 3）
    (6, 0xFF, 1, [
        _pack_step(0x0F, 0x0A, 1, 100, 0x38, 0, 0, 7, flags=0x00),
        _pack_step(0x0F, 0x0A, 0, 0,   0x38, 0, 0, 9, flags=0x00),
        _pack_step(0x0F, 0x0A, 1, 100, 0x38, 0, 0, 7, flags=0x00),
        _pack_step(0x0F, 0x0A, 0, 0,   0x38, 0, 0, 9, flags=0x00),
        _pack_step(0x0F, 0x0A, 1, 100, 0x38, 0, 0, 7, flags=0x00),
        _pack_step(0x0F, 0x0A, 0, 0,   0x38, 0, 0, 9, flags=0x00),
    ]),
    # Preset 2: 冷暖色温呼吸渐变（2700K <-> 5600K <-> 8500K, flags=1 渐变）
    (6, 0xFF, 1, [
        _pack_step(0x0F, 0x0A, 1, 60,  0x1B, 0, 0, 60, flags=0x01),
        _pack_step(0x0F, 0x0A, 1, 80,  0x2A, 0, 0, 60, flags=0x01),
        _pack_step(0x0F, 0x0A, 1, 100, 0x38, 0, 0, 60, flags=0x01),
        _pack_step(0x0F, 0x0A, 1, 100, 0x48, 0, 0, 60, flags=0x01),
        _pack_step(0x0F, 0x0A, 1, 80,  0x55, 0, 0, 60, flags=0x01),
        _pack_step(0x0F, 0x0A, 1, 60,  0x38, 0, 0, 60, flags=0x01),
    ]),
    # Preset 3: 影视 FX 闪电 + 警灯红蓝多步
    (6, 0xFF, 1, [
        _pack_step(0x0F, 0x0A, 3, 100, 0x5A, 0,   0,   8,  flags=0x00, fx_grp=1, fx_sub=3),
        _pack_step(0x0F, 0x0A, 0, 0,   0x5A, 0,   0,   12, flags=0x00, fx_grp=1, fx_sub=3),
        _pack_step(0x0F, 0x0A, 3, 100, 0x64, 0,   0,   6,  flags=0x00, fx_grp=1, fx_sub=3),
        _pack_step(0x0F, 0x0A, 2, 100, 0x38, 100, 0,   24, flags=0x00, fx_grp=5, fx_sub=2),
        _pack_step(0x0F, 0x0A, 2, 100, 0x38, 100, 240, 24, flags=0x00, fx_grp=5, fx_sub=2),
        _pack_step(0x0F, 0x0A, 2, 100, 0x38, 100, 0,   24, flags=0x00, fx_grp=5, fx_sub=2),
    ]),
]

PRESET_SLOT_STRIDE = 100        # 4B header + 6*16B steps = 100 B


def _build_presets_blob() -> bytes:
    blob = bytearray()
    for total_steps, loop_cnt, sync_mode, steps in PRESET_DEFS:
        assert len(steps) == total_steps and total_steps <= 6
        entry = bytearray(struct.pack("<BBBB", total_steps, loop_cnt, sync_mode, 0))
        for s in steps:
            entry += s
        while len(entry) < PRESET_SLOT_STRIDE:
            entry += b"\x00"
        blob += entry
    return bytes(blob)


# ===========================================================================
# 模块 1: 52B 通用 Bug #1 蹦床（严格放在 0x081D0000，与 DECISION.md 3.1 逐字节一致）
# ===========================================================================
def build_bug1_trampoline(tramp_va: int, exit_va: int, max_minus_1: int = 0x63) -> bytes:
    body = bytearray()
    body += bytes.fromhex("e06b")       # +0x00: ldr r0, [r4, #0x3c]
    body += bytes.fromhex("1621")       # +0x02: movs r1, #0x16
    body += bytes.fromhex("0368")       # +0x04: ldr r3, [r0]
    body += bytes.fromhex("9b6b")       # +0x06: ldr r3, [r3, #0x38]
    body += bytes.fromhex("9847")       # +0x08: blx r3
    body += bytes.fromhex("461e")       # +0x0a: subs r6, r0, #1
    body += bytes.fromhex("0f2e")       # +0x0c: cmp r6, #0x0f
    bhi1_pos = len(body)
    body += b"\x00\xd8"                 # +0x0e: bhi done
    body += bytes.fromhex("e06b")       # +0x10: ldr r0, [r4, #0x3c]
    body += bytes.fromhex("3146")       # +0x12: mov r1, r6
    body += bytes.fromhex("0922")       # +0x14: movs r2, #9
    body += bytes.fromhex("0368")       # +0x16: ldr r3, [r0]
    body += bytes.fromhex("9b69")       # +0x18: ldr r3, [r3, #0x18]
    body += bytes.fromhex("9847")       # +0x1a: blx r3
    body += bytes([max_minus_1, 0x28])  # +0x1c: cmp r0, #max_minus_1
    bhi2_pos = len(body)
    body += b"\x00\xd8"                 # +0x1e: bhi done
    body += bytes.fromhex("431c")       # +0x20: adds r3, r0, #1
    body += bytes.fromhex("dbb2")       # +0x22: uxtb r3, r3
    body += bytes.fromhex("e06b")       # +0x24: ldr r0, [r4, #0x3c]
    body += bytes.fromhex("3146")       # +0x26: mov r1, r6
    body += bytes.fromhex("0922")       # +0x28: movs r2, #9
    body += bytes.fromhex("0668")       # +0x2a: ldr r6, [r0]
    body += bytes.fromhex("f669")       # +0x2c: ldr r6, [r6, #0x1c]
    body += bytes.fromhex("b047")       # +0x2e: blx r6
    done_pos = len(body)                # +0x30
    body[bhi1_pos] = ((done_pos - (bhi1_pos + 4)) // 2) & 0xFF
    body[bhi2_pos] = ((done_pos - (bhi2_pos + 4)) // 2) & 0xFF
    body += Thumb2Asm.enc_bw(tramp_va + done_pos, exit_va)
    assert len(body) == 52
    return bytes(body)


@dataclasses.dataclass(frozen=True)
class _DragLayout:
    """TouchGFX 详情页、分组页及对应的指令边界。"""
    detail: int
    start: int
    dispatch: int
    vertical: int
    move: int
    exit: int
    state: int  # 相对 r5；触点 Y 在 state - 12，卡片在 state - 1
    stacked_dx: bool = False  # S 从 [sp] 取有符号位移，其余在 r8

    def hooks(self):
        return (
            (self.detail, "04f11403", "cct_detail_start", "详情页起拖"),
            (self.detail + 0xFE, "baf10a0f", "cct_detail_move", "FREE 色温"),
            (self.detail + 0x128, "baf10a0f", "cct_detail_move", "PROP 色温"),
            (self.start, "09f11409" if self.stacked_dx else "0bf1140b", "cct_group_start", "分组页起拖"),
            (self.move, "0a220099" if self.stacked_dx else "0a22b8f1090f", "cct_group_move", "分组页色温"),
        )


# Detail uses the same instruction sequence in all five builds. Screen1_1View
# has three layouts and two register allocations. Keep its native dispatch,
# release and vertical gesture paths, changing only modeling field 8.
_DRAG = {
    "x3pro_s": _DragLayout(0x0807D970, 0x08084190, 0x080841F4, 0x080841E0, 0x08084320, 0x08083F48, 0x3DC, True),
    "x3pro_c": _DragLayout(0x0807FBA4, 0x08086646, 0x0808683E, 0x0808682C, 0x0808691C, 0x0808662E, 0x11C),
    "x3pro_n": _DragLayout(0x0807DB30, 0x080842CE, 0x080844CA, 0x080844B8, 0x080845A8, 0x080842B6, 0x3DC),
    "x3pro_f": _DragLayout(0x0807D850, 0x08083E8E, 0x0808408A, 0x08084078, 0x08084168, 0x08083E76, 0x3CC),
    "x3pro_o": _DragLayout(0x0807D8B4, 0x08083EA6, 0x080840A2, 0x08084090, 0x08084180, 0x08083E8E, 0x3DC),
}


def _emit_modeling_drag(a: Thumb2Asm, spec: X3ProLedSpec) -> None:
    """沿用 TouchGFX 的相对拖动和手势锁。原有视图中的 X 锚点保留不足一档的位移。"""
    layout = _DRAG[spec.ver_id]
    # 两个 DragEvent 入口均已保存 LR 和 r4-r11。只有未锁定的手势才经过 start。
    # 详情页原版选择行的条件见 0x0807DA0E。当前组、开关、模式对应原版
    # getParam(0x16)、getGroup(g,4/5)，不在此处写组数据。
    a.label("cct_detail_start")
    a.mov32(0, spec.g_ui_focus_grp)
    a.ldrb(0, 0)
    a.subs_imm8(0, 1)
    a.cmp_imm(0, 15)
    a.bhi_w("cct_detail_stock")
    a.movs(1, 10)
    a.mul(0, 0, 1)
    a.mov32(1, spec.g_groups)
    a.add_reg(1, 0)
    a.ldrb(0, 1, 4)
    a.tst_imm8(0, 0x80)
    a.beq_w("cct_detail_stock")
    a.ldrb(0, 1, 5)
    a.cmp_imm(0, 0)
    a.subw(1, 9, 461)                 # FREE，y=461..559
    a.beq_w("cct_detail_row")
    a.subw(1, 9, 311)                 # PROP，y=311..409
    a.label("cct_detail_row")
    a.cmp_imm(1, 98)
    a.bhi_w("cct_detail_stock")
    a.mov(1, 4)                       # dx
    a.mov(2, 9)
    a.subs_reg(2, 7, 2)               # dy
    a.bl("cct_horizontal")
    a.bls_w("cct_detail_vertical")
    a.movs(3, 1)
    a.strb_w(3, 6, 0x990)
    a.b_w(layout.detail + 0x1A)                 # 同一次事件立刻处理，沿用原版 presenter
    a.label("cct_detail_vertical")
    a.b_w(layout.detail + 0x86)
    a.label("cct_detail_stock")
    a.addw(3, 4, 20)                  # 被覆盖的原版指令
    a.b_w(layout.detail + 4)

    # 分组页已通过焦点组和锁定状态检查。只提前识别原有 0x16 卡片色温行。
    a.label("cct_group_start")
    a.ldrb_w(2, 5, layout.state - 1)
    a.cmp_imm(2, 0x16)
    a.bne_w("cct_group_stock")
    a.ldrh_w(2, 5, layout.state - 12)
    a.subw(2, 2, 401)
    a.cmp_imm(2, 108)
    a.bhi_w("cct_group_stock")
    a.mov(1, 9 if layout.stacked_dx else 8)
    a.mov(2, 11 if layout.stacked_dx else 9)
    a.bl("cct_horizontal")
    a.bls_w("cct_group_vertical")
    a.movs(2, 1)
    a.strb_w(2, 5, layout.state)
    a.b_w(layout.dispatch)
    a.label("cct_group_vertical")
    a.b_w(layout.vertical)
    a.label("cct_group_stock")
    reg = 9 if layout.stacked_dx else 11
    a.addw(reg, reg, 20)
    a.b_w(layout.start + 4)

    # 返回 HI 当且仅当 |dx| > max(3, |dy|)。防止轻触抖动触发滑动或抢占纵向手势。
    a.label("cct_horizontal")
    for reg, label in ((1, "cct_abs_x"), (2, "cct_abs_y")):
        a.emit(_h(0xB200 | (reg << 3) | reg))  # sxth
        a.cmp_imm(reg, 0)
        a.bcond_w("bge", label)
        a.emit(_h(0x4240 | (reg << 3) | reg))  # rsbs reg, reg, #0
        a.label(label)
    a.cmp_imm(2, 3)
    a.bhs_w("cct_axis")
    a.movs(2, 3)
    a.label("cct_axis")
    a.cmp_reg(1, 2)
    a.bx_lr()

    # 原版写入后会把当前触点存入视图，先扣除尚未消耗的像素。未换档时只更新锚点。
    a.label("cct_detail_move")
    a.cmp_imm(7, 15)                  # 拖动过程中焦点组可能失效
    a.bhi_w("cct_detail_exit")
    a.mov(1, 10)
    a.bl("cct_pixels")
    a.add_reg(8, 2)                   # ADD T2 不改变 Z
    a.beq_w("cct_detail_hold")
    a.mov(1, 7)
    a.b_w(layout.detail + 0x118)                 # setGroup(g, 8, value)，再刷新
    a.label("cct_detail_hold")
    a.strh_w(8, 6, 0x98C)
    a.label("cct_detail_exit")
    a.b_w(layout.detail + 0x10)

    a.label("cct_group_move")
    a.cmp_imm(6, 15)
    a.bhi_w("cct_group_exit")
    if layout.stacked_dx:
        a.ldr_w(1, 13)
    else:
        a.mov(1, 8)
    a.bl("cct_pixels")
    a.add_reg(10, 2)
    a.beq_w("cct_group_hold")
    a.mov(1, 6)
    a.b_w(layout.move + 0x20)
    a.label("cct_group_hold")
    a.b_w(0x0808418A if layout.stacked_dx else layout.move + 0x2A)
    a.label("cct_group_exit")
    a.b_w(layout.exit)

    # r0=当前百 K，r1=有符号 dx。返回 r3=新百 K，r2=锚点修正，Z=未换档。
    # 渲染 x=floor((k-18)*396/82)。将目标像素中心 x+0.5 反算到最近的档位，
    # 所以偏置为 (396+82)/2。先限幅，滑到尽头后反向不必消耗越界的距离。
    a.label("cct_pixels")
    a.movw(2, 396)
    a.movw(12, 82)
    a.subw(3, 0, 18)
    a.cmp_imm(3, 0)
    a.bcond_w("bge", "cct_old_min")
    a.movs(3, 0)
    a.label("cct_old_min")
    a.cmp_imm(3, 82)
    a.bls_w("cct_old_valid")
    a.movs(3, 82)
    a.label("cct_old_valid")
    a.mul(3, 3, 2)
    a.udiv(3, 3, 12)
    a.adds_reg(1, 1, 3)
    a.bcond_w("bpl", "cct_min")
    a.movs(1, 0)
    a.label("cct_min")
    a.cmp_reg(1, 2)
    a.bls_w("cct_max")
    a.mov(1, 2)
    a.label("cct_max")
    a.mul(3, 1, 12)
    a.adds_imm8(3, (396 + 82) // 2)
    a.udiv(3, 3, 2)
    a.mul(2, 3, 2)
    a.udiv(2, 2, 12)
    a.subs_reg(2, 2, 1)
    a.adds_imm8(3, 18)
    a.cmp_reg(3, 0)
    a.bx_lr()


# ===========================================================================
# 完整注入引擎构建（0x081D0000 起）
# ===========================================================================
def build_engine_injection(spec: X3ProLedSpec) -> Tuple[bytes, Dict[str, int]]:
    """汇编生成 0x081D0000 起的全部注入代码与常量预设表，返回 (blob, symbols)。"""
    a = Thumb2Asm(INJ_BASE)

    # -----------------------------------------------------------------------
    # [0x081D0000 .. 0x081D0033] 模块 1: Bug #1 52B 通用蹦床
    # -----------------------------------------------------------------------
    a.label("fix_bug1_led_cct_plus")
    a.emit(build_bug1_trampoline(INJ_BASE, spec.bug1_exit_va, max_minus_1=0x63))
    a.align(16, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 模块 5: Hook_RF_Send2B (零延迟快门/TEST 捕获链，自动兼容 keypatch TX2)
    # -----------------------------------------------------------------------
    a.label("Hook_RF_Send2B")
    a.push(0x31, lr=True)               # push {r0, r4, r5, lr} (16B 对齐)
    a.mov32(4, EXT_RAM_BASE)            # r4 = EXT_RAM
    a.ldr(1, 4, OFF_MAGIC)
    a.mov32(2, EXT_RAM_MAGIC)
    a.cmp_reg(1, 2)
    a.bne_w("rf2_do_tx")                # 未初始化 -> 无条件发氙气
    a.ldrb(1, 4, OFF_ENGINE_ENABLE)
    a.tst_imm8(1, 0x08)                 # bit3 = mute_xenon_in_led_only?
    a.beq_w("rf2_do_tx")
    a.ldrb(1, 4, OFF_FLASH_SYNC_MODE)
    a.cmp_imm(1, 2)                     # LED_ONLY?
    a.beq_w("rf2_after_tx")             # 静音氙气模式：跳过 RF_Tx2B_HW
    a.label("rf2_do_tx")
    a.bl(spec.rf_tx2b_hw)               # 优先发 2.4G 氙气引闪（0us 延迟 + 兼容 keypatch!）
    a.label("rf2_after_tx")
    a.ldr_sp(0, 0)                      # 恢复原始 r0 = cmd
    a.ldr(1, 4, OFF_MAGIC)
    a.mov32(2, EXT_RAM_MAGIC)
    a.cmp_reg(1, 2)
    a.bne_w("rf2_ret")
    # 过滤主引闪 0x09 / 0x0A / 0x21
    a.cmp_imm(0, 0x09)
    a.beq_w("rf2_trigger")
    a.cmp_imm(0, 0x0A)
    a.beq_w("rf2_trigger")
    a.cmp_imm(0, 0x21)
    a.beq_w("rf2_trigger")
    # TTL 预闪 0x19 / 0x1A / 0x29：若 sync_flags.bit0 == 1 则严格拦截
    a.ldrb(1, 4, OFF_SYNC_FLAGS)
    a.tst_imm8(1, 0x01)
    a.bne_w("rf2_ret")
    a.cmp_imm(0, 0x19)
    a.beq_w("rf2_trigger")
    a.cmp_imm(0, 0x1A)
    a.beq_w("rf2_trigger")
    a.cmp_imm(0, 0x29)
    a.bne_w("rf2_ret")
    a.label("rf2_trigger")
    a.movs(2, 1)
    a.strb(2, 4, OFF_TRIGGER_PENDING)
    a.strb(0, 4, OFF_LAST_FIRE_CMD)
    a.label("rf2_ret")
    a.pop(0x31, pc=True)                # pop {r0, r4, r5, pc}

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 模块 4: Hook_BLE_Dispatch (S/N/F/O 回移植 0xA0/0xA1 + 全 5 版 0xB0..0xBF ISR 入队)
    # 入口状态: r3 = CMD ([r6,#1]), r6 = BLE_Ctx (0x200005B4), 严禁破坏 r4..r11!
    # -----------------------------------------------------------------------
    a.label("Hook_BLE_Dispatch")
    a.cmp_imm(3, 0xA1)
    a.beq_w("ble_is_a1")
    a.cmp_imm(3, 0xC1)
    a.beq_w("ble_is_c1")
    a.cmp_imm(3, 0xA0)
    a.beq_w("ble_is_a0")
    # 判断 0xB0 <= r3 <= 0xBF
    a.mov(0, 3)
    a.subs_imm8(0, 0xB0)
    a.uxtb(0, 0)
    a.cmp_imm(0, 0x0F)
    a.bls_w("ble_is_ext")
    a.b_w(spec.ble_cleanup)

    a.label("ble_is_c1")
    a.b_w(spec.ble_handle_c1)

    a.label("ble_is_a0")
    if spec.needs_ble_backport:
        # S/N/F/O 回移植 C_v1.22 0xA0[18..19]: FlashLight Mode & Multi LED CCT
        a.push(0x37, lr=False)          # push {r0,r1,r2,r4,r5}
        a.ldrb(0, 6, 3)                 # [r6,#3] = LEN + 3
        a.cmp_imm(0, 0x0C)
        a.bls_w("a0_bp_done")
        a.ldrb(1, 6, 0x12)              # FlashLight Mode
        a.cmp_imm(1, 0)
        a.beq_w("a0_fl_zero")
        a.movs(1, 1)
        a.label("a0_fl_zero")
        a.mov32(4, spec.g_sys_cfg)
        a.strb(1, 4, 0x0B)              # g_sys_cfg[0x0B]
        a.cmp_imm(1, 0)
        a.beq_w("a0_bp_done")
        a.ldrb(2, 6, 0x0C)              # Multi 使能字节
        a.cmp_imm(2, 0)
        a.beq_w("a0_bp_done")
        a.ldrb(1, 6, 0x13)              # Multi LED CCT
        a.mov(2, 1)
        a.subs_imm8(2, 0x12)
        a.uxtb(2, 2)
        a.cmp_imm(2, 0x52)              # 0x12..0x64
        a.bhi_w("a0_bp_done")
        a.mov32(5, spec.g_multi)
        a.strb(1, 5, 4)                 # g_multi[4]
        a.label("a0_bp_done")
        a.pop(0x37, pc=False)
    a.b_w(spec.ble_handle_a0)

    a.label("ble_is_a1")
    if spec.needs_ble_backport:
        # S/N/F/O 回移植 C_v1.22 0xA1[16..17]: 造型灯 CCT & LED 闪光 CCT
        a.push(0x37, lr=False)          # push {r0,r1,r2,r4,r5}
        a.ldrb(0, 6, 3)                 # [r6,#3] = LEN + 3
        a.cmp_imm(0, 0x0A)
        a.bls_w("a1_bp_done")
        # 组号映射: [r6,#8] > 9 ? (raw - 10) : (raw + 6)
        a.ldrb(2, 6, 8)
        a.cmp_imm(2, 9)
        a.bhi_w("a1_grp_af")
        a.adds_imm3(2, 2, 6)
        a.b_short("a1_grp_ok")
        a.label("a1_grp_af")
        a.subs_imm8(2, 10)
        a.label("a1_grp_ok")
        a.uxtb(2, 2)
        a.cmp_imm(2, 15)
        a.bhi_w("a1_bp_done")
        a.movs(0, 10)
        a.mul(2, 2, 0)                  # offset = g * 10
        a.mov32(4, spec.g_groups)
        a.add_reg(4, 2)                 # r4 = &g_groups[g][0]
        # [r6,#0x10] -> g_groups[g][8] (造型灯 CCT)
        a.ldrb(1, 6, 0x10)
        a.mov(0, 1)
        a.subs_imm8(0, 0x12)
        a.uxtb(0, 0)
        a.cmp_imm(0, 0x52)
        a.bhi_w("a1_check_led")
        a.strb(1, 4, 8)
        a.label("a1_check_led")
        # 若 g_sys_cfg[0x0B] != 0: [r6,#0x11] -> g_groups[g][9] (LED 闪光 CCT)
        a.mov32(5, spec.g_sys_cfg)
        a.ldrb(0, 5, 0x0B)
        a.cmp_imm(0, 0)
        a.beq_w("a1_bp_done")
        a.ldrb(1, 6, 0x11)
        a.mov(0, 1)
        a.subs_imm8(0, 0x12)
        a.uxtb(0, 0)
        a.cmp_imm(0, 0x52)
        a.bhi_w("a1_bp_done")
        a.strb(1, 4, 9)
        a.label("a1_bp_done")
        a.pop(0x37, pc=False)
    a.b_w(spec.ble_handle_a1)

    # 0xB0..0xBF ISR 快速入队（严禁阻塞 UART/RF，< 1us 完成！）
    a.label("ble_is_ext")
    a.push(0xBF, lr=False)              # push {r0,r1,r2,r3,r4,r5,r7} (保护 r4,r5,r7)
    a.mov32(4, EXT_RAM_BASE)
    a.ldr(0, 4, OFF_MAGIC)
    a.mov32(1, EXT_RAM_MAGIC)
    a.cmp_reg(0, 1)
    a.bne_w("ble_ext_done")
    a.ldrb_w(0, 4, OFF_CMDQ_TAIL)       # tail
    a.adds_imm3(1, 0, 1)
    a.and_imm8(1, 1, 7)                 # next_tail = (tail + 1) & 7
    a.ldrb_w(2, 4, OFF_CMDQ_HEAD)       # head
    a.and_imm8(2, 2, 7)
    a.cmp_reg(1, 2)
    a.beq_w("ble_ext_done")             # 队列满 -> 丢弃
    # slot_ptr (r5) = EXT_RAM + 0x140 + (tail & 7) * 32
    a.and_imm8(0, 0, 7)
    a.lsls_imm(0, 0, 5)
    a.addw(5, 4, OFF_CMDQ_BASE)
    a.add_reg(5, 0)
    a.strb(3, 5, 0)                     # slot.cmd = r3 (CMD)
    a.ldrb(2, 6, 7)                     # rx_buf[2] = LEN
    a.cmp_imm(2, 16)
    a.bls_w("ble_ext_len_ok")
    a.b_w("ble_ext_done")
    a.label("ble_ext_len_ok")
    a.strb(2, 5, 1)                     # slot.len = len
    a.cmp_imm(2, 0)
    a.beq_w("ble_ext_commit")
    # 拷贝 payload: src = r6 + 8, dst = r5 + 2, count = r2
    a.addw(7, 6, 8)
    a.adds_imm3(5, 5, 2)
    a.movs(0, 0)
    a.label("ble_ext_cp_loop")
    a.ldrb_reg(3, 7, 0)
    a.strb_reg(3, 5, 0)
    a.adds_imm3(0, 0, 1)
    a.cmp_reg(0, 2)
    a.bcc_w("ble_ext_cp_loop")
    a.label("ble_ext_commit")
    a.strb_w(1, 4, OFF_CMDQ_TAIL)       # 提交 next_tail
    a.label("ble_ext_done")
    a.pop(0xBF, pc=False)
    a.b_w(spec.ble_cleanup)

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 模块 6 & 7: Hook_Main5msTick（主循环 5ms 调度入口）
    # -----------------------------------------------------------------------
    a.label("Hook_Main5msTick")
    a.push_w(0x41F0)                    # push.w {r4,r5,r6,r7,r8,lr} (24B, 8B对齐)
    a.bl(spec.rf_tx_scheduler)          # 1. 首行恢复原版 RF_TxScheduler!
    a.mov32(4, EXT_RAM_BASE)            # r4 全局指向 EXT_RAM_BASE
    # 2. 冷启动一次性初始化检查
    a.ldr(0, 4, OFF_MAGIC)
    a.mov32(1, EXT_RAM_MAGIC)
    a.cmp_reg(0, 1)
    a.beq_w("m5_inited")
    a.bl("Init_Engine_Once")
    a.label("m5_inited")
    # 3. tick_5ms_total++
    a.ldr(0, 4, OFF_TICK_5MS_TOTAL)
    a.adds_imm3(0, 0, 1)
    a.str(0, 4, OFF_TICK_5MS_TOTAL)
    # 4. 排空 BLE ISR 命令队列
    a.bl("Drain_BleCmdQueue")
    # 5. 处理常亮灯闪光同步（20ms 消抖 + 2.4G 脉冲 + 脉宽倒计时回暗 + 0xB8）
    a.bl("Handle_FlashSync")
    # 6. 推进 16 步灯光编程时间轴
    a.bl("Tick_Timeline")
    # 7. 扫描零冲突实体快捷按键（PB5 / PC15+PB5 / PB5+PB4）
    a.bl("Scan_ExtKeys")
    # 8. 处理异步状态查询回报 (0xF0 0xB9)
    a.ldrb_w(0, 4, OFF_STATUS_REQ)
    a.cmp_imm(0, 0)
    a.beq_w("m5_done")
    a.movs(0, 0)
    a.strb_w(0, 4, OFF_STATUS_REQ)
    a.bl("Send_Status_B9")
    a.label("m5_done")
    a.pop_w(0x81F0)                     # pop.w {r4,r5,r6,r7,r8,pc}

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 子函数: Init_Engine_Once (r4 = EXT_RAM_BASE)
    # -----------------------------------------------------------------------
    a.label("Init_Engine_Once")
    a.push(0xE0, lr=True)               # push {r5, r6, r7, lr} (16B, 8B 对齐)
    # 清零引擎和独立色温上传区
    a.movs(0, 0)
    a.movw(1, EXT_RAM_CLEAR_SIZE)
    a.movs(2, 0)
    a.label("init_zero_loop")
    a.strb_reg(0, 4, 2)
    a.adds_imm3(2, 2, 1)
    a.cmp_reg(2, 1)
    a.bcc_w("init_zero_loop")
    # 写入默认参数
    a.movs(0, 0x07)                     # engine_enable: LED编程+闪光同步+UART推送全开
    a.strb(0, 4, OFF_ENGINE_ENABLE)
    a.movs(0, 0x0F)                     # brand_mask: Godox2.4G|Mesh|Zhiyun|Sidande
    a.strb(0, 4, OFF_BRAND_MASK)
    a.strb(0, 4, OFF_SYNC_BRAND_MASK)
    a.strb(0, 4, OFF_CUR_BRAND_ID)
    a.movs(0, 0)                        # flash_sync_mode = 0 (OFF，默认关闭！防止常规闪光拍摄时误闪 A 组造型灯/常亮灯)
    a.strb(0, 4, OFF_FLASH_SYNC_MODE)
    a.movs(0, 1)                        # sync_flags = 1 (屏蔽预闪), cur_mode = 1 (CCT)
    a.strb(0, 4, OFF_SYNC_FLAGS)
    a.strb(0, 4, OFF_CUR_MODE)          # cur_mode = 1 (CCT)
    a.movs(0, 0x0A)                     # Group A
    a.strb(0, 4, OFF_SYNC_GID)
    a.strb(0, 4, OFF_CUR_CH_GRP)
    a.movs(0, 100)                      # peak_dim = 100%
    a.strb(0, 4, OFF_SYNC_PEAK_DIM)
    a.movs(0, 50)                       # cur_dim = 50%
    a.strb(0, 4, OFF_CUR_DIM)
    a.movs(0, 0x38)                     # 5600K
    a.strb(0, 4, OFF_SYNC_PEAK_CCT)
    a.strb(0, 4, OFF_SYNC_BASE_CCT)
    a.strb(0, 4, OFF_CUR_CCT)
    a.movs(0, 12)                       # sync_pulse_ticks = 12 (60ms)
    a.strh(0, 4, OFF_SYNC_PULSE_TICKS)
    a.movs(0, spec.ver_code)
    a.strb_w(0, 4, OFF_VER_CODE)
    # 加载预设 0 到时间轴
    a.movs(0, 0)
    a.bl("Load_Preset")
    # 最后写入魔数 'X3LP'，原子激活 ISR 侧访问
    a.mov32(0, EXT_RAM_MAGIC)
    a.str(0, 4, OFF_MAGIC)
    a.pop(0xE0, pc=True)

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 子函数: Load_Preset(r0 = preset_id 0..3, r4 = EXT_RAM_BASE)
    # -----------------------------------------------------------------------
    a.label("Load_Preset")
    a.push(0xE0, lr=True)               # push {r5, r6, r7, lr}
    a.and_imm8(0, 0, 3)                 # clamp 0..3
    a.strb_w(0, 4, OFF_TL_PRESET_ID)
    a.movs(1, PRESET_SLOT_STRIDE)
    a.mul(1, 0, 1)                      # offset = id * 100
    a.mov32_label(5, "PRESET_TABLE")
    a.add_reg(5, 1)                     # r5 = &preset[id]
    a.ldrb(0, 5, 0)                     # total_steps
    a.strb_w(0, 4, OFF_TL_TOTAL_STEPS)
    a.ldrb(1, 5, 1)                     # loop_cnt
    a.strb_w(1, 4, OFF_TL_LOOP_REM)
    # 拷贝 96B (6 步 × 16B) 从 r5+4 到 EXT_RAM + 0x40
    a.adds_imm3(5, 5, 4)
    a.addw(6, 4, OFF_STEPS_BASE)
    a.movs(2, 0)
    a.movs(3, 96)
    a.label("lp_copy_loop")
    a.ldrb_reg(7, 5, 2)
    a.strb_reg(7, 6, 2)
    a.adds_imm3(2, 2, 1)
    a.cmp_reg(2, 3)
    a.bcc_w("lp_copy_loop")
    # 重置步进游标
    a.movs(0, 0)
    a.strb_w(0, 4, OFF_TL_CUR_STEP)
    a.strb_w(0, 4, OFF_TL_STEP_APPLIED)
    a.strh_w(0, 4, OFF_TL_STEP_ELAPSED)
    a.pop(0xE0, pc=True)

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 子函数: Send_Uart_Frame(r0 = cmd, r1 = payload_len, r4 = EXT_RAM_BASE)
    # 调用前已将 payload 写入 EXT_RAM + OFF_UART_TXBUF + 3
    # -----------------------------------------------------------------------
    a.label("Send_Uart_Frame")
    a.push(0xE0, lr=True)               # push {r5, r6, r7, lr}
    a.addw(5, 4, OFF_UART_TXBUF)        # r5 = tx_buf
    a.movs(2, 0xF0)
    a.strb(2, 5, 0)                     # [0] = 0xF0
    a.strb(0, 5, 1)                     # [1] = cmd
    a.strb(1, 5, 2)                     # [2] = len
    # 计算 CRC-8/MAXIM-DOW over tx_buf[0 .. len+2]
    a.adds_imm3(6, 1, 3)                # r6 = 3 + len (CRC 输入字节数)
    a.mov32(7, spec.crc8_table)         # r7 = 原版 256B CRC8 表
    a.movs(0, 0)                        # crc = 0
    a.movs(2, 0)                        # i = 0
    a.label("su_crc_loop")
    a.ldrb_reg(3, 5, 2)
    a.eors(0, 3)
    a.ldrb_reg(0, 7, 0)                 # crc = tbl[crc ^ byte]
    a.adds_imm3(2, 2, 1)
    a.cmp_reg(2, 6)
    a.bcc_w("su_crc_loop")
    a.strb_reg(0, 5, 6)                 # tx_buf[3 + len] = crc
    # tx_seq++
    a.ldrb_w(0, 4, OFF_TX_SEQ)
    a.adds_imm3(0, 0, 1)
    a.uxtb(0, 0)
    a.strb_w(0, 4, OFF_TX_SEQ)
    # HAL_UART_Transmit(huart2, tx_buf, len + 4, 100)
    a.mov32(0, spec.huart2)
    a.mov(1, 5)
    a.adds_imm3(2, 6, 1)                # total_len = len + 4
    a.movs(3, 100)
    a.bl(spec.hal_uart_transmit)
    a.pop(0xE0, pc=True)

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 子函数: Send_24G_Led(r0=gid, r1=power_on, r2=dim, r3=cct, r4=EXT_RAM_BASE)
    # 通过原版 RF_QueueFrame 发送 0xA9 <gid> 0xD3/0xD1/0xD8/0xC3 (自动兼容 keypatch TX4!)
    # -----------------------------------------------------------------------
    a.label("Send_24G_Led")
    a.push_w(0x41F0)                    # push.w {r4, r5, r6, r7, r8, lr} (24B, 8B 对齐)
    a.mov(5, 0)                         # r5 = gid
    a.mov(6, 1)                         # r6 = power_on
    a.mov(7, 2)                         # r7 = dim
    a.mov(8, 3)                         # r8 = cct
    a.cmp_imm(6, 0)
    a.beq_w("s24_off")
    a.cmp_imm(7, 0)
    a.beq_w("s24_off")
    # ON: 发 0xD3(1), 0xD1(dim), 0xD8(cct), 0xC3(cct)
    a.movs(0, 0xA9); a.mov(1, 5); a.movs(2, 0xD3); a.movs(3, 1)
    a.bl(spec.rf_queue_frame)
    a.movs(0, 0xA9); a.mov(1, 5); a.movs(2, 0xD1); a.mov(3, 7)
    a.bl(spec.rf_queue_frame)
    a.movs(0, 0xA9); a.mov(1, 5); a.movs(2, 0xD8); a.mov(3, 8); a.uxtb(3, 3)
    a.bl(spec.rf_queue_frame)
    a.mov(3, 8)
    a.lsrs_imm(3, 3, 8)
    a.cmp_imm(3, 255)
    a.beq_w("s24_hold_c3")
    a.cmp_imm(3, 0)
    a.bne_w("s24_send_c3")
    a.mov(3, 8)  # linked legacy scene
    a.label("s24_send_c3")
    a.movs(0, 0xA9); a.mov(1, 5); a.movs(2, 0xC3)
    a.bl(spec.rf_queue_frame)
    a.label("s24_hold_c3")
    # 记录 last_rf_packed = 0xA9 | (gid<<8) | (0xD1<<16) | (dim<<24)
    a.movs(0, 0xA9)
    a.lsls_imm(1, 5, 8); a.orrs(0, 1)
    a.movs(1, 0xD1); a.lsls_imm(1, 1, 16); a.orrs(0, 1)
    a.lsls_imm(1, 7, 24); a.orrs(0, 1)
    a.str_w(0, 4, OFF_LAST_RF_PACKED)
    a.b_w("s24_ret")
    a.label("s24_off")
    a.movs(0, 0xA9); a.mov(1, 5); a.movs(2, 0xD3); a.movs(3, 0)
    a.bl(spec.rf_queue_frame)
    a.movs(0, 0xA9); a.mov(1, 5); a.movs(2, 0xD1); a.movs(3, 0)
    a.bl(spec.rf_queue_frame)
    a.movs(0, 0xA9)
    a.lsls_imm(1, 5, 8); a.orrs(0, 1)
    a.movs(1, 0xD1); a.lsls_imm(1, 1, 16); a.orrs(0, 1)
    a.str_w(0, 4, OFF_LAST_RF_PACKED)
    a.label("s24_ret")
    a.pop_w(0x81F0)                     # pop.w {r4, r5, r6, r7, r8, pc}

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 子函数: Send_FlashSync_B8(r0 = phase 1=上升沿/0=回暗, r4 = EXT_RAM_BASE)
    # Payload (LEN=9): [fire_cmd, phase, brand_mask, gid, dim, cct, pulse_lo, pulse_hi, mode]
    # -----------------------------------------------------------------------
    a.label("Send_FlashSync_B8")
    a.push(0xE0, lr=True)               # push {r5, r6, r7, lr} (16B, 8B 对齐)
    a.mov(6, 0)                         # r6 = phase
    a.addw(5, 4, OFF_UART_TXBUF + 3)    # r5 = payload_ptr
    a.ldrb(0, 4, OFF_LAST_FIRE_CMD);  a.strb(0, 5, 0)
    a.strb(6, 5, 1)
    a.ldrb(0, 4, OFF_SYNC_BRAND_MASK); a.strb(0, 5, 2)
    a.ldrb(0, 4, OFF_SYNC_GID);       a.strb(0, 5, 3)
    a.cmp_imm(6, 0)
    a.beq_w("b8_phase0")
    a.ldrb(0, 4, OFF_SYNC_PEAK_DIM);  a.strb(0, 5, 4)
    a.ldrb(0, 4, OFF_SYNC_PEAK_CCT);  a.strb(0, 5, 5)
    a.movs(1, 1)                        # mode = 1 (CCT)
    a.b_short("b8_tail")
    a.label("b8_phase0")
    a.ldrb(0, 4, OFF_SYNC_BASE_DIM);  a.strb(0, 5, 4)
    a.ldrb(2, 4, OFF_SYNC_BASE_CCT);  a.strb(2, 5, 5)
    a.movs(1, 0)
    a.cmp_imm(0, 0)
    a.beq_w("b8_tail")
    a.movs(1, 1)
    a.label("b8_tail")
    a.ldrb(0, 4, OFF_SYNC_PULSE_TICKS);     a.strb(0, 5, 6)
    a.ldrb(0, 4, OFF_SYNC_PULSE_TICKS + 1); a.strb(0, 5, 7)
    a.strb(1, 5, 8)
    a.movs(0, 0xB8)
    a.movs(1, 9)
    a.bl("Send_Uart_Frame")
    a.pop(0xE0, pc=True)

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 子函数: Send_Status_B9(r4 = EXT_RAM_BASE)
    # Payload (LEN=12): [ver_code, enable, brand_mask, sync_mode, tl_state,
    #                    preset_id, cur_step, total_steps, fl_mode, focus_grp,
    #                    fire_count, tx_seq]
    # -----------------------------------------------------------------------
    a.label("Send_Status_B9")
    a.push(0xE0, lr=True)
    a.addw(5, 4, OFF_UART_TXBUF + 3)
    a.ldrb_w(0, 4, OFF_VER_CODE);        a.strb(0, 5, 0)
    a.ldrb(0, 4, OFF_ENGINE_ENABLE);     a.strb(0, 5, 1)
    a.ldrb(0, 4, OFF_BRAND_MASK);        a.strb(0, 5, 2)
    a.ldrb(0, 4, OFF_FLASH_SYNC_MODE);   a.strb(0, 5, 3)
    a.ldrb_w(0, 4, OFF_TL_STATE);        a.strb(0, 5, 4)
    a.ldrb_w(0, 4, OFF_TL_PRESET_ID);    a.strb(0, 5, 5)
    a.ldrb_w(0, 4, OFF_TL_CUR_STEP);     a.strb(0, 5, 6)
    a.ldrb_w(0, 4, OFF_TL_TOTAL_STEPS);  a.strb(0, 5, 7)
    a.mov32(6, spec.g_sys_cfg)
    a.ldrb(0, 6, 0x0B);                  a.strb(0, 5, 8)
    a.mov32(6, spec.g_ui_focus_grp)
    a.ldrb(0, 6, 0);                     a.strb(0, 5, 9)
    a.ldrb_w(0, 4, OFF_FIRE_COUNT);      a.strb(0, 5, 10)
    a.ldrb_w(0, 4, OFF_TX_SEQ);          a.strb(0, 5, 11)
    a.movs(0, 0xB9)
    a.movs(1, 12)
    a.bl("Send_Uart_Frame")
    a.pop(0xE0, pc=True)

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 子函数: Send_Step_BA(r0 = step_idx, r1 = step_ptr, r4 = EXT_RAM_BASE)
    # Payload (LEN=12): [step_idx, brand_mask, gid, mode, dim, cct, hue_lo,
    #                    hue_hi, sat, fx_grp, fx_sub, flags]
    # -----------------------------------------------------------------------
    a.label("Send_Step_BA")
    a.push(0xE0, lr=True)
    a.addw(5, 4, OFF_UART_TXBUF + 3)
    a.mov(6, 1)                         # r6 = step_ptr
    a.strb(0, 5, 0)                     # step_idx
    a.ldrb(0, 6, SOFF_BRAND_MASK); a.strb(0, 5, 1)
    a.ldrb(0, 6, SOFF_GID);        a.strb(0, 5, 2)
    a.ldrb(0, 6, SOFF_MODE);       a.strb(0, 5, 3)
    a.ldrb(0, 6, SOFF_DIM);        a.strb(0, 5, 4)
    a.ldrb(0, 6, SOFF_CCT);        a.strb(0, 5, 5)
    a.ldrb(0, 6, SOFF_HUE);        a.strb(0, 5, 6)
    a.ldrb(0, 6, SOFF_HUE + 1);    a.strb(0, 5, 7)
    a.ldrb(0, 6, SOFF_SAT);        a.strb(0, 5, 8)
    a.ldrb(0, 6, SOFF_FX_GRP);     a.strb(0, 5, 9)
    a.ldrb(0, 6, SOFF_FX_SUB);     a.strb(0, 5, 10)
    a.ldrb(0, 6, SOFF_FLAGS);      a.strb(0, 5, 11)
    a.movs(0, 0xBA)
    a.movs(1, 12)
    a.bl("Send_Uart_Frame")
    a.pop(0xE0, pc=True)

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 子函数: Send_CurState_BA(r4 = EXT_RAM_BASE) — 实时 0xB1/0xB2 广播 0xF0 0xBA (step_idx=0xFF)
    # -----------------------------------------------------------------------
    a.label("Send_CurState_BA")
    a.push(0x20, lr=True)               # push {r5, lr}
    a.addw(5, 4, OFF_UART_TXBUF + 3)
    a.movs(0, 0xFF);                  a.strb(0, 5, 0)
    a.ldrb(0, 4, OFF_CUR_BRAND_ID);   a.strb(0, 5, 1)
    a.ldrb(0, 4, OFF_CUR_CH_GRP);     a.strb(0, 5, 2)
    a.ldrb(0, 4, OFF_CUR_POWER_ON)
    a.cmp_imm(0, 0)
    a.beq_w("scba_mode_zero")
    a.ldrb(0, 4, OFF_CUR_MODE)
    a.label("scba_mode_zero")
    a.strb(0, 5, 3)
    a.ldrb(0, 4, OFF_CUR_DIM);        a.strb(0, 5, 4)
    a.ldrb(0, 4, OFF_CUR_CCT);        a.strb(0, 5, 5)
    a.ldrb(0, 4, OFF_CUR_HUE);        a.strb(0, 5, 6)
    a.ldrb(0, 4, OFF_CUR_HUE + 1);    a.strb(0, 5, 7)
    a.ldrb(0, 4, OFF_CUR_SAT);        a.strb(0, 5, 8)
    a.ldrb(0, 4, OFF_CUR_FX_GRP);     a.strb(0, 5, 9)
    a.ldrb(0, 4, OFF_CUR_FX_SUB);     a.strb(0, 5, 10)
    a.movs(0, 0);                     a.strb(0, 5, 11)
    a.movs(0, 0xBA)
    a.movs(1, 12)
    a.bl("Send_Uart_Frame")
    a.pop(0x20, pc=True)

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 子函数: Drain_BleCmdQueue (r4 = EXT_RAM_BASE)
    # 派发 0xB0 .. 0xB6 全部扩展指令
    # -----------------------------------------------------------------------
    a.label("Drain_BleCmdQueue")
    a.push(0xE0, lr=True)               # push {r5, r6, r7, lr}
    a.label("dq_loop")
    a.ldrb_w(0, 4, OFF_CMDQ_HEAD)
    a.and_imm8(0, 0, 7)
    a.ldrb_w(1, 4, OFF_CMDQ_TAIL)
    a.and_imm8(1, 1, 7)
    a.cmp_reg(0, 1)
    a.beq_w("dq_exit")
    # slot_ptr (r5) = EXT_RAM + 0x140 + head * 32
    a.lsls_imm(2, 0, 5)
    a.addw(5, 4, OFF_CMDQ_BASE)
    a.add_reg(5, 2)
    # 推进 head = (head + 1) & 7
    a.adds_imm3(0, 0, 1)
    a.and_imm8(0, 0, 7)
    a.strb_w(0, 4, OFF_CMDQ_HEAD)

    a.ldrb(6, 5, 0)                     # r6 = cmd
    a.ldrb(7, 5, 1)                     # r7 = len
    a.adds_imm3(5, 5, 2)                # r5 = &payload[0]

    a.cmp_imm(6, 0xB0); a.beq_w("cmd_b0")
    a.cmp_imm(6, 0xB1); a.beq_w("cmd_b1")
    a.cmp_imm(6, 0xB2); a.beq_w("cmd_b2")
    a.cmp_imm(6, 0xB3); a.beq_w("cmd_b3")
    a.cmp_imm(6, 0xB4); a.beq_w("cmd_b4")
    a.cmp_imm(6, 0xB5); a.beq_w("cmd_b5")
    a.cmp_imm(6, 0xB6); a.beq_w("cmd_b6")
    a.cmp_imm(6, 0xBD); a.beq_w("cmd_bd")
    a.b_w("dq_loop")

    dual.emit_commands(a, loops=OFF_TL_LOOP_REM, count=OFF_TL_TOTAL_STEPS, steps=OFF_STEPS_BASE)

    # --- 0xB0: 设置引擎全局使能/模式 [enable, brand_mask, (sync_mode), (fl_mode)] ---
    a.label("cmd_b0")
    a.cmp_imm(7, 2)
    a.bcc_w("dq_loop")
    a.ldrb(0, 5, 0); a.strb(0, 4, OFF_ENGINE_ENABLE)
    a.ldrb(0, 5, 1); a.strb(0, 4, OFF_BRAND_MASK); a.strb(0, 4, OFF_SYNC_BRAND_MASK)
    a.cmp_imm(7, 3)
    a.bcc_w("dq_loop")
    a.ldrb(0, 5, 2); a.strb(0, 4, OFF_FLASH_SYNC_MODE)
    a.cmp_imm(7, 4)
    a.bcc_w("dq_loop")
    a.ldrb(0, 5, 3)
    a.cmp_imm(0, 0xFF)
    a.beq_w("dq_loop")
    a.mov32(1, spec.g_sys_cfg)
    a.strb(0, 1, 0x0B)
    a.b_w("dq_loop")

    # --- 0xB1: 实时控制常亮灯 [brand_id, ch_grp, power_on, dim, cct, mode] ---
    a.label("cmd_b1")
    a.cmp_imm(7, 6)
    a.bcc_w("dq_loop")
    a.movs(0, 0)
    a.strb_w(0, 4, dual.CURRENT)
    a.label("b1_apply")
    a.ldrb(0, 5, 0); a.strb(0, 4, OFF_CUR_BRAND_ID)
    a.ldrb(1, 5, 1); a.strb(1, 4, OFF_CUR_CH_GRP)
    a.ldrb(2, 5, 2); a.strb(2, 4, OFF_CUR_POWER_ON)
    a.ldrb(3, 5, 3)
    a.cmp_imm(3, 100); a.bls_w("b1_dim_ok"); a.movs(3, 100)
    a.label("b1_dim_ok")
    a.strb(3, 4, OFF_CUR_DIM)
    a.ldrb(3, 5, 4)                     # cct 钳位 0x12..0x64
    a.cmp_imm(3, 0x12); a.bhs_w("b1_cct_lo_ok"); a.movs(3, 0x12)
    a.label("b1_cct_lo_ok")
    a.cmp_imm(3, 0x64); a.bls_w("b1_cct_hi_ok"); a.movs(3, 0x64)
    a.label("b1_cct_hi_ok")
    a.strb(3, 4, OFF_CUR_CCT)
    a.ldrb(3, 5, 5); a.strb(3, 4, OFF_CUR_MODE)
    # 若包含Godox 2.4G (bit0): 立即发 2.4G 帧
    a.ldrb(0, 4, OFF_CUR_BRAND_ID)
    a.tst_imm8(0, 0x01)
    a.beq_w("b1_check_uart")
    a.ldrb(1, 4, OFF_CUR_POWER_ON)
    a.ldrb(2, 4, OFF_CUR_DIM)
    a.ldrb(3, 4, OFF_CUR_CCT)
    dual.add_flash_temperature(a, 4, dual.CURRENT)
    a.ldrb(0, 4, OFF_CUR_CH_GRP)
    a.bl("Send_24G_Led")
    a.label("b1_check_uart")
    a.ldrb(0, 4, OFF_ENGINE_ENABLE)
    a.tst_imm8(0, 0x04)
    a.beq_w("dq_loop")
    a.bl("Send_CurState_BA")
    a.b_w("dq_loop")

    # --- 0xB2: 实时控制 HSI/FX + 单次闪光 [hue_lo, hue_hi, sat, fx_grp, fx_sub, single_flash] ---
    a.label("cmd_b2")
    a.cmp_imm(7, 6)
    a.bcc_w("dq_loop")
    a.ldrb(0, 5, 0); a.strb(0, 4, OFF_CUR_HUE)
    a.ldrb(0, 5, 1); a.strb(0, 4, OFF_CUR_HUE + 1)
    a.ldrb(0, 5, 2); a.strb(0, 4, OFF_CUR_SAT)
    a.ldrb(0, 5, 3); a.strb(0, 4, OFF_CUR_FX_GRP)
    a.ldrb(0, 5, 4); a.strb(0, 4, OFF_CUR_FX_SUB)
    a.ldrb(0, 5, 5)                     # single_flash_trig
    a.cmp_imm(0, 0)
    a.beq_w("b2_broadcast")
    # 立即触发单次常亮灯闪光脉冲
    a.movs(1, 1); a.strb(1, 4, OFF_TRIGGER_PENDING)
    a.movs(1, 0x09); a.strb(1, 4, OFF_LAST_FIRE_CMD)
    a.movs(1, 0); a.strb(1, 4, OFF_DEBOUNCE_TICKS)
    a.b_w("dq_loop")
    a.label("b2_broadcast")
    a.ldrb(0, 4, OFF_ENGINE_ENABLE)
    a.tst_imm8(0, 0x04)
    a.beq_w("dq_loop")
    a.bl("Send_CurState_BA")
    a.b_w("dq_loop")

    # --- 0xB3: 写入 16 步时间轴条目 ---
    # [step_idx, brand_mask, gid, mode, dim, cct, hue_lo, hue_hi, sat, dur_lo, dur_hi, flags, (fx_grp), (fx_sub)]
    a.label("cmd_b3")
    a.cmp_imm(7, 12)
    a.bcc_w("dq_loop")
    a.ldrb(0, 5, 0)                     # step_idx
    a.cmp_imm(0, 15)
    a.bhi_w("dq_loop")
    a.lsls_imm(0, 0, 4)                 # * 16
    a.addw(6, 4, OFF_STEPS_BASE)
    a.add_reg(6, 0)                     # r6 = &steps[step_idx]
    a.movs(0, 0)
    a.strb_w(0, 4, dual.TOTAL)
    a.strb(0, 6, dual.STEP_FLASH)
    a.strb(0, 6, dual.STEP_VERSION)
    a.label("b3_write")
    a.ldrb(0, 5, 1);  a.strb(0, 6, SOFF_BRAND_MASK)
    a.ldrb(0, 5, 2);  a.strb(0, 6, SOFF_GID)
    a.ldrb(0, 5, 3);  a.strb(0, 6, SOFF_MODE)
    a.ldrb(0, 5, 4);  a.strb(0, 6, SOFF_DIM)
    a.ldrb(0, 5, 5);  a.strb(0, 6, SOFF_CCT)
    a.ldrb(0, 5, 6);  a.strb(0, 6, SOFF_HUE)
    a.ldrb(0, 5, 7);  a.strb(0, 6, SOFF_HUE + 1)
    a.ldrb(0, 5, 8);  a.strb(0, 6, SOFF_SAT)
    a.ldrb(0, 5, 9);  a.ldrb(1, 5, 10)
    a.lsls_imm(1, 1, 8); a.orrs(0, 1)   # dur_ticks u16
    a.cmp_imm(0, 0); a.bne_w("b3_dur_ok"); a.movs(0, 1)
    a.label("b3_dur_ok")
    a.strh(0, 6, SOFF_DUR_TICKS)
    a.ldrb(0, 5, 11); a.strb(0, 6, SOFF_FLAGS)
    a.movs(0, 0)
    a.cmp_imm(7, 13); a.bcc_w("b3_fx_zero")
    a.ldrb(0, 5, 12)
    a.label("b3_fx_zero")
    a.strb(0, 6, SOFF_FX_GRP)
    a.movs(0, 0)
    a.cmp_imm(7, 14); a.bcc_w("b3_fxs_zero")
    a.ldrb(0, 5, 13)
    a.label("b3_fxs_zero")
    a.strb(0, 6, SOFF_FX_SUB)
    a.b_w("dq_loop")

    # --- 0xB4: 灯光编程控制 [op, preset_id, loop_cnt, total_steps] ---
    # op: 0=STOP, 1=PLAY, 2=PAUSE, 3=LOAD_PRESET_STOP, 4=LOAD_PRESET_PLAY
    a.label("cmd_b4")
    a.cmp_imm(7, 1)
    a.bcc_w("dq_loop")
    a.movs(0, 0)
    a.strb_w(0, 4, dual.TOTAL)
    a.ldrb(6, 5, 0)                     # op
    # 可选加载预设 (仅当 len>=2 且 preset_id <= 3 且 op in {3,4} 或 preset_id != 0xFF)
    a.cmp_imm(7, 2)
    a.bcc_w("b4_no_preset")
    a.ldrb(0, 5, 1)                     # preset_id
    a.cmp_imm(0, 3)
    a.bhi_w("b4_no_preset")
    a.bl("Load_Preset")
    a.label("b4_no_preset")
    a.cmp_imm(7, 3)
    a.bcc_w("b4_no_loop")
    a.ldrb(0, 5, 2)                     # loop_cnt (0=不变)
    a.cmp_imm(0, 0)
    a.beq_w("b4_no_loop")
    a.strb_w(0, 4, OFF_TL_LOOP_REM)
    a.label("b4_no_loop")
    a.cmp_imm(7, 4)
    a.bcc_w("b4_no_steps")
    a.ldrb(0, 5, 3)                     # total_steps (1..16, 0=不变)
    a.cmp_imm(0, 0)
    a.beq_w("b4_no_steps")
    a.cmp_imm(0, 16)
    a.bls_w("b4_st_ok")
    a.movs(0, 16)
    a.label("b4_st_ok")
    a.strb_w(0, 4, OFF_TL_TOTAL_STEPS)
    a.label("b4_no_steps")
    # 应用 op
    a.cmp_imm(6, 0); a.beq_w("b4_stop")
    a.cmp_imm(6, 3); a.beq_w("b4_stop")
    a.cmp_imm(6, 2); a.beq_w("b4_pause")
    # op=1 或 op=4: PLAY
    a.label("b4_play")
    a.movs(0, 1); a.strb_w(0, 4, OFF_TL_STATE)
    a.movs(0, 0)
    a.strb_w(0, 4, OFF_TL_CUR_STEP)
    a.strb_w(0, 4, OFF_TL_STEP_APPLIED)
    a.strh_w(0, 4, OFF_TL_STEP_ELAPSED)
    a.b_w("dq_loop")
    a.label("b4_pause")
    a.movs(0, 2); a.strb_w(0, 4, OFF_TL_STATE)
    a.b_w("dq_loop")
    a.label("b4_stop")
    a.movs(0, 0)
    a.strb_w(0, 4, OFF_TL_STATE)
    a.strb_w(0, 4, OFF_TL_CUR_STEP)
    a.strb_w(0, 4, OFF_TL_STEP_APPLIED)
    a.strh_w(0, 4, OFF_TL_STEP_ELAPSED)
    a.b_w("dq_loop")

    # --- 0xB5: 常亮灯闪光同步配置 [pulse_lo, pulse_hi, peak_dim, peak_cct, base_dim, base_cct, flags, (gid)] ---
    a.label("cmd_b5")
    a.cmp_imm(7, 7)
    a.bcc_w("dq_loop")
    a.movs(0, 0)
    a.strb_w(0, 4, dual.PEAK)
    a.strb_w(0, 4, dual.BASELINE)
    a.label("b5_apply")
    a.ldrb(0, 5, 0); a.ldrb(1, 5, 1)
    a.lsls_imm(1, 1, 8); a.orrs(0, 1)
    a.cmp_imm(0, 0); a.bne_w("b5_p_ok"); a.movs(0, 1)
    a.label("b5_p_ok")
    a.strh(0, 4, OFF_SYNC_PULSE_TICKS)
    a.ldrb(0, 5, 2); a.strb(0, 4, OFF_SYNC_PEAK_DIM)
    a.ldrb(0, 5, 3); a.strb(0, 4, OFF_SYNC_PEAK_CCT)
    a.ldrb(0, 5, 4); a.strb(0, 4, OFF_SYNC_BASE_DIM)
    a.ldrb(0, 5, 5); a.strb(0, 4, OFF_SYNC_BASE_CCT)
    a.ldrb(0, 5, 6); a.strb(0, 4, OFF_SYNC_FLAGS)
    a.cmp_imm(7, 8)
    a.bcc_w("dq_loop")
    a.ldrb(0, 5, 7); a.strb(0, 4, OFF_SYNC_GID)
    a.b_w("dq_loop")

    # --- 0xB6: 查询引擎当前状态 -> 异步回复 0xF0 0xB9 ---
    a.label("cmd_b6")
    a.movs(0, 1)
    a.strb_w(0, 4, OFF_STATUS_REQ)
    a.b_w("dq_loop")

    a.label("dq_exit")
    a.pop(0xE0, pc=True)

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 子函数: Handle_FlashSync (r4 = EXT_RAM_BASE)
    # 20ms 消抖 + 2.4G 高亮度闪光脉冲 + 脉宽到期自动回暗 + USART2 0xF0 0xB8
    # -----------------------------------------------------------------------
    a.label("Handle_FlashSync")
    a.push(0xE0, lr=True)               # push {r5, r6, r7, lr} (16B, 8B 对齐)
    # 1. 消抖递减
    a.ldrb(0, 4, OFF_DEBOUNCE_TICKS)
    a.cmp_imm(0, 0)
    a.beq_w("fs_check_rem")
    a.subs_imm3(0, 0, 1)
    a.strb(0, 4, OFF_DEBOUNCE_TICKS)
    # 2. 活跃脉冲脉宽倒计时 -> 到期自动回暗
    a.label("fs_check_rem")
    a.ldrh(0, 4, OFF_SYNC_ACTIVE_REM)
    a.cmp_imm(0, 0)
    a.beq_w("fs_check_trig")
    a.subs_imm3(0, 0, 1)
    a.strh(0, 4, OFF_SYNC_ACTIVE_REM)
    a.cmp_imm(0, 0)
    a.bne_w("fs_check_trig")
    # 脉宽刚归零：执行回暗！
    a.ldrb(0, 4, OFF_SYNC_BRAND_MASK)
    a.tst_imm8(0, 0x01)
    a.beq_w("fs_end_uart")
    a.ldrb(2, 4, OFF_SYNC_BASE_DIM)
    a.movs(1, 0)
    a.cmp_imm(2, 0)
    a.beq_w("fs_end_dim0")
    a.movs(1, 1)
    a.label("fs_end_dim0")
    a.ldrb(3, 4, OFF_SYNC_BASE_CCT)
    dual.add_flash_temperature(a, 4, dual.BASELINE)
    a.ldrb(0, 4, OFF_SYNC_GID)
    a.bl("Send_24G_Led")
    a.label("fs_end_uart")
    a.ldrb(0, 4, OFF_ENGINE_ENABLE)
    a.tst_imm8(0, 0x04)
    a.beq_w("fs_check_trig")
    a.movs(0, 0)                        # phase = 0 (回暗)
    a.bl("Send_FlashSync_B8")

    # 3. 消费快门/TEST 触发标志
    a.label("fs_check_trig")
    a.ldrb(0, 4, OFF_TRIGGER_PENDING)
    a.cmp_imm(0, 0)
    a.beq_w("fs_ret")
    a.movs(1, 0)
    a.strb(1, 4, OFF_TRIGGER_PENDING)   # 立即消费标志
    # 校验消抖 / 使能 / 同步模式
    a.ldrb(0, 4, OFF_DEBOUNCE_TICKS)
    a.cmp_imm(0, 0)
    a.bne_w("fs_ret")                   # 20ms 消抖锁生效中 -> 忽略重复触发!
    a.ldrb(0, 4, OFF_ENGINE_ENABLE)
    a.tst_imm8(0, 0x02)                 # bit1 = 闪光同步使能
    a.beq_w("fs_ret")
    a.ldrb(0, 4, OFF_FLASH_SYNC_MODE)
    a.cmp_imm(0, 0)
    a.beq_w("fs_ret")
    # 正式触发常亮灯闪光脉冲！
    a.movs(0, 4)                        # 4 × 5ms = 20ms 消抖
    a.strb(0, 4, OFF_DEBOUNCE_TICKS)
    a.ldrh(0, 4, OFF_SYNC_PULSE_TICKS)
    a.cmp_imm(0, 0)
    a.bne_w("fs_pt_ok")
    a.movs(0, 12)
    a.label("fs_pt_ok")
    a.strh(0, 4, OFF_SYNC_ACTIVE_REM)
    a.ldrb_w(0, 4, OFF_FIRE_COUNT)
    a.adds_imm3(0, 0, 1)
    a.uxtb(0, 0)
    a.strb_w(0, 4, OFF_FIRE_COUNT)
    # 2.4G 高亮度闪光脉冲
    a.ldrb(0, 4, OFF_SYNC_BRAND_MASK)
    a.tst_imm8(0, 0x01)
    a.beq_w("fs_fire_uart")
    a.movs(1, 1)                        # power_on = 1
    a.ldrb(2, 4, OFF_SYNC_PEAK_DIM)
    a.ldrb(3, 4, OFF_SYNC_PEAK_CCT)
    dual.add_flash_temperature(a, 4, dual.PEAK)
    a.ldrb(0, 4, OFF_SYNC_GID)
    a.bl("Send_24G_Led")
    a.label("fs_fire_uart")
    # 若开启 UART 推送使能，立即发 0xF0 0xB8 (phase=1)
    a.ldrb(0, 4, OFF_ENGINE_ENABLE)
    a.tst_imm8(0, 0x04)
    a.beq_w("fs_ret")
    a.movs(0, 1)                        # phase = 1 (脉冲开始)
    a.bl("Send_FlashSync_B8")
    a.label("fs_ret")
    a.pop(0xE0, pc=True)

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 子函数: Tick_Timeline (r4 = EXT_RAM_BASE)
    # 16 步时间轴 5ms 推进，步切换自动发 2.4G 与 USART2 0xF0 0xBA
    # -----------------------------------------------------------------------
    a.label("Tick_Timeline")
    a.push(0xE0, lr=True)               # push {r5, r6, r7, lr}
    a.ldrb(0, 4, OFF_ENGINE_ENABLE)
    a.tst_imm8(0, 0x01)
    a.beq_w("tl_ret")
    a.ldrb_w(0, 4, OFF_TL_STATE)
    a.cmp_imm(0, 1)                     # 1 = PLAY
    a.bne_w("tl_ret")
    a.ldrb_w(6, 4, OFF_TL_CUR_STEP)     # r6 = cur_step
    a.cmp_imm(6, 15)
    a.bhi_w("tl_stop_err")
    # step_ptr (r5) = EXT_RAM + 0x40 + cur_step * 16
    a.lsls_imm(0, 6, 4)
    a.addw(5, 4, OFF_STEPS_BASE)
    a.add_reg(5, 0)
    # 若当前步尚未发包 (tl_step_applied == 0)，立即输出！
    a.ldrb_w(0, 4, OFF_TL_STEP_APPLIED)
    a.cmp_imm(0, 0)
    a.bne_w("tl_advance")
    a.movs(0, 1)
    a.strb_w(0, 4, OFF_TL_STEP_APPLIED)
    # 2.4G 输出
    a.ldrb(0, 5, SOFF_BRAND_MASK)
    a.tst_imm8(0, 0x01)
    a.beq_w("tl_uart_ba")
    a.ldrb(1, 5, SOFF_MODE)             # mode==0 -> power_on=0, else 1
    a.cmp_imm(1, 0)
    a.beq_w("tl_24_go")
    a.movs(1, 1)
    a.label("tl_24_go")
    a.ldrb(2, 5, SOFF_DIM)
    a.ldrb(3, 5, SOFF_CCT)
    dual.add_flash_temperature(a, 5, dual.STEP_FLASH)
    a.ldrb(0, 5, SOFF_GID)
    a.bl("Send_24G_Led")
    a.label("tl_uart_ba")
    a.ldrb(0, 4, OFF_ENGINE_ENABLE)
    a.tst_imm8(0, 0x04)
    a.beq_w("tl_advance")
    a.mov(0, 6)                         # step_idx
    a.mov(1, 5)                         # step_ptr
    a.bl("Send_Step_BA")

    # 推进步时长
    a.label("tl_advance")
    a.ldrh_w(0, 4, OFF_TL_STEP_ELAPSED)
    a.adds_imm3(0, 0, 1)
    a.uxth(0, 0)
    a.strh_w(0, 4, OFF_TL_STEP_ELAPSED)
    a.ldrh(1, 5, SOFF_DUR_TICKS)
    a.cmp_imm(1, 0)
    a.bne_w("tl_dur_nz")
    a.movs(1, 1)
    a.label("tl_dur_nz")
    a.cmp_reg(0, 1)
    a.bcc_w("tl_ret")                   # elapsed < dur_ticks -> 继续当前步
    # 切换至下一步
    a.movs(0, 0)
    a.strh_w(0, 4, OFF_TL_STEP_ELAPSED)
    a.strb_w(0, 4, OFF_TL_STEP_APPLIED)
    a.adds_imm3(6, 6, 1)
    a.ldrb_w(1, 4, OFF_TL_TOTAL_STEPS)
    a.cmp_imm(1, 0)
    a.bne_w("tl_tot_nz")
    a.movs(1, 1)
    a.label("tl_tot_nz")
    a.cmp_reg(6, 1)
    a.bcc_w("tl_store_step")            # cur_step < total_steps
    # 一轮循环结束，回绕到 0
    a.movs(6, 0)
    a.ldrb_w(2, 4, OFF_TL_LOOP_REM)
    a.cmp_imm(2, 0xFF)                  # 无限循环
    a.beq_w("tl_store_step")
    a.cmp_imm(2, 1)
    a.bls_w("tl_stop_err")              # 最后一轮结束 -> STOP!
    a.subs_imm3(2, 2, 1)
    a.strb_w(2, 4, OFF_TL_LOOP_REM)
    a.label("tl_store_step")
    a.strb_w(6, 4, OFF_TL_CUR_STEP)
    a.b_w("tl_ret")
    a.label("tl_stop_err")
    a.movs(0, 0)
    a.strb_w(0, 4, OFF_TL_STATE)
    a.strb_w(0, 4, OFF_TL_CUR_STEP)
    a.strb_w(0, 4, OFF_TL_LOOP_REM)
    a.label("tl_ret")
    a.pop(0xE0, pc=True)

    a.align(4, pad_byte=0xBF)

    # -----------------------------------------------------------------------
    # 模块 7: Scan_ExtKeys (r4 = EXT_RAM_BASE) — 零冲突直读 GPIOB/C IDR，绝不碰 PA6!
    #   - PC15 + PB5 同时按 0.5s (100 ticks): 启停/切预设 16 步灯光编程时间轴
    #   - PB5  + PB4 同时按 0.5s (100 ticks): 开关常亮灯闪光同步模式
    #   - 单按 PB5       1.0s (200 ticks): 切换常亮灯/LED模式 + C 版安全唤出孤儿页(focus=0->1护栏)
    # -----------------------------------------------------------------------
    a.label("Scan_ExtKeys")
    a.push(0xE0, lr=True)               # push {r5, r6, r7, lr}
    # 读硬件端口 IDR: r5 = GPIOB_IDR, r6 = GPIOC_IDR (低电平 0 = 按下)
    a.mov32(0, GPIOB_IDR); a.ldr(5, 0, 0)
    a.mov32(0, GPIOC_IDR); a.ldr(6, 0, 0)
    # 计算按下状态位到 r7: bit0=PB5按下, bit1=PC15按下, bit2=PB4按下
    a.movs(7, 0)
    a.tst_imm8(5, 0x20)                 # PB5
    a.bne_w("sk_no_pb5")
    a.orr_imm8(7, 7, 0x01)
    a.label("sk_no_pb5")
    a.lsrs_imm(0, 6, 15)                # PC15 -> bit0
    a.and_imm8(0, 0, 1)
    a.cmp_imm(0, 0)
    a.bne_w("sk_no_pc15")
    a.orr_imm8(7, 7, 0x02)
    a.label("sk_no_pc15")
    a.tst_imm8(5, 0x10)                 # PB4
    a.bne_w("sk_no_pb4")
    a.orr_imm8(7, 7, 0x04)
    a.label("sk_no_pb4")

    # ---- 手势 A: PC15 + PB5 (r7 & 0x03 == 0x03) ----
    a.and_imm8(0, 7, 0x03)
    a.cmp_imm(0, 0x03)
    a.bne_w("sk_pc15_pb5_rel")
    # 互斥：清单键 PB5 计数
    a.movs(0, 0); a.strb_w(0, 4, OFF_KEY_PB5_CNT)
    a.ldrb_w(1, 4, OFF_KEY_LATCH)
    a.tst_imm8(1, 0x02)
    a.bne_w("sk_check_pb5_pb4")
    a.ldrb_w(0, 4, OFF_KEY_PC15_PB5_CNT)
    a.adds_imm3(0, 0, 1)
    a.strb_w(0, 4, OFF_KEY_PC15_PB5_CNT)
    a.cmp_imm(0, 100)                   # 0.5s
    a.bcc_w("sk_check_pb5_pb4")
    # 触发 PC15+PB5: 启停时间轴并轮换预设
    a.orr_imm8(1, 1, 0x02)
    a.strb_w(1, 4, OFF_KEY_LATCH)
    a.ldrb_w(0, 4, OFF_TL_STATE)
    a.cmp_imm(0, 1)                     # 正在 PLAY?
    a.beq_w("sk_tl_stop")
    # STOP/PAUSE -> 若当前预设是 0 则切到预设 1 以便立即可见效果，加载并 PLAY!
    a.ldrb_w(0, 4, OFF_TL_PRESET_ID)
    a.bl("Load_Preset")
    a.movs(0, 1); a.strb_w(0, 4, OFF_TL_STATE)
    a.b_short("sk_tl_notify")
    a.label("sk_tl_stop")
    a.movs(0, 0); a.strb_w(0, 4, OFF_TL_STATE)
    # 预设号递增 (0->1->2->3->0) 供下次一键播放
    a.ldrb_w(0, 4, OFF_TL_PRESET_ID)
    a.adds_imm3(0, 0, 1)
    a.and_imm8(0, 0, 3)
    a.bl("Load_Preset")
    a.label("sk_tl_notify")
    a.movs(0, 1); a.strb_w(0, 4, OFF_STATUS_REQ)
    a.b_w("sk_check_pb5_pb4")

    a.label("sk_pc15_pb5_rel")
    a.movs(0, 0); a.strb_w(0, 4, OFF_KEY_PC15_PB5_CNT)
    a.ldrb_w(1, 4, OFF_KEY_LATCH)
    a.bic_imm8(1, 1, 0x02)
    a.strb_w(1, 4, OFF_KEY_LATCH)

    # ---- 手势 B: PB5 + PB4 (r7 & 0x05 == 0x05) ----
    a.label("sk_check_pb5_pb4")
    a.and_imm8(0, 7, 0x05)
    a.cmp_imm(0, 0x05)
    a.bne_w("sk_pb5_pb4_rel")
    a.movs(0, 0); a.strb_w(0, 4, OFF_KEY_PB5_CNT)
    a.ldrb_w(1, 4, OFF_KEY_LATCH)
    a.tst_imm8(1, 0x04)
    a.bne_w("sk_check_pb5_only")
    a.ldrb_w(0, 4, OFF_KEY_PB5_PB4_CNT)
    a.adds_imm3(0, 0, 1)
    a.strb_w(0, 4, OFF_KEY_PB5_PB4_CNT)
    a.cmp_imm(0, 100)                   # 0.5s
    a.bcc_w("sk_check_pb5_only")
    # 触发 PB5+PB4: 开关「常亮灯闪光同步模式」
    a.orr_imm8(1, 1, 0x04)
    a.strb_w(1, 4, OFF_KEY_LATCH)
    a.ldrb(0, 4, OFF_FLASH_SYNC_MODE)
    a.cmp_imm(0, 0)
    a.bne_w("sk_sync_off")
    # OFF -> HYBRID (1), 同步置位 engine_enable.bit1
    a.movs(0, 1); a.strb(0, 4, OFF_FLASH_SYNC_MODE)
    a.ldrb(1, 4, OFF_ENGINE_ENABLE); a.orr_imm8(1, 1, 0x02); a.strb(1, 4, OFF_ENGINE_ENABLE)
    # 发一帧无闪光提示短帧 [0xD5, 0x00] 或队列提示：这里队列发 0xA9 gid 0xD3 1
    a.ldrb(0, 4, OFF_SYNC_BRAND_MASK)
    a.tst_imm8(0, 0x01)
    a.beq_w("sk_sync_notify")
    a.movs(0, 0xA9); a.ldrb(1, 4, OFF_SYNC_GID); a.movs(2, 0xD3); a.movs(3, 1)
    a.bl(spec.rf_queue_frame)
    a.b_short("sk_sync_notify")
    a.label("sk_sync_off")
    a.movs(0, 0); a.strb(0, 4, OFF_FLASH_SYNC_MODE)
    a.label("sk_sync_notify")
    a.movs(0, 1); a.strb_w(0, 4, OFF_STATUS_REQ)
    a.b_w("sk_check_pb5_only")

    a.label("sk_pb5_pb4_rel")
    a.movs(0, 0); a.strb_w(0, 4, OFF_KEY_PB5_PB4_CNT)
    a.ldrb_w(1, 4, OFF_KEY_LATCH)
    a.bic_imm8(1, 1, 0x04)
    a.strb_w(1, 4, OFF_KEY_LATCH)

    # ---- 手势 C: 单键 PB5 长按 1.0s (200 ticks, r7 == 0x01) ----
    a.label("sk_check_pb5_only")
    a.cmp_imm(7, 0x01)
    a.bne_w("sk_pb5_rel")
    a.ldrb_w(1, 4, OFF_KEY_LATCH)
    a.tst_imm8(1, 0x01)
    a.bne_w("sk_ret")
    a.ldrb_w(0, 4, OFF_KEY_PB5_CNT)
    a.adds_imm3(0, 0, 1)
    a.strb_w(0, 4, OFF_KEY_PB5_CNT)
    a.cmp_imm(0, 200)                   # 200 × 5ms = 1.0s
    a.bcc_w("sk_ret")
    # 触发 PB5 长按：翻转 g_sys_cfg[0x0B]
    a.orr_imm8(1, 1, 0x01)
    a.strb_w(1, 4, OFF_KEY_LATCH)
    a.mov32(5, spec.g_sys_cfg)
    a.ldrb(0, 5, 0x0B)
    a.movs(2, 1)
    a.eors(0, 2)
    a.strb(0, 5, 0x0B)                  # r0 = 新 FlashLight Mode (0/1)
    if spec.has_orphan_screen:
        # C_v1.22 安全唤出隐藏孤儿页 LED_CCT_ScreenView (必须满足主屏 + focus=0->1 护栏!)
        a.cmp_imm(0, 1)
        a.bne_w("sk_pb5_notify")
        a.mov32(5, spec.g_ui_page)
        a.ldrb(1, 5, 0)
        a.cmp_imm(1, 0)                 # 仅当在主屏 Screen1_1 (page==0)
        a.bne_w("sk_pb5_notify")
        # 致命防崩护栏: 若 focus_grp == 0，强制设为 1 (Group A)!
        a.mov32(5, spec.g_ui_focus_grp)
        a.ldrb(1, 5, 0)
        a.cmp_imm(1, 0)
        a.bne_w("sk_c_focus_ok")
        a.movs(1, 1)
        a.strb(1, 5, 0)
        a.label("sk_c_focus_ok")
        a.bl(spec.fe_get_instance)      # r0 = FrontendApplication::getInstance()
        a.cmp_imm(0, 0)
        a.beq_w("sk_pb5_notify")        # NULL 护栏
        a.bl(spec.goto_led_cct)         # gotoLED_CCT_ScreenScreenNoTransition(r0)
        a.ldrb_w(0, 4, OFF_ORPHAN_OPEN_CNT)
        a.adds_imm3(0, 0, 1)
        a.uxtb(0, 0)
        a.strb_w(0, 4, OFF_ORPHAN_OPEN_CNT)
    a.label("sk_pb5_notify")
    a.movs(0, 1); a.strb_w(0, 4, OFF_STATUS_REQ)
    a.b_w("sk_ret")

    a.label("sk_pb5_rel")
    a.movs(0, 0); a.strb_w(0, 4, OFF_KEY_PB5_CNT)
    a.ldrb_w(1, 4, OFF_KEY_LATCH)
    a.bic_imm8(1, 1, 0x01)
    a.strb_w(1, 4, OFF_KEY_LATCH)

    a.label("sk_ret")
    a.pop(0xE0, pc=True)

    # -----------------------------------------------------------------------
    # Flash 常量区：4 套预设表 (4 × 100B = 400B)
    # -----------------------------------------------------------------------
    a.align(4, pad_byte=0xBF)
    a.label("PRESET_TABLE")
    a.emit(_build_presets_blob())
    a.align(4, pad_byte=0xFF)

    # 追加在常量表后面，既有引擎、预设内容和引用地址全部不变。
    _emit_modeling_drag(a, spec)

    code = a.build()
    if INJ_BASE + len(code) > INJ_LIMIT:
        raise ValueError("注入代码 %dB 超出 96KB 安全上限" % len(code))

    symbols = dict(a.labels)
    symbols["INJ_END"] = INJ_BASE + len(code)
    symbols["INJ_SIZE"] = len(code)
    return code, symbols


def engine_code_ranges(symbols: Dict[str, int]) -> List[Tuple[int, int]]:
    """跳过预设数据，仅反汇编注入的可执行指令。"""
    ranges = [(INJ_BASE, symbols["PRESET_TABLE"])]
    if "cct_detail_start" in symbols:
        ranges.append((symbols["cct_detail_start"], symbols["INJ_END"]))
    return ranges


# ===========================================================================
# 补丁区域总表与原位应用引擎
# ===========================================================================
def modeling_regions(ver_id: str) -> List[Tuple[int, bytes, bytes, str]]:
    """Built-in flash light controls only. No BLE, SYNC, timer or programme hooks."""
    spec = SPECS[ver_id]
    start = 0x081D8000
    a = Thumb2Asm(start)
    _emit_modeling_drag(a, spec)
    blob = a.build()
    if not blob or len(blob) > 0x1000:
        raise ValueError("X3 Pro modelling drag exceeds reserved space")
    items = [
        (va, bytes.fromhex(orig), bytes.fromhex(new), desc)
        for item in spec.cct_patches if isinstance(item, ModelingPatch)
        for va, orig, new, desc in (item,)
    ]
    for va, orig, name, desc in _DRAG[ver_id].hooks():
        before = bytes.fromhex(orig)
        after = Thumb2Asm.enc_bw(va, a.labels[name]) + b"\x00\xbf" * ((len(before) - 4) // 2)
        items.append((va, before, after, desc))
    items.append((start, b"\xff" * len(blob), blob, "造型灯色温拖动"))
    return items


def build_patch_plan(spec: X3ProLedSpec) -> Tuple[List[Tuple[int, bytes, bytes, str]], Dict[str, int]]:
    """返回 ([(va, before, after, desc), ...], symbols)。"""
    inj_blob, syms = build_engine_injection(spec)
    patches: List[Tuple[int, bytes, bytes, str]] = []

    # 1) 模块 1: Bug #1 入口跳转 (4B)
    patches.append((
        spec.bug1_patch_va,
        bytes.fromhex("e06b0922"),
        Thumb2Asm.enc_bw(spec.bug1_patch_va, syms["fix_bug1_led_cct_plus"]),
        "模块1 Bug#1: 单组LED CCT '+' 跳转 52B 通用蹦床 @ 0x081D0000",
    ))

    # 2) 模块 2: Bug #2 (增量 2 处 4B + 全量孪生 1 处 2B)
    patches.append((
        spec.bug2_inc1_va,
        bytes.fromhex("98f80930"),
        bytes.fromhex("97f80430"),
        "模块2 Bug#2: Multi LED CCT 增量同步 #1 改读 g_multi[4]",
    ))
    patches.append((
        spec.bug2_inc2_va,
        bytes.fromhex("98f80930"),
        bytes.fromhex("97f80430"),
        "模块2 Bug#2: Multi LED CCT 增量同步 #2 改读 g_multi[4]",
    ))
    patches.append((
        spec.bug2_full_va,
        bytes.fromhex("6b7a"),
        bytes.fromhex("3b79"),
        "模块2 Bug#2孪生: Multi LED CCT 全量同步改读 g_multi[4]",
    ))

    # 3) 模块 3: 1800K–10000K 全量程解锁 + 滑条除数修复
    for va, orig_hex, new_hex, desc in spec.cct_patches:
        patches.append((va, bytes.fromhex(orig_hex), bytes.fromhex(new_hex), "模块3 CCT: " + desc))

    for va, orig_hex, label, desc in _DRAG[spec.ver_id].hooks():
        before = bytes.fromhex(orig_hex)
        after = Thumb2Asm.enc_bw(va, syms[label]) + b"\x00\xbf" * ((len(before) - 4) // 2)
        patches.append((va, before, after, "模块3 造型灯色温拖动: " + desc))

    # 4) 模块 4: HOOK_BLE_DISP (6B: B.W Hook_BLE_Dispatch + NOP)
    patches.append((
        spec.hook_ble_disp,
        spec.ble_disp_orig,
        Thumb2Asm.enc_bw(spec.hook_ble_disp, syms["Hook_BLE_Dispatch"]) + b"\x00\xbf",
        "模块4 HOOK_BLE_DISP: 统一回移植 0xA0/0xA1 + 0xF0 0xB0..0xBF ISR入队",
    ))

    # 5) 模块 5: HOOK_RF2_BW (4B: 替换 RF_Send2B+0x10 尾调 b.w RF_Tx2B_HW)
    patches.append((
        spec.hook_rf2_bw,
        Thumb2Asm.enc_bw(spec.hook_rf2_bw, spec.rf_tx2b_hw),
        Thumb2Asm.enc_bw(spec.hook_rf2_bw, syms["Hook_RF_Send2B"]),
        "模块5 Hook_RF_Send2B: 零延迟快门/TEST捕获链（先发RF_Tx2B_HW兼容keypatch）",
    ))

    # 6) 模块 6/7: HOOK_MAIN_5MS (4B: 替换 main() bl RF_TxScheduler)
    patches.append((
        spec.hook_main_5ms,
        Thumb2Asm.enc_bl(spec.hook_main_5ms, spec.rf_tx_scheduler),
        Thumb2Asm.enc_bl(spec.hook_main_5ms, syms["Hook_Main5msTick"]),
        "模块6/7 Hook_Main5msTick: 5ms时间轴+闪光同步脉冲+BLE队列+零冲突按键",
    ))

    # 7) 注入代码区 @ 0x081D0000
    patches.append((
        INJ_BASE,
        b"\xff" * len(inj_blob),
        inj_blob,
        "注入引擎代码与4套预设表 @ 0x081D0000 (%d B)" % len(inj_blob),
    ))

    return patches, syms


def apply_led_prog(data: bytes, ver_id: str) -> Tuple[bytes, Dict]:
    """对原版固件或已打 keypatch 私有密钥补丁的固件执行原位补丁。

    返回 (patched_bytes, metadata)。长度与输入分毫不差。
    """
    vid = resolve_ver_id(ver_id)
    spec = SPECS[vid]

    if len(data) != spec.image_size:
        raise ValueError("%s 固件长度不匹配: 实际 %d, 期望 %d"
                         % (vid, len(data), spec.image_size))

    in_sha256 = hashlib.sha256(data).hexdigest()
    input_kind = "official_stock" if in_sha256 == spec.orig_sha256 else "overlay_keypatch_or_custom"

    # 安全红线 #1: 必须确认整个 0x081D0000..0x081EBFFF (112 KB) 为全 0xFF 擦除态
    free_off0 = INJ_BASE - FLASH_BASE
    free_off1 = FREE_CHECK_END - FLASH_BASE
    free_slice = data[free_off0:free_off1]
    if any(b != 0xFF for b in free_slice):
        raise ValueError("%s 注入安全区 0x%08X..0x%08X 非全 0xFF（是否已打过本补丁或镜像受损？）"
                         % (vid, INJ_BASE, FREE_CHECK_END - 1))

    patches, syms = build_patch_plan(spec)
    buf = bytearray(data)
    patch_log = []
    changed_bytes = 0

    for va, before, after, desc in patches:
        if len(before) != len(after):
            raise ValueError("补丁 0x%08X 长度不等 (%d vs %d)" % (va, len(before), len(after)))
        if va + len(after) > PROTECTED_TAIL_VA:
            raise ValueError("严重违规：补丁 0x%08X 触碰禁区 0x%08X+！" % (va, PROTECTED_TAIL_VA))
        off = va - FLASH_BASE
        got = bytes(data[off:off + len(before)])
        if got != before:
            raise ValueError(
                "%s 补丁点 0x%08X 原字节不匹配 (%s): 实际=%s, 期望=%s"
                % (vid, va, desc, got[:16].hex(" "), before[:16].hex(" "))
            )
        buf[off:off + len(after)] = after
        diffs = sum(1 for x, y in zip(before, after) if x != y)
        changed_bytes += diffs
        patch_log.append({
            "va": va,
            "offset": off,
            "size": len(after),
            "diffs": diffs,
            "before": before.hex() if len(before) <= 16 else f"ff*{len(before)}",
            "after": after.hex() if len(after) <= 16 else f"<{len(after)}B>",
            "desc": desc,
        })

    patched = bytes(buf)
    assert len(patched) == len(data), "原位补丁严禁改变固件长度"
    # 安全红线 #2: 0x081EC000..EOF (配置页/Preset/热靴子MCU) 逐字节 100% 零修改断言
    tail_off = PROTECTED_TAIL_VA - FLASH_BASE
    assert patched[tail_off:] == data[tail_off:], "严重错误：0x081EC000..EOF 禁区发生修改！"

    meta = {
        "ver_id": vid,
        "short_id": spec.short_id,
        "input_kind": input_kind,
        "in_sha256": in_sha256,
        "out_sha256": hashlib.sha256(patched).hexdigest(),
        "image_size": len(patched),
        "patch_count": len(patch_log),
        "changed_bytes": changed_bytes,
        "inj_base": INJ_BASE,
        "inj_size": syms["INJ_SIZE"],
        "symbols": syms,
        "patch_log": patch_log,
    }
    return patched, meta


# ===========================================================================
# CLI 命令行入口
# ===========================================================================
def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Godox X3 Pro 全 5 版常亮灯控制 + 16 步灯光编程原位补丁引擎"
    )
    ap.add_argument("--ver", help="目标版本: x3pro_c/s/n/f/o 或 c/s/n/f/o")
    ap.add_argument("--all", action="store_true", help="批量生成全部 5 个官方版本")
    ap.add_argument("--in", dest="in_file", help="指定输入镜像（支持已打 keypatch 固件叠加）")
    ap.add_argument("--out", dest="out_file", help="指定单个输出 .bin 路径")
    ap.add_argument("--out-dir", default=os.path.join(_HERE, "out", "led_prog"),
                    help="批量输出目录（默认 keypatch/out/led_prog）")
    ap.add_argument("--container", action="store_true",
                    help="同时打包官方 Godox G3 V2.0 容器（_container.bin）")
    ap.add_argument("--dump-disasm", action="store_true",
                    help="使用 Capstone 反汇编打印注入代码供人工复核")
    args = ap.parse_args(argv)

    if not args.all and not args.ver:
        ap.error("请指定 --ver <id> 或 --all")

    targets = list(SPECS.keys()) if args.all else [resolve_ver_id(args.ver)]
    os.makedirs(args.out_dir, exist_ok=True)

    for vid in targets:
        spec = SPECS[vid]
        in_path = args.in_file if (args.in_file and not args.all) else find_official_firmware(spec)
        raw = open(in_path, "rb").read()
        patched, meta = apply_led_prog(raw, vid)

        if args.out_file and not args.all:
            out_path = args.out_file
            os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        else:
            suffix = "_overlay" if meta["input_kind"] != "official_stock" else ""
            out_path = os.path.join(args.out_dir, f"{spec.out_stem}{suffix}.bin")

        with open(out_path, "wb") as f:
            f.write(patched)

        print(f"[{vid}] {meta['input_kind']} -> {out_path}")
        print(f"    size={meta['image_size']} B | patches={meta['patch_count']} | "
              f"diff_bytes={meta['changed_bytes']} | inj={meta['inj_size']} B @ 0x{INJ_BASE:08X}")
        print(f"    in_sha256 ={meta['in_sha256']}")
        print(f"    out_sha256={meta['out_sha256']}")

        if args.container:
            base_name = os.path.basename(out_path)
            c_path = out_path[:-4] + "_container.bin" if out_path.endswith(".bin") else out_path + "_container.bin"
            c_blob = container.build(patched, base_name)
            c_info = container.verify(c_blob)
            if not c_info["ok"]:
                raise RuntimeError("G3 容器自检失败: %r" % (c_info,))
            with open(c_path, "wb") as f:
                f.write(c_blob)
            print(f"    container ={c_path} ({len(c_blob)} B, md5={c_info['md5']}, name={c_info['name']})")

        if args.dump_disasm:
            from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
            md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
            rev_syms = {v: k for k, v in meta["symbols"].items() if isinstance(v, int)}
            print(f"    --- Capstone Disassembly ({vid}) ---")
            for start, end in engine_code_ranges(meta["symbols"]):
                for ins in md.disasm(patched[start - FLASH_BASE:end - FLASH_BASE], start):
                    if ins.address in rev_syms:
                        print(f"    <{rev_syms[ins.address]}>:")
                    print(f"      0x{ins.address:08X}: {ins.bytes.hex():<10s} {ins.mnemonic:<8s} {ins.op_str}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
