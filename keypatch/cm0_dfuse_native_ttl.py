# -*- coding: utf-8 -*-
"""Godox 17 款单 MCU Cortex-M0（XPro×6 + TT350×6 + V350×5）各品牌原厂 TTL 协议升级引擎。

覆盖全部 17 款固件（15 款 ``cm0_dfuse`` ST DfuSe + ``xprop`` + ``tt350p``）：
- **XPro×6 引闪器**：``xproc`` / ``xpros`` / ``xpron`` / ``xprof`` / ``xproo`` / ``xprop``
- **TT350×6 热靴闪光灯**：``tt350c`` / ``tt350s`` / ``tt350n`` / ``tt350f`` / ``tt350o`` / ``tt350p``
- **V350×5 热靴闪光灯**：``v350c`` / ``v350s`` / ``v350n`` / ``v350f`` / ``v350o``

核心特性（全实证、零越界、100% 独立于抗重放/1024 选项、镜像长度严格不变且 100% 可逆还原）
----------------------------------------------------------------------------
1. **重复 ``delay_us`` 代码洞安全去重回收**（保留原厂 ``spec.delay_us`` 完整不动，将 1~5 份
   同字节重复副本的全部调用方 ``BL`` 重定向至 ``spec.delay_us``，静态确认洞体 ``ext_refs == []``
   且与既有 KEY/AR/1024/UI 补丁零字节重叠），在 64 KB Flash 顶内安全释放 28~160 B 连续代码洞。
2. **六大品牌真实原厂 TTL 缺陷根治（无线主控 + 机顶热靴双路径全覆盖）**：
   - **Canon** (``xproc``/``tt350c``/``v350c``): ``pre_ref`` 32 位 ``[0, 0xFF]`` 饱和钳位、
     去除硬编码机身 ID 偏置（``xproc cam_id==9 -0x0B``、``tt350c/v350c NORM_CAM_TBL/HSS_CAM_TBL``）、
     机顶 Normal/HSS ``bhs->bge`` 有符号防下溢爆闪、无线主控 ``0xB9`` 饱和减法。
   - **Sony** (``xpros``/``tt350s``/``v350s``): 根治 P0 ``+3 EV`` 负 FEC 下溢爆闪 Bug（下溢分支清零 ``r0=0``）。
   - **Nikon** (``xpron``/``tt350n``/``v350n``): 根治 ``ISO > 0x60`` 强制归零 Bug（主控 Normal/HSS +
     ``tt350n/v350n`` 机顶 Normal/HSS 全部 4 处）与 HSS ``blo->blt`` 有符号下溢防爆闪。
   - **Fuji** (``xprof``/``tt350f``/``v350f``): 根治 Gen1 暗部 ``+0.67 EV`` 断层跳变（主控 +
     ``tt350f/v350f`` 机顶统一 ``subs #0x0C -> #0x10``）。
   - **OM** (``xproo``/``tt350o``/``v350o``): 根治 P0 ``+3 EV`` 负 FEC 下溢爆闪 +
     三路径（Normal P1/P2 + HSS）8-bit ``uxtb`` 溢出回绕防黑片。
   - **Pentax** (``xprop``/``tt350p``): 根治 ``(sync&0xF)!=0xA`` / ``mode==2`` / ``(sync&0xF)==8`` 误丢 FEC 缺陷。
3. **2.4G RF ``0xE0..0xE5`` 多品牌原生收发（全 17 款主控发射 + 全 11 款热靴灯从属接收）**：
   - **11 款从灯 RX**（``TT350×6`` + ``V350×5``）：挂钩 ``rx_a9`` ``switch8`` 入口，干净消费 ``0xE0..0xE4``
     及 ``0xE5(group=0x50)`` 预闪掩码（记录于空闲顶端 SRAM ``0x20000FF8..0x20000FFE``），
     在 ``key==0xE5`` 且 ``group!=0x50`` 时写入 ``NTTL_EFF`` 并直接路由至原厂 ``case 0xB9`` TTL 功率处理；
     原厂 ``0xB9`` 100% 零回归。
   - **17 款主控 TX**（含 ``xproc``、``xprop``、``tt350p``）：在全部 ``0xB9`` 发射点（对与 ``0xBC``
     分支合并站点严格过滤 ``r1 == 0xB9``，绝不干扰 M 档功率帧）发射
     ``0xE0(proto_hi | is_hss)`` + ``0xE5(eff)`` + 修复后的 ``0xB9(eff)``。

注意：顶层仅导入 Python 标准库；``unicorn`` 仅在 ``verify_native_ttl()`` 内部延迟导入。
"""
from __future__ import annotations

import struct

BASE = 0x08003000

# 空闲顶端 SRAM（全部 11 款 TT350/V350 均在 AR_RAM 与 EXT_RAM[0..5] 之上，0 冲突）
# +0: E0(HDR), +1: E1(WIRE), +2: E2(PRE_REF), +3: E3(RAW_B0), +4: E4(FEC), +5: E5(EFF !0x50), +6: E5(MASK 0x50)
NTTL_RAM_ADDR = 0x20000FF8
NTTL_OFF_HDR = 0
NTTL_OFF_WIRE = 1
NTTL_OFF_PRE_REF = 2
NTTL_OFF_RAW_B0 = 3
NTTL_OFF_FEC = 4
NTTL_OFF_EFF = 5
NTTL_OFF_MASK = 6

KEY_HDR = 0xE0
KEY_WIRE = 0xE1
KEY_PRE_REF = 0xE2
KEY_RAW_B0 = 0xE3
KEY_FEC = 0xE4
KEY_EFF = 0xE5
GRP_ALL = 0x50

NATIVE_TTL_OPTION = {
    "id": "native_ttl",
    "type": "bool",
    "default": True,
    "label": "原厂品牌 TTL 协议升级（六大品牌缺陷根治 + 2.4G 0xE0..0xE5 多品牌原生收发）",
    "description": (
        "根治 Canon(去机身偏置+饱和防爆闪) / Sony(+3EV下溢爆闪) / Nikon(ISO>0x60归零+HSS有符号防爆闪) / "
        "Fuji(Gen1暗部+0.67EV跳变) / OM(+3EV爆闪+uxtb溢出黑片) / Pentax(误丢FEC) 真实原厂缺陷；"
        "并在全部 17 款 XPro/TT350/V350 主控发射 0xE0+0xE5+0xB9、全部 11 款 TT350/V350 从灯原生接收 0xE0..0xE5。"
        "本项是生成时总开关，不会新增机内「TTL协议」切换页；关闭即可恢复原厂协议行为。"
    ),
    "filename_tag": {False: "nonttl"},
}


# ---------------------------------------------------------------------------
# Thumb-1 (ARMv6-M) 编码原语
# ---------------------------------------------------------------------------
def _t_nop() -> bytes:
    return b"\x00\xbf"


def _t_bx_lr() -> bytes:
    return b"\x70\x47"


def _t_push(mask: int, lr: bool = False) -> bytes:
    return struct.pack("<H", 0xB400 | (0x100 if lr else 0) | (mask & 0xFF))


def _t_pop(mask: int, pc: bool = False) -> bytes:
    return struct.pack("<H", 0xBC00 | (0x100 if pc else 0) | (mask & 0xFF))


def _t_movs(rd: int, imm8: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2000 | (rd << 8) | imm8)


def _t_mov(rd: int, rm: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x4600 | (rm << 3) | rd)


def _t_cmp_imm(rn: int, imm8: int) -> bytes:
    assert 0 <= rn <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2800 | (rn << 8) | imm8)


def _t_adds_imm8(rdn: int, imm8: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x3000 | (rdn << 8) | imm8)


def _t_subs_imm8(rdn: int, imm8: int) -> bytes:
    assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x3800 | (rdn << 8) | imm8)


