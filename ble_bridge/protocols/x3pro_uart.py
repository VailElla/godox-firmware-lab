#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Godox X3 Pro USART2 协议编解码与流式解析器（零外部依赖纯 Python）
===================================================================
100% 逐字节对齐权威基线：
1. 原版 STM32U599/5A9 固件（X3pro_C_v1.22 @ 0x08021D60/0x08021E38/0x08021F18/0x080B2074）：
   - 物理接口：USART2 (PA2 TX / PA3 RX, 115200 bps, 8N1, 无流控) + PC3 (BLE_EN) + PA1 (EXTI1 TRIG)
   - 通用帧格式：[0xF0] [CMD] [LEN] [PAYLOAD: LEN bytes] [CRC8_MAXIM_DOW]
     * CRC-8/MAXIM-DOW（反射多项式 0x8C，初值 0x00）覆盖 frame[0 : 3 + LEN]
   - 2 字节 ACK 短帧：[0xF0] [CMD]（无 LEN 与 CRC）
2. STM32U5 全 5 版原位补丁固件权威线格式（keypatch/x3pro_led_prog.py，经 Unicorn 173/173 验证）：
   - 红雷 #4 硬限：所有扩展命令 0xB0..0xBF 严格保证 LEN <= 16（总帧长 <= 20B < 22B rx_buf 上限）
   - 下行 (Host -> U5)：
       * 0xB0 (LEN=2..4):   [enable:1][brand_mask:1]([sync_mode:1]([fl_mode:1]))
       * 0xB1 (LEN=6):      [brand_mask:1][ch_grp:1][power_on:1][dim:1][cct:1][mode:1]
       * 0xB2 (LEN=6):      [hue:u16le][sat:1][fx_grp:1][fx_sub:1][single_flash_trig:1]
       * 0xB3 (LEN=12..14): [step_idx:1][brand_mask:1][gid:1][mode:1][dim:1][cct:1]
                            [hue:u16le][sat:1][dur_ticks:u16le][flags:1]([fx_grp:1]([fx_sub:1]))
       * 0xB4 (LEN=1..4):   [op:1]([preset_id:1]([loop_cnt:1]([total_steps:1])))
       * 0xB5 (LEN=7..8):   [pulse_ticks:u16le][peak_dim:1][peak_cct:1][base_dim:1][base_cct:1]
                            [flags:1]([sync_gid:1])
       * 0xB6 (LEN=0..1):   ([query_type:1]) -> 主循环异步回复 0xF0 0xB9
   - 上行 (U5 -> Host/BLE)：
       * 0xB8 (LEN=9):      [fire_cmd:1][phase:1][brand_mask:1][gid:1][dim:1][cct:1]
                            [pulse_ticks:u16le][mode:1]
       * 0xB9 (LEN=12):     [ver_code:1][enable:1][brand_mask:1][sync_mode:1][tl_state:1][preset_id:1]
                            [cur_step:1][total_steps:1][fl_mode:1][focus_grp:1][fire_count:1][tx_seq:1]
       * 0xBA (LEN=12):     [step_idx:1][brand_mask:1][gid:1][mode:1][dim:1][cct:1]
                            [hue:u16le][sat:1][fx_grp:1][fx_sub:1][flags:1]
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum, IntFlag
from typing import List, Optional, Union

from .crc_utils import crc8_maxim

# =============================================================================
# 1. 协议常量与枚举（与 keypatch/x3pro_led_prog.py 100% 同步）
# =============================================================================

X3PRO_UART_BAUD = 115200
X3PRO_FRAME_HEADER = 0xF0

# 红雷 #4 安全边界：扩展命令严禁超过 LEN=16（总长 20B < 22B rx_buf 上限）
X3PRO_EXT_MAX_PAYLOAD_LEN = 16
X3PRO_EXT_MAX_FRAME_LEN = 20

# 原版有效 CCT 范围（100K 单位）：0x12 (1800K) .. 0x64 (10000K)
X3PRO_CCT_MIN_100K = 0x12
X3PRO_CCT_MAX_100K = 0x64
X3PRO_TICK_MS = 5  # STM32U5 主循环节拍 5ms/tick


class X3ProCmd(IntEnum):
    # --- 原版指令 ---
    GLOBAL_CTRL = 0xA0            # BLE->U5: 全局控制参数（10B 标准 / 12B 含 LED 模式与 Multi CCT）
    GROUP_CTRL = 0xA1             # BLE->U5: 单组控制参数（7B 标准 / 10B 含 Mod/LED CCT）
    DEVICE_NAME = 0xC1            # BLE->U5: 上报 9B ASCII 名称（如 "GDBH-1234"）
    LEGACY_STATE = 0xE0           # 死代码桩 / 0xFEC8 心跳
    MODULE_CTRL = 0xE1            # U5->BLE: 0x05=重置绑定, 0x06=查询名称；BLE->U5: 2B ACK (F0 E1)

    # --- STM32U5 / X3 实装扩展指令 0xB0..0xBC ---
    GLOBAL_ENABLE_MODE = 0xB0     # Host->U5 (LEN=2..4):   全局使能与模式
    REALTIME_LIGHT_CTRL = 0xB1    # Host->U5 (LEN=6):      实时常亮灯控制
    REALTIME_HSI_FX_FLASH = 0xB2  # Host->U5 (LEN=6):      实时 HSI / FX / 单次闪光触发
    TIMELINE_WRITE_STEP = 0xB3    # Host->U5 (LEN=12..14): 写 16 步时间轴条目
    TIMELINE_CTRL = 0xB4          # Host->U5 (LEN=1..4):   灯光编程播放/暂停/预设控制
    FLASH_SYNC_CFG = 0xB5         # Host->U5 (LEN=7..8):   闪光同步脉宽/峰值/底亮配置
    QUERY_STATUS = 0xB6           # Host->U5 (LEN=0..1):   查询引擎状态 -> U5 回报 0xF0 0xB9
    EVENT_FLASH_PULSE = 0xB8      # U5->Host (LEN=9):      快门闪光脉冲事件（phase=1 开始 / 0 回暗）
    TELEMETRY_STATUS = 0xB9       # U5->Host (LEN=12):     引擎状态遥测回复
    EVENT_TIMELINE_DRIVE = 0xBA   # U5->Host (LEN=12):     步进/实时广播帧（step_idx=0..15 或 0xFF）
    SPLIT_LIGHTING = 0xBD         # Host->U5, versioned independent D8 and C3
    GROUP_PROP_MIRROR = 0xBB      # U5->Host (LEN=4):      引闪器 2.4G 组属性/全局短命令实时镜像
    GROUP_BIND_SYNC = 0xBC        # BiDir    (LEN=4..8):   引闪器组别 ↔ 蓝牙灯具双向绑定同步


class GroupPropFlags(IntFlag):
    """0xBB flags 位域。"""
    PROP_A9 = 0x00   # bit0=0: 镜像 0xA9 <gid> <prop_key> <prop_val>
    SHORT_D5 = 0x01  # bit0=1: 镜像 0xD5 <short_cmd> (0x88/0x89)


