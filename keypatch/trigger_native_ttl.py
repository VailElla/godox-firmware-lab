# -*- coding: utf-8 -*-
"""Godox 单 MCU 引闪器（X2T×10 + XProII×6）多品牌原版 TTL 协议升级引擎。

覆盖全部 16 款单 MCU 引闪器：
- XProII × 6（Cortex-M0，基址 0x08003000）：xpro2c / xpro2s / xpro2n / xpro2f / xpro2o / xpro2l
- X2T × 10（3×CM4 Z01 + 7×CM0 Z02/V1）：x2tc / x2ts / x2tc_z01 / x2tn_z01 / x2tc_v1 / x2tn / x2ts_v1 / x2tf / x2to / x2tp

核心能力（全 16 款实机反汇编核实 + Unicorn 机器码实证）：
1. 逐品牌根治原版 TTL 缺陷（零空桩）：
   - Canon  (Proto 0x10): 绕过 cam_id==9 (-0x0B) 与 cam_id==0x21/0x11 (-5) 机身偏置；Path 1/2/1B 改 32-bit 有符号饱和钳位，彻底防低能下溢爆闪与高能上溢黑片；
   - Sony   (Proto 0x20): 根治 Normal 助手 <=0x1E 负 FEC 下溢残留 +3 EV 爆闪 Bug（清零返回 0）；
   - Nikon  (Proto 0x30): 根治 ISO>0x60 强制归零/黑片 Bug（支持 Z6III/Z8/Z9 高感）与 HSS 8-bit 回绕/无符号移位 Bug，原位 32-bit 有符号重写；
   - Fuji   (Proto 0x40): 根治 Gen1 暗部 subs #0x10 vs #0x0c 造成的 +0.67/+0.8 EV 断层跳变，并消除 Gen0 高能 uxtb 回绕黑片；
   - OM     (Proto 0x50): 根治 P0 <=0x1E +3 EV 下溢爆闪，并根治 Normal (+0x16/+0x0F) 与 HSS (+0x16) 全部 uxtb 8-bit 上溢黑片 Bug；
   - Leica  (Proto 0x60): 根治全部 6 个 TTL 助手中的 4 处 <=0x1E +3 EV 下溢爆闪、2 处 0x6F-val 16-bit 下溢爆闪及 2 处 uxtb 回绕；
   - Pentax (Proto 0x60): 根治 (sync&0xF)!=0xA、mode==2 与 sync==8 静默丢弃组 FEC 缺陷。
2. 2.4G RF Native TTL v1 (0xE0..0xE5) 与原版Godox灯无缝双兼容：
   - 经各机型原生 send_prop 链路发射（天然继承私有 KEY 与 12B SPECK-64/128 抗重放）：
     * 组模式 (grp!=0x50): 依次发射 (0x50, 0xE0, proto_hi|is_hss) -> (grp, 0xB9, fixed_b9) -> (grp, 0xE5, eff_b0)；
       已改机灯具直吃统一 8 units/EV 的 0xE5（0xC0=1/1..0x70=1/1024..0x58=1/8192）并置 brand_ram=1；
       未改机原版灯具忽略 0xE0/0xE5，直吃修复去偏置后的 0xB9，一机双全且双端曝光 0.0 EV 对齐。
     * ALL 全组模式 (grp==0x50): 发射 (0x50, 0xE0, proto_hi|is_hss) -> (0x50, 0xC0, stock_brand) -> (0x50, 0xB9, fixed_b9)，
       确保不污染接收端 (0x50, 0xE5) 预闪掩码槽且双端曝光完全一致。
3. 零洞冲突与 100% 可逆：
   - XProII × 6：表驱动无损压缩 pack_fn+6..pack_end（保留 pack_fn+0..+6 同步字 hook 不动），释放 ~870..900 B 连续代码洞，
     与 AR / 1/8192 / 1.3/1 / 原生 5 槽预设零冲突；
   - X2T × 10：复位于 Cave 5 (unpack_fn) 尾部净空 NOP 洞（全选项开启仍余 596..692 B）；
   - 关闭 native_ttl=False 时 100% 回退原补丁行为，零字节差异。

注：本模块顶层仅依赖 Python 标准库与 ``native_ttl_rx``；``unicorn`` 仅在验证函数内延迟导入。
"""
from __future__ import annotations

from dataclasses import dataclass
import struct

import native_ttl_rx as _nttl_rx


# ---------------------------------------------------------------------------
# 通用 Thumb-1 (ARMv6-M) 轻量汇编器（100% 兼容 Cortex-M0 与 Cortex-M4）
# ---------------------------------------------------------------------------
def _u16(v: int) -> bytes:
    return struct.pack("<H", v & 0xFFFF)


def _bl(src: int, dst: int) -> bytes:
    return _nttl_rx.t16_bl(src, dst)


_COND_CODE = {
    "beq": 0x0, "bne": 0x1, "bcs": 0x2, "bhs": 0x2, "bcc": 0x3, "blo": 0x3,
    "bmi": 0x4, "bpl": 0x5, "bhi": 0x8, "bls": 0x9,
    "bge": 0xA, "blt": 0xB, "bgt": 0xC, "ble": 0xD,
}


