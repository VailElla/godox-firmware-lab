# -*- coding: utf-8 -*-
"""Godox 全系 ARM 闪光灯与外拍灯「多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5)」统一接收引擎公共定义。

协议规范（与 ``keypatch/x3c_canon_ttl.py`` 完全一致，并扩展多品牌高 4 位标识）
----------------------------------------------------------------------------
所有帧均经标准 Godox 2.4G 属性包 ``[0xA9, group, key, val]`` 传输，天然继承私有同步字
``KEY ^ eff_id`` 与 12B SPECK-64/128 三层抗重放加密：

* ``0xE0`` (``group=0x50``): 会话头
  - ``bits 7..4``: 品牌协议 ID（``1``=Canon, ``2``=Sony, ``3``=Nikon, ``4``=Fuji, ``5``=OM, ``6``=Leica）
  - ``bit 3``: ``cam_fec_applied``
  - ``bit 2``: ``2nd_curtain``
  - ``bit 1``: ``gr_mode``
  - ``bit 0``: ``is_hss``
* ``0xE1`` (``group=0x50``): 原版同步/预闪线码（Normal ``0x3D``, 2nd ``0x2D``, HSS ``0x25``,
  Pre ``0x23/0x63/0xA3/0xE3/0x05``）
* ``0xE2`` / ``0xE3`` / ``0xE4`` (``group=0x0A..0x0E``): 原版 ``pre_ref`` / ``raw_b0`` / ``fec`` 遥测字节
* ``0xE5``:
  - 当 ``group == 0x50``: 活跃预闪组掩码（记录 ``mask`` 状态，**绝不覆盖** TTL 功率）；
  - 当 ``group != 0x50`` (已通过原版/16 组过滤，匹配本灯组 ``0x0A..0x0F`` / ``0x00..0x09``):
    经 32-bit 有符号饱和运算、零机身偏置的统一 8 units/EV 有效能量 ``eff_b0``
    (``0x00..0xFF``，``0xC0``=1/1, ``0xA0``=1/16, ``0x80``=1/256, ``0x70``=1/1024, ``0x58``=1/8192)。
    接收端将 ``eff_b0`` 无截断路由至原版 ``case 0xB9`` TTL 功率路径，并将灯端品牌解码路径
    同步至 8 units/EV（``brand_ram = 1``），确保 Canon / Sony / Nikon / Fuji / OM / Leica
    任意卡口引闪器发来的 ``0xE5`` 均按统一 8 units/EV 精准执行；切回标准原版协议时，
    原版 ``0xC0`` + ``0xB9`` 100% 保持原版行为零回归。

紧凑 4 字节 RAM 状态块布局（``nttl_state_ram``，所有支持记录状态的家族共用）
----------------------------------------------------------------------------
* ``+0x00`` (``u8``): ``NTTL_HDR``  —— 最近一帧 ``0xE0`` 品牌会话头（含高 4 位品牌 ID 与 bit0 HSS）
* ``+0x01`` (``u8``): ``NTTL_WIRE`` —— 最近一帧 ``0xE1`` 原版线码
* ``+0x02`` (``u8``): ``NTTL_MASK`` —— 最近一帧 ``0xE5`` (``group=0x50``) 活跃预闪组掩码
* ``+0x03`` (``u8``): ``NTTL_EFF``  —— 最近一帧 ``0xE5`` (``group!=0x50``) 有效能量 ``eff_b0``

注意：本模块顶层仅依赖 Python 标准库（绝不顶层 import unicorn/capstone）。
"""
from __future__ import annotations

import struct

# ---------------------------------------------------------------------------
# 多品牌 Native TTL 2.4G RF v1 属性键与常量
# ---------------------------------------------------------------------------
KEY_MIN = 0xE0
KEY_MAX = 0xE5
KEY_HDR = 0xE0       # group=0x50: (brand_id << 4) | (cam_fec<<3) | (2nd<<2) | (gr<<1) | is_hss
KEY_WIRE = 0xE1      # group=0x50: wire sync/pre-flash code (0x3D/0x2D/0x25/0x23/0x63/0xA3/0xE3/0x05)
KEY_PRE_REF = 0xE2   # group=0x0A..0x0E: pre_ref telemetry
KEY_RAW_B0 = 0xE3    # group=0x0A..0x0E: raw_b0 telemetry
KEY_FEC = 0xE4       # group=0x0A..0x0E: fec telemetry
KEY_EFF = 0xE5       # group=0x50: preflash active mask; group!=0x50: unified 8 units/EV eff_b0