class GodoxPropKey(IntEnum):
    """Godox原版 0xA9 属性键与 0xD5 短命令。"""
    GRP_MODE_B1 = 0xB1
    GRP_MODE_B2 = 0xB2
    GRP_POWER = 0xBC
    LED_CCT = 0xC3
    MODEL_DIM = 0xD1
    MODEL_ON = 0xD3
    MODEL_CCT = 0xD8
    SHORT_LIGHTS_OFF = 0x88
    SHORT_LIGHTS_ON = 0x89


class GroupBindOp(IntEnum):
    """0xBC 组绑定同步操作码。"""
    QUERY = 0
    SET = 1
    UNBIND = 2


class GroupSyncPolicy(IntEnum):
    """灯具 ↔ 引闪器组别协同策略。"""
    FOLLOW_CONTINUOUS = 0  # 常亮跟随
    FLASH_SYNC = 1         # 仅快门闪光
    HYBRID_BOTH = 2        # 常亮 + 快门闪光


# Godox 2.4G 组号常量
X3PRO_GID_A = 0x0A
X3PRO_GID_B = 0x0B
X3PRO_GID_C = 0x0C
X3PRO_GID_D = 0x0D
X3PRO_GID_E = 0x0E
X3PRO_GID_F = 0x0F
X3PRO_GID_ALL = 0x50
X3PRO_GID_NONE = 0xFF

# 与 C99 k_godox_pwr_to_dim[131] 100% 逐项一致的 0.1 EV 功率码 -> 亮度(1..100%) 映射表
_GODOX_PWR_TO_DIM = (
    100,  97,  93,  90,  87,  84,  81,  78,  76,  73,  71,  68,  66,  64,  62,  59,
     57,  55,  54,  52,  50,  48,  47,  45,  44,  42,  41,  39,  38,  37,  35,  34,
     33,  32,  31,  30,  29,  28,  27,  26,  25,  24,  23,  23,  22,  21,  20,  20,
     19,  18,  18,  17,  16,  16,  15,  15,  14,  14,  13,  13,  12,  12,  12,  11,
     11,  11,  10,  10,   9,   9,   9,   9,   8,   8,   8,   7,   7,   7,   7,   6,
      6,   6,   6,   6,   5,   5,   5,   5,   5,   5,   4,   4,   4,   4,   4,   4,
      4,   3,   3,   3,   3,   3,   3,   3,   3,   3,   3,   2,   2,   2,   2,   2,
      2,   2,   2,   2,   2,   2,   2,   2,   2,   2,   1,   1,   1,   1,   1,   1,
      1,   1,   1,
)


def godox_power_to_dim(power_raw: int) -> int:
    """Godox 0xBC 手动功率码 (0x00=1/1..0x82=1/8192, 0xFE=1.1/1, 0xFF=OFF) -> 常亮灯亮度 (0..100%)。"""
    p = power_raw & 0xFF
    if p == 0xFF:
        return 0
    if p == 0xFE:
        return 100
    if p <= 0x82:
        return _GODOX_PWR_TO_DIM[p]
    return 1


def dim_to_godox_power(dim: int) -> int:
    """常亮灯亮度 (0..100%) -> 最接近的Godox 0xBC 功率码。"""
    if dim <= 0:
        return 0xFF
    if dim >= 100:
        return 0x00
    best_idx = 0
    best_diff = 255
    for idx, val in enumerate(_GODOX_PWR_TO_DIM):
        diff = abs(val - dim)
        if diff < best_diff:
            best_diff = diff
            best_idx = idx
            if diff == 0:
                break
    return best_idx


def format_godox_power(power_raw: int) -> str:
    """格式化Godox 0xBC 功率码为人类可读档位（如 '1/1', '1/4', '1/2+0.3', '1/256', 'OFF'）。"""
    p = power_raw & 0xFF
    if p == 0xFF:
        return "OFF"
    if p == 0xFE:
        return "1.1/1"
    if p > 0x82:
        return "1/8192"
    q, rem = divmod(p, 10)
    if rem == 0:
        return f"1/{1 << q}"
    return f"1/{1 << (q + 1)}+0.{10 - rem}"


class EngineEnableFlags(IntFlag):
    """0xB0 enable 位域（OFF_ENGINE_ENABLE）。"""
    NONE = 0x00
    LED_TIMELINE = 0x01         # bit0: 16 步灯光编程使能
    FLASH_SYNC = 0x02           # bit1: 常亮灯闪光同步使能
    UART_PUSH = 0x04            # bit2: USART2 推送 0xB8/0xBA 使能
    LED_ONLY_MUTE_XENON = 0x08  # bit3: LED_ONLY 模式下静音 2.4G 氙气引闪
    DEFAULT_ALL = LED_TIMELINE | FLASH_SYNC | UART_PUSH


class BrandMask(IntFlag):
    """多品牌并发掩码（与 STM32U5 OFF_BRAND_MASK / SOFF_BRAND_MASK 100% 一致）。"""
    NONE = 0x00
    GODOX_24G = 0x01
    GODOX_MESH = 0x02
    ZHIYUN_ZYBL = 0x04
    SIDANDE_SIS = 0x08
    SIDANDE_NOR_PHOTO = 0x10
    AMARAN_MESH = 0x20
    INKEE_GC = 0x40
    ALL_BLE = GODOX_MESH | ZHIYUN_ZYBL | SIDANDE_SIS | SIDANDE_NOR_PHOTO | AMARAN_MESH | INKEE_GC
    DEFAULT_FOUR = GODOX_24G | GODOX_MESH | ZHIYUN_ZYBL | SIDANDE_SIS  # 0x0F
    ALL = GODOX_24G | ALL_BLE


class LightMode(IntEnum):
    OFF = 0
    CCT = 1
    HSI = 2
    FX = 3


class TimelineOp(IntEnum):
    """0xB4 op 操作码（严格对齐 keypatch/x3pro_led_prog.py cmd_b4）。"""
    STOP = 0
    PLAY = 1
    PAUSE = 2
    LOAD_PRESET_STOP = 3
    LOAD_PRESET_PLAY = 4


class FlashSyncMode(IntEnum):
    OFF = 0
    HYBRID = 1
    LED_ONLY = 2


class StepFlags(IntFlag):
    """0xB3 / 0xBA flags 位域（SOFF_FLAGS）。"""
    NONE = 0x00
    FADE = 0x01
    WAIT_TRIG = 0x02


class FlashSyncFlags(IntFlag):
    """0xB5 flags 位域（OFF_SYNC_FLAGS）。"""
    NONE = 0x00
    BLOCK_PREFLASH = 0x01


class X3ProVerCode(IntEnum):
    """0xB9 ver_code 固件版本码。"""
    X3PRO_C = 1
    X3PRO_S = 2
    X3PRO_N = 3
    X3PRO_F = 4
    X3PRO_O = 5


# 原版生产常量帧（已通过反汇编 BLE_SendCmd 0x08021D60 逐字节核验）
RAW_CMD_RESET_BLE = bytes.fromhex("F0E10105E6")
RAW_CMD_QUERY_NAME = bytes.fromhex("F0E1010604")
RAW_ACK_RESET_BLE = bytes.fromhex("F0E1")
RAW_LEGACY_E0_OFF = bytes.fromhex("F0E0020000A0")
RAW_LEGACY_E0_ON = bytes.fromhex("F0E002010064")


# =============================================================================
# 2. 底层帧封包 / 解包与安全边界护栏
# =============================================================================

