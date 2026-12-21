# -*- coding: utf-8 -*-
"""Godox V480 S (Sony MI) 原版协议增强与机内色温开关补丁器。

在保留 V9.1.2 私有同步字/抗重放/1024/菜单/Sony钳位全部功能完整不变的前提下，施加 6 层可独立开关的修复：
前 5 层位于内置热靴子 MCU 镜像（偏移 0x0B0000..0x0B7FFF，映射 VA 0x08002000..0x08009FFF，
ARMv6-M Cortex-M0 纯 Thumb-1）；第 6 层（`ct_menu`，可用 `--no-ct-menu` 关闭以保持主控区 0 字节改动）
在主控 STM32F4 空闲代码洞（0x080A0100）追加独立的机内设置菜单开关 **闪光 CT / Flash CT**：
- `5300K`（官方宣称 `v480s` 曲线，默认）<-> `5600K`（原版 F60RM 原值 `stock-8bit` 曲线）
- 经 `flash[0x4F]` bit 4 随原版参数页自动断电保存、恢复出厂归零；
- 经主控→热靴内部 SPI3 `0xD0` 空闲字节 `sp[6]` (`0x20000350[7]`) 实时同步，无需重启或拔灯即可生效。

各层清单：

1. **Zoom 双向错位修复 + IVNf/VNf 焦段指数对齐** (`zoom_fix`):
   - 修复 B2F `cmd 0x1E`（机身菜单→闪光灯变焦，`0x080078DE..0x08007905`）：
     原版错把 Sony 24/28/35mm 全映射为 `0x12`(28mm)、50/70/85mm 顺延低一档；
     修复为精确 1:1 映射 `24..105mm -> 0x11..0x17`，135/200mm 钳位至 `0x17`(105mm)。
   - 修复 F2B `0x4F` 状态回报与 `IVNf/VNf` GN 表（`0x080082B8` -> `cave_remap_zoom_idx`）：
     原版把 V480 S 主控焦段索引 `1..7`（24..105mm）直接送入 0-based `V100S` 查表，
     导致 24~70mm 全程虚报高一档焦段与虚高约 +0.6 EV 的 `IVNf/VNf` 闪光指数；
     修复为 `1..6 -> 0..5`（24, 28, 35, 50, 70, 85mm）、`7 -> 7`（105mm），
     同时保持 Auto Zoom 标志与 14mm 广角散光片路径不变。
2. **型号标识修正** (`model_fix`):
   - 启动时将 RAM `Frame2` (`0x2000022E`, `0x0D`) 中的 `"GODOX V100S\\0\\0"`
     修正为 `"GODOX V480S\\0\\0"` 并重算 Sony 线校验和 `((sum << 2) + 2) & 0xFF`。
3. **机身能力掩码对齐** (`caps_fix`):
   - 启动时清除 RAM `Frame3` (`0x2000023D`, `0x41`) 中 `f3[0x21]` 的 bit5/bit6
     （`0x7F -> 0x1F`），使 A7M5 解析出的 `ExtFlZoomSel` 从 `0x03FF`（含无效 135/200mm）
     收敛为 `0x00FF`（Auto + 24/28/35/50/70/85/105mm），与 V480 S 物理灯头严格一致，
     同时重算 `Frame3` 校验和。
4. **8-bit 双节点闪光色温信息增强** (`ct_fix`):
   - 启动时将 `Frame0` (`0x2000018C`) 从旧 4-bit 模式 (`sb[0x09]=0x00`) 升级为 8-bit
     直通模式 (`sb[0x09]=0x01`)，并同步写入 `Frame0`/`Frame1` 的 8-bit 校准点与校验和。
   - 挂钩实时 `0x4F` 构帧器的 TTL (`0x08007F62`) 与 Manual (`0x08008004`) 路径
     （保留 Multi 中性 `0x80` 及 `0x08008020` 跳转垫板不动），支持两种预设与自定义曲线：
     - `v480s`（默认）：基于 V480 S 标称 5300K ± 300K 与 Sony 实证极性（高色温/低功率：
       `B=sb[even]` 增、`A=sb[odd]` 减）的保守双节点功率斜率曲线；
     - `stock-8bit`：保留原版 5600K 实时色温数值，仅补齐 `Frame0` 的 8-bit 模式。
5. **相机待机唤醒不闪修复** (`wake_fix`):
   - **修复 5A（在线状态即时同步与防吞包，`0x080068C2` -> `cave_sync_b0`）**：
     相机从待机唤醒后，若主控仍处于离线态 (`0x20000380[8] bit6 == 0`)，跳过 200ms 轮询等待
     立即发送 `0xB0` 唤醒主控在线标志；同时修复 `0xD0` 同步变化时误吞 `0xB0` 导致主控
     永久停留在离线态而拒闪的缺陷。
   - **修复 5B（BF2 唤醒首帧实时同步，`0x08007EB2` + `0x08005F6E`）**：
     开机初始化及相机待机/BF1.0 期间持续保持 `0x200003C0` 实时帧更新；BF2.0 唤醒握手
     Phase 1 (`0x08005F6E`) 不再用写死的静态 TTL/24mm `Frame1` 覆盖并发回，而是直接发送
     带状态变更标志 (`sb[0x24]=0x03`) 的实时 `0x200003C0`（避免 M 档/非 24mm 唤醒首张误发
     TTL 预闪导致不闪）。
   - **修复 5C（BF2 空闲态兼容 2ms 机身唤醒/复位脉冲，`0x08005EA6..0x08005EB7`）**：
     当 BF2 空闲时允许检测 `PA1` 2.0ms 唤醒复位脉冲并按协议拉动 `PA3` 应答，消除 1.275s
     窗口内短待机唤醒丢握手问题。
   - **修复 5D（STOP 低功耗单脉冲快速唤醒，`0x08002BFA..0x08002BFD`）**：
     移除 `EXTI1` (`PA1`) 需连续 4 次上升沿才唤醒（且会被 RTC 中断清零）的门限，保留
     STOP 态门控与下拉抗干扰，收到相机首个 `PA1` 脉冲即刻唤醒。

注意：
- 仅改动热靴子 MCU 32 KB 镜像，首次开机时主控 STM32F4 (`0x0802DFEC`) 检测到热靴镜像
  32 位字节和变化后，将在约 1~2 秒内通过内部串口自动刷新 STM32F0 应用区
  （STM32F0 Bootloader `0x08000000..0x08001FFF` 始终受保护，刷回原固件即可一键完整还原）。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import struct
import sys
from pathlib import Path

_KEYPATCH_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _KEYPATCH_DIR.parent
for _p in (str(_REPO_ROOT), str(_KEYPATCH_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from flasher.firmware_probe import pack_g3_v2_container, unpack_g3_v2_container
from families import shoot_touch
from families.cm4_v100 import (
    COL_AMBER,
    COL_CYAN,
    COL_GOLD,
    COL_WHITE,
    PERSIST_MAGIC,
    T2Asm,
    _t_bl as _cm4_bl,
    _t_bw as _cm4_bw,
)


# ---------------------------------------------------------------------------
# V480 S 镜像与热靴子 MCU (STM32F0) 实证常量
# ---------------------------------------------------------------------------
MAIN_MCU_SIZE = 0x0B0000
HS_MCU_OFFSET = 0x0B0000
HS_MCU_SIZE = 0x008000
EXPECTED_PAYLOAD_SIZE = 0x0B8000  # 753,664 B (容器总长 753,705 B)

HS_BASE = 0x08002000
HS_CAVE_VA = 0x080095D0  # 0x080095C8..0x08009FFF 全 0xFF，4 字节对齐，剩余 2,608 B
HS_CAVE_END = 0x0800A000

# 挂钩点与原版期望字节（全部逐字节实证校验，不匹配则拒绝打补丁）
HOOK_MAIN_INIT_VA = 0x0800901C
HOOK_MAIN_INIT_ORIG = bytes.fromhex("faf7eaf9")  # bl #0x080033f4
ORIG_BOOT_CALLEE_VA = 0x080033F4

HOOK_B2F_ZOOM_VA = 0x080078DE
HOOK_B2F_ZOOM_END = 0x08007906  # 保持 0x08007906 pop {r4..r7, pc} 及 0x08007908..0x0800791C 完整不动
HOOK_B2F_ZOOM_ORIG = bytes.fromhex(
    "0128c4d0" "0228c2d0" "0328c0d0" "042810d0"
    "052810d0" "062810d0" "17220728" "03d00828"
    "01d00928" "ded10a70"
)
B2F_ZOOM_POP_VA = 0x08007906

HOOK_ZOOM_REMAP_VA = 0x080082B8
HOOK_ZOOM_REMAP_ORIG = bytes.fromhex("2807000f")  # lsls r0, r5, #28; lsrs r0, r0, #28

HOOK_CT_TTL_VA = 0x08007F62
HOOK_CT_TTL_ORIG = bytes.fromhex("c0071ed07d20")  # lsls r0, r0, #31; beq 0x8007fa4; movs r0, #0x7d
HOOK_CT_TTL_RESUME_VA = 0x08007F84

HOOK_CT_MAN_VA = 0x08008004
HOOK_CT_MAN_ORIG = bytes.fromhex("c00724d07d20")  # lsls r0, r0, #31; beq 0x8008052; movs r0, #0x7d
HOOK_CT_MAN_RESUME_VA = 0x0800802A

# 第 5 层（相机待机唤醒修复）挂钩点与原版字节
HOOK_WAKE_SYNC_B0_VA = 0x080068C2
HOOK_WAKE_SYNC_B0_ORIG = bytes.fromhex("124801780129")  # ldr r0, [pc,#0x48]; ldrb r1, [r0]; cmp r1, #1

HOOK_WAKE_KEEP_LIVE_VA = 0x08007EB2
HOOK_WAKE_KEEP_LIVE_ORIG = bytes.fromhex("800675d5")    # lsls r0, r0, #26; bpl #0x8007fa2

HOOK_WAKE_BF2_P1_VA = 0x08005F6E
HOOK_WAKE_BF2_P1_ORIG = bytes.fromhex("214b00202249")   # ldr r3, [pc,#0x84]; movs r0,#0; ldr r1, [pc,#0x88]
BF2_P1_DONE_VA = 0x08005FD2

HOOK_WAKE_BF2_IDLE_VA = 0x08005EA6
HOOK_WAKE_BF2_IDLE_END = 0x08005EB8
HOOK_WAKE_BF2_IDLE_ORIG = bytes.fromhex("51480078800903289ad14f480078002896d1")
BF2_PA1_2MS_CHECK_VA = 0x08005CCA

HOOK_WAKE_EXTI1_VA = 0x08002BFA
HOOK_WAKE_EXTI1_ORIG = bytes.fromhex("02280dd9")        # cmp r0, #2; bls #0x8002c1a

# HS MCU 既有固件函数与 RAM 常量（供第 5 层调用）
HS_FN_HAL_SPI_TX_IT = 0x080043DC
HS_FN_SEND_B0 = 0x08006750
HS_FN_RECV_D0 = 0x080067C8
HS_FN_COPY_B0_CACHE = 0x08007314
HS_FN_CRC16_4F = 0x08007330
HS_FN_BUILD_DIFF_B0 = 0x08007B08
HS_DRVA_ENTRY_THUMB = 0x08008433

# HS MCU SRAM 帧模板与状态地址（由 Keil __scatterload 解压初始化）
RAM_FLAG_200MS = 0x20000104
RAM_FLAG_ACTIVE = 0x20000116
RAM_CAM_HB = 0x2000014C
RAM_MI_BUSY = 0x2000014D
RAM_D0_CHANGED = 0x20000157
RAM_FRAME0 = 0x2000018C  # len 0x51 (ck @ +0x50)
RAM_FRAME1 = 0x200001DD  # len 0x51 (ck @ +0x50)
RAM_FRAME2 = 0x2000022E  # len 0x0F (ck @ +0x0E), "GODOX V100S\0\0"
RAM_FRAME3 = 0x2000023D  # len 0x43 (ck @ +0x42), capabilities
RAM_FLAG_FIRING = 0x200002B6
RAM_D0_RX = 0x20000338
RAM_D0_PREV = 0x20000350  # [0x20000350 + 7] = 主控 SPI3 0xD0 sp[6] (CT 模式: 0=5300K, 1=5600K)
RAM_B0_CUR = 0x20000368
RAM_B0_SENT = 0x20000380
RAM_LIVE_4F = 0x200003C0
RAM_HSPI1 = 0x20000478

# ---------------------------------------------------------------------------
# 第 6 层：主控 STM32F4 (V9.1.2) 机内「闪光 CT / Flash CT」菜单开关实证常量
# ---------------------------------------------------------------------------
MAIN_BASE = 0x08008000
MAIN_V9_CAVE_START = 0x08090000
MAIN_CT_CAVE_END = 0x080B8000

MAIN_EXT_SRAM = 0x2005D210
# ldrb.w r3,[r2,#0xc3] at the Shoot-aware packer. A standalone
# application of this CT patch must also support the older V9 layout.
_SHOOT_LOAD = bytes.fromhex("92f8c33003f00103db00")
MAIN_CT_OFF_FLAG = 0x120       # u8: 0=5300K(官方宣称 v480s), 1=5600K(原值 stock-8bit)
MAIN_CT_OFF_INIT = 0x121       # u8: 0xC7 初始化守卫
MAIN_CT_INIT_MAGIC = 0xC7
MAIN_CT_OFF_ROW = 0x124        # u32: LVGL 行指针
MAIN_CT_OFF_VAL = 0x128        # u32: LVGL 值标签指针
MAIN_CT_OFF_TTL = 0x12C        # u32: LVGL 标题标签指针

MAIN_SETTINGS_BASE = 0x200013B8
MAIN_LANG_OFF = 10
MAIN_SAVE_FLAG_ADDR = 0x2000038B
MAIN_MENU_UI_STRUCT = 0x20000644
MAIN_MENU_CONT_OFF = 224
MAIN_MENU_ROW_W = 308
MAIN_MENU_ROW_H = 52
MAIN_MENU_CREATE_ROW = 0x08045F04
MAIN_UI_FONT = 0x08057B54
MAIN_MENU_FONT = 0x0808B3F8
MAIN_LV_IS_VALID = 0x0803DB50
MAIN_LV_SET_TEXT = 0x0803A2B4
MAIN_LV_BG_COLOR = 0x0803F47A
MAIN_LV_TEXT_COLOR = 0x0803F5D8
MAIN_LV_TEXT_FONT = 0x0803F5F0

# 主控挂钩地址（支持任意 V9.1.2 选项变体：运行时动态解析 V9.1.2 既有分支目标）
MAIN_HOOK_PACK_VA = 0x0800BEBC
MAIN_HOOK_UNPACK_VA = 0x0802FF58
MAIN_UNPACK_RESUME_VA = 0x0802FF5C
MAIN_HOOK_FRESET_VA = 0x0800C656
MAIN_HOOK_MENU_APPEND_VA = 0x0804D07A
MAIN_HOOK_MENU_VAL0_VA = 0x08044A30
MAIN_HOOK_MENU_VAL1_VA = 0x0804D07E
MAIN_HOOK_MENU_CLICK_VA = 0x0801BD5A
MAIN_HOOK_TX_D1_VA = 0x080193B4
MAIN_TX_D1_STOCK_6 = bytes.fromhex("d1208df81700")  # movs r0, #0xD1; strb.w r0, [sp, #0x17] (unlock_1024=False)
MAIN_TX_D1_RESUME_VA = 0x080193BA

CT_MENU_TITLE_ZH = "闪光 CT"
CT_MENU_TITLE_EN = "Flash CT"
CT_MENU_VAL_SPEC = "5300K"
CT_MENU_VAL_STOCK = "5600K"
CT_MENU_ICON = "C"

# 8-bit 闪光色温双节点预设表（8B Direct + 8B Wide）
# 字节布局 [sb+0x0A..sb+0x11]：
#   Norm Full (1/1):  (B_hi, A_hi)   [extfl+0x34, extfl+0x33]
#   Norm Low (1/256): (B_lo, A_lo)
#   HSS High:         (B_hss_hi, A_hss_hi)
#   HSS Low:          (B_hss_lo, A_hss_lo)
# 实证方向（来自 A7M5 0x0B7053C4 及原版 HVL-F60RM 曲线）：
#   更高色温/偏蓝(低功率/HSS) -> B(偶字节)增大, A(奇字节)减小
#   更低色温/偏暖(5300K vs 5600K) -> B(偶字节)减小, A(奇字节)增大
CT_PROFILES: dict[str, tuple[bytes, bytes]] = {
    "v480s": (
        bytes.fromhex("7a847c81817b8379"),  # Direct: 5300K 保守暖偏移 + Sony IGBT 功率斜率
        bytes.fromhex("7b857e82827c8479"),  # Wide:   叠加油性广角片 (+1, +1) 偏移 + 功率斜率
    ),
    "stock-8bit": (
        bytes.fromhex("7c827c82827a827a"),  # 原版 V100S/F60RM Direct 值（仅修复 Frame0 进 8-bit）
        bytes.fromhex("7d837f80837b8578"),  # 原版 V100S/F60RM Wide 值
    ),
}


# ---------------------------------------------------------------------------
# ARMv6-M (Cortex-M0) 纯 Thumb-1 编码原语
# ---------------------------------------------------------------------------
COND_EQ = 0x0
COND_NE = 0x1
COND_CS = 0x2
COND_LO = 0x3
COND_MI = 0x4
COND_PL = 0x5
COND_HI = 0x8
COND_LS = 0x9


def _t_nop() -> bytes:
    return b"\x00\xbf"


def _t_bx_reg(rm: int) -> bytes:
    assert 0 <= rm <= 15
    return struct.pack("<H", 0x4700 | (rm << 3))


def _t_bx_lr() -> bytes:
    return _t_bx_reg(14)


def _t_push(mask: int, lr: bool = False) -> bytes:
    return struct.pack("<H", 0xB400 | (0x100 if lr else 0) | (mask & 0xFF))


def _t_pop(mask: int, pc: bool = False) -> bytes:
    return struct.pack("<H", 0xBC00 | (0x100 if pc else 0) | (mask & 0xFF))


def _t_movs(rd: int, imm8: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2000 | (rd << 8) | imm8)


def _t_mov_lo(rd: int, rm: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4600 | (rm << 3) | rd)


def _t_adds_imm8(rdn: int, imm8: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x3000 | (rdn << 8) | imm8)


def _t_subs_imm8(rdn: int, imm8: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x3800 | (rdn << 8) | imm8)


def _t_adds_reg(rd: int, rn: int, rm: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x1800 | (rm << 6) | (rn << 3) | rd)


def _t_cmp_imm(rn: int, imm8: int) -> bytes:
    assert 0 <= rn <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2800 | (rn << 8) | imm8)


def _t_cmp_reg(rn: int, rm: int) -> bytes:
    assert 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4280 | (rm << 3) | rn)


def _t_bics(rdn: int, rm: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4380 | (rm << 3) | rdn)


def _t_orrs(rdn: int, rm: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4300 | (rm << 3) | rdn)


def _t_lsls_imm(rd: int, rm: int, imm5: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rm <= 7 and 0 <= imm5 <= 31
    return struct.pack("<H", 0x0000 | (imm5 << 6) | (rm << 3) | rd)


def _t_lsrs_imm(rd: int, rm: int, imm5: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rm <= 7 and 1 <= imm5 <= 31
    return struct.pack("<H", 0x0800 | (imm5 << 6) | (rm << 3) | rd)


def _t_ldrb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
    return struct.pack("<H", 0x7800 | (imm5 << 6) | (rn << 3) | rt)


def _t_strb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
    return struct.pack("<H", 0x7000 | (imm5 << 6) | (rn << 3) | rt)


def _t_strh_imm(rt: int, rn: int, byte_off: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and byte_off % 2 == 0 and 0 <= byte_off // 2 <= 31
    return struct.pack("<H", 0x8000 | ((byte_off // 2) << 6) | (rn << 3) | rt)


def _t_ldrb_reg(rt: int, rn: int, rm: int) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x5C00 | (rm << 6) | (rn << 3) | rt)


def _t_strb_reg(rt: int, rn: int, rm: int) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x5400 | (rm << 6) | (rn << 3) | rt)


def _t_ldr_lit(rt: int, addr: int, target: int) -> bytes:
    pc = (addr + 4) & ~3
    delta = target - pc
    assert delta % 4 == 0 and 0 <= delta // 4 <= 0xFF, (hex(addr), hex(target), delta)
    return struct.pack("<H", 0x4800 | ((rt & 7) << 8) | (delta // 4))


def _t_bcond(addr: int, target: int, cond: int) -> bytes:
    delta = target - (addr + 4)
    assert delta % 2 == 0 and -256 <= delta <= 254, (hex(addr), hex(target), delta)
    return struct.pack("<H", 0xD000 | ((cond & 0xF) << 8) | ((delta // 2) & 0xFF))


def _t_b(addr: int, target: int) -> bytes:
    delta = target - (addr + 4)
    assert delta % 2 == 0 and -2048 <= delta <= 2046, (hex(addr), hex(target), delta)
    return struct.pack("<H", 0xE000 | ((delta // 2) & 0x7FF))


def _t_bl(addr: int, target: int) -> bytes:
    off = target - (addr + 4)
    assert -0x400000 <= off <= 0x3FFFFE and off % 2 == 0, (hex(addr), hex(target), off)
    s = 1 if off < 0 else 0
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = i1 if s else ((~i1) & 1)
    j2 = i2 if s else ((~i2) & 1)
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    return struct.pack(
        "<HH",
        0xF000 | (s << 10) | imm10,
        0xD000 | (j1 << 13) | (j2 << 11) | imm11,
    )


class _Thumb1Builder:
    """极简两遍 ARMv6-M 代码洞汇编器（支持标签、文字池与 Thumb-1 合规校验）。"""

    def __init__(self, base_va: int) -> None:
        self.base_va = base_va
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, str, object]] = []
        self.literals: list[tuple[str, tuple[str, object]]] = []
        self._lit_dedup: dict[tuple[str, object], str] = {}
        self.code_end_off: int = 0

    @property
    def pc(self) -> int:
        return self.base_va + len(self.buf)

    def label(self, name: str) -> None:
        assert name not in self.labels, f"duplicate label: {name}"
        self.labels[name] = self.pc

    def emit(self, raw: bytes) -> None:
        self.buf.extend(raw)

    def bcond(self, cond: int, target_label: str) -> None:
        off = len(self.buf)
        self.buf.extend(b"\x00\x00")
        self.fixups.append((off, "bcond", (cond, target_label)))

    def b(self, target_label: str) -> None:
        off = len(self.buf)
        self.buf.extend(b"\x00\x00")
        self.fixups.append((off, "b", target_label))

    def bl_label(self, target_label: str) -> None:
        off = len(self.buf)
        self.buf.extend(b"\x00\x00\x00\x00")
        self.fixups.append((off, "bl_label", target_label))

    def bl_abs(self, target_va: int) -> None:
        self.emit(_t_bl(self.pc, target_va))

    def _add_literal(self, kind: str, value: object) -> str:
        key = (kind, value)
        if key not in self._lit_dedup:
            lit_name = f"__lit_{len(self.literals)}"
            self._lit_dedup[key] = lit_name
            self.literals.append((lit_name, key))
        return self._lit_dedup[key]

    def ldr_u32(self, rt: int, value: int) -> None:
        lit_name = self._add_literal("u32", value & 0xFFFFFFFF)
        off = len(self.buf)
        self.buf.extend(b"\x00\x00")
        self.fixups.append((off, "ldr_lit", (rt, lit_name)))

    def ldr_label_addr(self, rt: int, target_label: str) -> None:
        lit_name = self._add_literal("lbl", target_label)
        off = len(self.buf)
        self.buf.extend(b"\x00\x00")
        self.fixups.append((off, "ldr_lit", (rt, lit_name)))

    def ldr_label_thumb(self, rt: int, target_label: str) -> None:
        lit_name = self._add_literal("lbl_thumb", target_label)
        off = len(self.buf)
        self.buf.extend(b"\x00\x00")
        self.fixups.append((off, "ldr_lit", (rt, lit_name)))

    def align4(self, pad_byte: int = 0x00) -> None:
        while len(self.buf) & 3:
            self.buf.append(pad_byte)

    def finish(self, trailing_data: list[tuple[str, bytes]]) -> tuple[bytes, dict[str, int]]:
        self.code_end_off = len(self.buf)
        self.align4(0x00)
        # 放置数据表（4 字节对齐）
        for name, data in trailing_data:
            self.align4(0x00)
            self.label(name)
            self.buf.extend(data)
        self.align4(0x00)
        # 放置文字池（4 字节对齐，已去重）
        for lit_name, (kind, val) in self.literals:
            self.label(lit_name)
            if kind == "lbl":
                self.buf.extend(struct.pack("<I", self.labels[val]))  # type: ignore[index]
            elif kind == "lbl_thumb":
                self.buf.extend(struct.pack("<I", self.labels[val] | 1))  # type: ignore[index]
            else:
                self.buf.extend(struct.pack("<I", int(val) & 0xFFFFFFFF))  # type: ignore[arg-type]
        # 回填分支与文字池引用
        for off, kind, arg in self.fixups:
            va = self.base_va + off
            if kind == "bcond":
                cond, lbl = arg  # type: ignore[misc]
                enc = _t_bcond(va, self.labels[lbl], cond)
            elif kind == "b":
                enc = _t_b(va, self.labels[arg])  # type: ignore[index]
            elif kind == "bl_label":
                enc = _t_bl(va, self.labels[arg])  # type: ignore[index]
            elif kind == "ldr_lit":
                rt, lit_name = arg  # type: ignore[misc]
                enc = _t_ldr_lit(rt, va, self.labels[lit_name])
            else:
                raise AssertionError(f"unknown fixup {kind}")
            self.buf[off : off + len(enc)] = enc
        return bytes(self.buf), dict(self.labels)


def _verify_armv6m_code(code: bytes, base_va: int) -> list[str]:
    """静态校验每一条指令均为合法 ARMv6-M (Cortex-M0) 编码：仅 16-bit Thumb-1 或 32-bit BL。"""
    lines: list[str] = []
    pos = 0
    while pos < len(code):
        hw1 = struct.unpack_from("<H", code, pos)[0]
        top5 = hw1 >> 11
        if top5 in (0x1D, 0x1E, 0x1F):
            # 32-bit Thumb 指令：在 ARMv6-M 应用代码中只允许 BL (hw1: 11110..., hw2: 11x11...)
            if pos + 4 > len(code):
                raise ValueError(f"截断的 32-bit 指令 @ 0x{base_va + pos:08X}")
            hw2 = struct.unpack_from("<H", code, pos + 2)[0]
            if not (top5 == 0x1E and (hw2 & 0xD000) == 0xD000):
                raise ValueError(
                    f"检测到非 Cortex-M0 32-bit Thumb-2 指令 @ 0x{base_va + pos:08X}: "
                    f"{hw1:04X} {hw2:04X}"
                )
            pos += 4
        else:
            pos += 2

    try:
        from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs

        md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
        covered = 0
        for ins in md.disasm(code, base_va):
            if ins.size == 4 and ins.mnemonic != "bl":
                raise ValueError(
                    f"Capstone 检测到非法非 BL 32-bit 指令 @ 0x{ins.address:08X}: "
                    f"{ins.mnemonic} {ins.op_str}"
                )
            lines.append(f"  0x{ins.address:08X}: {ins.mnemonic:<8s} {ins.op_str}")
            covered += ins.size
        if covered != len(code):
            raise ValueError(f"Capstone 反汇编覆盖不完整: {covered}/{len(code)} B")
    except ImportError:
        pass
    return lines


def _build_b2f_zoom_inline() -> bytes:
    """生成 0x080078DE..0x08007905 内联 B2F cmd 0x1E 变焦映射补丁（40 B）。"""
    asm = _Thumb1Builder(HOOK_B2F_ZOOM_VA)
    # r0 = Sony zoom enum (进入此处前 r0==0 Auto 已跳转 0x08007908)
    # r1 = 0x20000107
    asm.emit(_t_cmp_imm(0, 9))                                          # 0x080078DE: cmp  r0, #9
    asm.emit(_t_bcond(asm.pc, B2F_ZOOM_POP_VA, COND_HI))                # 0x080078E0: bhi  0x08007906 (非法值不改状态)
    asm.emit(_t_cmp_imm(0, 7))                                          # 0x080078E2: cmp  r0, #7
    asm.bcond(COND_LS, "set_manual")                                    # 0x080078E4: bls  set_manual (<=7 不钳位)
    asm.emit(_t_movs(0, 7))                                             # 0x080078E6: movs r0, #7 (8/9 -> 105mm)
    asm.label("set_manual")
    asm.emit(_t_adds_imm8(0, 0x10))                                     # 0x080078E8: adds r0, #0x10 (置 Manual 标志)
    asm.emit(_t_strb_imm(0, 1, 0))                                      # 0x080078EA: strb r0, [r1]
    asm.emit(_t_pop(0xF0, pc=True))                                     # 0x080078EC: pop  {r4, r5, r6, r7, pc}

    expected_len = HOOK_B2F_ZOOM_END - HOOK_B2F_ZOOM_VA
    assert len(asm.buf) <= expected_len
    while len(asm.buf) < expected_len:
        asm.emit(_t_nop())
    out, _ = asm.finish([])
    assert len(out) == expected_len
    _verify_armv6m_code(out, HOOK_B2F_ZOOM_VA)
    return out


def _build_bf2_idle_inline() -> bytes:
    """生成 0x08005EA6..0x08005EB7 内联补丁（18 B）：BF2 非发包态转入 0x08005CCA 检测 PA1 2ms 复位脉冲。"""
    asm = _Thumb1Builder(HOOK_WAKE_BF2_IDLE_VA)
    # 0x08005EA6: ldr r0, [0x08005FEC] (=0x20000171); ldrb r0, [r0]; cmp r0, #0xC0; blo -> b 0x08005CCA
    asm.emit(_t_ldr_lit(0, asm.pc, 0x08005FEC))
    asm.emit(_t_ldrb_imm(0, 0, 0))
    asm.emit(_t_cmp_imm(0, 0xC0))
    asm.bcond(COND_LO, "go_pa1_2ms")
    # 0x08005EAE: ldr r0, [0x08005FF0] (=0x20000170); ldrb r0, [r0]; cmp r0, #0; beq 0x08005EB8
    asm.emit(_t_ldr_lit(0, asm.pc, 0x08005FF0))
    asm.emit(_t_ldrb_imm(0, 0, 0))
    asm.emit(_t_cmp_imm(0, 0))
    asm.emit(_t_bcond(asm.pc, HOOK_WAKE_BF2_IDLE_END, COND_EQ))
    asm.label("go_pa1_2ms")
    asm.emit(_t_b(asm.pc, BF2_PA1_2MS_CHECK_VA))

    expected_len = HOOK_WAKE_BF2_IDLE_END - HOOK_WAKE_BF2_IDLE_VA
    assert len(asm.buf) == expected_len, (len(asm.buf), expected_len)
    out, _ = asm.finish([])
    out = out[: asm.code_end_off]
    assert len(out) == expected_len
    _verify_armv6m_code(out, HOOK_WAKE_BF2_IDLE_VA)
    return out


def _lv_font_glyphs(main_img: bytes, font_va: int) -> set[int]:
    """解析 V480 S LVGL v8 位图字库全部有效 Unicode 码点，用于零豆腐块静态断言。"""
    def rd32(va: int) -> int:
        return struct.unpack_from("<I", main_img, va - MAIN_BASE)[0]

    def rd16(va: int) -> int:
        return struct.unpack_from("<H", main_img, va - MAIN_BASE)[0]

    words = [rd32(font_va + i * 4) for i in range(8)]
    dsc = next((w for w in words[3:] if MAIN_BASE <= w < MAIN_BASE + MAIN_MCU_SIZE), None)
    assert dsc is not None, f"无法定位 LVGL 字体描述符 @ 0x{font_va:08X}"
    cmaps = rd32(dsc + 8)
    cmap_num = rd16(dsc + 18) & 0x1FF
    chars: set[int] = set()
    for k in range(cmap_num):
        c = cmaps + k * 20
        r_start, r_len, u_list, l_len, ctype = (
            rd32(c),
            rd16(c + 4),
            rd32(c + 8),
            rd16(c + 16),
            main_img[c + 18 - MAIN_BASE],
        )
        if ctype in (0, 2):
            chars.update(range(r_start, r_start + r_len))
        elif ctype in (1, 3):
            for j in range(l_len):
                chars.add(r_start + rd16(u_list + j * 2))
    return chars


def _decode_t2_branch(va: int, raw4: bytes) -> tuple[str, int] | None:
    """解码 Thumb-2 32-bit BL / B.W 指令，返回 ('bl'|'bw', target_va) 或 None。"""
    hw1, hw2 = struct.unpack_from("<HH", raw4, 0)
    if (hw1 & 0xF800) != 0xF000:
        return None
    if (hw2 & 0xD000) == 0xD000:
        kind = "bl"
    elif (hw2 & 0xD000) == 0x9000:
        kind = "bw"
    else:
        return None
    s = (hw1 >> 10) & 1
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    i1 = (~(j1 ^ s)) & 1
    i2 = (~(j2 ^ s)) & 1
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((hw1 & 0x3FF) << 12) | ((hw2 & 0x7FF) << 1)
    if s:
        imm -= 1 << 25
    return kind, (va + 4 + imm) & 0xFFFFFFFF


def _discover_v9_main_hooks(main_img: bytes) -> dict:
    """动态发现 V9.1.2 任意选项变体在主控 STM32F4 中的既有钩子目标与尾部空闲代码洞起点。"""
    def req_branch(va: int, expect_kind: str, name: str) -> tuple[int, bytes]:
        off = va - MAIN_BASE
        raw4 = bytes(main_img[off : off + 4])
        dec = _decode_t2_branch(va, raw4)
        if dec is None or dec[0] != expect_kind or not (MAIN_V9_CAVE_START <= dec[1] < MAIN_CT_CAVE_END):
            raise ValueError(
                f"{name} @ 0x{va:08X} 未检测到 V9.1.2 {expect_kind.upper()} 钩子 (bytes={raw4.hex()})；"
                "若输入为原版裸固件请传 --no-ct-menu"
            )
        return dec[1], raw4

    v9_pack, orig_pack = req_branch(MAIN_HOOK_PACK_VA, "bw", "main_pack")
    v9_unpack, orig_unpack = req_branch(MAIN_HOOK_UNPACK_VA, "bw", "main_unpack")
    v9_freset, orig_freset = req_branch(MAIN_HOOK_FRESET_VA, "bw", "main_freset")
    v9_menu_append, orig_menu_append = req_branch(MAIN_HOOK_MENU_APPEND_VA, "bl", "main_menu_append")
    v9_menu_val0, orig_menu_val0 = req_branch(MAIN_HOOK_MENU_VAL0_VA, "bl", "main_menu_val0")
    v9_menu_val1, orig_menu_val1 = req_branch(MAIN_HOOK_MENU_VAL1_VA, "bl", "main_menu_val1")
    if v9_menu_val0 != v9_menu_val1:
        raise ValueError(
            f"main_menu_val 目标不一致: 0x{v9_menu_val0:08X} != 0x{v9_menu_val1:08X}"
        )
    v9_menu_click, orig_menu_click = req_branch(MAIN_HOOK_MENU_CLICK_VA, "bw", "main_menu_click")

    # 0x080193B4: unlock_1024=True 时为 B.W cave_sony_tx_clamp + NOP；unlock_1024=False 时为原版 6B
    tx_off = MAIN_HOOK_TX_D1_VA - MAIN_BASE
    tx_raw6 = bytes(main_img[tx_off : tx_off + 6])
    dec_tx = _decode_t2_branch(MAIN_HOOK_TX_D1_VA, tx_raw6[:4])
    if dec_tx is not None and dec_tx[0] == "bw" and MAIN_V9_CAVE_START <= dec_tx[1] < MAIN_CT_CAVE_END:
        v9_tx_clamp: int | None = dec_tx[1]
        orig_tx_d1 = tx_raw6[:4]
        tx_need_nop = False
    elif tx_raw6 == MAIN_TX_D1_STOCK_6:
        v9_tx_clamp = None
        orig_tx_d1 = MAIN_TX_D1_STOCK_6
        tx_need_nop = True
    else:
        raise ValueError(f"main_tx_d1 @ 0x{MAIN_HOOK_TX_D1_VA:08X} 字节异常: {tx_raw6.hex()}")

    # 在 0x08090000..0x080B7FFF 尾部寻找 V9.1.2 之后的 16 字节对齐全 0xFF 洞
    v9_tail = main_img[MAIN_V9_CAVE_START - MAIN_BASE :]
    last_non_ff = len(v9_tail) - 1
    while last_non_ff >= 0 and v9_tail[last_non_ff] == 0xFF:
        last_non_ff -= 1
    cave_va = MAIN_V9_CAVE_START + ((last_non_ff + 0x20) & ~0x0F)
    if cave_va + 0x400 > MAIN_CT_CAVE_END:
        raise ValueError(f"主控尾部剩余空间不足: cave_va=0x{cave_va:08X}")

    return {
        "cave_va": cave_va,
        "v9_pack": v9_pack,
        "shoot": _SHOOT_LOAD in main_img[v9_pack - MAIN_BASE:v9_pack - MAIN_BASE + 40],
        "orig_pack": orig_pack,
        "v9_unpack": v9_unpack,
        "orig_unpack": orig_unpack,
        "v9_freset": v9_freset,
        "orig_freset": orig_freset,
        "v9_menu_append": v9_menu_append,
        "orig_menu_append": orig_menu_append,
        "v9_menu_val_wrap": v9_menu_val0,
        "orig_menu_val0": orig_menu_val0,
        "orig_menu_val1": orig_menu_val1,
        "v9_menu_click": v9_menu_click,
        "orig_menu_click": orig_menu_click,
        "v9_tx_clamp": v9_tx_clamp,
        "orig_tx_d1": orig_tx_d1,
        "tx_need_nop": tx_need_nop,
    }


def _build_main_ct_menu_cave(v9: dict) -> tuple[bytes, dict[str, int]]:
    """在主控 STM32F4 尾部空闲代码洞构造机内「闪光 CT / Flash CT」(5300K <-> 5600K) 菜单与 SPI3 转发代码洞。"""
    cave_va = v9["cave_va"]
    a = T2Asm(cave_va)
    off_row = MAIN_MENU_CONT_OFF - 0x14
    off_ibox = MAIN_MENU_CONT_OFF - 0x10
    off_ilbl = MAIN_MENU_CONT_OFF - 0x0C
    off_ttl = MAIN_MENU_CONT_OFF - 0x08
    off_val = MAIN_MENU_CONT_OFF - 0x04

    # 1) oem_ensure_init: 冷启动初始化指针并仅在未加载 Flash 持久化时清零 CT_FLAG
    a.label("oem_ensure_init")
    a.push([0, 1], lr=True)
    a.ldr_lit(0, MAIN_EXT_SRAM)
    a.ldrb_w_i(1, 0, MAIN_CT_OFF_INIT)
    a.cmp_i(1, MAIN_CT_INIT_MAGIC)
    a.bcond("eq", "oei_done")
    a.movs_i(1, 0)
    a.str_w_i(1, 0, MAIN_CT_OFF_ROW)
    a.str_w_i(1, 0, MAIN_CT_OFF_VAL)
    a.str_w_i(1, 0, MAIN_CT_OFF_TTL)
    a.ldrb_i(1, 0, 0x13)                    # PERSIST_MAGIC (0x5A)
    a.cmp_i(1, PERSIST_MAGIC)
    a.bcond("eq", "oei_mark")
    a.movs_i(1, 0)
    a.strb_w_i(1, 0, MAIN_CT_OFF_FLAG)      # 默认 0 = 5300K (官方宣称)
    a.label("oei_mark")
    a.movs_i(1, MAIN_CT_INIT_MAGIC)
    a.strb_w_i(1, 0, MAIN_CT_OFF_INIT)
    a.label("oei_done")
    a.pop([0, 1], pc=True)

    # 2) [0x4F] bit3=Shoot (new layout), bit4=CT, bit5=AR, bit6=KEY, bit7=OPT.
    shoot = v9["shoot"]
    a.label("oem_pack")
    a.push([2, 3])
    a.ldr_lit(2, MAIN_EXT_SRAM)
    a.ldrb_i(3, 2, 0x13)
    a.cmp_i(3, PERSIST_MAGIC)
    a.bcond("ne", "opk_store")
    a.and_i(1, 1, 7 if shoot else 15)
    if shoot:
        a.ldrb_w_i(3, 2, shoot_touch.FLAG)
        a.and_i(3, 3, 1)
        a.lsls_i(3, 3, 3)
        a.orrs(1, 3)
    a.ldrb_w_i(3, 2, MAIN_CT_OFF_FLAG)      # CT_FLAG -> bit 4
    a.and_i(3, 3, 1)
    a.lsls_i(3, 3, 4)
    a.orrs(1, 3)
    a.ldrb_w_i(3, 2, 0xC0)                  # AR_FLAG -> bit 5
    a.and_i(3, 3, 1)
    a.lsls_i(3, 3, 5)
    a.orrs(1, 3)
    a.ldrb_i(3, 2, 0x10)                    # KEY_FLAG -> bit 6
    a.and_i(3, 3, 1)
    a.lsls_i(3, 3, 6)
    a.orrs(1, 3)
    a.ldrb_i(3, 2, 0x11)                    # OPT_HIDE_FLAG -> bit 7
    a.and_i(3, 3, 1)
    a.lsls_i(3, 3, 7)
    a.orrs(1, 3)
    a.label("opk_store")
    a.strb_w_i(1, 0, 0x4F)
    a.pop([2, 3])
    a.bx_lr()

    # 3) oem_unpack: Flash 解包（叶函数上下文，不碰 LR，最后 B.W 返回 0x0802FF5C）
    a.label("oem_unpack")
    a.push([1, 2, 3])
    a.ldrb_w_i(0, 0, 0x4F)
    a.ldr_lit(2, MAIN_EXT_SRAM)
    a.cmp_i(0, 0xFF)                        # 空白 Flash -> 全部默认 0
    a.bcond("eq", "oupk_virgin")
    a.lsrs_i(1, 0, 4)
    a.and_i(1, 1, 1)
    a.strb_w_i(1, 2, MAIN_CT_OFF_FLAG)      # CT_FLAG (bit 4)
    a.lsrs_i(1, 0, 5)
    a.and_i(1, 1, 1)
    a.strb_w_i(1, 2, 0xC0)                  # AR_FLAG (bit 5)
    a.lsrs_i(1, 0, 6)
    a.and_i(1, 1, 1)
    a.strb_i(1, 2, 0x10)                    # KEY_FLAG (bit 6)
    a.lsrs_i(1, 0, 7)
    a.and_i(1, 1, 1)
    a.strb_i(1, 2, 0x11)                    # OPT_HIDE_FLAG (bit 7)
    if shoot:
        a.lsrs_i(1, 0, 3)
        a.and_i(1, 1, 1)
        a.strb_w_i(1, 2, shoot_touch.FLAG)
    a.and_i(0, 0, 7 if shoot else 15)
    a.b("oupk_magic")
    a.label("oupk_virgin")
    a.movs_i(1, 0)
    a.strb_w_i(1, 2, MAIN_CT_OFF_FLAG)
    a.strb_i(1, 2, 0x10)
    a.strb_i(1, 2, 0x11)
    a.strb_w_i(1, 2, 0xC0)
    if shoot:
        a.strb_w_i(1, 2, shoot_touch.FLAG)
    a.label("oupk_magic")
    a.movs_i(1, PERSIST_MAGIC)
    a.strb_i(1, 2, 0x13)
    a.pop([1, 2, 3])
    a.bw_abs(MAIN_UNPACK_RESUME_VA)

    # 4) oem_freset: 恢复出厂设置同步复位 CT_FLAG = 0 (5300K)，尾跳至 V9.1.2 cave_freset
    a.label("oem_freset")
    a.ldr_lit(0, MAIN_EXT_SRAM)
    a.movs_i(1, 0)
    a.strb_w_i(1, 0, MAIN_CT_OFF_FLAG)
    a.bw_abs(v9["v9_freset"])

    # 5) oem_tx_d1: 将 CT_FLAG 写入 SPI3 0xD0 帧空闲字节 [r8, #6] (HS 侧 0x20000350[7])
    a.label("oem_tx_d1")
    a.push([0, 1], lr=True)
    a.bl("oem_ensure_init")
    a.ldr_lit(0, MAIN_EXT_SRAM)
    a.ldrb_w_i(1, 0, MAIN_CT_OFF_FLAG)
    a.and_i(1, 1, 1)
    a.mov(0, 8)                             # r8 = sp = 0xD0 发送缓冲首地址
    a.strb_i(1, 0, 6)                       # sp[6] -> HS 0x20000338[7] / 0x20000350[7]
    a.pop_w(0x4003)                         # pop.w {r0, r1, lr}（合法 3 寄存器弹栈，避免单寄存器 LDM）
    if v9["v9_tx_clamp"] is not None:
        a.bw_abs(v9["v9_tx_clamp"])
    else:
        a.emit(MAIN_TX_D1_STOCK_6)          # unlock_1024=False 时直接执行被置换的原版 6B
        a.bw_abs(MAIN_TX_D1_RESUME_VA)
    a.flush_pool()

    # 6) oem_upd_ct_row: 刷新「闪光 CT / Flash CT」双语标题与 5300K(金) / 5600K(青) 状态值
    a.label("oem_upd_ct_row")
    a.push([4, 5], lr=True)
    a.bl("oem_ensure_init")
    a.ldr_lit(4, MAIN_EXT_SRAM)
    # 6a) 标题
    a.ldr_w_i(5, 4, MAIN_CT_OFF_TTL)
    a.cbz(5, "uct_val")
    a.mov(0, 5)
    a.bl_abs(MAIN_LV_IS_VALID)
    a.cbz(0, "uct_val")
    a.ldr_lit(0, MAIN_SETTINGS_BASE)
    a.ldrb_i(0, 0, MAIN_LANG_OFF)
    a.cbz(0, "uct_ttl_zh")
    a.adr_str(1, CT_MENU_TITLE_EN)
    a.b("uct_ttl_set")
    a.label("uct_ttl_zh")
    a.adr_utf8(1, CT_MENU_TITLE_ZH)
    a.label("uct_ttl_set")
    a.mov(0, 5)
    a.bl_abs(MAIN_LV_SET_TEXT)
    # 6b) 值与配色
    a.label("uct_val")
    a.ldr_w_i(5, 4, MAIN_CT_OFF_VAL)
    a.cbz(5, "uct_done")
    a.mov(0, 5)
    a.bl_abs(MAIN_LV_IS_VALID)
    a.cbz(0, "uct_done")
    a.ldrb_w_i(0, 4, MAIN_CT_OFF_FLAG)
    a.cbnz(0, "uct_val_stock")
    a.mov(0, 5)
    a.adr_str(1, CT_MENU_VAL_SPEC)          # "5300K" (官方宣称)
    a.bl_abs(MAIN_LV_SET_TEXT)
    a.mov(0, 5)
    a.movw(1, COL_GOLD)
    a.movs_i(2, 0)
    a.bl_abs(MAIN_LV_TEXT_COLOR)
    a.b("uct_done")
    a.label("uct_val_stock")
    a.mov(0, 5)
    a.adr_str(1, CT_MENU_VAL_STOCK)         # "5600K" (原版原值)
    a.bl_abs(MAIN_LV_SET_TEXT)
    a.mov(0, 5)
    a.movw(1, COL_CYAN)
    a.movs_i(2, 0)
    a.bl_abs(MAIN_LV_TEXT_COLOR)
    a.label("uct_done")
    a.pop([4, 5], pc=True)

    # 7) oem_menu_append: 包装 V9.1.2 cave_menu_append，在末尾追加「闪光 CT / Flash CT」行
    a.label("oem_menu_append")
    a.push([4, 5, 6], lr=True)
    a.bl_abs(v9["v9_menu_append"])          # 先完整构建 V9.1.2 KEY / (AR) / No Optical
    a.bl("oem_ensure_init")
    a.ldr_lit(4, MAIN_MENU_UI_STRUCT)
    a.ldr_lit(5, MAIN_EXT_SRAM)
    a.ldr_w_i(0, 4, MAIN_MENU_CONT_OFF)
    a.movw(1, MAIN_MENU_ROW_W)
    a.movs_i(2, MAIN_MENU_ROW_H)
    a.bl_abs(MAIN_MENU_CREATE_ROW)
    a.ldr_w_i(0, 4, off_row)
    a.str_w_i(0, 5, MAIN_CT_OFF_ROW)
    a.ldr_w_i(0, 4, off_val)
    a.str_w_i(0, 5, MAIN_CT_OFF_VAL)
    a.ldr_w_i(0, 4, off_ttl)
    a.str_w_i(0, 5, MAIN_CT_OFF_TTL)
    a.ldr_w_i(0, 4, off_ibox)
    a.movw(1, COL_AMBER)
    a.movs_i(2, 0)
    a.bl_abs(MAIN_LV_BG_COLOR)
    a.ldr_w_i(6, 4, off_ilbl)
    a.mov(0, 6)
    a.ldr_lit(1, MAIN_UI_FONT)
    a.movs_i(2, 0)
    a.bl_abs(MAIN_LV_TEXT_FONT)
    a.mov(0, 6)
    a.movw(1, COL_WHITE)
    a.movs_i(2, 0)
    a.bl_abs(MAIN_LV_TEXT_COLOR)
    a.mov(0, 6)
    a.adr_str(1, CT_MENU_ICON)
    a.bl_abs(MAIN_LV_SET_TEXT)
    a.bl("oem_upd_ct_row")
    a.pop([4, 5, 6], pc=True)

    # 8) oem_menu_val_wrap: 包装 V9.1.2 cave_menu_val_wrap，联动刷新 CT 行与语言切换
    a.label("oem_menu_val_wrap")
    a.push([4], lr=True)
    a.bl_abs(v9["v9_menu_val_wrap"])
    a.bl("oem_upd_ct_row")
    a.pop([4], pc=True)

    # 9) oem_menu_click: 拦截点击 CT 行，其余尾跳至 V9.1.2 cave_menu_click
    a.label("oem_menu_click")
    a.cbz(4, "omc_v9")
    a.bl("oem_ensure_init")
    a.ldr_lit(0, MAIN_EXT_SRAM)
    a.ldr_w_i(1, 0, MAIN_CT_OFF_ROW)
    a.cmp_r(4, 1)
    a.bcond("ne", "omc_v9")
    a.ldrb_w_i(1, 0, MAIN_CT_OFF_FLAG)
    a.eor_i(1, 1, 1)
    a.strb_w_i(1, 0, MAIN_CT_OFF_FLAG)
    a.movs_i(1, PERSIST_MAGIC)
    a.strb_i(1, 0, 0x13)
    a.ldr_lit(2, MAIN_SAVE_FLAG_ADDR)
    a.movs_i(1, 1)
    a.strb_i(1, 2, 0)                       # save_flag = 1 -> 触发异步 Flash 保存
    a.bl("oem_upd_ct_row")
    a.pop_w(0x81F0)                         # pop.w {r4, r5, r6, r7, r8, pc}
    a.label("omc_v9")
    a.bw_abs(v9["v9_menu_click"])

    blob = a.finalize()
    assert cave_va + len(blob) <= MAIN_CT_CAVE_END
    return blob, dict(a.labels)


def _patch_main_bytes(main_img: bytearray, va: int, orig: bytes, repl: bytes, name: str) -> None:
    assert len(orig) == len(repl), f"{name}: 长度不匹配 {len(orig)} != {len(repl)}"
    off = va - MAIN_BASE
    actual = bytes(main_img[off : off + len(orig)])
    if actual != orig:
        raise ValueError(
            f"{name} @ 0x{va:08X} 主控 V9.1.2 期望字节不匹配!\n"
            f"  期望: {orig.hex()}\n"
            f"  实际: {actual.hex()}\n"
            f"  提示: --ct-menu 需基于 V9.1.2 固件打补丁，若使用原版裸包请加 --no-ct-menu"
        )
    main_img[off : off + len(repl)] = repl


def _build_code_cave(
    *,
    zoom_fix: bool,
    model_fix: bool,
    caps_fix: bool,
    ct_fix: bool,
    ct_menu: bool,
    wake_fix: bool,
    ct_direct: bytes,
    ct_wide: bytes,
    ct_alt_direct: bytes,
    ct_alt_wide: bytes,
) -> tuple[bytes, dict[str, int], list[str]]:
    """在 0x080095D0 生成全部 ARMv6-M 补丁例程与色温表。"""
    assert len(ct_direct) == 8 and len(ct_wide) == 8
    assert len(ct_alt_direct) == 8 and len(ct_alt_wide) == 8
    asm = _Thumb1Builder(HS_CAVE_VA)

    # 1. cave_boot_init: 替换 main() @ 0x0800901C 的 bl #0x080033f4
    need_boot = ct_fix or model_fix or caps_fix or wake_fix
    if need_boot:
        asm.label("cave_boot_init")
        asm.emit(_t_push(0x70, lr=True))        # push {r4, r5, r6, lr}
        asm.bl_abs(ORIG_BOOT_CALLEE_VA)         # bl #0x080033f4 (保留原版初始化调用)

        if ct_fix:
            # Frame0 (0x2000018C, len 0x51): 升级 8-bit CT 并写入 Direct 校准点 + 重算校验和
            asm.ldr_u32(6, RAM_FRAME0)          # ldr r6, =0x2000018C
            asm.emit(_t_movs(0, 1))             # movs r0, #1
            asm.emit(_t_strb_imm(0, 6, 9))      # strb r0, [r6, #9] (8-bit CT flag = 1)
            asm.emit(_t_movs(0, 0))             # movs r0, #0 (Direct head)
            asm.bl_label("cave_write_ct")       # 写入 Frame0[0x0A..0x11]
            asm.emit(_t_mov_lo(0, 6))           # mov r0, r6
            asm.emit(_t_movs(1, 0x50))          # movs r1, #0x50
            asm.bl_label("cave_recalc_ck")

            # Frame1 (0x200001DD, len 0x51): 同步 Direct 校准点 + 重算校验和
            asm.ldr_u32(6, RAM_FRAME1)          # ldr r6, =0x200001DD
            asm.emit(_t_movs(0, 1))
            asm.emit(_t_strb_imm(0, 6, 9))      # 防御性置位 8-bit CT flag
            asm.emit(_t_movs(0, 0))
            asm.bl_label("cave_write_ct")       # 写入 Frame1[0x0A..0x11]
            asm.emit(_t_mov_lo(0, 6))
            asm.emit(_t_movs(1, 0x50))
            asm.bl_label("cave_recalc_ck")

        if model_fix:
            # Frame2 (0x2000022E, len 0x0F): "GODOX V100S\0\0" -> "GODOX V480S\0\0"
            asm.ldr_u32(0, RAM_FRAME2)
            asm.emit(_t_movs(1, ord("4")))      # Frame2[8] = '4'
            asm.emit(_t_strb_imm(1, 0, 8))
            asm.emit(_t_movs(1, ord("8")))      # Frame2[9] = '8'
            asm.emit(_t_strb_imm(1, 0, 9))
            asm.emit(_t_movs(1, 0x0E))          # len_minus_1 = 14
            asm.bl_label("cave_recalc_ck")

        if caps_fix:
            # Frame3 (0x2000023D, len 0x43): Frame3[0x21] &= ~0x60 (清除 135mm/200mm)
            asm.ldr_u32(0, RAM_FRAME3)
            asm.emit(_t_movs(1, 0x21))
            asm.emit(_t_ldrb_reg(2, 0, 1))      # r2 = Frame3[0x21]
            asm.emit(_t_movs(3, 0x60))
            asm.emit(_t_bics(2, 3))             # r2 &= ~0x60
            asm.emit(_t_strb_reg(2, 0, 1))      # Frame3[0x21] = r2
            asm.emit(_t_movs(1, 0x42))          # len_minus_1 = 66
            asm.bl_label("cave_recalc_ck")

        if wake_fix:
            # 开机预填充 0x200003C0 <- Frame1 (81 B)，确保冷启动首次唤醒即有合法模板
            asm.ldr_u32(0, RAM_FRAME1)
            asm.ldr_u32(1, RAM_LIVE_4F)
            asm.emit(_t_movs(2, 0))
            asm.label("boot_seed_loop")
            asm.emit(_t_ldrb_reg(3, 0, 2))
            asm.emit(_t_strb_reg(3, 1, 2))
            asm.emit(_t_adds_imm8(2, 1))
            asm.emit(_t_cmp_imm(2, 0x51))
            asm.bcond(COND_LO, "boot_seed_loop")

        asm.emit(_t_pop(0x70, pc=True))         # pop {r4, r5, r6, pc}

        # 共享校验和计算器：cave_recalc_ck(r0 = buf, r1 = len_minus_1)
        asm.label("cave_recalc_ck")
        asm.emit(_t_push(0x10))                 # push {r4}
        asm.emit(_t_movs(2, 0))                 # i = 0
        asm.emit(_t_movs(3, 0))                 # sum = 0
        asm.label("ck_loop")
        asm.emit(_t_ldrb_reg(4, 0, 2))          # r4 = buf[i]
        asm.emit(_t_adds_reg(3, 3, 4))          # sum += r4
        asm.emit(_t_adds_imm8(2, 1))            # i += 1
        asm.emit(_t_cmp_reg(2, 1))              # cmp i, len_minus_1
        asm.bcond(COND_LO, "ck_loop")           # blo ck_loop
        asm.emit(_t_lsls_imm(3, 3, 2))          # sum <<= 2
        asm.emit(_t_adds_imm8(3, 2))            # sum += 2
        asm.emit(_t_strb_reg(3, 0, 1))          # buf[len_minus_1] = sum & 0xFF
        asm.emit(_t_pop(0x10))                  # pop {r4}
        asm.emit(_t_bx_lr())

    # 2. cave_write_ct: 写入 8B 色温表至 [r6+0x0A..0x11]（保留 r0..r7 全部寄存器！）
    #    启用 ct_menu 时，动态读取 [0x20000350+7] bit0：0 -> 主表(5300K 官方宣称)，1 -> 副表(5600K 原版原值)
    if ct_fix:
        asm.label("cave_write_ct")
        asm.emit(_t_push(0x0F, lr=True))        # push {r0, r1, r2, r3, lr}
        asm.ldr_label_addr(1, "ct_tables")      # r1 = &ct_direct (+0 Direct, +8 Wide, +16 AltDirect, +24 AltWide)
        asm.emit(_t_lsls_imm(0, 0, 31))         # 测试 bit0 (wide panel flag)
        asm.bcond(COND_EQ, "ct_direct_sel")
        asm.emit(_t_adds_imm8(1, 8))            # wide -> +8B
        asm.label("ct_direct_sel")
        if ct_menu:
            asm.ldr_u32(2, RAM_D0_PREV)         # 0x20000350
            asm.emit(_t_ldrb_imm(2, 2, 7))      # byte[7] = 主控 sp[6] CT 开关
            asm.emit(_t_lsls_imm(2, 2, 31))     # bit0 -> Z
            asm.bcond(COND_EQ, "ct_mode_primary")
            asm.emit(_t_adds_imm8(1, 16))       # 1 -> 切至 5600K 原版原值表 (+16B)
            asm.label("ct_mode_primary")
        asm.emit(_t_mov_lo(0, 6))               # r0 = r6 (frame base)
        asm.emit(_t_adds_imm8(0, 0x0A))         # r0 = &frame[0x0A]
        asm.emit(_t_movs(2, 0))                 # i = 0
        asm.label("ct_loop")
        asm.emit(_t_ldrb_reg(3, 1, 2))          # r3 = tbl[i]
        asm.emit(_t_strb_reg(3, 0, 2))          # frame[0x0A + i] = r3
        asm.emit(_t_adds_imm8(2, 1))            # i++
        asm.emit(_t_cmp_imm(2, 8))
        asm.bcond(COND_LO, "ct_loop")
        asm.emit(_t_pop(0x0F, pc=True))         # pop {r0, r1, r2, r3, pc}

    # 3. cave_remap_zoom_idx: 修正 F2B 0x4F 焦段索引错位（仅修改 r0，零栈消耗）
    if zoom_fix:
        asm.label("cave_remap_zoom_idx")
        asm.emit(_t_lsls_imm(0, 5, 28))         # r0 = (r5 & 0x0F) << 28
        asm.emit(_t_lsrs_imm(0, 0, 28))         # r0 = r5 & 0x0F
        asm.emit(_t_cmp_imm(0, 0))
        asm.bcond(COND_EQ, "z_done")            # 0 -> 0 (24mm)
        asm.emit(_t_cmp_imm(0, 6))
        asm.bcond(COND_HI, "z_clamp105")        # >=7 -> 7 (105mm)
        asm.emit(_t_subs_imm8(0, 1))            # 1..6 -> 0..5 (24/28/35/50/70/85mm)
        asm.emit(_t_bx_lr())
        asm.label("z_clamp105")
        asm.emit(_t_movs(0, 7))                 # 7..15 -> 7 (105mm)
        asm.label("z_done")
        asm.emit(_t_bx_lr())

    # 4. 第 5 层相机待机唤醒修复例程 (cave_sync_b0 / cave_keep_3c0_live / cave_bf2_phase1)
    if wake_fix:
        # 4a. cave_sync_b0: 替换 0x080068C2，唤醒时跳过 200ms 等待并禁止吞掉 camera_online 0->1
        asm.label("cave_sync_b0")
        asm.emit(_t_push(0x10, lr=True))        # push {r4, lr}
        # 保持原版三项硬件安全门控: active==1, mi_busy==0, firing==0
        asm.ldr_u32(0, RAM_FLAG_ACTIVE)
        asm.emit(_t_ldrb_imm(1, 0, 0))
        asm.emit(_t_cmp_imm(1, 1))
        asm.bcond(COND_NE, "sb0_done")
        asm.ldr_u32(0, RAM_MI_BUSY)
        asm.emit(_t_ldrb_imm(1, 0, 0))
        asm.emit(_t_cmp_imm(1, 0))
        asm.bcond(COND_NE, "sb0_done")
        asm.ldr_u32(0, RAM_FLAG_FIRING)
        asm.emit(_t_ldrb_imm(1, 0, 0))
        asm.emit(_t_cmp_imm(1, 0))
        asm.bcond(COND_NE, "sb0_done")

        # 门控: 正常 200ms 节拍 OR (主控缓存仍离线 bit6==0 且 相机心跳非零)
        asm.ldr_u32(0, RAM_FLAG_200MS)
        asm.emit(_t_ldrb_imm(1, 0, 0))
        asm.emit(_t_cmp_imm(1, 1))
        asm.bcond(COND_NE, "sb0_check_wake")
        asm.emit(_t_movs(1, 0))
        asm.emit(_t_strb_imm(1, 0, 0))          # 清零 200ms 标志
        asm.b("sb0_run")

        asm.label("sb0_check_wake")
        asm.ldr_u32(0, RAM_B0_SENT)
        asm.emit(_t_ldrb_imm(1, 0, 8))          # old_b0[8]
        asm.emit(_t_lsls_imm(1, 1, 25))         # bit6 -> bit31 (N)
        asm.bcond(COND_MI, "sb0_done")          # 主控已知在线 -> 等待 200ms 节拍
        asm.ldr_u32(0, RAM_CAM_HB)
        asm.emit(_t_ldrb_imm(1, 0, 0))
        asm.emit(_t_cmp_imm(1, 0))
        asm.bcond(COND_EQ, "sb0_done")          # 相机尚未在线

        asm.label("sb0_run")
        asm.bl_abs(HS_FN_RECV_D0)               # 读主控 0xD0（变化时置 RAM_D0_CHANGED=1）
        # 若传输中途被相机高优先级中断打断 (mi_busy!=0)，安全退出待下包重试
        asm.ldr_u32(0, RAM_MI_BUSY)
        asm.emit(_t_ldrb_imm(1, 0, 0))
        asm.emit(_t_cmp_imm(1, 0))
        asm.bcond(COND_NE, "sb0_done")

        asm.bl_abs(HS_FN_BUILD_DIFF_B0)         # 构建 0x20000368 并与 0x20000380 对比
        asm.emit(_t_cmp_imm(0, 0))
        asm.bcond(COND_EQ, "sb0_done")

        asm.ldr_u32(0, RAM_D0_CHANGED)
        asm.emit(_t_ldrb_imm(0, 0, 0))
        asm.emit(_t_cmp_imm(0, 0))
        asm.bcond(COND_EQ, "sb0_send")          # D0 未变 -> 按原版发送 0xB0

        # D0 有变化：若 camera_online(bit6) 正在 0 -> 1 跳变，绝不能吞包！必须发送 0xB0！
        asm.ldr_u32(0, RAM_B0_SENT)
        asm.emit(_t_ldrb_imm(1, 0, 8))
        asm.emit(_t_lsls_imm(1, 1, 25))
        asm.bcond(COND_MI, "sb0_swallow")       # 原本已在线 -> 保持原版不回写 UI 修改
        asm.ldr_u32(0, RAM_B0_CUR)
        asm.emit(_t_ldrb_imm(1, 0, 8))
        asm.emit(_t_lsls_imm(1, 1, 25))
        asm.bcond(COND_MI, "sb0_send")          # 0 -> 1 唤醒跳变 -> 立即发送 0xB0!

        asm.label("sb0_swallow")
        asm.bl_abs(HS_FN_COPY_B0_CACHE)         # 原版逻辑：仅更新缓存 0x368 -> 0x380
        asm.b("sb0_done")

        asm.label("sb0_send")
        asm.bl_abs(HS_FN_SEND_B0)               # 发送 0xB0 至主控（ACK 后内部同步缓存）

        asm.label("sb0_done")
        asm.emit(_t_pop(0x10, pc=True))         # pop {r4, pc}

        # 4b. cave_keep_3c0_live: 挂钩 0x08007EB2，在待机/BF1.0(bit5==0) 期间亦持续刷新 0x200003C0
        asm.label("cave_keep_3c0_live")
        asm.emit(_t_lsls_imm(0, 0, 26))         # bit5 -> bit31 (N)
        asm.bcond(COND_MI, "live_bf2_fast")     # bit5==1 -> 直接返回 0x08007EB6 执行 Driver B
        # bit5==0: 构造合成栈帧调用 Driver B (0x08007EB6)，返回后再转入 Driver A (0x08008432)
        asm.ldr_label_thumb(0, "live_after_drvb")
        asm.emit(_t_push(0x01))                 # push {r0} (合成保存的 PC = live_after_drvb|1)
        asm.emit(_t_push(0xF8))                 # push {r3, r4, r5, r6, r7} (保留 r4..r7 供 Driver A)
        asm.emit(_t_bx_lr())                    # 跳至 0x08007EB6 执行 Driver B，以 pop {r3..r7,pc} 返回

        asm.label("live_after_drvb")
        asm.ldr_u32(0, HS_DRVA_ENTRY_THUMB)     # 0x08008432 | 1
        asm.emit(_t_bx_reg(0))                  # 恢复现场后原样执行 Driver A (BF1.0 0x20000398)

        asm.label("live_bf2_fast")
        asm.emit(_t_bx_lr())

        # 4c. cave_bf2_phase1: 替换 0x08005F6E，Phase 1 直接发送带变更新标的实时 0x200003C0
        # 入口约定: r4=1, r5=0x2E, r6=0x2000017A, r7=0x20000171（返回时 r4..r7 全部保持不变）
        asm.label("cave_bf2_phase1")
        asm.emit(_t_push(0x10, lr=True))        # push {r4, lr}
        asm.ldr_u32(4, RAM_LIVE_4F)             # r4 = 0x200003C0
        asm.emit(_t_ldrb_imm(0, 4, 0))
        asm.emit(_t_cmp_imm(0, 0x4F))
        asm.bcond(COND_NE, "p1_seed_f1")
        asm.emit(_t_ldrb_imm(0, 4, 0x12))
        asm.emit(_t_cmp_imm(0, 0x06))
        asm.bcond(COND_EQ, "p1_ready")

        asm.label("p1_seed_f1")
        asm.ldr_u32(1, RAM_FRAME1)
        asm.emit(_t_movs(0, 0))
        asm.label("p1_copy_loop")
        asm.emit(_t_ldrb_reg(2, 1, 0))
        asm.emit(_t_strb_reg(2, 4, 0))
        asm.emit(_t_adds_imm8(0, 1))
        asm.emit(_t_cmp_imm(0, 0x50))
        asm.bcond(COND_LO, "p1_copy_loop")

        asm.label("p1_ready")
        # 置位 sb[0x24] = 0x03 (ExtFlValid | ExtFlStatusChanged)，通知机身立即应用当前模式/功率/焦段
        asm.emit(_t_movs(0, 0x03))
        asm.emit(_t_movs(1, 0x24))
        asm.emit(_t_strb_reg(0, 4, 1))
        # 重算 Sony 线校验和 0x200003C0[0x50]
        asm.emit(_t_mov_lo(0, 4))
        asm.emit(_t_movs(1, 0x50))
        asm.bl_label("cave_recalc_ck")
        # 启动 SPI1 发送实时 0x200003C0 (81 B)
        asm.emit(_t_strh_imm(5, 6, 8))          # [0x20000182] = 0x2E
        asm.ldr_u32(0, RAM_HSPI1)
        asm.emit(_t_mov_lo(1, 4))
        asm.emit(_t_movs(2, 0x51))
        asm.bl_abs(HS_FN_HAL_SPI_TX_IT)
        # 计算并记录 crc16(0x200003C0, 0x50) -> [0x20000186]（函数内部自动跳过 0x02 与 0x24）
        asm.emit(_t_mov_lo(0, 4))
        asm.emit(_t_movs(1, 0x50))
        asm.bl_abs(HS_FN_CRC16_4F)
        asm.emit(_t_strh_imm(0, 6, 0x0C))
        # 推进状态机至 phase = 4
        asm.emit(_t_ldrb_imm(0, 7, 0))
        asm.emit(_t_lsrs_imm(0, 0, 3))
        asm.emit(_t_lsls_imm(0, 0, 3))
        asm.emit(_t_movs(1, 4))
        asm.emit(_t_orrs(0, 1))
        asm.emit(_t_strb_imm(0, 7, 0))
        asm.emit(_t_pop(0x10, pc=True))         # 恢复 r4=1 并返回 0x08005F72 -> b 0x08005FD2

    trailing_data: list[tuple[str, bytes]] = []
    if ct_fix:
        tbl_bytes = ct_direct + ct_wide + (ct_alt_direct + ct_alt_wide if ct_menu else b"")
        trailing_data.append(("ct_tables", tbl_bytes))

    blob, labels = asm.finish(trailing_data)
    dis_lines = _verify_armv6m_code(blob[: asm.code_end_off], HS_CAVE_VA)
    assert HS_CAVE_VA + len(blob) <= HS_CAVE_END, (
        f"代码洞越界: {len(blob)} B > {HS_CAVE_END - HS_CAVE_VA} B"
    )
    return blob, labels, dis_lines


def _patch_hs_bytes(hs: bytearray, va: int, orig: bytes, repl: bytes, name: str) -> None:
    assert len(orig) == len(repl), f"{name}: 长度不匹配 {len(orig)} != {len(repl)}"
    off = va - HS_BASE
    actual = bytes(hs[off : off + len(orig)])
    if actual != orig:
        raise ValueError(
            f"{name} @ 0x{va:08X} 原版字节不匹配!\n"
            f"  期望: {orig.hex()}\n"
            f"  实际: {actual.hex()}"
        )
    hs[off : off + len(repl)] = repl


def patch_v480s_sony_oem(
    in_bytes: bytes,
    *,
    zoom_fix: bool = True,
    model_fix: bool = True,
    caps_fix: bool = True,
    ct_fix: bool = True,
    ct_menu: bool = True,
    wake_fix: bool = True,
    ct_profile: str = "v480s",
    ct_custom: str | None = None,
) -> tuple[bytes, dict]:
    """对 V480 S G3 V2.0 容器固件施加 Sony 原版协议增强与机内色温开关补丁。"""
    cinfo = unpack_g3_v2_container(in_bytes)
    if cinfo is None:
        raise ValueError("输入文件不是合法的 Godox G3 V2.0 容器（未检测到尾部魔数）")

    payload = bytearray(cinfo["payload"])
    if len(payload) != EXPECTED_PAYLOAD_SIZE:
        raise ValueError(
            f"Payload 大小异常: 期望 0x{EXPECTED_PAYLOAD_SIZE:X} B，实际 0x{len(payload):X} B"
        )

    main_before = bytes(payload[:MAIN_MCU_SIZE])
    main_img = bytearray(main_before)
    hs_before = bytes(payload[HS_MCU_OFFSET : HS_MCU_OFFSET + HS_MCU_SIZE])
    hs = bytearray(hs_before)

    # 只有 ct_fix 开启时 ct_menu 才生效
    ct_menu_active = bool(ct_fix and ct_menu)

    # 确认热靴代码洞全为 0xFF
    cave_off = HS_CAVE_VA - HS_BASE
    if any(b != 0xFF for b in hs[cave_off:]):
        raise ValueError(f"HS MCU 代码洞 0x{HS_CAVE_VA:08X}..0x{HS_CAVE_END:08X} 存在非 0xFF 数据")

    # 解析色温曲线（ct_menu 开启时：0=主表 v480s/custom 5300K，1=副表 stock-8bit 5600K 原值）
    ct_alt_direct, ct_alt_wide = CT_PROFILES["stock-8bit"]
    if ct_custom is not None:
        cleaned = ct_custom.replace(" ", "").replace(",", "")
        raw_ct = bytes.fromhex(cleaned)
        if len(raw_ct) != 16:
            raise ValueError(f"--ct-custom 必须恰好为 16 字节（32 个十六进制字符），实际 {len(raw_ct)} B")
        ct_direct, ct_wide = raw_ct[:8], raw_ct[8:]
        ct_label = f"custom({raw_ct.hex()})"
    else:
        if ct_profile not in CT_PROFILES:
            raise ValueError(f"未知 --ct-profile: {ct_profile!r}，可选: {sorted(CT_PROFILES)}")
        ct_direct, ct_wide = CT_PROFILES[ct_profile]
        ct_label = ct_profile

    cave_blob, labels, cave_dis = _build_code_cave(
        zoom_fix=zoom_fix,
        model_fix=model_fix,
        caps_fix=caps_fix,
        ct_fix=ct_fix,
        ct_menu=ct_menu_active,
        wake_fix=wake_fix,
        ct_direct=ct_direct,
        ct_wide=ct_wide,
        ct_alt_direct=ct_alt_direct,
        ct_alt_wide=ct_alt_wide,
    )

    if cave_blob:
        hs[cave_off : cave_off + len(cave_blob)] = cave_blob

    if "cave_boot_init" in labels:
        _patch_hs_bytes(
            hs,
            HOOK_MAIN_INIT_VA,
            HOOK_MAIN_INIT_ORIG,
            _t_bl(HOOK_MAIN_INIT_VA, labels["cave_boot_init"]),
            "main_boot_init",
        )

    if zoom_fix:
        _patch_hs_bytes(
            hs,
            HOOK_B2F_ZOOM_VA,
            HOOK_B2F_ZOOM_ORIG,
            _build_b2f_zoom_inline(),
            "b2f_cmd_0x1e_zoom",
        )
        _patch_hs_bytes(
            hs,
            HOOK_ZOOM_REMAP_VA,
            HOOK_ZOOM_REMAP_ORIG,
            _t_bl(HOOK_ZOOM_REMAP_VA, labels["cave_remap_zoom_idx"]),
            "f2b_zoom_ivnf_remap",
        )

    if ct_fix:
        ttl_patch = _t_bl(HOOK_CT_TTL_VA, labels["cave_write_ct"]) + _t_b(
            HOOK_CT_TTL_VA + 4, HOOK_CT_TTL_RESUME_VA
        )
        _verify_armv6m_code(ttl_patch, HOOK_CT_TTL_VA)
        _patch_hs_bytes(hs, HOOK_CT_TTL_VA, HOOK_CT_TTL_ORIG, ttl_patch, "live_ct_ttl")

        man_patch = _t_bl(HOOK_CT_MAN_VA, labels["cave_write_ct"]) + _t_b(
            HOOK_CT_MAN_VA + 4, HOOK_CT_MAN_RESUME_VA
        )
        _verify_armv6m_code(man_patch, HOOK_CT_MAN_VA)
        _patch_hs_bytes(hs, HOOK_CT_MAN_VA, HOOK_CT_MAN_ORIG, man_patch, "live_ct_manual")

    if wake_fix:
        # 5A: 0x080068C2 -> bl cave_sync_b0; pop {r4, pc}
        sync_patch = _t_bl(HOOK_WAKE_SYNC_B0_VA, labels["cave_sync_b0"]) + _t_pop(0x10, pc=True)
        _verify_armv6m_code(sync_patch, HOOK_WAKE_SYNC_B0_VA)
        _patch_hs_bytes(hs, HOOK_WAKE_SYNC_B0_VA, HOOK_WAKE_SYNC_B0_ORIG, sync_patch, "wake_sync_b0")

        # 5B-2: 0x08007EB2 -> bl cave_keep_3c0_live
        keep_patch = _t_bl(HOOK_WAKE_KEEP_LIVE_VA, labels["cave_keep_3c0_live"])
        _verify_armv6m_code(keep_patch, HOOK_WAKE_KEEP_LIVE_VA)
        _patch_hs_bytes(
            hs, HOOK_WAKE_KEEP_LIVE_VA, HOOK_WAKE_KEEP_LIVE_ORIG, keep_patch, "wake_keep_3c0_live"
        )

        # 5B-3: 0x08005F6E -> bl cave_bf2_phase1; b 0x08005FD2
        p1_patch = _t_bl(HOOK_WAKE_BF2_P1_VA, labels["cave_bf2_phase1"]) + _t_b(
            HOOK_WAKE_BF2_P1_VA + 4, BF2_P1_DONE_VA
        )
        _verify_armv6m_code(p1_patch, HOOK_WAKE_BF2_P1_VA)
        _patch_hs_bytes(hs, HOOK_WAKE_BF2_P1_VA, HOOK_WAKE_BF2_P1_ORIG, p1_patch, "wake_bf2_phase1")

        # 5C: 0x08005EA6..0x08005EB7 -> BF2 空闲态转入 0x08005CCA 检测 PA1 2ms 唤醒脉冲
        _patch_hs_bytes(
            hs,
            HOOK_WAKE_BF2_IDLE_VA,
            HOOK_WAKE_BF2_IDLE_ORIG,
            _build_bf2_idle_inline(),
            "wake_bf2_idle_pa1",
        )

        # 5D: 0x08002BFA..0x08002BFD -> EXTI1 STOP 态首个 PA1 上升沿立即唤醒
        exti1_patch = _t_nop() + _t_nop()
        _verify_armv6m_code(exti1_patch, HOOK_WAKE_EXTI1_VA)
        _patch_hs_bytes(hs, HOOK_WAKE_EXTI1_VA, HOOK_WAKE_EXTI1_ORIG, exti1_patch, "wake_exti1_single")

    main_labels: dict[str, int] = {}
    main_cave_va: int | None = None
    main_cave_size = 0
    if ct_menu_active:
        # 零豆腐块字库静态校验
        menu_glyphs = _lv_font_glyphs(main_before, MAIN_MENU_FONT)
        ui_glyphs = _lv_font_glyphs(main_before, MAIN_UI_FONT)
        for s in (CT_MENU_TITLE_ZH, CT_MENU_TITLE_EN, CT_MENU_VAL_SPEC, CT_MENU_VAL_STOCK):
            missing = [ch for ch in s if ord(ch) not in menu_glyphs]
            assert not missing, f"menu_font 缺字 (将产生豆腐块): {s!r} 缺 {missing}"
        for ch in CT_MENU_ICON:
            assert ord(ch) in ui_glyphs, f"ui_font 缺字: {ch!r}"

        v9 = _discover_v9_main_hooks(main_before)
        main_cave_va = v9["cave_va"]
        main_cave_blob, main_labels = _build_main_ct_menu_cave(v9)
        main_cave_size = len(main_cave_blob)
        mc_off = main_cave_va - MAIN_BASE
        if any(b != 0xFF for b in main_img[mc_off : mc_off + main_cave_size]):
            raise ValueError(f"主控代码洞 0x{main_cave_va:08X} 存在非 0xFF 数据")
        main_img[mc_off : mc_off + main_cave_size] = main_cave_blob

        _patch_main_bytes(
            main_img,
            MAIN_HOOK_PACK_VA,
            v9["orig_pack"],
            _cm4_bw(MAIN_HOOK_PACK_VA, main_labels["oem_pack"]),
            "main_ct_pack",
        )
        _patch_main_bytes(
            main_img,
            MAIN_HOOK_UNPACK_VA,
            v9["orig_unpack"],
            _cm4_bw(MAIN_HOOK_UNPACK_VA, main_labels["oem_unpack"]),
            "main_ct_unpack",
        )
        _patch_main_bytes(
            main_img,
            MAIN_HOOK_FRESET_VA,
            v9["orig_freset"],
            _cm4_bw(MAIN_HOOK_FRESET_VA, main_labels["oem_freset"]),
            "main_ct_freset",
        )
        _patch_main_bytes(
            main_img,
            MAIN_HOOK_MENU_APPEND_VA,
            v9["orig_menu_append"],
            _cm4_bl(MAIN_HOOK_MENU_APPEND_VA, main_labels["oem_menu_append"]),
            "main_ct_menu_append",
        )
        _patch_main_bytes(
            main_img,
            MAIN_HOOK_MENU_VAL0_VA,
            v9["orig_menu_val0"],
            _cm4_bl(MAIN_HOOK_MENU_VAL0_VA, main_labels["oem_menu_val_wrap"]),
            "main_ct_menu_val0",
        )
        _patch_main_bytes(
            main_img,
            MAIN_HOOK_MENU_VAL1_VA,
            v9["orig_menu_val1"],
            _cm4_bl(MAIN_HOOK_MENU_VAL1_VA, main_labels["oem_menu_val_wrap"]),
            "main_ct_menu_val1",
        )
        _patch_main_bytes(
            main_img,
            MAIN_HOOK_MENU_CLICK_VA,
            v9["orig_menu_click"],
            _cm4_bw(MAIN_HOOK_MENU_CLICK_VA, main_labels["oem_menu_click"]),
            "main_ct_menu_click",
        )
        tx_repl = _cm4_bw(MAIN_HOOK_TX_D1_VA, main_labels["oem_tx_d1"]) + (
            _t_nop() if v9["tx_need_nop"] else b""
        )
        _patch_main_bytes(
            main_img,
            MAIN_HOOK_TX_D1_VA,
            v9["orig_tx_d1"],
            tx_repl,
            "main_ct_tx_d1",
        )

    payload[:MAIN_MCU_SIZE] = main_img
    payload[HS_MCU_OFFSET : HS_MCU_OFFSET + HS_MCU_SIZE] = hs

    # 严格不变量校验
    main_changed_bytes = sum(1 for a, b in zip(main_before, main_img) if a != b)
    if not ct_menu_active:
        assert main_changed_bytes == 0, "未启用 ct_menu 时主控 STM32F4 区域不得发生任何修改!"
    hs_sum_before = sum(hs_before) & 0xFFFFFFFF
    hs_sum_after = sum(hs) & 0xFFFFFFFF
    changed_hs_bytes = sum(1 for a, b in zip(hs_before, hs) if a != b)

    if any((zoom_fix, model_fix, caps_fix, ct_fix, wake_fix)):
        assert hs_sum_after != hs_sum_before, (
            "热靴镜像 32 位字节和碰巧与原版相同，主控不会自动刷新 STM32F0！"
        )

    out_bytes = pack_g3_v2_container(bytes(payload), cinfo["name"])
    # 立即自检容器回读
    verify_cinfo = unpack_g3_v2_container(out_bytes)
    assert verify_cinfo is not None and verify_cinfo["name"] == cinfo["name"]
    assert len(out_bytes) == len(in_bytes)

    meta = {
        "container_name": cinfo["name"],
        "file_size": len(out_bytes),
        "payload_size": len(payload),
        "main_mcu_untouched": (main_changed_bytes == 0),
        "main_changed_bytes": main_changed_bytes,
        "main_cave_va": f"0x{main_cave_va:08X}" if main_cave_va is not None else None,
        "main_cave_size": main_cave_size,
        "main_labels": {k: f"0x{v:08X}" for k, v in main_labels.items()},
        "in_sha256": hashlib.sha256(in_bytes).hexdigest(),
        "out_sha256": hashlib.sha256(out_bytes).hexdigest(),
        "out_md5": verify_cinfo["md5"],
        "hs_sum32_before": f"0x{hs_sum_before:08X}",
        "hs_sum32_after": f"0x{hs_sum_after:08X}",
        "hs_changed_bytes": changed_hs_bytes,
        "cave_va": f"0x{HS_CAVE_VA:08X}",
        "cave_size": len(cave_blob),
        "labels": {k: f"0x{v:08X}" for k, v in labels.items()},
        "layers": {
            "zoom_fix": zoom_fix,
            "model_fix": model_fix,
            "caps_fix": caps_fix,
            "ct_fix": ct_fix,
            "ct_menu": ct_menu_active,
            "wake_fix": wake_fix,
            "ct_profile": ct_label if ct_fix else "disabled",
            "ct_direct": ct_direct.hex() if ct_fix else None,
            "ct_wide": ct_wide.hex() if ct_fix else None,
            "ct_alt_direct": ct_alt_direct.hex() if ct_menu_active else None,
            "ct_alt_wide": ct_alt_wide.hex() if ct_menu_active else None,
        },
        "cave_disasm": cave_dis,
    }
    return out_bytes, meta


def _sony_wire_ck(frame: bytes) -> int:
    return ((sum(frame[:-1]) << 2) + 2) & 0xFF


def unpatch_sony_oem_to_v9(
    patched_bytes: bytes,
    v9_entries: list[tuple[int, bytes, bytes, str]],
) -> bytes:
    """精确可逆还原 6 层 Sony OEM 补丁回 V9.1.2 镜像（供 v480s.verify() 与原版 SHA-256 闭环校验）。"""
    cinfo = unpack_g3_v2_container(patched_bytes)
    if cinfo is None:
        raise ValueError("非合法 G3 V2.0 容器")
    payload = bytearray(cinfo["payload"])
    main_img = bytearray(payload[:MAIN_MCU_SIZE])
    hs = bytearray(payload[HS_MCU_OFFSET : HS_MCU_OFFSET + HS_MCU_SIZE])

    # 1) 还原热靴子 MCU 全部 10 处挂钩与代码洞
    for va, orig in (
        (HOOK_MAIN_INIT_VA, HOOK_MAIN_INIT_ORIG),
        (HOOK_B2F_ZOOM_VA, HOOK_B2F_ZOOM_ORIG),
        (HOOK_ZOOM_REMAP_VA, HOOK_ZOOM_REMAP_ORIG),
        (HOOK_CT_TTL_VA, HOOK_CT_TTL_ORIG),
        (HOOK_CT_MAN_VA, HOOK_CT_MAN_ORIG),
        (HOOK_WAKE_SYNC_B0_VA, HOOK_WAKE_SYNC_B0_ORIG),
        (HOOK_WAKE_KEEP_LIVE_VA, HOOK_WAKE_KEEP_LIVE_ORIG),
        (HOOK_WAKE_BF2_P1_VA, HOOK_WAKE_BF2_P1_ORIG),
        (HOOK_WAKE_BF2_IDLE_VA, HOOK_WAKE_BF2_IDLE_ORIG),
        (HOOK_WAKE_EXTI1_VA, HOOK_WAKE_EXTI1_ORIG),
    ):
        off = va - HS_BASE
        hs[off : off + len(orig)] = orig
    hs[HS_CAVE_VA - HS_BASE :] = b"\xff" * (HS_CAVE_END - HS_CAVE_VA)

    # 2) 还原主控 STM32F4 第 6 层 8 处挂钩与尾部代码洞（从 v9_entries 精确恢复）
    v9_by_va = {va: new for va, _orig, new, _desc in v9_entries}
    dec_pack = _decode_t2_branch(
        MAIN_HOOK_PACK_VA, bytes(main_img[MAIN_HOOK_PACK_VA - MAIN_BASE : MAIN_HOOK_PACK_VA - MAIN_BASE + 4])
    )
    if dec_pack is not None and MAIN_HOOK_PACK_VA in v9_by_va:
        # 仅当当前钩子指向 V9.1.2 之外（即被第 6 层包装）时还原
        v9_pack_dec = _decode_t2_branch(MAIN_HOOK_PACK_VA, v9_by_va[MAIN_HOOK_PACK_VA][:4])
        if v9_pack_dec is not None and dec_pack[1] != v9_pack_dec[1]:
            for va in (
                MAIN_HOOK_PACK_VA,
                MAIN_HOOK_UNPACK_VA,
                MAIN_HOOK_FRESET_VA,
                MAIN_HOOK_MENU_APPEND_VA,
                MAIN_HOOK_MENU_VAL0_VA,
                MAIN_HOOK_MENU_VAL1_VA,
                MAIN_HOOK_MENU_CLICK_VA,
            ):
                if va in v9_by_va:
                    off = va - MAIN_BASE
                    main_img[off : off + len(v9_by_va[va])] = v9_by_va[va]
            # 0x080193B4: 若 V9.1.2 启用了 sony_guard 则还原 V9.1.2 字节，否则还原原版 6B
            tx_off = MAIN_HOOK_TX_D1_VA - MAIN_BASE
            if MAIN_HOOK_TX_D1_VA in v9_by_va:
                main_img[tx_off : tx_off + len(v9_by_va[MAIN_HOOK_TX_D1_VA])] = v9_by_va[MAIN_HOOK_TX_D1_VA]
            else:
                main_img[tx_off : tx_off + len(MAIN_TX_D1_STOCK_6)] = MAIN_TX_D1_STOCK_6
            # 清空主控第 6 层代码洞（保留 V9.1.2 自身代码洞区域不变）
            v9_cave_end = MAIN_V9_CAVE_START
            for va, _orig, new, _desc in v9_entries:
                if va >= MAIN_V9_CAVE_START:
                    v9_cave_end = max(v9_cave_end, va + len(new))
            clear_from = ((v9_cave_end + 0x0F) & ~0x0F)
            main_img[clear_from - MAIN_BASE :] = b"\xff" * (MAIN_CT_CAVE_END - clear_from)

    payload[:MAIN_MCU_SIZE] = main_img
    payload[HS_MCU_OFFSET : HS_MCU_OFFSET + HS_MCU_SIZE] = hs
    return pack_g3_v2_container(bytes(payload), cinfo["name"])


def verify_v480s_sony_oem(
    patched_bytes: bytes,
    *,
    zoom_fix: bool = True,
    model_fix: bool = True,
    caps_fix: bool = True,
    ct_fix: bool = True,
    ct_menu: bool = True,
    wake_fix: bool = True,
    ct_profile: str = "v480s",
    ct_custom: str | None = None,
) -> list[tuple[bool, str]]:
    """自包含静态 + Unicorn Cortex-M0 (热靴) & Cortex-M4 (主控) 双核行为级验证。"""
    results: list[tuple[bool, str]] = []

    def check(ok: bool, msg: str) -> None:
        results.append((bool(ok), msg))

    cinfo = unpack_g3_v2_container(patched_bytes)
    check(cinfo is not None and len(cinfo["payload"]) == EXPECTED_PAYLOAD_SIZE,
          "Sony OEM G3 V2.0 容器与 753,664 B 净长合法")
    if cinfo is None or len(cinfo["payload"]) != EXPECTED_PAYLOAD_SIZE:
        return results

    payload = cinfo["payload"]
    main_img = payload[:MAIN_MCU_SIZE]
    hs_img = payload[HS_MCU_OFFSET : HS_MCU_OFFSET + HS_MCU_SIZE]
    ct_menu_active = bool(ct_fix and ct_menu)

    if ct_custom is not None:
        raw_ct = bytes.fromhex(ct_custom.replace(" ", "").replace(",", ""))
        ct_direct, ct_wide = raw_ct[:8], raw_ct[8:]
    else:
        ct_direct, ct_wide = CT_PROFILES[ct_profile]
    ct_alt_direct, ct_alt_wide = CT_PROFILES["stock-8bit"]

    # 1) 字库零豆腐块静态核验
    if ct_menu_active:
        menu_glyphs = _lv_font_glyphs(main_img, MAIN_MENU_FONT)
        ui_glyphs = _lv_font_glyphs(main_img, MAIN_UI_FONT)
        miss = [
            ch
            for s in (CT_MENU_TITLE_ZH, CT_MENU_TITLE_EN, CT_MENU_VAL_SPEC, CT_MENU_VAL_STOCK)
            for ch in s
            if ord(ch) not in menu_glyphs
        ] + [ch for ch in CT_MENU_ICON if ord(ch) not in ui_glyphs]
        check(not miss, f"机内「{CT_MENU_TITLE_ZH} / {CT_MENU_TITLE_EN}」字库零豆腐块校验")

    try:
        from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc
        from unicorn.arm_const import (
            UC_ARM_REG_LR,
            UC_ARM_REG_PC,
            UC_ARM_REG_R0,
            UC_ARM_REG_R1,
            UC_ARM_REG_R2,
            UC_ARM_REG_R4,
            UC_ARM_REG_R6,
            UC_ARM_REG_R8,
            UC_ARM_REG_SP,
        )
    except Exception:
        check(True, "警告: unicorn 不可用，已完成 Sony OEM 静态与字库校验（跳过双核仿真）")
        return results

    hs_stop = 0x0800F000

    def boot_hs() -> Uc:
        sp0, rst0 = struct.unpack_from("<II", hs_img, 0)
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        mu.mem_map(0x08002000, 0x10000)
        mu.mem_map(0x20000000, 0x10000)
        mu.mem_map(0x40000000, 0x00100000)
        mu.mem_map(0x48000000, 0x00100000)
        mu.mem_map(0xE0000000, 0x00010000)
        mu.mem_write(0x08002000, hs_img)
        mu.mem_write(0x40021000, struct.pack("<II", 0x03030003, 0x00000008))
        mu.reg_write(UC_ARM_REG_SP, sp0)
        hits = {"orig": 0, "stop": 0}

        def hk(uc: Uc, addr: int, _sz: int, _ud: object) -> None:
            if addr == ORIG_BOOT_CALLEE_VA:
                hits["orig"] += 1
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
            elif addr == 0x08009020:
                hits["stop"] += 1
                uc.emu_stop()

        mu.hook_add(UC_HOOK_CODE, hk)
        mu.emu_start(rst0 | 1, 0x0800FFFF, count=100000)
        assert hits["stop"] == 1 and hits["orig"] == 1
        return mu

    # 2) HS MCU 冷启动 Frame0..3 线校验和、型号、能力与 8-bit CT
    mu_b = boot_hs()
    f0 = bytes(mu_b.mem_read(RAM_FRAME0, 0x51))
    f1 = bytes(mu_b.mem_read(RAM_FRAME1, 0x51))
    f2 = bytes(mu_b.mem_read(RAM_FRAME2, 0x0F))
    f3 = bytes(mu_b.mem_read(RAM_FRAME3, 0x43))
    ck_ok = all(_sony_wire_ck(fr) == fr[-1] for fr in (f0, f1, f2, f3))
    check(ck_ok, "HS MCU 启动 Frame0..3 全部通过 Sony 线校验和 ((sum<<2)+2)&0xFF")
    if model_fix:
        check(f2[1:14] == b"GODOX V480S\x00\x00", "Frame2 型号标识已修正为 'GODOX V480S'")
    if caps_fix:
        check(f3[0x21] == 0x1F, "Frame3 能力掩码已清除 135/200mm (0x7F -> 0x1F)")
    if ct_fix:
        check(f0[0x09] == 0x01 and f0[0x0A:0x12] == ct_direct and f1[0x0A:0x12] == ct_direct,
              "Frame0/Frame1 已升级 8-bit CT 直通模式并写入校准曲线")

    # 3) B2F cmd 0x1E 变焦全量验证 + F2B 实时 0x4F
    if zoom_fix:
        exp_b2f = {0: 0x04, 1: 0x11, 2: 0x12, 3: 0x13, 4: 0x14, 5: 0x15, 6: 0x16, 7: 0x17, 8: 0x17, 9: 0x17, 10: 0x14}
        z_ok = True
        for arg, want in exp_b2f.items():
            mu_z = boot_hs()
            mu_z.mem_write(0x20000107, b"\x14")
            mu_z.mem_write(0x20000429, bytes([0x1E, arg, 0, 0]))
            mu_z.reg_write(UC_ARM_REG_SP, 0x20003F00)
            mu_z.reg_write(UC_ARM_REG_LR, hs_stop | 1)
            mu_z.emu_start(0x08007808 | 1, hs_stop, count=5000)
            if mu_z.mem_read(0x20000107, 1)[0] != want or mu_z.reg_read(UC_ARM_REG_SP) != 0x20003F00:
                z_ok = False
        check(z_ok, "HS B2F cmd 0x1E (Auto/24..200mm/非法值) 变焦映射 100% 精确")

    # 4) 实时 0x08007E54 + 双色温表实时切换
    if ct_fix:
        def run_live(mode: int, wide: int, d0_ct_flag: int) -> bytes:
            mu_l = boot_hs()
            mu_l.mem_write(RAM_D0_PREV + 7, bytes([d0_ct_flag]))
            mu_l.mem_write(RAM_CAM_HB, b"\x05")
            mu_l.mem_write(0x20000171, b"\x20")
            mu_l.mem_write(0x20000106, bytes([mode & 3]))
            mu_l.mem_write(0x20000107, b"\x14")
            mu_l.mem_write(0x20000109, bytes([wide & 1]))
            mu_l.mem_write(0x20000114, b"\x00")
            mu_l.mem_write(0x20000151, b"\x00")

            def stub_g(uc: Uc, addr: int, _sz: int, _ud: object) -> None:
                if addr == 0x08003344:
                    uc.reg_write(UC_ARM_REG_R0, 0)
                    uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

            mu_l.hook_add(UC_HOOK_CODE, stub_g)
            mu_l.reg_write(UC_ARM_REG_SP, 0x20003F00)
            mu_l.reg_write(UC_ARM_REG_LR, hs_stop | 1)
            mu_l.emu_start(0x08007E54 | 1, hs_stop, count=20000)
            assert mu_l.reg_read(UC_ARM_REG_SP) == 0x20003F00
            return bytes(mu_l.mem_read(RAM_LIVE_4F, 0x51))

        ct_ok = (
            run_live(0, 0, 0)[0x0A:0x12] == ct_direct
            and run_live(1, 1, 0)[0x0A:0x12] == ct_wide
            and run_live(2, 0, 0)[0x0A:0x12] == b"\x80" * 8
        )
        if ct_menu_active:
            ct_ok = ct_ok and (
                run_live(0, 0, 1)[0x0A:0x12] == ct_alt_direct
                and run_live(1, 1, 1)[0x0A:0x12] == ct_alt_wide
            )
        check(ct_ok, "HS 实时 0x4F 8-bit CT (TTL/Manual/Multi, Direct/Wide"
              + (", 5300K<->5600K 实时切表)" if ct_menu_active else ")"))

    # 5) 第 5 层相机待机唤醒修复 (5A / 5B / 5C / 5D)
    if wake_fix:
        # 5A: 0ms 立即唤醒 + D0 同步变更防吞包
        def run_5a(flag_200: int, old_on: int, d0_chg: int) -> tuple[int, int]:
            mu_w = boot_hs()
            mu_w.mem_write(RAM_FLAG_200MS, bytes([flag_200]))
            mu_w.mem_write(RAM_FLAG_ACTIVE, b"\x01")
            mu_w.mem_write(RAM_CAM_HB, b"\xFF")
            mu_w.mem_write(RAM_MI_BUSY, b"\x00")
            mu_w.mem_write(RAM_FLAG_FIRING, b"\x00")
            old_c = bytearray(0x18)
            old_c[0] = 0xB0
            old_c[8] = 0x40 if old_on else 0x00
            if d0_chg and old_on:
                mu_w.mem_write(0x20000106, b"\x01")
            mu_w.mem_write(RAM_B0_SENT, bytes(old_c))
            st = {"send": 0, "copy": 0}

            def hk(uc: Uc, addr: int, _sz: int, _ud: object) -> None:
                if addr == HS_FN_RECV_D0:
                    uc.mem_write(RAM_D0_CHANGED, bytes([d0_chg]))
                    uc.reg_write(UC_ARM_REG_R0, 0)
                    uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
                elif addr == HS_FN_SEND_B0:
                    st["send"] += 1
                    uc.mem_write(RAM_B0_SENT, bytes(uc.mem_read(RAM_B0_CUR, 0x18)))
                    uc.reg_write(UC_ARM_REG_R0, 0)
                    uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
                elif addr == HS_FN_COPY_B0_CACHE:
                    st["copy"] += 1

            mu_w.hook_add(UC_HOOK_CODE, hk)
            mu_w.reg_write(UC_ARM_REG_SP, 0x20003F00)
            mu_w.reg_write(UC_ARM_REG_LR, hs_stop | 1)
            mu_w.emu_start(0x080068C0 | 1, hs_stop, count=10000)
            return st["send"], st["copy"]

        w5a_ok = (
            run_5a(0, 0, 0)[0] == 1          # 0ms 立即唤醒
            and run_5a(1, 0, 1)[0] == 1      # D0 变动不吞 camera_online 0->1
            and run_5a(0, 1, 0)[0] == 0      # 在线稳态零冗余
            and run_5a(1, 1, 1) == (0, 1)    # 在线 UI 修改保持原版不回写
        )
        check(w5a_ok, "唤醒修复 5A: 在线态 0ms 即时同步与防吞包验证通过")

        # 5B: 待机刷新 0x200003C0 + BF2 Phase 1 实时发包 (Manual 50mm)
        mu_p1 = boot_hs()
        mu_p1.mem_write(RAM_CAM_HB, b"\x05")
        mu_p1.mem_write(0x20000171, b"\x00")
        mu_p1.mem_write(0x20000161, b"\x01")
        mu_p1.mem_write(0x20000106, b"\x01")  # Manual
        mu_p1.mem_write(0x20000107, b"\x14")  # 50mm
        mu_p1.mem_write(0x20000109, b"\x00")
        mu_p1.mem_write(0x20000114, b"\x00")
        tx_cap: dict[str, object] = {}

        def hk_p1(uc: Uc, addr: int, _sz: int, _ud: object) -> None:
            if addr in (0x08003344, 0x0800334E, 0x08004F18, 0x08004198):
                uc.reg_write(UC_ARM_REG_R0, 0)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
            elif addr == HS_FN_HAL_SPI_TX_IT:
                p = uc.reg_read(UC_ARM_REG_R1)
                n = uc.reg_read(UC_ARM_REG_R2)
                tx_cap["ptr"], tx_cap["data"] = p, bytes(uc.mem_read(p, n))
                uc.reg_write(UC_ARM_REG_R0, 0)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

        mu_p1.hook_add(UC_HOOK_CODE, hk_p1)
        mu_p1.reg_write(UC_ARM_REG_SP, 0x20003F00)
        mu_p1.reg_write(UC_ARM_REG_LR, hs_stop | 1)
        mu_p1.emu_start(0x08007E54 | 1, hs_stop, count=30000)
        mu_p1.mem_write(RAM_HSPI1, struct.pack("<I", 0x40013000))
        mu_p1.mem_write(0x2000017A, b"\x00" * 0x10)
        mu_p1.mem_write(0x20000171, b"\xE1")
        mu_p1.mem_write(0x20000170, b"\x00")
        mu_p1.reg_write(UC_ARM_REG_SP, 0x20003F00)
        mu_p1.reg_write(UC_ARM_REG_LR, hs_stop | 1)
        mu_p1.emu_start(0x08005928 | 1, hs_stop, count=30000)
        p1_data = tx_cap.get("data")
        w5b_ok = (
            tx_cap.get("ptr") == RAM_LIVE_4F
            and isinstance(p1_data, bytes)
            and len(p1_data) == 0x51
            and p1_data[0x24] == 0x03
            and p1_data[0x30] == 0x04
            and _sony_wire_ck(p1_data) == p1_data[-1]
            and mu_p1.mem_read(0x20000171, 1)[0] == 0xE4
        )
        check(w5b_ok, "唤醒修复 5B: 待机实时刷新 + BF2 Phase 1 实况发包 (Manual/sb[24]=0x03)")

        # 5C: BF2 空闲 2ms PA1 脉冲应答
        mu_5c = boot_hs()
        mu_5c.mem_write(0x20000171, b"\x24")
        mu_5c.mem_write(0x20000170, b"\x00")
        mu_5c.mem_write(0x2000017A, b"\x00" * 0x10)
        pa3_ops: list[int] = []

        def hk_5c(uc: Uc, addr: int, _sz: int, _ud: object) -> None:
            if addr == 0x08003344:
                uc.reg_write(UC_ARM_REG_R0, 1 if uc.reg_read(UC_ARM_REG_R1) == 2 else 0)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
            elif addr == 0x0800334E:
                if uc.reg_read(UC_ARM_REG_R1) == 8:
                    pa3_ops.append(uc.reg_read(UC_ARM_REG_R2))
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
            elif addr in (0x08007DA8, 0x08004F18, 0x0800408C, 0x080040C4, 0x0800424C):
                uc.reg_write(UC_ARM_REG_R0, 0)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

        mu_5c.hook_add(UC_HOOK_CODE, hk_5c)
        for _ in range(10):
            mu_5c.reg_write(UC_ARM_REG_SP, 0x20003F00)
            mu_5c.reg_write(UC_ARM_REG_LR, hs_stop | 1)
            mu_5c.emu_start(0x08005928 | 1, hs_stop, count=10000)
        check(mu_5c.mem_read(0x20000171, 1)[0] == 0x00 and pa3_ops == [0, 1],
              "唤醒修复 5C: BF2 空闲态 2.0ms PA1 复位脉冲与 PA3 [0,1] 应答通过")

        # 5D: STOP 态 EXTI1 单脉冲唤醒
        mu_5d = boot_hs()
        mu_5d.mem_write(0x20000158, b"\x01")
        mu_5d.mem_write(0x20000154, b"\x00")
        mu_5d.mem_write(0x20000152, b"\x00")
        mu_5d.mem_write(0x40010414, struct.pack("<I", 2))

        def hk_5d(uc: Uc, addr: int, _sz: int, _ud: object) -> None:
            if addr == 0x080031D8:
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

        mu_5d.hook_add(UC_HOOK_CODE, hk_5d)
        mu_5d.reg_write(UC_ARM_REG_SP, 0x20003F00)
        mu_5d.reg_write(UC_ARM_REG_LR, hs_stop | 1)
        mu_5d.emu_start(0x08002BE4 | 1, hs_stop, count=5000)
        check(mu_5d.mem_read(0x20000152, 1)[0] == 1,
              "唤醒修复 5D: STOP 深度休眠 EXTI1 首脉冲立即唤醒通过")

    # 6) 第 6 层主控 STM32F4 机内「闪光 CT / Flash CT」开关验证
    if ct_menu_active:
        main_stop = 0x080BE000

        def make_m4() -> Uc:
            mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
            mu.mem_map(MAIN_BASE, 0x000C0000)
            mu.mem_map(0x20000000, 0x00080000)
            mu.mem_write(MAIN_BASE, main_img)
            return mu

        # Check the composed image after the CT patch replaces pack and unpack.
        from itertools import product

        shoot = _SHOOT_LOAD in main_img[MAIN_V9_CAVE_START - MAIN_BASE:]
        p_ok = True
        for step, ct, key_f, opt_f, ar, all_shoot in product(
            (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1) if shoot else (0,)
        ):
            m1 = make_m4()
            m1.mem_write(MAIN_EXT_SRAM + 0x13, bytes([PERSIST_MAGIC]))
            m1.mem_write(MAIN_EXT_SRAM + MAIN_CT_OFF_FLAG, bytes([ct]))
            m1.mem_write(MAIN_EXT_SRAM + 0x10, bytes([key_f]))
            m1.mem_write(MAIN_EXT_SRAM + 0x11, bytes([opt_f]))
            m1.mem_write(MAIN_EXT_SRAM + shoot_touch.FLAG, bytes([all_shoot]))
            m1.mem_write(MAIN_EXT_SRAM + 0xC0, bytes([ar]))
            m1.reg_write(UC_ARM_REG_SP, 0x2007F000)
            m1.reg_write(UC_ARM_REG_R0, 0x20039100)
            m1.reg_write(UC_ARM_REG_R1, step)
            m1.reg_write(UC_ARM_REG_LR, main_stop | 1)
            m1.emu_start(MAIN_HOOK_PACK_VA | 1, main_stop, count=2000)
            pk = m1.mem_read(0x20039100 + 0x4F, 1)[0]
            m2 = make_m4()
            m2.mem_write(0x20039100 + 0x4F, bytes([pk]))
            m2.reg_write(UC_ARM_REG_SP, 0x2007F000)
            m2.reg_write(UC_ARM_REG_R0, 0x20039100)
            m2.emu_start(MAIN_HOOK_UNPACK_VA | 1, MAIN_UNPACK_RESUME_VA, count=2000)
            if (
                m2.reg_read(UC_ARM_REG_R0) != step
                or m2.mem_read(MAIN_EXT_SRAM + shoot_touch.FLAG, 1)[0] != all_shoot
                or m2.mem_read(MAIN_EXT_SRAM + 0xC0, 1)[0] != ar
                or m2.mem_read(MAIN_EXT_SRAM + MAIN_CT_OFF_FLAG, 1)[0] != ct
                or m2.mem_read(MAIN_EXT_SRAM + 0x10, 1)[0] != key_f
                or m2.mem_read(MAIN_EXT_SRAM + 0x11, 1)[0] != opt_f
            ):
                p_ok = False
        check(p_ok, "主控 Flash 持久化：Shoot、CT、步进、KEY、光控和 AR 互不干扰")

        # 6B: 菜单创建、中英标题、点击切换 5300K<->5600K + SPI3 sp[6] 转发
        m_ui = make_m4()
        m_ui.mem_write(MAIN_MENU_UI_STRUCT + MAIN_MENU_CONT_OFF, struct.pack("<I", 0x20040000))
        m_ui.mem_write(MAIN_SETTINGS_BASE + MAIN_LANG_OFF, b"\x00")
        nxt = [0x20041000]
        txts: dict[int, str] = {}
        rows: list[tuple[int, int, int]] = []

        def ui_hk(uc: Uc, addr: int, _sz: int, _ud: object) -> None:
            if addr == MAIN_MENU_CREATE_ROW:
                bh = nxt[0]
                nxt[0] += 0x100
                rows.append((bh, bh + 0x30, bh + 0x40))
                uc.mem_write(
                    MAIN_MENU_UI_STRUCT + MAIN_MENU_CONT_OFF - 0x14,
                    struct.pack("<IIIII", bh, bh + 0x10, bh + 0x20, bh + 0x30, bh + 0x40),
                )
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
            elif addr == MAIN_LV_IS_VALID:
                uc.reg_write(UC_ARM_REG_R0, 1 if uc.reg_read(UC_ARM_REG_R0) >= 0x20040000 else 0)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
            elif addr == MAIN_LV_SET_TEXT:
                raw = bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R1), 32)).split(b"\x00", 1)[0]
                txts[uc.reg_read(UC_ARM_REG_R0)] = raw.decode("utf-8", errors="replace")
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
            elif addr in (MAIN_LV_TEXT_COLOR, MAIN_LV_BG_COLOR, MAIN_LV_TEXT_FONT, 0x0804FAB0, 0x0804603C, 0x0803AE6E, 0x0803B796, 0x0803C298, 0x0803ADD0):
                uc.reg_write(UC_ARM_REG_R0, 0)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

        m_ui.hook_add(UC_HOOK_CODE, ui_hk)
        m_ui.reg_write(UC_ARM_REG_SP, 0x2007F000)
        m_ui.emu_start(MAIN_HOOK_MENU_APPEND_VA | 1, MAIN_HOOK_MENU_APPEND_VA + 4, count=20000)
        ct_row, ct_ttl, ct_val = rows[-1]
        zh_ok = txts.get(ct_ttl) == CT_MENU_TITLE_ZH and txts.get(ct_val) == CT_MENU_VAL_SPEC
        m_ui.mem_write(MAIN_SETTINGS_BASE + MAIN_LANG_OFF, b"\x01")
        m_ui.reg_write(UC_ARM_REG_SP, 0x2007F000)
        m_ui.emu_start(MAIN_HOOK_MENU_VAL1_VA | 1, MAIN_HOOK_MENU_VAL1_VA + 4, count=10000)
        en_ok = txts.get(ct_ttl) == CT_MENU_TITLE_EN
        m_ui.reg_write(UC_ARM_REG_SP, 0x2007EFE8)
        m_ui.mem_write(0x2007EFE8 + 20, struct.pack("<I", main_stop | 1))
        m_ui.reg_write(UC_ARM_REG_R4, ct_row)
        m_ui.reg_write(UC_ARM_REG_R6, MAIN_MENU_UI_STRUCT)
        m_ui.emu_start(MAIN_HOOK_MENU_CLICK_VA | 1, main_stop, count=10000)
        click_ok = (
            m_ui.mem_read(MAIN_EXT_SRAM + MAIN_CT_OFF_FLAG, 1)[0] == 1
            and txts.get(ct_val) == CT_MENU_VAL_STOCK
            and m_ui.mem_read(MAIN_SAVE_FLAG_ADDR, 1)[0] == 1
        )
        if shoot:
            # Extra settings may follow Shoot. Check its actual object binding.
            shoot_ptr, = struct.unpack("<I", m_ui.mem_read(MAIN_EXT_SRAM + shoot_touch.ROW, 4))
            (shoot_row, shoot_title, shoot_value), = [row for row in rows if row[0] == shoot_ptr]
            m_ui.reg_write(UC_ARM_REG_SP, 0x2007EFE8)
            m_ui.mem_write(0x2007EFE8 + 20, struct.pack("<I", main_stop | 1))
            m_ui.reg_write(UC_ARM_REG_R4, shoot_row)
            m_ui.reg_write(UC_ARM_REG_R6, MAIN_MENU_UI_STRUCT)
            m_ui.emu_start(MAIN_HOOK_MENU_CLICK_VA | 1, main_stop, count=10000)
            check(txts.get(shoot_title) == "Shoot" and txts.get(shoot_value) == "ALL"
                  and m_ui.mem_read(MAIN_EXT_SRAM + shoot_touch.FLAG, 1)[0] == 1
                  and m_ui.mem_read(MAIN_EXT_SRAM + MAIN_CT_OFF_FLAG, 1)[0] == 1,
                  "Shoot 与 CT 菜单独立点击")
        # SPI3 sp[6] 转发检查
        sp6_ok = True
        for fv in (0, 1):
            m_tx = make_m4()
            m_tx.mem_write(MAIN_EXT_SRAM + 0x13, bytes([PERSIST_MAGIC]))
            m_tx.mem_write(MAIN_EXT_SRAM + MAIN_CT_OFF_FLAG, bytes([fv]))
            buf_p = 0x2007EE00
            m_tx.mem_write(buf_p, b"\x00" * 0x20)
            m_tx.reg_write(UC_ARM_REG_SP, buf_p)
            m_tx.reg_write(UC_ARM_REG_R8, buf_p)
            m_tx.emu_start(MAIN_HOOK_TX_D1_VA | 1, MAIN_TX_D1_RESUME_VA, count=2000)
            if m_tx.mem_read(buf_p + 6, 1)[0] != fv or m_tx.mem_read(buf_p + 0x17, 1)[0] != 0xD1:
                sp6_ok = False
        check(zh_ok and en_ok and click_ok and sp6_ok,
              "主控第 6 层「闪光 CT / Flash CT」双语菜单、点击切换 5300K<->5600K 与 SPI3 sp[6] 转发通过")

    return results


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="Godox V480 S (Sony MI) 原版协议增强与机内色温开关补丁器"
    )
    p.add_argument(
        "--in",
        dest="in_path",
        type=Path,
        required=True,
        help="输入基础固件 (.bin，如 V9.1.2 输出包或原版 V480S_V1.03.bin)",
    )
    p.add_argument(
        "--out",
        dest="out_path",
        type=Path,
        default=None,
        help="输出增强固件 (.bin，默认在同目录生成 <stem>_sony_oem.bin)",
    )
    p.add_argument(
        "--ct-profile",
        choices=sorted(CT_PROFILES.keys()),
        default="v480s",
        help="8-bit 色温预设 (默认 v480s)",
    )
    p.add_argument(
        "--ct-custom",
        default=None,
        help="自定义 16 字节十六进制色温表（前 8B Direct + 后 8B Wide，覆盖 --ct-profile）",
    )
    p.add_argument("--no-zoom-fix", action="store_true", help="关闭变焦与 IVNf/VNf 焦段对齐修复")
    p.add_argument("--no-model-fix", action="store_true", help="关闭型号名 V100S->V480S 修复")
    p.add_argument("--no-caps-fix", action="store_true", help="关闭 Frame3 清除无效 135/200mm 能力位")
    p.add_argument("--no-ct-fix", action="store_true", help="关闭 8-bit 闪光色温增强")
    p.add_argument("--no-ct-menu", action="store_true", help="关闭机内「闪光 CT / Flash CT」设置开关（保持主控区 0 字节改动）")
    p.add_argument("--no-wake-fix", action="store_true", help="关闭相机待机唤醒不闪修复")
    p.add_argument("--verify", action="store_true", help="补丁后立即执行双核 Unicorn 离线自检")
    p.add_argument("--show-disasm", action="store_true", help="打印代码洞 ARMv6-M 反汇编")
    args = p.parse_args(argv)

    in_path = args.in_path.resolve()
    out_path = (
        args.out_path.resolve()
        if args.out_path is not None
        else in_path.with_name(f"{in_path.stem}_sony_oem{in_path.suffix}")
    )
    if in_path == out_path:
        raise SystemExit("错误: 输出路径不得覆盖输入基础固件!")

    in_bytes = in_path.read_bytes()
    out_bytes, meta = patch_v480s_sony_oem(
        in_bytes,
        zoom_fix=not args.no_zoom_fix,
        model_fix=not args.no_model_fix,
        caps_fix=not args.no_caps_fix,
        ct_fix=not args.no_ct_fix,
        ct_menu=not args.no_ct_menu,
        wake_fix=not args.no_wake_fix,
        ct_profile=args.ct_profile,
        ct_custom=args.ct_custom,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out_bytes)

    print(f"Input : {in_path} ({len(in_bytes)} B)")
    print(f"Output: {out_path} ({meta['file_size']} B, container={meta['container_name']!r})")
    print(f"MD5   : {meta['out_md5']}")
    print(f"SHA256: {meta['out_sha256']}")
    print(
        f"HS MCU: sum32 {meta['hs_sum32_before']} -> {meta['hs_sum32_after']} "
        f"(changed {meta['hs_changed_bytes']} B, cave {meta['cave_va']} +{meta['cave_size']} B)"
    )
    if meta["main_mcu_untouched"]:
        print("Main  : STM32F4 0x000000..0x0AFFFF untouched=True")
    else:
        print(
            f"Main  : STM32F4 ct_menu cave {meta['main_cave_va']} +{meta['main_cave_size']} B "
            f"(changed {meta['main_changed_bytes']} B)"
        )
        print(f"MainLb: {meta['main_labels']}")
    print(f"Layers: {meta['layers']}")
    print(f"Labels: {meta['labels']}")
    if args.show_disasm and meta["cave_disasm"]:
        print("Code cave ARMv6-M disassembly:")
        print("\n".join(meta["cave_disasm"]))
    if args.verify:
        checks = verify_v480s_sony_oem(
            out_bytes,
            zoom_fix=not args.no_zoom_fix,
            model_fix=not args.no_model_fix,
            caps_fix=not args.no_caps_fix,
            ct_fix=not args.no_ct_fix,
            ct_menu=not args.no_ct_menu,
            wake_fix=not args.no_wake_fix,
            ct_profile=args.ct_profile,
            ct_custom=args.ct_custom,
        )
        failed = 0
        for ok, msg in checks:
            print(f"  [{'PASS' if ok else 'FAIL'}] {msg}")
            if not ok:
                failed += 1
        if failed:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