class _T1Asm:
    """极简 ARMv6-M Thumb-1 汇编器（纯 16-bit Thumb-1 + 32-bit BL，CM0/CM4 通用）。"""

    def __init__(self, base: int) -> None:
        self.base = base
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self._fixups: list[tuple[str, int, str, int]] = []
        self._lits: list[tuple[int, int, int]] = []
        self._datas: list[tuple[str, bytes]] = []

    def pc(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str) -> None:
        self.labels[name] = self.pc()

    def raw(self, b: bytes) -> None:
        self.buf += b

    def emit16(self, hw: int) -> None:
        self.buf += _u16(hw)

    def nop(self) -> None:
        self.emit16(0xBF00)

    def bx_lr(self) -> None:
        self.emit16(0x4770)

    def push(self, mask: int) -> None:
        lr = (mask >> 8) & 1
        self.emit16(0xB400 | (lr << 8) | (mask & 0xFF))

    def pop(self, mask: int) -> None:
        pc = (mask >> 8) & 1
        self.emit16(0xBC00 | (pc << 8) | (mask & 0xFF))

    def movs(self, rd: int, imm8: int) -> None:
        assert 0 <= rd <= 7 and 0 <= imm8 <= 0xFF
        self.emit16(0x2000 | (rd << 8) | imm8)

    def mov(self, rd: int, rm: int) -> None:
        d = (rd >> 3) & 1
        self.emit16(0x4600 | (d << 7) | ((rm & 0xF) << 3) | (rd & 7))

    def adds_imm3(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm3 <= 7
        self.emit16(0x1C00 | (imm3 << 6) | (rn << 3) | rd)

    def subs_imm3(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm3 <= 7
        self.emit16(0x1E00 | (imm3 << 6) | (rn << 3) | rd)

    def adds_imm8(self, rdn: int, imm8: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
        self.emit16(0x3000 | (rdn << 8) | imm8)

    def subs_imm8(self, rdn: int, imm8: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
        self.emit16(0x3800 | (rdn << 8) | imm8)

    def adds_reg(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit16(0x1800 | (rm << 6) | (rn << 3) | rd)

    def subs_reg(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit16(0x1A00 | (rm << 6) | (rn << 3) | rd)

    def muls(self, rdm: int, rn: int) -> None:
        assert 0 <= rdm <= 7 and 0 <= rn <= 7
        self.emit16(0x4340 | (rn << 3) | rdm)

    def ands(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit16(0x4000 | (rm << 3) | rdn)

    def orrs(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit16(0x4300 | (rm << 3) | rdn)

    def lsls(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 0 <= imm5 <= 31
        self.emit16(0x0000 | (imm5 << 6) | (rm << 3) | rd)

    def lsrs(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 1 <= imm5 <= 32
        self.emit16(0x0800 | ((imm5 & 0x1F) << 6) | (rm << 3) | rd)

    def uxtb(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit16(0xB2C0 | (rm << 3) | rd)

    def uxth(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit16(0xB280 | (rm << 3) | rd)

    def sxtb(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit16(0xB240 | (rm << 3) | rd)

    def cmp_imm(self, rn: int, imm8: int) -> None:
        assert 0 <= rn <= 7 and 0 <= imm8 <= 0xFF
        self.emit16(0x2800 | (rn << 8) | imm8)

    def cmp_reg(self, rn: int, rm: int) -> None:
        assert 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit16(0x4280 | (rm << 3) | rn)

    def ldrb_imm(self, rt: int, rn: int, imm5: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
        self.emit16(0x7800 | (imm5 << 6) | (rn << 3) | rt)

    def strb_imm(self, rt: int, rn: int, imm5: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
        self.emit16(0x7000 | (imm5 << 6) | (rn << 3) | rt)

    def ldrb_reg(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit16(0x5C00 | (rm << 6) | (rn << 3) | rt)

    def ldr_imm(self, rt: int, rn: int, imm5_div4: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5_div4 <= 31
        self.emit16(0x6800 | (imm5_div4 << 6) | (rn << 3) | rt)

    def str_imm(self, rt: int, rn: int, imm5_div4: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5_div4 <= 31
        self.emit16(0x6000 | (imm5_div4 << 6) | (rn << 3) | rt)

    def bl(self, target: int | str) -> None:
        if isinstance(target, int):
            self.buf += _bl(self.pc(), target)
        else:
            self._fixups.append(("bl", len(self.buf), target, 0))
            self.buf += b"\x00\x00\x00\x00"

    def b(self, target: str) -> None:
        self._fixups.append(("b", len(self.buf), target, 0))
        self.buf += b"\x00\x00"

    def bcc(self, name: str, target: str) -> None:
        self._fixups.append(("bcc", len(self.buf), target, _COND_CODE[name]))
        self.buf += b"\x00\x00"

    def adr(self, rd: int, target: str) -> None:
        assert 0 <= rd <= 7
        self._fixups.append(("adr", len(self.buf), target, rd))
        self.buf += b"\x00\x00"

    def ldr_lit(self, rt: int, val: int) -> None:
        assert 0 <= rt <= 7
        self._lits.append((len(self.buf), rt, val & 0xFFFFFFFF))
        self.buf += b"\x00\x00"

    def data_bytes(self, name: str, raw: bytes) -> None:
        self._datas.append((name, raw))

    def finish(self) -> tuple[bytes, dict[str, int]]:
        # 4B 对齐后依次放置字面量池与只读数据块
        if (self.pc() & 3) != 0:
            self.nop()
        lit_map: dict[int, int] = {}
        for pos, rt, val in self._lits:
            if val not in lit_map:
                lit_map[val] = self.pc()
                self.buf += struct.pack("<I", val)
            instr_va = self.base + pos
            self.buf[pos:pos + 2] = _nttl_rx.t16_ldr_pc(rt, instr_va, lit_map[val])
        for name, raw in self._datas:
            while (self.pc() & 3) != 0:
                self.buf += b"\x00"
            self.labels[name] = self.pc()
            self.buf += raw
        if len(self.buf) & 1:
            self.buf += b"\x00"
        for kind, pos, target, extra in self._fixups:
            instr_va = self.base + pos
            dst = self.labels[target]
            if kind == "b":
                self.buf[pos:pos + 2] = _nttl_rx.t16_b(instr_va, dst)
            elif kind == "bcc":
                self.buf[pos:pos + 2] = _nttl_rx.t16_bcond(instr_va, dst, extra)
            elif kind == "bl":
                self.buf[pos:pos + 4] = _bl(instr_va, dst)
            elif kind == "adr":
                pc = (instr_va + 4) & ~3
                delta = dst - pc
                assert delta >= 0 and delta % 4 == 0 and delta // 4 <= 0xFF, (
                    target, hex(instr_va), hex(dst), delta
                )
                self.buf[pos:pos + 2] = _u16(0xA000 | (extra << 8) | (delta // 4))
            else:
                raise ValueError(kind)
        return bytes(self.buf), dict(self.labels)


# ---------------------------------------------------------------------------
# 全 16 款单 MCU 引闪器实机验证规格表（全部经 Capstone 反汇编 + 字节实测确认）
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class XPro2PackSpec:
    """XProII pack_fn+6..pack_end 无损压缩规格。"""
    pack_end: int
    tail_prefix_hex: str          # pack_fn+6 原始前 8 字节签名
    push_r4_in_prologue: bool     # xpro2c/s/n/f/o=True (push {r4,lr}), xpro2l=False (push {lr})
    b2_addr: int                  # out[2] 源 RAM 地址
    b2_mask: int                  # out[2] 掩码（xpro2n/xpro2l=0xF7，其余 0xFF）
    # out[4..183] 连续拷贝段：(ram_off_from_20000000_or_0_for_const0, length)
    runs: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class TriggerNativeTTLSpec:
    device_id: str
    brand: str                    # canon | sony | nikon | fuji | om | leica | pentax
    brand_cn: str                 # 品牌协议中文名（用于选项文案，0 Emoji）
    proto_hi: int                 # 0xE0 高 4 位：0x10..0x60
    stock_brand: int              # 原版 0xC0 品牌值（1=Canon,2=Nikon,3=Sony,4=OM,5=Fuji,6=Pentax,7=Leica）
    send_prop: int                # void send_prop(u8 grp, u8 key, u8 val) 地址
    # 0xB9 发射挂钩点：((bl_va, mode), ...) mode in ("norm", "hss", "dyn")
    b9_hooks: tuple[tuple[int, str], ...]
    # 10 u/EV 品牌偏移（Sony/Fuji/OM/Leica/Pentax 使用）
    norm_off: int = 0
    hss_off: int = 0
    # 动态 HSS 判定（Canon/X2T-N 使用）：*(u8*)hss_ram == hss_val -> is_hss=1
    hss_ram: int = 0
    hss_val: int = 0
    # 简单原位补丁：((addr, orig_hex, new_hex, desc), ...)
    inline_patches: tuple[tuple[int, str, str, str], ...] = ()
    # Canon 专用饱和助手挂钩参数
    canon_p1_hook: tuple[int, str, int] | None = None          # (addr, orig_hex, fec_reg)
    canon_p2_hook: tuple[int, str, str, int, int] | None = None  # (addr, orig_hex, mode, fec_arr, flag_addr)
    canon_p1b_hook: tuple[int, str] | None = None              # xpro2c (0x080124D6, "c01ac2b2")
    # Nikon 专用原位重写参数：(norm_start, norm_end, norm_pfx, hss_start, hss_end, hss_pfx, cam_fec_ram, iso_ram)
    nikon_funcs: tuple[int, int, str, int, int, str, int, int] | None = None
    # Leica 专用 6 处下溢/爆闪挂钩：((addr, orig_hex, stub_name, desc), ...)
    leica_hooks: tuple[tuple[int, str, str, str], ...] = ()
    # XProII 专用 pack_fn 压缩规格（X2T 为 None，使用 Cave 5 尾部净空）
    xpro2_pack: XPro2PackSpec | None = None
    # 验证/探测用首条稳定特征位（保证 native_ttl=True 必改、False 必为原版字节）
    detect_addr: int = 0
    detect_orig_hex: str = ""
    # Unicorn 验证用原版 TTL 计算助手入口及关联 RAM 地址
    verify_meta: tuple = ()


_XPRO2_PACK_SPECS: dict[str, XPro2PackSpec] = {
    "xpro2c": XPro2PackSpec(
        pack_end=0x08005F20,
        tail_prefix_hex="ed495a7009789970",
        push_r4_in_prologue=True,
        b2_addr=0x2000017E,
        b2_mask=0xFF,
        runs=(
            (0x14E4, 16), (0x01D4, 16), (0x14F4, 48), (0x14B4, 48),
            (0x0114, 1), (0x017F, 1), (0x015E, 2), (0x0000, 1),
            (0x0163, 1), (0x0000, 2), (0x1524, 20), (0x01BB, 2),
            (0x01BE, 2), (0x0198, 1), (0x0F3D, 3), (0x15B8, 16),
        ),
    ),
    "xpro2s": XPro2PackSpec(
        pack_end=0x08006050,
        tail_prefix_hex="ed495a7009789970",
        push_r4_in_prologue=True,
        b2_addr=0x2000017D,
        b2_mask=0xFF,
        runs=(
            (0x14DC, 16), (0x01D4, 16), (0x14EC, 48), (0x14AC, 48),
            (0x0114, 1), (0x017E, 1), (0x015E, 2), (0x0000, 1),
            (0x0163, 1), (0x0000, 2), (0x151C, 20), (0x01BB, 2),
            (0x01BE, 2), (0x019A, 1), (0x0F45, 3), (0x15B0, 16),
        ),
    ),
    "xpro2n": XPro2PackSpec(
        pack_end=0x08005CC4,
        tail_prefix_hex="ee495a700978f722",
        push_r4_in_prologue=True,
        b2_addr=0x2000017E,
        b2_mask=0xF7,
        runs=(
            (0x1620, 16), (0x01D4, 16), (0x1630, 48), (0x15F0, 48),
            (0x0114, 1), (0x017F, 1), (0x015E, 2), (0x0000, 1),
            (0x0163, 1), (0x0000, 2), (0x1660, 20), (0x01BB, 2),
            (0x01BE, 2), (0x0198, 1), (0x1089, 3), (0x16F4, 16),
        ),
    ),
    "xpro2f": XPro2PackSpec(
        pack_end=0x08005C5C,
        tail_prefix_hex="ed495a7009789970",
        push_r4_in_prologue=True,
        b2_addr=0x2000017D,
        b2_mask=0xFF,
        runs=(
            (0x15EC, 16), (0x01D4, 16), (0x15FC, 48), (0x15BC, 48),
            (0x0114, 1), (0x017E, 1), (0x015E, 2), (0x0000, 1),
            (0x0163, 1), (0x0000, 2), (0x162C, 20), (0x01BB, 2),
            (0x01BE, 2), (0x0198, 1), (0x1055, 3), (0x16C0, 16),
        ),
    ),
    "xpro2o": XPro2PackSpec(
        pack_end=0x08005BE8,
        tail_prefix_hex="ed495a7009789970",
        push_r4_in_prologue=True,
        b2_addr=0x2000017D,
        b2_mask=0xFF,
        runs=(
            (0x150C, 16), (0x01D4, 16), (0x151C, 48), (0x14DC, 48),
            (0x0114, 1), (0x017E, 1), (0x015E, 2), (0x0000, 1),
            (0x0163, 1), (0x0000, 2), (0x154C, 20), (0x01BB, 2),
            (0x01BE, 2), (0x0198, 1), (0x0F75, 3), (0x15E0, 16),
        ),
    ),
    "xpro2l": XPro2PackSpec(
        pack_end=0x08005D3C,
        tail_prefix_hex="e9495a700978f722",
        push_r4_in_prologue=False,
        b2_addr=0x20000187,
        b2_mask=0xF7,
        runs=(
            (0x14F4, 16), (0x01DC, 16), (0x1504, 48), (0x14C4, 48),
            (0x0114, 1), (0x0188, 1), (0x0166, 2), (0x016B, 1),
            (0x0188, 1), (0x0166, 2), (0x1534, 20), (0x01C3, 2),
            (0x01C6, 2), (0x01A2, 1), (0x01C4, 1), (0x01C6, 2),
            (0x15C8, 16),
        ),
    ),
}

TRIGGER_NATIVE_TTL_SPECS: dict[str, TriggerNativeTTLSpec] = {
    # ===================== Canon (Proto 0x10, 4 款) =====================
    "xpro2c": TriggerNativeTTLSpec(
        device_id="xpro2c", brand="canon", brand_cn="Canon E-TTL II",
        proto_hi=0x10, stock_brand=1, send_prop=0x0800FC2C,
        b9_hooks=((0x0801117E, "dyn"), (0x0801124A, "dyn"), (0x08012510, "dyn")),
        hss_ram=0x20000230, hss_val=0x1A,
        inline_patches=(
            (0x080111BC, "285d401f2855", "00bf00bf00bf",
             "Canon Path2: 绕过 cam_id==0x21/0x11 硬编码 -5 偏置与原地篡改"),
            (0x0801250A, "0bd0", "00bf",
             "Canon Path1B: 绕过 cam_id==9 硬编码 -0x0B 偏置分支"),
        ),
        canon_p1_hook=(0x08011150, "c01a0b38c2b2", 3),
        canon_p2_hook=(0x080111CC, "a02802d9101aa03004e0a02803d2a023181a8018c2b2102903d23c48005d101ac2b2",
                       "xpro2c", 0x20001504, 0),
        canon_p1b_hook=(0x080124D6, "c01ac2b2"),
        xpro2_pack=_XPRO2_PACK_SPECS["xpro2c"],
        detect_addr=0x080111BC, detect_orig_hex="285d401f2855",
        verify_meta=(0x20001504, 0x2000023E, 0x08011150, 0x080111CC, 0x080124D6),
    ),
    "x2tc": TriggerNativeTTLSpec(
        device_id="x2tc", brand="canon", brand_cn="Canon E-TTL II",
        proto_hi=0x10, stock_brand=1, send_prop=0x0800F7E0,
        b9_hooks=((0x08011132, "dyn"), (0x080111F6, "dyn")),
        hss_ram=0x2000010F, hss_val=0x1A,
        inline_patches=(
            (0x08011194, "03d1", "03e0",
             "Canon Path2: 绕过 cam_id==0x21 硬编码 -5 偏置"),
        ),
        canon_p1_hook=(0x08011106, "401a0b38c2b2", 1),
        canon_p2_hook=(0x080111AA, "a02802d9101aa03004e0a02803d2a021081a8018c2b235480078002803d12e48005d101ac2b2",
                       "x2tc", 0x20000998, 0x200000F7),
        detect_addr=0x08011194, detect_orig_hex="03d1",
        verify_meta=(0x20000998, 0x200000F7, 0x08011106, 0x080111AA),
    ),
    "x2tc_z01": TriggerNativeTTLSpec(
        device_id="x2tc_z01", brand="canon", brand_cn="Canon E-TTL II",
        proto_hi=0x10, stock_brand=1, send_prop=0x0800B41C,
        b9_hooks=((0x0800CC20, "dyn"), (0x0800CCE8, "dyn")),
        hss_ram=0x200200F1, hss_val=0x1A,
        inline_patches=(
            (0x0800CC84, "03d1", "03e0",
             "Canon Path2: 绕过 cam_id==0x21 硬编码 -5 偏置"),
        ),
        canon_p1_hook=(0x0800CBF4, "401a0b38c2b2", 1),
        canon_p2_hook=(0x0800CC9A, "a02904d9a0eb010000f1a00003e003d2c1f1a0010844c0b23549095da0eb0100c2b2",
                       "x2tc_r0r1", 0x200203BC, 0),
        detect_addr=0x0800CC84, detect_orig_hex="03d1",
        verify_meta=(0x200203BC, 0, 0x0800CBF4, 0x0800CC9A),
    ),
    "x2tc_v1": TriggerNativeTTLSpec(
        device_id="x2tc_v1", brand="canon", brand_cn="Canon E-TTL II",
        proto_hi=0x10, stock_brand=1, send_prop=0x0800C850,
        b9_hooks=((0x0800DF72, "dyn"), (0x0800E02E, "dyn")),
        hss_ram=0x2000020F, hss_val=0x1A,
        inline_patches=(
            (0x0800DFD4, "03d1", "03e0",
             "Canon Path2: 绕过 cam_id==0x21 硬编码 -5 偏置"),
        ),
        canon_p1_hook=(0x0800DF46, "401a0b38c2b2", 1),
        canon_p2_hook=(0x0800DFEA, "a02902d9401aa03004e0a02903d2a022511a0818c0b22e49095d401ac2b2",
                       "x2tc_r0r1", 0x20000BA8, 0),
        detect_addr=0x0800DFD4, detect_orig_hex="03d1",
        verify_meta=(0x20000BA8, 0, 0x0800DF46, 0x0800DFEA),
    ),

    # ===================== Sony (Proto 0x20, 3 款) =====================
    "xpro2s": TriggerNativeTTLSpec(
        device_id="xpro2s", brand="sony", brand_cn="Sony ADI/P-TTL",
        proto_hi=0x20, stock_brand=3, send_prop=0x0800F8D0,
        b9_hooks=((0x08010E7A, "norm"), (0x08010EE4, "norm"), (0x08010F96, "hss")),
        norm_off=0x17, hss_off=5,
        inline_patches=(
            (0x08003696, "c1d9", "c5d9",
             "Sony P0 修复: <=0x1E 负 FEC 下溢跳转清零 (0x08003624 movs r0,#0)，根治 +3 EV 爆闪"),
        ),
        xpro2_pack=_XPRO2_PACK_SPECS["xpro2s"],
        detect_addr=0x08003696, detect_orig_hex="c1d9",
        verify_meta=(0x0800350C, 0x2000021E, 0x20000236),
    ),
    "x2ts": TriggerNativeTTLSpec(
        device_id="x2ts", brand="sony", brand_cn="Sony ADI/P-TTL",
        proto_hi=0x20, stock_brand=3, send_prop=0x0800AD1C,
        b9_hooks=((0x0800C2A2, "norm"), (0x0800C348, "norm"), (0x0800C3FA, "hss")),
        norm_off=0x17, hss_off=5,
        inline_patches=(
            (0x080036D2, "c1d9", "c5d9",
             "Sony P0 修复: <=0x1E 负 FEC 下溢跳转清零 (0x08003660 movs r0,#0)，根治 +3 EV 爆闪"),
        ),
        detect_addr=0x080036D2, detect_orig_hex="c1d9",
        verify_meta=(0x08003544, 0x200200E2, 0x200200FC),
    ),
    "x2ts_v1": TriggerNativeTTLSpec(
        device_id="x2ts_v1", brand="sony", brand_cn="Sony ADI/P-TTL",
        proto_hi=0x20, stock_brand=3, send_prop=0x0800C33C,
        b9_hooks=((0x0800D6AE, "norm"), (0x0800D6CA, "norm"), (0x0800D792, "hss")),
        norm_off=0x17, hss_off=5,
        inline_patches=(
            (0x08003676, "c1d9", "c5d9",
             "Sony P0 修复: <=0x1E 负 FEC 下溢跳转清零 (0x08003604 movs r0,#0)，根治 +3 EV 爆闪"),
        ),
        detect_addr=0x08003676, detect_orig_hex="c1d9",
        verify_meta=(0x080034EC, 0x200001EE, 0x2000020A),
    ),

    # ===================== Nikon (Proto 0x30, 3 款) =====================
    "xpro2n": TriggerNativeTTLSpec(
        device_id="xpro2n", brand="nikon", brand_cn="Nikon i-TTL",
        proto_hi=0x30, stock_brand=2, send_prop=0x0800F724,
        b9_hooks=((0x08010B56, "norm"), (0x08010B92, "hss"), (0x08010BF8, "norm"), (0x08010C34, "hss")),
        nikon_funcs=(0x08003578, 0x080035CC, "114a1e2312789a1a",
                     0x080035CC, 0x0800361C, "114a1e2312789a1a",
                     0x2000021F, 0x2000021E),
        xpro2_pack=_XPRO2_PACK_SPECS["xpro2n"],
        detect_addr=0x08003578, detect_orig_hex="114a1e23",
        verify_meta=(0x08003578, 0x080035CC, 0x2000021F, 0x2000021E),
    ),
    "x2tn": TriggerNativeTTLSpec(
        device_id="x2tn", brand="nikon", brand_cn="Nikon i-TTL",
        proto_hi=0x30, stock_brand=2, send_prop=0x0800C148,
        b9_hooks=((0x0800D2E6, "dyn"),),
        hss_ram=0x2000024E, hss_val=1,
        nikon_funcs=(0x08003560, 0x080035B4, "114a1e2312789a1a",
                     0x080035B4, 0x08003604, "114a1e2312789a1a",
                     0x20000225, 0x20000223),
        detect_addr=0x08003560, detect_orig_hex="114a1e23",
        verify_meta=(0x08003560, 0x080035B4, 0x20000225, 0x20000223),
    ),
    "x2tn_z01": TriggerNativeTTLSpec(
        device_id="x2tn_z01", brand="nikon", brand_cn="Nikon i-TTL",
        proto_hi=0x30, stock_brand=2, send_prop=0x0800ACB8,
        b9_hooks=((0x0800BFA2, "dyn"),),
        hss_ram=0x20020134, hss_val=1,
        nikon_funcs=(0x080035B4, 0x0800360C, "134a1278c2f11e02",
                     0x0800360C, 0x08003664, "134a1278c2f11e02",
                     0x2002010D, 0x2002010B),
        detect_addr=0x080035B4, detect_orig_hex="134a1278",
        verify_meta=(0x080035B4, 0x0800360C, 0x2002010D, 0x2002010B),
    ),

    # ===================== Fuji (Proto 0x40, 2 款) =====================
    "xpro2f": TriggerNativeTTLSpec(
        device_id="xpro2f", brand="fuji", brand_cn="Fujifilm TTL",
        proto_hi=0x40, stock_brand=5, send_prop=0x0800F63C,
        b9_hooks=((0x08011078, "norm"), (0x08011148, "hss")),
        norm_off=0x0A, hss_off=0,
        inline_patches=(
            (0x080034E8, "0c38", "1038",
             "Fuji Gen1 Normal 修复: subs r0,#0x0c -> #0x10，根治暗部 +0.67/+0.8 EV 阶跃跳变"),
            (0x0800353C, "c0b2", "00bf",
             "Fuji Gen0 Normal 修复: 去除 uxtb r0,r0 防止高能 8-bit 上溢黑片"),
            (0x0800364C, "c0b2", "00bf",
             "Fuji Gen0 HSS 修复: 去除 uxtb r0,r0 防止高能 8-bit 上溢黑片"),
        ),
        xpro2_pack=_XPRO2_PACK_SPECS["xpro2f"],
        detect_addr=0x080034E8, detect_orig_hex="0c38",
        verify_meta=(0x080034C8, 0x080035E8, 0x200002A4, 0x20000228, 0x20000240, 0x08016B9A),
    ),
    "x2tf": TriggerNativeTTLSpec(
        device_id="x2tf", brand="fuji", brand_cn="Fujifilm TTL",
        proto_hi=0x40, stock_brand=5, send_prop=0x0800C26C,
        b9_hooks=((0x0800DA46, "norm"), (0x0800DACA, "hss")),
        norm_off=0x0A, hss_off=0,
        inline_patches=(
            (0x080034D8, "0c38", "1038",
             "Fuji Gen1 Normal 修复: subs r0,#0x0c -> #0x10，根治暗部 +0.67/+0.8 EV 阶跃跳变"),
            (0x0800352C, "c0b2", "00bf",
             "Fuji Gen0 Normal 修复: 去除 uxtb r0,r0 防止高能 8-bit 上溢黑片"),
            (0x0800363C, "c0b2", "00bf",
             "Fuji Gen0 HSS 修复: 去除 uxtb r0,r0 防止高能 8-bit 上溢黑片"),
        ),
        detect_addr=0x080034D8, detect_orig_hex="0c38",
        verify_meta=(0x080034B8, 0x080035D8, 0x20000272, 0x20000201, 0x20000218, 0x08012D6D),
    ),

    # ===================== OM / Olympus (Proto 0x50, 2 款) =====================
    "xpro2o": TriggerNativeTTLSpec(
        device_id="xpro2o", brand="om", brand_cn="OM / Panasonic TTL",
        proto_hi=0x50, stock_brand=4, send_prop=0x0800F184,
        b9_hooks=((0x0800FFE4, "norm"), (0x080100A8, "hss")),
        norm_off=0x0A, hss_off=3,
        inline_patches=(
            (0x08003692, "c2d9", "c5d9",
             "OM P0 修复: <=0x1E 负 FEC 下溢跳转清零 (0x08003620 movs r0,#0)，根治 +3 EV 爆闪"),
            (0x08003502, "d2b2", "00bf", "OM Normal(0x1A) 修复: 消除 +0x16 后 uxtb 8-bit 上溢黑片"),
            (0x08003512, "c2b2", "0246", "OM Normal(0x1A) 修复: 消除 ISO 叠加后 uxtb 8-bit 上溢黑片"),
            (0x08003522, "c0b2", "00bf", "OM Normal(0x1A) 修复: 消除差值后 uxtb 8-bit 回绕"),
            (0x08003554, "d0b2", "1046", "OM Normal(0x0A) 修复: 消除 +0x0F 后 uxtb 8-bit 上溢黑片"),
            (0x08003564, "c0b2", "00bf", "OM Normal(0x0A) 修复: 消除差值后 uxtb 8-bit 回绕"),
            (0x080036AA, "c2b2", "0246", "OM HSS 修复: 消除 +0x16 后 uxtb 8-bit 上溢黑片"),
            (0x080036C0, "c2b2", "0246", "OM HSS 修复: 消除 ISO 叠加后 uxtb 8-bit 上溢黑片"),
            (0x080036D2, "c0b2", "00bf", "OM HSS 修复: 消除差值后 uxtb 8-bit 回绕"),
        ),
        xpro2_pack=_XPRO2_PACK_SPECS["xpro2o"],
        detect_addr=0x08003692, detect_orig_hex="c2d9",
        verify_meta=(0x080034E0, 0x080036A8, 0x2000021A, 0x2000021C, 0x0801535E),
    ),
    "x2to": TriggerNativeTTLSpec(
        device_id="x2to", brand="om", brand_cn="OM / Panasonic TTL",
        proto_hi=0x50, stock_brand=4, send_prop=0x0800BC04,
        b9_hooks=((0x0800C7FC, "norm"), (0x0800C888, "hss")),
        norm_off=0x0A, hss_off=3,
        inline_patches=(
            (0x0800365A, "c2d9", "c5d9",
             "OM P0 修复: <=0x1E 负 FEC 下溢跳转清零 (0x080035E8 movs r0,#0)，根治 +3 EV 爆闪"),
            (0x080034CA, "d2b2", "00bf", "OM Normal(0x1A) 修复: 消除 +0x16 后 uxtb 8-bit 上溢黑片"),
            (0x080034DA, "c2b2", "0246", "OM Normal(0x1A) 修复: 消除 ISO 叠加后 uxtb 8-bit 上溢黑片"),
            (0x080034EA, "c0b2", "00bf", "OM Normal(0x1A) 修复: 消除差值后 uxtb 8-bit 回绕"),
            (0x0800351C, "d0b2", "1046", "OM Normal(0x0A) 修复: 消除 +0x0F 后 uxtb 8-bit 上溢黑片"),
            (0x0800352C, "c0b2", "00bf", "OM Normal(0x0A) 修复: 消除差值后 uxtb 8-bit 回绕"),
            (0x08003672, "c2b2", "0246", "OM HSS 修复: 消除 +0x16 后 uxtb 8-bit 上溢黑片"),
            (0x08003688, "c2b2", "0246", "OM HSS 修复: 消除 ISO 叠加后 uxtb 8-bit 上溢黑片"),
            (0x0800369A, "c0b2", "00bf", "OM HSS 修复: 消除差值后 uxtb 8-bit 回绕"),
        ),
        detect_addr=0x0800365A, detect_orig_hex="c2d9",
        verify_meta=(0x080034A8, 0x08003670, 0x200001EE, 0x200001F0, 0x0801113F),
    ),

    # ===================== Leica (Proto 0x60, 1 款) =====================
    "xpro2l": TriggerNativeTTLSpec(
        device_id="xpro2l", brand="leica", brand_cn="Leica TTL",
        proto_hi=0x60, stock_brand=7, send_prop=0x0800F570,
        b9_hooks=((0x08010B7A, "norm"), (0x08010C0E, "norm"), (0x08010CA0, "hss")),
        norm_off=0x0A, hss_off=3,
        inline_patches=(
            (0x08003552, "c1b2", "0146", "Leica Mode5 Normal 修复: 消除 r0+r1 uxtb 8-bit 回绕"),
            (0x08003666, "c0b2", "00bf", "Leica Default HSS 修复: 消除 r0+[0x20000225] uxtb 8-bit 回绕"),
        ),
        leica_hooks=(
            (0x0800352A, "1e2801d91e3882b2", "leica_sub1e_r2",
             "Leica Mode0 Normal P0 修复: <=0x1E 清零 r2 防 +3 EV 爆闪"),
            (0x08003574, "6f22101a401a81b2", "leica_6f_sub_r0r1",
             "Leica Mode5 Normal 修复: 0x6F-r0-r1 饱和防 16-bit 下溢爆闪"),
            (0x080035C2, "6f21081a82b2", "leica_6f_sub_r0_r2",
             "Leica Default Normal 修复: 0x6F-r0 饱和防 16-bit 下溢爆闪"),
            (0x080035D0, "1e2801d91e3882b2", "leica_sub1e_r2",
             "Leica Default Normal P0 修复: <=0x1E 清零 r2 防 +3 EV 爆闪"),
            (0x08003612, "1e2801d91e3882b2", "leica_sub1e_r2",
             "Leica Mode0 HSS P0 修复: <=0x1E 清零 r2 防 +3 EV 爆闪"),
            (0x0800364E, "1e2801d91e3881b2", "leica_sub1e_r1",
             "Leica Mode5 HSS P0 修复: <=0x1E 清零 r1 防 +3 EV 爆闪"),
            (0x08003690, "1e2801d91e3882b2", "leica_sub1e_r2",
             "Leica Default HSS P0 修复: <=0x1E 清零 r2 防 +3 EV 爆闪"),
        ),
        xpro2_pack=_XPRO2_PACK_SPECS["xpro2l"],
        detect_addr=0x08003552, detect_orig_hex="c1b2",
        verify_meta=(0x080034F8, 0x08003544, 0x080035A0, 0x080035E0, 0x0800361E, 0x0800365C, 0x20000225),
    ),

    # ===================== Pentax (Proto 0x60, 1 款) =====================
    "x2tp": TriggerNativeTTLSpec(
        device_id="x2tp", brand="pentax", brand_cn="Pentax P-TTL",
        proto_hi=0x60, stock_brand=6, send_prop=0x0800BE90,
        b9_hooks=((0x0800CF82, "norm"), (0x0800D022, "hss")),
        norm_off=0x11, hss_off=6,
        inline_patches=(
            (0x080034AC, "0021", "00bf",
             "Pentax P-TTL 修复: (sync&0xF)!=0xA 不再静默清零组 FEC"),
            (0x0800353A, "06d0", "00bf",
             "Pentax P-TTL 修复: mode==2 不再跳过组 FEC 叠加"),
            (0x0800353E, "04d0", "00bf",
             "Pentax P-TTL 修复: sync_lo==8 不再跳过组 FEC 叠加"),
        ),
        detect_addr=0x080034AC, detect_orig_hex="0021",
        verify_meta=(0x08003498, 0x200001EF, 0x20000206),
    ),
}

SUPPORTED_DEVICE_IDS: frozenset[str] = frozenset(TRIGGER_NATIVE_TTL_SPECS.keys())


# ---------------------------------------------------------------------------
# 选项元数据与解析（符合 keypatch/INTERFACE.md，严格 0 Emoji）
# ---------------------------------------------------------------------------
def make_native_ttl_option(device_id: str) -> dict:
    """生成单 MCU 引闪器 native_ttl 布尔选项字典（默认开启，0 Emoji）。"""
    sp = TRIGGER_NATIVE_TTL_SPECS.get(device_id)
    bcn = sp.brand_cn if sp is not None else "Direct EV TTL"
    return {
        "id": "native_ttl",
        "type": "bool",
        "default": True,
        "label": "精准线性 TTL 协议升级（Direct EV TTL · 0xE0..0xE5，适配 %s）" % bcn,
        "description": (
            "开启（默认）：修复该卡口（%s）原版固件全部 TTL 测光缺陷（去机身偏置、防负 FEC +3 EV 下溢爆闪、"
            "防 8-bit/16-bit 上溢黑片、高 ISO 与 FEC 丢弃修复），并在 2.4G 射频链路同时发射"
            "精准线性 Direct EV TTL (0xE0/0xE5，统一 8 units/EV) 与修复后的原版 0xB9——"
            "已改机灯具直吃线性 0xE0..0xE5（支持至 1/8192），未改机灯具直吃修复版 0xB9，一机双全无感兼容；"
            "关闭：100%% 保持原版 TTL 逻辑与原有补丁行为" % bcn
        ),
        "filename_tag": {False: "nonttl"},
    }


def parse_native_ttl_option(device_id: str, options: dict | None) -> bool:
    """解析 native_ttl 选项（受支持 16 机型默认 True，其余机型始终 False）。"""
    if device_id not in TRIGGER_NATIVE_TTL_SPECS:
        return False
    if not options or "native_ttl" not in options:
        return True
    v = options["native_ttl"]
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() not in ("0", "false", "no", "off", "")
    return bool(v)


def detect_native_ttl(device_id: str, base: int, payload: bytes) -> bool:
    """从已打补丁镜像自动探测 native_ttl 开关状态。"""
    sp = TRIGGER_NATIVE_TTL_SPECS.get(device_id)
    if sp is None:
        return False
    orig = bytes.fromhex(sp.detect_orig_hex)
    off = sp.detect_addr - base
    if off < 0 or off + len(orig) > len(payload):
        return False
    return payload[off:off + len(orig)] != orig


# ---------------------------------------------------------------------------
# 汇编生成器：Nikon 原位重写 / XProII pack_fn 压缩 / 公共洞 Native TTL 引擎
# ---------------------------------------------------------------------------
def _build_nikon_helper(
    start_va: int,
    end_va: int,
    cam_fec_ram: int,
    iso_ram: int,
    *,
    is_hss: bool,
) -> bytes:
    """原位 32-bit 有符号重写 Nikon Normal / HSS TTL 助手（彻底修复 ISO>0x60 归零与 HSS 回绕）。

    输入：r0 = raw (u8), r1 = grp_fec (i8)
    输出：r0 = Normal clamp(E12 - 0xC8, 0, 0xFF) / HSS uxtb(clamp(E12 - 0x38, 0xA0, 0x17F))
    其中 E12 = raw + 2 * (0x90 - sx8(cam_fec) - sx8(grp_fec) - u8(iso))。
    """
    cap = end_va - start_va
    a = _T1Asm(start_va)
    a.ldr_lit(2, cam_fec_ram)
    a.ldrb_imm(2, 2, 0)
    a.sxtb(2, 2)                      # r2 = sx8(cam_fec)
    a.sxtb(1, 1)                      # r1 = sx8(grp_fec)
    a.ldr_lit(3, iso_ram)
    a.ldrb_imm(3, 3, 0)               # r3 = u8(iso) — 不再限制 <= 0x60！
    a.adds_reg(2, 2, 1)               # cam_fec + grp_fec
    a.adds_reg(2, 2, 3)               # cam_fec + grp_fec + iso
    a.movs(3, 0x90)                   # 0x1E + 0x12 + 0x60 = 0x90
    a.subs_reg(3, 3, 2)               # 0x90 - (cam_fec + grp_fec + iso)
    a.lsls(3, 3, 1)                   # * 2 (signed 32-bit)
    a.adds_reg(0, 0, 3)               # r0 = E12
    if not is_hss:
        a.subs_imm8(0, 0xC8)
        a.cmp_imm(0, 0)
        a.bcc("bge", "lo_ok")
        a.movs(0, 0)
        a.label("lo_ok")
        a.cmp_imm(0, 0xFF)
        a.bcc("ble", "hi_ok")
        a.movs(0, 0xFF)
        a.label("hi_ok")
        a.bx_lr()
    else:
        a.subs_imm8(0, 0x38)
        a.cmp_imm(0, 0xA0)
        a.bcc("bge", "lo_ok")
        a.movs(0, 0xA0)               # 下限 0xA0：原版 V1-C 安全钳位至 1/1024，改机 0xE5 可达 1/8192(0x58)
        a.label("lo_ok")
        a.movs(1, 0xFF)
        a.adds_imm8(1, 0x80)          # r1 = 0x17F（绝不越过 0x180 回绕至黑片！）
        a.cmp_reg(0, 1)
        a.bcc("ble", "hi_ok")
        a.mov(0, 1)
        a.label("hi_ok")
        a.uxtb(0, 0)
        a.bx_lr()
    blob, _ = a.finish()
    assert len(blob) <= cap, f"Nikon helper overflow @0x{start_va:08X}: {len(blob)} > {cap}"
    out = bytearray(blob)
    while len(out) < cap:
        out += b"\x00\xbf"
    return bytes(out)


def _emit_xpro2_pack_tail(a: _T1Asm, pk: XPro2PackSpec) -> None:
    """在 pack_fn+6 发射表驱动无损压缩版 pack_fn 主体（100% 比特等价于原版 184B 输出 + 4B scratch）。

    入口寄存器状态（已由 pack_fn+0..+6 的 push + BL spec.hook_addr 建立）：
    - r0 = out_buf (4B 对齐)
    - r1 = arg1（已写入 [r3+0]）
    - r2 = arg2
    - r3 = 0x20000144 (scratch4)
    - 栈顶：xpro2c/s/n/f/o 已压 {r4, lr}；xpro2l 已压 {lr}。
    """
    if pk.push_r4_in_prologue:
        a.push(0x60)                  # push {r5, r6}
    else:
        a.push(0x70)                  # push {r4, r5, r6}
    # 1) out[0..3]：保留 scratch[0]=r1, scratch[3]=[0x20000147]
    a.strb_imm(2, 3, 1)               # scratch[1] = arg2
    a.ldr_lit(1, pk.b2_addr)
    a.ldrb_imm(1, 1, 0)
    if pk.b2_mask != 0xFF:
        a.movs(2, pk.b2_mask)
        a.ands(1, 2)
    a.strb_imm(1, 3, 2)               # scratch[2] = (*b2_addr) & b2_mask
    a.ldr_imm(1, 3, 0)                # r1 = *(u32*)0x20000144 (字节3保留原值!)
    a.str_imm(1, 0, 0)                # out[0..3] = r1
    # 2) 遍历 3B 描述表拷贝 out[4..183]
    a.mov(4, 0)
    a.adds_imm3(4, 4, 4)              # r4 = out + 4
    a.adr(5, "pk_tbl")                # r5 = &pk_tbl
    a.movs(6, 0x20)
    a.lsls(6, 6, 24)                  # r6 = 0x20000000
    a.label("pk_run")
    a.ldrb_imm(2, 5, 2)               # r2 = len
    a.cmp_imm(2, 0)
    a.bcc("beq", "pk_done")
    a.ldrb_imm(1, 5, 1)               # hi
    a.lsls(1, 1, 8)
    a.ldrb_imm(0, 5, 0)               # lo
    a.orrs(1, 0)                      # r1 = ram_off (0 表示 CONST 0x00)
    a.adds_imm3(5, 5, 3)
    a.cmp_imm(1, 0)
    a.bcc("beq", "pk_zero")
    a.adds_reg(1, 1, 6)               # r1 = 0x20000000 + ram_off
    a.label("pk_cpy")
    a.ldrb_imm(0, 1, 0)
    a.strb_imm(0, 4, 0)
    a.adds_imm3(1, 1, 1)
    a.adds_imm3(4, 4, 1)
    a.subs_imm3(2, 2, 1)
    a.bcc("bne", "pk_cpy")
    a.b("pk_run")
    a.label("pk_zero")
    a.movs(0, 0)
    a.label("pk_zlp")
    a.strb_imm(0, 4, 0)
    a.adds_imm3(4, 4, 1)
    a.subs_imm3(2, 2, 1)
    a.bcc("bne", "pk_zlp")
    a.b("pk_run")
    a.label("pk_done")
    # 3) 同步 scratch[0..3] = out[180..183]，与原版尾态 100% 比特等价
    a.subs_imm3(4, 4, 4)
    a.ldr_imm(0, 4, 0)
    a.str_imm(0, 3, 0)
    if pk.push_r4_in_prologue:
        a.pop(0x60)                   # pop {r5, r6}
        a.pop(0x110)                  # pop {r4, pc}
    else:
        a.pop(0x70)                   # pop {r4, r5, r6}
        a.pop(0x100)                  # pop {pc}
    # 编码 3B 表：(u16_le ram_off, u8 len) + 3B 结束符
    tbl = bytearray()
    total = 0
    for roff, ln in pk.runs:
        assert 0 <= roff <= 0xFFFF and 1 <= ln <= 255
        tbl += struct.pack("<HB", roff, ln)
        total += ln
    assert total == 180, f"XPro2 pack runs must sum to 180B, got {total}"
    tbl += b"\x00\x00\x00"
    a.data_bytes("pk_tbl", bytes(tbl))


def _emit_native_ttl_engine(a: _T1Asm, sp: TriggerNativeTTLSpec) -> None:
    """向汇编器追加当前机型的 Native TTL 2.4G RF 双兼容发射桩及品牌饱和助手。"""
    modes_used = {m for _, m in sp.b9_hooks}

    # --- 1) 0xB9 双兼容发射入口（自动透传非 0xB9 如 0xBC/0xBF，严格遵守 AAPCS）---
    if "norm" in modes_used:
        a.label("nttl_tx_norm")
        a.cmp_imm(1, _nttl_rx.KEY_STOCK_TTL)
        a.bcc("bne", "nttl_passthru")
        a.movs(3, 0)
        a.b("nttl_tx_common")

    if "hss" in modes_used:
        a.label("nttl_tx_hss")
        a.cmp_imm(1, _nttl_rx.KEY_STOCK_TTL)
        a.bcc("bne", "nttl_passthru")
        a.movs(3, 1)
        a.b("nttl_tx_common")

    if "dyn" in modes_used:
        a.label("nttl_tx_dyn")
        a.cmp_imm(1, _nttl_rx.KEY_STOCK_TTL)
        a.bcc("bne", "nttl_passthru")
        a.ldr_lit(3, sp.hss_ram)
        a.ldrb_imm(3, 3, 0)
        a.cmp_imm(3, sp.hss_val)
        a.bcc("beq", "nttl_dyn_h1")
        a.movs(3, 0)
        a.b("nttl_tx_common")
        a.label("nttl_dyn_h1")
        a.movs(3, 1)
        a.b("nttl_tx_common")

    # 非 0xB9 键直接透明调用原版 send_prop
    a.label("nttl_passthru")
    a.push(0x110)                     # push {r4, lr}（8B 栈对齐）
    a.bl(sp.send_prop)
    a.pop(0x110)                      # pop {r4, pc}

    # --- 2) 核心双兼容发射流程：r0=grp, r2=fixed_b9, r3=is_hss(0/1) ---
    a.label("nttl_tx_common")
    a.push(0x170)                     # push {r4, r5, r6, lr}（16B 栈对齐）
    a.mov(4, 0)                       # r4 = grp
    a.uxtb(5, 2)                      # r5 = fixed_b9 (0..255)
    a.mov(6, 3)                       # r6 = is_hss (0/1)

    if sp.device_id.startswith("x2t"):
        # A standard emitter retains the calibrated B9 path. Do not emit
        # even a global extension header until the user selects Linear.
        ram = 0x20020000 if sp.device_id in ("x2ts", "x2tc_z01", "x2tn_z01") else 0x20000000
        a.ldr_lit(0, ram + 0x3000)
        a.ldrb_imm(1, 0)
        a.cmp_imm(1, 0x3D)
        a.bcc("bne", "panel_standard")
        a.ldrb_imm(0, 0, 1)
        a.lsls(0, 0, 31)
        a.bcc("bne", "panel_linear")
        a.label("panel_standard")
        a.mov(0, 4)
        a.movs(1, 0xB9)
        a.mov(2, 5)
        a.bl(sp.send_prop)
        a.pop(0x170)
        a.label("panel_linear")

    # (a) 先发品牌会话头：(0x50, 0xE0, proto_hi | is_hss)
    a.movs(0, _nttl_rx.GRP_ALL)
    a.movs(1, _nttl_rx.KEY_HDR)
    a.movs(2, sp.proto_hi)
    a.orrs(2, 6)
    a.bl(sp.send_prop)

    # (b) ALL 组 (grp==0x50)：同步 0xC0 品牌值（非 Canon）后仅发 0xB9，不污染 (0x50, 0xE5) 预闪掩码槽
    a.cmp_imm(4, _nttl_rx.GRP_ALL)
    a.bcc("bne", "nttl_grp_tx")
    if sp.stock_brand != _nttl_rx.STOCK_BRAND_8EV:
        a.movs(0, _nttl_rx.GRP_ALL)
        a.movs(1, _nttl_rx.KEY_STOCK_BRAND)
        a.movs(2, sp.stock_brand)
        a.bl(sp.send_prop)
    a.movs(0, _nttl_rx.GRP_ALL)
    a.movs(1, _nttl_rx.KEY_STOCK_TTL)
    a.mov(2, 5)
    a.bl(sp.send_prop)
    a.pop(0x170)

    # (c) 单组/多组 (grp!=0x50)：先发修复版原版 (grp, 0xB9, fixed_b9)，再发统一 8 u/EV (grp, 0xE5, eff_b0)
    a.label("nttl_grp_tx")
    a.mov(0, 4)
    a.movs(1, _nttl_rx.KEY_STOCK_TTL)
    a.mov(2, 5)
    a.bl(sp.send_prop)

    # 将 fixed_b9 (r5) 与 is_hss (r6) 换算为统一 8 units/EV eff_b0 -> r2
    if sp.brand == "canon":
        a.mov(2, 5)                   # Canon 已是原生 8 u/EV (0x70..0xC0)
    elif sp.brand == "nikon":
        # Normal: d12 = r5 - 0x3A; HSS: d12 = ((r5 + 0x80) & 0xFF) - 0x44
        # eff = clamp(0x20 + (((d12 + 120) * 2 + 1) * 0xAAAB) >> 17, 0, 0xFF)
        a.cmp_imm(6, 0)
        a.bcc("bne", "nik_e5_hss")
        a.mov(0, 5)
        a.adds_imm8(0, 120 - 0x3A)    # r0 = d12 + 120 = r5 + 62 (always >= 62)
        a.b("nik_e5_scale")
        a.label("nik_e5_hss")
        a.mov(0, 5)
        a.adds_imm8(0, 0x80)
        a.uxtb(0, 0)                  # unwrapped in 0..255
        a.adds_imm8(0, 120 - 0x44)    # r0 = d12 + 120 = unwrapped + 52 (always >= 52)
        a.label("nik_e5_scale")
        a.lsls(0, 0, 1)
        a.adds_imm3(0, 0, 1)          # x = 2*(d12 + 120) + 1
        a.ldr_lit(1, 0x0000AAAB)
        a.muls(0, 1)
        a.lsrs(0, 0, 17)              # q = floor((2*(d12+120)+1)/3)
        a.adds_imm8(0, 0x20)          # 0x70 - 80 = 0x20
        a.cmp_imm(0, 0xFF)
        a.bcc("bls", "nik_e5_ok")
        a.movs(0, 0xFF)
        a.label("nik_e5_ok")
        a.mov(2, 0)
    else:
        # 10 u/EV 品牌（Sony / Fuji / OM / Leica / Pentax）：
        # idx = fixed_b9 - (is_hss ? hss_off : norm_off)
        # x = (idx + 30) * 4 + 2; eff = clamp(0x58 + ((x * 0xCCCD) >> 18), 0, 0xFF)
        a.mov(0, 5)
        a.adds_imm8(0, 30)
        a.cmp_imm(6, 0)
        a.bcc("bne", "u10_hss")
        if sp.norm_off:
            a.subs_imm8(0, sp.norm_off)
        a.b("u10_scale")
        a.label("u10_hss")
        if sp.hss_off:
            a.subs_imm8(0, sp.hss_off)
        a.label("u10_scale")
        a.lsls(0, 0, 2)
        a.adds_imm3(0, 0, 2)          # x = 4*(r5 - off + 30) + 2 (always >= 30)
        a.ldr_lit(1, 0x0000CCCD)
        a.muls(0, 1)
        a.lsrs(0, 0, 18)              # q = floor(x / 5)
        a.adds_imm8(0, 0x58)          # 0x70 - 24 = 0x58
        a.cmp_imm(0, 0xFF)
        a.bcc("bls", "u10_ok")
        a.movs(0, 0xFF)
        a.label("u10_ok")
        a.mov(2, 0)

    a.mov(0, 4)
    a.movs(1, _nttl_rx.KEY_EFF)
    a.bl(sp.send_prop)
    a.pop(0x170)

    # --- 3) Canon 32-bit 饱和运算助手（去除 -0x0B / -5 偏置，防下溢爆闪与上溢黑片）---
    if sp.canon_p1_hook is not None:
        _, _, fec_reg = sp.canon_p1_hook
        # 输入：r0 = raw_clamped, r{fec_reg} = fec (i8)；输出：r2 = clamp(r0 - sx8(fec), 0, 0xFF)；完整保留 r0,r1,r3
        a.label("canon_p1_sub")
        a.mov(2, fec_reg)
        a.sxtb(2, 2)
        a.subs_reg(2, 0, 2)
        a.cmp_imm(2, 0)
        a.bcc("bge", "cp1_lo")
        a.movs(2, 0)
        a.label("cp1_lo")
        a.cmp_imm(2, 0xFF)
        a.bcc("ble", "cp1_hi")
        a.movs(2, 0xFF)
        a.label("cp1_hi")
        a.bx_lr()

    if sp.canon_p2_hook is not None:
        _, _, p2_mode, fec_arr, flag_addr = sp.canon_p2_hook
        a.label("canon_p2_calc")
        if p2_mode == "xpro2c":
            # 输入：r2=raw_b0, r0=pre_ref, r1=cam_id, r4=grp；输出：r2=eff_b0 (保留 r4..r7)
            a.movs(3, 0xA0)
            a.subs_reg(3, 3, 0)       # 0xA0 - pre_ref (signed)
            a.adds_reg(2, 2, 3)       # raw_b0 + (0xA0 - pre_ref)
            a.cmp_imm(1, 0x10)
            a.bcc("bhs", "cp2_clamp")
            a.ldr_lit(0, fec_arr)
            a.ldrb_reg(0, 0, 4)
            a.sxtb(0, 0)
            a.subs_reg(2, 2, 0)
        elif p2_mode == "x2tc":
            # 输入：r2=raw_b0, r0=pre_ref, r4=grp；输出：r2=eff_b0 (保留 r4..r7)
            a.movs(3, 0xA0)
            a.subs_reg(3, 3, 0)
            a.adds_reg(2, 2, 3)
            a.ldr_lit(0, flag_addr)
            a.ldrb_imm(0, 0, 0)
            a.cmp_imm(0, 0)
            a.bcc("bne", "cp2_clamp")
            a.ldr_lit(0, fec_arr)
            a.ldrb_reg(0, 0, 4)
            a.sxtb(0, 0)
            a.subs_reg(2, 2, 0)
        else:
            # x2tc_z01 / x2tc_v1：输入 r0=raw_b0, r1=pre_ref, r4=grp；输出 r2=eff_b0 (保留 r4..r8)
            a.movs(2, 0xA0)
            a.subs_reg(2, 2, 1)
            a.adds_reg(2, 0, 2)
            a.ldr_lit(0, fec_arr)
            a.ldrb_reg(0, 0, 4)
            a.sxtb(0, 0)
            a.subs_reg(2, 2, 0)
        a.label("cp2_clamp")
        a.cmp_imm(2, 0)
        a.bcc("bge", "cp2_lo")
        a.movs(2, 0)
        a.label("cp2_lo")
        a.cmp_imm(2, 0xFF)
        a.bcc("ble", "cp2_hi")
        a.movs(2, 0xFF)
        a.label("cp2_hi")
        a.bx_lr()

    # --- 4) Leica 饱和防爆闪助手 ---
    if sp.leica_hooks:
        a.label("leica_sub1e_r2")
        a.cmp_imm(0, 0x1E)
        a.bcc("bls", "ls2_z")
        a.subs_imm8(0, 0x1E)
        a.uxth(2, 0)
        a.bx_lr()
        a.label("ls2_z")
        a.movs(2, 0)
        a.bx_lr()

        a.label("leica_sub1e_r1")
        a.cmp_imm(0, 0x1E)
        a.bcc("bls", "ls1_z")
        a.subs_imm8(0, 0x1E)
        a.uxth(1, 0)
        a.bx_lr()
        a.label("ls1_z")
        a.movs(1, 0)
        a.bx_lr()

        a.label("leica_6f_sub_r0_r2")
        a.movs(1, 0x6F)
        a.subs_reg(2, 1, 0)
        a.bcc("bge", "l6f2_ok")
        a.movs(2, 0)
        a.label("l6f2_ok")
        a.bx_lr()

        a.label("leica_6f_sub_r0r1")
        a.movs(2, 0x6F)
        a.subs_reg(2, 2, 0)
        a.subs_reg(1, 2, 1)
        a.bcc("bge", "l6f1_ok")
        a.movs(1, 0)
        a.label("l6f1_ok")
        a.bx_lr()


def _build_hook_patches(
    sp: TriggerNativeTTLSpec,
    lbls: dict[str, int],
) -> list[tuple]:
    """根据已定位的洞内标签构造所有外部挂钩与原位修复补丁元组。"""
    patches: list[tuple] = []

    # 1) 简单原位修复
    for addr, orig_hex, new_hex, desc in sp.inline_patches:
        patches.append((addr, bytes.fromhex(orig_hex), bytes.fromhex(new_hex), desc))

    # 2) Nikon 原位 32-bit 重写 Normal + HSS 助手
    if sp.nikon_funcs is not None:
        ns, ne, npfx, hs, he, hpfx, cf_ram, iso_ram = sp.nikon_funcs
        norm_b = _build_nikon_helper(ns, ne, cf_ram, iso_ram, is_hss=False)
        hss_b = _build_nikon_helper(hs, he, cf_ram, iso_ram, is_hss=True)
        patches.append((
            ns, (ne - ns, bytes.fromhex(npfx)), norm_b,
            "Nikon Normal TTL 原位 32-bit 重写 0x%08X（根治 ISO>0x60 强制归零，支持 Z6III/Z8/Z9 高感）" % ns,
        ))
        patches.append((
            hs, (he - hs, bytes.fromhex(hpfx)), hss_b,
            "Nikon HSS TTL 原位 32-bit 重写 0x%08X（根治 ISO>0x60 黑片与 8-bit 回绕，下探 1/8192）" % hs,
        ))

    # 3) Canon 饱和助手挂钩
    if sp.canon_p1_hook is not None:
        addr, orig_hex, _ = sp.canon_p1_hook
        orig = bytes.fromhex(orig_hex)
        new_b = _bl(addr, lbls["canon_p1_sub"]) + b"\x00\xbf" * ((len(orig) - 4) // 2)
        patches.append((
            addr, orig, new_b,
            "Canon Path1 0x%08X -> BL canon_p1_sub（去除 -0x0B 偏置 + 32-bit 有符号饱和）" % addr,
        ))
    if sp.canon_p1b_hook is not None:
        addr, orig_hex = sp.canon_p1b_hook
        orig = bytes.fromhex(orig_hex)
        patches.append((
            addr, orig, _bl(addr, lbls["canon_p1_sub"]),
            "Canon Path1B 0x%08X -> BL canon_p1_sub（32-bit 有符号饱和防爆闪）" % addr,
        ))
    if sp.canon_p2_hook is not None:
        addr, orig_hex, _, _, _ = sp.canon_p2_hook
        orig = bytes.fromhex(orig_hex)
        new_b = _bl(addr, lbls["canon_p2_calc"]) + b"\x00\xbf" * ((len(orig) - 4) // 2)
        patches.append((
            addr, orig, new_b,
            "Canon Path2 0x%08X -> BL canon_p2_calc（32-bit 有符号饱和，根治 pre_ref/FEC 下溢爆闪与上溢黑片）" % addr,
        ))

    # 4) Leica 饱和助手挂钩
    for addr, orig_hex, stub_name, desc in sp.leica_hooks:
        orig = bytes.fromhex(orig_hex)
        new_b = _bl(addr, lbls[stub_name]) + b"\x00\xbf" * ((len(orig) - 4) // 2)
        patches.append((addr, orig, new_b, desc))

    # 5) 2.4G RF 0xB9 双兼容发射挂钩
    mode_lbl = {"norm": "nttl_tx_norm", "hss": "nttl_tx_hss", "dyn": "nttl_tx_dyn"}
    for bl_va, mode in sp.b9_hooks:
        orig_bl = _bl(bl_va, sp.send_prop)
        new_bl = _bl(bl_va, lbls[mode_lbl[mode]])
        patches.append((
            bl_va, orig_bl, new_bl,
            "2.4G RF Native TTL v1 挂钩 0x%08X (%s, Proto 0x%02X): 发射 0xE0 + 0xB9 + 0xE5"
            % (bl_va, mode, sp.proto_hi),
        ))

    return patches


def build_xpro2_native_ttl_patches(
    spec,
    *,
    include_native_ttl: bool = True,
) -> tuple[list[tuple], dict]:
    """构建 XProII (6 款) pack_fn+6 压缩洞及可选 Direct EV TTL 补丁列表（零洞冲突）。"""
    sp = TRIGGER_NATIVE_TTL_SPECS[spec.device_id]
    pk = sp.xpro2_pack
    assert pk is not None
    tail_va = spec.pack_hook + 4
    tail_cap = pk.pack_end - tail_va

    a = _T1Asm(tail_va)
    _emit_xpro2_pack_tail(a, pk)
    pack_tail_len = len(a.buf)
    if include_native_ttl:
        _emit_native_ttl_engine(a, sp)
    blob, lbls = a.finish()
    assert len(blob) <= tail_cap, (
        f"{spec.device_id} XPro2 pack_fn cave overflow: {len(blob)} > {tail_cap}"
    )
    padded = bytearray(blob)
    while len(padded) < tail_cap:
        padded += b"\x00\xbf"

    patches: list[tuple] = [(
        tail_va,
        (tail_cap, bytes.fromhex(pk.tail_prefix_hex)),
        bytes(padded),
        "XProII pack_fn+6 无损表驱动压缩 (%d B)%s（合计 %d/%d B，余 %d B）"
        % (
            pack_tail_len,
            " + Direct EV TTL 引擎 (%d B)" % (len(blob) - pack_tail_len) if include_native_ttl else "",
            len(blob), tail_cap, tail_cap - len(blob),
        ),
    )]
    if include_native_ttl:
        patches.extend(_build_hook_patches(sp, lbls))
    meta = {
        "cave_va": tail_va,
        "cave_cap": tail_cap,
        "pack_used": pack_tail_len,
        "nttl_used": len(blob) - pack_tail_len,
        "total_used": len(blob),
        "cave_free": tail_cap - len(blob),
        "labels": lbls,
    }
    return patches, meta


def build_x2t_native_ttl_patches(
    spec,
    cave_va: int,
    cave_cap: int,
) -> tuple[bytes, list[tuple], dict]:
    """构建 X2T (10 款) Native TTL 代码洞负载（拼接至 Cave 5 尾部）及外部挂钩补丁。"""
    assert (cave_va & 3) == 0, hex(cave_va)
    sp = TRIGGER_NATIVE_TTL_SPECS[spec.device_id]

    a = _T1Asm(cave_va)
    _emit_native_ttl_engine(a, sp)
    blob, lbls = a.finish()
    assert len(blob) <= cave_cap, (
        f"{spec.device_id} X2T Cave5 Native TTL overflow: {len(blob)} > {cave_cap}"
    )
    patches = _build_hook_patches(sp, lbls)
    meta = {
        "cave_va": cave_va,
        "cave_cap": cave_cap,
        "nttl_used": len(blob),
        "total_used": len(blob),
        "cave_free": cave_cap - len(blob),
        "labels": lbls,
    }
    return blob, patches, meta


# ---------------------------------------------------------------------------
# 参考数学函数（用于 Unicorn 严格断言）
# ---------------------------------------------------------------------------
def _ref_eff_b0(sp: TriggerNativeTTLSpec, fixed_b9: int, is_hss: int) -> int:
    b9 = fixed_b9 & 0xFF
    if sp.brand == "canon":
        return b9
    if sp.brand == "nikon":
        d12 = (((b9 + 0x80) & 0xFF) - 0x44) if is_hss else (b9 - 0x3A)
        eff = 0x70 + (d12 * 2 + 1) // 3
        return max(0, min(0xFF, eff))
    off = sp.hss_off if is_hss else sp.norm_off
    idx = b9 - off
    eff = 0x70 + (idx * 4 + 2) // 5
    return max(0, min(0xFF, eff))


# ---------------------------------------------------------------------------
# 全 16 款 Unicorn 机器码实证套件
# ---------------------------------------------------------------------------
def verify_trigger_native_ttl(
    spec,
    payload: bytes,
    orig_payload: bytes | None,
    key: int,
    options: dict | None = None,
) -> list[tuple[bool, str]]:
    """在 Unicorn 中为当前单 MCU 引闪器实证原版缺陷修复、0xE0/0xB9/0xE5 序列及 pack_fn 等价性。"""
    if not parse_native_ttl_option(spec.device_id, options):
        return []

    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
    )

    sp = TRIGGER_NATIVE_TTL_SPECS[spec.device_id]
    ram_base = spec.x2t_ram_base if getattr(spec, "x2t_enabled", False) else 0x20000000
    flash_base = spec.base & ~0xFFFF
    flash_sz = 0x40000
    sentinel = (flash_base + flash_sz - 0x10) | 1
    results: list[tuple[bool, str]] = []

    def make_uc(img: bytes):
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        mu.mem_map(flash_base, flash_sz)
        mu.mem_map(ram_base, 0x10000)
        mu.mem_write(spec.base, img)
        if spec.x2t_enabled:
            mu.mem_write(ram_base + 0x3000, bytes((0x3D, 1)))
        mu.reg_write(UC_ARM_REG_SP, ram_base + 0xF000)
        mu.reg_write(UC_ARM_REG_LR, sentinel)
        return mu

    def call_fn(img: bytes, fn_va: int, r0=0, r1=0, r2=0, r3=0, ram_writes: dict[int, bytes] | None = None,
                regs_extra: dict[int, int] | None = None, stop_va: int | None = None) -> tuple[int, dict[int, int]]:
        mu = make_uc(img)
        if ram_writes:
            for a, b in ram_writes.items():
                mu.mem_write(a, b)
        mu.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
        mu.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
        mu.reg_write(UC_ARM_REG_R2, r2 & 0xFFFFFFFF)
        mu.reg_write(UC_ARM_REG_R3, r3 & 0xFFFFFFFF)
        if regs_extra:
            for reg, val in regs_extra.items():
                mu.reg_write(reg, val & 0xFFFFFFFF)
        end = (stop_va & ~1) if stop_va is not None else (sentinel & ~1)
        mu.emu_start(fn_va | 1, end, count=20000)
        out_regs = {
            0: mu.reg_read(UC_ARM_REG_R0),
            1: mu.reg_read(UC_ARM_REG_R1),
            2: mu.reg_read(UC_ARM_REG_R2),
            3: mu.reg_read(UC_ARM_REG_R3),
            4: mu.reg_read(UC_ARM_REG_R4),
        }
        return out_regs[0], out_regs

    # =========================================================================
    # 1) 逐品牌真实原版缺陷触发输入 -> 修复后安全输出实证
    # =========================================================================
    if sp.brand == "sony":
        fn_va, sync_ram, mode_ram = sp.verify_meta
        # P0 触发用例：sync=0x1A, raw=0x0A ((10-1)*10//3 = 0x1E), fec=0x12 (-3 EV -> tbl=0 -> sum=0x1E <= 0x1E)
        rw = {sync_ram: bytes([0x1A]), mode_ram: bytes([0])}
        got_p, _ = call_fn(payload, fn_va, r0=0x0A, r1=0x12, ram_writes=rw)
        got_ok = (got_p == 0)
        orig_info = ""
        if orig_payload is not None:
            got_o, _ = call_fn(orig_payload, fn_va, r0=0x0A, r1=0x12, ram_writes=rw)
            got_ok = got_ok and (got_o == 0x1E)
            orig_info = f"原版爆闪=0x{got_o:02X}(+3EV) -> "
        # 正常高能用例：sync=0x1A, raw=0x19 ((24*10)//3=80), fec=0 (0EV -> tbl=0x1E -> 80+30-30=80)
        norm_p, _ = call_fn(payload, fn_va, r0=0x19, r1=0x00, ram_writes=rw)
        got_ok = got_ok and (norm_p == 80)
        results.append((
            got_ok,
            f"Unicorn Native TTL (Sony P0 +3EV 下溢修复): {orig_info}修补=0x{got_p:02X}，正常档=0x{norm_p:02X}",
        ))

    elif sp.brand == "om":
        norm_fn, hss_fn, sync_ram, iso_ram, rom_tbl = sp.verify_meta
        # (a) P0 +3EV 下溢：sync=0x1A, iso=0x15, raw=0x00 -> (0x00+0x16-tbl[3]+6)=0x15 -> base=(21*10)>>3=0x1A (<=0x1E), fec=0x12 (-3EV)
        #     原版误跳 pop 返回残留高能 0x1A (+2.6 EV 爆闪)，修补版清零返回 0x00！
        rw_1a = {sync_ram: bytes([0x1A]), iso_ram: bytes([0x15])}
        p0_p, _ = call_fn(payload, norm_fn, r0=0x00, r1=0x12, ram_writes=rw_1a)
        # (b) Normal 0x1A +0x16 上溢黑片：raw=0xEA (0xEA+0x16=0x100 -> 原版 uxtb=0x00 < tbl[3] -> 0 黑片! 修补饱和 0x64)
        ov1a_p, _ = call_fn(payload, norm_fn, r0=0xEA, r1=0x00, ram_writes=rw_1a)
        # (c) Normal 0x0A +0x0F 上溢黑片：raw=0xF1 (0xF1+0x0F=0x100 -> 原版 uxtb=0x00 < tbl[3] -> 0 黑片! 修补饱和 0x6E)
        rw_0a = {sync_ram: bytes([0x0A]), iso_ram: bytes([0x15])}
        ov0a_p, _ = call_fn(payload, norm_fn, r0=0xF1, r1=0x00, ram_writes=rw_0a)
        # (d) HSS +0x16 上溢黑片：raw=0xEA (0xEA+0x16=0x100 -> 原版 uxtb=0x00 -> 0 黑片! 修补饱和 0x64)
        ovh_p, _ = call_fn(payload, hss_fn, r0=0xEA, r1=0x00, ram_writes=rw_1a)
        ok = (p0_p == 0) and (ov1a_p == 0x64) and (ov0a_p == 0x6E) and (ovh_p == 0x64)
        extra = ""
        if orig_payload is not None:
            p0_o, _ = call_fn(orig_payload, norm_fn, r0=0x00, r1=0x12, ram_writes=rw_1a)
            ov1a_o, _ = call_fn(orig_payload, norm_fn, r0=0xEA, r1=0x00, ram_writes=rw_1a)
            ov0a_o, _ = call_fn(orig_payload, norm_fn, r0=0xF1, r1=0x00, ram_writes=rw_0a)
            ovh_o, _ = call_fn(orig_payload, hss_fn, r0=0xEA, r1=0x00, ram_writes=rw_1a)
            ok = ok and (p0_o == 0x1A) and (ov1a_o == 0) and (ov0a_o == 0) and (ovh_o == 0)
            extra = f"原版(P0=0x{p0_o:02X},+16=0x{ov1a_o:02X},+0F=0x{ov0a_o:02X},HSS=0x{ovh_o:02X}) -> "
        results.append((
            ok,
            f"Unicorn Native TTL (OM P0+双重uxtb全修复): {extra}修补(P0=0x{p0_p:02X},+16=0x{ov1a_p:02X},+0F=0x{ov0a_p:02X},HSS=0x{ovh_p:02X})",
        ))

    elif sp.brand == "leica":
        f1, f2, f3, f4, f5, f6, off_ram = sp.verify_meta
        # (a) f3 (Default Normal): 0x6F-val 下溢 (raw=0x7F, off=0x70 -> (0xEF-0xA1)*10//3 = 260 > 0x6F!)
        #     + <=0x1E +3EV 下溢 (raw=0x7F, off=0x40 -> (0xBF-0xA1)=30 -> *10//3=100 -> 0x6F-100=11 <= 0x1E, fec=0x12 (-3EV))
        f3_6f_p, _ = call_fn(payload, f3, r0=0x7F, r1=0x00, ram_writes={off_ram: bytes([0x70])})
        f3_p0_p, _ = call_fn(payload, f3, r0=0x7F, r1=0x12, ram_writes={off_ram: bytes([0x40])})
        # (b) f2 (Mode5 Normal): 0x6F-r0-r1 下溢 + uxtb 回绕 (raw=0x7F, off=0x90 -> r0+r1=0x10F!)
        f2_6f_p, _ = call_fn(payload, f2, r0=0x7F, r1=0x00, ram_writes={off_ram: bytes([0x90])})
        # (c) f4 (Mode0 HSS): raw=0x6E -> base=0x28; wait: raw=0x6E -> r2=0x28, fec=0x12 (-3EV -> +0) -> 0x28-0x1E=0x0A
        #     (f4 base 最小 0x28, f5 base 最小 0x65-0x50-0x0A=0x0B <= 0x1E!)
        f5_p0_p, _ = call_fn(payload, f5, r0=0xF0, r1=0x12)     # base=0x0B, fec=-3EV(0) -> <=0x1E -> 应为 0!
        # (d) f6 (Default HSS): P0 <=0x1E (raw=0x36, off=0 -> base=10, fec=-3EV(0) -> 0!) + uxtb 回绕 (raw=0xF0, off=0x20 -> 0x110 -> 钳位 0x39 -> base=0!)
        f6_p0_p, _ = call_fn(payload, f6, r0=0x36, r1=0x12, ram_writes={off_ram: bytes([0x00])})
        f6_ov_p, _ = call_fn(payload, f6, r0=0xF0, r1=0x00, ram_writes={off_ram: bytes([0x20])})
        ok = (
            f3_6f_p == 0 and f3_p0_p == 0 and f2_6f_p == 0
            and f5_p0_p == 0 and f6_p0_p == 0 and f6_ov_p == 0
        )
        extra = ""
        if orig_payload is not None:
            f3_6f_o, _ = call_fn(orig_payload, f3, r0=0x7F, r1=0x00, ram_writes={off_ram: bytes([0x70])})
            f3_p0_o, _ = call_fn(orig_payload, f3, r0=0x7F, r1=0x12, ram_writes={off_ram: bytes([0x40])})
            f5_p0_o, _ = call_fn(orig_payload, f5, r0=0xF0, r1=0x12)
            f6_p0_o, _ = call_fn(orig_payload, f6, r0=0x36, r1=0x12, ram_writes={off_ram: bytes([0x00])})
            f6_ov_o, _ = call_fn(orig_payload, f6, r0=0xF0, r1=0x00, ram_writes={off_ram: bytes([0x20])})
            ok = ok and (f3_6f_o > 0xFF) and (f3_p0_o == 0x0B) and (f5_p0_o == 0x0B) and (f6_p0_o == 0x0A) and (f6_ov_o > 0)
            extra = (
                f"原版(6F下溢=0x{f3_6f_o:04X},f3_P0=0x{f3_p0_o:02X},f5_P0=0x{f5_p0_o:02X},"
                f"f6_P0=0x{f6_p0_o:02X},f6_wrap=0x{f6_ov_o:02X}) -> "
            )
        results.append((
            ok,
            f"Unicorn Native TTL (Leica 全6助手 P0+6F下溢+uxtb修复): {extra}修补全安全归零(0x00)",
        ))

    elif sp.brand == "canon":
        # 执行 Path 1 (去 -0x0B + 饱和) 与 Path 2 (32-bit 饱和防下溢/上溢 + 去 -5 偏置)
        fec_arr = sp.verify_meta[0]
        p1_va = sp.verify_meta[2]
        p2_va = sp.verify_meta[3]
        p1_end = p1_va + len(bytes.fromhex(sp.canon_p1_hook[1]))
        p2_end = p2_va + len(bytes.fromhex(sp.canon_p2_hook[1]))
        p1_fec_reg = sp.canon_p1_hook[2]
        p2_mode = sp.canon_p2_hook[2]
        p2_flag = sp.canon_p2_hook[4]

        # Path 1: raw=0xA0, fec=0 -> 应为 0xA0（原版 0x95）；raw=0x60, fec=0x70 (-14EV) -> 应为 0x00（原版下溢 0xE5）
        r_p1_norm = {UC_ARM_REG_R0: 0xA0, (UC_ARM_REG_R3 if p1_fec_reg == 3 else UC_ARM_REG_R1): 0x00}
        _, reg_p1_n = call_fn(payload, p1_va, regs_extra=r_p1_norm, stop_va=p1_end)
        r_p1_und = {UC_ARM_REG_R0: 0x60, (UC_ARM_REG_R3 if p1_fec_reg == 3 else UC_ARM_REG_R1): 0x70}
        _, reg_p1_u = call_fn(payload, p1_va, regs_extra=r_p1_und, stop_va=p1_end)

        # Path 2: 下溢 (raw=0x10, pre=0xC0, fec=0 -> 应 0x00，原版 0xF0 爆闪) + 上溢 (raw=0xF0, pre=0x80, fec=0 -> 应 0xFF，原版 0x10 黑片)
        #         + 负 FEC (+1EV = 0xF8 -> +8: raw=0xA0, pre=0xA0, fec=0xF8 -> 0xA8)
        def run_p2(img: bytes, raw_v: int, pre_v: int, fec_v: int) -> int:
            rw = {fec_arr + 0x0A: bytes([fec_v & 0xFF])}
            if p2_flag:
                rw[p2_flag] = b"\x00"
            if p2_mode in ("xpro2c", "x2tc"):
                ex = {UC_ARM_REG_R2: raw_v, UC_ARM_REG_R0: pre_v, UC_ARM_REG_R1: 0x05, UC_ARM_REG_R4: 0x0A}
            else:
                ex = {UC_ARM_REG_R0: raw_v, UC_ARM_REG_R1: pre_v, UC_ARM_REG_R4: 0x0A}
            _, out_r = call_fn(img, p2_va, ram_writes=rw, regs_extra=ex, stop_va=p2_end)
            return out_r[2]

        p2_und_p = run_p2(payload, 0x10, 0xC0, 0x00)
        p2_ovf_p = run_p2(payload, 0xF0, 0x80, 0x00)
        p2_fec_p = run_p2(payload, 0xA0, 0xA0, 0xF8)
        ok = (
            reg_p1_n[2] == 0xA0 and reg_p1_u[2] == 0x00
            and p2_und_p == 0x00 and p2_ovf_p == 0xFF and p2_fec_p == 0xA8
        )
        extra = ""
        if orig_payload is not None:
            _, reg_p1_no = call_fn(orig_payload, p1_va, regs_extra=r_p1_norm, stop_va=p1_end)
            p2_und_o = run_p2(orig_payload, 0x10, 0xC0, 0x00)
            p2_ovf_o = run_p2(orig_payload, 0xF0, 0x80, 0x00)
            ok = ok and (reg_p1_no[2] == 0x95) and (p2_und_o == 0xF0) and (p2_ovf_o == 0x10)
            extra = f"原版(P1=0x{reg_p1_no[2]:02X},下溢=0x{p2_und_o:02X},上溢=0x{p2_ovf_o:02X}) -> "
        results.append((
            ok,
            f"Unicorn Native TTL (Canon 去偏置+32-bit饱和): {extra}修补(P1=0x{reg_p1_n[2]:02X},下溢=0x{p2_und_p:02X},上溢=0x{p2_ovf_p:02X},+1EV=0x{p2_fec_p:02X})",
        ))

    elif sp.brand == "nikon":
        norm_fn, hss_fn, cf_ram, iso_ram = sp.verify_meta
        # (a) 高感 ISO=0x70 (>0x60)：raw=0xB0, cam_fec=0, grp_fec=0 -> E12=0xB0+0x40=0xF0 -> Normal=0x28 (原版 0x00 黑片!)
        rw_hi = {cf_ram: bytes([0]), iso_ram: bytes([0x70])}
        n_hi_p, _ = call_fn(payload, norm_fn, r0=0xB0, r1=0, ram_writes=rw_hi)
        # (b) 常规 ISO=0x30：raw=0x50 -> E12=0x50+0xC0=0x110 -> Normal=0x48（与原版 0-LSB 对齐）
        rw_std = {cf_ram: bytes([0]), iso_ram: bytes([0x30])}
        n_std_p, _ = call_fn(payload, norm_fn, r0=0x50, r1=0, ram_writes=rw_std)
        # (c) HSS 高感 ISO=0x70：raw=0xD0 -> E12=0x110 -> 0x110-0x38=0xD8 (原版强制 0xC0!)
        h_hi_p, _ = call_fn(payload, hss_fn, r0=0xD0, r1=0, ram_writes=rw_hi)
        # (d) HSS 极高能防 8-bit 回绕：raw=0xFF, cam_fec=0xEE(-18), grp_fec=0xEE(-18), iso=0x18 -> 应钳位 0x7F (0x17F)
        rw_ext = {cf_ram: bytes([0xEE]), iso_ram: bytes([0x18])}
        h_ext_p, _ = call_fn(payload, hss_fn, r0=0xFF, r1=0xEE, ram_writes=rw_ext)
        # (e) HSS 超低能下探 1/8192：raw=0x20, iso=0x70 -> E12=0x60 -> -0x38=0x28 -> 钳位 0xA0 (0xE5=0x58!)
        h_low_p, _ = call_fn(payload, hss_fn, r0=0x20, r1=0, ram_writes=rw_hi)
        ok = (n_hi_p == 0x28) and (n_std_p == 0x48) and (h_hi_p == 0xD8) and (h_ext_p == 0x7F) and (h_low_p == 0xA0)
        extra = ""
        if orig_payload is not None:
            n_hi_o, _ = call_fn(orig_payload, norm_fn, r0=0xB0, r1=0, ram_writes=rw_hi)
            n_std_o, _ = call_fn(orig_payload, norm_fn, r0=0x50, r1=0, ram_writes=rw_std)
            h_hi_o, _ = call_fn(orig_payload, hss_fn, r0=0xD0, r1=0, ram_writes=rw_hi)
            ok = ok and (n_hi_o == 0x00) and (n_std_o == 0x48) and (h_hi_o == 0xC0)
            extra = f"原版(ISO70_N=0x{n_hi_o:02X},ISO70_H=0x{h_hi_o:02X}) -> "
        results.append((
            ok,
            f"Unicorn Native TTL (Nikon 高感+HSS修复): {extra}修补(ISO70_N=0x{n_hi_p:02X},ISO70_H=0x{h_hi_p:02X},std=0x{n_std_p:02X},极高=0x{h_ext_p:02X},极低=0x{h_low_p:02X})",
        ))

    elif sp.brand == "fuji":
        norm_fn, hss_fn, gen_ram, sync_ram, mode_ram, rom_tbl = sp.verify_meta
        # Gen1 (gen_ram=1): tbl_off = rom_tbl[1*11 + 2]
        tbl_off = payload[rom_tbl + 11 + 2 - spec.base]
        rw_g1 = {gen_ram: bytes([1]), sync_ram: bytes([0x0A]), mode_ram: bytes([0])}
        g1_0, _ = call_fn(payload, norm_fn, r0=tbl_off + 0x10, r1=0, ram_writes=rw_g1)
        g1_1, _ = call_fn(payload, norm_fn, r0=tbl_off + 0x11, r1=0, ram_writes=rw_g1)
        # Gen0 高能防 uxtb 回绕：gen_ram=0, raw=0xFA -> +0x0A = 0x104 -> 应饱和至 0x6E(110)，原版回绕黑片！
        rw_g0 = {gen_ram: bytes([0]), sync_ram: bytes([0x0A]), mode_ram: bytes([0])}
        g0_ov_p, _ = call_fn(payload, norm_fn, r0=0xFA, r1=0, ram_writes=rw_g0)
        ok = (g1_0 == 0) and (g1_1 == 1) and (g0_ov_p == 0x6E)
        extra = ""
        if orig_payload is not None:
            g1_1o, _ = call_fn(orig_payload, norm_fn, r0=tbl_off + 0x11, r1=0, ram_writes=rw_g1)
            ok = ok and (g1_1o == 8)
            extra = f"原版暗部跳变(0->0x{g1_1o:02X},+0.8EV) -> "
        results.append((
            ok,
            f"Unicorn Native TTL (Fuji Gen1 阶跃+Gen0 上溢修复): {extra}修补平滑(0->{g1_1}), Gen0高能=0x{g0_ov_p:02X}",
        ))

    elif sp.brand == "pentax":
        norm_fn, sync_ram, mode_ram = sp.verify_meta
        # (a) sync=0x09 ((sync&0xF)!=0xA), raw=0x50 (base=50), fec=0xFA (+1.0 EV -> +10 -> 60)
        p_sync9, _ = call_fn(payload, norm_fn, r0=0x50, r1=0xFA, ram_writes={sync_ram: bytes([0x09]), mode_ram: bytes([0])})
        # (b) mode==2, sync=0x0A, raw=0x50 (base=50), fec=0x06 (-1.0 EV -> -10 -> 40)
        p_mode2, _ = call_fn(payload, norm_fn, r0=0x50, r1=0x06, ram_writes={sync_ram: bytes([0x0A]), mode_ram: bytes([2])})
        # (c) sync=0x08, raw=0x50, fec=0xFA (+1.0 EV -> 60)
        p_sync8, _ = call_fn(payload, norm_fn, r0=0x50, r1=0xFA, ram_writes={sync_ram: bytes([0x08]), mode_ram: bytes([0])})
        ok = (p_sync9 == 60) and (p_mode2 == 40) and (p_sync8 == 60)
        extra = ""
        if orig_payload is not None:
            o_sync9, _ = call_fn(orig_payload, norm_fn, r0=0x50, r1=0xFA, ram_writes={sync_ram: bytes([0x09]), mode_ram: bytes([0])})
            o_mode2, _ = call_fn(orig_payload, norm_fn, r0=0x50, r1=0x06, ram_writes={sync_ram: bytes([0x0A]), mode_ram: bytes([2])})
            ok = ok and (o_sync9 == 50) and (o_mode2 == 50)
            extra = f"原版丢FEC(sync9={o_sync9},mode2={o_mode2}) -> "
        results.append((
            ok,
            f"Unicorn Native TTL (Pentax FEC 丢弃全修复): {extra}修补(sync9={p_sync9},mode2={p_mode2},sync8={p_sync8})",
        ))

    # =========================================================================
    # 2) 2.4G RF 0xE0 / 0xB9 / 0xE5 双兼容发包序列实证（Normal + HSS + 非0xB9透传）
    # =========================================================================
    def decode_bl_dst(buf: bytes, bl_va: int) -> int:
        hw1, hw2 = struct.unpack_from("<HH", buf, bl_va - spec.base)
        assert (hw1 & 0xF800) == 0xF000 and (hw2 & 0xD000) == 0xD000, hex(bl_va)
        s = (hw1 >> 10) & 1
        j1 = (hw2 >> 13) & 1
        j2 = (hw2 >> 11) & 1
        i1 = (~(j1 ^ s)) & 1
        i2 = (~(j2 ^ s)) & 1
        imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((hw1 & 0x3FF) << 12) | ((hw2 & 0x7FF) << 1)
        if s:
            imm -= (1 << 25)
        return bl_va + 4 + imm

    def run_rf_hook(hook_entry: int, grp: int, prop: int, val: int,
                    ram_writes: dict[int, bytes] | None = None) -> list[tuple[int, int, int]]:
        mu = make_uc(payload)
        if ram_writes:
            for a, b in ram_writes.items():
                mu.mem_write(a, b)
        sent: list[tuple[int, int, int]] = []

        def on_send_prop(uc, address, size, user_data):
            if address == sp.send_prop:
                sent.append((
                    uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                    uc.reg_read(UC_ARM_REG_R1) & 0xFF,
                    uc.reg_read(UC_ARM_REG_R2) & 0xFF,
                ))
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        mu.hook_add(UC_HOOK_CODE, on_send_prop, begin=sp.send_prop, end=sp.send_prop + 2)
        mu.reg_write(UC_ARM_REG_R0, grp)
        mu.reg_write(UC_ARM_REG_R1, prop)
        mu.reg_write(UC_ARM_REG_R2, val)
        mu.emu_start(hook_entry | 1, sentinel & ~1, count=10000)
        return sent

    # 解析钩子入口并测试 Normal / HSS / 非0xB9 透传 / ALL 组
    entries = {mode: decode_bl_dst(payload, bl_va) for bl_va, mode in sp.b9_hooks}
    sample_b9 = {
        "canon": (0xC0, 0x70, 0x58),
        "sony": (0x7B, 0x17, 0x69),
        "nikon": (0xB2, 0x3A, 0x3C),
        "fuji": (0x6E, 0x0A, 0x64),
        "om": (0x6E, 0x0A, 0x67),
        "leica": (0x6E, 0x0A, 0x67),
        "pentax": (0x75, 0x11, 0x6A),
    }[sp.brand]
    b9_full_n, b9_min_n, b9_full_h = sample_b9

    rf_ok = True
    rf_notes: list[str] = []
    if "dyn" in entries:
        ent = entries["dyn"]
        # Normal (hss_ram = 0)
        s_n = run_rf_hook(ent, 0x0A, 0xB9, b9_full_n, {sp.hss_ram: bytes([0])})
        exp_n = [(0x50, 0xE0, sp.proto_hi), (0x0A, 0xB9, b9_full_n), (0x0A, 0xE5, _ref_eff_b0(sp, b9_full_n, 0))]
        # Normal 1/1024
        s_n0 = run_rf_hook(ent, 0x0A, 0xB9, b9_min_n, {sp.hss_ram: bytes([0])})
        exp_n0 = [(0x50, 0xE0, sp.proto_hi), (0x0A, 0xB9, b9_min_n), (0x0A, 0xE5, _ref_eff_b0(sp, b9_min_n, 0))]
        # HSS (hss_ram = hss_val)
        s_h = run_rf_hook(ent, 0x0A, 0xB9, b9_full_h, {sp.hss_ram: bytes([sp.hss_val])})
        exp_h = [(0x50, 0xE0, sp.proto_hi | 1), (0x0A, 0xB9, b9_full_h), (0x0A, 0xE5, _ref_eff_b0(sp, b9_full_h, 1))]
        # 非 0xB9 透传 (0xBC Manual)
        s_bc = run_rf_hook(ent, 0x0A, 0xBC, 0x20, {sp.hss_ram: bytes([0])})
        rf_ok = (s_n == exp_n) and (s_n0 == exp_n0) and (s_h == exp_h) and (s_bc == [(0x0A, 0xBC, 0x20)])
        rf_notes.append(f"N_1/1->E5=0x{exp_n[2][2]:02X},N_1/1024->E5=0x{exp_n0[2][2]:02X},H_1/1->E5=0x{exp_h[2][2]:02X}")
    else:
        ent_n = entries["norm"]
        ent_h = entries["hss"]
        s_n = run_rf_hook(ent_n, 0x0A, 0xB9, b9_full_n)
        exp_n = [(0x50, 0xE0, sp.proto_hi), (0x0A, 0xB9, b9_full_n), (0x0A, 0xE5, _ref_eff_b0(sp, b9_full_n, 0))]
        s_n0 = run_rf_hook(ent_n, 0x0A, 0xB9, b9_min_n)
        exp_n0 = [(0x50, 0xE0, sp.proto_hi), (0x0A, 0xB9, b9_min_n), (0x0A, 0xE5, _ref_eff_b0(sp, b9_min_n, 0))]
        s_h = run_rf_hook(ent_h, 0x0A, 0xB9, b9_full_h)
        exp_h = [(0x50, 0xE0, sp.proto_hi | 1), (0x0A, 0xB9, b9_full_h), (0x0A, 0xE5, _ref_eff_b0(sp, b9_full_h, 1))]
        # ALL 组 (0x50) 不污染 0xE5 预闪掩码，改发 0xE0 + 0xC0(stock_brand) + 0xB9
        s_all = run_rf_hook(ent_n, 0x50, 0xB9, b9_full_n)
        exp_all = [(0x50, 0xE0, sp.proto_hi), (0x50, 0xC0, sp.stock_brand), (0x50, 0xB9, b9_full_n)]
        # 非 0xB9 透传
        s_bc = run_rf_hook(ent_n, 0x0A, 0xBC, 0x20)
        rf_ok = (
            (s_n == exp_n) and (s_n0 == exp_n0) and (s_h == exp_h)
            and (s_all == exp_all) and (s_bc == [(0x0A, 0xBC, 0x20)])
        )
        rf_notes.append(
            f"N_1/1->E5=0x{exp_n[2][2]:02X},N_1/1024->E5=0x{exp_n0[2][2]:02X},H_1/1->E5=0x{exp_h[2][2]:02X},ALL安全"
        )

    results.append((
        rf_ok,
        f"Unicorn 2.4G RF Native TTL v1 发包序列 (Proto 0x{sp.proto_hi:02X}, 0xE0/0xB9/0xE5 双兼容 + 0xBC 透传): {', '.join(rf_notes)}",
    ))

    # =========================================================================
    # 3) XProII 压缩 pack_fn 与原版 pack_fn 100% 逐字节等价性实证
    # =========================================================================
    if sp.xpro2_pack is not None and orig_payload is not None:
        import random
        rng = random.Random(0x51A7 ^ key)
        rand_ram = bytes(rng.randrange(256) for _ in range(0x2000))
        out_va = ram_base + 0x8000

        def run_pack(img: bytes, stub_sync: bool) -> tuple[bytes, bytes, int]:
            mu = make_uc(img)
            mu.mem_write(ram_base, rand_ram)
            mu.mem_write(out_va, b"\xAA" * 0x100)
            sync_cnt = [0]
            if stub_sync:
                def on_sync(uc, address, size, user_data):
                    if address == spec.sync_fn:
                        sync_cnt[0] += 1
                        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
                mu.hook_add(UC_HOOK_CODE, on_sync, begin=spec.sync_fn, end=spec.sync_fn + 2)
            mu.reg_write(UC_ARM_REG_R0, out_va)
            mu.reg_write(UC_ARM_REG_R1, 0x5A)
            mu.reg_write(UC_ARM_REG_R2, 0xA5)
            mu.emu_start(spec.pack_fn | 1, sentinel & ~1, count=50000)
            return bytes(mu.mem_read(out_va, 184)), bytes(mu.mem_read(spec.pack_disp_lit, 4)), sync_cnt[0]

        orig_out, orig_scr, _ = run_pack(orig_payload, False)
        pat_out, pat_scr, sync_calls = run_pack(payload, True)
        pk_ok = (pat_out == orig_out) and (pat_scr == orig_scr) and (sync_calls == 1)
        results.append((
            pk_ok,
            f"Unicorn XProII 压缩 pack_fn 逐字节等价性 (184B 输出零差异={pat_out == orig_out}, 4B scratch 零差异={pat_scr == orig_scr}, sync_fn 触发={sync_calls}次)",
        ))

    return results