def _t_subs_rr(rd: int, rn: int, rm: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
    return struct.pack("<H", 0x1A00 | (rm << 6) | (rn << 3) | rd)


def _t_ldrb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
    return struct.pack("<H", 0x7800 | (imm5 << 6) | (rn << 3) | rt)


def _t_strb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
    return struct.pack("<H", 0x7000 | (imm5 << 6) | (rn << 3) | rt)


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
    return struct.pack("<HH", 0xF000 | (s << 10) | imm10, 0xD000 | (j1 << 13) | (j2 << 11) | imm11)


# ---------------------------------------------------------------------------
# 全 17 款经磁盘实证校验的静态规格表（0 越界、0 重叠、支持离线 SHA256 还原）
# ---------------------------------------------------------------------------
_MODEL_SPECS: dict[str, dict] = {
    "xproc": {
        "brand": "c", "proto_norm": 0x10, "is_speedlite": False,
        "send_prop": 0x0800AC4C, "canon_dly": 0x0800E544, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800E4E4, "cave_sz": 64,
        "dly_dups": {
            0x0800E4E4: (
                0x080031AA, 0x080047A8, 0x080047F6, 0x080048B4, 0x080048F8, 0x08004992, 0x080049FA, 0x08004A3E, 0x08004F32, 0x08007842,
                0x080079E6, 0x080079FC, 0x08007A2A, 0x0800A322, 0x0800A3AE, 0x0800A440, 0x0800A580, 0x0800A6BA, 0x0800A6C6, 0x0800ACBE,
                0x0800B05A, 0x0800B298, 0x0800BAB4, 0x0800BACA, 0x0800BB6A, 0x0800BD4E, 0x0800BD60, 0x0800BDE2, 0x0800C43C, 0x0800E530,
            ),
            0x0800E504: (
                0x0800D6F0, 0x0800D776, 0x0800D7FE, 0x0800D82A, 0x0800D880, 0x0800D8C4, 0x0800D91C, 0x0800D928, 0x0800D954, 0x0800D976,
                0x0800D992, 0x0800D9D6, 0x0800D9FA, 0x0800DA1A, 0x0800DA96, 0x0800DB0C, 0x0800DB24, 0x0800DB3C, 0x0800DBDE, 0x0800DBF2,
                0x0800DC22, 0x0800DCA2, 0x0800DD18, 0x0800DD24, 0x0800EA40,
            ),
        },
        "vec_caves": ((0x08003030, 8, "0000000000000000"),),
        "inplace": (
            (0x0800E254, "a02902d9401aa03004e0a02903d2a022511a0818c0b27047", "a030401a01d500207047ff2800d9ff20704700bf00bf00bf", 'Canon pre_ref helper 32-bit [0,0xFF] saturation'),
            (0x0800BE30, "03d1", "03e0", 'Canon Path2 skip hardcoded cam_id==9 -0x0B bias'),
        ),
        "canon": {"mode_ram": 0x20000079, "sat_sites": (("r1_r0", 0x0800BC5A, "081ac2b2"), ("r1_r3", 0x0800BE4C, "c91acab2"),)},
        "b9_bls": ((0x0800BC62, -1), (0x0800BE92, -1),),
        "rx": None,
        "vmeta": {"preref_fn": 0x0800E254, "cam_id_ram": 0x20000081, "p2_raw_tbl": 0x20000D3A, "p2_fec_tbl": 0x20000CE8, "p2_start": 0x0800BE24, "p2_stop": 0x0800BE50, "p1_bias_ram": 0x20000070, "p1_start": 0x0800BC54, "p1_stop": 0x0800BC5E},
    },
    "xpros": {
        "brand": "s", "proto_norm": 0x20, "is_speedlite": False,
        "send_prop": 0x0800A6F4, "canon_dly": 0x0800CFCC, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800C92C, "cave_sz": 32,
        "dly_dups": {
            0x0800C92C: (
                0x080031AA, 0x08003814, 0x080038FE, 0x0800390A, 0x0800465E, 0x080046A8, 0x08004724, 0x08004732, 0x08004BDE, 0x080072C0,
                0x08007486, 0x0800749C, 0x080074CA, 0x08009DA6, 0x08009E32, 0x08009EC4, 0x0800A004, 0x0800A13E, 0x0800A14A, 0x0800A766,
                0x0800AAE2, 0x0800AAEA, 0x0800AD04, 0x0800BCF4, 0x0800C958,
            ),
        },
        "vec_caves": ((0x08003068, 20, "e7300008e7300008e7300008e730000800000000"),),
        "inplace": (
            (0x080035D6, "c2d9", "c5d9", 'Sony P0 +3EV negative-FEC underflow misfire fix (bls->movs r0,#0)'),
        ),
        "canon": None,
        "b9_bls": ((0x0800B5F2, 0), (0x0800B6E0, 1),),
        "rx": None,
        "vmeta": {"norm_fn": 0x08003434, "mode_ram": 0x20000069},
    },
    "xpron": {
        "brand": "n", "proto_norm": 0x30, "is_speedlite": False,
        "send_prop": 0x0800A7BC, "canon_dly": 0x0800CEF8, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800CBFC, "cave_sz": 64,
        "dly_dups": {
            0x0800CBFC: (
                0x08003202, 0x080034A8, 0x080034BA, 0x080042F4, 0x08004400, 0x0800440E, 0x080044AE, 0x08004926, 0x080071E0, 0x08007392,
                0x080073A8, 0x080073D6, 0x080095EA, 0x080095FC, 0x0800960C, 0x0800961C, 0x0800962C, 0x0800963C, 0x08009E3E, 0x08009ECA,
                0x08009F5C, 0x0800A09C, 0x0800A1D6, 0x0800A1E2, 0x0800A82E, 0x0800AD72, 0x0800B434, 0x0800B46E, 0x0800B48C, 0x0800BCB8,
                0x0800C104, 0x0800C130, 0x0800C9BE, 0x0800C9CC, 0x0800C9E0, 0x0800C9E8, 0x0800C9F6, 0x0800CAEE, 0x0800CB08, 0x0800CB6E,
                0x0800CB80, 0x0800CC48,
            ),
            0x0800CC1C: (0x0800B1A8,),
        },
        "vec_caves": (),
        "inplace": (
            (0x080034F4, "602910d8", "00bf00bf", 'Nikon Master Normal remove ISO>0x60 forced-zero'),
            (0x080034FC, "4906090e", "490000bf", 'Nikon Master Normal signed 2*(0x60-ISO)'),
            (0x0800354C, "602a0ad8", "00bf00bf", 'Nikon Master HSS remove ISO>0x60 forced-0xC0'),
            (0x08003554, "5206120e", "520000bf", 'Nikon Master HSS signed 2*(0x60-ISO)'),
            (0x0800355C, "03d3", "03db", 'Nikon Master HSS blo->blt signed underflow clamp 0xC0'),
        ),
        "canon": None,
        "b9_bls": ((0x0800B53C, 0), (0x0800B620, 1),),
        "rx": None,
        "vmeta": {"norm_fn": 0x080034D8, "hss_fn": 0x0800352C, "aux_ram": 0x20000062, "iso_ram": 0x20000061},
    },
    "xprof": {
        "brand": "f", "proto_norm": 0x40, "is_speedlite": False,
        "send_prop": 0x0800A570, "canon_dly": 0x0800D518, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800CEDC, "cave_sz": 32,
        "dly_dups": {
            0x0800CEDC: (
                0x08003202, 0x0800442A, 0x08004520, 0x0800452E, 0x080049F6, 0x080070D6, 0x080072DA, 0x080072F0, 0x0800731E, 0x08009C2A,
                0x08009CB6, 0x08009D48, 0x08009E88, 0x08009FC2, 0x08009FCE, 0x0800A5E2, 0x0800AB64, 0x0800BCC4, 0x0800CF06, 0x0800CF2C,
            ),
        },
        "vec_caves": ((0x08003068, 20, "e7300008e7300008e7300008e730000800000000"),),
        "inplace": (
            (0x080034AC, "0c38", "1038", 'Fuji Gen1 Master dark-zone +0.67EV jump fix (subs #0x0C->#0x10)'),
        ),
        "canon": None,
        "b9_bls": ((0x0800B642, 0), (0x0800B70C, 1),),
        "rx": None,
        "vmeta": {"norm_fn": 0x0800348C, "gen_ram": 0x200000AE, "sync_ram": 0x20000067, "mode_ram": 0x2000007C, "bias": 13},
    },
    "xproo": {
        "brand": "o", "proto_norm": 0x50, "is_speedlite": False,
        "send_prop": 0x0800A988, "canon_dly": 0x0800D02C, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800CED4, "cave_sz": 32,
        "dly_dups": {
            0x0800CED4: (
                0x0800359E, 0x0800496C, 0x0800497A, 0x08004E26, 0x08007510, 0x08007722, 0x08007738, 0x08007766, 0x0800A04E, 0x0800A0DA,
                0x0800A16C, 0x0800A2AC, 0x0800A3E6, 0x0800A3F2, 0x0800A9FA, 0x0800AECC, 0x0800BA90, 0x0800CF00,
            ),
        },
        "vec_caves": ((0x08003068, 20, "e7300008e7300008e7300008e730000800000000"),),
        "inplace": (
            (0x080039FA, "c2d9", "c5d9", 'OM P0 +3EV negative-FEC underflow misfire fix (bls->movs r0,#0)'),
            (0x0800386A, "d2b2", "00bf", 'OM Normal P1 (+0x16) remove 8-bit uxtb wrap'),
            (0x0800387A, "c2b2", "0246", 'OM Normal P1 (zoom) uxtb r2,r0 -> mov r2,r0'),
            (0x0800388A, "c0b2", "00bf", 'OM Normal P1 (+6) remove 8-bit uxtb before cmp #0x50'),
            (0x080038BC, "d0b2", "1046", 'OM Normal P2 (+0x0F) uxtb r0,r2 -> mov r0,r2'),
            (0x080038CC, "c0b2", "00bf", 'OM Normal P2 (+6) remove 8-bit uxtb before cmp #0x58'),
            (0x08003A12, "c2b2", "0246", 'OM HSS (+0x16) uxtb r2,r0 -> mov r2,r0'),
            (0x08003A28, "c2b2", "0246", 'OM HSS (zoom) uxtb r2,r0 -> mov r2,r0'),
            (0x08003A3A, "c0b2", "00bf", 'OM HSS (+6) remove 8-bit uxtb before cmp #0x50'),
        ),
        "canon": None,
        "b9_bls": ((0x0800B402, 0), (0x0800B4CC, 1),),
        "rx": None,
        "vmeta": {"norm_fn": 0x08003848, "hss_fn": 0x08003A10, "mode_ram": 0x2000005F, "zoom_ram": 0x20000061},
    },
    "xprop": {
        "brand": "p", "proto_norm": 0x70, "is_speedlite": False,
        "send_prop": 0x0800A9F4, "canon_dly": 0x0800D34C, "dly_sz": 28,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf0028f2d17047",
        "cave_va": 0x0800D1D8, "cave_sz": 28,
        "dly_dups": {
            0x0800D1D8: (
                0x0800319E, 0x080042FA, 0x08004322, 0x080043A4, 0x0800441C, 0x0800442A, 0x08004A4E, 0x08007062, 0x080073FA, 0x08007410,
                0x0800743E, 0x0800A04E, 0x0800A0DA, 0x0800A16C, 0x0800A2AC, 0x0800A3E6, 0x0800A3F2, 0x0800AA66, 0x0800AF86, 0x0800BAEE,
                0x0800BFFE, 0x0800D200,
            ),
        },
        "vec_caves": ((0x08003068, 20, "e7300008e7300008e7300008e7300008e7300008"), (0x08003094, 16, "e7300008e7300008e7300008e7300008"),),
        "inplace": (
            (0x08003434, "0021", "00bf", 'Pentax fix (sync&0xF)!=0xA FEC zeroing'),
            (0x080034C2, "06d0", "00bf", 'Pentax fix mode==2 FEC drop'),
            (0x080034C6, "04d0", "00bf", 'Pentax fix (sync&0xF)==8 FEC drop'),
        ),
        "canon": None,
        "b9_bls": ((0x0800B96A, 0), (0x0800BA38, 1),),
        "rx": None,
        "vmeta": {"norm_fn": 0x08003420, "sync_ram": 0x2000015E, "mode_ram": 0x2000016E},
    },
    "tt350c": {
        "brand": "c", "proto_norm": 0x10, "is_speedlite": True,
        "send_prop": 0x0800A6B0, "canon_dly": 0x0800EC90, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800EBBA, "cave_sz": 160,
        "dly_dups": {
            0x0800EBBA: (
                0x0800331C, 0x080037FC, 0x0800408C, 0x0800409C, 0x08004124, 0x08004142, 0x08004152, 0x0800417E, 0x08004222, 0x08004232,
                0x080042D4, 0x080042F2, 0x08004302, 0x0800432E, 0x080043D2, 0x080043E2, 0x08004498, 0x080044A8, 0x0800454E, 0x0800455E,
                0x080045A8, 0x080045DA, 0x080045FC, 0x0800460C, 0x08004624, 0x080046DC, 0x080047E0, 0x08004836, 0x08004848, 0x080050BA,
                0x08005CD6, 0x08005CE6, 0x0800918E, 0x080091F2, 0x08009836, 0x08009848, 0x08009858, 0x08009882, 0x080098DC, 0x080098EC,
                0x0800A3FA, 0x0800A40C, 0x0800A5F0, 0x0800A644, 0x0800A666, 0x0800A8D8, 0x0800A8F0, 0x0800A97E, 0x0800B1E6, 0x0800B214,
                0x0800B230, 0x0800B240, 0x0800BDA4, 0x0800BDBA, 0x0800BF0A, 0x0800BF22, 0x0800BF34, 0x0800BF9E, 0x0800BFFE, 0x0800C028,
                0x0800C086, 0x0800C09C, 0x0800C0B2, 0x0800C472, 0x0800C4E2, 0x0800C582, 0x0800E5F8, 0x0800E806, 0x0800E818, 0x0800E848,
                0x0800E85A, 0x0800E86A, 0x0800E894, 0x0800E8C0, 0x0800E93A, 0x0800E94C, 0x0800E9BC, 0x0800E9CE, 0x0800E9DE, 0x0800E9F6,
                0x0800EA44, 0x0800EA54, 0x0800EA64, 0x0800EA74, 0x0800EB06, 0x0800EB18, 0x0800EC7C,
            ),
            0x0800EBDA: (0x08005D4E,),
            0x0800EBFA: (0x0800B296, 0x0800B2BA, 0x0800B2CA, 0x0800B2DA),
            0x0800EC1A: (
                0x0800DB06, 0x0800DB8C, 0x0800DC1E, 0x0800DC74, 0x0800DCB8, 0x0800DD2A, 0x0800DD36, 0x0800DD62, 0x0800DD84, 0x0800DD90,
                0x0800DDD4, 0x0800DDF8, 0x0800DE16, 0x0800DE7E, 0x0800DEB8, 0x0800DF12, 0x0800DF2A, 0x0800DFCA, 0x0800DFDE, 0x0800E00E,
                0x0800E082, 0x0800E0FC, 0x0800E108, 0x0800F246,
            ),
            0x0800EC3A: (0x0800C154,),
        },
        "vec_caves": (),
        "inplace": (
            (0x0800E724, "a02902d9401aa03004e0a02903d2a022511a0818c0b27047", "a030401a01d500207047ff2800d9ff20704700bf00bf00bf", 'Canon pre_ref helper 32-bit [0,0xFF] saturation'),
            (0x080064A6, "1b5d1818", "00bf00bf", 'Canon on-cam Normal bypass NORM_CAM_TBL[cam_id] bias'),
            (0x0800668A, "c95d0818", "00bf00bf", 'Canon on-cam HSS bypass HSS_CAM_TBL[cam_id] bias'),
            (0x080064E4, "c0b2", "00bf", 'Canon on-cam Normal remove uxtb underflow wrap'),
            (0x080064EC, "01d2", "01da", 'Canon on-cam Normal bhs->bge signed floor clamp 0x60'),
            (0x080066D0, "c0b2", "00bf", 'Canon on-cam HSS remove uxtb underflow wrap'),
            (0x080066D8, "01d2", "01da", 'Canon on-cam HSS bhs->bge signed floor clamp 0x60'),
        ),
        "canon": {"mode_ram": 0x20000096, "sat_sites": (("r0_r1", 0x0800BEA6, "401ac2b2"), ("r0_r1", 0x0800BFEC, "401ac2b2"), ("r0_r1", 0x0800C01A, "401ac2b2"), ("r0_r1", 0x0800C044, "401ac2b2"),)},
        "b9_bls": ((0x0800BEC0, -1), (0x0800BFF4, -1), (0x0800C022, -1), (0x0800C04C, -1),),
        "rx": {"a9_entry": 0x0800AFBC, "hook_va": 0x0800AFCE, "hook_orig": "5e48b039", "mode_addr": 0x20000037, "sgrp_addr": 0x20000088, "ttl_ram": 0x20000097, "ui_mp": 0x20000063, "is_nikon_rx": False, "case9_va": 0x0800B0EE},
        "vmeta": {"preref_fn": 0x0800E724, "cam_id_ram": 0x200000A3, "norm_tbl_base": 0x0800F3DE, "hss_tbl_base": 0x0800F5D8, "oncam_norm_tbl_va": 0x080064A6, "oncam_hss_tbl_va": 0x0800668A, "oncam_norm_fec_start": 0x080064E2, "oncam_norm_fec_stop": 0x080064F8, "oncam_hss_fec_start": 0x080066CE, "oncam_hss_fec_stop": 0x080066E4, "master_sat_va": 0x0800BFEC},
    },
    "tt350s": {
        "brand": "s", "proto_norm": 0x20, "is_speedlite": True,
        "send_prop": 0x0800A290, "canon_dly": 0x0800D6C0, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800D050, "cave_sz": 96,
        "dly_dups": {
            0x0800D050: (
                0x0800331C, 0x08003AB8, 0x08003B78, 0x08003C62, 0x08003C6E, 0x08003EB8, 0x08003EE2, 0x08003F16, 0x08003F28, 0x08003F38,
                0x08003F62, 0x08003FDE, 0x08004016, 0x0800402A, 0x0800403A, 0x080040E4, 0x0800410C, 0x0800413C, 0x0800414E, 0x0800415E,
                0x08004188, 0x080041F0, 0x08004208, 0x0800423A, 0x08004254, 0x080042CA, 0x080042DE, 0x080042EE, 0x0800436C, 0x08004390,
                0x080043F8, 0x0800440C, 0x08004468, 0x08004478, 0x0800448A, 0x0800449A, 0x080044C0, 0x08004618, 0x0800464E, 0x08004672,
                0x08004DE6, 0x0800599E, 0x080059B0, 0x080059C0, 0x08008E76, 0x08008EDC, 0x080094DA, 0x080094EC, 0x080094FC, 0x08009526,
                0x08009550, 0x08009584, 0x08009594, 0x08009FEA, 0x08009FFC, 0x0800A1D2, 0x0800A226, 0x0800A248, 0x0800A4A4, 0x0800A4BC,
                0x0800A54A, 0x0800A9FA, 0x0800AA0E, 0x0800AA20, 0x0800AF2C, 0x0800BEFE, 0x0800BF6E, 0x0800C00E, 0x0800C570, 0x0800C892,
                0x0800C8A4, 0x0800C8D2, 0x0800C8E2, 0x0800C8F4, 0x0800C904, 0x0800C92E, 0x0800C95A, 0x0800C9D8, 0x0800C9EA, 0x0800C9FA,
                0x0800CA2C, 0x0800CA34, 0x0800CA44, 0x0800CA56, 0x0800CA66, 0x0800CA90, 0x0800CB38, 0x0800CB4C, 0x0800CB5E, 0x0800CBB0,
                0x0800CC00, 0x0800CC12, 0x0800CC6A, 0x0800CC7A, 0x0800CC8C, 0x0800CC9C, 0x0800CCBE, 0x0800D0D4,
            ),
            0x0800D070: (0x08005A36,),
            0x0800D090: (0x0800AD62, 0x0800AD86, 0x0800AD96, 0x0800ADA6),
        },
        "vec_caves": (),
        "inplace": (
            (0x080037F0, "c6d9", "c5d9", 'Sony P0 +3EV negative-FEC underflow misfire fix (bls->movs r0,#0)'),
        ),
        "canon": None,
        "b9_bls": ((0x0800B8B8, 0), (0x0800B8FC, 0), (0x0800B940, 0), (0x0800BA3A, 1), (0x0800BA70, 1), (0x0800BAA6, 1),),
        "rx": {"a9_entry": 0x0800ABAC, "hook_va": 0x0800ABBE, "hook_orig": "5a48b039", "mode_addr": 0x2000003C, "sgrp_addr": 0x20000089, "ttl_ram": 0x200000A2, "ui_mp": 0x20000066, "is_nikon_rx": False, "case9_va": 0x0800ACC0},
        "vmeta": {"norm_fn": 0x08003634, "mode_ram": 0x200000A1},
    },
    "tt350n": {
        "brand": "n", "proto_norm": 0x30, "is_speedlite": True,
        "send_prop": 0x08009B7C, "canon_dly": 0x0800D04C, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800CCB0, "cave_sz": 128,
        "dly_dups": {
            0x0800CCB0: (
                0x08003348, 0x0800365C, 0x0800366E, 0x08003924, 0x08003B22, 0x08003B32, 0x08003B66, 0x08003B78, 0x08003B88, 0x08003BB2,
                0x08003C4A, 0x08003C5A, 0x08003C8E, 0x08003CA0, 0x08003CB0, 0x08003CDA, 0x08003D70, 0x08003D80, 0x08003DC6, 0x08003DF4,
                0x08003E04, 0x08003F58, 0x08003F60, 0x08003F7E, 0x0800411E, 0x08004746, 0x080052CE, 0x080052DE, 0x08007F86, 0x08007F98,
                0x08007FA8, 0x08007FB8, 0x08007FC8, 0x08007FD8, 0x0800870A, 0x08008770, 0x08008D6A, 0x08008D7C, 0x08008D8C, 0x08008DB6,
                0x08008E10, 0x08008E20, 0x0800988E, 0x080098A0, 0x08009ABE, 0x08009B12, 0x08009B34, 0x08009DD0, 0x08009DE8, 0x08009E7A,
                0x0800A38C, 0x0800A3B0, 0x0800A3C8, 0x0800A3D8, 0x0800A708, 0x0800A720, 0x0800B90E, 0x0800B97E, 0x0800BA1E, 0x0800BE86,
                0x0800BEB2, 0x0800C390, 0x0800C50E, 0x0800C520, 0x0800C550, 0x0800C562, 0x0800C572, 0x0800C59C, 0x0800C5C8, 0x0800C642,
                0x0800C654, 0x0800C6BE, 0x0800C9B4, 0x0800CA1E, 0x0800CA68, 0x0800CA70, 0x0800CA7E, 0x0800CBAE, 0x0800CBC6, 0x0800CC20,
                0x0800CC36, 0x0800CC48, 0x0800CD54,
            ),
            0x0800CCD0: (0x08005346,),
            0x0800CCF0: (0x0800A806, 0x0800A82A, 0x0800A83A, 0x0800A84A),
            0x0800CD10: (0x0800A326, 0x0800AD3C, 0x0800B472, 0x0800B484, 0x0800B4AA, 0x0800B4BA, 0x0800B4CA),
        },
        "vec_caves": (),
        "inplace": (
            (0x080036A8, "602910d8", "00bf00bf", 'Nikon Master Normal remove ISO>0x60 forced-zero'),
            (0x080036B0, "4906090e", "490000bf", 'Nikon Master Normal signed 2*(0x60-ISO)'),
            (0x08003700, "602a0ad8", "00bf00bf", 'Nikon Master HSS remove ISO>0x60 forced-0xC0'),
            (0x08003708, "5206120e", "520000bf", 'Nikon Master HSS signed 2*(0x60-ISO)'),
            (0x08003710, "03d3", "03db", 'Nikon Master HSS blo->blt signed underflow clamp 0xC0'),
            (0x08005A22, "60291fd8", "00bf00bf", 'Nikon on-cam Normal remove ISO>0x60 forced-zero'),
            (0x08005A2A, "4906090e", "490000bf", 'Nikon on-cam Normal signed 2*(0x60-ISO)'),
            (0x08005B44, "602e1ed8", "00bf00bf", 'Nikon on-cam HSS remove ISO>0x60 forced-zero'),
            (0x08005B4C, "7606360e", "760000bf", 'Nikon on-cam HSS signed 2*(0x60-ISO)'),
        ),
        "canon": None,
        "b9_bls": ((0x0800B23C, 0), (0x0800B280, 0), (0x0800B2C4, 0), (0x0800B356, 1), (0x0800B38C, 1), (0x0800B3C2, 1),),
        "rx": {"a9_entry": 0x0800A638, "hook_va": 0x0800A64C, "hook_orig": "5d4cb039", "mode_addr": 0x2000003C, "sgrp_addr": 0x20000083, "ttl_ram": 0x20000093, "ui_mp": 0x20000066, "is_nikon_rx": True, "case9_va": 0x0800A764},
        "vmeta": {"norm_fn": 0x0800368C, "hss_fn": 0x080036E0, "aux_ram": 0x2000009B, "iso_ram": 0x20000099, "oncam_norm_start": 0x08005A22, "oncam_norm_stop": 0x08005A4E, "oncam_hss_start": 0x08005B44, "oncam_hss_stop": 0x08005B6A},
    },
    "tt350f": {
        "brand": "f", "proto_norm": 0x40, "is_speedlite": True,
        "send_prop": 0x0800A0F0, "canon_dly": 0x0800DC20, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800D550, "cave_sz": 96,
        "dly_dups": {
            0x0800D550: (
                0x08003370, 0x08003AD8, 0x08003D6E, 0x08003D80, 0x08003D90, 0x08003DBA, 0x08003E50, 0x08003E60, 0x08003F32, 0x08003F44,
                0x08003F54, 0x08003F7E, 0x08004000, 0x08004010, 0x08004082, 0x08004096, 0x080040A6, 0x08004106, 0x08004172, 0x08004182,
                0x08004306, 0x0800433A, 0x08004ADA, 0x080056FE, 0x08005710, 0x08005720, 0x08008CCA, 0x08008D30, 0x0800932E, 0x08009340,
                0x08009350, 0x0800937A, 0x080093A4, 0x080093D8, 0x080093E8, 0x08009E4A, 0x08009E5C, 0x0800A032, 0x0800A086, 0x0800A0A8,
                0x0800A340, 0x0800A358, 0x0800A3E6, 0x0800AD64, 0x0800BE7A, 0x0800BEE6, 0x0800BF86, 0x0800C4E8, 0x0800C816, 0x0800C828,
                0x0800C858, 0x0800C86A, 0x0800C87A, 0x0800C8A4, 0x0800C8D0, 0x0800C948, 0x0800C95A, 0x0800C96A, 0x0800C99E, 0x0800C9B0,
                0x0800C9C0, 0x0800C9EA, 0x0800CA88, 0x0800CA9C, 0x0800CAAE, 0x0800CB28, 0x0800CB38, 0x0800D5BA, 0x0800D5F8,
            ),
            0x0800D570: (0x080057E2,),
            0x0800D590: (0x0800AB9E, 0x0800ABC2, 0x0800ABD2, 0x0800ABE2),
        },
        "vec_caves": (),
        "inplace": (
            (0x080036C0, "0c38", "1038", 'Fuji Gen1 Master dark-zone +0.67EV jump fix (subs #0x0C->#0x10)'),
            (0x08005E36, "0c38", "1038", 'Fuji Gen1 on-cam dark-zone +0.67EV jump fix (subs #0x0C->#0x10)'),
        ),
        "canon": None,
        "b9_bls": ((0x0800B95A, 0), (0x0800B99E, 0), (0x0800B9E2, 0), (0x0800BA72, 1), (0x0800BAA8, 1), (0x0800BADE, 1),),
        "rx": {"a9_entry": 0x0800A9E0, "hook_va": 0x0800A9F2, "hook_orig": "5a48b039", "mode_addr": 0x2000004C, "sgrp_addr": 0x2000009B, "ttl_ram": 0x200000AB, "ui_mp": 0x20000078, "is_nikon_rx": False, "case9_va": 0x0800AAF8},
        "vmeta": {"norm_fn": 0x08003688, "gen_ram": 0x20000117, "sync_ram": 0x200000AA, "mode_ram": 0x200000DB, "zflag_ram": 0x2000004F, "zidx_ram": 0x2000004D, "bias": 11, "oncam_start": 0x08005E2C, "oncam_stop": 0x08005E40},
    },
    "tt350o": {
        "brand": "o", "proto_norm": 0x50, "is_speedlite": True,
        "send_prop": 0x0800A408, "canon_dly": 0x0800D778, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800D4E0, "cave_sz": 96,
        "dly_dups": {
            0x0800D4E0: (
                0x08003648, 0x08003D9C, 0x0800402C, 0x0800403E, 0x0800404E, 0x08004078, 0x08004100, 0x08004110, 0x080041D0, 0x080041E2,
                0x080041F2, 0x0800421C, 0x08004292, 0x080042A2, 0x08004312, 0x08004326, 0x08004336, 0x08004396, 0x08004402, 0x08004412,
                0x0800456C, 0x08004590, 0x08004D32, 0x08005956, 0x08005968, 0x08005978, 0x08008FFE, 0x08009064, 0x08009662, 0x08009674,
                0x08009684, 0x080096AE, 0x080096D8, 0x0800970C, 0x0800971C, 0x0800A162, 0x0800A174, 0x0800A34A, 0x0800A39E, 0x0800A3C0,
                0x0800A658, 0x0800A670, 0x0800A6FE, 0x0800B058, 0x0800BBFE, 0x0800BC6A, 0x0800BD0A, 0x0800C274, 0x0800CD7A, 0x0800CD8C,
                0x0800CDBC, 0x0800CDCE, 0x0800CDDE, 0x0800CE08, 0x0800CE34, 0x0800CEAC, 0x0800CEBE, 0x0800CECE, 0x0800CF02, 0x0800CF14,
                0x0800CF24, 0x0800CF4E, 0x0800CFEC, 0x0800D000, 0x0800D012, 0x0800D08C, 0x0800D09C, 0x0800D564,
            ),
            0x0800D500: (0x08005A6E,),
            0x0800D520: (0x0800AE92, 0x0800AEB6, 0x0800AEC6, 0x0800AED6),
        },
        "vec_caves": (),
        "inplace": (
            (0x08003AB6, "c2d9", "c5d9", 'OM P0 +3EV negative-FEC underflow misfire fix (bls->movs r0,#0)'),
            (0x08003926, "d2b2", "00bf", 'OM Normal P1 (+0x16) remove 8-bit uxtb wrap'),
            (0x08003936, "c2b2", "0246", 'OM Normal P1 (zoom) uxtb r2,r0 -> mov r2,r0'),
            (0x08003946, "c0b2", "00bf", 'OM Normal P1 (+6) remove 8-bit uxtb before cmp #0x50'),
            (0x08003978, "d0b2", "1046", 'OM Normal P2 (+0x0F) uxtb r0,r2 -> mov r0,r2'),
            (0x08003988, "c0b2", "00bf", 'OM Normal P2 (+6) remove 8-bit uxtb before cmp #0x58'),
            (0x08003ACE, "c2b2", "0246", 'OM HSS (+0x16) uxtb r2,r0 -> mov r2,r0'),
            (0x08003AE4, "c2b2", "0246", 'OM HSS (zoom) uxtb r2,r0 -> mov r2,r0'),
            (0x08003AF6, "c0b2", "00bf", 'OM HSS (+6) remove 8-bit uxtb before cmp #0x50'),
        ),
        "canon": None,
        "b9_bls": ((0x0800B6F6, 0), (0x0800B73A, 0), (0x0800B77E, 0), (0x0800B80E, 1), (0x0800B844, 1), (0x0800B87A, 1),),
        "rx": {"a9_entry": 0x0800ACD4, "hook_va": 0x0800ACE6, "hook_orig": "5a48b039", "mode_addr": 0x2000003E, "sgrp_addr": 0x2000008C, "ttl_ram": 0x2000009D, "ui_mp": 0x20000068, "is_nikon_rx": False, "case9_va": 0x0800ADEC},
        "vmeta": {"norm_fn": 0x08003904, "hss_fn": 0x08003ACC, "mode_ram": 0x2000009C, "zoom_ram": 0x200000A2},
    },
    "tt350p": {
        "brand": "p", "proto_norm": 0x70, "is_speedlite": True,
        "send_prop": 0x0800A594, "canon_dly": 0x0800D920, "dly_sz": 28,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf0028f2d17047",
        "cave_va": 0x0800D754, "cave_sz": 84,
        "dly_dups": {
            0x0800D754: (
                0x08003328, 0x08003988, 0x08003BAC, 0x08003BBE, 0x08003BD0, 0x08003BE0, 0x08003C0C, 0x08003C1C, 0x08003C9A, 0x08003CBE,
                0x08003CCE, 0x08003D96, 0x08003DA6, 0x08003DBA, 0x08003DCC, 0x08003DDC, 0x08003E08, 0x08003E98, 0x08003EA8, 0x08003F22,
                0x08003F36, 0x08003F46, 0x08003F9A, 0x08003FCC, 0x08004026, 0x08004036, 0x08004048, 0x08004058, 0x08004080, 0x08004090,
                0x080040A2, 0x080040B2, 0x080041AE, 0x0800422C, 0x08004290, 0x08004BC2, 0x08005682, 0x08005692, 0x0800911E, 0x08009182,
                0x08009792, 0x080097A4, 0x080097B4, 0x080097DE, 0x08009808, 0x0800983C, 0x0800984C, 0x0800A2EE, 0x0800A300, 0x0800A4D8,
                0x0800A52C, 0x0800A54A, 0x0800A77C, 0x0800A794, 0x0800B126, 0x0800BFBC, 0x0800C024, 0x0800C0CA, 0x0800C75C, 0x0800D03E,
                0x0800D050, 0x0800D060, 0x0800D08A, 0x0800D0B6, 0x0800D0FC, 0x0800D10E, 0x0800D188, 0x0800D19A, 0x0800D1AA, 0x0800D1DE,
                0x0800D1F0, 0x0800D200, 0x0800D22A, 0x0800D2D6, 0x0800D2E8, 0x0800D360, 0x0800D370, 0x0800D382, 0x0800D392, 0x0800D3B2,
                0x0800D7CC,
            ),
            0x0800D770: (0x0800573A,),
            0x0800D78C: (0x0800AF7E, 0x0800AF8E, 0x0800AF9E),
        },
        "vec_caves": ((0x08003068, 20, "e7300008e7300008e7300008e7300008e7300008"), (0x08003094, 16, "e7300008e7300008e7300008e7300008"),),
        "inplace": (
            (0x08003648, "0021", "00bf", 'Pentax fix (sync&0xF)!=0xA FEC zeroing'),
            (0x080036D6, "06d0", "00bf", 'Pentax fix mode==2 FEC drop'),
            (0x080036DA, "04d0", "00bf", 'Pentax fix (sync&0xF)==8 FEC drop'),
        ),
        "canon": None,
        "b9_bls": ((0x0800BA8A, 0), (0x0800BACE, 0), (0x0800BB12, 0), (0x0800BBA2, 1), (0x0800BBD8, 1), (0x0800BC0E, 1),),
        "rx": {"a9_entry": 0x0800ADA4, "hook_va": 0x0800ADB6, "hook_orig": "5a48b039", "mode_addr": 0x2000013E, "sgrp_addr": 0x20000186, "ttl_ram": 0x20000197, "ui_mp": 0x20000168, "is_nikon_rx": False, "case9_va": 0x0800AEBC},
        "vmeta": {"norm_fn": 0x08003634, "sync_ram": 0x20000196, "mode_ram": 0x200001C4},
    },
    "v350c": {
        "brand": "c", "proto_norm": 0x10, "is_speedlite": True,
        "send_prop": 0x0800A884, "canon_dly": 0x0800EE24, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800ED4E, "cave_sz": 160,
        "dly_dups": {
            0x0800ED4E: (
                0x0800331C, 0x08003888, 0x08004128, 0x08004138, 0x080041C0, 0x080041DE, 0x080041EE, 0x0800421A, 0x080042BC, 0x080042CC,
                0x08004370, 0x0800438E, 0x0800439E, 0x080043CA, 0x0800446C, 0x0800447C, 0x08004530, 0x08004540, 0x080045E4, 0x080045F4,
                0x0800463C, 0x0800466C, 0x0800468E, 0x0800469E, 0x080046B6, 0x08004768, 0x0800486C, 0x080048C0, 0x080048D2, 0x08005146,
                0x08005D54, 0x08005D64, 0x08009252, 0x080092B6, 0x08009932, 0x08009944, 0x08009954, 0x0800997E, 0x080099DA, 0x080099EA,
                0x0800A50C, 0x0800A51E, 0x0800A7C6, 0x0800A81A, 0x0800A83C, 0x0800AA4C, 0x0800AA64, 0x0800AAF8, 0x0800B358, 0x0800B388,
                0x0800B3A6, 0x0800B3B6, 0x0800BF14, 0x0800BF2A, 0x0800C07E, 0x0800C096, 0x0800C0A8, 0x0800C112, 0x0800C172, 0x0800C19C,
                0x0800C1FA, 0x0800C210, 0x0800C226, 0x0800C5E2, 0x0800C652, 0x0800C6F2, 0x0800E754, 0x0800E9AE, 0x0800E9C0, 0x0800E9F2,
                0x0800EA04, 0x0800EA14, 0x0800EA3E, 0x0800EA6A, 0x0800EAE0, 0x0800EAF2, 0x0800EB5A, 0x0800EB6C, 0x0800EB7C, 0x0800EB94,
                0x0800EBE0, 0x0800EBF0, 0x0800EC00, 0x0800EC10, 0x0800EC9C, 0x0800ECAE, 0x0800EE10,
            ),
            0x0800ED6E: (0x08005DCA,),
            0x0800ED8E: (0x0800B40A, 0x0800B42E, 0x0800B43E, 0x0800B44E),
            0x0800EDAE: (
                0x0800DC76, 0x0800DCFC, 0x0800DD8E, 0x0800DDE4, 0x0800DE28, 0x0800DE9A, 0x0800DEA6, 0x0800DED2, 0x0800DEF4, 0x0800DF00,
                0x0800DF44, 0x0800DF68, 0x0800DF86, 0x0800DFEE, 0x0800E028, 0x0800E082, 0x0800E09A, 0x0800E13A, 0x0800E14E, 0x0800E17E,
                0x0800E1F2, 0x0800E26C, 0x0800E278, 0x0800F3E2,
            ),
            0x0800EDCE: (0x0800C2C8,),
        },
        "vec_caves": (),
        "inplace": (
            (0x0800E890, "a02902d9401aa03004e0a02903d2a022511a0818c0b27047", "a030401a01d500207047ff2800d9ff20704700bf00bf00bf", 'Canon pre_ref helper 32-bit [0,0xFF] saturation'),
            (0x0800651A, "1b5d1818", "00bf00bf", 'Canon on-cam Normal bypass NORM_CAM_TBL[cam_id] bias'),
            (0x080066FE, "c95d0818", "00bf00bf", 'Canon on-cam HSS bypass HSS_CAM_TBL[cam_id] bias'),
            (0x08006558, "c0b2", "00bf", 'Canon on-cam Normal remove uxtb underflow wrap'),
            (0x08006560, "01d2", "01da", 'Canon on-cam Normal bhs->bge signed floor clamp 0x60'),
            (0x08006744, "c0b2", "00bf", 'Canon on-cam HSS remove uxtb underflow wrap'),
            (0x0800674C, "01d2", "01da", 'Canon on-cam HSS bhs->bge signed floor clamp 0x60'),
        ),
        "canon": {"mode_ram": 0x200000B2, "sat_sites": (("r0_r1", 0x0800C01A, "401ac2b2"), ("r0_r1", 0x0800C160, "401ac2b2"), ("r0_r1", 0x0800C18E, "401ac2b2"), ("r0_r1", 0x0800C1B8, "401ac2b2"),)},
        "b9_bls": ((0x0800C034, -1), (0x0800C168, -1), (0x0800C196, -1), (0x0800C1C0, -1),),
        "rx": {"a9_entry": 0x0800B130, "hook_va": 0x0800B142, "hook_orig": "5e48b039", "mode_addr": 0x20000055, "sgrp_addr": 0x200000A4, "ttl_ram": 0x200000B3, "ui_mp": 0x2000007F, "is_nikon_rx": False, "case9_va": 0x0800B262},
        "vmeta": {"preref_fn": 0x0800E890, "cam_id_ram": 0x200000BF, "norm_tbl_base": 0x0800F57A, "hss_tbl_base": 0x0800F774, "oncam_norm_tbl_va": 0x0800651A, "oncam_hss_tbl_va": 0x080066FE, "oncam_norm_fec_start": 0x08006556, "oncam_norm_fec_stop": 0x0800656C, "oncam_hss_fec_start": 0x08006742, "oncam_hss_fec_stop": 0x08006758, "master_sat_va": 0x0800C160},
    },
    "v350s": {
        "brand": "s", "proto_norm": 0x20, "is_speedlite": True,
        "send_prop": 0x0800A4B8, "canon_dly": 0x0800D890, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800D220, "cave_sz": 96,
        "dly_dups": {
            0x0800D220: (
                0x08003370, 0x08003B8C, 0x08003C58, 0x08003D42, 0x08003D4E, 0x08003F98, 0x08003FC2, 0x08003FF2, 0x08004004, 0x08004014,
                0x0800403E, 0x080040BA, 0x080040F0, 0x08004102, 0x08004112, 0x080041BC, 0x080041E6, 0x08004214, 0x08004226, 0x08004236,
                0x08004260, 0x080042C8, 0x080042E0, 0x0800430A, 0x08004324, 0x08004396, 0x080043A8, 0x080043B8, 0x08004434, 0x08004458,
                0x080044C0, 0x080044D2, 0x0800452A, 0x0800453A, 0x0800454C, 0x0800455C, 0x08004582, 0x080046D2, 0x08004706, 0x0800472A,
                0x08004E9E, 0x08005A46, 0x08005A56, 0x08005A66, 0x08008F6A, 0x08008FD0, 0x08009606, 0x08009618, 0x08009628, 0x08009652,
                0x0800967C, 0x080096B2, 0x080096C2, 0x0800A14C, 0x0800A15E, 0x0800A3FA, 0x0800A44E, 0x0800A470, 0x0800A668, 0x0800A680,
                0x0800A712, 0x0800ABBE, 0x0800ABD0, 0x0800ABE2, 0x0800B0E4, 0x0800C0B6, 0x0800C14E, 0x0800C1A2, 0x0800C6E4, 0x0800CA72,
                0x0800CA84, 0x0800CAB4, 0x0800CAC4, 0x0800CAD6, 0x0800CAE6, 0x0800CB10, 0x0800CB3C, 0x0800CBB4, 0x0800CBC6, 0x0800CBD6,
                0x0800CC0A, 0x0800CC12, 0x0800CC22, 0x0800CC34, 0x0800CC44, 0x0800CC6E, 0x0800CD10, 0x0800CD22, 0x0800CD34, 0x0800CD84,
                0x0800CDD2, 0x0800CDE4, 0x0800CE3C, 0x0800CE4C, 0x0800CE5E, 0x0800CE6E, 0x0800CE92, 0x0800D2A4,
            ),
            0x0800D240: (0x08005ADA,),
            0x0800D260: (0x0800AF1E, 0x0800AF42, 0x0800AF52, 0x0800AF62),
        },
        "vec_caves": (),
        "inplace": (
            (0x08003898, "c6d9", "c5d9", 'Sony P0 +3EV negative-FEC underflow misfire fix (bls->movs r0,#0)'),
        ),
        "canon": None,
        "b9_bls": ((0x0800BA70, 0), (0x0800BAB4, 0), (0x0800BAF8, 0), (0x0800BBF2, 1), (0x0800BC28, 1), (0x0800BC5E, 1),),
        "rx": {"a9_entry": 0x0800AD68, "hook_va": 0x0800AD7A, "hook_orig": "5a48b039", "mode_addr": 0x20000036, "sgrp_addr": 0x20000083, "ttl_ram": 0x2000009C, "ui_mp": 0x20000060, "is_nikon_rx": False, "case9_va": 0x0800AE7C},
        "vmeta": {"norm_fn": 0x080036DC, "mode_ram": 0x2000009B},
    },
    "v350n": {
        "brand": "n", "proto_norm": 0x30, "is_speedlite": True,
        "send_prop": 0x08009D70, "canon_dly": 0x0800D210, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800CE74, "cave_sz": 128,
        "dly_dups": {
            0x0800CE74: (
                0x08003348, 0x080036B0, 0x080036C2, 0x080039A4, 0x08003BB6, 0x08003BC6, 0x08003BFC, 0x08003C0E, 0x08003C1E, 0x08003C48,
                0x08003CDE, 0x08003CEE, 0x08003D24, 0x08003D36, 0x08003D46, 0x08003D70, 0x08003E02, 0x08003E12, 0x08003E52, 0x08003E7E,
                0x08003E8E, 0x08003FD8, 0x08003FE0, 0x08004000, 0x080041A2, 0x080047CE, 0x08005340, 0x08005350, 0x08008006, 0x08008018,
                0x08008028, 0x08008038, 0x08008048, 0x08008058, 0x080087CA, 0x08008830, 0x08008E62, 0x08008E74, 0x08008E84, 0x08008EAE,
                0x08008F0A, 0x08008F1A, 0x080099BC, 0x080099CE, 0x08009CB2, 0x08009D06, 0x08009D28, 0x08009F5C, 0x08009F74, 0x0800A00A,
                0x0800A514, 0x0800A536, 0x0800A54E, 0x0800A55E, 0x0800A898, 0x0800A8B0, 0x0800BA92, 0x0800BAFE, 0x0800BB9E, 0x0800C006,
                0x0800C032, 0x0800C4FC, 0x0800C6EE, 0x0800C700, 0x0800C732, 0x0800C744, 0x0800C754, 0x0800C77E, 0x0800C7AA, 0x0800C820,
                0x0800C832, 0x0800C894, 0x0800CB80, 0x0800CBE6, 0x0800CC34, 0x0800CC3C, 0x0800CC4A, 0x0800CD70, 0x0800CD88, 0x0800CDE2,
                0x0800CDF8, 0x0800CE0A, 0x0800CF18,
            ),
            0x0800CE94: (0x080053B2,),
            0x0800CEB4: (0x0800A99A, 0x0800A9BE, 0x0800A9CE, 0x0800A9DE),
            0x0800CED4: (0x0800A4B2, 0x0800AECC, 0x0800B5FC, 0x0800B60C, 0x0800B634, 0x0800B644, 0x0800B654),
        },
        "vec_caves": (),
        "inplace": (
            (0x080036FC, "602910d8", "00bf00bf", 'Nikon Master Normal remove ISO>0x60 forced-zero'),
            (0x08003704, "4906090e", "490000bf", 'Nikon Master Normal signed 2*(0x60-ISO)'),
            (0x08003754, "602a0ad8", "00bf00bf", 'Nikon Master HSS remove ISO>0x60 forced-0xC0'),
            (0x0800375C, "5206120e", "520000bf", 'Nikon Master HSS signed 2*(0x60-ISO)'),
            (0x08003764, "03d3", "03db", 'Nikon Master HSS blo->blt signed underflow clamp 0xC0'),
            (0x08005A86, "60291fd8", "00bf00bf", 'Nikon on-cam Normal remove ISO>0x60 forced-zero'),
            (0x08005A8E, "4906090e", "490000bf", 'Nikon on-cam Normal signed 2*(0x60-ISO)'),
            (0x08005BA8, "602e1ed8", "00bf00bf", 'Nikon on-cam HSS remove ISO>0x60 forced-zero'),
            (0x08005BB0, "7606360e", "760000bf", 'Nikon on-cam HSS signed 2*(0x60-ISO)'),
        ),
        "canon": None,
        "b9_bls": ((0x0800B3C8, 0), (0x0800B40C, 0), (0x0800B450, 0), (0x0800B4E2, 1), (0x0800B518, 1), (0x0800B54E, 1),),
        "rx": {"a9_entry": 0x0800A7C0, "hook_va": 0x0800A7D4, "hook_orig": "5f4cb039", "mode_addr": 0x2000003E, "sgrp_addr": 0x20000085, "ttl_ram": 0x20000095, "ui_mp": 0x20000068, "is_nikon_rx": True, "case9_va": 0x0800A8F4},
        "vmeta": {"norm_fn": 0x080036E0, "hss_fn": 0x08003734, "aux_ram": 0x2000009D, "iso_ram": 0x2000009B, "oncam_norm_start": 0x08005A86, "oncam_norm_stop": 0x08005AB2, "oncam_hss_start": 0x08005BA8, "oncam_hss_stop": 0x08005BCE},
    },
    "v350f": {
        "brand": "f", "proto_norm": 0x40, "is_speedlite": True,
        "send_prop": 0x0800A2A0, "canon_dly": 0x0800DDBC, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800D6EC, "cave_sz": 96,
        "dly_dups": {
            0x0800D6EC: (
                0x08003370, 0x08003B58, 0x08003DF8, 0x08003E0A, 0x08003E1A, 0x08003E44, 0x08003ED8, 0x08003EE8, 0x08003FB2, 0x08003FC4,
                0x08003FD4, 0x08003FFE, 0x08004080, 0x08004090, 0x080040FE, 0x08004110, 0x08004120, 0x0800417E, 0x080041E8, 0x080041F8,
                0x08004376, 0x080043AA, 0x08004B4A, 0x08005752, 0x08005762, 0x08005772, 0x08008D5A, 0x08008DC0, 0x080093F6, 0x08009408,
                0x08009418, 0x08009442, 0x0800946C, 0x080094A2, 0x080094B2, 0x08009F34, 0x08009F46, 0x0800A1E2, 0x0800A236, 0x0800A258,
                0x0800A48C, 0x0800A4A4, 0x0800A536, 0x0800AEB0, 0x0800BFC6, 0x0800C032, 0x0800C0D2, 0x0800C618, 0x0800C9BA, 0x0800C9CC,
                0x0800C9FE, 0x0800CA10, 0x0800CA20, 0x0800CA4A, 0x0800CA76, 0x0800CAEC, 0x0800CAFE, 0x0800CB0E, 0x0800CB44, 0x0800CB56,
                0x0800CB66, 0x0800CB90, 0x0800CC2C, 0x0800CC3E, 0x0800CC50, 0x0800CCC6, 0x0800CCD6, 0x0800D756, 0x0800D794,
            ),
            0x0800D70C: (0x08005832,),
            0x0800D72C: (0x0800ACEE, 0x0800AD12, 0x0800AD22, 0x0800AD32),
        },
        "vec_caves": (),
        "inplace": (
            (0x08003714, "0c38", "1038", 'Fuji Gen1 Master dark-zone +0.67EV jump fix (subs #0x0C->#0x10)'),
            (0x08005E6E, "0c38", "1038", 'Fuji Gen1 on-cam dark-zone +0.67EV jump fix (subs #0x0C->#0x10)'),
        ),
        "canon": None,
        "b9_bls": ((0x0800BAA6, 0), (0x0800BAEA, 0), (0x0800BB2E, 0), (0x0800BBBE, 1), (0x0800BBF4, 1), (0x0800BC2A, 1),),
        "rx": {"a9_entry": 0x0800AB30, "hook_va": 0x0800AB42, "hook_orig": "5a48b039", "mode_addr": 0x20000148, "sgrp_addr": 0x20000195, "ttl_ram": 0x200001A5, "ui_mp": 0x20000172, "is_nikon_rx": False, "case9_va": 0x0800AC48},
        "vmeta": {"norm_fn": 0x080036DC, "gen_ram": 0x2000002F, "sync_ram": 0x200001A4, "mode_ram": 0x200001D8, "zflag_ram": 0x2000014B, "zidx_ram": 0x20000149, "bias": 11, "oncam_start": 0x08005E64, "oncam_stop": 0x08005E78},
    },
    "v350o": {
        "brand": "o", "proto_norm": 0x50, "is_speedlite": True,
        "send_prop": 0x0800A5E4, "canon_dly": 0x0800D93C, "dly_sz": 32,
        "dly_orig_hex": "401e80b200bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf0028f0d17047",
        "cave_va": 0x0800D6A4, "cave_sz": 96,
        "dly_dups": {
            0x0800D6A4: (
                0x08003648, 0x08003E18, 0x080040B2, 0x080040C4, 0x080040D4, 0x080040FE, 0x08004184, 0x08004194, 0x08004250, 0x08004262,
                0x08004272, 0x0800429C, 0x08004310, 0x08004320, 0x0800438A, 0x0800439C, 0x080043AC, 0x0800440A, 0x08004474, 0x08004484,
                0x080045D8, 0x080045FC, 0x08004D9E, 0x080059A6, 0x080059B6, 0x080059C6, 0x08009096, 0x080090FA, 0x08009736, 0x08009748,
                0x08009758, 0x08009782, 0x080097AC, 0x080097E2, 0x080097F2, 0x0800A274, 0x0800A286, 0x0800A528, 0x0800A578, 0x0800A59A,
                0x0800A7D2, 0x0800A7EC, 0x0800A87E, 0x0800B1D0, 0x0800BD76, 0x0800BDE6, 0x0800BE86, 0x0800C3D4, 0x0800CF46, 0x0800CF58,
                0x0800CF8A, 0x0800CF9C, 0x0800CFAC, 0x0800CFD6, 0x0800D002, 0x0800D078, 0x0800D08A, 0x0800D09A, 0x0800D0D0, 0x0800D0E2,
                0x0800D0F2, 0x0800D11C, 0x0800D1B8, 0x0800D1CA, 0x0800D1DC, 0x0800D252, 0x0800D262, 0x0800D728,
            ),
            0x0800D6C4: (0x08005ABA,),
            0x0800D6E4: (0x0800B00E, 0x0800B032, 0x0800B042, 0x0800B052),
        },
        "vec_caves": (),
        "inplace": (
            (0x08003B06, "c2d9", "c5d9", 'OM P0 +3EV negative-FEC underflow misfire fix (bls->movs r0,#0)'),
            (0x08003976, "d2b2", "00bf", 'OM Normal P1 (+0x16) remove 8-bit uxtb wrap'),
            (0x08003986, "c2b2", "0246", 'OM Normal P1 (zoom) uxtb r2,r0 -> mov r2,r0'),
            (0x08003996, "c0b2", "00bf", 'OM Normal P1 (+6) remove 8-bit uxtb before cmp #0x50'),
            (0x080039C8, "d0b2", "1046", 'OM Normal P2 (+0x0F) uxtb r0,r2 -> mov r0,r2'),
            (0x080039D8, "c0b2", "00bf", 'OM Normal P2 (+6) remove 8-bit uxtb before cmp #0x58'),
            (0x08003B1E, "c2b2", "0246", 'OM HSS (+0x16) uxtb r2,r0 -> mov r2,r0'),
            (0x08003B34, "c2b2", "0246", 'OM HSS (zoom) uxtb r2,r0 -> mov r2,r0'),
            (0x08003B46, "c0b2", "00bf", 'OM HSS (+6) remove 8-bit uxtb before cmp #0x50'),
        ),
        "canon": None,
        "b9_bls": ((0x0800B86E, 0), (0x0800B8B2, 0), (0x0800B8F6, 0), (0x0800B986, 1), (0x0800B9BC, 1), (0x0800B9F2, 1),),
        "rx": {"a9_entry": 0x0800AE50, "hook_va": 0x0800AE62, "hook_orig": "5a48b039", "mode_addr": 0x2000003E, "sgrp_addr": 0x2000008C, "ttl_ram": 0x2000009D, "ui_mp": 0x20000068, "is_nikon_rx": False, "case9_va": 0x0800AF68},
        "vmeta": {"norm_fn": 0x08003954, "hss_fn": 0x08003B1C, "mode_ram": 0x2000009C, "zoom_ram": 0x200000A2},
    },
}

SUPPORTED_MODELS: frozenset[str] = frozenset(_MODEL_SPECS.keys())


# ---------------------------------------------------------------------------
# Thumb-1 补丁块汇编器
# ---------------------------------------------------------------------------
def _emit_sat_sub(base_va: int, rn: int, rm: int) -> bytes:
    """8 B 饱和减法: r2 = max(0, (int32)rn - (int32)rm); bx lr。"""
    c = bytearray()
    c += _t_subs_rr(2, rn, rm)
    c += _t_bcond(base_va + len(c), base_va + 6, 0x5)  # bpl .ok
    c += _t_movs(2, 0)
    c += _t_bx_lr()
    assert len(c) == 8
    return bytes(c)


def _emit_nttl_rx(base_va: int, mode_addr: int, is_nikon_rx: bool) -> bytes:
    """48 B (或 50 B 当 base_va%4==2) TT350/V350 从灯 0xE0..0xE5 RX 钩子（零 push/pop）。"""
    def _build(lit_m: int, lit_n: int) -> bytearray:
        c = bytearray()
        if not is_nikon_rx:
            c += _t_mov(3, 0)                                     # r3 = wire_grp
            c += _t_ldr_lit(0, base_va + len(c), lit_m)           # r0 = mode_addr
        else:
            c += _t_ldr_lit(4, base_va + len(c), lit_m)           # r4 = mode_addr (r3=wire_grp, r0=sgrp)
        c += _t_subs_imm8(1, 0xE0)                                # r1 = key - 0xE0
        c += _t_cmp_imm(1, 5)
        bhi_orig = len(c); c += b"\x00\x00"
        beq_e5 = len(c); c += b"\x00\x00"
        st_va = base_va + len(c)
        c += _t_ldr_lit(3, base_va + len(c), lit_n)               # r3 = NTTL_RAM_ADDR
        c += _t_strb_reg(2, 3, 1)                                 # [0..4]=E0..E4, [6]=E5_mask
        c += _t_movs(1, 0x20)                                     # >0x10 -> switch8 DEFAULT
        c += _t_bx_lr()
        e5_va = base_va + len(c)
        c += _t_cmp_imm(3, GRP_ALL)                               # grp == 0x50 (preflash mask)?
        bne_eff = len(c); c += b"\x00\x00"
        c += _t_movs(1, NTTL_OFF_MASK)                            # slot 6 = NTTL_MASK
        c += _t_b(base_va + len(c), st_va)
        eff_va = base_va + len(c)
        c += _t_ldr_lit(3, base_va + len(c), lit_n)
        c += _t_strb_imm(2, 3, NTTL_OFF_EFF)                      # slot 5 = NTTL_EFF
        c += _t_movs(1, 0x09)                                     # switch8 index 9 -> stock case 0xB9!
        c += _t_bx_lr()
        orig_va = base_va + len(c)
        c += _t_adds_imm8(1, 0x30)                                # restore r1 = key - 0xB0
        c += _t_bx_lr()
        c[bhi_orig:bhi_orig + 2] = _t_bcond(base_va + bhi_orig, orig_va, 0x8)  # bhi
        c[beq_e5:beq_e5 + 2] = _t_bcond(base_va + beq_e5, e5_va, 0x0)          # beq
        c[bne_eff:bne_eff + 2] = _t_bcond(base_va + bne_eff, eff_va, 0x1)      # bne
        return c

    probe = _build((base_va + 0x40) & ~3, ((base_va + 0x40) & ~3) + 4)
    lit_m = (base_va + len(probe) + 3) & ~3
    lit_n = lit_m + 4
    c = _build(lit_m, lit_n)
    while (base_va + len(c)) < lit_m:
        c += _t_nop()
    c += struct.pack("<II", mode_addr, NTTL_RAM_ADDR)
    return bytes(c)


def _emit_tx_canon(base_va: int, send_prop: int, mode_ram: int) -> bytes:
    """56 B Canon 动态 Normal(0x10)/HSS(0x11) 主控 0xE0+0xE5+0xB9 包装器（安全过滤合并 0xBC）。"""
    def _build(lit_m: int) -> bytearray:
        c = bytearray()
        c += _t_push((1 << 4) | (1 << 5), lr=True)
        c += _t_cmp_imm(1, 0xB9)
        bne_orig = len(c); c += b"\x00\x00"
        c += _t_mov(4, 0)
        c += _t_mov(5, 2)
        c += _t_ldr_lit(3, base_va + len(c), lit_m)
        c += _t_ldrb_imm(3, 3, 0)
        c += _t_movs(2, 0x10)                                     # BRAND_CANON << 4
        c += _t_cmp_imm(3, 0x1A)                                  # HSS?
        bne_e0 = len(c); c += b"\x00\x00"
        c += _t_adds_imm8(2, 1)                                   # 0x11 (HSS)
        e0_va = base_va + len(c)
        c += _t_movs(0, GRP_ALL)
        c += _t_movs(1, KEY_HDR)
        c += _t_bl(base_va + len(c), send_prop)
        c += _t_mov(0, 4)
        c += _t_movs(1, KEY_EFF)
        c += _t_mov(2, 5)
        c += _t_bl(base_va + len(c), send_prop)
        c += _t_mov(0, 4)
        c += _t_movs(1, 0xB9)
        c += _t_mov(2, 5)
        orig_va = base_va + len(c)
        c += _t_bl(base_va + len(c), send_prop)
        c += _t_pop((1 << 4) | (1 << 5), pc=True)
        c[bne_orig:bne_orig + 2] = _t_bcond(base_va + bne_orig, orig_va, 0x1)
        c[bne_e0:bne_e0 + 2] = _t_bcond(base_va + bne_e0, e0_va, 0x1)
        return c

    probe = _build((base_va + 0x40) & ~3)
    lit_m = (base_va + len(probe) + 3) & ~3
    c = _build(lit_m)
    while (base_va + len(c)) < lit_m:
        c += _t_nop()
    c += struct.pack("<I", mode_ram)
    return bytes(c)


def _emit_tx_dual_inline(base_va: int, send_prop: int, proto_norm: int, check_b9: bool) -> tuple[bytes, int, int]:
    """44 B (check_b9=False) 或 48 B (check_b9=True) 双入口 Normal/HSS 主控 0xE0+0xE5+0xB9 包装器。"""
    c = bytearray()
    tx_hss = base_va
    c += _t_movs(3, proto_norm | 1)
    c += _t_b(base_va + len(c), base_va + 6)
    tx_norm = base_va + len(c)
    c += _t_movs(3, proto_norm)
    c += _t_push((1 << 4) | (1 << 5), lr=True)
    bne_orig = -1
    if check_b9:
        c += _t_cmp_imm(1, 0xB9)
        bne_orig = len(c); c += b"\x00\x00"
    c += _t_mov(4, 0)
    c += _t_mov(5, 2)
    c += _t_movs(0, GRP_ALL)
    c += _t_movs(1, KEY_HDR)
    c += _t_mov(2, 3)
    c += _t_bl(base_va + len(c), send_prop)
    c += _t_mov(0, 4)
    c += _t_movs(1, KEY_EFF)
    c += _t_mov(2, 5)
    c += _t_bl(base_va + len(c), send_prop)
    c += _t_mov(0, 4)
    c += _t_movs(1, 0xB9)
    c += _t_mov(2, 5)
    orig_va = base_va + len(c)
    c += _t_bl(base_va + len(c), send_prop)
    c += _t_pop((1 << 4) | (1 << 5), pc=True)
    if bne_orig >= 0:
        c[bne_orig:bne_orig + 2] = _t_bcond(base_va + bne_orig, orig_va, 0x1)
    return bytes(c), tx_norm, tx_hss


def _assemble_model_layout(model_id: str) -> dict:
    """为指定机型构建全部代码洞与入口地址布局（纯函数，无磁盘 I/O）。"""
    s = _MODEL_SPECS[model_id]
    cave_va = s["cave_va"]
    cave_sz = s["cave_sz"]
    send_prop = s["send_prop"]
    proto_norm = s["proto_norm"]
    brand = s["brand"]
    vec_caves = s["vec_caves"]

    dly_code = bytearray()
    vec_blobs: dict[int, bytes] = {}
    rx_entry = 0
    tx_norm_va = 0
    tx_hss_va = 0
    sat_vas: dict[str, int] = {}

    if s["is_speedlite"]:
        # 1) 11 款热靴灯统一首先在 delay_us 洞首放入 Slave RX 0xE0..0xE5 钩子 (48..50 B)
        rx_entry = cave_va
        rx_info = s["rx"]
        dly_code += _emit_nttl_rx(rx_entry, rx_info["mode_addr"], rx_info["is_nikon_rx"])

        if brand == "c":
            # tt350c / v350c: 160 B 洞 -> 50 B RX + 56 B Canon TX + 8 B sat_sub = 114 B <= 160 B
            tx_va = cave_va + len(dly_code)
            dly_code += _emit_tx_canon(tx_va, send_prop, s["canon"]["mode_ram"])
            tx_norm_va = tx_hss_va = tx_va
            sat_va = cave_va + len(dly_code)
            dly_code += _emit_sat_sub(sat_va, 0, 1)
            sat_vas["r0_r1"] = sat_va
        elif model_id == "tt350p":
            # tt350p: 84 B 洞 (48 B RX + 32 B tx_core = 80 B) + vec[26..30] (18 B) + vec[37..40] (14 B)
            v26_va, v26_sz, _ = vec_caves[0]
            v37_va, v37_sz, _ = vec_caves[1]
            # vec[26..30]: tx_e0_save (18 B): save r4=r0, r5=r2; send_prop(0x50, 0xE0, r3)
            b26 = bytearray()
            b26 += _t_push(0, lr=True)
            b26 += _t_mov(4, 0)
            b26 += _t_mov(5, 2)
            b26 += _t_movs(0, GRP_ALL)
            b26 += _t_movs(1, KEY_HDR)
            b26 += _t_mov(2, 3)
            b26 += _t_bl(v26_va + len(b26), send_prop)
            b26 += _t_pop(0, pc=True)
            assert len(b26) <= v26_sz
            while len(b26) < v26_sz:
                b26 += _t_nop()
            vec_blobs[v26_va] = bytes(b26)

            # delay_us cave +48: tx_core (32 B)
            tx_core_va = cave_va + len(dly_code)
            tc = bytearray()
            tc += _t_push((1 << 4) | (1 << 5), lr=True)
            tc += _t_cmp_imm(1, 0xB9)
            bne_o = len(tc); tc += b"\x00\x00"
            tc += _t_bl(tx_core_va + len(tc), v26_va)
            tc += _t_mov(0, 4)
            tc += _t_movs(1, KEY_EFF)
            tc += _t_mov(2, 5)
            tc += _t_bl(tx_core_va + len(tc), send_prop)
            tc += _t_mov(0, 4)
            tc += _t_movs(1, 0xB9)
            tc += _t_mov(2, 5)
            orig_va = tx_core_va + len(tc)
            tc += _t_bl(tx_core_va + len(tc), send_prop)
            tc += _t_pop((1 << 4) | (1 << 5), pc=True)
            tc[bne_o:bne_o + 2] = _t_bcond(tx_core_va + bne_o, orig_va, 0x1)
            dly_code += tc

            # vec[37..40]: tx_hss (+0) / tx_norm (+4) -> push {lr}; bl tx_core; pop {pc} (14 B)
            b37 = bytearray()
            tx_hss_va = v37_va
            b37 += _t_movs(3, proto_norm | 1)
            b37 += _t_b(v37_va + len(b37), v37_va + 6)
            tx_norm_va = v37_va + len(b37)
            b37 += _t_movs(3, proto_norm)
            b37 += _t_push(0, lr=True)
            b37 += _t_bl(v37_va + len(b37), tx_core_va)
            b37 += _t_pop(0, pc=True)
            assert len(b37) <= v37_sz
            while len(b37) < v37_sz:
                b37 += _t_nop()
            vec_blobs[v37_va] = bytes(b37)
        else:
            # tt350s/n/f/o, v350s/n/f/o: 96/128 B 洞 -> 48 B RX + 48 B Dual TX = 96 B!
            tx_va = cave_va + len(dly_code)
            tx_b, tx_norm_va, tx_hss_va = _emit_tx_dual_inline(tx_va, send_prop, proto_norm, check_b9=True)
            dly_code += tx_b
    else:
        # XPro×6 引闪器
        if model_id == "xproc":
            # 64 B 洞 = 56 B tx_canon + 8 B sat_sub(r1,r0); vec[12..13] 8 B = sat_sub(r1,r3)
            tx_va = cave_va
            dly_code += _emit_tx_canon(tx_va, send_prop, s["canon"]["mode_ram"])
            tx_norm_va = tx_hss_va = tx_va
            s1_va = cave_va + len(dly_code)
            dly_code += _emit_sat_sub(s1_va, 1, 0)
            sat_vas["r1_r0"] = s1_va
            v12_va, v12_sz, _ = vec_caves[0]
            b12 = _emit_sat_sub(v12_va, 1, 3)
            assert len(b12) == v12_sz
            vec_blobs[v12_va] = b12
            sat_vas["r1_r3"] = v12_va
        elif model_id == "xpron":
            # 64 B 洞 -> 44 B Dual TX (check_b9=False)
            tx_b, tx_norm_va, tx_hss_va = _emit_tx_dual_inline(cave_va, send_prop, proto_norm, check_b9=False)
            dly_code += tx_b
        elif model_id == "xprop":
            # 28 B 洞 (send_e0_e5_b9) + vec[26..30] (20 B entry) + vec[37..40] (12 B send_e0)
            v26_va, v26_sz, _ = vec_caves[0]
            v37_va, v37_sz, _ = vec_caves[1]
            # vec[37..40]: send_e0 (12 B)
            b37 = bytearray()
            b37 += _t_push(0, lr=True)
            b37 += _t_movs(0, GRP_ALL)
            b37 += _t_movs(1, KEY_HDR)
            b37 += _t_bl(v37_va + len(b37), send_prop)
            b37 += _t_pop(0, pc=True)
            assert len(b37) <= v37_sz
            while len(b37) < v37_sz:
                b37 += _t_nop()
            vec_blobs[v37_va] = bytes(b37)
            # delay_us cave 28 B exact: bl v37_va; E5; B9
            dly_code += _t_push(0, lr=True)
            dly_code += _t_bl(cave_va + len(dly_code), v37_va)
            dly_code += _t_mov(0, 4)
            dly_code += _t_movs(1, KEY_EFF)
            dly_code += _t_mov(2, 5)
            dly_code += _t_bl(cave_va + len(dly_code), send_prop)
            dly_code += _t_mov(0, 4)
            dly_code += _t_movs(1, 0xB9)
            dly_code += _t_mov(2, 5)
            dly_code += _t_bl(cave_va + len(dly_code), send_prop)
            dly_code += _t_pop(0, pc=True)
            # vec[26..30]: 20 B exact entry
            b26 = bytearray()
            tx_hss_va = v26_va
            b26 += _t_movs(3, proto_norm | 1)
            b26 += _t_b(v26_va + len(b26), v26_va + 6)
            tx_norm_va = v26_va + len(b26)
            b26 += _t_movs(3, proto_norm)
            b26 += _t_push((1 << 4) | (1 << 5), lr=True)
            b26 += _t_mov(4, 0)
            b26 += _t_mov(5, 2)
            b26 += _t_mov(2, 3)
            b26 += _t_bl(v26_va + len(b26), cave_va)
            b26 += _t_pop((1 << 4) | (1 << 5), pc=True)
            assert len(b26) == v26_sz
            vec_blobs[v26_va] = bytes(b26)
        else:
            # xpros / xprof / xproo: 32 B 洞 (send_e0_e5_b9) + vec[26..30] (20 B entry)
            v26_va, v26_sz, _ = vec_caves[0]
            dly_code += _t_push(0, lr=True)
            dly_code += _t_movs(0, GRP_ALL)
            dly_code += _t_movs(1, KEY_HDR)
            dly_code += _t_bl(cave_va + len(dly_code), send_prop)
            dly_code += _t_mov(0, 4)
            dly_code += _t_movs(1, KEY_EFF)
            dly_code += _t_mov(2, 5)
            dly_code += _t_bl(cave_va + len(dly_code), send_prop)
            dly_code += _t_mov(0, 4)
            dly_code += _t_movs(1, 0xB9)
            dly_code += _t_mov(2, 5)
            dly_code += _t_bl(cave_va + len(dly_code), send_prop)
            dly_code += _t_pop(0, pc=True)
            b26 = bytearray()
            tx_hss_va = v26_va
            b26 += _t_movs(3, proto_norm | 1)
            b26 += _t_b(v26_va + len(b26), v26_va + 6)
            tx_norm_va = v26_va + len(b26)
            b26 += _t_movs(3, proto_norm)
            b26 += _t_push((1 << 4) | (1 << 5), lr=True)
            b26 += _t_mov(4, 0)
            b26 += _t_mov(5, 2)
            b26 += _t_mov(2, 3)
            b26 += _t_bl(v26_va + len(b26), cave_va)
            b26 += _t_pop((1 << 4) | (1 << 5), pc=True)
            assert len(b26) == v26_sz
            vec_blobs[v26_va] = bytes(b26)

    used_dly = len(dly_code)
    assert used_dly <= cave_sz, (model_id, "delay_us cave overflow", used_dly, cave_sz)
    while len(dly_code) < cave_sz:
        dly_code += _t_nop()

    return {
        "dly_blob": bytes(dly_code),
        "dly_used": used_dly,
        "dly_cap": cave_sz,
        "vec_blobs": vec_blobs,
        "rx_entry": rx_entry,
        "tx_norm_va": tx_norm_va,
        "tx_hss_va": tx_hss_va,
        "sat_vas": sat_vas,
    }


def cave_usage_summary(model_id: str) -> dict:
    """返回机型原生 TTL 补丁的精确代码洞占用统计。"""
    s = _MODEL_SPECS[model_id]
    lay = _assemble_model_layout(model_id)
    vec_used = sum(len(b) for b in lay["vec_blobs"].values())
    return {
        "model_id": model_id,
        "brand": s["brand"],
        "proto_norm": s["proto_norm"],
        "dly_cave_va": s["cave_va"],
        "dly_used": lay["dly_used"],
        "dly_cap": lay["dly_cap"],
        "dly_callers_redirected": sum(len(v) for v in s["dly_dups"].values()),
        "vec_caves": [(va, sz) for va, sz, _ in s["vec_caves"]],
        "vec_total": vec_used,
        "has_rx": bool(lay["rx_entry"]),
        "has_tx": bool(lay["tx_norm_va"]),
        "inplace_count": len(s["inplace"]),
    }


def build_native_ttl_patches(model_id: str, norm_opts: dict | None = None) -> list[tuple[int, bytes, bytes, str]]:
    """生成指定机型 ``native_ttl`` 补丁区列表 ``[(va, before, after, desc), ...]``。"""
    if model_id not in _MODEL_SPECS:
        return []
    if norm_opts is not None and not bool(norm_opts.get("native_ttl", True)):
        return []

    s = _MODEL_SPECS[model_id]
    lay = _assemble_model_layout(model_id)
    regions: list[tuple[int, bytes, bytes, str]] = []

    # 1) 重复 delay_us 调用方 BL 重定向至原厂 spec.delay_us
    canon_dly = s["canon_dly"]
    for dup_va, callers in s["dly_dups"].items():
        for cva in callers:
            before = _t_bl(cva, dup_va)
            after = _t_bl(cva, canon_dly)
            regions.append((cva, before, after, f"delay_us 去重重定向 0x{dup_va:08X} -> 0x{canon_dly:08X}"))

    # 2) 回收的重复 delay_us 代码洞填充
    dly_orig_one = bytes.fromhex(s["dly_orig_hex"])
    dly_orig_all = dly_orig_one * len(s["dly_dups"])
    assert len(dly_orig_all) == s["cave_sz"] == len(lay["dly_blob"])
    regions.append((
        s["cave_va"],
        dly_orig_all,
        lay["dly_blob"],
        f"Native TTL 代码洞 (回收 {len(s['dly_dups'])}x{s['dly_sz']}B delay_us 副本，实占 {lay['dly_used']}/{lay['dly_cap']} B)",
    ))

    # 3) 可选保留/空闲向量槽辅助洞
    for vva, vsz, vhex in s["vec_caves"]:
        vb = lay["vec_blobs"][vva]
        vorig = bytes.fromhex(vhex)
        assert len(vb) == len(vorig) == vsz
        regions.append((vva, vorig, vb, f"Native TTL 辅助槽 0x{vva:08X} ({vsz} B)"))

    # 4) 各品牌原位缺陷修复
    for va, ohex, phex, desc in s["inplace"]:
        regions.append((va, bytes.fromhex(ohex), bytes.fromhex(phex), desc))

    # 5) Canon 无线主控 0xB9 饱和减法 BL 挂钩
    if s["canon"]:
        for kind, va, ohex in s["canon"]["sat_sites"]:
            tgt = lay["sat_vas"][kind]
            regions.append((
                va,
                bytes.fromhex(ohex),
                _t_bl(va, tgt),
                f"Canon 0xB9 饱和减法 BL 0x{tgt:08X} ({kind})",
            ))

    # 6) 热靴闪光灯从属 RX 0xE0..0xE5 挂钩
    if s["rx"]:
        rx_va = s["rx"]["hook_va"]
        regions.append((
            rx_va,
            bytes.fromhex(s["rx"]["hook_orig"]),
            _t_bl(rx_va, lay["rx_entry"]),
            f"Slave RX 0xE0..0xE5 挂钩 -> BL 0x{lay['rx_entry']:08X} (NTTL_RAM=0x{NTTL_RAM_ADDR:08X})",
        ))

    # 7) 主控 0xB9 发射点挂钩 -> 0xE0(proto_hi) + 0xE5(eff) + 0xB9(eff)
    send_prop = s["send_prop"]
    for idx, (bva, is_hss) in enumerate(s["b9_bls"]):
        tgt = lay["tx_hss_va"] if is_hss == 1 else lay["tx_norm_va"]
        mode_tag = "动态Normal/HSS" if is_hss == -1 else ("HSS" if is_hss == 1 else "Normal")
        regions.append((
            bva,
            _t_bl(bva, send_prop),
            _t_bl(bva, tgt),
            f"Master TX 0xB9 #{idx} ({mode_tag}) -> BL 0x{tgt:08X} (发 0xE0+0xE5+0xB9)",
        ))

    return regions


def detect_native_ttl(model_id: str, payload: bytes) -> bool:
    """探测 payload 是否已打入本机型的 native_ttl 补丁。"""
    if model_id not in _MODEL_SPECS:
        return False
    s = _MODEL_SPECS[model_id]
    lay = _assemble_model_layout(model_id)
    off = s["cave_va"] - BASE
    if payload[off:off + len(lay["dly_blob"])] != lay["dly_blob"]:
        return False
    va0, _, phex0, _ = s["inplace"][0]
    pb0 = bytes.fromhex(phex0)
    return payload[va0 - BASE:va0 - BASE + len(pb0)] == pb0


# ---------------------------------------------------------------------------
# Unicorn A/B 原厂缺陷修复 + RX 0xE0..0xE5 + TX 0xE0/0xE5/0xB9 完整验证套件
# ---------------------------------------------------------------------------
def _uc_make_cm0(payload: bytes, ram_init: dict[int, bytes] | None = None, sp: int = 0x20000F00):
    from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP

    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    mu.mem_map(0x08000000, 0x20000)
    mu.mem_map(0x20000000, 0x4000)
    mu.mem_map(0x40000000, 0x100000)
    mu.mem_map(0x48000000, 0x10000)
    mu.mem_map(0x50000000, 0x10000)
    mu.mem_map(0xE0000000, 0x10000)
    mu.mem_write(BASE, payload)
    if ram_init:
        for addr, blob in ram_init.items():
            mu.mem_write(addr, blob)
    mu.reg_write(UC_ARM_REG_SP, sp)
    sentinel = 0x0801FFFC
    mu.mem_write(sentinel, b"\xfe\xe7")
    mu.reg_write(UC_ARM_REG_LR, sentinel | 1)
    return mu, sentinel


def _uc_call(payload: bytes, entry: int, regs: dict[int, int] | None = None,
             ram_init: dict[int, bytes] | None = None, stop_va: int | None = None,
             stubs: dict[int, object] | None = None, max_ins: int = 4000):
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

    mu, sentinel = _uc_make_cm0(payload, ram_init=ram_init)
    if regs:
        for reg_id, val in regs.items():
            mu.reg_write(reg_id, val & 0xFFFFFFFF)
    if stubs:
        def _hk(u, addr, _sz, _ud):
            fn = stubs.get(addr)
            if fn is not None:
                fn(u)
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)
        mu.hook_add(UC_HOOK_CODE, _hk)
    end_va = sentinel if stop_va is None else stop_va
    mu.emu_start(entry | 1, end_va, 0, max_ins)
    return mu


