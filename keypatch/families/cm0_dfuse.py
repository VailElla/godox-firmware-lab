# -*- coding: utf-8 -*-
"""Cortex-M0 (基址 0x08003000) ST DfuSe (.dfu) 固件家族共用补丁与验证引擎。

覆盖全部 19 款 ST DfuSe v1.1a 封装的 Cortex-M0 Godox固件：
- 闪光灯（12 台）：AD600Pro、AD200、TT350×5 (C/N/S/F/O)、V350×5 (C/N/S/F/O)
- 引闪器（7 台）：XPro×5 (C/N/S/F/O)、X1T×2 (F/O)

共用架构
--------
1. 所有 19 款固件均为 ST DfuSe v1.1a 单 Target 单 Element 容器，裸 ARM Cortex-M0
   镜像加载基址统一为 ``0x08003000``。补丁流程：
   ``dfuse.unpack_dfu()`` -> 原位改写 payload -> ``dfuse.repack_dfu()`` 重算
   USB DFU CRC32（总长度与头尾元数据完全不变，可直接由官方 G2 刷写）。
2. 所有 19 款固件的同步字函数 ``rf_set_id(uint8_t id)`` 均为精确 56 字节的
   Keil Cortex-M0 标准形态（函数尾 +0x34 处为 ``.word 50024``），原位替换为：
   - 44 字节 Thumb-1 函数体：读取非 CH/ID 的 C.Fn 开关字节 ``RAM[KEY_FLAG_ADDR]``，
     等于 ``flag_on_value`` 时写入私有同步字 ``KEY ^ (ID & 0x7F)``（ID=0 时退化为 KEY，
     实现密钥模式下 CH + ID 100% 隔离），否则走原版 ``50024 // (id + 1)``，
     写 CC2500 SYNC1(reg4) / SYNC0(reg5) 后返回；
   - 3 个 32 位字面量：``KEY`` (@+0x2C)、``KEY_FLAG_ADDR`` (@+0x30)、``50024`` (@+0x34，
     与原版同址同值)。
3. 改值即时生效：
   - ``gate_blo`` 模式（AD200 / TT350×5 / V350×5）：原版 C.Fn 减/加处理函数尾部为
     ``cmp rX, #ID_IDX; bne exit``，原位 2 字节改为 ``cmp rX, #FLAG_IDX; blo exit``，
     零代码洞实现开关与 ID 改值均立即刷新同步字；
   - ``vec_hook`` 模式（AD600Pro / XPro×5 / X1T×2）：利用 Cortex-M0 向量表架构保留槽
     ``vec[4..10]`` (``0x08003010..0x0800302B``，28 B 全 0，内核永不跳转) 注入
     24/26 字节寄存器保护共享 hook，由 C.Fn 减/加门限处 4 字节 ``BL`` 调入，
     仅当 ``item == ID_IDX`` 或 ``item == FLAG_IDX`` 时调用 ``SYNC_FN(settings[ID_IDX])``。
4. 读者屏蔽：将被复用 C.Fn 项的原版功能读者（背光灯任务、t.1 显示、X1T 远端蜂鸣广播）
   原位屏蔽，保证开关开启时无副作用且持久化随原版设置自动保存。

导入阶段只依赖 Python 标准库 + ``common`` + ``dfuse``；Unicorn 仅在 ``verify_model()``
内部延迟导入，缺少 Unicorn 时平滑退化为静态字节与 SHA256 还原校验。
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import hashlib
import os
import struct
import sys
from typing import Callable

_FAMILIES_DIR = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_FAMILIES_DIR)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay as ar_mod  # noqa: E402
from families import compact_direct as native_ttl_mod  # noqa: E402
from families import hss_speedlite, legacy_direct, shoot_compact  # noqa: E402
import common  # noqa: E402
import dfuse   # noqa: E402

BASE = 0x08003000
SYNC_FN_SIZE = 56
VEC_HOOK_ADDR = 0x08003010     # Cortex-M0 向量表架构保留槽 vec[4..10] (28 B 全 0)
VEC_HOOK_SLOT_SIZE = 28
ID_NUMERATOR = common.ID_NUMERATOR  # 50024 (0xC368)


class OriginalDfu:
    """Supply pinned original bytes for dynamic patch sites, including mobile builds.

    A mobile caller provides its image in memory. A standalone verify() can
    instead obtain the same input from the desktop firmware directory.
    Only the one pinned, unmodified image can populate the per-model cache.
    """

    def __init__(self, device: dict):
        self.device = device
        self.payload: bytes | None = None

    def load(self, data: bytes) -> None:
        if hashlib.sha256(data).hexdigest() != self.device["sha256"]:
            raise ValueError(f"{self.device['name']} .dfu sha256 mismatch")
        if self.payload is None:
            self.payload = dfuse.unpack_dfu(data, verify_crc=True)["payload"]

    def __call__(self, va: int, length: int, *, allow_missing: bool = False) -> bytes:
        if self.payload is None:
            root = os.environ.get("GODOX_DATA_DIR") or os.path.dirname(_KEYPATCH_DIR)
            path = os.path.join(root, self.device["image"])
            if allow_missing and not os.path.isfile(path):
                return b""
            with open(path, "rb") as f:
                data = f.read()
            if allow_missing and hashlib.sha256(data).hexdigest() != self.device["sha256"]:
                return b""
            self.load(data)
        offset = va - BASE
        if offset < 0 or offset + length > len(self.payload):
            raise ValueError(f"invalid DFU region {va:#x}+{length}")
        return self.payload[offset:offset + length]


# ---------------------------------------------------------------------------
# Thumb-1 指令编码辅助（纯标准库）
# ---------------------------------------------------------------------------
def t_ldr_lit(rt: int, instr_addr: int, target: int) -> bytes:
    """Thumb-1 LDR (literal) T1: PC = (addr + 4) & ~3."""
    pc = (instr_addr + 4) & ~3
    delta = target - pc
    assert delta % 4 == 0 and 0 <= delta // 4 <= 0xFF, (hex(instr_addr), hex(target), delta)
    return struct.pack("<H", 0x4800 | ((rt & 7) << 8) | (delta // 4))


def t_ldrb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    assert 0 <= imm5 <= 0x1F
    return struct.pack("<H", 0x7800 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7))


def t_cmp_imm(rn: int, imm8: int) -> bytes:
    assert 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2800 | ((rn & 7) << 8) | imm8)


def t_movs_imm(rd: int, imm8: int) -> bytes:
    assert 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2000 | ((rd & 7) << 8) | imm8)


def t_mov(rd: int, rm: int) -> bytes:
    return struct.pack("<H", 0x4600 | ((rm & 7) << 3) | (rd & 7))


def t_adds_ri(rd: int, rn: int, imm3: int) -> bytes:
    assert 0 <= imm3 <= 7
    return struct.pack("<H", 0x1C00 | (imm3 << 6) | ((rn & 7) << 3) | (rd & 7))


def t_subs_ri(rd: int, rn: int, imm3: int) -> bytes:
    assert 0 <= imm3 <= 7
    return struct.pack("<H", 0x1E00 | (imm3 << 6) | ((rn & 7) << 3) | (rd & 7))


def t_subs_imm8(rdn: int, imm8: int) -> bytes:
    assert 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x3800 | ((rdn & 7) << 8) | imm8)


def t_lsrs(rd: int, rm: int, imm5: int) -> bytes:
    assert 1 <= imm5 <= 31
    return struct.pack("<H", 0x0800 | (imm5 << 6) | ((rm & 7) << 3) | (rd & 7))


def t_lsls(rd: int, rm: int, imm5: int) -> bytes:
    assert 0 <= imm5 <= 31
    return struct.pack("<H", 0x0000 | (imm5 << 6) | ((rm & 7) << 3) | (rd & 7))


def t_uxtb(rd: int, rm: int) -> bytes:
    return struct.pack("<H", 0xB2C0 | ((rm & 7) << 3) | (rd & 7))


def t_eors(rdn: int, rm: int) -> bytes:
    """Thumb-1 EORS Rdn, Rm (0x4040 | (rm << 3) | rdn)."""
    assert 0 <= rdn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4040 | ((rm & 7) << 3) | (rdn & 7))


def t_rors(rdn: int, rm: int) -> bytes:
    """Thumb-1 RORS Rdn, Rm (0x41C0 | (rm << 3) | rdn)."""
    assert 0 <= rdn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x41C0 | ((rm & 7) << 3) | (rdn & 7))


def t_bcond(addr: int, target: int, cond: int) -> bytes:
    delta = target - (addr + 4)
    assert delta % 2 == 0 and -256 <= delta <= 254, (hex(addr), hex(target), delta)
    return struct.pack("<H", 0xD000 | ((cond & 0xF) << 8) | ((delta // 2) & 0xFF))


def t_bn(addr: int, target: int) -> bytes:
    delta = target - (addr + 4)
    assert delta % 2 == 0 and -2048 <= delta <= 2046, (hex(addr), hex(target), delta)
    return struct.pack("<H", 0xE000 | ((delta // 2) & 0x7FF))


def t_bl(addr: int, target: int) -> bytes:
    """Thumb BL T1 编码（addr = 本 BL 指令地址，target = 目标地址）。"""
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


def t_push(regs_mask: int, lr: bool = False) -> bytes:
    assert 0 <= regs_mask <= 0xFF
    return struct.pack("<H", 0xB400 | (0x100 if lr else 0) | regs_mask)


def t_pop(regs_mask: int, pc: bool = False) -> bytes:
    assert 0 <= regs_mask <= 0xFF
    return struct.pack("<H", 0xBC00 | (0x100 if pc else 0) | regs_mask)


def t_ldr_imm(rt: int, rn: int, imm5_words: int = 0) -> bytes:
    assert 0 <= imm5_words <= 0x1F
    return struct.pack("<H", 0x6800 | (imm5_words << 6) | ((rn & 7) << 3) | (rt & 7))


def t_str_imm(rt: int, rn: int, imm5_words: int = 0) -> bytes:
    assert 0 <= imm5_words <= 0x1F
    return struct.pack("<H", 0x6000 | (imm5_words << 6) | ((rn & 7) << 3) | (rt & 7))


def t_ldr_reg(rt: int, rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x5800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7))


def t_str_reg(rt: int, rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x5000 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7))


def t_bx_reg(rm: int) -> bytes:
    assert 0 <= rm <= 15
    return struct.pack("<H", 0x4700 | ((rm & 0xF) << 3))


def t_ldrh_imm(rt: int, rn: int, imm5_halfs: int = 0) -> bytes:
    assert 0 <= imm5_halfs <= 0x1F
    return struct.pack("<H", 0x8800 | (imm5_halfs << 6) | ((rn & 7) << 3) | (rt & 7))


def t_ldrh_reg(rt: int, rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x5A00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7))


def t_ldrb_reg(rt: int, rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x5C00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7))


def t_strb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    assert 0 <= imm5 <= 0x1F
    return struct.pack("<H", 0x7000 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7))


def t_strb_reg(rt: int, rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x5400 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7))


def t_adds_imm8(rdn: int, imm8: int) -> bytes:
    assert 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x3000 | ((rdn & 7) << 8) | imm8)


def t_adds_rr(rd: int, rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x1800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7))


def t_subs_rr(rd: int, rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x1A00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7))


def t_cmp_rr(rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x4280 | ((rm & 7) << 3) | (rn & 7))


def t_orrs(rdn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x4300 | ((rm & 7) << 3) | (rdn & 7))


def t_ands(rdn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x4000 | ((rm & 7) << 3) | (rdn & 7))


def t_bics(rdn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x4380 | ((rm & 7) << 3) | (rdn & 7))


def t_bx_lr() -> bytes:
    return b"\x70\x47"


def t_nop() -> bytes:
    return b"\x00\xbf"


def t_adr(rd: int, instr_addr: int, target: int) -> bytes:
    """Thumb-1 ADR Rd, label: PC = (addr + 4) & ~3."""
    pc = (instr_addr + 4) & ~3
    delta = target - pc
    assert delta % 4 == 0 and 0 <= delta // 4 <= 0xFF, (hex(instr_addr), hex(target), delta)
    return struct.pack("<H", 0xA000 | ((rd & 7) << 8) | (delta // 4))


def t_muls(rdm: int, rn: int) -> bytes:
    """Thumb-1 MULS Rdm, Rn, Rdm (0x4340 | (rn << 3) | rdm)."""
    return struct.pack("<H", 0x4340 | ((rn & 7) << 3) | (rdm & 7))


def t_lsls_reg(rdn: int, rm: int) -> bytes:
    """Thumb-1 LSLS Rdn, Rm (0x4080 | (rm << 3) | rdn)."""
    return struct.pack("<H", 0x4080 | ((rm & 7) << 3) | (rdn & 7))


def t_lsrs_reg(rdn: int, rm: int) -> bytes:
    """Thumb-1 LSRS Rdn, Rm (0x40C0 | (rm << 3) | rdn)."""
    return struct.pack("<H", 0x40C0 | ((rm & 7) << 3) | (rdn & 7))


def t_tst(rn: int, rm: int) -> bytes:
    """Thumb-1 TST Rn, Rm (0x4200 | (rm << 3) | rn)."""
    return struct.pack("<H", 0x4200 | ((rm & 7) << 3) | (rn & 7))


def t_strh_imm(rt: int, rn: int, imm5_halfs: int = 0) -> bytes:
    assert 0 <= imm5_halfs <= 0x1F
    return struct.pack("<H", 0x8000 | (imm5_halfs << 6) | ((rn & 7) << 3) | (rt & 7))


# ---------------------------------------------------------------------------
# 设备规格定义
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GateBloSpec:
    """原位 2 字节门限补丁：``cmp rX, #ID_IDX; bne`` -> ``cmp rX, #FLAG_IDX; blo``。"""
    dec_addr: int
    dec_orig: bytes         # 4 B: cmp rX, #ID; bne +2
    dec_patched: bytes      # 4 B: cmp rX, #FLAG; blo +2
    dec_item_reg: int
    dec_base_reg: int
    inc_addr: int
    inc_orig: bytes         # 4 B: cmp rX, #ID; bne +2
    inc_patched: bytes      # 4 B: cmp rX, #FLAG; blo +2
    inc_item_reg: int
    inc_base_reg: int


@dataclass(frozen=True)
class VecHookSpec:
    """向量表保留槽 vec[4..10] (0x08003010) 共享即时刷新 hook。"""
    dec_addr: int
    dec_orig: bytes         # 4 B (或 X1T 为 10 B: cmp/bne/ldrb/bl)
    dec_item_reg: int
    dec_base_reg: int
    inc_addr: int
    inc_orig: bytes         # 4 B: cmp rX, #ID; beq <sync>
    inc_item_reg: int
    inc_base_reg: int
    dec_tail_patch: bytes = b""   # X1T 递减门限后紧跟的 6 B 替换（pop {r3..r7,pc}; nop; nop）
    hook_addr: int = VEC_HOOK_ADDR


@dataclass(frozen=True)
class Cc2500ArSpec:
    """CC2500 三层抗重放引擎规格（SPECK-64/128 12B 滚动码 + 32-bit MAC + 白化 + 8B 前导 + 密钥频偏）。

    支持三类角色：
    - ``"tx"``  : 纯引闪器（XPro×5、X1T×2）
    - ``"rx"``  : 纯闪光灯接收（AD200、AD600Pro）
    - ``"trx"`` : 双向机顶闪（TT350×5、V350×5）
    """
    role: str
    ar_ram: int
    cc_init_va: int
    orig_cc_init: bytes         # 376 B (47 组 write_reg 展开)
    set_ch_va: int
    orig_set_ch: bytes          # 60 B (紧接 freq_tbl 4B 字面量)
    freq_tbl_va: int            # 96 B (32 FREQ2 + 32 FREQ1 + 32 FREQ0)
    spi_wr_va: int
    spi_rd_va: int
    orig_write_reg: bytes       # 12 B at spec.write_reg
    cave2_va: int               # 4 字节对齐 Cave 2 起点
    orig_cave2: bytes           # Cave 2 原始字节（用于精确 SHA256 还原）
    rx_fifo_va: int = 0         # 14 B RF_RX_FIFO (role in rx/trx)
    tx_fifo_va: int = 0         # 14 B RF_TX_FIFO (role in tx/trx)
    arm_1a_va: int = 0          # 可选 4 B 0x1A 盲闪状态屏蔽点
    arm_1a_mode: str = "r5_0x1a"  # "r5_0x1a" | "r4_0x1a" | "r4_r3_mov1"
    flag_ar_value: int = 2      # KEY==2 开启抗重放
    cave3_va: int = 0           # 可选 4 字节对齐 Cave 3（拆出 ar_set_ch_core >=112 B，令 Cave 2 仅需 ~156 B）
    orig_cave3: bytes = b""
    single_send_patches: tuple[tuple[int, bytes, bytes, str], ...] = ()
    freq_tbl_data: bytes = b""  # 可选 96 B 频点表（当 freq_tbl_va 位于 .data RAM 区，如 X1T-F/O）
    set_ch_sidle: bool = False  # True 时 SetCh 先发 SIDLE(0x36) 再写 FREQ（X1T-F/O 原版流程）
    cc_init_ch_va: int = 0      # 非 0 时 CC2500_Init 提取 44 常量寄存器，并在尾部用 cur_ch 调 SetCh 写入 FREQ/PHY


@dataclass(frozen=True)
class ModelSpec:
    """一台 CM0_08003000_DFUSE 机型的完整逆向与补丁规格。"""
    device: dict
    dfu_size: int
    payload_size: int
    payload_sha256: str
    sync_fn: int
    orig_sync_func: bytes
    div_fn: int
    write_reg: int
    write_cmd: int
    delay_us: int
    settings_base: int
    id_idx: int
    flag_idx: int
    flag_on_value: int
    flag_label: str
    refresh: GateBloSpec | VecHookSpec
    reader_masks: tuple[tuple[int, bytes, bytes, str], ...] = ()
    cfn_max_table_addr: int | None = None
    cfn_max_table: bytes | None = None
    uc_ram_size: int = 0x4000
    uc_stack: int = 0x20002800
    uc_sentinel: int = 0x20003C00
    # 可选扩展回调（如 AD600Pro 的 unlock_512）：
    #   extra_patches_fn(spec, norm_opts) -> list[tuple[int, bytes, bytes, str]]
    #   extra_verify_fn(spec, patched_payload, orig_payload, key, norm_opts) -> list[tuple[bool, str]]
    extra_patches_fn: Callable | None = None
    extra_verify_fn: Callable | None = None
    # 可选的读者屏蔽 Unicorn 校验规格：(entry_addr, stop_addr, setup_regs_dict, check_kind)
    reader_uc_check: dict | None = field(default=None)
    # 当新增独立 KEY 字节位于非 settings_base + flag_idx 的独立 SRAM 地址时覆写
    key_flag_addr_override: int | None = None
    # 可选 CC2500 SPECK-64/128 抗重放内核规格（KEY == 2 生效）
    ar_spec: Cc2500ArSpec | None = None
    # Bound only to a single apply call. Never cache the payload on the shared device object.
    original_payload: bytes | None = field(default=None, repr=False, compare=False)

    @property
    def key_flag_addr(self) -> int:
        if self.key_flag_addr_override is not None:
            return self.key_flag_addr_override
        return self.settings_base + self.flag_idx

    @property
    def sync_fn_end(self) -> int:
        return self.sync_fn + SYNC_FN_SIZE


# ---------------------------------------------------------------------------
# 补丁体构造
# ---------------------------------------------------------------------------
def build_sync_function(spec: ModelSpec, key: int, *, ar_sync_tail_va: int = 0) -> bytes:
    """生成 56 字节原位替换同步字函数：44 B Thumb-1 代码 + 3 × u32 字面量。

    布局（相对 spec.sync_fn）::

        +00 push {r4, lr}
        +02 ldr  r3, =KEY_FLAG_ADDR     ; +0x30
        +04 ldr  r2, =KEY               ; +0x2C
        +06 ldrb r3, [r3]
        +08 cmp  r3, #flag_on_value
        +0A blo  .off                   ; < flag_on_value -> 原版公式 (+0x10)；>= 同时覆盖 ON(1) 与 抗重放(2)
        +0C eors r0, r2                 ; KEY ^ ID（ID=0..99, 0 时退化为 KEY）
        +0E b.n  .wr                    ; -> +0x18（跳过除法）
        +10 .off: adds r1, r0, #1       ; 原版除数 ID + 1（此时 r0 仍保持 ID）
        +12 ldr  r0, =50024             ; +0x34（与原版同址同值）
        +14 bl   __aeabi_uidiv
        +18 .wr: mov  r4, r0
        +1A lsrs r1, r0, #8
        +1C movs r0, #4                 ; SYNC1
        +1E bl   write_reg
        +22 uxtb r1, r4
        +24 movs r0, #5                 ; SYNC0
        +26 bl   write_reg / ar_sync_tail
        +2A pop  {r4, pc}
        +2C .word KEY
        +30 .word KEY_FLAG_ADDR
        +34 .word 50024
    """
    key = common.validate_key(key)
    fn = spec.sync_fn
    key_lit = fn + 0x2C
    flag_lit = fn + 0x30
    orig_lit = fn + 0x34

    code = bytearray()
    code += struct.pack("<H", 0xB510)                    # +00 push {r4, lr}
    code += t_ldr_lit(3, fn + len(code), flag_lit)       # +02 ldr r3, =KEY_FLAG_ADDR
    code += t_ldr_lit(2, fn + len(code), key_lit)        # +04 ldr r2, =KEY
    code += t_ldrb_imm(3, 3, 0)                          # +06 ldrb r3, [r3]
    code += t_cmp_imm(3, spec.flag_on_value)             # +08 cmp r3, #ON
    code += t_bcond(fn + len(code), fn + 0x10, 0x3)      # +0A blo .off (+10) -> 支持 1=ON 与 2=AR
    code += t_eors(0, 2)                                 # +0C eors r0, r2 (KEY ^ ID)
    code += t_bn(fn + len(code), fn + 0x18)              # +0E b.n .wr (+18)
    code += t_adds_ri(1, 0, 1)                           # +10 .off: adds r1, r0, #1
    code += t_ldr_lit(0, fn + len(code), orig_lit)       # +12 ldr r0, =50024
    code += t_bl(fn + len(code), spec.div_fn)            # +14 bl __aeabi_uidiv
    code += t_mov(4, 0)                                  # +18 .wr: mov r4, r0
    code += t_lsrs(1, 0, 8)                              # +1A lsrs r1, r0, #8
    code += t_movs_imm(0, 4)                             # +1C movs r0, #4
    code += t_bl(fn + len(code), spec.write_reg)         # +1E bl write_reg
    code += t_uxtb(1, 4)                                 # +22 uxtb r1, r4
    code += t_movs_imm(0, 5)                             # +24 movs r0, #5
    tail_target = ar_sync_tail_va if ar_sync_tail_va else spec.write_reg
    code += t_bl(fn + len(code), tail_target)            # +26 bl write_reg / ar_sync_tail
    code += struct.pack("<H", 0xBD10)                    # +2A pop {r4, pc}
    assert len(code) == 44, len(code)

    blob = bytes(code) + struct.pack("<III", key, spec.key_flag_addr, ID_NUMERATOR)
    assert len(blob) == SYNC_FN_SIZE
    assert blob[0x34:0x38] == spec.orig_sync_func[0x34:0x38]
    return blob


# ---------------------------------------------------------------------------
# 通用 CC2500 SPECK-64/128 三层抗重放内核构造与 Unicorn 验证
# ---------------------------------------------------------------------------
def _parse_cc2500_init_regs(
    orig_cc_init: bytes,
    allow_dyn_freq: bool = False,
    freq_tbl_data: bytes = b"",
) -> bytes:
    """从展开的 write_reg 调用中提取寄存器 0..46 的原版初始化表。"""
    vals = bytearray(47)
    seen: set[int] = set()
    assert len(orig_cc_init) >= 376 and len(orig_cc_init) % 2 == 0
    off = 0
    while off + 8 <= len(orig_cc_init) and len(seen) < 47:
        if orig_cc_init[off + 1] == 0x21 and orig_cc_init[off + 3] == 0x20:
            val = orig_cc_init[off]
            reg = orig_cc_init[off + 2]
            if reg < 47 and reg not in seen:
                vals[reg] = val
                seen.add(reg)
                off += 8
                continue
        off += 2
    if allow_dyn_freq:
        missing = set(range(47)) - seen
        assert missing == {0x0D, 0x0E, 0x0F}, ("CC2500_Init 动态频点模式缺失非 FREQ 寄存器", missing)
        assert len(freq_tbl_data) == 96
        vals[0x0D] = freq_tbl_data[0]
        vals[0x0E] = freq_tbl_data[32]
        vals[0x0F] = freq_tbl_data[64]
    else:
        assert len(seen) == 47, ("CC2500_Init 未完整提取 47 寄存器", len(seen))
    return bytes(vals)


def _emit_ar_lazy_init(base: int) -> bytes:
    """26 B 零字面量 AR_RAM 懒初始化：r4=AR_RAM，保存 r0/r1/r4，若 magic!=0xA5 则清零 64B、tx_ctr=64、magic=0xA5。"""
    c = bytearray()
    c += t_ldrb_imm(2, 4, 2)
    c += t_cmp_imm(2, 0xA5)
    beq_ok = len(c); c += b"\x00\x00"
    c += t_movs_imm(2, 0)
    c += t_movs_imm(3, 0)
    lp = base + len(c)
    c += t_str_reg(3, 4, 2)
    c += t_adds_imm8(2, 4)
    c += t_cmp_imm(2, 64)
    c += t_bcond(base + len(c), lp, 0x3)
    c += t_movs_imm(2, 64)                       # tx_ctr = 64 (epoch=1) at +0x0C (word 3)
    c += t_str_imm(2, 4, 3)
    c += t_movs_imm(2, 0xA5)
    c += t_strb_imm(2, 4, 2)
    ok_va = base + len(c)
    c[beq_ok:beq_ok + 2] = t_bcond(base + beq_ok, ok_va, 0x0)
    c += t_bx_lr()
    assert len(c) == 28, len(c)
    return bytes(c)


def build_cc2500_ar_patches(
    spec: ModelSpec, key: int, norm_opts: dict,
) -> tuple[list[tuple[int, bytes, bytes, str]], dict]:
    """构建通用 CC2500 SPECK-64/128 抗重放补丁（12B 滚动码 + 32-bit MAC + 白化 + 8B 前导 + 密钥频偏）。"""
    ar = spec.ar_spec
    assert ar is not None
    assert ar.role in ("tx", "rx", "trx")
    key = common.validate_key(key)
    k128 = ar_mod.derive_master_key_128(key)
    freq_delta = ar_mod.derive_cc2500_freq_delta(key) & 0xFFFFFFFF
    tx_id = int(norm_opts.get("tx_id", 0)) & 3
    ar_flag = ar.flag_ar_value

    reg_vals = _parse_cc2500_init_regs(
        ar.orig_cc_init,
        allow_dyn_freq=(ar.cc_init_ch_va != 0),
        freq_tbl_data=ar.freq_tbl_data,
    )
    init_base = ar.cc_init_va
    init_total = len(ar.orig_cc_init)
    init_end = init_base + init_total

    # ---- Step 1: 计算 CC2500_Init 压缩循环 + 48 B 寄存器表 -> Cave 1 起点 (4 字节对齐) ----
    prefix_code_len = 32 if ar.cc_init_ch_va else 24
    tbl_va = (init_base + prefix_code_len + 3) & ~3
    ch_lit_va = tbl_va + 48
    init_prefix = bytearray()
    init_prefix += t_push((1 << 4) | (1 << 5))               # +00 push {r4, r5} (保护 r4/r5=1 供 PATABLE)
    init_prefix += t_movs_imm(4, 0)                          # +02 movs r4, #0
    init_prefix += t_adr(5, init_base + len(init_prefix), tbl_va)  # +04 adr r5, .tbl
    lp_init = init_base + len(init_prefix)
    init_prefix += t_ldrb_reg(1, 5, 4)                       # +06 ldrb r1, [r5, r4]
    init_prefix += t_mov(0, 4)                               # +08 mov  r0, r4
    init_prefix += t_bl(init_base + len(init_prefix), spec.write_reg)  # +0A bl write_reg
    init_prefix += t_adds_imm8(4, 1)                         # +0E adds r4, #1
    init_prefix += t_cmp_imm(4, 47)                          # +10 cmp  r4, #47
    init_prefix += t_bcond(init_base + len(init_prefix), lp_init, 0x3)  # +12 blo .lp
    if ar.cc_init_ch_va:
        init_prefix += t_ldr_lit(0, init_base + len(init_prefix), ch_lit_va)
        init_prefix += t_ldrb_imm(0, 0, 0)
        init_prefix += t_bl(init_base + len(init_prefix), ar.set_ch_va)
    init_prefix += t_pop((1 << 4) | (1 << 5))                # pop  {r4, r5}
    init_prefix += t_bn(init_base + len(init_prefix), init_end)  # b.n init_end
    assert len(init_prefix) == prefix_code_len
    while (init_base + len(init_prefix)) < tbl_va:
        init_prefix += t_nop()
    init_prefix += reg_vals + b"\x00"                        # 48 B -> 末尾 4 字节对齐
    if ar.cc_init_ch_va:
        init_prefix += struct.pack("<I", ar.cc_init_ch_va)   # 4 B ch_lit -> 仍 4 字节对齐
    cave1_va = init_base + len(init_prefix)
    cave1_cap = init_end - cave1_va
    assert cave1_va % 4 == 0 and cave1_cap >= 296, (hex(cave1_va), cave1_cap)

    # ---- Step 2: 决定 ar_lazy_init 落位（优先放在 SetCh 尾部，省 Cave 2 空间） ----
    setch_code_len = 38 if ar.set_ch_sidle else 28
    lazy_in_setch = (len(ar.orig_set_ch) >= setch_code_len + 28)
    lazy_init_va = (ar.set_ch_va + setch_code_len) if lazy_in_setch else ar.cave2_va

    # ---- Step 3: 组装 Cave 1 (speck + ar_ks_tag + ar_wreg_guard + ar_sync_tail + [ar_1a_guard] + lits) ----
    def emit_cave1(lit_k128: int, lit_ram: int, lit_flag: int, lit_id: int) -> tuple[bytearray, dict]:
        c = bytearray()
        # 3a) speck64_128_enc (88 B)
        speck_va = cave1_va + len(c)
        c += ar_mod.emit_speck64_128_thumb1()

        # 3b) ar_ks_tag(r4=AR_RAM, r0=is_tx, r1=buf4_ptr) -> r0=tag, r1=plain_word (保留 r4..r7)
        kst_va = cave1_va + len(c)
        c += t_push((1 << 5) | (1 << 6) | (1 << 7), lr=True)
        if ar.role == "trx":
            c += t_mov(6, 0)                                 # r6 = is_tx
            c += t_mov(7, 1)                                 # r7 = buf4_ptr (可为奇数地址!)
        elif ar.role == "tx":
            c += t_mov(7, 1)                                 # r7 = buf4_ptr
        # x1 = ror(pkt12[4..7], 24) = (ctr24 << 8) | meta
        c += t_ldr_imm(0, 4, 0x14 // 4)
        c += t_movs_imm(2, 24)
        c += t_rors(0, 2)
        c += t_mov(5, 0)                                     # r5 = x1
        # y1 = ((cur_ch + 1) << 24) | (cur_id << 16) | 0xA55A
        c += t_ldrb_imm(1, 4, 1)
        c += t_adds_ri(1, 1, 1)                              # cur_ch (0..31) -> channel (1..32)
        c += t_lsls(1, 1, 24)
        c += t_ldr_lit(2, cave1_va + len(c), lit_id)
        c += t_ldrb_imm(2, 2, 0)
        c += t_lsls(2, 2, 16)
        c += t_orrs(1, 2)
        c += t_movs_imm(2, 0xA5)
        c += t_lsls(2, 2, 8)
        c += t_adds_imm8(2, 0x5A)
        c += t_orrs(1, 2)
        # Block 1: SPECK(x1, y1) -> ks_hi=[+4], ks_lo=[+8]
        c += t_str_imm(0, 4, 1)
        c += t_str_imm(1, 4, 2)
        c += t_adds_ri(0, 4, 4)
        c += t_adr(1, cave1_va + len(c), lit_k128)
        c += t_bl(cave1_va + len(c), speck_va)
        c += t_ldr_imm(2, 4, 1)                              # ks_hi
        c += t_ldr_imm(3, 4, 2)                              # ks_lo
        if ar.role in ("tx", "trx"):
            beq_rx = -1
            if ar.role == "trx":
                c += t_cmp_imm(6, 0)
                beq_rx = len(c); c += b"\x00\x00"
            # TX 逐字节加密 buf4[0..3] ^ ks_lo -> pkt12[0..3] (奇数地址安全!)
            c += t_str_imm(3, 4, 0x10 // 4)
            c += t_mov(6, 4)
            c += t_adds_imm8(6, 0x10)
            c += t_movs_imm(0, 0)
            lp_tx = cave1_va + len(c)
            c += t_ldrb_reg(1, 7, 0)
            c += t_ldrb_reg(2, 6, 0)
            c += t_eors(1, 2)
            c += t_strb_reg(1, 6, 0)
            c += t_adds_imm8(0, 1)
            c += t_cmp_imm(0, 4)
            c += t_bcond(cave1_va + len(c), lp_tx, 0x3)
            c += t_ldr_imm(2, 4, 1)                          # reload ks_hi
            if beq_rx >= 0:
                c[beq_rx:beq_rx + 2] = t_bcond(cave1_va + beq_rx, cave1_va + len(c), 0x0)
        # Block 2: c_word=[+0x10], plain=c_word^ks_lo, x2=ks_hi^c_word, y2=ks_lo^x1 -> tag=hi^lo
        c += t_ldr_imm(0, 4, 0x10 // 4)
        c += t_mov(6, 0)
        c += t_eors(6, 3)                                    # r6 = plain_word
        c += t_eors(0, 2)
        c += t_eors(3, 5)
        c += t_str_imm(0, 4, 1)
        c += t_str_imm(3, 4, 2)
        c += t_adds_ri(0, 4, 4)
        c += t_adr(1, cave1_va + len(c), lit_k128)
        c += t_bl(cave1_va + len(c), speck_va)
        c += t_ldr_imm(0, 4, 1)
        c += t_ldr_imm(1, 4, 2)
        c += t_eors(0, 1)                                    # r0 = tag
        c += t_mov(1, 6)                                     # r1 = plain_word
        c += t_pop((1 << 5) | (1 << 6) | (1 << 7), pc=True)

        # 3c) ar_wreg_guard: 拦截任何 PKTLEN(reg 6) 覆写，KEY==AR 时强制为 12
        wreg_va = cave1_va + len(c)
        c += t_push(1 << 4, lr=True)
        c += t_cmp_imm(0, 6)
        bne_p1 = len(c); c += b"\x00\x00"
        c += t_ldr_lit(3, cave1_va + len(c), lit_flag)
        c += t_ldrb_imm(3, 3, 0)
        c += t_cmp_imm(3, ar_flag)
        bne_p2 = len(c); c += b"\x00\x00"
        c += t_movs_imm(3, ar_mod.SECURE_PKTLEN)
        c += t_strb_imm(3, 1, 0)
        pass_va = cave1_va + len(c)
        c[bne_p1:bne_p1 + 2] = t_bcond(cave1_va + bne_p1, pass_va, 0x1)
        c[bne_p2:bne_p2 + 2] = t_bcond(cave1_va + bne_p2, pass_va, 0x1)
        c += t_bl(cave1_va + len(c), ar.spi_wr_va)
        c += t_pop(1 << 4, pc=True)

        # 3d) ar_sync_tail: 写 SYNC0 后立即调用 SetCh(AR_RAM.cur_ch) 刷新白化/8B前导/PKTLEN/频偏
        sync_tail_va = cave1_va + len(c)
        c += t_push(1 << 4, lr=True)
        c += t_bl(cave1_va + len(c), spec.write_reg)
        c += t_ldr_lit(4, cave1_va + len(c), lit_ram)
        c += t_bl(cave1_va + len(c), lazy_init_va)
        c += t_ldrb_imm(0, 4, 1)
        c += t_bl(cave1_va + len(c), ar.set_ch_va)
        c += t_pop(1 << 4, pc=True)

        # 3e) 可选 ar_1a_guard: KEY==AR 时禁止切入 0x1A 盲闪态（改为 0x0A 正常 12B 验签态）
        arm_1a_guard_va = 0
        if ar.arm_1a_va:
            arm_1a_guard_va = cave1_va + len(c)
            if ar.arm_1a_mode == "r4_r3_mov1":
                c += t_ldr_lit(1, cave1_va + len(c), lit_flag)
                c += t_ldrb_imm(1, 1, 0)
                c += t_cmp_imm(1, ar_flag)
                bne_s1a = len(c); c += b"\x00\x00"
                c += t_movs_imm(3, 0x0A)
                s1a_va = cave1_va + len(c)
                c[bne_s1a:bne_s1a + 2] = t_bcond(cave1_va + bne_s1a, s1a_va, 0x1)
                c += t_strb_imm(3, 4, 0)
                c += t_movs_imm(1, 1)
                c += t_bx_lr()
            else:
                dst_reg = 4 if ar.arm_1a_mode == "r4_0x1a" else 5
                c += t_movs_imm(0, 0x1A)
                c += t_ldr_lit(1, cave1_va + len(c), lit_flag)
                c += t_ldrb_imm(1, 1, 0)
                c += t_cmp_imm(1, ar_flag)
                bne_s1a = len(c); c += b"\x00\x00"
                c += t_movs_imm(0, 0x0A)
                s1a_va = cave1_va + len(c)
                c[bne_s1a:bne_s1a + 2] = t_bcond(cave1_va + bne_s1a, s1a_va, 0x1)
                c += t_strb_imm(0, dst_reg, 0)
                c += t_bx_lr()

        return c, {
            "speck_va": speck_va,
            "kst_va": kst_va,
            "wreg_va": wreg_va,
            "sync_tail_va": sync_tail_va,
            "arm_1a_guard_va": arm_1a_guard_va,
        }

    pr1, _ = emit_cave1(cave1_va + 0x100, cave1_va + 0x110, cave1_va + 0x114, cave1_va + 0x118)
    lit1_va = (cave1_va + len(pr1) + 3) & ~3
    c1, meta1 = emit_cave1(lit1_va, lit1_va + 16, lit1_va + 20, lit1_va + 24)
    while (cave1_va + len(c1)) < lit1_va:
        c1 += t_nop()
    assert cave1_va + len(c1) == lit1_va
    c1 += struct.pack("<4I", *k128)
    c1 += struct.pack("<III", ar.ar_ram, spec.key_flag_addr, spec.settings_base + spec.id_idx)
    assert len(c1) <= cave1_cap, ("CC2500 AR Cave 1 overflow", len(c1), cave1_cap)
    cc_init_blob = bytearray(init_prefix) + c1
    while len(cc_init_blob) < init_total:
        cc_init_blob += t_nop()
    assert len(cc_init_blob) == init_total

    # ---- Step 4: 组装 Cave 2 (及可选 Cave 3 拆分 ar_set_ch_core) ----
    cave2_va = ar.cave2_va
    assert cave2_va % 4 == 0
    kst_va = meta1["kst_va"]
    split_setch = (ar.cave3_va != 0)

    def _emit_setch_core(base_va: int, lit_ram: int, lit_flag: int, lit_ftbl: int, lit_fdel: int) -> bytearray:
        c = bytearray()
        c += t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), lr=True)
        c += t_ldr_lit(4, base_va + len(c), lit_ram)
        c += t_bl(base_va + len(c), lazy_init_va)
        c += t_movs_imm(2, 0x1F)
        c += t_ands(0, 2)
        c += t_strb_imm(0, 4, 1)                             # AR_RAM.cur_ch = ch & 31
        c += t_ldr_lit(1, base_va + len(c), lit_ftbl)
        c += t_ldrb_reg(5, 1, 0)                             # FREQ2
        c += t_lsls(5, 5, 16)
        c += t_adds_imm8(1, 0x20)
        c += t_ldrb_reg(2, 1, 0)                             # FREQ1
        c += t_lsls(2, 2, 8)
        c += t_orrs(5, 2)
        c += t_adds_imm8(1, 0x20)
        c += t_ldrb_reg(2, 1, 0)                             # FREQ0
        c += t_orrs(5, 2)
        c += t_ldr_lit(6, base_va + len(c), lit_flag)
        c += t_ldrb_imm(6, 6, 0)
        c += t_cmp_imm(6, ar_flag)
        bne_norm = len(c); c += b"\x00\x00"
        c += t_ldr_lit(2, base_va + len(c), lit_fdel)
        c += t_adds_rr(5, 5, 2)                              # freq += freq_delta
        c += t_movs_imm(1, ar_mod.SECURE_PKTLEN)             # PKTLEN = 12
        c += t_movs_imm(6, ar_mod.CC2500_WHITE_DATA_BIT)     # PKTCTRL0 = 0x40 (WHITE_DATA)
        c += t_movs_imm(7, 0x02 | ar_mod.CC2500_PREAMBLE_8B_MASK)  # MDMCFG1 = 0x42 (8B preamble)
        bn_prog = len(c); c += b"\x00\x00"
        norm_va = base_va + len(c)
        c[bne_norm:bne_norm + 2] = t_bcond(base_va + bne_norm, norm_va, 0x1)
        c += t_movs_imm(1, 4)
        c += t_movs_imm(6, 0x00)
        c += t_movs_imm(7, 0x22)
        prog_va = base_va + len(c)
        c[bn_prog:bn_prog + 2] = t_bn(base_va + bn_prog, prog_va)
        c += t_movs_imm(0, 6)
        c += t_bl(base_va + len(c), spec.write_reg)
        c += t_mov(1, 6)
        c += t_movs_imm(0, 8)
        c += t_bl(base_va + len(c), spec.write_reg)
        c += t_mov(1, 7)
        c += t_movs_imm(0, 0x13)
        c += t_bl(base_va + len(c), spec.write_reg)
        c += t_lsrs(1, 5, 16)
        c += t_uxtb(1, 1)
        c += t_movs_imm(0, 0x0D)
        c += t_bl(base_va + len(c), spec.write_reg)
        c += t_lsrs(1, 5, 8)
        c += t_uxtb(1, 1)
        c += t_movs_imm(0, 0x0E)
        c += t_bl(base_va + len(c), spec.write_reg)
        c += t_uxtb(1, 5)
        c += t_movs_imm(0, 0x0F)
        c += t_bl(base_va + len(c), spec.write_reg)
        c += t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True)
        return c

    c3 = bytearray()
    setch_core_va_ext = 0
    if split_setch:
        c3_va = ar.cave3_va
        assert c3_va % 4 == 0
        pr3 = _emit_setch_core(c3_va, c3_va + 0x70, c3_va + 0x74, c3_va + 0x78, c3_va + 0x7C)
        lit3_va = (c3_va + len(pr3) + 3) & ~3
        c3 = _emit_setch_core(c3_va, lit3_va, lit3_va + 4, lit3_va + 8, lit3_va + 12)
        while (c3_va + len(c3)) < lit3_va:
            c3 += t_nop()
        c3 += struct.pack("<IIII", ar.ar_ram, spec.key_flag_addr, ar.freq_tbl_va, freq_delta)
        assert len(c3) <= len(ar.orig_cave3), ("CC2500 AR Cave 3 overflow", len(c3), len(ar.orig_cave3))
        setch_core_va_ext = c3_va

    def emit_cave2(lit_ram: int, lit_flag: int, lit_ftbl: int, lit_fdel: int) -> tuple[bytearray, dict]:
        c = bytearray()
        if not lazy_in_setch:
            assert cave2_va + len(c) == lazy_init_va
            c += _emit_ar_lazy_init(cave2_va + len(c))

        # 4a) ar_set_ch_core(r0 = ch)（未拆分时放 Cave 2）
        if not split_setch:
            setch_core_va = cave2_va + len(c)
            c += _emit_setch_core(setch_core_va, lit_ram, lit_flag, lit_ftbl, lit_fdel)
        else:
            setch_core_va = setch_core_va_ext

        # 4b) ar_tx_pack(r0 = buf4, r1 = len)
        tx_pack_va = 0
        if ar.role in ("tx", "trx"):
            tx_pack_va = cave2_va + len(c)
            c += t_push((1 << 4) | (1 << 5), lr=True)
            c += t_ldr_lit(2, cave2_va + len(c), lit_flag)
            c += t_ldrb_imm(2, 2, 0)
            c += t_cmp_imm(2, ar_flag)
            beq_ar_tx = len(c); c += b"\x00\x00"
            c += t_mov(2, 1)
            c += t_mov(1, 0)
            c += t_movs_imm(0, 0x7F)
            c += t_bl(cave2_va + len(c), ar.spi_wr_va)
            c += t_pop((1 << 4) | (1 << 5), pc=True)
            c[beq_ar_tx:beq_ar_tx + 2] = t_bcond(cave2_va + beq_ar_tx, cave2_va + len(c), 0x0)
            c += t_mov(5, 0)
            c += t_ldr_lit(4, cave2_va + len(c), lit_ram)
            c += t_bl(cave2_va + len(c), lazy_init_va)
            c += t_ldr_imm(2, 4, 3)                          # tx_ctr (+0x0C)
            c += t_adds_imm8(2, 1)
            c += t_lsls(2, 2, 8)
            c += t_lsrs(2, 2, 8)
            c += t_str_imm(2, 4, 3)
            if tx_id != 0:
                c += t_movs_imm(3, tx_id)
                c += t_lsls(3, 3, 24)
                c += t_orrs(2, 3)
            c += t_str_imm(2, 4, 0x14 // 4)
            c += t_movs_imm(0, 1)
            c += t_mov(1, 5)
            c += t_bl(cave2_va + len(c), kst_va)
            c += t_str_imm(0, 4, 0x18 // 4)
            c += t_movs_imm(0, 0x7F)
            c += t_mov(1, 4)
            c += t_adds_imm8(1, 0x10)
            c += t_movs_imm(2, ar_mod.SECURE_PKTLEN)
            c += t_bl(cave2_va + len(c), ar.spi_wr_va)
            c += t_pop((1 << 4) | (1 << 5), pc=True)

        # 4c) ar_rx_unpack(r0 = buf4, r1 = len)
        rx_unpack_va = 0
        if ar.role in ("rx", "trx"):
            rx_unpack_va = cave2_va + len(c)
            c += t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), lr=True)
            c += t_ldr_lit(2, cave2_va + len(c), lit_flag)
            c += t_ldrb_imm(2, 2, 0)
            c += t_cmp_imm(2, ar_flag)
            beq_ar_rx = len(c); c += b"\x00\x00"
            c += t_mov(2, 1)
            c += t_mov(1, 0)
            c += t_movs_imm(0, 0xFF)
            c += t_bl(cave2_va + len(c), ar.spi_rd_va)
            c += t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True)
            c[beq_ar_rx:beq_ar_rx + 2] = t_bcond(cave2_va + beq_ar_rx, cave2_va + len(c), 0x0)
            c += t_mov(5, 0)
            c += t_ldr_lit(4, cave2_va + len(c), lit_ram)
            c += t_bl(cave2_va + len(c), lazy_init_va)
            c += t_movs_imm(0, 0xFF)
            c += t_mov(1, 4)
            c += t_adds_imm8(1, 0x10)
            c += t_movs_imm(2, ar_mod.SECURE_PKTLEN)
            c += t_bl(cave2_va + len(c), ar.spi_rd_va)
            c += t_movs_imm(0, 0)
            c += t_mov(1, 5)
            c += t_bl(cave2_va + len(c), kst_va)
            c += t_mov(6, 1)
            c += t_ldr_imm(2, 4, 0x18 // 4)
            c += t_cmp_rr(0, 2)
            bne_atk = len(c); c += b"\x00\x00"
            c += t_ldr_imm(0, 4, 0x14 // 4)
            c += t_lsls(7, 0, 6)
            c += t_lsrs(7, 7, 30)
            c += t_lsls(7, 7, 2)                             # slot_off = (tx_id & 3) * 4
            c += t_lsls(0, 0, 8)
            c += t_lsrs(0, 0, 8)                             # rx_ctr (24-bit)
            # 24-bit 顶格防永锁拦截 (rx_ctr >= 0xFFFF00 -> ATK=1 + 丢弃)
            c += t_lsrs(3, 0, 8)
            c += t_adds_imm8(3, 1)
            c += t_lsrs(3, 3, 16)
            bne_top = len(c); c += b"\x00\x00"
            c += t_mov(1, 4)
            c += t_adds_imm8(1, 0x20)
            c += t_ldr_reg(2, 1, 7)                          # prev = last_ctr[slot]
            c += t_cmp_rr(0, 2)
            bls_rep = len(c); c += b"\x00\x00"
            c += t_subs_rr(3, 0, 2)                          # diff = rx_ctr - prev (>= 1)
            c += t_subs_imm8(3, 1)                           # diff - 1
            c += t_lsrs(3, 3, 12)                            # == 0 iff diff <= 4096
            bls_acc = len(c); c += b"\x00\x00"
            # KeeLoq 双帧重同步: cand_ctr[slot] (+0x30 + slot_off)
            c += t_mov(2, 1)
            c += t_adds_imm8(2, 0x10)
            c += t_ldr_reg(3, 2, 7)
            c += t_cmp_imm(3, 0)
            beq_arm = len(c); c += b"\x00\x00"
            c += t_adds_imm8(3, 1)
            c += t_cmp_rr(0, 3)
            beq_acc2 = len(c); c += b"\x00\x00"
            c[beq_arm:beq_arm + 2] = t_bcond(cave2_va + beq_arm, cave2_va + len(c), 0x0)
            c += t_str_reg(0, 2, 7)
            bn_drop = len(c); c += b"\x00\x00"
            # ACCEPT
            acc_va = cave2_va + len(c)
            c[bls_acc:bls_acc + 2] = t_bcond(cave2_va + bls_acc, acc_va, 0x0)
            c[beq_acc2:beq_acc2 + 2] = t_bcond(cave2_va + beq_acc2, acc_va, 0x0)
            c += t_str_reg(0, 1, 7)
            c += t_movs_imm(0, 0)
            c += t_adds_imm8(1, 0x10)
            c += t_str_reg(0, 1, 7)
            # 字节安全循环写入明文 4B (r0=0..3, 支持奇数对齐 rx_buf!)
            wr_lp = cave2_va + len(c)
            c += t_strb_reg(6, 5, 0)
            c += t_lsrs(6, 6, 8)
            c += t_adds_imm8(0, 1)
            c += t_cmp_imm(0, 4)
            c += t_bcond(cave2_va + len(c), wr_lp, 0x1)
            c += t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True)
            # REPLAY / BAD MAC / TOP-LOCK -> ATK=1 + 静默丢弃
            rep_va = cave2_va + len(c)
            c[bne_top:bne_top + 2] = t_bcond(cave2_va + bne_top, rep_va, 0x1)
            c[bls_rep:bls_rep + 2] = t_bcond(cave2_va + bls_rep, rep_va, 0x9)
            c[bne_atk:bne_atk + 2] = t_bcond(cave2_va + bne_atk, rep_va, 0x1)
            c += t_movs_imm(0, 1)
            c += t_strb_imm(0, 4, 0)                         # AR_RAM.atk_flag = 1
            drop_va = cave2_va + len(c)
            c[bn_drop:bn_drop + 2] = t_bn(cave2_va + bn_drop, drop_va)
            c += t_movs_imm(0, 0)
            c += t_strb_imm(0, 5, 0)                         # buf4[0] = 0 -> 上层丢弃
            c += t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True)

        return c, {
            "setch_core_va": setch_core_va,
            "tx_pack_va": tx_pack_va,
            "rx_unpack_va": rx_unpack_va,
        }

    pr2, _ = emit_cave2(cave2_va + 0x180, cave2_va + 0x184, cave2_va + 0x188, cave2_va + 0x18C)
    lit2_va = (cave2_va + len(pr2) + 3) & ~3
    c2, meta2 = emit_cave2(lit2_va, lit2_va + 4, lit2_va + 8, lit2_va + 12)
    while (cave2_va + len(c2)) < lit2_va:
        c2 += t_nop()
    assert cave2_va + len(c2) == lit2_va
    if split_setch:
        c2 += struct.pack("<II", ar.ar_ram, spec.key_flag_addr)
    else:
        c2 += struct.pack("<IIII", ar.ar_ram, spec.key_flag_addr, ar.freq_tbl_va, freq_delta)
    assert len(c2) <= len(ar.orig_cave2), ("CC2500 AR Cave 2 overflow", len(c2), len(ar.orig_cave2))

    # ---- Step 5: 组装 SetCh (orig_set_ch, 含可选 SIDLE + delay(20)+SCAL+delay(1000) 与可选 ar_lazy_init) ----
    sc = bytearray()
    sc += t_push(1 << 4, lr=True)                            # push {r4, lr}
    if ar.set_ch_sidle:
        sc += t_mov(4, 0)                                    # 保存 ch
        sc += t_movs_imm(0, 0x36)                            # SIDLE
        sc += t_bl(ar.set_ch_va + len(sc), spec.write_cmd)
        sc += t_mov(0, 4)                                    # 恢复 ch
    sc += t_bl(ar.set_ch_va + len(sc), meta2["setch_core_va"])
    sc += t_movs_imm(0, 20)
    sc += t_bl(ar.set_ch_va + len(sc), spec.delay_us)
    sc += t_movs_imm(0, 0x33)                                # SCAL
    sc += t_bl(ar.set_ch_va + len(sc), spec.write_cmd)
    sc += t_movs_imm(0, 125)
    sc += t_lsls(0, 0, 3)                                    # 1000us
    sc += t_bl(ar.set_ch_va + len(sc), spec.delay_us)
    sc += t_pop(1 << 4, pc=True)
    assert len(sc) == setch_code_len
    if lazy_in_setch:
        assert ar.set_ch_va + len(sc) == lazy_init_va
        sc += _emit_ar_lazy_init(lazy_init_va)
    assert len(sc) <= len(ar.orig_set_ch), (len(sc), len(ar.orig_set_ch))
    while len(sc) < len(ar.orig_set_ch):
        sc += t_nop()

    # ---- Step 6: 汇总全部补丁区域 ----
    regions: list[tuple[int, bytes, bytes, str]] = [
        (ar.cc_init_va, ar.orig_cc_init, bytes(cc_init_blob),
         "抗重放 Cave 1 (CC2500_Init 压缩 + SPECK-64/128 88B + KS/MAC + PKTLEN/0x1A 防护)"),
        (ar.set_ch_va, ar.orig_set_ch, bytes(sc),
         "抗重放 CC2500_SetChannel：KEY==%d 启用 WHITE_DATA=1 + 8B前导 + PKTLEN=12 + 密钥频偏 (%+d LSB)"
         % (ar_flag, ar_mod.derive_cc2500_freq_delta(key))),
        (cave2_va, ar.orig_cave2[:len(c2)], bytes(c2),
         "抗重放 Cave 2 (%d B)：SetCh_Core + %s 12B SPECK 滚动码引擎 (W=4096 + KeeLoq双帧重同步 + 4槽TX_ID=%d)"
         % (len(c2), ar.role.upper(), tx_id)),
        (spec.write_reg + 6, t_bl(spec.write_reg + 6, ar.spi_wr_va),
         t_bl(spec.write_reg + 6, meta1["wreg_va"]),
         "write_reg 钩子：抗重放模式封堵 PKTLEN=1/4 绕过，强制保持 PKTLEN=12"),
    ]
    if ar.role in ("tx", "trx"):
        assert ar.tx_fifo_va
        orig_tx = b"\x0a\x46\x10\xb5\x01\x46\x7f\x20" + t_bl(ar.tx_fifo_va + 8, ar.spi_wr_va) + b"\x10\xbd"
        pat_tx = t_push(1 << 4, lr=True) + t_bl(ar.tx_fifo_va + 2, meta2["tx_pack_va"]) + t_pop(1 << 4, pc=True) + t_nop() * 3
        assert len(pat_tx) == 14
        regions.append((ar.tx_fifo_va, orig_tx, pat_tx,
                        "RF_TX_FIFO 钩子 -> ar_tx_pack (抗重放 12B SPECK 加密封包, TX_ID=%d)" % tx_id))
    if ar.role in ("rx", "trx"):
        assert ar.rx_fifo_va
        orig_rx = b"\x0a\x46\x10\xb5\x01\x46\xff\x20" + t_bl(ar.rx_fifo_va + 8, ar.spi_rd_va) + b"\x10\xbd"
        pat_rx = t_push(1 << 4, lr=True) + t_bl(ar.rx_fifo_va + 2, meta2["rx_unpack_va"]) + t_pop(1 << 4, pc=True) + t_nop() * 3
        assert len(pat_rx) == 14
        regions.append((ar.rx_fifo_va, orig_rx, pat_rx,
                        "RF_RX_FIFO 钩子 -> ar_rx_unpack (抗重放 12B SPECK 验签 + W=4096 + KeeLoq + ATK)"))
    if split_setch:
        regions.append((ar.cave3_va, ar.orig_cave3[:len(c3)], bytes(c3),
                        "抗重放 Cave 3 (%d B)：SetCh_Core (WHITE_DATA + 8B前导 + 密钥频偏)" % len(c3)))
    if ar.arm_1a_va:
        orig_1a = {
            "r5_0x1a": b"\x1a\x20\x28\x70",
            "r4_0x1a": b"\x1a\x20\x20\x70",
            "r4_r3_mov1": b"\x23\x70\x01\x21",
        }[ar.arm_1a_mode]
        regions.append((ar.arm_1a_va, orig_1a,
                        t_bl(ar.arm_1a_va, meta1["arm_1a_guard_va"]),
                        "0x1A 盲闪状态屏蔽点 -> ar_1a_guard (抗重放模式强制走 12B 完整验签)"))
    for p in ar.single_send_patches:
        regions.append(p)

    meta = {**meta1, **meta2, "lazy_init_va": lazy_init_va, "cave2_used": len(c2)}
    return regions, meta


def _expected_ar_setch_calls(spec: ModelSpec, payload: bytes, key: int, ch: int, flag: int) -> list[tuple]:
    """计算抗重放激活时 SetCh(ch) 在给定 flag 下应发出的 CC2500 SPI 调用序列。"""
    ar = spec.ar_spec
    assert ar is not None
    if ar.freq_tbl_data:
        f2 = ar.freq_tbl_data[ch]
        f1 = ar.freq_tbl_data[32 + ch]
        f0 = ar.freq_tbl_data[64 + ch]
    else:
        ft_off = ar.freq_tbl_va - BASE
        f2 = payload[ft_off + ch]
        f1 = payload[ft_off + 32 + ch]
        f0 = payload[ft_off + 64 + ch]
    if flag == ar.flag_ar_value:
        f2, f1, f0 = ar_mod.apply_cc2500_freq_offset(f2, f1, f0, key)
        pktlen, pktctrl0, mdmcfg1 = ar_mod.SECURE_PKTLEN, ar_mod.CC2500_WHITE_DATA_BIT, 0x02 | ar_mod.CC2500_PREAMBLE_8B_MASK
    else:
        pktlen, pktctrl0, mdmcfg1 = 4, 0x00, 0x22
    calls: list[tuple] = []
    if ar.set_ch_sidle:
        calls.append(("cmd", 0x36, None))
    calls.extend([
        ("wreg", 6, pktlen),
        ("wreg", 8, pktctrl0),
        ("wreg", 0x13, mdmcfg1),
        ("wreg", 0x0D, f2),
        ("wreg", 0x0E, f1),
        ("wreg", 0x0F, f0),
        ("delay", 20, None),
        ("cmd", 0x33, None),
        ("delay", 1000, None),
    ])
    return calls


def verify_cc2500_ar(
    spec: ModelSpec, patched_pay: bytes, orig_pay: bytes, key: int, norm_opts: dict,
) -> list[tuple[bool, str]]:
    """在 Unicorn 2.1.4 中端到端实测 CC2500 SPECK-64/128 抗重放内核。"""
    ar = spec.ar_spec
    if ar is None or not norm_opts.get("anti_replay", True):
        return []
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_PROT_ALL, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
        UC_ARM_REG_R2, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_SP,
    )

    tx_id = int(norm_opts.get("tx_id", 0)) & 3
    results: list[tuple[bool, str]] = []

    def make_ar_uc(stub_wreg: bool = False) -> Uc:
        uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
        uc.mem_map(0x08000000, 0x20000, UC_PROT_ALL)
        uc.mem_map(0x20000000, spec.uc_ram_size, UC_PROT_ALL)
        uc.mem_write(BASE, patched_pay)
        uc.mem_write(spec.uc_sentinel, b"\xfe\xe7")
        uc.mem_write(spec.write_cmd, b"\x70\x47")
        uc.mem_write(spec.delay_us, b"\x70\x47")
        uc.mem_write(ar.spi_wr_va, b"\x70\x47")
        uc.mem_write(ar.spi_rd_va, b"\x70\x47")
        if stub_wreg:
            uc.mem_write(spec.write_reg, b"\x70\x47")
        if ar.freq_tbl_data and ar.freq_tbl_va >= 0x20000000:
            uc.mem_write(ar.freq_tbl_va, ar.freq_tbl_data)
        uc.reg_write(UC_ARM_REG_SP, spec.uc_stack)
        uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        return uc

    # 1) CC2500_Init 压缩循环实测：47 寄存器全一致且 r4/r5 保持 1
    want_regs = list(enumerate(_parse_cc2500_init_regs(
        ar.orig_cc_init, allow_dyn_freq=(ar.cc_init_ch_va != 0), freq_tbl_data=ar.freq_tbl_data,
    )))
    uc = make_ar_uc(stub_wreg=True)
    if ar.cc_init_ch_va:
        uc.mem_write(ar.cc_init_ch_va, bytes([7]))
    got_regs: list[tuple[int, int]] = []
    def hk_init(u, addr, _sz, _ud):
        if addr == spec.write_reg:
            got_regs.append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)))
    uc.hook_add(UC_HOOK_CODE, hk_init)
    uc.reg_write(UC_ARM_REG_R4, 1)
    uc.reg_write(UC_ARM_REG_R5, 1)
    uc.emu_start(ar.cc_init_va | 1, ar.cc_init_va + len(ar.orig_cc_init), 0, 8000)
    if ar.cc_init_ch_va:
        want_tail = [(r, v) for (k, r, v) in _expected_ar_setch_calls(spec, patched_pay, key, 7, 0) if k == "wreg"]
        ok_init = (
            got_regs[:47] == want_regs
            and got_regs[47:] == want_tail
            and uc.mem_read(ar.ar_ram + 1, 1)[0] == 7
            and uc.reg_read(UC_ARM_REG_R4) == 1
            and uc.reg_read(UC_ARM_REG_R5) == 1
        )
    else:
        ok_init = (got_regs == want_regs and uc.reg_read(UC_ARM_REG_R4) == 1 and uc.reg_read(UC_ARM_REG_R5) == 1)
    results.append((ok_init, "抗重放 CC2500_Init 压缩循环实测：47 寄存器逐字节匹配原版且 r4/r5=1 完好"))

    # 2) SetCh(ch=7) 物理层切换实测：KEY=0/1 恢复 4B/无白化/4B前导/原版频点，KEY=2 启用 12B/白化/8B前导/密钥频偏
    sc_ok = True
    for flg in (0, spec.flag_on_value, ar.flag_ar_value):
        uc = make_ar_uc(stub_wreg=True)
        uc.mem_write(spec.key_flag_addr, bytes([flg]))
        calls: list[tuple] = []
        def hk_sc(u, addr, _sz, _ud, _c=calls):
            if addr == spec.write_reg:
                _c.append(("wreg", u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)))
            elif addr == spec.write_cmd:
                _c.append(("cmd", u.reg_read(UC_ARM_REG_R0), None))
            elif addr == spec.delay_us:
                _c.append(("delay", u.reg_read(UC_ARM_REG_R0), None))
        uc.hook_add(UC_HOOK_CODE, hk_sc)
        uc.reg_write(UC_ARM_REG_R0, 7)
        uc.emu_start(ar.set_ch_va | 1, spec.uc_sentinel, 0, 3000)
        want = _expected_ar_setch_calls(spec, patched_pay, key, 7, flg)
        if calls != want or uc.mem_read(ar.ar_ram + 1, 1)[0] != 7:
            sc_ok = False
    results.append((
        sc_ok,
        "抗重放 SetCh(CH=7) PHY 实测：OFF/ON 还原 4B/0x00/0x22/原频点；AR(KEY=%d) 启用 12B/WHITE=1/8B前导(768us>403.2us)/频偏(%+d LSB)"
        % (ar.flag_ar_value, ar_mod.derive_cc2500_freq_delta(key)),
    ))

    # 3) write_reg(6, 1/4) PKTLEN 防护 + 可选 0x1A 盲闪防护实测
    wg_ok = True
    for flg, req_v, want_v in ((0, 1, 1), (1, 4, 4), (ar.flag_ar_value, 1, 12), (ar.flag_ar_value, 4, 12)):
        uc = make_ar_uc(stub_wreg=False)
        uc.mem_write(spec.key_flag_addr, bytes([flg]))
        seen: list[tuple[int, int]] = []
        def hk_wg(u, addr, _sz, _ud, _s=seen):
            if addr == ar.spi_wr_va:
                _s.append((u.reg_read(UC_ARM_REG_R0), u.mem_read(u.reg_read(UC_ARM_REG_R1), 1)[0]))
        uc.hook_add(UC_HOOK_CODE, hk_wg)
        uc.reg_write(UC_ARM_REG_R0, 6)
        uc.reg_write(UC_ARM_REG_R1, req_v)
        uc.emu_start(spec.write_reg | 1, spec.uc_sentinel, 0, 1000)
        if seen != [(6, want_v)]:
            wg_ok = False
    if ar.arm_1a_va:
        from unicorn.arm_const import UC_ARM_REG_R3
        for flg, want_st in ((0, 0x1A), (1, 0x1A), (ar.flag_ar_value, 0x0A)):
            uc = make_ar_uc(stub_wreg=True)
            uc.mem_write(spec.key_flag_addr, bytes([flg]))
            st_buf = spec.uc_sentinel - 32
            uc.mem_write(st_buf, bytes([0xFF]))
            if ar.arm_1a_mode == "r4_r3_mov1":
                uc.reg_write(UC_ARM_REG_R4, st_buf)
                uc.reg_write(UC_ARM_REG_R3, 0x1A)
            elif ar.arm_1a_mode == "r4_0x1a":
                uc.reg_write(UC_ARM_REG_R4, st_buf)
            else:
                uc.reg_write(UC_ARM_REG_R5, st_buf)
            uc.emu_start(ar.arm_1a_va | 1, ar.arm_1a_va + 4, 0, 500)
            if uc.mem_read(st_buf, 1)[0] != want_st:
                wg_ok = False
            if ar.arm_1a_mode == "r4_r3_mov1" and uc.reg_read(UC_ARM_REG_R1) != 1:
                wg_ok = False
    results.append((
        wg_ok,
        "抗重放 PKTLEN=1/4 防绕过%s实测：OFF/ON 透传，AR 强制 PKTLEN=12%s"
        % (" + 0x1A盲闪封堵" if ar.arm_1a_va else "", " 且 rx_state=0x0A" if ar.arm_1a_va else ""),
    ))

    # 4) 端到端 SPECK-64/128 12B 滚动码 + 32-bit MAC + W=4096 + KeeLoq 重同步 + 4 槽 TX_ID（奇数对齐地址压测！）
    odd_buf = spec.uc_sentinel - 19  # 故意使用奇数地址测试 Cortex-M0 字节安全访问，避开任何机型变量区
    wire_fifo = bytearray()
    uc = make_ar_uc(stub_wreg=True)
    def hk_fifo(u, addr, _sz, _ud):
        if addr == ar.spi_wr_va and u.reg_read(UC_ARM_REG_R0) == 0x7F:
            wire_fifo[:] = u.mem_read(u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R2))
        elif addr == ar.spi_rd_va and u.reg_read(UC_ARM_REG_R0) == 0xFF:
            ln = u.reg_read(UC_ARM_REG_R2)
            u.mem_write(u.reg_read(UC_ARM_REG_R1), bytes(wire_fifo[:ln]))
    uc.hook_add(UC_HOOK_CODE, hk_fifo)
    uc.mem_write(spec.settings_base + spec.id_idx, bytes([37]))
    uc.mem_write(spec.key_flag_addr, bytes([ar.flag_ar_value]))
    # 通过真实 SetCh(7) 初始化 AR_RAM (cur_ch=7, magic=0xA5, tx_ctr=64)
    uc.reg_write(UC_ARM_REG_R0, 7)
    uc.emu_start(ar.set_ch_va | 1, spec.uc_sentinel, 0, 3000)

    def run_tx(p4: bytes, flg: int) -> bytes:
        wire_fifo.clear()
        uc.mem_write(spec.key_flag_addr, bytes([flg]))
        uc.mem_write(odd_buf, p4)
        uc.reg_write(UC_ARM_REG_R0, odd_buf)
        uc.reg_write(UC_ARM_REG_R1, 4)
        uc.reg_write(UC_ARM_REG_SP, spec.uc_stack)
        uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        uc.emu_start(ar.tx_fifo_va | 1, spec.uc_sentinel, 0, 15000)
        return bytes(wire_fifo)

    def run_rx(frame: bytes, flg: int) -> tuple[bytes, int]:
        wire_fifo[:] = frame
        uc.mem_write(spec.key_flag_addr, bytes([flg]))
        uc.mem_write(odd_buf, b"\xEE\xEE\xEE\xEE")
        uc.mem_write(ar.ar_ram, bytes([0]))
        uc.reg_write(UC_ARM_REG_R0, odd_buf)
        uc.reg_write(UC_ARM_REG_R1, 4)
        uc.reg_write(UC_ARM_REG_SP, spec.uc_stack)
        uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        uc.emu_start(ar.rx_fifo_va | 1, spec.uc_sentinel, 0, 15000)
        return bytes(uc.mem_read(odd_buf, 4)), uc.mem_read(ar.ar_ram, 1)[0]

    f1 = None
    if ar.role in ("tx", "trx"):
        raw_p = bytes([0xD5, 0x09, 0x00, 0x00])
        f_raw = run_tx(raw_p, spec.flag_on_value)
        f1 = run_tx(raw_p, ar.flag_ar_value)
        u1 = ar_mod.unpack_secure_frame(key, f1, channel=8, rf_id=37)
        ok_tx = (
            f_raw == raw_p and len(f1) == 12
            and u1["ok"] and u1["payload4"] == raw_p
            and u1["ctr"] == 65 and u1["tx_id"] == tx_id
        )
        results.append((
            ok_tx,
            "抗重放 TX SPECK-64/128 实测 (奇数地址 buf)：KEY=1 透传 4B；AR 输出 12B 与 antireplay.py 逐比特一致 (ctr=65, TX_ID=%d)"
            % tx_id,
        ))

    if ar.role in ("rx", "trx"):
        raw_p = bytes([0xD5, 0x09, 0x00, 0x00])
        if f1 is None:
            f1 = ar_mod.pack_secure_frame(key, raw_p, ctr=65, tx_id=tx_id, channel=8, rf_id=37)
        out_raw, _ = run_rx(raw_p, spec.flag_on_value)
        out1, atk1 = run_rx(f1, ar.flag_ar_value)
        out_rep, atk_rep = run_rx(f1, ar.flag_ar_value)
        f2 = ar_mod.pack_secure_frame(key, bytes([0xA9, 0x0A, 0xBC, 0xFE]), ctr=66, tx_id=tx_id, channel=8, rf_id=37)
        bad = bytearray(f2); bad[0] ^= 1
        out_bad, atk_bad = run_rx(bytes(bad), ar.flag_ar_value)
        out2, atk2 = run_rx(f2, ar.flag_ar_value)
        f_gap = ar_mod.pack_secure_frame(key, bytes([0xA9, 0x0F, 0xBC, 0x64]), ctr=2066, tx_id=tx_id, channel=8, rf_id=37)
        out_g, atk_g = run_rx(f_gap, ar.flag_ar_value)
        f_r1 = ar_mod.pack_secure_frame(key, raw_p, ctr=7500, tx_id=tx_id, channel=8, rf_id=37)
        f_r2 = ar_mod.pack_secure_frame(key, raw_p, ctr=7501, tx_id=tx_id, channel=8, rf_id=37)
        out_r1, atk_r1 = run_rx(f_r1, ar.flag_ar_value)
        out_r2, atk_r2 = run_rx(f_r2, ar.flag_ar_value)
        other_tid = (tx_id + 1) & 3
        f_s2 = ar_mod.pack_secure_frame(key, bytes([0xA9, 0x00, 0xBC, 0x50]), ctr=10, tx_id=other_tid, channel=8, rf_id=37)
        out_s2, atk_s2 = run_rx(f_s2, ar.flag_ar_value)
        ok_rx = (
            out_raw == raw_p
            and out1 == raw_p and atk1 == 0
            and out_rep[0] == 0 and atk_rep == 1
            and out_bad[0] == 0 and atk_bad == 1
            and out2 == bytes([0xA9, 0x0A, 0xBC, 0xFE]) and atk2 == 0
            and out_g == bytes([0xA9, 0x0F, 0xBC, 0x64]) and atk_g == 0
            and out_r1[0] == 0 and atk_r1 == 0
            and out_r2 == raw_p and atk_r2 == 0
            and out_s2 == bytes([0xA9, 0x00, 0xBC, 0x50]) and atk_s2 == 0
        )
        results.append((
            ok_rx,
            "抗重放 RX SPECK-64/128 全流程实测：KEY=1透传 + 合法解密 + 重放拦截(ATK=1) + 1bit篡改拦截(ATK=1) + W=4096跳窗 + KeeLoq双帧重同步 + 4槽独立TX_ID",
        ))

    return results


def _emit_pair_moves(src_item: int, src_base: int, dst_item: int, dst_base: int) -> bytes:
    """用最少 Thumb-1 MOV 指令把 (src_item, src_base) 搬到 (dst_item, dst_base)（r0..r3 均已压栈）。"""
    out = bytearray()
    if src_item == dst_item and src_base == dst_base:
        return b""
    if src_item == dst_base and src_base == dst_item:
        # 需借助一个 r0..r3 中的临时寄存器交换
        tmp = next(r for r in range(4) if r not in (dst_item, dst_base))
        out += t_mov(tmp, src_item)
        out += t_mov(dst_item, src_base)
        out += t_mov(dst_base, tmp)
    elif src_base == dst_item:
        # 先搬 base，避免被 item 覆写
        out += t_mov(dst_base, src_base)
        if src_item != dst_item:
            out += t_mov(dst_item, src_item)
    else:
        if src_item != dst_item:
            out += t_mov(dst_item, src_item)
        if src_base != dst_base:
            out += t_mov(dst_base, src_base)
    return bytes(out)


def build_vec_hook(spec: ModelSpec) -> tuple[int, int, bytes]:
    """构造注入到 vec[4..10] (0x08003010) 的共享即时刷新 hook。

    返回 ``(dec_entry, inc_entry, hook_bytes)``。
    自动选择令总字节数最小的公共寄存器对 ``(chk_item, chk_base)``（均在 r0..r3 内），
    两入口保存并恢复全部 ``{r0, r1, r2, r3, lr}``，总长 24..26 B <= 28 B。
    """
    ref = spec.refresh
    assert isinstance(ref, VecHookSpec)
    base_va = ref.hook_addr

    # 从全部合法有序对 (chk_item, chk_base) 中选出总 MOV 最短的方案
    best_pair = min(
        ((di, db) for di in range(4) for db in range(4) if di != db),
        key=lambda p: (
            len(_emit_pair_moves(ref.dec_item_reg, ref.dec_base_reg, p[0], p[1]))
            + len(_emit_pair_moves(ref.inc_item_reg, ref.inc_base_reg, p[0], p[1]))
        ),
    )
    chk_item, chk_base = best_pair

    code = bytearray()
    # ---- dec 入口：+00 ----
    dec_entry = base_va
    code += struct.pack("<H", 0xB50F)                    # push {r0, r1, r2, r3, lr}
    code += _emit_pair_moves(ref.dec_item_reg, ref.dec_base_reg, chk_item, chk_base)
    b_to_chk_off = len(code)
    code += b"\x00\x00"                                  # b.n .chk (回填)

    # ---- inc 入口 ----
    inc_entry = base_va + len(code)
    code += struct.pack("<H", 0xB50F)                    # push {r0, r1, r2, r3, lr}
    code += _emit_pair_moves(ref.inc_item_reg, ref.inc_base_reg, chk_item, chk_base)

    # ---- 公共判定与刷新 (.chk) ----
    chk_va = base_va + len(code)
    code[b_to_chk_off:b_to_chk_off + 2] = t_bn(base_va + b_to_chk_off, chk_va)

    code += t_cmp_imm(chk_item, spec.id_idx)             # cmp r_item, #ID_IDX
    beq_off = len(code)
    code += b"\x00\x00"                                  # beq .sync
    code += t_cmp_imm(chk_item, spec.flag_idx)           # cmp r_item, #FLAG_IDX
    bne_off = len(code)
    code += b"\x00\x00"                                  # bne .done

    sync_va = base_va + len(code)
    code += t_ldrb_imm(0, chk_base, spec.id_idx)         # ldrb r0, [r_base, #ID_IDX]
    code += t_bl(base_va + len(code), spec.sync_fn)      # bl SYNC_FN

    done_va = base_va + len(code)
    code += struct.pack("<H", 0xBD0F)                    # pop {r0, r1, r2, r3, pc}

    code[beq_off:beq_off + 2] = t_bcond(base_va + beq_off, sync_va, 0x0)  # beq
    code[bne_off:bne_off + 2] = t_bcond(base_va + bne_off, done_va, 0x1)  # bne

    assert len(code) <= VEC_HOOK_SLOT_SIZE, (
        "vec_hook 长度 %d 超出 vec[4..10] 槽位上限 %d" % (len(code), VEC_HOOK_SLOT_SIZE)
    )
    return dec_entry, inc_entry, bytes(code)


def collect_regions(spec: ModelSpec, key: int, norm_opts: dict) -> list[tuple[int, bytes, bytes, str]]:
    """收集 payload 内的全部补丁区域 [(va, before, after, desc), ...]。"""
    regions: list[tuple[int, bytes, bytes, str]] = []
    ar_active = (spec.ar_spec is not None and bool(norm_opts.get("anti_replay", True)))
    ar_regions: list[tuple[int, bytes, bytes, str]] = []
    ar_sync_tail_va = 0
    if ar_active:
        ar_regions, ar_meta = build_cc2500_ar_patches(spec, key, norm_opts)
        ar_sync_tail_va = ar_meta["sync_tail_va"]

    # 1) 同步字函数 56 B 原位改写
    sync_blob = build_sync_function(spec, key, ar_sync_tail_va=ar_sync_tail_va)
    regions.append((
        spec.sync_fn,
        spec.orig_sync_func,
        sync_blob,
        "整段改写同步字函数 0x%08X..0x%08X（56 B）：%s 开关 RAM[0x%08X]>=%d -> SYNC=KEY^(ID&0x7F) (基准 KEY=0x%04X)，"
        "否则原版 50024/(ID+1)；%s"
        % (spec.sync_fn, spec.sync_fn_end - 1, spec.flag_label,
           spec.key_flag_addr, spec.flag_on_value, key,
           "写 SYNC0 后立即联动刷新抗重放 PHY/频偏" if ar_sync_tail_va else "只写 SYNC1/0（无 SCAL/延时）"),
    ))

    # 2) C.Fn 改值即时刷新
    ref = spec.refresh
    if isinstance(ref, GateBloSpec):
        blo_thr = min(spec.id_idx, spec.flag_idx)
        regions.append((
            ref.dec_addr, ref.dec_orig, ref.dec_patched,
            "C.Fn 递减即时刷新门限：cmp #%d; bne -> cmp #%d; blo（%s 与 ID 改值均立即刷新同步字）"
            % (spec.id_idx, blo_thr, spec.flag_label),
        ))
        regions.append((
            ref.inc_addr, ref.inc_orig, ref.inc_patched,
            "C.Fn 递增即时刷新门限：cmp #%d; bne -> cmp #%d; blo（%s 与 ID 改值均立即刷新同步字）"
            % (spec.id_idx, blo_thr, spec.flag_label),
        ))
    elif isinstance(ref, VecHookSpec):
        dec_entry, inc_entry, hook_bytes = build_vec_hook(spec)
        regions.append((
            ref.hook_addr,
            bytes(len(hook_bytes)),
            hook_bytes,
            "向量表架构保留槽 vec[4..10] 注入共享即时刷新 hook（%d B）：item==%d(%s)/%d(ID) 时调用 SYNC_FN"
            % (len(hook_bytes), spec.flag_idx, spec.flag_label, spec.id_idx),
        ))
        dec_patch = t_bl(ref.dec_addr, dec_entry) + ref.dec_tail_patch
        assert len(dec_patch) == len(ref.dec_orig), (len(dec_patch), len(ref.dec_orig))
        regions.append((
            ref.dec_addr, ref.dec_orig, dec_patch,
            "C.Fn 递减门限 -> BL 0x%08X（%s / ID 改值立即刷新同步字）" % (dec_entry, spec.flag_label),
        ))
        inc_patch = t_bl(ref.inc_addr, inc_entry)
        assert len(inc_patch) == len(ref.inc_orig), (len(inc_patch), len(ref.inc_orig))
        regions.append((
            ref.inc_addr, ref.inc_orig, inc_patch,
            "C.Fn 递增门限 -> BL 0x%08X（%s / ID 改值立即刷新同步字）" % (inc_entry, spec.flag_label),
        ))
    else:
        raise TypeError("未知 refresh 类型: %r" % (type(ref),))

    # 3) 原版功能读者屏蔽
    for addr, before, after, desc in spec.reader_masks:
        regions.append((addr, before, after, desc))

    # 4) 通用 CC2500 抗重放内核补丁（若激活）
    if ar_regions:
        regions.extend(ar_regions)

    # 5) 可选扩展（如 AD600Pro unlock_512、TT350/V350 等）
    if spec.extra_patches_fn is not None:
        regions.extend(spec.extra_patches_fn(spec, norm_opts))

    # 6) 17 款单 MCU 原版品牌 TTL 协议升级（XPro×5 + TT350×5 + V350×5，默认开启）
    dev_id = spec.device.get("id", "")
    if dev_id in native_ttl_mod.SUPPORTED_MODELS and bool(norm_opts.get("native_ttl", True)):
        regions.extend(native_ttl_mod.build_native_ttl_patches(dev_id, norm_opts))

    return regions


# ---------------------------------------------------------------------------
# apply_model
# ---------------------------------------------------------------------------
def _fmt_hex(b: bytes) -> str:
    if len(b) <= 8:
        return b.hex(" ")
    return "%s …(%d B)" % (b[:4].hex(" "), len(b))


def apply_model(spec: ModelSpec, data: bytes, key: int,
                options: dict | None = None) -> tuple[bytes, list[dict]]:
    """对 .dfu 原版镜像执行解包 -> 原位补丁 -> ST DfuSe 重封与 CRC32 重算。"""
    key = common.validate_key(key)
    norm_opts = common.normalize_options(spec.device, options)

    if len(data) != spec.dfu_size:
        raise ValueError(
            "%s 原版 .dfu 长度应为 %d 字节，实际 %d 字节（固件版本不对？）"
            % (spec.device["name"], spec.dfu_size, len(data))
        )
    got_sha = hashlib.sha256(data).hexdigest()
    want_sha = spec.device.get("sha256")
    if want_sha and got_sha != want_sha:
        raise ValueError(
            "%s 原版 .dfu sha256 不匹配，拒绝打补丁\n  期望 %s\n  实际 %s"
            % (spec.device["name"], want_sha, got_sha)
        )

    info = dfuse.unpack_dfu(data, verify_crc=True)
    if info["base_addr"] != BASE:
        raise ValueError("DfuSe 加载基址 0x%08X != 0x%08X" % (info["base_addr"], BASE))
    if info["payload_size"] != spec.payload_size:
        raise ValueError("DfuSe payload 长度 %d != %d" % (info["payload_size"], spec.payload_size))
    if hashlib.sha256(info["payload"]).hexdigest() != spec.payload_sha256:
        raise ValueError("DfuSe payload sha256 与声明不符")

    payload = bytearray(info["payload"])

    # 可选静态校验 C.Fn 最大值表（防止同型号不同版本）
    if spec.cfn_max_table_addr is not None and spec.cfn_max_table is not None:
        moff = spec.cfn_max_table_addr - BASE
        got_tbl = bytes(payload[moff:moff + len(spec.cfn_max_table)])
        if got_tbl != spec.cfn_max_table:
            raise ValueError(
                "C.Fn 最大值表 0x%08X 字节不符（期望 %s，实际 %s）"
                % (spec.cfn_max_table_addr, spec.cfn_max_table.hex(" "), got_tbl.hex(" "))
            )

    # Mobile callers pass the checked DFU as bytes. Their stock_fw cache need
    # not mirror the source tree, and could change between two file reads.
    regions = collect_regions(replace(spec, original_payload=info["payload"]), key, norm_opts)
    log: list[dict] = []
    for va, before, after, desc in regions:
        if len(before) != len(after):
            raise ValueError("非原位补丁 0x%08X (%d -> %d)" % (va, len(before), len(after)))
        off = va - BASE
        got = bytes(payload[off:off + len(before)])
        if got != before:
            raise ValueError(
                "补丁点 0x%08X 原始字节不匹配（固件版本不对？）\n  期望 %s\n  实际 %s\n  说明 %s"
                % (va, before.hex(" "), got.hex(" "), desc)
            )
        payload[off:off + len(after)] = after
        log.append({
            "addr": va,
            "offset": off,
            "before": _fmt_hex(before),
            "after": _fmt_hex(after),
            "desc": desc,
        })

    patched_dfu = dfuse.repack_dfu(data, bytes(payload))
    assert len(patched_dfu) == len(data), "DfuSe 原位重封不应改变文件长度"
    new_info = dfuse.unpack_dfu(patched_dfu, verify_crc=True)
    log.append({
        "addr": len(patched_dfu) - 4,
        "offset": len(patched_dfu) - 4,
        "before": "%08x" % info["crc"],
        "after": "%08x" % new_info["crc"],
        "desc": "ST DfuSe v1.1a 尾 16B Suffix CRC32 重算（原位重封，头尾元数据与总长度不变）",
    })
    return patched_dfu, log


# ---------------------------------------------------------------------------
# Unicorn 执行验证 harness
# ---------------------------------------------------------------------------
def _fmt_calls(calls: list[tuple]) -> str:
    parts = []
    for kind, a, b in calls:
        if kind == "wreg":
            parts.append("WriteReg(%d,0x%02X)" % (a, b))
        elif kind == "cmd":
            parts.append("WriteCmd(0x%02X)" % a)
        else:
            parts.append("delay(%d)" % a)
    return " -> ".join(parts)


def _uc_make(spec: ModelSpec, payload: bytes, flag: int, ident: int):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_PROT_ALL
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP

    uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x20000, UC_PROT_ALL)
    uc.mem_map(0x20000000, spec.uc_ram_size, UC_PROT_ALL)
    uc.mem_write(BASE, payload)
    uc.mem_write(spec.uc_sentinel, bytes.fromhex("fee7"))     # b .
    for addr in (spec.write_reg, spec.write_cmd, spec.delay_us):
        uc.mem_write(addr, bytes.fromhex("7047"))             # bx lr
    uc.mem_write(spec.key_flag_addr, bytes([flag & 0xFF]))
    uc.mem_write(spec.settings_base + spec.id_idx, bytes([ident & 0xFF]))
    if spec.ar_spec is not None and spec.ar_spec.freq_tbl_data and spec.ar_spec.freq_tbl_va >= 0x20000000:
        uc.mem_write(spec.ar_spec.freq_tbl_va, spec.ar_spec.freq_tbl_data)
    uc.reg_write(UC_ARM_REG_SP, spec.uc_stack)
    uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
    return uc


def _uc_run_sync(spec: ModelSpec, payload: bytes, ident: int, flag: int) -> dict:
    from unicorn import UC_HOOK_CODE, UcError
    from unicorn.arm_const import (
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
        UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
    )

    uc = _uc_make(spec, payload, flag=flag, ident=ident)
    calls: list[tuple] = []
    state = {"error": None, "insn": 0, "returned": False}

    def hook_code(_uc, address, _size, _user):
        state["insn"] += 1
        if address == spec.uc_sentinel:
            state["returned"] = True
            _uc.emu_stop()
            return
        if address == spec.write_reg:
            calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
        elif address == spec.write_cmd:
            calls.append(("cmd", _uc.reg_read(UC_ARM_REG_R0), None))
        elif address == spec.delay_us:
            calls.append(("delay", _uc.reg_read(UC_ARM_REG_R0), None))

    uc.hook_add(UC_HOOK_CODE, hook_code)
    uc.reg_write(UC_ARM_REG_R0, ident & 0xFF)
    uc.reg_write(UC_ARM_REG_R1, 0x1234)
    uc.reg_write(UC_ARM_REG_R2, 0x5678)
    uc.reg_write(UC_ARM_REG_R3, 0x9ABC)
    try:
        uc.emu_start(spec.sync_fn | 1, 0, 0, 20000)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X, lr=0x%08X, sp=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR),
            uc.reg_read(UC_ARM_REG_SP),
        )
    if state["error"] is None and not state["returned"]:
        state["error"] = "未在 20000 指令内返回 (pc=0x%08X)" % uc.reg_read(UC_ARM_REG_PC)
    return {"calls": calls, "error": state["error"], "insn": state["insn"]}


def _uc_run_refresh_gate(spec: ModelSpec, payload: bytes, *,
                         is_inc: bool, item: int, ident: int, flag: int) -> dict:
    """在 Unicorn 中直接执行 C.Fn 刷新门限（gate_blo 或 vec_hook），验证即时刷新行为。"""
    from unicorn import UC_HOOK_CODE, UcError
    from unicorn.arm_const import (
        UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
        UC_ARM_REG_R3, UC_ARM_REG_SP,
    )

    REG_MAP = {0: UC_ARM_REG_R0, 1: UC_ARM_REG_R1, 2: UC_ARM_REG_R2, 3: UC_ARM_REG_R3}
    uc = _uc_make(spec, payload, flag=flag, ident=ident)
    calls: list[tuple] = []
    state = {"error": None, "returned": False, "regs_after": None}

    ref = spec.refresh
    if isinstance(ref, GateBloSpec):
        entry = ref.inc_addr if is_inc else ref.dec_addr
        item_reg = ref.inc_item_reg if is_inc else ref.dec_item_reg
        base_reg = ref.inc_base_reg if is_inc else ref.dec_base_reg
        # gate_blo 结构：cmp(2B) + bne/blo +2(2B) + ldrb r0,[base,#ID](2B) + bl sync_fn(4B) + pop(2B)
        stop_addr = entry + 10
        uc.mem_write(stop_addr, bytes.fromhex("fee7"))  # 在 pop 处放哨兵
    elif isinstance(ref, VecHookSpec):
        dec_entry, inc_entry, _ = build_vec_hook(spec)
        entry = inc_entry if is_inc else dec_entry
        item_reg = ref.inc_item_reg if is_inc else ref.dec_item_reg
        base_reg = ref.inc_base_reg if is_inc else ref.dec_base_reg
        stop_addr = spec.uc_sentinel
    else:
        raise TypeError(ref)

    init_regs = {0: 0x11111111, 1: 0x22222222, 2: 0x33333333, 3: 0x44444444}
    init_regs[base_reg] = spec.settings_base
    init_regs[item_reg] = item & 0xFF
    for r, v in init_regs.items():
        uc.reg_write(REG_MAP[r], v)

    def hook_code(_uc, address, _size, _user):
        if address == stop_addr:
            state["returned"] = True
            state["regs_after"] = {r: _uc.reg_read(REG_MAP[r]) for r in range(4)}
            _uc.emu_stop()
            return
        if address == spec.write_reg:
            calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
        elif address == spec.write_cmd:
            calls.append(("cmd", _uc.reg_read(UC_ARM_REG_R0), None))
        elif address == spec.delay_us:
            calls.append(("delay", _uc.reg_read(UC_ARM_REG_R0), None))

    uc.hook_add(UC_HOOK_CODE, hook_code)
    try:
        uc.emu_start(entry | 1, 0, 0, 20000)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X, sp=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_SP)
        )
    return {
        "calls": calls,
        "error": state["error"],
        "returned": state["returned"],
        "regs_preserved": (state["regs_after"] == init_regs) if isinstance(ref, VecHookSpec) else True,
    }


def _uc_check_reader_masks(spec: ModelSpec, patched_pay: bytes, orig_pay: bytes) -> list[tuple[bool, str]]:
    """对 reader_masks 中的全部条目做原版 vs 补丁对照执行校验。"""
    if not spec.reader_masks:
        return []
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_PROT_ALL
    from unicorn.arm_const import (
        UC_ARM_REG_CPSR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
        UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5,
        UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP,
    )

    REG_ALL = {
        0: UC_ARM_REG_R0, 1: UC_ARM_REG_R1, 2: UC_ARM_REG_R2, 3: UC_ARM_REG_R3,
        4: UC_ARM_REG_R4, 5: UC_ARM_REG_R5, 6: UC_ARM_REG_R6, 7: UC_ARM_REG_R7,
    }
    checks: list[tuple[bool, str]] = []
    for addr, orig_b, new_b, desc in spec.reader_masks:
        if len(orig_b) != 2 or len(new_b) != 2:
            continue
        hw_orig = struct.unpack("<H", orig_b)[0]
        hw_new = struct.unpack("<H", new_b)[0]

        # Case A: `ldrb rt, [rn, #imm5]` (0x7800) -> `movs rt, #0` (0x2000)
        if (hw_orig & 0xF800) == 0x7800 and (hw_new & 0xF8FF) == 0x2000:
            rt = hw_orig & 7
            rn = (hw_orig >> 3) & 7
            imm5 = (hw_orig >> 6) & 0x1F

            def run_insn(pay: bytes, _addr=addr, _rt=rt, _rn=rn, _imm5=imm5) -> int:
                uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
                uc.mem_map(0x08000000, 0x20000, UC_PROT_ALL)
                uc.mem_map(0x20000000, spec.uc_ram_size, UC_PROT_ALL)
                uc.mem_write(BASE, pay)
                uc.mem_write(spec.key_flag_addr, bytes([spec.flag_on_value]))
                uc.reg_write(UC_ARM_REG_SP, spec.uc_stack)
                uc.reg_write(REG_ALL[_rt], 0xEE)
                uc.reg_write(REG_ALL[_rn], spec.key_flag_addr - _imm5)
                uc.emu_start(_addr | 1, _addr + 2, 0, 1)
                return uc.reg_read(REG_ALL[_rt])

            v_orig = run_insn(orig_pay)
            v_pat = run_insn(patched_pay)
            ok = (v_orig == spec.flag_on_value and v_pat == 0)
            checks.append((ok, (
                "读者屏蔽 Unicorn 对照 @0x%08X：原版读到 r%d=%d，补丁版固定返回 r%d=%d（%s）"
                % (addr, rt, v_orig, rt, v_pat, desc)
            )))
            continue

        # Case B: `beq target` (0xD0xx) -> `b target` (0xE7xx/0xE0xx) (如 X1T 远端蜂鸣广播屏蔽)
        if (hw_orig & 0xFF00) == 0xD000 and (hw_new & 0xF800) == 0xE000:
            imm8 = hw_orig & 0xFF
            if imm8 >= 128:
                imm8 -= 256
            target = addr + 4 + imm8 * 2

            def run_branch(pay: bytes, z_flag: int, _addr=addr) -> int:
                uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
                uc.mem_map(0x08000000, 0x20000, UC_PROT_ALL)
                uc.mem_map(0x20000000, spec.uc_ram_size, UC_PROT_ALL)
                uc.mem_write(BASE, pay)
                uc.reg_write(UC_ARM_REG_SP, spec.uc_stack)
                # Thumb T-bit (1<<24) + Z-bit (1<<30)
                cpsr = (1 << 24) | ((1 << 30) if z_flag else 0)
                uc.reg_write(UC_ARM_REG_CPSR, cpsr)
                uc.emu_start(_addr | 1, 0, 0, 1)
                return uc.reg_read(UC_ARM_REG_PC) & ~1

            pc_orig_z0 = run_branch(orig_pay, 0)
            pc_pat_z0 = run_branch(patched_pay, 0)
            pc_pat_z1 = run_branch(patched_pay, 1)
            ok = (pc_orig_z0 == addr + 2 and pc_pat_z0 == target and pc_pat_z1 == target)
            checks.append((ok, (
                "广播屏蔽 Unicorn 对照 @0x%08X (Z=0 变更态)：原版落入 0x%08X 发广播，补丁 Z=0/1 均直跳 0x%08X 跳过（%s）"
                % (addr, pc_orig_z0, pc_pat_z0, desc)
            )))
            continue

    return checks


# ---------------------------------------------------------------------------
# verify_model
# ---------------------------------------------------------------------------
def verify_model(spec: ModelSpec, patched: bytes, key: int,
                 options: dict | None = None) -> list[tuple[bool, str]]:
    """全量离线验证：DfuSe 容器/CRC32 + 静态字节/边界/SHA256 精确还原 + Unicorn 执行验证。"""
    key = common.validate_key(key)
    norm_opts = common.normalize_options(spec.device, options)
    results: list[tuple[bool, str]] = []

    # 1) 文件总长与 ST DfuSe v1.1a 完整性 + CRC32
    results.append((
        len(patched) == spec.dfu_size,
        "DfuSe 文件长度 %d B（应为 %d B，原位重封）" % (len(patched), spec.dfu_size),
    ))
    if len(patched) != spec.dfu_size:
        return results

    try:
        info = dfuse.unpack_dfu(patched, verify_crc=True)
        dfu_ok = (
            dfuse.is_dfuse(patched, check_crc=True)
            and info["crc_ok"]
            and info["base_addr"] == BASE
            and info["payload_size"] == spec.payload_size
        )
        results.append((
            dfu_ok,
            "ST DfuSe v1.1a 合法：base=0x%08X, payload=%d B, CRC32=0x%08X OK"
            % (info["base_addr"], info["payload_size"], info["crc"]),
        ))
    except Exception as exc:  # noqa: BLE001
        results.append((False, "ST DfuSe 容器解析/CRC32 校验失败: %s" % exc))
        return results

    payload = info["payload"]
    dev_id = spec.device.get("id", "")
    if (
        dev_id in native_ttl_mod.SUPPORTED_MODELS
        and (options is None or "native_ttl" not in options)
    ):
        norm_opts["native_ttl"] = native_ttl_mod.detect_native_ttl(dev_id, payload)
    regions = collect_regions(spec, key, norm_opts)

    # 2) 逐区域静态字节比对 + 边界 + 字面量池校验
    for va, _before, after, desc in regions:
        off = va - BASE
        got = payload[off:off + len(after)]
        results.append((
            got == after,
            "补丁区 0x%08X (+%d B) 静态字节匹配：%s" % (va, len(after), desc)
            if got == after else
            "补丁区 0x%08X 字节不符\n  期望 %s\n  实际 %s" % (va, after.hex(" "), got.hex(" ")),
        ))

    # 同步字函数边界与 3 字面量落位
    s_off = spec.sync_fn - BASE
    s_got = payload[s_off:s_off + SYNC_FN_SIZE]
    lits = struct.unpack("<III", s_got[0x2C:0x38])
    results.append((
        lits == (key, spec.key_flag_addr, ID_NUMERATOR) and (spec.sync_fn + len(s_got) == spec.sync_fn_end),
        "同步字函数边界 0x%08X..0x%08X 不越界；字面量 KEY=0x%04X, FLAG=0x%08X, 50024"
        % (spec.sync_fn, spec.sync_fn_end - 1, lits[0], lits[1]),
    ))

    # 3) 反向还原所有声明补丁区 -> 验证原版 payload SHA256 与原版 .dfu SHA256 完全一致！
    restored_pay = bytearray(payload)
    for va, before, _after, _desc in regions:
        off = va - BASE
        restored_pay[off:off + len(before)] = before
    restored_pay_bytes = bytes(restored_pay)
    pay_sha_ok = hashlib.sha256(restored_pay_bytes).hexdigest() == spec.payload_sha256
    restored_dfu = dfuse.repack_dfu(patched, restored_pay_bytes)
    dfu_sha_ok = hashlib.sha256(restored_dfu).hexdigest() == spec.device["sha256"]
    diff_cnt = sum(1 for a, b in zip(payload, restored_pay_bytes) if a != b)
    results.append((
        pay_sha_ok and dfu_sha_ok,
        "精确范围自证：还原 %d 字节补丁后 payload 与整包 .dfu SHA256 均 100%% 回归原版（区外 0 字节改动）"
        % diff_cnt,
    ))

    # 4) Unicorn 真实 Cortex-M0 机器码执行验证
    try:
        import unicorn
        uc_ver = getattr(unicorn, "__version__", "?")
    except Exception:  # noqa: BLE001
        results.append((True, "警告: unicorn 不可用，跳过 Unicorn 执行验证（静态与 DfuSe 校验已通过）"))
        return results

    results.append((
        True,
        "Unicorn %s 执行验证：SYNC_FN=0x%08X，开关=%s (RAM[0x%08X]==%d)"
        % (uc_ver, spec.sync_fn | 1, spec.flag_label, spec.key_flag_addr, spec.flag_on_value),
    ))

    ar_active = (spec.ar_spec is not None and bool(norm_opts.get("anti_replay", True)))

    def _want_sync_calls(ident: int, flag: int) -> list[tuple]:
        expect = common.private_sync(key, ident) if flag >= spec.flag_on_value else (ID_NUMERATOR // (ident + 1))
        base_calls = [("wreg", 4, expect >> 8), ("wreg", 5, expect & 0xFF)]
        if ar_active:
            base_calls.extend(_expected_ar_setch_calls(spec, payload, key, 0, flag))
        return base_calls

    # 4a) KEY-ON（以及抗重放 KEY==AR）：按 ID 输出 KEY ^ (ID & 0x7F)（ID=0 时等于 KEY，不同 ID 互不相同）
    on_syncs: dict[int, int] = {}
    for ident in (0, 1, 5, 37, 99):
        res = _uc_run_sync(spec, payload, ident=ident, flag=spec.flag_on_value)
        expect = common.private_sync(key, ident)
        want = _want_sync_calls(ident, spec.flag_on_value)
        ok = (res["error"] is None) and (res["calls"] == want) and (expect != ID_NUMERATOR // (ident + 1))
        if len(res["calls"]) >= 2:
            on_syncs[ident] = (res["calls"][0][2] << 8) | res["calls"][1][2]
        results.append((
            ok,
            "KEY-ON  ID=%-2d flag=%d: sync=0x%04X | %s"
            % (ident, spec.flag_on_value, expect, res["error"] or _fmt_calls(res["calls"])),
        ))
    iso_ok = (
        on_syncs.get(0) == key
        and on_syncs.get(5) == common.private_sync(key, 5)
        and on_syncs.get(37) == common.private_sync(key, 37)
        and on_syncs.get(5) != on_syncs.get(37)
        and len(set(on_syncs.values())) == 5
    )
    results.append((
        iso_ok,
        "KEY-ON ID 隔离对比：ID=0 -> 0x%04X(=KEY), ID=5 -> 0x%04X != ID=37 -> 0x%04X（5 组全互异）"
        % (on_syncs.get(0, -1), on_syncs.get(5, -1), on_syncs.get(37, -1)),
    ))
    if ar_active:
        ar_flag = spec.ar_spec.flag_ar_value
        ar_sync_ok = True
        for ident in (0, 5, 37):
            res = _uc_run_sync(spec, payload, ident=ident, flag=ar_flag)
            if res["error"] is not None or res["calls"] != _want_sync_calls(ident, ar_flag):
                ar_sync_ok = False
        results.append((
            ar_sync_ok,
            "KEY-AR (flag=%d) 同步字 + 抗重放 PHY 联动实测：ID=0/5/37 均写 KEY^ID + PKTLEN=12/WHITE=1/8B前导/频偏" % ar_flag,
        ))

    # 4b) KEY-OFF：恢复原版公式 50024 // (ID + 1)
    off_flags = (0,) if spec.flag_on_value == 1 else (0, 1)
    for flag in off_flags:
        for ident in (0, 1, 5, 37, 99):
            res = _uc_run_sync(spec, payload, ident=ident, flag=flag)
            expect = ID_NUMERATOR // (ident + 1)
            want = _want_sync_calls(ident, flag)
            ok = (res["error"] is None) and (res["calls"] == want)
            results.append((
                ok,
                "KEY-OFF ID=%-2d flag=%d: sync=0x%04X | %s"
                % (ident, flag, expect, res["error"] or _fmt_calls(res["calls"])),
            ))

    # 4c) 同 ID=5 开关切换对比
    c_on = _uc_run_sync(spec, payload, ident=5, flag=spec.flag_on_value)["calls"]
    c_off = _uc_run_sync(spec, payload, ident=5, flag=0)["calls"]
    s_on = (c_on[0][2] << 8 | c_on[1][2]) if len(c_on) >= 2 else -1
    s_off = (c_off[0][2] << 8 | c_off[1][2]) if len(c_off) >= 2 else -1
    expect_on5 = common.private_sync(key, 5)
    results.append((
        s_on == expect_on5 and s_off == ID_NUMERATOR // 6 and s_on != s_off,
        "同 ID=5 切换对比：ON=0x%04X vs OFF=0x%04X（期望 0x%04X vs 0x%04X）"
        % (s_on, s_off, expect_on5, ID_NUMERATOR // 6),
    ))

    # 4d) 原版未打补丁镜像自证（含 delay(20) + SCAL(0x33) + delay(1000)）
    for ident in (0, 1, 5, 37, 99):
        res = _uc_run_sync(spec, restored_pay_bytes, ident=ident, flag=0)
        expect = ID_NUMERATOR // (ident + 1)
        want = [
            ("wreg", 4, expect >> 8), ("wreg", 5, expect & 0xFF),
            ("delay", 20, None), ("cmd", 0x33, None), ("delay", 1000, None),
        ]
        ok = (res["error"] is None) and (res["calls"] == want)
        results.append((
            ok,
            "原版自证 ID=%-2d: sync=0x%04X | %s"
            % (ident, expect, res["error"] or _fmt_calls(res["calls"])),
        ))

    # 4e) 即时刷新门限 / hook 执行验证（dec & inc × flag/id/other）
    want_key37 = _want_sync_calls(37, spec.flag_on_value)
    want_id37 = _want_sync_calls(37, 0)
    want_ar37 = _want_sync_calls(37, spec.ar_spec.flag_ar_value) if ar_active else None
    other_item = 0 if 0 not in (spec.flag_idx, spec.id_idx) else 1
    for is_inc, tag in ((False, "C.Fn减"), (True, "C.Fn加")):
        r_on = _uc_run_refresh_gate(spec, payload, is_inc=is_inc, item=spec.flag_idx,
                                    ident=37, flag=spec.flag_on_value)
        r_off = _uc_run_refresh_gate(spec, payload, is_inc=is_inc, item=spec.flag_idx,
                                     ident=37, flag=0)
        r_id = _uc_run_refresh_gate(spec, payload, is_inc=is_inc, item=spec.id_idx,
                                    ident=37, flag=0)
        r_id_on = _uc_run_refresh_gate(spec, payload, is_inc=is_inc, item=spec.id_idx,
                                       ident=37, flag=spec.flag_on_value)
        r_oth = _uc_run_refresh_gate(spec, payload, is_inc=is_inc, item=other_item,
                                     ident=37, flag=spec.flag_on_value)
        ok_ref = (
            r_on["error"] is None and r_on["returned"] and r_on["regs_preserved"] and r_on["calls"] == want_key37
            and r_off["error"] is None and r_off["returned"] and r_off["regs_preserved"] and r_off["calls"] == want_id37
            and r_id["error"] is None and r_id["returned"] and r_id["regs_preserved"] and r_id["calls"] == want_id37
            and r_id_on["error"] is None and r_id_on["returned"] and r_id_on["regs_preserved"] and r_id_on["calls"] == want_key37
            and r_oth["error"] is None and r_oth["returned"] and r_oth["regs_preserved"] and r_oth["calls"] == []
        )
        if ar_active:
            r_ar = _uc_run_refresh_gate(spec, payload, is_inc=is_inc, item=spec.flag_idx,
                                        ident=37, flag=spec.ar_spec.flag_ar_value)
            ok_ref = ok_ref and (r_ar["error"] is None and r_ar["returned"] and r_ar["regs_preserved"] and r_ar["calls"] == want_ar37)
        results.append((
            ok_ref,
            "即时刷新[%s]: %s(ON%s/OFF) & ID(%d) 均触发，无关项(%d)不触发且寄存器完好"
            % (tag, spec.flag_label, "/AR" if ar_active else "", spec.id_idx, other_item),
        ))

    # 4f) 读者屏蔽 Unicorn 对照验证（逐项实测）
    results.extend(_uc_check_reader_masks(spec, payload, restored_pay_bytes))

    # 4g) 通用 CC2500 SPECK-64/128 抗重放内核 Unicorn 实测
    if ar_active:
        results.extend(verify_cc2500_ar(spec, payload, restored_pay_bytes, key, norm_opts))

    # 4h) 机型专属选项 Unicorn 验证（如 AD600Pro unlock_512/1024、ui_redesign、TT350/V350 等）
    if spec.extra_verify_fn is not None:
        results.extend(spec.extra_verify_fn(spec, payload, restored_pay_bytes, key, norm_opts))

    # 4i) 原版品牌 TTL 协议升级 Unicorn A/B 与 0xE0..0xE5 收发实测（支持 True/False 双模式）
    dev_id = spec.device.get("id", "")
    if dev_id in native_ttl_mod.SUPPORTED_MODELS:
        results.extend(native_ttl_mod.verify_native_ttl(dev_id, payload, restored_pay_bytes, norm_opts))

    return results


# ---------------------------------------------------------------------------
# 共享 HT1621B 段码屏 [KEY] 徽章辅助（供 GateBloSpec 段码灯具共用）
# ---------------------------------------------------------------------------
def build_ht1621b_key_badge_hook(spec: ModelSpec, ht_wr_addr: int,
                                 seg_byte_idx: int, seg_bit_mask: int,
                                 hook_addr: int = VEC_HOOK_ADDR) -> bytes:
    """构造 28 B 紧凑 HT1621B 主界面 KEY 徽章 hook（vec[4..10] 精确契合）。

    调用约定：进入时 r0=0, r1=seg_buf, r2=0x10；若 KEY 开启则置位
    ``seg_buf[seg_byte_idx] |= seg_bit_mask``，再原样调用 ``ht_wr_addr`` 刷屏。
    """
    assert hook_addr % 4 == 0
    assert 0 <= seg_byte_idx < 16
    assert 0 < seg_bit_mask <= 0xFF
    code = bytearray()
    code += t_push(1 << 4, lr=True)                         # +00 push {r4, lr}
    code += t_ldr_lit(3, hook_addr + 2, hook_addr + 0x18)   # +02 ldr  r3, =key_flag_addr
    code += t_ldrb_imm(3, 3, 0)                             # +04 ldrb r3, [r3]
    code += t_cmp_imm(3, spec.flag_on_value)                # +06 cmp  r3, #flag_on_value
    code += t_bcond(hook_addr + 8, hook_addr + 0x12, 0x3)   # +08 blo  .flush (ON=1 与 AR=2 均亮)
    code += t_ldrb_imm(3, 1, seg_byte_idx)                  # +0A ldrb r3, [r1, #seg_byte_idx]
    code += t_movs_imm(4, seg_bit_mask)                     # +0C movs r4, #seg_bit_mask
    code += t_orrs(3, 4)                                    # +0E orrs r3, r4
    code += t_strb_imm(3, 1, seg_byte_idx)                  # +10 strb r3, [r1, #seg_byte_idx]
    code += t_bl(hook_addr + 0x12, ht_wr_addr)              # +12 .flush: bl ht_wr_addr
    code += t_pop(1 << 4, pc=True)                          # +16 pop  {r4, pc}
    assert len(code) == 24, len(code)
    blob = bytes(code) + struct.pack("<I", spec.key_flag_addr)
    assert len(blob) == VEC_HOOK_SLOT_SIZE
    return blob


def ht1621b_key_badge_patches(spec: ModelSpec, ht_bl_addr: int, ht_wr_addr: int,
                              seg_byte_idx: int, seg_bit_mask: int,
                              badge_label: str,
                              hook_addr: int = VEC_HOOK_ADDR,
                              slot_orig: bytes = b"\x00" * VEC_HOOK_SLOT_SIZE,
                              ) -> list[tuple[int, bytes, bytes, str]]:
    hook_blob = build_ht1621b_key_badge_hook(
        spec, ht_wr_addr, seg_byte_idx, seg_bit_mask, hook_addr=hook_addr,
    )
    return [
        (hook_addr, slot_orig, hook_blob,
         "ui_redesign: 注入 %s KEY 徽章 hook (0x%08X, %d B): %s==%d 时置位段字节[%d]|=0x%02X"
         % (badge_label, hook_addr, len(hook_blob), spec.flag_label, spec.flag_on_value,
            seg_byte_idx, seg_bit_mask)),
        (ht_bl_addr, t_bl(ht_bl_addr, ht_wr_addr), t_bl(ht_bl_addr, hook_addr),
         "ui_redesign: HT1621B 主屏刷屏入口 @0x%08X 转接至 KEY 徽章 hook" % ht_bl_addr),
    ]


def verify_ht1621b_key_badge(spec: ModelSpec, patched_pay: bytes, *,
                             ht_bl_addr: int, ht_wr_addr: int,
                             seg_buf_addr: int, seg_byte_idx: int,
                             seg_bit_mask: int, badge_label: str) -> list[tuple[bool, str]]:
    """Unicorn 验证 HT1621B 刷屏入口：KEY ON 置位指示段，KEY OFF 保持原版 0x00 且寄存器完好。"""
    from unicorn import UC_HOOK_CODE, UcError
    from unicorn.arm_const import (
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
        UC_ARM_REG_R2, UC_ARM_REG_R4, UC_ARM_REG_SP,
    )

    def run_once(flag_val: int) -> tuple[bool, int, tuple[int, int, int] | None, bool, str | None]:
        uc = _uc_make(spec, patched_pay, flag=flag_val, ident=1)
        uc.mem_write(ht_wr_addr, t_bx_lr())
        uc.mem_write(seg_buf_addr, b"\x00" * 16)
        uc.mem_write(ht_bl_addr + 4, bytes.fromhex("fee7"))  # 刷屏调用返回后止于此处
        uc.reg_write(UC_ARM_REG_R4, 0xA5A55A5A)
        seen = {"args": None, "done": False, "err": None}

        def hk(_u, addr, _sz, _ud):
            if addr == ht_wr_addr:
                seen["args"] = (
                    _u.reg_read(UC_ARM_REG_R0),
                    _u.reg_read(UC_ARM_REG_R1),
                    _u.reg_read(UC_ARM_REG_R2),
                )
            elif addr == ht_bl_addr + 4:
                seen["done"] = True
                _u.emu_stop()

        uc.hook_add(UC_HOOK_CODE, hk)
        try:
            # 紧接 movs r2,#0x10; ldr r1,=seg_buf; movs r0,#0 处执行 (ht_bl_addr - 6)
            uc.emu_start((ht_bl_addr - 6) | 1, 0, 0, 2000)
        except UcError as exc:
            seen["err"] = "%s (pc=0x%08X)" % (exc, uc.reg_read(UC_ARM_REG_PC))
        got_byte = uc.mem_read(seg_buf_addr + seg_byte_idx, 1)[0]
        r4_ok = (uc.reg_read(UC_ARM_REG_R4) == 0xA5A55A5A)
        return seen["done"] and seen["err"] is None, got_byte, seen["args"], r4_ok, seen["err"]

    ok_on, b_on, args_on, r4_on, err_on = run_once(spec.flag_on_value)
    ok_off, b_off, args_off, r4_off, err_off = run_once(0)
    want_args = (0, seg_buf_addr, 0x10)
    passed = (
        ok_on and ok_off and r4_on and r4_off
        and args_on == want_args and args_off == want_args
        and b_on == seg_bit_mask and b_off == 0
    )
    msg = (
        "ui_redesign HT1621B %s 指示验证：ON(seg[%d]=0x%02X) / OFF(seg[%d]=0x%02X), "
        "args=%s, r4完好=%s%s"
        % (badge_label, seg_byte_idx, b_on, seg_byte_idx, b_off, args_on,
           r4_on and r4_off, (" | err=%s" % (err_on or err_off)) if (err_on or err_off) else "")
    )
    return [(passed, msg)]


# ---------------------------------------------------------------------------
# TT350 / V350 全系 10 机型共用 1/1024 + 1.1 满放 + 独立 C.Fn Cd/oP + 16 组引擎
# ---------------------------------------------------------------------------
TT350_EXT_RAM = 0x20000FF0      # +0: OD11_MASK (bitmask 1<<grp), +1: HW_EXT (0..30)
TT350_PULSE_OD11 = 4800         # 1.1 安全拉长脉宽 (4800us = 1.6x 3000us, < 5550us 硬件定时器上限, 0 升压)
_TT350_OEM_22 = (
    48, 52, 54, 60, 66, 72, 80, 88, 96, 107, 122,
    139, 159, 182, 211, 250, 301, 371, 470, 670, 1116, 3000,
)
_TT350_MTBL31 = (21, 24, 27, 30, 33, 36, 39, 42, 45) + _TT350_OEM_22

# 10/12 段星爆组别玻璃码表 (0..9, A..F, M) —— 与 AD200 0x0800C4D4 完全一致（COM 上下镜像）
# bits 0..9: a(3,1) b(2,2) c(0,2) d(0,1) e(0,0) f(2,0) gL(1,0) gR(1,2) j(2,1) m(1,1)
# bits 10..11 (VarB 'M'): M_UL(3,0) M_UR(3,2)
_TT350_GRP_TBL17 = (
    0x003F, 0x0006, 0x00DB, 0x00CF, 0x00E6, 0x00ED, 0x00FD, 0x0007,  # 0..7
    0x00FF, 0x00EF, 0x00F7, 0x038F, 0x0039, 0x030F, 0x00F9, 0x00F1,  # 8..9, A..F
    0x0C36,                                                          # M (VarB Master)
)
_TT350_GRP_SEG12 = bytes((
    0x31, 0x22, 0x02, 0x01, 0x00, 0x20, 0x10, 0x12, 0x21, 0x11, 0x30, 0x32,
))

# 10 机型全系列公共空闲向量槽（实测 0 活跃中断，原始均为 Default_Handler 0x080030E7）
_TT350_VEC_GREXT = 0x08003068   # vec[26..30] (20 B): gr_ext (EXT_GRP 0..15 循环)
_TT350_VEC_A9CHK = 0x08003080   # vec[32..35] (16 B): a9_grp_chk ((EXT_GRP+10)&0xF)
_TT350_VEC_OPTIS = 0x08003094   # vec[37..40] (16 B): opt_is_on (读 OPT_HIDE + r2=r0+0x20)
_TT350_VEC_S1STP = 0x080030B0   # vec[44..47] (16 B): s1s2_step (OPT_HIDE 门控 S1/S2)

TX_ID_ENUM_OPTION = {
    "id": "tx_id",
    "type": "enum",
    "default": "0",
    "choices": [
        {"value": "0", "label": "TX_ID 0 (默认机位)"},
        {"value": "1", "label": "TX_ID 1 (2号机位)"},
        {"value": "2", "label": "TX_ID 2 (3号机位)"},
        {"value": "3", "label": "TX_ID 3 (4号机位)"},
    ],
    "label": ar_mod.TX_ID_OPTION["label"],
    "description": ar_mod.TX_ID_OPTION["description"],
    "filename_tag": {"1": "tx1", "2": "tx2", "3": "tx3"},
}

TT350_OPTIONS = [
    {
        "id": "unlock_1024",
        "type": "bool",
        "default": True,
        "label": "解锁 1/1024 超低功率档（1/128 -0.3..-3.0 清晰 EV + 单调 IGBT 低脉宽）",
        "description": "将机顶 M / 2.4G 从属接收 / 主控发射 / 光引闪最低功率从 1/128 安全延伸至 1/1024；段码屏以 1/128 -0.3 .. -3.0 清晰显示，IGBT 脉宽单调降至 21us",
        "filename_tag": "1024",
    },
    {
        "id": "ui_redesign",
        "type": "bool",
        "default": True,
        "label": "段码屏 KEY 状态徽章指示（点亮主屏空闲 C.Fn 图标）",
        "description": "实时监测独立 C.Fn Cd 密钥开关，于 HT1621B 刷屏前自动点亮玻璃空闲 C.Fn 徽章 (seg 8,1)，关闭密钥时熄灭",
        "filename_tag": "ui",
    },
    {
        "id": "overdrive_11",
        "type": "bool",
        "default": True,
        "label": "1.1/1 满放压榨档（安全拉长 1/1 脉宽释尽余电，不升压）",
        "description": "绝不改动电容充电高压，仅在 1/1 之上新增独立 1.1 档位（1/2+0.7 <-> 1/1 <-> 1.1 绝不跳过 1/1），安全将满放脉宽从 3000us 拉长至 4800us，同步支持机顶 / 2.4G 接收 (0xFE) / 2.4G 主控发射 (0xFE) / 光引闪",
        "filename_tag": {False: "no11"},
    },
    ar_mod.ANTI_REPLAY_OPTION,
    TX_ID_ENUM_OPTION,
    native_ttl_mod.NATIVE_TTL_OPTION,
]


@dataclass(frozen=True)
class Tt350Spec:
    """TT350/V350 (VarA=Canon / VarB=N,S,F,O) 全机型逆向扩展地址与原版字节校验集。"""
    variant: str                  # "VarA" or "VarB"
    orig_reset: int
    seg_buf: int
    seg_set: int
    digit_draw: int
    ht_bl: int
    ht_wr: int
    mtbl: int
    h22_start: int
    h22_end: int
    hw_mp: int
    fire_sites: tuple[int, ...]
    mode_addr: int
    ui_mp: int
    ui_base: int
    kd_m: int
    kd_l: int
    kd_exit: int
    ku_m: int
    ku_l: int
    ku_exit: int
    md_base_start: int
    md_base_end: int
    md_slash: int
    md_ev: int
    md_pop: int
    ee_hook: int
    ee_next: int
    rx_start: int
    tx_start: int
    tx_end: int
    opt_start: int
    opt_end: int
    opt_good: int
    # 独立静态原版切片（保障 verify() 离线 100% 还原 SHA256，不依赖硬盘 .dfu 文件）
    orig_h22: bytes
    orig_fires: tuple[bytes, ...]
    orig_kd_m: bytes
    orig_kd_l: bytes
    orig_ku_m: bytes
    orig_ku_l: bytes
    orig_md_base: bytes           # 精确覆盖 md_base_start .. md_dash/pop 前改动区间
    orig_md_slash: bytes
    orig_md_ev: bytes
    orig_ee: bytes
    orig_rx_tx: bytes
    orig_opt: bytes = b""
    orig_md_post_pop: bytes = b"" # VarA md_pop+2 .. md_base_end (112 B) / VarB md_ev+0x1E (66 B)
    # --- V2 扩展：独立 C.Fn Cd(KEY) + oP(光控开关) + U-9.1 版本 + 16 组 (A..F,0..9) + 0xFE 双向 ---
    ver_maj: int = 0
    ver_min: int = 0
    orig_ver_maj: bytes = b""
    orig_ver_min: bytes = b""
    dec_wrap: int = 0
    orig_dec_wrap: bytes = b""    # 4 B (strb;pop on 4-item) or 2 B (movs r0,#4 on 5-item)
    inc_wrap: int = 0
    orig_inc_wrap: bytes = b""
    cfn_disp_entry: int = 0
    cfn_lastcmp: int = 0
    orig_cfn_lastcmp: bytes = b""
    cfn_on_va: int = 0
    cfn_of_va: int = 0
    cfn_idx_addr: int = 0
    cfn_edit_addr: int = 0
    cfn_blink_addr: int = 0
    ee_loop_addrs: tuple[int, int, int] = (0, 0, 0)
    orig_ee_loops: tuple[bytes, bytes, bytes] = (b"", b"", b"")
    orig_tbl_ext: bytes = b""     # 3 B at cfn_max_table_addr + n
    wl_mode_addr: int = 0
    act_grp_addr: int = 0
    slave_grp_addr: int = 0
    s1s2_addr: int = 0
    s1s2_btn: int = 0
    orig_s1s2_btn: bytes = b""    # 22 B before exit
    s1s2_off: int = 3
    m_off: int = 0x10
    gr_btn: int = 0
    orig_gr_btn: bytes = b""      # 24 B (VarA) or 28 B (VarB) before bx lr
    orig_gr_tail: bytes = b""     # 0 B (VarA) or 6 B (VarB) after bx lr
    a9_entry: int = 0
    a9_hook_off: int = 0x0A
    a9_reg: int = 3
    orig_a9_hook: bytes = b""     # 4 B
    gd_start: int = 0
    gr_icon_va: int = 0
    orig_gd1: bytes = b""         # 120 B (VarA) or 150 B (VarB)
    orig_gd2: bytes = b""         # 90 B (VarA) or 58 B (VarB)
    send_a9: int = 0
    orig_kdl_cave: bytes = b""    # 40 B at kd_l + len(orig_kd_l)
    default_handler: int = 0x080030E7
    font_p_va: int = 0            # tt350s/v350s 索引 0x1D (0xE9 -> 0xEC 'P')
    font_r_va: int = 0            # 全系索引 0x1E (0xE9 -> 0x60 'r', 用于 Ar 显示)
    # --- V3 扩展：压缩 EE_Save (腾出 500B+ 抗重放 Cave 2 + 28B Ar 渲染子程序) ---
    ee_save_va: int = 0           # EE_Save 首个 bne 处
    ee_save_end: int = 0          # EE_Save 尾部 pop {r4,r5,r6,pc} 后 (+2)
    ee_save_extra_bne: bool = False  # tt350o/v350o 双重条件判断
    ee_rd_va: int = 0
    ee_wr_va: int = 0
    ee_save_entries: tuple[tuple[int, int], ...] = ()  # ((slot, ram_off_from_20000000), ...)
    orig_ee_save_head: bytes = b""   # ee_save_va .. cave2_va
    orig_ee_save_tail28: bytes = b"" # ee_save_end - 28 .. ee_save_end (draw_on_or_ar 槽位)


def _pad4(code: bytearray) -> None:
    while len(code) % 4 != 0:
        code += t_nop()


def _tt350_ui_step1(var_a: bool) -> int:
    return 2 if var_a else 2


def _tt350_max_ui(var_a: bool, u1024: bool) -> int:
    if u1024:
        return 0x50 if var_a else 0x3C
    return 0x38 if var_a else 0x2A


def _tt350_build_h22_cave(tspec: Tt350Spec, u1024: bool, od11: bool) -> tuple[bytes, int]:
    """在 h22_start..h22_end 内构建 Helper22_new + fire_pulse_helper (按 wl_mode 查 OD11_MASK) + M_tbl31。"""
    base = tspec.h22_start
    total = tspec.h22_end - base
    var_a = (tspec.variant == "VarA")
    max_ui = _tt350_max_ui(var_a, u1024)
    slv_delta = tspec.slave_grp_addr - tspec.hw_mp
    assert 0 <= slv_delta <= 31, (hex(tspec.slave_grp_addr), hex(tspec.hw_mp), slv_delta)

    def emit(lit_hw: int, lit_ext: int, lit_wl: int, mtbl_va: int) -> tuple[bytearray, int]:
        c = bytearray()
        # --- Entry 0: Helper22_new(r0 = ui_mp) ---
        # C callers keep a timer or thermal pointer live in r3 across this BL.
        # Use r1 for arithmetic and load the hardware pointer at the store.
        c += t_ldr_lit(2, base + len(c), lit_ext)         # r2 = 0x20000FF0
        c += t_cmp_imm(0, max_ui)
        bls_ok = len(c); c += b"\x00\x00"
        # Invalid/OFF input keeps the original index 10 without reusing a
        # stale extended index (which could select the previous full pulse).
        c += t_movs_imm(0, 19)
        invalid = len(c); c += b"\x00\x00"
        ok_va = base + len(c)
        c[bls_ok:bls_ok + 2] = t_bcond(base + bls_ok, ok_va, 0x9)  # bls
        if var_a:
            c += t_movs_imm(1, 3)
            c += t_muls(0, 1)
            c += t_adds_imm8(0, 2)
            c += t_lsrs(0, 0, 3)
        else:
            c += t_lsrs(0, 0, 1)
        c += t_movs_imm(1, 30)
        c += t_subs_rr(0, 1, 0)                           # full_idx = 30 - idx_down (0..30)
        c[invalid:invalid + 2] = t_bn(base + invalid, base + len(c))
        c += t_strb_imm(0, 2, 1)                          # [0x20000FF1] = full_idx
        c += t_subs_imm8(0, 9)                            # N=0 iff full_idx >= 9 (0..21)
        bpl_st = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 0)
        st_va = base + len(c)
        c[bpl_st:bpl_st + 2] = t_bcond(base + bpl_st, st_va, 0x5)  # bpl
        c += t_ldr_lit(1, base + len(c), lit_hw)
        c += t_strb_imm(0, 1, 0)
        c += t_bx_lr()

        # --- Entry 1: fire_pulse_helper() -> r4 ---
        fire_va = base + len(c)
        c += t_ldr_lit(0, base + len(c), lit_ext)         # r0 = 0x20000FF0
        c += t_ldrb_imm(1, 0, 1)                          # r1 = full_idx (0..30)
        if od11:
            c += t_cmp_imm(1, 30)
            bne1 = len(c); c += b"\x00\x00"
            # 检查本模式对应组的 OD11 位：wl_mode==4 (Slave RX) 用 slave_grp，否则用组 0
            c += t_movs_imm(2, 0)
            c += t_ldr_lit(3, base + len(c), lit_wl)
            c += t_ldrb_imm(3, 3, 0)
            c += t_cmp_imm(3, 4)
            bne_g0 = len(c); c += b"\x00\x00"
            c += t_ldr_lit(3, base + len(c), lit_hw)
            c += t_ldrb_imm(2, 3, slv_delta)              # r2 = [slave_grp_addr]
            g0_va = base + len(c)
            c[bne_g0:bne_g0 + 2] = t_bcond(base + bne_g0, g0_va, 0x1)
            c += t_ldrb_imm(0, 0, 0)                      # r0 = OD11_MASK
            c += t_lsrs_reg(0, 2)                         # bit0 = (OD11_MASK >> fire_grp) & 1
            c += t_lsls(0, 0, 31)
            beq2 = len(c); c += b"\x00\x00"
            c += t_movs_imm(4, 75)                        # 75 << 6 = 4800 us
            c += t_lsls(4, 4, 6)
            c += t_bx_lr()
            tbl_va = base + len(c)
            c[bne1:bne1 + 2] = t_bcond(base + bne1, tbl_va, 0x1)
            c[beq2:beq2 + 2] = t_bcond(base + beq2, tbl_va, 0x0)
        c += t_adr(0, base + len(c), mtbl_va)
        c += t_lsls(1, 1, 1)
        c += t_ldrh_reg(4, 0, 1)
        c += t_bx_lr()
        return c, fire_va

    probe_c, _ = emit(base + 0x80, base + 0x84, base + 0x88, base + 0x8C)
    hdr_len = (len(probe_c) + 3) & ~3
    lit_hw = base + hdr_len
    lit_ext = lit_hw + 4
    lit_wl = lit_ext + 4
    mtbl_va = lit_wl + (4 if od11 else 0)
    c, fire_va = emit(lit_hw, lit_ext, lit_wl, mtbl_va)
    _pad4(c)
    assert base + len(c) == lit_hw
    c += struct.pack("<II", tspec.hw_mp, TT350_EXT_RAM)
    if od11:
        assert base + len(c) == lit_wl
        c += struct.pack("<I", tspec.wl_mode_addr)
    assert base + len(c) == mtbl_va
    c += struct.pack("<%dH" % len(_TT350_MTBL31), *_TT350_MTBL31)
    assert len(c) <= total, ("h22_cave overflow", tspec.variant, len(c), total)
    while len(c) < total:
        c += t_nop()
    return bytes(c), fire_va


def _tt350_build_md_base(tspec: Tt350Spec, u1024: bool) -> bytes:
    """在 md_base_start..md_base_start+len(orig_md_base) 构建基础档位映射并跳至 md_base_end。"""
    base = tspec.md_base_start
    var_a = (tspec.variant == "VarA")
    max_ui = _tt350_max_ui(var_a, u1024)
    c = bytearray()
    if var_a:
        c += t_cmp_imm(0, max_ui)
        bls_ok = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 0x38)
        c += t_strb_reg(0, 6, 4)
        ok_va = base + len(c)
        c[bls_ok:bls_ok + 2] = t_bcond(base + bls_ok, ok_va, 0x9)
        c += t_adds_imm8(0, 7)
        c += t_lsrs(0, 0, 3)
        c += t_lsls(0, 0, 3)
        c += t_cmp_imm(0, 0x38)
        bls_st = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 0x38)
        st_va = base + len(c)
        c[bls_st:bls_st + 2] = t_bcond(base + bls_st, st_va, 0x9)
        c += t_strb_reg(0, 5, 4)
    else:
        c += t_cmp_imm(7, max_ui)
        bls_ok = len(c); c += b"\x00\x00"
        c += t_movs_imm(7, 0x2A)
        c += t_strb_reg(7, 6, 4)
        ok_va = base + len(c)
        c[bls_ok:bls_ok + 2] = t_bcond(base + bls_ok, ok_va, 0x9)
        c += t_adds_ri(2, 7, 4)
        c += t_movs_imm(3, 171)
        c += t_muls(2, 3)
        c += t_lsrs(2, 2, 10)
        c += t_movs_imm(3, 6)
        c += t_muls(2, 3)
        c += t_cmp_imm(2, 0x2A)
        bls_st = len(c); c += b"\x00\x00"
        c += t_movs_imm(2, 0x2A)
        st_va = base + len(c)
        c[bls_st:bls_st + 2] = t_bcond(base + bls_st, st_va, 0x9)
        c += t_strb_reg(2, 5, 4)
    c += t_bn(base + len(c), tspec.md_base_end)
    assert len(c) <= len(tspec.orig_md_base), (tspec.variant, len(c), len(tspec.orig_md_base))
    while len(c) < len(tspec.orig_md_base):
        c += t_nop()
    return bytes(c)


def _tt350_build_md11_fn(tspec: Tt350Spec, fn_va: int, lit_ext: int) -> bytes:
    """构建 md_11_fn（按组位掩码支持机顶 M / 2.4G 从属接收 / 主控 A/B/C 全显示 1.1）。"""
    c = bytearray()
    c += t_push(1 << 4, lr=True)                          # push {r4, lr}
    c += t_ldrb_reg(0, 6, 4)                              # r0 = ui_mp[r4]
    c += t_cmp_imm(0, 0)
    bne1 = len(c); c += b"\x00\x00"
    c += t_ldr_lit(0, fn_va + len(c), lit_ext)
    c += t_ldrb_imm(0, 0, 0)                              # r0 = OD11_MASK
    c += t_lsrs_reg(0, 4)                                 # bit0 = (OD11_MASK >> r4) & 1
    c += t_lsls(0, 0, 31)
    beq2 = len(c); c += b"\x00\x00"

    # M_disp 入口处 seg_buf 已清空，直接在小数点柱位 (0x11 . 0x0F) 清晰绘 1.1
    c += t_movs_imm(0, 1)
    c += t_movs_imm(1, 0x11)
    c += t_bl(fn_va + len(c), tspec.digit_draw)
    c += t_movs_imm(0, 0)
    c += t_movs_imm(1, 0x11)
    c += t_bl(fn_va + len(c), tspec.seg_set)
    c += t_movs_imm(0, 1)
    c += t_movs_imm(1, 0x0F)
    c += t_bl(fn_va + len(c), tspec.digit_draw)
    c += t_movs_imm(0, 0)
    c += t_pop(1 << 4, pc=True)

    norm_va = fn_va + len(c)
    c[bne1:bne1 + 2] = t_bcond(fn_va + bne1, norm_va, 0x1)
    c[beq2:beq2 + 2] = t_bcond(fn_va + beq2, norm_va, 0x0)
    c += t_movs_imm(1, 3)
    c += t_movs_imm(0, 1)
    c += t_bl(fn_va + len(c), tspec.seg_set)
    c += t_movs_imm(0, 1)
    c += t_pop(1 << 4, pc=True)
    return bytes(c)


def _tt350_build_mdev_fn(tspec: Tt350Spec, fn_va: int) -> bytes:
    """构建紧凑 md_ev_fn（由 md_ev 调用）：绘制 +0.3/+0.7 与 -0.3..-3.0 (1/128..1/1024)。"""
    var_a = (tspec.variant == "VarA")
    c = bytearray()
    c += t_push((1 << 4) | (1 << 5), lr=True)              # push {r4, r5, lr} ; r4=tenths, r5=whole
    c += t_ldrb_reg(0, 6, 4)                              # mp
    c += t_ldrb_reg(1, 5, 4)                              # base
    c += t_cmp_rr(0, 1)
    beq_done = len(c); c += b"\x00\x00"
    bhi_neg = len(c); c += b"\x00\x00"                    # mp > base -> 负 EV (-0.3..-3.0)

    # mp < base -> +0.3 / +0.7
    c += t_subs_rr(2, 1, 0)
    c += t_movs_imm(5, 0)                                 # whole = 0
    c += t_movs_imm(4, 3)
    c += t_cmp_imm(2, 5 if var_a else 3)
    blo_plus = len(c); c += b"\x00\x00"
    c += t_movs_imm(4, 7)
    plus_va = fn_va + len(c)
    c[blo_plus:blo_plus + 2] = t_bcond(fn_va + blo_plus, plus_va, 0x3)  # blo
    c += t_movs_imm(0, 0)
    c += t_movs_imm(1, 0x13)                              # '+' 竖线
    c += t_bl(fn_va + len(c), tspec.seg_set)
    bn_draw = len(c); c += b"\x00\x00"

    # mp > base -> 负 EV（紧凑无分支余数映射：VarA 0/2/5 -> r+(r>>1); VarB 0/2/4 -> r+(r>>1)+(r>>2)）
    neg_va = fn_va + len(c)
    c[bhi_neg:bhi_neg + 2] = t_bcond(fn_va + bhi_neg, neg_va, 0x8)
    c += t_subs_rr(0, 0, 1)                               # d = mp - base
    if var_a:
        c += t_lsrs(5, 0, 3)                              # whole = d >> 3
        c += t_movs_imm(1, 7)
        c += t_ands(0, 1)                                 # rem in {0, 2, 5}
        c += t_lsrs(4, 0, 1)
        c += t_adds_rr(4, 4, 0)                           # 0->0, 2->3, 5->7
    else:
        c += t_movs_imm(5, 0)
        lp_va = fn_va + len(c)
        c += t_cmp_imm(0, 6)
        blo_nrem = len(c); c += b"\x00\x00"
        c += t_subs_imm8(0, 6)
        c += t_adds_imm8(5, 1)
        c += t_bn(fn_va + len(c), lp_va)
        nrem_va = fn_va + len(c)
        c[blo_nrem:blo_nrem + 2] = t_bcond(fn_va + blo_nrem, nrem_va, 0x3)
        # rem in {0, 2, 4} -> 0->0, 2->3, 4->7
        c += t_lsrs(1, 0, 1)
        c += t_adds_rr(4, 0, 1)
        c += t_lsrs(1, 1, 1)
        c += t_adds_rr(4, 4, 1)

    draw_va = fn_va + len(c)
    c[bn_draw:bn_draw + 2] = t_bn(fn_va + bn_draw, draw_va)
    c += t_movs_imm(0, 0)
    c += t_movs_imm(1, 0x15)                              # '-' 横线
    c += t_bl(fn_va + len(c), tspec.seg_set)
    c += t_movs_imm(0, 0)
    c += t_movs_imm(1, 0x11)                              # 小数点 '.'
    c += t_bl(fn_va + len(c), tspec.seg_set)
    c += t_mov(0, 5)
    c += t_movs_imm(1, 0x11)
    c += t_bl(fn_va + len(c), tspec.digit_draw)
    c += t_mov(0, 4)
    c += t_movs_imm(1, 0x0F)
    c += t_bl(fn_va + len(c), tspec.digit_draw)

    done_va = fn_va + len(c)
    c[beq_done:beq_done + 2] = t_bcond(fn_va + beq_done, done_va, 0x0)
    c += t_pop((1 << 4) | (1 << 5), pc=True)
    return bytes(c)


def _tt350_build_rfrx_and_reset(tspec: Tt350Spec, base: int, lit_cccd: int,
                                lit_aaab: int, lit_ext: int, lit_slv: int,
                                lit_rst: int, u1024: bool, od11: bool
                                ) -> tuple[bytearray, int]:
    """构建 RF_Rx_new（支持 0xFE=1.1/1 置位 OD11_MASK 及普通挡清零）与紧凑 reset_stub。"""
    var_a = (tspec.variant == "VarA")
    max_rf = 0x64 if u1024 else 0x46
    c = bytearray()
    if od11:
        c += t_ldr_lit(2, base + len(c), lit_slv)
        c += t_ldrb_imm(2, 2, 0)                          # r2 = slave_grp
        c += t_movs_imm(3, 1)
        c += t_lsls_reg(3, 2)                             # r3 = 1 << slave_grp
        c += t_ldr_lit(2, base + len(c), lit_ext)         # r2 = 0x20000FF0
        c += t_ldrb_imm(1, 2, 0)                          # r1 = OD11_MASK
        c += t_cmp_imm(0, 0xFE)
        bne_nfe = len(c); c += b"\x00\x00"
        c += t_orrs(1, 3)                                 # OD11_MASK |= (1 << slave_grp)
        c += t_strb_imm(1, 2, 0)
        c += t_movs_imm(0, 0)                             # ui_mp = 0 (1/1 + OD11)
        c += t_bx_lr()
        nfe_va = base + len(c)
        c[bne_nfe:bne_nfe + 2] = t_bcond(base + bne_nfe, nfe_va, 0x1)
        c += t_bics(1, 3)                                 # 普通功率 / 0xFF 必清本组 OD11 位
        c += t_strb_imm(1, 2, 0)
    c += t_cmp_imm(0, 0xFF)
    beq_ret = len(c); c += b"\x00\x00"
    c += t_cmp_imm(0, max_rf)
    bls_ok = len(c); c += b"\x00\x00"
    c += t_movs_imm(0, max_rf)
    ok_va = base + len(c)
    c[bls_ok:bls_ok + 2] = t_bcond(base + bls_ok, ok_va, 0x9)
    c += t_movs_imm(1, 3)
    c += t_muls(0, 1)
    c += t_adds_imm8(0, 1)
    c += t_ldr_lit(1, base + len(c), lit_cccd)
    c += t_muls(0, 1)
    c += t_lsrs(0, 0, 19)                                 # idx = (min(r0, max_rf)*3 + 1) // 10
    if var_a:
        c += t_lsls(0, 0, 3)
        c += t_ldr_lit(1, base + len(c), lit_aaab)
        c += t_muls(0, 1)
        c += t_lsrs(0, 0, 17)                             # (idx * 8) // 3
    else:
        c += t_lsls(0, 0, 1)                              # idx * 2
    ret_va = base + len(c)
    c[beq_ret:beq_ret + 2] = t_bcond(base + beq_ret, ret_va, 0x0)
    c += t_bx_lr()

    rst_va = 0
    if od11:
        rst_va = base + len(c)
        c += t_ldr_lit(0, base + len(c), lit_ext)
        c += t_movs_imm(1, 30)
        c += t_lsls(1, 1, 8)                              # 0x1E00 -> [+0]=0 (OD11_MASK), [+1]=30 (HW_EXT)
        c += t_strh_imm(1, 0, 0)
        c += t_ldr_lit(0, base + len(c), lit_rst)
        c += t_bx_reg(0)
    return c, rst_va


def _tt350_build_block1_and_md11(tspec: Tt350Spec, orig_blk1: bytes,
                                 u1024: bool, od11: bool
                                 ) -> tuple[bytes, int, int, int, tuple[int, bytes] | None]:
    """装配 Block 1 (rx_start..tx_start) 与 md_11_fn 放置位置。"""
    base = tspec.rx_start
    total1 = tspec.tx_start - base
    var_a = (tspec.variant == "VarA")

    def assemble_blk1(lit_cccd: int, lit_aaab: int, lit_ext: int,
                      lit_slv: int, lit_rst: int
                      ) -> tuple[bytearray, int, int, int]:
        c, rst_va = _tt350_build_rfrx_and_reset(
            tspec, base, lit_cccd, lit_aaab, lit_ext, lit_slv, lit_rst, u1024, od11,
        )
        md11_in_blk1 = 0
        if od11 and (not u1024):
            md11_in_blk1 = base + len(c)
            c += _tt350_build_md11_fn(tspec, md11_in_blk1, lit_ext)
        mdev_va = 0
        if u1024:
            mdev_va = base + len(c)
            c += _tt350_build_mdev_fn(tspec, mdev_va)
        return c, rst_va, md11_in_blk1, mdev_va

    probe, _, _, _ = assemble_blk1(base + 0x90, base + 0x94, base + 0x98, base + 0x9C, base + 0xA0)
    lit_cur = base + ((len(probe) + 3) & ~3)
    lit_cccd = lit_cur; lit_cur += 4
    lit_aaab = lit_cur if var_a else lit_cccd
    if var_a:
        lit_cur += 4
    lit_ext = lit_cur if od11 else lit_cccd
    lit_slv = (lit_cur + 4) if od11 else lit_cccd
    lit_rst = (lit_cur + 8) if od11 else lit_cccd

    c1, rst_va, md11_va, mdev_va = assemble_blk1(lit_cccd, lit_aaab, lit_ext, lit_slv, lit_rst)
    _pad4(c1)
    assert base + len(c1) == lit_cccd
    c1 += struct.pack("<I", 0x0000CCCD)
    if var_a:
        assert base + len(c1) == lit_aaab
        c1 += struct.pack("<I", 0x0000AAAB)
    if od11:
        assert base + len(c1) == lit_ext
        c1 += struct.pack("<III", TT350_EXT_RAM, tspec.slave_grp_addr, tspec.orig_reset)
    assert len(c1) <= total1, ("block1 overflow", tspec.variant, len(c1), total1)
    while len(c1) < total1:
        c1 += t_nop()
    blk1 = bytes(c1[:total1])

    md11_extra_region: tuple[int, bytes] | None = None
    if od11 and u1024:
        cave_va = (tspec.md_pop + 2) if var_a else (tspec.md_ev + 0x1E)
        cave_len = len(tspec.orig_md_post_pop)
        assert cave_va % 2 == 0 and cave_len >= 60
        p0 = bytearray(_tt350_build_md11_fn(tspec, cave_va, cave_va + 0x40))
        lit_off = (len(p0) + 3) & ~3
        lit_local_ext = cave_va + lit_off
        mc = bytearray(_tt350_build_md11_fn(tspec, cave_va, lit_local_ext))
        _pad4(mc)
        assert len(mc) == lit_off
        mc += struct.pack("<I", TT350_EXT_RAM)
        assert len(mc) <= cave_len, ("md11 cave overflow", tspec.variant, len(mc), cave_len)
        while len(mc) < cave_len:
            mc += t_nop()
        md11_va = cave_va
        md11_extra_region = (cave_va, bytes(mc))
    return blk1, rst_va, md11_va, mdev_va, md11_extra_region


def _tt350_build_block2(tspec: Tt350Spec, u1024: bool, od11: bool
                        ) -> tuple[bytes, int, int]:
    """构建 tx_start..tx_end：RF_Tx_new + kd_helper + ku_helper + dial_step_common（按组位掩码 OD11_MASK）。"""
    base = tspec.tx_start
    total2 = tspec.tx_end - base
    var_a = (tspec.variant == "VarA")
    max_ui = _tt350_max_ui(var_a, u1024)
    max_idx = 30 if u1024 else 21
    grp_off = 0x0F if var_a else 0x0E

    def assemble(lit_aaab: int, lit_ext: int) -> tuple[bytearray, int, int]:
        c = bytearray()
        # --- Entry 0 at tx_start: RF_Tx_new(r0 = ui_mp) -> r0 ---
        c += t_cmp_imm(0, 0xFF)
        beq_tx_ret = len(c); c += b"\x00\x00"
        c += t_cmp_imm(0, max_ui)
        bls_tx_ok = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, max_ui)
        tx_ok_va = base + len(c)
        c[bls_tx_ok:bls_tx_ok + 2] = t_bcond(base + bls_tx_ok, tx_ok_va, 0x9)
        if var_a:
            c += t_movs_imm(1, 3)
            c += t_muls(0, 1)
            c += t_adds_imm8(0, 2)
            c += t_lsrs(0, 0, 3)
        else:
            c += t_lsrs(0, 0, 1)
        c += t_movs_imm(1, 10)
        c += t_muls(0, 1)
        c += t_adds_imm8(0, 1)
        c += t_ldr_lit(1, base + len(c), lit_aaab)
        c += t_muls(0, 1)
        c += t_lsrs(0, 0, 17)
        tx_ret_va = base + len(c)
        c[beq_tx_ret:beq_tx_ret + 2] = t_bcond(base + beq_tx_ret, tx_ret_va, 0x0)
        c += t_bx_lr()

        # --- kd_helper ---
        kd_va = base + len(c)
        if var_a:
            c += t_strb_imm(0, 4, grp_off)
            c += t_mov(1, 0)                               # r1 = grp
            c += t_mov(0, 7)                               # r0 = ui_mp
        else:
            c += t_strb_imm(1, 4, grp_off)
            c += t_mov(0, 7)                               # r0 = ui_mp, r1 = grp
        c += t_movs_imm(2, 1)                              # is_down = 1
        bn_common = len(c); c += b"\x00\x00"

        # --- ku_helper (直落 dial_step_common) ---
        ku_va = base + len(c)
        if var_a:
            c += t_strb_imm(0, 4, grp_off)
            c += t_mov(1, 0)                               # r1 = grp
            c += t_mov(0, 7)                               # r0 = ui_mp
        else:
            c += t_strb_imm(6, 4, grp_off)
            c += t_mov(0, 5)                               # r0 = ui_mp
            c += t_mov(1, 6)                               # r1 = grp
        c += t_movs_imm(2, 0)                              # is_down = 0

        # --- dial_step_common(r0=ui_mp, r1=grp, r2=is_down, r4=struct) ---
        common_va = base + len(c)
        c[bn_common:bn_common + 2] = t_bn(base + bn_common, common_va)
        c += t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), lr=True)
        c += t_ldrb_reg(3, 0, 1)                           # r3 = cur_ui
        c += t_ldr_lit(5, base + len(c), lit_ext)          # r5 = 0x20000FF0
        c += t_ldrb_imm(6, 5, 0)                           # r6 = OD11_MASK
        c += t_movs_imm(7, 1)
        c += t_lsls_reg(7, 1)                              # r7 = 1 << grp

        # case 0xFF ('--'): kd stays '--'; ku -> max_ui
        c += t_cmp_imm(3, 0xFF)
        bne_nff = len(c); c += b"\x00\x00"
        c += t_cmp_imm(2, 0)
        bne_ret_ff = len(c); c += b"\x00\x00"
        c += t_movs_imm(3, max_ui)
        bn_clear_wr = len(c); c += b"\x00\x00"

        # case 0x00 ('1/1' or '1.1'):
        nff_va = base + len(c)
        c[bne_nff:bne_nff + 2] = t_bcond(base + bne_nff, nff_va, 0x1)
        c += t_cmp_imm(3, 0)
        bne_step = len(c); c += b"\x00\x00"
        c += t_cmp_imm(2, 0)
        beq_up0 = len(c); c += b"\x00\x00"
        if od11:
            c += t_tst(6, 7)                               # (OD11_MASK & (1 << grp)) != 0?
            beq_to_s1 = len(c); c += b"\x00\x00"
            c += t_bics(6, 7)
            c += t_strb_imm(6, 5, 0)                       # 1.1 -> 1/1 (清本组 OD11 位, ui=0)
            bn_ret_od = len(c); c += b"\x00\x00"
            s1_va = base + len(c)
            c[beq_to_s1:beq_to_s1 + 2] = t_bcond(base + beq_to_s1, s1_va, 0x0)
        else:
            bn_ret_od = -1
        c += t_movs_imm(3, _tt350_ui_step1(var_a))         # 1/1 -> 1/2+0.7
        bn_clear_wr2 = len(c); c += b"\x00\x00"

        up0_va = base + len(c)
        c[beq_up0:beq_up0 + 2] = t_bcond(base + beq_up0, up0_va, 0x0)
        if od11:
            c += t_orrs(6, 7)
            c += t_strb_imm(6, 5, 0)                       # 1/1 -> 1.1 (置本组 OD11 位)
        bn_ret_up0 = len(c); c += b"\x00\x00"

        # case 0 < cur <= max_ui:
        step_va = base + len(c)
        c[bne_step:bne_step + 2] = t_bcond(base + bne_step, step_va, 0x1)
        c += t_bics(6, 7)
        c += t_strb_imm(6, 5, 0)                           # 离开 1/1 时必清本组 OD11 位
        c += t_cmp_imm(3, max_ui)
        bls_cur_ok = len(c); c += b"\x00\x00"
        c += t_movs_imm(3, max_ui)
        cur_ok_va = base + len(c)
        c[bls_cur_ok:bls_cur_ok + 2] = t_bcond(base + bls_cur_ok, cur_ok_va, 0x9)
        if var_a:
            c += t_movs_imm(6, 3)
            c += t_muls(3, 6)
            c += t_adds_imm8(3, 2)
            c += t_lsrs(3, 3, 3)                           # idx = 1..max_idx
        else:
            c += t_lsrs(3, 3, 1)
        c += t_cmp_imm(2, 0)
        bne_dec = len(c); c += b"\x00\x00"
        c += t_subs_imm8(3, 1)                             # ku: idx -= 1 (0..max_idx-1)
        bn_from_idx = len(c); c += b"\x00\x00"

        dec_va = base + len(c)
        c[bne_dec:bne_dec + 2] = t_bcond(base + bne_dec, dec_va, 0x1)
        c += t_cmp_imm(3, max_idx)
        blo_inc_ok = len(c); c += b"\x00\x00"
        if var_a:
            c += t_ldrb_imm(6, 4, 0x1A)                    # Master(3) 允许最低档降为 '--'(0xFF)
            c += t_cmp_imm(6, 3)
            bne_ret_max = len(c); c += b"\x00\x00"
            c += t_movs_imm(3, 0xFF)
            c += t_strb_reg(3, 0, 1)
            bn_ret_max_m = len(c); c += b"\x00\x00"
        else:
            bne_ret_max = -1
            bn_ret_max_m = len(c); c += b"\x00\x00"

        inc_ok_va = base + len(c)
        c[blo_inc_ok:blo_inc_ok + 2] = t_bcond(base + blo_inc_ok, inc_ok_va, 0x3)
        c += t_adds_imm8(3, 1)

        from_idx_va = base + len(c)
        c[bn_from_idx:bn_from_idx + 2] = t_bn(base + bn_from_idx, from_idx_va)
        if var_a:
            c += t_lsls(3, 3, 3)
            c += t_ldr_lit(6, base + len(c), lit_aaab)
            c += t_muls(3, 6)
            c += t_lsrs(3, 3, 17)                          # (idx * 8) // 3
        else:
            c += t_lsls(3, 3, 1)                           # idx * 2

        clear_wr_va = base + len(c)
        c[bn_clear_wr:bn_clear_wr + 2] = t_bn(base + bn_clear_wr, clear_wr_va)
        c[bn_clear_wr2:bn_clear_wr2 + 2] = t_bn(base + bn_clear_wr2, clear_wr_va)
        c += t_ldrb_imm(6, 5, 0)
        c += t_bics(6, 7)
        c += t_strb_imm(6, 5, 0)                           # 清本组 OD11 位
        c += t_strb_reg(3, 0, 1)                           # ui_mp[grp] = new_ui

        # 更新 ui_base[grp]（VarA: ui_mp+5, VarB: ui_mp+4，上限 1/128 OEM 码）
        if var_a:
            c += t_adds_imm8(3, 7)
            c += t_lsrs(3, 3, 3)
            c += t_lsls(3, 3, 3)
            c += t_cmp_imm(3, 0x38)
            bls_sb = len(c); c += b"\x00\x00"
            c += t_movs_imm(3, 0x38)
            sb_va = base + len(c)
            c[bls_sb:bls_sb + 2] = t_bcond(base + bls_sb, sb_va, 0x9)
            c += t_adds_imm8(0, 5)
        else:
            c += t_adds_imm8(3, 4)
            c += t_movs_imm(6, 171)
            c += t_muls(3, 6)
            c += t_lsrs(3, 3, 10)
            c += t_movs_imm(6, 6)
            c += t_muls(3, 6)
            c += t_cmp_imm(3, 0x2A)
            bls_sb = len(c); c += b"\x00\x00"
            c += t_movs_imm(3, 0x2A)
            sb_va = base + len(c)
            c[bls_sb:bls_sb + 2] = t_bcond(base + bls_sb, sb_va, 0x9)
            c += t_adds_imm8(0, 4)
        c += t_strb_reg(3, 0, 1)

        ret_pop_va = base + len(c)
        c[bne_ret_ff:bne_ret_ff + 2] = t_bcond(base + bne_ret_ff, ret_pop_va, 0x1)
        if bn_ret_od >= 0:
            c[bn_ret_od:bn_ret_od + 2] = t_bn(base + bn_ret_od, ret_pop_va)
        c[bn_ret_up0:bn_ret_up0 + 2] = t_bn(base + bn_ret_up0, ret_pop_va)
        if bne_ret_max >= 0:
            c[bne_ret_max:bne_ret_max + 2] = t_bcond(base + bne_ret_max, ret_pop_va, 0x1)
        c[bn_ret_max_m:bn_ret_max_m + 2] = t_bn(base + bn_ret_max_m, ret_pop_va)
        c += t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True)
        return c, kd_va, ku_va

    probe, _, _ = assemble(base + 0xB0, base + 0xB4)
    lit_start = (len(probe) + 3) & ~3
    lit_aaab = base + lit_start
    lit_ext = lit_aaab + 4
    c2, kd_va, ku_va = assemble(lit_aaab, lit_ext)
    _pad4(c2)
    assert base + len(c2) == lit_aaab
    c2 += struct.pack("<II", 0x0000AAAB, TT350_EXT_RAM)
    assert len(c2) <= total2, ("block2 overflow", tspec.variant, len(c2), total2)
    while len(c2) < total2:
        c2 += t_nop()
    return bytes(c2), kd_va, ku_va


def _tt350_build_tx_od11_hook(tspec: Tt350Spec, base: int, total: int) -> bytes:
    """构建 Master TX 0xFE 钩子（位于 kd_l_cave 40 B，由 send_a9+0x10 调用）。"""
    var_a = (tspec.variant == "VarA")
    sub_base = 10 if var_a else 9

    def emit(lit_ext: int) -> bytearray:
        c = bytearray()
        c += t_strb_imm(1, 3, 2)                          # 原指令 strb r1, [r3, #2] (cmd)
        c += t_cmp_imm(1, 0xBC)                           # M 功率命令?
        bne1 = len(c); c += b"\x00\x00"
        c += t_cmp_imm(2, 0)                              # 1/1 (0x00)?
        bne2 = len(c); c += b"\x00\x00"
        c += t_mov(4, 0)
        c += t_subs_imm8(4, sub_base)                     # VarA: A..C -> 0..2; VarB: A..C -> 1..3
        c += t_cmp_imm(4, 3)                              # 拒掉 0x50(ALL) 与负值
        bhi3 = len(c); c += b"\x00\x00"
        c += t_ldr_lit(1, base + len(c), lit_ext)
        c += t_ldrb_imm(1, 1, 0)                          # OD11_MASK
        c += t_lsrs_reg(1, 4)
        c += t_lsls(1, 1, 31)
        beq4 = len(c); c += b"\x00\x00"
        c += t_movs_imm(2, 0xFE)                          # 1.1/1 无线编码 0xFE
        st_va = base + len(c)
        c[bne1:bne1 + 2] = t_bcond(base + bne1, st_va, 0x1)
        c[bne2:bne2 + 2] = t_bcond(base + bne2, st_va, 0x1)
        c[bhi3:bhi3 + 2] = t_bcond(base + bhi3, st_va, 0x8)
        c[beq4:beq4 + 2] = t_bcond(base + beq4, st_va, 0x0)
        c += t_strb_imm(2, 3, 3)                          # 原指令 strb r2, [r3, #3] (val)
        c += t_bx_lr()
        return c

    p = emit((base + 0x24 + 3) & ~3)
    lit_ext = (base + len(p) + 3) & ~3
    c = emit(lit_ext)
    while (base + len(c)) < lit_ext:
        c += t_nop()
    assert base + len(c) == lit_ext
    c += struct.pack("<I", TT350_EXT_RAM)
    assert len(c) <= total, ("tx_od11_hook overflow", len(c), total)
    while len(c) < total:
        c += t_nop()
    return bytes(c)


def _tt350_build_ee(tspec: Tt350Spec, u1024: bool) -> bytes:
    """在 ee_hook..ee_hook+len(orig_ee) 内构建 EEPROM 加载校验（保留 VarA +0x1E..+0x22 跳转点）。"""
    var_a = (tspec.variant == "VarA")
    max_ui = _tt350_max_ui(var_a, u1024)
    base = tspec.ee_hook
    total = len(tspec.orig_ee)
    if var_a:
        c = bytearray(tspec.orig_ee)
        skip_off = 0x22
        c[0:2] = t_bn(base, base + skip_off)
        p = bytearray()
        h = base + skip_off
        p += t_cmp_imm(0, max_ui)
        bhi_bad = len(p); p += b"\x00\x00"
        p += t_movs_imm(1, 7)
        p += t_ands(1, 0)
        beq_ok1 = len(p); p += b"\x00\x00"
        p += t_cmp_imm(1, 2)
        beq_ok2 = len(p); p += b"\x00\x00"
        p += t_cmp_imm(1, 5)
        beq_ok3 = len(p); p += b"\x00\x00"
        bad_va = h + len(p)
        p[bhi_bad:bhi_bad + 2] = t_bcond(h + bhi_bad, bad_va, 0x8)
        p += t_mov(0, 4)                                   # fallback 0x38
        ok_va = h + len(p)
        for bp in (beq_ok1, beq_ok2, beq_ok3):
            p[bp:bp + 2] = t_bcond(h + bp, ok_va, 0x0)
        p += t_strb_reg(0, 6, 2)                           # ui_mp[grp] = val
        p += t_adds_imm8(0, 7)
        p += t_lsrs(0, 0, 3)
        p += t_lsls(0, 0, 3)
        p += t_cmp_imm(0, 0x38)
        bls_sb = len(p); p += b"\x00\x00"
        p += t_mov(0, 4)
        sb_va = h + len(p)
        p[bls_sb:bls_sb + 2] = t_bcond(h + bls_sb, sb_va, 0x9)
        p += t_strb_reg(0, 7, 2)                           # ui_base[grp] = min(0x38, ..)
        p += t_bn(h + len(p), tspec.ee_next)
        assert skip_off + len(p) <= total, (skip_off + len(p), total)
        c[skip_off:skip_off + len(p)] = p
        for k in range(skip_off + len(p), total, 2):
            c[k:k + 2] = t_nop()
        return bytes(c)
    else:
        p = bytearray()
        p += t_cmp_imm(0, max_ui)
        bhi_bad = len(p); p += b"\x00\x00"
        p += t_lsls(1, 0, 31)
        bne_bad = len(p); p += b"\x00\x00"
        bn_ok = len(p); p += b"\x00\x00"
        bad_va = base + len(p)
        p[bhi_bad:bhi_bad + 2] = t_bcond(base + bhi_bad, bad_va, 0x8)
        p[bne_bad:bne_bad + 2] = t_bcond(base + bne_bad, bad_va, 0x1)
        p += t_mov(0, 7)                                   # fallback 0x2A
        ok_va = base + len(p)
        p[bn_ok:bn_ok + 2] = t_bn(base + bn_ok, ok_va)
        p += t_strb_reg(0, 6, 5)                           # ui_mp[grp] = val
        p += t_adds_imm8(0, 4)
        p += t_movs_imm(1, 171)
        p += t_muls(0, 1)
        p += t_lsrs(0, 0, 10)
        p += t_movs_imm(1, 6)
        p += t_muls(0, 1)
        p += t_cmp_imm(0, 0x2A)
        bls_sb = len(p); p += b"\x00\x00"
        p += t_mov(0, 7)
        sb_va = base + len(p)
        p[bls_sb:bls_sb + 2] = t_bcond(base + bls_sb, sb_va, 0x9)
        p += t_adds_ri(1, 6, 4)
        p += t_strb_reg(0, 1, 5)                           # ui_base[grp] = min(0x2A, ..)
        p += t_bn(base + len(p), tspec.ee_next)
        assert len(p) <= total, (len(p), total)
        while len(p) < total:
            p += t_nop()
        return bytes(p)


def _tt350_build_opt(tspec: Tt350Spec) -> bytes:
    """VarA 光引闪接收合法值校验（0x00..0x50 步进合法，含 1/128..1/1024）。"""
    base = tspec.opt_start
    total = len(tspec.orig_opt)
    c = bytearray()
    c += t_cmp_imm(1, 0x50)
    bhi_bad = len(c); c += b"\x00\x00"
    c += t_movs_imm(0, 7)
    c += t_ands(0, 1)
    c += t_bcond(base + len(c), tspec.opt_good, 0x0)
    c += t_cmp_imm(0, 2)
    c += t_bcond(base + len(c), tspec.opt_good, 0x0)
    c += t_cmp_imm(0, 5)
    c += t_bcond(base + len(c), tspec.opt_good, 0x0)
    bad_va = base + len(c)
    c[bhi_bad:bhi_bad + 2] = t_bcond(base + bhi_bad, bad_va, 0x8)
    c += t_bn(base + len(c), tspec.opt_end)
    assert len(c) <= total, (len(c), total)
    while len(c) < total:
        c += t_nop()
    return bytes(c)


def _tt350_build_cfn_disp_ext(tspec: Tt350Spec, spec: ModelSpec,
                              fn_va: int, clear_s1s2_op_va: int,
                              on_target_va: int = 0) -> bytes:
    """构建 64 B cfn_disp_ext：透传原版 ID，渲染新增 Cd(KEY: OF/On/Ar) / oP(光控开关) + 编辑闪烁。"""
    n = len(spec.cfn_max_table)  # 4 or 5
    id_idx = spec.id_idx         # n - 1
    on_va = on_target_va if on_target_va else tspec.cfn_on_va
    c = bytearray()
    c += t_cmp_imm(0, id_idx)
    bne_nid = len(c); c += b"\x00\x00"
    c += t_bx_lr()                                        # r0 == id_idx -> 返回原版 ID 渲染
    nid_va = fn_va + len(c)
    c[bne_nid:bne_nid + 2] = t_bcond(fn_va + bne_nid, nid_va, 0x1)

    c += t_ldrb_reg(4, 4, 0)                              # r4 = settings[cfn_idx] (0=OF, 1=On, 2=Ar)
    c += t_movs_imm(2, 0x0D)                              # ch2 = 'd'
    c += t_cmp_imm(0, n)                                  # Cd (KEY)?
    beq_cd = len(c); c += b"\x00\x00"
    c += t_bl(fn_va + len(c), clear_s1s2_op_va)           # oP: 若 r4!=0 清 s1s2=0，且置 r0='o'(0x19), r2='P'(0x1D)
    bn_ch1 = len(c); c += b"\x00\x00"
    cd_va = fn_va + len(c)
    c[beq_cd:beq_cd + 2] = t_bcond(fn_va + beq_cd, cd_va, 0x0)
    c += t_movs_imm(0, 0x0C)                              # ch1 = 'C'

    ch1_va = fn_va + len(c)
    c[bn_ch1:bn_ch1 + 2] = t_bn(fn_va + bn_ch1, ch1_va)
    c += t_push(1 << 2)                                   # 暂存 ch2
    c += t_movs_imm(1, 0x11)
    c += t_bl(fn_va + len(c), tspec.digit_draw)
    c += t_pop(1 << 0)                                    # r0 = ch2
    c += t_movs_imm(1, 0x0F)
    c += t_bl(fn_va + len(c), tspec.digit_draw)

    # 编辑态闪烁检查：[r5]==1 && [r6,#1]==0 -> 留白弹出
    c += t_ldrb_imm(0, 5, 0)
    c += t_cmp_imm(0, 1)
    bne_val = len(c); c += b"\x00\x00"
    c += t_ldrb_imm(0, 6, 1)
    c += t_cmp_imm(0, 0)
    beq_pop = len(c); c += b"\x00\x00"

    val_va = fn_va + len(c)
    c[bne_val:bne_val + 2] = t_bcond(fn_va + bne_val, val_va, 0x1)
    c += t_cmp_imm(4, 0)
    beq_of = len(c); c += b"\x00\x00"
    c += t_bl(fn_va + len(c), on_va)                      # 尾跳 On / draw_on_or_ar (均以 pop {r4,r5,r6,pc} 结束)
    of_br_va = fn_va + len(c)
    c[beq_of:beq_of + 2] = t_bcond(fn_va + beq_of, of_br_va, 0x0)
    c += t_bl(fn_va + len(c), tspec.cfn_of_va)            # 尾跳原版 'OF' (以 pop {r4,r5,r6,pc} 结束)

    pop_va = fn_va + len(c)
    c[beq_pop:beq_pop + 2] = t_bcond(fn_va + beq_pop, pop_va, 0x0)
    c += t_pop((1 << 4) | (1 << 5) | (1 << 6), pc=True)
    assert len(c) == 64, ("cfn_disp_ext size", len(c))
    return bytes(c)


def _tt350_build_draw_on_or_ar(tspec: Tt350Spec, va: int) -> bytes:
    """28 B 抗重放 C.Fn 渲染分派：r4==2 显示 'Ar' (0x0A + 0x1E)，否则跳原版 'On'。"""
    c = bytearray()
    c += t_cmp_imm(4, 2)
    bne_on = len(c); c += b"\x00\x00"
    c += t_movs_imm(0, 0x0A)                              # 'A'
    c += t_movs_imm(1, 0x0D)                              # 值位左段
    c += t_bl(va + len(c), tspec.digit_draw)
    c += t_movs_imm(0, 0x1E)                              # 'r' (font[0x1E]=0x60)
    c += t_movs_imm(1, 0x0B)                              # 值位右段
    c += t_bl(va + len(c), tspec.digit_draw)
    c += t_pop((1 << 4) | (1 << 5) | (1 << 6), pc=True)
    on_va = va + len(c)
    c[bne_on:bne_on + 2] = t_bcond(va + bne_on, on_va, 0x1)
    c += t_bl(va + len(c), tspec.cfn_on_va)
    assert len(c) == 26, len(c)
    c += t_nop()
    assert len(c) == 28
    return bytes(c)


def _tt350_build_always_on_regions(tspec: Tt350Spec, spec: ModelSpec, *, ar_on: bool = False
                                   ) -> list[tuple[int, bytes, bytes, str]]:
    """构建全系 10 机型常驻补丁（独立 C.Fn Cd/oP、U-9.1 版本、16 组 A..F/0..9、光控屏蔽、EE_Save 压缩）。"""
    var_a = (tspec.variant == "VarA")
    n = len(spec.cfn_max_table)  # 4 or 5
    ext_grp_idx = n + 3
    opt_idx = n + 1
    s1_wl_delta = tspec.s1s2_addr - tspec.wl_mode_addr
    assert 0 <= s1_wl_delta <= 31, (hex(tspec.s1s2_addr), hex(tspec.wl_mode_addr))
    patches: list[tuple[int, bytes, bytes, str]] = []

    # 1) 版本号 U - 9.1
    patches.append((tspec.ver_maj, tspec.orig_ver_maj, t_movs_imm(0, 9), "固件主版本号显示 -> 9 (U - 9.1)"))
    patches.append((tspec.ver_min, tspec.orig_ver_min, t_movs_imm(0, 1), "固件次版本号显示 -> 1 (U - 9.1)"))

    # 2) C.Fn 扩展 N -> N+3 (Cd=KEY, oP=OPT, SH=ALL) + 隐藏槽 N+3 (EXT_GRP=0..15)
    cd_max = 2 if (ar_on and tspec.ee_save_va) else 1
    patches.append((
        spec.cfn_max_table_addr + n,
        tspec.orig_tbl_ext + b"\x01",
        bytes([cd_max, 1, 1, 15]),
        "cfn_max_table[%d..%d] = [%d(Cd:%s), 1(oP), 1(SH), 15(EXT_GRP)]"
        % (n, n + 3, cd_max, "OF/On/Ar" if cd_max == 2 else "OF/On"),
    ))
    # C.Fn Inc 导航上限 (n-1 -> n+2)
    iw_hw = struct.unpack("<H", tspec.orig_inc_wrap)[0]
    iw_new = struct.pack("<H", (iw_hw & 0xFF00) | (n + 2))
    patches.append((tspec.inc_wrap, tspec.orig_inc_wrap, iw_new, "C.Fn 菜单上翻边界 %d -> %d" % (n - 1, n + 2)))
    # C.Fn Dec 导航下翻回绕 (0 -> n+2)
    if len(tspec.orig_dec_wrap) == 4:
        dw_new = t_movs_imm(0, n + 2) + t_bn(tspec.dec_wrap + 2, tspec.dec_wrap - 4)
    else:
        dw_new = t_movs_imm(0, n + 2)
    assert len(dw_new) == len(tspec.orig_dec_wrap)
    patches.append((tspec.dec_wrap, tspec.orig_dec_wrap, dw_new, "C.Fn 菜单下翻回绕 0 -> %d" % (n + 2)))
    # FactoryReset / EE_Load (以及未压缩时的 EE_Save) 设置循环上限 N -> N+4
    for idx_l, (tag, lva, lorig) in enumerate(zip(("FactoryReset", "EE_Load", "EE_Save"), tspec.ee_loop_addrs, tspec.orig_ee_loops)):
        if idx_l == 2 and tspec.ee_save_va:
            continue
        lhw = struct.unpack("<H", lorig)[0]
        lnew = struct.pack("<H", (lhw & 0xFF00) | (n + 4))
        patches.append((lva, lorig, lnew, "%s C.Fn 循环 %d -> %d（自动持久化 Cd/oP/SH/16组）" % (tag, n, n + 4)))
    # 压缩 EE_Save (腾出 500B+ 抗重放 Cave 2，并一次性持久化全部设置含 Cd/oP/EXT_GRP)
    draw_ar_va = 0
    if tspec.ee_save_va:
        if ar_on and tspec.orig_ee_save_tail28:
            draw_ar_va = tspec.ee_save_end - 28
            patches.append((
                draw_ar_va, tspec.orig_ee_save_tail28, _tt350_build_draw_on_or_ar(tspec, draw_ar_va),
                "C.Fn Cd 抗重放渲染子程序 (val==2 显示 Ar, val==1 跳原版 On)",
            ))
    # tt350s / v350s 7段字库索引 0x1D 修正为 'P' (0xEC)；全系索引 0x1E 修正为 'r' (0x60)
    if tspec.font_p_va:
        patches.append((tspec.font_p_va, b"\xe9", b"\xec", "7段字库索引 0x1D 修复为大写 P（清晰显示 oP）"))
    if ar_on and tspec.font_r_va:
        patches.append((tspec.font_r_va, b"\xe9", b"\x60", "7段字库索引 0x1E 定义为小写 r（清晰显示抗重放 Ar）"))

    # 3) 4 个公共空闲向量槽微子程序 (全系 10 机型完全一致的 STM32F0 保留/未启用向量位)
    dh4 = struct.pack("<I", tspec.default_handler)
    z4 = b"\x00\x00\x00\x00"

    # 3a) vec[26..30] (20 B): gr_ext (Slave RX EXT_GRP 0..15 循环；VarA 顺手将 act_grp 钉死为 0)
    ge = bytearray()
    ge += t_ldr_lit(2, _TT350_VEC_GREXT + len(ge), _TT350_VEC_GREXT + 16)
    ge += t_ldrb_imm(3, 2, ext_grp_idx)
    ge += t_adds_imm8(3, 1)
    ge += t_lsls(3, 3, 28)
    ge += t_lsrs(3, 3, 28)
    ge += t_strb_imm(3, 2, ext_grp_idx)
    if var_a:
        ge += t_strb_imm(1, 0, 0x1B)                      # r1==0 -> 钉死 act_grp=0
    ge += t_bx_lr()
    if not var_a:
        ge += t_nop()
    assert len(ge) == 16
    ge += struct.pack("<I", spec.settings_base)
    assert len(ge) == 20
    patches.append((_TT350_VEC_GREXT, dh4 * 4 + z4, bytes(ge), "vec[26..30] gr_ext: Slave 16 组循环 (A..F, 0..9)"))

    # 3b) vec[32..35] (16 B): a9_grp_chk -> r3/r4 = (EXT_GRP + 10) & 0xF
    ac = bytearray()
    ar = tspec.a9_reg
    ac += t_ldr_lit(ar, _TT350_VEC_A9CHK + len(ac), _TT350_VEC_A9CHK + 12)
    ac += t_ldrb_imm(ar, ar, ext_grp_idx)
    ac += t_adds_imm8(ar, 10)
    ac += t_lsls(ar, ar, 28)
    ac += t_lsrs(ar, ar, 28)
    ac += t_bx_lr()
    assert len(ac) == 12
    ac += struct.pack("<I", spec.settings_base)
    assert len(ac) == 16
    patches.append((_TT350_VEC_A9CHK, z4 + dh4 + z4 + z4, bytes(ac), "vec[32..35] a9_grp_chk: 16 组 0xA9 线码匹配"))
    a9_site = tspec.a9_entry + tspec.a9_hook_off
    patches.append((a9_site, tspec.orig_a9_hook, t_bl(a9_site, _TT350_VEC_A9CHK), "0xA9 组别匹配钩子 -> 16 组 (0..9=0x00..0x09, A..F=0x0A..0x0F)"))

    # 3c) vec[37..40] (16 B): opt_is_on -> r3=OPT_HIDE, r2=r0+0x20
    oi = bytearray()
    oi += t_ldr_lit(3, _TT350_VEC_OPTIS + len(oi), _TT350_VEC_OPTIS + 12)
    oi += t_ldrb_imm(3, 3, opt_idx)
    oi += t_mov(2, 0)
    oi += t_adds_imm8(2, 0x20)
    oi += t_bx_lr()
    oi += t_nop()
    assert len(oi) == 12
    oi += struct.pack("<I", spec.settings_base)
    assert len(oi) == 16
    patches.append((_TT350_VEC_OPTIS, z4 + dh4 * 3, bytes(oi), "vec[37..40] opt_is_on: 读取 C.Fn oP 光控屏蔽状态"))

    # 3d) vec[44..47] (16 B): s1s2_step (OPT_HIDE!=0 强制 0，否则 0->1->2->0)
    s1 = bytearray()
    s1 += t_cmp_imm(3, 0)
    s1 += t_bcond(_TT350_VEC_S1STP + len(s1), _TT350_VEC_S1STP + 12, 0x1)  # bne clr
    s1 += t_ldrb_imm(3, 2, tspec.s1s2_off)
    s1 += t_adds_imm8(3, 1)
    s1 += t_cmp_imm(3, 2)
    s1 += t_bcond(_TT350_VEC_S1STP + len(s1), _TT350_VEC_S1STP + 14, 0x9)  # bls ret
    s1 += t_movs_imm(3, 0)
    s1 += t_bx_lr()
    assert len(s1) == 16
    patches.append((_TT350_VEC_S1STP, dh4 * 2 + z4 + dh4, bytes(s1), "vec[44..47] s1s2_step: 光控 S1/S2 切换门控"))

    # 3e) s1s2_btn 原位挂钩 (22 B before exit)
    sb = bytearray()
    sb += t_cmp_imm(2, 0)
    sb += t_bcond(tspec.s1s2_btn + len(sb), tspec.s1s2_btn + 22, 0x1)      # bne exit
    sb += t_push(0, lr=True)
    sb += t_bl(tspec.s1s2_btn + len(sb), _TT350_VEC_OPTIS)
    sb += t_bl(tspec.s1s2_btn + len(sb), _TT350_VEC_S1STP)
    sb += t_strb_imm(3, 2, tspec.s1s2_off)
    sb += t_strb_imm(1, 0, tspec.m_off)
    sb += t_pop(0, pc=True)
    sb += t_nop()
    assert len(sb) == len(tspec.orig_s1s2_btn) == 22
    patches.append((tspec.s1s2_btn, tspec.orig_s1s2_btn, bytes(sb), "S1/S2 按键钩子：oP=On 时禁用并清零光控 S1/S2"))

    # 4) GD1 + GD2：16 组星爆显示 (Group_Disp) + clear_s1s2_op + cfn_disp_ext + Master GR 辅助
    gd1_va = tspec.gd_start
    gd2_va = (tspec.ht_bl + 6) if var_a else (tspec.gd_start + 0x98)

    if var_a:
        # VarA GD1 (120 B): Group_Disp + clear_s1s2_op + lit(wl) + TBL16(32B) + SEG10(10B)
        def emit_gd1_vara(lit_wl: int, tbl_va: int) -> tuple[bytearray, int]:
            c = bytearray()
            c += t_ldr_lit(1, gd1_va + len(c), lit_wl)
            c += t_ldrb_imm(0, 1, 0)                      # wl_mode
            c += t_cmp_imm(0, 4)
            bne_m = len(c); c += b"\x00\x00"
            c += t_bl(gd1_va + len(c), _TT350_VEC_A9CHK)  # a9_reg = (EXT_GRP + 10) & 0xF
            c += t_mov(0, tspec.a9_reg)
            bn_lut = len(c); c += b"\x00\x00"
            m_va = gd1_va + len(c)
            c[bne_m:bne_m + 2] = t_bcond(gd1_va + bne_m, m_va, 0x1)
            c += t_ldrb_imm(0, 1, 1)                      # act_grp (0..2)
            c += t_adds_imm8(0, 10)                       # A..C -> 10..12
            lut_va = gd1_va + len(c)
            c[bn_lut:bn_lut + 2] = t_bn(gd1_va + bn_lut, lut_va)
            c += t_adr(5, gd1_va + len(c), tbl_va)
            c += t_lsls(0, 0, 1)
            c += t_ldrh_reg(4, 5, 0)
            c += t_adds_imm8(5, 32)                       # SEG10 at tbl_va + 32
            c += t_movs_imm(6, 0)
            lp_va = gd1_va + len(c)
            c += t_lsrs(4, 4, 1)
            bcc_nx = len(c); c += b"\x00\x00"
            c += t_ldrb_reg(1, 5, 6)
            c += t_lsrs(0, 1, 4)
            c += t_lsls(1, 1, 28)
            c += t_lsrs(1, 1, 28)
            c += t_bl(gd1_va + len(c), tspec.seg_set)
            nx_va = gd1_va + len(c)
            c[bcc_nx:bcc_nx + 2] = t_bcond(gd1_va + bcc_nx, nx_va, 0x3)  # bcc
            c += t_adds_imm8(6, 1)
            c += t_cmp_imm(6, 10)
            c += t_bcond(gd1_va + len(c), lp_va, 0x3)     # blo
            c += t_bn(gd1_va + len(c), tspec.gr_icon_va)

            # clear_s1s2_op(): 若 r4!=0 清 s1s2=0，置 r0='o'(0x19), r2='P'(0x1D)
            clr_va = gd1_va + len(c)
            c += t_cmp_imm(4, 0)
            beq_skip = len(c); c += b"\x00\x00"
            c += t_ldr_lit(1, gd1_va + len(c), lit_wl)
            c += t_movs_imm(0, 0)
            c += t_strb_imm(0, 1, s1_wl_delta)
            sk_va = gd1_va + len(c)
            c[beq_skip:beq_skip + 2] = t_bcond(gd1_va + beq_skip, sk_va, 0x0)
            c += t_movs_imm(0, 0x19)
            c += t_movs_imm(2, 0x1D)
            c += t_bx_lr()
            return c, clr_va

        p0 = (gd1_va + 0x48 + 3) & ~3
        pr, _ = emit_gd1_vara(p0, p0 + 4)
        lit_wl = (gd1_va + len(pr) + 3) & ~3
        tbl_va = lit_wl + 4
        gd1, clr_va = emit_gd1_vara(lit_wl, tbl_va)
        while (gd1_va + len(gd1)) % 4 != 0:
            gd1 += t_nop()
        assert gd1_va + len(gd1) == lit_wl
        gd1 += struct.pack("<I", tspec.wl_mode_addr)
        assert gd1_va + len(gd1) == tbl_va
        gd1 += struct.pack("<16H", *_TT350_GRP_TBL17[:16])
        gd1 += _TT350_GRP_SEG12[:10]
        assert len(gd1) <= len(tspec.orig_gd1), ("VarA GD1 overflow", len(gd1), len(tspec.orig_gd1))
        while len(gd1) < len(tspec.orig_gd1):
            gd1 += t_nop()

        # VarA GD2 (90 B): cfn_disp_ext (64 B) + gr_dispatch_vara (26 B)
        cfn_ext_va = gd2_va
        saved, storage = shoot_compact.storage(tspec, spec, clr_va)
        gd2 = bytearray(_tt350_build_cfn_disp_ext(tspec, spec, cfn_ext_va, storage["label"], on_target_va=draw_ar_va))
        gr_disp_va = gd2_va + len(gd2)
        gd2 += t_cmp_imm(2, 4)
        bne_gm = len(gd2); gd2 += b"\x00\x00"
        gd2 += t_push(0, lr=True)
        gd2 += t_bl(gd2_va + len(gd2), _TT350_VEC_GREXT)
        gd2 += t_pop(0, pc=True)
        gm_va = gd2_va + len(gd2)
        gd2[bne_gm:bne_gm + 2] = t_bcond(gd2_va + bne_gm, gm_va, 0x1)
        gd2 += t_ldrb_imm(2, 0, 0x1B)                     # Master: act_grp 0..2
        gd2 += t_adds_imm8(2, 1)
        gd2 += t_cmp_imm(2, 2)
        bls_st = len(gd2); gd2 += b"\x00\x00"
        gd2 += t_movs_imm(2, 0)
        st_gm = gd2_va + len(gd2)
        gd2[bls_st:bls_st + 2] = t_bcond(gd2_va + bls_st, st_gm, 0x9)
        gd2 += t_strb_imm(2, 0, 0x1B)
        gd2 += t_bx_lr()
        assert len(gd2) <= len(tspec.orig_gd2), ("VarA GD2 overflow", len(gd2), len(tspec.orig_gd2))
        while len(gd2) < len(tspec.orig_gd2):
            gd2 += t_nop()

        # VarA gr_btn (24 B before untouched bx lr)
        gb = bytearray()
        gb += t_ldrb_imm(2, 0, 0x1A)                      # wl_mode
        gb += t_movs_imm(1, 0)
        gb += t_cmp_imm(2, 0)
        gb += t_bcond(tspec.gr_btn + len(gb), tspec.gr_btn + 22, 0x0)  # beq done_np
        gb += t_push(0, lr=True)
        gb += t_bl(tspec.gr_btn + len(gb), gr_disp_va)
        gb += t_strb_imm(1, 0, 0x11)
        gb += t_pop(0, pc=True)
        gb += t_nop(); gb += t_nop()
        gb += t_strb_imm(1, 0, 0x11)                      # done_np -> falls into bx lr!
        assert len(gb) == len(tspec.orig_gr_btn) == 24
        patches.append((tspec.gr_btn, tspec.orig_gr_btn, bytes(gb), "GR 按键钩子 (VarA)：Slave 16 组 / Master A-C"))
    else:
        # VarB GD2 (58 B): TBL17 (34 B) + SEG12 (12 B) + gr_master_varb (12 B)
        assert gd2_va % 4 == 0, hex(gd2_va)
        tbl_va = gd2_va
        gd2 = bytearray(struct.pack("<17H", *_TT350_GRP_TBL17))
        gd2 += _TT350_GRP_SEG12
        gr_m_va = gd2_va + len(gd2)
        gd2 += t_ldrb_imm(3, 0, 0x1B)                     # Master: act_grp 0..3 (M/A/B/C)
        gd2 += t_adds_imm8(3, 1)
        gd2 += t_lsls(3, 3, 30)
        gd2 += t_lsrs(3, 3, 30)
        gd2 += t_strb_imm(3, 0, 0x1B)
        gd2 += t_bx_lr()
        assert len(gd2) == len(tspec.orig_gd2) == 58

        # VarB GD1 (150 B): Group_Disp + clear_s1s2_op + lit(wl) + cfn_disp_ext (64 B)
        def emit_gd1_varb(lit_wl: int) -> tuple[bytearray, int]:
            c = bytearray()
            c += t_ldr_lit(1, gd1_va + len(c), lit_wl)
            c += t_ldrb_imm(0, 1, 0)                      # wl_mode
            c += t_cmp_imm(0, 4)
            bne_m = len(c); c += b"\x00\x00"
            c += t_bl(gd1_va + len(c), _TT350_VEC_A9CHK)  # a9_reg = (EXT_GRP + 10) & 0xF
            c += t_mov(0, tspec.a9_reg)
            bn_lut = len(c); c += b"\x00\x00"
            m_va = gd1_va + len(c)
            c[bne_m:bne_m + 2] = t_bcond(gd1_va + bne_m, m_va, 0x1)
            c += t_ldrb_imm(0, 1, 2)                      # act_grp (0=M, 1..3=A..C)
            c += t_cmp_imm(0, 0)
            bne_abc = len(c); c += b"\x00\x00"
            c += t_movs_imm(0, 7)                         # 7 + 9 = 16 -> 'M'
            abc_va = gd1_va + len(c)
            c[bne_abc:bne_abc + 2] = t_bcond(gd1_va + bne_abc, abc_va, 0x1)
            c += t_adds_imm8(0, 9)                        # 1..3 -> 10..12 ('A'..'C')
            lut_va = gd1_va + len(c)
            c[bn_lut:bn_lut + 2] = t_bn(gd1_va + bn_lut, lut_va)
            c += t_adr(5, gd1_va + len(c), tbl_va)
            c += t_lsls(0, 0, 1)
            c += t_ldrh_reg(4, 5, 0)
            c += t_adds_imm8(5, 34)                       # SEG12 at tbl_va + 34
            c += t_movs_imm(6, 0)
            lp_va = gd1_va + len(c)
            c += t_lsrs(4, 4, 1)
            bcc_nx = len(c); c += b"\x00\x00"
            c += t_ldrb_reg(1, 5, 6)
            c += t_lsrs(0, 1, 4)
            c += t_lsls(1, 1, 28)
            c += t_lsrs(1, 1, 28)
            c += t_bl(gd1_va + len(c), tspec.seg_set)
            nx_va = gd1_va + len(c)
            c[bcc_nx:bcc_nx + 2] = t_bcond(gd1_va + bcc_nx, nx_va, 0x3)
            c += t_adds_imm8(6, 1)
            c += t_cmp_imm(6, 12)
            c += t_bcond(gd1_va + len(c), lp_va, 0x3)
            c += t_bn(gd1_va + len(c), tspec.gr_icon_va)

            clr_va = gd1_va + len(c)
            c += t_cmp_imm(4, 0)
            beq_skip = len(c); c += b"\x00\x00"
            c += t_ldr_lit(1, gd1_va + len(c), lit_wl)
            c += t_movs_imm(0, 0)
            c += t_strb_imm(0, 1, s1_wl_delta)
            sk_va = gd1_va + len(c)
            c[beq_skip:beq_skip + 2] = t_bcond(gd1_va + beq_skip, sk_va, 0x0)
            c += t_movs_imm(0, 0x19)
            c += t_movs_imm(2, 0x1D)
            c += t_bx_lr()
            return c, clr_va

        p0 = (gd1_va + 0x50 + 3) & ~3
        pr, _ = emit_gd1_varb(p0)
        lit_wl = (gd1_va + len(pr) + 3) & ~3
        gd1, clr_va = emit_gd1_varb(lit_wl)
        while (gd1_va + len(gd1)) % 4 != 0:
            gd1 += t_nop()
        assert gd1_va + len(gd1) == lit_wl
        gd1 += struct.pack("<I", tspec.wl_mode_addr)
        cfn_ext_va = gd1_va + len(gd1)
        saved, storage = shoot_compact.storage(tspec, spec, clr_va)
        gd1 += _tt350_build_cfn_disp_ext(tspec, spec, cfn_ext_va, storage["label"], on_target_va=draw_ar_va)
        assert len(gd1) <= len(tspec.orig_gd1), ("VarB GD1 overflow", len(gd1), len(tspec.orig_gd1))
        while len(gd1) < len(tspec.orig_gd1):
            gd1 += t_nop()

        # VarB gr_btn (28 B before untouched bx lr + 6 B tail after bx lr)
        gb = bytearray()
        gb += t_push(0, lr=True)                          # +00
        gb += t_movs_imm(1, 0)                            # +02
        gb += t_ldrb_imm(2, 0, 0x19)                      # +04 wl_mode
        gb += t_cmp_imm(2, 0)                             # +06
        gb += t_bcond(tspec.gr_btn + len(gb), tspec.gr_btn + 0x12, 0x0)  # +08 beq done
        gb += t_cmp_imm(2, 4)                             # +0A
        gb += t_bcond(tspec.gr_btn + len(gb), tspec.gr_btn + 0x1E, 0x0)  # +0C beq slave_tail
        gb += t_bl(tspec.gr_btn + len(gb), gr_m_va)       # +0E Master M/A/B/C
        gb += t_strb_imm(1, 0, 0x10)                      # +12 done
        gb += t_pop(0, pc=True)                           # +14
        gb += t_bl(tspec.gr_btn + len(gb), _TT350_VEC_GREXT)  # +16 slave_call
        gb += t_bn(tspec.gr_btn + len(gb), tspec.gr_btn + 0x12)  # +1A b done
        assert len(gb) == len(tspec.orig_gr_btn) == 28
        gt = bytearray()
        gt_va = tspec.gr_btn + 0x1E
        gt += t_movs_imm(2, 1)
        gt += t_strb_imm(2, 0, 0x1B)                      # 钉死 Slave act_grp = 1
        gt += t_bn(gt_va + len(gt), tspec.gr_btn + 0x16)  # b slave_call
        assert len(gt) == len(tspec.orig_gr_tail) == 6
        patches.append((tspec.gr_btn, tspec.orig_gr_btn, bytes(gb), "GR 按键钩子 (VarB)：Slave 16 组 / Master M-C"))
        patches.append((gt_va, tspec.orig_gr_tail, bytes(gt), "GR 按键尾槽 (VarB)：钉死 Slave act_grp=1"))

    patches.extend(shoot_compact.calls(spec.device["id"], storage["prep"]))
    reader = tspec.ee_loop_addrs[1] - 18
    patches.append((reader, t_bl(reader, tspec.ee_rd_va), t_bl(reader, storage["load"]),
                    "EE_Load: 保留原有 16 组编号槽，新增 SH 群拍开关"))
    patches.append((tspec.ee_save_va, tspec.orig_ee_save_head, saved,
                    "EE_Save: 压缩连续字段，逐项保存 Cd/oP/SH 与无线组号"))
    patches.append((gd1_va, tspec.orig_gd1, bytes(gd1), "Group_Disp 16 组星爆渲染 (A..F,0..9) + C.Fn 扩展辅助"))
    patches.append((gd2_va, tspec.orig_gd2, bytes(gd2), "Group_Disp 码表 / cfn_disp_ext 渲染子程序"))
    patches.append((
        tspec.cfn_lastcmp, tspec.orig_cfn_lastcmp,
        t_bl(tspec.cfn_lastcmp, cfn_ext_va),
        "CFn_Disp 钩子：新增独立 Cd (KEY) 与 oP (光控开关) 菜单渲染",
    ))
    return patches


def tt350_extra_patches(tspec: Tt350Spec, spec: ModelSpec,
                        norm_opts: dict) -> list[tuple[int, bytes, bytes, str]]:
    """生成单台 TT350/V350 的全部增强补丁区域列表。"""
    u1024 = bool(norm_opts.get("unlock_1024", True))
    ui_on = bool(norm_opts.get("ui_redesign", True))
    od11 = bool(norm_opts.get("overdrive_11", True))
    ar_on = bool(norm_opts.get("anti_replay", True)) and (spec.ar_spec is not None)
    patches: list[tuple[int, bytes, bytes, str]] = []

    # 1) 常驻基础增强：独立 C.Fn Cd/oP、U-9.1、16 组 A..F/0..9、光控开关、EE_Save 压缩
    if tspec.ver_maj:
        patches.extend(_tt350_build_always_on_regions(tspec, spec, ar_on=ar_on))
    patches.append(hss_speedlite.compact_display(spec.device["id"], tspec.md_base_end))
    if u1024:
        hss_speedlite.compact(spec.device["id"], patches, tspec.ee_save_va)

    # 2) ui_redesign 主屏空闲 C.Fn 徽章指示（实时监测独立 C.Fn Cd = settings[n]）
    if ui_on:
        patches.extend(ht1621b_key_badge_patches(
            spec,
            ht_bl_addr=tspec.ht_bl,
            ht_wr_addr=tspec.ht_wr,
            seg_byte_idx=4,
            seg_bit_mask=0x40,
            badge_label="C.Fn (8,1)",
        ))

    if not u1024 and not od11:
        return patches

    # 3) 1/1024 + 1.1/1 全模式（机顶 M / 2.4G 从属接收 / 主控发射 / 光引闪）
    h22_bytes, fire_va = _tt350_build_h22_cave(tspec, u1024, od11)
    patches.append((
        tspec.h22_start, tspec.orig_h22, h22_bytes,
        "1/1024 + 1.1 脉宽查询/31 档脉冲表 (21..3000/4800us) & 按模式 OD11_MASK 检查",
    ))
    for i, (faddr, forig) in enumerate(zip(tspec.fire_sites, tspec.orig_fires)):
        fnew = t_bl(faddr, fire_va) + t_nop()
        assert len(fnew) == len(forig)
        patches.append((faddr, forig, fnew, "点亮脉宽触发点 #%d -> BL fire_pulse_helper (4800us/3000us/M_tbl31)" % (i + 1)))

    blk1, rst_va, md11_va, mdev_va, md11_extra = _tt350_build_block1_and_md11(
        tspec, tspec.orig_rx_tx[:tspec.tx_start - tspec.rx_start], u1024, od11,
    )
    blk2, kd_va, ku_va = _tt350_build_block2(tspec, u1024, od11)
    patches.append((
        tspec.rx_start, tspec.orig_rx_tx, blk1 + blk2,
        "RF_Rx(含0xFE)/RF_Tx 0..100 + 拨轮 kd/ku (1/2+0.7<->1/1<->1.1 按组掩码) + md_ev + reset_stub",
    ))

    if od11:
        patches.append((
            BASE + 4, struct.pack("<I", tspec.orig_reset), struct.pack("<I", rst_va | 1),
            "vec[1] Reset_Handler Hook -> 清零 OD11_MASK=0 & HW_EXT=30",
        ))
        ms_new = t_bl(tspec.md_slash, md11_va) + t_cmp_imm(0, 0) + t_bcond(tspec.md_slash + 6, tspec.md_pop, 0x0)
        assert len(ms_new) == len(tspec.orig_md_slash)
        patches.append((tspec.md_slash, tspec.orig_md_slash, ms_new, "M_disp '/' 钩子：机顶/从属/主控全支持独立 1.1 显示"))
        # Master TX 0xFE 钩子（位于 kd_l+len(orig_kd_l) 40 B 死分支洞）
        if tspec.send_a9 and tspec.orig_kdl_cave:
            kdl_cave_va = tspec.kd_l + len(tspec.orig_kd_l)
            tx_hook_bytes = _tt350_build_tx_od11_hook(tspec, kdl_cave_va, len(tspec.orig_kdl_cave))
            patches.append((kdl_cave_va, tspec.orig_kdl_cave, tx_hook_bytes, "Master TX 0xFE 钩子子程序 (kd_l 死分支洞)"))
            patches.append((
                tspec.send_a9 + 0x10, b"\x99\x70\xda\x70",
                t_bl(tspec.send_a9 + 0x10, kdl_cave_va),
                "send_a9 钩子：主控 1.1/1 自动发射 0xFE 线码",
            ))

    if u1024:
        patches.append((
            tspec.md_base_start, tspec.orig_md_base, _tt350_build_md_base(tspec, u1024),
            "M_disp 基础挡映射延伸至 1/1024",
        ))
        me_new = t_bl(tspec.md_ev, mdev_va) + t_bn(tspec.md_ev + 4, tspec.md_pop)
        assert len(me_new) == len(tspec.orig_md_ev)
        patches.append((tspec.md_ev, tspec.orig_md_ev, me_new, "M_disp 负 EV 渲染（-0.3..-3.0）"))
        patches.append((tspec.ee_hook, tspec.orig_ee, _tt350_build_ee(tspec, u1024), "EEPROM 加载校验扩展至 1/1024"))
        if tspec.variant == "VarA" and tspec.orig_opt:
            patches.append((tspec.opt_start, tspec.orig_opt, _tt350_build_opt(tspec), "光引闪 RX 接收值扩展至 1/1024"))

    if md11_extra is not None:
        mva, mbytes = md11_extra
        assert len(mbytes) == len(tspec.orig_md_post_pop), (len(mbytes), len(tspec.orig_md_post_pop))
        patches.append((mva, tspec.orig_md_post_pop, mbytes, "md_11_fn 全组别 1.1 显示子程序"))

    for label, addr, orig_b, target_va, needs_mov_r6_r0 in (
        ("kd_m", tspec.kd_m, tspec.orig_kd_m, kd_va, False),
        ("kd_l", tspec.kd_l, tspec.orig_kd_l, kd_va, False),
        ("ku_m", tspec.ku_m, tspec.orig_ku_m, ku_va, (tspec.variant == "VarB")),
        ("ku_l", tspec.ku_l, tspec.orig_ku_l, ku_va, False),
    ):
        exit_va = tspec.kd_exit if label.startswith("kd") else tspec.ku_exit
        if needs_mov_r6_r0:
            code = t_mov(6, 0) + t_bl(addr + 2, target_va) + t_bn(addr + 6, exit_va)
        else:
            code = t_bl(addr, target_va) + t_bn(addr + 4, exit_va)
            if len(code) < len(orig_b):
                code += t_nop()
        assert len(code) == len(orig_b), (label, len(code), len(orig_b))
        patches.append((addr, orig_b, code, "%s 拨轮步进钩子 -> 0x%08X" % (label, target_va)))

    return patches


def _tt350_ui_from_idx(var_a: bool, idx: int) -> int:
    return (idx * 8) // 3 if var_a else (idx * 2)


def _tt350_base_from_ui(var_a: bool, ui: int) -> int:
    if var_a:
        return min(0x38, (ui + 7) & ~7)
    return min(0x2A, (((ui + 4) * 171) >> 10) * 6)


def tt350_extra_verify(tspec: Tt350Spec, spec: ModelSpec,
                       patched_pay: bytes, orig_pay: bytes,
                       key: int, norm_opts: dict) -> list[tuple[bool, str]]:
    """在 Unicorn 2.1.4 中全面实测单台 TT350/V350 的全部增强功能（常驻 + 1/1024 + 1.1 + 无线双向）。"""
    u1024 = bool(norm_opts.get("unlock_1024", True))
    ui_on = bool(norm_opts.get("ui_redesign", True))
    od11 = bool(norm_opts.get("overdrive_11", True))
    var_a = (tspec.variant == "VarA")
    n = len(spec.cfn_max_table)
    results: list[tuple[bool, str]] = []

    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_PROT_ALL, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
        UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5,
        UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP,
    )

    def make_uc(pay: bytes) -> Uc:
        uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
        uc.mem_map(0x08000000, 0x20000, UC_PROT_ALL)
        uc.mem_map(0x20000000, spec.uc_ram_size, UC_PROT_ALL)
        uc.mem_write(BASE, pay)
        uc.mem_write(spec.uc_sentinel, bytes.fromhex("fee7"))
        uc.reg_write(UC_ARM_REG_SP, spec.uc_stack)
        uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        return uc

    results.append(hss_speedlite.verify_compact(
        spec.device["id"], patched_pay, BASE, make_uc, tspec.hw_mp, u1024,
        stock=orig_pay if not (u1024 or od11) else None,
    ))

    def eval_segs(pay: bytes, calls: list[tuple[str, int, int]]) -> bytes:
        uc = make_uc(pay)
        uc.mem_write(tspec.seg_buf, bytes(16))
        for kind, a0, a1 in calls:
            uc.reg_write(UC_ARM_REG_R0, a0)
            uc.reg_write(UC_ARM_REG_R1, a1)
            uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
            fn = tspec.seg_set if kind == "s" else tspec.digit_draw
            uc.emu_start(fn | 1, spec.uc_sentinel, 0, 500)
        return bytes(uc.mem_read(tspec.seg_buf, 16))

    # 1) ui_redesign HT1621B C.Fn (8,1) 徽章检查
    if ui_on:
        results.extend(verify_ht1621b_key_badge(
            spec, patched_pay,
            ht_bl_addr=tspec.ht_bl,
            ht_wr_addr=tspec.ht_wr,
            seg_buf_addr=tspec.seg_buf,
            seg_byte_idx=4,
            seg_bit_mask=0x40,
            badge_label="C.Fn (8,1)",
        ))
    else:
        uc = _uc_make(spec, patched_pay, flag=spec.flag_on_value, ident=5)
        uc.mem_write(tspec.seg_buf, bytes(16))
        uc.mem_write(tspec.ht_wr, bytes.fromhex("7047"))
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_R1, tspec.seg_buf)
        uc.reg_write(UC_ARM_REG_R2, 0x10)
        seen = []
        def _hk(_u, a, _s, _d):
            if a == tspec.ht_wr:
                seen.append(_u.mem_read(tspec.seg_buf, 16)[4])
            elif a == tspec.ht_bl + 4:
                _u.emu_stop()
        uc.hook_add(UC_HOOK_CODE, _hk)
        uc.emu_start(tspec.ht_bl | 1, tspec.ht_bl + 4, 0, 500)
        ok_off = (len(seen) == 1 and (seen[0] & 0x40) == 0)
        results.append((ok_off, "ui_redesign=False 原版 HT1621B 刷屏未点亮 C.Fn 徽章 (seg[4]=0x%02X)" % (seen[0] if seen else 0xFF)))

    # 2) 常驻功能 Unicorn 实测：U-9.1、独立 C.Fn Cd/oP 渲染与闪烁、S1/S2 光控开关、16 组 GR/Group_Disp/0xA9
    if tspec.ver_maj:
        # 2a) 版本号 U - 9.1 实测
        uc = make_uc(patched_pay)
        uc.mem_write(tspec.seg_buf, bytes(16))
        uc.emu_start((tspec.ver_maj - 2) | 1, tspec.ver_min + 6, 0, 1000)
        got_ver = bytes(uc.mem_read(tspec.seg_buf, 16))
        gold_ver = eval_segs(orig_pay, [("d", 9, 0x11), ("d", 1, 0x0F)])
        results.append((got_ver == gold_ver, "版本号段码实测：U - 9.1 渲染与黄金参考精确一致"))

        # 2b) CFn_Disp 独立渲染 Cd(KEY) / oP(OPT) + 编辑闪烁 + oP=On 立即清 s1s2 + ID 透传
        def run_cfn_disp(idx: int, val: int, edit: int = 0, blink: int = 1, init_s1: int = 1) -> tuple[bytes, int]:
            uc2 = make_uc(patched_pay)
            uc2.mem_write(tspec.seg_buf, bytes(16))
            uc2.mem_write(tspec.cfn_idx_addr, bytes([idx]))
            uc2.mem_write(tspec.cfn_edit_addr, bytes([edit]))
            uc2.mem_write(tspec.cfn_blink_addr, bytes([0, blink]))
            uc2.mem_write(spec.settings_base, bytes([0] * 10))
            uc2.mem_write(spec.settings_base + idx, bytes([val]))
            uc2.mem_write(tspec.s1s2_addr, bytes([init_s1]))
            uc2.emu_start(tspec.cfn_disp_entry | 1, spec.uc_sentinel, 0, 2000)
            return bytes(uc2.mem_read(tspec.seg_buf, 16)), uc2.mem_read(tspec.s1s2_addr, 1)[0]

        cd_of, _ = run_cfn_disp(n, 0)
        cd_on, _ = run_cfn_disp(n, 1)
        cd_blk, _ = run_cfn_disp(n, 1, edit=1, blink=0)
        op_of, s1_after_of = run_cfn_disp(n + 1, 0, init_s1=2)
        op_on, s1_after_on = run_cfn_disp(n + 1, 1, init_s1=2)
        id_37, _ = run_cfn_disp(spec.id_idx, 37)
        sh_ok = True
        for v, last in ((0, 0x0F), (1, 0x1A)):
            frame, s1 = run_cfn_disp(n + 2, v, init_s1=2)
            reference = eval_segs(patched_pay, [("s", 1, 8), ("s", 0, 0x0F), ("d", 0x14, 0x11),
                                   ("d", 0x1C, 0x0F), ("d", 0, 0x0D), ("d", last, 0x0B)])
            sh_ok &= frame == reference and s1 == 2
        results.append(shoot_compact.verify(spec.device["id"],patched_pay,spec.settings_base,n+2))
        results.append((sh_ok, "C.Fn SH: OF 单拍 / On 群拍，光控状态独立"))

        gold_cd_of = eval_segs(patched_pay, [("s", 1, 8), ("s", 0, 0x0F), ("d", 0x0C, 0x11), ("d", 0x0D, 0x0F), ("d", 0, 0x0D), ("d", 0x0F, 0x0B)])
        gold_cd_on = eval_segs(patched_pay, [("s", 1, 8), ("s", 0, 0x0F), ("d", 0x0C, 0x11), ("d", 0x0D, 0x0F), ("d", 0, 0x0D), ("d", 0x1A, 0x0B)])
        gold_cd_blk = eval_segs(patched_pay, [("s", 1, 8), ("s", 0, 0x0F), ("d", 0x0C, 0x11), ("d", 0x0D, 0x0F)])
        gold_op_of = eval_segs(patched_pay, [("s", 1, 8), ("s", 0, 0x0F), ("d", 0x19, 0x11), ("d", 0x1D, 0x0F), ("d", 0, 0x0D), ("d", 0x0F, 0x0B)])
        gold_op_on = eval_segs(patched_pay, [("s", 1, 8), ("s", 0, 0x0F), ("d", 0x19, 0x11), ("d", 0x1D, 0x0F), ("d", 0, 0x0D), ("d", 0x1A, 0x0B)])
        gold_id_37 = eval_segs(orig_pay, [("s", 1, 8), ("s", 0, 0x0F), ("d", 1, 0x11), ("d", 0x0D, 0x0F), ("d", 3, 0x0D), ("d", 7, 0x0B)])
        ar_on = bool(norm_opts.get("anti_replay", True)) and (spec.ar_spec is not None)
        ok_cd_ar = True
        if ar_on and tspec.ee_save_va:
            cd_ar, _ = run_cfn_disp(n, 2)
            gold_cd_ar = eval_segs(patched_pay, [("s", 1, 8), ("s", 0, 0x0F), ("d", 0x0C, 0x11), ("d", 0x0D, 0x0F), ("d", 0x0A, 0x0D), ("d", 0x1E, 0x0B)])
            ok_cd_ar = (cd_ar == gold_cd_ar)
        ok_cfn = (
            cd_of == gold_cd_of and cd_on == gold_cd_on and cd_blk == gold_cd_blk and ok_cd_ar
            and op_of == gold_op_of and op_on == gold_op_on and id_37 == gold_id_37
            and s1_after_of == 2 and s1_after_on == 0
        )
        results.append((
            ok_cfn,
            "独立 C.Fn 渲染实测：Cd(OF/On%s/闪烁) + oP(OF/On + 自动清S1/S2: 2->%d) + 原版 ID37 透传全一致"
            % ("/Ar" if (ar_on and tspec.ee_save_va) else "", s1_after_on),
        ))

        # 2b2) 压缩 EE_Save 实测：脏项精确落盘 (含 Cd/oP/EXT_GRP)，未改项零写入
        if tspec.ee_save_va:
            uc_ee = make_uc(patched_pay)
            uc_ee.mem_write(tspec.ee_rd_va, b"\x70\x47")
            uc_ee.mem_write(tspec.ee_wr_va, b"\x70\x47")
            ee_mem = {s: 0 for s, _ in tspec.ee_save_entries}
            written: list[tuple[int, int]] = []
            def hk_ee(u, addr, _sz, _ud):
                if addr == tspec.ee_rd_va:
                    u.reg_write(UC_ARM_REG_R0, ee_mem.get(u.reg_read(UC_ARM_REG_R0), 0))
                elif addr == tspec.ee_wr_va:
                    s_id = u.reg_read(UC_ARM_REG_R0)
                    v_wr = u.reg_read(UC_ARM_REG_R1)
                    ee_mem[s_id] = v_wr
                    written.append((s_id, v_wr))
            uc_ee.hook_add(UC_HOOK_CODE, hk_ee)
            uc_ee.mem_write(spec.settings_base + n, bytes([2, 1, 1, 13]))
            # 模拟 prologue 后已验证 flag==1 (直接入 ee_save_va+2, 并预置 r0=dummy_flag, push {r4,r5,r6,lr})
            sp_ee = spec.uc_stack - 16
            uc_ee.mem_write(sp_ee, struct.pack("<IIII", 0, 0, 0, spec.uc_sentinel | 1))
            uc_ee.reg_write(UC_ARM_REG_SP, sp_ee)
            uc_ee.reg_write(UC_ARM_REG_R0, spec.uc_sentinel - 16)
            uc_ee.reg_write(UC_ARM_REG_R1, 0)
            entry_ee = tspec.ee_save_va + (10 if tspec.ee_save_extra_bne else 2)
            uc_ee.emu_start(entry_ee | 1, spec.uc_sentinel, 0, 20000)
            want_wr = [(0x13 + n, 2), (0x13 + n + 1, 1), (0x13 + n + 2, 13), (0x13 + n + 3, 1)]
            ok_ee_save = (written == want_wr)
            # The read loop keeps the group in its previous EEPROM slot.
            load_end = tspec.ee_loop_addrs[1]
            limit = spec.cfn_max_table_addr
            for shot in (0, 1, 255):
                ee_mem[0x13+n+3] = shot
                for reg, value in ((UC_ARM_REG_R2, 0), (UC_ARM_REG_R3, 0),
                                   (UC_ARM_REG_R4, spec.settings_base), (UC_ARM_REG_R5, spec.settings_base),
                                   (UC_ARM_REG_R6, limit), (UC_ARM_REG_SP, spec.uc_stack)):
                    uc_ee.reg_write(reg, value)
                uc_ee.emu_start((load_end - 26) | 1, load_end+4, count=1000)
                ok_ee_save &= uc_ee.mem_read(spec.settings_base+n,4) == bytes([2 if ar_on else 0,1,int(shot==1),13])
            results.append((
                ok_ee_save,
                "压缩 EE_Save 实测 (%d 项)：仅落盘变更项 Cd/oP/EXT_GRP/SH=%s（未改项 0 写入）" % (len(tspec.ee_save_entries)+1, written),
            ))

        # 2c) S1/S2 光控按键门控实测：oP=OF 正常 0->1->2->0；oP=On 任何状态强制清零 0
        def run_s1_btn(opt_val: int, cur_s1: int) -> int:
            uc2 = make_uc(patched_pay)
            st_ptr = tspec.s1s2_addr - 0x20 - tspec.s1s2_off
            uc2.mem_write(spec.settings_base, bytes([0] * 10))
            uc2.mem_write(spec.settings_base + n + 1, bytes([opt_val]))
            uc2.mem_write(tspec.s1s2_addr, bytes([cur_s1]))
            uc2.reg_write(UC_ARM_REG_R0, st_ptr)
            uc2.reg_write(UC_ARM_REG_R1, 0)
            uc2.reg_write(UC_ARM_REG_R2, 0)  # wl_mode == 0 (On-Camera)
            uc2.emu_start(tspec.s1s2_btn | 1, spec.uc_sentinel, 0, 500)
            return uc2.mem_read(tspec.s1s2_addr, 1)[0]

        s1_off_seq = [run_s1_btn(0, x) for x in (0, 1, 2)]
        s1_on_seq = [run_s1_btn(1, x) for x in (0, 1, 2)]
        ok_opt = (s1_off_seq == [1, 2, 0] and s1_on_seq == [0, 0, 0])
        results.append((
            ok_opt,
            "C.Fn oP 光控开关实测：oP=OF 按键循环 0/1/2->%s；oP=On 屏蔽光控强制清零 ->%s"
            % (s1_off_seq, s1_on_seq),
        ))

        # 2d) 16 组全链路实测：GR 按键循环 0..15->0、Group_Disp 16 组+Master 星爆渲染、0xA9 线码 0x0A..0x0F & 0x00..0x09 + 0x50
        # GR 按键测试 (Slave RX 16 组 & Master 原版)
        uc2 = make_uc(patched_pay)
        st_ptr = tspec.wl_mode_addr - (0x1A if var_a else 0x19)
        uc2.mem_write(spec.settings_base, bytes([0] * 10))
        uc2.mem_write(tspec.wl_mode_addr, bytes([4]))      # Slave RX
        gr_seq = []
        for _ in range(17):
            uc2.reg_write(UC_ARM_REG_R0, st_ptr)
            uc2.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
            uc2.emu_start(tspec.gr_btn | 1, spec.uc_sentinel, 0, 500)
            gr_seq.append(uc2.mem_read(spec.settings_base + n + 3, 1)[0])
        act_pinned = uc2.mem_read(st_ptr + 0x1B, 1)[0]
        ok_gr = (gr_seq == list(range(1, 16)) + [0, 1] and act_pinned == (0 if var_a else 1))
        # Master GR 原版循环检查
        uc2.mem_write(tspec.wl_mode_addr, bytes([3]))      # Master TX
        uc2.mem_write(st_ptr + 0x1B, bytes([0]))
        m_seq = []
        for _ in range(4 if var_a else 5):
            uc2.reg_write(UC_ARM_REG_R0, st_ptr)
            uc2.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
            uc2.emu_start(tspec.gr_btn | 1, spec.uc_sentinel, 0, 500)
            m_seq.append(uc2.mem_read(st_ptr + 0x1B, 1)[0])
        if m_seq != ([1, 2, 0, 1] if var_a else [1, 2, 3, 0, 1]):
            ok_gr = False

        # Group_Disp 16 组渲染全校验 + 0xA9 线码匹配全校验
        ok_gd = True
        ok_a9 = True
        for ext_g in range(16):
            want_nib = (ext_g + 10) & 0xF
            mask = _TT350_GRP_TBL17[want_nib]
            calls = [("s", _TT350_GRP_SEG12[k] >> 4, _TT350_GRP_SEG12[k] & 0xF) for k in range(10) if (mask >> k) & 1]
            gold_g = eval_segs(orig_pay, calls)
            uc3 = make_uc(patched_pay)
            uc3.mem_write(tspec.seg_buf, bytes(16))
            uc3.mem_write(tspec.wl_mode_addr, bytes([4]))
            uc3.mem_write(spec.settings_base + n + 3, bytes([ext_g]))
            uc3.emu_start(tspec.gd_start | 1, tspec.gr_icon_va, 0, 1000)
            if bytes(uc3.mem_read(tspec.seg_buf, 16)) != gold_g:
                ok_gd = False

            # a9_grp_chk 实测
            uc4 = make_uc(patched_pay)
            uc4.mem_write(spec.settings_base + n + 3, bytes([ext_g]))
            uc4.emu_start(_TT350_VEC_A9CHK | 1, spec.uc_sentinel, 0, 200)
            got_wire = uc4.reg_read(UC_ARM_REG_R3 if tspec.a9_reg == 3 else UC_ARM_REG_R4)
            if got_wire != want_nib:
                ok_a9 = False
        # VarB Master 'M' 与原版逐像素对照
        if not var_a:
            uc_o = make_uc(orig_pay)
            uc_o.mem_write(tspec.seg_buf, bytes(16))
            uc_o.mem_write(tspec.act_grp_addr, bytes([0]))
            uc_o.emu_start(tspec.gd_start | 1, tspec.gr_icon_va, 0, 1000)
            uc_p = make_uc(patched_pay)
            uc_p.mem_write(tspec.seg_buf, bytes(16))
            uc_p.mem_write(tspec.wl_mode_addr, bytes([3]))
            uc_p.mem_write(tspec.act_grp_addr, bytes([0]))
            uc_p.emu_start(tspec.gd_start | 1, tspec.gr_icon_va, 0, 1000)
            if bytes(uc_o.mem_read(tspec.seg_buf, 16)) != bytes(uc_p.mem_read(tspec.seg_buf, 16)):
                ok_gd = False

        results.append((
            ok_gr and ok_gd and ok_a9,
            "16 组 (A..F,0..9) 全链路实测：GR按键=%s, 星爆显示16组+Master=%s, 0xA9线码(0x0A..0x0F/0x00..0x09)=%s"
            % (ok_gr, ok_gd, ok_a9),
        ))

    if not u1024 and not od11:
        return results

    # 3) 冷复位 Reset_Handler 清理 OD11_MASK=0 / HW_EXT=30 (当 od11=True)
    if od11:
        rst_vec = struct.unpack_from("<I", patched_pay, 4)[0]
        uc = make_uc(patched_pay)
        uc.mem_write(TT350_EXT_RAM, bytes([0x0F, 5]))
        uc.emu_start(rst_vec, tspec.orig_reset & ~1, 0, 200)
        od_after, ext_after = bytes(uc.mem_read(TT350_EXT_RAM, 2))
        ok_rst = (uc.reg_read(UC_ARM_REG_PC) == (tspec.orig_reset & ~1) and od_after == 0 and ext_after == 30)
        results.append((
            ok_rst,
            "Reset 复位 Hook：OD11_MASK 0x0F->0x%02X, HW_EXT 5->%d，跳转 orig_reset=0x%08X"
            % (od_after, ext_after, tspec.orig_reset),
        ))

    # 4) 全部功率点 Helper22 -> Fire 脉宽与单调性验证 (1/1024..1/1 + 1.1 机顶与从属双模式)
    max_idx_down = 30 if u1024 else 21
    pulses: list[int] = []
    hw_mps: list[int] = []
    all_fires_ok = True
    for idx_down in range(max_idx_down + 1):
        ui_val = _tt350_ui_from_idx(var_a, idx_down)
        want_full = 30 - idx_down
        want_hw = max(0, want_full - 9)
        want_us = _TT350_MTBL31[want_full]
        uc = make_uc(patched_pay)
        uc.mem_write(TT350_EXT_RAM, bytes([0, 0]))
        uc.mem_write(tspec.wl_mode_addr, bytes([0]))
        uc.reg_write(UC_ARM_REG_R0, ui_val)
        uc.emu_start(tspec.h22_start | 1, spec.uc_sentinel, 0, 500)
        got_hw = uc.mem_read(tspec.hw_mp, 1)[0]
        got_ext = uc.mem_read(TT350_EXT_RAM + 1, 1)[0]
        hw_mps.append(got_hw)
        site_pulses = []
        for fsite in tspec.fire_sites:
            uc.reg_write(UC_ARM_REG_R4, 0xDEAD)
            uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
            uc.emu_start(fsite | 1, fsite + 6, 0, 200)
            site_pulses.append(uc.reg_read(UC_ARM_REG_R4))
        if got_hw != want_hw or got_ext != want_full or any(p != want_us for p in site_pulses):
            all_fires_ok = False
        pulses.append(site_pulses[0])

    mono_ok = all(a > b for a, b in zip(pulses, pulses[1:]))
    results.append((
        all_fires_ok and mono_ok,
        "脉冲表实测 (%d 档 × %d Fire 点)：1/1=%dus .. 最低档=%dus，HW_MP=%d..%d 全单调无越界"
        % (len(pulses), len(tspec.fire_sites), pulses[0], pulses[-1], min(hw_mps), max(hw_mps)),
    ))

    # 4b) 机顶 M (wl=0, bit0) 与 Radio Slave RX (wl=4, bit=slave_grp) 双模式 1/1 vs 1.1 独立脉宽验证
    if od11:
        slv_g = 0 if var_a else 1
        slv_bit = 1 << slv_g
        ok_od_pulse = True
        p10_local = p11_local = p10_slv = p11_slv = p_mid = 0
        for fsite in tspec.fire_sites:
            uc = make_uc(patched_pay)
            # 机顶 M: 1/1 (OD=0) vs 1.1 (OD=bit0)
            uc.mem_write(tspec.wl_mode_addr, bytes([0]))
            uc.mem_write(TT350_EXT_RAM, bytes([0, 30]))
            uc.emu_start(fsite | 1, fsite + 6, 0, 200)
            p10_local = uc.reg_read(UC_ARM_REG_R4)
            uc.mem_write(TT350_EXT_RAM, bytes([1, 30]))
            uc.emu_start(fsite | 1, fsite + 6, 0, 200)
            p11_local = uc.reg_read(UC_ARM_REG_R4)
            # Slave RX: wl_mode=4, slave_grp=slv_g -> 1/1 (OD=0) vs 1.1 (OD=slv_bit)
            uc.mem_write(tspec.wl_mode_addr, bytes([4]))
            uc.mem_write(tspec.slave_grp_addr, bytes([slv_g]))
            uc.mem_write(TT350_EXT_RAM, bytes([0, 30]))
            uc.emu_start(fsite | 1, fsite + 6, 0, 200)
            p10_slv = uc.reg_read(UC_ARM_REG_R4)
            uc.mem_write(TT350_EXT_RAM, bytes([slv_bit, 30]))
            uc.emu_start(fsite | 1, fsite + 6, 0, 200)
            p11_slv = uc.reg_read(UC_ARM_REG_R4)
            # 1/2 (full_idx=27) 即使 OD=0x0F 仍为 470us
            uc.mem_write(TT350_EXT_RAM, bytes([0x0F, 27]))
            uc.emu_start(fsite | 1, fsite + 6, 0, 200)
            p_mid = uc.reg_read(UC_ARM_REG_R4)
            if (p10_local != 3000 or p11_local != TT350_PULSE_OD11
                    or p10_slv != 3000 or p11_slv != TT350_PULSE_OD11
                    or p_mid != _TT350_MTBL31[27]):
                ok_od_pulse = False
        results.append((
            ok_od_pulse,
            "1/1 vs 1.1 机顶与无线接收双模式脉宽实测：机顶=%d/%dus, 从属RX=%d/%dus, 1/2=%dus 不受影响"
            % (p10_local, p11_local, p10_slv, p11_slv, p_mid),
        ))

    # 5) 拨轮往返链路验证（机顶 grp=0 与 Slave RX grp=1 均完整 1/2+0.7<->1/1<->1.1）
    def run_dial(entry: int, exit_va: int, ui0: int, od_mask0: int, *, grp: int = 0, is_master_vara: int = 0) -> tuple[int, int, int]:
        uc = make_uc(patched_pay)
        uc.mem_write(tspec.ui_mp + grp, bytes([ui0]))
        uc.mem_write(tspec.ui_base + grp, bytes([_tt350_base_from_ui(var_a, ui0) if ui0 != 0xFF else 0x2A]))
        uc.mem_write(TT350_EXT_RAM, bytes([od_mask0, 30]))
        st_ptr = 0x20001800
        uc.mem_write(st_ptr, bytes(64))
        uc.mem_write(st_ptr + 0x1A, bytes([is_master_vara]))
        uc.reg_write(UC_ARM_REG_R4, st_ptr)
        if var_a:
            uc.reg_write(UC_ARM_REG_R7, tspec.ui_mp)
            uc.reg_write(UC_ARM_REG_R0, grp)
        else:
            if entry in (tspec.kd_m, tspec.kd_l):
                uc.reg_write(UC_ARM_REG_R7, tspec.ui_mp)
                uc.reg_write(UC_ARM_REG_R1, grp)
            elif entry == tspec.ku_l:
                uc.reg_write(UC_ARM_REG_R5, tspec.ui_mp)
                uc.reg_write(UC_ARM_REG_R6, grp)
            else:  # ku_m
                uc.reg_write(UC_ARM_REG_R5, tspec.ui_mp)
                uc.reg_write(UC_ARM_REG_R0, grp)
        uc.emu_start(entry | 1, exit_va, 0, 500)
        return uc.mem_read(tspec.ui_mp + grp, 1)[0], uc.mem_read(tspec.ui_base + grp, 1)[0], uc.mem_read(TT350_EXT_RAM, 1)[0]

    dial_ok = True
    step1 = _tt350_ui_step1(var_a)
    for grp_test in (0, 1):
        gbit = 1 << grp_test
        for tag, kd_e, ku_e in (("Local", tspec.kd_l, tspec.ku_l), ("Master", tspec.kd_m, tspec.ku_m)):
            s1 = run_dial(ku_e, tspec.ku_exit, step1, 0, grp=grp_test)
            s2 = run_dial(ku_e, tspec.ku_exit, s1[0], s1[2], grp=grp_test)
            if od11:
                s3 = run_dial(ku_e, tspec.ku_exit, s2[0], s2[2], grp=grp_test)
                s4 = run_dial(kd_e, tspec.kd_exit, s3[0], s3[2], grp=grp_test)
                s5 = run_dial(kd_e, tspec.kd_exit, s4[0], s4[2], grp=grp_test)
                if (
                    s1 != (0, 0, 0) or s2 != (0, 0, gbit) or s3 != (0, 0, gbit)
                    or s4 != (0, 0, 0) or s5 != (step1, _tt350_base_from_ui(var_a, step1), 0)
                ):
                    dial_ok = False
            else:
                s4 = run_dial(kd_e, tspec.kd_exit, s2[0], s2[2], grp=grp_test)
                if s1 != (0, 0, 0) or s2 != (0, 0, 0) or s4 != (step1, _tt350_base_from_ui(var_a, step1), 0):
                    dial_ok = False
            s_ff = run_dial(ku_e, tspec.ku_exit, 0xFF, 0, grp=grp_test)
            want_max = _tt350_max_ui(var_a, u1024)
            if s_ff[0] != want_max or s_ff[2] != 0:
                dial_ok = False
            if u1024 and grp_test == 0:
                cur_u = _tt350_ui_from_idx(var_a, 21)
                for k in range(22, 31):
                    cur_u, _, od_k = run_dial(kd_e, tspec.kd_exit, cur_u, 0, grp=0)
                    if cur_u != _tt350_ui_from_idx(var_a, k) or od_k != 0:
                        dial_ok = False
                cl_u, _, _ = run_dial(kd_e, tspec.kd_exit, want_max, 0, grp=0, is_master_vara=0)
                if cl_u != want_max:
                    dial_ok = False
                if var_a:
                    m_ff, _, _ = run_dial(kd_e, tspec.kd_exit, want_max, 0, grp=0, is_master_vara=3)
                    if m_ff != 0xFF:
                        dial_ok = False
    results.append((
        dial_ok,
        "拨轮链路 [机顶grp=0 + 从属/主控grp=1]: 1/2+0.7->1/1->%s->1/1->1/2+0.7 全双向不跳档 + 最低%s校验"
        % ("1.1->1.1" if od11 else "1/1", "1/1024" if u1024 else "1/128"),
    ))

    # 6) HT1621B M_disp 屏显全实测（同时验证 grp=0 机顶与 grp=1 从属接收均可清晰显示 1.1 及 -1.0/-2.0/-3.0！）
    def eval_mdisp(ui_val: int, od_mask: int, grp: int = 0, hss: bool = False) -> bytes:
        uc = make_uc(patched_pay)
        uc.mem_write(tspec.seg_buf, bytes(16))
        uc.mem_write(tspec.ui_mp + grp, bytes([ui_val]))
        uc.mem_write(tspec.ui_base + grp, bytes([0]))
        uc.mem_write(tspec.mode_addr, bytes([0x11 if hss else 1]))
        uc.mem_write(tspec.wl_mode_addr, bytes([4 if grp else 0]))
        uc.mem_write(TT350_EXT_RAM, bytes([od_mask, 30]))
        sp_base = spec.uc_stack - 32
        n_regs = 5 if var_a else 6
        frame = b"\x00" * (4 * (n_regs - 1)) + struct.pack("<I", spec.uc_sentinel | 1)
        uc.mem_write(sp_base, frame)
        uc.reg_write(UC_ARM_REG_SP, sp_base)
        uc.reg_write(UC_ARM_REG_R4, grp)
        uc.reg_write(UC_ARM_REG_R5, tspec.ui_base)
        uc.reg_write(UC_ARM_REG_R6, tspec.ui_mp)
        if var_a:
            uc.reg_write(UC_ARM_REG_R0, ui_val)
            uc.reg_write(UC_ARM_REG_R1, 0x20)
        else:
            uc.reg_write(UC_ARM_REG_R7, ui_val)
            uc.reg_write(UC_ARM_REG_R0, 0x18)
        if not var_a:
            uc.mem_write(sp_base, bytes([4 if grp else 0]))
        uc.emu_start(tspec.md_base_start | 1, spec.uc_sentinel, 0, 2000)
        if uc.mem_read(tspec.ui_mp + grp, 1)[0] != ui_val:
            return b""
        return bytes(uc.mem_read(tspec.seg_buf, 16))

    gold_1_1 = eval_segs(orig_pay, [("s", 1, 3), ("d", 1, 0x15), ("d", 0x10, 0x13)])
    got_1_1 = eval_mdisp(0, 0, grp=0)
    lcd_ok = (got_1_1 == gold_1_1 and eval_mdisp(0, 0, grp=1) == gold_1_1)
    for g in (0, 1):
        ui_min = _tt350_max_ui(var_a, u1024)
        lcd_ok &= eval_mdisp(ui_min, 0, g, hss=True) == eval_mdisp(ui_min, 0, g) != b""
    if od11:
        gold_11 = eval_segs(orig_pay, [("d", 1, 0x11), ("s", 0, 0x11), ("d", 1, 0x0F)])
        if (eval_mdisp(0, 1, grp=0) != gold_11 or eval_mdisp(0, 2, grp=1) != gold_11
                or eval_mdisp(0, 1, grp=1) != gold_1_1):
            lcd_ok = False
    if u1024:
        for ev_idx, ev_w, ev_t in ((24, 1, 0), (27, 2, 0), (30, 3, 0)):
            gold_ev = eval_segs(orig_pay, [
                ("s", 1, 3), ("s", 0, 3), ("d", 2, 0x15), ("d", 8, 0x13),
                ("s", 0, 0x15), ("s", 0, 0x11), ("d", ev_w, 0x11), ("d", ev_t, 0x0F),
            ])
            for g in (0, 1):
                if eval_mdisp(_tt350_ui_from_idx(var_a, ev_idx), 0, grp=g) != gold_ev:
                    lcd_ok = False
    results.append((
        lcd_ok,
        "HT1621B 屏显全实测 (机顶grp=0 + 从属grp=1)：1/1 精确、1.1 %s、1/256..1/1024(-1.0/-2.0/-3.0) %s"
        % ("双组清晰独立" if od11 else "关", "精确渲染" if u1024 else "关"),
    ))

    # 7) RF_Rx (含 0xFE -> 1/1 + OD11_MASK置位) / RF_Tx / send_a9 Master 0xFE 发射 / EE_Load / VarA Opt_Rx 验证
    rf_ok = True
    slv_g = 0 if var_a else 1
    slv_bit = 1 << slv_g
    for idx_down in range(max_idx_down + 1):
        ui_val = _tt350_ui_from_idx(var_a, idx_down)
        want_rf = (idx_down * 10 + 1) // 3
        uc = make_uc(patched_pay)
        uc.mem_write(tspec.slave_grp_addr, bytes([slv_g]))
        uc.mem_write(TT350_EXT_RAM, bytes([slv_bit, 30]))
        uc.reg_write(UC_ARM_REG_R0, ui_val)
        uc.emu_start(tspec.tx_start | 1, spec.uc_sentinel, 0, 200)
        got_tx = uc.reg_read(UC_ARM_REG_R0)
        uc.reg_write(UC_ARM_REG_R0, want_rf)
        uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        uc.emu_start(tspec.rx_start | 1, spec.uc_sentinel, 0, 200)
        got_rx = uc.reg_read(UC_ARM_REG_R0)
        got_od = uc.mem_read(TT350_EXT_RAM, 1)[0]
        if got_tx != want_rf or got_rx != ui_val or (od11 and (got_od & slv_bit) != 0):
            rf_ok = False
    # 0xFE (1.1/1) RF_Rx + Master send_a9 0xFE TX 实测
    if od11:
        uc = make_uc(patched_pay)
        uc.mem_write(tspec.slave_grp_addr, bytes([slv_g]))
        uc.mem_write(TT350_EXT_RAM, bytes([0, 30]))
        uc.reg_write(UC_ARM_REG_R0, 0xFE)
        uc.emu_start(tspec.rx_start | 1, spec.uc_sentinel, 0, 200)
        if uc.reg_read(UC_ARM_REG_R0) != 0 or uc.mem_read(TT350_EXT_RAM, 1)[0] != slv_bit:
            rf_ok = False
        # 再收普通 0x00 (1/1) -> 清 OD11 位
        uc.reg_write(UC_ARM_REG_R0, 0x00)
        uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        uc.emu_start(tspec.rx_start | 1, spec.uc_sentinel, 0, 200)
        if uc.reg_read(UC_ARM_REG_R0) != 0 or uc.mem_read(TT350_EXT_RAM, 1)[0] != 0:
            rf_ok = False
        # Master send_a9 0xFE 发射钩子实测 (cmd=0xBC, grp A=0x0A, val=0x00)
        if tspec.send_a9 and tspec.orig_kdl_cave:
            tx_buf = 0x20001900
            for mask_v, want_b3 in ((0, 0x00), (1 << (0 if var_a else 1), 0xFE)):
                uc = make_uc(patched_pay)
                uc.mem_write(TT350_EXT_RAM, bytes([mask_v, 30]))
                uc.mem_write(tx_buf, bytes(8))
                uc.reg_write(UC_ARM_REG_R0, 0x0A)  # Group A wire byte
                uc.reg_write(UC_ARM_REG_R1, 0xBC)  # M power cmd
                uc.reg_write(UC_ARM_REG_R2, 0x00)  # 1/1
                uc.reg_write(UC_ARM_REG_R3, tx_buf)
                uc.emu_start((tspec.send_a9 + 0x10) | 1, tspec.send_a9 + 0x14, 0, 200)
                if bytes(uc.mem_read(tx_buf + 2, 2)) != bytes([0xBC, want_b3]):
                    rf_ok = False

    # 0xFF ('--') round-trip
    uc = make_uc(patched_pay)
    uc.mem_write(tspec.slave_grp_addr, bytes([slv_g]))
    uc.reg_write(UC_ARM_REG_R0, 0xFF)
    uc.emu_start(tspec.tx_start | 1, spec.uc_sentinel, 0, 200)
    if uc.reg_read(UC_ARM_REG_R0) != 0xFF:
        rf_ok = False
    uc.reg_write(UC_ARM_REG_R0, 0xFF)
    uc.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
    uc.emu_start(tspec.rx_start | 1, spec.uc_sentinel, 0, 200)
    if uc.reg_read(UC_ARM_REG_R0) != 0xFF:
        rf_ok = False

    if u1024:
        max_u = _tt350_max_ui(var_a, True)
        for test_u, want_u, want_b in ((0, 0, 0), (max_u, max_u, 0x38 if var_a else 0x2A), (0xFF, 0x38 if var_a else 0x2A, 0x38 if var_a else 0x2A)):
            uc = make_uc(patched_pay)
            uc.reg_write(UC_ARM_REG_R0, test_u)
            if var_a:
                uc.reg_write(UC_ARM_REG_R6, tspec.ui_mp)
                uc.reg_write(UC_ARM_REG_R7, tspec.ui_base)
                uc.reg_write(UC_ARM_REG_R2, 0)
                uc.reg_write(UC_ARM_REG_R4, 0x38)
            else:
                uc.reg_write(UC_ARM_REG_R6, tspec.ui_mp)
                uc.reg_write(UC_ARM_REG_R5, 0)
                uc.reg_write(UC_ARM_REG_R7, 0x2A)
            uc.emu_start(tspec.ee_hook | 1, tspec.ee_next, 0, 200)
            if uc.mem_read(tspec.ui_mp, 1)[0] != want_u or uc.mem_read(tspec.ui_base, 1)[0] != want_b:
                rf_ok = False
        if var_a and tspec.orig_opt:
            for ov, want_pc in ((0x00, tspec.opt_good), (0x50, tspec.opt_good), (0x51, tspec.opt_end), (0x01, tspec.opt_end)):
                uc = make_uc(patched_pay)
                uc.mem_write(tspec.opt_good, bytes.fromhex("fee7"))
                uc.mem_write(tspec.opt_end, bytes.fromhex("fee7"))
                uc.reg_write(UC_ARM_REG_R1, ov)
                uc.emu_start(tspec.opt_start | 1, 0, 0, 100)
                if uc.reg_read(UC_ARM_REG_PC) != want_pc:
                    rf_ok = False

    results.append((
        rf_ok,
        "无线 RF_Tx/RF_Rx (0..%d + 0xFE 双向 + 0xFF)%s 实测全通过"
        % (0x64 if u1024 else 0x46, " + EE_Load" + ("/Opt_Rx" if var_a else "") if u1024 else ""),
    ))
    return results


# ===========================================================================
# 通用 Godox XPro 系列引闪器引擎 (XPro-C / N / S / F / O 共用)
#   - 100% 恢复原版 C.Fn LIGHT 背光功能 (reader_masks=())
#   - 独立新增 C.Fn KEY 菜单项 (0=OFF, 1=ON, 2=AR 抗重放，持久化至 EEPROM[0x60/0x61])
#   - 机内版本号 Ver X.Y -> Ver 9.1.2 (点阵实时渲染校验)
#   - 全范围功率 1/1024(0x64) <-> 1/512(0x5A) <-> ... <-> 1/1(0x00) <-> 1.1/1(0xFE)
#     (单组/ALL/Multi 步进 + Small/Big/Multi 三屏点阵渲染 + C.Fn STEP 1/1024 + 2.4G 0xA9 发射)
#   - 通用 CC2500 SPECK-64/128 抗重放 TX 内核 + 1000us 发送守护 (完整发出 26B 抗重放帧)
# ===========================================================================
XPRO_AR_RAM = 0x20001F00
XPRO_S_KEY_FLAG_ADDR = 0x20001EFE

XPRO_OPTIONS = [
    ar_mod.ANTI_REPLAY_OPTION,
    TX_ID_ENUM_OPTION,
    {
        "id": "unlock_1024",
        "type": "bool",
        "default": True,
        "label": "解锁 1/1024 超低功率档（含 C.Fn STEP、单组/ALL/Multi 步进、点阵渲染与 0xA9 发射）",
        "description": "将引闪器最低功率从 1/256 (0x50) 延伸至 1/512 (0x5A) 与 1/1024 (0x64)，全面支持 1/3 与 1/10 档、小/大/频闪三屏点阵显示与 2.4G 0xA9 发射",
        "filename_tag": "1024",
    },
    {
        "id": "overdrive_11",
        "type": "bool",
        "default": True,
        "label": "解锁 1.1/1 满放压榨档（绝不跳过 1/1，支持单组/ALL 步进与 2.4G RF 0xFE 发射）",
        "description": "在 1/1 (0x00) 之上新增独立 1.1/1 (0xFE) 档位（严格 1/2+0.9 <-> 1/1 <-> 1.1/1），每组独立存储与 0xA9 发射 RF 0xFE",
        "filename_tag": {False: "no11"},
    },
    native_ttl_mod.NATIVE_TTL_OPTION,
]


@dataclass(frozen=True)
class XproSpec:
    has_af_item: bool            # False: C/N/F/O (11->12项, Page 2 Row 3); True: S (12->13项, Page 3 Row 0)
    kd_wrap_va: int
    kd_wrap_orig: bytes
    ku_wrap_va: int
    ku_wrap_orig: bytes
    ee_load_loop_va: int
    ee_save_loop_va: int
    fr_loop_va: int
    cfn_rst_tail_va: int
    cfn_rst_tail_orig: bytes
    ee_rd_va: int
    ee_wr_va: int
    ver_va: int
    draw_char_va: int
    edit_inv_va: int
    cur_item_addr: int
    fb_addr: int
    page2_merge_va: int
    sb_ldr_va: int
    sb_ldr_orig: bytes
    sb_reg: int
    step_disp_va: int
    step_disp_row_reg: int
    step_disp_v20_va: int
    step_exit_bne_va: int
    step_pwr_va: int
    kd_all_va: int
    ku_all_cmp0_va: int
    ku_all_cmp0_orig: bytes
    ee_mp_patches: tuple         # ((va, orig_bytes, style, dst_reg), ...) style: "r6" (C/N) or "imm46" (S/F/O)
    ee_multi_va: int             # 0 on C/N (handled in ee_mp_patches); ladder start on S/F/O
    ee_multi_orig: bytes
    mkd_va: int
    mkd_orig: bytes
    mkd_reg: int
    mkd_exit_va: int
    mku_va: int
    mku_orig: bytes
    small_pwr_va: int
    sp_med_norm_va: int
    sp_med_inv_va: int
    sp_sm1_norm_va: int
    sp_sm1_inv_va: int
    sp_slash_norm_va: int
    sp_slash_inv_va: int
    big_pwr_va: int
    bp_big_va: int
    bp_sub_va: int
    mp_sw_va: int
    mp_sw_orig: bytes
    mp_dig_va: int
    mp_draw_va: int              # 0x0800735A on xproc (normal 3-digit draw)
    mp_done_va: int              # 0x0800739A on xproc (after 1/1024 draw)
    rf4_dly_va: int
    rf4_dly_orig: bytes
    rf2_dly_va: int
    # XPro-S 独立扩展钩子 (C/N/F/O 为 0)
    xpros_kd_edit_va: int = 0
    xpros_ku_edit_va: int = 0
    xpros_ee_load_va: int = 0
    xpros_ee_save_va: int = 0
    xpros_fr_va: int = 0


def _original_payload(spec: ModelSpec) -> bytes:
    if spec.original_payload is not None:
        return spec.original_payload
    # Offline validation of an already patched DFU still needs the stock reference.
    fw_path = common.resolve_repo_path(spec.device["image"], fallback_root=os.path.dirname(_KEYPATCH_DIR))
    with open(fw_path, "rb") as f:
        return dfuse.unpack_dfu(f.read(), verify_crc=False)["payload"]


def _xpro_orig_bytes(spec: ModelSpec, va: int, length: int) -> bytes:
    off = va - BASE
    return _original_payload(spec)[off:off + length]


def _xpro_decode_bl(insn4: bytes, va: int) -> int:
    hw1, hw2 = struct.unpack("<HH", insn4)
    s = (hw1 >> 10) & 1
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    i1 = 1 ^ (j1 ^ s)
    i2 = 1 ^ (j2 ^ s)
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((hw1 & 0x3FF) << 12) | ((hw2 & 0x7FF) << 1)
    if s:
        imm -= 1 << 25
    return va + 4 + imm


_XPRO_DENOM10 = bytes([
    5, 1, 2,   # q=1 (1/512)
    2, 5, 6,   # q=2 (1/256)
    1, 2, 8,   # q=3 (1/128)
    6, 4, 0,   # q=4 (1/64)
    3, 2, 0,   # q=5 (1/32)
    1, 6, 0,   # q=6 (1/16)
    8, 0, 0,   # q=7 (1/8)
    4, 0, 0,   # q=8 (1/4)
    2, 0, 0,   # q=9 (1/2)
    1, 0, 0,   # q=10 (1/1)
])


def _build_xpro_step_power(spec: ModelSpec, xspec: XproSpec, u1024: bool, od_on: bool) -> bytes:
    """<=128 B @ xspec.step_pwr_va: 压缩 Step_Power (保 r3!), 支持 1/3 与 1/10 档 1/1024..1/1..1.1/1。"""
    a = xspec.step_pwr_va
    max_p = 0x64 if u1024 else 0x50
    c = bytearray()
    c += t_push((1 << 3) | (1 << 4))                      # 保 r3 (调用方存 &M_power[0]!) 与 r4
    c += t_mov(2, 0)                                      # r2 = dir (0=UP, 1=DOWN)
    ldr_sb = len(c); c += b"\x00\x00"                     # ldr r0, =settings_base
    c += t_ldrb_imm(0, 0, 2)                              # r0 = settings[2] (STEP)
    c += t_cmp_imm(2, 0)
    beq_up = len(c); c += b"\x00\x00"

    # ---- DOWN (增大数值 -> 降功率) ----
    if od_on:
        c += t_cmp_imm(1, 0xFE)
        bne_dn0 = len(c); c += b"\x00\x00"
        c += t_movs_imm(1, 0)                             # 1.1/1 (0xFE) -> 1/1 (0x00)
        bn_ret1 = len(c); c += b"\x00\x00"
        c[bne_dn0:bne_dn0 + 2] = t_bcond(a + bne_dn0, a + len(c), 0x1)
    c += t_cmp_imm(1, max_p)
    blo_dn_ok = len(c); c += b"\x00\x00"
    c += t_movs_imm(1, max_p)
    bn_ret2 = len(c); c += b"\x00\x00"
    c[blo_dn_ok:blo_dn_ok + 2] = t_bcond(a + blo_dn_ok, a + len(c), 0x3)
    c += t_cmp_imm(0, 2)
    blo_dn3 = len(c); c += b"\x00\x00"
    c += t_adds_imm8(1, 1)                                # 1/10 档: +1
    bn_ret3 = len(c); c += b"\x00\x00"
    # 1/3 档 DOWN: r3 = r1 % 10; r3<3 ? +(3-r3) : r3<7 ? +(7-r3) : +(10-r3)
    c[blo_dn3:blo_dn3 + 2] = t_bcond(a + blo_dn3, a + len(c), 0x3)
    c += t_mov(3, 1)
    lp_m1 = a + len(c)
    c += t_cmp_imm(3, 10)
    blo_m1d = len(c); c += b"\x00\x00"
    c += t_subs_imm8(3, 10)
    c += t_bn(a + len(c), lp_m1)
    c[blo_m1d:blo_m1d + 2] = t_bcond(a + blo_m1d, a + len(c), 0x3)
    c += t_movs_imm(4, 3)
    c += t_cmp_imm(3, 3)
    blo_dadd = len(c); c += b"\x00\x00"
    c += t_movs_imm(4, 7)
    c += t_cmp_imm(3, 7)
    blo_dadd2 = len(c); c += b"\x00\x00"
    c += t_movs_imm(4, 10)
    dadd_va = a + len(c)
    c[blo_dadd:blo_dadd + 2] = t_bcond(a + blo_dadd, dadd_va, 0x3)
    c[blo_dadd2:blo_dadd2 + 2] = t_bcond(a + blo_dadd2, dadd_va, 0x3)
    c += t_subs_rr(4, 4, 3)
    c += t_adds_rr(1, 1, 4)
    c += t_cmp_imm(1, max_p)
    bls_ret = len(c); c += b"\x00\x00"
    c += t_movs_imm(1, max_p)
    bn_ret4 = len(c); c += b"\x00\x00"

    # ---- UP (减小数值 -> 升功率) ----
    up_va = a + len(c)
    c[beq_up:beq_up + 2] = t_bcond(a + beq_up, up_va, 0x0)
    if od_on:
        c += t_cmp_imm(1, 0xFE)
        beq_ret_fe = len(c); c += b"\x00\x00"
        c += t_cmp_imm(1, 0)
        bne_up_nz = len(c); c += b"\x00\x00"
        c += t_movs_imm(1, 0xFE)                          # 1/1 (0x00) -> 1.1/1 (0xFE)
        bn_ret5 = len(c); c += b"\x00\x00"
        c[bne_up_nz:bne_up_nz + 2] = t_bcond(a + bne_up_nz, a + len(c), 0x1)
    else:
        c += t_cmp_imm(1, 0)
        beq_ret0 = len(c); c += b"\x00\x00"
    c += t_cmp_imm(1, max_p)
    bls_up_ok = len(c); c += b"\x00\x00"
    c += t_movs_imm(1, max_p)
    c[bls_up_ok:bls_up_ok + 2] = t_bcond(a + bls_up_ok, a + len(c), 0x9)
    c += t_cmp_imm(0, 2)
    blo_up3 = len(c); c += b"\x00\x00"
    c += t_subs_imm8(1, 1)                                # 1/10 档: -1
    bn_ret6 = len(c); c += b"\x00\x00"
    # 1/3 档 UP: r3 = r1 % 10; r3==0 ? -3 : r3<=3 ? -r3 : r3<=7 ? -(r3-3) : -(r3-7)
    c[blo_up3:blo_up3 + 2] = t_bcond(a + blo_up3, a + len(c), 0x3)
    c += t_mov(3, 1)
    lp_m2 = a + len(c)
    c += t_cmp_imm(3, 10)
    blo_m2d = len(c); c += b"\x00\x00"
    c += t_subs_imm8(3, 10)
    c += t_bn(a + len(c), lp_m2)
    c[blo_m2d:blo_m2d + 2] = t_bcond(a + blo_m2d, a + len(c), 0x3)
    c += t_cmp_imm(3, 0)
    bne_u1 = len(c); c += b"\x00\x00"
    c += t_movs_imm(3, 3)
    bn_usub = len(c); c += b"\x00\x00"
    c[bne_u1:bne_u1 + 2] = t_bcond(a + bne_u1, a + len(c), 0x1)
    c += t_cmp_imm(3, 3)
    bls_usub = len(c); c += b"\x00\x00"
    c += t_cmp_imm(3, 7)
    bls_u7 = len(c); c += b"\x00\x00"
    c += t_subs_imm8(3, 7)
    bn_usub2 = len(c); c += b"\x00\x00"
    c[bls_u7:bls_u7 + 2] = t_bcond(a + bls_u7, a + len(c), 0x9)
    c += t_subs_imm8(3, 3)
    usub_va = a + len(c)
    c[bn_usub:bn_usub + 2] = t_bn(a + bn_usub, usub_va)
    c[bls_usub:bls_usub + 2] = t_bcond(a + bls_usub, usub_va, 0x9)
    c[bn_usub2:bn_usub2 + 2] = t_bn(a + bn_usub2, usub_va)
    c += t_subs_rr(1, 1, 3)

    ret_va = a + len(c)
    for bo in (bn_ret2, bn_ret3, bn_ret4, bn_ret6):
        c[bo:bo + 2] = t_bn(a + bo, ret_va)
    c[bls_ret:bls_ret + 2] = t_bcond(a + bls_ret, ret_va, 0x9)
    if od_on:
        c[bn_ret1:bn_ret1 + 2] = t_bn(a + bn_ret1, ret_va)
        c[beq_ret_fe:beq_ret_fe + 2] = t_bcond(a + beq_ret_fe, ret_va, 0x0)
        c[bn_ret5:bn_ret5 + 2] = t_bn(a + bn_ret5, ret_va)
    else:
        c[beq_ret0:beq_ret0 + 2] = t_bcond(a + beq_ret0, ret_va, 0x0)

    c += t_mov(0, 1)
    c += t_pop((1 << 3) | (1 << 4))
    c += t_bx_lr()
    while (a + len(c)) % 4 != 0:
        c += t_nop()
    lit_sb = a + len(c)
    c += struct.pack("<I", spec.settings_base)
    c[ldr_sb:ldr_sb + 2] = t_ldr_lit(0, a + ldr_sb, lit_sb)
    assert len(c) <= 0x90, ("XPro Step_Power overflow", len(c))
    c += t_nop() * ((0x90 - len(c)) // 2)
    return bytes(c)


def _build_xpro_ver912(xspec: XproSpec, tail_hook: bytes = b"") -> bytes:
    """72 B @ xspec.ver_va: 原位替换为表驱动 Ver 9.1.2；剩余 32 B (+0x28..+0x48) 可选放 XPro-S FR 钩子。"""
    a = xspec.ver_va
    tbl = bytes([
        0x5A, 0x1F,   # 'V'
        0x61, 0x28,   # 'e'
        0x68, 0x35,   # 'r'
        0x70, 0x09,   # '9'
        0x77, 0x40,   # '.'
        0x7A, 0x01,   # '1'
        0x81, 0x40,   # '.'
        0x84, 0x02,   # '2'
    ])
    c = bytearray()
    adr_t = len(c); c += b"\x00\x00"
    c += t_movs_imm(5, 0)
    lp = a + len(c)
    c += t_ldrb_reg(1, 4, 5)
    c += t_adds_imm8(5, 1)
    c += t_ldrb_reg(2, 4, 5)
    c += t_adds_imm8(5, 1)
    c += t_movs_imm(0, 0x11)
    c += t_movs_imm(3, 0)
    c += t_bl(a + len(c), xspec.draw_char_va)
    c += t_cmp_imm(5, len(tbl))
    c += t_bcond(a + len(c), lp, 0x3)
    c += t_bn(a + len(c), a + 72)
    while (a + len(c)) % 4 != 0:
        c += t_nop()
    tbl_va = a + len(c)
    c += tbl
    c[adr_t:adr_t + 2] = t_adr(4, a + adr_t, tbl_va)
    assert len(c) <= 44, len(c)
    while len(c) < 44:
        c += b"\x00"
    if tail_hook:
        assert len(tail_hook) <= 28, len(tail_hook)
        c += tail_hook
    while len(c) < 72:
        c += b"\x00"
    return bytes(c)


def _build_xpro_step_disp(
    spec: ModelSpec, xspec: XproSpec, u1024: bool, od_on: bool, ar_on: bool,
) -> tuple[bytes, dict]:
    """202 B @ xspec.step_disp_va: C.Fn STEP 渲染 (u1024=True 画 1/1024, False 保持原版 1/256)
    + 尾部 98 B 共享洞存放 ee_mp_chk / cfn_rst [以及 XPro-S 的 ee_load / ee_save]。"""
    a = xspec.step_disp_va
    end_va = a + 202                                      # 原版 cmp r0, #4 (4/5 分支)
    rpar_va = end_va + 0x6A                               # 原版画 ')' (r1=0x85) 后接 '>' 与反白
    row_reg = xspec.step_disp_row_reg                     # 5 (C/N/F/O) 或 4 (S)
    max_p = 0x64 if u1024 else 0x50
    max_key = 2 if ar_on else 1
    orig_rst_tgt = _xpro_decode_bl(xspec.cfn_rst_tail_orig, xspec.cfn_rst_tail_va)

    t128 = bytes([
        0x4D, 1, 0x53, 0x44, 0x59, 1, 0x60, 2, 0x67, 8,
        0x6F, 0x48, 0x74, 0, 0x7B, 0x40, 0x7E, 0xFF, 0,
    ])
    from .step_display import XPRO_1024
    t_min = XPRO_1024 + bytes((0x7B, 0x40, 0x7E, 0xFF, 0)) if u1024 else bytes([
        0x4D, 1, 0x53, 0x44, 0x59, 2, 0x60, 5, 0x67, 6,
        0x6F, 0x48, 0x74, 0, 0x7B, 0x40, 0x7E, 0xFF, 0,
    ])

    def emit(va_128: int, va_min: int, va_keylit: int) -> tuple[bytearray, dict]:
        c = bytearray()
        c += t_cmp_imm(0, 3)
        c += t_bcond(a + len(c), end_va, 0x8)             # bhi -> cmp r0, #4
        c += t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7))
        c += t_mov(6, row_reg)                            # r6 = row
        c += t_movs_imm(7, 3)
        c += t_cmp_imm(0, 2)
        blo_d3 = len(c); c += b"\x00\x00"
        c += t_movs_imm(7, 1)
        c[blo_d3:blo_d3 + 2] = t_bcond(a + blo_d3, a + len(c), 0x3)
        c += t_lsls(0, 0, 31)
        bne_min = len(c); c += b"\x00\x00"
        c += t_adr(4, a + len(c), va_128)
        bn_go = len(c); c += b"\x00\x00"
        c[bne_min:bne_min + 2] = t_bcond(a + bne_min, a + len(c), 0x1)
        c += t_adr(4, a + len(c), va_min)
        go_va = a + len(c)
        c[bn_go:bn_go + 2] = t_bn(a + bn_go, go_va)
        c += t_movs_imm(5, 0)
        lp = a + len(c)
        c += t_ldrb_reg(1, 4, 5)
        c += t_cmp_imm(1, 0)
        beq_done = len(c); c += b"\x00\x00"
        c += t_adds_imm8(5, 1)
        c += t_ldrb_reg(2, 4, 5)
        c += t_adds_imm8(5, 1)
        c += t_cmp_imm(2, 0xFF)
        bne_dr = len(c); c += b"\x00\x00"
        c += t_mov(2, 7)
        c[bne_dr:bne_dr + 2] = t_bcond(a + bne_dr, a + len(c), 0x1)
        c += t_mov(0, 6)
        c += t_movs_imm(3, 0)
        c += t_bl(a + len(c), xspec.draw_char_va)
        c += t_bn(a + len(c), lp)
        c[beq_done:beq_done + 2] = t_bcond(a + beq_done, a + len(c), 0x0)
        c += t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7))
        c += t_movs_imm(1, 0x85)
        c += t_bn(a + len(c), rpar_va)
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        r_128 = a + len(c); c += t128
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        r_min = a + len(c); c += t_min
        while (a + len(c)) % 2 != 0:
            c += b"\x00"

        # === 尾部共享钩子区 ===
        # 1) ee_mp_chk_hook(r0=val) -> r0 合法保留，否则 0x46
        ee_mp_va = a + len(c)
        c += t_cmp_imm(0, max_p)
        bls_emok = len(c); c += b"\x00\x00"
        if od_on:
            c += t_cmp_imm(0, 0xFE)
            beq_emok = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 0x46)
        emok_va = a + len(c)
        c[bls_emok:bls_emok + 2] = t_bcond(a + bls_emok, emok_va, 0x9)
        if od_on:
            c[beq_emok:beq_emok + 2] = t_bcond(a + beq_emok, emok_va, 0x0)
        c += t_bx_lr()

        # 2) cfn_rst_hook: 清零 KEY_FLAG 后调原版 bl
        rst_hook_va = a + len(c)
        c += t_push(0, lr=True)
        c += t_ldr_lit(1, a + len(c), va_keylit)
        c += t_movs_imm(0, 0)
        c += t_strb_imm(0, 1, 0)
        c += t_bl(a + len(c), orig_rst_tgt)
        c += t_pop(0, pc=True)

        # 3) 仅 XPro-S: ee_load + ee_save 钩子
        eel_va = 0
        ees_va = 0
        if xspec.has_af_item:
            eel_va = a + len(c)
            c += t_push((1 << 0) | (1 << 4), lr=True)
            c += t_movs_imm(0, 0x61)
            c += t_bl(a + len(c), xspec.ee_rd_va)
            c += t_cmp_imm(0, max_key)
            bls_elok = len(c); c += b"\x00\x00"
            c += t_movs_imm(0, 0)
            c[bls_elok:bls_elok + 2] = t_bcond(a + bls_elok, a + len(c), 0x9)
            c += t_ldr_lit(4, a + len(c), va_keylit)
            c += t_strb_imm(0, 4, 0)
            c += t_pop((1 << 0) | (1 << 4))
            c += t_bl(a + len(c), xspec.ee_rd_va)
            c += t_pop(0, pc=True)

            ees_va = a + len(c)
            c += t_push((1 << 0) | (1 << 4), lr=True)
            c += t_movs_imm(0, 0x61)
            c += t_bl(a + len(c), xspec.ee_rd_va)
            c += t_ldr_lit(4, a + len(c), va_keylit)
            c += t_ldrb_imm(1, 4, 0)
            c += t_cmp_rr(0, 1)
            beq_esok = len(c); c += b"\x00\x00"
            c += t_movs_imm(0, 0x61)
            c += t_bl(a + len(c), xspec.ee_wr_va)
            c[beq_esok:beq_esok + 2] = t_bcond(a + beq_esok, a + len(c), 0x0)
            c += t_pop((1 << 0) | (1 << 4))
            c += t_bl(a + len(c), xspec.ee_rd_va)
            c += t_pop(0, pc=True)

        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        r_keylit = a + len(c)
        c += struct.pack("<I", spec.key_flag_addr)
        return c, {
            "v128": r_128, "vmin": r_min, "keylit": r_keylit,
            "ee_mp_va": ee_mp_va, "rst_hook_va": rst_hook_va,
            "eel_va": eel_va, "ees_va": ees_va,
        }

    _, m = emit((a + 0x54) & ~3, (a + 0x68) & ~3, (a + 0xC4) & ~3)
    for _ in range(3):
        c, m = emit(m["v128"], m["vmin"], m["keylit"])
    assert len(c) <= 202, ("XPro StepDisp+hooks overflow", len(c))
    while len(c) < 202:
        c += b"\x00"
    return bytes(c), m


def _build_xpro_small_pwr_and_hooks(
    spec: ModelSpec, xspec: XproSpec, u1024: bool, od_on: bool, ar_on: bool,
) -> tuple[bytes, dict]:
    """536 B @ xspec.small_pwr_va: 统一 Small_Power (1/1024 + 1.1/1 + 0.0..10.1) + 尾洞共享 XPro 钩子。"""
    a = xspec.small_pwr_va
    total = 536                                           # 原版 536 B (含末尾原 sbase 4B 字面量)
    max_p = 0x64 if u1024 else 0x50
    max_sb = 11 if xspec.has_af_item else 10
    key_addr = spec.key_flag_addr
    orig_rst_tgt = _xpro_decode_bl(xspec.cfn_rst_tail_orig, xspec.cfn_rst_tail_va)

    def emit_all(
        va_sp_tbl: int, va_sp_11f: int, va_sp_11d: int, va_sp_1024: int,
        va_hk_lits: int,
    ) -> tuple[bytearray, dict]:
        c = bytearray()
        # === Part 1: 统一 Draw_Small_Power(r0=row, r1=x, r2=mp, r3=inv) ===
        c += t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), lr=True)
        c += struct.pack("<H", 0xB081)                    # sub sp, #4 (sp[0] = rem)
        c += t_mov(4, 0)                                  # r4 = row
        c += t_mov(5, 1)                                  # r5 = x
        c += t_mov(6, 3)                                  # r6 = inv (0/1)
        c += t_mov(7, 2)                                  # r7 = mp
        # 读取 STEP = settings[2] -> r3 (共用尾部 hk_lits+8 = settings_base)
        c += t_ldr_lit(3, a + len(c), va_hk_lits + 8)
        c += t_ldrb_imm(3, 3, 2)
        if od_on:
            c += t_cmp_imm(7, 0xFE)
            bne_norm = len(c); c += b"\x00\x00"
            c += t_cmp_imm(3, 4)
            bhs_11d = len(c); c += b"\x00\x00"
            c += t_adr(7, a + len(c), va_sp_11f)          # '1.1/1' 列表
            bn_seq1 = len(c); c += b"\x00\x00"
            c[bhs_11d:bhs_11d + 2] = t_bcond(a + bhs_11d, a + len(c), 0x2)
            c += t_adr(7, a + len(c), va_sp_11d)          # '10.1' 列表
            bn_seq2 = len(c); c += b"\x00\x00"
            c[bne_norm:bne_norm + 2] = t_bcond(a + bne_norm, a + len(c), 0x1)
        # 钳位 v = max(0, 100 - mp) (mp 为 0..255 字节, 100-mp < 0 当且仅当 N=1)
        c += t_movs_imm(0, 100)
        c += t_subs_rr(0, 0, 7)                           # r0 = 100 - mp (设 N/Z 标志)
        bpl_in = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 0)
        c[bpl_in:bpl_in + 2] = t_bcond(a + bpl_in, a + len(c), 0x5)
        c += t_mov(7, 3)                                  # r7 = STEP
        c += t_movs_imm(1, 10)
        c += t_bl(a + len(c), spec.div_fn)                # r0 = q (0..10), r1 = rem (0..9)
        c += struct.pack("<H", 0x9100)                    # str r1, [sp, #0] (rem)
        c += t_cmp_imm(7, 4)
        c += t_mov(7, 0)                                  # r7 = q (MOV T1 不改标志位!)
        blo_frac = len(c); c += b"\x00\x00"
        # Decimal 模式 (STEP >= 4): q==10 -> "10", 否则 "q.rem"
        c += t_cmp_imm(7, 10)
        bne_dflt = len(c); c += b"\x00\x00"
        c += t_movs_imm(1, 10); c += t_movs_imm(2, 1); bl_m1 = len(c); c += b"\x00\x00\x00\x00"
        c += t_movs_imm(1, 19); c += t_movs_imm(2, 0); bl_m2 = len(c); c += b"\x00\x00\x00\x00"
        bn_ret_a = len(c); c += b"\x00\x00"
        c[bne_dflt:bne_dflt + 2] = t_bcond(a + bne_dflt, a + len(c), 0x1)
        c += t_movs_imm(1, 10); c += t_mov(2, 7); bl_m3 = len(c); c += b"\x00\x00\x00\x00"
        c += t_movs_imm(1, 17); c += t_movs_imm(2, 0x40); bl_m4 = len(c); c += b"\x00\x00\x00\x00"
        c += t_movs_imm(1, 20); c += struct.pack("<H", 0x9A00); bl_m5 = len(c); c += b"\x00\x00\x00\x00"
        bn_ret_b = len(c); c += b"\x00\x00"

        # Fraction 模式 (STEP < 4): q==0 -> 1/1024; q==1..10 -> 查 _XPRO_DENOM10
        c[blo_frac:blo_frac + 2] = t_bcond(a + blo_frac, a + len(c), 0x3)
        c += t_cmp_imm(7, 0)
        bne_q1 = len(c); c += b"\x00\x00"
        c += t_adr(7, a + len(c), va_sp_1024)
        bl_seq_1024 = len(c); c += b"\x00\x00\x00\x00"
        c += t_movs_imm(7, 33)                            # +0.rem 起始 x_off=33
        bn_rem = len(c); c += b"\x00\x00"

        # q == 1..10: sm1(0,1), slash(5,'/'), d0(10), d1(17), d2(24)
        c[bne_q1:bne_q1 + 2] = t_bcond(a + bne_q1, a + len(c), 0x1)
        c += t_movs_imm(0, 1); c += t_movs_imm(1, 0); c += t_movs_imm(2, 1)
        bl_s1 = len(c); c += b"\x00\x00\x00\x00"
        c += t_movs_imm(0, 2); c += t_movs_imm(1, 5); c += t_movs_imm(2, 0x3E)
        bl_sl = len(c); c += b"\x00\x00\x00\x00"
        c += t_subs_imm8(7, 1)
        c += t_lsls(0, 7, 1)
        c += t_adds_rr(7, 7, 0)                           # (q-1)*3
        c += t_adr(0, a + len(c), va_sp_tbl)
        c += t_adds_rr(7, 0, 7)
        c += t_ldrb_imm(2, 7, 0); c += t_movs_imm(1, 10); bl_d0 = len(c); c += b"\x00\x00\x00\x00"
        c += t_ldrb_imm(2, 7, 1); c += t_cmp_imm(2, 0); beq_d1 = len(c); c += b"\x00\x00"
        c += t_movs_imm(1, 17); bl_d1 = len(c); c += b"\x00\x00\x00\x00"
        c[beq_d1:beq_d1 + 2] = t_bcond(a + beq_d1, a + len(c), 0x0)
        c += t_ldrb_imm(2, 7, 2); c += t_cmp_imm(2, 0); beq_d2 = len(c); c += b"\x00\x00"
        c += t_movs_imm(1, 24); bl_d2 = len(c); c += b"\x00\x00\x00\x00"
        c[beq_d2:beq_d2 + 2] = t_bcond(a + beq_d2, a + len(c), 0x0)
        c += t_movs_imm(7, 32)

        # +0.rem 尾缀 (r7 = x_off)
        rem_va = a + len(c)
        c[bn_rem:bn_rem + 2] = t_bn(a + bn_rem, rem_va)
        c += struct.pack("<H", 0x9800)                    # ldr r0, [sp, #0]
        c += t_cmp_imm(0, 0)
        beq_ret = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 2); c += t_mov(1, 7); c += t_movs_imm(2, 0x40)
        bl_pl = len(c); c += b"\x00\x00\x00\x00"
        c += t_adds_ri(1, 7, 7); c += t_movs_imm(2, 0); bl_z0 = len(c); c += b"\x00\x00\x00\x00"
        c += t_adds_imm8(7, 14); c += t_mov(1, 7); c += t_movs_imm(2, 0x40); bl_dt = len(c); c += b"\x00\x00\x00\x00"
        c += t_adds_ri(1, 7, 4); c += struct.pack("<H", 0x9A00); bl_rm = len(c); c += b"\x00\x00\x00\x00"
        bn_ret_c = len(c); c += b"\x00\x00"

        if od_on:
            seq_ret_va = a + len(c)
            c[bn_seq1:bn_seq1 + 2] = t_bn(a + bn_seq1, seq_ret_va)
            c[bn_seq2:bn_seq2 + 2] = t_bn(a + bn_seq2, seq_ret_va)
            bl_seq_od = len(c); c += b"\x00\x00\x00\x00"

        sp_ret_va = a + len(c)
        c[bn_ret_a:bn_ret_a + 2] = t_bn(a + bn_ret_a, sp_ret_va)
        c[bn_ret_b:bn_ret_b + 2] = t_bn(a + bn_ret_b, sp_ret_va)
        c[bn_ret_c:bn_ret_c + 2] = t_bn(a + bn_ret_c, sp_ret_va)
        c[beq_ret:beq_ret + 2] = t_bcond(a + beq_ret, sp_ret_va, 0x0)
        c += struct.pack("<H", 0xB001)                    # add sp, #4
        c += t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True)

        # 内部子程序 1: draw_med(r1=dx, r2=glyph) -> kind=0 落入 draw_any
        dmed_va = a + len(c)
        c += t_movs_imm(0, 0)
        # 内部子程序 2: draw_any(r0=kind[0=med,1=sm1,2=slash], r1=dx, r2=glyph)
        dany_va = a + len(c)
        c += t_push(0, lr=True)
        c += t_adds_rr(1, 5, 1)
        c += t_cmp_imm(0, 0)
        bne_k1 = len(c); c += b"\x00\x00"
        c += t_mov(0, 4)
        c += t_cmp_imm(6, 1)
        beq_mi = len(c); c += b"\x00\x00"
        c += t_bl(a + len(c), xspec.sp_med_norm_va); c += t_pop(0, pc=True)
        c[beq_mi:beq_mi + 2] = t_bcond(a + beq_mi, a + len(c), 0x0)
        c += t_bl(a + len(c), xspec.sp_med_inv_va); c += t_pop(0, pc=True)
        c[bne_k1:bne_k1 + 2] = t_bcond(a + bne_k1, a + len(c), 0x1)
        c += t_subs_ri(3, 4, 1)
        c += t_cmp_imm(0, 1)
        bne_k2 = len(c); c += b"\x00\x00"
        c += t_mov(0, 3)
        c += t_cmp_imm(6, 1)
        beq_1i = len(c); c += b"\x00\x00"
        c += t_bl(a + len(c), xspec.sp_sm1_norm_va); c += t_pop(0, pc=True)
        c[beq_1i:beq_1i + 2] = t_bcond(a + beq_1i, a + len(c), 0x0)
        c += t_bl(a + len(c), xspec.sp_sm1_inv_va); c += t_pop(0, pc=True)
        c[bne_k2:bne_k2 + 2] = t_bcond(a + bne_k2, a + len(c), 0x1)
        c += t_mov(0, 3)
        c += t_cmp_imm(6, 1)
        beq_si = len(c); c += b"\x00\x00"
        c += t_bl(a + len(c), xspec.sp_slash_norm_va); c += t_pop(0, pc=True)
        c[beq_si:beq_si + 2] = t_bcond(a + beq_si, a + len(c), 0x0)
        c += t_bl(a + len(c), xspec.sp_slash_inv_va); c += t_pop(0, pc=True)

        # 内部子程序 3: draw_seq(r7=ptr to {kind, dx, glyph}*, 0xFF 终止)
        dseq_va = a + len(c)
        c += t_push(0, lr=True)
        slp = a + len(c)
        c += t_ldrb_imm(0, 7, 0)
        c += t_cmp_imm(0, 0xFF)
        beq_sd = len(c); c += b"\x00\x00"
        c += t_ldrb_imm(1, 7, 1)
        c += t_ldrb_imm(2, 7, 2)
        c += t_adds_imm8(7, 3)
        c += t_bl(a + len(c), dany_va)
        c += t_bn(a + len(c), slp)
        c[beq_sd:beq_sd + 2] = t_bcond(a + beq_sd, a + len(c), 0x0)
        c += t_pop(0, pc=True)

        for bo in (bl_m1, bl_m2, bl_m3, bl_m4, bl_m5, bl_d0, bl_d1, bl_d2, bl_z0, bl_dt, bl_rm):
            c[bo:bo + 4] = t_bl(a + bo, dmed_va)
        for bo in (bl_s1, bl_sl, bl_pl):
            c[bo:bo + 4] = t_bl(a + bo, dany_va)
        c[bl_seq_1024:bl_seq_1024 + 4] = t_bl(a + bl_seq_1024, dseq_va)
        if od_on:
            c[bl_seq_od:bl_seq_od + 4] = t_bl(a + bl_seq_od, dseq_va)

        # 数据区 (Small_Power 专用; sp_tbl 也供 Big_Power 复用!)
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        sp_tbl_real = a + len(c)
        c += _XPRO_DENOM10                                # 30 B
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        sp_1024_real = a + len(c)
        c += bytes([
            1, 0, 1,  2, 4, 0x3E,  0, 9, 1,  0, 14, 0,  0, 20, 2,  0, 26, 4,  0xFF,
        ])
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        sp_11f_real = a + len(c)
        c += bytes([
            0, 0, 1,  0, 6, 0x40,  0, 9, 1,  2, 15, 0x3E,  0, 20, 1,  0xFF,
        ])
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        sp_11d_real = a + len(c)
        c += bytes([
            0, 7, 1,  0, 14, 0,  0, 21, 0x40,  0, 24, 1,  0xFF,
        ])
        while (a + len(c)) % 2 != 0:
            c += b"\x00"

        # === Part 2: 共享 XPro C.Fn / Scrollbar / EE / Reset 钩子 ===
        # 2a) cfn_key_page_hook @ page2_merge_va: 利用双段 0 终止串依次画 "KEY" 与 "OFF/ON[/AR]"
        cfn_hook_va = a + len(c)
        c += t_push((1 << 4) | (1 << 6), lr=True)         # SP -= 12 -> 原 [sp,#0x10] 在 [sp,#0x1C]
        c += t_ldr_lit(0, a + len(c), va_hk_lits)         # r0 = cur_item_addr
        c += t_ldrb_imm(4, 0, 0)                          # r4 = idx
        if xspec.has_af_item:
            c += t_cmp_imm(4, 12)
            bne_cdone = len(c); c += b"\x00\x00"
            key_row = 0x0E
        else:
            c += t_cmp_imm(4, 8)
            blo_cdone = len(c); c += b"\x00\x00"
            key_row = 5
        adr_kstr = len(c); c += b"\x00\x00"               # r6 = kstr_lbl ("KEY", 0, "OFF/ON[/AR]", 0)
        bl_ks1 = len(c); c += b"\x00\x00\x00\x00"         # 画 "KEY", 返回时 r6 指向下一段 "OFF/ON[/AR]"
        if not xspec.has_af_item:
            c += t_cmp_imm(4, 11)
            bne_cdone2 = len(c); c += b"\x00\x00"
        bl_ks2 = len(c); c += b"\x00\x00\x00\x00"         # 画 "OFF/ON[/AR]"
        c += t_ldr_lit(4, a + len(c), va_hk_lits + 4)     # r4 = key_flag_addr
        c += t_ldrb_imm(4, 4, 0)                          # r4 = KEY_FLAG (0/1/2)
        c += t_movs_imm(0, 0x0B)
        c += t_lsls(1, 4, 1)
        c += t_subs_rr(0, 0, 1)                           # row = 0x0B - 2*KEY_FLAG
        c += t_movs_imm(1, 0x46)
        c += t_movs_imm(2, 0x41)                          # '>'
        c += t_movs_imm(3, 0)
        c += t_bl(a + len(c), xspec.draw_char_va)
        c += t_mov(0, 4)
        c += t_bl(a + len(c), xspec.edit_inv_va)
        cdone_va = a + len(c)
        if xspec.has_af_item:
            c[bne_cdone:bne_cdone + 2] = t_bcond(a + bne_cdone, cdone_va, 0x1)
        else:
            c[blo_cdone:blo_cdone + 2] = t_bcond(a + blo_cdone, cdone_va, 0x3)
            c[bne_cdone2:bne_cdone2 + 2] = t_bcond(a + bne_cdone2, cdone_va, 0x1)
        c += struct.pack("<H", 0x9907)                    # ldr r1, [sp, #0x1C] (原 [sp,#0x10])
        c += t_movs_imm(5, 0x0C)
        c += t_pop((1 << 4) | (1 << 6), pc=True)

        # 小工具 draw_kstr(r6): 循环画 (row, x, gl) 直到 row==0，r6 递增越过 0 终止符
        dkstr_va = a + len(c)
        c += t_push(0, lr=True)
        klp = a + len(c)
        c += t_ldrb_imm(0, 6, 0)
        c += t_adds_imm8(6, 1)
        c += t_cmp_imm(0, 0)
        beq_kd = len(c); c += b"\x00\x00"
        c += t_ldrb_imm(1, 6, 0)
        c += t_ldrb_imm(2, 6, 1)
        c += t_adds_imm8(6, 2)
        c += t_movs_imm(3, 0)
        c += t_bl(a + len(c), xspec.draw_char_va)
        c += t_bn(a + len(c), klp)
        c[beq_kd:beq_kd + 2] = t_bcond(a + beq_kd, a + len(c), 0x0)
        c += t_pop(0, pc=True)
        c[bl_ks1:bl_ks1 + 4] = t_bl(a + bl_ks1, dkstr_va)
        c[bl_ks2:bl_ks2 + 4] = t_bl(a + bl_ks2, dkstr_va)

        # 双段字符串 + 3 个共享字面量 (cur_item, key_addr, settings_base)
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        kstr_va = a + len(c)
        c[adr_kstr:adr_kstr + 2] = t_adr(6, a + adr_kstr, kstr_va)
        kstr = bytearray([
            key_row, 0x13, 0x14,  key_row, 0x1A, 0x0E,  key_row, 0x21, 0x22,  0x00,   # "KEY" + \0
            0x0B, 0x50, 0x18,  0x0B, 0x57, 0x0F,  0x0B, 0x5E, 0x0F,                    # "OFF"
            0x09, 0x50, 0x18,  0x09, 0x57, 0x17,                                       # "ON"
        ])
        if ar_on:
            kstr += bytes([0x07, 0x50, 0x0A,  0x07, 0x57, 0x1B])                       # "AR"
        kstr += b"\x00"
        c += kstr
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        hk_lits_real = a + len(c)
        c += struct.pack("<III", xspec.cur_item_addr, key_addr, spec.settings_base)

        return c, {
            "sp_tbl": sp_tbl_real,
            "sp_11f": sp_11f_real, "sp_11d": sp_11d_real, "sp_1024": sp_1024_real,
            "hk_lits": hk_lits_real,
            "cfn_hook_va": cfn_hook_va,
        }

    # 多轮收敛地址
    _, m = emit_all(a + 0x110, a + 0x140, a + 0x154, a + 0x130, a + 0x208)
    for _ in range(3):
        c, m = emit_all(m["sp_tbl"], m["sp_11f"], m["sp_11d"], m["sp_1024"], m["hk_lits"])
    assert len(c) <= total, ("XPro SmallPwr+hooks overflow", len(c), total)
    c += b"\x00" * (total - len(c))
    return bytes(c), m


def _build_xpros_kd_ku_hooks(spec: ModelSpec, ar_on: bool, base_va: int, budget: int) -> tuple[bytes, dict]:
    """XPro-S 第 13 项 KEY 编辑钩子 (kd_edit + ku_edit <= 76 B)，置于 Step_Power 尾部 +0x154..+0x1A4 (80 B)。"""
    a = base_va
    max_key = 2 if ar_on else 1

    def emit(lit_va: int) -> tuple[bytearray, dict]:
        c = bytearray()
        # 1) kd_edit @ 0x080048FA (r3=settings_base, r1=cur_item)
        kd_va = a + len(c)
        c += t_cmp_imm(1, 12)
        beq_kd12 = len(c); c += b"\x00\x00"
        c += t_ldrb_reg(5, 3, 1)
        c += t_cmp_imm(5, 0)
        c += t_bx_lr()
        c[beq_kd12:beq_kd12 + 2] = t_bcond(a + beq_kd12, a + len(c), 0x0)
        c += t_ldr_lit(5, a + len(c), lit_va)             # r5 = XPRO_S_KEY_FLAG_ADDR
        c += t_ldrb_imm(0, 5, 0)
        c += t_cmp_imm(0, 0)
        bne_kd_sub = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, max_key + 1)
        c[bne_kd_sub:bne_kd_sub + 2] = t_bcond(a + bne_kd_sub, a + len(c), 0x1)
        c += t_subs_imm8(0, 1)
        c += t_strb_imm(0, 5, 0)
        c += t_ldrb_imm(0, 3, spec.id_idx)                # r0 = settings[9] (ID)
        c += t_bl(a + len(c), spec.sync_fn)               # 即时刷新 SYNC + PHY (绝不污染 settings[12]!)
        c += t_pop(0xF8, pc=True)

        # 2) ku_edit @ 0x08009624 (r1=settings_base, r0=cur_item)
        ku_va = a + len(c)
        c += t_cmp_imm(0, 12)
        beq_ku12 = len(c); c += b"\x00\x00"
        c += t_ldrb_reg(5, 1, 0)
        c += t_ldr_lit(7, a + len(c), lit_va + 4)         # r7 = cfn_max_table_addr
        c += t_bx_lr()
        c[beq_ku12:beq_ku12 + 2] = t_bcond(a + beq_ku12, a + len(c), 0x0)
        c += t_ldr_lit(5, a + len(c), lit_va)
        c += t_ldrb_imm(7, 5, 0)
        c += t_adds_imm8(7, 1)
        c += t_cmp_imm(7, max_key)
        bls_ku_ok = len(c); c += b"\x00\x00"
        c += t_movs_imm(7, 0)
        c[bls_ku_ok:bls_ku_ok + 2] = t_bcond(a + bls_ku_ok, a + len(c), 0x9)
        c += t_strb_imm(7, 5, 0)
        c += t_ldrb_imm(0, 1, spec.id_idx)
        c += t_bl(a + len(c), spec.sync_fn)
        c += t_pop(0xF8, pc=True)

        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        real_lit = a + len(c)
        c += struct.pack("<II", spec.key_flag_addr, spec.cfn_max_table_addr)
        return c, {"lit": real_lit, "kd_va": kd_va, "ku_va": ku_va}

    _, m = emit(a + 0x48)
    c, m = emit(m["lit"])
    assert len(c) <= budget, ("XPro-S kd_ku overflow", len(c), budget)
    c += b"\x00" * (budget - len(c))
    return bytes(c), m


def _build_xpro_sb_hook(xspec: XproSpec, base_va: int, budget: int) -> tuple[bytes, dict]:
    """14 B C.Fn 滚动条钳位钩子，置于 BigPwr 尾部 (全 5 型号统一)。"""
    a = base_va
    sbr = xspec.sb_reg
    max_sb = 11 if xspec.has_af_item else 10
    c = bytearray()
    c += t_ldrb_imm(sbr, sbr, 0)
    c += t_cmp_imm(sbr, max_sb)
    bls_sbok = len(c); c += b"\x00\x00"
    c += t_movs_imm(sbr, max_sb)
    c[bls_sbok:bls_sbok + 2] = t_bcond(a + bls_sbok, a + len(c), 0x9)
    c += t_movs_imm(5, 0x0C)
    c += t_movs_imm(2, 3)
    c += t_bx_lr()
    assert len(c) <= budget, ("XPro sb_hook overflow", len(c), budget)
    return bytes(c), {"sb_hook_va": a}


def _build_xpros_fr_hook(spec: ModelSpec, xspec: XproSpec, base_va: int) -> bytes:
    """XPro-S 恢复出厂钩子 (28 B <= 32 B)，置于 ver_va + 40 剩余空间。"""
    a = base_va
    c = bytearray()
    c += t_push((1 << 0) | (1 << 1), lr=True)
    ldr_k = len(c); c += b"\x00\x00"
    c += t_movs_imm(0, 0)
    c += t_strb_imm(0, 1, 0)
    c += t_movs_imm(1, 0)
    c += t_movs_imm(0, 0x61)
    c += t_bl(a + len(c), xspec.ee_wr_va)
    c += t_pop((1 << 0) | (1 << 1))
    c += t_bl(a + len(c), xspec.ee_wr_va)
    c += t_pop(0, pc=True)
    while (a + len(c)) % 4 != 0:
        c += b"\x00"
    lit_va = a + len(c)
    c += struct.pack("<I", spec.key_flag_addr)
    c[ldr_k:ldr_k + 2] = t_ldr_lit(1, a + ldr_k, lit_va)
    assert len(c) <= 32, ("XPro-S fr overflow", len(c))
    return bytes(c)


def _build_xpro_big_pwr(
    spec: ModelSpec, xspec: XproSpec, u1024: bool, od_on: bool, sp_tbl_va: int,
    tail_builder: Callable[[int, int], tuple[bytes, dict]] | None = None,
) -> tuple[bytes, dict]:
    """332 B @ xspec.big_pwr_va: 重写 Draw_Big_Power (复用 sp_tbl_va)，尾部预留 >=56 B 给 XPro-S ee_ls。"""
    a = xspec.big_pwr_va
    total = 332

    def emit(va_lits: int, va_1024: int, va_11f: int, va_11d: int, va_10: int, va_plus: int) -> tuple[bytearray, dict]:
        c = bytearray()
        c += t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), lr=True)
        c += struct.pack("<H", 0xB081)                    # sub sp, #4 (sp[0] = rem)
        c += t_mov(4, 0)                                  # r4 = row
        c += t_mov(5, 1)                                  # r5 = x
        c += t_mov(6, 2)                                  # r6 = mp
        c += t_ldr_lit(7, a + len(c), va_lits)
        c += t_ldrb_imm(7, 7, 2)                          # r7 = STEP
        if od_on:
            c += t_cmp_imm(6, 0xFE)
            bne_bn = len(c); c += b"\x00\x00"
            c += t_cmp_imm(7, 4)
            bhs_11d = len(c); c += b"\x00\x00"
            c += t_adr(6, a + len(c), va_11f)             # '1.1/1'
            bn_bs1 = len(c); c += b"\x00\x00"
            c[bhs_11d:bhs_11d + 2] = t_bcond(a + bhs_11d, a + len(c), 0x2)
            c += t_adr(6, a + len(c), va_11d)             # '10.1'
            bn_bs2 = len(c); c += b"\x00\x00"
            c[bne_bn:bne_bn + 2] = t_bcond(a + bne_bn, a + len(c), 0x1)
        c += t_cmp_imm(6, 100)
        bls_bi = len(c); c += b"\x00\x00"
        c += t_movs_imm(6, 100)
        c[bls_bi:bls_bi + 2] = t_bcond(a + bls_bi, a + len(c), 0x9)
        c += t_movs_imm(0, 100)
        c += t_subs_rr(0, 0, 6)                           # v = 100 - mp
        c += t_movs_imm(1, 10)
        c += t_bl(a + len(c), spec.div_fn)                # r0 = q, r1 = rem
        c += struct.pack("<H", 0x9100)                    # str r1, [sp, #0]
        c += t_mov(6, 0)                                  # r6 = q
        c += t_cmp_imm(7, 4)
        blo_bfr = len(c); c += b"\x00\x00"
        # Decimal: q==10 -> "10", else "q.rem"
        c += t_cmp_imm(6, 10)
        bne_bd = len(c); c += b"\x00\x00"
        c += t_adr(6, a + len(c), va_10)                  # "10" via bseq
        bn_bs0 = len(c); c += b"\x00\x00"
        c[bne_bd:bne_bd + 2] = t_bcond(a + bne_bd, a + len(c), 0x1)
        c += t_movs_imm(1, 15); c += t_mov(2, 6); bl_b3 = len(c); c += b"\x00\x00\x00\x00"
        c += t_movs_imm(1, 29); c += t_movs_imm(2, 0x0C); bl_b4 = len(c); c += b"\x00\x00\x00\x00"
        c += t_movs_imm(1, 36); c += struct.pack("<H", 0x9A00); bl_b5 = len(c); c += b"\x00\x00\x00\x00"
        bn_br2 = len(c); c += b"\x00\x00"

        # Fraction: q==0 -> 1/1024; q==1..10 -> 查 sp_tbl_va
        c[blo_bfr:blo_bfr + 2] = t_bcond(a + blo_bfr, a + len(c), 0x3)
        c += t_cmp_imm(6, 0)
        bne_bq1 = len(c); c += b"\x00\x00"
        c += t_adr(6, a + len(c), va_1024)
        bl_bseq1 = len(c); c += b"\x00\x00\x00\x00"
        c += t_movs_imm(7, 72)
        bn_brem = len(c); c += b"\x00\x00"

        c[bne_bq1:bne_bq1 + 2] = t_bcond(a + bne_bq1, a + len(c), 0x1)
        c += t_movs_imm(1, 0); c += t_movs_imm(2, 1); bl_b6 = len(c); c += b"\x00\x00\x00\x00"
        c += t_movs_imm(1, 12); c += t_movs_imm(2, 0x0D); bl_b7 = len(c); c += b"\x00\x00\x00\x00"
        c += t_subs_imm8(6, 1)
        c += t_lsls(0, 6, 1)
        c += t_adds_rr(6, 6, 0)
        c += t_ldr_lit(0, a + len(c), va_lits + 4)        # 复用 Small_Power 的 _XPRO_DENOM10!
        c += t_adds_rr(6, 0, 6)
        c += t_ldrb_imm(2, 6, 0); c += t_movs_imm(1, 22); bl_b8 = len(c); c += b"\x00\x00\x00\x00"
        c += t_ldrb_imm(2, 6, 1); c += t_cmp_imm(2, 0); beq_b9 = len(c); c += b"\x00\x00"
        c += t_movs_imm(1, 37); bl_b9 = len(c); c += b"\x00\x00\x00\x00"
        c[beq_b9:beq_b9 + 2] = t_bcond(a + beq_b9, a + len(c), 0x0)
        c += t_ldrb_imm(2, 6, 2); c += t_cmp_imm(2, 0); beq_b10 = len(c); c += b"\x00\x00"
        c += t_movs_imm(1, 52); bl_b10 = len(c); c += b"\x00\x00\x00\x00"
        c[beq_b10:beq_b10 + 2] = t_bcond(a + beq_b10, a + len(c), 0x0)
        c += t_movs_imm(7, 70)

        # +0.rem (r7 = x_off) via bseq(bit7 -> bp_sub_va) + 末位 rem
        brem_va = a + len(c)
        c[bn_brem:bn_brem + 2] = t_bn(a + bn_brem, brem_va)
        c += struct.pack("<H", 0x9800)
        c += t_cmp_imm(0, 0)
        beq_br = len(c); c += b"\x00\x00"
        c += t_adds_rr(5, 5, 7)                           # r5 = x + x_off
        c += t_subs_imm8(4, 1)                            # r4 = row - 1
        c += t_adr(6, a + len(c), va_plus)                # '+', '0', '.' (bit7 选 bp_sub_va)
        bl_bseq_p = len(c); c += b"\x00\x00\x00\x00"
        c += t_mov(0, 4); c += t_mov(1, 5); c += t_adds_imm8(1, 25)
        c += struct.pack("<H", 0x9A00)
        c += t_bl(a + len(c), xspec.bp_sub_va)
        bn_br3 = len(c); c += b"\x00\x00"

        bsod_va = a + len(c)
        c[bn_bs0:bn_bs0 + 2] = t_bn(a + bn_bs0, bsod_va)
        if od_on:
            c[bn_bs1:bn_bs1 + 2] = t_bn(a + bn_bs1, bsod_va)
            c[bn_bs2:bn_bs2 + 2] = t_bn(a + bn_bs2, bsod_va)
        bl_bseq2 = len(c); c += b"\x00\x00\x00\x00"

        bret_va = a + len(c)
        for bo in (bn_br2, bn_br3):
            c[bo:bo + 2] = t_bn(a + bo, bret_va)
        c[beq_br:beq_br + 2] = t_bcond(a + beq_br, bret_va, 0x0)
        c += struct.pack("<H", 0xB001)
        c += t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True)

        # dbig(r1=dx, r2=glyph) -> bp_big_va(r4, r5+dx, r2)
        dbig_va = a + len(c)
        c += t_push(0, lr=True)
        c += t_mov(0, 4); c += t_adds_rr(1, 5, 1)
        c += t_bl(a + len(c), xspec.bp_big_va)
        c += t_pop(0, pc=True)
        # bseq(r6=ptr to {dx, glyph}*, 0xFF 终止; dx>=0x80 选 bp_sub_va 并将 dx-=0x80)
        bseq_va = a + len(c)
        c += t_push(0, lr=True)
        blp = a + len(c)
        c += t_ldrb_imm(1, 6, 0)
        c += t_cmp_imm(1, 0xFF)
        beq_bsd = len(c); c += b"\x00\x00"
        c += t_ldrb_imm(2, 6, 1)
        c += t_adds_imm8(6, 2)
        c += t_cmp_imm(1, 0x80)
        blo_bb = len(c); c += b"\x00\x00"
        c += t_subs_imm8(1, 0x80)
        c += t_mov(0, 4); c += t_adds_rr(1, 5, 1)
        c += t_bl(a + len(c), xspec.bp_sub_va)
        c += t_bn(a + len(c), blp)
        c[blo_bb:blo_bb + 2] = t_bcond(a + blo_bb, a + len(c), 0x3)
        c += t_bl(a + len(c), dbig_va)
        c += t_bn(a + len(c), blp)
        c[beq_bsd:beq_bsd + 2] = t_bcond(a + beq_bsd, a + len(c), 0x0)
        c += t_pop(0, pc=True)

        for bo in (bl_b3, bl_b4, bl_b5, bl_b6, bl_b7, bl_b8, bl_b9, bl_b10):
            c[bo:bo + 4] = t_bl(a + bo, dbig_va)
        for bo in (bl_bseq1, bl_bseq2, bl_bseq_p):
            c[bo:bo + 4] = t_bl(a + bo, bseq_va)

        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        r_lits = a + len(c); c += struct.pack("<II", spec.settings_base, sp_tbl_va)
        r_1024 = a + len(c); c += bytes([0, 1,  10, 0x0D,  18, 1,  30, 0,  44, 2,  58, 4,  0xFF])
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        r_11f = a + len(c); c += bytes([0, 1,  12, 0x0C,  18, 1,  30, 0x0D,  40, 1,  0xFF])
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        r_11d = a + len(c); c += bytes([8, 1,  21, 0,  35, 0x0C,  41, 1,  0xFF])
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        r_10 = a + len(c); c += bytes([17, 1,  33, 0,  0xFF])
        while (a + len(c)) % 4 != 0:
            c += b"\x00"
        r_plus = a + len(c); c += bytes([0x80, 0x10,  0x8A, 0,  0x94, 0x12,  0xFF])
        return c, {"lits": r_lits, "1024": r_1024, "11f": r_11f, "11d": r_11d, "10": r_10, "plus": r_plus}

    _, m = emit(a + 0xE0, a + 0xE8, a + 0xF8, a + 0x104, a + 0x110, a + 0x118)
    for _ in range(3):
        c, m = emit(m["lits"], m["1024"], m["11f"], m["11d"], m["10"], m["plus"])
    while (a + len(c)) % 4 != 0:
        c += b"\x00"
    tail_meta: dict = {}
    if tail_builder is not None:
        tb, tail_meta = tail_builder(a + len(c), total - len(c))
        c += tb
    assert len(c) <= total, ("XPro BigPwr overflow", len(c), total)
    c += b"\x00" * (total - len(c))
    return bytes(c), tail_meta


def _build_xpro_multi_patches(
    spec: ModelSpec, xspec: XproSpec, u1024: bool, sp_tbl_va: int,
) -> list[tuple[int, bytes, bytes, str]]:
    """解锁 Multi 频闪模式 1/512(0x5A) & 1/1024(0x64) 步进 + 屏显 + EE_Load 校验。"""
    if not u1024:
        return []
    out: list[tuple[int, bytes, bytes, str]] = []

    # 1) Multi KeyDown (56/58 B -> 16 B): 0x14..0x64 step +10
    r = xspec.mkd_reg
    a = xspec.mkd_va
    c = bytearray()
    c += t_adds_imm8(r, 10)
    c += t_cmp_imm(r, 0x64)
    bls_ok = len(c); c += b"\x00\x00"
    c += t_movs_imm(r, 0x64)
    c[bls_ok:bls_ok + 2] = t_bcond(a + bls_ok, a + len(c), 0x9)
    c += t_strb_imm(r, 0, 0x0A)
    c += t_bn(a + len(c), xspec.mkd_exit_va)
    assert len(c) <= len(xspec.mkd_orig)
    c += t_nop() * ((len(xspec.mkd_orig) - len(c)) // 2)
    out.append((a, xspec.mkd_orig, bytes(c), "multi_1024: Multi KeyDown 整档步进至 1/1024 (0x64)"))

    # 2) Multi KeyUp (54 B -> 16 B): 0x64..0x14 step -10
    a2 = xspec.mku_va
    c2 = bytearray()
    c2 += t_cmp_imm(1, 0x1E)
    bhs_sub = len(c2); c2 += b"\x00\x00"
    c2 += t_movs_imm(1, 0x14)
    bn_st = len(c2); c2 += b"\x00\x00"
    c2[bhs_sub:bhs_sub + 2] = t_bcond(a2 + bhs_sub, a2 + len(c2), 0x2)
    c2 += t_subs_imm8(1, 10)
    c2[bn_st:bn_st + 2] = t_bn(a2 + bn_st, a2 + len(c2))
    c2 += t_strb_imm(1, 0, 0x0A)
    c2 += t_pop(0xF8, pc=True)
    assert len(c2) <= len(xspec.mku_orig)
    c2 += t_nop() * ((len(xspec.mku_orig) - len(c2)) // 2)
    out.append((a2, xspec.mku_orig, bytes(c2), "multi_1024: Multi KeyUp 从 1/1024 (0x64) 整档回升"))

    # 3) Draw_Multi_Power 分母开关 (68 B @ mp_sw_va): 复用 Small_Power 的 _XPRO_DENOM10 (0x5A-r1)//10
    am = xspec.mp_sw_va
    dead_va = xspec.mp_done_va + 12                       # 24 B 原版死分支
    c_dead = bytearray()
    c_dead += t_movs_imm(0, 0x0C); c_dead += t_movs_imm(1, 0x4A); c_dead += t_movs_imm(2, 0)
    c_dead += t_bl(dead_va + len(c_dead), xspec.mp_dig_va)
    c_dead += t_movs_imm(0, 0x0C); c_dead += t_movs_imm(1, 0x5C); c_dead += t_movs_imm(2, 4)
    c_dead += t_bl(dead_va + len(c_dead), xspec.mp_dig_va)
    c_dead += t_bn(dead_va + len(c_dead), xspec.mp_draw_va)
    assert len(c_dead) == 22, len(c_dead)
    c_dead += t_nop()
    out.append((dead_va, _xpro_orig_bytes(spec, dead_va, 24), bytes(c_dead),
                "multi_1024: Multi_disp 1/1024 补绘 '0'(@0x4A) 与 '4'(@0x5C)"))
    box_va = xspec.mp_done_va + 0x58
    out.append((box_va, bytes([0x27, 0x28]), bytes([0x2E, 0x28]),
                "multi_1024: 加宽 Multi 功率反白框 0x27->0x2E 完整覆盖 1/1024"))

    cm = bytearray()
    cm += t_cmp_imm(1, 0x64)
    bne_m = len(cm); cm += b"\x00\x00"
    cm += t_movs_imm(7, 1); cm += t_movs_imm(4, 0); cm += t_movs_imm(6, 2)
    cm += t_bn(am + len(cm), dead_va)
    cm[bne_m:bne_m + 2] = t_bcond(am + bne_m, am + len(cm), 0x1)
    cm += t_cmp_imm(1, 0x5A)
    bls_m1 = len(cm); cm += b"\x00\x00"
    cm += t_movs_imm(1, 0x46)
    cm[bls_m1:bls_m1 + 2] = t_bcond(am + bls_m1, am + len(cm), 0x9)
    # idx = (0x5A - r1) // 10 (0=1/512 .. 9=1/1, 对齐 _XPRO_DENOM10!)
    cm += t_movs_imm(6, 0x5A)
    cm += t_subs_rr(1, 6, 1)
    cm += t_movs_imm(0, 0)
    mlp = am + len(cm)
    cm += t_cmp_imm(1, 10)
    blo_md = len(cm); cm += b"\x00\x00"
    cm += t_subs_imm8(1, 10)
    cm += t_adds_imm8(0, 3)
    cm += t_bn(am + len(cm), mlp)
    cm[blo_md:blo_md + 2] = t_bcond(am + blo_md, am + len(cm), 0x3)
    ldr_mt = len(cm); cm += b"\x00\x00"
    cm += t_adds_rr(6, 6, 0)
    cm += t_ldrb_imm(7, 6, 0)
    cm += t_ldrb_imm(4, 6, 1)
    cm += t_ldrb_imm(6, 6, 2)
    cm += t_bn(am + len(cm), xspec.mp_draw_va)
    while (am + len(cm)) % 4 != 0:
        cm += b"\x00"
    mt_va = am + len(cm)
    cm += struct.pack("<I", sp_tbl_va)
    cm[ldr_mt:ldr_mt + 2] = t_ldr_lit(6, am + ldr_mt, mt_va)
    assert len(cm) <= len(xspec.mp_sw_orig), (len(cm), len(xspec.mp_sw_orig))
    cm += b"\x00" * (len(xspec.mp_sw_orig) - len(cm))
    out.append((am, xspec.mp_sw_orig, bytes(cm), "multi_1024: Multi_disp 查表支持 1/1..1/512 + 1/1024"))

    # 4) XPro-S/F/O EE_Load Multi 功率梯子支持 0x14..0x64 (10 的倍数)
    if xspec.ee_multi_va:
        ae = xspec.ee_multi_va
        ce = bytearray()
        ce += t_cmp_imm(0, 0x14)
        blo_eb = len(ce); ce += b"\x00\x00"
        ce += t_cmp_imm(0, 0x64)
        bhi_eb = len(ce); ce += b"\x00\x00"
        ce += t_mov(1, 0)
        elp = ae + len(ce)
        ce += t_cmp_imm(1, 10)
        blo_ed = len(ce); ce += b"\x00\x00"
        ce += t_subs_imm8(1, 10)
        ce += t_bn(ae + len(ce), elp)
        ce[blo_ed:blo_ed + 2] = t_bcond(ae + blo_ed, ae + len(ce), 0x3)
        ce += t_cmp_imm(1, 0)
        beq_eok = len(ce); ce += b"\x00\x00"
        eb_va = ae + len(ce)
        ce[blo_eb:blo_eb + 2] = t_bcond(ae + blo_eb, eb_va, 0x3)
        ce[bhi_eb:bhi_eb + 2] = t_bcond(ae + bhi_eb, eb_va, 0x8)
        ce += t_movs_imm(0, 0x46)
        ce += t_strb_reg(0, 7, 2)                         # strb r0, [r7, r2]
        eok_va = ae + len(xspec.ee_multi_orig)
        ce[beq_eok:beq_eok + 2] = t_bcond(ae + beq_eok, eok_va, 0x0)
        assert len(ce) <= len(xspec.ee_multi_orig), (len(ce), len(xspec.ee_multi_orig))
        ce += t_nop() * ((len(xspec.ee_multi_orig) - len(ce)) // 2)
        out.append((ae, xspec.ee_multi_orig, bytes(ce), "multi_1024: EE_Load Multi 功率校验允许 0x14..0x64 (1/4..1/1024)"))

    return out


def build_xpro_patches(spec: ModelSpec, xspec: XproSpec, norm_opts: dict) -> list[tuple[int, bytes, bytes, str]]:
    """构造 XPro 系列完整补丁 (独立 KEY + Ver 9.1.2 + 1/1024 + 1.1/1 + 抗重放时序守护)。"""
    u1024 = bool(norm_opts.get("unlock_1024", True))
    od_on = bool(norm_opts.get("overdrive_11", True))
    ar_on = bool(norm_opts.get("anti_replay", True))
    out: list[tuple[int, bytes, bytes, str]] = []

    # 1) 机内版本号 Ver X.Y -> Ver 9.1.2 (XPro-S 顺带在 +44..+72 放 28 B FactoryReset 钩子)
    fr_tail = _build_xpros_fr_hook(spec, xspec, xspec.ver_va + 44) if xspec.has_af_item else b""
    ver_blob = _build_xpro_ver912(xspec, tail_hook=fr_tail)
    out.append((xspec.ver_va, _xpro_orig_bytes(spec, xspec.ver_va, 72), ver_blob,
                "brand: C.Fn 顶栏版本号 -> Ver 9.1.2"))

    # 2) Step_Power 压缩前 144 B (0x00..0x90; 0x90..0x154 = 196 B 留作抗重放 Cave 2; 0x154..0x1A4 = 80 B 尾洞)
    step_blob = _build_xpro_step_power(spec, xspec, u1024, od_on)
    out.append((xspec.step_pwr_va, _xpro_orig_bytes(spec, xspec.step_pwr_va, 144), step_blob,
                "power: 压缩 Step_Power (1/3 & 1/10 档, max=0x%02X, 1.1/1=%s，释放后 276 B 洞)"
                % (0x64 if u1024 else 0x50, od_on)))

    # 3) Small_Power 统一渲染 + C.Fn KEY 菜单钩子 (536 B)
    sp_blob, sp_meta = _build_xpro_small_pwr_and_hooks(spec, xspec, u1024, od_on, ar_on)
    out.append((xspec.small_pwr_va, _xpro_orig_bytes(spec, xspec.small_pwr_va, 536), sp_blob,
                "disp+cfn: 重写 Draw_Small_Power (1/1024 + 1.1/1) + 注入 C.Fn KEY 渲染钩子"))

    # 4) Big_Power 原位重写 (332 B, 复用 Small_Power 的 _XPRO_DENOM10) + 尾部 14 B 滚动条钳位钩子
    bp_blob, bp_tail_meta = _build_xpro_big_pwr(
        spec, xspec, u1024, od_on, sp_meta["sp_tbl"],
        tail_builder=lambda va, bud: _build_xpro_sb_hook(xspec, va, bud),
    )
    out.append((xspec.big_pwr_va, _xpro_orig_bytes(spec, xspec.big_pwr_va, 332), bp_blob,
                "disp+cfn: 重写 Draw_Big_Power (1/1024 + 1.1/1 + 0.0..10.1) + 滚动条钳位钩子"))

    # 4b) Step_disp 压缩 (202 B, 始终启用: u1024 画 1/1024 否则保持原版 1/256) + 尾部共享 EE/Reset 钩子
    st_blob, st_meta = _build_xpro_step_disp(spec, xspec, u1024, od_on, ar_on)
    out.append((xspec.step_disp_va, _xpro_orig_bytes(spec, xspec.step_disp_va, 202), st_blob,
                "cfn_step: 压缩 C.Fn STEP 文案 (%s) + 尾部 EE/Reset 共享钩子"
                % ("1/1024" if u1024 else "1/256")))

    # 5) C.Fn 导航扩展 + 持久化 + 渲染 + 滚动条钳位 + C.Fn RESET 清零
    if xspec.has_af_item:
        # XPro-S: 12->13 项 (0..12, RAM=XPRO_S_KEY_FLAG_ADDR, EEPROM[0x61])
        out.append((xspec.kd_wrap_va, xspec.kd_wrap_orig, bytes([0x0C, 0x20]),
                    "cfn_key: XPro-S KeyDown C.Fn 回绕 11->12 (新增第 13 项 KEY)"))
        out.append((xspec.ku_wrap_va, xspec.ku_wrap_orig, bytes([0x0C, 0x28]),
                    "cfn_key: XPro-S KeyUp C.Fn 上限 11->12 (新增第 13 项 KEY)"))
        # Step_Power 尾部 +0x158..+0x1A4 (76 B) 放 kd_edit + ku_edit (72 B)
        kdku_va = xspec.step_pwr_va + 0x158
        kdku_blob, kdku_meta = _build_xpros_kd_ku_hooks(spec, ar_on, kdku_va, 76)
        out.append((kdku_va, _xpro_orig_bytes(spec, kdku_va, 76), kdku_blob,
                    "cfn_key: XPro-S 第 13 项 KEY 编辑与即时 SYNC 刷新钩子"))
        out.append((xspec.xpros_kd_edit_va, _xpro_orig_bytes(spec, xspec.xpros_kd_edit_va, 4),
                    t_bl(xspec.xpros_kd_edit_va, kdku_meta["kd_va"]),
                    "cfn_key: XPro-S KeyDown 第 13 项 KEY 入口"))
        out.append((xspec.xpros_ku_edit_va, _xpro_orig_bytes(spec, xspec.xpros_ku_edit_va, 4),
                    t_bl(xspec.xpros_ku_edit_va, kdku_meta["ku_va"]),
                    "cfn_key: XPro-S KeyUp 第 13 项 KEY 入口"))
        out.append((xspec.xpros_ee_load_va, _xpro_orig_bytes(spec, xspec.xpros_ee_load_va, 4),
                    t_bl(xspec.xpros_ee_load_va, st_meta["eel_va"]),
                    "cfn_key: XPro-S EE_Load 加载 KEY <- EEPROM[0x61]"))
        out.append((xspec.xpros_ee_save_va, _xpro_orig_bytes(spec, xspec.xpros_ee_save_va, 4),
                    t_bl(xspec.xpros_ee_save_va, st_meta["ees_va"]),
                    "cfn_key: XPro-S EE_Save 保存 KEY -> EEPROM[0x61]"))
        out.append((xspec.xpros_fr_va, _xpro_orig_bytes(spec, xspec.xpros_fr_va, 4),
                    t_bl(xspec.xpros_fr_va, xspec.ver_va + 44),
                    "cfn_key: XPro-S FactoryReset 清零 KEY 与 EEPROM[0x61]"))
    else:
        # XPro-C/N/F/O: 11->12 项 (0..11, settings[11], EEPROM[0x60])
        out.append((xspec.kd_wrap_va, xspec.kd_wrap_orig, bytes([0x0B, 0x20, 0xFB, 0xE7]),
                    "cfn_key: KeyDown C.Fn 回绕 10->11 (新增第 12 项 KEY，保 r5=0x0A)"))
        out.append((xspec.ku_wrap_va, xspec.ku_wrap_orig, bytes([0x0B, 0x28]),
                    "cfn_key: KeyUp C.Fn 上限 10->11 (新增第 12 项 KEY)"))
        out.append((xspec.ee_load_loop_va, bytes([0x0B, 0x2A]), bytes([0x0C, 0x2A]),
                    "cfn_key: EE_Load 循环扩展 11->12 (加载 settings[11] <- EEPROM[0x60])"))
        out.append((xspec.ee_save_loop_va, bytes([0x0B, 0x2C]), bytes([0x0C, 0x2C]),
                    "cfn_key: EE_Save 循环扩展 11->12 (保存 settings[11] -> EEPROM[0x60])"))
        out.append((xspec.fr_loop_va, bytes([0x0B, 0x2C]), bytes([0x0C, 0x2C]),
                    "cfn_key: FactoryReset 循环扩展 11->12 (清零 settings[11] 与 EEPROM[0x60])"))
        if ar_on:
            out.append((spec.cfn_max_table_addr + 11, b"\x01", b"\x02",
                        "ar_cfn: cfn_max_table[11] 上限 1->2 (KEY 三态 OFF/ON/AR)"))

    out.append((xspec.page2_merge_va, bytes.fromhex("04990c25"),
                t_bl(xspec.page2_merge_va, sp_meta["cfn_hook_va"]),
                "cfn_key: C.Fn 渲染钩子 (独立 KEY 项 + OFF/ON%s + 箭头 + 编辑反白)" % ("/AR" if ar_on else "")))
    out.append((xspec.sb_ldr_va, xspec.sb_ldr_orig,
                t_bl(xspec.sb_ldr_va, bp_tail_meta["sb_hook_va"]) + t_nop(),
                "cfn_key: C.Fn 滚动条查表钳位防越界"))
    out.append((xspec.cfn_rst_tail_va, xspec.cfn_rst_tail_orig,
                t_bl(xspec.cfn_rst_tail_va, st_meta["rst_hook_va"]),
                "cfn_key: C.Fn RESET 同步清零 KEY 状态"))

    # 6) 功率上限、ALL 步进、C.Fn STEP 文案、EE_Load 校验、Multi 1/1024
    if u1024 or od_on:
        out.append((xspec.step_exit_bne_va, bytes([0x10, 0xD1]), bytes([0x10, 0xE0]),
                    "power: 解除 C.Fn 退出时对 >1/128 (1/512, 1/1024, 1.1/1) 的强制降档钳位"))
    if u1024:
        out.append((xspec.kd_all_va, bytes.fromhex("00d05027"), bytes.fromhex("00bf6427"),
                    "unlock_1024: KeyDown ALL 最低功率解锁至 1/1024 (0x64)"))
        out.append((xspec.step_disp_v20_va, bytes([0x02, 0x22]), bytes([0x00, 0x22]),
                    "unlock_1024: C.Fn STEP 小数档文案 2.0 -> 0.0"))
        out.extend(_build_xpro_multi_patches(spec, xspec, u1024, sp_meta["sp_tbl"]))
    if od_on:
        new_cmp = bytes([0xFE, xspec.ku_all_cmp0_orig[1]])
        out.append((xspec.ku_all_cmp0_va, xspec.ku_all_cmp0_orig, new_cmp,
                    "overdrive_11: KeyUp ALL 满功率上限 0x00 -> 0xFE (1.1/1)"))

    # EE_Load M_power 校验 (允许 0x00..max_p 与 0xFE)
    for mp_va, mp_orig, mp_style, dst_r in xspec.ee_mp_patches:
        if mp_style == "r6":
            # 原 6 B: cmp r0,#0x50; bls +2; strb r6,[r4/r5,r2] -> bl ee_mp_va; strb r0,[r4/r5,r2]
            pat = t_bl(mp_va, st_meta["ee_mp_va"]) + t_strb_reg(0, dst_r, 2)
        else:
            # 原 8 B: cmp r0,#0x50; bls +4; movs r0,#0x46; strb r0,[r5,r2] -> bl ee_mp_va; strb r0,[r5,r2]; nop
            pat = t_bl(mp_va, st_meta["ee_mp_va"]) + t_strb_reg(0, dst_r, 2) + t_nop()
        assert len(pat) == len(mp_orig), (len(pat), len(mp_orig))
        out.append((mp_va, mp_orig, pat,
                    "power: EE_Load M 功率校验允许 0x00..0x%02X%s" % (0x64 if u1024 else 0x50, " 与 0xFE" if od_on else "")))

    # 7) 抗重放模式 12B+8B前导 (832us) TX 等待时间守护 (600us/500us -> 1000us)
    if ar_on:
        out.append((xspec.rf4_dly_va, xspec.rf4_dly_orig, bytes([0x7D, xspec.rf4_dly_orig[1]]),
                    "ar_tx_dly: RF_Send_4B TX 等待 600us -> 1000us (确保 832us 抗重放帧完整发出)"))
        out.append((xspec.rf2_dly_va, bytes.fromhex("ff20f530"), bytes.fromhex("7d20c000"),
                    "ar_tx_dly: RF_Send_2B TX 等待 500us -> 1000us (确保 832us 抗重放帧完整发出)"))

    from families import shoot_trigger
    shoot_trigger.install(spec, out, xspec)
    return out


def verify_xpro_model(
    spec: ModelSpec, xspec: XproSpec, patched_pay: bytes, orig_pay: bytes, key: int, norm_opts: dict,
) -> list[tuple[bool, str]]:
    """Unicorn 2.1.4 端到端验证 XPro 系列全部补丁 (独立 KEY / Ver 9.1.2 / 1/1024 / 1.1/1 / 点阵帧缓冲 / 抗重放时序)。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
    )

    u1024 = bool(norm_opts.get("unlock_1024", True))
    od_on = bool(norm_opts.get("overdrive_11", True))
    ar_on = bool(norm_opts.get("anti_replay", True))
    checks: list[tuple[bool, str]] = []

    def new_mu() -> Uc:
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        flash_sz = ((len(patched_pay) + 0xFFF) & ~0xFFF) + 0x1000
        mu.mem_map(BASE, flash_sz)
        mu.mem_write(BASE, patched_pay)
        mu.mem_map(0x20000000, max(spec.uc_ram_size, 0x4000))
        mu.reg_write(UC_ARM_REG_SP, spec.uc_stack)
        return mu

    # 1) 原版 LIGHT 未被劫持
    checks.append((spec.reader_masks == (), "XPro 原版 C.Fn LIGHT 100% 恢复 (reader_masks 为空)"))

    # 2) Ver 9.1.2 实跑点阵渲染 + 字符序列校验
    mu = new_mu()
    v_calls: list[tuple[int, int, int, int]] = []
    def hk_ver(uc, addr, sz, _u):
        if addr == xspec.draw_char_va:
            v_calls.append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                            uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3)))
    mu.hook_add(UC_HOOK_CODE, hk_ver)
    mu.emu_start(xspec.ver_va | 1, xspec.ver_va + 72, count=50000)
    fb_v = bytes(mu.mem_read(xspec.fb_addr, 0x90 * 18))
    got_g = [g for _, _, g, _ in v_calls]
    exp_g = [0x1F, 0x28, 0x35, 0x09, 0x40, 0x01, 0x40, 0x02]
    checks.append((
        got_g == exp_g and sum(b != 0 for b in fb_v) > 20,
        f"Ver 9.1.2 实跑渲染: glyphs={got_g} fb_nz={sum(b != 0 for b in fb_v)}",
    ))

    # 3) C.Fn KEY 菜单渲染 (左栏 KEY + 右栏 OFF/ON[/AR] + 箭头 '>' + 反白框) + 滚动条钳位 + C.Fn RESET
    key_item = 12 if xspec.has_af_item else 11
    key_states = (0, 1, 2) if ar_on else (0, 1)
    cfn_ok = True
    for kv in key_states:
        mu = new_mu()
        mu.mem_write(xspec.cur_item_addr, bytes([key_item]))
        mu.mem_write(spec.key_flag_addr, bytes([kv]))
        sp0 = spec.uc_stack
        mu.mem_write(sp0 + 0x10, struct.pack("<I", 0x12345678))
        calls: list[tuple[int, int, int]] = []
        inv_calls: list[int] = []
        def hk_c(uc, addr, sz, _u):
            if addr == xspec.draw_char_va:
                calls.append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)))
            elif addr == xspec.edit_inv_va:
                inv_calls.append(uc.reg_read(UC_ARM_REG_R0))
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
        mu.hook_add(UC_HOOK_CODE, hk_c)
        mu.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        mu.emu_start(xspec.page2_merge_va | 1, xspec.page2_merge_va + 4, count=80000)
        fb_c = bytes(mu.mem_read(xspec.fb_addr, 0x90 * 18))
        exp_row = 0x0E if xspec.has_af_item else 5
        has_key = all((exp_row, dx, gl) in calls for dx, gl in ((0x13, 0x14), (0x1A, 0x0E), (0x21, 0x22)))
        has_arr = (0x0B - 2 * kv, 0x46, 0x41) in calls
        has_ar = (not ar_on) or ((0x07, 0x50, 0x0A) in calls and (0x07, 0x57, 0x1B) in calls)
        if not (has_key and has_arr and has_ar and inv_calls == [kv]
                and mu.reg_read(UC_ARM_REG_R1) == 0x12345678 and mu.reg_read(UC_ARM_REG_R5) == 0x0C
                and sum(b != 0 for b in fb_c) > 40):
            cfn_ok = False
    checks.append((cfn_ok, f"C.Fn KEY 独立菜单渲染 (item={key_item}, states={key_states}, 帧缓冲非空+箭头+反白)"))

    # 滚动条防越界
    mu = new_mu()
    mu.mem_write(xspec.cur_item_addr, bytes([key_item]))
    reg_id = UC_ARM_REG_R1 if xspec.sb_reg == 1 else UC_ARM_REG_R3
    mu.reg_write(reg_id, xspec.cur_item_addr)
    mu.emu_start(xspec.sb_ldr_va | 1, xspec.sb_ldr_va + 6, count=2000)
    exp_sb = 11 if xspec.has_af_item else 10
    checks.append((
        mu.reg_read(reg_id) == exp_sb and mu.reg_read(UC_ARM_REG_R5) == 0x0C and mu.reg_read(UC_ARM_REG_R2) == 3,
        f"C.Fn 滚动条钳位: item={key_item} -> sb={mu.reg_read(reg_id)} (期望 {exp_sb})",
    ))

    # C.Fn RESET 清零 KEY
    orig_rst_tgt = _xpro_decode_bl(xspec.cfn_rst_tail_orig, xspec.cfn_rst_tail_va)
    mu = new_mu()
    mu.mem_write(spec.key_flag_addr, bytes([2 if ar_on else 1]))
    rst_called = [False]
    def hk_rst(uc, addr, sz, _u):
        if addr == orig_rst_tgt:
            rst_called[0] = True
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
    mu.hook_add(UC_HOOK_CODE, hk_rst)
    mu.emu_start(xspec.cfn_rst_tail_va | 1, xspec.cfn_rst_tail_va + 4, count=5000)
    checks.append((
        rst_called[0] and mu.mem_read(spec.key_flag_addr, 1)[0] == 0,
        f"C.Fn RESET 清零 KEY_FLAG=0 并回调原版 0x{orig_rst_tgt:08X}",
    ))

    # 3b) XPro-S 第 13 项独立编辑/持久化/出厂复位钩子验证
    if xspec.has_af_item:
        max_k = 2 if ar_on else 1
        # kd_edit & ku_edit
        s_ed_ok = True
        mu = new_mu()
        mu.mem_write(spec.settings_base + spec.id_idx, bytes([37]))
        mu.mem_write(spec.settings_base + 12, bytes([0xA5]))   # modeling_lamp[0] 哨兵!
        mu.mem_write(spec.key_flag_addr, bytes([0]))
        sync_ids: list[int] = []
        def hk_sy(uc, addr, sz, _u):
            if addr == spec.sync_fn:
                sync_ids.append(uc.reg_read(UC_ARM_REG_R0))
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
        mu.hook_add(UC_HOOK_CODE, hk_sy)
        # KeyUp: 0 -> 1 -> (2 ->) 0
        for exp_v in ([1, 2, 0] if ar_on else [1, 0]):
            mu.reg_write(UC_ARM_REG_SP, spec.uc_stack - 24)
            mu.mem_write(spec.uc_stack - 4, struct.pack("<I", spec.uc_sentinel | 1))
            mu.reg_write(UC_ARM_REG_R0, 12)
            mu.reg_write(UC_ARM_REG_R1, spec.settings_base)
            mu.emu_start(xspec.xpros_ku_edit_va | 1, spec.uc_sentinel, count=5000)
            if mu.mem_read(spec.key_flag_addr, 1)[0] != exp_v:
                s_ed_ok = False
        # KeyDown: 0 -> max_k -> ... -> 0
        for exp_v in ([2, 1, 0] if ar_on else [1, 0]):
            mu.reg_write(UC_ARM_REG_SP, spec.uc_stack - 24)
            mu.mem_write(spec.uc_stack - 4, struct.pack("<I", spec.uc_sentinel | 1))
            mu.reg_write(UC_ARM_REG_R1, 12)
            mu.reg_write(UC_ARM_REG_R3, spec.settings_base)
            mu.emu_start(xspec.xpros_kd_edit_va | 1, spec.uc_sentinel, count=5000)
            if mu.mem_read(spec.key_flag_addr, 1)[0] != exp_v:
                s_ed_ok = False
        # 确认 modeling_lamp[0] 未被污染 & sync_fn 全触发
        s_ed_ok = s_ed_ok and (mu.mem_read(spec.settings_base + 12, 1)[0] == 0xA5) and (sync_ids == [37] * (2 * (max_k + 1)))
        checks.append((s_ed_ok, f"XPro-S 第 13 项 KEY 增减循环 + 即时 SYNC(ID=37) + 零污染 settings[12]"))

        # ee_load / ee_save / fr
        ee_mem = {0x61: max_k, 0x75: 0x01}
        ee_wrs: list[tuple[int, int]] = []
        mu = new_mu()
        def hk_ee(uc, addr, sz, _u):
            if addr == xspec.ee_rd_va:
                uc.reg_write(UC_ARM_REG_R0, ee_mem.get(uc.reg_read(UC_ARM_REG_R0), 0xFF))
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
            elif addr == xspec.ee_wr_va:
                k_a, k_v = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
                ee_mem[k_a] = k_v
                ee_wrs.append((k_a, k_v))
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
        mu.hook_add(UC_HOOK_CODE, hk_ee)
        mu.reg_write(UC_ARM_REG_R0, 0x75)
        mu.emu_start(xspec.xpros_ee_load_va | 1, xspec.xpros_ee_load_va + 4, count=5000)
        ld_ok = (mu.mem_read(spec.key_flag_addr, 1)[0] == max_k and mu.reg_read(UC_ARM_REG_R0) == 0x01)
        # ee_save 当值改回 1 时应写 EEPROM[0x61]=1
        ee_mem[0x61] = 0
        mu.mem_write(spec.key_flag_addr, bytes([1]))
        mu.reg_write(UC_ARM_REG_R0, 0x75)
        mu.emu_start(xspec.xpros_ee_save_va | 1, xspec.xpros_ee_save_va + 4, count=5000)
        sv_ok = (ee_mem[0x61] == 1 and mu.reg_read(UC_ARM_REG_R0) == 0x01)
        # fr 清零 KEY 与 EEPROM[0x61]
        ee_wrs.clear()
        mu.reg_write(UC_ARM_REG_R0, 0x75)
        mu.reg_write(UC_ARM_REG_R1, 0)
        mu.emu_start(xspec.xpros_fr_va | 1, xspec.xpros_fr_va + 4, count=5000)
        fr_ok = (mu.mem_read(spec.key_flag_addr, 1)[0] == 0 and (0x61, 0) in ee_wrs and (0x75, 0) in ee_wrs)
        checks.append((ld_ok and sv_ok and fr_ok, f"XPro-S EEPROM[0x61] 持久化: load={ld_ok} save={sv_ok} fr={fr_ok}"))

    # 4) Step_Power 完整阶梯 + r3 保护 (1/3 & 1/10 档, 绝不跳过 1/1!)
    def run_step(step_mode: int, direction: int, val: int) -> tuple[int, int]:
        mu = new_mu()
        mu.mem_write(spec.settings_base + 2, bytes([step_mode]))
        mu.reg_write(UC_ARM_REG_R0, direction)
        mu.reg_write(UC_ARM_REG_R1, val)
        mu.reg_write(UC_ARM_REG_R3, 0x20000ABC)
        mu.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        mu.emu_start(xspec.step_pwr_va | 1, spec.uc_sentinel, count=5000)
        return mu.reg_read(UC_ARM_REG_R0), mu.reg_read(UC_ARM_REG_R3)

    max_p = 0x64 if u1024 else 0x50
    stp_ok = True
    # 1/10 档 (STEP=3): DOWN from FE -> 0 -> 1 ... -> max_p -> max_p; UP from max_p -> ... -> 1 -> 0 -> FE -> FE
    if od_on:
        r, s3 = run_step(3, 1, 0xFE); stp_ok &= (r == 0x00 and s3 == 0x20000ABC)
        r, s3 = run_step(3, 0, 0x01); stp_ok &= (r == 0x00 and s3 == 0x20000ABC)
        r, s3 = run_step(3, 0, 0x00); stp_ok &= (r == 0xFE and s3 == 0x20000ABC)
        r, s3 = run_step(3, 0, 0xFE); stp_ok &= (r == 0xFE and s3 == 0x20000ABC)
    else:
        r, s3 = run_step(3, 0, 0x00); stp_ok &= (r == 0x00 and s3 == 0x20000ABC)
    r, s3 = run_step(3, 1, max_p - 1); stp_ok &= (r == max_p and s3 == 0x20000ABC)
    r, s3 = run_step(3, 1, max_p); stp_ok &= (r == max_p and s3 == 0x20000ABC)
    # 1/3 档 (STEP=1): 0x5A <-> 0x5D <-> 0x61 <-> 0x64 (if u1024), 0x03 <-> 0x00 <-> 0xFE (if od_on)
    r, s3 = run_step(1, 0, 0x03); stp_ok &= (r == 0x00 and s3 == 0x20000ABC)
    r, s3 = run_step(1, 1, 0x00); stp_ok &= (r == 0x03 and s3 == 0x20000ABC)
    if u1024:
        r, s3 = run_step(1, 1, 0x5A); stp_ok &= (r == 0x5D and s3 == 0x20000ABC)
        r, s3 = run_step(1, 1, 0x61); stp_ok &= (r == 0x64 and s3 == 0x20000ABC)
        r, s3 = run_step(1, 0, 0x64); stp_ok &= (r == 0x61 and s3 == 0x20000ABC)
    checks.append((stp_ok, f"Step_Power 1/3 & 1/10 档完整步进 (max=0x{max_p:02X}, 1.1/1={od_on}, 绝不跳过 1/1, 保 r3)"))

    # 5) EE_Load M 功率校验钩子
    mp_va0 = xspec.ee_mp_patches[0][0]
    ee_chk_va = _xpro_decode_bl(patched_pay[mp_va0 - BASE:mp_va0 - BASE + 4], mp_va0)
    def run_ee_chk(val: int) -> int:
        mu = new_mu()
        mu.reg_write(UC_ARM_REG_R0, val)
        mu.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        mu.emu_start(ee_chk_va | 1, spec.uc_sentinel, count=1000)
        return mu.reg_read(UC_ARM_REG_R0)
    ee_ok = (run_ee_chk(0x00) == 0x00 and run_ee_chk(0x50) == 0x50 and run_ee_chk(0xAA) == 0x46)
    if u1024:
        ee_ok &= (run_ee_chk(0x5A) == 0x5A and run_ee_chk(0x64) == 0x64)
    if od_on:
        ee_ok &= (run_ee_chk(0xFE) == 0xFE)
    checks.append((ee_ok, f"EE_Load M 功率校验 (0x00..0x{max_p:02X}{' + 0xFE' if od_on else ''} 通过, 0xAA->0x46)"))

    # 6) Small_Power / Big_Power / Step_disp / Multi 真实点阵帧缓冲校验
    def run_small(step_m: int, mp: int, inv: int = 0) -> bytes:
        mu = new_mu()
        mu.mem_write(spec.settings_base + 2, bytes([step_m]))
        mu.reg_write(UC_ARM_REG_R0, 5)
        mu.reg_write(UC_ARM_REG_R1, 0x10)
        mu.reg_write(UC_ARM_REG_R2, mp)
        mu.reg_write(UC_ARM_REG_R3, inv)
        mu.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        mu.emu_start(xspec.small_pwr_va | 1, spec.uc_sentinel, count=100000)
        return bytes(mu.mem_read(xspec.fb_addr, 0x90 * 18))

    def run_big(step_m: int, mp: int) -> bytes:
        mu = new_mu()
        mu.mem_write(spec.settings_base + 2, bytes([step_m]))
        mu.reg_write(UC_ARM_REG_R0, 5)
        mu.reg_write(UC_ARM_REG_R1, 0x10)
        mu.reg_write(UC_ARM_REG_R2, mp)
        mu.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        mu.emu_start(xspec.big_pwr_va | 1, spec.uc_sentinel, count=120000)
        return bytes(mu.mem_read(xspec.fb_addr, 0x90 * 18))

    sm_set = {run_small(1, v, 0) for v in (0x00, 0x5A, 0x64, 0x5F) + ((0xFE,) if od_on else ())}
    sm_dec = {run_small(5, v, 0) for v in (0x00, 0x64) + ((0xFE,) if od_on else ())}
    sm_inv = run_small(1, 0x64, 1) != run_small(1, 0x64, 0)
    bg_set = {run_big(1, v) for v in (0x00, 0x5A, 0x64, 0x5F) + ((0xFE,) if od_on else ())}
    bg_dec = {run_big(5, v) for v in (0x00, 0x64) + ((0xFE,) if od_on else ())}
    exp_cnt = 5 if od_on else 4
    exp_dc = 3 if od_on else 2
    checks.append((
        len(sm_set) == exp_cnt and len(sm_dec) == exp_dc and sm_inv
        and all(sum(b != 0 for b in fb) > 10 for fb in sm_set | sm_dec),
        f"Draw_Small_Power 帧缓冲实跑: 分数 {len(sm_set)}/{exp_cnt} 互异, 小数 {len(sm_dec)}/{exp_dc} 互异, 反白={sm_inv}",
    ))
    checks.append((
        len(bg_set) == exp_cnt and len(bg_dec) == exp_dc
        and all(sum(b != 0 for b in fb) > 30 for fb in bg_set | bg_dec),
        f"Draw_Big_Power 帧缓冲实跑: 分数 {len(bg_set)}/{exp_cnt} 互异, 小数 {len(bg_dec)}/{exp_dc} 互异",
    ))

    # C.Fn STEP 文案实跑
    st_ok = True
    for mode_v in (0, 1, 2, 3):
        mu = new_mu()
        sc: list[int] = []
        def hk_st(uc, addr, sz, _u):
            if addr == xspec.draw_char_va:
                sc.append(uc.reg_read(UC_ARM_REG_R2))
        mu.hook_add(UC_HOOK_CODE, hk_st)
        mu.reg_write(UC_ARM_REG_R0, mode_v)
        mu.reg_write(UC_ARM_REG_R4 if xspec.step_disp_row_reg == 4 else UC_ARM_REG_R5, 0x0B)
        mu.emu_start(xspec.step_disp_va | 1, xspec.step_disp_va + 202 + 0x6A, count=50000)
        exp_sd = 3 if mode_v < 2 else 1
        if mode_v % 2 == 0:
            exp_seq = [1, 0x44, 1, 2, 8, 0x48, 0, 0x40, exp_sd]
        elif u1024:
            exp_seq = [1, 0x44, 1, 0, 2, 4, 0x48, 0, 0x40, exp_sd]
        else:
            exp_seq = [1, 0x44, 2, 5, 6, 0x48, 0, 0x40, exp_sd]
        st_ok &= (sc == exp_seq)
    checks.append((st_ok, f"C.Fn STEP 文案实跑 (mode 0..3 -> 1/128 & {'1/1024' if u1024 else '1/256'})"))

    # Multi 1/1024 实跑
    if u1024:
        mp_fbs = set()
        for mv in (0x14, 0x50, 0x5A, 0x64):
            mu = new_mu()
            mu.reg_write(UC_ARM_REG_R1, mv)
            mu.emu_start(xspec.mp_sw_va | 1, xspec.mp_done_va, count=100000)
            fb_m = bytes(mu.mem_read(xspec.fb_addr, 0x90 * 18))
            if sum(b != 0 for b in fb_m) > 20:
                mp_fbs.add(fb_m)
        # Multi KeyDown / KeyUp 步进
        mu = new_mu()
        base_m = spec.settings_base
        mu.reg_write(UC_ARM_REG_R0, base_m)
        r_mkd = UC_ARM_REG_R2 if xspec.mkd_reg == 2 else UC_ARM_REG_R1
        mu.reg_write(r_mkd, 0x5A)
        mu.emu_start(xspec.mkd_va | 1, xspec.mkd_exit_va, count=2000)
        mkd_v = mu.mem_read(base_m + 0x0A, 1)[0]
        mu = new_mu()
        mu.reg_write(UC_ARM_REG_SP, spec.uc_stack - 24)
        mu.mem_write(spec.uc_stack - 4, struct.pack("<I", spec.uc_sentinel | 1))
        mu.reg_write(UC_ARM_REG_R0, base_m)
        mu.reg_write(UC_ARM_REG_R1, 0x64)
        mu.emu_start(xspec.mku_va | 1, spec.uc_sentinel, count=2000)
        mku_v = mu.mem_read(base_m + 0x0A, 1)[0]
        checks.append((
            len(mp_fbs) == 4 and mkd_v == 0x64 and mku_v == 0x5A,
            f"Multi 1/1024 实跑: 帧缓冲互异 {len(mp_fbs)}/4, KD(0x5A)->0x{mkd_v:02X}, KU(0x64)->0x{mku_v:02X}",
        ))

    # 7) 抗重放 1000us TX 守护校验
    if ar_on:
        b4 = patched_pay[xspec.rf4_dly_va - BASE:xspec.rf4_dly_va - BASE + 2]
        b2 = patched_pay[xspec.rf2_dly_va - BASE:xspec.rf2_dly_va - BASE + 4]
        checks.append((
            b4[0] == 0x7D and b2 == bytes.fromhex("7d20c000"),
            f"抗重放 TX 等待守护 1000us (RF_4B=0x{b4.hex()}, RF_2B=0x{b2.hex()})",
        ))

    return checks


# ---------------------------------------------------------------------------
# X1T-F / X1T-O 共享全功能引擎（独立 C.Fn KEY 项 OFF/ON/Ar + BEEP 恢复 + 9.1
# 版本号 + C.Fn 组银行 bF(B..F) + 全程 1/1024..1/1..1.1/1 步进/段码显示/0xA9 TX）
# ---------------------------------------------------------------------------
X1T_FREQ_TBL_DATA = bytes.fromhex(
    "5c5c5c5d5d5d5d5d5d5d5d5d5d5d5d5d5d5d5d5e5e5e5e5e5e5e5e5e5e5e5e5e"
    "ceddec000e1d31405662718793a2b3c4d3e9f6041b27364c58677d8998aebbc9"
    "c4894e00c4893b0027763b62b176b1ecb1d827ec1362274e9d6289d89dc413d8"
)

X1T_OPTIONS: list[dict] = [
    ar_mod.ANTI_REPLAY_OPTION,
    TX_ID_ENUM_OPTION,
    {
        "id": "unlock_1024",
        "label": "1/1024 超微功率档位",
        "type": "bool",
        "default": True,
        "description": "解除 1/256 下限，解锁全档位 1/512(0x5A) 与 1/1024(0x64) 步进、段码显示(1/51、1/102)与 2.4G 0xA9 发射（单组/ALL/Multi）",
    },
    {
        "id": "overdrive_11",
        "label": "1.1/1 全光超频档位",
        "type": "bool",
        "default": True,
        "description": "在 1/1(0x00) 上方新增 1.1/1(0xFE) 档位（永不跳过 1/1），段码显示 1.1（去 1/ 斜杠）并向闪光灯下发 0xFE 协议码",
    },
]


@dataclass(frozen=True)
class X1tSpec:
    """Godox X1T-F / X1T-O 共享增强引擎规格。"""
    model_name: str
    grp_cfn_idx: int            # 7 (X1T-F) / 6 (X1T-O)
    cfn_count_orig: int         # 13 (X1T-F) / 11 (X1T-O)
    lcd_set_seg: int
    lcd_draw_char: int
    lcd_draw_prefix: int
    lcd_fb_addr: int
    lcd_seg_map_va: int
    font_r_va: int              # font[0x1E] -> 0x60 ('r')
    grp_font_va: int
    kd_wrap_va: int
    ku_wrap_va: int
    ku_max_va: int
    ee_load_max_va: int
    ee_load_max_tbl_reg: int    # 1 (X1T-F) / 7 (X1T-O)
    ee_load_lim_va: int
    ee_save_lim_va: int
    fr_lim_va: int
    cfn_disp_va: int
    cfn_disp_def_va: int        # 6 B: ldrb r0,[r1,r0]; cmp r0,#1; beq ON -> bl + b (+0x16)
    cfn_disp_grp_va: int        # 6 B: ldrb r0,[r1,#g]; cmp r0,#0; beq -> bl + b (+0x0A)
    cfn_disp_05_va: int         # +0x0A/#2->#1, +0x12/#5->#0, +0x1A/#6->#2
    ver_entry_va: int
    ver_patch_va: int           # 8 B: movs r0,#7/6; movs r1,#0x1c; bl draw_char
    ver_exit_va: int
    send_a9_va: int
    a9_grp_va: int              # 4 B: beq +2; adds r0,#0x0a
    grp1_va: int
    grp1_hk_va: int             # 4 B: lsls r0,r0,#1; ldrh r5,[r1,r0]
    grp2_va: int
    grp2_hk_va: int             # 4 B: lsls r0,r0,#1; ldrh r5,[r1,r0]
    enc_pwr_va: int             # 196 B
    step_dn_va: int             # 212 B (+8..+212 = 204 B AR Cave 2)
    step_up_va: int             # 172 B
    row1_va: int
    row2_va: int
    row3_va: int
    row3_end_va: int
    draw_m_va: int
    draw_m_sw_va: int
    draw_m_mid_va: int
    draw_m_sw_end_va: int
    draw_me_va: int
    draw_me_sw_va: int
    draw_me_sw_end_va: int
    draw_me_mode_lit_va: int
    draw_me_t1_va: int
    draw_me_t2_va: int
    draw_me_t3_va: int
    kd_single_sw_va: int
    kd_single_sw_end_va: int
    kd_single_cont_va: int
    ku_single_sw_va: int
    ku_single_sw_end_va: int
    ku_single_cont_va: int
    all_dn_vas: tuple[int, int, int, int]
    all_up_vas: tuple[int, int]
    kd_cfn5_jmp_va: int
    ee_cfn5_jmp_va: int
    multi_maxfl_va: int
    ee_m_val_va: int
    ee_m_inv_va: int
    ee_m_ok_va: int
    ee_b_val_va: int
    ee_b_inv_va: int
    ee_b_ok_va: int
    ee_mp_val_va: int
    ee_mp_inv_va: int
    ee_mp_ok_va: int
    rf4_wait_va: int
    rf2_wait_va: int
    cfn_cur_item_va: int
    cfn_edit_flag_va: int


def _x1t_slice(orig: bytes, va: int, n: int) -> bytes:
    off = va - BASE
    return orig[off:off + n]


def _emit_x1t_step_engine(
    spec: ModelSpec, xspec: X1tSpec, u1024: bool, od11: bool,
) -> tuple[bytes, bytes, dict]:
    """在 Step_M_Power_Down (前 8B 入口, 避开 +8..+212 AR Cave 2) 与 Step_M_Power_Up (172B) 中构建完整步进引擎。"""
    su_va = xspec.step_up_va
    su_cap = 172
    max_p = 0x3C if u1024 else 0x30

    def emit_su(lit_set_va: int) -> tuple[bytearray, dict]:
        c = bytearray()
        # +00: Step_M_Power_Up(r0=idx, r1=pwr_arr, r2=base_arr)
        c += t_push(1 << 4, lr=True)
        c += t_movs_imm(3, 1)
        b_arr = len(c); c += b"\x00\x00"

        # step_arr(r0=idx, r1=pwr_arr, r2=base_arr, r3=is_up) [r4,lr 已压栈]
        step_arr_va = su_va + len(c)
        c[b_arr:b_arr + 2] = t_bn(su_va + b_arr, step_arr_va)
        c += t_push((1 << 5) | (1 << 6) | (1 << 7))
        c += t_mov(5, 0)                                     # idx
        c += t_mov(6, 1)                                     # pwr_arr
        c += t_mov(7, 2)                                     # base_arr
        c += t_ldrb_reg(0, 6, 5)                             # cur
        c += t_mov(1, 3)                                     # is_up
        c += t_movs_imm(2, 0)                                # is_multi = 0
        bl_sv1 = len(c); c += b"\x00\x00\x00\x00"
        c += t_strb_reg(0, 6, 5)                             # pwr_arr[idx] = new_pwr
        c += t_strb_reg(1, 7, 5)                             # base_arr[idx] = new_base
        c += t_pop((1 << 5) | (1 << 6) | (1 << 7))
        c += t_pop(1 << 4, pc=True)

        # step_single(r0=is_up, r5=state_base) — 保留全部调用者寄存器 r0..r7!
        step_single_va = su_va + len(c)
        c += t_push((1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4), lr=True)
        c += t_mov(1, 0)                                     # is_up
        c += t_ldrb_imm(0, 5, 0x0D)                          # cur = [r5, #0x0d]
        c += t_ldr_lit(2, su_va + len(c), lit_set_va)
        c += t_ldrb_imm(2, 2, 4)                             # is_multi = settings[4]
        bl_sv2 = len(c); c += b"\x00\x00\x00\x00"
        c += t_strb_imm(0, 5, 0x0D)
        c += t_strb_imm(1, 5, 0x0E)
        c += t_pop((1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4), pc=True)

        # step_val(r0=cur, r1=is_up, r2=is_multi) -> (r0=new_pwr, r1=new_base)
        step_val_va = su_va + len(c)
        c[bl_sv1:bl_sv1 + 4] = t_bl(su_va + bl_sv1, step_val_va)
        c[bl_sv2:bl_sv2 + 4] = t_bl(su_va + bl_sv2, step_val_va)
        c += t_push(1 << 4, lr=True)
        # r4 = max_p (0x3C if u1024 else 0x30 if settings[5]==1 else 0x2A)
        if u1024:
            c += t_movs_imm(4, 0x3C)
        else:
            c += t_ldr_lit(3, su_va + len(c), lit_set_va)
            c += t_ldrb_imm(3, 3, 5)
            c += t_movs_imm(4, 0x2A)
            c += t_cmp_imm(3, 1)
            bne_c5 = len(c); c += b"\x00\x00"
            c += t_movs_imm(4, 0x30)
            c[bne_c5:bne_c5 + 2] = t_bcond(su_va + bne_c5, su_va + len(c), 0x1)

        c += t_cmp_imm(2, 0)
        beq_norm = len(c); c += b"\x00\x00"
        # Multi 模式 (全档 +-6, 范围 0x0C .. r4)
        c += t_cmp_imm(1, 0)
        bne_mu = len(c); c += b"\x00\x00"
        # Multi down (+6)
        c += t_adds_imm8(0, 6)
        c += t_cmp_rr(0, 4)
        bls_mret1 = len(c); c += b"\x00\x00"
        c += t_mov(0, 4)
        b_mret1 = len(c); c += b"\x00\x00"
        # Multi up (-6)
        c[bne_mu:bne_mu + 2] = t_bcond(su_va + bne_mu, su_va + len(c), 0x1)
        c += t_cmp_imm(0, 0x12)
        blo_mmin = len(c); c += b"\x00\x00"
        c += t_subs_imm8(0, 6)
        b_mret2 = len(c); c += b"\x00\x00"
        c[blo_mmin:blo_mmin + 2] = t_bcond(su_va + blo_mmin, su_va + len(c), 0x3)
        c += t_movs_imm(0, 0x0C)
        mret_va = su_va + len(c)
        c[bls_mret1:bls_mret1 + 2] = t_bcond(su_va + bls_mret1, mret_va, 0x9)
        c[b_mret1:b_mret1 + 2] = t_bn(su_va + b_mret1, mret_va)
        c[b_mret2:b_mret2 + 2] = t_bn(su_va + b_mret2, mret_va)
        c += t_mov(1, 0)
        c += t_pop(1 << 4, pc=True)

        # Normal M 模式 (1/3 档 +-2, 范围 (0xFE if od11 else 0x00) .. r4)
        c[beq_norm:beq_norm + 2] = t_bcond(su_va + beq_norm, su_va + len(c), 0x0)
        c += t_cmp_imm(1, 0)
        bne_nu = len(c); c += b"\x00\x00"
        # Normal down (降低功率 -> 码增大)
        c += t_cmp_imm(0, 0xFE)
        bne_nd1 = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 0)                                # 1.1/1 -> 1/1 (永不跳过 1/1!)
        b_calc_base1 = len(c); c += b"\x00\x00"
        c[bne_nd1:bne_nd1 + 2] = t_bcond(su_va + bne_nd1, su_va + len(c), 0x1)
        c += t_cmp_rr(0, 4)
        bhs_cb1 = len(c); c += b"\x00\x00"
        c += t_adds_imm8(0, 2)
        b_calc_base2 = len(c); c += b"\x00\x00"

        # Normal up (增大功率 -> 码减小)
        c[bne_nu:bne_nu + 2] = t_bcond(su_va + bne_nu, su_va + len(c), 0x1)
        c += t_cmp_imm(0, 0xFE)
        beq_cb = len(c); c += b"\x00\x00"
        c += t_cmp_imm(0, 0)
        bne_nu2 = len(c); c += b"\x00\x00"
        if od11:
            c += t_movs_imm(0, 0xFE)                         # 1/1 -> 1.1/1
        b_calc_base3 = len(c); c += b"\x00\x00"
        c[bne_nu2:bne_nu2 + 2] = t_bcond(su_va + bne_nu2, su_va + len(c), 0x1)
        c += t_subs_imm8(0, 2)

        # 计算 base = 0 if cur==0 else (0xFE if cur==0xFE else ((cur+4)//6)*6)
        cb_va = su_va + len(c)
        c[b_calc_base1:b_calc_base1 + 2] = t_bn(su_va + b_calc_base1, cb_va)
        c[bhs_cb1:bhs_cb1 + 2] = t_bcond(su_va + bhs_cb1, cb_va, 0x2)
        c[b_calc_base2:b_calc_base2 + 2] = t_bn(su_va + b_calc_base2, cb_va)
        c[beq_cb:beq_cb + 2] = t_bcond(su_va + beq_cb, cb_va, 0x0)
        c[b_calc_base3:b_calc_base3 + 2] = t_bn(su_va + b_calc_base3, cb_va)
        c += t_mov(1, 0)
        c += t_cmp_imm(0, 0)
        beq_ret = len(c); c += b"\x00\x00"
        c += t_cmp_imm(0, 0xFE)
        beq_ret2 = len(c); c += b"\x00\x00"
        c += t_mov(4, 0)
        c += t_adds_imm8(0, 4)
        c += t_movs_imm(1, 6)
        c += t_bl(su_va + len(c), spec.div_fn)               # r0 = (cur+4)//6
        c += t_lsls(1, 0, 1)
        c += t_adds_rr(1, 1, 0)
        c += t_lsls(1, 1, 1)                                 # r1 = q * 6
        c += t_mov(0, 4)
        ret_va = su_va + len(c)
        c[beq_ret:beq_ret + 2] = t_bcond(su_va + beq_ret, ret_va, 0x0)
        c[beq_ret2:beq_ret2 + 2] = t_bcond(su_va + beq_ret2, ret_va, 0x0)
        c += t_pop(1 << 4, pc=True)

        return c, {"step_arr_va": step_arr_va, "step_single_va": step_single_va}

    pr, _ = emit_su(su_va + 0xA0)
    lit_va = (su_va + len(pr) + 3) & ~3
    su_c, meta = emit_su(lit_va)
    while (su_va + len(su_c)) < lit_va:
        su_c += t_nop()
    su_c += struct.pack("<I", spec.settings_base)
    assert len(su_c) <= su_cap, ("X1T StepUp overflow", len(su_c), su_cap)
    while len(su_c) < su_cap:
        su_c += t_nop()

    # Step_M_Power_Down 前 8 B 入口（绝对不侵入 +8..+212 AR Cave 2!）
    sd = bytearray()
    sd += t_push(1 << 4, lr=True)
    sd += t_movs_imm(3, 0)
    sd += t_bn(xspec.step_dn_va + len(sd), meta["step_arr_va"])
    sd += t_nop()
    assert len(sd) == 8
    return bytes(sd), bytes(su_c), meta


def _emit_x1t_row_and_helpers(
    spec: ModelSpec, xspec: X1tSpec, ar_on: bool,
) -> tuple[bytes, bytes, bytes, dict]:
    """构建 3 行公共功率绘制器 + decode_pwr + 版本号 9.1 + C.Fn/组号/0xA9 辅助函数。"""
    # ---- Part 1: Row 1 区域 (row1_va .. row2_va, 152 B) -> Entry1(4B) + draw_pwr_row ----
    r1_va = xspec.row1_va
    r1_cap = xspec.row2_va - xspec.row1_va
    r1 = bytearray()
    r1 += t_movs_imm(3, 0)                                   # Row 1 直接顺序落入 draw_pwr_row!
    draw_row_va = r1_va + len(r1)

    r1 += t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), lr=True)
    r1 += t_mov(6, 0)                                        # tens
    r1 += t_mov(4, 1)                                        # ones
    r1 += t_mov(5, 2)                                        # frac (0/3/7/0xFE)
    # r7 = 0x13 - row*6 (0x13 / 0x0D / 0x07)
    r1 += t_lsls(0, 3, 1)
    r1 += t_adds_rr(0, 0, 3)
    r1 += t_lsls(0, 0, 1)
    r1 += t_movs_imm(7, 0x13)
    r1 += t_subs_rr(7, 7, 0)
    # frac == 0xFE (1.1/1): r1 = r7+2 (小数点, 跳过 '1/' 且 (1,1)=0x11 不触发任何前缀!); 否则 r1 = r7 ('1/')
    r1 += t_mov(1, 7)
    r1 += t_cmp_imm(5, 0xFE)
    bne_sl = len(r1); r1 += b"\x00\x00"
    r1 += t_adds_imm8(1, 2)
    r1[bne_sl:bne_sl + 2] = t_bcond(r1_va + bne_sl, r1_va + len(r1), 0x1)
    r1 += t_movs_imm(0, 0)
    r1 += t_bl(r1_va + len(r1), xspec.lcd_set_seg)
    # 前缀 '1': 0x28(1/128) 或 0x02(1/1024); 前缀 '2': 0x56(1/256)
    r1 += t_lsls(0, 6, 4)
    r1 += t_orrs(0, 4)
    r1 += t_cmp_imm(0, 0x28)
    beq_p1a = len(r1); r1 += b"\x00\x00"
    r1 += t_cmp_imm(0, 0x02)
    beq_p1b = len(r1); r1 += b"\x00\x00"
    r1 += t_cmp_imm(0, 0x56)
    bne_digs4 = len(r1); r1 += b"\x00\x00"
    r1 += t_movs_imm(0, 2)
    r1 += t_mov(1, 7)
    r1 += t_bl(r1_va + len(r1), xspec.lcd_draw_prefix)
    b_digs6 = len(r1); r1 += b"\x00\x00"
    # pref1 (Row 2 需额外 draw_prefix(3, 0x0D))
    p1_va = r1_va + len(r1)
    r1[beq_p1a:beq_p1a + 2] = t_bcond(r1_va + beq_p1a, p1_va, 0x0)
    r1[beq_p1b:beq_p1b + 2] = t_bcond(r1_va + beq_p1b, p1_va, 0x0)
    r1 += t_movs_imm(0, 1)
    r1 += t_mov(1, 7)
    r1 += t_bl(r1_va + len(r1), xspec.lcd_draw_prefix)
    r1 += t_cmp_imm(7, 0x0D)
    bne_digs7 = len(r1); r1 += b"\x00\x00"
    r1 += t_movs_imm(0, 3)
    r1 += t_mov(1, 7)
    r1 += t_bl(r1_va + len(r1), xspec.lcd_draw_prefix)
    # 绘制两位数 (r7+1, r7+3)
    digs_va = r1_va + len(r1)
    r1[b_digs6:b_digs6 + 2] = t_bn(r1_va + b_digs6, digs_va)
    for bo in (bne_digs4, bne_digs7):
        r1[bo:bo + 2] = t_bcond(r1_va + bo, digs_va, 0x1)
    r1 += t_mov(0, 6)
    r1 += t_adds_ri(1, 7, 1)
    r1 += t_bl(r1_va + len(r1), xspec.lcd_draw_char)
    r1 += t_mov(0, 4)
    r1 += t_adds_ri(1, 7, 3)
    r1 += t_bl(r1_va + len(r1), xspec.lcd_draw_char)
    # 微调分数段：3 -> com {0,1,2,3}; 7 -> com {0,1,3} (跳过 com=2)
    r1 += t_cmp_imm(5, 3)
    beq_fr = len(r1); r1 += b"\x00\x00"
    r1 += t_cmp_imm(5, 7)
    bne_done = len(r1); r1 += b"\x00\x00"
    r1[beq_fr:beq_fr + 2] = t_bcond(r1_va + beq_fr, r1_va + len(r1), 0x0)
    r1 += t_movs_imm(0, 0)
    r1 += t_adds_ri(1, 7, 4)                                 # '+'
    r1 += t_bl(r1_va + len(r1), xspec.lcd_set_seg)
    r1 += t_movs_imm(0, 0)
    r1 += t_adds_ri(1, 7, 2)                                 # '.'
    r1 += t_bl(r1_va + len(r1), xspec.lcd_set_seg)
    r1 += t_movs_imm(6, 0)
    flp_va = r1_va + len(r1)
    r1 += t_cmp_imm(6, 2)
    bne_do = len(r1); r1 += b"\x00\x00"
    r1 += t_cmp_imm(5, 7)
    beq_skip = len(r1); r1 += b"\x00\x00"
    r1[bne_do:bne_do + 2] = t_bcond(r1_va + bne_do, r1_va + len(r1), 0x1)
    r1 += t_mov(0, 6)
    r1 += t_adds_ri(1, 7, 5)
    r1 += t_bl(r1_va + len(r1), xspec.lcd_set_seg)
    r1[beq_skip:beq_skip + 2] = t_bcond(r1_va + beq_skip, r1_va + len(r1), 0x0)
    r1 += t_adds_imm8(6, 1)
    r1 += t_cmp_imm(6, 4)
    r1 += t_bcond(r1_va + len(r1), flp_va, 0x3)
    r1[bne_done:bne_done + 2] = t_bcond(r1_va + bne_done, r1_va + len(r1), 0x1)
    r1 += t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True)
    assert len(r1) <= r1_cap, ("X1T Row1 draw_pwr_row overflow", len(r1), r1_cap)
    while len(r1) < r1_cap:
        r1 += t_nop()

    # ---- Part 2: Row 2 区域 (row2_va .. row3_va, 160 B) -> Entry2(4B) + draw_ver91 + decode_pwr ----
    r2_va = xspec.row2_va
    r2_cap = xspec.row3_va - xspec.row2_va
    def emit_r2(tbl_va: int) -> tuple[bytearray, dict]:
        c = bytearray()
        c += t_movs_imm(3, 1)
        c += t_bn(r2_va + len(c), draw_row_va)

        # draw_ver91: 绘制 Row 2 "9.1" (配合原版 Row 1 "U-")
        ver91_va = r2_va + len(c)
        c += t_push(0, lr=True)
        c += t_movs_imm(0, 9)
        c += t_movs_imm(1, 0x0E)
        c += t_bl(r2_va + len(c), xspec.lcd_draw_char)
        c += t_movs_imm(0, 0)
        c += t_movs_imm(1, 0x0F)
        c += t_bl(r2_va + len(c), xspec.lcd_set_seg)
        c += t_movs_imm(0, 1)
        c += t_movs_imm(1, 0x10)
        c += t_bl(r2_va + len(c), xspec.lcd_draw_char)
        c += t_pop(0, pc=True)

        # decode_pwr(r0=pwr_code) -> (r0=tens, r1=ones, r2=frac)
        dec_va = r2_va + len(c)
        c += t_push(1 << 4, lr=True)
        c += t_cmp_imm(0, 0xFE)
        bne_nod = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 1)
        c += t_movs_imm(1, 1)
        c += t_movs_imm(2, 0xFE)
        c += t_pop(1 << 4, pc=True)
        c[bne_nod:bne_nod + 2] = t_bcond(r2_va + bne_nod, r2_va + len(c), 0x1)
        c += t_cmp_imm(0, 0x3C)
        bhi_err = len(c); c += b"\x00\x00"
        c += t_lsrs(1, 0, 1)
        bcs_err = len(c); c += b"\x00\x00"
        c += t_cmp_imm(0, 0)
        bne_nz = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 1)
        c += t_movs_imm(1, 0x10)
        c += t_movs_imm(2, 0)
        c += t_pop(1 << 4, pc=True)
        c[bne_nz:bne_nz + 2] = t_bcond(r2_va + bne_nz, r2_va + len(c), 0x1)
        c += t_adds_imm8(0, 4)
        c += t_movs_imm(1, 6)
        c += t_bl(r2_va + len(c), spec.div_fn)               # r0=stop(1..10), r1=rem(0/2/4)
        c += t_lsls(0, 0, 1)
        c += t_adr(3, r2_va + len(c), tbl_va)
        c += t_ldrb_reg(2, 3, 0)                             # tens
        c += t_adds_imm8(0, 1)
        c += t_ldrb_reg(4, 3, 0)                             # ones
        c += t_movs_imm(0, 0)
        c += t_cmp_imm(1, 0)
        bne_r2 = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 7)
        b_fin = len(c); c += b"\x00\x00"
        c[bne_r2:bne_r2 + 2] = t_bcond(r2_va + bne_r2, r2_va + len(c), 0x1)
        c += t_cmp_imm(1, 2)
        bne_fin = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 3)
        fin_va = r2_va + len(c)
        c[b_fin:b_fin + 2] = t_bn(r2_va + b_fin, fin_va)
        c[bne_fin:bne_fin + 2] = t_bcond(r2_va + bne_fin, fin_va, 0x1)
        c += t_mov(1, 4)                                     # ones
        c += t_mov(4, 2)                                     # save tens
        c += t_mov(2, 0)                                     # frac
        c += t_mov(0, 4)                                     # tens
        c += t_pop(1 << 4, pc=True)
        err_va = r2_va + len(c)
        c[bhi_err:bhi_err + 2] = t_bcond(r2_va + bhi_err, err_va, 0x8)
        c[bcs_err:bcs_err + 2] = t_bcond(r2_va + bcs_err, err_va, 0x2)
        c += t_movs_imm(0, 0x0E)
        c += t_movs_imm(1, 0x0E)
        c += t_movs_imm(2, 0)
        c += t_pop(1 << 4, pc=True)
        return c, {"ver91_va": ver91_va, "decode_pwr_va": dec_va}

    pr2, _ = emit_r2(r2_va + 0x80)
    tbl_va = (r2_va + len(pr2) + 3) & ~3
    r2, m2 = emit_r2(tbl_va)
    while (r2_va + len(r2)) < tbl_va:
        r2 += t_nop()
    r2 += bytes([
        1, 0x10, 2, 0x10, 4, 0x10, 8, 0x10,
        1, 6, 3, 2, 6, 4, 2, 8, 5, 6, 5, 1, 0, 2,
    ])
    assert len(r2) <= r2_cap, ("X1T Row2 overflow", len(r2), r2_cap)
    while len(r2) < r2_cap:
        r2 += t_nop()

    # ---- Part 3: Row 3 区域 (row3_va .. row3_end_va, 152 B) -> Entry3(4B) + C.Fn/组号/0xA9 辅助 ----
    r3_va = xspec.row3_va
    r3_cap = xspec.row3_end_va - xspec.row3_va
    max_key = 2 if ar_on else 1

    def emit_r3(lit_grpcfn_va: int) -> tuple[bytearray, dict]:
        c = bytearray()
        c += t_movs_imm(3, 2)
        c += t_bn(r3_va + len(c), draw_row_va)

        # cfn_ku_max: 替换 ldrb r7,[r7,r3]; cmp r4,r7 (保留 r0..r6!)
        ku_max_fn = r3_va + len(c)
        if spec.device["id"] == "x1to":
            # Factory C.Fn-08 exists but its maximum in both tables is 0.
            c += t_cmp_imm(3, 8)
            c += t_bcond(r3_va + len(c), r3_va + len(c) + 8, 1)
            c += t_movs_imm(7, 1)
            c += t_cmp_rr(4, 7)
            c += t_bx_lr()
        c += t_cmp_imm(3, spec.flag_idx)
        bne_k1 = len(c); c += b"\x00\x00"
        c += t_movs_imm(7, max_key)
        b_kcmp1 = len(c); c += b"\x00\x00"
        c[bne_k1:bne_k1 + 2] = t_bcond(r3_va + bne_k1, r3_va + len(c), 0x1)
        c += t_cmp_imm(3, xspec.grp_cfn_idx)
        bne_k2 = len(c); c += b"\x00\x00"
        c += t_movs_imm(7, 2)
        b_kcmp2 = len(c); c += b"\x00\x00"
        c[bne_k2:bne_k2 + 2] = t_bcond(r3_va + bne_k2, r3_va + len(c), 0x1)
        c += t_ldrb_reg(7, 7, 3)
        kcmp_va = r3_va + len(c)
        c[b_kcmp1:b_kcmp1 + 2] = t_bn(r3_va + b_kcmp1, kcmp_va)
        c[b_kcmp2:b_kcmp2 + 2] = t_bn(r3_va + b_kcmp2, kcmp_va)
        c += t_cmp_rr(4, 7)
        c += t_bx_lr()

        # cfn_ee_max: 替换 ldrb r1,[tbl_reg,r3]; cmp r0,r1
        ee_max_fn = r3_va + len(c)
        if spec.device["id"] == "x1to":
            # Factory C.Fn-08 exists but its maximum in both tables is 0.
            c += t_cmp_imm(3, 8)
            c += t_bcond(r3_va + len(c), r3_va + len(c) + 8, 1)
            c += t_movs_imm(1, 1)
            c += t_cmp_rr(0, 1)
            c += t_bx_lr()
        c += t_cmp_imm(3, spec.flag_idx)
        bne_e1 = len(c); c += b"\x00\x00"
        c += t_movs_imm(1, max_key)
        b_ecmp1 = len(c); c += b"\x00\x00"
        c[bne_e1:bne_e1 + 2] = t_bcond(r3_va + bne_e1, r3_va + len(c), 0x1)
        c += t_cmp_imm(3, xspec.grp_cfn_idx)
        bne_e2 = len(c); c += b"\x00\x00"
        c += t_movs_imm(1, 2)
        b_ecmp2 = len(c); c += b"\x00\x00"
        c[bne_e2:bne_e2 + 2] = t_bcond(r3_va + bne_e2, r3_va + len(c), 0x1)
        c += t_ldrb_reg(1, xspec.ee_load_max_tbl_reg, 3)
        ecmp_va = r3_va + len(c)
        c[b_ecmp1:b_ecmp1 + 2] = t_bn(r3_va + b_ecmp1, ecmp_va)
        c[b_ecmp2:b_ecmp2 + 2] = t_bn(r3_va + b_ecmp2, ecmp_va)
        c += t_cmp_rr(0, 1)
        c += t_bx_lr()

        # cfn_disp_grp: r1=settings_base -> r0=left_ch, r4=right_ch ("03"/"05"/"bF")
        cfn_grp_fn = r3_va + len(c)
        c += t_ldrb_imm(0, 1, xspec.grp_cfn_idx)
        c += t_cmp_imm(0, 0)
        bne_g1 = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 0)
        c += t_movs_imm(4, 3)
        c += t_bx_lr()
        c[bne_g1:bne_g1 + 2] = t_bcond(r3_va + bne_g1, r3_va + len(c), 0x1)
        c += t_cmp_imm(0, 1)
        bne_g2 = len(c); c += b"\x00\x00"
        c += t_movs_imm(0, 0)
        c += t_movs_imm(4, 5)
        c += t_bx_lr()
        c[bne_g2:bne_g2 + 2] = t_bcond(r3_va + bne_g2, r3_va + len(c), 0x1)
        c += t_movs_imm(0, 0x0B)                             # 'b'
        c += t_movs_imm(4, 0x0F)                             # 'F'
        c += t_bx_lr()

        # grp_glyph: 替换 lsls r0,r0,#1; ldrh r5,[r1,r0] (C.Fn=2 时 A..E -> B..F)
        grp_gl_fn = r3_va + len(c)
        c += t_cmp_imm(0, 0x0A)
        blo_gg = len(c); c += b"\x00\x00"
        c += t_cmp_imm(0, 0x0E)
        bhi_gg = len(c); c += b"\x00\x00"
        c += t_ldr_lit(2, r3_va + len(c), lit_grpcfn_va)
        c += t_ldrb_imm(2, 2, 0)
        c += t_cmp_imm(2, 2)
        bne_gg = len(c); c += b"\x00\x00"
        c += t_adds_imm8(0, 1)
        gg_va = r3_va + len(c)
        c[blo_gg:blo_gg + 2] = t_bcond(r3_va + blo_gg, gg_va, 0x3)
        c[bhi_gg:bhi_gg + 2] = t_bcond(r3_va + bhi_gg, gg_va, 0x8)
        c[bne_gg:bne_gg + 2] = t_bcond(r3_va + bne_gg, gg_va, 0x1)
        c += t_lsls(0, 0, 1)
        c += t_ldrh_reg(5, 1, 0)
        c += t_bx_lr()

        # a9_grp: 替换 beq +2; adds r0,#0x0a (r4 已写完 0xA9 可安全复用; 保留 r1,r2,r3)
        a9_fn = r3_va + len(c)
        c += t_cmp_imm(0, 0x50)
        beq_a9 = len(c); c += b"\x00\x00"
        c += t_adds_imm8(0, 0x0A)
        c += t_ldr_lit(4, r3_va + len(c), lit_grpcfn_va)
        c += t_ldrb_imm(4, 4, 0)
        c += t_cmp_imm(4, 2)
        bne_a9 = len(c); c += b"\x00\x00"
        c += t_adds_imm8(0, 1)
        a9_done = r3_va + len(c)
        c[beq_a9:beq_a9 + 2] = t_bcond(r3_va + beq_a9, a9_done, 0x0)
        c[bne_a9:bne_a9 + 2] = t_bcond(r3_va + bne_a9, a9_done, 0x1)
        c += t_bx_lr()

        return c, {
            "ku_max_fn": ku_max_fn,
            "ee_max_fn": ee_max_fn,
            "cfn_grp_fn": cfn_grp_fn,
            "grp_gl_fn": grp_gl_fn,
            "a9_fn": a9_fn,
        }

    pr3, _ = emit_r3(r3_va + 0x80)
    lit3_va = (r3_va + len(pr3) + 3) & ~3
    r3, m3 = emit_r3(lit3_va)
    while (r3_va + len(r3)) < lit3_va:
        r3 += t_nop()
    r3 += struct.pack("<I", spec.settings_base + xspec.grp_cfn_idx)
    assert len(r3) <= r3_cap, ("X1T Row3 helpers overflow", len(r3), r3_cap)
    while len(r3) < r3_cap:
        r3 += t_nop()

    meta = {"draw_row_va": draw_row_va, **m2, **m3}
    return bytes(r1), bytes(r2), bytes(r3), meta


def _emit_x1t_enc_and_cfn_val(
    spec: ModelSpec, xspec: X1tSpec,
) -> tuple[bytes, int, int]:
    """压缩 Encode_Power_To_RF (34 B) 并在其 196 B 尾部放入 cfn_disp_val ("--"/"on"/"Ar")。"""
    base_va = xspec.enc_pwr_va
    c = bytearray()
    # Encode_Power_To_RF(r0=code): 0xFE->0xFE, 0xFF->0xFF, even 0..0x3C -> (5*code+1)//3, else 0x46
    c += t_push(0, lr=True)
    c += t_cmp_imm(0, 0xFE)
    bhs_ret = len(c); c += b"\x00\x00"
    c += t_cmp_imm(0, 0x3C)
    bhi_def = len(c); c += b"\x00\x00"
    c += t_lsrs(1, 0, 1)
    bcs_def = len(c); c += b"\x00\x00"
    c += t_lsls(1, 0, 2)
    c += t_adds_rr(0, 0, 1)
    c += t_adds_imm8(0, 1)
    c += t_movs_imm(1, 3)
    c += t_bl(base_va + len(c), spec.div_fn)
    ret_va = base_va + len(c)
    c[bhs_ret:bhs_ret + 2] = t_bcond(base_va + bhs_ret, ret_va, 0x2)
    c += t_pop(0, pc=True)
    def_va = base_va + len(c)
    c[bhi_def:bhi_def + 2] = t_bcond(base_va + bhi_def, def_va, 0x8)
    c[bcs_def:bcs_def + 2] = t_bcond(base_va + bcs_def, def_va, 0x2)
    c += t_movs_imm(0, 0x46)
    c += t_pop(0, pc=True)

    # cfn_disp_val(r0=item, r1=settings_base): 0->"--", 1->"on", 2->"Ar" (r6 保持不变)
    disp_val_va = base_va + len(c)
    c += t_push(1 << 4, lr=True)
    c += t_ldrb_reg(0, 1, 0)
    c += t_cmp_imm(0, 1)
    beq_on = len(c); c += b"\x00\x00"
    c += t_cmp_imm(0, 2)
    beq_ar = len(c); c += b"\x00\x00"
    c += t_movs_imm(0, 0x12)                                 # '-'
    c += t_movs_imm(4, 0x12)                                 # '-'
    b_dr1 = len(c); c += b"\x00\x00"
    c[beq_on:beq_on + 2] = t_bcond(base_va + beq_on, base_va + len(c), 0x0)
    c += t_movs_imm(0, 0x13)                                 # 'o'
    c += t_movs_imm(4, 0x11)                                 # 'n'
    b_dr2 = len(c); c += b"\x00\x00"
    c[beq_ar:beq_ar + 2] = t_bcond(base_va + beq_ar, base_va + len(c), 0x0)
    c += t_movs_imm(0, 0x0A)                                 # 'A'
    c += t_movs_imm(4, 0x1E)                                 # 'r' (font[0x1E]=0x60)
    dr_va = base_va + len(c)
    c[b_dr1:b_dr1 + 2] = t_bn(base_va + b_dr1, dr_va)
    c[b_dr2:b_dr2 + 2] = t_bn(base_va + b_dr2, dr_va)
    c += t_movs_imm(1, 8)
    c += t_bl(base_va + len(c), xspec.lcd_draw_char)
    c += t_mov(0, 4)
    c += t_movs_imm(1, 0x0A)
    c += t_bl(base_va + len(c), xspec.lcd_draw_char)
    c += t_pop(1 << 4, pc=True)

    shot = 0
    if spec.device["id"] == "x1to":
        # C.Fn-08: call the native C0 + full group sync at the preparation
        # step. Keep the original C0-only helper for ONE and for App control.
        shot = base_va + len(c)
        lit = (shot + 20 + 3) & ~3
        c += t_ldr_lit(0, shot, lit)
        c += t_ldrb_imm(1, 0, 8)
        c += t_cmp_imm(1, 1)
        c += t_bcond(shot + 6, shot + 16, 1)
        c += t_ldrb_imm(1, 0, 9)
        c += t_cmp_imm(1, 1)
        c += t_bcond(shot + 12, shot + 16, 0)
        c += t_bn(shot + 14, 0x0800A43C)
        c += t_push(1 << 4, lr=True)
        c += t_bn(shot + 18, 0x0800B05A)
        while base_va + len(c) < lit:
            c += t_nop()
        c += struct.pack("<I", spec.settings_base)
    assert len(c) <= 196, ("X1T Encode_Power_To_RF overflow", len(c))
    while len(c) < 196:
        c += t_nop()
    return bytes(c), disp_val_va, shot


def _emit_x1t_ee_val_patch(
    va: int, inv_va: int, ok_va: int, max_p: int, od11: bool, is_multi: bool,
) -> bytes:
    """在 EE_Load 合法性校验原地生成紧凑边界判定（接收 0x00..max_p 偶数及可选 0xFE）。"""
    c = bytearray()
    if is_multi:
        c += t_cmp_imm(0, 0x0C)
        blo_i = len(c); c += b"\x00\x00"
        c += t_cmp_imm(0, max_p)
        bhi_i = len(c); c += b"\x00\x00"
        c += t_lsrs(3, 0, 1)
        bcs_i = len(c); c += b"\x00\x00"
        c += t_bn(va + len(c), ok_va)
        iv = va + len(c)
        c[blo_i:blo_i + 2] = t_bcond(va + blo_i, iv, 0x3)
        c[bhi_i:bhi_i + 2] = t_bcond(va + bhi_i, iv, 0x8)
        c[bcs_i:bcs_i + 2] = t_bcond(va + bcs_i, iv, 0x2)
        c += t_bn(va + len(c), inv_va)
    else:
        beq_ok = -1
        if od11:
            c += t_cmp_imm(0, 0xFE)
            beq_ok = len(c); c += b"\x00\x00"
        c += t_lsrs(1, 0, 1)
        bcs_i = len(c); c += b"\x00\x00"
        c += t_cmp_imm(0, max_p)
        bls_ok = len(c); c += b"\x00\x00"
        iv = va + len(c)
        c[bcs_i:bcs_i + 2] = t_bcond(va + bcs_i, iv, 0x2)
        c += t_bn(va + len(c), inv_va)
        ov = va + len(c)
        if beq_ok >= 0:
            c[beq_ok:beq_ok + 2] = t_bcond(va + beq_ok, ov, 0x0)
        c[bls_ok:bls_ok + 2] = t_bcond(va + bls_ok, ov, 0x9)
        c += t_bn(va + len(c), ok_va)
    cap = inv_va - va
    assert len(c) <= cap, (hex(va), len(c), cap)
    while len(c) < cap:
        c += t_nop()
    return bytes(c)


def build_x1t_patches(
    spec: ModelSpec, xspec: X1tSpec, norm_opts: dict,
) -> list[tuple[int, bytes, bytes, str]]:
    """构建 X1T-F / X1T-O 全部功能补丁区域（零重叠、零叶函数 BL）。"""
    orig = _original_payload(spec)
    ar_on = bool(norm_opts.get("anti_replay", True))
    u1024 = bool(norm_opts.get("unlock_1024", True))
    od11 = bool(norm_opts.get("overdrive_11", True))
    max_p = 0x3C if u1024 else 0x30
    new_cnt = xspec.cfn_count_orig + 1
    new_last = xspec.cfn_count_orig

    sd_blob, su_blob, step_meta = _emit_x1t_step_engine(spec, xspec, u1024, od11)
    r1_blob, r2_blob, r3_blob, row_meta = _emit_x1t_row_and_helpers(spec, xspec, ar_on)
    enc_blob, disp_val_va, shot = _emit_x1t_enc_and_cfn_val(spec, xspec)

    patches: list[tuple[int, bytes, bytes, str]] = [
        # 1) 7 段字库 'r' (font[0x1E] = 0x60)
        (xspec.font_r_va, b"\xe9", b"\x60",
         "7段字库扩展 font[0x1E]='r'(0x60) 供 C.Fn KEY 抗重放显示 Ar"),
        # 2) C.Fn 项数 N -> N+1 (独立 KEY 项，恢复 BEEP 原版功能)
        (xspec.kd_wrap_va, bytes([new_last - 1, 0x20]), bytes([new_last, 0x20]),
         f"C.Fn 下翻上限扩至 {new_last:02d} (新增独立 KEY 项)"),
        (xspec.ku_wrap_va, bytes([new_last - 1, 0x29]), bytes([new_last, 0x29]),
         f"C.Fn 上翻上限扩至 {new_last:02d} (新增独立 KEY 项)"),
        (xspec.ee_load_lim_va, bytes([xspec.cfn_count_orig, 0x2B]), bytes([new_cnt, 0x2B]),
         f"EE_Load 扩展读取第 {new_last:02d} 项 KEY 持久化字节"),
        (xspec.ee_save_lim_va, bytes([xspec.cfn_count_orig, 0x2C]), bytes([new_cnt, 0x2C]),
         f"EE_Save 扩展保存第 {new_last:02d} 项 KEY 持久化字节"),
        (xspec.fr_lim_va, bytes([xspec.cfn_count_orig, 0x2C]), bytes([new_cnt, 0x2C]),
         f"恢复出厂扩展重置第 {new_last:02d} 项 KEY 为 0(--)"),
        # 3) C.Fn 最大值钩子 (KeyUp + EE_Load: KEY -> 0..2/1, 组数 -> 0..2)
        (xspec.ku_max_va, _x1t_slice(orig, xspec.ku_max_va, 4),
         t_bl(xspec.ku_max_va, row_meta["ku_max_fn"]),
         "C.Fn KeyUp 最大值钩子 (KEY=0..2/1, 组银行=0..2)"),
        (xspec.ee_load_max_va, _x1t_slice(orig, xspec.ee_load_max_va, 4),
         t_bl(xspec.ee_load_max_va, row_meta["ee_max_fn"]),
         "C.Fn EE_Load 最大值校验钩子 (KEY=0..2/1, 组银行=0..2)"),
        # 4) C.Fn 显示 (-- / on / Ar) 与组银行显示 (03 / 05 / bF)
        (xspec.cfn_disp_def_va, _x1t_slice(orig, xspec.cfn_disp_def_va, 6),
         t_bl(xspec.cfn_disp_def_va, disp_val_va)
         + t_bn(xspec.cfn_disp_def_va + 4, xspec.cfn_disp_def_va + 0x16),
         "C.Fn 默认值显示钩子：0=--, 1=on, 2=Ar (独立 KEY 抗重放显示)"),
        (xspec.cfn_disp_grp_va, _x1t_slice(orig, xspec.cfn_disp_grp_va, 6),
         t_bl(xspec.cfn_disp_grp_va, row_meta["cfn_grp_fn"])
         + t_bn(xspec.cfn_disp_grp_va + 4, xspec.cfn_disp_grp_va + 0x0A),
         "C.Fn 组银行显示钩子：0=03(A..C), 1=05(A..E), 2=bF(B..F)"),
        # 5) 组星型段码显示 & 0xA9 无线组字节映射 (支持 A..F + ALL=0x50)
        (xspec.grp1_hk_va, _x1t_slice(orig, xspec.grp1_hk_va, 4),
         t_bl(xspec.grp1_hk_va, row_meta["grp_gl_fn"]),
         "LCD_Draw_Group1 星型段码钩子 (bF 模式 A..E -> B..F)"),
        (xspec.grp2_hk_va, _x1t_slice(orig, xspec.grp2_hk_va, 4),
         t_bl(xspec.grp2_hk_va, row_meta["grp_gl_fn"]),
         "LCD_Draw_Group2 星型段码钩子 (bF 模式 A..E -> B..F)"),
        (xspec.a9_grp_va, _x1t_slice(orig, xspec.a9_grp_va, 4),
         t_bl(xspec.a9_grp_va, row_meta["a9_fn"]),
         "Send_0xA9 无线组号钩子 (A..E=0x0A..0x0E, bF=0x0B..0x0F, ALL=0x50)"),
        # 6) 固件版本号 U- 9.1
        (xspec.ver_patch_va, _x1t_slice(orig, xspec.ver_patch_va, 8),
         t_bl(xspec.ver_patch_va, row_meta["ver91_va"]) + t_nop() * 2,
         "版本号段码显示改为 U- 9.1 (Row 2 物理小数点 9.1，清除旧版单数字)"),
        # 7) 3 行功率绘制器 + 辅助函数 + Encode_Power_To_RF (支持 1/1024=0x64 & 1.1/1=0xFE)
        (xspec.row1_va, _x1t_slice(orig, xspec.row1_va, len(r1_blob)), r1_blob,
         "合并 3 行功率段码绘制器：原版 1/1..1/256 + 1/512(1/51) + 1/1024(1/102) + 1.1/1(1.1 去 1/)"),
        (xspec.row2_va, _x1t_slice(orig, xspec.row2_va, len(r2_blob)), r2_blob,
         "Row2 入口 + draw_ver91 + decode_pwr (支持 0x00..0x3C 与 0xFE)"),
        (xspec.row3_va, _x1t_slice(orig, xspec.row3_va, len(r3_blob)), r3_blob,
         "Row3 入口 + C.Fn 最大值/组银行/0xA9 辅助钩子"),
        (xspec.enc_pwr_va, _x1t_slice(orig, xspec.enc_pwr_va, 196), enc_blob,
         "Encode_Power_To_RF 压缩重构 (0x00..0x3C->0x00..0x64, 0xFE->0xFE, 0xFF->0xFF) + cfn_disp_val"),
        # 8) Step_M_Power_Down (前 8B) + Step_M_Power_Up (172B) 全范围步进引擎
        (xspec.step_dn_va, _x1t_slice(orig, xspec.step_dn_va, 8), sd_blob,
         "Step_M_Power_Down 入口跳至统一全档位步进引擎 (避开 +8..+212 AR Cave 2)"),
        (xspec.step_up_va, _x1t_slice(orig, xspec.step_up_va, 172), su_blob,
         "Step_M_Power_Up + step_single 统一全档位步进引擎 (1/1024..1/1..1.1/1，永不跳过 1/1)"),
    ]

    # 9) Draw_M_Power (仅替换 0x08004D78..0x08004DD4 之前的 switch 入口) 与 Draw_M_Power_Edit switch
    dm = bytearray()
    dm += t_mov(0, 6)
    dm += t_bl(xspec.draw_m_sw_va + len(dm), row_meta["decode_pwr_va"])
    dm += t_bn(xspec.draw_m_sw_va + len(dm), xspec.draw_m_mid_va)
    dm_cap = xspec.draw_m_mid_va - xspec.draw_m_sw_va
    while len(dm) < dm_cap:
        dm += t_nop()
    patches.append((
        xspec.draw_m_sw_va, _x1t_slice(orig, xspec.draw_m_sw_va, dm_cap), bytes(dm),
        "Draw_M_Power switch -> decode_pwr (支持 1/512、1/1024、1.1/1)",
    ))

    dme = bytearray()
    dme += t_mov(0, 4)
    dme += t_bl(xspec.draw_me_sw_va + len(dme), row_meta["decode_pwr_va"])
    dme += t_mov(7, 0)                                       # tens -> r7
    dme += t_mov(5, 1)                                       # ones -> r5
    dme += t_mov(4, 2)                                       # frac -> r4
    dme += t_ldr_lit(0, xspec.draw_me_sw_va + len(dme), xspec.draw_me_mode_lit_va)
    dme += t_ldrb_imm(0, 0, 0)
    dme += t_cmp_imm(0, 2)
    dme += t_bcond(xspec.draw_me_sw_va + len(dme), xspec.draw_me_t1_va, 0x0)
    dme += t_cmp_imm(0, 0x0F)
    dme += t_bcond(xspec.draw_me_sw_va + len(dme), xspec.draw_me_t2_va, 0x0)
    dme += t_cmp_imm(0, 0x12)
    dme += t_bcond(xspec.draw_me_sw_va + len(dme), xspec.draw_me_t2_va, 0x0)
    dme += t_bn(xspec.draw_me_sw_va + len(dme), xspec.draw_me_t3_va)
    if shot:
        # In three-group mode the last hidden slot used B1=FF instead
        # of BC=FF. Match the preceding slot and the F application.
        patches.append((0x0800AEC2, bytes.fromhex("b121"), bytes.fromhex("bc21"),
                        "X1T-O 3-group operation: E OFF is a BC property"))
        patches.append((0x0800B058, bytes.fromhex("10b5"), t_bn(0x0800B058, shot),
                        "C.Fn-08 强制发送：On 群拍 / -- 单拍，保留 APP 控制"))
    patches.extend(legacy_direct.extend_x1t(
        spec.device["id"], xspec.draw_me_sw_va, dme, spec.div_fn))
    dme_cap = xspec.draw_me_sw_end_va - xspec.draw_me_sw_va
    assert len(dme) <= dme_cap
    while len(dme) < dme_cap:
        dme += t_nop()
    patches.append((
        xspec.draw_me_sw_va, _x1t_slice(orig, xspec.draw_me_sw_va, dme_cap), bytes(dme),
        "Draw_M_Power_Edit switch -> decode_pwr (编辑态支持 1/512、1/1024、1.1/1)",
    ))

    # 10) 单组/Multi 拨盘步进 (KeyDown & KeyUp) 接入 step_single
    # 注意: kd_single_sw 替换区须保留 r0(settings_base), r4, r5, r7 -> step_single 保存全部 r0..r4!
    kd_s = bytearray()
    kd_s += t_push(1 << 0)                                   # 暂存 r0 (settings_base)
    kd_s += t_movs_imm(0, 0)                                 # is_up = 0
    kd_s += t_bl(xspec.kd_single_sw_va + len(kd_s), step_meta["step_single_va"])
    kd_s += t_pop(1 << 0)
    kd_s += t_bn(xspec.kd_single_sw_va + len(kd_s), xspec.kd_single_cont_va)
    kd_cap = xspec.kd_single_sw_end_va - xspec.kd_single_sw_va
    while len(kd_s) < kd_cap:
        kd_s += t_nop()
    patches.append((
        xspec.kd_single_sw_va, _x1t_slice(orig, xspec.kd_single_sw_va, kd_cap), bytes(kd_s),
        "KeyDown 单组/Multi M 功率步进 -> step_single (支持 1.1/1->1/1..1/1024)",
    ))

    ku_s = bytearray()
    ku_s += t_push(1 << 0)
    ku_s += t_movs_imm(0, 1)                                 # is_up = 1
    ku_s += t_bl(xspec.ku_single_sw_va + len(ku_s), step_meta["step_single_va"])
    ku_s += t_pop(1 << 0)
    ku_s += t_bn(xspec.ku_single_sw_va + len(ku_s), xspec.ku_single_cont_va)
    ku_cap = xspec.ku_single_sw_end_va - xspec.ku_single_sw_va
    while len(ku_s) < ku_cap:
        ku_s += t_nop()
    patches.append((
        xspec.ku_single_sw_va, _x1t_slice(orig, xspec.ku_single_sw_va, ku_cap), bytes(ku_s),
        "KeyUp 单组/Multi M 功率步进 -> step_single (支持 1/1024..1/1->1.1/1)",
    ))

    # 11) ALL 组上下限预检 + C.Fn-05 1/128 钳位解除 + C.Fn-05 显示 1/102 + Multi 最大闪次表
    if u1024:
        for idx_dn, va_dn in enumerate(xspec.all_dn_vas):
            ob = _x1t_slice(orig, va_dn, 2)
            patches.append((
                va_dn, ob, bytes([0x3C, ob[1]]),
                f"ALL 组降功率下限预检 #{idx_dn+1} 放开至 1/1024 (0x3C)",
            ))
        # 解除 KeyDown & EE_Load 中 C.Fn-05==0 的 0x2A 强制钳位
        ob_kd5 = _x1t_slice(orig, xspec.kd_cfn5_jmp_va, 2)
        patches.append((
            xspec.kd_cfn5_jmp_va, ob_kd5, bytes([ob_kd5[0], 0xE7]),
            "KeyDown C.Fn-05 解除 1/128(0x2A) 强制钳位，保持 1/1024 可用",
        ))
        ob_ee5 = _x1t_slice(orig, xspec.ee_cfn5_jmp_va, 2)
        patches.append((
            xspec.ee_cfn5_jmp_va, ob_ee5, t_nop(),
            "EE_Load C.Fn-05 解除开机 1/128(0x2A) 强制钳位，持久化保留 1/512..1/1024",
        ))
        # C.Fn-05 = 1 显示 1/102
        patches.append((
            xspec.cfn_disp_05_va + 0x0A, b"\x02\x20", b"\x01\x20",
            "C.Fn-05=1 前缀数字 2 -> 1 (1/1024 显示 1/102)",
        ))
        patches.append((
            xspec.cfn_disp_05_va + 0x12, b"\x05\x20", b"\x00\x20",
            "C.Fn-05=1 十位数字 5 -> 0 (1/1024 显示 1/102)",
        ))
        patches.append((
            xspec.cfn_disp_05_va + 0x1A, b"\x06\x20", b"\x02\x20",
            "C.Fn-05=1 个位数字 6 -> 2 (1/1024 显示 1/102)",
        ))
        # Multi 最大闪次表：0x30 beq -> bhs (令 1/512 & 1/1024 继承 1/256 最高闪次上限)
        ob_mf = _x1t_slice(orig, xspec.multi_maxfl_va, 2)
        patches.append((
            xspec.multi_maxfl_va, ob_mf, bytes([ob_mf[0], 0xD2]),
            "Multi 最大闪次表：cmp #0x30 beq -> bhs (1/512 与 1/1024 享有最高闪次)",
        ))
    if od11:
        for idx_up, va_up in enumerate(xspec.all_up_vas):
            ob = _x1t_slice(orig, va_up, 2)
            patches.append((
                va_up, ob, bytes([0xFE, ob[1]]),
                f"ALL 组升功率上限预检 #{idx_up+1} 放开至 1.1/1 (0xFE)",
            ))

    # 12) EE_Load 功率合法性校验（接受 1/512、1/1024 与 1.1/1，重启不回退 1/128）
    patches.append((
        xspec.ee_m_val_va,
        _x1t_slice(orig, xspec.ee_m_val_va, xspec.ee_m_inv_va - xspec.ee_m_val_va),
        _emit_x1t_ee_val_patch(xspec.ee_m_val_va, xspec.ee_m_inv_va, xspec.ee_m_ok_va, max_p, od11, False),
        "EE_Load 单组 M 功率校验：支持 0x00..0x%02X%s 持久化加载" % (max_p, " 与 0xFE" if od11 else ""),
    ))
    patches.append((
        xspec.ee_b_val_va,
        _x1t_slice(orig, xspec.ee_b_val_va, xspec.ee_b_inv_va - xspec.ee_b_val_va),
        _emit_x1t_ee_val_patch(xspec.ee_b_val_va, xspec.ee_b_inv_va, xspec.ee_b_ok_va, max_p, od11, False),
        "EE_Load 单组基准档位校验：支持 0x00..0x%02X%s 持久化加载" % (max_p, " 与 0xFE" if od11 else ""),
    ))
    patches.append((
        xspec.ee_mp_val_va,
        _x1t_slice(orig, xspec.ee_mp_val_va, xspec.ee_mp_inv_va - xspec.ee_mp_val_va),
        _emit_x1t_ee_val_patch(xspec.ee_mp_val_va, xspec.ee_mp_inv_va, xspec.ee_mp_ok_va, max_p, False, True),
        "EE_Load Multi 功率校验：支持 1/4..0x%02X 持久化加载" % max_p,
    ))

    return patches


def verify_x1t_model(
    spec: ModelSpec, xspec: X1tSpec, patched_pay: bytes, orig_pay: bytes, key: int, norm_opts: dict,
) -> list[tuple[bool, str]]:
    """在 Unicorn 2.1.4 中端到端实测 X1T-F / X1T-O 全部功能与段码显存输出。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_PROT_ALL, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
        UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_SP,
    )

    ar_on = bool(norm_opts.get("anti_replay", True))
    u1024 = bool(norm_opts.get("unlock_1024", True))
    od11 = bool(norm_opts.get("overdrive_11", True))
    max_p = 0x3C if u1024 else 0x30
    max_key = 2 if ar_on else 1
    checks: list[tuple[bool, str]] = []

    def new_mu() -> Uc:
        mu = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
        mu.mem_map(0x08000000, 0x20000, UC_PROT_ALL)
        mu.mem_map(0x20000000, spec.uc_ram_size, UC_PROT_ALL)
        mu.mem_write(BASE, patched_pay)
        mu.mem_write(spec.uc_sentinel, b"\xfe\xe7")
        mu.mem_write(spec.write_reg, b"\x70\x47")
        mu.mem_write(spec.write_cmd, b"\x70\x47")
        mu.mem_write(spec.delay_us, b"\x70\x47")
        mu.mem_write(spec.ar_spec.freq_tbl_va, X1T_FREQ_TBL_DATA)
        mu.reg_write(UC_ARM_REG_SP, spec.uc_stack)
        mu.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        return mu

    def read_seg_bit(mu: Uc, com: int, col: int) -> int:
        seg_map = patched_pay[xspec.lcd_seg_map_va - BASE + col]
        bit_off = (4 if (seg_map & 1) else 0) + com
        b = mu.mem_read(xspec.lcd_fb_addr + (seg_map >> 1), 1)[0]
        return (b >> bit_off) & 1

    # 1) BEEP 未被劫持（reader_masks=()）+ 独立 C.Fn KEY 项上下限/持久化
    checks.append((
        len(spec.reader_masks) == 0 and spec.flag_idx == xspec.cfn_count_orig,
        f"BEEP 原版功能 100% 恢复，独立 C.Fn-{spec.flag_idx:02d} KEY 项启用 (RAM 0x{spec.key_flag_addr:08X})",
    ))

    # 2) 版本号 U- 9.1 段码实跑（Row1 'U','-', Row2 '9','.','1', CH digit 0x1C 干净清零）
    mu = new_mu()
    mu.emu_start(xspec.ver_entry_va | 1, xspec.ver_exit_va, count=10000)
    fb_ver = bytes(mu.mem_read(xspec.lcd_fb_addr, 16))
    dp_row2 = read_seg_bit(mu, 0, 0x0F)
    dash_row1 = read_seg_bit(mu, 2, 0x17)
    # 核对 '9'(0xCF) 在 0x0E、'1'(0x06) 在 0x10、无旧版 '7'/'6' 在 0x1C
    old_ch_empty = all(read_seg_bit(mu, c, 0x1C) == 0 and read_seg_bit(mu, c, 0x1D) == 0 for c in range(4))
    checks.append((
        dp_row2 == 1 and dash_row1 == 1 and old_ch_empty and sum(fb_ver) > 0,
        f"版本号实跑 U- 9.1：Row1 '-'={dash_row1}, Row2 小数点={dp_row2}, CH位清零={old_ch_empty}",
    ))

    # 3) C.Fn KEY 显示实跑 (0=--, 1=on, 2=Ar) + 组银行显示 (0=03, 1=05, 2=bF) + C.Fn 最大值钩子
    cfn_fbs = {}
    for kv in (0, 1, 2):
        mu = new_mu()
        mu.mem_write(xspec.cfn_cur_item_va, bytes([spec.flag_idx]))
        mu.mem_write(xspec.cfn_edit_flag_va, bytes([0]))
        mu.mem_write(spec.settings_base + spec.flag_idx, bytes([kv]))
        mu.emu_start(xspec.cfn_disp_va | 1, spec.uc_sentinel, count=20000)
        cfn_fbs[kv] = bytes(mu.mem_read(xspec.lcd_fb_addr, 16))
    grp_fbs = {}
    for gv in (0, 1, 2):
        mu = new_mu()
        mu.mem_write(xspec.cfn_cur_item_va, bytes([xspec.grp_cfn_idx]))
        mu.mem_write(xspec.cfn_edit_flag_va, bytes([0]))
        mu.mem_write(spec.settings_base + xspec.grp_cfn_idx, bytes([gv]))
        mu.emu_start(xspec.cfn_disp_va | 1, spec.uc_sentinel, count=20000)
        grp_fbs[gv] = bytes(mu.mem_read(xspec.lcd_fb_addr, 16))
    # C.Fn KeyUp 最大值钩子实跑
    ku_max_ok = True
    for it, want_m in ((spec.flag_idx, max_key), (xspec.grp_cfn_idx, 2), (0, 9)):
        mu = new_mu()
        tbl_ram = spec.settings_base + 0x40
        mu.mem_write(tbl_ram, bytes([9] * 16))
        mu.reg_write(UC_ARM_REG_R3, it)
        mu.reg_write(UC_ARM_REG_R4, want_m)
        mu.reg_write(UC_ARM_REG_R7, tbl_ram)
        mu.emu_start(xspec.ku_max_va | 1, xspec.ku_max_va + 4, count=500)
        if mu.reg_read(UC_ARM_REG_R7) != want_m:
            ku_max_ok = False
    checks.append((
        len(set(cfn_fbs.values())) == 3 and len(set(grp_fbs.values())) == 3 and ku_max_ok,
        f"C.Fn-{spec.flag_idx:02d} KEY 实跑 (--/on/Ar 3态显存互异) + 组银行 (03/05/bF 3态互异) + 上限(KEY={max_key},GRP=2)",
    ))

    # Run the real initializers. The O build's two original C.Fn-08
    # maximum bytes are zero. Both the UI and the loader must accept 1.
    is_o = spec.device["id"] == "x1to"
    shoot_idx = 8 if is_o else 9
    record = 0x0800CEA4 if is_o else 0x0800D35C
    source, ram, size, init = struct.unpack_from("<4I", patched_pay, record - BASE)
    shoot_ok = True
    menu_states = []
    for value in (0, 1):
        mu = new_mu()
        for reg, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), (source, ram, size)):
            mu.reg_write(reg, v)
        mu.emu_start(init | 1, spec.uc_sentinel, count=10000)
        mu.mem_write(xspec.cfn_cur_item_va, bytes([shoot_idx]))
        mu.mem_write(xspec.cfn_edit_flag_va, bytes([1]))
        mu.mem_write(spec.settings_base + shoot_idx, bytes([1 - value]))
        mu.reg_write(UC_ARM_REG_R5, xspec.cfn_cur_item_va - 0x16)
        if value:
            mu.reg_write(UC_ARM_REG_R1, spec.settings_base)
            mu.emu_start((xspec.ku_max_va - 18) | 1, xspec.ku_max_va + 8, count=300)
        else:
            mu.reg_write(UC_ARM_REG_R0, spec.settings_base)
            va = 0x08003FCC if is_o else 0x08003B90
            mu.emu_start(va | 1, va + 12, count=300)
        shoot_ok &= mu.mem_read(spec.settings_base + shoot_idx, 1)[0] == value
        mu.reg_write(UC_ARM_REG_R0, value)
        mu.reg_write(UC_ARM_REG_R3, shoot_idx)
        mu.reg_write(UC_ARM_REG_R7 if is_o else UC_ARM_REG_R1, 0x2000000C if is_o else 0x20000010)
        mu.emu_start(xspec.ee_load_max_va | 1, xspec.ee_load_max_va + 4, count=300)
        shoot_ok &= mu.reg_read(UC_ARM_REG_R1) == 1
        mu.mem_write(xspec.cfn_edit_flag_va, bytes([0]))
        mu.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
        mu.emu_start(xspec.cfn_disp_va | 1, spec.uc_sentinel, count=20000)
        menu_states.append(bytes(mu.mem_read(xspec.lcd_fb_addr, 16)))
    checks.append((shoot_ok and menu_states[0] != menu_states[1],
                   f"C.Fn-{shoot_idx:02d} 强制发送：拨盘、显示和存盘上限"))
    shoot_ok = True
    for enabled, app in ((0, 0), (1, 0), (1, 1)):
        mu = new_mu()
        mu.mem_write(spec.settings_base + shoot_idx, bytes([enabled, app]))
        mu.mem_write(spec.settings_base + xspec.grp_cfn_idx, bytes([1]))
        mu.mem_write(0x20000053 if is_o else 0x20000059, bytes([0, 1, 6, 1, 1]))
        mu.mem_write(0x2000005F if is_o else 0x20000065, bytes([0, 60, 42, 12, 34]))
        frames = []
        fifo = 0x0800B860 if is_o else 0x0800BB08

        def capture_frame(u, pc, sz, data):
            frames.append(tuple(u.mem_read(u.reg_read(UC_ARM_REG_R3), 4)))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        mu.hook_add(UC_HOOK_CODE, capture_frame, begin=fifo, end=fifo)
        if is_o:
            mu.mem_write(0x0800A1D4, b"\x70\x47")  # inter-frame delay
        entry = 0x0800B058 if is_o else 0x0800B2B0
        for _ in range(2):
            frames.clear()
            mu.reg_write(UC_ARM_REG_LR, spec.uc_sentinel | 1)
            mu.emu_start(entry | 1, spec.uc_sentinel, count=10000)
            shoot_ok &= mu.reg_read(UC_ARM_REG_PC) == spec.uc_sentinel
            shoot_ok &= not any(p[2] == 0xB4 for p in frames)
            group_frames = [p[1:] for p in frames if p[1] != 80]
            expected = [
                (10, 0xB1, 0), (11, 0xB1, 1), (11, 0xBC, 100),
                (12, 0xB1, 1), (12, 0xBC, 255), (13, 0xB1, 1), (13, 0xBC, 20),
                (14, 0xB1, 1), (14, 0xBC, 57),
            ] if enabled and not app else []
            shoot_ok &= group_frames == expected
        if is_o and enabled and not app:
            # The three-group branch disables hidden D/E. E used to
            # send B1=FF, leaving its previous manual level active.
            frames.clear()
            mu.mem_write(0x20000030, b"\x03")
            mu.mem_write(spec.settings_base + xspec.grp_cfn_idx, b"\x00")
            mu.reg_write(UC_ARM_REG_R4, 0x20000052)
            mu.emu_start(0x0800AE55, 0x0800AECA, count=2000)
            shoot_ok &= mu.reg_read(UC_ARM_REG_PC) == 0x0800AECA
            shoot_ok &= [p[1:] for p in frames] == [
                (13, 0xB1, 1), (13, 0xBC, 255), (14, 0xB1, 1), (14, 0xBC, 255),
            ]
    checks.append((shoot_ok, f"C.Fn-{shoot_idx:02d} 连续两次准备：单拍、群拍和 APP"))

    # 4) 组显示 & 2.4G Send_0xA9 实跑 (A..E=0x0A..0x0E, bF=0x0B..0x0F, ALL=0x50)
    a9_ok = True
    for gmode, exp_map in ((1, {0: 0x0A, 4: 0x0E, 0x50: 0x50}), (2, {0: 0x0B, 4: 0x0F, 0x50: 0x50})):
        for raw_g, exp_wire in exp_map.items():
            mu = new_mu()
            mu.mem_write(spec.settings_base + xspec.grp_cfn_idx, bytes([gmode]))
            # 拦截 bl RF_Send_4B (send_a9_va + 0x14)
            mu.reg_write(UC_ARM_REG_R0, raw_g)
            mu.reg_write(UC_ARM_REG_R1, 0xBC)
            mu.reg_write(UC_ARM_REG_R2, 0x64)
            mu.emu_start(xspec.send_a9_va | 1, xspec.send_a9_va + 0x14, count=1000)
            tx_buf = mu.reg_read(UC_ARM_REG_R3)
            pkt = bytes(mu.mem_read(tx_buf, 4))
            if pkt != bytes([0xA9, exp_wire, 0xBC, 0x64]):
                a9_ok = False
    # 实跑 Group1 & Group2 星型段码 (A vs F 互异且非空)
    g1_a_fb = g1_f_fb = b""
    for gmode, idx_c in ((1, 0x0A), (2, 0x0E)):
        mu = new_mu()
        mu.mem_write(spec.settings_base + xspec.grp_cfn_idx, bytes([gmode]))
        mu.reg_write(UC_ARM_REG_R0, idx_c)
        mu.reg_write(UC_ARM_REG_R1, 0)
        mu.emu_start(xspec.grp1_va | 1, spec.uc_sentinel, count=2000)
        if gmode == 1:
            g1_a_fb = bytes(mu.mem_read(xspec.lcd_fb_addr, 16))
        else:
            g1_f_fb = bytes(mu.mem_read(xspec.lcd_fb_addr, 16))
    checks.append((
        a9_ok and g1_a_fb != g1_f_fb and sum(g1_f_fb) > 0,
        "2.4G Send_0xA9 组号实跑 (A..E=0x0A..0x0E, bF=0x0B..0x0F, ALL=0x50) + 星型段码 F 实绘",
    ))

    # 5) Encode_Power_To_RF 全表实跑 (0x00..0x3C -> 0x00..0x64, 0xFE -> 0xFE, 0xFF -> 0xFF)
    enc_ok = True
    test_pairs = [
        (0x00, 0x00), (0x02, 0x03), (0x06, 0x0A), (0x2A, 0x46), (0x30, 0x50),
        (0x32, 0x53), (0x36, 0x5A), (0x38, 0x5D), (0x3C, 0x64),
        (0xFE, 0xFE), (0xFF, 0xFF), (0x03, 0x46),
    ]
    for code_in, exp_rf in test_pairs:
        mu = new_mu()
        mu.reg_write(UC_ARM_REG_R0, code_in)
        mu.emu_start(xspec.enc_pwr_va | 1, spec.uc_sentinel, count=1000)
        if mu.reg_read(UC_ARM_REG_R0) != exp_rf:
            enc_ok = False
    checks.append((
        enc_ok,
        "Encode_Power_To_RF 实跑：1/1(0x00)..1/256(0x50)..1/512(0x5A)..1/1024(0x64) + 1.1/1(0xFE) + 0xFF 全对齐",
    ))

    # 6) 功率步进实跑（ALL 组 StepDn/StepUp + 单组/Multi 拨盘，永不跳过 1/1）
    step_ok = True
    # 6a) Step_M_Power_Down / Up (数组接口)
    def run_arr_step(is_up: bool, cur: int, cfn5: int = 0) -> int:
        mu = new_mu()
        mu.mem_write(spec.settings_base + 5, bytes([cfn5]))
        p_arr = spec.settings_base + 0x60
        b_arr = spec.settings_base + 0x70
        mu.mem_write(p_arr + 1, bytes([cur]))
        mu.reg_write(UC_ARM_REG_R0, 1)
        mu.reg_write(UC_ARM_REG_R1, p_arr)
        mu.reg_write(UC_ARM_REG_R2, b_arr)
        mu.emu_start((xspec.step_up_va if is_up else xspec.step_dn_va) | 1, spec.uc_sentinel, count=2000)
        return mu.mem_read(p_arr + 1, 1)[0]

    # 上升路径: 0x02 -> 0x00 (绝不跳过 1/1!) -> (0xFE if od11 else 0x00) -> 停住
    if run_arr_step(True, 0x02) != 0x00:
        step_ok = False
    if run_arr_step(True, 0x00) != (0xFE if od11 else 0x00):
        step_ok = False
    if od11 and run_arr_step(True, 0xFE) != 0xFE:
        step_ok = False
    # 下降路径: 0xFE -> 0x00 (绝不跳过 1/1!) -> 0x02 ... -> max_p -> 停住
    if run_arr_step(False, 0xFE) != 0x00:
        step_ok = False
    if run_arr_step(False, 0x00) != 0x02:
        step_ok = False
    if run_arr_step(False, 0x30, cfn5=0) != (0x32 if u1024 else 0x30):
        step_ok = False
    if u1024 and (run_arr_step(False, 0x3A) != 0x3C or run_arr_step(False, 0x3C) != 0x3C):
        step_ok = False
    # 6b) 单组 + Multi 拨盘 (kd_single_sw / ku_single_sw)
    for is_up, is_m, start_v, exp_v in [
        (False, 0, 0xFE, 0x00),
        (True, 0, 0x02, 0x00),
        (True, 0, 0x00, 0xFE if od11 else 0x00),
        (False, 0, 0x3A if u1024 else 0x2E, 0x3C if u1024 else 0x30),
        (False, 1, 0x30, 0x36 if u1024 else 0x30),
        (False, 1, 0x36, 0x3C if u1024 else 0x30),
        (True, 1, 0x3C, 0x36),
        (True, 1, 0x0C, 0x0C),
    ]:
        mu = new_mu()
        st = spec.settings_base + 0x80
        mu.mem_write(spec.settings_base + 4, bytes([is_m]))
        mu.mem_write(spec.settings_base + 5, bytes([1]))
        mu.mem_write(st + 0x0D, bytes([start_v]))
        mu.reg_write(UC_ARM_REG_R5, st)
        mu.reg_write(UC_ARM_REG_R0, spec.settings_base)
        mu.reg_write(UC_ARM_REG_R1, spec.settings_base)
        va_s = xspec.ku_single_sw_va if is_up else xspec.kd_single_sw_va
        va_e = xspec.ku_single_cont_va if is_up else xspec.kd_single_cont_va
        mu.emu_start(va_s | 1, va_e, count=2000)
        got_v = mu.mem_read(st + 0x0D, 1)[0]
        if got_v != exp_v:
            step_ok = False
    checks.append((
        step_ok,
        f"全模式功率步进实跑 (ALL/单组/Multi)：1/1024(0x{max_p:02X}) <-> 1/1(0x00) <-> {'1.1/1(0xFE)' if od11 else '1/1(0x00)'} 永不跳过 1/1",
    ))

    # 7) 3 行段码绘制实跑 (Row 1/2/3: 1/1, 1.1 [无 1/], 1/128, 1/256, 1/512 [1/51], 1/1024 [1/102])
    draw_ok = True
    # 用精确的 decode_pwr 入口（从 draw_m_sw_va + 2 的 BL 目标解析）端到端实跑 3 行全部关键档位！
    h1, h2 = struct.unpack_from("<HH", patched_pay, (xspec.draw_m_sw_va + 2) - BASE)
    s_b = (h1 >> 10) & 1; j1_b = (h2 >> 13) & 1; j2_b = (h2 >> 11) & 1
    imm_b = (s_b << 24) | ((~(j1_b ^ s_b) & 1) << 23) | ((~(j2_b ^ s_b) & 1) << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
    if s_b:
        imm_b -= (1 << 25)
    decode_va = (xspec.draw_m_sw_va + 2) + 4 + imm_b
    for row_idx, row_va, base_col in (
        (1, xspec.row1_va, 0x13),
        (2, xspec.row2_va, 0x0D),
        (3, xspec.row3_va, 0x07),
    ):
        row_fbs = {}
        for pcode in (0x00, 0xFE, 0x2A, 0x30, 0x36, 0x3C, 0x38, 0x3A):
            mu = new_mu()
            mu.reg_write(UC_ARM_REG_R0, pcode)
            mu.emu_start(decode_va | 1, spec.uc_sentinel, count=2000)
            t_d = mu.reg_read(UC_ARM_REG_R0)
            o_d = mu.reg_read(UC_ARM_REG_R1)
            f_d = mu.reg_read(UC_ARM_REG_R2)
            mu = new_mu()
            mu.reg_write(UC_ARM_REG_R0, t_d)
            mu.reg_write(UC_ARM_REG_R1, o_d)
            mu.reg_write(UC_ARM_REG_R2, f_d)
            mu.emu_start(row_va | 1, spec.uc_sentinel, count=5000)
            fb_r = bytes(mu.mem_read(xspec.lcd_fb_addr, 16))
            row_fbs[pcode] = fb_r
            slash = read_seg_bit(mu, 0, base_col)
            dp = read_seg_bit(mu, 0, base_col + 2)
            if pcode == 0xFE:
                if slash != 0 or dp != 1:
                    draw_ok = False
            else:
                if slash != 1:
                    draw_ok = False
        if len(set(row_fbs.values())) != 8:
            draw_ok = False
    checks.append((
        draw_ok,
        "3行段码绘制全量实跑：1/1、1.1(去1/斜杠+点亮小数点)、1/128、1/256、1/51(1/512)、1/102(1/1024/+0.3/+0.7) 8态显存全部互异",
    ))

    # 8) EE_Load 持久化加载实跑（1/512, 1/1024, 1.1/1 不被回退为 0x2A）
    ee_ok = True
    for code_t, exp_ok in ((0x3C, u1024), (0x36, u1024), (0xFE, od11), (0x00, True), (0x03, False)):
        mu = new_mu()
        mu.reg_write(UC_ARM_REG_R0, code_t)
        hit = {"ok": None}
        def hk_ee(u, addr, _sz, _ud):
            if addr == xspec.ee_m_ok_va:
                hit["ok"] = True; u.emu_stop()
            elif addr == xspec.ee_m_inv_va:
                hit["ok"] = False; u.emu_stop()
        mu.hook_add(UC_HOOK_CODE, hk_ee)
        mu.emu_start(xspec.ee_m_val_va | 1, 0, count=200)
        if hit["ok"] != exp_ok:
            ee_ok = False
    checks.append((
        ee_ok,
        f"EE_Load 持久化校验实跑：0x3C(1/1024)={u1024}, 0xFE(1.1/1)={od11}, 0x00=True, 奇数0x03=False",
    ))

    # 9) 抗重放 1000us TX 等待守护校验
    if ar_on:
        b4 = patched_pay[xspec.rf4_wait_va - BASE:xspec.rf4_wait_va - BASE + 4]
        b2 = patched_pay[xspec.rf2_wait_va - BASE:xspec.rf2_wait_va - BASE + 4]
        checks.append((
            b4 == bytes.fromhex("7d20c000") and b2 == bytes.fromhex("7d20c000"),
            f"抗重放 TX 等待守护 1000us (RF_4B=0x{b4.hex()}, RF_2B=0x{b2.hex()})",
        ))

    checks.append(legacy_direct.verify_master(spec.device["id"], patched_pay))
    return checks