@dataclass(frozen=True)
class X3ProFrame:
    cmd: int
    payload: bytes = b""
    is_ack: bool = False
    crc: Optional[int] = None

    def encode(self) -> bytes:
        if self.is_ack:
            return encode_ack(self.cmd)
        return encode_frame(self.cmd, self.payload)

    def to_hex(self) -> str:
        return self.encode().hex().upper()


def _is_ext_cmd(cmd: int) -> bool:
    return 0xB0 <= cmd <= 0xBF


def _validate_cct_100k(cct_100k: int, *, allow_zero: bool = True) -> None:
    if cct_100k == 0 and allow_zero:
        return
    if not (X3PRO_CCT_MIN_100K <= cct_100k <= X3PRO_CCT_MAX_100K):
        raise ValueError(
            f"cct_100k 超出范围: 0x{cct_100k:02X}（允许 0x12..0x64 即 1800K..10000K"
            + ("，或 0 表示保持" if allow_zero else "")
            + "）"
        )


def kelvin_to_cct_100k(kelvin: int) -> int:
    """开尔文转 X3 Pro 100K 编码（1800..10000 -> 0x12..0x64）。"""
    val = int(round(kelvin / 100.0))
    _validate_cct_100k(val, allow_zero=False)
    return val


def cct_100k_to_kelvin(cct_100k: int) -> int:
    return int(cct_100k) * 100


def ms_to_ticks(ms: int) -> int:
    """毫秒转 STM32U5 5ms 节拍数（最少 1 tick）。"""
    return max(1, int(round(ms / float(X3PRO_TICK_MS))))


def ticks_to_ms(ticks: int) -> int:
    return int(ticks) * X3PRO_TICK_MS


def encode_ack(cmd: int) -> bytes:
    """编码 2 字节原版 ACK 帧：[0xF0, CMD]（无 LEN 与 CRC）。"""
    if not (0 <= cmd <= 0xFF):
        raise ValueError(f"cmd 越界: {cmd}")
    return bytes([X3PRO_FRAME_HEADER, cmd])


def encode_frame(cmd: int, payload: bytes = b"", *, enforce_ext_limit: bool = True) -> bytes:
    """
    编码 X3 Pro USART2 标准二进制帧：
      [0xF0] [CMD] [LEN] [PAYLOAD: LEN B] [CRC8_MAXIM_DOW]
    对 0xB0..0xBF 扩展指令强制执行红雷 #4 安全约束：LEN <= 16（总长 <= 20B）。
    """
    if not (0 <= cmd <= 0xFF):
        raise ValueError(f"cmd 越界: {cmd}")
    plen = len(payload)
    if enforce_ext_limit and _is_ext_cmd(cmd) and plen > X3PRO_EXT_MAX_PAYLOAD_LEN:
        raise ValueError(
            f"扩展指令 0x{cmd:02X} 载荷长度 {plen} 超过红雷 #4 上限 {X3PRO_EXT_MAX_PAYLOAD_LEN} "
            f"(会导致总长 {plen + 4}B 越界覆盖 X3Pro rx_buf!)"
        )
    if plen > 251:
        raise ValueError(f"payload 长度超出单字节范围: {plen}")
    header_and_body = bytes([X3PRO_FRAME_HEADER, cmd, plen]) + payload
    crc = crc8_maxim(header_and_body)
    return header_and_body + bytes([crc])


def decode_frame(raw: bytes, *, enforce_ext_limit: bool = True) -> X3ProFrame:
    """解包并校验单条 X3 Pro 帧（支持 2B ACK 与标准 4+LEN 帧）。"""
    if len(raw) < 2:
        raise ValueError(f"帧过短: {len(raw)} 字节")
    if raw[0] != X3PRO_FRAME_HEADER:
        raise ValueError(f"帧头错误: 期望 0xF0, 实际 0x{raw[0]:02X}")
    cmd = raw[1]
    if len(raw) == 2:
        return X3ProFrame(cmd=cmd, payload=b"", is_ack=True, crc=None)
    if len(raw) < 4:
        raise ValueError(f"不完整帧: 仅 {len(raw)} 字节")
    plen = raw[2]
    if enforce_ext_limit and _is_ext_cmd(cmd) and plen > X3PRO_EXT_MAX_PAYLOAD_LEN:
        raise ValueError(f"扩展指令 0x{cmd:02X} LEN={plen} 超过安全上限 {X3PRO_EXT_MAX_PAYLOAD_LEN}")
    expected_total = plen + 4
    if len(raw) != expected_total:
        raise ValueError(f"帧长不匹配: LEN={plen} (期望 {expected_total}B), 实际 {len(raw)}B")
    calc_crc = crc8_maxim(raw[:-1])
    rx_crc = raw[-1]
    if rx_crc != calc_crc:
        raise ValueError(f"CRC-8/MAXIM-DOW 校验失败: 期望 0x{calc_crc:02X}, 实际 0x{rx_crc:02X}")
    return X3ProFrame(cmd=cmd, payload=raw[3:-1], is_ack=False, crc=rx_crc)


# =============================================================================
# 3. 原版帧编解码（0xE1 / 0xC1 / 0xA0 / 0xA1）
# =============================================================================

def build_query_ble_name() -> bytes:
    """MCU -> BLE: 查询蓝牙名称（固定 F0 E1 01 06 04）。"""
    return encode_frame(X3ProCmd.MODULE_CTRL, b"\x06")


def build_reset_ble_binding() -> bytes:
    """MCU -> BLE: 重置蓝牙绑定（固定 F0 E1 01 05 E6）。"""
    return encode_frame(X3ProCmd.MODULE_CTRL, b"\x05")


def build_device_name_c1(name_ascii: str) -> bytes:
    """BLE -> MCU: 上报 9 字节蓝牙名称（如 "GDBH-E32C"）。"""
    raw = name_ascii.encode("ascii")
    if len(raw) != 9:
        raise ValueError(f"X3Pro 蓝牙设备名固定为 9 字节 ASCII，实际 {len(raw)}: {name_ascii!r}")
    return encode_frame(X3ProCmd.DEVICE_NAME, raw)


def build_original_a0(
    *,
    reserved0: int = 0xFF,
    beep: int = 0,
    modeling_light: int = 0,
    relative_adj: int = 0,
    multi_enabled: int = 0,
    multi_count: int = 10,
    multi_hz: int = 10,
    multi_power: int = 50,
    standby: int = 0,
    adj_seq: int = 0,
    flashlight_mode: Optional[int] = None,
    multi_led_cct_100k: Optional[int] = None,
) -> bytes:
    """原版 0xA0 全局参数帧（10B 标准 / 12B C_v1.22+回移植扩展）。"""
    payload = bytearray([
        reserved0 & 0xFF,
        beep & 0xFF,
        modeling_light & 0xFF,
        relative_adj & 0xFF,
        multi_enabled & 0xFF,
        multi_count & 0xFF,
        multi_hz & 0xFF,
        multi_power & 0xFF,
        standby & 0xFF,
        adj_seq & 0xFF,
    ])
    if flashlight_mode is not None or multi_led_cct_100k is not None:
        fl = 1 if flashlight_mode else 0
        cct = 56 if multi_led_cct_100k is None else multi_led_cct_100k
        _validate_cct_100k(cct, allow_zero=False)
        payload.extend([fl, cct])
    return encode_frame(X3ProCmd.GLOBAL_CTRL, bytes(payload))