# 原版兼容键
KEY_STOCK_HSS = 0xB3
KEY_STOCK_SYNC = 0xB4
KEY_STOCK_TTL = 0xB9
KEY_STOCK_BRAND = 0xC0

GRP_ALL = 0x50

# 多品牌协议 ID（位于 0xE0 高 4 位 bits 7..4）
BRAND_CANON = 1
BRAND_SONY = 2
BRAND_NIKON = 3
BRAND_FUJI = 4
BRAND_OM = 5
BRAND_LEICA = 6

# 原版灯端 brand_ram 中 8 units/EV (0x70..0xC0) 解码路径 ID
STOCK_BRAND_8EV = 1

# 紧凑 4 字节 RAM 状态块偏移
NTTL_OFF_HDR = 0
NTTL_OFF_WIRE = 1
NTTL_OFF_MASK = 2
NTTL_OFF_EFF = 3
NTTL_STATE_SIZE = 4

# 统一 Unicorn 验证测试向量（覆盖全部 6 大品牌 + HSS 标志 + 遥测键 + 全范围 eff_b0 至 1/8192）
TEST_BRAND_HDRS: tuple[int, ...] = (0x10, 0x20, 0x30, 0x40, 0x50, 0x60)
TEST_BRAND_HDRS_HSS: tuple[int, ...] = (0x11, 0x21, 0x31, 0x41, 0x51, 0x61)
TEST_TELEMETRY_FRAMES: tuple[tuple[int, int, int], ...] = (
    (GRP_ALL, KEY_WIRE, 0x3D),    # Normal main wire code
    (GRP_ALL, KEY_WIRE, 0x25),    # HSS main wire code
    (0x0A, KEY_PRE_REF, 0xA0),    # pre_ref = 0xA0
    (0x0A, KEY_RAW_B0, 0x98),     # raw_b0 = 0x98
    (0x0A, KEY_FEC, 0xF8),        # fec = +1.0 EV
)
TEST_EFF_B0S: tuple[int, ...] = (0xB8, 0x98, 0x58)  # 1/2, 1/32, 1/8192
TEST_PREFLASH_MASK = 0x21         # single-group preflash mask for group A
TEST_STOCK_B9_VALS: tuple[int, ...] = (0xC0, 0xA0, 0x80, 0x58)

# ---------------------------------------------------------------------------
# Cortex-M0 (ARMv6-M Thumb-1) 公共编码器与外拍灯 Native TTL RX 生成器
# 仅使用 16-bit Thumb-1 + 32-bit BL，零 Thumb-2 指令，零外部依赖。
# ---------------------------------------------------------------------------
CM0_DELAY_US_ORIG48 = bytes.fromhex(
    "401e80b2002100bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf"
    "00bf491c89b20229edd30028e8d17047"
)
assert len(CM0_DELAY_US_ORIG48) == 48


def _u16(v: int) -> bytes:
    return struct.pack("<H", v & 0xFFFF)


def t16_bl(src: int, dst: int) -> bytes:
    """Thumb-1 32-bit BL T1 编码（±4 MB）。"""
    off = dst - (src + 4)
    assert -0x400000 <= off <= 0x3FFFFE and off % 2 == 0, (hex(src), hex(dst), off)
    s = 1 if off < 0 else 0
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = i1 if s else ((~i1) & 1)
    j2 = i2 if s else ((~i2) & 1)
    hw1 = 0xF000 | (s << 10) | ((off >> 12) & 0x3FF)
    hw2 = 0xD000 | (j1 << 13) | (j2 << 11) | ((off >> 1) & 0x7FF)
    return struct.pack("<HH", hw1, hw2)