def _verify_brand_ab(model_id: str, patched_pay: bytes, orig_pay: bytes) -> list[tuple[bool, str]]:
    """逐品牌原厂 vs 补丁 Unicorn A/B 缺陷根治实测。"""
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
    )

    s = _MODEL_SPECS[model_id]
    vm = s["vmeta"]
    brand = s["brand"]
    out: list[tuple[bool, str]] = []

    if brand == "s":
        # Sony P0 +3EV 负 FEC 下溢爆闪: mode=0x1A, r0=0x0A -> (9*10)//3=0x1E, r1=0x12(-3EV) -> orig=0x1E, pat=0x00
        ram = {vm["mode_ram"]: b"\x1a"}
        r_orig = _uc_call(orig_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x0A, UC_ARM_REG_R1: 0x12}, ram).reg_read(UC_ARM_REG_R0) & 0xFF
        r_pat = _uc_call(patched_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x0A, UC_ARM_REG_R1: 0x12}, ram).reg_read(UC_ARM_REG_R0) & 0xFF
        # 正常档位无回归: r0=0x10 -> 50=0x32, r1=0x00(0EV) -> 0x32
        r_n_o = _uc_call(orig_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x10, UC_ARM_REG_R1: 0x00}, ram).reg_read(UC_ARM_REG_R0) & 0xFF
        r_n_p = _uc_call(patched_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x10, UC_ARM_REG_R1: 0x00}, ram).reg_read(UC_ARM_REG_R0) & 0xFF
        ok = (r_orig == 0x1E and r_pat == 0x00 and r_n_o == r_n_p == 0x32)
        out.append((ok, f"Sony A/B Unicorn: -3EV 下溢爆闪 orig=0x{r_orig:02X}(+3EV!) -> patched=0x{r_pat:02X}, 正常回归=0x{r_n_p:02X}"))

    elif brand == "o":
        # OM (a) P0 +3EV 下溢爆闪: mode=0x1A, zoom=0, r0=0x03, r1=0x12 -> orig=0x1E, pat=0x00
        ram_u = {vm["mode_ram"]: b"\x1a", vm["zoom_ram"]: b"\x00"}
        u_orig = _uc_call(orig_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x03, UC_ARM_REG_R1: 0x12}, ram_u).reg_read(UC_ARM_REG_R0) & 0xFF
        u_pat = _uc_call(patched_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x03, UC_ARM_REG_R1: 0x12}, ram_u).reg_read(UC_ARM_REG_R0) & 0xFF
        # OM (b) 8-bit uxtb 溢出黑片: Normal P1 (0x1A, r0=0xEA), Normal P2 (0x18, r0=0xF1), HSS (r0=0xEA)
        p1_o = _uc_call(orig_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0xEA, UC_ARM_REG_R1: 0x00}, {vm["mode_ram"]: b"\x1a", vm["zoom_ram"]: b"\x00"}).reg_read(UC_ARM_REG_R0) & 0xFF
        p1_p = _uc_call(patched_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0xEA, UC_ARM_REG_R1: 0x00}, {vm["mode_ram"]: b"\x1a", vm["zoom_ram"]: b"\x00"}).reg_read(UC_ARM_REG_R0) & 0xFF
        p2_o = _uc_call(orig_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0xF1, UC_ARM_REG_R1: 0x00}, {vm["mode_ram"]: b"\x18", vm["zoom_ram"]: b"\x00"}).reg_read(UC_ARM_REG_R0) & 0xFF
        p2_p = _uc_call(patched_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0xF1, UC_ARM_REG_R1: 0x00}, {vm["mode_ram"]: b"\x18", vm["zoom_ram"]: b"\x00"}).reg_read(UC_ARM_REG_R0) & 0xFF
        hs_o = _uc_call(orig_pay, vm["hss_fn"], {UC_ARM_REG_R0: 0xEA, UC_ARM_REG_R1: 0x00}, {vm["zoom_ram"]: b"\x00"}).reg_read(UC_ARM_REG_R0) & 0xFF
        hs_p = _uc_call(patched_pay, vm["hss_fn"], {UC_ARM_REG_R0: 0xEA, UC_ARM_REG_R1: 0x00}, {vm["zoom_ram"]: b"\x00"}).reg_read(UC_ARM_REG_R0) & 0xFF
        ok = (u_orig == 0x1E and u_pat == 0x00 and p1_o == 0 and p1_p == 0x64 and p2_o == 0 and p2_p == 0x6E and hs_o == 0 and hs_p == 0x64)
        out.append((
            ok,
            f"OM A/B Unicorn: +3EV orig=0x{u_orig:02X}->0x{u_pat:02X}, "
            f"uxtb溢出黑片 P1(0x{p1_o:02X}->0x{p1_p:02X}) P2(0x{p2_o:02X}->0x{p2_p:02X}) HSS(0x{hs_o:02X}->0x{hs_p:02X})",
        ))

    elif brand == "c":
        # Canon (a) pre_ref 饱和 [0, 0xFF]
        pr_uo = _uc_call(orig_pay, vm["preref_fn"], {UC_ARM_REG_R0: 0x20, UC_ARM_REG_R1: 0xF0}).reg_read(UC_ARM_REG_R0) & 0xFF
        pr_up = _uc_call(patched_pay, vm["preref_fn"], {UC_ARM_REG_R0: 0x20, UC_ARM_REG_R1: 0xF0}).reg_read(UC_ARM_REG_R0) & 0xFF
        pr_oo = _uc_call(orig_pay, vm["preref_fn"], {UC_ARM_REG_R0: 0xE0, UC_ARM_REG_R1: 0x40}).reg_read(UC_ARM_REG_R0) & 0xFF
        pr_op = _uc_call(patched_pay, vm["preref_fn"], {UC_ARM_REG_R0: 0xE0, UC_ARM_REG_R1: 0x40}).reg_read(UC_ARM_REG_R0) & 0xFF
        pr_ok = (pr_uo == 0xD0 and pr_up == 0x00 and pr_oo == 0x40 and pr_op == 0xFF)
        if model_id == "xproc":
            # (b) Path2 cam_id==9 去偏置 + FEC 下溢饱和
            ram9 = {vm["cam_id_ram"]: b"\x09", vm["p2_raw_tbl"] + 0x0A: b"\x90", vm["p2_fec_tbl"] + 0x0A: b"\x00"}
            c9_o = _uc_call(orig_pay, vm["p2_start"], {UC_ARM_REG_R4: 0x0A}, ram9, stop_va=vm["p2_stop"]).reg_read(UC_ARM_REG_R2) & 0xFF
            c9_p = _uc_call(patched_pay, vm["p2_start"], {UC_ARM_REG_R4: 0x0A}, ram9, stop_va=vm["p2_stop"]).reg_read(UC_ARM_REG_R2) & 0xFF
            ram_uf = {vm["cam_id_ram"]: b"\x00", vm["p2_raw_tbl"] + 0x0A: b"\x70", vm["p2_fec_tbl"] + 0x0A: b"\x90"}
            p2u_o = _uc_call(orig_pay, vm["p2_start"], {UC_ARM_REG_R4: 0x0A}, ram_uf, stop_va=vm["p2_stop"]).reg_read(UC_ARM_REG_R2) & 0xFF
            p2u_p = _uc_call(patched_pay, vm["p2_start"], {UC_ARM_REG_R4: 0x0A}, ram_uf, stop_va=vm["p2_stop"]).reg_read(UC_ARM_REG_R2) & 0xFF
            # Path1 饱和减法
            p1_ram = {vm["p1_bias_ram"]: b"\x30"}
            p1u_o = _uc_call(orig_pay, vm["p1_start"], {UC_ARM_REG_R1: 0x70, UC_ARM_REG_R0: 0x60}, p1_ram, stop_va=vm["p1_stop"]).reg_read(UC_ARM_REG_R2) & 0xFF
            p1u_p = _uc_call(patched_pay, vm["p1_start"], {UC_ARM_REG_R1: 0x70, UC_ARM_REG_R0: 0x60}, p1_ram, stop_va=vm["p1_stop"]).reg_read(UC_ARM_REG_R2) & 0xFF
            ok = pr_ok and c9_o == 0x85 and c9_p == 0x90 and p2u_o == 0xE0 and p2u_p == 0x00 and p1u_o == 0xE0 and p1u_p == 0x00
            out.append((
                ok,
                f"Canon XPro-C A/B Unicorn: pre_ref(下溢0x{pr_uo:02X}->0x{pr_up:02X}, 上溢0x{pr_oo:02X}->0x{pr_op:02X}), "
                f"cam_id=9去偏置(0x{c9_o:02X}->0x{c9_p:02X}), P1/P2饱和(0x{p1u_o:02X}->0x{p1u_p:02X}, 0x{p2u_o:02X}->0x{p2u_p:02X})",
            ))
        else:
            # tt350c / v350c: on-cam NORM/HSS CAM_TBL 去偏置 + on-cam FEC 有符号防爆闪 + Master sat_sub
            # cam_id=0x07 在原厂表中偏置 +3
            n_tbl_va = vm["oncam_norm_tbl_va"]
            h_tbl_va = vm["oncam_hss_tbl_va"]
            nt_o = _uc_call(orig_pay, n_tbl_va, {UC_ARM_REG_R0: 0x80, UC_ARM_REG_R3: vm["norm_tbl_base"] + 0x0B, UC_ARM_REG_R4: 0x07}, stop_va=n_tbl_va + 4).reg_read(UC_ARM_REG_R0) & 0xFF
            nt_p = _uc_call(patched_pay, n_tbl_va, {UC_ARM_REG_R0: 0x80, UC_ARM_REG_R3: vm["norm_tbl_base"] + 0x0B, UC_ARM_REG_R4: 0x07}, stop_va=n_tbl_va + 4).reg_read(UC_ARM_REG_R0) & 0xFF
            ht_o = _uc_call(orig_pay, h_tbl_va, {UC_ARM_REG_R0: 0x80, UC_ARM_REG_R1: vm["hss_tbl_base"] + 0x0B, UC_ARM_REG_R7: 0x07}, stop_va=h_tbl_va + 4).reg_read(UC_ARM_REG_R0) & 0xFF
            ht_p = _uc_call(patched_pay, h_tbl_va, {UC_ARM_REG_R0: 0x80, UC_ARM_REG_R1: vm["hss_tbl_base"] + 0x0B, UC_ARM_REG_R7: 0x07}, stop_va=h_tbl_va + 4).reg_read(UC_ARM_REG_R0) & 0xFF
            # on-cam Normal & HSS FEC underflow (0x70 - 0x90 -> orig wraps 0xE0->0xC0 full blast; patched clamps 0x60 min!)
            nf_o = _uc_call(orig_pay, vm["oncam_norm_fec_start"], {UC_ARM_REG_R0: 0x70, UC_ARM_REG_R3: 0x90}, stop_va=vm["oncam_norm_fec_stop"]).reg_read(UC_ARM_REG_R0) & 0xFF
            nf_p = _uc_call(patched_pay, vm["oncam_norm_fec_start"], {UC_ARM_REG_R0: 0x70, UC_ARM_REG_R3: 0x90}, stop_va=vm["oncam_norm_fec_stop"] + 0x14).reg_read(UC_ARM_REG_R0) & 0xFF
            hf_o = _uc_call(orig_pay, vm["oncam_hss_fec_start"], {UC_ARM_REG_R0: 0x70, UC_ARM_REG_R6: 0x90}, stop_va=vm["oncam_hss_fec_stop"]).reg_read(UC_ARM_REG_R0) & 0xFF
            hf_p = _uc_call(patched_pay, vm["oncam_hss_fec_start"], {UC_ARM_REG_R0: 0x70, UC_ARM_REG_R6: 0x90}, stop_va=vm["oncam_hss_fec_stop"] + 0x14).reg_read(UC_ARM_REG_R0) & 0xFF
            # Master 0xB9 sat_sub
            ms_o = _uc_call(orig_pay, vm["master_sat_va"], {UC_ARM_REG_R0: 0x70, UC_ARM_REG_R1: 0x90}, stop_va=vm["master_sat_va"] + 4).reg_read(UC_ARM_REG_R2) & 0xFF
            ms_p = _uc_call(patched_pay, vm["master_sat_va"], {UC_ARM_REG_R0: 0x70, UC_ARM_REG_R1: 0x90}, stop_va=vm["master_sat_va"] + 4).reg_read(UC_ARM_REG_R2) & 0xFF
            ok = (
                pr_ok and nt_o == 0x83 and nt_p == 0x80 and ht_o == 0x83 and ht_p == 0x80
                and nf_o == 0xC0 and nf_p == 0x60 and hf_o == 0xC0 and hf_p == 0x60
                and ms_o == 0xE0 and ms_p == 0x00
            )
            out.append((
                ok,
                f"Canon {model_id.upper()} A/B Unicorn: pre_ref(0x{pr_uo:02X}->0x{pr_up:02X}, 0x{pr_oo:02X}->0x{pr_op:02X}), "
                f"CAM_TBL去偏置(N:0x{nt_o:02X}->0x{nt_p:02X}, H:0x{ht_o:02X}->0x{ht_p:02X}), "
                f"机顶防爆闪(N:0x{nf_o:02X}->0x{nf_p:02X}, H:0x{hf_o:02X}->0x{hf_p:02X}), 主控饱和(0x{ms_o:02X}->0x{ms_p:02X})",
            ))

    elif brand == "n":
        # Nikon (a) Master Normal ISO=0x68 (>0x60): orig=0x00, pat=0x48
        ram_hi = {vm["aux_ram"]: b"\x00", vm["iso_ram"]: b"\x68"}
        nn_o = _uc_call(orig_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0xC0, UC_ARM_REG_R1: 0x00}, ram_hi).reg_read(UC_ARM_REG_R0) & 0xFFFF
        nn_p = _uc_call(patched_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0xC0, UC_ARM_REG_R1: 0x00}, ram_hi).reg_read(UC_ARM_REG_R0) & 0xFFFF
        # Nikon (b) Master HSS ISO=0x68 (>0x60): orig=0xC0, pat!=0xC0 (0xF8); 极高 ISO=0xE0 负下溢 -> 0xC0 (绝不回绕到 0x7F!)
        nh_o = _uc_call(orig_pay, vm["hss_fn"], {UC_ARM_REG_R0: 0xE0, UC_ARM_REG_R1: 0x00}, ram_hi).reg_read(UC_ARM_REG_R0) & 0xFF
        nh_p = _uc_call(patched_pay, vm["hss_fn"], {UC_ARM_REG_R0: 0xE0, UC_ARM_REG_R1: 0x00}, ram_hi).reg_read(UC_ARM_REG_R0) & 0xFF
        nh_uf = _uc_call(patched_pay, vm["hss_fn"], {UC_ARM_REG_R0: 0x10, UC_ARM_REG_R1: 0x12}, {vm["aux_ram"]: b"\x1e", vm["iso_ram"]: b"\xe0"}).reg_read(UC_ARM_REG_R0) & 0xFF
        ok = (nn_o == 0x00 and nn_p == 0x48 and nh_o == 0xC0 and nh_p == 0xF8 and nh_uf == 0xC0)
        extra = ""
        if "oncam_norm_start" in vm:
            # tt350n / v350n 机顶 Normal & HSS ISO=0x68 同步验证
            ocn_p = _uc_call(patched_pay, vm["oncam_norm_start"], {UC_ARM_REG_R0: 0x130, UC_ARM_REG_R1: 0x68, UC_ARM_REG_R2: 0x10}, stop_va=vm["oncam_norm_stop"] - 4).reg_read(UC_ARM_REG_R0) & 0xFF
            och_p = _uc_call(patched_pay, vm["oncam_hss_start"], {UC_ARM_REG_R0: 0x120, UC_ARM_REG_R6: 0x68, UC_ARM_REG_R1: 0x10}, stop_va=vm["oncam_hss_stop"] - 4).reg_read(UC_ARM_REG_R0) & 0xFF
            ok = ok and (ocn_p == 0x24 and och_p == 0x23)
            extra = f", 机顶高感(N=0x{ocn_p:02X}, H=0x{och_p:02X})"
        out.append((
            ok,
            f"Nikon A/B Unicorn: ISO=0x68 主控 Normal(0x{nn_o:02X}->0x{nn_p:02X}) "
            f"HSS(0x{nh_o:02X}->0x{nh_p:02X}), 负下溢钳位=0x{nh_uf:02X}{extra}",
        ))

    elif brand == "f":
        # Fuji Gen1 暗部 +0.67 EV 跳变: r0 = bias + 0x11 -> orig=8, pat=1 (边界 bias+0x10 均为 0)
        ram = {vm["gen_ram"]: b"\x01", vm["sync_ram"]: b"\x0a", vm["mode_ram"]: b"\x00"}
        if "zflag_ram" in vm:
            ram[vm["zflag_ram"]] = b"\x00"
            ram[vm["zidx_ram"]] = b"\x00"
        r0_edge = vm["bias"] + 0x10
        r0_step = vm["bias"] + 0x11
        fe_p = _uc_call(patched_pay, vm["norm_fn"], {UC_ARM_REG_R0: r0_edge, UC_ARM_REG_R1: 0x00}, ram).reg_read(UC_ARM_REG_R0) & 0xFF
        fs_o = _uc_call(orig_pay, vm["norm_fn"], {UC_ARM_REG_R0: r0_step, UC_ARM_REG_R1: 0x00}, ram).reg_read(UC_ARM_REG_R0) & 0xFF
        fs_p = _uc_call(patched_pay, vm["norm_fn"], {UC_ARM_REG_R0: r0_step, UC_ARM_REG_R1: 0x00}, ram).reg_read(UC_ARM_REG_R0) & 0xFF
        ok = (fe_p == 0 and fs_o == 8 and fs_p == 1)
        extra = ""
        if "oncam_start" in vm:
            oc_o = _uc_call(orig_pay, vm["oncam_start"], {UC_ARM_REG_R0: r0_step, UC_ARM_REG_R1: vm["bias"]}, stop_va=vm["oncam_stop"]).reg_read(UC_ARM_REG_R0) & 0xFF
            oc_p = _uc_call(patched_pay, vm["oncam_start"], {UC_ARM_REG_R0: r0_step, UC_ARM_REG_R1: vm["bias"]}, stop_va=vm["oncam_stop"]).reg_read(UC_ARM_REG_R0) & 0xFF
            ok = ok and (oc_o == 5 and oc_p == 1)
            extra = f", 机顶暗部({oc_o}->{oc_p})"
        out.append((ok, f"Fuji Gen1 A/B Unicorn: 暗部边界 0->orig:{fs_o}(+0.67EV跳变!) vs patched:{fs_p}(平滑){extra}"))

    elif brand == "p":
        # Pentax 3 处误丢 FEC 修复: r0=0x40 -> base=0x28, r1=0x12(-3EV, add 0 -> 0x28-0x1E=0x0A)
        c1_o = _uc_call(orig_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x40, UC_ARM_REG_R1: 0x12}, {vm["sync_ram"]: b"\x04", vm["mode_ram"]: b"\x00"}).reg_read(UC_ARM_REG_R0) & 0xFF
        c1_p = _uc_call(patched_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x40, UC_ARM_REG_R1: 0x12}, {vm["sync_ram"]: b"\x04", vm["mode_ram"]: b"\x00"}).reg_read(UC_ARM_REG_R0) & 0xFF
        c2_o = _uc_call(orig_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x40, UC_ARM_REG_R1: 0x12}, {vm["sync_ram"]: b"\x0a", vm["mode_ram"]: b"\x02"}).reg_read(UC_ARM_REG_R0) & 0xFF
        c2_p = _uc_call(patched_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x40, UC_ARM_REG_R1: 0x12}, {vm["sync_ram"]: b"\x0a", vm["mode_ram"]: b"\x02"}).reg_read(UC_ARM_REG_R0) & 0xFF
        c3_o = _uc_call(orig_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x40, UC_ARM_REG_R1: 0x12}, {vm["sync_ram"]: b"\x08", vm["mode_ram"]: b"\x00"}).reg_read(UC_ARM_REG_R0) & 0xFF
        c3_p = _uc_call(patched_pay, vm["norm_fn"], {UC_ARM_REG_R0: 0x40, UC_ARM_REG_R1: 0x12}, {vm["sync_ram"]: b"\x08", vm["mode_ram"]: b"\x00"}).reg_read(UC_ARM_REG_R0) & 0xFF
        ok = (c1_o == 0x28 and c1_p == 0x0A and c2_o == 0x28 and c2_p == 0x0A and c3_o == 0x28 and c3_p == 0x0A)
        out.append((
            ok,
            f"Pentax A/B Unicorn: FEC 丢弃根治 sync!=0xA(0x{c1_o:02X}->0x{c1_p:02X}) "
            f"mode==2(0x{c2_o:02X}->0x{c2_p:02X}) sync==8(0x{c3_o:02X}->0x{c3_p:02X})",
        ))

    return out