def build_original_a1(
    *,
    raw_group: int,
    mode: int,
    power_wire: int,
    modeling_intensity: int = 0,
    beep: int = 0,
    modeling_mode: int = 0,
    fec_wire: int = 0,
    reserved7: int = 0,
    mod_cct_100k: Optional[int] = None,
    led_cct_100k: Optional[int] = None,
) -> bytes:
    """原版 0xA1 单组参数帧（7B 标准 / 10B C_v1.22+回移植扩展）。"""
    payload = bytearray([
        raw_group & 0x0F,
        mode & 0x03,
        power_wire & 0xFF,
        modeling_intensity & 0xFF,
        beep & 0xFF,
        modeling_mode & 0xFF,
        fec_wire & 0xFF,
    ])
    if mod_cct_100k is not None or led_cct_100k is not None:
        m_cct = 56 if mod_cct_100k is None else mod_cct_100k
        l_cct = 56 if led_cct_100k is None else led_cct_100k
        _validate_cct_100k(m_cct, allow_zero=False)
        _validate_cct_100k(l_cct, allow_zero=False)
        payload.extend([reserved7 & 0xFF, m_cct, l_cct])
    return encode_frame(X3ProCmd.GROUP_CTRL, bytes(payload))


# =============================================================================
# 4. 权威扩展协议 0xB0 .. 0xBA（100% 对齐 keypatch/x3pro_led_prog.py 机器码）
# =============================================================================

@dataclass(frozen=True)
class B0GlobalConfig:
    """
    0xB0 (Host->U5, LEN=2..4): [enable:1][brand_mask:1]([sync_mode:1]([fl_mode:1]))
    - enable: EngineEnableFlags (bit0=编程, bit1=闪光同步, bit2=UART推送, bit3=LED_ONLY静音氙气)
    - brand_mask: BrandMask (同步写入 OFF_BRAND_MASK 与 OFF_SYNC_BRAND_MASK)
    - sync_mode: None(不发) 或 0=OFF, 1=HYBRID, 2=LED_ONLY
    - fl_mode: None(不发) 或 0/1 或 0xFF(保持原版 g_sys_cfg[0x0B] 不变)
    """
    enable: int = int(EngineEnableFlags.DEFAULT_ALL)
    brand_mask: int = int(BrandMask.DEFAULT_FOUR)
    sync_mode: Optional[int] = int(FlashSyncMode.HYBRID)
    fl_mode: Optional[int] = 0xFF

    def to_payload(self) -> bytes:
        buf = bytearray([self.enable & 0xFF, self.brand_mask & 0xFF])
        if self.sync_mode is not None:
            if self.sync_mode not in tuple(FlashSyncMode):
                raise ValueError(f"sync_mode 越界: {self.sync_mode}")
            buf.append(self.sync_mode & 0xFF)
            if self.fl_mode is not None:
                if self.fl_mode not in (0, 1, 0xFF):
                    raise ValueError(f"fl_mode 须为 0/1/0xFF，实际 {self.fl_mode}")
                buf.append(self.fl_mode & 0xFF)
        elif self.fl_mode is not None:
            raise ValueError("指定 fl_mode 时必须同时提供 sync_mode")
        return bytes(buf)

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.GLOBAL_ENABLE_MODE, self.to_payload())

    @classmethod
    def from_payload(cls, payload: bytes) -> "B0GlobalConfig":
        if not (2 <= len(payload) <= 4):
            raise ValueError(f"0xB0 payload 长度须为 2..4，实际 {len(payload)}")
        sync_mode = payload[2] if len(payload) >= 3 else None
        fl_mode = payload[3] if len(payload) >= 4 else None
        return cls(enable=payload[0], brand_mask=payload[1], sync_mode=sync_mode, fl_mode=fl_mode)


@dataclass(frozen=True)
class B1RealtimeLightCtrl:
    """
    0xB1 (Host->U5, LEN=6): [brand_mask:1][ch_grp:1][power_on:1][dim:1][cct:1][mode:1]
    - ch_grp: 2.4G 组/通道号（如 0x0A=Group A .. 0x0F=Group F）
    - power_on: 0=OFF, 1=ON
    - dim: 0..100
    - cct_100k: 0x12..0x64 (1800K..10000K)
    - mode: LightMode (0=OFF, 1=CCT, 2=HSI, 3=FX)
    """
    brand_mask: int
    ch_grp: int
    power_on: int
    dim: int
    cct_100k: int = 0x38
    mode: int = int(LightMode.CCT)

    def to_payload(self) -> bytes:
        if self.power_on not in (0, 1):
            raise ValueError(f"power_on 必须为 0 或 1，实际 {self.power_on}")
        if not (0 <= self.dim <= 100):
            raise ValueError(f"dim 越界: {self.dim}")
        _validate_cct_100k(self.cct_100k, allow_zero=False)
        if self.mode not in tuple(LightMode):
            raise ValueError(f"mode 越界: {self.mode}")
        return struct.pack(
            "<BBBBBB",
            self.brand_mask & 0xFF,
            self.ch_grp & 0xFF,
            self.power_on,
            self.dim,
            self.cct_100k,
            self.mode,
        )

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.REALTIME_LIGHT_CTRL, self.to_payload())

    @classmethod
    def from_payload(cls, payload: bytes) -> "B1RealtimeLightCtrl":
        if len(payload) != 6:
            raise ValueError(f"0xB1 payload 必须为 6 字节，实际 {len(payload)}")
        return cls(*struct.unpack("<BBBBBB", payload))


@dataclass(frozen=True)
class B2RealtimeHsiFxFlash:
    """
    0xB2 (Host->U5, LEN=6): [hue:u16le][sat:1][fx_grp:1][fx_sub:1][single_flash_trig:1]
    - single_flash_trig != 0 时：STM32U5 立即置位单次常亮灯闪光脉冲并播发 0xF0 0xB8！
    - single_flash_trig == 0 时：更新实时 HSI/FX 参数并播发 0xF0 0xBA (step_idx=0xFF)！
    """
    hue: int = 0
    sat: int = 100
    fx_grp: int = 0
    fx_sub: int = 0
    single_flash_trig: int = 0

    def to_payload(self) -> bytes:
        if not (0 <= self.hue <= 360):
            raise ValueError(f"hue 越界: {self.hue}")
        if not (0 <= self.sat <= 100):
            raise ValueError(f"sat 越界: {self.sat}")
        return struct.pack(
            "<HBBBB",
            self.hue & 0xFFFF,
            self.sat & 0xFF,
            self.fx_grp & 0xFF,
            self.fx_sub & 0xFF,
            self.single_flash_trig & 0xFF,
        )

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.REALTIME_HSI_FX_FLASH, self.to_payload())

    @classmethod
    def from_payload(cls, payload: bytes) -> "B2RealtimeHsiFxFlash":
        if len(payload) != 6:
            raise ValueError(f"0xB2 payload 必须为 6 字节，实际 {len(payload)}")
        return cls(*struct.unpack("<HBBBB", payload))


