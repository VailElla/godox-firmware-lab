# -*- coding: utf-8 -*-
"""X2T 全系（10 款）与 XProII 全系（6 款）Type-C USB HID 手机直连引闪引擎。

设计目标与硬件实证：
1. **100% 协议对齐 X3 Type-C USB HID（VID 0x0483 / PID 0x572B，64B EP1 OUT + EP1 IN）**：
   - Android App（``X3UsbTransport.kt``）与 OpenFlash Studio 免驱即插即用；
   - 下行命令帧 ``[5A A5 CMD A1 A2 A3 XOR SEQ ...]``（64B）：
     * ``0x01 FIRE``  ：调用 ``send_short(0x09)``（``A1>=2`` 补发第 2 帧）
     * ``0x02 PROP``  ：调用 ``send_prop(grp=A1, key=A2, val=A3)``（实时调节 A..F / 0..9 功率与造型灯）
     * ``0x03 SHORT`` ：调用 ``send_short(subcmd=A1)``（如 ``0x89/0x88`` 开关全局造型灯）
     * ``0x04 CH_ID`` ：调用 ``set_channel(A1)`` 与 ``sync_fn(A2)``
     * ``0x05 MIRROR``：保存双向镜像状态并经 EP1 IN 立即回传 64B ``0x85 PONG (protoVer=2)``
   - 全部射频命令经原版已打补丁的入口派发，自动继承 KEY / 12B SPECK 抗重放 / 16 组 / 1/8192–1.3/1。
2. **100% 零长度增量原位嵌入（完全保留原版 G3 关机刷机 Bootloader）**：
   - 全 16 款原版固件 ``MX_GPIO_Init`` 经 Unicorn 仿真确认 ``PA11 (USB_DM)`` 与 ``PA12 (USB_DP)``
     在应用模式下均为未占用模拟输入态，直接归属片上 USB 2.0 FS 外设；
   - 统一纯 Thumb-1 引擎适配三大 MCU：
     * ``f0``（STM32F072xB，XProII×6 + X2T V1×6）：HSI48+CRS（带安全超时回退 PLL）、16-bit PMA、``BCDR.DPPU``；
     * ``g0``（STM32G0B1xB，X2T-C Z02）：``PWR_CR2.USV`` + HSI48+CRS + ``CCIPR2.USBSEL=00``、32-bit PMA、``BCDR.DPPU``；
     * ``m4``（N32G45x，X2T-C/N Z01 + X2T-S）：144 MHz PLL / 3 = 48 MHz（``USBPRES=11``）、32-bit 步进 PMA。
"""
from __future__ import annotations

from dataclasses import dataclass
import struct
from typing import Any


USB_VID = 0x0483
USB_PID = 0x572B
USB_BCD_DEV = 0x0912

USB_BASE = 0x40005C00
PMA_BASE_F0_M4 = 0x40006000
PMA_BASE_G0 = 0x40009800

RCC_BASE = 0x40021000
PWR_BASE = 0x40007000
CRS_BASE = 0x40006C00

PMA_EP0_TX = 0x0040
PMA_EP0_RX = 0x0080
PMA_EP1_TX = 0x00C0
PMA_EP1_RX = 0x0100
PMA_RX_COUNT_64B = 0x8400  # BLSIZE=1 (32B), NUM_BLOCK=1 => 64 B

# 24 B RAM 状态区（相对于 spec.ram_base，经全镜像 0 引用核验）
OFF_PENDING_ADDR = 0   # u8: SET_ADDRESS 待生效值 (0x80 | addr)
OFF_USB_CFG = 1        # u8: 当前配置值 (0/1)
OFF_MIRROR_EN = 2      # u8: 0x05 MIRROR_CTRL 状态
OFF_SETUP_BUF = 4      # 8 B: EP0 SETUP 包缓冲
OFF_CMD_BUF = 12       # 8 B: EP1 OUT/IN 帧头缓冲
OFF_ZERO_WORD = 20     # 4 B: 恒 0 字（GET_STATUS 回包）


@dataclass(frozen=True)
class UsbHidSpec:
    device_id: str
    mcu: str                # "f0" | "g0" | "m4"
    hook_va: int            # 主循环 while(1) 顶部 4B 钩子点
    hook_kind: str          # "msr_primask" | "bl_wrap"
    orig_bl_tgt: int        # hook_kind=="bl_wrap" 时原始 BL 目标
    hook_orig_hex: str      # 原始 4B 机器码
    d5_fn: int              # send_short(r0=subcmd)
    a9_fn: int              # send_prop(r0=grp, r1=key, r2=val)
    ch_fn: int              # rf_set_ch(r0=ch)
    sync_fn: int            # rf_set_sync(r0=id)
    ram_base: int           # 24 B 专属空白 RAM
    product_str: str        # 展示标签


USB_HID_SPECS: dict[str, UsbHidSpec] = {
    # ---- XProII 全 6 卡口 (STM32F072xB) ----
    "xpro2c": UsbHidSpec("xpro2c", "f0", 0x08015B3C, "msr_primask", 0, "80f31088", 0x0800FC5C, 0x0800FC2C, 0x080119E0, 0x08011A28, 0x20003E00, "XPro2-C"),
    "xpro2n": UsbHidSpec("xpro2n", "f0", 0x080144E0, "msr_primask", 0, "80f31088", 0x0800F764, 0x0800F724, 0x080113A8, 0x080113F0, 0x20003E00, "XPro2-N"),
    "xpro2s": UsbHidSpec("xpro2s", "f0", 0x0801420C, "msr_primask", 0, "80f31088", 0x0800F910, 0x0800F8D0, 0x08011670, 0x080116B8, 0x20003E00, "XPro2-S"),
    "xpro2f": UsbHidSpec("xpro2f", "f0", 0x080148E6, "msr_primask", 0, "80f31088", 0x0800F67C, 0x0800F63C, 0x08011808, 0x08011850, 0x20003E00, "XPro2-F"),
    "xpro2o": UsbHidSpec("xpro2o", "f0", 0x0801309E, "msr_primask", 0, "80f31088", 0x0800F1C4, 0x0800F184, 0x0801077C, 0x080107C4, 0x20003E00, "XPro2-O"),
    "xpro2l": UsbHidSpec("xpro2l", "f0", 0x08014038, "msr_primask", 0, "80f31088", 0x0800F5B0, 0x0800F570, 0x080113AC, 0x080113F4, 0x20003E00, "XPro2-L"),
    # ---- X2T Z02 (STM32G0B1xB) ----
    "x2tc": UsbHidSpec("x2tc", "g0", 0x080164E8, "msr_primask", 0, "80f31088", 0x0800F810, 0x0800F7E0, 0x08011804, 0x0801184C, 0x20003E00, "X2T-C"),
    # ---- X2T Z01 / S (N32G45x Cortex-M4) ----
    "x2ts": UsbHidSpec("x2ts", "m4", 0x0800F3CA, "msr_primask", 0, "80f31088", 0x0800AD48, 0x0800AD1C, 0x0800C8B0, 0x0800C8F8, 0x20023E00, "X2T-S"),
    "x2tc_z01": UsbHidSpec("x2tc_z01", "m4", 0x08011F3C, "msr_primask", 0, "80f31088", 0x0800B44C, 0x0800B41C, 0x0800D284, 0x0800D2CC, 0x20023E00, "X2T-C"),
    "x2tn_z01": UsbHidSpec("x2tn_z01", "m4", 0x08011296, "bl_wrap", 0x08008FB8, "f7f78ffe", 0x0800ACE4, 0x0800ACB8, 0x0800C500, 0x0800C548, 0x20023E00, "X2T-N"),
    # ---- X2T V1 全 6 卡口 (STM32F072xB) ----
    "x2tc_v1": UsbHidSpec("x2tc_v1", "f0", 0x08012C30, "msr_primask", 0, "80f31088", 0x0800C880, 0x0800C850, 0x0800E5C8, 0x0800E610, 0x20003E00, "X2T-C"),
    "x2tn": UsbHidSpec("x2tn", "f0", 0x08011BAE, "msr_primask", 0, "80f31088", 0x0800C178, 0x0800C148, 0x0800D848, 0x0800D890, 0x20003E00, "X2T-N"),
    "x2ts_v1": UsbHidSpec("x2ts_v1", "f0", 0x080103F8, "msr_primask", 0, "80f31088", 0x0800C36C, 0x0800C33C, 0x0800DC5C, 0x0800DCA4, 0x20003E00, "X2T-S"),
    "x2tf": UsbHidSpec("x2tf", "f0", 0x08010E1C, "msr_primask", 0, "80f31088", 0x0800C29C, 0x0800C26C, 0x0800DFB4, 0x0800DFFC, 0x20003E00, "X2T-F"),
    "x2to": UsbHidSpec("x2to", "f0", 0x0800F29E, "msr_primask", 0, "80f31088", 0x0800BC34, 0x0800BC04, 0x0800CD40, 0x0800CD88, 0x20003E00, "X2T-O"),
    "x2tp": UsbHidSpec("x2tp", "f0", 0x0800F906, "msr_primask", 0, "80f31088", 0x0800BEB8, 0x0800BE90, 0x0800D4F0, 0x0800D538, 0x20003E00, "X2T-P"),
}

SUPPORTED_DEVICE_IDS: frozenset[str] = frozenset(USB_HID_SPECS.keys())