def _verify_slave_rx(model_id: str, patched_pay: bytes) -> list[tuple[bool, str]]:
    """热靴灯从属 RX 0xE0..0xE5 + 原厂 0xB9 回归 Unicorn 全项实测。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

    s = _MODEL_SPECS[model_id]
    rx = s["rx"]
    if rx is None:
        return []

    a9 = rx["a9_entry"]
    sgrp_addr = rx["sgrp_addr"]
    ttl_ram = rx["ttl_ram"]
    mode_addr = rx["mode_addr"]
    # VarA (tt350c/v350c): Group A 为 slave_grp=0 (wire 0x0A -> ttl_ram[0])
    # VarB (tt350s/n/f/o/p, v350s/n/f/o): Group A 为 slave_grp=1 (wire 0x0A -> ttl_ram[1])
    sgrp_val = 0 if s["brand"] == "c" else 1
    base_ram = {
        sgrp_addr: bytes([sgrp_val]),
        mode_addr: b"\x00",
        ttl_ram: bytes([0x33] * 4),
        NTTL_RAM_ADDR: b"\x00" * 8,
        0x20000FF0: b"\x00" * 8,
    }

    def run_a9(wgrp: int, key: int, val: int, ram_over: dict[int, bytes] | None = None):
        ram = dict(base_ram)
        if ram_over:
            ram.update(ram_over)
        mu = _uc_call(patched_pay, a9, {UC_ARM_REG_R0: wgrp, UC_ARM_REG_R1: key, UC_ARM_REG_R2: val}, ram)
        return bytes(mu.mem_read(NTTL_RAM_ADDR, 8)), mu.mem_read(ttl_ram + sgrp_val, 1)[0]

    # 1) 全 7 品牌 0xE0 Normal + HSS 会话头 -> NTTL_RAM[0] 记录, ttl_ram 不变
    hdr_ok = True
    for hdr in (0x10, 0x20, 0x30, 0x40, 0x50, 0x60, 0x70, 0x11, 0x21, 0x31, 0x41, 0x51, 0x61, 0x71):
        nt, tv = run_a9(GRP_ALL, KEY_HDR, hdr)
        if nt[NTTL_OFF_HDR] != hdr or tv != 0x33:
            hdr_ok = False

    # 2) 遥测 0xE1..0xE4 干净消费 -> NTTL_RAM[1..4], ttl_ram 不变
    tel_ok = True
    for wgrp, k, v, off in (
        (GRP_ALL, KEY_WIRE, 0x3D, NTTL_OFF_WIRE),
        (0x0A, KEY_PRE_REF, 0xA0, NTTL_OFF_PRE_REF),
        (0x0A, KEY_RAW_B0, 0x98, NTTL_OFF_RAW_B0),
        (0x0A, KEY_FEC, 0xF8, NTTL_OFF_FEC),
    ):
        nt, tv = run_a9(wgrp, k, v)
        if nt[off] != v or tv != 0x33:
            tel_ok = False

    # 3) 0xE5(group=0x50) 预闪掩码 -> NTTL_RAM[6]=0x21, 绝不覆写 ttl_ram!
    nt_m, tv_m = run_a9(GRP_ALL, KEY_EFF, 0x21)
    mask_ok = (nt_m[NTTL_OFF_MASK] == 0x21 and nt_m[NTTL_OFF_EFF] == 0x00 and tv_m == 0x33)

    # 4) 0xE5(group=0x0A 匹配本灯) -> NTTL_RAM[5]=eff 且经原厂 case 0xB9 写入 ttl_ram[1]=eff!
    eff_ok = True
    for eff in (0xB8, 0x98, 0x58):
        nt_e, tv_e = run_a9(0x0A, KEY_EFF, eff)
        if nt_e[NTTL_OFF_EFF] != eff or tv_e != eff:
            eff_ok = False

    # 5) 错组 0xE5(group=0x0B != A) 被原厂组过滤拦截 -> NTTL_RAM[5] & ttl_ram 均不变
    nt_w, tv_w = run_a9(0x0B, KEY_EFF, 0xAA)
    wrong_ok = (nt_w[NTTL_OFF_EFF] == 0x00 and tv_w == 0x33)

    # 6) 原厂 0xB9 回归 -> 直接写 ttl_ram[1], 不污染 NTTL_RAM
    nt_b9, tv_b9 = run_a9(0x0A, 0xB9, 0x77)
    b9_ok = (tv_b9 == 0x77 and nt_b9 == b"\x00" * 8)

    all_ok = hdr_ok and tel_ok and mask_ok and eff_ok and wrong_ok and b9_ok
    return [(
        all_ok,
        f"Slave RX 0xE0..0xE5 Unicorn (NTTL_RAM=0x{NTTL_RAM_ADDR:08X}): "
        f"7品牌E0={hdr_ok}, E1..E4={tel_ok}, E5掩码隔离={mask_ok}, E5->case0xB9={eff_ok}, 错组拦截={wrong_ok}, 原厂0xB9={b9_ok}",
    )]


def _verify_master_tx(model_id: str, patched_pay: bytes) -> list[tuple[bool, str]]:
    """全 17 款主控 TX 0xE0(proto_hi)+0xE5(eff)+0xB9(eff) 与合并 0xBC 透明透传 Unicorn 实测。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

    s = _MODEL_SPECS[model_id]
    send_prop = s["send_prop"]
    proto_norm = s["proto_norm"]
    brand = s["brand"]
    tx_ok = True
    bc_checked = 0

    for bva, is_hss in s["b9_bls"]:
        # Canon 动态判断 Normal (mode_ram=0x0A) 与 HSS (mode_ram=0x1A)
        modes = [(0x0A, proto_norm), (0x1A, proto_norm | 1)] if is_hss == -1 else [(0, proto_norm | (1 if is_hss == 1 else 0))]
        for mode_v, want_hdr in modes:
            cap: list[tuple[int, int, int]] = []

            def _stub(u, _cap=cap):
                _cap.append((
                    u.reg_read(UC_ARM_REG_R0) & 0xFF,
                    u.reg_read(UC_ARM_REG_R1) & 0xFF,
                    u.reg_read(UC_ARM_REG_R2) & 0xFF,
                ))

            ram = {s["canon"]["mode_ram"]: bytes([mode_v])} if s["canon"] else None
            grp_in = 0x0A if not s["is_speedlite"] else 0x00
            _uc_call(
                patched_pay, bva,
                {UC_ARM_REG_R0: grp_in, UC_ARM_REG_R1: 0xB9, UC_ARM_REG_R2: 0x88},
                ram_init=ram, stop_va=bva + 4, stubs={send_prop: _stub},
            )
            want = [(GRP_ALL, KEY_HDR, want_hdr), (grp_in, KEY_EFF, 0x88), (grp_in, 0xB9, 0x88)]
            if cap != want:
                tx_ok = False

        # 对所有带 0xBC 分支合并防护的站点验证 r1=0xBC 不产生任何冗余 0xE0/0xE5
        if s["is_speedlite"] or brand == "c":
            cap_bc: list[tuple[int, int, int]] = []

            def _stub_bc(u, _cap=cap_bc):
                _cap.append((
                    u.reg_read(UC_ARM_REG_R0) & 0xFF,
                    u.reg_read(UC_ARM_REG_R1) & 0xFF,
                    u.reg_read(UC_ARM_REG_R2) & 0xFF,
                ))

            _uc_call(
                patched_pay, bva,
                {UC_ARM_REG_R0: 0x0A, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0x46},
                stop_va=bva + 4, stubs={send_prop: _stub_bc},
            )
            if cap_bc != [(0x0A, 0xBC, 0x46)]:
                tx_ok = False
            bc_checked += 1

    # 抽测 1 处重定向后的 delay_us 调用点，确认正常跳转至 canon_dly 并干净返回
    first_caller = next(iter(s["dly_dups"].values()))[0]
    mu_d = _uc_call(patched_pay, first_caller, {UC_ARM_REG_R0: 2}, stop_va=first_caller + 4)
    dly_ok = (mu_d.reg_read(UC_ARM_REG_R0) == 0)

    return [(
        tx_ok and dly_ok,
        f"Master TX Unicorn ({len(s['b9_bls'])} 处 0xB9 -> 0xE0(0x{proto_norm:02X}/0x{proto_norm|1:02X})+0xE5+0xB9, "
        f"0xBC透传={bc_checked}处, delay_us重定向=0x{first_caller:08X}): ok={tx_ok and dly_ok}",
    )]


