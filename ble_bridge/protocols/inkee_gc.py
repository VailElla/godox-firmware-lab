#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
影器 INKEE（深圳市影之器科技有限公司）Gold Crow 系列常亮灯 BLE 广播协议库（零外部依赖纯 Python）
============================================================================================
基于官方 ``GCSync`` (``com.inkee.gcsync``) 实机逆向与 ARM64 机器码逐字节核验：

适用灯具：
  * INKEE Gold Crow COB 系列：GC30 / GC60 / GC60 Bi / GC150 / CC700
  * INKEE Gold Crow Air 充气棒灯系列：GCA12 / GCA20U / GCA30C

1. 传输层（无连接 BLE Legacy Advertising，零 GATT 建连延迟！）
   - AD Type:        ``0xFF`` (Manufacturer Specific Data)
   - Company ID:     ``0x004E`` (78，小端字节 ``4E 00``)
   - 16B 载荷结构（``SKAdvertisingData.toManufacturerData``）:
       [0..3]   0x7F, 0x6D, 0x3F, 0x65   固定 4B 协议头
       [4]      seq                      0..255 滚动序号（每次发包 +1，256 归零）
       [5]      dev_type                 0x05（ManufacturerData）；0x06（iOS ServiceUUIDs）
       [6..8]   uuid[0..2]               3B 控制器 UUID（默认 ``12 34 56``）
       [9]      group_id                 分组号 0..255（默认 1；配对/解绑广播用 ``0xFE``）
       [10]     cmd                      命令码
       [11..15] d0, d1, d2, d3, d4       5B 命令载荷
   - 完整 20B 裸 BLE AD Structure:
       [0x13, 0xFF, 0x4E, 0x00] + payload_16B

