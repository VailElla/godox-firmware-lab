# -*- coding: utf-8 -*-
"""Godox Cortex-M0 (`0x08003000` raw) 闪光灯家族共享私有密钥补丁与验证引擎。

适用于采用相同 CC2500 56 字节同步字设置函数 (`50024 // (id + 1)`) 架构的
Cortex-M0 Thumb-1 原生闪光灯固件（如 AD200 Pro VerA、AD400 Pro、AD1200 Pro、
P2400、TT350P 等）：

1. 私有密钥开关：复用灯端非 CH/ID 的 C.Fn 设置项作为密钥开关（掉电保存），
   原位 56 字节改写 `SYNC_FN`：
       flag = *(uint8_t *)KEY_FLAG_ADDR;
       sync = (flag == KEY_ON_VALUE) ? (KEY ^ (id & 0x7F)) : (50024 / (id + 1));
       WriteReg(4, sync >> 8);
       WriteReg(5, sync & 0xFF);
       return;
   仅改写 CC2500 数字匹配同步字，不触发 SCAL 重校准与延时；官方 CH 与 ID
   功能 100% 保持原厂语义，密钥模式下仍可通过 CH + ID 精准隔离（ID=0 时等于 KEY）。
2. 即时生效 + 读者/静默清零屏蔽：通过 `extra_patches` 打补丁确保切开关即时
   刷新 SYNC1/0，并屏蔽被复用 C.Fn 项的全部功能读者与静默清零。
3. 可选扩展（如 `unlock_512`）：通过 `unlock_512_builder` / `unlock_512_verifier`
   回调按机型精细注入与 Unicorn 实测。

注意：本模块在导入阶段仅使用 Python 标准库（绝不顶层 import unicorn/capstone）。
"""
from __future__ import annotations

import hashlib
import os
import struct
import sys
from dataclasses import dataclass, field, replace
from typing import Callable

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
import common  # noqa: E402

BASE = 0x08003000
ID_NUMERATOR = 50024
SYNC_FN_SIZE = 56
TEST_IDS = (0, 1, 5, 37, 99)

UC_ROM = 0x08000000
UC_ROM_SIZE = 0x40000       # 256 KiB Flash 映射（覆盖 P2400 等大镜像）
UC_RAM = 0x20000000
UC_RAM_SIZE = 0x4000        # 16 KiB SRAM
UC_STACK = 0x20003C00       # 8 字节对齐栈顶（远离全部固件全局区）
UC_SENTINEL = 0x20003F00    # 返回落点（放 `b .`）
UC_PERIPH_BASE = 0x40000000
UC_PERIPH_SIZE = 0x10000000 # STM32F0 外设区映射（防止偶发外设读崩）
MAX_UC_INSNS = 50000


# ==============================================================================
# Thumb-1 编码器 & 极简汇编器（纯标准库）
# ==============================================================================

def t_ldr_pc(rt: int, imm8: int) -> bytes:
    assert 0 <= rt <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x4800 | (rt << 8) | imm8)


def t_adr(rt: int, imm8: int) -> bytes:
    assert 0 <= rt <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0xA000 | (rt << 8) | imm8)


def t_ldrb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
    return struct.pack("<H", 0x7800 | (imm5 << 6) | (rn << 3) | rt)


def t_strb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
    return struct.pack("<H", 0x7000 | (imm5 << 6) | (rn << 3) | rt)


def t_ldrb_reg(rt: int, rn: int, rm: int) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x5C00 | (rm << 6) | (rn << 3) | rt)


def t_strb_reg(rt: int, rn: int, rm: int) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x5400 | (rm << 6) | (rn << 3) | rt)


def t_ldrh_imm(rt: int, rn: int, imm5_bytes: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and imm5_bytes % 2 == 0 and 0 <= imm5_bytes <= 62
    return struct.pack("<H", 0x8800 | ((imm5_bytes >> 1) << 6) | (rn << 3) | rt)


def t_ldrh_reg(rt: int, rn: int, rm: int) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x5A00 | (rm << 6) | (rn << 3) | rt)


def t_ldr_imm(rt: int, rn: int, imm5_bytes: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and imm5_bytes % 4 == 0 and 0 <= imm5_bytes <= 124
    return struct.pack("<H", 0x6800 | ((imm5_bytes >> 2) << 6) | (rn << 3) | rt)


def t_push(reg_mask: int, lr: bool = False) -> bytes:
    assert 0 <= reg_mask <= 0xFF
    return struct.pack("<H", 0xB400 | ((1 if lr else 0) << 8) | reg_mask)


def t_pop(reg_mask: int, pc: bool = False) -> bytes:
    assert 0 <= reg_mask <= 0xFF
    return struct.pack("<H", 0xBC00 | ((1 if pc else 0) << 8) | reg_mask)


def t_bx_lr() -> bytes:
    return struct.pack("<H", 0x4770)


def t_nop() -> bytes:
    return struct.pack("<H", 0xBF00)


def t_cmp_imm(rn: int, imm8: int) -> bytes:
    assert 0 <= rn <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2800 | (rn << 8) | imm8)


def t_cmp_reg(rn: int, rm: int) -> bytes:
    assert 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4280 | (rm << 3) | rn)


def t_movs_imm(rd: int, imm8: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2000 | (rd << 8) | imm8)


def t_mov(rd: int, rm: int) -> bytes:
    assert 0 <= rd <= 15 and 0 <= rm <= 15
    return struct.pack("<H", 0x4600 | ((rd & 8) << 4) | (rm << 3) | (rd & 7))