def t16_b(src: int, dst: int) -> bytes:
    """Thumb-1 16-bit 无条件分支 B.N（±2046 B）。"""
    delta = dst - (src + 4)
    assert -2048 <= delta <= 2046 and delta % 2 == 0, (hex(src), hex(dst), delta)
    return _u16(0xE000 | ((delta // 2) & 0x7FF))


def t16_bcond(src: int, dst: int, cond: int) -> bytes:
    """Thumb-1 16-bit 条件分支 B<cc>.N（-256..+254 B）。"""
    delta = dst - (src + 4)
    assert -256 <= delta <= 254 and delta % 2 == 0, (hex(src), hex(dst), delta)
    return _u16(0xD000 | ((cond & 0xF) << 8) | ((delta // 2) & 0xFF))


def t16_ldr_pc(rt: int, instr_va: int, lit_va: int) -> bytes:
    """Thumb-1 16-bit LDR Rt, [PC, #imm8*4]。"""
    pc = (instr_va + 4) & ~3
    delta = lit_va - pc
    assert delta % 4 == 0 and 0 <= delta // 4 <= 0xFF, (hex(instr_va), hex(lit_va), delta)
    return _u16(0x4800 | ((rt & 7) << 8) | (delta // 4))


def cm0_dup_redirect_patches(
    keep_va: int,
    free_callers: tuple[tuple[int, tuple[int, ...]], ...],
    desc_prefix: str = "Native TTL 代码洞复用",
) -> list[tuple[int, bytes, bytes, str]]:
    """将重复函数（如 48B delay_us）的全部原版 BL 调用点无损重定向至 keep_va。"""
    out: list[tuple[int, bytes, bytes, str]] = []
    for free_va, callers in free_callers:
        for cva in callers:
            out.append((
                cva,
                t16_bl(cva, free_va),
                t16_bl(cva, keep_va),
                f"{desc_prefix}：BL 0x{free_va:08X} -> 0x{keep_va:08X}",
            ))
    return out


def build_cm0_rx_hook12(hook_va: int, target_va: int) -> bytes:
    """Variant 1 (ad100/ad200/ad200a/ad200_v1/ad1200) 12B 钩子：
    ldrb r6,[r3]; bl target_va; nop; nop; cmp r3,#0（紧邻原版未动 bne exit）。"""
    out = _u16(0x781E) + t16_bl(hook_va + 2, target_va) + _u16(0xBF00) + _u16(0xBF00) + _u16(0x2B00)
    assert len(out) == 12
    return out


def build_cm0_rx_hook10(hook_va: int, target_va: int) -> bytes:
    """Variant 3/4 (ad400/ad600pro/p2400) 10B 钩子：
    bl target_va; nop; nop; cmp r3,#0（紧邻原版未动 bne exit）。"""
    out = t16_bl(hook_va, target_va) + _u16(0xBF00) + _u16(0xBF00) + _u16(0x2B00)
    assert len(out) == 10
    return out


def _build_cm0_nttl_body_c2(
    c2_va: int,
    nttl_ram: int,
    brand_ram: int,
    ret_insn: int,
) -> bytes:
    """Part 2 (<= 48 B)：处理 r3 = key - 0xE0 in 0..5，r0 = group，r2 = val。"""
    c = bytearray()
    ldr_nttl = len(c); c += b"\x00\x00"              # +00 ldr r4, =nttl_ram
    c += _u16(0x2B01)                                # +02 cmp r3, #1
    bhi_e5 = len(c); c += b"\x00\x00"                # +04 bhi .chk_e5
    c += _u16(0x54E2)                                # +06 strb r2, [r4, r3] (0xE0->+0, 0xE1->+1)
    exit_va = c2_va + len(c)
    c += _u16(0x2301)                                # +08 movs r3, #1 (exit)
    c += _u16(ret_insn)                              # +0A bx r5 / bx lr
    chk_e5_va = c2_va + len(c)
    c += _u16(0x2B05)                                # +0C cmp r3, #5
    c += t16_bcond(c2_va + len(c), exit_va, 0x1)     # +0E bne .exit (0xE2..0xE4 telemetry)
    c += _u16(0x2850)                                # +10 cmp r0, #0x50
    bne_pwr = len(c); c += b"\x00\x00"               # +12 bne .e5_pwr
    c += _u16(0x70A2)                                # +14 strb r2, [r4, #2] (preflash mask)
    c += t16_b(c2_va + len(c), exit_va)              # +16 b .exit
    e5_pwr_va = c2_va + len(c)
    c += _u16(0x70E2)                                # +18 strb r2, [r4, #3] (eff_b0)
    ldr_brand = len(c); c += b"\x00\x00"             # +1A ldr r4, =brand_ram
    c += _u16(0x2301)                                # +1C movs r3, #1 (STOCK_BRAND_8EV)
    c += _u16(0x7023)                                # +1E strb r3, [r4, #0]
    c += _u16(0x2100 | KEY_STOCK_TTL)                # +20 movs r1, #0xB9
    c += _u16(0x2300)                                # +22 movs r3, #0 (continue -> case 0xB9)
    c += _u16(ret_insn)                              # +24 bx r5 / bx lr
    if (c2_va + len(c)) & 3:
        c += _u16(0xBF00)                            # nop align4
    lit_nttl = c2_va + len(c); c += struct.pack("<I", nttl_ram)
    lit_brand = c2_va + len(c); c += struct.pack("<I", brand_ram)

    c[ldr_nttl:ldr_nttl + 2] = t16_ldr_pc(4, c2_va + ldr_nttl, lit_nttl)
    c[ldr_brand:ldr_brand + 2] = t16_ldr_pc(4, c2_va + ldr_brand, lit_brand)
    c[bhi_e5:bhi_e5 + 2] = t16_bcond(c2_va + bhi_e5, chk_e5_va, 0x8)
    c[bne_pwr:bne_pwr + 2] = t16_bcond(c2_va + bne_pwr, e5_pwr_va, 0x1)
    assert len(c) <= 48, f"nttl c2 overflow: {len(c)} > 48"
    return bytes(c)


def build_cm0_nttl_gr16_single(
    cave_va: int, gr16_va: int, nttl_ram: int, brand_ram: int
) -> bytes:
    """Variant 1 单洞版 (ad100/ad200/ad200a/ad200_v1，70..72 B)：
    调用原版/补丁 16 组滤波器 gr16_va（输入 r6，返回 r3），处理 0xE0..0xE5；
    使用死寄存器 r4/r5（零压栈、保 r6），返回 r3=0 继续 / r3=1 退出。"""
    c = bytearray()
    c += _u16(0x4675)                                # +00 mov r5, lr
    c += _u16(0x2850)                                # +02 cmp r0, #0x50
    beq_ok = len(c); c += b"\x00\x00"                # +04 beq .grp_ok
    c += t16_bl(cave_va + len(c), gr16_va)           # +06 bl gr16_va
    c += _u16(0x4298)                                # +0A cmp r0, r3
    bne_exit = len(c); c += b"\x00\x00"              # +0C bne .exit
    grp_ok_va = cave_va + len(c)
    c += _u16(0x460B)                                # +0E mov r3, r1
    c += _u16(0x3B00 | KEY_MIN)                      # +10 subs r3, #0xE0
    c += _u16(0x2B05)                                # +12 cmp r3, #5
    bhi_cont = len(c); c += b"\x00\x00"              # +14 bhi .cont
    ldr_nttl = len(c); c += b"\x00\x00"              # +16 ldr r4, =nttl_ram
    c += _u16(0x2B01)                                # +18 cmp r3, #1
    bhi_e5 = len(c); c += b"\x00\x00"                # +1A bhi .chk_e5
    c += _u16(0x54E2)                                # +1C strb r2, [r4, r3]
    exit_va = cave_va + len(c)
    c += _u16(0x2301)                                # +1E movs r3, #1
    c += _u16(0x4728)                                # +20 bx r5
    chk_e5_va = cave_va + len(c)
    c += _u16(0x2B05)                                # +22 cmp r3, #5
    c += t16_bcond(cave_va + len(c), exit_va, 0x1)   # +24 bne .exit
    c += _u16(0x2850)                                # +26 cmp r0, #0x50
    bne_pwr = len(c); c += b"\x00\x00"               # +28 bne .e5_pwr
    c += _u16(0x70A2)                                # +2A strb r2, [r4, #2]
    c += t16_b(cave_va + len(c), exit_va)            # +2C b .exit
    e5_pwr_va = cave_va + len(c)
    c += _u16(0x70E2)                                # +2E strb r2, [r4, #3]
    ldr_brand = len(c); c += b"\x00\x00"             # +30 ldr r4, =brand_ram
    c += _u16(0x2301)                                # +32 movs r3, #1
    c += _u16(0x7023)                                # +34 strb r3, [r4, #0]
    c += _u16(0x2100 | KEY_STOCK_TTL)                # +36 movs r1, #0xB9
    cont_va = cave_va + len(c)
    c += _u16(0x2300)                                # +38 movs r3, #0
    c += _u16(0x4728)                                # +3A bx r5
    if (cave_va + len(c)) & 3:
        c += _u16(0xBF00)
    lit_nttl = cave_va + len(c); c += struct.pack("<I", nttl_ram)
    lit_brand = cave_va + len(c); c += struct.pack("<I", brand_ram)

    c[beq_ok:beq_ok + 2] = t16_bcond(cave_va + beq_ok, grp_ok_va, 0x0)
    c[bne_exit:bne_exit + 2] = t16_bcond(cave_va + bne_exit, exit_va, 0x1)
    c[bhi_cont:bhi_cont + 2] = t16_bcond(cave_va + bhi_cont, cont_va, 0x8)
    c[bhi_e5:bhi_e5 + 2] = t16_bcond(cave_va + bhi_e5, chk_e5_va, 0x8)
    c[bne_pwr:bne_pwr + 2] = t16_bcond(cave_va + bne_pwr, e5_pwr_va, 0x1)
    c[ldr_nttl:ldr_nttl + 2] = t16_ldr_pc(4, cave_va + ldr_nttl, lit_nttl)
    c[ldr_brand:ldr_brand + 2] = t16_ldr_pc(4, cave_va + ldr_brand, lit_brand)
    return bytes(c)


def build_cm0_nttl_gr16_split(
    c1_va: int, c2_va: int, gr16_va: int, nttl_ram: int, brand_ram: int
) -> tuple[bytes, bytes]:
    """Variant 1 双 48B 洞版 (ad1200)：c1=32 B, c2<=48 B（B.N 跨度 <=2046 B）。"""
    c1 = bytearray()
    c1 += _u16(0x4675)                               # +00 mov r5, lr
    c1 += _u16(0x2850)                               # +02 cmp r0, #0x50
    beq_ok = len(c1); c1 += b"\x00\x00"              # +04 beq .grp_ok
    c1 += t16_bl(c1_va + len(c1), gr16_va)           # +06 bl gr16_va
    c1 += _u16(0x4298)                               # +0A cmp r0, r3
    bne_exit = len(c1); c1 += b"\x00\x00"            # +0C bne .exit
    grp_ok_va = c1_va + len(c1)
    c1 += _u16(0x460B)                               # +0E mov r3, r1
    c1 += _u16(0x3B00 | KEY_MIN)                     # +10 subs r3, #0xE0
    c1 += _u16(0x2B05)                               # +12 cmp r3, #5
    bls_c2 = len(c1); c1 += b"\x00\x00"              # +14 bls .go_c2
    c1 += _u16(0x2300)                               # +16 movs r3, #0
    c1 += _u16(0x4728)                               # +18 bx r5
    exit_va = c1_va + len(c1)
    c1 += _u16(0x2301)                               # +1A movs r3, #1
    c1 += _u16(0x4728)                               # +1C bx r5
    go_c2_va = c1_va + len(c1)
    c1 += t16_b(go_c2_va, c2_va)                     # +1E b c2_va
    c1[beq_ok:beq_ok + 2] = t16_bcond(c1_va + beq_ok, grp_ok_va, 0x0)
    c1[bne_exit:bne_exit + 2] = t16_bcond(c1_va + bne_exit, exit_va, 0x1)
    c1[bls_c2:bls_c2 + 2] = t16_bcond(c1_va + bls_c2, go_c2_va, 0x9)
    assert len(c1) == 32, len(c1)
    c2 = _build_cm0_nttl_body_c2(c2_va, nttl_ram, brand_ram, ret_insn=0x4728)
    return bytes(c1), c2


def build_cm0_nttl_ad300_single(
    cave_va: int, gr16_va: int, nttl_ram: int, brand_ram: int
) -> bytes:
    """Variant 2 单洞版 (ad300，68 B)：仅需在 0x0800ADF4 替换 4B BL。
    输入 r3=group, r1=key, r2=val, [sp]=cur_grp；使用死寄存器 r4/r5（零 sp 偏移！）。
    返回 r0==r3 继续 / r0==r3^1 退出（对接未动 cmp r3,r0; bne exit）。"""
    c = bytearray()
    c += _u16(0x4675)                                # +00 mov r5, lr
    c += t16_bl(cave_va + len(c), gr16_va)           # +02 bl gr16_va -> r0=expected grp
    c += _u16(0x4283)                                # +06 cmp r3, r0
    bne_ret = len(c); c += b"\x00\x00"               # +08 bne .ret (r0!=r3 already!)
    c += _u16(0x460C)                                # +0A mov r4, r1
    c += _u16(0x3C00 | KEY_MIN)                      # +0C subs r4, #0xE0
    c += _u16(0x2C05)                                # +0E cmp r4, #5
    bhi_ret = len(c); c += b"\x00\x00"               # +10 bhi .ret (r0==r3 -> stock!)
    ldr_nttl = len(c); c += b"\x00\x00"              # +12 ldr r0, =nttl_ram
    c += _u16(0x2C01)                                # +14 cmp r4, #1
    bhi_e5 = len(c); c += b"\x00\x00"                # +16 bhi .chk_e5
    c += _u16(0x5502)                                # +18 strb r2, [r0, r4]
    exit_va = cave_va + len(c)
    c += _u16(0x2401)                                # +1A movs r4, #1
    c += _u16(0x4618)                                # +1C mov r0, r3
    c += _u16(0x4060)                                # +1E eors r0, r4 (r0 = r3 ^ 1 != r3)
    ret_va = cave_va + len(c)
    c += _u16(0x4728)                                # +20 bx r5
    chk_e5_va = cave_va + len(c)
    c += _u16(0x2C05)                                # +22 cmp r4, #5
    c += t16_bcond(cave_va + len(c), exit_va, 0x1)   # +24 bne .exit
    c += _u16(0x2B50)                                # +26 cmp r3, #0x50
    bne_pwr = len(c); c += b"\x00\x00"               # +28 bne .e5_pwr
    c += _u16(0x7082)                                # +2A strb r2, [r0, #2]
    c += t16_b(cave_va + len(c), exit_va)            # +2C b .exit
    e5_pwr_va = cave_va + len(c)
    c += _u16(0x70C2)                                # +2E strb r2, [r0, #3]
    ldr_brand = len(c); c += b"\x00\x00"             # +30 ldr r4, =brand_ram
    c += _u16(0x2001)                                # +32 movs r0, #1
    c += _u16(0x7020)                                # +34 strb r0, [r4, #0]
    c += _u16(0x2100 | KEY_STOCK_TTL)                # +36 movs r1, #0xB9
    c += _u16(0x4618)                                # +38 mov r0, r3 (r0==r3 -> case 0xB9)
    c += _u16(0x4728)                                # +3A bx r5
    if (cave_va + len(c)) & 3:
        c += _u16(0xBF00)
    lit_nttl = cave_va + len(c); c += struct.pack("<I", nttl_ram)
    lit_brand = cave_va + len(c); c += struct.pack("<I", brand_ram)

    c[bne_ret:bne_ret + 2] = t16_bcond(cave_va + bne_ret, ret_va, 0x1)
    c[bhi_ret:bhi_ret + 2] = t16_bcond(cave_va + bhi_ret, ret_va, 0x8)
    c[bhi_e5:bhi_e5 + 2] = t16_bcond(cave_va + bhi_e5, chk_e5_va, 0x8)
    c[bne_pwr:bne_pwr + 2] = t16_bcond(cave_va + bne_pwr, e5_pwr_va, 0x1)
    c[ldr_nttl:ldr_nttl + 2] = t16_ldr_pc(0, cave_va + ldr_nttl, lit_nttl)
    c[ldr_brand:ldr_brand + 2] = t16_ldr_pc(4, cave_va + ldr_brand, lit_brand)
    return bytes(c)


def build_cm0_nttl_grpram_split(
    c1_va: int, c2_va: int, grp_ram: int, nttl_ram: int, brand_ram: int
) -> tuple[bytes, bytes]:
    """Variant 3 双 48B 洞版 (ad400/ad600pro 原生 16 组)：c1=34..36 B, c2<=48 B。
    输入 r0=group, r1=key, r2=val；死寄存器 r3/r4，零压栈 bx lr。"""
    c1 = bytearray()
    c1 += _u16(0x2850)                               # +00 cmp r0, #0x50
    beq_ok = len(c1); c1 += b"\x00\x00"              # +02 beq .grp_ok
    ldr_grp = len(c1); c1 += b"\x00\x00"             # +04 ldr r3, =grp_ram
    c1 += _u16(0x781B)                               # +06 ldrb r3, [r3, #0]
    c1 += _u16(0x4298)                               # +08 cmp r0, r3
    bne_exit = len(c1); c1 += b"\x00\x00"            # +0A bne .exit
    grp_ok_va = c1_va + len(c1)
    c1 += _u16(0x460B)                               # +0C mov r3, r1
    c1 += _u16(0x3B00 | KEY_MIN)                     # +0E subs r3, #0xE0
    c1 += _u16(0x2B05)                               # +10 cmp r3, #5
    bls_c2 = len(c1); c1 += b"\x00\x00"              # +12 bls .go_c2
    c1 += _u16(0x2300)                               # +14 movs r3, #0
    c1 += _u16(0x4770)                               # +16 bx lr
    exit_va = c1_va + len(c1)
    c1 += _u16(0x2301)                               # +18 movs r3, #1
    c1 += _u16(0x4770)                               # +1A bx lr
    go_c2_va = c1_va + len(c1)
    c1 += t16_b(go_c2_va, c2_va)                     # +1C b c2_va
    if (c1_va + len(c1)) & 3:
        c1 += _u16(0xBF00)
    lit_grp = c1_va + len(c1); c1 += struct.pack("<I", grp_ram)

    c1[beq_ok:beq_ok + 2] = t16_bcond(c1_va + beq_ok, grp_ok_va, 0x0)
    c1[bne_exit:bne_exit + 2] = t16_bcond(c1_va + bne_exit, exit_va, 0x1)
    c1[bls_c2:bls_c2 + 2] = t16_bcond(c1_va + bls_c2, go_c2_va, 0x9)
    c1[ldr_grp:ldr_grp + 2] = t16_ldr_pc(3, c1_va + ldr_grp, lit_grp)
    assert len(c1) <= 48, len(c1)
    c2 = _build_cm0_nttl_body_c2(c2_va, nttl_ram, brand_ram, ret_insn=0x4770)
    return bytes(c1), c2


def build_cm0_nttl_p2400_split(
    c1_va: int, c2_va: int, nttl_ram: int
) -> tuple[bytes, bytes]:
    """Variant 4 双 48B 洞版 (p2400 纯手动双通道电箱)：c1=32 B, c2=32 B。
    输入 r5=group, r1=key, r4=val, r0=grpB, [sp,#0x18]=grpA；
    仅用死寄存器 r2/r3/r6，零 sp 偏移、bx lr；0xE0..0xE5 记录状态后干净退出（不置未知键错误、不改手动功率）。"""
    c1 = bytearray()
    c1 += _u16(0x2D50)                               # +00 cmp r5, #0x50
    beq_ok = len(c1); c1 += b"\x00\x00"              # +02 beq .grp_ok
    c1 += _u16(0x4285)                               # +04 cmp r5, r0 (ChB grp)
    beq_ok2 = len(c1); c1 += b"\x00\x00"             # +06 beq .grp_ok
    c1 += _u16(0x9A06)                               # +08 ldr r2, [sp, #0x18] (ChA grp)
    c1 += _u16(0x4295)                               # +0A cmp r5, r2
    bne_exit = len(c1); c1 += b"\x00\x00"            # +0C bne .exit
    grp_ok_va = c1_va + len(c1)
    c1 += _u16(0x460B)                               # +0E mov r3, r1
    c1 += _u16(0x3B00 | KEY_MIN)                     # +10 subs r3, #0xE0
    c1 += _u16(0x2B05)                               # +12 cmp r3, #5
    bls_c2 = len(c1); c1 += b"\x00\x00"              # +14 bls .go_c2
    c1 += _u16(0x2300)                               # +16 movs r3, #0 (stock dispatch)
    c1 += _u16(0x4770)                               # +18 bx lr
    exit_va = c1_va + len(c1)
    c1 += _u16(0x2301)                               # +1A movs r3, #1 (clean exit)
    c1 += _u16(0x4770)                               # +1C bx lr
    go_c2_va = c1_va + len(c1)
    c1 += t16_b(go_c2_va, c2_va)                     # +1E b c2_va
    c1[beq_ok:beq_ok + 2] = t16_bcond(c1_va + beq_ok, grp_ok_va, 0x0)
    c1[beq_ok2:beq_ok2 + 2] = t16_bcond(c1_va + beq_ok2, grp_ok_va, 0x0)
    c1[bne_exit:bne_exit + 2] = t16_bcond(c1_va + bne_exit, exit_va, 0x1)
    c1[bls_c2:bls_c2 + 2] = t16_bcond(c1_va + bls_c2, go_c2_va, 0x9)
    assert len(c1) == 32, len(c1)

    c2 = bytearray()
    ldr_nttl = len(c2); c2 += b"\x00\x00"            # +00 ldr r6, =nttl_ram
    c2 += _u16(0x2B01)                               # +02 cmp r3, #1
    bhi_e5 = len(c2); c2 += b"\x00\x00"              # +04 bhi .chk_e5
    c2 += _u16(0x54F4)                               # +06 strb r4, [r6, r3] (0xE0->+0, 0xE1->+1)
    exit2_va = c2_va + len(c2)
    c2 += _u16(0x2301)                               # +08 movs r3, #1
    c2 += _u16(0x4770)                               # +0A bx lr
    chk_e5_va = c2_va + len(c2)
    c2 += _u16(0x2B05)                               # +0C cmp r3, #5
    c2 += t16_bcond(c2_va + len(c2), exit2_va, 0x1)  # +0E bne .exit2
    c2 += _u16(0x2D50)                               # +10 cmp r5, #0x50
    bne_eff = len(c2); c2 += b"\x00\x00"             # +12 bne .e5_eff
    c2 += _u16(0x70B4)                               # +14 strb r4, [r6, #2] (preflash mask)
    c2 += t16_b(c2_va + len(c2), exit2_va)           # +16 b .exit2
    eff_va = c2_va + len(c2)
    c2 += _u16(0x70F4)                               # +18 strb r4, [r6, #3] (eff_b0)
    c2 += t16_b(c2_va + len(c2), exit2_va)           # +1A b .exit2
    if (c2_va + len(c2)) & 3:
        c2 += _u16(0xBF00)
    lit_nttl = c2_va + len(c2); c2 += struct.pack("<I", nttl_ram)
    c2[ldr_nttl:ldr_nttl + 2] = t16_ldr_pc(6, c2_va + ldr_nttl, lit_nttl)
    c2[bhi_e5:bhi_e5 + 2] = t16_bcond(c2_va + bhi_e5, chk_e5_va, 0x8)
    c2[bne_eff:bne_eff + 2] = t16_bcond(c2_va + bne_eff, eff_va, 0x1)
    assert len(c2) <= 48, len(c2)
    return bytes(c1), bytes(c2)