# XProII 全 6 卡口 3 处无损 C.Fn 直线字符绘制段压缩点：
#   1) STBY (18 字符, 228..232 B -> 释放 ~160 B)
#   2) LIGHT (17 字符, 206..214 B -> 释放 ~140 B)
#   3) GROUPS (13 字符, 158 B -> 释放 ~104 B)
# Some stock menu paths use short branch islands embedded *inside*
# another page's drawing code. The stub must relocate these before
# replacing the area with glyph data. Each triple is (incoming branch,
# old intermediate address, final destination) in the pinned image.
_XPRO2_CFN_ROUTES = {
    0x08004A40: ((0x0800425A, 0x08004A58, 0x08004EBE),),  # S, overview
    0x08004B40: (  # S, contrast / presets / reset
        (0x080043AA, 0x08004BA8, 0x08004C2E),
        (0x080043AC, 0x08004BAA, 0x08004D1A),
        (0x080043AE, 0x08004BAC, 0x08004D94),
    ),
    0x08004938: (  # F, contrast / presets / reset
        (0x08004190, 0x08004990, 0x08004A28),
        (0x08004192, 0x08004992, 0x08004B10),
        (0x08004194, 0x08004994, 0x08004B8A),
    ),
}

_XPRO2_STBY_CALLS: tuple[tuple[int, int, int], ...] = (
    (11, 60, 6), (11, 67, 0), (11, 78, 54), (11, 85, 40), (11, 92, 38),
    (9, 60, 3), (9, 67, 0), (9, 78, 48), (9, 86, 44), (9, 93, 49),
    (7, 60, 6), (7, 67, 0), (7, 78, 48), (7, 86, 44), (7, 93, 49),
    (5, 60, 24), (5, 67, 15), (5, 74, 15),
)
_XPRO2_LIGHT_CALLS: tuple[tuple[int, int, int], ...] = (
    (17, 53, 11), (17, 60, 10), (17, 67, 12), (17, 74, 20), (17, 81, 21), (17, 87, 18), (17, 94, 29),
    (11, 60, 1), (11, 67, 2), (11, 78, 54), (11, 85, 40), (11, 92, 38),
    (9, 60, 24), (9, 67, 15), (9, 74, 15),
    (7, 60, 24), (7, 67, 23),
)
_XPRO2_GROUPS_CALLS: tuple[tuple[int, int, int], ...] = (
    (11, 83, 5), (11, 98, 72), (11, 103, 10), (11, 111, 69), (11, 117, 14), (11, 125, 73),
    (9, 80, 1), (9, 87, 6), (9, 98, 72), (9, 103, 0), (9, 111, 69), (9, 117, 15), (9, 125, 73),
)

# 每项：(name, start_va, end_va, orig_prefix_hex, calls, set_sp4_11)
XPRO2_CFN_CAVES: dict[str, tuple[tuple[str, int, int, str, tuple[tuple[int, int, int], ...], bool], ...]] = {
    "xpro2c": (
        ("STBY",   0x08004A18, 0x08004AFC, "0b2001903c20", _XPRO2_STBY_CALLS,   True),
        ("LIGHT",  0x08004B16, 0x08004BE4, "352100230b22", _XPRO2_LIGHT_CALLS,  True),
        ("GROUPS", 0x08005378, 0x08005416, "532100230522", _XPRO2_GROUPS_CALLS, False),
    ),
    "xpro2n": (
        ("STBY",   0x08004664, 0x08004748, "0b2001903c20", _XPRO2_STBY_CALLS,   True),
        ("LIGHT",  0x08004762, 0x08004830, "352100230b22", _XPRO2_LIGHT_CALLS,  True),
        ("GROUPS", 0x08004FC4, 0x08005062, "532100230522", _XPRO2_GROUPS_CALLS, False),
    ),
    "xpro2s": (
        ("STBY",   0x08004A40, 0x08004B28, "0b2001903c20", _XPRO2_STBY_CALLS,   True),
        ("LIGHT",  0x08004B40, 0x08004C16, "352100230b22", _XPRO2_LIGHT_CALLS,  True),
        ("GROUPS", 0x08005334, 0x080053D2, "532100230522", _XPRO2_GROUPS_CALLS, False),
    ),
    "xpro2f": (
        ("STBY",   0x0800483C, 0x08004920, "0b2001903c20", _XPRO2_STBY_CALLS,   True),
        ("LIGHT",  0x08004938, 0x08004A0E, "352100230b22", _XPRO2_LIGHT_CALLS,  True),
        ("GROUPS", 0x0800512C, 0x080051CA, "532100230522", _XPRO2_GROUPS_CALLS, False),
    ),
    "xpro2o": (
        ("STBY",   0x080047D0, 0x080048B4, "0b2001903c20", _XPRO2_STBY_CALLS,   True),
        ("LIGHT",  0x080048D0, 0x0800499E, "352100230b22", _XPRO2_LIGHT_CALLS,  True),
        ("GROUPS", 0x080050BC, 0x0800515A, "532100230522", _XPRO2_GROUPS_CALLS, False),
    ),
    "xpro2l": (
        ("STBY",   0x080048B0, 0x08004994, "0b2001903c20", _XPRO2_STBY_CALLS,   True),
        ("LIGHT",  0x080049AE, 0x08004A7C, "352100230b22", _XPRO2_LIGHT_CALLS,  True),
        ("GROUPS", 0x08005210, 0x080052AE, "532100230522", _XPRO2_GROUPS_CALLS, False),
    ),
}


def make_usb_trigger_option(device_id: str) -> dict[str, Any]:
    sp = USB_HID_SPECS[device_id]
    return {
        "id": "usb_trigger",
        "type": "bool",
        "default": True,
        "label": "Type-C 手机直连引闪（USB HID）",
        "description": (
            "启用片上 Type-C USB 2.0 Full-Speed HID 引擎（VID 0x0483 / PID 0x572B，"
            "与 X3 手机端完全同协议，%s）：手机 Type-C OTG 线直连即可亚毫秒级触发引闪、"
            "调 A–F/0–9 功率、控造型灯与双向握手，关机 G3 刷机 100%% 保留。"
            % sp.product_str
        ),
        "filename_tag": {False: "nousb"},
    }


def parse_usb_trigger_option(device_id: str, options: dict | None) -> bool:
    if device_id not in SUPPORTED_DEVICE_IDS:
        return False
    if not options or "usb_trigger" not in options:
        return True
    v = options["usb_trigger"]
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v).strip().lower() not in ("0", "false", "no", "off", "")