@dataclass(frozen=True)
class B3TimelineWriteStep:
    """
    0xB3 (Host->U5, LEN=12..14，总帧长 16..18B <= 20B):
      [step_idx:1][brand_mask:1][gid:1][mode:1][dim:1][cct:1]
      [hue:u16le][sat:1][dur_ticks:u16le][flags:1]([fx_grp:1]([fx_sub:1]))
    - dur_ticks: 步时长（5ms/tick，最少 1）
    - flags: StepFlags (bit0=fade, bit1=wait_trig)
    """
    step_idx: int
    brand_mask: int
    gid: int
    mode: int
    dim: int
    cct_100k: int = 0x38
    hue: int = 0
    sat: int = 0
    dur_ticks: int = 100  # 默认 500ms
    flags: int = 0
    fx_grp: int = 0
    fx_sub: int = 0

    def to_payload(self, *, length: int = 14) -> bytes:
        if length not in (12, 13, 14):
            raise ValueError(f"0xB3 载荷长度仅支持 12/13/14，实际 {length}")
        if not (0 <= self.step_idx <= 15):
            raise ValueError(f"step_idx 必须为 0..15，实际 {self.step_idx}")
        if self.mode not in tuple(LightMode):
            raise ValueError(f"mode 越界: {self.mode}")
        if not (0 <= self.dim <= 100):
            raise ValueError(f"dim 越界: {self.dim}")
        _validate_cct_100k(self.cct_100k, allow_zero=(self.mode != LightMode.CCT))
        if not (0 <= self.hue <= 360):
            raise ValueError(f"hue 越界: {self.hue}")
        if not (0 <= self.sat <= 100):
            raise ValueError(f"sat 越界: {self.sat}")
        if not (1 <= self.dur_ticks <= 0xFFFF):
            raise ValueError(f"dur_ticks 必须为 1..65535，实际 {self.dur_ticks}")

        base = struct.pack(
            "<BBBBBBHBHB",
            self.step_idx,
            self.brand_mask & 0xFF,
            self.gid & 0xFF,
            self.mode,
            self.dim,
            self.cct_100k & 0xFF,
            self.hue & 0xFFFF,
            self.sat,
            self.dur_ticks & 0xFFFF,
            self.flags & 0xFF,
        )  # 12 bytes
        if length == 12:
            return base
        if length == 13:
            return base + bytes([self.fx_grp & 0xFF])
        return base + bytes([self.fx_grp & 0xFF, self.fx_sub & 0xFF])

    def encode(self, *, length: int = 14) -> bytes:
        return encode_frame(X3ProCmd.TIMELINE_WRITE_STEP, self.to_payload(length=length))

    @classmethod
    def from_payload(cls, payload: bytes) -> "B3TimelineWriteStep":
        if not (12 <= len(payload) <= 14):
            raise ValueError(f"0xB3 payload 长度须为 12..14，实际 {len(payload)}")
        step_idx, bmask, gid, mode, dim, cct, hue, sat, dur, flags = struct.unpack_from("<BBBBBBHBHB", payload, 0)
        fx_grp = payload[12] if len(payload) >= 13 else 0
        fx_sub = payload[13] if len(payload) >= 14 else 0
        return cls(step_idx, bmask, gid, mode, dim, cct, hue, sat, dur, flags, fx_grp, fx_sub)


@dataclass(frozen=True)
class B4TimelineCtrl:
    """
    0xB4 (Host->U5, LEN=1..4): [op:1]([preset_id:1]([loop_cnt:1]([total_steps:1])))
    - op: 0=STOP, 1=PLAY, 2=PAUSE, 3=LOAD_PRESET_STOP, 4=LOAD_PRESET_PLAY
    - preset_id: 0..3 加载内置预设；0xFF 不覆盖当前自定义步进表
    - loop_cnt: 0 不变；1..254 有限循环；0xFF 无限循环
    - total_steps: 0 不变；1..16 总步数
    """
    op: int
    preset_id: Optional[int] = 0xFF
    loop_cnt: Optional[int] = 0
    total_steps: Optional[int] = 0

    def to_payload(self) -> bytes:
        if self.op not in tuple(TimelineOp):
            raise ValueError(f"未知 0xB4 op: {self.op}")
        buf = bytearray([self.op & 0xFF])
        if self.preset_id is not None:
            if not (0 <= self.preset_id <= 3 or self.preset_id == 0xFF):
                raise ValueError(f"preset_id 须为 0..3 或 0xFF，实际 {self.preset_id}")
            buf.append(self.preset_id & 0xFF)
            if self.loop_cnt is not None:
                buf.append(self.loop_cnt & 0xFF)
                if self.total_steps is not None:
                    if not (0 <= self.total_steps <= 16):
                        raise ValueError(f"total_steps 须为 0..16，实际 {self.total_steps}")
                    buf.append(self.total_steps & 0xFF)
        return bytes(buf)

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.TIMELINE_CTRL, self.to_payload())

    @classmethod
    def from_payload(cls, payload: bytes) -> "B4TimelineCtrl":
        if not (1 <= len(payload) <= 4):
            raise ValueError(f"0xB4 payload 长度须为 1..4，实际 {len(payload)}")
        op = payload[0]
        preset_id = payload[1] if len(payload) >= 2 else None
        loop_cnt = payload[2] if len(payload) >= 3 else None
        total_steps = payload[3] if len(payload) >= 4 else None
        return cls(op=op, preset_id=preset_id, loop_cnt=loop_cnt, total_steps=total_steps)


@dataclass(frozen=True)
class B5FlashSyncConfig:
    """
    0xB5 (Host->U5, LEN=7..8):
      [pulse_ticks:u16le][peak_dim:1][peak_cct:1][base_dim:1][base_cct:1][flags:1]([sync_gid:1])
    - pulse_ticks: 脉宽（5ms/tick，如 12 = 60ms, 20 = 100ms）
    - flags: bit0=屏蔽预闪 (默认 1)
    - sync_gid: 2.4G 组 ID（如 0x0A = Group A）
    """
    pulse_ticks: int = 12
    peak_dim: int = 100
    peak_cct_100k: int = 0x38
    base_dim: int = 0
    base_cct_100k: int = 0x38
    flags: int = int(FlashSyncFlags.BLOCK_PREFLASH)
    sync_gid: Optional[int] = 0x0A

    def to_payload(self) -> bytes:
        if not (1 <= self.pulse_ticks <= 0xFFFF):
            raise ValueError(f"pulse_ticks 必须为 1..65535，实际 {self.pulse_ticks}")
        if not (0 <= self.peak_dim <= 100 and 0 <= self.base_dim <= 100):
            raise ValueError("peak_dim / base_dim 必须为 0..100")
        _validate_cct_100k(self.peak_cct_100k, allow_zero=False)
        _validate_cct_100k(self.base_cct_100k, allow_zero=False)
        base = struct.pack(
            "<HBBBBB",
            self.pulse_ticks & 0xFFFF,
            self.peak_dim,
            self.peak_cct_100k,
            self.base_dim,
            self.base_cct_100k,
            self.flags & 0xFF,
        )
        if self.sync_gid is None:
            return base
        return base + bytes([self.sync_gid & 0xFF])

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.FLASH_SYNC_CFG, self.to_payload())

    @classmethod
    def from_payload(cls, payload: bytes) -> "B5FlashSyncConfig":
        if len(payload) not in (7, 8):
            raise ValueError(f"0xB5 payload 长度须为 7 或 8，实际 {len(payload)}")
        pt, pdim, pcct, bdim, bcct, fl = struct.unpack_from("<HBBBBB", payload, 0)
        gid = payload[7] if len(payload) == 8 else None
        return cls(pt, pdim, pcct, bdim, bcct, fl, gid)