def t_adds_ri(rd: int, rn: int, imm3: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm3 <= 7
    return struct.pack("<H", 0x1C00 | (imm3 << 6) | (rn << 3) | rd)


def t_subs_ri(rd: int, rn: int, imm3: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm3 <= 7
    return struct.pack("<H", 0x1E00 | (imm3 << 6) | (rn << 3) | rd)


def t_adds_imm8(rdn: int, imm8: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x3000 | (rdn << 8) | imm8)


def t_subs_imm8(rdn: int, imm8: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x3800 | (rdn << 8) | imm8)


def t_adds_reg(rd: int, rn: int, rm: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x1800 | (rm << 6) | (rn << 3) | rd)


def t_subs_reg(rd: int, rn: int, rm: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x1A00 | (rm << 6) | (rn << 3) | rd)


def t_lsls_imm(rd: int, rm: int, imm5: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rm <= 7 and 0 <= imm5 <= 31
    return struct.pack("<H", 0x0000 | (imm5 << 6) | (rm << 3) | rd)


def t_lsrs_imm(rd: int, rm: int, imm5: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rm <= 7 and 1 <= imm5 <= 32
    return struct.pack("<H", 0x0800 | ((imm5 & 31) << 6) | (rm << 3) | rd)


def t_uxtb(rd: int, rm: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0xB2C0 | (rm << 3) | rd)


def t_eors(rdn: int, rm: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4040 | (rm << 3) | rdn)


def t_ands(rdn: int, rm: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4000 | (rm << 3) | rdn)


def t_orrs(rdn: int, rm: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4300 | (rm << 3) | rdn)


def t_bics(rdn: int, rm: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4380 | (rm << 3) | rdn)


def t_mvns(rd: int, rm: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x43C0 | (rm << 3) | rd)


def t_muls(rdm: int, rn: int) -> bytes:
    assert 0 <= rdm <= 7 and 0 <= rn <= 7
    return struct.pack("<H", 0x4340 | (rn << 3) | rdm)


def t_rors(rdn: int, rs: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= rs <= 7
    return struct.pack("<H", 0x41C0 | (rs << 3) | rdn)


def t_add_r_sp(rd: int, imm8_bytes: int = 0) -> bytes:
    assert 0 <= rd <= 7 and imm8_bytes % 4 == 0 and 0 <= imm8_bytes <= 1020
    return struct.pack("<H", 0xA800 | (rd << 8) | (imm8_bytes >> 2))


def t_uxth(rd: int, rm: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0xB280 | (rm << 3) | rd)


def t_ldr_reg(rt: int, rn: int, rm: int) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x5800 | (rm << 6) | (rn << 3) | rt)


def t_str_reg(rt: int, rn: int, rm: int) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x5000 | (rm << 6) | (rn << 3) | rt)


def t_str_imm(rt: int, rn: int, imm5_bytes: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and imm5_bytes % 4 == 0 and 0 <= imm5_bytes <= 124
    return struct.pack("<H", 0x6000 | ((imm5_bytes >> 2) << 6) | (rn << 3) | rt)


def t_strh_imm(rt: int, rn: int, imm5_bytes: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and imm5_bytes % 2 == 0 and 0 <= imm5_bytes <= 62
    return struct.pack("<H", 0x8000 | ((imm5_bytes >> 1) << 6) | (rn << 3) | rt)


def t_str_sp(rt: int, imm8_bytes: int = 0) -> bytes:
    assert 0 <= rt <= 7 and imm8_bytes % 4 == 0 and 0 <= imm8_bytes <= 1020
    return struct.pack("<H", 0x9000 | (rt << 8) | (imm8_bytes >> 2))


def t_ldr_sp(rt: int, imm8_bytes: int = 0) -> bytes:
    assert 0 <= rt <= 7 and imm8_bytes % 4 == 0 and 0 <= imm8_bytes <= 1020
    return struct.pack("<H", 0x9800 | (rt << 8) | (imm8_bytes >> 2))


def t_add_sp(imm7_bytes: int) -> bytes:
    assert imm7_bytes % 4 == 0 and 0 <= imm7_bytes <= 508
    return struct.pack("<H", 0xB000 | (imm7_bytes >> 2))


def t_sub_sp(imm7_bytes: int) -> bytes:
    assert imm7_bytes % 4 == 0 and 0 <= imm7_bytes <= 508
    return struct.pack("<H", 0xB080 | (imm7_bytes >> 2))


def t_b_cond(cond: int, addr: int, target: int) -> bytes:
    delta = target - (addr + 4)
    assert delta % 2 == 0 and -256 <= delta <= 254, (hex(addr), hex(target), delta)
    imm8 = (delta // 2) & 0xFF
    return struct.pack("<H", 0xD000 | ((cond & 0xF) << 8) | imm8)


def t_b(addr: int, target: int) -> bytes:
    delta = target - (addr + 4)
    assert delta % 2 == 0 and -2048 <= delta <= 2046, (hex(addr), hex(target), delta)
    imm11 = (delta // 2) & 0x7FF
    return struct.pack("<H", 0xE000 | imm11)


def t_bl(addr: int, target: int) -> bytes:
    """Thumb BL T1 编码（±4 MB，Cortex-M0 支持）。"""
    off = target - (addr + 4)
    assert -0x400000 <= off <= 0x3FFFFE and off % 2 == 0, (hex(addr), hex(target))
    s = 1 if off < 0 else 0
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = i1 if s else ((~i1) & 1)
    j2 = i2 if s else ((~i2) & 1)
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0xD000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


_COND_CODES = {
    "beq": 0x0, "bne": 0x1, "bhs": 0x2, "bcs": 0x2, "blo": 0x3, "bcc": 0x3,
    "bmi": 0x4, "bpl": 0x5, "bhi": 0x8, "bls": 0x9, "bge": 0xA, "blt": 0xB,
    "bgt": 0xC, "ble": 0xD,
}


class Asm:
    """极简 Thumb-1 汇编器，支持局部标签、条件/无条件跳转、PC 相对字面量与 BL。"""

    def __init__(self, base: int):
        self.base = base
        self.code = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, str, object]] = []

    def here(self) -> int:
        return self.base + len(self.code)

    def label(self, name: str) -> None:
        self.labels[name] = self.here()

    def emit(self, b: bytes) -> None:
        self.code += b

    def align4(self, pad: bytes = b"\x00\x00") -> None:
        while self.here() % 4 != 0:
            self.code += pad[: min(len(pad), 4 - (self.here() % 4))]

    def word(self, val: int) -> None:
        assert self.here() % 4 == 0, f"word unaligned @ 0x{self.here():08X}"
        self.code += struct.pack("<I", val & 0xFFFFFFFF)

    def branch(self, kind: str, target: str | int) -> None:
        self.fixups.append((len(self.code), kind, target))
        self.emit(b"\x00\x00")

    def ldr_pc(self, rt: int, target: str | int) -> None:
        self.fixups.append((len(self.code), f"ldr_pc:{rt}", target))
        self.emit(b"\x00\x00")

    def adr_pc(self, rt: int, target: str | int) -> None:
        self.fixups.append((len(self.code), f"adr_pc:{rt}", target))
        self.emit(b"\x00\x00")

    def bl(self, target: str | int) -> None:
        if isinstance(target, int):
            self.emit(t_bl(self.here(), target))
        else:
            self.fixups.append((len(self.code), "bl", target))
            self.emit(b"\x00\x00\x00\x00")

    def finish(self) -> bytes:
        out = bytearray(self.code)
        for off, kind, target in self.fixups:
            addr = self.base + off
            taddr = self.labels[target] if isinstance(target, str) else target
            if kind == "b":
                out[off:off + 2] = t_b(addr, taddr)
            elif kind in _COND_CODES:
                out[off:off + 2] = t_b_cond(_COND_CODES[kind], addr, taddr)
            elif kind == "bl":
                out[off:off + 4] = t_bl(addr, taddr)
            elif kind.startswith("ldr_pc:") or kind.startswith("adr_pc:"):
                rt = int(kind.split(":")[1])
                pc = (addr + 4) & ~3
                assert taddr % 4 == 0 and taddr >= pc, (hex(addr), hex(taddr))
                imm8 = (taddr - pc) // 4
                assert 0 <= imm8 <= 0xFF, (hex(addr), hex(taddr), imm8)
                out[off:off + 2] = t_ldr_pc(rt, imm8) if kind[0] == "l" else t_adr(rt, imm8)
            else:
                raise AssertionError(f"unsupported fixup kind {kind!r}")
        return bytes(out)


# ==============================================================================
# 设备规格数据结构
# ==============================================================================

@dataclass(frozen=True)
class CfnHandlerSpec:
    """C.Fn 增减处理函数 Unicorn 真机实测配置。"""
    dec_entry: int
    inc_entry: int
    ui_base: int
    off_open: int
    off_edit: int
    off_item: int
    stubs: tuple[int, ...]
    init_ram: tuple[tuple[int, bytes], ...] = ()


@dataclass(frozen=True)
class MxGpioCompactSpec:
    """STM32CubeMX `MX_GPIO_Init()` 紧凑表驱动重构规格（释放 200..400 B 连续代码洞，Unicorn 逐调用等价验证）。"""
    fn_addr: int
    fn_size: int
    ahbenr_mask: int
    write_pin_fn: int
    gpio_init_fn: int
    nvic_set_prio_fn: int
    nvic_enable_fn: int
    write_pins: tuple[tuple[int, int, int], ...]
    gpio_inits: tuple[tuple[int, int, int, int, int], ...]
    nvic_irqs: tuple[int, ...]


@dataclass(frozen=True)
class AntiReplaySpec:
    """CC2500 三层抗重放（12B SPECK-64/128 滚动码 + 32-bit MAC + 白化 + 频偏 + 封堵 0x1A/PKTLEN=1）规格。"""
    cc_init_fn: int
    read_fifo_fn: int
    spi_read_byte_fn: int
    spi_xfer_byte_fn: int
    set_ch_fn: int
    freq_tbl_addr: int
    ch_addr: int
    id_addr: int
    state_addr: int
    rx_fifo_bl_addr: int
    rx_1a_addr: int
    rx_1a_orig: bytes
    rx_1a_reg: int
    pktlen_write_sites: tuple[int, ...]
    aux_cave_addr: int
    aux_cave_size: int
    rx_1a_sets_r6_zero: bool = False
    p2400_ch20_freq: bool = False
    mx_gpio_compact: MxGpioCompactSpec | None = None
    init_regs_47: bytes = b""  # 空串默认使用 _CC2500_INIT_REGS_47；TT350P 传入原厂 47B (0x1E=0x87,0x1F=0x6B)
    # 可选主控发射端 12B SPECK 封包（如 TT350P Master TX）
    write_fifo_fn: int = 0
    tx_send4_bl_addr: int = 0
    tx_send2_bl_addr: int = 0
    tx_send4_delay_addr: int = 0
    tx_send2_delay_addr: int = 0
    tx_cave_addr: int = 0
    tx_cave_size: int = 0
    tx_buf_addr: int = 0x200001F3
    tx_send4_entry: int = 0
    tx_send2_entry: int = 0
    tx_extra_stubs: tuple[int, ...] = ()


@dataclass(frozen=True)
class Cm0FlashSpec:
    """单台 CM0 闪光灯完整逆向与补丁规格。"""
    device: dict
    image_size: int
    sync_fn: int
    orig_sync_fn: bytes
    div_helper: int
    write_reg: int
    write_cmd: int
    delay_us: int
    key_flag_addr: int
    key_on_value: int
    key_off_values: tuple[int, ...]
    settings_base: int
    cfn_switch_idx: int
    cfn_id_idx: int
    extra_patches: tuple[tuple[int, bytes, bytes, str], ...]
    cfn_handlers: CfnHandlerSpec
    reader_verify: Callable[[bytes, bytes | None], list[tuple[bool, str]]] | None = None
    unlock_512_builder: Callable[[bytes], list[tuple[int, bytes, bytes, str]]] | None = None
    unlock_512_verifier: Callable[[bytes, bytes | None], list[tuple[bool, str]]] | None = None
    options_builder: Callable[[bytes, dict], list[tuple[int, bytes, bytes, str]]] | None = None
    options_verifier: Callable[[bytes, bytes | None, dict], list[tuple[bool, str]]] | None = None
    anti_replay: AntiReplaySpec | None = None
    base: int = BASE


def stock_cfn_options(*, default: bool) -> list[dict]:
    """仅供已确认 vec[4] 原值为零的两款 G3 改版主板使用。"""
    return [
        {
            "id": "stock_cfn", "type": "bool", "default": default,
            "label": "保留原厂设置页和参数表（固定无线模式）",
            "description": "不增加机内 KEY 菜单，保留原厂版本显示。勾选抗重放固定为 AR，取消则固定为 ON。"
                           "收发两端需同模式和密钥，恢复公开通信需刷回原厂或改用带 KEY 菜单的版本。",
            "filename_tag": {True: "stockcfn", False: "keymenu"},
        },
        {
            **antireplay.ANTI_REPLAY_OPTION,
            "label": "抗重放保护（AR）",
            "description": "保留原厂设置页时，勾选固定为 AR，取消固定为普通私有 KEY。"
                           "使用扩展菜单时，勾选会在 OFF / ON 以外增加 AR 选项。",
        },
    ]


def with_stock_cfn(spec: Cm0FlashSpec, opts: dict, *, radio_patches=()) -> Cm0FlashSpec:
    """完全排除菜单、参数保存、复位与显示补丁。所有射频入口读同一个只读模式字节。"""
    if not opts["stock_cfn"]:
        return spec
    mode = 2 if opts["anti_replay"] else 1
    flag = spec.base + 0x10  # Cortex-M0 保留向量 vec[4]，两款原扩展菜单都在这里放代码或字形
    return replace(
        spec, key_flag_addr=flag,
        extra_patches=((flag, b"\x00", bytes([mode]), "原厂设置页，固定 KEY=" + ("AR" if mode == 2 else "ON")),
                       *radio_patches),
        options_builder=None, options_verifier=None,
    )


def _repo_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def resolve_image(spec: Cm0FlashSpec) -> str:
    return common.resolve_repo_path(spec.device["image"], fallback_root=_repo_root())


def _hex(b: bytes) -> str:
    return b.hex(" ")


# ==============================================================================
# 56 字节同步字替换函数构建器（支持 ON_VALUE == 1 或 2，以及 3 态抗重放模式）
# ==============================================================================

_CC2500_INIT_REGS_47 = bytes.fromhex(
    "292e0601c368040000000007005ccec41d3b7322f8000730"
    "081d1cc700b26b87f8b610ea0a00114100597f3f88310b"
)
assert len(_CC2500_INIT_REGS_47) == 47


def build_sync_function(
    spec: Cm0FlashSpec,
    key: int,
    ar_sync_tail: int | None = None,
) -> bytes:
    """生成 56 字节原位替换 SYNC_FN（44 B Thumb-1 代码 + KEY/FLAG/50024 字面量）。

    当 `ar_sync_tail` 不为 None（抗重放启用）时：
    - `flag in {1, 2}`（1=ON, 2=抗重放/AR）均写入 `KEY ^ ID`；`flag == 0` 或非法值 `9` 回退 `50024/(ID+1)`；
    - 末尾以 2 字节 `b ar_sync_tail` 尾跳至 `SetChannel` 内的物理层切换尾桩，
      `flag==2` 时即时启用 `PKTCTRL0=0x40 / PKTLEN=12 / FREQ+delta / SCAL`，
      `flag==0/1` 且未处于 AR 态时零 SCAL 零延时直返！
    """
    sync_fn = spec.sync_fn
    key_lit = sync_fn + 0x2C
    flag_lit = sync_fn + 0x30
    orig_lit = sync_fn + 0x34

    a = Asm(sync_fn)
    if ar_sync_tail is None:
        a.emit(t_push(1 << 4, lr=True))                # +00 push {r4, lr}
        a.ldr_pc(3, flag_lit)                          # +02 ldr  r3, =KEY_FLAG_ADDR
        a.emit(t_ldrb_imm(3, 3, 0))                    # +04 ldrb r3, [r3]
        a.emit(t_cmp_imm(3, spec.key_on_value))        # +06 cmp  r3, #KEY_ON_VALUE
        a.branch("beq", "key_branch")                  # +08 beq  key_branch
        a.emit(t_adds_ri(1, 0, 1))                     # +0A adds r1, r0, #1
        a.ldr_pc(0, orig_lit)                          # +0C ldr  r0, =50024
        a.bl(spec.div_helper)                          # +0E bl   __aeabi_uidiv
        a.branch("b", "write_sync")                    # +12 b    write_sync
        a.label("key_branch")                          # +14
        a.ldr_pc(2, key_lit)                           # +14 ldr  r2, =KEY
        a.emit(t_eors(0, 2))                           # +16 eors r0, r2 (KEY ^ ID)
        a.label("write_sync")                          # +18
        a.emit(t_mov(4, 0))                            # +18 mov  r4, r0
        a.emit(t_lsrs_imm(1, 0, 8))                    # +1A lsrs r1, r0, #8
        a.emit(t_movs_imm(0, 4))                       # +1C movs r0, #4 (SYNC1)
        a.bl(spec.write_reg)                           # +1E bl   WriteReg
        a.emit(t_uxtb(1, 4))                           # +22 uxtb r1, r4
        a.emit(t_movs_imm(0, 5))                       # +24 movs r0, #5 (SYNC0)
        a.bl(spec.write_reg)                           # +26 bl   WriteReg
        a.emit(t_pop(1 << 4, pc=True))                 # +2A pop  {r4, pc}
    else:
        assert spec.key_on_value == 1, "抗重放 3 态模式要求 key_on_value == 1 (0=OFF, 1=ON, 2=AR)"
        a.emit(t_push(1 << 4, lr=True))                # +00 push {r4, lr}
        a.ldr_pc(3, flag_lit)                          # +02 ldr  r3, =KEY_FLAG_ADDR
        a.emit(t_ldrb_imm(3, 3, 0))                    # +04 ldrb r3, [r3]
        a.emit(t_subs_imm8(3, 1))                      # +06 subs r3, #1 (1->0, 2->1, 0->-1, 9->8)
        a.emit(t_lsrs_imm(3, 3, 1))                    # +08 lsrs r3, r3, #1 (Z=1 iff flag in {1,2})
        a.branch("beq", "key_branch")                  # +0A beq  key_branch
        a.emit(t_adds_ri(1, 0, 1))                     # +0C adds r1, r0, #1
        a.ldr_pc(0, orig_lit)                          # +0E ldr  r0, =50024
        a.bl(spec.div_helper)                          # +10 bl   __aeabi_uidiv
        a.branch("b", "write_sync")                    # +14 b    write_sync
        a.label("key_branch")                          # +16
        a.ldr_pc(2, key_lit)                           # +16 ldr  r2, =KEY
        a.emit(t_eors(0, 2))                           # +18 eors r0, r2 (KEY ^ ID)
        a.label("write_sync")                          # +1A
        a.emit(t_mov(4, 0))                            # +1A mov  r4, r0
        a.emit(t_lsrs_imm(1, 0, 8))                    # +1C lsrs r1, r0, #8
        a.emit(t_movs_imm(0, 4))                       # +1E movs r0, #4 (SYNC1)
        a.bl(spec.write_reg)                           # +20 bl   WriteReg
        a.emit(t_uxtb(1, 4))                           # +24 uxtb r1, r4
        a.emit(t_movs_imm(0, 5))                       # +26 movs r0, #5 (SYNC0)
        a.branch("b", ar_sync_tail)                    # +28 b    ar_sync_tail (完成 WriteReg(5) + PHY 同步)
        a.emit(t_nop())                                # +2A pad
    code = a.finish()
    assert len(code) == 0x2C, len(code)
    lits = struct.pack("<III", key, spec.key_flag_addr, ID_NUMERATOR)
    blob = code + lits
    assert len(blob) == SYNC_FN_SIZE
    return blob


# ==============================================================================
# 共享 STM32CubeMX MX_GPIO_Init 紧凑重构 & CC2500 三层抗重放补丁构建器
# ==============================================================================

def _build_mx_gpio_compact_code(g: MxGpioCompactSpec) -> bytes:
    """将冗长 MX_GPIO_Init() 压缩为 100% 等价的表驱动循环，尾部剩余空间自动释放为连续代码洞。"""
    a = Asm(g.fn_addr)
    a.emit(t_push(0xF0, lr=True))                      # push {r4..r7, lr}
    a.emit(t_sub_sp(20))                               # GPIO_InitTypeDef on stack (20B)
    # 1) RCC->AHBENR |= ahbenr_mask + 1 次回读同步
    a.ldr_pc(0, "lit_rcc")
    a.emit(t_ldr_imm(1, 0, 0))
    a.ldr_pc(2, "lit_ahb")
    a.emit(t_orrs(1, 2))
    a.emit(t_str_imm(1, 0, 0))
    a.emit(t_ldr_imm(1, 0, 0))
    # 2) HAL_GPIO_WritePin 表循环 (每项 4B: u16 pin, u8 port, u8 val)
    a.adr_pc(4, "wp_tbl")
    a.emit(t_movs_imm(5, len(g.write_pins)))
    a.ldr_pc(6, "lit_gpioa")
    a.label("wp_lp")
    a.emit(t_ldrh_imm(1, 4, 0))                        # pin
    a.emit(t_ldrb_imm(0, 4, 2))                        # port
    a.emit(t_lsls_imm(0, 0, 10))
    a.emit(t_adds_reg(0, 0, 6))                        # GPIOA + (port << 10)
    a.emit(t_ldrb_imm(2, 4, 3))                        # val
    a.bl(g.write_pin_fn)
    a.emit(t_adds_imm8(4, 4))
    a.emit(t_subs_imm8(5, 1))
    a.branch("bne", "wp_lp")
    # 3) HAL_GPIO_Init 表循环 (紧接 wp_tbl，每项 4B: u16 pin, u8 port|mode<<3|pull<<5, u8 speed)
    a.emit(t_movs_imm(5, len(g.gpio_inits)))
    a.label("gi_lp")
    a.emit(t_ldrh_imm(0, 4, 0))
    a.emit(t_str_sp(0, 0))                             # Pin
    a.emit(t_ldrb_imm(7, 4, 2))                        # packed
    a.emit(t_movs_imm(1, 7))
    a.emit(t_ands(1, 7))                               # port (0..5)
    a.emit(t_lsls_imm(1, 1, 10))
    a.emit(t_adds_reg(0, 1, 6))                        # r0 = GPIOx
    a.emit(t_lsrs_imm(2, 7, 3))
    a.emit(t_movs_imm(3, 3))
    a.emit(t_ands(2, 3))                               # mode_idx (0, 1, 2=IT_FALLING, 3=AF_PP)
    has_af_pp = any(m == 3 for _, _, m, _, _ in g.gpio_inits)
    a.emit(t_cmp_imm(2, 2))
    a.branch("bne", "m_chk3" if has_af_pp else "m_ok")
    a.ldr_pc(2, "lit_it_fall")                         # 0x10210000
    if has_af_pp:
        a.branch("b", "m_ok")
        a.label("m_chk3")
        a.emit(t_cmp_imm(2, 3))
        a.branch("bne", "m_ok")
        a.emit(t_movs_imm(2, 2))                       # GPIO_MODE_AF_PP (0x2)
    a.label("m_ok")
    a.emit(t_str_sp(2, 4))                             # Mode
    a.emit(t_lsrs_imm(2, 7, 5))                        # pull (0..2)
    a.emit(t_str_sp(2, 8))                             # Pull
    a.emit(t_ldrb_imm(2, 4, 3))                        # speed (0..3)
    a.emit(t_str_sp(2, 12))                            # Speed
    a.emit(t_movs_imm(2, 0))
    a.emit(t_str_sp(2, 16))                            # Alternate = 0
    a.emit(t_mov(1, 13))                               # r1 = sp
    a.bl(g.gpio_init_fn)
    a.emit(t_adds_imm8(4, 4))
    a.emit(t_subs_imm8(5, 1))
    a.branch("bne", "gi_lp")
    # 4) NVIC SetPriority(irq, 0, 0) + EnableIRQ(irq)
    if len(g.nvic_irqs) == 1:
        irq = g.nvic_irqs[0]
        a.emit(t_movs_imm(2, 0))
        a.emit(t_movs_imm(1, 0))
        a.emit(t_movs_imm(0, irq))
        a.bl(g.nvic_set_prio_fn)
        a.emit(t_movs_imm(0, irq))
        a.bl(g.nvic_enable_fn)
    elif list(g.nvic_irqs) == list(range(g.nvic_irqs[0], g.nvic_irqs[-1] + 1)):
        # 连续区间循环
        a.emit(t_movs_imm(4, g.nvic_irqs[0]))
        a.label("nv_lp")
        a.emit(t_movs_imm(2, 0))
        a.emit(t_movs_imm(1, 0))
        a.emit(t_mov(0, 4))
        a.bl(g.nvic_set_prio_fn)
        a.emit(t_mov(0, 4))
        a.bl(g.nvic_enable_fn)
        a.emit(t_adds_imm8(4, 1))
        a.emit(t_cmp_imm(4, g.nvic_irqs[-1] + 1))
        a.branch("bne", "nv_lp")
    else:
        # 非连续短列表（如 IRQ 5, 7）直接展开
        for irq in g.nvic_irqs:
            a.emit(t_movs_imm(2, 0))
            a.emit(t_movs_imm(1, 0))
            a.emit(t_movs_imm(0, irq))
            a.bl(g.nvic_set_prio_fn)
            a.emit(t_movs_imm(0, irq))
            a.bl(g.nvic_enable_fn)
    a.emit(t_add_sp(20))
    a.emit(t_pop(0xF0, pc=True))

    a.align4()
    a.label("lit_rcc");     a.word(0x40021014)
    a.label("lit_ahb");     a.word(g.ahbenr_mask)
    a.label("lit_gpioa");   a.word(0x48000000)
    a.label("lit_it_fall"); a.word(0x10210000)
    a.label("wp_tbl")
    for port, pin, val in g.write_pins:
        assert 0 <= port <= 7 and 0 <= pin <= 0xFFFF and val in (0, 1)
        a.emit(struct.pack("<HBB", pin, port, val))
    for port, pin, mode_idx, pull, speed in g.gpio_inits:
        assert 0 <= port <= 7 and 0 <= mode_idx <= 3 and 0 <= pull <= 2 and 0 <= speed <= 3
        packed = port | (mode_idx << 3) | (pull << 5)
        a.emit(struct.pack("<HBB", pin, packed, speed))
    a.align4()
    return a.finish()


def build_antireplay_patches(
    spec: Cm0FlashSpec,
    orig_data: bytes,
    key: int,
    opts: dict,
) -> tuple[list[tuple[int, bytes, bytes, str]], dict[str, int]]:
    """构建通用 CC2500 三层抗重放补丁清单，返回 (patches, addrs)。"""
    ar = spec.anti_replay
    assert ar is not None
    assert ar.read_fifo_fn == ar.cc_init_fn + 0x1B0, "CC2500_Init 长度必须为 432 B"

    def _orig(addr: int, n: int) -> bytes:
        if orig_data:
            off = addr - spec.base
            return orig_data[off : off + n]
        return b"\x00" * n

    k128 = antireplay.derive_master_key_128(key)
    freq_delta = antireplay.derive_cc2500_freq_delta(key)
    tx_id = int(opts.get("tx_id", 0)) & 0x03
    speck_code = antireplay.emit_speck64_128_thumb1()

    # 预先确定 Aux Cave 起始地址，以便在 Cave 1 (CC2500_Init) 中直接 BL 调用冷/热启动状态保护辅助例程
    mx_prefix = b""
    if ar.mx_gpio_compact is not None:
        mx_prefix = _build_mx_gpio_compact_code(ar.mx_gpio_compact)
        aux_base = ar.mx_gpio_compact.fn_addr + len(mx_prefix)
        aux_cap = ar.mx_gpio_compact.fn_size - len(mx_prefix)
    else:
        aux_base = ar.aux_cave_addr
        aux_cap = ar.aux_cave_size
    ar_cc_init_state_addr = aux_base

    # ------------------------------------------------------------------
    # Cave 1: CC2500_Init (432 B) = 紧凑 CC2500_Init + ar_rx_hook + 字面量/k128/init_tbl + SPECK(88B)
    # ------------------------------------------------------------------
    c1 = Asm(ar.cc_init_fn)
    # 1) CC2500_Init()（通过冷启动魔数 0x41524D39 保护：冷启动清零 AR_STATE[0..39] 并写魔数；
    #    运行中重调 CC2500_Init 保留 last_ctr/cand_ctr/tx_ctr，仅清 AR_STATE+3 以便重配 PHY）
    c1.emit(t_push(0x30, lr=True))                     # push {r4, r5, lr}
    c1.bl(ar_cc_init_state_addr)
    c1.adr_pc(5, "c1_init_tbl")
    c1.emit(t_movs_imm(4, 0))
    c1.label("c1_rlp")
    c1.emit(t_ldrb_reg(1, 5, 4))
    c1.emit(t_mov(0, 4))
    c1.bl(spec.write_reg)
    c1.emit(t_adds_imm8(4, 1))
    c1.emit(t_cmp_imm(4, 47))
    c1.branch("bne", "c1_rlp")
    c1.emit(t_movs_imm(1, 0xFE))
    c1.emit(t_movs_imm(0, 0x7E))                       # PATABLE = 0xFE
    c1.bl(spec.write_reg)
    c1.emit(t_movs_imm(0, 0x33))                       # SCAL
    c1.bl(spec.write_cmd)
    c1.emit(t_movs_imm(4, 125))
    c1.emit(t_lsls_imm(4, 4, 3))                       # 1000 us
    c1.emit(t_mov(0, 4))
    c1.bl(spec.delay_us)
    c1.emit(t_movs_imm(0, 0x39))                       # SWORRST / 0x39
    c1.bl(spec.write_cmd)
    c1.emit(t_mov(0, 4))
    c1.bl(spec.delay_us)
    c1.emit(t_pop(0x30, pc=True))

    # 2) ar_rx_hook(r0 = buf4, r1 = 4)
    c1.label("ar_rx_hook")
    c1.ldr_pc(2, "c1_key_flag")
    c1.emit(t_ldrb_imm(2, 2, 0))
    c1.emit(t_cmp_imm(2, 2))
    c1.branch("beq", "ar_rx_do")
    c1.branch("b", ar.read_fifo_fn)                    # 非抗重放态 2B 尾跳原厂 ReadFIFO!
    c1.label("ar_rx_do")
    c1.emit(t_push(0xF1, lr=True))                     # push {r0(=buf4), r4..r7, lr}
    c1.emit(t_sub_sp(20))                              # [0..11]=frame12, [12..19]=xy, [20]=saved r0(buf4)
    c1.emit(t_mov(0, 13))
    c1.emit(t_movs_imm(1, 12))
    c1.bl(ar.read_fifo_fn)                             # ReadFIFO(sp, 12)
    # Block 1: x1 = ROR32(frame[4..7], 24) = (ctr24<<8)|meta
    c1.emit(t_ldr_sp(4, 4))
    c1.emit(t_movs_imm(1, 24))
    c1.emit(t_rors(4, 1))
    c1.emit(t_str_sp(4, 12))                           # xy[0] = x1
    # y1 = ((ch+1)<<24) | (id<<16) | 0xA55A
    c1.ldr_pc(0, "c1_ch")
    c1.emit(t_ldrb_imm(0, 0, 0))
    c1.emit(t_adds_imm8(0, 1))
    c1.emit(t_lsls_imm(0, 0, 24))
    c1.ldr_pc(1, "c1_id")
    c1.emit(t_ldrb_imm(1, 1, 0))
    c1.emit(t_lsls_imm(1, 1, 16))
    c1.emit(t_orrs(0, 1))
    c1.ldr_pc(1, "c1_a55a")
    c1.emit(t_orrs(0, 1))
    c1.emit(t_str_sp(0, 16))                           # xy[1] = y1
    c1.emit(t_add_r_sp(0, 12))
    c1.adr_pc(1, "c1_k128")
    c1.bl("c1_speck")
    c1.emit(t_ldr_sp(5, 12))                           # r5 = ks_hi
    c1.emit(t_ldr_sp(6, 16))                           # r6 = ks_lo
    # Block 2: x2 = ks_hi ^ cipher4, y2 = ks_lo ^ x1
    c1.emit(t_ldr_sp(7, 0))                            # r7 = cipher4
    c1.emit(t_eors(5, 7))
    c1.emit(t_str_sp(5, 12))
    c1.emit(t_mov(0, 6))
    c1.emit(t_eors(0, 4))
    c1.emit(t_str_sp(0, 16))
    c1.emit(t_add_r_sp(0, 12))
    c1.adr_pc(1, "c1_k128")
    c1.bl("c1_speck")
    c1.emit(t_ldr_sp(0, 12))                           # tag_hi
    c1.emit(t_ldr_sp(1, 16))                           # tag_lo
    c1.emit(t_eors(0, 1))                              # want_tag
    c1.emit(t_ldr_sp(1, 8))                            # rx_tag
    c1.ldr_pc(5, "c1_ar_state")
    c1.emit(t_cmp_reg(0, 1))
    c1.branch("bne", "ar_atk")
    # 4 机位独立滚动码校验 (顶格防永锁 + W=4096 + KeeLoq 双帧重同步)
    c1.emit(t_lsls_imm(1, 4, 30))                      # (meta & 3) << 30
    c1.emit(t_lsrs_imm(1, 1, 28))                      # slot * 4 (0, 4, 8, 12)
    c1.emit(t_lsrs_imm(4, 4, 8))                       # rx_ctr (24-bit; 0<=last 恒被 bls 拦截)
    # 24-bit 顶格防永锁拦截：rx_ctr >= 0xFFFF00 <-> ((rx_ctr >> 8) + 1) >> 16 != 0
    c1.emit(t_lsrs_imm(0, 4, 8))
    c1.emit(t_adds_imm8(0, 1))
    c1.emit(t_lsrs_imm(0, 0, 16))
    c1.branch("bne", "ar_atk")
    c1.emit(t_adds_reg(2, 5, 1))                       # r2 = &AR_STATE + slot*4
    c1.emit(t_ldr_imm(3, 2, 4))                        # r3 = last_ctr[slot]
    c1.emit(t_cmp_reg(4, 3))
    c1.branch("bls", "ar_atk")                         # rx_ctr <= last (含 rx_ctr==0) -> 重放告警!
    c1.emit(t_subs_reg(0, 4, 3))                       # delta = rx_ctr - last (>0)
    c1.emit(t_movs_imm(3, 1))
    c1.emit(t_lsls_imm(3, 3, 12))                      # 4096
    c1.emit(t_cmp_reg(0, 3))
    c1.branch("bls", "ar_ok")                          # delta <= 4096 -> 放行!
    # 超窗 (>4096 -> rx_ctr >= 4097): KeeLoq 双帧自动重同步（cand==0 时 cand+1==1 永不命中 rx_ctr）
    c1.emit(t_ldr_imm(0, 2, 20))                       # cand_ctr[slot]
    c1.emit(t_adds_imm8(0, 1))
    c1.emit(t_cmp_reg(4, 0))
    c1.branch("bne", "ar_arm")
    c1.emit(t_ldrb_imm(0, 5, 2))                       # resync_count++
    c1.emit(t_adds_imm8(0, 1))
    c1.emit(t_strb_imm(0, 5, 2))
    c1.branch("b", "ar_ok")
    c1.label("ar_arm")
    c1.emit(t_str_imm(4, 2, 20))                       # cand_ctr[slot] = rx_ctr
    c1.branch("b", "ar_drop")
    c1.label("ar_atk")
    c1.emit(t_movs_imm(0, 1))
    c1.emit(t_strb_imm(0, 5, 0))                       # atk_alarm = 1
    c1.emit(t_ldrb_imm(0, 5, 1))
    c1.emit(t_adds_imm8(0, 1))
    c1.emit(t_strb_imm(0, 5, 1))                       # atk_count++
    c1.label("ar_drop")
    c1.emit(t_ldr_sp(0, 20))
    c1.emit(t_movs_imm(1, 0))
    c1.emit(t_strb_imm(1, 0, 0))                       # buf4[0] = 0 -> 丢弃
    c1.branch("b", "ar_done")
    c1.label("ar_ok")
    c1.emit(t_str_imm(4, 2, 4))                        # last_ctr[slot] = rx_ctr
    c1.emit(t_movs_imm(1, 0))
    c1.emit(t_str_imm(1, 2, 20))                       # cand_ctr[slot] = 0 (同时初始化 r1=0)
    c1.emit(t_eors(7, 6))                              # plaintext4 = cipher4 ^ ks_lo
    c1.emit(t_ldr_sp(0, 20))                           # buf4 (可能为奇地址，逐字节写)
    c1.label("ar_wrlp")
    c1.emit(t_strb_reg(7, 0, 1))
    c1.emit(t_lsrs_imm(7, 7, 8))
    c1.emit(t_adds_imm8(1, 1))
    c1.emit(t_cmp_imm(1, 4))
    c1.branch("bne", "ar_wrlp")
    c1.label("ar_done")
    c1.emit(t_add_sp(20))
    c1.emit(t_pop(0xF1, pc=True))

    # 字面量 + k128 + init_tbl(47B) + SPECK-64/128(88B)
    c1.align4()
    c1.label("c1_ar_state"); c1.word(ar.state_addr)
    c1.label("c1_key_flag"); c1.word(spec.key_flag_addr)
    c1.label("c1_ch");       c1.word(ar.ch_addr)
    c1.label("c1_id");       c1.word(ar.id_addr)
    c1.label("c1_a55a");     c1.word(0x0000A55A)
    c1.label("c1_k128")
    c1.emit(struct.pack("<4I", *k128))
    c1.label("c1_init_tbl")
    init_regs_47 = ar.init_regs_47 if ar.init_regs_47 else _CC2500_INIT_REGS_47
    assert len(init_regs_47) == 47
    c1.emit(init_regs_47 + b"\x00")
    c1.label("c1_speck")
    c1.emit(speck_code)

    c1_blob = c1.finish()
    assert len(c1_blob) <= 0x1B0, f"Cave 1 (CC2500_Init) 溢出: {len(c1_blob)} > 432 B"
    c1_blob += b"\x00" * (0x1B0 - len(c1_blob))
    ar_rx_hook_addr = c1.labels["ar_rx_hook"]
    c1_k128_addr = c1.labels["c1_k128"]
    c1_speck_addr = c1.labels["c1_speck"]

    # ------------------------------------------------------------------
    # Aux Cave (独立空闲洞 或 MX_GPIO_Init 压缩尾洞): ar_cc_init_state + ar_setch_body [+ 可选 ar_tx_hook]
    # ------------------------------------------------------------------
    ax = Asm(aux_base)
    ax.label("ar_cc_init_state")
    ax.ldr_pc(0, "ax_ar_state")
    ax.emit(t_ldr_imm(1, 0, 40))                       # 读取冷启动魔数 AR_STATE[40..43]
    ax.ldr_pc(2, "ax_ar_magic")                        # 0x41524D39 ("ARM9")
    ax.emit(t_cmp_reg(1, 2))
    ax.branch("beq", "ax_warm")                        # 热重调：保留 last_ctr/cand_ctr/tx_ctr!
    ax.emit(t_str_imm(2, 0, 40))                       # 冷启动：写入魔数并清零 AR_STATE[0..39]
    ax.emit(t_movs_imm(1, 0))
    ax.emit(t_movs_imm(2, 36))
    ax.label("ax_zlp")
    ax.emit(t_str_reg(1, 0, 2))
    ax.emit(t_subs_imm8(2, 4))
    ax.branch("bpl", "ax_zlp")
    ax.emit(t_bx_lr())
    ax.label("ax_warm")
    ax.emit(t_movs_imm(1, 0))
    ax.emit(t_strb_imm(1, 0, 3))                       # 仅清 ar_phy_active，确保下次重配 AR PHY
    ax.emit(t_bx_lr())

    ax.label("ar_setch_body")
    ax.emit(t_push(0xF0, lr=True))                     # push {r4..r7, lr}
    if ar.p2400_ch20_freq:
        ax.emit(t_cmp_imm(0, 0x20))
        ax.branch("bne", "sc_norm")
        ax.ldr_pc(4, "ax_ch20_freq")
        ax.branch("b", "sc_fok")
        ax.label("sc_norm")
        ax.emit(t_cmp_imm(0, 0x1F))
        ax.branch("bls", "sc_chok")
        ax.emit(t_movs_imm(0, 0x1F))
        ax.label("sc_chok")
    ax.ldr_pc(6, "ax_freq_tbl")
    ax.emit(t_adds_reg(6, 6, 0))
    ax.emit(t_ldrb_imm(4, 6, 0))                       # FREQ2
    ax.emit(t_adds_imm8(6, 32))
    ax.emit(t_ldrb_imm(1, 6, 0))                       # FREQ1
    ax.emit(t_lsls_imm(4, 4, 8))
    ax.emit(t_orrs(4, 1))
    ax.emit(t_adds_imm8(6, 32))
    ax.emit(t_ldrb_imm(1, 6, 0))                       # FREQ0
    ax.emit(t_lsls_imm(4, 4, 8))
    ax.emit(t_orrs(4, 1))                              # r4 = 24-bit stock FREQ
    if ar.p2400_ch20_freq:
        ax.label("sc_fok")
    ax.ldr_pc(5, "ax_key_flag")
    ax.emit(t_ldrb_imm(5, 5, 0))
    ax.ldr_pc(6, "ax_ar_state")
    ax.emit(t_cmp_imm(5, 2))
    ax.branch("bne", "sc_stock")
    ax.ldr_pc(1, "ax_freq_delta")
    ax.emit(t_adds_reg(4, 4, 1))                       # FREQ += signed delta
    ax.emit(t_movs_imm(5, 0x40))                       # PKTCTRL0 = WHITE_DATA
    ax.emit(t_movs_imm(7, 12))                         # PKTLEN = 12
    ax.emit(t_movs_imm(1, 1))
    ax.branch("b", "sc_wr")
    ax.label("sc_stock")
    ax.emit(t_movs_imm(5, 0))                          # PKTCTRL0 = 0
    ax.emit(t_movs_imm(7, 4))                          # PKTLEN = 4
    ax.emit(t_movs_imm(1, 0))
    ax.label("sc_wr")
    ax.emit(t_strb_imm(1, 6, 3))                       # ar_phy_active = 1 or 0
    ax.emit(t_movs_imm(6, 0x0F))
    ax.label("sc_flp")
    ax.emit(t_uxtb(1, 4))
    ax.emit(t_mov(0, 6))
    ax.bl(spec.write_reg)                              # FREQ0(0x0F), FREQ1(0x0E), FREQ2(0x0D)
    ax.emit(t_lsrs_imm(4, 4, 8))
    ax.emit(t_subs_imm8(6, 1))
    ax.emit(t_cmp_imm(6, 0x0C))
    ax.branch("bne", "sc_flp")
    ax.emit(t_mov(1, 5))
    ax.emit(t_movs_imm(0, 0x08))                       # PKTCTRL0
    ax.bl(spec.write_reg)
    ax.emit(t_mov(1, 7))
    ax.emit(t_movs_imm(0, 0x06))                       # PKTLEN
    ax.bl(spec.write_reg)
    ax.emit(t_movs_imm(0, 0x14))
    ax.bl(spec.delay_us)
    ax.emit(t_movs_imm(0, 0x33))                       # SCAL
    ax.bl(spec.write_cmd)
    ax.emit(t_movs_imm(0, 125))
    ax.emit(t_lsls_imm(0, 0, 3))                       # 1000 us
    ax.bl(spec.delay_us)
    ax.emit(t_pop(0xF0, pc=True))

    # 可选 Master TX 12B SPECK 封包钩子（TT350P：可落 Aux Cave 或独立 tx_cave_addr）
    tx_sep = bool(ar.write_fifo_fn and ar.tx_cave_addr)
    tx_asm = Asm(ar.tx_cave_addr) if tx_sep else ax
    if ar.write_fifo_fn:
        tx_asm.label("ar_tx_hook")
        tx_asm.emit(t_push(0xF0, lr=True))             # push {r4..r7, lr}
        tx_asm.ldr_pc(2, "tx_key_flag" if tx_sep else "ax_key_flag")
        tx_asm.emit(t_ldrb_imm(2, 2, 0))
        tx_asm.emit(t_cmp_imm(2, 2))
        tx_asm.branch("beq", "tx_ar")
        tx_asm.bl(ar.write_fifo_fn)
        tx_asm.emit(t_pop(0xF0, pc=True))
        tx_asm.label("tx_ar")
        tx_asm.emit(t_sub_sp(20))                      # [0..11]=frame12, [12..19]=xy
        # 对齐安全读取 2B/4B 明文至 r7 (len==2 时高 2B 为 0)
        tx_asm.emit(t_ldrb_imm(7, 0, 0))
        tx_asm.emit(t_ldrb_imm(2, 0, 1))
        tx_asm.emit(t_lsls_imm(2, 2, 8))
        tx_asm.emit(t_orrs(7, 2))
        tx_asm.emit(t_cmp_imm(1, 4))
        tx_asm.branch("bne", "tx_ptok")
        tx_asm.emit(t_ldrb_imm(2, 0, 2))
        tx_asm.emit(t_lsls_imm(2, 2, 16))
        tx_asm.emit(t_orrs(7, 2))
        tx_asm.emit(t_ldrb_imm(2, 0, 3))
        tx_asm.emit(t_lsls_imm(2, 2, 24))
        tx_asm.emit(t_orrs(7, 2))
        tx_asm.label("tx_ptok")
        # 递增 24-bit tx_ctr (1..0xFFFFFF) -> x1 = (ctr24 << 8) | tx_id
        tx_asm.ldr_pc(5, "tx_ar_state" if tx_sep else "ax_ar_state")
        tx_asm.emit(t_ldr_imm(4, 5, 36))
        tx_asm.emit(t_adds_imm8(4, 1))
        tx_asm.emit(t_lsls_imm(4, 4, 8))
        tx_asm.branch("bne", "tx_cnz")
        tx_asm.emit(t_movs_imm(4, 1))
        tx_asm.emit(t_lsls_imm(4, 4, 8))
        tx_asm.label("tx_cnz")
        tx_asm.emit(t_lsrs_imm(2, 4, 8))
        tx_asm.emit(t_str_imm(2, 5, 36))
        if tx_id:
            tx_asm.emit(t_movs_imm(2, tx_id))
            tx_asm.emit(t_orrs(4, 2))
        tx_asm.emit(t_str_sp(4, 12))                   # xy[0] = x1
        # y1 = ((ch+1)<<24) | (id<<16) | 0xA55A
        tx_asm.ldr_pc(0, "ax_ch")
        tx_asm.emit(t_ldrb_imm(0, 0, 0))
        tx_asm.emit(t_adds_imm8(0, 1))
        tx_asm.emit(t_lsls_imm(0, 0, 24))
        tx_asm.ldr_pc(1, "ax_id")
        tx_asm.emit(t_ldrb_imm(1, 1, 0))
        tx_asm.emit(t_lsls_imm(1, 1, 16))
        tx_asm.emit(t_orrs(0, 1))
        tx_asm.ldr_pc(1, "ax_a55a")
        tx_asm.emit(t_orrs(0, 1))
        tx_asm.emit(t_str_sp(0, 16))                   # xy[1] = y1
        # Block 1
        tx_asm.emit(t_add_r_sp(0, 12))
        tx_asm.ldr_pc(1, "ax_k128")
        tx_asm.bl(c1_speck_addr)
        tx_asm.emit(t_ldr_sp(5, 12))                   # ks_hi
        tx_asm.emit(t_ldr_sp(6, 16))                   # ks_lo
        tx_asm.emit(t_eors(7, 6))                      # cipher4 = pt4 ^ ks_lo
        tx_asm.emit(t_str_sp(7, 0))                    # frame[0..3] = cipher4
        tx_asm.emit(t_mov(2, 4))
        tx_asm.emit(t_movs_imm(1, 8))
        tx_asm.emit(t_rors(2, 1))                      # w = (meta<<24) | ctr24
        tx_asm.emit(t_str_sp(2, 4))                    # frame[4..7] = ctr24, meta
        # Block 2
        tx_asm.emit(t_eors(5, 7))                      # x2 = ks_hi ^ cipher4
        tx_asm.emit(t_str_sp(5, 12))
        tx_asm.emit(t_eors(6, 4))                      # y2 = ks_lo ^ x1
        tx_asm.emit(t_str_sp(6, 16))
        tx_asm.emit(t_add_r_sp(0, 12))
        tx_asm.ldr_pc(1, "ax_k128")
        tx_asm.bl(c1_speck_addr)
        tx_asm.emit(t_ldr_sp(0, 12))
        tx_asm.emit(t_ldr_sp(1, 16))
        tx_asm.emit(t_eors(0, 1))                      # tag4 = tag_hi ^ tag_lo
        tx_asm.emit(t_str_sp(0, 8))                    # frame[8..11] = tag4
        tx_asm.emit(t_mov(0, 13))
        tx_asm.emit(t_movs_imm(1, 12))
        tx_asm.bl(ar.write_fifo_fn)                    # WriteFIFO(sp, 12)
        tx_asm.emit(t_add_sp(20))
        tx_asm.emit(t_pop(0xF0, pc=True))
        if tx_sep:
            tx_asm.align4()
            tx_asm.label("tx_key_flag"); tx_asm.word(spec.key_flag_addr)
            tx_asm.label("tx_ar_state"); tx_asm.word(ar.state_addr)
            tx_asm.label("ax_ch");       tx_asm.word(ar.ch_addr)
            tx_asm.label("ax_id");       tx_asm.word(ar.id_addr)
            tx_asm.label("ax_a55a");     tx_asm.word(0x0000A55A)
            tx_asm.label("ax_k128");     tx_asm.word(c1_k128_addr)

    ax.align4()
    ax.label("ax_freq_tbl");   ax.word(ar.freq_tbl_addr)
    ax.label("ax_key_flag");   ax.word(spec.key_flag_addr)
    ax.label("ax_ar_state");   ax.word(ar.state_addr)
    ax.label("ax_ar_magic");   ax.word(0x41524D39)
    ax.label("ax_freq_delta"); ax.word(freq_delta & 0xFFFFFFFF)
    if ar.p2400_ch20_freq:
        ax.label("ax_ch20_freq"); ax.word(0x005F4EC4)
    if ar.write_fifo_fn and not tx_sep:
        ax.label("ax_ch");   ax.word(ar.ch_addr)
        ax.label("ax_id");   ax.word(ar.id_addr)
        ax.label("ax_a55a"); ax.word(0x0000A55A)
        ax.label("ax_k128"); ax.word(c1_k128_addr)

    ax_blob = ax.finish()
    assert len(ax_blob) <= aux_cap, f"Aux Cave 溢出 @ 0x{aux_base:08X}: {len(ax_blob)} > {aux_cap} B"
    ar_setch_body_addr = ax.labels["ar_setch_body"]
    tx_blob = b""
    if tx_sep:
        tx_blob = tx_asm.finish()
        assert len(tx_blob) <= ar.tx_cave_size, f"TX Cave 溢出 @ 0x{ar.tx_cave_addr:08X}: {len(tx_blob)} > {ar.tx_cave_size} B"
        ar_tx_hook_addr = tx_asm.labels["ar_tx_hook"]
    else:
        ar_tx_hook_addr = ax.labels.get("ar_tx_hook", 0)

    # ------------------------------------------------------------------
    # Cave 2: SetChannel (64B / P2400 100B, 紧贴 SYNC_FN 前) = SetChannel 入口 + ar_sync_tail
    # ------------------------------------------------------------------
    setch_size = spec.sync_fn - ar.set_ch_fn
    c2 = Asm(ar.set_ch_fn)
    c2.emit(t_push(1 << 4, lr=True))                   # SetChannel(r0=ch)
    c2.bl(ar_setch_body_addr)
    c2.emit(t_pop(1 << 4, pc=True))
    c2.label("ar_sync_tail")
    c2.bl(spec.write_reg)                              # 完成 SYNC_FN 末尾 WriteReg(5, sync&0xFF)
    c2.ldr_pc(0, "c2_key_flag")
    c2.emit(t_ldrb_imm(0, 0, 0))
    c2.ldr_pc(1, "c2_ar_state")
    c2.emit(t_ldrb_imm(2, 1, 3))                       # ar_phy_active
    c2.emit(t_cmp_imm(0, 2))
    c2.branch("beq", "c2_phy")
    c2.emit(t_cmp_imm(2, 0))
    c2.branch("beq", "c2_ret")                         # KEY!=2 && ar_phy_active==0 -> 零 SCAL 直返!
    c2.label("c2_phy")
    c2.ldr_pc(0, "c2_ch")
    c2.emit(t_ldrb_imm(0, 0, 0))
    c2.bl(ar_setch_body_addr)
    c2.label("c2_ret")
    c2.emit(t_pop(1 << 4, pc=True))                    # 弹出 SYNC_FN 的 {r4, pc}
    c2.align4()
    c2.label("c2_key_flag"); c2.word(spec.key_flag_addr)
    c2.label("c2_ar_state"); c2.word(ar.state_addr)
    c2.label("c2_ch");       c2.word(ar.ch_addr)

    c2_blob = c2.finish()
    assert len(c2_blob) <= setch_size, f"Cave 2 (SetChannel) 溢出: {len(c2_blob)} > {setch_size} B"
    c2_blob += b"\x00" * (setch_size - len(c2_blob))
    ar_sync_tail_addr = c2.labels["ar_sync_tail"]

    # ------------------------------------------------------------------
    # Cave 3: SPI_ReadByte (48..60 B) = 4B 跳 SPI_XferByte(0) + ar_write_pktlen + ar_chk_1a
    # ------------------------------------------------------------------
    spi_size = ar.spi_xfer_byte_fn - ar.spi_read_byte_fn
    c3 = Asm(ar.spi_read_byte_fn)
    c3.emit(t_movs_imm(0, 0))
    c3.branch("b", ar.spi_xfer_byte_fn)                # SPI_ReadByte() == SPI_TransferByte(0)
    c3.label("ar_write_pktlen")
    c3.ldr_pc(3, "c3_key_flag")
    c3.emit(t_ldrb_imm(3, 3, 0))
    c3.emit(t_cmp_imm(3, 2))
    c3.branch("bne", "c3_go_wr")
    c3.emit(t_movs_imm(1, 12))                         # KEY==2 时强制 PKTLEN=12，封堵 PKTLEN=1!
    c3.label("c3_go_wr")
    c3.branch("b", spec.write_reg)                     # 距离仅 -14 B，2B 尾跳 WriteReg!
    c3.label("ar_chk_1a")
    if ar.rx_1a_sets_r6_zero:
        c3.emit(t_movs_imm(6, 0))
        c3.emit(t_ldrb_imm(0, ar.rx_1a_reg, 0))
        c3.ldr_pc(3, "c3_key_flag")
        c3.emit(t_ldrb_imm(3, 3, 0))
        c3.emit(t_cmp_imm(3, 2))
        c3.branch("bne", "c3_1a_ret")
        c3.emit(t_movs_imm(0, 0))                      # KEY==2 封堵 0x1A 盲闪!
        c3.label("c3_1a_ret")
        c3.emit(t_bx_lr())
    else:
        c3.emit(t_ldrb_imm(0, ar.rx_1a_reg, 0))
        c3.ldr_pc(3, "c3_key_flag")
        c3.emit(t_ldrb_imm(3, 3, 0))
        c3.emit(t_cmp_imm(3, 2))
        c3.branch("bne", "c3_1a_cmp")
        c3.emit(t_movs_imm(0, 0))                      # KEY==2 封堵 0x1A 盲闪!
        c3.label("c3_1a_cmp")
        c3.emit(t_cmp_imm(0, 0x1A))
        c3.emit(t_bx_lr())
    c3.align4()
    c3.label("c3_key_flag"); c3.word(spec.key_flag_addr)

    c3_blob = c3.finish()
    assert len(c3_blob) <= spi_size, f"Cave 3 (SPI_ReadByte) 溢出: {len(c3_blob)} > {spi_size} B"
    c3_blob += b"\x00" * (spi_size - len(c3_blob))
    ar_write_pktlen_addr = c3.labels["ar_write_pktlen"]
    ar_chk_1a_addr = c3.labels["ar_chk_1a"]

    # ------------------------------------------------------------------
    # 汇总抗重放全部补丁点
    # ------------------------------------------------------------------
    patches: list[tuple[int, bytes, bytes, str]] = [
        (
            ar.cc_init_fn,
            _orig(ar.cc_init_fn, 0x1B0),
            c1_blob,
            f"抗重放 Cave1 (CC2500_Init 432B): 紧凑初始化 + 88B SPECK-64/128 + 12B 滚动码/MAC 验签钩子 (0x{ar_rx_hook_addr:08X})",
        ),
        (
            ar.set_ch_fn,
            _orig(ar.set_ch_fn, setch_size),
            c2_blob,
            f"抗重放 Cave2 (SetChannel {setch_size}B): PHY 切换入口 + SYNC_FN 抗重放尾桩 (0x{ar_sync_tail_addr:08X})",
        ),
        (
            ar.spi_read_byte_fn,
            _orig(ar.spi_read_byte_fn, spi_size),
            c3_blob,
            f"抗重放 Cave3 (SPI_ReadByte {spi_size}B): PKTLEN=12 锁死 (0x{ar_write_pktlen_addr:08X}) + 0x1A 盲闪封堵 (0x{ar_chk_1a_addr:08X})",
        ),
    ]
    if ar.mx_gpio_compact is not None:
        g = ar.mx_gpio_compact
        full_mx = mx_prefix + ax_blob + b"\x00" * (g.fn_size - len(mx_prefix) - len(ax_blob))
        assert len(full_mx) == g.fn_size
        patches.append((
            g.fn_addr,
            _orig(g.fn_addr, g.fn_size),
            full_mx,
            f"抗重放 Aux (压缩 MX_GPIO_Init {len(mx_prefix)}B + PHY/TX 例程 {len(ax_blob)}B / {g.fn_size}B)",
        ))
    else:
        ax_padded = ax_blob + b"\x00" * (ar.aux_cave_size - len(ax_blob))
        patches.append((
            ar.aux_cave_addr,
            _orig(ar.aux_cave_addr, ar.aux_cave_size),
            ax_padded,
            f"抗重放 Aux (0x{ar.aux_cave_addr:08X}, {len(ax_blob)}/{ar.aux_cave_size}B): 频偏({freq_delta:+d}) + 白化 + PKTLEN=12 PHY 切换",
        ))

    # Hook 点：RX ReadFIFO, RX 0x1A, 全部 PKTLEN 写入点, 可选 Master TX
    patches.append((
        ar.rx_fifo_bl_addr,
        t_bl(ar.rx_fifo_bl_addr, ar.read_fifo_fn),
        t_bl(ar.rx_fifo_bl_addr, ar_rx_hook_addr),
        "抗重放：RX ReadFIFO 挂钩至 12B SPECK-64/128 验签与滚动码校验",
    ))
    patches.append((
        ar.rx_1a_addr,
        ar.rx_1a_orig,
        t_bl(ar.rx_1a_addr, ar_chk_1a_addr),
        "抗重放：封堵 0x1A 预备态盲闪绕过路径（KEY=2 强制走 12B 验签）",
    ))
    for site in ar.pktlen_write_sites:
        patches.append((
            site,
            t_bl(site, spec.write_reg),
            t_bl(site, ar_write_pktlen_addr),
            f"抗重放：WriteReg(6, PKTLEN) @0x{site:08X} 在 KEY=2 时锁定为 12B",
        ))
    if tx_sep:
        patches.append((
            ar.tx_cave_addr,
            _orig(ar.tx_cave_addr, len(tx_blob)),
            tx_blob,
            f"抗重放 Master TX 独立洞 (0x{ar.tx_cave_addr:08X}, {len(tx_blob)}/{ar.tx_cave_size}B): 12B SPECK-64/128 封包钩子 (TX_ID={tx_id})",
        ))
    if ar.write_fifo_fn:
        patches.append((
            ar.tx_send4_bl_addr,
            t_bl(ar.tx_send4_bl_addr, ar.write_fifo_fn),
            t_bl(ar.tx_send4_bl_addr, ar_tx_hook_addr),
            f"抗重放 Master TX (Send4B)：KEY=2 自动封装 12B SPECK-64/128 安全帧 (TX_ID={tx_id})",
        ))
        patches.append((
            ar.tx_send2_bl_addr,
            t_bl(ar.tx_send2_bl_addr, ar.write_fifo_fn),
            t_bl(ar.tx_send2_bl_addr, ar_tx_hook_addr),
            f"抗重放 Master TX (Send2B 0xD5)：KEY=2 自动封装 12B SPECK-64/128 安全帧 (TX_ID={tx_id})",
        ))
        # 12B 空口时长 640us -> 将 STX 后延时扩至 1000us (movs r0,#125; lsls r0,#3 = 7d20 c000)
        dly_1000 = t_movs_imm(0, 125) + t_lsls_imm(0, 0, 3)
        if ar.tx_send4_delay_addr:
            patches.append((
                ar.tx_send4_delay_addr,
                _orig(ar.tx_send4_delay_addr, 4),
                dly_1000,
                "抗重放 Master TX (Send4B)：STX 等待延时 600us -> 1000us（适配 12B 640us 空口）",
            ))
        if ar.tx_send2_delay_addr:
            patches.append((
                ar.tx_send2_delay_addr,
                _orig(ar.tx_send2_delay_addr, 4),
                dly_1000,
                "抗重放 Master TX (Send2B)：STX 等待延时 500us -> 1000us（适配 12B 640us 空口）",
            ))

    addrs = {
        "ar_rx_hook": ar_rx_hook_addr,
        "ar_sync_tail": ar_sync_tail_addr,
        "ar_setch_body": ar_setch_body_addr,
        "ar_write_pktlen": ar_write_pktlen_addr,
        "ar_chk_1a": ar_chk_1a_addr,
        "ar_tx_hook": ar_tx_hook_addr,
        "c1_speck": c1_speck_addr,
        "c1_k128": c1_k128_addr,
    }
    return patches, addrs


# ==============================================================================
# 共享 UI 重构与 1/1024 显示数据辅助
# ==============================================================================

def _build_key_pill_240x128() -> bytes:
    """生成 32x11 反白圆角 `[KEY]` 徽章（pages 0..1 的交错列字节，共 64 B）。"""
    # 行 0..10 对应屏幕 y=2..12（page0 bit 2..7, page1 bit 0..4），32 列反白：底=1，锁/KEY=0
    rows = [
        "01111111111111111111111111111110",  # y=2  圆角上边
        "11111100011111111111111111111111",  # y=3  锁环顶 + 上留白
        "11111011101101110100001011101111",  # y=4  锁环   + KEY row0
        "11111011101101101101111011101111",  # y=5  锁环   + KEY row1
        "11110000000101011101111101011111",  # y=6  锁体   + KEY row2
        "11110001000100111100011110111111",  # y=7  锁孔   + KEY row3
        "11110001000101011101111110111111",  # y=8  锁孔   + KEY row4
        "11110000000101101101111110111111",  # y=9  锁底   + KEY row5
        "11111111111101110100001110111111",  # y=10 下留白 + KEY row6
        "11111111111111111111111111111111",  # y=11 下内边距
        "01111111111111111111111111111110",  # y=12 圆角下边
    ]
    out = bytearray()
    for col in range(32):
        p0 = p1 = 0
        for r_idx, row in enumerate(rows):
            if row[col] == "1":
                y = r_idx + 2
                if y < 8:
                    p0 |= 1 << y
                else:
                    p1 |= 1 << (y - 8)
        out.extend((p0, p1))
    return bytes(out)


KEY_PILL_240X128 = _build_key_pill_240x128()

# 5x7 通用字母像素行表（高 7 行、每行低 5 位 MSB->LSB 为 K/E/Y，供 TFT RGB565 绘制复用）
KEY_5X7_ROWS: tuple[tuple[int, ...], ...] = (
    (0b10001, 0b10010, 0b10100, 0b11000, 0b10100, 0b10010, 0b10001),  # K
    (0b11111, 0b10000, 0b10000, 0b11110, 0b10000, 0b10000, 0b11111),  # E
    (0b10001, 0b10001, 0b01010, 0b00100, 0b00100, 0b00100, 0b00100),  # Y
)


def emit_dotmatrix_ui_hook(
    a: Asm,
    hook_label: str,
    fb_addr: int,
    key_flag_addr: int,
    key_on_value: int,
    pill_x: int = 180,
    divider_x: int = 47,
) -> None:
    """为 240x128 16 页点阵屏生成主屏 UI 增强钩子（竖向分区线 + 顶部发丝线 + 实时 `[KEY]` 锁标）。"""
    a.label(hook_label)
    a.emit(t_push(0x1F, lr=True))                  # push {r0..r4, lr}
    a.ldr_pc(0, f"{hook_label}_fb")                # r0 = FB_ADDR
    # 1) 顶栏电池左侧发丝分隔线 (x = 214, y = 2..12 -> page 0 bit 2..7 = 0xFC, page 1 bit 0..4 = 0x1F)
    a.emit(t_adds_ri(2, 0, 0))
    a.emit(t_adds_imm8(2, 214))
    a.emit(t_ldrb_imm(1, 2, 0))
    a.emit(t_movs_imm(4, 0xFC))
    a.emit(t_orrs(1, 4))
    a.emit(t_strb_imm(1, 2, 0))
    a.emit(t_adds_imm8(2, 240))
    a.emit(t_ldrb_imm(1, 2, 0))
    a.emit(t_movs_imm(4, 0x1F))
    a.emit(t_orrs(1, 4))
    a.emit(t_strb_imm(1, 2, 0))

    # 2) 主功能区左/中竖向分区分隔线 (x = divider_x, pages 4..11 均亮起 0xFF，仅页 4/11 留 2px 边距)
    a.emit(t_movs_imm(1, 0xF0))
    a.emit(t_lsls_imm(2, 1, 2))                    # r2 = 960 (page 4 offset)
    a.emit(t_adds_reg(2, 0, 2))
    a.emit(t_adds_imm8(2, divider_x))              # r2 = &FB[4*240 + divider_x]
    a.emit(t_movs_imm(3, 8))                       # 8 pages (4..11)
    a.emit(t_movs_imm(4, 0xFF))
    a.label(f"{hook_label}_div_lp")
    a.emit(t_ldrb_imm(1, 2, 0))
    a.emit(t_orrs(1, 4))
    a.emit(t_strb_imm(1, 2, 0))
    a.emit(t_adds_imm8(2, 240))
    a.emit(t_subs_imm8(3, 1))
    a.branch("bne", f"{hook_label}_div_lp")

    # 3) 若 *(key_flag_addr) >= key_on_value（支持 1=ON 与 2=抗重放/AR），在顶部页 0..1 绘 `[KEY]` 锁标
    a.ldr_pc(1, f"{hook_label}_flag")
    a.emit(t_ldrb_imm(1, 1, 0))
    a.emit(t_cmp_imm(1, key_on_value))
    a.branch("blo" if key_on_value == 1 else "bne", f"{hook_label}_done")
    a.adr_pc(2, f"{hook_label}_pill")              # r2 = &KEY_PILL_240X128
    a.emit(t_adds_imm8(0, pill_x))                 # r0 = &FB[pill_x]
    a.emit(t_movs_imm(4, 240))
    a.emit(t_movs_imm(3, 32))
    a.label(f"{hook_label}_pk_lp")
    a.emit(t_ldrb_imm(1, 2, 0))                    # p0 byte
    a.emit(t_strb_imm(1, 0, 0))
    a.emit(t_ldrb_imm(1, 2, 1))                    # p1 byte
    a.emit(t_strb_reg(1, 0, 4))
    a.emit(t_adds_imm8(0, 1))
    a.emit(t_adds_imm8(2, 2))
    a.emit(t_subs_imm8(3, 1))
    a.branch("bne", f"{hook_label}_pk_lp")
    a.label(f"{hook_label}_done")
    a.emit(t_pop(0x1F, pc=True))

    a.align4()
    a.label(f"{hook_label}_fb");   a.word(fb_addr)
    a.label(f"{hook_label}_flag"); a.word(key_flag_addr)
    a.label(f"{hook_label}_pill")
    a.emit(KEY_PILL_240X128)


# ==============================================================================
# 通用 apply()
# ==============================================================================

def _collect_all_patches(
    spec: Cm0FlashSpec, data: bytes | None, key: int, opts: dict
) -> list[tuple[int, bytes, bytes, str]]:
    """汇总本次补丁清单（SYNC_FN + extra_patches + 可选能力补丁 + 抗重放补丁）。"""
    ar_patches: list[tuple[int, bytes, bytes, str]] = []
    ar_sync_tail: int | None = None
    if opts.get("anti_replay") and spec.anti_replay is not None:
        ar_patches, ar_addrs = build_antireplay_patches(spec, data if data is not None else b"", key, opts)
        ar_sync_tail = ar_addrs["ar_sync_tail"]

    sync_desc = (
        f"原位 56 字节改写 SYNC_FN：*(0x{spec.key_flag_addr:08X})∈{{1,2}} "
        f"用私有同步字 KEY(0x{key:04X})^ID（2=抗重放即时切 12B+白化+频偏），否则回退 50024/(ID+1)"
        if ar_sync_tail is not None
        else f"原位 56 字节改写 SYNC_FN：*(0x{spec.key_flag_addr:08X})=={spec.key_on_value} "
             f"用私有同步字 KEY(0x{key:04X})^ID，否则用原厂 50024/(ID+1)"
    )
    patches: list[tuple[int, bytes, bytes, str]] = [
        (spec.sync_fn, spec.orig_sync_fn, build_sync_function(spec, key, ar_sync_tail=ar_sync_tail), sync_desc)
    ]
    patches.extend(spec.extra_patches)
    if spec.options_builder is not None:
        patches.extend(spec.options_builder(data if data is not None else b"", opts))
    elif opts.get("unlock_512") and spec.unlock_512_builder is not None:
        patches.extend(spec.unlock_512_builder(data if data is not None else b""))
    patches.extend(ar_patches)
    return patches


def apply(
    spec: Cm0FlashSpec,
    data: bytes,
    key: int,
    options: dict | None = None,
) -> tuple[bytes, list[dict]]:
    """原位打补丁，返回 (patched_bytes, patch_log)。"""
    common.validate_key(key)
    opts = common.normalize_options(spec.device, options)

    if len(data) != spec.image_size:
        raise ValueError(
            f"原厂固件长度应为 {spec.image_size} 字节，实际 {len(data)}（固件版本不对？）"
        )
    got_sha = hashlib.sha256(data).hexdigest()
    if got_sha != spec.device["sha256"]:
        raise ValueError(
            f"原厂固件 sha256 不匹配，拒绝打补丁\n  期望 {spec.device['sha256']}\n  实际 {got_sha}"
        )

    patches = _collect_all_patches(spec, data, key, opts)
    out = bytearray(data)
    log: list[dict] = []

    for addr, orig, new, desc in patches:
        assert len(orig) == len(new), f"patch len mismatch @ 0x{addr:08X}: {len(orig)} vs {len(new)}"
        off = addr - spec.base
        if not (0 <= off and off + len(orig) <= len(out)):
            raise ValueError(f"补丁地址越界：0x{addr:08X} (+{len(orig)} B)")
        got = bytes(out[off : off + len(orig)])
        if got != orig:
            raise ValueError(
                f"补丁点 0x{addr:08X} 原始字节不匹配（固件版本不对或存在重叠补丁）\n"
                f"  说明: {desc}\n  期望: {_hex(orig[:32])}\n  实际: {_hex(got[:32])}"
            )
        out[off : off + len(new)] = new
        log.append({
            "addr": addr,
            "offset": off,
            "before": _hex(orig) if len(orig) <= 64 else f"{_hex(orig[:16])} ... ({len(orig)} B)",
            "after": _hex(new) if len(new) <= 64 else f"{_hex(new[:16])} ... ({len(new)} B)",
            "desc": desc,
        })

    assert len(out) == len(data)
    return bytes(out), log


# ==============================================================================
# Unicorn 执行辅助（延迟导入）
# ==============================================================================

def create_uc(image: bytes, base: int = BASE, stubs: dict[int, Callable] | None = None):
    """创建已映射 Flash/RAM/外设 的 Cortex-M Unicorn 实例。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE  # type: ignore
    from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP  # type: ignore

    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    mu.mem_map(UC_ROM, UC_ROM_SIZE)
    mu.mem_map(UC_RAM, UC_RAM_SIZE)
    mu.mem_map(0x40000000, 0x30000)
    mu.mem_map(0x48000000, 0x4000)
    mu.mem_write(base, image)
    # 放无限循环哨兵 `b .` (0xE7FE)
    mu.mem_write(UC_SENTINEL, b"\xfe\xe7")
    mu.reg_write(UC_ARM_REG_SP, UC_STACK)
    mu.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)

    if stubs:
        stub_map = {k & ~1: v for k, v in stubs.items()}

        def _hook(uc, address, size, user_data):
            fn = stub_map.get(address & ~1)
            if fn is not None:
                ret = fn(uc)
                if ret is not False:
                    lr = uc.reg_read(UC_ARM_REG_LR)
                    uc.reg_write(UC_ARM_REG_PC, lr | 1)

        mu.hook_add(UC_HOOK_CODE, _hook)

    return mu


def run_uc_call(
    image: bytes,
    entry: int,
    regs: dict[int, int] | None = None,
    ram_init: dict[int, bytes] | None = None,
    stubs: dict[int, Callable] | None = None,
    stop_addr: int = UC_SENTINEL,
    base: int = BASE,
    max_insns: int = MAX_UC_INSNS,
):
    """在全新 Unicorn 实例中执行一次函数调用，返回 mu 以便读取寄存器/RAM。"""
    mu = create_uc(image, base=base, stubs=stubs)
    if ram_init:
        for addr, val in ram_init.items():
            mu.mem_write(addr, val)
    if regs:
        for reg_id, val in regs.items():
            mu.reg_write(reg_id, val)
    mu.emu_start(entry | 1, stop_addr, count=max_insns)
    return mu


def _run_sync_fn(
    spec: Cm0FlashSpec,
    image: bytes,
    id_val: int,
    flag_val: int | None,
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """执行一次 SYNC_FN(id_val)，返回 (reg_writes, cmd_writes, delays)。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1  # type: ignore

    reg_writes: list[tuple[int, int]] = []
    cmd_writes: list[int] = []
    delays: list[int] = []

    def _on_reg(uc):
        reg_writes.append((uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF))

    def _on_cmd(uc):
        cmd_writes.append(uc.reg_read(UC_ARM_REG_R0) & 0xFF)

    def _on_delay(uc):
        delays.append(uc.reg_read(UC_ARM_REG_R0))

    run_uc_call(
        image,
        spec.sync_fn,
        regs={UC_ARM_REG_R0: id_val},
        ram_init={spec.key_flag_addr: bytes([flag_val & 0xFF])} if flag_val is not None else None,
        stubs={
            spec.write_reg: _on_reg,
            spec.write_cmd: _on_cmd,
            spec.delay_us: _on_delay,
        },
        base=spec.base,
    )
    return reg_writes, cmd_writes, delays


def _run_cfn_handler(
    spec: Cm0FlashSpec,
    image: bytes,
    handler_entry: int,
    item_idx: int,
    initial_settings: dict[int, int],
) -> tuple[dict[int, int], list[tuple[int, int]]]:
    """真实执行 C.Fn inc/dec 处理函数，返回 (执行后 settings[idx], CC2500 reg_writes)。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1  # type: ignore

    h = spec.cfn_handlers
    ram_init: dict[int, bytes] = {
        h.ui_base + h.off_open: b"\x01",
        h.ui_base + h.off_edit: b"\x01",
        h.ui_base + h.off_item: bytes([item_idx]),
    }
    for addr, data in h.init_ram:
        ram_init[addr] = data
    def _slot_addr(idx: int) -> int:
        return spec.key_flag_addr if idx == spec.cfn_switch_idx else (spec.settings_base + idx)

    for idx, val in initial_settings.items():
        ram_init[_slot_addr(idx)] = bytes([val & 0xFF])

    reg_writes: list[tuple[int, int]] = []

    def _on_reg(uc):
        reg_writes.append((uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF))

    stubs: dict[int, Callable] = {
        spec.write_reg: _on_reg,
        spec.write_cmd: lambda uc: None,
        spec.delay_us: lambda uc: None,
    }
    for st in h.stubs:
        stubs[st] = lambda uc: None

    mu = run_uc_call(image, handler_entry, ram_init=ram_init, stubs=stubs, base=spec.base)
    after = {idx: mu.mem_read(_slot_addr(idx), 1)[0] for idx in initial_settings}
    return after, reg_writes


# ==============================================================================
# 通用 verify()
# ==============================================================================

def verify(
    spec: Cm0FlashSpec,
    patched: bytes,
    key: int,
    options: dict | None = None,
) -> list[tuple[bool, str]]:
    """静态校验 + Unicorn 真机代码执行验证。"""
    common.validate_key(key)
    opts = common.normalize_options(spec.device, options)
    results: list[tuple[bool, str]] = []

    # 1. 文件长度校验
    ok_len = len(patched) == spec.image_size
    results.append((ok_len, f"镜像长度 == {spec.image_size} B (实际 {len(patched)} B)"))
    if not ok_len:
        return results

    # 尝试读取原厂镜像（供 diff 校验与原厂对照测试）
    orig_data: bytes | None = None
    orig_path = resolve_image(spec)
    if os.path.isfile(orig_path):
        cand = common.read_file(orig_path)
        if len(cand) == spec.image_size and hashlib.sha256(cand).hexdigest() == spec.device["sha256"]:
            orig_data = cand

    # 2. 静态逐补丁点校验
    patches = _collect_all_patches(spec, orig_data, key, opts)
    all_static_ok = True
    static_bad: list[str] = []
    allowed_offsets: set[int] = set()
    for addr, orig, new, desc in patches:
        off = addr - spec.base
        got = patched[off : off + len(new)]
        if got != new:
            all_static_ok = False
            static_bad.append(f"0x{addr:08X}({desc[:24]})")
        for i in range(len(new)):
            if orig[i] != new[i]:
                allowed_offsets.add(off + i)
    results.append((
        all_static_ok,
        f"静态补丁校验（{len(patches)} 处补丁点，共 {len(allowed_offsets)} 个改动字节全部匹配）"
        if all_static_ok else f"静态补丁不匹配：{', '.join(static_bad)}",
    ))

    # 3. 边界 & 原厂 50024 字面量检查
    lit_orig = struct.unpack_from("<I", patched, spec.sync_fn + 0x34 - spec.base)[0]
    lit_key = struct.unpack_from("<I", patched, spec.sync_fn + 0x2C - spec.base)[0]
    lit_flag = struct.unpack_from("<I", patched, spec.sync_fn + 0x30 - spec.base)[0]
    ok_lits = (lit_orig == ID_NUMERATOR and lit_key == key and lit_flag == spec.key_flag_addr)
    results.append((
        ok_lits,
        f"SYNC_FN 字面量池：KEY=0x{lit_key:04X}, FLAG=0x{lit_flag:08X}, ORIG={lit_orig}",
    ))

    # 4. 零意外改动检查（与原厂镜像逐字节 diff）
    if orig_data is not None:
        actual_diff = {i for i in range(len(orig_data)) if orig_data[i] != patched[i]}
        ok_diff = actual_diff == allowed_offsets
        extra = sorted(actual_diff - allowed_offsets)
        missing = sorted(allowed_offsets - actual_diff)
        results.append((
            ok_diff,
            f"原厂逐字节 diff 边界严格吻合（改动 {len(actual_diff)} B，0 处越界/误改）"
            if ok_diff else f"diff 不一致：多余={extra[:8]}, 缺失={missing[:8]}",
        ))

    # 固定模式错误时不能按旧菜单或错误射频指针执行。
    if opts.get("stock_cfn") and not all(ok for ok, _ in results):
        return results

    # 5. Unicorn 真机执行验证（缺省时优雅降级）
    try:
        import unicorn  # noqa: F401
    except ImportError:
        results.append((True, "[SKIP] unicorn 未安装，跳过机器码执行验证（仅完成静态校验）"))
        return results

    # 5a. 原厂 SYNC_FN 自证（对照验证）
    if orig_data is not None:
        orig_ok = True
        orig_err = ""
        for id_v in (0, 1, 37, 99):
            want = ID_NUMERATOR // (id_v + 1)
            rw, cw, dl = _run_sync_fn(spec, orig_data, id_v, None)
            if rw != [(4, (want >> 8) & 0xFF), (5, want & 0xFF)] or cw != [0x33] or dl != [20, 1000]:
                orig_ok = False
                orig_err = f"id={id_v}: rw={rw}, cw={cw}, dl={dl}"
                break
        results.append((
            orig_ok,
            "Unicorn 原厂 SYNC_FN 对照自证（WriteReg 4/5 = 50024/(id+1) + SCAL 0x33 + 20/1000µs）"
            if orig_ok else f"原厂 SYNC_FN 自证失败：{orig_err}",
        ))

    if opts.get("stock_cfn"):
        # 原厂没有新增项，不能用越界 item 调用旋钮处理器，也不能向 ROM 注入虚构的开关值。
        mode = 2 if opts["anti_replay"] else 1
        ok = patched[spec.key_flag_addr - spec.base] == mode
        for ident in TEST_IDS:
            writes, _, _ = _run_sync_fn(spec, patched, ident, None)
            want = common.private_sync(key, ident)
            regs = dict(writes)
            ok &= (regs.get(4), regs.get(5)) == (want >> 8, want & 0xff)
            if mode == 2:
                ok &= (regs.get(6), regs.get(8)) == (12, 0x40)
        results.append((ok, f"Unicorn 固定 KEY={mode}，原厂 ID {TEST_IDS}，同步字与无线模式"))
        if mode == 2:
            results.extend(verify_antireplay(spec, patched, orig_data, key, opts))
        return results

    # 5b. 补丁后 SYNC_FN：KEY-ON（写入 KEY ^ (ID & 0x7F)，ID=0 时等于 KEY，不同 ID 互异）
    on_ok = True
    on_err = ""
    on_syncs: dict[int, int] = {}
    for id_v in TEST_IDS:
        want = common.private_sync(key, id_v)
        want_on = [(4, (want >> 8) & 0xFF), (5, want & 0xFF)]
        rw, cw, dl = _run_sync_fn(spec, patched, id_v, spec.key_on_value)
        if rw != want_on or cw or dl:
            on_ok = False
            on_err = f"id={id_v}: rw={rw} != want={want_on}, cw={cw}, dl={dl}"
            break
        on_syncs[id_v] = (rw[0][1] << 8) | rw[1][1]
    if on_ok:
        if len(set(on_syncs.values())) != len(TEST_IDS) or on_syncs[5] == on_syncs[37]:
            on_ok = False
            on_err = f"不同 ID 未产生互异同步字：{on_syncs}"
    results.append((
        on_ok,
        f"Unicorn SYNC_FN KEY-ON (flag=={spec.key_on_value})：ID={list(TEST_IDS)} 精确写入 KEY^ID"
        f"（ID=0->0x{key:04X}, ID=5->0x{on_syncs.get(5, 0):04X}, ID=37->0x{on_syncs.get(37, 0):04X}, 互不相同）"
        if on_ok else f"SYNC_FN KEY-ON 失败：{on_err}",
    ))

    # 5c. 补丁后 SYNC_FN：KEY-OFF（原厂关闭态 + 非法值 9 均回退原厂 50024/(id+1)）
    off_ok = True
    off_err = ""
    for flag_v in (*spec.key_off_values, 9):
        for id_v in TEST_IDS:
            want = ID_NUMERATOR // (id_v + 1)
            rw, cw, dl = _run_sync_fn(spec, patched, id_v, flag_v)
            if rw != [(4, (want >> 8) & 0xFF), (5, want & 0xFF)] or cw or dl:
                off_ok = False
                off_err = f"flag={flag_v}, id={id_v}: rw={rw}, cw={cw}, dl={dl}"
                break
        if not off_ok:
            break
    results.append((
        off_ok,
        f"Unicorn SYNC_FN KEY-OFF (flag∈{list(spec.key_off_values)+[9]})：完整保留原厂 50024/(ID+1)"
        if off_ok else f"SYNC_FN KEY-OFF 失败：{off_err}",
    ))

    # 5d. C.Fn 增减处理函数真机执行（切开关即时生效 + 官方 ID 不受影响）
    h = spec.cfn_handlers
    sw = spec.cfn_switch_idx
    id_idx = spec.cfn_id_idx
    # inc: (ON-1) -> ON，立即写入 KEY ^ 37
    want_on_37 = common.private_sync(key, 37)
    after_inc, rw_inc = _run_cfn_handler(
        spec, patched, h.inc_entry, sw, {sw: spec.key_on_value - 1, id_idx: 37}
    )
    ok_inc = (
        after_inc[sw] == spec.key_on_value
        and rw_inc == [(4, (want_on_37 >> 8) & 0xFF), (5, want_on_37 & 0xFF)]
    )
    results.append((
        ok_inc,
        f"Unicorn C.Fn INC 切开关 {spec.key_on_value-1}→{spec.key_on_value} 即时写入 KEY^37=0x{want_on_37:04X}"
        if ok_inc else f"C.Fn INC 即时生效失败：after={after_inc}, rw={rw_inc}",
    ))

    # dec: ON -> (ON-1)，立即回退原厂 ID=37 的同步字
    want_id37 = ID_NUMERATOR // 38
    after_dec, rw_dec = _run_cfn_handler(
        spec, patched, h.dec_entry, sw, {sw: spec.key_on_value, id_idx: 37}
    )
    ok_dec = (
        after_dec[sw] == spec.key_on_value - 1
        and rw_dec == [(4, (want_id37 >> 8) & 0xFF), (5, want_id37 & 0xFF)]
    )
    results.append((
        ok_dec,
        f"Unicorn C.Fn DEC 关开关 {spec.key_on_value}→{spec.key_on_value-1} 即时恢复原厂 ID=37 (0x{want_id37:04X})"
        if ok_dec else f"C.Fn DEC 即时生效失败：after={after_dec}, rw={rw_dec}",
    ))

    # 官方 ID 项修改：开关=0 时修改 ID 37->38 立即写入 50024//39（证明官方 ID 完好）
    want_id38 = ID_NUMERATOR // 39
    after_id, rw_id = _run_cfn_handler(
        spec, patched, h.inc_entry, id_idx, {sw: 0, id_idx: 37}
    )
    ok_id = (
        after_id[id_idx] == 38
        and rw_id == [(4, (want_id38 >> 8) & 0xFF), (5, want_id38 & 0xFF)]
    )
    results.append((
        ok_id,
        f"Unicorn 官方 C.Fn ID 项 37→38 仍即时生效 (0x{want_id38:04X})，未受补丁破坏"
        if ok_id else f"官方 ID 项异常：after={after_id}, rw={rw_id}",
    ))

    # 原厂对照：原厂镜像修改被复用开关项不会调用 SYNC_FN
    if orig_data is not None:
        _, rw_orig_sw = _run_cfn_handler(
            spec, orig_data, h.inc_entry, sw, {sw: spec.key_on_value - 1, id_idx: 37}
        )
        ok_ctrl = len(rw_orig_sw) == 0
        results.append((
            ok_ctrl,
            "Unicorn 原厂对照：原厂修改复用项不会刷新同步字（补丁 gate 生效）"
            if ok_ctrl else f"原厂对照异常：rw={rw_orig_sw}",
        ))

    # 5e. 机型专属读者屏蔽 / 静默清零验证
    if spec.reader_verify is not None:
        results.extend(spec.reader_verify(patched, orig_data))

    # 5f. 可选增强（1/1024、1/512 向后兼容、机内 UI 重构）Unicorn 实测验证
    if spec.options_verifier is not None:
        results.extend(spec.options_verifier(patched, orig_data, opts))
    elif opts.get("unlock_512") and spec.unlock_512_verifier is not None:
        results.extend(spec.unlock_512_verifier(patched, orig_data))

    # 5g. CC2500 三层抗重放 Unicorn 端到端实测验证
    if opts.get("anti_replay") and spec.anti_replay is not None:
        results.extend(verify_antireplay(spec, patched, orig_data, key, opts))

    return results


def _trace_mx_gpio(g: MxGpioCompactSpec, image: bytes, base: int) -> tuple[int, list, list, list]:
    """在 Unicorn 中执行一次 MX_GPIO_Init，采集 (AHBENR, WritePin, GPIO_Init, NVIC)。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2  # type: ignore

    wp: list[tuple[int, int, int]] = []
    gi: list[tuple[int, tuple[int, ...]]] = []
    nv: list[tuple] = []

    def _wp(uc):
        wp.append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1) & 0xFFFF, uc.reg_read(UC_ARM_REG_R2) & 0xFF))

    def _gi(uc):
        p = uc.reg_read(UC_ARM_REG_R0)
        s = uc.reg_read(UC_ARM_REG_R1)
        gi.append((p, struct.unpack("<4I", bytes(uc.mem_read(s, 16)))))

    def _pr(uc):
        nv.append(("prio", uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)))

    def _en(uc):
        nv.append(("en", uc.reg_read(UC_ARM_REG_R0)))

    mu = run_uc_call(
        image,
        g.fn_addr,
        stubs={g.write_pin_fn: _wp, g.gpio_init_fn: _gi, g.nvic_set_prio_fn: _pr, g.nvic_enable_fn: _en},
        base=base,
    )
    ahb = struct.unpack("<I", bytes(mu.mem_read(0x40021014, 4)))[0]
    return ahb, wp, gi, nv


def verify_antireplay(
    spec: Cm0FlashSpec,
    patched: bytes,
    orig_data: bytes | None,
    key: int,
    opts: dict,
) -> list[tuple[bool, str]]:
    """Unicorn 端到端实测 CC2500 三层抗重放（SPECK-64/128、白化、频偏、防盲闪、重放/篡改/重同步/4机位）。"""
    from unicorn.arm_const import (  # type: ignore
        UC_ARM_REG_CPSR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
    )

    ar = spec.anti_replay
    assert ar is not None
    _, addrs = build_antireplay_patches(spec, orig_data if orig_data is not None else b"", key, opts)
    res: list[tuple[bool, str]] = []

    # 1) MX_GPIO_Init 逐调用等价性证明
    if ar.mx_gpio_compact is not None and orig_data is not None:
        g = ar.mx_gpio_compact
        o_tr = _trace_mx_gpio(g, orig_data, spec.base)
        p_tr = _trace_mx_gpio(g, patched, spec.base)
        ok_mx = o_tr == p_tr
        res.append((
            ok_mx,
            f"Unicorn 抗重放 MX_GPIO_Init 压缩等价证明 (0x{g.fn_addr:08X}): AHBENR=0x{p_tr[0]:08X}, "
            f"WritePin={len(p_tr[1])}, GPIO_Init={len(p_tr[2])}, NVIC={len(p_tr[3])} 逐调用 100% 一致"
            if ok_mx else f"MX_GPIO_Init 不一致: orig={o_tr[0]:#x}/{len(o_tr[1])}/{len(o_tr[2])}, pat={p_tr[0]:#x}/{len(p_tr[1])}/{len(p_tr[2])}",
        ))

    # 2) CC2500_Init 47 寄存器 + PATABLE + 冷启动清零与热重调保活 last_ctr
    rw_init: list[tuple[int, int]] = []
    cw_init: list[int] = []
    dl_init: list[int] = []
    mu_init = run_uc_call(
        patched,
        ar.cc_init_fn,
        ram_init={ar.state_addr: b"\xAA" * 44},
        stubs={
            spec.write_reg: lambda uc: rw_init.append((uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF)),
            spec.write_cmd: lambda uc: cw_init.append(uc.reg_read(UC_ARM_REG_R0) & 0xFF),
            spec.delay_us: lambda uc: dl_init.append(uc.reg_read(UC_ARM_REG_R0)),
        },
        base=spec.base,
    )
    init_regs_47 = ar.init_regs_47 if ar.init_regs_47 else _CC2500_INIT_REGS_47
    want_init_rw = [(i, init_regs_47[i]) for i in range(47)] + [(0x7E, 0xFE)]
    ar_zero = bytes(mu_init.mem_read(ar.state_addr, 40)) == b"\x00" * 40
    ar_magic = struct.unpack("<I", bytes(mu_init.mem_read(ar.state_addr + 40, 4)))[0]
    # 二次热重调：魔数已就位时绝不清零 last_ctr/tx_ctr，但必须重置 ar_phy_active=0 以重新施加 AR 物理层
    warm_state = bytearray(44)
    warm_state[3] = 1
    struct.pack_into("<I", warm_state, 4, 0x00012345)
    struct.pack_into("<I", warm_state, 36, 0x00000077)
    struct.pack_into("<I", warm_state, 40, 0x41524D39)
    rw_warm: list[tuple[int, int]] = []
    mu_warm = run_uc_call(
        patched,
        ar.cc_init_fn,
        ram_init={ar.state_addr: bytes(warm_state)},
        stubs={
            spec.write_reg: lambda uc: rw_warm.append((uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF)),
            spec.write_cmd: lambda uc: None,
            spec.delay_us: lambda uc: None,
        },
        base=spec.base,
    )
    warm_after = bytes(mu_warm.mem_read(ar.state_addr, 44))
    ok_warm = (
        rw_warm == want_init_rw
        and warm_after[3] == 0
        and struct.unpack_from("<I", warm_after, 4)[0] == 0x00012345
        and struct.unpack_from("<I", warm_after, 36)[0] == 0x00000077
        and struct.unpack_from("<I", warm_after, 40)[0] == 0x41524D39
    )
    ok_init = (
        rw_init == want_init_rw
        and cw_init == [0x33, 0x39]
        and dl_init == [1000, 1000]
        and ar_zero
        and ar_magic == 0x41524D39
        and ok_warm
    )
    res.append((
        ok_init,
        f"Unicorn 抗重放 CC2500_Init (0x{ar.cc_init_fn:08X}): 冷启动清零+写魔数 0x41524D39，热重调保活 last_ctr 并重置 PHY 标志"
        if ok_init else f"CC2500_Init 异常: len(rw)={len(rw_init)}, cw={cw_init}, dl={dl_init}, zero={ar_zero}, magic={ar_magic:#x}, warm={ok_warm}",
    ))

    # 3) PHY 切换（KEY=2 启用白化/12B/频偏 + KEY=2->0 恢复原厂）
    fixed = opts.get("stock_cfn", False)

    def flag_ram(mode: int) -> dict[int, bytes]:
        # 固定模式直接读取镜像中的常量，不能用仿真初始化覆盖 ROM。
        return {} if fixed else {spec.key_flag_addr: bytes([mode])}

    ch_test = 6   # Godox CH7 (0-indexed 6)
    id_test = 37
    f_off = ar.freq_tbl_addr - spec.base
    stock_f = (patched[f_off + ch_test], patched[f_off + 32 + ch_test], patched[f_off + 64 + ch_test])
    ar_f = antireplay.apply_cc2500_freq_offset(*stock_f, key)

    rw_ar: list[tuple[int, int]] = []
    cw_ar: list[int] = []
    mu_ar = run_uc_call(
        patched,
        spec.sync_fn,
        regs={UC_ARM_REG_R0: id_test},
        ram_init={**flag_ram(2), ar.ch_addr: bytes([ch_test]), ar.state_addr: b"\x00" * 40},
        stubs={
            spec.write_reg: lambda uc: rw_ar.append((uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF)),
            spec.write_cmd: lambda uc: cw_ar.append(uc.reg_read(UC_ARM_REG_R0) & 0xFF),
            spec.delay_us: lambda uc: None,
        },
        base=spec.base,
    )
    rm_ar = dict(rw_ar)
    want_sync = common.private_sync(key, id_test)
    ok_enter = (
        rm_ar.get(4) == (want_sync >> 8)
        and rm_ar.get(5) == (want_sync & 0xFF)
        and (rm_ar.get(0x0D), rm_ar.get(0x0E), rm_ar.get(0x0F)) == ar_f
        and rm_ar.get(0x08) == 0x40
        and rm_ar.get(0x06) == 12
        and cw_ar == [0x33]
        and mu_ar.mem_read(ar.state_addr + 3, 1)[0] == 1
    )

    # 切回 KEY=0（ar_phy_active==1 -> 自动恢复原厂 FREQ / PKTCTRL0=0 / PKTLEN=4）
    rw_exit: list[tuple[int, int]] = []
    cw_exit: list[int] = []
    mu_exit = run_uc_call(
        patched,
        spec.sync_fn,
        regs={UC_ARM_REG_R0: id_test},
        ram_init={**flag_ram(0), ar.ch_addr: bytes([ch_test]), ar.state_addr + 3: b"\x01"},
        stubs={
            spec.write_reg: lambda uc: rw_exit.append((uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF)),
            spec.write_cmd: lambda uc: cw_exit.append(uc.reg_read(UC_ARM_REG_R0) & 0xFF),
            spec.delay_us: lambda uc: None,
        },
        base=spec.base,
    )
    rm_ex = dict(rw_exit)
    want_orig_sync = ID_NUMERATOR // (id_test + 1)
    ok_exit = (
        rm_ex.get(4) == (want_orig_sync >> 8)
        and rm_ex.get(5) == (want_orig_sync & 0xFF)
        and (rm_ex.get(0x0D), rm_ex.get(0x0E), rm_ex.get(0x0F)) == stock_f
        and rm_ex.get(0x08) == 0x00
        and rm_ex.get(0x06) == 4
        and cw_exit == [0x33]
        and mu_exit.mem_read(ar.state_addr + 3, 1)[0] == 0
    )
    if fixed:
        ok_exit = rm_ex == rm_ar and cw_exit == cw_ar and mu_exit.mem_read(ar.state_addr + 3, 1)[0] == 1
    res.append((
        ok_enter and ok_exit,
        f"Unicorn 抗重放 PHY 切换：KEY=2 启用 PKTCTRL0=0x40+PKTLEN=12+频偏({antireplay.derive_cc2500_freq_delta(key):+d})+SCAL，"
        + ("重复同步仍保持 AR" if fixed else "切回 KEY=0 自动还原原厂 4B/0x00/原频点")
        if (ok_enter and ok_exit) else f"PHY 切换异常: enter={ok_enter}({rm_ar}), exit={ok_exit}({rm_ex})",
    ))

    # 4) 封堵 PKTLEN=1 与 0x1A 预备态盲闪
    rw_p2: list[tuple[int, int]] = []
    rw_p1: list[tuple[int, int]] = []
    run_uc_call(
        patched, addrs["ar_write_pktlen"],
        regs={UC_ARM_REG_R0: 6, UC_ARM_REG_R1: 1},
        ram_init=flag_ram(2),
        stubs={spec.write_reg: lambda uc: rw_p2.append((uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF))},
        base=spec.base,
    )
    run_uc_call(
        patched, addrs["ar_write_pktlen"],
        regs={UC_ARM_REG_R0: 6, UC_ARM_REG_R1: 1},
        ram_init=flag_ram(1),
        stubs={spec.write_reg: lambda uc: rw_p1.append((uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF))},
        base=spec.base,
    )
    reg_id_1a = {4: UC_ARM_REG_R4, 5: UC_ARM_REG_R5, 6: UC_ARM_REG_R6}[ar.rx_1a_reg]
    flag_buf = 0x20003B00
    mu_1a_blk = run_uc_call(
        patched, addrs["ar_chk_1a"],
        regs={reg_id_1a: flag_buf, UC_ARM_REG_R6: 0x55 if ar.rx_1a_sets_r6_zero else flag_buf},
        ram_init={**flag_ram(2), flag_buf: b"\x1A"},
        base=spec.base,
    )
    mu_1a_ok = run_uc_call(
        patched, addrs["ar_chk_1a"],
        regs={reg_id_1a: flag_buf, UC_ARM_REG_R6: 0x55 if ar.rx_1a_sets_r6_zero else flag_buf},
        ram_init={**flag_ram(1), flag_buf: b"\x1A"},
        base=spec.base,
    )
    if ar.rx_1a_sets_r6_zero:
        ok_1a = (
            mu_1a_blk.reg_read(UC_ARM_REG_R0) == 0 and mu_1a_blk.reg_read(UC_ARM_REG_R6) == 0
            and mu_1a_ok.reg_read(UC_ARM_REG_R0) == (0 if fixed else 0x1A) and mu_1a_ok.reg_read(UC_ARM_REG_R6) == 0
        )
    else:
        z_blk = (mu_1a_blk.reg_read(UC_ARM_REG_CPSR) >> 30) & 1
        z_ok = (mu_1a_ok.reg_read(UC_ARM_REG_CPSR) >> 30) & 1
        ok_1a = (z_blk == 0 and z_ok == (0 if fixed else 1))
    ok_blind = (rw_p2 == [(6, 12)] and rw_p1 == [(6, 12 if fixed else 1)] and ok_1a)
    res.append((
        ok_blind,
        f"Unicorn 抗重放防盲闪封堵：KEY=2 锁定 PKTLEN=12 ({len(ar.pktlen_write_sites)} 处) 且拦截 0x1A 盲闪"
        if ok_blind else f"防盲闪封堵失败: p2={rw_p2}, p1={rw_p1}, ok_1a={ok_1a}",
    ))

    # 5) 12B SPECK-64/128 接收端全场景实测（奇数地址 buf4 + antireplay.pack_secure_frame 跨验）
    buf4_odd = 0x20003B03  # 故意使用奇地址，实证 Cortex-M0 逐字节写零对齐异常
    ar_ram = bytearray(40)

    def _rx_step(frame12: bytes, *, flag_v: int = 2, ch0: int = ch_test, rf_id: int = id_test) -> tuple[bytes, bytes, int]:
        nonlocal ar_ram
        rf_len = [0]

        def _rfifo(uc):
            dst = uc.reg_read(UC_ARM_REG_R0)
            n = uc.reg_read(UC_ARM_REG_R1)
            rf_len[0] = n
            uc.mem_write(dst, frame12[:n])

        mu = run_uc_call(
            patched, addrs["ar_rx_hook"],
            regs={UC_ARM_REG_R0: buf4_odd, UC_ARM_REG_R1: 4},
            ram_init={
                **flag_ram(flag_v),
                ar.ch_addr: bytes([ch0]),
                ar.id_addr: bytes([rf_id]),
                ar.state_addr: bytes(ar_ram),
                buf4_odd: b"\xEE\xEE\xEE\xEE",
            },
            stubs={ar.read_fifo_fn: _rfifo},
            base=spec.base,
        )
        ar_ram = bytearray(mu.mem_read(ar.state_addr, 40))
        return bytes(mu.mem_read(buf4_odd, 4)), bytes(ar_ram), rf_len[0]

    p_fire = bytes([0xD5, 0x09, 0x00, 0x00])
    p_pwr = bytes([0xA9, 0x0A, 0xBC, 0x64])
    f1 = antireplay.pack_secure_frame(key, p_fire, 1, tx_id=0, channel=ch_test + 1, rf_id=id_test)
    # 5.1 正常接收 ctr=1
    out1, st1, n1 = _rx_step(f1)
    # 5.2 立即重放 ctr=1 -> 拦截 + ATK=1, atk_count=1
    out2, st2, _ = _rx_step(f1)
    # 5.3 篡改 1 bit -> 拦截 + atk_count=2
    f_bad = bytearray(f1); f_bad[0] ^= 0x01
    out3, st3, _ = _rx_step(bytes(f_bad))
    # 5.4 错信道重放 -> 拦截 + atk_count=3
    out4, st4, _ = _rx_step(f1, ch0=ch_test + 1)
    # 5.5 丢 2000 包（ctr=2001 <= 1+4096）-> 正常解密
    f_gap = antireplay.pack_secure_frame(key, p_pwr, 2001, tx_id=0, channel=ch_test + 1, rf_id=id_test)
    out5, st5, _ = _rx_step(f_gap)
    # 5.6 超窗 >4096（ctr=8000 -> 装填 cand 不闪也不增 ATK；ctr=8001 -> KeeLoq 双帧重同步放行！）
    f_far1 = antireplay.pack_secure_frame(key, p_fire, 8000, tx_id=0, channel=ch_test + 1, rf_id=id_test)
    f_far2 = antireplay.pack_secure_frame(key, p_fire, 8001, tx_id=0, channel=ch_test + 1, rf_id=id_test)
    out6, st6, _ = _rx_step(f_far1)
    out7, st7, _ = _rx_step(f_far2)
    # 5.7 独立 4 机位 TX_ID=1 (ctr=5) 与 TX_ID=0 (8001) 互不干扰
    f_tx1 = antireplay.pack_secure_frame(key, p_pwr, 5, tx_id=1, channel=ch_test + 1, rf_id=id_test)
    out8, st8, _ = _rx_step(f_tx1)
    # 5.8 KEY=1 非抗重放态直通原厂 4B ReadFIFO
    if not fixed:
        out_byp, _, n_byp = _rx_step(p_fire + b"\x00" * 8, flag_v=1)
        bypass_ok = n_byp == 4 and out_byp == p_fire
    else:
        # 在独立窗口确认原厂明文帧不能直通，不扰动下面的重放计数。
        saved = ar_ram
        ar_ram = bytearray(40)
        out_byp, _, n_byp = _rx_step(p_fire + b"\x00" * 8)
        bypass_ok = n_byp == 12 and out_byp[0] == 0
        ar_ram = saved
    # 5.9 24-bit 顶格防永锁拦截 (ctr >= 0xFFFF00 即使 MAC 合法也拒收并触发 ATK，绝不锁死计数器)
    f_top = antireplay.pack_secure_frame(key, p_fire, antireplay.MAX_SAFE_CTR, tx_id=0, channel=ch_test + 1, rf_id=id_test)
    out_top, st_top, _ = _rx_step(f_top)

    lctr = struct.unpack_from("<4I", st_top, 4)
    cctr = struct.unpack_from("<4I", st_top, 20)
    ok_rx = (
        n1 == 12 and out1 == p_fire and st1[0] == 0 and st1[1] == 0
        and out2[0] == 0 and st2[0] == 1 and st2[1] == 1
        and out3[0] == 0 and st3[1] == 2
        and out4[0] == 0 and st4[1] == 3
        and out5 == p_pwr and st5[1] == 3
        and out6[0] == 0 and struct.unpack_from("<I", st6, 20)[0] == 8000 and st6[1] == 3
        and out7 == p_fire and st7[2] == 1 and struct.unpack_from("<I", st7, 20)[0] == 0
        and out8 == p_pwr and lctr[0] == 8001 and lctr[1] == 5 and cctr[0] == 0
        and bypass_ok
        and out_top[0] == 0 and st_top[0] == 1 and st_top[1] == 4
    )
    res.append((
        ok_rx,
        f"Unicorn 抗重放 12B SPECK-64/128 RX 全场景：正常解密/重放拦截+ATK/篡改&错信道拦截/丢2000包/"
        f"KeeLoq双帧重同步(8000->8001)/4机位隔离(slot0={lctr[0]},slot1={lctr[1]})/顶格0xFFFF00防永锁 全部通过"
        if ok_rx else f"RX 验签异常: o1={out1.hex()}, st2={st2[:4].hex()}, o5={out5.hex()}, o6={out6[0]}, o7={out7.hex()}, o8={out8.hex()}, top=({out_top[0]},{st_top[:4].hex()}), lctr={lctr}, n_byp={n_byp}",
    ))

    if not fixed:
        res.append(_verify_ar_menu(spec, patched, ar, ch_test, id_test))

    # 7) 可选 Master TX 12B SPECK 封包 + TX->RX 真机闭环互通验证（TT350P / V860II-N G3）
    if ar.write_fifo_fn and ar.tx_send4_bl_addr:
        tx_id = int(opts.get("tx_id", 0)) & 0x03
        tx_buf = ar.tx_buf_addr
        tx4_entry = ar.tx_send4_entry or (ar.tx_send4_bl_addr - 6)
        tx2_entry = ar.tx_send2_entry or (ar.tx_send2_bl_addr - 6)
        tx_frames: list[bytes] = []
        tx_dly: list[int] = []

        def _wfifo(uc):
            src = uc.reg_read(UC_ARM_REG_R0)
            n = uc.reg_read(UC_ARM_REG_R1)
            tx_frames.append(bytes(uc.mem_read(src, n)))

        tx_stubs = {
            ar.write_fifo_fn: _wfifo,
            spec.write_cmd: lambda uc: None,
            spec.delay_us: lambda uc: tx_dly.append(uc.reg_read(UC_ARM_REG_R0)),
        }
        for est in ar.tx_extra_stubs:
            tx_stubs[est] = lambda uc: None

        # Send4B (0xA9) & Send2B (0xD5)
        st_tx = bytearray(40)
        mu_tx4 = run_uc_call(
            patched, tx4_entry,
            ram_init={
                **flag_ram(2), ar.ch_addr: bytes([ch_test]), ar.id_addr: bytes([id_test]),
                ar.state_addr: bytes(st_tx), tx_buf: p_pwr,
            },
            stubs=tx_stubs,
            base=spec.base,
        )
        st_tx = bytearray(mu_tx4.mem_read(ar.state_addr, 40))
        mu_tx2 = run_uc_call(
            patched, tx2_entry,
            ram_init={
                **flag_ram(2), ar.ch_addr: bytes([ch_test]), ar.id_addr: bytes([id_test]),
                ar.state_addr: bytes(st_tx), tx_buf: b"\xD5\x09\xAA\xBB",
            },
            stubs=tx_stubs,
            base=spec.base,
        )
        u4 = antireplay.unpack_secure_frame(key, tx_frames[0], channel=ch_test + 1, rf_id=id_test) if len(tx_frames) >= 1 else {"ok": False}
        u2 = antireplay.unpack_secure_frame(key, tx_frames[1], channel=ch_test + 1, rf_id=id_test) if len(tx_frames) >= 2 else {"ok": False}
        # 端到端闭环：直接把 Master TX 产出的 12B 帧喂给灯端 ar_rx_hook 解密！
        ar_ram = bytearray(40)
        rx_loop1, _, _ = _rx_step(tx_frames[0]) if len(tx_frames) >= 1 else (b"", b"", 0)
        rx_loop2, _, _ = _rx_step(tx_frames[1]) if len(tx_frames) >= 2 else (b"", b"", 0)
        ok_tx = (
            len(tx_frames) == 2 and len(tx_frames[0]) == 12 and len(tx_frames[1]) == 12
            and u4.get("ok") and u4["payload4"] == p_pwr and u4["ctr"] == 1 and u4["tx_id"] == tx_id
            and u2.get("ok") and u2["payload4"] == p_fire and u2["ctr"] == 2 and u2["tx_id"] == tx_id
            and rx_loop1 == p_pwr and rx_loop2 == p_fire
            and tx_dly == [1000, 1000]
        )
        res.append((
            ok_tx,
            f"Unicorn 抗重放 Master TX->RX 闭环互通：Send4B(ctr=1)/Send2B(ctr=2) 12B 封包+1000us 空口延时+灯端零误差解密"
            if ok_tx else f"Master TX 闭环失败: u4={u4}, u2={u2}, rx1={rx_loop1.hex()}, rx2={rx_loop2.hex()}, dly={tx_dly}",
        ))

    return res


def _verify_ar_menu(spec, patched, ar, ch_test, id_test) -> tuple[bool, str]:
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1  # type: ignore

    # 6) C.Fn 3 态切换：1(ON) -> 2(抗重放) 即时激活 PHY，2(抗重放) -> 1(ON) 即时还原 PHY
    h = spec.cfn_handlers
    sw = spec.cfn_switch_idx
    id_idx = spec.cfn_id_idx
    after_12, rw_12 = _run_cfn_handler(spec, patched, h.inc_entry, sw, {sw: 1, id_idx: id_test})
    rm_12 = dict(rw_12)
    # DEC 2->1 需要 ar_phy_active==1 才能验证恢复原厂 PHY
    orig_init_ram = h.init_ram
    ram_dec21: dict[int, bytes] = {
        h.ui_base + h.off_open: b"\x01",
        h.ui_base + h.off_edit: b"\x01",
        h.ui_base + h.off_item: bytes([sw]),
        spec.key_flag_addr: b"\x02",
        spec.settings_base + id_idx: bytes([id_test]),
        ar.ch_addr: bytes([ch_test]),
        ar.state_addr + 3: b"\x01",
    }
    for addr_i, data_i in orig_init_ram:
        ram_dec21[addr_i] = data_i
    rw_21: list[tuple[int, int]] = []
    stubs_21: dict[int, Callable] = {
        spec.write_reg: lambda uc: rw_21.append((uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF)),
        spec.write_cmd: lambda uc: None,
        spec.delay_us: lambda uc: None,
    }
    for st in h.stubs:
        stubs_21[st] = lambda uc: None
    mu_21 = run_uc_call(patched, h.dec_entry, ram_init=ram_dec21, stubs=stubs_21, base=spec.base)
    sw_after_21 = mu_21.mem_read(spec.key_flag_addr, 1)[0]
    rm_21 = dict(rw_21)
    ok_cfn3 = (
        after_12[sw] == 2 and rm_12.get(0x08) == 0x40 and rm_12.get(0x06) == 12
        and sw_after_21 == 1 and rm_21.get(0x08) == 0x00 and rm_21.get(0x06) == 4
    )
    return (
        ok_cfn3,
        f"Unicorn C.Fn KEY 3 态切换：INC 1->2 即时激活 12B+白化，DEC 2->1 即时切回 4B+普通 KEY"
        if ok_cfn3 else f"C.Fn 3 态切换异常: 1->2=({after_12[sw]}, {rm_12}), 2->1=({sw_after_21}, {rm_21})",
    )