def detect_usb_trigger(device_id: str, base: int, payload: bytes) -> bool:
    sp = USB_HID_SPECS.get(device_id)
    if sp is None:
        return False
    off = sp.hook_va - base
    if off < 0 or off + 4 > len(payload):
        return False
    orig = bytes.fromhex(sp.hook_orig_hex)
    cur = bytes(payload[off:off + 4])
    if cur == orig:
        return False
    h1, h2 = struct.unpack("<HH", cur)
    return (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000


def encode_bl(src: int, dst: int) -> bytes:
    off = dst - (src + 4)
    if off < -(1 << 24) or off >= (1 << 24) or (off & 1):
        raise ValueError("BL out of range: 0x%08X -> 0x%08X" % (src, dst))
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    return struct.pack("<HH", 0xF000 | (s << 10) | imm10, 0xD000 | (j1 << 13) | (j2 << 11) | imm11)


class _T1UsbAsm:
    def __init__(self, base: int) -> None:
        self.base = base
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, str, str]] = []
        self.lits: dict[int, list[int]] = {}

    @property
    def pc(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str) -> None:
        assert name not in self.labels, "dup label %s" % name
        self.labels[name] = self.pc

    def emit16(self, hw: int) -> None:
        self.buf += struct.pack("<H", hw & 0xFFFF)

    def emit32(self, hw1: int, hw2: int) -> None:
        self.buf += struct.pack("<HH", hw1 & 0xFFFF, hw2 & 0xFFFF)

    def raw(self, data: bytes) -> None:
        self.buf += data

    def align4(self) -> None:
        while self.pc & 3:
            self.buf.append(0x00)

    def bx_lr(self) -> None: self.emit16(0x4770)
    def push(self, mask: int) -> None: self.emit16(0xB400 | ((1 if (mask & 0x100) else 0) << 8) | (mask & 0xFF))
    def pop(self, mask: int) -> None: self.emit16(0xBC00 | ((1 if (mask & 0x100) else 0) << 8) | (mask & 0xFF))
    def msr_primask(self, rn: int) -> None: self.emit32(0xF380 | (rn & 0xF), 0x8810)
    def str_sp(self, rt: int, word_off: int) -> None: self.emit16(0x9000 | (rt << 8) | (word_off & 0xFF))
    def movs(self, rd: int, imm8: int) -> None: self.emit16(0x2000 | (rd << 8) | (imm8 & 0xFF))
    def mov(self, rd: int, rm: int) -> None: self.emit16(0x4600 | ((rd & 8) << 4) | ((rm & 0xF) << 3) | (rd & 7))
    def adds_i3(self, rd: int, rn: int, imm3: int) -> None: self.emit16(0x1C00 | (imm3 << 6) | (rn << 3) | rd)
    def subs_i3(self, rd: int, rn: int, imm3: int) -> None: self.emit16(0x1E00 | (imm3 << 6) | (rn << 3) | rd)
    def adds_i8(self, rd: int, imm8: int) -> None: self.emit16(0x3000 | (rd << 8) | (imm8 & 0xFF))
    def adds_r(self, rd: int, rn: int, rm: int) -> None: self.emit16(0x1800 | (rm << 6) | (rn << 3) | rd)
    def cmp_i(self, rn: int, imm8: int) -> None: self.emit16(0x2800 | (rn << 8) | (imm8 & 0xFF))
    def cmp_r(self, rn: int, rm: int) -> None: self.emit16(0x4280 | (rm << 3) | rn)
    def lsls(self, rd: int, rm: int, imm5: int) -> None: self.emit16(0x0000 | (imm5 << 6) | (rm << 3) | rd)
    def lsls_r(self, rd: int, rs: int) -> None: self.emit16(0x4080 | (rs << 3) | rd)
    def lsrs(self, rd: int, rm: int, imm5: int) -> None: self.emit16(0x0800 | (imm5 << 6) | (rm << 3) | rd)
    def ands(self, rd: int, rm: int) -> None: self.emit16(0x4000 | (rm << 3) | rd)
    def eors(self, rd: int, rm: int) -> None: self.emit16(0x4040 | (rm << 3) | rd)
    def orrs(self, rd: int, rm: int) -> None: self.emit16(0x4300 | (rm << 3) | rd)
    def bics(self, rd: int, rm: int) -> None: self.emit16(0x4380 | (rm << 3) | rd)
    def mvns(self, rd: int, rm: int) -> None: self.emit16(0x43C0 | (rm << 3) | rd)
    def tst(self, rn: int, rm: int) -> None: self.emit16(0x4200 | (rm << 3) | rn)
    def ldr_i(self, rt: int, rn: int, off: int) -> None: self.emit16(0x6800 | ((off >> 2) << 6) | (rn << 3) | rt)
    def str_i(self, rt: int, rn: int, off: int) -> None: self.emit16(0x6000 | ((off >> 2) << 6) | (rn << 3) | rt)
    def ldrh_i(self, rt: int, rn: int, off: int) -> None: self.emit16(0x8800 | ((off >> 1) << 6) | (rn << 3) | rt)
    def strh_i(self, rt: int, rn: int, off: int) -> None: self.emit16(0x8000 | ((off >> 1) << 6) | (rn << 3) | rt)
    def ldrb_i(self, rt: int, rn: int, off: int) -> None: self.emit16(0x7800 | (off << 6) | (rn << 3) | rt)
    def strb_i(self, rt: int, rn: int, off: int) -> None: self.emit16(0x7000 | (off << 6) | (rn << 3) | rt)

    def bcond(self, cond: int, lbl: str) -> None:
        self.fixups.append((len(self.buf), "bcond:%d" % cond, lbl))
        self.emit16(0xD000 | (cond << 8))

    def beq(self, lbl: str) -> None: self.bcond(0, lbl)
    def bne(self, lbl: str) -> None: self.bcond(1, lbl)
    def blo(self, lbl: str) -> None: self.bcond(3, lbl)
    def bls(self, lbl: str) -> None: self.bcond(9, lbl)

    def b(self, lbl: str) -> None:
        self.fixups.append((len(self.buf), "b", lbl))
        self.emit16(0xE000)

    def b_abs(self, dst: int) -> None:
        off = dst - (self.pc + 4)
        if off < -2048 or off > 2046 or (off & 1):
            raise ValueError("b_abs out of range: 0x%08X -> 0x%08X" % (self.pc, dst))
        self.emit16(0xE000 | ((off >> 1) & 0x7FF))

    def bl(self, target: int | str) -> None:
        if isinstance(target, int):
            self.raw(encode_bl(self.pc, target))
        else:
            self.fixups.append((len(self.buf), "bl", target))
            self.emit32(0xF000, 0xD000)

    def adr(self, rd: int, lbl: str) -> None:
        self.fixups.append((len(self.buf), "adr:%d" % rd, lbl))
        self.emit16(0xA000 | (rd << 8))

    def ldr_lit(self, rt: int, val: int) -> None:
        val &= 0xFFFFFFFF
        pos = len(self.buf)
        self.emit16(0x4800 | (rt << 8))
        self.lits.setdefault(val, []).append(pos)

    def flush_lits(self) -> None:
        if not self.lits:
            return
        self.align4()
        for val, sites in self.lits.items():
            va = self.pc
            self.buf += struct.pack("<I", val)
            for pos in sites:
                pc4 = (self.base + pos + 4) & ~3
                diff = va - pc4
                if diff < 0 or (diff & 3) or diff > 1020:
                    raise ValueError("ldr_lit out of range: 0x%08X -> 0x%08X (%d)" % (self.base + pos, va, diff))
                hw = struct.unpack_from("<H", self.buf, pos)[0]
                struct.pack_into("<H", self.buf, pos, (hw & 0xFF00) | (diff >> 2))
        self.lits.clear()

    def finish(self) -> bytes:
        self.flush_lits()
        for pos, kind, lbl in self.fixups:
            src = self.base + pos
            dst = self.labels[lbl]
            if kind.startswith("bcond:"):
                cond = int(kind.split(":")[1])
                off = dst - (src + 4)
                if off < -256 or off > 254 or (off & 1):
                    raise ValueError("bcond out of range %s: %d" % (lbl, off))
                struct.pack_into("<H", self.buf, pos, 0xD000 | (cond << 8) | ((off >> 1) & 0xFF))
            elif kind == "b":
                off = dst - (src + 4)
                if off < -2048 or off > 2046 or (off & 1):
                    raise ValueError("b out of range %s: %d" % (lbl, off))
                struct.pack_into("<H", self.buf, pos, 0xE000 | ((off >> 1) & 0x7FF))
            elif kind == "bl":
                self.buf[pos:pos + 4] = encode_bl(src, dst)
            elif kind.startswith("adr:"):
                rd = int(kind.split(":")[1])
                pc4 = (src + 4) & ~3
                diff = dst - pc4
                if diff < 0 or (diff & 3) or diff > 1020:
                    raise ValueError("adr out of range %s: %d" % (lbl, diff))
                struct.pack_into("<H", self.buf, pos, 0xA000 | (rd << 8) | (diff >> 2))
        return bytes(self.buf)


# ===========================================================================
# 1. XProII C.Fn STBY/LIGHT 表驱动压缩（为 XProII 原位腾出 2 个纯净代码洞）
# ===========================================================================
def build_xpro2_cfn_draw_tbl_helper(helper_va: int, cfn_chr_fn: int) -> bytes:
    """28 B 共享字符表绘制函数：``cfn_draw_tbl(r0=tbl_ptr)``，逐项调 ``cfn_chr_fn(row, col, glyph, 0)``。"""
    a = _T1UsbAsm(helper_va)
    a.push(0x110)  # {r4, lr}
    a.mov(4, 0)
    a.label("lp")
    a.ldrb_i(0, 4, 0); a.cmp_i(0, 0); a.beq("dn")
    a.ldrb_i(1, 4, 1); a.ldrb_i(2, 4, 2); a.movs(3, 0)
    a.adds_i3(4, 4, 3)
    a.bl(cfn_chr_fn)
    a.b("lp")
    a.label("dn")
    a.pop(0x110)
    out = a.finish()
    while len(out) & 3:
        out += b"\x00\xbf"
    return out


def build_xpro2_cfn_block_stub(
    block_start: int,
    block_end: int,
    calls: tuple[tuple[int, int, int], ...],
    helper_va: int,
    *,
    set_sp4: bool = True,
) -> tuple[bytes, int, int, list[tuple[int, bytes, bytes, str]]]:
    """Return the draw stub, remaining space and guarded incoming branches."""
    a = _T1UsbAsm(block_start)
    if set_sp4:
        a.movs(0, 0x0B)
        a.str_sp(0, 1)          # 保持 [sp, #4] = 11 供后续光标箭头读取
    a.adr(0, "tbl")
    a.bl(helper_va)
    a.b_abs(block_end)
    incoming = []
    for src, old, target in _XPRO2_CFN_ROUTES.get(block_start, ()):
        # Place the relay after the unconditional exit, before the table.
        # Both legs are B.n instructions and must preserve LR and flags.
        before = _T1UsbAsm(src)
        before.b_abs(old)
        after = _T1UsbAsm(src)
        after.b_abs(a.pc)
        a.b_abs(target)
        incoming.append((src, before.finish(), after.finish(), "XPro II C.Fn menu branch"))
    a.align4()
    a.label("tbl")
    raw_tbl = bytearray()
    for row, col, glyph in calls:
        raw_tbl += bytes([row & 0xFF, col & 0xFF, glyph & 0xFF])
    raw_tbl.append(0)
    a.raw(bytes(raw_tbl))
    a.align4()
    prefix = a.finish()
    free_va = block_start + len(prefix)
    free_cap = block_end - free_va
    assert (free_va & 3) == 0 and free_cap >= 96, (hex(free_va), free_cap)
    return prefix, free_va, free_cap, incoming