@dataclass(frozen=True)
class B6QueryStatus:
    """0xB6 (Host->U5, LEN=0..1): ([query_type:1]) -> 主循环回复 0xF0 0xB9。"""
    query_type: Optional[int] = 0

    def to_payload(self) -> bytes:
        if self.query_type is None:
            return b""
        return bytes([self.query_type & 0xFF])

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.QUERY_STATUS, self.to_payload())

    @classmethod
    def from_payload(cls, payload: bytes) -> "B6QueryStatus":
        if len(payload) == 0:
            return cls(query_type=None)
        if len(payload) == 1:
            return cls(query_type=payload[0])
        raise ValueError(f"0xB6 payload 长度须为 0 或 1，实际 {len(payload)}")


@dataclass(frozen=True)
class B8EventFlashPulse:
    """
    0xB8 (U5->Host, LEN=9):
      [fire_cmd:1][phase:1][brand_mask:1][gid:1][dim:1][cct:1][pulse_ticks:u16le][mode:1]
    - fire_cmd: 0x09 (主引闪) / 0x0A (Multi) / 0x21 (HSS)
    - phase: 1=脉冲上升沿(dim/cct=peak), 0=脉宽到期回暗(dim/cct=base)
    - mode: 0=OFF, 1=CCT
    """
    fire_cmd: int
    phase: int
    brand_mask: int
    gid: int
    dim: int
    cct_100k: int
    pulse_ticks: int
    mode: int = 1

    def to_payload(self) -> bytes:
        if self.phase not in (0, 1):
            raise ValueError(f"phase 必须为 0 或 1，实际 {self.phase}")
        if not (0 <= self.dim <= 100):
            raise ValueError(f"dim 越界: {self.dim}")
        _validate_cct_100k(self.cct_100k, allow_zero=True)
        return struct.pack(
            "<BBBBBBHB",
            self.fire_cmd & 0xFF,
            self.phase,
            self.brand_mask & 0xFF,
            self.gid & 0xFF,
            self.dim,
            self.cct_100k & 0xFF,
            self.pulse_ticks & 0xFFFF,
            self.mode & 0xFF,
        )

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.EVENT_FLASH_PULSE, self.to_payload())

    @classmethod
    def from_payload(cls, payload: bytes) -> "B8EventFlashPulse":
        if len(payload) != 9:
            raise ValueError(f"0xB8 payload 必须为 9 字节，实际 {len(payload)}")
        return cls(*struct.unpack("<BBBBBBHB", payload))


@dataclass(frozen=True)
class B9TelemetryStatus:
    """
    0xB9 (U5->Host, LEN=12):
      [ver_code:1][enable:1][brand_mask:1][sync_mode:1][tl_state:1][preset_id:1]
      [cur_step:1][total_steps:1][fl_mode:1][focus_grp:1][fire_count:1][tx_seq:1]
    """
    ver_code: int
    enable: int
    brand_mask: int
    sync_mode: int
    tl_state: int
    preset_id: int
    cur_step: int
    total_steps: int
    fl_mode: int
    focus_grp: int
    fire_count: int
    tx_seq: int

    def to_payload(self) -> bytes:
        return struct.pack(
            "<12B",
            self.ver_code & 0xFF,
            self.enable & 0xFF,
            self.brand_mask & 0xFF,
            self.sync_mode & 0xFF,
            self.tl_state & 0xFF,
            self.preset_id & 0xFF,
            self.cur_step & 0xFF,
            self.total_steps & 0xFF,
            self.fl_mode & 0xFF,
            self.focus_grp & 0xFF,
            self.fire_count & 0xFF,
            self.tx_seq & 0xFF,
        )

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.TELEMETRY_STATUS, self.to_payload())

    @classmethod
    def from_payload(cls, payload: bytes) -> "B9TelemetryStatus":
        if len(payload) != 12:
            raise ValueError(f"0xB9 payload 必须为 12 字节，实际 {len(payload)}")
        return cls(*struct.unpack("<12B", payload))


@dataclass(frozen=True)
class BAEventTimelineDrive:
    """
    0xBA (U5->Host, LEN=12):
      [step_idx:1][brand_mask:1][gid:1][mode:1][dim:1][cct:1]
      [hue:u16le][sat:1][fx_grp:1][fx_sub:1][flags:1]
    - step_idx: 0..15 (16 步时间轴) 或 0xFF (来自 0xB1/0xB2 实时控制)
    """
    step_idx: int
    brand_mask: int
    gid: int
    mode: int
    dim: int
    cct_100k: int = 0x38
    hue: int = 0
    sat: int = 0
    fx_grp: int = 0
    fx_sub: int = 0
    flags: int = 0

    def to_payload(self) -> bytes:
        if not (0 <= self.step_idx <= 15 or self.step_idx == 0xFF):
            raise ValueError(f"step_idx 须为 0..15 或 0xFF，实际 {self.step_idx}")
        if not (0 <= self.dim <= 100):
            raise ValueError(f"dim 越界: {self.dim}")
        _validate_cct_100k(self.cct_100k, allow_zero=(self.mode != LightMode.CCT))
        if not (0 <= self.hue <= 360):
            raise ValueError(f"hue 越界: {self.hue}")
        if not (0 <= self.sat <= 100):
            raise ValueError(f"sat 越界: {self.sat}")
        return struct.pack(
            "<BBBBBBHBBBB",
            self.step_idx & 0xFF,
            self.brand_mask & 0xFF,
            self.gid & 0xFF,
            self.mode & 0xFF,
            self.dim,
            self.cct_100k & 0xFF,
            self.hue & 0xFFFF,
            self.sat,
            self.fx_grp & 0xFF,
            self.fx_sub & 0xFF,
            self.flags & 0xFF,
        )

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.EVENT_TIMELINE_DRIVE, self.to_payload())

    @classmethod
    def from_payload(cls, payload: bytes) -> "BAEventTimelineDrive":
        if len(payload) != 12:
            raise ValueError(f"0xBA payload 必须为 12 字节，实际 {len(payload)}")
        return cls(*struct.unpack("<BBBBBBHBBBB", payload))


@dataclass(frozen=True)
class BBGroupPropMirror:
    """
    0xBB (U5->Host, LEN=4): [gid:1][prop_key:1][prop_val:1][flags:1]
    - flags & 0x01 == 0: 镜像Godox原版 0xA9 <gid> <prop_key> <prop_val>
      (0xB1/0xB2=组模式使能, 0xBC=功率码, 0xD3=造型灯开关, 0xD1=造型灯亮度, 0xD8/0xC3=色温)
    - flags & 0x01 == 1: 镜像Godox原版 0xD5 <prop_key> 全局短命令 (0x89=总开, 0x88=总关)
    """
    gid: int
    prop_key: int
    prop_val: int = 0
    flags: int = 0

    def to_payload(self) -> bytes:
        return struct.pack(
            "<BBBB",
            self.gid & 0xFF,
            self.prop_key & 0xFF,
            self.prop_val & 0xFF,
            self.flags & 0xFF,
        )

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.GROUP_PROP_MIRROR, self.to_payload())

    @classmethod
    def from_payload(cls, payload: bytes) -> "BBGroupPropMirror":
        if len(payload) != 4:
            raise ValueError(f"0xBB payload 必须为 4 字节，实际 {len(payload)}")
        return cls(*struct.unpack("<BBBB", payload))