2. 命令码表（逐字节核对 ``SKRemoteController`` ARM64 机器码）
   - ``0x10`` 配对绑定（需在灯具开机 10 秒内发送）:
       uuid=FF FF FF, group=0xFE, data=[my_uuid[0], my_uuid[1], my_uuid[2], group_id, 0x00]
   - ``0x11`` 清除配对:
       uuid=FF FF FF, group=0xFE, data=[my_uuid[0], my_uuid[1], my_uuid[2], group_id, 0x00]
   - ``0x41`` 开灯:           data=[0x00, 0x01, 0x01, 0x00, 0x00]
   - ``0x42`` 关灯:           data=[0x00, 0x01, 0x01, 0x00, 0x00]
   - ``0x43`` 亮度调节:       data=[0x00, 0x01, 0x00, brightness(0..150), 0x00]
   - ``0x46`` 色温调节:       data=[0x00, 0x01, cct_step(0..100), 0x00, 0x00]
                              其中 ``cct_step = clamp((kelvin - 2700) // 38, 0, 100)``（2700K–6500K）
   - ``0x4A`` HSI 彩光:       data=[hue >> 8, 0x01, hue & 0xFF, sat(0..100), intensity(0..100)]
   - ``0xA0`` / ``0xB0`` FX:  fx_id <= 12 用 0xA0，否则用 0xB0；
                              标准 FX: data=[0x00, 0x03, fx_id, speed, brightness]
                              带参 FX: data=[param & 0xFF, ((param & 0xF00) >> 4) | 0x04, fx_id, speed, brightness]
   - ``0xA1`` 超频 Turbo 150%: data=[0x00, 0x01, 1 if on else 0, 0x00, 0x00]
   - ``0xA2`` 风扇模式:       data=[0x00, 0x01, fan_mode, 0x00, 0x00]
   - ``0xA4`` 充电模式:       data=[0x00, 0x01, charge_mode, 0x00, 0x00]
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

# =============================================================================
# 1. 协议常量（100% 源自 GCSync libapp.so）
# =============================================================================

INKEE_MANUFACTURER_ID = 0x004E              # BLE SIG Company ID 78 (LE: 4E 00)
INKEE_ADV_HEADER = b"\x7F\x6D\x3F\x65"      # 固定 4B 魔数头
INKEE_DEV_TYPE_MFR = 0x05                   # Android / ESP32 ManufacturerData (AD 0xFF)
INKEE_DEV_TYPE_UUID = 0x06                  # iOS ServiceUUIDs 兼容模式
INKEE_DEFAULT_UUID = b"\x12\x34\x56"        # 默认 3B 控制器 UUID
INKEE_PAIR_UUID = b"\xFF\xFF\xFF"           # 配对/解绑广播目标 UUID
INKEE_PAIR_GROUP = 0xFE                     # 配对/解绑广播目标组号
INKEE_DEFAULT_GROUP = 1

INKEE_CCT_MIN = 2700
INKEE_CCT_MAX = 6500
INKEE_CCT_STEP_K = 38                       # (6500 - 2700) / 100 = 38K per step

INKEE_PAYLOAD_LEN = 16                      # ManufacturerData 有效载荷长度
INKEE_AD_PDU_LEN = 20                       # [0x13, 0xFF, 0x4E, 0x00] + 16B

# 命令码
CMD_PAIR = 0x10
CMD_UNPAIR = 0x11
CMD_LIGHT_ON = 0x41
CMD_LIGHT_OFF = 0x42
CMD_BRIGHTNESS = 0x43
CMD_CCT = 0x46
CMD_HSI = 0x4A
CMD_FX_LOW = 0xA0                           # fx_id <= 12
CMD_FX_HIGH = 0xB0                          # fx_id > 12
CMD_TURBO = 0xA1                            # 150% 超频开关
CMD_FAN = 0xA2                              # 风扇模式
CMD_CHARGE = 0xA4                           # 充电模式

INKEE_CMD_NAMES: Dict[int, str] = {
    CMD_PAIR: "PAIR",
    CMD_UNPAIR: "UNPAIR",
    CMD_LIGHT_ON: "LIGHT_ON",
    CMD_LIGHT_OFF: "LIGHT_OFF",
    CMD_BRIGHTNESS: "BRIGHTNESS",
    CMD_CCT: "CCT",
    CMD_HSI: "HSI",
    CMD_FX_LOW: "FX_LOW",
    CMD_FX_HIGH: "FX_HIGH",
    CMD_TURBO: "TURBO",
    CMD_FAN: "FAN",
    CMD_CHARGE: "CHARGE",
}


# =============================================================================
# 2. 辅助换算与校验
# =============================================================================

def clamp_kelvin(kelvin: int) -> int:
    return max(INKEE_CCT_MIN, min(INKEE_CCT_MAX, int(kelvin)))


def kelvin_to_cct_step(kelvin: int) -> int:
    """将色温开尔文值换算为影器协议步进值 0..100（官方公式: ``(K - 2700) // 38``）。"""
    k = clamp_kelvin(kelvin)
    return max(0, min(100, (k - INKEE_CCT_MIN) // INKEE_CCT_STEP_K))


def cct_step_to_kelvin(step: int) -> int:
    s = max(0, min(100, int(step)))
    return INKEE_CCT_MIN + s * INKEE_CCT_STEP_K


def normalize_uuid(uuid_bytes: bytes | bytearray | str | None = None) -> bytes:
    """规范化 3 字节控制器 UUID（支持 bytes 或 6 位十六进制字符串，默认 ``12 34 56``）。"""
    if uuid_bytes is None:
        return INKEE_DEFAULT_UUID
    if isinstance(uuid_bytes, str):
        cleaned = uuid_bytes.replace(":", "").replace("-", "").replace(" ", "").strip()
        if not cleaned:
            return INKEE_DEFAULT_UUID
        raw = bytes.fromhex(cleaned)
    else:
        raw = bytes(uuid_bytes)
    if len(raw) != 3:
        raise ValueError(f"影器控制器 UUID 必须恰好 3 字节，实际 {len(raw)} 字节")
    return raw


def is_inkee_adv_name(name: str) -> bool:
    """识别影器 INKEE / Gold Crow 系列设备广播名。"""
    n = (name or "").strip().lower()
    if not n:
        return False
    return any(
        n.startswith(p)
        for p in ("inkee", "gold crow", "goldcrow", "gc30", "gc60", "gc150", "gca12", "gca20", "gca30", "cc700")
    )


# =============================================================================
# 3. 16B ManufacturerData 与 20B BLE AD PDU 编码器
# =============================================================================

def build_manufacturer_data(
    cmd: int,
    data5: bytes | bytearray | Tuple[int, int, int, int, int] | List[int],
    *,
    seq: int = 0,
    uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    dev_type: int = INKEE_DEV_TYPE_MFR,
) -> bytes:
    """构造 16 字节影器 Manufacturer Specific Data 载荷（Company ID ``0x004E`` 之后部分）。"""
    u3 = normalize_uuid(uuid)
    if len(data5) != 5:
        raise ValueError(f"影器命令数据区必须恰好 5 字节，实际 {len(data5)} 字节")
    d = bytes(int(x) & 0xFF for x in data5)
    return (
        INKEE_ADV_HEADER
        + bytes([seq & 0xFF, dev_type & 0xFF])
        + u3
        + bytes([group_id & 0xFF, cmd & 0xFF])
        + d
    )


def pack_ble_adv_pdu(payload_16b: bytes) -> bytes:
    """封装为 20 字节标准 BLE Legacy Advertising AD Structure（AD Type ``0xFF`` + ``0x004E``）。"""
    if len(payload_16b) != INKEE_PAYLOAD_LEN:
        raise ValueError(f"影器载荷必须为 {INKEE_PAYLOAD_LEN} 字节，实际 {len(payload_16b)} 字节")
    return bytes([1 + 2 + INKEE_PAYLOAD_LEN, 0xFF]) + struct.pack("<H", INKEE_MANUFACTURER_ID) + payload_16b


def encode_pair(
    my_uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    *,
    seq: int = 0,
) -> bytes:
    """配对绑定帧（``0x10``，开机 10 秒内发送，将灯具绑定到指定 3B UUID 与组号）。"""
    u3 = normalize_uuid(my_uuid)
    return build_manufacturer_data(
        CMD_PAIR,
        (u3[0], u3[1], u3[2], group_id & 0xFF, 0x00),
        seq=seq,
        uuid=INKEE_PAIR_UUID,
        group_id=INKEE_PAIR_GROUP,
    )


def encode_unpair(
    my_uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    *,
    seq: int = 0,
) -> bytes:
    """清除配对绑定帧（``0x11``）。"""
    u3 = normalize_uuid(my_uuid)
    return build_manufacturer_data(
        CMD_UNPAIR,
        (u3[0], u3[1], u3[2], group_id & 0xFF, 0x00),
        seq=seq,
        uuid=INKEE_PAIR_UUID,
        group_id=INKEE_PAIR_GROUP,
    )


def encode_power(
    on: bool,
    *,
    uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    seq: int = 0,
) -> bytes:
    """开灯 (``0x41``) / 关灯 (``0x42``)。"""
    return build_manufacturer_data(
        CMD_LIGHT_ON if on else CMD_LIGHT_OFF,
        (0x00, 0x01, 0x01, 0x00, 0x00),
        seq=seq,
        uuid=uuid,
        group_id=group_id,
    )


def encode_brightness(
    brightness_pct: int,
    *,
    uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    seq: int = 0,
) -> bytes:
    """亮度调节 (``0x43``)：常规 0..100%，超频 Turbo 最高 150%。"""
    b = max(0, min(150, int(round(brightness_pct))))
    return build_manufacturer_data(
        CMD_BRIGHTNESS,
        (0x00, 0x01, 0x00, b, 0x00),
        seq=seq,
        uuid=uuid,
        group_id=group_id,
    )


def encode_cct(
    kelvin: int,
    *,
    uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    seq: int = 0,
) -> bytes:
    """色温调节 (``0x46``)：2700K–6500K（线性换算为 0..100 步进）。"""
    step = kelvin_to_cct_step(kelvin)
    return build_manufacturer_data(
        CMD_CCT,
        (0x00, 0x01, step, 0x00, 0x00),
        seq=seq,
        uuid=uuid,
        group_id=group_id,
    )


def encode_hsi(
    hue: int,
    sat: int,
    intensity: int,
    *,
    uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    seq: int = 0,
) -> bytes:
    """HSI 全彩调节 (``0x4A``)：hue 0..360°，sat 0..100%，intensity 0..100%。"""
    h = max(0, min(360, int(hue)))
    s = max(0, min(100, int(sat)))
    v = max(0, min(100, int(intensity)))
    return build_manufacturer_data(
        CMD_HSI,
        ((h >> 8) & 0xFF, 0x01, h & 0xFF, s, v),
        seq=seq,
        uuid=uuid,
        group_id=group_id,
    )


def encode_fx(
    fx_id: int,
    speed: int = 50,
    brightness: int = 100,
    *,
    param: Optional[int] = None,
    uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    seq: int = 0,
) -> bytes:
    """FX 光效调节 (``0xA0`` / ``0xB0``)。"""
    fid = max(0, min(255, int(fx_id)))
    spd = max(0, min(100, int(speed)))
    bri = max(0, min(100, int(brightness)))
    cmd = CMD_FX_LOW if fid <= 12 else CMD_FX_HIGH
    if param is None:
        d0, d1 = 0x00, 0x03
    else:
        pv = int(param) & 0xFFF
        d0 = pv & 0xFF
        d1 = ((pv & 0xF00) >> 4) | 0x04
    return build_manufacturer_data(
        cmd,
        (d0, d1, fid, spd, bri),
        seq=seq,
        uuid=uuid,
        group_id=group_id,
    )


def encode_turbo(
    on: bool,
    *,
    uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    seq: int = 0,
) -> bytes:
    """超频 150% Turbo 模式开关 (``0xA1``)。"""
    return build_manufacturer_data(
        CMD_TURBO,
        (0x00, 0x01, 1 if on else 0, 0x00, 0x00),
        seq=seq,
        uuid=uuid,
        group_id=group_id,
    )


def encode_fan(
    fan_mode: int,
    *,
    uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    seq: int = 0,
) -> bytes:
    """风扇模式调节 (``0xA2``)。"""
    return build_manufacturer_data(
        CMD_FAN,
        (0x00, 0x01, int(fan_mode) & 0xFF, 0x00, 0x00),
        seq=seq,
        uuid=uuid,
        group_id=group_id,
    )


def encode_charge(
    charge_mode: int,
    *,
    uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    seq: int = 0,
) -> bytes:
    """充电模式调节 (``0xA4``)。"""
    return build_manufacturer_data(
        CMD_CHARGE,
        (0x00, 0x01, int(charge_mode) & 0xFF, 0x00, 0x00),
        seq=seq,
        uuid=uuid,
        group_id=group_id,
    )


def encode_flash_pulse_pair(
    peak_pct: int,
    base_pct: int = 0,
    *,
    uuid: bytes | str | None = None,
    group_id: int = INKEE_DEFAULT_GROUP,
    seq_start: int = 0,
) -> Tuple[bytes, bytes]:
    """HYBRID 闪光同步脉冲对：上升沿直推峰值亮度 ``0x43``，下降沿极速压暗回 ``base_pct``。"""
    rising = encode_brightness(peak_pct, uuid=uuid, group_id=group_id, seq=seq_start & 0xFF)
    falling = encode_brightness(base_pct, uuid=uuid, group_id=group_id, seq=(seq_start + 1) & 0xFF)
    return rising, falling


# =============================================================================
# 4. 解码器（支持 16B ManufacturerData 或 20B 裸 BLE AD PDU 往返核验）
# =============================================================================

@dataclass(frozen=True)
class InkeeFrame:
    seq: int
    dev_type: int
    uuid: bytes
    group_id: int
    cmd: int
    data: bytes

    @property
    def cmd_name(self) -> str:
        return INKEE_CMD_NAMES.get(self.cmd, f"0x{self.cmd:02X}")

    @property
    def brightness(self) -> Optional[int]:
        if self.cmd == CMD_BRIGHTNESS:
            return self.data[3]
        if self.cmd == CMD_HSI:
            return self.data[4]
        if self.cmd in (CMD_FX_LOW, CMD_FX_HIGH):
            return self.data[4]
        return None

    @property
    def cct_step(self) -> Optional[int]:
        return self.data[2] if self.cmd == CMD_CCT else None

    @property
    def kelvin(self) -> Optional[int]:
        s = self.cct_step
        return cct_step_to_kelvin(s) if s is not None else None

    @property
    def hsi(self) -> Optional[Tuple[int, int, int]]:
        if self.cmd != CMD_HSI:
            return None
        hue = (self.data[0] << 8) | self.data[2]
        return hue, self.data[3], self.data[4]


def decode_frame(raw: bytes) -> InkeeFrame:
    """解码影器 16B ManufacturerData 或 20B 裸 BLE AD PDU。"""
    buf = bytes(raw)
    if len(buf) == INKEE_AD_PDU_LEN and buf[0] == 0x13 and buf[1] == 0xFF:
        cid = struct.unpack_from("<H", buf, 2)[0]
        if cid != INKEE_MANUFACTURER_ID:
            raise ValueError(f"非影器 Company ID: 0x{cid:04X} (期望 0x{INKEE_MANUFACTURER_ID:04X})")
        buf = buf[4:]
    if len(buf) != INKEE_PAYLOAD_LEN:
        raise ValueError(f"影器帧长度异常: {len(buf)} B (期望 16 B 或 20 B)")
    if buf[:4] != INKEE_ADV_HEADER:
        raise ValueError(f"影器帧头不匹配: {buf[:4].hex()} (期望 {INKEE_ADV_HEADER.hex()})")
    return InkeeFrame(
        seq=buf[4],
        dev_type=buf[5],
        uuid=buf[6:9],
        group_id=buf[9],
        cmd=buf[10],
        data=buf[11:16],
    )