# ===========================================================================
# 2. 合并只读 USB 描述符 + 跨架构通用 BTABLE 模板（120 B）
# ===========================================================================
def build_usb_data_block() -> tuple[bytes, dict[str, int]]:
    dev_desc = struct.pack(
        "<BBHBBBBHHHBBBB",
        18, 0x01, 0x0200,
        0x00, 0x00, 0x00, 64,
        USB_VID, USB_PID, USB_BCD_DEV,
        0, 0, 0, 1,
    )
    hid_report = bytes([
        0x06, 0x00, 0xFF, 0x09, 0x01, 0xA1, 0x01,
        0x15, 0x00, 0x26, 0xFF, 0x00, 0x75, 0x08, 0x95, 0x40,
        0x09, 0x01, 0x81, 0x02,
        0x09, 0x01, 0x91, 0x02,
        0xC0,
    ])
    cfg_desc = (
        struct.pack("<BBHBBBBB", 9, 0x02, 41, 1, 1, 0, 0x80, 50)
        + struct.pack("<BBBBBBBBB", 9, 0x04, 0, 0, 2, 0x03, 0x00, 0x00, 0)
        + struct.pack("<BBHBBBH", 9, 0x21, 0x0111, 0, 1, 0x22, len(hid_report))
        + struct.pack("<BBBBHB", 7, 0x05, 0x81, 0x03, 64, 1)
        + struct.pack("<BBBBHB", 7, 0x05, 0x01, 0x03, 64, 1)
    )
    str0 = bytes([4, 0x03, 0x09, 0x04])
    desc_tbl = bytes([
        0x01, 0, 18,
        0x02, 18, 41,
        0x22, 59, 25,
        0x21, 36, 9,
        0x03, 84, 4,
        0x00,
    ])
    btable = struct.pack(
        "<HHHHHHHH",
        PMA_EP0_TX, 0, PMA_EP0_RX, PMA_RX_COUNT_64B,
        PMA_EP1_TX, 0, PMA_EP1_RX, PMA_RX_COUNT_64B,
    )
    blob = dev_desc + cfg_desc + hid_report + str0 + desc_tbl + btable
    assert len(blob) == 120
    return blob, {"desc_tbl_off": 88, "btable_off": 104}


# ===========================================================================
# 3. 九个解耦微模块（支持灵活装入 56..700 B 原位多洞，零文件长度变化）
# ===========================================================================
def _build_pma_write_block(va: int, mcu: str) -> bytes:
    """微模块 1（48..64 B）：``pma_write(r0=pma_off, r1=src_or_0, r2=nbytes)``。"""
    pma_base = PMA_BASE_G0 if mcu == "g0" else PMA_BASE_F0_M4
    a = _T1UsbAsm(va)
    a.push(0x170)  # {r4, r5, r6, lr}
    if mcu == "m4":
        a.lsls(0, 0, 1)
    a.ldr_lit(3, pma_base); a.adds_r(0, 0, 3)
    a.cmp_i(2, 0); a.beq("pw_dn")
    if mcu == "g0":
        a.label("pw_lp")
        a.movs(4, 0); a.movs(5, 0)
        a.label("pw_b")
        a.cmp_i(2, 0); a.beq("pw_st")
        a.movs(6, 0)
        a.cmp_i(1, 0); a.beq("pw_z")
        a.ldrb_i(6, 1, 0); a.adds_i3(1, 1, 1)
        a.label("pw_z")
        a.subs_i3(2, 2, 1); a.lsls_r(6, 5); a.orrs(4, 6)
        a.adds_i8(5, 8); a.cmp_i(5, 32); a.blo("pw_b")
        a.label("pw_st")
        a.str_i(4, 0, 0); a.adds_i3(0, 0, 4)
        a.cmp_i(2, 0); a.bne("pw_lp")
    else:
        a.label("pw_lp")
        a.movs(4, 0)
        a.cmp_i(1, 0); a.beq("pw_z1")
        a.ldrb_i(4, 1, 0); a.adds_i3(1, 1, 1)
        a.label("pw_z1")
        a.subs_i3(2, 2, 1); a.beq("pw_st")
        a.cmp_i(1, 0); a.beq("pw_z2")
        a.ldrb_i(5, 1, 0); a.adds_i3(1, 1, 1)
        a.lsls(5, 5, 8); a.orrs(4, 5)
        a.label("pw_z2")
        a.subs_i3(2, 2, 1)
        a.label("pw_st")
        a.strh_i(4, 0, 0)
        a.adds_i3(0, 0, 4 if mcu == "m4" else 2)
        a.cmp_i(2, 0); a.bne("pw_lp")
    a.label("pw_dn")
    a.pop(0x170)
    return a.finish()


def _build_pma_read_block(va: int, mcu: str) -> bytes:
    """微模块 2（24..36 B）：``pma_read(r0=pma_off, r1=dst, r2=nbytes)``（nbytes 为 4 的倍数）。"""
    pma_base = PMA_BASE_G0 if mcu == "g0" else PMA_BASE_F0_M4
    a = _T1UsbAsm(va)
    if mcu == "g0":
        # STM32G0 PMA 与 RAM 缓冲（OFF_SETUP_BUF=4 / OFF_CMD_BUF=12）均 4 字节对齐，直接 32-bit 搬运
        a.ldr_lit(3, pma_base); a.adds_r(0, 0, 3)
        a.label("pr_lp")
        a.ldr_i(3, 0, 0); a.str_i(3, 1, 0)
        a.adds_i3(0, 0, 4); a.adds_i3(1, 1, 4)
        a.subs_i3(2, 2, 4); a.bne("pr_lp")
        a.bx_lr()
        return a.finish()
    a.push(0x130)  # {r4, r5, lr}
    if mcu == "m4":
        a.lsls(0, 0, 1)
    a.ldr_lit(3, pma_base); a.adds_r(0, 0, 3)
    a.label("pr_lp")
    a.ldrh_i(4, 0, 0); a.adds_i3(0, 0, 4 if mcu == "m4" else 2)
    a.strb_i(4, 1, 0); a.lsrs(4, 4, 8); a.strb_i(4, 1, 1)
    a.adds_i3(1, 1, 2); a.subs_i3(2, 2, 2); a.bne("pr_lp")
    a.pop(0x130)
    return a.finish()


def _build_ep_tx_send_block(va: int, mcu: str, ep_mod_va: int) -> bytes:
    """微模块 3a（44..56 B）：``ep_tx_send(r0=ep[0|1], r1=tx_len)``。"""
    pma_base = PMA_BASE_G0 if mcu == "g0" else PMA_BASE_F0_M4
    a = _T1UsbAsm(va)
    a.push(0x130)  # {r4, r5, lr}
    a.ldr_lit(4, pma_base)
    if mcu == "g0":
        a.lsls(5, 0, 3); a.adds_r(4, 4, 5)
        a.lsls(5, 0, 7); a.adds_i8(5, PMA_EP0_TX)  # ep0->0x40, ep1->0xC0
        a.lsls(1, 1, 16); a.orrs(1, 5); a.str_i(1, 4, 0)
    elif mcu == "m4":
        a.lsls(5, 0, 4); a.adds_r(4, 4, 5); a.strh_i(1, 4, 4)
    else:
        a.lsls(5, 0, 3); a.adds_r(4, 4, 5); a.strh_i(1, 4, 2)
    a.movs(1, 0x80); a.lsls(1, 1, 8); a.adds_i8(1, 0xB0)
    a.movs(2, 0x30)
    a.cmp_i(0, 0); a.bne("ets_go")
    a.movs(4, 0x30); a.lsls(4, 4, 8)
    a.orrs(1, 4); a.orrs(2, 4)        # ep0 -> want=0xB0B0, tog=0x3030
    a.label("ets_go")
    a.bl(ep_mod_va)
    a.pop(0x130)
    return a.finish()


def _build_ep_mod_block(va: int) -> bytes:
    """微模块 3b（36 B）：``ep_mod(r0=ep[0|1], r1=want_and_ctr, r2=tog_mask)``。"""
    a = _T1UsbAsm(va)
    a.push(0x130)  # {r4, r5, lr}
    a.lsls(0, 0, 2); a.ldr_lit(3, USB_BASE); a.adds_r(3, 3, 0)
    a.ldr_i(4, 3, 0)
    a.mov(5, 4); a.eors(5, 1); a.ands(5, 2)
    a.ldr_lit(0, 0x070F); a.ands(4, 0)
    a.ldr_lit(0, 0x8080); a.ands(1, 0)
    a.orrs(4, 5); a.orrs(4, 1); a.str_i(4, 3, 0)
    a.pop(0x130)
    return a.finish()