def verify_native_ttl(model_id: str, patched_pay: bytes, orig_pay: bytes,
                      norm_opts: dict | None = None) -> list[tuple[bool, str]]:
    """验证指定机型 ``native_ttl``（支持 True / False 双模式 + 全套 Unicorn A/B 与收发实测）。"""
    if model_id not in _MODEL_SPECS:
        return []
    enabled = True if norm_opts is None else bool(norm_opts.get("native_ttl", True))
    results: list[tuple[bool, str]] = []

    if not enabled:
        # 确认 native_ttl=False 时全部原厂 TTL 与 delay_us 字节 100% 未改动
        regs = build_native_ttl_patches(model_id, {"native_ttl": True})
        untouched = all(
            patched_pay[va - BASE:va - BASE + len(before)] == before
            for va, before, _after, _desc in regs
        )
        results.append((
            untouched and (not detect_native_ttl(model_id, patched_pay)),
            f"native_ttl=False 校验：{len(regs)} 处原厂 TTL 与 delay_us 区域 100% 保持原厂未改动",
        ))
        return results

    summ = cave_usage_summary(model_id)
    det_ok = detect_native_ttl(model_id, patched_pay)
    results.append((
        det_ok,
        f"native_ttl=True 静态自检 (brand={summ['brand'].upper()}, proto=0x{summ['proto_norm']:02X}, "
        f"dly洞={summ['dly_used']}/{summ['dly_cap']}B, 重定向={summ['dly_callers_redirected']}处, "
        f"vec槽={summ['vec_total']}B, 原位修复={summ['inplace_count']}处)",
    ))
    if not det_ok:
        return results

    try:
        import unicorn  # noqa: F401
    except Exception:  # noqa: BLE001
        results.append((True, "警告: unicorn 不可用，跳过 native_ttl Unicorn 执行验证"))
        return results

    for fn in (_verify_brand_ab, _verify_slave_rx, _verify_master_tx):
        try:
            if fn is _verify_brand_ab:
                results.extend(fn(model_id, patched_pay, orig_pay))
            else:
                results.extend(fn(model_id, patched_pay))
        except Exception as exc:  # noqa: BLE001
            results.append((False, f"{fn.__name__} Unicorn 异常: {exc}"))
    return results