@dataclass(frozen=True)
class BCGroupBindSync:
    """
    0xBC (BiDir, LEN=4..8):
      [op:1(0=查,1=设,2=解绑)][gid:1][slot_idx:1][sync_policy:1]
      ([brand_mask:1][mesh_dst:u16le][flags:1])
    """
    op: int
    gid: int
    slot_idx: int = 0
    sync_policy: int = int(GroupSyncPolicy.HYBRID_BOTH)
    brand_mask: Optional[int] = None
    mesh_dst: Optional[int] = None
    flags: Optional[int] = None

    def to_payload(self) -> bytes:
        if self.op not in tuple(GroupBindOp):
            raise ValueError(f"0xBC op 越界: {self.op}")
        if self.sync_policy not in tuple(GroupSyncPolicy):
            raise ValueError(f"0xBC sync_policy 越界: {self.sync_policy}")
        base = struct.pack(
            "<BBBB",
            self.op & 0xFF,
            self.gid & 0xFF,
            self.slot_idx & 0xFF,
            self.sync_policy & 0xFF,
        )
        if self.brand_mask is not None or self.mesh_dst is not None or self.flags is not None:
            bmask = 0 if self.brand_mask is None else (self.brand_mask & 0xFF)
            mdst = 0 if self.mesh_dst is None else (self.mesh_dst & 0xFFFF)
            fl = 0 if self.flags is None else (self.flags & 0xFF)
            return base + struct.pack("<BHB", bmask, mdst, fl)
        return base

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.GROUP_BIND_SYNC, self.to_payload())

    @classmethod
    def from_payload(cls, payload: bytes) -> "BCGroupBindSync":
        if not (4 <= len(payload) <= 8):
            raise ValueError(f"0xBC payload 长度须为 4..8，实际 {len(payload)}")
        op, gid, slot_idx, policy = struct.unpack_from("<BBBB", payload, 0)
        brand_mask = payload[4] if len(payload) >= 5 else None
        mesh_dst = struct.unpack_from("<H", payload, 5)[0] if len(payload) >= 7 else None
        flags = payload[7] if len(payload) >= 8 else None
        return cls(op, gid, slot_idx, policy, brand_mask, mesh_dst, flags)


@dataclass(frozen=True)
class BDLighting:
    """Version 1 of the optional split lighting commands.

    The leading byte encodes the version in its upper nibble. Flash CCT
    is expressed in 100 K. Zero leaves flash CCT unchanged. A standalone
    target command never reuses the last programmed value.
    """

    source: Union[B1RealtimeLightCtrl, B3TimelineWriteStep, B5FlashSyncConfig]
    flash_cct_100k: int
    base_flash_cct_100k: Optional[int] = None

    def to_payload(self) -> bytes:
        _validate_cct_100k(self.flash_cct_100k)
        src = self.source
        raw = src.to_payload()
        if isinstance(src, B5FlashSyncConfig):
            if self.base_flash_cct_100k is None or src.sync_gid is None:
                raise ValueError("Split sync requires a group and both temperatures")
            _validate_cct_100k(self.base_flash_cct_100k)
            if not 0 <= src.sync_gid < 16:
                raise ValueError("Invalid sync group")
            return bytes([0x15]) + raw + bytes([self.flash_cct_100k, self.base_flash_cct_100k])
        if self.base_flash_cct_100k is not None:
            raise ValueError("Unexpected baseline temperature")
        if isinstance(src, B1RealtimeLightCtrl):
            tag, gid = 0x11, src.ch_grp
        elif isinstance(src, B3TimelineWriteStep):
            _validate_cct_100k(src.cct_100k, allow_zero=False)
            tag, gid = 0x13, src.gid
        else:
            raise ValueError("Unsupported lighting command")
        if not 0 <= gid < 16:
            raise ValueError("Invalid lighting group")
        return bytes([tag]) + raw + bytes([self.flash_cct_100k])

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.SPLIT_LIGHTING, self.to_payload())


@dataclass(frozen=True)
class BDTimeline:
    """One in-order upload. op=0 begin, 1 install and play, 2 install stopped."""

    op: int
    total: int
    loops: int = 1

    def to_payload(self) -> bytes:
        if self.op not in (0, 1, 2) or not 1 <= self.total <= 16 or not 1 <= self.loops <= 255:
            raise ValueError("Invalid split timeline request")
        return bytes([0x14, self.op, self.total, self.loops])

    def encode(self) -> bytes:
        return encode_frame(X3ProCmd.SPLIT_LIGHTING, self.to_payload())


def _decode_split(payload: bytes) -> Union[BDLighting, BDTimeline]:
    if not payload:
        raise ValueError("Missing split lighting version")
    tag = payload[0]
    obj: Union[BDLighting, BDTimeline]
    if tag == 0x11 and len(payload) == 8:
        obj = BDLighting(B1RealtimeLightCtrl.from_payload(payload[1:7]), payload[7])
    elif tag == 0x13 and len(payload) == 16:
        obj = BDLighting(B3TimelineWriteStep.from_payload(payload[1:15]), payload[15])
    elif tag == 0x15 and len(payload) == 11:
        obj = BDLighting(B5FlashSyncConfig.from_payload(payload[1:9]), payload[9], payload[10])
    elif tag == 0x14 and len(payload) == 4:
        obj = BDTimeline(*payload[1:])
    else:
        raise ValueError("Unsupported split lighting version or length")
    if obj.to_payload() != payload:
        raise ValueError("Invalid split lighting encoding")
    return obj


ParsedExtPayload = Union[
    BDLighting,
    BDTimeline,
    B0GlobalConfig,
    B1RealtimeLightCtrl,
    B2RealtimeHsiFxFlash,
    B3TimelineWriteStep,
    B4TimelineCtrl,
    B5FlashSyncConfig,
    B6QueryStatus,
    B8EventFlashPulse,
    B9TelemetryStatus,
    BAEventTimelineDrive,
    BBGroupPropMirror,
    BCGroupBindSync,
]

_EXT_DECODERS = {
    X3ProCmd.SPLIT_LIGHTING: _decode_split,
    X3ProCmd.GLOBAL_ENABLE_MODE: B0GlobalConfig.from_payload,
    X3ProCmd.REALTIME_LIGHT_CTRL: B1RealtimeLightCtrl.from_payload,
    X3ProCmd.REALTIME_HSI_FX_FLASH: B2RealtimeHsiFxFlash.from_payload,
    X3ProCmd.TIMELINE_WRITE_STEP: B3TimelineWriteStep.from_payload,
    X3ProCmd.TIMELINE_CTRL: B4TimelineCtrl.from_payload,
    X3ProCmd.FLASH_SYNC_CFG: B5FlashSyncConfig.from_payload,
    X3ProCmd.QUERY_STATUS: B6QueryStatus.from_payload,
    X3ProCmd.EVENT_FLASH_PULSE: B8EventFlashPulse.from_payload,
    X3ProCmd.TELEMETRY_STATUS: B9TelemetryStatus.from_payload,
    X3ProCmd.EVENT_TIMELINE_DRIVE: BAEventTimelineDrive.from_payload,
    X3ProCmd.GROUP_PROP_MIRROR: BBGroupPropMirror.from_payload,
    X3ProCmd.GROUP_BIND_SYNC: BCGroupBindSync.from_payload,
}