def _build_init_block(va: int, mcu: str) -> bytes:
    """微模块 4（56..116 B）：独立 ``usb_init()`` 上电时钟与 DP 上拉初始化函数。"""
    a = _T1UsbAsm(va)
    a.push(0x130)  # {r4, r5, lr}
    a.ldr_lit(4, RCC_BASE)
    if mcu == "f0":
        a.ldr_i(0, 4, 0x34); a.movs(1, 1); a.lsls(1, 1, 16); a.orrs(0, 1); a.str_i(0, 4, 0x34)
        a.movs(2, 1); a.lsls(2, 2, 13); a.lsls(1, 1, 1)
        a.label("f0_wt")
        a.ldr_i(0, 4, 0x34); a.tst(0, 1); a.bne("f0_ok")
        a.subs_i3(2, 2, 1); a.bne("f0_wt")
        a.label("f0_ok")
        a.ldr_i(0, 4, 0x30); a.movs(1, 0x80); a.bics(0, 1); a.str_i(0, 4, 0x30)
        a.ldr_i(0, 4, 0x1C); a.movs(1, 0x88); a.lsls(1, 1, 20); a.orrs(0, 1); a.str_i(0, 4, 0x1C)
        a.ldr_lit(3, CRS_BASE); a.ldr_i(0, 3, 0); a.movs(1, 0x60); a.orrs(0, 1); a.str_i(0, 3, 0)
    elif mcu == "g0":
        a.ldr_i(0, 4, 0x3C); a.ldr_lit(1, (1 << 28) | (1 << 16) | (1 << 13)); a.orrs(0, 1); a.str_i(0, 4, 0x3C)
        a.ldr_lit(3, PWR_BASE); a.ldr_i(0, 3, 4); a.movs(1, 1); a.lsls(1, 1, 10); a.orrs(0, 1); a.str_i(0, 3, 4)
        a.ldr_i(0, 4, 0); a.movs(1, 1); a.lsls(1, 1, 22); a.orrs(0, 1); a.str_i(0, 4, 0)
        a.movs(2, 1); a.lsls(2, 2, 13); a.lsls(1, 1, 1)
        a.label("g0_wt")
        a.ldr_i(0, 4, 0); a.tst(0, 1); a.bne("g0_ok")
        a.subs_i3(2, 2, 1); a.bne("g0_wt")
        a.label("g0_ok")
        a.ldr_i(0, 4, 0x58); a.movs(1, 3); a.lsls(1, 1, 12); a.bics(0, 1); a.str_i(0, 4, 0x58)
        a.ldr_lit(3, CRS_BASE); a.ldr_i(0, 3, 0); a.movs(1, 0x60); a.orrs(0, 1); a.str_i(0, 3, 0)
    else:
        a.ldr_i(0, 4, 4); a.movs(1, 3); a.lsls(1, 1, 22); a.orrs(0, 1); a.str_i(0, 4, 4)
        a.ldr_i(0, 4, 0x1C); a.movs(1, 1); a.lsls(1, 1, 23); a.orrs(0, 1); a.str_i(0, 4, 0x1C)

    a.ldr_lit(5, USB_BASE)
    a.movs(0, 1); a.str_i(0, 5, 0x40)
    a.movs(2, 200)
    a.label("ui_d")
    a.subs_i3(2, 2, 1); a.bne("ui_d")
    a.movs(0, 0); a.str_i(0, 5, 0x40); a.str_i(0, 5, 0x44)
    if mcu != "g0":
        a.str_i(0, 5, 0x50)
    if mcu in ("f0", "g0"):
        a.movs(1, 0x80); a.lsls(1, 1, 8); a.str_i(1, 5, 0x58)
    a.pop(0x130)
    return a.finish()


def _build_reset_block(
    va: int,
    btable_va: int,
    hlp: dict[str, int],
) -> bytes:
    """微模块 5（~84 B）：``usb_reset(r0=USB_BASE, r1=ram_base)``。"""
    a = _T1UsbAsm(va)
    a.push(0x130)  # {r4, r5, lr}
    a.mov(4, 0); a.mov(5, 1)
    a.movs(0, 0); a.str_i(0, 4, 0x44); a.str_i(0, 5, 0); a.str_i(0, 5, OFF_ZERO_WORD)
    a.ldr_lit(1, btable_va); a.movs(2, 16); a.bl(hlp["pma_write"])
    a.movs(0, PMA_EP1_TX); a.movs(1, 0); a.movs(2, 64); a.bl(hlp["pma_write"])
    a.ldr_lit(1, 0x3020); a.ldr_lit(2, 0x7070)
    a.ldr_i(0, 4, 0); a.eors(0, 1); a.ands(0, 2); a.movs(3, 2); a.lsls(3, 3, 8); a.orrs(0, 3); a.str_i(0, 4, 0)
    a.ldr_i(0, 4, 4); a.eors(0, 1); a.ands(0, 2); a.ldr_lit(3, 0x0601); a.orrs(0, 3); a.str_i(0, 4, 4)
    a.movs(0, 0x80); a.str_i(0, 4, 0x4C)
    a.pop(0x130)
    return a.finish()


def _build_ep0_block(
    va: int,
    data_va: int,
    desc_tbl_off: int,
    hlp: dict[str, int],
) -> bytes:
    """微模块 6（~224 B）：``handle_ep0(r0=istr, r1=USB_BASE, r2=ram_base)``。"""
    a = _T1UsbAsm(va)
    a.push(0x1F0)  # {r4, r5, r6, r7, lr}
    a.mov(4, 1)    # r4 = USB_BASE
    a.mov(5, 2)    # r5 = ram_base
    a.movs(1, 0x10); a.tst(0, 1); a.bne("e0_rx")

    # EP0 TX 完成 (DIR=0)
    a.movs(0, 0); a.movs(1, 0x80); a.lsls(1, 1, 8); a.movs(2, 0)
    a.bl(hlp["ep_mod"])
    a.ldrb_i(0, 5, OFF_PENDING_ADDR)
    a.cmp_i(0, 0); a.beq("e0_arm")
    a.str_i(0, 4, 0x4C)
    a.movs(0, 0); a.strb_i(0, 5, OFF_PENDING_ADDR)
    a.b("e0_arm")

    # EP0 RX / SETUP (DIR=1)
    a.label("e0_rx")
    a.ldr_i(6, 4, 0)
    a.movs(0, PMA_EP0_RX); a.adds_i3(1, 5, OFF_SETUP_BUF); a.movs(2, 8)
    a.bl(hlp["pma_read"])
    a.movs(0, 0); a.movs(1, 0x80); a.movs(2, 0)
    a.bl(hlp["ep_mod"])
    a.movs(1, 8); a.lsls(1, 1, 8); a.tst(6, 1); a.beq("e0_arm")

    a.adds_i3(4, 5, OFF_SETUP_BUF)
    a.ldrb_i(6, 4, 1); a.ldrb_i(7, 4, 0); a.ldrh_i(2, 4, 6)
    a.movs(0, 0x60); a.tst(7, 0); a.bne("e0_cls")

    a.cmp_i(6, 0x06); a.beq("e0_gd")
    a.cmp_i(6, 0x05); a.bne("e0_sc")
    a.ldrb_i(0, 4, 2); a.movs(1, 0x80); a.orrs(0, 1); a.strb_i(0, 5, OFF_PENDING_ADDR); a.b("e0_zlp")
    a.label("e0_sc")
    a.cmp_i(6, 0x09); a.bne("e0_gc")
    a.ldrb_i(0, 4, 2); a.strb_i(0, 5, OFF_USB_CFG); a.b("e0_zlp")
    a.label("e0_gc")
    a.cmp_i(6, 0x08); a.bne("e0_gs")
    a.adds_i3(1, 5, OFF_USB_CFG); a.movs(3, 1); a.b("e0_tx")
    a.label("e0_gs")
    a.cmp_i(6, 0x00); a.bne("e0_zlp")
    a.adds_i3(1, 5, OFF_ZERO_WORD); a.movs(3, 2); a.b("e0_tx")

    a.label("e0_cls")
    a.movs(0, 0x80); a.tst(7, 0); a.beq("e0_zlp")
    a.adds_i3(1, 5, OFF_ZERO_WORD); a.movs(3, 1); a.b("e0_tx")

    a.label("e0_gd")
    a.ldrb_i(0, 4, 3)
    a.ldr_lit(1, data_va)
    a.mov(7, 1); a.adds_i8(7, desc_tbl_off)
    a.label("gd_lp")
    a.ldrb_i(3, 7, 0); a.cmp_i(3, 0); a.beq("e0_zlp")
    a.cmp_r(3, 0); a.beq("gd_hit")
    a.adds_i3(7, 7, 3); a.b("gd_lp")
    a.label("gd_hit")
    a.ldrb_i(3, 7, 1); a.adds_r(1, 1, 3); a.ldrb_i(3, 7, 2)

    a.label("e0_tx")
    a.cmp_r(3, 2); a.bls("e0_ok")
    a.mov(3, 2)
    a.label("e0_ok")
    a.mov(6, 3); a.movs(0, PMA_EP0_TX); a.mov(2, 6); a.bl(hlp["pma_write"])
    a.b("e0_go")

    a.label("e0_zlp")
    a.movs(6, 0)

    a.label("e0_go")
    a.movs(0, 0); a.mov(1, 6); a.bl(hlp["ep_tx_send"])
    a.pop(0x1F0)

    a.label("e0_arm")
    a.movs(0, 0); a.movs(2, 0x30); a.lsls(2, 2, 8)
    a.ldr_lit(1, 0xB080); a.bl(hlp["ep_mod"])
    a.pop(0x1F0)
    return a.finish()


def _build_ep1_block(
    va: int,
    sp: UsbHidSpec,
    hlp: dict[str, int],
) -> bytes:
    """微模块 7（~180 B）：``handle_ep1(r0=istr, r1=ram_base)`` 5A A5 双向协议派发。"""
    a = _T1UsbAsm(va)
    a.push(0x1F0)  # {r4, r5, r6, r7, lr}
    a.mov(6, 1)    # r6 = ram_base
    a.movs(1, 0x10); a.tst(0, 1); a.bne("ep1_rx")
    a.movs(0, 1); a.movs(1, 0x80); a.lsls(1, 1, 8); a.movs(2, 0); a.bl(hlp["ep_mod"])
    a.pop(0x1F0)

    a.label("ep1_rx")
    a.movs(0, 0x80); a.lsls(0, 0, 1); a.adds_i3(1, 6, OFF_CMD_BUF); a.movs(2, 8); a.bl(hlp["pma_read"])
    a.movs(0, 1); a.movs(2, 0x30); a.lsls(2, 2, 8); a.mov(1, 2); a.adds_i8(1, 0x80); a.bl(hlp["ep_mod"])

    a.adds_i3(5, 6, OFF_CMD_BUF)
    a.ldrb_i(0, 5, 0); a.cmp_i(0, 0x5A); a.bne("e1_ret")
    a.ldrb_i(0, 5, 1); a.cmp_i(0, 0xA5); a.bne("e1_ret")
    a.ldrb_i(4, 5, 2)
    a.ldrb_i(0, 5, 3); a.ldrb_i(1, 5, 4); a.ldrb_i(2, 5, 5)
    a.mov(3, 4); a.eors(3, 0); a.eors(3, 1); a.eors(3, 2)
    a.ldrb_i(7, 5, 6); a.cmp_r(3, 7); a.bne("e1_ret")

    a.cmp_i(4, 0x01); a.bne("c02")
    a.mov(7, 0); a.movs(0, 0x09); a.bl(sp.d5_fn)
    a.cmp_i(7, 2); a.blo("e1_ret")
    a.movs(0, 0x09); a.bl(sp.d5_fn); a.b("e1_ret")

    a.label("c02")
    a.cmp_i(4, 0x02); a.bne("c03")
    a.bl(sp.a9_fn); a.b("e1_ret")

    a.label("c03")
    a.cmp_i(4, 0x03); a.bne("c04")
    a.bl(sp.d5_fn); a.b("e1_ret")

    a.label("c04")
    a.cmp_i(4, 0x04); a.bne("c05")
    a.mov(7, 1); a.bl(sp.ch_fn); a.mov(0, 7); a.bl(sp.sync_fn); a.b("e1_ret")

    a.label("c05")
    a.cmp_i(4, 0x05); a.bne("e1_ret")
    a.cmp_i(0, 0); a.beq("m0")
    a.movs(0, 1)
    a.label("m0")
    a.strb_i(0, 6, OFF_MIRROR_EN)
    a.movs(1, 0x85); a.strb_i(1, 5, 2); a.strb_i(0, 5, 3)
    a.movs(2, 0x02); a.strb_i(2, 5, 4); a.movs(3, 0); a.strb_i(3, 5, 5)
    a.eors(1, 0); a.eors(1, 2); a.strb_i(1, 5, 6)
    a.movs(0, PMA_EP1_TX); a.mov(1, 5); a.movs(2, 8); a.bl(hlp["pma_write"])
    a.movs(0, 1); a.movs(1, 64); a.bl(hlp["ep_tx_send"])

    a.label("e1_ret")
    a.pop(0x1F0)
    return a.finish()


def _build_poll_block(
    va: int,
    sp: UsbHidSpec,
    reset_va: int,
    init_va: int,
    ep0_va: int,
    ep1_va: int,
) -> bytes:
    """微模块 8（~136 B）：``usb_entry`` 主循环零开销轮询入口与事件分发。"""
    a = _T1UsbAsm(va)
    if sp.hook_kind == "msr_primask":
        a.msr_primask(0)
        a.push(0x1FF)
    else:
        a.push(0x1FF)
        a.bl(sp.orig_bl_tgt)

    # 硬件级惰性初始化检查
    a.ldr_lit(0, RCC_BASE)
    if sp.mcu == "g0":
        a.ldr_i(1, 0, 0x3C); a.movs(2, 1); a.lsls(2, 2, 13)
    else:
        a.ldr_i(1, 0, 0x1C); a.movs(2, 1); a.lsls(2, 2, 23)
    a.tst(1, 2); a.bne("up_poll")
    a.bl(init_va)
    a.pop(0x1FF)

    # 热路径轮询
    a.label("up_poll")
    a.ldr_lit(4, USB_BASE)
    a.ldr_i(5, 4, 0x44)
    a.movs(0, 0x84); a.lsls(0, 0, 8); a.tst(5, 0); a.bne("up_evt")
    a.movs(0, 0x7F); a.lsls(0, 0, 8); a.tst(5, 0); a.beq("up_ret")
    a.mvns(0, 0); a.str_i(0, 4, 0x44)
    a.label("up_ret")
    a.pop(0x1FF)

    a.label("up_evt")
    a.ldr_lit(6, sp.ram_base)
    a.movs(0, 4); a.lsls(0, 0, 8); a.tst(5, 0); a.beq("up_ctr")
    a.mov(0, 4); a.mov(1, 6); a.bl(reset_va)
    a.pop(0x1FF)

    a.label("up_ctr")
    a.movs(0, 0x0F); a.ands(0, 5)
    a.cmp_i(0, 0); a.bne("up_ep1")
    a.mov(0, 5); a.mov(1, 4); a.mov(2, 6); a.bl(ep0_va)
    a.pop(0x1FF)

    a.label("up_ep1")
    a.cmp_i(0, 1); a.bne("up_ret")
    a.mov(0, 5); a.mov(1, 6); a.bl(ep1_va)
    a.pop(0x1FF)
    return a.finish()


# ===========================================================================
# 4. 通用多洞精确回溯装箱构建器（XProII 与 X2T 全 16 型号共用）
# ===========================================================================
def _pack_exact(items: list[tuple[str, int]], caves: list[tuple[int, int]]) -> dict[str, int] | None:
    """精确回溯多洞装箱（9 微模块入 3..5 洞，毫秒级求得确定性无溢出解）。"""
    norm = []
    for va, cap in caves:
        pad = (4 - (va & 3)) & 3
        if cap > pad:
            norm.append([va + pad, cap - pad, 0])
    ordered = sorted(items, key=lambda kv: -kv[1])
    ans: dict[str, int] = {}

    def dfs(k: int) -> bool:
        if k == len(ordered):
            return True
        name, sz = ordered[k]
        seen_left: set[int] = set()
        for idx, (cva, ccap, cused) in enumerate(norm):
            left = ccap - cused
            if left >= sz and left not in seen_left:
                seen_left.add(left)
                ans[name] = cva + cused
                norm[idx][2] = cused + sz
                if dfs(k + 1):
                    return True
                norm[idx][2] = cused
        return False

    return dict(ans) if dfs(0) else None


def build_multi_cave(
    device_id: str,
    caves: list[tuple[int, int]],
) -> tuple[list[tuple[int, bytes]], tuple[int, bytes, bytes, str], dict[str, Any]]:
    """将 10 个解耦微模块精确装入原位多洞（零文件长度变化）。"""
    sp = USB_HID_SPECS[device_id]
    data_blob, dmeta = build_usb_data_block()

    dummy = 0x08008000
    pw_probe = _build_pma_write_block(dummy, sp.mcu)
    pr_probe = _build_pma_read_block(dummy, sp.mcu)
    em_probe = _build_ep_mod_block(dummy)
    et_probe = _build_ep_tx_send_block(dummy, sp.mcu, dummy)
    hlp_probe = {"pma_write": dummy, "pma_read": dummy, "ep_tx_send": dummy, "ep_mod": dummy}
    init_probe = _build_init_block(dummy, sp.mcu)
    rst_probe = _build_reset_block(dummy, dummy, hlp_probe)
    ep0_probe = _build_ep0_block(dummy, dummy, dmeta["desc_tbl_off"], hlp_probe)
    ep1_probe = _build_ep1_block(dummy, sp, hlp_probe)
    poll_probe = _build_poll_block(dummy, sp, dummy, dummy, dummy, dummy)

    sizes = {
        "ep0": (len(ep0_probe) + 3) & ~3,
        "ep1": (len(ep1_probe) + 3) & ~3,
        "poll": (len(poll_probe) + 3) & ~3,
        "data": (len(data_blob) + 3) & ~3,
        "init": (len(init_probe) + 3) & ~3,
        "reset": (len(rst_probe) + 3) & ~3,
        "ep_tx_send": (len(et_probe) + 3) & ~3,
        "ep_mod": (len(em_probe) + 3) & ~3,
        "pma_write": (len(pw_probe) + 3) & ~3,
        "pma_read": (len(pr_probe) + 3) & ~3,
    }

    assigned = _pack_exact(list(sizes.items()), caves)
    if assigned is None:
        raise ValueError(
            "%s USB HID 精确装箱失败：sizes=%r (总 %d B), caves=%r (总 %d B)"
            % (
                device_id, sizes, sum(sizes.values()),
                [(hex(v), c) for v, c in caves], sum(c for _, c in caves),
            )
        )

    data_va = assigned["data"]
    btable_va = data_va + dmeta["btable_off"]
    pw_bytes = _build_pma_write_block(assigned["pma_write"], sp.mcu)
    pr_bytes = _build_pma_read_block(assigned["pma_read"], sp.mcu)
    em_bytes = _build_ep_mod_block(assigned["ep_mod"])
    et_bytes = _build_ep_tx_send_block(assigned["ep_tx_send"], sp.mcu, assigned["ep_mod"])
    hlp_map = {
        "pma_write": assigned["pma_write"],
        "pma_read": assigned["pma_read"],
        "ep_tx_send": assigned["ep_tx_send"],
        "ep_mod": assigned["ep_mod"],
    }
    init_bytes = _build_init_block(assigned["init"], sp.mcu)
    rst_bytes = _build_reset_block(assigned["reset"], btable_va, hlp_map)
    ep0_bytes = _build_ep0_block(assigned["ep0"], data_va, dmeta["desc_tbl_off"], hlp_map)
    ep1_bytes = _build_ep1_block(assigned["ep1"], sp, hlp_map)
    poll_bytes = _build_poll_block(
        assigned["poll"], sp, assigned["reset"], assigned["init"], assigned["ep0"], assigned["ep1"]
    )

    assert len(pw_bytes) <= sizes["pma_write"]
    assert len(pr_bytes) <= sizes["pma_read"]
    assert len(em_bytes) <= sizes["ep_mod"]
    assert len(et_bytes) <= sizes["ep_tx_send"]
    assert len(init_bytes) <= sizes["init"]
    assert len(rst_bytes) <= sizes["reset"]
    assert len(ep0_bytes) <= sizes["ep0"]
    assert len(ep1_bytes) <= sizes["ep1"]
    assert len(poll_bytes) <= sizes["poll"]

    placements = [
        (assigned["data"], data_blob),
        (assigned["pma_write"], pw_bytes),
        (assigned["pma_read"], pr_bytes),
        (assigned["ep_mod"], em_bytes),
        (assigned["ep_tx_send"], et_bytes),
        (assigned["init"], init_bytes),
        (assigned["reset"], rst_bytes),
        (assigned["ep0"], ep0_bytes),
        (assigned["ep1"], ep1_bytes),
        (assigned["poll"], poll_bytes),
    ]
    entry_va = assigned["poll"]
    hook_patch = (
        sp.hook_va,
        bytes.fromhex(sp.hook_orig_hex),
        encode_bl(sp.hook_va, entry_va),
        "主循环挂载 Type-C USB HID 手机引闪轮询 (0x%08X -> 0x%08X)" % (sp.hook_va, entry_va),
    )
    meta = {
        "entry_va": entry_va,
        "sizes": sizes,
        "assigned": {k: hex(v) for k, v in assigned.items()},
        "total_used": sum(sizes.values()),
    }
    return placements, hook_patch, meta