def decode_ext_payload(frame: X3ProFrame) -> Optional[ParsedExtPayload]:
    """将已通过 CRC8 校验的 X3ProFrame 解码为强类型扩展载荷对象；ACK 或原版帧返回 None。"""
    if frame.is_ack:
        return None
    fn = _EXT_DECODERS.get(frame.cmd)
    if fn is None:
        return None
    return fn(frame.payload)


# =============================================================================
# 5. 流式解析器（支持粘包、拆包、坏 CRC 恢复、2B ACK 与 LEN<=16 防护）
# =============================================================================

HOST_ACK_CMDS = frozenset({
    X3ProCmd.GLOBAL_CTRL,
    X3ProCmd.GROUP_CTRL,
    X3ProCmd.DEVICE_NAME,
    X3ProCmd.GLOBAL_ENABLE_MODE,
    X3ProCmd.REALTIME_LIGHT_CTRL,
    X3ProCmd.REALTIME_HSI_FX_FLASH,
    X3ProCmd.TIMELINE_WRITE_STEP,
    X3ProCmd.TIMELINE_CTRL,
    X3ProCmd.FLASH_SYNC_CFG,
    X3ProCmd.QUERY_STATUS,
    X3ProCmd.SPLIT_LIGHTING,
})


class X3ProUartParser:
    """
    X3 Pro 0xF0 双向流式串口/BLE 解析器：
    - role="host": 解析 U5 -> Host/BLE 字节流（2B ACK + 0xE1/E0/B8/B9/BA 完整帧）
    - role="mcu":  精确复刻 STM32U5 BLE_RxByte（0xF0 0xE1 2B 复位确认 + 0xA0/A1/C1/B0..B6/BD 完整帧）
    - role="auto": 通用全双工解析（支持 flush_pending_ack() 与紧邻 0xF0 的 2B ACK 自动探测）
    """

    def __init__(self, role: str = "host", max_len: int = 32) -> None:
        if role not in ("host", "mcu", "auto"):
            raise ValueError(f"role 必须为 'host' / 'mcu' / 'auto'，实际 {role!r}")
        self.role = role
        self.max_len = max_len
        self._buf = bytearray()
        self.invalid_count = 0
        self.crc_error_count = 0

    def reset(self) -> None:
        self._buf.clear()

    def _max_allowed_len(self, cmd: int) -> int:
        if _is_ext_cmd(cmd):
            return X3PRO_EXT_MAX_PAYLOAD_LEN
        return self.max_len

    def feed(self, data: bytes) -> List[X3ProFrame]:
        self._buf.extend(data)
        frames: List[X3ProFrame] = []

        while self._buf:
            pos = self._buf.find(bytes([X3PRO_FRAME_HEADER]))
            if pos < 0:
                self.invalid_count += len(self._buf)
                self._buf.clear()
                break
            if pos > 0:
                self.invalid_count += pos
                del self._buf[:pos]

            if len(self._buf) < 2:
                break

            cmd = self._buf[1]

            if self.role == "mcu" and cmd == X3ProCmd.MODULE_CTRL:
                frames.append(X3ProFrame(cmd=cmd, payload=b"", is_ack=True, crc=None))
                del self._buf[:2]
                continue
            if self.role == "host" and cmd in HOST_ACK_CMDS:
                frames.append(X3ProFrame(cmd=cmd, payload=b"", is_ack=True, crc=None))
                del self._buf[:2]
                continue

            if len(self._buf) < 3:
                break

            plen = self._buf[2]

            if self.role == "auto" and plen == X3PRO_FRAME_HEADER and (
                cmd in HOST_ACK_CMDS or cmd == X3ProCmd.MODULE_CTRL
            ):
                frames.append(X3ProFrame(cmd=cmd, payload=b"", is_ack=True, crc=None))
                del self._buf[:2]
                continue

            if plen > self._max_allowed_len(cmd):
                self.invalid_count += 1
                del self._buf[0]
                continue

            total = plen + 4
            if len(self._buf) < total:
                break

            raw_frame = bytes(self._buf[:total])
            calc_crc = crc8_maxim(raw_frame[:-1])
            if raw_frame[-1] == calc_crc:
                frames.append(X3ProFrame(cmd=cmd, payload=raw_frame[3:-1], is_ack=False, crc=raw_frame[-1]))
                del self._buf[:total]
            else:
                self.crc_error_count += 1
                self.invalid_count += 1
                del self._buf[0]

        return frames

    def flush_pending_ack(self) -> Optional[X3ProFrame]:
        if len(self._buf) == 2 and self._buf[0] == X3PRO_FRAME_HEADER:
            cmd = self._buf[1]
            if cmd in HOST_ACK_CMDS or cmd == X3ProCmd.MODULE_CTRL:
                self._buf.clear()
                return X3ProFrame(cmd=cmd, payload=b"", is_ack=True, crc=None)
        return None


__all__ = [
    "X3PRO_UART_BAUD",
    "X3PRO_FRAME_HEADER",
    "X3PRO_EXT_MAX_PAYLOAD_LEN",
    "X3PRO_EXT_MAX_FRAME_LEN",
    "X3PRO_CCT_MIN_100K",
    "X3PRO_CCT_MAX_100K",
    "X3PRO_TICK_MS",
    "X3ProCmd",
    "EngineEnableFlags",
    "BrandMask",
    "LightMode",
    "TimelineOp",
    "FlashSyncMode",
    "StepFlags",
    "FlashSyncFlags",
    "X3ProVerCode",
    "RAW_CMD_RESET_BLE",
    "RAW_CMD_QUERY_NAME",
    "RAW_ACK_RESET_BLE",
    "RAW_LEGACY_E0_OFF",
    "RAW_LEGACY_E0_ON",
    "X3ProFrame",
    "kelvin_to_cct_100k",
    "cct_100k_to_kelvin",
    "ms_to_ticks",
    "ticks_to_ms",
    "encode_ack",
    "encode_frame",
    "decode_frame",
    "build_query_ble_name",
    "build_reset_ble_binding",
    "build_device_name_c1",
    "build_original_a0",
    "build_original_a1",
    "B0GlobalConfig",
    "B1RealtimeLightCtrl",
    "B2RealtimeHsiFxFlash",
    "B3TimelineWriteStep",
    "B4TimelineCtrl",
    "B5FlashSyncConfig",
    "B6QueryStatus",
    "B8EventFlashPulse",
    "B9TelemetryStatus",
    "BAEventTimelineDrive",
    "BBGroupPropMirror",
    "BCGroupBindSync",
    "BDLighting",
    "BDTimeline",
    "GroupPropFlags",
    "GodoxPropKey",
    "GroupBindOp",
    "GroupSyncPolicy",
    "X3PRO_GID_A",
    "X3PRO_GID_B",
    "X3PRO_GID_C",
    "X3PRO_GID_D",
    "X3PRO_GID_E",
    "X3PRO_GID_F",
    "X3PRO_GID_ALL",
    "X3PRO_GID_NONE",
    "godox_power_to_dim",
    "dim_to_godox_power",
    "format_godox_power",
    "decode_ext_payload",
    "HOST_ACK_CMDS",
    "X3ProUartParser",
]