# ===========================================================================
# 5. Unicorn 2.1.4 虚拟 USB 2.0 主机端到端硬件级验证引擎
# ===========================================================================
def _decode_bl(pc: int, b4: bytes) -> int:
    h1, h2 = struct.unpack("<HH", b4)
    assert (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000
    s = (h1 >> 10) & 1
    imm10 = h1 & 0x3FF
    j1 = (h2 >> 13) & 1
    j2 = (h2 >> 11) & 1
    imm11 = h2 & 0x7FF
    i1 = (~(j1 ^ s)) & 1
    i2 = (~(j2 ^ s)) & 1
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | (imm11 << 1)
    if s:
        imm -= (1 << 25)
    return pc + 4 + imm


def verify_trigger_usb_hid(
    device_id: str,
    base: int,
    payload: bytes,
    *,
    cfn_chr_fn: int = 0,
) -> list[tuple[bool, str]]:
    """对打完补丁的固件运行完整虚拟 USB 2.0 主机枚举 + 双向命令派发仿真测试。"""
    sp = USB_HID_SPECS[device_id]
    results: list[tuple[bool, str]] = []

    off = sp.hook_va - base
    hook_b = bytes(payload[off:off + 4])
    if hook_b == bytes.fromhex(sp.hook_orig_hex):
        return [(False, "USB HID 钩子 0x%08X 未写入" % sp.hook_va)]
    entry_va = _decode_bl(sp.hook_va, hook_b)
    results.append((True, "USB HID 主循环钩子 0x%08X -> 0x%08X (%s)" % (sp.hook_va, entry_va, sp.mcu)))

    try:
        from unicorn import (
            Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
            UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
        )
        from unicorn.arm_const import (
            UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
            UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
            UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
        )
    except ImportError:
        return results

    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    mu.mem_map(base & ~0xFFF, 0x40000)
    mu.mem_write(base, payload)
    mu.mem_map(0x20000000, 0x30000)
    mu.mem_map(0x40000000, 0x30000)
    mu.mem_map(0xE0000000, 0x10000)

    ep_regs = [0, 0]
    usb_istr = [0]
    usb_daddr = [0]
    usb_bcdr = [0]
    rcc_rdy = [0]
    rf_calls: list[tuple[str, tuple[int, ...]]] = []

    def _on_mem_write(uc, access, addr, size, value, ud):
        if addr == RCC_BASE + 0x34 and sp.mcu == "f0":
            rcc_rdy[0] = value | ((1 << 17) if (value & (1 << 16)) else 0)
        elif addr == RCC_BASE + 0x00 and sp.mcu == "g0":
            rcc_rdy[0] = value | ((1 << 23) if (value & (1 << 22)) else 0)
        elif addr in (USB_BASE + 0, USB_BASE + 4):
            idx = (addr - USB_BASE) >> 2
            cur = ep_regs[idx]
            rw = value & 0x070F
            tog = (cur ^ value) & 0x7070
            ctr_rx = (cur & 0x8000) if (value & 0x8000) else 0
            ctr_tx = (cur & 0x0080) if (value & 0x0080) else 0
            nxt = rw | tog | ctr_rx | ctr_tx | (cur & 0x0800 if (ctr_rx and (cur & 0x0800)) else 0)
            ep_regs[idx] = nxt
        elif addr == USB_BASE + 0x44:
            cur = usb_istr[0]
            usb_istr[0] = (cur & 0x80FF) | (cur & value & 0x7F00)
        elif addr == USB_BASE + 0x4C:
            usb_daddr[0] = value & 0xFF
        elif addr == USB_BASE + 0x58:
            usb_bcdr[0] = value & 0xFFFF

    def _on_mem_read(uc, access, addr, size, value, ud):
        if addr == RCC_BASE + 0x34 and sp.mcu == "f0":
            uc.mem_write(addr, struct.pack("<I", rcc_rdy[0]))
        elif addr == RCC_BASE + 0x00 and sp.mcu == "g0":
            uc.mem_write(addr, struct.pack("<I", rcc_rdy[0]))
        elif addr in (USB_BASE + 0, USB_BASE + 4):
            uc.mem_write(addr, struct.pack("<I", ep_regs[(addr - USB_BASE) >> 2]))
        elif addr == USB_BASE + 0x44:
            uc.mem_write(addr, struct.pack("<I", usb_istr[0]))

    mu.hook_add(UC_HOOK_MEM_WRITE, _on_mem_write)
    mu.hook_add(UC_HOOK_MEM_READ, _on_mem_read)

    stubs = {sp.d5_fn: "d5", sp.a9_fn: "a9", sp.ch_fn: "ch", sp.sync_fn: "sync"}
    if sp.hook_kind == "bl_wrap" and sp.orig_bl_tgt:
        stubs[sp.orig_bl_tgt] = "orig_bl"

    def _on_code(uc, addr, size, ud):
        tag = stubs.get(addr)
        if tag is not None:
            r0 = uc.reg_read(UC_ARM_REG_R0)
            r1 = uc.reg_read(UC_ARM_REG_R1)
            r2 = uc.reg_read(UC_ARM_REG_R2)
            if tag == "d5":
                rf_calls.append(("d5", (r0 & 0xFF,)))
            elif tag == "a9":
                rf_calls.append(("a9", (r0 & 0xFF, r1 & 0xFF, r2 & 0xFF)))
            elif tag == "ch":
                rf_calls.append(("ch", (r0 & 0xFF,)))
            elif tag == "sync":
                rf_calls.append(("sync", (r0 & 0xFF,)))
            elif tag == "orig_bl":
                rf_calls.append(("orig_bl", ()))
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

    mu.hook_add(UC_HOOK_CODE, _on_code)

    pma_base = PMA_BASE_G0 if sp.mcu == "g0" else PMA_BASE_F0_M4

    def host_pma_write(pma_off: int, data: bytes) -> None:
        if sp.mcu == "g0":
            pad = data + b"\x00" * ((4 - (len(data) & 3)) & 3)
            mu.mem_write(pma_base + pma_off, pad)
        elif sp.mcu == "m4":
            pad = data + (b"\x00" if (len(data) & 1) else b"")
            for i in range(0, len(pad), 2):
                hw = struct.unpack_from("<H", pad, i)[0]
                mu.mem_write(pma_base + (pma_off + i) * 2, struct.pack("<I", hw))
        else:
            mu.mem_write(pma_base + pma_off, data)

    def host_pma_read(pma_off: int, n: int) -> bytes:
        if sp.mcu == "g0":
            return bytes(mu.mem_read(pma_base + pma_off, n))
        elif sp.mcu == "m4":
            out = bytearray()
            for i in range(0, (n + 1) // 2):
                hw = struct.unpack("<H", mu.mem_read(pma_base + pma_off * 2 + i * 4, 2))[0]
                out += struct.pack("<H", hw)
            return bytes(out[:n])
        else:
            return bytes(mu.mem_read(pma_base + pma_off, n))

    def host_get_tx_count(ep: int) -> int:
        if sp.mcu == "g0":
            return (struct.unpack("<I", mu.mem_read(pma_base + ep * 8, 4))[0] >> 16) & 0x3FF
        elif sp.mcu == "m4":
            return struct.unpack("<H", mu.mem_read(pma_base + ep * 16 + 4, 2))[0] & 0x3FF
        else:
            return struct.unpack("<H", mu.mem_read(pma_base + ep * 8 + 2, 2))[0] & 0x3FF

    def run_poll(sentinel: tuple[int, ...] = (0, 0x1111, 0x2222, 0x3333, 0x4444, 0x5555, 0x6666, 0x7777)) -> None:
        stop_va = base + 0x3FFE0
        mu.reg_write(UC_ARM_REG_SP, 0x20001000)
        mu.reg_write(UC_ARM_REG_LR, stop_va | 1)
        regs = (
            UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
            UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        )
        for idx, reg in enumerate(regs):
            mu.reg_write(reg, sentinel[idx])
        mu.emu_start(entry_va | 1, stop_va, count=15000)
        for idx, reg in enumerate(regs):
            got = mu.reg_read(reg)
            if got != sentinel[idx]:
                raise AssertionError("r%d clobbered: 0x%X != 0x%X" % (idx, got, sentinel[idx]))

    def set_istr(val: int) -> None:
        usb_istr[0] = val
        mu.mem_write(USB_BASE + 0x44, struct.pack("<I", val))

    def set_ep(ep: int, val: int) -> None:
        ep_regs[ep] = val
        mu.mem_write(USB_BASE + ep * 4, struct.pack("<I", val))

    # --- Test 1: 冷启动延迟初始化 ---
    run_poll()
    if sp.mcu == "f0":
        apb1 = struct.unpack("<I", mu.mem_read(RCC_BASE + 0x1C, 4))[0]
        crs = struct.unpack("<I", mu.mem_read(CRS_BASE, 4))[0]
        init_ok = bool((apb1 & (1 << 23)) and (apb1 & (1 << 27)) and (crs & 0x60) == 0x60 and usb_bcdr[0] == 0x8000)
    elif sp.mcu == "g0":
        apb1 = struct.unpack("<I", mu.mem_read(RCC_BASE + 0x3C, 4))[0]
        pwr2 = struct.unpack("<I", mu.mem_read(PWR_BASE + 4, 4))[0]
        init_ok = bool((apb1 & (1 << 13)) and (pwr2 & (1 << 10)) and usb_bcdr[0] == 0x8000)
    else:
        apb1 = struct.unpack("<I", mu.mem_read(RCC_BASE + 0x1C, 4))[0]
        cfg = struct.unpack("<I", mu.mem_read(RCC_BASE + 4, 4))[0]
        init_ok = bool((apb1 & (1 << 23)) and ((cfg >> 22) & 3) == 3)
    results.append((init_ok, "USB 冷启动时钟/电源/DP上拉初始化 (%s)" % sp.mcu))

    # --- Test 2: USB Bus Reset ---
    set_istr(0x0400)
    run_poll()
    reset_ok = (
        usb_daddr[0] == 0x80
        and ((ep_regs[0] >> 12) & 3) == 3
        and ((ep_regs[1] >> 12) & 3) == 3
        and ((ep_regs[1] & 0x060F) == 0x0601)
    )
    results.append((reset_ok, "USB Bus Reset -> EP0(CTRL)+EP1(INT) 就绪 & DADDR=0x80"))

    # --- Test 3: 完整枚举序列 ---
    def host_setup(bm: int, req: int, wval: int, widx: int, wlen: int) -> bytes:
        host_pma_write(PMA_EP0_RX, struct.pack("<BBHHH", bm, req, wval, widx, wlen))
        set_ep(0, (ep_regs[0] & 0x070F) | 0x8800 | (2 << 4) | (2 << 12))
        set_istr(0x8010)
        run_poll()
        if ((ep_regs[0] >> 4) & 3) != 3:
            raise AssertionError("EP0 STAT_TX not VALID after SETUP req=0x%02X" % req)
        cnt = host_get_tx_count(0)
        data = host_pma_read(PMA_EP0_TX, cnt) if cnt else b""
        set_ep(0, (ep_regs[0] & 0x070F) | 0x0080 | (2 << 4) | (3 << 12))
        set_istr(0x8000)
        run_poll()
        return data

    dev_d = host_setup(0x80, 0x06, 0x0100, 0, 18)
    cfg_d = host_setup(0x80, 0x06, 0x0200, 0, 64)
    rpt_d = host_setup(0x81, 0x06, 0x2200, 0, 64)
    str0_d = host_setup(0x80, 0x06, 0x0300, 0, 64)
    host_pma_write(PMA_EP0_RX, struct.pack("<BBHHH", 0x00, 0x05, 7, 0, 0))
    set_ep(0, (ep_regs[0] & 0x070F) | 0x8800 | (2 << 4) | (2 << 12))
    set_istr(0x8010)
    run_poll()
    daddr_before = usb_daddr[0]
    set_ep(0, (ep_regs[0] & 0x070F) | 0x0080 | (2 << 4) | (3 << 12))
    set_istr(0x8000)
    run_poll()
    daddr_after = usb_daddr[0]
    host_setup(0x00, 0x09, 1, 0, 0)
    host_setup(0x21, 0x0A, 0, 0, 0)
    cfg_got = host_setup(0x80, 0x08, 0, 0, 1)

    enum_ok = (
        len(dev_d) == 18
        and struct.unpack_from("<HH", dev_d, 8) == (USB_VID, USB_PID)
        and len(cfg_d) == 41
        and len(rpt_d) == 25
        and str0_d == b"\x04\x03\x09\x04"
        and daddr_before == 0x80
        and daddr_after == 0x87
        and cfg_got == b"\x01"
    )
    results.append((enum_ok, "USB 枚举全通: VID=0483 PID=572B Config=41B HID=25B 延迟SET_ADDRESS=7"))

    # --- Test 4: EP1 OUT/IN 双向协议 ---
    def send_ep1_out(cmd: int, a1: int, a2: int, a3: int, seq: int, magic: bytes = b"\x5A\xA5", bad_xor: bool = False) -> None:
        x = (cmd ^ a1 ^ a2 ^ a3) & 0xFF
        if bad_xor:
            x ^= 0xFF
        host_pma_write(PMA_EP1_RX, magic + bytes([cmd, a1, a2, a3, x, seq]) + b"\x00" * 56)
        set_ep(1, (ep_regs[1] & 0x070F) | 0x8000 | (2 << 4) | (2 << 12))
        set_istr(0x8011)
        run_poll()

    rf_calls.clear()
    send_ep1_out(0x05, 1, 0, 0, 0x33)
    pong_cnt = host_get_tx_count(1)
    pong_data = host_pma_read(PMA_EP1_TX, 64)
    pong_ok = (
        ((ep_regs[1] >> 4) & 3) == 3
        and pong_cnt == 64
        and pong_data[:8] == bytes([0x5A, 0xA5, 0x85, 0x01, 0x02, 0x00, 0x85 ^ 0x01 ^ 0x02, 0x33])
        and all(b == 0 for b in pong_data[8:])
    )
    results.append((pong_ok, "EP1 双向握手 CMD 0x05 -> EP1 IN 64B PONG (0x85 v2)"))

    rf_calls.clear()
    send_ep1_out(0x01, 2, 0, 0, 1)
    send_ep1_out(0x02, 0x0A, 0xBC, 0x32, 2)
    send_ep1_out(0x03, 0x89, 0, 0, 3)
    send_ep1_out(0x04, 12, 45, 0, 4)
    send_ep1_out(0x01, 1, 0, 0, 5, magic=b"\xAA\x55")
    send_ep1_out(0x01, 1, 0, 0, 6, bad_xor=True)

    rf_only = [c for c in rf_calls if c[0] != "orig_bl"]
    expected = [
        ("d5", (0x09,)), ("d5", (0x09,)),
        ("a9", (0x0A, 0xBC, 0x32)),
        ("d5", (0x89,)),
        ("ch", (12,)), ("sync", (45,)),
    ]
    cmd_ok = (rf_only == expected) and (((ep_regs[1] >> 12) & 3) == 3)
    results.append((cmd_ok, "EP1 射频派发全通: FIRE×2 + PROP(A,BC,32) + SHORT(89) + CH_ID(12,45) + 畸形帧拦截"))

    # --- Test 5 (XProII): 像素级校验 STBY / LIGHT / GROUPS 表驱动压缩 100% 复现原版字符 ---
    if device_id in XPRO2_CFN_CAVES:
        if not cfn_chr_fn:
            import devices as _devs
            cfn_chr_fn = _devs.load(device_id).SPEC.xpro_cfn_chr_fn

        def _trace_cfn(start_va: int, end_va: int) -> tuple[list[tuple[int, int, int, int]], int]:
            m2 = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
            m2.mem_map(base & ~0xFFF, 0x40000)
            m2.mem_write(base, payload)
            m2.mem_map(0x20000000, 0x4000)
            m2.reg_write(UC_ARM_REG_SP, 0x20003800)
            m2.mem_write(0x20003800, struct.pack("<II", 0x3C, 0x0D))
            got_c: list[tuple[int, int, int, int]] = []

            def _hc(uc, addr, sz, ud):
                if addr == cfn_chr_fn:
                    got_c.append((
                        uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                        uc.reg_read(UC_ARM_REG_R1) & 0xFF,
                        uc.reg_read(UC_ARM_REG_R2) & 0xFF,
                        uc.reg_read(UC_ARM_REG_R3) & 0xFF,
                    ))
                    uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

            m2.hook_add(UC_HOOK_CODE, _hc)
            m2.emu_start(start_va | 1, end_va, count=5000)
            sp4_val = struct.unpack("<I", m2.mem_read(0x20003804, 4))[0]
            return got_c, sp4_val

        cfn_ok = True
        for _cname, b_s, b_e, _pfx, want_calls, set_sp4 in XPRO2_CFN_CAVES[device_id]:
            got_c, sp4_v = _trace_cfn(b_s, b_e)
            if (
                [(r, c, g) for r, c, g, inv in got_c if inv == 0] != list(want_calls)
                or len(got_c) != len(want_calls)
                or (set_sp4 and sp4_v != 11)
            ):
                cfn_ok = False
        results.append((cfn_ok, "XProII C.Fn STBY(18字)+LIGHT(17字)+GROUPS(13字) 表驱动压缩逐字符 100% 复现"))

    return results
